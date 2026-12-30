"""Tor Project circumvention settings. No system proxy discovery or raw reply logs."""
import json
import random
from contextlib import contextmanager
import os
from pathlib import Path
import queue
import re
import subprocess
import tempfile
import threading
import time
from urllib.parse import quote, urlsplit

from model import STATE, bridge_changes, load, save, settings_lock
from torlog import event
from win_tor import TOR, parse_bridges

URL = "https://bridges.torproject.org/moat/circumvention/settings"
LIMIT = 32768
TARGETS = "targets=https://1723079976.rsc.cdn77.org|cdn.zk.mk+www.cdn77.com"


def clean_env():
    return {k: v for k, v in os.environ.items()
            if not k.lower().endswith("_proxy") and not k.startswith("TOR_PT_")}


def decode(data, transport):
    if len(data) > LIMIT:
        raise ValueError("size")
    payload = json.loads(data)
    settings = payload.get("settings") if isinstance(payload, dict) else None
    if not isinstance(settings, list):
        raise ValueError("settings")
    lines = []
    for item in settings:
        group = item.get("bridges") if isinstance(item, dict) else None
        if not isinstance(group, dict) or group.get("type") != transport:
            continue
        rows = group.get("bridge_strings")
        if not isinstance(rows, list):
            raise ValueError("strings")
        for raw in rows:
            if not isinstance(raw, str) or len(raw.splitlines()) != 1:
                raise ValueError("line")
            line, = parse_bridges(raw)
            parts = line.split()
            if parts[0] != transport or len(parts) < 4 or not re.fullmatch("[a-fA-F0-9]{40}", parts[2]):
                raise ValueError("transport")
            options = dict(v.split("=", 1) for v in parts[3:])
            if transport == "webtunnel":
                url = urlsplit(options.get("url", ""))
                if url.scheme != "https" or not url.hostname or url.username:
                    raise ValueError("url")
            elif not options.get("cert") or options.get("iat-mode") not in ("0", "1", "2"):
                raise ValueError("obfs4")
            lines.append(line)
    if not lines:
        raise ValueError("empty")
    return list(dict.fromkeys(lines))


def request(body, transport, proxy, cancel):
    if cancel.is_set():
        raise InterruptedError
    binary = Path(os.environ["SystemRoot"]) / "System32/curl.exe"
    args = [binary, "-q", "--silent", "--max-time", "18" if proxy else "8",
            "--max-filesize", str(LIMIT), "--proto", "=https", "--noproxy", "" if proxy else "*",
            "--proxy", proxy, "-H", "Content-Type: application/json", "--data-binary", body,
            "-w", "\n%{http_code}", URL]
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env=clean_env(), creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        while not cancel.is_set():
            try:
                raw = proc.communicate(timeout=.25)[0]
                break
            except subprocess.TimeoutExpired:
                continue
        else:
            proc.kill()
            raise InterruptedError
    if proc.returncode:
        raise RuntimeError({6: "ошибка DNS", 7: "нет соединения", 28: "таймаут",
                            35: "сбой TLS", 60: "проверьте часы и сертификат", 63: "слишком большой ответ"}
                           .get(proc.returncode, f"curl {proc.returncode}"))
    content, _, status = raw.rpartition(b"\n")
    if status != b"200":
        raise RuntimeError("HTTP " + status.decode("ascii") if status.isdigit() else "ошибка HTTP")
    try:
        return decode(content, transport)
    except (ValueError,RecursionError):
        raise RuntimeError("нет подходящих мостов") from None


