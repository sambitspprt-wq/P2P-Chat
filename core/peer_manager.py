"""
PeerManager - the single entry point the GUI (or tests) use for networking.

Responsibilities
----------------
* own the listening :class:`PeerServer` and outgoing :class:`PeerClient` attempts
* keep at most **one** active :class:`PeerConnection` (1:1 chat); extra incoming
  peers are politely rejected with a ``busy`` error frame
* run the HELLO handshake (app id, protocol version, nickname)
* translate network activity into :class:`NetEvent` objects on a thread-safe
  ``queue.Queue``. Network threads never touch the GUI; the GUI drains the
  queue on the Tk main thread with ``after()``.
"""

from __future__ import annotations

import logging
import queue
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from core import protocol
from core.client import PeerClient
from core.connection import PeerConnection
from core.errors import NetworkError
from core.message_handler import ChatRecord, MessageHandler
from core.server import PeerServer
from utils.config import (
    APP_ID, CONNECT_TIMEOUT, HANDSHAKE_TIMEOUT, HEARTBEAT_INTERVAL, IDLE_TIMEOUT, PROTOCOL_VERSION,
)
from utils.helpers import get_local_ipv4_addresses, validate_ip, validate_port

log = logging.getLogger(__name__)

__all__ = ["PeerManager", "NetEvent", "EventKind", "NetworkError"]


class EventKind:
    SERVER_STARTED = "server_started"          # data: host, port
    SERVER_STOPPED = "server_stopped"          # data: reason
    CONNECTING = "connecting"                  # data: host, port
    CONNECT_FAILED = "connect_failed"          # data: host, port, reason
    INCOMING = "incoming"                      # data: host, port  (TCP accepted, handshake pending)
    INCOMING_REJECTED = "incoming_rejected"    # data: host, port, reason
    PEER_CONNECTED = "peer_connected"          # data: nickname, host, port, direction
    PEER_DISCONNECTED = "peer_disconnected"    # data: nickname, host, port, reason, local
    MESSAGE_RECEIVED = "message_received"      # data: record (ChatRecord)
    MESSAGE_DELIVERED = "message_delivered"    # data: id
    PROTOCOL_WARNING = "protocol_warning"      # data: detail


@dataclass
class NetEvent:
    kind: str
    data: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


