"""Dare for Qt Quick. Never send stored WireGuard private keys to QML."""

import os
import configparser
import sys
import base64
import tempfile
from contextlib import contextmanager
from availability import buckets
from pathlib import Path
import time
import threading

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
if os.name == "nt":
    LOCAL_APPS = Path(os.environ["LOCALAPPDATA"])
    # Small static panels used substantially less memory on the Windows laptop.
    # Keep explicit Qt backend choices intact.
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    os.environ["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    os.environ["LOCALAPPDATA"] = str(ROOT.parent / "Data" if (ROOT.parent / "portable.flag").exists() else LOCAL_APPS / "Dare Modular")
    os.environ["QT_PLUGIN_PATH"] = str(ROOT / "bin/PySide6/plugins")
    os.environ["QML_IMPORT_PATH"] = str(ROOT / "bin/PySide6/qml")
    for key in ["QML2_IMPORT_PATH", "QT_QUICK_CONTROLS_CONF", "QT_QPA_PLATFORM_PLUGIN_PATH"]:
        os.environ.pop(key, None)
os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"
from PySide6.QtCore import QObject, Property, Signal, Slot, QTimer, QUrl, QEvent
from PySide6.QtGui import QGuiApplication, QFontDatabase, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from model import (
    import_wg,
    STATE,
    save,
    load,
    file_lock,
    settings_lock,
    validate,
    ports,
    tor_proxy_port,
    port_errors,
    SLOTS,
    MODES,
    bridge_changes,
    wg,
)
import routing
import countries
import torlog
import bridges
import worker
import actions
from domains import domain_key

LABELS = {
    "AUTO": "Авто",
    "Web": "Авто",
    "DIRECT": "Напрямую",
    "REJECT": "Запрещено",
    "Onion": "Tor",
    "WarpOnly": "WARP",
    "Primary": "Основной WARP",
    "Backup": "Запасной WARP",
    "UDP": "WARP",
    "VideoUDP": "WARP",
}
TRANSPORTS = ["Автоматически", "Только из списка", "Прямой Tor", "Snowflake", "obfs4", "Meek", "WebTunnel"]
SERVICES = {
    "ChatGPT": "chatgpt.com",
    "Gemini": "gemini.google.com",
    "YouTube": "youtube.com",
    "Telegram": "telegram.org",
    "Discord": "discord.com",
}


def name(x):
    return LABELS.get(x, x)


def route_changes(rows, now):
    labels = {"Web": "Сайты (TCP)", "UDP": "UDP", "YouTube": "YouTube",
              "VideoUDP": "YouTube (UDP)", "Telegram": "Telegram Web",
              "Telegram Native": "Приложение Telegram", "Discord": "Discord"}
    paths = {**LABELS, "REJECT": "Нет выхода", "Tor": "Tor"}
    previous = {}
    changes = []
    for start, end, state, _, routes in rows:
        if end <= now - 86400 or start > now:
            continue
        if state != "on":
            previous = {}
            continue
        grouped = {}
        for key, label in labels.items():
            old, new = previous.get(key), routes.get(key)
            if old and new and old != new:
                grouped.setdefault((old, new), []).append(label)
        if grouped and start > now - 86400:
            stamp = time.localtime(start)
            day = "Вчера, " if stamp[:3] != time.localtime(now)[:3] else ""
            for (old, new), groups in grouped.items():
                changes.append(dict(when=day+time.strftime("%H:%M:%S", stamp),
                                    groups=", ".join(groups), before=paths.get(old, old),
                                    after=paths.get(new, new), blocked=new == "REJECT"))
        previous = routes
    return changes[-5:][::-1]


def service_status(status, tor_ready):
    results = status.get("services", {})
    paths = [p for p in (*SLOTS, "Tor") if any(p+"."+k in results for k in worker.SERVICES)]
    services = []
    for service in worker.SERVICES if paths else ():
        route = status.get("routes", {}).get(service)
        cells = []
        for path in paths:
            result = results.get(path+"."+service)
            if path == "Tor" and not tor_ready:
                result = None
                label = "Проверяем"
            elif result is None:
                label = "Нет данных"
            else:
                label = "Доступен" if result else "Ошибка"
            cells.append(dict(path=name(path), label=label, ok=result))
        selected = "Нет выхода" if route == "REJECT" else name(route) if route else "Не выбран"
        services.append(dict(label=service, path=selected, cells=cells,
                             detail=", ".join(c["path"]+" — "+c["label"] for c in cells)))
    return [name(p) for p in paths], services


def rate(n):
    if n is None:
        return "—"
    for unit in ["Б/с", "КБ/с", "МБ/с", "ГБ/с"]:
        if n < 1024:
            return (f"{n:.1f}" if n % 1 else str(int(n))) + " " + unit
        n /= 1024
    return "—"


@contextmanager
def task_directory():
    directory = tempfile.TemporaryDirectory(dir=STATE)
    try:
        yield Path(directory.name)
    finally:
        # Closing the Windows job can return before Chromium releases its profile.
        deadline = time.monotonic() + 5
        while True:
            try:
                directory.cleanup()
                break
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.1)


PROBE_LABELS = {"ok": "Успешно", "limited": "Ограничение", "failed": "Сбой"}


def probe_result(snapshot):
    """Only accept a coherent set of results from a diagnostics process."""
    n, total = snapshot.get("n"), snapshot.get("total")
    lines, outcomes = snapshot.get("lines"), snapshot.get("outcomes")
    if not (type(n) is int and type(total) is int and 0 < n <= total
            and isinstance(lines, list) and isinstance(outcomes, list)
            and n == len(lines) == len(outcomes) and all(isinstance(s, str) for s in lines)
            and all(isinstance(x, str) and x in PROBE_LABELS for x in outcomes)):
        raise ValueError("Incomplete diagnostics")
    summary = (f"Успешно {outcomes.count('ok')} · с ограничениями {outcomes.count('limited')}"
               f" · сбоев {outcomes.count('failed')}")
    return dict(done=n, total=total, lines=lines, outcomes=outcomes, summary=summary)


