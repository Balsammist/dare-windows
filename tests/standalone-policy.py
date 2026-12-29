"""Offline Windows policy fixtures. Run with an isolated state directory on either OS."""
import json
import time
from threading import Event
from unittest.mock import patch

from availability import buckets
from bridges import assessment, digest, observe_interval, remember, select_pool
from model import STATE, load, save, bridge_changes, validate
from win_moat import decode, replenish, clean_env

STATE.mkdir(parents=True, exist_ok=True)
assert not (STATE/"settings.json").exists()
a = "webtunnel 192.0.2.1:443 " + "A"*40 + " url=https://example.org/bridge"
b = a.replace("192.0.2.1", "192.0.2.2")
c = b.replace("A"*40, "C"*40)
payload = lambda rows: json.dumps({"settings":[{"bridges":{"type":"webtunnel","bridge_strings":rows}}]}).encode()
assert decode(payload([a,a]), "webtunnel") == [a]
for data in (b'{}', b'!', b' '*32769, payload([]), payload([a,"bad"]), payload([a+"\nSocksPort 1"])):
    try:
        decode(data,"webtunnel")
    except ValueError:
        continue
    raise AssertionError
assert not any(k.lower().endswith("_proxy") for k in clean_env())
cfg = dict(load(), bridge_transport="webtunnel", mode="manual", tor=False)
validate(cfg)
assert bridge_changes(cfg,[a,b])["bridges"] == [b]
cfg.update(bridge_changes(cfg,[a,c]))
cfg.update(disabled=[a])
assert bridge_changes(cfg,[b,c],replace=True)["disabled"]==[b]
cfg.update(bridge_changes(cfg,[c],replace=True))
cfg.update(mode="smart",tor=True)
save(STATE/"settings.json",cfg)
with patch("win_moat.fetch",return_value=[b,c]):
    replenish(Event())
assert load()["bridges"]==[c]
remember(a,dict(ok=True,at=1))
assert digest(a) not in load("health.json",{})
cfg.update(bridge_changes(cfg,[a]))
cfg["bridge_revision"]=1
save(STATE/"settings.json",cfg)
remember(a,dict(ok=True,at=1),generation=0)
assert digest(a) not in load("health.json",{})
print("Moat limits, identity, deleted versions, disable, delayed response, explicit re-import OK")

# A new batch is not proof of connectivity. Do not wait ten minutes
# with no verified bridges or ignore a rate limit after partial success.
fresh = a.replace("A"*40, "D"*40)
for working, delay in [(0, 120), (1, 600)]:
    save(STATE/"settings.json",cfg)
    with patch("win_moat.reserve",return_value=working), patch("win_moat.fetch",return_value=[fresh]), \
            patch("win_moat.random.randint",return_value=9):
        assert replenish(Event()) == delay+9
        assert load("source.json",{})["retry"] >= int(time.time())+delay
save(STATE/"settings.json",dict(cfg,bridge_transport="auto"))
with patch("win_moat.fetch",side_effect=[[fresh],RuntimeError("HTTP 429")]) as fetch:
    assert replenish(Event()) >= 3600
    assert replenish(Event(),manual=True) > 3500
    assert fetch.call_count == 2
save(STATE/"settings.json",cfg)
print("Bootstrap retry, reserve and rate limit OK")

row = {}
def fail(t, independent=True):
    global row
    row = assessment(row, dict(at=t,ok=False,independent=independent))

fail(1)
assert row["next"]==301
fail(301)
assert row["next"]==1201
fail(1201)
assert row["next"]==3001 and row["missed"]==1
for i in range(1,6):
    fail(1+i*1800)
assert row["missed"]==6 and not row.get("paused")
row["observed"]=86340
fail(86400)
assert not row.get("paused")
save(STATE/"health.json",{digest(a):row})
for seconds in (3600,-1,121):
    observe_interval(seconds)
