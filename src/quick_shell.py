"""Unprivileged window activation, user logon and Windows notification area."""

import hashlib
from pathlib import Path
import subprocess
import os
from PySide6.QtCore import QTimer, Qt
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
from model import STATE, ROOT, load

PIPE = "Dare-Quick-" + hashlib.sha256(os.path.normcase(str(STATE)).encode()).hexdigest()[:24]


def activate_existing(startup=False):
    socket = QLocalSocket()
    for _ in range(80 if startup else 20):
        socket.connectToServer(PIPE + ("-login" if startup else ""))
        if socket.waitForConnected(120):
            socket.disconnectFromServer()
            return True
        socket.abort()
        from time import sleep

        sleep(0.1)
    return False


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
LOGIN_NAME = "DareQuick"


def login_command():
    from win_install import launcher
    return f'"{launcher(ROOT)}" --login'


def read_login_value(path):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, LOGIN_NAME)[0]
    except FileNotFoundError:
        return None


def login_state():
    try:
        value = read_login_value(RUN_KEY)
        approved = read_login_value(APPROVED_KEY)
    except OSError:
        return "unknown"
    if isinstance(approved, bytes) and approved[:1] in (b"\x03", b"\x07"):
        return "disabled"
    if value is None:
        return "missing"
    if isinstance(value, str) and value.casefold() == login_command().casefold():
        return "enabled"
    return "other"


def login_allowed(c):
    state = login_state()
    return state == "enabled" or (state == "unknown" and c["login"])


