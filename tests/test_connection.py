"""
Automated tests for the networking core.

All networking tests use REAL TCP sockets on 127.0.0.1 - nothing is mocked.
Run from the project root:

    python -m unittest discover -s tests -v
    # or: python -m pytest tests -v
"""

from __future__ import annotations

import json
import os
import queue
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import protocol  # noqa: E402
from core.errors import NetworkError  # noqa: E402
from core.message_handler import MessageHandler, sanitize_text  # noqa: E402
from core.peer_manager import EventKind, NetEvent, PeerManager  # noqa: E402
from utils.config import MAX_FRAME_BYTES, MAX_MESSAGE_CHARS  # noqa: E402
from utils.helpers import ValidationError, validate_ip, validate_port  # noqa: E402

HOST = "127.0.0.1"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def wait_event(manager: PeerManager, kind: str, timeout: float = 5.0, predicate=None) -> NetEvent:
    """Drain manager.events until an event of `kind` (matching predicate) arrives."""
    deadline = time.monotonic() + timeout
    seen = []
    while time.monotonic() < deadline:
        try:
            ev = manager.events.get(timeout=max(0.01, deadline - time.monotonic()))
        except queue.Empty:
            break
        seen.append(ev.kind)
        if ev.kind == kind and (predicate is None or predicate(ev)):
            return ev
    raise AssertionError(f"Timed out waiting for {kind!r}; saw {seen}")


def raw_peer(port: int, nickname: str = "RawPeer", send_hello: bool = True) -> socket.socket:
    """A bare TCP socket acting as a (possibly misbehaving) peer."""
    s = socket.create_connection((HOST, port), timeout=5)
    if send_hello:
        s.sendall(protocol.encode_frame(protocol.make_hello(nickname)))
    return s


def read_frame_of_type(sock: socket.socket, wanted: str, timeout: float = 5.0) -> dict:
    """Read frames from a raw socket until one of type `wanted` arrives (pings are skipped)."""
    decoder = protocol.FrameDecoder()
    sock.settimeout(timeout)
    while True:
        data = sock.recv(4096)
        if not data:
            raise AssertionError(f"connection closed before a {wanted!r} frame arrived")
        frames, _ = decoder.feed(data)
        for f in frames:
            msg = protocol.decode_frame(f)
            if msg["type"] == wanted:
                return msg


# --------------------------------------------------------------------------- #
# Protocol / framing
# --------------------------------------------------------------------------- #
class TestFraming(unittest.TestCase):
    def test_roundtrip(self):
        msg = protocol.make_chat("Alice", "Hello\nworld ✓ नमस्ते")
        frame = protocol.encode_frame(msg)
        self.assertTrue(frame.endswith(b"\n"))
        self.assertEqual(frame.count(b"\n"), 1, "embedded newline must be escaped")
        frames, errors = protocol.FrameDecoder().feed(frame)
        self.assertEqual(errors, [])
        self.assertEqual(protocol.decode_frame(frames[0]), msg)

    def test_frame_split_byte_by_byte(self):
        frame = protocol.encode_frame(protocol.make_chat("A", "split across many recv calls"))
        dec = protocol.FrameDecoder()
        got = []
        for i in range(len(frame)):
            frames, _ = dec.feed(frame[i:i + 1])
            got.extend(frames)
        self.assertEqual(len(got), 1)
        self.assertEqual(protocol.decode_frame(got[0])["text"], "split across many recv calls")

    def test_multiple_frames_in_one_chunk(self):
        data = b"".join(protocol.encode_frame(protocol.make_chat("A", f"m{i}")) for i in range(5))
        frames, _ = protocol.FrameDecoder().feed(data[:-3])
        self.assertEqual(len(frames), 4)        # 5th is incomplete

    def test_oversized_frame_dropped_and_stream_resyncs(self):
        dec = protocol.FrameDecoder(max_bytes=1000)
        good = protocol.encode_frame(protocol.make_ping())
        frames, errors = dec.feed(b"x" * 600)
        self.assertEqual((frames, errors), ([], []))
        frames, errors = dec.feed(b"x" * 600)      # now > 1000 without delimiter
        self.assertEqual(len(errors), 1)
        frames, errors = dec.feed(b"y" * 5000)     # still the same oversized frame: no duplicate error
        self.assertEqual(errors, [])
        frames, errors = dec.feed(b"\n" + good)    # end of junk, then a valid frame
        self.assertEqual(errors, [])
        self.assertEqual(protocol.decode_frame(frames[0])["type"], "ping")

    def test_invalid_frames_rejected(self):
        bad = [b"not json", b"[1,2,3]", b'{"type":"nope"}', b'{"type":"chat","id":"1"}',
               b"\xff\xfe", b'{"type":"chat","id":"1","sender":"a","text":"hi","timestamp":"x"}',
               json.dumps({"type": "chat", "id": "1", "sender": "a", "text": "x" * (MAX_MESSAGE_CHARS + 1),
                           "timestamp": 1}).encode()]
        for frame in bad:
            with self.subTest(frame=frame[:40]):
                with self.assertRaises(protocol.ProtocolError):
                    protocol.decode_frame(frame)

    def test_encode_rejects_oversized(self):
        with self.assertRaises(protocol.FrameTooLargeError):
            protocol.encode_frame({"type": "chat", "text": "x" * MAX_FRAME_BYTES})


