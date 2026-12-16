# Test Report — P2P Chat v1.0.0

This report lists **only tests that were actually executed** and the results that were observed.
Anything not yet verified is listed separately at the end.

## Test environment

| Item | Value |
|---|---|
| OS | Linux 6.1 x86_64 (Debian, glibc 2.41), sandboxed |
| Python | 3.13.18 |
| CustomTkinter | 6.0.0, and separately **5.2.2** (the minimum version in requirements.txt) |
| Display | Xvfb virtual X server (for the GUI tests) |
| Network | loopback `127.0.0.1`; the machine's only adapter has a link-local address (`169.254.0.21`) |

---

## 1. Automated test suite

Command: `python -m pytest tests -v` (identical results with `python -m unittest discover -s tests`)

**Result: 35 passed, 0 failed (plus 21 sub-tests passed).**
After the final code changes, the full suite ran **5 times in a row with no failures**. It also
passed with CustomTkinter 5.2.2 in a fresh virtual environment, and the GUI test passed with `psutil`
uninstalled.

| Area | Test | Result |
|---|---|---|
| Framing | JSON round-trip; embedded newline is escaped | PASS |
| Framing | One frame delivered **byte by byte** (one `recv` per byte) | PASS |
| Framing | Several frames in one chunk; partial last frame held back | PASS |
| Framing | Oversized frame dropped once; the stream re-syncs and the next frame decodes | PASS |
| Framing | Invalid input rejected: not JSON, not an object, unknown type, missing fields, bad UTF-8, wrong types, text over 4,000 characters | PASS |
| Framing | Oversized outgoing frame refused | PASS |
| Validation | IPv4 rules (empty, 256.x, 3 octets, text, 0.0.0.0, multicast, broadcast, `ip:port`) | PASS |
| Validation | Ports (empty, 0, 65536, −1, `50a`, `5.5`) | PASS |
| Validation | Message (empty or whitespace-only, over 4,000 characters, control characters stripped); nickname | PASS |
| TCP | Two peers exchange messages **both ways**; sender name, multi-line and emoji intact; ACK received | PASS |
| TCP | **200-message burst** arrives complete and in order | PASS |
| TCP | 4,000-character multi-byte message delivered; 4,001 characters and empty messages rejected | PASS |
| TCP | Sending while not connected raises a clear error | PASS |
| TCP | Graceful disconnect: both sides notified, local/remote flag correct, listener keeps listening | PASS |
| TCP | **Abrupt termination** (socket closed without BYE) detected | PASS |
| TCP | Reconnect after disconnect, then more messages | PASS |
| TCP | **Connection refused** produces a friendly message | PASS |
| TCP | **Connect timeout** (unroutable 10.255.255.1, 1 s timeout) | PASS |
| TCP | **Address already in use**, both from a second manager and from the same manager twice | PASS |
| TCP | Connecting to your own listening address is refused | PASS |
| TCP | Invalid IP or port passed to connect/listen is rejected | PASS |
| TCP | **Server shutdown** while connected: peer is told "closed the application" | PASS |
| TCP | Stop the server, then restart it on the same port | PASS |
| TCP | A third peer is rejected as busy; the existing chat is unaffected | PASS |
| TCP | Malformed JSON plus a 75 KB junk line: warnings raised, connection survives, a valid split frame still arrives | PASS |
| TCP | A chat frame sent before the handshake is ignored with a warning | PASS |
| TCP | Handshake timeout for a non-chat client | PASS |
| TCP | A different application's HELLO is rejected | PASS |
| TCP | **Idle timeout**: a silent peer is disconnected | PASS |
| TCP | Heartbeat keeps an idle but healthy link alive past twice the idle timeout | PASS |
| TCP | Raw-socket check: HELLO, ACK, BYE, then an orderly FIN on the wire | PASS |
| TCP | A pending connection attempt can be cancelled | PASS |
| Processes | **Two separate OS processes** chat over TCP (echo test) | PASS |
| GUI | Real `MainWindow` with a real peer: invalid input shown; listen; peer connects; incoming bubble; typed message sent and marked "✓✓ Delivered"; empty message refused; 30-message auto-scroll reaches the bottom; save to file; stats counters; remote disconnect detected; clear; window close releases the port | PASS |

