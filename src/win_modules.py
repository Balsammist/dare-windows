"""Pinned optional Windows packages. No archive path is used before verification."""
import hashlib
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import tempfile
import threading
from module_transfer import RELEASE, Gate, download

import zipfile

from PySide6.QtCore import QObject, Signal, Slot, Property, QUrl

ROOT = Path(__file__).resolve().parent
CAT = json.loads((ROOT / 'modules.json').read_text('utf8'))
MIB = 1048576
def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@contextmanager
def verified_package(archive, spec, online):
    with archive.open("rb") as stream:
        if (archive.stat().st_size != spec["bytes"] or
                hashlib.file_digest(stream, "sha256").hexdigest() != spec["hash"]):
            stream.close()
            if online:
                archive.unlink(missing_ok=True)
            raise ValueError("Пакет повреждён или для другой версии")
        stream.seek(0)
        with zipfile.ZipFile(stream) as package:
            yield package


def module_root(key):
    if key=='player' and (ROOT.parent/'machine.flag').is_file():
        from model import STATE
        from win_install import writable_app
        return writable_app(ROOT,STATE)/'runtime'
    return ROOT


def present(key):
    ROOT = module_root(key)
    if key == 'mihomo':
        return (ROOT/'mihomo.exe').is_file()
    entry = CAT[key]
    target = ROOT / entry['target']
    return target.exists() and all((ROOT / name).is_file() and
        (ROOT / name).stat().st_size == size for name, size in entry['files'].items())


def publish_folder(staged, target, pause):
    # Windows can hold a freshly extracted executable open for scanning.
    import time
    for delay in (0, .15, .3, .6, 1, 2):
        if delay:
            time.sleep(delay)
        if pause.is_set():
            raise InterruptedError
        try:
            staged.rename(target)
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or target.exists() or delay == 2:
                raise


def install(key, source, status, pause, port=None, connecting=False):
    ROOT = module_root(key)
    ROOT.mkdir(parents=True,exist_ok=True)
    spec = CAT[key]
    filename = spec['name']
    archive = source if isinstance(source, Path) else ROOT.parent / filename
    if isinstance(source, str) and source:
        archive = ROOT / (filename + '.part')
    elif not archive.is_file() and not isinstance(source, Path):
        archive = ROOT.parent / 'Modules' / filename
    if not source and not archive.is_file():
        if (ROOT.parent / "portable.flag").exists():
            archive = ROOT.parent.parent / "Modules" / filename
            if not archive.is_file() and ROOT.parent.parent.name == "Dare-Portable-x64":
                archive = ROOT.parent.parent.parent / "Modules" / filename
        else:
            import winreg
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE if ROOT != Path(__file__).resolve().parent else winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion\Uninstall\DareModular") as reg:
                    folder = Path(winreg.QueryValueEx(reg, "Packages")[0])
                    if folder.is_absolute() and not str(folder).startswith("\\"):
                        archive = folder / filename
            except OSError:
                pass
    if not source and not archive.is_file():
        source = RELEASE
        archive = ROOT / (filename + '.part')
    online = isinstance(source, str) and bool(source)
    if not online and not archive.is_file():
        raise ValueError('Выберите ZIP или укажите адрес пакетов')
    length = spec['bytes']
    if shutil.disk_usage(ROOT).free < sum(spec['files'].values()) + (length if online else 0):
        raise ValueError('Недостаточно места на диске')
    if online and connecting:
        raise ValueError("Дождитесь подключения Dare или выберите ZIP")
    if online:
        via = 'через Dare' if port else 'через системную сеть'
        status(f'Загрузка {via}')
        download(source.rstrip('/') + '/' + filename, archive, length,
                 lambda p: status(f'Загрузка {via} · {p}%'), pause, port)
    status('Проверка SHA-256')
    total = sum(spec['files'].values())
    done, last = 0, -1
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp, verified_package(archive, spec, online) as package:
        for name, size in spec['files'].items():
            if pause.is_set():
                raise InterruptedError
            out = Path(tmp) / name
            out.parent.mkdir(parents=True, exist_ok=True)
            if package.getinfo(name).file_size != size:
                raise ValueError('Неверный размер файла')
            with package.open(name) as src, out.open('xb') as dst:
                while block := src.read(MIB):
                    if pause.is_set():
                        raise InterruptedError
                    dst.write(block)
                    done += len(block)
                    percent = done * 100 // total
                    if percent != last:
                        status(f'Установка · {percent}%')
                        last = percent
        target = ROOT / spec['target']
        if target.is_symlink() or target.is_junction():
            raise ValueError("Проверьте папку модуля")
        if key == 'tor' and target.is_dir() and not (target/'qr').exists():
            # Keep the existing Tor installation intact during a QR upgrade.
            for name in spec['files']:
                if name.startswith('bundle/qr/'):
                    continue
                if digest(ROOT/name) != digest(Path(tmp)/name):
                    raise ValueError('Версия Tor не совпадает с пакетом')
            publish_folder(Path(tmp)/'bundle/qr',target/'qr',pause)
        elif target.exists():
            raise ValueError('Каталог занят. Проверьте файлы модуля')
        else:
            publish_folder(Path(tmp) / spec['target'],target,pause)
    if online:
        try:
            archive.unlink(missing_ok=True)
        except OSError:
            pass  # The verified module is already installed.


