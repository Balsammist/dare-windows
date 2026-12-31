"""Run with packaged python -B in a fresh isolated portable extraction."""
import http.server
import os
from pathlib import Path
import sys
import threading
import time

import quick_app as q
import quick_shell
import portable_profile
import win_modules as modules
from PySide6.QtCore import QTimer, QUrl
from PySide6.QtWidgets import QApplication

packages = Path(sys.argv[1]).resolve()
assert (modules.ROOT.parent / "portable.flag").exists()
assert not (q.STATE / "settings.json").exists()
assert modules.present('tor') and not modules.present('player')
assert not (modules.ROOT.parent.parent / "Modules").exists()
assert q.STATE == modules.ROOT.parent/'Data/Dare'
ranges = []


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        file = packages/'Dare-player.zip'
        assert self.path == '/'+file.name
        size = file.stat().st_size
        offset = int(self.headers.get('Range','bytes=0-')[6:-1])
        ranges.append(offset)
        self.send_response(206 if offset else 200)
        self.send_header('Content-Length',str(size-offset))
        self.send_header('Content-Range',f'bytes {offset}-{size-1}/{size}')
        self.end_headers()
        with file.open('rb') as stream:
            stream.seek(offset)
            try:
                while block := stream.read(65536):
                    self.wfile.write(block)
                    time.sleep(.002)
            except OSError:
                pass


def children(item):
    yield item
    for child in item.childItems():
        yield from children(child)


def unlock(folder):
    portable_profile.unlock(folder, "example test")
    return True


def exercise(shell):
    backend = shell.backend
    manager = backend.modules
    window = shell.window
    assert modules.present('mihomo')
    assert window.property('welcoming')
    assert manager.finishSetup()
    window.setProperty('welcoming',False)
    backend.option('tor',False)
    backend.option('warp',True)
    assert q.load()['warp'] and not q.load()['tor']
    assert not backend.runner
    def click(key):
        button = next(b for b in children(window.contentItem()) if b.objectName() == 'offer_'+key)
        button.clicked.emit()
    manager.file('player',QUrl.fromLocalFile(str(modules.ROOT/'modules.json')))
    yield lambda: not manager.active
    assert not modules.present('player') and 'повреждён' in manager.messages['player']
    window.setProperty('page',0)
    manager.source = f'http://127.0.0.1:{server.server_port}'
    window.setProperty('page',4)
    yield lambda: True
    click('player')
    yield lambda: '%' in manager.messages['player']
    bar = next(b for b in children(window.contentItem()) if b.objectName()=='transferBar')
    deadline=time.monotonic()+.4
    yield lambda: time.monotonic()>deadline
    assert not bar.isVisible(), 'duplicate transfer'
    window.setProperty('page',0)
    deadline=time.monotonic()+.45
    yield lambda: time.monotonic()>deadline
    assert bar.isVisible() and bar.height()>=55
    click_bar = lambda: next(b for b in children(window.contentItem()) if b.objectName()=='holdDownload').clicked.emit()
    click_bar()
    yield lambda: manager.onHold
    window.grabWindow().save(str(packages.parent.parent/'paused.png'))
    checkpoint=manager.messages['player']
    deadline=time.monotonic()+.8
    yield lambda: time.monotonic()>deadline
    assert manager.onHold and checkpoint==manager.messages['player']
    window.setProperty('page',4)
    deadline=time.monotonic()+.45
    yield lambda: time.monotonic()>deadline
    assert not bar.isVisible()
    window.setProperty('page',0)
    deadline=time.monotonic()+.45
    yield lambda: time.monotonic()>deadline
    assert bar.isVisible()
    click_bar()
    yield lambda: not manager.active
    assert modules.present('player'),manager.messages
    print('background pause/resume',ranges,flush=True)
    import win_player
    win_player.prepare(modules.ROOT)
    assert (q.STATE/'settings.json').read_bytes().startswith(portable_profile.MAGIC)
    yield lambda: True
    window.grabWindow().save(str(packages.parent.parent/'verified.png'))


def setup(self,*args):
    init(self,*args)
    steps = exercise(self)
    waiting = lambda: True
    def tick():
        nonlocal waiting
        try:
            if waiting():
                waiting = next(steps)
            QTimer.singleShot(100,tick)
        except StopIteration:
            QApplication.exit(0)
        except Exception:
            import traceback
            traceback.print_exc()
            QApplication.exit(2)
    QTimer.singleShot(500,tick)
    QTimer.singleShot(120000,lambda: QApplication.exit(4))


init = quick_shell.Shell.__init__
quick_shell.Shell.__init__ = setup
portable_profile.prompt = unlock
os.environ['NO_PROXY']='127.0.0.1'
with http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        sys.exit(q.main())
    finally:
        server.shutdown()





