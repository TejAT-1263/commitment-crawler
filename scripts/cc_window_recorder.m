#import <AppKit/AppKit.h>
#import <AVFoundation/AVFoundation.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#import <Foundation/Foundation.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>

static NSString *const CCDefaultBundleID = @"com.google.Chrome";

@interface CCOptions : NSObject
@property (nonatomic, copy) NSString *bundleID;
@property (nonatomic, copy) NSString *titleContains;
@property (nonatomic) pid_t processID;
@property (nonatomic, copy) NSURL *outputURL;
@property (nonatomic) NSTimeInterval duration;
@property (nonatomic) NSInteger width;
@property (nonatomic) NSInteger height;
@property (nonatomic) NSInteger fps;
@property (nonatomic) NSTimeInterval timeout;
+ (nullable instancetype)parseWithArgc:(int)argc argv:(const char * _Nonnull [_Nonnull])argv error:(NSError **)error;
@end

@implementation CCOptions

+ (NSError *)usageError:(NSString *)message {
    NSString *usage = [NSString stringWithFormat:
        @"%@\nUsage: cc_window_recorder --window-title <title> --output <path> --duration <seconds> --width <px> --height <px> --fps <n> [--bundle-id <id>] [--timeout <seconds>]",
        message];
    return [NSError errorWithDomain:@"CCWindowRecorder" code:64 userInfo:@{NSLocalizedDescriptionKey: usage}];
}

+ (nullable instancetype)parseWithArgc:(int)argc argv:(const char * _Nonnull [_Nonnull])argv error:(NSError **)error {
    NSMutableDictionary<NSString *, NSString *> *values = [NSMutableDictionary dictionary];

    for (int i = 1; i < argc; i += 2) {
        if (i + 1 >= argc) {
            if (error) *error = [self usageError:[NSString stringWithFormat:@"Missing value for %s", argv[i]]];
            return nil;
        }

        NSString *key = [NSString stringWithUTF8String:argv[i]];
        if (![key hasPrefix:@"--"]) {
            if (error) *error = [self usageError:[NSString stringWithFormat:@"Unexpected argument: %@", key]];
            return nil;
        }
        NSString *value = [NSString stringWithUTF8String:argv[i + 1]];
        values[[key substringFromIndex:2]] = value;
    }

    NSString *(^required)(NSString *) = ^NSString *(NSString *key) {
        NSString *value = values[key];
        return value.length > 0 ? value : nil;
    };

    NSString *titleContains = values[@"window-title"] ?: @"";
    NSString *processID = values[@"process-id"];
    NSString *output = required(@"output");
    NSString *duration = required(@"duration");
    NSString *width = required(@"width");
    NSString *height = required(@"height");
    NSString *fps = required(@"fps");
    if (((!titleContains || titleContains.length == 0) && (!processID || processID.length == 0))
        || !output || !duration || !width || !height || !fps) {
        if (error) *error = [self usageError:@"Missing one or more required arguments."];
        return nil;
    }

    CCOptions *options = [CCOptions new];
    options.bundleID = values[@"bundle-id"] ?: CCDefaultBundleID;
    options.titleContains = titleContains;
    options.processID = values[@"process-id"] ? (pid_t)values[@"process-id"].intValue : 0;
    options.outputURL = [NSURL fileURLWithPath:output].URLByStandardizingPath;
    options.duration = duration.doubleValue;
    options.width = width.integerValue;
    options.height = height.integerValue;
    options.fps = fps.integerValue;
    options.timeout = values[@"timeout"] ? values[@"timeout"].doubleValue : 20.0;

    if (options.duration <= 0 || options.width <= 0 || options.height <= 0 || options.fps <= 0) {
        if (error) *error = [self usageError:@"Duration, width, height, and fps must all be positive numbers."];
        return nil;
    }

    return options;
}

@end

@interface CCWindowRecorder : NSObject <SCRecordingOutputDelegate, SCStreamDelegate>
@property (nonatomic, strong) CCOptions *options;
@property (nonatomic, strong) SCStream *stream;
@property (nonatomic, strong) SCRecordingOutput *recordingOutput;
@property (nonatomic, strong) NSError *recordingError;
@property (nonatomic) BOOL recordingFinished;
@property (nonatomic) dispatch_semaphore_t startSemaphore;
@property (nonatomic) dispatch_semaphore_t finishSemaphore;
- (instancetype)initWithOptions:(CCOptions *)options;
- (BOOL)run:(NSError **)error;
@end

@implementation CCWindowRecorder

- (instancetype)initWithOptions:(CCOptions *)options {
    self = [super init];
    if (self) {
        _options = options;
        _startSemaphore = dispatch_semaphore_create(0);
        _finishSemaphore = dispatch_semaphore_create(0);
    }
    return self;
}

