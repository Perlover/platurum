#!/usr/bin/env bash
# test-lock-cell.sh — the proving cell of this project's test queue (shared-machine-tests TEST-LOCK.md, "Adopting it in
# a project", step 6) and of the test entry around it (run-tests.sh, run-shards.sh, heavy-lock.sh, the Makefile).
# Runs on the HOST (systemd --user, flock, docker; the image electrum-m3-qml:6.10, no network) and only through
# `make -C contrib/platurum/tests test-lock-cell` — inside the project's queue; it refuses outside it. It lives outside
# tests/, so the containerised suite never collects it.
#
# Every inner run uses TEMPORARY lock files in the cell's temp directory: fixture repositories carry copies of the
# product files with only the shim's `lock=` line changed, and PLATURUM_LOCK / PLATURUM_LOCK_WAIT point the heavy-work
# lock at a temp file with a short wait. The real queue and the real heavy-work lock are never opened by an inner run.
# Fake tests run in the real image: ok, wait (passes after a pause), failslow, slow (ignores INT and TERM, ends by
# itself after a bounded pause), mem (allocates past a small limit), c01…c13 (pass at once).
# Cells print PASS/FAIL; the exit code is 0 only if every cell passed. PLATURUM_TESTLOCK_FLIP=1 replaces every expected
# value with a wrong one: every cell must fail (proof that each assertion can fail at all).
# Cells labelled LINTER read product files as text; they are not behaviour coverage.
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
mkdir -p "$T"/{io,out,tmp,empty}
export TMPDIR=$T/tmp
export PLATURUM_LOCK=$T/heavy.lock PLATURUM_LOCK_WAIT=10
unset PLATURUM_TEST_MEMORY
Q=$T/q.lock Q2=$T/q2.lock
qid() { readlink -f -- "$1" | sha256sum | cut -c1-12; }
: > "$Q"; : > "$Q2"; : > "$PLATURUM_LOCK"
QID=$(qid "$Q") Q2ID=$(qid "$Q2")
STAND=platurum-testlock-cell-stand-$$
BG=()

