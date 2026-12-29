import os, tempfile, json, time, threading
from pathlib import Path
from unittest.mock import patch
import model
from model import DEFAULT, profile, validate, save
from worker import unchanged

assert 'DOMAIN,gemini.google.com,Onion' in profile(DEFAULT,'test')['rules']
from countries import preset, parse, tor_options
from routing import explain_route, preview, compile_rules
from bridges import check_one

cfg=dict(DEFAULT,**preset())
assert cfg['country']=='ru' and not cfg['strict_nodes'] and cfg['exit_nodes'][0]=='nl'
assert parse('ExitNodes {nl},{de}\n# StrictNodes 1')==['nl','de']
assert 'ExcludeNodes {ru},{cn}' in tor_options(cfg)
for bad in (dict(exit_nodes=['de','de']),dict(exit_nodes=['xx']),dict(exclude_exits=['nl']),dict(pool_size=5)):
    try: validate(dict(cfg,**bad))
    except ValueError: pass
    else: raise AssertionError(bad)
for n in (0,1,54,61,747,30000):
    raw='\n'.join(f'*site{i}.example' for i in range(n))
    changes,stats=preview(DEFAULT,raw,'fixture','Tor','AUTO')
    assert stats['added']==n
    merged=dict(DEFAULT,**changes)
    assert preview(merged,raw,'fixture','Tor','AUTO')[1]['added']==0
    if n:
        assert explain_route(merged,f'x.site{n-1}.example')['tcp']=='Onion'
        assert explain_route(merged,'badsite0.example')['tcp']=='Web'
    assert len(compile_rules(merged))>=n
changes,stats=preview(DEFAULT,'*пример.рф\n*пример.рф\nhttps://bad.org/x\n!example.org\n/test/','a','WARP','AUTO')
assert stats['unsupported']==2 and stats['duplicates']==1 and stats['excluded']==1
cfg=dict(DEFAULT,**changes,rules={'=xn--e1afmkfd.xn--p1ai':'Tor'})
for host,tcp,udp in [('пример.рф','Onion','REJECT'),('a.пример.рф','WarpOnly','UDP'),('x.onion','Onion','REJECT'),('gemini.google.com','Onion','REJECT'),('x.gemini.google.com','Web','UDP'),('mail.ru','DIRECT','DIRECT')]:
    answer=explain_route(cfg,host)
    assert (answer['tcp'],answer['udp'])==(tcp,udp),answer
with tempfile.TemporaryDirectory() as d,patch.object(model,'STATE',Path(d)):
    path=Path(d)/'settings.json'
    save(path,{'rules':{'a.org':'Tor'}})
    before=path.read_bytes()
    model.migrate(True)
    after=path.stat().st_mtime_ns
    model.migrate(False)
    assert path.stat().st_mtime_ns==after and model.load()['login_hidden']
    if os.name=='nt':
        from win_platform import PREFIX, reveal
        assert before.startswith(PREFIX)
        assert model.read_state(Path(d)/'settings.pre-050.json')==reveal(path,before).decode('utf-8')
    else:
        assert (Path(d)/'settings.pre-050.json').read_bytes()==before
    assert unchanged(dict(model.load(),login_hidden=False))
print('0.5.0 country restrictions, IDNA, priority, Switchy 0–30000, migration OK')

if os.name!='nt':
    from tunnel_client import authorize
    from subprocess import CalledProcessError
    with patch('tunnel_client.subprocess.check_output',side_effect=[b'98765','7']),patch('tunnel_client.subprocess.run',side_effect=CalledProcessError(1,'systemctl')) as auth:
        try:
            authorize()
        except CalledProcessError:
            pass
        else:
            raise AssertionError
        auth.assert_called_once_with(['systemctl','--system','start','dare-tun@98765-7.service'],check=True,timeout=120)
    print('Simulated polkit refusal, one request only OK')
from countries import verify_file
verify_file.cache_clear()
with patch('countries.verify_file',side_effect=OSError):
    try:
        validate(dict(DEFAULT,**preset()))
    except ValueError as exc:
        assert str(exc)=='geoip'
    else:
        raise AssertionError
print('GeoIP missing with active filter rejected')
