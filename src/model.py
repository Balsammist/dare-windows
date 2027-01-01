"""Private settings and strict WireGuard import. Never accept an arbitrary Mihomo tree."""
import base64
import hashlib
from contextlib import contextmanager
import configparser
import ipaddress
import json
import os
from pathlib import Path
import re
import tempfile

from domains import domain_key, TARGETS, ZONES
from countries import FACTORY, tor_options
from routing import compile_rules, validate_routes

ROOT = Path(__file__).resolve().parent
STATE = Path(os.getenv('XDG_STATE_HOME') or Path.home()/'.local/state')/'dare'
if os.name == 'nt':
    DEFAULT_CLOSE = 'tray'
    from win_platform import STATE, file_lock, protect, reveal, replace_state
else:
    DEFAULT_CLOSE = 'ask'
    import fcntl

    def file_lock(stream, blocking=True, offset=None):
        if offset is not None:
            import struct
            lock=struct.pack('hhqqi4x',fcntl.F_WRLCK,os.SEEK_SET,offset,1,0)
            fcntl.fcntl(stream,fcntl.F_OFD_SETLK,lock)
        else:
            fcntl.flock(stream,fcntl.LOCK_EX if blocking else fcntl.LOCK_EX|fcntl.LOCK_NB)


def read_state(path):
    if os.name == 'nt':
        # A concurrent rename can briefly deny an open on the destination.
        # Only retry the read, never suppress decryption or validation errors.
        import time
        for delay in (.005, .01, .02, .04, .08):
            try:
                data = path.read_bytes()
                break
            except PermissionError as exc:
                if exc.winerror not in (5, 32, 33):
                    raise
                time.sleep(delay)
        else:
            data = path.read_bytes()
        data = reveal(path, data)
    else:
        data = path.read_bytes()
    return data.decode('utf-8')


DEFAULT = dict(tor_port=None, warp_port=None, tun=False, zones=True, pool_size=4, registration_port=None,
               tor_listener=os.name!='nt', warp_listener=os.name!='nt',
               tor=True, warp=False, port=24180, mode='smart', rules={}, profiles={},
               history=False, probes=False, tray=True, close_action=DEFAULT_CLOSE, bridges=[], disabled=[], automatic=[], country='ru')
DEFAULT.update(FACTORY, upstream=None, removed=[], bridge_revision=0, bridge_transport='auto', schema=5, udp_unconfirmed=[], imports={}, disabled_rules=[], overrides={}, fallback='AUTO',
               login=False, login_hidden=False, login_connect=False)
SLOTS = ('Primary', 'Backup')
MODES = ('smart', 'manual', 'direct', 'snowflake', 'obfs4', 'meek') + (('webtunnel',) if os.name=='nt' else ())


def save(path, obj):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    raw = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    data=raw.encode('utf-8')
    if os.name=='nt':
        data=protect(path,data)
    temp=None
    try:
        with tempfile.NamedTemporaryFile('wb', dir=path.parent, delete=False) as out:
            temp=out.name
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if os.name=='nt':
            replace_state(temp,path)
        else:
            os.replace(temp,path)
        temp=None
    finally:
        if temp is not None:
            Path(temp).unlink(missing_ok=True)


def load(name='settings.json', default=None):
    path = STATE/name
    if path.exists():
        data = json.loads(read_state(path))
        if name not in ('settings.json','working.json','previous.json'):
            return data
        cfg = {**DEFAULT, **data}
        # Legacy profiles without exit preferences used unrestricted Tor.
        if 'exit_nodes' not in data:
            cfg['exit_nodes'] = []
        # Preserve explicitly configured ports from older Windows profiles.
        for channel in ('tor', 'warp'):
            if channel+'_listener' not in data and data.get(channel+'_port') is not None:
                cfg[channel+'_listener'] = True
        if cfg['close_action'] not in (DEFAULT_CLOSE,'tray','quit'):
            cfg['close_action']=DEFAULT_CLOSE
        if 'automatic' not in data:
            # 0.2 kept Moat and confirmed recovery bridges outside the manual list.
            auto = cfg.pop('fetched', []) + load('verified-bridges.json', [])
            cfg['automatic'] = list(dict.fromkeys(v for v in auto if v not in cfg['bridges']))
            cfg['bridges'] = list(dict.fromkeys(cfg['bridges'] + auto))
            if cfg['mode'] in ('manual','fetched'):
                cfg['mode'] = 'smart'
        return cfg
    return json.loads(json.dumps(DEFAULT if default is None else default))


