#!/usr/bin/env bash
# run-regtest.sh — the entry of the REGTEST tier (BR-509): Electrum's own regtest suite (tests/regtest.py, driving
# tests/regtest/regtest.sh: channels, breach, justice, HTLC sweeps, watchtower, swaps, JIT, Platurum's channel watch) in
# ONE Docker container of the pinned stand image, through the project's test queue and the heavy-work lock. Called by
# `make -C contrib/platurum/tests regtest`. Not part of test-full: a rare tier — before a release, and after changes
# to channels, watchers or swaps.
#
#   run-regtest.sh [--cases "<tokens>"] [--out DIR] [--not-for-fork skip|run] [--case-timeout S]
#
#   --cases         space/comma separated classes, test names or <Class>::<test> of tests/regtest.py; default all
#   --out DIR       where the run's directory goes; default a new mktemp -d under $TMPDIR. A DIR a live run uses is
#                   refused.
#   --not-for-fork  skip (default): the scenarios of not-for-fork.txt are reported SKIP-for-fork with their reason;
#                   run: they run too (and are still labelled)
#   --case-timeout  the deadline of ONE scenario, seconds (default 1200): a hang ends there and is reported as a FAIL
#
# The tree tested: the checkout holding this script as it is now — HEAD + the working diff + untracked files under
# electrum, tests, contrib (a snapshot taken at the call: a run that waits in the queue tests what its caller had).
# Order (shared-machine-tests TEST-LOCK.md laws 5, 9): refuse a caller holding the heavy-work lock → snapshot → wait
# until the heavy-work lock is free, holding nothing → the test queue (scripts/test-lock, ONCE) → the heavy-work lock
# (at most 3600 s, while holding the queue) → leaf.sh (one container) → the table on stdout.
# Exit code: 0 = no scenario FAILED; 1 = a FAIL (or a container left); 3 = the stand did not come up; 2 = usage;
# 75 with a "REFUSED" line = nothing started; 128+signal = cancelled.
set -u

here=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
tests=$(dirname "$here")
repo=$(git -C "$here" rev-parse --show-toplevel) || { echo "run-regtest: $here is not inside a git work tree" >&2; exit 2; }

usage() {
  sed -n '7,7p' "$here/run-regtest.sh" >&2
  echo "run-regtest: $1" >&2
  exit 2
}
refuse() {
  printf 'PLATURUM-TESTS REFUSED: %s\n' "$1" >&2
  exit 75
}

cases='' out='' nff=skip case_timeout=1200
while [ "$#" -gt 0 ]; do
  case "$1" in
    --cases) [ "$#" -ge 2 ] || usage "--cases needs a value"; cases=$2; shift ;;
    --out) [ "$#" -ge 2 ] || usage "--out needs a value"; out=$2; shift ;;
    --not-for-fork) [ "$#" -ge 2 ] || usage "--not-for-fork needs a value"; nff=$2; shift ;;
    --case-timeout) [ "$#" -ge 2 ] || usage "--case-timeout needs a value"; case_timeout=$2; shift ;;
    *) usage "unknown argument $1" ;;
  esac
  shift
done
case "$nff" in skip | run) ;; *) usage "--not-for-fork is skip or run, got '$nff'" ;; esac
[[ $case_timeout =~ ^[1-9][0-9]*$ ]] || usage "--case-timeout must be whole seconds, got '$case_timeout'"
[[ $cases =~ ^[A-Za-z0-9_:,\ ]*$ ]] || usage "--cases takes class and test names only, got '$cases'"
if [ -n "${PLATURUM_TEST_MEMORY:-}" ] && ! [[ $PLATURUM_TEST_MEMORY =~ ^[1-9][0-9]*[bkmgBKMG]?$ ]]; then
  usage "PLATURUM_TEST_MEMORY must be a docker size such as 3g or 512m, got '$PLATURUM_TEST_MEMORY'"
fi

bash "$tests/heavy-lock.sh" check || exit $?

if [ -z "$out" ]; then
  out=$(mktemp -d "${TMPDIR:-/tmp}/platurum-regtest.XXXXXX") || refuse "cannot create a run directory under ${TMPDIR:-/tmp}"
else
  out=$(realpath -m -- "$out")
  mkdir -p -- "$out" || refuse "cannot create --out $out"
fi
exec {out_fd}>>"$out/.run.lock" || refuse "cannot open $out/.run.lock"
flock -n "$out_fd" || refuse "--out $out is used by a live run; give another directory — nothing started"
run="regtest-$(date +%Y%m%d-%H%M%S)-$$"
rundir=$out/$run
snap=$rundir/copies/0
mkdir -p -- "$snap"
echo "run-regtest: run $run, directory $rundir" >&2

child=''
in_queue=no
cancel=''
on_signal() {
  if [ "$in_queue" = yes ]; then
    kill -s "$1" "$child" 2>/dev/null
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

# the same snapshot as run-tests.sh's default (HEAD + the working diff + untracked files under electrum, tests, contrib)
snapshot() {
  set -e
  git -C "$repo" archive HEAD | tar -x -C "$snap"
  git -C "$repo" diff HEAD --binary > "$rundir/working.patch"
  if [ -s "$rundir/working.patch" ]; then
    (cd "$snap" && GIT_CEILING_DIRECTORIES="$(dirname "$snap")" git apply "$rundir/working.patch")
  fi
  git -C "$repo" ls-files --others --exclude-standard -z -- electrum tests contrib \
    | (cd "$repo" && xargs -0 -r cp --parents -t "$snap")
  set +e
  git -C "$repo" diff HEAD --name-only --diff-filter=d -z | (cd "$repo" && xargs -0 -r -I{} cmp -s "{}" "$snap/{}") \
    || { echo "run-regtest: the snapshot differs from the tree" >&2; exit 1; }
  local dirty=''
  [ -s "$rundir/working.patch" ] && dirty=' + the working diff'
  echo "$(git -C "$repo" rev-parse --short HEAD)$dirty" > "$rundir/tree"
  echo "run-regtest: snapshot of $(cat "$rundir/tree")" >&2
}
step snapshot || refuse "the snapshot of the tree failed (the line above) — nothing started"
[ -f "$snap/tests/regtest.py" ] && [ -f "$snap/tests/regtest/regtest.sh" ] || refuse "tests/regtest.py is not in the snapshot — nothing started"
# the container runs the snapshot's runner (leaf.sh mounts it), so a runner file git cannot see is missing here too
[ -f "$snap/contrib/platurum/tests/regtest/driver.py" ] && [ -x "$snap/contrib/platurum/tests/regtest/stand-ins/screen" ] \
  || refuse "the runner (contrib/platurum/tests/regtest/driver.py, stand-ins/screen executable) is not in the snapshot — nothing started"

step bash "$tests/heavy-lock.sh" prewait || exit $?

( trap - INT QUIT
  exec "$repo/scripts/test-lock" bash "$tests/heavy-lock.sh" run -- \
    bash "$here/leaf.sh" "$rundir" "$cases" "$nff" "$case_timeout" ) &
child=$!
in_queue=yes
while :; do
  wait "$child"; rc=$?
  kill -0 "$child" 2>/dev/null || break
done
exit "$rc"
