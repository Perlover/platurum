#!/usr/bin/env bash
# run-shards.sh <run dir> — the LEAF of a test run: one container per shard list (<run dir>/shard-<i>.files) on its own
# copy of the snapshot (<run dir>/copies/0, made by run-tests.sh), then the summary. Started ONLY by run-tests.sh through
# the project's test queue (scripts/test-lock) — it refuses outside it.
#
# Containers are the Docker daemon's children, outside the run's process tree and its systemd scope, so this script
# keeps TEST-LOCK.md law 6, "Runners inside containers": every container is labelled with the wrapper's identities
# (platurum-tests.run=$TEST_LOCK_RUN_ID, platurum-tests.queue=$TEST_LOCK_QUEUE_ID); on success, failure and cancel
# (INT/TERM/HUP, a repeated INT included) it removes the run's containers by label and WAITS until they are gone, and
# only then lets the run — the heavy-work lock and the queue with it — end; after taking the queue it first removes
# what an earlier run of this queue left (its queue label): no live run can own them. Containers without these labels
# are never touched (a regtest stand, another track's shards).
# Writes <run dir>/run.events: leaf-started, labels <queue id> <run id>, startup-cleanup <n>, container <name>, containers-started,
# containers-gone (with date +%s%N) — the order evidence of the project's proving cell.
# Exit code: 0 = every container's test runner exited 0 with a summary; 1 = a shard failed, had no summary or
# containers were left; 75 = refused (outside the queue); 130 / 143 / 129 = cancelled.
# Residual: this script KILLED (SIGKILL cannot be trapped: an OOM kill — the run is the OOM killer's first choice — the
# next run's stop of an orphaned scope after its TERM grace, a neighbour killing scopes) runs no cleanup: its copies
# (<run dir>/copies, about 50 MB per shard, so ~600 MB for a full run) stay on disk, and its containers run on, outside the
# heavy-work lock, until the next run of the same queue removes them at its start (above). The copies are not removed by
# any later run: delete <run dir>/copies of a killed run by hand.
set -u

image=electrum-m3-qml:6.10
rundir=${1:?usage: run-shards.sh <run dir>}
say() { printf 'run-shards: %s\n' "$*" >&2; }
if [ -z "${TEST_LOCK_HELD:-}" ] || [ -z "${TEST_LOCK_RUN_ID:-}" ] || [ -z "${TEST_LOCK_QUEUE_ID:-}" ]; then
  printf 'PLATURUM-TESTS REFUSED: run-shards.sh runs only inside the test queue (make -C contrib/platurum/tests test-full | test-files) — no shard started\n' >&2
  exit 75
fi
qid=$TEST_LOCK_QUEUE_ID   # the wrapper's: stable for the queue
run=$TEST_LOCK_RUN_ID     # the wrapper's: new for every run
events=$rundir/run.events
ev() { printf '%s %s\n' "$*" "$(date +%s%N)" >> "$events"; }
ev leaf-started
ev labels "$qid" "$run"

# --- the stop of this run's containers: first signal only (a group Ctrl-C arrives twice: directly and through the
# wrapper), every listed container removed again on each pass, bounded.
cleaned=no left=no started=no
remove_run_containers() {   # until none of this run's containers is listed; bounded
  local ids deadline=$((SECONDS + 60))
  while :; do
    if ids=$(docker ps -aq --filter "label=platurum-tests.run=$run" 2>&1); then
      [ -z "$ids" ] && return 0
      # shellcheck disable=SC2086
      docker rm -f $ids > /dev/null 2>&1
    fi
    if [ "$SECONDS" -ge "$deadline" ]; then
      say "WARNING: containers of this run are still present after 60 s: $(printf '%s' "$ids" | tr '\n' ' ')"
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
  wait 2> /dev/null   # the docker clients and the shard subshells end with their containers
  # a client stopped while it was creating its container may leave one created after the first pass: once more
  remove_run_containers
  [ "$started" = yes ] && ev containers-gone
  rm -rf -- "${rundir:?}/copies"
  return 0
}
trap 'cleanup; exit 130' INT
trap 'cleanup; exit 143' TERM
trap 'cleanup; exit 129' HUP
trap 'cleanup' EXIT

# --- containers of this queue left by a killed run
if ! ids=$(docker ps -aq --filter "label=platurum-tests.queue=$qid" 2>&1); then
  printf 'PLATURUM-TESTS REFUSED: cannot list the containers of this queue (%s) — no shard started\n' "$(printf '%s' "$ids" | head -n 1)" >&2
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
  if [ -n "$ids" ]; then
    printf 'PLATURUM-TESTS REFUSED: containers of an earlier run of this queue do not go away (%s) — no shard started\n' "$(printf '%s' "$ids" | tr '\n' ' ')" >&2
    exit 75
  fi
fi
ev startup-cleanup "$n_old"

mem_opts=()
[ -n "${PLATURUM_TEST_MEMORY:-}" ] && mem_opts=(--memory "$PLATURUM_TEST_MEMORY" --memory-swap "$PLATURUM_TEST_MEMORY")