@contextmanager
def settings_lock():
    with (STATE/'settings.lock').open('a') as lock:
        file_lock(lock)
        yield


def migrate(legacy_login=False):
    with settings_lock():
        path=STATE/'settings.json'
        if not path.exists():
            return
        raw=read_state(path)
        version=json.loads(raw).get('schema',0)
        if version>=5:
            return
        cfg=load()
        if legacy_login:
            cfg.update(login=True, login_hidden=True, login_connect=True)
        validate(cfg)
        backup=STATE/'settings.pre-050.json'
        if not backup.exists():
            save(backup,raw)
        save(path,cfg)


def bridge_id(line):
    """Key by Tor identity across endpoint/transport parameter changes."""
    fields = line.split()
    identity = next((v.upper() for v in fields if re.fullmatch('[a-fA-F0-9]{40}', v)), None)
    if not identity:
        identity = next(v for v in fields if ':' in v)
    return hashlib.sha256(identity.encode()).hexdigest()


def bridge_changes(cfg, lines, automatic=False, replace=False):
    previous = {bridge_id(v): v for v in cfg['bridges']}
    removed = set(cfg.get('removed', ()))
    disabled = {bridge_id(v) for v in cfg['disabled']}
    origins = {bridge_id(v) for v in cfg['automatic']}
    current = {} if replace else previous.copy()
    for line in lines:
        key = bridge_id(line)
        if automatic:
            if key in removed or key in current:
                continue
            origins.add(key)
        else:
            removed.discard(key)
        current[key] = line
    removed.update(previous.keys() - current.keys())
    rows = list(current.values())
    if sum(len(v.encode())+1 for v in rows)>131072:
        raise ValueError('bridge-size')
    return dict(bridges=rows, automatic=[v for k,v in current.items() if k in origins],
                disabled=[v for k,v in current.items() if k in disabled], removed=sorted(removed))


def number(value, low, high):
    n = int(value)
    if not low <= n <= high:
        raise ValueError
    return n


def import_wg(text):
    """Extract one WireGuard peer only. Never import sing-box routes or services."""
    from urllib.parse import unquote, urlsplit
    if len(text) > 65536:
        raise ValueError
    text = text.strip()
    if text.startswith('{'):
        endpoints = json.loads(text)['endpoints']
        endpoint, = [item for item in endpoints if item['type'] == 'wireguard']
        peer, = endpoint['peers']
        host, port = peer['address'], peer['port']
        addresses = endpoint['address']
        options = endpoint.get('amnezia_wg', {})
        keep = peer.get('persistent_keepalive_interval', 25)
        if peer.get('pre_shared_key'):
            raise ValueError
    elif text.startswith('wg://'):
        url = urlsplit(text)
        if url.username is not None or url.path not in ('', '/'):
            raise ValueError
        host, port = url.hostname, url.port
        endpoint = peer = {}
        for part in url.query.split('&'):
            key, sep, value = part.partition('=')
            if not sep or key in peer:
                raise ValueError
            # Throne leaves literal '+' in base64 keys.
            peer[key] = unquote(value, errors='strict')
        addresses = peer['local_address'].split('-')
        keep = peer.get('persistent_keepalive_interval', 25)
        enabled = peer.get('enable_amnezia', 'false')
        if enabled not in ('true', 'false'):
            raise ValueError
        options = {k:v for k,v in peer.items() if re.fullmatch('j(c|min|max)|s[1-4]|[hi][1-5]', k)}
        if set(peer) - options.keys() - {'private_key','public_key','mtu','local_address',
                                         'enable_amnezia','persistent_keepalive_interval','reserved'}:
            raise ValueError
        if enabled == 'false':
            options = {}
    else:
        return text + '\n'
    host = ipaddress.ip_address(host)
    server = f'[{host}]' if host.version == 6 else str(host)
    local = {'PrivateKey':endpoint['private_key'], 'Address':', '.join(addresses),
             'MTU':endpoint.get('mtu', 1280)}
    for k,v in options.items():
        if not re.fullmatch('j(c|min|max)|s[1-4]|[hi][1-5]', k):
            raise ValueError
        local[k] = v
    remote = {'PublicKey':peer['public_key'], 'Endpoint':f'{server}:{port}',
              'PersistentKeepalive':keep, 'AllowedIPs':'0.0.0.0/0, ::/0'}
    if peer.get('reserved'):
        value = peer['reserved']
        remote['Reserved'] = ','.join(map(str,value)) if isinstance(value,list) else value
    lines = []
    for section, fields in [('Interface',local), ('Peer',remote)]:
        lines.append(f'[{section}]')
        for key, value in fields.items():
            if type(value) not in (str,int) or not str(value).isprintable():
                raise ValueError
            lines.append(f'{key} = {value}')
    return '\n'.join(lines) + '\n'


