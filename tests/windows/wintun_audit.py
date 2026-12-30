"""Compare the installed x64 driver to the embedded copy, with cache-only Authenticode."""
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import os
from pathlib import Path
import sys
import uuid


class FileInfo(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("path", wt.LPCWSTR), ("handle", wt.HANDLE), ("subject", wt.LPVOID)]


class TrustData(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("policy", wt.LPVOID), ("client", wt.LPVOID),
                ("ui", wt.DWORD), ("revocation", wt.DWORD), ("choice", wt.DWORD),
                ("file", ct.POINTER(FileInfo)), ("action", wt.DWORD), ("state", wt.HANDLE),
                ("url", wt.LPWSTR), ("flags", wt.DWORD), ("context", wt.DWORD), ("signature", wt.LPVOID)]


def verify(path):
    target = FileInfo(ct.sizeof(FileInfo), str(path))
    # WTD_CACHE_ONLY_URL_RETRIEVAL, WTD_REVOCATION_CHECK_NONE.
    data = TrustData(size=ct.sizeof(TrustData), ui=2, choice=1, file=ct.pointer(target), flags=0x1010)
    action = uuid.UUID("00AAC56B-CD44-11D0-8CC2-00C04FC295EE").bytes_le
    check = ct.WinDLL("wintrust").WinVerifyTrust
    check.argtypes = [wt.HWND, ct.c_char_p, ct.POINTER(TrustData)]
    return check(-1, action, ct.byref(data)) & 0xffffffff


def audit(runtime):
    binary = (runtime/"mihomo.exe").read_bytes()
    store = Path(os.environ["SystemRoot"])/"System32/DriverStore/FileRepository"
    for path in store.glob("wintun.inf_amd64_*/wintun.sys"):
        driver = path.read_bytes()
        if driver in binary:
            code = verify(path)
            print("Wintun embedded match", hashlib.sha256(driver).hexdigest(), "WinVerifyTrust", hex(code))
            if not code:
                return
    raise RuntimeError("Missing or unverified driver")


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