finish() {
  local p ids
  trap '' INT TERM HUP
  for p in "${BG[@]}"; do kill -KILL -- "-$p" 2>/dev/null; kill -KILL "$p" 2>/dev/null; done
  systemctl --user list-units --all --type=scope --plain --no-legend "tl-$QID-*.scope" "tl-$Q2ID-*.scope" 2>/dev/null \
    | awk 'NF {print ($1 == "●" ? $2 : $1)}' | while read -r u; do systemctl --user kill --signal=KILL "$u" 2>/dev/null; done
  ids=$(docker ps -aq --filter "label=platurum-tests.queue=$QID"; docker ps -aq --filter "label=platurum-tests.queue=$Q2ID";
        docker ps -aq --filter "name=^$STAND\$")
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
run_label() { basename "$(rundir_of "$1")"; }
containers_of_run() { docker ps -aq --filter "label=platurum-tests.run=$1" | grep -c .; }
container_up() { [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = true ]; }
started_in() { local d; d=$(rundir_of "$1"); [ -n "$d" ] && has "$d/run.events" '^containers-started '; }
heavy_free() { flock -n "$PLATURUM_LOCK" true; echo $?; }
queue_free() { flock -n "$Q" true; echo $?; }
before() { [ -n "$1" ] && [ -n "$2" ] && [ "$1" -lt "$2" ] && echo yes || echo no; }   # $1 < $2 (ns)
# the LEAF itself — anchored: the wrapper's and the guard's command lines end with the same words
leaf_pid() { pgrep -f "^bash [^ ]*/run-shards\.sh $(rundir_of "$1")\$" | head -n 1; }

# a background run in its own process group with a normal SIGINT; $! is its pid = its group id
bg() {   # name command…
  local name=$1; shift
  ( trap - INT QUIT; exec setsid "$@" ) > "$T/io/$name.out" 2> "$T/io/$name.err" &
  BG+=($!)
  eval "PID_$name=$!"
}
wrc() { wait "$2"; eval "$1=\$?"; }   # VAR PID: the exit code of a background run (in THIS shell)
# a holder of a lock, outside every run, in its own process group (killing flock alone would leave its child holding)
hold() {   # var lock seconds [release-time file]
  ( trap - INT QUIT; exec setsid flock "$2" bash -c 'sleep "$1"; [ -z "$2" ] || date +%s%N > "$2"' sh "$3" "${4:-}" ) &
  BG+=($!)
  eval "$1=$!"
  waitfor 10 bash -c '! flock -n "$1" true' sh "$2" > /dev/null
}
unhold() { kill -TERM -- "-$1" 2>/dev/null; wait "$1" 2>/dev/null; }

# --- fixtures: repositories with copies of the product files; only the shim's literal differs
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
  [mem]='def test_mem():
    b = b"x" * (256 * 1024 * 1024)
    assert len(b) > 0'
)
mkfix() {   # dir lock test-names…
  local d=$1 lock=$2 t; shift 2
  mkdir -p "$d/scripts" "$d/contrib/platurum/tests" "$d/tests"
  sed "s|^lock=/tmp/platurum-tests.lock |lock=$lock |" "$repo/scripts/test-lock" > "$d/scripts/test-lock"
  chmod +x "$d/scripts/test-lock"
  for f in run-tests.sh run-shards.sh heavy-lock.sh Makefile; do cp -p "$here/$f" "$d/contrib/platurum/tests/$f"; done
  for t in "$@"; do
    case $t in c[0-9]*) printf 'def test_%s():\n    pass\n' "$t" > "$d/tests/test_$t.py" ;;
               *) printf '%s\n' "${TESTS[$t]}" > "$d/tests/test_$t.py" ;; esac
  done
  git -C "$d" init -q && git -C "$d" add -A && git -C "$d" -c user.name=cell -c user.email=cell@localhost commit -qm fixture
}
F=$T/fix
mkfix "$F/ok" "$Q" ok
mkfix "$F/wait" "$Q" wait
mkfix "$F/failslow" "$Q" failslow
mkfix "$F/slow" "$Q" slow
mkfix "$F/mem" "$Q" mem
mkfix "$F/c13" "$Q" c01 c02 c03 c04 c05 c06 c07 c08 c09 c10 c11 c12 c13
mkfix "$F/snap" "$Q" ok
mkfix "$F/other" "$Q2" ok
rt() { echo "$F/$1/contrib/platurum/tests/run-tests.sh"; }

# an unlabelled container that is not part of any run (a regtest stand's stand-in): it must survive everything below
docker run -d --name "$STAND" --network none --user "$(id -u):$(id -g)" "$image" sleep 3600 > /dev/null

# ================= L: the shipped values =================
ok_eq L1 "the cell runs inside the project's queue: TEST_LOCK_HELD is the committed literal" "$TEST_LOCK_HELD" /tmp/platurum-tests.lock
# L2 — LINTER (reads product files as text): the heavy-work lock's default is the APK builds' default
ok_eq L2 "LINTER: the heavy-work lock's default in heavy-lock.sh, build-test-apk.sh, build-release-apk.sh" \
  "$(for f in contrib/platurum/tests/heavy-lock.sh contrib/platurum/build-test-apk.sh contrib/platurum/build-release-apk.sh; do
       sed -n 's/^[[:space:]]*[A-Za-z_]*=["]*\${PLATURUM_LOCK:-\([^}]*\)}.*/\1/p' "$repo/$f" | head -n 1; done | tr '\n' ' ')" \
  "/tmp/electrum-material3-exclusive.lock /tmp/electrum-material3-exclusive.lock /tmp/electrum-material3-exclusive.lock "
# L3 — LINTER (reads product files as text): the fixture copies are the product, the shim but for its literal
ok_eq L3 "LINTER: fixture copies equal the product files; the shim differs in the lock= line only" \
  "$(for f in run-tests.sh run-shards.sh heavy-lock.sh Makefile; do cmp -s "$here/$f" "$F/ok/contrib/platurum/tests/$f" && echo same; done | grep -c same) $(diff "$repo/scripts/test-lock" "$F/ok/scripts/test-lock" | grep -c '^[<>]') $(diff "$repo/scripts/test-lock" "$F/ok/scripts/test-lock" | grep -c '^< lock=/tmp/platurum-tests.lock ')" \
  "4 2 1"

