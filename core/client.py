"""
PeerClient - the connecting side of a peer.

Performs one outgoing TCP connect() with a timeout. It is meant to run on a
worker thread (connect() blocks); ``cancel()`` may be called from any thread to
abandon the attempt.
"""

from __future__ import annotations

import logging
import socket
import threading

from core.errors import NetworkError
from utils.config import CONNECT_TIMEOUT
from utils.helpers import friendly_socket_error

log = logging.getLogger(__name__)


class PeerClient:
    def __init__(self, host: str, port: int, timeout: float = CONNECT_TIMEOUT) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self.cancelled = False

    def connect(self) -> socket.socket:
        """Open a TCP connection to (host, port). Returns the connected socket.

        Raises NetworkError (friendly message) on refusal, timeout, unreachable
        network, cancellation, etc.
        """
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        with self._lock:
            if self.cancelled:
                sock.close()
                raise NetworkError("Connection attempt cancelled.")
            self._sock = sock
        sock.settimeout(self.timeout)     # bounded wait so an unreachable host can't hang us
        log.info("Connecting to %s:%s (timeout %.0fs)", self.host, self.port, self.timeout)
        try:
            sock.connect((self.host, self.port))
        except OSError as exc:
            self._discard(sock)
            if self.cancelled:
                raise NetworkError("Connection attempt cancelled.") from exc
            log.warning("Connect to %s:%s failed: %r", self.host, self.port, exc)
            raise NetworkError(friendly_socket_error(exc, host=self.host, port=self.port)) from exc

        with self._lock:
            self._sock = None
            if self.cancelled:
                self._discard(sock)
                raise NetworkError("Connection attempt cancelled.")
        sock.settimeout(None)             # back to blocking mode for the reader thread
        log.info("TCP connection established with %s:%s", self.host, self.port)
        return sock

    def cancel(self) -> None:
        """Abort an in-progress connect() (safe to call from any thread)."""
        with self._lock:
            self.cancelled = True
            sock = self._sock
        if sock is not None:
            self._discard(sock)

    @staticmethod
    def _discard(sock: socket.socket) -> None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass
