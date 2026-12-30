"""Opt-in T02 with a real camera, isolated profile and no saved screenshots."""
import os
from pathlib import Path
import time

import quick_app as q
from PySide6.QtGui import QImage


assert q.STATE.is_relative_to(Path(os.environ["TEMP"])) and not q.STATE.exists()
q.STATE.mkdir(parents=True)
app = q.QGuiApplication([])
backend = q.Backend()
notices = []
backend.notice.connect(notices.append)


def wait(condition):
    deadline = time.monotonic() + 15
    while not condition():
        assert time.monotonic() < deadline, notices
        app.processEvents()
        time.sleep(.02)


for attempt in range(2):
    backend.scan(q.QUrl())
    try:
        wait(lambda: backend.frame or not backend.task)
        assert backend.frame, notices
        sample = QImage.fromData(q.base64.b64decode(backend.frame.split(",", 1)[1]))
        assert not sample.isNull()
        print("Preview", attempt+1, sample.width(), sample.height())
    finally:
        if attempt:
            backend.shutdown()
            assert not backend.task_thread.is_alive()
        else:
            backend.cancelTask()
        wait(lambda: not backend.task)
    assert not backend.frame and not list(q.STATE.glob("*/frame.json"))
    assert not q.load()["bridges"]
