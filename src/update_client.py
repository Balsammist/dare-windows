"""Unauthenticated Windows x64 release checks. No GitHub credentials in the client."""
import base64
import hashlib
import json
import re
import shutil
import http.client
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urljoin
from pathlib import Path

from update_signature import verify

VERSION = '0.7.0-beta.10'
REPO = 'https://api.github.com/repositories/1517067364'
WEB = 'https://github.com/Balsammist/dare-windows'
LIMITED = (403, 429)
ZIP = 'Dare-Portable-x64.zip'
MANIFEST = 'Dare-Windows-x64.json'
ROOT = Path(__file__).resolve().parent


COMMIT = (ROOT/'COMMIT').read_text('ascii').strip() if (ROOT/'COMMIT').is_file() else ''


class PendingBuild(Exception):
    pass


def version(value):
    match = re.fullmatch(r'v?(\d{1,8})\.(\d{1,8})\.(\d{1,8})(?:-(alpha|beta|rc)\.(\d{1,8}))?',value)
    if not match:
        raise ValueError('version')
    return (*map(int,match.groups()[:3]),('alpha','beta','rc',None).index(match[4]),int(match[5] or 0))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


def request(url,port=None,offset=0,binary=False):
    # Reapply the same proxy on each permitted redirect, including signed CDN URLs.
    for _ in range(6):
        parsed=urlsplit(url)
        if (parsed.scheme!='https' or parsed.username or parsed.port not in (None,443)
                or parsed.hostname not in {'api.github.com','github.com','release-assets.githubusercontent.com',
                                            'objects.githubusercontent.com','raw.githubusercontent.com'}):
            raise ValueError('origin')
        req=urllib.request.Request(url,headers={
            'User-Agent':'Dare-Windows/'+VERSION,
            'Accept':'application/octet-stream' if binary else (
                'application/vnd.github+json' if parsed.hostname=='api.github.com' else '*/*')})
        if offset:
            req.add_header('Range',f'bytes={offset}-')
        handlers=[NoRedirect()]
        if port:
            req.add_unredirected_header('Host',req.host)
            req.set_proxy(f'127.0.0.1:{int(port)}','http')
            handlers.append(urllib.request.ProxyHandler({}))
        try:
            return urllib.request.build_opener(*handlers).open(req,timeout=25)
        except urllib.error.HTTPError as error:
            if error.code not in (301,302,303,307,308) or not error.headers.get('Location'):
                raise
            url=urljoin(url,error.headers['Location'])
            error.close()
    raise ValueError('redirect')


def read(url,port,limit,binary=False):
    with request(url,port,binary=binary) as response:
        raw=response.read(limit+1)
        if len(raw)>limit or response.status!=200:
            raise ValueError('metadata')
        return raw


def decode(raw):
    envelope=json.loads(raw)
    payload=base64.b64decode(envelope['payload'],validate=True)
    verify(payload,base64.b64decode(envelope['signature'],validate=True))
    info=json.loads(payload)
    version(info['version'])
    if info['platform']!='windows-x64' or info['name']!=ZIP:
        raise ValueError('platform')
    for key in ('size','playerSize'):
        if type(info[key])!=int or not 0<info[key]<=512*1024**2:
            raise ValueError('size')
    for key in ('sha256','player'):
        if not re.fullmatch('[0-9a-f]{64}',info[key]):
            raise ValueError('digest')
    return info


def asset_url(asset):
    return f"{REPO}/releases/assets/{int(asset['id'])}"


def select(releases,preview,current):
    choices=[]
    for release in releases:
        try:
            number=version(release['tag_name'])
            if release['draft'] or (not preview and (release['prerelease'] or number[3]!=3)):
                continue
            assets={a['name']:a for a in release['assets'] if a['state']=='uploaded'}
            if number>version(current) and ZIP in assets:
                choices.append((number,release,assets))
        except (KeyError,TypeError,ValueError):
            continue
    return max(choices,key=lambda entry:entry[0],default=None)


