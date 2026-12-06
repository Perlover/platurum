#!/bin/sh
# Platurum (BR-460): the last step of `make image`, with no network, in the final image: print the SDK packages it holds
# with their revisions (the build log carries them), refuse a binary of the emulator or adb that misses a library, and
# make an AVD from each system image exactly as session.sh does (avdmanager -k <package>, device pixel_6).
# usage: verify.sh <system image path>…   (paths under the SDK, as images.env names them)
set -eu
SDK=/opt/android/android-sdk
for d in cmdline-tools platform-tools emulator "$@"; do
    echo "image holds $(echo "$d" | tr '/' ';') revision $(sed -n 's/^Pkg\.Revision=//p' "$SDK/$d/source.properties" | tr -d '\r')"
done
missing=$(LD_LIBRARY_PATH=$SDK/emulator/lib64:$SDK/emulator/lib64/qt/lib \
    ldd "$SDK/emulator/emulator" "$SDK/emulator/qemu/linux-x86_64/qemu-system-x86_64" "$SDK/platform-tools/adb" \
    | grep 'not found' || true)
[ -z "$missing" ] || { echo "verify: libraries missing:"; echo "$missing"; exit 1; } >&2
"$SDK/emulator/emulator" -version | head -n1
"$SDK/platform-tools/adb" version | head -n1
python3 --version
java -version 2>&1 | head -n1
export HOME=$(mktemp -d)
export ANDROID_AVD_HOME=$HOME/avd
for img in "$@"; do
    echo no | "$SDK/cmdline-tools/bin/avdmanager" -s create avd -n p -k "$(echo "$img" | tr '/' ';')" -d pixel_6 \
        -p "$HOME/avd/p.avd" --force >"$HOME/avdmanager.log" 2>&1 || { cat "$HOME/avdmanager.log"; exit 1; }
    sysdir=$(sed -n 's/^image\.sysdir\.1=//p' "$HOME/avd/p.avd/config.ini")
    echo "avd from $img: image.sysdir.1=$sysdir"
    case "$sysdir" in *"$img/") ;; *) echo "verify: avdmanager took $sysdir for $img" >&2; exit 1 ;; esac
    rm -rf "$HOME/avd"
done
rm -rf "$HOME"
