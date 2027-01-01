"""On-demand actions. No file or protocol content goes into reports."""
from concurrent.futures import ThreadPoolExecutor
import json
from urllib.parse import urlsplit
from html import unescape
import os
import time
import shutil
import signal
import configparser
import re
import struct
import subprocess as sp
import tempfile
from pathlib import Path

from model import STATE, ROOT, ports, tor_proxy_port, load, save, wg, validate, settings_lock, SLOTS
from probe import discord, telegram, curl_check, stun, websocket
from worker import curl, inspect_warp, DC, warp_endpoints


class Problem(ValueError):
    """Only messages authored here are safe to show directly."""


def explain(error):
    known={'country-conflict':'Исключение важнее разрешения. Уберите пересечение списков или нажмите «Устранить пересечения».',
           'country-code':'Укажите существующие двухбуквенные коды стран.',
           'duplicate-country':'Повтор кода страны. Удалите дубликат.',
           'geoip':'Проверка GeoIP не прошла. Восстановите файлы пакета tor.',
           'size':'Список слишком велик или не задано имя группы.'}
    if isinstance(error,ValueError) and str(error) in known:
        return known[str(error)]
    if isinstance(error, Problem):
        return str(error)
    if isinstance(error, FileNotFoundError):
        return 'Файл или компонент не найден. Проверьте путь и установку Dare.'
    if isinstance(error, PermissionError):
        return 'Нет прав на чтение или запись. Проверьте доступ к файлу.'
    if isinstance(error, BlockingIOError):
        return 'Ключ или регистрация уже используется. Дождитесь завершения проверки.'
    if isinstance(error, (TimeoutError, sp.TimeoutExpired)):
        return 'Истекло время ожидания ответа. Проверьте подключение.'
    if isinstance(error, sp.CalledProcessError):
        return f'Компонент завершился с кодом {error.returncode}.'
    if isinstance(error, OSError):
        return f'Ошибка системы · {os.strerror(error.errno)}' if error.errno else 'Соединение не установлено.'
    if isinstance(error, RuntimeError):
        match = re.fullmatch(r'WARP (POST|PATCH) .*?(HTTP |curl exit )(\d+)',str(error))
        if match:
            stage = 'Регистрация' if match[1]=='POST' else 'Активация'
            reasons = {'5':'не удалось найти прокси','6':'ошибка DNS','7':'нет подключения',
                       '28':'истекло время ожидания','35':'сбой TLS','60':'не подтверждён сертификат',
                       '403':'доступ запрещён','429':'слишком много запросов'}
            reason = reasons.get(match[3],'неожиданный ответ Cloudflare')
            return f'{stage} WARP · {reason} ({match[2]}{match[3]})'
        return {'core':'Mihomo не запустился. Проверьте параметры профиля.',
                'controller':'Контроллер Mihomo не ответил.'}.get(str(error),'Нет корректного ответа от компонента.')
    if isinstance(error, UnicodeError):
        return 'Нужен текстовый файл UTF-8.'
    if isinstance(error, (ValueError, KeyError, StopIteration, configparser.Error)):
        if error.args == ('size',):
            return 'Список правил превышает 4 МиБ или 30 000 доменов.'
        if error.args == ('ports',):
            return 'Порты должны различаться. Следующие пять портов после общего заняты службой.'
        if error.args == ('no-bridges',):
            return 'Включите хотя бы один мост или выберите автоматический подбор.'
        if error.args == ('bridge-size',):
            return 'Список превысил 128 КиБ. Удалите ненужные строки.'
        if error.args == ('duplicate-key',):
            return 'Этот ключ уже есть у другого профиля. Для резерва нужен отдельный ключ.'
        return 'Неверный формат. Для WARP проверьте секции Interface и Peer, ключи, IP и порт.'
    return f'Ошибка компонента ({type(error).__name__}).'


def proxy_uri(port, name=None):
    return f'socks5://127.0.0.1:{port}#Dare' + (f'%20({name})' if name else '')


LOGIN = """[Unit]
Description=Connect Dare at user login
After=dbus.socket

[Service]
Type=oneshot
ExecStart=/usr/bin/gdbus call --session --dest io.github.balsammist.Dare.Service --object-path /io/github/balsammist/Dare --method io.github.balsammist.Dare.Service.Connect

[Install]
WantedBy=default.target
"""