# ================= W: the installed wrapper, its refusal, tree mode =================
which_out=$("$repo/scripts/test-lock" --which)
ok_eq W1 "--which names the installed skill's wrapper, outside the repository" \
  "$(case $which_out in */skills/shared-machine-tests/assets/test-lock.sh) echo skill ;; *) echo other ;; esac) $([ -f "$which_out" ] && echo exists) $(case $which_out in "$repo"/*) echo inside ;; *) echo outside ;; esac)" \
  "skill exists outside"
SHARED_MACHINE_TESTS_SKILL_DIR=$T/empty bash "$(rt ok)" files --out "$T/out/w2" tests/test_ok.py > "$T/io/w2.out" 2> "$T/io/w2.err"
ok_eq W2 "the skill out of reach: the shim refuses, the runner never starts, no snapshot is left" \
  "$? $(cnt "$T/io/w2.err" '^TEST-LOCK REFUSED: the shared-machine-tests skill is not installed') $(events_of "$T/out/w2") $(snapshots_of "$T/out/w2")" \
  "75 1 absent 0"
"$F/ok/scripts/test-lock" cat /proc/self/cgroup > "$T/io/w3.out" 2> "$T/io/w3.err"
ok_eq W3 "the project's runs are in tree mode: the runner is in a tl-<queue>-<pid>.scope, no warning" \
  "$? $(grep -cE "/tl-$QID-[0-9]+\.scope\$" "$T/io/w3.out") $(cnt "$T/io/w3.err" 'tree mode unavailable')" "0 1 0"

# ================= Q: two runs of one queue, two queues =================
bg q1a bash "$(rt wait)" files --out "$T/out/q1a" tests/test_wait.py
waitfor 30 started_in "$T/out/q1a" > /dev/null
bg q1b bash "$(rt ok)" files --out "$T/out/q1b" tests/test_ok.py
wrc rc_a "$PID_q1a"; wrc rc_b "$PID_q1b"
ok_eq Q1 "two concurrent runs: the second waits, then runs; the first's containers are gone before the second's start" \
  "$rc_a $rc_b $(cnt "$T/io/q1b.err" '^test queue busy') $(before "$(ev_time "$(rundir_of "$T/out/q1a")" containers-gone)" "$(ev_time "$(rundir_of "$T/out/q1b")" containers-started)")" \
  "0 0 1 yes"
bg q2a bash "$(rt wait)" files --out "$T/out/q2a" tests/test_wait.py
waitfor 30 started_in "$T/out/q2a" > /dev/null
bash "$(rt other)" files --out "$T/out/q2b" tests/test_ok.py > "$T/io/q2b.out" 2> "$T/io/q2b.err"; rc_b=$?
alive=$(kill -0 "$PID_q2a" 2>/dev/null && echo alive || echo ended)
n_a=$(containers_of_run "$(run_label "$T/out/q2a")")
wrc rc_a "$PID_q2a"
ok_eq Q2 "another project's queue: its run (startup cleanup included) neither waits nor touches the first run" \
  "$rc_b $(cnt "$T/io/q2b.err" 'test queue busy') $(cnt "$(rundir_of "$T/out/q2b")/run.events" '^startup-cleanup 0 ') $alive $n_a $rc_a" \
  "0 0 1 alive 1 0"

# ================= T: the queue's timeout and a cancel while queued =================
hold HOLD "$Q" 40
TEST_LOCK_WAIT=1 bash "$(rt ok)" files --out "$T/out/t1" tests/test_ok.py > "$T/io/t1.out" 2> "$T/io/t1.err"; rc=$?
ok_eq T1 "the queue busy past TEST_LOCK_WAIT: the refusal line, the runner never started, no snapshot left" \
  "$rc $(cnt "$T/io/t1.err" '^TEST-LOCK REFUSED: the queue was not free within 1s') $(events_of "$T/out/t1") $(snapshots_of "$T/out/t1")" \
  "75 1 absent 0"
bg t2 bash "$(rt ok)" files --out "$T/out/t2" tests/test_ok.py
waitfor 20 has "$T/io/t2.err" '^test queue busy' > /dev/null
kill -TERM "$PID_t2"; wrc rc "$PID_t2"
ok_eq T2 "TERM to run-tests.sh while it waits for the queue: it ends, no snapshot left" \
  "$rc $(snapshots_of "$T/out/t2") $(events_of "$T/out/t2")" "143 0 absent"
