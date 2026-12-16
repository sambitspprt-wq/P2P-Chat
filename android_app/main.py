"""
P2P Chat - Android app (Kivy).

Uses exactly the same networking code (core/, utils/) and wire protocol as the
Windows desktop app, so a phone and a PC can chat with each other directly
over Wi-Fi.

Thread-safety: network threads only put NetEvent objects on a queue.Queue;
Clock.schedule_interval drains it on the Kivy main thread (same model as the
desktop app's Tk after() loop).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
if not (HERE / "core").is_dir():          # running from the source tree: use ../core and ../utils
    sys.path.insert(1, str(HERE.parent))

IS_ANDROID = "ANDROID_ARGUMENT" in os.environ or "ANDROID_PRIVATE" in os.environ
# MIXED: Kivy logs through its own logger but does NOT hijack sys.stderr, which
# would otherwise loop with our console log handler (RecursionError).
os.environ.setdefault("KIVY_LOG_MODE", "MIXED")
if not IS_ANDROID:                         # phone-shaped window when testing on a desktop
    from kivy.config import Config
    Config.set("graphics", "width", "420")
    Config.set("graphics", "height", "820")
    Config.set("input", "mouse", "mouse,multitouch_on_demand")

import logging  # noqa: E402
import queue  # noqa: E402

from kivy.animation import Animation  # noqa: E402
from kivy.app import App  # noqa: E402
from kivy.clock import Clock  # noqa: E402
from kivy.core.clipboard import Clipboard  # noqa: E402
from kivy.core.window import Window  # noqa: E402
from kivy.lang import Builder  # noqa: E402
from kivy.metrics import dp, sp  # noqa: E402
from kivy.properties import BooleanProperty, ColorProperty, ObjectProperty, StringProperty  # noqa: E402
from kivy.uix.boxlayout import BoxLayout  # noqa: E402
from kivy.uix.button import Button  # noqa: E402
from kivy.uix.floatlayout import FloatLayout  # noqa: E402
from kivy.uix.label import Label  # noqa: E402
from kivy.uix.screenmanager import Screen  # noqa: E402
from kivy.uix.widget import Widget  # noqa: E402

from core.errors import NetworkError  # noqa: E402
from core.message_handler import ERROR, INFO, SENT, SUCCESS, SYSTEM, WARNING, ChatRecord  # noqa: E402
from core.peer_manager import EventKind, NetEvent, PeerManager  # noqa: E402
from utils.config import APP_VERSION, CONFIG_FILE, MAX_MESSAGE_CHARS, SettingsStore  # noqa: E402
from utils.helpers import ValidationError, format_time, get_best_local_ip, validate_port  # noqa: E402
from utils.logger import setup_logging  # noqa: E402

log = logging.getLogger("android_app")


def rgb(hex_color: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, alpha)


# Same palette as the desktop dark theme
C = {
    "bg": rgb("#0f1218"), "bar": rgb("#161a22"), "card": rgb("#1c212b"), "border": rgb("#272d39"),
    "input": rgb("#12151c"), "text": rgb("#e7e9ee"), "muted": rgb("#8a93a6"),
    "accent": rgb("#4f8cff"), "accent_dn": rgb("#3b74e0"), "danger": rgb("#e5534b"),
    "danger_dn": rgb("#c94640"), "neutral": rgb("#262c38"), "neutral_dn": rgb("#303747"),
    "sent": rgb("#2f63d8"), "sent_meta": rgb("#c3d4ff"), "recv": rgb("#232936"), "pill": rgb("#1b2029"),
}
LEVEL = {INFO: rgb("#8a93a6"), SUCCESS: rgb("#3ecf8e"), WARNING: rgb("#f5a524"), ERROR: rgb("#f07171")}
STATUS = {"offline": rgb("#6b7280"), "listening": rgb("#f5a524"),
          "connecting": rgb("#4f8cff"), "connected": rgb("#3ecf8e")}

KV = """
#:import dp kivy.metrics.dp

