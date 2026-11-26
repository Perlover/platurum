#!/usr/bin/env bash
# Selftest of release-key.sh with throwaway keys in a temporary directory (deleted at the end).
#
# usage: release-key.sh selftest [--apk TEST_APK]
#   TEST_APK  an aligned, debug-signed APK to copy (default: the test build named below); the expected certificate
#             of its debug signature is read from TEST_APK's sibling .txt (written by build-test-apk.sh)
#
# Every release-key.sh run is traced with strace (execve with argv and envp of every host process, short ones
# included) under `env -i`, and every docker call goes through a logging shim. While containers run, a sampler reads
# the cmdline and environ of the processes in the labelled containers' cgroups, matching in memory against the
# throwaway passwords; it records only hit counts. Passwords are handed to grep only as `-f FILE`.
# Cells print PASS/FAIL lines; the exit code is 0 only if every cell passed.
# PLATURUM_SELFTEST_FLIP=1 replaces every expected value with a wrong one (cell rule 1, batched): every cell must fail.

# The container scripts are single-quoted on purpose: they expand inside the container, not here.
# shellcheck disable=SC2016
set -Euo pipefail
umask 077

SELF_DIR=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
RK="$SELF_DIR/release-key.sh"
REPO=$(git -C "$SELF_DIR" rev-parse --show-toplevel)
IMAGE=electrum-android-builder-img-platurum:latest
BT=/opt/android/android-sdk/build-tools/36.0.0
APK_SRC=/home/perlover/src/platurum/.apk-build/out/Platurum-test-2026-11-26-182844-arm64-v8a-43b47cffe.apk
FLIP=${PLATURUM_SELFTEST_FLIP:-0}
UG="$(id -u):$(id -g)"

