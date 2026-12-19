#!/usr/bin/env bash
# Platurum (BR-458): the entry of `make smoke|prove` (contrib/platurum/emulator/Makefile). Order (inventory §2.9, plan v1
# P7, plan check E4): refuse a caller holding the heavy-work lock (heavy-lock.sh check) → check every fault of the run on
# REF's own files (a stale anchor stops here, before any queue or emulator: exit 4) → the project's test queue
# (scripts/test-lock) → run.sh inside it.
# BR-553: what runs is a COPY of this directory (emu.py snapshot), taken once the arguments are checked; this script then
# goes on as the copy's (`exec`: the same pid, a name with entry.sh — clean.sh tells a live run by both). An edit of the
# tree while the run waits or runs is never executed. A smoke is several sessions (sessions.txt), each a part of ONE run:
# its own stand, its own turn in the queue, its own 45 minutes; between two parts the queue is free for others.
# usage: entry.sh smoke|prove <REF> [<ONLY>]
#        (the copy's: … <REF> <ONLY> --copy <the run's dir> <repository> <main checkout> <commit of the harness>)
#   prove's ONLY may name ONE of the scenario's faults, `S<n>:<fault id>` (BR-462 plan v2 D9 + check E11): the session
#   runs the baseline and that fault only; the id reaches the runner as the work dir's file `fault-only.txt`, never in
#   the scenario list. Sessions prove a scenario TOGETHER only when their verdicts have the same `ref`, `apk.sha256`,
#   every `harness.*` hash and the same images (README).
set -Eeuo pipefail
TARGET=${1:-}; REF=${2:-}; ONLY=${3:-}
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
die() { echo "emulator: REFUSED: $*" >&2; exit 2; }
sessions() { python3 -I -B "$HERE/emu.py" sessions --only "$1"; }   # one line per session; a refusal: exit 2
FAULT=
case "$TARGET" in
    smoke)
        case "$ONLY" in *:*) die "a fault id is for prove only, got ONLY='$ONLY'" ;; esac
        # one line per session, each in the order of the scenarios' numbers whatever ONLY's order (BR-459 plan v1 D1, check
        # F12: S5/S6 move W1's coins, and S1 reads W1's funding as the stand left it)
        SCEN=$(sessions "$ONLY") || exit 2 ;;
    prove)
        # one scenario per invocation: each session stays short and releases the queue and the lock (plan check E19)
        [ -n "$ONLY" ] || die "prove needs ONLY=<one scenario> (one scenario per session)"
        case "$ONLY" in
            *:*)
                FAULT=${ONLY#*:}; ONLY=${ONLY%%:*}
                [ -n "$FAULT" ] || die "an empty fault id in ONLY"
                [[ $FAULT =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] || die "one fault id, as its file is named, got '$FAULT'"
                [ -f "$HERE/faults/$FAULT.json" ] || die "unknown fault '$FAULT' (no faults/$FAULT.json)"
                OWNER=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("scenario", ""))' \
                    "$HERE/faults/$FAULT.json")
                [ "$OWNER" = "$ONLY" ] || die "fault '$FAULT' is a fault of '$OWNER', not of '$ONLY'" ;;
        esac
        SCEN=$(sessions "$ONLY") || exit 2 ;;
    *) die "target must be smoke or prove, got '$TARGET'" ;;
esac
[ "$TARGET" != prove ] || [ "$(wc -w <<<"$SCEN")" = 1 ] || die "prove takes ONE scenario, got: $SCEN"
[ -n "$REF" ] || die "REF=<commit> is required"