<RoundButton>:
    background_normal: ''
    background_down: ''
    background_disabled_normal: ''
    background_disabled_down: ''
    background_color: 0, 0, 0, 0
    color: 1, 1, 1, 1
    bold: True
    font_size: '15sp'
    size_hint_y: None
    height: dp(46)
    opacity: 0.4 if self.disabled else 1
    canvas.before:
        Color:
            rgba: self.bg if self.state == 'normal' else self.bg_down
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(10)]

<Card>:
    orientation: 'vertical'
    size_hint_y: None
    height: self.minimum_height
    padding: dp(14)
    spacing: dp(8)
    canvas.before:
        Color:
            rgba: app.c('card')
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(14)]
        Color:
            rgba: app.c('border')
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, dp(14))
            width: 1

<Caption@Label>:
    color: app.c('muted')
    font_size: '13sp'
    size_hint_y: None
    text_size: self.width, None
    height: self.texture_size[1]
    halign: 'left'

<Heading@Label>:
    color: app.c('muted')
    font_size: '12sp'
    bold: True
    size_hint_y: None
    text_size: self.width, None
    height: self.texture_size[1] + dp(2)
    halign: 'left'

<Field@TextInput>:
    size_hint_y: None
    height: dp(46)
    multiline: False
    write_tab: False
    background_normal: ''
    background_active: ''
    background_disabled_normal: ''
    background_color: app.c('input')
    foreground_color: app.c('text')
    disabled_foreground_color: app.c('muted')
    cursor_color: app.c('accent')
    hint_text_color: app.c('muted')
    font_size: '16sp'
    padding: [dp(12), (self.height - self.line_height) / 2, dp(12), 0]

<Logo>:
    size_hint: None, None
    size: dp(32), dp(32)
    canvas:
        Color:
            rgba: app.c('accent')
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(8)]
        Color:
            rgba: 1, 1, 1, 1
        Line:
            points: [self.x + self.width * .30, self.y + self.height * .36, self.x + self.width * .70, self.y + self.height * .64]
            width: dp(1.6)
        Ellipse:
            pos: self.x + self.width * .30 - dp(4), self.y + self.height * .36 - dp(4)
            size: dp(8), dp(8)
        Ellipse:
            pos: self.x + self.width * .70 - dp(4), self.y + self.height * .64 - dp(4)
            size: dp(8), dp(8)

<StatusDot>:
    size_hint: None, None
    size: dp(11), dp(11)
    canvas:
        Color:
            rgba: self.color
        Ellipse:
            pos: self.pos
            size: self.size

