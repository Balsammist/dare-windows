"""A05. A lost owner must release a nested loopback listener on Windows."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

from model import ROOT
from win_platform import supervised


def command(role):
    return [sys.executable, "-B", __file__, role]


def run_child(role):
    if role == "listener":
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            Path("listener").write_text(f"{os.getpid()} {listener.getsockname()[1]}")
            time.sleep(30)
    elif role == "middle":
        subprocess.run(command("listener"), timeout=35, check=True)
    else:
        job = subprocess.Popen(supervised(ROOT, command("middle")))
        Path("owner").write_text(str(job.pid))
        job.wait(timeout=40)


def verify():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handles = []
    with subprocess.Popen(command("owner"), cwd=os.environ["TEMP"]) as owner:
        try:
            folder = Path(os.environ["TEMP"])
            for _ in range(100):
                if (folder / "listener").exists() and (folder / "listener").stat().st_size:
                    break
                assert owner.poll() is None
                time.sleep(.1)
            listener_pid, port = map(int, (folder / "listener").read_text().split())
            for pid in (int((folder / "owner").read_text()), listener_pid):
                handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
                if not handle:
                    raise ctypes.WinError(ctypes.get_last_error())
                handles.append(handle)
                assert kernel.WaitForSingleObject(handle, 0) == 258
            owner.kill()
            owner.wait(timeout=5)
            for handle in handles:
                assert kernel.WaitForSingleObject(handle, 5000) == 0
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))
            print("Job owner and nested listener exited, loopback port released", port)
        finally:
            if owner.poll() is None:
                owner.kill()
            for handle in handles:
                kernel.CloseHandle(handle)


if len(sys.argv) > 1:
    run_child(sys.argv[1])
else:
    verify()
