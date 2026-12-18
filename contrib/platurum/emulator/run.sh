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
# BR-553: this file is the run's copy (entry.sh), outside any git tree, so the repository and the main checkout are
# arguments; the APK the first session of a run took is named in <apk file> (path, sha256) and the others take exactly
# that one. `started` in the evidence dir (session.sh) tells entry.sh that the session began.
# usage: run.sh <run> <work dir> <commit> <evidence dir> <target> <repository> <main checkout> <apk file> <scenario…>
set -Eeuo pipefail
RUN=$1; W=$2; COMMIT=$3; EVID=$4; TARGET=$5; REPO=$6; MAIN=$7; APK_FILE=$8; shift 8
SCEN=("$@")
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
BUILD_DIR="${PLATURUM_BUILD_DIR:-$MAIN/.apk-build}"
say() { echo "== [$(date '+%F %T')] run: $*"; }
die() { echo "emulator: REFUSED: $*" >&2; exit 2; }

TK_SHA=$(cd "$HERE/testkit" && find . -maxdepth 1 -type f -name '*.py' -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-64)
ours() { grep -qx "emulator: yes  testkit sha256: $TK_SHA" "$1"; }   # the build record names this copy's probe
# the emulator APK of a commit: the newest one built with this copy's probe whose sha256 is its record's (GOT), else built
# here (GOT; its log `<log>`). BR-644: REF's and, for a part that installs one, the previous release's
GOT=""
apk_of() {   # <commit> <log>
    local c=$1 log=$2 txt cand out
    GOT=""
    for txt in $(ls -t "$BUILD_DIR"/out/Platurum-test-*-x86_64-"${c:0:9}"-emu.txt 2>/dev/null); do
        cand="${txt%.txt}.apk"
        [ -f "$cand" ] || continue
        grep -qE "^ref: .*  commit: $c  with-diff: none  arch: x86_64  variant: play\$" "$txt" || continue
        ours "$txt" || continue
        [ "$(sed -n 's/^size bytes: [0-9]*  sha256: //p' "$txt")" = "$(sha256sum "$cand" | cut -c1-64)" ] || continue
        GOT="$cand"; say "reusing $GOT"; return 0
    done
    [ -d "$BUILD_DIR/src/.buildozer_qml" ] || die "no build cache in $BUILD_DIR/src: a cold build takes hours and is not run inside the test queue"
    say "building the emulator APK of $c"
    out=$(PLATURUM_LOCK_WAIT=3600 bash "$REPO/contrib/platurum/build-test-apk.sh" x86_64 --emulator --ref "$c" 2>&1 | tee "$log") \
        || die "the emulator build failed (log: $log)"
    GOT=$(sed -n 's/^apk: //p' <<<"$out" | tail -n1)
    [ -f "$GOT" ] || die "the build printed no APK"
    # build-test-apk.sh takes the probe from the live tree, the run from its copy: edited in between, they differ
    ours "${GOT%.apk}.txt" || { echo "emulator: the APK was built with another probe (testkit/) than this run's copy" >&2; exit 3; }
}
APK=""
if [ -f "$APK_FILE" ]; then
    read -r WANT APK < "$APK_FILE"
    [ -f "$APK" ] && [ "$(sha256sum "$APK" | cut -c1-64)" = "$WANT" ] || die "the APK of this run's first session is gone or changed: $APK"
    say "reusing $APK"
else
    apk_of "$COMMIT" "$EVID/build.log"
    APK=$GOT
fi
[ -f "$APK_FILE" ] || echo "$(sha256sum "$APK" | cut -c1-64) $APK" > "$APK_FILE"
echo "$APK" > "$EVID/apk.txt"
python3 -I -B "$HERE/emu.py" check-apk --apk "$APK" --faults "$W/faults"
# BR-644: the previous release a scenario of this part installs before REF (S26): its APK found or built as REF's, then
# checked against REF's (the same package, key, probe and directory, a versionCode not above REF's) and named in run.json
PREV=$(python3 -I -B "$HERE/emu.py" previous --work "$W")
if [ -n "$PREV" ]; then
    apk_of "$PREV" "$EVID/build-previous.log"
    python3 -I -B "$HERE/emu.py" check-previous --work "$W" --apk "$GOT" --ref-apk "$APK"
fi

say "session (heavy-work lock, at most 45 min)"
set +e
bash "$REPO/contrib/platurum/tests/heavy-lock.sh" run -- timeout --kill-after=60 45m \
    bash "$HERE/session.sh" "$RUN" "$W" "$APK" "$EVID" --target "$TARGET" --scenarios "${SCEN[@]}"
RC=$?
set -e
[ ! -f "$EVID/started" ] || echo $(( $(date +%s) - $(cat "$EVID/started") )) > "$EVID/session-seconds.txt"
if [ "$RC" = 124 ] || [ "$RC" = 137 ]; then
    echo "emulator: the session hit its 45-minute bound" >&2
fi
[ -f "$EVID/verdict.json" ] || { echo "emulator: no verdict written (exit $RC)" >&2; [ "$RC" != 0 ] || RC=3; }
exit $RC
