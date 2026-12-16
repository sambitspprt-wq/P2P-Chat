"""Chat area: header, scrollable message history with bubbles, and the input bar."""

from __future__ import annotations

from typing import Callable

import customtkinter as ctk

from core.message_handler import SYSTEM, ChatRecord
from gui.components import (
    COLORS, Avatar, MessageBubble, SystemMessage, font, neutral_button, primary_button,
)
from utils.config import MAX_MESSAGE_CHARS, MAX_VISIBLE_BUBBLES


class ChatInterface(ctk.CTkFrame):
    def __init__(self, master, *, on_send: Callable[[str], bool], on_clear: Callable[[], None],
                 on_save: Callable[[], None], on_copy: Callable[[str], None]):
        super().__init__(master, fg_color=COLORS["chat_bg"], corner_radius=0)
        self._on_send = on_send
        self._on_copy = on_copy
        self._rows: list[ctk.CTkFrame] = []
        self._bubbles_by_id: dict[str, MessageBubble] = {}
        self._wraplength = 460
        self._resize_job: str | None = None
        self._scroll_job: str | None = None
        self._connected = False

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # ---------------- header ----------------
        header = ctk.CTkFrame(self, fg_color=COLORS["sidebar"], corner_radius=0, height=64)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)
        self.avatar = Avatar(header)
        self.avatar.grid(row=0, column=0, rowspan=2, padx=(18, 12), pady=12)
        self.title = ctk.CTkLabel(header, text="No peer connected", font=font(16, "bold"),
                                  text_color=COLORS["text"], anchor="w")
        self.title.grid(row=0, column=1, sticky="sw", pady=(12, 0))
        self.subtitle = ctk.CTkLabel(header, text="Start listening or connect to a peer to begin chatting",
                                     font=font(12), text_color=COLORS["muted"], anchor="w")
        self.subtitle.grid(row=1, column=1, sticky="nw", pady=(0, 12))
        neutral_button(header, "Save chat", on_save, width=96, height=32).grid(row=0, column=2, rowspan=2, padx=4)
        neutral_button(header, "Clear", on_clear, width=70, height=32).grid(row=0, column=3, rowspan=2, padx=(4, 18))

        # ---------------- messages ----------------
        self.scroll = ctk.CTkScrollableFrame(self, fg_color=COLORS["chat_bg"], corner_radius=0)
        self.scroll.grid(row=1, column=0, sticky="nsew")
        self.scroll.grid_columnconfigure(0, weight=1)
        self.empty_label = ctk.CTkLabel(
            self.scroll, text="No messages yet.\n\n1. Click “Start Listening” on one computer.\n"
                              "2. On the other, enter its IP and port, then click “Connect”.",
            font=font(13), text_color=COLORS["muted"], justify="center")
        self.empty_label.grid(row=0, column=0, pady=120)
        self.scroll.bind("<Configure>", self._on_resize)

        # ---------------- input bar ----------------
        bar = ctk.CTkFrame(self, fg_color=COLORS["sidebar"], corner_radius=0)
        bar.grid(row=2, column=0, sticky="ew")
        bar.grid_columnconfigure(0, weight=1)
        self.input = ctk.CTkTextbox(bar, height=52, corner_radius=10, border_width=1, wrap="word",
                                    fg_color=COLORS["input_bg"], border_color=COLORS["card_border"],
                                    text_color=COLORS["text"], font=font(14))
        self.input.grid(row=0, column=0, sticky="ew", padx=(18, 10), pady=(14, 2))
        self.send_btn = primary_button(bar, "Send", self._send, width=96, height=52)
        self.send_btn.grid(row=0, column=1, padx=(0, 18), pady=(14, 2))
        self.hint = ctk.CTkLabel(bar, text="Enter to send  ·  Shift+Enter for a new line", font=font(11),
                                 text_color=COLORS["muted"], anchor="w")
        self.hint.grid(row=1, column=0, sticky="w", padx=20, pady=(0, 10))
        self.counter = ctk.CTkLabel(bar, text=f"0 / {MAX_MESSAGE_CHARS}", font=font(11),
                                    text_color=COLORS["muted"], anchor="e")
        self.counter.grid(row=1, column=1, sticky="e", padx=20, pady=(0, 10))

        self.input.bind("<Return>", self._on_return)
        self.input.bind("<KP_Enter>", self._on_return)
        self.input.bind("<KeyRelease>", self._update_counter)
        self.set_connected(False)

    # ------------------------------------------------------------------ #
    # Header / state
    # ------------------------------------------------------------------ #
    def set_connected(self, connected: bool, peer: str | None = None, detail: str = "") -> None:
        self._connected = connected
        self.avatar.set_name(peer if connected else None)
        if connected:
            self.title.configure(text=peer or "Peer")
            self.subtitle.configure(text=detail)
            self.send_btn.configure(state="normal")
            self.input.configure(state="normal")
            self.hint.configure(text="Enter to send  ·  Shift+Enter for a new line")
        else:
            self.title.configure(text="No peer connected")
            self.subtitle.configure(text=detail or "Start listening or connect to a peer to begin chatting")
            self.send_btn.configure(state="disabled")
            self.hint.configure(text="Connect to a peer to send messages (your draft is kept)")

    def focus_input(self) -> None:
        self.input.focus_set()

    # ------------------------------------------------------------------ #
    # Messages
    # ------------------------------------------------------------------ #
    def add_record(self, record: ChatRecord) -> None:
        if self.empty_label.winfo_ismapped():
            self.empty_label.grid_remove()
        if record.direction == SYSTEM:
            row = SystemMessage(self.scroll, record, self._wraplength + 80)
        else:
            row = MessageBubble(self.scroll, record, self._wraplength, self._on_copy)
            self._bubbles_by_id[record.id] = row
        row.grid(row=len(self._rows) + 1, column=0, sticky="ew", padx=12)
        self._rows.append(row)
        self._trim()
        self.scroll_to_bottom()

    def mark_delivered(self, message_id: str) -> None:
        bubble = self._bubbles_by_id.get(message_id)
        if bubble is not None:
            bubble.set_delivered(True)

    def clear(self) -> None:
        for row in self._rows:
            row.destroy()
        self._rows.clear()
        self._bubbles_by_id.clear()
        self.empty_label.grid()
        self.scroll_to_bottom()

    def _trim(self) -> None:
        """Keep the widget count bounded so very long chats stay responsive."""
        while len(self._rows) > MAX_VISIBLE_BUBBLES:
            old = self._rows.pop(0)
            if isinstance(old, MessageBubble):
                self._bubbles_by_id.pop(old.record.id, None)
            old.destroy()

    def scroll_to_bottom(self) -> None:
        """Auto-scroll after Tk has laid out the new widget."""
        if self._scroll_job:
            self.after_cancel(self._scroll_job)
        self._scroll_job = self.after(30, self._do_scroll)

    def _do_scroll(self, second_pass: bool = False) -> None:
        self._scroll_job = None
        self.scroll.update_idletasks()
        canvas = self.scroll._parent_canvas
        # Refresh the scroll region ourselves: CTkScrollableFrame only does it on
        # its own <Configure> event, which can arrive after this callback.
        canvas.configure(scrollregion=canvas.bbox("all"))
        canvas.yview_moveto(1.0)
        if not second_pass:   # once more after late geometry changes (text wrapping)
            self._scroll_job = self.after(120, lambda: self._do_scroll(second_pass=True))

    def _on_resize(self, event) -> None:
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(120, lambda w=event.width: self._apply_wrap(w))

    def _apply_wrap(self, width: int) -> None:
        self._resize_job = None
        new = max(220, min(720, int(width * 0.62)))
        if abs(new - self._wraplength) < 12:
            return
        self._wraplength = new
        for row in self._rows:
            row.set_wraplength(new + 80 if isinstance(row, SystemMessage) else new)

    # ------------------------------------------------------------------ #
    # Input
    # ------------------------------------------------------------------ #
    def _on_return(self, event) -> str | None:
        if event.state & 0x0001:          # Shift held -> insert newline (default behaviour)
            return None
        self._send()
        return "break"                    # suppress the newline

    def _send(self) -> None:
        text = self.input.get("1.0", "end-1c")
        if self._on_send(text):
            self.input.delete("1.0", "end")
            self._update_counter()
        self.focus_input()

    def _update_counter(self, _event=None) -> None:
        n = len(self.input.get("1.0", "end-1c").strip())
        self.counter.configure(text=f"{n} / {MAX_MESSAGE_CHARS}",
                               text_color=COLORS["danger"] if n > MAX_MESSAGE_CHARS else COLORS["muted"])