unhold "$HOLD"
"$F/ok/scripts/test-lock" bash -c 'exit 75' > "$T/io/t1b.out" 2> "$T/io/t1b.err"; rc=$?
ok_eq T1b "a runner that itself exits 75 is not reported as a refusal" "$rc $(cnt "$T/io/t1b.err" 'TEST-LOCK REFUSED')" "75 0"

# ================= G: an inherited fd 9; a caller holding the heavy-work lock =================
: > "$T/gate.lock"
bg g1 bash -c 'exec 9>>"$1"; flock 9; shift; exec "$@"' sh "$T/gate.lock" bash "$(rt wait)" full --out "$T/out/g1"
waitfor 30 started_in "$T/out/g1" > /dev/null
lp=$(leaf_pid "$T/out/g1")
fd9=$(readlink "/proc/${lp:-none}/fd/9" 2>/dev/null)
wrc rc "$PID_g1"
ok_eq G1 "an unrelated lock on an inherited fd 9 (a gate's): the run does not hang and fd 9 in the leaf still names it" \
  "$rc $fd9" "0 $T/gate.lock"
flock "$PLATURUM_LOCK" bash "$(rt ok)" full --out "$T/out/g2a" > /dev/null 2> "$T/io/g2a.err"; r1=$?
flock -o "$PLATURUM_LOCK" bash "$(rt ok)" files --out "$T/out/g2b" tests/test_ok.py > /dev/null 2> "$T/io/g2b.err"; r2=$?
bash -c 'exec 9>>"$1"; flock 9; shift; exec "$@"' sh "$PLATURUM_LOCK" bash "$(rt ok)" full --out "$T/out/g2c" > /dev/null 2> "$T/io/g2c.err"; r3=$?
line='^PLATURUM-TESTS REFUSED: this process tree already holds the heavy-work lock'
ok_eq G2 "a caller holding the heavy-work lock (flock cmd / flock -o / fd 9): refused at once, nothing started, the queue untouched" \
  "$r1 $(cnt "$T/io/g2a.err" "$line") $(events_of "$T/out/g2a") $r2 $(cnt "$T/io/g2b.err" "$line") $(events_of "$T/out/g2b") $r3 $(cnt "$T/io/g2c.err" "$line") $(events_of "$T/out/g2c") $(cnt "$T/io/g2a.err" 'test queue busy') $(queue_free)" \
  "75 1 absent 75 1 absent 75 1 absent 0 0"

# ================= H: the heavy-work lock is waited for, held, and bounded =================
hold SIB "$PLATURUM_LOCK" 6 "$T/h1.rel"
bg h1 env PLATURUM_LOCK_WAIT=30 bash "$(rt ok)" full --out "$T/out/h1"
waitfor 20 has "$T/io/h1.err" 'before the test queue, which stays free' > /dev/null
bash "$(rt ok)" files --out "$T/out/h1c" tests/test_ok.py > /dev/null 2> "$T/io/h1c.err"; rc_c=$?
wrc rc_a "$PID_h1"; unhold "$SIB"
ok_eq H1 "a sibling holds the heavy-work lock: a full run pre-waits with the queue FREE (another run passes), then starts after the release" \
  "$rc_a $(cnt "$T/io/h1.err" 'is busy: waiting up to 30s (before the test queue') $rc_c $(cnt "$T/io/h1c.err" 'test queue busy') $(before "$(cat "$T/h1.rel" 2>/dev/null)" "$(ev_time "$(rundir_of "$T/out/h1")" containers-started)")" \
  "0 1 0 0 yes"
bg h2 bash "$(rt wait)" full --out "$T/out/h2"
waitfor 30 started_in "$T/out/h2" > /dev/null
hf_full=$(heavy_free); wrc rc_a "$PID_h2"
bg h2f bash "$(rt wait)" files --out "$T/out/h2f" tests/test_wait.py
waitfor 30 started_in "$T/out/h2f" > /dev/null
hf_files=$(heavy_free); wrc rc_b "$PID_h2f"
ok_eq H2 "the heavy-work lock is HELD while a full run's containers run, and not taken by a files run" \
  "$hf_full $rc_a $hf_files $rc_b" "1 0 0 0"
