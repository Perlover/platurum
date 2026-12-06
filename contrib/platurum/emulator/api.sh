#!/usr/bin/env bash
# Platurum (BR-460): the Android version of a run. `make smoke|prove API=<level>` calls it BEFORE entry.sh — so an
# unknown value is refused before any queue or emulator — and exports what it prints as PLATURUM_EMU_API; session.sh
# calls it again with that value and makes the AVD from the system image images.env pins for it.
# The known levels are exactly the EMU_SYSTEM_IMAGE_<level> lines of images.env; empty means EMU_API_DEFAULT.
# usage: api.sh [<level>]          prints the level
#        api.sh --system-image [<level>]   prints the system image's path under the SDK
set -Eeuo pipefail
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
what=level
if [ "${1:-}" = --system-image ]; then what=system-image; shift; fi
# shellcheck source=images.env
. "$HERE/images.env"
known=$(sed -n 's/^EMU_SYSTEM_IMAGE_\([0-9][0-9]*\)=.*/\1/p' "$HERE/images.env" | tr '\n' ' ')
api=${1:-$EMU_API_DEFAULT}
refuse() { echo "emulator: REFUSED: API must be one of: ${known% } (images.env), got '$api'" >&2; exit 2; }
[[ $api =~ ^[0-9]+$ ]] || refuse
case " $known" in
    *" $api "*) ;;
    *) refuse ;;
esac
var=EMU_SYSTEM_IMAGE_$api
if [ "$what" = level ]; then echo "$api"; else echo "${!var}"; fi
