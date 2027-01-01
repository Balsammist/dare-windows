"""Sign a Windows update using Git for Windows OpenSSL and a local DPAPI key."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import zipfile

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root/'src'))
from win_platform import transform
from module_transfer import RELEASE

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('key',type=Path)
    parser.add_argument('release',type=Path)
    parser.add_argument('version')
    parser.add_argument('--init',action='store_true')
    parser.add_argument('--openssl',type=Path,default=Path(os.environ['ProgramFiles'])/'Git/usr/bin/openssl.exe')
    args=parser.parse_args()
    if args.key.resolve().is_relative_to(root) or args.key.resolve().is_relative_to(args.release.resolve()):
        raise ValueError('Keep the signing key outside both checkout and release directory')
    def run(*params,data=None):
        return sp.run([args.openssl,*params],input=data,capture_output=True,check=True,timeout=15).stdout
    if args.init:
        private=run('genpkey','-algorithm','ED25519','-outform','DER')
        with args.key.open('xb') as f:
            f.write(transform(private,True))
    key=transform(args.key.read_bytes(),False)
    public=run('pkey','-inform','DER','-pubout','-outform','DER',data=key)[-32:]
    pinned=root/'src/update.pub'
    if args.init:
        with pinned.open('x',encoding='ascii') as f:
            f.write(public.hex()+'\n')
    if pinned.read_text().strip()!=public.hex():
        raise ValueError('Unexpected signing identity')
    archive=args.release/'Dare-Portable-x64.zip'
    with zipfile.ZipFile(archive) as z:
        qml=z.read('Dare/runtime/quick/Main.qml').decode()
        if re.findall(r'versionLabel:"([^"]+)"',qml)!=[args.version]:
            raise ValueError('Version differs from app')
        player=json.loads(z.read('Dare/runtime/modules.json'))['player']
        if 'Dare/runtime/update.pub' in z.namelist() and z.read('Dare/runtime/update.pub').decode().strip()!=public.hex():
            raise ValueError('Wrong update key in archive')
    with archive.open('rb') as f:
        payload=dict(version=args.version, platform='windows-x64', name=archive.name,
                     size=archive.stat().st_size, sha256=hashlib.file_digest(f,'sha256').hexdigest(),
                     player=player['hash'], playerSize=player['bytes'], playerPath=RELEASE.split('/modules-windows/',1)[1])
    with zipfile.ZipFile(archive) as z:
        if 'Dare/runtime/COMMIT' in z.namelist():
            payload['commit']=z.read('Dare/runtime/COMMIT').decode('ascii').strip()
    raw=json.dumps(payload,sort_keys=True,separators=(',',':')).encode()
    from update_signature import evp, verify, c, P, S, B
    if len(key)!=48 or not key.startswith(bytes.fromhex('302e020100300506032b657004220420')):
        raise ValueError('Expected Ed25519 PKCS8 from OpenSSL')
    handle=evp('PKEY_new_raw_private_key_ex',P,P,B,B,B,S)(None,b'ED25519',None,key[-32:],32)
    ctx=evp('MD_CTX_new',P)()
    try:
        if not handle or not ctx or evp('DigestSignInit',c.c_int,P,P,P,P,P)(ctx,None,None,None,handle)!=1:
            raise ValueError('provider')
        buf=c.create_string_buffer(64)
        size=S(len(buf))
        if evp('DigestSign',c.c_int,P,P,P,B,S)(ctx,buf,c.byref(size),raw,len(raw))!=1:
            raise ValueError('sign')
        signature=buf.raw
        verify(raw,signature)
    finally:
        evp('MD_CTX_free',None,P)(ctx)
        evp('PKEY_free',None,P)(handle)
    envelope={k:base64.b64encode(v).decode() for k,v in [('payload',raw),('signature',signature)]}
    signed=json.dumps(envelope).encode('ascii')
    (args.release/'Dare-Windows-x64.json').write_bytes(signed)
    marker='<!-- dare-update-v1:'+base64.b64encode(signed).decode('ascii')+' -->'
    (args.release.parent/'update-marker.txt').write_text(marker,encoding='ascii')

if __name__=='__main__':
    main()
