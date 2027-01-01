"""D05. Isolated copies only. No running Discord or system proxy required."""
from pathlib import Path
import os
import subprocess
from unittest.mock import patch
import quick_app as q
import win_discord as d
from win_platform import PREFIX

home = Path(os.environ["TEMP"])
assert q.STATE.is_relative_to(home) and q.LOCAL_APPS.is_relative_to(home)
app = q.QGuiApplication([])
q.STATE.mkdir(parents=True, exist_ok=True)
links = {"start": home / "Discord.lnk", "pinned": home / "Pinned.lnk"}
client = d.Binding(home, links)
assert not client.root.exists()
client.root.mkdir()
(client.root / "Discord.exe").touch()
raw = b"[drover]\r\nproxy = socks5://127.0.0.1:9050\r\n; keep\r\n"

def install(version, data):
    folder = client.root / version
    folder.mkdir()
    (folder / "Discord.exe").touch()
    (folder / "version.dll").touch()
    ini = folder / "drover.ini"
    ini.write_bytes(data)
    return ini

a = install("app-1.0.9", raw)
b = install("app-1.0.10", raw)
shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
script = """
$s=New-Object -ComObject WScript.Shell
$l=$s.CreateShortcut($env:LINK)
$l.TargetPath=$env:EXE
$l.Arguments='--processStart Discord.exe'
$l.Save()
"""
subprocess.run([shell,"-NoProfile","-NonInteractive","-Command",script],check=True,timeout=10,
               env=dict(os.environ, LINK=str(links["start"]), EXE=str(client.root/"Discord.exe")))
original = links["start"].read_bytes()
links["pinned"].write_bytes(original)
backend = q.Backend()
backend.discord = client
backend.bindDiscord(True)
assert client.file.read_bytes().startswith(PREFIX)
assert a.read_bytes() == b.read_bytes() == d.configure_ini(raw, q.load()["port"])
c = install("app-1.0.11", a.read_bytes())
links["start"].write_bytes(original)
backend.syncDiscord()
assert links["start"].read_bytes() != original
assert backend.ports("24990", "", "", False, False)
assert all(p.read_bytes() == d.configure_ini(raw,24990) for p in (a,b,c))
backend.undo()
old = q.load()["port"]
assert all(p.read_bytes() == d.configure_ini(raw,old) for p in (a,b,c))
print("D05 Drover, update, port change and undo OK")
real = d.write
def fail_second(path, data):
    if path == b:
        raise PermissionError()
    real(path, data)
with patch.object(d, "write", fail_second):
    assert not backend.ports("24990", "", "", False, False)
assert q.load()["port"] == old and all(p.read_bytes() == d.configure_ini(raw,old) for p in (a,b,c))
b.write_bytes(b"foreign")
backend.bindDiscord(False)
assert b.read_bytes() == b"foreign" and client.file.exists()
b.write_bytes(a.read_bytes())
backend.bindDiscord(False)
assert all(p.read_bytes() == raw for p in (a,b,c)) and not client.file.exists()
print("D05 failure rollback, external edit protection, exact restore OK")

# The updater can copy a bound ini just before the user edits the port.
# The previous generation still holds the original bytes while we rebind.
client.apply(old)
copied = install("app-1.0.12", a.read_bytes())
mode, targets = client.detect()
targets["app-1.0.12"] = targets.pop("app-1.0.12")
with patch.object(client, "detect", return_value=(mode, targets)):
    client.apply(24990)
assert copied.read_bytes() == d.configure_ini(raw, 24990)
client.remove()
assert copied.read_bytes() == raw, "unbinding restored the previous Dare port"

# A version hidden during an update can reappear after a port change.
client.apply(old)
hidden = copied.parent.rename(client.root / "staging")
client.apply(24990)
hidden.rename(copied.parent)
client.apply(24990)
assert copied.read_bytes() == d.configure_ini(raw, 24990), "stale port on restored version"
client.remove()
assert copied.read_bytes() == raw
copied.unlink()
copied.with_name("version.dll").unlink()
client.apply(old)
carried = install("app-1.0.13", a.read_bytes())
client.remove()  # No periodic sync since the client update.
assert carried.read_bytes() == raw, "unbind missed the newly installed version"
carried.unlink()
carried.with_name("version.dll").unlink()
print("D05 overlapping update and port change, dormant version and exact restore OK")
other = raw.replace(b"9050", b"9051")
b.write_bytes(other)
client.apply(old)
ambiguous = install("app-1.0.14", a.read_bytes())
before = ambiguous.read_bytes()
for operation in (lambda: client.apply(24990), client.remove):
    try:
        operation()
        raise AssertionError("ambiguous original must not be guessed")
    except d.Conflict:
        assert client.file.exists() and ambiguous.read_bytes() == before
ambiguous.write_bytes(b"foreign")
client.remove()
assert ambiguous.read_bytes() == b"foreign" and a.read_bytes() == raw and b.read_bytes() == other
ambiguous.unlink()
ambiguous.with_name("version.dll").unlink()
b.write_bytes(raw)
print("D05 ambiguous original refused, unrelated ini retained OK")
links["start"].write_bytes(b"--proxy-server")
try:
    client.apply(old)
    raise AssertionError()
