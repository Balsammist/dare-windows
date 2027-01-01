"""Explicit UAC trial. Requires a disposable mixed proxy, web via WARP."""
import concurrent.futures as futures
import ipaddress
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess as sp
import sys
import time
import win_tun
from probe import stun


def handshake(port):
    with socket.create_connection(("127.0.0.1",port),timeout=2) as sock:
        sock.sendall(bytes([5,1,0]))
        assert sock.makefile("rb").read(2)==bytes([5,0])
    return "SOCKS OK"


def snapshot():
    ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    data = sp.check_output([ps, "-NoProfile", "-NonInteractive", "-File",
                            Path(__file__).with_name("tun_snapshot.ps1")], timeout=35)
    result = json.loads(data)
    print(json.dumps(result), flush=True)
    return result


def synthetic(host, v6=False):
    network = ipaddress.ip_network("fc00:da4e::/64" if v6 else "198.18.0.0/16")
    ips = socket.getaddrinfo(host, 443, socket.AF_INET6 if v6 else socket.AF_INET, socket.SOCK_STREAM)
    for item in ips:
        ip = item[4][0]
        if ipaddress.ip_address(ip) in network:
            return ip
    raise ValueError("OS DNS did not return a tunnel address")


def https(v6):
    host = "www.cloudflare.com"
    ip = synthetic(host, v6)
    print("DNS", "AAAA" if v6 else "A", "fake-ip", flush=True)
    with socket.create_connection((ip, 443), timeout=8) as sock:
        with ssl.create_default_context().wrap_socket(sock, server_hostname=host) as stream:
            stream.sendall(f"GET /cdn-cgi/trace HTTP/1.0\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
            raw = stream.makefile("rb").read(32768)
            assert {b"warp=on", b"warp=plus"}.intersection(raw.splitlines())
    return "WARP"


def udp():
    return stun(None, synthetic("stun.l.google.com"), count=3)


def trial(port):
    session = win_tun.Session()
    before = snapshot()
    assert not before["adapter"] and not before["tunRoutes"]
    ok = False
    try:
        print("UAC", flush=True)
        assert session.start(port, "trial")
        while session.tick(port)["state"] == "starting":
            time.sleep(.25)
        assert session.state == "active", session.tick(port)
        handshake(port)
        print("adapter up", flush=True)
        with futures.ThreadPoolExecutor(4) as pool:
            during = pool.submit(snapshot)
            time.sleep(2)
            checks = {"HTTPS4": pool.submit(https, False), "HTTPS6": pool.submit(https, True),
                      "STUN": pool.submit(udp)}
            end = time.monotonic()+38
            while time.monotonic()<end and session.busy and not all(x.done() for x in [during,*checks.values()]):
                session.tick(port)
                time.sleep(.3)
            session.stop()
            ok = bool(during.result()["tunRoutes"])
            for label, job in checks.items():
                try:
                    print(label, job.result(), flush=True)
                except Exception as exc:
                    print(label, type(exc).__name__, str(exc)[:100], flush=True)
                    ok = False
    finally:
        session.stop()
        for _ in range(120):
            if not session.tick(None)["busy"]:
                break
            time.sleep(.1)
        print("watchdog exit", session.code, flush=True)
        time.sleep(3)
        after = snapshot()
        print("changed", [key for key in after if after[key]!=before[key]], flush=True)
    assert session.code == 0 and before == after and ok


if __name__ == "__main__":
    trial(int(sys.argv[1]))