LEGACY_LOGIN=LOGIN
LOGIN="""[Unit]
Description=Dare graphical login
PartOf=graphical-session.target
After=dbus.socket graphical-session-pre.target

[Service]
Type=exec
ExecStart=/usr/bin/dare --login
Restart=on-failure
RestartSec=4

[Install]
WantedBy=graphical-session.target
"""


def login_path():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'systemd/user/dare-login.service'


def autostart(enable):
    path = login_path()
    if path.is_symlink() or path.exists() and path.read_text() not in (LEGACY_LOGIN,LOGIN):
        raise Problem('Уже есть другая служба dare-login.service. Проверьте её в настройках systemd.')
    def systemctl(*args):
        result = sp.run(['systemctl','--user',*args],capture_output=True,timeout=12)
        if result.returncode:
            raise Problem(f'systemd · {args[0]} · код {result.returncode}. Проверьте пользовательский сеанс и доступ к D-Bus.')
    old=path.parent/'default.target.wants'/path.name
    if old.is_symlink():
        if old.resolve()!=path.resolve():
            raise Problem('Проверьте ссылку автозапуска Dare.')
        systemctl('disable',path.name)
    if enable:
        save(path,LOGIN)
    systemctl('daemon-reload')
    systemctl('enable' if enable else 'disable',path.name)
    return 'Подключение при входе включено' if enable else 'Подключение при входе выключено'


def export_profile(path, raw):
    # Stock AWG clients reject Cloudflare-specific Reserved as a peer directive.
    # Keep the bytes in a comment so importing back into Dare is lossless.
    wg(raw,'Primary')
    text = re.sub(r'(?im)^\s*reserved\s*=', '# Reserved =',raw)
    text = re.sub(r'(?im)^(jmin|jmax|jc|[shi][1-5])\s*=',lambda m:m[1].capitalize()+' =',text)
    def address(match):
        values = [v.strip() for v in match[1].split(',')]
        return 'Address = '+', '.join(v if '/' in v else v+('/128' if ':' in v else '/32') for v in values)
    text = re.sub(r'(?im)^address\s*=\s*(.+)$',address,text)
    if not re.search(r'(?im)^allowedips\s*=',text):
        text = text.replace('[Peer]','[Peer]\nAllowedIPs = 0.0.0.0/0, ::/0')
    save(path,text.rstrip()+'\n')
    return 'Конфигурация AmneziaWG сохранена'


def check_bridges(raw, kind='manual'):
    if len(raw.encode())>131072:
        raise Problem('Список мостов больше 128 КиБ.')
    raw = re.sub(r'^(automatic|manual)\n','',raw)
    try:
        lines = sp.check_output([ROOT/'helper',kind],input=raw.encode(),stderr=sp.DEVNULL)
    except sp.CalledProcessError:
        if kind=='moat':
            raise Problem('Tor Project не прислал подходящих мостов. Выберите другой транспорт.')
        raise Problem('Проверьте строки мостов. В каждой строке должен быть один полный мост.')
    return list(dict.fromkeys(lines.decode().splitlines()))


def moat(transport):
    cfg = load()
    if os.name == 'nt':
        from win_moat import fetch
        return fetch(cfg, transport)
    body = json.dumps(dict(country=cfg['country'],transports=[transport]))
    lyre = ROOT/'bundle/tor/pluggable_transports/lyrebird'
    with tempfile.TemporaryDirectory(dir=STATE) as temp:
        try:
            data = sp.check_output([ROOT/'easytor-moat',body,lyre,temp],stderr=sp.DEVNULL,timeout=40)
        except sp.CalledProcessError as exc:
            raise Problem(f'Moat · {transport} · код {exc.returncode}. Проверьте сеть, код страны или другой транспорт.')
    return check_bridges(data.decode(),'moat')


def qr(path):
    try:
        raw = sp.check_output([ROOT/'easytor-qr','image',path],timeout=20,stderr=sp.DEVNULL)
    except sp.CalledProcessError as exc:
        raise Problem('Не удалось открыть изображение.' if exc.returncode==2 else 'На изображении нет QR-кода с мостами.')
    return check_bridges(raw.decode())


