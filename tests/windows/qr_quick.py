"""T02. Exercise the packaged QR subprocess without opening a camera."""
import os
from pathlib import Path
import time

import quick_app as q
import cv2


out = Path(os.environ["TEMP"])
assert q.STATE.is_relative_to(out) and not q.STATE.exists()
q.STATE.mkdir(parents=True)
app = q.QGuiApplication([])
backend = q.Backend()
received = []
notices = []
backend.scanned.connect(received.append)
backend.notice.connect(notices.append)
line = "192.0.2.8:443 " + "A" * 40
image = out / "Проверка мостов.png"


def encode(text):
    code = cv2.QRCodeEncoder_create().encode(text)
    padded = cv2.copyMakeBorder(code, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    pixels = cv2.resize(padded, None, fx=10, fy=10, interpolation=cv2.INTER_NEAREST)
    ok, png = cv2.imencode(".png", pixels)
    assert ok
    image.write_bytes(png.tobytes())


def scan(cancel=False):
    received.clear()
    notices.clear()
    backend.scan(q.QUrl.fromLocalFile(str(image)))
    assert backend.task == "qr"
    if cancel:
        backend.cancelTask()
    deadline = time.monotonic() + 45
    while backend.task:
        assert time.monotonic() < deadline
        app.processEvents()
        time.sleep(.02)
    assert not q.load()["bridges"]
    assert not list(q.STATE.glob("*/candidate.json"))


encode(line)
scan()
assert received == [line]
scan(cancel=True)
assert not received
encode(line + "\nLog debug stdout")
scan()
assert not received and notices
image.write_bytes(b"invalid PNG")
scan()
assert not received and notices
encode(line)
scan()
assert received == [line]
print("QR preview, Cyrillic filename, cancellation, invalid rows, invalid PNG and recovery OK")
