"""T02. Exercise the packaged QR subprocess without opening a camera."""
import os
from pathlib import Path
import time

import quick_app as q
import win_task
win_task.enable_qr()
import zxingcpp as zx
from PySide6.QtGui import QImage, QTransform
from PySide6.QtMultimedia import QCamera, QVideoFrame, QVideoSink

out = Path(os.environ["TEMP"])
assert q.STATE.is_relative_to(out) and not q.STATE.exists()
q.STATE.mkdir(parents=True)
if os.getenv("DARE_QR_PASSWORD_TEST"):
    import portable_profile
    portable_profile.unlock(q.STATE,os.urandom(16).hex())
os.environ["QT_MEDIA_BACKEND"]="windows"
app = q.QGuiApplication([])
app.addLibraryPath(str(q.ROOT/"bundle/qr/PySide6/plugins"))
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
assert QImage.fromData(win_task.preview(sample)).width() > 0
tracking=win_task.Tracking()
lines,box=win_task.detect(sample)
assert lines==[line] and box and not tracking.feed(lines,box,0)
for tick in range(1,18):
    assert not tracking.feed(None,None,tick/30) and tracking.bounds
assert tracking.feed(None,None,.75) and tracking.lines==[line]
tracking=win_task.Tracking()
assert not tracking.feed(None,box,0) and tracking.state==3
assert not tracking.feed(None,None,.55) and tracking.bounds
assert not tracking.feed(None,None,.7) and not tracking.bounds
assert not tracking.feed([],box,1) and tracking.state==1
assert not tracking.feed(None,box,1.1) and tracking.state==1
import json
for payload in ([line],dict(bridges=[line]),line):
    assert win_task.qr_lines(encode(json.dumps(payload)))==[line]
assert not win_task.qr_lines(encode(json.dumps([line,'Log debug stdout'])))
assert win_task.detect(encode("unrelated"))[1]
bridges=["obfs4 "+line+" cert="+"A"*70+" iat-mode=0",
         "webtunnel "+line+" url=https://example.invalid/x ver=0.0.1"]
image=image.with_suffix(".png")
encode(json.dumps(bridges))
scan()
assert received==["\n".join(bridges)]
encode(line)
scan()
assert received==[line]
# Small sensor noise should not shake a stationary overlay.
still=win_task.Tracking()
for i in range(20):
    still.feed(None,(.25+.001*(i%2),.25,.75,.75),i/25)
    assert abs(still.bounds[0]-.25)<.0001
print("JSON bridge list, subpixel noise, unsupported and damaged QR OK")
# Simulate a one-frame transport delay and a reversal. No camera needed.
track=win_task.Tracking()
errors=[]
for k in range(26):
    x=.1+.02*min(k,26-k)
    track.feed([],(x,.2,x+.2,.4),k/30)
    if k not in (0,13):
        errors.append(abs(track.bounds[0]-(.1+.02*min(k+1,25-k))))
assert sum(errors)/len(errors)<.003,errors
assert not track.feed(None,None,.87)
print("Motion prediction, mean normalized error",round(sum(errors)/len(errors),5))
assert backend.saveBridges(received[0])
assert q.load()["bridges"] == [line]
assert QCamera.NoError == QCamera.Error.NoError
print("QR preview, Cyrillic filename, cancellation, invalid rows, invalid PNG and recovery OK")
