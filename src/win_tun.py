"""One explicit UAC request per session. No elevation or persisted flag at login."""
import _winapi as win
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import threading
import time

ROOT = Path(__file__).resolve().parent
MESSAGES = {
    0: "Системный туннель выключен",
    10: "Нужны права администратора для сетевого компонента",
    11: "Не совпадает версия сетевого ядра",
    12: "Туннель Dare уже занят",
    13: "Запуск отменён",
    14: "Не удалось запустить защищённый процесс",
    15: "Сетевое ядро TUN завершилось",
    16: "Завершилось приложение",
    17: "Общий порт Dare недоступен или сменил владельца",
    18: "Интерфейс не ответил вовремя. Туннель остановлен",
    19: "Пробный сеанс завершён",
    20: "Адаптер Wintun не появился",
    21: "Ошибка запуска или очистки TUN",
    22: "Адаптер DareTun отключился",
    23: "После остановки остался адаптер DareTun. Проверьте состояние сети Windows",
    1223: "Запрос прав отменён",
}


class ExecuteInfo(ct.Structure):
    _fields_ = [
        ("size", wt.DWORD), ("mask", wt.ULONG), ("window", wt.HWND),
        ("verb", wt.LPCWSTR), ("file", wt.LPCWSTR), ("params", wt.LPCWSTR),
        ("directory", wt.LPCWSTR), ("show", ct.c_int), ("instance", wt.HANDLE),
        ("items", wt.LPVOID), ("class_name", wt.LPCWSTR), ("key", wt.HKEY),
        ("hotkey", wt.DWORD), ("icon", wt.HANDLE), ("process", wt.HANDLE),
    ]


def spawn(root, args, elevate):
    shell = ct.WinDLL("shell32", use_last_error=True)
    execute = shell.ShellExecuteExW
    execute.argtypes = [ct.POINTER(ExecuteInfo)]
    execute.restype = wt.BOOL
    info = ExecuteInfo(size=ct.sizeof(ExecuteInfo), mask=0x40 | 0x100 | 0x400,
                       verb="runas" if elevate else "open", file=str(root / "DareTun.exe"),
                       params=args, directory=str(root), show=0)
    if not execute(ct.byref(info)) or not info.process:
        raise ct.WinError(ct.get_last_error())
    return info.process


class Session:
    def __init__(self, root=ROOT):
        self.root = root
        self.handles = []
        self.code = None
        self.state = "off"
        self.port = None
        self.launch = None
        self.process = None

    @property
    def busy(self):
        return bool(self.handles)

    def start(self, port, mode="start"):
        if self.busy or type(port) is not int or not 1 <= port <= 65535:
            return False
        if mode not in ("start", "trial", "rehearse"):
            raise ValueError("mode")
        self.code = None
        self.port = port
        self.state = "starting"
        self.began = time.monotonic()
        try:
            for manual in (False, True, True):
                self.handles.append(win.CreateEventW(0, manual, False, None))
            self.pulse, self.cancel, self.ready = self.handles
            win.SetEvent(self.pulse)
            args = " ".join(map(str, (mode, port, os.getpid(), *self.handles)))

            def request():
                try:
                    self.process = spawn(self.root, args, mode != "rehearse")
                except OSError as exc:
                    self.code = exc.winerror or 21

            self.launch = threading.Thread(target=request, daemon=True)
            self.launch.start()
            return True
        except (OSError, RuntimeError):
            self.finish(21)
            return False

    def stop(self):
        if self.busy:
            self.state = "stopping"
            win.SetEvent(self.cancel)

    def finish(self, code):
        self.code = code
        self.state = "off" if code in (0, 13, 19, 1223) else "error"
        for handle in self.handles:
            win.CloseHandle(handle)
        self.handles.clear()
        if self.process:
            win.CloseHandle(self.process)
            self.process = None

    def tick(self, port):
        # Only the GUI thread renews this lease. A frozen GUI cannot keep routes alive.
        if self.busy:
            if port != self.port or (self.state == "starting" and time.monotonic()-self.began > 90):
                self.stop()
            if self.state != "stopping":
                win.SetEvent(self.pulse)
            if not self.launch.is_alive():
                if not self.process:
                    self.finish(self.code or 21)
                elif win.WaitForSingleObject(self.process, 0) == 0:
                    self.finish(win.GetExitCodeProcess(self.process))
                elif self.state == "starting" and win.WaitForSingleObject(self.ready, 0) == 0:
                    self.state = "active"
        text = {"starting": "Ожидаем разрешение Windows и запуск адаптера",
                "active": "Адаптер TUN включён",
                "stopping": "Восстанавливаем маршруты"}.get(
                    self.state, MESSAGES.get(self.code, f"Ошибка TUN ({self.code})") if self.code is not None
                    else "Подключите прокси, чтобы включить TUN" if not port
                    else "Для включения Windows запросит права администратора")
        return dict(state=self.state, detail=text, busy=self.busy, available=bool(port))
