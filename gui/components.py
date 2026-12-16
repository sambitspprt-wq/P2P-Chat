"""Reusable CustomTkinter widgets and the colour palette."""

from __future__ import annotations

import sys
import tkinter as tk
from typing import Callable

import customtkinter as ctk

from core.message_handler import ERROR, INFO, SUCCESS, WARNING, ChatRecord
from utils.helpers import format_time

# --------------------------------------------------------------------------- #
# Palette - (light, dark) tuples so the whole UI follows the appearance mode
# --------------------------------------------------------------------------- #
COLORS = {
    "window":        ("#eef1f6", "#0f1218"),
    "sidebar":       ("#ffffff", "#161a22"),
    "card":          ("#f4f6fa", "#1c212b"),
    "card_border":   ("#dde2ea", "#272d39"),
    "chat_bg":       ("#f7f8fb", "#12151c"),
    "input_bg":      ("#ffffff", "#1c212b"),
    "text":          ("#1b1f27", "#e7e9ee"),
    "muted":         ("#6b7385", "#8a93a6"),
    "accent":        ("#3b6fe0", "#4f8cff"),
    "accent_hover":  ("#2f5dc4", "#3b74e0"),
    "danger":        ("#d64545", "#e5534b"),
    "danger_hover":  ("#b83737", "#c94640"),
    "neutral_btn":   ("#e3e7ef", "#262c38"),
    "neutral_hover": ("#d3d9e4", "#303747"),
    "sent_bubble":   ("#3b6fe0", "#2f63d8"),
    "sent_text":     ("#ffffff", "#ffffff"),
    "sent_meta":     ("#dbe6ff", "#c3d4ff"),
    "recv_bubble":   ("#ffffff", "#232936"),
    "recv_border":   ("#e1e5ec", "#2c3343"),
    "recv_text":     ("#1b1f27", "#e7e9ee"),
    "system_pill":   ("#e8ebf2", "#1b2029"),
}

LEVEL_COLORS = {
    INFO:    ("#5d6578", "#8a93a6"),
    SUCCESS: ("#1f9d63", "#3ecf8e"),
    WARNING: ("#b7791f", "#f5a524"),
    ERROR:   ("#c53b3b", "#f07171"),
}

STATUS_COLORS = {
    "offline":    ("#9aa1ae", "#6b7280"),
    "listening":  ("#d18b12", "#f5a524"),
    "connecting": ("#3b6fe0", "#4f8cff"),
    "connected":  ("#1f9d63", "#3ecf8e"),
}

IS_WINDOWS = sys.platform.startswith("win")
FONT_FAMILY = "Segoe UI" if IS_WINDOWS else None   # None -> CustomTkinter default


def font(size: int = 13, weight: str = "normal", slant: str = "roman") -> ctk.CTkFont:
    if FONT_FAMILY:
        return ctk.CTkFont(family=FONT_FAMILY, size=size, weight=weight, slant=slant)
    return ctk.CTkFont(size=size, weight=weight, slant=slant)


def resolve(color: tuple[str, str] | str) -> str:
    """Pick the light/dark variant of a colour tuple for plain tkinter widgets."""
    if isinstance(color, str):
        return color
    return color[1] if ctk.get_appearance_mode() == "Dark" else color[0]


# --------------------------------------------------------------------------- #
# Buttons
# --------------------------------------------------------------------------- #
def primary_button(master, text: str, command: Callable, **kw) -> ctk.CTkButton:
    kw.setdefault("height", 36)
    return ctk.CTkButton(master, text=text, command=command, corner_radius=8,
                         fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
                         font=font(13, "bold"), **kw)


def danger_button(master, text: str, command: Callable, **kw) -> ctk.CTkButton:
    kw.setdefault("height", 36)
    return ctk.CTkButton(master, text=text, command=command, corner_radius=8,
                         fg_color=COLORS["danger"], hover_color=COLORS["danger_hover"],
                         font=font(13, "bold"), **kw)


def neutral_button(master, text: str, command: Callable, **kw) -> ctk.CTkButton:
    kw.setdefault("height", 36)
    return ctk.CTkButton(master, text=text, command=command, corner_radius=8,
                         fg_color=COLORS["neutral_btn"], hover_color=COLORS["neutral_hover"],
                         text_color=COLORS["text"], font=font(13), **kw)


class Card(ctk.CTkFrame):
    """Rounded panel with an optional small caps title."""

    def __init__(self, master, title: str = "", **kw):
        super().__init__(master, fg_color=COLORS["card"], corner_radius=12, border_width=1,
                         border_color=COLORS["card_border"], **kw)
        self.grid_columnconfigure(0, weight=1)
        if title:
            ctk.CTkLabel(self, text=title.upper(), font=font(11, "bold"), text_color=COLORS["muted"],
                         anchor="w").grid(row=0, column=0, columnspan=4, sticky="ew", padx=14, pady=(12, 4))