def wg(text, name):
    if len(text) > 65536 or name not in SLOTS:
        raise ValueError
    ini = configparser.ConfigParser(interpolation=None, delimiters=('=',))
    ini.read_string(re.sub(r'(?im)^# Reserved =', 'Reserved =',text))
    if set(ini.sections()) != {'Interface', 'Peer'} or ini.defaults():
        raise ValueError
    local, peer = ini['Interface'], ini['Peer']
    host, port = peer['endpoint'].rsplit(':', 1)
    addresses = [ipaddress.ip_interface(a.strip()).ip for a in local['address'].split(',')]
    for key in (local['privatekey'], peer['publickey']):
        if len(base64.b64decode(key, validate=True)) != 32:
            raise ValueError
    node = {'type': 'wireguard', 'name': name, 'server': str(ipaddress.ip_address(host.strip('[]'))),
            'port': number(port, 1, 65535), 'ip': str(next(a for a in addresses if a.version == 4)),
            'private-key': local['privatekey'], 'public-key': peer['publickey'],
            'mtu': number(local.get('mtu', 1280), 1280, 9000), 'udp': True,
            'persistent-keepalive': number(peer.get('persistentkeepalive', 25), 0, 65535),
            'remote-dns-resolve': True, 'dns': ['https://1.1.1.1/dns-query']}
    for addr in addresses:
        if addr.version == 6:
            node['ipv6'] = str(addr)
    extra = {}
    for key, value in local.items():
        if re.fullmatch('j(c|min|max)|s[1-4]', key):
            extra[key] = number(value, 0, 65535)
        elif re.fullmatch('[hi][1-5]', key):
            extra[key] = value
        elif key not in ('privatekey', 'address', 'dns', 'mtu', 'reserved'):
            raise ValueError
    if extra:
        node['amnezia-wg-option'] = extra
    reserved = peer.get('reserved', local.get('reserved'))
    if reserved:
        node['reserved'] = [number(v, 0, 255) for v in reserved.split(',')]
        if len(node['reserved']) != 3:
            raise ValueError
    if set(peer) - {'endpoint','publickey','persistentkeepalive','allowedips','reserved'}:
        raise ValueError
    return node


PORT_MIN, PORT_MAX, BASE_MAX = 1024, 65535, 65525
INTERNAL_PORTS = 5


def ports(cfg):
    base = cfg['port']
    return (base, cfg.get('tor_port') or base+INTERNAL_PORTS+1, cfg.get('warp_port') or base+INTERNAL_PORTS+2)


def tor_proxy_port(cfg):
    # Internal clients can use Tor's own SOCKS socket without a mixed listener.
    return ports(cfg)[1] if cfg['tor_listener'] else cfg['port']+1


def port_errors(values, enabled, upstream):
    errors = ["", "", ""]
    base = values[0]
    for i, value in enumerate(values):
        if not enabled[i]:
            continue
        top = PORT_MAX if i else BASE_MAX
        if type(value) != int or not PORT_MIN <= value <= top:
            errors[i] = f"Введите число от {PORT_MIN} до {top}"
        elif value == upstream:
            errors[i] = "Порт занят прокси для получения мостов"
        elif any(enabled[j] and values[j] == value for j in range(i)):
            errors[i] = "Этот номер уже указан выше"
        elif i and type(base) == int and base < value <= base + INTERNAL_PORTS:
            errors[i] = f"Порты {base+1}–{base+INTERNAL_PORTS} нужны Dare"
    if not errors[0] and upstream and base < upstream <= base + INTERNAL_PORTS:
        errors[0] = f"Порт {upstream} нужен для получения мостов"
    return errors


