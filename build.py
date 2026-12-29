"""Assemble the portable app from an unpacked release and this checkout."""
import argparse
import hashlib
from pathlib import Path
import shutil
import zipfile

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("base", type=Path, help="unpacked 0.5.0 folder containing Dare.exe")
parser.add_argument("out", type=Path, help="new directory")
parser.add_argument("--clang", type=Path, help="optional LLVM-MinGW clang.exe to rebuild launchers")
args = parser.parse_args()
out = args.out.resolve()
out.mkdir(parents=True)
app = out / "Dare"


def copy(path, relative):
    dst = app / relative
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, dst)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


for line in (root / "native/runtime.sha256").read_text(encoding="utf-8").splitlines():
    sha, name = line.split("  ", 1)
    if not (name == "Dare.exe" or name.startswith("runtime/")) or ".." in Path(name).parts or ":" in name:
        raise ValueError(name)
    if args.clang and name in ("Dare.exe", "runtime/supervise.exe"):
        continue
    copy(args.base / name, name)
    if digest(app / name) != sha:
        raise ValueError("Bad runtime input " + name)

if args.clang:
    import runpy
    compile_native = runpy.run_path(str(root / "native/compile.py"))["compile_native"]
    compile_native(args.clang.resolve(), out, app)

for path in sorted((root / "src").rglob("*")):
    if path.is_file() and path.suffix in (".py", ".mjs", ".json", ".svg", ".qml"):
        copy(path, Path("runtime") / path.relative_to(root / "src"))
copy(root / "GUIDE.md", "README.md")
for name in ("LICENSE", "THIRD_PARTY.md"):
    copy(root / name, name)
files = [p for p in sorted(app.rglob("*")) if p.is_file()]
with (out / "manifest.sha256").open("w", encoding="utf-8", newline="\n") as manifest:
    with zipfile.ZipFile(out / "Dare.zip", "x", zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for path in files:
            key = path.relative_to(app).as_posix()
            manifest.write(f"{digest(path)}  {key}\n")
            info = zipfile.ZipInfo("Dare/" + key)
            z.writestr(info, path.read_bytes(), zipfile.ZIP_DEFLATED, compresslevel=3)
print(len(files), digest(out / "Dare.zip"))
