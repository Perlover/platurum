#!/usr/bin/env bash
# Build a Platurum RELEASE APK — or, with --aab, the Google Play bundle — (unsigned: package app.platurum.wallet) in
# its own build area, and verify it.
#
# usage: contrib/platurum/build-release-apk.sh ARCH [--aab] [--variant play|libre] [--ref REF] [--with-diff TREE] [--seed-cache DIR]
#        contrib/platurum/build-release-apk.sh ARCH [--aab] [--variant play|libre] --verify-only FILE
#   ARCH          arm64-v8a (phones) | x86_64 (emulator)
#   --variant     play (default: Google Play and the website, with the cloud place's Google code) or libre (no Google code;
#                 an APK only, named ...-release-unsigned-libre.apk); BR-260. Checked on the file: play - the Authorization API
#                 and the glue class in the dex, the cloud's Python packed; libre - no com/google/android/gms, no AndroidX, no glue,
#                 no cloud Python. A bundle is always play
#   --aab         the Google Play bundle (BR-182) instead of the website's APK: the same build without the
#                 permission REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, versionCode get_apk_versioncode.py --release null
#   --ref REF     git ref of this repository to build (default: platurum); the clone is made from the tree
#                 this script is in
#   --with-diff   apply TREE's uncommitted changes (tracked diff against its HEAD + untracked, non-ignored files
#                 outside .claude/ and .track/) on top of REF
#   --seed-cache  if the clone has no .buildozer_qml yet, copy DIR there once (a plain copy, never hard links;
#                 a first build without a cache takes hours). A cache made by test builds is fine: the release
#                 build copies its Electrum dist directories to the wallet dist once (contrib/android/make_apk.sh)
#   --verify-only only run the checks below on FILE (an APK, or with --aab a bundle, of ARCH, built from this tree's
#                 version) and exit: nothing is built, locked or created
#
# env:
#   PLATURUM_RELEASE_BUILD_DIR  release build area (default: <main checkout>/.apk-build/release): the clone (src/)
#                               and the results (out/<time>-<commit>/Platurum-<version>-<abi>-release-unsigned.apk|.aab).
#                               The clone is this script's only: the marker src.release-clone next to it holds its
#                               resolved path, written when this script makes the clone (or takes an empty directory
#                               there); an existing src without that marker is refused before anything is removed. A
#                               clone made before the marker existed is marked by hand, once (the refusal names the
#                               printf command when src looks like a release clone: .buildozer_qml/ and
#                               contrib/android/build.sh)
#   PLATURUM_BUILD_DIR          the TEST build area (default: <main checkout>/.apk-build), only to refuse it: the
#                               release clone is never the test clone, inside it or around it, never the main
#                               checkout or a worktree of this repository
#   PLATURUM_LOCK, PLATURUM_LOCK_WAIT  as in build-test-apk.sh (default lock /tmp/electrum-material3-exclusive.lock)
#   PLATURUM_BUILDER_TAG, PLATURUM_BUILDER_CONTAINER  as in build-test-apk.sh (BR-640): the builder image this script
#                               builds with and verifies in, and the container name it waits to be absent
#
# The build is ./contrib/android/build.sh qml ARCH release-unsigned (--aab: release-unsigned-aab) in the clone. Its
# container has the network and the clone read-write, so nothing it can write is executed or interpreted here: before
# every build, under the lock, the clone gets a NEW .git (cloned from this repository; the old one removed, never
# followed), the work tree is cleaned first and then checked out from it, every git command here runs with hooks,
# fsmonitor and submodule recursion off, none runs on the clone after the container, the cache directory is no symbolic
# link, and what the container printed (and what the verification containers print, stdout and stderr) reaches the
# terminal as printable ASCII only. No builder container may exist when it starts. BR-640: the clone's toolchain (the
# builder image's inputs, the versions of the python3, hostpython3 and openssl recipes) must be this tree's, checked
# before the build: an older ref with another toolchain is refused, never built by its own build.sh; after it, the p4a
# commands of its log must carry the spec's p4a.extra_args (--skip-prebuilt, --no-optimize-python).
# Nothing here signs: signing is a separate step (contrib/platurum/release/). The checks (offline container, read-only):
# first, for the APK and the bundle's universal APK (BR-458): the emulator probe and the harness's fault marker are not
# packed (testkit, testkit_marker, fault_markers 0 on the decompressed archive and the dex; scan_control >= 1);
# APK: no signature (no META-INF/*.SF|RSA|DSA|EC, no APK signing block), zipalign -c -P 16 4; package
# app.platurum.wallet, label Platurum, versionName = PLATURUM_VERSION, versionCode = get_apk_versioncode.py --release,
# not debuggable; BuildConfig and the resource table in app.platurum.wallet; the same packaged QML, catalogs (one per
# language file of the tree, ru_RU among them), resources and permission REQUEST_IGNORE_BATTERY_OPTIMIZATIONS as test
# builds; the Qt jars from this ABI's wallet dist, none from Electrum's or another ABI's (the build log), and every jar
# the dist's build.gradle packs equal (sha256) to the same name in this ABI's collection (BR-390); exactly one APK in
# dist/, named Platurum-<version>-<abi>-release-unsigned.apk; the test build cache untouched; BR-640: the packed Python
# and OpenSSL are the versions of the tree's python3 and openssl recipes, and no Kotlin type a dex file references is
# missing (also on the bundle's universal APK).
# AAB (in the bundletool image, Dockerfile.bundletool next to this file, built here when absent — the only network
# step besides the build): the jar's sha256; no signature; bundletool validate; its manifest (package, versionName,
# versionCode = --release null, targetSdkVersion 36, not debuggable, <application> with allowBackup="false" and the
# data extraction rules @xml/platurum_data_extraction_rules, BR-393); native code for ARCH only; its uses-permission and
# uses-permission-sdk-23 names = the spec's android.permissions without REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, read twice
# (the manifest, and aapt on bundletool's universal APK); on that APK the content checks of the APK above.
# Fails loudly on any step: "build-release-apk: FAILED at step '<step>': <reason>", non-zero exit.

set -Eeuo pipefail

EXPECT_PACKAGE=app.platurum.wallet
EXPECT_LABEL=Platurum
EXPECT_TARGET_SDK=36
IMAGE="${PLATURUM_BUILDER_TAG:-electrum-android-builder-img-platurum}"
BUILDER_CONTAINER="${PLATURUM_BUILDER_CONTAINER:-electrum-android-builder-cont-platurum}"   # contrib/android/build.sh's container name
BUILD_TOOLS=/opt/android/android-sdk/build-tools/36.0.0
BATTERY=REQUEST_IGNORE_BATTERY_OPTIMIZATIONS
# bundletool (Dockerfile.bundletool: the same literal, checked again in every container before the jar runs)
BUNDLETOOL_VERSION=1.18.1
BUNDLETOOL_SHA256=675786493983787ffa11550bdb7c0715679a44e1643f3ff980a529e9c822595c
BUNDLETOOL_JAR=/opt/bundletool/bundletool-all-1.18.1.jar
BUNDLETOOL_REPO=platurum-bundletool
BUNDLETOOL_BASE_REPO=localhost/platurum-bundletool-base   # a temporary base tag: a miss can only reach 127.0.0.1
# git on the clone: no hook, no fsmonitor, no recursion into submodules, whatever any config says
GITQ=(-c core.hooksPath=/dev/null -c core.fsmonitor=false -c submodule.recurse=false)

