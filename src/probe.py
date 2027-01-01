#!/usr/bin/env python3
"""Exercise public service protocols over a SOCKS5 listener without a user account."""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
import hashlib
import ipaddress
import json
import os
import socket
import ssl
import statistics
import struct
import subprocess
import time


def receive(sock, size):
    result = bytearray()
    while len(result) < size:
        data = sock.recv(size - len(result))
        if not data:
            raise EOFError('connection closed')
        result.extend(data)
    return bytes(result)


def socks_address(host, port):
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        encoded = host.encode('idna')
        return bytes((3, len(encoded))) + encoded + struct.pack('!H', port)
    return bytes((1 if address.version == 4 else 4,)) + address.packed + struct.pack('!H', port)


def socks_command(sock, command, host, port):
    sock.sendall(b'\x05\x01\x00')
    if receive(sock, 2) != b'\x05\x00':
        raise OSError('SOCKS authentication negotiation failed')
    sock.sendall(bytes((5, command, 0)) + socks_address(host, port))
    version, status, _, address_type = receive(sock, 4)
    if version != 5 or status != 0:
        raise OSError(f'SOCKS command {command} returned {status}')
    if address_type in (1, 4):
        relay_host = str(ipaddress.ip_address(receive(sock, {1: 4, 4: 16}[address_type])))
    elif address_type == 3:
        relay_host = receive(sock, receive(sock, 1)[0]).decode('ascii')
    else:
        raise OSError('malformed SOCKS address')
    relay_port, = struct.unpack('!H', receive(sock, 2))
    return relay_host, relay_port