except d.Conflict:
    pass
links["start"].write_bytes(original)
for ini in (a,b,c):
    ini.unlink()
    ini.with_name("version.dll").unlink()
(client.root/"version.dll").touch()
(client.root/"drover.ini").write_bytes(raw)
c.with_name("version.dll").touch()
client.apply(old)
assert (client.root/"drover.ini").read_bytes() == d.configure_ini(raw,old)
client.remove()
assert (client.root/"drover.ini").read_bytes() == raw
for path in (client.root/"version.dll", client.root/"drover.ini", c.with_name("version.dll")):
    path.unlink()
print("D05 shared root configuration and version-specific DLL layout OK")
client.apply(old)
for p in links.values():
    assert "launch_discord.py".encode("utf-16le") in p.read_bytes()
client.remove()
assert all(p.read_bytes() == original for p in links.values())
print("D05 actual Windows links, original bytes restored OK")
import launch_discord
with patch.object(launch_discord, "check_proxy", side_effect=OSError), patch.object(subprocess,"Popen") as spawn:
    try:
        launch_discord.launch(client.root, old)
        raise AssertionError()
    except OSError:
        spawn.assert_not_called()
with patch.object(launch_discord,"check_proxy"), patch.object(subprocess,"Popen") as spawn:
    launch_discord.launch(client.root,old)
    assert spawn.call_args.kwargs["env"]["HTTPS_PROXY"] == f"http://127.0.0.1:{old}"
    assert f"--proxy-server=socks5://127.0.0.1:{old}" in spawn.call_args.args[0][-1]
print("D05 unavailable proxy blocks launch, updater and Chromium use the same port")

# Move the installation, rewrite its stock link and exercise the real shell.
moved = home / "Другой диск" / "Discord Stable"
moved.parent.mkdir()
client.root.rename(moved)
script = """
$ErrorActionPreference='Stop'
$folder=(New-Object -ComObject Shell.Application).Namespace([IO.Path]::GetDirectoryName($env:LINK))
$l=$folder.ParseName([IO.Path]::GetFileName($env:LINK)).GetLink
$l.Path=$env:EXE
$l.Save()
"""
subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", script], check=True,
               env=dict(os.environ, LINK=str(links["start"]), EXE=str(moved/"Discord.exe")))
links["pinned"].unlink()
stock = links["start"].read_bytes()
client.select(moved / "app-1.0.11")
client.apply(old)
assert str(moved).encode("utf-16le") in links["start"].read_bytes()
with patch.object(d, "shortcuts", return_value=links):
    reopened = d.Binding(home)
    assert reopened.root == moved
    reopened.remove()
assert links["start"].read_bytes() == stock
print("Dare 0.6.1 custom Discord folder, shell arguments and rollback OK")

# Real .lnk files with blank arguments, plus one stale pinned shortcut.
links["pinned"].write_bytes(original)
(moved/"Update.exe").touch()
for target, args, mode in [
    ("Discord.exe", "", "direct"),
    ("app-1.0.11/Discord.exe", "", "app"),
    ("Update.exe", '--processStart "Discord.exe"', "update"),
]:
    subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command",
                    script.replace("$l.Save()", "$l.Arguments=[string]$env:ARGS; $l.Save()")],
                   env=dict(os.environ, LINK=str(links["start"]), EXE=str(moved/target), ARGS=args),
                   check=True, timeout=10)
    stock = links["start"].read_bytes()
    client.apply(old)
    assert ('" '+mode).encode("utf-16le") in links["start"].read_bytes()
    assert links["pinned"].read_bytes() == original and "панель задач" in client.warning
    with patch.object(launch_discord, "check_proxy"), patch.object(subprocess, "Popen") as spawn:
        launch_discord.launch(moved,old,mode)
        command = spawn.call_args.args[0]
        assert ("--processStart" in command) == (mode == "update")
        assert command[0] == (moved / ("app-1.0.14/Discord.exe" if mode == "app" else target))
        assert f"--proxy-server=socks5://127.0.0.1:{old}" in " ".join(command[1:])
    client.remove()
    assert links["start"].read_bytes() == stock and links["pinned"].read_bytes() == original
print("Direct, versioned, updater and stale pinned links OK")

# A regenerated stock link differs byte-for-byte even when its path is unchanged.
links["pinned"].unlink()
client.apply(old)
links["start"].write_bytes(stock)
def recreate(arguments):
    subprocess.run([shell,"-NoProfile","-NonInteractive","-Command",
                    script.replace("$l.Save()", "$l.Description='Updated'; $l.Arguments=[string]$env:ARGS; $l.Save()")],
                   env=dict(os.environ,LINK=str(links["start"]),EXE=str(moved/"Discord.exe"),ARGS=arguments),
                   check=True,timeout=10)
recreate("--foreign")
foreign=links["start"].read_bytes()
try:
    client.apply(old)
    raise AssertionError("unexpected arguments accepted")
except d.UnsupportedLink:
    assert links["start"].read_bytes()==foreign
recreate("")
updated=links["start"].read_bytes()
client.apply(old)
assert links["start"].read_bytes()!=updated
client.remove()
assert links["start"].read_bytes()==updated
print("Regenerated stock Discord link adopted, external arguments rejected, exact restore OK")
