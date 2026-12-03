#!/bin/bash

set -e

CONTRIB_ANDROID="$(dirname "$(readlink -e "$0")")"
CONTRIB="$CONTRIB_ANDROID"/..
PROJECT_ROOT="$CONTRIB"/..
PACKAGES="$PROJECT_ROOT"/packages/

. "$CONTRIB"/build_tools_util.sh

git -C "$PROJECT_ROOT" rev-parse 2>/dev/null || fail "Building outside a git clone is not supported."


# arguments have been checked in build.sh
export ELEC_APK_GUI=$1

if [ ! -d "$PACKAGES" ]; then
    "$CONTRIB"/make_packages.sh || fail "make_packages failed"
fi

# update locale
info "preparing electrum-locale."
(
    "$CONTRIB/locale/build_cleanlocale.sh"
    # we want the binary to have only compiled (.mo) locale files; not source (.po) files
    rm -r "$PROJECT_ROOT/electrum/locale/locale"/*/electrum.po
)

# Platurum: the fork's own catalog (contrib/platurum/locale/po/*.po), looked up before Electrum's: refuse the build
# if a translation breaks its placeholders (i18n_tool.py --strict, the app's own format rule), check every file with
# GNU msgfmt as a second parser, then compile to electrum/platurum_locale/<lang>/LC_MESSAGES/platurum.mo
info "preparing the fork's catalog."
for po in "$CONTRIB"/platurum/locale/po/*.po; do
    msgfmt -c -o /dev/null "$po" || fail "msgfmt -c refused $po"
done
python3 "$CONTRIB/platurum/locale/i18n_tool.py" --root "$PROJECT_ROOT" compile --strict \
    || fail "the fork's catalog did not compile"
[ -f "$PROJECT_ROOT/electrum/platurum_locale/ru_RU/LC_MESSAGES/platurum.mo" ] || fail "the fork's ru_RU catalog is missing"

# Platurum (BR-256): the release notes of every version ("What's new", electrum/gui/qml/qenews.py): contrib does not reach
# the APK, so the notes are checked (the format, contrib/platurum/release-notes/check.py) and copied to
# electrum/platurum_release_notes/<version>/<lang>.txt (not kept in git, as electrum/platurum_locale)
info "preparing the release notes."
python3 "$CONTRIB/platurum/release-notes/check.py" --root "$PROJECT_ROOT" || fail "the release notes are not in their format"
rm -rf "$PROJECT_ROOT/electrum/platurum_release_notes"
mkdir -p "$PROJECT_ROOT/electrum/platurum_release_notes"
for d in "$CONTRIB"/platurum/release-notes/*/; do
    v=$(basename "$d")
    mkdir -p "$PROJECT_ROOT/electrum/platurum_release_notes/$v"
    cp "$d"*.txt "$PROJECT_ROOT/electrum/platurum_release_notes/$v/"
done

# Platurum (BR-260, track cloud-play, plan v2 D3, edit E14): the build variant, PLATURUM_VARIANT (build.sh passes it; a run of this script
# without build.sh — F-Droid's recipe — sets it itself). play: the build for Google Play and the website, with the cloud place of
# electrum/gui/qml/play/ — its Python packed, its java/ compiled in, its one gradle dependency, AndroidX on. libre: none of it — the
# directory added to source.exclude_dirs (F-Droid's recipe removes it; it may be absent). Anything else, unset included: no build.
# buildozer takes each APP_<KEY> in place of the spec's key (a list split at commas). VARIANT_SUFFIX goes into the release file names.
PLAY_DIR=electrum/gui/qml/play
VARIANT_SUFFIX=""
# $1 spec, $2 key: the spec's list as buildozer reads it, comma-joined, empty elements dropped
spec_list() {
    python3 -I -c '
import configparser, sys
c = configparser.ConfigParser(allow_no_value=True, interpolation=None)
c.read(sys.argv[1], encoding="utf-8")
items = [x.strip() for x in c.get("app", sys.argv[2]).replace("\n", ",").split(",")]
items = [x for x in items if x]
if not items:
    sys.exit("spec_list: %s is empty" % sys.argv[2])
print(",".join(items))
' "$1" "$2"
}
# $1: the build type (release-unsigned-aab is the Google Play bundle: play only)
variant_env() {
    local spec="$CONTRIB_ANDROID/buildozer_$ELEC_APK_GUI.spec" dep list
    case "${PLATURUM_VARIANT:-}" in
        play)
            [ -f "$PROJECT_ROOT/$PLAY_DIR/__init__.py" ] && [ -d "$PROJECT_ROOT/$PLAY_DIR/java" ] \
                && [ -f "$PROJECT_ROOT/$PLAY_DIR/gradle.dependencies" ] \
                || fail "PLATURUM_VARIANT=play: $PLAY_DIR is missing or incomplete (__init__.py, java/, gradle.dependencies)"
            dep=$(< "$PROJECT_ROOT/$PLAY_DIR/gradle.dependencies")
            [[ "$dep" =~ ^[a-z0-9.]+:[a-z0-9.-]+:[0-9][0-9.]*$ ]] \
                || fail "PLATURUM_VARIANT=play: $PLAY_DIR/gradle.dependencies must hold exactly one group:artifact:version line"
            list=$(spec_list "$spec" android.add_src) || fail "no android.add_src in $spec"
            export APP_ANDROID_GRADLE_DEPENDENCIES="$dep"
            export APP_ANDROID_ENABLE_ANDROIDX=True
            export APP_ANDROID_ADD_SRC="$list,$PLAY_DIR/java/"
            VARIANT_SUFFIX=""
            ;;
        libre)
            [ "$1" != release-unsigned-aab ] || fail "PLATURUM_VARIANT=libre: the Google Play bundle is always the play build"
            list=$(spec_list "$spec" source.exclude_dirs) || fail "no source.exclude_dirs in $spec"
            export APP_SOURCE_EXCLUDE_DIRS="$list,$PLAY_DIR"
            VARIANT_SUFFIX=-libre
            ;;
        *)
            fail "PLATURUM_VARIANT must be play or libre, got '${PLATURUM_VARIANT:-}'"
            ;;
    esac
    info "variant ${PLATURUM_VARIANT}"
}
variant_env "$3"

