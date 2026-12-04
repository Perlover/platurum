#!/usr/bin/env bash
# heavy-lock.sh — the machine's HEAVY-WORK lock as the test layer takes it: the one file that APK builds
# (build-test-apk.sh, build-release-apk.sh), the emulator and the full test tier never share. A RESOURCE lock
# (shared-machine-tests TEST-LOCK.md, law 9): a run takes the project's test queue FIRST (scripts/test-lock) and this
# lock LAST, inside the queued command, never the reverse (law 5) — so a caller that already holds it is refused.
#
#   heavy-lock.sh check          refuse when a process of the caller's chain (itself or an ancestor) holds the lock:
#                                such a caller would wait for the test queue while holding it, and a full run holding
#                                the queue waits for it — both would stand until a deadline
#   heavy-lock.sh prewait        wait until the lock is free, holding nothing afterwards (before the test queue, so the
#                                queue stays free while an APK build runs); a build may still take it right after
#   heavy-lock.sh run -- <cmd>   inside the test queue: take the lock, then exec <cmd> holding it (the descriptor is
#                                inherited by the whole run and closes with its last process)
#
# PLATURUM_LOCK       the lock file (default /tmp/electrum-material3-exclusive.lock — the default of the APK build scripts)
# PLATURUM_LOCK_WAIT  seconds to wait (default 21600); `run` waits at most 3600 s — the test queue's own wait — because
#                     it waits while holding the queue
# Exit code: <cmd>'s own, or 75 with a "PLATURUM-TESTS REFUSED" line when <cmd> never started.
set -u

lock=${PLATURUM_LOCK:-/tmp/electrum-material3-exclusive.lock}
wait_s=${PLATURUM_LOCK_WAIT:-21600}
in_queue_max=3600

refuse() {
  printf 'PLATURUM-TESTS REFUSED: %s\n' "$1" >&2
  exit 75
}
say() { printf 'heavy-work lock: %s\n' "$*" >&2; }

[[ $wait_s =~ ^[0-9]+$ ]] || refuse "PLATURUM_LOCK_WAIT must be whole seconds, got '$wait_s' — nothing started"
[ -n "$lock" ] || refuse "PLATURUM_LOCK is empty — nothing started"
command -v flock >/dev/null 2>&1 || refuse "flock (util-linux) not found — nothing started"
canon=$(readlink -f -- "$lock" 2>/dev/null) || canon=$lock

# Processes whose descriptor on the lock carries a `lock:` line in fdinfo hold it (lslocks cannot tell: it shows the
# exited flock process). A snapshot for messages only — "nobody found" never means "free".
holders() {
  local fdpath pid
  for fdpath in $(find /proc/[0-9]*/fd -lname "$canon" 2>/dev/null); do
    pid=${fdpath#/proc/}; pid=${pid%%/*}
    grep -qs '^lock:' "/proc/$pid/fdinfo/${fdpath##*/}" && ps -o pid=,etime=,args= -p "$pid" | cut -c1-160
  done
}

# Wait on a DYNAMIC descriptor (never a fixed number: it could overwrite one this process inherited).
# $1 = seconds, $2 = the refusal text at the deadline. Leaves the lock held on $heavy_fd.
acquire() {
  local now
  exec {heavy_fd}>>"$lock" || refuse "cannot open $lock — nothing started"
  if ! flock -n "$heavy_fd"; then
    now=$(holders)
    say "$lock is busy: waiting up to ${1}s $3. Holding it now (a snapshot):" >&2
    printf '%s\n' "${now:-  none visible to this user}" >&2
    if ! flock -w "$1" "$heavy_fd"; then
      now=$(holders | tr -s ' \n' ' ')
      refuse "$2 (holding it now: ${now:-none visible to this user})"
    fi
  fi
}

case "${1:-}" in
  check)
    pid=$$
    while [ -n "$pid" ] && [ "$pid" -gt 1 ]; do
      for fdpath in /proc/"$pid"/fd/*; do
        [ "$(readlink -- "$fdpath" 2>/dev/null)" = "$canon" ] || continue
        if grep -qs '^lock:' "/proc/$pid/fdinfo/${fdpath##*/}"; then
          refuse "this process tree already holds the heavy-work lock $lock (pid $pid: $(ps -o args= -p "$pid" | cut -c1-120)); the test entry takes it itself, after the test queue — start the run without flock around it — nothing started"
        fi
      done
      pid=$(awk '$1 == "PPid:" {print $2}' "/proc/$pid/status" 2>/dev/null)
    done
    exit 0
    ;;
  prewait)
    acquire "$wait_s" "the heavy-work lock $lock was not free within ${wait_s}s, before the test queue — nothing started" \
      "(before the test queue, which stays free meanwhile)"
    flock -u "$heavy_fd"
    exit 0
    ;;
  run)
    shift
    [ "${1:-}" = -- ] && shift
    [ "$#" -gt 0 ] || refuse "heavy-lock.sh run: no command given"
    w=$wait_s
    [ "$w" -gt "$in_queue_max" ] && w=$in_queue_max
    acquire "$w" "the heavy-work lock $lock was not free within ${w}s while this run held the test queue; the queue is released now — no shard started" \
      "while holding the test queue"
    exec "$@"
    ;;
  *)
    echo "usage: heavy-lock.sh check | prewait | run -- <command>" >&2
    exit 2
    ;;
esac
