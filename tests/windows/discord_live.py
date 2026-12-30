"""D05/W02. Interrupt TCP exits inside a disposable Mihomo instance.

Use three existing loopback listeners. Do not change the original controller,
start another WARP device, read private settings or log in to Discord.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from unittest.mock import patch
import quick_app as q
import model
import probe
import worker

parser = argparse.ArgumentParser()
parser.add_argument("--listeners", type=int, nargs=3, required=True, metavar=("PRIMARY","BACKUP","TOR"))
parser.add_argument("--port", type=int, required=True)
parser.add_argument("--udp-only", action="store_true", help="exercise WARP failover with STUN instead of Discord TCP")
args = parser.parse_args()
if not q.STATE.is_relative_to(Path(os.environ["TEMP"])) or q.STATE.exists():
    parser.error("run in an empty temporary profile")
if len(set(args.listeners)) != 3 or any(not 1 <= p <= 65535 for p in args.listeners):
    parser.error("provide three distinct loopback ports")
q.STATE.mkdir(parents=True)
paths = [*model.SLOTS, "Tor"]
upstream = dict(zip(paths, args.listeners))
cfg = dict(q.load(), port=args.port, warp=True, profiles=dict.fromkeys(model.SLOTS,"fixture"), zones=False)
if set(upstream.values()).intersection(worker.reserved_ports(cfg)):
    parser.error("test ports overlap the original listeners")


def profile(settings, secret):
    # Don't copy or launch any WARP profiles. Chain to already verified local exits.
    with patch.object(model, "wg", side_effect=lambda raw,slot: {"name":slot,"private-key":slot}):
        data = model.profile(settings, secret)
    data["proxies"] = [dict(name="up-"+k, type="socks5", server="127.0.0.1", port=v,
                            udp=args.udp_only and k in model.SLOTS)
                       for k,v in upstream.items()]
    # An independent switch in front of each upstream interrupts both
    # the health probes and new connections using that path.
    data["proxy-groups"].extend(dict(name=path, type="select", proxies=["REJECT", "up-"+path])
                                for path in paths)
    return data


def check_udp(ports, policy, control):
    results, streaks, old = {}, {}, {}
    # The first clean sample after an outage must not immediately move
    # traffic away from the healthy backup. Tor is never a UDP fallback.
    for failed, expected in [(0,"Primary"), (1,"Backup"), (0,"Backup"),
                             (0,"Primary"), (2,"REJECT"), (0,"Primary")]:
        for i, path in enumerate(model.SLOTS):
            control("/proxies/"+path, "REJECT" if i < failed else "up-"+path)
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = {p:pool.submit(worker.measure, ports[p], p, "udp") for p in model.SLOTS}
            for i, (path, job) in enumerate(jobs.items()):
                result = job.result()
                print(path, "STUN", result.get("received"), "/", result.get("sent"), flush=True)
                assert result.get("sent") == 3 and result.get("received") == (0 if i < failed else 3)
                worker.observe(results, streaks, (path, "udp"), result)
        old = worker.routes(policy, results, old, streaks)
        assert old["UDP"] == expected, (expected, old["UDP"])
        control("/proxies/UDP", expected)
        assert json.loads(control("/proxies/UDP"))["now"] == expected
        result = worker.measure(cfg["port"], expected, "udp")
        print("Mixed UDP", expected, result.get("received"), "/", result.get("sent"), flush=True)
        assert result.get("sent") == 3 and result.get("received") == (0 if expected == "REJECT" else 3)


with patch.object(worker, "profile", profile), worker._core(cfg,q.STATE) as (data, control, process):
    proxy = ("127.0.0.1", cfg["port"])
    ports = {item["name"]:item["port"] for item in data["listeners"]}
    policy = {"proxy-groups":[g for g in data["proxy-groups"] if g["name"] not in paths]}
    if args.udp_only:
        check_udp(ports, policy, control)
        raise SystemExit(0)
    results, streaks, old = {}, {}, {}
    for failed, expected in [(0,"Primary"), (1,"Backup"), (2,"Tor"), (0,"Tor"),
                             (0,"Primary"), (3,"REJECT"), (0,"Primary")]:
        for i,path in enumerate(paths):
            control("/proxies/"+path, "REJECT" if i < failed else "up-"+path)
        with ThreadPoolExecutor(max_workers=6) as pool:
            checks = {(p, proto):pool.submit(worker.measure, ports[p], p, proto)
                      for p in paths for proto in ("tcp","Discord")}
            for (p, proto), job in checks.items():
                result = job.result()
                print(p, proto, result["ok"], flush=True)
                assert result["ok"] == (paths.index(p) >= failed), (p, proto)
                worker.observe(results, streaks, (p, proto), result)
        old = worker.routes(policy, results, old, streaks)
        for group in ("Web", "Discord"):
            assert old[group] == expected, (group, expected, old[group])
            control("/proxies/"+group, old[group])
            assert json.loads(control("/proxies/"+group))["now"] == expected
        if expected == "REJECT":
            for protocol in ("tcp", "Discord"):
                assert not worker.measure(cfg["port"], "Primary", protocol)["ok"]
            print("All paths unavailable, both Web and Discord rejected", flush=True)
            continue
        assert worker.measure(cfg["port"], expected, "tcp")["ok"]
        print("Discord", expected, probe.curl_check(proxy,worker.SERVICES["Discord"][0],200),
              probe.discord(proxy),flush=True)
