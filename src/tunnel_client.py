"""Only an explicit GTK action can request a system authorization."""
import os
from pathlib import Path
import socket
import subprocess


def endpoint(pid):
    session=subprocess.check_output(['loginctl','show-user',str(os.getuid()),'-p','Display','--value'],
                                    timeout=4,text=True).strip()
    if not session.isdecimal() or pid<=1:
        raise ValueError('session')
    instance=f'{pid}-{session}'
    return 'dare-tun@'+instance+'.service',Path('/run/dare-tun-'+instance)/'control'


def authorize():
    pid=int(subprocess.check_output(['systemctl','--user','show','dare.service','-p','MainPID','--value'],timeout=4))
    unit,path=endpoint(pid)
    if not path.is_socket():
        subprocess.run(['systemctl','--system','start',unit],check=True,timeout=120)
    if not path.is_socket():
        raise RuntimeError('session')


def command(port,core=0):
    try:
        _,path=endpoint(os.getppid())
        with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as client:
            client.settimeout(15)
            client.connect(str(path))
            client.sendall(f'{port} {core}'.encode())
            return client.recv(16)==b'OK'
    except (ValueError,OSError,subprocess.SubprocessError):
        return False
