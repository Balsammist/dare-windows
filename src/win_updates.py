"""Background release discovery. No network traffic until the setup wizard is closed."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from PySide6.QtCore import QObject, Property, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication
from model import STATE, save, load
from apply_update import WORK
import update_client as api

ROOT=Path(__file__).resolve().parent
from win_install import writable_app
APP=writable_app(ROOT,STATE)
CACHE=STATE/'update-cache'
PREFS='updates.json'
INTERVAL=30*60


def safe_dir(path):
    return not (path.is_symlink() or path.is_junction())


def prepare(info,archive,player,env):
    APP.mkdir(parents=True,exist_ok=True)
    if not safe_dir(APP):
        raise OSError('linked update directory')
    if APP!=ROOT.parent:
        (APP/'base.path').write_text(str(ROOT.parent),encoding='utf8')
    work=APP/WORK
    if work.exists() or not safe_dir(work):
        raise OSError('previous transaction')
    if api.decode(info['signed'])['sha256']!=info['sha256']:
        raise ValueError('signature')
    work.mkdir(mode=0o700)
    try:
        host=work/'host'
        binary=host/'bin'
        binary.mkdir(parents=True)
        for item in (ROOT/'bin').iterdir():
            if item.is_file() and item.suffix in {'.exe','.dll','.pyd','._pth','.zip'}:
                shutil.copyfile(item,binary/item.name)
        for name in ('apply_update.py','update_client.py','update_signature.py','update.pub','win_player.py'):
            shutil.copyfile(ROOT/name,host/name)
        (work/'manifest').write_bytes(info['signed'])
        shutil.copyfile(archive,work/'app.zip')
        if player:
            shutil.copyfile(player,work/'player.zip')
        args=[binary/'pythonw.exe','-I','-B','-X','utf8']
        subprocess.run([*args,'-c','import apply_update,update_signature; update_signature.verify'],cwd=host,
                       env=env,check=True,timeout=12)
        subprocess.Popen([*args,host/'apply_update.py',str(os.getpid())],cwd=host,env=env,
                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    except Exception:
        shutil.rmtree(work,ignore_errors=True)
        raise


class Updates(QObject):
    changed=Signal()
    done=Signal(object)
    progress=Signal(str)

    def __init__(self,parent,local_apps):
        super().__init__(parent)
        self.local_apps=local_apps
        self.prefs={}
        try:
            prefs=load(PREFS,{})
            if not isinstance(prefs,dict) or prefs.get('schema',0) not in (0,1):
                raise ValueError('unknown preferences')
            self.prefs=prefs
            self.auto=prefs.get('auto',True) is True
            self.preview=prefs.get('preview',False) is True
            self.last=int(prefs.get('last',0))
            if not 0<=self.last<=time.time():
                self.last=0
        except (OSError,ValueError,AttributeError,TypeError):
            self.prefs=None
            self.auto,self.preview,self.last=False,False,0
        self.info=self.archive=self.player=None
        self.phase='idle'
        self.message='' if self.prefs is not None else 'Не удалось прочитать настройки обновлений. Файл сохранён без изменений.'
        self.cancel=threading.Event()
        self.done.connect(self.finish)
        self.progress.connect(self.show)
        self.next_attempt=0
        self.window=None
        self.timer=QTimer(self,interval=30000)
        self.timer.timeout.connect(self.periodic)

    def start(self,window):
        self.window=window
        work=APP/WORK
        if safe_dir(work) and (work/'host/apply_update.py').is_file():
            if os.environ.pop('DARE_UPDATED',None)=='1':
                (work/'ready').touch()
                self.message='Обновление установлено.'
            elif (work/'failed').exists():
                self.message='Обновление не установлено. Запущена предыдущая версия.'
            QTimer.singleShot(5000,self.cleanup)
        if self.prefs is not None and 'schema' not in self.prefs and (STATE/PREFS).exists():
            self.persist()
        self.timer.start()
        QTimer.singleShot(20000,self.periodic)

    @Slot()
    def cleanup(self):
        work=APP/WORK
        if not safe_dir(work):
            return
        success=(work/'finished').exists() and (work/'ready').exists()
        failed=(work/'failed').exists() and not (work/'old/runtime').exists()
        if not success and not failed:
            return
        if success and safe_dir(CACHE):
            try:
                info=api.decode((work/'manifest').read_bytes())
                for key in ('sha256','player'):
                    (CACHE/(info[key]+'.part')).unlink(missing_ok=True)
            except (OSError,ValueError,KeyError):
                pass
        shutil.rmtree(work,ignore_errors=True)

    def persist(self):
        try:
            if self.prefs is None:
                raise OSError('unknown preferences')
            data=dict(self.prefs,schema=1,auto=self.auto,preview=self.preview,last=self.last)
            if 'schema' not in self.prefs and (STATE/PREFS).exists():
                save(STATE/'updates-v0.backup.json',self.prefs)
            save(STATE/PREFS,data)
            self.prefs=data
        except OSError:
            self.message='Не удалось сохранить настройки обновлений.'
        self.changed.emit()

    @Property('QVariantMap',notify=changed)
    def state(self):
        info=self.info or {}
        size=info.get('size',0)+(info.get('playerSize',0) if info.get('playerChanged') else 0)
        return dict(commit=api.COMMIT[:8],auto=self.auto and not self.preview,preview=self.preview,phase=self.phase,message=self.message,
                    last=time.strftime('%d.%m.%Y %H:%M',time.localtime(self.last)) if self.last else '',
                    version=info.get('version',''),notes=info.get('notes',''),
                    size=f'{size/1048576:.1f} МиБ',player=info.get('playerChanged',False),
                    busy=self.phase in ('checking','loading','applying'))

    @Slot(str,bool)
    def option(self,key,value):
        if self.state['busy']:
            return
        if key=='auto':
            self.auto=value
        elif key=='preview':
            self.preview=value
            self.info=self.archive=self.player=None
            self.phase='idle'
            self.message=''
            self.last=self.next_attempt=0
        self.persist()

    @Slot()
    def periodic(self):
        if (self.auto and not self.preview and self.window and not self.window.property('welcoming') and
                time.time()>=max(self.last+INTERVAL,self.next_attempt) and self.phase in ('idle','error','available')):
            self.check(False)

    def port(self):
        b=self.parent()
        if b.runner:
            if b.current.get('phase')!='online':
                raise ValueError('connecting')
            port=b.visible.get('port')
            if not port:
                raise ValueError('port')
            return port
        return None

    @Slot(str)
    def show(self,message):
        self.message=message
        self.changed.emit()

    @Slot(object)
    def finish(self,fn):
        fn()

    def run(self,fn,success,retry,port):
        self.cancel.clear()
        def work():
            try:
                result=fn()
            except api.PendingBuild as e:
                reason=f'dev · {e} — подписанная сборка для этого коммита пока недоступна.'
            except InterruptedError:
                reason='Загрузка приостановлена. Можно продолжить.'
            except (ValueError,KeyError,TypeError):
                reason='Не удалось проверить выпуск. Проверьте подпись, версию и целостность пакета.'
            except Exception as e:
                reason=('Недостаточно места на диске.' if str(e)=='space'
                        else 'GitHub ограничил доступ. Повторите попытку позже или используйте установщик Dare.' if getattr(e,'code',0) in (403,429)
                        else 'GitHub недоступен через Dare. Проверьте соединение или смените маршрут.' if port
                        else 'Не удалось связаться с GitHub. Для обновления нужен доступ в интернет. Подключите Dare и повторите попытку.')
                if str(e)!='space':
                    import socket, ssl
                    cause=getattr(e,'reason',e)
                    code=getattr(e,'code',None)
                    detail=(f'HTTP {code}' if code else 'истекло время ожидания' if isinstance(cause,TimeoutError)
                            else 'ошибка TLS' if isinstance(cause,ssl.SSLError)
                            else 'ошибка DNS' if isinstance(cause,socket.gaierror) else 'ошибка соединения')
                    reason+=f' ({detail}, '+('через Dare' if port else 'через сеть Windows')+')'
            else:
                self.done.emit(lambda:success(result))
                return
            def failed():
                self.phase=retry
                self.show(reason)
            self.done.emit(failed)
        threading.Thread(target=work,daemon=True).start()

    @Slot(bool)
    def check(self,manual=True):
        if (self.preview and not manual) or self.state['busy'] or self.phase=='ready':
            return
        try:
            port=self.port()
        except ValueError:
            if manual:
                self.show('Нет рабочего подключения. Дождитесь соединения Dare и повторите попытку.')
            return
        self.next_attempt=time.time()+INTERVAL
        previous=(self.info or {}).get('version')
        self.phase='checking'
        self.show('Проверяем '+('dev' if self.preview else 'выпуски')+' на GitHub '+('через Dare…' if port else 'через сеть Windows…'))
        def success(info):
            self.last=int(time.time())
            self.info=info
            self.phase='available' if info else 'idle'
            self.message='Доступна версия '+info['version'] if info else ('Установлен последний коммит dev.' if self.preview else 'Новых стабильных версий нет.')
            self.persist()
            if info and info['version']!=previous and not manual:
                self.parent().notice.emit(self.message+' Откройте настройки Dare.')
        self.run(lambda:api.check(port,self.preview),success,'available' if self.info else 'error',port)

    @Slot()
    def fetch(self):
        if self.phase!='available' or not self.info:
            return
        if self.parent().modules.active:
            self.show('Дождитесь установки модуля.')
            return
        try:
            port=self.port()
        except ValueError:
            self.show('Нет рабочего подключения. Дождитесь соединения Dare и повторите попытку.')
            return
        self.phase='loading'
        info=self.info
        if (APP/'runtime/player').exists():
            info['playerChanged']=json.loads((ROOT/'modules.json').read_text('utf8'))['player']['hash']!=info['player']
        source=self.parent().modules.source
        self.show('Подготовка загрузки…')
        def work():
            APP.mkdir(parents=True,exist_ok=True)
            if shutil.disk_usage(APP).free<info['size']+350*1024**2+2*info['playerSize']*int((APP/'runtime/player').exists()):
                raise OSError('space')
            archive=api.download(info,CACHE,port,lambda p:self.progress.emit(f'Dare · {p}%'),self.cancel)
            player=None
            if info['playerChanged']:
                from module_transfer import download, RELEASE
                player=CACHE/(info['player']+'.part')
                download((source or info.get('modulesUrl') or RELEASE).rstrip('/')+'/Dare-player.zip',player,info['playerSize'],
                         lambda p:self.progress.emit(f'Проверка YouTube · {p}%'),self.cancel,port,segmented=not source)
                if api.digest(player)!=info['player']:
                    player.unlink(missing_ok=True)
                    raise ValueError('player')
            return archive,player
        def success(paths):
            self.archive,self.player=paths
            self.phase='ready'
            self.show('Загрузка завершена. Подпись и SHA-256 проверены.')
        self.run(work,success,'available',port)

    @Slot()
    def pause(self):
        self.cancel.set()

    @Slot()
    def apply(self):
        if self.phase!='ready':
            return
        b=self.parent()
        if b.runner or (b.tunnel and b.tunnel.busy) or b.modules.active or b.profileBusy or b.batch or b.task or b.fetching:
            self.show('Отключите Dare и дождитесь завершения текущих операций.')
            return
        self.phase='applying'
        self.show('Подготовка к перезапуску…')
        env=dict(os.environ,LOCALAPPDATA=str(self.local_apps))
        for key in ('QT_PLUGIN_PATH','QML_IMPORT_PATH','PYTHONHOME','PYTHONPATH'):
            env.pop(key,None)
        try:
            prepare(self.info,self.archive,self.player,env)
        except Exception:
            self.phase='ready'
            self.show('Не удалось подготовить обновление. Проверьте доступ к папке и свободное место.')
            return
        QApplication.quit()

