#!/usr/bin/env bash
# Platurum (BR-458): `make clean` — removes what a harness session killed hard may have left: every container labelled
# platurum.emu.run and the work dirs /dev/shm/pemu-*. A live session holds the heavy-work lock: clean takes that lock
# without waiting and refuses when it is held (plan check E15), so it never removes a running session's containers.
# A run waiting in the test queue holds no lock yet but has its work dir: entry.sh names it pemu-<commit>-<stamp>-<its
# pid>, and a dir whose entry.sh is still alive is left alone (review round 1 R8).
# PEMU_SHM: where the work dirs are (default /dev/shm; the desktop cell points it at a directory of its own).
set -Eeuo pipefail
LOCK=${PLATURUM_LOCK:-/tmp/electrum-material3-exclusive.lock}
SHM=${PEMU_SHM:-/dev/shm}
exec 9>>"$LOCK"
flock -n 9 || { echo "emulator clean: REFUSED: the heavy-work lock $LOCK is held (a session or a build is running)" >&2; exit 75; }
n=0
for c in $(docker ps -aq --filter "label=platurum.emu.run"); do docker rm -f "$c" >/dev/null; n=$((n + 1)); done
d=0; live=0
for w in "$SHM"/pemu-*; do
    [ -e "$w" ] || continue
    pid=${w##*-}
    if [[ $pid =~ ^[0-9]+$ ]] && grep -qsa 'entry\.sh' "/proc/$pid/cmdline"; then
        live=$((live + 1)); continue
    fi
    rm -rf -- "$w"; d=$((d + 1))
done
echo "emulator clean: $n containers, $d work dirs removed ($live of runs still alive left); left: $(docker ps -aq --filter "label=platurum.emu.run" | wc -l)"
