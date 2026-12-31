import sys,os,time
from pathlib import Path
import quick_app as q, quick_shell
from PySide6.QtCore import QObject,QTimer
from PySide6.QtWidgets import QApplication
import worker
worker.run_sessions=lambda:worker.stop.wait(70)
out=Path(os.environ['TEMP'])
assert q.STATE.is_relative_to(out) or (q.ROOT.parent/'portable.flag').exists()
def tree(obj):
    yield obj
    for child in obj.childItems():
        yield from tree(child)
def exercise(shell):
    w=shell.window
    def find(name):
        return next(b for b in tree(w.contentItem()) if b.objectName()==name and b.isVisible())
    def click(name):
        btn=find(name)
        assert btn.isEnabled(),name
        btn.clicked.emit()
    def capture(name):
        w.grabWindow().save(str(out/(name+'.png')))
        print(name,flush=True)
    if 'repeat' in sys.argv:
        assert not w.property('welcoming')
        capture('repeat')
        return
    for name in ('start','tor','warp','modules'):
        yield
        if name=='warp' and 'fixture' in sys.argv:
            import base64
            from PySide6.QtCore import QUrl
            from unittest.mock import patch
            import tempfile
            assert w.property('hasTor')
            key=base64.b64encode(bytes(32)).decode()
            with tempfile.TemporaryDirectory(dir=out) as scratch:
                file=Path(scratch)/'example.conf'
                file.write_text(f"[Interface]\nAddress=192.0.2.1/32\nPrivateKey={key}\n[Peer]\nPublicKey={key}\nEndpoint=192.0.2.10:1234\n")
                with patch('actions.inspect_warp',return_value={'tcp':{'ok':True},'udp':{'ok':True}}):
                    shell.backend.importProfile(0,QUrl.fromLocalFile(str(file)))
                    while shell.backend.profileBusy:
                        yield
                    assert q.load()['warp'] and q.load()['profiles']
                    assert not q.load()['tor']
                    assert shell.backend.runner, 'WARP did not start'
                    print('WARP import with simulated checks, without Tor OK')
            yield
        capture(name)
        if name=='tor':click('skipTor')
        elif name=='warp' and 'fixture' not in sys.argv:click('skipWarp')
        elif name!='modules':click('setupNext')
    click('setupNext')
    yield
    capture('summary')
    click('setupNext')
    yield
    assert not w.property('welcoming')
    w.setProperty('page',1)
    yield
    capture('torMain')
    assert find("torControls").isEnabled()==w.property('hasTor')
    w.setProperty('page',4)
    w.setProperty('probeServiceIndex',4)
    yield
    capture('diag')
    assert not find('probeRun').isEnabled()
def setup(self,*args):
    init(self,*args)
    steps=exercise(self)
    def tick():
        try:
            next(steps)
            QTimer.singleShot(400,tick)
        except StopIteration:
            QApplication.exit(0)
        except Exception:
            import traceback
            traceback.print_exc()
            QApplication.exit(2)
    QTimer.singleShot(300,tick)
    QTimer.singleShot(60000,lambda: QApplication.exit(4))
init=quick_shell.Shell.__init__
quick_shell.Shell.__init__=setup
sys.exit(q.main())


