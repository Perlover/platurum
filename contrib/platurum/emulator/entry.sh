#!/usr/bin/env bash
# Platurum (BR-458): the entry of `make smoke|prove` (contrib/platurum/emulator/Makefile). Order (inventory §2.9, plan v1
# P7, plan check E4): refuse a caller holding the heavy-work lock (heavy-lock.sh check) → check every fault of the run on
# REF's own files (a stale anchor stops here, before any queue or emulator: exit 4) → the project's test queue
# (scripts/test-lock) → run.sh inside it.
# usage: entry.sh smoke|prove <REF> [<ONLY>]
set -Eeuo pipefail
TARGET=${1:-}; REF=${2:-}; ONLY=${3:-}
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
die() { echo "emulator: REFUSED: $*" >&2; exit 2; }
ALL="S1 S2 S3 S4 S5 S6 S7 S8 S9"
case "$TARGET" in
    smoke) SCEN=${ONLY:-$ALL} ;;
    prove)
        # one scenario per invocation: each session stays short and releases the queue and the lock (plan check E19)
        [ -n "$ONLY" ] || die "prove needs ONLY=<one of $ALL> (one scenario per session)"
        SCEN=$ONLY ;;
    *) die "target must be smoke or prove, got '$TARGET'" ;;
esac
# BR-459 (plan v1 D1, check F12): in the order of their numbers whatever ONLY's order — S5/S6 move W1's coins, and S1
# reads W1's funding as the stand left it; numerically, so S10… (BR-462) come after S9
SCEN=$(tr ', ' '\n\n' <<<"$SCEN" | sed '/^$/d' | sort -u -t S -k2,2n | tr '\n' ' ' | sed 's/ $//')
for s in $SCEN; do case " $ALL " in *" $s "*) ;; *) die "unknown scenario '$s' (known: $ALL)" ;; esac; done
[ "$TARGET" != prove ] || [ "$(wc -w <<<"$SCEN")" = 1 ] || die "prove takes ONE scenario, got: $SCEN"
[ -n "$REF" ] || die "REF=<commit> is required"

REPO=$(git -C "$HERE" rev-parse --show-toplevel)
COMMON_DIR=$(git -C "$HERE" rev-parse --path-format=absolute --git-common-dir)
MAIN=$(dirname "$COMMON_DIR")
COMMIT=$(git -C "$REPO" rev-parse --verify --quiet "$REF^{commit}") || die "git ref not found: $REF"
bash "$REPO/contrib/platurum/tests/heavy-lock.sh" check
# the pinned images (images.env, the one place — plan v1 P8): run by ID, any other refused
# shellcheck source=images.env
. "$HERE/images.env"
for img in "$EMU_IMAGE" "$STAND_IMAGE"; do
    [ "$(docker image inspect -f '{{.Id}}' "$img" 2>/dev/null)" = "$img" ] || die "the pinned image $img is not on this machine (images.env)"
done

STAMP=$(date '+%Y%m%d-%H%M%S')
RUN="${COMMIT:0:9}-$STAMP-$$"
W="/dev/shm/pemu-$RUN"
EVID="$MAIN/.apk-build/emulator-runs/${COMMIT:0:9}-$STAMP-$TARGET"
mkdir -m 700 "$W"
trap 'rm -rf -- "$W"' EXIT
mkdir -p "$EVID"
echo "emulator: $TARGET of $COMMIT, scenarios: $SCEN; run $RUN; evidence $EVID"

# REF's tree, read-only for the stand's CLI and the runner (the BIP39 list for the evidence redaction)
mkdir "$W/ref"
git -C "$REPO" archive "$COMMIT" | tar -x -C "$W/ref"
python3 -I -B "$HERE/emu.py" prepare --repo "$REPO" --ref "$COMMIT" --target "$TARGET" --scenarios $SCEN \
    --out "$W/faults" --evidence "$EVID"

set +e
"$REPO/scripts/test-lock" bash "$HERE/run.sh" "$RUN" "$W" "$COMMIT" "$EVID" "$TARGET" $SCEN
RC=$?
set -e
[ -f "$EVID/verdict.txt" ] && cat "$EVID/verdict.txt"
echo "emulator: exit $RC, evidence $EVID"
exit $RC