pushd "$CONTRIB_ANDROID"

info "apk building phase starts."

# Uncomment and change below to set a custom android package id,
# e.g. to allow simultaneous mainnet and testnet installs of the apk.
# defaults:
#
#   export APP_PACKAGE_NAME=Electrum
#   export APP_PACKAGE_DOMAIN=org.electrum
#
# FIXME: changing "APP_PACKAGE_NAME" seems to require a clean rebuild of ".buildozer/".
#        However, even with a clean build, the build appears to break in the final stages (~4.7.0).
#        To avoid these issues; only change "APP_PACKAGE_DOMAIN" instead.
#
# Platurum (BR-20): why, and how release builds change "APP_PACKAGE_NAME" anyway. buildozer uses package.name as
# the p4a dist name, and p4a keys build/{libs_collections,python-installs,javaclasses,aidl,aars}/<dist> and
# dists/<dist> by it. Qt installs itself into libs_collections/<dist> only when it is (re)built, so a new name on a
# warm cache got no Qt jars, plugins or QML; and android.add_jars of the spec named libs_collections/Electrum, so
# a clean build added no Qt jars either. The spec now says %(package.name)s, and seed_release_dist below copies
# those directories once from the Electrum dist of the cache (a copy: Qt's files keep absolute .../Electrum paths).
#
# So, in particular, to build testnet APKs, simply uncomment one of the following at a time (per-build):
#
# Testnet3
#export APP_PACKAGE_DOMAIN=org.electrum.testnet
#
# Testnet4
#export APP_PACKAGE_DOMAIN=org.electrum.testnet4

# Platurum: the test package id app.platurum.test.electrum (domain only, see the FIXME above), so that the app
# installs next to Electrum and next to other test builds, with its own data. Never a domain of the form
# org.electrum.<chain>: simple_config.py would switch the network for it.
export APP_PACKAGE_DOMAIN=app.platurum.test
# Platurum (BR-226): a test build installs next to the release; its launcher label says so with the word FIRST (launchers
# cut a label after ~10 characters: "Platurum Te..." would hide it). buildozer's own override of the spec's title: the
# p4a --name, i.e. the app_name of strings.xml (the label of the app and of its activity, the launcher's) and the name
# of p4a's ant project. No notification shows it: p4a's own service template would, but the spec declares no p4a
# services (p4a_hook.py declares the app's), and the app's notifications write "Platurum" themselves
# (PaymentHoldService.java, qeapp.py). A release build unsets it below and keeps the spec's "Platurum".
export APP_TITLE="Test Platurum"

