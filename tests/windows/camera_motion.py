"""Packaged GUI camera regression. Synthetic frames only, no camera or network."""
import os
from pathlib import Path
import sys
import time

long_run=os.environ.get("DARE_QR_LONG_TEST")=="1"

if len(sys.argv)>2 and sys.argv[2]=='qr':
    import win_task
    win_task.enable_qr()
    from PySide6 import QtMultimedia as media
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtCore import QTimer, Qt
    import zxingcpp as zx

    def tile(text):
        code=zx.write_barcode_to_image(zx.create_barcode(text,zx.BarcodeFormat.QRCode),scale=7)
        h,w=memoryview(code).shape
        return QImage(bytes(code),w,h,w,QImage.Format_Grayscale8).copy()

    class Camera(media.QCamera):
        def isAvailable(self):
            return True

        def start(self):
            self.tile=tile('["192.0.2.1:443"]')
            self.other=tile('not a bridge')
            self.damaged=self.tile.copy()
            painter=QPainter(self.damaged)
            painter.fillRect(80,80,62,62,Qt.white)
            painter.end()
            self.timer=QTimer(self)
            self.timer.timeout.connect(self.send)
            self.start_time=time.monotonic()
            self.timer.start(33)

        def send(self):
            t=time.monotonic()-self.start_time
            image=QImage(960,540,QImage.Format_ARGB32)
            image.fill(0xff999999)
            delay=43 if long_run else 3
            if .25<t<1.3 or 1.6<t<2.9:
                painter=QPainter(image)
                painter.drawImage(360,140,self.damaged if t<1.3 else self.other)
                painter.end()
            if t>delay:
                t=t-delay+.15
                painter=QPainter(image)
                painter.drawImage(round(160+640*abs(t%1-.5)),140,self.tile)
                painter.end()
            self.captureSession().videoSink().setVideoFrame(media.QVideoFrame(image))

    media.QCamera=Camera
    win_task.run()
    sys.exit(0)

import quick_app as q
import quick_shell
import worker
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
assert q.STATE.is_relative_to(Path(os.environ['TEMP'])) and not q.STATE.exists()
q.STATE.mkdir(parents=True)
q.save(q.STATE/'settings.json',dict(q.load(),tor=False,warp=False,zones=False))
q.save(q.STATE/'updates.json',dict(auto=False))
(q.STATE/'welcome.done').touch()
original_child=worker.child
def synthetic(args,*extra,**kwargs):
    if 'qr' in args:
        args=list(args)
        args[args.index(q.ROOT/'win_task.py')]=Path(__file__).resolve()
    return original_child(args,*extra,**kwargs)
worker.child=synthetic

def tree(item):
    yield item
    for child in item.childItems():
        yield from tree(child)

def exercise(shell):
    w,b=shell.window,shell.backend
    w.setProperty('page',1)
    coords=[]
    results=[]
    b.scanned.connect(results.append)
    def sample():
        if b.cameraBox[4]==2:
            coords.append(b.cameraBox[0])
    b.previewChanged.connect(sample)
    def click(name):
        next(i for i in tree(w.contentItem()) if i.objectName()==name and i.isVisible()).click()
    yield 350
    click('addBridges')
    yield 300
    click('manualBridges')
    yield 300
    for attempt in range(2 if long_run else 3):
        coords.clear()
        opened=time.monotonic()
        click('openCamera')
        assert b.task=='qr'
        if attempt==0:
            while not b.cameraPreview and b.task:
                yield 40
            assert b.cameraPreview
            b.cancelTask()
        hints=set()
        while b.task:
            for i in tree(w.contentItem()):
                if i.objectName()=='scanHint' and i.isVisible():
                    hints.add(i.property('text'))
            yield 65
        yield 300
        assert len(results)==attempt and not b.cameraPreview and not q.load()['bridges']
        editor=next(i for i in tree(w.contentItem()) if i.isVisible() and i.property('label')=='Список мостов')
        assert editor.property('value')=='\n'.join(['192.0.2.1:443']*attempt)
        if attempt:
            assert any("Вижу контур" in h for h in hints)
            assert any("Код прочитан" in h for h in hints)
            assert any("Мост распознан" in h for h in hints)
            if long_run:
                assert any("Увеличьте" in h for h in hints)
                assert time.monotonic()-opened>43
                print("Live search past 43 seconds OK")
            # The first turn can be a minimum or a maximum, depending on frame timing.
            assert max(coords)-min(coords)>.16,coords
            assert any((mid-first)*(last-mid)<0 and min(abs(mid-first),abs(last-mid))>.06
                       for i,mid in enumerate(coords) for first in coords[:i] for last in coords[i+1:]),coords
            print('Tracked frames',len(coords),'normalized span',round(max(coords)-min(coords),3))
    print('Cancel, reopen, reverse direction, editor and no autosave OK')

original_init=quick_shell.Shell.__init__
def setup(self,*args):
    original_init(self,*args)
    steps=exercise(self)
    def tick():
        try:
            QTimer.singleShot(next(steps),tick)
        except StopIteration:
            QApplication.exit(0)
        except Exception:
            import traceback
            traceback.print_exc()
            QApplication.exit(2)
    QTimer.singleShot(350,tick)
    QTimer.singleShot(65000 if long_run else 27000,lambda:QApplication.exit(4))
quick_shell.Shell.__init__=setup
sys.exit(q.main())