shard_files=()
for f in "$rundir"/shard-*.files; do [ -e "$f" ] && shard_files+=("$f"); done
n=${#shard_files[@]}
[ "$n" -gt 0 ] || { say "no shard list in $rundir"; exit 1; }
for ((i = 1; i < n; i++)); do cp -a -- "$rundir/copies/0" "$rundir/copies/$i"; done

# In each container: the test runner on the shard's files, then the container's own memory counters (memory.events
# `oom` = hits of the container's OWN limit; `oom_kill` = processes killed by any OOM killer).
runner=(timeout 3000 python3 -m pytest -q -p no:cacheprovider -rf)   # test-lock-entry: run-tests.sh starts this leaf through scripts/test-lock (make test-full / test-files; heavy-lock.sh run for test-full); the guard above refuses it outside the queue
in_container='"$@"
rc=$?
cg=/sys/fs/cgroup
printf "PLATURUM-SHARD peak=%s oom=%s oom_kill=%s pytest_rc=%s\n" "$(cat $cg/memory.peak 2>/dev/null || echo unavailable)" \
  "$(sed -n "s/^oom //p" $cg/memory.events 2>/dev/null)" "$(sed -n "s/^oom_kill //p" $cg/memory.events 2>/dev/null)" "$rc"
exit $rc'

started=yes
ev containers-started
for ((i = 0; i < n; i++)); do
  name=platurum-tests-$run-$i
  ev container "$name"
  mapfile -t files < "$rundir/shard-$i.files"
  (
    docker run --rm --name "$name" --label "platurum-tests.queue=$qid" --label "platurum-tests.run=$run" \
      --network none --user "$(id -u):$(id -g)" -e HOME=/tmp -e QT_QPA_PLATFORM=offscreen \
      -e QT_QUICK_CONTROLS_STYLE=Material -e PYTHONDONTWRITEBYTECODE=1 --oom-score-adj 1000 "${mem_opts[@]}" \
      -v "$rundir/copies/$i":/src -w /src "$image" sh -c "$in_container" sh "${runner[@]}" "${files[@]}" \
      > "$rundir/shard-$i.log" 2>&1
    echo "docker-rc=$?" >> "$rundir/shard-$i.log"
  ) &
done
wait
trap '' INT TERM HUP
cleanup

python3 -I - "$rundir" "$n" "${PLATURUM_TEST_MEMORY:-}" <<'PY'
import re, sys
rundir, n, limit = sys.argv[1], int(sys.argv[2]), sys.argv[3]
tot, peaks, bad = {}, [], 0
summary_re = re.compile(r'^(?:=+ )?(?:\d+ \w+(?: \w+)?, )*\d+ \w+(?: \w+)?.* in [0-9.]+s')
for i in range(n):
    lines = open(f'{rundir}/shard-{i}.log', errors='replace').read().splitlines()
    files = sum(1 for l in open(f'{rundir}/shard-{i}.files') if l.strip())
    shard = {}
    for l in lines:
        m = re.match(r'PLATURUM-SHARD peak=(\S+) oom=(\S*) oom_kill=(\S*) pytest_rc=(\d+)', l)
        if m:
            shard = dict(peak=m[1], oom=m[2], oom_kill=m[3], rc=int(m[4]))
    docker_rc = next((int(l[10:]) for l in lines if l.startswith('docker-rc=')), None)
    summ = [l for l in lines if summary_re.match(l)]
    last = summ[-1].strip('= ') if summ else 'NO SUMMARY'
    rc = shard.get('rc', docker_rc)
    if rc != 0 or not summ:
        bad += 1
    for k, what in re.findall(r'(\d+) (passed|failed|skipped|errors?|xfailed|xpassed|deselected|subtests passed|subtests failed)', last):
        tot[what] = tot.get(what, 0) + int(k)
    peak = shard.get('peak')
    mib = f'{int(peak) // 1048576} MiB' if peak and peak.isdigit() else 'unavailable'
    if peak and peak.isdigit():
        peaks.append((int(peak), i))
    print(f'shard {i} ({files} files): {last} — runner rc={rc} docker rc={docker_rc} peak={mib}')
    oom, kills = shard.get('oom', ''), shard.get('oom_kill', '')
    if oom.isdigit() and int(oom) > 0:
        print(f'shard {i}: KILLED BY ITS MEMORY LIMIT (PLATURUM_TEST_MEMORY={limit or "none"}): the container hit it {oom} time(s), '
              f'{kills} process(es) killed — a memory verdict, not a test verdict')
    elif kills.isdigit() and int(kills) > 0:
        print(f'shard {i}: the OOM killer killed {kills} process(es); the source is not established (not the container\'s own '
              f'limit) — a memory verdict, not a test verdict')
    elif not shard:
        cause = 'killed, cause not established' if docker_rc == 137 else 'the container printed no counters'
        print(f'shard {i}: memory counters unavailable ({cause})')
for l in sorted({l for i in range(n) for l in open(f'{rundir}/shard-{i}.log', errors='replace').read().splitlines()
                 if l.startswith(('FAILED', 'ERROR', 'SUBFAILED'))})[:60]:
    print(l[:220])
print('SUM ' + ' '.join(f'{k}={v}' for k, v in sorted(tot.items())))
if peaks:
    mx = max(peaks)
    print(f'PEAK max={mx[0] // 1048576} MiB (shard {mx[1]}) sum={sum(p for p, _ in peaks) // 1048576} MiB over {len(peaks)} of {n} containers')
sys.exit(1 if bad else 0)
PY
rc=$?
[ "$left" = yes ] && rc=1
exit "$rc"
