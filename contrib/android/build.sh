#!/bin/bash
#
# env vars:
# - ELECBUILD_NOCACHE: if set, forces rebuild of docker image
# - ELECBUILD_COMMIT: if set, do a fresh clone and git checkout
#
# Platurum: the image and the container are named ...-platurum, so this build never collides with other
# Electrum builds on the same machine.
# - PLATURUM_BUILDER_TAG: the builder image's tag (default electrum-android-builder-img-platurum)
# - PLATURUM_BUILDER_CONTAINER: the build container's name (default electrum-android-builder-cont-platurum)
#   (BR-640: a track that changes the toolchain builds under its own names, never retagging the shared image)

set -e

PROJECT_ROOT="$(dirname "$(readlink -e "$0")")/../.."
PROJECT_ROOT_OR_FRESHCLONE_ROOT="$PROJECT_ROOT"
CONTRIB="$PROJECT_ROOT/contrib"
CONTRIB_ANDROID="$CONTRIB/android"
DISTDIR="$PROJECT_ROOT/dist"
BUILD_UID=$(/usr/bin/stat -c %u "$PROJECT_ROOT")

. "$CONTRIB"/build_tools_util.sh

# check arguments
# Platurum (BR-182): release-unsigned-aab builds the unsigned Google Play bundle (make_apk.sh)
if [[ -n "$3" \
	  && ( "$1" == "qml" ) \
	  && ( "$2" == "all"  || "$2" == "armeabi-v7a" || "$2" == "arm64-v8a" || "$2" == "x86" || "$2" == "x86_64" ) \
	  && ( "$3" == "debug"  || "$3" == "release" || "$3" == "release-unsigned" || "$3" == "release-unsigned-aab" ) ]] ; then
    info "arguments $1 $2 $3"
else
    fail "usage: build.sh <qml|...> <arm64-v8a|armeabi-v7a|x86|x86_64|all> <debug|release|release-unsigned|release-unsigned-aab>"
    exit 1
fi

# Platurum (BR-260, track cloud-play, plan v2 D3): the build variant, play (default: the owner's phone, Google Play, the website) or
# libre (F-Droid: no Google code); handed to make_apk.sh in the container as the one -e, a value checked here
PLATURUM_VARIANT="${PLATURUM_VARIANT:-play}"
case "$PLATURUM_VARIANT" in
    play|libre) info "variant $PLATURUM_VARIANT" ;;
    *) fail "PLATURUM_VARIANT must be play or libre, got '$PLATURUM_VARIANT'" ;;
esac

# Platurum (BR-640): the builder image's tag and the container's name, checked here before docker sees them
PLATURUM_BUILDER_TAG="${PLATURUM_BUILDER_TAG:-electrum-android-builder-img-platurum}"
PLATURUM_BUILDER_CONTAINER="${PLATURUM_BUILDER_CONTAINER:-electrum-android-builder-cont-platurum}"
for n in "$PLATURUM_BUILDER_TAG" "$PLATURUM_BUILDER_CONTAINER"; do
    [[ "$n" =~ ^[a-z0-9][a-z0-9._-]*$ ]] || fail "PLATURUM_BUILDER_TAG and PLATURUM_BUILDER_CONTAINER must match ^[a-z0-9][a-z0-9._-]*\$, got '$n'"
done
info "builder image: $PLATURUM_BUILDER_TAG, container: $PLATURUM_BUILDER_CONTAINER"

# create symlink
rm -f ${PROJECT_ROOT}/.buildozer
mkdir -p "${PROJECT_ROOT}/.buildozer_$1"
ln -s ".buildozer_$1" ${PROJECT_ROOT}/.buildozer

DOCKER_BUILD_FLAGS=""
DOCKER_RUN_FLAGS=""
if [ ! -z "$ELECBUILD_NOCACHE" ] ; then
    info "ELECBUILD_NOCACHE is set. forcing rebuild of docker image."
    DOCKER_BUILD_FLAGS="$DOCKER_BUILD_FLAGS --pull --no-cache"
fi

if [ -z "$ELECBUILD_COMMIT" ] ; then  # local dev build
    DOCKER_BUILD_FLAGS="$DOCKER_BUILD_FLAGS --build-arg UID=$BUILD_UID"
fi

info "building docker image."
docker build \
    $DOCKER_BUILD_FLAGS \
    -t "$PLATURUM_BUILDER_TAG" \
    --file "$CONTRIB_ANDROID/Dockerfile" \
    "$PROJECT_ROOT"

