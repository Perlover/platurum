#!/bin/sh
# Platurum (BR-460): download ONE pinned archive of Google's SDK repository into /dl, during `make image` only (the
# build's network is for downloads). Checked here against the size and the sha1 Google's repository index publishes
# (repository2-3.xml, sys-img/google_apis/sys-img2-3.xml); the sha256 the recipe pins is checked by unpack.sh before
# anything is unpacked. The sha256 is printed so the build log carries it.
# usage: fetch.sh <url> <size bytes> <sha1>
set -eu
url=$1; size=$2; sha1=$3
out=/dl/$(basename "$url")
mkdir -p /dl
curl --fail --location --silent --show-error --retry 5 --retry-delay 10 --output "$out" "$url"
got=$(stat -c %s "$out")
[ "$got" = "$size" ] || { echo "fetch: $url has $got bytes, the recipe pins $size" >&2; exit 1; }
echo "$sha1  $out" | sha1sum -c - >/dev/null || { echo "fetch: $url — sha1 differs from the recipe's $sha1" >&2; exit 1; }
echo "fetched $(basename "$url") $size bytes sha256 $(sha256sum "$out" | cut -c1-64)"
