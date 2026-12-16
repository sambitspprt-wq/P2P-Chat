"""
GUI integration test: drives the real MainWindow against a real headless peer
over TCP and checks that network events become widgets on the Tk main thread.

Skipped automatically when no display is available (e.g. CI without Xvfb).
Run:  python -m unittest tests.test_gui_smoke -v
"""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    import tkinter as tk
    _root = tk.Tk()
    _root.destroy()
    HAS_DISPLAY = True
except Exception:  # no display / no Tk
    HAS_DISPLAY = False

from core.message_handler import SYSTEM  # noqa: E402
from core.peer_manager import EventKind, PeerManager  # noqa: E402
from tests.test_connection import free_port, wait_event  # noqa: E402
from utils.config import Settings, SettingsStore  # noqa: E402


@unittest.skipUnless(HAS_DISPLAY, "requires a display")
class TestGuiSmoke(unittest.TestCase):
    def setUp(self):
        from gui.main_window import MainWindow
        self.tmp = tempfile.TemporaryDirectory()
        store = SettingsStore(Path(self.tmp.name) / "config.json")
        self.port = free_port()
        self.app = MainWindow(Settings(nickname="GuiUser", listen_port=self.port, sound_enabled=False), store)
        self.peer = PeerManager("HeadlessPeer")

    def tearDown(self):
        self.peer.shutdown()
        try:
            if self.app.winfo_exists():
                self.app.on_close()
        except tk.TclError:          # already destroyed by the test
            pass
        self.tmp.cleanup()

    def pump(self, seconds: float = 0.5, until=None):
        """Run the Tk event loop for a while (or until a condition holds)."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.app.update()
            if until is not None and until():
                return True
            time.sleep(0.01)
        return until() if until else True

    def bubbles(self, direction: str):
        return [r for r in self.app.chat._rows if getattr(r, "record", None) is not None
                and r.record.direction == direction]

    def test_full_session(self):
        app = self.app
        # 1. invalid input is reported, not raised
        app._start_listening("0.0.0.0", "99999")
        self.assertIn("out of range", app.connection_panel.error_label.cget("text"))
        app._connect("300.1.1.1", "5050")
        self.assertIn("not a valid IPv4", app.connection_panel.error_label.cget("text"))

        # 2. start listening through the GUI handler
        app._start_listening("127.0.0.1", str(self.port))
        self.assertTrue(self.pump(2, lambda: app.status.title.cget("text") == "Waiting for a peer"))
        self.assertEqual(app.connection_panel.listen_btn.cget("text"), "Stop Listening")

        # 3. a real peer connects over TCP
        self.peer.connect("127.0.0.1", self.port)
        wait_event(self.peer, EventKind.PEER_CONNECTED)
        self.assertTrue(self.pump(3, lambda: app.manager.is_connected and
                                  app.status.title.cget("text") == "Connected to HeadlessPeer"))
        self.assertEqual(app.chat.title.cget("text"), "HeadlessPeer")
        self.assertEqual(app.chat.send_btn.cget("state"), "normal")

        # 4. incoming message -> received bubble (network thread -> queue -> Tk thread)
        self.peer.send_chat("Hello GUI 👋")
        self.assertTrue(self.pump(3, lambda: len(self.bubbles("received")) == 1))
        self.assertEqual(self.bubbles("received")[0].body.cget("text"), "Hello GUI 👋")

        # 5. typing + Enter in the GUI -> peer receives it, bubble shows "Delivered"
        app.chat.input.insert("1.0", "Reply from the GUI")
        app.chat._send()
        ev = wait_event(self.peer, EventKind.MESSAGE_RECEIVED)
        self.assertEqual(ev.data["record"].text, "Reply from the GUI")
        self.assertEqual(app.chat.input.get("1.0", "end-1c"), "", "input cleared after send")
        self.assertTrue(self.pump(3, lambda: self.bubbles("sent")[0].status.cget("text") == "✓✓ Delivered"))

        # 6. empty message is refused without sending
        app.chat.input.insert("1.0", "   ")
        app.chat._send()
        self.pump(0.3)
        self.assertEqual(len(self.bubbles("sent")), 1)

        # 7. auto-scroll keeps the newest message visible
        for i in range(30):
            self.peer.send_chat(f"bulk {i}")
        self.assertTrue(self.pump(5, lambda: len(self.bubbles("received")) == 31))
        self.pump(0.5)
        self.assertGreater(app.chat.scroll._parent_canvas.yview()[1], 0.99)

        # 8. save chat to a file
        out = Path(self.tmp.name) / "chat.txt"
        count = app.manager.messages.export_text(out)
        content = out.read_text(encoding="utf-8")
        self.assertIn("HeadlessPeer: Hello GUI 👋", content)
        self.assertIn("GuiUser: Reply from the GUI", content)
        self.assertGreater(count, 30)

        # 9. stats page reflects real counters
        app.nav.set("Stats")
        app._show_page("Stats")
        self.pump(0.2)
        self.assertEqual(app.stats_panel._values["msg_recv"].cget("text"), "31")
        self.assertEqual(app.stats_panel._values["msg_sent"].cget("text"), "1")

        # 10. remote peer disconnects -> GUI notices
        self.peer.disconnect()
        self.assertTrue(self.pump(3, lambda: not app.manager.is_connected and
                                  app.chat.send_btn.cget("state") == "disabled"))
        self.assertTrue(any(r.record.direction == SYSTEM and "HeadlessPeer disconnected" in r.record.text
                            for r in app.chat._rows))
        self.assertEqual(app.status.title.cget("text"), "Waiting for a peer")

        # 11. clear chat (bypass confirmation dialog)
        app.manager.messages.clear()
        app.chat.clear()
        self.assertEqual(app.chat._rows, [])

        # 12. closing the window stops the server and releases the port
        app.on_close()
        self.assertFalse(app.manager.is_listening)
        from core.server import PeerServer
        server = PeerServer(lambda sock, addr: sock.close())
        server.start("127.0.0.1", self.port)      # same bind options as the app
        server.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
