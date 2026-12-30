"""T03/S01. Real background queues and settings, synthetic probe and telemetry inputs."""
import io
import json
import os
from pathlib import Path
import threading
import time
from unittest.mock import patch

import bridges
import quick_app as q
import traffic
import worker


def wait_for(predicate, seconds=6):
    deadline = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < deadline, "queue timeout"
        app.processEvents()
        time.sleep(.02)
    app.processEvents()


assert q.STATE.is_relative_to(Path(os.environ["TEMP"])) and not q.STATE.exists()
app = q.QGuiApplication([])
cfg = dict(q.load(), tor=True, warp=False, tun=False, history=True, background=True, zones=False)
q.save(q.STATE / "settings.json", cfg)
backend = q.Backend()
rows = [f"192.0.2.{n}:443 {n:040x}" for n in range(1, 26)]
seen = []
gate = threading.Event()
failures = []


def probe(line, cancel, timeout):
    seen.append(line)
    while not gate.wait(.02):
        if cancel.is_set():
            break
    return dict(ok=True, at=int(time.time()), ms=12)


with patch.object(worker, "inspect_bridge", probe):
    backend.ping()
    assert not backend.batch
    assert backend.saveBridges("\n".join(rows))
    backend.bridge(bridges.digest(rows[-1]), False)
    gate.set()
    backend.ping()
    wait_for(lambda: not backend.batch)
    assert seen == rows[:-1]
    backend.pingBridge(bridges.digest(rows[-1]), True)
    wait_for(lambda: not backend.batch)
    assert seen == rows and rows[-1] in q.load()["disabled"]
    print("T03 empty, 24 enabled, explicit disabled probe OK", flush=True)
    q.save(q.STATE / "health.json", {})
    gate.clear()
    seen.clear()
    backend.ping()
    wait_for(lambda: len(seen) == 1)
    backend.ping()
    wait_for(lambda: not backend.batch)
    assert len(seen) == 1 and not q.load("health.json") and not (q.STATE/"testing.json").exists()
    print("T03 batch cancellation OK", flush=True)
    seen.clear()
    assert backend.saveBridges(rows[0])
    with bridges.watch(q.load(), probe):
        wait_for(lambda: seen)
        backend.pingBridge(bridges.digest(rows[0]), False)
        assert backend.batch
        time.sleep(.25)
        gate.set()
        wait_for(lambda: not backend.batch)
        assert seen == [rows[0]]
    print("T03 one shared probe for concurrent checks OK", flush=True)
    q.save(q.STATE / "health.json", {})
    gate.clear()
    seen.clear()
    backend.ping()
    wait_for(lambda: seen)
    backend.shutdown()
    if backend.batch or (q.STATE / "testing.json").exists():
        failures.append("shutdown returned before probe cleanup")
    wait_for(lambda: not backend.batch)

blocked = threading.Event()
release = threading.Event()
count = 0


def control(path, stream=False):
    global count
    if stream:
        return io.BytesIO()
    count += 1
    if count == 2:
        blocked.set()
        assert release.wait(6)
    connection = dict(id="fixture", chains=["Tor"], metadata=dict(
        host="private.example", inboundPort=cfg["port"], network="tcp", destinationPort=443))
    return json.dumps(dict(downloadTotal=100, uploadTotal=50, connections=[connection]))


backend.runner = threading.current_thread()
worker.stop.clear()
try:
    with traffic.telemetry(cfg, control, {}):
        try:
            wait_for(blocked.is_set)
            backend.poll()
            assert backend.network["recent"]
            backend.clearTraffic()
            if backend.network["recent"]:
                failures.append("old history still displayed on clear")
        finally:
            release.set()
        wait_for(lambda: (q.STATE / "traffic.json").exists())
        backend.poll()
        if backend.network["recent"]:
            failures.append("late snapshot restored cleared history")
        wait_for(lambda: not (q.STATE / "clear").exists())
        backend.poll()
        assert not backend.network["recent"]
finally:
    backend.runner = None
assert not failures, failures
print("T03 shutdown and S01 history clear during an outstanding sample OK")

# D03. Simulate the clock across midnight without changing Windows time.
now = int(time.mktime((2026, 12, 29, 0, 5, 0, 0, 0, -1)))
keys = ("Proxy", "Tor.tcp", "Primary.tcp", "Primary.udp", "Backup.tcp", "Backup.udp")
rows = [[now-offset, now-offset, "on", dict.fromkeys(keys, value), {"Web": route}]
        for offset, value, route in ((86500, True, "expired"), (2700, True, "Tor"),
                                     (1800, False, "Primary"), (900, "off", "Tor"))]
q.save(q.STATE / "history.json", rows)
with patch.object(time, "time", return_value=now):
    restarted = q.Backend()
    assert 0 <= restarted.network["percent"] <= 100, "timeline refresh changed Tor progress"
    assert [(e["before"],e["after"]) for e in restarted.network["events"]] == [
        ("Основной WARP", "Tor"), ("Tor", "Основной WARP")]
    assert q.route_changes(rows[:2], now) == []
    assert not q.route_changes([rows[1], [now-1200,now-1200,"off",{},{}],rows[-1]], now)
    changes = q.route_changes([[now-20,now-15,"on",{},{"Discord":"Primary","Telegram":"Primary"}],
                               [now-5,now,"on",{},{"Discord":"REJECT","Telegram":"REJECT"}]], now)
    assert len(changes) == 1 and changes[0]["blocked"] and "Discord" in changes[0]["groups"]
    assert len(restarted.network["timeline"]) == 6
    for line in restarted.network["timeline"]:
        assert line["cells"] == [3]*92 + [0, 1, 2, 3]
        assert line["coverage"] == "50.0%   ·   охват 2.1%"
with patch.object(time, "time", return_value=now+86400):
    restarted.timelineTime = 0
    restarted.poll()
    assert all(line["cells"] == [3]*96 for line in restarted.network["timeline"])
    assert not restarted.network["events"]
print("D03 six timelines, four states, midnight, restart and expiry OK")
q.save(q.STATE / "history.json", [[now-i, now-i, "on", {"Proxy": bool(i%2)}, {}]
                                  for i in range(4200, 0, -1)])
with patch.object(time, "time", return_value=now):
    worker.history({"tests": {"Proxy": {"ok": True}}})
assert len(q.load("history.json")) == 4096
print("D03 history bounded to 4096 records")

# Multiple samples can share a cell with a subsequent manual disconnect.
point = [now-70, now-70, "on", {"Proxy": True}, {}]
failure = [now-60, now-60, "on", {"Proxy": False}, {}]
off = [now-30, now-30, "off", {}, {}]
assert q.buckets([point, off], "Proxy", now)[0][-1] == 0
assert q.buckets([point, failure, off], "Proxy", now)[0][-1] == 1
old_generation = worker._history_generation
with patch.object(worker, "clear_history", side_effect=PermissionError):
    restarted.clearAvailability()
    assert len(q.load("history.json")) == 4096
restarted.clearAvailability()
assert not restarted.network["events"]
assert all(row["cells"] == [3] * 96 for row in restarted.network["timeline"])
worker.history({"tests": {"Proxy": {"ok": False}}}, generation=old_generation)
assert not (q.STATE / "history.json").exists()
worker.history({"tests": {"Proxy": {"ok": True}}}, generation=worker._history_generation)
assert len(q.load("history.json")) == 1
print("D03 mixed intervals, clearing during measurement and fresh history OK")
