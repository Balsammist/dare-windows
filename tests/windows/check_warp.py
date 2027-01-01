"""Run with packaged python -B and a fresh LOCALAPPDATA under TEMP. No network."""
import base64, os, time
import quick_app as q
import actions as a
from unittest.mock import patch
assert q.STATE.is_relative_to(os.environ['TEMP']) and not q.STATE.exists()
q.STATE.mkdir(parents=True,exist_ok=True)
q.save(q.STATE/'settings.json',dict(q.load(),tor=False,zones=False))
folder=q.STATE/'devices'
folder.mkdir(exist_ok=True)
(folder/'last-attempt').touch()
def expect(msg='',**kw):
    try:a.create_device('Primary',True,**kw)
    except a.Problem as exc:
        assert msg in str(exc),str(exc)
    else:raise AssertionError()
for error in ('curl exit 28','curl exit 6','curl exit 35','HTTP 429'):
    with patch('register_warp.new_device',side_effect=RuntimeError('WARP POST failed with '+error)) as new:
        expect('Не удалось создать профиль WARP напрямую')
        assert new.call_count==1
key=base64.b64encode(bytes(32))
with patch('register_warp.new_device',return_value=(key,{'id':'fixture','token':'fake','config':{}})) as new, patch('register_warp.request',side_effect=RuntimeError('curl exit 28')):
    expect('Повторите активацию')
    assert a.pending_activation()
    expect('Повторите активацию',resume=True)
    assert new.call_count==1
data={'warp_enabled':True,'config':{'interface':{'addresses':{'v4':'192.0.2.2','v6':'2001:db8::2'}},'peers':[{'public_key':base64.b64encode(bytes([1])*32).decode()}],'client_id':'AQID'}}
with patch('register_warp.request',return_value=data),patch('actions.accept',return_value=True):
    assert a.create_device('Primary',True,resume=True)
    assert not a.pending_activation()
with patch('register_warp.new_device',side_effect=RuntimeError('curl exit 28')) as new:
    expect('через 60 мин')
    assert not new.called
    candidate=next(folder.glob('*/candidate.conf'))
    os.utime(candidate,(time.time()-3610,)*2)
    expect('Не удалось создать профиль WARP напрямую')
    assert new.called
print('WARP POST timeout DNS TLS 429, PATCH resume, 60 min after save and expiry OK')


# An explicitly selected Tor route must not retry directly, even on an old device.
with patch('register_warp.new_device') as new, patch('register_warp.request') as request:
    expect('Подключите Tor', via_tor=True, fresh=True)
    new.assert_not_called()
    request.assert_not_called()

# A failed activation offers a retry. Explicit fresh registration is a separate operation.
with patch('register_warp.new_device',return_value=(key,{'id':'pending','token':'fake','config':{}})), patch('register_warp.request',side_effect=RuntimeError('curl exit 28')):
    expect('Повторите активацию',fresh=True)
    assert a.pending_activation() and not a.pending_candidate()
with patch('register_warp.new_device',return_value=(key,{'id':'fresh','token':'fake','config':{}})) as new, patch('register_warp.request',return_value=data) as request, patch('actions.accept',return_value=True):
    assert a.create_device('Primary',True,fresh=True)
    assert new.call_count == 1 and request.call_args.args[1].endswith('/fresh')
    assert not a.pending_activation() and a.pending_candidate()
print('Fresh registration, pending activation and no direct fallback OK')
