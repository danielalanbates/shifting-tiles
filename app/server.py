#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Bates / Bates LLC. All rights reserved. See LICENSE.
"""Shifting Tiles photo server (local HTTP on 127.0.0.1).

Serves the working set described by <photo_folder>/manifest.json (written by
tiles-exporter via rotate_photos.py). No manifest means an empty wall.

Endpoints
  /                 index.html
  /api/photos       {total, ready, generation, complete, live[]}
  /api/next         random photo index not currently on screen
  /api/release/N    release index N
  /api/config       display settings (tile_columns/tile_rows derived from tiles_on_screen)
  /photo/N          still image N
  /video/N          Live Photo motion clip N (HTTP Range supported)
"""
import json
import mimetypes
import os
import random
import re
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import unquote

mimetypes.add_type("image/heic", ".heic")
mimetypes.add_type("image/heic", ".HEIC")
mimetypes.add_type("video/quicktime", ".mov")

HERE = Path(__file__).resolve().parent
STATUS_PATH = Path(os.environ.get(
    "SHIFTING_TILES_STATUS",
    Path.home() / "Library" / "Application Support" / "ShiftingTiles" / "rotation_status.json"))
CONFIG_PATH = Path(os.environ.get("SHIFTING_TILES_CONFIG", HERE / "config.default.json"))
HTML_PATH = HERE / "index.html"

# tiles_on_screen -> (columns, rows)
LAYOUTS = {1: (1, 1), 2: (2, 1), 4: (2, 2), 6: (3, 2), 8: (4, 2), 9: (3, 3), 12: (4, 3), 16: (4, 4)}
DEFAULT_TILES = 6

def load_config() -> dict:
    """Defaults from config.default.json, overridden by the user's config file."""
    with open(HERE / "config.default.json", "r") as f:
        cfg = json.load(f)
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r") as f:
            cfg.update(json.load(f))
    return cfg


def layout_for(tiles: int) -> tuple[int, int]:
    return LAYOUTS.get(int(tiles), LAYOUTS[DEFAULT_TILES])


class PhotoCache:
    """Working-set index. Reloads automatically when the manifest changes."""

    def __init__(self):
        self.items: list[tuple[Path, Path | None]] = []  # (still, live_video or None)
        self.generation = None
        self.complete = True
        self.ready = False
        self._key = None
        self._lock = threading.Lock()
        self._reload_hook = None

    def refresh(self, config: dict) -> bool:
        """Re-read the folder if the manifest (or legacy folder) changed. Returns True if reloaded."""
        folder = Path(config["photo_folder"]).expanduser()
        manifest = folder / "manifest.json"
        with self._lock:
            if manifest.exists():
                st = manifest.stat()
                key = ("manifest", st.st_mtime_ns, st.st_size)
            else:
                key = ("none", None, None)
            if key == self._key:
                self.ready = True
                return False
            if manifest.exists():
                items, generation, complete = self._read_manifest(folder, manifest)
            else:
                # No working set yet. Loose files in the folder (e.g. the previous
                # set) are NOT shown: only manifest.json defines what is on screen.
                items, generation, complete = [], None, False
            if config.get("shuffle_photos", True):
                random.shuffle(items)
            self.items = items
            self.generation = generation
            self.complete = complete
            self._key = key
            self.ready = True
            return True

    @staticmethod
    def _read_manifest(folder: Path, manifest: Path):
        try:
            data = json.loads(manifest.read_text())
        except (OSError, ValueError):
            return [], None, False
        items = []
        for entry in data.get("items", []):
            still = folder / entry.get("image", "")
            if not entry.get("image") or not still.is_file():
                continue
            video = None
            if entry.get("video"):
                v = folder / entry["video"]
                if v.is_file():
                    video = v
            items.append((still, video))
        return items, data.get("generated_at"), bool(data.get("complete", True))

    def get(self, index: int):
        with self._lock:
            if 0 <= index < len(self.items):
                return self.items[index]
            return None

    def snapshot(self):
        with self._lock:
            return list(self.items), self.generation, self.complete

    @property
    def total(self) -> int:
        with self._lock:
            return len(self.items)


