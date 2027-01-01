"""B05. No external requests or changes to Windows time and interfaces."""
import os
from pathlib import Path
import threading
import time
from unittest.mock import patch

import quick_app as q
import bridges
import win_moat as source
import worker
from model import STATE, load, save

assert os.name == "nt" and STATE.is_relative_to(Path(os.environ["TEMP"])) and not STATE.exists()
STATE.mkdir(parents=True)
line = "192.0.2.1:443 " + "A" * 40
cfg = dict(load(), bridges=[line], automatic=[], background=True,
           mode="smart", bridge_transport="obfs4", tun=False, warp=False)
save(STATE / "settings.json", cfg)
gui = q.QGuiApplication([])
backend = q.Backend()
failures = []


def check(name, condition):
    print(name, "OK" if condition else "FAIL", flush=True)
    if not condition:
        failures.append(name)


def wait_until(predicate, timeout=6):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(.05)
    return False


def offline(*args):
    raise RuntimeError("нет соединения")


def late_network():
    with patch.object(source, "fetch", side_effect=offline) as fetch, source.supply():
        assert wait_until(lambda: load("source.json", {}).get("failures") == 1)
        backend.poll()
        check("Offline cause visible", "нет соединения" in backend.network["source"])
        fetch.side_effect = None
        fetch.return_value = ["192.0.2.2:443 " + "B" * 40]
        source.network_changed.set()
        assert wait_until(lambda: len(load()["bridges"]) == 2)
        source.network_changed.set()
        time.sleep(2.3)
        check("Network return and duplicate signal", fetch.call_count == 2)


def blocked(cfg, transport, cancel):
    entered.set()
    assert cancel.wait(5)
    raise InterruptedError


def source_session(cfg, lease=None):
    with source.supply():
        worker.stop.wait(12)


with patch.object(source.subprocess, "Popen", side_effect=AssertionError("no external processes")):
    late_network()
    save(STATE / "source.json", {})
    entered = threading.Event()
    with patch.object(source, "fetch", side_effect=blocked) as fetch, patch.object(worker, "session", source_session):
        backend.toggle()
        runner = backend.runner
        try:
            assert entered.wait(4)
            backend.poll()
            check("Pending request visible", "Запрос Tor Project" in backend.network["source"])
        finally:
            backend.toggle()
            runner.join(5)
        assert not runner.is_alive()
        backend.poll()
        check("Stopped source no longer shown as pending", "Запрос Tor Project" not in backend.network["source"])
        check("No duplicate after cancellation", fetch.call_count == 1 and not source.fetch_lock.locked())
    save(STATE / "source.json", {})
    with patch.object(source, "fetch", side_effect=offline):
        delays = [source.replenish(threading.Event()) for _ in range(4)]
        check("Source backoff", all(base < value <= base + 30 for value, base in zip(delays, (60,120,240,480))))
    with patch.object(source, "fetch", side_effect=RuntimeError("HTTP 429")) as fetch:
        source.replenish(threading.Event())
        source.replenish(threading.Event(), manual=True)
        check("HTTP 429 respected", fetch.call_count == 1)
        with patch.object(source, "time", wraps=time) as clock:
            clock.time.return_value = time.time() - 86400
            delay = source.replenish(threading.Event())
            check("Clock rollback keeps bounded rate limit", 0 < delay <= 3600 and fetch.call_count == 1)
            clock.time.return_value += 3601
            source.replenish(threading.Event())
            check("Source resumes when limit expires", fetch.call_count == 2)
    with patch.object(source.subprocess, "Popen") as proc:
        curl = proc.return_value.__enter__.return_value
        curl.returncode = 60
        curl.communicate.return_value = (b"", None)
        try:
            source.request("{}", "obfs4", "", threading.Event())
        except RuntimeError as exc:
            check("TLS clock hint", "часы" in str(exc))
        else:
            raise AssertionError("TLS error expected")
        proc.reset_mock()
        cancelled = threading.Event()
        cancelled.set()
        try:
            source.request("{}", "obfs4", "", cancelled)
        except InterruptedError:
            pass
        check("Cancelled before spawn", not proc.called)

key = bridges.digest(line)
now = int(time.time())
before = dict(at=now+86400, next=now+88200, ok=True, missed=1, retries=1, paused=False)
save(STATE / "health.json", {key: before})
save(STATE / "settings.json", cfg)
probes = []


def inspect(*args, **kwargs):
    probes.append(1)
    return dict(at=int(time.time()), ok=False, independent=False)


with bridges.watch(cfg, inspect):
    wait_until(lambda: len(probes) > 0, 2.5)
check("Bridge checked after clock rollback", len(probes) == 1)
row = load("health.json")[key]
check("No offline penalty", all(row[k] == before[k] for k in ("paused", "missed", "retries")))
check("Offline retry scheduled", now+300 <= row["next"] < now+315)

# B06. A late success must not override a manual disable or release a paused
# bridge while an earlier generation is still being tested.
paused = dict(at=now-86401, next=now-1, paused=True, observed=86400, missed=6, ok=False)
save(STATE / "health.json", {key: paused})
entered.clear()
release = threading.Event()


def delayed_success(line, cancel, timeout):
    entered.set()
    assert release.wait(5)
    return dict(at=int(time.time()), ok=True)


with bridges.watch(cfg, delayed_success):
    try:
        assert entered.wait(4)
        backend.bridge(key, False)
        assert line in load()["disabled"]
    finally:
        release.set()
    assert wait_until(lambda: not (STATE / "testing.json").exists())
check("Late success ignored after manual disable", load("health.json")[key] == paused)
check("Disabled bridge excluded after reload", not bridges.select_pool(load()))
backend.bridge(key, True)
check("Re-enabled paused bridge awaits confirmation", not bridges.select_pool(load()))
bridges.check_one(line, delayed_success, threading.Event(), background=True)
check("Confirmed bridge returns on probation", load("health.json")[key]["recovering"]
      and bridges.select_pool(load()) == [line])
assert not failures, failures