def fetch(cfg, transport, cancel=None):
    if transport not in ("webtunnel", "obfs4") or not re.fullmatch("[a-z]{2}", cfg["country"]):
        raise ValueError("parameters")
    cancel = cancel or threading.Event()
    if cancel.is_set():
        raise InterruptedError
    body = json.dumps(dict(country=cfg["country"], transports=[transport]))
    upstream = cfg.get("upstream")
    if upstream:
        return request(body, transport, f"socks5h://127.0.0.1:{int(upstream)}", cancel)
    try:
        return request(body, transport, "", cancel)
    except RuntimeError as error:
        if str(error) == "HTTP 429":
            raise
        direct = str(error)
    if cancel.is_set():
        raise InterruptedError
    STATE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        env = dict(clean_env(), TOR_PT_MANAGED_TRANSPORT_VER="1", TOR_PT_CLIENT_TRANSPORTS="meek_lite",
                   TOR_PT_STATE_LOCATION=tmp, TOR_PT_EXIT_ON_STDIN_CLOSE="1")
        with subprocess.Popen([TOR/"pluggable_transports/lyrebird.exe"], env=env,
                              creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            replies = queue.Queue()

            def read():
                for line in proc.stdout:
                    match = re.fullmatch(rb"CMETHOD meek_lite socks5 127\.0\.0\.1:(\d{1,5})", line.strip())
                    if match:
                        replies.put(int(match[1]))

            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            try:
                end = time.monotonic() + 5
                while not cancel.is_set():
                    try:
                        port = replies.get(timeout=.2)
                        break
                    except queue.Empty:
                        if proc.poll() is not None or time.monotonic() > end:
                            raise RuntimeError("транспорт не запустился")
                else:
                    raise InterruptedError
                half = len(TARGETS)//2
                credentials = quote(TARGETS[:half], safe="") + ":" + quote(TARGETS[half:], safe="")
                return request(body, transport, f"socks5h://{credentials}@127.0.0.1:{port}", cancel)
            except RuntimeError as error:
                raise RuntimeError(f"HTTPS · {direct}, meek · {error}") from None
            finally:
                proc.terminate()
                proc.wait()
                reader.join()


requested = threading.Event()
manual_active = threading.Event()
network_changed = threading.Event()
fetch_lock = threading.Lock()


def reserve(cfg):
    from bridges import eligible, digest
    health = load("health.json", {})
    return sum(1 for line in eligible(cfg, health)
               if health.get(digest(line), {}).get("ok")
               and 0 <= time.time()-health[digest(line)]["at"] < 3600)


def replenish(cancel, manual=False):
    """Serialize automatic and explicit requests and re-read settings before merging."""
    if not fetch_lock.acquire(blocking=False):
        return 60
    pending = False
    try:
        cfg = load()
        now = int(time.time())
        last = load("source.json", {})
        if last.get("limited", 0) > now:
            # A backwards wall-clock adjustment must not extend a one-hour
            # throttle indefinitely. Keep a full cooldown on the corrected clock.
            if last["limited"] > now + 3600:
                last.update(limited=now + 3600, retry=now + 3600)
                save(STATE/"source.json", last)
            return last["limited"] - now
        if not manual and (cfg["mode"] not in ("smart","webtunnel") or reserve(cfg) >= 2):
            return 300
        option = "webtunnel" if cfg["mode"]=="webtunnel" else cfg["bridge_transport"]
        transports = ("webtunnel", "obfs4") if option == "auto" else (option,)
        messages = []
        limited = 0
        any_rows = False
        for transport in transports:
            if cancel.is_set():
                return 60
            event("fetch")
            save(STATE/"source.json", dict(message="Запрос Tor Project · "+transport))
            pending = True
            try:
                lines = fetch(cfg, transport, cancel)
                if cancel.is_set():
                    return 60
                with settings_lock():
                    current = load()
                    if any(current[k] != cfg[k] for k in ("mode","country","bridge_transport","upstream")):
                        return 60
                    changes = bridge_changes(current, lines, automatic=True)
                    count = len(changes["bridges"])-len(current["bridges"])
                    if count:
                        save(STATE/"settings.json", dict(current, **changes))
                any_rows |= bool(count)
                messages.append(f"{transport} · получено {len(lines)}, добавлено {count}")
            except InterruptedError:
                return 60
            except RuntimeError as error:
                messages.append(f"{transport} · {error}")
                if "429" in str(error):
                    limited = int(time.time()) + 3600
                    break
            except (ValueError, OSError):
                messages.append(f"{transport} · ошибка источника или сохранения")
        failures = 0 if any_rows else min(5, last.get("failures", 0)+1)
        # Newly issued bridges may all fail before any exit is usable.
        # Keep the slower refill schedule once we have a verified bridge.
        if limited:
            delay = 3600
        elif any_rows:
            delay = 600 if reserve(load()) else 120
        else:
            delay = 60 * 2**(failures-1)
        delay += random.randint(1,30)
        save(STATE/"source.json", dict(message=" · ".join(messages), failures=failures, limited=limited,
                                       retry=int(time.time())+delay))
        pending = False
        return delay
    finally:
        try:
            if pending:
                save(STATE/"source.json", dict(last, message="Запрос мостов отменён"))
        finally:
            fetch_lock.release()


@contextmanager
def supply():
    cancel = threading.Event()

    def run():
        last = load("source.json", {})
        due = time.monotonic() + min(3600, max(0,last.get("retry",0)-time.time()))
        before = 0
        last_change = -60
        while not cancel.is_set():
            if network_changed.is_set():
                network_changed.clear()
                if time.monotonic()-last_change >= 60:
                    due = last_change = time.monotonic()
            manual = requested.is_set()
            if manual:
                manual_active.set()
                requested.clear()
            try:
                count = reserve(load())
                if manual or time.monotonic() >= due or count < min(2,before):
                    due = time.monotonic()+replenish(cancel, manual)
                before = count
            except (ValueError, OSError):
                due = time.monotonic()+60
            finally:
                if manual:
                    manual_active.clear()
            cancel.wait(2)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        yield
    finally:
        cancel.set()
        requested.clear()
        network_changed.clear()
        thread.join()