class Backend(QObject):
    keyboardChanged = Signal()

    @Property(bool, notify=keyboardChanged)
    def keyboardFocus(self):
        return self._keyboard

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind in (QEvent.KeyPress, QEvent.MouseButtonPress, QEvent.TouchBegin):
            keyboard = kind == QEvent.KeyPress
            if self._keyboard != keyboard:
                self._keyboard = keyboard
                self.keyboardChanged.emit()
        return False

    configChanged = Signal()
    networkChanged = Signal()
    notice = Signal(str)
    scanned = Signal(str)
    previewChanged = Signal()

    @Property(str,notify=previewChanged)
    def cameraPreview(self):
        return self.frame

    @Property("QVariantList",notify=previewChanged)
    def cameraBox(self):
        return self.camera_box

    windowAction = Signal(str)
    completed = Signal(object)
    geoReady = Signal(str)
    profileEditFinished = Signal(bool, str)

    def __init__(self):
        super().__init__()
        self.completed.connect(self.finish)
        self._keyboard = False
        if QGuiApplication.instance():
            QGuiApplication.instance().installEventFilter(self)
        self.runner = None
        self.sourceCancel = threading.Event()
        self.taskCancel = threading.Event()
        self.task = ""
        self.taskReport = ""
        self.probeStatus = dict(state="", done=0, total=0, title="", routes="", lines=[],
                                outcomes=[], summary="", path=0, service="Все")
        self.checkRequest = None
        self.frame = ""
        self.camera_box = [0]*5
        self.timeline = []
        self.timelineTime = 0
        self.events = []
        self.lastAddresses = None
        self.previousTick = None
        self.fetching = False
        self.editor_snapshot = None
        self.bridge_stamp = ()
        self.profileBusy = False
        self.profile_edit = None
        self.geo_thread = None
        self.profileMessage = ""
        self.started = None
        self.batch = ""
        self.pingInfo = dict(key="", done=0, total=0, ok=0, status="", stopping=False)
        self.cancel = threading.Event()
        self.bridge_thread = None
        self.task_thread = None
        self.source_thread = None
        self.before = None
        self.restore_snapshot = None
        self.undo_snapshot = None
        self.revision = 0
        self.pending = None
        self.current = {}
        self.tunnel = None
        self.discord = None
        self.discordInfo = {}
        if os.name == "nt":
            from win_tun import Session
            self.tunnel = Session()
            from win_discord import Binding
            self.discord = Binding(LOCAL_APPS)
            if self.discord.file.exists():
                self.syncDiscord()
            else:
                QTimer.singleShot(1500, self.syncDiscord)
            self.discordTimer = QTimer(self, interval=30000)
            self.discordTimer.timeout.connect(self.syncDiscord)
            if self.discord.file.exists():
                self.discordTimer.start()
        self.refresh()
        self.poll()
        self.timer = QTimer(self, interval=800)
        self.timer.timeout.connect(self.poll)

    @Slot(object)
    def finish(self, callback):
        callback()

    @Slot(result=bool)
    def reduceMotion(self):
        if os.name != "nt":
            return False
        import ctypes
        enabled = ctypes.c_int(1)
        # SPI_GETCLIENTAREAANIMATION, the Windows Accessibility animation preference.
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
        return not enabled.value

    @Property("QVariantMap", notify=configChanged)
    def config(self):
        return self.visible

    @Property("QVariantMap", notify=networkChanged)
    def network(self):
        return self.current

    def refresh(self, *, from_poll=False):
        c = load()
        self.route_tables = {"": c["rules"], **c["imports"], "builtin": {
            k: c["overrides"].get(k, v) for k, v in routing.BUILTINS.items()
        }}
        self.disabled = set(c["disabled_rules"])
        self.revision += 1
        health = worker.snapshot("health.json")
        live = bridges.live_pool() if self.runner else []
        guards = worker.snapshot("tor/guards.json") if live else {}
        self.bridge_stamp = self.bridgeStamp()

        def row(b, i):
            h = health.get(bridges.digest(b), {})
            tag = (
                b.split()[0] if b.split()[0] in ("obfs4", "snowflake", "meek_lite", "webtunnel") else "Tor"
            )
            source = "автоматический" if b in c["automatic"] else "добавлен вручную"
            details = []
            if b in live:
                details.append("В цепочке" if bridges.guard(b, guards) == 3 else "В наборе")
            if h.get("paused"):
                details.append("На паузе")
            if h.get("recovering"):
                details.append("В резерве")
            if h.get("error"):
                details.append(h["error"])
            if h.get("last_ok"):
                details.append("Успех " + time.strftime("%d.%m %H:%M", time.localtime(h["last_ok"])))
            if h.get("missed"):
                details.append(f"Сбоев {h['missed']} за {int(h.get('observed',0)//3600)} ч наблюдения")
            if h.get("next") and b not in c["disabled"]:
                details.append("Проверка " + time.strftime("%d.%m %H:%M", time.localtime(h["next"])))
            return dict(
                identity=bridges.digest(b),
                latency=h.get("ms") if h.get("ok") else None,
                measured=bool(h),
                passed=bool(h.get("ok")),
                transport=tag,
                origin=source,
                detail=" · ".join(details),
                title=f"{i + 1}  ·  {tag}  ·  {source}",
                active=b not in c["disabled"],
                state="Нет измерений"
                if not h
                else (
                    f"HTTPS · {h['ms']} мс"
                    if h.get("ok") and h.get("ms") is not None
                    else "HTTPS подтверждён"
                    if h.get("ok")
                    else "Нет ответа"
                ),
            )

        self.pendingUdp = c.get("udp_unconfirmed",[])
        self.visible = {
            k: c[k]
            for k in ("tor", "warp", "port", "history", "probes", "background", "zones", "strict_nodes")
        }
        self.visible.update(
            {
                k: c[k]
                for k in (
                    "login",
                    "login_hidden",
                    "login_connect",
                    "tray",
                    "close_action",
                    "geo_unknown",
                    "pool_size",
                    "country",
                )
            }
        )
        self.visible.update(
            discord=self.discordInfo,
            upstream=str(c.get("upstream") or ""),
            requestTransport=c["bridge_transport"],
            manual=c["mode"]=="manual",
            ports=list(ports(c)),
            listeners=[True, c["tor_listener"], c["warp_listener"]],
            profiles=[s in c["profiles"] for s in SLOTS],
            profileBusy=self.profileBusy,
            profileMessage=self.profileMessage,
            candidate=self.pendingProfile(),
            draft=actions.draft_info(),
            warpReport=actions.warp_report(),
            registrationAfter=actions.registration_after(),
            registrationIssue=worker.snapshot("warp-registration.json").get("reason",""),
            activating=bool(actions.pending_activation()),
            transports=TRANSPORTS,
            transport=TRANSPORTS[MODES.index(c["mode"])],
            bridges=[row(b, i) for i, b in enumerate(c["bridges"])],
            revision=self.revision,
            defaultExits=" ".join(countries.FACTORY["exit_nodes"]),
            allowed=" ".join(c["exit_nodes"]),
            deny=" ".join(c["exclude_nodes"]),
            exclude=" ".join(c["exclude_exits"]),
            countries=(f"Стран выхода · {len(c['exit_nodes'])}" if c["exit_nodes"] else "Автоматически")
            + (f"  ·  исключено {len(c['exclude_exits']) + len(c['exclude_nodes'])}"
               if c["exclude_exits"] or c["exclude_nodes"] else ""),
            ruleCount=len(c["rules"]),
            imported=sum(map(len, c["imports"].values())),
            undo=self.before is not None,
            fallback=name(c["fallback"]),
            fallbackIndex=routing.DESTS.index(c["fallback"]),
            services=[
                dict(label=k, domain=d, path=name(routing.explain_route(c, d)["tcp"]))
                for k, d in SERVICES.items()
            ],
            summary="Сервисы и личные правила  ·  Остальное — " + name(c["fallback"]),
        )
        self.syncLogin(notify=False)
        self.configChanged.emit()
        if not from_poll and not self.runner and hasattr(self, "timer"):
            self.poll()

    @Slot(result=str)
    def previewRestore(self):
        self.restore_snapshot = None
        if self.profileBusy or self.batch or self.fetching:
            self.notice.emit("Дождитесь окончания проверки или загрузки")
            return ""
        try:
            current = load()
            keep = {"schema", "bridge_revision", "login", "login_hidden", "login_connect",
                    "tray", "close_action", "history", "probes", "background", "tun"}
            for name in ("working.json", "previous.json"):
                if not (STATE / name).is_file():
                    continue
                saved = load(name)
                changes = {k: saved[k] for k in current if k not in keep and k in saved and saved[k] != current[k]}
                if not changes:
                    continue
                target = dict(current, **changes)
                validate(target)
                self.restore_snapshot = current, changes
                base, tor, warp = ports(target)
                if not target["tor_listener"]:
                    tor = "выкл."
                if not target["warp_listener"]:
                    warp = "выкл."
                return (f"Общий порт {base} · Tor {tor} · WARP {warp}\n"
                        f"Мостов {len(target['bridges'])} · Профилей WARP {len(target['profiles'])}")
            self.notice.emit("Нет другой сохранённой рабочей конфигурации")
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            self.notice.emit("Не удалось прочитать рабочие настройки")
        return ""

    @Slot(result=bool)
    def restoreWorking(self):
        snapshot, self.restore_snapshot = self.restore_snapshot, None
        if snapshot is None:
            return False
        current, changes = snapshot
        return self.update(_restore=current, **changes)

    @Slot()
    def cancelRestore(self):
        self.restore_snapshot = None

    def update(self, _expected=None, _restore=None, **changes):
        try:
            with settings_lock():
                c = load()
                if _restore is not None and (c != _restore or self.profileBusy or self.batch or self.fetching):
                    self.notice.emit("Настройки изменились. Откройте восстановление заново.")
                    return False
                if _expected is not None and any(c[k] != _expected[k] for k in worker.BRIDGE_FIELDS + ("mode","tor")):
                    self.notice.emit("Список изменился. Откройте его заново.")
                    return False
                old = {k: c[k] for k in changes}
                c.update(changes)
                validate(c)
                if "bridges" in changes or "disabled" in changes:
                    c["bridge_revision"] += 1
                    allowed = {bridges.digest(v) for v in c["bridges"] if v not in c["disabled"]}
                    if worker.snapshot("tor-preferred.json").get("key") not in allowed:
                        (STATE/"tor-preferred.json").unlink(missing_ok=True)
                    keep = {bridges.digest(v) for v in c["bridges"]}
                    save(STATE/"health.json", {k:v for k,v in worker.snapshot("health.json").items() if k in keep})
                rebind = self.discord and self.discord.file.exists() and old.get("port", c["port"]) != c["port"]
                if rebind:
                    self.discord.apply(c["port"])
                try:
                    save(STATE / "settings.json", c)
                except Exception:
                    if rebind:
                        self.discord.apply(old["port"])
                    raise
            if rebind:
                self.syncDiscord()
            if self.runner and not c["tor"] and not (c["warp"] and c["profiles"]):
                worker.stop.set()
            self.before = old if "profiles" not in old else None
            self.undo_snapshot = c if "bridges" in old else None
            self.refresh()
            worker.wake.set()
            self.notice.emit("Порт обновлён. Перезапустите Discord." if rebind else "Изменения сохранены")
            return True
        except Exception as e:
            if self.discord and "port" in changes and self.discord.file.exists():
                self.syncDiscord()
                self.notice.emit("Не удалось сохранить порт. Проверьте привязку Discord.")
                return False
            self.notice.emit(
                {
                    "no-bridges": "Добавьте хотя бы один мост",
                    "country-conflict": "Исключения важнее. Удалите повторяющуюся страну из одного списка.",
                    "geoip": "Не удалось проверить базы GeoIP. Страны не изменены.",
                    "ports": "Порты пересекаются или заняты внутренними службами",
                    "duplicate-key": "Этот ключ уже используется",
                }.get(str(e), "Проверьте параметры")
            )
            self.refresh()
            return False

    @Slot()
    def undo(self):
        if self.before and self.undo_snapshot:
            # Retain bridges that arrived since the edit being undone.
            cfg = load()
            extra = [v for v in cfg["automatic"] if v not in self.undo_snapshot["bridges"]]
            prior = dict(cfg, **self.before)
            changes = bridge_changes(prior, extra, automatic=True)
            if self.update(_expected=cfg, **dict(self.before, **changes)):
                self.before = None
                self.undo_snapshot = None
                self.refresh()
            return
        if self.before and self.update(**self.before):
            self.before = None
            self.refresh()

    @Slot(str, bool)
    def option(self, k, v):
        if k in ("tor", "warp", "history", "background", "probes", "zones"):
            self.update(**{k: v})

    @Slot(QUrl)
    def chooseDiscord(self, url):
        from win_discord import Conflict
        try:
            with settings_lock():
                self.discord.select(Path(url.toLocalFile()))
            self.syncDiscord()
        except (Conflict, OSError) as exc:
            self.notice.emit(str(exc) if isinstance(exc, Conflict) else "Проверьте доступ к папке Discord.")

    @Slot()
    def syncDiscord(self):
        if not self.discord:
            return
        from win_discord import Conflict
        bound = self.discord.file.exists()
        voice = False
        try:
            port = load()["port"]
            with settings_lock():
                self.discord.apply(port, recover_only=not bound)
            if not bound and self.discord.file.exists():
                bound = True
                self.discordTimer.start()
            mode, _ = self.discord.detect()
            if bound:
                detail = f"{mode} · SOCKS5 127.0.0.1:{port}. Запускайте Discord после подключения Dare."
            elif mode.startswith("Drover"):
                detail = f"Найден {mode}. Dare настроит прокси для мода и обновлятора. Прежние настройки и ярлыки можно вернуть."
            else:
                detail = "Открывайте Discord с привычного значка. Dare настроит прокси для приложения и обновлятора."
            voice = mode == "Drover 0.11"
            if bound and self.discord.warning:
                detail += " " + self.discord.warning
            available = True
        except Exception as exc:
            detail = str(exc) if isinstance(exc, Conflict) else "Не удалось проверить файлы Discord."
            available = False
        info = dict(folder=str(self.discord.root), bound=bound, available=available, voice=voice, detail=detail)
        if info != self.discordInfo:
            self.discordInfo = info
            if hasattr(self, "visible"):
                self.visible["discord"] = info
                self.configChanged.emit()

    @Slot(bool)
    def bindDiscord(self, enabled):
        if not self.discord:
            return
        from win_discord import Conflict
        try:
            with settings_lock():
                if enabled:
                    self.discord.skipped.clear()
                    self.discord.apply(load()["port"])
                else:
                    self.discord.remove()
            if enabled:
                self.discordTimer.start()
            else:
                self.discordTimer.stop()
            self.notice.emit("Полностью закройте Discord и откройте его снова.")
        except Exception as exc:
            self.notice.emit(str(exc) if isinstance(exc, Conflict) else "Не удалось изменить настройки Discord.")
        self.syncDiscord()

    @Slot()
    def syncLogin(self, notify=True):
        if os.name != "nt":
            return
        from quick_shell import login_state
        state = login_state()
        hint = {
            "other": "В автозапуске другая сборка. Включите, чтобы запускать эту.",
            "disabled": "Windows отключила Dare. Разрешите запуск в диспетчере задач.",
            "unknown": "Не удалось проверить настройки Windows.",
        }.get(state, "")
        active = state == "enabled"
        # Portable copies share one profile. Only mirror an unambiguous Windows state.
        if state in ("enabled", "disabled", "missing") and (notify or self.visible["login"] != active):
            try:
                if load()["login"] != active:
                    with settings_lock():
                        c = load()
                        if c["login"] != active and login_state() == state:
                            save(STATE / "settings.json", dict(c, login=active))
            except (OSError, ValueError):
                hint = "Не удалось сохранить состояние автозапуска Windows."
        if self.visible.get("loginHint") != hint or self.visible["login"] != active:
            self.visible.update(login=active, loginHint=hint)
            if notify:
                self.configChanged.emit()

    @Slot(str, bool)
    def preference(self, k, v):
        if k not in ("login", "login_hidden", "login_connect", "tray"):
            return
        if k == "login":
            from quick_shell import set_login

            try:
                previous = set_login(v)
            except (ValueError, OSError):
                self.syncLogin(notify=False)
                self.notice.emit(self.visible.get("loginHint") or "Не удалось изменить автозапуск")
                self.configChanged.emit()
                return
        ok = self.update(**{k: v})
        if ok and k == "login":
            from quick_shell import fast_login
            if fast_login(v) is False and v:
                self.notice.emit("Включён обычный автозапуск. Планировщик Windows недоступен.")
        if not ok and k == "login":
            from quick_shell import restore_login
            try:
                restore_login(v, previous)
            except OSError:
                self.notice.emit("Проверьте автозапуск в Windows.")
        self.before = None
        self.refresh()

    @Slot(str)
    def setCloseAction(self, action):
        if action in ("quit", "tray"):
            self.update(close_action=action)
            self.before = None
            self.refresh()

    @Slot()
    def closeWindow(self):
        self.windowAction.emit("quit" if self.config["close_action"] == "quit" else "tray")

    @Slot(int)
    def mode(self, i):
        if 0<=i<len(MODES):
            self.update(mode=MODES[i])

    @Slot()
    def resetTor(self):
        self.update(**countries.FACTORY, bridge_transport="auto")

    @Slot(str, str, result="QVariantList")
    def countryList(self, query, raw):
        try:
            selected = set(countries.parse(raw))
        except ValueError:
            selected = set()
        query = query.strip().casefold().replace("ё", "е")
        rows = [
            dict(code=k, title=v, chosen=k in selected)
            for k, v in countries.names().items()
            if not query or k.startswith(query) or query in v.casefold().replace("ё", "е")
        ]
        return sorted(rows, key=lambda r: (r["code"] != query, r["title"]))

    @Slot(str, str, result=str)
    def toggleCountry(self, raw, code):
        try:
            rows = countries.parse(raw)
            if code in rows:
                rows.remove(code)
            elif code in countries.names():
                rows.append(code)
            return " ".join(rows)
        except ValueError:
            self.notice.emit("Исправьте коды и повторы в списке")
            return raw

    @Slot(str, str, str, bool, str, result=bool)
    def geography(self, a, e, d, s, unknown="auto"):
        try:
            return self.update(
                exit_nodes=countries.parse(a),
                exclude_exits=countries.parse(e),
                exclude_nodes=countries.parse(d),
                strict_nodes=s,
                geo_unknown=unknown,
            )
        except ValueError:
            self.notice.emit("Проверьте коды стран и повторы")
            return False

    @Slot(int)
    def pool(self, n):
        if 1 <= n <= 4:
            self.update(pool_size=n)

    @Slot(str, str, str, bool, bool, result="QVariantList")
    def portErrors(self, a, b, c, tor_enabled, warp_enabled):
        values = [int(v) if v.isascii() and v.isdigit() and len(v) <= 5 else None
                  for v in (a, b, c)]
        return port_errors(values, [True, tor_enabled, warp_enabled], int(self.visible["upstream"] or 0))

    @Slot(str, str, str, bool, bool, result=bool)
    def ports(self, a, b, c, tor_enabled=True, warp_enabled=True):
        errors = self.portErrors(a, b, c, tor_enabled, warp_enabled)
        if any(errors):
            self.notice.emit(next(e for e in errors if e))
            return False
        previous = ports(load())
        base = int(a)
        tor = int(b) if tor_enabled else previous[1]
        warp = int(c) if warp_enabled else previous[2]
        changes = dict(port=base, tor_port=tor, warp_port=warp,
                       tor_listener=tor_enabled, warp_listener=warp_enabled)
        if self.runner:
            current = load()
            try:
                worker.free_ports(dict(current, **changes), exclude=worker.reserved_ports(current))
            except OSError as exc:
                self.notice.emit(f"Порт {getattr(exc, 'port', '')} занят или недоступен. Настройки не изменены.")
                return False
        return self.update(**changes)

    @Slot(str, int, result=str)
    def explain(self, d, _):
        try:
            a = routing.explain_route(load(), d.strip(), worker.snapshot("exceptions.json"))
            return f"{a['source']}  ·  {a['key']}     TCP → {name(a['tcp'])}     UDP → {name(a['udp'])}"
        except ValueError:
            return "Введите домен без протокола и пути"

    @Slot(str, int, result=int)
    def ruleIndex(self, domain, revision):
        try:
            key = domain_key(domain.strip())
            if "|" + key not in self.disabled:
                return routing.DESTS.index(self.route_tables[""][key])
        except (KeyError, ValueError):
            pass
        return -1

    @Slot(str, int)
    def rule(self, d, i):
        try:
            k = domain_key(d)
            rules = load()["rules"]
            if i < 0:
                rules.pop(k, None)
            else:
                rules[k] = routing.DESTS[i]
            self.update(rules=rules, disabled_rules=sorted(self.disabled - {"|" + k}))
        except ValueError:
            self.notice.emit("Неверное доменное имя")

    @Slot(int)
    def fallback(self, index):
        if 0 <= index < len(routing.DESTS):
            self.update(fallback=routing.DESTS[index])

    @Slot(str, int, int, int, result="QVariantMap")
    def rulePage(self, query, section, page, revision):
        query = query.strip().lower()
        try:
            needle = query.encode("idna").decode()
        except UnicodeError:
            needle = query
        first = max(page, 0) * 25
        count = 0
        items = []
        for group, table in self.route_tables.items():
            if (2 if group == "builtin" else 1 if group else 0) != section:
                continue
            for key, target in table.items():
                if needle not in key and query not in group.lower():
                    continue
                if first <= count < first + 25:
                    items.append(dict(
                        key=key, group=group, path=name(target),
                        active=group + "|" + key not in self.disabled,
                        target=routing.DESTS.index(target) if target in routing.DESTS else 3,
                    ))
                count += 1
        return dict(rows=items, count=count)

    @Slot(str, str, str, int, str, int, result=bool)
    def editRule(self, group, key, new, target, action, revision):
        if (revision != self.revision or key not in self.route_tables.get(group, {})
                or action not in ("save", "toggle", "delete") or not 0 <= target < len(routing.DESTS)):
            self.notice.emit("Список изменился. Откройте правило заново")
            return False
        c = load()
        flags = set(c["disabled_rules"])
        identity = group + "|" + key
        changes = {}
        if action == "toggle":
            flags.symmetric_difference_update({identity})
        elif group == "builtin":
            flags.discard(identity)
            changes["overrides"] = c["overrides"]
            if action == "delete":
                changes["overrides"].pop(key, None)
            else:
                changes["overrides"][key] = routing.DESTS[target]
        else:
            if group and action == "delete":
                changes["imports"] = c["imports"]
                changes["imports"][group].pop(key, None)
            elif not group:
                changes["rules"] = c["rules"]
                changes["rules"].pop(key, None)
            flags.discard(identity)
            if action == "save":
                try:
                    new = domain_key(new)
                except (ValueError, UnicodeError):
                    self.notice.emit("Проверьте доменное имя")
                    return False
                if new in c["rules"]:
                    self.notice.emit("Для этого домена уже есть личное правило")
                    return False
                if group:
                    flags.add(identity)
                flags.discard("|" + new)
                changes["rules"] = c["rules"]
                changes["rules"][new] = routing.DESTS[target]
        return self.update(**changes, disabled_rules=sorted(flags))

    @Slot(bool, bool, result=bool)
    def resetRoutes(self, personal, imported):
        changes = dict(overrides={}, fallback="AUTO", zones=False)
        if personal:
            changes["rules"] = {}
        if imported:
            changes["imports"] = {}
        flags = [x for x in self.disabled if not x.startswith("builtin|")
                 and not (personal if x.startswith("|") else imported)]
        return self.update(**changes, disabled_rules=sorted(flags))

    @Slot(QUrl, result=str)
    def importSource(self, url):
        return Path(url.toLocalFile()).name[:80]

    @Slot(result=bool)
    def fetchGeo(self):
        if self.geo_thread and self.geo_thread.is_alive():
            return False
        if not self.runner or not self.current.get("torMs"):
            self.notice.emit("Дождитесь подключения Tor или выберите файл списка")
            return False
        port = tor_proxy_port(load())
        if worker.snapshot("status.json").get("tor_port") != port:
            self.notice.emit("Дождитесь обновления подключения Tor")
            return False

        def run():
            try:
                text = download_geoblock(port)
            except Exception:
                text = ""
            self.geoReady.emit(text)

        self.geo_thread = threading.Thread(target=run, daemon=True)
        self.geo_thread.start()
        return True

    @Slot(str, int, str, int, result="QVariantMap")
    def preview(self, s, i, source, other):
        self.pending = None
        group = source.strip()
        if (not group or len(group) > 80 or group in ("builtin", "@temp")
                or "|" in group or not group.isprintable()):
            return dict(ok=False, text="Проверьте название источника")
        if any(index not in range(len(routing.DESTS)) for index in (i, other)):
            return dict(ok=False, text="Выберите оба маршрута")
        try:
            cfg = load()
            changes, n = routing.preview(cfg, s, group, routing.DESTS[i], routing.DESTS[other])
            ok = bool(n["added"] or n["replaced"] or n["duplicates"])
            if ok:
                self.pending = (s, i, source, other, self.revision, changes)
            summary = (f"Добавится {n['added']} · замен {n['replaced']} · повторов {n['duplicates']}\n"
                       f"Исключений {n['excluded']} · пропущено {n['unsupported']} · защищено {n['protected']}")
            return dict(ok=ok, text=summary if ok else "Нет подходящих доменов.\n" + summary)
        except ValueError:
            return dict(ok=False, text="Проверьте размер и формат списка")

    @Slot(str, int, str, int, result=bool)
    def accept(self, s, i, source, other):
        if self.pending and self.pending[:5] == (s, i, source, other, self.revision):
            return self.update(**self.pending[5])
        self.notice.emit("Обновите предпросмотр")
        return False

    @Slot(str)
    def copy(self, text):
        QGuiApplication.clipboard().setText(text)

    @Slot(result=str)
    def journal(self):
        return torlog.render()

    @Slot(result=str)
    def bridgeText(self):
        self.editor_snapshot = load()
        return "\n".join(self.editor_snapshot["bridges"])

    @Slot(QUrl, bool, result=str)
    def importText(self, url, bridges_only):
        limit = 131072 if bridges_only else 4 * 1024 * 1024
        try:
            if url.isEmpty():
                value = QGuiApplication.clipboard().text()
            else:
                path = Path(url.toLocalFile())
                if not url.isLocalFile() or not path.is_file():
                    raise ValueError
                with path.open("rb") as stream:
                    value = stream.read(limit + 1).decode("utf-8-sig")
            if not value.strip() or len(value.encode()) > limit or "\x00" in value:
                raise ValueError
            value = value.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
            if bridges_only:
                from win_tor import parse_bridges

                value = "\n".join(parse_bridges(value.removeprefix("manual\n").removeprefix("automatic\n")))
            return value
        except (OSError, ValueError):
            self.notice.emit(
                "Проверьте текст мостов и размер до 128 КиБ"
                if bridges_only
                else "Ожидается текст UTF-8 до 4 МиБ"
            )
            return ""

    @Slot(str, result=int)
    def removedBridges(self, text):
        from win_tor import parse_bridges

        try:
            return len(set(load()["bridges"]).difference(parse_bridges(text)))
        except ValueError:
            self.notice.emit("Исправьте строки мостов")
            return -1

    @Slot(str, result=bool)
    def saveBridges(self, text):
        from win_tor import parse_bridges

        try:
            cfg = self.editor_snapshot or load()
            changes = bridge_changes(cfg, parse_bridges(text), replace=True)
            if cfg["mode"] == "manual" and not set(changes["bridges"]).difference(changes["disabled"]):
                changes["tor"] = False
            ok = self.update(_expected=cfg, **changes)
            if ok:
                self.editor_snapshot = None
            return ok
        except ValueError:
            self.notice.emit("Проверьте строки с мостами")
            return False

    @Slot(str, result=str)
    def withoutBridge(self, key):
        rows = self.bridgeText().splitlines()
        return "\n".join(b for b in rows if bridges.digest(b) != key)

    @Slot(str, result=bool)
    def stopsTor(self, text):
        from win_tor import parse_bridges
        cfg = load()
        return cfg["tor"] and cfg["mode"] == "manual" and not set(parse_bridges(text)).difference(cfg["disabled"])

    @Slot(str, bool)
    def bridge(self, key, on):
        cfg = load()
        i = next((i for i,b in enumerate(cfg["bridges"]) if bridges.digest(b) == key),None)
        if i is None:
            return
        off = set(cfg["disabled"])
        (off.discard if on else off.add)(cfg["bridges"][i])
        if not on and cfg["tor"] and cfg["mode"]=="manual" and not set(cfg["bridges"]).difference(off):
            self.notice.emit("Сначала выключите Tor или включите другой мост")
            self.refresh()
            return
        self.update(_expected=cfg, disabled=list(off))

    @Slot(str, str, str, result=bool)
    def bridgeSource(self, country, transport, port):
        if country.lower() not in countries.names() or transport not in ("auto","webtunnel","obfs4"):
            self.notice.emit("Проверьте код страны и транспорт")
            return False
        if port and not port.isdecimal():
            self.notice.emit("Укажите номер порта SOCKS5")
            return False
        return self.update(country=country.lower(), bridge_transport=transport, upstream=int(port) if port else None)

    @Slot()
    def fetchBridges(self):
        from win_modules import present
        if not present("tor"):
            self.modules.required.emit()
            self.notice.emit("Сначала установите модуль Tor")
            return
        if os.name != "nt" or self.fetching:
            return
        from win_moat import requested, replenish, manual_active
        if self.runner and load()["tor"]:  # Use the existing worker queue.
            if manual_active.is_set() or requested.is_set():
                return
            requested.set()
            self.poll()
            return
        self.sourceCancel.clear()
        self.fetching = True
        self.poll()

        def finish():
            self.fetching = False
            self.refresh()

        def run():
            try:
                replenish(self.sourceCancel, manual=True)
            finally:
                self.completed.emit(finish)

        self.source_thread = threading.Thread(target=run, daemon=True)
        self.source_thread.start()

    def bridgeStamp(self):
        stamp = []
        for name in ("settings.json","health.json","tor/guards.json","tor/torrc"):
            try:
                stamp.append((STATE/name).stat().st_mtime_ns)
            except OSError:
                stamp.append(None)
        return tuple(stamp)

    @Slot(str, bool)
    def pingBridge(self, key, allow_disabled):
        cfg = load()
        if not any(bridges.digest(v)==key for v in cfg["bridges"]):
            return
        self.ping(key,allow_disabled)

    @Slot()
    @Slot(int)
    def ping(self, index=-1, allow_disabled=False):
        from win_modules import present
        if not present("tor"):
            self.modules.required.emit()
            self.notice.emit("Сначала установите модуль Tor")
            return
        if self.batch:
            self.cancel.set()
            self.pingInfo.update(stopping=True, status="Останавливаем проверку…")
            self.poll()
            return
        cfg = load()
        lines = [b for j,b in enumerate(cfg["bridges"])
                 if (allow_disabled or b not in cfg["disabled"]) and index in (-1,j,bridges.digest(b))]
        if not lines:
            return self.notice.emit("Нет включённых мостов")
        self.cancel.clear()
        total = len(lines)
        self.pingInfo = dict(key="", done=0, total=total, ok=0, status="", stopping=False)

        def advance(n):
            if not self.cancel.is_set():
                self.batch = f"Отмена · {n} из {total}"
                self.pingInfo.update(key=bridges.digest(lines[n-1]), status=f"Проверяем мост {n} из {total}")
            self.poll()

        def recorded(ok):
            self.pingInfo["done"] += 1
            self.pingInfo["ok"] += int(ok)
            self.refresh()
            self.poll()

        def finish():
            info = self.pingInfo
            self.batch = ""
            status = "Отменено" if self.cancel.is_set() else "Готово" if info["done"] == total else "Проверка прервана"
            info.update(key="", stopping=False, status=f"{status} · Проверено {info['done']} из {total} · Успешно {info['ok']}")
            self.poll()

        advance(1)

        def check():
            try:
                for n, b in enumerate(lines, 1):
                    if self.cancel.is_set():
                        break
                    if n > 1:
                        self.completed.emit(lambda n=n: advance(n))
                    result = bridges.check_one(b, worker.inspect_bridge, self.cancel)
                    if result is not None:
                        self.completed.emit(lambda ok=bool(result.get("ok")): recorded(ok))
            finally:
                self.completed.emit(finish)

        self.bridge_thread = threading.Thread(target=check, daemon=True)
        self.bridge_thread.start()

    @Slot(int, QUrl)
    def importProfile(self, i, url):
        self._import_profile(i, url)

    @Slot(int)
    def pasteProfile(self, i):
        self._import_profile(i, None)

    def _import_profile(self, i, url):
        try:
            path = Path(url.toLocalFile()) if url is not None else None
            if path and path.stat().st_size > 65536:
                raise ValueError
            raw = import_wg(path.read_text(encoding="utf-8-sig") if path else QGuiApplication.clipboard().text())
            wg(raw, SLOTS[i])
            if not self.isolatedKey(raw):
                raise ValueError
        except Exception:
            self.notice.emit("Недопустимый или уже используемый профиль")
            return
        self.profileJob(i, lambda: actions.accept(SLOTS[i], raw, retry_ports=True))

    @Slot(int, result="QVariantList")
    def profileFields(self, i):
        self.profile_edit = None
        if self.profileBusy or i not in range(len(SLOTS)):
            return []
        slot = SLOTS[i]
        raw = load()["profiles"].get(slot)
        if not raw:
            return []
        return self._profile_fields(slot, raw, raw)

    def _profile_fields(self, slot, original, raw):
        node = wg(raw, slot)
        host = node["server"]
        endpoint = f"[{host}]" if ":" in host else host
        fields = {"Endpoint": f"{endpoint}:{node['port']}", "MTU": str(node["mtu"]),
                  "PersistentKeepalive": str(node["persistent-keepalive"])}
        fields.update({k: str(v) for k, v in node.get("amnezia-wg-option", {}).items()})
        self.profile_edit = (slot, original, raw, fields)
        return [dict(label=k, value=v) for k, v in fields.items()]

    @Slot()
    def cancelProfileEdit(self):
        self.profile_edit = None

    def _form_draft(self, draft, fields, values):
        if len(values) != len(fields) or any(
                not isinstance(v, str) or not v.strip() or not v.isprintable() for v in values):
            raise ValueError
        changes = {k.lower(): v.strip() for (k, old), v in zip(fields.items(), values) if old != v.strip()}
        if not changes:
            return draft
        lines = draft.splitlines()
        for n, line in enumerate(lines):
            label, sep, _ = line.partition("=")
            key = label.strip().lower()
            if sep and key in changes:
                lines[n] = label + "= " + changes.pop(key)
        for key, section in (("mtu", "[Interface]"), ("persistentkeepalive", "[Peer]")):
            if key in changes:
                pos = next(n for n, line in enumerate(lines) if line.strip().startswith(section))
                lines.insert(pos+1, key + " = " + changes.pop(key))
        if changes:
            raise ValueError
        return "\n".join(lines) + "\n"

    @Slot(int, "QVariantList", str, bool, bool, result="QVariantMap")
    def profileDraft(self, i, values, text, from_text, submit):
        if self.profileBusy or not self.profile_edit or i not in range(len(SLOTS)):
            return dict(error="Откройте профиль заново.")
        slot, original, draft, fields = self.profile_edit
        cfg = load()
        if slot != SLOTS[i] or cfg["profiles"].get(slot) != original:
            return dict(error="Профиль изменился. Откройте его заново.")
        try:
            marker = "<скрыт>"
            if from_text:
                # Restore only a complete PrivateKey assignment. Copying the marker
                # into a different directive must never disclose the stored key.
                raw = import_wg(text)
                if marker in text:
                    ini = configparser.ConfigParser(interpolation=None, delimiters=("=",))
                    ini.read_string(text)
                    if text.count(marker) != 1 or ini["Interface"]["privatekey"] != marker:
                        return dict(error="Оставьте <скрыт> только в строке PrivateKey или вставьте новый ключ.")
                    raw = text.replace(marker, wg(draft, slot)["private-key"])
            else:
                raw = self._form_draft(draft, fields, values)
            node = wg(raw, slot)
            if any(wg(v, k)["private-key"] == node["private-key"]
                   for k, v in cfg["profiles"].items() if k != slot):
                return dict(error="Этот ключ уже используется в другом профиле.")
            if not submit:
                if from_text:
                    return dict(fields=self._profile_fields(slot, original, raw))
                self.profile_edit = (slot, original, raw, fields)
                return dict(text=raw.replace(node["private-key"], marker))
        except configparser.Error as exc:
            line = getattr(exc, "lineno", None)
            return dict(error=f"Проверьте строку {line} файла .conf." if line else "Проверьте разделы и повторы в .conf.")
        except (ValueError, KeyError, StopIteration, TypeError, AttributeError):
            return dict(error="Проверьте разделы Interface и Peer, ключи, адреса и параметры .conf."
                        if from_text else "Укажите IP и порт Endpoint, MTU от 1280 до 9000 и корректные параметры WARP.")
        if raw == original:
            return dict(unchanged=True)
        self.profileJob(i, lambda: actions.accept(slot, raw, expected=original), store=False, editing=True)
        return dict(pending=True)

    def isolatedKey(self, raw):
        key = wg(raw, "Primary")["private-key"]
        return all(wg(r, s)["private-key"] != key for s, r in load()["profiles"].items())

    def pendingProfile(self):
        try:
            return actions.pending_candidate() is not None or bool(actions.pending_activation())
        except (OSError, ValueError, KeyError):
            return False

    def profileJob(self, i, operation, store=True, editing=False, progress="Проверяем HTTPS и STUN…"):
        from win_modules import present
        if not present("mihomo"):
            self.modules.required.emit()
            self.notice.emit("Сначала установите модуль Mihomo")
            return
        if self.profileBusy or i not in range(len(SLOTS)):
            return
        self.profileBusy = True
        self.profileMessage = progress
        self.refresh()

        def finish(message, success):
            self.profileBusy = False
            self.profileMessage = message
            if success and store:
                self.before = None
                (STATE/"warp-registration.json").unlink(missing_ok=True)
                self.update(warp=True)
            else:
                self.refresh()
            if editing:
                self.profileEditFinished.emit(success, message)
            else:
                self.notice.emit(message)

        def run():
            try:
                message = operation()
            except actions.Problem as e:
                message = str(e)
            except (BlockingIOError, PermissionError):
                message = "Профиль занят или доступ запрещён"
            except Exception:
                message = "Не удалось проверить профиль. Активные настройки сохранены."
            else:
                self.completed.emit(lambda: finish(message, True))
                return
            self.completed.emit(lambda: finish(message, False))

        threading.Thread(target=run, daemon=True).start()

    @Slot(int, bool)
    @Slot(int, bool, bool)
    def registerProfile(self, i, consent, viaTor=False):
        if not consent or os.name != "nt":
            return
        self.profileJob(i, lambda: actions.create_device(SLOTS[i], consent=True, via_tor=viaTor, fresh=True),
                        progress="Регистрация в Cloudflare через Tor…" if viaTor else "Регистрация в Cloudflare напрямую…")

    @Slot(int)
    @Slot(int, bool)
    def retryProfile(self, i, viaTor=False):
        def retry():
            if actions.pending_activation():
                return actions.create_device(SLOTS[i], consent=True, resume=True, via_tor=viaTor)
            raw = actions.pending_candidate()
            if not raw:
                raise actions.Problem("Нет сохранённого кандидата")
            return actions.accept(SLOTS[i], raw, retry_ports=True)

        self.profileJob(i, retry)

    @Slot(int, bool)
    def useDraft(self, i, tcpOnly):
        self.profileJob(i, lambda: actions.retry_draft(SLOTS[i], tcpOnly))

    @Slot(int, QUrl)
    def exportProfile(self, i, url):
        try:
            if not url.isLocalFile():
                raise ValueError
            path = Path(url.toLocalFile())
            if path.suffix.lower() != ".conf" or path.resolve().is_relative_to(STATE):
                raise ValueError
            self.notice.emit(actions.export_profile(path, load()["profiles"][SLOTS[i]]))
        except Exception:
            self.notice.emit("Не удалось сохранить файл .conf")

    @Slot(int)
    def probe(self, i):
        if self.runner and self.visible["warp"]:
            save(STATE / "check-profile", SLOTS[i])
            self.check()
            self.notice.emit("Запрошена проверка профиля WARP")
            return

        def test():
            cfg = load()
            raw = cfg["profiles"][SLOTS[i]]
            if not worker.candidate(raw):
                raise actions.Problem("Проверка HTTPS или STUN не прошла")
            worker.confirm_udp(cfg,[SLOTS[i]])
            return "HTTPS и STUN подтверждены"

        self.profileJob(i, test, False)

    @Slot(int)
    def removeProfile(self, i):
        c = load()["profiles"]
        c.pop(SLOTS[i], None)
        pending = [s for s in load().get('udp_unconfirmed',[]) if s in c]
        self.update(profiles=c, warp=bool(c),udp_unconfirmed=pending)

    @Slot(str,bool)
    def probeDomain(self, domain, reset):
        try:
            host = domain_key(domain.strip())
        except ValueError:
            self.notice.emit("Проверьте домен")
            return
        if self.runner and (reset or self.visible["probes"]):
            save(STATE/"request.json",dict(domain=host, reset=reset))
            self.notice.emit("Сбрасываем исключение…" if reset else "Проверка путей запрошена")
        else:
            self.notice.emit("Для проверки включите подключение и проверки доменов")

    @Slot()
    def cancelTask(self):
        if not self.task:
            return
        self.taskCancel.set()
        if self.task == "diagnostics":
            self.poll()

    @Slot(QUrl)
    def scan(self, url):
        self.runTask("qr", ["qr", url.toLocalFile()])

    @Slot(int, str)
    def diagnose(self, index, service):
        from win_modules import present
        if service == "YouTube" and not present("player"):
            self.modules.required.emit()
            self.notice.emit("Для проверки воспроизведения установите модуль проверки YouTube")
            return
        if not self.runner or service not in ("Все","Telegram","Discord","OpenAI","YouTube"):
            return
        cfg = load()
        status = worker.snapshot("status.json")
        paths = ["Proxy", "Tor", *SLOTS]
        if index not in range(len(paths)) or status.get("port") != cfg["port"]:
            self.notice.emit("Дождитесь подключения и повторите проверку.")
            return
        path = paths[index]
        tests = status.get("tests",{})
        if not tests.get(path if not index else path+".tcp",{}).get("ok"):
            self.notice.emit("Этот маршрут пока недоступен. Проверьте подключение или выберите другой маршрут.")
            return
        port = cfg["port"]
        if index:
            listeners = worker.profile(cfg,"test")["listeners"]
            port = next((l["port"] for l in listeners if l["name"]==path),None)
            if port is None:
                self.notice.emit("Включите выбранный канал или смените маршрут.")
                return
        udp = bool(cfg["warp"] and cfg["profiles"] and path!="Tor")
        title = "Общие правила" if not index else name(path)
        if self.task:
            return
        self.taskReport = title+" · "+service
        if index == 0 and service in ("Все", "OpenAI"):
            exceptions = worker.snapshot("exceptions.json")
            for host in ("chatgpt.com", "api.openai.com"):
                group = routing.explain_route(cfg, host, exceptions)["tcp"]
                route = status.get("routes", {}).get(group, group)
                if route == "REJECT" and group != route:
                    reason = "выключен" if group == "Onion" and not cfg["tor"] else "недоступен"
                    self.taskReport += f"\n{host} · {name(group)} {reason}, запросы заблокированы"
                else:
                    self.taskReport += f"\n{host} · TCP → {name(route)}"
        title, _, routes = self.taskReport.partition("\n")
        self.probeStatus = dict(state="running", done=0, total=0, lines=[], outcomes=[], summary="", title=title,
                                routes=routes, path=index, service=service)
        self.runTask("diagnostics", [str(port), "udp" if udp else "tcp", service])

    def runTask(self, kind, args):
        if self.task or os.name != "nt":
            return
        self.taskCancel.clear()
        self.task = kind
        self.timer.start()
        title = self.taskReport
        self.poll()

        def publish(partial):
            self.probeStatus = dict(self.probeStatus, **partial)
            heading, _, routes = title.partition("\n")
            lines = [f"{heading} · выполнено {partial['done']} из {partial['total']}", partial["summary"]]
            if routes:
                lines.append(routes)
            lines.extend(f"{PROBE_LABELS[outcome]} · {line}"
                         for outcome, line in zip(partial["outcomes"], partial["lines"]))
            self.taskReport = "\n".join(lines)
            self.poll()

        def run():
            result = None
            ok = False
            done = 0
            frames=None
            camera=kind=="qr" and not args[1]
            try:
                if camera:
                    import mmap,uuid
                    channel="Dare-"+uuid.uuid4().hex
                    from win_task import HEADER,FRAME_BYTES
                    frames=mmap.mmap(-1,FRAME_BYTES,tagname=channel)
                    sequence=0
                    args.append(channel)
                with task_directory() as folder:
                    command = [ROOT/"bin/python.exe","-B","-I",ROOT/"win_task.py",folder,*args]
                    deadline = time.monotonic() + (40 if kind=="qr" else 100)
                    with worker.child(command) as process:
                        while not self.taskCancel.wait(.016 if camera else .2):
                            finished = process.poll() is not None
                            snap = worker.snapshot(folder/"result.json") if kind=="diagnostics" else None
                            if kind == "diagnostics" and snap:
                                partial = probe_result(snap)
                                if partial["done"] > done:
                                    done = partial["done"]
                                    self.completed.emit(lambda data=partial: publish(data))
                            if frames:
                                stamp=int.from_bytes(frames[:4],'little')
                                if stamp!=sequence and not stamp%2:
                                    _,length,*box=HEADER.unpack_from(frames)
                                    jpeg=frames[HEADER.size:HEADER.size+length]
                                    if stamp==int.from_bytes(frames[:4],'little'):
                                        # Only stop a stalled camera, never a live search.
                                        deadline=time.monotonic()+40
                                        sequence=stamp
                                        self.camera_box=box
                                        self.frame="data:image/jpeg;base64,"+base64.b64encode(jpeg).decode()
                                        self.previewChanged.emit()
                            if finished or time.monotonic() >= deadline:
                                ok = finished and process.returncode == 0
                                if kind == "diagnostics":
                                    ok = ok and bool(snap) and done == snap["total"]
                                if ok and kind == "qr":
                                    # The isolated scanner uses DPAPI even for password profiles.
                                    import json
                                    from win_platform import PREFIX,transform
                                    data=(folder/"candidate.json").read_bytes()
                                    if not data.startswith(PREFIX):
                                        raise ValueError("candidate")
                                    result="\n".join(json.loads(transform(data[len(PREFIX):],False)))
                                break
            except (OSError, ValueError, RuntimeError):
                ok = False
            finally:
                if frames:
                    frames.close()
                def finish():
                    if kind == "diagnostics":
                        state = "cancelled" if self.taskCancel.is_set() else "finished" if ok else "failed"
                        self.probeStatus = dict(self.probeStatus, state=state)
                    self.task = ""
                    self.frame = ""
                    self.camera_box=[0]*5
                    self.previewChanged.emit()
                    if self.taskCancel.is_set():
                        if kind == "diagnostics":
                            self.taskReport += "\nПроверка отменена"
                    elif result:
                        self.scanned.emit(result)
                    elif not ok:
                        if kind == "diagnostics":
                            self.taskReport += "\nПроверка не завершена"
                        else:
                            self.notice.emit("Нет изображения с камеры. Проверьте разрешение Windows и закройте другие приложения, использующие камеру." if camera else "Не удалось прочитать мосты. Выберите изображение с QR-кодом моста Tor.")
                    self.poll()
                self.completed.emit(finish)

        self.task_thread = threading.Thread(target=run, daemon=True)
        self.task_thread.start()

    @Slot()
    def clearTraffic(self):
        save(STATE / "clear", "1")
        (STATE / "traffic.json").unlink(missing_ok=True)
        self.poll()
        self.notice.emit("История очищена")

    @Slot()
    def clearAvailability(self):
        try:
            worker.clear_history()
        except OSError:
            self.notice.emit("Не удалось очистить историю проверок. Повторите попытку.")
            return
        self.timelineTime = 0
        self.poll()
        self.notice.emit("История проверок и смены маршрутов очищена")

    @Slot()
    def check(self):
        if self.runner and self.checkRequest is None:
            self.checkRequest = (worker.snapshot("status.json").get("checked"), time.monotonic())
            worker.wake.set()
            self.poll()

    @Slot()
    def toggleTun(self):
        if not self.tunnel:
            return
        if self.tunnel.busy:
            self.tunnel.stop()
        elif self.runner and self.current.get("tunnel", {}).get("available") and not worker.stop.is_set():
            self.tunnel.start(self.visible["port"])
        self.poll()

    @Slot()
    def connectSetup(self):
        # A previous toggle can still be shutting down when the next route is enabled.
        if self.runner and worker.stop.is_set():
            self.startAfterStop = True
        elif not self.runner:
            self.toggle()

    @Slot()
    def toggle(self):
        if self.runner:
            if self.tunnel:
                self.tunnel.stop()
            self.taskCancel.set()
            self.cancel.set()
            self.sourceCancel.set()
            worker.stop.set()
            worker.wake.set()
        else:
            c = load()
            if not c["tor"] and not (c["warp"] and c["profiles"]):
                self.notice.emit("Сначала включите Tor или добавьте профиль WARP")
                return
            if os.name != "nt":
                self.notice.emit("Тест интерфейса Linux · подключение отключено")
                return
            from win_modules import present
            if not present("mihomo") or (c["tor"] and not present("tor")):
                self.modules.required.emit()
                self.notice.emit("Для подключения через Tor установите модуль Tor")
                return
            self.previousTick = None
            worker.stop.clear()
            worker.wake.clear()
            save(STATE / "status.json", dict(phase="starting"))
            (STATE / "tor/progress.json").unlink(missing_ok=True)
            self.runner = threading.Thread(target=worker.run_sessions, daemon=True)
            self.started = time.monotonic()
            self.runner.start()
        self.poll()

    @Slot()
    def poll(self):
        if self.runner and not self.runner.is_alive():
            self.runner = None
            if getattr(self, "startAfterStop", False):
                self.startAfterStop = False
                c = load()
                if c["tor"] or (c["warp"] and c["profiles"]):
                    self.connectSetup()
                    return
        if os.name == "nt" and self.runner:
            from PySide6.QtNetwork import QNetworkInterface
            tick = time.monotonic()
            if self.previousTick is None or tick-self.previousTick>5:
                addresses = {v.toString() for v in QNetworkInterface.allAddresses() if not v.isLoopback()}
                if self.previousTick and (tick-self.previousTick>20 or addresses!=self.lastAddresses):
                    from win_moat import network_changed
                    network_changed.set()
                    worker.network.set()
                    worker.wake.set()
                self.lastAddresses, self.previousTick = addresses, tick
        failed = STATE/"route-error.json"
        if failed.exists():
            issue = worker.snapshot("route-error.json")
            failed.unlink(missing_ok=True)
            self.refresh(from_poll=True)
            self.before = None
            self.notice.emit("Mihomo не принял правила. Восстановлены предыдущие." if issue.get("restored")
                             else "Не удалось подтвердить правила Mihomo. Проверьте подключение.")
        if self.bridge_stamp != self.bridgeStamp():
            self.refresh(from_poll=True)
        source = worker.snapshot("source.json")
        fetching = self.fetching
        if os.name == "nt" and self.runner:
            from win_moat import requested, manual_active
            fetching = fetching or requested.is_set() or manual_active.is_set()
        message = source.get("message","")
        if source.get("retry",0)>time.time() and self.runner and self.visible["transport"]==TRANSPORTS[0]:
            message += " · Повтор в " + time.strftime("%H:%M",time.localtime(source["retry"]))
        s = worker.snapshot("status.json") if self.runner else {}
        phase = "stopping" if self.runner and worker.stop.is_set() else s.get("phase", "off")
        t = s.get("tests", {})
        self.pendingUdp = [k for k in self.pendingUdp if not t.get(k+".udp",{}).get("ok")]
        p = worker.snapshot("tor/progress.json") if self.runner else {}
        # A sample may have been in flight when the user cleared history.
        # The collector removes the marker only after publishing a clean sample.
        clearing = (STATE / "clear").exists()
        traffic = worker.snapshot("traffic.json") if self.runner else {}
        samples = traffic.get("samples", [])[-60:]

        def metric(k):
            r = t.get(k, {})
            return str(r.get("ms")) + " мс" if r.get("ok") and r.get("ms") is not None else ""

        now = p.get("percent", 0)
        if self.visible["tor"] and (now < 100 or p.get("stage") != "verify"):
            # The worker's last HTTPS result can predate a Tor restart.
            t.pop("Tor.tcp", None)
            if s.get("routes", {}).get("Web") == "Tor":
                t.pop("Proxy", None)
                if phase == "online":
                    phase = "recovering"
        tor = self.visible["transport"]
        if self.runner:
            if p.get("stage") == "waiting":
                tor = "Ожидаем проверенный мост"
            elif p.get("stage") == "failed":
                tor = "Потеряно соединение с Tor"
            elif p.get("stage") == "retry":
                tor = "Повтор через " + str(max(0, p.get("retry", 0) - int(time.time()))) + " с"
            elif metric("Tor.tcp") and now == 100:
                tor = "Подключён"
            elif now == 100:
                tor = "Проверяем выход через Tor"
            else:
                tor = f"Загрузка Tor · {now}%"
        if phase == "recovering" and p.get("stage") == "bootstrap" and now < 100:
            phase = "starting"
        recent = []
        if self.visible["history"] and not clearing:
            for e in traffic.get("recent", [])[:60]:
                stamp = time.strftime("%H:%M:%S", time.localtime(e["at"]))
                recent.append(
                    dict(
                        host=e["host"],
                        path=name(e["path"]),
                        detail=f"{stamp}  ·  {e['protocol']}  ·  {e['result']}",
                    )
                )
        at = s.get("checked")
        if self.checkRequest:
            stamp, started = self.checkRequest
            if not self.runner or (at and at != stamp):
                self.checkRequest = None
            elif time.monotonic() - started > 45:
                self.checkRequest = None
                self.notice.emit("Новых результатов пока нет. Проверьте подключение и повторите.")
        age = int(time.monotonic() - self.started) if self.runner and self.started is not None else 0
        duration = f"{age // 3600:02}:{age // 60 % 60:02}:{age % 60:02}"
        service_paths, services = service_status(s, p.get("stage") == "verify" and now == 100)
        profiles = any(self.visible["profiles"])
        checks = [
            dict(
                label=title,
                ok=bool(t.get(k, {}).get("ok")),
                value=metric(k) or ("Нет ответа" if k in t else "—"),
            )
            for title, k in [
                ("Общий прокси", "Proxy"),
                ("Tor", "Tor.tcp"),
                ("WARP", "Primary.tcp"),
                ("Резерв", "Backup.tcp"),
            ]
        ]
        for k, v in t.items():
            if k.endswith(".udp"):
                checks.append(
                    dict(
                        label=name(k.split(".")[0]) + " · STUN",
                        ok=v["ok"],
                        value=f"{v.get('received', 0)} / {v.get('sent', 3)}"
                        + (f" · {v['median']} мс" if v.get("median") is not None else ""),
                    )
                )
        labels = dict(
            off="Не подключено",
            starting="Подключение",
            online="Подключено",
            recovering="Восстановление",
            error="Сбой подключения",
            stopping="Отключение",
        )
        detail = {
            "off": "Локальный прокси остановлен",
            "online": f"Выход · {name(s.get('routes', {}).get('Web', 'Web'))}   ·   {duration}",
            "stopping": "Завершаем сетевые процессы",
            "error": "Проверьте порты и параметры подключения",
        }.get(phase, tor if self.visible["tor"] else "Проверяем WARP")
        if phase == "online" and self.visible["tor"] and not metric("Tor.tcp"):
            labels["online"] = "Прокси работает"
            route = s.get("routes", {}).get("Web")
            detail = f"{name(route)} · {tor}" if route and route != "Tor" else tor
        if not self.visible["tor"] and not profiles:
            detail = "Выберите канал связи"
        if phase == "error":
            detail = {
                "port": "Порт занят" + (f" · {s['blocked_port']}" if s.get("blocked_port") else "") + ". Проверьте другие копии Dare и резервирование портов Windows или измените порт.",
                "empty": "Выберите канал связи",
                "controller": "Нет ответа от Mihomo",
                "component": "Сетевой процесс завершился",
            }.get(s.get("error"), detail)
        if time.monotonic() >= self.timelineTime:
            self.timelineTime = time.monotonic()+15
            rows = load("history.json", [])
            history_time = int(time.time())
            self.timelineEnd = history_time
            self.events = route_changes(rows, history_time)
            self.timeline = []
            for key,label in zip(("Proxy","Tor.tcp","Primary.tcp","Primary.udp","Backup.tcp","Backup.udp"),
                                 ("Прокси","Tor","Основной TCP","Основной UDP","Резерв TCP","Резерв UDP")):
                cells, coverage = buckets(rows,key,history_time)
                self.timeline.append(dict(label=label,cells=cells,coverage=coverage))
        totals = traffic.get("totals") or [None,None]
        counters = [str(traffic.get("active","—")) if traffic.get("active") is not None else "—",
                    *[f"{v/1048576:.1f} МиБ" if v is not None else "—" for v in totals], metric("Proxy") or "—"]
        # A failed internet probe does not imply loss of the local router.
        # The native guard still checks its original PID, port and GUI lease.
        retain = phase == "recovering" and self.tunnel and self.tunnel.busy
        port = s.get("port") if (phase == "online" or retain) and s.get("port") == self.visible["port"] else None
        n = dict(
            tunnel=self.tunnel.tick(port) if self.tunnel else {},
            events=self.events, checking=self.checkRequest is not None,
            probe=dict(self.probeStatus), cancelling=bool(self.task and self.taskCancel.is_set()),
            alerts=", ".join(name(v) for v in s.get("degraded",[])),
            probeMessage=worker.snapshot("exceptions.json").get("message","") if self.runner else "",
            counters=counters, timeline=self.timeline, timelineEnd=self.timelineEnd,
            task=self.task, taskReport=self.taskReport,
            heading=labels.get(phase, "Подключение"),
            phase=phase,
            detail=detail,
            percent=now,
            batch=self.batch,
            pingInfo=dict(self.pingInfo),
            source=message,
            fetching=fetching,
            tor=tor if self.visible["tor"] else "Выключен",
            torMs=metric("Tor.tcp"),
            warpMs=metric("Primary.tcp"),
            udpState=[("UDP подтверждён" if t.get(k+".udp",{}).get("ok") else
                       "UDP не подтверждён" if k+".udp" in t or k in self.pendingUdp else "")
                      for k in SLOTS],
            warp=(
                "Профиль не добавлен"
                if not profiles
                else "Выключен"
                if not self.visible["warp"]
                else "Подключён"
                if metric("Primary.tcp")
                else "Подключён резерв" if metric("Backup.tcp")
                else "Нет ответа" if "Primary.tcp" in t or "Backup.tcp" in t
                else "Проверяем выход" if self.runner
                else "Профиль добавлен"
            ),
            checks=checks,
            services=services, servicePaths=service_paths,
            discordUdp={"Primary":"основной WARP","Backup":"резервный WARP"}.get(s.get("routes",{}).get("UDP"),"нет доступного выхода"),
            discordRoute=next((v["path"] for v in services if v["label"] == "Discord"), ""),
            checked="Проверка в " + time.strftime("%H:%M:%S", time.localtime(at))
            if at
            else "Ещё нет результатов",
            report="\n".join([self.taskReport]+[v["label"] + " — " + v["value"] for v in checks]
                             + [v["label"] + " — " + v["detail"] + " → " + v["path"] for v in services]),
            running=bool(self.runner),
            recent=recent,
            samples=samples,
            rates=[rate(v) for v in (samples[-1][1:3] if samples else [None, None])],
        )
        if n != self.current:
            self.current = n
            self.networkChanged.emit()
        if self.runner or self.batch or self.fetching or self.task or (self.tunnel and self.tunnel.busy):
            if not self.timer.isActive():
                self.timer.start()
        elif hasattr(self, "timer"):
            self.timer.stop()

    def shutdown(self):
        if self.tunnel:
            self.tunnel.stop()
        self.taskCancel.set()
        self.sourceCancel.set()
        self.cancel.set()
        worker.stop.set()
        worker.wake.set()
        deadline = time.monotonic() + 5
        for thread in (self.bridge_thread, self.task_thread, self.source_thread, self.runner, self.geo_thread):
            if thread and thread is not threading.current_thread():
                thread.join(max(0, deadline - time.monotonic()))
        # Queued Qt callbacks may never run after aboutToQuit.
        if self.bridge_thread and not self.bridge_thread.is_alive():
            self.batch = ""
        if self.task_thread and not self.task_thread.is_alive():
            self.task = self.frame = ""