class PeerManager:
    def __init__(
        self,
        nickname: str = "Peer",
        events: "queue.Queue[NetEvent] | None" = None,
        *,
        connect_timeout: float = CONNECT_TIMEOUT,
        handshake_timeout: float = HANDSHAKE_TIMEOUT,
        heartbeat_interval: float = HEARTBEAT_INTERVAL,
        idle_timeout: float = IDLE_TIMEOUT,
    ) -> None:
        self.events: queue.Queue[NetEvent] = events if events is not None else queue.Queue()
        self.messages = MessageHandler()
        self._nickname = MessageHandler.validate_nickname(nickname)
        self._connect_timeout = connect_timeout
        self._handshake_timeout = handshake_timeout
        self._heartbeat_interval = heartbeat_interval
        self._idle_timeout = idle_timeout

        self._lock = threading.RLock()
        self._conn: PeerConnection | None = None
        self._pending: PeerClient | None = None
        self._closing: list[PeerConnection] = []
        self._shutting_down = False
        self._server = PeerServer(self._on_incoming_socket, self._on_server_failure)
        self.last_remote: tuple[str, int] | None = None

    # ------------------------------------------------------------------ #
    # State
    # ------------------------------------------------------------------ #
    @property
    def nickname(self) -> str:
        return self._nickname

    @nickname.setter
    def nickname(self, value: str) -> None:
        self._nickname = MessageHandler.validate_nickname(value)

    @property
    def is_listening(self) -> bool:
        return self._server.is_running

    @property
    def listen_address(self) -> tuple[str, int] | None:
        return (self._server.host, self._server.port) if self._server.is_running else None

    @property
    def is_connecting(self) -> bool:
        with self._lock:
            return self._pending is not None or (self._conn is not None and not self._conn.handshake_done.is_set())

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._conn is not None and self._conn.is_open and self._conn.handshake_done.is_set()

    @property
    def connection(self) -> PeerConnection | None:
        with self._lock:
            return self._conn

    def _emit(self, kind: str, **data: Any) -> None:
        self.events.put(NetEvent(kind, data))

    # ------------------------------------------------------------------ #
    # Server control
    # ------------------------------------------------------------------ #
    def start_server(self, host: str, port: int) -> tuple[str, int]:
        """Start listening. Raises ValidationError / NetworkError."""
        host = validate_ip(host, allow_any=True)
        port = validate_port(port)
        with self._lock:
            if self._shutting_down:
                raise NetworkError("The application is shutting down.")
            if self._server.is_running:
                h, p = self._server.host, self._server.port
                raise NetworkError(f"Already listening on {h}:{p}. Stop the server first.")
            self._server.start(host, port)
            address = (self._server.host, self._server.port)
        self._emit(EventKind.SERVER_STARTED, host=address[0], port=address[1])
        return address

    def stop_server(self, reason: str = "Stopped by user") -> None:
        if self._server.is_running:
            self._server.stop()
            self._emit(EventKind.SERVER_STOPPED, reason=reason)

    def _on_server_failure(self, reason: str) -> None:
        self._server.stop()
        self._emit(EventKind.SERVER_STOPPED, reason=reason)

    # ------------------------------------------------------------------ #
    # Outgoing connections
    # ------------------------------------------------------------------ #
    def connect(self, host: str, port: int | str) -> None:
        """Start connecting to a peer in the background. Result arrives as an event."""
        host = validate_ip(host)
        port = validate_port(port)
        with self._lock:
            if self._shutting_down:
                raise NetworkError("The application is shutting down.")
            if self._conn is not None:
                raise NetworkError("Already connected. Disconnect first.")
            if self._pending is not None:
                raise NetworkError("A connection attempt is already in progress.")
            if self._is_self(host, port):
                raise NetworkError("That is this app's own listening address - you can't chat with yourself. "
                                   "Enter the other peer's IP and port.")
            client = PeerClient(host, port, self._connect_timeout)
            self._pending = client
            self.last_remote = (host, port)
        self._emit(EventKind.CONNECTING, host=host, port=port)
        threading.Thread(target=self._connect_worker, args=(client,),
                         name=f"connect-{host}:{port}", daemon=True).start()

    def reconnect(self) -> None:
        if not self.last_remote:
            raise NetworkError("There is no previous peer to reconnect to.")
        self.connect(*self.last_remote)

    def _is_self(self, host: str, port: int) -> bool:
        if not self._server.is_running or port != self._server.port:
            return False
        if host.startswith("127.") or host == self._server.host:
            return True
        return self._server.host == "0.0.0.0" and host in get_local_ipv4_addresses()

    def _connect_worker(self, client: PeerClient) -> None:
        try:
            sock = client.connect()
        except NetworkError as exc:
            with self._lock:
                if self._pending is client:
                    self._pending = None
            if not client.cancelled:
                self._emit(EventKind.CONNECT_FAILED, host=client.host, port=client.port, reason=str(exc))
            return

        with self._lock:
            if self._pending is client:
                self._pending = None
            # Cancelled, shutting down, or an incoming peer won the race meanwhile.
            if client.cancelled or self._shutting_down or self._conn is not None:
                PeerClient._discard(sock)
                if not client.cancelled and self._conn is not None:
                    self._emit(EventKind.CONNECT_FAILED, host=client.host, port=client.port,
                               reason="Another peer connected to you first.")
                return
            self._attach(sock, (client.host, client.port), "outgoing")

    # ------------------------------------------------------------------ #
    # Incoming connections
    # ------------------------------------------------------------------ #
    def _on_incoming_socket(self, sock: socket.socket, addr: tuple[str, int]) -> None:
        """Called on the accept thread for every new TCP connection."""
        with self._lock:
            busy = self._conn is not None or self._pending is not None or self._shutting_down
            if not busy:
                # Emit before starting the connection threads so this notice can
                # never be queued after the PEER_CONNECTED event.
                self._emit(EventKind.INCOMING, host=addr[0], port=addr[1])
                self._attach(sock, addr, "incoming")
        if busy:
            reason = "busy in another chat" if not self._shutting_down else "shutting down"
            self._emit(EventKind.INCOMING_REJECTED, host=addr[0], port=addr[1], reason=reason)
            threading.Thread(target=self._reject, args=(sock, reason), daemon=True).start()

    @staticmethod
    def _reject(sock: socket.socket, reason: str) -> None:
        """Tell an extra peer we're busy, then close without causing a TCP reset."""
        try:
            sock.settimeout(2.0)
            sock.sendall(protocol.encode_frame(protocol.make_error("busy", f"Peer is {reason}.")))
            sock.shutdown(socket.SHUT_WR)
            while sock.recv(4096):      # drain until the peer closes (or timeout)
                pass
        except OSError:
            pass
        finally:
            sock.close()

    # ------------------------------------------------------------------ #
    # Connection lifecycle
    # ------------------------------------------------------------------ #
    def _attach(self, sock: socket.socket, addr: tuple[str, int], direction: str) -> None:
        """Wrap a connected socket, start its threads and send our HELLO. Lock must be held."""
        conn = PeerConnection(
            sock, addr, direction,
            on_message=self._on_message,
            on_closed=self._on_closed,
            on_protocol_error=self._on_protocol_error,
            heartbeat_interval=self._heartbeat_interval,
            idle_timeout=self._idle_timeout,
            handshake_timeout=self._handshake_timeout,
        )
        self._conn = conn
        conn.start()
        conn.send(protocol.make_hello(self._nickname))

    def disconnect(self, reason: str = "You disconnected.") -> bool:
        """Close the active connection or cancel a pending attempt. Returns True if something was closed."""
        with self._lock:
            pending, conn = self._pending, self._conn
            self._pending = None
        did = False
        if pending is not None:
            pending.cancel()
            self._emit(EventKind.CONNECT_FAILED, host=pending.host, port=pending.port,
                       reason="Connection attempt cancelled.")
            did = True
        if conn is not None:
            conn.close(reason, notify_peer=True, initiated_locally=True)
            did = True
        return did

    def _on_closed(self, conn: PeerConnection, reason: str, initiated_locally: bool) -> None:
        with self._lock:
            if self._conn is conn:
                self._conn = None
            self._closing.append(conn)
            self._closing = [c for c in self._closing if not c.finished]
        host, port = conn.address
        if conn.handshake_done.is_set():
            self._emit(EventKind.PEER_DISCONNECTED, nickname=conn.peer_nickname or host, host=host,
                       port=port, reason=reason, local=initiated_locally)
        elif conn.direction == "outgoing":
            self._emit(EventKind.CONNECT_FAILED, host=host, port=port, reason=reason)
        else:
            self._emit(EventKind.INCOMING_REJECTED, host=host, port=port, reason=reason)

    def _on_protocol_error(self, conn: PeerConnection, detail: str) -> None:
        self._emit(EventKind.PROTOCOL_WARNING, detail=f"Ignored a malformed message from the peer ({detail}).")

    def _on_message(self, conn: PeerConnection, msg: dict[str, Any]) -> None:
        """Handle one validated frame (runs on the connection's reader thread)."""
        mtype = msg["type"]

        if mtype == protocol.HELLO:
            if conn.handshake_done.is_set():
                return                                     # duplicate hello: ignore
            if msg["app"] != APP_ID:
                conn.close("The remote program is not a P2P Chat peer.", notify_peer=False)
                return
            if msg["version"] != PROTOCOL_VERSION:
                conn.close(f"Incompatible protocol version (peer v{msg['version']}, "
                           f"this app v{PROTOCOL_VERSION}).")
                return
            conn.peer_nickname = " ".join(msg["nickname"].split())[:32] or conn.address[0]
            conn.stats.connected_at = time.time()
            conn.handshake_done.set()
            log.info("Handshake complete with %s (%s)", conn.peer_nickname, conn.label)
            self._emit(EventKind.PEER_CONNECTED, nickname=conn.peer_nickname, host=conn.address[0],
                       port=conn.address[1], direction=conn.direction)
            return

        if mtype == protocol.ERROR:
            if msg.get("code") == "busy":
                conn.close("The peer is already in another chat. Try again later.",
                           notify_peer=False, initiated_locally=False, await_peer_fin=True)
            else:
                self._emit(EventKind.PROTOCOL_WARNING, detail=f"Peer reported an error: {msg.get('reason', '')}")
            return

        if mtype == protocol.BYE:
            who = conn.peer_nickname or conn.address[0]
            detail = msg.get("reason") or ""
            # The peer's reason is written from *their* perspective ("You disconnected.")
            text = f"{who} disconnected." if detail in ("", "You disconnected.") else f"{who} disconnected ({detail})."
            conn.close(text, notify_peer=False, initiated_locally=False, await_peer_fin=True)
            return

        if not conn.handshake_done.is_set():
            self._on_protocol_error(conn, f"'{mtype}' received before handshake")
            return

        if mtype == protocol.CHAT:
            record = self.messages.record_incoming(msg, fallback_sender=conn.peer_nickname or "Peer")
            conn.stats.messages_received += 1
            conn.send(protocol.make_ack(msg["id"]))          # delivery receipt
            self._emit(EventKind.MESSAGE_RECEIVED, record=record)
        elif mtype == protocol.ACK:
            if self.messages.mark_delivered(msg["id"]):
                self._emit(EventKind.MESSAGE_DELIVERED, id=msg["id"])

    # ------------------------------------------------------------------ #
    # Messaging
    # ------------------------------------------------------------------ #
    def send_chat(self, text: str) -> ChatRecord:
        """Validate and queue a chat message. Returns the stored record.

        Raises ValidationError (empty/oversized) or NetworkError (not connected).
        Non-blocking: the actual socket write happens on the writer thread.
        """
        cleaned = MessageHandler.validate_outgoing(text)
        with self._lock:
            conn = self._conn
        if conn is None or not conn.is_open or not conn.handshake_done.is_set():
            raise NetworkError("Not connected to a peer.")
        message = protocol.make_chat(self._nickname, cleaned)
        try:
            queued = conn.send(message)
        except protocol.FrameTooLargeError as exc:
            raise NetworkError(str(exc)) from exc
        if not queued:
            raise NetworkError("The message could not be sent: the connection was lost.")
        conn.stats.messages_sent += 1
        return self.messages.record_outgoing(message)

    # ------------------------------------------------------------------ #
    # Shutdown
    # ------------------------------------------------------------------ #
    def shutdown(self, timeout: float = 3.0) -> None:
        """Gracefully close everything (used when the window closes)."""
        with self._lock:
            self._shutting_down = True
            conn = self._conn
        self.disconnect("The peer closed the application.")
        self._server.stop()
        deadline = time.monotonic() + timeout
        with self._lock:
            closing = list(self._closing) + ([conn] if conn else [])
        for c in closing:
            c.wait_closed(max(0.1, deadline - time.monotonic()))
        log.info("PeerManager shut down")
