#!/usr/bin/env bash
# Platurum (BR-458): inside the project's test queue (entry.sh). The emulator build of REF — reused when its record
# names this commit, no --with-diff, `emulator: yes` with this tree's probe, and the APK's sha256 = its record's
# (plan check E19); otherwise built by build-test-apk.sh, which takes and releases the heavy-work lock itself, with a
# bounded wait (PLATURUM_LOCK_WAIT=3600, as heavy-lock.sh caps a wait inside the queue — E4) and never from a cold
# cache (hours inside the queue: refused). Then the APK's QML fault targets are compared with REF's (E13), and the
# session runs under the heavy-work lock (heavy-lock.sh run) for at most 45 minutes. The bound is `timeout` WITHOUT
# --foreground (review round 1 R1): at the bound it signals the session's whole process group — session.sh, its
# docker clients, the stand — so session.sh's trap runs and removes the containers; with --foreground only session.sh
# was signalled, its trap waited for a hanging `docker exec`, and the KILL a minute later left the emulator running.
# A cancel of the queued run reaches every process of the run anyway (scripts/test-lock forwards it to the run's scope).
# usage: run.sh <run> <work dir> <commit> <evidence dir> <target> <scenario…>
set -Eeuo pipefail
RUN=$1; W=$2; COMMIT=$3; EVID=$4; TARGET=$5; shift 5
SCEN=("$@")
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
REPO=$(git -C "$HERE" rev-parse --show-toplevel)
COMMON_DIR=$(git -C "$HERE" rev-parse --path-format=absolute --git-common-dir)
BUILD_DIR="${PLATURUM_BUILD_DIR:-$(dirname "$COMMON_DIR")/.apk-build}"
say() { echo "== [$(date '+%F %T')] run: $*"; }
die() { echo "emulator: REFUSED: $*" >&2; exit 2; }

TK_SHA=$(cd "$HERE/testkit" && find . -maxdepth 1 -type f -name '*.py' -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-64)
APK=""
for txt in $(ls -t "$BUILD_DIR"/out/Platurum-test-*-x86_64-"${COMMIT:0:9}"-emu.txt 2>/dev/null); do
    cand="${txt%.txt}.apk"
    [ -f "$cand" ] || continue
    grep -qE "^ref: .*  commit: $COMMIT  with-diff: none  arch: x86_64  variant: play\$" "$txt" || continue
    grep -qx "emulator: yes  testkit sha256: $TK_SHA" "$txt" || continue
    [ "$(sed -n 's/^size bytes: [0-9]*  sha256: //p' "$txt")" = "$(sha256sum "$cand" | cut -c1-64)" ] || continue
    APK="$cand"; break
done
if [ -n "$APK" ]; then
    say "reusing $APK"
else
    [ -d "$BUILD_DIR/src/.buildozer_qml" ] || die "no build cache in $BUILD_DIR/src: a cold build takes hours and is not run inside the test queue"
    say "building the emulator APK of $COMMIT"
    out=$(PLATURUM_LOCK_WAIT=3600 bash "$REPO/contrib/platurum/build-test-apk.sh" x86_64 --emulator --ref "$COMMIT" 2>&1 | tee "$EVID/build.log") \
        || die "the emulator build failed (log: $EVID/build.log)"
    APK=$(sed -n 's/^apk: //p' <<<"$out" | tail -n1)
    [ -f "$APK" ] || die "the build printed no APK"
fi
echo "$APK" > "$EVID/apk.txt"
python3 -I -B "$HERE/emu.py" check-apk --apk "$APK" --faults "$W/faults"

say "session (heavy-work lock, at most 45 min)"
set +e
bash "$REPO/contrib/platurum/tests/heavy-lock.sh" run -- timeout --kill-after=60 45m \
    bash "$HERE/session.sh" "$RUN" "$W" "$APK" "$EVID" --target "$TARGET" --scenarios "${SCEN[@]}"
RC=$?
set -e
if [ "$RC" = 124 ] || [ "$RC" = 137 ]; then
    echo "emulator: the session hit its 45-minute bound" >&2
fi
[ -f "$EVID/verdict.json" ] || { echo "emulator: no verdict written (exit $RC)" >&2; [ "$RC" != 0 ] || RC=3; }
exit $RC
