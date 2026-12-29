#!/usr/bin/env bash
# run-tests.sh — THE entry point of the wallet's Python test suite on this machine (Docker, no network), through the
# project's test queue (scripts/test-lock, the project's own copy of the wrapper) — called by make -C contrib/platurum/tests.
#
#   run-tests.sh full  [--ref REF] [--out DIR] [--shards N]     the whole `tests/` in N containers (at most SHARD_CAP)
#   run-tests.sh files [--ref REF] [--out DIR] [--shards N] <path>…   the given test files, dirs or node ids, in up to
#                                                               FILES_SHARD_CAP containers (one path never splits)
#
#   --ref REF   test a commit (git archive REF); default: the checkout holding this script as it is now — HEAD + the
#               working diff + untracked files under electrum, tests, contrib (a snapshot taken at the call: a run that
#               waits in the queue tests what its caller had)
#   --out DIR   where the run's directory goes (logs, shard lists, run.events); default: a new mktemp -d under $TMPDIR.
#               A DIR a live run is using is refused.
#   --shards N  fewer containers: min(N, the mode's cap) — it can only lower the cap
#   PLATURUM_TEST_MEMORY=<size>  (environment, e.g. 3g) ADDS a memory limit to every container — it only tightens;
#               it stays in a session's environment and binds every later run of that session
#   PLATURUM_LOCK, PLATURUM_LOCK_WAIT  the heavy-work lock and its wait (heavy-lock.sh)
#
# Order (shared-machine-tests TEST-LOCK.md laws 5, 9): refuse a caller holding the heavy-work lock → snapshot →
# `full` only: wait until the heavy-work lock is free, holding nothing → the project's test queue (scripts/test-lock,
# ONCE) → `full` only: the heavy-work lock (at most 3600 s, while holding the queue) → run-shards.sh (the leaf).
# This script stays the parent of the queued run: it forwards INT/TERM/HUP and removes the snapshot when the leaf
# never started (a refusal, a timeout, a cancel while waiting); once the leaf has started, the leaf owns the copies.
# Exit code: the run's (0 = every container's test runner passed), 75 with a "REFUSED" line when no test started,
# 2 for a usage error, 128+signal for a cancel before the queue.
set -u

# The cap of the run's EFFECTIVE parallelism (TEST-LOCK.md law 8): one container per shard, one test-runner process each
# (no pytest-xdist in the image). Kept from the evidence-folder tools that ran the suite before (12); measured with
# this entry on 3ef699470 + this change, 04.12.2026, 12 containers: the largest container's memory.peak 1455 MiB, the
# sum of the 12 peaks 6707 MiB (an upper bound of the run: the peaks are not simultaneous), the longest 21 min; host
# 125 GB, no swap. No memory budget for one test run is decided yet (the owner's), so the cap stays where it was and
# no per-container limit is set; PLATURUM_TEST_MEMORY can add one.
SHARD_CAP=12
# The cap of a `files` run. It takes the project's queue but not the heavy-work lock, so it stays small: a third of the
# full run's. Requests of several tracks waited over an hour behind single-container runs of fifteen minutes each on a
# host with 48 cores and a load of 4 (29.12.2026).
FILES_SHARD_CAP=4

here=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
repo=$(git -C "$here" rev-parse --show-toplevel) || { echo "run-tests: $here is not inside a git work tree" >&2; exit 2; }

usage() {
  sed -n '4,6p' "$here/run-tests.sh" >&2
  echo "run-tests: $1" >&2
  exit 2
}
refuse() {
  printf 'PLATURUM-TESTS REFUSED: %s\n' "$1" >&2
  exit 75
}

mode=${1:-}
case "$mode" in full | files) shift ;; *) usage "give full or files" ;; esac
[ "$mode" = full ] && cap=$SHARD_CAP || cap=$FILES_SHARD_CAP
ref='' out='' shards=$cap paths=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --ref) [ "$#" -ge 2 ] || usage "--ref needs a value"; ref=$2; shift ;;
    --out) [ "$#" -ge 2 ] || usage "--out needs a value"; out=$2; shift ;;
    --shards) [ "$#" -ge 2 ] || usage "--shards needs a value"; shards=$2; shift ;;
    --) shift; paths+=("$@"); break ;;
    -*) usage "unknown option $1" ;;
    *) paths+=("$1") ;;
  esac
  shift
