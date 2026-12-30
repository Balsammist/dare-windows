"""Assemble the portable app from an unpacked release and this checkout."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import zipfile

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("base", type=Path, help="unpacked 0.5.0 folder containing Dare.exe")
parser.add_argument("out", type=Path, help="new directory")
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

out.mkdir(parents=True)
for sha, name in runtime:
    if args.clang and name in ("Dare.exe", "runtime/supervise.exe"):
        continue
    copy(args.base / name, name)
    if digest(app / name) != sha:
        raise ValueError("Bad runtime input " + name)

if args.clang:
    import runpy
    compile_native = runpy.run_path(str(root / "native/compile.py"))["compile_native"]
    compile_native(args.clang.resolve(), out, app)

for source, name in inputs:
    copy(source, name)
with (out / "manifest.sha256").open("w", encoding="utf-8", newline="\n") as manifest:
    with zipfile.ZipFile(out / "Dare.zip", "x", zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for path in sorted(files):
            key = path.relative_to(app).as_posix()
            manifest.write(f"{digest(path)}  {key}\n")
            info = zipfile.ZipInfo("Dare/" + key)
            z.writestr(info, path.read_bytes(), zipfile.ZIP_DEFLATED, compresslevel=3)
print(len(files), digest(out / "Dare.zip"))
