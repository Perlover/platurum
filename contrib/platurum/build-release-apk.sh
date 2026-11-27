#!/usr/bin/env bash
# Build a Platurum RELEASE APK (unsigned: package app.platurum.wallet) in its own build area, and verify it.
#
# usage: contrib/platurum/build-release-apk.sh ARCH [--ref REF] [--with-diff TREE] [--seed-cache DIR]
#        contrib/platurum/build-release-apk.sh ARCH --verify-only APK
#   ARCH          arm64-v8a (phones) | x86_64 (emulator)
#   --ref REF     git ref of this repository to build (default: platurum); the clone is made from the tree
#                 this script is in
#   --with-diff   apply TREE's uncommitted changes (tracked diff against its HEAD + untracked, non-ignored files
#                 outside .claude/ and .track/) on top of REF
#   --seed-cache  if the clone has no .buildozer_qml yet, copy DIR there once (a plain copy, never hard links;
#                 a first build without a cache takes hours). A cache made by test builds is fine: the release
#                 build copies its Electrum dist directories to the wallet dist once (contrib/android/make_apk.sh)
#   --verify-only only run the checks below on APK (an APK of ARCH, built from this tree's version) and exit:
#                 nothing is built, locked or created
#
# env:
#   PLATURUM_RELEASE_BUILD_DIR  release build area (default: <main checkout>/.apk-build/release): the clone (src/)
#                               and the results (out/<time>-<commit>/Platurum-<version>-<abi>-release-unsigned.apk)
#   PLATURUM_BUILD_DIR          the TEST build area (default: <main checkout>/.apk-build), only to refuse it: the
#                               release clone is never the test clone, inside it or around it, never the main
#                               checkout or a worktree of this repository
#   PLATURUM_LOCK, PLATURUM_LOCK_WAIT  as in build-test-apk.sh (default lock /tmp/electrum-material3-exclusive.lock)
#
# The build is ./contrib/android/build.sh qml ARCH release-unsigned in the clone. Nothing here signs: signing is a
# separate step with the developer key (contrib/platurum/release/). The checks (offline container, read-only):
# the APK carries no signature (no META-INF/*.SF|RSA|DSA|EC, no APK signing block) and passes zipalign -c -P 16 4;
# package app.platurum.wallet, label Platurum, versionName = PLATURUM_VERSION, versionCode = get_apk_versioncode.py
# --release, not debuggable; BuildConfig and the resource table in app.platurum.wallet; the same packaged QML,
# catalogs (one per language file of the tree, ru_RU among them), resources and permission as test builds; the Qt
# jars from this ABI's wallet dist, none from Electrum's; exactly one APK in dist/, named
# Platurum-<version>-<abi>-release-unsigned.apk; the test build cache untouched.
# Fails loudly on any step: "build-release-apk: FAILED at step '<step>': <reason>", non-zero exit.

set -Eeuo pipefail

EXPECT_PACKAGE=app.platurum.wallet
EXPECT_LABEL=Platurum
MODE=release-unsigned
IMAGE=electrum-android-builder-img-platurum
BUILD_TOOLS=/opt/android/android-sdk/build-tools/36.0.0

STEP="start"
die() { echo "build-release-apk: FAILED at step '$STEP': $*" >&2; exit 1; }
# shellcheck disable=SC2154  # rc is assigned inside the trap string
trap 'rc=$?; echo "build-release-apk: FAILED at step '"'"'$STEP'"'"' (exit $rc, line $LINENO: $BASH_COMMAND)" >&2; exit $rc' ERR
step() { STEP="$1"; echo "== [$(date '+%F %T')] $1"; }

# PLATURUM_VERSION of a tree, read as buildozer reads it (version.regex of buildozer_qml.spec, first match)
platurum_version() {
    python3 -c 'import re, sys; print(re.search(r"PLATURUM_VERSION = '"'"'(.*)'"'"'", open(sys.argv[1], encoding="utf-8").read()).group(1))' \
        "$1/electrum/version.py"
}

# the number of the fork's language files of a tree: a release APK carries one compiled catalog per file, as a
# test APK does (build-test-apk.sh)
fork_po_count() { find "$1/contrib/platurum/locale/po" -maxdepth 1 -name '*.po' | wc -l; }

