# P2P Chat for Android

The Android version of P2P Chat. It uses the **same networking code and protocol** as the Windows
desktop app (`../core`, `../utils`), so you can chat:

- phone ↔ Windows PC
- phone ↔ phone
- PC ↔ PC

All devices must be on the **same Wi-Fi / LAN**.

> ⚠️ Messages are sent as plain, unencrypted TCP. Use only on trusted networks.

---

## 1. Install the APK on your phone

1. Copy `p2pchat-1.0.0-arm64-v8a-debug.apk` to the phone (USB cable, Google Drive, e-mail, etc.).
2. Open the file on the phone. Android will ask to **allow installing unknown apps** for the app you
   opened it with (Files, Chrome, Drive…). Allow it, then tap **Install**.
3. Play Protect may warn that the app is from an unknown developer. Tap **More details → Install anyway**.
   This happens because the APK is signed with a debug key, not a Play Store key.

**Requirements:** Android 7.0 (API 24) or newer, on a 64-bit ARM phone. That covers practically every
phone made since about 2017.

---

## 2. Chat between your phone and a Windows PC

### Option A: the phone connects to the PC
1. **On the PC:** open P2P Chat, click **Start Listening** (port 5050) and note the IP shown,
   for example `192.168.1.20`. Allow it through Windows Firewall when asked (Private networks).
2. **On the phone:** under *Connect to a peer*, enter `192.168.1.20` and `5050`, then tap **Connect**.
3. The phone opens the chat screen automatically. Type and tap **Send**.

### Option B: the PC connects to the phone
1. **On the phone:** tap **Start Listening** and note *Your IP address* (for example `192.168.1.35`).
2. **On the PC:** enter `192.168.1.35` and port `5050` under *Connect to a peer*, then click **Connect**.

Phones normally have no firewall, so Option B usually works without extra setup. If one direction
fails, try the other.

### Phone controls
| Action | How |
|---|---|
| Send | **Send** button or the keyboard's Enter/Go key |
| Copy a message | **Long-press** the bubble |
| Leave the chat screen | **Back** button (the connection stays open) |
| End the chat | **End** (chat screen) or **Disconnect** (connect screen) |
| Copy the whole conversation | **Copy chat** (connect screen) |
| Change your name | Nickname → **Save** (applies to the next connection) |

You get a short vibration when a message arrives.

---

## 3. Build the APK yourself

The APK is built with **Buildozer** (python-for-android). Buildozer runs on **Linux**. On Windows,
use **WSL2** (Ubuntu): run `wsl --install` in an Administrator PowerShell, then follow these steps
inside Ubuntu.

```bash
# system packages (Ubuntu 22.04 / 24.04)
sudo apt update
sudo apt install -y git zip unzip openjdk-17-jdk python3-pip python3-venv autoconf automake libtool \
     libltdl-dev pkg-config zlib1g-dev libncurses-dev cmake libffi-dev libssl-dev build-essential ccache

# Python tools
python3 -m venv ~/bzenv && source ~/bzenv/bin/activate
pip install buildozer "cython<3.1" setuptools

# build (from the project folder)
cd peer_to_peer_chat/android_app
./build_apk.sh
```

- The **first build** downloads the Android SDK and NDK (about 3–4 GB) and compiles Python, SDL2 and
  Kivy. Expect **20–60 minutes**. Later builds take about 1–2 minutes.
- The APK appears in `android_app/bin/`.
- `build_apk.sh` copies `../core` and `../utils` in first, so the phone always uses the same
  protocol code as the desktop app.
- **Install straight to a phone over USB:** enable *Developer options → USB debugging*, then run
  `buildozer android debug deploy run logcat`.

### Testing the phone UI on a PC (no phone needed)
```bash
pip install kivy
python android_app/main.py      # opens a phone-sized window
```

---

## 4. Troubleshooting

| Problem | Fix |
|---|---|
| Build fails with `... is not a supported wheel on this platform` | A python-for-android bug; `build_apk.sh` patches it automatically and retries. If you run `buildozer` directly, run `./build_apk.sh` instead. |
| "App not installed" | Uninstall any older P2P Chat first. The device must be 64-bit ARM (arm64-v8a). |
| Can't connect phone → PC | The PC's firewall is blocking the port. Allow it on Private networks, or use Option B. |
| Can't connect at all | Make sure both devices are on the **same Wi-Fi**. Guest networks and "AP isolation" block device-to-device traffic. Mobile data won't work. |
| IP shows `127.0.0.1` | The phone isn't on Wi-Fi. Connect to Wi-Fi and tap **Refresh**. |
| Chat drops when the screen is off | Android may suspend background apps. Keep the app open, or turn off battery optimisation for P2P Chat (Settings → Apps → P2P Chat → Battery → Unrestricted). |
| Emoji show as boxes | Kivy's default font has no emoji. The text itself is delivered correctly. |

## 5. Limitations of the Android version
- No encryption or authentication (same as the desktop version).
- The chat isn't saved to a file. Use **Copy chat** and paste it wherever you like.
- One chat partner at a time; no notifications while the app is closed.
- Built for arm64-v8a only. To support very old 32-bit phones, add `armeabi-v7a` to `android.archs`
  in `buildozer.spec` and rebuild.