def validate(cfg):
    if any(type(cfg[k]) != bool for k in ('tor_listener','warp_listener')):
        raise ValueError('ports')
    upstream = cfg.get('upstream')
    if upstream is not None:
        upstream = number(upstream, 1, PORT_MAX)
    enabled = [True, cfg['tor_listener'], cfg['warp_listener']]
    if any(port_errors(ports(cfg), enabled, upstream)) or any(
            type(v) != int or not PORT_MIN <= v <= PORT_MAX for v in ports(cfg)):
        raise ValueError('ports')
    number(cfg['pool_size'],1,4)
    tor_options(cfg, verify_geo=cfg['tor'])
    validate_routes(cfg)
    if cfg.get('registration_port') is not None:
        number(cfg['registration_port'],1,65535)
    if cfg.get('bridge_transport','auto') not in ('auto','webtunnel','obfs4'):
        raise ValueError('transport')
    if cfg['mode'] not in MODES or not re.fullmatch('[a-z]{2}', cfg['country']):
        raise ValueError
    keys = [wg(raw, slot)['private-key'] for slot, raw in cfg['profiles'].items()]
    if len(keys) != len(set(keys)):
        raise ValueError('duplicate-key')
    if cfg['tor'] and cfg['mode']=='manual' and not set(cfg['bridges']).difference(cfg['disabled']):
        raise ValueError('no-bridges')
    for domain, target in cfg['rules'].items():
        if target not in (*TARGETS,"AUTO") or domain_key(domain)!=domain:
            raise ValueError


def profile(cfg, secret):
    validate(cfg)
    base = cfg['port']
    nodes = [wg(cfg['profiles'][s], s) for s in SLOTS if cfg['warp'] and s in cfg['profiles']]
    warps = [node['name'] for node in nodes]
    if cfg['tor']:
        nodes.append(dict(name='Tor', type='socks5', server='127.0.0.1', port=base+1, udp=False))
    names = [node['name'] for node in nodes]
    listeners, rules = [], []
    for i, name in enumerate(names):
        listeners.append(dict(name=name, type='mixed', listen='127.0.0.1', port=base+2+i, udp=True))
        rules.append(f'IN-NAME,{name},{name}')
    _, tor_port, warp_port = ports(cfg)
    for name, port, dest in [('TorPort',tor_port,'Onion'),('WarpPort',warp_port,'WarpOnly')]:
        if not (cfg['tor'] and cfg['tor_listener'] if name=='TorPort' else warps and cfg['warp_listener']):
            continue
        listeners.append(dict(name=name,type='mixed',listen='127.0.0.1',port=port,udp=True))
        udp = 'UDP' if name=='WarpPort' else 'REJECT'
        if name=='WarpPort':
            rules.append('AND,((IN-NAME,WarpPort),(DOMAIN-SUFFIX,onion)),REJECT')
        rules.extend([f'AND,((IN-NAME,{name}),(NETWORK,udp)),{udp}', f'IN-NAME,{name},{dest}'])
    rules.extend(compile_rules(cfg))
    groups = []
    for group, paths in [('Onion', ['Tor'] if cfg['tor'] else []), ('UDP', warps), ('VideoUDP', warps),
                         ('WarpOnly', warps), ('Web', names), ('YouTube', names),
                         ('Telegram', names), ('Telegram Native', names), ('Discord', names)]:
        groups.append({'type': 'select', 'name': group, 'proxies': ['REJECT', *paths],
                       'disable-udp': group not in ('UDP','VideoUDP')})
    return {'mixed-port': base, 'bind-address': '127.0.0.1', 'allow-lan': False,
            'mode':'rule', 'log-level':'info' if cfg['history'] or cfg['probes'] else 'warning' if cfg['zones'] else 'silent', 'ipv6':True, 'find-process-mode':'off',
            'external-controller': f'127.0.0.1:{base+5}', 'secret': secret,
            'profile':{'store-selected':False}, 'proxies':nodes, 'proxy-groups':groups,
            'rule-providers':{'Retry':dict(type='file',behavior='classical',format='text',path='./retry.txt'),
                              'Adaptive':dict(type='file',behavior='classical',format='text',path='./adaptive.txt')},
            'listeners':listeners, 'rules':rules}
