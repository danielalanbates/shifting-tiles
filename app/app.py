#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Bates / Bates LLC. All rights reserved. See LICENSE.
"""Shifting Tiles menu bar app.

Owns the screen-saver overlay (WKWebView on the local server), the idle watcher,
the album picker and the working-set rotation. Settings live in
~/Library/Application Support/ShiftingTiles/config.json (defaults: config.default.json).
"""
import json
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

LOG_PATH = Path.home() / "Library" / "Logs" / "ShiftingTiles.log"
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(filename=str(LOG_PATH), level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
log = logging.getLogger("ShiftingTiles")

try:
    import Photos
except ImportError:
    Photos = None

try:
    import rumps
    import AppKit
    import Quartz
    from AppKit import NSApplication, NSWindow, NSScreen, NSColor
    from WebKit import WKWebView, WKWebViewConfiguration
    from Foundation import NSURL, NSURLRequest, NSRect, NSPoint, NSSize

    _NSApp = NSApplication.sharedApplication()
    _NSApp.setActivationPolicy_(1)
except ImportError:
    sys.exit(1)

BUNDLE_DIR = Path(__file__).resolve().parent
APP_SUPPORT_DIR = Path.home() / "Library" / "Application Support" / "ShiftingTiles"
CONFIG_PATH = APP_SUPPORT_DIR / "config.json"
ALBUMS_CACHE = APP_SUPPORT_DIR / "albums_cache.json"
STATUS_PATH = APP_SUPPORT_DIR / "rotation_status.json"
SERVER_SCRIPT = BUNDLE_DIR / "server.py"
ROTATE_SCRIPT = BUNDLE_DIR / "rotate_photos.py"
PYTHON_BIN = "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3"
TILE_CHOICES = [1, 2, 4, 6, 8, 9, 12, 16]


def load_config() -> dict:
    with open(BUNDLE_DIR / "config.default.json") as f:
        cfg = json.load(f)
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH) as f:
            cfg.update(json.load(f))
    return cfg


def save_config(config: dict) -> None:
    APP_SUPPORT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    with open(tmp, "w") as f:
        json.dump(config, f, indent=2)
        f.write("\n")
    os.replace(tmp, CONFIG_PATH)


