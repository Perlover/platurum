#!/usr/bin/env bash
# The one command of the fork's translation catalog: regenerate the template from the code, update every language
# file, check the placeholders of both catalogs, print what remains untranslated per language and slice.
#
# usage: contrib/platurum/locale/update.sh [--upstream DIR]
#   --upstream DIR   a directory holding <lang>/electrum.po of Electrum's catalog at the submodule commit recorded in
#                    this tree (e.g. an extraction made earlier); without it the script takes them itself:
#                    from electrum/locale/locale if the submodule is initialised at that commit, else by
#                    `git archive` of that commit from PLATURUM_UPSTREAM_LOCALE_GIT (default: the submodule's git dir
#                    of the APK build clone, <main checkout>/.apk-build/src/.git/modules/electrum/locale), read only.
#
# Runs i18n_tool.py all in Docker (image electrum-m3-qml:6.10, no network, your uid, HOME=/tmp); the tool writes
# contrib/platurum/locale/platurum.pot, po/*.po and newly-admitted.tsv in this tree. Exit status 1 on an error in the
# fork's catalogs or if an Electrum translation the format rule refuses would be shown.
set -Eeuo pipefail

IMAGE=electrum-m3-qml:6.10
die() { echo "update.sh: FAILED: $*" >&2; exit 1; }

UPSTREAM=""
while [ $# -gt 0 ]; do
    case "$1" in
        --upstream) [ $# -ge 2 ] || die "--upstream needs a directory"; UPSTREAM="$2"; shift 2 ;;
        -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
        *) die "unknown argument: $1" ;;
    esac
done

command -v docker >/dev/null || die "docker not found"
TREE=$(git -C "$(dirname "$(readlink -e "$0")")" rev-parse --show-toplevel)
cd "$TREE"
SUB_SHA=$(git ls-tree HEAD electrum/locale | awk '{print $3}')
[ -n "$SUB_SHA" ] || die "no electrum/locale submodule commit recorded in HEAD"

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
if [ -n "$UPSTREAM" ]; then
    UPSTREAM=$(readlink -e "$UPSTREAM") || die "--upstream directory does not exist"
    SRC="$UPSTREAM"
elif [ -f electrum/locale/locale/ru_RU/electrum.po ] && [ "$(git -C electrum/locale rev-parse HEAD 2>/dev/null)" = "$SUB_SHA" ]; then
    SRC="$TREE/electrum/locale/locale"
else
    GITDIR=${PLATURUM_UPSTREAM_LOCALE_GIT:-$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/.apk-build/src/.git/modules/electrum/locale}
    git --git-dir="$GITDIR" cat-file -e "$SUB_SHA^{commit}" 2>/dev/null \
        || die "submodule commit $SUB_SHA not found in $GITDIR (set PLATURUM_UPSTREAM_LOCALE_GIT or pass --upstream)"
    git --git-dir="$GITDIR" archive "$SUB_SHA" locale | tar -x -C "$TMP"
    SRC="$TMP/locale"
fi
ls "$SRC"/*/electrum.po >/dev/null 2>&1 || die "no <lang>/electrum.po in $SRC"
echo "update.sh: Electrum catalog: $SRC (submodule commit $SUB_SHA)"

docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$TREE":/src -w /src -v "$SRC":/upstream:ro \
    "$IMAGE" python3 -I contrib/platurum/locale/i18n_tool.py --root /src all --upstream /upstream