# maybe do fresh clone
if [ ! -z "$ELECBUILD_COMMIT" ] ; then
    info "ELECBUILD_COMMIT=$ELECBUILD_COMMIT. doing fresh clone and git checkout."
    FRESH_CLONE_BASE=${FRESH_CLONE_BASE:-"/var/tmp/electrum_build/android"}
    FRESH_CLONE="$FRESH_CLONE_BASE/electrum"
    rm -rf "$FRESH_CLONE" 2>/dev/null || (
        info "we need sudo to rm prev FRESH_CLONE." &&
        sudo chown "$(id -u)" "$FRESH_CLONE_BASE" &&
        sudo rm -rf "$FRESH_CLONE" )
    umask 0022
    git clone "$PROJECT_ROOT" "$FRESH_CLONE"
    cd "$FRESH_CLONE"
    git checkout "$ELECBUILD_COMMIT"
    PROJECT_ROOT_OR_FRESHCLONE_ROOT="$FRESH_CLONE"
    if [ -z "$ELECBUILD_NOCACHE" ] ; then
        info "ELECBUILD_NOCACHE is not set. mounting p4a download cache."
        GIT_TAG="$(git describe --abbrev=0)"
        mkdir -p "$FRESH_CLONE_BASE/downloads_cache/$GIT_TAG/p4a_packages"
        mkdir -p "$FRESH_CLONE"/.buildozer/android/platform/build-{armeabi-v7a,arm64-v8a,x86,x86_64}/packages
        DOCKER_RUN_FLAGS="$DOCKER_RUN_FLAGS -v $FRESH_CLONE_BASE/downloads_cache/$GIT_TAG/p4a_packages:/home/user/wspace/electrum/.buildozer/android/platform/build-armeabi-v7a/packages"
        DOCKER_RUN_FLAGS="$DOCKER_RUN_FLAGS -v $FRESH_CLONE_BASE/downloads_cache/$GIT_TAG/p4a_packages:/home/user/wspace/electrum/.buildozer/android/platform/build-arm64-v8a/packages"
        DOCKER_RUN_FLAGS="$DOCKER_RUN_FLAGS -v $FRESH_CLONE_BASE/downloads_cache/$GIT_TAG/p4a_packages:/home/user/wspace/electrum/.buildozer/android/platform/build-x86/packages"
        DOCKER_RUN_FLAGS="$DOCKER_RUN_FLAGS -v $FRESH_CLONE_BASE/downloads_cache/$GIT_TAG/p4a_packages:/home/user/wspace/electrum/.buildozer/android/platform/build-x86_64/packages"
    fi
else
    info "not doing fresh clone."
fi

if [[ "$3" == "release" ]] ; then
    info "'release' mode selected. mounting ~/.keystore inside container."
    DOCKER_RUN_FLAGS="$DOCKER_RUN_FLAGS -v $HOME/.keystore:/home/user/.keystore"
fi
if sh -c ": >/dev/tty" >/dev/null 2>/dev/null; then
    info "/dev/tty is available and usable"
    DOCKER_RUN_FLAGS="$DOCKER_RUN_FLAGS -it"
fi

info "building binary..."
mkdir --parents "$PROJECT_ROOT_OR_FRESHCLONE_ROOT"/.buildozer/.gradle
# check uid and maybe chown. see #8261
if [ ! -z "$ELECBUILD_COMMIT" ] ; then  # fresh clone (reproducible build)
    if [ $(id -u) != "1000" ] || [ $(id -g) != "1000" ] ; then
        info "need to chown -R FRESH_CLONE_BASE dir. prompting for sudo."
        sudo chown -R 1000:1000 "$FRESH_CLONE_BASE"
    fi
fi
docker run --rm \
    --name "$PLATURUM_BUILDER_CONTAINER" \
    -v "$PROJECT_ROOT_OR_FRESHCLONE_ROOT":/home/user/wspace/electrum \
    -v "$PROJECT_ROOT_OR_FRESHCLONE_ROOT"/.buildozer/.gradle:/home/user/.gradle \
    -e PLATURUM_VARIANT="$PLATURUM_VARIANT" \
    $DOCKER_RUN_FLAGS \
    --workdir /home/user/wspace/electrum \
    "$PLATURUM_BUILDER_TAG" \
    ./contrib/android/make_apk.sh "$@"

# make sure resulting binary location is independent of fresh_clone
if [ ! -z "$ELECBUILD_COMMIT" ] ; then
    mkdir --parents "$DISTDIR/"
    cp -f "$FRESH_CLONE/dist"/* "$DISTDIR/"
fi
