"""Compile NSIS with an explicit uninstall inventory (including optional modules)."""
import json
import os
from pathlib import Path
import subprocess
import sys

work = Path(sys.argv[1]).resolve()
app = work / 'Dare'
catalog = json.loads((app / 'runtime/modules.json').read_text())
files = {path.relative_to(app) for path in app.rglob('*') if path.is_file()}
for entry in catalog.values():
    files.update(Path('runtime') / name for name in entry['files'])
    files.add(Path('runtime') / (entry['name'] + '.part'))
directories = {p for file in files for p in file.parents if p.parts}
with (work / 'remove.nsh').open('w', encoding='utf-8-sig') as out:
    for path in sorted(files):
        path = str(path).replace("/", chr(92))
        print(f'Delete "$INSTDIR\\{path}"',file=out)
    for path in sorted(directories, reverse=True):
        path = str(path).replace("/", chr(92))
        print(f'RMDir "$INSTDIR\\{path}"',file=out)
nsis = Path(sys.argv[2]).resolve() if len(sys.argv)>2 else work
if os.name != "nt":
    command = [nsis/'bin/makensis', '-V2', '-INPUTCHARSET', 'UTF8', f'-DWORK={work}']
    os.environ['NSISDIR'] = str(nsis/'share/nsis')
else:
    command = [nsis/'Bin/makensis.exe','/V2','/INPUTCHARSET','UTF8',f'/DWORK={work}']
subprocess.run([*command, Path(__file__).with_name('setup.nsi').resolve()], check=True,
               timeout=600, env=dict(os.environ,TEMP=str(work),TMP=str(work)))
