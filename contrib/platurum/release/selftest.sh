#!/usr/bin/env bash
# Selftest of release-key.sh with throwaway keys in a temporary directory (deleted at the end).
#
# usage: release-key.sh selftest [--apk TEST_APK]
#   TEST_APK  an aligned, debug-signed APK to copy (default: the test build named below, in the build area of
#             build-test-apk.sh); the expected certificate of its debug signature is read from TEST_APK's sibling
#             .txt (written by build-test-apk.sh)
# Run it from a git work tree of this repository (one cell checks the repository's .gitignore). It needs the key image
# (release-key.sh image) and the builder image (the signing image it pins and signs with); where APK builds rebuild
# that image on the same machine, run it under their lock.
#
# Every release-key.sh run is traced with strace (execve with argv and envp of every host process, short ones
# included) under `env -i`, and every docker call goes through a shim that logs its argv and its core limits and
# copies the docker CLI's stdout and stderr (which carry the containers' output) into the temp tree. While
# containers run, a sampler reads the cmdline and environ of the processes in the labelled containers' cgroups,
# matching in memory against the throwaway passwords; it records only hit counts. Passwords are handed to grep only
# as `-f FILE`.
# Cells print PASS/FAIL lines; the exit code is 0 only if every cell passed.
# PLATURUM_SELFTEST_FLIP=1 replaces every expected value with a wrong one: every cell must fail (proof that each
# assertion can fail at all).

# The container scripts are single-quoted on purpose: they expand inside the container, not here.
# shellcheck disable=SC2016
set -Euo pipefail
umask 077

fatal() { echo "selftest: cannot run: $*" >&2; exit 2; }
SELF_DIR=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
RK="$SELF_DIR/release-key.sh"
command -v git >/dev/null || fatal "git not found"
REPO=$(git -C "$SELF_DIR" rev-parse --show-toplevel 2>/dev/null) \
    || fatal "$SELF_DIR is not inside a git work tree; run the selftest from a checkout of the repository"
COMMON_DIR=$(git -C "$SELF_DIR" rev-parse --path-format=absolute --git-common-dir)
BUILD_DIR="${PLATURUM_BUILD_DIR:-$(dirname "$COMMON_DIR")/.apk-build}"   # as build-test-apk.sh
IMAGE=electrum-android-builder-img-platurum:latest
# the key image, spelled here independently of the product (its RepoDigest read on 26.11.2026)
KEY_REF=eclipse-temurin@sha256:7a65df4b22d2de92d4e04056e884f3b9122d70b21e2847fd66084278bd0ce037
KEY_TAG=platurum-release-jre:7a65df4b22d2
SIGNER=platurum-release-signer
BT=/opt/android/android-sdk/build-tools/36.0.0
APK_SRC="$BUILD_DIR/out/Platurum-test-2026-11-26-182844-arm64-v8a-43b47cffe.apk"
FLIP=${PLATURUM_SELFTEST_FLIP:-0}
UG="$(id -u):$(id -g)"

while [ $# -gt 0 ]; do
    case "$1" in
        --apk) [ $# -ge 2 ] || { echo "--apk needs a file" >&2; exit 2; }; APK_SRC=$2; shift 2 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

for c in docker strace script python3 setsid; do command -v "$c" >/dev/null || fatal "$c not found"; done
REAL_DOCKER=$(command -v docker)
# the image ID the product must pin and run by, read here independently of the product
PIN_ID=$("$REAL_DOCKER" image inspect -f '{{.Id}}' "$IMAGE" 2>/dev/null) || fatal "image $IMAGE not found"
[[ "$PIN_ID" =~ ^sha256:[0-9a-f]{64}$ ]] || fatal "unexpected image ID form: $PIN_ID"
KEY_ID=$("$REAL_DOCKER" image inspect -f '{{.Id}}' "$KEY_REF" 2>/dev/null) || fatal "key image $KEY_REF not found (release-key.sh image)"
[[ "$KEY_ID" =~ ^sha256:[0-9a-f]{64}$ ]] || fatal "unexpected image ID form: $KEY_ID"
[ "$KEY_ID" != "$PIN_ID" ] || fatal "the key image and the builder image are one image"
# the tags of this tool before the run (C12c) and the caller's real default key directory (M4: never touched)
own_tags() { "$REAL_DOCKER" image ls --format '{{.Repository}}:{{.Tag}}' | grep -E '^platurum-(release|selftest)-' | sort; }
TAGS0=$(own_tags)
REAL_DEFAULT="${HOME:-/nonexistent}/.local/share/platurum-release"
REAL_DEFAULT0=$(stat -c '%i %Y' -- "$REAL_DEFAULT" 2>/dev/null || echo absent)
[ -f "$APK_SRC" ] || fatal "test APK not found: $APK_SRC (give one with --apk)"
DEBUG_TXT="${APK_SRC%.apk}.txt"
[ -f "$DEBUG_TXT" ] || fatal "no $DEBUG_TXT next to the test APK"
# the cells find their containers by label; a real create/sign running now would be sampled or waited on
[ -z "$("$REAL_DOCKER" ps -q --filter label=platurum.release)" ] || fatal "a platurum.release container is running"
# the product's runs start with the soft core limit raised to the hard one, so that its own `ulimit -c 0` is what
# makes it 0 (cell C25)
CORE_HARD=$(ulimit -H -c)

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
Z_ID=""; Z_TAG=""
# removes the tags this run made (never one that existed before it); untags only where the image keeps another tag,
# except the selftest's own image Z, which goes with its last tag
cleanup_tags() {
    local t id n
    while IFS= read -r t; do
        [ -n "$t" ] || continue
        grep -qxF -- "$t" <<<"$TAGS0" && continue
        id=$("$REAL_DOCKER" image inspect -f '{{.Id}}' "$t" 2>/dev/null) || continue
        n=$("$REAL_DOCKER" image inspect -f '{{len .RepoTags}}' "$id" 2>/dev/null || echo 0)
        if [ -n "$Z_ID" ] && [ "$id" = "$Z_ID" ] || [ "$n" -gt 1 ]; then
            "$REAL_DOCKER" rmi "$t" >/dev/null 2>&1
        else
            echo "selftest: kept tag $t (its image has no other tag)"
        fi
    done < <(own_tags)
    if [ -n "$Z_ID" ] && "$REAL_DOCKER" image inspect "$Z_ID" >/dev/null 2>&1; then "$REAL_DOCKER" rmi "$Z_ID" >/dev/null 2>&1; fi
}
finish() {
    if [ -n "$SAMPLER_PID" ]; then : > "$T/sample/stop" 2>/dev/null; wait "$SAMPLER_PID" 2>/dev/null; fi
    cleanup_tags
    [ -z "${T:-}" ] || [ ! -d "$T" ] || rm -rf -- "$T"
}
trap finish EXIT
trap 'exit 130' INT TERM HUP
mkdir -p "$T"/{bin,home,tmp,trace,io,secrets,keys,out,work,sample,tty,dockerio,pin}
PATS="$T/secrets/all.pat"   # one password per line, never an empty line
: > "$PATS"
SHIM_LOG="$T/shim.log"
: > "$SHIM_LOG"
: > "$T/dockerio/stdout"; : > "$T/dockerio/stderr"

echo "selftest: temp dir $T"
# the endpoint the traced runs use (env -i, temporary HOME) and the caller's
EP_TRACED=$(env -i PATH=/usr/bin:/bin HOME="$T/home" docker context inspect -f '{{.Endpoints.docker.Host}}' 2>/dev/null || echo "?")
EP_CALLER=$(docker context inspect -f '{{.Endpoints.docker.Host}}' 2>/dev/null || echo "?")
echo "selftest: docker endpoint of the traced runs: $EP_TRACED; of the caller: $EP_CALLER"
[ "$EP_TRACED" = "$EP_CALLER" ] || echo "WARNING: the selftest does not test the daemon that real use goes to"
# host facts, printed, not cells
if [ -z "$(swapon --show --noheadings 2>/dev/null)" ]; then echo "selftest: swap: none"
else echo "selftest: swap: present (a JVM heap holding a password may be paged out)"; fi
CORE_PATTERN=$(cat /proc/sys/kernel/core_pattern 2>/dev/null || echo "?")
case "$CORE_PATTERN" in
    '|'*) echo "selftest: core dumps: piped to a handler; the kernel does not apply the core limit to it ($CORE_PATTERN)"; WARN_EXP=1 ;;
    *) echo "selftest: core dumps: written as files, the core limit 0 stops them ($CORE_PATTERN)"; WARN_EXP=0 ;;
esac

# ---------- the docker shim (C4d, C5, C25) ----------
# logs one record per call (the core limits it inherited, then argv), then copies the CLI's stdout and stderr into
# $T/dockerio (stdin, which carries the password, is passed through untouched)
{
    echo '#!/bin/bash'
    printf 'LOG=%q IO=%q\n' "$SHIM_LOG" "$T/dockerio"
    printf '%s\n' '{ printf "core=%s %s\x1f" "$(ulimit -S -c)" "$(ulimit -H -c)"; printf "%s\x1f" "$@"; printf "\n"; } >> "$LOG"'
    printf '%s\n' 'exec > >(exec tee -a "$IO/stdout") 2> >(exec tee -a "$IO/stderr" >&2)'
    printf 'exec %q "$@"\n' "$REAL_DOCKER"
} > "$T/bin/docker"
chmod 700 "$T/bin/docker"
# a fake ssh first in PATH (N1): the docker CLI would start it for an ssh:// endpoint; it only leaves a canary
printf '#!/bin/sh\n: > %q\nexit 255\n' "$T/ssh-canary" > "$T/bin/ssh"
chmod 700 "$T/bin/ssh"
# a fake docker for the network branch of `image` (M9): logs argv, answers like a daemon without the key image
mkdir -p "$T/fake"
FAKE_ID="sha256:$(printf 'f%.0s' {1..64})"
{
    echo '#!/bin/bash'
    printf 'LOG=%q STATE=%q ID=%q\n' "$T/fake/log" "$T/fake/present" "$FAKE_ID"
    printf '%s\n' 'printf "%s\n" "$*" >> "$LOG"' \
        'case "$1" in' \
        '    context) echo unix:///var/run/docker.sock ;;' \
        '    image) [ -e "$STATE" ] || exit 1; echo "$ID" ;;' \
        '    pull) : > "$STATE"; echo "fake pull" ;;' \
        '    tag) ;;' \
        '    *) exit 3 ;;' \
        'esac'
} > "$T/fake/docker"
chmod 700 "$T/fake/docker"

