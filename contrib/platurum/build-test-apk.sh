#!/usr/bin/env bash
# Build a Platurum TEST APK (debug, signed with a debug key you keep) in a private clone, and verify it.
#
# usage: contrib/platurum/build-test-apk.sh ARCH [--variant play|libre] [--emulator] [--ref REF] [--with-diff TREE] [--seed-cache DIR]
#        contrib/platurum/build-test-apk.sh [--variant play|libre] [--emulator] --verify-only FILE
#        contrib/platurum/build-test-apk.sh --check-badging FILE
#   ARCH          arm64-v8a (phones) | x86_64 (emulator)
#   --variant     play (default: the owner's phone, Google Play, the website — with the cloud place's Google code) or libre
#                 (F-Droid: no Google code); BR-260. The APK's name ends in -libre for libre. The verification proves it on the
#                 APK: play — the Authorization API and the glue class in the dex, the cloud's Python packed; libre — no
#                 com/google/android/gms, no AndroidX, no glue, no cloud Python
#   --emulator    (BR-458) the build for the emulator harness, x86_64 only: the probe of contrib/platurum/emulator/testkit/
#                 (of the tree this script is in) is copied into the clone as electrum/gui/qml/testkit/; the APK's name ends
#                 in -emu. The verification of EVERY test APK counts the probe in the packed archive (testkit, testkit_marker)
#                 and the harness's fault marker (fault_markers): without --emulator the probe must be absent, with it present;
#                 a fault marker is refused in every build (faults are overlaid on an installed build, never built in)
#   --verify-only only run the verification below on FILE (a test APK signed with the debug key of the build area) as the
#                 variant and exit: nothing is built, locked or stored
#   --ref REF     git ref of this repository to build (default: platurum); the clone is made from the tree
#                 this script is in
#   --with-diff   apply TREE's uncommitted changes (tracked diff against its HEAD + untracked, non-ignored files
#                 outside .claude/ and .track/) on top of REF
#   --seed-cache  if the clone has no .buildozer_qml yet, copy DIR there once (a plain copy, never hard links;
#                 a first build without a cache takes hours)
#   --check-badging  only apply the versionCode floor (below) to FILE, a recorded `aapt dump badging` output, and
#                 exit: nothing is built, locked or created
#
# env:
#   PLATURUM_BUILD_DIR  build area (default: <main checkout of this repository>/.apk-build); holds the clone
#                       (src/), the debug key (android_debug.keystore, required: never generated here, a new key
#                       would block updating an installed test build) and the results (out/)
#   PLATURUM_LOCK       lock file shared with other heavy jobs (default: /tmp/electrum-material3-exclusive.lock)
#   PLATURUM_LOCK_WAIT  seconds to wait for the lock (default: forever)
#   PLATURUM_BUILDER_TAG, PLATURUM_BUILDER_CONTAINER  the builder image's tag and the build container's name (BR-640;
#                       default electrum-android-builder-img-platurum and electrum-android-builder-cont-platurum):
#                       handed to the clone's build.sh, which must read them (a clone whose build.sh does not is refused
#                       when either is set: it would build under the shared names)
#
# The build is ./contrib/android/build.sh qml ARCH debug in the clone (Docker image
# electrum-android-builder-img-platurum). Everything after taking the lock runs under it (the cache copy too).
# BR-640: before it, the clone's toolchain (the builder image's inputs, the versions of the python3, hostpython3 and
# openssl recipes) must be this tree's: an older ref with another toolchain is refused, never built by its own build.sh;
# after it, the p4a commands of its log must carry the spec's p4a.extra_args (--skip-prebuilt, --no-optimize-python).
# Fails loudly on any step: "build-test-apk: FAILED at step '<step>': <reason>", non-zero exit.
#
# Rules for test builds (the owner's):
#   - a test build has its own package id (app.platurum.test.electrum); it installs next to Electrum and never
#     touches its data;
#   - never remove or replace the official Electrum app for a test build;
#   - never move a wallet with open Lightning channels into a test build.
# And (BR-20): a test build never has a lower versionCode than the test build v37 on the owner's phone (Android
# refuses to update to a lower one): MIN_VERSIONCODE below.

set -Eeuo pipefail

# v37 (arm64-v8a, 26.11.2026, aapt badging of .apk-build/out/Platurum-test-2026-11-26-182844-arm64-v8a-43b47cffe.txt)
MIN_VERSIONCODE=45408043
EXPECT_PACKAGE=app.platurum.test.electrum
EXPECT_LABEL='Test Platurum'  # BR-226: the test build is told from the release on the launcher (make_apk.sh APP_TITLE)
IMAGE="${PLATURUM_BUILDER_TAG:-electrum-android-builder-img-platurum}"
BUILD_TOOLS=/opt/android/android-sdk/build-tools/36.0.0

STEP="start"
die() { echo "build-test-apk: FAILED at step '$STEP': $*" >&2; exit 1; }
# shellcheck disable=SC2154  # rc is assigned inside the trap string
trap 'rc=$?; echo "build-test-apk: FAILED at step '"'"'$STEP'"'"' (exit $rc, line $LINENO: $BASH_COMMAND)" >&2; exit $rc' ERR
step() { STEP="$1"; echo "== [$(date '+%F %T')] $1"; }

