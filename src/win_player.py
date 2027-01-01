"""Offline optional video package. Only run the exact tree pinned at build time."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import zipfile


class PlayerError(Exception):
    pass


def verify(folder, expected):
    if folder.is_symlink() or folder.is_junction():
        raise PlayerError("Каталог проигрывателя перенаправлен")
    seen = set()
    for path in folder.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise PlayerError("В проигрывателе обнаружена ссылка")
        if path.is_dir():
            continue
        key = path.relative_to(folder).as_posix()
        if key not in expected or path.stat().st_size != expected[key][1]:
            raise PlayerError("Изменился состав проигрывателя")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected[key][0]:
                raise PlayerError("Файл проигрывателя повреждён")
        seen.add(key)
    if seen != expected.keys():
        raise PlayerError("Комплект проигрывателя неполный")


def unpack(archive, folder, expected):
    with zipfile.ZipFile(archive) as package:
        names = package.namelist()
        prefix = 'player/' if names and all(name.startswith('player/') for name in names) else ''
        if (len(names) != len(expected) or {n.removeprefix(prefix) for n in names} != expected.keys()
                or any(Path(n).is_absolute() or '..' in Path(n).parts or ':' in n or chr(92) in n
                       or Path(n).as_posix()!=n for n in expected)):
            raise PlayerError("Для этой сборки нужен другой пакет Dare-player.zip")
        needed = sum(size for _, size in expected.values())
        if shutil.disk_usage(folder).free < needed:
            raise PlayerError(f"Для проигрывателя нужно ещё {(needed+1048575)//1048576} МиБ свободного места")
        # Never derive a destination from an untrusted ZIP entry.
        for key, (_, size) in expected.items():
            info = package.getinfo(prefix+key)
            if info.file_size != size:
                raise PlayerError("Размер файла проигрывателя не совпал")
            target = folder / key
            target.parent.mkdir(parents=True, exist_ok=True)
            with package.open(info) as source, target.open("xb") as out:
                shutil.copyfileobj(source, out)
        verify(folder, expected)


def prepare(runtime, target=None):
    try:
        expected = json.loads((runtime/"player.json").read_text(encoding="utf8"))
        if not {"node.exe", "chrome-headless-shell.exe"} <= expected.keys() or any(
                Path(key).is_absolute() or ".." in Path(key).parts or ":" in key or "\\" in key
                or Path(key).as_posix() != key for key in expected):
            raise PlayerError("Некорректный список файлов проигрывателя")
        target = target or runtime / "player"
        if target.exists():
            verify(target, expected)
            return
        archive = runtime.parent / "Dare-player.zip"
        if not archive.is_file():
            raise PlayerError("Установите модуль проверки YouTube на вкладке «Диагностика»")
        with tempfile.TemporaryDirectory(prefix="player-", dir=target.parent) as temp:
            staged = Path(temp)/"ready"
            staged.mkdir()
            unpack(archive, staged, expected)
            staged.rename(target)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, zipfile.BadZipFile) as exc:
        raise PlayerError("Не удалось проверить проигрыватель. Проверьте права и целостность пакета") from exc