def web_asset(tag, name):
    version(tag)
    return f'{WEB}/releases/download/{tag}/{name}'


def web_head(port):
    # Git's ref advertisement is independent of the anonymous REST quota.
    raw=read(WEB+'.git/info/refs?service=git-upload-pack',port,2*1024**2)
    refs=re.findall(rb'(?m)^[0-9a-f]{4}([0-9a-f]{40}) refs/heads/dev$',raw)
    if len(refs)!=1:
        raise ValueError('dev ref')
    return refs[0].decode('ascii')


def preview_tag(port,current):
    from xml.etree import ElementTree
    raw=read(WEB+'/releases.atom',port,2*1024**2)
    if b'<!DOCTYPE' in raw:
        raise ValueError('feed')
    try:
        feed=ElementTree.fromstring(raw)
    except ElementTree.ParseError as error:
        raise ValueError('feed') from error
    ns='{http://www.w3.org/2005/Atom}'
    entries=feed.findall(ns+'entry')
    prefix='tag:github.com,2008:Repository/'+REPO.rsplit('/',1)[1]+'/'
    if not entries or any(not e.findtext(ns+'id','').startswith(prefix) for e in entries):
        raise ValueError('repository')
    candidates=[]
    for entry in entries:
        tag=entry.findtext(ns+'id')[len(prefix):]
        try:
            number=version(tag)
        except ValueError:
            continue
        if number[3]!=3 and number>version(current):
            candidates.append((number,tag))
    return max(candidates)[1] if candidates else None


def web_check(port,preview,current,head):
    if preview:
        head=head or web_head(port)
        if head==COMMIT:
            return None
        tag=preview_tag(port,current)
        if not tag:
            raise PendingBuild(head[:8])
        url=web_asset(tag,MANIFEST)
    else:
        url=WEB+'/releases/latest/download/'+MANIFEST
    try:
        signed=read(url,port,4096,True)
    except urllib.error.HTTPError as error:
        # GitHub redirects latest/download to the actual stable tag even when
        # that historical release predates signed updates. Never infer an
        # available update or suppress a missing newer manifest from a URL.
        if not preview and error.code==404:
            match=re.fullmatch(re.escape(WEB+'/releases/download/')+
                               r'(v\d{1,8}\.\d{1,8}\.\d{1,8})/'+re.escape(MANIFEST),error.url or '')
            if match and version(match[1])<=version(current):
                error.close()
                return None
        raise
    info=decode(signed)
    number=version(info['version'])
    if preview:
        if number!=version(tag):
            raise ValueError('release')
        if info.get('commit')!=head:
            raise PendingBuild(head[:8])
    else:
        if number[3]!=3:
            raise ValueError('channel')
        tag='v'+info['version'].removeprefix('v')
    if number<=version(current):
        return None
    return offer(info,signed,web_asset(tag,ZIP),WEB+'/releases/tag/'+tag,
                 'Резервная проверка через GitHub Releases. Подпись проверена.')


def check(port,preview,current=VERSION):
    head=None
    try:
        if preview:
            head=json.loads(read(REPO+'/git/ref/heads/dev',port,65536))['object']['sha']
            if not re.fullmatch('[0-9a-f]{40}',head):
                raise ValueError('commit')
            if head==COMMIT:
                return None
        releases=json.loads(read(REPO+'/releases?per_page=30',port,4*1024**2))
    except urllib.error.HTTPError as error:
        if error.code not in LIMITED:
            raise
        error.close()
        return web_check(port,preview,current,head)

    if not isinstance(releases,list):
        raise ValueError('releases')
    if preview:
        releases=[r for r in releases if r.get('prerelease')]
    chosen=select(releases,preview,current)
    if not chosen:
        if preview:
            raise PendingBuild(head[:8])
        return None
    number,release,assets=chosen
    notes=release.get('body') or ''
    marker=re.search(r'<!-- dare-update-v1:([A-Za-z0-9+/=]{1,5464}) -->',notes)
    if marker:
        signed=base64.b64decode(marker[1],validate=True)
        notes=notes.replace(marker[0],'').strip()
    else:
        try:
            signed=read(asset_url(assets[MANIFEST]),port,4096,True)
        except urllib.error.HTTPError as error:
            if error.code not in LIMITED:
                raise
            error.close()
            signed=read(web_asset(release['tag_name'],MANIFEST),port,4096,True)
    info=decode(signed)
    if preview and info.get('commit')!=head:
        raise PendingBuild(head[:8])
    asset=assets[ZIP]
    if (version(info['version'])!=number or asset['size']!=info['size']
            or asset['digest']!='sha256:'+info['sha256']):
        raise ValueError('release')
    return offer(info,signed,asset_url(asset),release.get('html_url',''),notes,
                 web_asset(release['tag_name'],ZIP))


