#!/usr/bin/env bash
# test-lock-cell.sh — the proving cell of this project's PART of the test queue (shared-machine-tests TEST-LOCK.md,
# "Adopting it in a project", step 6). scripts/test-lock is the project's UNCHANGED copy of the reference wrapper: its own
# properties (two runs, the timeout, fd 9, re-entry, the run tree, cancels with a competitor waiting, the memory ceiling,
# another queue) are the reference's regression and are NOT proved again here. What is: the copy RUNS without any skill
# and without Claude Code, through the queue (W); the ROUTES of the real entry points with a stub runner (each reaches its
# runner through the copy, nothing reaches one around it); the effective caps; the project's OWN cleanup of its
# containers (law 6, "Runners inside containers"); the heavy-work RESOURCE lock its entry takes (law 9).
# Runs on the HOST (systemd --user, flock, docker; the image electrum-m3-qml:6.10, no network) and only through
# `make -C contrib/platurum/tests test-lock-cell` — inside the project's queue; it refuses outside it. It lives outside
# tests/, so the containerised suite never collects it.
#
# Every inner run uses TEMPORARY lock files in the cell's temp directory: fixture repositories carry copies of the
# product files with only the copy's `lock=` line changed, and PLATURUM_LOCK / PLATURUM_LOCK_WAIT point the heavy-work
# lock at a temp file with a short wait. The real queue and the real heavy-work lock are never opened by an inner run.
# The routes, caps and lock rows start their runs with a stub `docker` first on PATH (it records how the leaf starts a
# container and starts none); the cleanup rows use the real Docker with fake tests: ok, wait (passes after a pause),
# failslow, slow (ignores INT and TERM, ends by itself after a bounded pause).
# Cells print PASS/FAIL; the exit code is 0 only if every cell passed. PLATURUM_TESTLOCK_FLIP=1 replaces every expected
# value with a wrong one: every cell must fail (proof that each assertion can fail at all).
set -u

here=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
repo=$(git -C "$here" rev-parse --show-toplevel)
if [ -z "${TEST_LOCK_HELD:-}" ]; then
  echo "test-lock-cell: run it through make -C contrib/platurum/tests test-lock-cell (the project's test queue)" >&2
  exit 75
fi
image=electrum-m3-qml:6.10
docker image inspect "$image" > /dev/null 2>&1 || { echo "test-lock-cell: cannot run: no image $image" >&2; exit 2; }

T=$(mktemp -d "${TMPDIR:-/tmp}/platurum-testlock-cell.XXXXXX")
mkdir -p "$T"/{io,out,tmp,stub}
export TMPDIR=$T/tmp
export PLATURUM_LOCK=$T/heavy.lock PLATURUM_LOCK_WAIT=10
unset PLATURUM_TEST_MEMORY
Q=$T/q.lock
: > "$Q"; : > "$PLATURUM_LOCK"
QID=$(readlink -f -- "$Q" | sha256sum | cut -c1-12)   # the queue's id computed here, independently of the wrapper
# Every scope this cell stops is named tl-$QID-* (its finish, K1): the id of the cell's OWN temporary queue. It must not be the
# id of the queue the cell runs in (the project's), or that cleanup could reach real runs — refuse before anything.
if [ -z "${TEST_LOCK_QUEUE_ID:-}" ] || [ "$QID" = "$TEST_LOCK_QUEUE_ID" ]; then
  echo "test-lock-cell: the temporary queue's id $QID is not distinct from the project's queue (${TEST_LOCK_QUEUE_ID:-unknown}): refusing" >&2
  rm -rf -- "$T"; exit 2
fi
STAND=platurum-testlock-cell-stand-$$
BG=()
unbg() {   # PID: reaped — it may belong to anyone now; finish() never signals it
  local p keep=()
  for p in "${BG[@]}"; do [ "$p" = "$1" ] || keep+=("$p"); done
  BG=("${keep[@]}")
}

