"""Run only under Dare's user service. Expose allowlisted measurements to the UI."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
import hashlib
from pathlib import Path
import json
import os
import secrets
import ipaddress
import re
import signal
import socket
import subprocess as sp
import tempfile
import threading
import time
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener

from model import INTERNAL_PORTS, file_lock, ROOT, STATE, SLOTS, ports, tor_proxy_port, load, save, profile, validate, wg, bridge_changes, settings_lock
from probe import stun, telegram

TRACE = 'https://www.cloudflare.com/cdn-cgi/trace'
TOR_CHECK = 'https://check.torproject.org/api/ip'
STUN = ('stun.l.google.com', 19302)
SECOND_STUN = ('stun.cloudflare.com', 3478)
INTERVAL = 30
SERVICES = {
    'YouTube': ('https://www.youtube.com/generate_204', {'204'}),
    'Discord': ('https://discord.com/api/v10/gateway', {'200'}),
    'Telegram': ('https://t.me/telegram', {'200','301','302'}),
}
DC = ('149.154.167.51','149.154.167.91')
from adaptive import monitor, curl
from tunnel_client import command
from traffic import telemetry
from bridges import bootstrap_error, watch, select_pool, live_pool
from tor_rescue import Recovery, snapshot
import torlog
network = threading.Event()
stop, wake = threading.Event(), threading.Event()


def tcp(port, kind, diagnostic=None):
    url = TOR_CHECK if kind == 'Tor' else TRACE
    started = time.monotonic()
    limit='15' if os.name=='nt' and kind=='Tor' else '8'
    out = curl(['curl','-q','-fs','--max-filesize','32768','--max-time',limit,
                  '--proxy',f'socks5h://127.0.0.1:{port}','--noproxy','',url],capture_output=True)
    if diagnostic is not None:
        diagnostic['https'] = 'curl '+str(out.returncode) if out.returncode else next(
            (v.decode('ascii') for v in out.stdout.splitlines() if v in (b'warp=on',b'warp=plus',b'warp=off')),
            'warp=?')
    if out.returncode:
        return None
    if kind == 'Tor':
        if json.loads(out.stdout).get('IsTor') is not True:
            return None
    elif not {b'warp=on',b'warp=plus'}.intersection(out.stdout.splitlines()):
        return None
    return round(1000*(time.monotonic()-started))


def check_udp(port):
    reports = []
    for host,remote in (STUN,SECOND_STUN):
        try:
            stats = stun(('127.0.0.1',port),host,remote,count=3,metrics=True,timeout=1.5)
        except (OSError,EOFError,ValueError):
            stats = dict(received=0,sent=0,median=None)
        reports.append(dict(host=host,**stats))
        if stats['received']:
            break
    return dict(ok=bool(stats['received']),**stats,servers=reports)


def measure(port, kind, protocol):
    result = _measure(port, kind, protocol)
    result['at'] = int(time.time())
    result['target'] = result['servers'][-1]['host'] if protocol=='udp' and 'servers' in result else ('check.torproject.org' if kind=='Tor' else 'www.cloudflare.com')
    return result


def _measure(port, kind, protocol):
    try:
        if protocol == 'tcp':
            ms = tcp(port, kind)
            return dict(ok=ms is not None, ms=ms)
        if protocol == 'udp':
            return check_udp(port)
        if protocol in SERVICES:
            url, codes = SERVICES[protocol]
            response = curl(['curl','-q','-s','--max-time','7','--proxy',
                               f'socks5h://127.0.0.1:{port}','--noproxy','',
                               '-o',os.devnull,'-w','%{http_code}',url],capture_output=True)
            return dict(ok=not response.returncode and response.stdout.decode() in codes)
        telegram(('127.0.0.1',port), protocol, timeout=4)
        return dict(ok=True)
    except (OSError, EOFError, ValueError, AttributeError):
        return dict(ok=False)


@contextmanager
def child(args, *, events=False, cwd=None):
    if os.name=='nt' and args[0]==ROOT/'dare-tor':
        import win_tor
        with win_tor.launch(args,events) as tor:
            yield tor
        return
    if os.name=='nt':
        from win_platform import supervised
        argv=supervised(ROOT,args)
    else:
        argv=[ROOT/'supervise',str(os.getpid()),*args]
    env = None
    if os.name == 'nt':
        from win_moat import clean_env
        env = clean_env()
    proc = sp.Popen(argv, cwd=cwd, env=env, creationflags=sp.CREATE_NO_WINDOW if os.name=='nt' else 0,
                    stdout=sp.PIPE if events else sp.DEVNULL,
                    stderr=sp.DEVNULL, stdin=sp.DEVNULL)
    if events:
        reader=threading.Thread(target=torlog.consume,args=(proc.stdout,),daemon=True)
        reader.start()
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait()
        if events:
            reader.join(timeout=2)
            proc.stdout.close()


def reserved_ports(cfg):
    base,tor_port,warp_port = ports(cfg)
    reserved = list(range(base, base + INTERNAL_PORTS + 1))
    if cfg['tor'] and cfg['tor_listener']:
        reserved.append(tor_port)
    if cfg['warp'] and cfg['profiles'] and cfg['warp_listener']:
        reserved.append(warp_port)
    return reserved


def free_ports(cfg, *, exclude=()):
    with ExitStack() as stack:
        for port in reserved_ports(cfg):
            if port in exclude:
                continue
            for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
                s = stack.enter_context(socket.socket(type=kind))
                if os.name=='nt':
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                elif kind == socket.SOCK_STREAM:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind(('127.0.0.1', port))
                except OSError as exc:
                    exc.port = port
                    raise


@contextmanager
def core(cfg, directory, *, retained=False):
    # Open-file-description locks work across threads and processes on Linux.
    with ExitStack() as stack:
        for slot, raw in cfg['profiles'].items() if cfg['warp'] else ():
            key = wg(raw, slot)['private-key']
            fd = stack.enter_context((STATE/'leases').open('ab'))
            offset = int.from_bytes(hashlib.sha256(key.encode()).digest()[:7], 'big')
            file_lock(fd,blocking=False,offset=offset)
        yield stack.enter_context(_core(cfg, directory, retained=retained))


@contextmanager
def _core(cfg, directory, *, retained=False):
    free_ports(cfg, exclude=(cfg['port']+1,) if retained else ())
    data = profile(cfg, secrets.token_hex(32))
    # A file provider per key lets Mihomo replace one dead endpoint without
    # restarting the proxy, a healthy peer, or Tor. Probes keep using IN-NAME.
    if directory == STATE:
        for node in list(data['proxies']):
            if node['type'] != 'wireguard':
                continue
            slot = node['name']
            data['proxies'].remove(node)
            filename = f'warp-{slot}.json'
            save(directory/filename,{'proxies':[dict(node,name='Peer-'+slot)]})
            data.setdefault('proxy-providers',{})[slot] = {
                'type':'file','path':'./'+filename,'health-check':{'enable':False}}
            data['proxy-groups'].append({'name':slot,'type':'select','use':[slot]})
    path = directory/'routing.json'
    if cfg['tun']:
        # Avoid resolving a DIRECT target to the system tunnel's own synthetic IP.
        data['dns'] = {'enable':True,'ipv6':True,'nameserver':['https://1.1.1.1/dns-query']}
    save(directory/'retry.txt','DOMAIN,unused.invalid\n')
    save(directory/'adaptive.txt','DOMAIN,unused.invalid\n')
    save(path, data)
    client = build_opener(ProxyHandler({}))
    headers = {'Authorization': 'Bearer '+data['secret'], 'Content-Type':'application/json'}
    def control(path, value=None, stream=False):
        req = Request('http://'+data['external-controller']+path, headers=headers,
                      method='GET' if value is None else 'PUT',
                      data=None if value is None else json.dumps(value if isinstance(value,dict) else {'name':value}).encode())
        if stream:
            return client.open(req,timeout=3)
        # Loopback can reset the first idempotent request during Windows startup.
        for attempt in range(3):
            try:
                with client.open(req, timeout=8 if isinstance(value,dict) else 1) as response:
                    return response.read()
            except ConnectionResetError:
                if os.name!='nt' or attempt==2 or stop.wait(.15*(attempt+1)):
                    raise
    with ExitStack() as cleanup:
        if os.name=='nt':
            cleanup.callback(path.unlink,missing_ok=True)
            for slot in SLOTS:
                cleanup.callback((directory/f'warp-{slot}.json').unlink,missing_ok=True)
        process=cleanup.enter_context(child([ROOT/'mihomo','-d',directory,'-f',path]))
        for _ in range(60):
            if process.poll() is not None or stop.is_set():
                raise RuntimeError('core')
            try:
                control('/version')
                break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError('controller')
        yield data, control, process


def inspect_warp(raw):
    """No change to active routes until both independent checks pass."""
    cfg = load()
    cfg.update(tor=False, warp=True, tor_port=None, warp_port=None, tun=False, profiles={'Primary':raw}, rules={})
    for _ in range(20):
        cfg['port'] = 25000 + secrets.randbelow(7000)
        try:
            free_ports(cfg)
            break
        except OSError:
            continue
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        with core(cfg, Path(tmp)), ThreadPoolExecutor(2) as pool:
            port = cfg['port']+2
            def https():
                result = {}
                try:
                    ms = tcp(port,'Primary',result)
                except (OSError,ValueError):
                    ms = None
                    result['https'] = 'transport'
                return dict(result,ok=ms is not None,ms=ms)
            first = pool.submit(https)
            udp = check_udp(port)
            tcp_result = first.result()
            # Retry the failed protocol on this same peer after the first handshake.
            if not tcp_result['ok']:
                previous = tcp_result['https']
                time.sleep(.35)
                tcp_result = https()
                tcp_result['first'] = previous
            return dict(tcp=tcp_result,udp=udp)


def candidate(raw):
    return all(item['ok'] for item in inspect_warp(raw).values())


def inspect_bridge(line, cancel, timeout=100):
    started = time.monotonic()
    transport = None
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        settings=load()
        excluded=set(ports(settings))|set(range(settings['port'],settings['port']+6))
        while True:
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0))
                port=sock.getsockname()[1]
            if port not in excluded:
                break
        cfg = dict(settings, mode='manual', bridges=[line], disabled=[], automatic=[], port=port-1)
        folder = Path(tmp)
        info = {}
        with child(tor_args(cfg,folder,selected=[line])) as proc:
            while time.monotonic()-started < timeout and not cancel.wait(.2):
                progress = folder/'progress.json'
                if progress.exists():
                    info = json.loads(progress.read_text())
                    if info['percent'] >= 10 and transport is None:
                        transport = round(1000*(time.monotonic()-started))
                    if info['stage']=='verify':
                        result = measure(port,'Tor','tcp')
                        return dict(result, transport=transport, error='' if result['ok'] else 'Нет подтверждения IsTor')
                    if info['stage'] in ('retry','failed'):
                        break
                if proc.poll() is not None:
                    break
    independent = False
    if (not cancel.is_set() and info.get('stage') == 'bootstrap' and 0 < info.get('percent',0) < 10
            and not settings.get('upstream') and not settings['strict_nodes'] and not settings['exclude_nodes']
            and not settings['exit_nodes'] and not settings['exclude_exits'] and os.name=='nt'):
        independent = internet_ok()
    return dict(ok=False,transport=transport,at=int(time.time()),target='check.torproject.org',
                independent=independent,error=bootstrap_error(info, independent))


def internet_ok():
    check = curl(['curl','-qfs','--noproxy','*','--max-time','6','-o',os.devnull,'-w',
                  '%{http_code}','https://www.gstatic.com/generate_204'],capture_output=True)
    return not check.returncode and check.stdout == b'204'



def discover():
    # Provider hostname and port from the registration metadata. No account API writes.
    if not internet_ok():
        raise RuntimeError('internet')
    return warp_endpoints()


def warp_endpoints():
    ips = sorted({r[4][0] for r in socket.getaddrinfo('engage.cloudflareclient.com', None, socket.AF_INET)})
    return [(ip,port) for port in (2408,942,1701) for ip in ips[:2] if ipaddress.ip_address(ip).is_global]


def renew(cfg, failed, control, data, pool):
    try:
        endpoints = discover()
    except (RuntimeError, OSError, ValueError, sp.TimeoutExpired):
        return 'internet'
    current = {name:wg(raw,name) for name,raw in cfg['profiles'].items()}
    tried = False
    for name in failed:
        previous = current[name]
        choices = [ep for ep in endpoints if ep != (previous['server'],previous['port'])]
        if not choices:
            continue
        # Prefer independent addresses but allow an endpoint that works for
        # the other key if that is the provider's only alternative.
        other = {v['server'] for k,v in current.items() if k!=name}
        separate = [ep for ep in choices if ep[0] not in other]
        choices = separate or choices
        tried = True
        listener = next(row['port'] for row in data['listeners'] if row['name']==name)
        original = cfg['profiles'][name]
        def switch(raw):
            node = wg(raw,name)
            save(STATE/f'warp-{name}.json',{'proxies':[dict(node,name='Peer-'+name)]})
            control('/providers/proxies/'+name,'')
        # One candidate per profile per five-minute interval.
        host, port = choices[int(time.time()//300)%len(choices)]
        if stop.is_set() or not unchanged(cfg):
            return 'cancelled'
        raw = re.sub(r'(?im)^\s*endpoint\s*=.*$',f'Endpoint = {host}:{port}',original)
        accepted = False
        try:
            switch(raw)
            # Provider updates and the first handshake can overlap a probe.
            # Require one complete round after warm-up before saving anything.
            for attempt in range(2):
                if attempt and (stop.wait(1) or not unchanged(cfg)):
                    return 'cancelled'
                checks = [pool.submit(measure,listener,name,p) for p in ('tcp','udp')]
                tcp,udp = [job.result() for job in checks]
                if tcp['ok'] and udp['ok'] and udp['received']==udp['sent']:
                    break
            else:
                continue
            if not stop.is_set():
                with settings_lock():
                    current_settings = load()
                    # Windows can refresh bridges while a WARP probe is running.
                    # Leave those changes for the Tor loop to notice on its next pass.
                    if not session_matches(cfg, current_settings):
                        return 'cancelled'
                    save(STATE/'before-recovery.json',current_settings)
                    profiles = {**cfg['profiles'],name:raw}
                    save(STATE/'settings.json',dict(current_settings,profiles=profiles))
                    cfg['profiles'] = profiles
                    accepted = True
                wake.set()
                return 'verified'
        finally:
            if not accepted:
                switch(original)
    return 'traffic' if tried else 'no-new-address'


def observe(results, streaks, key, result):
    results[key] = result
    path, protocol = key
    streaks[key] = streaks.get(key,0)+1 if result['ok'] else 0
    if protocol == 'tcp':
        streaks[path,'down'] = 0 if result['ok'] else streaks.get((path,'down'),0)+1
    if protocol == 'udp':
        clean = result['ok'] and result['received'] == result['sent']
        for metric, condition in [('clean',clean),('loss',not clean)]:
            streaks[path,metric] = streaks.get((path,metric),0)+1 if condition else 0
        if streaks[path,'loss'] >= 2 or not result['ok']:
            streaks[path,'degraded'] = True
        elif streaks[path,'clean'] >= 2:
            streaks[path,'degraded'] = False


def routes(data, results, previous, streaks):
    def ok(p,kind):
        return results.get((p,kind),{}).get('ok',False)

    def rank(p):
        # A successful service probe outranks a failed one, including over Tor.
        if name == 'Telegram Native':
            return (-sum(ok(p,dc) for dc in DC),)
        if name == 'UDP':
            return (bool(streaks.get((p,'degraded'))),)
        if name in SERVICES:
            loss = name == 'YouTube' and bool(streaks.get((p,'degraded')))
            return (not ok(p,name), loss)
        return ()

    def stable(p):
        checks = [kind]
        if name in SERVICES:
            checks.append(name)
        if name in ('YouTube','UDP') and p in SLOTS and (p,'udp') in results:
            checks.append('clean')
        if name == 'Telegram Native':
            checks.extend(dc for dc in DC if ok(p,dc))
        return all(streaks.get((p,k),0)>=2 for k in checks)

    selected = {}
    for group in data['proxy-groups']:
        name = group['name']
        if name in SLOTS or name=='VideoUDP':
            continue
        kind = 'udp' if name == 'UDP' else 'tcp'
        paths = [p for p in group['proxies'][1:] if ok(p,kind)]
        paths.sort(key=rank)
        old = previous.get(name)
        choice = paths[0] if paths else 'REJECT'
        # Leave an unhealthy path immediately. Require two good rounds to
        # promote a preferred path while the current one still works.
        if old in paths and rank(old)==rank(choice) and not stable(choice):
            choice = old
        selected[name] = choice
    # Avoid sending QUIC to a different exit from the HTTPS video session.
    # A client can retry over TCP when no healthy datagram route is available.
    video = selected.get('YouTube')
    if any(g['name']=='VideoUDP' for g in data['proxy-groups']):
        selected['VideoUDP'] = video if (video in SLOTS and ok(video,'udp') and
                                         not streaks.get((video,'degraded'))) else 'REJECT'
    return selected


_history_lock = threading.Lock()
_history_generation = 0


def clear_history():
    global _history_generation
    with _history_lock:
        (STATE/'history.json').unlink(missing_ok=True)
        _history_generation += 1


def history(status, manual=False, only=None, generation=None):
    with _history_lock:
        if generation is not None and generation != _history_generation:
            return  # This measurement started before the user cleared the history.
        _append_history(status, manual, only)


def _append_history(status, manual, only):
    now = int(time.time())
    rows = load('history.json', [])
    values = {k:v['ok'] for k,v in status.get('tests',{}).items()}
    if not manual:
        cfg=load()
        for slot in SLOTS:
            if not cfg['warp']:
                values.update({slot+'.tcp':'off',slot+'.udp':'off'})
        if not cfg['tor']:
            values['Tor.tcp']='off'
    if only:
        values = {k:v for k,v in values.items() if k=='Proxy' or k.startswith(only+'.')}
    point = [now, now, 'off' if manual else 'on', values, status.get('routes',{})]
    if rows and 0 <= now-rows[-1][1] <= 100 and rows[-1][2:] == point[2:]:
        rows[-1][1] = now
    else:
        rows.append(point)
    save(STATE/'history.json', [r for r in rows[-4096:] if r[1] >= now-86400])


def tor_args(cfg, folder=STATE/'tor', selected=None, attempt=0):
    folder.mkdir(mode=0o700, exist_ok=True)
    from countries import tor_options
    save(folder/'geography',tor_options(cfg))
    enabled = select_pool(cfg) if selected is None else selected
    (folder/'guards.json').unlink(missing_ok=True)
    (folder/'progress.json').unlink(missing_ok=True)
    save(folder/'bridges', 'manual\n'+'\n'.join(enabled)+'\n')
    # Incoming Moat batches are staged here by the backend, never a second pool.
    save(folder/'bridges-auto','automatic\n')
    blocked = ''.join(hashlib.sha256(v.encode()).hexdigest()+'=true\n' for v in cfg['disabled'])
    save(folder/'disabled-bridges.ini','[fetched]\n'+blocked)
    args=[ROOT/'dare-tor','--headless','--state',folder,'--port',str(cfg['port']+1),
            '--mode',cfg['mode'],'--country',cfg['country']]
    if os.name=='nt':
        if cfg.get('upstream'):
            args.extend(['--upstream',str(cfg['upstream'])])
        args.extend(['--pool-size',str(cfg['pool_size']),'--attempt',str(attempt)])
    return args


def sync_bridges(cfg):
    if cfg['mode'] != 'smart':
        return
    try:
        batch = (STATE/'tor/bridges-auto').read_text().splitlines()[1:]
    except FileNotFoundError:
        return
    if not set(batch).difference(cfg['bridges']):
        return
    with settings_lock():
        if load()!=cfg:
            return
        try:
            cfg.update(bridge_changes(cfg, batch, automatic=True))
        except ValueError:
            return
        save(STATE/'settings.json',cfg)


BRIDGE_FIELDS = ('bridges','removed','automatic','disabled','bridge_revision','country','bridge_transport')


def confirm_udp(cfg, slots):
    confirmed=set(cfg.get('udp_unconfirmed',())) & set(slots)
    if not confirmed:
        return
    with settings_lock():
        latest=load()
        if latest['profiles'] != cfg['profiles']:
            return
        pending=[s for s in latest['udp_unconfirmed'] if s not in confirmed]
        if latest['udp_unconfirmed']!=pending:
            save(STATE/'settings.json',dict(latest,udp_unconfirmed=pending))
        cfg['udp_unconfirmed']=pending


def unchanged(cfg):
    return session_matches(cfg, load())


ROUTE_FIELDS = ('rules','overrides','disabled_rules','imports','fallback','zones')


def route_values(cfg):
    return {key:cfg[key] for key in ROUTE_FIELDS}


def reload_rules(cfg, data, control, selected):
    """Reload the exact provider-based profile, keeping listeners and selections alive."""
    if os.name != 'nt':
        return False
    current = load()
    if not session_matches(cfg,current) or route_values(current)==route_values(cfg):
        return False
    # A config reload resets each selector to its first entry. Do not change
    # data's ordering, which also defines priority for the health monitor.
    groups = []
    for group in data['proxy-groups']:
        path = selected.get(group['name'])
        choices = group.get('proxies',[])
        if path in choices:
            group = dict(group, proxies=[path]+[p for p in choices if p!=path])
        groups.append(group)

    def push(rules, level):
        payload = dict(data, rules=rules)
        payload['log-level'] = level
        payload['proxy-groups'] = groups
        control('/configs?force=false', {'payload':json.dumps(payload)})

    sent = False
    try:
        updated = profile(current,data['secret'])
        rules = updated['rules']
        sent = True
        push(rules,updated['log-level'])
    except Exception as error:
        # The controller parses before applying. A lost reply may instead
        # indicate a completed change, so restore the known-good payload.
        restored = True
        if sent:
            try:
                push(data['rules'],data['log-level'])
            except Exception:
                restored = False
        if restored:
            with settings_lock():
                latest = load()
                if route_values(latest)==route_values(current):
                    save(STATE/'settings.json',dict(latest,**route_values(cfg)))
        save(STATE/'route-error.json',dict(restored=restored,
             reason='timeout' if isinstance(error,TimeoutError) else 'controller' if sent else 'validation'))
        return restored
    cfg.update(route_values(current))
    data['rules'] = rules
    data['log-level'] = updated['log-level']
    return True


def session_matches(cfg, current):
    ignored = ('tray','close_action','login','login_hidden','login_connect')
    if os.name=='nt':
        ignored += BRIDGE_FIELDS + ROUTE_FIELDS + ('tun',)
        if not cfg['profiles'] and not current['profiles']:
            ignored += ('warp',)
    return all(cfg.get(k)==current.get(k) for k in cfg.keys() | current.keys() if k not in ignored)


class TorLease:
    # Owned by one runner. Only a WARP change may reuse this exact Tor child.
    def __init__(self):
        self.stack = ExitStack()
        self.process = None

    def matches(self, cfg):
        return (self.process is not None and self.process.poll() is None
                and all(self.settings.get(k) == cfg.get(k)
                        for k in self.settings.keys() | cfg.keys()
                        if k not in ('profiles', 'warp')))

    def close(self):
        self.process = None
        self.stack.close()


def session(cfg, lease=None):
    validate(cfg)
    if not (cfg['tor'] or (cfg['warp'] and cfg['profiles'])):
        raise RuntimeError('empty')
    with ExitStack() as stack:
        reuse = lease is not None and lease.matches(cfg)
        if not reuse:
            if lease is not None:
                lease.close()
            (STATE/'tor/progress.json').unlink(missing_ok=True)
        (STATE/'request.json').unlink(missing_ok=True)
        router = core(cfg, STATE, retained=True) if reuse else core(cfg, STATE)
        data, control, process = stack.enter_context(router)
        tor_stack = stack.enter_context(lease.stack if reuse else ExitStack())
        builtin_attempt=0
        active_builtin=None
        confirmed_builtin=False
        if os.name=='nt' and cfg['mode']=='smart':
            from win_tor import preferred_batch
            builtin_attempt=preferred_batch(cfg['pool_size'])
        def launch():
            nonlocal builtin_attempt,active_builtin,confirmed_builtin
            active_builtin=None
            confirmed_builtin=False
            if os.name=='nt' and cfg['mode'] in ('manual','webtunnel') and not recovery.selected:
                save(STATE/'tor/progress.json',dict(stage='waiting',percent=0))
                return None
            recovery.announce()
            args=tor_args(cfg,selected=recovery.selected,attempt=builtin_attempt)
            if os.name=='nt' and cfg['mode']=='smart' and not recovery.selected:
                active_builtin=builtin_attempt
                builtin_attempt+=1
            tor_stack.callback(torlog.event,'closed')
            return tor_stack.enter_context(child(args,events=True))
        if cfg['tor']:
            if reuse:
                tor, recovery = lease.process, lease.recovery
                recovery.cfg = cfg
                builtin_attempt, active_builtin, confirmed_builtin = lease.batches
                lease.process = None
            else:
                recovery=Recovery(cfg,time.monotonic())
                tor=launch()
        else:
            tor=None
        if os.name=='nt' and cfg['tor']:
            from win_moat import supply
            stack.enter_context(supply())
        if cfg['tor'] and (cfg['background'] or os.name=='nt') and cfg['mode'] in ('manual','smart','webtunnel'):
            stack.enter_context(watch(cfg,inspect_bridge))
        tor_retry, tor_delay = 0, 3
        pool = stack.enter_context(ThreadPoolExecutor(24))
        old, streaks, results = {}, {}, {}
        requests = {}
        stack.enter_context(monitor(cfg,data,control,results,network,requests))
        stack.enter_context(telemetry(cfg,control,requests))
        tun_error = False
        renewal = load('renewal.json',{})
        misses = 0
        observed_at = time.monotonic()
        wall_at = time.time()
        connected_before = False
        while not stop.is_set() and unchanged(cfg):
            wake.clear()
            reload_rules(cfg,data,control,old)
            if process.poll() is not None:
                raise RuntimeError('component')
            if cfg['tor']:
                sync_bridges(cfg)
                if os.name=='nt':
                    current = load()
                    changed = any(current[k]!=cfg[k] for k in BRIDGE_FIELDS)
                    if changed:
                        cfg.update({k:current[k] for k in BRIDGE_FIELDS})
                    valid = set(cfg['bridges']).difference(cfg['disabled'])
                    removed = set(recovery.selected).difference(valid)
                    if changed and not recovery.selected and tor:
                        from model import bridge_id
                        blocked = set(cfg['removed']) | {bridge_id(v) for v in cfg['disabled']}
                        removed = blocked.intersection(bridge_id(v) for v in live_pool())
                    # Switch only an unhealthy bootstrap or an explicitly removed active bridge.
                    fresh = (not recovery.selected and recovery.enabled and not recovery.online
                             and (not recovery.tried or cfg['mode']!='smart')
                             and snapshot('tor/progress.json').get('percent',0)<10 and recovery.candidates())
                    if removed or fresh:
                        tor_stack.close()
                        recovery = Recovery(cfg,time.monotonic())
                        tor = launch()
                        tor_delay = 3
                if tor and tor.poll() is not None:
                    tor_stack.close()
                    tor = None
                    # A process crash says nothing about the reachability of the
                    # bridges that just carried traffic. Give those one retry.
                    if confirmed_builtin:
                        builtin_attempt=active_builtin
                    recovery.exited(time.monotonic())
                    torlog.event('restart',tor_delay)
                    tor_retry = time.time()+tor_delay
                    tor_delay = min(60,tor_delay*2)
                    save(STATE/'tor/progress.json',dict(stage='retry',retry=int(tor_retry)))
                if tor is None and time.time()>=tor_retry and not (
                        os.name=='nt' and cfg['mode'] in ('manual','webtunnel') and not recovery.selected):
                    recovery.reset(time.monotonic())
                    tor=launch()
            history_generation = _history_generation
            pending = {}
            request = STATE/'check-profile'
            slot = None
            try:
                slot = request.read_text()
                request.unlink(missing_ok=True)
            except FileNotFoundError:
                pass
            if not old or slot not in SLOTS or (slot,'tcp') not in results:
                slot = None
            save(STATE/'status.json',dict(load('status.json',{}), checking=slot or True))
            for listener in data['listeners']:
                path = listener['name']
                if path not in (*SLOTS,'Tor') or slot and slot!=path:
                    continue
                if path == 'Tor':
                    tor_listener = listener['port']
                for proto in ['tcp', *DC, *SERVICES] + ([] if path == 'Tor' else ['udp']):
                    pending[path,proto] = pool.submit(measure, listener['port'], path, proto)
            # One fresh IsTor retry for a previously healthy process. Keep
            # the previous selection until this round finishes as usual.
            retry_tor = os.name=='nt' and tor and recovery.online and not slot
            while pending and not stop.is_set():
                if wake.is_set():
                    # A second edit arriving during PUT must remain signalled.
                    wake.clear()
                    if not reload_rules(cfg,data,control,old):
                        wake.set()
                for key, job in list(pending.items()):
                    if job.done():
                        result = job.result()
                        if retry_tor and key==('Tor','tcp') and not result['ok'] and tor.poll() is None:
                            retry_tor = False
                            pending[key] = pool.submit(measure, tor_listener, *key)
                            continue
                        observe(results,streaks,key,result)
                        del pending[key]
                if pending:
                    stop.wait(.12)
                    continue
                chosen = routes(data, results, old, streaks)
                for group, path in chosen.items():
                    if old.get(group) != path:
                        control('/proxies/'+quote(group,safe=''), path)
                old = chosen
            if stop.is_set():
                break
            web = old['Web']
            proxy = measure(cfg['port'],web,'tcp') if web != 'REJECT' else dict(ok=False,at=int(time.time()),target='Нет выхода')
            if os.name=='nt' and web=='Tor' and not proxy['ok'] and results['Tor','tcp']['ok'] and not stop.is_set():
                # Confirm an isolated failure of the mixed port independently.
                proxy = measure(cfg['port'],web,'tcp')
            tests = {p+'.'+k:v for (p,k),v in results.items() if k in ('udp','tcp')}
            tests['Proxy'] = proxy
            if cfg.get('udp_unconfirmed'):
                try:
                    confirm_udp(cfg,[p for p in SLOTS if tests.get(p+'.udp',{}).get('ok')])
                except (OSError, ValueError):
                    pass  # Optional status metadata must never bring down a live tunnel.
            if tor and not slot:
                sync_bridges(cfg)
                ready = tests['Tor.tcp']['ok']
                if ready:
                    tor_delay = 3
                    if active_builtin is not None and not confirmed_builtin and proxy['ok']:
                        from win_tor import remember_batch
                        confirmed_builtin=True
                        remember_batch(cfg['pool_size'],active_builtin)
                progress=snapshot('tor/progress.json')
                now=time.monotonic()
                replacement=recovery.update(ready,streaks.get(('Tor','down'),0),
                                            progress,now,live_pool() if ready else (),
                                            traffic=any(results['Tor',s]['ok'] for s in SERVICES))
                if replacement is not None and unchanged(cfg) and not stop.is_set():
                    tor_stack.close()
                    tor=launch()
            failed = [p for p in SLOTS if cfg['warp'] and p in cfg['profiles']
                      and streaks.get((p,'down'),0)>=2 and streaks.get((p,'loss'),0)>=2
                      and not tests[p+'.tcp']['ok'] and not tests[p+'.udp']['ok']
                      and not ipaddress.ip_address(wg(cfg['profiles'][p],p)['server']).is_loopback]
            tun_active=False
            if cfg['tun'] and proxy['ok']:
                tun_active=command(cfg['port'],process.pid)
                tun_error=not tun_active
            status = dict(tun='active' if tun_active else 'error' if tun_error else 'waiting' if cfg['tun'] else 'off',
                          services={p+'.'+k:v['ok'] for (p,k),v in results.items() if k in SERVICES},
                          renewal=renewal.get('result') if failed else None,phase='online' if proxy['ok'] else 'recovering', tests=tests,
                          routes=old, degraded=[p for p in SLOTS if streaks.get((p,'degraded'))], checked=int(time.time()), port=cfg['port'], tor_port=tor_proxy_port(cfg),
                          missing=cfg['warp'] and not cfg['profiles'])
            save(STATE/'status.json',status)
            history(status,only=slot,generation=history_generation)
            if os.name == 'nt' and cfg['tor']:
                from bridges import observe_interval
                tick, wall = time.monotonic(), time.time()
                elapsed = tick - observed_at
                connected = proxy['ok'] or any(t.get('ok') for t in tests.values())
                if not connected and not cfg['upstream'] and cfg['bridges']:
                    connected = internet_ok()
                if connected and connected_before and abs(wall-wall_at-elapsed)<3:
                    observe_interval(elapsed)
                observed_at, wall_at, connected_before = tick, wall, connected
            if failed and time.time() >= renewal.get('next',0):
                renewal = dict(result='checking',next=int(time.time())+300)
                save(STATE/'renewal.json',renewal)
                save(STATE/'status.json',dict(status,renewal='checking'))
                renewal['result'] = renew(cfg,failed,control,data,pool)
                save(STATE/'renewal.json',renewal)
                continue
            if proxy['ok']:
                misses = 0
                if load('working.json',{}) != cfg and all(v['ok'] for v in tests.values()):
                    if (STATE/'working.json').exists():
                        save(STATE/'previous.json',load('working.json'))
                    save(STATE/'working.json',cfg)
            else:
                misses += 1
                if misses >= 5 and not cfg['tor']:
                    raise RuntimeError('stalled')
            deadline = time.monotonic() + (INTERVAL if proxy['ok'] else min(INTERVAL, 2**min(misses,5)))
            if any(streaks.get((p,'down')) == 1 or streaks.get((p,'loss')) == 1 or streaks.get((p,'clean')) == 1
                             or not results.get((p,'YouTube'),{'ok':True})['ok'] for p in SLOTS):
                deadline = min(deadline,time.monotonic()+6)
            if cfg['tun'] and not tun_active:
                deadline = min(deadline,time.monotonic()+2)
            if cfg['tor'] and not tests['Tor.tcp']['ok']:
                deadline = min(deadline,time.monotonic()+3)
            while time.monotonic() < deadline and not stop.is_set() and unchanged(cfg):
                if process.poll() is not None or (tor and tor.poll() is not None):
                    break
                if wake.wait(.4):
                    wake.clear()
                    if not reload_rules(cfg,data,control,old):
                        break

        if tor and lease is not None and not stop.is_set() and tor.poll() is None:
            lease.settings = cfg
            lease.process, lease.recovery = tor, recovery
            lease.batches = builtin_attempt, active_builtin, confirmed_builtin
            lease.stack = tor_stack.pop_all()


def main():
    os.umask(0o077)
    def terminate(*args):
        stop.set()
        wake.set()
    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    signal.signal(signal.SIGUSR1, lambda *_:wake.set())
    signal.signal(signal.SIGUSR2, lambda *_:(network.set(),wake.set()))
    run_sessions()


def run_sessions():
    lease = TorLease() if os.name == 'nt' else None
    try:
        _run_sessions(lease)
    finally:
        if lease is not None:
            lease.close()


def _run_sessions(lease):
    pause = 1
    cfg = {}
    while not stop.is_set():
        try:
            save(STATE/'status.json',dict(phase='starting'))
            cfg = load()
            if os.name == 'nt':
                # The Windows guard is session-only and never activated by a restored profile.
                cfg['tun'] = False
            if not cfg['tun'] and Path('/sys/class/net/dare0').exists():
                command(0)
            session(cfg, lease)
            if cfg.get('tun') and not stop.is_set() and not load()['tun']:
                command(0)
            pause = 1
        except Exception as error:
            if lease is not None:
                lease.close()
            code = str(error) if type(error) is RuntimeError else 'config'
            # free_ports annotates only bind() failures. An exclusive or reserved
            # Windows port can also yield WSAEACCES instead of WSAEADDRINUSE.
            if isinstance(error, OSError) and (getattr(error,'port',None) is not None
                    or error.errno == 98 or getattr(error,'winerror',None)==10048):
                code = 'port'
            if code not in ('port','empty','core','controller','stalled','component'):
                code = 'config'
            save(STATE/'status.json',dict(phase='error', error=code, blocked_port=getattr(error,'port',None), retry=int(time.time())+pause))
            wake.wait(pause)
            wake.clear()
            pause = min(30, pause*2)
    if cfg.get('tun'):
        command(0)
    if not (STATE/'connected').exists():
        history({},manual=True)


if __name__ == '__main__':
    main()