def offer(info,signed,url,html_url,notes,alternate=None):
    # Derive the repository name from the numeric GitHub repository, not the installed slug.
    module_url=''
    if 'playerPath' in info:
        path=info['playerPath']
        if not re.fullmatch(r'windows/x64/[a-zA-Z0-9._-]+',path) or '..' in path:
            raise ValueError('module path')
        origin=re.match(r'https://github.com/([\w.-]+/[\w.-]+)/releases/',html_url)
        if not origin:
            raise ValueError('repository')
        module_url='https://raw.githubusercontent.com/'+origin[1]+'/modules-windows/'+path
    return dict(info,modulesUrl=module_url,url=url,alternate=alternate,notes=notes[:2400],
                signed=signed,playerChanged=(ROOT/'player').exists() and
                json.loads((ROOT/'modules.json').read_text('utf8'))['player']['hash']!=info['player'])


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def download(info,directory,port,report,cancel):
    directory.mkdir(exist_ok=True)
    path=directory/(info['sha256']+'.part')
    if (directory.is_symlink() or directory.is_junction() or path.is_symlink() or
            path.is_junction() or (path.exists() and path.stat().st_nlink!=1)):
        raise ValueError('cache')
    size=info['size']
    if path.exists() and path.stat().st_size>size:
        path.unlink()
    offset=path.stat().st_size if path.exists() else 0
    if shutil.disk_usage(directory).free < size-offset:
        raise OSError('space')
    url=info['url']
    for attempt in range(4):
        if cancel.is_set():
            raise InterruptedError
        if offset==size:
            break
        try:
            try:
                response=request(url,port,offset,True)
            except urllib.error.HTTPError as error:
                if error.code not in LIMITED or not info.get('alternate') or url==info['alternate']:
                    raise
                error.close()
                if cancel.is_set():
                    raise InterruptedError
                url=info['alternate']
                response=request(url,port,offset,True)
            with response:
                if response.status==200:
                    offset=0
                elif response.status!=206 or response.headers.get('Content-Range')!=f'bytes {offset}-{size-1}/{size}':
                    raise ValueError('range')
                with path.open('r+b' if path.exists() else 'xb') as f:
                    f.seek(offset)
                    f.truncate()
                    previous=-1
                    while offset<size:
                        if cancel.is_set():
                            raise InterruptedError
                        chunk=response.read(min(131072,size-offset))
                        if not chunk:
                            raise OSError('incomplete')
                        f.write(chunk)
                        offset+=len(chunk)
                        percent=offset*100//size
                        if previous!=percent:
                            previous=percent
                            report(percent)
        except InterruptedError:
            raise
        except (OSError,http.client.HTTPException) as error:
            if attempt==3 or (isinstance(error,urllib.error.HTTPError) and error.code<500):
                raise
            if isinstance(error,urllib.error.HTTPError):
                error.close()
            if cancel.wait(2**attempt):
                raise InterruptedError
            offset=path.stat().st_size if path.exists() else 0
    if digest(path)!=info['sha256']:
        path.unlink()
        raise ValueError('digest')
    return path

