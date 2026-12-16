#!/usr/bin/env bash
# Platurum (BR-610): the entry of `make -C contrib/platurum/regtest-bolt12 record`. Order (as regtest-mpp's entry.sh):
# refuse a caller holding the heavy-work lock (heavy-lock.sh check) → the project's test queue (scripts/test-lock) →
# inside it the heavy-work lock (heavy-lock.sh run), and stand.py under it for at most 25 minutes. stand.py removes its
# containers and network itself (a SIGTERM of the bound included); `make clean` removes what a killed run left.
set -Eeuo pipefail
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
REPO=$(git -C "$HERE" rev-parse --show-toplevel)
COMMON_DIR=$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)
MAIN=$(dirname "$COMMON_DIR")
bash "$REPO/contrib/platurum/tests/heavy-lock.sh" check
STAMP=$(date '+%Y%m%d-%H%M%S')
RUN="$(git -C "$REPO" rev-parse --short=9 HEAD)-$STAMP-$$"
W="/dev/shm/prb12-$RUN"
EVID="$MAIN/.apk-build/regtest-bolt12-runs/$STAMP"
mkdir -m 700 "$W"
trap 'rm -rf -- "$W"' EXIT
mkdir -p "$EVID"
echo "regtest-bolt12: run $RUN; evidence $EVID"
set +e
"$REPO/scripts/test-lock" bash "$REPO/contrib/platurum/tests/heavy-lock.sh" run -- \
    timeout --kill-after=60 25m python3 -I -B "$HERE/stand.py" --run "$RUN" --work "$W" --out "$EVID"
RC=$?
set -e
echo "regtest-bolt12: exit $RC, evidence $EVID (the fixture: $EVID/offers.json)"
exit $RC