def field_label(master, text: str) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=text, font=font(12), text_color=COLORS["muted"], anchor="w")


# --------------------------------------------------------------------------- #
# Logo + status indicator
# --------------------------------------------------------------------------- #
class Logo(tk.Canvas):
    """Vector logo: two linked nodes inside a rounded square (no image files needed)."""

    def __init__(self, master, size: int = 40):
        super().__init__(master, width=size, height=size, highlightthickness=0, bd=0,
                         bg=resolve(COLORS["sidebar"]))
        self.size = size
        self.draw()

    def draw(self) -> None:
        self.delete("all")
        self.configure(bg=resolve(COLORS["sidebar"]))
        s, r = self.size, self.size * 0.24
        accent = resolve(COLORS["accent"])
        # rounded square
        self.create_polygon(
            r, 0, s - r, 0, s, 0, s, r, s, s - r, s, s, s - r, s, r, s, 0, s, 0, s - r, 0, r, 0, 0,
            smooth=True, fill=accent, outline=accent)
        a, b = (s * 0.30, s * 0.64), (s * 0.70, s * 0.36)
        self.create_line(*a, *b, fill="white", width=max(2, s // 14))
        for (x, y) in (a, b):
            rr = s * 0.13
            self.create_oval(x - rr, y - rr, x + rr, y + rr, fill="white", outline="")


class StatusIndicator(ctk.CTkFrame):
    """Coloured dot + title + detail line."""

    def __init__(self, master, **kw):
        super().__init__(master, fg_color=COLORS["card"], corner_radius=12, border_width=1,
                         border_color=COLORS["card_border"], **kw)
        self.grid_columnconfigure(1, weight=1)
        self.dot = ctk.CTkFrame(self, width=12, height=12, corner_radius=6, fg_color=STATUS_COLORS["offline"])
        self.dot.grid(row=0, column=0, rowspan=2, padx=(14, 10), pady=12)
        self.title = ctk.CTkLabel(self, text="Offline", font=font(14, "bold"), anchor="w",
                                  text_color=COLORS["text"])
        self.title.grid(row=0, column=1, sticky="ew", pady=(10, 0), padx=(0, 12))
        self.detail = ctk.CTkLabel(self, text="Not listening or connected", font=font(12), anchor="w",
                                   text_color=COLORS["muted"], justify="left", wraplength=240)
        self.detail.grid(row=1, column=1, sticky="ew", pady=(0, 10), padx=(0, 12))

    def set_state(self, state: str, title: str, detail: str) -> None:
        if (state, title, detail) == getattr(self, "_last", None):
            return
        self._last = (state, title, detail)
        self.dot.configure(fg_color=STATUS_COLORS.get(state, STATUS_COLORS["offline"]))
        self.title.configure(text=title)
        self.detail.configure(text=detail)


class Avatar(ctk.CTkLabel):
    def __init__(self, master, size: int = 38):
        super().__init__(master, text="?", width=size, height=size, corner_radius=size // 2,
                         fg_color=COLORS["neutral_btn"], text_color=COLORS["muted"], font=font(15, "bold"))

    def set_name(self, name: str | None) -> None:
        if name:
            self.configure(text=name[:1].upper(), fg_color=COLORS["accent"], text_color="#ffffff")
        else:
            self.configure(text="?", fg_color=COLORS["neutral_btn"], text_color=COLORS["muted"])


# --------------------------------------------------------------------------- #
# Chat bubbles
# --------------------------------------------------------------------------- #
class MessageBubble(ctk.CTkFrame):
    """One chat message row. Sent = right/blue, received = left/neutral."""

    def __init__(self, master, record: ChatRecord, wraplength: int,
                 on_copy: Callable[[str], None]):
        super().__init__(master, fg_color="transparent")
        self.record = record
        self._on_copy = on_copy
        sent = record.direction == "sent"
        self.grid_columnconfigure(0 if sent else 1, weight=1)

        self.bubble = ctk.CTkFrame(
            self, corner_radius=14,
            fg_color=COLORS["sent_bubble"] if sent else COLORS["recv_bubble"],
            border_width=0 if sent else 1, border_color=COLORS["recv_border"])
        self.bubble.grid(row=0, column=1 if sent else 0, sticky="e" if sent else "w",
                         padx=(60, 4) if sent else (4, 60), pady=3)

        meta_color = COLORS["sent_meta"] if sent else COLORS["muted"]
        header = f"You  ·  {format_time(record.timestamp)}" if sent else \
            f"{record.sender}  ·  {format_time(record.timestamp)}"
        self.header = ctk.CTkLabel(self.bubble, text=header, font=font(11, "bold"), text_color=meta_color,
                                   anchor="e" if sent else "w", height=16)
        self.header.pack(fill="x", padx=12, pady=(7, 0))

        self.body = ctk.CTkLabel(self.bubble, text=record.text, font=font(14), justify="left", anchor="w",
                                 wraplength=wraplength,
                                 text_color=COLORS["sent_text"] if sent else COLORS["recv_text"])
        self.body.pack(fill="x", padx=12, pady=(1, 2 if sent else 8))

        self.status: ctk.CTkLabel | None = None
        if sent:
            self.status = ctk.CTkLabel(self.bubble, text="", font=font(10), text_color=meta_color,
                                       anchor="e", height=14)
            self.status.pack(fill="x", padx=12, pady=(0, 6))
            self.set_delivered(record.delivered)

        for widget in (self, self.bubble, self.header, self.body, *( [self.status] if self.status else [] )):
            widget.bind("<Button-3>", self._show_menu)          # right-click (Windows/Linux)
            widget.bind("<Button-2>", self._show_menu)          # right-click (macOS)

    def set_delivered(self, delivered: bool) -> None:
        if self.status is not None:
            self.status.configure(text="✓✓ Delivered" if delivered else "✓ Sent")

    def set_wraplength(self, wraplength: int) -> None:
        self.body.configure(wraplength=wraplength)

    def _show_menu(self, event) -> None:
        menu = tk.Menu(self, tearoff=0)
        r = self.record
        sender = "You" if r.direction == "sent" else r.sender
        menu.add_command(label="Copy message", command=lambda: self._on_copy(r.text))
        menu.add_command(label="Copy with sender and time",
                         command=lambda: self._on_copy(f"[{format_time(r.timestamp, True)}] {sender}: {r.text}"))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()


class SystemMessage(ctk.CTkFrame):
    """Centered, subtle status line (connection events, errors)."""

    def __init__(self, master, record: ChatRecord, wraplength: int):
        super().__init__(master, fg_color="transparent")
        self.record = record
        self.label = ctk.CTkLabel(
            self, text=f"{record.text}   {format_time(record.timestamp)}", font=font(12),
            text_color=LEVEL_COLORS.get(record.level, LEVEL_COLORS[INFO]),
            fg_color=COLORS["system_pill"], corner_radius=10, wraplength=wraplength, justify="center")
        self.label.pack(pady=4, ipadx=10, ipady=2)

    def set_wraplength(self, wraplength: int) -> None:
        self.label.configure(wraplength=wraplength)


# --------------------------------------------------------------------------- #
# Toast notifications
# --------------------------------------------------------------------------- #
class Toast(ctk.CTkFrame):
    """Small auto-dismissing notification shown in the top-right corner of a window."""

    _active: list["Toast"] = []

    def __init__(self, master, text: str, level: str = INFO, duration_ms: int = 4500):
        super().__init__(master, corner_radius=10, fg_color=COLORS["card"], border_width=1,
                         border_color=LEVEL_COLORS.get(level, LEVEL_COLORS[INFO]))
        icon = {SUCCESS: "✓", WARNING: "!", ERROR: "✕"}.get(level, "i")
        ctk.CTkLabel(self, text=icon, width=22, font=font(14, "bold"),
                     text_color=LEVEL_COLORS.get(level, LEVEL_COLORS[INFO])).pack(side="left", padx=(12, 4), pady=10)
        ctk.CTkLabel(self, text=text, font=font(12), text_color=COLORS["text"], wraplength=300,
                     justify="left", anchor="w").pack(side="left", padx=(0, 14), pady=10)
        self.bind("<Button-1>", lambda _e: self.dismiss())
        Toast._active = [t for t in Toast._active if t.winfo_exists()]
        Toast._active.append(self)
        self._reposition()
        self.after(duration_ms, self.dismiss)

    def _reposition(self) -> None:
        y = 76          # just below the chat header so header buttons stay clickable
        for toast in Toast._active:
            if toast.winfo_exists():
                toast.place(relx=1.0, x=-18, y=y, anchor="ne")
                toast.update_idletasks()
                y += toast.winfo_height() + 8

    def dismiss(self) -> None:
        if self in Toast._active:
            Toast._active.remove(self)
        if self.winfo_exists():
            self.destroy()
        for toast in Toast._active:
            if toast.winfo_exists():
                toast._reposition()
                break
