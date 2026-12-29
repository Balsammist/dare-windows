"""A02. Read-only inventory of a local x64 preview. No binaries loaded or executed."""
from collections import defaultdict
import hashlib
import os
from pathlib import Path
import struct
import sys
import zipfile


def inspect_pe(data):
    def read(fmt, offset):
        return struct.unpack_from("<" + fmt, data, offset)

    pe, = read("I", 60)
    assert data[:2] == b"MZ" and data[pe:pe+4] == b"PE\0\0"
    machine, count = read("HH", pe+4)
    size, = read("H", pe+20)
    opt = pe+24
    assert machine == 0x8664 and read("H", opt) == (0x20B,)
    sections = [read("IIII", opt+size+40*i+8) for i in range(count)]

    def offset(rva):
        for _, address, length, start in sections:
            if address <= rva < address+length:
                return rva-address+start
        raise ValueError("Import outside mapped sections")

    def directory(index):
        if index >= read("I", opt+108)[0]:
            return 0, 0
        return read("II", opt+112+8*index)

    cert, length = directory(4)
    embedded = bool(cert and length >= 8 and cert+length <= len(data))
    imports = set()
    for index, stride, field in ((1, 20, 12), (13, 32, 4)):
        rva, length = directory(index)
        if not rva:
            continue
        start = offset(rva)
        for pos in range(start, start+length, stride):
            name, = read("I", pos+field)
            if not name:
                break
            if index == 13 and not read("I", pos)[0] & 1:
                name -= read("Q", opt+24)[0]
            begin = offset(name)
            imports.add((data[begin:data.index(b"\0", begin)].decode("ascii").lower(), index == 13))
    return embedded, imports


base = Path(sys.argv[1]).resolve(strict=True)
app = base / "Dare"
rows = (base / "manifest.sha256").read_text("utf8").splitlines()
expected = {row[66:]: row[:64] for row in rows}
assert len(expected) == len(rows)
assert set(expected) == {p.relative_to(app).as_posix() for p in app.rglob("*") if p.is_file()}
system = Path(os.environ["SystemRoot"]) / "System32"
packaged = {Path(k).name.lower() for k in expected}
missing = defaultdict(list)
external = set()
images = embedded_count = 0
with zipfile.ZipFile(base / "Dare.zip") as archive:
    assert len(archive.namelist()) == len(rows)
    assert set(archive.namelist()) == {"Dare/" + key for key in expected}
    for key, digest in expected.items():
        data = archive.read("Dare/" + key)
        assert hashlib.sha256(data).hexdigest() == digest and data == (app/key).read_bytes(), key
        if Path(key).suffix.lower() not in (".dll", ".pyd", ".exe"):
            continue
        embedded, imports = inspect_pe(data)
        images += 1
        embedded_count += embedded
        if key.lower().endswith(".exe"):
            print("EXE", key, "certificate table", embedded)
        for dll, delayed in imports:
            if dll in packaged or dll.startswith(("api-ms-", "ext-ms-")):
                continue
            if (system/dll).is_file():
                external.add(dll)
            else:
                missing[dll, delayed].append(key)
print("Matched ZIP, manifest and directory", len(rows))
print("AMD64 PE", images, "with certificate table (trust not evaluated)", embedded_count)
print("Host System32 imports", " ".join(sorted(external)))
for (dll, delayed), paths in sorted(missing.items()):
    print("Missing", "delay-load" if delayed else "static", dll, len(paths), paths[0])
assert not any(not delayed for _, delayed in missing), "Unresolved static imports"
