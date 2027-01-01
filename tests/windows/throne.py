"""Synthetic profiles only."""
import base64
import json
from model import wg, import_wg, SLOTS

key = base64.b64encode(bytes([251])*32).decode()
peer = dict(address='192.0.2.1',port=942,public_key=key)
addresses = ['192.0.2.2/32','2001:db8::1/128']
endpoint = dict(type='wireguard',private_key=key,address=addresses,peers=[peer],
                amnezia_wg=dict(i1='<b 0xab>',jc=6,h1=1))
uri = (f'wg://192.0.2.1:942?private_key={key}&public_key={key}&local_address='+
       '-'.join(addresses)+'&enable_amnezia=true&jc=6&h1=1&i1=%3Cb%200xab%3E&persistent_keepalive_interval=25')
def parse(text):
    return wg(import_wg(text),SLOTS[0])
raw = import_wg(json.dumps(dict(endpoints=[endpoint],route=dict(untrusted=True))))
assert 'untrusted' not in raw
assert parse(uri) == parse(raw) == wg(raw,SLOTS[0])
assert parse(uri)['amnezia-wg-option']['i1']=='<b 0xab>'
for bad in (uri+'&jc=1',uri+'&s1=%0A',uri.replace('942','0'),json.dumps(dict(endpoints=[endpoint]*2))):
    try: parse(bad)
    except ValueError: pass
    else: raise AssertionError('invalid import')
print('Throne OK')