# what reaches the terminal: printable ASCII, tab and newline only (no escape sequence from a build's output)
# (in bash alone: die runs before the tools are checked)
printable() { local LC_ALL=C; printf '%s\n' "${1//[^[:print:]$'\t']/}"; }
term() { local l; while IFS= read -r l || [ -n "$l" ]; do printable "$l"; done; }
STEP="start"
die() { printable "build-release-apk: FAILED at step '$STEP': $*" >&2; exit 1; }
# shellcheck disable=SC2154  # rc is assigned inside the trap string
trap 'rc=$?; printable "build-release-apk: FAILED at step '"'"'$STEP'"'"' (exit $rc, line $LINENO: $BASH_COMMAND)" >&2; exit $rc' ERR
step() { STEP="$1"; echo "== [$(date '+%F %T')] $1"; }

# PLATURUM_VERSION of a tree, read as buildozer reads it (version.regex of buildozer_qml.spec, first match)
platurum_version() {
    python3 -I -c 'import re, sys; print(re.search(r"PLATURUM_VERSION = '"'"'(.*)'"'"'", open(sys.argv[1], encoding="utf-8").read()).group(1))' \
        "$1/electrum/version.py"
}

# the number of the fork's language files of a tree: a release APK carries one compiled catalog per file, as a
# test APK does (build-test-apk.sh)
fork_po_count() { find "$1/contrib/platurum/locale/po" -maxdepth 1 -name '*.po' | wc -l; }

# BR-256 (design whats-new v2 8.3): the number of release notes of version $2 a release built from tree $1 must carry,
# en.txt and one per language file, for a version above WHATSNEW_FLOOR (the last one without "What's new";
# electrum/gui/qml/qenews.py, contrib/platurum/release-notes/check.py and release-tag.sh carry the same number) of a
# tree that has contrib/platurum/release-notes; empty (nothing to count) otherwise: an older tree has no notes at all.
# The completeness of every version up to it is release-tag.sh's (check.py --release, on the tag's commit).
WHATSNEW_FLOOR=1.0.0
release_notes_count() {
    local v f i above=0
    IFS=. read -r -a v <<<"$2"
    IFS=. read -r -a f <<<"$WHATSNEW_FLOOR"
    for i in 0 1 2; do   # (PLATURUM_VERSION is MAJOR.MINOR.PATCH: get_apk_versioncode.py --release refuses any other)
        if (( 10#${v[i]:-0} != 10#${f[i]} )); then (( 10#${v[i]:-0} > 10#${f[i]} )) && above=1; break; fi
    done
    if [ "$above" = 1 ] && [ -d "$1/contrib/platurum/release-notes" ]; then
        echo $(( $(fork_po_count "$1") + 1 ))
    fi
}

# 0 if path $1 is path $2 or inside it (both canonical)
is_within() { case "$1/" in "$2"/*) return 0 ;; esac; return 1; }

# BR-390 (audit A-02): the Qt jars a release packs are this ABI's own. $1 the build log, $2 the clone (canonical), $3
# the ABI. (a) The log names the libs_collections of no other ABI: the spec's shared mask platform/*/ added the jars of
# every ABI in the cache, and the last copy won (make_apk.sh now narrows it to build-$ARCH; this refuses its return).
# (b) Every jar the dist's build.gradle packs (p4a lists the --add-jar names there; a stale jar in src/main/libs that
# it does not list is not packed, and is not read) has the sha256 of the same name in this ABI's collection — the
# result, not the log. The networked container wrote all of these files: they are read only under
# .buildozer_qml/android/platform, through no link (each directory is its own realpath, inside the clone), regular
# files only, names of one path element; nothing is executed, and every text goes out through die. A refusal of a
# correct build means p4a changed its build.gradle form or a non-Qt jar got added: both loud.
check_qt_jars() {
    local log="$1" clone="$2" arch="$3" other pd dist libs coll d names n f g
    other=$(grep -aoE 'build-[A-Za-z0-9_.-]+/build/libs_collections/' "$log" | sed -E 's#/build/libs_collections/$##' \
        | grep -vxF "build-$arch" | sort -u | head -n 5 | tr '\n' ' ' || true)
    [ -z "$other" ] || die "the build log names libs_collections of another ABI: ${other% }"
    pd="$clone/.buildozer_qml/android/platform"
    dist="$pd/build-$arch/dists/wallet"; libs="$dist/src/main/libs"; coll="$pd/build-$arch/build/libs_collections/wallet/jar"
    for d in "$dist" "$libs" "$coll"; do
        [ -d "$d" ] && [ "$(realpath -e -- "$d" 2>/dev/null || true)" = "$d" ] && is_within "$d" "$clone" \
            || die "$d is no directory of the clone reached without a symbolic link"
    done
    [ -f "$dist/build.gradle" ] && [ ! -L "$dist/build.gradle" ] || die "$dist/build.gradle is no regular file"
    names=$(sed -n "s#^[[:space:]]*implementation files('src/main/libs/\(.*\)')[[:space:]]*\$#\1#p" "$dist/build.gradle")
    [ -n "$names" ] || die "$dist/build.gradle packs no jar of src/main/libs"
    while IFS= read -r n; do
        [[ "$n" =~ ^[A-Za-z0-9._-]+\.jar$ ]] || die "$dist/build.gradle packs a jar of an unexpected name: $n"
        f="$libs/$n"; g="$coll/$n"
        [ -f "$f" ] && [ ! -L "$f" ] || die "the packed jar $f is no regular file"
        [ -f "$g" ] && [ ! -L "$g" ] || die "the packed jar $n is not a regular file of this ABI's collection $coll"
        [ "$(sha256sum < "$f")" = "$(sha256sum < "$g")" ] || die "the packed jar $n differs from $coll/$n (sha256)"
    done <<<"$names"
}

# the permissions a bundle of spec $1 must carry, one android.permission.NAME per line, sorted: android.permissions
# without REQUEST_IGNORE_BATTERY_OPTIMIZATIONS (which must occur exactly once), as make_apk.sh's store_permissions
expected_store_permissions() {
    python3 -I -c '
import configparser, sys
c = configparser.ConfigParser(allow_no_value=True, interpolation=None)
c.read(sys.argv[1], encoding="utf-8")
perms = [p.strip() for p in c.get("app", "android.permissions").split(",")]
if any(not p for p in perms) or perms.count(sys.argv[2]) != 1:
    sys.exit("the spec must list %s exactly once" % sys.argv[2])
print("\n".join(sorted(p if "." in p else "android.permission." + p for p in perms if p != sys.argv[2])))
' "$1" "$BATTERY"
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

# ---------- arguments ----------
ARCH=""; REF="platurum"; WITH_DIFF=""; SEED=""; VERIFY_ONLY=""; AAB=0; VARIANT=play
while [ $# -gt 0 ]; do
    case "$1" in
        --variant) [ $# -ge 2 ] || die "--variant needs a value"; VARIANT="$2"; shift 2 ;;
        --aab) AAB=1; shift ;;
        --ref) [ $# -ge 2 ] || die "--ref needs a value"; REF="$2"; shift 2 ;;
        --with-diff) [ $# -ge 2 ] || die "--with-diff needs a tree path"; WITH_DIFF="$2"; shift 2 ;;
        --seed-cache) [ $# -ge 2 ] || die "--seed-cache needs a directory"; SEED="$2"; shift 2 ;;
        --verify-only) [ $# -ge 2 ] || die "--verify-only needs a file"; VERIFY_ONLY="$2"; shift 2 ;;
        -h|--help) sed -n '2,69p' "$0"; exit 0 ;;
        -*) die "unknown option: $1" ;;
        *) [ -z "$ARCH" ] || die "extra argument: $1"; ARCH="$1"; shift ;;
    esac
done
case "$ARCH" in arm64-v8a|x86_64) ;; *) die "ARCH must be arm64-v8a or x86_64, got '$ARCH'" ;; esac
for n in "$IMAGE" "$BUILDER_CONTAINER"; do
    [[ "$n" =~ ^[a-z0-9][a-z0-9._-]*$ ]] || die "PLATURUM_BUILDER_TAG and PLATURUM_BUILDER_CONTAINER must match ^[a-z0-9][a-z0-9._-]*\$, got '$n'"
