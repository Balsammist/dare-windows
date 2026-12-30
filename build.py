"""Assemble the portable app from an unpacked release and this checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import os
import shutil
import zipfile

ZIP_LEVEL = 7
root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("base", type=Path, help="unpacked 0.5.0 folder containing Dare.exe")
parser.add_argument("out", type=Path, help="new directory")
parser.add_argument("--wheels", type=Path, help="pinned QR wheels when upgrading a 0.5.0 base")
parser.add_argument("--split-player", action="store_true", help="also produce offline Lite and player ZIPs")
parser.add_argument("--clang", type=Path, help="optional LLVM-MinGW clang.exe to rebuild launchers")
args = parser.parse_args()
out = args.out.resolve()
app = out / "Dare"
files = []
destinations = set()


def reserve(relative):
    # Reject collisions before writing, including case aliases on Windows.
    path = Path(relative)
    if (path.is_absolute() or path.drive or "\\" in relative or path.as_posix() != relative
            or any(p in ("", ".", "..") or ":" in p or p.endswith((" ", "."))
                   for p in relative.split("/")) or relative.casefold() in destinations):
        raise ValueError("Invalid or duplicate package path")
    destinations.add(relative.casefold())
    files.append(app / path)


def sources():
    source = root / "src"
    for key in (root / "native/app-files.txt").read_text(encoding="utf-8").splitlines():
        reserve("runtime/" + key)
        path = source / key
        if (path.suffix not in (".py", ".mjs", ".json", ".svg", ".qml") or not path.is_file()
                or path.is_symlink() or path.resolve() != path):
            raise ValueError("Missing or redirected app source: " + key)
        yield path, "runtime/" + key


def copy(path, relative):
    dst = app / relative
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, dst)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build_label(version):
    # No Git dependency in the delivered app. Archives without .git remain identifiable.
    if not (root / ".git").exists():
        return version
    def git(*args):
        return subprocess.check_output(["git", "-C", root, *args], timeout=15).strip()
    commit = git("rev-parse", "--short=7", "HEAD").decode("ascii")
    if not re.fullmatch("[0-9a-f]{7,64}", commit):
        raise ValueError("Invalid commit")
    dirty = git("status", "--porcelain", "--untracked-files=normal", "--",
                "src", "native", "build.py", "GUIDE.md", "THIRD_PARTY.md", "LICENSE")
    return version + " " + commit + (" dirty" if dirty else "")


inputs = list(sources())
for source, name in [("GUIDE.md", "README.md"), ("LICENSE", "LICENSE"),
                     ("THIRD_PARTY.md", "THIRD_PARTY.md")]:
    reserve(name)
    if (root / source).resolve() != root / source:
        raise ValueError("Redirected documentation: " + source)
    inputs.append((root / source, name))
runtime = []
for line in (root / "native/runtime.sha256").read_text(encoding="utf-8").splitlines():
    sha, name = line.split("  ", 1)
    if not re.fullmatch("[0-9a-f]{64}", sha) or not (name == "Dare.exe" or name.startswith("runtime/")):
        raise ValueError(name)
    reserve(name)
    runtime.append((sha, name))

def qr_files(folder):
    wheels = {
        "zxing_cpp-3.2.3-cp312-abi3-win_amd64.whl":
            "7b80a825bd22358c9d087626cbe31c107163a23be4324192525704983cd7bab9",
        "pyside6_addons-6.12.1-cp310-abi3-win_amd64.whl":
            "14c5264550e47d0a0647cee989bb1568021c37c8cec976c39a492a14e9ca2bb7",
        "pyside6_essentials-6.12.1-cp310-abi3-win_amd64.whl":
            "b5b31abbf2d5c64e8b756d81b198744ef62b0a3c47f0e33ca87523fdd369a9ea",
    }
    result = {}
    for wheel, sha in wheels.items():
        path = folder / wheel
        if digest(path) != sha:
            raise ValueError("Bad wheel " + wheel)
        with zipfile.ZipFile(path) as pkg:
            for key in pkg.namelist():
                name = "runtime/bin/" + key
                if name.casefold() in destinations and (key.startswith("zxing") or key in {
                    "PySide6/QtMultimedia.pyd", "PySide6/Qt6Multimedia.dll",
                    "PySide6/plugins/multimedia/windowsmediaplugin.dll",
                    "PySide6/plugins/imageformats/qjpeg.dll",
                }):
                    result[name] = pkg.read(key)
    return result


qr = qr_files(args.wheels) if args.wheels else {}
out.mkdir(parents=True)
for sha, name in runtime:
    if args.clang and name in ("Dare.exe", "runtime/supervise.exe"):
        continue
    if name in qr:
        (app/name).parent.mkdir(parents=True, exist_ok=True)
        (app/name).write_bytes(qr[name])
    else:
        copy(args.base / name, name)
    if digest(app / name) != sha:
        raise ValueError("Bad runtime input " + name)

if args.clang:
    import runpy
    compile_native = runpy.run_path(str(root / "native/compile.py"))["compile_native"]
    compile_native(args.clang.resolve(), out, app)

for source, name in inputs:
    copy(source, name)
if "runtime/win_tun.py" in destinations:
    reserve("runtime/player.json")
    player = {name.removeprefix("runtime/player/"): [sha, (app/name).stat().st_size]
              for sha, name in runtime if name.startswith("runtime/player/")}
    files[-1].write_text(json.dumps(player, sort_keys=True), encoding="utf8")
    reserve("runtime/DareTun.exe")
    subprocess.run(["pwsh.exe", "-NoProfile", "-NonInteractive", "-File",
                    root/"native/compile-tun.ps1", str(files[-1])], check=True, timeout=90,
                   env=dict(os.environ, TMP=str(out), TEMP=str(out)))
    page = app/"runtime/quick/Main.qml"
    data = page.read_bytes()
    versions = re.findall(rb'versionLabel:"(\d+\.\d+\.\d+ dev)"', data)
    if len(versions) != 1:
        raise ValueError("Missing version label")
    marker = b'versionLabel:"' + versions[0] + b'"'
    label = build_label(versions[0].decode("ascii"))
    page.write_bytes(data.replace(marker, f'versionLabel:"{label}"'.encode("ascii")))
    print(label)
with (out / "manifest.sha256").open("w", encoding="utf-8", newline="\n") as manifest:
    with zipfile.ZipFile(out / "Dare.zip", "x", zipfile.ZIP_DEFLATED, compresslevel=ZIP_LEVEL) as z:
        for path in sorted(files):
            key = path.relative_to(app).as_posix()
            manifest.write(f"{digest(path)}  {key}\n")
            info = zipfile.ZipInfo("Dare/" + key)
            z.writestr(info, path.read_bytes(), zipfile.ZIP_DEFLATED, compresslevel=ZIP_LEVEL)
print(len(files), digest(out / "Dare.zip"))

if args.split_player:
    for part, video in (("Dare-lite.zip", False), ("Dare-player.zip", True)):
        with zipfile.ZipFile(out / part, "x") as archive:
            for path in sorted(files):
                key = path.relative_to(app).as_posix()
                if key.startswith("runtime/player/") == video:
                    name = key.removeprefix("runtime/player/") if video else "Dare/" + key
                    archive.writestr(zipfile.ZipInfo(name), path.read_bytes(), zipfile.ZIP_DEFLATED, compresslevel=ZIP_LEVEL)
        print(part, (out/part).stat().st_size, digest(out/part))