hold SIB "$PLATURUM_LOCK" 20
PLATURUM_LOCK_WAIT=2 bash "$(rt ok)" full --out "$T/out/h3" > /dev/null 2> "$T/io/h3.err"; rc=$?
ok_eq H3 "the pre-wait's deadline: its own line, nothing started, no snapshot, the queue free" \
  "$rc $(cnt "$T/io/h3.err" '^PLATURUM-TESTS REFUSED: the heavy-work lock .* was not free within 2s, before the test queue') $(events_of "$T/out/h3") $(snapshots_of "$T/out/h3") $(queue_free)" \
  "75 1 absent 0 0"
bg pw env PLATURUM_LOCK_WAIT=60 bash "$(rt ok)" full --out "$T/out/pw"
waitfor 20 has "$T/io/pw.err" 'before the test queue, which stays free' > /dev/null
kill -TERM "$PID_pw"
wrc rc "$PID_pw"
ok_eq N1 "TERM to run-tests.sh during the pre-wait: it ends while the sibling still holds the lock, no snapshot left" \
  "$rc $(heavy_free) $(snapshots_of "$T/out/pw") $(kill -0 "$SIB" 2>/dev/null && echo sibling-alive)" "143 1 0 sibling-alive"
unhold "$SIB"
# H4 / H4b: the window — the run passed the pre-wait, waits for the queue; a build takes the heavy-work lock meanwhile
for v in h4 h4b; do
  hold HQ "$Q" 60
  if [ $v = h4 ]; then w=30 hold=5; else w=3 hold=30; fi
  bg $v env PLATURUM_LOCK_WAIT=$w bash "$(rt ok)" full --out "$T/out/$v"
  waitfor 20 has "$T/io/$v.err" '^test queue busy' > /dev/null
  hold SIB "$PLATURUM_LOCK" "$hold" "$T/$v.rel"
  unhold "$HQ"
  eval "wrc rc_$v \"\$PID_$v\""
  if [ $v = h4b ]; then
    bash "$(rt ok)" files --out "$T/out/h4c" tests/test_ok.py > /dev/null 2> "$T/io/h4c.err"; rc_c=$?
  fi
  unhold "$SIB"
done
ok_eq H4 "a build takes the heavy-work lock after the pre-wait: the run waits for it inside the queue, then starts after the release" \
  "$rc_h4 $(cnt "$T/io/h4.err" 'is busy: waiting up to 30s while holding the test queue') $(before "$(cat "$T/h4.rel" 2>/dev/null)" "$(ev_time "$(rundir_of "$T/out/h4")" containers-started)")" \
  "0 1 yes"
ok_eq H4b "the in-queue deadline: its own line, no shard started, no snapshot, the queue free right after" \
  "$rc_h4b $(cnt "$T/io/h4b.err" '^PLATURUM-TESTS REFUSED: the heavy-work lock .* was not free within 3s while this run held the test queue') $(events_of "$T/out/h4b") $(snapshots_of "$T/out/h4b") $rc_c $(cnt "$T/io/h4c.err" 'test queue busy')" \
  "75 1 absent 0 0 0"

# ================= M: make -j with two test recipes =================
make -j2 -C "$F/wait/contrib/platurum/tests" test-full test-files FILES=tests/test_wait.py > "$T/io/m.out" 2> "$T/io/m.err"; rc=$?
mapfile -t mruns < <(ls -d "$TMPDIR"/platurum-tests.*/run-* 2>/dev/null)
ord=no
if [ "${#mruns[@]}" = 2 ]; then
  a_s=$(ev_time "${mruns[0]}" containers-started) a_g=$(ev_time "${mruns[0]}" containers-gone)
  b_s=$(ev_time "${mruns[1]}" containers-started) b_g=$(ev_time "${mruns[1]}" containers-gone)
  { [ "$(before "$a_g" "$b_s")" = yes ] || [ "$(before "$b_g" "$a_s")" = yes ]; } && ord=yes
