"""
Wire protocol: newline-delimited JSON (NDJSON) over TCP.

Why framing matters
-------------------
TCP is a *byte stream*, not a message stream. One ``recv()`` may return half a
message, exactly one message, or several messages glued together. Every frame
is therefore one UTF-8 JSON object terminated by ``\\n``. ``json.dumps`` escapes
newlines inside strings (``"\\n"``), so a raw newline byte can only ever be a
frame delimiter.

:class:`FrameDecoder` buffers incoming bytes and yields complete frames only. It
also enforces :data:`MAX_FRAME_BYTES`, so a peer cannot exhaust our memory by
sending an endless line.

Frame types
-----------
=========  ==========================================================
hello      handshake: ``app``, ``version``, ``nickname``
chat       chat message: ``id``, ``sender``, ``text``, ``timestamp``
ack        delivery receipt for a chat message: ``id``
ping/pong  heartbeat used to detect dead connections
bye        graceful disconnect: ``reason``
error      peer-side error notice: ``code``, ``reason`` (e.g. "busy")
=========  ==========================================================

Received content is only ever *displayed* as text; nothing is evaluated.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from utils.config import APP_ID, MAX_FRAME_BYTES, MAX_MESSAGE_CHARS, MAX_NICKNAME_CHARS, PROTOCOL_VERSION

DELIMITER = b"\n"

# Frame types
HELLO = "hello"
CHAT = "chat"
ACK = "ack"
PING = "ping"
PONG = "pong"
BYE = "bye"
ERROR = "error"

KNOWN_TYPES = frozenset({HELLO, CHAT, ACK, PING, PONG, BYE, ERROR})


class ProtocolError(Exception):
    """A frame could not be decoded or failed validation."""


class FrameTooLargeError(ProtocolError):
    """A frame exceeded MAX_FRAME_BYTES."""


# --------------------------------------------------------------------------- #
# Encoding
# --------------------------------------------------------------------------- #
def encode_frame(message: dict[str, Any], max_bytes: int = MAX_FRAME_BYTES) -> bytes:
    """Serialize one message dict into a newline-terminated UTF-8 frame."""
    data = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(data) + 1 > max_bytes:
        raise FrameTooLargeError(f"Outgoing frame is {len(data)} bytes (limit {max_bytes}).")
    return data + DELIMITER


def make_hello(nickname: str) -> dict[str, Any]:
    return {"type": HELLO, "app": APP_ID, "version": PROTOCOL_VERSION, "nickname": nickname}


def make_chat(sender: str, text: str) -> dict[str, Any]:
    return {"type": CHAT, "id": uuid.uuid4().hex, "sender": sender, "text": text, "timestamp": time.time()}


def make_ack(message_id: str) -> dict[str, Any]:
    return {"type": ACK, "id": message_id}


def make_ping() -> dict[str, Any]:
    return {"type": PING, "timestamp": time.time()}


def make_pong() -> dict[str, Any]:
    return {"type": PONG, "timestamp": time.time()}


def make_bye(reason: str = "Peer left the chat") -> dict[str, Any]:
    return {"type": BYE, "reason": reason}


def make_error(code: str, reason: str) -> dict[str, Any]:
    return {"type": ERROR, "code": code, "reason": reason}


# --------------------------------------------------------------------------- #
# Decoding and validation
# --------------------------------------------------------------------------- #
def decode_frame(frame: bytes) -> dict[str, Any]:
    """Parse and validate one frame (without its trailing newline)."""
    try:
        text = frame.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProtocolError(f"Frame is not valid UTF-8: {exc.reason}") from None
    try:
        message = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"Invalid JSON: {exc.msg}") from None
    validate_message(message)
    return message


def _require_str(msg: dict, key: str, max_len: int, *, allow_empty: bool = False) -> None:
    value = msg.get(key)
    if not isinstance(value, str):
        raise ProtocolError(f"'{msg.get('type')}' frame field '{key}' must be a string.")
    if not allow_empty and not value.strip():
        raise ProtocolError(f"'{msg.get('type')}' frame field '{key}' must not be empty.")
    if len(value) > max_len:
        raise ProtocolError(f"'{msg.get('type')}' frame field '{key}' is too long ({len(value)} > {max_len}).")


def validate_message(message: Any) -> None:
    """Check structure and field types of a decoded message. Raises ProtocolError."""
    if not isinstance(message, dict):
        raise ProtocolError("Frame must be a JSON object.")
    mtype = message.get("type")
    if mtype not in KNOWN_TYPES:
        raise ProtocolError(f"Unknown frame type: {str(mtype)[:40]!r}")

    if mtype == HELLO:
        _require_str(message, "app", 64)
        _require_str(message, "nickname", MAX_NICKNAME_CHARS)
        if not isinstance(message.get("version"), int):
            raise ProtocolError("'hello' frame field 'version' must be an integer.")
    elif mtype == CHAT:
        _require_str(message, "id", 64)
        _require_str(message, "sender", MAX_NICKNAME_CHARS)
        _require_str(message, "text", MAX_MESSAGE_CHARS)
        ts = message.get("timestamp")
        if not isinstance(ts, (int, float)) or isinstance(ts, bool):
            raise ProtocolError("'chat' frame field 'timestamp' must be a number.")
    elif mtype == ACK:
        _require_str(message, "id", 64)
    elif mtype in (BYE, ERROR):
        if "reason" in message:
            _require_str(message, "reason", 500, allow_empty=True)
        if mtype == ERROR:
            _require_str(message, "code", 64)


class FrameDecoder:
    """Incremental decoder that turns an arbitrary byte stream into complete frames.

    Usage::

        decoder = FrameDecoder()
        frames, errors = decoder.feed(sock.recv(4096))
        for raw in frames:      # each item is one complete frame (bytes, no delimiter)
            ...
        for err in errors:      # FrameTooLargeError instances for dropped frames
            ...

    If a frame grows beyond ``max_bytes`` it is reported once and the rest of
    that frame is discarded up to the next delimiter, so the stream
    re-synchronizes and later frames are still delivered.
    """

    def __init__(self, max_bytes: int = MAX_FRAME_BYTES) -> None:
        self.max_bytes = max_bytes
        self._buffer = bytearray()
        self._discarding = False   # True while skipping the rest of an oversized frame

    def feed(self, data: bytes) -> tuple[list[bytes], list[FrameTooLargeError]]:
        """Add received bytes; return (complete_frames, oversize_errors)."""
        frames: list[bytes] = []
        errors: list[FrameTooLargeError] = []
        self._buffer.extend(data)
        while True:
            idx = self._buffer.find(DELIMITER)
            if idx == -1:
                # No complete frame yet - guard against unbounded growth.
                if len(self._buffer) > self.max_bytes:
                    self._buffer.clear()
                    if not self._discarding:
                        errors.append(FrameTooLargeError(
                            f"Incoming frame exceeds {self.max_bytes} bytes; dropped."))
                    self._discarding = True
                break
            frame = bytes(self._buffer[:idx])
            del self._buffer[: idx + 1]
            if self._discarding:
                # This delimiter ends the oversized frame we were skipping.
                self._discarding = False
                continue
            if len(frame) > self.max_bytes:
                errors.append(FrameTooLargeError(f"Incoming frame exceeds {self.max_bytes} bytes; dropped."))
                continue
            if frame.strip():          # ignore blank keep-alive lines
                frames.append(frame)
        return frames, errors

    @property
    def pending_bytes(self) -> int:
        return len(self._buffer)
