"""B07. Use real settings and session selection with synthetic Tor processes."""
from contextlib import contextmanager, nullcontext
import os
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import patch

import quick_app
import bridges
import win_moat
import win_tor
import worker
from model import STATE, bridge_id, load, save
from tor_rescue import Recovery

assert STATE.is_relative_to(Path(os.environ["TEMP"])) and not STATE.exists()
app = quick_app.QGuiApplication([])
active, backup = [f"192.0.2.{n}:443 " + str(n) * 40 for n in (1, 2)]
lines = [active, backup]
cfg = dict(load(), tor=True, warp=False, mode="manual", pool_size=1,
           automatic=lines, bridges=lines, background=False, tun=False)
save(STATE / "settings.json", cfg)
now = int(time.time())
for line in lines:
    bridges.remember(line, dict(ok=True, at=now))
save(STATE / "tor-preferred.json", dict(key=bridges.digest(active), at=now))
backend = quick_app.Backend()
process = SimpleNamespace(poll=lambda: None)
launches = []


@contextmanager
def simulate_tor(args, *, events):
    assert events and args[0] == worker.ROOT / "dare-tor"
    selected = (STATE / "tor/bridges").read_text().splitlines()[1:]
    launches.append(selected)
    if len(launches) == 1:
        assert selected == [active]
        assert backend.saveBridges(backend.withoutBridge(bridges.digest(active)))
        assert not (STATE / "tor-preferred.json").exists()
        bridges.remember(active, dict(ok=True, at=now), generation=cfg["bridge_revision"])
        assert bridges.digest(active) not in load("health.json", {})
    else:
        assert selected == [backup]
        worker.stop.set()
    yield process


with (
    patch.object(worker, "core", return_value=nullcontext(({"listeners": []}, None, process))),
    patch.object(worker, "monitor", return_value=nullcontext()),
    patch.object(worker, "telemetry", return_value=nullcontext()),
    patch.object(worker, "watch", return_value=nullcontext()),
    patch.object(win_moat, "supply", return_value=nullcontext()),
    patch.object(worker, "child", simulate_tor),
):
    worker.session(cfg)
assert launches == [[active], [backup]]
worker.stop.clear()
assert Recovery(load(), time.monotonic()).selected == [backup]
with patch.object(win_moat, "fetch", return_value=[active, backup]):
    win_moat.replenish(worker.stop, manual=True)
assert load()["bridges"] == [backup] and bridge_id(active) in load()["removed"]
assert backend.saveBridges("\n".join(lines))
assert load()["bridges"] == lines and bridge_id(active) not in load()["removed"]
print("Simulated Tor: active removal, backup selection, delayed health, reload, reissue and manual return OK")

# B08. Exercise the actual pool selector and Windows torrc generator, without
# connecting to fixture addresses or counting an unverified bridge as healthy.
rows = [f"192.0.2.{n}:443 " + str(n) * 40 for n in range(1, 6)]
for size in range(1, 5):
    current = dict(load(), bridges=rows, automatic=rows, disabled=[], pool_size=size)
    save(STATE / "settings.json", current)
    save(STATE / "health.json", {bridges.digest(b): dict(at=now, ok=True) for b in rows})
    chosen = bridges.select_pool(current)
    assert len(set(chosen)) == size
    failed = chosen[0]
    bridges.remember(failed, dict(at=now+1, ok=False, independent=True))
    selected = bridges.select_pool(current)
    assert len(set(selected)) == size and failed not in selected
    assert set(chosen[1:]).issubset(selected)
    worker.tor_args(current, selected=selected)
    config = win_tor.config(STATE / "tor", 24991, "manual", size)
    assert [s[7:] for s in config.splitlines() if s.startswith("Bridge ")] == selected
    plan = Recovery(current, time.monotonic())
    assert plan.selected == selected
    assert plan.update(True, 0, {}, time.monotonic()) is None
    assert plan.selected == selected
    if size > 1:
        assert len(plan.exited(time.monotonic())) == 1
    print("B08 pool", size, "reserve, retained healthy peers and Windows torrc OK")