while [ $# -gt 0 ]; do
    case "$1" in
        --apk) [ $# -ge 2 ] || { echo "--apk needs a file" >&2; exit 2; }; APK_SRC=$2; shift 2 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

fatal() { echo "selftest: cannot run: $*" >&2; exit 2; }
for c in docker strace script python3 setsid git; do command -v "$c" >/dev/null || fatal "$c not found"; done
REAL_DOCKER=$(command -v docker)
"$REAL_DOCKER" image inspect "$IMAGE" >/dev/null 2>&1 || fatal "image $IMAGE not found"
[ -f "$APK_SRC" ] || fatal "test APK not found: $APK_SRC"
DEBUG_TXT="${APK_SRC%.apk}.txt"
[ -f "$DEBUG_TXT" ] || fatal "no $DEBUG_TXT next to the test APK"
# E16: the cells find their containers by label; a real create/sign running now would be sampled or waited on
[ -z "$("$REAL_DOCKER" ps -q --filter label=platurum.release)" ] || fatal "a platurum.release container is running"

PASS=0; FAIL=0
ok_eq() {   # ok_eq CELL WHAT ACTUAL EXPECTED
    local cell=$1 what=$2 actual=$3 expected=$4
    [ "$FLIP" != 1 ] || expected="$expected#flipped"
    if [ "$actual" = "$expected" ]; then
        PASS=$((PASS + 1)); echo "PASS $cell: $what"
    else
        FAIL=$((FAIL + 1)); echo "FAIL $cell: $what: got [$actual], expected [$expected]"
    fi
}

T=$(mktemp -d "${TMPDIR:-/tmp}/platurum-release-selftest.XXXXXX")
SAMPLER_PID=""
finish() {
    if [ -n "$SAMPLER_PID" ]; then : > "$T/sample/stop" 2>/dev/null; wait "$SAMPLER_PID" 2>/dev/null; fi
    [ -z "${T:-}" ] || [ ! -d "$T" ] || rm -rf -- "$T"
}
trap finish EXIT
trap 'exit 130' INT TERM HUP
mkdir -p "$T"/{bin,home,tmp,trace,io,secrets,keys,out,work,sample,tty}
PATS="$T/secrets/all.pat"   # one password per line, never an empty line
: > "$PATS"
SHIM_LOG="$T/shim.log"
: > "$SHIM_LOG"

echo "selftest: temp dir $T"
# E18: the endpoint the traced runs use (env -i, temporary HOME) and the caller's
EP_TRACED=$(env -i PATH=/usr/bin:/bin HOME="$T/home" docker context inspect -f '{{.Endpoints.docker.Host}}' 2>/dev/null || echo "?")
EP_CALLER=$(docker context inspect -f '{{.Endpoints.docker.Host}}' 2>/dev/null || echo "?")
echo "selftest: docker endpoint of the traced runs: $EP_TRACED; of the caller: $EP_CALLER"
[ "$EP_TRACED" = "$EP_CALLER" ] || echo "WARNING: the selftest does not test the daemon that real use goes to"
# V17: a host fact, printed, not a cell
if [ -z "$(swapon --show --noheadings 2>/dev/null)" ]; then echo "selftest: swap: none"
else echo "selftest: swap: present (a JVM heap holding a password may be paged out)"; fi

# ---------- the docker shim (C5) ----------
{
    echo '#!/bin/bash'
    printf 'LOG=%q\n' "$SHIM_LOG"
    printf '%s\n' '{ printf "%s\x1f" "$@"; printf "\n"; } >> "$LOG"'
    printf 'exec %q "$@"\n' "$REAL_DOCKER"
} > "$T/bin/docker"
chmod 700 "$T/bin/docker"

TRACE_ENV=(env -i "PATH=$T/bin:/usr/local/bin:/usr/bin:/bin" LANG=C "HOME=$T/home" "TMPDIR=$T/tmp")
STRACE=(strace -f -qq -e trace=execve -e signal=none -v -s 65535)
RUNS=0

# rk ID [--xtrace] ARGS... -> RC, $T/io/ID.out, $T/io/ID.err
rk() {
    local id=$1; shift
    local bx=()
    if [ "$1" = --xtrace ]; then bx=(-x); shift; fi
    RUNS=$((RUNS + 1))
    "${TRACE_ENV[@]}" "${STRACE[@]}" -o "$T/trace/$id.log" bash "${bx[@]}" "$RK" "$@" \
        > "$T/io/$id.out" 2> "$T/io/$id.err" < /dev/null
    RC=$?
}

# rk_tty ID PROMPT=FILE... -- ARGS...: runs release-key.sh on a pty (script(1)); each FILE is sent only after its
# PROMPT has appeared in the transcript (input that arrives before `read -s` would be echoed: E3a)
rk_tty() {
    local id=$1; shift
    local feeds=()
    while [ "$1" != -- ]; do feeds+=("$1"); shift; done
    shift
    RUNS=$((RUNS + 1))
    local cmd fifo="$T/tty/$id.fifo" ts="$T/tty/$id.typescript" f prompt file n i spid
    printf -v cmd '%q ' "${TRACE_ENV[@]}" "${STRACE[@]}" -o "$T/trace/$id.log" bash "$RK" "$@"
    mkfifo "$fifo"
    script -q -f -e -c "$cmd" "$ts" < "$fifo" > "$T/io/$id.out" 2> "$T/io/$id.err" &
    spid=$!
    exec 7> "$fifo"
    for f in "${feeds[@]}"; do
        prompt=${f%%=*}; file=${f#*=}
        n=0
        for ((i = 0; i < 600; i++)); do
            n=$(grep -cF -- "$prompt" "$ts" 2>/dev/null || true)
            [ "${n:-0}" -ge 1 ] && break
            sleep 0.05
        done
        cat -- "$file" >&7
    done
    exec 7>&-
    wait "$spid"; RC=$?
    rm -f -- "$fifo"
}

# own container for the selftest's independent readings (never through the shim, never labelled platurum.release)
own_box() {
    local mounts=()
    while [ "$1" != -- ]; do mounts+=(-v "$1"); shift; done
    shift
    local script=$1; shift
    "$REAL_DOCKER" run --rm -i --network none --user "$UG" --read-only --tmpfs /tmp --workdir /tmp -e HOME=/tmp \
        --cap-drop ALL --security-opt no-new-privileges --pids-limit 256 --ulimit core=0 --label platurum.selftest=1 \
        "${mounts[@]}" --entrypoint /bin/bash "$IMAGE" -c "set -euo pipefail; BT=$BT; $script" own "$@"
}

# the certificate SHA-256 of a keystore, read by the selftest's own keytool (password through stdin)
ks_digest() {   # ks_digest KS PASSWORD_FILE
    own_box "$1:/k/ks.p12:ro" -- 'keytool -J-XX:-CreateCoredumpOnCrash -list -v -keystore /k/ks.p12 -storetype PKCS12 \
        -storepass:file /dev/stdin' < "$2" 2>/dev/null | sed -n 's/^[[:space:]]*SHA256: *//p' | head -n1 | tr -d ': ' | tr 'A-F' 'a-f'
}
# apksigner's view of an APK, by the selftest's own call
apk_view() { own_box "$1:/a/x.apk:ro" -- '"$BT/apksigner" verify -v --print-certs /a/x.apk 2>&1; unzip -Z1 /a/x.apk' < /dev/null 2>/dev/null; }
apk_digest() { sed -n 's/^Signer #1 certificate SHA-256 digest: *//p' <<<"$1"; }
hits_in() { grep -rlaF -D skip -f "$PATS" -- "$@" 2>/dev/null | wc -l; }
absent() { [ ! -e "$1" ] && echo absent || echo present; }
leftovers() { find "$1" -maxdepth 1 -name "$2" | wc -l; }

# ---------- throwaway tty passwords (known in advance: the sampler can match them during the tty runs) ----------
mkpw() { { printf 'Tty pw-%s ' "$1"; head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'; echo; } > "$T/secrets/$1.pw"; cat -- "$T/secrets/$1.pw" >> "$PATS"; }
mkpw tty1; mkpw tty2; mkpw tty3a; mkpw tty3b

# ---------- sampler (C4b, C5 inspect, V10) ----------
sampler() {
    local cid pid cg p label seen_java round_java_sign=0 round_java_create=0 hits=0 nocore=0 js jc cmdl comm
    local -A inspected=()
    while [ ! -e "$T/sample/stop" ]; do
        js=0; jc=0
        for cid in $("$REAL_DOCKER" ps -q --filter label=platurum.release 2>/dev/null); do
            if [ -z "${inspected[$cid]:-}" ]; then
                "$REAL_DOCKER" inspect -f '{{index .Config.Labels "platurum.release"}} {{.HostConfig.NetworkMode}}|{{.Config.User}}|{{.HostConfig.ReadonlyRootfs}}|{{json .HostConfig.CapDrop}}|{{json .HostConfig.Ulimits}}|{{json .HostConfig.SecurityOpt}}|{{.HostConfig.Privileged}}|{{.HostConfig.PidMode}}|{{.HostConfig.IpcMode}}' \
                    "$cid" >> "$T/sample/inspect.txt" 2>/dev/null && inspected[$cid]=1
            fi
            pid=$("$REAL_DOCKER" inspect -f '{{.State.Pid}}' "$cid" 2>/dev/null) || continue
            label=$("$REAL_DOCKER" inspect -f '{{index .Config.Labels "platurum.release"}}' "$cid" 2>/dev/null) || continue
            cg=$(sed -n 's/^0:://p' "/proc/$pid/cgroup" 2>/dev/null) || continue
            [ -n "$cg" ] || continue
            while read -r p; do
                grep -qaF -f "$PATS" "/proc/$p/cmdline" 2>/dev/null && hits=$((hits + 1))
                grep -qaF -f "$PATS" "/proc/$p/environ" 2>/dev/null && hits=$((hits + 1))
                cmdl=$( { tr '\0' '\n' < "/proc/$p/cmdline"; } 2>/dev/null ) || continue
                comm=$( { cat "/proc/$p/comm"; } 2>/dev/null ) || continue
                [ -n "$cmdl" ] || continue
                seen_java=0
                case "$comm" in java|keytool|jarsigner) seen_java=1 ;; esac
                if [ "$seen_java" = 1 ]; then
                    grep -qxE -- '-(J-?)?XX:-CreateCoredumpOnCrash' <<<"$cmdl" || nocore=$((nocore + 1))
                    case "$label" in sign) js=1 ;; create) jc=1 ;; esac
                fi
            done < <(cat "/sys/fs/cgroup$cg/cgroup.procs" 2>/dev/null)
        done
        round_java_sign=$((round_java_sign + js)); round_java_create=$((round_java_create + jc))
        sleep 0.03
    done
    echo "java_rounds_sign=$round_java_sign java_rounds_create=$round_java_create hits=$hits nocore_missing=$nocore" > "$T/sample/summary"
}
sampler &
SAMPLER_PID=$!

KD="$T/keys"
APK="$T/work/in.apk"
cp -- "$APK_SRC" "$APK"

# ---------- C1: create (generate) — shape ----------
rk c1a create --dir "$KD" --name dev-a --password generate
ok_eq C1 "create dev-a exit code" "$RC" 0
rk c1b create --dir "$KD" --name dev-b --password generate
ok_eq C1 "create dev-b exit code" "$RC" 0
cat -- "$KD/dev-a.password" >> "$PATS" 2>/dev/null
cat -- "$KD/dev-b.password" >> "$PATS" 2>/dev/null
ok_eq C1 "files of dev-a and their modes" \
    "$(cd "$KD" && stat -c '%n %a' dev-a.p12 dev-a.password dev-a.cert.pem dev-a.cert-sha256 2>&1 | tr '\n' ' ')" \
    "dev-a.p12 600 dev-a.password 600 dev-a.cert.pem 644 dev-a.cert-sha256 644 "
ok_eq C1 "key dir mode" "$(stat -c %a "$KD")" 700
ok_eq C1 "password: one line of 43 [A-Za-z0-9]" "$(grep -c '^[A-Za-z0-9]\{43\}$' "$KD/dev-a.password") $(wc -l < "$KD/dev-a.password")" "1 1"
LIST_A=$(own_box "$KD/dev-a.p12:/k/ks.p12:ro" -- 'keytool -list -v -keystore /k/ks.p12 -storetype PKCS12 -storepass:file /dev/stdin' \
    < "$KD/dev-a.password" 2>/dev/null)
ok_eq C1 "keystore type, entries, alias" \
    "$(grep -E '^(Keystore type:|Your keystore contains|Alias name:|Entry type:)' <<<"$LIST_A" | tr '\n' '|')" \
    "Keystore type: PKCS12|Your keystore contains 1 entry|Alias name: dev-a|Entry type: PrivateKeyEntry|"
ok_eq C1 "owner DN" "$(sed -n 's/^Owner: //p' <<<"$LIST_A")" "CN=Platurum, O=Perlover Traffic s.r.o."
ok_eq C1 "key" "$(sed -n 's/^Subject Public Key Algorithm: //p' <<<"$LIST_A")" "4096-bit RSA key"
UNTIL=$(sed -n 's/^Valid from: .* until: //p' <<<"$LIST_A")
ok_eq C1 "valid for at least 30 years" \
    "$([ -n "$UNTIL" ] && [ "$(date -d "$UNTIL" +%s)" -ge "$(date -d '+30 years' +%s)" ] && echo yes || echo no)" yes
DA=$(ks_digest "$KD/dev-a.p12" "$KD/dev-a.password")
DB=$(ks_digest "$KD/dev-b.p12" "$KD/dev-b.password")
ok_eq C1 "cert-sha256 file equals the keystore's certificate (own keytool)" "$(cat "$KD/dev-a.cert-sha256")" "$DA"
# C1b: the generator (the checker's break: a weak generator keeps "43 chars" green)
ok_eq C1b "password has upper and lower letters" \
    "$(grep -c '[A-Z]' "$KD/dev-a.password") $(grep -c '[a-z]' "$KD/dev-a.password")" "1 1"
ok_eq C1b "two creates give different passwords" \
    "$(cmp -s "$KD/dev-a.password" "$KD/dev-b.password" && echo same || echo different)" different

# ---------- C2: sign A / expect A ----------
rk c2 sign --keystore "$KD/dev-a.p12" --name dev-a --expect "$KD/dev-a.cert-sha256" --password-file "$KD/dev-a.password" \
    "$APK" "$T/out/a.apk"
ok_eq C2 "sign exit code" "$RC" 0
VIEW_A=$(apk_view "$T/out/a.apk")
ok_eq C2 "own apksigner: schemes and signers" \
    "$(grep -E '^(Verified using v[1234] scheme|Number of signers)' <<<"$VIEW_A" | sed 's/ (.*)//' | tr '\n' '|')" \
    "Verified using v1 scheme: false|Verified using v2 scheme: true|Verified using v3 scheme: true|Verified using v4 scheme: false|Number of signers: 1|"
ok_eq C2 "own apksigner digest == own keytool digest of dev-a" "$(apk_digest "$VIEW_A")" "$DA"
ok_eq C2 "no v1 signature entries in OUT" "$(grep -cE '^META-INF/([^/]+\.(SF|RSA|DSA|EC)|MANIFEST\.MF)$' <<<"$VIEW_A")" 0
ok_eq C2 "no staging left" "$(leftovers "$T/out" '.sign.*')" 0

# ---------- C13: zip layout preserved (F-Droid, E4) ----------
OFFS=$(python3 -I - "$APK" "$T/out/a.apk" <<'EOF'
import re, struct, sys, zipfile
SIG = re.compile(r'^META-INF/([^/]+\.(SF|RSA|DSA|EC)|MANIFEST\.MF)$')
def layout(path):
    out = {}
    with open(path, 'rb') as fh, zipfile.ZipFile(path) as z:
        for i in z.infolist():
            if SIG.match(i.filename):
                continue
            fh.seek(i.header_offset)
            h = fh.read(30)
            n, m = struct.unpack('<HH', h[26:30])
            out[i.filename] = (i.header_offset, i.header_offset + 30 + n + m)
    return out
a, b = layout(sys.argv[1]), layout(sys.argv[2])
diff = sum(1 for k in a if b.get(k) != a[k]) + sum(1 for k in b if k not in a)
print(len(a), diff)
EOF
)
ok_eq C13 "entries of IN whose header or data offset moved in OUT" "${OFFS#* }" 0
ok_eq C13 "entries compared > 0 (count printed: ${OFFS% *})" "$([ "${OFFS% *}" -gt 0 ] 2>/dev/null && echo yes || echo no)" yes

# ---------- C3: key B / expect A ----------
rk c3 sign --keystore "$KD/dev-b.p12" --name dev-b --expect "$KD/dev-a.cert-sha256" --password-file "$KD/dev-b.password" \
    "$APK" "$T/out/c3.apk"
ok_eq C3 "exit code" "$RC" 1
ok_eq C3 "message" "$(grep -c "^release-key: certificate mismatch: expected $DA got $DB\$" "$T/io/c3.err")" 1
ok_eq C3 "no OUT" "$(absent "$T/out/c3.apk")" absent
ok_eq C3 "no staging left" "$(leftovers "$T/out" '.sign.*')" 0

# ---------- C16: verify expect A on a B-signed APK ----------
rk c16s sign --keystore "$KD/dev-b.p12" --name dev-b --expect "$KD/dev-b.cert-sha256" --password-file "$KD/dev-b.password" \
    "$APK" "$T/out/b.apk"
ok_eq C16 "sign B / expect B exit code" "$RC" 0
rk c16 verify --expect "$KD/dev-a.cert-sha256" "$T/out/b.apk"
ok_eq C16 "verify exit code" "$RC" 1
ok_eq C16 "message" "$(grep -c "^release-key: certificate mismatch: expected $DA got $DB\$" "$T/io/c16.err")" 1
rk c16ok verify --expect "$KD/dev-a.cert-sha256" "$T/out/a.apk"
ok_eq C16 "verify of the A-signed APK passes" "$RC $(grep -c "^certificate SHA-256: $DA\$" "$T/io/c16ok.out")" "0 1"

# ---------- C14: an APK signed by A WITH v1 must fail verify ----------
own_box "$KD/dev-a.p12:/k/ks.p12:ro" "$APK:/a/in.apk:ro" "$T/work:/w:rw" -- \
    '"$BT/apksigner" sign --ks /k/ks.p12 --ks-key-alias dev-a --ks-pass file:/dev/stdin --v1-signing-enabled true \
        --v2-signing-enabled true --v3-signing-enabled true --out /w/v1.apk /a/in.apk' < "$KD/dev-a.password" >/dev/null 2>&1
# apksigner prints «v1 false» for minSdk >= 24 even when v1 files exist (E5b): the proof is the entry list
ok_eq C14 "the selftest made a v1-signed APK (.SF entries)" "$(apk_view "$T/work/v1.apk" | grep -c '^META-INF/[^/]*\.SF$')" 1
rk c14 verify --expect "$KD/dev-a.cert-sha256" "$T/work/v1.apk"
ok_eq C14 "verify exit code" "$RC" 1
ok_eq C14 "message" "$(grep -c '^release-key: v1 signature entries present: ' "$T/io/c14.err")" 1

# ---------- C15: the original test APK (v2 only) with its own debug digest must fail on v3 ----------
sed -n 's/^apk cert sha256: //p' "$DEBUG_TXT" > "$T/work/debug.cert-sha256"
rk c15 verify --expect "$T/work/debug.cert-sha256" "$APK"
ok_eq C15 "verify exit code" "$RC" 1
ok_eq C15 "message" "$(grep -c '^release-key: v3 signature missing: ' "$T/io/c15.err")" 1

# ---------- C8: password file readable by others ----------
cp -- "$KD/dev-a.password" "$T/work/open.password"; chmod 644 "$T/work/open.password"
rk c8 sign --keystore "$KD/dev-a.p12" --name dev-a --expect "$KD/dev-a.cert-sha256" --password-file "$T/work/open.password" \
    "$APK" "$T/out/c8.apk"
ok_eq C8 "exit code" "$RC" 1
ok_eq C8 "message" "$(grep -c "^release-key: refused: password file $T/work/open.password must be mode 0600 or 0400 and owned by uid $(id -u)\$" "$T/io/c8.err")" 1
ok_eq C8 "no OUT" "$(absent "$T/out/c8.apk")" absent

# ---------- C18: wrong password ----------
rk c18 sign --keystore "$KD/dev-a.p12" --name dev-a --expect "$KD/dev-a.cert-sha256" --password-file "$KD/dev-b.password" \
    "$APK" "$T/out/c18.apk"
ok_eq C18 "exit code" "$RC" 1
ok_eq C18 "message" "$(grep -c '^release-key: signing failed (apksigner exit 2)$' "$T/io/c18.err")" 1
ok_eq C18 "no OUT, no staging" "$(absent "$T/out/c18.apk") $(leftovers "$T/out" '.sign.*')" "absent 0"

# ---------- C19: an unaligned APK is refused ----------
python3 -I - "$APK" "$T/work/unaligned.apk" <<'EOF'
import shutil, sys, zipfile
shutil.copyfile(sys.argv[1], sys.argv[2])
with zipfile.ZipFile(sys.argv[2], 'a') as z:
    start = z.start_dir
    name = 'assets/x'
    while (start + 30 + len(name)) % 4 == 0:
        name += 'x'
    z.writestr(zipfile.ZipInfo(name), b'unaligned', compress_type=zipfile.ZIP_STORED)
EOF
rk c19 sign --keystore "$KD/dev-a.p12" --name dev-a --expect "$KD/dev-a.cert-sha256" --password-file "$KD/dev-a.password" \
    "$T/work/unaligned.apk" "$T/out/c19.apk"
ok_eq C19 "exit code" "$RC" 1
ok_eq C19 "message" "$(grep -c '^release-key: refused: input is not aligned (zipalign -c -P 16 4): ' "$T/io/c19.err")" 1
ok_eq C19 "no OUT" "$(absent "$T/out/c19.apk")" absent

# ---------- C9: AAB ----------
python3 -I - "$T/work/in.aab" <<'EOF'
import os, sys, zipfile
with zipfile.ZipFile(sys.argv[1], 'w', zipfile.ZIP_DEFLATED) as z:
    z.writestr('BundleConfig.pb', os.urandom(64))
    z.writestr('base/manifest/AndroidManifest.xml', os.urandom(256))
    z.writestr('base/dex/classes.dex', os.urandom(4096))
EOF
rk c9 sign --keystore "$KD/dev-b.p12" --name dev-b --expect "$KD/dev-b.cert-sha256" --password-file "$KD/dev-b.password" \
    "$T/work/in.aab" "$T/out/b.aab"
ok_eq C9 "sign B / expect B exit code" "$RC" 0
AABV=$(own_box "$T/out/b.aab:/a/x.aab:ro" -- 'rc=0; jarsigner -verify -strict /a/x.aab >/dev/null 2>&1 || rc=$?; echo "rc $rc"
    keytool -printcert -jarfile /a/x.aab' < /dev/null 2>/dev/null)
ok_eq C9 "own jarsigner -strict exit" "$(sed -n 's/^rc //p' <<<"$AABV")" 4
ok_eq C9 "own keytool: one signer, digest of dev-b" \
    "$(grep -c '^Signer #' <<<"$AABV") $(sed -n 's/^[[:space:]]*SHA256: *//p' <<<"$AABV" | tr -d ': ' | tr 'A-F' 'a-f')" "1 $DB"
rk c9x sign --keystore "$KD/dev-b.p12" --name dev-b --expect "$KD/dev-a.cert-sha256" --password-file "$KD/dev-b.password" \
    "$T/work/in.aab" "$T/out/c9x.aab"
ok_eq C9 "B / expect A: exit code and message" \
    "$RC $(grep -c "^release-key: certificate mismatch: expected $DA got $DB\$" "$T/io/c9x.err")" "1 1"
ok_eq C9 "B / expect A: no OUT" "$(absent "$T/out/c9x.aab")" absent
rk c9p sign --keystore "$KD/dev-b.p12" --name dev-b --expect "$KD/dev-b.cert-sha256" --password-file "$KD/dev-b.password" \
    "$T/out/b.aab" "$T/out/c9p.aab"
ok_eq C9 "pre-signed bundle refused" \
    "$RC $(grep -c '^release-key: refused: bundle is already signed: ' "$T/io/c9p.err") $(absent "$T/out/c9p.aab")" "1 1 absent"
cp -- "$T/out/b.aab" "$T/work/tampered.aab"
python3 -I -c 'import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "a") as z: z.writestr("base/extra.txt", "added after signing")' \
    "$T/work/tampered.aab"
rk c9b verify --expect "$KD/dev-b.cert-sha256" "$T/work/tampered.aab"
ok_eq C9b "tampered bundle: exit code and message" \
    "$RC $(grep -c '^release-key: bundle verification failed (jarsigner exit 20): ' "$T/io/c9b.err")" "1 1"

# ---------- C6: refusals for git and Syncthing ----------
git init -q "$T/repo"
rk c6 create --dir "$T/repo/keys" --name dev-g --password generate
ok_eq C6 "git: exit code and message" \
    "$RC $(grep -c "^release-key: refused: $T/repo/keys is inside a git work tree ($T/repo)\$" "$T/io/c6.err")" "1 1"
ok_eq C6 "git: nothing created" "$(absent "$T/repo/keys")" absent
mkdir -p "$T/sync/.stfolder"
rk c6b create --dir "$T/sync/keys" --name dev-s --password generate
ok_eq C6b "Syncthing: exit code and message" \
    "$RC $(grep -c "^release-key: refused: $T/sync/keys is inside a Syncthing folder ($T/sync)\$" "$T/io/c6b.err")" "1 1"
ok_eq C6b "Syncthing: nothing created" "$(absent "$T/sync/keys")" absent
cp -p -- "$KD/dev-a.p12" "$KD/dev-a.password" "$T/sync/"
rk c6c sign --keystore "$T/sync/dev-a.p12" --name dev-a --expect "$KD/dev-a.cert-sha256" --password-file "$T/sync/dev-a.password" \
    "$APK" "$T/out/c6c.apk"
ok_eq C6c "sign with a keystore in a Syncthing folder refused" \
    "$RC $(grep -c "^release-key: refused: $T/sync/dev-a.p12 is inside a Syncthing folder ($T/sync)\$" "$T/io/c6c.err") $(absent "$T/out/c6c.apk")" \
    "1 1 absent"
# C6e: a bare repository has no .git entry above the target; only git's own boolean catches it (E11, second layer)
git init -q --bare "$T/bare.git"
rk c6e create --dir "$T/bare.git/keys" --name dev-r --password generate
ok_eq C6e "bare git dir: exit code and message" \
    "$RC $(grep -c "^release-key: refused: $T/bare.git/keys is inside a git work tree\$" "$T/io/c6e.err")" "1 1"
ok_eq C6e "bare git dir: nothing created" "$(absent "$T/bare.git/keys")" absent
n=0
for p in x.p12 x.pfx x.jks x.keystore x.password; do
    git -C "$REPO" check-ignore -q "contrib/platurum/release/$p" && n=$((n + 1))
done
ok_eq C6d ".gitignore ignores keystores and password files (of 5)" "$n" 5

# ---------- C7: no overwrite ----------
H0=$(cd "$KD" && sha256sum dev-a.p12 dev-a.password dev-a.cert.pem dev-a.cert-sha256)
rk c7 create --dir "$KD" --name dev-a --password generate
ok_eq C7 "exit code and message" "$RC $(grep -c "^release-key: refused: $KD/dev-a.p12 already exists\$" "$T/io/c7.err")" "1 1"
ok_eq C7 "files unchanged" "$(cd "$KD" && sha256sum dev-a.p12 dev-a.password dev-a.cert.pem dev-a.cert-sha256)" "$H0"

# ---------- C10: bash -x on the path where the host holds the password (generate) ----------
rk c10 --xtrace create --dir "$KD" --name dev-x --password generate
cat -- "$KD/dev-x.password" >> "$PATS" 2>/dev/null
ok_eq C10 "create under bash -x: exit code" "$RC" 0
ok_eq C10 "the run was started with bash -x" "$(grep -c '^[0-9]* *execve("/usr/bin/bash", \["bash", "-x", ' "$T/trace/c10.log")" 1
ok_eq C10 "password absent from stderr of the traced run" "$(hits_in "$T/io/c10.err")" 0

# ---------- C11: tty mode ----------
P_NEW="New password for key '"; P_REP="Repeat the password for key '"; P_SIGN="Password for key '"
rk_tty c11a "${P_NEW}tty-a': =$T/secrets/tty1.pw" "${P_REP}tty-a': =$T/secrets/tty1.pw" -- \
    create --dir "$KD" --name tty-a --password tty
ok_eq C11a "create tty (not stored): exit code" "$RC" 0
ok_eq C11a "keystore yes, password file no" "$(absent "$KD/tty-a.p12") $(absent "$KD/tty-a.password")" "present absent"
ok_eq C11a "both prompts shown" "$(grep -cF -e "${P_NEW}tty-a'" -e "${P_REP}tty-a'" "$T/tty/c11a.typescript")" 2
ok_eq C11a "password not echoed (transcript)" "$(hits_in "$T/tty/c11a.typescript")" 0
DTA=$(ks_digest "$KD/tty-a.p12" "$T/secrets/tty1.pw")
rk_tty c11b "${P_SIGN}tty-a': =$T/secrets/tty1.pw" -- \
    sign --keystore "$KD/tty-a.p12" --name tty-a --expect "$KD/tty-a.cert-sha256" --password-tty "$APK" "$T/out/t.apk"
ok_eq C11b "sign --password-tty: exit code" "$RC" 0
ok_eq C11b "digest of OUT == own keytool digest of tty-a" "$(apk_digest "$(apk_view "$T/out/t.apk")")" "$DTA"
ok_eq C11b "password not echoed (transcript)" "$(hits_in "$T/tty/c11b.typescript")" 0
rk_tty c11c "${P_NEW}tty-b': =$T/secrets/tty2.pw" "${P_REP}tty-b': =$T/secrets/tty2.pw" -- \
    create --dir "$KD" --name tty-b --password tty --store-password
ok_eq C11c "create tty --store-password: exit code" "$RC" 0
ok_eq C11c "password file 0600 and equal to the typed password" \
    "$(stat -c %a "$KD/tty-b.password" 2>&1) $(cmp -s "$KD/tty-b.password" "$T/secrets/tty2.pw" && echo equal || echo differs)" "600 equal"
rk c11cs sign --keystore "$KD/tty-b.p12" --name tty-b --expect "$KD/tty-b.cert-sha256" --password-file "$KD/tty-b.password" \
    "$APK" "$T/out/tb.apk"
ok_eq C11c "a following sign with that file: exit code" "$RC" 0
rk_tty c11d "${P_NEW}tty-c': =$T/secrets/tty3a.pw" "${P_REP}tty-c': =$T/secrets/tty3b.pw" -- \
    create --dir "$KD" --name tty-c --password tty --store-password
ok_eq C11d "entries differ: exit code and message" \
    "$RC $(grep -c '^release-key: refused: the two entries differ' "$T/tty/c11d.typescript")" "1 1"
ok_eq C11d "nothing of tty-c, no staging" "$(leftovers "$KD" 'tty-c.*') $(leftovers "$KD" '.create.*')" "0 0"

# ---------- C17: SIGKILL in the middle of create (E14) ----------
D17="$T/keys17"
RUNS=$((RUNS + 1))
setsid "${TRACE_ENV[@]}" "${STRACE[@]}" -o "$T/trace/c17.log" bash "$RK" create --dir "$D17" --name k17 --password generate \
    > "$T/io/c17.out" 2> "$T/io/c17.err" < /dev/null &
K17=$!
PG=""
for ((i = 0; i < 200; i++)); do
    PG=$(ps -o pgid= -p "$K17" 2>/dev/null | tr -d ' ')
    [ "$PG" = "$K17" ] && break
    sleep 0.01
done
SEEN=0
for ((i = 0; i < 1200; i++)); do
    [ -n "$("$REAL_DOCKER" ps -q --filter label=platurum.release=create)" ] && { SEEN=1; break; }
    sleep 0.02
done
OWN_PG=$(ps -o pgid= -p $$ | tr -d ' ')
KILLED=no
if [ "$SEEN" = 1 ] && [[ "$PG" =~ ^[0-9]+$ ]] && [ "$PG" -gt 1 ] && [ "$PG" != "$OWN_PG" ] && [ "$PG" = "$K17" ]; then
    kill -9 -- "-$PG" && KILLED=yes
fi
wait "$K17" 2>/dev/null
for ((i = 0; i < 600; i++)); do
    [ -z "$("$REAL_DOCKER" ps -q --filter label=platurum.release=create)" ] && break
    sleep 0.1
done
ok_eq C17 "create's container seen, process group killed" "$SEEN $KILLED" "1 yes"
ok_eq C17 "the container is gone before the check" "$("$REAL_DOCKER" ps -q --filter label=platurum.release=create | wc -l)" 0
ok_eq C17 "leftover staging: one .create.* of mode 700" \
    "$(leftovers "$D17" '.create.*') $(stat -c %a "$D17"/.create.* 2>/dev/null | tr '\n' ' ')" "1 700 "
ok_eq C17 "no final file placed" "$(leftovers "$D17" 'k17.*')" 0
cat -- "$D17"/.create.*/k17.password >> "$PATS" 2>/dev/null
ok_eq C17 "the leftover holds the generated password file (mode 600)" "$(stat -c %a "$D17"/.create.*/k17.password 2>&1)" 600

# ---------- C20: SIGTERM in the middle of sign leaves no OUT and no staging ----------
RUNS=$((RUNS + 1))
setsid "${TRACE_ENV[@]}" "${STRACE[@]}" -o "$T/trace/c20.log" bash "$RK" sign --keystore "$KD/dev-a.p12" --name dev-a \
    --expect "$KD/dev-a.cert-sha256" --password-file "$KD/dev-a.password" "$APK" "$T/out/c20.apk" \
    > "$T/io/c20.out" 2> "$T/io/c20.err" < /dev/null &
K20=$!
PG=""
for ((i = 0; i < 200; i++)); do
    PG=$(ps -o pgid= -p "$K20" 2>/dev/null | tr -d ' ')
    [ "$PG" = "$K20" ] && break
    sleep 0.01
done
SEEN=0
for ((i = 0; i < 1500; i++)); do
    [ -n "$("$REAL_DOCKER" ps -q --filter label=platurum.release=sign)" ] && { SEEN=1; break; }
    sleep 0.02
done
KILLED=no
if [ "$SEEN" = 1 ] && [[ "$PG" =~ ^[0-9]+$ ]] && [ "$PG" -gt 1 ] && [ "$PG" != "$OWN_PG" ] && [ "$PG" = "$K20" ]; then
    kill -TERM -- "-$PG" && KILLED=yes
fi
wait "$K20" 2>/dev/null
for ((i = 0; i < 600; i++)); do
    [ -z "$("$REAL_DOCKER" ps -q --filter label=platurum.release)" ] && break
    sleep 0.1
done
ok_eq C20 "sign's container seen, process group terminated" "$SEEN $KILLED" "1 yes"
ok_eq C20 "no OUT, no staging after the containers are gone" "$(absent "$T/out/c20.apk") $(leftovers "$T/out" '.sign.*')" "absent 0"

# ---------- stop the sampler ----------
: > "$T/sample/stop"
wait "$SAMPLER_PID"; SAMPLER_PID=""
SUM=$(cat "$T/sample/summary" 2>/dev/null)
echo "selftest: sampler: $SUM"
val() { sed -n "s/.*\b$1=\([0-9]*\).*/\1/p" <<<"$SUM"; }
ok_eq C4b "sampler saw the signing java in >= 2 rounds" "$([ "$(val java_rounds_sign)" -ge 2 ] 2>/dev/null && echo yes || echo no)" yes
ok_eq C4b "sampler saw the create java in >= 2 rounds" "$([ "$(val java_rounds_create)" -ge 2 ] 2>/dev/null && echo yes || echo no)" yes
ok_eq C4b "password in a container process cmdline or environ (hits)" "$(val hits)" 0
ok_eq C5 "every sampled java runs with -XX:-CreateCoredumpOnCrash (missing)" "$(val nocore_missing)" 0

# ---------- C5: the container boundary ----------
ok_eq C5 "inspected containers of create and sign (both >= 1)" \
    "$([ "$(grep -c '^create ' "$T/sample/inspect.txt" 2>/dev/null)" -ge 1 ] && [ "$(grep -c '^sign ' "$T/sample/inspect.txt" 2>/dev/null)" -ge 1 ] && echo yes || echo no)" yes
# network, user, read-only root, capabilities, core limit, security options, privileged, pid and ipc namespaces
BOUNDARY="none|$UG|true|[\"ALL\"]|[{\"Name\":\"core\",\"Hard\":0,\"Soft\":0}]|[\"no-new-privileges\"]|false||private"
ok_eq C5 "inspected containers not matching the boundary" \
    "$(cut -d' ' -f2- "$T/sample/inspect.txt" 2>/dev/null | grep -cvxF -- "$BOUNDARY")" 0
grep -vF -- " $BOUNDARY" "$T/sample/inspect.txt" 2>/dev/null | sed 's/^/selftest: inspect mismatch: /'
SHIM=$(python3 -I - "$SHIM_LOG" "$T" "$HOME" "$IMAGE" "$UG" <<'EOF'
import re, sys
log, T, home, image, ug = sys.argv[1:6]
VAL = {'--network', '--user', '--tmpfs', '--workdir', '-e', '--cap-drop', '--security-opt', '--pids-limit', '--ulimit',
       '--label', '-v', '--entrypoint'}
REQ = {('--rm', None), ('-i', None), ('--network', 'none'), ('--user', ug), ('--read-only', None), ('--tmpfs', '/tmp'),
       ('--workdir', '/tmp'), ('-e', 'HOME=/tmp'), ('--cap-drop', 'ALL'), ('--security-opt', 'no-new-privileges'),
       ('--pids-limit', '256'), ('--ulimit', 'core=0'), ('--entrypoint', '/bin/bash')}
st = r'[A-Za-z0-9]{6}'
MOUNTS = {
    'create': [r'^(?P<s>/.+/\.create\.' + st + '/ks):/out:rw$'],
    'precheck': [r'^(?P<s>/.+):/in/input\.(apk|aab):ro$'],
    'sign': [r'^(?P<s>/.+):/key/ks\.p12:ro$', r'^(?P<s>/.+):/in/input\.(apk|aab):ro$', r'^(?P<s>/.+/\.sign\.' + st + '):/out:rw$'],
    'verify': [r'^(?P<s>/.+):/in/input\.(apk|aab):ro$'],
}
bad, counts = [], {}
for line in open(log, encoding='utf-8', errors='replace'):
    a = line.rstrip('\n').split('\x1f')[:-1]
    if not a or a[0] != 'run':
        continue
    seen, mounts, label, i = set(), [], None, 1
    while i < len(a) and a[i] != image:
        t = a[i]
        if t in VAL:
            v = a[i + 1]; i += 2
            if t == '-v': mounts.append(v); continue
            if t == '--label':
                m = re.match(r'^platurum\.release=([a-z]+)$', v)
                if not m: bad.append('label ' + v)
                else: label = m.group(1)
                continue
            if (t, v) not in REQ: bad.append('flag %s %s' % (t, v))
            seen.add((t, v))
        else:
            if (t, None) not in REQ: bad.append('token ' + t)
            seen.add((t, None)); i += 1
    if i >= len(a): bad.append('no image'); continue
    miss = REQ - seen
    if miss: bad.append('missing %s' % sorted(miss, key=str))
    counts[label] = counts.get(label, 0) + 1
    pats = MOUNTS.get(label)
    if pats is None or len(mounts) != len(pats):
        bad.append('mounts of %s: %d' % (label, len(mounts))); continue
    for m, p in zip(mounts, pats):
        mm = re.match(p, m)
        if not mm: bad.append('mount %s' % m); continue
        s = mm.group('s')
        if not s.startswith(T + '/'): bad.append('mount source outside the temp tree')
        for h in (home, T + '/home'):
            if s == h or h.startswith(s.rstrip('/') + '/'): bad.append('mount of HOME or a parent')
        if re.search(r'(^|/)(\.ssh|\.docker)(/|$)|docker\.sock', s): bad.append('forbidden mount')
print('runs ' + ' '.join('%s=%d' % (k, counts.get(k, 0)) for k in ('create', 'precheck', 'sign', 'verify')))
print('violations %d' % len(bad))
for b in bad[:5]: print('  ' + b)
EOF
)
while IFS= read -r l; do echo "selftest: shim: $l"; done <<<"$SHIM"
ok_eq C5 "shim saw runs of every container kind (each >= 1)" \
    "$(sed -n 's/^runs //p' <<<"$SHIM" | grep -cE '^create=[1-9][0-9]* precheck=[1-9][0-9]* sign=[1-9][0-9]* verify=[1-9][0-9]*$')" 1
ok_eq C5 "docker run calls violating the flag set or the mount whitelist" "$(sed -n 's/^violations //p' <<<"$SHIM")" 0

# ---------- C4: the password never appears ----------
ok_eq C4a "one strace log per release-key.sh run" "$(find "$T/trace" -name '*.log' | wc -l)" "$RUNS"
ok_eq C4a "strace logs without any execve" "$(grep -L 'execve(' "$T"/trace/*.log | wc -l)" 0
ok_eq C4a "password in argv/envp of any traced host process" "$(hits_in "$T/trace")" 0
ok_eq C4d "password in stdout/stderr/transcripts of any run" "$(hits_in "$T/io" "$T/tty")" 0
ok_eq C4d "password in the docker shim log" "$(hits_in "$SHIM_LOG")" 0
ok_eq C4e "files holding a password, outside password files and the selftest's own copies" \
    "$(grep -rlaF -D skip -f "$PATS" --exclude='*.password' --exclude-dir=secrets -- "$T" 2>/dev/null | wc -l)" 0
ok_eq C4e "pattern file: passwords known (tty 4 + generated 4), no empty line" \
    "$(awk 'length == 0 { e++ } END { print NR, e + 0 }' "$PATS")" "8 0"
# C4c — LINTER (reads product source as text): in the container scripts `$pw` appears only as
# `printf "%s\n" "$pw" |`; on the host side only in builtins of the allowed forms
LINT=$(python3 -I - "$RK" "$SELF_DIR/selftest.sh" <<'EOF'
import re, sys
rk, st = open(sys.argv[1]).read().splitlines(), open(sys.argv[2]).read().splitlines()
ALLOWED = [
    r'^\s*printf "%s\\n" "\$pw" \| keytool ',                           # container
    r'^\s*\( set -o noclobber; printf \'%s\\n\' "\$pw" > "\$STAGING/\$name\.password" \)$',
    r'^\s*out=\$\(printf \'%s\\n\' "\$pw" \| box create ',
    r'^\s*printf \'%s\\n\' "\$pw" \| box sign ',
    r'^\s*\[ "\$\{#pw\}" = "\$GEN_LEN" \] \|\| die ',
    r'^\s*valid_tty_password "\$pw"$',
    r'^\s*\[ "\$pw" = "\$pw2" \] \|\| \{ pw=; pw2=; die ',
    r'^\s*printf -v "\$2" \'%s\' "\$__v"$',
    r'^\s*pw=\$\{raw:0:\$GEN_LEN\}$',
]
bad = [l for l in rk if re.search(r'\$\{?(pw2?|__v|raw)\b', l) and not any(re.search(a, l) for a in ALLOWED)
       and not re.search(r'^\s*raw=\$\(LC_ALL=C tr ', l)]
# the selftest never loads a password into a variable and greps passwords only with -f
bad += ['selftest: ' + l for l in st if re.search(r'\$\(<|read [^#]*< *"?\$[A-Za-z_]*/?[^ ]*\.(pw|password)', l)]
bad += ['selftest grep: ' + l for l in st if 'PATS' in l and re.search(r'\bgrep\b', l) and '-f "$PATS"' not in l]
print(len(bad))
for b in bad[:5]: print('  ' + b.strip())
EOF
)
ok_eq C4c "LINTER: lines handling the password outside the allowed forms" "$(head -n1 <<<"$LINT")" 0
[ "$(head -n1 <<<"$LINT")" = 0 ] || tail -n +2 <<<"$LINT"

# ---------- C12: everything is removed ----------
ok_eq C12 "no platurum.release container left" "$("$REAL_DOCKER" ps -aq --filter label=platurum.release | wc -l)" 0
rm -rf -- "$T"
ok_eq C12 "temp dir with all throwaway keys removed" "$(absent "$T")" absent

echo "selftest: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