# $1: `aapt dump badging` output; dies unless its versionCode is readable and at least MIN_VERSIONCODE
check_versioncode_floor() {
    local vc
    vc=$(sed -n "s/^package: name='[^']*' versionCode='\([0-9][0-9]*\)'.*/\1/p" <<<"$1")
    [ -n "$vc" ] || die "no versionCode in the badging"
    [ "$vc" -ge "$MIN_VERSIONCODE" ] || die "versionCode $vc below the floor $MIN_VERSIONCODE (v37)"
    echo "versionCode $vc (floor $MIN_VERSIONCODE)"
}

# BR-640 (plan v3 D5′, check E7/E12): the inputs of the builder image — contrib/android/Dockerfile and the files it COPYs —
# and the version of the python3, hostpython3 and openssl recipes, one line each ("<path> <sha256>|absent|version=<v>"),
# of tree $1, and one "<Dockerfile> copies <source>" line per COPY or ADD source. A clone whose lines differ from this
# script's tree is never built: its own build.sh would build another image under the same tag (and the shared tag is
# every tree's), and its p4a would build another Python or OpenSSL into
# the shared cache (p4a rebuilds python3 only for a new minor version, openssl never: the artefact check of
# `### toolchain` judges the rest). Other recipe changes build as before (BR-426: an older ref without the pyjnius patch).
# A COPY or ADD source of the Dockerfile outside the list below is refused: the list never falls behind the image.
toolchain_lines() {
    python3 -I - "$1" <<'PY'
import hashlib, os, re, sys
root = sys.argv[1]
DOCKERFILE = 'contrib/android/Dockerfile'
COPIED = ('contrib/android/apt.sources.list', 'contrib/android/apt.preferences',
          'contrib/android/gradle-verification-metadata.xml',
          'contrib/deterministic-build/requirements-build-base.txt',
          'contrib/deterministic-build/requirements-build-android.txt')
RECIPES = ('python3', 'hostpython3', 'openssl')

def digest(rel):
    p = os.path.join(root, rel)
    if not os.path.lexists(p):
        return 'absent'
    if os.path.islink(p) or not os.path.isfile(p):
        sys.exit(f'{rel} is not a regular file')
    with open(p, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()

def copy_sources(text):
    """the sources of every COPY and ADD instruction (continuation lines joined; --flags dropped; the last word is the
    destination)"""
    out = []
    for line in re.sub(r'\\\n', ' ', text).split('\n'):
        w = line.split()
        if not w or w[0].upper() not in ('COPY', 'ADD'):
            continue
        args = [a for a in w[1:] if not a.startswith('--')]
        if len(args) < 2 or args[0].startswith('['):
            sys.exit(f'{DOCKERFILE}: a {w[0]} instruction this check does not read: {line.strip()}')
        out += args[:-1]
    return out

lines = [f'{DOCKERFILE} {digest(DOCKERFILE)}']
if os.path.isfile(os.path.join(root, DOCKERFILE)):
    with open(os.path.join(root, DOCKERFILE), encoding='utf-8') as f:
        for src in copy_sources(f.read()):
            if src not in COPIED:
                sys.exit(f'{DOCKERFILE} copies {src}, which the toolchain check does not compare')
            lines.append(f'{DOCKERFILE} copies {src}')
lines += [f'{rel} {digest(rel)}' for rel in COPIED]
for r in RECIPES:
    rel = f'contrib/android/p4a_recipes/{r}/__init__.py'
    p = os.path.join(root, rel)
    if not os.path.lexists(p):
        lines.append(f'{rel} absent')
        continue
    if os.path.islink(p) or not os.path.isfile(p):
        sys.exit(f'{rel} is not a regular file')
    with open(p, encoding='utf-8') as f:
        versions = re.findall(r'^[ \t]+version = "([^"\n]*)"[ \t]*$', f.read(), re.M)
    if len(versions) != 1:
        sys.exit(f'{rel}: expected exactly one version = "..." line, found {len(versions)}')
    lines.append(f'{rel} version={versions[0]}')
print('\n'.join(lines))
PY
}

# BR-640 (review of track android-490, PB-1): the p4a commands of build log $1 carry the spec's p4a.extra_args. buildozer
# (log_level 2) logs every command it runs as "# Run [<argv as a Python list>]" and appends p4a.extra_args to every p4a
# command (buildozer/targets/android.py :117-118, :132; buildozer 6c4a4de of the builder image). Every `create` line
# (the recipes and the requirements) and every `apk` or `aab` line (the package; not buildozer's `aab -h` probe) must
# carry --skip-prebuilt (without it p4a installs a wheel pip finds for a requirement instead of building the pinned
# recipe, and checks no hash) and --no-optimize-python (asserts kept), each as an argument of its own; a log with no
# create or no package line is refused too, never passed as one without p4a commands
check_p4a_args() {
    local log="$1" runs n f
    runs=$({ grep -a -E "# Run \[.*'pythonforandroid\.toolchain', '(create|apk|aab)', " "$log" || true; } \
        | { grep -v -E "'pythonforandroid\.toolchain', '(apk|aab)', '-h'" || true; })
    n=$({ grep -c -E "'pythonforandroid\.toolchain', 'create', " <<<"$runs" || true; })
    [ "$n" -ge 1 ] || die "the build log holds no p4a create command line"
    n=$({ grep -c -E "'pythonforandroid\.toolchain', '(apk|aab)', " <<<"$runs" || true; })
    [ "$n" -ge 1 ] || die "the build log holds no p4a apk or aab command line"
    for f in --skip-prebuilt --no-optimize-python; do
        n=$({ grep -c -v -F "'$f'" <<<"$runs" || true; })
        [ "$n" = 0 ] || die "$n of the p4a command lines in the build log lack $f (contrib/android/buildozer_qml.spec p4a.extra_args)"
    done
    echo "p4a: --skip-prebuilt and --no-optimize-python on all $(wc -l <<<"$runs") command lines (create, package)"
}

# BR-640: the version = "…" of recipe $2 (python3, openssl) of tree $1; nothing printed and exit 1 unless exactly one
recipe_version() {
    local f="$1/contrib/android/p4a_recipes/$2/__init__.py" v
    [ -f "$f" ] || return 1
    v=$(sed -nE 's/^[[:space:]]+version = "([^"]*)"[[:space:]]*$/\1/p' "$f")
    [ -n "$v" ] && [ "$(wc -l <<<"$v")" = 1 ] || return 1
    printf '%s\n' "$v"
}

# ---------- arguments ----------
ARCH=""; REF="platurum"; WITH_DIFF=""; SEED=""; CHECK_BADGING=""; VARIANT="play"; VERIFY_ONLY=""; EMULATOR=0
while [ $# -gt 0 ]; do
    case "$1" in
        --variant) [ $# -ge 2 ] || die "--variant needs a value"; VARIANT="$2"; shift 2 ;;
        --verify-only) [ $# -ge 2 ] || die "--verify-only needs a file"; VERIFY_ONLY="$2"; shift 2 ;;
        --check-badging) [ $# -ge 2 ] || die "--check-badging needs a file"; CHECK_BADGING="$2"; shift 2 ;;
        --ref) [ $# -ge 2 ] || die "--ref needs a value"; REF="$2"; shift 2 ;;
        --with-diff) [ $# -ge 2 ] || die "--with-diff needs a tree path"; WITH_DIFF="$2"; shift 2 ;;
        --seed-cache) [ $# -ge 2 ] || die "--seed-cache needs a directory"; SEED="$2"; shift 2 ;;
        --emulator) EMULATOR=1; shift ;;
        -h|--help) sed -n '2,52p' "$0"; exit 0 ;;
        -*) die "unknown option: $1" ;;
        *) [ -z "$ARCH" ] || die "extra argument: $1"; ARCH="$1"; shift ;;
    esac