<ConnectScreen>:
    ScrollView:
        do_scroll_x: False
        bar_width: dp(3)
        BoxLayout:
            orientation: 'vertical'
            size_hint_y: None
            height: self.minimum_height
            padding: dp(14)
            spacing: dp(12)

            Card:
                Heading:
                    text: 'THIS PHONE'
                Caption:
                    text: 'Your IP address (share this with your peer)'
                BoxLayout:
                    size_hint_y: None
                    height: dp(46)
                    spacing: dp(8)
                    Label:
                        id: local_ip
                        text: '...'
                        bold: True
                        font_size: '24sp'
                        color: app.c('text')
                        text_size: self.size
                        halign: 'left'
                        valign: 'middle'
                    RoundButton:
                        text: 'Copy'
                        size_hint_x: None
                        width: dp(70)
                        bg: app.c('neutral')
                        bg_down: app.c('neutral_dn')
                        on_release: app.copy_ip()
                    RoundButton:
                        text: 'Refresh'
                        size_hint_x: None
                        width: dp(84)
                        bg: app.c('neutral')
                        bg_down: app.c('neutral_dn')
                        on_release: app.refresh_ip()
                Caption:
                    text: 'Port to listen on'
                Field:
                    id: listen_port
                    input_filter: 'int'
                    input_type: 'number'
                    hint_text: '5050'
                RoundButton:
                    id: listen_btn
                    text: 'Start Listening'
                    on_release: app.toggle_listening()

            Card:
                Heading:
                    text: 'CONNECT TO A PEER'
                Caption:
                    text: 'Peer IP address'
                Field:
                    id: remote_ip
                    hint_text: 'e.g. 192.168.1.20'
                Caption:
                    text: 'Peer port'
                Field:
                    id: remote_port
                    input_filter: 'int'
                    input_type: 'number'
                    hint_text: '5050'
                    on_text_validate: app.connect()
                RoundButton:
                    id: connect_btn
                    text: 'Connect'
                    on_release: app.connect()
                BoxLayout:
                    size_hint_y: None
                    height: dp(46)
                    spacing: dp(8)
                    RoundButton:
                        id: disconnect_btn
                        text: 'Disconnect'
                        bg: app.c('danger')
                        bg_down: app.c('danger_dn')
                        on_release: app.disconnect()
                    RoundButton:
                        id: reconnect_btn
                        text: 'Reconnect'
                        bg: app.c('neutral')
                        bg_down: app.c('neutral_dn')
                        on_release: app.reconnect()

            Label:
                id: error_label
                text: ''
                color: app.lc('error')
                font_size: '14sp'
                size_hint_y: None
                text_size: self.width, None
                height: self.texture_size[1] if self.text else 0
                halign: 'left'

            RoundButton:
                id: open_chat_btn
                text: 'Open chat'
                on_release: app.show_chat()

            Card:
                Heading:
                    text: 'PROFILE & CONVERSATION'
                Caption:
                    text: 'Nickname (shown to your peer)'
                BoxLayout:
                    size_hint_y: None
                    height: dp(46)
                    spacing: dp(8)
                    Field:
                        id: nickname
                        on_text_validate: app.save_nickname()
                    RoundButton:
                        text: 'Save'
                        size_hint_x: None
                        width: dp(80)
                        on_release: app.save_nickname()
                BoxLayout:
                    size_hint_y: None
                    height: dp(46)
                    spacing: dp(8)
                    RoundButton:
                        text: 'Copy chat'
                        bg: app.c('neutral')
                        bg_down: app.c('neutral_dn')
                        on_release: app.copy_chat()
                    RoundButton:
                        text: 'Clear chat'
                        bg: app.c('neutral')
                        bg_down: app.c('neutral_dn')
                        on_release: app.clear_chat()

            Label:
                text: 'Messages are sent as plain, unencrypted TCP. Use only on trusted Wi-Fi networks and never share passwords.  -  v' + app.version
                color: app.lc('warning')
                font_size: '12sp'
                size_hint_y: None
                text_size: self.width, None
                height: self.texture_size[1] + dp(8)
                halign: 'center'

<ChatScreen>:
    BoxLayout:
        orientation: 'vertical'
        BoxLayout:
            size_hint_y: None
            height: dp(62)
            padding: dp(8)
            spacing: dp(8)
            canvas.before:
                Color:
                    rgba: app.c('bar')
                Rectangle:
                    pos: self.pos
                    size: self.size
            RoundButton:
                text: 'Back'
                size_hint_x: None
                width: dp(70)
                bg: app.c('neutral')
                bg_down: app.c('neutral_dn')
                on_release: app.show_connect()
            BoxLayout:
                orientation: 'vertical'
                Label:
                    id: peer_name
                    text: 'No peer connected'
                    bold: True
                    font_size: '17sp'
                    color: app.c('text')
                    text_size: self.size
                    halign: 'left'
                    valign: 'bottom'
                    shorten: True
                Label:
                    id: peer_detail
                    text: ''
                    font_size: '12sp'
                    color: app.c('muted')
                    text_size: self.size
                    halign: 'left'
                    valign: 'top'
                    shorten: True
            RoundButton:
                id: end_btn
                text: 'End'
                size_hint_x: None
                width: dp(64)
                bg: app.c('danger')
                bg_down: app.c('danger_dn')
                on_release: app.disconnect()
        ScrollView:
            id: scroll
            do_scroll_x: False
            bar_width: dp(3)
            BoxLayout:
                id: messages
                orientation: 'vertical'
                size_hint_y: None
                height: self.minimum_height
                padding: [dp(6), dp(10), dp(6), dp(10)]
                spacing: dp(4)
        BoxLayout:
            size_hint_y: None
            height: dp(64)
            padding: dp(8)
            spacing: dp(8)
            canvas.before:
                Color:
                    rgba: app.c('bar')
                Rectangle:
                    pos: self.pos
                    size: self.size
            Field:
                id: input
                hint_text: 'Type a message'
                text_validate_unfocus: False
                on_text_validate: app.send_message()
            RoundButton:
                id: send_btn
                text: 'Send'
                size_hint_x: None
                width: dp(80)
                on_release: app.send_message()

