"""Entry point of the user's regular Discord shortcuts, independent of the GUI."""
import ctypes
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import subprocess
from model import PORT_MIN, BASE_MAX, INTERNAL_PORTS

LOCAL = Path(os.environ["LOCALAPPDATA"])
STATE = LOCAL / "Dare Quick/Dare"


def check_proxy(port):
    # The authenticated controller belongs to the running Dare profile.
    config = json.loads((STATE / "routing.json").read_bytes())
    if config["mixed-port"] != port:
        raise ValueError("port")
    controller = HTTPConnection("127.0.0.1", port + INTERNAL_PORTS, timeout=2)
    try:
        controller.request("GET", "/proxies/Discord", headers={"Authorization": "Bearer " + config["secret"]})
        reply = controller.getresponse()
        if reply.status != 200 or json.loads(reply.read(65536))["now"] not in ("Primary", "Backup", "Tor"):
            raise ValueError("unavailable")
    finally:
        controller.close()


def launch(root, port):
    check_proxy(port)
    launcher = root / "Discord.exe"
    if not launcher.is_file():
        launcher = root / "Update.exe"
    # The native updater uses the environment. Electron uses Chromium switches.
    proxy = f"http://127.0.0.1:{port}"
    env = dict(os.environ, HTTP_PROXY=proxy, HTTPS_PROXY=proxy, ALL_PROXY=proxy,
               NO_PROXY="localhost,127.0.0.1,::1")
    switches = f"--proxy-server=socks5://127.0.0.1:{port} --disable-quic"
    return subprocess.Popen([launcher, "--processStart", "Discord.exe", "--process-start-args", switches],
                            cwd=root, env=env)


def main():
    try:
        # Read just the active port. No keys or user profile data are passed to Discord.
        status = json.loads((STATE / "status.json").read_bytes())
        port = status["port"]
        if not (STATE / "discord-binding.json").is_file() or not PORT_MIN <= port <= BASE_MAX:
            raise ValueError("binding")
        launch(LOCAL / "Discord", port)
    except (OSError, KeyError, TypeError, ValueError, HTTPException):
        ctypes.windll.user32.MessageBoxW(None, "Подключите Dare и откройте Discord заново.", "Discord · Dare", 0x30)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