done
if [ -n "$CHECK_BADGING" ]; then
    STEP="check badging $CHECK_BADGING"
    [ -f "$CHECK_BADGING" ] && [ -r "$CHECK_BADGING" ] || die "not a readable file: $CHECK_BADGING"
    check_versioncode_floor "$(cat "$CHECK_BADGING")"
    exit 0
fi
case "$VARIANT" in play|libre) ;; *) die "--variant must be play or libre, got '$VARIANT'" ;; esac
if [ -n "$VERIFY_ONLY" ]; then
    [ -z "$ARCH" ] || die "--verify-only takes no ARCH"
    VERIFY_ONLY=$(readlink -e "$VERIFY_ONLY") || die "--verify-only file does not exist"
    [ -f "$VERIFY_ONLY" ] || die "--verify-only is not a file: $VERIFY_ONLY"
else
case "$ARCH" in arm64-v8a|x86_64) ;; *) die "ARCH must be arm64-v8a or x86_64, got '$ARCH'" ;; esac
[ "$EMULATOR" = 0 ] || [ "$ARCH" = x86_64 ] || die "--emulator builds only x86_64 (the emulator), got '$ARCH'"
fi

step "check inputs"
command -v docker >/dev/null || die "docker not found"
command -v flock >/dev/null || die "flock not found"
for n in "$IMAGE" "${PLATURUM_BUILDER_CONTAINER:-electrum-android-builder-cont-platurum}"; do
    [[ "$n" =~ ^[a-z0-9][a-z0-9._-]*$ ]] || die "PLATURUM_BUILDER_TAG and PLATURUM_BUILDER_CONTAINER must match ^[a-z0-9][a-z0-9._-]*\$, got '$n'"
done
SCRIPT_DIR=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
# the tree this script is in: the clone is made from it (refs are shared by all trees of the repository);
# the default build area is next to the main checkout (the parent of the common git dir)
REPO=$(git -C "$SCRIPT_DIR" rev-parse --show-toplevel)
COMMON_DIR=$(git -C "$SCRIPT_DIR" rev-parse --path-format=absolute --git-common-dir)
BUILD_DIR="${PLATURUM_BUILD_DIR:-$(dirname "$COMMON_DIR")/.apk-build}"
CLONE="$BUILD_DIR/src"
KEYSTORE="$BUILD_DIR/android_debug.keystore"
OUT_DIR="$BUILD_DIR/out"
LOCK="${PLATURUM_LOCK:-/tmp/electrum-material3-exclusive.lock}"
[ -f "$KEYSTORE" ] && [ -r "$KEYSTORE" ] || die "debug keystore not found/readable: $KEYSTORE (copy your debug key there)"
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
VSUFFIX=""; [ "$VARIANT" = play ] || VSUFFIX="-$VARIANT"
echo "build-test-apk: repo=$REPO ref=$REF commit=$COMMIT arch=$ARCH variant=$VARIANT with-diff=${WITH_DIFF:-none} build-dir=$BUILD_DIR"

