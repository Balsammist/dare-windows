"""Offline rate-limit tests. Pass the signed Release directory built from this commit."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch
from urllib.error import HTTPError

import update_client as api

release=Path(sys.argv[1])
signed=(release/api.MANIFEST).read_bytes()
info=api.decode(signed)
tag='v'+info['version']
head=info['commit']
port=19753
old='0.7.0-beta.3'
feed=f"""<feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>tag:github.com,2008:Repository/1517067364/v9.0.0</id></entry>
<entry><id>tag:github.com,2008:Repository/1517067364/{tag}</id></entry></feed>""".encode()
refs=f'003c{head} refs/heads/dev\n0000'.encode()
item=dict(tag_name=tag,prerelease=True,draft=False,html_url=api.WEB+'/releases/tag/'+tag,
          assets=[dict(name=api.ZIP,id=1,state='uploaded',size=info['size'],digest='sha256:'+info['sha256']),
                  dict(name=api.MANIFEST,id=2,state='uploaded')])
rest=[json.dumps({'object':{'sha':head}}).encode(),json.dumps([item]).encode(),signed]


def limited(code):
    return HTTPError(api.REPO,code,'limited',{},None)


def rejected(fn,expected):
    try:
        fn()
    except expected:
        return
    raise AssertionError('unexpected success')


with patch.object(api,'COMMIT',''):
    for code in (403,429):
        for ix,extra in enumerate(([refs,feed],[feed],[])):
            with patch.object(api,'read',side_effect=rest[:ix]+[limited(code),*extra,signed]) as read:
                offer=api.check(port,True,old)
                assert offer['commit']==head
                assert read.call_args.args[0]==api.web_asset(tag,api.MANIFEST)
                assert all(c.args[1]==port for c in read.call_args_list)
    with patch.object(api,'read',side_effect=[limited(403),refs,feed,signed[:-8]]):
        rejected(lambda:api.check(port,True,old),ValueError)
    with patch.object(api,'read',side_effect=[limited(403),refs.replace(head.encode(),b'a'*40),feed,signed]):
        rejected(lambda:api.check(port,True,old),api.PendingBuild)
    with patch.object(api,'read',side_effect=[limited(429),signed]):
        rejected(lambda:api.check(port,False,old),ValueError)
    for code in (403,429):
        for target in ('v0.6.3','v0.7.0','v0.8.0'):
            missing=HTTPError(api.web_asset(target,api.MANIFEST),404,'missing',{},None)
            with patch.object(api,'read',side_effect=[limited(code),missing]) as read:
                if target=='v0.6.3':
                    assert api.check(port,False,old) is None
                else:
                    rejected(lambda:api.check(port,False,old),HTTPError)
                assert all(c.args[1]==port for c in read.call_args_list)
    with patch.object(api,'read',side_effect=[limited(403),limited(404)]):
        rejected(lambda:api.check(port,False,old),HTTPError)
    with patch.object(api,'read',side_effect=[limited(401)]) as read:
        rejected(lambda:api.check(port,True,old),HTTPError)
        assert read.call_count==1
    with patch.object(api,'read',side_effect=rest):
        offer=api.check(port,True,old)


with tempfile.TemporaryDirectory(dir=os.environ['TEMP']) as tmp:
    folder=Path(tmp)
    raw=(release/api.ZIP).read_bytes()
    offset=len(raw)-1024
    part=folder/(info['sha256']+'.part')
    part.write_bytes(raw[:offset])
    response=io.BytesIO(raw[offset:])
    response.status=206
    response.headers={'Content-Range':f'bytes {offset}-{len(raw)-1}/{len(raw)}'}
    with patch.object(api,'request',side_effect=[limited(403),response]) as request:
        path=api.download(offer,folder,port,lambda _:None,threading.Event())
        assert api.digest(path)==info['sha256']
        assert [c.args for c in request.call_args_list]==[
            (offer['url'],port,offset,True),(api.web_asset(tag,api.ZIP),port,offset,True)]
    part.unlink()
    with patch.object(api,'request',side_effect=[limited(403),limited(429)]) as request:
        rejected(lambda:api.download(offer,folder,port,print,threading.Event()),HTTPError)
        assert request.call_count==2
print('403/429 dev, feed, manifest, ZIP resume, channel, commit, invalid signature, proxy and retry bounds OK')
