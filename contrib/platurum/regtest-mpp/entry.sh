#!/usr/bin/env bash
# Platurum (BR-290): the entry of `make -C contrib/platurum/regtest-mpp measure`. Order (as the emulator's entry.sh):
# refuse a caller holding the heavy-work lock (heavy-lock.sh check) → the receiver's tree (REF exported by git archive,
# or a copy of this checkout's working tree) → the project's test queue (scripts/test-lock) → inside it the heavy-work
# lock (heavy-lock.sh run), and mpp.py under it for at most 80 minutes. mpp.py removes its containers and network
# itself (a SIGTERM of the bound included); `make clean` removes what a killed run left.
# usage: entry.sh <REF or empty> <senders> <cases>
set -Eeuo pipefail
REF=${1:-}; SENDERS=${2:-lnd,cln,electrum}; CASES=${3:-600000,900000,1200000,M,1340000,any:900000,any:1200000}
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
die() { echo "regtest-mpp: REFUSED: $*" >&2; exit 2; }
REPO=$(git -C "$HERE" rev-parse --show-toplevel)
COMMON_DIR=$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)
MAIN=$(dirname "$COMMON_DIR")
bash "$REPO/contrib/platurum/tests/heavy-lock.sh" check
STAMP=$(date '+%Y%m%d-%H%M%S')
if [ -n "$REF" ]; then
    COMMIT=$(git -C "$REPO" rev-parse --verify --quiet "$REF^{commit}") || die "git ref not found: $REF"
    LABEL="commit $COMMIT"
    TAG=${COMMIT:0:9}
else
    LABEL="working tree of $REPO at $(git -C "$REPO" rev-parse HEAD) + $(git -C "$REPO" status --porcelain | wc -l) changed paths"
    TAG="wt-$(git -C "$REPO" rev-parse --short=9 HEAD)"
fi
RUN="$TAG-$STAMP-$$"
W="/dev/shm/prmpp-$RUN"
EVID="$MAIN/.apk-build/regtest-mpp-runs/$TAG-$STAMP"
mkdir -m 700 "$W" "$W/work"
trap 'rm -rf -- "$W"' EXIT
mkdir -p "$EVID"
if [ -n "$REF" ]; then
    mkdir "$W/tree"
    git -C "$REPO" archive "$COMMIT" | tar -x -C "$W/tree"
    TREE="$W/tree"
else
    # a COPY of the working tree as it is now (tracked and untracked files, ignored ones left out; a submodule's gitlink
    # not followed): the receiver runs this snapshot, so edits made while the run waits or runs do not reach it
    mkdir "$W/tree"
    git -C "$REPO" ls-files -z -co --exclude-standard | tar --null --no-recursion --ignore-failed-read -C "$REPO" -T - -cf - | tar -x -C "$W/tree"
    TREE="$W/tree"
    git -C "$REPO" diff HEAD > "$EVID/tree.diff"
fi
echo "regtest-mpp: receiver = $LABEL; senders $SENDERS; cases $CASES; run $RUN; evidence $EVID"
set +e
"$REPO/scripts/test-lock" bash "$REPO/contrib/platurum/tests/heavy-lock.sh" run -- \
    timeout --kill-after=60 80m python3 -I -B "$HERE/mpp.py" --run "$RUN" --work "$W/work" --tree "$TREE" \
    --label "$LABEL" --out "$EVID" --senders "$SENDERS" --cases "$CASES"
RC=$?
set -e
[ -f "$EVID/table.md" ] && cat "$EVID/table.md"
echo "regtest-mpp: exit $RC, evidence $EVID"
exit $RC
