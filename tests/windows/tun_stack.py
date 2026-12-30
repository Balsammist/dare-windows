"""N01 partial: exercise guard DNS and SOCKS rules through loopback without creating an adapter."""
from pathlib import Path
import ipaddress
import os
import socket
import struct
import subprocess as sp
import sys
import tempfile
import time

from probe import stun
from worker import tcp, ROOT


def local_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        with socket.socket(type=socket.SOCK_DGRAM) as udp:
            udp.bind(("127.0.0.1", port))
        return port


def resolve(port, v6, stream):
    tag = os.urandom(2)
    typ, size = (28, 16) if v6 else (1, 4)
    network = ipaddress.ip_network("fc00:da4e::/64" if v6 else "198.18.0.0/16")
    query = tag+struct.pack("!HHHHH", 256, 1, 0, 0, 0)+b"\x03www\x0acloudflare\x03com\0"+struct.pack("!HH", typ, 1)
    with socket.socket(type=socket.SOCK_STREAM if stream else socket.SOCK_DGRAM) as sock:
        sock.settimeout(5)
        sock.connect(("127.0.0.1",port))
        if stream:
            sock.sendall(struct.pack("!H", len(query))+query)
            with sock.makefile("rb") as reader:
                answer = reader.read(int.from_bytes(reader.read(2)))
        else:
            sock.send(query)
            answer = sock.recv(4096)
    assert answer[:2] == tag and int.from_bytes(answer[6:8]) == 1, (typ, answer[3] & 15)
    addr = ipaddress.ip_address(answer[-size:])
    assert addr in network
    return str(addr)


def exercise(folder, upstream):
    sp.run([ROOT/"DareTun.exe", "check"], check=True, cwd=folder, timeout=12)
    source = (folder/"check.yaml").read_text("utf8")
    local, dns = local_port(), local_port()
    assert local != dns and "tun:\n  enable: true" in source and "port: 12345," in source
    config = source.replace("tun:\n  enable: true", "tun:\n  enable: false")
    config = config.replace("port: 12345,", f"port: {upstream},")
    config = config.replace("dns:\n", f"dns:\n  listen: 127.0.0.1:{dns}\n")
    path = folder/"proxy.yaml"
    path.write_text(f"mixed-port: {local}\n"+config, encoding="utf8")
    core = sp.Popen([ROOT/"mihomo.exe","-d",folder,"-f",path], creationflags=sp.CREATE_NO_WINDOW,
                    stdout=sp.DEVNULL, stderr=sp.DEVNULL, cwd=folder)
    try:
        for _ in range(50):
            try:
                with socket.create_connection(("127.0.0.1",local),timeout=.15):
                    break
            except OSError:
                time.sleep(.1)
        assert core.poll() is None
        for family in (False, True):
            assert resolve(dns, family, True) == resolve(dns, family, False)
            print("DNS", "AAAA" if family else "A", "fake-ip over TCP/UDP consistent", flush=True)
        ms = tcp(local, "Primary")
        assert ms is not None
        print("HTTPS WARP",ms,"ms",flush=True)
        print(stun(("127.0.0.1",local),count=3))
    finally:
        if core.poll() is None:
            core.terminate()
        core.wait(5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=os.environ["TEMP"]) as temp:
        exercise(Path(temp),int(sys.argv[1]))
