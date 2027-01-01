"""Real IPv4 proxy, native watchdog without adapter, no external connections."""
import json
import os
from pathlib import Path
import secrets
import socket
import threading
import time
from unittest.mock import patch

import quick_app as q
import worker
from probe import socks_command
from win_tun import Session

assert q.STATE.is_relative_to(Path(os.environ['TEMP'])) and not q.STATE.exists()
q.STATE.mkdir(parents=True)
cfg=dict(q.load(),tor=True,warp=False,zones=False,history=False,tun=False)
for _ in range(100):
    cfg['port']=20000+secrets.randbelow(16000)
    try:
        worker.free_ports(cfg)
        break
    except OSError:
        continue
proxy=('127.0.0.1',cfg['port'])
original=worker.profile


def profile(settings,secret):
    data=original(settings,secret)
    data['hosts']={'route.example':'127.0.0.1','steady.example':'127.0.0.1'}
    return data


def wait(state):
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        guard.tick(cfg['port'])
        if guard.state==state:
            return
        time.sleep(.1)
    raise AssertionError((guard.state,guard.code))


def reaches(host):
    try:
        with socket.create_connection(proxy,1) as peer:
            socks_command(peer,1,host,server.getsockname()[1])
            peer.sendall(b'probe')
            with server.accept()[0] as conn:
                assert conn.recv(5)==b'probe'
                conn.sendall(b'yes')
            return peer.recv(3)==b'yes'
    except (OSError,EOFError):
        return False


def stress():
    while not stop.is_set():
        try:
            with socket.create_connection(proxy,1) as sock:
                sock.sendall(b'\x05\x01\x00')
                checks.append(sock.recv(2)==b'\x05\x00')
        except OSError:
            checks.append(False)
        stop.wait(.005)


with socket.socket() as server, patch.object(worker,'profile',profile):
    server.bind(('127.0.0.1',0))
    server.listen()
    server.settimeout(.3)
    cfg['rules']={'steady.example':'DIRECT'}
    q.save(q.STATE/'settings.json',cfg)
    with worker.core(cfg,q.STATE) as (data,control,process):
        selected={'Web':'Tor','Onion':'Tor'}
        for k,v in selected.items():
            control('/proxies/'+k,v)
        guard=Session()
        assert guard.start(cfg['port'],'rehearse')
        checks=[]
        stop=threading.Event()
        thread=threading.Thread(target=stress)
        thread.start()
        try:
            wait('active')
            owner=guard.process
            for index in range(16):
                current=dict(cfg,rules={'steady.example':'DIRECT'},disabled_rules=[])
                if index%4!=3:
                    current['rules']['route.example']='WARP' if index%4==1 else 'DIRECT'
                if index%4==2:
                    current['disabled_rules']=['|route.example']
                q.save(q.STATE/'settings.json',current)
                assert worker.session_matches(cfg,current)
                assert worker.reload_rules(cfg,data,control,selected)
                assert process.poll() is None and guard.tick(cfg['port'])['state']=='active' and guard.process==owner
                assert json.loads(control('/proxies/Web'))['now']=='Tor'
                assert reaches('steady.example')
                assert reaches('route.example')==(index%4==0),index
            q.save(q.STATE/'settings.json',dict(cfg,rules={'failed.example':'DIRECT'}))
            def reject(path,body):
                if 'failed.example' in body['payload']:
                    raise ValueError('rejected')
                return control(path,body)
            assert worker.reload_rules(cfg,data,reject,selected)
            assert q.load()['rules']==cfg['rules'] and reaches('steady.example')
            assert q.load('route-error.json',{})['restored']
            assert guard.tick(cfg['port'])['state']=='active'
        finally:
            stop.set()
            thread.join(3)
            guard.stop()
            wait('off')
        assert checks and all(checks)
        print('16 rule changes, selector, unchanged guard, rollback and',len(checks),'SOCKS handshakes OK')
