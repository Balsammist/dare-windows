"""WARP enrollment, initiated only with explicit consent."""
import datetime
import json
import os
from pathlib import Path
import subprocess

BASE_URL = 'https://api.cloudflareclient.com/v0a5641/reg'


def request(method, url, data, token=None, *, direct=False, proxy=None):
    proxy = proxy or os.getenv('HTTPS_PROXY') or os.getenv('https_proxy') or os.getenv('ALL_PROXY')
    if not direct and not proxy:
        raise RuntimeError('Set HTTPS_PROXY for registration')
    connection = ['--noproxy','*'] if direct else ['--proxy',proxy,'--noproxy','']
    config = f'url = {json.dumps(url)}\n'
    if token:
        config += f'header = {json.dumps("Authorization: Bearer " + token)}\n'
    windows = os.name == 'nt'
    binary = str(Path(os.environ['SystemRoot'])/'System32/curl.exe') if windows else 'curl'
    response = subprocess.run(
        [binary, '-q', '-K', '-', *connection,
         '--silent', '--show-error', '--include', '--max-time', '30',
         '-H', 'User-Agent: 1.1.1.1/6.38.9-5641 (Android 16.0.0)',
         '-H', 'CF-Client-Version: a-6.38.9-5641',
         '-H', 'Content-Type: application/json; charset=UTF-8',
         '-X', method, '--data-binary', json.dumps(data)],
        input=config.encode(), capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW if windows else 0,
    )
    if response.returncode:
        raise RuntimeError(f'WARP {method} failed with curl exit {response.returncode}')
    headers, separator, body = response.stdout.partition(b'\r\n\r\n')
    while separator and body.startswith(b'HTTP/'):
        headers, separator, body = body.partition(b'\r\n\r\n')
    if not separator:
        raise RuntimeError(f'WARP {method} returned a malformed HTTP response')
    status = headers.splitlines()[0].split()[1]
    if status not in (b'200', b'201'):
        raise RuntimeError(f'WARP {method} returned HTTP {status.decode("ascii", "replace")}')
    return json.loads(body)


def new_device(*, direct=False, proxy=None):
    if os.name=='nt':
        from win_platform import wireguard_keypair
        private_key,public_key=wireguard_keypair()
    else:
        private_key = subprocess.check_output(['wg', 'genkey'])
        public_key = subprocess.check_output(['wg', 'pubkey'], input=private_key).decode().strip()
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    device = request('POST', BASE_URL, {
        'fcm_token': '', 'install_id': '', 'key': public_key,
        'locale': 'en_US', 'model': 'Windows standalone WARP' if os.name=='nt' else 'Linux standalone WARP', 'tos': timestamp,
        'serial_number': '', 'os_version': '16.0.0', 'key_type': 'curve25519',
        'tunnel_type': 'wireguard',
    }, direct=direct, proxy=proxy)
    if not (device.get('id') and device.get('token') and device.get('config')):
        raise RuntimeError('WARP registration did not return a complete device')
    return private_key, device