# 0 if path $1 is path $2 or inside it (both canonical)
is_within() { case "$1/" in "$2"/*) return 0 ;; esac; return 1; }

# ---------- arguments ----------
ARCH=""; REF="platurum"; WITH_DIFF=""; SEED=""; VERIFY_ONLY=""
while [ $# -gt 0 ]; do
    case "$1" in
        --ref) [ $# -ge 2 ] || die "--ref needs a value"; REF="$2"; shift 2 ;;
        --with-diff) [ $# -ge 2 ] || die "--with-diff needs a tree path"; WITH_DIFF="$2"; shift 2 ;;
        --seed-cache) [ $# -ge 2 ] || die "--seed-cache needs a directory"; SEED="$2"; shift 2 ;;
        --verify-only) [ $# -ge 2 ] || die "--verify-only needs an APK"; VERIFY_ONLY="$2"; shift 2 ;;
        -h|--help) sed -n '2,33p' "$0"; exit 0 ;;
        -*) die "unknown option: $1" ;;
        *) [ -z "$ARCH" ] || die "extra argument: $1"; ARCH="$1"; shift ;;
    esac
done
case "$ARCH" in arm64-v8a|x86_64) ;; *) die "ARCH must be arm64-v8a or x86_64, got '$ARCH'" ;; esac

SCRIPT_DIR=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
# the tree this script is in: the clone is made from it; the default areas are next to the main checkout
REPO=$(git -C "$SCRIPT_DIR" rev-parse --show-toplevel)
COMMON_DIR=$(git -C "$SCRIPT_DIR" rev-parse --path-format=absolute --git-common-dir)
MAIN=$(dirname "$COMMON_DIR")

# ---------- the checks of one APK (offline, read-only mounts, my uid) ----------
# $1: the APK; $2: the PLATURUM_VERSION it must carry; $3: the versionCode it must carry; $4: the number of the
# fork's catalogs it must carry (fork_po_count of the tree it is built from). Sets VERIFY_OUT.
verify_apk() {
    local apk="$1" want_version="$2" want_code="$3" want_catalogs="$4" apk_dir apk_name
    apk_dir=$(dirname "$apk"); apk_name=$(basename "$apk")
    docker image inspect "$IMAGE" >/dev/null 2>&1 || die "image $IMAGE not found"
    VERIFY_OUT=$(docker run --rm --name "platurum-release-verify-$$" --network none \
        --user "$(id -u):$(id -g)" -v "$apk_dir:/apk:ro" \
        --entrypoint /bin/bash "$IMAGE" -c '
            set -euo pipefail
            BT='"$BUILD_TOOLS"'
            A="/apk/$1"
            echo "### signature"
            echo "v1_sig_entries $(unzip -Z1 "$A" | grep -cE "^META-INF/.*\.(SF|RSA|DSA|EC)$" || true)"
            echo "sig_block_magic $(grep -c -a "APK Sig Block 42" "$A" || true)"
            set +e
            "$BT/apksigner" verify "$A" > /tmp/apksigner.out 2>&1
            echo "apksigner_rc $?"
            "$BT/zipalign" -c -P 16 4 "$A" > /tmp/zipalign.out 2>&1
            echo "zipalign_rc $?"
            set -e
            sed "s/^/apksigner: /" /tmp/apksigner.out | head -n 5
            echo "### aapt badging"
            # note: aapt prints "application-debuggable" as a bare line, without a colon
            "$BT/aapt" dump badging "$A" | grep -E "^(package|application-label|application-icon-[0-9]+|application|native-code):|^application-debuggable$"
            echo "### aapt permissions"
            "$BT/aapt" dump permissions "$A" | grep -E "^uses-permission:"
            echo "### aapt resources"
            "$BT/aapt" dump resources "$A" > /tmp/res.txt
            { grep -E "^Package Group [0-9]+ id=0x7f " /tmp/res.txt || true; } | sed "s/^/resource_table: /"
            grep -oE "(drawable|mipmap)/(platurum_[a-z_]+|icon|icon_round)" /tmp/res.txt | sort -u
            echo "### dex"
            cd /tmp && mkdir dex && cd dex && unzip -q "$A" "classes*.dex"
            echo "buildconfig_dex $({ grep -l -a "Lapp/platurum/wallet/BuildConfig;" classes*.dex || true; } | wc -l)"
            echo "### packaged QML (assets/private.tar)"
            cd /tmp && unzip -p "$A" assets/private.tar > private.tar
            echo "classic_qml $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/components/.*\.qml$" || true)"
            echo "classic_plugin_qml $(tar -tf private.tar | grep -cE "^(\./)?electrum/plugins/(trustedcoin|psbt_nostr)/qml/" || true)"
            echo "m3_qml $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/components_m3/.*\.qml$" || true)"
            echo "fork_catalogs $(tar -tf private.tar | grep -cE "^(\./)?electrum/platurum_locale/[a-z]{2}_[A-Z]{2}/LC_MESSAGES/platurum\.mo$" || true)"
            echo "fork_catalog_ru $(tar -tf private.tar | grep -cE "^(\./)?electrum/platurum_locale/ru_RU/LC_MESSAGES/platurum\.mo$" || true)"
        ' verify "$apk_name") || die "verification container failed"
    echo "$VERIFY_OUT"
    count() { sed -n "s/^$1 //p" <<<"$VERIFY_OUT"; }
    # unsigned first: a signed file is not the output of a release-unsigned build
    [ "$(count v1_sig_entries)" = 0 ] || die "the APK is signed: $(count v1_sig_entries) v1 signature entries in META-INF"
    [ "$(count sig_block_magic)" = 0 ] || die "the APK is signed: it carries an APK signing block"
    [ "$(count apksigner_rc)" != 0 ] || die "apksigner verifies the APK: it is signed"
    [ "$(count zipalign_rc)" = 0 ] || die "the APK fails zipalign -c -P 16 4 (the signing step refuses it)"
    ! grep -q "^application-debuggable$" <<<"$VERIFY_OUT" || die "the APK is debuggable"
    local pkg code vname label resname
    pkg=$(sed -n "s/^package: name='\([^']*\)'.*/\1/p" <<<"$VERIFY_OUT")
    code=$(sed -n "s/^package: name='[^']*' versionCode='\([0-9]*\)'.*/\1/p" <<<"$VERIFY_OUT")
    vname=$(sed -n "s/^package: .* versionName='\([^']*\)'.*/\1/p" <<<"$VERIFY_OUT")
    label=$(sed -n "s/^application-label:'\(.*\)'$/\1/p" <<<"$VERIFY_OUT")
    resname=$(sed -n "s/^resource_table: .* name=\([^ ]*\).*/\1/p" <<<"$VERIFY_OUT")
    [ "$pkg" = "$EXPECT_PACKAGE" ] || die "package is '$pkg', expected '$EXPECT_PACKAGE'"
    [ "$label" = "$EXPECT_LABEL" ] || die "application-label is '$label', expected '$EXPECT_LABEL'"
    [ "$vname" = "$want_version" ] || die "versionName is '$vname', expected '$want_version' (PLATURUM_VERSION)"
    [ "$code" = "$want_code" ] || die "versionCode is '$code', expected '$want_code' (get_apk_versioncode.py --release)"
    [ "$resname" = "$EXPECT_PACKAGE" ] || die "resource table package is '$resname', expected '$EXPECT_PACKAGE'"
    [ "$(count buildconfig_dex)" = 1 ] || die "app/platurum/wallet/BuildConfig in $(count buildconfig_dex) dex files, expected 1"
    local r
    for r in platurum_icon_background platurum_icon_foreground platurum_icon_monochrome platurum_notification_icon icon_round; do
        grep -qE "/$r\$" <<<"$VERIFY_OUT" || die "resource $r missing from the APK"
    done
    grep -q "^uses-permission: name='android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS'" <<<"$VERIFY_OUT" \
        || die "permission REQUEST_IGNORE_BATTERY_OPTIMIZATIONS missing from the APK"
    [ "$(count classic_qml)" = 0 ] || die "classic QML packaged: $(count classic_qml) files"
    [ "$(count classic_plugin_qml)" = 0 ] || die "classic plugin QML packaged: $(count classic_plugin_qml) files"
    [ "$(count m3_qml)" -gt 0 ] || die "no Material 3 QML packaged"
    [ "$(count fork_catalog_ru)" = 1 ] || die "electrum/platurum_locale/ru_RU/LC_MESSAGES/platurum.mo missing from the APK"
    [ "$(count fork_catalogs)" = "$want_catalogs" ] || die "fork catalogs in the APK: $(count fork_catalogs), language files: $want_catalogs"
    VERIFY_PKG="$pkg"; VERIFY_CODE="$code"; VERIFY_VERSION="$vname"
}

