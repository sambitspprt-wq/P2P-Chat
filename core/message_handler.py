"""
MessageHandler - validation, sanitising and history of chat messages.

All text that reaches the GUI goes through :func:`sanitize_text`, which strips
control characters. Received content is only displayed, never executed.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from utils.config import APP_NAME, MAX_MESSAGE_CHARS, MAX_NICKNAME_CHARS
from utils.helpers import ValidationError, format_time

SENT = "sent"
RECEIVED = "received"
SYSTEM = "system"

# System message levels (used for colouring)
INFO = "info"
SUCCESS = "success"
WARNING = "warning"
ERROR = "error"

MAX_HISTORY = 5000

_ALLOWED_CONTROL = {"\n", "\t"}


def sanitize_text(text: str) -> str:
    """Normalise newlines and drop control characters (except newline and tab)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(ch for ch in text if ch in _ALLOWED_CONTROL or (ord(ch) >= 32 and ord(ch) != 127))


@dataclass
class ChatRecord:
    direction: str                     # sent | received | system
    text: str
    sender: str = ""
    timestamp: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    delivered: bool = False            # only meaningful for sent messages
    level: str = INFO                  # only meaningful for system messages

    def as_line(self) -> str:
        when = format_time(self.timestamp, with_date=True)
        if self.direction == SYSTEM:
            return f"[{when}] *** {self.text}"
        text = self.text.replace("\n", "\n    ")
        return f"[{when}] {self.sender}: {text}"


class MessageHandler:
    """Thread-safe store of the conversation plus validation helpers."""

    def __init__(self, max_history: int = MAX_HISTORY) -> None:
        self._history: list[ChatRecord] = []
        self._by_id: dict[str, ChatRecord] = {}
        self._lock = threading.Lock()
        self._max_history = max_history

    # ---------------------------------------------------------------- #
    # Validation
    # ---------------------------------------------------------------- #
    @staticmethod
    def validate_nickname(name: str) -> str:
        name = " ".join(sanitize_text(name or "").split())   # collapse whitespace/newlines
        if not name:
            raise ValidationError("Nickname cannot be empty.")
        if len(name) > MAX_NICKNAME_CHARS:
            raise ValidationError(f"Nickname is too long (maximum {MAX_NICKNAME_CHARS} characters).")
        return name

    @staticmethod
    def validate_outgoing(text: str) -> str:
        """Return the cleaned message text or raise ValidationError."""
        cleaned = sanitize_text(text or "").strip()
        if not cleaned:
            raise ValidationError("Cannot send an empty message.")
        if len(cleaned) > MAX_MESSAGE_CHARS:
            raise ValidationError(
                f"Message is too long ({len(cleaned)} characters). The maximum is {MAX_MESSAGE_CHARS}."
            )
        return cleaned

    # ---------------------------------------------------------------- #
    # History
    # ---------------------------------------------------------------- #
    def _append(self, record: ChatRecord) -> ChatRecord:
        with self._lock:
            self._history.append(record)
            self._by_id[record.id] = record
            if len(self._history) > self._max_history:
                dropped = self._history[: len(self._history) - self._max_history]
                del self._history[: len(dropped)]
                for old in dropped:
                    self._by_id.pop(old.id, None)
        return record

    def record_outgoing(self, message: dict[str, Any]) -> ChatRecord:
        return self._append(ChatRecord(SENT, message["text"], message["sender"],
                                       message["timestamp"], message["id"]))

    def record_incoming(self, message: dict[str, Any], fallback_sender: str = "Peer") -> ChatRecord:
        sender = " ".join(sanitize_text(message.get("sender", "")).split()) or fallback_sender
        text = sanitize_text(message["text"]).strip() or "(empty message)"
        # Use our local receive time for display ordering; peers' clocks may differ.
        return self._append(ChatRecord(RECEIVED, text, sender, time.time(), message["id"]))

    def record_system(self, text: str, level: str = INFO) -> ChatRecord:
        return self._append(ChatRecord(SYSTEM, text, level=level))

    def mark_delivered(self, message_id: str) -> bool:
        with self._lock:
            record = self._by_id.get(message_id)
            if record and record.direction == SENT and not record.delivered:
                record.delivered = True
                return True
        return False

    def history(self) -> list[ChatRecord]:
        with self._lock:
            return list(self._history)

    def clear(self) -> None:
        with self._lock:
            self._history.clear()
            self._by_id.clear()

    def export_text(self, path: str | Path, title: str = "") -> int:
        """Write the conversation to a UTF-8 text file. Returns number of records written."""
        records = self.history()
        header = [
            f"{APP_NAME} - conversation log",
            f"Saved: {format_time(time.time(), with_date=True)}",
        ]
        if title:
            header.append(title)
        lines = header + ["=" * 60] + [r.as_line() for r in records]
        Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
        return len(records)
