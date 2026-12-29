import argparse
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import zipfile

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def icon_resource(output):
    # MS .res records use ordinal resource types and DWORD alignment.
    def record(kind, index, data):
        flags = 0x1030 if kind else 0
        header = struct.pack("<II4HIHHII", len(data), 32, 0xffff, kind, 0xffff,
                             index, 0, flags, 0, 0, 0)
        return header + data + bytes(-len(data) % 4)

    renderer = QSvgRenderer(str(PROJECT / "src/dare.svg"))
    if not renderer.isValid():
        raise ValueError("Invalid Dare SVG")
    sizes = (256, 128, 64, 48, 32, 16)
    group = struct.pack("<HHH", 0, 1, len(sizes))
    resources = record(0, 0, b"")
    for index, size in enumerate(sizes, 1):
        image = QImage(size, size, QImage.Format_ARGB32)
        image.fill(QColor("#152232"))
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        if not image.save(buffer, "PNG"):
            raise RuntimeError("Cannot encode icon")
        png = bytes(buffer.data())
        resources += record(3, index, png)
        group += struct.pack("<BBBBHHIH", size % 256, size % 256, 0, 0, 1, 32, len(png), index)
    output.write_bytes(resources + record(14, 1, group))


def compile_native(clang, work, app):
    resource = work / "dare.res"
    icon_resource(resource)
    common = [clang, "--target=x86_64-w64-windows-gnu", "-std=c17", "-O2",
              "-Wall", "-Wextra", "-Werror", "-municode", "-Wl,--no-insert-timestamp"]
    env = dict(os.environ, TEMP=str(work), TMP=str(work))
    for source, target, options in (
        ("supervise.c", app / "runtime/supervise.exe", []),
        ("launcher.c", app / "Dare.exe", ["-mwindows", resource, "-luser32"]),
    ):
        subprocess.run([*common, HERE / source, *options, "-o", target],
                       env=env, check=True, timeout=120)
        data = target.read_bytes()
        offset = struct.unpack_from("<I", data, 60)[0]
        if data[offset:offset+6] != b"PE\0\0\x64\x86":
            raise ValueError(f"Expected AMD64 PE: {target}")