finish() {
  local p ids
  trap '' INT TERM HUP
  for p in "${BG[@]}"; do kill -KILL -- "-$p" 2>/dev/null; kill -KILL "$p" 2>/dev/null; done
  # only the scopes and containers of THIS cell's temp queue
  systemctl --user list-units --all --type=scope --plain --no-legend "tl-$QID-*.scope" 2>/dev/null \
    | awk 'NF {print ($1 == "●" ? $2 : $1)}' | while read -r u; do systemctl --user kill --signal=KILL "$u" 2>/dev/null; done
  ids=$(docker ps -aq --filter "label=platurum-tests.queue=$QID"; docker ps -aq --filter "name=^$STAND\$")
  # shellcheck disable=SC2086
  [ -z "$ids" ] || docker rm -f $ids > /dev/null 2>&1
  rm -rf -- "$T"
}
trap finish EXIT
trap 'exit 130' INT TERM HUP

PASS=0 FAIL=0
ok_eq() {   # ID description got expected
  local exp=$4
  [ -n "${PLATURUM_TESTLOCK_FLIP:-}" ] && exp="FLIPPED[$4]"
  if [ "$3" = "$exp" ]; then
    PASS=$((PASS + 1)); echo "PASS $1 $2"
  else
    FAIL=$((FAIL + 1)); echo "FAIL $1 $2: got [$3], expected [$exp]"
  fi
}
# a hang guard, not an assertion: polls a condition, prints yes or timeout
waitfor() {   # seconds command…
  local s=$1 i; shift
  for ((i = 0; i < s * 5; i++)); do "$@" && { echo yes; return 0; }; sleep 0.2; done
  echo timeout; return 1
}
has() { grep -qs -- "$2" "$1"; }
cnt() { grep -cs -- "$2" "$1"; }
absent() { [ -e "$1" ] && echo present || echo absent; }
rundir_of() { ls -d "$1"/run-* 2>/dev/null | head -n 1; }
ev_time() { awk -v k="$2" '$1 == k {print $NF; exit}' "$1/run.events" 2>/dev/null; }
events_of() { local d; d=$(rundir_of "$1"); [ -n "$d" ] && [ -e "$d/run.events" ] && echo present || echo absent; }
snapshots_of() { find "$1" -mindepth 2 -maxdepth 2 -name copies 2>/dev/null | wc -l; }
run_label() { awk '$1 == "labels" {print $3; exit}' "$(rundir_of "$1")/run.events" 2>/dev/null; }
containers_of_run() { docker ps -aq --filter "label=platurum-tests.run=$1" | grep -c .; }
container_up() { [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = true ]; }
started_in() { local d; d=$(rundir_of "$1"); [ -n "$d" ] && has "$d/run.events" '^containers-started '; }
heavy_free() { flock -n "$PLATURUM_LOCK" true; echo $?; }
queue_free() { flock -n "$Q" true; echo $?; }
before() { [ -n "$1" ] && [ -n "$2" ] && [ "$1" -lt "$2" ] && echo yes || echo no; }   # $1 < $2 (ns)
# the LEAF itself — anchored: the wrapper's and the guard's command lines end with the same words
leaf_pid() { pgrep -f "^bash [^ ]*/run-shards\.sh $(rundir_of "$1")\$" | head -n 1; }

# a background run in its own process group; $! is its pid = its group id
bg() {   # name command…
  local name=$1; shift
  ( trap - INT QUIT; exec setsid "$@" ) > "$T/io/$name.out" 2> "$T/io/$name.err" &
  BG+=($!)
  eval "PID_$name=$!"
}
wrc() { wait "$2"; eval "$1=\$?"; unbg "$2"; }   # VAR PID: the exit code of a background run (in THIS shell)
# a holder of a lock, outside every run, in its own process group (killing flock alone would leave its child holding)
hold() {   # var lock seconds [release-time file]
  ( trap - INT QUIT; exec setsid flock "$2" bash -c 'sleep "$1"; [ -z "$2" ] || date +%s%N > "$2"' sh "$3" "${4:-}" ) &
  BG+=($!)
  eval "$1=$!"
  waitfor 10 bash -c '! flock -n "$1" true' sh "$2" > /dev/null
}
unhold() { kill -TERM -- "-$1" 2>/dev/null; wait "$1" 2>/dev/null; unbg "$1"; }

