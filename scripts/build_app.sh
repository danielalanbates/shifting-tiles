#!/bin/bash
# Assemble "Shifting Tiles.app" into ./build/ from the repo.
# Usage: scripts/build_app.sh [output_dir]   (default: ./build)
# Does NOT install into /Applications; see AGENTS.md for the install/archive steps.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${1:-$ROOT/build}"
APP="$OUT/Shifting Tiles.app"
RES="$APP/Contents/Resources"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$RES/bin"

# 1. PhotoKit helper (Swift)
swiftc -O "$ROOT/helper/tiles-exporter/main.swift" -o "$RES/bin/tiles-exporter"

# 2. Python app + web UI (no __pycache__)
rsync -a --exclude '__pycache__' "$ROOT/app/" "$RES/"

# 3. Launcher, Info.plist, icon
cp "$ROOT/bundle/ShiftingTiles" "$APP/Contents/MacOS/ShiftingTiles"
chmod +x "$APP/Contents/MacOS/ShiftingTiles"
cp "$ROOT/bundle/Info.plist" "$APP/Contents/Info.plist"
# 4. Embedded copy of Python.app, re-identified as this app. Photos access is checked
#    against the running process's own bundle; the stock Python.app has no usage string,
#    so macOS denied the request without a prompt.
PY_SRC="/Library/Frameworks/Python.framework/Versions/3.14/Resources/Python.app"
PYAPP="$APP/Contents/Frameworks/Python.app"
PL="$PYAPP/Contents/Info.plist"
mkdir -p "$APP/Contents/Frameworks"
cp -R "$PY_SRC" "$PYAPP"
pb_set() { /usr/libexec/PlistBuddy -c "Set :$1 $2" "$PL" 2>/dev/null || /usr/libexec/PlistBuddy -c "Add :$1 string $2" "$PL"; }
pb_set CFBundleIdentifier com.danielbates.shiftingtiles
pb_set CFBundleName "Shifting Tiles"
pb_set CFBundleDisplayName "Shifting Tiles"
pb_set CFBundleIconFile AppIcon
pb_set NSPhotoLibraryUsageDescription "Shifting Tiles reads photos from the album you choose (read-only) to show them as a screen saver."
/usr/libexec/PlistBuddy -c "Add :LSUIElement bool true" "$PL" 2>/dev/null || /usr/libexec/PlistBuddy -c "Set :LSUIElement true" "$PL"
cp "$ROOT/app/AppIcon.icns" "$PYAPP/Contents/Resources/AppIcon.icns"
# Ad-hoc sign without the hardened runtime, so the PSF-signed Python.framework still loads.
codesign --force --sign - --identifier com.danielbates.shiftingtiles "$PYAPP"

echo "built: $APP"