def camera(proc, frame):
    shown = False
    while True:
        header = proc.stdout.read(5)
        if len(header)!=5:
            raise Problem('QR-код не распознан за время сканирования.' if shown else
                          'Камера не передала кадр. Закройте другие приложения и проверьте доступ к устройству.')
        tag,size = struct.unpack('!cI',header)
        if not (tag==b'F' and size==1920*1080*3 or tag==b'B' and size<=131072):
            raise Problem('Некорректный кадр камеры.')
        data = proc.stdout.read(size)
        if len(data)!=size:
            raise Problem('Поток камеры прерван.')
        if tag==b'B':
            return check_bridges(data.decode())
        frame(data)
        shown = True


def import_preview(path):
    with Path(path).open('rb') as src:
        data = src.read(131073)
    if len(data)>131072:
        raise Problem('Файл больше 128 КиБ.')
    text = data.decode('utf-8-sig')
    if '[Interface]' in text:
        return text, wg(text,'Primary')
    return check_bridges(text), None


def alternatives(node, audit=None):
    host = node['server']
    addr = f'[{host}]' if ':' in host else host
    for port in (1701, 942, 2408):
        if port != node['port']:
            yield addr, port
    default = json.loads((ROOT/'stockholm-transport.json').read_text())
    if host != default['address']:
        yield default['address'], default['port']
    try:
        endpoints = warp_endpoints()
        if audit is not None:
            audit['dns'] = str(len({ip for ip,_ in endpoints}))
    except OSError:
        if audit is not None:
            audit['dns'] = 'ошибка'
        return
    for ip, port in endpoints[:3]:
        if ip != host:
            yield ip, port


def warp_report():
    try:
        audit=load('warp-check.json',{})
        if not audit:
            return ''
        label='Основной' if audit['slot']=='Primary' else 'Запасной'
        rows=[label+' · '+audit['source']+' · временный Mihomo без TUN']
        if audit['source'].startswith('регистрация'):
            rows.append('POST · устройство получено. PATCH · WARP активирован.')
        rows.append('Адресов по DNS · '+audit['dns'])
        for i,row in enumerate(audit['attempts'],1):
            status=row.get('https','ошибка ядра')
            if row.get('first'):
                status=row['first']+' → '+status
            rows.append(f"{i}. Порт {row['port']} · HTTPS · {status}")
            for probe in row.get('stun',[]):
                rows.append(f"{probe['host']} · STUN {probe['received']}/{probe['sent']}")
        return '\n'.join(rows)
    except (OSError,TypeError,ValueError,KeyError,AttributeError):
        return ''


def draft_info():
    try:
        draft = load('warp-draft.json',{})
        return dict(slot=SLOTS.index(draft['slot']),tcp=draft['tcp'] is True)
    except (ValueError,KeyError,TypeError,OSError):
        return dict(slot=-1,tcp=False)


def retry_draft(slot, allow_tcp=False):
    draft = load('warp-draft.json',{})
    if (draft.get('slot')!=slot or not draft.get('raw') or
            load()['profiles'].get(slot)!=draft.get('previous') or
            (allow_tcp and not draft.get('tcp'))):
        raise Problem('Профиль изменился. Проверьте новый профиль перед сохранением.')
    return accept(slot,draft['raw'],expected=draft['previous'],retry_ports=not allow_tcp,allow_tcp=allow_tcp,source='черновик')