# --verify-only: the steps from the lock to the APK's location are skipped (not indented: they keep their text)
if [ -z "$VERIFY_ONLY" ]; then

# ---------- lock: the build, the cache copy and the clone are heavy ----------
step "take lock $LOCK"
exec 9>>"$LOCK"
if [ -n "${PLATURUM_LOCK_WAIT:-}" ]; then
    flock -w "$PLATURUM_LOCK_WAIT" 9 || die "lock $LOCK busy for ${PLATURUM_LOCK_WAIT}s"
else
    flock -n 9 || { echo "lock $LOCK busy, waiting..."; flock 9; }
fi

# ---------- clone ----------
step "prepare clone $CLONE"
# --no-hardlinks: a local clone hard-links the object files of this repository by default, and the build
# container (root through sudo inside) mounts the clone read-write: a shared inode would let it change this
# repository's objects
if [ ! -d "$CLONE/.git" ]; then
    [ ! -e "$CLONE" ] || die "$CLONE exists but is not a git clone"
    git clone --quiet --no-hardlinks --no-checkout "$REPO" "$CLONE"
fi
[ "$(stat -c %u "$CLONE")" = "$(id -u)" ] || die "$CLONE is not owned by uid $(id -u)"
# a clone made before --no-hardlinks (or by hand) may still share object files: give it its own copies (same
# bytes, new inodes), then make sure nothing in its .git is shared any more
find "$CLONE/.git" -type f -links +1 -exec sh -c 'for f; do cp -p "$f" "$f.unshare" && mv -f "$f.unshare" "$f"; done' sh {} +
[ -z "$(find "$CLONE/.git" -type f -links +1 -print -quit)" ] || die "$CLONE/.git still shares files (hard links) with another tree"
git -C "$CLONE" fetch --quiet "$REPO" "$COMMIT"
git -C "$CLONE" checkout --quiet --force --detach "$COMMIT"
git -C "$CLONE" reset --quiet --hard "$COMMIT"
# keep only the buildozer cache: dist/ (old APKs), packages/, an old keystore all go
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

TESTKIT_SHA=""
if [ "$EMULATOR" = 1 ]; then
    step "add the emulator probe (BR-458) from $SCRIPT_DIR/emulator/testkit"
    TK_SRC="$SCRIPT_DIR/emulator/testkit"
    TK_DEST="$CLONE/electrum/gui/qml/testkit"
    [ -f "$TK_SRC/__init__.py" ] && [ ! -L "$TK_SRC" ] || die "no probe at $TK_SRC"
    [ ! -e "$TK_DEST" ] || die "$TK_DEST already exists in the build tree: REF or the diff carries the probe in a product path"
    # the probe stays in the persistent clone only while this script runs, whatever its end (review round 1 R7): a
    # build.sh started by hand in the clone afterwards must not pack it
    trap 'rm -rf -- "$TK_DEST"' EXIT
    mkdir "$TK_DEST"
    n=0
    while IFS= read -r -d '' f; do cp -- "$f" "$TK_DEST/"; n=$((n + 1)); done \
        < <(find "$TK_SRC" -maxdepth 1 -type f -name '*.py' -print0 | sort -z)
    TESTKIT_SHA=$(cd "$TK_DEST" && find . -type f -name '*.py' -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-64)
    echo "probe: $n files, sha256 $TESTKIT_SHA"
fi

step "check the clone builds the Platurum test identity"
grep -q '^export APP_PACKAGE_DOMAIN=app\.platurum\.test$' "$CLONE/contrib/android/make_apk.sh" \
    || die "make_apk.sh in the build tree does not set APP_PACKAGE_DOMAIN=app.platurum.test (wrong ref?)"
grep -q 'electrum-android-builder-cont-platurum' "$CLONE/contrib/android/build.sh" \
    || die "build.sh in the build tree does not use the -platurum container name (wrong ref?)"
if [ -n "${PLATURUM_BUILDER_TAG:-}${PLATURUM_BUILDER_CONTAINER:-}" ]; then
    grep -q 'PLATURUM_BUILDER_TAG' "$CLONE/contrib/android/build.sh" \
        || die "PLATURUM_BUILDER_TAG/PLATURUM_BUILDER_CONTAINER are set, but build.sh in the build tree does not read them: it would build under the shared names"
fi

step "check the clone's toolchain is this tree's (BR-640)"
TC_TREE=$(toolchain_lines "$REPO") || die "cannot read the toolchain of $REPO"
TC_CLONE=$(toolchain_lines "$CLONE") || die "cannot read the toolchain of the build tree"
if [ "$TC_TREE" != "$TC_CLONE" ]; then
    TC_DIFF=$(diff <(echo "$TC_TREE") <(echo "$TC_CLONE") | sed -n 's/^> \([^ ]*\) .*/\1/p' | sort -u | tr '\n' ' ' || true)
    die "the build tree's toolchain differs from this tree's (${TC_DIFF% }): a ref with another builder image or another Python/OpenSSL is not built here (BR-640)"
fi

