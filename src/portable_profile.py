"""Portable settings. Keep the key only in the unlocked GUI process."""
import hashlib
import os
from Cryptodome.Cipher import AES

MAGIC = b'Dare-Portable-1\0'
_key = None


def seal(data):
    cipher = AES.new(_key, AES.MODE_GCM, nonce=os.urandom(12))
    encrypted, tag = cipher.encrypt_and_digest(data)
    return MAGIC + cipher.nonce + tag + encrypted


def open_record(data):
    if not data.startswith(MAGIC):
        raise ValueError("Неизвестный формат профиля")
    raw = data[len(MAGIC):]
    cipher = AES.new(_key, AES.MODE_GCM, nonce=raw[:12])
    return cipher.decrypt_and_verify(raw[28:], raw[12:28])


def unlock(folder, password):
    global _key
    path = folder / "portable.key"
    record = path.read_bytes() if path.exists() else os.urandom(16)
    _key = hashlib.scrypt(password.encode(), salt=record[:16], n=65536, r=8, p=1,
                          maxmem=128*1024**2, dklen=32)
    if path.exists():
        if open_record(record[16:]) != MAGIC:
            raise ValueError()
    else:
        if (folder / "settings.json").exists():
            raise OSError("Не найден portable.key. Восстановите его из резервной копии.")
        content = record + seal(MAGIC)
        with path.open("xb") as out:
            out.write(content)


def prompt(folder):
    from pathlib import Path
    from PySide6.QtCore import QObject, Property, Slot, QEventLoop, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtWidgets import QApplication
    from win_platform import PREFIX, transform

    marker = folder / "windows.profile"
    if marker.exists() and not (folder/"portable.key").exists():
        try:
            if transform(marker.read_bytes(), False) == MAGIC:
                return True
        except OSError:
            pass
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(None,"Dare Portable","Этот профиль привязан к другой учётной записи Windows или повреждён. Откройте его в исходной учётной записи либо распакуйте Dare в новую папку.")
        return False

    class Profile(QObject):
        ok = False

        @Property(bool, constant=True)
        def existing(self):
            return (folder/"portable.key").is_file()

        @Slot(bool, str, str, result=str)
        def accept(self, locked, password, repeat):
            try:
                if self.existing or locked:
                    if not self.existing:
                        if len(password)<10:
                            return "Введите хотя бы 10 символов."
                        if password!=repeat:
                            return "Пароли не совпадают. Повторите ввод."
                    unlock(folder,password)
                else:
                    if (folder/"settings.json").exists():
                        return "Не найден ключ профиля. Восстановите папку Data из резервной копии."
                    data = transform(MAGIC, True)
                    with marker.open("xb") as out:
                        out.write(data)
            except ValueError:
                return "Пароль не подошёл. Попробуйте ещё раз."
            except OSError:
                return "Проверьте доступ к папке Data и целостность профиля."
            self.ok = True
            return ""

    engine = QQmlApplicationEngine()
    profile = Profile(engine)
    engine.rootContext().setContextProperty("profile",profile)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parent/"quick/Protection.qml")))
    if not engine.rootObjects():
        return False
    window = engine.rootObjects()[0]
    app = QApplication.instance()
    prev = app.quitOnLastWindowClosed()
    app.setQuitOnLastWindowClosed(False)
    loop = QEventLoop()
    window.visibleChanged.connect(lambda: loop.quit() if not window.isVisible() else None)
    window.show()
    loop.exec()
    app.setQuitOnLastWindowClosed(prev)
    engine.deleteLater()
    return profile.ok
