"""Validated Tor geography. The bridge distributor's country is independent."""
from functools import lru_cache
import gettext
import gzip
import hashlib
import json
from pathlib import Path
import re
import os

ROOT=Path(__file__).resolve().parent

FIELDS = dict(exit_nodes='ExitNodes', exclude_exits='ExcludeExitNodes', exclude_nodes='ExcludeNodes')
DEFAULT_EXITS = 'nl de fi se no pl us it fr es'.split()
FACTORY = dict(mode='smart', country='ru', pool_size=4, background=True, strict_nodes=False,
               geo_unknown='auto', exit_nodes=DEFAULT_EXITS.copy() if os.name=='nt' else [], exclude_exits=[], exclude_nodes=[])


def preset():
    return dict(exit_nodes=DEFAULT_EXITS.copy(),
                exclude_nodes='ru cn by kp ir sy vn cu ni ve'.split(),
                exclude_exits=[], strict_nodes=False, geo_unknown='0' if os.name=='nt' else 'auto')


@lru_cache
def names():
    if os.name=='nt':
        return json.loads((ROOT/'countries-ru.json').read_text(encoding='utf8'))
    tr = gettext.translation('iso_3166-1', languages=['ru'], fallback=True).gettext
    rows = json.loads(Path('/usr/share/iso-codes/json/iso_3166-1.json').read_text())['3166-1']
    return {r['alpha_2'].lower():tr(r['name']) for r in rows}


def parse(text):
    rows=[]
    for line in text.splitlines():
        line=line.split('#',1)[0].strip()
        line=re.sub(r'^(ExitNodes|ExcludeExitNodes|ExcludeNodes)\s+', '', line, flags=re.I)
        for token in re.split(r'[,;\s]+',line.lower()):
            if not token:
                continue
            if re.fullmatch(r'\{[a-z]{2}\}',token):
                token=token[1:3]
            if token not in names():
                raise ValueError('country-code')
            if token in rows:
                raise ValueError('duplicate-country')
            rows.append(token)
    return rows


@lru_cache(maxsize=8)
def verify_file(path,mtime,size):
    if os.name=='nt':
        required=json.loads((ROOT/'bundle/geoip.sha256.json').read_text(encoding='ascii'))
        with path.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=required.get(path.name):
                raise ValueError('geoip')
        return
    inventory,=Path('/var/lib/pacman/local').glob('tor-[0-9]*/mtree')
    with gzip.open(inventory,'rt') as db:
        entry=next(row for row in db if row.startswith('.'+str(path)+' '))
    with path.open('rb') as stream:
        if 'sha256digest='+hashlib.file_digest(stream,'sha256').hexdigest() not in entry.split():
            raise ValueError('geoip')


def tor_options(cfg, *, verify_geo=True):
    if cfg['geo_unknown'] not in ('auto','0','1') or any(type(cfg[k])!=bool for k in ('background','strict_nodes')):
        raise ValueError('country-code')
    used=set()
    lines=['StrictNodes '+str(int(cfg['strict_nodes'])), 'GeoIPExcludeUnknown '+cfg['geo_unknown']]
    for key,option in FIELDS.items():
        codes=cfg[key]
        if not isinstance(codes,list) or any(c not in names() for c in codes):
            raise ValueError('country-code')
        if len(codes)!=len(set(codes)):
            raise ValueError('duplicate-country')
        if used.intersection(codes):
            raise ValueError('country-conflict')
        used.update(codes)
        if codes:
            lines.append(option+' '+','.join('{'+c+'}' for c in codes))
    if verify_geo and (used or cfg['geo_unknown']=='1'):
        try:
            for name in ('geoip','geoip6'):
                path=(ROOT/'bundle/data' if os.name=='nt' else Path('/usr/share/tor'))/name
                st=path.stat()
                verify_file(path,st.st_mtime_ns,st.st_size)
        except (OSError,StopIteration,ValueError):
            raise ValueError('geoip') from None
    return '\n'.join(lines)+'\n'
