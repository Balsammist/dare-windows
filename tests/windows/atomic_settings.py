"""A04. Stop only the isolated writer between fsync and replacement."""
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import quick_app as q
import model
from win_platform import PREFIX, wireguard_keypair


def stop_writer(tmp, dest):
    assert Path(tmp).parent == q.STATE and dest == settings
    assert Path(tmp).read_bytes().startswith(PREFIX)
    os._exit(73)


settings = q.STATE / "settings.json"
assert os.name == "nt" and q.STATE.is_relative_to(Path(os.environ["TEMP"]))
if sys.argv[1:] == ["--isolated-writer"]:
    assert q.STATE == Path(os.environ["DARE_ATOMIC_STATE"]) and settings.exists()
    with patch.object(model, "replace_state", stop_writer):
        q.save(settings, dict(q.load(), port=24998))
    raise AssertionError("Expected writer exit")

assert not q.STATE.exists()
app = q.QGuiApplication([])
private, public = wireguard_keypair()
raw = (f"[Interface]\nPrivateKey = {private.decode()}\nAddress = 192.0.2.1/32\n"
       f"[Peer]\nPublicKey = {public}\nEndpoint = 192.0.2.2:942\nAllowedIPs = 0.0.0.0/0\n")
cfg = dict(q.load(), profiles={"Primary": raw}, warp=True, tun=False, port=24990)
q.validate(cfg)
q.save(settings, cfg)
old = settings.read_bytes()
assert old.startswith(PREFIX) and private not in old
before = set(q.STATE.iterdir())
env = dict(os.environ, LOCALAPPDATA=os.environ["TEMP"], DARE_ATOMIC_STATE=str(q.STATE))
writer = subprocess.run([sys.executable, "-B", "-X", "utf8", __file__, "--isolated-writer"],
                        env=env, creationflags=subprocess.CREATE_NO_WINDOW, timeout=20)
assert writer.returncode == 73 and settings.read_bytes() == old and q.load() == cfg
leftover = set(q.STATE.iterdir()) - before
assert len(leftover) == 1
temp = leftover.pop()
assert temp.read_bytes().startswith(PREFIX) and private not in temp.read_bytes()
print("Writer interrupted after fsync. Original intact, temporary file protected", temp.name, flush=True)
temp.unlink()
working = q.STATE / "working.json"
q.save(working, cfg)
q.save(settings, dict(cfg, warp=False, profiles={}))
backend = q.Backend()
assert backend.previewRestore() and backend.restoreWorking()
assert q.load()["profiles"] == cfg["profiles"] and q.load()["warp"]
assert all(private not in file.read_bytes() for file in q.STATE.iterdir() if file.is_file())
print("DPAPI working profile restored without plaintext key")
stored = settings.read_bytes()
working.write_bytes(working.read_bytes()[:16])
assert not backend.previewRestore() and not backend.restoreWorking()
assert settings.read_bytes() == stored
print("Truncated backup rejected, active settings unchanged")
