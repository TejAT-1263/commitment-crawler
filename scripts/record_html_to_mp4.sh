#!/bin/zsh
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  scripts/record_html_to_mp4.sh /absolute/path/to/file.html /absolute/path/to/output.mp4 [duration_seconds]

Environment overrides:
  CC_WIDTH=1920
  CC_HEIGHT=1080
  CC_FPS=30
  CC_PRELOAD_MS=1800
  CC_BUNDLE_ID=com.google.Chrome
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

if [[ $# -lt 2 ]]; then
  usage >&2
  exit 1
fi

HTML_PATH="$1"
OUTPUT_PATH="$2"
DURATION="${3:-31}"
WIDTH="${CC_WIDTH:-1920}"
HEIGHT="${CC_HEIGHT:-1080}"
FPS="${CC_FPS:-30}"
PRELOAD_MS="${CC_PRELOAD_MS:-1800}"
BUNDLE_ID="${CC_BUNDLE_ID:-com.google.Chrome}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
BUILD_DIR="$ROOT_DIR/.build"
RECORDER_SRC="$SCRIPT_DIR/cc_window_recorder.m"
RECORDER_BIN="$BUILD_DIR/cc-window-recorder"
CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

if [[ ! -f "$HTML_PATH" ]]; then
  echo "HTML file not found: $HTML_PATH" >&2
  exit 1
fi

if [[ ! -x "$CHROME_BIN" ]]; then
  echo "Google Chrome not found at $CHROME_BIN" >&2
  exit 1
fi

mkdir -p "$BUILD_DIR" "$(dirname "$OUTPUT_PATH")"

if [[ ! -x "$RECORDER_BIN" || "$RECORDER_SRC" -nt "$RECORDER_BIN" ]]; then
  echo "Compiling ScreenCaptureKit recorder..."
  clang \
    -fobjc-arc \
    -framework AppKit \
    -framework AVFoundation \
    -framework CoreMedia \
    -framework CoreVideo \
    -framework ScreenCaptureKit \
    "$RECORDER_SRC" \
    -o "$RECORDER_BIN"
fi

ABS_HTML="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$HTML_PATH")"
ABS_OUTPUT="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$OUTPUT_PATH")"
HTML_URL="$(python3 -c 'import pathlib,sys; print(pathlib.Path(sys.argv[1]).resolve().as_uri())' "$ABS_HTML")"
HTML_URL_JS="$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$HTML_URL")"
HOLD_TITLE="CC_CAPTURE_HOLD_$$"
TMP_DIR="$(mktemp -d /tmp/cc-html-capture.XXXXXX)"
HOLD_HTML="$TMP_DIR/hold.html"
PROFILE_DIR="$TMP_DIR/chrome-profile"
CHROME_LOG="$TMP_DIR/chrome.log"

cleanup() {
  if [[ -n "${CHROME_PID:-}" ]]; then
    kill "$CHROME_PID" >/dev/null 2>&1 || true
    wait "$CHROME_PID" >/dev/null 2>&1 || true
  fi
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

cat > "$HOLD_HTML" <<EOF
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>${HOLD_TITLE}</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    html, body {
      margin: 0;
      width: 100%;
      height: 100%;
      background: #000;
      overflow: hidden;
      display: flex;
      align-items: center;
      justify-content: center;
      color: #888;
      font: 600 20px -apple-system, BlinkMacSystemFont, sans-serif;
    }
  </style>
</head>
<body>
  Preparing capture...
  <script>
    setTimeout(() => location.replace(${HTML_URL_JS}), ${PRELOAD_MS});
  </script>
</body>
</html>
EOF

echo "Launching clean Chrome app window..."
"$CHROME_BIN" \
  --user-data-dir="$PROFILE_DIR" \
  --no-first-run \
  --no-default-browser-check \
  --disable-default-apps \
  --disable-sync \
  --new-window \
  --app="file://$HOLD_HTML" \
  --window-size="${WIDTH},${HEIGHT}" \
  --window-position=0,0 \
  --autoplay-policy=no-user-gesture-required \
  --disable-background-timer-throttling \
  --disable-renderer-backgrounding \
  --disable-infobars \
  --hide-crash-restore-bubble \
  --disable-features=ChromeWhatsNewUI \
  --force-device-scale-factor=1 \
  --high-dpi-support=1 \
  --test-type \
  >"$CHROME_LOG" 2>&1 &
CHROME_PID=$!

sleep 0.4

echo "Recording exact Chrome window to $ABS_OUTPUT"
"$RECORDER_BIN" \
  --bundle-id "$BUNDLE_ID" \
  --window-title "$HOLD_TITLE" \
  --process-id "$CHROME_PID" \
  --output "$ABS_OUTPUT" \
  --duration "$DURATION" \
  --width "$WIDTH" \
  --height "$HEIGHT" \
  --fps "$FPS" \
  --timeout "20"

echo "Saved MP4: $ABS_OUTPUT"
