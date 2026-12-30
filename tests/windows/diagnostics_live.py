"""Exercise the packaged diagnostics and real cancellation on an explicit local proxy.

The parent application stays untouched. No account credentials are used.
Use the packaged Python. The full and YouTube runs download media.
"""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile
import time
from unittest.mock import patch


def exercise(folder, args):
    os.environ.update(TEMP=str(folder), TMP=str(folder), LOCALAPPDATA=str(folder), PATH="")
    import quick_app as q
    if not q.STATE.is_relative_to(folder):
        raise RuntimeError("expected an isolated profile")
    q.STATE.mkdir(parents=True, exist_ok=True)
    app = q.QGuiApplication([])
    backend = q.Backend()
    task = q.task_directory
    child = q.worker.child
    directories, workers = [], []

    @contextmanager
    def directory():
        with task() as path:
            directories.append(path)
            yield path

    @contextmanager
    def supervise(command):
        with child(command) as process:
            workers.append(process)
            yield process

    def run(cancel):
        backend.taskReport = args.service
        backend.probeStatus = dict(state="running", done=0, total=0, lines=[], outcomes=[],
                                   summary="", title=args.service, routes="", path=0, service=args.service)
        start = time.monotonic()
        backend.runTask("diagnostics", [str(args.port), "udp" if args.udp else "tcp", args.service])
        cancelled = False
        try:
            while backend.task and time.monotonic() - start < 110:
                app.processEvents()
                # Wait until both an actual result and a Chromium profile
                # exist, so cancellation exercises the browser's lifetime.
                if (cancel and not cancelled and backend.task and backend.probeStatus["done"]
                        and directories and any(directories[-1].glob("Dare/*/browser-*"))):
                    backend.cancelTask()
                    cancelled = True
                time.sleep(.05)
        finally:
            if backend.task:
                backend.cancelTask()
                deadline = time.monotonic() + 10
                while backend.task and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.05)
        result = backend.probeStatus
        print(backend.taskReport, flush=True)
        print(result["state"], round(time.monotonic() - start, 1), "s", flush=True)
        if backend.task or not workers or any(proc.poll() is None for proc in workers):
            raise RuntimeError("diagnostics worker still running")
        if not directories or any(path.exists() for path in directories):
            raise RuntimeError("task directory remains")
        if cancel:
            if not cancelled or result["state"] != "cancelled" or not result["done"]:
                raise RuntimeError("did not observe cancellation during the browser test")
        elif result["state"] != "finished" or result["done"] != result["total"] or not result["total"]:
            raise RuntimeError("incomplete check")
        return result["outcomes"].count("failed")

    with patch.object(q, "task_directory", directory), patch.object(q.worker, "child", supervise):
        if args.cancel_first:
            run(True)
        failures = run(False)
    print("Workers exited and task directories removed")
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--service", required=True, choices=["Все", "Telegram", "Discord", "OpenAI", "YouTube"])
    parser.add_argument("--udp", action="store_true", help="include STUN via a UDP-capable listener")
    parser.add_argument("--cancel-first", action="store_true", help="stop an active video test and retry")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("a valid local port is required")
    if args.cancel_first and args.service not in ("Все", "YouTube"):
        parser.error("cancellation requires YouTube or the full check")
    evidence = Path(__file__).resolve().parents[2] / "evidence"
    evidence.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="diagnostics-", dir=evidence) as tmp:
        return exercise(Path(tmp), args)


if __name__ == "__main__":
    raise SystemExit(main())
