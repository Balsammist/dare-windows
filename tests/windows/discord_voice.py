"""Discord voice binding. No real Discord or network required."""
import os
from pathlib import Path
from unittest.mock import patch
import quick_app as q
import win_discord as d

home=q.LOCAL_APPS
assert home.is_relative_to(Path(os.environ['TEMP'])) and not home.exists()
q.STATE.mkdir(parents=True)
for nl in (b"\n",b"\r\n"):
    raw=nl.join((b"[drover]",b"proxy = http://127.0.0.1:1080"))
    for suffix in (b"",nl,nl+b"Proxy-UDP = 0 ; keep"+nl,nl+b"proxy-udp=1"):
        sample=raw+suffix
        result=d.configure_ini(sample,24180,voice=True)
        assert result.lower().count(b"proxy-udp")==1
        assert d.configure_ini(result,24180,voice=True)==result
        assert b"proxy-udp = 1" in result.lower() or b"proxy-udp=1" in result
        assert b"keep" not in suffix or b"; keep" in result
    for suffix in (b"proxy-udp=invalid",b"proxy-udp=0\nproxy-udp=1"):
        try:d.configure_ini(raw+nl+suffix,24180,voice=True)
        except d.Conflict:pass
        else:raise AssertionError("ambiguous UDP")
b=d.Binding(home,{"programs":home/"Discord.lnk"})
app=b.root/"app-1.0.123"
app.mkdir(parents=True)
b.links["programs"].write_bytes(b"stock")
for path in (app,b.root):
    (path/"Discord.exe").touch()
    (path/"version.dll").touch()
    (path/"drover.ini").write_bytes(raw)
with patch.object(d,"configure_link",return_value=b"bound"),patch.object(d,"version",return_value="0.11"):
    for port in (24180,25180):
        b.apply(port)
        for path in (app,b.root):
            assert (path/"drover.ini").read_bytes()==d.configure_ini(raw,port,voice=True)
    b.remove()
    for path in (app,b.root):
        assert (path/"drover.ini").read_bytes()==raw
print("Voice defaults, LF/CRLF, comments, duplicate rejection, root and app INIs, port changes, restore OK")
