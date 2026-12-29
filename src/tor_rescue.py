"""Keep a working Tor process. Retry failing pools one bridge at a time."""
import os
import time
from bridges import digest, guard, select_pool, eligible
from model import STATE, load, save
from torlog import event


def snapshot(name):
    try:
        data=load(name,{})
        return data if isinstance(data,dict) else {}
    except (ValueError,OSError):
        return {}


class Recovery:
    def __init__(self,cfg,now):
        self.cfg=cfg
        self.enabled=cfg['mode'] in ('smart','manual','webtunnel')
        self.tried=set()
        self.attempts=0
        self.online=False
        self.pinned=None
        self.reset(now)
        self.selected=select_pool(cfg) if self.enabled else []
        pin=snapshot('tor-preferred.json')
        if self.enabled and type(pin.get('at')) is int and 0<=time.time()-pin['at']<86400:
            for line in self.candidates():
                if digest(line)==pin.get('key'):
                    self.selected=[line]
                    self.pinned=line
                    break

    def reset(self,now):
        self.started=self.progress=now
        self.percent=0
        self.verify_since=None
        self.verified=False

    def announce(self):
        if not self.enabled:
            return
        if len(self.selected)==1:
            line=self.selected[0]
            event('preferred' if line==self.pinned else 'single',self.cfg['bridges'].index(line)+1)
        elif self.selected:
            event('group',len(self.selected))
        else:
            event('auto')

    def candidates(self):
        health=snapshot('health.json')
        now=time.time()
        def rank(line):
            row=health.get(digest(line),{})
            if not 0<=now-row.get('at',0)<3600:
                return (1,0)
            if row.get('ok'):
                return (0,-row['at'])
            return (2,row.get('missed',1))
        return sorted(eligible(self.cfg,health),key=rank)

    def advance(self,now):
        # A failed multi-bridge attempt does not identify which member failed.
        if len(self.selected)==1:
            self.tried.update(self.selected)
            self.attempts+=1
        candidates=self.candidates()
        pending=[b for b in candidates if b not in self.tried]
        if self.cfg['mode']=='smart' and self.selected and (self.attempts>=3 or len(candidates)==self.attempts):
            # Keep failed entries marked during the restart delay. Otherwise the
            # Windows worker treats the same list as fresh and skips fallback.
            self.selected=[]  # Allow the smart backend to try its other transports.
            self.attempts=0
        else:
            if not pending:
                self.tried.clear()
                pending=candidates
            self.selected=pending[:1]
        self.reset(now)
        return self.selected

    def exited(self,now):
        self.online=False
        if self.enabled and self.cfg['bridges']:
            return self.advance(now)
        self.reset(now)
        return self.selected

    def remember(self,live):
        if not live:
            return
        if len(live)>1 or os.name=='nt' and (STATE/'tor/control-cookie').exists():
            guards=snapshot('tor/guards.json')
            live=[b for b in live if guard(b,guards)==3]
        if len(live)!=1 or live[0] not in self.cfg['bridges'] or live[0] in self.cfg['disabled']:
            return
        line=live[0]
        now=int(time.time())
        pin=snapshot('tor-preferred.json')
        if self.pinned!=line or type(pin.get('at')) is not int or now-pin['at']>=3600:
            try:
                save(STATE/'tor-preferred.json',dict(at=now,key=digest(line)))
                self.pinned=line
            except OSError:
                pass

    def update(self,ready,misses,progress,now,live=(),*,traffic=False):
        if ready:
            if not self.online:
                event('exit')
            self.online=True
            self.tried.clear()
            self.attempts=0
            self.reset(now)
            self.verified=True
            if self.enabled:
                self.remember(live)
            return None
        if self.online:
            event('lost')
            self.online=False
        # Time a post-bootstrap outage from the first failed sample, not
        # from the previous success (which may be a full interval earlier).
        # Other HTTPS replies can keep a verified process alive but never
        # count as IsTor or enable a route.
        if os.name=='nt' and progress.get('stage')=='verify':
            if self.verify_since is None or self.verified and traffic:
                self.verify_since=now
            if misses<3 or now-self.verify_since<90:
                return None
            event('probe')
            return self.exited(now)
        if not self.enabled or not self.cfg['bridges']:
            return None
        stage=progress.get('stage')
        if stage=='waiting':
            self.reset(now)
            return None
        if stage=='bootstrap' and progress.get('percent',0)>self.percent:
            self.percent=progress['percent']
            self.progress=now
        if misses<3:
            return None
        elapsed=now-self.started
        if not self.selected:
            if elapsed<210:
                return None
        elif stage in ('retry','failed'):
            if elapsed<15:
                return None
        elif os.name == 'nt' and stage == 'bootstrap':
            from win_tor import stalled
            if not stalled(self.percent, now - self.progress):
                return None
        elif elapsed<180 and now-self.progress<65:
            return None
        return self.advance(now)
