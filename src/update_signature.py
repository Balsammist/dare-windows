"""Ed25519 via the OpenSSL 3 provider shipped alongside Python."""
import ctypes as c
from pathlib import Path
import sys

P, S, B = c.c_void_p, c.c_size_t, c.c_char_p

def evp(name, result, *args):
    library = c.CDLL(str(Path(sys.executable).with_name('libcrypto-3.dll')))
    fn = getattr(library, 'EVP_'+name)
    fn.restype, fn.argtypes = result, args
    return fn

def verify(message, signature):
    public = bytes.fromhex(Path(__file__).with_name('update.pub').read_text('ascii').strip())
    if len(public)!=32 or len(signature)!=64:
        raise ValueError('signature')
    key=evp('PKEY_new_raw_public_key_ex',P,P,B,B,B,S)(None,b'ED25519',None,public,len(public))
    ctx=evp('MD_CTX_new',P)()
    try:
        if not key or not ctx or evp('DigestVerifyInit',c.c_int,P,P,P,P,P)(ctx,None,None,None,key)!=1:
            raise ValueError('provider')
        if evp('DigestVerify',c.c_int,P,B,S,B,S)(ctx,signature,len(signature),message,len(message))!=1:
            raise ValueError('signature')
    finally:
        evp('MD_CTX_free',None,P)(ctx)
        evp('PKEY_free',None,P)(key)

