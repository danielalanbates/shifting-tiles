#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Bates / Bates LLC. All rights reserved. See LICENSE.
"""Rotate the Shifting Tiles working set.

Each run:
  1. checks free disk space (refuses to start below hard_stop + working_set * per_item),
  2. deletes the PREVIOUS working set from the app's photos_cache folder
     (only files the app wrote: manifest.json and NNNNN_* copies),
  3. runs tiles-exporter to copy a fresh random sample from the selected album(s).

It never modifies, deletes or adds anything in the Photos library.
Exit codes: 0 ok, 2 no album selected, 3 waiting for disk space,
            4 helper missing, 5 helper error/partial (manifest still usable).
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_SUPPORT = Path.home() / "Library" / "Application Support" / "ShiftingTiles"
CONFIG_PATH = Path(os.environ.get("SHIFTING_TILES_CONFIG", APP_SUPPORT / "config.json"))
STATUS_PATH = Path(os.environ.get("SHIFTING_TILES_STATUS", APP_SUPPORT / "rotation_status.json"))
HELPER = Path(os.environ.get("SHIFTING_TILES_HELPER", HERE / "bin" / "tiles-exporter"))
TEST_FREE_GB = os.environ.get("SHIFTING_TILES_TEST_FREE_GB")  # tests only

LEGACY_RE = re.compile(r"^\d{5}_.*\.(jpe?g|png|heic|heif|mov)$", re.IGNORECASE)


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def load_config() -> dict:
    with open(HERE / "config.default.json") as f:
        cfg = json.load(f)
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH) as f:
            cfg.update(json.load(f))
    return cfg


def write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)


def set_status(state: str, message: str, **extra) -> None:
    write_json_atomic(STATUS_PATH, {"state": state, "message": message,
                                    "updated": time.time(), **extra})
    log(f"[{state}] {message}")


def free_gb(path: Path) -> float:
    if TEST_FREE_GB:
        return float(TEST_FREE_GB)
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize / 1e9


def clear_previous_set(cache: Path) -> int:
    removed = 0
    for f in cache.iterdir():
        if f.is_file() and (f.name == "manifest.json" or LEGACY_RE.match(f.name)):
            try:
                f.unlink()
                removed += 1
            except OSError as exc:
                log(f"could not delete {f.name}: {exc}")
    return removed


def finalize_manifest(cache: Path) -> int:
    manifest = cache / "manifest.json"
    if not manifest.exists():
        return 0
    data = json.loads(manifest.read_text())
    data["complete"] = True
    write_json_atomic(manifest, data)
    return len(data.get("items", []))


def main() -> int:
    cfg = load_config()
    cache = Path(cfg["photo_folder"]).expanduser()
    albums = cfg.get("selected_album_names") or []
    if not albums:
        set_status("idle", "No album selected")
        return 2

    n = int(cfg["working_set_size"])
    hard = float(cfg["min_free_gb_hard_stop"])
    per_item = float(cfg["projected_gb_per_item"])
    need = hard + n * per_item

    if not HELPER.exists():
        set_status("error", f"Helper missing: {HELPER}")
        return 4

    cache.mkdir(parents=True, exist_ok=True)
    free = free_gb(cache)
    if free < need:
        set_status("waiting_disk",
                   f"Waiting for disk space: {free:.1f} GB free, need {need:.1f} GB "
                   f"(hard stop {hard:g} GB + {n} photos)")
        return 3

    removed = clear_previous_set(cache)
    log(f"removed {removed} files from the previous working set (Photos library untouched)")
    set_status("running", f"Picking {n} photos from {', '.join(albums)}")

    cmd = [str(HELPER), "export"]
    for a in albums:
        cmd += ["--album", a]
    cmd += ["--count", str(n), "--out", str(cache), "--min-free-gb", f"{hard:g}"]
    if cfg.get("live_photos", True):
        cmd.append("--live")

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=int(cfg.get("rotation_timeout_s", 3600)))
        for line in (proc.stderr or "").splitlines():
            log(f"tiles-exporter: {line}")
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        rc = -1
        log("tiles-exporter timed out; keeping what was copied")
    except OSError as exc:
        set_status("error", f"Could not start tiles-exporter: {exc}")
        return 4

    count = finalize_manifest(cache)
    if rc == 0:
        set_status("done", f"{count} photos loaded from {', '.join(albums)}", count=count)
        return 0
    messages = {3: "Allow Photos access: System Settings › Privacy & Security › Photos",
                4: "No album matched",
                5: "Stopped at the free-space floor", 6: "Nothing could be exported", -1: "Timed out"}
    set_status("partial" if count else "error",
               f"{messages.get(rc, f'helper exit {rc}')}; {count} photos available", count=count)
    return 5


if __name__ == "__main__":
    sys.exit(main())
