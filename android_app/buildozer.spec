[app]
# --------------------------------------------------------------------------
# P2P Chat - Android build configuration (Buildozer / python-for-android)
# --------------------------------------------------------------------------
title = P2P Chat
package.name = p2pchat
package.domain = org.p2pchat
version = 1.0.0

source.dir = .
source.include_exts = py,png,kv,json
source.exclude_dirs = bin,.buildozer,tests,__pycache__
source.exclude_patterns = build_apk.sh,*.spec

# Pure-Python networking core + Kivy UI. No other native dependencies.
requirements = python3,kivy,pyjnius

icon.filename = %(source.dir)s/icon.png
presplash.filename = %(source.dir)s/presplash.png
android.presplash_color = #0f1218
orientation = portrait
fullscreen = 0

# INTERNET          - TCP sockets
# ACCESS_*_STATE    - read the Wi-Fi address
# VIBRATE           - short haptic tick on new messages
android.permissions = INTERNET,ACCESS_NETWORK_STATE,ACCESS_WIFI_STATE,VIBRATE

android.api = 34
android.minapi = 24
android.archs = arm64-v8a
android.accept_sdk_license = True
android.allow_backup = True
android.debug_artifact = apk
android.release_artifact = apk

p4a.branch = master

[buildozer]
log_level = 2
warn_on_root = 1