# --- the stub runner: a `docker` that records how the leaf starts a container and starts none
cat > "$T/stub/docker" <<'STUB'
#!/usr/bin/env bash
case "${1:-}" in
  run)
    shift; mem=none lrun='' lq='' mount=''
    while [ "$#" -gt 0 ]; do
      case $1 in
        --label) case $2 in platurum-tests.run=*) lrun=${2#*=} ;; platurum-tests.queue=*) lq=${2#*=} ;; esac; shift 2 ;;
        --memory) mem=$2; shift 2 ;;
        -v) mount=${2%:/src}; shift 2 ;;
        electrum-m3-qml:*) shift; break ;;
        *) shift ;;
      esac
    done
    heavy=$(flock -n "$PLATURUM_LOCK" true 2>/dev/null; echo $?)
    broken=$(grep -c 'assert 1 == 2' "$mount/tests/test_ok.py" 2>/dev/null)
    printf 'run held=%s run_id=%s queue_id=%s label_run=%s label_queue=%s heavy=%s mem=%s broken=%s\n' \
      "${TEST_LOCK_HELD:-none}" "${TEST_LOCK_RUN_ID:-none}" "${TEST_LOCK_QUEUE_ID:-none}" "$lrun" "$lq" "$heavy" "$mem" \
      "${broken:-none}" >> "$STUB_DOCKER_LOG"
    [ -z "${STUB_DOCKER_SLEEP:-}" ] || sleep "$STUB_DOCKER_SLEEP"
    echo "1 passed in 0.01s"
    echo "PLATURUM-SHARD peak=1048576 oom=0 oom_kill=0 pytest_rc=0"
    ;;
esac
exit 0
STUB
chmod +x "$T/stub/docker"
STUBPATH=$T/stub:$PATH
export STUB_DOCKER_LOG=$T/stub.log
stubbed() { env PATH="$STUBPATH" "$@"; }   # a command whose `docker` is the stub
runs_in() { grep -c '^run ' "$1" 2>/dev/null; }

# --- fixtures: repositories with copies of the product files; only the copy's literal differs
declare -A TESTS=(
  [ok]='def test_ok():
    import time; time.sleep(1)'
  [wait]='def test_wait():
    import time; time.sleep(8)'
  [failslow]='def test_failslow():
    import time; time.sleep(8)
    assert 1 == 2'
  [slow]='import signal, time
def test_slow():
    signal.signal(signal.SIGINT, signal.SIG_IGN); signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(90)'
)
mkfix() {   # dir test-names…
  local d=$1 t; shift
  mkdir -p "$d/scripts" "$d/contrib/platurum/tests" "$d/tests"
  sed "s|^lock=/tmp/platurum-tests.lock |lock=$Q |" "$repo/scripts/test-lock" > "$d/scripts/test-lock"
  chmod +x "$d/scripts/test-lock"
  for f in run-tests.sh run-shards.sh heavy-lock.sh Makefile; do cp -p "$here/$f" "$d/contrib/platurum/tests/$f"; done
  for t in "$@"; do
    case $t in c[0-9]*) printf 'def test_%s():\n    pass\n' "$t" > "$d/tests/test_$t.py" ;;
               *) printf '%s\n' "${TESTS[$t]}" > "$d/tests/test_$t.py" ;; esac
  done
  git -C "$d" init -q && git -C "$d" add -A && git -C "$d" -c user.name=cell -c user.email=cell@localhost commit -qm fixture
}
F=$T/fix
mkfix "$F/ok" ok
mkfix "$F/wait" wait
mkfix "$F/failslow" failslow
mkfix "$F/slow" slow
mkfix "$F/c13" c01 c02 c03 c04 c05 c06 c07 c08 c09 c10 c11 c12 c13
rt() { echo "$F/$1/contrib/platurum/tests/run-tests.sh"; }

