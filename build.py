"""Rebuild Windows distributions from verified third-party files and the checked-out sources."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

root = Path(__file__).resolve().parent

def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def build(base, out, nsis):
    app = out/'Dare'
    app.mkdir(parents=True, exist_ok=False)
    def copy(source, name):
        if any(not part or part in ('.','..') or ':' in part or '\\' in part for part in name.split('/')):
            raise ValueError(name)
        target = app/name
        if target.exists() or not target.resolve().is_relative_to(app):
            raise ValueError(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        return target
    for line in (root/'native/distribution.sha256').read_text('utf8').splitlines():
        expected, name = line.split('  ', 1)
        source = base/name
        if name == 'runtime/DareTun.exe' and (not source.exists() or digest(source) != expected):
            source = out/'DareTun.exe'
            subprocess.run(['pwsh','-NoProfile','-File',root/'native/compile-tun.ps1',
                            '-Output',source.resolve()],check=True,timeout=60)
        if digest(copy(source, name)) != expected:
            raise ValueError(name)
    for name in (root/'native/app-files.txt').read_text('utf8').splitlines():
        copy(root/'src'/name, 'runtime/'+name)
    for name in ['LICENSE','THIRD_PARTY.md']:
        copy(root/name,name)
    copy(root/'QUICK.md','README.md')
    # Stable version marker independent of the UI language and toolkit.
    import re
    version=re.search(r"^VERSION = '([^']+)'", (app/'runtime/update_client.py').read_text('utf8'),re.M)[1]
    if f'versionLabel:"{version}"' not in (app/'runtime/quick/Main.qml').read_text('utf8'):
        raise ValueError('version mismatch')
    (app/'runtime/VERSION').write_text(version,'ascii')
    if (root/'.git').exists():
        commit = subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
        if subprocess.check_output(['git','status','--porcelain','--','src','native','build.py'],cwd=root):
            raise ValueError('Commit runtime changes before packaging')
        (app/'runtime/COMMIT').write_text(commit,'ascii')
    release = out/'Release'
    release.mkdir(exist_ok=True)
    archive = release/'Dare-Portable-x64.zip'
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        z.writestr('Dare/portable.flag',b'1')
        for file in sorted(app.rglob('*')):
            if file.is_file():
                z.writestr(file.relative_to(out).as_posix(),file.read_bytes())
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError('Portable CRC')
    assets = [archive]
    if nsis:
        subprocess.run([sys.executable,'-B',root/'installer.py',out,nsis],check=True)
        assets.append(release/'Dare-Setup-x64.exe')
    (release/'SHA256SUMS.txt').write_text(''.join(f'{digest(p)}  {p.name}\n' for p in assets),'ascii')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('base',type=Path,help='clean extracted Dare 0.6.0 directory')
    parser.add_argument('out',type=Path)
    parser.add_argument('--nsis',type=Path,help='NSIS root containing Bin/makensis.exe')
    args=parser.parse_args()
    build(args.base.resolve(),args.out.resolve(),args.nsis)