fi
ok_eq M "make -j2 test-full test-files: both pass, one waited, the runs do not overlap" \
  "$rc ${#mruns[@]} $(cnt "$T/io/m.err" '^test queue busy') $ord" "0 2 1 yes"

# ================= E: the end of a real run — success, failure, TERM, Ctrl-C — with a competitor waiting =================
for v in success failure term int; do
  case $v in success) fx=wait ;; failure) fx=failslow ;; *) fx=slow ;; esac
  bg "e$v" bash "$(rt $fx)" full --out "$T/out/e$v"
  waitfor 30 started_in "$T/out/e$v" > /dev/null
  bg "e${v}b" bash "$(rt ok)" files --out "$T/out/e${v}b" tests/test_ok.py
  waitfor 20 has "$T/io/e${v}b.err" '^test queue busy' > /dev/null
  pid_a=$(eval echo "\$PID_e$v"); pid_b=$(eval echo "\$PID_e${v}b")
  sigint=none
  if [ $v = term ]; then
    kill -TERM "$pid_a"
  elif [ $v = int ]; then
    lp=$(leaf_pid "$T/out/e$v")
    mask=$(awk '$1 == "SigIgn:" {print $2}' "/proc/${lp:-none}/status" 2>/dev/null)
    [ -n "$mask" ] && sigint=$(( (16#$mask >> 1) & 1 ))   # bit 1 = SIGINT ignored
    kill -INT -- "-$pid_a"
  fi
  wrc rc_a "$pid_a"
  label=$(run_label "$T/out/e$v")
  n_left=$(containers_of_run "$label")
  copies=$(absent "$(rundir_of "$T/out/e$v")/copies")
  hf=$(heavy_free)
  wrc rc_b "$pid_b"
  order=$(before "$(ev_time "$(rundir_of "$T/out/e$v")" containers-gone)" "$(ev_time "$(rundir_of "$T/out/e${v}b")" containers-started)")
  case $v in success) exp_rc=0 ;; failure) exp_rc=1 ;; term) exp_rc=143 ;; int) exp_rc=130 ;; esac
  exp_int=none; [ $v = int ] && exp_int=0
  ok_eq "E-$v" "the end of a run ($v), a competitor waiting: when the run has ended, its containers, copies and the heavy-work lock are gone, and the competitor started after" \
    "$rc_a $sigint $n_left $copies $hf $rc_b $order" "$exp_rc $exp_int 0 absent 0 0 yes"
done

# ================= S: the snapshot at the call, --ref =================
hold HQ "$Q" 60
bg s1 bash "$(rt snap)" files --out "$T/out/s1" tests/test_ok.py
waitfor 20 has "$T/io/s1.err" '^test queue busy' > /dev/null
printf 'def test_ok():\n    assert 1 == 2\n' > "$F/snap/tests/test_ok.py"
unhold "$HQ"; wrc rc "$PID_s1"
ok_eq S1 "the snapshot is taken at the call: a test broken in the tree while the run waits does not reach it" "$rc" "0"
commit=$(git -C "$F/snap" rev-parse HEAD)
bash "$(rt snap)" files --ref "$commit" --out "$T/out/s2a" tests/test_ok.py > /dev/null 2>&1; r1=$?
bash "$(rt snap)" files --out "$T/out/s2b" tests/test_ok.py > /dev/null 2>&1; r2=$?
ok_eq S2 "--ref tests the commit, the default tests the working tree" "$r1 $r2" "0 1"
git -C "$F/snap" checkout -q -- tests/test_ok.py