def download_geoblock(port):
    base = "https://raw.githubusercontent.com/itdoginfo/allow-domains/main/"
    domains = {}
    for path in ("Categories/geoblock.lst", "Services/google_ai.lst"):
        for attempt in range(2):
            response = worker.curl(["curl", "-q", "-fs", "--max-time", "15", "--max-filesize", "2097152",
                                    "--proxy", f"socks5h://127.0.0.1:{port}", "--noproxy", "",
                                    base + path], capture_output=True, timeout=18)
            if response.returncode not in (6, 7, 28, 35, 52, 56, 97):
                break
        if response.returncode or not response.stdout.strip():
            raise ValueError("download")
        batch = set()
        for row in response.stdout.decode("utf-8-sig").splitlines():
            host = row.partition("#")[0].strip()
            if not host:
                continue
            key = domain_key(host)
            if key.startswith(("=", "*")) or len(domains) >= 30000:
                raise ValueError("domain")
            batch.add(key)
        if not batch or len(batch) > 30000:
            raise ValueError("list")
        domains.update(dict.fromkeys(batch))
    if len(domains) > 30000:
        raise ValueError("size")
    return "\n".join(sorted(domains))


def main():
    from PySide6.QtWidgets import QApplication

    if os.name == "nt":
        # Discord links also use pythonw.exe. Give only the Dare GUI its own
        # taskbar identity before Qt creates any native windows.
        import ctypes
        set_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        set_id.argtypes = (ctypes.c_wchar_p,)
        set_id.restype = ctypes.c_long
        set_id("Balsammist.Dare.Windows")
    app = QApplication(sys.argv)
    startup = "--login" in sys.argv
    app.setOrganizationName("Dare")
    app.setApplicationName("Dare")
    app.setWindowIcon(QIcon(str(ROOT / "dare.svg")))
    installed = not (ROOT.parent/"portable.flag").exists()
    if installed:
        STATE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        guard = (STATE.parent/"installed.lock").open("ab")
        try:
            file_lock(guard, False)
        except BlockingIOError:
            from quick_shell import activate_existing
            activate_existing(startup)
            return 0
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = (STATE / "qml.lock").open("ab")
    try:
        file_lock(lock, False)
    except BlockingIOError:
        from quick_shell import activate_existing
        activate_existing(startup)
        return 0
    QFontDatabase.addApplicationFont(str(ROOT / 'quick/fonts/Roboto.ttf'))
    if (ROOT.parent / "portable.flag").exists():
        from portable_profile import prompt
        if not prompt(STATE):
            return 0
    if installed and not startup:
        from existing_profile import prepare
        try:
            lock = prepare(STATE, ROOT.parent/"first.launch", lock, file_lock)
        except OSError:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(None, "Dare", "Не удалось подготовить профиль. Закройте другие копии Dare и проверьте доступ к папке настроек.")
            return 1
        if lock is None:
            return 0
    if installed and not startup and os.name == "nt":
        from quick_shell import migrate_login
        migrate_login()
    if startup:
        if os.name == "nt":
            from quick_shell import login_allowed
            if not login_allowed(load()):
                return 0
        elif not load()["login"]:
            return 0
    if not (STATE / "settings.json").exists():
        (STATE / "setup.pending").touch()
        from model import INTERNAL_PORTS, BASE_MAX
        initial = dict(load(), zones=False, tor=True, warp=True)
        for candidate in range(initial["port"], min(BASE_MAX + 1, initial["port"] + 512), INTERNAL_PORTS+3):
            try:
                worker.free_ports(dict(initial,port=candidate))
            except OSError:
                continue
            initial["port"] = candidate
            break
        save(STATE / "settings.json", initial)
    fonts = ROOT / "quick/fonts"
    for f in ["Roboto.ttf", "Symbols.ttf"]:
        if QFontDatabase.addApplicationFont(str(fonts / f)) < 0:
            raise RuntimeError(f)
    from win_modules import Modules
    backend = Backend()
    backend.modules = Modules(backend)
    from win_updates import Updates
    updates = Updates(backend,LOCAL_APPS)
    backend.updates = updates
    app.aboutToQuit.connect(updates.pause)
    app.aboutToQuit.connect(backend.modules.close)
    # Start the network before QML construction, once locks and profile checks have passed.
    app.aboutToQuit.connect(backend.shutdown)
    if startup and not (STATE/"setup.pending").exists() and load()["login_connect"]:
        backend.early_connect = True
        backend.toggle()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("modules", backend.modules)
    engine.rootContext().setContextProperty("updater",updates)
    engine.rootContext().setContextProperty("firstRun", (STATE/"setup.pending").exists())
    engine.load(QUrl.fromLocalFile(str(ROOT / "quick/Main.qml")))
    if not engine.rootObjects() or not isinstance(engine.rootObjects()[0], QQuickWindow):
        backend.shutdown()
        return 2
    if os.name == "nt":
        from quick_shell import Shell

        app.shell = Shell(engine.rootObjects()[0], backend, startup)
    else:
        engine.rootObjects()[0].show()
    if os.name != "nt" and os.getenv("DARE_SNAPSHOT"):
        from snapshot import capture

        capture(engine.rootObjects()[0], backend)
    updates.start(engine.rootObjects()[0])
    result = app.exec()
    # Destroy QML bindings while their Python context object still exists.
    engine.deleteLater()
    app.sendPostedEvents(engine, QEvent.DeferredDelete)
    return result


if __name__ == "__main__":
    sys.exit(main())
