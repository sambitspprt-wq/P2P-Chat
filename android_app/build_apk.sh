#!/bin/bash
# Build the Android APK (Linux or WSL2 on Windows).
#   Requirements: Python 3.11 with buildozer + cython<3.1, JDK 17, and the
#   packages listed in README_ANDROID.md. The first build downloads the Android
#   SDK/NDK (~3 GB) and takes 20-40 minutes; later builds take ~1-2 minutes.
set -e
cd "$(dirname "$0")"

# Copy the shared networking code so the phone speaks exactly the same protocol
# as the desktop app.
rm -rf core utils
cp -r ../core ../utils .
find core utils -name "__pycache__" -prune -exec rm -rf {} +

# Work around a python-for-android (master, 2026) bug: its dependency resolver
# treats Android *binary* wheels (e.g. charset_normalizer) as pure Python and
# then fails with "... is not a supported wheel on this platform".
# The fix makes it skip non-pure wheels, which is what p4a intends.
P4A=.buildozer/android/platform/python-for-android/pythonforandroid/build.py
patch_p4a() {
    if [ -f "$P4A" ] && grep -q 'not is_wheel_compatible(filename, arch, ctx)' "$P4A"; then
        echo ">>> Applying python-for-android wheel-filter fix"
        sed -i 's/not is_wheel_compatible(filename, arch, ctx)/not is_wheel_platform_independent(filename)/' "$P4A"
        rm -rf .buildozer/android/platform/build-*/build/venv
        return 0
    fi
    return 1
}
patch_p4a || true

if ! buildozer -v android debug; then
    # On a first build p4a is downloaded during the run, so patch and retry once.
    if patch_p4a; then
        buildozer -v android debug
    else
        exit 1
    fi
fi
echo
echo "APK created in: $(pwd)/bin/"
ls -la bin/*.apk
