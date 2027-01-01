"""Run with packaged python and fresh LOCALAPPDATA below TEMP, no network."""
import os
from pathlib import Path
from unittest.mock import patch
import quick_app as q
import win_discord as d
from win_platform import PREFIX

home=q.LOCAL_APPS
assert home.is_relative_to(Path(os.environ["TEMP"])) and not home.exists()
q.STATE.mkdir(parents=True)
app=q.QGuiApplication([])
root=home/"Discord"
folder=root/"app-1.0.42"
folder.mkdir(parents=True)
for exe in (root/"Discord.exe",folder/"Discord.exe",folder/"version.dll"):
    exe.touch()
ini=folder/"drover.ini"
ini.write_bytes(b"[drover]\r\nproxy = socks5://127.0.0.1:9050\r\n")
links={key:home/(key+".lnk") for key in ("start","pinned","programs")}
stock=b"stock"
stale="old runtime/launch_discord.py".encode("utf-16le")
def row(before,after):
    return dict(before=d.encode(before),after=d.encode(after))
old=home/"Dare Quick/Dare"/d.BACKUP
old.parent.mkdir(parents=True)
old_ini=ini.read_bytes()
bound=d.configure_ini(old_ini,24180)
legacy=dict(files={"start":row(stock,stale),"pinned":row(stock,stale),
                   folder.name:row(old_ini,bound)})
for key,path in links.items():
    path.write_bytes(stale if key!="programs" else stock)
ini.write_bytes(bound)
b=d.Binding(home,links)
for broken in (b"{}",PREFIX+b"invalid"):
    old.write_bytes(broken)
    assert not b.legacy()
q.save(old,legacy)
assert old.read_bytes().startswith(PREFIX)
with patch.object(d,"STATE",home/"portable"):
    assert not b.legacy()
with patch.object(d,"shortcuts",return_value=links),patch.object(d,"configure_link",return_value=b"new") as configure:
    backend=q.Backend()
    with patch.object(d,"write",side_effect=PermissionError):
        backend.syncDiscord()
        assert not b.file.exists() and links["start"].read_bytes()==stale
    backend.syncDiscord()
    assert backend.discordTimer.isActive() and backend.discordInfo["bound"]
    assert all(p.read_bytes()==b"new" for p in links.values())
    configure.reset_mock()
    backend.syncDiscord()
    configure.assert_not_called()
    links["start"].write_bytes(stock)
    backend.syncDiscord()
    assert links["start"].read_bytes()==b"new"
    b.apply(25280)
    assert ini.read_bytes()==d.configure_ini(old_ini,25280)
    b.remove()
    assert not b.legacy() and ini.read_bytes()==old_ini
    assert all(p.read_bytes()==stock for p in links.values())
    backend.syncDiscord()
    assert not b.file.exists()
print("D05 legacy migration, corrupt DPAPI, portable isolation, failure retry, timer, reset, port and opt-out OK")
