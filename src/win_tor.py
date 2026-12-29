"""Run the pinned Windows Tor bundle with loopback-only SOCKS and ControlPort."""

import hashlib
import ipaddress
import json
from contextlib import contextmanager
from pathlib import Path
import re
import socket
import subprocess
import threading
import time

from model import ROOT, STATE, save, load, bridge_id
from torlog import event

TOR = ROOT / "bundle/tor"
DATA = ROOT / "bundle/data"


def parse_bridges(text):
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("bridge "):
            line = line[7:].strip()
        if len(line) > 2048 or not re.fullmatch(r"[!-~ ]+", line) or any(c in line for c in '#"\\'):
            raise ValueError("bridge")
        fields = line.split()
        if fields[0] in ("obfs4", "meek_lite", "snowflake", "webtunnel"):
            fields = fields[1:]
        if not fields or ":" not in fields[0]:
            raise ValueError("bridge")
        host, port = fields[0].rsplit(":", 1)
        ipaddress.ip_address(host.strip("[]"))
        if not 0 < int(port) < 65536:
            raise ValueError("port")
        if len(fields) > 1 and re.fullmatch("[0-9A-Fa-f]{40}", fields[1]):
            fields.pop(1)
        if any("=" not in token for token in fields[1:]):
            raise ValueError("bridge")
        rows.append(line)
    return list(dict.fromkeys(rows))


def quote(p):
    return '"' + p.resolve().as_posix() + '"'


def preferred_batch(count):
    try:
        row = load("tor-batch.json", {})
        if (
            row.get("order") == 2 and row.get("pool") == count
            and type(row.get("index")) is int
            and 0 <= row["index"] < 1024
            and 0 <= time.time() - row["at"] < 86400
        ):
            return row["index"]
    except (AttributeError, KeyError, ValueError, TypeError, OSError):
        pass
    return 0


def remember_batch(count, index):
    try:
        save(STATE / "tor-batch.json", dict(order=2, pool=count, index=index, at=int(time.time())))
    except OSError:
        pass


def default_bridges(builtins, mode, count, attempt):
    if not 1 <= count <= 4 or attempt < 0:
        raise ValueError("pool")
    if mode != "smart":
        return builtins[mode][:count]
    # Snowflake can bootstrap while independent WebTunnel checks are in flight.
    # Keep the configured pool size and never fall back to unbridged Tor.
    groups = []
    snowflake = builtins.get("snowflake", [])[:count]
    obfs = builtins["obfs4"]
    if snowflake:
        groups.append(snowflake)
    for i in range(0, len(obfs), count):
        # A fresh Snowflake session can reach another volunteer proxy.
        # Bound retries to one extra attempt per rotation.
        if i == count and snowflake:
            groups.append(snowflake)
        groups.append(obfs[i:i+count])
    if builtins.get("meek"):
        groups.append(builtins["meek"][:count])
    return groups[attempt % len(groups)] if groups else []


def config(folder, port, mode, count=4, attempt=0, upstream=None):
    selected = parse_bridges("\n".join((folder / "bridges").read_text(encoding="utf8").splitlines()[1:]))
    if mode in ("manual","webtunnel") and not selected:
        raise ValueError("no-bridges")
    if mode in ("obfs4", "snowflake", "meek") or (mode == "smart" and not selected):
        builtins = json.loads((TOR / "pluggable_transports/pt_config.json").read_text(encoding="utf8"))[
            "bridges"
        ]
        cfg = load()
        blocked = set(cfg['removed']) | {bridge_id(v) for v in cfg['disabled']}
        builtins = {k: [v for v in rows if bridge_id(v) not in blocked] for k, rows in builtins.items()}
        selected = default_bridges(builtins, mode, count, attempt)
        if not selected:
            raise ValueError("no-bridges")
    if mode == "webtunnel" and any(not line.startswith("webtunnel ") for line in selected):
        raise ValueError("transport")
    if mode == "direct":
        selected = []
    if not 1024 <= port <= 65535:
        raise ValueError("port")
    lines = [
        "ClientOnly 1",
        "SafeLogging 1",
        "Log err stdout",
        "DataDirectory " + quote(folder / "data"),
        "SocksPort 127.0.0.1:" + str(port),
        *([f"Socks5Proxy 127.0.0.1:{int(upstream)}"] if upstream else []),
        "GeoIPFile " + quote(DATA / "geoip"),
        "GeoIPv6File " + quote(DATA / "geoip6"),
        "ControlPort 127.0.0.1:auto",
        "ControlPortWriteToFile " + quote(folder / "control-port"),
        "CookieAuthentication 1",
        "CookieAuthFile " + quote(folder / "control-cookie"),
        (folder / "geography").read_text(encoding="utf8").strip(),
    ]
    if selected:
        lines.extend(
            [
                "UseBridges 1",
                "ClientTransportPlugin webtunnel,obfs4,snowflake,meek_lite exec pluggable_transports/lyrebird.exe",
            ]
        )
        lines.extend("Bridge " + line for line in selected)
    return "\n".join(lines) + "\n"


