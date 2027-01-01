"""Discord for Windows. Configure existing Shell links and any installed Drover.
No installation of executables, changes to Run, or edits to the account profile.
"""
import base64
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from model import STATE, load, save, PORT_MIN, BASE_MAX
from win_platform import replace_state

VERSION = re.compile(r"app-\d+(?:\.\d+){1,4}")
PROXY = re.compile(rb"(?im)^([ \t]*proxy[ \t]*=[ \t]*)([^\r\n;#]*?)([ \t]*(?:[;#].*)?\r?)$")
BACKUP = "discord-binding.json"
# SHA-256 of version.dll in hdrover/discord-drover release archives.
# Used for display only. A filename alone does not identify a build.
VERSIONS = {
    "a0013511f5a3ec446942110733aa97cd7e3e05a064c3c2723948ab8fd9b1afef": "0.11",
    "e4a97ddbe0effe1431bf8fc9596a74d810a1d767e5a7b61b922b29882fab5824": "0.8",
    "4ec839f1ecb25e7befb3a52d6ce521b0ec946da860002efeb527def045bd31c8": "0.9",
    "8003609bbc0b66e47f0c1dac45366c702b1feb61ae8806b23105f5253d2e325e": "0.10",
}


@lru_cache(maxsize=8)
def version(path, mtime, size):
    if size <= 16 * 1024 * 1024:
        with path.open("rb") as stream:
            return VERSIONS.get(hashlib.file_digest(stream, "sha256").hexdigest())


class Conflict(ValueError):
    pass


def shortcuts():
    roaming = Path(os.environ["APPDATA"]) / "Microsoft"
    return {
        "programs": roaming / "Windows/Start Menu/Programs/Discord.lnk",
        "start": roaming / "Windows/Start Menu/Programs/Discord Inc/Discord.lnk",
        "pinned": roaming / "Internet Explorer/Quick Launch/User Pinned/TaskBar/Discord.lnk",
        "desktop": Path.home() / "Desktop/Discord.lnk",
    }


def read(path):
    if path.is_symlink() or path.parent.is_junction() or path.stat().st_size > 262144:
        raise Conflict("Проверьте расположение файлов Discord.")
    return path.read_bytes()


def write(path, data):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(data)
        replace_state(tmp, path)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def configure_ini(data, port, *, voice=False):
    entries = list(PROXY.finditer(data))
    sections = re.findall(rb"(?im)^\[([^\]]+)\]", data.removeprefix(b"\xef\xbb\xbf"))
    if (len(entries) != 1 or [s.lower() for s in sections] != [b"drover"]
            or not re.fullmatch(rb"(?i)(?:(?:http|socks5)://(?:127\.0\.0\.1|localhost):\d{1,5})?", entries[0][2])):
        raise Conflict("У Drover нестандартный прокси. Проверьте drover.ini.")
    start, end = entries[0].span(2)
    data = data[:start] + f"socks5://127.0.0.1:{port}".encode() + data[end:]
    if not voice:
        return data
    entries = list(re.finditer(rb"(?im)^[ \t]*proxy-udp[ \t]*=[ \t]*([^\r\n]*)", data))
    if not entries:
        nl = b"\r\n" if b"\r\n" in data else b"\n"
        return data + (b"" if data.endswith(b"\n") else nl) + b"proxy-udp = 1" + nl
    if len(entries) != 1 or not re.fullmatch(rb"[01][ \t]*(?:[;#].*)?", entries[0][1]):
        raise Conflict("Проверьте параметр proxy-udp в drover.ini.")
    start = entries[0].start(1)
    return data[:start] + b"1" + data[start+1:]


class UnsupportedLink(Conflict):
    pass