# an unlabelled container that is not part of any run (a regtest stand's stand-in): it must survive everything below
docker run -d --name "$STAND" --network none --user "$(id -u):$(id -g)" "$image" sleep 3600 > /dev/null

# ================= L: the shipped value =================
ok_eq L1 "the cell runs inside the project's queue: TEST_LOCK_HELD is the committed literal" "$TEST_LOCK_HELD" /tmp/platurum-tests.lock

# ================= W: the tests RUN without any skill and without Claude Code (BR-423, the owner's item 3) =================
# The fixture's copy (the product file, only its literal on the temp queue) in a CLEAN environment: env -i, an empty HOME,
# no CLAUDE_CONFIG_DIR / CODEX_HOME / SHARED_MACHINE_TESTS_SKILL_DIR, called from outside any checkout. Only what a
# plain login has besides: PATH, TMPDIR, XDG_RUNTIME_DIR (systemd --user, for tree mode), and the cell's own held queue.
bare() {   # bare <out-name> <command…>: the copy in that environment, stdout/stderr to $T/io/<out-name>.{out,err}
  local name=$1 home; shift
  home=$(mktemp -d)
  ( cd "$home" && env -i HOME="$home" PATH="$PATH" TMPDIR="$TMPDIR" ${XDG_RUNTIME_DIR:+XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR"} \
      TEST_LOCK_HELD="$TEST_LOCK_HELD" ${TEST_LOCK_WAIT_BARE:+TEST_LOCK_WAIT="$TEST_LOCK_WAIT_BARE"} \
      "$F/ok/scripts/test-lock" "$@" ) > "$T/io/$name.out" 2> "$T/io/$name.err"
}
bare w1 sh -c 'echo ok; flock -n "$1" true; echo "competitor=$?"; echo "held=$TEST_LOCK_HELD"' sh "$Q"; rc=$?
ok_eq W1 "the copy runs the runner with no skill and no Claude Code in reach: ok, rc 0, inside the queue (a competing flock on it is refused)" \
  "$rc $(tr '\n' ' ' < "$T/io/w1.out")" "0 ok competitor=1 held=/tmp/platurum-tests.lock:$Q "
hold HW "$Q" 2 "$T/w2.rel"
TEST_LOCK_WAIT_BARE=30 bare w2 sh -c 'echo ok; date +%s%N'; rc=$?
wrc rc_hw "$HW"
ok_eq W2 "the same, with the queue held: it waits (its busy line), then runs after the holder released" \
  "$rc $(cnt "$T/io/w2.err" '^test queue busy') $(sed -n 1p "$T/io/w2.out") $(before "$(cat "$T/w2.rel" 2>/dev/null)" "$(sed -n 2p "$T/io/w2.out")")" \
  "0 1 ok yes"
hold HW "$Q" 30
TEST_LOCK_WAIT_BARE=1 bare w3 sh -c 'echo ok'; rc=$?
unhold "$HW"
ok_eq W3 "the same, the queue held past the wait: its refusal line, rc 75, the runner never started" \
  "$rc $(cnt "$T/io/w3.err" '^TEST-LOCK REFUSED: the queue was not free within 1s') $(cnt "$T/io/w3.out" '^ok$')" \
  "75 1 0"

# ================= R: the routes of the real entry points, with the stub runner =================
: > "$STUB_DOCKER_LOG"
stubbed make -C "$F/c13/contrib/platurum/tests" test-full SHARDS=3 OUT="$T/out/r1" > "$T/io/r1.out" 2>&1; rc=$?
ok_eq R1 "make test-full: every container is started inside the queue (held = the project's + the fixture's), labelled with the wrapper's ids (queue id = this cell's own sha of the lock), under the heavy-work lock" \
  "$rc $(runs_in "$STUB_DOCKER_LOG") $(grep -c "^run held=/tmp/platurum-tests.lock:$Q run_id=\(\S*\) queue_id=$QID label_run=\1 label_queue=$QID heavy=1 " "$STUB_DOCKER_LOG")" \
  "0 3 3"
: > "$STUB_DOCKER_LOG"
stubbed make -C "$F/ok/contrib/platurum/tests" test-files FILES=tests/test_ok.py OUT="$T/out/r2" > "$T/io/r2.out" 2>&1; rc=$?
ok_eq R2 "make test-files: one container, inside the queue, with the wrapper's ids, WITHOUT the heavy-work lock" \
  "$rc $(runs_in "$STUB_DOCKER_LOG") $(grep -c "^run held=/tmp/platurum-tests.lock:$Q run_id=\(\S*\) queue_id=$QID label_run=\1 label_queue=$QID heavy=0 " "$STUB_DOCKER_LOG")" \
  "0 1 1"
# the REAL release Makefile beside the fixture's copy and heavy-lock.sh; release-key.sh is a stub that records where it ran
mkdir -p "$F/ok/contrib/platurum/release"
cp -p "$repo/contrib/platurum/release/Makefile" "$F/ok/contrib/platurum/release/Makefile"
printf '%s\n' 'printf "%s %s %s\n" "${TEST_LOCK_HELD:-none}" "$*" "$(flock -n "$PLATURUM_LOCK" true; echo $?)" >> "$CANARY"' \
  > "$F/ok/contrib/platurum/release/release-key.sh"
CANARY=$T/r3.canary make -C "$F/ok/contrib/platurum/release" selftest > "$T/io/r3.out" 2>&1; rc=$?
ok_eq R3 "make selftest (release): release-key.sh selftest runs once, inside the project's queue, under the heavy-work lock" \
  "$rc $(cat "$T/r3.canary" 2>/dev/null)" "0 /tmp/platurum-tests.lock:$Q selftest 1"
mkdir -p "$T/out/r4"
env -u TEST_LOCK_HELD -u TEST_LOCK_RUN_ID -u TEST_LOCK_QUEUE_ID bash "$F/ok/contrib/platurum/tests/run-shards.sh" "$T/out/r4" \
  > /dev/null 2> "$T/io/r4.err"; rc=$?
ok_eq R4 "nothing reaches a runner around the copy: the leaf started outside the queue refuses, writes nothing" \
  "$rc $(cnt "$T/io/r4.err" '^PLATURUM-TESTS REFUSED: run-shards.sh runs only inside the test queue') $(absent "$T/out/r4/run.events")" \
  "75 1 absent"

# ================= C: the effective caps =================
: > "$STUB_DOCKER_LOG"; stubbed bash "$(rt c13)" full --shards 99 --out "$T/out/c99" > /dev/null 2>&1; r99=$?; n99=$(runs_in "$STUB_DOCKER_LOG")
: > "$STUB_DOCKER_LOG"; stubbed bash "$(rt c13)" full --out "$T/out/cdef" > /dev/null 2>&1; rdef=$?; ndef=$(runs_in "$STUB_DOCKER_LOG")
: > "$STUB_DOCKER_LOG"; stubbed bash "$(rt c13)" full --shards 2 --out "$T/out/c2" > /dev/null 2>&1; r2=$?; n2=$(runs_in "$STUB_DOCKER_LOG")
stubbed bash "$(rt c13)" full --shards 0 --out "$T/out/c0" > /dev/null 2> "$T/io/c0.err"; r0=$?
ok_eq C1 "the cap: 13 test files, --shards 99 starts 12 containers, no knob 12, --shards 2 starts 2, --shards 0 is refused before anything" \
  "$r99 $n99 $rdef $ndef $r2 $n2 $r0 $(cnt "$T/io/c0.err" '^run-tests: --shards must be') $(snapshots_of "$T/out/c0")" \
  "0 12 0 12 0 2 2 1 0"
: > "$STUB_DOCKER_LOG"
PLATURUM_TEST_MEMORY=64m stubbed bash "$(rt ok)" files --out "$T/out/cm" tests/test_ok.py > /dev/null 2>&1; rm_=$?
stubbed bash "$(rt ok)" files --out "$T/out/cn" tests/test_ok.py > /dev/null 2>&1; rn=$?
PLATURUM_TEST_MEMORY=lots stubbed bash "$(rt ok)" files --out "$T/out/cx" tests/test_ok.py > /dev/null 2> "$T/io/cx.err"; rx=$?
ok_eq C2 "PLATURUM_TEST_MEMORY only ADDS a container limit (none by default); a malformed value is refused before anything" \
  "$rm_ $rn $(sed -n 's/.* mem=\([^ ]*\) .*/\1/p' "$STUB_DOCKER_LOG" | tr '\n' ' ')$rx $(cnt "$T/io/cx.err" '^run-tests: PLATURUM_TEST_MEMORY must be') $(ls "$T/out/cx" 2>/dev/null | grep -c '^run-')" \
  "0 0 64m none 2 1 0"
five='tests/test_c01.py tests/test_c02.py tests/test_c03.py tests/test_c04.py tests/test_c05.py'
files_make() { stubbed make -C "$F/c13/contrib/platurum/tests" test-files FILES="$five" "$@" > /dev/null 2>&1; }
# shellcheck disable=SC2086
: > "$STUB_DOCKER_LOG"; stubbed bash "$(rt c13)" files --shards 99 --out "$T/out/f99" $five > /dev/null 2>&1; r99=$?; n99=$(runs_in "$STUB_DOCKER_LOG")
: > "$STUB_DOCKER_LOG"; files_make OUT="$T/out/fdef"; rdef=$?; ndef=$(runs_in "$STUB_DOCKER_LOG")
: > "$STUB_DOCKER_LOG"; files_make SHARDS=1 OUT="$T/out/f1"; r1=$?; n1=$(runs_in "$STUB_DOCKER_LOG")
: > "$STUB_DOCKER_LOG"; SHARDS=1 files_make OUT="$T/out/fenv"; renv=$?; nenv=$(runs_in "$STUB_DOCKER_LOG")
ok_eq C3 "the cap of a files run: five paths, --shards 99 starts 4 containers; make test-files starts 4, with SHARDS=1 one that has all five, with SHARDS=1 only in the environment 4" \
  "$r99 $n99 $rdef $ndef $r1 $n1 $(cnt "$(rundir_of "$T/out/f1")/shard-0.files" '^tests/test_c0[1-5]\.py$') $renv $nenv" \
  "0 4 0 4 0 1 5 0 4"

# ================= H: the heavy-work RESOURCE lock its entry takes (law 9) =================
flock "$PLATURUM_LOCK" env PATH="$STUBPATH" bash "$(rt ok)" full --out "$T/out/h0a" > /dev/null 2> "$T/io/h0a.err"; r1=$?
flock -o "$PLATURUM_LOCK" env PATH="$STUBPATH" bash "$(rt ok)" files --out "$T/out/h0b" tests/test_ok.py > /dev/null 2> "$T/io/h0b.err"; r2=$?
bash -c 'exec 9>>"$1"; flock 9; shift; exec "$@"' sh "$PLATURUM_LOCK" env PATH="$STUBPATH" bash "$(rt ok)" full --out "$T/out/h0c" > /dev/null 2> "$T/io/h0c.err"; r3=$?
line='^PLATURUM-TESTS REFUSED: this process tree already holds the heavy-work lock'
ok_eq H0 "a caller holding the heavy-work lock (flock cmd / flock -o / fd 9): refused at once, nothing started, the queue untouched" \
  "$r1 $(cnt "$T/io/h0a.err" "$line") $(events_of "$T/out/h0a") $r2 $(cnt "$T/io/h0b.err" "$line") $(events_of "$T/out/h0b") $r3 $(cnt "$T/io/h0c.err" "$line") $(events_of "$T/out/h0c") $(cnt "$T/io/h0a.err" 'test queue busy') $(queue_free)" \
  "75 1 absent 75 1 absent 75 1 absent 0 0"
hold SIB "$PLATURUM_LOCK" 6 "$T/h1.rel"
bg h1 env PATH="$STUBPATH" PLATURUM_LOCK_WAIT=30 bash "$(rt ok)" full --out "$T/out/h1"
waitfor 20 has "$T/io/h1.err" 'before the test queue, which stays free' > /dev/null
stubbed bash "$(rt ok)" files --out "$T/out/h1c" tests/test_ok.py > /dev/null 2> "$T/io/h1c.err"; rc_c=$?
wrc rc_a "$PID_h1"; unhold "$SIB"
ok_eq H1 "a holder of the heavy-work lock makes a full run wait — before the queue, which stays free (another run passes) — and it starts after the release" \
  "$rc_a $(cnt "$T/io/h1.err" 'is busy: waiting up to 30s (before the test queue') $rc_c $(cnt "$T/io/h1c.err" 'test queue busy') $(before "$(cat "$T/h1.rel" 2>/dev/null)" "$(ev_time "$(rundir_of "$T/out/h1")" containers-started)")" \
  "0 1 0 0 yes"
hold SIB "$PLATURUM_LOCK" 20
PLATURUM_LOCK_WAIT=2 stubbed bash "$(rt ok)" full --out "$T/out/h3" > /dev/null 2> "$T/io/h3.err"; rc=$?
ok_eq H3 "the pre-wait's timeout: its own line, nothing started, no snapshot left, the queue free" \
  "$rc $(cnt "$T/io/h3.err" '^PLATURUM-TESTS REFUSED: the heavy-work lock .* was not free within 2s, before the test queue') $(events_of "$T/out/h3") $(snapshots_of "$T/out/h3") $(queue_free)" \
  "75 1 absent 0 0"
unhold "$SIB"
# H4 / H4b: the run passed the pre-wait and waits for the queue; a build takes the heavy-work lock meanwhile
for v in h4 h4b; do
  hold HQ "$Q" 60
  if [ $v = h4 ]; then w=30 hold_s=5; else w=3 hold_s=30; fi
  bg $v env PATH="$STUBPATH" PLATURUM_LOCK_WAIT=$w bash "$(rt ok)" full --out "$T/out/$v"
  waitfor 20 has "$T/io/$v.err" '^test queue busy' > /dev/null
  hold SIB "$PLATURUM_LOCK" "$hold_s" "$T/$v.rel"
  unhold "$HQ"
  eval "wrc rc_$v \"\$PID_$v\""
  if [ $v = h4b ]; then
    stubbed bash "$(rt ok)" files --out "$T/out/h4c" tests/test_ok.py > /dev/null 2> "$T/io/h4c.err"; rc_c=$?
  fi
  unhold "$SIB"
done
ok_eq H4 "a holder takes the heavy-work lock after the pre-wait: the run waits for it inside the queue, starts after the release" \
  "$rc_h4 $(cnt "$T/io/h4.err" 'is busy: waiting up to 30s while holding the test queue') $(before "$(cat "$T/h4.rel" 2>/dev/null)" "$(ev_time "$(rundir_of "$T/out/h4")" containers-started)")" \
  "0 1 yes"
ok_eq H4b "the in-queue timeout: its own line, no shard started, no snapshot left, the queue free right after" \
  "$rc_h4b $(cnt "$T/io/h4b.err" '^PLATURUM-TESTS REFUSED: the heavy-work lock .* was not free within 3s while this run held the test queue') $(events_of "$T/out/h4b") $(snapshots_of "$T/out/h4b") $rc_c $(cnt "$T/io/h4c.err" 'test queue busy')" \
  "75 1 absent 0 0 0"
hold SIB "$PLATURUM_LOCK" 60
bg f1 env PLATURUM_LOCK_WAIT=99999 bash "$F/ok/contrib/platurum/tests/heavy-lock.sh" run -- true
waitfor 20 has "$T/io/f1.err" 'while holding the test queue' > /dev/null
unhold "$SIB"; wrc rc "$PID_f1"
ok_eq H6 "the in-queue wait for the heavy-work lock is capped at the queue's own 3600 s, whatever PLATURUM_LOCK_WAIT says" \
  "$rc $(cnt "$T/io/f1.err" 'is busy: waiting up to 3600s while holding the test queue')" "0 1"

# ================= E, K: the project's own cleanup of its containers (real Docker) =================
# E: the end of a real run — success, failure, TERM, a repeated Ctrl-C: the run's containers are removed and gone,
# its copies removed, the heavy-work lock free, when the entry has exited
for v in success failure term int; do
  case $v in success) fx=wait ;; failure) fx=failslow ;; *) fx=slow ;; esac
  bg "e$v" bash "$(rt $fx)" full --out "$T/out/e$v"
  waitfor 30 started_in "$T/out/e$v" > /dev/null
  label=$(run_label "$T/out/e$v")
  waitfor 30 container_up "platurum-tests-$label-0" > /dev/null
  n_during=$(containers_of_run "$label")
  pid_a=$(eval echo "\$PID_e$v")
  sigint=none
  if [ $v = term ]; then
    kill -TERM "$pid_a"
  elif [ $v = int ]; then
    lp=$(leaf_pid "$T/out/e$v")
    mask=$(awk '$1 == "SigIgn:" {print $2}' "/proc/${lp:-none}/status" 2>/dev/null)
    [ -n "$mask" ] && sigint=$(( (16#$mask >> 1) & 1 ))   # bit 1 = SIGINT ignored
    kill -INT -- "-$pid_a"; kill -INT -- "-$pid_a"           # a repeated Ctrl-C to the whole group
  fi
  wrc rc_a "$pid_a"
  n_left=$(containers_of_run "$label")
  copies=$(absent "$(rundir_of "$T/out/e$v")/copies")
  hf=$(heavy_free)
  case $v in success) exp_rc=0 ;; failure) exp_rc=1 ;; term) exp_rc=143 ;; int) exp_rc=130 ;; esac
  exp_int=none; [ $v = int ] && exp_int=0
  ok_eq "E-$v" "the end of a run ($v): its labelled container ran, and when the entry has exited it is removed and gone, the copies removed, the heavy-work lock free" \
    "$rc_a $sigint $n_during $n_left $copies $hf" "$exp_rc $exp_int 1 0 absent 0"
