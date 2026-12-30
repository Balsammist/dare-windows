"""Local rehearsal or opt-in 75-second Wintun trial through an existing WARP proxy."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess as sp
import sys
import tempfile
import time

import win_tun

ROOT = win_tun.ROOT
sys.path.insert(0, str(Path(__file__).resolve().parent))


def exercise(folder, upstream, system):
    os.environ.update(TEMP=str(folder), TMP=str(folder), LOCALAPPDATA=str(folder))
    from worker import tcp
    from probe import stun
    from tun_stack import exercise as stack
    from tun_live import trial
    from wintun_audit import audit
    if system:
        audit(ROOT)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    assert port != upstream
    config = {"mixed-port":port, "allow-lan":False, "bind-address":"127.0.0.1", "ipv6":True,
              "proxies":[dict(name="Dare",type="socks5",server="127.0.0.1",port=upstream,udp=True)],
              "rules":["MATCH,Dare"]}
    path = folder/"forward.json"
    path.write_text(json.dumps(config), encoding="ascii")
    core = sp.Popen([ROOT/"mihomo.exe","-d",folder,"-f",path], creationflags=sp.CREATE_NO_WINDOW,
                    stdout=sp.DEVNULL, stderr=sp.DEVNULL, cwd=folder)
    try:
        print("test PID", core.pid, "listener", port, flush=True)
        time.sleep(1)
        assert core.poll() is None and tcp(port, "Primary") is not None
        print("preflight", stun(("127.0.0.1",port),count=3),flush=True)
        if system:
            trial(port)
        else:
            directory = folder/"stack"
            directory.mkdir()
            stack(directory, port)
        assert tcp(port, "Primary") is not None
        print("postflight WARP OK")
    finally:
        if core.poll() is None:
            core.terminate()
        core.wait(5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True, help="verified local WARP listener")
    parser.add_argument("--system", action="store_true", help="request UAC and change Windows routes and DNS")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Invalid loopback port")
    base = Path(__file__).resolve().parents[2]/"evidence"
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix="tun-") as temp:
        exercise(Path(temp), args.port, args.system)
