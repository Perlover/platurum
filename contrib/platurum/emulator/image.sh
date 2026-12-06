#!/usr/bin/env bash
# Platurum (BR-460): `make -C contrib/platurum/emulator image` — build the emulator image from Dockerfile.emu, whose
# context is image/ alone (nothing else of this machine reaches the build), under the machine's heavy-work lock (an
# image build is heavy work; heavy-lock.sh run waits at most an hour). The network is used only by the recipe's
# download steps. Prints the new image ID and whether images.env pins it; never re-pins, deletes or retags an image
# other than its own tag. The build log (the package revisions, the archives' sha256) is kept under
# <main checkout>/.apk-build/emulator-image/.
# usage: image.sh [<NOCACHE>]   NOCACHE: empty (the cache is used), `all` (--no-cache), or stage names separated by
#                               commas (--no-cache-filter: e.g. `sdk` unpacks and checks the cached downloads again)
set -Eeuo pipefail
NOCACHE=${1:-}
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
REPO=$(git -C "$HERE" rev-parse --show-toplevel)
MAIN=$(dirname "$(git -C "$HERE" rev-parse --path-format=absolute --git-common-dir)")
TAG=electrum-android-emu:2
die() { echo "emulator image: REFUSED: $*" >&2; exit 2; }

flags=()
case "$NOCACHE" in
    '') ;;
    all) flags=(--no-cache) ;;
    *) [[ $NOCACHE =~ ^(base|tools|fetch|sdk)(,(base|tools|fetch|sdk))*$ ]] \
           || die "NOCACHE must be empty, all, or stages of Dockerfile.emu (base,tools,fetch,sdk), got '$NOCACHE'"
       flags=(--no-cache-filter "$NOCACHE") ;;
esac
bash "$REPO/contrib/platurum/tests/heavy-lock.sh" check

LOGDIR="$MAIN/.apk-build/emulator-image"
mkdir -p "$LOGDIR"
LOG="$LOGDIR/$(date '+%Y%m%d-%H%M%S')-$(git -C "$REPO" rev-parse --short=9 HEAD).log"
IID=$(mktemp)
trap 'rm -f "$IID"' EXIT
echo "emulator image: building $TAG from $HERE/Dockerfile.emu (log $LOG)"
T0=$(date +%s)
PLATURUM_LOCK_WAIT=3600 bash "$REPO/contrib/platurum/tests/heavy-lock.sh" run -- \
    docker build --progress=plain "${flags[@]}" -f "$HERE/Dockerfile.emu" --iidfile "$IID" -t "$TAG" "$HERE/image" \
    2>&1 | tee "$LOG"
ID=$(cat "$IID")
[ -n "$ID" ] || die "the build printed no image ID (log $LOG)"
SIZE=$(docker image inspect -f '{{.Size}}' "$ID")
{
    echo "emulator image: $ID ($TAG), $(( SIZE / 1000000 )) MB, built in $(( $(date +%s) - T0 )) s"
    revs=$(grep -oE '(fetched|sdk package|image holds) .*' "$LOG" || true)
    if [ -n "$revs" ]; then sed 's/^/  /' <<<"$revs"
    else echo "  every step came from the build cache: the revisions are in the log of the build that made them ($LOGDIR)"; fi
    # shellcheck source=images.env
    . "$HERE/images.env"
    if [ "$ID" = "$EMU_IMAGE" ]; then echo "images.env pins this image"
    else echo "images.env pins $EMU_IMAGE, not this image: re-pin EMU_IMAGE there to run the harness on it"; fi
} | tee -a "$LOG"
