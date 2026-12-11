"""Offline tests: no Photos access. Run: python3 -B -m unittest discover -s tests -v"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

TESTS = Path(__file__).resolve().parent
APP = TESTS.parent / "app"
ROTATE = APP / "rotate_photos.py"
SERVER = APP / "server.py"
FAKE = TESTS / "fake_helper.py"
PY = sys.executable


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class RotationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="st-rot-"))
        self.cache = self.tmp / "photos_cache"
        self.cache.mkdir()
        self.status = self.tmp / "status.json"
        self.cfg = self.tmp / "config.json"
        self.helper = self.tmp / "tiles-exporter"
        self.helper.write_text(f'#!/bin/sh\nexec "{PY}" -B "{FAKE}" "$@"\n')
        self.helper.chmod(0o755)
        self.cfg.write_text(json.dumps({
            "photo_folder": str(self.cache),
            "selected_album_names": ["Example"],
            "working_set_size": 5,
            "live_photos": True,
            "min_free_gb_hard_stop": 8,
            "projected_gb_per_item": 0.006,
        }))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_rotate(self, free_gb, helper=True, mode="ok"):
        env = dict(os.environ, SHIFTING_TILES_CONFIG=str(self.cfg),
                   SHIFTING_TILES_STATUS=str(self.status),
                   SHIFTING_TILES_TEST_FREE_GB=str(free_gb),
                   FAKE_MODE=mode)
        if helper:
            env["SHIFTING_TILES_HELPER"] = str(self.helper)
        else:
            env["SHIFTING_TILES_HELPER"] = str(self.tmp / "missing")
        return subprocess.run([PY, "-B", str(ROTATE)], env=env, capture_output=True, text=True)

    def legacy(self, name):
        (self.cache / name).write_bytes(b"old")

    def test_refuses_when_disk_low_and_keeps_old_set(self):
        self.legacy("00001_OLD.jpeg")
        r = self.run_rotate(free_gb=7.5)  # need = 8 + 5*0.006 = 8.03 GB
        self.assertEqual(r.returncode, 3)
        self.assertTrue((self.cache / "00001_OLD.jpeg").exists(), "old set must survive a refused run")
        self.assertEqual(json.loads(self.status.read_text())["state"], "waiting_disk")

    def test_full_rotation_replaces_previous_set(self):
        self.legacy("00001_OLD.jpeg")
        self.legacy("00002_OLD.jpeg")
        r = self.run_rotate(free_gb=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.cache / "00001_OLD.jpeg").exists())
        manifest = json.loads((self.cache / "manifest.json").read_text())
        self.assertTrue(manifest["complete"])
        self.assertEqual(len(manifest["items"]), 5)
        lives = [it for it in manifest["items"] if it["live"]]
        self.assertTrue(lives, "live entries expected")
        for it in lives:
            self.assertTrue((self.cache / it["video"]).exists())
        for it in manifest["items"]:
            self.assertTrue((self.cache / it["image"]).exists())
        self.assertEqual(json.loads(self.status.read_text())["state"], "done")

    def test_partial_stop_keeps_usable_complete_manifest(self):
        r = self.run_rotate(free_gb=30, mode="stop")
        self.assertEqual(r.returncode, 5)
        manifest = json.loads((self.cache / "manifest.json").read_text())
        self.assertTrue(manifest["complete"])
        self.assertEqual(len(manifest["items"]), 2)
        self.assertEqual(json.loads(self.status.read_text())["state"], "partial")

    def test_missing_helper_is_reported_without_deleting(self):
        self.legacy("00001_OLD.jpeg")
        r = self.run_rotate(free_gb=30, helper=None)
        self.assertEqual(r.returncode, 4)
        self.assertTrue((self.cache / "00001_OLD.jpeg").exists())

    def test_no_album_selected(self):
        self.cfg.write_text(json.dumps({"photo_folder": str(self.cache), "selected_album_names": []}))
        r = self.run_rotate(free_gb=30)
        self.assertEqual(r.returncode, 2)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="st-srv-"))
        cls.cache = cls.tmp / "photos_cache"
        cls.cache.mkdir()
        cls.port = free_port()
        cls.cfg = cls.tmp / "config.json"
        cls.cfg.write_text(json.dumps({"port": cls.port, "photo_folder": str(cls.cache),
                                       "tiles_on_screen": 6, "shuffle_photos": False}))
        env = dict(os.environ, SHIFTING_TILES_CONFIG=str(cls.cfg))
        cls.proc = subprocess.Popen([PY, "-B", str(SERVER)], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/api/config", timeout=1)
                break
            except OSError:
                time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=5)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def fixture(self):
        """Known set: item 0 still only, item 1 still + 2048-byte clip."""
        (self.cache / "0001_A.jpg").write_bytes(b"\xff\xd8\xff still")
        (self.cache / "0002_B.jpg").write_bytes(b"\xff\xd8\xff still2")
        (self.cache / "0002_B.mov").write_bytes(bytes(range(256)) * 8)
        self.write_manifest([
            {"image": "0001_A.jpg", "video": None, "live": False},
            {"image": "0002_B.jpg", "video": "0002_B.mov", "live": True},
        ], generated_at=1000.0)

    def get(self, path, headers=None):
        req = urllib.request.Request(self.base + path, headers=headers or {})
        return urllib.request.urlopen(req, timeout=5)

    def write_manifest(self, items, complete=True, generated_at=None):
        (self.cache / "manifest.json").write_text(json.dumps({
            "generated_at": generated_at or time.time(), "complete": complete,
            "albums": ["Example"], "requested": len(items), "items": items}))

    def test_config_layout_defaults_to_six_tiles(self):
        cfg = json.loads(self.get("/api/config").read())
        self.assertEqual((cfg["tile_columns"], cfg["tile_rows"]), (3, 2))
        self.assertEqual(cfg["tiles_on_screen"], 6)
        self.assertFalse(cfg["live_loop"])

    def test_manifest_drives_photos_and_live_flags(self):
        (self.cache / "0001_A.jpg").write_bytes(b"\xff\xd8\xff still")
        (self.cache / "0002_B.jpg").write_bytes(b"\xff\xd8\xff still2")
        (self.cache / "0002_B.mov").write_bytes(bytes(range(256)) * 8)
        self.write_manifest([
            {"image": "0001_A.jpg", "video": None, "live": False},
            {"image": "0002_B.jpg", "video": "0002_B.mov", "live": True},
            {"image": "missing.jpg", "video": None, "live": False},
        ], generated_at=1000.0)
        data = json.loads(self.get("/api/photos").read())
        self.assertEqual(data["total"], 2, "entries with missing files are skipped")
        self.assertEqual(data["live"], [0, 1])
        self.assertEqual(data["generation"], 1000.0)
        self.assertTrue(data["complete"])

    def test_photo_and_video_content_types(self):
        self.fixture()
        r = self.get("/photo/0")
        self.assertEqual(r.headers["Content-Type"], "image/jpeg")
        r = self.get("/video/1")
        self.assertEqual(r.headers["Content-Type"], "video/quicktime")
        self.assertEqual(r.headers["Accept-Ranges"], "bytes")
        self.assertEqual(len(r.read()), 2048)

    def test_video_range_requests(self):
        self.fixture()
        r = self.get("/video/1", headers={"Range": "bytes=0-99"})
        self.assertEqual(r.status, 206)
        self.assertEqual(r.headers["Content-Range"], "bytes 0-99/2048")
        self.assertEqual(len(r.read()), 100)
        r = self.get("/video/1", headers={"Range": "bytes=-16"})
        self.assertEqual(r.status, 206)
        self.assertEqual(len(r.read()), 16)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/video/1", headers={"Range": "bytes=5000-6000"})
        self.assertEqual(ctx.exception.code, 416)

    def test_still_has_no_video_and_unknown_index_is_404(self):
        self.fixture()
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/video/0")
        self.assertEqual(ctx.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/photo/99")
        self.assertEqual(ctx.exception.code, 404)

    def test_loose_files_without_manifest_are_not_shown(self):
        for f in self.cache.glob("*"):
            f.unlink()
        (self.cache / "00001_OLD.jpeg").write_bytes(b"\xff\xd8\xff old album")
        data = json.loads(self.get("/api/photos").read())
        self.assertEqual(data["total"], 0)
        self.assertFalse(data["complete"])
        self.assertIsNone(data["generation"])

    def test_new_generation_is_picked_up(self):
        self.write_manifest([{"image": "0001_A.jpg", "video": None, "live": False}], generated_at=2000.0)
        self.assertEqual(json.loads(self.get("/api/photos").read())["generation"], 2000.0)
        self.write_manifest([{"image": "0001_A.jpg", "video": None, "live": False},
                             {"image": "0002_B.jpg", "video": None, "live": False}],
                            complete=False, generated_at=3000.0)
        data = json.loads(self.get("/api/photos").read())
        self.assertEqual(data["generation"], 3000.0)
        self.assertFalse(data["complete"])
        self.assertEqual(data["total"], 2)

    def test_next_index_and_release(self):
        idx = json.loads(self.get("/api/next").read())["index"]
        self.assertIn(idx, range(0, 2))
        self.get(f"/api/release/{idx}").read()


if __name__ == "__main__":
    unittest.main()