- (BOOL)run:(NSError **)error {
    SCWindow *window = [self waitForTargetWindow:error];
    if (!window) return NO;

    fprintf(stdout, "MATCHED_WINDOW id=%u title=%s\n",
            window.windowID,
            (window.title ?: @"<untitled>").UTF8String);
    fflush(stdout);

    SCContentFilter *filter = [[SCContentFilter alloc] initWithDesktopIndependentWindow:window];
    SCStreamConfiguration *config = [self makeStreamConfiguration];
    SCRecordingOutputConfiguration *recordingConfig = [self makeRecordingConfiguration];

    self.recordingOutput = [[SCRecordingOutput alloc] initWithConfiguration:recordingConfig delegate:self];
    self.stream = [[SCStream alloc] initWithFilter:filter configuration:config delegate:self];

    NSError *addError = nil;
    if (![self.stream addRecordingOutput:self.recordingOutput error:&addError]) {
        if (error) *error = addError ?: [NSError errorWithDomain:@"CCWindowRecorder"
                                                            code:70
                                                        userInfo:@{NSLocalizedDescriptionKey: @"Failed to attach recording output."}];
        return NO;
    }

    if (![self startCapture:error]) return NO;
    if (![self waitForSemaphore:self.startSemaphore timeout:10 label:@"recording start" error:error]) return NO;

    [NSThread sleepForTimeInterval:self.options.duration];

    if (!self.recordingFinished) {
        if (![self stopCapture:error]) return NO;
        if (![self waitForSemaphore:self.finishSemaphore timeout:15 label:@"recording finish" error:error]) return NO;
    }

    if (self.recordingError) {
        if (error) *error = self.recordingError;
        return NO;
    }

    return YES;
}

- (SCStreamConfiguration *)makeStreamConfiguration {
    SCStreamConfiguration *config = [SCStreamConfiguration new];
    config.width = (size_t)self.options.width;
    config.height = (size_t)self.options.height;
    config.minimumFrameInterval = CMTimeMake(1, (int32_t)self.options.fps);
    config.pixelFormat = kCVPixelFormatType_32BGRA;
    config.scalesToFit = YES;
    config.preservesAspectRatio = YES;
    config.showsCursor = NO;
    if (@available(macOS 15.0, *)) {
        config.showMouseClicks = NO;
        config.captureResolution = SCCaptureResolutionBest;
        config.shouldBeOpaque = YES;
    }
    config.queueDepth = 8;
    config.backgroundColor = CGColorCreateGenericGray(0.0, 1.0);
    config.capturesAudio = YES;
    config.sampleRate = 48000;
    config.channelCount = 2;
    config.excludesCurrentProcessAudio = NO;
    if (@available(macOS 14.0, *)) {
        config.ignoreShadowsSingleWindow = YES;
        config.ignoreGlobalClipSingleWindow = YES;
    }
    return config;
}

- (SCRecordingOutputConfiguration *)makeRecordingConfiguration API_AVAILABLE(macos(15.0)) {
    SCRecordingOutputConfiguration *config = [SCRecordingOutputConfiguration new];
    config.outputURL = self.options.outputURL;
    config.videoCodecType = AVVideoCodecTypeH264;
    config.outputFileType = AVFileTypeMPEG4;
    return config;
}

- (SCWindow *)waitForTargetWindow:(NSError **)error {
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:self.options.timeout];

    while ([deadline timeIntervalSinceNow] > 0) {
        __block SCShareableContent *content = nil;
        __block NSError *fetchError = nil;
        dispatch_semaphore_t semaphore = dispatch_semaphore_create(0);

        [SCShareableContent getShareableContentExcludingDesktopWindows:NO
                                                   onScreenWindowsOnly:YES
                                                     completionHandler:^(SCShareableContent *shareableContent, NSError *captureError) {
            content = shareableContent;
            fetchError = captureError;
            dispatch_semaphore_signal(semaphore);
        }];

        dispatch_semaphore_wait(semaphore, DISPATCH_TIME_FOREVER);
        if (fetchError) {
            if (error) *error = fetchError;
            return nil;
        }

        SCWindow *match = [self bestMatchingWindowFromContent:content];
        if (match) return match;

        [NSThread sleepForTimeInterval:0.2];
    }

    if (error) {
        *error = [NSError errorWithDomain:@"CCWindowRecorder"
                                     code:69
                                 userInfo:@{NSLocalizedDescriptionKey:
                                    [NSString stringWithFormat:@"Timed out waiting for %@ window title containing \"%@\".",
                                     self.options.bundleID, self.options.titleContains]}];
    }
    return nil;
}