def configure_link(data, root, local):
    # Operate only on a scratch copy. Never interpolate a path or arguments
    # into PowerShell source. Only allow known Discord targets and arguments.
    script = r"""
$ErrorActionPreference='Stop'
# Shell.Application uses Unicode even when the system ANSI code page cannot represent the path.
$folder=(New-Object -ComObject Shell.Application).Namespace([IO.Path]::GetDirectoryName($env:DARE_LINK))
$link=$folder.ParseName([IO.Path]::GetFileName($env:DARE_LINK)).GetLink
$client=$env:DARE_CLIENT
$target=[Environment]::ExpandEnvironmentVariables($link.Path)
$arg=([string]$link.Arguments).Trim()
$mode='updater'
if ($target -eq "$client\Discord.exe") {
    if (!$arg) { $mode='direct' }
} elseif ($target -eq "$client\Update.exe") {
    $mode='update'
} elseif ($target -match ('^'+[regex]::Escape($client)+'\\app-\d+(?:\.\d+){1,4}\\Discord\.exe$')) {
    $mode='app'
} else {exit 3}
if ($mode -eq 'app') {
    if ($arg) {exit 4}
} elseif ($mode -ne 'direct' -and $arg -notmatch '^--processStart(?:\s+|=)(?:"Discord\.exe"|Discord\.exe)$') {
    exit 4
}
if (!(Test-Path -LiteralPath $target -PathType Leaf)) {exit 3}
$icon=''
if ($link.GetIconLocation([ref]$icon) -eq 0 -and !$icon) { $link.SetIconLocation($link.Path,0) }
$link.Path=$env:DARE_PY
$link.Arguments='-I -B "'+$env:DARE_LAUNCH+'" "'+$env:DARE_CLIENT+'" '+$mode
$link.Save()
"""
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        path = Path(tmp) / "Discord.lnk"
        path.write_bytes(data)
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", script],
                                env=dict(os.environ, LOCALAPPDATA=str(local), DARE_LINK=str(path), DARE_CLIENT=str(root),
                                         DARE_PY=str(Path(__file__).parent / "bin/pythonw.exe"),
                                         DARE_LAUNCH=str(Path(__file__).with_name("launch_discord.py"))),
                                creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, timeout=8)
        if result.returncode == 3:
            raise UnsupportedLink("цель ярлыка не найдена в выбранной установке")
        if result.returncode == 4:
            raise UnsupportedLink("нестандартные аргументы запуска")
        if result.returncode:
            raise Conflict(f"Windows не смогла обработать ярлык Discord (код {result.returncode}).")
        return read(path)


def encode(data):
    return base64.b64encode(data).decode("ascii")


def install_root(path):
    if path.name.lower() in ('discord.exe', 'discord_orig.exe', 'update.exe'):
        path = path.parent
    if VERSION.fullmatch(path.name):
        path = path.parent
    if not path.is_absolute() or path.drive.startswith(chr(92)):
        raise Conflict("Выберите локальную папку Discord.")
    return path