<RootView>:
    canvas.before:
        Color:
            rgba: app.c('bg')
        Rectangle:
            pos: self.pos
            size: self.size
    BoxLayout:
        orientation: 'vertical'
        BoxLayout:
            size_hint_y: None
            height: dp(58)
            padding: [dp(14), dp(10)]
            spacing: dp(10)
            canvas.before:
                Color:
                    rgba: app.c('bar')
                Rectangle:
                    pos: self.pos
                    size: self.size
            Logo:
                pos_hint: {'center_y': .5}
            Label:
                text: 'P2P Chat'
                bold: True
                font_size: '19sp'
                color: app.c('text')
                size_hint_x: None
                width: self.texture_size[0]
            Widget:
            StatusDot:
                id: dot
                pos_hint: {'center_y': .5}
            Label:
                id: status_text
                text: 'Offline'
                font_size: '13sp'
                color: app.c('text')
                size_hint_x: None
                width: min(self.texture_size[0], root.width * .5)
                text_size: None, None
                shorten: True
        ScreenManager:
            id: sm
            ConnectScreen:
                id: connect_screen
                name: 'connect'
            ChatScreen:
                id: chat_screen
                name: 'chat'
"""


class RoundButton(Button):
    bg = ColorProperty(C["accent"])
    bg_down = ColorProperty(C["accent_dn"])


class Card(BoxLayout):
    pass


class Logo(Widget):
    pass


class StatusDot(Widget):
    color = ColorProperty(STATUS["offline"])


class ConnectScreen(Screen):
    pass


class ChatScreen(Screen):
    pass


class RootView(FloatLayout):
    pass


# --------------------------------------------------------------------------- #
# Chat bubbles
# --------------------------------------------------------------------------- #
class _Pill(BoxLayout):
    """Box with a rounded coloured background."""

    bg = ColorProperty(C["recv"])

    def __init__(self, **kw):
        super().__init__(**kw)
        with self.canvas.before:
            from kivy.graphics import Color, RoundedRectangle
            self._color = Color(rgba=self.bg)
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(14)])
        self.bind(pos=self._sync, size=self._sync, bg=self._sync)

    def _sync(self, *_):
        self._color.rgba = self.bg
        self._rect.pos, self._rect.size = self.pos, self.size


def _fit_label(text: str, font_size: float, color, max_width: float, bold: bool = False,
               halign: str = "left") -> Label:
    """A label sized to its text, wrapping at max_width."""
    lbl = Label(text=text, font_size=font_size, color=color, bold=bold, halign=halign,
                valign="top", size_hint=(None, None))
    lbl.texture_update()
    width = min(lbl.texture_size[0], max_width)
    lbl.text_size = (width, None)
    lbl.texture_update()
    lbl.size = (width, lbl.texture_size[1])
    return lbl


class MessageRow(BoxLayout):
    """A full-width row holding one bubble (sent = right, received = left) or a system pill."""

    record = ObjectProperty(None)
    delivered = BooleanProperty(False)

    def __init__(self, record: ChatRecord, max_width: float, **kw):
        super().__init__(orientation="horizontal", size_hint_y=None, **kw)
        self.record = record
        self._long_press = None
        self.status_label: Label | None = None
        self._build(max_width)

    def _build(self, max_width: float) -> None:
        self.clear_widgets()
        r = self.record
        pad_x, pad_y = dp(12), dp(7)
        inner = max_width - 2 * pad_x

        if r.direction == SYSTEM:
            body = _fit_label(f"{r.text}   {format_time(r.timestamp)}", sp(12.5), LEVEL.get(r.level, LEVEL[INFO]),
                              inner + dp(40), halign="center")
            pill = _Pill(size_hint=(None, None), padding=(pad_x, dp(5)), bg=C["pill"])
            pill.add_widget(body)
            pill.size = (body.width + 2 * pad_x, body.height + dp(10))
            self.add_widget(Widget())
            self.add_widget(pill)
            self.add_widget(Widget())
            self.height = pill.height + dp(4)
            return

        sent = r.direction == SENT
        who = "You" if sent else r.sender
        header = _fit_label(f"{who}  -  {format_time(r.timestamp)}", sp(11.5),
                            C["sent_meta"] if sent else C["muted"], inner, bold=True)
        body = _fit_label(r.text, sp(15.5), (1, 1, 1, 1) if sent else C["text"], inner)
        parts = [header, body]
        if sent:
            self.status_label = _fit_label("Delivered" if r.delivered else "Sent", sp(10.5),
                                           C["sent_meta"], inner, halign="right")
            self.status_label.text_size = (None, None)
            parts.append(self.status_label)

        content_w = max(p.width for p in parts)
        content_w = max(content_w, dp(64))
        for p in parts:                       # equal widths so halign works inside the bubble
            p.width = content_w
            p.text_size = (content_w, None)
        bubble = _Pill(orientation="vertical", size_hint=(None, None), padding=(pad_x, pad_y),
                       spacing=dp(2), bg=C["sent"] if sent else C["recv"])
        for p in parts:
            bubble.add_widget(p)
        bubble.size = (content_w + 2 * pad_x, sum(p.height for p in parts) + dp(2) * (len(parts) - 1) + 2 * pad_y)
        if sent:
            self.add_widget(Widget())
            self.add_widget(bubble)
        else:
            self.add_widget(bubble)
            self.add_widget(Widget())
        self.height = bubble.height + dp(4)

    def set_delivered(self) -> None:
        self.record.delivered = True
        if self.status_label is not None:
            self.status_label.text = "Delivered"

    def relayout(self, max_width: float) -> None:
        self._build(max_width)

    # long-press to copy
    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos) and self.record.direction != SYSTEM:
            self._long_press = Clock.schedule_once(lambda _dt: App.get_running_app().copy_text(
                self.record.text, "Message copied"), 0.6)
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if self._long_press and (abs(touch.x - touch.ox) > dp(8) or abs(touch.y - touch.oy) > dp(8)):
            self._long_press.cancel()
            self._long_press = None
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        if self._long_press:
            self._long_press.cancel()
            self._long_press = None
        return super().on_touch_up(touch)


# --------------------------------------------------------------------------- #
# Application
# --------------------------------------------------------------------------- #
class P2PChatApp(App):
    title = "P2P Chat"
    version = StringProperty(APP_VERSION)
    MAX_ROWS = 300

    def c(self, name: str):
        return C[name]

    def lc(self, level: str):
        return LEVEL[level]

    # ------------------------------------------------------------------ #
    def build(self):
        setup_logging()
        log.info("P2P Chat Android UI starting (android=%s)", IS_ANDROID)
        Window.clearcolor = C["bg"]
        Window.softinput_mode = "below_target"      # keep the text box above the keyboard
        self.store = SettingsStore()
        first_run = not CONFIG_FILE.exists()
        self.settings = self.store.load()
        if first_run:
            self.settings.nickname = "Phone"
        self.events: queue.Queue[NetEvent] = queue.Queue()
        self.manager = PeerManager(self.settings.nickname, self.events)
        self.rows_by_id: dict[str, MessageRow] = {}

        Builder.load_string(KV)
        self.root_view = RootView()
        ids = self.root_view.ids
        self.cs = ids.connect_screen.ids
        self.ch = ids.chat_screen.ids
        self.sm = ids.sm
        self.cs.listen_port.text = str(self.settings.listen_port)
        self.cs.remote_ip.text = self.settings.last_remote_host
        self.cs.remote_port.text = str(self.settings.last_remote_port)
        self.cs.nickname.text = self.settings.nickname
        self.refresh_ip()

        Window.bind(on_keyboard=self._on_key, width=self._on_width)
        Clock.schedule_interval(self._poll_events, 0.05)
        Clock.schedule_interval(lambda _dt: self.refresh_state(), 1.0)
        self.system(f"Welcome, {self.manager.nickname}! Start listening so a peer can reach you, "
                    f"or connect to a peer that is already listening.", INFO)
        self.system("Messages are NOT encrypted.", WARNING)
        self.refresh_state()
        return self.root_view

    # ------------------------------------------------------------------ #
    # Event queue -> UI (main thread)
    # ------------------------------------------------------------------ #
    def _poll_events(self, _dt) -> None:
        handled = 0
        for _ in range(200):
            try:
                ev = self.events.get_nowait()
            except queue.Empty:
                break
            handled += 1
            try:
                self._handle(ev)
            except Exception:
                log.exception("Error handling %s", ev.kind)
        if handled:
            self.refresh_state()

    def _handle(self, ev: NetEvent) -> None:
        d, k = ev.data, ev.kind
        if k == EventKind.SERVER_STARTED:
            shown = self.cs.local_ip.text if d["host"] == "0.0.0.0" else d["host"]
            self.system(f"Listening on port {d['port']}. Waiting for a peer... "
                        f"(peers connect to {shown}:{d['port']})", SUCCESS)
        elif k == EventKind.SERVER_STOPPED:
            self.system(f"Stopped listening ({d.get('reason', '')}).", INFO)
        elif k == EventKind.CONNECTING:
            self.system(f"Connecting to {d['host']}:{d['port']}...", INFO)
        elif k == EventKind.CONNECT_FAILED:
            cancelled = "cancelled" in d["reason"]
            self.system(f"Connection failed: {d['reason']}", INFO if cancelled else ERROR)
            if not cancelled:
                self.cs.error_label.text = d["reason"]
                self.toast("Connection failed", ERROR)
        elif k == EventKind.INCOMING:
            self.system(f"Incoming connection from {d['host']} - verifying...", INFO)
        elif k == EventKind.INCOMING_REJECTED:
            self.system(f"Rejected connection from {d['host']}: {d['reason']}", WARNING)
        elif k == EventKind.PEER_CONNECTED:
            self.system(f"Connected to {d['nickname']} ({d['host']}:{d['port']}).", SUCCESS)
            self.ch.peer_name.text = d["nickname"]
            how = "connected to you" if d["direction"] == "incoming" else "you connected"
            self.ch.peer_detail.text = f"{d['host']}:{d['port']}  -  {how}"
            self.cs.error_label.text = ""
            self.toast(f"Connected to {d['nickname']}", SUCCESS)
            self._vibrate()
            self.show_chat()
        elif k == EventKind.PEER_DISCONNECTED:
            reason = d["reason"]
            if not d["local"] and not reason.startswith(d["nickname"]):
                reason = f"Peer disconnected: {reason}"
            self.system(reason, INFO if d["local"] else WARNING)
            self.ch.peer_name.text = "No peer connected"
            self.ch.peer_detail.text = f"{d['nickname']} disconnected"
            if not d["local"]:
                self.toast(f"{d['nickname']} disconnected", WARNING)
        elif k == EventKind.MESSAGE_RECEIVED:
            self.add_row(d["record"])
            self._vibrate()
        elif k == EventKind.MESSAGE_DELIVERED:
            row = self.rows_by_id.get(d["id"])
            if row:
                row.set_delivered()
        elif k == EventKind.PROTOCOL_WARNING:
            self.system(d["detail"], WARNING)

    def refresh_state(self) -> None:
        m = self.manager
        conn = m.connection
        connected, connecting, listening = m.is_connected, m.is_connecting, m.is_listening
        dot, status = self.root_view.ids.dot, self.root_view.ids.status_text
        if connected and conn is not None:
            dot.color, status.text = STATUS["connected"], f"Connected to {conn.peer_nickname}"
        elif connecting:
            dot.color, status.text = STATUS["connecting"], "Connecting..."
        elif listening:
            dot.color, status.text = STATUS["listening"], f"Listening on :{m.listen_address[1]}"
        else:
            dot.color, status.text = STATUS["offline"], "Offline"

        cs = self.cs
        cs.listen_btn.text = "Stop Listening" if listening else "Start Listening"
        cs.listen_btn.bg = C["danger"] if listening else C["accent"]
        cs.listen_btn.bg_down = C["danger_dn"] if listening else C["accent_dn"]
        cs.listen_port.disabled = listening
        busy = connected or (connecting and not connected)
        cs.connect_btn.disabled = busy
        cs.connect_btn.text = "Connected" if connected else ("Connecting..." if connecting else "Connect")
        cs.remote_ip.disabled = cs.remote_port.disabled = busy
        cs.disconnect_btn.disabled = not busy
        cs.disconnect_btn.text = "Cancel" if (connecting and not connected) else "Disconnect"
        cs.reconnect_btn.disabled = busy or m.last_remote is None
        cs.open_chat_btn.text = f"Open chat with {conn.peer_nickname}" if connected and conn else "Open chat"
        self.ch.send_btn.disabled = not connected
        self.ch.end_btn.disabled = not busy

    # ------------------------------------------------------------------ #
    # Actions
    # ------------------------------------------------------------------ #
    def toggle_listening(self) -> None:
        self.cs.error_label.text = ""
        if self.manager.is_listening:
            self.manager.stop_server()
        else:
            try:
                port = validate_port(self.cs.listen_port.text)
                self.manager.start_server("0.0.0.0", port)
            except (ValidationError, NetworkError) as exc:
                return self.report_error(str(exc))
            self.settings.listen_port = port
            self.store.save(self.settings)
        self.refresh_state()

    def connect(self) -> None:
        self.cs.error_label.text = ""
        try:
            self.manager.connect(self.cs.remote_ip.text, self.cs.remote_port.text)
        except (ValidationError, NetworkError) as exc:
            return self.report_error(str(exc))
        host, port = self.manager.last_remote
        self.settings.last_remote_host, self.settings.last_remote_port = host, port
        self.store.save(self.settings)
        self.refresh_state()

    def reconnect(self) -> None:
        try:
            self.manager.reconnect()
        except (ValidationError, NetworkError) as exc:
            self.report_error(str(exc))
        self.refresh_state()

    def disconnect(self) -> None:
        self.manager.disconnect()
        self.refresh_state()

    def send_message(self) -> None:
        field = self.ch.input
        if not self.manager.is_connected:
            return self.toast("Not connected to a peer", WARNING)
        try:
            record = self.manager.send_chat(field.text)
        except ValidationError as exc:
            return self.toast(str(exc), WARNING)
        except NetworkError as exc:
            return self.report_error(str(exc))
        field.text = ""
        self.add_row(record)
        Clock.schedule_once(lambda _dt: setattr(field, "focus", True), 0.05)

    def save_nickname(self) -> None:
        try:
            self.manager.nickname = self.cs.nickname.text
        except ValidationError as exc:
            return self.toast(str(exc), WARNING)
        self.settings.nickname = self.manager.nickname
        self.store.save(self.settings)
        self.toast("Nickname saved (applies to the next connection)", SUCCESS)

    def refresh_ip(self) -> None:
        self.cs.local_ip.text = get_best_local_ip()

    def copy_ip(self) -> None:
        self.copy_text(self.cs.local_ip.text, "IP address copied")

    def copy_chat(self) -> None:
        lines = [r.as_line() for r in self.manager.messages.history()]
        self.copy_text("\n".join(lines), f"Copied {len(lines)} lines")

    def clear_chat(self) -> None:
        self.manager.messages.clear()
        self.ch.messages.clear_widgets()
        self.rows_by_id.clear()
        self.toast("Conversation cleared", INFO)

    def copy_text(self, text: str, note: str = "Copied") -> None:
        try:
            Clipboard.copy(text)
            self.toast(note, INFO)
        except Exception as exc:
            self.toast(f"Clipboard unavailable: {exc}", WARNING)

    def show_chat(self) -> None:
        self.sm.transition.direction = "left"
        self.sm.current = "chat"
        self.scroll_to_bottom()

    def show_connect(self) -> None:
        self.ch.input.focus = False
        self.sm.transition.direction = "right"
        self.sm.current = "connect"

    # ------------------------------------------------------------------ #
    # Messages / feedback
    # ------------------------------------------------------------------ #
    def _max_bubble_width(self) -> float:
        return max(dp(180), Window.width * 0.78 - dp(24))

    def add_row(self, record: ChatRecord) -> None:
        row = MessageRow(record, self._max_bubble_width())
        self.ch.messages.add_widget(row)
        if record.direction == SENT:
            self.rows_by_id[record.id] = row
        children = self.ch.messages.children           # newest first in Kivy
        while len(children) > self.MAX_ROWS:
            old = children[-1]
            self.rows_by_id.pop(getattr(old.record, "id", None), None)
            self.ch.messages.remove_widget(old)
        self.scroll_to_bottom()

    def scroll_to_bottom(self) -> None:
        Clock.schedule_once(lambda _dt: setattr(self.ch.scroll, "scroll_y", 0), 0.05)

    def system(self, text: str, level: str = INFO) -> None:
        self.add_row(self.manager.messages.record_system(text, level))

    def report_error(self, text: str) -> None:
        log.info("User-facing error: %s", text)
        self.cs.error_label.text = text
        self.system(text, ERROR)
        self.toast(text if len(text) < 70 else "Error - see details", ERROR)

    def toast(self, text: str, level: str = INFO) -> None:
        lbl = Label(text=text, font_size=sp(14), color=C["text"], size_hint=(None, None),
                    halign="center", valign="middle")
        lbl.text_size = (min(Window.width - dp(60), dp(420)), None)
        lbl.texture_update()
        lbl.size = (lbl.texture_size[0] + dp(28), lbl.texture_size[1] + dp(20))
        lbl.pos = ((Window.width - lbl.width) / 2, dp(84))
        from kivy.graphics import Color, Line, RoundedRectangle
        with lbl.canvas.before:
            Color(rgba=C["card"])
            RoundedRectangle(pos=lbl.pos, size=lbl.size, radius=[dp(12)])
            Color(rgba=LEVEL.get(level, LEVEL[INFO]))
            Line(rounded_rectangle=(lbl.x, lbl.y, lbl.width, lbl.height, dp(12)), width=1.2)
        self.root_view.add_widget(lbl)
        anim = Animation(duration=2.4) + Animation(opacity=0, duration=0.4)
        anim.bind(on_complete=lambda *_: self.root_view.remove_widget(lbl))
        anim.start(lbl)

    def _vibrate(self) -> None:
        if not IS_ANDROID:
            return
        try:  # short haptic tick; needs android.permission.VIBRATE
            from jnius import autoclass
            activity = autoclass("org.kivy.android.PythonActivity").mActivity
            Context = autoclass("android.content.Context")
            vibrator = activity.getSystemService(Context.VIBRATOR_SERVICE)
            if vibrator and vibrator.hasVibrator():
                vibrator.vibrate(60)
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # Window / lifecycle
    # ------------------------------------------------------------------ #
    def _on_width(self, *_):
        Clock.unschedule(self._relayout)
        Clock.schedule_once(self._relayout, 0.2)

    def _relayout(self, _dt) -> None:
        w = self._max_bubble_width()
        for row in list(self.ch.messages.children):
            row.relayout(w)
            if row.record.direction == SENT:
                self.rows_by_id[row.record.id] = row

    def _on_key(self, _window, key, *_args):
        if key == 27:                       # Android back button / Esc
            if self.sm.current == "chat":
                self.show_connect()
                return True                 # handled: don't close the app
        return False

    def on_pause(self):
        return True                         # keep running (and connected) in the background

    def on_resume(self):
        self.refresh_ip()

    def on_stop(self):
        try:
            self.manager.shutdown(timeout=2.0)
        except Exception:
            log.exception("Shutdown error")


if __name__ == "__main__":
    P2PChatApp().run()