assert load("health.json")[digest(a)]==row
observe_interval(60)
row=load("health.json")[digest(a)]
assert row["observed"]==86400 and not row.get("paused")
fail(90000,False)
assert not row.get("paused")
fail(92000)
assert row["paused"] and row["next"]==92000+21600
save(STATE/"health.json",{digest(a):row})
assert select_pool(cfg)==[c]
fail(row["next"])
assert row["next"]==row["at"]+86400
row = assessment(row,dict(at=200000,ok=True))
assert row["recovering"] and not row["paused"] and row["missed"]==0
row = assessment(row,dict(at=200300,ok=True))
assert not row["recovering"]
print("Independent failures, retries, 23:59/24h, sleep, time jump, restart, probation OK")

now=int(time.time())
rows=[[now-1800,now-1800,"on",{"Proxy":True},{}],
      [now-900,now-900,"on",{"Proxy":False},{}],
      [now,now,"off",{},{}]]
assert buckets(rows,"Proxy",now)[0][-4:]==[3,0,1,2]
assert buckets([],"Proxy",now)[0]==[3]*96
print("Four history states, empty timeline OK")

# Exercise the actual encrypted reader on Windows, and a sharing violation
# fixture on POSIX. A persistent denial must not become default settings.
import model
from types import SimpleNamespace
locked = PermissionError("sharing")
locked.winerror = 32
file = STATE / "settings.json"
stored = file.read_bytes()
with patch.object(model,"os",SimpleNamespace(name="nt")), \
        patch.object(model,"reveal", create=True, return_value=b"{}") as reveal:
    with patch.object(type(file), "read_bytes", side_effect=[locked, stored]):
        assert model.read_state(file) == "{}"
        reveal.assert_called_once_with(file,stored)
    with patch.object(type(file),"read_bytes",side_effect=locked):
        try:
            model.read_state(file)
        except PermissionError:
            pass
        else:
            raise AssertionError("Persistent access denial was ignored")
print("Transient and persistent state contention OK")

from bridges import bootstrap_error
assert bootstrap_error({}, False) == "Tor не начал подключение"
assert "не подтверждена" in bootstrap_error(dict(percent=2),False)
assert "Нет связи" in bootstrap_error(dict(percent=2),True)
assert "30%" in bootstrap_error(dict(stage="bootstrap", percent=30),False)
assert "процесс" in bootstrap_error(dict(stage="failed", percent=50),False).lower()
print("Bootstrap probe reasons OK")

from win_tor import default_bridges, preferred_batch, remember_batch
catalog = dict(snowflake=["s1", "s2"], obfs4=["o1","o2","o3"], meek=["m"])
assert [default_bridges(catalog, "smart", 2, n) for n in range(6)] == [
    ["s1","s2"], ["o1","o2"], ["s1","s2"], ["o3"], ["m"], ["s1","s2"]]
assert default_bridges(dict(catalog,snowflake=[]),"smart",2,0)==["o1","o2"]
assert default_bridges(catalog,"obfs4",1,0)==["o1"]
save(STATE/"tor-batch.json", dict(pool=2,index=2,at=int(time.time())))
assert preferred_batch(2)==0
remember_batch(2,1)
assert preferred_batch(2)==1 and preferred_batch(3)==0
print("Smart first transport, fallback and batch migration OK")

# A failed fresh transport should not monopolize the single inspection slot.
import bridges

for passed, order in [(False, [0, 2, 1, 3]), (True, [0, 1, 2, 3])]:
    lines = ["webtunnel a", "webtunnel b", "obfs4 c", "obfs4 d"]
    cfg = dict(mode="smart", automatic=lines, bridges=lines, disabled=[], background=False)
    health = {}
    visited = []
    done = Event()

    def inspect_next(line, inspect, cancel, background):
        visited.append(lines.index(line))
        health[digest(line)] = {"next": time.time() + 300}
        if len(visited) == len(lines):
            cancel.set()
            done.set()
        return {"ok": passed}

    with patch.object(bridges, "load", side_effect=lambda *args: health if args else cfg), \
            patch.object(bridges, "check_one", inspect_next):
        with bridges.watch(cfg, None):
            assert done.wait(12)
    assert visited == order, visited
print("Fresh automatic transport ordering OK")
