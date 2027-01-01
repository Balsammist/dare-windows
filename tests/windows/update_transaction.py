"""Offline release validation and rollback tests. Pass a signed Release directory."""
from pathlib import Path
import hashlib
import json
import os
import sys
import tempfile
import threading
from unittest.mock import patch
import zipfile
import update_client as client
import apply_update as apply

release=Path(sys.argv[1])
raw=(release/client.MANIFEST).read_bytes()
info=client.decode(raw)
assert client.digest(release/client.ZIP)==info['sha256']
def reject(fn):
    try:fn()
    except (ValueError,OSError):return
    raise AssertionError('expected failure')

bad=json.loads(raw)
bad['signature']=('a' if bad['signature'][0]!='a' else 'b')+bad['signature'][1:]
reject(lambda:client.decode(json.dumps(bad)))
assert client.version('v0.6.10')>client.version('0.6.2')>client.version('0.6.2-rc.9')
def entry(tag,preview=False):
    return dict(tag_name=tag,prerelease=preview,draft=False,assets=[dict(name=client.ZIP,state='uploaded')])
items=[entry('v0.6.1-beta.1',True),entry('v0.6.0'),entry('nightly',True)]
assert client.select(items,False,'0.5.0')[1]['tag_name']=='v0.6.0'
assert client.select(items,True,'0.5.0')[1]['prerelease']
assert not client.select(items,True,'0.6.1')
reject(lambda:client.request('https://example.invalid/fake',12345))
with tempfile.TemporaryDirectory(dir=os.environ['TEMP']) as tmp:
    root=Path(tmp)
    with patch('update_client.shutil.disk_usage',return_value=type('Usage',(),{'free':0})):
        reject(lambda:client.download(info,root,None,print,threading.Event()))
    wrong=root/'bad.zip'
    wrong.write_bytes(b'bad')
    reject(lambda:apply.unpack(wrong,info,root/'bad'))
    with zipfile.ZipFile(wrong,'w') as z:z.writestr('Dare/runtime/../escape',b'x')
    reject(lambda:apply.unpack(wrong,dict(info,sha256=client.digest(wrong)),root/'bad'))
    assert not (root/'bad/escape').exists()
    for mode in ('portable','installed'):
        app=root/mode
        stage=root/(mode+'stage')
        for base,value in ((app,'old'),(stage,'new')):
            base.mkdir()
            for name in apply.FILES:
                if name=='runtime':
                    (base/name).mkdir()
                    (base/name/'core').write_text(value)
                else:(base/name).write_text(value)
        marker=app/('portable.flag' if mode=='portable' else 'Uninstall.exe')
        marker.write_text('keep')
        (app/'Data').mkdir()
        (app/'Data/profile').write_text('profile')
        def broken():raise OSError('failed boot')
        reject(lambda:apply.swap(app,stage,root/(mode+'rollback'),broken))
        assert (app/'runtime/core').read_text()=='old'
        with patch('apply_update.move',side_effect=PermissionError('locked')):
            reject(lambda:apply.swap(app,stage,root/(mode+'locked'),lambda:None))
        assert (app/'Dare.exe').read_text()=='old'
        apply.swap(app,stage,root/(mode+'backup'),lambda:None)
        assert (app/'runtime/core').read_text()=='new'
        assert marker.read_text()=='keep' and (app/'Data/profile').read_text()=='profile'
print('Signature, downgrade, channels, disk, traversal, locked file, both layouts and rollback OK')


marker=release.parent/'update-marker.txt'
if marker.exists():
    body='Release notes\n'+marker.read_text('ascii')
    item=entry('v'+info['version'],True)
    item.update(body=body,html_url='https://github.com/owner/project/releases/tag/v'+info['version'])
    item['assets'][0].update(size=info['size'],digest='sha256:'+info['sha256'],id=10)
    with patch('update_client.read',side_effect=[json.dumps({'object':{'sha':info['commit']}}),json.dumps([item])]) as get:
        with patch.object(client,'COMMIT',''):
            found=client.check(12345,True,'0.6.1-beta.1')
        assert get.call_count==2 and found['notes']=='Release notes' and found['signed']==raw
    with tempfile.TemporaryDirectory(dir=os.environ['TEMP']) as tmp:
        apply.unpack(release/client.ZIP,info,Path(tmp)/'new')
    print('Inline manifest, signed ZIP extraction and runtime/VERSION OK')
