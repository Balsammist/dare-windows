"""Local Mihomo samples. Only allowlisted fields may leave this module."""
from collections import deque
from contextlib import contextmanager
import ipaddress
import json
import re
import queue
import threading
import time
from http.client import HTTPException
from model import STATE,save,load
from adaptive import DOMAIN,allowed,zone


def destination(value):
    value=value.lower().strip('[]').rstrip('.')
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        if len(value)<=253 and DOMAIN.fullmatch(value):
            return value


def event(line):
    match=re.search(r'^\[(TCP|UDP)\] (.*?) --> (\[[\da-fA-F:]+\]|[a-zA-Z0-9.-]+):(\d+) (.*)$',line)
    if not match:
        return
    protocol,origin,address,port,rest=match.groups()
    host=destination(address)
    if not host or 'IN-NAME' in line or 'InName' in line:
        return
    failed=origin.startswith('dial ')
    if failed and origin.startswith('dial DIRECT '):
        return dict(host=host,port=int(port),protocol=protocol,path='DIRECT',result='Ошибка',failed=True)
    path=re.search(r'(?:using |\[)(?:Peer-)?(Primary|Backup|Tor|DIRECT|REJECT)(?:\]|$)',rest)
    if not path and not failed:
        return
    return dict(host=host,port=int(port),protocol=protocol,path=path[1] if path else '',
                result='Ошибка' if failed else 'Маршрут выбран',failed=failed)


def speed(old,new):
    if old and 0<new[0]-old[0]<3 and new[1]>=old[1] and new[2]>=old[2]:
        return [round((new[i]-old[i])/(new[0]-old[0])) for i in (1,2)]
    return [None,None]


def listen(control,stop,events):
    while not stop.is_set():
        try:
            with control('/logs?level=info',stream=True) as stream:
                while not stop.is_set():
                    line=stream.readline(65536)
                    if not line:
                        break
                    row=event(json.loads(line).get('payload',''))
                    if row and not events.full():
                        events.put_nowait(row)
        except (OSError,ValueError,HTTPException):
            pass
        stop.wait(.2)


@contextmanager
def telemetry(cfg,control,pending):
    stop=threading.Event()
    events=queue.Queue(256)
    def collect():
        recent=deque(maxlen=60)
        samples=deque(maxlen=90)
        previous=None
        known=set()
        last={}
        seen={}
        def record(row):
            # Optimistic SOCKS can report selection even if the remote dial fails.
            # A repeated selection only queues independent probes, never a verdict.
            d=row['host']
            if row['failed'] and row['path']=='DIRECT' and len(pending)<128 and zone(d,cfg):
                pending[d]=True
            if row['protocol']=='TCP' and row['port']==443 and allowed(d,cfg) and allowed(d,settings):
                repeated=row['path'] in ('Primary','Backup') and row['result']=='Маршрут выбран'
                if row['failed'] or repeated and d in seen:
                    if len(pending)<16 and now-last.get(d,0)>180:
                        pending[d]=True
                        last[d]=now
                if repeated and len(seen)<256:
                    seen[d]=now
            if enabled:
                recent.append(dict(row,at=now))
        while not stop.is_set():
            now=int(time.time())
            settings=load()
            enabled=settings['history']
            clear=STATE/'clear'
            clearing=clear.exists()
            if not enabled or clearing:
                recent.clear()
                if clearing:
                    for _ in range(events.qsize()):
                        events.get_nowait()
            while recent and now-recent[0]['at']>=1800:
                recent.popleft()
            seen={d:t for d,t in seen.items() if now-t<=30}
            last={d:t for d,t in last.items() if now-t<=180}
            for _ in range(events.qsize()):
                record(events.get_nowait())
            current=None
            try:
                info=json.loads(control('/connections'))
                current=(time.monotonic(),info['downloadTotal'],info['uploadTotal'])
                ids=set()
                for connection in info.get('connections') or []:
                    meta=connection['metadata']
                    ids.add(connection['id'])
                    if connection['id'] in known or str(meta.get('inboundPort'))!=str(cfg['port']):
                        continue
                    host=destination(meta.get('host') or meta.get('destinationIP',''))
                    proto=meta.get('network','').upper()
                    path=next((p for p in connection.get('chains',[]) if p in ('Tor','Primary','Backup','DIRECT')),None)
                    if host and path and proto in ('TCP','UDP'):
                        record(dict(host=host,port=int(meta['destinationPort']),protocol=proto,
                            path=path,result='Открыто',failed=False))
                known=ids
            except (OSError,HTTPException,ValueError,KeyError,TypeError):
                pass
            samples.append([now,*(speed(previous,current) if current else [None,None])])
            previous=current
            if clear.exists():
                recent.clear()
            save(STATE/'traffic.json',dict(active=len(known) if current else None, totals=current[1:] if current else None, samples=list(samples),recent=list(reversed(recent))))
            # Acknowledge the request only after the filtered snapshot is visible.
            if clearing:
                clear.unlink(missing_ok=True)
            stop.wait(1)
    threads=[threading.Thread(target=collect,daemon=True)]
    if cfg['history'] or cfg['probes'] or cfg['zones']:
        threads.append(threading.Thread(target=listen,args=(control,stop,events),daemon=True))
    for t in threads:
        t.start()
    try:
        yield
    finally:
        stop.set()
        for t in threads:
            t.join()
        (STATE/'traffic.json').unlink(missing_ok=True)
