# Status

Last updated 2026-12-11. Version 1.1.0 is installed in /Applications. It is not released (no tag) and is blocked on one Photos permission (see Blocked).

## Verified

| Check | Result |
|---|---|
| Offline tests (13): rotation guards, replacement, partial stop, missing helper, manifest, live flags, content types, Range requests, 416/404, generation change, no display without a manifest | PASS (`python3 -B -m unittest discover -s tests`) |
| `tiles-exporter` on the live Example album, `--count 3 --live --seed 7`, into a scratch folder | PASS. Wrote a 2301x1536 JPG, a 2048x2048 JPG and a 1537x2049 HEIC, plus a 960x720 H.264/AAC `.mov` for the Live Photo. Manifest `complete: true`. Read-only on the library |
| Browser test of the tile wall (synthetic fixtures, 6 tiles, 2 Live Photo clips, served by the built bundle's server) | PASS. 3x2 grid, stills shown, clips playing and fading in, no console errors. Screenshot in the session scratch folder |
| `app.py`, `server.py`, `rotate_photos.py` compile; `index.html` script passes `node --check` | PASS |
| Installed bundle | Info.plist valid, version 1.1.0, `bin/tiles-exporter` present |

## Photos permission (needs Daniel's click)

- Root cause found: macOS checks Photos access against the running process's own bundle. The app ran under the stock Python.app (org.python.python), which has no Photos usage string, so the request was denied without a prompt. Changing only the bundle id did not help (2026-12-11 10:25).
- Fix in 1.1.0 build: an embedded copy of Python.app inside Shifting Tiles.app, re-identified as com.danielbates.shiftingtiles, with the usage string, ad-hoc signed without hardened runtime. The launcher runs that copy.
- Verified 10:27: macOS showed the prompt "Allow 'Shifting Tiles.app' to access your photo library?" with **Allow All Photos** / **Don't Allow**. The app is waiting for the answer. I did not click either button.
- Next (Daniel): click **Allow All Photos**, then choose **Reshuffle Photos Now** from the menu. If the wall says "Waiting for disk space", free space until it reaches 11 GB.
- Follow-up: the app requests read/write access but only reads. Switch to read-only (access level 1) in a later build, which will show the prompt again.

## Consequences of the first launch (please review)

- The rotation deleted the **85 files of the old "Old Example" set** from the app's cache, as designed ("delete the previous set"). Those were copies made by the app. Old Example is no longer in the Photos library, so these may have been the only copies. The Photos library itself was not touched.
- The wall is empty until the permission is granted and a rotation succeeds. The wall shows the reason.

## Incidents and risks

- **2026-12-11 09:44 Photos crashed (SIGBUS).** Crash report: the backing volume of the Photos SQLite WAL was force-unmounted. The library lives on the external drive, which is mounted now. My AppleScript and PhotoKit probes had launched Photos at 09:40. The cause is not confirmed.
- **Free space** fluctuated between 9.4 GB and 12 GB today. The start guard is 11 GB (8 GB floor + 500 x 0.006 GB). Real use will be closer to 1 GB for 500 photos plus clips (test files: about 0.5–1.6 MB each).
- **Shared albums are not reachable through Photos AppleScript.** The old exporter could never export the Example album. Rotation now uses PhotoKit.
- **Legacy screen saver** at `~/Library/Screen Savers/Shifting Tiles.saver` (Feb 2026, separate binary) reads `photos_cache` through its own SQLite index. Not changed. Check it still works with the new folder.