class TestValidation(unittest.TestCase):
    def test_ip(self):
        self.assertEqual(validate_ip("192.168.1.20"), "192.168.1.20")
        self.assertEqual(validate_ip(" localhost "), "127.0.0.1")
        self.assertEqual(validate_ip("0.0.0.0", allow_any=True), "0.0.0.0")
        for bad in ["", "256.1.1.1", "1.2.3", "abc", "0.0.0.0", "224.0.0.1", "255.255.255.255", "1.2.3.4:80"]:
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                validate_ip(bad)

    def test_port(self):
        self.assertEqual(validate_port("5050"), 5050)
        self.assertEqual(validate_port(65535), 65535)
        for bad in ["", "0", "65536", "-1", "50a", "5.5"]:
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                validate_port(bad)

    def test_message_validation(self):
        self.assertEqual(MessageHandler.validate_outgoing("  hi\r\n "), "hi")
        with self.assertRaises(ValidationError):
            MessageHandler.validate_outgoing("   \n\t ")
        with self.assertRaises(ValidationError):
            MessageHandler.validate_outgoing("a" * (MAX_MESSAGE_CHARS + 1))
        self.assertEqual(sanitize_text("a\x00b\x1bc\x7f\td\ne"), "abc\td\ne")

    def test_nickname_validation(self):
        self.assertEqual(MessageHandler.validate_nickname("  Al\nice  "), "Al ice")
        with self.assertRaises(ValidationError):
            MessageHandler.validate_nickname("   ")
        with self.assertRaises(ValidationError):
            MessageHandler.validate_nickname("x" * 33)


# --------------------------------------------------------------------------- #
# Real TCP networking
# --------------------------------------------------------------------------- #
class NetworkTestCase(unittest.TestCase):
    def setUp(self):
        self.managers: list[PeerManager] = []
        self.sockets: list[socket.socket] = []

    def tearDown(self):
        for s in self.sockets:
            try:
                s.close()
            except OSError:
                pass
        for m in self.managers:
            m.shutdown(timeout=2)

    def make(self, nick: str, **kw) -> PeerManager:
        m = PeerManager(nick, **kw)
        self.managers.append(m)
        return m

    def listening(self, nick: str = "Alice", **kw) -> tuple[PeerManager, int]:
        m = self.make(nick, **kw)
        port = free_port()
        m.start_server(HOST, port)
        wait_event(m, EventKind.SERVER_STARTED)
        return m, port

    def connected_pair(self) -> tuple[PeerManager, PeerManager, int]:
        a, port = self.listening("Alice")
        b = self.make("Bob")
        b.connect(HOST, port)
        wait_event(b, EventKind.PEER_CONNECTED)
        ev = wait_event(a, EventKind.PEER_CONNECTED)
        self.assertEqual(ev.data["nickname"], "Bob")
        return a, b, port


