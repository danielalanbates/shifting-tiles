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
echo "built: $APP"
