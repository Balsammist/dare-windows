"""Offline Windows tests using disposable keys, simulated registration and no public network."""

import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

assert os.name == "nt"
fixture = TemporaryDirectory(prefix="Dare-WARP-")
os.environ["LOCALAPPDATA"] = fixture.name
import quick_app as app
from model import STATE, SLOTS, load, save, wg, profile
from worker import observe, routes
from win_platform import wireguard_keypair, PREFIX
import actions
import worker


def check_recovery_conflicts():
    original = load()
    data = {"listeners": [{"name": "Primary", "port": 24972}]}
    endpoint = ("192.0.2.123", 942)
    with patch.object(worker, "discover", return_value=[endpoint]), ThreadPoolExecutor(2) as pool:
        for conflict in ("bridge", "port", "profile"):
            cfg = load()
            newer = dict(cfg)
            if conflict == "bridge":
                newer.update(bridges=["192.0.2.11:443 " + "A" * 40], bridge_revision=cfg["bridge_revision"] + 1)
            elif conflict == "port":
                newer["port"] += 10
            else:
                newer["profiles"] = {"Backup": cfg["profiles"]["Backup"]}
            def switch(*args):
                save(STATE / "settings.json", newer)
            with patch.object(worker, "measure", return_value=dict(ok=True, received=3, sent=3)):
                result = worker.renew(cfg, ["Primary"], switch, data, pool)
            if conflict == "bridge":
                assert result == "verified", result
                assert load()["bridges"] == newer["bridges"]
                assert load()["bridge_revision"] == newer["bridge_revision"]
                assert load("before-recovery.json") == newer
                assert wg(load()["profiles"]["Primary"], "Primary")["server"] == endpoint[0]
                assert cfg["bridges"] == original["bridges"]
            else:
                assert result == "cancelled" and load() == newer
            save(STATE / "settings.json", original)
    print("B04 simulated bridge refresh preserved, port and profile conflicts cancelled")

STATE.mkdir(parents=True)
save(STATE / "settings.json", load())
gui = app.QGuiApplication([])
backend = app.Backend()
private, public = wireguard_keypair()
assert len(base64.b64decode(private)) == len(base64.b64decode(public)) == 32
assert wireguard_keypair()[1] != public
original = load()
device = dict(id="example", token="test-fixture", config={"test": True})
response = dict(
    warp_enabled=True,
    config=dict(
        client_id="AQID",
        peers=[dict(public_key=public)],
        interface=dict(addresses=dict(v4="192.0.2.5", v6="2001:db8::1")),
    ),
)

with (
    patch("actions.warp_endpoints",return_value=[]),
    patch("register_warp.request", side_effect=[device, RuntimeError("WARP PATCH returned HTTP 503"), response]) as request,
    patch("actions.inspect_warp", return_value={"tcp": dict(ok=True), "udp": dict(ok=False)}),
):
    try:
        actions.create_device("Primary")
        raise AssertionError("No consent")
    except PermissionError:
        pass
    request.assert_not_called()
    try:
        actions.create_device("Primary", True)
        raise AssertionError("Activation should fail")
    except actions.Problem as error:
        assert actions.pending_activation() and "503" in str(error)
    try:
        actions.create_device("Primary", True, resume=True)
        raise AssertionError("STUN should fail")
    except actions.Problem as error:
        assert "UDP" in str(error)
    assert [item.args[0] for item in request.call_args_list] == ["POST", "PATCH", "PATCH"]
    assert all(
        not item.kwargs.get("proxy") and item.kwargs["direct"]
        for item in request.call_args_list
    )
    assert load() == original
    raw = actions.pending_candidate()
    assert raw
    for name in ["candidate.conf", "key", "registration.json"]:
        (file,) = (STATE / "devices").glob("*/" + name)
        assert file.read_bytes().startswith(PREFIX)
print("OpenSSL provider, explicit consent, simulated registration, STUN rejection and DPAPI OK")

