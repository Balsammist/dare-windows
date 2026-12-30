"""Check the portable packager using tiny fixtures. No executable is launched from the ZIP."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


def build(target, *, success):
    result = subprocess.run([sys.executable, "-I", "-B", root / "build.py", base, target],
                            capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    if (result.returncode == 0) != success:
        raise AssertionError(f"unexpected build status {result.returncode} for {target.name}")


project = Path(__file__).resolve().parents[2]
listed = (project / "native/app-files.txt").read_text(encoding="utf8").splitlines()
assert len(listed) == len(set(listed)) and all((project / "src" / key).is_file() for key in listed)
with tempfile.TemporaryDirectory(dir=os.environ["TEMP"]) as tmp:
    root = Path(tmp) / "Тест с пробелами"
    source, native, base = root / "src", root / "native", root / "base"
    for folder in (source, native, base):
        folder.mkdir(parents=True)
    shutil.copyfile(project / "build.py", root / "build.py")
    for name in ("GUIDE.md", "LICENSE", "THIRD_PARTY.md"):
        (root / name).write_bytes(b"public")
    (source / "preview.py").write_bytes(b"print('preview')")
    (source / "settings.json").write_bytes(b"unlisted")
    (source / "local.py").write_bytes(b"unlisted")
    (base / "Dare.exe").write_bytes(b"test fixture only")
    digest = hashlib.sha256((base / "Dare.exe").read_bytes()).hexdigest()
    (native / "runtime.sha256").write_text(f"{digest}  Dare.exe\n", encoding="utf8")
    manifest = native / "app-files.txt"
    manifest.write_text("preview.py\n", encoding="utf8")
    target = root / "out"
    build(target, success=True)
    archive = target / "Dare.zip"
    original = archive.read_bytes()
    with zipfile.ZipFile(archive) as bundle:
        assert set(bundle.namelist()) == {"Dare/"+name for name in
                                        ("Dare.exe", "runtime/preview.py", "README.md", "LICENSE", "THIRD_PARTY.md")}
    build(target, success=False)
    assert archive.read_bytes() == original
    for index, bad in enumerate(("missing.py", "../preview.py", "preview.py\nPREVIEW.PY", "x:preview.py")):
        manifest.write_text(bad+"\n", encoding="utf8")
        output = root / str(index)
        build(output, success=False)
        assert not output.exists()
    manifest.write_text("preview.py\n", encoding="utf8")
    (base / "Dare.exe").write_bytes(b"changed")
    build(root / "changed", success=False)
    assert not (root / "changed/Dare.zip").exists()
print("A02 explicit package contents, duplicate paths, existing output and changed runtime OK")