def accept(slot, raw, *, retry_ports=False, expected=..., allow_tcp=False, source='импорт'):
    original = load()
    if expected is not ... and original['profiles'].get(slot) != expected:
        raise Problem('Профиль изменился. Откройте параметры заново.')
    cfg = dict(original,profiles=dict(original['profiles']))
    cfg['profiles'][slot] = raw
    validate(cfg)
    audit = dict(slot=slot,source=source,dns='не запрашивался',attempts=[])
    def inspect(text):
        node = wg(text,slot)
        row = dict(port=node['port'],mtu=node.get('mtu'),reserved=bool(node.get('reserved')),
                   amnezia=bool(node.get('amnezia-wg-option')))
        audit['attempts'].append(row)
        try:
            result = inspect_warp(text)
        except (OSError,RuntimeError) as exc:
            row['error']='busy' if isinstance(exc, BlockingIOError) else 'core'
            save(STATE/'warp-check.json',audit)
            raise
        tcp,udp=result['tcp'],result['udp']
        row.update(https=tcp.get('https','ok' if tcp['ok'] else 'нет ответа'),
                   first=tcp.get('first'),stun=udp.get('servers',[]))
        save(STATE/'warp-check.json',audit)
        return result
    attempts = 1
    best = raw
    results = inspect(raw)
    def passed(data):
        return data['tcp']['ok'] and (data['udp']['ok'] or allow_tcp)
    if retry_ports and not passed(results):
        for host, port in alternatives(wg(raw, slot),audit):
            candidate = re.sub(r'(?im)^([ \t]*endpoint[ \t]*=[ \t]*)\S+',
                               lambda m: m[1]+f'{host}:{port}', raw)
            attempts += 1
            check = inspect(candidate)
            if passed(check):
                cfg['profiles'][slot] = candidate
                validate(cfg)
                results = check
                break
            if (check['tcp']['ok'],check['udp']['ok']) > (results['tcp']['ok'],results['udp']['ok']):
                results,best = check,candidate
    save(STATE/'warp-check.json',audit)
    if not passed(results):
        save(STATE/'warp-draft.json',dict(slot=slot,raw=best,tcp=results['tcp']['ok'],
                                           previous=original['profiles'].get(slot)))
        tcp = 'подтверждён' if results['tcp']['ok'] else 'нет подтверждения Cloudflare'
        udp = results['udp']
        stats = (f"{udp['received']}/{udp['sent']} ответов STUN" if 'sent' in udp
                 else 'проверка не завершена')
        hint = "Черновик сохранён. Рабочий профиль не заменён."
        if audit['dns']=='ошибка':
            hint += " Не удалось получить дополнительные адреса WARP по DNS."
        label = 'Основной' if slot=='Primary' else 'Запасной'
        raise Problem(f"{label} · {source}. Попыток · {attempts}. HTTPS · {tcp}. UDP · {stats}. {hint}")
    with settings_lock():
        if load() != original:
            raise Problem('Настройки изменились во время проверки. Повторите сохранение.')
        unconfirmed=set(cfg.get('udp_unconfirmed',[]))
        if results['udp']['ok']:
            unconfirmed.discard(slot)
        else:
            unconfirmed.add(slot)
        cfg['udp_unconfirmed']=sorted(unconfirmed)
        save(STATE/'settings.json',cfg)
    if draft_info()['slot']==SLOTS.index(slot):
        (STATE/'warp-draft.json').unlink(missing_ok=True)
    if not results['udp']['ok']:
        return 'Профиль сохранён для TCP. UDP пока не подтверждён.'
    if attempts > 1:
        node = wg(cfg['profiles'][slot],slot)
        return f"HTTPS и UDP подтверждены. Сохранён адрес {node['server']}, порт {node['port']}."
    return 'Профиль сохранён после проверки TCP и UDP'


def player_node():
    from win_modules import module_root
    return module_root('player')/'player/node.exe'


def youtube_video(port):
    windows = os.name == 'nt'
    if windows:
        from win_player import prepare, PlayerError
        try:
            prepare(ROOT, player_node().parent)
        except PlayerError as exc:
            return 'limited', str(exc)
    node = player_node() if windows else 'node'
    if not windows and not all(shutil.which(v) for v in ('chromium','node')):
        raise Problem('Для проверки видео установите chromium и nodejs.')
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        env = dict(os.environ,TMPDIR=tmp)
        if windows:
            env.update(TEMP=tmp,TMP=tmp)
        proc = sp.Popen([node,ROOT/'youtube.mjs',str(port),'--diagnostic'],env=env,
                        stdout=sp.PIPE,stderr=sp.DEVNULL,start_new_session=not windows,
                        creationflags=sp.CREATE_NO_WINDOW if windows else 0)
        try:
            raw,_ = proc.communicate(timeout=75)
        finally:
            if windows:
                # The diagnostics supervisor owns Node and the whole browser tree.
                if proc.poll() is None:
                    proc.kill()
            else:
                try:
                    os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:
                    pass
            proc.wait()
        if not raw:
            raise Problem('Не удалось запустить браузер или открыть проигрыватель.')
        result = json.loads(raw)
        if proc.returncode:
            if result['pageError']:
                raise Problem('Браузер не загрузил страницу ролика. Проверьте прокси и HTTPS.')
            if result['challenge']:
                raise Problem('YouTube запросил проверку пользователя. Автоматическое воспроизведение недоступно.')
            if result['consent']:
                raise Problem('YouTube запрашивает согласие на cookies.')
            if result['ad']:
                raise Problem('Не дождались тестового ролика после рекламы.')
            if not result['player']:
                raise Problem('Страница открылась, но видеоплеер не появился.')
            if result['playerError']:
                raise Problem('Плеер YouTube сообщил об ошибке. Проверьте доступность ролика и ограничения сети.')
            codes = ', '.join(map(str,result['cdnStatus'])) or 'нет ответа'
            raise Problem(f"Нет 8 с воспроизведения · CDN {codes} · {result['bytes']//1024} КиБ.")
        return (f"{result['height']}p · старт за {result['first']} с · CDN {result['bytes']//1024} КиБ · "
                f"кадров {result['frames']} · остановки ≈ {result['stalls']} с")


