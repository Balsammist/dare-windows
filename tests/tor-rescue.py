"""Synthetic clock, bridge health and guard reports in an isolated XDG state."""
import time, os
from model import STATE,DEFAULT,save
from bridges import digest
from tor_rescue import Recovery
import torlog

STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
a,b,c,d,e=[f'192.0.2.{n}:443 '+str(n)*40 for n in range(1,6)]
cfg=dict(DEFAULT,bridges=[a,b,c,d,e],disabled=[e])
def health(line,sec,ok=True):
    return digest(line),dict(ok=ok,at=int(time.time())-sec,missed=0 if ok else 3)
save(STATE/'health.json',dict([health(a,120),health(b,90),health(c,4),health(d,5,False),health(e,1)]))
if os.name == 'nt':
    single = Recovery(dict(cfg, mode='smart', bridges=[a], disabled=[]), 0)
    assert single.selected == [a]
    assert single.exited(70) == []
    assert a in single.tried, "worker would immediately reselect the failed bridge"
    assert single.exited(150) == [a]
    print('Windows smart fallback survives the restart delay')
    slow = Recovery(dict(cfg, mode='manual'), 0)
    progress = dict(stage='bootstrap', percent=30)
    assert slow.update(False, 3, progress, 20) is None
    assert slow.update(False, 6, progress, 90) is None
    assert slow.update(False, 8, progress, 125) is not None
    print('Windows consensus timeout follows the Tor watchdog')
    verify=dict(stage='verify',percent=100)
    steady=Recovery(cfg,0)
    assert steady.update(True,0,verify,10) is None
    assert steady.update(False,1,verify,55) is None
    assert steady.update(False,3,verify,90) is None
    assert steady.update(False,5,verify,150,traffic=True) is None
    assert steady.update(False,6,verify,239) is None
    assert steady.update(False,7,verify,240) is not None
    # Never keep an unconfirmed new process indefinitely.
    assert steady.update(False,8,verify,260,traffic=True) is None
    assert steady.update(False,12,verify,351,traffic=True) is not None
    print('Verified Tor survives a check-site outage, dead and unverified exits rotate')
plan=Recovery(cfg,0)
assert set(plan.selected)=={a,b,c,d}
assert plan.update(False,1,{},20) is None
assert plan.update(False,4,{'stage':'bootstrap','percent':60},60) is None
assert plan.update(False,5,{'stage':'bootstrap','percent':75},100) is None
assert plan.update(False,7,{'stage':'retry'},110)==[c]
assert plan.update(True,0,{},120,[c]) is None
assert plan.update(True,0,{},600,[c]) is None
assert Recovery(cfg,0).selected==[c]
assert c not in Recovery(dict(cfg,disabled=[c]),0).selected
assert plan.update(False,1,{},605) is None
assert plan.update(False,4,{},680)==[b]
assert plan.update(False,6,{},750)==[a]
assert plan.update(False,8,{},820)==[]
assert plan.update(False,12,{},1040)==[d]
manual=Recovery(dict(cfg,mode='manual',pool_size=1),0)
assert manual.selected==[c]
assert manual.exited(1)==[b]
assert manual.exited(10)==[a]
assert manual.exited(20)==[d]
assert manual.exited(30)==[c]
assert Recovery(dict(cfg,mode='direct'),0).update(False,5,{},200) is None
assert Recovery(dict(cfg,bridges=[],disabled=[]),0).update(False,7,{},300) is None
print('Group stall, progressing bootstrap, individual recovery, pin, rotation and manual restrictions OK')
torlog.consume([b'DARE bootstrap 77\n', b'DARE 192.0.2.1 80\n', b'DARE failed 100 credential\n',b'DARE unsafe 7\n',b'DARE verify 100\n'])
text=torlog.render()
assert '77' in text and '192.0' not in text and 'credential' not in text
save(STATE/'tor-events.json',[[int(time.time()),'bootstrap',i%100] for i in range(300)])
torlog.event('exit')
assert len(torlog.render().splitlines())==300
if os.name!='nt':
    assert (STATE/'tor-events.json').stat().st_mode & 0o777==0o600
print('Tor event allowlist and retention OK')
