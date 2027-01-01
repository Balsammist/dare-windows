"""Read-only machine installation and user-owned update location."""
import os
from pathlib import Path
import subprocess
import sys


def writable_app(runtime, state):
    if (runtime.parent/'machine.flag').is_file():
        return state.parent/'Updates'/'Dare'
    return runtime.parent


def launcher(runtime):
    app = runtime.parent
    if (app/'machine.flag').is_file():
        return app/'Dare.exe'
    if (app/'base.path').is_file() and not (app/'portable.flag').exists():
        try:
            base = Path((app/'base.path').read_text('utf8'))
            if base.is_absolute() and (base/'machine.flag').is_file() and (base/'Dare.exe').is_file():
                return base/'Dare.exe'
        except (ValueError, OSError):
            pass
    return app/'Dare.exe'


def dispatch():
    # Never start a user-writable copy from an elevated process.
    import ctypes
    runtime = Path(__file__).resolve().parent
    if not (runtime.parent/'machine.flag').is_file():
        return False
    if ctypes.windll.shell32.IsUserAnAdmin():
        ctypes.windll.user32.MessageBoxW(None, 'Откройте Dare без прав администратора.', 'Dare', 48)
        return True
    from update_client import VERSION, version
    state = Path(os.environ['LOCALAPPDATA'])/'Dare Modular'/'Dare'
    app = writable_app(runtime, state)
    try:
        if (app.is_symlink() or app.is_junction() or (app/'portable.flag').exists()
                or Path((app/'base.path').read_text('utf8')) != runtime.parent
                or version((app/'runtime/VERSION').read_text('ascii').strip()) <= version(VERSION)):
            return False
        args = [app/'Dare.exe']
        if '--login' in sys.argv:
            args.append('--login')
        subprocess.Popen(args, cwd=app)
        return True
    except (OSError, ValueError):
        return False
