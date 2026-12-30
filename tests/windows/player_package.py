"""A02/D04: offline, interrupted, wrong hash, extra file, retry and tampered installation."""
from pathlib import Path
import hashlib
import json
import os
import tempfile
import zipfile
import win_player


def reject():
    try:
        win_player.prepare(runtime)
    except win_player.PlayerError:
        return
    raise AssertionError("unexpected acceptance")


def pack(entries):
    with zipfile.ZipFile(package, "w") as archive:
        for key, value in entries.items():
            archive.writestr(key, value)


with tempfile.TemporaryDirectory(dir=os.environ["TEMP"]) as folder:
    root = Path(folder)
    runtime = root/"runtime"
    runtime.mkdir()
    package = root/"Dare-player.zip"
    installed = runtime/"player"
    files = {"node.exe": b"node", "chrome-headless-shell.exe": b"chromium", "data/ru.pak": b"ru"}
    manifest = {key: [hashlib.sha256(value).hexdigest(), len(value)] for key, value in files.items()}
    (runtime/"player.json").write_text(json.dumps(manifest), encoding="utf8")
    reject()
    package.write_bytes(b"PK\x03\x04")
    reject()
    pack({**files, "../outside": b"bad"})
    reject()
    pack({**files, "node.exe": b"fake"})
    reject()
    assert not installed.exists() and not (runtime/"outside").exists() and not list(runtime.glob("player-*"))
    pack(files)
    win_player.prepare(runtime)
    package.unlink()
    win_player.prepare(runtime)
    (installed/"node.exe").write_bytes(b"fake")
    reject()
    print("D04 offline, truncated, path, hash, retry and installed tree checks passed")
