"""Windows user-session primitives. No privileged operations."""
import ctypes as ct
from ctypes import wintypes as wt
import msvcrt
import os
from pathlib import Path
import time

STATE = Path(os.environ['LOCALAPPDATA'])/'Dare'
PROTECTED = {'warp-draft.json','settings.json','working.json','previous.json','before-recovery.json','discord-binding.json',
             'settings.pre-050.json','candidate.json','verified-bridges.json','key','registration.json'}
PREFIX = b'Dare-DPAPI-1\0'
crypt = ct.WinDLL('crypt32', use_last_error=True)
kernel = ct.WinDLL('kernel32', use_last_error=True)


class Blob(ct.Structure):
    _fields_ = [('size',wt.DWORD),('data',ct.c_void_p)]


for call in (crypt.CryptProtectData,crypt.CryptUnprotectData):
    call.argtypes = (ct.POINTER(Blob),ct.c_void_p,ct.c_void_p,ct.c_void_p,
                     ct.c_void_p,wt.DWORD,ct.POINTER(Blob))
    call.restype = wt.BOOL
kernel.LocalFree.argtypes = (ct.c_void_p,)
kernel.LocalFree.restype = ct.c_void_p


def transform(data, encrypt):
    buf = ct.create_string_buffer(data)
    source = Blob(len(data),ct.addressof(buf))
    result = Blob()
    call = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    # UI forbidden, current user scope. Never fall back to writing plaintext.
    try:
        if not call(ct.byref(source),None,None,None,None,1,ct.byref(result)):
            raise ct.WinError(ct.get_last_error())
        return ct.string_at(result.data,result.size)
    finally:
        ct.memset(source.data,0,source.size)
        if result.data:
            ct.memset(result.data,0,result.size)
            kernel.LocalFree(result.data)


def sensitive(path):
    return path.name in PROTECTED or (path.name=='candidate.conf' and path.is_relative_to(STATE/'devices'))


def protect(path,data):
    if sensitive(path) and (STATE/'portable.key').is_file() and path.is_relative_to(STATE):
        from portable_profile import seal
        return seal(data)
    if sensitive(path):
        return PREFIX+transform(data,True)
    return data


def reveal(path,data):
    if sensitive(path) and (STATE/'portable.key').is_file() and path.is_relative_to(STATE):
        from portable_profile import open_record
        return open_record(data)
    if sensitive(path) and data.startswith(PREFIX):
        return transform(data[len(PREFIX):],False)
    return data


kernel.LockFile.argtypes=(wt.HANDLE,wt.DWORD,wt.DWORD,wt.DWORD,wt.DWORD)
kernel.LockFile.restype=wt.BOOL


def file_lock(stream, blocking=True, offset=0):
    # CPython's embedded CRT can return errno=0 for a contested byte.
    # GetLastError distinguishes contention from actual filesystem errors.
    handle=msvcrt.get_osfhandle(stream.fileno())
    while not kernel.LockFile(handle,offset & 0xffffffff,offset >> 32,1,0):
        code=ct.get_last_error()
        if code!=33:  # ERROR_LOCK_VIOLATION
            raise ct.WinError(code)
        if not blocking:
            raise BlockingIOError('busy')
        time.sleep(.05)


def replace_state(source, target):
    # Windows denies replacement while a reader or file scanner holds a
    # handle without FILE_SHARE_DELETE. Never truncate the previous version.
    delays=(.005,.01,.02,.04,.08,.16,.32,.5)
    for delay in delays:
        try:
            os.replace(source,target)
            return
        except PermissionError as exc:
            if exc.winerror not in (5,32,33):
                raise
            time.sleep(delay)
    os.replace(source,target)


def supervised(root,args):
    """Pass the fully quoted child command to the x64 job owner."""
    import subprocess
    path = Path(args[0])
    if not path.is_absolute():
        raise ValueError('absolute executable required')
    if not path.suffix:
        path = path.with_suffix('.exe')
    cmd = subprocess.list2cmdline([path,*args[1:]])
    return [root/'supervise.exe',str(os.getpid()),path,cmd]


def wireguard_keypair():
    """Use CPython's packaged OpenSSL 3 provider for a fresh X25519 key pair."""
    import base64
    lib=ct.CDLL(str(Path(__file__).resolve().parent/'bin/libcrypto-3.dll'))
    generate=lib.EVP_PKEY_Q_keygen
    generate.argtypes=(ct.c_void_p,ct.c_char_p,ct.c_char_p)
    generate.restype=ct.c_void_p
    lib.EVP_PKEY_free.argtypes=(ct.c_void_p,)
    lib.EVP_PKEY_free.restype=None
    handle=generate(None,None,b'X25519')
    if not handle:
        raise RuntimeError('OpenSSL provider')
    raw=(ct.c_ubyte*32)()
    def read(getter):
        getter.argtypes=(ct.c_void_p,ct.c_void_p,ct.POINTER(ct.c_size_t))
        getter.restype=ct.c_int
        size=ct.c_size_t(len(raw))
        if getter(handle,raw,ct.byref(size))!=1 or size.value!=len(raw):
            raise RuntimeError('OpenSSL key export')
        return base64.b64encode(raw)
    try:
        return read(lib.EVP_PKEY_get_raw_private_key),read(lib.EVP_PKEY_get_raw_public_key).decode('ascii')
    finally:
        ct.memset(raw,0,len(raw))
        lib.EVP_PKEY_free(handle)