SHM=${PEMU_SHM:-/dev/shm}
if [ "${4:-}" != --copy ]; then
    REPO=$(git -C "$HERE" rev-parse --show-toplevel)
    MAIN=$(dirname "$(git -C "$HERE" rev-parse --path-format=absolute --git-common-dir)")
    COMMIT=$(git -C "$REPO" rev-parse --verify --quiet "$REF^{commit}") || die "git ref not found: $REF"
    BASE="$SHM/pemu-${COMMIT:0:9}-$(date '+%Y%m%d-%H%M%S')-$$"
    mkdir -m 700 "$BASE"
    trap 'rm -rf -- "$BASE"' EXIT
    MARK=$(python3 -I -B "$HERE/emu.py" snapshot --src "$HERE" --repo "$REPO" --ref "$COMMIT" --out "$BASE/harness") || exit 2
    exec bash "$BASE/harness/entry.sh" "$TARGET" "$COMMIT" "${3:-}" --copy "$BASE" "$REPO" "$MAIN" "$MARK"
fi

# ---------- the copy: the run itself ----------
BASE=$5; REPO=$6; MAIN=$7; MARK=$8; COMMIT=$REF
[ "$HERE" = "$(readlink -e "$BASE")/harness" ] || die "--copy is this script's own call, not a caller's"
RUN=${BASE##*/pemu-}
WORKS=("$BASE")
trap 'rm -rf -- "${WORKS[@]}"' EXIT
bash "$REPO/contrib/platurum/tests/heavy-lock.sh" check
# the pinned images (images.env, the one place — plan v1 P8): run by ID, any other refused
# shellcheck source=images.env
. "$HERE/images.env"
for img in "$EMU_IMAGE" "$STAND_IMAGE"; do
    [ "$(docker image inspect -f '{{.Id}}' "$img" 2>/dev/null)" = "$img" ] || die "the pinned image $img is not on this machine (images.env)"
done

# BR-640: the evidence lives in the build area the run builds in (PLATURUM_BUILD_DIR, as run.sh; default the main checkout's
# .apk-build — the area the release gate reads)
EVID="${PLATURUM_BUILD_DIR:-$MAIN/.apk-build}/emulator-runs/${RUN%-*}-$TARGET"
# the run's evidence dir is its own (review A, Ф3): the name holds the second, not the pid, so a run of the same commit
# started in the same second is refused here, before any queue — it would mix its parts' logs into this one's and take
# their `started` for its own
mkdir -p "${EVID%/*}"
mkdir "$EVID" 2>/dev/null || die "the evidence dir $EVID is taken: another $TARGET of this commit began in the same second; start again"
mapfile -t PARTS <<<"$SCEN"
N=${#PARTS[@]}
echo "emulator: $TARGET of $COMMIT, $N session(s): $(paste -sd'|' <<<"$SCEN")${FAULT:+, fault $FAULT only}; harness $MARK; run $RUN; evidence $EVID"

# REF's tree, read-only for the stand's CLI and the runner (the BIP39 list for the evidence redaction)
W=$BASE
mkdir "$W/ref"
git -C "$REPO" archive "$COMMIT" | tar -x -C "$W/ref"
# BR-462 (plan v2 D3): the code of the channel-backup decoder PINNED to a good tag — the electrum/ of v1.0.3, by its
# commit (a tag can move; this sha cannot); stand.sh mounts it read-only into the decoder's container, never REF's tree
GOOD=489e9e5ff433e9d5a2436968e5135d782b41534c
mkdir "$W/good"
git -C "$REPO" archive "$GOOD" electrum | tar -x -C "$W/good"

# every part's work dir and faults, before any queue: a stale fault of the last part stops the run here. The session
# removes its work dir itself; ref and good are hard links (a container sees the part's dir alone: a symlink out of it
# would hang). The dirs end in this script's pid, as clean.sh reads it
work() { echo "$SHM/pemu-${RUN%-*}-p$1-$$"; }
evid() { [ "$TARGET" = smoke ] && echo "$EVID/part-$1" || echo "$EVID"; }
for ((k = 1; k <= N; k++)); do
    W=$(work "$k")
    WORKS+=("$W")
    mkdir -m 700 "$W"
    mkdir -p "$(evid "$k")"
    cp -al "$BASE/ref" "$BASE/good" "$W/"
    [ -z "$FAULT" ] || echo "$FAULT" > "$W/fault-only.txt"
    SMOKE=()
    [ "$TARGET" != smoke ] || SMOKE=(--run "$RUN" --part "$k" --parts "$(paste -sd';' <<<"$SCEN")")
    [ "$TARGET" != smoke ] || [ -z "$ONLY" ] || SMOKE+=(--only)
    # shellcheck disable=SC2086
    # BR-644: PLATURUM_EMU_PREVIOUS (`make … PREVIOUS=<ref>`, empty: a scenario's own PREVIOUS_RELEASE) reaches the copy
    # through `exec`; prepare resolves it only for a part whose scenario installs a previous release (run.json `previous`)
    python3 -I -B "$HERE/emu.py" prepare --repo "$REPO" --ref "$COMMIT" --target "$TARGET" --scenarios ${PARTS[k-1]} \
        --out "$W/faults" --evidence "$(evid "$k")" --harness-commit "$MARK" --previous "${PLATURUM_EMU_PREVIOUS:-}" \
        "${SMOKE[@]}"
done

# The parts, one after another (plan v2 D4 + edit F4). A part runs in the background and is waited for, so a signal to
# this script reaches the queue's wrapper (which passes it to the run), and the dirs go only after the run ended.
CHILD=; CANCEL=
cancel() { CANCEL=$1; [ -z "$CHILD" ] || kill -TERM "$CHILD" 2>/dev/null || true; }
trap 'cancel 129' HUP
trap 'cancel 130' INT
trap 'cancel 143' TERM
run_part() {   # <k>: one turn in the queue; the part's exit code in RC
    "$REPO/scripts/test-lock" bash "$HERE/run.sh" "${RUN%-*}-p$1-$$" "$(work "$1")" "$COMMIT" "$(evid "$1")" "$TARGET" \
        "$REPO" "$MAIN" "$BASE/apk.txt" ${PARTS[$1-1]} &
    CHILD=$!
    while :; do
        wait "$CHILD"; RC=$?
        kill -0 "$CHILD" 2>/dev/null || break
    done
    CHILD=
}
set +e
ERROR=; FIRST=0
for ((k = 1; k <= N; k++)); do
    for try in 1 2 3; do
        [ -z "$CANCEL" ] || break 2
        run_part "$k"
        # refused by the queue or the lock before the session began: the same part queues again, three times at most
        [ "$RC" = 75 ] && [ ! -e "$(evid "$k")/started" ] && [ "$try" -lt 3 ] || break
        echo "emulator: session $k never started (the queue or the lock refused); queued again" >&2
    done
    [ "$RC" != 3 ] || ERROR=3
    [ "$FIRST" != 0 ] || FIRST=$RC
    case "$RC" in 129|130|143) CANCEL=${CANCEL:-$RC} ;; esac
    [ -z "$CANCEL" ] || break
    if [ ! -e "$(evid "$k")/started" ]; then
        [ "$k" = "$N" ] || echo "emulator: session $k never started (exit $RC): the sessions after it are not run" >&2
        break
    fi
done
if [ -n "$CANCEL" ]; then RC=$CANCEL; else RC=${ERROR:-$FIRST}; fi
set -e
if [ "$TARGET" = smoke ]; then
    for ((k = 1; k <= N; k++)); do [ ! -f "$(evid "$k")/verdict.txt" ] || cat "$(evid "$k")/verdict.txt"; done
    # the parts judged as the release gate judges them: a run that is not whole is never an exit 0
    python3 -I -B "$HERE/emu.py" smoke-result --evidence "$EVID" || [ "$RC" != 0 ] || RC=1
else
    [ ! -f "$EVID/verdict.txt" ] || cat "$EVID/verdict.txt"
fi
echo "emulator: exit $RC, evidence $EVID"
exit "$RC"
