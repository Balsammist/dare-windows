"""Local, bounded Tor events. Neither child output nor server messages are stored."""
import re
import threading
import time
from model import STATE, load, save

MESSAGES = {
    'starting': 'Запуск Tor',
    'bootstrap': 'Подключение к Tor · {}%',
    'fetch': 'Запрос новых мостов',
    'waiting': 'Нет сети · ожидаю подключения',
    'retry': 'Повторная попытка через {} с',
    'verify': 'Tor загрузился · проверка выхода',
    'failed': 'Не удалось установить соединение',
    'stopping': 'Остановка Tor',
    'timeout': 'Истекло время подключения · {}%',
    'stalled': 'Загрузка остановилась на {}%',
    'network': 'Сетевое подключение восстановлено',
    'circuits': 'Запрошены новые цепочки Tor',
    'probe': 'Проверки HTTPS через Tor не прошли',
    'exit': 'Выход через Tor подтверждён · IsTor',
    'lost': 'Выход Tor пока не подтверждён',
    'group': 'Подключение через набор мостов · {}',
    'single': 'Проверка отдельного моста из списка · №{}',
    'preferred': 'Повторное подключение через проверенный мост · №{}',
    'auto': 'Умный подбор · поиск другого способа подключения',
    'restart': 'Процесс Tor завершился · повтор через {} с',
    'closed': 'Сеанс Tor завершён',
}
_lock=threading.Lock()


def rows():
    try:
        if (STATE/'tor-events.json').stat().st_size > 65536:
            return []
        data=load('tor-events.json',[])
    except (OSError,ValueError):
        return []
    if not isinstance(data,list):
        return []
    return [r for r in data[-300:] if isinstance(r,list) and len(r)==3
            and type(r[0]) is int and 0<r[0]<4102444800
            and isinstance(r[1],str) and r[1] in MESSAGES
            and type(r[2]) is int and 0<=r[2]<=131072]


def event(code, number=0):
    if code not in MESSAGES or type(number) is not int or not 0<=number<=131072:
        return
    with _lock:
        try:
            save(STATE/'tor-events.json',rows()[-299:]+[[int(time.time()),code,number]])
        except OSError:
            pass  # A read-only or full log directory must not stop recovery.


def consume(stream):
    for line in stream:
        match=re.fullmatch(rb'DARE ([a-z]+) ([0-9]{1,6})\n',line)
        if match:
            event(match[1].decode('ascii'),int(match[2]))


def render():
    return '\n'.join(time.strftime('%d.%m %H:%M:%S',time.localtime(ts))+'  '+MESSAGES[key].format(n)
                     for ts,key,n in rows())
