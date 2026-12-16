"""
PeerServer - the listening side of a peer.

Creates a TCP socket (AF_INET / SOCK_STREAM), binds it, listens and runs an
accept loop on a background thread. Every accepted socket is handed to the
``on_connection`` callback (the PeerManager decides whether to keep it).
"""

from __future__ import annotations

import logging
import socket
import sys
import threading
from typing import Callable

from core.errors import NetworkError
from utils.helpers import friendly_socket_error, is_addr_in_use

log = logging.getLogger(__name__)


def _something_listening(port: int) -> bool:
    """True if a server accepts connections on 127.0.0.1:port (used to explain bind errors)."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


class PeerServer:
    def __init__(self, on_connection: Callable[[socket.socket, tuple[str, int]], None],
                 on_failure: Callable[[str], None] | None = None) -> None:
        self._on_connection = on_connection
        self._on_failure = on_failure
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.host: str | None = None
        self.port: int | None = None

    @property
    def is_running(self) -> bool:
        return self._sock is not None and not self._stop.is_set()

    def start(self, host: str, port: int) -> None:
        """Bind + listen. Raises NetworkError with a friendly message on failure."""
        with self._lock:
            if self.is_running:
                raise NetworkError(f"Already listening on {self.host}:{self.port}.")

            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                if not sys.platform.startswith("win"):
                    # POSIX: allow a quick restart while old connections sit in
                    # TIME_WAIT. A second *listener* on the same port is still
                    # rejected, so duplicate servers remain impossible.
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                # Windows: deliberately NO SO_REUSEADDR (on Windows it would let two
                # programs share a port). The default bind already fails with
                # WSAEADDRINUSE when another socket listens on the port, which
                # prevents duplicate instances, and unlike SO_EXCLUSIVEADDRUSE it
                # does not block re-listening while old connections are in TIME_WAIT.
                sock.bind((host, port))
                sock.listen(5)
                # A short accept() timeout lets the loop notice stop requests.
                sock.settimeout(0.5)
            except OSError as exc:
                sock.close()
                log.warning("Failed to listen on %s:%s: %s", host, port, exc)
                message = friendly_socket_error(exc, host=host, port=port)
                if is_addr_in_use(exc) and not _something_listening(port):
                    message = (f"Port {port} is temporarily unavailable because connections on it were "
                               f"closed moments ago. Wait about a minute or choose a different port.")
                raise NetworkError(message) from exc

            self._sock = sock
            self.host, self.port = host, sock.getsockname()[1]
            self._stop.clear()
            self._thread = threading.Thread(target=self._accept_loop, args=(sock,),
                                            name=f"accept-{self.port}", daemon=True)
            self._thread.start()
            log.info("Listening on %s:%s", self.host, self.port)

    def stop(self) -> None:
        """Stop accepting connections and release the port (established chats are unaffected)."""
        with self._lock:
            sock, thread = self._sock, self._thread
            if sock is None:
                return
            self._stop.set()
            self._sock = None
            self._thread = None
        try:
            sock.close()
        except OSError:
            pass
        if thread and thread is not threading.current_thread():
            thread.join(2.0)
        log.info("Stopped listening on %s:%s", self.host, self.port)

    def _accept_loop(self, sock: socket.socket) -> None:
        """Accept incoming peers until stop() is called."""
        while not self._stop.is_set():
            try:
                conn, addr = sock.accept()
            except socket.timeout:
                continue
            except OSError as exc:
                if self._stop.is_set():
                    break                       # socket closed by stop()
                log.error("accept() failed: %s", exc)
                if self._on_failure:
                    self._on_failure(friendly_socket_error(exc, host=self.host or "", port=self.port))
                break
            log.info("Incoming TCP connection from %s:%s", addr[0], addr[1])
            conn.settimeout(None)
            try:
                self._on_connection(conn, (addr[0], addr[1]))
            except Exception:
                log.exception("Error handling incoming connection")
                try:
                    conn.close()
                except OSError:
                    pass
