"""
Application-wide constants and persistent user settings.

Settings are stored as JSON in a per-user directory:
    Windows : %APPDATA%\\P2PChat\\config.json
    Others  : ~/.p2p_chat/config.json
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
from dataclasses import asdict, dataclass, fields
from pathlib import Path

# --------------------------------------------------------------------------- #
# Application identity
# --------------------------------------------------------------------------- #
APP_NAME = "P2P Chat"
APP_ID = "p2pchat"           # sent in the handshake so we only talk to our own app
APP_VERSION = "1.0.0"
PROTOCOL_VERSION = 1

# --------------------------------------------------------------------------- #
# Networking defaults
# --------------------------------------------------------------------------- #
DEFAULT_PORT = 5050
DEFAULT_BIND_HOST = "0.0.0.0"       # listen on every IPv4 interface
CONNECT_TIMEOUT = 8.0               # seconds to wait for TCP connect()
HANDSHAKE_TIMEOUT = 10.0            # seconds to wait for the peer's HELLO
HEARTBEAT_INTERVAL = 5.0            # seconds between PINGs when the link is idle
IDLE_TIMEOUT = 20.0                 # no data at all for this long => peer is gone
RECV_BUFFER_SIZE = 4096             # bytes per recv() call

# --------------------------------------------------------------------------- #
# Safety limits
# --------------------------------------------------------------------------- #
MAX_FRAME_BYTES = 64 * 1024         # hard limit for one encoded protocol frame
MAX_MESSAGE_CHARS = 4000            # limit for the text of one chat message
MAX_NICKNAME_CHARS = 32
MAX_PROTOCOL_ERRORS = 20            # disconnect a peer that keeps sending garbage
MAX_VISIBLE_BUBBLES = 400           # older bubbles are removed from the view (history is kept)


def _config_dir() -> Path:
    override = os.environ.get("P2PCHAT_HOME")
    if override:
        return Path(override)
    if os.environ.get("ANDROID_PRIVATE"):          # running inside the Android APK
        return Path(os.environ["ANDROID_PRIVATE"]) / "p2p_chat"
    try:
        home = Path.home()
    except (RuntimeError, KeyError):              # no resolvable home directory
        import tempfile
        home = Path(tempfile.gettempdir())
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA") or str(home)) / "P2PChat"
    return home / ".p2p_chat"


CONFIG_DIR = _config_dir()
CONFIG_FILE = CONFIG_DIR / "config.json"
LOG_DIR = CONFIG_DIR / "logs"


@dataclass
class Settings:
    """User-editable settings persisted between runs."""

    nickname: str = "Peer"
    listen_port: int = DEFAULT_PORT
    bind_host: str = DEFAULT_BIND_HOST
    last_remote_host: str = ""
    last_remote_port: int = DEFAULT_PORT
    sound_enabled: bool = True
    appearance_mode: str = "Dark"          # Dark | Light | System
    show_system_messages: bool = True


class SettingsStore:
    """Loads/saves :class:`Settings` as JSON. Thread-safe and failure tolerant."""

    def __init__(self, path: Path = CONFIG_FILE) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._log = logging.getLogger(__name__)

    def load(self) -> Settings:
        defaults = Settings()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return defaults
            valid = {f.name: f.type for f in fields(Settings)}
            values = {}
            for key, value in raw.items():
                if key in valid and isinstance(value, type(getattr(defaults, key))):
                    values[key] = value
            return Settings(**{**asdict(defaults), **values})
        except FileNotFoundError:
            return defaults
        except (OSError, ValueError, TypeError) as exc:
            self._log.warning("Could not read settings (%s); using defaults", exc)
            return defaults

    def save(self, settings: Settings) -> None:
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
                os.replace(tmp, self.path)
            except OSError as exc:
                self._log.warning("Could not save settings: %s", exc)