done
if [ "$AAB" = 1 ]; then MODE=release-unsigned-aab; KIND=aab; KNAME=AAB; CODE_ARG=null; CODE_DESC="--release null"; AAB_SUFFIX=-aab
else MODE=release-unsigned; KIND=apk; KNAME=APK; CODE_ARG=$ARCH; CODE_DESC="--release"; AAB_SUFFIX=""; fi
case "$VARIANT" in play|libre) ;; *) die "--variant must be play or libre, got '$VARIANT'" ;; esac
[ "$AAB" = 0 ] || [ "$VARIANT" = play ] || die "--aab --variant libre: the Google Play bundle is always the play build"
VSUFFIX=""; [ "$VARIANT" = play ] || VSUFFIX="-$VARIANT"

SCRIPT_DIR=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
# the tree this script is in: the clone is made from it; the default areas are next to the main checkout
REPO=$(git -C "$SCRIPT_DIR" rev-parse --show-toplevel)
COMMON_DIR=$(git -C "$SCRIPT_DIR" rev-parse --path-format=absolute --git-common-dir)
MAIN=$(dirname "$COMMON_DIR")
TMPD=""
trap '[ -z "$TMPD" ] || rm -rf -- "$TMPD"' EXIT

# ---------- the checks of one built file (offline, read-only mounts, my uid) ----------
# The aapt sections of an APK at "$A" inside a container (the release APK itself, or a bundle's universal APK)
# shellcheck disable=SC2016  # expanded inside the container
INSPECT='
            echo "### aapt badging"
            # note: aapt prints "application-debuggable" as a bare line, without a colon
            "$BT/aapt" dump badging "$A" | grep -E "^(package|application-label|application-icon-[0-9]+|application|native-code):|^application-debuggable$"
            echo "### aapt permissions"
            "$BT/aapt" dump permissions "$A" | grep -E "^uses-permission(-sdk-23)?:"
            echo "### aapt resources"
            "$BT/aapt" dump resources "$A" > /tmp/res.txt
            { grep -E "^Package Group [0-9]+ id=0x7f " /tmp/res.txt || true; } | sed "s/^/resource_table: /"
            grep -oE "(drawable|mipmap)/(platurum_[a-z_]+|icon|icon_round)" /tmp/res.txt | sort -u
            echo "### dex"
            cd /tmp && mkdir dex && cd dex && unzip -q "$A" "classes*.dex"
            echo "buildconfig_dex $({ grep -l -a "Lapp/platurum/wallet/BuildConfig;" classes*.dex || true; } | wc -l)"
            echo "gms_dex $({ grep -l -a "Lcom/google/android/gms/" classes*.dex || true; } | wc -l)"
            echo "gms_identity_dex $({ grep -l -a "Lcom/google/android/gms/auth/api/identity/" classes*.dex || true; } | wc -l)"
            echo "androidx_dex $({ grep -l -a "Landroidx/" classes*.dex || true; } | wc -l)"
            echo "glue_dex $({ grep -l -a "Lorg/electrum/cloud/DriveAuth;" classes*.dex || true; } | wc -l)"
            echo "### packaged QML (assets/private.tar)"
            cd /tmp && unzip -p "$A" assets/private.tar > private.tar
            echo "classic_qml $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/components/.*\.qml$" || true)"
            echo "classic_plugin_qml $(tar -tf private.tar | grep -cE "^(\./)?electrum/plugins/(trustedcoin|psbt_nostr)/qml/" || true)"
            echo "m3_qml $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/components_m3/.*\.qml$" || true)"
            echo "fork_catalogs $(tar -tf private.tar | grep -cE "^(\./)?electrum/platurum_locale/[a-z]{2}_[A-Z]{2}/LC_MESSAGES/platurum\.mo$" || true)"
            echo "fork_catalog_ru $(tar -tf private.tar | grep -cE "^(\./)?electrum/platurum_locale/ru_RU/LC_MESSAGES/platurum\.mo$" || true)"
            echo "play_python $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/play/" || true)"
            echo "play_init $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/play/__init__\.pyc?$" || true)"
            echo "### harness (BR-458)"
            # the emulator probe and the harness fault marker on the DECOMPRESSED archive (private.tar is gzip: tar
            # reads it by itself; a failing tar stops this container); scan_control: a name every build packs
            # (ELECTRUM_VERSION, in every buildable ref; review round 1 R5)
            tar -xOf private.tar > /tmp/private.raw
            echo "testkit $(tar -tf private.tar | grep -cE "^(\./)?electrum/gui/qml/testkit/" || true)"
            echo "testkit_marker $(grep -a -c PLATURUM-TESTKIT-PROBE /tmp/private.raw || true)"
            echo "fault_markers $(cat /tmp/private.raw /tmp/dex/classes*.dex | grep -a -c PLATURUM-FAULT || true)"
            echo "scan_control $(grep -a -c ELECTRUM_VERSION /tmp/private.raw || true)"
            rm -f /tmp/private.raw
            echo "### packaged release notes"
            tar -tf private.tar | sed -nE "s#^(\./)?electrum/platurum_release_notes/([0-9]+\.[0-9]+\.[0-9]+/[A-Za-z_]+\.txt)\$#release_note \2#p"
            echo "### pyjnius (BR-426)"
            # the lines of the packed jnius.so that carry the marker of the bound-methods patch; none: no
            # libpybundle.so, or no jnius.so in it (no step stops the container: the count is judged outside)
            so=$({ unzip -Z1 "$A" || true; } | { grep -E "^lib/[^/]+/libpybundle\.so$" || true; } | head -n1)
            : > /tmp/jnius.so
            if [ -n "$so" ]; then
                { unzip -p "$A" "$so" | tar -xzOf - _python_bundle/site-packages/jnius/jnius.so > /tmp/jnius.so; } 2>/dev/null || true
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
            libs=$({ unzip -Z1 "$A" || true; } | { grep -E "^lib/[^/]+/(libpython3\.[0-9]+\.so|libcrypto[^/]*\.so)$" || true; })
            py=$({ grep -E "/libpython3\.[0-9]+\.so$" <<<"$libs" || true; })
            v=none
            if [ -n "$py" ] && [ "$(wc -l <<<"$py")" = 1 ]; then
                minor=${py##*/libpython3.}; minor=${minor%.so}
                v=$({ unzip -p "$A" "$py" || true; } | tr -c "0-9." "\n" | { grep -xE "3\.$minor\.[0-9]+" || true; } | sort -u)
                [ -n "$v" ] && [ "$(wc -l <<<"$v")" = 1 ] || v=none
            fi
            echo "cpython $v"
            cr=$({ grep -E "/libcrypto[^/]*\.so$" <<<"$libs" || true; })
            v=none
            if [ -n "$cr" ] && [ "$(wc -l <<<"$cr")" = 1 ]; then
                v=$({ unzip -p "$A" "$cr" || true; } | { grep -a -o -E "OpenSSL [0-9]+\.[0-9]+\.[0-9]+" || true; } | sed "s/^OpenSSL //" | sort -u)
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
'

count() { sed -n "s/^$1 //p" <<<"$VERIFY_OUT"; }

# A verification container reads a file the networked build container wrote, and its tools (aapt, unzip, java) may
# echo that file's bytes on stderr: its stdout is captured into VERIFY_OUT as before, its stderr goes through term to
# this stderr — `VERIFY_OUT=$( { docker run … 2>&1 1>&3 3>&- | term >&2; } 3>&1 )`: fd 3 is the capture, the
# substitution returns only after term ended, and pipefail keeps docker's exit code.

# BR-458 (track emu-harness, plan v1 P10): no release carries the emulator probe or a fault of its harness. Judged FIRST,
# before the signature and the identity: a file that carries either is refused as that, whatever else it is.
check_harness() {
    local v
    for v in testkit testkit_marker fault_markers scan_control; do
        [[ "$(count "$v")" =~ ^[0-9]+$ ]] || die "the verification printed no '$v' line"
    done
    [ "$(count scan_control)" -ge 1 ] || die "scan_control 0: the scan of the packed archive read nothing"
    [ "$(count testkit)" = 0 ] || die "testkit $(count testkit): the emulator probe (electrum/gui/qml/testkit/) is packed in the $KNAME"
    [ "$(count testkit_marker)" = 0 ] || die "testkit_marker $(count testkit_marker): the emulator probe's marker is packed in the $KNAME"
    [ "$(count fault_markers)" = 0 ] || die "fault_markers $(count fault_markers): a fault of the emulator harness is packed in the $KNAME"
    echo "harness: testkit 0, testkit_marker 0, fault_markers 0, scan_control $(count scan_control)"
}

# the content of the aapt sections (VERIFY_OUT): identity, resources, dex, packaged QML and catalogs.
# $1: PLATURUM_VERSION, $2: versionCode, $3: the number of catalogs. Sets VERIFY_PKG, VERIFY_CODE, VERIFY_VERSION.
check_content() {
    local want_version="$1" want_code="$2" want_catalogs="$3" pkg code vname label resname r
    ! grep -q "^application-debuggable$" <<<"$VERIFY_OUT" || die "the $KNAME is debuggable"
    pkg=$(sed -n "s/^package: name='\([^']*\)'.*/\1/p" <<<"$VERIFY_OUT")
    code=$(sed -n "s/^package: name='[^']*' versionCode='\([0-9]*\)'.*/\1/p" <<<"$VERIFY_OUT")
    vname=$(sed -n "s/^package: .* versionName='\([^']*\)'.*/\1/p" <<<"$VERIFY_OUT")
    label=$(sed -n "s/^application-label:'\(.*\)'$/\1/p" <<<"$VERIFY_OUT")
    resname=$(sed -n "s/^resource_table: .* name=\([^ ]*\).*/\1/p" <<<"$VERIFY_OUT")
    [ "$pkg" = "$EXPECT_PACKAGE" ] || die "package is '$pkg', expected '$EXPECT_PACKAGE'"
    [ "$label" = "$EXPECT_LABEL" ] || die "application-label is '$label', expected '$EXPECT_LABEL'"
    [ "$vname" = "$want_version" ] || die "versionName is '$vname', expected '$want_version' (PLATURUM_VERSION)"
    [ "$code" = "$want_code" ] || die "versionCode is '$code', expected '$want_code' (get_apk_versioncode.py $CODE_DESC)"
    [ "$resname" = "$EXPECT_PACKAGE" ] || die "resource table package is '$resname', expected '$EXPECT_PACKAGE'"
    [ "$(count buildconfig_dex)" = 1 ] || die "app/platurum/wallet/BuildConfig in $(count buildconfig_dex) dex files, expected 1"
    for r in platurum_icon_background platurum_icon_foreground platurum_icon_monochrome platurum_notification_icon icon_round; do
        grep -qE "/$r\$" <<<"$VERIFY_OUT" || die "resource $r missing from the $KNAME"
    done
    [ "$(count classic_qml)" = 0 ] || die "classic QML packaged: $(count classic_qml) files"
    [ "$(count classic_plugin_qml)" = 0 ] || die "classic plugin QML packaged: $(count classic_plugin_qml) files"
    [ "$(count m3_qml)" -gt 0 ] || die "no Material 3 QML packaged"
    [ "$(count fork_catalog_ru)" = 1 ] || die "electrum/platurum_locale/ru_RU/LC_MESSAGES/platurum.mo missing from the $KNAME"
    [ "$(count fork_catalogs)" = "$want_catalogs" ] || die "fork catalogs in the $KNAME: $(count fork_catalogs), language files: $want_catalogs"
    # BR-256: the release notes of this version (WANT_NOTES, release_notes_count; empty: nothing to count)
    if [ -n "$WANT_NOTES" ]; then
        local notes
        notes=$(grep -c "^release_note ${want_version//./\\.}/" <<<"$VERIFY_OUT" || true)
        [ "$notes" = "$WANT_NOTES" ] \
            || die "release notes of $want_version in the $KNAME: $notes files, expected $WANT_NOTES (en.txt and one per language file)"
    fi
    check_variant
    # BR-260: the owner declared «advertising ID: No» in Play Console — no build declares Google's advertising-ID permission
    ! grep -qE "^(uses-permission(-sdk-23)?: name='|manifest: <uses-permission(-sdk-23)? android:name=\")com\.google\.android\.gms\.permission\.AD_ID" \
        <<<"$VERIFY_OUT" || die "the $KNAME declares com.google.android.gms.permission.AD_ID (the advertising ID: declared «No» in Play Console)"
    check_bound_methods
    check_toolchain
    VERIFY_PKG="$pkg"; VERIFY_CODE="$code"; VERIFY_VERSION="$vname"
}

# BR-426: the pyjnius of the file is the one its tree's recipe asks for (WANT_BOUND, bound_methods_wanted) — a cache
# that already holds a pyjnius build never reads the recipe, so a patch added there can be missing from the file (and
# a cache built with it lingers into a tree without it). Run last: every other refusal keeps its own message.
check_bound_methods() {
    local bound
    bound=$(count bound_methods)
    [ -n "$bound" ] || die "the verification printed no 'bound_methods' line"
    [[ "$bound" =~ ^[0-9]+$ ]] || die "bound_methods is '$bound': no jnius.so found in the $KNAME's libpybundle.so"
    if [ "$WANT_BOUND" = 1 ]; then
        [ "$bound" -ge 1 ] || die "bound_methods 0: the recipe lists bound-methods.patch, the $KNAME's jnius.so lacks its marker (a stale pyjnius in the build cache)"
    else
        [ "$bound" = 0 ] || die "bound_methods $bound: the $KNAME's jnius.so carries the marker of bound-methods.patch, the recipe does not list it"
    fi
}

# BR-640 (plan v3 D6): the Python and the OpenSSL of the file are its tree's recipes' (WANT_PY, WANT_SSL: a cache that
# already holds a python3 or openssl build of the same minor version never rebuilds it — E6 of track upstream-490),
# compared as exact strings, and no Kotlin type its dex files reference is missing (the rebased p4a keeps AGP's
# kotlin-stdlib out of the file). Run after check_bound_methods.
check_toolchain() {
    local v
    for v in cpython openssl kotlin_missing; do
        [ "$(grep -c "^$v " <<<"$VERIFY_OUT")" = 1 ] || die "the verification printed no single '$v' line"
    done
    [ "$(count cpython)" = "$WANT_PY" ] \
        || die "cpython $(count cpython): the $KNAME's Python is not the python3 recipe's $WANT_PY (a Python of another version in the build cache?)"
    [ "$(count openssl)" = "$WANT_SSL" ] \
        || die "openssl $(count openssl): the $KNAME's OpenSSL is not the openssl recipe's $WANT_SSL (an OpenSSL of another version in the build cache?)"
    [ "$(count kotlin_missing)" = 0 ] \
        || die "kotlin_missing $(count kotlin_missing): the $KNAME's dex files reference Kotlin types no dex defines (kotlin-stdlib kept out of the $KNAME?)"
    echo "toolchain: cpython $WANT_PY, openssl $WANT_SSL, kotlin_missing 0"
}

# BR-640: the version = "…" of recipe $2 (python3, openssl) of tree $1; nothing printed and exit 1 unless exactly one
recipe_version() {
    local f="$1/contrib/android/p4a_recipes/$2/__init__.py" v
    [ -f "$f" ] || return 1
    v=$(sed -nE 's/^[[:space:]]+version = "([^"]*)"[[:space:]]*$/\1/p' "$f")
    [ -n "$v" ] && [ "$(wc -l <<<"$v")" = 1 ] || return 1
    printf '%s\n' "$v"
}

# $1: a tree. 1 when its pyjnius recipe lists bound-methods.patch (BR-426), else 0
bound_methods_wanted() {
    if grep -q "bound-methods.patch" "$1/contrib/android/p4a_recipes/pyjnius/__init__.py" 2>/dev/null; then echo 1; else echo 0; fi
}

# BR-260 (plan v2 D4): the variant ($VARIANT) on the file's dex and packed Python (VERIFY_OUT); a missing line fails both
check_variant() {
    local v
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
}

# $1: the APK; $2: the PLATURUM_VERSION it must carry; $3: the versionCode it must carry; $4: the number of the
# fork's catalogs it must carry (fork_po_count of the tree it is built from). Sets VERIFY_OUT.
verify_apk() {
    local apk="$1" want_version="$2" want_code="$3" want_catalogs="$4" apk_dir apk_name
    apk_dir=$(dirname "$apk"); apk_name=$(basename "$apk")
    docker image inspect "$IMAGE" >/dev/null 2>&1 || die "image $IMAGE not found"
    VERIFY_OUT=$( { docker run --rm --name "platurum-release-verify-$$" --network none \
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
'"$INSPECT"'
        ' verify "$apk_name" 2>&1 1>&3 3>&- | term >&2; } 3>&1 ) || die "verification container failed"
    printf '%s\n' "$VERIFY_OUT" | term
    check_harness
    # unsigned first: a signed file is not the output of a release-unsigned build
    [ "$(count v1_sig_entries)" = 0 ] || die "the APK is signed: $(count v1_sig_entries) v1 signature entries in META-INF"
    [ "$(count sig_block_magic)" = 0 ] || die "the APK is signed: it carries an APK signing block"
    [ "$(count apksigner_rc)" != 0 ] || die "apksigner verifies the APK: it is signed"
    [ "$(count zipalign_rc)" = 0 ] || die "the APK fails zipalign -c -P 16 4 (the signing step refuses it)"
    grep -q "^uses-permission: name='android.permission.$BATTERY'" <<<"$VERIFY_OUT" \
        || die "permission $BATTERY missing from the APK"
    check_content "$want_version" "$want_code" "$want_catalogs"
}

# the bundletool image on top of the current builder image, built from Dockerfile.bundletool when absent ($1 = build:
# may build; anything else: refuse when absent). Sets BUNDLETOOL_IMAGE.
ensure_bundletool_image() {
    local may_build="$1" base id12 df tmp_tag id bl il
    base=$(docker image inspect -f '{{.Id}}' "$IMAGE" 2>/dev/null) || die "image $IMAGE not found"
    id12=${base#sha256:}; id12=${id12:0:12}
    BUNDLETOOL_IMAGE="$BUNDLETOOL_REPO:$BUNDLETOOL_VERSION-$id12"
    if ! docker image inspect "$BUNDLETOOL_IMAGE" >/dev/null 2>&1; then
        [ "$may_build" = build ] || die "no bundletool image $BUNDLETOOL_IMAGE: a build with --aab makes it"
        df="$SCRIPT_DIR/Dockerfile.bundletool"
        [ -f "$df" ] && [ ! -L "$df" ] || die "$df is not a regular file"
        # a parser directive (# syntax=…) would make BuildKit fetch a frontend from a registry
        if head -n 1 -- "$df" | grep -qE '^[[:space:]]*#[[:space:]]*[A-Za-z]+[[:space:]]*='; then
            die "$df starts with a parser directive"
        fi
        mkdir -m 700 "$TMPD/btctx"   # an EMPTY build context
        tmp_tag="$BUNDLETOOL_BASE_REPO:$id12"
        docker tag "$base" "$tmp_tag" >/dev/null || die "could not tag $base as $tmp_tag"
        [ "$(docker image inspect -f '{{.Id}}' "$tmp_tag" 2>/dev/null || true)" = "$base" ] || die "$tmp_tag does not resolve to $base"
        echo "building the bundletool image from $base (network: the bundletool $BUNDLETOOL_VERSION release asset only)"
        rc=0
        docker build --progress=plain --iidfile "$TMPD/btiid" --build-arg "BASE=$tmp_tag" --build-arg "BASE_ID=$base" \
            --file "$df" "$TMPD/btctx" > "$TMPD/btbuild.log" 2>&1 || rc=$?
        term < "$TMPD/btbuild.log"
        docker rmi "$tmp_tag" >/dev/null 2>&1 || die "could not remove the temporary tag $tmp_tag"
        [ "$rc" = 0 ] || die "the bundletool image build failed"
        id=$(tr -d ' \n\r\t' < "$TMPD/btiid" 2>/dev/null || true)
        [[ "$id" =~ ^sha256:[0-9a-f]{64}$ ]] || die "the bundletool image build wrote no image ID"
        bl=$(docker image inspect -f '{{json .RootFS.Layers}}' "$base")
        il=$(docker image inspect -f '{{json .RootFS.Layers}}' "$id")
        [ -n "$bl" ] && [ "${il#"${bl%]},"}" != "$il" ] || die "the layers of $id do not start with those of $base"
        docker tag "$id" "$BUNDLETOOL_IMAGE" >/dev/null || die "could not tag $id"
    fi
    [ "$(docker image inspect -f '{{index .Config.Labels "platurum.bundletool.sha256"}}' "$BUNDLETOOL_IMAGE" 2>/dev/null || true)" = "$BUNDLETOOL_SHA256" ] \
        || die "$BUNDLETOOL_IMAGE does not carry bundletool $BUNDLETOOL_SHA256"
    [ "$(docker image inspect -f '{{index .Config.Labels "platurum.bundletool.base"}}' "$BUNDLETOOL_IMAGE" 2>/dev/null || true)" = "$base" ] \
        || die "$BUNDLETOOL_IMAGE is not built on $IMAGE ($base)"
}

# $1: the bundle; $2: PLATURUM_VERSION; $3: versionCode (--release null); $4: the number of catalogs; $5: the expected
# permissions (expected_store_permissions). Sets VERIFY_OUT.
verify_aab() {
    local aab="$1" want_version="$2" want_code="$3" want_catalogs="$4" want_perms="$5" aab_dir aab_name man got
    aab_dir=$(dirname "$aab"); aab_name=$(basename "$aab")
    VERIFY_OUT=$( { docker run --rm --name "platurum-release-verify-$$" --network none --read-only --tmpfs /tmp:exec,size=2g \
        -e HOME=/tmp --user "$(id -u):$(id -g)" -v "$aab_dir:/aab:ro" \
        --entrypoint /bin/bash "$BUNDLETOOL_IMAGE" -c '
            set -euo pipefail
            BT='"$BUILD_TOOLS"'
            J='"$BUNDLETOOL_JAR"'
            got=$(sha256sum "$J" | cut -c1-64)
            echo "bundletool-jar-sha256 $got"
            [ "$got" = "$2" ] || exit 3
            btl() { java -XX:-CreateCoredumpOnCrash -jar "$J" "$@"; }
            A="/aab/$1"
            echo "### bundle"
            unzip -Z1 "$A" > /tmp/entries
            echo "bundle_sig_entries $(grep -cE "^META-INF/.*\.(SF|RSA|DSA|EC)$" /tmp/entries || true)"
            echo "bundle_abis $(grep -oE "^base/lib/[^/]+/" /tmp/entries | sort -u | sed -E "s#^base/lib/##; s#/\$##" | tr "\n" " ")"
            set +e
            btl validate --bundle "$A" > /tmp/validate.out 2>&1
            echo "validate_rc $?"
            set -e
            echo "### bundle manifest"
            btl dump manifest --bundle "$A" > /tmp/manifest.xml
            grep -E "^ *<(manifest|uses-sdk|uses-permission|uses-permission-sdk-23|application)( |>)" /tmp/manifest.xml | sed "s/^ */manifest: /"
            btl build-apks --aapt2 "$BT/aapt2" --bundle "$A" --output /tmp/u.apks --mode=universal > /tmp/build-apks.out 2>&1
            cd /tmp && unzip -q u.apks universal.apk
            A=/tmp/universal.apk
'"$INSPECT"'
        ' verify "$aab_name" "$BUNDLETOOL_SHA256" 2>&1 1>&3 3>&- | term >&2; } 3>&1 ) || die "verification container failed"
    printf '%s\n' "$VERIFY_OUT" | term
    [ "$(grep -c '^bundletool-jar-sha256 ' <<<"$VERIFY_OUT")" = 1 ] && [ "$(count bundletool-jar-sha256)" = "$BUNDLETOOL_SHA256" ] \
        || die "the bundletool jar is not $BUNDLETOOL_SHA256"
    check_harness
    [ "$(count bundle_sig_entries)" = 0 ] || die "the bundle is signed: $(count bundle_sig_entries) signature entries in META-INF"
    [ "$(count validate_rc)" = 0 ] || die "bundletool validate refused the bundle"
    [ "$(count bundle_abis)" = "$ARCH " ] || die "the bundle's native code is for '$(count bundle_abis)', expected '$ARCH' only"
    man=$(sed -n 's/^manifest: //p' <<<"$VERIFY_OUT")
    [ "$(grep -c '^<manifest ' <<<"$man")" = 1 ] || die "the bundle's manifest has no single <manifest> element"
    grep -q "^<manifest .*package=\"${EXPECT_PACKAGE//./\\.}\"" <<<"$man" || die "the bundle's manifest is not package $EXPECT_PACKAGE"
    grep -q "^<manifest .*android:versionCode=\"$want_code\"" <<<"$man" \
        || die "the bundle's manifest versionCode is not $want_code (get_apk_versioncode.py --release null)"
    grep -q "^<manifest .*android:versionName=\"${want_version//./\\.}\"" <<<"$man" || die "the bundle's manifest versionName is not $want_version"
    grep -q "^<uses-sdk .*android:targetSdkVersion=\"$EXPECT_TARGET_SDK\"" <<<"$man" || die "the bundle's targetSdkVersion is not $EXPECT_TARGET_SDK"
    ! grep -q 'android:debuggable="true"' <<<"$man" || die "the bundle is debuggable"
    # BR-393 (audit A-05): no data of the app leaves the phone — no backup, and the rules that also stop the transfer
    # to a new phone (contrib/android/p4a_hook.py writes both)
    [ "$(grep -c '^<application[ >]' <<<"$man")" = 1 ] || die "the bundle's manifest has no single <application> element"
    grep -q '^<application .*android:allowBackup="false"' <<<"$man" || die "the bundle's <application> does not say android:allowBackup=\"false\""
    grep -q '^<application .*android:dataExtractionRules="@xml/platurum_data_extraction_rules"' <<<"$man" \
        || die "the bundle's <application> has no android:dataExtractionRules=\"@xml/platurum_data_extraction_rules\""
    # the permissions, twice: the bundle's manifest (what Play reads) and aapt on the universal APK
    got=$(sed -nE 's/^<uses-permission(-sdk-23)? .*android:name="([^"]+)".*/\2/p' <<<"$man" | sort)
    [ "$got" = "$want_perms" ] || die "the bundle's manifest permissions differ from the spec's without $BATTERY: $(tr '\n' ' ' <<<"$got")"
    got=$(sed -nE "s/^uses-permission(-sdk-23)?: name='([^']+)'.*/\\2/p" <<<"$VERIFY_OUT" | sort)
    [ "$got" = "$want_perms" ] || die "the universal APK's permissions differ from the spec's without $BATTERY: $(tr '\n' ' ' <<<"$got")"
    check_content "$want_version" "$want_code" "$want_catalogs"
}

if [ -n "$VERIFY_ONLY" ]; then
    step "verify $VERIFY_ONLY"
    command -v docker >/dev/null || die "docker not found"
    VERIFY_ONLY=$(readlink -e "$VERIFY_ONLY") || die "--verify-only file does not exist"
    V=$(platurum_version "$REPO") || die "could not read PLATURUM_VERSION of $REPO"
    # -B: no electrum/__pycache__ in this tree; -I: no script directory or PYTHON* environment
    WANT_CODE=$(python3 -I -B "$REPO/contrib/android/get_apk_versioncode.py" --release "$CODE_ARG") || die "no release versionCode"
    WANT_CATALOGS=$(fork_po_count "$REPO")
    WANT_BOUND=$(bound_methods_wanted "$REPO")
    WANT_PY=$(recipe_version "$REPO" python3) || die "no single version line in the python3 recipe of the tree"
    WANT_SSL=$(recipe_version "$REPO" openssl) || die "no single version line in the openssl recipe of the tree"
    WANT_NOTES=$(release_notes_count "$REPO" "$V")
    if [ "$AAB" = 1 ]; then
        WANT_PERMS=$(expected_store_permissions "$REPO/contrib/android/buildozer_qml.spec") || die "no permission list of the spec"
        ensure_bundletool_image refuse
        verify_aab "$VERIFY_ONLY" "$V" "$WANT_CODE" "$WANT_CATALOGS" "$WANT_PERMS"
    else
        verify_apk "$VERIFY_ONLY" "$V" "$WANT_CODE" "$WANT_CATALOGS"
    fi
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
# The clone is only ever one this script made: the marker next to it (in the area, outside every container's mount:
# build.sh mounts the clone and its .gradle, a verification only the directory of the file it checks) holds the
# clone's resolved path. An existing $CLONE without that marker naming it — another repository, a data directory, a
# wrong PLATURUM_RELEASE_BUILD_DIR — is refused here, before anything is created or removed; an empty directory (one
# this uid can list and search) is taken (and marked under the lock below). The refusal offers the marking command
# only for a directory that looks like a release clone. Bash only: the tools are checked after this step.
MARKER="$CLONE.release-clone"
dir_is_empty() {
    local e
    for e in "$1"/* "$1"/.[!.]* "$1"/..?*; do
        if [ -e "$e" ] || [ -L "$e" ]; then return 1; fi
    done
    return 0
}
# sets CLONE_STATE: marked (made by this script), new (absent) or empty (an empty directory); refuses anything else
release_clone_state() {
    local qc qm
    if [ -e "$MARKER" ] || [ -L "$MARKER" ]; then
        [ -f "$MARKER" ] && [ ! -L "$MARKER" ] || die "$MARKER is not a regular file: nothing is removed"
    fi
    if [ ! -e "$CLONE" ] && [ ! -L "$CLONE" ]; then
        CLONE_STATE=new
    elif [ -f "$MARKER" ] && [ "$(< "$MARKER")" = "$CLONE" ]; then
        CLONE_STATE=marked
        return 0
    elif [ -d "$CLONE" ] && [ ! -L "$CLONE" ] && [ -r "$CLONE" ] && [ -x "$CLONE" ] && dir_is_empty "$CLONE"; then
        # readable and searchable first: the globs of an unlistable directory match nothing, its entries do not stat
        CLONE_STATE=empty
    elif [ -d "$CLONE/.buildozer_qml" ] && [ -f "$CLONE/contrib/android/build.sh" ]; then
        # it looks like a release clone (a build cache and the build script; stat only, nothing read): the command that
        # marks one made before the marker existed
        printf -v qc '%q' "$CLONE"; printf -v qm '%q' "$MARKER"
        die "$CLONE exists and is not a release clone made by this script (no marker $MARKER naming it): nothing is removed. Check PLATURUM_RELEASE_BUILD_DIR; it looks like a release clone (.buildozer_qml/ and contrib/android/build.sh): if it is one made before the marker existed, mark it once with: printf '%s\n' $qc > $qm"
    else
        die "$CLONE exists and is not a release clone made by this script (no marker $MARKER naming it): nothing is removed. It does not look like a release clone either (no .buildozer_qml/ and contrib/android/build.sh): check PLATURUM_RELEASE_BUILD_DIR"
    fi
    # this script removes $CLONE.git-new: never one next to a clone it has not made
    [ ! -e "$CLONE.git-new" ] && [ ! -L "$CLONE.git-new" ] \
        || die "$CLONE.git-new exists next to a clone this script has not made: nothing is removed"
}
release_clone_state
OUT_DIR=$(realpath -m "$REL_AREA/out")
LOCK="${PLATURUM_LOCK:-/tmp/electrum-material3-exclusive.lock}"

step "check inputs"
command -v docker >/dev/null || die "docker not found"
command -v flock >/dev/null || die "flock not found"
TMPD=$(mktemp -d)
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
LOG="$OUT_DIR/build-$STAMP-$ARCH${AAB_SUFFIX}.log"
echo "build-release-apk: repo=$REPO ref=$REF commit=$COMMIT arch=$ARCH kind=$KIND variant=$VARIANT with-diff=${WITH_DIFF:-none} clone=$CLONE"

# ---------- lock: the build, the cache copy and the clone are heavy ----------
step "take lock $LOCK"
exec 9>>"$LOCK"
if [ -n "${PLATURUM_LOCK_WAIT:-}" ]; then
    flock -w "$PLATURUM_LOCK_WAIT" 9 || die "lock $LOCK busy for ${PLATURUM_LOCK_WAIT}s"
else
    flock -n 9 || { echo "lock $LOCK busy, waiting..."; flock 9; }
fi

# ---------- clone: a new .git before every build, the work tree cleaned first ----------
step "prepare clone $CLONE"
# a builder container outlives its docker CLI (Ctrl-C) and the lock: none may exist while the clone is prepared
names=$(docker ps -a --format '{{.Names}}') || die "docker ps failed"
! grep -qxF -- "$BUILDER_CONTAINER" <<<"$names" \
    || die "a container $BUILDER_CONTAINER exists (running or exited): wait until it stopped, then docker rm $BUILDER_CONTAINER"
# again under the lock (the area may have changed while this run waited), then made and marked before any removal
release_clone_state
[ "$CLONE_STATE" != new ] || mkdir -p "$CLONE"
[ -d "$CLONE" ] && [ ! -L "$CLONE" ] || die "$CLONE is not a directory"
[ "$(stat -c %u "$CLONE")" = "$(id -u)" ] || die "$CLONE is not owned by uid $(id -u)"
if [ "$CLONE_STATE" != marked ]; then
    printf '%s\n' "$CLONE" > "$MARKER" || die "could not write $MARKER"
fi
# the old .git is the container's: never read by git here, removed (a link as a link); first, it is not a git dir of
# this repository reached by another road (a bind mount, a link)
if [ -e "$CLONE/.git" ] || [ -L "$CLONE/.git" ]; then
    for g in "$COMMON_DIR" "$COMMON_DIR"/worktrees/*; do
        [ -e "$g" ] || continue
        [ ! "$CLONE/.git" -ef "$g" ] || die "$CLONE/.git is the git directory $g of this repository; nothing is removed"
    done
fi
rm -rf -- "$CLONE/.git" || die "could not remove $CLONE/.git: remove it by hand"
[ ! -e "$CLONE/.git" ] && [ ! -L "$CLONE/.git" ] || die "could not remove $CLONE/.git: remove it by hand"
rm -rf -- "$CLONE.git-new" || die "could not remove $CLONE.git-new: remove it by hand"
# --no-hardlinks: the build container mounts the clone read-write; a shared inode would let it change this
# repository's objects
git "${GITQ[@]}" clone --quiet --no-hardlinks --no-checkout "$REPO" "$CLONE.git-new"
mv -T -- "$CLONE.git-new/.git" "$CLONE/.git"
rmdir -- "$CLONE.git-new"
[ -z "$(find "$CLONE/.git" -type f -links +1 -print -quit)" ] || die "$CLONE/.git shares files (hard links) with another tree"
G=(git "${GITQ[@]}" -C "$CLONE")
# with no index yet, every file of the work tree is untracked: clean removes all of them but the buildozer cache
# (stale submodule trees, planted .gitattributes, nested repositories, dist/), then the commit is checked out whole
"${G[@]}" clean -ffdxq -e /.buildozer_qml
# build.sh mounts .buildozer/.gradle (= .buildozer_qml/.gradle) and docker resolves a mount source on this host: a link
# there would hand any directory of the host to the networked container (checked here, and again after any seeding)
check_cache_links() {
    local p
    for p in "$CLONE/.buildozer_qml" "$CLONE/.buildozer_qml/.gradle"; do
        [ ! -L "$p" ] || die "$p is a symbolic link: remove it by hand"
        if [ -e "$p" ]; then
            is_within "$(realpath -e -- "$p")" "$CLONE" || die "$p resolves outside $CLONE"
        fi
    done
}
check_cache_links
"${G[@]}" fetch --quiet --no-recurse-submodules "$REPO" "$COMMIT"
"${G[@]}" checkout --quiet --force --detach "$COMMIT"
"${G[@]}" reset --quiet --hard "$COMMIT"
[ "$("${G[@]}" rev-parse HEAD)" = "$COMMIT" ] || die "clone HEAD is not $COMMIT"
[ -z "$("${G[@]}" status --porcelain --ignore-submodules=all)" ] || die "clone is not clean after reset"
[ ! -e "$CLONE/dist" ] || die "dist/ survived the clean"

if [ -n "$WITH_DIFF" ]; then
    step "apply uncommitted changes of $WITH_DIFF"
    WT_HEAD=$(git -C "$WITH_DIFF" rev-parse HEAD)
    [ "$WT_HEAD" = "$COMMIT" ] || echo "WARNING: tree HEAD $WT_HEAD != $COMMIT; applying its diff anyway"
    PATCH="$TMPD/with-diff.patch"
    git -C "$WITH_DIFF" diff --binary HEAD -- . ':(exclude).claude' ':(exclude).track' > "$PATCH"
    if [ -s "$PATCH" ]; then
        "${G[@]}" apply --whitespace=nowarn "$PATCH" || die "the tree's diff does not apply on $COMMIT"
    fi
    echo "applied tracked changes:"; "${G[@]}" diff --stat | tail -n 1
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
if [ -n "${PLATURUM_BUILDER_TAG:-}${PLATURUM_BUILDER_CONTAINER:-}" ]; then
    grep -q 'PLATURUM_BUILDER_TAG' "$CLONE/contrib/android/build.sh" \
        || die "PLATURUM_BUILDER_TAG/PLATURUM_BUILDER_CONTAINER are set, but build.sh in the build tree does not read them: it would build under the shared names"
fi
TC_TREE=$(toolchain_lines "$REPO" 2>&1) || die "cannot read the toolchain of $REPO: $TC_TREE"
TC_CLONE=$(toolchain_lines "$CLONE" 2>&1) || die "cannot read the toolchain of the build tree: $TC_CLONE"
if [ "$TC_TREE" != "$TC_CLONE" ]; then
    TC_DIFF=$(diff <(echo "$TC_TREE") <(echo "$TC_CLONE") | sed -n 's/^> \([^ ]*\) .*/\1/p' | sort -u | tr '\n' ' ' || true)
    die "the build tree's toolchain differs from this tree's (${TC_DIFF% }): a ref with another builder image or another Python/OpenSSL is not built here (BR-640)"
fi
V=$(platurum_version "$CLONE") || die "could not read PLATURUM_VERSION of the clone"
WANT_CODE=$(python3 -I -B "$CLONE/contrib/android/get_apk_versioncode.py" --release "$CODE_ARG") || die "no release versionCode for $V"
WANT_CATALOGS=$(fork_po_count "$CLONE")
WANT_BOUND=$(bound_methods_wanted "$CLONE")
WANT_PY=$(recipe_version "$CLONE" python3) || die "no single version line in the python3 recipe of the tree"
WANT_SSL=$(recipe_version "$CLONE" openssl) || die "no single version line in the openssl recipe of the tree"
WANT_NOTES=$(release_notes_count "$CLONE" "$V")
WANT_PERMS=""
if [ "$AAB" = 1 ]; then
    # read before the build container runs (it writes the clone)
    WANT_PERMS=$(expected_store_permissions "$CLONE/contrib/android/buildozer_qml.spec") || die "no permission list of the spec"
fi
echo "PLATURUM_VERSION $V, versionCode $WANT_CODE, language files $WANT_CATALOGS"

if [ ! -d "$CLONE/.buildozer_qml" ] && [ ! -L "$CLONE/.buildozer_qml" ]; then
    if [ -n "$SEED" ]; then
        step "seed buildozer cache from $SEED (plain copy, read only)"
        rm -rf -- "$CLONE/.buildozer_qml.partial"
        cp -a --reflink=never "$SEED" "$CLONE/.buildozer_qml.partial"
        mv -T -- "$CLONE/.buildozer_qml.partial" "$CLONE/.buildozer_qml"
    else
        echo "NOTE: no buildozer cache in the clone; a first build from scratch takes hours (see --seed-cache)"
    fi
fi
check_cache_links
# ---------- build ----------
step "build ./contrib/android/build.sh qml $ARCH $MODE (log: $LOG)"
T0=$(date +%s)
# setsid: no controlling tty, so build.sh does not add "docker run -it"; `|| BUILD_RC=$?`, not set +e: the ERR trap
# would otherwise end the script on the build's exit code before the log's tail is shown
BUILD_RC=0
( cd "$CLONE" && env -u ELECBUILD_COMMIT -u ELECBUILD_NOCACHE PLATURUM_VARIANT="$VARIANT" setsid --wait ./contrib/android/build.sh qml "$ARCH" "$MODE" ) < /dev/null > "$LOG" 2>&1 \
    || BUILD_RC=$?
T1=$(date +%s)
BUILD_SECS=$((T1 - T0))
echo "build exit code: $BUILD_RC, ${BUILD_SECS}s"
[ "$BUILD_RC" = 0 ] || { tail -n 40 "$LOG" | term >&2; die "build.sh exited $BUILD_RC (log: $LOG)"; }
bad_owner=$(find "$CLONE" -xdev ! -user "$(id -u)" -print -quit)
[ -z "$bad_owner" ] || die "build left files not owned by uid $(id -u), e.g. $bad_owner"
if [ -d "$TEST_SRC/.buildozer_qml" ]; then
    touched=$(find "$TEST_SRC/.buildozer_qml" -maxdepth 5 -newermt "@$T0" -print -quit)
    [ -z "$touched" ] || die "the test build cache changed during this build: $touched"
fi

step "check the p4a arguments in the build log (BR-640)"
check_p4a_args "$LOG"

step "check the Qt jars came from this ABI's wallet dist"
grep -q -- "build-$ARCH/build/libs_collections/wallet/jar/Qt6Android.jar" "$LOG" \
    || die "no --add-jar of build-$ARCH/build/libs_collections/wallet/jar/Qt6Android.jar in the build log"
! grep -q -- "libs_collections/Electrum/jar" "$LOG" || die "the build log names jars of the Electrum dist"
check_qt_jars "$LOG" "$CLONE" "$ARCH"

step "locate $KNAME"
FILE_NAME="Platurum-$V-$ARCH-release-unsigned$VSUFFIX.$KIND"
FILE="$CLONE/dist/$FILE_NAME"
# find -P: a link (dist/ itself or the file) is never followed and is not a regular file
mapfile -t ALL_FILES < <(find "$CLONE/dist" -maxdepth 1 -type f -name "*.$KIND")
[ "${#ALL_FILES[@]}" = 1 ] && [ "${ALL_FILES[0]}" = "$FILE" ] || die "expected only $FILE_NAME in $CLONE/dist, found: ${ALL_FILES[*]}"
[ -n "$(find "$FILE" -newermt "@$T0")" ] || die "$FILE is older than the build start"

step "verify $KNAME in $IMAGE"
if [ "$AAB" = 1 ]; then
    ensure_bundletool_image build
    verify_aab "$FILE" "$V" "$WANT_CODE" "$WANT_CATALOGS" "$WANT_PERMS"
else
    verify_apk "$FILE" "$V" "$WANT_CODE" "$WANT_CATALOGS"
fi

# ---------- store ----------
step "store $KNAME in $OUT_DIR"
# the commit resolved above, never read back from the clone the container wrote
SHORT=${COMMIT:0:9}
DIRTY=""; [ -z "$WITH_DIFF" ] || DIRTY="-wd"
DEST_DIR="$OUT_DIR/$STAMP-$SHORT$DIRTY"
[ ! -e "$DEST_DIR" ] || die "$DEST_DIR already exists"
mkdir "$DEST_DIR"
DEST="$DEST_DIR/$FILE_NAME"
cp "$FILE" "$DEST"
SIZE=$(stat -c %s "$DEST")
SHA=$(sha256sum "$DEST" | cut -d' ' -f1)
if [ "$AAB" = 1 ]; then RECORD="${DEST%.aab}-aab.txt"; else RECORD="${DEST%.apk}.txt"; fi
{
    echo "$KIND: $DEST"
    echo "ref: $REF  commit: $COMMIT  with-diff: ${WITH_DIFF:-none}  arch: $ARCH  mode: $MODE"
    echo "build seconds: $BUILD_SECS  build exit: $BUILD_RC  log: $LOG"
    echo "size bytes: $SIZE  sha256: $SHA"
    echo "package: $VERIFY_PKG  versionName: $VERIFY_VERSION  versionCode: $VERIFY_CODE"
    echo "--- verification output"
    printf '%s\n' "$VERIFY_OUT"
} > "$RECORD"

STEP="done"
echo "build-release-apk: OK"
echo "$KIND: $DEST"
echo "size: $SIZE bytes, build: ${BUILD_SECS}s, package: $VERIFY_PKG, version: $VERIFY_VERSION ($VERIFY_CODE), unsigned"
