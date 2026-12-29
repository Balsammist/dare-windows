"""Compare startup, a static window and navigation in two isolated Qt processes."""

import ctypes as ct
import os
from pathlib import Path
import subprocess
import sys
import time

if len(sys.argv) < 2:
    for mode in ("default", "software"):
        state = Path(os.environ["TEMP"]) / mode
        state.mkdir()
        env = dict(os.environ, LOCALAPPDATA=str(state))
        env["QT_QUICK_BACKEND"] = mode if mode == "software" else ""
        subprocess.run(
            [sys.executable, "-I", "-B", "-u", "-X", "utf8", __file__, mode],
            env=env,
            timeout=70,
            check=True,
        )
    raise SystemExit(0)

started = time.monotonic()
import quick_app as app
import quick_shell
from PySide6.QtCore import QTimer


class Memory(ct.Structure):
    _fields_ = [
        ("cb", ct.c_ulong),
        ("faults", ct.c_ulong),
        ("peak", ct.c_size_t),
        ("rss", ct.c_size_t),
        ("other", ct.c_size_t * 6),
        ("private", ct.c_size_t),
    ]


def usage():
    counters = Memory()
    assert ct.windll.psapi.GetProcessMemoryInfo(ct.c_void_p(-1), ct.byref(counters), ct.sizeof(counters))
    return round(counters.rss / 1048576, 1), round(counters.private / 1048576, 1)


old = quick_shell.Shell.__init__


def start(shell, *args):
    old(shell, *args)

    def idle():
        start_cpu = time.process_time()
        print(
            sys.argv[1],
            "static MiB working set / private",
            *usage(),
            "startup + 2s",
            round(time.monotonic() - started, 2),
        )

        def nav():
            print("Idle CPU seconds over 5s", round(time.process_time() - start_cpu, 4))
            assert not shell.backend.timer.isActive()
            assert shell.window.grabWindow().save(str(Path(os.environ["TEMP"]) / (sys.argv[1] + ".png")))
            pages = list(range(6)) * 2
            before = time.process_time()

            def advance():
                if pages:
                    shell.window.setProperty("page", pages.pop(0))
                    QTimer.singleShot(150, advance)
                else:
                    print(
                        "After two runs",
                        *usage(),
                        "navigation CPU seconds",
                        round(time.process_time() - before, 4),
                    )
                    shell.app.exit(0)

            advance()

        QTimer.singleShot(5000, nav)

    QTimer.singleShot(2000, idle)
    QTimer.singleShot(24000, lambda: shell.app.exit(2))


quick_shell.Shell.__init__ = start
sys.exit(app.main())
