"""Exact TCP exceptions for new connections. Never inspect a client tunnel."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from model import STATE, SLOTS, save, load
from domains import matches, ZONES
from routing import explain_route
from configure import service_rules

RESERVED = [r.split(',')[1] for r in service_rules(True) if r.startswith('DOMAIN-SUFFIX,') and r.endswith(',Tor')]
RESERVED += ['localhost','local','internal','home.arpa','lan','test','invalid','arpa']
DOMAIN = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})')


def zone(domain,cfg):
    return (cfg['zones'] and domain.rsplit('.',1)[-1] in ZONES and len(domain)<=253
            and DOMAIN.fullmatch(domain) and explain_route(cfg,domain)['source']=='Зоны')


def allowed(domain,cfg):
    return (cfg['probes'] and cfg['tor'] and cfg['warp'] and len(domain)<=253 and DOMAIN.fullmatch(domain)
            and not zone(domain,cfg) and not any(domain==key or domain.endswith('.'+key) for key in RESERVED)
            and explain_route(cfg,domain)['tcp'] in ('Web','YouTube','Discord','Telegram'))


def classify(rc,headers):
    if rc:
        return 'failed' if rc in (5,6,7,28,35,52,55,56,97) else 'unknown'
    if re.search(rb'(?im)^x-error-code:\s*(unsupported_country_region_territory|region_blocked)\s*$',headers):
        return 'region'
    match = re.match(rb'HTTP/\S+ (\d+)',headers)
    if not match:
        return 'unknown'
    code = int(match[1])
    return 'ok' if 200<=code<400 else 'unknown'


def curl(argv, **kwargs):
    if os.name == 'nt':
        kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
        argv = [str(Path(os.environ['SystemRoot'])/'System32/curl.exe'), *argv[1:]]
    return subprocess.run(argv, **kwargs)


def probe(domain,port):
    # Fixed anonymous HEAD only. Remote DNS, verified TLS, no redirects or curlrc.
    check = curl(['curl','-q','-sI','--noproxy','','--max-time','6','--proxy',
        f'socks5h://127.0.0.1:{port}','https://'+domain+'/'],capture_output=True)
    return classify(check.returncode,check.stdout)


class Policy:
    def __init__(self):
        self.entries = {}
        self.good = {}
        self.next = {}

    def observe(self,domain,warps,tor,now):
        if not warps:
            return
        success = 'ok' in warps
        self.good[domain] = self.good.get(domain,0)+1 if success else 0
        if self.good[domain]>=2:
            self.reset(domain)
        elif all(v in ('failed','region') for v in warps) and tor=='ok':
            if domain not in self.entries:
                if len(self.entries)>=64:
                    self.reset(next(iter(self.entries)))
                self.entries[domain]=dict(at=now,until=now+1800,
                    reason='Отказ региона' if 'region' in warps else 'Две неудачные пробы WARP · Tor доступен')
        self.next[domain]=now+(30 if success else 180)

    def reset(self,domain):
        for table in (self.entries,self.good,self.next):
            table.pop(domain,None)


def run_checks(domain,ports,cancel):
    # Two independently failed rounds on every healthy WARP, then Tor.
    with ThreadPoolExecutor(2) as pool:
        evidence=[]
        for i in range(2):
            if cancel.is_set():
                return [],None
            result=list(pool.map(lambda p:probe(domain,p),[ports[k] for k in SLOTS if k in ports]))
            if not result or 'ok' in result or 'unknown' in result:
                return result,None
            evidence.extend(result)
            if not i and cancel.wait(2):
                return [],None
        return evidence,probe(domain,ports['Tor'])


@contextmanager
def monitor(cfg,data,control,results,network,queue):
    cancel=threading.Event()
    policy=Policy()
    ports={l['name']:l['port'] for l in data['listeners']}
    last=None
    retries={}
    last_retry=()
    message=''
    work=None
    def loop():
        nonlocal last,message,work,last_retry
        with ThreadPoolExecutor(1) as pool:
            while not cancel.wait(.5):
                now=int(time.time())
                if network.is_set():
                    network.clear()
                    policy.next.clear()
                    policy.good.clear()
                    retries.clear()
                for d,item in list(policy.entries.items()):
                    if now>=item['until']:
                        policy.reset(d)
                request=STATE/'request.json'
                if request.exists():
                    action=load('request.json',{})
                    request.unlink(missing_ok=True)
                    d=action.get('domain','')
                    if action.get('reset_all'):
                        for name in list(policy.entries):
                            policy.reset(name)
                        retries.clear()
                        queue.clear()
                        work=None
                    elif action.get('reset'):
                        policy.reset(d)
                        retries.pop(d,None)
                        queue.pop(d,None)
                        if work and work[0]==d:
                            work=None
                        message='Исключение сброшено'
                    elif zone(d,cfg):
                        message='Для этой зоны выход сменится при ошибке прямого подключения.'
                    elif allowed(d,cfg):
                        queue[d]=True
                        message='Проверяется…'
                    else:
                        message='Проверьте домен, приоритет правил и разрешение на пробы'
                restore=STATE/'restore-exceptions.json'
                if restore.exists() and all(load()[key]==cfg[key] for key in ('rules','imports','zones','overrides','fallback')):
                    previous=load(restore.name,{})
                    restore.unlink(missing_ok=True)
                    for name,item in previous.get('entries',{}).items():
                        if allowed(name,cfg) and now<item.get('until',0)<=now+1800:
                            policy.entries[name]=item
                            policy.next[name]=now+30
                    for name,item in previous.get('retries',{}).items():
                        if zone(name,cfg) and now<item.get('until',0)<=now+900:
                            retries[name]=item
                for d in list(retries):
                    if retries[d]['until']<=now:
                        retries.pop(d)
                for d in list(queue):
                    if zone(d,cfg):
                        queue.pop(d,None)
                        if len(retries)>=128:
                            retries.pop(next(iter(retries)))
                        retries[d]=dict(at=now,until=now+900,reason='Ошибка прямого соединения')
                if tuple(retries)!=last_retry:
                    save(STATE/'retry.txt','DOMAIN,unused.invalid\n'+''.join('DOMAIN,'+d+'\n' for d in retries))
                    try:
                        control('/providers/rules/Retry','')
                        last_retry=tuple(retries)
                    except OSError:
                        message='Mihomo не обновил правила'
                healthy={k:p for k,p in ports.items() if results.get((k,'tcp'),{}).get('ok')}
                if work and work[1].done():
                    d,job,previous=work
                    work=None
                    try:
                        warps,tor=job.result()
                    except OSError:
                        warps,tor=[],None
                    if previous==healthy and warps:
                        policy.observe(d,warps,tor,now)
                        message='Выбран Tor' if d in policy.entries else 'Нет оснований менять путь'
                    else:
                        message='Изменилось состояние выходов'
                if len(policy.next)>128:
                    for key in list(policy.next):
                        if key not in policy.entries:
                            policy.reset(key)
                if not work and not cancel.is_set() and (queue or policy.entries):
                    due=[d for d in policy.entries if policy.next.get(d,0)<=now]
                    if queue or due:
                        d=next(iter(queue)) if queue else due[0]
                        queue.pop(d,None)
                        if 'Tor' in healthy and len(healthy)>1 and allowed(d,load()):
                            work=d,pool.submit(run_checks,d,healthy,cancel),healthy
                        else:
                            message='Нужны проверенные Tor и WARP'
                            policy.next[d]=now+30
                current=tuple(policy.entries)
                if current!=last:
                    save(STATE/'adaptive.txt','DOMAIN,unused.invalid\n'+''.join('DOMAIN,'+d+'\n' for d in current))
                    try:
                        control('/providers/rules/Adaptive','')
                        last=current
                    except OSError:
                        message='Mihomo не обновил правила'
                state=dict(entries=policy.entries,retries=retries,message=message)
                if state!=load('exceptions.json',{}):
                    save(STATE/'exceptions.json',state)
    thread=threading.Thread(target=loop,daemon=True)
    thread.start()
    try:
        yield
    finally:
        cancel.set()
        thread.join()
        (STATE/'exceptions.json').unlink(missing_ok=True)
        (STATE/'request.json').unlink(missing_ok=True)
        save(STATE/'retry.txt','DOMAIN,unused.invalid\n')
        save(STATE/'adaptive.txt','DOMAIN,unused.invalid\n')