if [ -n "$VERIFY_ONLY" ]; then
    step "verify $VERIFY_ONLY"
    command -v docker >/dev/null || die "docker not found"
    VERIFY_ONLY=$(readlink -e "$VERIFY_ONLY") || die "--verify-only APK does not exist"
    V=$(platurum_version "$REPO") || die "could not read PLATURUM_VERSION of $REPO"
    # -B: no electrum/__pycache__ in this tree
    WANT_CODE=$(python3 -B "$REPO/contrib/android/get_apk_versioncode.py" --release "$ARCH") || die "no release versionCode"
    WANT_CATALOGS=$(fork_po_count "$REPO")
    verify_apk "$VERIFY_ONLY" "$V" "$WANT_CODE" "$WANT_CATALOGS"
    echo "build-release-apk: verify OK: $VERIFY_PKG $VERIFY_VERSION ($VERIFY_CODE)"
    exit 0
fi

# ---------- the build area: never the test clone, the main checkout or a worktree (before anything is created) ----------
step "check build area"
REL_AREA="${PLATURUM_RELEASE_BUILD_DIR:-$MAIN/.apk-build/release}"
TEST_AREA="${PLATURUM_BUILD_DIR:-$MAIN/.apk-build}"
CLONE=$(realpath -m "$REL_AREA/src")
TEST_SRC=$(realpath -m "$TEST_AREA/src")
! is_within "$CLONE" "$TEST_SRC" || die "release clone $CLONE is the test build clone $TEST_SRC or inside it"
! is_within "$TEST_SRC" "$CLONE" || die "release clone $CLONE contains the test build clone $TEST_SRC"
while IFS= read -r line; do
    case "$line" in
        "worktree "*) [ "$CLONE" != "$(realpath -m "${line#worktree }")" ] \
            || die "release clone $CLONE is a work tree of this repository" ;;
    esac
done < <(git -C "$REPO" worktree list --porcelain)
if [ -e "$CLONE/.git" ]; then
    CLONE_COMMON=$(git -C "$CLONE" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
    [ -z "$CLONE_COMMON" ] || [ "$(realpath -m "$CLONE_COMMON")" != "$(realpath -m "$COMMON_DIR")" ] \
        || die "release clone $CLONE shares the git dir of this repository"
fi
OUT_DIR=$(realpath -m "$REL_AREA/out")
LOCK="${PLATURUM_LOCK:-/tmp/electrum-material3-exclusive.lock}"

step "check inputs"
command -v docker >/dev/null || die "docker not found"
command -v flock >/dev/null || die "flock not found"
COMMIT=$(git -C "$REPO" rev-parse --verify --quiet "$REF^{commit}") || die "git ref not found in $REPO: $REF"
if [ -n "$WITH_DIFF" ]; then
    WITH_DIFF=$(readlink -e "$WITH_DIFF") || die "--with-diff path does not exist"
    git -C "$WITH_DIFF" rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "--with-diff is not a git tree: $WITH_DIFF"
fi
if [ -n "$SEED" ]; then
    SEED=$(readlink -e "$SEED") || die "--seed-cache directory does not exist"
    [ -d "$SEED" ] || die "--seed-cache is not a directory: $SEED"
fi
mkdir -p "$OUT_DIR"
STAMP=$(date '+%Y-%m-%d-%H%M%S')
LOG="$OUT_DIR/build-$STAMP-$ARCH.log"
echo "build-release-apk: repo=$REPO ref=$REF commit=$COMMIT arch=$ARCH with-diff=${WITH_DIFF:-none} clone=$CLONE"

# ---------- lock: the build, the cache copy and the clone are heavy ----------
step "take lock $LOCK"
exec 9>>"$LOCK"
if [ -n "${PLATURUM_LOCK_WAIT:-}" ]; then
    flock -w "$PLATURUM_LOCK_WAIT" 9 || die "lock $LOCK busy for ${PLATURUM_LOCK_WAIT}s"
else
    flock -n 9 || { echo "lock $LOCK busy, waiting..."; flock 9; }
fi

# ---------- clone (as build-test-apk.sh) ----------
step "prepare clone $CLONE"
# --no-hardlinks: the build container mounts the clone read-write; a shared inode would let it change this
# repository's objects
if [ ! -d "$CLONE/.git" ]; then
    [ ! -e "$CLONE" ] || die "$CLONE exists but is not a git clone"
    mkdir -p "$(dirname "$CLONE")"
    git clone --quiet --no-hardlinks --no-checkout "$REPO" "$CLONE"
fi
[ "$(stat -c %u "$CLONE")" = "$(id -u)" ] || die "$CLONE is not owned by uid $(id -u)"
find "$CLONE/.git" -type f -links +1 -exec sh -c 'for f; do cp -p "$f" "$f.unshare" && mv -f "$f.unshare" "$f"; done' sh {} +
[ -z "$(find "$CLONE/.git" -type f -links +1 -print -quit)" ] || die "$CLONE/.git still shares files (hard links) with another tree"
git -C "$CLONE" fetch --quiet "$REPO" "$COMMIT"
git -C "$CLONE" checkout --quiet --force --detach "$COMMIT"
git -C "$CLONE" reset --quiet --hard "$COMMIT"
# keep only the buildozer cache: dist/ (old APKs), packages/ all go
git -C "$CLONE" clean -ffdxq -e /.buildozer_qml
git -C "$CLONE" submodule --quiet foreach --recursive 'git reset --quiet --hard; git clean -ffdxq' 2>/dev/null || true
[ "$(git -C "$CLONE" rev-parse HEAD)" = "$COMMIT" ] || die "clone HEAD is not $COMMIT"
[ -z "$(git -C "$CLONE" status --porcelain --ignore-submodules=all)" ] || die "clone is not clean after reset"
[ ! -e "$CLONE/dist" ] || die "dist/ survived the clean"

if [ -n "$WITH_DIFF" ]; then
    step "apply uncommitted changes of $WITH_DIFF"
    WT_HEAD=$(git -C "$WITH_DIFF" rev-parse HEAD)
    [ "$WT_HEAD" = "$COMMIT" ] || echo "WARNING: tree HEAD $WT_HEAD != $COMMIT; applying its diff anyway"
    PATCH=$(mktemp)
    git -C "$WITH_DIFF" diff --binary HEAD -- . ':(exclude).claude' ':(exclude).track' > "$PATCH"
    if [ -s "$PATCH" ]; then
        git -C "$CLONE" apply --whitespace=nowarn "$PATCH" || { rm -f "$PATCH"; die "the tree's diff does not apply on $COMMIT"; }
    fi
    rm -f "$PATCH"
    echo "applied tracked changes:"; git -C "$CLONE" diff --stat | tail -n 1
    n=0
    while IFS= read -r -d '' f; do
        mkdir -p "$CLONE/$(dirname "$f")"
        cp -a "$WITH_DIFF/$f" "$CLONE/$f"
        n=$((n + 1))
    done < <(git -C "$WITH_DIFF" ls-files -z --others --exclude-standard -- . ':(exclude).claude' ':(exclude).track')
    echo "copied $n untracked files"
fi

step "check the clone builds the Platurum release identity"
grep -q '^    export APP_PACKAGE_NAME=wallet$' "$CLONE/contrib/android/make_apk.sh" \
    || die "make_apk.sh in the build tree has no release package name (wrong ref?)"
V=$(platurum_version "$CLONE") || die "could not read PLATURUM_VERSION of the clone"
WANT_CODE=$(python3 -B "$CLONE/contrib/android/get_apk_versioncode.py" --release "$ARCH") || die "no release versionCode for $V"
WANT_CATALOGS=$(fork_po_count "$CLONE")
echo "PLATURUM_VERSION $V, versionCode $WANT_CODE, language files $WANT_CATALOGS"

if [ ! -d "$CLONE/.buildozer_qml" ]; then
    if [ -n "$SEED" ]; then
        step "seed buildozer cache from $SEED (plain copy, read only)"
        cp -a --reflink=never "$SEED" "$CLONE/.buildozer_qml.partial"
        mv "$CLONE/.buildozer_qml.partial" "$CLONE/.buildozer_qml"
    else
        echo "NOTE: no buildozer cache in the clone; a first build from scratch takes hours (see --seed-cache)"
    fi
fi

# ---------- build ----------
step "build ./contrib/android/build.sh qml $ARCH $MODE (log: $LOG)"
T0=$(date +%s)
set +e
# setsid: no controlling tty, so build.sh does not add "docker run -it"
( cd "$CLONE" && env -u ELECBUILD_COMMIT -u ELECBUILD_NOCACHE setsid --wait ./contrib/android/build.sh qml "$ARCH" "$MODE" ) < /dev/null > "$LOG" 2>&1
BUILD_RC=$?
set -e
T1=$(date +%s)
BUILD_SECS=$((T1 - T0))
echo "build exit code: $BUILD_RC, ${BUILD_SECS}s"
[ "$BUILD_RC" = 0 ] || { tail -n 40 "$LOG" >&2; die "build.sh exited $BUILD_RC (log: $LOG)"; }
bad_owner=$(find "$CLONE" -xdev ! -user "$(id -u)" -print -quit)
[ -z "$bad_owner" ] || die "build left files not owned by uid $(id -u), e.g. $bad_owner"
if [ -d "$TEST_SRC/.buildozer_qml" ]; then
    touched=$(find "$TEST_SRC/.buildozer_qml" -maxdepth 5 -newermt "@$T0" -print -quit)
    [ -z "$touched" ] || die "the test build cache changed during this build: $touched"
fi

step "check the Qt jars came from this ABI's wallet dist"
grep -q -- "build-$ARCH/build/libs_collections/wallet/jar/Qt6Android.jar" "$LOG" \
    || die "no --add-jar of build-$ARCH/build/libs_collections/wallet/jar/Qt6Android.jar in the build log"
! grep -q -- "libs_collections/Electrum/jar" "$LOG" || die "the build log names jars of the Electrum dist"

step "locate APK"
APK_NAME="Platurum-$V-$ARCH-$MODE.apk"
APK="$CLONE/dist/$APK_NAME"
[ -f "$APK" ] || die "$APK missing"
[ -n "$(find "$APK" -newermt "@$T0")" ] || die "$APK is older than the build start"
mapfile -t ALL_APKS < <(find "$CLONE/dist" -maxdepth 1 -type f -name '*.apk')
[ "${#ALL_APKS[@]}" = 1 ] || die "expected only $APK_NAME in $CLONE/dist, found: ${ALL_APKS[*]}"

step "verify APK in $IMAGE"
verify_apk "$APK" "$V" "$WANT_CODE" "$WANT_CATALOGS"

# ---------- store ----------
step "store APK in $OUT_DIR"
SHORT=$(git -C "$CLONE" rev-parse --short=9 HEAD)
DIRTY=""; [ -z "$WITH_DIFF" ] || DIRTY="-wd"
DEST_DIR="$OUT_DIR/$STAMP-$SHORT$DIRTY"
[ ! -e "$DEST_DIR" ] || die "$DEST_DIR already exists"
mkdir "$DEST_DIR"
DEST="$DEST_DIR/$APK_NAME"
cp "$APK" "$DEST"
SIZE=$(stat -c %s "$DEST")
SHA=$(sha256sum "$DEST" | cut -d' ' -f1)
{
    echo "apk: $DEST"
    echo "ref: $REF  commit: $COMMIT  with-diff: ${WITH_DIFF:-none}  arch: $ARCH  mode: $MODE"
    echo "build seconds: $BUILD_SECS  build exit: $BUILD_RC  log: $LOG"
    echo "size bytes: $SIZE  sha256: $SHA"
    echo "package: $VERIFY_PKG  versionName: $VERIFY_VERSION  versionCode: $VERIFY_CODE"
    echo "--- verification output"
    echo "$VERIFY_OUT"
} > "${DEST%.apk}.txt"

STEP="done"
echo "build-release-apk: OK"
echo "apk: $DEST"
echo "size: $SIZE bytes, build: ${BUILD_SECS}s, package: $VERIFY_PKG, version: $VERIFY_VERSION ($VERIFY_CODE), unsigned"
