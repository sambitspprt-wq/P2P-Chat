"""Sidebar panel: local address, start/stop listening, connect/disconnect/reconnect."""

from __future__ import annotations

from typing import Callable

import customtkinter as ctk

from gui.components import (
    COLORS, LEVEL_COLORS, Card, danger_button, field_label, font, neutral_button, primary_button,
)
from core.message_handler import ERROR
from utils.config import DEFAULT_BIND_HOST
from utils.helpers import get_local_ipv4_addresses

ALL_INTERFACES = "All interfaces (0.0.0.0)"


class ConnectionPanel(ctk.CTkFrame):
    def __init__(self, master, *, listen_port: int, bind_host: str, remote_host: str, remote_port: int,
                 on_start_listening: Callable[[str, str], None], on_stop_listening: Callable[[], None],
                 on_connect: Callable[[str, str], None], on_disconnect: Callable[[], None],
                 on_reconnect: Callable[[], None], on_copy: Callable[[str], None]):
        super().__init__(master, fg_color="transparent")
        self._on_start = on_start_listening
        self._on_stop = on_stop_listening
        self._on_connect = on_connect
        self._on_copy = on_copy
        self._listening = False
        self.grid_columnconfigure(0, weight=1)

        # ---------------- This computer ----------------
        local = Card(self, "This computer")
        local.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        local.grid_columnconfigure((0, 1), weight=1)

        field_label(local, "Your IP address (share this with your peer)").grid(
            row=1, column=0, columnspan=2, sticky="ew", padx=14)
        ip_row = ctk.CTkFrame(local, fg_color="transparent")
        ip_row.grid(row=2, column=0, columnspan=2, sticky="ew", padx=14, pady=(2, 8))
        ip_row.grid_columnconfigure(0, weight=1)
        self.local_ip_label = ctk.CTkLabel(ip_row, text="…", font=font(18, "bold"), anchor="w",
                                           text_color=COLORS["text"])
        self.local_ip_label.grid(row=0, column=0, sticky="w")
        neutral_button(ip_row, "Copy", self._copy_ip, width=54, height=28).grid(row=0, column=1, padx=(4, 0))
        neutral_button(ip_row, "↻", self.refresh_local_ips, width=32, height=28).grid(row=0, column=2, padx=(4, 0))

        field_label(local, "Listen on").grid(row=3, column=0, sticky="ew", padx=(14, 4))
        field_label(local, "Port").grid(row=3, column=1, sticky="ew", padx=(4, 14))
        self.bind_menu = ctk.CTkOptionMenu(local, values=[ALL_INTERFACES], height=32, font=font(12),
                                           dynamic_resizing=False, fg_color=COLORS["neutral_btn"],
                                           button_color=COLORS["neutral_hover"], text_color=COLORS["text"],
                                           button_hover_color=COLORS["card_border"])
        self.bind_menu.grid(row=4, column=0, sticky="ew", padx=(14, 4), pady=(2, 10))
        self.listen_port = ctk.CTkEntry(local, height=32, font=font(13), placeholder_text="5050")
        self.listen_port.insert(0, str(listen_port))
        self.listen_port.grid(row=4, column=1, sticky="ew", padx=(4, 14), pady=(2, 10))

        self.listen_btn = primary_button(local, "Start Listening", self._toggle_listening)
        self.listen_btn.grid(row=5, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 14))

        # ---------------- Connect to peer ----------------
        remote = Card(self, "Connect to a peer")
        remote.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        remote.grid_columnconfigure(0, weight=3)
        remote.grid_columnconfigure(1, weight=2)
        field_label(remote, "Peer IP address").grid(row=1, column=0, sticky="ew", padx=(14, 4))
        field_label(remote, "Peer port").grid(row=1, column=1, sticky="ew", padx=(4, 14))
        self.remote_ip = ctk.CTkEntry(remote, height=32, font=font(13), placeholder_text="e.g. 192.168.1.20")
        if remote_host:
            self.remote_ip.insert(0, remote_host)
        self.remote_ip.grid(row=2, column=0, sticky="ew", padx=(14, 4), pady=(2, 10))
        self.remote_port = ctk.CTkEntry(remote, height=32, font=font(13), placeholder_text="5050")
        self.remote_port.insert(0, str(remote_port))
        self.remote_port.grid(row=2, column=1, sticky="ew", padx=(4, 14), pady=(2, 10))
        self.remote_ip.bind("<Return>", lambda _e: self._connect())
        self.remote_port.bind("<Return>", lambda _e: self._connect())

        self.connect_btn = primary_button(remote, "Connect", self._connect)
        self.connect_btn.grid(row=3, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 8))
        btn_row = ctk.CTkFrame(remote, fg_color="transparent")
        btn_row.grid(row=4, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 14))
        btn_row.grid_columnconfigure((0, 1), weight=1)
        self.disconnect_btn = danger_button(btn_row, "Disconnect", on_disconnect)
        self.disconnect_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.reconnect_btn = neutral_button(btn_row, "Reconnect", on_reconnect)
        self.reconnect_btn.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        # ---------------- inline error ----------------
        self.error_label = ctk.CTkLabel(self, text="", font=font(12), text_color=LEVEL_COLORS[ERROR],
                                        wraplength=290, justify="left", anchor="w")
        self.error_label.grid(row=2, column=0, sticky="ew", padx=4)

        self.refresh_local_ips(select=bind_host)

    # ------------------------------------------------------------------ #
    def refresh_local_ips(self, select: str | None = None) -> None:
        ips = get_local_ipv4_addresses()
        self.local_ip_label.configure(text=ips[0])
        current = select if select is not None else self.selected_bind_host()
        values = [ALL_INTERFACES] + ips
        self.bind_menu.configure(values=values)
        self.bind_menu.set(ALL_INTERFACES if current in (None, "", DEFAULT_BIND_HOST) or current not in ips
                           else current)

    @property
    def local_ip(self) -> str:
        return self.local_ip_label.cget("text")

    def selected_bind_host(self) -> str:
        value = self.bind_menu.get()
        return DEFAULT_BIND_HOST if value == ALL_INTERFACES else value

    def _copy_ip(self) -> None:
        self._on_copy(self.local_ip_label.cget("text"))

    def _toggle_listening(self) -> None:
        self.show_error("")
        if self._listening:
            self._on_stop()
        else:
            self._on_start(self.selected_bind_host(), self.listen_port.get())

    def _connect(self) -> None:
        self.show_error("")
        if self.connect_btn.cget("state") == "disabled":
            return
        self._on_connect(self.remote_ip.get(), self.remote_port.get())

    def show_error(self, text: str) -> None:
        self.error_label.configure(text=text)

    def update_state(self, *, listening: bool, connecting: bool, connected: bool, can_reconnect: bool) -> None:
        """Enable/disable controls to match the current network state."""
        state = (listening, connecting, connected, can_reconnect)
        if state == getattr(self, "_last_state", None):
            return                                   # avoid needless widget redraws
        self._last_state = state
        self._listening = listening
        if listening:
            self.listen_btn.configure(text="Stop Listening", fg_color=COLORS["danger"],
                                      hover_color=COLORS["danger_hover"])
        else:
            self.listen_btn.configure(text="Start Listening", fg_color=COLORS["accent"],
                                      hover_color=COLORS["accent_hover"])
        lock_listen_fields = "disabled" if listening else "normal"
        self.listen_port.configure(state=lock_listen_fields)
        self.bind_menu.configure(state=lock_listen_fields)

        busy = connecting or connected
        self.connect_btn.configure(state="disabled" if busy else "normal",
                                   text="Connecting…" if connecting else ("Connected" if connected else "Connect"))
        self.remote_ip.configure(state="disabled" if busy else "normal")
        self.remote_port.configure(state="disabled" if busy else "normal")
        self.disconnect_btn.configure(state="normal" if busy else "disabled",
                                      text="Cancel" if connecting and not connected else "Disconnect")
        self.reconnect_btn.configure(state="normal" if (can_reconnect and not busy) else "disabled")
