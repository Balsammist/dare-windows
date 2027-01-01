"""Exercise installed or portable setup with a local, isolated profile. No network."""
from pathlib import Path
import sys, os, time, base64
from unittest.mock import patch
import quick_app as q, quick_shell, worker, win_modules as modules
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

out=Path(os.environ["TEMP"])
assert q.STATE.is_relative_to(out)
assert q.ROOT.is_relative_to(out)
started=[]
def run():
    started.append(True)
    worker.stop.wait(60)
worker.run_sessions=run

if (q.ROOT.parent/'portable.flag').exists():
    import portable_profile
    original=portable_profile.prompt
    def unlock(folder):
        def select():
            w=next(w for w in QApplication.topLevelWindows() if w.objectName()=='portableWindow')
            buttons=[b for b in tree(w.contentItem()) if b.isVisible() and b.objectName()=="unlock"]
            assert buttons
            buttons[-1].clicked.emit()
        if not (folder/"windows.profile").exists():QTimer.singleShot(400,select)
        return original(folder)
    portable_profile.prompt=unlock

def tree(item):
    yield item
    for c in item.childItems():yield from tree(c)
def exercise(shell):
    w=shell.window
    backend=shell.backend
    def find(name):
        return next(b for b in tree(w.contentItem()) if b.objectName()==name and b.isVisible())
    def click(name):
        btn=find(name)
        assert btn.isEnabled(),name
        btn.clicked.emit()
    def capture(name):
        w.grabWindow().save(str(out/(name+'.png')))
    if 'repeat' in sys.argv:
        assert not w.property('welcoming') and started and not q.load()['login']
        assert modules.present('tor')
        print('repeat, enabled on launch with Windows startup disabled OK')
        return
    assert w.property('welcoming') and not started
    click('setupNext')
    yield
    assert modules.present('tor') and q.load()['tor'] and q.load()['warp']
    capture('torFirst')
    click('skipTor')
    yield
    with patch('register_warp.request',side_effect=RuntimeError('WARP POST failed with curl exit 35')) as post:
        click('createFirst')
        yield
        click('confirmWarp')
        yield
        while backend.profileBusy:yield
        assert post.called
        assert "curl exit 35" in backend.visible["registrationIssue"]
    capture('failed')
    click('setupBack')
    yield
    find("firstTor").click()
    yield
    assert started and q.load()['tor']
    capture('onion')
    assert not any(b.objectName()=='setupNext' and b.isVisible() for b in tree(w.contentItem()))
    port=q.actions.tor_proxy_port(q.load())
    (q.STATE/'tor').mkdir(exist_ok=True)
    (q.STATE/'tor/control-cookie').touch()
    q.save(q.STATE/'tor/progress.json',dict(stage='verify',percent=100))
    q.save(q.STATE/'status.json',dict(checked=int(time.time()),phase='online',tor_port=port,tests={'Tor.tcp':dict(ok=True,ms=120)}))
    backend.poll()
    yield
    capture('verifiedTor')
    click('setupNext')
    yield
    capture('warpFirst')
    key=base64.b64encode(bytes([1])*32).decode()
    data={'warp_enabled':True,'config':{'interface':{'addresses':{'v4':'192.0.2.2','v6':'2001:db8::2'}},'peers':[{'public_key':key}],'client_id':'AQID'}}
    with patch('worker.tcp',return_value=True),patch('register_warp.request',side_effect=[dict(id='fixture',token='test',config=data['config']),data]) as post,patch('actions.inspect_warp',return_value={'tcp':{'ok':True},'udp':{'ok':True}}):
        click('createFirst')
        yield
        click('confirmWarp')
        yield
        while backend.profileBusy:yield
        assert post.call_count==2,backend.profileMessage
        assert all(not c.kwargs["direct"] and c.kwargs["proxy"]==f"socks5h://127.0.0.1:{port}" for c in post.call_args_list)
        assert q.load()['profiles'] and q.load()['warp'] and not backend.visible["registrationIssue"],backend.profileMessage
    click('setupNext')
    yield
    assert find('builtInTor').property('checked') and not find('builtInTor').isEnabled()
    capture('modulesLast')
    click('setupNext')
    yield
    click('setupNext')
    yield
    assert not w.property('welcoming')
    click('mainProxy')
    yield
    capture('port')
    sheet=w.findChild(__import__('PySide6').QtCore.QObject,'proxyHelp')
    assert sheet.property('visible')
    sheet.setProperty('visible',False)
    yield
    # Reproduce an installed primary with a rejected candidate in the queue.
    w.setProperty('page',2)
    yield
    primary = q.load()['profiles']['Primary']
    pending = q.STATE/'devices'/'rejected'
    pending.mkdir()
    q.save(pending/'registration.json',dict(id='unused',token='fake'))
    q.save(pending/'candidate.conf',primary.replace(q.wg(primary,'Primary')['private-key'], key))
    backend.refresh()
    yield
    assert not find('newWarp1').isEnabled() and find('retryWarp1').isEnabled()
    for candidate in (q.STATE/'devices').glob('*/candidate.conf'):
        os.utime(candidate,(time.time()-3650,)*2)
    backend.refresh()
    backend.poll()
    yield
    assert find('newWarp0').isEnabled() and find('retryWarp0').isVisible()
    with patch('worker.tcp',return_value=True),patch('register_warp.request',side_effect=[dict(id='second',token='test',config=data['config']),data]) as post,patch('actions.inspect_warp',return_value={'tcp':{'ok':True},'udp':{'ok':True}}):
        click('newWarp1')
        yield
        assert find('warpViaTor').property('checked')
        click('confirmWarp')
        yield
        while backend.profileBusy:yield
        assert [c.args[0] for c in post.call_args_list]==['POST','PATCH'],backend.profileMessage
        assert all(not c.kwargs['direct'] and c.kwargs['proxy']==f'socks5h://127.0.0.1:{port}' for c in post.call_args_list)
        assert q.load()['profiles']['Primary']==primary and 'Backup' in q.load()['profiles']
        assert not backend.visible['candidate']
    w.setProperty('page',5)
    yield
    find('connectOnOpen').click()
    assert q.load()['login_connect'] and not q.load()['login']
    from PySide6.QtCore import QPointF
    assert find('settingsBuiltInTor').property('checked') and not find('settingsBuiltInTor').isEnabled()
    # The OS can assign a free TCP port that is occupied by a UDP socket.
    current = q.load()
    for tor_port in range(31000,31200,2):
        probe = dict(current, tor_listener=True, warp_listener=True,
                     tor_port=tor_port, warp_port=tor_port+1)
        try:
            worker.free_ports(probe, exclude=worker.reserved_ports(current))
        except OSError:
            continue
        break
    else:
        raise AssertionError("No free TCP/UDP listener pair")
    messages=[]
    backend.notice.connect(messages.append)
    assert backend.ports(str(current['port']),str(tor_port),str(tor_port+1),True,True),messages
    yield
    assert all(backend.visible['listeners'])
    for size in [(1064,742),(600,540)]:
        w.resize(*size)
        yield
        row=find('portHelp0')
        parent=row.parentItem()
        while parent and parent.property('contentY') is None:parent=parent.parentItem()
        if parent:parent.setProperty('contentY',parent.property('contentY')+row.mapToItem(parent,QPointF()).y()-155)
        yield
        capture('ports'+str(size[0]))
        for n in range(3):
            if not backend.visible['listeners'][n]:continue
            names=['portHelp'+str(n),'copyHTTP'+str(n),'copySOCKS5'+str(n)]
            pts=[find(name).mapToScene(QPointF()) for name in names]
            assert max(pt.y() for pt in pts)-min(pt.y() for pt in pts)<1
            assert pts[0].x()+find(names[0]).width()<=pts[1].x() and pts[2].x()+find(names[2]).width()<=w.width()
    click('portHelp0')
    yield
    assert sheet.property('visible')
    w.resize(620,480)
    yield
    capture('smallPort')
    def inside(name):
        button=find(name)
        pos=button.mapToScene(QPointF())
        assert 0 <= pos.y() and pos.y()+button.height() <= w.height()-24, name
    inside('throneHint')
    click('throneHint')
    yield
    inside('copyThrone')
    capture('throneHelp')
    print('Tor offline, setup autoconnect, registration retry through Tor, home/settings ports OK')

def setup(self,*args):
    init(self,*args)
    steps=exercise(self)
    def tick():
        try:
            next(steps)
            QTimer.singleShot(420,tick)
        except StopIteration:QApplication.exit(0)
        except Exception:
            import traceback
            traceback.print_exc()
            QApplication.exit(2)
    QTimer.singleShot(450,tick)
    QTimer.singleShot(60000,lambda:QApplication.exit(4))
init=quick_shell.Shell.__init__
quick_shell.Shell.__init__=setup
sys.exit(q.main())

