"""Sidebar panels for user settings and live connection statistics."""

from __future__ import annotations

import time
from typing import Callable

import customtkinter as ctk

from core.message_handler import WARNING
from gui.components import COLORS, LEVEL_COLORS, Card, field_label, font, neutral_button, primary_button
from utils.config import MAX_NICKNAME_CHARS, Settings
from utils.helpers import format_bytes, format_duration


class SettingsPanel(ctk.CTkFrame):
    def __init__(self, master, settings: Settings, *, on_nickname: Callable[[str], bool],
                 on_toggle: Callable[[str, bool], None], on_appearance: Callable[[str], None],
                 on_open_logs: Callable[[], None]):
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self._on_nickname = on_nickname

        profile = Card(self, "Profile")
        profile.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        field_label(profile, f"Nickname (shown to your peer, max {MAX_NICKNAME_CHARS})").grid(
            row=1, column=0, sticky="ew", padx=14)
        row = ctk.CTkFrame(profile, fg_color="transparent")
        row.grid(row=2, column=0, sticky="ew", padx=14, pady=(2, 14))
        row.grid_columnconfigure(0, weight=1)
        self.nickname = ctk.CTkEntry(row, height=32, font=font(13))
        self.nickname.insert(0, settings.nickname)
        self.nickname.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.nickname.bind("<Return>", lambda _e: self._apply_nickname())
        primary_button(row, "Save", self._apply_nickname, width=64, height=32).grid(row=0, column=1)
        self.nick_status = ctk.CTkLabel(profile, text="Nickname changes apply to the next connection.",
                                        font=font(11), text_color=COLORS["muted"], anchor="w",
                                        wraplength=280, justify="left")
        self.nick_status.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 10))

        prefs = Card(self, "Preferences")
        prefs.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.sound = ctk.CTkSwitch(prefs, text="Sound on new message", font=font(13),
                                   command=lambda: on_toggle("sound_enabled", bool(self.sound.get())),
                                   progress_color=COLORS["accent"])
        self.sound.grid(row=1, column=0, sticky="w", padx=14, pady=4)
        self.system_msgs = ctk.CTkSwitch(prefs, text="Show connection events in chat", font=font(13),
                                         command=lambda: on_toggle("show_system_messages",
                                                                   bool(self.system_msgs.get())),
                                         progress_color=COLORS["accent"])
        self.system_msgs.grid(row=2, column=0, sticky="w", padx=14, pady=4)
        (self.sound.select if settings.sound_enabled else self.sound.deselect)()
        (self.system_msgs.select if settings.show_system_messages else self.system_msgs.deselect)()

        field_label(prefs, "Appearance").grid(row=3, column=0, sticky="ew", padx=14, pady=(8, 0))
        self.appearance = ctk.CTkSegmentedButton(prefs, values=["Dark", "Light", "System"], font=font(12),
                                                 command=on_appearance, selected_color=COLORS["accent"],
                                                 selected_hover_color=COLORS["accent_hover"])
        self.appearance.set(settings.appearance_mode)
        self.appearance.grid(row=4, column=0, sticky="ew", padx=14, pady=(2, 14))

        security = Card(self, "Security notice")
        security.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(security, text="Messages are sent as plain, unencrypted TCP. Anyone who can "
                                    "monitor your network can read them. Use only on trusted networks "
                                    "and never share passwords or sensitive data.",
                     font=font(12), text_color=LEVEL_COLORS[WARNING], wraplength=262, justify="left",
                     anchor="w").grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 10))
        neutral_button(security, "Open log folder", on_open_logs, height=30).grid(
            row=2, column=0, sticky="ew", padx=14, pady=(0, 14))

    def _apply_nickname(self) -> None:
        if self._on_nickname(self.nickname.get()):
            self.nick_status.configure(text="Saved. Applies to your next connection.",
                                       text_color=LEVEL_COLORS["success"])
        else:
            self.nick_status.configure(text="Invalid nickname.", text_color=LEVEL_COLORS["error"])


class StatsPanel(ctk.CTkFrame):
    ROWS = [
        ("state", "Status"), ("peer", "Peer"), ("address", "Address"), ("direction", "Direction"),
        ("duration", "Connected for"), ("msg_sent", "Messages sent"), ("msg_recv", "Messages received"),
        ("bytes_sent", "Data sent"), ("bytes_recv", "Data received"), ("errors", "Malformed frames"),
        ("listening", "Listening on"), ("session", "Session uptime"),
    ]

    def __init__(self, master):
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        card = Card(self, "Connection statistics")
        card.grid(row=0, column=0, sticky="ew")
        card.grid_columnconfigure(1, weight=1)
        self._values: dict[str, ctk.CTkLabel] = {}
        for i, (key, label) in enumerate(self.ROWS, start=1):
            ctk.CTkLabel(card, text=label, font=font(12), text_color=COLORS["muted"], anchor="w").grid(
                row=i, column=0, sticky="w", padx=(14, 8), pady=3)
            value = ctk.CTkLabel(card, text="—", font=font(12, "bold"), text_color=COLORS["text"], anchor="e")
            value.grid(row=i, column=1, sticky="e", padx=(8, 14), pady=3)
            self._values[key] = value
        ctk.CTkFrame(card, height=8, fg_color="transparent").grid(row=len(self.ROWS) + 1, column=0)
        self._session_start = time.time()

    def update_stats(self, manager) -> None:
        conn = manager.connection
        connected = manager.is_connected
        v = {key: "—" for key, _ in self.ROWS}
        v["state"] = "Connected" if connected else ("Connecting" if manager.is_connecting else
                                                    ("Listening" if manager.is_listening else "Offline"))
        if conn is not None:
            s = conn.stats
            v["peer"] = conn.peer_nickname or "(handshaking)"
            v["address"] = conn.label
            v["direction"] = "Incoming" if conn.direction == "incoming" else "Outgoing"
            v["duration"] = format_duration(time.time() - s.connected_at) if connected else "—"
            v["msg_sent"], v["msg_recv"] = str(s.messages_sent), str(s.messages_received)
            v["bytes_sent"], v["bytes_recv"] = format_bytes(s.bytes_sent), format_bytes(s.bytes_received)
            v["errors"] = str(s.protocol_errors)
        if manager.listen_address:
            v["listening"] = "{}:{}".format(*manager.listen_address)
        v["session"] = format_duration(time.time() - self._session_start)
        for key, label in self._values.items():
            if label.cget("text") != v[key]:
                label.configure(text=v[key])
