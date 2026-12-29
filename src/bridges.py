"""Private bridge health cache shared by manual checks and the worker."""
from contextlib import contextmanager
import hashlib
import os
from model import file_lock
import re
import threading
import time
from model import STATE, load, save, settings_lock


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def guard(line, snapshot):
    if not 0 <= time.time()-snapshot.get('at',0)<100:
        return 0
    key = next((v for v in line.split() if re.fullmatch('[a-fA-F0-9]{40}',v)),None)
    return snapshot.get(digest(key.upper()),0) if key else 0


def bootstrap_error(info, independent):
    """Explain a failed probe without retaining Tor messages or bridge details."""
    percent = info.get('percent', 0)
    if info.get('stage') == 'failed':
        return 'Процесс Tor завершился до проверки выхода'
    if not percent:
        return 'Tor не начал подключение'
    if percent < 10:
        reason = 'Нет связи с мостом' if independent else 'Связь с мостом не подтверждена'
    elif percent < 45:
        reason = 'Не завершена загрузка данных сети Tor'
    else:
        reason = 'Не завершено подключение Tor'
    return f'{reason} · загрузка прервана на {percent}%'


def assessment(previous, result):
    """Only a failed transport on a known good network is a negative sample."""
    now = result['at']
    row = dict(previous, **result)
    if result['ok']:
        returning = previous.get('paused', False)
        return dict(row, last_ok=now, missed=0, streak=0, paused=False, recovering=returning,
                    observed=0, retries=0, next=now+(300 if returning else 1800), error='')
    if not result.get('independent'):
        return dict(row, next=now+300)
    retries = previous.get('retries', 0) + 1
    missed = previous.get('missed', 0)
    if not missed or now-previous.get('last_fail', 0) >= 1800:
        missed += 1
        row.update(last_fail=now, streak=previous.get('streak') or now)
    delay = (300, 900, 1800, 7200)[min(retries-1, 3)]
    if missed >= 6 and row.get('observed', 0) >= 86400:
        delay = 86400 if previous.get('paused') else 21600
        row['paused'] = True
    return dict(row, retries=retries, missed=missed, next=now+delay)


def observe_interval(seconds):
    # Called on the monitoring thread only while connectivity is confirmed.
    if not 0 < seconds <= 120:
        return
    with settings_lock():
        cfg = load()
        health = load('health.json', {})
        changed = False
        for line in set(cfg['bridges']).difference(cfg['disabled']):
            row = health.get(digest(line), {})
            if row.get('missed') and not row.get('paused'):
                row['observed'] = row.get('observed', 0) + seconds
                changed = True
        if changed:
            save(STATE/'health.json', health)


def remember(line, result, generation=None):
    with settings_lock():
        cfg = load()
        if line not in cfg['bridges'] or generation is not None and generation != cfg.get('bridge_revision', 0):
            return
        health = load('health.json',{})
        keys = {digest(v) for v in cfg['bridges']}
        key = digest(line)
        if os.name == 'nt':
            health[key] = assessment(health.get(key, {}), result)
        else:
            missed = 0 if result['ok'] else health.get(key,{}).get('missed',0)+1
            health[key] = dict(result, missed=missed)
        save(STATE/'health.json',{k:v for k,v in health.items() if k in keys})


def eligible(cfg, health):
    disabled = set(cfg['disabled'])
    for line in cfg['bridges']:
        row = health.get(digest(line), {})
        if cfg['mode'] == 'webtunnel' and not line.startswith('webtunnel '):
            continue
        if line in disabled or row.get('paused'):
            continue
        if os.name == 'nt' and line in cfg['automatic'] and not (row.get('ok') or row.get('last_ok')):
            continue
        yield line


def live_pool():
    try:
        return [r[7:] for r in (STATE/'tor/torrc').read_text().splitlines() if r.startswith('Bridge ')]
    except OSError:
        return []


