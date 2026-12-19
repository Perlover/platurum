#!/bin/bash
#
# Regenerates gradle-verification-metadata.xml, see gradle_verification_metadata.py.
# To be run after changing the gradle or android gradle plugin version of python-for-android, or the Google Play
# variant's dependency (electrum/gui/qml/play/gradle.dependencies).
#
# Platurum (BR-640): the builder image is PLATURUM_BUILDER_TAG (default electrum-android-builder-img-platurum, the
# shared one; a track that changes the toolchain sets its own), never upstream's electrum-android-builder-img. The image
# build and the downloads are heavy: the whole run holds the machine's heavy-work lock PLATURUM_LOCK (default
# /tmp/electrum-material3-exclusive.lock, as contrib/platurum/build-{test,release}-apk.sh), waiting PLATURUM_LOCK_WAIT
# seconds (default: forever).

set -e

PROJECT_ROOT="$(dirname "$(readlink -e "$0")")/../.."
CONTRIB_ANDROID="$PROJECT_ROOT/contrib/android"
BUILD_UID=$(/usr/bin/stat -c %u "$PROJECT_ROOT")
TAG="${PLATURUM_BUILDER_TAG:-electrum-android-builder-img-platurum}"
[[ "$TAG" =~ ^[a-z0-9][a-z0-9._-]*$ ]] || { echo "PLATURUM_BUILDER_TAG must match ^[a-z0-9][a-z0-9._-]*\$, got '$TAG'" >&2; exit 1; }
LOCK="${PLATURUM_LOCK:-/tmp/electrum-material3-exclusive.lock}"

exec 9>>"$LOCK"
if [ -n "${PLATURUM_LOCK_WAIT:-}" ]; then
    flock -w "$PLATURUM_LOCK_WAIT" 9 || { echo "lock $LOCK busy for ${PLATURUM_LOCK_WAIT}s" >&2; exit 1; }
else
    flock -n 9 || { echo "lock $LOCK busy, waiting..."; flock 9; }
fi
echo "builder image: $TAG (lock $LOCK held)"

docker build \
    --build-arg UID=$BUILD_UID \
    -t "$TAG" \
    --file "$CONTRIB_ANDROID/Dockerfile" \
    "$PROJECT_ROOT"

# the tree read-only; the container (networked: Google's Maven, Maven Central) writes only the new file, into a directory
# of its own, which is copied into the tree afterwards
OUT=$(mktemp -d)
trap 'rm -rf -- "$OUT"' EXIT
docker run --rm \
    --user "$(id -u):$(id -g)" \
    -v "$PROJECT_ROOT":/home/user/wspace/electrum:ro \
    -v "$OUT":/home/user/metadata-out \
    -e METADATA_OUT=/home/user/metadata-out/gradle-verification-metadata.xml \
    --workdir /home/user/wspace/electrum \
    "$TAG" \
    ./contrib/android/gradle_verification_metadata.py
[ -s "$OUT/gradle-verification-metadata.xml" ] || { echo "the container wrote no metadata" >&2; exit 1; }
cp -- "$OUT/gradle-verification-metadata.xml" "$CONTRIB_ANDROID/gradle-verification-metadata.xml"
echo "updated $CONTRIB_ANDROID/gradle-verification-metadata.xml"
