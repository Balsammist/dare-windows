"""T02. Exercise the packaged QR subprocess without opening a camera."""
import os
from pathlib import Path
import time

import quick_app as q
import zxingcpp as zx
from PySide6.QtGui import QImage, QTransform
from PySide6.QtMultimedia import QCamera, QVideoFrame, QVideoSink
import win_task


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


def encode(text, small=False):
    code = zx.write_barcode_to_image(zx.create_barcode(text, zx.BarcodeFormat.QRCode),
                                     scale=2 if small else 8)
    h, w = memoryview(code).shape
    pixels = bytes(code)
    if small:
        pixels = pixels.translate(bytes(22 + value//4 for value in range(256)))
    frame = QImage(pixels, w, h, w, QImage.Format_Grayscale8)
    if small:
        frame = frame.transformed(QTransform().rotate(90))
    assert frame.save(str(image))
    return frame.copy()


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
frame = encode(line, small=True)
scan()
assert received == [line]
image = image.with_suffix(".jpg")
assert frame.save(str(image))
scan()
assert received == [line]
sink = QVideoSink()
sink.setVideoFrame(QVideoFrame(frame.convertToFormat(QImage.Format_ARGB32)))
sample = sink.videoFrame().toImage()
assert win_task.qr_lines(sample) == [line]
assert QImage.fromData(bytes.fromhex(win_task.preview(sample))).width() > 0
assert backend.saveBridges(received[0])
assert q.load()["bridges"] == [line]
assert QCamera.NoError == QCamera.Error.NoError
print("QR preview, Cyrillic filename, cancellation, invalid rows, invalid PNG and recovery OK")