class TestPeerNetworking(NetworkTestCase):
    def test_two_peers_exchange_messages_both_ways(self):
        a, b, _ = self.connected_pair()
        self.assertTrue(a.is_connected and b.is_connected)

        sent = b.send_chat("Hello Alice! 👋\nSecond line")
        ev = wait_event(a, EventKind.MESSAGE_RECEIVED)
        self.assertEqual(ev.data["record"].text, "Hello Alice! 👋\nSecond line")
        self.assertEqual(ev.data["record"].sender, "Bob")
        ack = wait_event(b, EventKind.MESSAGE_DELIVERED)
        self.assertEqual(ack.data["id"], sent.id)

        a.send_chat("Hi Bob")
        ev = wait_event(b, EventKind.MESSAGE_RECEIVED)
        self.assertEqual((ev.data["record"].sender, ev.data["record"].text), ("Alice", "Hi Bob"))

    def test_burst_of_messages_arrive_in_order(self):
        a, b, _ = self.connected_pair()
        for i in range(200):
            b.send_chat(f"message {i}")
        texts = [wait_event(a, EventKind.MESSAGE_RECEIVED).data["record"].text for _ in range(200)]
        self.assertEqual(texts, [f"message {i}" for i in range(200)])
        self.assertEqual(a.connection.stats.messages_received, 200)

    def test_max_size_message_delivered_and_oversize_rejected(self):
        a, b, _ = self.connected_pair()
        big = "é" * MAX_MESSAGE_CHARS                     # multi-byte, exactly at the limit
        b.send_chat(big)
        self.assertEqual(wait_event(a, EventKind.MESSAGE_RECEIVED).data["record"].text, big)
        with self.assertRaises(ValidationError):
            b.send_chat("x" * (MAX_MESSAGE_CHARS + 1))
        with self.assertRaises(ValidationError):
            b.send_chat("   ")

    def test_send_when_not_connected_raises(self):
        m = self.make("Solo")
        with self.assertRaises(NetworkError):
            m.send_chat("hello?")

    def test_graceful_disconnect_detected_by_peer(self):
        a, b, _ = self.connected_pair()
        b.disconnect()
        ev_b = wait_event(b, EventKind.PEER_DISCONNECTED)
        self.assertTrue(ev_b.data["local"])
        ev_a = wait_event(a, EventKind.PEER_DISCONNECTED)
        self.assertFalse(ev_a.data["local"])
        self.assertIn("Bob disconnected", ev_a.data["reason"])
        self.assertFalse(a.is_connected)
        self.assertTrue(a.is_listening, "server keeps listening after the peer leaves")

    def test_abrupt_termination_detected(self):
        a, port = self.listening()
        s = raw_peer(port)
        wait_event(a, EventKind.PEER_CONNECTED)
        s.close()                                           # no BYE: simulates a crash
        ev = wait_event(a, EventKind.PEER_DISCONNECTED)
        self.assertFalse(ev.data["local"])

    def test_reconnect_after_disconnect(self):
        a, b, port = self.connected_pair()
        b.disconnect()
        wait_event(a, EventKind.PEER_DISCONNECTED)
        wait_event(b, EventKind.PEER_DISCONNECTED)
        b.reconnect()
        wait_event(b, EventKind.PEER_CONNECTED)
        wait_event(a, EventKind.PEER_CONNECTED)
        b.send_chat("back again")
        self.assertEqual(wait_event(a, EventKind.MESSAGE_RECEIVED).data["record"].text, "back again")

    def test_connection_refused(self):
        m = self.make("Bob")
        m.connect(HOST, free_port())                         # nobody listening there
        ev = wait_event(m, EventKind.CONNECT_FAILED)
        self.assertIn("refused", ev.data["reason"].lower())
        self.assertFalse(m.is_connecting)

    def test_connect_timeout(self):
        # 10.255.255.1 is a non-routable address: SYNs go unanswered (or the
        # network reports it unreachable). Either way we must fail promptly.
        m = self.make("Bob", connect_timeout=1.0)
        m.connect("10.255.255.1", 5050)
        ev = wait_event(m, EventKind.CONNECT_FAILED, timeout=5)
        self.assertTrue(any(w in ev.data["reason"].lower() for w in ("timed out", "unreachable")), ev.data)

    def test_address_already_in_use(self):
        a, port = self.listening("Alice")
        b = self.make("Bob")
        with self.assertRaises(NetworkError) as ctx:
            b.start_server(HOST, port)
        self.assertIn("already in use", str(ctx.exception))
        with self.assertRaises(NetworkError):               # same instance twice
            a.start_server(HOST, port)

    def test_cannot_connect_to_self(self):
        a, port = self.listening("Alice")
        with self.assertRaises(NetworkError):
            a.connect(HOST, port)

    def test_invalid_input_rejected(self):
        m = self.make("Bob")
        with self.assertRaises(ValidationError):
            m.connect("999.1.1.1", 5050)
        with self.assertRaises(ValidationError):
            m.connect(HOST, 70000)
        with self.assertRaises(ValidationError):
            m.start_server(HOST, "abc")

    def test_server_shutdown_disconnects_peer(self):
        a, b, _ = self.connected_pair()
        a.shutdown()
        ev = wait_event(b, EventKind.PEER_DISCONNECTED)
        self.assertIn("closed the application", ev.data["reason"])
        # port must be free again
        with socket.socket() as s:
            s.connect_ex((HOST, a._server.port or 1))  # just exercising; not asserting result

    def test_stop_and_restart_server_same_port(self):
        a, port = self.listening()
        a.stop_server()
        wait_event(a, EventKind.SERVER_STOPPED)
        a.start_server(HOST, port)
        wait_event(a, EventKind.SERVER_STARTED)

    def test_second_peer_rejected_as_busy(self):
        a, b, port = self.connected_pair()
        c = self.make("Carol")
        c.connect(HOST, port)
        ev = wait_event(c, EventKind.CONNECT_FAILED)
        self.assertIn("already in another chat", ev.data["reason"].lower())
        wait_event(a, EventKind.INCOMING_REJECTED)
        b.send_chat("still here")                            # original chat unaffected
        self.assertEqual(wait_event(a, EventKind.MESSAGE_RECEIVED).data["record"].text, "still here")

    def test_malformed_and_oversized_frames_do_not_break_connection(self):
        a, port = self.listening()
        s = raw_peer(port)
        self.sockets.append(s)
        wait_event(a, EventKind.PEER_CONNECTED)
        s.sendall(b"this is not json\n")
        wait_event(a, EventKind.PROTOCOL_WARNING)
        s.sendall(b"A" * (MAX_FRAME_BYTES + 10_000) + b"\n")  # oversized line
        wait_event(a, EventKind.PROTOCOL_WARNING)
        # a valid chat split into two TCP segments still gets through
        frame = protocol.encode_frame(protocol.make_chat("RawPeer", "valid after garbage"))
        s.sendall(frame[:10]); time.sleep(0.05); s.sendall(frame[10:])
        ev = wait_event(a, EventKind.MESSAGE_RECEIVED)
        self.assertEqual(ev.data["record"].text, "valid after garbage")
        self.assertTrue(a.is_connected)

    def test_chat_before_handshake_is_ignored(self):
        a, port = self.listening()
        s = raw_peer(port, send_hello=False)
        self.sockets.append(s)
        s.sendall(protocol.encode_frame(protocol.make_chat("Sneaky", "no hello yet")))
        wait_event(a, EventKind.PROTOCOL_WARNING)

    def test_handshake_timeout_for_non_chat_client(self):
        a, port = self.listening(handshake_timeout=1.0)
        s = raw_peer(port, send_hello=False)                 # e.g. a port scanner / browser
        self.sockets.append(s)
        ev = wait_event(a, EventKind.INCOMING_REJECTED, timeout=5)
        self.assertIn("Handshake timed out", ev.data["reason"])
        self.assertFalse(a.is_connected)

    def test_wrong_application_rejected(self):
        a, port = self.listening()
        s = socket.create_connection((HOST, port), timeout=5)
        self.sockets.append(s)
        s.sendall(json.dumps({"type": "hello", "app": "other", "version": 1, "nickname": "x"}).encode() + b"\n")
        ev = wait_event(a, EventKind.INCOMING_REJECTED)
        self.assertIn("not a P2P Chat peer", ev.data["reason"])

    def test_idle_timeout_detects_silent_peer(self):
        a, port = self.listening(heartbeat_interval=0.3, idle_timeout=1.5)
        s = raw_peer(port)                                   # sends HELLO, then never answers PINGs
        self.sockets.append(s)
        wait_event(a, EventKind.PEER_CONNECTED)
        ev = wait_event(a, EventKind.PEER_DISCONNECTED, timeout=6)
        self.assertIn("timed out", ev.data["reason"])

    def test_heartbeat_keeps_healthy_link_alive(self):
        a, port = self.listening(heartbeat_interval=0.2, idle_timeout=1.0)
        b = self.make("Bob", heartbeat_interval=0.2, idle_timeout=1.0)
        b.connect(HOST, port)
        wait_event(a, EventKind.PEER_CONNECTED)
        time.sleep(2.5)                                      # > 2x idle timeout with no chat traffic
        self.assertTrue(a.is_connected and b.is_connected)

    def test_raw_peer_receives_ack_and_bye(self):
        a, port = self.listening()
        s = raw_peer(port)
        self.sockets.append(s)
        hello = read_frame_of_type(s, "hello")
        self.assertEqual(hello["nickname"], "Alice")
        wait_event(a, EventKind.PEER_CONNECTED)
        chat = protocol.make_chat("RawPeer", "ack me")
        s.sendall(protocol.encode_frame(chat))
        self.assertEqual(read_frame_of_type(s, "ack"), {"type": "ack", "id": chat["id"]})
        a.disconnect()
        bye = read_frame_of_type(s, "bye")                   # graceful disconnect must send BYE
        self.assertEqual(bye["reason"], "You disconnected.")
        s.settimeout(3)
        self.assertEqual(s.recv(100), b"", "BYE must be followed by an orderly FIN")

    def test_cancel_pending_connection(self):
        m = self.make("Bob", connect_timeout=5.0)
        m.connect("10.255.255.1", 5050)
        wait_event(m, EventKind.CONNECTING)
        self.assertTrue(m.disconnect())
        ev = wait_event(m, EventKind.CONNECT_FAILED)
        self.assertIn("cancelled", ev.data["reason"])
        self.assertFalse(m.is_connecting)


class TestTwoProcesses(unittest.TestCase):
    """Two separate OS processes exchange messages over TCP (like two app instances)."""

    def test_separate_process_peer(self):
        port = free_port()
        helper = ROOT / "tests" / "peer_process.py"
        proc = subprocess.Popen([sys.executable, str(helper), str(port)], cwd=str(ROOT),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        try:
            self.assertEqual(proc.stdout.readline().strip(), "LISTENING")
            m = PeerManager("ParentProcess")
            try:
                m.connect(HOST, port)
                ev = wait_event(m, EventKind.PEER_CONNECTED)
                self.assertEqual(ev.data["nickname"], "ChildProcess")
                m.send_chat("ping from parent ✓")
                reply = wait_event(m, EventKind.MESSAGE_RECEIVED)
                self.assertEqual(reply.data["record"].text, "echo: ping from parent ✓")
                m.send_chat("/quit")
                wait_event(m, EventKind.PEER_DISCONNECTED)
            finally:
                m.shutdown()
            self.assertEqual(proc.wait(timeout=10), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.stdout.close()
            proc.stderr.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
