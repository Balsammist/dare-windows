"""Verify native TUN process rules via a loopback listener without creating an adapter."""
import http.server
import os
from pathlib import Path
import shutil
import socket
import subprocess as sp
import tempfile
import threading
import time

from model import ROOT


class LocalSite(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'local test')

    def log_message(self, *args):
        pass


with tempfile.TemporaryDirectory(dir=os.environ['TEMP']) as tmp, \
        http.server.HTTPServer(('127.0.0.1', 0), LocalSite) as target:
    folder = Path(tmp)
    sp.run([ROOT/'DareTun.exe', 'check'], cwd=folder, check=True, timeout=10)
    rules = (folder/'check.yaml').read_text('utf8').split('rules:')[1]
    assert 'MATCH,Dare' in rules
    # A rejected default proves that only the process rules can reach the server.
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    config = (f'mixed-port: {port}\nmode: rule\nfind-process-mode: strict\n'
              'log-level: warning\nrules:' + rules.replace('MATCH,Dare', 'MATCH,REJECT'))
    (folder/'local.yaml').write_text(config, encoding='utf8')
    thread = threading.Thread(target=target.serve_forever, daemon=True)
    thread.start()
    try:
        core = sp.Popen([ROOT/'mihomo.exe', '-d', folder, '-f', folder/'local.yaml'],
                        cwd=folder, stdout=sp.DEVNULL, creationflags=sp.CREATE_NO_WINDOW)
        try:
            for _ in range(60):
                try:
                    with socket.create_connection(('127.0.0.1', port), .2):
                        break
                except OSError:
                    time.sleep(.1)
            else:
                raise TimeoutError('listener')
            for name in ('ordinary', 'ThroneCore', 'Throne', 'sing-box', 'xray', 'v2ray',
                         'qbittorrent', 'qbittorrent-nox', 'uTorrent', 'BitTorrent',
                         'transmission-qt', 'transmission-daemon', 'deluged', 'deluge',
                         'Tixati', 'BiglyBT', 'tor', 'mihomo', 'lyrebird', 'conjure-client'):
                exe = folder/(name+'.exe')
                shutil.copyfile(Path(os.environ['SystemRoot'])/'System32/curl.exe', exe)
                result = sp.run([exe, '--disable', '--noproxy', '', '-fs', '--proxy',
                                 f'http://127.0.0.1:{port}', f'http://127.0.0.1:{target.server_port}/'],
                                capture_output=True, timeout=5, creationflags=sp.CREATE_NO_WINDOW)
                if name == 'ordinary':
                    assert result.returncode == 22 and not result.stdout
                else:
                    assert result.returncode == 0 and result.stdout == b'local test', name
        finally:
            if core.poll() is None:
                core.terminate()
            core.wait(5)
    finally:
        target.shutdown()
        thread.join(3)
print('TUN process rules OK, default rejected')
