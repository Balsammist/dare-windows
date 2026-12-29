"""Compare Dare's offline decision to Mihomo's actual matched TCP/UDP group."""
import os
import secrets
from pathlib import Path
import socket
import subprocess
import time
import tempfile
from model import DEFAULT, ROOT, save, profile
from routing import explain_route, preview
from probe import socks_address, socks_command

if os.name != 'nt':
    assert not Path('/proc/net/route').read_text().splitlines()[1:]
changes,_=preview(DEFAULT,'*sample.example','import','WARP','AUTO')
cfg=dict(DEFAULT,**changes,port=24830,history=True,tor=False)
cfg.update(preview(cfg,'claude.ai\n=only.example\nпример.рф\nignore.example','GeoBlock','Tor','AUTO')[0])
cfg.update(rules={'=mine.claude.ai':'WARP'},disabled_rules=['GeoBlock|ignore.example'])
for host,expected in {'api.claude.ai':'Onion','mine.claude.ai':'WarpOnly','badclaude.ai':'Web',
                      'only.example':'Onion','sub.only.example':'Web','ignore.example':'Web',
                      'пример.рф':'Onion'}.items():
    assert explain_route(cfg,host)['tcp']==expected,host
cases=['sample.example','sub.sample.example','badsample.example','protected.onion',
       'gemini.google.com','test.ru','other.example','youtube.com','api.claude.ai',
       'mine.claude.ai','badclaude.ai','only.example','sub.only.example','ignore.example',
       'пример.рф'.encode('idna').decode()]
proxy=('127.0.0.1',cfg['port'])
with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp)
    for table in ('adaptive','retry'):
        save(folder/(table+'.txt'),'DOMAIN,unused.invalid\n')
    data=profile(cfg,secrets.token_hex(32))
    # No active exits. Keep even the explicit DIRECT case on loopback.
    assert not data['proxies']
    data['hosts']={host:'127.0.0.1' for host in cases}
    if os.name=='nt':
        from worker import free_ports
        free_ports(cfg)
    save(folder/'cfg.json',data)
    with (folder/'log').open('wb') as log, subprocess.Popen(
        [ROOT/('mihomo.exe' if os.name=='nt' else 'mihomo'),'-d',folder,'-f',folder/'cfg.json'],
        creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,
        stdout=log,stderr=subprocess.STDOUT) as proc:
        try:
            for _ in range(60):
                try:
                    with socket.create_connection(proxy,timeout=.5):break
                except OSError:
                    time.sleep(.1)
            for host in cases:
                for protocol in ('tcp','udp'):
                    with socket.create_connection(proxy,timeout=1) as sock:
                        if protocol=='tcp':
                            try:
                                socks_command(sock,1,host,24880)
                                sock.sendall(b'test')
                            except (EOFError,OSError):
                                pass
                        else:
                            addr=socks_command(sock,3,'0.0.0.0',0)
                            with socket.socket(type=socket.SOCK_DGRAM) as udp:
                                udp.sendto(b'\0\0\0'+socks_address(host,24881)+b'test',addr)
                                time.sleep(.1)
            time.sleep(.5)
        finally:
            proc.terminate()
            proc.wait(timeout=5)
    lines=(folder/'log').read_text(encoding='utf8').splitlines()
    for host in cases:
        for protocol,port in [('tcp',24880),('udp',24881)]:
            group=explain_route(cfg,host)[protocol]
            evidence=[line for line in lines if ' '+host+':'+str(port)+' ' in line]
            assert any('using '+group in line or 'dial '+group in line for line in evidence),(host,protocol,group,evidence or lines[-6:])
        print('Mihomo TCP/UDP matched',host)