class Modules(QObject):
    changed = Signal()
    update = Signal(str, str, bool)
    required = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.active = ''
        self.pause = Gate()
        self.paused = False
        self.messages = {k:'Продолжить загрузку' for k,v in CAT.items()
                         if (module_root(k)/(v['name']+'.part')).is_file() and not present(k)}
        self.update.connect(self.report)
        self.job = None

    @Slot(str, str, bool)
    def report(self, key, message, done):
        if not done and getattr(self,'discard',False):
            message='Отменяем загрузку…'
        self.messages[key] = message
        if done:
            self.active = ''
            self.paused = False
        self.changed.emit()

    @Property('QVariantList', notify=changed)
    def rows(self):
        return [dict(key=k, title=v['title'], ready=present(k), busy=self.active == k, paused=self.active == k and self.paused,
                     local=(ROOT.parent/v['name']).is_file(), enabled=not self.active, message=self.messages.get(k, ''),
                     download=f"{v['bytes']/MIB:.1f} МиБ", size=f"{v['bytes']/MIB:.1f} МиБ · на диске {sum(v['files'].values())/MIB:.1f} МиБ")
                for k,v in CAT.items()]

    @Slot(result=bool)
    def finishSetup(self):
        from model import STATE
        try:
            (STATE/'welcome.done').touch()
            (STATE/'setup.pending').unlink(missing_ok=True)
            return True
        except OSError:
            self.parent().notice.emit('Не удалось сохранить результат настройки')
            return False

    @Slot()
    def cancelDownload(self):
        if self.active and not self.discard:
            self.discard=True
            self.paused=False
            self.pause.close()
            self.report(self.active,'Отменяем загрузку…',False)

    @Slot()
    def stop(self):
        if not self.active or self.discard:
            return
        self.paused = not self.paused
        if self.paused:
            self.pause.ready.clear()
        else:
            self.pause.ready.set()
        self.changed.emit()

    @Property(str, notify=changed)
    def activeKey(self):
        return self.active

    @Property(bool, notify=changed)
    def onHold(self):
        return self.paused

    @Property(str, notify=changed)
    def progressText(self):
        if not self.active:
            return ''
        title = 'Tor' if self.active == 'tor' else 'YouTube'
        state = self.messages.get(self.active, '')
        if self.paused:
            state = 'Пауза · '+state
        return title+' · '+state

    def close(self):
        self.pause.close()
        if self.job:
            self.job.join(timeout=37)

    @Slot(QUrl)
    def pickPackage(self, url):
        try:
            if url.isLocalFile():
                size = Path(url.toLocalFile()).stat().st_size
                for key, entry in CAT.items():
                    if entry['bytes']==size:
                        if present(key):
                            self.parent().notice.emit('Этот модуль уже установлен')
                        else:
                            self.file(key,url)
                        return
        except OSError:
            pass
        self.parent().notice.emit('Выберите ZIP с модулем для этой версии Dare')

    @Slot(str, QUrl)
    def file(self, key, url):
        if url.isLocalFile():
            self.start(key, Path(url.toLocalFile()))

    @Slot(str, str)
    def start(self, key, source):
        if self.active or key not in CAT or present(key):
            return
        updates=getattr(self.parent(),"updates",None)
        if updates and updates.phase in ("loading","ready","applying"):
            self.parent().notice.emit("Сначала завершите обновление Dare")
            return
        self.discard=False
        self.active = key
        self.pause = Gate()
        self.paused = False
        owner = self.parent()
        port = owner.visible['port'] if owner and owner.runner and owner.current.get('phase') == 'online' else None
        connecting=bool(owner and owner.runner and not port)
        self.report(key, 'Подготовка', False)

        def run():
            try:
                install(key, source, lambda text: self.update.emit(key, text, False), self.pause, port, connecting)
                result = 'Установлен'
            except InterruptedError:
                result = 'Пауза'
            except ValueError as exc:
                result = str(exc)
            except OSError as exc:
                code = getattr(exc, 'code', None)
                result = (f'Сервер вернул HTTP {code}. Выберите ZIP или смените источник.' if code
                          else f'Проверьте сеть и доступ к папке Dare. Код ошибки {getattr(exc, "winerror", None) or exc.errno or "—"}.')
            except Exception:
                result = 'Ошибка. Проверьте источник, сеть и права записи'
            if self.discard and result!='Установлен':
                try:
                    if not isinstance(source,Path):
                        (module_root(key)/(CAT[key]['name']+'.part')).unlink(missing_ok=True)
                    result=''
                except OSError:
                    result='Загрузка отменена. Не удалось удалить временный файл.'
            self.update.emit(key, result, True)

        self.job = threading.Thread(target=run)
        self.job.start()

    _source = ""

    @Property(str)
    def source(self):
        return self._source

    @source.setter
    def source(self, value):
        self._source = value



if __name__ == '__main__':
    import sys
    key = sys.argv[1]
    if key not in CAT:
        raise SystemExit(2)
    if not present(key):
        try:
            package = Path(sys.argv[2])/CAT[key]['name'] if len(sys.argv)>2 else None
            install(key, package if package and package.is_file() else '', lambda _: None, threading.Event())
        except Exception:
            raise SystemExit(1)




