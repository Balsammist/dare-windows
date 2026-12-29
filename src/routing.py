"""Ordered domain decisions shared by the GTK inspector and Mihomo."""
import time
from configure import service_rules
from domains import TARGETS, ZONES, domain_key, parse_row

DESTS=(*TARGETS,'AUTO')
BUILTINS={'=gemini.google.com':'Tor'}
for line in service_rules(True):
    if line.startswith('DOMAIN-SUFFIX,'):
        _,name,target=line.split(',')
        if name!='onion':
            BUILTINS[name]=target
NATIVE=[r for r in service_rules(True) if r.startswith('IP-CIDR')]


def validate_routes(cfg):
    if cfg['fallback'] not in DESTS or not set(cfg['overrides'])<=BUILTINS.keys():
        raise ValueError('route')
    if any(v not in DESTS for v in cfg['overrides'].values()):
        raise ValueError('route')
    for group,rows in cfg['imports'].items():
        if not group.strip() or len(group)>80 or len(rows)>30000:
            raise ValueError('group')
        if any(domain_key(k)!=k or v not in DESTS for k,v in rows.items()):
            raise ValueError('route')


def preview(cfg,text,group,target,other):
    if len(text.encode())>4194304 or not group.strip() or target not in DESTS or other not in DESTS:
        raise ValueError('size')
    rows=dict(cfg['imports'].get(group,{}))
    stats=dict(added=0, replaced=0, duplicates=0, excluded=0, unsupported=0, protected=0)
    regex=False
    for row in text.lstrip('\ufeff').splitlines():
        row=row.strip()
        if not row or row.startswith(('#','//',';')) or row=='payload:':
            continue
        if row.startswith('['):
            regex=row.lower()!='[wildcard]'
            if regex and row.lower() not in ('[switchyomega conditions]','[regexp]'):
                stats['unsupported']+=1
            continue
        if row.startswith(('!', '@@','- ')) and not row.startswith('- '):
            stats['excluded']+=1
            continue
        try:
            if regex:
                raise ValueError
            key=parse_row(row)
        except ValueError:
            stats['unsupported']+=1
            continue
        if key in cfg['rules'] or group+'|'+key in cfg['disabled_rules']:
            stats['protected']+=1
            continue
        stats['added' if key not in rows else 'duplicates' if rows[key]==target else 'replaced']+=1
        rows[key]=target
        if len(rows)>30000:
            raise ValueError('size')
    return dict(imports={**cfg['imports'],group:rows},fallback=other),stats


def priority(row):
    key=row[0]
    return -key.removeprefix('*.').count('.'),not key.startswith('=')


def decisions(cfg):
    disabled=set(cfg['disabled_rules'])
    yield 'onion','Tor','Защита onion'
    for k,v in sorted(cfg['rules'].items(),key=priority):
        if '|'+k not in disabled:
            yield k,v,'Мои правила'
    imports=((k,v,g) for g,rows in cfg['imports'].items() for k,v in rows.items() if g+'|'+k not in disabled)
    yield from sorted(imports,key=priority)
    if cfg['zones']:
        yield '@Retry','AUTO','Повтор после ошибки'
    yield '@Adaptive','Tor','Временные'
    for k,v in sorted(BUILTINS.items(),key=priority):
        if 'builtin|'+k not in disabled:
            yield k,cfg['overrides'].get(k,v),'Встроенные'
    if cfg['zones']:
        for zone in ZONES:
            yield '*.'+zone,'DIRECT','Зоны'
    yield '*',cfg['fallback'],'Остальное'


def outputs(v):
    tcp={'Tor':'Onion','WARP':'WarpOnly','AUTO':'Web'}.get(v,v)
    udp={'Tor':'REJECT','DIRECT':'DIRECT','YouTube':'VideoUDP'}.get(v,'UDP')
    return tcp,udp


def compile_rules(cfg):
    rules=[]
    for k,v,_ in decisions(cfg):
        tcp,udp=outputs(v)
        if k=='*':
            rules.append('NETWORK,udp,'+udp)
            rules.extend(NATIVE)
            rules.append('MATCH,'+tcp)
            break
        if k.startswith('@'):
            pred='RULE-SET,'+k[1:]
            if k=='@Adaptive':
                rules.append('AND,((RULE-SET,Adaptive),(NETWORK,tcp)),Onion')
                continue
        elif k.startswith('='):
            pred='DOMAIN,'+k[1:]
        else:
            pred='DOMAIN-SUFFIX,'+k.removeprefix('*.')
        if udp!='DIRECT':
            rules.append(f'AND,(({pred}),(NETWORK,udp)),{udp}')
        rules.append(pred+','+tcp)
    return rules


def explain_route(cfg,host,info=None):
    host=host.lower().strip().rstrip('.').encode('idna').decode()
    if not host or (host!='onion' and not host.endswith('.onion') and domain_key(host)!=host):
        raise ValueError('domain')
    found={}
    for index,(k,v,source) in enumerate(decisions(cfg),1):
        suffix=k.removeprefix('*.')
        if k.startswith('@'):
            table='entries' if k=='@Adaptive' else 'retries'
            if (info or {}).get(table,{}).get(host,{}).get('until',0)<=time.time():
                continue
        elif k not in ('*','='+host) and host!=suffix and not host.endswith('.'+suffix):
            continue
        tcp,udp=outputs(v)
        if not found:
            found=dict(tcp=tcp,key=k if not k.startswith('@') else host,source=source,rank=index)
        if k!='@Adaptive':
            return dict(found,udp=udp)
