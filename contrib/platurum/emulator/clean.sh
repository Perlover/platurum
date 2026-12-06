#!/usr/bin/env bash
# Platurum (BR-458): `make clean` — removes what a harness session killed hard may have left: every container labelled
# platurum.emu.run and the work dirs /dev/shm/pemu-*. A live session holds the heavy-work lock: clean takes that lock
# without waiting and refuses when it is held (plan check E15), so it never removes a running session's containers.
set -Eeuo pipefail
LOCK=${PLATURUM_LOCK:-/tmp/electrum-material3-exclusive.lock}
exec 9>>"$LOCK"
flock -n 9 || { echo "emulator clean: REFUSED: the heavy-work lock $LOCK is held (a session or a build is running)" >&2; exit 75; }
n=0
for c in $(docker ps -aq --filter "label=platurum.emu.run"); do docker rm -f "$c" >/dev/null; n=$((n + 1)); done
d=0
for w in /dev/shm/pemu-*; do [ -e "$w" ] || continue; rm -rf -- "$w"; d=$((d + 1)); done
echo "emulator clean: $n containers, $d work dirs removed; left: $(docker ps -aq --filter "label=platurum.emu.run" | wc -l)"
