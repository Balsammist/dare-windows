"""Read-only verification of an unpacked Dare installation and both optional ZIPs."""
import argparse
import hashlib
from pathlib import Path
import zipfile


def compare(archive, expected, folder=None):
    with zipfile.ZipFile(archive) as bundle:
        assert len(bundle.namelist()) == len(expected) and set(bundle.namelist()) == expected.keys()
        for name, sha in expected.items():
            with bundle.open(name) as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == sha, name
            if folder is not None:
                path = folder/name.removeprefix("Dare/")
                assert path.resolve() == path
                with path.open("rb") as stream:
                    assert hashlib.file_digest(stream, "sha256").hexdigest() == sha, name
    print(archive.name, len(expected), "files matched", archive.stat().st_size, "bytes")


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("build", type=Path)
parser.add_argument("installed", type=Path)
args = parser.parse_args()
target = args.installed.resolve(strict=True)
rows = (args.build/"manifest.sha256").read_text("utf8").splitlines()
expected = {row[66:]: row[:64] for row in rows}
assert len(rows) == len(expected)
assert expected.keys() == {p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()}
compare(args.build/"Dare.zip", {"Dare/"+k:v for k,v in expected.items()},target)
prefix = "runtime/player/"
compare(args.build/"Dare-lite.zip", {"Dare/"+k:v for k,v in expected.items() if not k.startswith(prefix)})
compare(args.build/"Dare-player.zip", {k[len(prefix):]:v for k,v in expected.items() if k.startswith(prefix)})