TRACE_ENV=(env -i "PATH=$T/bin:/usr/local/bin:/usr/bin:/bin" LANG=C "HOME=$T/home" "TMPDIR=$T/tmp")
STRACE=(strace -f -qq -e trace=execve -e signal=none -v -s 65535)
RUNS=0
RK_ENV=()   # extra VAR=VALUE entries for the next rk run only

# rk ID [--xtrace] ARGS... -> RC, $T/io/ID.out, $T/io/ID.err
rk() {
    local id=$1; shift
    local bx=()
    if [ "$1" = --xtrace ]; then bx=(-x); shift; fi
    RUNS=$((RUNS + 1))
    ( ulimit -S -c "$CORE_HARD"; exec "${TRACE_ENV[@]}" "${RK_ENV[@]}" "${STRACE[@]}" -o "$T/trace/$id.log" \
        bash "${bx[@]}" "$RK" "$@" ) > "$T/io/$id.out" 2> "$T/io/$id.err" < /dev/null
    RC=$?
    RK_ENV=()
}

# rk_tty ID PROMPT=FILE... -- ARGS...: runs release-key.sh on a pty (script(1)); each FILE is sent only after its
# PROMPT has appeared in the transcript (input that arrives before `read -s` would be echoed)
rk_tty() {
    local id=$1; shift
    local feeds=()
    while [ "$1" != -- ]; do feeds+=("$1"); shift; done
    shift
    RUNS=$((RUNS + 1))
    local cmd fifo="$T/tty/$id.fifo" ts="$T/tty/$id.typescript" f prompt file n i spid
    printf -v cmd '%q ' "${TRACE_ENV[@]}" "${RK_ENV[@]}" "${STRACE[@]}" -o "$T/trace/$id.log" bash "$RK" "$@"
    RK_ENV=()
    mkfifo "$fifo"
    ( ulimit -S -c "$CORE_HARD"; exec script -q -f -e -c "$cmd" "$ts" ) < "$fifo" > "$T/io/$id.out" 2> "$T/io/$id.err" &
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

# mk ID ARGS... -> RC, $T/io/ID.out, $T/io/ID.err: `make -C <this directory> ARGS...`, traced like rk, in a session of
# its own (no controlling terminal: a password prompt fails instead of waiting)
mk() {
    local id=$1; shift
    RUNS=$((RUNS + 1))
    ( ulimit -S -c "$CORE_HARD"; exec setsid -w "${TRACE_ENV[@]}" "${RK_ENV[@]}" "${STRACE[@]}" -o "$T/trace/$id.log" \
        make -C "$SELF_DIR" "$@" ) > "$T/io/$id.out" 2> "$T/io/$id.err" < /dev/null
    RC=$?
    RK_ENV=()
}

# own container for the selftest's independent readings (never through the shim, never labelled platurum.release)
own_box() {
    local mounts=()
    while [ "$1" != -- ]; do mounts+=(-v "$1"); shift; done
    shift
    local script=$1; shift
    "$REAL_DOCKER" run --rm -i --pull never --network none --user "$UG" --read-only --tmpfs /tmp --workdir /tmp -e HOME=/tmp \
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

# ---------- sampler (C4b, C5 inspect) ----------
sampler() {
    local cid pid cg p label seen_java round_java_sign=0 round_java_create=0 hits=0 nocore=0 js jc cmdl comm line
    local -A inspected=()
    while [ ! -e "$T/sample/stop" ]; do
        js=0; jc=0
        for cid in $("$REAL_DOCKER" ps -q --filter label=platurum.release 2>/dev/null); do
            # a container gone since `docker ps` makes inspect fail with an empty line on stdout: keep only a reading
            if [ -z "${inspected[$cid]:-}" ] && line=$("$REAL_DOCKER" inspect -f '{{index .Config.Labels "platurum.release"}} {{.HostConfig.NetworkMode}}|{{.Config.User}}|{{.HostConfig.ReadonlyRootfs}}|{{json .HostConfig.CapDrop}}|{{json .HostConfig.Ulimits}}|{{json .HostConfig.SecurityOpt}}|{{.HostConfig.Privileged}}|{{.HostConfig.PidMode}}|{{.HostConfig.IpcMode}}' \
                    "$cid" 2>/dev/null) && [ -n "$line" ]; then
                printf '%s\n' "$line" >> "$T/sample/inspect.txt"; inspected[$cid]=1
            fi
            pid=$("$REAL_DOCKER" inspect -f '{{.State.Pid}}' "$cid" 2>/dev/null) || continue
            label=$("$REAL_DOCKER" inspect -f '{{index .Config.Labels "platurum.release"}}' "$cid" 2>/dev/null) || continue
            cg=$(sed -n 's/^0:://p' "/proc/$pid/cgroup" 2>/dev/null) || continue
            [ -n "$cg" ] || continue
            while read -r p; do
                grep -qaF -f "$PATS" "/proc/$p/cmdline" 2>/dev/null && hits=$((hits + 1))
                grep -qaF -f "$PATS" "/proc/$p/environ" 2>/dev/null && hits=$((hits + 1))
                comm=$( { cat "/proc/$p/comm"; } 2>/dev/null ) || continue
                cmdl=$( { tr '\0' '\n' < "/proc/$p/cmdline"; } 2>/dev/null ) || continue
                # an exec between the reads would pair one program's argv with another's name: read the name again
                [ "$( { cat "/proc/$p/comm"; } 2>/dev/null )" = "$comm" ] || continue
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
ok_eq C1 "no image pin after create (pin writes it)" "$(absent "$KD/dev-a.image-id")" absent
# C26: the keystore is placed last — the order of create's links, read from its execve trace
LN=$(grep -oE '^[0-9]+ +execve\("[^"]*/ln", \["ln", "-T", "--", "[^"]*", "[^"]*"' "$T/trace/c1a.log" | sed -E 's/.*", "([^"]*)"$/\1/')
ok_eq C26 "create of dev-a: number of placed files, the last one placed" \
    "$(grep -c . <<<"$LN") $(basename -- "$(tail -n1 <<<"$LN")")" "4 dev-a.p12"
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
# C1b: the generator (a weak generator would keep "43 characters" green)
ok_eq C1b "password has upper and lower letters" \
    "$(grep -c '[A-Z]' "$KD/dev-a.password") $(grep -c '[a-z]' "$KD/dev-a.password")" "1 1"
ok_eq C1b "two creates give different passwords" \
    "$(cmp -s "$KD/dev-a.password" "$KD/dev-b.password" && echo same || echo different)" different

# ---------- P: pin the reviewed signing image (N3: the reviewed ID; N2: a tag per ID) ----------
PP="$T/pinp"; mkdir -m 700 "$PP"; cp -- "$KD/dev-a.cert-sha256" "$PP/dev-a.cert-sha256"
shim_runs() { grep -c $'^core=[^\x1f]*\x1frun\x1f' "$SHIM_LOG"; }
R0=$(shim_runs)
rk p1 pin --expect "$PP/dev-a.cert-sha256" --image "$IMAGE"
ok_eq P1 "no --reviewed: exit code, message, no pin" \
    "$RC $(grep -c '^release-key: refused: --reviewed IMAGE_ID is required: the ID of the image whose Dockerfile and inputs you reviewed (README "The image pin")$' "$T/io/p1.err") $(absent "$PP/dev-a.image-id")" \
    "1 1 absent"
rk p2 pin --expect "$PP/dev-a.cert-sha256" --image "$IMAGE" --reviewed "$KEY_ID"
ok_eq P2 "the reviewed ID is not the image's: exit code, message, no pin" \
    "$RC $(grep -c "^release-key: refused: the image $IMAGE is $PIN_ID, not the reviewed $KEY_ID\$" "$T/io/p2.err") $(absent "$PP/dev-a.image-id")" \
    "1 1 absent"
ok_eq P2 "no container was started by P1 and P2" "$(( $(shim_runs) - R0 ))" 0
rk p4 pin --expect "$PP/dev-a.cert-sha256" --image "$KEY_REF" --reviewed "$KEY_ID"
ok_eq P4 "the key image as signing image: exit code, message, no pin, no signer tag" \
    "$RC $(grep -c "^release-key: refused: the image $KEY_ID lacks the signing tools (apksigner, zipalign, jarsigner, keytool, unzip)\$" "$T/io/p4.err") $(absent "$PP/dev-a.image-id") $("$REAL_DOCKER" image inspect "$SIGNER:${KEY_ID#sha256:}" >/dev/null 2>&1 && echo tagged || echo untagged)" \
    "1 1 absent untagged"
mkdir -m 700 "$T/pin6"; cp -- "$KD/dev-a.cert-sha256" "$T/pin6/dev-a.cert-sha256"
printf 'not a pin\n' > "$T/work/pin6-target"; ln -s -- "$T/work/pin6-target" "$T/pin6/dev-a.image-id"
rk p6 pin --expect "$T/pin6/dev-a.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq P6 "the pin is a symlink: exit code, message, its target unchanged" \
    "$RC $(grep -c "^release-key: refused: $T/pin6/dev-a.image-id is not a regular file\$" "$T/io/p6.err") $(cat -- "$T/work/pin6-target")" \
    "1 1 not a pin"
H_A=$(cd "$KD" && sha256sum dev-a.p12 dev-a.password dev-a.cert.pem dev-a.cert-sha256)
rk p3a pin --expect "$KD/dev-a.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq P3 "pin dev-a: exit code, the line, the pin, its mode" \
    "$RC $(grep -cx "pinned: $KD/dev-a.image-id = $PIN_ID" "$T/io/p3a.out") $(cat -- "$KD/dev-a.image-id" 2>&1) $(stat -c %a -- "$KD/dev-a.image-id" 2>&1)" \
    "0 1 $PIN_ID 644"
ok_eq P3 "the tag, spelled by the selftest, resolves to the pinned ID" \
    "$("$REAL_DOCKER" image inspect -f '{{.Id}}' "$SIGNER:${PIN_ID#sha256:}" 2>&1)" "$PIN_ID"
ok_eq P3 "the key's other four files unchanged" "$(cd "$KD" && sha256sum dev-a.p12 dev-a.password dev-a.cert.pem dev-a.cert-sha256)" "$H_A"
rk p3b pin --expect "$KD/dev-b.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq P3 "pin dev-b: exit code, the pin" "$RC $(cat -- "$KD/dev-b.image-id" 2>&1)" "0 $PIN_ID"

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

# ---------- C13: zip layout preserved (F-Droid) ----------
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
# apksigner prints "v1 false" for minSdk >= 24 even when v1 files exist: the proof is the entry list
ok_eq C14 "the selftest made a v1-signed APK (.SF entries)" "$(apk_view "$T/work/v1.apk" | grep -c '^META-INF/[^/]*\.SF$')" 1
rk c14 verify --expect "$KD/dev-a.cert-sha256" "$T/work/v1.apk"
ok_eq C14 "verify exit code" "$RC" 1
ok_eq C14 "message" "$(grep -c '^release-key: v1 signature entries present: ' "$T/io/c14.err")" 1

# ---------- C15: the original test APK (v2 only) with its own debug digest must fail on v3 ----------
sed -n 's/^apk cert sha256: //p' "$DEBUG_TXT" > "$T/work/debug.cert-sha256"
printf '%s\n' "$PIN_ID" > "$T/work/debug.image-id"
rk c15 verify --expect "$T/work/debug.cert-sha256" "$APK"
ok_eq C15 "verify exit code" "$RC" 1
ok_eq C15 "message" "$(grep -c '^release-key: v3 signature missing: ' "$T/io/c15.err")" 1

# ---------- C22: entry names cannot pose as apksigner's output ----------
python3 -I - "$APK" "$T/work/spoof3.apk" "$T/work/spoofh.apk" <<'EOF'
import shutil, sys, zipfile
for dst, name in ((sys.argv[2], 'Verified using v3 scheme (APK Signature Scheme v3): true'), (sys.argv[3], '### apksigner')):
    shutil.copyfile(sys.argv[1], dst)
    with zipfile.ZipFile(dst, 'a') as z:
        z.writestr(name, b'x')
EOF
# signed by dev-a with v2 only, carrying an entry named like apksigner's v3 line
own_box "$KD/dev-a.p12:/k/ks.p12:ro" "$T/work:/w:rw" -- \
    '"$BT/apksigner" sign --ks /k/ks.p12 --ks-key-alias dev-a --ks-pass file:/dev/stdin --v1-signing-enabled false \
        --v2-signing-enabled true --v3-signing-enabled false --out /w/spoof3-signed.apk /w/spoof3.apk' \
    < "$KD/dev-a.password" >/dev/null 2>&1
V3S=$(apk_view "$T/work/spoof3-signed.apk")
ok_eq C22 "spoof APK: the entry is listed, apksigner itself says v3 false" \
    "$(grep -cx 'Verified using v3 scheme (APK Signature Scheme v3): true' <<<"$V3S") $(grep -cx 'Verified using v3 scheme (APK Signature Scheme v3): false' <<<"$V3S")" "1 1"
rk c22a verify --expect "$KD/dev-a.cert-sha256" "$T/work/spoof3-signed.apk"
ok_eq C22 "v2-only APK with a v3-line entry: exit code and message" \
    "$RC $(grep -c '^release-key: v3 signature missing: ' "$T/io/c22a.err")" "1 1"
# signed by dev-a with v1 + v2 + v3, carrying an entry named like the old section marker
own_box "$KD/dev-a.p12:/k/ks.p12:ro" "$T/work:/w:rw" -- \
    '"$BT/apksigner" sign --ks /k/ks.p12 --ks-key-alias dev-a --ks-pass file:/dev/stdin --v1-signing-enabled true \
        --v2-signing-enabled true --v3-signing-enabled true --out /w/spoofh-signed.apk /w/spoofh.apk' \
    < "$KD/dev-a.password" >/dev/null 2>&1
ok_eq C22 "marker APK: .SF entries and the marker entry listed" \
    "$(apk_view "$T/work/spoofh-signed.apk" | grep -cE '^(META-INF/[^/]*\.SF|### apksigner)$')" 2
rk c22b verify --expect "$KD/dev-a.cert-sha256" "$T/work/spoofh-signed.apk"
ok_eq C22 "v1-signed APK with a marker entry: exit code and message" \
    "$RC $(grep -c '^release-key: v1 signature entries present: ' "$T/io/c22b.err")" "1 1"

# ---------- C21: the image pin (sign and verify run only the image that made the key) ----------
P="$T/pin"
BAD_ID="${PIN_ID%?}$([ "${PIN_ID: -1}" = 0 ] && echo 1 || echo 0)"   # a well-formed ID that no image has
for n in nopin gw tag gone; do cp -- "$KD/dev-a.cert-sha256" "$P/$n.cert-sha256"; done
cp -- "$KD/dev-a.image-id" "$P/gw.image-id"; chmod 664 "$P/gw.image-id"
printf '%s\n' "$IMAGE" > "$P/tag.image-id"
printf '%s\n' "$BAD_ID" > "$P/gone.image-id"
shim_runs() { grep -c $'^core=[^\x1f]*\x1frun\x1f' "$SHIM_LOG"; }
R0=$(shim_runs)
c21() {   # c21 ID PIN_NAME -> signs with dev-a and that pin
    rk "$1" sign --keystore "$KD/dev-a.p12" --name dev-a --expect "$P/$2.cert-sha256" --password-file "$KD/dev-a.password" \
        "$APK" "$T/out/$1.apk"
}
c21 c21a nopin
ok_eq C21 "no pin: exit code, message, no OUT" \
    "$RC $(grep -c "^release-key: refused: image pin $P/nopin.image-id is not a regular file; pin the reviewed signing image first: release-key.sh pin (README \"The image pin\")\$" "$T/io/c21a.err") $(absent "$T/out/c21a.apk")" "1 1 absent"
c21 c21b gw
ok_eq C21 "group-writable pin: exit code, message, no OUT" \
    "$RC $(grep -c "^release-key: refused: image pin $P/gw.image-id must be owned by uid $(id -u) and not writable by group or others\$" "$T/io/c21b.err") $(absent "$T/out/c21b.apk")" "1 1 absent"
c21 c21c tag
ok_eq C21 "a tag in the pin: exit code, message, no OUT" \
    "$RC $(grep -c "^release-key: refused: $P/tag.image-id does not hold one image ID (sha256: and 64 hex digits)\$" "$T/io/c21c.err") $(absent "$T/out/c21c.apk")" "1 1 absent"
c21 c21d gone
ok_eq C21 "pinned ID of no image: exit code, message, no OUT, no staging" \
    "$RC $(grep -c "^release-key: refused: the pinned image $BAD_ID is not present; re-pin only after a deliberate image update (README)\$" "$T/io/c21d.err") $(absent "$T/out/c21d.apk") $(leftovers "$T/out" '.sign.*')" "1 1 absent 0"
rk c21e verify --expect "$P/gone.cert-sha256" "$T/out/a.apk"
ok_eq C21 "verify with a pinned ID of no image: exit code and message" \
    "$RC $(grep -c "^release-key: refused: the pinned image $BAD_ID is not present; re-pin only after a deliberate image update (README)\$" "$T/io/c21e.err")" "1 1"
ok_eq C21 "no container was started by the five refused runs" "$(( $(shim_runs) - R0 ))" 0

# ---------- P5/P7 (N2): one tag per pinned ID keeps it from docker image prune; a re-run restores a lost tag ----------
# Z: a throwaway image committed from the builder image (a container created, never started, removed at once)
ZR=$(head -c 6 /dev/urandom | od -An -tx1 | tr -d ' \n')
Z_TAG="platurum-selftest-z:$ZR"
ZC=$("$REAL_DOCKER" create --user "$UG" --network none --label platurum.selftest=1 "$PIN_ID" true 2>/dev/null)
"$REAL_DOCKER" commit --change "LABEL platurum.selftest.z=$ZR" "$ZC" "$Z_TAG" >/dev/null 2>&1
"$REAL_DOCKER" rm "$ZC" >/dev/null 2>&1
Z_ID=$("$REAL_DOCKER" image inspect -f '{{.Id}}' "$Z_TAG" 2>/dev/null)
printf '%s\n' "$Z_ID" > "$T/z-id"
ok_eq P5 "throwaway image Z: a new ID, tagged only by the selftest" \
    "$([[ "$Z_ID" =~ ^sha256:[0-9a-f]{64}$ ]] && [ "$Z_ID" != "$PIN_ID" ] && echo new || echo none) $("$REAL_DOCKER" image inspect -f '{{json .RepoTags}}' "$Z_ID" 2>&1)" \
    "new [\"$Z_TAG\"]"
PZ="$T/pinz"; mkdir -m 700 "$PZ"; cp -p -- "$KD/dev-a.p12" "$KD/dev-a.password" "$KD/dev-a.cert-sha256" "$PZ/"
rk p5 pin --expect "$PZ/dev-a.cert-sha256" --image "$Z_TAG" --reviewed "$Z_ID"
P5RC=$RC
"$REAL_DOCKER" rmi "$Z_TAG" >/dev/null 2>&1
# docker image prune (not run here: the host is shared) removes exactly the dangling images
ok_eq P5 "pin Z, then Z's own tag removed: exit code, Z's tags, Z dangling" \
    "$P5RC $("$REAL_DOCKER" image inspect -f '{{json .RepoTags}}' "$Z_ID" 2>&1) $("$REAL_DOCKER" image ls -q --no-trunc --filter dangling=true | grep -cx -- "$Z_ID")" \
    "0 [\"$SIGNER:${Z_ID#sha256:}\"] 0"
ok_eq P5 "the earlier pin's tag still resolves to PIN_ID" \
    "$("$REAL_DOCKER" image inspect -f '{{.Id}}' "$SIGNER:${PIN_ID#sha256:}" 2>&1)" "$PIN_ID"
rk p5s sign --keystore "$PZ/dev-a.p12" --name dev-a --expect "$PZ/dev-a.cert-sha256" --password-file "$PZ/dev-a.password" \
    "$APK" "$T/out/z.apk"
ok_eq P5 "sign with the pin of Z: exit code, signer digest (own apksigner)" "$RC $(apk_digest "$(apk_view "$T/out/z.apk")")" "0 $DA"
# P7: Z's pin tag lost (a keeper tag first, so that Z itself stays); the same pin again restores it, the file untouched
"$REAL_DOCKER" tag "$Z_ID" "$Z_TAG" >/dev/null 2>&1
"$REAL_DOCKER" rmi "$SIGNER:${Z_ID#sha256:}" >/dev/null 2>&1
M0=$(stat -c '%y %i' -- "$PZ/dev-a.image-id")
rk p7 pin --expect "$PZ/dev-a.cert-sha256" --image "$Z_TAG" --reviewed "$Z_ID"
ok_eq P7 "re-run after a lost tag: exit code, already pinned, the tag back, the pin file untouched" \
    "$RC $(grep -cx "already pinned: $PZ/dev-a.image-id = $Z_ID" "$T/io/p7.out") $("$REAL_DOCKER" image inspect -f '{{.Id}}' "$SIGNER:${Z_ID#sha256:}" 2>&1) $([ "$(stat -c '%y %i' -- "$PZ/dev-a.image-id")" = "$M0" ] && echo same || echo changed)" \
    "0 1 $Z_ID same"
rk p7b pin --expect "$PZ/dev-a.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq P7 "re-pin to another reviewed image: exit code, the line, the pin" \
    "$RC $(grep -cx "re-pinned: $PZ/dev-a.image-id: $Z_ID -> $PIN_ID" "$T/io/p7b.out") $(cat -- "$PZ/dev-a.image-id" 2>&1)" \
    "0 1 $PIN_ID"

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

# ---------- C27: a large bundle signed by another key is refused as signed (its listing fills the pipe) ----------
python3 -I - "$T/work/big.aab" <<'EOF'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1], 'w', zipfile.ZIP_DEFLATED) as z:
    z.writestr('BundleConfig.pb', b'x')
    for i in range(3000):
        z.writestr('base/assets/some/rather/long/directory/name/for/listing/entry-%06d.txt' % i, b'y')
EOF
own_box "$KD/dev-a.p12:/k/ks.p12:ro" "$T/work:/w:rw" -- \
    'jarsigner -keystore /k/ks.p12 -storetype PKCS12 -storepass:file /dev/stdin -sigalg SHA256withRSA -digestalg SHA-256 \
        -signedjar /w/big-a.aab /w/big.aab dev-a' < "$KD/dev-a.password" >/dev/null 2>&1
BIG=$(python3 -I -c 'import sys, zipfile
n = zipfile.ZipFile(sys.argv[1]).namelist()
print(sum(1 for x in n if x.startswith("META-INF/") and x.endswith(".SF")), sum(len(x) + 1 for x in n))' "$T/work/big-a.aab")
ok_eq C27 "the bundle is signed (.SF entries) and its listing exceeds a pipe buffer (bytes printed: ${BIG#* })" \
    "${BIG% *} $([ "${BIG#* }" -gt 65536 ] 2>/dev/null && echo yes || echo no)" "1 yes"
rk c27 sign --keystore "$KD/dev-b.p12" --name dev-b --expect "$KD/dev-b.cert-sha256" --password-file "$KD/dev-b.password" \
    "$T/work/big-a.aab" "$T/out/c27.aab"
ok_eq C27 "large pre-signed bundle: exit code, message, no OUT" \
    "$RC $(grep -c '^release-key: refused: bundle is already signed: ' "$T/io/c27.err") $(absent "$T/out/c27.aab")" "1 1 absent"
printf 'not a zip archive\n' > "$T/work/broken.aab"
rk c27b sign --keystore "$KD/dev-b.p12" --name dev-b --expect "$KD/dev-b.cert-sha256" --password-file "$KD/dev-b.password" \
    "$T/work/broken.aab" "$T/out/c27b.aab"
ok_eq C27b "a bundle that is no zip: exit code, message, no OUT" \
    "$RC $(grep -c "^release-key: could not read the bundle: $T/work/broken.aab\$" "$T/io/c27b.err") $(absent "$T/out/c27b.aab")" "1 1 absent"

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
# C6e: a bare repository has no .git entry above the target; only git's own boolean catches it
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

# ---------- C23: create refuses a DIR not owned by this uid, or writable by group or others ----------
rk c23a create --dir /usr --name dev-u --password generate
ok_eq C23 "DIR owned by another uid (/usr): exit code, message, nothing created" \
    "$RC $(grep -c "^release-key: refused: /usr is not owned by uid $(id -u)\$" "$T/io/c23a.err") $(leftovers /usr 'dev-u.*') $(leftovers /usr '.create.*')" "1 1 0 0"
mkdir -m 770 "$T/gw"; mkdir -m 707 "$T/ow"
rk c23b create --dir "$T/gw" --name dev-w --password generate
ok_eq C23 "group-writable DIR: exit code, message, nothing created" \
    "$RC $(grep -c "^release-key: refused: $T/gw is writable by group or others\$" "$T/io/c23b.err") $(find "$T/gw" -mindepth 1 | wc -l)" "1 1 0"
rk c23c create --dir "$T/ow" --name dev-w --password generate
ok_eq C23 "other-writable DIR: exit code, message, nothing created" \
    "$RC $(grep -c "^release-key: refused: $T/ow is writable by group or others\$" "$T/io/c23c.err") $(find "$T/ow" -mindepth 1 | wc -l)" "1 1 0"

# ---------- C24: only a local docker daemon (a unix socket) may receive the password ----------
RK_ENV=(DOCKER_HOST=tcp://127.0.0.1:1)
rk c24a create --dir "$T/keys24" --name dev-h --password generate
ok_eq C24 "DOCKER_HOST=tcp://…: create exit code, message, nothing created" \
    "$RC $(grep -c '^release-key: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1$' "$T/io/c24a.err") $(absent "$T/keys24")" "1 1 absent"
DOCKER_CONFIG="$T/dockercfg" "$REAL_DOCKER" context create rk-tcp --docker host=tcp://127.0.0.1:1 >/dev/null 2>&1
RK_ENV=("DOCKER_CONFIG=$T/dockercfg" DOCKER_CONTEXT=rk-tcp)
rk c24b sign --keystore "$KD/dev-a.p12" --name dev-a --expect "$KD/dev-a.cert-sha256" --password-file "$KD/dev-a.password" \
    "$APK" "$T/out/c24b.apk"
ok_eq C24 "a docker context with a tcp endpoint: sign exit code, message, no OUT" \
    "$RC $(grep -c '^release-key: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1$' "$T/io/c24b.err") $(absent "$T/out/c24b.apk")" "1 1 absent"
RK_ENV=("DOCKER_CONFIG=$T/dockercfg" DOCKER_CONTEXT=rk-none)
rk c24c verify --expect "$KD/dev-a.cert-sha256" "$T/out/a.apk"
ok_eq C24 "a docker context that does not exist: verify exit code and message" \
    "$RC $(grep -c '^release-key: refused: cannot read the docker endpoint (docker context inspect)$' "$T/io/c24c.err")" "1 1"

# ---------- M: the Makefile (acceptance 1, 2; E1) ----------
MK="$T/mk"
DEF="$T/home/.local/share/platurum-release"   # the default KEY_DIR under the runs' fake HOME
shim_lines() { wc -l < "$SHIM_LOG"; }
M_FROM=$(shim_lines)
mk m1 key KEY_DIR="$MK"
cat -- "$MK/developer.password" >> "$PATS" 2>/dev/null
ok_eq M1 "make key: exit code" "$RC" 0
ok_eq M1 "make key: files and modes" \
    "$(cd "$MK" 2>/dev/null && stat -c '%n %a' developer.p12 developer.password developer.cert.pem developer.cert-sha256 2>&1 | tr '\n' ' ')" \
    "developer.p12 600 developer.password 600 developer.cert.pem 644 developer.cert-sha256 644 "
ok_eq M1 "make key: KEY_DIR mode, no pin, nothing else in it" \
    "$(stat -c %a -- "$MK" 2>&1) $(absent "$MK/developer.image-id") $(find "$MK" -mindepth 1 | wc -l)" "700 absent 4"
H_M=$(cd "$MK" && sha256sum developer.*)
mk m2 key KEY_DIR="$MK"
ok_eq M2 "second make key: make's exit code, the refusal" \
    "$RC $(grep -c "^release-key: refused: $MK/developer.p12 already exists\$" "$T/io/m2.err")" "2 1"
ok_eq M2 "second make key: files unchanged" "$(cd "$MK" && sha256sum developer.*)" "$H_M"
mk m3 upload-key KEY_DIR="$MK"
cat -- "$MK/upload.password" >> "$PATS" 2>/dev/null
ok_eq M3 "make upload-key: exit code, files" "$RC $(find "$MK" -maxdepth 1 -name 'upload.*' -printf '%f\n' | LC_ALL=C sort | tr '\n' ' ')" \
    "0 upload.cert-sha256 upload.cert.pem upload.p12 upload.password "
LIST_U=$(own_box "$MK/upload.p12:/k/ks.p12:ro" -- 'keytool -list -v -keystore /k/ks.p12 -storetype PKCS12 -storepass:file /dev/stdin' \
    < "$MK/upload.password" 2>/dev/null)
ok_eq M3 "upload key: alias, DN, key (own keytool)" \
    "$(sed -n -e 's/^Alias name: //p' -e 's/^Owner: //p' -e 's/^Subject Public Key Algorithm: //p' <<<"$LIST_U" | tr '\n' '|')" \
    "upload|CN=Platurum, O=Perlover Traffic s.r.o.|4096-bit RSA key|"
# M10 (E1): KEY_DIR and PASSWORD_MODE exported in the environment, not on the command line, are ignored
RK_ENV=("KEY_DIR=$T/elsewhere" PASSWORD_MODE=tty)
mk m10 key
cat -- "$DEF/developer.password" >> "$PATS" 2>/dev/null
ok_eq M10 "environment KEY_DIR/PASSWORD_MODE ignored: exit code, default dir mode, generated password, no KEY_DIR from the environment" \
    "$RC $(stat -c %a -- "$DEF" 2>&1) $(grep -c '^[A-Za-z0-9]\{43\}$' "$DEF/developer.password" 2>/dev/null) $(absent "$T/elsewhere")" \
    "0 700 1 absent"
mk m4 upload-key
cat -- "$DEF/upload.password" >> "$PATS" 2>/dev/null
ok_eq M4 "make upload-key without KEY_DIR: exit code, the key in HOME/.local/share/platurum-release" \
    "$RC $(absent "$DEF/upload.p12")" "0 present"
ok_eq M4 "the caller's real default directory untouched" \
    "$(stat -c '%i %Y' -- "$REAL_DEFAULT" 2>/dev/null || echo absent)" "$REAL_DEFAULT0"
# K1, K8: make verify on the keys made above
DM=$(ks_digest "$MK/developer.p12" "$MK/developer.password")
DU=$(ks_digest "$MK/upload.p12" "$MK/upload.password")
H_MU=$(cd "$MK" && sha256sum developer.* upload.*)
mk k1 verify KEY_DIR="$MK"
ok_eq K1 "make verify: exit code" "$RC" 0
ok_eq K1 "make verify: both keys ok, fingerprints of own keytool" \
    "$(grep -cx -e "key ok: $MK/developer.p12" -e "key ok: $MK/upload.p12" -e "certificate SHA-256: $DM" -e "certificate SHA-256: $DU" "$T/io/k1.out")" 4
ok_eq K1 "make verify: the DN and key lines" \
    "$(grep -cx -e 'DN: CN=Platurum, O=Perlover Traffic s.r.o.' -e 'key: 4096-bit RSA key' "$T/io/k1.out")" 4
ok_eq K8 "make verify changed no file" "$(cd "$MK" && sha256sum developer.* upload.*)" "$H_MU"
M_TO=$(shim_lines)
ok_eq M8 "make key/upload-key/verify: docker run calls (create 4, check 2)" \
    "$(sed -n "$((M_FROM + 1)),${M_TO}p" "$SHIM_LOG" | grep -c $'^core=[^\x1f]*\x1frun\x1f')" 6
ok_eq M8 "make key/upload-key/verify: docker calls naming the builder image (its ID or tag)" \
    "$(sed -n "$((M_FROM + 1)),${M_TO}p" "$SHIM_LOG" | grep -cF -e "${PIN_ID#sha256:}" -e "$IMAGE")" 0
mk k1u verify KEY_DIR="$DEF"
ok_eq K1 "make verify where both keys exist in the default dir: exit code, two keys ok" \
    "$RC $(grep -c '^key ok: ' "$T/io/k1u.out")" "0 2"
mkdir -m 700 "$T/k0"; cp -p -- "$MK/developer.p12" "$MK/developer.password" "$MK/developer.cert.pem" "$MK/developer.cert-sha256" "$T/k0/"
mk k0 verify KEY_DIR="$T/k0"
ok_eq K1 "make verify without an upload key: exit code, developer ok, the skip line" \
    "$RC $(grep -c '^key ok: ' "$T/io/k0.out") $(grep -cx 'upload: no upload.p12 in KEY_DIR, skipped' "$T/io/k0.out")" "0 1 1"

# K2–K6: broken key directories (built from the M keys and own keys, never from dev-a: C4d counts dev-a's lines)
kdir() { mkdir -m 700 "$1"; }
kdir "$T/k2"; cp -p -- "$MK/developer.p12" "$MK/developer.cert.pem" "$MK/developer.cert-sha256" "$T/k2/"
cp -p -- "$MK/upload.password" "$T/k2/developer.password"
mk k2 verify KEY_DIR="$T/k2"
ok_eq K2 "wrong password: make's exit code, the line" \
    "$RC $(grep -c "^release-key: check failed: $T/k2/developer.p12 does not open with the password from $T/k2/developer.password\$" "$T/io/k2.err")" "2 1"
kdir "$T/k3"; cp -p -- "$MK/developer.p12" "$MK/developer.cert.pem" "$MK/developer.password" "$T/k3/"
cp -p -- "$MK/upload.cert-sha256" "$T/k3/developer.cert-sha256"
H_K3=$(cd "$T/k3" && sha256sum developer.*)
mk k3 verify KEY_DIR="$T/k3"
ok_eq K3 "fingerprint file of another key: make's exit code, the line" \
    "$RC $(grep -c "^release-key: check failed: certificate mismatch: expected $DU got $DM\$" "$T/io/k3.err")" "2 1"
ok_eq K8 "a failed check changed no file" "$(cd "$T/k3" && sha256sum developer.*)" "$H_K3"
kdir "$T/k4"; cp -p -- "$MK/developer.p12" "$MK/developer.password" "$MK/developer.cert-sha256" "$T/k4/"
cp -p -- "$MK/upload.cert.pem" "$T/k4/developer.cert.pem"
mk k4 verify KEY_DIR="$T/k4"
ok_eq K4 "certificate file of another key: make's exit code, the line" \
    "$RC $(grep -c "^release-key: check failed: $T/k4/developer.cert.pem is not the keystore's certificate\$" "$T/io/k4.err")" "2 1"
# own keys with the selftest's keytool: K5a RSA 2048 with the right DN, K5b RSA 4096 with another DN
{ printf 'Own k5 '; head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'; echo; } > "$T/secrets/k5.pw"
cat -- "$T/secrets/k5.pw" >> "$PATS"
own_key() {   # own_key DIR KEYSIZE DNAME: alias developer, password k5.pw, the four files of a key directory
    kdir "$1"
    own_box "$1:/w:rw" -- 'keytool -J-XX:-CreateCoredumpOnCrash -genkeypair -keystore /w/developer.p12 -storetype PKCS12 \
        -storepass:file /dev/stdin -alias developer -keyalg RSA -keysize "$1" -sigalg SHA256withRSA -validity 400 -dname "$2" \
        >/dev/null 2>&1' "$2" "$3" < "$T/secrets/k5.pw"
    own_box "$1:/w:rw" -- 'keytool -J-XX:-CreateCoredumpOnCrash -exportcert -rfc -keystore /w/developer.p12 -storetype PKCS12 \
        -storepass:file /dev/stdin -alias developer -file /w/developer.cert.pem >/dev/null 2>&1' < "$T/secrets/k5.pw"
    chmod 600 "$1/developer.p12"; chmod 644 "$1/developer.cert.pem"
    cp -- "$T/secrets/k5.pw" "$1/developer.password"
    ks_digest "$1/developer.p12" "$1/developer.password" > "$1/developer.cert-sha256"
}
own_key "$T/k5a" 2048 "CN=Platurum, O=Perlover Traffic s.r.o."
own_key "$T/k5b" 4096 "CN=Other, O=Elsewhere"
own_view() { own_box "$1/developer.p12:/k/ks.p12:ro" -- 'keytool -list -v -keystore /k/ks.p12 -storetype PKCS12 -storepass:file /dev/stdin' \
    < "$1/developer.password" 2>/dev/null | sed -n -e 's/^Owner: //p' -e 's/^Subject Public Key Algorithm: //p' | tr '\n' '|'; }
ok_eq K5 "own keys made as intended (own keytool): DN and key of k5a, k5b" "$(own_view "$T/k5a") $(own_view "$T/k5b")" \
    "CN=Platurum, O=Perlover Traffic s.r.o.|2048-bit RSA key| CN=Other, O=Elsewhere|4096-bit RSA key|"
mk k5a verify KEY_DIR="$T/k5a"
ok_eq K5 "RSA 2048: make's exit code, the line" \
    "$RC $(grep -c "^release-key: check failed: the key is '2048-bit RSA key', expected '4096-bit RSA key'\$" "$T/io/k5a.err")" "2 1"
mk k5b verify KEY_DIR="$T/k5b"
ok_eq K5 "another DN: make's exit code, the line" \
    "$RC $(grep -c "^release-key: check failed: the certificate's DN is 'CN=Other, O=Elsewhere', expected 'CN=Platurum, O=Perlover Traffic s.r.o.'\$" "$T/io/k5b.err")" "2 1"
# K6: the developer key's private key with the upload key's certificate in one entry (openssl refuses to build such a
# keystore; Java's KeyStore API does not check the pair)
cat > "$T/work/Mismatch.java" <<'EOF'
import java.io.*;
import java.security.*;
import java.security.cert.Certificate;
public class Mismatch {
    public static void main(String[] a) throws Exception {
        BufferedReader r = new BufferedReader(new InputStreamReader(System.in));
        char[] pa = r.readLine().toCharArray(), pb = r.readLine().toCharArray();
        KeyStore ka = KeyStore.getInstance("PKCS12"), kb = KeyStore.getInstance("PKCS12");
        try (InputStream in = new FileInputStream(a[0])) { ka.load(in, pa); }
        try (InputStream in = new FileInputStream(a[1])) { kb.load(in, pb); }
        KeyStore out = KeyStore.getInstance("PKCS12");
        out.load(null, null);
        out.setKeyEntry(a[3], ka.getKey(a[3], pa), pa, new Certificate[] { kb.getCertificate(a[4]) });
        try (OutputStream o = new FileOutputStream(a[2])) { out.store(o, pa); }
    }
}
EOF
kdir "$T/k6"
cat -- "$MK/developer.password" "$MK/upload.password" | own_box "$MK:/m:ro" "$T/k6:/w:rw" "$T/work/Mismatch.java:/src/Mismatch.java:ro" -- \
    'java -XX:-CreateCoredumpOnCrash /src/Mismatch.java /m/developer.p12 /m/upload.p12 /w/developer.p12 developer upload >/dev/null 2>&1' \
    2>/dev/null
chmod 600 "$T/k6/developer.p12" 2>/dev/null
cp -p -- "$MK/developer.password" "$T/k6/developer.password"
cp -p -- "$MK/upload.cert.pem" "$T/k6/developer.cert.pem"
cp -p -- "$MK/upload.cert-sha256" "$T/k6/developer.cert-sha256"
ok_eq K6 "the mismatched keystore exists and carries the upload certificate (own keytool)" \
    "$(ks_digest "$T/k6/developer.p12" "$T/k6/developer.password")" "$DU"
mk k6 verify KEY_DIR="$T/k6"
ok_eq K6 "private key of another certificate: make's exit code, the line" \
    "$RC $(grep -c '^release-key: check failed: the private key does not match the certificate$' "$T/io/k6.err")" "2 1"

# K9 (closes the hole of the implementer's own mutation): a keystore with a second entry next to the key
kdir "$T/k9"; cp -p -- "$MK/developer.p12" "$MK/developer.password" "$MK/developer.cert.pem" "$MK/developer.cert-sha256" "$T/k9/"
own_box "$T/k9:/w:rw" -- 'keytool -J-XX:-CreateCoredumpOnCrash -genkeypair -keystore /w/developer.p12 -storetype PKCS12 \
    -storepass:file /dev/stdin -alias extra -keyalg RSA -keysize 2048 -validity 400 -dname "CN=Extra" >/dev/null 2>&1' \
    < "$T/k9/developer.password"
chmod 600 "$T/k9/developer.p12"
ok_eq K9 "the keystore now holds two entries (own keytool)" \
    "$(own_box "$T/k9/developer.p12:/k/ks.p12:ro" -- 'keytool -list -keystore /k/ks.p12 -storetype PKCS12 -storepass:file /dev/stdin' \
        < "$T/k9/developer.password" 2>/dev/null | grep -c '^Your keystore contains 2 entries')" 1
mk k9 verify KEY_DIR="$T/k9"
ok_eq K9 "a second entry: make's exit code, the line" \
    "$RC $(grep -c "^release-key: check failed: $T/k9/developer.p12 must hold exactly one PrivateKeyEntry with alias developer\$" "$T/io/k9.err")" "2 1"

# K10: check's own guards of the secret files (README: KeePass saves attachments as 0644), and the password file's
# last line (a file saved without a final newline is read; an empty one is refused); copies of the M developer key
k10() {   # k10 DIR: the developer key's four files, copied with their modes
    kdir "$1"; cp -p -- "$MK/developer.p12" "$MK/developer.password" "$MK/developer.cert.pem" "$MK/developer.cert-sha256" "$1/"
}
R0=$(shim_runs)
k10 "$T/k10a"; chmod 644 "$T/k10a/developer.p12"
mk k10a verify KEY_DIR="$T/k10a"
ok_eq K10 "a 0644 keystore: make's exit code, the line" \
    "$RC $(grep -cx "release-key: refused: keystore $T/k10a/developer.p12 must be mode 0600 or 0400 and owned by uid $(id -u)" "$T/io/k10a.err")" "2 1"
k10 "$T/k10b"; chmod 644 "$T/k10b/developer.password"
mk k10b verify KEY_DIR="$T/k10b"
ok_eq K10 "a 0644 password file: make's exit code, the line" \
    "$RC $(grep -cx "release-key: refused: password file $T/k10b/developer.password must be mode 0600 or 0400 and owned by uid $(id -u)" "$T/io/k10b.err")" "2 1"
k10 "$T/k10c"; rm -f -- "$T/k10c/developer.password"; ln -s -- "$MK/developer.password" "$T/k10c/developer.password"
mk k10c verify KEY_DIR="$T/k10c"
ok_eq K10 "a symlinked password file: make's exit code, the line" \
    "$RC $(grep -cx "release-key: refused: password file $T/k10c/developer.password is not a regular file" "$T/io/k10c.err")" "2 1"
k10 "$T/k10e"; : > "$T/k10e/developer.password"
mk k10e verify KEY_DIR="$T/k10e"
ok_eq K10 "an empty password file: make's exit code, the line" \
    "$RC $(grep -cx "release-key: refused: password file $T/k10e/developer.password is empty" "$T/io/k10e.err")" "2 1"
ok_eq K10 "no container was started by the four refused checks" "$(( $(shim_runs) - R0 ))" 0
k10 "$T/k10d"; rm -f -- "$T/k10d/developer.password"; head -c -1 -- "$MK/developer.password" > "$T/k10d/developer.password"
ok_eq K10 "the password file without a final newline: bytes (43 generated characters), newlines" \
    "$(stat -c %s -- "$T/k10d/developer.password") $(wc -l < "$T/k10d/developer.password")" "43 0"
mk k10d verify KEY_DIR="$T/k10d"
ok_eq K10 "no final newline: make's exit code, key ok, the fingerprint of own keytool" \
    "$RC $(grep -cx "key ok: $T/k10d/developer.p12" "$T/io/k10d.out") $(grep -cx "certificate SHA-256: $DM" "$T/io/k10d.out")" "0 1 1"

# K11: check refuses a key directory inside a Syncthing folder ($T/sync carries .stfolder since C6b), before any container
R0=$(shim_runs)
k10 "$T/sync/k11"
mk k11 verify KEY_DIR="$T/sync/k11"
ok_eq K11 "a key directory inside a Syncthing folder: make's exit code, the line, no container" \
    "$RC $(grep -cx "release-key: refused: $T/sync/k11 is inside a Syncthing folder ($T/sync)" "$T/io/k11.err") $(( $(shim_runs) - R0 ))" "2 1 0"

# ---------- M5, M6, M7, M9: Makefile refusals, the recipe text, the Makefile linter, the image step ----------
mk m5a key KEY_DIR=rel-m5
ok_eq M5 "relative KEY_DIR: make's exit code, the message, nothing created" \
    "$RC $(grep -c '^release keys: KEY_DIR must be an absolute path' "$T/io/m5a.err") $(absent "$SELF_DIR/rel-m5")" "2 1 absent"
mk m5b key KEY_DIR=
ok_eq M5 "empty KEY_DIR: make's exit code, the message" \
    "$RC $(grep -c '^release keys: KEY_DIR must be an absolute path' "$T/io/m5b.err")" "2 1"
mk m5c key KEY_DIR="$T/m5c" PASSWORD_MODE=bogus-mode-M5
ok_eq M5 "unknown PASSWORD_MODE: make's exit code, the message, the value not echoed, nothing created" \
    "$RC $(grep -cx 'release keys: PASSWORD_MODE must be generate or tty' "$T/io/m5c.err") $(cat -- "$T/io/m5c.out" "$T/io/m5c.err" | grep -c bogus-mode-M5) $(absent "$T/m5c")" \
    "2 1 0 absent"
mk m6a -n key KEY_DIR="$T/m6"
mk m6b -n key KEY_DIR="$T/m6" PASSWORD_MODE=tty
ok_eq M6 "make -n key: the create line, generate and tty" \
    "$(grep -cxF 'bash release-key.sh create --dir "$KEY_DIR" --name developer --password generate' "$T/io/m6a.out") $(grep -cxF 'bash release-key.sh create --dir "$KEY_DIR" --name developer --password tty --store-password' "$T/io/m6b.out")" \
    "1 1"
ok_eq M6 "make -n created nothing" "$(absent "$T/m6")" absent
# M7 — LINTER (reads the Makefile as text): no password path in Make; only command-line values count
LINTM=$(python3 -I - "$SELF_DIR/Makefile" <<'EOF'
import re, sys
lines = [l for l in open(sys.argv[1]).read().splitlines() if not l.lstrip().startswith('#')]
text = '\n'.join(lines)
bad = [l for l in lines if re.search(r'\$\((shell|file)\b|\brm\b|\bcat\b|\.password|\?=|\bPASSWORD\b(?!_)', l)]
bad += [l for l in lines if re.match(r'^\s*export\b', l) and l.strip() != 'export KEY_DIR KEY_NAME SIGN_IMAGE REVIEWED_ID']
bad += [l for l in lines if '$(PASSWORD_MODE)' in l and not re.match(r'^(else )?ifeq \(\$\(PASSWORD_MODE\),(generate|tty)\)$', l.strip())]
for v in ('KEY_DIR', 'PASSWORD_MODE', 'KEY_NAME', 'SIGN_IMAGE', 'REVIEWED_ID'):
    if 'ifneq ($(origin %s),command line)' % v not in text: bad.append('no command-line rule for ' + v)
for req in ('unexport PASSWORD_MODE', 'MAKEOVERRIDES :=', '.NOTPARALLEL:'):
    if req not in lines: bad.append('missing ' + req)
print(len(bad))
for b in bad[:5]: print('  ' + b.strip())
EOF
)
ok_eq M7 "LINTER: Makefile lines outside the allowed forms" "$(head -n1 <<<"$LINTM")" 0
[ "$(head -n1 <<<"$LINTM")" = 0 ] || tail -n +2 <<<"$LINTM"
# M13: DIR= (the order's spelling) is refused, never ignored: no key in the asked directory, none in the default one
# (a HOME of its own, so that a key made there would show)
RK_ENV=("HOME=$T/home13")
mk m13 key DIR="$T/m13-asked"
ok_eq M13 "make key DIR=…: make's exit code, the refusal naming KEY_DIR=, no asked dir, no default dir" \
    "$RC $(grep -c '^Makefile:[0-9]*: \*\*\* release keys: DIR= is not read; the key directory is KEY_DIR=/absolute/path\.' "$T/io/m13.err") $(absent "$T/m13-asked") $(absent "$T/home13/.local/share/platurum-release")" \
    "2 1 absent absent"
# M14 (A-I1): the internal variables cannot be replaced from the command line or by `make -e`
mk m14a -n key KEY_DIR="$T/m14" "PASSWORD_FLAGS=--password tty"
RK_ENV=("PASSWORD_FLAGS=--password tty")
mk m14b -e -n key KEY_DIR="$T/m14"
ok_eq M14 "PASSWORD_FLAGS on the command line, then in the environment with make -e: the generate line, no tty flag" \
    "$(grep -cxF 'bash release-key.sh create --dir "$KEY_DIR" --name developer --password generate' "$T/io/m14a.out") $(grep -c -- '--password tty' "$T/io/m14a.out") $(grep -cxF 'bash release-key.sh create --dir "$KEY_DIR" --name developer --password generate' "$T/io/m14b.out") $(grep -c -- '--password tty' "$T/io/m14b.out")" \
    "1 0 1 0"
mk m14c key KEY_DIR=rel-m14c need_dir=
ok_eq M14 "need_dir= on the command line: make's exit code, the KEY_DIR refusal, nothing created" \
    "$RC $(grep -cx 'release keys: KEY_DIR must be an absolute path (empty or relative; with HOME empty give KEY_DIR=/...)' "$T/io/m14c.err") $(absent "$SELF_DIR/rel-m14c")" "2 1 absent"
mk m14d key KEY_DIR="$T/m14d" PASSWORD_MODE=bogus-mode-M14 need_mode=
ok_eq M14 "need_mode= on the command line: make's exit code, the mode refusal, nothing created" \
    "$RC $(grep -cx 'release keys: PASSWORD_MODE must be generate or tty' "$T/io/m14d.err") $(absent "$T/m14d")" "2 1 absent"
mk m14e key KEY_DIR=rel-m14e SHELL=/bin/true
ok_eq M14 "SHELL=/bin/true on the command line: make's exit code, the KEY_DIR refusal" \
    "$RC $(grep -cx 'release keys: KEY_DIR must be an absolute path (empty or relative; with HOME empty give KEY_DIR=/...)' "$T/io/m14e.err")" "2 1"
mk m14f key KEY_DIR=rel-m14f ".SHELLFLAGS=-c true"
ok_eq M14 ".SHELLFLAGS=-c true on the command line: make's exit code, the KEY_DIR refusal" \
    "$RC $(grep -cx 'release keys: KEY_DIR must be an absolute path (empty or relative; with HOME empty give KEY_DIR=/...)' "$T/io/m14f.err")" "2 1"
RK_ENV=("PATH=$T/fake:/usr/bin:/bin")
rk m9a image
ok_eq M9 "image without the key image (fake docker): exit code, one pull by the digest, the tag" \
    "$RC $(grep -cx "pull $KEY_REF" "$T/fake/log") $(grep -c '^pull' "$T/fake/log") $(grep -cx "tag $FAKE_ID $KEY_TAG" "$T/fake/log")" "0 1 1 1"
: > "$T/fake/log"
RK_ENV=("PATH=$T/fake:/usr/bin:/bin")
rk m9b image
ok_eq M9 "image with the key image present (fake docker): exit code, no pull, the tag" \
    "$RC $(grep -c '^pull' "$T/fake/log") $(grep -cx "tag $FAKE_ID $KEY_TAG" "$T/fake/log")" "0 0 1"
rk m9r image
ok_eq M9 "image on this host (present): exit code, the line, the tag resolves to the key image" \
    "$RC $(grep -cx "present: $KEY_REF (nothing downloaded)" "$T/io/m9r.out") $("$REAL_DOCKER" image inspect -f '{{.Id}}' "$KEY_TAG" 2>&1)" \
    "0 1 $KEY_ID"

# M12: without the key image create refuses before it creates anything (fake docker: the key image absent)
rm -f -- "$T/fake/present"; : > "$T/fake/log"
RK_ENV=("PATH=$T/fake:/usr/bin:/bin")
rk m12 create --dir "$T/m12/keys" --name dev-k --password generate
ok_eq M12 "no key image: exit code, message, nothing created, no container" \
    "$RC $(grep -c "^release-key: refused: the key image $KEY_REF is not present; get it with: release-key.sh image (make image)\$" "$T/io/m12.err") $(absent "$T/m12") $(grep -c '^run' "$T/fake/log")" \
    "1 1 absent 0"

# P8 (D2): the tag comes before the pin: a docker whose tag fails leaves no NAME.image-id (a second fake docker: the
# image is present under the reviewed ID, its probe container succeeds, tag fails)
mkdir -p "$T/fake2"
{
    echo '#!/bin/bash'
    printf 'LOG=%q ID=%q\n' "$T/fake2/log" "$FAKE_ID"
    printf '%s\n' 'printf "%s\n" "$*" >> "$LOG"' \
        'case "$1" in' \
        '    context) echo unix:///var/run/docker.sock ;;' \
        '    image) echo "$ID" ;;' \
        '    run) exit 0 ;;' \
        '    tag) exit 1 ;;' \
        '    *) exit 3 ;;' \
        'esac'
} > "$T/fake2/docker"
chmod 700 "$T/fake2/docker"
kdir "$T/p8"; cp -- "$MK/developer.cert-sha256" "$T/p8/"
RK_ENV=("PATH=$T/fake2:/usr/bin:/bin")
rk p8 pin --expect "$T/p8/developer.cert-sha256" --image some-signing-image --reviewed "$FAKE_ID"
ok_eq P8 "tag fails (fake docker): exit code, the line, one probe run, one tag call, no pin" \
    "$RC $(grep -cx "release-key: could not tag $FAKE_ID as $SIGNER:${FAKE_ID#sha256:}" "$T/io/p8.err") $(grep -c '^run ' "$T/fake2/log") $(grep -cx "tag $FAKE_ID $SIGNER:${FAKE_ID#sha256:}" "$T/fake2/log") $(absent "$T/p8/developer.image-id")" \
    "1 1 1 1 absent"

# ---------- X1 (acceptance 4): keys from the key image, signed on a "machine" without a pin, after `make pin` ----------
X="$T/mk2"; kdir "$X"
cp -p -- "$MK/developer.p12" "$MK/developer.password" "$MK/developer.cert.pem" "$MK/developer.cert-sha256" "$X/"
R0=$(shim_runs)
rk x1a sign --keystore "$X/developer.p12" --name developer --expect "$X/developer.cert-sha256" --password-file "$X/developer.password" \
    "$APK" "$T/out/x1a.apk"
ok_eq X1 "no pin: exit code, the message naming pin, no OUT, no container" \
    "$RC $(grep -c "^release-key: refused: image pin $X/developer.image-id is not a regular file; pin the reviewed signing image first: release-key.sh pin (README \"The image pin\")\$" "$T/io/x1a.err") $(absent "$T/out/x1a.apk") $(( $(shim_runs) - R0 ))" \
    "1 1 absent 0"
mk x1p pin KEY_DIR="$X" REVIEWED_ID="$PIN_ID"
ok_eq X1 "make pin: exit code, the pin" "$RC $(cat -- "$X/developer.image-id" 2>&1)" "0 $PIN_ID"
rk x1b sign --keystore "$X/developer.p12" --name developer --expect "$X/developer.cert-sha256" --password-file "$X/developer.password" \
    "$APK" "$T/out/x1b.apk"
ok_eq X1 "after the pin: sign exit code, signer digest (own apksigner) == own keytool digest of the key" \
    "$RC $(apk_digest "$(apk_view "$T/out/x1b.apk")")" "0 $DM"
# the README's form: the image named by the ID an own build printed, no tag involved (SIGN_IMAGE = REVIEWED_ID)
kdir "$T/x1i"; cp -- "$MK/developer.cert-sha256" "$T/x1i/"
mk x1i pin KEY_DIR="$T/x1i" SIGN_IMAGE="$PIN_ID" REVIEWED_ID="$PIN_ID"
ok_eq X1 "make pin SIGN_IMAGE=<ID> REVIEWED_ID=<ID>: exit code, the line, the pin" \
    "$RC $(grep -cx "pinned: $T/x1i/developer.image-id = $PIN_ID" "$T/io/x1i.out") $(cat -- "$T/x1i/developer.image-id" 2>&1)" "0 1 $PIN_ID"

# ---------- C24d (E2), C24e (N1): check and an ssh endpoint ----------
R0=$(shim_runs)
RK_ENV=(DOCKER_HOST=tcp://127.0.0.1:1)
mk c24d verify KEY_DIR="$MK"
ok_eq C24d "make verify with DOCKER_HOST=tcp://…: make's exit code, the refusal, no container" \
    "$RC $(grep -cx 'release-key: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1' "$T/io/c24d.err") $(( $(shim_runs) - R0 ))" \
    "2 1 0"
SSH_EP=ssh://rk-selftest@rk-selftest.invalid
PATH="$T/bin:$PATH" DOCKER_CONFIG="$T/dockercfg" "$REAL_DOCKER" context create rk-ssh --docker "host=$SSH_EP" >/dev/null 2>&1
ok_eq C24e "the ssh context exists with its endpoint" \
    "$(PATH="$T/bin:$PATH" DOCKER_CONFIG="$T/dockercfg" "$REAL_DOCKER" context inspect -f '{{.Endpoints.docker.Host}}' rk-ssh 2>&1)" "$SSH_EP"
RK_ENV=("DOCKER_CONFIG=$T/dockercfg" DOCKER_CONTEXT=rk-ssh)
rk c24e create --dir "$T/keys24e" --name dev-s --password generate
ok_eq C24e "(N1) a docker context with an ssh endpoint: exit code, message, nothing created, ssh never started" \
    "$RC $(grep -c "^release-key: refused: the docker endpoint is not a local socket: $SSH_EP\$" "$T/io/c24e.err") $(absent "$T/keys24e") $(absent "$T/ssh-canary")" \
    "1 1 absent absent"

# ---------- C28: the selftest outside a git work tree stops with its own message ----------
mkdir -p "$T/nogit"; cp -- "$SELF_DIR/selftest.sh" "$T/nogit/"
bash "$T/nogit/selftest.sh" --apk "$T/nogit/none.apk" > "$T/io/c28.out" 2> "$T/io/c28.err" < /dev/null
RC=$?
ok_eq C28 "exit code and message" \
    "$RC $(grep -c "^selftest: cannot run: $(readlink -e "$T/nogit") is not inside a git work tree; run the selftest from a checkout of the repository\$" "$T/io/c28.err")" "2 1"

# ---------- C7: no overwrite ----------
H0=$(cd "$KD" && sha256sum dev-a.p12 dev-a.password dev-a.cert.pem dev-a.cert-sha256 dev-a.image-id)
rk c7 create --dir "$KD" --name dev-a --password generate
ok_eq C7 "exit code and message" "$RC $(grep -c "^release-key: refused: $KD/dev-a.p12 already exists\$" "$T/io/c7.err")" "1 1"
ok_eq C7 "files unchanged" "$(cd "$KD" && sha256sum dev-a.p12 dev-a.password dev-a.cert.pem dev-a.cert-sha256 dev-a.image-id)" "$H0"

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
ok_eq C11a "(N4) core-dump warning lines (host-derived: $WARN_EXP)" \
    "$(grep -c '^release-key: WARNING: kernel.core_pattern pipes core dumps to a handler' "$T/tty/c11a.typescript")" "$WARN_EXP"
rk c11ap pin --expect "$KD/tty-a.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq C11a "pin of tty-a: exit code" "$RC" 0
DTA=$(ks_digest "$KD/tty-a.p12" "$T/secrets/tty1.pw")
rk_tty c11b "${P_SIGN}tty-a': =$T/secrets/tty1.pw" -- \
    sign --keystore "$KD/tty-a.p12" --name tty-a --expect "$KD/tty-a.cert-sha256" --password-tty "$APK" "$T/out/t.apk"
ok_eq C11b "sign --password-tty: exit code" "$RC" 0
ok_eq C11b "digest of OUT == own keytool digest of tty-a" "$(apk_digest "$(apk_view "$T/out/t.apk")")" "$DTA"
ok_eq C11b "password not echoed (transcript)" "$(hits_in "$T/tty/c11b.typescript")" 0
ok_eq C11b "(N4) core-dump warning lines (host-derived: $WARN_EXP)" \
    "$(grep -c '^release-key: WARNING: kernel.core_pattern pipes core dumps to a handler' "$T/tty/c11b.typescript")" "$WARN_EXP"
rk_tty c11c "${P_NEW}tty-b': =$T/secrets/tty2.pw" "${P_REP}tty-b': =$T/secrets/tty2.pw" -- \
    create --dir "$KD" --name tty-b --password tty --store-password
ok_eq C11c "create tty --store-password: exit code" "$RC" 0
rk c11cp pin --expect "$KD/tty-b.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq C11c "pin of tty-b: exit code" "$RC" 0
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

# ---------- K7: check of a key whose password is typed (tty-a has no password file) ----------
rk_tty k7 "${P_SIGN}tty-a': =$T/secrets/tty1.pw" -- check --dir "$KD" --name tty-a
ok_eq K7 "check of a tty-only key: exit code, key ok, fingerprint of own keytool" \
    "$RC $(grep -c "^key ok: $KD/tty-a.p12" "$T/tty/k7.typescript") $(grep -c "^certificate SHA-256: $DTA" "$T/tty/k7.typescript")" "0 1 1"
ok_eq K7 "(N4) core-dump warning lines (host-derived: $WARN_EXP)" \
    "$(grep -c '^release-key: WARNING: kernel.core_pattern pipes core dumps to a handler' "$T/tty/k7.typescript")" "$WARN_EXP"
ok_eq K7 "password not echoed (transcript)" "$(hits_in "$T/tty/k7.typescript")" 0

# C24d (E2) for the typed-password path of check: the endpoint is refused before any prompt
RK_ENV=(DOCKER_HOST=tcp://127.0.0.1:1)
rk_tty c24t -- check --dir "$KD" --name tty-a
ok_eq C24d "check of a tty-only key with DOCKER_HOST=tcp://…: exit code, the refusal, no prompt" \
    "$RC $(grep -c '^release-key: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1' "$T/tty/c24t.typescript") $(grep -c "Password for key 'tty-a'" "$T/tty/c24t.typescript")" \
    "1 1 0"

# ---------- C17: SIGKILL in the middle of create ----------
D17="$T/keys17"
RUNS=$((RUNS + 1))
( ulimit -S -c "$CORE_HARD"; exec setsid "${TRACE_ENV[@]}" "${STRACE[@]}" -o "$T/trace/c17.log" bash "$RK" create \
    --dir "$D17" --name k17 --password generate ) > "$T/io/c17.out" 2> "$T/io/c17.err" < /dev/null &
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
( ulimit -S -c "$CORE_HARD"; exec setsid "${TRACE_ENV[@]}" "${STRACE[@]}" -o "$T/trace/c20.log" bash "$RK" sign \
    --keystore "$KD/dev-a.p12" --name dev-a --expect "$KD/dev-a.cert-sha256" --password-file "$KD/dev-a.password" \
    "$APK" "$T/out/c20.apk" ) > "$T/io/c20.out" 2> "$T/io/c20.err" < /dev/null &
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
SHIM=$(python3 -I - "$SHIM_LOG" "$T" "$HOME" "$PIN_ID" "$UG" "$IMAGE" "$KEY_ID" "$(cat -- "$T/z-id" 2>/dev/null)" "$KEY_TAG" <<'EOF'
import re, sys
log, T, home, image, ug, tag, key_id, z_id, key_tag = sys.argv[1:10]
SIGN_IDS = {image} | ({z_id} if z_id else set())
IMAGES = {'create': {key_id}, 'check': {key_id}, 'precheck': SIGN_IDS, 'sign': SIGN_IDS, 'verify': SIGN_IDS,
          'pin': SIGN_IDS | {key_id}}
K_TAGS = ('eclipse-temurin:21-jre', key_tag)
VAL = {'--network', '--user', '--tmpfs', '--workdir', '-e', '--cap-drop', '--security-opt', '--pids-limit', '--ulimit',
       '--label', '-v', '--entrypoint', '--pull'}
REQ = {('--rm', None), ('-i', None), ('--pull', 'never'), ('--network', 'none'), ('--user', ug), ('--read-only', None), ('--tmpfs', '/tmp'),
       ('--workdir', '/tmp'), ('-e', 'HOME=/tmp'), ('--cap-drop', 'ALL'), ('--security-opt', 'no-new-privileges'),
       ('--pids-limit', '256'), ('--ulimit', 'core=0'), ('--entrypoint', '/bin/bash')}
st = r'[A-Za-z0-9]{6}'
MOUNTS = {
    'create': [r'^(?P<s>/.+/\.create\.' + st + '/ks):/out:rw$'],
    'precheck': [r'^(?P<s>/.+):/in/input\.(apk|aab):ro$'],
    'sign': [r'^(?P<s>/.+):/key/ks\.p12:ro$', r'^(?P<s>/.+):/in/input\.(apk|aab):ro$', r'^(?P<s>/.+/\.sign\.' + st + '):/out:rw$'],
    'verify': [r'^(?P<s>/.+):/in/input\.(apk|aab):ro$'],
    'check': [r'^(?P<s>/.+/[a-z][a-z0-9-]*\.p12):/key/ks\.p12:ro$', r'^(?P<s>/.+/[a-z][a-z0-9-]*\.cert\.pem):/key/cert\.pem:ro$'],
    'pin': [],
}
ktag = 0
bad, counts = [], {}
for line in open(log, encoding='utf-8', errors='replace'):
    a = line.rstrip('\n').split('\x1f')[:-1]
    if not a or not a[0].startswith('core='):
        continue   # a line of a multi-line container script
    a = a[1:]
    if a and a[0] != 'tag' and any(k in x for x in a for k in K_TAGS):
        ktag += 1
    if not a or a[0] != 'run':
        continue
    if tag in a or any(k in a for k in K_TAGS): bad.append('run by an image tag')
    seen, mounts, label, i = set(), [], None, 1
    while i < len(a) and not re.match(r'^sha256:[0-9a-f]{64}$', a[i]):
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
    if a[i] not in IMAGES.get(label, set()): bad.append('image %s for %s' % (a[i], label))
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
print('runs ' + ' '.join('%s=%d' % (k, counts.get(k, 0)) for k in ('create', 'precheck', 'sign', 'verify', 'check', 'pin')))
print('violations %d' % len(bad))
print('ktag %d' % ktag)
for b in bad[:5]: print('  ' + b)
EOF
)
while IFS= read -r l; do echo "selftest: shim: $l"; done <<<"$SHIM"
ok_eq C5 "shim saw runs of every container kind (each >= 1)" \
    "$(sed -n 's/^runs //p' <<<"$SHIM" | grep -cE '^create=[1-9][0-9]* precheck=[1-9][0-9]* sign=[1-9][0-9]* verify=[1-9][0-9]* check=[1-9][0-9]* pin=[1-9][0-9]*$')" 1
ok_eq C5 "docker run calls violating the flag set, the image per kind or the mount whitelist" "$(sed -n 's/^violations //p' <<<"$SHIM")" 0
ok_eq M11 "docker calls of the product naming the key image by a tag (eclipse-temurin:21-jre, $KEY_TAG), except image's own tag call" \
    "$(sed -n 's/^ktag //p' <<<"$SHIM")" 0

# ---------- C4: the password never appears ----------
ok_eq C4a "one strace log per release-key.sh run" "$(find "$T/trace" -name '*.log' | wc -l)" "$RUNS"
ok_eq C4a "strace logs without any execve" "$(grep -L 'execve(' "$T"/trace/*.log | wc -l)" 0
ok_eq C4a "password in argv/envp of any traced host process" "$(hits_in "$T/trace")" 0
ok_eq C4d "password in stdout/stderr/transcripts of any run" "$(hits_in "$T/io" "$T/tty")" 0
ok_eq C4d "password in the docker shim log" "$(hits_in "$SHIM_LOG")" 0
ok_eq C4d "password in the docker CLI's stdout and stderr (the containers' output, copied by the shim)" \
    "$(hits_in "$T/dockerio")" 0
# the copies are real: create's keytool output (stdout) and docker's error for the pinned ID of no image (stderr)
ok_eq C4d "CLI stdout copy: keytool's SHA256 line of dev-a's certificate, printed by its create" \
    "$(sed -n 's/^[[:space:]]*SHA256: *//p' "$T/dockerio/stdout" | tr -d ':' | tr 'A-F' 'a-f' | grep -cx -- "$DA")" 1
ok_eq C4d "CLI stderr copy: docker's 'No such image' for the pinned ID of no image (sign C21d, verify C21e)" \
    "$(grep -c "No such image: $BAD_ID" "$T/dockerio/stderr")" 2
# C4e: every file under the temp tree that holds a password must be one of the run's known password files
KNOWN="$T/known.list"
{
    printf '%s\n' "$KD/dev-a.password" "$KD/dev-b.password" "$KD/dev-x.password" "$KD/tty-b.password" \
        "$T/work/open.password" "$T/sync/dev-a.password" "$PATS" "$T"/secrets/tty{1,2,3a,3b}.pw \
        "$T/pinz/dev-a.password" "$MK/developer.password" "$MK/upload.password" "$DEF/developer.password" "$DEF/upload.password" \
        "$T"/{k0,k2,k3,k4,k5a,k5b,k6,k9,k10a,k10b,k10d,mk2,sync/k11}/developer.password "$T/secrets/k5.pw"
    find "$D17" -path "$D17/.create.*/k17.password"
} > "$KNOWN"
HITS="$T/hits.list"
grep -rlaF -D skip -f "$PATS" -- "$T" > "$HITS" 2>/dev/null
ok_eq C4e "files holding a password that are not known password files" "$(grep -vxcF -f "$KNOWN" "$HITS")" 0
ok_eq C4e "known password files that hold a password (each of the list)" "$(grep -xcF -f "$KNOWN" "$HITS")" "$(wc -l < "$KNOWN")"
ok_eq C4e "pattern file: passwords known (tty 4 + generated 8 + own 1), no empty line" \
    "$(awk 'length == 0 { e++ } END { print NR, e + 0 }' "$PATS")" "13 0"
# C25: the processes release-key.sh starts (the docker CLI, seen by the shim) inherit its core limit 0
ok_eq C25 "the product's runs start with a soft core limit above 0 (raised to the hard limit: $CORE_HARD)" \
    "$([ "$CORE_HARD" != 0 ] && echo yes || echo no)" yes
NCALLS=$(grep -c '^core=' "$SHIM_LOG")
ok_eq C25 "the shim recorded docker calls of the product (count printed: $NCALLS)" "$([ "$NCALLS" -ge 1 ] && echo yes || echo no)" yes
ok_eq C25 "docker calls with a core limit other than soft 0 hard 0" "$(( NCALLS - $(grep -c $'^core=0 0\x1f' "$SHIM_LOG") ))" 0
# C4c — LINTER (reads product source as text): in the container scripts `$pw` appears only as
# `printf "%s\n" "$pw" |` (and the test of check's read); on the host side only in builtins of the allowed forms; an
# allowed line holds exactly as many password references as its form, so a second `"$pw"` on it is caught
LINT=$(python3 -I - "$RK" "$SELF_DIR/selftest.sh" <<'EOF'
import re, sys
rk, st = open(sys.argv[1]).read().splitlines(), open(sys.argv[2]).read().splitlines()
REF = re.compile(r'\$\{?#?(pw2?|__v|raw)\b')
ALLOWED = [   # (form, password references on the line)
    (r'^\s*printf "%s\\n" "\$pw" \| keytool ', 1),                       # container
    (r'^\s*IFS= read -r pw \|\| \[ -n "\$pw" \]$', 1),                   # container (check)
    (r'^\s*\( set -o noclobber; printf \'%s\\n\' "\$pw" > "\$STAGING/\$name\.password" \)$', 1),
    (r'^\s*out=\$\(printf \'%s\\n\' "\$pw" \| box create ', 1),
    (r'^\s*out=\$\(printf \'%s\\n\' "\$pw" \| box check ', 1),
    (r'^\s*printf \'%s\\n\' "\$pw" \| box sign ', 1),
    (r'^\s*\[ "\$\{#pw\}" = "\$GEN_LEN" \] \|\| die ', 1),
    (r'^\s*valid_tty_password "\$pw"$', 1),
    (r'^\s*\[ "\$pw" = "\$pw2" \] \|\| \{ pw=; pw2=; die ', 2),
    (r'^\s*printf -v "\$2" \'%s\' "\$__v"$', 1),
    (r'^\s*pw=\$\{raw:0:\$GEN_LEN\}$', 1),
]
bad = [l for l in rk if REF.search(l)
       and not any(re.search(a, l) and len(REF.findall(l)) == n for a, n in ALLOWED)]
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
cleanup_tags
ok_eq C12c "tags platurum-release-* / platurum-selftest-* after the run equal those before it" "$(own_tags)" "$TAGS0"
ok_eq C12c "no image Z, no platurum.selftest container left" \
    "$("$REAL_DOCKER" image inspect "${Z_ID:-sha256:none}" >/dev/null 2>&1 && echo present || echo absent) $("$REAL_DOCKER" ps -aq --filter label=platurum.selftest | wc -l)" \
    "absent 0"
rm -rf -- "$T"
ok_eq C12 "temp dir with all throwaway keys removed" "$(absent "$T")" absent

echo "selftest: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