assert (STATE/"warp-draft.json").read_bytes().startswith(PREFIX)
assert raw not in (STATE/"warp-check.json").read_text("utf8")
with patch("actions.inspect_warp",return_value=dict(tcp=dict(ok=False),udp=dict(ok=False))):
    try:
        actions.retry_draft("Primary",True)
        raise AssertionError("unverified HTTPS accepted")
    except actions.Problem:
        assert load()==original and not actions.draft_info()["tcp"]
with patch("actions.inspect_warp",return_value=dict(tcp=dict(ok=True),udp=dict(ok=False))):
    try:
        actions.accept("Primary",raw)
        raise AssertionError("missing consent")
    except actions.Problem:
        assert load()==original and actions.draft_info()["tcp"]
    actions.retry_draft("Primary",True)
    assert load()["udp_unconfirmed"]==["Primary"]
    worker.confirm_udp(load(),["Primary"])
    assert not load()["udp_unconfirmed"]
    assert not (STATE/"warp-draft.json").exists()
with patch.object(worker,"stun",side_effect=[OSError(),dict(received=2,sent=3,median=20)]) as calls:
    report=worker.check_udp(24972)
    assert report["ok"] and calls.call_args_list[0].args[1]!=calls.call_args_list[1].args[1]
print("Encrypted draft, explicit TCP consent, HTTPS recheck and independent STUN fallback OK")

with patch("actions.inspect_warp", return_value={"tcp": dict(ok=True), "udp": dict(ok=True)}):
    actions.accept("Primary", raw)
    assert not load()["udp_unconfirmed"]
    assert not backend.isolatedKey(raw)
    assert actions.pending_candidate() is None
    secondary = raw.replace(wg(raw, "Primary")["private-key"], private.decode())
    actions.accept("Backup", secondary)
    assert set(load()["profiles"]) == set(SLOTS)
    for tor_on in (True, False):
        for warp_on in (True, False):
            sample = dict(load(), tor=True, warp=True, tor_listener=tor_on, warp_listener=warp_on)
            data = profile(sample, "fixture")
            listeners = {item["name"] for item in data["listeners"]}
            assert ("TorPort" in listeners) == tor_on and ("WarpPort" in listeners) == warp_on
            assert {"Tor", "Primary", "Backup"} <= listeners
    print("All four Tor/WARP listener combinations preserve internal probes")
    check_recovery_conflicts()
    data = profile(dict(load(), tor=True, warp=True, tun=False), "fixture")
    results, streaks, current = {}, {}, {}

    def check_routes(primary, backup, expected_web, expected_udp):
        # None means full failure, 0 means HTTPS only.
        for path, count in (("Primary", primary), ("Backup", backup), ("Tor", None)):
            online = path == "Tor" or count is not None
            for proto in ("tcp", "YouTube"):
                observe(results, streaks, (path, proto), dict(ok=online))
            if path != "Tor":
                observe(results, streaks, (path, "udp"), dict(ok=bool(count), received=count or 0, sent=3))
        current.update(routes(data, results, current, streaks))
        assert (current["Web"], current["UDP"]) == (expected_web, expected_udp), current
        assert current["Onion"] == "Tor"
        if current["YouTube"] == "Tor" or expected_udp == "REJECT":
            assert current["VideoUDP"] == "REJECT"

    check_routes(3, 3, "Primary", "Primary")
    check_routes(0, 3, "Primary", "Backup")
    check_routes(None, 3, "Backup", "Backup")
    check_routes(3, 3, "Backup", "Backup")
    check_routes(3, 3, "Primary", "Primary")
    check_routes(0, 0, "Primary", "REJECT")
    check_routes(None, None, "Tor", "REJECT")
    print("W02 simulated HTTPS and UDP failover, two clean rounds and Tor isolation OK")
    exported = Path(fixture.name) / "test.conf"
    backend.exportProfile(0, app.QUrl.fromLocalFile(str(exported)))
    assert wg(exported.read_text(), "Primary") == wg(raw, "Primary")
    legacy=load()
    del legacy["udp_unconfirmed"]
    save(STATE/"settings.json",legacy)
    backend.removeProfile(1)
    assert set(load()["profiles"]) == {"Primary"}
    assert (STATE / "settings.json").read_bytes().startswith(PREFIX)
print("Two fixtures, duplicate detection, export and re-import, removal OK")
fixture.cleanup()