# Platurum (BR-20): a release build is the app itself, package id app.platurum.wallet (the owner's choice of
# 26.11.2026; permanent on Google Play), versionCode from PLATURUM_VERSION (get_apk_versioncode.py --release), APK
# file Platurum-<version>-<abi>-<mode>.apk. Test builds (debug) keep everything above.
# Platurum (BR-182): release-unsigned-aab is the same release build as a Google Play bundle: buildozer's own override
# of the spec (APP_ANDROID_RELEASE_ARTIFACT=aab), the spec's permissions without REQUEST_IGNORE_BATTERY_OPTIMIZATIONS
# (store_permissions), the bundle's versionCode (get_apk_versioncode.py --release null), file
# Platurum-<version>-<abi>-release-unsigned.aab.
RELEASE_MODE=""
if [[ "$3" == "release" || "$3" == "release-unsigned" || "$3" == "release-unsigned-aab" ]] ; then
    RELEASE_MODE="$3"
    export APP_PACKAGE_DOMAIN=app.platurum
    export APP_PACKAGE_NAME=wallet
    unset APP_TITLE  # the spec's title, Platurum (BR-226)
    APK_VERSION=$(python3 -c 'import re, sys; print(re.search(r"PLATURUM_VERSION = '"'"'(.*)'"'"'", open(sys.argv[1], encoding="utf-8").read()).group(1))' \
        "$PROJECT_ROOT/electrum/version.py") || fail "could not read PLATURUM_VERSION"
fi

# Platurum (BR-182, BR-27): the Google Play bundle's permissions: android.permissions of spec $1 without
# REQUEST_IGNORE_BATTERY_OPTIMIZATIONS (Google Play restricts it; the app then opens the list of the OS settings), every
# other one kept, in its order. Fails unless that entry occurs exactly once, or when the spec gives the list as a
# section [app:android.permissions] (buildozer would then ignore the override). Prints the list as buildozer reads
# APP_ANDROID_PERMISSIONS (comma-separated).
store_permissions() {
    python3 -I -c '
import configparser, sys
c = configparser.ConfigParser(allow_no_value=True, interpolation=None)
c.read(sys.argv[1], encoding="utf-8")
if c.has_section("app:android.permissions"):
    sys.exit("store_permissions: the spec lists the permissions as a section; buildozer would ignore the override")
perms = [p.strip() for p in c.get("app", "android.permissions").split(",")]
drop = "REQUEST_IGNORE_BATTERY_OPTIMIZATIONS"
if any(not p for p in perms) or perms.count(drop) != 1:
    sys.exit("store_permissions: the spec must list %s exactly once (found %d)" % (drop, perms.count(drop)))
print(", ".join(p for p in perms if p != drop))
' "$1"
}
if [[ "$3" == "release-unsigned-aab" ]] ; then
    export APP_ANDROID_RELEASE_ARTIFACT=aab
    APP_ANDROID_PERMISSIONS=$(store_permissions "$CONTRIB_ANDROID/buildozer_$ELEC_APK_GUI.spec") || fail "no permission list for the bundle"
    export APP_ANDROID_PERMISSIONS
    info "Google Play bundle, permissions: $APP_ANDROID_PERMISSIONS"
fi

# Platurum (BR-20): give a release dist its p4a build directories from the cache's Electrum dist, once per ABI
seed_release_dist() {
    local arch="$1" d base
    for d in aidl javaclasses libs_collections python-installs aars; do
        base="$PROJECT_ROOT/.buildozer/android/platform/build-$arch/build/$d"
        [ -d "$base/Electrum" ] || continue
        [ ! -e "$base/$APP_PACKAGE_NAME" ] || continue
        rm -rf "$base/$APP_PACKAGE_NAME.partial"
        info "seeding $base/$APP_PACKAGE_NAME from $base/Electrum (one-time copy)"
        cp -a "$base/Electrum" "$base/$APP_PACKAGE_NAME.partial" || fail "copy of $base/Electrum failed"
        mv "$base/$APP_PACKAGE_NAME.partial" "$base/$APP_PACKAGE_NAME"
    done
}

