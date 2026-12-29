"""Normalize domain-only lists. Never import executable rules or provider URLs."""
import ipaddress
import re
from pathlib import Path

ZONES = ('ru', 'su', 'xn--p1ai')
TARGETS = ('Tor', 'WARP', 'DIRECT')
LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')


def domain_key(value):
    value = value.strip().lower().removesuffix('.')
    if re.search(r'[/:?#@\\\s]',value):
        raise ValueError('domain')
    exact = value.startswith('=')
    wildcard = value.startswith(('*', '+.', '.'))
    if exact:
        value = value[1:]
    elif wildcard:
        value = value.removeprefix('*').removeprefix('+').removeprefix('.')
    host = value.encode('idna').decode('ascii')
    if (len(host)>253 or not all(LABEL.fullmatch(x) for x in host.split('.'))
            or not wildcard and '.' not in host or host.split('.')[-1] in ('onion','local','localhost')
            or host.split('.')[-1].isdigit()):
        raise ValueError('domain')
    return ('=' if exact else '*.' if '.' not in host else '') + host


def matches(host, rules):
    parts = host.split('.')
    return ('='+host in rules or '*.'+parts[-1] in rules or
            any('.'.join(parts[i:]) in rules for i in range(len(parts)-1)))


def read_domains(path):
    with Path(path).open('rb') as f:
        raw = f.read(4*1024*1024+1)
    if len(raw)>4*1024*1024:
        raise ValueError('size')
    keys, skipped = {}, 0
    for row in raw.decode('utf-8-sig').splitlines():
        row = row.split('#',1)[0].strip()
        if not row or row.startswith(('!', '//','[')) or row=='payload:':
            continue
        try:
            keys[parse_row(row)] = True
        except ValueError:
            skipped += 1
        if len(keys)>30000:
            raise ValueError('size')
    return list(keys), skipped


def parse_row(row):
    row = row.removeprefix('- ').strip("'\"").lower()
    if row.startswith(('domain-suffix,','domain,')):
        row = ('=' if row.startswith('domain,') else '')+row.split(',')[1]
    elif row.startswith(('domain:', 'full:')):
        row = ('=' if row.startswith('full:') else '')+row.split(':',1)[1]
    elif row.startswith('||') and row.endswith('^'):
        row = row[2:-1]
    elif ' ' in row or '\t' in row:
        fields = row.split()
        try:
            ipaddress.ip_address(fields[0])
        except ValueError:
            raise ValueError from None
        row = '='+fields[1]
    return domain_key(row)