step "place debug keystore"
cp "$KEYSTORE" "$CLONE/contrib/android/android_debug.keystore"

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
step "build ./contrib/android/build.sh qml $ARCH debug (log: $LOG)"
T0=$(date +%s)
set +e
# setsid: no controlling tty, so build.sh does not add "docker run -it"
( cd "$CLONE" && env -u ELECBUILD_COMMIT -u ELECBUILD_NOCACHE PLATURUM_VARIANT="$VARIANT" setsid --wait ./contrib/android/build.sh qml "$ARCH" debug ) < /dev/null > "$LOG" 2>&1
BUILD_RC=$?
set -e
T1=$(date +%s)
BUILD_SECS=$((T1 - T0))
echo "build exit code: $BUILD_RC, ${BUILD_SECS}s"
[ "$BUILD_RC" = 0 ] || { tail -n 40 "$LOG" >&2; die "build.sh exited $BUILD_RC (log: $LOG)"; }
bad_owner=$(find "$CLONE" -xdev ! -user "$(id -u)" -print -quit)
[ -z "$bad_owner" ] || die "build left files not owned by uid $(id -u), e.g. $bad_owner"

step "check the p4a arguments in the build log (BR-640)"
check_p4a_args "$LOG"

step "locate APK"
# exactly one APK of this arch, made by this build (the clone's dist/ was removed before it)
mapfile -t APKS < <(find "$CLONE/dist" -maxdepth 1 -type f -name "*-$ARCH-debug.apk" -newermt "@$T0" 2>/dev/null)
[ "${#APKS[@]}" = 1 ] || die "expected exactly one *-$ARCH-debug.apk newer than the build start in $CLONE/dist, found ${#APKS[@]}"
APK="${APKS[0]}"
APK_NAME=$(basename "$APK")
APK_DIR="$CLONE/dist"
PO_TREE="$CLONE"
else
    APK="$VERIFY_ONLY"; APK_NAME=$(basename "$APK"); APK_DIR=$(dirname "$APK"); PO_TREE="$REPO"
fi

