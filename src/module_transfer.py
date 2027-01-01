"""Streaming downloads. A transfer pinned to Dare never falls back to a direct connection."""
import http.client
import threading
import socket
import urllib.request
from urllib.parse import urlsplit

REPOSITORY = "Balsammist/dare-windows"
RELEASE = f"https://raw.githubusercontent.com/{REPOSITORY}/modules-windows/windows/x64/0.6.0-1"
CHUNK = 16 * 1048576


class Gate:
    def __init__(self):
        self.stream=None
        self.cancel = threading.Event()
        self.ready = threading.Event()
        self.ready.set()

    def is_set(self):
        self.ready.wait()
        return self.cancel.is_set()

    def close(self):
        self.cancel.set()
        self.ready.set()
        stream=self.stream
        if stream is not None:
            try:
                stream.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise OSError("Redirect blocked on pinned proxy")


def fetch(req, port):
    if port:
        if req.type != 'https':
            raise ValueError('Для загрузки через Dare нужен HTTPS')
        req.add_unredirected_header('Host', req.host)
        req.set_proxy(f'127.0.0.1:{port}', 'http')
        return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(req,timeout=25)
    return urllib.request.urlopen(req, timeout=25)


def download(url, path, length, progress, pause, port=None, *, segmented=False):
    uri = urlsplit(url)
    if uri.scheme != 'https' and not (uri.scheme == 'http' and uri.hostname == '127.0.0.1'):
        raise ValueError('Укажите HTTPS-адрес каталога пакетов')
    if path.is_symlink() or path.is_junction() or (path.exists() and path.stat().st_nlink != 1):
        raise ValueError('Проверьте папку загрузки')
    if path.exists() and path.stat().st_size > length:
        path.unlink()
    split = (segmented or url.startswith(RELEASE + '/')) and length > CHUNK
    failures = 0
    while not pause.is_set():
        offset = path.stat().st_size if path.exists() else 0
        if offset == length:
            return
        start = offset // CHUNK * CHUNK if split else 0
        end = min(length, start + CHUNK) if split else length
        part = f'{url}.{start//CHUNK+1:03}' if split else url
        local = offset - start
        req = urllib.request.Request(part, headers={'Range': f'bytes={local}-'} if local else {})
        try:
            with fetch(req, port) as response:
                if isinstance(pause,Gate):
                    pause.stream=getattr(getattr(getattr(response,'fp',None),'raw',None),'_sock',None)
                    if pause.is_set():
                        raise InterruptedError
                if response.status == 200:
                    offset = start
                elif response.status != 206 or not response.headers.get('Content-Range','').startswith(f'bytes {local}-'):
                    raise ValueError('Сервер не поддерживает докачку')
                with path.open('r+b' if path.exists() else 'xb') as out:
                    out.seek(offset)
                    out.truncate()
                    last = -1
                    while offset < end:
                        if pause.is_set():
                            raise InterruptedError
                        block = getattr(response,"read1",response.read)(min(65536, end-offset))
                        if not block:
                            raise OSError('Incomplete response')
                        if pause.is_set():
                            raise InterruptedError
                        out.write(block)
                        offset += len(block)
                        percent = offset*100//length
                        if last != percent:
                            progress(percent)
                            last = percent
            failures = 0
        except InterruptedError:
            raise
        except (OSError, http.client.HTTPException):
            failures += 1
            if failures > 4:
                raise
            if getattr(pause,'cancel',pause).wait(2**failures):
                raise InterruptedError
    raise InterruptedError

