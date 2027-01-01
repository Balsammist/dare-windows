"""Run outside runtime after the parent exits. Keep Data and uninstaller in place."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zipfile

from update_client import decode, digest, version, VERSION

FILES=('runtime','Dare.exe','README.md','LICENSE','THIRD_PARTY.md')
WORK='.dare-update'


def unpack(path, info, target):
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=info['sha256']:
            raise ValueError('digest')
        f.seek(0)
        with zipfile.ZipFile(f) as archive:
            seen=set()
            entries=archive.infolist()
            if len(entries)>12000 or sum(i.file_size for i in entries)>1024**3:
                raise ValueError('size')
            if shutil.disk_usage(target.parent).free<sum(i.file_size for i in entries)+32*1024**2:
                raise OSError('space')
            for item in entries:
                name=item.filename
                parts=name.split('/')
                if (len(parts)<2 or parts[0]!='Dare' or parts[1] not in (*FILES,'portable.flag')
                        or ('/' in name[5:] and parts[1]!='runtime') or '\\' in name or ':' in name
                        or any(p in ('','.','..') or p.endswith((' ','.')) or os.path.isreserved(p) for p in parts)
                        or name.casefold() in seen or (item.external_attr>>16)&0o170000==0o120000):
                    raise ValueError('path')
                seen.add(name.casefold())
                destination=target.joinpath(*parts[1:])
                destination.parent.mkdir(parents=True,exist_ok=True)
                with archive.open(item) as src,destination.open('xb') as dst:
                    shutil.copyfileobj(src,dst,1024**2)
    if not all((target/n).exists() for n in FILES) or not (target/'runtime/bin/pythonw.exe').is_file():
        raise ValueError('payload')
    marker=target/'runtime/VERSION'
    if not marker.is_file() or marker.read_text('ascii').strip()!=info['version']:
        raise ValueError('version')


def wait_for_exit(pid):
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    k.OpenProcess.restype=ctypes.c_void_p
    handle=k.OpenProcess(0x100000,False,pid)
    if not handle:
        if ctypes.get_last_error()==87:
            return
        raise OSError('process')
    try:
        if k.WaitForSingleObject(ctypes.c_void_p(handle),60000)!=0:
            raise TimeoutError
    finally:
        k.CloseHandle(ctypes.c_void_p(handle))


def move(src,dst):
    for i in range(30):
        try:
            src.rename(dst)
            return
        except PermissionError:
            if i==29:
                raise
            time.sleep(.2)


def swap(app, staged, backup, start):
    backup.mkdir()
    operations=[]
    def replace(src,dst):
        move(src,dst)
        operations.append((dst,src))
    try:
        for name in FILES:
            existing=app/name
            if existing.is_symlink() or existing.is_junction():
                raise ValueError('linked')
            if existing.exists():
                replace(existing,backup/name)
            replace(staged/name,existing)
        start()
    except Exception:
        for src,dst in reversed(operations):
            move(src,dst)
        raise


def launch(app,work):
    # Run the actual GUI with the same isolated Python flags as the launcher.
    runtime=app/'runtime'
    proc=subprocess.Popen([runtime/'bin/pythonw.exe','-I','-B','-X','utf8',runtime/'preview.py'],
                          cwd=runtime,env=dict(os.environ,DARE_UPDATED='1'))
    for _ in range(600):
        if (work/'ready').exists():
            return
        if proc.poll() is not None:
            raise RuntimeError('startup')
        time.sleep(.2)
    # Never terminate an interactive password prompt. Preserve rollback files.
    raise TimeoutError('unconfirmed')


def install(app,work):
    info=decode((work/'manifest').read_bytes())
    if version(info['version'])<=version(VERSION):
        raise ValueError('downgrade')
    stage=work/'new'
    unpack(work/'app.zip',info,stage)
    old=app/'runtime/player'
    if old.exists():
        from win_player import verify, unpack as unpack_player
        expected=json.loads((stage/'runtime/player.json').read_text())
        dest=stage/'runtime/player'
        if (work/'player.zip').exists():
            if digest(work/'player.zip')!=info['player']:
                raise ValueError('player')
            dest.mkdir()
            unpack_player(work/'player.zip',dest,expected)
        else:
            verify(old,expected)
            shutil.copytree(old,dest)
        verify(dest,expected)
    def start():
        try:
            launch(app,work)
        except TimeoutError:
            # An active GUI may still be waiting for a password.
            (work/'pending').touch()
    swap(app,stage,work/'old',start)
    if not (app/'portable.flag').exists():
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r'Software\Microsoft\Windows\CurrentVersion\Uninstall\DareModular',0,
                    winreg.KEY_READ|winreg.KEY_SET_VALUE) as key:
                if Path(winreg.QueryValueEx(key,'InstallLocation')[0])==app:
                    winreg.SetValueEx(key,'DisplayVersion',0,winreg.REG_SZ,info['version'])
        except OSError:
            pass


def main():
    work=Path(__file__).resolve().parent.parent
    if work.name!=WORK or len(sys.argv)!=2:
        return 2
    wait_for_exit(int(sys.argv[1]))
    try:
        install(work.parent,work)
    except Exception:
        (work/'failed').touch()
        app=work.parent
        if not (app/'Dare.exe').is_file() and (app/'base.path').is_file():
            app=Path((app/'base.path').read_text('utf8'))
        if (app/'Dare.exe').is_file():
            subprocess.Popen([app/'Dare.exe'],cwd=app)
        return 1
    (work/'finished').touch()
    return 0


if __name__=='__main__':
    sys.exit(main())

