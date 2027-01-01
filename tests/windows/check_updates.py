"""Isolated GUI smoke test, using a local simulated release."""
import os
import sys
from pathlib import Path
import quick_app as q
import quick_shell
import update_client
from PySide6.QtCore import QTimer, QPointF
from PySide6.QtWidgets import QApplication

out=Path(os.environ['TEMP'])
assert q.STATE.is_relative_to(out) and not q.STATE.exists()
q.STATE.mkdir(parents=True,exist_ok=True)
q.save(q.STATE/'settings.json',dict(q.load(),tor=False,warp=False,zones=False))
(q.STATE/'welcome.done').touch()
def children(item):
    yield item
    for child in item.childItems():
        yield from children(child)

def test(shell):
    w=shell.window
    u=shell.backend.updates
    next(i for i in children(w.contentItem()) if i.objectName()=='versionButton').click()
    yield
    def find(name):
        return next(i for i in children(w.contentItem()) if i.objectName()==name and i.isVisible())
    assert w.property('page')==5
    row=find('updatesHeading')
    view=row.parentItem()
    while view and view.property('contentY') is None:
        view=view.parentItem()
    assert 40 <= row.mapToItem(view,QPointF()).y() < view.height()
    find('autoUpdates').click()
    assert not u.auto and not q.load('updates.json',{})['auto']
    find('previewUpdates').click()
    assert u.preview and not u.state["auto"]
    update_client.check=lambda *_:dict(version='0.7.1',notes='Новая версия Dare с улучшениями подключения и диагностики.',size=82000000,playerChanged=False)
    find('checkUpdates').clicked.emit()
    yield
    assert u.phase=='available' and find('downloadUpdate').isEnabled(),u.phase
    assert '0.7.1' in find('versionButton').property('text')
    w.grabWindow().save(str(out/'updates-ui.png'))
    w.resize(600,540)
    yield
    view.setProperty('contentY',view.property('contentY')+row.mapToItem(view,QPointF()).y()-24)
    yield
    w.grabWindow().save(str(out/'updates-small.png'))
    u.phase='ready'
    shell.backend.runner=object()
    try:
        u.apply()
        assert 'Отключите' in u.message
    finally:
        shell.backend.runner=None
    print('UI, persistence, release preview and active session blocker OK')

init=quick_shell.Shell.__init__
def setup(self,*args):
    init(self,*args)
    steps=test(self)
    def tick():
        try:
            next(steps)
            QTimer.singleShot(500,tick)
        except StopIteration:QApplication.exit(0)
        except Exception:
            import traceback
            traceback.print_exc()
            QApplication.exit(2)
    QTimer.singleShot(600,tick)
    QTimer.singleShot(20000,lambda:QApplication.exit(4))
quick_shell.Shell.__init__=setup
sys.exit(q.main())

