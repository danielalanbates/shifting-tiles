# Shifting Tiles

A macOS menu bar app that turns the Mac into a photo wall: a grid of tiles that
swap photos with animated transitions. It shows a random working set of photos
from the Photos albums you choose. Live Photos play their motion clip on their tile.

Copyright (c) 2026 Daniel Bates / Bates LLC. All rights reserved.
Licensed under PolyForm Noncommercial 1.0.0 plus a commercial-use rider (see LICENSE).
Contact: help@batesai.org · https://batesai.org

## What it does

| Feature | Behavior |
|---|---|
| Album source | Any Photos album, including iCloud shared albums (read-only) |
| Working set | Each app launch picks a fresh random sample (default 500 photos) |
| Rotation | The previous set's copies are deleted from the app's cache first. Photos library is never changed |
| Live Photos | The paired motion clip plays once over the still (`live_loop` makes it loop) |
| Tiles on Screen | Menu choice: 1, 2, 4, 6, 8, 9, 12, 16. Default 6 (3 x 2) |
| Disk safety | Won't start unless free space covers an 8 GB floor plus the set. Stops at the floor |
| Idle screen | Shows after the idle timeout (2–30 min) or via Preview |

## Layout

| Path | Purpose |
|---|---|
| `app/app.py` | Menu bar app: overlay, idle watcher, album picker, rotation trigger |
| `app/server.py` | Local HTTP server on 127.0.0.1 serving the working set and Live Photo clips |
| `app/index.html` | The tile wall (vanilla JS, no dependencies) |
| `app/rotate_photos.py` | Rotation: free-space guard, delete previous set, run the helper |
| `app/config.default.json` | Defaults. The user's own settings live outside the repo |
| `helper/tiles-exporter/main.swift` | PhotoKit helper: picks random photos, writes originals and Live Photo clips, writes `manifest.json` |
| `bundle/` | Launcher script, Info.plist (bundle id kept so the Photos permission carries over) |
| `scripts/build_app.sh` | Builds `build/Shifting Tiles.app` |
| `tests/` | Offline tests (no Photos access): `python3 -B -m unittest discover -s tests` |
| `AGENTS.md` | Handoff for future AI agents and Muse: constraints, decisions, next steps |
| `STATUS.md` | What is verified and what is not |

## Build and test

```bash
python3 -B -m unittest discover -s tests   # offline tests
scripts/build_app.sh                        # -> build/Shifting Tiles.app
```

Install (see AGENTS.md): quit the running app, archive the old bundle, copy the new one into /Applications, launch once.

## Runtime data

- `~/Library/Application Support/ShiftingTiles/config.json` user settings (album, tiles, sizes)
- `~/Library/Application Support/ShiftingTiles/photos_cache/` working set: copies of photos, `manifest.json`
- `~/Library/Application Support/ShiftingTiles/rotation_status.json` last rotation result, shown in the menu
- `~/Library/Logs/ShiftingTiles.log` app log