def registry_roots():
    import winreg
    for key, value in (
        (r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Discord", "InstallLocation"),
        (r"Software\Classes\Discord\shell\open\command", ""),
    ):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                raw, kind = winreg.QueryValueEx(handle, value)
            if not isinstance(raw, str):
                continue
            raw = os.path.expandvars(raw.strip())
            if not value:
                match = re.match(r'^"([^"]+\.exe)"', raw, re.I)
                if not match or Path(match[1]).name.lower() not in ("discord.exe", "discord_orig.exe"):
                    continue
                raw = match[1]
            yield install_root(Path(raw.strip('"')))
        except (OSError, ValueError):
            continue


class Binding:
    def __init__(self, local, links=None):
        self.local = Path(local)
        self.skipped = {}
        self.warning = ""
        self.root = Path(local) / "Discord"
        self.links = shortcuts() if links is None else links
        self.file = STATE / BACKUP
        if links is None:
            if self.file.exists():
                try:
                    self.root = Path(load(BACKUP, {}).get("root", self.root))
                except (OSError, ValueError, TypeError, AttributeError):
                    # syncDiscord will report an unreadable backup without blocking startup.
                    pass
            else:
                for root in registry_roots():
                    if self.installed(self.root):
                        break
                    if self.installed(root):
                        self.root = root

    @staticmethod
    def installed(root):
        return (any((root / name).is_file() for name in ("Discord.exe", "Update.exe"))
                and any(VERSION.fullmatch(p.name) and (p/"Discord.exe").is_file()
                        for p in root.glob("app-*")))

    def select(self, path):
        if self.file.exists():
            raise Conflict("Сначала отвяжите Discord.")
        root = install_root(path)
        if not self.installed(root):
            raise Conflict("Выберите папку установленного Discord с каталогом app-*.")
        self.root = root

    def path(self, name):
        if name in self.links:
            return self.links[name]
        if name == "root":
            return self.root / "drover.ini"
        if VERSION.fullmatch(name):
            return self.root / name / "drover.ini"
        raise Conflict("Повреждена копия настроек Discord.")

    def copied_original(self, rows, key, current):
        # An updater may carry the configured ini (or a bound shortcut) to
        # another location. Compare against the snapshot before this update.
        matches = {row["before"] for source, row in rows.items()
                   if (source in self.links) == (key in self.links) and row["after"] == current}
        if len(matches) > 1:
            raise Conflict("У копии Discord несколько исходных настроек. Проверьте файлы вручную.")
        return next(iter(matches), None)

    def detect(self):
        if not (self.root / "Discord.exe").is_file() and not (self.root / "Update.exe").is_file():
            raise Conflict("Discord не найден. Установите приложение для Windows.")
        if self.root.is_junction() or self.root.is_symlink():
            raise Conflict("Проверьте каталог Discord.")
        apps = [p for p in self.root.glob("app-*") if VERSION.fullmatch(p.name) and (p / "Discord.exe").is_file()]
        if not apps:
            raise Conflict("Установка Discord ещё не завершена.")
        latest = max(apps, key=lambda p: tuple(map(int, p.name[4:].split("."))))
        ini = {}
        self.voice_configs = set()
        mode = "Штатные ярлыки"
        for folder in [self.root, *apps]:
            if folder.is_symlink() or folder.is_junction():
                raise Conflict("Проверьте папки версий Discord.")
            path = folder / "drover.ini"
            dll = folder / "version.dll"
            if path.is_file() and dll.is_file():
                name = "root" if folder == self.root else folder.name
                ini[name] = read(path)
                stat = dll.stat()
                tag = version(dll, stat.st_mtime_ns, stat.st_size)
                if tag == "0.11":
                    self.voice_configs.add(name)
                if folder in (latest, self.root):
                    mode = "Drover " + (tag or "неизвестной версии")
            elif folder == latest and "root" in ini and dll.is_file() and not path.exists():
                # Recent Drover installations share one root configuration.
                pass
            elif (path.exists() or dll.exists()) and folder in (latest, self.root):
                raise Conflict("Обнаружена неполная установка мода Discord. Проверьте Drover.")
            if folder in (self.root, latest) and any((folder / f).exists() for f in
                    ("winhttp.dll", "winmm.dll", "dinput8.dll", "resources/app/index.js")):
                raise Conflict("Найден другой мод Discord. Проверьте его настройки прокси.")
        links = {k: read(p) for k, p in self.links.items() if p.is_file()}
        if not links:
            raise Conflict("Штатный ярлык Discord не найден.")
        for raw in links.values():
            if b"--proxy-" in raw.replace(b"\0", b"").lower():
                raise Conflict("В ярлыке уже задан прокси. Проверьте параметры запуска.")
        return mode, {**ini, **links}

    def legacy(self):
        """Migrate only shortcuts still owned by a matching Dare Quick backup."""
        from win_platform import PREFIX, reveal
        path = self.local / "Dare Quick/Dare" / BACKUP
        if (self.root != self.local / "Discord" or self.file.exists()
                or STATE != self.local / "Dare Modular/Dare" or not path.is_file()):
            return {}
        try:
            blob = read(path)
            if not blob.startswith(PREFIX):
                return {}
            old = json.loads(reveal(path, blob))
            rows = old["files"]
            if Path(old.get("root", self.root)) != self.root or not isinstance(rows, dict):
                return {}
            verified = {}
            for key, row in rows.items():
                target = self.path(key)
                if not target.is_file():
                    continue
                actual = read(target)
                if encode(actual) != row["after"]:
                    continue
                base64.b64decode(row["before"], validate=True)
                if key in self.links and "launch_discord.py".encode("utf-16le") not in actual.lower():
                    continue
                verified[key] = row
            return verified if verified.keys() & self.links.keys() else {}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return {}

    def apply(self, port, *, recover_only=False):
        if not PORT_MIN <= port <= BASE_MAX:
            raise ValueError("port")
        old = load(BACKUP, {})
        legacy = {} if old else self.legacy()
        if recover_only and not legacy:
            return
        mode, targets = self.detect()
        runtime = str(Path(__file__).parent)
        previous = old.get("files", legacy)
        rows = previous.copy()
        targets = targets.copy()
        skipped = []
        labels = {"programs": "корень меню «Пуск»", "start": "меню «Пуск»", "desktop": "рабочий стол", "pinned": "панель задач"}
        self.warning = ""
        for key, data in list(targets.items()):
            current = encode(data)
            link = key in self.links
            if key in rows:
                # A Discord update can restore the stock link or original ini.
                # Repair only exact known copies. Leave foreign edits alone.
                if current not in (rows[key]["before"], rows[key]["after"]):
                    raise Conflict("Настройки Discord изменены другой программой.")
                if link and old.get("runtime") == runtime and old.get("root") == str(self.root):
                    continue
                # A missing version may have skipped a port change. Recompute
                # each ini from its own original bytes, regardless of old.port.
                original = rows[key]["before"]
            else:
                original = self.copied_original(previous, key, current) or current
            raw = base64.b64decode(original)
            if link:
                # Avoid restarting PowerShell every 30 seconds for unchanged foreign links.
                signature = (self.root, current)
                try:
                    if key in self.skipped and self.skipped[key][0] == signature:
                        raise UnsupportedLink(self.skipped[key][1])
                    new = configure_link(raw, self.root, self.local)
                    self.skipped.pop(key, None)
                except UnsupportedLink as exc:
                    if key in previous:
                        raise
                    self.skipped[key] = (signature, str(exc))
                    skipped.append(f"{labels.get(key, key)} — {exc}")
                    del targets[key]
                    continue
            else:
                new = configure_ini(raw, port, voice=key in self.voice_configs)
            rows[key] = dict(before=original, after=encode(new))
        if skipped:
            details = ". ".join(skipped)
            if not self.links.keys() & targets.keys():
                self.skipped.clear()
                raise Conflict(f"Discord не привязан. {details}. Создайте на рабочем столе ярлык Discord для файла Discord.exe из папки app-*.")
            self.warning = "Без привязки остались ярлыки. " + details + "."
        state = dict(root=str(self.root), mode=mode, port=port, files=rows, runtime=runtime)
        if old != state or any(encode(data) != rows[key]["after"] for key, data in targets.items()):
            self.commit(old, state, targets)

    def remove(self):
        old = load(BACKUP, {})
        if not old:
            return
        if self.root.is_junction() or self.root.is_symlink():
            raise Conflict("Проверьте каталог Discord.")
        # Unbinding can race the 30 s synchronization timer. Cover copies
        # made since the last sync, leaving unrelated files untouched.
        rows = old["files"].copy()
        extra = {key: path for key, path in self.links.items() if key not in rows}
        for folder in self.root.glob("app-*"):
            if (folder.name not in rows and VERSION.fullmatch(folder.name)
                    and not folder.is_symlink() and not folder.is_junction()
                    and (folder / "Discord.exe").is_file() and (folder / "version.dll").is_file()):
                extra[folder.name] = folder / "drover.ini"
        for key, path in extra.items():
            if path.is_file():
                current = encode(read(path))
                original = self.copied_original(old["files"], key, current)
                if original is not None:
                    rows[key] = dict(before=original, after=current)
        targets = {}
        for key, row in rows.items():
            path = self.path(key)
            if path.is_file():
                if path.parent.is_symlink():
                    raise Conflict("Проверьте расположение файлов Discord.")
                data = read(path)
                if encode(data) not in (row["after"], row["before"]):
                    raise Conflict("Настройки Discord изменены извне. Копия сохранена.")
                targets[key] = data
        self.commit(dict(old, files=rows), {}, targets)

    def commit(self, old, new, targets):
        changed = []
        try:
            if new:
                save(self.file, new)
            for key, data in targets.items():
                path = self.path(key)
                replacement = base64.b64decode(new["files"][key]["after"] if new else old["files"][key]["before"])
                if replacement == data:
                    continue
                if read(path) != data:
                    raise Conflict("Файлы Discord изменились. Повторите попытку.")
                write(path, replacement)
                changed.append((path, data, replacement))
            if not new:
                self.file.unlink()
        except Exception:
            for path, data, replacement in reversed(changed):
                if read(path) == replacement:
                    write(path, data)
            if old:
                save(self.file, old)
            else:
                self.file.unlink(missing_ok=True)
            raise
