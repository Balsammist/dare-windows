"""G02/G03. Real portable GUI, isolated login data, no registry writes or network."""
import os
from pathlib import Path
import subprocess as sp
import sys
from unittest.mock import patch

if len(sys.argv) == 1:
    for mode in ("disabled", "window", "hidden", "auto", "no-tray"):
        path = Path(os.environ["TEMP"]) / mode
        path.mkdir()
        sp.run([sys.executable, "-I", "-B", "-X", "utf8", __file__, mode], check=True,
               timeout=30, env=dict(os.environ, LOCALAPPDATA=str(path), TEMP=str(path), TMP=str(path)))
    sys.exit(0)

import quick_app as q
import quick_shell as shell
from PySide6.QtCore import QTimer

mode = sys.argv.pop()
sys.argv.append("--login")
assert q.STATE.is_relative_to(Path(os.environ["TEMP"]))
q.STATE.mkdir(parents=True)
q.save(q.STATE/"settings.json", dict(q.load(), login=True, login_hidden=mode != "window",
                                   tray=mode != "no-tray", login_connect=mode in ("auto","disabled"),
                                   tun=True, zones=False))
opened = []
original = shell.Shell.__init__


def read(key):
    if key == shell.RUN_KEY:
        return shell.login_command()
    if mode == "disabled":
        return b"\x03"


def capture(self, *args):
    assert toggle.call_count == int(mode == "auto"), "connection must start before the shell"
    opened.append(self)
    original(self, *args)

    def verify():
        try:
            assert self.window.isVisible() == (mode in ("window", "no-tray"))
            assert self.tray.isVisible() == (mode != "no-tray")
            assert self.backend.tunnel.code is None and not self.backend.tunnel.busy
            for _ in range(3):
                self.connect_at_login()
            assert toggle.call_count == int(mode == "auto")
            assert not self.tun_action.isVisible()
            self.disconnect_tun()
            assert not self.backend.tunnel.busy
            if mode == "auto":
                self.backend.current["tunnel"].update(busy=True, state="active")
                self.update()
                assert self.tun_action.isVisible() and "TUN" in self.tray.toolTip()
                self.tun_action.trigger()
                assert not self.backend.tunnel.busy
            if mode == "hidden":
                self.tray.hide()
                self.ensure_access()
                assert self.window.isVisible()
        except Exception:
            import traceback
            traceback.print_exc()
            self.app.exit(1)
        else:
            self.app.exit(0)
    QTimer.singleShot(800, verify)
    QTimer.singleShot(15000, lambda: self.app.exit(2))


with patch.object(shell, "read_login_value", side_effect=read), \
     patch.object(shell.Shell, "__init__", capture), patch.object(q.Backend, "toggle") as toggle, \
     patch("win_tun.spawn", side_effect=AssertionError("UAC at login")) as spawn:
    assert q.main() == 0
    assert len(opened) == int(mode != "disabled")
    assert not spawn.called
    print("login", mode, "OK")