# ---------- verify (offline, read-only mounts, my uid) ----------
step "verify APK in $IMAGE (variant $VARIANT)"
docker image inspect "$IMAGE" >/dev/null 2>&1 || die "image $IMAGE not found"
VERIFY_OUT=$(docker run --rm --name "platurum-apk-verify-$$" --network none \
    --user "$(id -u):$(id -g)" \
    -v "$APK_DIR:/apk:ro" -v "$KEYSTORE:/ks/android_debug.keystore:ro" \
    --entrypoint /bin/bash "$IMAGE" -c '
        set -euo pipefail
        BT='"$BUILD_TOOLS"'
        echo "### aapt badging"
        "$BT/aapt" dump badging "/apk/$1" | grep -E "^(package|application-label|application-icon-[0-9]+|application):"
        echo "### aapt permissions"
        "$BT/aapt" dump permissions "/apk/$1" | grep -E "^uses-permission(-sdk-23)?:"
        echo "### aapt resources"
        "$BT/aapt" dump resources "/apk/$1" | grep -oE "(drawable|mipmap)/(platurum_[a-z_]+|icon|icon_round)" | sort -u
        echo "### packaged QML (assets/private.tar)"
        cd /tmp && unzip -p "/apk/$1" assets/private.tar > private.tar
        echo "classic_qml $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/components/.*\.qml$" || true)"
        echo "classic_plugin_qml $(tar -tf private.tar | grep -cE "^(\./)?electrum/plugins/(trustedcoin|psbt_nostr)/qml/" || true)"
        echo "m3_qml $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/components_m3/.*\.qml$" || true)"
        echo "fork_catalogs $(tar -tf private.tar | grep -cE "^(\./)?electrum/platurum_locale/[a-z]{2}_[A-Z]{2}/LC_MESSAGES/platurum\.mo$" || true)"
        echo "fork_catalog_ru $(tar -tf private.tar | grep -cE "^(\./)?electrum/platurum_locale/ru_RU/LC_MESSAGES/platurum\.mo$" || true)"
        echo "### variant (BR-260)"
        echo "play_python $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/play/" || true)"
        echo "play_init $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/play/__init__\.pyc?$" || true)"
        mkdir /tmp/dex && cd /tmp/dex && unzip -q "/apk/$1" "classes*.dex"
        echo "gms_dex $({ grep -l -a "Lcom/google/android/gms/" classes*.dex || true; } | wc -l)"
        echo "gms_identity_dex $({ grep -l -a "Lcom/google/android/gms/auth/api/identity/" classes*.dex || true; } | wc -l)"
        echo "androidx_dex $({ grep -l -a "Landroidx/" classes*.dex || true; } | wc -l)"
        echo "glue_dex $({ grep -l -a "Lorg/electrum/cloud/DriveAuth;" classes*.dex || true; } | wc -l)"
        cd /tmp
        echo "### harness (BR-458)"
        # the probe of the emulator harness and its fault marker, read on the DECOMPRESSED archive (private.tar is
        # gzip: tar reads it by itself; a failing tar stops this container); scan_control counts a name every build
        # packs (ELECTRUM_VERSION, in every buildable ref: 10 lines on 9d7a4c174 of 19.11, on v1.0.0 and on
        # 4f6017481; review round 1 R5), so a scan that read nothing is refused instead of passing as 0
        tar -xOf private.tar > /tmp/private.raw
        echo "testkit $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/testkit/" || true)"
        echo "testkit_init $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/testkit/__init__\.pyc?$" || true)"
        echo "testkit_marker $(grep -a -c PLATURUM-TESTKIT-PROBE /tmp/private.raw || true)"
        echo "fault_markers $(cat /tmp/private.raw /tmp/dex/classes*.dex | grep -a -c PLATURUM-FAULT || true)"
        echo "scan_control $(grep -a -c ELECTRUM_VERSION /tmp/private.raw || true)"
        rm -f /tmp/private.raw
        echo "### pyjnius (BR-426)"
        # the lines of the packed jnius.so that carry the marker of the bound-methods patch; none: no libpybundle.so,
        # or no jnius.so in it (every step may fail without stopping the container: the count is judged outside)
        so=$({ unzip -Z1 "/apk/$1" || true; } | { grep -E "^lib/[^/]+/libpybundle\.so$" || true; } | head -n1)
        : > /tmp/jnius.so
        if [ -n "$so" ]; then
            { unzip -p "/apk/$1" "$so" | tar -xzOf - _python_bundle/site-packages/jnius/jnius.so > /tmp/jnius.so; } 2>/dev/null || true
        fi
        if [ -s /tmp/jnius.so ]; then
            echo "bound_methods $({ grep -a -c PLATURUM_BOUND_METHODS /tmp/jnius.so || true; } | head -n1)"
        else
            echo "bound_methods none"
        fi
        echo "### toolchain (BR-640)"
        # the Python and the OpenSSL the file packs (the version token in lib/<abi>/libpython3.N.so, the "OpenSSL X.Y.Z"
        # of lib/<abi>/libcrypto*.so) and the Kotlin types its dex files reference but no dex defines (less
        # kotlin/Metadata, an annotation); a file absent, not exactly one, or no single version in it: none. No step
        # stops the container: every line is judged outside
        libs=$({ unzip -Z1 "/apk/$1" || true; } | { grep -E "^lib/[^/]+/(libpython3\.[0-9]+\.so|libcrypto[^/]*\.so)$" || true; })
        py=$({ grep -E "/libpython3\.[0-9]+\.so$" <<<"$libs" || true; })
        v=none
        if [ -n "$py" ] && [ "$(wc -l <<<"$py")" = 1 ]; then
            minor=${py##*/libpython3.}; minor=${minor%.so}
            v=$({ unzip -p "/apk/$1" "$py" || true; } | tr -c "0-9." "\n" | { grep -xE "3\.$minor\.[0-9]+" || true; } | sort -u)
            [ -n "$v" ] && [ "$(wc -l <<<"$v")" = 1 ] || v=none
        fi
        echo "cpython $v"
        cr=$({ grep -E "/libcrypto[^/]*\.so$" <<<"$libs" || true; })
        v=none
        if [ -n "$cr" ] && [ "$(wc -l <<<"$cr")" = 1 ]; then
            v=$({ unzip -p "/apk/$1" "$cr" || true; } | { grep -a -o -E "OpenSSL [0-9]+\.[0-9]+\.[0-9]+" || true; } | sed "s/^OpenSSL //" | sort -u)
            [ -n "$v" ] && [ "$(wc -l <<<"$v")" = 1 ] || v=none
        fi
        echo "openssl $v"
        k=none
        if ls /tmp/dex/classes*.dex > /dev/null 2>&1 && [ -x "$BT/dexdump" ]; then
            # the types the classes are declared and coded with (dexdump -d: supertypes, fields, methods, instructions;
            # not the strings of Kotlin metadata annotations, which name Kotlin types compiled to Java ones)
            dd_ok=1; : > /tmp/dexdump.txt
            for f in /tmp/dex/classes*.dex; do "$BT/dexdump" -d "$f" >> /tmp/dexdump.txt 2> /dev/null || dd_ok=0; done
            { grep -a -o -E "Lkotlin/[A-Za-z0-9_/\$]+;" /tmp/dexdump.txt || true; } | sort -u | { grep -vx "Lkotlin/Metadata;" || true; } > /tmp/kotlin_ref.txt
            if [ "$dd_ok" = 1 ]; then
                sed -n "s/^  Class descriptor  : .\(Lkotlin\/[^;]*;\).\$/\1/p" /tmp/dexdump.txt | sort -u > /tmp/kotlin_def.txt
                k=$(comm -23 /tmp/kotlin_ref.txt /tmp/kotlin_def.txt | wc -l)
                echo "kotlin_referenced $(wc -l < /tmp/kotlin_ref.txt)"
                comm -23 /tmp/kotlin_ref.txt /tmp/kotlin_def.txt | head -n 5 | sed "s/^/kotlin_missing_type /"
            fi
        fi
        echo "kotlin_missing $k"
        echo "### apksigner"
        "$BT/apksigner" verify --print-certs "/apk/$1"
        echo "### keytool"
        keytool -list -v -keystore /ks/android_debug.keystore -storepass unsafepassword -alias electrum 2>/dev/null | grep -E "SHA256:"
    ' verify "$APK_NAME") || die "verification container failed"
echo "$VERIFY_OUT"

count() { sed -n "s/^$1 //p" <<<"$VERIFY_OUT"; }
# BR-458: the emulator probe and the harness's fault marker, judged first
for v in testkit testkit_init testkit_marker fault_markers scan_control; do
    [[ "$(count "$v")" =~ ^[0-9]+$ ]] || die "the verification printed no '$v' line"
done
[ "$(count scan_control)" -ge 1 ] || die "scan_control 0: the scan of the packed archive read nothing"
[ "$(count fault_markers)" = 0 ] || die "fault_markers $(count fault_markers): a fault of the emulator harness is packed (faults are never built in)"
if [ "$EMULATOR" = 1 ]; then
    [ "$(count testkit)" -ge 1 ] || die "testkit 0: --emulator, but the probe (electrum/gui/qml/testkit/) is not packed"
    [ "$(count testkit_init)" = 1 ] || die "testkit_init $(count testkit_init): --emulator, expected the probe's __init__ packed once"
    [ "$(count testkit_marker)" -ge 1 ] || die "testkit_marker 0: --emulator, but the probe's marker is not in the packed archive"
else
    [ "$(count testkit)" = 0 ] || die "testkit $(count testkit): the emulator probe (electrum/gui/qml/testkit/) is packed in a build without --emulator"
    [ "$(count testkit_marker)" = 0 ] || die "testkit_marker $(count testkit_marker): the emulator probe's marker is packed in a build without --emulator"
fi
echo "harness: testkit $(count testkit), testkit_marker $(count testkit_marker), fault_markers $(count fault_markers), scan_control $(count scan_control) (emulator build: $EMULATOR)"

PKG=$(sed -n "s/^package: name='\([^']*\)'.*/\1/p" <<<"$VERIFY_OUT")
LABEL=$(sed -n "s/^application-label:'\(.*\)'$/\1/p" <<<"$VERIFY_OUT")
APK_CERT=$(sed -n 's/^Signer #1 certificate SHA-256 digest: *//p' <<<"$VERIFY_OUT" | tr -d ': ' | tr 'A-F' 'a-f')
KEY_CERT=$(sed -n 's/^[[:space:]]*SHA256: *//p' <<<"$VERIFY_OUT" | head -n1 | tr -d ': ' | tr 'A-F' 'a-f')
SIGNERS=$(grep -c '^Signer #[0-9]* certificate SHA-256 digest:' <<<"$VERIFY_OUT" || true)
case "$PKG" in org.electrum.*) die "package '$PKG' is in the org.electrum domain (would clash with Electrum or switch its network)" ;; esac
[ "$PKG" = "$EXPECT_PACKAGE" ] || die "package is '$PKG', expected '$EXPECT_PACKAGE'"
[ "$LABEL" = "$EXPECT_LABEL" ] || die "application-label is '$LABEL', expected '$EXPECT_LABEL'"
check_versioncode_floor "$VERIFY_OUT"
[ "$SIGNERS" = 1 ] || die "expected exactly 1 signer, found $SIGNERS"
[ -n "$KEY_CERT" ] && [ ${#KEY_CERT} = 64 ] || die "could not read SHA-256 of the debug keystore"
[ "$APK_CERT" = "$KEY_CERT" ] || die "APK cert SHA-256 $APK_CERT != keystore SHA-256 $KEY_CERT"
for r in platurum_icon_background platurum_icon_foreground platurum_icon_monochrome platurum_notification_icon icon_round; do
    grep -qE "/$r\$" <<<"$VERIFY_OUT" || die "resource $r missing from the APK"
done
# the battery button opens the OS dialog only if the APK declares this (BR-27)
grep -q "^uses-permission: name='android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS'" <<<"$VERIFY_OUT" \
    || die "permission REQUEST_IGNORE_BATTERY_OPTIMIZATIONS missing from the APK"
# BR-260: the owner declared «advertising ID: No» in Play Console — no build declares Google's advertising-ID permission (a library's
# manifest merged into the APK could bring it)
! grep -qE "^uses-permission(-sdk-23)?: name='com\.google\.android\.gms\.permission\.AD_ID'" <<<"$VERIFY_OUT" \
    || die "the APK declares com.google.android.gms.permission.AD_ID (the advertising ID: declared «No» in Play Console)"
[ "$(count classic_qml)" = 0 ] || die "classic QML packaged: $(count classic_qml) files"
[ "$(count classic_plugin_qml)" = 0 ] || die "classic plugin QML packaged: $(count classic_plugin_qml) files"
[ "$(count m3_qml)" -gt 0 ] || die "no Material 3 QML packaged"
# the fork's own translation catalog (BR-51): one compiled file per language file in contrib/platurum/locale/po
FORK_PO_COUNT=$(find "$PO_TREE/contrib/platurum/locale/po" -maxdepth 1 -name '*.po' | wc -l)
[ "$(count fork_catalog_ru)" = 1 ] || die "electrum/platurum_locale/ru_RU/LC_MESSAGES/platurum.mo missing from the APK"
[ "$(count fork_catalogs)" = "$FORK_PO_COUNT" ] || die "fork catalogs in the APK: $(count fork_catalogs), language files: $FORK_PO_COUNT"
# BR-260 (plan v2 D4): the variant, on the APK; a missing line fails both variants
for v in gms_dex gms_identity_dex androidx_dex glue_dex play_python play_init; do
    [[ "$(count "$v")" =~ ^[0-9]+$ ]] || die "the verification printed no '$v' line"
done
if [ "$VARIANT" = play ]; then
    [ "$(count gms_identity_dex)" -ge 1 ] || die "play: the Authorization API (com/google/android/gms/auth/api/identity) is in no dex"
    [ "$(count glue_dex)" -ge 1 ] || die "play: the glue class org/electrum/cloud/DriveAuth is in no dex"
    [ "$(count play_init)" = 1 ] || die "play: electrum/gui/qml/play/__init__ is not packed (found $(count play_init))"
else
    for v in gms_dex androidx_dex glue_dex play_python; do
        [ "$(count "$v")" = 0 ] || die "libre: $v is $(count "$v"), expected 0"
    done
fi
echo "variant $VARIANT: gms_dex $(count gms_dex), gms_identity_dex $(count gms_identity_dex), androidx_dex $(count androidx_dex), glue_dex $(count glue_dex), play_python $(count play_python)"
# BR-426: the pyjnius of the APK is the one its tree's recipe asks for — a cache that already holds a pyjnius build
# never reads the recipe, so a patch added there can be missing from the APK (and a cache built with it lingers into
# a tree without it). The marker is in jnius.so exactly when the tree's recipe lists bound-methods.patch.
BOUND=$(count bound_methods)
[ -n "$BOUND" ] || die "the verification printed no 'bound_methods' line"
[[ "$BOUND" =~ ^[0-9]+$ ]] || die "bound_methods is '$BOUND': no jnius.so found in the APK's libpybundle.so"
if grep -q "bound-methods.patch" "$PO_TREE/contrib/android/p4a_recipes/pyjnius/__init__.py" 2>/dev/null; then
    [ "$BOUND" -ge 1 ] || die "bound_methods 0: the recipe lists bound-methods.patch, the APK's jnius.so lacks its marker (a stale pyjnius in the build cache)"
else
    [ "$BOUND" = 0 ] || die "bound_methods $BOUND: the APK's jnius.so carries the marker of bound-methods.patch, the recipe does not list it"
fi
echo "pyjnius: bound_methods $BOUND"
# BR-640 (plan v3 D6): the Python and the OpenSSL of the APK are its tree's recipes' (a cache that already holds a python3
# or openssl build of the same minor version never rebuilds it: E6 of track upstream-490), compared as exact strings, and
# no Kotlin type its dex files reference is missing (the rebased p4a keeps AGP's kotlin-stdlib out of the APK)
WANT_PY=$(recipe_version "$PO_TREE" python3) || die "no single version line in the python3 recipe of $PO_TREE"
WANT_SSL=$(recipe_version "$PO_TREE" openssl) || die "no single version line in the openssl recipe of $PO_TREE"
for v in cpython openssl kotlin_missing; do
    [ "$(grep -c "^$v " <<<"$VERIFY_OUT")" = 1 ] || die "the verification printed no single '$v' line"
done
[ "$(count cpython)" = "$WANT_PY" ] \
    || die "cpython $(count cpython): the APK's Python is not the python3 recipe's $WANT_PY (a Python of another version in the build cache?)"
[ "$(count openssl)" = "$WANT_SSL" ] \
    || die "openssl $(count openssl): the APK's OpenSSL is not the openssl recipe's $WANT_SSL (an OpenSSL of another version in the build cache?)"
[ "$(count kotlin_missing)" = 0 ] \
    || die "kotlin_missing $(count kotlin_missing): the APK's dex files reference Kotlin types no dex defines (kotlin-stdlib kept out of the APK?)"
echo "toolchain: cpython $WANT_PY, openssl $WANT_SSL, kotlin_missing 0"
if [ -n "$VERIFY_ONLY" ]; then
    STEP="done"
    echo "build-test-apk: verify OK ($VARIANT): $VERIFY_ONLY"
    exit 0
fi

# ---------- store ----------
step "store APK in $OUT_DIR"
SHORT=$(git -C "$CLONE" rev-parse --short=9 HEAD)
DIRTY=""; [ -z "$WITH_DIFF" ] || DIRTY="-wd"
ESUFFIX=""; [ "$EMULATOR" = 0 ] || ESUFFIX="-emu"
DEST="$OUT_DIR/Platurum-test-$STAMP-$ARCH-$SHORT$DIRTY$VSUFFIX$ESUFFIX.apk"
[ ! -e "$DEST" ] || die "$DEST already exists"
cp "$APK" "$DEST"
SIZE=$(stat -c %s "$DEST")
SHA=$(sha256sum "$DEST" | cut -d' ' -f1)
{
    echo "apk: $DEST"
    echo "source apk name: $APK_NAME"
    echo "ref: $REF  commit: $COMMIT  with-diff: ${WITH_DIFF:-none}  arch: $ARCH  variant: $VARIANT"
    if [ "$EMULATOR" = 1 ]; then echo "emulator: yes  testkit sha256: $TESTKIT_SHA"; else echo "emulator: no"; fi
    echo "build seconds: $BUILD_SECS  build exit: $BUILD_RC  log: $LOG"
    echo "size bytes: $SIZE  sha256: $SHA"
    echo "package: $PKG  label: $LABEL"
    echo "apk cert sha256: $APK_CERT"
    echo "key cert sha256: $KEY_CERT"
    echo "--- verification output"
    echo "$VERIFY_OUT"
} > "${DEST%.apk}.txt"

STEP="done"
echo "build-test-apk: OK"
echo "apk: $DEST"
echo "size: $SIZE bytes, build: ${BUILD_SECS}s, package: $PKG, label: $LABEL"
echo "cert sha256 (apk = key): $APK_CERT"
