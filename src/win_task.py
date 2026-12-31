"""Short-lived desktop tasks. The caller owns this process and its descendants."""
import os
from pathlib import Path
import sys
import time


def enable_qr():
    import PySide6
    folder = Path(__file__).parent / "bundle/qr"
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
        PySide6.__path__.insert(0, str(folder / "PySide6"))
        global _qr_dll, _qt_dll
        _qt_dll = os.add_dll_directory(str(Path(PySide6.__file__).parent))
        _qr_dll = os.add_dll_directory(str(folder / "PySide6"))


def qr_lines(image):
    enable_qr()
    from win_tor import parse_bridges
    from zxingcpp import BarcodeFormat, read_barcode
    if image.isNull():
        return []
    # PySide6 requires an enum, but the decoder's QImage adapter passes an int for RGB input.
    from PySide6.QtGui import QImage
    gray = image.convertToFormat(QImage.Format_Grayscale8)
    found = read_barcode(gray, formats=BarcodeFormat.QRCode)
    return parse_bridges(found.text) if found else []


def preview(image):
    from PySide6.QtCore import QBuffer, QIODevice, Qt
    data = QBuffer()
    data.open(QIODevice.WriteOnly)
    frame = image.scaled(400, 300, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if frame.save(data, "JPEG"):
        return bytes(data.data()).hex()


def scan(path, folder):
    enable_qr()
    from model import save
    from PySide6.QtGui import QGuiApplication, QImageReader
    os.environ["QT_PLUGIN_PATH"] = str(Path(__file__).parent / "bin/PySide6/plugins")
    os.environ["QT_MEDIA_BACKEND"] = "windows"
    app = QGuiApplication([])
    app.addLibraryPath(str(Path(__file__).parent / "bundle/qr/PySide6/plugins"))
    if path:
        if Path(path).stat().st_size > 8*1024*1024:
            raise ValueError
        QImageReader.setAllocationLimit(64)
        reader = QImageReader(path)
        size = reader.size()
        if not size.isValid() or size.width()*size.height() > 16777216:
            raise ValueError
        reader.setAutoTransform(True)
        lines = qr_lines(reader.read())
        if not lines:
            raise ValueError
        save(folder/"candidate.json", lines)
        return

    from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QVideoSink
    camera = QCamera()
    if not camera.isAvailable():
        raise ValueError
    session, sink = QMediaCaptureSession(), QVideoSink()
    session.setCamera(camera)
    session.setVideoSink(sink)
    try:
        camera.start()
        deadline = time.monotonic()+30
        while time.monotonic() < deadline:
            app.processEvents()
            if camera.error() != QCamera.NoError:
                break
            image = sink.videoFrame().toImage()
            if not image.isNull():
                try:
                    lines = qr_lines(image)
                except ValueError:
                    # An unrelated QR in view must not stop the camera.
                    lines = []
                if lines:
                    save(folder/"candidate.json", lines)
                    return
                data = preview(image)
                if data:
                    save(folder/"frame.json", {"jpeg": data})
            time.sleep(.12)
        raise ValueError
    finally:
        camera.stop()
        session.setCamera(None)
        session.setVideoSink(None)
        app.processEvents()


def run():
    folder = Path(sys.argv[1])
    os.environ["LOCALAPPDATA"] = str(folder)
    os.environ["TEMP"] = os.environ["TMP"] = str(folder)
    from model import save, STATE
    STATE.mkdir(exist_ok=True)
    if sys.argv[2] == "qr":
        scan(sys.argv[3],folder)
        return
    from actions import diagnostics

    lines, outcomes = [], []

    def progress(n, total, message, outcome):
        lines.append(message)
        outcomes.append(outcome)
        save(folder/"result.json", dict(n=n, total=total, lines=lines, outcomes=outcomes))

    diagnostics(int(sys.argv[2]), sys.argv[3]=="udp", sys.argv[4], progress=progress)


if __name__ == "__main__":
    run()