# ================= K: a run killed outright; its containers are removed by the next run =================
bg k1 bash "$(rt slow)" full --out "$T/out/k1"
waitfor 30 started_in "$T/out/k1" > /dev/null
waitfor 30 container_up "platurum-tests-$(run_label "$T/out/k1")-0" > /dev/null
lp=$(leaf_pid "$T/out/k1")
unit=$(sed -n "s|.*/\(tl-$QID-[0-9]*\.scope\)\$|\1|p" "/proc/${lp:-none}/cgroup" 2>/dev/null)   # this temp queue's scope only
wrapper=$(pgrep -P "$PID_k1" -f 'test-lock\.sh --lock=' | head -n 1)
[ -n "$wrapper" ] && kill -KILL "$wrapper"
wrc rc_k "$PID_k1"
copies_k=$(absent "$(rundir_of "$T/out/k1")/copies/0")
leaf_alive=$([ -n "$lp" ] && kill -0 "$lp" 2>/dev/null && echo leaf-alive || echo leaf-gone)
[ -n "$unit" ] && systemctl --user kill --signal=KILL "$unit"
[ -n "$lp" ] && waitfor 15 bash -c '! kill -0 "$1" 2>/dev/null' sh "$lp" > /dev/null
label=$(run_label "$T/out/k1")
n_alive=$(containers_of_run "$label")
bash "$(rt ok)" files --out "$T/out/k1b" tests/test_ok.py > /dev/null 2> "$T/io/k1b.err"; rc_b=$?
ok_eq K1 "the wrapper KILLed: the leaf keeps its copies; the scope KILLed: containers live on; the next run removes them first" \
  "$rc_k $leaf_alive $copies_k $n_alive $rc_b $(cnt "$(rundir_of "$T/out/k1b")/run.events" '^startup-cleanup 1 ') $(containers_of_run "$label")" \
  "137 leaf-alive present 1 0 1 0"

# ================= O: --out of a live run; the caps; the memory verdict =================
bg o1 bash "$(rt wait)" files --out "$T/out/same" tests/test_wait.py
waitfor 30 started_in "$T/out/same" > /dev/null
bash "$(rt ok)" files --out "$T/out/same" tests/test_ok.py > /dev/null 2> "$T/io/o1b.err"; rc_b=$?
same=$(cmp -s "$F/wait/tests/test_wait.py" "$(rundir_of "$T/out/same")/copies/0/tests/test_wait.py" && echo intact || echo changed)
wrc rc_a "$PID_o1"
ok_eq O1 "a second run with the --out of a live run is refused; the first's copies intact" \
  "$rc_b $(cnt "$T/io/o1b.err" '^PLATURUM-TESTS REFUSED: --out .* is used by a live run') $same $rc_a" "75 1 intact 0"
bash "$(rt c13)" full --shards 99 --out "$T/out/c99" > /dev/null 2>&1; r99=$?
bash "$(rt c13)" full --shards 2 --out "$T/out/c2" > /dev/null 2>&1; r2=$?
bash "$(rt c13)" full --shards 0 --out "$T/out/c0" > /dev/null 2> "$T/io/c0.err"; r0=$?
ok_eq C1 "the cap: --shards 99 starts 12 containers, --shards 2 starts 2, --shards 0 is refused before anything" \
  "$r99 $(cnt "$(rundir_of "$T/out/c99")/run.events" '^container ') $r2 $(cnt "$(rundir_of "$T/out/c2")/run.events" '^container ') $r0 $(cnt "$T/io/c0.err" '^run-tests: --shards must be') $(snapshots_of "$T/out/c0")" \
  "0 12 0 2 2 1 0"
bg c2m env PLATURUM_TEST_MEMORY=64m bash "$(rt wait)" files --out "$T/out/cm" tests/test_wait.py
waitfor 30 started_in "$T/out/cm" > /dev/null
waitfor 30 container_up "platurum-tests-$(run_label "$T/out/cm")-0" > /dev/null
mem_set=$(docker inspect -f '{{.HostConfig.Memory}}' "platurum-tests-$(run_label "$T/out/cm")-0" 2>&1)
wait "$PID_c2m"
bg c2n bash "$(rt wait)" files --out "$T/out/cn" tests/test_wait.py
waitfor 30 started_in "$T/out/cn" > /dev/null
waitfor 30 container_up "platurum-tests-$(run_label "$T/out/cn")-0" > /dev/null
mem_none=$(docker inspect -f '{{.HostConfig.Memory}}' "platurum-tests-$(run_label "$T/out/cn")-0" 2>&1)
wait "$PID_c2n"
PLATURUM_TEST_MEMORY=lots bash "$(rt ok)" files --out "$T/out/cx" tests/test_ok.py > /dev/null 2> "$T/io/cx.err"; rx=$?
ok_eq C2 "PLATURUM_TEST_MEMORY only adds a limit (none by default); a malformed value is refused before anything" \
  "$mem_set $mem_none $rx $(cnt "$T/io/cx.err" '^run-tests: PLATURUM_TEST_MEMORY must be') $(ls "$T/out/cx" 2>/dev/null | grep -c '^run-')" \
  "67108864 0 2 1 0"
