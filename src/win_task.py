"""Short-lived desktop tasks. The caller owns this process and its descendants."""
import os
from pathlib import Path
import sys
import time


def scan(path, folder):
    from model import save
    from win_tor import parse_bridges
    import cv2
    import numpy as np

    detector = cv2.QRCodeDetector()

    def decode(image):
        if image is None:
            return False
        text = detector.detectAndDecode(image)[0]
        if not text:
            return False
        lines = parse_bridges(text)
        if lines:
            save(folder/"candidate.json", lines)
        return bool(lines)

    if path:
        image = Path(path)
        if image.stat().st_size > 8*1024*1024:
            raise ValueError
        if not decode(cv2.imdecode(np.fromfile(image, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)):
            raise ValueError
        return
    camera = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    try:
        deadline = time.monotonic()+30
        while camera.isOpened() and time.monotonic() < deadline:
            ok, frame = camera.read()
            if not ok:
                break
            if decode(frame):
                return
            ok, preview = cv2.imencode(".jpg", cv2.resize(frame,(400,300)))
            if ok:
                save(folder/"frame.json", preview.tobytes().hex())
            time.sleep(.12)
        raise ValueError
    finally:
        camera.release()


def run():
    folder = Path(sys.argv[1])
    os.environ["LOCALAPPDATA"] = str(folder)
    os.environ["TEMP"] = os.environ["TMP"] = str(folder)
    os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = "16777216"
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