def select_pool(cfg, avoid=(), keep=()):
    health = load('health.json',{})
    def rank(line):
        row = health.get(digest(line),{})
        fresh = 0 <= time.time()-row.get('at',0) <= 3600
        if os.name != 'nt':
            return (line not in keep, line in avoid, row.get('missed',0) if fresh else 0, not (fresh and row.get('ok')))
        return (line not in keep, line in avoid, row.get('recovering',False),
                row.get('missed',0), not (fresh and row.get('ok')), row.get('transport') or 999999)
    choices = sorted(eligible(cfg,health),key=rank)
    if os.name == 'nt' and choices:
        # Prefer distinct endpoints and transport families among comparable candidates.
        pool = []
        addresses, transports = set(), set()
        while choices and len(pool)<cfg['pool_size']:
            def diversity(line):
                address = next(v.rsplit(':',1)[0] for v in line.split() if ':' in v)
                family = line.split()[0] if ':' not in line.split()[0] else 'plain'
                return address in addresses, family in transports
            choice = min(choices,key=lambda v:(rank(v)[:-1], diversity(v),rank(v)[-1]))
            choices.remove(choice)
            pool.append(choice)
            addresses.add(next(v.rsplit(':',1)[0] for v in choice.split() if ':' in v))
            transports.add(choice.split()[0] if ':' not in choice.split()[0] else 'plain')
        return pool
    return choices[:cfg['pool_size']]


def check_one(line,inspect,cancel,background=False):
    # One temporary Tor at a time, shared across the GUI and user service.
    with (STATE/'bridge-check.lock').open('a') as lock:
        started=time.time()
        while not cancel.is_set():
            try:
                file_lock(lock,blocking=False)
                break
            except BlockingIOError:
                if background or cancel.wait(.15):
                    return
        latest=load('health.json',{}).get(digest(line),{})
        if int(started)<=latest.get('at',0)<=int(time.time()):
            return latest
        cfg = load()
        generation = cfg.get('bridge_revision',0)
        if cancel.is_set() or line not in cfg['bridges'] or background and line in cfg['disabled']:
            return
        save(STATE/'testing.json',dict(key=digest(line),at=int(time.time())))
        try:
            try:
                result=inspect(line,cancel,timeout=150 if os.name=='nt' else 75)
            except (OSError,RuntimeError,ValueError):
                result=dict(ok=False,at=int(time.time()),target='check.torproject.org',error='Ошибка проверки')
            if not cancel.is_set() and line in load()['bridges']:
                remember(line,result,generation)
                return result
        finally:
            (STATE/'testing.json').unlink(missing_ok=True)


@contextmanager
def watch(cfg, inspect):
    cancel = threading.Event()
    def check():
        previous_transport = None
        while not cancel.is_set():
            health = load('health.json',{})
            current = load()
            rows = [v for v in current['bridges'] if v not in current['disabled']
                    and (current['mode']!='webtunnel' or v.startswith('webtunnel '))
                    and (current['background'] or v in current['automatic']
                         and not health.get(digest(v),{}).get('last_ok'))]
            def age(v):
                row = health.get(digest(v),{})
                if row.get('at',0)>time.time():
                    return 0
                return row.get('next',row.get('at',0)+1800)
            # The source groups fresh bridges by transport. Try another family
            # before waiting on a second bridge of the same kind.
            def priority(line):
                due = age(line)
                repeated = line in current['automatic'] and line.split()[0] == previous_transport
                return due, repeated

            line = min(rows, key=priority, default=None)
            if line and time.time()>=age(line):
                try:
                    result = check_one(line,inspect,cancel,background=True)
                    if result is not None:
                        previous_transport = None if result['ok'] else line.split()[0]
                except (ValueError, OSError, RuntimeError):
                    cancel.wait(15)
            cancel.wait(2)
    thread = threading.Thread(target=check,daemon=True)
    thread.start()
    try:
        yield
    finally:
        cancel.set()
        thread.join()
