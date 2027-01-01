"""Short-lived desktop tasks. The caller owns this process and its descendants."""
import os
from pathlib import Path
import sys
import time
import struct

FRAME_BYTES=524288
HEADER=struct.Struct("<II4fI")  # sequence, JPEG length, normalized edges, recognition state


def enable_qr():
    import PySide6
    folder = Path(__file__).parent / "bundle/qr"
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
        PySide6.__path__.insert(0, str(folder / "PySide6"))
        global _qr_dll, _qt_dll
        _qt_dll = os.add_dll_directory(str(Path(PySide6.__file__).parent))
        _qr_dll = os.add_dll_directory(str(folder / "PySide6"))


def bridge_payload(text):
    """Unwrap Tor bridge lists without accepting arbitrary configuration directives."""
    import json
    from win_tor import parse_bridges
    text=text.strip().lstrip("\ufeff").strip()
    if text.startswith(('[','{','"')):
        try:
            data=json.loads(text)
        except (ValueError,RecursionError):
            data=text  # A bare IPv6 address may begin with '['.
        if isinstance(data,dict):
            data=data.get('bridges')
        if isinstance(data,list) and all(isinstance(row,str) for row in data):
            data="\n".join(data)
        if not isinstance(data,str):
            raise ValueError('bridge list')
        text=data
    text=text.replace("\t"," ").replace("\u00a0"," ").replace("\r\n","\n")
    return parse_bridges(text)


def detect(image,tracking=False,region=None,alternate=False):
    enable_qr()
    from zxingcpp import BarcodeFormat, read_barcodes, Binarizer, TextMode
    from PySide6.QtGui import QImage
    if image.isNull():
        return (None if tracking else []),None
    gray=image.convertToFormat(QImage.Format_Grayscale8)
    width,height=gray.width(),gray.height()
    bounds=None
    decoded=False
    rows=[]
    def read(frame,x,y,mode):
        nonlocal bounds,decoded
        for found in read_barcodes(frame,formats=BarcodeFormat.QRCode,try_invert=True,
                                   return_errors=tracking,text_mode=TextMode.Plain,binarizer=mode):
            p=found.position
            points=(p.top_left,p.top_right,p.bottom_left,p.bottom_right)
            xs=[x+v.x for v in points]
            ys=[y+v.y for v in points]
            if min(max(xs)-min(xs),max(ys)-min(ys))<12:
                continue
            box=(max(0,(min(xs)-25)/width),max(0,(min(ys)-15)/height),
                 min(1,(max(xs)+25)/width),min(1,(max(ys)+15)/height))
            if not found.valid:
                if bounds is None:
                    bounds=box
                continue
            decoded=True
            if not rows:
                bounds=box
            try:
                parsed=bridge_payload(found.text)
            except ValueError:
                continue
            rows.extend(parsed)
            if tracking and rows:
                return

    # Keep the full-frame pass so a moving QR can leave the last crop.
    read(gray,0,0,Binarizer.LocalAverage)
    if not decoded and (alternate or not tracking):
        roi=bounds or region
        if roi:
            l,t,r,b=roi
            dx,dy=(r-l)*.24,(b-t)*.24
            x,y=max(0,int((l-dx)*width)),max(0,int((t-dy)*height))
            right,bottom=min(width,int((r+dx)*width)),min(height,int((b+dy)*height))
            if right>x and bottom>y:
                read(gray.copy(x,y,right-x,bottom-y),x,y,Binarizer.GlobalHistogram)
        else:
            read(gray,0,0,Binarizer.GlobalHistogram)
    return (list(dict.fromkeys(rows)) if decoded or not tracking else None),bounds


def qr_lines(image):
    return detect(image)[0]


