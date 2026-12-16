"""
P2P Chat - entry point.

    python main.py
    python main.py --nickname Alice --port 5050 --listen
    python main.py --nickname Bob --port 5051 --connect 127.0.0.1:5050

Command-line options override the saved settings (handy for running two
instances on one computer).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

# Make "core", "gui", "utils" importable no matter where the script is started from.
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from utils.config import APP_NAME, APP_VERSION, SettingsStore  # noqa: E402
from utils.helpers import ValidationError, validate_ip, validate_port  # noqa: E402
from utils.logger import setup_logging  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=f"{APP_NAME} - peer-to-peer LAN chat over TCP")
    p.add_argument("--nickname", help="display name sent to your peer")
    p.add_argument("--port", help="local port to listen on (default from settings, 5050)")
    p.add_argument("--listen", action="store_true", help="start listening immediately")
    p.add_argument("--connect", metavar="IP:PORT", help="connect to a peer immediately")
    p.add_argument("--debug", action="store_true", help="verbose logging")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    log_file = setup_logging(logging.DEBUG if args.debug else logging.INFO)
    log = logging.getLogger("main")
    log.info("%s %s starting (Python %s, %s)", APP_NAME, APP_VERSION, sys.version.split()[0], sys.platform)
    if log_file:
        log.info("Log file: %s", log_file)

    try:
        import customtkinter  # noqa: F401
    except ImportError:
        print("CustomTkinter is not installed. Run:  pip install -r requirements.txt", file=sys.stderr)
        return 1

    from core.message_handler import MessageHandler
    from gui.main_window import MainWindow

    store = SettingsStore()
    settings = store.load()
    connect_target = None
    try:
        if args.nickname:
            settings.nickname = MessageHandler.validate_nickname(args.nickname)
        if args.port:
            settings.listen_port = validate_port(args.port)
        if args.connect:
            host, _, port = args.connect.rpartition(":")
            connect_target = (validate_ip(host), validate_port(port))
    except ValidationError as exc:
        print(f"Invalid argument: {exc}", file=sys.stderr)
        return 2

    if sys.platform.startswith("win"):
        try:  # own taskbar group/icon instead of python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("p2pchat.desktop.app")
        except Exception:
            pass

    app = MainWindow(settings, store)
    if args.listen:
        app.after(300, lambda: app._start_listening(settings.bind_host, str(settings.listen_port)))
    if connect_target:
        app.after(600, lambda: app._connect(connect_target[0], str(connect_target[1])))
    try:
        app.mainloop()
    except KeyboardInterrupt:
        app.on_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
