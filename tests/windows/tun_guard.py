"""N01/N03. Exercise the real job and lease without enabling a network adapter."""
import os
import _winapi as win
import sys
from pathlib import Path
import socket
import subprocess as sp
import time
import tempfile
import shutil

import win_tun


def wait(session, port, state, timeout=12):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        info = session.tick(port)
        if session.state == state:
            return
        if not session.busy:
            raise AssertionError(info)
        time.sleep(.1)
    raise TimeoutError(info)


if len(sys.argv) == 4 and sys.argv[1] == "--owner":
    owner = win_tun.Session(Path(sys.argv[2]))
    port = int(sys.argv[3])
    assert owner.start(port, "rehearse")
    wait(owner, port, "active")
    os._exit(42)


def check(root):
    session = win_tun.Session(root)
    assert not session.start(0)
    assert not session.start(True)
    sp.run([root/"DareTun.exe", "check"], cwd=root, check=True, timeout=12)
    sp.run([root/"mihomo.exe", "-t", "-d", root, "-f", root/"check.yaml"],
           cwd=root, check=True, timeout=15, creationflags=sp.CREATE_NO_WINDOW)
    assert "enable: true" in (root/"check.yaml").read_text("utf8")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    (root/"local.yaml").write_text(f"mixed-port: {port}\nrules: [ 'MATCH,REJECT' ]\n", encoding="utf8")
    router = sp.Popen([root/"mihomo.exe", "-d", root, "-f", root/"local.yaml"],
                      cwd=root, creationflags=sp.CREATE_NO_WINDOW)
    try:
        for _ in range(60):
            try:
                with socket.create_connection(("127.0.0.1", port), .1):
                    break
            except OSError:
                time.sleep(.1)
        else:
            raise TimeoutError("listener")
        # Simulate an abrupt exit, without giving the owner a chance to set stop.
        child = sp.run([sys.executable, "-I", "-B", __file__, "--owner", root, str(port)],
                       creationflags=sp.CREATE_NO_WINDOW, timeout=20)
        assert child.returncode == 42
        for _ in range(100):
            if not list(root.glob("DareTun-*")):
                break
            time.sleep(.1)
        assert not list(root.glob("DareTun-*"))
        print("owner exit clean")
        for case, code in (("stop", 0), ("hang", 18), ("crash", 15), ("core", 17)):
            assert session.start(port, "rehearse")
            assert not session.start(port, "rehearse")
            wait(session, port, "active")
            staged, = root.glob("DareTun-*")
            assert "enable: false" in (staged/"config.yaml").read_text("utf8")
            if case == "stop":
                session.stop()
            elif case == "crash":
                # Locate only the job child in our disposable directory.
                ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
                pid = int(sp.check_output([ps, "-NoProfile", "-NonInteractive", "-Command",
                    "(Get-Process -Name mihomo | Where-Object Path -eq $env:DARE_TEST_EXE).Id"],
                    env=dict(os.environ, DARE_TEST_EXE=str(staged/"mihomo.exe")),
                    creationflags=sp.CREATE_NO_WINDOW, timeout=8))
                handle = win.OpenProcess(0x100001, False, pid)
                try:
                    win.TerminateProcess(handle, 1)
                    assert win.WaitForSingleObject(handle, 5000) == 0
                finally:
                    win.CloseHandle(handle)
            elif case == "hang":
                time.sleep(17)
            else:
                router.terminate()
                router.wait(5)
            wait(session, port, "off" if code == 0 else "error")
            assert code == session.code and not staged.exists(), (session.code, case)
            print(case, code, "clean", flush=True)
    finally:
        session.stop()
        if router.poll() is None:
            router.terminate()
        router.wait(5)
        if session.busy:
            for _ in range(80):
                time.sleep(.1)
                if not session.tick(None)["busy"]:
                    break


with tempfile.TemporaryDirectory(dir=os.environ["TEMP"]) as folder:
    root = Path(folder)
    for name in ("DareTun.exe", "mihomo.exe"):
        shutil.copyfile(win_tun.ROOT/name, root/name)
    check(root)
