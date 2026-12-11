# AGENTS.md: handoff for Shifting Tiles

Read this first. It is written so a future AI agent (or Muse) can continue the work.
Copyright (c) 2026 Daniel Bates / Bates LLC. All rights reserved. See LICENSE.

## Non-negotiable constraints

- **Never write to the Photos library.** The helper reads originals only. Never call PhotoKit edit, delete or add APIs. Rotation deletes only files in the app's own `photos_cache`.
- **Disk floor 8 GB, hard stop.** The rotation starts only when free space is at least `min_free_gb_hard_stop + working_set_size * projected_gb_per_item` (8 + 500 x 0.006 = 11 GB). The helper stops at 8 GB. Don't lower either number without the owner's approval.
- **Don't run Photos probes casually.** Opening Photos can launch it. A Photos crash happened on 2026-12-11 (see STATUS.md). Confirm the external volume is mounted and Photos is healthy before any PhotoKit call against the real library.
- **No personal data in the repo.** Album names, paths with user names and the user's settings live in `~/Library/Application Support/ShiftingTiles/config.json`, which is outside the repo. `config.default.json` ships with an empty album list.
- **Code lives in Google Drive** (My Drive/Code/ShiftingTiles). Don't keep the only copy in ~/Downloads. Push to GitHub: `danielalanbates/shifting-tiles`.
- **No GitHub Actions compute.** Build and test on the Mac.
- **Don't auto-open loops.** Rotation runs once per app launch, plus on "Reshuffle Photos Now". Don't add timers that re-export on a schedule.
- **One app instance.** Before launching, check for an existing ShiftingTiles process and quit it.

## Architecture

```
Menu bar app (app.py, Python + rumps + WebKit), run by an embedded Python.app copy in Contents/Frameworks (re-identified so Photos access is checked against this app)
  ├─ overlay: WKWebView -> http://127.0.0.1:9473 (index.html)
  ├─ server.py (child process) reads <photo_folder>/manifest.json
  └─ rotate_photos.py (background, one at a time)
       └─ bin/tiles-exporter (Swift, PhotoKit, read-only on the library)
            writes NNNNN_<uuid>.<ext> stills, NNNNN_<uuid>.mov Live Photo clips,
            and manifest.json after every item (complete:false until the end)
```

Manifest contract (what the server and page rely on):

| Field | Meaning |
|---|---|
| `generated_at` | Run id. A new value with `complete: true` makes open pages reload |
| `complete` | False while the helper runs. Pages show partial sets |
| `items[].image` | Still file name, relative to photo_folder |
| `items[].video` | Live Photo clip name, or null |
| `items[].live` | True when `video` is set |

Server endpoints: `/api/photos`, `/api/next`, `/api/release/N`, `/api/config`, `/photo/N`, `/video/N` (HTTP Range supported).

Layout: `tiles_on_screen` maps to columns x rows in `server.py` (`LAYOUTS`). The default is 6 = 3 x 2.

## Decisions taken without asking (the owner was away)

| Decision | Reason | To change |
|---|---|---|
| Photos only in the working set; videos excluded | "500 random photos" | Filter in `tiles-exporter` (`mediaType == .image`) |
| Rotate on each app launch, plus a manual menu item | "every time it loads" read as app launch. Overlay activation would re-export constantly | Add a call in `app.py` |
| Live Photo plays once, then holds the last frame | Looks like iOS. Loop is a config switch | `live_loop` in config |
| Previous set is deleted before the new one is exported | Matches "delete the last 500 it used"; peak disk stays about one set | Reorder in `rotate_photos.py`, mind the floor |
| Without a manifest the wall is empty, not the old folder | Stops showing the old album | None needed |
| Bundle id is `com.danielbates.shiftingtiles` (was `.fix2` until 2026-12-11) | `.fix2` had a stored Photos denial, so macOS refused to show a prompt. A new id gets a fresh prompt | Changing it again means a new prompt; the old `.fix2` row can be removed in Privacy › Photos |
| Tiles menu values 1, 2, 4, 6, 8, 9, 12, 16 | Covers common grids; 6 is the default | `TILE_CHOICES` in app.py and `LAYOUTS` in server.py |

## How to build, test, install

```bash
cd "<repo>"
python3 -B -m unittest discover -s tests          # offline, must pass
scripts/build_app.sh                               # -> build/Shifting Tiles.app
```

Install (owner-approved steps only):
1. Quit the running app: `pgrep -fl "ShiftingTiles|app.py|server.py"`, then SIGTERM each. Only Shifting Tiles processes.
2. Archive the old bundle: `mv "/Applications/Shifting Tiles.app" "<Drive>/My Drive/Code/_archive-<date>/"`. Keep exactly one live version.
3. Copy the new build to /Applications. Launch once with `open -g`.
4. Check `~/Library/Logs/ShiftingTiles.log` and `rotation_status.json`.

## Current state (end of the 2026-12-11 session)

- 1.1.0 is installed in /Applications. The 1.0.0 original is archived in Drive `_archive-2026-12-11/`.
- The app is waiting for Daniel to click **Allow All Photos** in the macOS prompt. The Photos check runs in an embedded Python.app copy with the app's identity (see STATUS.md).
- The helper was verified on 3 Example photos (originals and Live Photo clips written, read-only).

## Next steps (in order)

1. **Enable Photos access for Shifting Tiles** (Daniel), then "Reshuffle Photos Now". Watch `~/Library/Logs/ShiftingTiles.log` and `rotation_status.json`.
1b. Confirm the free-space stop works (it stops at 8 GB) and that a second rotation deletes the first set.
2. Run the full app: Reshuffle, then open Preview and check tiles, transitions, and Live Photo playback in WKWebView (use the browser tool and close tabs after).
3. Check the legacy screen saver (`~/Library/Screen Savers/Shifting Tiles.saver`) against the new folder. Its index is separate.
4. Tag `v1.1.0` only after steps 1–2 pass. Public releases must be bug free.
5. Optional: a "Keep this set" option, or a faster helper (it now copies full originals).

## Known limits

- Full originals of 500 photos plus clips can take minutes per rotation. Each item is small, but iCloud fetches are slow.
- Free-space guard uses `statvfs` (true free space). Finder's "available" can differ.
- The helper depends on PhotoKit permission for the app bundle. Re-granting may be needed if the bundle id or signature changes.
