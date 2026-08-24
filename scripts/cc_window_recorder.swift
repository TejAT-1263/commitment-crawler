import AppKit
import AVFoundation
import CoreMedia
import CoreVideo
import Foundation
import ScreenCaptureKit

struct Options {
    let bundleID: String
    let titleContains: String
    let outputURL: URL
    let duration: TimeInterval
    let width: Int
    let height: Int
    let fps: Int
    let timeout: TimeInterval

    static func parse() throws -> Options {
        var values: [String: String] = [:]
        var iterator = CommandLine.arguments.dropFirst().makeIterator()

        while let arg = iterator.next() {
            guard arg.hasPrefix("--") else {
                throw RecorderError.usage("Unexpected argument: \(arg)")
            }

            guard let value = iterator.next() else {
                throw RecorderError.usage("Missing value for \(arg)")
            }
            values[String(arg.dropFirst(2))] = value
        }

        func require(_ key: String) throws -> String {
            guard let value = values[key], !value.isEmpty else {
                throw RecorderError.usage("Missing required --\(key)")
            }
            return value
        }

        return try Options(
            bundleID: values["bundle-id"] ?? "com.google.Chrome",
            titleContains: require("window-title"),
            outputURL: URL(fileURLWithPath: require("output")).standardizedFileURL,
            duration: TimeInterval(require("duration")) ?? { throw RecorderError.usage("Invalid --duration") }(),
            width: Int(require("width")) ?? { throw RecorderError.usage("Invalid --width") }(),
            height: Int(require("height")) ?? { throw RecorderError.usage("Invalid --height") }(),
            fps: Int(require("fps")) ?? { throw RecorderError.usage("Invalid --fps") }(),
            timeout: TimeInterval(values["timeout"] ?? "20") ?? 20
        )
    }
}

enum RecorderError: Error, LocalizedError {
    case usage(String)
    case windowNotFound(String)
    case screenCapturePermission
    case framework(String)

    var errorDescription: String? {
        switch self {
        case .usage(let message):
            return "\(message)\nUsage: cc_window_recorder.swift --window-title <title> --output <path> --duration <seconds> --width <px> --height <px> --fps <n> [--bundle-id <id>] [--timeout <seconds>]"
        case .windowNotFound(let message):
            return message
        case .screenCapturePermission:
            return "ScreenCaptureKit could not access shareable windows. Make sure Screen Recording permission is granted to Terminal/Codex and try again."
        case .framework(let message):
            return message
        }
    }
}

final class WindowRecorder: NSObject, SCRecordingOutputDelegate, SCStreamDelegate {
    private let options: Options
    private var stream: SCStream?
    private var recordingOutput: SCRecordingOutput?
    private var startContinuation: CheckedContinuation<Void, Error>?
    private var finishContinuation: CheckedContinuation<Void, Error>?

    init(options: Options) {
        self.options = options
    }

    func run() async throws {
        let targetWindow = try await waitForTargetWindow()
        print("MATCHED_WINDOW id=\(targetWindow.windowID) title=\(targetWindow.title ?? "<untitled>")")

        let filter = SCContentFilter(desktopIndependentWindow: targetWindow)
        let configuration = makeStreamConfiguration()
        let recordingConfiguration = makeRecordingConfiguration()

        let recordingOutput = SCRecordingOutput(configuration: recordingConfiguration, delegate: self)
        let stream = SCStream(filter: filter, configuration: configuration, delegate: self)

        var addError: NSError?
        guard stream.addRecordingOutput(recordingOutput, error: &addError) else {
            throw addError ?? RecorderError.framework("Failed to attach recording output.")
        }

        self.stream = stream
        self.recordingOutput = recordingOutput

        try await startCapture(stream)
        try await waitForRecordingStart()

        let durationNs = UInt64(max(options.duration, 0) * 1_000_000_000)
        try await Task.sleep(nanoseconds: durationNs)

        try await stopCapture(stream)
        try await waitForRecordingFinish()
    }