def fast_login(enable):
    from win_install import launcher
    exe = launcher(ROOT)
    if not (exe.parent/'machine.flag').is_file():
        return
    ps = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        subprocess.run([ps, '-NoProfile', '-NonInteractive', '-File', ROOT/'login_task.ps1',
                        '-Launcher', exe, '-Mode', 'Enable' if enable else 'Disable'],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=10, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        # HKCU Run remains the fallback even on systems with scripting disabled.
        return False
    return True


def migrate_login():
    # Only transfer a previously enabled installed Dare, never a portable copy.
    from win_install import launcher
    if not (launcher(ROOT).parent/'machine.flag').is_file() or login_state()!='other':
        return
    try:
        previous = read_login_value(RUN_KEY)
        if not isinstance(previous,str) or not previous.lower().endswith('\\dare.exe" --login'):
            return
        old = Path(previous.split('"')[1]).parent
        if (old/'portable.flag').exists() or not (old/'Uninstall.exe').is_file():
            return
        if load()['login'] and read_login_value(RUN_KEY)==previous:
            set_login(True)
            fast_login(True)
    except (OSError, ValueError, IndexError):
        pass


def set_login(enable):
    import winreg

    value = login_command()
    if len(value) > 260 or login_state() in ("disabled", "unknown"):
        raise ValueError("login unavailable")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        try:
            before, kind = winreg.QueryValueEx(key, LOGIN_NAME)
        except FileNotFoundError:
            before = None
        if before is not None:
            if kind != winreg.REG_SZ or not isinstance(before, str):
                raise ValueError("login ownership")
            if before.casefold() != value.casefold():
                # Only an explicit enable action can replace another portable Dare.
                if not (enable and before.startswith('"') and before.lower().endswith('\\dare.exe" --login')
                        and before.count('"') == 2):
                    raise ValueError("login ownership")
        if enable:
            winreg.SetValueEx(key, LOGIN_NAME, 0, winreg.REG_SZ, value)
        elif before is not None:
            winreg.DeleteValue(key, LOGIN_NAME)
    return before


def restore_login(enable, previous):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                        winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        if read_login_value(RUN_KEY) != (login_command() if enable else None):
            return
        if previous is not None:
            winreg.SetValueEx(key, LOGIN_NAME, 0, winreg.REG_SZ, previous)
        elif enable:
            winreg.DeleteValue(key, LOGIN_NAME)


class Shell:
    def __init__(self, window, backend, startup):
        self.window = window
        self.backend = backend
        self.app = QApplication.instance()
        self.app.setQuitOnLastWindowClosed(False)
        self.server = QLocalServer(self.app)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        if not self.server.listen(PIPE):
            raise OSError("Cannot start Dare activation pipe")
        self.server.newConnection.connect(self.receive)
        self.login_server = QLocalServer(self.app)
        self.login_server.setSocketOptions(QLocalServer.UserAccessOption)
        if not self.login_server.listen(PIPE + "-login"):
            raise OSError("Cannot start Dare login pipe")
        self.login_server.newConnection.connect(self.receive_login)
        self.login_handled = getattr(backend, "early_connect", False)
        self.tray = QSystemTrayIcon(self.app.windowIcon(), self.app)
        self.menu = QMenu()
        self.menu.addAction("Показать окно", self.show)
        self.menu.addAction("Свернуть", self.hide)
        self.menu.addSeparator()
        self.connect_action = self.menu.addAction("Подключить", backend.toggle)
        self.tun_active = False
        self.port_warning = False
        self.tun_action = self.menu.addAction("Выключить TUN", self.disconnect_tun)
        self.menu.addAction("Проверить", backend.check)
        self.menu.addAction("Диагностика", self.diagnostics)
        self.menu.addSeparator()
        self.menu.addAction("Выход", lambda: self.app.exit(0))
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activate)
        backend.networkChanged.connect(self.update)
        backend.configChanged.connect(self.update)
        backend.windowAction.connect(self.command)
        self.app.aboutToQuit.connect(self.close)
        self.window.visibilityChanged.connect(self.activity)
        self.activity()
        self.update()
        c = load()
        if not self.window.property("welcoming"):
            self.connect_at_login()
        if startup and c["login_hidden"] and c["tray"]:
            QTimer.singleShot(5000, self.ensure_access)
        else:
            self.show()

    def activity(self):
        visible = self.window.isVisible() and self.window.windowState() != Qt.WindowMinimized
        self.backend.timer.setInterval(800 if visible else 4000)

    def ensure_access(self):
        if not self.tray.isVisible() or not self.tray.isSystemTrayAvailable():
            self.show()

    def connect_at_login(self):
        if self.login_handled:
            return
        self.login_handled = True
        c = load()
        if c["login_connect"] and self.backend.started is None and not self.backend.runner:
            self.backend.toggle()

    def receive_login(self):
        while self.login_server.hasPendingConnections():
            client = self.login_server.nextPendingConnection()
            client.close()
            client.deleteLater()
        self.connect_at_login()

    def receive(self):
        while self.server.hasPendingConnections():
            client = self.server.nextPendingConnection()
            client.close()
            client.deleteLater()
        self.show()

    def disconnect_tun(self):
        # A menu left open across a disconnect must not start a new UAC request.
        if self.backend.tunnel and self.backend.tunnel.busy:
            self.backend.toggleTun()

    def update(self):
        net = self.backend.network
        state = net["tunnel"]["state"]
        if net["phase"] == "error" and net["detail"].startswith("Порт занят"):
            if not self.port_warning and self.tray.isVisible() and not self.window.isVisible():
                self.tray.showMessage("Dare", net["detail"], QSystemTrayIcon.Warning, 8000)
                self.port_warning = True
        elif net["phase"] in ("online", "off"):
            self.port_warning = False
        if self.tun_active and state != "active":
            warning = "TUN отключается. Приложения могут выходить в сеть напрямую."
            if self.window.isVisible() and self.window.windowState() != Qt.WindowMinimized:
                self.backend.notice.emit(warning)
            elif self.tray.isVisible():
                self.tray.showMessage("Dare", warning, QSystemTrayIcon.Warning, 7000)
        self.tun_active = state == "active"
        self.tun_action.setVisible(net["tunnel"]["busy"])
        self.tun_action.setEnabled(state in ("active", "starting"))
        self.tun_action.setText("Отменить запуск TUN" if state == "starting" else "Выключить TUN")
        self.tray.setToolTip("Dare · " + net["heading"] + (" · TUN" if state == "active" else ""))
        self.tray.setVisible(self.backend.config["tray"])
        self.connect_action.setText("Отключить" if net["running"] else "Подключить")
        self.connect_action.setEnabled(net["phase"] != "stopping")
        if not self.tray.isVisible() and not self.window.isVisible():
            self.show()

    def show(self):
        if self.window.windowState() == Qt.WindowMinimized:
            self.window.showNormal()
        else:
            self.window.show()
        self.window.raise_()
        self.window.requestActivate()

    def hide(self):
        if self.tray.isVisible() and self.tray.isSystemTrayAvailable():
            self.window.hide()
        else:
            self.window.showMinimized()

    def command(self, action):
        if action == "quit":
            self.app.exit(0)
        elif action == "tray":
            self.hide()

    def activate(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show()

    def diagnostics(self):
        self.window.setProperty("page", 4)
        self.show()

    def close(self):
        self.tray.hide()
        self.server.close()
        self.login_server.close()
        self.menu.close()