class Tracking:
    """Keep geometric tracking separate from validated bridge data."""
    HOLD=.65
    CONFIRM=.72

    def __init__(self):
        self.lines=[]
        self.bounds=self.sample=None
        self.velocity=(0,)*4
        self.last=self.start=0
        self.state=0

    def project(self,seconds):
        return tuple(max(0,min(1,x+v*seconds)) for x,v in zip(self.sample,self.velocity))

    def feed(self,lines,bounds,now):
        # A successful, validated read survives brief blur. A user still confirms in the editor.
        if self.lines and now-self.start>=self.CONFIRM:
            return True
        if self.lines and lines!=self.lines:
            lines=None
        if self.sample and bounds and lines is None and now-self.last<self.HOLD:
            if max(abs(a-b) for a,b in zip(bounds,self.sample))>.18:
                bounds=None
        if not bounds:
            if self.sample and (now-self.last<=self.HOLD or self.lines):
                self.bounds=self.project(min(.07,now-self.last))
            else:
                self.__init__()
            return False
        if lines and not self.lines:
            self.start=now
            self.lines=lines
        if self.lines:
            self.state=2
        elif lines is not None:
            self.state=1
        elif self.state!=1:
            self.state=3
        dt=now-self.last
        if self.sample and .003<dt<.2:
            # Filter stationary jitter more aggressively than deliberate motion.
            delta=[a-b for a,b in zip(bounds,self.sample)]
            amount=max(abs(x) for x in delta)
            alpha=min(.96,.18+amount*38)
            if amount<.002:
                alpha=0
            def speed(d,v):
                current=max(-1.4,min(1.4,d/dt))
                if abs(d)<.003:
                    return 0
                return current if current*v<0 else .65*current+.35*v
            self.velocity=tuple(speed(d,v) for d,v in zip(delta,self.velocity))
            self.sample=tuple(x+alpha*d for x,d in zip(self.sample,delta))
        else:
            self.sample=bounds
            self.velocity=(0,)*4
        self.last=now
        self.bounds=self.project(min(.045,max(0,dt)))
        return False



def preview(image):
    from PySide6.QtCore import QBuffer, QIODevice, Qt
    data = QBuffer()
    data.open(QIODevice.WriteOnly)
    frame = image.scaled(640, 480, Qt.KeepAspectRatio, Qt.FastTransformation)
    if frame.save(data, "JPEG"):
        return bytes(data.data())


def scan(path, folder, channel=None):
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
    import mmap
    from concurrent.futures import ThreadPoolExecutor
    formats=[f for f in camera.cameraDevice().videoFormats() if f.maxFrameRate()>=24]
    if formats:
        camera.setCameraFormat(min(formats,key=lambda f:abs(f.resolution().width()-1280)))
    pool=ThreadPoolExecutor(max_workers=1)
    pending=None
    sequence=0
    tracking=Tracking()
    frames=mmap.mmap(-1,FRAME_BYTES,tagname=channel)
    def frame_ready(frame):
        nonlocal pending,sequence
        if pending and pending.done():
            try:
                result=pending.result()
            except (ValueError,RuntimeError):
                # A defective video frame must not disable the next decoding attempt.
                result=None,None
            if tracking.feed(*result,time.monotonic()):
                save(folder/"candidate.json",tracking.lines)
                app.exit(0)
                return
            pending=None
        image=frame.toImage()
        if image.isNull():
            return
        if not pending:
            pending=pool.submit(detect,image.copy(),True,tracking.bounds,sequence%6==0)
        data=preview(image)
        if data:
            if len(data)<len(frames)-HEADER.size:
                sequence+=2
                state=tracking.state
                HEADER.pack_into(frames,0,sequence-1,len(data),*(tracking.bounds or (0,0,0,0)),state)
                frames[HEADER.size:HEADER.size+len(data)]=data
                frames[:4]=sequence.to_bytes(4,'little')
    sink.videoFrameChanged.connect(frame_ready)
    camera.errorOccurred.connect(lambda *_:app.exit(1))
    try:
        camera.start()
        if app.exec() or not (folder/'candidate.json').exists():
            raise ValueError
    finally:
        sink.videoFrameChanged.disconnect(frame_ready)
        camera.stop()
        pool.shutdown(wait=True)
        frames.close()
        session.setCamera(None)
        session.setVideoSink(None)


def run():
    folder = Path(sys.argv[1])
    os.environ["LOCALAPPDATA"] = str(folder)
    os.environ["TEMP"] = os.environ["TMP"] = str(folder)
    from model import save, STATE
    STATE.mkdir(exist_ok=True)
    if sys.argv[2] == "qr":
        scan(sys.argv[3],folder,sys.argv[4] if len(sys.argv)>4 else None)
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