    private func makeStreamConfiguration() -> SCStreamConfiguration {
        let config = SCStreamConfiguration()
        config.width = options.width
        config.height = options.height
        config.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(options.fps))
        config.pixelFormat = kCVPixelFormatType_32BGRA
        config.scalesToFit = true
        config.preservesAspectRatio = true
        config.showsCursor = false
        config.showMouseClicks = false
        config.queueDepth = 8
        config.backgroundColor = CGColor(gray: 0, alpha: 1)
        config.capturesAudio = true
        config.sampleRate = 48_000
        config.channelCount = 2
        config.excludesCurrentProcessAudio = false
        config.ignoreShadowsSingleWindow = true
        config.ignoreGlobalClipSingleWindow = true
        config.captureResolution = .best
        config.shouldBeOpaque = true
        return config
    }

    private func makeRecordingConfiguration() -> SCRecordingOutputConfiguration {
        let config = SCRecordingOutputConfiguration()
        config.outputURL = options.outputURL
        config.videoCodecType = .h264
        config.outputFileType = .mp4
        return config
    }

    private func waitForTargetWindow() async throws -> SCWindow {
        let deadline = Date().addingTimeInterval(options.timeout)
        while Date() < deadline {
            let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)

            let windows = content.windows
                .filter { window in
                    guard let app = window.owningApplication else { return false }
                    guard app.bundleIdentifier == options.bundleID else { return false }
                    guard window.isOnScreen else { return false }
                    let title = window.title ?? ""
                    return title.contains(options.titleContains)
                }
                .sorted { lhs, rhs in
                    lhs.frame.width * lhs.frame.height > rhs.frame.width * rhs.frame.height
                }

            if let matched = windows.first {
                return matched
            }

            try await Task.sleep(nanoseconds: 200_000_000)
        }

        let processWindows = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
            .windows
            .compactMap { window -> String? in
                guard let app = window.owningApplication, app.bundleIdentifier == options.bundleID else {
                    return nil
                }
                return "\(window.windowID): \(window.title ?? "<untitled>")"
            }

        if processWindows.isEmpty {
            throw RecorderError.screenCapturePermission
        }

        throw RecorderError.windowNotFound(
            """
            Timed out waiting for a \(options.bundleID) window whose title contains "\(options.titleContains)".
            Visible windows from that app:
            \(processWindows.joined(separator: "\n"))
            """
        )
    }

    private func startCapture(_ stream: SCStream) async throws {
        try await withCheckedThrowingContinuation { continuation in
            stream.startCapture { error in
                if let error {
                    continuation.resume(throwing: error)
                } else {
                    continuation.resume()
                }
            }
        }
    }

    private func stopCapture(_ stream: SCStream) async throws {
        try await withCheckedThrowingContinuation { continuation in
            stream.stopCapture { error in
                if let error {
                    continuation.resume(throwing: error)
                } else {
                    continuation.resume()
                }
            }
        }
    }

    private func waitForRecordingStart() async throws {
        try await withCheckedThrowingContinuation { continuation in
            self.startContinuation = continuation
        }
    }

    private func waitForRecordingFinish() async throws {
        try await withCheckedThrowingContinuation { continuation in
            self.finishContinuation = continuation
        }
    }

    func recordingOutputDidStartRecording(_ recordingOutput: SCRecordingOutput) {
        print("RECORDING_STARTED duration=\(CMTimeGetSeconds(recordingOutput.recordedDuration))")
        fflush(stdout)
        startContinuation?.resume()
        startContinuation = nil
    }

    func recordingOutput(_ recordingOutput: SCRecordingOutput, didFailWithError error: Error) {
        if let continuation = startContinuation {
            continuation.resume(throwing: error)
            startContinuation = nil
        }
        if let continuation = finishContinuation {
            continuation.resume(throwing: error)
            finishContinuation = nil
        }
    }

    func recordingOutputDidFinishRecording(_ recordingOutput: SCRecordingOutput) {
        print("RECORDING_FINISHED bytes=\(recordingOutput.recordedFileSize)")
        fflush(stdout)
        finishContinuation?.resume()
        finishContinuation = nil
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        if let continuation = startContinuation {
            continuation.resume(throwing: error)
            startContinuation = nil
        }
        if let continuation = finishContinuation {
            continuation.resume(throwing: error)
            finishContinuation = nil
        }
    }
}

@main
struct Main {
    static func main() async {
        do {
            let options = try Options.parse()
            try FileManager.default.createDirectory(at: options.outputURL.deletingLastPathComponent(), withIntermediateDirectories: true)
            let recorder = WindowRecorder(options: options)
            try await recorder.run()
        } catch {
            fputs("ERROR: \(error.localizedDescription)\n", stderr)
            exit(1)
        }
    }
}
