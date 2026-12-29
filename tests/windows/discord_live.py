"""D05. Route Discord via local listeners of an existing Dare session.
Only this disposable controller receives simulated health failures.
"""
import argparse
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
args = parser.parse_args()
assert q.STATE.is_relative_to(Path(os.environ["TEMP"])) and not q.STATE.exists()
q.STATE.mkdir(parents=True)
paths = [*model.SLOTS, "Tor"]
upstream = dict(zip(paths, args.listeners))
cfg = dict(q.load(), port=args.port, warp=True, profiles=dict.fromkeys(model.SLOTS,"fixture"), zones=False)
assert not set(upstream.values()).intersection(worker.reserved_ports(cfg))


def profile(settings, secret):
    # Don't copy or launch any WARP profiles. Chain to already verified local exits.
    with patch.object(model, "wg", side_effect=lambda raw,slot: {"name":slot,"private-key":slot}):
        data = model.profile(settings, secret)
    data["proxies"] = [dict(name=k, type="socks5", server="127.0.0.1", port=v)
                       for k,v in upstream.items()]
    return data


with patch.object(worker, "profile", profile), worker._core(cfg,q.STATE) as (data, control, process):
    proxy = ("127.0.0.1", cfg["port"])
    results, streaks, old = {}, {}, {}
    for path in paths:
        for protocol in ("tcp","Discord"):
            result = worker.measure(upstream[path],path,protocol)
            print(path,protocol,result["ok"],flush=True)
            assert result["ok"]
            worker.observe(results,streaks,(path,protocol),result)
    for failed, expected in [(0,"Primary"),(1,"Backup"),(2,"Tor"),(0,"Tor"),(0,"Primary")]:
        for i,path in enumerate(paths):
            for protocol in ("tcp","Discord"):
                worker.observe(results,streaks,(path,protocol),dict(ok=i>=failed))
        old = worker.routes(data, results, old, streaks)
        assert old["Discord"] == expected
        control("/proxies/Discord", expected)
        assert json.loads(control("/proxies/Discord"))["now"] == expected
        print("Discord", expected, probe.curl_check(proxy,worker.SERVICES["Discord"][0],200),
              probe.discord(proxy),flush=True)
    control("/proxies/Discord","REJECT")
    assert not worker.measure(cfg["port"],"Tor","Discord")["ok"]
    print("No fallback to a direct connection on REJECT")