photo_cache = PhotoCache()
playing_lock = threading.Lock()
playing_indices: set[int] = set()


def get_next_photo_index() -> int:
    with playing_lock:
        total = photo_cache.total
        if total == 0:
            return 0
        for _ in range(50):
            idx = random.randint(0, total - 1)
            if idx not in playing_indices:
                playing_indices.add(idx)
                return idx
        playing_indices.clear()
        idx = random.randint(0, total - 1)
        playing_indices.add(idx)
        return idx


def release_photo_index(idx: int) -> None:
    with playing_lock:
        playing_indices.discard(idx)


def _refresh_quietly():
    """Re-read the working set if the manifest changed (a stat call when it has not)."""
    try:
        photo_cache.refresh(load_config())
    except (OSError, ValueError, KeyError):
        pass


RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


class PhotoServerHandler(BaseHTTPRequestHandler):
    server_version = "ShiftingTiles/1.1"
    sys_version = ""

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    def do_GET(self):
        path = unquote(self.path.split("?", 1)[0])
        try:
            if path in ("/", "/index.html"):
                self._send_bytes(HTML_PATH.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/photos":
                self._api_photos()
            elif path == "/api/next":
                _refresh_quietly()
                self._send_json({"index": get_next_photo_index()})
            elif path.startswith("/api/release/"):
                try:
                    release_photo_index(int(path[len("/api/release/"):]))
                except ValueError:
                    pass
                self._send_bytes(b"", "text/plain")
            elif path == "/api/config":
                self._api_config()
            elif path.startswith("/photo/"):
                self._serve_item(path[len("/photo/"):], video=False)
            elif path.startswith("/video/"):
                self._serve_item(path[len("/video/"):], video=True)
            else:
                self.send_error(404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # never crash the server on one request
            try:
                self.send_error(500, str(exc)[:120])
            except OSError:
                pass

    def _api_photos(self):
        _refresh_quietly()
        items, generation, complete = photo_cache.snapshot()
        try:
            message = json.loads(STATUS_PATH.read_text()).get("message", "")
        except (OSError, ValueError):
            message = ""
        self._send_json({
            "message": message,
            "total": len(items),
            "ready": photo_cache.ready,
            "generation": generation,
            "complete": complete,
            "live": [1 if video else 0 for _, video in items],
        })

    def _api_config(self):
        c = load_config()
        tiles = int(c.get("tiles_on_screen", DEFAULT_TILES))
        cols, rows = layout_for(tiles)
        self._send_json({
            "tiles_on_screen": tiles,
            "tile_columns": cols,
            "tile_rows": rows,
            "swap_interval_ms": c.get("swap_interval_ms", 3000),
            "animation_duration_ms": c.get("animation_duration_ms", 800),
            "background_color": c.get("background_color", "#000000"),
            "live_loop": bool(c.get("live_loop", False)),
        })

    def _serve_item(self, idx_str: str, video: bool):
        try:
            idx = int(idx_str)
        except ValueError:
            return self.send_error(404)
        _refresh_quietly()
        entry = photo_cache.get(idx)
        if not entry:
            return self.send_error(404)
        still, clip = entry
        target = clip if video else still
        if target is None or not target.is_file():
            return self.send_error(404)
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self._send_file(target, ctype)

    # ---- helpers -------------------------------------------------------
    def _send_json(self, data):
        self._send_bytes(json.dumps(data).encode(), "application/json")

    def _send_bytes(self, body: bytes, ctype: str):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, ctype: str):
        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng:
            m = RANGE_RE.match(rng.strip())
            if m and (m.group(1) or m.group(2)):
                s, e = m.group(1), m.group(2)
                if s == "":  # suffix range: last N bytes
                    start = max(0, size - int(e))
                else:
                    start = int(s)
                    end = min(int(e), size - 1) if e else size - 1
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)


def main():
    config = load_config()
    try:
        photo_cache.refresh(config)
    except (OSError, ValueError, KeyError):
        pass
    server = ThreadingHTTPServer(("127.0.0.1", int(config.get("port", 9473))), PhotoServerHandler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
