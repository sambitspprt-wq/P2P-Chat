# P2P Chat — Peer-to-Peer LAN Chat in Python

A desktop chat application that lets two computers talk **directly** to each other over TCP —
no central server, no account, no internet required. One peer listens, the other connects with
an IP address and port, and messages flow in real time in both directions.

Built with Python sockets, threads, and a modern **CustomTkinter** interface.

**Also available for Android:** `android_app/` contains a Kivy phone app that uses the *same*
`core/` networking code and protocol, so a phone and a Windows PC on the same Wi-Fi can chat with
each other. See **[android_app/README_ANDROID.md](android_app/README_ANDROID.md)**.
To make a standalone Windows `.exe` (no Python needed on the target PC), run **`build_exe.bat`**.

> ⚠️ **Security notice:** messages are sent as **plain, unencrypted TCP**. Anyone who can monitor
> the network (same Wi-Fi, a compromised router, etc.) can read them, and the peer's identity is
> not verified. Use the app only on networks you trust and never send passwords or sensitive data.

![Chat session](docs/screenshots/chat_session.png)

---

## Contents
1. [Features](#features)
2. [Technologies](#technologies)
3. [Project structure](#project-structure)
4. [Installation](#installation)
5. [Running the app](#running-the-app)
6. [How to start listening](#how-to-start-listening)
7. [How to connect to another peer](#how-to-connect-to-another-peer)
8. [Testing with two instances on one PC](#testing-with-two-instances-on-one-pc)
9. [Connecting two computers over a LAN](#connecting-two-computers-over-a-lan)
10. [Windows Firewall configuration](#windows-firewall-configuration)
11. [How it works (architecture & protocol)](#how-it-works)
12. [Running the automated tests](#running-the-automated-tests)
13. [Limitations](#limitations)
14. [Troubleshooting](#troubleshooting)
15. [Future improvements](#future-improvements)
16. [Android app & Windows EXE](#android-app--windows-exe)

---

## Features

**Networking**
- Direct TCP (`AF_INET` / `SOCK_STREAM`) connection between two peers — each app can be the listener or the connector
- Robust framing with **newline-delimited JSON**: it never assumes one `recv()` holds exactly one message
- Handshake (app ID, protocol version, nickname). Programs that aren't P2P Chat (port scanners, browsers) are dropped after 10 s
- **Delivery receipts:** each message shows `✓ Sent` and then `✓✓ Delivered` once the peer acknowledges it
- **Heartbeat** (PING/PONG every 5 s) detects dead links, such as an unplugged cable or a sleeping laptop, within 20 s
- Graceful disconnect (BYE frame plus TCP half-close), so the other side sees *"Bob disconnected."* instead of a reset
- Detects crashed or killed peers immediately (EOF or reset)
- One chat at a time: other peers who try to connect are politely refused with a "busy" message
- Prevents two instances from listening on the same port, and explains the difference between "port in use" and "port temporarily unavailable (TIME_WAIT)"
- You can cancel a pending connection attempt; connections time out after 8 s

**Interface**
- Modern dark theme, plus Light and System modes
- Sidebar with a status indicator (Offline / Waiting for a peer / Connecting / Connected) and Connection, Settings and Stats pages
- Message bubbles: sent messages on the right in blue, received on the left, system events centred
- Sender name and timestamp on every message; auto-scroll to the newest message
- **Enter** sends, **Shift+Enter** inserts a new line, and a character counter shows `n / 4000`
- Right-click a bubble to copy the message, or copy it with sender and time
- **Save chat** to a `.txt` file (Ctrl+S) and **Clear** the conversation (Ctrl+L)
- Toast notifications, an optional notification sound, and an unread counter in the title bar when the window isn't focused
- Live statistics: duration, messages and bytes sent/received, malformed frames
- Settings (nickname, sound, theme, last peer) are remembered between runs

**Safety and reliability**
- Validates IP addresses and ports with clear error messages
- Messages are limited to 4,000 characters; each network frame is capped at 64 KiB, and oversized frames are discarded without losing sync
- Malformed JSON and invalid fields are rejected and reported; a peer that sends 20 bad frames is disconnected
- Control characters are stripped. Received text is only ever **displayed**, never executed
- The GUI never blocks on the network, and all widget updates happen on the Tk main thread

---

## Technologies

| Purpose | Technology |
|---|---|
| Language | Python 3.11+ (tested on 3.13) |
| Networking | `socket` (TCP/IPv4), `threading`, `queue` |
| Message format | `json` (newline-delimited) |
| GUI | `customtkinter` ≥ 5.2.2 (built on Tkinter) |
| Logging | `logging` with a rotating log file |
| Local IP discovery | `psutil` (optional; falls back to the standard library) |
| Tests | `unittest` (pytest-compatible) |

---

## Project structure

```
peer_to_peer_chat/
├── main.py                     # entry point + command-line options
├── requirements.txt
├── README.md
├── TEST_REPORT.md              # results of the tests that were actually run
├── run_windows.bat             # one-click launcher (creates a venv on first run)
├── run_two_instances_windows.bat  # opens Alice + Bob windows on one PC for a demo
├── build_exe.bat               # builds dist\P2PChat.exe with PyInstaller (Windows)
│
├── core/                       # networking only - no GUI imports
│   ├── protocol.py             # frame types, JSON encode/decode, FrameDecoder (framing)
│   ├── connection.py           # PeerConnection: reader / writer / heartbeat threads
│   ├── server.py               # PeerServer: bind, listen, accept loop
│   ├── client.py               # PeerClient: outgoing connect with timeout/cancel
│   ├── peer_manager.py         # orchestration, handshake, events -> queue
│   ├── message_handler.py      # validation, sanitising, history, export
│   └── errors.py               # NetworkError
│
├── gui/                        # CustomTkinter interface
│   ├── main_window.py          # window layout, event polling, user actions
│   ├── chat_interface.py       # header, bubbles, input bar
│   ├── connection_panel.py     # local IP, listen, connect/disconnect/reconnect
│   ├── settings_panel.py       # settings + statistics pages
│   └── components.py           # palette, bubbles, status dot, toasts, logo
│
├── utils/
│   ├── config.py               # constants, limits, persistent settings
│   ├── logger.py               # console + file logging
│   └── helpers.py              # IP/port validation, local IPs, friendly errors
│
├── assets/icons/               # app_icon.ico / .png
├── android_app/                # Android (Kivy) version - same core/ protocol
│   ├── p2pchat-1.0.0-arm64-v8a-debug.apk   # ready-to-install Android app
│   ├── main.py                 # phone UI: connect screen + chat screen
│   ├── buildozer.spec          # APK build configuration
│   ├── build_apk.sh            # copies core/ + utils/ in, runs buildozer
│   └── README_ANDROID.md       # install, phone <-> PC, build instructions
├── docs/screenshots/
└── tests/
    ├── test_connection.py      # protocol + real-socket networking tests
    ├── test_gui_smoke.py       # drives the real GUI against a real peer
    └── peer_process.py         # helper peer used by the two-process test
```

---

## Installation

### Windows (recommended path)

1. Install **Python 3.11 or newer** from <https://www.python.org/downloads/windows/>.
   During setup, tick **"Add python.exe to PATH"**. Keep **"tcl/tk and IDLE"** selected (it is by default).
2. Copy the `peer_to_peer_chat` folder to the computer.
3. **Easiest:** double-click **`run_windows.bat`**. On first run it creates a virtual environment,
   installs the dependencies and launches the app.

**Manual installation** (Command Prompt or PowerShell, inside the project folder):

```bat
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

### Linux / macOS
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python main.py
```
On Debian/Ubuntu you may need `sudo apt install python3-tk` first.

---

## Running the app

```bat
python main.py
```

Optional command-line flags (they override the saved settings for that run):

| Flag | Meaning |
|---|---|
| `--nickname NAME` | Name shown to your peer |
| `--port N` | Local port to listen on |
| `--listen` | Start listening immediately |
| `--connect IP:PORT` | Connect to a peer immediately |
| `--debug` | Verbose logging |

Example: `python main.py --nickname Alice --port 5050 --listen`

---

## How to start listening

The **listener** is the peer who waits for the other one to connect.

1. Open the **Connection** page in the sidebar.
2. Under **This computer**, note **Your IP address** (for example `192.168.1.20`). Click **Copy** to share it.
3. Leave **Listen on** at *All interfaces (0.0.0.0)*, or pick one network adapter.
4. Choose a **Port**. The default is `5050`; any free port from 1025 to 65535 works.
5. Click **Start Listening**. The status turns amber: *"Waiting for a peer — Listening on 192.168.1.20:5050"*.
6. Tell your peer your IP address and port.

Click **Stop Listening** to release the port. Stopping the listener does **not** end a chat that is already running.

## How to connect to another peer

1. Ask the listening peer for their IP address and port.
2. Under **Connect to a peer**, enter the **Peer IP address** and **Peer port**.
3. Click **Connect** (or press Enter). The status shows *Connecting…*, then turns green: *Connected to Alice*.
4. Type in the box at the bottom and press **Enter** to send.

- **Disconnect** ends the chat. Both sides see a system message.
- **Reconnect** connects again to the last peer you connected to.
- While connecting, the Disconnect button changes to **Cancel**.

Either peer may listen while the other connects. Both can also listen at the same time; then whoever connects first is the "client".

---

## Testing with two instances on one PC

**Option A: the included script (Windows)**
Double-click `run_two_instances_windows.bat`. It opens *Alice*, who listens on 5050, and *Bob*, who connects to `127.0.0.1:5050`.

**Option B: by hand**
Open two terminals in the project folder:

```bat
:: Terminal 1
python main.py --nickname Alice --port 5050 --listen

:: Terminal 2
python main.py --nickname Bob --port 5051 --connect 127.0.0.1:5050
```

You can also start both with plain `python main.py`. In window 1, click **Start Listening** on port 5050.
In window 2, set Peer IP `127.0.0.1` and Peer port `5050`, then click **Connect**.

> On the same PC, each instance that *listens* needs its own port. If you try to listen on a port
> that is already in use, the app tells you so; this is the intended protection against duplicate servers.

---

## Connecting two computers over a LAN

1. Connect both computers to the **same network** (same router or Wi-Fi). Guest networks and
   "AP/client isolation" often block device-to-device traffic.
2. On **Computer A** (the listener): click **Start Listening** and note the IP shown, for example `192.168.1.20:5050`.
   You can also find it with `ipconfig` in Command Prompt (look for *IPv4 Address*).
3. On Computer A, **allow the app through Windows Firewall** (see below). Windows usually asks the
   first time you click Start Listening. Choose **Private networks** and click **Allow access**.
4. On **Computer B**: enter `192.168.1.20` and `5050`, then click **Connect**.
5. Optional check from Computer B (PowerShell): `Test-NetConnection 192.168.1.20 -Port 5050`.
   *TcpTestSucceeded : True* means the network path is open.

Only the **listening** computer needs an inbound firewall rule. Outgoing connections are allowed by default.

---

## Windows Firewall configuration

When a program first listens on a port, Windows Defender Firewall shows the prompt
*"Windows Defender Firewall has blocked some features of this app"*. Tick **Private networks** and
click **Allow access**.

If you dismissed the prompt or need a rule manually, run **Command Prompt as Administrator**:

```bat
netsh advfirewall firewall add rule name="P2P Chat 5050" dir=in action=allow protocol=TCP localport=5050 profile=private
```

To remove it later:

```bat
netsh advfirewall firewall delete rule name="P2P Chat 5050"
```

The same can be done in the GUI: **Windows Security → Firewall & network protection →
Advanced settings → Inbound Rules → New Rule… → Port → TCP 5050 → Allow → Private**.

Also check that your network profile is **Private**, not Public:
*Settings → Network & internet → Wi-Fi/Ethernet → (your network) → Network profile type*.
Third-party antivirus suites with their own firewall need a similar rule.

---

## How it works

### Architecture
```
 GUI thread (Tk mainloop)                 Network threads
 ────────────────────────                 ───────────────
 MainWindow ── calls ──► PeerManager ───► PeerServer   (accept thread)
     ▲                       │            PeerClient   (connect thread)
     │ after(50ms) polls     │            PeerConnection
     │                       ▼              ├─ reader thread    (recv + FrameDecoder)
     └──── queue.Queue ◄── NetEvent         ├─ writer thread    (outgoing queue → sendall)
                                            └─ heartbeat thread (PING / timeouts)
```
- The **GUI never calls a blocking socket function.** `connect()` runs on a worker thread, and sending
  only places the frame on a queue that the writer thread drains.
- **Network threads never touch widgets.** They put `NetEvent` objects on a `queue.Queue`, and the
  window drains it every 50 ms using `after()` on the Tk main thread.

### Wire protocol
Each frame is one compact UTF-8 JSON object followed by `\n`. `json.dumps` escapes newlines inside
strings, so a raw `\n` byte can only be a frame boundary. The `FrameDecoder` buffers partial data,
splits multiple frames that arrive in a single `recv()`, and enforces a 64 KiB limit per frame.

| Type | Fields | Purpose |
|---|---|---|
| `hello` | `app`, `version`, `nickname` | Handshake, sent first by both sides |
| `chat` | `id`, `sender`, `text`, `timestamp` | A chat message |
| `ack` | `id` | Delivery receipt |
| `ping` / `pong` | `timestamp` | Heartbeat |
| `bye` | `reason` | Graceful disconnect |
| `error` | `code`, `reason` | For example `busy` when the peer is already chatting |

Example frame:
```json
{"type":"chat","id":"7f3c…","sender":"Alice","text":"Hi Bob!\nHow are you?","timestamp":1763445600.1}
```

### Connection lifecycle
`TCP connect` → both sides send `hello` → *Connected* → `chat`/`ack`/`ping`/`pong` →
`bye` + TCP half-close → socket closed. A missing `hello` within 10 s, 20 s of silence, EOF, or a
reset all end the connection with a readable reason.

---

## Running the automated tests

From the project folder:

```bat
python -m unittest discover -s tests -v
```
(or `python -m pytest tests -v` if pytest is installed)

- `tests/test_connection.py`: 34 tests. They cover framing (split, merged, oversized and invalid
  frames) and validation, plus real TCP tests on `127.0.0.1`: exchange, ordering, disconnects,
  crashes, refused connections, timeouts, port in use, busy peer, heartbeat, malformed data, and a
  **two-process** test.
- `tests/test_gui_smoke.py`: opens the real window and chats with a real peer through it. This test
  is skipped automatically when no display is available.

See **TEST_REPORT.md** for the results that were actually observed.

---

## Limitations

- **No encryption or authentication.** Traffic is plain text, and anyone on the path can read or alter it.
  The nickname is self-declared and not verified.
- **One-to-one only.** A peer chats with one partner at a time; there are no group chats.
- **IPv4 and IP addresses only.** No hostnames, no IPv6.
- **LAN-oriented.** Chatting across the internet needs port forwarding on the listener's router, or a VPN
  such as Tailscale or ZeroTier. Carrier-grade NAT can make direct connections impossible.
- **No offline messages.** Both apps must be running and connected; nothing is stored or forwarded.
- **History lives in memory** until you save it. At most 5,000 entries are kept, and the newest 400 are drawn on screen.
- Text only: no file transfer, images or typing indicators.
- **Verified so far:** automated and GUI tests ran on Linux (Python 3.13, Xvfb). Running on real Windows
  and across two physical computers is described here but still needs to be confirmed on your machines
  (see TEST_REPORT.md).

---

## Troubleshooting

| Symptom | Likely cause → fix |
|---|---|
| **"Connection refused"** | Nobody is listening on that IP/port. Click Start Listening on the other PC and double-check the port. |
| **"Timed out connecting"** | The firewall on the listening PC is blocking the port, the IP is wrong, or the PCs are on different or isolated networks. Add the firewall rule, verify the IP with `ipconfig`, try `Test-NetConnection`. |
| **"Port 5050 is already in use"** | Another instance or program is listening there. Choose another port, or close the other instance. |
| **"Permission denied for port …"** | Windows reserves some port ranges (check with `netsh int ipv4 show excludedportrange protocol=tcp`). Pick another port, such as 5050 or 6000. |
| **"The peer is already in another chat"** | The listener is already connected to someone else. Ask them to disconnect first. |
| **"Handshake timed out"** | Something other than P2P Chat answered on that port. |
| **Shown IP is `169.254.x.x`** | The PC has no address from a router (DHCP failed). Fix the network connection first. |
| **Shown IP is `127.0.0.1`** | No network adapter is connected. That address only works for two instances on the same PC. |
| Works on one PC but not across two | Almost always the firewall, or Wi-Fi client isolation / a guest network. |
| Window doesn't open: `No module named customtkinter` | Run `pip install -r requirements.txt` inside the virtual environment. |
| `No module named tkinter` (Linux) | `sudo apt install python3-tk` |

**Logs:** `%APPDATA%\P2PChat\logs\` on Windows (`~/.p2p_chat/logs/` elsewhere). The
*Settings → Open log folder* button opens it. Settings are stored in `%APPDATA%\P2PChat\config.json`.
Delete that file to reset them.

---

## Future improvements

- **TLS encryption** with `ssl.SSLContext` and certificate pinning or a shared-secret handshake
  (the framing layer is ready; the socket just needs wrapping)
- Peer authentication using a fingerprint confirmed out of band
- File and image transfer in chunked frames with progress bars
- Group chat through a mesh or peer forwarding
- LAN discovery via UDP broadcast or mDNS, so peers find each other without typing IPs
- Persistent encrypted history, typing indicators, read receipts, emoji picker
- IPv6 and hostname support
- A single-file Windows executable built with PyInstaller

---

## Android app & Windows EXE

### Android (APK)
The phone app in `android_app/` reuses `core/` and `utils/` unchanged, so it speaks exactly the
same protocol as the desktop app. Phone ↔ Windows PC chat works the same way as PC ↔ PC:

1. Put the phone and the PC on the **same Wi-Fi network**.
2. On the PC, click **Start Listening** (allow it through Windows Firewall as a *Private* network).
3. On the phone, enter the PC's IP address (shown in the sidebar) and port, then tap **Connect**.
   (The reverse also works: tap **Listen** on the phone, then connect from the PC to the IP the
   phone shows.)

**Ready-made APK:** `android_app/p2pchat-1.0.0-arm64-v8a-debug.apk` (Android 7.0+, 64-bit ARM).
Copy it to the phone and open it. Android will ask you to allow installs from that source,
because the APK is debug-signed rather than published on the Play Store.

Install, usage and build instructions: **[android_app/README_ANDROID.md](android_app/README_ANDROID.md)**.

![Android chat](docs/screenshots/android_chat.png)

### Windows standalone EXE
Double-click `build_exe.bat` on Windows. It creates a virtual environment, installs the
requirements and PyInstaller, and produces `dist\P2PChat.exe`, a single file you can copy to
another PC and run without installing Python.

