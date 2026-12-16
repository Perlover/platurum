#!/usr/bin/env bash
# Platurum (BR-610): the entry of `make -C contrib/platurum/regtest-bolt12 record` (and, BR-614, `request`). Order (as
# regtest-mpp's entry.sh): refuse a caller holding the heavy-work lock (heavy-lock.sh check) → the project's test queue
# (scripts/test-lock) → inside it the heavy-work lock (heavy-lock.sh run), and the stand under it: stand.py (record) for
# at most 25 minutes, request.py (request: the tree's wallet asks CLN for invoices) and, BR-615, pay.py (pay: it pays
# CLN offers) for at most 40. The stand removes its
# containers and network itself (a SIGTERM of the bound included); `make clean` removes what a killed run left.
set -Eeuo pipefail
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
REPO=$(git -C "$HERE" rev-parse --show-toplevel)
COMMON_DIR=$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)
MAIN=$(dirname "$COMMON_DIR")
MODE=${1:-record}
case "$MODE" in
  record)  STAND=(stand.py); BOUND=25m; SUFFIX='' ;;
  request) STAND=(request.py); BOUND=40m; SUFFIX='-request' ;;
  pay)     STAND=(pay.py); BOUND=40m; SUFFIX='-pay' ;;
  *) echo "entry.sh: unknown mode $MODE (record | request | pay)" >&2; exit 2 ;;
esac
bash "$REPO/contrib/platurum/tests/heavy-lock.sh" check
STAMP=$(date '+%Y%m%d-%H%M%S')
RUN="$(git -C "$REPO" rev-parse --short=9 HEAD)-$STAMP-$$"
W="/dev/shm/prb12-$RUN"
EVID="$MAIN/.apk-build/regtest-bolt12-runs/$STAMP$SUFFIX"
mkdir -m 700 "$W"
trap 'rm -rf -- "$W"' EXIT
if [ "$MODE" = request ] || [ "$MODE" = pay ]; then
    # the wallet runs a snapshot of the tree as it is now (tracked and new files of electrum/ and run_electrum), so the
    # tree can change while the stand runs
    mkdir "$W/tree"
    (cd "$REPO" && git ls-files -co --exclude-standard -z -- electrum run_electrum | xargs -0 tar cf -) | tar xf - -C "$W/tree"
    STAND+=(--tree "$W/tree")
fi
mkdir -p "$EVID"
echo "regtest-bolt12: run $RUN; evidence $EVID"
set +e
"$REPO/scripts/test-lock" bash "$REPO/contrib/platurum/tests/heavy-lock.sh" run -- \
    timeout --kill-after=60 "$BOUND" python3 -I -B "$HERE/${STAND[0]}" "${STAND[@]:1}" --run "$RUN" --work "$W" --out "$EVID"
RC=$?
set -e
echo "regtest-bolt12: $MODE exit $RC, evidence $EVID"
exit $RC
