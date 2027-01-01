"""Run with an isolated packaged Python, LOCALAPPDATA and TEMP."""
import http.server
import json
import os
from pathlib import Path
import threading
import time
from unittest.mock import patch
import quick_app as q
from PySide6.QtCore import QObject, QCoreApplication
import win_modules as modules
import win_updates as updates
import update_client as api

out=Path(os.environ['TEMP'])
assert q.ROOT.is_relative_to(out) and q.STATE.is_relative_to(out) and not q.STATE.exists()
app=QCoreApplication([])
def wait(predicate):
    end=time.monotonic()+8
    while not predicate():
        assert time.monotonic()<end
        app.processEvents()
        time.sleep(.01)

owner=QObject()
owner.runner=None
m=modules.Modules(owner)
partial=q.ROOT/(modules.CAT['player']['name']+'.part')
assert not partial.exists() and not modules.present('player')
class Source(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        try:
            while True:
                self.wfile.write(bytes(65536))
                time.sleep(.02)
        except OSError: pass

os.environ['NO_PROXY']='127.0.0.1'
with http.server.ThreadingHTTPServer(('127.0.0.1',0),Source) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        for paused in (True,False):
            m.start('player',f'http://127.0.0.1:{server.server_port}')
            wait(lambda:partial.exists() and partial.stat().st_size>0)
            if paused:
                m.stop()
                assert m.onHold
            m.cancelDownload()
            wait(lambda:not m.active)
            assert not partial.exists() and not m.onHold and not modules.present('player')
    finally:
        m.close()
        server.shutdown()
print("Cancel during transfer and pause, partial cleanup and restart OK")

old=dict(auto=True,last=10000,other='keep')
q.save(q.STATE/'updates.json',old)
u=updates.Updates(owner,out)
u.window=QObject()
u.persist()
assert q.load('updates-v0.backup.json',{})==old
assert q.load('updates.json',{})['other']=='keep'
owner.runner=object()
owner.visible={'port':32123}
owner.current={'phase':'connecting'}
with patch.object(api,'check',side_effect=OSError('offline')) as check:
    u.check(True)
    assert not check.called and 'Нет рабочего' in u.message
    owner.current['phase']='online'
    with patch('win_updates.time.time',return_value=11799):
        u.periodic()
        assert not check.called
    with patch('win_updates.time.time',return_value=11800):
        u.periodic()
        wait(lambda:u.phase=='error')
        check.assert_called_once_with(32123,False)
        assert 'через Dare' in u.message
    u.option('preview',True)
    u.next_attempt=0
    u.periodic()
    u.check(False)
    assert check.call_count==1 and not u.state['auto']
    u.option('preview',False)
    assert u.state['auto']
    owner.runner=None
    u.check(True)
    wait(lambda:u.phase=='error')
    assert 'интернет' in u.message
q.save(q.STATE/'updates.json',{'schema':99})
updates.Updates(owner,out).persist()
assert q.load('updates.json',{})=={'schema':99}
print("30 min, active proxy, offline messages and old/future preferences OK")

import actions
for detail,expected in [('curl exit 35','Подключите Tor'),('HTTP 429','Повторите позже'),('HTTP 403','импортируйте')]:
    with patch('register_warp.new_device',side_effect=RuntimeError('WARP POST test '+detail)):
        try:
            actions.create_device('qa',consent=True)
        except actions.Problem as exc:
            assert expected in str(exc),str(exc)
        else:
            raise AssertionError('missing WARP error')
print('WARP TLS, rate limit, refusal OK')