def telegram(proxy, host, timeout=10):
    with socket.create_connection(proxy or (host, 443), timeout=timeout) as sock:
        if proxy:
            socks_command(sock, 1, host, 443)
        nonce = os.urandom(16)
        msg_id = (time.time_ns() * (1 << 32) // 1_000_000_000) & ~3
        payload = struct.pack('<QQII', 0, msg_id, 20, 0xbe7e8ef1) + nonce
        sock.sendall(b'\xef' + bytes((len(payload) // 4,)) + payload)
        size = receive(sock, 1)[0]
        if size == 0x7f:
            size = int.from_bytes(receive(sock, 3), 'little')
        reply = receive(sock, size * 4)
        if reply[20:40] != struct.pack('<I', 0x05162463) + nonce:
            raise ValueError('Telegram returned an unexpected MTProto response')
    return f'ResPQ from {host}:443'


def upgrade_status(reply, key):
    status = reply.readline(8192).split()
    if (len(status) < 2 or status[0] != b'HTTP/1.1' or len(status[1]) != 3
            or not status[1].isdigit()):
        raise ValueError('unexpected upgrade response')
    code = int(status[1])
    if code != 101:
        return code
    headers = {}
    remaining = 65536
    while True:
        line = reply.readline(min(8192, remaining))
        remaining -= len(line)
        if not line.endswith(b'\r\n') or not remaining:
            raise ValueError('incomplete upgrade headers')
        if line == b'\r\n':
            break
        name, value = line.split(b':', 1)
        headers.setdefault(name.lower(), []).append(value.strip())
    digest = hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()
    connection = b','.join(headers.get(b'connection', [])).lower().split(b',')
    if (headers.get(b'sec-websocket-accept') != [base64.b64encode(digest)]
            or b'upgrade' not in (item.strip() for item in connection)
            or [v.lower() for v in headers.get(b'upgrade', [])] != [b'websocket']):
        raise ValueError('bad WebSocket handshake response')
    return code


@contextmanager
def websocket(proxy, host, path):
    with socket.create_connection(proxy or (host, 443), timeout=12) as sock:
        if proxy:
            socks_command(sock, 1, host, 443)
        context = ssl.create_default_context()
        with context.wrap_socket(sock, server_hostname=host) as tls:
            key = base64.b64encode(os.urandom(16)).decode()
            upgrade = (f'GET {path} HTTP/1.1\r\nHost: {host}\r\n'
                       'Connection: Upgrade\r\nUpgrade: websocket\r\n'
                       f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n')
            tls.sendall(upgrade.encode())
            with tls.makefile('rb') as reply:
                yield upgrade_status(reply, key), reply


def discord(proxy):
    with websocket(proxy, 'gateway.discord.gg', '/?v=10&encoding=json') as (status, reply):
        if status != 101:
            raise ValueError(f'HTTP {status}')
        kind, size = reply.read(2)
        if kind != 0x81 or size > 126:
            raise ValueError('unexpected Gateway WebSocket frame')
        if size == 126:
            size, = struct.unpack('!H', reply.read(2))
        data = json.loads(reply.read(size))
        if data.get('op') != 10:
            raise ValueError('expected Discord Gateway Hello')
        interval = data['d']['heartbeat_interval']
        if type(interval) is not int or interval <= 0:
            raise ValueError('bad heartbeat interval')
        return f'Gateway Hello, heartbeat {interval} ms'


def stun(proxy, host='stun.l.google.com', port=19302, count=8, *, metrics=False, timeout=2):
    with socket.create_connection(proxy, timeout=7) if proxy else nullcontext() as control:
        if proxy:
            relay_host, relay_port = socks_command(control, 3, '0.0.0.0', 0)
            if relay_host in ('0.0.0.0', '::', '127.0.0.1'):
                relay_host = proxy[0]
            header = b'\0\0\0' + socks_address(host, port)
        else:
            relay_host, relay_port = host, port
            header = b''
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.settimeout(timeout)
            udp.connect((relay_host, relay_port))
            timings = []
            missing = []
            sent = 0
            for index in range(1, count + 1):
                txid = os.urandom(12)
                request = struct.pack('!HHI12s', 1, 0, 0x2112a442, txid)
                start = time.monotonic()
                try:
                    udp.send(header + request)
                    sent += 1
                except OSError:
                    if not metrics:
                        raise
                    break
                deadline = start + timeout
                received = False
                while (remaining := deadline - time.monotonic()) > 0:
                    udp.settimeout(remaining)
                    try:
                        reply = udp.recv(4096)
                    except TimeoutError:
                        break
                    except OSError:
                        if not metrics:
                            raise
                        break
                    if len(reply) < 20:
                        continue
                    offset = 0
                    if proxy:
                        if len(reply) < 30 or reply[:3] != b'\0\0\0':
                            continue
                        offset = {1: 10, 4: 22}.get(reply[3], 7 + reply[4])
                    if (reply[offset:offset+2] == b'\x01\x01' and
                            reply[offset+8:offset+20] == txid):
                        timings.append((time.monotonic() - start) * 1000)
                        received = True
                        break
                if not received:
                    missing.append(index)
                time.sleep(.10)
            if metrics:
                return {'received':len(timings), 'sent':sent,
                        'median':round(statistics.median(timings)) if timings else None}
            if not timings:
                raise TimeoutError('no STUN responses')
            result = f'STUN UDP {len(timings)}/{count} median={statistics.median(timings):.0f}ms'
            if len(timings) < count:
                raise ValueError(f'{result}, missing probe numbers {missing}')
            return result


def curl_check(proxy, target, expected):
    connection = (['--proxy', f'socks5h://{proxy[0]}:{proxy[1]}', '--noproxy', '']
                  if proxy else ['--noproxy', '*'])
    reply = subprocess.run(
        ['curl', '-q', *connection,
         '-sS', '--max-time', '22', '-o', os.devnull, '-w',
         '%{http_code} %{size_download} %{speed_download}', target],
        capture_output=True, text=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,
    )
    status, size, speed = reply.stdout.split()
    if int(status) != expected:
        raise ValueError(f'HTTP {status}, expected {expected}')
    return f'HTTP {status}, {int(size)} bytes, {float(speed)*8/1_000_000:.2f} Mb/s'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('port', type=int, help='SOCKS port, or 0 from within the app namespace')
    parser.add_argument('--without-udp', action='store_true')
    args = parser.parse_args()
    proxy = ('127.0.0.1', args.port) if args.port else None
    checks = {
        'Telegram DC2': lambda: telegram(proxy, '149.154.167.51'),
        'Telegram DC4': lambda: telegram(proxy, '149.154.167.91'),
        'Telegram web': lambda: curl_check(proxy, 'https://t.me/telegram', 200),
        'Discord REST': lambda: curl_check(proxy, 'https://discord.com/api/v10/gateway', 200),
        'Discord WebSocket': lambda: discord(proxy),
        'YouTube web': lambda: curl_check(proxy, 'https://www.youtube.com/generate_204', 204),
        '1 MiB throughput': lambda: curl_check(
            proxy, 'https://speed.cloudflare.com/__down?bytes=1048576', 200),
    }
    if not args.without_udp:
        checks['UDP'] = lambda: stun(proxy)

    failed = False
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = {name: pool.submit(check) for name, check in checks.items()}
        for name, result in results.items():
            try:
                print(f'{name}: PASS {result.result()}', flush=True)
            except (OSError, ValueError, EOFError, subprocess.SubprocessError) as error:
                failed = True
                print(f'{name}: FAIL {error}', flush=True)
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
