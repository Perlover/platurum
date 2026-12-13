#!/usr/bin/env bash
# Platurum (BR-458): ONE emulator session of the harness, run by run.sh under the heavy-work lock (heavy-lock.sh run,
# in the foreground: the lock is held exactly as long as this process lives — never a detached holder).
# Ported from track crash-v56-426's emu-up.sh / e1-up.sh: the pinned emulator image by ID, no network, own uid, the kvm
# group by its NUMBER (plan check E14), all capabilities dropped, limits; a fresh AVD in /dev/shm (-no-snapshot), logcat
# to a file for the whole session; then the stand (stand.sh) in the emulator's namespace; then the runner
# (emutest, inside the emulator container: adb is local there, never on the host — plan check N3).
# Every container carries the label platurum.emu.run=<run>; the trap removes them and the work dir on any exit, the
# 45-minute bound included (review round 1 R1): run.sh's `timeout` signals this script's whole process group, and the
# long `docker exec` steps run as `… & wait $!`, so a signal reaches the trap at once even while a step hangs. The logs
# reach the evidence redacted line by line (R3: emu.py redact-log).
# usage: session.sh <run id> <work dir> <apk> <evidence dir> <runner args…>
set -Eeuo pipefail
RUN=$1; W=$2; APK=$3; EVID=$4; shift 4
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
# shellcheck source=images.env
. "$HERE/images.env"
# the Android version of the run (BR-460): PLATURUM_EMU_API, exported by `make smoke|prove API=<level>` after api.sh
# checked it (unset: images.env's EMU_API_DEFAULT); the AVD is made from the system image images.env pins for it
EMU_API=$(bash "$HERE/api.sh" "${PLATURUM_EMU_API:-}")
EMU_SYSTEM_IMAGE=$(bash "$HERE/api.sh" --system-image "$EMU_API")
EMU="pemu-$RUN-emu"
say() { echo "== [$(date '+%F %T')] session: $*"; }

cleanup() {
    local rc=$?
    set +e
    trap '' INT TERM     # a second signal must not cut the cleanup short
    for c in $(docker ps -aq --filter "label=platurum.emu.run=$RUN"); do docker rm -f "$c" >/dev/null 2>&1; done
    # /work of the emulator container is $W: its logs are read here, after the writers are gone
    for f in logcat.txt emulator.log; do
        [ -f "$W/$f" ] || continue
        python3 -I -B "$HERE/emu.py" redact-log --src "$W/$f" --dst "$EVID/$f" --seed "$W/stand/seed.txt" \
            --wordlist "$W/ref/electrum/wordlist/english.txt" || say "$f not copied (its redaction failed)"
    done
    rm -rf -- "$W"
    say "cleaned: $(docker ps -aq --filter "label=platurum.emu.run=$RUN" | wc -l) containers of the run left"
    exit $rc
}
trap cleanup EXIT
trap 'exit 130' INT TERM
date +%s > "$EVID/started"   # BR-553: from here on this session is never queued again (entry.sh)

# a previous session killed hard may have left containers: swept here, under the lock (plan check E15)
for c in $(docker ps -aq --filter "label=platurum.emu.run"); do
    say "sweeping a stale harness container $(docker inspect -f '{{.Name}}' "$c")"
    docker rm -f "$c" >/dev/null
done

say "emulator container $EMU ($EMU_IMAGE), API $EMU_API: $EMU_SYSTEM_IMAGE"
APKDIR=$(dirname "$APK")
docker run -d --name "$EMU" --label "platurum.emu.run=$RUN" --network none --user "$(id -u):$(id -g)" \
    --device /dev/kvm --group-add "$(stat -c %g /dev/kvm)" --security-opt no-new-privileges --cap-drop ALL \
    --memory 8g --pids-limit 4096 --shm-size 2g -e HOME=/work -e "EMU_SYSTEM_IMAGE=$EMU_SYSTEM_IMAGE" -e "EMU_API=$EMU_API" -w /work \
    -v "$W":/work -v "$APKDIR":/apks:ro -v "$HERE":/harness:ro -v "$EVID":/evidence \
    --entrypoint sleep "$EMU_IMAGE" infinity >/dev/null
T0=$(date +%s)
docker exec "$EMU" bash -c '
  set -e
  unset ANDROID_SDK_HOME
  export PATH=/opt/android/android-sdk/platform-tools:/opt/android/android-sdk/emulator:$PATH
  export ANDROID_AVD_HOME=/work/avd
  mkdir -p $ANDROID_AVD_HOME
  echo no | /opt/android/android-sdk/cmdline-tools/bin/avdmanager -s create avd -n p \
      -k "${EMU_SYSTEM_IMAGE//\//;}" -d pixel_6 -p /work/avd/p.avd --force >/work/avdmanager.log 2>&1 \
      || { cat /work/avdmanager.log; exit 1; }
  c=/work/avd/p.avd/config.ini
  sed -i "/^hw.ramSize/d; /^hw.keyboard/d" $c
  printf "hw.ramSize=4096\nhw.keyboard=no\n" >> $c
  sed -i "s#^image.sysdir.1=.*#image.sysdir.1=/opt/android/android-sdk/$EMU_SYSTEM_IMAGE/#" $c
  nohup emulator -avd p -no-window -no-audio -gpu swangle -no-snapshot -no-metrics > /work/emulator.log 2>&1 &
  timeout 300 adb wait-for-device
  nohup adb logcat -v threadtime > /work/logcat.txt 2>&1 &
  for i in $(seq 1 300); do [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d "\r")" = 1 ] && break; sleep 2; done
  [ "$(adb shell getprop sys.boot_completed | tr -d "\r")" = 1 ]
  sdk=$(adb shell getprop ro.build.version.sdk | tr -d "\r")
  echo "android $(adb shell getprop ro.build.version.release | tr -d "\r"), sdk $sdk"
  [ "$sdk" = "$EMU_API" ] || { echo "the emulator reports sdk $sdk, the run asked for API $EMU_API ($EMU_SYSTEM_IMAGE)"; exit 1; }
' &
wait $!
say "booted in $(( $(date +%s) - T0 ))s"
echo "boot_seconds $(( $(date +%s) - T0 ))" > "$W/boot.txt"

say "stand"
bash "$HERE/stand.sh" "$RUN" "$W"

say "runner: $*"
set +e
docker exec "$EMU" python3 -I -B /harness/emu.py run --run "$RUN" --apk "/apks/$(basename "$APK")" \
    --work /work --evidence /evidence "$@" &
wait $!
RC=$?
set -e
say "runner exit $RC"
exit $RC