def telegram_media(port):
    def fetch(url, limit):
        response = curl(['curl','-qfs','--max-time','18','--max-filesize',str(limit),
                           '--noproxy','','--proxy',f'socks5h://127.0.0.1:{port}',url],capture_output=True)
        if response.returncode:
            raise Problem(f'Ошибка загрузки · curl {response.returncode}')
        return response.stdout
    start = time.monotonic()
    page = fetch('https://t.me/telegram',524288).decode('utf8','replace')
    match = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"',page)
    if not match:
        raise Problem('Telegram не вернул адрес картинки канала.')
    url = unescape(match[1])
    parsed = urlsplit(url)
    if parsed.scheme!='https' or not re.fullmatch(r'cdn[0-9]*\.(?:cdn-telegram\.org|telegram-cdn\.org|telesco\.pe)',parsed.netloc):
        raise Problem('Неизвестный адрес CDN Telegram.')
    data = fetch(url,2097152)
    if len(data)<512 or not (data.startswith((b'\xff\xd8\xff',b'\x89PNG')) or data[8:12]==b'WEBP'):
        raise Problem('Вместо изображения получены другие данные.')
    return f'Фото канала · {len(data)/1024:.1f} КиБ · {round((time.monotonic()-start)*1000)} мс'


def diagnostics(port, udp, service=None, cancel=None, progress=None):
    proxy = ('127.0.0.1',port)

    def anonymous(code):
        # This request never authenticates. Report a reachable endpoint
        # separately from a working user session.
        if code not in (101, 200, 400, 401, 403, 429):
            raise Problem(f'HTTP {code} · неожиданный ответ')
        return 'limited', f'HTTP {code} · без авторизации'

    def api():
        result = curl(['curl','-q','-s','--max-time','12','--max-filesize','65536',
                         '--proxy',f'socks5h://127.0.0.1:{port}','--noproxy','',
                         '-w','\n%{http_code}','https://api.openai.com/v1/models'],capture_output=True)
        body,_,code = result.stdout.rpartition(b'\n')
        if result.returncode:
            raise Problem(f'curl · код {result.returncode}')
        if b'unsupported_country' in body:
            return 'limited', f'HTTP {int(code)} · региональный отказ'
        return anonymous(int(code))
    def socket_status():
        # End the anonymous check after headers. An upgraded connection
        # may stay open indefinitely waiting for a client message.
        with websocket(proxy, 'api.openai.com', '/v1/realtime') as (status, _):
            return anonymous(status)

    def dc(i):
        telegram(proxy, DC[i])
        return 'MTProto · ResPQ'

    jobs = {'OpenAI API':api,'OpenAI WebSocket':socket_status,'Telegram DC2':lambda:dc(0),
            'Telegram DC4':lambda:dc(1),'Discord Gateway':lambda:discord(proxy),
            'Discord API':lambda:curl_check(proxy,'https://discord.com/api/v10/gateway',200),
            'Telegram медиа':lambda:telegram_media(port),
            'Telegram Web':lambda:curl_check(proxy,'https://web.telegram.org/',200),
            'YouTube HTTPS':lambda:curl_check(proxy,'https://www.youtube.com/generate_204',204),
            'ChatGPT HTTPS':lambda:curl_check(proxy,'https://chatgpt.com/',200)}
    if service in ('YouTube','Все') and (os.name!='nt' or player_node().is_file()):
        jobs['YouTube видео'] = lambda:youtube_video(port)
    if service == 'OpenAI':
        jobs = {k:v for k,v in jobs.items() if k.startswith(('ChatGPT','OpenAI'))}
    elif service and service!='Все':
        jobs = {k:v for k,v in jobs.items() if k.startswith(service)}
    if udp and service in (None,'Все','Discord'):
        def udp_probe():
            stats = stun(proxy,count=3,metrics=True,timeout=1.5)
            median = stats['median']
            got = stats['received']
            outcome = 'ok' if got == 3 else 'limited' if got else 'failed'
            return outcome, (f"UDP {got}/3 · потери {100*(3-got)/3:.0f}%"
                             + (f" · медиана {median} мс" if median is not None else ''))
        jobs['STUN'] = udp_probe
    from concurrent.futures import as_completed
    lines = []

    def run(job):
        if cancel and cancel.is_set():
            return 'cancelled', ''
        start = time.monotonic()
        try:
            reply = job()
            outcome, text = reply if isinstance(reply, tuple) else ('ok', reply)
        except Exception as exc:
            outcome, text = 'failed', explain(exc)
            if isinstance(exc, ValueError) and not isinstance(exc, Problem):
                match = re.match(r'(HTTP \d{3}\b|STUN UDP \d+/\d+)', str(exc))
                text = match[1] if match else 'Неожиданный ответ сервиса'
        if not text.endswith(' мс'):
            text += f' · {round((time.monotonic()-start)*1000)} мс'
        return outcome, text

    with ThreadPoolExecutor(5) as pool:
        futures = {pool.submit(run,job):label for label,job in jobs.items()}
        for future in as_completed(futures):
            if cancel and cancel.is_set():
                for task in futures:
                    task.cancel()
                break
            label = futures[future]
            outcome, result = future.result()
            lines.append(label+' · '+result)
            if progress:
                progress(len(lines),len(jobs),lines[-1],outcome)
    return '\n'.join(lines)