---

## 2. Manual end-to-end GUI tests (two real app instances)

Two separate `python main.py` processes ran under Xvfb. Keystrokes and mouse clicks were sent with
`xdotool`, and the results were checked from screenshots (some are in `docs/screenshots/`).

| # | Scenario | Observed result |
|---|---|---|
| M1 | Alice `--listen` on 5050; Bob `--connect 127.0.0.1:5050` | Both turned green ("Connected to Bob" / "Connected to Alice"); handshake logged on both sides |
| M2 | Typed messages in Bob's window and pressed Enter | Appeared as received bubbles in Alice's window with "Bob · time" |
| M3 | Shift+Enter in the message box | Multi-line message delivered as one bubble with two lines |
| M4 | Alice replied | Bob received it; Alice's bubble changed to "✓✓ Delivered" |
| M5 | Long message (about 170 characters) | Wrapped correctly in both windows |
| M6 | Pressed Enter on an empty box | Toast: "Cannot send an empty message."; nothing sent |
| M7 | Several messages filling the view | Newest message fully visible (an auto-scroll bug was found here and fixed) |
| M8 | Message arrives while Bob's window isn't focused | Title changed to "(1) P2P Chat" |
| M9 | Clicked **Disconnect** in Bob's window | Alice: "Bob disconnected." plus a toast, status back to "Waiting for a peer". Bob: "You disconnected.", status Offline, Reconnect enabled |
| M10 | Clicked **Reconnect** | Connection re-established; the Stats page showed live counters |
| M11 | Third instance (Carol): listen on 5050 and connect to busy Alice | "Port 5050 is already in use…" and "Connection failed: The peer is already in another chat." Both shown in the chat log and inline |
| M12 | Switched Appearance to Light | Whole UI re-themed correctly |
| M13 | **Force-killed** Bob's process (`kill -9`) | Alice logged "The peer closed the connection." within about 1 s and returned to listening |
| M14 | TIME_WAIT placement after a peer leaves (checked with `ss -tan`, 5 trials) | TIME_WAIT always on the departing peer's temporary port, never on the listener's port |

## 3. Static checks
- `python -m compileall`: no syntax errors.
- `pyflakes`: clean. The only remaining note is the intentional `import customtkinter` dependency check in `main.py`.

## 4. Bugs found during testing and fixed
1. Button helper passed `height` twice, so the app crashed at startup. **Fixed.**
2. Auto-scroll stopped one bubble short of the bottom (CustomTkinter refreshes the scroll region late). **Fixed.**
3. The local IP list dropped link-local addresses even when they were the only ones, so the sidebar
   showed `127.0.0.1` while the status line showed `169.254.0.21`. **Fixed.**
4. The "busy" reason appeared twice, and listen errors didn't appear in the chat log. **Fixed.**
5. Toasts covered the Save/Clear buttons; the disconnect wording was redundant. **Fixed.**
6. When both sides closed at once, TIME_WAIT could land on the listening port (seen once as a flaky
   test). The receiver of BYE now waits for the peer's FIN. On Windows, `SO_EXCLUSIVEADDRUSE` was
   replaced by the default bind, which still blocks duplicate listeners but doesn't block re-listening
   during TIME_WAIT. **Fixed and re-verified** (5 clean runs).

---

## 4b. Android app (`android_app/`): tests actually run

**Environment:** Kivy 2.3.2 on Linux (Python 3.13) under Xvfb, with the phone UI in a 420×820 window,
connected over real TCP sockets to the real desktop app (`main.py --nickname WindowsPC`).
Both apps used the same `core/` code. This was the *same code* that goes into the APK, but it ran on
a desktop, **not** on an Android device.

