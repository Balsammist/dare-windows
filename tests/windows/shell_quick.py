"""Test the packaged window and second launch with a temporary Windows user state."""

import os
import sys
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

assert os.name == "nt"
root = TemporaryDirectory(prefix="DareShell-")
os.environ["LOCALAPPDATA"] = root.name
env = dict(os.environ)
import quick_app as q
import quick_shell
from PySide6.QtCore import QTimer, Qt
from PySide6.QtQml import QQmlExpression


def check(expression):
    engine = q.QQmlApplicationEngine.contextForObject(shell.window).engine()
    expr = QQmlExpression(engine.contextForObject(shell.window), shell.window, expression)
    result = expr.evaluate()
    if expr.hasError():
        raise ValueError(expr.error().toString())
    return result[0]


def guard(fn):
    def test():
        try:
            fn()
        except Exception:
            import traceback

            traceback.print_exc()
            shell.app.exit(1)

    return test


@guard
def activate():
    import ctypes as ct
    identity = ct.c_wchar_p()
    get_id = ct.windll.shell32.GetCurrentProcessExplicitAppUserModelID
    assert get_id(ct.byref(identity)) == 0
    try:
        assert identity.value == "Balsammist.Dare.Windows"
        print("Dare taskbar identity", identity.value, flush=True)
    finally:
        ct.windll.ole32.CoTaskMemFree(identity)
    assert shell.window.isVisible() and not shell.app.windowIcon().isNull()
    assert q.load()["close_action"] == "tray"
    q.save(q.STATE / "settings.json", dict(q.load(), close_action="ask"))
    assert q.load()["close_action"] == "tray"
    shell.window.close()
    assert not check("closeDialog.visible")
    assert not shell.window.isVisible() and shell.tray.isVisible()
    print("Default and legacy close to tray passed", flush=True)
    exe = q.ROOT.parent / "Dare.exe"
    subprocess.run([exe], env=env, check=True, timeout=5)
    QTimer.singleShot(2500, late_login)


login_attempts = []


@guard
def late_login():
    assert shell.window.isVisible(), "activation"
    c = dict(q.load(), login=True, login_connect=True)
    q.save(q.STATE / "settings.json", c)
    with patch.object(quick_shell, "read_login_value") as read:
        read.side_effect = lambda k: quick_shell.login_command() if k == quick_shell.RUN_KEY else None
        shell.backend.syncLogin()
        assert shell.backend.config["login"]
        read.side_effect = lambda k: quick_shell.login_command() if k == quick_shell.RUN_KEY else bytes([3])
        shell.backend.syncLogin()
        assert not shell.backend.config["login"] and not q.load()["login"]
        assert not quick_shell.login_allowed(c)
        q.save(q.STATE / "settings.json", c)
        read.side_effect = lambda k: None
        shell.backend.syncLogin()
        assert not shell.backend.config["login"] and not q.load()["login"]
        assert q.load()["login_connect"] and not quick_shell.login_allowed(c)
        read.side_effect = lambda k: quick_shell.login_command() if k == quick_shell.RUN_KEY else None
        assert quick_shell.login_allowed(q.load())
        shell.backend.syncLogin()
        assert q.load()["login"]
        read.side_effect = lambda k: 'other' if k == quick_shell.RUN_KEY else None
        shell.backend.syncLogin()
        assert not shell.backend.config["login"] and shell.backend.config["loginHint"] and q.load()["login"]
    q.save(q.STATE / "settings.json", c)
    shell.backend.toggle = lambda: login_attempts.append("login")
    shell.hide()
    for _ in range(2):
        subprocess.run([q.ROOT.parent / "Dare.exe", "--login"], env=env, check=True, timeout=5)
    QTimer.singleShot(4000, finish)


@guard
def finish():
    assert login_attempts == ["login"], login_attempts
    assert not shell.window.isVisible()
    shell.show()
    print("G03 real late --login twice, connected once (stub), registry states and tray retained OK")
    shell.diagnostics()
    assert shell.window.property("page") == 4
    shell.backend.preference("tray", False)
    assert not shell.tray.isVisible()
    shell.hide()
    assert shell.window.windowState() == Qt.WindowMinimized
    shell.show()
    shell.backend.setCloseAction("quit")
    assert q.load()["close_action"] == "quit"
    print("Dare.exe reactivation, diagnostics, tray disable, minimize and exit OK", flush=True)
    shell.window.close()


def init(self, *args):
    global shell
    old(self, *args)
    shell = self
    QTimer.singleShot(800, activate)
    QTimer.singleShot(22000, lambda: self.app.exit(2))


old = quick_shell.Shell.__init__
quick_shell.Shell.__init__ = init
# Keep the event loop independent of the user's actual Windows startup settings.
with patch.object(quick_shell, "read_login_value",
                  side_effect=lambda k: quick_shell.login_command() if k == quick_shell.RUN_KEY else None):
    code = q.main()
root.cleanup()
sys.exit(code)