# C3 — LINTER (reads product files as text): no recipe passes a literal --shards value
ok_eq C3 "LINTER: no Makefile recipe passes a literal --shards value" \
  "$(cat "$here/Makefile" "$repo/contrib/platurum/release/Makefile" | grep -cE -- "--shards +'?[0-9]")" "0"
PLATURUM_TEST_MEMORY=64m bash "$(rt mem)" files --out "$T/out/o2" tests/test_mem.py > "$T/io/o2.out" 2> "$T/io/o2.err"; rc=$?
ok_eq O2 "a container over its limit: the shard is reported as a memory verdict, the run fails" \
  "$rc $(cnt "$T/io/o2.out" '^shard 0: KILLED BY ITS MEMORY LIMIT (PLATURUM_TEST_MEMORY=64m)')" "1 1"

# ================= F: the in-queue cap, the release selftest's route, the leaf's guard; V: make's variables =================
hold SIB "$PLATURUM_LOCK" 60
bg f1 env PLATURUM_LOCK_WAIT=99999 bash "$F/ok/contrib/platurum/tests/heavy-lock.sh" run -- true
waitfor 20 has "$T/io/f1.err" 'while holding the test queue' > /dev/null
unhold "$SIB"; wrc rc "$PID_f1"
ok_eq F1 "the in-queue wait for the heavy-work lock is capped at the queue's own 3600 s, whatever PLATURUM_LOCK_WAIT says" \
  "$rc $(cnt "$T/io/f1.err" 'is busy: waiting up to 3600s while holding the test queue')" "0 1"
# the REAL release Makefile beside the fixture's shim and heavy-lock.sh; release-key.sh is a stub that records where it ran
mkdir -p "$F/ok/contrib/platurum/release"
cp -p "$repo/contrib/platurum/release/Makefile" "$F/ok/contrib/platurum/release/Makefile"
printf '%s\n' 'printf "%s %s %s\n" "${TEST_LOCK_HELD:-none}" "$*" "$(flock -n "$PLATURUM_LOCK" true; echo $?)" >> "$CANARY"' \
  > "$F/ok/contrib/platurum/release/release-key.sh"
CANARY=$T/f2.canary make -C "$F/ok/contrib/platurum/release" selftest > "$T/io/f2.out" 2> "$T/io/f2.err"; rc=$?
ok_eq F2 "make selftest (release) runs release-key.sh selftest once, inside the project's queue, under the heavy-work lock" \
  "$rc $(cat "$T/f2.canary" 2>/dev/null)" "0 /tmp/platurum-tests.lock:$Q selftest 1"
mkdir -p "$T/out/f3"
env -u TEST_LOCK_HELD bash "$F/ok/contrib/platurum/tests/run-shards.sh" "$T/out/f3" > /dev/null 2> "$T/io/f3.err"; rc=$?
ok_eq F3 "the leaf started outside the queue refuses: its line, no event written" \
  "$rc $(cnt "$T/io/f3.err" '^PLATURUM-TESTS REFUSED: run-shards.sh runs only inside the test queue') $(absent "$T/out/f3/run.events")" \
  "75 1 absent"
v_env=$(cd "$F/ok/contrib/platurum/tests" && REF=HEAD~1 OUT=/nowhere SHARDS=1 FILES=tests/test_ok.py make -n test-full test-files 2>&1)
v_cmd=$(make -n -C "$F/ok/contrib/platurum/tests" test-full REF=abc 2>&1)
ok_eq V1 "make takes REF, OUT, SHARDS, FILES from its command line only, never from the environment" \
  "$(grep -cE -- "--ref|--out '|--shards|tests/test_ok\.py" <<< "$v_env") $(grep -c -- "--ref 'abc'" <<< "$v_cmd")" "0 1"

# ================= R: what outlives a run is started outside it =================
ok_eq R "an unlabelled container started outside every run (a regtest stand) survived all of the runs and cancels above" \
  "$(docker inspect -f '{{.State.Running}}' "$STAND" 2>&1)" "true"

echo "test-lock-cell: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