done
[[ $shards =~ ^[0-9]+$ ]] && [ "$shards" -ge 1 ] || usage "--shards must be a whole number >= 1, got '$shards'"
[ "$shards" -gt "$cap" ] && shards=$cap
if [ "$mode" = full ]; then
  [ "${#paths[@]}" -eq 0 ] || usage "full takes no paths (files does)"
else
  [ "${#paths[@]}" -gt 0 ] || usage "files needs at least one test path"
  for p in "${paths[@]}"; do
    case "$p" in /* | *..*) usage "test paths are relative to the repository's top, without '..': $p" ;; esac
  done
fi
if [ -n "${PLATURUM_TEST_MEMORY:-}" ] && ! [[ $PLATURUM_TEST_MEMORY =~ ^[1-9][0-9]*[bkmgBKMG]?$ ]]; then
  usage "PLATURUM_TEST_MEMORY must be a docker size such as 3g or 512m, got '$PLATURUM_TEST_MEMORY'"
fi
if [ -n "$ref" ]; then
  commit=$(git -C "$repo" rev-parse --verify --quiet "$ref^{commit}") || usage "not a commit in $repo: $ref"
fi

# A caller holding the heavy-work lock would invert the order: refuse before anything is made or waited for.
bash "$here/heavy-lock.sh" check || exit $?

# The run's directory: its own, under a DIR that no live run is using (a non-blocking lock: it never waits).
if [ -z "$out" ]; then
  out=$(mktemp -d "${TMPDIR:-/tmp}/platurum-tests.XXXXXX") || refuse "cannot create a run directory under ${TMPDIR:-/tmp}"
else
  out=$(realpath -m -- "$out")
  mkdir -p -- "$out" || refuse "cannot create --out $out"
fi
exec {out_fd}>>"$out/.run.lock" || refuse "cannot open $out/.run.lock"
flock -n "$out_fd" || refuse "--out $out is used by a live run; give another directory — no test started"
run="run-$(date +%Y%m%d-%H%M%S)-$$"
rundir=$out/$run
snap=$rundir/copies/0
mkdir -p -- "$snap"
echo "run-tests: $mode run $run, directory $rundir" >&2

# --- from here on this script owns the snapshot until the leaf says it started (run.events: leaf-started)
child=''
in_queue=no
cancel=''
on_signal() {
  if [ "$in_queue" = yes ]; then
    kill -s "$1" "$child" 2>/dev/null   # the wrapper forwards it to the whole run
  else
    cancel=$1
    if [ -n "$child" ]; then pkill -TERM -P "$child" 2>/dev/null; kill -TERM "$child" 2>/dev/null; fi
  fi
}
trap 'on_signal INT' INT
trap 'on_signal TERM' TERM
trap 'on_signal HUP' HUP
on_exit() {
  grep -qs '^leaf-started ' "$rundir/run.events" || rm -rf -- "${rundir:?}/copies"
}
trap on_exit EXIT

# Every long step runs as a background child + wait: bash runs a trap only after a FOREGROUND command returns.
step() {
  "$@" &
  child=$!
  while :; do
    wait "$child"; rc=$?
    kill -0 "$child" 2>/dev/null || break
  done
  child=''
  if [ -n "$cancel" ]; then
    case $cancel in INT) exit 130 ;; TERM) exit 143 ;; *) exit 129 ;; esac
  fi
  return "$rc"
}

snapshot() {
  set -e
  if [ -n "$ref" ]; then
    git -C "$repo" archive "$commit" | tar -x -C "$snap"
    echo "run-tests: snapshot of $commit" >&2
    exit 0
  fi
  git -C "$repo" archive HEAD | tar -x -C "$snap"
  git -C "$repo" diff HEAD --binary > "$rundir/working.patch"
  if [ -s "$rundir/working.patch" ]; then
    (cd "$snap" && GIT_CEILING_DIRECTORIES="$(dirname "$snap")" git apply "$rundir/working.patch")
  fi
  git -C "$repo" ls-files --others --exclude-standard -z -- electrum tests contrib \
    | (cd "$repo" && xargs -0 -r cp --parents -t "$snap")
  set +e
  # every changed or untracked file is in the snapshot as it is in the tree, every deleted one is absent
  git -C "$repo" diff HEAD --name-only --diff-filter=d -z | (cd "$repo" && xargs -0 -r -I{} cmp -s "{}" "$snap/{}") \
    || { echo "run-tests: the snapshot differs from the tree" >&2; exit 1; }
  git -C "$repo" ls-files --others --exclude-standard -z -- electrum tests contrib \
    | (cd "$repo" && xargs -0 -r -I{} cmp -s "{}" "$snap/{}") \
    || { echo "run-tests: an untracked file differs in the snapshot" >&2; exit 1; }
  git -C "$repo" diff HEAD --name-only --diff-filter=D -z | (cd "$snap" && xargs -0 -r -I{} sh -c '! test -e "$1"' sh {}) \
    || { echo "run-tests: a deleted file is still in the snapshot" >&2; exit 1; }
  echo "run-tests: snapshot of $(git -C "$repo" rev-parse --short HEAD) + the working tree" >&2
}
step snapshot || refuse "the snapshot of the tree failed (the line above) — no test started"

# The shard plan: test files of the snapshot (`files`: the given paths, each once), biggest first, each to the lightest
# shard; empty shards are dropped (the runner with no file argument would run everything).
if [ "$mode" = files ]; then
  for p in "${paths[@]}"; do
    [ -e "$snap/${p%%::*}" ] || { echo "run-tests: ${p%%::*} is not in the snapshot — no test started" >&2; exit 2; }
  done
fi
python3 -I - "$snap" "$shards" "$rundir" "${paths[@]}" <<'PY' || refuse "no shard plan (no test file under tests/ of the snapshot) — no test started"
import os, sys
root, n, out, given = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4:]


def tests_under(top):
    if os.path.isfile(top):
        return [top]
    return [os.path.join(base, f) for base, _dirs, names in os.walk(top) for f in names
            if f.startswith('test_') and f.endswith('.py')]


if given:
    files = [(sum(map(os.path.getsize, tests_under(os.path.join(root, rel.split('::')[0])))), rel)
             for rel in dict.fromkeys(given)]
else:
    files = [(os.path.getsize(p), os.path.relpath(p, root)) for p in tests_under(os.path.join(root, 'tests'))]
shards = [[0, []] for _ in range(n)]
for size, rel in sorted(files, reverse=True):
    s = min(shards, key=lambda x: x[0])
    s[0] += size
    s[1].append(rel)
used = [rels for _size, rels in shards if rels]
for i, rels in enumerate(used):
    with open(os.path.join(out, f'shard-{i}.files'), 'w') as fh:
        fh.write('\n'.join(sorted(rels)) + '\n')
print(f'run-tests: {len(files)} test files in {len(used)} shards', file=sys.stderr)
if not used:
    sys.exit(1)
PY

if [ "$mode" = full ]; then
  step bash "$here/heavy-lock.sh" prewait || exit $?
  leaf=(bash "$here/heavy-lock.sh" run -- bash "$here/run-shards.sh" "$rundir")
else
  leaf=(bash "$here/run-shards.sh" "$rundir")
fi

# The queued run, ONCE. An async child of a script starts with INT ignored; `trap -` gives it a normal Ctrl-C.
( trap - INT QUIT; exec "$repo/scripts/test-lock" "${leaf[@]}" ) &
child=$!
in_queue=yes
while :; do
  wait "$child"; rc=$?
  kill -0 "$child" 2>/dev/null || break
done
exit "$rc"