done
# K1: a run killed outright (wrapper and scope SIGKILLed) leaves its container; the next run of the queue removes it first
bg k1 bash "$(rt slow)" full --out "$T/out/k1"
waitfor 30 started_in "$T/out/k1" > /dev/null
label=$(run_label "$T/out/k1")
waitfor 30 container_up "platurum-tests-$label-0" > /dev/null
lp=$(leaf_pid "$T/out/k1")
unit=$(sed -n "s|.*/\(tl-$QID-[0-9]*\.scope\)\$|\1|p" "/proc/${lp:-none}/cgroup" 2>/dev/null)   # this temp queue's scope only
wrapper=$(pgrep -P "$PID_k1" -f '^bash [^ ]*/scripts/test-lock ' | head -n 1)   # the copy itself is the wrapper
[ -n "$wrapper" ] && kill -KILL "$wrapper"
wrc rc_k "$PID_k1"
[ -n "$unit" ] && systemctl --user kill --signal=KILL "$unit"
[ -n "$lp" ] && waitfor 15 bash -c '! kill -0 "$1" 2>/dev/null' sh "$lp" > /dev/null
n_alive=$(containers_of_run "$label")
bash "$(rt ok)" files --out "$T/out/k1b" tests/test_ok.py > /dev/null 2> "$T/io/k1b.err"; rc_b=$?
ok_eq K1 "a run KILLed outright leaves its container; the next run of the queue removes it before it starts" \
  "$rc_k $n_alive $rc_b $(cnt "$(rundir_of "$T/out/k1b")/run.events" '^startup-cleanup 1 ') $(containers_of_run "$label")" \
  "137 1 0 1 0"
ok_eq R8 "an unlabelled container started outside every run (a regtest stand) survived all of the runs and cancels above" \
  "$(docker inspect -f '{{.State.Running}}' "$STAND" 2>&1)" "true"

echo "test-lock-cell: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