def latest_device():
    # Retry only the newest registration. An older rejected key must not
    # resurface after a newer device has been activated and saved.
    records = (STATE/'devices').glob('*/registration.json')
    record = max(records, key=lambda p: p.stat().st_mtime_ns, default=None)
    return record.parent if record else None


def pending_candidate():
    from model import read_state
    device = latest_device()
    if device and (device/'candidate.conf').is_file():
        raw = read_state(device/'candidate.conf')
        used = {wg(value,slot)['private-key'] for slot,value in load()['profiles'].items()}
        if wg(raw,'Primary')['private-key'] not in used:
            return raw


def pending_activation():
    device = latest_device()
    if device and (device/'key').is_file() and not (device/'candidate.conf').exists():
        return device


WARP_PROFILE_COOLDOWN = 5 * 60


def registration_after():
    now = time.time()
    last = max((f.stat().st_mtime for f in (STATE/'devices').glob('*/candidate.conf')
                if f.is_file()), default=0)
    return last + WARP_PROFILE_COOLDOWN if 0 <= now-last < WARP_PROFILE_COOLDOWN else 0


def create_device(slot, consent=False, direct=True, via_tor=False, resume=False, fresh=False):
    """Only reachable from the explicit one-device confirmation, never from recovery."""
    import base64
    from urllib.parse import quote
    from register_warp import new_device, request, BASE_URL
    if consent is not True:
        raise PermissionError
    if os.name!='nt' and not shutil.which('wg'):
        raise Problem('Для создания ключа установите wireguard-tools.')
    cfg = load()
    connection = dict(direct=direct)
    via = 'напрямую'
    if resume:
        pending = pending_activation()
        if not pending:
            raise Problem('Нет сохранённого устройства.')
        from model import read_state
        via_tor = via_tor or json.loads(read_state(pending/'registration.json')).get('_via_tor',False)
    if via_tor:
        port = tor_proxy_port(cfg)
        status = load('status.json',{})
        connected = (STATE/'connected').exists()
        if os.name=='nt':
            from worker import tcp
            connected = (0 <= time.time()-status.get('checked',0)<120
                         and (STATE/'tor/control-cookie').exists() and tcp(port,'Tor') is not None)
        if not (cfg['tor'] and connected and status.get('tests',{}).get('Tor.tcp',{}).get('ok')
                and status.get('tor_port')==port):
            raise Problem('Подключите Tor и дождитесь подтверждения выхода.')
        connection = dict(direct=False,proxy=f'socks5h://127.0.0.1:{port}')
        via = 'через Tor'
    elif not direct:
        port = cfg['registration_port']
        if not port:
            raise Problem('Укажите порт внешнего HTTP-прокси в настройках.')
        connection['proxy'] = f'http://127.0.0.1:{port}'
        via = f'через локальный порт {port}'
    issue = STATE/'warp-registration.json'
    def record_failure(stage, exc):
        # Store only known fields. Never log curl output, bodies, tokens or keys.
        match = re.search(r'(HTTP |curl exit )(\d{1,3})$', str(exc))
        code = match[0] if match else 'нет корректного ответа'
        if code == 'HTTP 429':
            detail = 'Cloudflare просит подождать перед следующей попыткой.'
        elif code == 'HTTP 403':
            detail = 'Cloudflare отклонил запрос.'
        else:
            detail = 'Не удалось получить профиль.'
        save(issue, dict(reason=f'{stage} · {via} · {code}. {detail}', at=int(time.time())))
    folder = STATE/'devices'
    folder.mkdir(mode=0o700,exist_ok=True)
    from model import file_lock
    with (folder/'lock').open('a') as lock:
        file_lock(lock,blocking=False)
        path = pending_activation()
        if path and not fresh:
            if not resume:
                raise Problem('Устройство уже создано. Повторите активацию без регистрации.')
            from model import read_state
            key = read_state(path/'key').encode()
            device = json.loads(read_state(path/'registration.json'))
        elif resume:
            raise Problem('Не найдено устройство для активации.')
        else:
            # Only a persisted, validated configuration starts the local cooldown.
            # Old last-attempt files could represent a failed network request.
            after = registration_after()
            if after:
                import math
                left = max(1, math.ceil((after-time.time())/60))
                raise Problem(f'Профиль WARP уже получен. Создать следующий можно через {left} мин. Проверка и импорт доступны сейчас.')
            try:
                key, device = new_device(**connection)
            except RuntimeError as exc:
                record_failure('Регистрация', exc)
                if 'HTTP 429' in str(exc):
                    advice='Cloudflare ограничил частоту запросов. Повторите позже.'
                elif 'HTTP 403' in str(exc):
                    advice='Cloudflare отклонил запрос. Смените подключение или импортируйте файл .conf.'
                elif via_tor:
                    advice='Проверьте, что Tor подключён и открывает сайты. Попробуйте другой мост.'
                elif direct:
                    advice='Для регистрации нужен доступ к Cloudflare. Подключите Tor и повторите запрос через него.'
                else:
                    advice='Проверьте, что локальный прокси работает и открывает сайты.'
                raise Problem(f'Не удалось создать профиль WARP {via}. {advice} {explain(exc)}') from None
            path = Path(tempfile.mkdtemp(dir=folder))
            save(path/'key',key.decode())
            save(path/'registration.json',dict(device,_via_tor=via_tor))
        try:
            data = request('PATCH', BASE_URL+'/'+quote(device['id'],safe=''),{'warp_enabled':True},device['token'],**connection)
        except RuntimeError as exc:
            record_failure('Активация', exc)
            raise Problem(f'{explain(exc)} · {via}. Устройство сохранено. Повторите активацию.') from None
        if not data.get('warp_enabled') or not data.get('config'):
            raise Problem('Cloudflare создал устройство, но не подтвердил включение WARP.')
        cfg = data['config']
        ips = cfg['interface']['addresses']
        transport = json.loads((ROOT/'stockholm-transport.json').read_text())
        other = next((wg(raw,name) for name,raw in load()['profiles'].items() if name!=slot),None)
        if other and other['port']==transport['port']:
            transport['port'] = 1701
        remote = cfg['peers'][0]
        reserved = ','.join(map(str,base64.b64decode(cfg['client_id'],validate=True)))
        fields = ['[Interface]','PrivateKey = '+key.decode().strip(),
                  'Address = '+ips['v4'].split('/')[0]+'/32, '+ips['v6'].split('/')[0]+'/128','DNS = 1.1.1.1','MTU = '+str(transport['mtu'])]
        fields += [k+' = '+str(v) for k,v in transport['amnezia_wg'].items()]
        fields += ['[Peer]','PublicKey = '+remote['public_key'],'Reserved = '+reserved,
                   'AllowedIPs = 0.0.0.0/0, ::/0','PersistentKeepalive = 25',
                   'Endpoint = '+transport['address']+':'+str(transport['port'])]
        raw = '\n'.join(fields)+'\n'
        wg(raw,slot)
        save(path/'candidate.conf',raw)
        issue.unlink(missing_ok=True)
        return accept(slot,raw,retry_ports=True,source='регистрация '+via)
