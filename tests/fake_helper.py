#!/usr/bin/env python3
"""Stand-in for tests/bin tiles-exporter. Follows the same file/manifest contract without
touching Photos. FAKE_MODE: ok (default) | stop (exit 5 after 2 items) | none (exit 6)."""
import json
import os
import sys
import time
import uuid

args = sys.argv[1:]
opts = {"--album": [], "--count": "0", "--out": "", "--min-free-gb": "8"}
i = 1  # skip "export"
live = False
while i < len(args):
    a = args[i]
    if a == "--live":
        live = True
        i += 1
    elif a in opts and isinstance(opts[a], list):
        opts[a].append(args[i + 1]); i += 2
    else:
        opts[a] = args[i + 1]; i += 2

out = opts["--out"]
count = int(opts["--count"])
mode = os.environ.get("FAKE_MODE", "ok")
os.makedirs(out, exist_ok=True)
generated = time.time()
items = []

def write_manifest(complete):
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump({"generated_at": generated, "complete": complete,
                   "albums": opts["--album"], "requested": count, "items": items}, f)

write_manifest(False)
limit = 2 if mode == "stop" else count
if mode == "none":
    write_manifest(True)
    sys.exit(6)
for n in range(1, min(count, 50) + 1):
    if len(items) >= limit:
        break
    uid = str(uuid.uuid4()).upper()
    stem = f"{n:04d}_{uid}"
    img = f"{stem}.jpg"
    with open(os.path.join(out, img), "wb") as f:
        f.write(b"\xff\xd8\xff" + os.urandom(64))
    vid = None
    if live and n % 2 == 0:
        vid = f"{stem}.mov"
        with open(os.path.join(out, vid), "wb") as f:
            f.write(os.urandom(4096))
    items.append({"id": uid, "image": img, "video": vid, "live": vid is not None})
    write_manifest(False)
    print(f"[{len(items)}/{count}] {img}", file=sys.stderr)
write_manifest(True)
sys.exit(5 if mode == "stop" else 0)