def read_status() -> dict:
    try:
        with open(STATUS_PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


PHOTOS_NOT_DETERMINED, PHOTOS_RESTRICTED, PHOTOS_DENIED = 0, 1, 2
PHOTOS_OK = (3, 4)  # authorized, limited


def request_photos_access():
    """Ask for Photos access from the app itself, so macOS shows its prompt for this bundle.
    Returns the current status (PHAuthorizationStatus raw value, or None without PhotoKit)."""
    if Photos is None:
        log.error("PhotoKit unavailable in the app process")
        return None
    status = Photos.PHPhotoLibrary.authorizationStatusForAccessLevel_(2)  # 2 = read/write
    log.info(f"Photos access status (read/write): {status}")
    if status == PHOTOS_NOT_DETERMINED:
        def answered(new_status):
            log.info(f"Photos access answered: {new_status}")
        Photos.PHPhotoLibrary.requestAuthorizationForAccessLevel_handler_(2, answered)
    return status


class ScreenSaverOverlay:
    def __init__(self, port):
        self.port = port
        self.active = False
        self.windows = []

    def activate(self):
        if self.active:
            return
        self.active = True
        url = NSURL.URLWithString_(f"http://127.0.0.1:{self.port}")
        request = NSURLRequest.requestWithURL_(url)
        for screen in NSScreen.screens():
            frame = screen.frame()
            window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(frame, 0, 2, False)
            window.setLevel_(1000)
            window.setBackgroundColor_(NSColor.blackColor())
            web_config = WKWebViewConfiguration.alloc().init()
            webview = WKWebView.alloc().initWithFrame_configuration_(
                NSRect(NSPoint(0, 0), NSSize(frame.size.width, frame.size.height)), web_config)
            webview.loadRequest_(request)
            window.setContentView_(webview)
            # orderFrontRegardless brings the overlay forward without taking key focus.
            window.orderFrontRegardless()
            self.windows.append(window)

    def deactivate(self):
        for w in self.windows:
            w.orderOut_(None)
        self.windows = []
        self.active = False


class ShiftingTilesApp(rumps.App):
    def __init__(self):
        icon = BUNDLE_DIR / "menu_icon_final.png"
        super().__init__("Tiles", icon=str(icon) if icon.exists() else None,
                         template=True, quit_button=None)
        self.config = load_config()
        self.port = self.config.get("port", 9473)
        self.overlay = ScreenSaverOverlay(self.port)
        self._rotating = False
        self._last_status = None
        self.server_process = None
        self.status_item = rumps.MenuItem("Starting…")
        self._init_on_first_run()
        self._photos_status = request_photos_access()
        self._build_menu()
        self._start_server()
        self._start_rotation("launch")
        rumps.Timer(self._check_idle, 5).start()
        rumps.Timer(self._refresh_status, 5).start()

    # ---- setup ---------------------------------------------------------
    def _init_on_first_run(self):
        """Refresh the album list once if it is missing; save defaults on first run."""
        APP_SUPPORT_DIR.mkdir(parents=True, exist_ok=True)
        if not ALBUMS_CACHE.exists():
            try:
                subprocess.run([PYTHON_BIN, str(BUNDLE_DIR / "refresh_albums.py")],
                               timeout=60, capture_output=True)
            except Exception as e:
                log.error(f"Failed to refresh albums: {e}")
        if not CONFIG_PATH.exists():
            save_config(self.config)
            log.info("First run: saved default config")

    def _start_server(self):
        env = os.environ.copy()
        env["SHIFTING_TILES_CONFIG"] = str(CONFIG_PATH)
        self.server_process = subprocess.Popen([PYTHON_BIN, str(SERVER_SCRIPT)], env=env)

    def _start_rotation(self, reason):
        """Pick a fresh random working set. Runs in the background; one at a time."""
        if self._rotating:
            log.info(f"rotation already running ({reason})")
            return
        self._rotating = True
        self._set_status_line("Preparing photos…")

        def worker():
            env = os.environ.copy()
            env["SHIFTING_TILES_CONFIG"] = str(CONFIG_PATH)
            try:
                proc = subprocess.run([PYTHON_BIN, str(ROTATE_SCRIPT)], env=env,
                                      capture_output=True, text=True, timeout=7200)
                for line in (proc.stdout + proc.stderr).splitlines():
                    log.info(f"rotate: {line}")
                log.info(f"rotation ({reason}) exit {proc.returncode}")
            except Exception as e:
                log.error(f"rotation failed: {e}")
            finally:
                # UI is updated by the main-thread timer, never from this thread.
                self._rotating = False

        threading.Thread(target=worker, daemon=True).start()

    # ---- menu ----------------------------------------------------------
    def _set_status_line(self, text):
        self.status_item.title = text

    def _status_text(self):
        if self._photos_status in (PHOTOS_RESTRICTED, PHOTOS_DENIED):
            return "Allow Photos access: System Settings › Privacy & Security › Photos"
        if self._rotating:
            return "Preparing photos…"
        st = read_status()
        if not st:
            return "No photos yet — choose Reshuffle"
        return st.get("message", "")

    def _refresh_status(self, _):
        text = self._status_text()
        if text != self._last_status:
            self._last_status = text
            self.status_item.title = text

    def _build_menu(self):
        self.menu.clear()
        self.status_item = rumps.MenuItem(self._status_text())
        self._last_status = self.status_item.title
        self.menu.add(self.status_item)
        self.menu.add(rumps.separator)

        self.menu.add(rumps.MenuItem("Reshuffle Photos Now", callback=self._reshuffle))

        album_menu = rumps.MenuItem("Albums")
        selected = self.config.get("selected_album_names", [])
        if ALBUMS_CACHE.exists():
            with open(ALBUMS_CACHE) as f:
                albums = json.load(f)
            for album in albums:
                mark = "✓ " if album["title"] in selected else "   "
                item = rumps.MenuItem(f"{mark}{album['title']} ({album['count']})")
                item._album_title = album["title"]
                item.set_callback(self._toggle_album)
                album_menu.add(item)
        else:
            album_menu.add("Run 'Refresh Album List' first")
        self.menu.add(album_menu)
        self.menu.add(rumps.MenuItem("Refresh Album List", callback=self._refresh_library))

        tiles_menu = rumps.MenuItem("Tiles on Screen")
        current = int(self.config.get("tiles_on_screen", 6))
        for n in TILE_CHOICES:
            item = rumps.MenuItem(f"{'✓ ' if n == current else '   '}{n}", callback=self._set_tiles)
            item._tile_count = n
            tiles_menu.add(item)
        self.menu.add(tiles_menu)

        timeout_menu = rumps.MenuItem("Idle Timeout")
        current_to = self.config.get("idle_timeout_minutes", 10)
        for mins in [2, 5, 10, 15, 30]:
            item = rumps.MenuItem(f"{'✓ ' if current_to == mins else '   '}{mins} minutes")
            item._mins = mins
            item.set_callback(self._set_timeout)
            timeout_menu.add(item)
        self.menu.add(timeout_menu)

        self.menu.add(rumps.separator)
        self.menu.add(rumps.MenuItem("Preview", callback=lambda _: self.overlay.activate()))
        self.menu.add(rumps.MenuItem("Quit", callback=self._quit_app))

    def _toggle_album(self, sender):
        title = sender._album_title
        names = list(self.config.get("selected_album_names", []))
        if title in names:
            names.remove(title)
        else:
            names.append(title)
        self.config["selected_album_names"] = names
        save_config(self.config)
        self._build_menu()

    def _set_tiles(self, sender):
        self.config["tiles_on_screen"] = sender._tile_count
        save_config(self.config)
        self._build_menu()

    def _set_timeout(self, sender):
        self.config["idle_timeout_minutes"] = sender._mins
        save_config(self.config)
        self._build_menu()

    def _reshuffle(self, _):
        self._start_rotation("manual")

    def _refresh_library(self, _):
        rumps.notification("Shifting Tiles", "Refreshing…", "Updating album list from Photos…")
        subprocess.run([PYTHON_BIN, str(BUNDLE_DIR / "refresh_albums.py")], capture_output=True)
        self._build_menu()

    def _check_idle(self, _):
        idle = Quartz.CGEventSourceSecondsSinceLastEventType(
            Quartz.kCGEventSourceStateCombinedSessionState, int(0xFFFFFFFF))
        if self.overlay.active:
            if idle < 1.0:
                self.overlay.deactivate()
        elif idle > self.config.get("idle_timeout_minutes", 10) * 60:
            self.overlay.activate()

    def _quit_app(self, _):
        if self.server_process is not None:
            self.server_process.terminate()
            try:
                self.server_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.server_process.kill()
        rumps.quit_application()


if __name__ == "__main__":
    ShiftingTilesApp().run()
