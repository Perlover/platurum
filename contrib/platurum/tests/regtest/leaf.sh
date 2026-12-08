#!/usr/bin/env bash
# leaf.sh <run dir> <cases> <not-for-fork: skip|run> <case timeout s> — the LEAF of a regtest run: ONE container of the
# pinned stand image (by ID, from contrib/platurum/emulator/images.env) running the SNAPSHOT's driver.py on the snapshot
# <run dir>/copies/0 (mounted read-only), writing into <run dir>/out. Started ONLY by run-regtest.sh through the
# project's test queue (scripts/test-lock) and the heavy-work lock (heavy-lock.sh run) — it refuses outside the queue.
#
# The container: --network none (bitcoind, electrumx and the agents talk over its own loopback), the caller's uid:gid,
# HOME=/tmp inside, all capabilities dropped, no-new-privileges, an init (tini) reaping the detached processes, no
# docker.sock, no port, no host path but the read-only snapshot, the runner directory (read-only) and the output dir.
# Containers are labelled like run-shards.sh's (platurum-tests.queue / platurum-tests.run, TEST-LOCK.md law 6): on
# success, failure and cancel (INT/TERM/HUP) this run's container is removed and WAITED for; after taking the queue,
# what an earlier run of this queue left is removed first.
# Exit code: the driver's (0 = no FAIL), 3 = the stand did not come up, 75 = refused, 130/143/129 = cancelled.
set -u

rundir=${1:?usage: leaf.sh <run dir> <cases> <skip|run> <case timeout>}
cases=${2:-}
nff=${3:-skip}
case_timeout=${4:-1200}
here=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
say() { printf 'regtest: %s\n' "$*" >&2; }
if [ -z "${TEST_LOCK_HELD:-}" ] || [ -z "${TEST_LOCK_RUN_ID:-}" ] || [ -z "${TEST_LOCK_QUEUE_ID:-}" ]; then
  printf 'PLATURUM-TESTS REFUSED: leaf.sh runs only inside the test queue (make -C contrib/platurum/tests regtest) — nothing started\n' >&2
  exit 75
fi
# shellcheck source=../../emulator/images.env
. "$here/../../emulator/images.env"
[ -n "${STAND_IMAGE:-}" ] || { printf 'PLATURUM-TESTS REFUSED: STAND_IMAGE is not set in images.env — nothing started\n' >&2; exit 75; }
docker image inspect "$STAND_IMAGE" > /dev/null 2>&1 \
  || { printf 'PLATURUM-TESTS REFUSED: the pinned stand image %s is not on this machine — nothing started\n' "$STAND_IMAGE" >&2; exit 75; }
qid=$TEST_LOCK_QUEUE_ID
run=$TEST_LOCK_RUN_ID
events=$rundir/run.events
ev() { printf '%s %s\n' "$*" "$(date +%s%N)" >> "$events"; }
ev leaf-started
ev labels "$qid" "$run"

cleaned=no left=no started=no
remove_run_containers() {
  local ids deadline=$((SECONDS + 60))
  while :; do
    if ids=$(docker ps -aq --filter "label=platurum-tests.run=$run" 2>&1); then
      [ -z "$ids" ] && return 0
      # shellcheck disable=SC2086
      docker rm -f $ids > /dev/null 2>&1
    fi
    if [ "$SECONDS" -ge "$deadline" ]; then
      say "WARNING: the container of this run is still present after 60 s: $(printf '%s' "$ids" | tr '\n' ' ')"
      left=yes
      return 1
    fi
    sleep 0.5
  done
}
cleanup() {
  [ "$cleaned" = yes ] && return 0
  cleaned=yes
  trap '' INT TERM HUP
  remove_run_containers
  wait 2> /dev/null
  remove_run_containers
  [ "$started" = yes ] && ev containers-gone
  rm -rf -- "${rundir:?}/copies"
  return 0
}
trap 'cleanup; exit 130' INT
trap 'cleanup; exit 143' TERM
trap 'cleanup; exit 129' HUP
trap 'cleanup' EXIT

if ! ids=$(docker ps -aq --filter "label=platurum-tests.queue=$qid" 2>&1); then
  printf 'PLATURUM-TESTS REFUSED: cannot list the containers of this queue (%s) — nothing started\n' "$(printf '%s' "$ids" | head -n 1)" >&2
  exit 75
fi
n_old=$(printf '%s' "$ids" | grep -c .)
if [ "$n_old" -gt 0 ]; then
  say "an earlier run of this queue left $n_old container(s): removing them first"
  for _ in $(seq 1 120); do
    # shellcheck disable=SC2086
    docker rm -f $ids > /dev/null 2>&1
    ids=$(docker ps -aq --filter "label=platurum-tests.queue=$qid" 2>/dev/null)
    [ -z "$ids" ] && break
    sleep 0.5
  done
  [ -z "$ids" ] || { printf 'PLATURUM-TESTS REFUSED: containers of an earlier run of this queue do not go away — nothing started\n' >&2; exit 75; }
fi
ev startup-cleanup "$n_old"

mkdir -p "$rundir/out"
tree=$(cat "$rundir/tree" 2>/dev/null || echo '?')
mem_opts=()
[ -n "${PLATURUM_TEST_MEMORY:-}" ] && mem_opts=(--memory "$PLATURUM_TEST_MEMORY" --memory-swap "$PLATURUM_TEST_MEMORY")
in_container='python3 -I /runner/driver.py /src /out /runner "$@"
rc=$?
cg=/sys/fs/cgroup
printf "PLATURUM-REGTEST peak=%s oom=%s oom_kill=%s driver_rc=%s\n" "$(cat $cg/memory.peak 2>/dev/null || echo unavailable)" \
  "$(sed -n "s/^oom //p" $cg/memory.events 2>/dev/null)" "$(sed -n "s/^oom_kill //p" $cg/memory.events 2>/dev/null)" "$rc"
exit $rc'

started=yes
ev containers-started
name=platurum-regtest-$run
ev container "$name"
say "container $name (image $STAND_IMAGE), output $rundir/out"
# the driver's progress lines go to the log AND to the caller (one line per scenario)
docker run --rm --init --name "$name" --label "platurum-tests.queue=$qid" --label "platurum-tests.run=$run" \
  --network none --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges --pids-limit 4096 \
  "${mem_opts[@]}" --oom-score-adj 1000 -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$rundir/copies/0":/src:ro -v "$rundir/copies/0/contrib/platurum/tests/regtest":/runner:ro -v "$rundir/out":/out \
  -w /src "$STAND_IMAGE" \
  sh -c "$in_container" sh --cases "$cases" --not-for-fork "$nff" --case-timeout "$case_timeout" --tree "$tree" \
  > >(tee "$rundir/out/driver.log" | grep --line-buffered -E '^(regtest-driver|PLATURUM-REGTEST)' >&2) 2>&1 &
dpid=$!
wait "$dpid"
rc=$?
trap '' INT TERM HUP
cleanup
[ "$left" = yes ] && rc=1
if [ -s "$rundir/out/table.md" ]; then
  cat "$rundir/out/table.md"
else
  say "no table: the run ended before the driver wrote it (rc=$rc) — see $rundir/out/driver.log"
fi
say "run directory: $rundir (exit $rc)"
exit "$rc"
