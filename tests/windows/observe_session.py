"""Observe a running Dare session without connecting to its controller or changing it."""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import time

TARGETS = {"Tor": "https://check.torproject.org/api/ip",
           "WARP": "https://www.cloudflare.com/cdn-cgi/trace"}


def failure(result):
    # Keep raw errors out of the evidence. They may include addresses and cert details.
    text = result.stderr.lower()
    stage = next((name for marker, name in (
        (b"connection was reset", "reset"), (b"connection reset", "reset"),
        (b"failed to receive handshake", "handshake-read"),
        (b"initializeSecurityContext".lower(), "schannel"),
        (b"certificate", "certificate"), (b"proxy connect", "proxy-connect"),
        (b"socks5", "socks5"), (b"timeout", "timeout")) if marker in text), "unknown")
    return f"curl-{result.returncode}-{stage}"


def request(port, scheme, channel):
    started = time.monotonic()
    try:
        result = subprocess.run(
            [str(Path(os.environ["SystemRoot"]) / "System32/curl.exe"), "-q",
             "--proxy", f"{scheme}://127.0.0.1:{port}", "--noproxy", "",
             "-fsS", "--max-filesize", "32768", "--max-time", "18", TARGETS[channel]],
            capture_output=True, timeout=22, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            return failure(result)
        if channel == "Tor":
            ok = json.loads(result.stdout).get("IsTor") is True
        else:
            ok = bool({b"warp=on", b"warp=plus"}.intersection(result.stdout.splitlines()))
        return round(1000 * (time.monotonic() - started)) if ok else "wrong-exit"
    except (OSError, AttributeError, ValueError, subprocess.TimeoutExpired) as exc:
        return type(exc).__name__


def listeners(runtime, ports):
    # Only query processes from the requested installation. Never dump command lines.
    script = r"""
    $ErrorActionPreference='Stop'
    $runtime=$env:DARE_OBSERVE_RUNTIME
    $owners=@(Get-Process -Name mihomo -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -eq (Join-Path $runtime 'mihomo.exe') })
    $all=@(Get-NetTCPConnection -LocalAddress 127.0.0.1 -State Listen)
    $sockets=@($all | Where-Object { $_.OwningProcess -in $owners.Id })
    $tor=@(Get-Process -Name tor -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -eq (Join-Path $runtime 'bundle/tor/tor.exe') })
    $upstream=@($all | Where-Object { $_.OwningProcess -in $tor.Id })
    @{listeners=@($sockets | Select-Object LocalPort,OwningProcess);
      tor=@($upstream | Select-Object LocalPort,OwningProcess)} |
        ConvertTo-Json -Compress -Depth 4
    """
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    raw = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, timeout=15, check=True,
                         env=dict(os.environ, DARE_OBSERVE_RUNTIME=str(runtime)),
                         creationflags=subprocess.CREATE_NO_WINDOW)
    data = json.loads(raw.stdout)
    sockets = {item["LocalPort"]: item["OwningProcess"] for item in data["listeners"]}
    if any(p not in sockets for p in ports) or len({sockets[p] for p in ports}) != 1:
        raise RuntimeError("Dare does not own the requested loopback listeners")
    # The Tor upstream runs on mixed + 1. Candidate bridge checks use
    # short-lived Tor instances on unrelated ports in the same installation.
    upstream = {item["LocalPort"]: item["OwningProcess"] for item in data["tor"]}
    return sockets[ports[0]], upstream.get(ports[1] + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("preview", type=Path, help="running installation containing Dare.exe")
    parser.add_argument("--tor", type=int, required=True, help="dedicated Tor listener")
    parser.add_argument("--mixed", type=int, required=True, help="general listener")
    parser.add_argument("--web", choices=TARGETS, required=True, help="expected general route")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()
    ports = args.tor, args.mixed
    if len(set(ports)) != 2 or not all(1 <= p <= 65535 for p in ports):
        parser.error("two different valid ports are required")
    if not 1 <= args.count <= 1440 or not 30 <= args.interval <= 3600:
        parser.error("use 1..1440 samples at 30..3600 second intervals")
    runtime = (args.preview / "runtime").resolve(strict=True)
    initial = None
    failures = changes = missing = 0
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for index in range(args.count):
            time.sleep(max(0, start + index * args.interval - time.monotonic()))
            current = listeners(runtime, ports)
            missing += int(current[1] is None)
            if initial is None:
                initial = current
            if current != initial:
                changes += 1
                initial = current
            checks = {f"{label}.{scheme}": pool.submit(request, port, scheme, channel)
                      for label, port, channel in (("tor", args.tor, "Tor"),
                                                   ("mixed", args.mixed, args.web))
                      for scheme in ("http", "socks5h")}
            results = {k: v.result() for k, v in checks.items()}
            # Only repeat the public idempotent test request. Preserve every initial failure.
            retry = {key: request(args.tor, key.split(".")[1], "Tor")
                     for key, value in results.items()
                     if key.startswith("tor.") and str(value).startswith("curl-35-")}
            failures += sum(type(value) is not int for value in results.values())
            print(json.dumps(dict(sample=index+1, seconds=round(time.monotonic()-start),
                                  core=current[0], tor=current[1], ms=results, tls_retry=retry)), flush=True)
    print(json.dumps(dict(requests=4*args.count, failures=failures, process_changes=changes,
                          missing_upstream=missing)))
    return int(bool(failures or changes or missing))


if __name__ == "__main__":
    raise SystemExit(main())