- (SCWindow *)bestMatchingWindowFromContent:(SCShareableContent *)content {
    SCWindow *best = nil;
    CGFloat bestArea = 0;

    for (SCWindow *window in content.windows) {
        SCRunningApplication *app = window.owningApplication;
        if (!app) continue;
        if (self.options.processID > 0) {
            if (app.processID != self.options.processID) continue;
        } else {
            if (![app.bundleIdentifier isEqualToString:self.options.bundleID]) continue;
        }
        if (!window.isOnScreen) continue;
        if (self.options.titleContains.length > 0) {
            NSString *title = window.title ?: @"";
            if ([title rangeOfString:self.options.titleContains].location == NSNotFound) continue;
        }

        CGFloat area = window.frame.size.width * window.frame.size.height;
        if (!best || area > bestArea) {
            best = window;
            bestArea = area;
        }
    }

    return best;
}

- (BOOL)startCapture:(NSError **)error {
    __block NSError *startError = nil;
    dispatch_semaphore_t semaphore = dispatch_semaphore_create(0);
    [self.stream startCaptureWithCompletionHandler:^(NSError *captureError) {
        startError = captureError;
        dispatch_semaphore_signal(semaphore);
    }];
    dispatch_semaphore_wait(semaphore, DISPATCH_TIME_FOREVER);

    if (startError) {
        if (error) *error = startError;
        return NO;
    }
    return YES;
}

- (BOOL)stopCapture:(NSError **)error {
    __block NSError *stopError = nil;
    dispatch_semaphore_t semaphore = dispatch_semaphore_create(0);
    [self.stream stopCaptureWithCompletionHandler:^(NSError *captureError) {
        stopError = captureError;
        dispatch_semaphore_signal(semaphore);
    }];
    dispatch_semaphore_wait(semaphore, DISPATCH_TIME_FOREVER);

    if (stopError) {
        NSString *message = stopError.localizedDescription ?: @"";
        if ([message containsString:@"already stopped"] || [message containsString:@"does not exist"]) {
            return YES;
        }
        if (error) *error = stopError;
        return NO;
    }
    return YES;
}

- (BOOL)waitForSemaphore:(dispatch_semaphore_t)semaphore timeout:(NSTimeInterval)timeout label:(NSString *)label error:(NSError **)error {
    long result = dispatch_semaphore_wait(semaphore, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(timeout * NSEC_PER_SEC)));
    if (result != 0) {
        if (error) {
            *error = [NSError errorWithDomain:@"CCWindowRecorder"
                                         code:71
                                     userInfo:@{NSLocalizedDescriptionKey:
                                        [NSString stringWithFormat:@"Timed out waiting for %@.", label]}];
        }
        return NO;
    }
    return YES;
}

- (void)recordingOutputDidStartRecording:(SCRecordingOutput *)recordingOutput {
    fprintf(stdout, "RECORDING_STARTED duration=%.3f\n", CMTimeGetSeconds(recordingOutput.recordedDuration));
    fflush(stdout);
    dispatch_semaphore_signal(self.startSemaphore);
}

- (void)recordingOutputDidFinishRecording:(SCRecordingOutput *)recordingOutput {
    self.recordingFinished = YES;
    fprintf(stdout, "RECORDING_FINISHED bytes=%ld\n", (long)recordingOutput.recordedFileSize);
    fflush(stdout);
    dispatch_semaphore_signal(self.finishSemaphore);
}

- (void)recordingOutput:(SCRecordingOutput *)recordingOutput didFailWithError:(NSError *)error {
    self.recordingError = error;
    dispatch_semaphore_signal(self.startSemaphore);
    dispatch_semaphore_signal(self.finishSemaphore);
}

- (void)stream:(SCStream *)stream didStopWithError:(NSError *)error {
    if (!self.recordingFinished) {
        self.recordingError = error;
    }
    dispatch_semaphore_signal(self.startSemaphore);
    dispatch_semaphore_signal(self.finishSemaphore);
}

@end

int main(int argc, const char * argv[]) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        if (@available(macOS 15.0, *)) {
            NSError *error = nil;
            CCOptions *options = [CCOptions parseWithArgc:argc argv:argv error:&error];
            if (!options) {
                fprintf(stderr, "ERROR: %s\n", error.localizedDescription.UTF8String);
                return 1;
            }

            [[NSFileManager defaultManager] createDirectoryAtURL:[options.outputURL URLByDeletingLastPathComponent]
                                     withIntermediateDirectories:YES
                                                      attributes:nil
                                                           error:nil];

            CCWindowRecorder *recorder = [[CCWindowRecorder alloc] initWithOptions:options];
            if (![recorder run:&error]) {
                fprintf(stderr, "ERROR: %s\n", error.localizedDescription.UTF8String);
                return 1;
            }
            return 0;
        } else {
            fprintf(stderr, "ERROR: ScreenCaptureKit recording output requires macOS 15.0 or newer.\n");
            return 1;
        }
    }
}
