"""Logging configuration: console + rotating log file in the user config directory."""

from __future__ import annotations

import logging
import logging.handlers
import os
from pathlib import Path

from utils.config import LOG_DIR

_FORMAT = "%(asctime)s [%(levelname)-7s] [pid %(process)d] %(threadName)s %(name)s: %(message)s"
_configured = False


def setup_logging(level: int = logging.INFO, log_dir: Path = LOG_DIR) -> Path | None:
    """Configure the root logger once. Returns the log file path (or None if unavailable)."""
    global _configured
    if _configured:
        return None
    _configured = True

    root = logging.getLogger()
    root.setLevel(level)
    formatter = logging.Formatter(_FORMAT)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    console.setLevel(level)
    root.addHandler(console)

    log_file: Path | None = None
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        # One file per process id keeps two instances on the same PC from fighting
        # over the same file during rotation (a known Windows limitation).
        log_file = log_dir / f"p2p_chat_{os.getpid()}.log"
        handler = logging.handlers.RotatingFileHandler(
            log_file, maxBytes=1_000_000, backupCount=1, encoding="utf-8", delay=True
        )
        handler.setFormatter(formatter)
        root.addHandler(handler)
        _cleanup_old_logs(log_dir, keep=10)
    except OSError as exc:  # read-only profile, etc. -> console logging only
        logging.getLogger(__name__).warning("File logging disabled: %s", exc)
        log_file = None
    return log_file


def _cleanup_old_logs(log_dir: Path, keep: int) -> None:
    """Delete all but the newest `keep` log files."""
    try:
        files = sorted(log_dir.glob("p2p_chat_*.log*"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[keep:]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