| # | Test | Result |
|---|------|--------|
| A1 | Phone connects → desktop listening; handshake completes, chat screen opens automatically | ✅ Pass |
| A2 | Messages in both directions; sent bubbles show "Delivered" (ACK), received bubbles show sender name; long text wraps | ✅ Pass (`docs/screenshots/android_chat.png`) |
| A3 | Reverse direction: phone listens, desktop connects | ✅ Pass |
| A4 | **End** button disconnects both sides; phone returns to "Listening on :5050" | ✅ Pass (`docs/screenshots/android_connect_after_end.png`) |
| A5 | Back / Escape returns from chat to connect screen without quitting | ✅ Pass (`docs/screenshots/android_back.png`) |
| A6 | Full automated suite re-run after the shared-code fixes below | ✅ 35 passed (21 subtests) |

**Bugs found and fixed during the Android work:**
1. Kivy's default log mode hijacked stderr and looped with the project logger (RecursionError).
   **Fixed** with `KIVY_LOG_MODE=MIXED`.
2. Long-press-to-copy fired even when the finger moved (scrolling). **Fixed** with a movement threshold.
3. The "Incoming connection" notice could appear *after* "Connected" (event-ordering race in
   `core/peer_manager.py`). **Fixed** by emitting the event inside the lock before attaching; this fixes desktop too.
4. The disabled port field was unreadable (white on white). **Fixed** with explicit disabled colours.

**APK build (actually run):**
- Toolchain: Buildozer 1.6.0, python-for-android `master` (commit `58d21141`), Android SDK API 34,
  NDK r28c, JDK 17. Target: arm64-v8a, minSdk 24 (Android 7.0+).
- First two attempts failed:
  1. The build venv had no `pip`. **Fixed** in the build environment.
  2. A python-for-android resolver bug tried to install an Android binary wheel (`charset_normalizer`)
     with the host pip. **Fixed** by making p4a skip non-pure wheels. `build_apk.sh` now applies this
     fix automatically.
- Third attempt: **BUILD EXIT CODE 0**, `p2pchat-1.0.0-arm64-v8a-debug.apk`, 21,752,977 bytes.
- Verified with `aapt dump badging` / `apksigner verify` / `unzip`:
  - package `org.p2pchat.p2pchat` 1.0.0, label "P2P Chat", minSdk 24, targetSdk 34;
  - permissions INTERNET, ACCESS_NETWORK_STATE, ACCESS_WIFI_STATE, VIBRATE;
  - native code arm64-v8a (libpython3.14, SDL2), launcher icon present;
  - signed with the standard Android **debug** key (v2 scheme);
  - `assets/private.tar` contains `main.pyc` and all `core/` and `utils/` modules, and those sources
    are byte-identical to the project's current sources.
- **The APK has not been installed or run on a phone or emulator.** No emulator was available
  in the build environment.

---

## 5. Not yet verified (requires your hardware)

These were **not** executed here, and no results are claimed for them:

- **Running on Microsoft Windows.** The Windows-only code paths (window icon via `.ico`, `winsound`
  notification, `os.startfile` for the log folder, taskbar app ID, Windows socket error codes) were
  reviewed but not run.
- **Two physical computers on a real LAN**, including the Windows Firewall prompt and rules.
- Wi-Fi networks with client isolation; long-running sessions of several hours.
- **The APK on a real Android phone or emulator.** The Android UI was tested only on a desktop
  (see 4b). Touch input, the soft keyboard, Wi-Fi IP detection on Android, and backgrounding the app
  were not tested on a device.
- **`build_exe.bat`** (PyInstaller EXE build) was written but not run, since that requires Windows.

**Suggested checklist for Windows:**
1. Run `python -m unittest discover -s tests -v`; all tests should pass.
2. Run `run_two_instances_windows.bat` and exchange messages.
3. On two PCs: Start Listening on PC A, allow it through the firewall (Private), connect from PC B,
   then exchange messages, disconnect, reconnect, and close one window while connected.
