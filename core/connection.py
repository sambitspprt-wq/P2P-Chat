"""
PeerConnection - one established TCP link to a remote peer.

Threads per connection
----------------------
* **reader**    blocks in ``recv()``, reassembles frames with FrameDecoder,
                answers PINGs and hands every other message to ``on_message``.
* **writer**    drains an outgoing queue and calls ``sendall()``, so neither the
                GUI thread nor the reader ever blocks on a slow network.
* **heartbeat** sends a PING when the link has been quiet and closes the
                connection if the peer has been silent for ``idle_timeout``
                seconds or never completed the handshake.

Closing is idempotent and can be triggered from any thread. A graceful close
queues a BYE frame, half-closes the socket (FIN) and briefly lets the reader
drain so the peer sees the BYE instead of a TCP reset.
"""

from __future__ import annotations

import logging
import queue
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from core.protocol import (
    PING, PONG, FrameDecoder, FrameTooLargeError, ProtocolError,
    decode_frame, encode_frame, make_bye, make_ping, make_pong,
)
from utils.config import (
    HANDSHAKE_TIMEOUT, HEARTBEAT_INTERVAL, IDLE_TIMEOUT, MAX_FRAME_BYTES,
    MAX_PROTOCOL_ERRORS, RECV_BUFFER_SIZE,
)
from utils.helpers import friendly_socket_error

log = logging.getLogger(__name__)

_CLOSE = object()       # sentinel placed on the outgoing queue to stop the writer


@dataclass
class ConnectionStats:
    connected_at: float = field(default_factory=time.time)
    bytes_sent: int = 0
    bytes_received: int = 0
    frames_sent: int = 0
    frames_received: int = 0
    messages_sent: int = 0
    messages_received: int = 0
    protocol_errors: int = 0


