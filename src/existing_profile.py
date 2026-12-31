"""Choose a saved installed profile before the backend reads its settings."""
from pathlib import Path
from uuid import uuid4
from PySide6.QtCore import QEventLoop, QUrl
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication


def choose():
    engine = QQmlApplicationEngine()
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parent/"quick/Existing.qml")))
    if not engine.rootObjects():
        return ""
    window = engine.rootObjects()[0]
    app = QApplication.instance()
    prev = app.quitOnLastWindowClosed()
    app.setQuitOnLastWindowClosed(False)
    loop = QEventLoop()
    window.visibleChanged.connect(lambda: loop.quit() if not window.isVisible() else None)
    try:
        window.show()
        loop.exec()
        return window.property("decision")
    finally:
        app.setQuitOnLastWindowClosed(prev)
        engine.deleteLater()


def prepare(state, marker, lock, file_lock):
    pending = state/"setup.pending"
    done = state/"welcome.done"
    if (state/"settings.json").exists() and not pending.exists() and (marker.exists() or not done.exists()):
        choice = choose()
        if choice == "reuse":
            done.touch()
        elif choice == "fresh":
            if state.is_junction() or state.is_symlink():
                raise OSError("Linked profile")
            backup = state.with_name("Backup-" + uuid4().hex)
            lock.close()
            state.rename(backup)
            state.mkdir(mode=0o700)
            lock = (state/"qml.lock").open("ab")
            file_lock(lock, False)
        else:
            return None
    marker.unlink(missing_ok=True)
    return lock
