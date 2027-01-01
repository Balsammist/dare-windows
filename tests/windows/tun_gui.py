"""N02. Real packaged GUI and proxy loop with an isolated upstream instead of a second WARP key."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
from unittest.mock import patch


def exercise(folder, args):
    os.environ.update(TEMP=str(folder), TMP=str(folder), LOCALAPPDATA=str(folder))
    import quick_app as q
    import quick_shell
    from PySide6.QtCore import QTimer
    from PySide6.QtQuick import QQuickItem
    from win_platform import wireguard_keypair
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import tun_live
    from wintun_audit import audit
    assert q.STATE.is_relative_to(folder)
    if args.system:
        audit(q.ROOT)
        before = tun_live.snapshot()
        assert not before["adapter"] and not before["tunRoutes"]
    key, public = wireguard_keypair()
    dummy = (f"[Interface]\nPrivateKey = {key.decode()}\nAddress = 192.0.2.1/32\n"
             f"[Peer]\nPublicKey = {public}\nEndpoint = 127.0.0.1:942\nAllowedIPs = 0.0.0.0/0\n")
    cfg = dict(q.load(), tor=False, warp=True, profiles={"Primary":dummy}, tray=True,
               background=False, zones=False, probes=False, history=False)
    for _ in range(100):
        cfg["port"] = 20000 + secrets.randbelow(30000)
        try:
            q.worker.free_ports(cfg)
            break
        except OSError:
            pass
    else:
        raise RuntimeError("no ports")
    q.save(q.STATE/"settings.json", cfg)
    (q.STATE/"welcome.done").touch()
    q.save(q.STATE/"updates.json",dict(auto=False))
    if args.offline:
        q.worker._measure=lambda *a,**kw: dict(ok=True,ms=1,received=3,sent=3)
    applied=[]
    original_reload=q.worker.reload_rules
    def track(config,*params):
        result=original_reload(config,*params)
        if result:
            applied.append((config["rules"],config["disabled_rules"]))
        return result
    q.worker.reload_rules=track
    print("mixed port", cfg["port"], "upstream", args.port, flush=True)
    original = q.worker.profile

    def profile(settings, secret):
        data = original(settings, secret)
        node, = data["proxies"]
        assert node["name"] == "Primary"
        data["proxies"] = [dict(name="Primary", type="socks5", server="127.0.0.1",
                                port=args.port, udp=True)]
        return data

    def item(parent, name):
        for child in parent.childItems():
            if child.objectName() == name:
                return child
            match = item(child, name)
            if match is not None:
                return match

    def click(window, name):
        button = item(window.contentItem(), name)
        if button is None or not button.isEnabled() or not button.isVisible():
            raise AssertionError(name)
        button.click()
        print("QML", name, flush=True)

    def sample(index):
        if args.offline:
            results=[tun_live.handshake(cfg["port"])]
        elif args.system:
            results = [tun_live.https(False), tun_live.https(True), tun_live.udp()]
        else:
            results = [q.worker.tcp(cfg["port"], "Primary")]
            assert results[0] is not None
        print("probe", index, results, flush=True)
        return results

    shell_init = quick_shell.Shell.__init__
    pool = ThreadPoolExecutor(2)
    state = dict(stage="connect", deadline=time.monotonic()+70, probes=[], ok=False)

    def init(shell, *argv):
        shell_init(shell, *argv)
        b = shell.backend
        if not args.system:
            start = b.tunnel.start
            b.tunnel.start = lambda port: start(port, "rehearse")
        timer = QTimer(shell.app, interval=300)

        def tick():
            try:
                now = time.monotonic()
                if now > state["deadline"]:
                    raise TimeoutError(state["stage"])
                stage = state["stage"]
                if stage == "connect":
                    click(shell.window, "connect")
                    state["stage"] = "proxy"
                elif stage == "proxy" and b.network["tunnel"]["available"]:
                    click(shell.window, "tunButton")
                    state.update(stage="confirm", deadline=now+115)
                elif stage == "confirm":
                    click(shell.window, "tunConfirm")
                    state["stage"] = "approval"
                elif stage == "approval":
                    if b.tunnel.state == "active":
                        print("active", time.strftime("%H:%M:%S"), flush=True)
                        state.update(stage="active", guard=b.tunnel.process, began=now, deadline=now+args.seconds+65)
                        if args.system:
                            state["snapshot"] = pool.submit(tun_live.snapshot)
                    elif not b.tunnel.busy:
                        raise RuntimeError(b.tunnel.code)
                elif stage == "active":
                    if b.tunnel.state != "active":
                        raise RuntimeError(b.tunnel.code)
                    assert b.tunnel.process==state["guard"]
                    edits=[({"test.example":"DIRECT"},[]),({"test.example":"WARP"},[]),
                           ({"test.example":"WARP"},["|test.example"]),({},[]),
                           ({"test.example":"WARP"},["|test.example"]),({},[])]
                    i=len(applied)
                    assert applied==edits[:i]
                    if i<len(edits) and state.get("sent")!=i:
                        state["sent"]=i
                        if i==4:
                            b.undo()
                        else:
                            assert b.update(rules=edits[i][0],disabled_rules=edits[i][1])
                    elapsed = now-state["began"]
                    probes = state["probes"]
                    if not probes and elapsed >= 2:
                        assert shell.window.grabWindow().save(str(args.snapshot))
                        shell.hide()
                    if len(probes) < 3 and elapsed >= (2, args.seconds/2, args.seconds)[len(probes)]:
                        print("elapsed", round(elapsed, 1), flush=True)
                        probes.append(pool.submit(sample, len(probes)+1))
                    if applied==edits and len(probes) == 3 and all(job.done() for job in probes):
                        assert shell.tun_action.isVisible()
                        shell.tun_action.trigger()
                        state.update(stage="stop",deadline=now+20)
                elif stage == "stop" and not b.tunnel.busy:
                    print("tray stop", b.tunnel.code, flush=True)
                    assert b.tunnel.code == 0
                    state["ok"] = True
                    timer.stop()
                    shell.app.exit(0)
            except Exception:
                import traceback
                traceback.print_exc()
                timer.stop()
                b.tunnel.stop()
                shell.app.exit(1)

        timer.timeout.connect(tick)
        timer.start()

    try:
        with patch.object(q.worker, "profile", profile), patch.object(quick_shell.Shell, "__init__", init):
            code = q.main()
    finally:
        pool.shutdown(wait=True)
        if args.system:
            time.sleep(6)
            after = tun_live.snapshot()
            print("changed", [k for k in before if after[k]!=before[k]],flush=True)
            assert after == before
    assert code == 0 and state["ok"]
    if args.system:
        assert state["snapshot"].result()["tunRoutes"]
    for job in state["probes"]:
        job.result()
    print("GUI, three samples and tray stop passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--offline",action="store_true",help="simulate health probes and check local SOCKS")
    parser.add_argument("--system", action="store_true", help="change system routes and DNS via UAC")
    parser.add_argument("--seconds", type=int, default=15)
    args = parser.parse_args()
    if args.offline and args.system:
        parser.error("offline requires rehearsal")
    if not 1 <= args.port <= 65535 or not 10 <= args.seconds <= 3600:
        parser.error("Invalid port or duration")
    evidence = Path(tempfile.gettempdir())
    evidence.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tun-gui-", dir=evidence) as tmp:
        exercise(Path(tmp),args)
