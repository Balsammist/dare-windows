"""A05/P02. An occupied loopback port must not interrupt the existing owner."""
import os
from pathlib import Path
import socket
import threading
import time

import quick_app as q
import worker


def wait_until(predicate):
    deadline = time.monotonic() + 8
    while not predicate():
        assert time.monotonic() < deadline
        app.processEvents()
        time.sleep(.02)


assert q.STATE.is_relative_to(Path(os.environ["TEMP"])) and not q.STATE.exists()
app = q.QGuiApplication([])
q.STATE.mkdir(parents=True, mode=0o700)
editor = q.Backend()
notices = []
editor.notice.connect(notices.append)
assert editor.config["listeners"] == [True, False, False]
assert not any(row["name"].endswith("Port") for row in worker.profile(q.load(), "test")["listeners"])
q.save(q.STATE / "settings.json", {"tor_port": 9050, "automatic": []})
assert q.load()["tor_listener"] and not q.load()["warp_listener"]
assert editor.ports("24930", "9050", "24937", False, False)
assert 9050 not in worker.reserved_ports(q.load())
assert q.tor_proxy_port(q.load()) == q.load()["port"] + 1
assert editor.ports("24930", "9050", "24937"), notices
assert q.load()["tor_port"] == 9050
assert next(item["port"] for item in worker.profile(q.load(), "fixture")["listeners"]
            if item["name"] == "TorPort") == 9050
assert editor.ports("2077", "24910", "24911")
assert not editor.ports("24930", "24931", "24937")
assert not editor.ports("24930", "9050", "9050")
assert not editor.ports("24930", "0", "24937")
print("Offline Tor 9050 and range including 2080 saved. Internal collisions and invalid ports rejected")
for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
    with socket.socket(type=kind) as owner, socket.socket(type=kind) as client:
        owner.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        owner.bind(("127.0.0.1", 0))
        owner.settimeout(3)
        client.settimeout(3)
        if kind == socket.SOCK_STREAM:
            owner.listen()
        address = owner.getsockname()
        cfg = dict(q.load(), port=min(address[1], 65525), tor=True, warp=False, tun=False)
        if address[1] > 65525:
            cfg.update(port=24930, tor_port=address[1])
        q.save(q.STATE / "settings.json", cfg)
        backend = q.Backend()
        backend.notice.connect(notices.append)
        backend.runner = threading.current_thread()
        try:
            baseline = dict(cfg, port=24930, tor_port=24936, warp_port=24937)
            q.save(q.STATE / "settings.json", baseline)
            assert not backend.ports("24930", str(address[1]), "24937")
            assert str(address[1]) in notices[-1] and q.load() == baseline
        finally:
            backend.runner = None
            q.save(q.STATE / "settings.json", cfg)
        try:
            backend.toggle()
            wait_until(lambda: backend.network["phase"] == "error")
            assert worker.snapshot("status.json")["error"] == "port"
            assert "Порт занят" in backend.network["detail"]
            client.connect(address)
            client.sendall(b"test")
            if kind == socket.SOCK_STREAM:
                with owner.accept()[0] as peer:
                    assert peer.recv(4) == b"test"
            else:
                assert owner.recv(4) == b"test"
            print(kind.name, "port conflict reported, original owner reachable")
        finally:
            backend.shutdown()
            wait_until(lambda: backend.runner is None)
        assert not (q.STATE / "routing.json").exists()

# No use of real excluded ranges or changes to the Windows TCP/IP stack.
from unittest.mock import patch

def deny(*args):
    exc=PermissionError(13, "bind refused")
    exc.port=24930
    exc.winerror=10013
    worker.stop.set()
    raise exc

with patch.object(worker,"session",side_effect=deny):
    worker.stop.clear()
    worker.wake.set()
    worker.run_sessions()
    status=worker.snapshot("status.json")
    assert status["error"]=="port" and status["blocked_port"]==24930
print("Windows reserved or exclusive bind diagnosed with port number")