def control_port(folder):
    line = (folder / "control-port").read_text(encoding="ascii").strip()
    port = re.fullmatch(r"PORT=127\.0\.0\.1:(\d+)", line)
    if not port:
        raise ValueError("control")
    return int(port[1])


def progress(folder):
    cookie = (folder / "control-cookie").read_bytes()
    if len(cookie) != 32:
        raise ValueError("cookie")
    with socket.create_connection(("127.0.0.1", control_port(folder)), timeout=1) as sock:
        with sock.makefile("rb") as stream:
            sock.sendall(b"AUTHENTICATE " + cookie.hex().encode() + b"\r\n")
            if not stream.readline(256).startswith(b"250 "):
                raise ValueError("control")
            sock.sendall(b"GETINFO status/bootstrap-phase\r\n")
            m = re.search(rb"PROGRESS=(\d+)", stream.readline(4096))
            if not m:
                raise ValueError("bootstrap")
            percent = int(m[1])
            if percent >= 100:
                stream.readline(256)
                sock.sendall(b"GETINFO circuit-status\r\n")
                if stream.readline(256).startswith(b"250+"):
                    guards = dict(at=int(time.time()))
                    for line in stream:
                        if line == b".\r\n":
                            break
                        first = re.match(rb"^\d+ BUILT \$([0-9A-Fa-f]{40})[^ ,]*,", line)
                        if first:
                            guards[hashlib.sha256(first[1].upper()).hexdigest()] = 3
                    save(folder/"guards.json", guards)
            return percent


def stalled(percent, idle):
    # On a slow link, fetching the consensus can take several minutes.
    # Only new bootstrap milestones reset the deadline, never repeated samples.
    return idle >= (65 if percent < 30 else 105)


@contextmanager
def launch(args, announce):
    from worker import child

    folder = Path(args[args.index("--state") + 1])
    mode = args[args.index("--mode") + 1]
    path = folder / "torrc"
    for name in ("control-port", "control-cookie", "progress.json"):
        (folder / name).unlink(missing_ok=True)
    count = int(args[args.index("--pool-size") + 1])
    attempt = int(args[args.index("--attempt") + 1])
    upstream = args[args.index("--upstream")+1] if "--upstream" in args else None
    save(path, config(folder, int(args[args.index("--port") + 1]), mode, count, attempt, upstream))
    program = TOR / "tor.exe"
    cancel = threading.Event()
    if announce:
        event("starting")

    def update(stage, n):
        save(folder / "progress.json", dict(stage=stage, percent=n))
        if announce:
            event(stage, n)

    update("bootstrap", 0)
    try:
        result = subprocess.run(
            [program, "--verify-config", "-f", path],
            cwd=TOR,
            creationflags=subprocess.CREATE_NO_WINDOW,
            capture_output=True,
            timeout=10,
        )
        if result.returncode:
            update("failed", 0)
            raise RuntimeError("component")
        with child([program, "-f", path], cwd=TOR) as proc:

            def watch():
                last = time.monotonic()
                high = 0
                while not cancel.wait(0.65):
                    if proc.poll() is not None:
                        update("failed", high)
                        return
                    try:
                        value = progress(folder)
                        if value > high:
                            high = value
                            last = time.monotonic()
                            update("verify" if value >= 100 else "bootstrap", high)
                        if high >= 100:
                            cancel.wait(12)
                            continue
                    except (OSError, ValueError):
                        pass
                    if high < 100 and stalled(high, time.monotonic() - last):
                        if announce:
                            event("stalled", high)
                        proc.terminate()
                        return

            thread = threading.Thread(target=watch, daemon=True)
            thread.start()
            try:
                yield proc
            finally:
                cancel.set()
                thread.join(3)
    finally:
        for name in ("control-port", "control-cookie", "torrc", "bridges"):
            (folder / name).unlink(missing_ok=True)