class PeerConnection:
    def __init__(
        self,
        sock: socket.socket,
        address: tuple[str, int],
        direction: str,
        *,
        on_message: Callable[["PeerConnection", dict[str, Any]], None],
        on_closed: Callable[["PeerConnection", str, bool], None],
        on_protocol_error: Callable[["PeerConnection", str], None] | None = None,
        heartbeat_interval: float = HEARTBEAT_INTERVAL,
        idle_timeout: float = IDLE_TIMEOUT,
        handshake_timeout: float = HANDSHAKE_TIMEOUT,
        max_frame_bytes: int = MAX_FRAME_BYTES,
    ) -> None:
        self.sock = sock
        self.address = (address[0], int(address[1]))
        self.direction = direction                 # "incoming" | "outgoing"
        self.peer_nickname: str | None = None
        self.stats = ConnectionStats()
        self.handshake_done = threading.Event()
        self.close_reason: str | None = None

        self._on_message = on_message
        self._on_closed = on_closed
        self._on_protocol_error = on_protocol_error
        self._heartbeat_interval = heartbeat_interval
        self._idle_timeout = idle_timeout
        self._handshake_timeout = handshake_timeout
        self._max_frame_bytes = max_frame_bytes

        self._outgoing: queue.Queue = queue.Queue()
        self._closed = threading.Event()
        self._close_lock = threading.Lock()
        self._socket_closed = False
        self._socket_lock = threading.Lock()
        self._started_at = time.monotonic()
        self._last_received = time.monotonic()
        self._last_sent = time.monotonic()
        self._last_ping_queued = 0.0

        # Blocking mode for the reader/writer threads (accept() may hand us a
        # socket that inherited the listener's timeout).
        self.sock.settimeout(None)
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # low latency for small chat frames
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)  # OS-level dead peer detection
        except OSError:
            pass

        name = f"{self.address[0]}:{self.address[1]}"
        self._reader = threading.Thread(target=self._reader_loop, name=f"reader-{name}", daemon=True)
        self._writer = threading.Thread(target=self._writer_loop, name=f"writer-{name}", daemon=True)
        self._heartbeat = threading.Thread(target=self._heartbeat_loop, name=f"heartbeat-{name}", daemon=True)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    @property
    def is_open(self) -> bool:
        return not self._closed.is_set()

    @property
    def finished(self) -> bool:
        """True once the writer thread has exited (socket fully closed)."""
        return self._writer.ident is not None and not self._writer.is_alive()

    @property
    def label(self) -> str:
        return f"{self.address[0]}:{self.address[1]}"

    def start(self) -> None:
        self._reader.start()
        self._writer.start()
        self._heartbeat.start()

    def send(self, message: dict[str, Any]) -> bool:
        """Queue a message for sending. Returns False if the connection is closed.

        Encoding happens here (caller's thread) so an oversized message raises
        FrameTooLargeError immediately instead of failing later in the writer.
        """
        frame = encode_frame(message, self._max_frame_bytes)
        if self._closed.is_set():
            return False
        self._outgoing.put(frame)
        return True

    def close(self, reason: str, *, notify_peer: bool = True, initiated_locally: bool = True,
              await_peer_fin: bool = False) -> None:
        """Close the connection (idempotent, thread-safe).

        notify_peer       send a BYE frame first (graceful disconnect)
        initiated_locally True when *we* decided to close (user click, timeout)
        await_peer_fin    the peer announced it is leaving (BYE): wait briefly for its
                          FIN before closing, so TCP's TIME_WAIT state ends up on the
                          peer's side instead of on our listening port
        """
        with self._close_lock:
            if self._closed.is_set():
                return
            self._closed.set()
            self.close_reason = reason

        log.info("Closing connection %s (%s)", self.label, reason)
        if notify_peer:
            try:
                self._outgoing.put(encode_frame(make_bye(reason)))
            except ProtocolError:
                pass
        self._outgoing.put((_CLOSE, "graceful" if notify_peer else ("drain" if await_peer_fin else "abort")))

        # Watchdog: if the writer is stuck in sendall() (peer not reading),
        # force the socket closed so every thread unblocks.
        watchdog = threading.Timer(3.0, self._force_close_socket)
        watchdog.daemon = True
        watchdog.start()

        try:
            self._on_closed(self, reason, initiated_locally)
        except Exception:  # never let a callback break cleanup
            log.exception("on_closed callback failed")

    def wait_closed(self, timeout: float = 3.0) -> None:
        """Block until the writer has flushed (BYE) and the socket is closed."""
        if threading.current_thread() is not self._writer and self._writer.is_alive():
            self._writer.join(timeout)
        self._force_close_socket()

    # ------------------------------------------------------------------ #
    # Threads
    # ------------------------------------------------------------------ #
    def _reader_loop(self) -> None:
        """Receive bytes, reassemble frames, dispatch messages."""
        decoder = FrameDecoder(self._max_frame_bytes)
        reason = "The peer closed the connection."
        try:
            while True:
                data = self.sock.recv(RECV_BUFFER_SIZE)
                if not data:                      # orderly shutdown (FIN) from the peer
                    break
                self._last_received = time.monotonic()
                self.stats.bytes_received += len(data)
                if self._closed.is_set():         # draining after our own BYE: ignore content
                    continue

                frames, errors = decoder.feed(data)
                for err in errors:
                    self._protocol_error(str(err))
                for raw in frames:
                    try:
                        message = decode_frame(raw)
                    except ProtocolError as exc:
                        self._protocol_error(str(exc))
                        continue
                    self.stats.frames_received += 1
                    self._dispatch(message)
                    if self._closed.is_set():
                        break
        except OSError as exc:
            if self._closed.is_set():
                return                            # expected: we shut the socket down ourselves
            reason = friendly_socket_error(exc, host=self.address[0], port=self.address[1])
        except Exception:                         # defensive: a bug must not leave a zombie connection
            log.exception("Unexpected error in reader for %s", self.label)
            reason = "Internal error while receiving data."
        self.close(reason, notify_peer=False, initiated_locally=False)

    def _dispatch(self, message: dict[str, Any]) -> None:
        mtype = message["type"]
        if mtype == PING:
            self.send(make_pong())
            return
        if mtype == PONG:
            return
        try:
            self._on_message(self, message)
        except Exception:
            log.exception("on_message callback failed for %s", mtype)

    def _protocol_error(self, detail: str) -> None:
        self.stats.protocol_errors += 1
        log.warning("Protocol error from %s: %s", self.label, detail)
        if self._on_protocol_error:
            try:
                self._on_protocol_error(self, detail)
            except Exception:
                log.exception("on_protocol_error callback failed")
        if self.stats.protocol_errors >= MAX_PROTOCOL_ERRORS:
            self.close("Disconnected: the peer sent too many malformed messages.", initiated_locally=True)

    def _writer_loop(self) -> None:
        """Send queued frames in order; perform the final socket shutdown."""
        while True:
            item = self._outgoing.get()
            if isinstance(item, tuple) and item and item[0] is _CLOSE:
                self._finish_close(item[1])
                return
            try:
                self.sock.sendall(item)
                self._last_sent = time.monotonic()
                self.stats.bytes_sent += len(item)
                self.stats.frames_sent += 1
            except OSError as exc:
                if not self._closed.is_set():
                    self.close(friendly_socket_error(exc, host=self.address[0], port=self.address[1]),
                               notify_peer=False, initiated_locally=False)
                # keep looping until the _CLOSE sentinel arrives

    def _finish_close(self, mode: str) -> None:
        """mode: 'graceful' (we sent BYE), 'drain' (peer sent BYE) or 'abort'."""
        if mode == "graceful":
            # Half-close: tells the peer "no more data" after the BYE, then give
            # the reader a moment to receive the peer's FIN before closing.
            try:
                self.sock.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        if mode in ("graceful", "drain") and threading.current_thread() is not self._reader:
            self._reader.join(1.5)       # reader exits when the peer's FIN (EOF) arrives
        self._force_close_socket()

    def _force_close_socket(self) -> None:
        with self._socket_lock:
            if self._socket_closed:
                return
            self._socket_closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # wakes a reader blocked in recv() (needed on Linux)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass

    def _heartbeat_loop(self) -> None:
        """Keep-alive PINGs + idle/handshake timeout detection."""
        while not self._closed.wait(0.5):
            now = time.monotonic()
            if not self.handshake_done.is_set() and now - self._started_at > self._handshake_timeout:
                self.close("Handshake timed out: the remote program did not respond like a P2P Chat peer.",
                           notify_peer=False)
                return
            if now - self._last_received > self._idle_timeout:
                self.close(f"Connection timed out: no response from the peer for {self._idle_timeout:.0f} seconds.",
                           notify_peer=False)
                return
            if now - max(self._last_sent, self._last_ping_queued) >= self._heartbeat_interval:
                self._last_ping_queued = now
                try:
                    self.send(make_ping())
                except FrameTooLargeError:
                    pass
