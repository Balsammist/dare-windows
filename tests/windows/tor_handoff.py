"""Real Tor and Mihomo, local-only Tor upstream and no external probes."""
from contextlib import nullcontext
import base64
import os
from pathlib import Path
import secrets
import socket
import time
from unittest.mock import patch

import worker
import win_moat
from model import STATE, load, save, import_wg

assert STATE.is_relative_to(Path(os.environ['TEMP'])) and not STATE.exists()
with socket.socket() as sink:
    sink.bind(('127.0.0.1', 0))
    sink.listen()
    cfg = dict(load(), mode='direct', tor=True, warp=True, profiles={},
               upstream=sink.getsockname()[1], tun=False)
    for _ in range(50):
        cfg['port'] = 25000 + secrets.randbelow(12000)
        try:
            worker.free_ports(cfg)
            break
        except OSError:
            continue
    else:
        raise AssertionError('no free ports')
    assert worker.session_matches(cfg, dict(cfg, warp=False))
    key = base64.b64encode(bytes([251])*32).decode()
    uri = (f'wg://127.0.0.1:942?private_key={key}&public_key={key}'
           '&local_address=192.0.2.2/32')
    both = dict(cfg, profiles={'Primary': import_wg(uri)})
    assert not worker.session_matches(cfg, both)
    lease = worker.TorLease()
    try:
        with (patch.object(worker, 'monitor', return_value=nullcontext()),
              patch.object(worker, 'telemetry', return_value=nullcontext()),
              patch.object(win_moat, 'supply', return_value=nullcontext()),
              patch.object(worker, 'unchanged', return_value=False)):
            save(STATE/'settings.json', cfg)
            worker.session(cfg, lease)
            child = lease.process
            for _ in range(80):
                try:
                    with socket.create_connection(('127.0.0.1', cfg['port']+1), .3) as sock:
                        sock.sendall(b'\x05\x01\x00')
                        assert sock.recv(2) == b'\x05\x00'
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise AssertionError('Tor SOCKS not ready')
            assert not lease.matches(dict(cfg, mode='smart'))
            assert not lease.matches(dict(cfg, port=cfg['port']+10))
            for current in (both, cfg):
                save(STATE/'settings.json', current)
                worker.session(current, lease)
                assert child is lease.process and child.poll() is None
            print('Tor stayed alive across WARP add/remove', child.pid)
    finally:
        lease.close()
    assert child.poll() is not None
