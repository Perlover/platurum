#!/bin/sh
# Platurum (BR-460): unpack ONE pinned SDK archive (fetched by fetch.sh into /dl) into the SDK, with no network. The
# archive must carry the sha256 the recipe pins, and the package it holds the revision the recipe pins
# (source.properties' Pkg.Revision) — a different package fails the build here, loudly.
# usage: unpack.sh <archive name> <sha256> <SDK package path, ;-separated> <revision>
set -eu
name=$1; sha256=$2; pkg=$3; rev=$4
SDK=${PLATURUM_SDK:-/opt/android/android-sdk}   # overridable for the desktop cell only
DL=${PLATURUM_DL:-/dl}
echo "$sha256  $DL/$name" | sha256sum -c - >/dev/null 2>&1 \
    || { echo "unpack: $DL/$name has sha256 $(sha256sum "$DL/$name" | cut -c1-64), the recipe pins $sha256" >&2; exit 1; }
dest=$SDK/$(echo "$pkg" | tr ';' '/')
[ ! -e "$dest" ] || { echo "unpack: $dest exists already" >&2; exit 1; }
tmp=$(mktemp -d)
unzip -q "$DL/$name" -d "$tmp"
[ "$(ls -A "$tmp" | wc -l)" = 1 ] || { echo "unpack: $name holds more than one top directory" >&2; exit 1; }
mkdir -p "$(dirname "$dest")"
mv "$tmp"/* "$dest"
rmdir "$tmp"
got=$(sed -n 's/^Pkg\.Revision=//p' "$dest/source.properties" | tr -d '\r')
[ "$got" = "$rev" ] || { echo "unpack: $pkg in $name is revision '$got', the recipe pins '$rev'" >&2; exit 1; }
chmod -R a+rX "$dest"
echo "sdk package $pkg revision $rev sha256 $sha256"
