"""
Main application window.

Thread-safety model
-------------------
Network threads never touch Tk widgets. The PeerManager puts NetEvent objects
on a ``queue.Queue``; :meth:`MainWindow._poll_events` drains that queue every
50 ms on the Tk main thread (scheduled with ``after()``) and updates the UI.
"""

from __future__ import annotations

import logging
import os
import queue
import subprocess
import sys
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.errors import NetworkError
from core.message_handler import ERROR, INFO, SUCCESS, WARNING
from core.peer_manager import EventKind, NetEvent, PeerManager
from gui.chat_interface import ChatInterface
from gui.components import COLORS, IS_WINDOWS, Logo, StatusIndicator, Toast, font
from gui.connection_panel import ConnectionPanel
from gui.settings_panel import SettingsPanel, StatsPanel
from utils.config import APP_NAME, APP_VERSION, LOG_DIR, Settings, SettingsStore
from utils.helpers import ValidationError, get_best_local_ip, validate_port

log = logging.getLogger(__name__)

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "icons"


class MainWindow(ctk.CTk):
    def __init__(self, settings: Settings, store: SettingsStore | None = None):
        ctk.set_appearance_mode(settings.appearance_mode)
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=COLORS["window"])
        self.settings = settings
        self.store = store
        self.events: queue.Queue[NetEvent] = queue.Queue()
        self.manager = PeerManager(settings.nickname, self.events)
        self._closing = False
        self._unread = 0
        self._poll_job: str | None = None
        self._tick_job: str | None = None

        self.title(APP_NAME)
        self.geometry("1180x760")
        self.minsize(960, 640)
        self._set_icon()
        self._build()

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.bind("<FocusIn>", self._on_focus)
        self.bind_all("<Control-l>", lambda _e: self._clear_chat())
        self.bind_all("<Control-s>", lambda _e: self._save_chat())

        self._system(f"Welcome, {self.manager.nickname}! Start listening so a peer can reach you, "
                     f"or connect to a peer that is already listening.", INFO)
        self._system("Note: messages travel over plain TCP and are NOT encrypted.", WARNING)
        self._refresh_state()
        self._poll_job = self.after(50, self._poll_events)
        self._tick_job = self.after(1000, self._tick)

    # ------------------------------------------------------------------ #
    # Layout
    # ------------------------------------------------------------------ #
    def _set_icon(self) -> None:
        try:
            if IS_WINDOWS and (ASSETS / "app_icon.ico").exists():
                self.iconbitmap(str(ASSETS / "app_icon.ico"))   # also stops CTk replacing our icon
            png = ASSETS / "app_icon.png"
            if png.exists():
                self._icon_img = tk.PhotoImage(file=str(png))
                self.iconphoto(True, self._icon_img)
        except tk.TclError as exc:
            log.debug("Could not set window icon: %s", exc)

    def _build(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ---------------- sidebar ----------------
        sidebar = ctk.CTkFrame(self, width=350, corner_radius=0, fg_color=COLORS["sidebar"])
        sidebar.grid(row=0, column=0, sticky="nsw")
        sidebar.grid_propagate(False)
        sidebar.grid_columnconfigure(0, weight=1)
        sidebar.grid_rowconfigure(3, weight=1)

        brand = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=18, pady=(18, 12))
        self.logo = Logo(brand, 40)
        self.logo.grid(row=0, column=0, rowspan=2, padx=(0, 12))
        ctk.CTkLabel(brand, text=APP_NAME, font=font(20, "bold"), text_color=COLORS["text"],
                     anchor="w").grid(row=0, column=1, sticky="sw")
        ctk.CTkLabel(brand, text=f"Direct TCP messaging  ·  v{APP_VERSION}", font=font(11),
                     text_color=COLORS["muted"], anchor="w").grid(row=1, column=1, sticky="nw")

        self.status = StatusIndicator(sidebar)
        self.status.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 12))

        self.nav = ctk.CTkSegmentedButton(sidebar, values=["Connection", "Settings", "Stats"],
                                          command=self._show_page, font=font(12, "bold"), height=32,
                                          selected_color=COLORS["accent"],
                                          selected_hover_color=COLORS["accent_hover"])
        self.nav.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 10))

        container = ctk.CTkScrollableFrame(sidebar, fg_color=COLORS["sidebar"], corner_radius=0)
        container.grid(row=3, column=0, sticky="nsew", padx=(8, 4))
        container.grid_columnconfigure(0, weight=1)

        s = self.settings
        self.connection_panel = ConnectionPanel(
            container, listen_port=s.listen_port, bind_host=s.bind_host, remote_host=s.last_remote_host,
            remote_port=s.last_remote_port, on_start_listening=self._start_listening,
            on_stop_listening=self._stop_listening, on_connect=self._connect,
            on_disconnect=self._disconnect, on_reconnect=self._reconnect, on_copy=self._copy)
        self.settings_panel = SettingsPanel(container, s, on_nickname=self._set_nickname,
                                            on_toggle=self._toggle_setting, on_appearance=self._set_appearance,
                                            on_open_logs=self._open_logs)
        self.stats_panel = StatsPanel(container)
        self._pages = {"Connection": self.connection_panel, "Settings": self.settings_panel,
                       "Stats": self.stats_panel}
        self.nav.set("Connection")
        self._show_page("Connection")

        self.footer = ctk.CTkLabel(sidebar, text="⚠  Unencrypted — use on trusted networks only",
                                   font=font(11), text_color=COLORS["muted"])
        self.footer.grid(row=4, column=0, sticky="ew", padx=16, pady=(6, 12))

        # ---------------- chat ----------------
        self.chat = ChatInterface(self, on_send=self._send, on_clear=self._clear_chat,
                                  on_save=self._save_chat, on_copy=self._copy)
        self.chat.grid(row=0, column=1, sticky="nsew")

    def _show_page(self, name: str) -> None:
        for page_name, page in self._pages.items():
            if page_name == name:
                page.grid(row=0, column=0, sticky="nsew", padx=8, pady=(0, 8))
            else:
                page.grid_remove()
        if name == "Stats":
            self.stats_panel.update_stats(self.manager)

    # ------------------------------------------------------------------ #
    # Event queue (runs on the Tk main thread)
    # ------------------------------------------------------------------ #
    def _poll_events(self) -> None:
        self._poll_job = None
        handled = 0
        for _ in range(200):                     # bounded batch keeps the UI responsive
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            handled += 1
            try:
                self._handle_event(event)
            except Exception:                    # one bad event must not stop the loop
                log.exception("Error handling %s", event.kind)
        if handled and not self._closing:
            self._refresh_state()                # once per batch, not per event
        if not self._closing:
            self._poll_job = self.after(50, self._poll_events)

    def _handle_event(self, ev: NetEvent) -> None:
        d = ev.data
        k = ev.kind
        if k == EventKind.SERVER_STARTED:
            shown = get_best_local_ip() if d["host"] == "0.0.0.0" else d["host"]
            self._system(f"Server started on {d['host']}:{d['port']}. Waiting for a peer… "
                         f"(peers connect to {shown}:{d['port']})", SUCCESS)
        elif k == EventKind.SERVER_STOPPED:
            self._system(f"Server stopped ({d.get('reason', '')}).", INFO)
        elif k == EventKind.CONNECTING:
            self._system(f"Connecting to {d['host']}:{d['port']}…", INFO)
        elif k == EventKind.CONNECT_FAILED:
            msg = f"Connection failed: {d['reason']}"
            self._system(msg, ERROR if "cancelled" not in d["reason"] else INFO)
            if "cancelled" not in d["reason"]:
                self.connection_panel.show_error(d["reason"])
                self._toast(msg, ERROR)
        elif k == EventKind.INCOMING:
            self._system(f"Incoming connection from {d['host']}:{d['port']} — verifying…", INFO)
        elif k == EventKind.INCOMING_REJECTED:
            self._system(f"Rejected connection from {d['host']}:{d['port']}: {d['reason']}", WARNING)
        elif k == EventKind.PEER_CONNECTED:
            how = "connected to you" if d["direction"] == "incoming" else "you connected"
            self._system(f"Connection established with {d['nickname']} ({d['host']}:{d['port']}).", SUCCESS)
            self.chat.set_connected(True, d["nickname"], f"{d['host']}:{d['port']}  ·  {how}  ·  plain TCP")
            self.connection_panel.show_error("")
            self._toast(f"Connected to {d['nickname']}", SUCCESS)
            self._notify_sound()
            self.chat.focus_input()
        elif k == EventKind.PEER_DISCONNECTED:
            reason = d["reason"]
            if not d["local"] and not reason.startswith(d["nickname"]):
                reason = f"Peer disconnected: {reason}"
            self._system(reason, INFO if d["local"] else WARNING)
            hint = "Click Reconnect to try again" if self.manager.last_remote else \
                "Waiting for the peer to reconnect" if self.manager.is_listening else ""
            self.chat.set_connected(False, detail=f"{d['nickname']} disconnected. {hint}".strip())
            if not d["local"]:
                self._toast(f"{d['nickname']} disconnected", WARNING)
        elif k == EventKind.MESSAGE_RECEIVED:
            self.chat.add_record(d["record"])
            self._notify_sound()
            if self.focus_displayof() is None:  # window not focused -> unread badge in title
                self._unread += 1
                self.title(f"({self._unread}) {APP_NAME}")
        elif k == EventKind.MESSAGE_DELIVERED:
            self.chat.mark_delivered(d["id"])
        elif k == EventKind.PROTOCOL_WARNING:
            self._system(d["detail"], WARNING)

    def _tick(self) -> None:
        """Once per second: refresh status text and statistics."""
        self._tick_job = None
        if self._closing:
            return
        self._refresh_state()
        if self.stats_panel.winfo_ismapped():
            self.stats_panel.update_stats(self.manager)
        self._tick_job = self.after(1000, self._tick)

    def _refresh_state(self) -> None:
        m = self.manager
        conn = m.connection
        connected, connecting, listening = m.is_connected, m.is_connecting, m.is_listening
        if connected and conn is not None:
            self.status.set_state("connected", f"Connected to {conn.peer_nickname}",
                                  f"{conn.label}  ·  {conn.direction}")
        elif connecting:
            target = conn.label if conn is not None else ("{}:{}".format(*m.last_remote) if m.last_remote else "")
            self.status.set_state("connecting", "Connecting…", f"Handshaking with {target}")
        elif listening:
            host, port = m.listen_address
            shown = self.connection_panel.local_ip if host == "0.0.0.0" else host
            self.status.set_state("listening", "Waiting for a peer", f"Listening on {shown}:{port}")
        else:
            self.status.set_state("offline", "Offline", "Not listening or connected")
        self.connection_panel.update_state(listening=listening, connecting=connecting and not connected,
                                           connected=connected, can_reconnect=m.last_remote is not None)

    # ------------------------------------------------------------------ #
    # User actions
    # ------------------------------------------------------------------ #
    def _start_listening(self, host: str, port_text: str) -> None:
        try:
            port = validate_port(port_text)
            self.manager.start_server(host, port)
        except (ValidationError, NetworkError) as exc:
            self._report_error(str(exc))
            return
        self.settings.listen_port, self.settings.bind_host = port, host
        self._save_settings()
        self._refresh_state()

    def _stop_listening(self) -> None:
        self.manager.stop_server()
        self._refresh_state()

    def _connect(self, host: str, port_text: str) -> None:
        try:
            self.manager.connect(host, port_text)
        except (ValidationError, NetworkError) as exc:
            self._report_error(str(exc))
            return
        host, port = self.manager.last_remote
        self.settings.last_remote_host, self.settings.last_remote_port = host, port
        self._save_settings()
        self._refresh_state()

    def _reconnect(self) -> None:
        try:
            self.manager.reconnect()
        except (ValidationError, NetworkError) as exc:
            self._report_error(str(exc))
        self._refresh_state()

    def _disconnect(self) -> None:
        self.manager.disconnect()
        self._refresh_state()

    def _send(self, text: str) -> bool:
        if not self.manager.is_connected:
            self._toast("You are not connected to a peer.", WARNING)
            return False
        try:
            record = self.manager.send_chat(text)
        except ValidationError as exc:
            self._toast(str(exc), WARNING)
            return False
        except NetworkError as exc:
            self._report_error(str(exc), inline=False)
            return False
        self.chat.add_record(record)
        return True

    def _clear_chat(self) -> None:
        if not self.manager.messages.history():
            return
        if messagebox.askyesno(APP_NAME, "Clear the whole conversation from this window?\n"
                                         "(Save it first if you want to keep it.)", parent=self):
            self.manager.messages.clear()
            self.chat.clear()

    def _save_chat(self) -> None:
        if not self.manager.messages.history():
            self._toast("There is nothing to save yet.", INFO)
            return
        conn = self.manager.connection
        peer = (conn.peer_nickname if conn and conn.peer_nickname else "chat").replace(" ", "_")
        safe_peer = "".join(c for c in peer if c.isalnum() or c in "_-") or "chat"
        path = filedialog.asksaveasfilename(
            parent=self, title="Save conversation", defaultextension=".txt",
            initialfile=f"p2p_chat_{safe_peer}_{datetime.now():%Y%m%d_%H%M}.txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if not path:
            return
        try:
            count = self.manager.messages.export_text(path, title=f"Participant: {self.manager.nickname}")
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not save the chat:\n{exc}", parent=self)
            return
        self._toast(f"Saved {count} entries to {Path(path).name}", SUCCESS)

    def _set_nickname(self, value: str) -> bool:
        try:
            self.manager.nickname = value
        except ValidationError as exc:
            self._toast(str(exc), WARNING)
            return False
        self.settings.nickname = self.manager.nickname
        self._save_settings()
        return True

    def _toggle_setting(self, key: str, value: bool) -> None:
        setattr(self.settings, key, value)
        self._save_settings()

    def _set_appearance(self, mode: str) -> None:
        ctk.set_appearance_mode(mode)
        self.settings.appearance_mode = mode
        self._save_settings()
        self.after(50, self.logo.draw)          # plain tk.Canvas needs a manual recolor

    def _open_logs(self) -> None:
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            if IS_WINDOWS:
                os.startfile(LOG_DIR)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(LOG_DIR)])
        except OSError as exc:
            messagebox.showinfo(APP_NAME, f"Log folder:\n{LOG_DIR}\n\n({exc})", parent=self)

    def _copy(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        self._toast("Copied to clipboard", INFO)

    # ------------------------------------------------------------------ #
    # Feedback helpers
    # ------------------------------------------------------------------ #
    def _system(self, text: str, level: str = INFO) -> None:
        record = self.manager.messages.record_system(text, level)
        if self.settings.show_system_messages or level == ERROR:
            self.chat.add_record(record)

    def _toast(self, text: str, level: str = INFO) -> None:
        if not self._closing:
            Toast(self, text, level)

    def _report_error(self, text: str, inline: bool = True) -> None:
        log.info("User-facing error: %s", text)
        self._system(text, ERROR)
        if inline:
            self.connection_panel.show_error(text)
        self._toast(text, ERROR)

    def _notify_sound(self) -> None:
        if not self.settings.sound_enabled:
            return
        if IS_WINDOWS:
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONASTERISK)   # asynchronous system sound
                return
            except Exception:
                pass
        self.bell()

    def _on_focus(self, _event=None) -> None:
        if self._unread:
            self._unread = 0
            self.title(APP_NAME)

    def _save_settings(self) -> None:
        if self.store is not None:
            self.store.save(self.settings)

    # ------------------------------------------------------------------ #
    # Shutdown
    # ------------------------------------------------------------------ #
    def on_close(self) -> None:
        """Window close: confirm if chatting, then close sockets cleanly before exiting."""
        if self._closing:
            return
        if self.manager.is_connected:
            conn = self.manager.connection
            who = conn.peer_nickname if conn else "your peer"
            if not messagebox.askyesno(APP_NAME, f"You are connected to {who}.\nDisconnect and exit?",
                                       parent=self):
                return
        self._closing = True
        for job in (self._poll_job, self._tick_job):
            if job:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
        try:
            self.manager.shutdown(timeout=2.5)     # sends BYE, stops the server, joins threads
        except Exception:
            log.exception("Error during network shutdown")
        self._save_settings()
        log.info("Application closed")
        self.destroy()