# Platurum (BR-20): one ABI. For a release: the versionCode of the release scheme (a refused version fails the
# build), stale APKs of this version and ABI removed BEFORE the build (the Makefile ignores buildozer's exit code,
# so only a fresh file proves the build), then buildozer's wallet-... file renamed to Platurum-...
build_abi() {
    local arch="$1" vc built="" named=""
    export APP_ANDROID_ARCHS="$arch"
    # BR-390 (audit A-02): the Qt jars of THIS ABI only. The spec's android.add_jars says platform/*/, and a cache that
    # holds several ABIs (build-arm64-v8a and the emulator's build-x86_64) added the jars of each, the last copy winning
    # (p4a copies them into one src/main/libs). The same path with build-$arch: buildozer takes the env value raw and
    # puts in %(package.name)s itself (the dist: Electrum for test builds, wallet for release builds). Qt is built
    # (compile_platform) before buildozer reads the mask, so a first build finds the jars as before (read in the code,
    # not run from a cache-less build); a dist with no jars for this ABI now fails ("Failed to find jar file") instead
    # of taking another ABI's — loud through the two wrapper scripts (contrib/platurum/build-{release,test}-apk.sh);
    # `build.sh qml all …` does not propagate it (FIXME below).
    export APP_ANDROID_ADD_JARS=".buildozer/android/platform/build-$arch/build/libs_collections/%(package.name)s/jar/*.jar"
    if [ "$RELEASE_MODE" = release-unsigned-aab ]; then
        # buildozer names a bundle ...-release.aab, signed or not (its aab mode is always "release")
        vc=$("$CONTRIB_ANDROID"/get_apk_versioncode.py --release null) || fail "no release versionCode for the bundle"
        built="$PROJECT_ROOT/dist/$APP_PACKAGE_NAME-$APK_VERSION-$arch-release.aab"
        named="$PROJECT_ROOT/dist/Platurum-$APK_VERSION-$arch-release-unsigned.aab"
        rm -f "$built" "$named"
        seed_release_dist "$arch"
    elif [ -n "$RELEASE_MODE" ]; then
        vc=$("$CONTRIB_ANDROID"/get_apk_versioncode.py --release "$arch") || fail "no release versionCode for $arch"
        built="$PROJECT_ROOT/dist/$APP_PACKAGE_NAME-$APK_VERSION-$arch-$RELEASE_MODE.apk"
        named="$PROJECT_ROOT/dist/Platurum-$APK_VERSION-$arch-$RELEASE_MODE${VARIANT_SUFFIX:-}.apk"
        rm -f "$built" "$named"
        seed_release_dist "$arch"
    else
        vc=$("$CONTRIB_ANDROID"/get_apk_versioncode.py "$arch") || fail "no versionCode for $arch"
    fi
    export APP_ANDROID_NUMERIC_VERSION="$vc"
    make $TARGET
    if [ -n "$RELEASE_MODE" ]; then
        [ -f "$built" ] || fail "the build made no $built (see the buildozer output above)"
        mv "$built" "$named"
        info "release APK: $named"
    fi
}

if [ $CI ]; then
    # override log level specified in buildozer.spec to "debug":
    export BUILDOZER_LOG_LEVEL=2
fi

if [[ "$3" == "release" ]] ; then
    # do release build, and sign the APKs.
    TARGET="release"
    export P4A_RELEASE_KEYSTORE_PASSWD="$4"
    export P4A_RELEASE_KEYALIAS_PASSWD="$4"
    export P4A_RELEASE_KEYSTORE=~/.keystore
    export P4A_RELEASE_KEYALIAS=electrum
    if [ -z "$P4A_RELEASE_KEYSTORE_PASSWD" ] || [ -z "$P4A_RELEASE_KEYALIAS_PASSWD" ]; then
        echo "p4a password not defined"
        exit 1
    fi
elif [[ "$3" == "release-unsigned" || "$3" == "release-unsigned-aab" ]] ; then
    # do release build, but do not sign the APKs (or the bundle).
    TARGET="release"
elif [[ "$3" == "debug" ]] ; then
    # do debug build.
    TARGET="apk"
    export P4A_DEBUG_KEYSTORE="$CONTRIB_ANDROID"/android_debug.keystore
    export P4A_DEBUG_KEYSTORE_PASSWD=unsafepassword
    export P4A_DEBUG_KEYALIAS_PASSWD=unsafepassword
    export P4A_DEBUG_KEYALIAS=electrum
    # create keystore if needed
    if [ ! -f "$P4A_DEBUG_KEYSTORE" ]; then
        keytool -genkey -v -keystore "$CONTRIB_ANDROID"/android_debug.keystore \
            -alias "$P4A_DEBUG_KEYALIAS" -keyalg RSA -keysize 2048 -validity 10000 \
            -dname "CN=mqttserver.ibm.com, OU=ID, O=IBM, L=Hursley, S=Hants, C=GB" \
            -storepass "$P4A_DEBUG_KEYSTORE_PASSWD" \
            -keypass "$P4A_DEBUG_KEYALIAS_PASSWD"
    fi
    export ELEC_APK_USE_CURRENT_TIME=1
else
    fail "unknown build type"
fi


if [[ "$2" == "all" ]] ; then
    # build all apks
    # FIXME failures are not propagated out: we should fail the script if any arch build fails
    build_abi armeabi-v7a
    build_abi arm64-v8a
    build_abi x86_64
else
    build_abi "$2"
fi

popd


info "done."
ls -la "$PROJECT_ROOT/dist"
sha256sum "$PROJECT_ROOT/dist"/*
