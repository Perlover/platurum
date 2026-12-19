#!/usr/bin/env bash
# Selftest of release-key.sh with throwaway keys in a temporary directory (deleted at the end).
#
# usage: release-key.sh selftest [--apk TEST_APK] — run it as `make -C contrib/platurum/release selftest` (the test queue, then the heavy-work lock)
#   TEST_APK  an aligned, debug-signed APK to copy (default: the test build named below, in the build area of
#             build-test-apk.sh); the expected certificate of its debug signature is read from TEST_APK's sibling
#             .txt (written by build-test-apk.sh)
# Run it from a git work tree of this repository (one cell checks the repository's .gitignore). It needs the key image
# (release-key.sh image), the builder image (the signing image it pins and signs with) and a token image built from
# that builder image by this checkout's Dockerfile.token (release-key.sh token-image; the selftest never builds one);
# `make selftest` runs it inside the project's test queue and then under the APK builds' heavy-work lock (it reads the
# builder image's ID once at start; a build re-tags that image). The token is SoftHSM with
# invented keys and PINs, and fake pcscd sockets of the selftest's own; ykman is a fake in an image derived from the
# token image (plus one run of the real one against a fake pcscd); token-polkit writes into a substituted root through
# stand-ins for id, pkaction and sudo. The host's pcscd, polkit, /etc and any YubiKey are never used.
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
# the builder image (BR-640: PLATURUM_BUILDER_TAG names another one, a track's own; default the shared tag)
IMAGE="${PLATURUM_BUILDER_TAG:-electrum-android-builder-img-platurum}:latest"
# the image the Makefile's SIGN_IMAGE names when none is given (release/Makefile, a literal: spelled here independently)
DEFAULT_SIGN_IMAGE=electrum-android-builder-img-platurum:latest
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

for c in docker strace script python3 setsid openssl; do command -v "$c" >/dev/null || fatal "$c not found"; done
REAL_DOCKER=$(command -v docker)
# the image ID the product must pin and run by, read here independently of the product
PIN_ID=$("$REAL_DOCKER" image inspect -f '{{.Id}}' "$IMAGE" 2>/dev/null) || fatal "image $IMAGE not found"
[[ "$PIN_ID" =~ ^sha256:[0-9a-f]{64}$ ]] || fatal "unexpected image ID form: $PIN_ID"
DEFAULT_SIGN_ID=$("$REAL_DOCKER" image inspect -f '{{.Id}}' "$DEFAULT_SIGN_IMAGE" 2>/dev/null) || fatal "image $DEFAULT_SIGN_IMAGE not found"
[[ "$DEFAULT_SIGN_ID" =~ ^sha256:[0-9a-f]{64}$ ]] || fatal "unexpected image ID form: $DEFAULT_SIGN_ID"
KEY_ID=$("$REAL_DOCKER" image inspect -f '{{.Id}}' "$KEY_REF" 2>/dev/null) || fatal "key image $KEY_REF not found (release-key.sh image)"
[[ "$KEY_ID" =~ ^sha256:[0-9a-f]{64}$ ]] || fatal "unexpected image ID form: $KEY_ID"
[ "$KEY_ID" != "$PIN_ID" ] || fatal "the key image and the builder image are one image"
# the token image: built from the builder image (label) by this checkout's Dockerfile.token (label = its sha256, R3),
# tagged by token-image; found here independently of the product
TOKEN_REPO=platurum-release-token
TDF_SHA=$(sha256sum < "$SELF_DIR/Dockerfile.token" | cut -c1-64)
TOKEN_ID=$("$REAL_DOCKER" image ls -q --no-trunc --filter "label=platurum.release.token-base=$PIN_ID" \
    --filter "label=platurum.release.token-dockerfile=$TDF_SHA" | sort -u)
[[ "$TOKEN_ID" =~ ^sha256:[0-9a-f]{64}$ ]] \
    || fatal "no single token image of the builder image built from this Dockerfile.token: build one with release-key.sh token-image (README Selftest)"
[ "$("$REAL_DOCKER" image inspect -f '{{.Id}}' "$TOKEN_REPO:${TOKEN_ID#sha256:}" 2>/dev/null)" = "$TOKEN_ID" ] \
    || fatal "the token image $TOKEN_ID lacks its tag $TOKEN_REPO:<hex> (release-key.sh token-image)"
# the tags of this tool before the run (C12c) and the caller's real default key directory (M4: never touched)
own_tags() { "$REAL_DOCKER" image ls --format '{{.Repository}}:{{.Tag}}' | grep -E '^(localhost/)?platurum-(release|selftest)-' | sort; }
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
DERIVED=()   # throwaway images committed from the token or the builder image (F, G40, GX), removed like Z
FAKE_PIDS=()
I6_TMP=""
# removes the tags this run made (never one that existed before it); untags only where the image keeps another tag,
# except the selftest's own image Z, which goes with its last tag
cleanup_tags() {
    local t id n
    while IFS= read -r t; do
        [ -n "$t" ] || continue
        grep -qxF -- "$t" <<<"$TAGS0" && continue
        id=$("$REAL_DOCKER" image inspect -f '{{.Id}}' "$t" 2>/dev/null) || continue
        n=$("$REAL_DOCKER" image inspect -f '{{len .RepoTags}}' "$id" 2>/dev/null || echo 0)
        if { [ -n "$Z_ID" ] && [ "$id" = "$Z_ID" ]; } || [[ " ${DERIVED[*]} " == *" $id "* ]] || [ "$n" -gt 1 ]; then
            "$REAL_DOCKER" rmi "$t" >/dev/null 2>&1
        else
            echo "selftest: kept tag $t (its image has no other tag)"
        fi
    done < <(own_tags)
    if [ -n "$Z_ID" ] && "$REAL_DOCKER" image inspect "$Z_ID" >/dev/null 2>&1; then "$REAL_DOCKER" rmi "$Z_ID" >/dev/null 2>&1; fi
    local d
    for d in "${DERIVED[@]}"; do
        if "$REAL_DOCKER" image inspect "$d" >/dev/null 2>&1; then "$REAL_DOCKER" rmi "$d" >/dev/null 2>&1; fi
    done
}
finish() {
    if [ -n "$SAMPLER_PID" ]; then : > "$T/sample/stop" 2>/dev/null; wait "$SAMPLER_PID" 2>/dev/null; fi
    local p
    for p in "${FAKE_PIDS[@]}"; do kill "$p" 2>/dev/null; wait "$p" 2>/dev/null; done
    # BR-252: the stub of the API and the created bridge container, should the run stop inside the PU section
    for p in "${PU_STUB:-}" "${PU_BR:-}"; do [ -z "$p" ] || "$REAL_DOCKER" rm -f "$p" >/dev/null 2>&1; done
    [ -z "$I6_TMP" ] || rm -f -- "$I6_TMP" "${I6_TMP%.cert-sha256}.image-id"   # the pin too, should a regression write it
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

# ---------- the docker shim (C4d, C5, C25; BR-252 PU16, PU5c) ----------
# logs one record per call (the core limits it inherited, then argv), then copies the CLI's stdout and stderr into
# $T/dockerio (stdin, which carries the password, is passed through untouched). BR-252 (M4, E2, B6): a container may
# be made (run, create, container run, container create; after any global flag) only with exactly one --network none
# or --network container:<the full ID of the selftest's own stub, from the allow-file>; anything else leaves the
# canary and exits 97 without calling docker, so no selftest run can reach the network (PU16 proves it on a copy).
# The standard input of a play/playup/playimg run (an invented key only) is copied into $T/pu/stdin.* (PU5c, PI-S).
# write_shim FILE LOG IO CANARY DOCKER
write_shim() {
    {
        echo '#!/bin/bash'
        printf 'LOG=%q IO=%q CANARY=%q ALLOW=%q TEE=%q\n' "$2" "$3" "$4" "$T/pu/allow" "$T/pu/stdin"
        printf '%s\n' '{ printf "core=%s %s\x1f" "$(ulimit -S -c)" "$(ulimit -H -c)"; printf "%s\x1f" "$@"; printf "\n"; } >> "$LOG"'
        printf '%s\n' \
            'a=("$@"); i=0' \
            'while [ "$i" -lt "${#a[@]}" ]; do' \
            '    case "${a[$i]}" in' \
            '        --context|-c|-H|--host|--config|-l|--log-level|--tlscacert|--tlscert|--tlskey) i=$((i + 2)) ;;' \
            '        -*) i=$((i + 1)) ;;' \
            '        *) break ;;' \
            '    esac' \
            'done' \
            'sub=${a[$i]:-}' \
            'if [ "$sub" = container ]; then i=$((i + 1)); sub=${a[$i]:-}; fi' \
            'if [ "$sub" = run ] || [ "$sub" = create ]; then' \
            '    nets=0; ok=1; play=0' \
            '    for ((j = i + 1; j < ${#a[@]}; j++)); do' \
            '        t=${a[$j]}' \
            '        [[ "$t" =~ ^sha256:[0-9a-f]{64}$ ]] && break' \
            '        case "$t" in' \
            '            --network) nets=$((nets + 1)); v=${a[$((j + 1))]:-}' \
            '                if [ "$v" != none ] && ! { [ -s "$ALLOW" ] && grep -qxF -- "$v" "$ALLOW"; }; then ok=0; fi ;;' \
            '            --net|--net=*|--network=*) ok=0 ;;' \
            '            platurum.release=play|platurum.release=playup|platurum.release=playimg) play=1 ;;' \
            '        esac' \
            '    done' \
            '    if [ "$nets" != 1 ] || [ "$ok" != 1 ]; then' \
            '        : > "$CANARY"; echo "selftest shim: refused docker $sub: a network other than none or the stub'"'"'s" >&2; exit 97' \
            '    fi' \
            '    if [ "$play" = 1 ]; then f=$(mktemp "$TEE.XXXXXX"); exec < <(exec tee -- "$f"); fi' \
            'fi'
        printf '%s\n' 'exec > >(exec tee -a "$IO/stdout") 2> >(exec tee -a "$IO/stderr" >&2)'
        printf 'exec %q "$@"\n' "$5"
    } > "$1"
    chmod 700 "$1"
}
write_shim "$T/bin/docker" "$SHIM_LOG" "$T/dockerio" "$T/net-canary" "$REAL_DOCKER"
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
RK_ENV=()      # extra VAR=VALUE entries for the next rk run only
RK_STRACE=()   # extra strace options for the next rk run only (I7: a fault injected into rename*)
RK_SCRIPT=""   # the script the next rk/rk_tty run starts instead of release-key.sh (RT: release-tag.sh)

# rk ID [--xtrace] ARGS... -> RC, $T/io/ID.out, $T/io/ID.err
rk() {
    local id=$1; shift
    local bx=()
    if [ "$1" = --xtrace ]; then bx=(-x); shift; fi
    RUNS=$((RUNS + 1))
    if [ "${RK_MERGE:-0}" = 1 ]; then   # one stream: stderr into the .out file (order of the lines), the .err file empty
        ( ulimit -S -c "$CORE_HARD"; exec "${TRACE_ENV[@]}" "${RK_ENV[@]}" "${STRACE[@]}" "${RK_STRACE[@]}" -o "$T/trace/$id.log" \
            bash "${bx[@]}" "${RK_SCRIPT:-$RK}" "$@" ) > "$T/io/$id.out" 2>&1 < /dev/null
        RC=$?; : > "$T/io/$id.err"
    else
        ( ulimit -S -c "$CORE_HARD"; exec "${TRACE_ENV[@]}" "${RK_ENV[@]}" "${STRACE[@]}" "${RK_STRACE[@]}" -o "$T/trace/$id.log" \
            bash "${bx[@]}" "${RK_SCRIPT:-$RK}" "$@" ) > "$T/io/$id.out" 2> "$T/io/$id.err" < /dev/null
        RC=$?
    fi
    RK_ENV=(); RK_STRACE=(); RK_SCRIPT=""
}

# rk_tty ID [--xtrace] PROMPT=FILE... -- ARGS...: runs release-key.sh on a pty (script(1)); each FILE is sent only after
# its PROMPT has appeared in the transcript (input that arrives before `read -s` would be echoed); once the run has
# ended, the FILEs left are not sent (a run refused before a prompt does not wait for it)
rk_tty() {
    local id=$1; shift
    local feeds=() bx=()
    if [ "$1" = --xtrace ]; then bx=(-x); shift; fi
    while [ "$1" != -- ]; do feeds+=("$1"); shift; done
    shift
    RUNS=$((RUNS + 1))
    local cmd fifo="$T/tty/$id.fifo" ts="$T/tty/$id.typescript" f prompt file n i spid
    printf -v cmd '%q ' "${TRACE_ENV[@]}" "${RK_ENV[@]}" "${STRACE[@]}" -o "$T/trace/$id.log" bash "${bx[@]}" "${RK_SCRIPT:-$RK}" "$@"
    RK_ENV=(); RK_SCRIPT=""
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
            kill -0 "$spid" 2>/dev/null || break 2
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

# binds SRC:DST:MODE... -> BINDS: --mount options (B1: a bind mount fails on a missing source, where -v would make it
# a root-owned directory that the final rm -rf of $T cannot remove)
binds() {
    local m mode src
    BINDS=()
    for m in "$@"; do
        mode=${m##*:}; m=${m%:*}; src=${m%%:*}
        BINDS+=(--mount "type=bind,src=$src,dst=${m#*:}$([ "$mode" = ro ] && echo ,readonly)")
    done
}
# own container for the selftest's independent readings (never through the shim, never labelled platurum.release)
own_box() {
    local mounts=() BINDS
    while [ "$1" != -- ]; do mounts+=("$1"); shift; done
    binds "${mounts[@]}"; mounts=("${BINDS[@]}")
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
# C12d — HARNESS GUARD (B1), not product coverage: the selftest's own reading of a missing file makes no path (with -v,
# docker made it a root-owned directory that the final rm -rf could not remove)
apk_view "$T/nowhere/x.apk" > /dev/null
ok_eq C12d "HARNESS GUARD: own_box on a missing source: no path created" "$(absent "$T/nowhere")" absent

# ---------- throwaway tty passwords (known in advance: the sampler can match them during the tty runs) ----------
mkpw() { { printf 'Tty pw-%s ' "$1"; head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'; echo; } > "$T/secrets/$1.pw"; cat -- "$T/secrets/$1.pw" >> "$PATS"; }
mkpw tty1; mkpw tty2; mkpw tty3a; mkpw tty3b

# ---------- sampler (C4b, C5 inspect) ----------
sampler() {
    local cid pid cg p label seen_java round_java_sign=0 round_java_create=0 round_java_tsign=0 hits=0 nocore=0 js jc jt cmdl comm line
    local -A inspected=() tjava=()
    while [ ! -e "$T/sample/stop" ]; do
        js=0; jc=0; jt=0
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
                    case "$label" in sign) js=1 ;; create) jc=1 ;; tsign) jt=1 ;; esac
                    # every distinct java process of a token-signing container (one signer, never a retry)
                    if [ "$label" = tsign ] && [ -z "${tjava[$cid:$p]:-}" ]; then
                        tjava[$cid:$p]=1; echo "$cid $p" >> "$T/sample/tsign-java.txt"
                    fi
                fi
            done < <(cat "/sys/fs/cgroup$cg/cgroup.procs" 2>/dev/null)
        done
        round_java_sign=$((round_java_sign + js)); round_java_create=$((round_java_create + jc)); round_java_tsign=$((round_java_tsign + jt))
        sleep 0.03
    done
    echo "java_rounds_sign=$round_java_sign java_rounds_create=$round_java_create java_rounds_tsign=$round_java_tsign hits=$hits nocore_missing=$nocore" > "$T/sample/summary"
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
for p in x.p12 x.pfx x.jks x.keystore x.password x.token-pin; do
    git -C "$REPO" check-ignore -q "contrib/platurum/release/$p" && n=$((n + 1))
done
ok_eq C6d ".gitignore ignores keystores, password files and token PIN files (of 6)" "$n" 6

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
bad += [l for l in lines if re.match(r'^\s*export\b', l) and l.strip() != 'export KEY_DIR KEY_NAME SIGN_IMAGE REVIEWED_ID IN OUT TAG RELEASE_ROOT SEED_CACHE EXPORT SIGNED PEPK_JAR ENC_KEY CONFIRM SHOTS']
bad += [l for l in lines if '$(PASSWORD_MODE)' in l and not re.match(r'^(else )?ifeq \(\$\(PASSWORD_MODE\),(generate|tty)\)$', l.strip())]
bad += [l for l in lines if '$(SIGN_WITH)' in l and not re.match(r'^(else )?ifeq \(\$\(SIGN_WITH\),(token|keystore)\)$', l.strip())]
bad += [l for l in lines if '$(SIGN)' in l and not re.match(r'^(else )?ifeq \(\$\(SIGN\),(both|aab|apk)\)$', l.strip())]
bad += [l for l in lines if '$(NOT_SENT_FOR_REVIEW)' in l and not re.match(r'^(else )?ifeq \(\$\(NOT_SENT_FOR_REVIEW\),(1|)\)$', l.strip())]
bad += [l for l in lines if '$(DRY_RUN)' in l and not re.match(r'^(else )?ifeq \(\$\(DRY_RUN\),(1|)\)$', l.strip())]
for v in ('KEY_DIR', 'PASSWORD_MODE', 'KEY_NAME', 'SIGN_IMAGE', 'REVIEWED_ID', 'IN', 'OUT', 'TAG', 'RELEASE_ROOT', 'SEED_CACHE', 'SIGN_WITH',
          'SIGN', 'EXPORT', 'SIGNED', 'PEPK_JAR', 'ENC_KEY', 'CONFIRM', 'NOT_SENT_FOR_REVIEW', 'SHOTS', 'DRY_RUN'):
    if 'ifneq ($(origin %s),command line)' % v not in text: bad.append('no command-line rule for ' + v)
for req in ('unexport PASSWORD_MODE SIGN_WITH SIGN NOT_SENT_FOR_REVIEW DRY_RUN', 'MAKEOVERRIDES :=', '.NOTPARALLEL:'):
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
# make pin without SIGN_IMAGE pins the Makefile's default image (= PIN_ID unless PLATURUM_BUILDER_TAG names another builder)
mk x1p pin KEY_DIR="$X" REVIEWED_ID="$DEFAULT_SIGN_ID"
ok_eq X1 "make pin: exit code, the pin" "$RC $(cat -- "$X/developer.image-id" 2>&1)" "0 $DEFAULT_SIGN_ID"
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

# ========== the token (BR-221): SoftHSM with invented keys and PINs, fake pcscd sockets, a fake ykman ==========
# Never the host's pcscd, never a YubiKey: every pcscd directory below is the selftest's own (named pcscd, as R2 demands).

# own container on the token image (the selftest's independent readings and fixtures; never labelled platurum.release).
# The one place where a fixture PIN sits in argv: softhsm2-util/pkcs11-tool here set and use the PINs of invented tokens
# in throwaway stores (not traced, not sampled; the PINs come from mounted files).
own_tbox() {
    local mounts=() BINDS
    while [ "$1" != -- ]; do mounts+=("$1"); shift; done
    binds "${mounts[@]}"; mounts=("${BINDS[@]}")
    shift
    local script=$1; shift
    "$REAL_DOCKER" run --rm -i --pull never --network none --user "$UG" --read-only --tmpfs /tmp --workdir /tmp -e HOME=/tmp \
        --cap-drop ALL --security-opt no-new-privileges --pids-limit 256 --ulimit core=0 --label platurum.selftest=1 \
        "${mounts[@]}" --entrypoint /bin/bash "$TOKEN_ID" -c "set -euo pipefail; BT=$BT; M=/usr/lib/x86_64-linux-gnu/softhsm/libsofthsm2.so
printf 'directories.tokendir = /softhsm\nobjectstore.backend = file\nlog.level = ERROR\n' > /tmp/softhsm2.conf; export SOFTHSM2_CONF=/tmp/softhsm2.conf
$script" own "$@"
}
# PINs: 8 characters, 6 of [A-Za-z0-9] and 2 of !#%&*+=?@^~ (E9: never a chance hit in a log); the SO PIN 40 characters
mkdir -m 700 "$T/pins"
mkpin() {
    { head -c 4096 /dev/urandom | tr -dc 'A-Za-z0-9' | head -c "${2:-6}"; [ -n "${2:-}" ] || head -c 4096 /dev/urandom | tr -dc '!#%&*+=?@^~' | head -c 2; echo; } \
        > "$T/pins/$1.pin"
    cat -- "$T/pins/$1.pin" >> "$PATS"
}
mkpin right; mkpin wrong; mkpin other; mkpin so 40
ok_eq T0 "fixture PINs: 8 characters with 2 of !#%&*+=?@^~ (right, wrong, other), SO PIN 40" \
    "$(for n in right wrong other; do grep -cxE '[A-Za-z0-9]{6}[!#%&*+=?@^~]{2}' "$T/pins/$n.pin"; done | tr -d '\n') $(grep -cxE '[A-Za-z0-9]{40}' "$T/pins/so.pin")" "111 1"
# two throwaway keys of the product (create), pinned to the token image
rk t0a create --dir "$KD" --name dev-t --password generate
rk t0b create --dir "$KD" --name dev-u --password generate
cat -- "$KD/dev-t.password" "$KD/dev-u.password" >> "$PATS" 2>/dev/null
DT=$(ks_digest "$KD/dev-t.p12" "$KD/dev-t.password")
DU=$(ks_digest "$KD/dev-u.p12" "$KD/dev-u.password")
rk t0p pin --expect "$KD/dev-t.cert-sha256" --image "$TOKEN_ID" --reviewed "$TOKEN_ID"
ok_eq T0 "dev-t and dev-u created, dev-t pinned to the token image" \
    "$(cat -- "$KD/dev-t.image-id" 2>&1) $([[ "$DT" =~ ^[0-9a-f]{64}$ ]] && [[ "$DU" =~ ^[0-9a-f]{64}$ ]] && [ "$DT" != "$DU" ] && echo two-keys)" \
    "$TOKEN_ID two-keys"
printf '%s\n' "$TOKEN_ID" > "$KD/dev-u.image-id"
# mk_token STORE LABEL KEY ID...: a SoftHSM token LABEL holding KEY's private key (first ID) and certificate (every ID),
# with ykcs11's labels for slot 9c
mk_token() {
    local d=$1 l=$2 k=$3; shift 3
    [ -d "$d" ] || mkdir -m 700 "$d"
    own_tbox "$d:/softhsm:rw" "$KD:/k:ro" "$T/pins:/s:ro" -- '
        P=$(head -n 1 /s/right.pin); SO=$(head -n 1 /s/so.pin); L=$1; N=$2; shift 2
        softhsm2-util --init-token --free --label "$L" --so-pin "$SO" --pin "$P" >/dev/null
        openssl pkcs12 -in "/k/$N.p12" -nodes -nocerts -passin "file:/k/$N.password" 2>/dev/null | openssl pkey -outform DER -out /tmp/k.der
        openssl x509 -in "/k/$N.cert.pem" -outform DER -out /tmp/c.der
        pkcs11-tool --module "$M" --token-label "$L" --login --pin "$P" --write-object /tmp/k.der --type privkey --id "$1" \
            --label "Private key for Digital Signature" >/dev/null 2>&1
        for id in "$@"; do
            pkcs11-tool --module "$M" --token-label "$L" --login --pin "$P" --write-object /tmp/c.der --type cert --id "$id" \
                --label "X.509 Certificate for Digital Signature" >/dev/null 2>&1
        done' "$l" "$k" "$@" < /dev/null 2>/dev/null
}
# own reading of a store: one line per initialized token, "LABEL|FLAGS"
tflags() {
    own_tbox "$1:/softhsm:rw" -- 'pkcs11-tool --module "$M" -L 2>/dev/null | sed -n -e "s/^  token label *: //p" -e "s/^  token flags *: /|/p" | paste -d "" - -' \
        < /dev/null 2>/dev/null
}
lows() { tflags "$1" | grep -c 'user PIN count low'; }
H="$T/hsm"; mkdir -m 700 "$H"
mk_token "$H/one" one dev-t 02
cp -a -- "$H/one" "$H/w1"; cp -a -- "$H/one" "$H/w2"; cp -a -- "$H/one" "$H/m"; cp -a -- "$H/one" "$H/L"; cp -a -- "$H/one" "$H/n"
mk_token "$H/zero" zero dev-u 02
mkdir -m 700 "$H/empty"
mk_token "$H/two" twoa dev-t 02; mk_token "$H/two" twob dev-t 02
mk_token "$H/obj" obj dev-t 02 01
mk_token "$H/S" sa dev-t 02; mk_token "$H/S" sb dev-u 02
ok_eq T0 "fixture stores (own pkcs11-tool): tokens of one, zero, empty, two, obj, S" \
    "$(for d in one zero empty two obj S; do tflags "$H/$d" | grep -c .; done | tr '\n' ' ')" "1 1 0 2 1 2 "
ok_eq T0 "fixture store obj holds the certificate in two objects (own pkcs11-tool)" \
    "$(own_tbox "$H/obj:/softhsm:rw" -- 'pkcs11-tool --module "$M" -O --type cert 2>/dev/null | grep -c "^Certificate Object"' < /dev/null 2>/dev/null)" 2
# L: one wrong login before the run (count low), by the selftest's own pkcs11-tool
own_tbox "$H/L:/softhsm:rw" "$T/pins:/s:ro" -- 'pkcs11-tool --module "$M" --login --pin "$(head -n 1 /s/wrong.pin)" -O >/dev/null 2>&1 || true' < /dev/null
ok_eq T0 "fixture store L reports count low, one does not (own pkcs11-tool)" "$(lows "$H/L") $(lows "$H/one")" "1 0"
SH=(--module softhsm --softhsm-dir)
TOKEN_BASE_PREFIX=localhost/platurum-release-token-base:   # the build's temporary base tag, spelled here independently
tsr() { R0=$(shim_runs); RT0=$(tsign_runs); }
tsign_runs() { grep -c $'\x1fplaturum.release=tsign\x1f' "$SHIM_LOG"; }

# ---------- TP: the token PIN file (D2) ----------
P_TNEW="New token PIN for key '"; P_TREP="Repeat the token PIN for key '"
rk_tty tp1 "${P_TNEW}dev-t': =$T/pins/right.pin" "${P_TREP}dev-t': =$T/pins/right.pin" -- token-pin-file --dir "$KD" --name dev-t
ok_eq TP1 "token-pin-file typed twice: exit code, mode, content = the typed PIN, both prompts" \
    "$RC $(stat -c %a -- "$KD/dev-t.token-pin" 2>&1) $(cmp -s "$KD/dev-t.token-pin" "$T/pins/right.pin" && echo equal || echo differs) $(grep -cF -e "${P_TNEW}dev-t'" -e "${P_TREP}dev-t'" "$T/tty/tp1.typescript")" \
    "0 600 equal 2"
ok_eq TP1 "PIN not echoed (transcript); core-dump warning lines (host-derived: $WARN_EXP)" \
    "$(hits_in "$T/tty/tp1.typescript") $(grep -c '^release-key: WARNING: kernel.core_pattern pipes core dumps to a handler' "$T/tty/tp1.typescript")" "0 $WARN_EXP"
rk_tty tp2 "${P_TNEW}dev-q': =$T/pins/right.pin" "${P_TREP}dev-q': =$T/pins/other.pin" -- token-pin-file --dir "$KD" --name dev-q
ok_eq TP2 "entries differ: exit code, the line, no file" \
    "$RC $(grep -c '^release-key: refused: the two entries differ' "$T/tty/tp2.typescript") $(absent "$KD/dev-q.token-pin")" "1 1 absent"
printf '123456\n' > "$T/work/factory.txt"; printf 'Ab#1x\n' > "$T/work/short.txt"
rk_tty tp3 "${P_TNEW}dev-q': =$T/work/factory.txt" -- token-pin-file --dir "$KD" --name dev-q
ok_eq TP3 "the factory PIN: exit code, the line, no file, the value not echoed" \
    "$RC $(grep -c '^release-key: refused: that is the factory PIN; change it on the token first' "$T/tty/tp3.typescript") $(absent "$KD/dev-q.token-pin") $(grep -c 123456 "$T/tty/tp3.typescript")" \
    "1 1 absent 0"
rk_tty tp4 "${P_TNEW}dev-q': =$T/work/short.txt" -- token-pin-file --dir "$KD" --name dev-q
ok_eq TP4 "5 characters: exit code, the line, no file" \
    "$RC $(grep -c '^release-key: refused: the token PIN must be 6 to 8 printable ASCII characters' "$T/tty/tp4.typescript") $(absent "$KD/dev-q.token-pin")" "1 1 absent"
rk_tty tp5 -- token-pin-file --dir "$KD" --name dev-t
ok_eq TP5 "the file exists: exit code, the line, before any prompt" \
    "$RC $(grep -c "^release-key: refused: $KD/dev-t.token-pin already exists" "$T/tty/tp5.typescript") $(grep -c "$P_TNEW" "$T/tty/tp5.typescript")" "1 1 0"
rk_tty tp6 --xtrace "${P_TNEW}dev-r': =$T/pins/right.pin" "${P_TREP}dev-r': =$T/pins/right.pin" -- token-pin-file --dir "$KD" --name dev-r
ok_eq TP6 "under bash -x: exit code, started with -x, the PIN in no output" \
    "$RC $(grep -c '^[0-9]* *execve("/usr/bin/bash", \["bash", "-x", ' "$T/trace/tp6.log") $(hits_in "$T/tty/tp6.typescript" "$T/io/tp6.out" "$T/io/tp6.err")" "0 1 0"
mk tp7 token-pin-file KEY_DIR="$T/k0"
ok_eq TP7 "make token-pin-file without a terminal: make's exit code, the line, no file" \
    "$RC $(grep -cx 'release-key: refused: typing a password or a PIN needs a terminal (/dev/tty)' "$T/io/tp7.err") $(absent "$T/k0/developer.token-pin")" "2 1 absent"
rk_tty tp8 -- token-pin-file --dir "$T/sync" --name dev-s
ok_eq TP8 "a directory inside a Syncthing folder: exit code, the line" \
    "$RC $(grep -c "^release-key: refused: $T/sync is inside a Syncthing folder ($T/sync)" "$T/tty/tp8.typescript")" "1 1"
mk tp9 -n token-pin-file KEY_DIR="$T/k0" KEY_NAME=upload
ok_eq TP9 "make -n token-pin-file: the line" \
    "$(grep -cxF 'bash release-key.sh token-pin-file --dir "$KEY_DIR" --name "$KEY_NAME"' "$T/io/tp9.out")" 1

# ---------- TC: token-check on SoftHSM (D4: the certificate before any PIN) ----------
tc() { rk "$1" token-check --expect "$KD/dev-t.cert-sha256" "${SH[@]}" "$2"; }
tc tc1 "$H/one"
ok_eq TC1 "one token with the certificate: exit code, the line (own keytool digest), no warning" \
    "$RC $(grep -cE "^token ok: slot 0x[0-9a-f]+ holds the certificate SHA-256 $DT \(no PIN was used\)\$" "$T/io/tc1.out") $(grep -c WARNING "$T/io/tc1.err")" "0 1 0"
for c in zero:tc2 empty:tc3; do
    tc "${c#*:}" "$H/${c%%:*}"
    ok_eq TC2 "store ${c%%:*}: exit code, the line" \
        "$RC $(grep -cx "release-key: refused: no inserted token holds the certificate $DT: insert the token" "$T/io/${c#*:}.err")" "1 1"
done
for c in two:tc4 obj:tc5; do
    tc "${c#*:}" "$H/${c%%:*}"
    ok_eq TC4 "store ${c%%:*} (two tokens / two objects): exit code, the line" \
        "$RC $(grep -cx "release-key: refused: the certificate $DT is in more than one place (several tokens or objects): leave one token inserted" "$T/io/${c#*:}.err")" "1 1"
done
tc tc6 "$H/L"
ok_eq TC6 "count low before the run: exit code, the warning, the ok line" \
    "$RC $(grep -c '^release-key: WARNING: the token reports a wrong PIN entered before (PIN count low)' "$T/io/tc6.err") $(grep -c '^token ok: ' "$T/io/tc6.out")" "0 1 1"
# F: the token image with a pkcs11-tool that adds a flag from STORE/fake-flags to `-L` (SoftHSM never sets final try or
# locked); the spellings are the ones recorded from opensc 0.26.1 (name), or the PKCS#11 bit in "other flags=0x…" (bit)
cat > "$T/work/pkcs11-tool" <<'EOF'
#!/bin/bash
# selftest only: pkcs11-tool -L with the flag of /softhsm/fake-flags added (name, bit) or removed (strip); with
# /softhsm/fd3-probe present, one line per call into /softhsm/fd3.log: whether this process holds the token
# container's fd 3 (the PIN), and one into /softhsm/stdin.log: whether its stdin is /dev/null
if [ -e /softhsm/fd3-probe ]; then
    if [ -e /proc/self/fd/3 ]; then echo "fd3 open" >> /softhsm/fd3.log; else echo "fd3 closed" >> /softhsm/fd3.log; fi
    if [ /proc/self/fd/0 -ef /dev/null ]; then echo "stdin null" >> /softhsm/stdin.log; else echo "stdin other" >> /softhsm/stdin.log; fi
fi
out=$(/usr/bin/pkcs11-tool "$@"); rc=$?
if [ -r /softhsm/fake-flags ] && [[ " $* " == *" -L "* ]]; then
    read -r how what < /softhsm/fake-flags
    if [ "$how" = name ]; then
        out=$(sed "s/^\(  token flags *: .*\)$/\1, $what/" <<<"$out")
    elif [ "$how" = strip ]; then
        out=$(sed "/^  token flags *: /s/, $what//" <<<"$out")
    else
        o=$(sed -n 's/.*other flags=0x\([0-9a-f]*\).*/\1/p' <<<"$out" | head -n 1)
        out=$(sed "s/other flags=0x[0-9a-f]*/other flags=0x$(printf '%x' $(( 16#${o:-0} | 16#$what )))/" <<<"$out")
    fi
fi
printf '%s\n' "$out"
exit "$rc"
EOF
chmod 755 "$T/work/pkcs11-tool"
derive() {   # derive FROM LABEL_SHA [FILE DEST] -> the ID of a throwaway image committed from FROM
    local c id
    c=$("$REAL_DOCKER" create --user "$UG" --network none --label platurum.selftest=1 "$1" true 2>/dev/null)
    [ -z "${3:-}" ] || "$REAL_DOCKER" cp "$3" "$c:$4" >/dev/null 2>&1
    id=$("$REAL_DOCKER" commit --change "LABEL platurum.release.token-dockerfile=$2 platurum.selftest.derived=1" "$c" 2>/dev/null)
    "$REAL_DOCKER" rm "$c" >/dev/null 2>&1
    echo "$id"
}
F_ID=$(derive "$TOKEN_ID" "$TDF_SHA" "$T/work/pkcs11-tool" /usr/local/bin/pkcs11-tool); DERIVED+=("$F_ID")
G40_ID=$(derive "$PIN_ID" "$TDF_SHA"); DERIVED+=("$G40_ID")
GX_ID=$(derive "$TOKEN_ID" "$(printf '0%.0s' {1..64})"); DERIVED+=("$GX_ID")
ok_eq T0 "derived images F, G40, GX: three new IDs" \
    "$(for i in "$F_ID" "$G40_ID" "$GX_ID"; do [[ "$i" =~ ^sha256:[0-9a-f]{64}$ ]] && [ "$i" != "$TOKEN_ID" ] && echo -n y; done)" yyy
# P: the token image with a python3 that stands in for the PC/SC probe (TS14): its result names whether its process
# holds the token container's fd 3 (the PIN) and whether its stdin is /dev/null; it reads neither
cat > "$T/work/python3" <<'EOF'
#!/bin/bash
# selftest only: the PC/SC probe's stand-in
if [ -e /proc/self/fd/3 ]; then a=fd3open; else a=fd3closed; fi
if [ /proc/self/fd/0 -ef /dev/null ]; then b=stdinnull; else b=stdinother; fi
echo "$a-$b"
EOF
chmod 755 "$T/work/python3"
# (the image's PATH starts with /opt/venv/bin, whose python3 is a chain of links: docker cp writes through them, so
# P has no real interpreter — P runs TS14 only)
P_ID=$(derive "$TOKEN_ID" "$TDF_SHA" "$T/work/python3" /opt/venv/bin/python3); DERIVED+=("$P_ID")
pindir() {   # pindir DIR IMAGE: a copy of dev-t's public files pinned to IMAGE
    mkdir -m 700 "$1"; cp -- "$KD/dev-t.cert-sha256" "$1/"; printf '%s\n' "$2" > "$1/dev-t.image-id"; chmod 644 "$1/dev-t.image-id"
}
pindir "$T/tf" "$F_ID"; pindir "$T/tg40" "$G40_ID"; pindir "$T/tgx" "$GX_ID"; pindir "$T/tb" "$PIN_ID"; pindir "$T/tp" "$P_ID"
for c in "name final user PIN try:f1" "name user PIN locked:f2" "bit 20000:f3"; do
    cp -a -- "$H/one" "$H/${c#*:}"; printf '%s\n' "${c%:*}" > "$H/${c#*:}/fake-flags"
    rk "tc7${c#*:}" token-check --expect "$T/tf/dev-t.cert-sha256" "${SH[@]}" "$H/${c#*:}"
    ok_eq TC7 "flag '${c%:*}' (fake pkcs11-tool): exit code, the line" \
        "$RC $(grep -cx 'release-key: refused: the token reports the final PIN try or a locked PIN; the PIN is not presented (README "The token", a locked token)' "$T/io/tc7${c#*:}.err")" "1 1"
done
rk tc7c token-check --expect "$T/tf/dev-t.cert-sha256" "${SH[@]}" "$H/one"
# TS10 (closes the hole of the implementer's own mutation): no step before the signer holds the PIN's descriptor — every
# pkcs11-tool call of a token signing sees fd 3 closed (the fake pkcs11-tool of F records it); the signing goes through
cp -a -- "$H/one" "$H/p"; : > "$H/p/fd3-probe"
mkdir -m 700 "$T/tout10"
rk ts10 sign --token --expect "$T/tf/dev-t.cert-sha256" --pin-file "$KD/dev-t.token-pin" "${SH[@]}" "$H/p" "$APK" "$T/tout10/p.apk"
ok_eq TS10 "pkcs11-tool calls of a token signing that held fd 3 (the PIN): exit code, calls seen (>= 3), open" \
    "$RC $([ "$(grep -c . "$H/p/fd3.log" 2>/dev/null)" -ge 3 ] && echo seen || echo none) $(grep -c 'fd3 open' "$H/p/fd3.log" 2>/dev/null)" "0 seen 0"
# (B-F5, MB6) the same calls of the same signing: stdin of every one is /dev/null, never the container's stdin (the PIN)
ok_eq TS10 "pkcs11-tool calls of that token signing whose stdin was not /dev/null: calls seen (>= 3), not /dev/null" \
    "$([ "$(grep -c . "$H/p/stdin.log" 2>/dev/null)" -ge 3 ] && echo seen || echo none) $(grep -c 'stdin other' "$H/p/stdin.log" 2>/dev/null)" "seen 0"
ok_eq TC7 "the fake pkcs11-tool without a fake flag: token ok (the fake changes nothing else)" "$RC $(grep -c '^token ok: ' "$T/io/tc7c.out")" "0 1"
# TC8 — LINTER (reads the recorded spellings and the product as text): the product's matcher names every flag that
# opensc 0.26.1's pkcs11-tool spells (recorded: evidence/token-sign/e6-pkcs11-tool-flag-spellings.txt)
ok_eq TC8 "LINTER: the recorded flag spellings found in release-key.sh (of 3)" \
    "$(for f in 'user PIN count low' 'final user PIN try' 'user PIN locked'; do grep -cF "\"$f\"" "$RK"; done | tr '\n' ' ')" "1 1 1 "
rk tc9 token-check --expect "$T/tg40/dev-t.cert-sha256" "${SH[@]}" "$H/one"
ok_eq TC9 "a token image without the token tools (G40): exit code, the line" \
    "$RC $(grep -cx "release-key: refused: the pinned image $G40_ID lacks the token tools: build the token image (make token-image) and pin it (README \"The token\")" "$T/io/tc9.err")" "1 1"
R0=$(shim_runs)
for c in tgx:tca tb:tcb; do
    rk "${c#*:}" token-check --expect "$T/${c%%:*}/dev-t.cert-sha256" "${SH[@]}" "$H/one"
    ok_eq TC10 "(R3) pinned image of another Dockerfile.token (${c%%:*}): exit code, the line" \
        "$RC $(grep -c "^release-key: refused: the pinned image .* is not a token image of this Dockerfile.token: build one (make token-image) and pin it" "$T/io/${c#*:}.err")" "1 1"
done
ok_eq TC10 "no container was started by the two refused checks" "$(( $(shim_runs) - R0 ))" 0
mk tc11 -n token-check KEY_DIR="$T/k0"
ok_eq TC11 "make -n token-check: the line" "$(grep -cxF 'bash release-key.sh token-check --expect "$KEY_DIR/$KEY_NAME.cert-sha256"' "$T/io/tc11.out")" 1

# ---------- TS: sign --token on SoftHSM (acceptance 3-5) ----------
cp -- "$APK" "$T/work/t.apk"
python3 -I - "$T/work/t.aab" <<'EOF'
import os, sys, zipfile
with zipfile.ZipFile(sys.argv[1], 'w', zipfile.ZIP_DEFLATED) as z:
    z.writestr('BundleConfig.pb', os.urandom(64))
    z.writestr('base/manifest/AndroidManifest.xml', os.urandom(256))
    z.writestr('base/dex/classes.dex', os.urandom(4096))
EOF
TP="$KD/dev-t.token-pin"
ts() { local id=$1 store=$2 pin=$3; shift 3; rk "$id" sign --token --expect "$KD/dev-t.cert-sha256" --pin-file "$pin" "${SH[@]}" "$store" "$@"; }
mkdir -m 700 "$T/tout"
# the touch prompts (BR-237, D5), spelled here independently of the product
touch_lines() { grep -E '^TOUCH the token now \([0-9]+ of [0-9]+\) / Коснитесь токена \([0-9]+ из [0-9]+\)$' "$@" | sed 's/^\(TOUCH the token now ([0-9]* of [0-9]*)\).*$/\1/' | tr '\n' '|'; }
# the docker CLI's stderr (the containers' raw stderr, copied by the shim) from a mark on
dio_mark() { DIO0=$(stat -c %s -- "$T/dockerio/stderr"); }
dio_err() { tail -c +$((DIO0 + 1)) -- "$T/dockerio/stderr"; }
dio_mark
ts ts1 "$H/one" "$TP" "$T/work/t.apk" "$T/tout/t1.apk"
DIO_TS1=$(dio_err)
VIEW_T=$(apk_view "$T/tout/t1.apk")
ok_eq TS1 "APK with the token: exit code, the lines" \
    "$RC $(grep -cx "signed with the token and verified: $T/tout/t1.apk" "$T/io/ts1.out") $(grep -cx "certificate SHA-256: $DT" "$T/io/ts1.out")" "0 1 1"
ok_eq TS1 "(BR-237 D5) the touch prompts of an APK on stderr: two, in order; no FAILED line" \
    "$(touch_lines "$T/io/ts1.err") $(grep -c '^release-key: FAILED at step' "$T/io/ts1.err")" "TOUCH the token now (1 of 2)|TOUCH the token now (2 of 2)| 0"
# (the image's bash prints its locale warning at start-up, before any line of a script, in every container of the run)
BASH_LOCALE='/bin/bash: warning: setlocale: LC_ALL: cannot change locale (en_US.UTF-8): No such file or directory'
ok_eq TS1 "(D5, I2) the containers' raw stderr of that run (shim copy) besides bash's start-up warning: exactly the two prompt lines; the warning once per container (precheck, tsign, verify)" \
    "$(grep -vxF -- "$BASH_LOCALE" <<<"$DIO_TS1" | grep -c .) $(grep -vxF -- "$BASH_LOCALE" <<<"$DIO_TS1" | touch_lines) $(grep -cxF -- "$BASH_LOCALE" <<<"$DIO_TS1")" \
    "2 TOUCH the token now (1 of 2)|TOUCH the token now (2 of 2)| 3"
ok_eq TS1 "(I2) the PIN in that run's outputs and the container's raw stderr" \
    "$(hits_in "$T/io/ts1.out" "$T/io/ts1.err") $(grep -caF -f "$PATS" <<<"$DIO_TS1")" "0 0"
# the same signing with stdout and stderr merged: the prompts come before the result (the host waits for its filter)
RK_MERGE=1 ts ts1m "$H/one" "$TP" "$T/work/t.apk" "$T/tout/t1m.apk"
ok_eq TS1 "(D5, E1) one stream: the two prompts, then the result line" \
    "$RC $(grep -E '^(TOUCH the token now|signed with the token and verified)' "$T/io/ts1m.out" | sed 's/^\(TOUCH the token now ([0-9]* of [0-9]*)\).*$/\1/; s/^\(signed with the token and verified\).*/\1/' | tr '\n' '|')" \
    "0 TOUCH the token now (1 of 2)|TOUCH the token now (2 of 2)|signed with the token and verified|"
ok_eq TS1 "own apksigner: schemes and signers" \
    "$(grep -E '^(Verified using v[1234] scheme|Number of signers)' <<<"$VIEW_T" | sed 's/ (.*)//' | tr '\n' '|')" \
    "Verified using v1 scheme: false|Verified using v2 scheme: true|Verified using v3 scheme: true|Verified using v4 scheme: false|Number of signers: 1|"
ok_eq TS1 "own apksigner digest == own keytool digest of dev-t; no v1 entries" \
    "$(apk_digest "$VIEW_T") $(grep -cE '^META-INF/([^/]+\.(SF|RSA|DSA|EC)|MANIFEST\.MF)$' <<<"$VIEW_T")" "$DT 0"
rk ts1f sign --keystore "$KD/dev-t.p12" --name dev-t --expect "$KD/dev-t.cert-sha256" --password-file "$KD/dev-t.password" \
    "$T/work/t.apk" "$T/tout/t1f.apk"
ok_eq TS1 "the same key from its .p12, the same input: exit code, the token's APK byte-identical (F2b)" \
    "$RC $(cmp -s "$T/tout/t1.apk" "$T/tout/t1f.apk" && echo identical || echo differ)" "0 identical"
ts ts2 "$H/one" "$TP" "$T/work/t.aab" "$T/tout/t2.aab"
AABT=$(own_box "$T/tout/t2.aab:/a/x.aab:ro" -- 'rc=0; jarsigner -verify -strict /a/x.aab >/dev/null 2>&1 || rc=$?; echo "rc $rc"
    keytool -printcert -jarfile /a/x.aab' < /dev/null 2>/dev/null)
ok_eq TS2 "AAB with the token: exit code, own jarsigner -strict exit, own keytool: one signer of dev-t" \
    "$RC $(sed -n 's/^rc //p' <<<"$AABT") $(grep -c '^Signer #' <<<"$AABT") $(sed -n 's/^[[:space:]]*SHA256: *//p' <<<"$AABT" | tr -d ': ' | tr 'A-F' 'a-f')" \
    "0 4 1 $DT"
ok_eq TS2 "(D5) the touch prompt of an AAB: one, (1 of 1)" "$(touch_lines "$T/io/ts2.err")" "TOUCH the token now (1 of 1)|"
cp -- "$T/pins/wrong.pin" "$T/pins/wrong.file"
ts ts3 "$H/w1" "$T/pins/wrong.file" "$T/work/t.apk" "$T/tout/t3.apk"
ok_eq TS3 "wrong PIN (APK): exit code 3, the line, no OUT, no staging" \
    "$RC $(grep -cx "release-key: the token refused the PIN in $T/pins/wrong.file: one try used, not retried; check the tries left (make -C contrib/platurum/release token-piv-info), then remove that file and write it anew (make token-pin-file) before the next run" "$T/io/ts3.err") $(absent "$T/tout/t3.apk") $(leftovers "$T/tout" '.sign.*')" \
    "3 1 absent 0"
ok_eq TS3 "(D5, E1) a wrong PIN: no touch prompt (no C_SignInit), no FAILED line" \
    "$(touch_lines "$T/io/ts3.err")$(grep -c '^release-key: FAILED at step' "$T/io/ts3.err")" "0"
ok_eq TS3 "the wrong PIN reached the token: it now reports count low (own pkcs11-tool; one JVM per run: T1J; logins inside that JVM: not measured, the flag does not count them)" "$(lows "$H/w1")" 1
ts ts4 "$H/w2" "$T/pins/wrong.file" "$T/work/t.aab" "$T/tout/t4.aab"
ok_eq TS4 "wrong PIN (AAB; jarsigner names no CKR code, the new flag tells): exit code 3, no OUT" \
    "$RC $(grep -c '^release-key: the token refused the PIN in ' "$T/io/ts4.err") $(absent "$T/tout/t4.aab")" "3 1 absent"
# TS5: refusals before the PIN, each carrying the WRONG PIN file: no token of the store reports count low afterwards
for c in zero:45 two:46 obj:46; do
    ts "ts5${c%%:*}" "$H/${c%%:*}" "$T/pins/wrong.file" "$T/work/t.apk" "$T/tout/t5${c%%:*}.apk"
    ok_eq TS5 "store ${c%%:*} with the wrong PIN file: exit code, refused, no OUT, no token reports count low (own reading)" \
        "$RC $(grep -c '^release-key: refused: ' "$T/io/ts5${c%%:*}.err") $(absent "$T/tout/t5${c%%:*}.apk") $(lows "$H/${c%%:*}")" "1 1 absent 0"
done
ok_eq TS5 "(E1) a refusal after the signing container (store zero): no FAILED line, no touch prompt" \
    "$(grep -c '^release-key: FAILED at step' "$T/io/ts5zero.err") $(touch_lines "$T/io/ts5zero.err")" "0 "
# HOLD (F2): the prompt reaches the terminal BEFORE the token's operation returns. Image HO = the token image whose
# SoftHSM module is a pass-through (compiled here, no network) that holds C_Sign/C_SignFinal number k until the file
# go-k appears in the store (at most 20 s), and logs "go k" or "timeout k"; the selftest creates go-k only after the
# product's stderr shows "(k of 2)". A prompt held back by any buffer between the spy and the terminal ends in "timeout".
mkdir -m 700 "$T/hold"
cat > "$T/hold/hold.c" <<'EOF'
/* selftest only: a PKCS#11 pass-through to SoftHSM (the 2.40 function list: C_Sign 43, C_SignFinal 45) */
#include <dlfcn.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
typedef unsigned long R;
typedef R (*fn)(void);
typedef struct { unsigned char major, minor; } V;
typedef struct { V version; fn f[68]; } L;
static L mine;
static R (*real_sign)(R, unsigned char *, R, unsigned char *, R *);
static R (*real_final)(R, unsigned char *, R *);
static int k = 0;
static void hold(void) {
    char go[64];
    int i, ok = 0;
    FILE *l;
    if (access("/softhsm/hold", F_OK) != 0) return;
    k++;
    snprintf(go, sizeof go, "/softhsm/go-%d", k);
    for (i = 0; i < 1000; i++) {
        struct timespec t = {0, 20000000};
        if (access(go, F_OK) == 0) { ok = 1; break; }
        nanosleep(&t, 0);
    }
    l = fopen("/softhsm/hold.log", "a");
    if (l) { fprintf(l, "%s %d\n", ok ? "go" : "timeout", k); fclose(l); }
}
static R my_sign(R s, unsigned char *d, R n, unsigned char *sig, R *sl) { if (sig) hold(); return real_sign(s, d, n, sig, sl); }
static R my_final(R s, unsigned char *sig, R *sl) { if (sig) hold(); return real_final(s, sig, sl); }
R C_GetFunctionList(L **pp) {
    void *h = dlopen("/usr/lib/x86_64-linux-gnu/softhsm/libsofthsm2-real.so", RTLD_NOW | RTLD_LOCAL);
    R (*g)(L **);
    L *r;
    R rv;
    if (!h) return 5;
    g = (R (*)(L **)) dlsym(h, "C_GetFunctionList");
    if (!g) return 5;
    rv = g(&r);
    if (rv) return rv;
    memcpy(&mine, r, sizeof mine);
    real_sign = (R (*)(R, unsigned char *, R, unsigned char *, R *)) r->f[43];
    real_final = (R (*)(R, unsigned char *, R *)) r->f[45];
    mine.f[43] = (fn) my_sign;
    mine.f[45] = (fn) my_final;
    *pp = &mine;
    return 0;
}
EOF
own_tbox "$T/hold:/h:rw" -- 'gcc -shared -fPIC -O2 -o /h/hold.so /h/hold.c -ldl; cp -L /usr/lib/x86_64-linux-gnu/softhsm/libsofthsm2.so /h/real.so' \
    < /dev/null > /dev/null 2>&1
H1_ID=$(derive "$TOKEN_ID" "$TDF_SHA" "$T/hold/real.so" /usr/lib/x86_64-linux-gnu/softhsm/libsofthsm2-real.so); DERIVED+=("$H1_ID")
HO_ID=$(derive "$H1_ID" "$TDF_SHA" "$T/hold/hold.so" /usr/lib/x86_64-linux-gnu/softhsm/libsofthsm2.so); DERIVED+=("$HO_ID")
pindir "$T/th" "$HO_ID"
cp -a -- "$H/one" "$H/hold"; : > "$H/hold/hold"
mkdir -m 700 "$T/touth"
( rk tsh sign --token --expect "$T/th/dev-t.cert-sha256" --pin-file "$TP" "${SH[@]}" "$H/hold" "$T/work/t.apk" "$T/touth/h.apk"
  echo "$RC" > "$T/hold/rc" ) &
HP=$!
HOLD2=""
for k in 1 2; do
    for ((i = 0; i < 1200; i++)); do grep -qF "($k of 2)" "$T/io/tsh.err" 2>/dev/null && break; sleep 0.05; done
    # HOLD2 (A F-A6): signature 1 is held now (go-1 is not there yet), so the second operation has not started: a
    # second later, stderr holds "(1 of 2)" and not yet "(2 of 2)" (a prompt printed EARLY, e.g. both at the first
    # C_SignInit, would be there)
    if [ "$k" = 1 ]; then
        sleep 1
        HOLD2="$(grep -cF '(1 of 2)' "$T/io/tsh.err" 2>/dev/null) $(grep -cF '(2 of 2)' "$T/io/tsh.err" 2>/dev/null)"
    fi
    : > "$H/hold/go-$k"
done
wait "$HP"; RUNS=$((RUNS + 1))   # the run happened in a subshell
ok_eq HOLD "(F2) a held signing: exit code, the module's log (go k = released only after '(k of 2)' was on stderr), the prompts" \
    "$(cat -- "$T/hold/rc" 2>&1) $(tr '\n' '|' < "$H/hold/hold.log" 2>&1) $(touch_lines "$T/io/tsh.err")" \
    "0 go 1|go 2| TOUCH the token now (1 of 2)|TOUCH the token now (2 of 2)|"
ok_eq HOLD2 "(A F-A6) while signature 1 is held: the lines '(1 of 2)' and '(2 of 2)' on stderr (the second not yet)" "$HOLD2" "1 0"
# F3: a signer that exits at once (image A: apksigner = exit 1) never opens the spy's FIFO: the reader is released,
# the container ends, the host prints the signer's own failure (E2), no prompt
printf '#!/bin/sh\nexit 1\n' > "$T/work/apksigner1"; chmod 755 "$T/work/apksigner1"
A_ID=$(derive "$TOKEN_ID" "$TDF_SHA" "$T/work/apksigner1" "$BT/apksigner"); DERIVED+=("$A_ID")
pindir "$T/ta" "$A_ID"
rk tsa sign --token --expect "$T/ta/dev-t.cert-sha256" --pin-file "$TP" "${SH[@]}" "$H/one" "$T/work/t.apk" "$T/tout/ta.apk"
ok_eq F3 "(F3, E2) the signer exits at once: exit code, its own failure line, no 'token container failed', no prompt, no OUT" \
    "$RC $(grep -cx 'release-key: signing failed (apksigner exit 1)' "$T/io/tsa.err") $(grep -c 'token container failed' "$T/io/tsa.err") $(touch_lines "$T/io/tsa.err")$(absent "$T/tout/ta.apk")" \
    "1 1 0 absent"
# TSK (A F-A7): the PKCS#11 names on the failure line never come from a pkcs11-spy hex-dump line, where the spy's
# fallback to stderr (it could not open the FIFO) would put the dump of C_Login and the PIN. Image AK: an apksigner
# that writes such a dump (the form recorded from the spy: "    00000000  <hex>  <ascii>") with a canary of the form
# CKR_… in place of the PIN, then an error name of its own, and exits 1
printf '%s\n' '#!/bin/sh' \
    "printf '78: C_Login\n[in] pPin[ulPinLen] 00007d7e7463c820 / 10\n    00000000  43 4B 52 5F 43 41 4E 41 52 59                    CKR_CANARY      \njava.security.ProviderException: CKR_DEVICE_ERROR\n' >&2" \
    'exit 1' > "$T/work/apksignerk"
chmod 755 "$T/work/apksignerk"
AK_ID=$(derive "$TOKEN_ID" "$TDF_SHA" "$T/work/apksignerk" "$BT/apksigner"); DERIVED+=("$AK_ID")
pindir "$T/tak" "$AK_ID"
rk tsk sign --token --expect "$T/tak/dev-t.cert-sha256" --pin-file "$TP" "${SH[@]}" "$H/one" "$T/work/t.apk" "$T/tout/tk.apk"
ok_eq TSK "(A F-A7) a spy dump line in the signer's output: exit code, the failure line with the signer's own name only, the canary nowhere in the run's output" \
    "$RC $(grep -cx 'release-key: signing failed (apksigner exit 1) CKR_DEVICE_ERROR' "$T/io/tsk.err") $(cat -- "$T/io/tsk.out" "$T/io/tsk.err" | grep -c CANARY)" \
    "1 1 0"
# TS11 (A-I1, B-F2): sign --token on a token reporting the final try or a locked PIN (fake pkcs11-tool of F; SoftHSM
# itself never does), carrying the WRONG PIN file: stopped before the PIN — the line, no OUT, no count low (own reading)
for c in "name final user PIN try:fs1" "name user PIN locked:fs2" "bit 40000:fs3"; do
    cp -a -- "$H/one" "$H/${c#*:}"; printf '%s\n' "${c%:*}" > "$H/${c#*:}/fake-flags"
    rk "ts11${c#*:}" sign --token --expect "$T/tf/dev-t.cert-sha256" --pin-file "$T/pins/wrong.file" "${SH[@]}" "$H/${c#*:}" \
        "$T/work/t.apk" "$T/tout/t11${c#*:}.apk"
    ok_eq TS11 "flag '${c%:*}' (fake pkcs11-tool), the wrong PIN file: exit code, the line, no OUT, no count low (own reading)" \
        "$RC $(grep -cx 'release-key: refused: the token reports the final PIN try or a locked PIN; the PIN is not presented (README "The token", a locked token)' "$T/io/ts11${c#*:}.err") $(absent "$T/tout/t11${c#*:}.apk") $(lows "$H/${c#*:}")" \
        "1 1 absent 0"
done
# TS12 (B-F3): a token whose module reports no PIN flags (fake pkcs11-tool of F strips "user PIN count low" from every
# listing): a wrong PIN is still exit 3, told by apksigner's CKR_PIN_INCORRECT alone. Witness first: token-check
# through the same fake on store L (count low by the own reading, T0) prints no warning
cp -a -- "$H/L" "$H/Lstrip"; printf 'strip user PIN count low\n' > "$H/Lstrip/fake-flags"
rk ts12w token-check --expect "$T/tf/dev-t.cert-sha256" "${SH[@]}" "$H/Lstrip"
ok_eq TS12 "the strip fake hides count low: token-check of store L through it: exit code, warnings" \
    "$RC $(grep -c WARNING "$T/io/ts12w.err")" "0 0"
cp -a -- "$H/one" "$H/kstrip"; printf 'strip user PIN count low\n' > "$H/kstrip/fake-flags"
rk ts12 sign --token --expect "$T/tf/dev-t.cert-sha256" --pin-file "$T/pins/wrong.file" "${SH[@]}" "$H/kstrip" "$T/work/t.apk" "$T/tout/t12.apk"
ok_eq TS12 "wrong PIN, no PIN flag reported (APK): exit code 3, the line, no OUT, the token refused a login (own reading: count low)" \
    "$RC $(grep -c "^release-key: the token refused the PIN in $T/pins/wrong.file: one try used, not retried" "$T/io/ts12.err") $(absent "$T/tout/t12.apk") $(lows "$H/kstrip")" \
    "3 1 absent 1"
# TS13 (B-F4, R3): sign --token refuses a pinned image of another Dockerfile.token, before any container
R0=$(shim_runs)
for c in tgx:ts13x tb:ts13b; do
    rk "${c#*:}" sign --token --expect "$T/${c%%:*}/dev-t.cert-sha256" --pin-file "$TP" "${SH[@]}" "$H/one" "$T/work/t.apk" "$T/tout/${c#*:}.apk"
    ok_eq TS13 "(R3) sign --token, pinned image of another Dockerfile.token (${c%%:*}): exit code, the line, no OUT" \
        "$RC $(grep -c "^release-key: refused: the pinned image .* is not a token image of this Dockerfile.token: build one (make token-image) and pin it" "$T/io/${c#*:}.err") $(absent "$T/tout/${c#*:}.apk")" \
        "1 1 absent"
done
ok_eq TS13 "no container was started by the two refused signings" "$(( $(shim_runs) - R0 ))" 0
# TS14 (B-F5, MB6, MB7): the PC/SC probe of a token signing (ykcs11) runs without fd 3 and with stdin on /dev/null:
# image P's stand-in reports both as the probe's result, which the product prints and then refuses as a PC/SC error;
# the pcscd directory is an empty one of the selftest's own (no socket is ever reached)
mkdir -p "$T/pfd/pcscd"
rk ts14 sign --token --expect "$T/tp/dev-t.cert-sha256" --pin-file "$TP" --pcscd-dir "$T/pfd/pcscd" "$T/work/t.apk" "$T/tout/t14.apk"
ok_eq TS14 "the probe of a token signing: exit code, its fd 3 and stdin (stand-in's result), no OUT" \
    "$RC $(sed -n 's/^PC\/SC client: native 4:5 (EstablishContext \(.*\))$/\1/p' "$T/io/ts14.out") $(absent "$T/tout/t14.apk")" \
    "1 fd3closed-stdinnull absent"
# E7: a malformed PIN file is refused on the host, before any container (no try burnt)
{ head -c -1 -- "$T/pins/right.pin"; printf '\r\n'; } > "$T/pins/cr.file"
{ head -c -1 -- "$T/pins/right.pin"; printf 'x\n'; } > "$T/pins/nine.file"
cat -- "$T/pins/right.pin" "$T/pins/right.pin" > "$T/pins/two.file"
printf '123456\n' > "$T/work/factory.file"; chmod 600 "$T/work/factory.file"
tsr
for c in cr nine two; do
    ts "ts6$c" "$H/m" "$T/pins/$c.file" "$T/work/t.apk" "$T/tout/t6$c.apk"
    ok_eq TS6 "(E7) PIN file '$c': exit code, the line" \
        "$RC $(grep -cx "release-key: refused: token PIN file $T/pins/$c.file must hold one line of 6 to 8 printable ASCII characters (make token-pin-file)" "$T/io/ts6$c.err")" "1 1"
done
ts ts6f "$H/m" "$T/work/factory.file" "$T/work/t.apk" "$T/tout/t6f.apk"
ok_eq TS6 "(E7) the factory PIN in the file: exit code, the line" \
    "$RC $(grep -cx "release-key: refused: token PIN file $T/work/factory.file holds the factory PIN; change the PIN on the token first (README \"The token\")" "$T/io/ts6f.err")" "1 1"
ok_eq TS6 "(E7) no container for the four, the store untouched (no count low)" "$(( $(shim_runs) - R0 )) $(lows "$H/m")" "0 0"
# (A-P1, B-F1) the file is the PIN and at most one final newline: two lines whose last has no newline, a NUL (GNU grep
# splits a binary file there), a second empty line — each refused on the host, no container, its store untouched.
# 'short' holds 7 characters of the PIN only, so it lies outside $T/pins (C4e: every file there holds a whole PIN)
{ printf '\n'; head -c -1 -- "$T/pins/right.pin"; } > "$T/pins/lead.file"
{ printf 'x\n'; head -c 7 -- "$T/pins/right.pin"; } > "$T/work/short.file"
{ printf 'x\n'; head -c -1 -- "$T/pins/right.pin"; } > "$T/pins/x8.file"
{ head -c -1 -- "$T/pins/right.pin"; printf '\0'; } > "$T/pins/nul.file"
{ cat -- "$T/pins/right.pin"; printf '\n'; } > "$T/pins/blank.file"
FORMS=("$T/pins/lead.file" "$T/work/short.file" "$T/pins/x8.file" "$T/pins/nul.file" "$T/pins/blank.file")
ok_eq TS6 "(E7) the forms as written: bytes, newlines, mode (lead short x8 nul blank)" \
    "$(for f in "${FORMS[@]}"; do printf '%s:%s:%s ' "$(wc -c < "$f")" "$(wc -l < "$f")" "$(stat -c %a -- "$f")"; done)" \
    "9:1:600 9:1:600 10:1:600 9:0:600 10:2:600 "
for f in "${FORMS[@]}"; do
    c=$(basename -- "$f" .file)
    cp -a -- "$H/one" "$H/pf$c"; R0=$(shim_runs)
    ts "ts6$c" "$H/pf$c" "$f" "$T/work/t.apk" "$T/tout/t6$c.apk"
    ok_eq TS6 "(E7) PIN file '$c': exit code, the line, no container, no count low (own reading)" \
        "$RC $(grep -cx "release-key: refused: token PIN file $f must hold one line of 6 to 8 printable ASCII characters (make token-pin-file)" "$T/io/ts6$c.err") $(( $(shim_runs) - R0 )) $(lows "$H/pf$c")" \
        "1 1 0 0"
done
head -c -1 -- "$T/pins/right.pin" > "$T/pins/nonl.file"
ts ts6n "$H/n" "$T/pins/nonl.file" "$T/work/t.apk" "$T/tout/t6n.apk"
ok_eq TS6 "(E7) a PIN file without a final newline signs: exit code, signer digest (own apksigner)" \
    "$RC $(apk_digest "$(apk_view "$T/tout/t6n.apk")")" "0 $DT"
# the PIN file's guards (D2): 0644, a symlink, Syncthing, empty
cp -- "$TP" "$T/pins/open.file"; chmod 644 "$T/pins/open.file"
ln -s -- "$TP" "$T/work/link.token-pin"
cp -p -- "$TP" "$T/sync/dev-t.token-pin"
: > "$T/work/empty.file"
tsr
ts ts7a "$H/m" "$T/pins/open.file" "$T/work/t.apk" "$T/tout/t7.apk"
ok_eq TS7 "a 0644 PIN file: exit code, the line" \
    "$RC $(grep -cx "release-key: refused: token PIN file $T/pins/open.file must be mode 0600 or 0400 and owned by uid $(id -u)" "$T/io/ts7a.err")" "1 1"
ts ts7b "$H/m" "$T/work/link.token-pin" "$T/work/t.apk" "$T/tout/t7b.apk"
ok_eq TS7 "a symlink to the PIN file is resolved, then its target checked (sign's rule for a password file): exit code, OUT" \
    "$RC $(absent "$T/tout/t7b.apk")" "0 present"
ts ts7c "$H/m" "$T/sync/dev-t.token-pin" "$T/work/t.apk" "$T/tout/t7c.apk"
ok_eq TS7 "a PIN file in a Syncthing folder: exit code, the line" \
    "$RC $(grep -cx "release-key: refused: $T/sync/dev-t.token-pin is inside a Syncthing folder ($T/sync)" "$T/io/ts7c.err")" "1 1"
ts ts7d "$H/m" "$T/work/empty.file" "$T/work/t.apk" "$T/tout/t7d.apk"
ok_eq TS7 "an empty PIN file: exit code, the line" \
    "$RC $(grep -cx "release-key: refused: token PIN file $T/work/empty.file is empty" "$T/io/ts7d.err")" "1 1"
# option conflicts and module choice (E17)
n=0
for c in "--keystore $KD/dev-t.p12" "--name dev-t" "--password-file $KD/dev-t.password" "--password-tty"; do
    n=$((n + 1))
    # shellcheck disable=SC2086
    rk "ts8$n" sign --token $c --expect "$KD/dev-t.cert-sha256" --pin-file "$TP" "${SH[@]}" "$H/m" "$T/work/t.apk" "$T/tout/t8.apk"
    ok_eq TS8 "--token with ${c%% *}: exit code, the line" "$RC $(grep -cx "release-key: refused: ${c%% *} is not used with --token" "$T/io/ts8$n.err")" "1 1"
done
rk ts8m sign --token --module pkcs11 --expect "$KD/dev-t.cert-sha256" --pin-file "$TP" "$T/work/t.apk" "$T/tout/t8.apk"
ok_eq TS8 "--module other: exit code, the line" "$RC $(grep -cx 'release-key: refused: --module must be ykcs11 or softhsm' "$T/io/ts8m.err")" "1 1"
rk ts8s sign --token --module softhsm --expect "$KD/dev-t.cert-sha256" --pin-file "$TP" "$T/work/t.apk" "$T/tout/t8.apk"
ok_eq TS8 "--module softhsm without --softhsm-dir: exit code, the line" \
    "$RC $(grep -cx 'release-key: refused: --module softhsm needs --softhsm-dir DIR' "$T/io/ts8s.err")" "1 1"
rk ts8y sign --token --softhsm-dir "$H/m" --expect "$KD/dev-t.cert-sha256" --pin-file "$TP" "$T/work/t.apk" "$T/tout/t8.apk"
ok_eq TS8 "--softhsm-dir with ykcs11: exit code, the line" \
    "$RC $(grep -cx 'release-key: refused: --softhsm-dir is for --module softhsm' "$T/io/ts8y.err")" "1 1"
# E11/R2: what may be mounted at /run/pcscd and /softhsm
mkdir -m 700 "$T/pl" "$T/home/x" "$T/home/x/pcscd" "$T/pa" "$T/pa/pcscd" "$T/pa/pcscd/home"
ln -s / "$T/pl/pcscd"
mkdir -m 770 "$H/gw"; mkdir -p "$T/sync/hsm"
tcy() { rk "$1" token-check --expect "$KD/dev-t.cert-sha256" "${@:2}"; }
tcy tr1 --pcscd-dir "$T/pl/pcscd"
ok_eq TR "(R2) --pcscd-dir a link to /: exit code, the line" \
    "$RC $(grep -cx "release-key: refused: --pcscd-dir must be the PC/SC daemon's directory named pcscd (e.g. /run/pcscd): /" "$T/io/tr1.err")" "1 1"
tcy tr2 --pcscd-dir /run
ok_eq TR "(R2) --pcscd-dir /run (it holds docker.sock): exit code, the line" \
    "$RC $(grep -cx "release-key: refused: --pcscd-dir must be the PC/SC daemon's directory named pcscd (e.g. /run/pcscd): /run" "$T/io/tr2.err")" "1 1"
tcy tr3 --pcscd-dir "$T/home/x/pcscd"
ok_eq TR "(R2) a pcscd directory inside HOME: exit code, the line" \
    "$RC $(grep -cx "release-key: refused: --pcscd-dir $T/home/x/pcscd is inside HOME" "$T/io/tr3.err")" "1 1"
RK_ENV=("HOME=$T/pa/pcscd/home")
tcy tr4 --pcscd-dir "$T/pa/pcscd"
ok_eq TR "(R2) a pcscd directory that contains HOME: exit code, the line" \
    "$RC $(grep -cx "release-key: refused: --pcscd-dir $T/pa/pcscd contains HOME" "$T/io/tr4.err")" "1 1"
tcy tr5 "${SH[@]}" "$H/gw"
ok_eq TR "--softhsm-dir writable by group: exit code, the line" \
    "$RC $(grep -cx "release-key: refused: $H/gw is writable by group or others" "$T/io/tr5.err")" "1 1"
tcy tr6 "${SH[@]}" "$T/sync/hsm"
ok_eq TR "--softhsm-dir inside a Syncthing folder: exit code, the line" \
    "$RC $(grep -cx "release-key: refused: $T/sync/hsm is inside a Syncthing folder ($T/sync)" "$T/io/tr6.err")" "1 1"
ok_eq TR "no container was started by the refusals of TS7 (but its symlink run), TS8 and TR" \
    "$(( $(tsign_runs) - RT0 ))" 1
# (B-F8, A-P8) the SoftHSM store is mounted read-write next to the PIN: never the traced runs' HOME ($T/home), a
# directory inside it (through a link), one that contains it ($T), or a store holding a socket — each refused by
# sign --token before any container
mkdir -m 700 "$T/home/hsm"; ln -s -- "$T/home/hsm" "$T/work/hsm-link"
cp -a -- "$H/one" "$H/sock"; python3 -I -c 'import socket, sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])' "$H/sock/s"
for c in "$T/home:$T/home:is inside HOME:tr7" "$T/work/hsm-link:$T/home/hsm:is inside HOME:tr8" "$T:$T:contains HOME:tr9" \
    "$H/sock:$H/sock:holds a socket; a SoftHSM store holds files only:tr10"; do
    IFS=: read -r arg real why id <<<"$c"
    R0=$(shim_runs)
    rk "$id" sign --token --expect "$KD/dev-t.cert-sha256" --pin-file "$TP" "${SH[@]}" "$arg" "$T/work/t.apk" "$T/tout/$id.apk"
    ok_eq TR "--softhsm-dir that $why ($id): exit code, the line, no container, no OUT" \
        "$RC $(grep -cxF "release-key: refused: --softhsm-dir $real $why" "$T/io/$id.err") $(( $(shim_runs) - R0 )) $(absent "$T/tout/$id.apk")" \
        "1 1 0 absent"
done
ok_eq TR "the store with a socket is a store otherwise: own reading lists its token, the socket is a socket" \
    "$(tflags "$H/sock" | grep -c .) $([ -S "$H/sock/s" ] && echo socket || echo none)" "1 socket"
# E5: two tokens with different keys; the key of the token listed SECOND (own pkcs11-tool) signs, and only that token
# sees the PIN (a wrong PIN marks it alone)
S_ORDER=$(tflags "$H/S" | cut -d'|' -f1 | tr '\n' ' ')
S2=$(cut -d' ' -f2 <<<"$S_ORDER")
case "$S2" in sa) S2K=dev-t; S2D=$DT ;; sb) S2K=dev-u; S2D=$DU ;; *) S2K=none; S2D=none ;; esac
ok_eq T5 "store S: two tokens listed (order printed: $S_ORDER)" "$(wc -w <<<"$S_ORDER")" 2
cp -a -- "$H/S" "$H/Sw"
rk t5a sign --token --expect "$KD/$S2K.cert-sha256" --pin-file "$TP" "${SH[@]}" "$H/S" "$T/work/t.apk" "$T/tout/t5a.apk"
ok_eq T5 "(E5) the second token's key: exit code, signer digest (own apksigner)" \
    "$RC $(apk_digest "$(apk_view "$T/tout/t5a.apk")")" "0 $S2D"
rk t5b sign --token --expect "$KD/$S2K.cert-sha256" --pin-file "$T/pins/wrong.file" "${SH[@]}" "$H/Sw" "$T/work/t.apk" "$T/tout/t5b.apk"
ok_eq T5 "(E5) a wrong PIN: exit code 3; count low on the second token only (own reading: first|second)" \
    "$RC $(tflags "$H/Sw" | grep -c 'user PIN count low' ) $(tflags "$H/Sw" | sed -n 2p | grep -c 'user PIN count low')" "3 1 1"
# C24f/C24g (E4): only a local docker daemon may receive the PIN; the token commands refuse a tcp endpoint first
tsr
RK_ENV=(DOCKER_HOST=tcp://127.0.0.1:1)
ts c24f "$H/one" "$TP" "$T/work/t.apk" "$T/tout/c24f.apk"
ok_eq C24f "sign --token with DOCKER_HOST=tcp://…: exit code, the line, no OUT" \
    "$RC $(grep -cx 'release-key: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1' "$T/io/c24f.err") $(absent "$T/tout/c24f.apk")" "1 1 absent"
RK_ENV=("DOCKER_CONFIG=$T/dockercfg" DOCKER_CONTEXT=rk-tcp)
tc c24g "$H/one"
ok_eq C24g "token-check with a tcp docker context: exit code, the line" \
    "$RC $(grep -cx 'release-key: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1' "$T/io/c24g.err")" "1 1"
RK_ENV=("DOCKER_CONFIG=$T/dockercfg" DOCKER_CONTEXT=rk-tcp)
rk c24h token-image --expect "$KD/dev-t.cert-sha256"
ok_eq C24g "token-image with a tcp docker context: exit code, the line" \
    "$RC $(grep -cx 'release-key: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1' "$T/io/c24h.err")" "1 1"
ok_eq C24g "no docker run by the three" "$(( $(shim_runs) - R0 ))" 0
mk ts9 -n token-sign KEY_DIR="$T/k0" IN=/abs/in.apk OUT=/abs/out.apk
ok_eq TS9 "make -n token-sign: the line" \
    "$(grep -cxF 'bash release-key.sh sign --token --expect "$KEY_DIR/$KEY_NAME.cert-sha256" --pin-file "$KEY_DIR/$KEY_NAME.token-pin" "$IN" "$OUT"' "$T/io/ts9.out")" 1
mk ts9r token-sign KEY_DIR="$T/k0" IN=rel.apk OUT=/abs/out.apk
ok_eq TS9 "make token-sign with a relative IN: make's exit code, the line" \
    "$RC $(grep -cx 'release keys: IN must be an absolute path' "$T/io/ts9r.err")" "2 1"

# ---------- TQ: ykcs11 against the selftest's fake pcscd (acceptance 6, T1, E8, E10) ----------
cat > "$T/fakepcscd.py" <<'EOF'
import socket, struct, sys
# selftest only: a fake pcscd answering the pcsc-lite client's version handshake (see the modes); logs "conn M:m"
path, mode, log = sys.argv[1], sys.argv[2], sys.argv[3]
OK, DENIED, STOPPED = 0, 0x8010006a, 0x8010001e
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.bind(path); s.listen(16)
lg = open(log, 'a', buffering=1); open(path + '.ready', 'w').close(); held = []
def recv(c, n):
    b = b''
    while len(b) < n:
        x = c.recv(n - len(b))
        if not x: return None
        b += x
    return b
while True:
    c, _ = s.accept()
    hdr = recv(c, 8)
    if hdr is None: c.close(); continue
    size, cmd = struct.unpack('<II', hdr); body = recv(c, size) or b''
    if cmd != 0x11 or len(body) < 12: c.close(); continue
    major, minor, _ = struct.unpack('<iiI', body[:12]); lg.write('conn %d:%d\n' % (major, minor))
    if mode == 'silent': held.append(c); continue
    v45 = (major, minor) == (4, 5)
    rv = {'denied': DENIED, 'stopped': STOPPED, 'fb': STOPPED if v45 else DENIED, 'fb44': STOPPED if v45 else OK}.get(mode, OK if v45 else STOPPED)
    c.sendall(struct.pack('<iiI', major, minor, rv))
    if rv != OK: c.close(); continue
    while True:
        hdr = recv(c, 8)
        if hdr is None: break
        size, cmd = struct.unpack('<II', hdr); body = recv(c, size) if size else b''
        if cmd == 0x01 and body and len(body) >= 12: c.sendall(struct.pack('<III', struct.unpack('<I', body[:4])[0], 0x1234, OK))
        elif cmd == 0x02 and body and len(body) >= 8: c.sendall(struct.pack('<II', struct.unpack('<I', body[:4])[0], OK))
        elif mode == 'v45s': held.append(c); break
        else: break
    if c not in held: c.close()
EOF
fakepc() {   # fakepc NAME MODE: $T/pq/NAME/pcscd with a fake pcscd of MODE running (log $T/pq/NAME.log)
    mkdir -p "$T/pq/$1/pcscd"
    python3 -I "$T/fakepcscd.py" "$T/pq/$1/pcscd/pcscd.comm" "$2" "$T/pq/$1.log" > /dev/null 2>&1 &
    FAKE_PIDS+=($!)
    local i
    for ((i = 0; i < 100; i++)); do [ -e "$T/pq/$1/pcscd/pcscd.comm.ready" ] && break; sleep 0.05; done
}
mkdir -p "$T/pq/none/pcscd"
for m in denied stopped fb v45 silent v45s fb44; do fakepc "$m" "$m"; done
fakepc yk v45   # the pcscd of the fake ykman runs (TY, TK): the PC/SC probe passes, the fake ykman never uses it
tq() { rk "$1" token-check --expect "$KD/dev-t.cert-sha256" --pcscd-dir "$T/pq/$2/pcscd"; }
tq tq1 none
ok_eq TQ1 "no socket: exit code, the line, the client line" \
    "$RC $(grep -cx "release-key: refused: no PC/SC daemon answers in $T/pq/none/pcscd (no socket): install and start pcscd (README \"The token\")" "$T/io/tq1.err") $(grep -cx 'PC/SC client: native 4:5 (EstablishContext 8010001d)' "$T/io/tq1.out")" "1 1 1"
tq tq2 denied
ok_eq TQ2 "polkit-like refusal: exit code, the line, the client" \
    "$RC $(grep -cx 'release-key: refused: pcscd refused this process (polkit, 0x8010006a): install the polkit rule (README "The token")' "$T/io/tq2.err") $(grep -cx 'PC/SC client: native 4:5 (EstablishContext 8010006a)' "$T/io/tq2.out")" "1 1 1"
tq tq3 stopped
ok_eq TQ3 "both protocols refused: exit code, the line, the client, the fake saw 4:5 then 4:4" \
    "$RC $(grep -cx 'release-key: refused: pcscd refused both PC/SC protocols of the image (0x8010001e) (README "The token")' "$T/io/tq3.err") $(grep -cx 'PC/SC client: delegate 4:4 (EstablishContext 8010001e)' "$T/io/tq3.out") $(tr '\n' ' ' < "$T/pq/stopped.log")" \
    "1 1 1 conn 4:5 conn 4:4 "
tq tq4 fb
ok_eq TQ4 "(T1) 4:5 refused, the 4:4 client tried: exit code, the polkit line, the client" \
    "$RC $(grep -c '^release-key: refused: pcscd refused this process (polkit' "$T/io/tq4.err") $(grep -cx 'PC/SC client: delegate 4:4 (EstablishContext 8010006a)' "$T/io/tq4.out")" "1 1 1"
tq tq5 v45
ok_eq TQ5 "(E10) native client works: exit code, the module line, the client, the fake saw no 4:4 connection" \
    "$RC $(grep -cx 'release-key: refused: the PKCS#11 module could not list the tokens' "$T/io/tq5.err") $(grep -cx 'PC/SC client: native 4:5 (EstablishContext 00000000)' "$T/io/tq5.out") $(grep -c 'conn 4:4' "$T/pq/v45.log") $([ "$(grep -c 'conn 4:5' "$T/pq/v45.log")" -ge 2 ] && echo several-4:5)" \
    "1 1 1 0 several-4:5"
tq tq6 silent
ok_eq TQ6 "(E8) a silent socket: exit code, the line" \
    "$RC $(grep -cx 'release-key: refused: the PC/SC daemon or the token did not answer within 30 s (README "The token")' "$T/io/tq6.err")" "1 1"
tq tq7 v45s
ok_eq TQ7 "(E8) the probe passes, pkcs11-tool gets no answer: exit code, the line, the client" \
    "$RC $(grep -cx 'release-key: refused: the PC/SC daemon or the token did not answer within 30 s (README "The token")' "$T/io/tq7.err") $(grep -cx 'PC/SC client: native 4:5 (EstablishContext 00000000)' "$T/io/tq7.out")" "1 1 1"
rk tq8 sign --token --expect "$KD/dev-t.cert-sha256" --pin-file "$TP" --pcscd-dir "$T/pq/denied/pcscd" "$T/work/t.apk" "$T/tout/q8.apk"
ok_eq TQ8 "sign --token, pcscd refuses: exit code, the polkit line, the touch line, no OUT, no staging" \
    "$RC $(grep -c '^release-key: refused: pcscd refused this process (polkit' "$T/io/tq8.err") $(grep -cx 'touch the token when it flashes' "$T/io/tq8.out") $(absent "$T/tout/q8.apk") $(leftovers "$T/tout" '.sign.*')" \
    "1 1 1 absent 0"

# ---------- TI: token-image (D3', R1, R3, E3, E14); the build itself is replaced by the recorded result ----------
# a docker wrapper first in PATH: every call goes to the logging shim (the real daemon), except `build`, which logs its
# argv and writes the ID of the present token image into --iidfile (mode ok: the product then checks the real image) or
# fails (fail), names an absent image (absent) or the key image (layers); mode moved makes the temporary tag resolve
# elsewhere. No build ever runs: the selftest uses no network.
mkdir -p "$T/tib"
{
    echo '#!/bin/bash'
    printf 'D=%q TOKEN=%q KEYID=%q SHIM=%q\n' "$T/tib" "$TOKEN_ID" "$KEY_ID" "$T/bin/docker"
    printf '%s\n' 'MODE=$(cat "$D/mode")' \
        'if [ "$1" = build ]; then' \
        '    printf "%s\x1f" "$@" >> "$D/log"; printf "\n" >> "$D/log"' \
        '    iid=""; prev=""; for a in "$@"; do [ "$prev" != --iidfile ] || iid=$a; prev=$a; done' \
        '    case "$MODE" in' \
        '        fail) echo "fake build failed" >&2; exit 1 ;;' \
        '        absent) printf "sha256:%s" "$(printf "e%.0s" {1..64})" > "$iid" ;;' \
        '        layers) printf "%s" "$KEYID" > "$iid" ;;' \
        '        *) printf "%s" "$TOKEN" > "$iid" ;;' \
        '    esac' \
        '    exit 0' \
        'fi' \
        'if [ "$MODE" = moved ] && [ "$1" = image ] && [ "$2" = inspect ] && [[ "${@: -1}" == localhost/* ]]; then echo "$KEYID"; exit 0; fi' \
        'exec "$SHIM" "$@"'
} > "$T/tib/docker"
chmod 700 "$T/tib/docker"
ti() { echo "$2" > "$T/tib/mode"; : > "$T/tib/log"; RK_ENV=("PATH=$T/tib:$T/bin:/usr/local/bin:/usr/bin:/bin"); rk "$1" token-image --expect "$3"; }
loc_tags() { "$REAL_DOCKER" image ls --format '{{.Repository}}:{{.Tag}}' | grep -c '^localhost/platurum-release-token-base:'; }
pindir "$T/ti" "$PIN_ID"
ti ti1 ok "$T/ti/dev-t.cert-sha256"
TB=$(tr $'\x1f' '\n' < "$T/tib/log")
ok_eq TI1 "token-image (build replaced by the recorded result): exit code, the lines" \
    "$RC $(grep -cx "token image: $TOKEN_ID (tag $TOKEN_REPO:${TOKEN_ID#sha256:})" "$T/io/ti1.out") $(grep -cx "built from: $PIN_ID; Dockerfile.token sha256 $TDF_SHA" "$T/io/ti1.out") $(grep -c '^package: ykcs11'$'\t''2.7.1-1$' "$T/io/ti1.out")" \
    "0 1 1 1"
ok_eq TI1 "(A F-A8) the pin hint: make -C contrib/platurum/release (runnable from the top of the clone, as README), the key's name, the ID twice" \
    "$(grep -cxF "review Dockerfile.token, then pin it for the key: make -C contrib/platurum/release pin KEY_NAME=dev-t SIGN_IMAGE=$TOKEN_ID REVIEWED_ID=$TOKEN_ID" "$T/io/ti1.out")" 1
ok_eq TI1 "(R1, E14) the build's argv: plain progress, an iidfile, the three build arguments, this Dockerfile.token, no -q, no --pull" \
    "$(grep -cx -e build -e --progress=plain -e --iidfile -e "BASE=$TOKEN_BASE_PREFIX${PIN_ID#sha256:}" -e "BASE_ID=$PIN_ID" -e "DOCKERFILE_SHA=$TDF_SHA" -e --file -e "$SELF_DIR/Dockerfile.token" <<<"$TB") $(grep -cx -e -q -e --quiet -e --pull <<<"$TB") $(grep -c . <<<"$TB")" \
    "8 0 13"
ok_eq TI1 "(E3) the temporary localhost/ tag: made through the shim, gone after the run (own docker image ls)" \
    "$(grep -c $'\x1ftag\x1f'"$PIN_ID"$'\x1f'"$TOKEN_BASE_PREFIX${PIN_ID#sha256:}"$'\x1f' "$SHIM_LOG") $(loc_tags)" "1 0"
pindir "$T/ti2" "$TOKEN_ID"
ti ti2 ok "$T/ti2/dev-t.cert-sha256"
ok_eq TI2 "a pinned token image is rebuilt from its base: exit code, BASE_ID of the build" \
    "$RC $(tr $'\x1f' '\n' < "$T/tib/log" | grep -cx "BASE_ID=$PIN_ID")" "0 1"
ti ti3 fail "$T/ti/dev-t.cert-sha256"
ok_eq TI3 "(E3) the build fails after the temporary tag: exit code, the line, no localhost/ tag left (own reading)" \
    "$RC $(grep -cx 'release-key: the token image build failed' "$T/io/ti3.err") $(loc_tags)" "1 1 0"
ti ti4 absent "$T/ti/dev-t.cert-sha256"
ok_eq TI4 "(N5) the result is not in the store: exit code, the line, no localhost/ tag" \
    "$RC $(grep -c '^release-key: refused: the built image sha256:e* is not in the local image store' "$T/io/ti4.err") $(loc_tags)" "1 1 0"
ti ti5 layers "$T/ti/dev-t.cert-sha256"
ok_eq TI5 "the result does not start with the base's layers: exit code, the line" \
    "$RC $(grep -cx "release-key: refused: the layers of $KEY_ID do not start with those of $PIN_ID" "$T/io/ti5.err")" "1 1"
ti ti6 moved "$T/ti/dev-t.cert-sha256"
ok_eq TI6 "(E14) the temporary tag resolves elsewhere: exit code, the line, no build, no localhost/ tag" \
    "$RC $(grep -cx "release-key: refused: $TOKEN_BASE_PREFIX${PIN_ID#sha256:} does not resolve to $PIN_ID" "$T/io/ti6.err") $(grep -c . "$T/tib/log") $(loc_tags)" "1 1 0 0"
mkdir -m 700 "$T/rkd"; cp -- "$RK" "$T/rkd/release-key.sh"
{ echo '# syntax=docker/dockerfile:1'; cat -- "$SELF_DIR/Dockerfile.token"; } > "$T/rkd/Dockerfile.token"
RK_SAVE=$RK; RK="$T/rkd/release-key.sh"
ti ti7 ok "$T/ti/dev-t.cert-sha256"
RK=$RK_SAVE
ok_eq TI7 "(E14) a parser directive in Dockerfile.token: exit code, the line, no build" \
    "$RC $(grep -cx "release-key: refused: $T/rkd/Dockerfile.token starts with a parser directive" "$T/io/ti7.err") $(grep -c . "$T/tib/log")" "1 1 0"
mkdir -m 700 "$T/ti8"; cp -- "$KD/dev-t.cert-sha256" "$T/ti8/"
ti ti8 ok "$T/ti8/dev-t.cert-sha256"
ok_eq TI8 "no pin: exit code, the pin line, no build" \
    "$RC $(grep -c "^release-key: refused: image pin $T/ti8/dev-t.image-id is not a regular file" "$T/io/ti8.err") $(grep -c . "$T/tib/log")" "1 1 0"

# ---------- TY: token-import, ykman in the token image (BR-237 D2, BR-236 D4); a fake ykman in a derived image ----------
# Image Y = the token image with /usr/local/bin/ykman replaced by a fake (bash). Its scenario lies in the fake pcscd's
# directory ($T/pq/yk/pcscd/fake-yk, mounted read-only with it; a file NAME.tty is read instead of NAME by the
# container that has a terminal, i.e. the import's second container); its state lives in the container's /tmp. It
# writes its argv and the sha256 of what it read to the container's stderr (PID 1's fd 2): the probe's to the shim's
# stderr copy, the terminal container's to the transcript. It reads secrets with echo off and never prints them.
cat > "$T/work/ykman-fake" <<'EOF'
#!/bin/bash
D=/run/pcscd/fake-yk; S=/tmp/fyk
mkdir -p "$S"
log() { { printf 'FAKEYK'; printf ' %s' "$@"; printf '\n'; } > /proc/1/fd/2; }
interactive() { case "$(readlink /proc/1/fd/0)" in /dev/pts/*) return 0 ;; esac; return 1; }
sc() { if interactive && [ -e "$D/$1.tty" ]; then cat "$D/$1.tty"; elif [ -e "$D/$1" ]; then cat "$D/$1"; else printf '%s' "${2:-}"; fi; }
ask() {
    local v=""
    stty -echo < /dev/tty; printf '%s' "$1" > /dev/tty; IFS= read -r v < /dev/tty || true; stty echo < /dev/tty; printf '\n' > /dev/tty
    log read "$2" "$(printf '%s' "$v" | sha256sum | cut -c1-64)"; v=""
}
unread() { [ -e "$S/failed" ] && [ "$(sc afterfail)" = unreadable ]; }
keyst() { if unread; then echo unreadable; elif [ -e "$S/keydel" ]; then echo absent; elif [ -e "$S/key" ]; then echo present; else sc key absent; fi; }
certst() { if unread; then echo unreadable; elif [ -e "$S/certdel" ]; then echo absent; elif [ -e "$S/cert.der" ]; then echo present; else sc cert absent; fi; }
certder() { if [ -e "$S/cert.der" ]; then cat "$S/cert.der"; else cat "$D/cert.der"; fi; }
nf() { if [ "$1" = absent ]; then echo "$2" >&2; else echo "ERROR: Failed to connect to YubiKey." >&2; fi; exit 1; }
log "$@"
case "$*" in
    --version) echo "YubiKey Manager (ykman) version: $(sc version 5.6.1)" ;;
    "list --serials") log net $(sed -n 's/^ *\([^:|]*\):.*/\1/p' /proc/net/dev); if [ "$(sc list)" = error ]; then echo "ERROR: Unable to list devices for connection" >&2; exit 0; fi; sc serials ;;
    list) sc serials | sed 's/^/YubiKey 5 NFC (5.7.4) [OTP+FIDO+CCID] Serial: /' ;;
    "-d "*" info") printf 'Device type: YubiKey 5 NFC\nFirmware version: %s\n' "$(sc fw 5.7.4)" ;;
    "-d "*" piv keys info 9c")
        st=$(keyst); [ "$st" = present ] || nf "$st" "ERROR: No key stored in slot 9C (SIGNATURE)."
        p=$(cat "$S/key" 2>/dev/null || sc keypol "ONCE ALWAYS")
        printf 'Key slot:               9C (SIGNATURE)\nAlgorithm:              RSA4096\nOrigin:                 IMPORTED\nPIN required for use:   %s\nTouch required for use: %s\n' "${p% *}" "${p#* }" ;;
    "-d "*" piv keys export -F der 9c -") st=$(keyst); [ "$st" = present ] || nf "$st" "ERROR: No key stored in slot 9C (SIGNATURE)."; cat "$D/pub.der" ;;
    "-d "*" piv certificates export -F der 9c -") st=$(certst); [ "$st" = present ] || nf "$st" "ERROR: No certificate found."; certder ;;
    "-d "*" piv certificates export 9c -") st=$(certst); [ "$st" = present ] || nf "$st" "ERROR: No certificate found."; certder | openssl x509 -inform DER ;;
    "-d "*" piv keys import --pin-policy "*" --touch-policy "*" 9c "*)
        log keystore "$(sha256sum < "${!#}" | cut -c1-64)"
        ask "Enter password to decrypt key: " p12; ask "Enter PIN (fake keys import): " pin
        if [ "$(sc fail)" = keys-import ]; then : > "$S/failed"; exit 1; fi
        sc importpol "${7^^} ${9^^}" > "$S/key"
        echo "Private key imported into slot SIGNATURE." ;;
    "-d "*" piv certificates import --verify 9c "*)
        ask "Enter PIN (fake certificate import): " pin
        if [ "$(sc fail)" = cert-import ]; then : > "$S/failed"; exit 1; fi
        if [ -e "$D/certback.der" ]; then cp "$D/certback.der" "$S/cert.der"; else openssl x509 -in "${!#}" -outform DER -out "$S/cert.der"; fi
        echo "Certificate imported into slot SIGNATURE" ;;
    "-d "*" piv info") printf 'PIV version:              5.7.4\nPIN tries remaining:      3/3\n' ;;
    "-d "*" piv access change-pin") ask "Enter the current PIN: " pin; ask "Enter the new PIN: " newpin; echo "New PIN set." ;;
    "-d "*" piv access change-puk") ask "Enter the current PUK: " puk; ask "Enter the new PUK: " newpin; echo "New PUK set." ;;
    "-d "*" piv access change-management-key --generate --protect")
        ask "Enter the current management key [blank to use default key]: " mgmt; ask "Enter PIN (fake management key): " pin
        echo "New management key set." ;;
    "-d "*" piv access unblock-pin") ask "Enter the PUK: " puk; ask "Enter a new PIN: " newpin; echo "New PIN set." ;;
    "-d "*" piv reset")
        printf 'Proceed? [y/N]: ' > /dev/tty; a=""; IFS= read -r a < /dev/tty || true; log answer "$a"
        [ "$a" = y ] || exit 1
        : > "$S/keydel"; : > "$S/certdel"; echo "Reset complete." ;;
    "-d "*" piv certificates delete 9c") ask "Enter PIN (fake certificate delete): " pin; : > "$S/certdel"; rm -f "$S/cert.der"; echo "Certificate deleted." ;;
    "-d "*" piv keys delete 9c") ask "Enter PIN (fake key delete): " pin; : > "$S/keydel"; echo "Key deleted." ;;
    *) log unexpected; exit 9 ;;
esac
EOF
chmod 755 "$T/work/ykman-fake"
Y_ID=$(derive "$TOKEN_ID" "$TDF_SHA" "$T/work/ykman-fake" /usr/local/bin/ykman); DERIVED+=("$Y_ID")
# the key directory of the TY/TK runs: dev-t's files, pinned to Y
mkdir -m 700 "$T/tyk"
cp -p -- "$KD/dev-t.p12" "$KD/dev-t.cert.pem" "$KD/dev-t.cert-sha256" "$T/tyk/"
printf '%s\n' "$Y_ID" > "$T/tyk/dev-t.image-id"; chmod 644 "$T/tyk/dev-t.image-id"
YD="$T/pq/yk/pcscd/fake-yk"
# keytool -rfc ends the base64 lines with CR LF
der_of() { awk '/^-----BEGIN CERTIFICATE-----/ { on = 1; next } /^-----END CERTIFICATE-----/ { exit } on' "$1" | tr -d '\r' | base64 -d; }
# the public keys of dev-t and dev-u (SubjectPublicKeyInfo, DER), by the selftest's own openssl
for n in dev-t dev-u; do
    own_tbox "$KD:/k:ro" -- 'openssl x509 -in "/k/$1.cert.pem" -pubkey -noout | openssl pkey -pubin -outform DER' "$n" < /dev/null > "$T/work/$n.pub.der" 2>/dev/null
done
ok_eq TY0 "fixture public keys of dev-t and dev-u (own openssl): two, different" \
    "$([ -s "$T/work/dev-t.pub.der" ] && [ -s "$T/work/dev-u.pub.der" ] && ! cmp -s "$T/work/dev-t.pub.der" "$T/work/dev-u.pub.der" && echo two)" two
# ysc NAME=VALUE...: a fresh scenario (one token 12345678, dev-t's certificate and public key) with the given files
ysc() {
    rm -rf -- "$YD"; mkdir -p "$YD"
    printf '12345678\n' > "$YD/serials"; der_of "$KD/dev-t.cert.pem" > "$YD/cert.der"; cp -- "$T/work/dev-t.pub.der" "$YD/pub.der"
    local a
    for a in "$@"; do printf '%b' "${a#*=}" > "$YD/${a%%=*}"; done
}
mkpin puk; mkpin newpin; mkpin mgmt
printf 'y\n' > "$T/work/y.ans"; printf 'N\n' > "$T/work/n.ans"; printf '\n' > "$T/work/empty.ans"
dgst() { head -n 1 -- "$1" | tr -d '\n' | sha256sum | cut -c1-64; }
# a host ykman first in PATH: never called (BR-237: the host's ykman is not used)
mkdir -p "$T/ykbin"
printf '#!/bin/sh\necho "$@" >> %q\nexit 9\n' "$T/ykbin/host-ykman.log" > "$T/ykbin/ykman"; chmod 700 "$T/ykbin/ykman"
YPATH="PATH=$T/ykbin:$T/bin:/usr/local/bin:/usr/bin:/bin"
# the shim log from a mark on: the docker run argv of the runs that follow
shim_mark() { SH0=$(wc -l < "$SHIM_LOG"); }
shim_since() { tail -n +$((SH0 + 1)) -- "$SHIM_LOG"; }
# mounts_of LABEL: the -v values of the runs of LABEL since the mark, one run per line, joined by |
mounts_of() { shim_since | grep -aF $'\x1fplaturum.release='"$1"$'\x1f' | tr $'\x1f' '\n' | awk '/^run$/ { if (n) print s; s = ""; n = 1 } p == "-v" { s = s $0 "|" } { p = $0 } END { if (n) print s }'; }
runs_of() { shim_since | grep -caF $'\x1fplaturum.release='"$1"$'\x1f'; }
# yrun ID FEEDS... -- ARGS...: one run of release-key.sh on a terminal with the host's PATH stub; YL = the fake's argv
# lines (probe first, then the terminal container), YR = what it read (digests) and its network lines
yrun() {
    local id=$1; shift
    dio_mark; shim_mark
    RK_ENV=("$YPATH")
    rk_tty "$id" "$@"
    local all
    all=$( { dio_err; tr -d '\r' < "$T/tty/$id.typescript"; } | grep -a '^FAKEYK ' | sed 's/^FAKEYK //')
    YL=$(grep -vE '^(read|net|keystore|answer) ' <<<"$all" || true)
    YR=$(grep -E '^(read|net|keystore|answer) ' <<<"$all" || true)
    printf '%s\n' "$YL" >> "$T/yk-all.log"
    YTS="$T/tty/$id.typescript"
}
tyi() { local id=$1; shift; yrun "$id" "$@" -- token-import --dir "$T/tyk" --name dev-t --pcscd-dir "$T/pq/yk/pcscd"; }
inty() { tr -d '\r' < "$YTS" | grep -cxF -- "$1"; }
P12F="Enter password to decrypt key: =$KD/dev-t.password"
PINK="Enter PIN (fake keys import): =$T/pins/right.pin"
PINC="Enter PIN (fake certificate import): =$T/pins/right.pin"
TYF="token: slot 9c certificate SHA-256 $DT (= $T/tyk/dev-t.cert-sha256); PIN policy once, touch policy always"
PROBE5=$(printf '%s\n' "--version" "list --serials" "-d 12345678 info" "-d 12345678 piv keys info 9c" "-d 12345678 piv certificates export -F der 9c -")
RECHECK=$(printf '%s\n' "list --serials" "-d 12345678 piv keys info 9c" "-d 12345678 piv certificates export -F der 9c -")
READBACK=$(printf '%s\n' "-d 12345678 piv certificates export -F der 9c -" "-d 12345678 piv keys info 9c")

ysc
tyi ty1 "$P12F" "$PINK" "$PINC"
ok_eq TY1 "import into a fresh 5.7.4 token: exit code, the final line (own digest of dev-t)" "$RC $(inty "$TYF")" "0 1"
ok_eq TY1 "the fake's calls, in order: the check (no secret yet), then the import container's re-check, key, certificate, read-back" \
    "$YL" "$(printf '%s\n' "$PROBE5" "$RECHECK" "-d 12345678 piv keys import --pin-policy once --touch-policy always 9c /key/dev-t.p12" \
        "-d 12345678 piv certificates import --verify 9c /key/dev-t.cert.pem" "$READBACK")"
ok_eq TY1 "(F10) what the fake read: the keystore = dev-t.p12, the password and the PIN typed (own digests), its network: lo only, twice" \
    "$YR" "$(printf '%s\n' "net lo" "net lo" "keystore $(sha256sum < "$KD/dev-t.p12" | cut -c1-64)" "read p12 $(dgst "$KD/dev-t.password")" \
        "read pin $(dgst "$T/pins/right.pin")" "read pin $(dgst "$T/pins/right.pin")")"
ok_eq TY1 "(D2) the mounts: the check = certificate + pcscd, the import = certificate + keystore + pcscd, each read-only" \
    "$(mounts_of typrobe) $(mounts_of tyimport)" \
    "$T/tyk/dev-t.cert.pem:/key/dev-t.cert.pem:ro|$T/pq/yk/pcscd:/run/pcscd:ro| $T/tyk/dev-t.cert.pem:/key/dev-t.cert.pem:ro|$T/tyk/dev-t.p12:/key/dev-t.p12:ro|$T/pq/yk/pcscd:/run/pcscd:ro|"
ok_eq TY1 "(D5) the import says touch policy always and prints its touch line before the certificate step" \
    "$(tr -d '\r' < "$YTS" | grep -c 'PIN policy once, touch policy always: a touch for every signature, two per APK') $(inty 'TOUCH the token after the PIN (1 of 1) / Коснитесь токена после PIN (1 из 1)')" "1 1"
# TYO (A F-A2): the line comes BEFORE the certificate step, i.e. above the PIN prompt of the fake's certificate import
L_TO=$(tr -d '\r' < "$YTS" | grep -nxF 'TOUCH the token after the PIN (1 of 1) / Коснитесь токена после PIN (1 из 1)' | head -n 1 | cut -d: -f1)
L_PC=$(tr -d '\r' < "$YTS" | grep -nF 'Enter PIN (fake certificate import): ' | head -n 1 | cut -d: -f1)
ok_eq TYO "(D5, A F-A2) the import's touch line comes before the certificate step's PIN prompt (transcript lines)" \
    "$([ -n "$L_TO" ] && [ -n "$L_PC" ] && [ "$L_TO" -lt "$L_PC" ] && echo before || echo "no:$L_TO:$L_PC")" before
ok_eq TY1 "(README Core dumps) the import: core-dump warning lines (host-derived: $WARN_EXP)" \
    "$(tr -d '\r' < "$YTS" | grep -c '^release-key: WARNING: kernel.core_pattern pipes core dumps to a handler')" "$WARN_EXP"

ysc key=present cert=absent
tyi ty1b "$PINC"
ok_eq TY1b "(BR-236) the key of dev-t without its certificate: exit code, the line, the final line" \
    "$RC $(inty "slot 9c of YubiKey 12345678 holds the key of $T/tyk/dev-t.cert.pem without its certificate (an earlier import stopped after the key): adding the certificate only") $(inty "$TYF")" "0 1 1"
ok_eq TY1b "(BR-236, N7) calls: the check with the public key, no keys import; mounts of the import: no keystore" \
    "$(tr '\n' '|' <<<"$YL") $(mounts_of tyimport)" \
    "$(printf '%s\n' "$PROBE5" "-d 12345678 piv keys export -F der 9c -" "$RECHECK" "-d 12345678 piv certificates import --verify 9c /key/dev-t.cert.pem" "$READBACK" | tr '\n' '|') $T/tyk/dev-t.cert.pem:/key/dev-t.cert.pem:ro|$T/pq/yk/pcscd:/run/pcscd:ro|"
ok_eq TY1b "(README Core dumps) the resume types the PIN too: core-dump warning lines (host-derived: $WARN_EXP)" \
    "$(tr -d '\r' < "$YTS" | grep -c '^release-key: WARNING: kernel.core_pattern pipes core dumps to a handler')" "$WARN_EXP"

ysc version=5.4.3
tyi ty2
ok_eq TY2 "ykman 5.4.3: exit code, the line, only --version called" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: ykman 5.4.3 is older than 5.5.0') $YL" "1 1 --version"
ysc 'serials=12345678\n87654321\n'
tyi ty3
ok_eq TY3 "two YubiKeys: exit code, the line" "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: insert exactly one YubiKey (found 2)')" "1 1"
ysc fw=5.4.3
tyi ty4
ok_eq TY4 "firmware 5.4.3: exit code, the line, no import call, no import container" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: YubiKey 12345678 has firmware 5.4.3; RSA 4096 in PIV needs 5.7.0 or newer') $(grep -c 'import' <<<"$YL") $(runs_of tyimport)" "1 1 0 0"
for c in "key=present cert=present:ty5" "key=absent cert=present:ty5b"; do
    ysc ${c%:*}
    tyi "${c#*:}"
    ok_eq TY5 "slot 9c with a certificate (${c%:*}): exit code, occupied, no import call, no import container" \
        "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: slot 9c of YubiKey 12345678 is occupied') $(grep -c 'import' <<<"$YL") $(runs_of tyimport)" "1 1 0 0"
done
ysc; der_of "$KD/dev-u.cert.pem" > "$YD/certback.der"
tyi ty6 "$P12F" "$PINK" "$PINC"
ok_eq TY6 "the slot returns another certificate: exit code, the mismatch line" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c "^release-key: certificate mismatch in slot 9c: expected $DT got $DU")" "1 1"
ysc
shim_mark
RK_ENV=("$YPATH")
mk ty7 token-import KEY_DIR="$T/tyk" KEY_NAME=dev-t
ok_eq TY7 "make token-import without a terminal: make's exit code, the line, no container" \
    "$RC $(grep -cx 'release-key: refused: token-import needs a terminal (ykman asks for the secrets)' "$T/io/ty7.err") $(shim_since | grep -c $'\x1frun\x1f')" "2 1 0"
mkdir -m 700 "$T/ty8"; cp -p -- "$KD/dev-t.p12" "$KD/dev-t.cert-sha256" "$T/tyk/dev-t.image-id" "$T/ty8/"; cp -- "$KD/dev-u.cert.pem" "$T/ty8/dev-t.cert.pem"
shim_mark
yrun ty8 -- token-import --dir "$T/ty8" --name dev-t --pcscd-dir "$T/pq/yk/pcscd"
ok_eq TY8 "cert.pem of another key: exit code, the line, no container" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c "^release-key: refused: $T/ty8/dev-t.cert.pem is not the certificate of $T/ty8/dev-t.cert-sha256") $(shim_since | grep -c $'\x1frun\x1f')" "1 1 0"
ysc key=present cert=absent; cp -- "$T/work/dev-u.pub.der" "$YD/pub.der"
tyi ty11
ok_eq TY11 "(I3) a key without a certificate that is not dev-t's: exit code, the line, no write call, no import container" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c "^release-key: refused: slot 9c of YubiKey 12345678 holds a key without a certificate that is not the key of $T/tyk/dev-t.cert.pem") $(grep -cE 'import|delete' <<<"$YL") $(runs_of tyimport)" "1 1 0 0"
ysc key=present cert=absent "keypol=ONCE CACHED"
tyi ty12
ok_eq TY12 "(D4) dev-t's key without a certificate, touch policy CACHED: exit code, the line naming the policies and token-slot-clear, no import container" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c "with PIN policy ONCE and touch policy CACHED (not once and always): clear the slot (make -C contrib/platurum/release token-slot-clear), then import again") $(runs_of tyimport)" "1 1 0"
ysc key=unreadable
tyi ty13
ok_eq TY13 "(F6) the check cannot read the key: exit code, the line, no import call, no import container" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: slot 9c of the token could not be read: nothing was written') $(grep -c 'import' <<<"$YL") $(runs_of tyimport)" "1 1 0 0"
ysc key.tty=unreadable
tyi ty14
ok_eq TY14 "(F6) the import's re-check cannot read the key: exit code, the line, no write call" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: slot 9c of the token could not be read: nothing was written') $(grep -cE 'import|delete' <<<"$YL") $(runs_of tyimport)" "1 1 0 1"
ysc 'serials.tty=87654321\n'
tyi ty15
ok_eq TY15 "(C3) another token at the import: exit code, the line, no write call" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: the token changed since the check') $(grep -cE 'import|delete' <<<"$YL")" "1 1 0"
# TYX (A F-A3, B1): slot 9c changes between the check and the import — the check sees it empty, the import container
# (the one with a terminal) a key, then a certificate: its re-check refuses before any write (ykman's keys import
# would overwrite an occupied slot). The answers are there for a regression that goes on to the prompts.
for c in key:tyxk cert:tyxc; do
    ysc "${c%%:*}.tty=present"
    tyi "${c#*:}" "$P12F" "$PINK" "$PINC"
    ok_eq TYX "(A F-A3) slot 9c gains a ${c%%:*} between the check and the import: exit code, the line, no write call, one import container" \
        "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: the token changed since the check') $(grep -cE 'import|delete' <<<"$YL") $(runs_of tyimport)" "1 1 0 1"
done
ysc fail=keys-import
tyi ty16 "$P12F" "$PINK"
ok_eq TY16 "keys import fails: exit code, the line (slot still empty), no certificate import call" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: the key was not imported: slot 9c is still empty') $(grep -c 'certificates import' <<<"$YL")" "1 1 0"
ysc fail=cert-import
tyi ty17 "$P12F" "$PINK" "$PINC"
ok_eq TY17 "(BR-236) the certificate import fails: exit code, the line with the command" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: the key is in slot 9c, its certificate is not (ykman stopped at the certificate): run make -C contrib/platurum/release token-import again; it adds the certificate after checking the key')" "1 1"
ysc fail=cert-import afterfail=unreadable
tyi ty18 "$P12F" "$PINK" "$PINC"
ok_eq TY18 "(F6) after the failure the slot cannot be read: exit code, the unknown-state line, never 'still empty' nor 'certificate is not'" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: the state of slot 9c after the failure is unknown') $(tr -d '\r' < "$YTS" | grep -cE 'still empty|its certificate is not')" "1 1 0"
ysc "importpol=ONCE CACHED"
tyi ty19 "$P12F" "$PINK" "$PINC"
ok_eq TY19 "(C8) the policies read back are not ONCE/ALWAYS: exit code, the container's line, the host's line" \
    "$RC $(inty 'release-key: slot 9c: PIN policy ONCE, touch policy CACHED (expected ONCE and ALWAYS)') $(tr -d '\r' < "$YTS" | grep -c '^release-key: slot 9c does not have PIN policy once and touch policy always')" "1 1 1"
# F8: a restore directory without the image pin
mkdir -m 700 "$T/ty22"; cp -p -- "$KD/dev-t.p12" "$KD/dev-t.cert.pem" "$KD/dev-t.cert-sha256" "$T/ty22/"
shim_mark
yrun ty22 -- token-import --dir "$T/ty22" --name dev-t --pcscd-dir "$T/pq/yk/pcscd"
ok_eq TY22 "(F8) a key directory without NAME.image-id: exit code, the pin line, no container" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c "^release-key: refused: image pin $T/ty22/dev-t.image-id is not a regular file") $(shim_since | grep -c $'\x1frun\x1f')" "1 1 0"
# F7: a tcp docker endpoint is refused before anything else
shim_mark
RK_ENV=("$YPATH" DOCKER_HOST=tcp://127.0.0.1:1)
rk ty21 token-import --dir "$T/tyk" --name dev-t --pcscd-dir "$T/pq/yk/pcscd"
ok_eq TY21 "(F7) token-import with DOCKER_HOST=tcp://…: exit code, the line, no container" \
    "$RC $(grep -cx 'release-key: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1' "$T/io/ty21.err") $(shim_since | grep -c $'\x1frun\x1f')" "1 1 0"

# ---------- TK: the owner's ykman operations (D3), the same fake ----------
tk() { local id=$1 op=$2; shift 2; yrun "$id" "$@" -- token-ykman --expect "$T/tyk/dev-t.cert-sha256" --pcscd-dir "$T/pq/yk/pcscd" "$op"; }
ysc
tk tk1 info
ok_eq TK1 "info: exit code, the calls, the firmware line" \
    "$RC $(tr '\n' '|' <<<"$YL") $(inty 'Firmware version: 5.7.4')" "0 --version|list|list --serials|-d 12345678 info| 1"
tk tk2 piv-info
ok_eq TK2 "piv-info: exit code, the calls" "$RC $(tr '\n' '|' <<<"$YL")" "0 list --serials|-d 12345678 piv info|"
tk tk3 change-pin "Enter the current PIN: =$T/pins/right.pin" "Enter the new PIN: =$T/pins/newpin.pin"
ok_eq TK3 "change-pin: exit code, the call, its line, what it read (own digests)" \
    "$RC $(tail -n 1 <<<"$YL") $(inty 'New PIN set.') $(grep '^read' <<<"$YR" | tr '\n' '|')" \
    "0 -d 12345678 piv access change-pin 1 read pin $(dgst "$T/pins/right.pin")|read newpin $(dgst "$T/pins/newpin.pin")|"
ok_eq TK3 "(README Core dumps) change-pin: core-dump warning lines (host-derived: $WARN_EXP)" \
    "$(tr -d '\r' < "$YTS" | grep -c '^release-key: WARNING: kernel.core_pattern pipes core dumps to a handler')" "$WARN_EXP"
tk tk4 change-puk "Enter the current PUK: =$T/pins/puk.pin" "Enter the new PUK: =$T/pins/newpin.pin"
ok_eq TK4 "change-puk: exit code, the call, its line, what it read" \
    "$RC $(tail -n 1 <<<"$YL") $(inty 'New PUK set.') $(grep '^read' <<<"$YR" | tr '\n' '|')" \
    "0 -d 12345678 piv access change-puk 1 read puk $(dgst "$T/pins/puk.pin")|read newpin $(dgst "$T/pins/newpin.pin")|"
tk tk5 change-management-key "Enter the current management key [blank to use default key]: =$T/pins/mgmt.pin" "Enter PIN (fake management key): =$T/pins/right.pin"
ok_eq TK5 "change-management-key: exit code, the call (--generate --protect), its line, what it read" \
    "$RC $(tail -n 1 <<<"$YL") $(inty 'New management key set.') $(grep '^read' <<<"$YR" | tr '\n' '|')" \
    "0 -d 12345678 piv access change-management-key --generate --protect 1 read mgmt $(dgst "$T/pins/mgmt.pin")|read pin $(dgst "$T/pins/right.pin")|"
tk tk6 unblock-pin "Enter the PUK: =$T/pins/puk.pin" "Enter a new PIN: =$T/pins/newpin.pin"
ok_eq TK6 "unblock-pin: exit code, the call, its line" "$RC $(tail -n 1 <<<"$YL") $(inty 'New PIN set.')" "0 -d 12345678 piv access unblock-pin 1"
ysc key=present cert=present
tk tk7 piv-reset "Proceed? [y/N]: =$T/work/y.ans"
L7A=$(tr -d '\r' < "$YTS" | grep -n "^slot 9c holds the developer key (dev-t, certificate SHA-256 $DT): the reset erases it, the PIN, the PUK and the management key on THIS token$" | cut -d: -f1)
L7B=$(tr -d '\r' < "$YTS" | grep -n 'Proceed? \[y/N\]: ' | head -n 1 | cut -d: -f1)
ok_eq TK7 "(F11) piv-reset: exit code, piv info first, the developer-key line before ykman's own question, the reset" \
    "$RC $(tr '\n' '|' <<<"$YL") $([ -n "$L7A" ] && [ -n "$L7B" ] && [ "$L7A" -lt "$L7B" ] && echo before || echo "no:$L7A:$L7B")" \
    "0 list --serials|-d 12345678 piv info|-d 12345678 piv certificates export -F der 9c -|-d 12345678 piv reset| before"
SC_Q="Delete the key and the certificate of slot 9c on this token? [y/N] "
tks() { local id=$1; shift; shim_mark; tk "$id" slot-clear "$@"; }
ysc key=present cert=present
tks tk8 "$SC_Q=$T/work/y.ans" "Enter PIN (fake certificate delete): =$T/pins/right.pin" "Enter PIN (fake key delete): =$T/pins/right.pin"
ok_eq TK8 "(F11) slot-clear of dev-t's slot: exit code, certificate then key deleted, the slot read empty, its line; mounts certificate + pcscd" \
    "$RC $(grep -E 'delete' <<<"$YL" | tr '\n' '|') $(inty 'slot 9c is empty') $(mounts_of tyslot)" \
    "0 -d 12345678 piv certificates delete 9c|-d 12345678 piv keys delete 9c| 1 $T/tyk/dev-t.cert.pem:/key/dev-t.cert.pem:ro|$T/pq/yk/pcscd:/run/pcscd:ro|"
ysc key=present cert=present
tks tk9 "$SC_Q=$T/work/n.ans"
ok_eq TK9 "slot-clear answered N: exit code, the line, no delete call" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: nothing was deleted (not confirmed)') $(grep -c delete <<<"$YL")" "1 1 0"
ysc key=present cert=present; der_of "$KD/dev-u.cert.pem" > "$YD/cert.der"
tks tk10
ok_eq TK10 "slot-clear of a slot holding another certificate: exit code, the line, no question, no delete call" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: slot 9c does not hold the developer key of this certificate: nothing was deleted') $(tr -d '\r' < "$YTS" | grep -cF "$SC_Q") $(grep -c delete <<<"$YL")" "1 1 0 0"
ysc key=present cert=absent
tks tk10b "$SC_Q=$T/work/y.ans" "Enter PIN (fake key delete): =$T/pins/right.pin"
ok_eq TK10 "slot-clear of dev-t's key without a certificate: exit code, the key deleted only" \
    "$RC $(grep -E 'delete' <<<"$YL" | tr '\n' '|')" "0 -d 12345678 piv keys delete 9c|"
# TK16 (A F-A4): dev-t's certificate beside a key that is not dev-t's (dev-u's public key): not ours, nothing deleted.
# The answers are there for a regression that goes on to the question.
ysc key=present cert=present; cp -- "$T/work/dev-u.pub.der" "$YD/pub.der"
tks tk16 "$SC_Q=$T/work/y.ans" "Enter PIN (fake certificate delete): =$T/pins/right.pin" "Enter PIN (fake key delete): =$T/pins/right.pin"
ok_eq TK16 "(A F-A4) slot-clear of dev-t's certificate beside another key: exit code, the line, no question, no delete call" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: slot 9c does not hold the developer key of this certificate: nothing was deleted') $(tr -d '\r' < "$YTS" | grep -cF "$SC_Q") $(grep -c delete <<<"$YL")" "1 1 0 0"
ysc key=present cert=present
mkdir -m 700 "$T/tko"
RK_ENV=("$YPATH")
rk tk11 token-ykman --expect "$T/tyk/dev-t.cert-sha256" --pcscd-dir "$T/pq/yk/pcscd" --out "$T/tko/c.pem" cert-export
ok_eq TK11 "cert-export: exit code, the line, OUT's digest (own), its mode" \
    "$RC $(grep -cx "certificate of slot 9c (SHA-256 $DT) written: $T/tko/c.pem" "$T/io/tk11.out") $(der_of "$T/tko/c.pem" | sha256sum | cut -c1-64) $(stat -c %a -- "$T/tko/c.pem")" "0 1 $DT 644"
RK_ENV=("$YPATH")
rk tk11b token-ykman --expect "$T/tyk/dev-t.cert-sha256" --pcscd-dir "$T/pq/yk/pcscd" --out "$T/tko/c.pem" cert-export
ok_eq TK11 "cert-export over an existing OUT: exit code, the line" "$RC $(grep -cx "release-key: refused: $T/tko/c.pem already exists" "$T/io/tk11b.err")" "1 1"
ysc 'serials=12345678\n87654321\n'
tk tk12 piv-info
ok_eq TK12 "piv-info with two YubiKeys: exit code, the line, no piv call" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: insert exactly one YubiKey') $(grep -c 'piv' <<<"$YL")" "1 1 0"
shim_mark
RK_ENV=("$YPATH" DOCKER_HOST=tcp://127.0.0.1:1)
rk tk14 token-ykman --expect "$T/tyk/dev-t.cert-sha256" --pcscd-dir "$T/pq/yk/pcscd" piv-info
ok_eq TK14 "(F7) token-ykman with DOCKER_HOST=tcp://…: exit code, the line, no container" \
    "$RC $(grep -cx 'release-key: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1' "$T/io/tk14.err") $(shim_since | grep -c $'\x1frun\x1f')" "1 1 0"
for t in info piv-info change-pin change-puk change-management-key unblock-pin piv-reset slot-clear; do
    mk "tk13$t" -n "token-$t" KEY_DIR="$T/k0"
done
ok_eq TK13 "make -n of the eight ykman targets: the line of each (of 8)" \
    "$(for t in info piv-info change-pin change-puk change-management-key unblock-pin piv-reset slot-clear; do grep -cxF "bash release-key.sh token-ykman --expect \"\$KEY_DIR/\$KEY_NAME.cert-sha256\" $t" "$T/io/tk13$t.out"; done | grep -c '^1$')" 8
mk tk13x -n token-cert-export KEY_DIR="$T/k0" OUT=/abs/c.pem
ok_eq TK13 "make -n token-cert-export: the line" \
    "$(grep -cxF 'bash release-key.sh token-ykman --expect "$KEY_DIR/$KEY_NAME.cert-sha256" --out "$OUT" cert-export' "$T/io/tk13x.out")" 1
# F13: the REAL ykman of the token image against the fake pcscd fb44 (4:5 stopped, 4:4 answers EstablishContext
# only): the probe chooses the 4:4 client, and ykman's own PC/SC connections use it too (pyscard through the delegate)
: > "$T/pq/fb44.log"
RK_ENV=("$YPATH")
rk_tty tk15 -- token-ykman --expect "$KD/dev-t.cert-sha256" --pcscd-dir "$T/pq/fb44/pcscd" info
ok_eq TK15 "(F13, NF3) the real ykman via the 4:4 client: exit code, the could-not-list line" \
    "$RC $(tr -d '\r' < "$T/tty/tk15.typescript" | grep -c '^release-key: refused: ykman could not list the tokens (PC/SC): check pcscd and the reader, then run again')" "1 1"
ok_eq TK15 "(F13) the fake pcscd's log: the probe's 4:5 once first, then only 4:4 connections (>= 2: the probe's and ykman's)" \
    "$(head -n 1 "$T/pq/fb44.log") $(tail -n +2 "$T/pq/fb44.log" | grep -vc 'conn 4:4') $([ "$(grep -c 'conn 4:4' "$T/pq/fb44.log")" -ge 2 ] && echo several-4:4)" \
    "conn 4:5 0 several-4:4"
# the host's ykman (first in PATH of every TY/TK run) was never started: its log, and no execve of a ykman in the traces
ok_eq TY20 "(BR-237) the host's ykman stub: never called (its log), no host execve of any */ykman in the TY/TK traces" \
    "$(absent "$T/ykbin/host-ykman.log") $(cat "$T"/trace/ty*.log "$T"/trace/tk*.log | grep -c 'execve("[^"]*/ykman"')" "absent 0"
ok_eq TY9 "no secret option in any recorded ykman call (-P --pin -m --management-key -p --password -l --log-level --log-file)" \
    "$(tr ' ' '\n' < "$T/yk-all.log" | grep -cxE -- '-P|--pin|-m|--management-key|-p|--password|-l|--log-level|--log-file')" 0
ok_eq TY9 "the recorded calls are real (count of keys import calls across TY, printed: $(grep -c 'piv keys import' "$T/yk-all.log"))" \
    "$([ "$(grep -c 'piv keys import' "$T/yk-all.log")" -ge 5 ] && echo yes || echo no)" yes
mk ty10 -n token-import KEY_DIR="$T/k0"
ok_eq TY10 "make -n token-import: the line" "$(grep -cxF 'bash release-key.sh token-import --dir "$KEY_DIR" --name "$KEY_NAME"' "$T/io/ty10.out")" 1

# ---------- PK: token-polkit (D6) with a substituted root and stubs of id, pkaction and sudo ----------
PK="$T/pk"; mkdir -p "$PK" "$T/pkbin"
printf '#!/bin/bash\ncase "$*" in -u) cat %q ;; -un) cat %q ;; *) exec /usr/bin/id "$@" ;; esac\n' "$PK/uid" "$PK/user" > "$T/pkbin/id"
printf '#!/bin/bash\n[ "$1" = --version ] && echo "pkaction version $(cat %q)"\n' "$PK/version" > "$T/pkbin/pkaction"
# the sudo stub runs what it is given (as this user: "root" here is the substituted root); with PK/unlock it first opens
# the named directory the way root could read it, and closes it again after
{
    echo '#!/bin/bash'
    printf 'PK=%q\n' "$PK"
    printf '%s\n' '{ printf "%s\x1f" "$@"; printf "\n"; } >> "$PK/sudo.log"' \
        'if [ -e "$PK/unlock" ]; then chmod 700 "$(cat "$PK/unlock")"; fi' \
        '"$@"; rc=$?' \
        'if [ -e "$PK/unlock" ]; then chmod 000 "$(cat "$PK/unlock")"; fi' \
        'exit $rc'
} > "$T/pkbin/sudo"
chmod 700 "$T/pkbin/id" "$T/pkbin/pkaction" "$T/pkbin/sudo"
cat > "$PK/expect.js" <<'EOF'
polkit.addRule(function(action, subject) {
    if ((action.id == "org.debian.pcsc-lite.access_pcsc" ||
         action.id == "org.debian.pcsc-lite.access_card") &&
        subject.user == "tuser") {
        return polkit.Result.YES;
    }
});
EOF
cat > "$PK/expect.pkla" <<'EOF'
[Platurum: allow tuser to reach the token]
Identity=unix-user:tuser
Action=org.debian.pcsc-lite.access_pcsc;org.debian.pcsc-lite.access_card
ResultAny=yes
ResultInactive=yes
ResultActive=yes
EOF
PQ="Install it with sudo? [y/N] "
# pk ID ROOT UID USER VERSION FEEDS...
pk() {
    local id=$1 root=$2; printf '%s\n' "$3" > "$PK/uid"; printf '%s\n' "$4" > "$PK/user"; printf '%s\n' "$5" > "$PK/version"; shift 5
    : > "$PK/sudo.log"
    RK_ENV=("PATH=$T/pkbin:$T/bin:/usr/local/bin:/usr/bin:/bin")
    rk_tty "$id" "$@" -- token-polkit --root "$root"
    YTS="$T/tty/$id.typescript"
}
pkroot() { mkdir -p "$1/etc/polkit-1/rules.d" "$1/etc/polkit-1/localauthority/50-local.d"; }
JSF=/etc/polkit-1/rules.d/60-platurum-pcsc.rules
PKLAF=/etc/polkit-1/localauthority/50-local.d/60-platurum-pcsc.pkla
pkroot "$T/pr1"
pk pk1 "$T/pr1" 1000 tuser 124 "$PQ=$T/work/y.ans"
ok_eq PK1 "(D6, F4) polkit 124: exit code, the installed file = the JS rule (own literal), its mode, one sudo call, the lines" \
    "$RC $(cmp -s "$PK/expect.js" "$T/pr1$JSF" && echo same || echo differs) $(stat -c %a -- "$T/pr1$JSF" 2>&1) $(grep -c . "$PK/sudo.log") $(inty "installed: $T/pr1$JSF") $(inty "to remove it: sudo rm $T/pr1$JSF") $(inty "    polkit.addRule(function(action, subject) {")" \
    "0 same 644 1 1 1 1"
pkroot "$T/pr2"
pk pk2 "$T/pr2" 1000 tuser 0.105 "$PQ=$T/work/y.ans"
ok_eq PK2 "polkit 0.105: exit code, the installed file = the .pkla form (own literal), nothing in rules.d" \
    "$RC $(cmp -s "$PK/expect.pkla" "$T/pr2$PKLAF" && echo same || echo differs) $(find "$T/pr2/etc/polkit-1/rules.d" -type f | wc -l)" "0 same 0"
pk pk3 "$T/pr1" 1000 tuser 124
ok_eq PK3 "the same rule already there: exit code, the line, no question, no sudo" \
    "$RC $(inty "already installed: $T/pr1$JSF holds this rule; nothing to do") $(tr -d '\r' < "$YTS" | grep -cF "$PQ") $(grep -c . "$PK/sudo.log")" "0 1 0 0"
pkroot "$T/pr4"; printf 'x\n' > "$T/pr4$JSF"
pk pk4 "$T/pr4" 1000 tuser 124
ok_eq PK4 "another file there: exit code, the refusal, the difference shown, the file unchanged, no question, no sudo" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c "^release-key: refused: $T/pr4$JSF exists and differs; it is not overwritten") $(inty '-x') $(cat "$T/pr4$JSF") $(tr -d '\r' < "$YTS" | grep -cF "$PQ") $(grep -c . "$PK/sudo.log")" \
    "1 1 1 x 0 0"
for c in n.ans:pk5 empty.ans:pk6; do
    pkroot "$T/${c#*:}"
    pk "${c#*:}" "$T/${c#*:}" 1000 tuser 124 "$PQ=$T/work/${c%:*}"
    ok_eq PK5 "answer ${c%:*}: exit code, the line, no sudo, no file" \
        "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: nothing was installed (the answer was not y)') $(grep -c . "$PK/sudo.log") $(absent "$T/${c#*:}$JSF")" "1 1 0 absent"
done
pk pk7 "$T/pr5" 0 root 124
ok_eq PK7 "uid 0: exit code, the line, no question" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c '^release-key: refused: run token-polkit as yourself, not as root') $(tr -d '\r' < "$YTS" | grep -cF "$PQ")" "1 1 0"
pk pk8 "$T/pr5" 1000 'Bad User' 124
ok_eq PK8 "a user name outside the form: exit code, the line" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c "^release-key: refused: the user name 'Bad User' is not of the form")" "1 1"
pk pk9 "$T/pr5" 1000 tuser 'garbage 1'
ok_eq PK9 "an unparsable polkit version: exit code, the line" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c "^release-key: refused: could not read the polkit version")" "1 1"
mkdir -p "$T/pr10/etc/polkit-1"
pk pk10 "$T/pr10" 1000 tuser 124
ok_eq PK10 "rules.d missing under a readable parent: exit code, the line, no question, no sudo" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c "^release-key: refused: $T/pr10/etc/polkit-1/rules.d does not exist") $(tr -d '\r' < "$YTS" | grep -cF "$PQ") $(grep -c . "$PK/sudo.log")" "1 1 0 0"
# F5: the parent cannot be read by the user (polkit's own directories often are root's): root checks after y
pkroot "$T/pr11"; chmod 000 "$T/pr11/etc/polkit-1"; printf '%s\n' "$T/pr11/etc/polkit-1" > "$PK/unlock"
pk pk11 "$T/pr11" 1000 tuser 124 "$PQ=$T/work/y.ans"
chmod 755 "$T/pr11/etc/polkit-1"; rm -f -- "$PK/unlock"
ok_eq PK11 "(F5, NF4) an unreadable parent: exit code, root checks, sudo reached, the file installed = the JS rule, the wording" \
    "$RC $(inty "cannot read $T/pr11/etc/polkit-1 as you: root checks $T/pr11/etc/polkit-1/rules.d after y (a different file is never overwritten)") $(grep -c . "$PK/sudo.log") $(cmp -s "$PK/expect.js" "$T/pr11$JSF" && echo same || echo differs) $(inty "installed (or already present, identical): $T/pr11$JSF")" \
    "0 1 1 same 1"
pkroot "$T/pr13"; printf 'x\n' > "$T/pr13$JSF"; chmod 000 "$T/pr13/etc/polkit-1"; printf '%s\n' "$T/pr13/etc/polkit-1" > "$PK/unlock"
pk pk13 "$T/pr13" 1000 tuser 124 "$PQ=$T/work/y.ans"
chmod 755 "$T/pr13/etc/polkit-1"; rm -f -- "$PK/unlock"
ok_eq PK13 "an unreadable parent with another file there: exit code, root's refusal (exit 3), the file unchanged" \
    "$RC $(tr -d '\r' < "$YTS" | grep -c "^release-key: refused: $T/pr13$JSF exists and differs (the difference above); it is not overwritten") $(cat "$T/pr13$JSF")" "1 1 x"
mk pk12 -n token-polkit
ok_eq PK12 "make -n token-polkit: the line" "$(grep -cxF 'bash release-key.sh token-polkit' "$T/io/pk12.out")" 1

# ========== BR-227: the key tools' missing cells ==========
# I3: make with an empty HOME refuses before any call
RK_ENV=("HOME=")
mk i3 key
ok_eq I3 "make key with HOME empty: make's exit code, the KEY_DIR line" \
    "$RC $(grep -cx 'release keys: KEY_DIR must be an absolute path (empty or relative; with HOME empty give KEY_DIR=/...)' "$T/io/i3.err")" "2 1"
# I4: image and pin refuse a docker endpoint that is not a local socket, before any other docker call
S0=$(wc -l < "$SHIM_LOG")
RK_ENV=(DOCKER_HOST=tcp://127.0.0.1:1)
rk i4a image
RK_ENV=(DOCKER_HOST=tcp://127.0.0.1:1)
rk i4b pin --expect "$KD/dev-a.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq I4 "image and pin with DOCKER_HOST=tcp://…: exit codes, the lines" \
    "$RC $(grep -cx 'release-key: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1' "$T/io/i4a.err" "$T/io/i4b.err" | cut -d: -f2 | tr '\n' ' ')" "1 1 1 "
ok_eq I4 "the two runs called docker only for context inspect (shim log)" \
    "$(sed -n "$((S0 + 1)),\$p" "$SHIM_LOG" | grep -a '^core=' | grep -vac $'\x1fcontext\x1finspect\x1f')" 0
# I6: pin refuses a directory of another uid, writable by group, inside git, inside Syncthing — before any container
I6_TMP="/tmp/ps-$(head -c 6 /dev/urandom | od -An -tx1 | tr -d ' \n').cert-sha256"
cp -- "$KD/dev-a.cert-sha256" "$I6_TMP"
mkdir -m 770 "$T/p6gw"; mkdir -p "$T/repo/p6" "$T/sync/p6"
for d in p6gw repo/p6 sync/p6; do cp -- "$KD/dev-a.cert-sha256" "$T/$d/dev-a.cert-sha256"; done
R0=$(shim_runs)
rk i6a pin --expect "$I6_TMP" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq I6 "pin in a directory of another uid (/tmp): exit code, the line, no pin" \
    "$RC $(grep -cx "release-key: refused: /tmp is not owned by uid $(id -u)" "$T/io/i6a.err") $(absent "${I6_TMP%.cert-sha256}.image-id")" "1 1 absent"
rk i6b pin --expect "$T/p6gw/dev-a.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq I6 "pin in a group-writable directory: exit code, the line, no pin" \
    "$RC $(grep -cx "release-key: refused: $T/p6gw is writable by group or others" "$T/io/i6b.err") $(absent "$T/p6gw/dev-a.image-id")" "1 1 absent"
rk i6c pin --expect "$T/repo/p6/dev-a.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq I6 "pin inside a git work tree: exit code, the line, no pin" \
    "$RC $(grep -cx "release-key: refused: $T/repo/p6 is inside a git work tree ($T/repo)" "$T/io/i6c.err") $(absent "$T/repo/p6/dev-a.image-id")" "1 1 absent"
rk i6d pin --expect "$T/sync/p6/dev-a.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq I6 "pin inside a Syncthing folder: exit code, the line, no pin" \
    "$RC $(grep -cx "release-key: refused: $T/sync/p6 is inside a Syncthing folder ($T/sync)" "$T/io/i6d.err") $(absent "$T/sync/p6/dev-a.image-id")" "1 1 absent"
ok_eq I6 "no container was started by the four" "$(( $(shim_runs) - R0 ))" 0
# I7: a failure between mktemp and mv (rename* fails, injected by strace) leaves no .pin.* behind
mkdir -m 700 "$T/p7i"; cp -- "$KD/dev-a.cert-sha256" "$T/p7i/"
RK_STRACE=(-e trace=execve,rename,renameat,renameat2 -e inject=rename,renameat,renameat2:error=EIO)   # strace injects only into traced calls
rk i7 pin --expect "$T/p7i/dev-a.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq I7 "write pin fails: exit code, the step line, no .pin.* left, no pin" \
    "$RC $(grep -c '^release-key: FAILED at step write pin' "$T/io/i7.err") $(leftovers "$T/p7i" '.pin.*') $(absent "$T/p7i/dev-a.image-id")" "1 1 0 absent"
# I8: --expect through a symlink: pin and sign agree (the pin next to the link's target)
mkdir -m 700 "$T/l8" "$T/l8t"; cp -- "$KD/dev-a.cert-sha256" "$T/l8t/"
ln -s -- "$T/l8t/dev-a.cert-sha256" "$T/l8/dev-a.cert-sha256"
rk i8a pin --expect "$T/l8/dev-a.cert-sha256" --image "$IMAGE" --reviewed "$PIN_ID"
ok_eq I8 "pin through a link: exit code, the pin next to the target" "$RC $(cat -- "$T/l8t/dev-a.image-id" 2>&1)" "0 $PIN_ID"
rk i8b sign --keystore "$KD/dev-a.p12" --name dev-a --expect "$T/l8/dev-a.cert-sha256" --password-file "$KD/dev-a.password" \
    "$APK" "$T/out/i8.apk"
ok_eq I8 "sign through the same link: exit code, signer digest (own apksigner)" "$RC $(apk_digest "$(apk_view "$T/out/i8.apk")")" "0 $DA"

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

# ========== the release command (BR-220): release-tag.sh in a throwaway repository with a FAKE builder ==========
# release-tag.sh runs from a throwaway git repository holding byte-identical copies of the product files (RT0b) and a
# fake build-release-apk.sh that speaks the real one's interface: its argv, its stdout tail and its .txt with the
# verification section recorded from a real release build (27.11.2026, arm64-v8a, the aapt line's code and version
# substituted). The real builder goes through the same parse in the track's chain runs, not here. Keys: dev-t in a
# SoftHSM store (token rehearsals), $MK's developer and upload keys (keystore, the AAB), dev-a (another key); links
# only, no new secret and no copy of one (C4e). Log states are named per cell; tags: v0.1.0 (C1), v0.1.1 off the branch,
# v0.1.3 carrying 0.1.2, v0.9.10, v0.2.0.
RR="$T/rr"; RREPO="$RR/repo"; RLOGREL=contrib/platurum/release/released-codes.txt
RT="$RREPO/contrib/platurum/release/release-tag.sh"; RLOG="$RREPO/$RLOGREL"
mkdir -p "$RR"/{ctl,area,keys,roots,logs,pq/pcscd,st/.stfolder,mvshim,seed}
REAL_ROOT="${HOME:-/nonexistent}/platurum-releases"
REAL_ROOT0=$(stat -c '%i %Y' -- "$REAL_ROOT" 2>/dev/null || echo absent)
rgit() { GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git -C "$RREPO" -c user.name=selftest -c user.email=selftest@invalid \
    -c commit.gpgsign=false -c tag.gpgsign=false "$@"; }
mkdir -p "$RREPO"/{electrum,contrib/android,contrib/platurum/release}
GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git init -q -b platurum "$RREPO"
cp -- "$REPO/contrib/android/get_apk_versioncode.py" "$RREPO/contrib/android/"
for f in release-tag.sh release-key.sh Dockerfile.token Makefile aab-entries.py apk-entries.py; do cp -- "$SELF_DIR/$f" "$RREPO/contrib/platurum/release/"; done
# BR-534: the emulator smoke gate's judge — copies of emu.py and the two emutest modules `emu.py smoke-gate` loads
# (RG0) — and a harness of three scenarios at every commit below (empty files: the gate reads their names only). The
# evidence lives where release-tag.sh looks, the throwaway repository's own .apk-build/emulator-runs (EV), outside git.
mkdir -p "$RREPO/contrib/platurum/emulator/emutest" "$RREPO/contrib/platurum/emulator/scenarios"
for f in emu.py emutest/__init__.py emutest/verdict.py; do cp -- "$REPO/contrib/platurum/emulator/$f" "$RREPO/contrib/platurum/emulator/$f"; done
for f in s1 s2 s3; do : > "$RREPO/contrib/platurum/emulator/scenarios/$f.py"; done
mkdir -p "$RREPO/.git/info"; printf '.apk-build/\n' >> "$RREPO/.git/info/exclude"
EV="$RREPO/.apk-build/emulator-runs"
# the codes log: the product's header only — its data lines are real releases of the real key, and a throwaway key on a
# real path would meet the certificate rule (D10) instead of the case its cell builds
grep '^#' "$SELF_DIR/released-codes.txt" > "$RREPO/contrib/platurum/release/released-codes.txt"
cp -- "$RLOG" "$RR/log.header"
# BR-366: the fake builder's APK is UNSIGNED, as the real builder's release-unsigned APK: the test APK with its v2 signing
# block cut out by the selftest's own reading of the zip format (entries and central directory kept, the end record's
# central directory offset moved back to where the block began); --finish compares a signed APK with exactly this file
python3 -I - "$APK" "$RR/ctl/in.apk" <<'EOF'
import struct, sys
d = open(sys.argv[1], 'rb').read()
e = len(d) - 22
assert d[e:e + 4] == b'PK\x05\x06' and struct.unpack_from('<H', d, e + 20)[0] == 0
c = struct.unpack_from('<I', d, e + 16)[0]
assert d[c - 16:c] == b'APK Sig Block 42'
b0 = c - (struct.unpack_from('<Q', d, c - 24)[0] + 8)
open(sys.argv[2], 'wb').write(d[:b0] + d[c:e] + d[e:e + 16] + struct.pack('<I', b0) + d[e + 20:])
EOF
ok_eq RT0a "fixture: the fake builder's APK holds no signing block (own reading: the 16 bytes before its central directory), its entries = the test APK's" \
    "$(python3 -I -c 'import struct, sys; d = open(sys.argv[1], "rb").read(); c = struct.unpack_from("<I", d, len(d) - 6)[0]; print("block" if d[c - 16:c] == b"APK Sig Block 42" else "none")' "$RR/ctl/in.apk") $(cmp -s <(unzip -Z1 "$APK") <(unzip -Z1 "$RR/ctl/in.apk") && echo same)" "none same"
# the fake builder's unsigned bundle: C9's kind of zip (no META-INF), made by TS's fixture above; and TS2's
# token-signed copy of it, for the builder that hands back a signed bundle (R12c)
cp -- "$T/work/t.aab" "$RR/ctl/in.aab"
cp -- "$T/tout/t2.aab" "$RR/ctl/signed.aab"
# the verification section of a real build-release-apk.sh .txt (Platurum-0.1.0-arm64-v8a-release-unsigned.txt, 27.11.2026)
cat > "$RR/ctl/verify.txt" <<'EOF'
### signature
v1_sig_entries 0
sig_block_magic 0
apksigner_rc 1
zipalign_rc 0
apksigner: /bin/bash: warning: setlocale: LC_ALL: cannot change locale (en_US.UTF-8): No such file or directory
apksigner: DOES NOT VERIFY
apksigner: ERROR: Missing META-INF/MANIFEST.MF
### aapt badging
package: name='app.platurum.wallet' versionCode='1003' versionName='0.1.0' platformBuildVersionName='16' platformBuildVersionCode='36' compileSdkVersion='36' compileSdkVersionCodename='16'
application-label:'Platurum'
application-icon-160:'res/2r.xml'
application-icon-240:'res/2r.xml'
application-icon-320:'res/2r.xml'
application-icon-480:'res/2r.xml'
application-icon-65534:'res/2r.xml'
application: label='Platurum' icon='res/2r.xml'
native-code: 'arm64-v8a'
### aapt permissions
uses-permission: name='android.permission.INTERNET'
uses-permission: name='android.permission.CAMERA'
uses-permission: name='android.permission.WRITE_EXTERNAL_STORAGE'
uses-permission: name='android.permission.POST_NOTIFICATIONS'
uses-permission: name='android.permission.USE_BIOMETRIC'
uses-permission: name='android.permission.ACCESS_NETWORK_STATE'
uses-permission: name='android.permission.RECEIVE_BOOT_COMPLETED'
uses-permission: name='android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS'
uses-permission: name='android.permission.FOREGROUND_SERVICE'
uses-permission: name='android.permission.FOREGROUND_SERVICE_DATA_SYNC'
uses-permission: name='android.permission.WAKE_LOCK'
### aapt resources
resource_table: Package Group 0 id=0x7f packageCount=1 name=app.platurum.wallet
drawable/icon
drawable/platurum_icon_background
drawable/platurum_icon_foreground
drawable/platurum_icon_monochrome
drawable/platurum_launch_mark_anim
drawable/platurum_notification_icon
mipmap/icon
mipmap/icon_round
### dex
buildconfig_dex 1
### packaged QML (assets/private.tar)
classic_qml 0
classic_plugin_qml 0
m3_qml 151
fork_catalogs 34
fork_catalog_ru 1
EOF
# the verification section of a real build-release-apk.sh --aab .txt: the bundle and its universal APK (run 3 of
# track aab-build, 27.11.2026: Platurum-0.1.0-arm64-v8a-release-unsigned-aab.txt, sha256 of the AAB 5e136727…8da5d) —
# verbatim but for one edit: track build-guards (BR-393) inserted android:dataExtractionRules into the <application>
# line, at its place in the line of the 1.0.2 bundle built with it (03.12.2026, AAB sha256 9485952c…4efcfa)
cat > "$RR/ctl/verify-aab.txt" <<'EOF'
bundletool-jar-sha256 675786493983787ffa11550bdb7c0715679a44e1643f3ff980a529e9c822595c
### bundle
bundle_sig_entries 0
bundle_abis arm64-v8a 
validate_rc 0
### bundle manifest
manifest: <manifest xmlns:android="http://schemas.android.com/apk/res/android" android:compileSdkVersion="36" android:compileSdkVersionCodename="16" android:installLocation="0" android:versionCode="1000" android:versionName="0.1.0" package="app.platurum.wallet" platformBuildVersionCode="36" platformBuildVersionName="16">
manifest: <uses-sdk android:minSdkVersion="26" android:targetSdkVersion="36"/>
manifest: <uses-permission android:name="android.permission.INTERNET"/>
manifest: <uses-permission android:name="android.permission.CAMERA"/>
manifest: <uses-permission android:name="android.permission.WRITE_EXTERNAL_STORAGE"/>
manifest: <uses-permission android:name="android.permission.POST_NOTIFICATIONS"/>
manifest: <uses-permission android:name="android.permission.USE_BIOMETRIC"/>
manifest: <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE"/>
manifest: <uses-permission android:name="android.permission.RECEIVE_BOOT_COMPLETED"/>
manifest: <uses-permission android:name="android.permission.FOREGROUND_SERVICE"/>
manifest: <uses-permission android:name="android.permission.FOREGROUND_SERVICE_DATA_SYNC"/>
manifest: <uses-permission android:name="android.permission.WAKE_LOCK"/>
manifest: <application android:allowBackup="false" android:dataExtractionRules="@xml/platurum_data_extraction_rules" android:enableOnBackInvokedCallback="false" android:extractNativeLibs="true" android:hardwareAccelerated="true" android:icon="@mipmap/icon" android:label="@string/app_name" android:name="org.qtproject.qt.android.bindings.QtApplication" android:roundIcon="@mipmap/icon_round" android:theme="@android:style/Theme.NoTitleBar">
### aapt badging
package: name='app.platurum.wallet' versionCode='1000' versionName='0.1.0' platformBuildVersionName='16' platformBuildVersionCode='36' compileSdkVersion='36' compileSdkVersionCodename='16'
application-label:'Platurum'
application-icon-160:'res/mipmap-anydpi-v26/icon.xml'
application-icon-240:'res/mipmap-anydpi-v26/icon.xml'
application-icon-320:'res/mipmap-anydpi-v26/icon.xml'
application-icon-480:'res/mipmap-anydpi-v26/icon.xml'
application-icon-65534:'res/mipmap-anydpi-v26/icon.xml'
application: label='Platurum' icon='res/mipmap-anydpi-v26/icon.xml'
native-code: 'arm64-v8a'
### aapt permissions
uses-permission: name='android.permission.INTERNET'
uses-permission: name='android.permission.CAMERA'
uses-permission: name='android.permission.WRITE_EXTERNAL_STORAGE'
uses-permission: name='android.permission.POST_NOTIFICATIONS'
uses-permission: name='android.permission.USE_BIOMETRIC'
uses-permission: name='android.permission.ACCESS_NETWORK_STATE'
uses-permission: name='android.permission.RECEIVE_BOOT_COMPLETED'
uses-permission: name='android.permission.FOREGROUND_SERVICE'
uses-permission: name='android.permission.FOREGROUND_SERVICE_DATA_SYNC'
uses-permission: name='android.permission.WAKE_LOCK'
### aapt resources
resource_table: Package Group 0 id=0x7f packageCount=1 name=app.platurum.wallet
drawable/icon
drawable/platurum_icon_background
drawable/platurum_icon_foreground
drawable/platurum_icon_monochrome
drawable/platurum_launch_mark_anim
drawable/platurum_notification_icon
mipmap/icon
mipmap/icon_round
### dex
buildconfig_dex 1
### packaged QML (assets/private.tar)
classic_qml 0
classic_plugin_qml 0
m3_qml 151
fork_catalogs 34
fork_catalog_ru 1
EOF
cat > "$RREPO/contrib/platurum/build-release-apk.sh" <<'EOF'
#!/usr/bin/env bash
# the selftest's FAKE build-release-apk.sh: the real one's argv, stdout tail and .txt (verification sections recorded
# from real builds, the APK's and the AAB's); hook files in CTL steer it — hook-NAME for the APK call, hook-NAME-aab for
# the AAB call (--aab): exit (fail), code (another code), append (to a log), mkdir (a directory), move-tag, sed (a sed
# script applied to the record), dest (another output directory), name (another file name), signed (hand back a
# signed bundle), esc (print an escape sequence on stdout), hold-log (hold a codes log's lock in the background until
# the run's staging has its manifest, then append a line to that log)
set -euo pipefail
AREA=${PLATURUM_RELEASE_BUILD_DIR:?}
CTL=$(dirname "$AREA")/ctl
printf '%s\n' "$*" >> "$CTL/argv.log"
{ env; echo --; } >> "$CTL/env.log"
ARCH=$1; shift
REF=""; KIND=apk
while [ $# -gt 0 ]; do
    case "$1" in --ref) REF=$2; shift 2 ;; --seed-cache) shift 2 ;; --aab) KIND=aab; shift ;; *) echo "fake builder: unexpected $1" >&2; exit 9 ;; esac
done
S=""; [ "$KIND" = apk ] || S=-aab   # the hooks' suffix of this call
REPO=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
COMMIT=$(git -C "$REPO" rev-parse --verify "$REF^{commit}")
V=$(git -C "$REPO" show "$COMMIT:electrum/version.py" | sed -n "s/^PLATURUM_VERSION = '\(.*\)'$/\1/p")
X=$(mktemp -d)
git -C "$REPO" archive "$COMMIT" electrum/version.py contrib/android/get_apk_versioncode.py | tar -x -C "$X"
if [ "$KIND" = apk ]; then CODE=$(python3 -I -B "$X/contrib/android/get_apk_versioncode.py" --release "$ARCH")
else CODE=$(python3 -I -B "$X/contrib/android/get_apk_versioncode.py" --release null); fi
rm -rf -- "$X"
if [ -e "$CTL/hook-exit$S" ]; then echo "build-release-apk: FAILED at step 'build': fake (hook-exit$S)" >&2; exit 1; fi
[ ! -e "$CTL/hook-code$S" ] || CODE=$(cat "$CTL/hook-code$S")
if [ -e "$CTL/hook-append$S" ]; then IFS= read -r f < "$CTL/hook-append$S"; tail -n +2 "$CTL/hook-append$S" >> "$f"; fi
if [ -e "$CTL/hook-mkdir$S" ]; then
    IFS= read -r d < "$CTL/hook-mkdir$S"; mkdir -p "$d"
    tail -n +2 "$CTL/hook-mkdir$S" | while IFS= read -r s; do printf 'sentinel\n' > "$d/$s"; done
fi
if [ -e "$CTL/hook-move-tag$S" ]; then read -r t c < "$CTL/hook-move-tag$S"; git -C "$REPO" tag -f "$t" "$c" >/dev/null 2>&1; fi
if [ -e "$CTL/hook-hold-log$S" ]; then
    # line 1: the codes log; line 2: the release root; the rest: lines to append once the staging has its manifest
    { IFS= read -r hl; IFS= read -r hr; } < "$CTL/hook-hold-log$S"
    setsid bash -c '
        exec 8<"$1"; flock 8; : > "$4/hold-log.taken"
        for i in $(seq 1 600); do ls "$2"/.Platurum-*.partial.*/manifest.txt >/dev/null 2>&1 && break; sleep 0.1; done
        sleep 1; tail -n +3 "$3" >> "$1"; : > "$4/hold-log.done"' hold "$hl" "$hr" "$CTL/hook-hold-log$S" "$CTL" \
        < /dev/null > /dev/null 2>&1 &
    for i in $(seq 1 100); do [ ! -e "$CTL/hold-log.taken" ] || break; sleep 0.05; done
fi
STAMP=$(date '+%Y-%m-%d-%H%M%S')-$(od -An -N3 -tx1 /dev/urandom | tr -d ' \n')
D="$AREA/out/$STAMP-${COMMIT:0:9}"
[ ! -e "$CTL/hook-dest$S" ] || D=$(cat "$CTL/hook-dest$S")/$STAMP
mkdir -p "$D"
NAME="Platurum-$V-$ARCH-release-unsigned.$KIND"
[ ! -e "$CTL/hook-name$S" ] || NAME=$(cat "$CTL/hook-name$S")
DEST="$D/$NAME"
if [ "$KIND" = apk ]; then cp "$CTL/in.apk" "$DEST"; MODE=release-unsigned; REC="${DEST%.apk}.txt"
else
    if [ -e "$CTL/hook-signed-aab" ]; then cp "$CTL/signed.aab" "$DEST"; else cp "$CTL/in.aab" "$DEST"; fi
    MODE=release-unsigned-aab; REC="${DEST%.aab}-aab.txt"
fi
SIZE=$(stat -c %s "$DEST"); SHA=$(sha256sum "$DEST" | cut -d' ' -f1)
{
    echo "$KIND: $DEST"
    echo "ref: $REF  commit: $COMMIT  with-diff: none  arch: $ARCH  mode: $MODE"
    echo "build seconds: 1  build exit: 0  log: $AREA/out/build-$STAMP-$ARCH$S.log"
    echo "size bytes: $SIZE  sha256: $SHA"
    echo "package: app.platurum.wallet  versionName: $V  versionCode: $CODE"
    echo "--- verification output"
    if [ "$KIND" = apk ]; then
        sed -e "s/versionCode='1003' versionName='0.1.0'/versionCode='$CODE' versionName='$V'/" "$CTL/verify.txt"
    else
        sed -e "s/versionCode='1000' versionName='0.1.0'/versionCode='$CODE' versionName='$V'/" \
            -e "s/android:versionCode=\"1000\" android:versionName=\"0.1.0\"/android:versionCode=\"$CODE\" android:versionName=\"$V\"/" \
            "$CTL/verify-aab.txt"
    fi
} > "$REC"
[ ! -e "$CTL/hook-sed$S" ] || sed -i -f "$CTL/hook-sed$S" "$REC"
echo "== [$(date '+%F %T')] store $KIND in $AREA/out"
[ ! -e "$CTL/hook-esc$S" ] || printf 'fake builder: \033]52;c;ZmFrZQ==\007 \033[31mred\033[0m\n'
# esc on stderr too: the real builder's stderr carries the verification containers' stderr (tools reading a file the
# build container wrote)
[ ! -e "$CTL/hook-esc$S" ] || printf 'fake builder stderr: \033]52;c;ZmFrZQ==\007 \033[31mred\033[0m\n' >&2
echo "build-release-apk: OK"
echo "$KIND: $DEST"
echo "size: $SIZE bytes, build: 1s, package: app.platurum.wallet, version: $V ($CODE), unsigned"
EOF
ver() { printf "ELECTRUM_VERSION = '4.8.4'\nPLATURUM_VERSION = '%s'\n" "$1" > "$RREPO/electrum/version.py"; }
ver 0.1.0; rgit add -A; rgit commit -qm c1; rgit tag v0.1.0; C1=$(rgit rev-parse HEAD)
rgit checkout -q -b other; ver 0.1.1; rgit commit -qam c2; rgit tag v0.1.1; rgit checkout -q platurum
ver 0.1.2; rgit commit -qam c3; rgit tag v0.1.3; C3=$(rgit rev-parse HEAD)
ver 0.9.10; rgit commit -qam c4; rgit tag v0.9.10
ver 0.2.0; rgit commit -qam c5; rgit tag v0.2.0; C5=$(rgit rev-parse HEAD)
ok_eq RT0b "LINTER (reads the product files as bytes; a fixture check, not behaviour): throwaway repository: copies of release-tag.sh, release-key.sh, Dockerfile.token, Makefile, aab-entries.py, apk-entries.py identical to the product, released-codes.txt its header lines (of 7); 5 tags" \
    "$(for f in release-tag.sh release-key.sh Dockerfile.token Makefile aab-entries.py apk-entries.py; do cmp -s -- "$SELF_DIR/$f" "$RREPO/contrib/platurum/release/$f" && echo same; done | grep -c same) $(grep '^#' "$SELF_DIR/released-codes.txt" | cmp -s - "$RREPO/contrib/platurum/release/released-codes.txt" && echo same) $(rgit tag | wc -l)" "6 same 5"
ok_eq RG0 "LINTER (reads the product files as bytes; a fixture check, not behaviour): throwaway repository: copies of emu.py, emutest/__init__.py, emutest/verdict.py identical to the product; the scenarios of v0.2.0's commit; .apk-build ignored by its git" \
    "$(for f in emu.py emutest/__init__.py emutest/verdict.py; do cmp -s -- "$REPO/contrib/platurum/emulator/$f" "$RREPO/contrib/platurum/emulator/$f" && echo same; done | grep -c same) $(rgit ls-tree --name-only "$C5:contrib/platurum/emulator/scenarios" | tr '\n' ' ')$(rgit check-ignore -q "$EV/x" && echo ignored)" \
    "3 s1.py s2.py s3.py ignored"
# pins of $MK's keys to the builder image (as pin writes them), key directories of links
printf '%s\n' "$PIN_ID" > "$MK/developer.image-id"; printf '%s\n' "$PIN_ID" > "$MK/upload.image-id"
kdl() { local d="$RR/keys/$1" m; shift; mkdir -m 700 "$d"; for m in "$@"; do ln -s -- "${m#*=}" "$d/${m%%=*}"; done; }
UPL=("upload.p12=$MK/upload.p12" "upload.password=$MK/upload.password" "upload.cert-sha256=$MK/upload.cert-sha256")
kdl kt "developer.cert-sha256=$KD/dev-t.cert-sha256" "developer.token-pin=$TP" "${UPL[@]}"
kdl ktw "developer.cert-sha256=$KD/dev-t.cert-sha256" "developer.token-pin=$T/pins/wrong.file" "${UPL[@]}"
kdl kta "developer.cert-sha256=$KD/dev-t.cert-sha256" "developer.token-pin=$TP" "${UPL[@]}"
kdl kk "developer.p12=$MK/developer.p12" "developer.password=$MK/developer.password" "developer.cert-sha256=$MK/developer.cert-sha256" "${UPL[@]}"
kdl ktty "developer.p12=$MK/developer.p12" "developer.cert-sha256=$MK/developer.cert-sha256" "${UPL[@]}"
kdl kb "developer.p12=$KD/dev-a.p12" "developer.password=$KD/dev-a.password" "developer.cert-sha256=$KD/dev-a.cert-sha256" "${UPL[@]}"
kdl kk2 "developer.p12=$MK/developer.p12" "developer.password=$MK/developer.password" "${UPL[@]}"
# kk2: $MK's certificate digest respelled as release-key.sh accepts it (uppercase, colons, CRLF), with its own pin
{ printf '%s' "$DM" | tr 'a-f' 'A-F' | sed 's/../&:/g; s/:$//'; printf '\r\n'; } > "$RR/keys/kk2/developer.cert-sha256"
printf '%s\n' "$PIN_ID" > "$RR/keys/kk2/developer.image-id"
# ktw2: a wrong PIN file for R10g (ktw is re-linked by R10c); ktl: a plain file inside a key directory (R7j); kcolon:
# the developer certificate file reached through a link to a directory named with ':' (R16m)
kdl ktw2 "developer.cert-sha256=$KD/dev-t.cert-sha256" "developer.token-pin=$T/pins/wrong.file" "${UPL[@]}"
kdl ktl "developer.cert-sha256=$KD/dev-t.cert-sha256" "developer.token-pin=$TP" "${UPL[@]}"; : > "$RR/keys/ktl/codes"
mkdir -m 700 "$RR/c:d"; cp -- "$MK/developer.cert-sha256" "$RR/c:d/developer.cert-sha256"
kdl kcolon "developer.p12=$MK/developer.p12" "developer.password=$MK/developer.password" "developer.cert-sha256=$RR/c:d/developer.cert-sha256" "${UPL[@]}"
DMU=$(ks_digest "$MK/upload.p12" "$MK/upload.password")
cp -a -- "$H/one" "$H/rt"; cp -a -- "$H/one" "$H/rtw"; cp -a -- "$H/one" "$H/rtw2"
ok_eq RT0c "fixtures: dev-t store without count low (own pkcs11-tool), \$MK upload digest read, kk2's digest respelled (colons, CRLF)" \
    "$(lows "$H/rt") $([[ "$DMU" =~ ^[0-9a-f]{64}$ ]] && echo digest) $(grep -c ':' "$RR/keys/kk2/developer.cert-sha256") $(grep -c $'\r' "$RR/keys/kk2/developer.cert-sha256")" "0 digest 1 1"
printf '\n' > "$RR/enter"
printf '#!/bin/sh\nexit 0\n' > "$RR/mvshim/mv"; chmod 700 "$RR/mvshim/mv"
REH=(--module softhsm --softhsm-dir "$H/rt")
# emu_verdict NAME REF TARGET RESULT EXIT ID...: a hand-written verdict.json in EV/NAME, of the form
# contrib/platurum/emulator/emutest/verdict.py writes (BR-534); an ID is S<n> (green) or S<n>=<status>; NOSTAND=1
# leaves out harness.stand (a record the harness's own validation refuses)
emu_verdict() {
    local name=$1 ref=$2 target=$3 result=$4 ex=$5; shift 5
    mkdir -p "$EV/$name"
    python3 -I - "$EV/$name/verdict.json" "$name" "$ref" "$target" "$result" "$ex" "${NOSTAND:-0}" "$@" <<'EOF'
import json, sys
out, run, ref, target, result, ex, nostand, *ids = sys.argv[1:]
sc = [{'id': i.split('=')[0], 'status': (i.split('=') + ['green'])[1], 'checks': []} for i in ids]
h = {k: 'c' * 64 for k in ('emutest', 'testkit', 'allowlist', 'stand')}
h.update(scenario_files={x['id']: 'd' * 64 for x in sc}, fault_files={})
if nostand == '1':
    del h['stand']
json.dump({'format': 1, 'target': target, 'run': run, 'ref': ref, 'apk': {'path': '/x/t.apk', 'sha256': 'a' * 64},
           'images': {'emu': 'sha256:' + 'b' * 64}, 'harness': h, 'scenarios': sc, 'result': result,
           'exit': int(ex), 'errors': []}, open(out, 'w'))
EOF
}
# emu_part NAME K REF RUN DIVISION [FIELD=VALUE]... -- ID...: the hand-written verdict of part K of a smoke of several
# sessions (BR-553, format 2) in EV/NAME/part-K; DIVISION: its sessions, `,` between them (S1+S2,S3); FIELD: dir (the
# part's dir, by default part-K), apk, exit, result, only; an ID as in emu_verdict
emu_part() {
    local name=$1; shift
    python3 -I - "$EV/$name" "$@" <<'EOF'
import json, os, sys
root, k, ref, run, division, *rest = sys.argv[1:]
at = rest.index('--')
f = {'dir': 'part-' + k, 'apk': 'a' * 64, 'exit': '0', 'result': 'green', 'only': '', **dict(x.split('=') for x in rest[:at])}
sc = [{'id': i.split('=')[0], 'status': (i.split('=') + ['green'])[1],
       'checks': [{'id': 'x', 'status': 'green', 'diagnostic': False}]} for i in rest[at + 1:]]
h = {x: 'c' * 64 for x in ('emutest', 'testkit', 'allowlist', 'stand')}
h.update(commit='d' * 40, scenario_files={}, fault_files={})
os.makedirs(os.path.join(root, f['dir']))
json.dump({'format': 2, 'target': 'smoke', 'run': run + '-p' + k, 'ref': ref, 'apk': {'path': '/x/t.apk', 'sha256': f['apk']},
           'images': {'emulator': 'e', 'stand': 's'}, 'device': {'sdk': '34'}, 'harness': h, 'scenarios': sc,
           'smoke': {'run': run, 'part': int(k), 'parts': [p.split('+') for p in division.split(',')], 'only': bool(f['only'])},
           'result': f['result'], 'exit': int(f['exit']), 'errors': []}, open(os.path.join(root, f['dir'], 'verdict.json'), 'w'))
EOF
}
# emu_fill: before every run, each commit of the throwaway repository without one gets a green smoke of S1-S3
# (EV/<sha9>-fill-smoke): the cells that are not about the gate pass it as a release that was smoked; the RG cells
# switch it off (EMU_FILL=0) and make their commit's evidence themselves
EMU_FILL=1
emu_fill() {
    local c
    [ "$EMU_FILL" = 1 ] || return 0
    for c in $(rgit rev-list --all); do
        [ -e "$EV/${c:0:9}-fill-smoke" ] || emu_verdict "${c:0:9}-fill-smoke" "$c" smoke green 0 S1 S2 S3
    done
}
# rr ID ARGS...: release-tag.sh of the throwaway repository, traced like rk; rr_tty as rk_tty; rr_nott without a terminal
rr() { emu_fill; RK_SCRIPT=$RT; RK_ENV=("PLATURUM_RELEASE_BUILD_DIR=$RR/area" "${RK_ENV[@]}"); rk "$@"; }
rr_tty() { emu_fill; RK_SCRIPT=$RT; RK_ENV=("PLATURUM_RELEASE_BUILD_DIR=$RR/area" "${RK_ENV[@]}"); rk_tty "$@"; }
rr_nott() {
    local id=$1; shift
    emu_fill
    RUNS=$((RUNS + 1))
    ( ulimit -S -c "$CORE_HARD"; exec setsid -w "${TRACE_ENV[@]}" "PLATURUM_RELEASE_BUILD_DIR=$RR/area" "${STRACE[@]}" -o "$T/trace/$id.log" \
        bash "$RT" "$@" ) > "$T/io/$id.out" 2> "$T/io/$id.err" < /dev/null
    RC=$?
}
bcalls() { if [ -f "$RR/ctl/argv.log" ]; then wc -l < "$RR/ctl/argv.log"; else echo 0; fi; }
br() { B0=$(bcalls); R0=$(shim_runs); RT0=$(tsign_runs); }   # counters before a run
dB() { echo $(( $(bcalls) - B0 )); }
dS() { echo $(( $(shim_runs) - R0 )); }
dT() { echo $(( $(tsign_runs) - RT0 )); }
lastargv() { tail -n 1 "$RR/ctl/argv.log"; }
rlog_reset() { cp -- "$RR/log.header" "$RLOG"; }
lline() { printf '%s apk arm64-v8a %s %s %s 2026-11-27T00:00:00Z %s\n' "$@"; }   # CODE VERSION TAG COMMIT CERT
partials() { find "$1" -maxdepth 1 -name '.Platurum-*' 2>/dev/null | wc -l; }
logs() { : > "$RR/logs/$1"; echo "$RR/logs/$1"; }
inerr() { grep -cxF -- "$2" "$T/io/$1.err"; }
inout() { grep -cxF -- "$2" "$T/io/$1.out"; }
RO="$RR/roots"

# ---------- R17 (O3): the token (ykcs11) path, against header-only logs (working tree and platurum tip: no data line, so D10
# cannot refuse before the prompt) ----------
br
rr_nott r17a v0.1.0 --key-dir "$RR/keys/kt" --out-root "$RO/r17a"
ok_eq R17a "ykcs11 without a terminal: exit code, the refusal, no build, no container, no root" \
    "$RC $(inerr r17a 'release-tag: refused: the token run asks you to insert the token: it needs a terminal') $(dB) $(dS) $(absent "$RO/r17a")" "1 1 0 0 absent"
PROMPT='release-tag: insert the token, then press Enter (nothing is typed here; the PIN comes from the PIN file) '
PCSC_LINE="release-key: refused: no PC/SC daemon answers in $RR/pq/pcscd (no socket): install and start pcscd (README \"The token\")"
br
rr_tty r17b "insert the token, then press Enter=$RR/enter" -- v0.1.0 --key-dir "$RR/keys/kt" --out-root "$RO/r17b" --pcscd-dir "$RR/pq/pcscd"
TS17=$(tr -d '\r' < "$T/tty/r17b.typescript")
ok_eq R17b "ykcs11, Enter at the prompt, no pcscd: exit code, the prompt once, release-key's own refusal, both builds, nothing placed, log unchanged, no marker" \
    "$RC $(grep -cF -- "$PROMPT" <<<"$TS17") $(grep -cxF -- "$PCSC_LINE" <<<"$TS17") $(grep -cxF 'release-tag: FAILED at step sign (exit 1): release-key.sh sign --token' <<<"$TS17") $(dB) $(absent "$RO/r17b/Platurum-0.1.0") $(partials "$RO/r17b") $(cmp -s "$RLOG" "$RR/log.header" && echo same) $(absent "$RO/r17b/.pin-refused")" \
    "1 1 1 1 2 absent 0 same absent"
br
rr_tty r17c "insert the token, then press Enter=$T/pins/right.pin" "release-tag: nothing is typed here=$RR/enter" -- \
    v0.1.0 --key-dir "$RR/keys/kt" --out-root "$RO/r17c" --pcscd-dir "$RR/pq/pcscd"
TS17=$(tr -d '\r' < "$T/tty/r17c.typescript")
ok_eq R17c "a PIN typed at the insert prompt: exit code, two prompts, the 'nothing is typed here' line once, release-key's own refusal, the PIN not in the typescript" \
    "$RC $(grep -cF -- "$PROMPT" <<<"$TS17") $(grep -cxF 'release-tag: nothing is typed here; the PIN comes from the PIN file' <<<"$TS17") $(grep -cxF -- "$PCSC_LINE" <<<"$TS17") $(grep -cF -f "$T/pins/right.pin" "$T/tty/r17c.typescript")" \
    "1 2 1 1 0"

# R17d (BR-240, review B's mutation -lt 3 → -lt 300): text typed three times at the insert prompt (here, while the
# repository's logs hold no line: a ykcs11 run is a real one)
printf 'x\n' > "$RR/text"
br
rr_tty r17d "insert the token, then press Enter=$RR/text" "release-tag: nothing is typed here=$RR/text" "release-tag: nothing is typed here=$RR/text" -- \
    v0.1.0 --key-dir "$RR/keys/kt" --out-root "$RO/r17d" --pcscd-dir "$RR/pq/pcscd"
TS17=$(tr -d '\r' < "$T/tty/r17d.typescript")
ok_eq R17d "three texts at the insert prompt: exit code, three prompts, the refusal, both builds, no token container, nothing placed, no staging" \
    "$RC $(grep -cF -- "$PROMPT" <<<"$TS17") $(grep -cxF 'release-tag: refused: text was typed at the insert prompt 3 times; nothing was signed' <<<"$TS17") $(dB) $(dT) $(absent "$RO/r17d/Platurum-0.1.0") $(partials "$RO/r17d")" \
    "1 3 1 2 0 absent 0"

# ---------- R11b: keystore rehearsal with the password typed (before $MK's certificate is on the repository log) ----------
br
rr_tty r11b "Password for key 'developer': =$MK/developer.password" -- v0.1.0 --sign-with keystore --key-dir "$RR/keys/ktty" \
    --codes-log "$(logs l11)" --out-root "$RO/r11"
ok_eq R11b "keystore rehearsal, typed password: exit code, the OK line, signer \$MK developer (own apksigner), own log both lines" \
    "$RC $(tr -d '\r' < "$T/tty/r11b.typescript" | grep -cxF "release-tag: OK: $RO/r11/Platurum-0.1.0") $(apk_digest "$(apk_view "$RO/r11/Platurum-0.1.0/Platurum-0.1.0-arm64-v8a.apk")") $(wc -l < "$RR/logs/l11")" \
    "0 1 $DM 2"

# ---------- R24, R16: rehearsal and root rules, all refused before any build or container ----------
ln -s -- "$T/home/platurum-releases" "$RR/defroot-link"
ln -s -- "$T/home/.local/share/platurum-release" "$RR/defkeys-link"
ln -s -- "$RLOG" "$RR/repolog-link"
mkdir -m 775 "$RO/gw"
r24() {   # r24 CELL ID LINE WHAT ARGS...: refused before the build: exit code, the line, no build, no container
    local cell=$1 id=$2 line=$3 what=$4; shift 4
    br; rr "$id" "$@"
    ok_eq "$cell" "$what: exit code, the line, no build, no container" "$RC $(inerr "$id" "$line") $(dB) $(dS)" "1 1 0 0"
}
r24 R24a r24a 'release-tag: refused: a rehearsal needs --out-root (not the default release root)' "softhsm without --out-root" \
    v0.1.0 "${REH[@]}" --codes-log "$(logs l-r24a)" --key-dir "$RR/keys/kt"
r24 R24b r24b "release-tag: refused: a rehearsal root may not be the default release root or inside it: $RR/defroot-link" \
    "--out-root = the default root through a symlink" v0.1.0 "${REH[@]}" --codes-log "$(logs l-r24b)" --key-dir "$RR/keys/kt" --out-root "$RR/defroot-link"
r24 R24c r24c1 'release-tag: refused: a rehearsal needs --key-dir (not the default key directory)' "softhsm without --key-dir" \
    v0.1.0 "${REH[@]}" --codes-log "$(logs l-r24c1)" --out-root "$RO/r24"
r24 R24c r24c2 "release-tag: refused: a rehearsal may not use the default key directory: $RR/defkeys-link" \
    "--key-dir = the default key directory through a symlink" v0.1.0 "${REH[@]}" --codes-log "$(logs l-r24c2)" --out-root "$RO/r24" --key-dir "$RR/defkeys-link"
r24 R24f r24f "release-tag: refused: a rehearsal root may not be the default release root or inside it: $T/home/platurum-releases/sub" \
    "rehearsal root inside the default root" v0.1.0 "${REH[@]}" --codes-log "$(logs l-r24f)" --key-dir "$RR/keys/kt" --out-root "$T/home/platurum-releases/sub"
r24 R24g r24g "release-tag: refused: a rehearsal root may not contain the default release root: $T/home" \
    "rehearsal root = HOME (contains the default root)" v0.1.0 "${REH[@]}" --codes-log "$(logs l-r24g)" --key-dir "$RR/keys/kt" --out-root "$T/home"
mkdir -p "$RO/r24d/Platurum-0.0.5" "$RO/r24e/Platurum-0.0.5"
printf 'versionCode: 53\nrehearsal: yes\n' > "$RO/r24d/Platurum-0.0.5/manifest.txt"
printf 'versionCode: 53\nrehearsal: no\n' > "$RO/r24e/Platurum-0.0.5/manifest.txt"
r24 R24d r24d "release-tag: refused: $RO/r24d/Platurum-0.0.5/manifest.txt has rehearsal: yes; this run (rehearsal: no) may not share its root" \
    "real run into a root holding a rehearsal" v0.1.0 --sign-with keystore --key-dir "$RR/keys/kk" --out-root "$RO/r24d"
r24 R24e r24e "release-tag: refused: $RO/r24e/Platurum-0.0.5/manifest.txt has rehearsal: no; this run (rehearsal: yes) may not share its root" \
    "rehearsal into a root holding a real release" v0.1.0 "${REH[@]}" --codes-log "$(logs l-r24e)" --key-dir "$RR/keys/kt" --out-root "$RO/r24e"
r24 R16a r16a "release-tag: refused: $RREPO/sub is inside a git work tree ($RREPO)" "root inside a git work tree" \
    v0.1.0 "${REH[@]}" --codes-log "$(logs l-r16a)" --key-dir "$RR/keys/kt" --out-root "$RREPO/sub"
r24 R16b r16b "release-tag: refused: $RR/st/r is inside a Syncthing folder ($RR/st)" "root inside a Syncthing folder" \
    v0.1.0 "${REH[@]}" --codes-log "$(logs l-r16b)" --key-dir "$RR/keys/kt" --out-root "$RR/st/r"
r24 R16f r16f "release-tag: refused: the release root /usr/share/doc is not owned by uid $(id -u)" "root owned by another uid (/usr/share/doc)" \
    v0.1.0 "${REH[@]}" --codes-log "$(logs l-r16f)" --key-dir "$RR/keys/kt" --out-root /usr/share/doc
r24 R16g r16g "release-tag: refused: the release root $RO/gw is writable by group or others" "group-writable root" \
    v0.1.0 "${REH[@]}" --codes-log "$(logs l-r16g)" --key-dir "$RR/keys/kt" --out-root "$RO/gw"
RK_ENV=(HOME=)
r24 R16h r16h 'release-tag: refused: HOME is empty: give --out-root' "HOME empty, real run without --out-root" \
    v0.1.0 --sign-with keystore --key-dir "$RR/keys/kk"
r24 R16c r16c 'release-tag: refused: --module softhsm is a rehearsal: give it its own --codes-log, --out-root and --key-dir' \
    "softhsm with the repository's log" v0.1.0 "${REH[@]}" --key-dir "$RR/keys/kt" --out-root "$RO/r16c"
r24 R16d r16d 'release-tag: refused: --module softhsm is a rehearsal: give it its own --codes-log, --out-root and --key-dir' \
    "softhsm with the repository's log through a symlink" v0.1.0 "${REH[@]}" --codes-log "$RR/repolog-link" --key-dir "$RR/keys/kt" --out-root "$RO/r16d"
r24 R16e r16e "release-tag: refused: a run with the token (ykcs11) logs into the repository's codes log; --codes-log is for rehearsals" \
    "ykcs11 with a rehearsal log" v0.1.0 --codes-log "$(logs l-r16e)" --key-dir "$RR/keys/kt" --out-root "$RO/r16e"
r24 R16j r16j 'release-tag: refused: --arch x86_64 is a rehearsal: give it its own --codes-log, --out-root and --key-dir' \
    "x86_64 with the repository's log" v0.1.0 --arch x86_64 --sign-with keystore --key-dir "$RR/keys/kk" --out-root "$RO/r16j"
# the tag rules and the log's form (R3-R5, R7), the AAB doors (R12d/e)
KK=(--sign-with keystore --key-dir "$RR/keys/kk")
r24 R3 r3 "release-tag: refused: no tag v9.9.9 in $RREPO" "missing tag" v9.9.9 "${KK[@]}" --out-root "$RO/r3"
r24 R4 r4 "release-tag: refused: v0.1.1 ($(rgit rev-parse v0.1.1)) is not on the branch platurum" "tag off the branch" v0.1.1 "${KK[@]}" --out-root "$RO/r4"
r24 R5 r5 "release-tag: refused: v0.1.3 names version 0.1.3, its commit carries PLATURUM_VERSION '0.1.2'" "version mismatch" v0.1.3 "${KK[@]}" --out-root "$RO/r5"
r24 R5b r5b "release-tag: refused: TAG must be vMAJOR.MINOR.PATCH, got 'v01.0.0'" "malformed tag" v01.0.0 "${KK[@]}" --out-root "$RO/r5"
# R40a/b (BR-256, design whats-new v2 8.6): a version above 1.0.0 is tagged only with release notes complete for it
# (en.txt and a file per locale/po language, the commit's own check.py on the commit's own files), refused before
# any build. R40a: a commit of 1.0.2 without contrib/platurum/release-notes; R40b: a commit of 1.0.1 with the draft
# (en.txt and ru_RU.txt) and the 34 language names of the product's locale/po (empty files: only their names count)
ver 1.0.2; rgit commit -qam c6; rgit tag v1.0.2
r24 R40a r40a "release-tag: refused: release notes of 1.0.2: no contrib/platurum/release-notes in v1.0.2 ($(rgit rev-parse v1.0.2))" \
    "1.0.2 without release notes" v1.0.2 "${KK[@]}" --out-root "$RO/r40"
# R40c: the floor 1.0.0 itself (its commit without release notes, as the real v1.0.0) passes the notes step: the run
# goes on to the codes log, refused there as R7a (a rehearsal log that does not exist)
ver 1.0.0; rgit commit -qam c6b; rgit tag v1.0.0
r24 R40c r40c "release-tag: refused: the codes log does not exist: $RR/logs/none (an empty file is an empty log)" \
    "1.0.0 passes the notes step" v1.0.0 "${REH[@]}" --codes-log "$RR/logs/none" --key-dir "$RR/keys/kt" --out-root "$RO/r40"
mkdir -p "$RREPO/contrib/platurum/release-notes/1.0.1" "$RREPO/contrib/platurum/locale/po"
cp -- "$REPO/contrib/platurum/release-notes/check.py" "$RREPO/contrib/platurum/release-notes/"
printf '\342\200\242 One.\n\342\200\242 Two.\n\342\200\242 Three.\n' > "$RREPO/contrib/platurum/release-notes/1.0.1/en.txt"
cp -- "$RREPO/contrib/platurum/release-notes/1.0.1/en.txt" "$RREPO/contrib/platurum/release-notes/1.0.1/ru_RU.txt"
for p in "$REPO"/contrib/platurum/locale/po/*.po; do : > "$RREPO/contrib/platurum/locale/po/${p##*/}"; done
ver 1.0.1; rgit add -A; rgit commit -qm c7; rgit tag v1.0.1
r24 R40b r40b "release-tag: refused: release notes of 1.0.1: missing ar_SA, bg_BG, cs_CZ, da_DK, de_DE, el_GR, eo_UY, es_ES, fa_IR, fr_FR, hu_HU, hy_AM, id_ID, it_IT, ja_JP, ky_KG, lv_LV, nb_NO, nl_NL, pl_PL, pt_BR, pt_PT, ro_RO, sk_SK, sl_SI, sv_SE, ta_IN, th_TH, tr_TR, uk_UA, vi_VN, zh_CN, zh_TW" \
    "1.0.1 with the draft of two files" v1.0.1 "${KK[@]}" --out-root "$RO/r40"
r24 R7a r7a "release-tag: refused: the codes log does not exist: $RR/logs/none (an empty file is an empty log)" "rehearsal log absent" \
    v0.1.0 "${REH[@]}" --codes-log "$RR/logs/none" --key-dir "$RR/keys/kt" --out-root "$RO/r7"
printf '1003 apk arm64-v8a 0.1.0 v0.1.0 %s 2026-11-27T00:00:00Z\n' "$C1" > "$RR/logs/l7b"
printf '01003 apk arm64-v8a 0.1.0 v0.1.0 %s 2026-11-27T00:00:00Z %s\n' "$C1" "$DA" > "$RR/logs/l7c"
printf '# header\n1O03 apk arm64-v8a 0.1.0 v0.1.0 %s 2026-11-27T00:00:00Z %s\n' "$C1" "$DA" > "$RR/logs/l7d"
printf '1003 apk arm64-v8a 0.1.0 v0.1.0 %s 2026-11-27T00:00:00Z %s' "$C1" "$DA" > "$RR/logs/l7e"
# R7b-d (A1, plan v2 E3c): a malformed line is named by its number, its text never printed
r24 R7b r7b "release-tag: refused: the codes log $RR/logs/l7b line 1 is malformed (the line is not printed)" "7 fields" \
    v0.1.0 "${REH[@]}" --codes-log "$RR/logs/l7b" --key-dir "$RR/keys/kt" --out-root "$RO/r7"
r24 R7c r7c "release-tag: refused: the codes log $RR/logs/l7c line 1 is malformed (the line is not printed)" "a leading zero" \
    v0.1.0 "${REH[@]}" --codes-log "$RR/logs/l7c" --key-dir "$RR/keys/kt" --out-root "$RO/r7"
r24 R7d r7d "release-tag: refused: the codes log $RR/logs/l7d line 2 is malformed (the line is not printed)" "a letter in the code" \
    v0.1.0 "${REH[@]}" --codes-log "$RR/logs/l7d" --key-dir "$RR/keys/kt" --out-root "$RO/r7"
# (BR-534: the commit alone is no longer the mark — the smoke gate's line names the tag's commit on every run it lets
# through; the mark is the text each of the three lines carries around it: "<commit> <date>")
ok_eq R7f "R7b-d: no output of the three runs holds their lines' text (the commit and the date on each line, own grep)" \
    "$(cat -- "$T"/io/r7b.out "$T"/io/r7b.err "$T"/io/r7c.out "$T"/io/r7c.err "$T"/io/r7d.out "$T"/io/r7d.err | grep -cF -- "$C1 2026-11-27T00:00:00Z")" 0
r24 R7e r7e "release-tag: refused: the codes log $RR/logs/l7e does not end with a newline" "no final newline" \
    v0.1.0 "${REH[@]}" --codes-log "$RR/logs/l7e" --key-dir "$RR/keys/kt" --out-root "$RO/r7"
# R7g-R7k (A1): a codes log that is a key file is refused before it is read (it would also be appended to): by its name,
# by the name it resolves to, inside the key directory, or one of the key directory's files under another name
r7key() {   # r7key CELL ID LINE WHAT FILE ARGS...: as r24, then: no password or PIN in the run's output, FILE unchanged
    local cell=$1 id=$2 line=$3 what=$4 f=$5 s0; shift 5
    s0=$(stat -L -c '%s %.9Y' -- "$f")
    r24 "$cell" "$id" "$line" "$what" "$@"
    ok_eq "$cell" "$what: no password or PIN in the run's stdout and stderr, the file unchanged (size, mtime)" \
        "$(hits_in "$T/io/$id.out" "$T/io/$id.err") $([ "$(stat -L -c '%s %.9Y' -- "$f")" = "$s0" ] && echo same)" "0 same"
}
r7key R7g r7g "release-tag: refused: the codes log $TP is named like a key file (*.token-pin, *.password, *.p12; resolved: $TP); it is not read" \
    "--codes-log = the fixture's token PIN file" "$TP" v0.1.0 "${REH[@]}" --codes-log "$TP" --key-dir "$RR/keys/kt" --out-root "$RO/r7"
r7key R7h r7h "release-tag: refused: the codes log $MK/developer.password is named like a key file (*.token-pin, *.password, *.p12; resolved: $MK/developer.password); it is not read" \
    "--codes-log = the fixture's password file" "$MK/developer.password" v0.1.0 "${REH[@]}" --codes-log "$MK/developer.password" --key-dir "$RR/keys/kt" --out-root "$RO/r7"
ln -s -- "$TP" "$RR/logs/pin-codes"
r7key R7i r7i "release-tag: refused: the codes log $RR/logs/pin-codes is named like a key file (*.token-pin, *.password, *.p12; resolved: $TP); it is not read" \
    "--codes-log = a link named pin-codes to the token PIN file" "$TP" v0.1.0 "${REH[@]}" --codes-log "$RR/logs/pin-codes" --key-dir "$RR/keys/kt" --out-root "$RO/r7"
r7key R7j r7j "release-tag: refused: the codes log $RR/keys/ktl/codes is inside the key directory $RR/keys/ktl; it is not read" \
    "--codes-log = a plain file inside the key directory" "$RR/keys/ktl/codes" v0.1.0 "${REH[@]}" --codes-log "$RR/keys/ktl/codes" --key-dir "$RR/keys/ktl" --out-root "$RO/r7"
r7key R7k r7k "release-tag: refused: the codes log $T/pins/wrong.file is the key directory's developer.token-pin; it is not read" \
    "--codes-log = the target of the key directory's PIN link (no key name)" "$T/pins/wrong.file" \
    v0.1.0 --module softhsm --softhsm-dir "$H/rtw2" --codes-log "$T/pins/wrong.file" --key-dir "$RR/keys/ktw2" --out-root "$RO/r7"
# R16k, R16l (A5): a rehearsal's log is never a tracked log; R16m (A7): a key file is checked as resolved too
GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git init -q "$RR/ogit"; : > "$RR/ogit/codes"
r24 R16k r16k "release-tag: refused: the rehearsal's codes log $RR/ogit/codes is inside a git work tree ($RR/ogit)" "a rehearsal log inside another git work tree" \
    v0.1.0 "${REH[@]}" --codes-log "$RR/ogit/codes" --key-dir "$RR/keys/kt" --out-root "$RO/r16k"
ln -- "$RLOG" "$RR/logs/hardlink"
r24 R16l r16l "release-tag: refused: the codes log $RR/logs/hardlink is the repository's codes log under another name (a hard link)" "a hard link to the repository's log" \
    v0.1.0 "${REH[@]}" --codes-log "$RR/logs/hardlink" --key-dir "$RR/keys/kt" --out-root "$RO/r16l"
rm -f -- "$RR/logs/hardlink"
printf '%s\n' "$PIN_ID" > "$RR/c:d/developer.image-id"
r24 R16m r16m "release-tag: refused: path contains ':' or ',': $RR/c:d/developer.cert-sha256" "the developer certificate file through a link to a path with ':' (its pin next to it)" \
    v0.1.0 --sign-with keystore --key-dir "$RR/keys/kcolon" --out-root "$RO/r16m"

# ---------- RG (BR-534): no green emulator smoke of the tag's commit, no release — refused first, the command named ----------
# v0.2.0 (C5): its harness has S1-S3 (RG0). Each cell makes C5's evidence itself (EMU_FILL=0); the other commits keep
# their green fill (a green smoke of ANOTHER commit is beside every cell). The expected lines are written here.
emu_fill; EMU_FILL=0; G9=${C5:0:9}
rg_clear() { rm -rf -- "$EV/$G9"-*; }
GREF="release-tag: refused: no green emulator smoke of $C5 covering S1-S3 in $EV; run make -C contrib/platurum/emulator smoke REF=$C5 (in the background), then this command again"
RGLOG=$(sha256sum < "$RLOG")
# rg CELL ID WHAT EXPECTED-STDERR ARGS...: refused at the gate: exit code, stderr exactly, no build, no container, no
# token, no root, the repository's codes log unchanged
rg() {
    local cell=$1 id=$2 what=$3 want=$4; shift 4
    br; rr "$id" "$@"
    ok_eq "$cell" "$what: exit code, stderr (exactly), no build, no container, no token, no root, the codes log unchanged" \
        "$RC|$(cat "$T/io/$id.err")|$(dB) $(dS) $(dT) $(absent "$RO/$id") $([ "$(sha256sum < "$RLOG")" = "$RGLOG" ] && echo same)" \
        "1|$want|0 0 0 absent same"
}
RGREH=("${REH[@]}" --codes-log "$RR/logs/none" --key-dir "$RR/keys/kt")
rg_clear
ok_eq RG "fixture: no evidence of $G9, a green smoke of v0.1.0's commit beside it (the fill)" \
    "$(ls -d "$EV/$G9"-* 2>/dev/null | wc -l) $(python3 -I -c 'import json, sys; v = json.load(open(sys.argv[1])); print(v["ref"] == sys.argv[2], v["target"], v["result"], len(v["scenarios"]))' "$EV/${C1:0:9}-fill-smoke/verdict.json" "$C1")" \
    "0 True smoke green 3"
rg RG1 rg1 "a REAL run (keystore, the repository's log), no evidence of the commit (a green smoke of another commit only)" "$GREF" \
    v0.2.0 "${KK[@]}" --out-root "$RO/rg1"
rg RG1b rg1b "a rehearsal (softhsm, its own log, here absent: the gate comes first), no evidence of the commit" "$GREF" \
    v0.2.0 "${RGREH[@]}" --out-root "$RO/rg1b"
# RG1c/RG1d: each mode of SIGN alone is gated too (RG1 is SIGN=both): a REAL run of --sign aab (the upload key file
# only: no --sign-with, which --sign aab refuses before the gate) and of --sign apk, no evidence of the commit
rg RG1c rg1c "a REAL run of --sign aab (the repository's log), no evidence of the commit" "$GREF" \
    v0.2.0 --sign aab --key-dir "$RR/keys/kk" --out-root "$RO/rg1c"
rg RG1d rg1d "a REAL run of --sign apk (keystore, the repository's log), no evidence of the commit" "$GREF" \
    v0.2.0 --sign apk "${KK[@]}" --out-root "$RO/rg1d"
rg_clear; emu_verdict "$G9-20261201-000001-prove" "$C5" prove green 0 S1
rg RG2 rg2 "a green prove only" "$GREF
release-tag:   $G9-20261201-000001-prove: target prove, not smoke" v0.2.0 "${RGREH[@]}" --out-root "$RO/rg2"
rg_clear; emu_verdict "$G9-20261201-000002-smoke" "$C5" smoke red 1 S1 S2=red S3
rg RG3 rg3 "a red smoke only" "$GREF
release-tag:   $G9-20261201-000002-smoke: result red (exit 1); not green: S2 red" v0.2.0 "${RGREH[@]}" --out-root "$RO/rg3"
rg_clear; emu_verdict "$G9-20261201-000003-smoke" "$C5" smoke green 0 S1
rg RG4 rg4 "a green smoke narrowed by ONLY=S1 only" "$GREF
release-tag:   $G9-20261201-000003-smoke: S2-S3 not run (a smoke narrowed by ONLY=)" v0.2.0 "${RGREH[@]}" --out-root "$RO/rg4"
rg_clear; emu_verdict "$G9-20261201-000004-smoke" "$C1" smoke green 0 S1 S2 S3
rg RG5 rg5 "a green full smoke of ANOTHER commit (v0.1.0's) in a folder named for this one" "$GREF
release-tag:   $G9-20261201-000004-smoke: its ref is '$C1', not $C5" v0.2.0 "${RGREH[@]}" --out-root "$RO/rg5"
rg_clear; NOSTAND=1 emu_verdict "$G9-20261201-000005-smoke" "$C5" smoke green 0 S1 S2 S3
rg RG6 rg6 "a green full smoke the harness's own validation refuses (no harness.stand)" "$GREF
release-tag:   $G9-20261201-000005-smoke: rejected by emu.py verdict: harness.stand missing" v0.2.0 "${RGREH[@]}" --out-root "$RO/rg6"
rg_clear; mkdir -p "$EV/$G9-20261201-000006-smoke"
rg RG8 rg8 "--finish (it spends the APK's code): no evidence, an interrupted run" "$GREF
release-tag:   $G9-20261201-000006-smoke: no verdict.json (an interrupted run)" v0.2.0 --finish "$RR/ctl/in.apk" --codes-log "$(logs lrg8)" --key-dir "$RR/keys/kk" --out-root "$RO/rg8"
# RG7: everything above at once, one line each in name order, then a green full smoke beside them: let through
rg_clear
emu_verdict "$G9-20261201-000001-prove" "$C5" prove green 0 S1
emu_verdict "$G9-20261201-000002-smoke" "$C5" smoke red 1 S1 S2=red S3
emu_verdict "$G9-20261201-000003-smoke" "$C5" smoke green 0 S1
emu_verdict "$G9-20261201-000004-smoke" "$C1" smoke green 0 S1 S2 S3
NOSTAND=1 emu_verdict "$G9-20261201-000005-smoke" "$C5" smoke green 0 S1 S2 S3
mkdir -p "$EV/$G9-20261201-000006-smoke"
rg RG7a rg7a "every refused kind together: one line each, in name order" "$GREF
release-tag:   $G9-20261201-000001-prove: target prove, not smoke
release-tag:   $G9-20261201-000002-smoke: result red (exit 1); not green: S2 red
release-tag:   $G9-20261201-000003-smoke: S2-S3 not run (a smoke narrowed by ONLY=)
release-tag:   $G9-20261201-000004-smoke: its ref is '$C1', not $C5
release-tag:   $G9-20261201-000005-smoke: rejected by emu.py verdict: harness.stand missing
release-tag:   $G9-20261201-000006-smoke: no verdict.json (an interrupted run)" v0.2.0 "${RGREH[@]}" --out-root "$RO/rg7a"
emu_verdict "$G9-20261201-000007-smoke" "$C5" smoke green 0 S1 S2 S3
br; rr rg7b v0.2.0 "${RGREH[@]}" --out-root "$RO/rg7b"
ok_eq RG7b "a green full smoke of the commit beside them: exit code, the gate's line naming it (stdout), the NEXT step's refusal (the rehearsal's absent codes log, as R7a) as before this gate, no build" \
    "$RC $(inout rg7b "release-tag: emulator: green smoke of $C5 (S1-S3): $EV/$G9-20261201-000007-smoke") $(inerr rg7b "release-tag: refused: the codes log does not exist: $RR/logs/none (an empty file is an empty log)") $(dB)" \
    "1 1 1 0"
# RG10 (BR-553): a smoke of several sessions, its parts judged together (each refusal alone: tests/test_android_emulator_
# harness.py TestSmokeGateParts). Every refused kind at once, one line each; then a whole green run beside them
rg_clear
P=S1+S2,S3
emu_part "$G9-20261211-000001-smoke" 1 "$C5" r1 $P -- S1 S2
emu_part "$G9-20261211-000002-smoke" 1 "$C5" r2 $P -- S1 S2; mkdir "$EV/$G9-20261211-000002-smoke/part-2"
emu_part "$G9-20261211-000003-smoke" 1 "$C5" r3 $P result=red exit=1 -- S1 S2=red; emu_part "$G9-20261211-000003-smoke" 2 "$C5" r3 $P -- S3
emu_part "$G9-20261211-000004-smoke" 1 "$C5" r4 $P -- S1 S2; emu_part "$G9-20261211-000004-smoke" 2 "$C5" other $P -- S3
emu_part "$G9-20261211-000005-smoke" 1 "$C5" r5 $P -- S1 S2; emu_part "$G9-20261211-000005-smoke" 2 "$C5" r5 $P apk=f -- S3
emu_part "$G9-20261211-000006-smoke" 1 "$C5" r6 $P -- S1 S2; emu_part "$G9-20261211-000006-smoke" 1 "$C5" r6 $P dir=part-2 -- S1 S2
emu_part "$G9-20261211-000007-smoke" 1 "$C5" r7 S1+S2 only=1 -- S1 S2
emu_part "$G9-20261211-000008-smoke" 1 "$C5" r8 S3 only=1 -- S3
emu_part "$G9-20261211-000009-smoke" 1 "$C5" r9 $P only=1 -- S1 S2; emu_part "$G9-20261211-000009-smoke" 2 "$C5" r9 $P only=1 -- S3
emu_part "$G9-20261211-000010-smoke" 1 "$C5" r10 S1+S2 -- S1 S2; emu_part "$G9-20261211-000010-smoke" 2 "$C5" r10 S1+S2 -- S3
RG10="$GREF
release-tag:   $G9-20261211-000001-smoke: part-2 of 2 is missing; S3 not run
release-tag:   $G9-20261211-000002-smoke: part-2: no verdict.json (an interrupted run); S3 not run
release-tag:   $G9-20261211-000003-smoke: part-1: result red (exit 1); part-1: not green: S2 red
release-tag:   $G9-20261211-000004-smoke: its parts differ in the run
release-tag:   $G9-20261211-000005-smoke: its parts differ in the APK
release-tag:   $G9-20261211-000006-smoke: part-2: it is part 1 of its run; S3 not run
release-tag:   $G9-20261211-000007-smoke: a smoke narrowed by ONLY=; S3 not run
release-tag:   $G9-20261211-000008-smoke: a smoke narrowed by ONLY=; S1-S2 not run
release-tag:   $G9-20261211-000009-smoke: a smoke narrowed by ONLY=
release-tag:   $G9-20261211-000010-smoke: part-2: ran S3, not its session of the division; part-2: the run has 1 part(s)"
rg RG10a rg10a "runs of several sessions, every refused kind together: one line each" "$RG10" v0.2.0 "${RGREH[@]}" --out-root "$RO/rg10a"
rg RG10b rg10b "the same for --finish (it spends the APK's code)" "$RG10" v0.2.0 --finish "$RR/ctl/in.apk" --codes-log "$(logs lrg10)" --key-dir "$RR/keys/kk" --out-root "$RO/rg10b"
emu_part "$G9-20261211-000011-smoke" 1 "$C5" r11 $P -- S1 S2; emu_part "$G9-20261211-000011-smoke" 2 "$C5" r11 $P -- S3
br; rr rg10c v0.2.0 "${RGREH[@]}" --out-root "$RO/rg10c"
ok_eq RG10c "a whole green run of two sessions beside them: exit code, the gate's line naming it (stdout), the NEXT step's refusal as in RG7b, no build" \
    "$RC $(inout rg10c "release-tag: emulator: green smoke of $C5 (S1-S3): $EV/$G9-20261211-000011-smoke") $(inerr rg10c "release-tag: refused: the codes log does not exist: $RR/logs/none (an empty file is an empty log)") $(dB)" \
    "1 1 1 0"
# RG9: --export is not gated (it builds, signs, logs and places nothing): with no evidence it is refused by its OWN rule
rg_clear
br; rr rg9 v0.2.0 --export "$RR/st/rg9" --codes-log "$(logs lrg9)" --out-root "$RO/rg9"
ok_eq RG9 "--export, no evidence: exit code, its own refusal (no kept APK), not the gate's, no build" \
    "$RC|$(cat "$T/io/rg9.err")|$(grep -c 'emulator' "$T/io/rg9.out" "$T/io/rg9.err" | cut -d: -f2 | tr '\n' ' ')$(dB)" \
    "1|release-tag: refused: no unsigned APK of v0.2.0 is kept in $RO/rg9/.pending/Platurum-0.2.0-apk; make release TAG=v0.2.0 SIGN=aab keeps one (or sign the website APK on this computer: SIGN=apk)|0 0 0"
rg_clear; EMU_FILL=1

# ---------- R1: a real release (keystore, the repository's log): the APK and the AAB (BR-182) ----------
br
rr r1 v0.1.0 "${KK[@]}" --out-root "$RO/real"
F1="$RO/real/Platurum-0.1.0"
VIEW_R1=$(apk_view "$F1/Platurum-0.1.0-arm64-v8a.apk")
ok_eq R1 "real run: exit code, the OK line, the AAB line (R13), the commit hint" \
    "$RC $(inout r1 "release-tag: OK: $F1") $(inout r1 'release-tag: AAB: Platurum-0.1.0.aab signed with the upload key') $(inout r1 "release-tag: commit the new lines of $RLOGREL (git add $RLOGREL && git commit)")" "0 1 1 1"
ok_eq R1 "the release directory: its files and modes, nothing else, no staging left" \
    "$(stat -c %a -- "$F1") $(cd "$F1" && stat -c '%n %a' -- * | LC_ALL=C sort | tr '\n' ' ')$(partials "$RO/real")" \
    "755 Platurum-0.1.0-arm64-v8a.apk 644 Platurum-0.1.0.aab 644 SHA256SUMS 644 developer-cert-sha256.txt 644 manifest.txt 644 0"
ok_eq R1 "own apksigner: v2+v3, no v1, one signer = \$MK developer (own keytool)" \
    "$(grep -E '^(Verified using v[123] scheme|Number of signers)' <<<"$VIEW_R1" | sed 's/ (.*)//' | tr '\n' '|') $(apk_digest "$VIEW_R1")" \
    "Verified using v1 scheme: false|Verified using v2 scheme: true|Verified using v3 scheme: true|Number of signers: 1| $DM"
AAB_R1=$(own_box "$F1/Platurum-0.1.0.aab:/a/x.aab:ro" -- 'rc=0; jarsigner -verify -strict /a/x.aab >/dev/null 2>&1 || rc=$?; echo "rc $rc"
    keytool -printcert -jarfile /a/x.aab' < /dev/null 2>/dev/null)
ok_eq R1 "(acceptance 3) the AAB on the real path: own jarsigner -strict exit 4, one signer = \$MK upload key (own keytool), not the developer key" \
    "$(sed -n 's/^rc //p' <<<"$AAB_R1") $(grep -c '^Signer #' <<<"$AAB_R1") $(sed -n 's/^[[:space:]]*SHA256: *//p' <<<"$AAB_R1" | tr -d ': ' | tr 'A-F' 'a-f')" "4 1 $DMU"
ok_eq R1 "own sha256sum -c of SHA256SUMS (two lines); developer-cert-sha256.txt = \$MK's digest" \
    "$(cd "$F1" && LC_ALL=C sha256sum -c SHA256SUMS 2>&1 | tr '\n' '|') $(wc -l < "$F1/SHA256SUMS") $(cat "$F1/developer-cert-sha256.txt")" \
    "Platurum-0.1.0-arm64-v8a.apk: OK|Platurum-0.1.0.aab: OK| 2 $DM"
U1=$(sed -n 's/^apk: //p' "$T/io/r1.out")
A1=$(sed -n 's/^aab: //p' "$T/io/r1.out")
M1DATE=$(sed -n 's/^date: //p' "$F1/manifest.txt")
ok_eq R1 "manifest: every line (date apart), the date's form" \
    "$(grep -v '^date: ' "$F1/manifest.txt" | tr '\n' '|') $(grep -cxE 'date: [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z' "$F1/manifest.txt")" \
    "tag: v0.1.0|commit: $C1|versionName: 0.1.0|versionCode: 1003|abi: arm64-v8a|package: app.platurum.wallet|apk: Platurum-0.1.0-arm64-v8a.apk|apk-sha256: $(sha256sum < "$F1/Platurum-0.1.0-arm64-v8a.apk" | cut -c1-64)|unsigned-apk-sha256: $(sha256sum < "$RR/ctl/in.apk" | cut -c1-64)|unsigned-build: ${U1#"$RR/area/"}|signed-with: keystore|developer-cert-sha256: $DM|rehearsal: no|aab: Platurum-0.1.0.aab|aab-sha256: $(sha256sum < "$F1/Platurum-0.1.0.aab" | cut -c1-64)|aab-versionCode: 1000|unsigned-aab-sha256: $(sha256sum < "$RR/ctl/in.aab" | cut -c1-64)|unsigned-aab-build: ${A1#"$RR/area/"}|upload-cert-sha256: $DMU| 1"
ok_eq R1 "the repository's log: the header byte-identical, two new lines (code, kind, abi, version, tag, commit, the manifest's date, \$MK's developer certificate on both)" \
    "$(head -c "$(stat -c %s "$RR/log.header")" "$RLOG" | cmp -s - "$RR/log.header" && echo same) $(tail -n +"$(( $(wc -l < "$RR/log.header") + 1 ))" "$RLOG" | tr '\n' '|')" \
    "same 1003 apk arm64-v8a 0.1.0 v0.1.0 $C1 $M1DATE $DM|1000 aab arm64-v8a 0.1.0 v0.1.0 $C1 $M1DATE $DM|"
lastargvs() { tail -n 2 "$RR/ctl/argv.log" | tr '\n' '|'; }
ok_eq R21 "the builder's argv: twice, exactly the ABI and --ref the tag's 40-hex commit, the second with --aab" "$(dB) $(lastargvs)" \
    "2 arm64-v8a --ref $C1|arm64-v8a --ref $C1 --aab|"
RLINES1=$(tail -n 2 "$RLOG")
H_F1=$(cd "$F1" && sha256sum -- *)
br
rr r2 v0.1.0 "${KK[@]}" --out-root "$RO/real"
ok_eq R2 "the same tag again: exit code, the refusal, no build, the release byte-unchanged, log unchanged" \
    "$RC $(inerr r2 "release-tag: refused: $F1 already exists; a release is never overwritten") $(dB) $(cd "$F1" && sha256sum -- * | cmp -s - <(printf '%s\n' "$H_F1") && echo same) $(tail -n 2 "$RLOG" | cmp -s - <(printf '%s\n' "$RLINES1") && echo same)" \
    "1 1 0 same same"
mkdir -p "$RO/r2b"; ln -s -- "$RR/nowhere" "$RO/r2b/Platurum-0.1.0"
r24 R2b r2b "release-tag: refused: $RO/r2b/Platurum-0.1.0 already exists; a release is never overwritten" "a symlink at the directory's name" \
    v0.1.0 "${KK[@]}" --out-root "$RO/r2b"

# ---------- R6: versionCode only grows (sources, numeric order) ----------
r24 R6a r6a 'release-tag: refused: versionCode 1003 of v0.1.0 (the APK) is not above every APK code already released (highest: 1003)' "an equal code" \
    v0.1.0 "${KK[@]}" --out-root "$RO/r6a"
lline 1013 0.1.1 v0.1.1 "$C1" "$DM" >> "$RLOG"
r24 R6b r6b 'release-tag: refused: versionCode 1003 of v0.1.0 (the APK) is not above every APK code already released (highest: 1013)' "a higher code" \
    v0.1.0 "${KK[@]}" --out-root "$RO/r6b"
rlog_reset; printf '%s\n' "$RLINES1" >> "$RLOG"; lline 10003 0.10.0 v0.10.0 "$C1" "$DM" >> "$RLOG"
r24 R6c r6c 'release-tag: refused: versionCode 2003 of v0.2.0 (the APK) is not above every APK code already released (highest: 10003)' "10003 on the log, v0.2.0 (2003: above as text)" \
    v0.2.0 "${KK[@]}" --out-root "$RO/r6c"
lline 9093 0.9.9 v0.9.9 "$C1" "$DM" >> "$RLOG"
r24 R6d r6d 'release-tag: refused: versionCode 9103 of v0.9.10 (the APK) is not above every APK code already released (highest: 10003)' "9093 and 10003 on the log, v0.9.10 (9103)" \
    v0.9.10 "${KK[@]}" --out-root "$RO/r6d"
# R6e: a stale working tree; the tip of platurum holds a higher code
rlog_reset; printf '%s\n' "$RLINES1" >> "$RLOG"; lline 5003 0.5.0 v0.5.0 "$C1" "$DM" >> "$RLOG"
rgit add "$RLOGREL"; rgit commit -qm "log with 5003"
rlog_reset; printf '%s\n' "$RLINES1" >> "$RLOG"
r24 R6e r6e 'release-tag: refused: versionCode 2003 of v0.2.0 (the APK) is not above every APK code already released (highest: 5003)' "the tip's log above the working tree's" \
    v0.2.0 "${KK[@]}" --out-root "$RO/r6e"
rgit add "$RLOGREL"; rgit commit -qm "log back to 1003"
mkdir -p "$RO/r6f/Platurum-0.3.0" "$RO/r6g/Platurum-0.0.9"
printf 'versionCode: 3003\nrehearsal: no\n' > "$RO/r6f/Platurum-0.3.0/manifest.txt"
r24 R6f r6f 'release-tag: refused: versionCode 2003 of v0.2.0 (the APK) is not above every APK code already released (highest: 3003)' "a manifest in the root above" \
    v0.2.0 "${KK[@]}" --out-root "$RO/r6f"
r24 R6g r6g "release-tag: refused: $RO/r6g/Platurum-0.0.9 is not a release directory with a manifest.txt" "a release directory without a manifest" \
    v0.2.0 "${KK[@]}" --out-root "$RO/r6g"

# ---------- R25: the certificate binding (D10, D10') ----------
r24 R25a r25a "release-tag: refused: this key ($DA) is not the key of the released codes ($DM, $RLOGREL)" "real run with another key" \
    v0.2.0 --sign-with keystore --key-dir "$RR/keys/kb" --out-root "$RO/r25a"
r24 R25b r25b "release-tag: refused: the released key may not rehearse: $DM is on the repository's codes log" "rehearsal with the released key" \
    v0.1.0 "${KK[@]}" --codes-log "$(logs l25b)" --out-root "$RO/r25b"
r24 R25d r25d "release-tag: refused: the released key may not rehearse: $DM is on the repository's codes log" "rehearsal with the released key, its digest respelled" \
    v0.1.0 --sign-with keystore --key-dir "$RR/keys/kk2" --codes-log "$(logs l25d)" --out-root "$RO/r25d"
br
rr r25c v0.2.0 --sign-with keystore --key-dir "$RR/keys/kk2" --out-root "$RO/r25c"
ok_eq R25c "real run with the released key, its digest respelled: exit code, the log's new line ends with the normalized digest, developer-cert-sha256.txt normalized" \
    "$RC $(tail -n 2 "$RLOG" | head -n 1 | sed -n "s/^2003 apk arm64-v8a 0\.2\.0 v0\.2\.0 $C5 [^ ]* //p") $(cat "$RO/r25c/Platurum-0.2.0/developer-cert-sha256.txt" 2>&1)" "0 $DM $DM"

# ---------- token rehearsals (SoftHSM): the happy path, leftovers, the AAB, failures at every step ----------
mkdir -m 755 "$RO/r6h"; mkdir -m 700 "$RO/r6h/.Platurum-0.1.0.partial.ABCDEF"
printf 'left\n' > "$RO/r6h/.Platurum-0.1.0.partial.ABCDEF/x"; printf 'loose\n' > "$RO/r6h/Platurum-0.1.0-arm64-v8a.apk"; : > "$RO/r6h/.release.lock"
# the seed through a link (fix round 1, review A finding 5): the builder gets the path release-tag resolved (R21 below)
ln -s -- "$RR/seed" "$RR/seed-link"
br
rr r6h v0.1.0 "${REH[@]}" --codes-log "$(logs l6h)" --key-dir "$RR/keys/kt" --out-root "$RO/r6h" --seed-cache "$RR/seed-link"
F6="$RO/r6h/Platurum-0.1.0"
ok_eq R6h "token rehearsal next to a loose APK, a lock file and a leftover staging: exit code, the note (R20), the leftover untouched, the loose file untouched" \
    "$RC $(inout r6h "release-tag: note: $RO/r6h/.Platurum-0.1.0.partial.ABCDEF is left by an interrupted run; it is not reused (delete it by hand)") $(cat "$RO/r6h/.Platurum-0.1.0.partial.ABCDEF/x") $(cat "$RO/r6h/Platurum-0.1.0-arm64-v8a.apk")" \
    "0 1 left loose"
ok_eq R6h "signer dev-t (own apksigner), manifest: rehearsal yes, signed with the token (softhsm); own log: 1003 and 1000 with dev-t's certificate; no tsign retry" \
    "$(apk_digest "$(apk_view "$F6/Platurum-0.1.0-arm64-v8a.apk")") $(grep -cxF 'rehearsal: yes' "$F6/manifest.txt") $(grep -cxF 'signed-with: token (softhsm)' "$F6/manifest.txt") $(cut -d' ' -f1,8 "$RR/logs/l6h" | paste -sd'|') $(dT)" \
    "$DT 1 1 1003 $DT|1000 $DT 1"
ok_eq R6h "(BR-237 D5) release-tag passes sign --token's touch prompts through to its stderr: two, in order" \
    "$(touch_lines "$T/io/r6h.err")" "TOUCH the token now (1 of 2)|TOUCH the token now (2 of 2)|"
ok_eq R21 "with --seed-cache through a link: the builder's argv, the seed resolved" "$(lastargvs)" "arm64-v8a --ref $C1 --seed-cache $RR/seed|arm64-v8a --ref $C1 --seed-cache $RR/seed --aab|"
br
rr r18 --xtrace v0.1.0 "${REH[@]}" --arch x86_64 --codes-log "$(logs l18)" --key-dir "$RR/keys/kt" --out-root "$RO/r18"
ok_eq R18 "bash -x, x86_64 rehearsal: exit code, no trace line, the x86_64 APK, its code 1004 in the manifest, 1004 and 1000 in the log" \
    "$RC $(grep -c '^+' "$T/io/r18.err") $(absent "$RO/r18/Platurum-0.1.0/Platurum-0.1.0-x86_64.apk") $(grep -cxF 'versionCode: 1004' "$RO/r18/Platurum-0.1.0/manifest.txt") $(cut -d' ' -f1-3 "$RR/logs/l18" | paste -sd'|')" \
    "0 0 present 1 1004 apk x86_64|1000 aab x86_64"
br
RLOG12=$(sha256sum < "$RLOG")
rr r12 v0.1.0 "${REH[@]}" --codes-log "$(logs l12)" --key-dir "$RR/keys/kta" --out-root "$RO/r12"
F12="$RO/r12/Platurum-0.1.0"
AAB12=$(own_box "$F12/Platurum-0.1.0.aab:/a/x.aab:ro" -- 'rc=0; jarsigner -verify -strict /a/x.aab >/dev/null 2>&1 || rc=$?; echo "rc $rc"
    keytool -printcert -jarfile /a/x.aab; unzip -Z1 /a/x.aab | grep "^META-INF/"' < /dev/null 2>/dev/null)
ok_eq R12 "token rehearsal (the AAB built by the run, BR-182): exit code, own jarsigner -strict exit 4, one signer = \$MK upload key (own keytool), the token signed only the APK" \
    "$RC $(sed -n 's/^rc //p' <<<"$AAB12") $(grep -c '^Signer #' <<<"$AAB12") $(sed -n 's/^[[:space:]]*SHA256: *//p' <<<"$AAB12" | tr -d ': ' | tr 'A-F' 'a-f') $(dT)" "0 4 1 $DMU 1"
ok_eq R12 "(M4) the META-INF entries jarsigner wrote for the alias upload (own unzip)" \
    "$(grep '^META-INF/' <<<"$AAB12" | LC_ALL=C sort | tr '\n' '|')" "META-INF/MANIFEST.MF|META-INF/UPLOAD.RSA|META-INF/UPLOAD.SF|"
ok_eq R12 "own sha256sum -c of both, the manifest's AAB lines, the entry check's line" \
    "$(cd "$F12" && LC_ALL=C sha256sum -c SHA256SUMS 2>&1 | tr '\n' '|') $(grep -E '^(aab|aab-sha256|aab-versionCode|upload-cert-sha256): ' "$F12/manifest.txt" | tr '\n' '|') $(inout r12 "aab-entries: OK $(unzip -Z1 "$RR/ctl/in.aab" | wc -l) entries")" \
    "Platurum-0.1.0-arm64-v8a.apk: OK|Platurum-0.1.0.aab: OK| aab: Platurum-0.1.0.aab|aab-sha256: $(sha256sum < "$F12/Platurum-0.1.0.aab" | cut -c1-64)|aab-versionCode: 1000|upload-cert-sha256: $DMU| 1"
ok_eq R12 "(I3) a rehearsal never writes the repository's log: own log both lines with dev-t's certificate, the repository's log byte-unchanged" \
    "$(cut -d' ' -f1,2,8 "$RR/logs/l12" | paste -sd'|') $([ "$(sha256sum < "$RLOG")" = "$RLOG12" ] && echo same)" "1003 apk $DT|1000 aab $DT same"
L12C=$(logs l12c)
: > "$RR/ctl/hook-signed-aab"
br
rr r12c v0.1.0 "${REH[@]}" --codes-log "$L12C" --key-dir "$RR/keys/kta" --out-root "$RO/r12c"
rm -f -- "$RR/ctl/hook-signed-aab"
ok_eq R12c "the builder hands back a signed bundle: exit code, release-key's refusal, the step, nothing placed, no staging, log empty" \
    "$RC $(grep -c '^release-key: refused: bundle is already signed: ' "$T/io/r12c.err") $(inerr r12c 'release-tag: FAILED at step sign the AAB (exit 1): release-key.sh sign --keystore upload') $(absent "$RO/r12c/Platurum-0.1.0") $(partials "$RO/r12c") $(wc -c < "$L12C")" \
    "1 1 1 absent 0 0"
# R8: the builder fails
: > "$RR/ctl/hook-exit"; L8=$(logs l8)
br
rr r8 v0.1.0 "${REH[@]}" --codes-log "$L8" --key-dir "$RR/keys/kt" --out-root "$RO/r8"
rm -f -- "$RR/ctl/hook-exit"
ok_eq R8 "the builder exits 1: exit code, the step, one build, no container, nothing placed, no staging, log empty" \
    "$RC $(inerr r8 'release-tag: FAILED at step build (exit 1): build-release-apk.sh') $(dB) $(dS) $(absent "$RO/r8/Platurum-0.1.0") $(partials "$RO/r8") $(wc -c < "$L8")" \
    "1 1 1 0 absent 0 0"
# R9: the builder reports another code
echo 1013 > "$RR/ctl/hook-code"
br
rr r9 v0.1.0 "${REH[@]}" --codes-log "$(logs l9)" --key-dir "$RR/keys/kt" --out-root "$RO/r9"
rm -f -- "$RR/ctl/hook-code"
ok_eq R9 "the build carries another versionCode: exit code, the check's line, no container, no staging" \
    "$RC $(grep -cF 'release-tag: FAILED at step check the build: 0 lines of Platurum-0.1.0-arm64-v8a-release-unsigned.txt match ^package: app\.platurum\.wallet  versionName: 0\.1\.0  versionCode: 1003$, expected 1' "$T/io/r9.err") $(dS) $(partials "$RO/r9")" \
    "1 1 0 0"
# R10: the token refuses the PIN; the marker; its identity (D11'); a new PIN file
L10=$(logs l10)
br
rr r10 v0.1.0 --module softhsm --softhsm-dir "$H/rtw" --codes-log "$L10" --key-dir "$RR/keys/ktw" --out-root "$RO/r10"
ok_eq R10 "wrong PIN: exit code 3, release-tag's line, one token-signing container, nothing placed, no staging, log empty" \
    "$RC $(grep -c '^release-tag: the token refused the PIN: one try was used; nothing is retried\.' "$T/io/r10.err") $(dT) $(absent "$RO/r10/Platurum-0.1.0") $(partials "$RO/r10") $(wc -c < "$L10")" \
    "3 1 1 absent 0 0"
ok_eq R10 "the marker = own LC_ALL=C stat of the resolved PIN file (device, inode, mtime with ns, size)" \
    "$(cat "$RO/r10/.pin-refused" 2>&1)" "$(LC_ALL=C stat -L -c '%d %i %.9Y %s' -- "$T/pins/wrong.file")"
ok_eq R10f "the marker's mode (own stat; A6), no temp file left" "$(stat -c %a -- "$RO/r10/.pin-refused" 2>&1) $(leftovers "$RO/r10" '.pin-refused.tmp.*')" "600 0"
PRL="release-tag: refused: the token refused the PIN in $T/pins/wrong.file in an earlier run; check the tries left (make -C contrib/platurum/release token-piv-info), remove that file and write it anew (make token-pin-file)"
br
rr r10b v0.1.0 --module softhsm --softhsm-dir "$H/rtw" --codes-log "$L10" --key-dir "$RR/keys/ktw" --out-root "$RO/r10"
ok_eq R10b "the same PIN file again: exit code, the refusal, no build, no container" "$RC $(inerr r10b "$PRL") $(dB) $(dS)" "1 1 0 0"
RK_ENV=(LC_ALL=ru_RU.utf8)
br
rr r10e v0.1.0 --module softhsm --softhsm-dir "$H/rtw" --codes-log "$L10" --key-dir "$RR/keys/ktw" --out-root "$RO/r10"
ok_eq R10e "the same PIN file under LC_ALL=ru_RU.utf8 (own stat there prints a comma): exit code, the refusal, no build" \
    "$(LC_ALL=ru_RU.utf8 stat -L -c '%.9Y' -- "$T/pins/wrong.file" | grep -c ',') $RC $(inerr r10e "$PRL") $(dB)" "1 1 1 0"
ln -sfn -- "$TP" "$RR/keys/ktw/developer.token-pin"
br
rr r10c v0.1.0 --module softhsm --softhsm-dir "$H/rtw" --codes-log "$L10" --key-dir "$RR/keys/ktw" --out-root "$RO/r10"
ok_eq R10c "a new PIN file: exit code, signed, the marker removed" \
    "$RC $(absent "$RO/r10/Platurum-0.1.0/Platurum-0.1.0-arm64-v8a.apk") $(absent "$RO/r10/.pin-refused")" "0 present absent"
ok_eq R10d "exit 1 at the build (R8) and at signing (R17b) leave no marker" "$(absent "$RO/r8/.pin-refused") $(absent "$RO/r17b/.pin-refused")" "absent absent"
# R10g (A6): the marker cannot be placed (a directory holds its name): the line says the next run is NOT refused
mkdir -m 755 "$RO/r10g" "$RO/r10g/.pin-refused"; L10G=$(logs l10g)
br
rr r10g v0.1.0 --module softhsm --softhsm-dir "$H/rtw2" --codes-log "$L10G" --key-dir "$RR/keys/ktw2" --out-root "$RO/r10g"
ok_eq R10g "wrong PIN, the marker's name taken by a directory: exit code, one token-signing container, the line naming the unwritten marker, no 'is refused' line, the directory still empty, no temp file left, log empty" \
    "$RC $(dT) $(inerr r10g "release-tag: the token refused the PIN: one try was used; nothing is retried. The marker $RO/r10g/.pin-refused could not be written, so the next run with the same PIN file is NOT refused: check the tries left (make -C contrib/platurum/release token-piv-info), remove $T/pins/wrong.file and write it anew (make token-pin-file) before running again") $(grep -c 'The next run with the same PIN file is refused' "$T/io/r10g.err") $(find "$RO/r10g/.pin-refused" -mindepth 1 | wc -l) $(leftovers "$RO/r10g" '.pin-refused.tmp.*') $(wc -c < "$L10G")" \
    "3 1 1 0 0 0 0"
# R14, R14b: the release directory appears during the build
mkdir -p "$RO/r14"; printf '%s\n' "$RO/r14/Platurum-0.1.0" s1 > "$RR/ctl/hook-mkdir"; L14=$(logs l14)
br
rr r14 v0.1.0 "${REH[@]}" --codes-log "$L14" --key-dir "$RR/keys/kt" --out-root "$RO/r14"
rm -f -- "$RR/ctl/hook-mkdir"
ok_eq R14 "a directory appears during the build: exit code, the refusal, its content unchanged, log empty, no staging" \
    "$RC $(inerr r14 "release-tag: refused: $RO/r14/Platurum-0.1.0 is not a release directory with a manifest.txt") $(ls "$RO/r14/Platurum-0.1.0" | tr '\n' ' ')$(cat "$RO/r14/Platurum-0.1.0/s1") $(wc -c < "$L14") $(partials "$RO/r14")" \
    "1 1 s1 sentinel 0 0"
mkdir -p "$RO/r14b"; printf '%s\n' "$RO/r14b/Platurum-0.1.0" > "$RR/ctl/hook-mkdir"; L14b=$(logs l14b)
br
rr r14b v0.1.0 "${REH[@]}" --codes-log "$L14b" --key-dir "$RR/keys/kt" --out-root "$RO/r14b"
rm -f -- "$RR/ctl/hook-mkdir"
ok_eq R14b "an EMPTY directory appears during the build: exit code, the refusal, still empty, log empty" \
    "$RC $(inerr r14b "release-tag: refused: $RO/r14b/Platurum-0.1.0 is not a release directory with a manifest.txt") $(find "$RO/r14b/Platurum-0.1.0" -mindepth 1 | wc -l) $(wc -c < "$L14b")" \
    "1 1 0 0"
# R15: another run logs a higher code during the build
L15=$(logs l15); { printf '%s\n' "$L15"; lline 1013 0.1.1 v0.1.1 "$C1" "$DT"; } > "$RR/ctl/hook-append"
br
rr r15 v0.1.0 "${REH[@]}" --codes-log "$L15" --key-dir "$RR/keys/kt" --out-root "$RO/r15"
rm -f -- "$RR/ctl/hook-append"
ok_eq R15 "a higher code logged during the build: exit code, the refusal at the log step, the log holds only that line, nothing placed, no staging" \
    "$RC $(inerr r15 'release-tag: refused: versionCode 1003 of v0.1.0 (the APK) is not above every APK code already released (highest: 1013)') $(wc -l < "$L15") $(cut -d' ' -f1 "$L15") $(absent "$RO/r15/Platurum-0.1.0") $(partials "$RO/r15")" \
    "1 1 1 1013 absent 0"
# R22 (R5): the tag moves during the build
printf 'v0.1.0 %s\n' "$C3" > "$RR/ctl/hook-move-tag"; L22=$(logs l22)
br
rr r22 v0.1.0 "${REH[@]}" --codes-log "$L22" --key-dir "$RR/keys/kt" --out-root "$RO/r22"
rm -f -- "$RR/ctl/hook-move-tag"
ok_eq R22 "the tag moved during the build: the builder got the original commit, exit code, the refusal, log empty, nothing placed, no staging" \
    "$(lastargvs) $RC $(inerr r22 "release-tag: refused: tag v0.1.0 moved during the run ($C1 → $C3); nothing is logged") $(wc -c < "$L22") $(absent "$RO/r22/Platurum-0.1.0") $(partials "$RO/r22")" \
    "arm64-v8a --ref $C1|arm64-v8a --ref $C1 --aab| 1 1 0 absent 0"
rgit tag -f v0.1.0 "$C1" >/dev/null 2>&1
# R23: the rename fails after the code is logged (EIO injected into rename*, as I7)
L23=$(logs l23)
RK_STRACE=(-e trace=execve,rename,renameat,renameat2 -e inject=rename,renameat,renameat2:error=EIO)
br
rr r23 v0.1.0 "${REH[@]}" --codes-log "$L23" --key-dir "$RR/keys/kt" --out-root "$RO/r23"
S23=$(find "$RO/r23" -maxdepth 1 -name '.Platurum-0.1.0.partial.*')
ok_eq R23 "the rename fails after the log: exit code, the kept staging named, its files, both codes logged, no final directory" \
    "$RC $(grep -cxF "release-tag: code 1003 is logged; the files are in $S23 (move it to $RO/r23/Platurum-0.1.0 by hand)" "$T/io/r23.err") $(find "$S23" -mindepth 1 | wc -l) $(cut -d' ' -f1 "$L23" | paste -sd' ') $(absent "$RO/r23/Platurum-0.1.0")" \
    "1 1 5 1003 1000 absent"
# R23b (A3): the next run names R23's kept staging as a logged release to move by hand, never to delete; a staging whose
# manifest is not a line of the log (another date: an unlogged run of the same code) is named for deletion
mkdir -m 755 "$RO/r23/.Platurum-0.1.0.partial.OTHER1"
sed 's/^date: .*/date: 2026-11-26T00:00:00Z/' "$S23/manifest.txt" > "$RO/r23/.Platurum-0.1.0.partial.OTHER1/manifest.txt"
br
rr r23b v0.1.0 "${REH[@]}" --codes-log "$L23" --key-dir "$RR/keys/kt" --out-root "$RO/r23"
ok_eq R23b "a re-run next to R23's staging: exit code, the note to move it, the other staging's note to delete it, the refusal of the logged code, no build, the staging's files kept" \
    "$RC $(inout r23b "release-tag: note: $S23 holds the release logged as versionCode 1003: move it to $RO/r23/Platurum-0.1.0 by hand (it is not reused)") $(inout r23b "release-tag: note: $RO/r23/.Platurum-0.1.0.partial.OTHER1 is left by an interrupted run; it is not reused (delete it by hand)") $(inerr r23b 'release-tag: refused: versionCode 1003 of v0.1.0 (the APK) is not above every APK code already released (highest: 1003)') $(dB) $(find "$S23" -mindepth 1 | wc -l)" \
    "1 1 1 1 0 5"
# R26: an mv that exits 0 without moving (older coreutils with --no-clobber)
L26=$(logs l26)
RK_ENV=("PATH=$RR/mvshim:$T/bin:/usr/local/bin:/usr/bin:/bin")
br
rr r26 v0.1.0 "${REH[@]}" --codes-log "$L26" --key-dir "$RR/keys/kt" --out-root "$RO/r26"
S26=$(find "$RO/r26" -maxdepth 1 -name '.Platurum-0.1.0.partial.*')
ok_eq R26 "mv exits 0 without moving: exit code, the post-check's line, the kept staging named, both codes logged, no final directory" \
    "$RC $(inerr r26 "release-tag: FAILED at step place: $S26 was not moved to $RO/r26/Platurum-0.1.0") $(grep -cxF "release-tag: code 1003 is logged; the files are in $S26 (move it to $RO/r26/Platurum-0.1.0 by hand)" "$T/io/r26.err") $(cut -d' ' -f1 "$L26" | paste -sd' ') $(absent "$RO/r26/Platurum-0.1.0")" \
    "1 1 1 1003 1000 absent"
# R27 (A2): SIGTERM injected at the append of the code (strace: only the log's write, -P; the bash execve kept for C4a):
# the signal is ignored for that moment, the run places the release; without that, the trap removed the logged staging
L27=$(logs l27)
RK_STRACE=(-e trace=execve,write -e signal=TERM -e inject=write:signal=TERM -P "$(PATH=/usr/local/bin:/usr/bin:/bin command -v bash)" -P "$L27")
br
rr r27 v0.1.0 "${REH[@]}" --codes-log "$L27" --key-dir "$RR/keys/kt" --out-root "$RO/r27"
ok_eq R27 "SIGTERM at the append: the log's one write and the signal in the own trace, exit code, the OK line, the release's files placed, both codes logged once, no staging" \
    "$(grep -c '^[0-9]* *write(1, "1003 apk arm64-v8a ' "$T/trace/r27.log") $(grep -c '^[0-9]* *--- SIGTERM {si_signo=SIGTERM, si_code=SI_KERNEL} ---$' "$T/trace/r27.log") $RC $(inout r27 "release-tag: OK: $RO/r27/Platurum-0.1.0") $(find "$RO/r27/Platurum-0.1.0" -mindepth 1 2>/dev/null | wc -l) $(cut -d' ' -f1 "$L27" | paste -sd' ') $(partials "$RO/r27")" \
    "1 1 0 1 5 1003 1000 0"

# ========== BR-182 / BR-243 / BR-244 / BR-240 (track aab-build): the AAB's codes, records and permissions, the seed and
# key-file guards, the stagings' notes, the locks, the record checks, the tip's log, the manifest forms, the tries ==========
# R6i: the AAB's own growth branch — a log holding only 1000 aab: the APK's 1003 is above, the AAB's 1000 is not
L6I=$(logs l6i); lline 1000 0.1.0 v0.1.0 "$C1" "$DT" | sed 's/ apk / aab /' > "$L6I"
r24 R6i r6i 'release-tag: refused: versionCode 1000 of v0.1.0 (the AAB) is not above every AAB code already released (highest: 1000)' \
    "an AAB code equal to this release's" v0.1.0 "${REH[@]}" --codes-log "$L6I" --key-dir "$RR/keys/kt" --out-root "$RO/r6i"
# R6j, R6k: the root's manifests carry the AAB's code (aab-versionCode): a source, at most one line, well-formed
mkdir -p "$RO/r6j/Platurum-0.0.9" "$RO/r6k/Platurum-0.0.9" "$RO/r6l/Platurum-0.0.9"
printf 'versionCode: 993\naab-versionCode: 2000\nrehearsal: yes\n' > "$RO/r6j/Platurum-0.0.9/manifest.txt"
printf 'versionCode: 993\naab-versionCode: 990\naab-versionCode: 990\nrehearsal: no\n' > "$RO/r6k/Platurum-0.0.9/manifest.txt"
printf 'versionCode: 993\naab-versionCode: 0990\nrehearsal: no\n' > "$RO/r6l/Platurum-0.0.9/manifest.txt"
r24 R6j r6j 'release-tag: refused: versionCode 2000 of v0.2.0 (the AAB) is not above every AAB code already released (highest: 2000)' \
    "a root manifest's aab-versionCode equal to this release's AAB" v0.2.0 "${REH[@]}" --codes-log "$(logs l6j)" --key-dir "$RR/keys/kt" --out-root "$RO/r6j"
r24 R6k r6k "release-tag: refused: $RO/r6k/Platurum-0.0.9/manifest.txt must hold at most one aab-versionCode line" \
    "two aab-versionCode lines" v0.2.0 "${KK[@]}" --out-root "$RO/r6k"
r24 R6k r6l "release-tag: refused: $RO/r6l/Platurum-0.0.9/manifest.txt holds a malformed aab-versionCode line" \
    "a malformed aab-versionCode line" v0.2.0 "${KK[@]}" --out-root "$RO/r6l"
# R9b: the AAB's record carries another versionCode (M1: the AAB's failures name the kind)
echo 1013 > "$RR/ctl/hook-code-aab"
br
rr r9b v0.1.0 "${REH[@]}" --codes-log "$(logs l9b)" --key-dir "$RR/keys/kt" --out-root "$RO/r9b"
rm -f -- "$RR/ctl/hook-code-aab"
ok_eq R9b "the AAB's record carries another versionCode: exit code, the check's line naming (aab), both builds, no container, no staging" \
    "$RC $(grep -cF 'release-tag: FAILED at step check the build (aab): 0 lines of Platurum-0.1.0-arm64-v8a-release-unsigned-aab.txt match ^package: app\.platurum\.wallet  versionName: 0\.1\.0  versionCode: 1000$, expected 1' "$T/io/r9b.err") $(dB) $(dS) $(partials "$RO/r9b")" \
    "1 1 2 0 0"
# R30 (acceptance 2): the permission cross-check, artefact against artefact
r30() {   # r30 CELL ID HOOK SEDSCRIPT LINE WHAT
    local cell=$1 id=$2 hook=$3 script=$4 line=$5 what=$6
    printf '%s\n' "$script" > "$RR/ctl/$hook"
    br
    rr "$id" v0.1.0 "${REH[@]}" --codes-log "$(logs "l-$id")" --key-dir "$RR/keys/kt" --out-root "$RO/$id"
    rm -f -- "$RR/ctl/$hook"
    ok_eq "$cell" "$what: exit code, the line, both builds, no container, no staging" \
        "$RC $(inerr "$id" "$line") $(dB) $(dS) $(partials "$RO/$id")" "1 1 2 0 0"
}
r30 R30a r30a hook-sed-aab "/^uses-permission: name='android.permission.WAKE_LOCK'\$/a uses-permission: name='android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS'" \
    'release-tag: FAILED at step check the build (aab): its permissions are not the APK'"'"'s without REQUEST_IGNORE_BATTERY_OPTIMIZATIONS' \
    "the AAB's record carries the battery permission"
r30 R30b r30b hook-sed-aab "/^uses-permission: name='android.permission.CAMERA'\$/d" \
    'release-tag: FAILED at step check the build (aab): its permissions are not the APK'"'"'s without REQUEST_IGNORE_BATTERY_OPTIMIZATIONS' \
    "the AAB's record lacks another permission (CAMERA)"
r30 R30c r30c hook-sed "/^uses-permission: name='android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS'\$/d" \
    'release-tag: FAILED at step check the build: the APK does not carry REQUEST_IGNORE_BATTERY_OPTIMIZATIONS exactly once' \
    "the APK's record lacks the battery permission"
# R32 (BR-240): the build records' checks, both kinds; a sed script on the record, another directory or name
r32() {   # r32 CELL ID HOOKFILE CONTENT LINE WHAT
    local cell=$1 id=$2 hook=$3 content=$4 line=$5 what=$6
    printf '%s\n' "$content" > "$RR/ctl/$hook"
    br
    rr "$id" v0.1.0 "${REH[@]}" --codes-log "$(logs "l-$id")" --key-dir "$RR/keys/kt" --out-root "$RO/$id"
    rm -f -- "$RR/ctl/$hook"
    ok_eq "$cell" "$what: exit code, the line, no container, no staging, own log empty" \
        "$RC $(grep -cF -- "$line" "$T/io/$id.err") $(dS) $(partials "$RO/$id") $(wc -c < "$RR/logs/l-$id")" "1 1 0 0 0"
}
REFA='release-tag: FAILED at step check the build: 0 lines of Platurum-0.1.0-arm64-v8a-release-unsigned.txt match ^ref: '
REFB='release-tag: FAILED at step check the build (aab): 0 lines of Platurum-0.1.0-arm64-v8a-release-unsigned-aab.txt match ^ref: '
Z64=0000000000000000000000000000000000000000000000000000000000000000
r32 R32a r32a hook-sed 's/  commit: [0-9a-f]\{40\}  /  commit: 0000000000000000000000000000000000000000  /' "$REFA" "the APK's record names another commit"
r32 R32b r32b hook-sed 's/  with-diff: none  /  with-diff: \/tmp\/x  /' "$REFA" "the APK's record was built with a diff"
r32 R32c r32c hook-sed 's/  arch: arm64-v8a  /  arch: x86_64  /' "$REFA" "the APK's record names another arch"
r32 R32d r32d hook-sed 's/  mode: release-unsigned$/  mode: release/' "$REFA" "the APK's record names another mode"
r32 R32e r32e hook-sed "s/  sha256: [0-9a-f]\{64\}\$/  sha256: $Z64/" \
    "release-tag: FAILED at step check the build: the APK's sha256 is not the one the build recorded" "the APK's record has another sha256"
r32 R32f r32f hook-name 'Platurum-0.1.0-arm64-v8a-release.apk' \
    'release-tag: FAILED at step check the build: built Platurum-0.1.0-arm64-v8a-release.apk, expected Platurum-0.1.0-arm64-v8a-release-unsigned.apk' "the APK has another name"
mkdir -p "$RR/elsewhere"
r32 R32g r32g hook-dest "$RR/elsewhere" "is not in the build area's out/ ($RR/area/out)" "the APK lies outside the build area's out/"
r32 R32h r32h hook-sed-aab 's/  commit: [0-9a-f]\{40\}  /  commit: 0000000000000000000000000000000000000000  /' "$REFB" "the AAB's record names another commit"
r32 R32i r32i hook-sed-aab 's/  mode: release-unsigned-aab$/  mode: release-unsigned/' "$REFB" "the AAB's record names the APK's mode"
r32 R32j r32j hook-sed-aab "s/  sha256: [0-9a-f]\{64\}\$/  sha256: $Z64/" \
    "release-tag: FAILED at step check the build (aab): the AAB's sha256 is not the one the build recorded" "the AAB's record has another sha256"
r32 R32k r32k hook-name-aab 'Platurum-0.1.0.aab' \
    'release-tag: FAILED at step check the build (aab): built Platurum-0.1.0.aab, expected Platurum-0.1.0-arm64-v8a-release-unsigned.aab' "the AAB has another name"
r32 R32l r32l hook-dest-aab "$RR/elsewhere" "is not in the build area's out/ ($RR/area/out)" "the AAB lies outside the build area's out/"
# R15b (BR-240, review A's mutation): another run holds the codes log's lock and logs 1013 while this one waits for it
L15B=$(logs l15b); printf '%s\n%s\n' "$L15B" "$RO/r15b" > "$RR/ctl/hook-hold-log"; lline 1013 0.1.1 v0.1.1 "$C1" "$DT" >> "$RR/ctl/hook-hold-log"
rm -f -- "$RR/ctl/hold-log.taken" "$RR/ctl/hold-log.done"
br
rr r15b v0.1.0 "${REH[@]}" --codes-log "$L15B" --key-dir "$RR/keys/kt" --out-root "$RO/r15b"
rm -f -- "$RR/ctl/hook-hold-log"
for i in $(seq 1 200); do [ ! -e "$RR/ctl/hold-log.done" ] || break; sleep 0.1; done
ok_eq R15b "the log's lock held by another run that logs 1013: the hold was taken and released, exit code, the refusal at the log step, the log holds only that line, nothing placed, no staging" \
    "$(absent "$RR/ctl/hold-log.taken") $(absent "$RR/ctl/hold-log.done") $RC $(inerr r15b 'release-tag: refused: versionCode 1003 of v0.1.0 (the APK) is not above every APK code already released (highest: 1013)') $(cut -d' ' -f1 "$L15B" | paste -sd' ') $(absent "$RO/r15b/Platurum-0.1.0") $(partials "$RO/r15b")" \
    "present present 1 1 1013 absent 0"
# R15c: an AAB code logged during the build: the AAB's branch of the re-check refuses (the APK's 1003 is above 1000)
L15C=$(logs l15c); { printf '%s\n' "$L15C"; lline 1000 0.1.0 v0.1.0 "$C1" "$DT" | sed 's/ apk / aab /'; } > "$RR/ctl/hook-append"
br
rr r15c v0.1.0 "${REH[@]}" --codes-log "$L15C" --key-dir "$RR/keys/kt" --out-root "$RO/r15c"
rm -f -- "$RR/ctl/hook-append"
ok_eq R15c "1000 aab logged during the build: exit code, the AAB's refusal at the log step, the log holds only that line, nothing placed, no staging" \
    "$RC $(inerr r15c 'release-tag: refused: versionCode 1000 of v0.1.0 (the AAB) is not above every AAB code already released (highest: 1000)') $(wc -l < "$L15C") $(cut -d' ' -f1,2 "$L15C") $(absent "$RO/r15c/Platurum-0.1.0") $(partials "$RO/r15c")" \
    "1 1 1 1000 aab absent 0"
# R23c (BR-244): a rehearsal next to a staging of a line on the REPOSITORY's log (a real run killed after logging) → "move it"
mkdir -m 755 "$RO/r23c"; mkdir -m 755 "$RO/r23c/.Platurum-0.1.0.partial.REAL01"
printf 'tag: v0.1.0\ncommit: %s\nversionName: 0.1.0\nversionCode: 1003\nabi: arm64-v8a\ndeveloper-cert-sha256: %s\ndate: %s\n' \
    "$C1" "$DM" "$M1DATE" > "$RO/r23c/.Platurum-0.1.0.partial.REAL01/manifest.txt"
rr r23c v0.1.0 "${REH[@]}" --codes-log "$(logs l23c)" --key-dir "$RR/keys/kt" --out-root "$RO/r23c"
ok_eq R23c "a rehearsal next to a real staging logged on the repository's log: the line is on that log, exit code, the note to move it (not to delete it)" \
    "$(grep -cxF "1003 apk arm64-v8a 0.1.0 v0.1.0 $C1 $M1DATE $DM" "$RLOG") $RC $(inout r23c "release-tag: note: $RO/r23c/.Platurum-0.1.0.partial.REAL01 holds the release logged as versionCode 1003: move it to $RO/r23c/Platurum-0.1.0 by hand (it is not reused)")" \
    "1 0 1"
# R23d (BR-244, review A's mutation $vn → $V): v0.2.0 next to R23's staging of 0.1.0 → "move it to …/Platurum-0.1.0"
br
rr r23d v0.2.0 "${REH[@]}" --codes-log "$L23" --key-dir "$RR/keys/kt" --out-root "$RO/r23"
ok_eq R23d "v0.2.0 next to R23's 0.1.0 staging: exit code, the note names the staging's version, not this run's" \
    "$RC $(inout r23d "release-tag: note: $S23 holds the release logged as versionCode 1003: move it to $RO/r23/Platurum-0.1.0 by hand (it is not reused)")" "0 1"
# R12t: the upload key's password typed (no upload.password), on the real path (\$MK's certificate is on the repository's
# log by now, so it may not rehearse; v0.9.10's codes 9103 and 9100 are above every code there): the AAB is signed, the
# password never shown (C4)
kdl kup5 "developer.p12=$MK/developer.p12" "developer.password=$MK/developer.password" "developer.cert-sha256=$MK/developer.cert-sha256" \
    "upload.p12=$MK/upload.p12" "upload.cert-sha256=$MK/upload.cert-sha256"
br
rr_tty r12t "Password for key 'upload': =$MK/upload.password" -- v0.9.10 --sign-with keystore --key-dir "$RR/keys/kup5" \
    --out-root "$RO/r12t"
ok_eq R12t "real run, the upload password typed: exit code, the OK line, the AAB's signer = \$MK upload key (own keytool), the repository's log's last two codes" \
    "$RC $(tr -d '\r' < "$T/tty/r12t.typescript" | grep -cxF "release-tag: OK: $RO/r12t/Platurum-0.9.10") $(own_box "$RO/r12t/Platurum-0.9.10/Platurum-0.9.10.aab:/a/x.aab:ro" -- 'keytool -printcert -jarfile /a/x.aab' < /dev/null 2>/dev/null | sed -n 's/^[[:space:]]*SHA256: *//p' | tr -d ': ' | tr 'A-F' 'a-f') $(tail -n 2 "$RLOG" | cut -d' ' -f1,2 | paste -sd'|')" \
    "0 1 $DMU 9103 apk|9100 aab"
# R35 (D5): the upload key's files are checked before any build
mkdir -m 700 "$RR/upc"; cp -- "$MK/upload.cert-sha256" "$RR/upc/upload.cert-sha256"
DEVK=("developer.p12=$MK/developer.p12" "developer.password=$MK/developer.password" "developer.cert-sha256=$MK/developer.cert-sha256")
kdl kup1 "${DEVK[@]}" "upload.password=$MK/upload.password" "upload.cert-sha256=$MK/upload.cert-sha256"
kdl kup2 "${DEVK[@]}" "upload.p12=$MK/upload.p12" "upload.password=$MK/upload.password"
kdl kup3 "${DEVK[@]}" "upload.p12=$MK/upload.p12" "upload.password=$MK/upload.password" "upload.cert-sha256=$RR/upc/upload.cert-sha256"
r24 R35a r35a "release-tag: refused: upload keystore not found: $RR/keys/kup1/upload.p12" "no upload.p12" \
    v0.1.0 --sign-with keystore --key-dir "$RR/keys/kup1" --codes-log "$(logs l35a)" --out-root "$RO/r35"
r24 R35b r35b "release-tag: refused: upload certificate file not found: $RR/keys/kup2/upload.cert-sha256" "no upload.cert-sha256" \
    v0.1.0 --sign-with keystore --key-dir "$RR/keys/kup2" --codes-log "$(logs l35b)" --out-root "$RO/r35"
r24 R35c r35c "release-tag: refused: no image pin $RR/upc/upload.image-id next to $RR/upc/upload.cert-sha256 (release-key.sh pin)" \
    "no image pin for the upload certificate" v0.1.0 --sign-with keystore --key-dir "$RR/keys/kup3" --codes-log "$(logs l35c)" --out-root "$RO/r35"
br
rr_nott r35d v0.1.0 --sign-with keystore --key-dir "$RR/keys/kup5" --codes-log "$(logs l35d)" --out-root "$RO/r35"
ok_eq R35d "no upload.password and no terminal: exit code, the refusal, no build, no container" \
    "$RC $(inerr r35d "release-tag: refused: no upload.password in $RR/keys/kup5 and no terminal to type it") $(dB) $(dS)" "1 1 0 0"
# R28 (D8): a key file of the run inside a git work tree or a Syncthing folder, refused before the build
cp -- "$MK/upload.p12" "$RR/ogit/upload.p12"; cp -- "$MK/upload.p12" "$RR/st/upload.p12"
kdl kgit "${DEVK[@]}" "upload.p12=$RR/ogit/upload.p12" "upload.password=$MK/upload.password" "upload.cert-sha256=$MK/upload.cert-sha256"
kdl kst "${DEVK[@]}" "upload.p12=$RR/st/upload.p12" "upload.password=$MK/upload.password" "upload.cert-sha256=$MK/upload.cert-sha256"
r24 R28a r28a "release-tag: refused: the key file $RR/ogit/upload.p12 is inside a git work tree ($RR/ogit)" "upload.p12 inside a git work tree" \
    v0.1.0 --sign-with keystore --key-dir "$RR/keys/kgit" --codes-log "$(logs l28a)" --out-root "$RO/r28"
r24 R28b r28b "release-tag: refused: the key file $RR/st/upload.p12 is inside a Syncthing folder ($RR/st)" "upload.p12 inside a Syncthing folder" \
    v0.1.0 --sign-with keystore --key-dir "$RR/keys/kst" --codes-log "$(logs l28b)" --out-root "$RO/r28"
# R29 (BR-243, D8'): --seed-cache is never a key directory, a key file of the run, inside one or around one
mkdir -m 700 "$RR/keys/kk/sub"
S29="release-tag: refused: --seed-cache"
r29() { local cell=$1 id=$2 seed=$3 named=$4 what=$5; r24 "$cell" "$id" "$S29 $seed is, is inside or contains $named (a key directory or key file); it would be copied into the build" \
    "$what" v0.1.0 "${KK[@]}" --codes-log "$(logs "l-$id")" --out-root "$RO/r29" --seed-cache "$seed"; }
r29 R29a r29a "$RR/keys/kk" "$RR/keys/kk" "seed = KEY_DIR"
r29 R29b r29b "$RR/keys" "$RR/keys/kk" "seed = KEY_DIR's parent"
r29 R29c r29c "$RR/defkeys-link" "$DEF" "seed = the default key directory through a link"
r29 R29d r29d "$RR/keys/kk/sub" "$RR/keys/kk" "seed inside KEY_DIR"
r29 R29e r29e "$T/home" "$DEF" "seed = HOME (contains the default key directory)"
r29 R29f r29f "$MK" "$MK/developer.p12" "seed = the directory the key directory's links point to (the resolved key files)"
# R29g, R29h (fix round 1, review A finding 4): a key file of the OTHER mode is guarded too — a token run's key directory
# holding developer.p12 and developer.password, a keystore run's holding developer.token-pin, each a link into the seed
mkdir -m 700 "$RR/k29"
for f in developer.p12 developer.password developer.token-pin; do : > "$RR/k29/$f"; chmod 600 -- "$RR/k29/$f"; done
kdl k29g "developer.cert-sha256=$KD/dev-t.cert-sha256" "developer.token-pin=$TP" "${UPL[@]}" \
    "developer.p12=$RR/k29/developer.p12" "developer.password=$RR/k29/developer.password"
# k29h signs with dev-a, a key not on the repository's log (fix round 2, review A2 N4: $MK's is there since R1 and may
# not rehearse, a refusal that would mask the seed reaching the build)
kdl k29h "developer.p12=$KD/dev-a.p12" "developer.password=$KD/dev-a.password" "developer.cert-sha256=$KD/dev-a.cert-sha256" \
    "${UPL[@]}" "developer.token-pin=$RR/k29/developer.token-pin"
r24 R29g r29g "$S29 $RR/k29 is, is inside or contains $RR/k29/developer.p12 (a key directory or key file); it would be copied into the build" \
    "token run, seed = the directory its developer.p12 and developer.password links point to" \
    v0.1.0 "${REH[@]}" --codes-log "$(logs l-r29g)" --key-dir "$RR/keys/k29g" --out-root "$RO/r29g" --seed-cache "$RR/k29"
r24 R29h r29h "$S29 $RR/k29 is, is inside or contains $RR/k29/developer.token-pin (a key directory or key file); it would be copied into the build" \
    "keystore run, seed = the directory its developer.token-pin link points to" \
    v0.1.0 --sign-with keystore --key-dir "$RR/keys/k29h" --codes-log "$(logs l-r29h)" --out-root "$RO/r29h" --seed-cache "$RR/k29"
# R29i (fix round 2, review A2 N3): a rehearsal (its own --key-dir) still guards the DEFAULT key directory's key files,
# resolved — here its developer.token-pin, a link into another folder, and that folder as the seed (the link removed after)
mkdir -m 700 "$RR/k29i"; : > "$RR/k29i/developer.token-pin"
ln -s -- "$RR/k29i/developer.token-pin" "$DEF/developer.token-pin"
r24 R29i r29i "$S29 $RR/k29i is, is inside or contains $RR/k29i/developer.token-pin (a key directory or key file); it would be copied into the build" \
    "rehearsal with its own key directory, seed = the folder the default key directory's developer.token-pin link points to" \
    v0.1.0 "${REH[@]}" --codes-log "$(logs l-r29i)" --key-dir "$RR/keys/kt" --out-root "$RO/r29i" --seed-cache "$RR/k29i"
rm -f -- "$DEF/developer.token-pin"
rmdir -- "$RR/keys/kk/sub"
# R31 (BR-240): the release root's lock held by another run
mkdir -m 755 "$RO/r31"; exec 6>>"$RO/r31/.release.lock"; flock -n 6
r24 R31 r31 "release-tag: refused: another release run holds $RO/r31/.release.lock" "the root's lock held" \
    v0.1.0 "${REH[@]}" --codes-log "$(logs l31)" --key-dir "$RR/keys/kt" --out-root "$RO/r31"
exec 6>&-
# R34 (BR-240): the forms of a root manifest
mkdir -p "$RO"/r34{a,b,c,d}/Platurum-0.0.5
printf 'rehearsal: no\n' > "$RO/r34a/Platurum-0.0.5/manifest.txt"
printf 'versionCode: 53\nversionCode: 54\nrehearsal: no\n' > "$RO/r34b/Platurum-0.0.5/manifest.txt"
printf 'versionCode: 53\n' > "$RO/r34c/Platurum-0.0.5/manifest.txt"
printf 'versionCode: 53\nrehearsal: no\nrehearsal: no\n' > "$RO/r34d/Platurum-0.0.5/manifest.txt"
r24 R34a r34a "release-tag: refused: $RO/r34a/Platurum-0.0.5/manifest.txt must hold exactly one versionCode line" "no versionCode line" v0.2.0 "${KK[@]}" --out-root "$RO/r34a"
r24 R34b r34b "release-tag: refused: $RO/r34b/Platurum-0.0.5/manifest.txt must hold exactly one versionCode line" "two versionCode lines" v0.2.0 "${KK[@]}" --out-root "$RO/r34b"
r24 R34c r34c "release-tag: refused: $RO/r34c/Platurum-0.0.5/manifest.txt must hold one rehearsal: line" "no rehearsal: line" v0.2.0 "${KK[@]}" --out-root "$RO/r34c"
r24 R34d r34d "release-tag: refused: $RO/r34d/Platurum-0.0.5/manifest.txt must hold one rehearsal: line" "two rehearsal: lines" v0.2.0 "${KK[@]}" --out-root "$RO/r34d"
# P9b (plan v4 E10, finding 7): the builders' output reaches the terminal as printable ASCII; the run still parses it
: > "$RR/ctl/hook-esc"; : > "$RR/ctl/hook-esc-aab"
br
rr p9b v0.1.0 "${REH[@]}" --codes-log "$(logs lp9b)" --key-dir "$RR/keys/kt" --out-root "$RO/p9b"
rm -f -- "$RR/ctl/hook-esc" "$RR/ctl/hook-esc-aab"
ok_eq P9b "a builder printing ESC sequences: exit code, both lines shown without ESC or BEL, none in the run's stdout" \
    "$RC $(grep -cxF 'fake builder: ]52;c;ZmFrZQ== [31mred[0m' "$T/io/p9b.out") $(tr -cd '\033\007' < "$T/io/p9b.out" | wc -c)" "0 2 0"
# P9c (fix round 1, review A finding 3): the builder's stderr too — both stderr lines shown without ESC or BEL, none in
# the run's stderr
ok_eq P9c "a builder printing ESC sequences on stderr: both lines shown without ESC or BEL, none in the run's stderr" \
    "$(grep -cxF 'fake builder stderr: ]52;c;ZmFrZQ== [31mred[0m' "$T/io/p9b.err") $(tr -cd '\033\007' < "$T/io/p9b.err" | wc -c)" "2 0"
# R33 (BR-240): the real run refuses when the tip of platurum has no codes log (the working tree's file kept)
rgit rm -q --cached -- "$RLOGREL"; rgit commit -qm "no log at the tip"
r24 R33 r33 "release-tag: refused: the branch platurum has no $RLOGREL" "no codes log at the tip of platurum" \
    v0.2.0 "${KK[@]}" --out-root "$RO/r33"
rgit add -- "$RLOGREL"; rgit commit -qm "the log at the tip again"
# R16i — HARNESS GUARD (B6), not product coverage: every run has HOME=$T/home, so release-tag.sh cannot reach the caller's
# real ~/platurum-releases; the cell only catches a harness that hands a run the caller's HOME
ok_eq R16i "HARNESS GUARD: the caller's real ~/platurum-releases untouched (stat before the section = after)" \
    "$(stat -c '%i %Y' -- "$REAL_ROOT" 2>/dev/null || echo absent)" "$REAL_ROOT0"
ok_eq RT1 "the fake builder's argv/env dumps hold no password or PIN (also C4e)" "$(hits_in "$RR/ctl")" 0

# ---------- M-RT: the release target of the Makefile ----------
mk mrt1 -n release TAG=v0.1.0 KEY_DIR="$T/mrt"
mk mrt1b -n release TAG=v0.1.0 KEY_DIR="$T/mrt" SIGN_WITH=keystore
ok_eq M-RT1 "make -n release: the recipe line, token by default, keystore when asked" \
    "$(grep -cxF 'bash release-tag.sh "$TAG" --key-dir "$KEY_DIR" --sign-with token --sign both ${RELEASE_ROOT:+--out-root "$RELEASE_ROOT"} ${SEED_CACHE:+--seed-cache "$SEED_CACHE"}' "$T/io/mrt1.out") $(grep -cxF 'bash release-tag.sh "$TAG" --key-dir "$KEY_DIR" --sign-with keystore --sign both ${RELEASE_ROOT:+--out-root "$RELEASE_ROOT"} ${SEED_CACHE:+--seed-cache "$SEED_CACHE"}' "$T/io/mrt1b.out")" \
    "1 1"
mk mrt2 release TAG=v0.1.0 KEY_DIR="$T/mrt" SIGN_WITH=bogus-sign-MRT2
ok_eq M-RT2 "SIGN_WITH=bogus: make's exit code, the line, the value not echoed" \
    "$RC $(grep -cx 'release: SIGN_WITH must be token or keystore' "$T/io/mrt2.err") $(cat -- "$T/io/mrt2.out" "$T/io/mrt2.err" | grep -c bogus-sign-MRT2)" "2 1 0"
RK_ENV=(TAG=v0.1.0 SIGN_WITH=keystore)
mk mrt3 release KEY_DIR="$T/mrt"
ok_eq M-RT3 "TAG and SIGN_WITH from the environment ignored: make's exit code, the TAG refusal (M-RT4: no TAG)" \
    "$RC $(grep -cx 'release: give TAG=vMAJOR.MINOR.PATCH' "$T/io/mrt3.err")" "2 1"
RK_ENV=(SIGN_WITH=keystore)
mk mrt3b -n release TAG=v0.1.0 KEY_DIR="$T/mrt"
ok_eq M-RT3 "SIGN_WITH=keystore in the environment: the recipe still signs with the token" \
    "$(grep -c -- '--sign-with token' "$T/io/mrt3b.out") $(grep -c -- '--sign-with keystore' "$T/io/mrt3b.out")" "1 0"
# R19 — LINTER (reads release-tag.sh as text): it never reads a PIN or password file (no redirect from, cat, head, tail,
# grep, od, tr or a dollar-paren-less-than of a line naming one); it hands their paths to release-key.sh only
LINTR=$(python3 -I - "$SELF_DIR/release-tag.sh" <<'EOF'
import re, sys
bad = []
for l in open(sys.argv[1]).read().splitlines():
    s = l.strip()
    if s.startswith('#'):
        continue
    if re.search(r'PIN_FILE|PW_ARGS|\.password|token-pin', s) and \
       re.search(r'\$\(<|(?<![<0-9])<(?![<(&])\s*"?\$?\{?(PIN_FILE|KEY_DIR)|\b(cat|head|tail|grep|od|tr|read)\b[^|;]*(PIN_FILE|\.password|token-pin)', s):
        bad.append(s)
print(len(bad))
for b in bad[:5]: print('  ' + b)
EOF
)
ok_eq R19 "LINTER: release-tag.sh lines reading a PIN or password file" "$(head -n1 <<<"$LINTR")" 0
[ "$(head -n1 <<<"$LINTR")" = 0 ] || tail -n +2 <<<"$LINTR"

# ========== BR-366 / BR-361 / BR-252 (track release-split): the release in parts, apk-entries.py, password-file, pepk ==========
# The expected values are literals, the selftest's own tools (sha256sum, unzip, its own apksigner and keytool in its own
# containers, its own reading of the zip format) or offsets of fixtures it made itself; never the product's output.
AE="$T/ae"; mkdir -m 700 "$AE"
cp -- "$RR/ctl/in.apk" "$AE/u.apk"
# own apksigner over $AE (the keys of $KD read-only; passwords as files inside its own container): prints its exit code
own_sign() {   # own_sign OUT IN ARGS...
    own_box "$KD:/k:ro" "$AE:/w:rw" -- 'o=$1; i=$2; shift 2; rc=0; "$BT/apksigner" sign "$@" --v1-signing-enabled false --v4-signing-enabled false --alignment-preserved true --out "/w/$o" "/w/$i" >/dev/null 2>&1 || rc=$?; echo "rc $rc"' \
        "$@" < /dev/null 2>/dev/null | sed -n 's/^rc //p'
}
ks_args() { echo "--ks /k/$1.p12 --ks-key-alias $1 --ks-pass file:/k/$1.password"; }
own_verify() { own_box "$AE:/w:ro" -- 'rc=0; "$BT/apksigner" verify -v --print-certs "/w/$1" > /tmp/v 2>&1 || rc=$?; echo "rc $rc"; cat /tmp/v' "$1" < /dev/null 2>/dev/null; }
apk_entries() { python3 -I "$SELF_DIR/apk-entries.py" "$@" > "$T/io/ae.out" 2> "$T/io/ae.err"; echo "$? $(cat "$T/io/ae.out" "$T/io/ae.err")"; }
# the selftest's own zip and signing-block arithmetic (a second implementation, for the fixtures)
cat > "$AE/blk.py" <<'EOF'
import struct, sys, zipfile
MAGIC = b'APK Sig Block 42'
def parts(d):
    e = len(d) - 22
    c = struct.unpack_from('<I', d, e + 16)[0]
    return e, c
def pairs(d):
    e, c = parts(d)
    size = struct.unpack_from('<Q', d, c - 24)[0]
    b0 = c - (size + 8)
    out, p = [], b0 + 8
    while p < c - 24:
        n = struct.unpack_from('<Q', d, p)[0]
        out.append((struct.unpack_from('<I', d, p + 8)[0], d[p + 12:p + 8 + n]))
        p += 8 + n
    return b0, out
def block(prs, pad_to=4096):
    """a signing block of the pairs, a padding pair (zeros) appended so that its length is a multiple of pad_to"""
    body = b''.join(struct.pack('<QI', 4 + len(v), i) + v for i, v in prs)
    n = (-(8 + len(body) + 12 + 24)) % pad_to
    body += struct.pack('<QI', 4 + n, 0x42726577) + bytes(n)
    size = len(body) + 24
    return struct.pack('<Q', size) + body + struct.pack('<Q', size) + MAGIC
def assemble(u, blk):
    e, c = parts(u)
    g = (4096 - c % 4096) % 4096
    return u[:c] + bytes(g) + blk + u[c:e] + u[e:e + 16] + struct.pack('<I', c + g + len(blk)) + u[e + 20:]
def lp(v, q):
    """the length-prefixed element at q of a pair value: (start of its bytes, its end)"""
    return q + 4, q + 4 + struct.unpack_from('<I', v, q)[0]
def signer(v):
    """the first signer of a v2 or v3 pair value: (its start, its end, the end of its signed data)"""
    s0 = lp(v, 0)[0]
    g0, g1 = lp(v, s0)
    return g0, g1, lp(v, g0)[1]
def pair_of(path, pid):
    return [v for i, v in pairs(open(path, 'rb').read())[1] if i == pid][0]
cmd, a = sys.argv[1], sys.argv[2:]
if cmd == 'flip-entry':          # IN OUT: one byte inside the data of a stored entry flipped; prints its offset
    d = bytearray(open(a[0], 'rb').read())
    z = zipfile.ZipFile(a[0])
    i = next(i for i in z.infolist() if i.compress_type == 0 and i.file_size > 16)
    h = i.header_offset
    off = h + 30 + struct.unpack_from('<H', d, h + 26)[0] + struct.unpack_from('<H', d, h + 28)[0] + 8
    d[off] ^= 0x01
    open(a[1], 'wb').write(d); print(off)
elif cmd == 'gap':               # IN: the unsigned file's CD offset and the zero gap a signer adds
    e, c = parts(open(a[0], 'rb').read()); print(c, (4096 - c % 4096) % 4096)
elif cmd == 'ids':               # IN: the pair ids of the signing block, in order
    print(' '.join('%08x' % i for i, v in pairs(open(a[0], 'rb').read())[1]))
elif cmd == 'rebuild':           # UNSIGNED SIGNED OUT: SIGNED's v2 and v3 pairs reassembled by this builder
    s = open(a[1], 'rb').read()
    prs = [(i, v) for i, v in pairs(s)[1] if i != 0x42726577]
    open(a[2], 'wb').write(assemble(open(a[0], 'rb').read(), block(prs)))
elif cmd == 'foreign':           # SIGNED OUT: a foreign pair (0x2146444e) inserted before the padding, the padding shortened by its length
    s = open(a[0], 'rb').read(); b0, prs = pairs(s); e, c = parts(s)
    pad = [v for i, v in prs if i == 0x42726577][0]
    extra = struct.pack('<QI', 8, 0x2146444e) + b'\0\0\0\0'
    prs = [(i, v) for i, v in prs if i != 0x42726577]
    body = b''.join(struct.pack('<QI', 4 + len(v), i) + v for i, v in prs) + extra
    n = len(pad) - len(extra)
    body += struct.pack('<QI', 4 + n, 0x42726577) + bytes(n)
    size = len(body) + 24
    blk = struct.pack('<Q', size) + body + struct.pack('<Q', size) + MAGIC
    assert b0 + len(blk) == c
    open(a[1], 'wb').write(s[:b0] + blk + s[c:])
elif cmd == 'dup-v2':            # SIGNED OUT: the padding pair's id replaced by v2's (sizes unchanged)
    s = bytearray(open(a[0], 'rb').read()); b0, prs = pairs(bytes(s)); p = b0 + 8
    for i, v in prs:
        if i == 0x42726577: struct.pack_into('<I', s, p + 8, 0x7109871a)
        p += 12 + len(v)
    open(a[1], 'wb').write(s)
elif cmd == 'pad-byte':          # SIGNED OUT: one non-zero byte in the padding value
    s = bytearray(open(a[0], 'rb').read()); b0, prs = pairs(bytes(s)); p = b0 + 8
    for i, v in prs:
        if i == 0x42726577: s[p + 12] = 1
        p += 12 + len(v)
    open(a[1], 'wb').write(s)
elif cmd == 'two-v2':            # UNSIGNED V2ONLY SIGNED OUT: v2 pair of V2ONLY (two signers), v3 pair of SIGNED
    v2 = [v for i, v in pairs(open(a[1], 'rb').read())[1] if i == 0x7109871a][0]
    v3 = [v for i, v in pairs(open(a[2], 'rb').read())[1] if i == 0xf05368c0][0]
    open(a[3], 'wb').write(assemble(open(a[0], 'rb').read(), block([(0x7109871a, v2), (0xf05368c0, v3)])))
elif cmd == 'v2-signers':        # SIGNED: the number of signers in its v2 pair (own length-prefix reading)
    v2 = [v for i, v in pairs(open(a[0], 'rb').read())[1] if i == 0x7109871a][0]
    seq = v2[4:4 + struct.unpack_from('<I', v2, 0)[0]]; n, p = 0, 0
    while p < len(seq): p += 4 + struct.unpack_from('<I', seq, p)[0]; n += 1
    print(n)
elif cmd == 'attrs':             # SIGNED v2|v3: the additional attribute ids of the first signer's signed data, or none
    v = pair_of(a[0], {'v2': 0x7109871a, 'v3': 0xf05368c0}[a[1]])
    d0 = lp(v, signer(v)[0])[0]
    q = lp(v, lp(v, d0)[1])[1] + (8 if a[1] == 'v3' else 0)   # after the digests, the certificates (v3: the SDK range)
    t0, t1 = lp(v, q); ids = []
    while t0 < t1:
        e0, t0 = lp(v, t0); ids.append('%08x' % struct.unpack_from('<I', v, e0)[0])
    print(' '.join(ids) or 'none')
elif cmd == 'forge':             # SIGNED OUT: the last byte of the first signature of the v2 and of the v3 signer flipped
    s = bytearray(open(a[0], 'rb').read()); b0, prs = pairs(bytes(s)); p = b0 + 8
    for i, v in prs:
        if i in (0x7109871a, 0xf05368c0):
            q = signer(v)[2] + (8 if i == 0xf05368c0 else 0)   # the signatures, after the signed data (v3: the SDK range)
            e0 = lp(v, lp(v, q)[0])[0]                          # the first signature: algorithm id, then its bytes
            s[p + 12 + lp(v, e0 + 4)[1] - 1] ^= 0x01
        p += 12 + len(v)
    open(a[1], 'wb').write(s)
elif cmd == 'v2-tail':           # UNSIGNED SIGNED block|signer OUT: 8 bytes after the v2 signer sequence, or after the v2
    out = []                     # signer's public key (its length and the sequence's grown); the block padded anew
    for i, v in pairs(open(a[1], 'rb').read())[1]:
        if i == 0x7109871a and a[2] == 'block':
            v = v + b'PAYLOAD!'
        elif i == 0x7109871a:
            g0, g1, _ = signer(v)
            assert g1 == len(v)
            one = struct.pack('<I', g1 - g0 + 8) + v[g0:g1] + b'PAYLOAD!'
            v = struct.pack('<I', len(one)) + one
        if i != 0x42726577:
            out.append((i, v))
    open(a[3], 'wb').write(assemble(open(a[0], 'rb').read(), block(out)))
EOF
blk() { python3 -I "$AE/blk.py" "$@"; }
UENT=$(unzip -Z1 "$AE/u.apk" | wc -l)

# ---------- E0: the green control — our unsigned build signed by dev-t; the hand builder reproduces it ----------
E0RC=$(own_sign s0.apk u.apk $(ks_args dev-t))
ok_eq E0 "fixture: own apksigner signs U with dev-t; pairs v2, v3, padding" "$E0RC $(blk ids "$AE/s0.apk")" "0 7109871a f05368c0 42726577"
ok_eq E0 "apk-entries U S0 dev-t: exit 0, the OK line (n = own unzip -Z1)" "$(apk_entries "$AE/u.apk" "$AE/s0.apk" "$DT")" "0 apk-entries: OK $UENT entries"
blk rebuild "$AE/u.apk" "$AE/s0.apk" "$AE/s0r.apk"
ok_eq E0 "fixture: the selftest's own block builder reassembles S0 byte for byte (its arithmetic = apksigner's layout)" \
    "$(cmp -s "$AE/s0.apk" "$AE/s0r.apk" && echo same)" same
read -r UC UG4 <<<"$(blk gap "$AE/u.apk")"

# ---------- E1: one byte inside a stored entry changed, VALIDLY signed (only the byte proof sees it) ----------
E1OFF=$(blk flip-entry "$AE/u.apk" "$AE/u1.apk")
E1RC=$(own_sign s1.apk u1.apk $(ks_args dev-t))
ok_eq E1 "fixture: U1 signed by dev-t, own apksigner verify accepts it (the state is reached)" \
    "$E1RC $(own_verify s1.apk | head -n1)" "0 rc 0"
ok_eq E1 "apk-entries U S1: exit 1, the offset of the flipped byte" "$(apk_entries "$AE/u.apk" "$AE/s1.apk" "$DT")" \
    "1 apk-entries: refused: the signed APK differs from the unsigned build at offset $E1OFF (inside the entries)"

# ---------- E2: a foreign pair inserted, the padding shortened (CD offset unmoved; apksigner still verifies) ----------
blk foreign "$AE/s0.apk" "$AE/s2.apk"
ok_eq E2 "fixture: own apksigner verify accepts the block with a foreign pair; its ids" \
    "$(own_verify s2.apk | head -n1) $(blk ids "$AE/s2.apk")" "rc 0 7109871a f05368c0 2146444e 42726577"
ok_eq E2 "apk-entries: exit 1, the foreign pair named" "$(apk_entries "$AE/u.apk" "$AE/s2.apk" "$DT")" \
    "1 apk-entries: refused: the signing block holds a pair with id 0x2146444e (only v2, v3 and padding are allowed)"
# ---------- E3: the padding pair's id replaced by v2's: v2 twice ----------
blk dup-v2 "$AE/s0.apk" "$AE/s3.apk"
ok_eq E3 "apk-entries: exit 1, the v2 pair twice" "$(apk_entries "$AE/u.apk" "$AE/s3.apk" "$DT")" \
    "1 apk-entries: refused: the signing block holds the v2 pair twice"
# ---------- E4: a non-zero byte in the zero gap before the block ----------
ok_eq E4 "fixture: U's central directory is not 4096-aligned (a gap exists)" "$([ "$UG4" -gt 0 ] && echo gap)" gap
python3 -I -c 'import sys; d = bytearray(open(sys.argv[1], "rb").read()); d[int(sys.argv[3])] = 1; open(sys.argv[2], "wb").write(d)' "$AE/s0.apk" "$AE/s4.apk" "$UC"
ok_eq E4 "apk-entries: exit 1, the gap byte's offset" "$(apk_entries "$AE/u.apk" "$AE/s4.apk" "$DT")" \
    "1 apk-entries: refused: the signed APK holds a non-zero byte at offset $UC before its signing block"
# ---------- E5: one byte of the central directory; one field of the end record other than its offset ----------
python3 -I -c 'import struct, sys; d = bytearray(open(sys.argv[1], "rb").read()); c = struct.unpack_from("<I", d, len(d) - 6)[0]; d[c + 10] ^= 1; open(sys.argv[2], "wb").write(d)' "$AE/s0.apk" "$AE/s5.apk"
ok_eq E5 "apk-entries: exit 1, the central directory's byte 10" "$(apk_entries "$AE/u.apk" "$AE/s5.apk" "$DT")" \
    "1 apk-entries: refused: the signed APK central directory differs from the unsigned build at its byte 10"
python3 -I -c 'import sys; d = bytearray(open(sys.argv[1], "rb").read()); d[len(d) - 22 + 8] ^= 1; open(sys.argv[2], "wb").write(d)' "$AE/s0.apk" "$AE/s5b.apk"
ok_eq E5 "apk-entries: exit 1, the end record's entry count changed" "$(apk_entries "$AE/u.apk" "$AE/s5b.apk" "$DT")" \
    "1 apk-entries: refused: the signed APK end record differs from the unsigned build beyond its central directory offset"
# ---------- E6: a byte after the end record ----------
{ cat -- "$AE/s0.apk"; printf 'x'; } > "$AE/s6.apk"
ok_eq E6 "apk-entries: exit 1, no end record at the end" "$(apk_entries "$AE/u.apk" "$AE/s6.apk" "$DT")" \
    "1 apk-entries: refused: the signed APK does not end with an end of central directory record without a comment"
# ---------- E7: a non-zero byte in the padding value ----------
blk pad-byte "$AE/s0.apk" "$AE/s7.apk"
ok_eq E7 "apk-entries: exit 1, the padding" "$(apk_entries "$AE/u.apk" "$AE/s7.apk" "$DT")" \
    "1 apk-entries: refused: the signing block padding holds a non-zero byte"
# ---------- E8: v2 signed by dev-b, v3 by dev-t with a lineage dev-b -> dev-t (apksigner accepts it) ----------
E8L=$(own_box "$KD:/k:ro" "$AE:/w:rw" -- 'rc=0; "$BT/apksigner" rotate --out /w/lineage --old-signer --ks /k/dev-b.p12 --ks-key-alias dev-b --ks-pass file:/k/dev-b.password --new-signer --ks /k/dev-t.p12 --ks-key-alias dev-t --ks-pass file:/k/dev-t.password >/dev/null 2>&1 || rc=$?; echo "rc $rc"' < /dev/null 2>/dev/null | sed -n 's/^rc //p')
E8RC=$(own_sign s8.apk u.apk $(ks_args dev-b) --next-signer $(ks_args dev-t) --lineage /w/lineage --rotation-min-sdk-version 28)
E8V=$(own_verify s8.apk)
ok_eq E8 "fixture: lineage made, U signed with it; own apksigner verify: exit 0, v2 and v3 true" \
    "$E8L $E8RC $(head -n1 <<<"$E8V") $(grep -cE '^Verified using v[23] scheme \(APK Signature Scheme v[23]\): true$' <<<"$E8V")" "0 0 rc 0 2"
ok_eq E8 "apk-entries: exit 1, the v2 signer is dev-b, not dev-t" "$(apk_entries "$AE/u.apk" "$AE/s8.apk" "$DT")" \
    "1 apk-entries: refused: the v2 signer certificate is $DB, expected $DT"
# ---------- E9: v2 with two signers (a v2-only run with two keys) beside a valid v3 of dev-t, assembled by hand ----------
E9RC=$(own_sign s9v2.apk u.apk $(ks_args dev-t) --next-signer $(ks_args dev-a) --v3-signing-enabled false --v2-signing-enabled true)
blk two-v2 "$AE/u.apk" "$AE/s9v2.apk" "$AE/s0.apk" "$AE/s9.apk"
ok_eq E9 "fixture: the v2-only run with two keys; its v2 pair holds 2 signers (own reading); the hand-made file's ids" \
    "$E9RC $(blk v2-signers "$AE/s9v2.apk") $(blk ids "$AE/s9.apk")" "0 2 7109871a f05368c0 42726577"
ok_eq E9 "apk-entries: exit 1, two v2 signers" "$(apk_entries "$AE/u.apk" "$AE/s9.apk" "$DT")" \
    "1 apk-entries: refused: the v2 block holds more than one signer"
# ---------- E10: another certificate (dev-a signs U) ----------
E10RC=$(own_sign s10.apk u.apk $(ks_args dev-a))
ok_eq E10 "apk-entries: exit 1, the v2 certificate is dev-a's" "$E10RC $(apk_entries "$AE/u.apk" "$AE/s10.apk" "$DT")" \
    "0 1 apk-entries: refused: the v2 signer certificate is $DA, expected $DT"
# ---------- E11: v2 of dev-t (S0's pair) beside v3 of dev-a (S10's pair): only the v3 certificate rule refuses it ----------
blk two-v2 "$AE/u.apk" "$AE/s0.apk" "$AE/s10.apk" "$AE/s11.apk"
ok_eq E11 "fixture: the hand-made file's ids" "$(blk ids "$AE/s11.apk")" "7109871a f05368c0 42726577"
ok_eq E11 "apk-entries: exit 1, the v3 certificate is dev-a's" "$(apk_entries "$AE/u.apk" "$AE/s11.apk" "$DT")" \
    "1 apk-entries: refused: the v3 signer certificate is $DA, expected $DT"
# ---------- E12: 8 bytes after the v2 signer sequence; 8 bytes after the v2 signer's public key (outside the signed data:
# own apksigner verify still accepts both) ----------
blk v2-tail "$AE/u.apk" "$AE/s0.apk" block "$AE/s12a.apk"
blk v2-tail "$AE/u.apk" "$AE/s0.apk" signer "$AE/s12b.apk"
ok_eq E12 "fixture: both hand-made files: their ids, own apksigner verify accepts them" \
    "$(blk ids "$AE/s12a.apk") $(own_verify s12a.apk | head -n1) $(blk ids "$AE/s12b.apk") $(own_verify s12b.apk | head -n1)" \
    "7109871a f05368c0 42726577 rc 0 7109871a f05368c0 42726577 rc 0"
ok_eq E12 "apk-entries: exit 1, bytes after the v2 signers" "$(apk_entries "$AE/u.apk" "$AE/s12a.apk" "$DT")" \
    "1 apk-entries: refused: the v2 block holds bytes after its signers"
ok_eq E12 "apk-entries: exit 1, bytes after the v2 signer's public key" "$(apk_entries "$AE/u.apk" "$AE/s12b.apk" "$DT")" \
    "1 apk-entries: refused: the v2 signer holds bytes after its public key"
# ---------- E13: v2 of dev-t (S0's pair) beside v3 of dev-t carrying a proof-of-rotation attribute (S8's pair) ----------
blk two-v2 "$AE/u.apk" "$AE/s0.apk" "$AE/s8.apk" "$AE/s13.apk"
ok_eq E13 "fixture: the attribute ids (own reading) of S0's v2 and v3 signers and of S8's v3 signer; the hand-made file's ids" \
    "$(blk attrs "$AE/s0.apk" v2) $(blk attrs "$AE/s0.apk" v3) $(blk attrs "$AE/s8.apk" v3) $(blk ids "$AE/s13.apk")" \
    "beeff00d none 3ba06f8c 7109871a f05368c0 42726577"
ok_eq E13 "apk-entries: exit 1, the v3 signer's proof-of-rotation attribute" "$(apk_entries "$AE/u.apk" "$AE/s13.apk" "$DT")" \
    "1 apk-entries: refused: the v3 signer carries the attribute 0x3ba06f8c"

# ---------- the release command in parts (rehearsals, dev-t as the developer key, $MK's upload key) ----------
kdl kaab "developer.cert-sha256=$KD/dev-t.cert-sha256" "${UPL[@]}"
kdl kaabnp "developer.cert-sha256=$KD/dev-t.cert-sha256" "upload.p12=$MK/upload.p12" "upload.cert-sha256=$MK/upload.cert-sha256"
sha() { sha256sum < "$1" | cut -c1-64; }
UNS=Platurum-0.1.0-arm64-v8a-release-unsigned
IN_SHA=$(sha "$RR/ctl/in.apk"); INAAB_SHA=$(sha "$RR/ctl/in.aab")
nodate() { grep -v '^date: ' "$1" | tr '\n' '|'; }
# S1 (acceptance 1): --sign aab without a terminal, without a PIN file, without the developer keystore
LS1=$(logs ls1)
br
rr_nott s1 v0.1.0 --sign aab --codes-log "$LS1" --key-dir "$RR/keys/kaab" --out-root "$RO/s1"
FS1="$RO/s1/Platurum-0.1.0-aab"; PS1="$RO/s1/.pending/Platurum-0.1.0-apk"
S1A=$(sed -n 's/^aab: //p' "$T/io/s1.out"); S1U=$(sed -n 's/^apk: //p' "$T/io/s1.out")
S1DATE=$(sed -n 's/^date: //p' "$FS1/manifest.txt")
ok_eq S1 "--sign aab, no terminal: exit code, the OK line, 2 builds, no token container" \
    "$RC $(inout s1 "release-tag: OK: $FS1") $(dB) $(dT)" "0 1 2 0"
ok_eq S1 "the -aab folder: its files and modes" "$(stat -c %a -- "$FS1") $(cd "$FS1" && stat -c '%n %a' -- * | LC_ALL=C sort | tr '\n' ' ')" \
    "755 Platurum-0.1.0.aab 644 SHA256SUMS 644 manifest.txt 644 "
ok_eq S1 "the -aab manifest: every line (date apart)" "$(nodate "$FS1/manifest.txt")" \
    "kind: aab|tag: v0.1.0|commit: $C1|versionName: 0.1.0|abi: arm64-v8a|package: app.platurum.wallet|developer-cert-sha256: $DT|rehearsal: yes|aab: Platurum-0.1.0.aab|aab-sha256: $(sha "$FS1/Platurum-0.1.0.aab")|aab-versionCode: 1000|unsigned-aab-sha256: $INAAB_SHA|unsigned-aab-build: ${S1A#"$RR/area/"}|upload-cert-sha256: $DMU|"
ok_eq S1 "own sha256sum -c of SHA256SUMS (one line); the AAB's signer = \$MK upload key (own keytool)" \
    "$(cd "$FS1" && LC_ALL=C sha256sum -c SHA256SUMS 2>&1 | tr '\n' '|') $(own_box "$FS1/Platurum-0.1.0.aab:/a/x.aab:ro" -- 'keytool -printcert -jarfile /a/x.aab' < /dev/null 2>/dev/null | sed -n 's/^[[:space:]]*SHA256: *//p' | tr -d ': ' | tr 'A-F' 'a-f')" \
    "Platurum-0.1.0.aab: OK| $DMU"
ok_eq S1 "the codes log: exactly the AAB's line" "$(cat "$LS1")" "1000 aab arm64-v8a 0.1.0 v0.1.0 $C1 $S1DATE $DT"
ok_eq S1 "the kept APK: its files, the APK = the fake builder's (own sha256), pending.txt (every line, date apart)" \
    "$(LC_ALL=C ls "$PS1" | tr '\n' ' ')$(sha "$PS1/$UNS.apk") $(nodate "$PS1/pending.txt")" \
    "$UNS.apk $UNS.txt pending.txt $IN_SHA kind: pending-apk|tag: v0.1.0|commit: $C1|versionName: 0.1.0|versionCode: 1003|abi: arm64-v8a|package: app.platurum.wallet|unsigned-apk-sha256: $IN_SHA|unsigned-build: ${S1U#"$RR/area/"}|developer-cert-sha256: $DT|rehearsal: yes|"
# S1b (BR-27 in --sign aab): the AAB's record lacks one more permission than the APK's
L1B=$(logs ls1b)
printf '%s\n' "/^uses-permission: name='android.permission.CAMERA'/d" > "$RR/ctl/hook-sed-aab"
br
rr_nott s1b v0.1.0 --sign aab --codes-log "$L1B" --key-dir "$RR/keys/kaab" --out-root "$RO/s1b"
rm -f -- "$RR/ctl/hook-sed-aab"
ok_eq S1b "--sign aab, the AAB's permissions off by one: exit code, the BR-27 line, nothing logged, no folder, nothing kept" \
    "$RC $(inerr s1b 'release-tag: FAILED at step check the build (aab): its permissions are not the APK'"'"'s without REQUEST_IGNORE_BATTERY_OPTIMIZATIONS') $(wc -c < "$L1B") $(absent "$RO/s1b/Platurum-0.1.0-aab") $(absent "$RO/s1b/.pending/Platurum-0.1.0-apk")" \
    "1 1 0 absent absent"
# S2 (acceptance 1, 6): --sign aab without upload.password, ON a terminal: refused, never a prompt
br
rr_tty s2 -- v0.1.0 --sign aab --codes-log "$(logs ls2)" --key-dir "$RR/keys/kaabnp" --out-root "$RO/s2"
ok_eq S2 "--sign aab, no upload.password, a terminal: exit code, the refusal, no prompt, no build, no container" \
    "$RC $(tr -d '\r' < "$T/tty/s2.typescript" | grep -cxF "release-tag: refused: no upload.password in $RR/keys/kaabnp: SIGN=aab never asks for the upload key's password; write it once with make -C contrib/platurum/release password-file (README \"Google Play\")") $(tr -d '\r' < "$T/tty/s2.typescript" | grep -c 'Password for key') $(dB) $(dS)" \
    "1 1 0 0 0"
# S3: export into a Syncthing folder; again (nothing overwritten); into a git work tree
mkdir -m 700 "$RR/st/x1" "$RREPO/xg"
rr s3 v0.1.0 --export "$RR/st/x1" --codes-log "$LS1" --out-root "$RO/s1"
X1="$RR/st/x1/Platurum-0.1.0-arm64-v8a-unsigned.apk"
ok_eq S3 "export into a Syncthing folder: exit code, the two files, the APK = ours (own sha256), the .sha256 line, own sha256sum -c, nothing logged" \
    "$RC $(LC_ALL=C ls "$RR/st/x1" | tr '\n' ' ')$(sha "$X1") $(cat "$X1.sha256") $(cd "$RR/st/x1" && LC_ALL=C sha256sum -c Platurum-0.1.0-arm64-v8a-unsigned.apk.sha256 2>&1) $(wc -l < "$LS1")" \
    "0 Platurum-0.1.0-arm64-v8a-unsigned.apk Platurum-0.1.0-arm64-v8a-unsigned.apk.sha256 $IN_SHA $IN_SHA  Platurum-0.1.0-arm64-v8a-unsigned.apk Platurum-0.1.0-arm64-v8a-unsigned.apk: OK 1"
H_X1=$(sha256sum -- "$X1" "$X1.sha256")
rr s3b v0.1.0 --export "$RR/st/x1" --codes-log "$LS1" --out-root "$RO/s1"
ok_eq S3 "export again: exit code, the refusal, the files unchanged" \
    "$RC $(inerr s3b "release-tag: refused: $X1 already exists; nothing is overwritten") $(sha256sum -- "$X1" "$X1.sha256" | cmp -s - <(printf '%s\n' "$H_X1") && echo same)" "1 1 same"
rr s3c v0.1.0 --export "$RREPO/xg" --codes-log "$LS1" --out-root "$RO/s1"
ok_eq S3 "export into a git work tree: exit code, the refusal, nothing written" \
    "$RC $(inerr s3c "release-tag: refused: the export directory $RREPO/xg is inside a git work tree") $(ls -A "$RREPO/xg" | wc -l)" "1 1 0"
# S13 (A5): export while a release run holds the root's lock: refused at once, with what to do
flock -o "$RO/s1/.release.lock" sleep 120 & S13P=$!; FAKE_PIDS+=("$S13P")
for i in $(seq 1 100); do flock -n "$RO/s1/.release.lock" true 2>/dev/null || break; sleep 0.05; done
mkdir -m 700 "$RR/st/x13"
rr s13 v0.1.0 --export "$RR/st/x13" --codes-log "$LS1" --out-root "$RO/s1"
kill "$S13P" 2>/dev/null; wait "$S13P" 2>/dev/null
ok_eq S13 "export while the root is locked: exit code, the refusal line, nothing written" \
    "$RC $(inerr s13 "release-tag: refused: a release run holds $RO/s1/.release.lock (a build is running); nothing was changed — run the same command again when it has ended") $(ls -A "$RR/st/x13" | wc -l)" "1 1 0"
# S4 (acceptance 2): the laptop signs the exported file with the token (the product's sign --token, SoftHSM), finish
rk s4t sign --token --expect "$KD/dev-t.cert-sha256" --pin-file "$TP" --module softhsm --softhsm-dir "$H/rt" "$X1" "$RR/st/x1/Platurum-0.1.0-arm64-v8a.apk"
SX1="$RR/st/x1/Platurum-0.1.0-arm64-v8a.apk"
ok_eq S4 "fixture: the laptop's sign --token of the exported file: exit code" "$RC" 0
br; shim_mark
rr s4 v0.1.0 --finish "$SX1" --codes-log "$LS1" --key-dir "$RR/keys/kaab" --out-root "$RO/s1"
FS4="$RO/s1/Platurum-0.1.0-apk"
S4DATE=$(sed -n 's/^date: //p' "$FS4/manifest.txt")
ok_eq S4 "finish of a file in a Syncthing folder: exit code, the OK line, apk-entries' OK line (n = own unzip), no build" \
    "$RC $(inout s4 "release-tag: OK: $FS4") $(inout s4 "apk-entries: OK $UENT entries") $(dB)" "0 1 1 0"
ok_eq S4 "the -apk folder: its files and modes; the APK = the laptop's file; own apksigner: signer dev-t" \
    "$(stat -c %a -- "$FS4") $(cd "$FS4" && stat -c '%n %a' -- * | LC_ALL=C sort | tr '\n' ' ')$(cmp -s "$SX1" "$FS4/Platurum-0.1.0-arm64-v8a.apk" && echo same) $(apk_digest "$(apk_view "$FS4/Platurum-0.1.0-arm64-v8a.apk")")" \
    "755 Platurum-0.1.0-arm64-v8a.apk 644 SHA256SUMS 644 developer-cert-sha256.txt 644 manifest.txt 644 same $DT"
ok_eq S4 "the -apk manifest: every line (date apart; unsigned-build from the kept record)" "$(nodate "$FS4/manifest.txt")" \
    "kind: apk|tag: v0.1.0|commit: $C1|versionName: 0.1.0|versionCode: 1003|abi: arm64-v8a|package: app.platurum.wallet|apk: Platurum-0.1.0-arm64-v8a.apk|apk-sha256: $(sha "$SX1")|unsigned-apk-sha256: $IN_SHA|unsigned-build: ${S1U#"$RR/area/"}|signed-with: elsewhere (release-finish)|developer-cert-sha256: $DT|rehearsal: yes|"
ok_eq S4 "(acceptance 4) the log: the AAB's line, then the APK's spent at finish; the kept APK removed; no staging" \
    "$(cut -d' ' -f1,2,7 "$LS1" | paste -sd'|') $(absent "$PS1") $(partials "$RO/s1")" "1000 aab $S1DATE|1003 apk $S4DATE absent 0"
# (D3) every check reads OUR copy in the staging, never the file that travelled ($SX1): the arguments of each execve of
# apk-entries.py and of release-key.sh verify in the run's trace, and the verify container's mount (the shim)
s4argv() {   # s4argv NAME: the arguments after NAME of every execve of bash or python3 running NAME, joined by |
    python3 -I - "$T/trace/s4.log" "$1" <<'EOF'
import re, sys
for line in open(sys.argv[1], errors='replace'):
    m = re.match(r'^\d+ +execve\("[^"]*", \[(.*?)\], \[', line)
    if not m:
        continue
    argv = re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1))
    if not argv or argv[0].rsplit('/', 1)[-1] not in ('bash', 'python3'):
        continue   # readlink and dirname of the script's own path are not runs of it
    hit = [k for k, s in enumerate(argv) if s == sys.argv[2] or s.endswith('/' + sys.argv[2])]
    if hit:
        print(' '.join(argv[hit[0] + 1:]), end='|')
EOF
}
S4STG='/\.Platurum-0\.1\.0-apk\.partial\.[A-Za-z0-9]{6}/'
ok_eq S4 "(D3) apk-entries.py and release-key.sh verify got the staging's copy, the verify container mounted it" \
    "$(s4argv apk-entries.py | sed -E "s#$S4STG#/.STAGING/#g") $(s4argv release-key.sh | sed -E "s#$S4STG#/.STAGING/#g") $(mounts_of verify | sed -E "s#$S4STG#/.STAGING/#g")" \
    "$PS1/$UNS.apk $RO/s1/.STAGING/Platurum-0.1.0-arm64-v8a.apk $DT| verify --expect $RR/keys/kaab/developer.cert-sha256 $RO/s1/.STAGING/Platurum-0.1.0-arm64-v8a.apk| $RO/s1/.STAGING/Platurum-0.1.0-arm64-v8a.apk:/in/input.apk:ro|"

# S5: finish refusals — each: exit code, its text, log unchanged, no -apk folder, the kept APK kept
s5_root() {   # s5_root NAME: a root and log of its own with v0.1.0's AAB released and its APK kept
    S5L=$(logs "l$1"); br; rr_nott "$1-aab" v0.1.0 --sign aab --codes-log "$S5L" --key-dir "$RR/keys/kaab" --out-root "$RO/$1"
    [ "$RC" = 0 ] || echo "selftest: $1: the AAB run failed"
}
s5() {   # s5 CELL ID SIGNED APK_ENTRIES_LINE RELEASE_TAG_LINE WHAT
    local cell=$1 id=$2 f=$3 l1=$4 l2=$5 what=$6 h
    h=$(cat "$S5L")
    rr "$id" v0.1.0 --finish "$f" --codes-log "$S5L" --key-dir "${S5K:-$RR/keys/kaab}" --out-root "$S5R"
    ok_eq "$cell" "$what: exit code, the lines, log unchanged, no -apk folder, the kept APK kept" \
        "$RC $([ -z "$l1" ] && echo 1 || inerr "$id" "$l1") $(inerr "$id" "$l2") $([ "$(cat "$S5L")" = "$h" ] && echo same) $(absent "$S5R/Platurum-0.1.0-apk") $(absent "$S5R/.pending/Platurum-0.1.0-apk") $(partials "$S5R")" \
        "1 1 1 same absent present 0"
}
s5_root s5; S5R="$RO/s5"
NOTK="release-tag: refused: %s is not the kept $UNS.apk plus a v2 + v3 signature of the developer certificate $DT (the line above names the difference); nothing was changed — export it again and sign the exported file with make token-sign"
# shellcheck disable=SC2059
s5 S5a s5a "$AE/s1.apk" "apk-entries: refused: the signed APK differs from the unsigned build at offset $E1OFF (inside the entries)" "$(printf "$NOTK" "$AE/s1.apk")" "an entry byte changed, validly signed"
# shellcheck disable=SC2059
s5 S5b s5b "$AE/s2.apk" "apk-entries: refused: the signing block holds a pair with id 0x2146444e (only v2, v3 and padding are allowed)" "$(printf "$NOTK" "$AE/s2.apk")" "a foreign pair in the block"
# shellcheck disable=SC2059
s5 S5c s5c "$AE/s10.apk" "apk-entries: refused: the v2 signer certificate is $DA, expected $DT" "$(printf "$NOTK" "$AE/s10.apk")" "signed by another key (dev-a)"
# S5d: the travelled copy altered and its .sha256 rewritten to match, then signed by the laptop's token: compared with OUR copy
mkdir -m 700 "$RR/st/x5"
rr s5d-x v0.1.0 --export "$RR/st/x5" --codes-log "$S5L" --out-root "$S5R"
X5="$RR/st/x5/Platurum-0.1.0-arm64-v8a-unsigned.apk"
X5OFF=$(blk flip-entry "$X5" "$X5.new"); mv -f -- "$X5.new" "$X5"; ( cd "$RR/st/x5" && sha256sum -- "$(basename -- "$X5")" > "$X5.sha256" )
rk s5d-t sign --token --expect "$KD/dev-t.cert-sha256" --pin-file "$TP" --module softhsm --softhsm-dir "$H/rt" "$X5" "$RR/st/x5/s.apk"
ok_eq S5d "fixture: the altered travelled copy passes its own (rewritten) .sha256 and is signed by the token" \
    "$(cd "$RR/st/x5" && LC_ALL=C sha256sum -c Platurum-0.1.0-arm64-v8a-unsigned.apk.sha256 2>&1) $RC" "Platurum-0.1.0-arm64-v8a-unsigned.apk: OK 0"
# shellcheck disable=SC2059
s5 S5d s5d "$RR/st/x5/s.apk" "apk-entries: refused: the signed APK differs from the unsigned build at offset $X5OFF (inside the entries)" "$(printf "$NOTK" "$RR/st/x5/s.apk")" "the travelled copy altered, validly signed"
# shellcheck disable=SC2059
s5 S5g s5g "$AE/s8.apk" "apk-entries: refused: the v2 signer certificate is $DB, expected $DT" "$(printf "$NOTK" "$AE/s8.apk")" "v2 of dev-b, v3 of dev-t with a lineage dev-b -> dev-t"
ln -s -- "$AE/s0.apk" "$RR/st/link.apk"
s5 S5h s5h "$RR/st/link.apk" "" "release-tag: refused: $RR/st/link.apk is a symbolic link; give the signed file itself; nothing was changed" "a symbolic link"
kdl kaab2 "developer.cert-sha256=$KD/dev-t.cert-sha256" "${UPL[@]}"; cp -- "$AE/s0.apk" "$RR/keys/kaab2/x.apk"
S5K="$RR/keys/kaab2" s5 S5i s5i "$RR/keys/kaab2/x.apk" "" "release-tag: refused: $RR/keys/kaab2/x.apk is inside the key directory $RR/keys/kaab2; nothing was changed" "a file inside the key directory"
{ cat -- "$AE/s0.apk"; head -c 1048577 /dev/zero; } > "$AE/big.apk"
s5 S5j s5j "$AE/big.apk" "" "release-tag: refused: $AE/big.apk is larger than the kept APK plus 1 MiB, so it is not its signed copy; nothing was changed" "larger than the kept APK plus 1 MiB"
# S5e (A2): the KEPT copy altered and a file validly signed from it: the byte proof passes, only the re-hash catches it
cp -- "$AE/u1.apk" "$S5R/.pending/Platurum-0.1.0-apk/$UNS.apk"
ok_eq S5e "fixture: apk-entries itself accepts S1 against the altered kept copy (only the hash rule can refuse)" \
    "$(apk_entries "$S5R/.pending/Platurum-0.1.0-apk/$UNS.apk" "$AE/s1.apk" "$DT" | cut -d' ' -f1-3)" "0 apk-entries: OK"
s5 S5e s5e "$AE/s1.apk" "" "release-tag: refused: the kept unsigned APK in $S5R/.pending/Platurum-0.1.0-apk is not the build recorded with it (its sha256 differs); nothing was changed — build the website APK again: make release TAG=v0.1.0 SIGN=apk" "the kept copy altered"
# S5f: no kept APK at all
S5L=$(logs ls5f); S5R="$RO/s5f"
rr s5f v0.1.0 --finish "$AE/s0.apk" --codes-log "$S5L" --key-dir "$RR/keys/kaab" --out-root "$S5R"
ok_eq S5f "no kept APK: exit code, the refusal, nothing logged, no folder" \
    "$RC $(inerr s5f "release-tag: refused: no unsigned APK of v0.1.0 is kept in $S5R/.pending/Platurum-0.1.0-apk; make release TAG=v0.1.0 SIGN=aab keeps one (or sign the website APK on this computer: SIGN=apk)") $(wc -c < "$S5L") $(absent "$S5R/Platurum-0.1.0-apk")" \
    "1 1 0 absent"
# s5_after ID: the state after a refused finish in S5R — log unchanged (H5), no -apk folder, the kept APK kept, no staging
s5_after() { echo "$([ "$(cat "$S5L")" = "$H5" ] && echo same) $(absent "$S5R/Platurum-0.1.0-apk") $(absent "$S5R/.pending/Platurum-0.1.0-apk") $(partials "$S5R")"; }
# S5k (A-F1): the right certificate and the byte proof passes, but the v2 and v3 signatures are broken: only the verify
# step (release-key.sh verify, after apk-entries.py) can refuse it; each cell below has a root of its own
blk forge "$AE/s0.apk" "$AE/sk.apk"
ok_eq S5k "fixture: S0 with the last byte of its v2 and of its v3 signature flipped (2 bytes differ): apk-entries accepts it, own apksigner verify refuses it" \
    "$(apk_entries "$AE/u.apk" "$AE/sk.apk" "$DT") $(cmp -l -- "$AE/s0.apk" "$AE/sk.apk" | wc -l) $(own_verify sk.apk | head -n1)" \
    "0 apk-entries: OK $UENT entries 2 rc 1"
s5_root s5k; S5R="$RO/s5k"; H5=$(cat "$S5L")
rr s5k v0.1.0 --finish "$AE/sk.apk" --codes-log "$S5L" --key-dir "$RR/keys/kaab" --out-root "$S5R"
ok_eq S5k "finish of broken signatures: exit code, apk-entries' OK line, the verify step's refusal (staging name as .STAGING), log unchanged, no -apk folder, the kept APK kept, no staging" \
    "$RC $(inout s5k "apk-entries: OK $UENT entries") $(sed -E "s#$S4STG#/.STAGING/#" "$T/io/s5k.err" | grep -cxF "release-tag: FAILED at step verify (exit 1): release-key.sh verify $S5R/.STAGING/Platurum-0.1.0-arm64-v8a.apk") $(s5_after)" \
    "1 1 1 same absent present 0"
# S5l (B-4): after the AAB run kept the APK, the tag moved to another commit of the same version on platurum: refused
# (the kept APK is bound to the commit it was built from); the tag and the branch are put back right after the run
s5_root s5l; S5R="$RO/s5l"; H5=$(cat "$S5L")
TIP5=$(rgit rev-parse refs/heads/platurum)
C1B=$(rgit commit-tree -p "$TIP5" -m c1b "$C1^{tree}")
rgit update-ref refs/heads/platurum "$C1B"; rgit tag -f v0.1.0 "$C1B" >/dev/null 2>&1
S5LF="$(rgit show "$C1B:electrum/version.py" | grep -cxF "PLATURUM_VERSION = '0.1.0'") $(rgit merge-base --is-ancestor "$C1B" refs/heads/platurum && echo on) $(rgit rev-parse 'refs/tags/v0.1.0^{commit}')"
rr s5l v0.1.0 --finish "$AE/s0.apk" --codes-log "$S5L" --key-dir "$RR/keys/kaab" --out-root "$S5R"
rgit tag -f v0.1.0 "$C1" >/dev/null 2>&1; rgit update-ref refs/heads/platurum "$TIP5"
ok_eq S5l "fixture (own git): the new commit carries version 0.1.0, lies on platurum, the tag named it; then tag and branch put back" \
    "$S5LF $(rgit rev-parse 'refs/tags/v0.1.0^{commit}') $(rgit rev-parse refs/heads/platurum)" "1 on $C1B $C1 $TIP5"
ok_eq S5l "finish after the tag moved: exit code, the refusal, log unchanged, no -apk folder, the kept APK kept, no staging" \
    "$RC $(inerr s5l "release-tag: refused: $S5R/.pending/Platurum-0.1.0-apk/pending.txt is not the pending APK of v0.1.0 ($C1B, versionCode 1003, arm64-v8a, rehearsal: yes); nothing was changed") $(s5_after)" \
    "1 1 same absent present 0"
# S5m (A-F2): a Syncthing peer puts a symbolic link in place of the signed file between finish's checks and its copy.
# The selftest's cp stand-in (first in PATH for this run only) does exactly that just before the copy of that one file,
# then runs the real cp; the link points to a validly signed file, so only the check of the copy itself can refuse it
mkdir -m 700 "$RR/cpshim" "$RR/st/x5m"
{
    echo '#!/bin/bash'
    printf 'CTL=%q REAL=%q\n' "$RR/ctl/cp-swap" "$(PATH=/usr/local/bin:/usr/bin:/bin command -v cp)"
    printf '%s\n' 'if [ -f "$CTL" ] && [ $# -ge 2 ] && [ "${@: -2:1}" = "$(head -n 1 -- "$CTL")" ]; then' \
        '    rm -f -- "${@: -2:1}"; ln -s -- "$(tail -n 1 -- "$CTL")" "${@: -2:1}"; rm -f -- "$CTL"' \
        'fi' \
        'exec "$REAL" "$@"'
} > "$RR/cpshim/cp"
chmod 700 -- "$RR/cpshim/cp"
cp -- "$AE/s0.apk" "$RR/st/x5m/s.apk"
s5_root s5m; S5R="$RO/s5m"; H5=$(cat "$S5L")
printf '%s\n' "$RR/st/x5m/s.apk" "$AE/s0.apk" > "$RR/ctl/cp-swap"
RK_ENV=("PATH=$RR/cpshim:$T/bin:/usr/local/bin:/usr/bin:/bin")
rr s5m v0.1.0 --finish "$RR/st/x5m/s.apk" --codes-log "$S5L" --key-dir "$RR/keys/kaab" --out-root "$S5R"
ok_eq S5m "fixture: the stand-in put a link to S0 in place of the signed file (own readlink) and used its control file up" \
    "$(readlink -- "$RR/st/x5m/s.apk") $(absent "$RR/ctl/cp-swap")" "$AE/s0.apk absent"
ok_eq S5m "finish of a file turned into a link at its copy: exit code, the refusal, log unchanged, no -apk folder, the kept APK kept, no staging" \
    "$RC $(inerr s5m "release-tag: refused: $RR/st/x5m/s.apk was replaced by a symbolic link or another kind of file while it was copied; nothing was changed") $(s5_after)" \
    "1 1 same absent present 0"

# S6 (acceptance 4): the reverse order — the APK of v0.2.0 signed here (token, SoftHSM), then its AAB
LS6=$(logs ls6)
br
rr s6a v0.2.0 --sign apk "${REH[@]}" --codes-log "$LS6" --key-dir "$RR/keys/kt" --out-root "$RO/s6"
ok_eq S6 "--sign apk v0.2.0: exit code, the -apk folder's files, its manifest's kind, versionCode and signer, one log line, no AAB built into it" \
    "$RC $(cd "$RO/s6/Platurum-0.2.0-apk" && LC_ALL=C ls | tr '\n' ' ')$(head -n1 "$RO/s6/Platurum-0.2.0-apk/manifest.txt") $(grep -cxF 'versionCode: 2003' "$RO/s6/Platurum-0.2.0-apk/manifest.txt") $(grep -cxF 'signed-with: token (softhsm)' "$RO/s6/Platurum-0.2.0-apk/manifest.txt") $(cut -d' ' -f1,2 "$LS6" | paste -sd'|')" \
    "0 Platurum-0.2.0-arm64-v8a.apk SHA256SUMS developer-cert-sha256.txt manifest.txt kind: apk 1 1 2003 apk"
rr_nott s6b v0.2.0 --sign aab --codes-log "$LS6" --key-dir "$RR/keys/kaab" --out-root "$RO/s6"
ok_eq S6 "then --sign aab v0.2.0 (2000 below 2003, other kind): exit code, the OK line, the log, the APK not kept (its code is spent), its note" \
    "$RC $(inout s6b "release-tag: OK: $RO/s6/Platurum-0.2.0-aab") $(cut -d' ' -f1,2 "$LS6" | paste -sd'|') $(absent "$RO/s6/.pending/Platurum-0.2.0-apk") $(inout s6b 'release-tag: note: the unsigned APK of v0.2.0 is not kept for release-finish: versionCode 2003 of v0.2.0 (the APK) is not above every APK code already released (highest: 2003)')" \
    "0 1 2003 apk|2000 aab absent 1"
# S7: the code rule — (a) a re-run of the AAB, (b) a code released as the other kind, (c) a version below a released one
cp -- "$LS1" "$RR/logs/ls7a"
r24 S7a s7a 'release-tag: refused: versionCode 1000 of v0.1.0 (the AAB) is not above every AAB code already released (highest: 1000)' \
    "(a) the AAB of v0.1.0 again" v0.1.0 --sign aab --codes-log "$RR/logs/ls7a" --key-dir "$RR/keys/kaab" --out-root "$RO/s7a"
L7B=$(logs ls7b); lline 1003 0.1.0 v0.1.0 "$C1" "$DT" | sed 's/ apk / aab /' > "$L7B"
r24 S7b s7b 'release-tag: refused: versionCode 1003 of v0.1.0 (the APK) is already released as an AAB' \
    "(b) the APK's code on the log as an AAB" v0.1.0 --sign apk "${REH[@]}" --codes-log "$L7B" --key-dir "$RR/keys/kt" --out-root "$RO/s7b"
L7C=$(logs ls7c); lline 2003 0.2.0 v0.2.0 "$C5" "$DT" > "$L7C"
r24 S7c s7c 'release-tag: refused: versionCode 1000 of v0.1.0 (the AAB) belongs to version 0.1.0, below version 0.2.0 already released (versionCode 2003)' \
    "(c) the AAB of v0.1.0 after the APK of v0.2.0" v0.1.0 --sign aab --codes-log "$L7C" --key-dir "$RR/keys/kaab" --out-root "$RO/s7c"
# S8: the forms of the new folders
mkdir -p "$RO/s8a/Platurum-0.0.9-aab" "$RO/s8b/Platurum-0.0.9-apk"
printf 'kind: aab\nversionCode: 93\naab-versionCode: 90\nrehearsal: yes\n' > "$RO/s8a/Platurum-0.0.9-aab/manifest.txt"
printf 'kind: aab\nversionCode: 93\nrehearsal: yes\n' > "$RO/s8b/Platurum-0.0.9-apk/manifest.txt"
r24 S8a s8a "release-tag: refused: $RO/s8a/Platurum-0.0.9-aab/manifest.txt of an AAB release may not hold a versionCode line" \
    "an -aab manifest with a versionCode line" v0.2.0 --sign aab --codes-log "$(logs ls8a)" --key-dir "$RR/keys/kaab" --out-root "$RO/s8a"
r24 S8b s8b "release-tag: refused: $RO/s8b/Platurum-0.0.9-apk/manifest.txt must hold the one line kind: apk" \
    "an -apk folder whose manifest says kind: aab" v0.2.0 --sign aab --codes-log "$(logs ls8b)" --key-dir "$RR/keys/kaab" --out-root "$RO/s8b"
# S9: finish as a codes-log writer — the APK of v0.2.0 released after v0.1.0's AAB: v0.1.0's kept APK is dead
LS9=$(logs ls9)
br
rr_nott s9a v0.1.0 --sign aab --codes-log "$LS9" --key-dir "$RR/keys/kaab" --out-root "$RO/s9"
rr s9b v0.2.0 --sign apk "${REH[@]}" --codes-log "$LS9" --key-dir "$RR/keys/kt" --out-root "$RO/s9"
ok_eq S9 "--sign apk v0.2.0 next to v0.1.0's kept APK: exit code, the note naming it dead" \
    "$RC $(inout s9b "release-tag: note: $RO/s9/.pending/Platurum-0.1.0-apk can no longer be finished (versionCode 1003: is not above every APK code already released (highest: 2003)); delete it by hand")" "0 1"
H9=$(cat "$LS9")
rr s9 v0.1.0 --finish "$AE/s0.apk" --codes-log "$LS9" --key-dir "$RR/keys/kaab" --out-root "$RO/s9"
ok_eq S9 "finish of the dead v0.1.0: exit code, D5 (a), log unchanged, no folder, the kept APK kept" \
    "$RC $(inerr s9 'release-tag: refused: versionCode 1003 of v0.1.0 (the APK) is not above every APK code already released (highest: 2003)') $([ "$(cat "$LS9")" = "$H9" ] && echo same) $(absent "$RO/s9/Platurum-0.1.0-apk") $(absent "$RO/s9/.pending/Platurum-0.1.0-apk")" \
    "1 1 same absent present"
# S11 (A6): exporting that dead kept APK is refused; the token is never touched for it
mkdir -m 700 "$RR/st/x11"
rr s11 v0.1.0 --export "$RR/st/x11" --codes-log "$LS9" --out-root "$RO/s9"
ok_eq S11 "export of a dead kept APK: exit code, the refusal, nothing written" \
    "$RC $(inerr s11 'release-tag: refused: the kept unsigned APK of v0.1.0 can no longer be released (versionCode 1003 of v0.1.0 (the APK) is not above every APK code already released (highest: 2003)); nothing was exported — release the website APK of a newer version instead (make release TAG=<newer> SIGN=apk, or its SIGN=aab and export)') $(ls -A "$RR/st/x11" | wc -l)" "1 1 0"
# S10 (P1): the new folders are sources of codes — a HIGHER version's -apk and -aab folder in the root
mkdir -p "$RO/s10a/Platurum-0.3.0-apk" "$RO/s10b/Platurum-0.3.0-aab"
printf 'kind: apk\nversionCode: 3003\nrehearsal: yes\n' > "$RO/s10a/Platurum-0.3.0-apk/manifest.txt"
printf 'kind: aab\naab-versionCode: 3000\nrehearsal: yes\n' > "$RO/s10b/Platurum-0.3.0-aab/manifest.txt"
r24 S10a s10a 'release-tag: refused: versionCode 2003 of v0.2.0 (the APK) is not above every APK code already released (highest: 3003)' \
    "a Platurum-0.3.0-apk folder, an empty log" v0.2.0 --sign apk "${REH[@]}" --codes-log "$(logs ls10a)" --key-dir "$RR/keys/kt" --out-root "$RO/s10a"
r24 S10b s10b 'release-tag: refused: versionCode 2000 of v0.2.0 (the AAB) is not above every AAB code already released (highest: 3000)' \
    "a Platurum-0.3.0-aab folder, an empty log" v0.2.0 --sign aab --codes-log "$(logs ls10b)" --key-dir "$RR/keys/kaab" --out-root "$RO/s10b"
# S12 (D8): --sign aab whose rename fails after the log; the next run names the staging with the AAB's code and folder
L12=$(logs ls12)
RK_STRACE=(-e trace=execve,rename,renameat,renameat2 -e inject=rename,renameat,renameat2:error=EIO)
br
rr s12 v0.1.0 --sign aab --codes-log "$L12" --key-dir "$RR/keys/kaab" --out-root "$RO/s12"
S12S=$(find "$RO/s12" -maxdepth 1 -name '.Platurum-0.1.0-aab.partial.*')
ok_eq S12 "--sign aab, the rename fails after the log: exit code, the line (the AAB's code and -aab folder), the log, nothing kept, no pending staging" \
    "$RC $(grep -cxF "release-tag: code 1000 is logged; the files are in $S12S (move it to $RO/s12/Platurum-0.1.0-aab by hand)" "$T/io/s12.err") $(cut -d' ' -f1,2 "$L12") $(absent "$RO/s12/.pending/Platurum-0.1.0-apk") $(find "$RO/s12/.pending" -mindepth 1 2>/dev/null | wc -l)" \
    "1 1 1000 aab absent 0"
br
rr s12b v0.1.0 --sign aab --codes-log "$L12" --key-dir "$RR/keys/kaab" --out-root "$RO/s12"
ok_eq S12 "the next run: the note names the staging as the release logged as 1000, to move to -aab; the refusal (a)" \
    "$RC $(inout s12b "release-tag: note: $S12S holds the release logged as versionCode 1000: move it to $RO/s12/Platurum-0.1.0-aab by hand (it is not reused)") $(inerr s12b 'release-tag: refused: versionCode 1000 of v0.1.0 (the AAB) is not above every AAB code already released (highest: 1000)') $(dB)" \
    "1 1 1 0"

# ---------- MS: the Makefile's new targets (make -n and refusals) ----------
mk ms1 -n release TAG=v0.1.0 KEY_DIR="$T/mrt" SIGN=aab
mk ms1b -n release TAG=v0.1.0 KEY_DIR="$T/mrt" SIGN=apk
ok_eq MS1 "make -n release SIGN=aab / SIGN=apk: the recipe lines" \
    "$(grep -cxF 'bash release-tag.sh "$TAG" --key-dir "$KEY_DIR" --sign-with token --sign aab ${RELEASE_ROOT:+--out-root "$RELEASE_ROOT"} ${SEED_CACHE:+--seed-cache "$SEED_CACHE"}' "$T/io/ms1.out") $(grep -cxF 'bash release-tag.sh "$TAG" --key-dir "$KEY_DIR" --sign-with token --sign apk ${RELEASE_ROOT:+--out-root "$RELEASE_ROOT"} ${SEED_CACHE:+--seed-cache "$SEED_CACHE"}' "$T/io/ms1b.out")" "1 1"
mk ms2 release TAG=v0.1.0 KEY_DIR="$T/mrt" SIGN=bogus-sign-MS2
ok_eq MS2 "SIGN=bogus: make's exit code, the line, the value not echoed" \
    "$RC $(grep -cx 'release: SIGN must be both, aab or apk' "$T/io/ms2.err") $(cat -- "$T/io/ms2.out" "$T/io/ms2.err" | grep -c bogus-sign-MS2)" "2 1 0"
RK_ENV=(SIGN=aab EXPORT=/x SIGNED=/y)
mk ms3 -n release TAG=v0.1.0 KEY_DIR="$T/mrt"
ok_eq MS3 "SIGN, EXPORT, SIGNED from the environment ignored: --sign both" "$(grep -c -- '--sign both' "$T/io/ms3.out") $(grep -c -- '--sign aab' "$T/io/ms3.out")" "1 0"
mk ms4 -n release-export TAG=v0.1.0 EXPORT=/abs/x
mk ms4b -n release-finish TAG=v0.1.0 SIGNED=/abs/s.apk KEY_DIR="$T/mrt"
mk ms4c -n password-file KEY_DIR="$T/mrt"
mk ms4d -n pepk KEY_DIR="$T/mrt" PEPK_JAR=/abs/pepk.jar ENC_KEY=/abs/enc.pem OUT=/abs/o.zip
ok_eq MS4 "make -n release-export, release-finish, password-file, pepk: the recipe lines" \
    "$(grep -cxF 'bash release-tag.sh "$TAG" --export "$EXPORT" ${RELEASE_ROOT:+--out-root "$RELEASE_ROOT"}' "$T/io/ms4.out") $(grep -cxF 'bash release-tag.sh "$TAG" --finish "$SIGNED" --key-dir "$KEY_DIR" ${RELEASE_ROOT:+--out-root "$RELEASE_ROOT"}' "$T/io/ms4b.out") $(grep -cxF 'bash release-key.sh password-file --dir "$KEY_DIR" --name upload' "$T/io/ms4c.out") $(grep -cxF 'bash release-key.sh pepk --dir "$KEY_DIR" --name "$KEY_NAME" --jar "$PEPK_JAR" --enc-key "$ENC_KEY" --out "$OUT"' "$T/io/ms4d.out")" \
    "1 1 1 1"
mk ms5 release-export TAG=v0.1.0 EXPORT=rel/x
mk ms5b release-finish TAG=v0.1.0 SIGNED=rel/s.apk KEY_DIR="$T/mrt"
mk ms5c pepk KEY_DIR="$T/mrt" PEPK_JAR=rel.jar ENC_KEY=/abs/enc.pem OUT=/abs/o.zip
ok_eq MS5 "relative EXPORT, SIGNED, PEPK_JAR: make's exit codes, the lines" \
    "$RC $(grep -cx 'release: EXPORT must be an absolute path' "$T/io/ms5.err") $(grep -cx 'release: SIGNED must be an absolute path' "$T/io/ms5b.err") $(grep -cx 'release keys: PEPK_JAR must be an absolute path' "$T/io/ms5c.err")" "2 1 1 1"

# ---------- PW: password-file (BR-252) on a pseudo-terminal ----------
pwdir() { mkdir -m 700 "$1"; cp -p -- "$MK/upload.p12" "$MK/upload.cert.pem" "$MK/upload.cert-sha256" "$1/"; chmod 600 "$1/upload.p12"; }
pwdir "$T/pwk"; pwdir "$T/pwk2"
rk_tty pw1 "Password for key 'upload': =$MK/upload.password" "Repeat the password for key 'upload': =$MK/upload.password" -- \
    password-file --dir "$T/pwk" --name upload
ok_eq PW1 "the upload key's password typed twice: exit code, the line, the file 0600 = the key's password, it opens the key (own keytool), no staging left" \
    "$RC $(tr -d '\r' < "$T/tty/pw1.typescript" | grep -cxF "password file: $T/pwk/upload.password (0600)") $(stat -c %a -- "$T/pwk/upload.password" 2>&1) $(cmp -s "$T/pwk/upload.password" "$MK/upload.password" && echo same) $(ks_digest "$T/pwk/upload.p12" "$T/pwk/upload.password") $(leftovers "$T/pwk" '.password.*')" \
    "0 1 600 same $DMU 0"
mkpw pwwrong
rk_tty pw2 "Password for key 'upload': =$T/secrets/pwwrong.pw" "Repeat the password for key 'upload': =$T/secrets/pwwrong.pw" -- \
    password-file --dir "$T/pwk2" --name upload
ok_eq PW2 "a wrong password typed twice: exit code, the check's line, no file, no staging left" \
    "$RC $(tr -d '\r' < "$T/tty/pw2.typescript" | grep -cxF "release-key: check failed: $T/pwk2/upload.p12 does not open with the password from the typed password") $(absent "$T/pwk2/upload.password") $(leftovers "$T/pwk2" '.password.*')" \
    "1 1 absent 0"
H_PW=$(sha "$T/pwk/upload.password")
rk pw3 password-file --dir "$T/pwk" --name upload
ok_eq PW3 "the file exists: exit code, the refusal, unchanged" \
    "$RC $(inerr pw3 "release-key: refused: $T/pwk/upload.password already exists") $(sha "$T/pwk/upload.password")" "1 1 $H_PW"
pwdir "$RR/st/pwk"
rk pw4 password-file --dir "$RR/st/pwk" --name upload
ok_eq PW4 "a key directory in a Syncthing folder: exit code, the refusal, no file" \
    "$RC $(inerr pw4 "release-key: refused: $RR/st/pwk is inside a Syncthing folder ($RR/st)") $(absent "$RR/st/pwk/upload.password")" "1 1 absent"

# ---------- PE: pepk (BR-361) with a fake PEPK jar compiled in the builder image ----------
mkdir -m 700 "$T/pkin" "$T/pkout" "$T/pkjar"
cat > "$T/pkjar/FakePepk.java" <<'EOF'
import java.nio.file.*;
import java.util.*;
// the selftest's stand-in for Google's PEPK: writes its arguments, whether it can read the keystore and the names of
// the network interfaces it sees (read from the kernel; it never tries to connect anywhere) into --output (as the zip).
// When the encryption key file reads "LINK <path>", it makes --output a symbolic link to <path> instead (PE5).
public class FakePepk {
    public static void main(String[] a) throws Exception {
        String out = null;
        List<String> lines = new ArrayList<>(Arrays.asList(a));
        for (String s : a) if (s.startsWith("--output=")) out = s.substring(9);
        String enc = new String(Files.readAllBytes(Paths.get("/w/encryption_public_key.pem"))).trim();
        if (enc.startsWith("LINK ")) { Files.createSymbolicLink(Paths.get(out), Paths.get(enc.substring(5))); return; }
        lines.add("key: " + (Files.isReadable(Paths.get("/k/key.p12")) ? "readable" : "unreadable"));
        List<String> nics = new ArrayList<>();
        for (java.net.NetworkInterface n : Collections.list(java.net.NetworkInterface.getNetworkInterfaces())) nics.add(n.getName());
        Collections.sort(nics);
        lines.add("network: " + String.join(" ", nics));
        Files.write(Paths.get(out), String.join("\n", lines).concat("\n").getBytes());
    }
}
EOF
own_box "$T/pkjar:/j:rw" -- 'cd /j && javac --release 21 -d /j/c FakePepk.java && printf "Main-Class: FakePepk\n" > m.txt && jar cfm /j/pepk.jar m.txt -C /j/c . && echo built' < /dev/null > "$T/pkjar/build.log" 2>&1
cp -- "$T/pkjar/pepk.jar" "$T/pkin/pepk.jar" 2>/dev/null
printf -- '-----BEGIN PUBLIC KEY-----\nfake\n-----END PUBLIC KEY-----\n' > "$T/pkin/enc.pem"
ok_eq PE0 "fixture: the fake PEPK jar built in the builder image" "$(grep -c '^built$' "$T/pkjar/build.log") $(absent "$T/pkin/pepk.jar")" "1 present"
shim_mark
rk_tty pepk1 -- pepk --dir "$MK" --name developer --jar "$T/pkin/pepk.jar" --enc-key "$T/pkin/enc.pem" --out "$T/pkout/developer-pepk.zip"
ok_eq PE1 "pepk: exit code, the jar's sha256 line (own sha256sum), OUT 0600, its content (PEPK's argv, the key readable, its network interfaces: lo only), no staging left" \
    "$RC $(tr -d '\r' < "$T/tty/pepk1.typescript" | grep -cxF "PEPK jar SHA-256: $(sha "$T/pkin/pepk.jar")") $(stat -c %a -- "$T/pkout/developer-pepk.zip" 2>&1) $(tr '\n' '|' < "$T/pkout/developer-pepk.zip") $(leftovers "$T/pkout" '.pepk.*')" \
    "0 1 600 --keystore=/k/key.p12|--alias=developer|--output=/out/out.zip|--include-cert|--rsa-aes-encryption|--encryption-key-path=/w/encryption_public_key.pem|key: readable|network: lo| 0"
ok_eq PE1 "the pepk container's mounts (the shim): exactly the keystore, the jar, the key ro and the staging rw" \
    "$(mounts_of pepk | sed -E 's#/\.pepk\.[A-Za-z0-9]{6}:#/.pepk.X:#')" \
    "$MK/developer.p12:/k/key.p12:ro|$T/pkin/pepk.jar:/w/pepk.jar:ro|$T/pkin/enc.pem:/w/encryption_public_key.pem:ro|$T/pkout/.pepk.X:/out:rw|"
H_PK=$(sha "$T/pkout/developer-pepk.zip")
shim_mark
rk_tty pepk2 -- pepk --dir "$MK" --name developer --jar "$T/pkin/pepk.jar" --enc-key "$T/pkin/enc.pem" --out "$T/pkout/developer-pepk.zip"
ok_eq PE2 "OUT exists: exit code, the refusal, unchanged, no container" \
    "$RC $(tr -d '\r' < "$T/tty/pepk2.typescript" | grep -cxF "release-key: refused: $T/pkout/developer-pepk.zip already exists; it is never overwritten") $(sha "$T/pkout/developer-pepk.zip") $(runs_of pepk)" "1 1 $H_PK 0"
rk_tty pepk3 -- pepk --dir "$MK" --name developer --jar "$T/pkin/pepk.jar" --enc-key "$T/pkin/enc.pem" --out "$RREPO/x.zip"
ok_eq PE3 "OUT inside a git work tree: exit code, the refusal, nothing written" \
    "$RC $(tr -d '\r' < "$T/tty/pepk3.typescript" | grep -cxF "release-key: refused: $RREPO/x.zip is inside a git work tree ($RREPO)") $(absent "$RREPO/x.zip")" "1 1 absent"
mk pepk4 pepk KEY_DIR="$MK" PEPK_JAR="$T/pkin/pepk.jar" ENC_KEY="$T/pkin/enc.pem" OUT="$T/pkout/other.zip"
ok_eq PE4 "make pepk without a terminal: make's exit code, the refusal, nothing written" \
    "$RC $(inerr pepk4 "release-key: refused: PEPK asks for the keystore's passwords: it needs a terminal") $(absent "$T/pkout/other.zip")" "2 1 absent"
# PE5 (A-F7): the jar makes its output a symbolic link to a file of this computer: refused after the container, the link
# neither followed (the file's mode and content) nor placed; the terminal echoes a NUL as ^@ after the container
printf 'victim\n' > "$T/pkin/victim"; chmod 644 -- "$T/pkin/victim"
printf 'LINK %s\n' "$T/pkin/victim" > "$T/pkin/enc-link.pem"
shim_mark
rk_tty pepk5 -- pepk --dir "$MK" --name developer --jar "$T/pkin/pepk.jar" --enc-key "$T/pkin/enc-link.pem" --out "$T/pkout/link.zip"
ok_eq PE5 "the jar's output a symbolic link: exit code, the refusal, no OUT (not even a link), the link's target unchanged, one container run, no staging left" \
    "$RC $(tr -d '\r' < "$T/tty/pepk5.typescript" | sed 's/^\(\^@\)*//' | grep -cxF "release-key: refused: the PEPK output is a symbolic link, not a file; nothing was written to $T/pkout/link.zip") $(ls -A "$T/pkout" | grep -cxF link.zip) $(stat -c %a -- "$T/pkin/victim") $(cat "$T/pkin/victim") $(runs_of pepk) $(leftovers "$T/pkout" '.pepk.*')" \
    "1 1 0 644 victim 1 0"

# ========== BR-252 (track play-upload): play-upload.py against a stub of the API, never a network ==========
# play-upload.py runs from a throwaway git repository holding a byte-identical copy of it (PU0), the release notes of the
# tree and empty catalogue files of locale/po, its own codes log and tags; the releases are hand-made
# Platurum-<V>-aab/ directories of a random AAB. The key is an invented RSA key in an invented service-account JSON
# (uploader@example-project.iam.gserviceaccount.com) in a temporary KEY_DIR beside decoy upload.p12, upload.password and
# developer.token-pin files. The API is a stub (stdlib Python in the builder image, --network none, label
# platurum.selftest): the product's containers join ITS network namespace (--stub), which has no route out. The stub
# logs every request (never the bearer: auth=ok|wrong|missing), keeps each JWT assertion for the host's openssl, answers
# by a control file, and HOLDS every request until the reader below has read the argv and environment of every process
# of the requesting container (PU5b) and grepped the product's live private directory (PU5b, E5). The shim's guard lets
# a container be made only with --network none or the stub's (PU16); real mode is run once with a fake docker first in
# PATH and DOCKER_HOST at a missing socket (PU15). Nothing here can reach a network.
PU="$T/pu"; PUREPO="$PU/repo"; PUREL="$PUREPO/contrib/platurum/release"; PUPY="$PUREL/play-upload.py"; PULOG="$PUREL/released-codes.txt"
mkdir -p "$PU"/{stub,keys,r,g/io,fake15,v,sync/keys,k0,k1,k2,k3,k6,k7}
mkdir "$PU/sync/.stfolder"
pgit() { GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git -C "$PUREPO" -c user.name=selftest -c user.email=selftest@invalid \
    -c commit.gpgsign=false -c tag.gpgsign=false "$@"; }
mkdir -p "$PUREL" "$PUREPO/contrib/platurum/locale/po"
GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git init -q -b platurum "$PUREPO"
cp -- "$SELF_DIR/play-upload.py" "$PUREL/"
cp -r -- "$REPO/contrib/platurum/release-notes" "$PUREPO/contrib/platurum/"
# the fixture models the commit of v1.0.2: only the notes of 1.0.1 and 1.0.2 belong in it (the tree's later versions,
# 1.0.3 on, would collide with the invented 1.0.3, 1.0.4 and 1.0.6 below — BR-414)
find "$PUREPO/contrib/platurum/release-notes" -mindepth 1 -maxdepth 1 -type d ! -name 1.0.1 ! -name 1.0.2 -exec rm -r -- {} +
for f in "$REPO"/contrib/platurum/locale/po/*.po; do : > "$PUREPO/contrib/platurum/locale/po/$(basename -- "$f")"; done
pgit add contrib/platurum/release/play-upload.py contrib/platurum/release-notes contrib/platurum/locale/po
pgit commit -qm c2; pgit tag v1.0.2; PC2=$(pgit rev-parse HEAD)
NOTES="$PUREPO/contrib/platurum/release-notes"
# v1.0.3: the de_DE notes over 500 characters; v1.0.4: no ru_RU notes; v1.0.6: a catalogue kk_KZ the table has no row for
pgit checkout -q -b n3 v1.0.2
mkdir "$NOTES/1.0.3"; cp -- "$NOTES"/1.0.2/*.txt "$NOTES/1.0.3/"
for i in 1 2 3 4 5; do printf '• %s\n' "$(printf 'Ä%.0s' {1..110})"; done > "$NOTES/1.0.3/de_DE.txt"
pgit add contrib/platurum/release-notes; pgit commit -qm c3; pgit tag v1.0.3; PC3=$(pgit rev-parse HEAD)
pgit checkout -q -b n4 v1.0.2
mkdir "$NOTES/1.0.4"; cp -- "$NOTES"/1.0.2/*.txt "$NOTES/1.0.4/"; rm -- "$NOTES/1.0.4/ru_RU.txt"
pgit add contrib/platurum/release-notes; pgit commit -qm c4; pgit tag v1.0.4; PC4=$(pgit rev-parse HEAD)
pgit checkout -q -b n6 v1.0.2
mkdir "$NOTES/1.0.6"; cp -- "$NOTES"/1.0.2/*.txt "$NOTES/1.0.6/"
: > "$PUREPO/contrib/platurum/locale/po/kk_KZ.po"
for v in 1.0.1 1.0.2 1.0.6; do cp -- "$NOTES/$v/en.txt" "$NOTES/$v/kk_KZ.txt"; done
pgit add contrib/platurum/release-notes contrib/platurum/locale/po; pgit commit -qm c6; pgit tag v1.0.6; PC6=$(pgit rev-parse HEAD)
pgit checkout -q platurum
ok_eq PU0 "LINTER (reads the product file as bytes; a fixture check, not behaviour): the fixture's play-upload.py is the product's; 4 tags; the working tree at v1.0.2" \
    "$(cmp -s -- "$SELF_DIR/play-upload.py" "$PUPY" && echo same) $(pgit tag | wc -l) $([ "$(pgit rev-parse HEAD)" = "$PC2" ] && echo v1.0.2)" "same 4 v1.0.2"

# the codes log of the fixture (the working tree's file, as the product reads it): the product's header, then lines
PU_CERT=$(printf 'c%.0s' {1..64}); PC1=$(printf 'a%.0s' {1..40})
PU_HDR=$(grep '^#' "$SELF_DIR/released-codes.txt")
pu_log() { { printf '%s\n' "$PU_HDR"; printf '%s\n' "$@"; } > "$PULOG"; }
L101="100010 aab arm64-v8a 1.0.1 v1.0.1 $PC1 2026-12-02T15:32:20Z $PU_CERT"
LAPK="100023 apk arm64-v8a 1.0.2 v1.0.2 $PC2 2026-12-03T00:00:00Z $PU_CERT"   # an APK code above: not the AAB's kind
L102="100020 aab arm64-v8a 1.0.2 v1.0.2 $PC2 2026-12-03T00:00:00Z $PU_CERT"
pu_log "$L101" "$L102" "$LAPK"
# the AAB: random bytes; pu_rel ROOT V CODE COMMIT [REHEARSAL]: a release directory as release-tag.sh --sign aab writes it
head -c 262144 /dev/urandom > "$PU/app.aab"
PU_AAB_SHA=$(sha256sum < "$PU/app.aab" | cut -c1-64)
pu_rel() {
    local d="$1/Platurum-$2-aab"
    mkdir -p -- "$d"; cp -- "$PU/app.aab" "$d/Platurum-$2.aab"
    ( cd -- "$d" && sha256sum -- "Platurum-$2.aab" > SHA256SUMS )
    printf '%s\n' "kind: aab" "tag: v$2" "commit: $4" "versionName: $2" "abi: arm64-v8a" "package: app.platurum.wallet" \
        "developer-cert-sha256: $PU_CERT" "rehearsal: ${5:-yes}" "aab: Platurum-$2.aab" "aab-sha256: $PU_AAB_SHA" \
        "aab-versionCode: $3" "unsigned-aab-sha256: $PU_AAB_SHA" "unsigned-aab-build: out/x.aab" "upload-cert-sha256: $PU_CERT" \
        "date: 2026-12-03T00:00:00Z" > "$d/manifest.txt"
}
# the invented service-account key; its secret parts join the pattern file of the whole run (C4*)
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$PU/sa.pem" 2>/dev/null
openssl pkey -in "$PU/sa.pem" -pubout -out "$PU/sa.pub" 2>/dev/null
python3 -I - "$PU/sa.pem" "$PU/keys/play-service-account.json" "$PATS" "$PU/holdlist" "$PU/pemlines" <<'EOF'
import json, os, sys
pem_f, out, pats, hold, pl = sys.argv[1:6]
pem = open(pem_f).read()
body = [l for l in pem.splitlines() if l and not l.startswith('-----')]
lines = [body[1], body[len(body) // 2], body[-2]]
k = {'type': 'service_account', 'project_id': 'example-project', 'private_key_id': os.urandom(20).hex(), 'private_key': pem,
     'client_email': 'uploader@example-project.iam.gserviceaccount.com',
     'client_id': ''.join(str(b % 10) for b in os.urandom(21)), 'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
     'token_uri': 'https://oauth2.googleapis.com/token'}
fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, 'w') as f: json.dump(k, f, indent=2)
with open(pats, 'a') as f: f.write('\n'.join(lines + [k['private_key_id'], k['client_id']]) + '\n')
with open(hold, 'w') as f: f.write(lines[0] + '\n' + 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9' + '\n')
with open(pl, 'w') as f: f.write('\n'.join(lines) + '\n')
EOF
for f in upload.p12 upload.password developer.token-pin; do
    { printf 'decoy-%s-' "$f"; head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n'; echo; } > "$PU/keys/$f"
    cat -- "$PU/keys/$f" >> "$PATS"
done
{ printf 'ya29.selftest-'; head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'; echo; } > "$PU/stub/token"
cat -- "$PU/stub/token" >> "$PATS"; cat -- "$PU/stub/token" >> "$PU/holdlist"
KJ="$PU/keys/play-service-account.json"
# the key in the places it is refused (PU6)
cp -- "$KJ" "$PU/k1/"; chmod 000 "$PU/k1/play-service-account.json"
cp -- "$KJ" "$PU/k2/"; chmod 644 "$PU/k2/play-service-account.json"
cp -- "$KJ" "$PU/k7/"; chmod 640 "$PU/k7/play-service-account.json"
ln -s -- "$KJ" "$PU/k3/play-service-account.json"
mkdir -p "$PUREPO/keys"; cp -- "$KJ" "$PUREPO/keys/"
cp -- "$KJ" "$PU/sync/keys/"
python3 -I - "$KJ" "$PU/k6/play-service-account.json" <<'EOF'
import json, os, sys
k = json.load(open(sys.argv[1])); k['token_uri'] = 'https://evil.example/token'
fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, 'w') as f: json.dump(k, f)
EOF
printf '%s\n' "exec python3 -I -B $(printf '%q' "$PUPY") \"\$@\"" > "$PU/launch.sh"
pu() { local id=$1; shift; RK_SCRIPT="$PU/launch.sh"; rk "$id" "$@"; }
pu_tty() { local id=$1; shift; RK_SCRIPT="$PU/launch.sh"; rk_tty "$id" "$@"; }
pu_ts() { tr -d '\r' < "$T/tty/$1.typescript"; }

# ---------- the stub of the API ----------
cat > "$PU/stub/stub.py" <<'EOF'
import base64, copy, hashlib, json, os, time, urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
D = '/stub'
TOKEN = open(D + '/token').read().strip()
EDIT = 'selftestEdit-01'
A = '/androidpublisher/v3/applications/app.platurum.wallet/edits'
U = '/upload/androidpublisher/v3/applications/app.platurum.wallet/edits/' + EDIT + '/bundles'
N = [0]
# BR-365 (plan v2 D7): the live listings (control 'live', reset when control 'gen' changes), the PUTs of the open edit
# (staged; applied on commit, dropped on delete and on a new insert) and the count of each call in the open edit
LIVE = {'gen': None, 'rows': {}}
STAGED = {}
COUNT = {}
# BR-474: the live images per 'language type' (control 'img_live', reset when control 'img_gen' changes; dumped to
# img-before.<gen>.json when loaded and to img-live.json after every request) and the open edit's copy of them
# (made at insert, applied on commit, dropped on delete); ids L<n> for seeded images, U<n> for uploaded ones
IMG = {'gen': None, 'live': {}, 'staged': None, 'n': 0}
IP = A + '/' + EDIT + '/listings/'
IU = '/upload/androidpublisher/v3/applications/app.platurum.wallet/edits/' + EDIT + '/listings/'

def control():
    try:
        with open(D + '/control.json') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

def log(rec):
    with open(D + '/log.jsonl', 'a') as f:
        f.write(json.dumps(rec, sort_keys=True) + '\n')

def hold(n):
    open(D + '/held.%d' % n, 'w').close()
    t = time.time()
    while not os.path.exists(D + '/released.%d' % n):
        if time.time() - t > 30:
            open(D + '/unreleased.%d' % n, 'w').close()
            return
        time.sleep(0.005)

def classify(m, p):
    if p.startswith(IU) and len(p[len(IU):].split('/')) == 2:
        return 'img-upload' if m == 'POST' else 'unknown'
    if p.startswith(IP) and len(p[len(IP):].split('/')) == 2:
        return {'GET': 'img-list', 'DELETE': 'img-deleteall'}.get(m, 'unknown')
    if p.startswith(IP) and len(p[len(IP):].split('/')) == 3:
        return 'img-delete' if m == 'DELETE' else 'unknown'
    if m == 'PUT' and p.startswith(A + '/' + EDIT + '/listings/') and p.count('/') == A.count('/') + 3:
        return 'listing-put'
    if m == 'POST' and p == A + '/' + EDIT + ':validate':
        return 'validate'
    for call, mm, pp in (('token', 'POST', '/token'), ('insert', 'POST', A), ('listings', 'GET', A + '/' + EDIT + '/listings'),
                         ('track-get', 'GET', A + '/' + EDIT + '/tracks/internal'), ('upload', 'POST', U),
                         ('update', 'PUT', A + '/' + EDIT + '/tracks/internal'), ('commit', 'POST', A + '/' + EDIT + ':commit'),
                         ('delete', 'DELETE', A + '/' + EDIT)):
        if m == mm and p == pp:
            return call
    return 'unknown'

def pretty(j):
    return json.dumps(j, indent=2, ensure_ascii=False).encode('utf-8')

class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def go(self):
        N[0] += 1
        n, c = N[0], control()
        if 'live' in c and c.get('gen') != LIVE['gen']:
            LIVE['gen'], LIVE['rows'] = c.get('gen'), {r['language']: dict(r) for r in c['live']}
            STAGED.clear()
        if 'img_live' in c and c.get('img_gen') != IMG['gen']:
            IMG['gen'], IMG['staged'], IMG['live'] = c.get('img_gen'), None, {}
            for k, imgs in c['img_live'].items():
                IMG['live'][k] = []
                for x in imgs:
                    IMG['n'] += 1
                    IMG['live'][k].append(dict(x, id='L%d' % IMG['n'], url='https://example.invalid/L%d' % IMG['n']))
            with open(D + '/img-before.%s.json' % IMG['gen'], 'w') as f:
                json.dump(IMG['live'], f, sort_keys=True)
        u = urllib.parse.urlsplit(self.path)
        ln = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(ln) if ln else b''
        call = classify(self.command, u.path)
        au = self.headers.get('Authorization')
        rec = {'n': n, 'call': call, 'method': self.command, 'path': u.path, 'query': u.query,
               'ctype': self.headers.get('Content-Type', ''), 'len': len(body), 'sha256': hashlib.sha256(body).hexdigest(),
               'auth': 'missing' if au is None else ('ok' if au == 'Bearer ' + TOKEN else 'wrong')}
        if call == 'token':
            form = urllib.parse.parse_qs(body.decode('ascii', 'replace'))
            rec['grant_type'] = form.get('grant_type', [''])[0]
            rec['form_keys'] = sorted(form)
            with open(D + '/jwt.%d' % n, 'w') as f:
                f.write(form.get('assertion', [''])[0])
        elif rec['ctype'].startswith('application/json'):
            rec['body'] = body.decode('utf-8', 'replace')
        if call == 'insert':
            STAGED.clear(); COUNT.clear()
            IMG['staged'] = copy.deepcopy(IMG['live'])
        COUNT[call] = COUNT.get(call, 0) + 1
        rec['nth'] = COUNT[call]
        if call.startswith('img-'):
            q = u.path[len(IU if call == 'img-upload' else IP):].split('/')
            rec['lang'], rec['type'] = q[0], q[1]
            if call == 'img-list':   # what the stub holds before this list is answered (the allow-list's reference)
                rec['served'] = [x.get('sha256') for x in self.images().get(q[0] + ' ' + q[1], [])]
        if call == 'listings':
            # E17: the stub's truth, whatever the reply below carries
            rec['served'] = sorted(self.truth(c)) if 'live' in c else sorted(c.get('listings', ['en-US']))
        log(rec)
        hold(n)
        status, out = self.reply(call, c, body, rec)
        err = c.get('error')
        if err and err.get('call') == call and err.get('nth', rec['nth']) == rec['nth']:
            status, out = err['status'], err['body'].encode('utf-8')
        with open(D + '/img-live.json', 'w') as f:
            json.dump(IMG['live'], f, sort_keys=True)
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=UTF-8')
        self.send_header('Content-Length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def truth(self, c):
        rows = {k: dict(v) for k, v in LIVE['rows'].items()}
        rows.update({k: dict(v) for k, v in STAGED.items()})
        return rows

    def images(self):
        return IMG['staged'] if IMG['staged'] is not None else IMG['live']

    def img_reply(self, call, c, body, rec):
        st, k = self.images(), rec['lang'] + ' ' + rec['type']
        if call == 'img-list':
            form = (c.get('img_form') or {}).get(rec['lang'])
            if form == 'notlist' and rec['nth'] == 1:
                return 200, pretty({'images': 'phoneScreenshots'})
            if form == 'noid' and rec['nth'] == 1:
                return 200, pretty({'images': [{'sha256': '0' * 64}]})
            rows = st.get(k, [])
            if c.get('url_per_read'):   # round 1 (B5): a preview url of this read's own; the ids and hashes stay
                rows = [dict(x, url='%s?read=%d' % (x.get('url', ''), rec['n'])) for x in rows]
            if c.get('upper'):          # round 1 (B5): the hashes in upper-case hex
                rows = [dict(x, **{h: x[h].upper() for h in ('sha256', 'sha1') if isinstance(x.get(h), str)}) for x in rows]
            return 200, pretty({'images': rows} if rows else {})
        if call == 'img-deleteall':
            gone = st.pop(k, [])
            if c.get('tablet_change') and rec['lang'] == 'en-US':   # Play changes en-US's 7-inch screenshots meanwhile
                t7 = st.setdefault('en-US sevenInchScreenshots', [])
                if c['tablet_change'] == 'inplace':   # round 1 (F4): the first one, same id, url and count, another sha256
                    t7[0] = dict(t7[0], sha256='f' * 64)
                else:
                    t7.append({'id': 'X1', 'sha256': 'f' * 64, 'sha1': 'f' * 40})
            return 200, pretty({} if c.get('deleted_form') == 'missing' else {'deleted': gone})
        if call == 'img-upload':
            IMG['n'] += 1
            img = {'id': 'U%d' % IMG['n'], 'url': 'https://example.invalid/U%d' % IMG['n'],
                   'sha1': hashlib.sha1(body).hexdigest(), 'sha256': hashlib.sha256(body).hexdigest()}
            st.setdefault(k, []).append(img)
            rows, lang = st[k], rec['lang']
            if c.get('under') and rec['nth'] == 1:   # another language's images changed under the run
                st[c['under'] + ' phoneScreenshots'][0]['sha256'] = 'e' * 64
            if len(rows) == 7 and lang == c.get('rb_lang'):
                how = c['rb']
                if how == 'swap':
                    rows[1], rows[2] = rows[2], rows[1]
                elif how == 'drop':
                    rows.pop()
                elif how == 'extra':
                    rows.append({'id': 'X2', 'sha256': 'd' * 64, 'sha1': 'd' * 40})
                elif how == 'change':
                    rows[2] = dict(rows[2], sha256='c' * 64)
            echo = dict(img)
            if c.get('echo_wrong') == rec['nth']:
                echo['sha256'] = 'b' * 64
            if c.get('echo_wrong_sha1') == rec['nth']:
                echo['sha1'] = 'b' * 40
            if c.get('upper'):
                echo['sha256'], echo['sha1'] = echo['sha256'].upper(), echo['sha1'].upper()
            return 200, pretty({'image': echo})
        return 404, b'{"error":{"code":404,"message":"not served by the stub"}}'

    def reply(self, call, c, body, rec):
        if call.startswith('img-') and rec['auth'] == 'ok':
            return self.img_reply(call, c, body, rec)
        if call == 'token':
            j = {'access_token': TOKEN, 'expires_in': 3599, 'token_type': 'Bearer'}
            return 200, (json.dumps(j) if c.get('token_form') == 'compact' else json.dumps(j, indent=2)).encode()
        if call == 'unknown':
            return 404, b'{"error":{"code":404,"message":"no such path"}}'
        if rec['auth'] != 'ok':
            return 401, b'{"error":{"code":401,"message":"bad token"}}'
        if call == 'insert':
            return 200, pretty({'id': EDIT, 'expiryTimeSeconds': c.get('expiry', '1796256000')})
        if call == 'listings' and 'live' in c:
            rows = sorted(self.truth(c).values(), key=lambda r: r['language'])
            form = c.get('l0_form') if rec['nth'] == 1 else None
            if form == 'nokey':
                return 200, pretty({'kind': 'androidpublisher#listingsListResponse'})
            if form == 'notlist':
                return 200, pretty({'kind': 'androidpublisher#listingsListResponse', 'listings': 'en-US'})
            if form == 'badrow':
                rows = rows + [{'title': 'no language'}]
            if form == 'dup':
                rows = rows + [dict(rows[0], language=rows[0]['language'].upper())]
            return 200, pretty({'kind': 'androidpublisher#listingsListResponse', 'listings': rows})
        if call == 'listing-put':
            lang = rec['path'].rsplit('/', 1)[1]
            j = json.loads(body.decode('utf-8'))
            k = lang.lower() if c.get('respell_on_put') else lang
            if not c.get('drop_on_put'):
                STAGED[k] = dict(j, language=k)
            if c.get('extra_on_put'):
                STAGED[c['extra_on_put']] = dict(j, language=c['extra_on_put'])
            if c.get('change_staged') and k in STAGED:   # the echo below is ours; the row Play keeps is not
                STAGED[k] = dict(STAGED[k], **{c['change_staged']: STAGED[k][c['change_staged']] + ' X'})
            if c.get('extra_field_on_put') and k in STAGED:
                STAGED[k] = dict(STAGED[k], video='https://example.invalid/v')
            if c.get('overwrite_on_put'):
                base = self.truth(c).get('en-US', {'language': 'en-US'})
                STAGED['en-US'] = dict(base, **{c['overwrite_on_put']: 'changed by the stub'})
            if c.get('put_echo'):
                j[c['put_echo']] = j[c['put_echo']] + ' X'
            return 200, pretty(j)
        if call == 'validate':
            return 200, pretty({'id': EDIT, 'expiryTimeSeconds': c.get('expiry', '1796256000')})
        if call == 'listings':
            return 200, pretty({'kind': 'androidpublisher#listingsListResponse',
                                'listings': [{'language': l, 'title': 'Platurum'} for l in c.get('listings', ['en-US'])]})
        if call == 'track-get':
            return 200, pretty(c.get('track', {'track': 'internal', 'releases': [
                {'name': '1.0.1', 'versionCodes': ['100010'], 'status': 'completed'}]}))
        if call == 'upload':
            return 200, pretty({'versionCode': c.get('upload_code', 100020), 'sha1': hashlib.sha1(body).hexdigest(),
                                'sha256': c.get('upload_sha256', hashlib.sha256(body).hexdigest())})
        if call == 'update':
            j = json.loads(body.decode('utf-8'))
            if 'update_status' in c:
                j['releases'][0]['status'] = c['update_status']
            return 200, pretty(j)
        if call == 'commit':
            if 'live' in c:
                LIVE['rows'].update(STAGED)
            STAGED.clear()
            if IMG['staged'] is not None:
                IMG['live'], IMG['staged'] = IMG['staged'], None
            return 200, pretty({'id': EDIT})
        STAGED.clear()   # delete: the open edit's PUTs are gone
        IMG['staged'] = None
        return 204, b''

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = go   # BR-365 round 1: every method logged

srv = HTTPServer(('127.0.0.1', 8080), H)
open(D + '/ready', 'w').close()
srv.serve_forever()
EOF
: > "$PU/stub/log.jsonl"
PU_STUB=$("$REAL_DOCKER" run -d --pull never --network none --user "$UG" --read-only --tmpfs /tmp --cap-drop ALL \
    --security-opt no-new-privileges --label platurum.selftest=pustub -v "$PU/stub:/stub:rw" --entrypoint python3 "$PIN_ID" \
    -I /stub/stub.py 2>/dev/null)
for i in $(seq 200); do [ -e "$PU/stub/ready" ] && break; sleep 0.05; done
printf 'container:%s\n' "$PU_STUB" > "$PU/allow"
PU_STUB_ID=$PU_STUB   # kept for the closing cells (C5), after the stub is gone
# a container made with the default network and never started: the product must refuse it as a stub (PU6)
PU_BR=$("$REAL_DOCKER" create --label platurum.selftest=pubridge "$PIN_ID" true 2>/dev/null)
# an empty ID would make STUBARGS=(--stub ""), which the product refuses only from BR-252's fix round 1 on: stop loudly
[[ "$PU_STUB" =~ ^[0-9a-f]{64}$ ]] || fatal "the stub of the API did not start (docker run gave no container ID: '$PU_STUB')"
[[ "$PU_BR" =~ ^[0-9a-f]{64}$ ]] || fatal "the bridge container of PU6 was not created (docker create gave no container ID: '$PU_BR')"
ok_eq PU0 "fixture: the stub is up in a namespace without network; the created container has the bridge and never ran" \
    "$(absent "$PU/stub/ready") $("$REAL_DOCKER" inspect -f '{{.HostConfig.NetworkMode}} {{.State.Status}}' "$PU_STUB" 2>&1) $("$REAL_DOCKER" inspect -f '{{.HostConfig.NetworkMode}} {{.State.Status}}' "$PU_BR" 2>&1)" \
    "present none running bridge created"
# pu_ctl PYTHON-LITERAL: the stub's answers for the next runs
pu_ctl() { python3 -I -c 'import json, sys; json.dump(eval(sys.argv[1]), open(sys.argv[2], "w"))' "$1" "$PU/stub/control.json"; }
pu_mark() { PM0=$(wc -l < "$PU/stub/log.jsonl"); }
pu_since() { tail -n +$((PM0 + 1)) -- "$PU/stub/log.jsonl"; }
pu_calls() { pu_since | python3 -I -c 'import json, sys; print(" ".join(json.loads(l)["call"] for l in sys.stdin))'; }
# pu_q CALL FIELD: that field of every request of CALL since the mark, joined by |
pu_q() { pu_since | python3 -I -c 'import json, sys; print("|".join(str(j.get(sys.argv[2])) for j in map(json.loads, sys.stdin) if j["call"] == sys.argv[1]))' "$1" "$2"; }
PLAY34="ar bg cs-CZ da-DK de-DE el-GR en-US es-ES fa-IR fr-FR hu-HU hy-AM id it-IT ja-JP ky-KG lv nl-NL no-NO pl-PL pt-BR pt-PT ro ru-RU sk sl sv-SE ta-IN th tr-TR uk vi zh-CN zh-TW"
pu_ctl "{'listings': '$PLAY34'.split()}"

# ---------- the reader (PU5b, E5): every held request, the requesting container's processes and the live private dir ----------
pu_reader() {
    local f n cid pid cg p curl hits files th j nc seen c ids lab rc try dl
    # the pattern list of the live private directory (the token, the key's lines, then each JWT's signature once): built
    # up as JWTs arrive (BR-474: rebuilding it from every jwt.* for every held request cost O(requests^2) seds)
    mkdir -p "$PU/jwt-seen"
    { cat -- "$PU/stub/token" "$PU/pemlines"; } | grep -v '^$' > "$PU/tmplist.cur"
    while [ ! -e "$PU/reader-stop" ]; do
        for f in "$PU"/stub/held.*; do
            [ -e "$f" ] || continue
            n=${f##*.}
            [ ! -e "$PU/stub/released.$n" ] || continue
            # round 1 (review B, B1): a container's first request can be held before dockerd lists the container; the
            # sampling is tried again until a curl is seen, for at most 2 s (tries=); each try's docker ps exit codes are
            # kept (ps=, one digit per label) and their stderr shown when no curl was seen (pserr=)
            curl=0; hits=0; try=0; dl=$(( ${EPOCHREALTIME//[!0-9]/} + 2000000 ))
            : > "$PU/ps.err"
            while :; do
                try=$((try + 1)); nc=0; seen=; ids=; rc=
                for lab in play playup playimg; do
                    ids+=" $("$REAL_DOCKER" ps -q --filter "label=platurum.release=$lab" 2>> "$PU/ps.err")"
                    rc+=$?
                done
                for cid in $ids; do
                    nc=$((nc + 1))
                    pid=$("$REAL_DOCKER" inspect -f '{{.State.Pid}}' "$cid" 2>/dev/null) || { seen+="noinspect,"; continue; }
                    cg=$(sed -n 's/^0:://p' "/proc/$pid/cgroup" 2>/dev/null) || { seen+="nocgroup,"; continue; }
                    while read -r p; do
                        c=$( { cat "/proc/$p/comm"; } 2>/dev/null )
                        seen+="${c:-gone},"
                        [ "$c" != curl ] || curl=$((curl + 1))
                        grep -qaF -f "$PU/holdlist" "/proc/$p/cmdline" 2>/dev/null && hits=$((hits + 1))
                        grep -qaF -f "$PU/holdlist" "/proc/$p/environ" 2>/dev/null && hits=$((hits + 1))
                    done < <(cat "/sys/fs/cgroup$cg/cgroup.procs" 2>/dev/null)
                done
                [ "$curl" -lt 1 ] && [ $(( ${EPOCHREALTIME//[!0-9]/} + 250000 )) -lt "$dl" ] || break
                sleep 0.25
            done
            # the live private directory: the token, the key's lines and the signature of every JWT signed so far
            for j in "$PU"/stub/jwt.*; do
                [ -e "$j" ] && [ ! -e "$PU/jwt-seen/${j##*/}" ] || continue
                { sed 's/.*\.//' "$j"; echo; } | grep -v '^$' >> "$PU/tmplist.cur"
                : > "$PU/jwt-seen/${j##*/}"
            done
            files=$(find "$T/tmp" -mindepth 2 -path "$T/tmp/platurum-play.*" -type f 2>/dev/null | wc -l)
            th=$(find "$T/tmp" -mindepth 2 -path "$T/tmp/platurum-play.*" -type f -exec grep -laF -f "$PU/tmplist.cur" {} + 2>/dev/null | wc -l)
            echo "$n curl=$curl hits=$hits files=$files tmphits=$th cids=$nc tries=$try ps=$rc$([ "$curl" -ge 1 ] || echo " seen=${seen:-none} pserr=$(sort -u -- "$PU/ps.err" | tr -c 'A-Za-z0-9._:/-' '_' | head -c 200)")" >> "$PU/holds.txt"
            : > "$PU/stub/released.$n"
        done
        sleep 0.01
    done
}
: > "$PU/holds.txt"
pu_reader &
PU_READER=$!
FAKE_PIDS+=("$PU_READER")
STUBARGS=(--stub "$PU_STUB")

# ---------- PU1–PU5c, PU11, PU13: the whole run, --confirm, every listing language ----------
pu_rel "$PU/r/pus1" 1.0.2 100020 "$PC2"
pu_mark; shim_mark; TEES0=$(ls "$PU"/stdin.* 2>/dev/null | wc -l)
pu pus1 v1.0.2 --key-dir "$PU/keys" --out-root "$PU/r/pus1" "${STUBARGS[@]}" --confirm 100020
ok_eq PU1 "the whole run: exit code; the calls in order (each with its own token)" "$RC $(pu_calls)" \
    "0 token insert token listings token track-get token upload token update token commit"
ok_eq PU1 "what it prints: package, track, versionName, versionCode, the AAB; the commit" \
    "$(inout pus1 "play-upload: package app.platurum.wallet, track internal, versionName 1.0.2, versionCode 100020, Platurum-1.0.2.aab (262144 bytes, sha256 $PU_AAB_SHA)") $(inout pus1 'play-upload: OK: versionCode 100020 committed to the internal testing track; production stays a tap in Play Console')" "1 1"
ok_eq PU2 "insert: POST, the edits path, a JSON body {}" \
    "$(pu_q insert method) $(pu_q insert path) $(pu_q insert ctype) $(pu_q insert body)" \
    "POST /androidpublisher/v3/applications/app.platurum.wallet/edits application/json {}"
ok_eq PU2 "listings, the internal track, commit: their methods and paths, no body" \
    "$(pu_q listings method) $(pu_q listings path) $(pu_q listings len) $(pu_q track-get method) $(pu_q track-get path) $(pu_q track-get len) $(pu_q commit method) $(pu_q commit path) $(pu_q commit len)" \
    "GET /androidpublisher/v3/applications/app.platurum.wallet/edits/selftestEdit-01/listings 0 GET /androidpublisher/v3/applications/app.platurum.wallet/edits/selftestEdit-01/tracks/internal 0 POST /androidpublisher/v3/applications/app.platurum.wallet/edits/selftestEdit-01:commit 0"
ok_eq PU2 "upload: POST to the upload path, uploadType=media, octet-stream, the AAB's bytes (sha256)" \
    "$(pu_q upload method) $(pu_q upload path) $(pu_q upload query) $(pu_q upload ctype) $(pu_q upload sha256)" \
    "POST /upload/androidpublisher/v3/applications/app.platurum.wallet/edits/selftestEdit-01/bundles uploadType=media application/octet-stream $PU_AAB_SHA"
ok_eq PU5 "the API calls carry the stub's token (auth ok 6, wrong or missing 0); the token requests: the JWT grant, two form fields" \
    "$(pu_since | grep -c '"auth": "ok"') $(pu_since | grep -c '"auth": "wrong"') $(pu_q token grant_type | tr '|' '\n' | sort -u) $(pu_q token form_keys | tr '|' '\n' | sort -u)" \
    "6 0 urn:ietf:params:oauth:grant-type:jwt-bearer ['assertion', 'grant_type']"
ok_eq PU4 "the containers of this run (the shim, its window): play 5, playup 1" "$(runs_of play) $(runs_of playup)" "5 1"
ok_eq PU4 "the upload's mounts: the private AAB copy, its request dir read-only, its reply dir; an API call's: request and reply" \
    "$(mounts_of playup | sed -E "s#$T/tmp/platurum-play\.[A-Za-z0-9_]{8}/#P/#g") $(mounts_of play | head -n 1 | sed -E "s#$T/tmp/platurum-play\.[A-Za-z0-9_]{8}/#P/#g")" \
    "P/app.aab:/in/app.aab:ro|P/c4/req:/req:ro|P/c4/out:/out:rw| P/c1/req:/req:ro|P/c1/out:/out:rw|"
TEES=$(ls "$PU"/stdin.* 2>/dev/null | wc -l)
ok_eq PU5c "standard input of every container of the run (the shim's copies): 6, each exactly the invented PEM" \
    "$((TEES - TEES0)) $(for f in "$PU"/stdin.*; do cmp -s -- "$f" "$PU/sa.pem" && echo same; done | grep -c same)" "6 $TEES"
ok_eq PU11 "release notes sent: the 34 Play codes of the catalogues (the plan's table spelled again here); skipped: eo_UY" \
    "$(inout pus1 "play-upload: release notes sent (34): $PLAY34") $(inout pus1 'play-upload: release notes skipped (1): eo_UY (no Play language)')" "1 1"
ok_eq PU11 "the update's body: the languages of its release notes" \
    "$(pu_q update body | python3 -I -c 'import json, sys; print(" ".join(n["language"] for n in json.load(sys.stdin)["releases"][0]["releaseNotes"]))')" "$PLAY34"
ok_eq PU13 "the edit's expiry printed (the stub's 1796256000)" "$(inout pus1 'play-upload: the edit expires at 2026-12-03 00:00:00 UTC')" 1
ok_eq PU8 "the record of the upload: mode 644, its lines" \
    "$(stat -c %a -- "$PU/r/pus1/Platurum-1.0.2-aab/play-upload.txt" 2>&1) $(grep -v '^date: ' "$PU/r/pus1/Platurum-1.0.2-aab/play-upload.txt" | tr '\n' '|')" \
    "644 track: internal|versionCode: 100020|versionName: 1.0.2|edit: selftestEdit-01|"

# ---------- PU2d, PU12: three listing languages, a compact token reply; the update's body ----------
pu_ctl "{'listings': ['en-US', 'ru-RU', 'de-DE'], 'token_form': 'compact'}"
pu_rel "$PU/r/pus2" 1.0.2 100020 "$PC2"
pu_mark
pu pus2 v1.0.2 --key-dir "$PU/keys" --out-root "$PU/r/pus2" "${STUBARGS[@]}" --confirm 100020
ok_eq PU12 "a compact token reply: the run commits; notes sent for the 3 listing languages, 32 skipped" \
    "$RC $(pu_calls | awk '{ print $NF }') $(inout pus2 'play-upload: release notes sent (3): de-DE en-US ru-RU') $(grep -c '^play-upload: release notes skipped (32): eo_UY (no Play language), ar_SA (no store listing), ' "$T/io/pus2.out")" "0 commit 1 1"
pu_q update body > "$PU/pus2-update.json"
PU2D=$(python3 -I - "$NOTES/1.0.2" "$PU/pus2-update.json" <<'EOF'
import json, sys
d, got = sys.argv[1:3]
def text(n):
    s = open('%s/%s.txt' % (d, n), encoding='utf-8').read()
    return s[:-1]
want = {'track': 'internal', 'releases': [{'name': '1.0.2', 'versionCodes': ['100020'], 'status': 'completed',
        'releaseNotes': [{'language': 'de-DE', 'text': text('de_DE')}, {'language': 'en-US', 'text': text('en')},
                         {'language': 'ru-RU', 'text': text('ru_RU')}]}]}
print('same' if json.load(open(got, encoding='utf-8')) == want else 'differs')
EOF
)
ok_eq PU2 "update: PUT to the internal track, JSON, the body written here by hand (the notes' texts from the files)" \
    "$(pu_q update method) $(pu_q update path) $(pu_q update ctype) $PU2D" \
    "PUT /androidpublisher/v3/applications/app.platurum.wallet/edits/selftestEdit-01/tracks/internal application/json same"

# ---------- PU7, PU8: the question on a terminal ----------
pu_ctl "{'listings': '$PLAY34'.split()}"
printf 'n\n' > "$PU/ans-n"; printf 'y\n' > "$PU/ans-y"; printf '\003' > "$PU/ans-c"
pu_rel "$PU/r/pus3" 1.0.2 100020 "$PC2"
pu_mark
pu_tty pus3 "[y/N] =$PU/ans-n" -- v1.0.2 --key-dir "$PU/keys" --out-root "$PU/r/pus3" "${STUBARGS[@]}"
ok_eq PU7 "answer n: exit code, not committed, the edit deleted (DELETE of its path), no record" \
    "$RC $(pu_ts pus3 | grep -c '^play-upload: not committed$') $(pu_calls | awk '{ print $(NF-2), $(NF-1), $NF }') $(pu_q delete method) $(pu_q delete path) $(absent "$PU/r/pus3/Platurum-1.0.2-aab/play-upload.txt")" \
    "1 1 update token delete DELETE /androidpublisher/v3/applications/app.platurum.wallet/edits/selftestEdit-01 absent"
pu_rel "$PU/r/pus4" 1.0.2 100020 "$PC2"
pu_mark
pu_tty pus4 "[y/N] =$PU/ans-y" -- v1.0.2 --key-dir "$PU/keys" --out-root "$PU/r/pus4" "${STUBARGS[@]}"
ok_eq PU8 "answer y: the question shown, exit code, committed, the record" \
    "$(pu_ts pus4 | grep -c '^Commit: versionCode 100020 of 1.0.2 to the internal testing track of app.platurum.wallet? \[y/N\] ') $RC $(pu_calls | awk '{ print $NF }') $(absent "$PU/r/pus4/Platurum-1.0.2-aab/play-upload.txt")" \
    "1 0 commit present"
# B3: Ctrl-C at the question (SIGINT to the product, as a terminal sends it): the edit deleted, nothing left
# The SIGINT goes to the pid of the product THIS run started, never to a command-line pattern: its own launcher writes
# its pid and then execs python into that very pid.
pu_rel "$PU/r/pus10" 1.0.2 100020 "$PC2"
pu_mark
PU_PIDF="$PU/pus10.pid"; rm -f -- "$PU_PIDF"
printf '%s\n' "printf '%s\\n' \"\$\$\" > $(printf '%q' "$PU_PIDF")" "exec python3 -I -B $(printf '%q' "$PUPY") \"\$@\"" > "$PU/launch-pid.sh"
( for i in $(seq 600); do
      if tr -d '\r' < "$T/tty/pus10.typescript" 2>/dev/null | grep -qF '[y/N] ' && [ -s "$PU_PIDF" ]; then kill -INT "$(cat "$PU_PIDF")"; exit 0; fi
      sleep 0.05
  done ) &
PU_KILLER=$!
RK_SCRIPT="$PU/launch-pid.sh"; rk_tty pus10 "NO-SUCH-PROMPT=/dev/null" -- v1.0.2 --key-dir "$PU/keys" --out-root "$PU/r/pus10" "${STUBARGS[@]}"
wait "$PU_KILLER"
ok_eq PU7 "SIGINT at the question: exit code 130, the edit deleted, no commit, no record, the private dir gone" \
    "$RC $(pu_calls | awk '{ print $NF }') $(pu_calls | grep -c commit) $(absent "$PU/r/pus10/Platurum-1.0.2-aab/play-upload.txt") $(find "$T/tmp" -maxdepth 1 -name 'platurum-play.*' | wc -l)" \
    "130 delete 0 absent 0"

# ---------- PU10, PU10b, B1, PU6b, PU17, B7: Play's answers refused; the edit deleted every time ----------
pu_case() {   # pu_case ID CONTROL: one run with --confirm against that control; RC, the calls since the mark
    pu_ctl "$2"; pu_rel "$PU/r/$1" 1.0.2 100020 "$PC2"; pu_mark
    pu "$1" v1.0.2 --key-dir "$PU/keys" --out-root "$PU/r/$1" "${STUBARGS[@]}" --confirm 100020
}
pu_case pus5 "{'listings': ['en-US'], 'upload_code': 100021}"
ok_eq PU10 "Play reads another versionCode: exit code, the refusal, no update, the edit deleted" \
    "$RC $(inerr pus5 "play-upload: refused: edits.bundles.upload: Play read another bundle (versionCode 100021, sha256 $PU_AAB_SHA), not 100020 $PU_AAB_SHA") $(pu_calls)" \
    "1 1 token insert token listings token track-get token upload token delete"
pu_case pus5b "{'listings': ['en-US'], 'upload_sha256': 'f' * 64}"
ok_eq PU10 "Play reads another sha256: exit code, the refusal, no update, the edit deleted" \
    "$RC $(inerr pus5b "play-upload: refused: edits.bundles.upload: Play read another bundle (versionCode 100020, sha256 $(printf 'f%.0s' {1..64})), not 100020 $PU_AAB_SHA") $(pu_calls)" \
    "1 1 token insert token listings token track-get token upload token delete"
pu_case pus6 "{'listings': ['en-US'], 'track': {'track': 'internal', 'releases': [{'name': '1.0.2', 'versionCodes': ['100020'], 'status': 'completed'}]}}"
ok_eq PU10 "the internal track holds the SAME code (a commit whose record was lost): exit code, the refusal, no upload, deleted" \
    "$RC $(inerr pus6 'play-upload: refused: the internal track already holds versionCode 100020 (1.0.2, completed), not below 100020') $(pu_calls)" \
    "1 1 token insert token listings token track-get token delete"
pu_ctl "{'listings': ['en-US'], 'update_status': 'draft'}"; pu_rel "$PU/r/pus7" 1.0.2 100020 "$PC2"; pu_mark
pu_tty pus7 "NO-SUCH-PROMPT=/dev/null" -- v1.0.2 --key-dir "$PU/keys" --out-root "$PU/r/pus7" "${STUBARGS[@]}"
ok_eq PU10 "Play echoes the track as a draft: exit code, the refusal, no question, the edit deleted" \
    "$RC $(pu_ts pus7 | grep -cx "play-upload: refused: edits.tracks.update: Play's answer is not the track that was sent") $(pu_ts pus7 | grep -c 'y/N') $(pu_calls | awk '{ print $(NF-2), $(NF-1), $NF }')" \
    "1 1 0 update token delete"
pu_case pus8 "{'listings': ['en-US'], 'error': {'call': 'listings', 'status': 403, 'body': json.dumps({'error': {'code': 403, 'message': '\x1b[31mDENIED\x07 ' + 'A' * 900}})}}"
ok_eq PU6 "Google's error text: printable ASCII only, at most 400 characters; the edit deleted" \
    "$RC $(inerr pus8 "play-upload: refused: edits.listings.list: Google answered HTTP 403: [31mDENIED $(printf 'A%.0s' {1..389})...") $(LC_ALL=C tr -d '\n -~' < "$T/io/pus8.err" | wc -c) $(pu_calls | awk '{ print $NF }')" \
    "1 1 0 delete"
pu_case pus9 "{'listings': ['en-US'], 'track': {'track': 'internal', 'releases': 7, 'x9q': 'x9q'}}"
ok_eq PU17 "a reply that breaks the host's parsing: exit code, the internal-error line (type only), x9q nowhere, the edit deleted" \
    "$RC $(grep -c '^play-upload: FAILED: internal error ([A-Za-z]*)$' "$T/io/pus9.err") $(cat -- "$T/io/pus9.out" "$T/io/pus9.err" | grep -c x9q) $(pu_calls | awk '{ print $NF }')" \
    "1 1 0 delete"
pu_case pus11 "{'listings': ['fr-CA']}"
ok_eq PU11 "no notes language has a store listing: exit code, the refusal, no upload, the edit deleted" \
    "$RC $(inerr pus11 'play-upload: refused: no language of the release notes has a store listing (listings: fr-CA)') $(pu_calls)" \
    "1 1 token insert token listings token delete"
# PU18 (F4): a failure once the commit has started (here Google's 503 to it): the commit's outcome is said to be
# unknown; the edit is not deleted and nothing claims that nothing was published
pu_case pus12 "{'listings': ['en-US'], 'error': {'call': 'commit', 'status': 503, 'body': json.dumps({'error': {'code': 503, 'message': 'The service is currently unavailable.'}})}}"
ok_eq PU18 "the commit answered HTTP 503: exit code, the refusal, the outcome said unknown, no \"nothing was published\", the last calls (no DELETE after the commit), no record" \
    "$RC $(inerr pus12 'play-upload: refused: edits.commit: Google answered HTTP 503: The service is currently unavailable.') $(inout pus12 'play-upload: the commit of edit selftestEdit-01 was started and its outcome is unknown: look at the internal testing track in Play Console (a new run is refused while that track holds versionCode 100020; an edit that was not committed expires at 2026-12-03 00:00:00 UTC)') $(cat -- "$T/io/pus12.out" "$T/io/pus12.err" | grep -c 'nothing was published') $(pu_calls | awk '{ print $(NF-2), $(NF-1), $NF }') $(absent "$PU/r/pus12/Platurum-1.0.2-aab/play-upload.txt")" \
    "1 1 1 0 update token commit absent"
# PU19 (N4): the token request refused as Google refuses a bad JWT (400, its string error and description): the
# refusal names Google's error, no token, JWT or key text is printed, nothing is uploaded, the private dir is gone
pu_case pus13 "{'listings': ['en-US'], 'error': {'call': 'token', 'status': 400, 'body': json.dumps({'error': 'invalid_grant', 'error_description': 'Invalid JWT Signature.'})}}"
# the JWT patterns: the key line, the JWT header's base64url and the stub's token (holdlist), the signature of every JWT
# the stub kept; every other secret of the run is C4's pattern file
pu_jwts() { { cat -- "$PU/holdlist"; for j in "$PU"/stub/jwt.*; do [ -e "$j" ] && sed 's/.*\.//' "$j"; echo; done; } | grep -v '^$'; }
ok_eq PU19 "the token request answered 400 invalid_grant: exit code, the refusal with Google's error and description, the calls (one token request, nothing else), lines of its stdout and stderr holding a secret of the pattern file, holding a JWT part, the token or a key line, private dirs left" \
    "$RC $(inerr pus13 'play-upload: refused: edits.insert: the token request failed (400): invalid_grant: Invalid JWT Signature.') $(pu_calls) $(cat -- "$T/io/pus13.out" "$T/io/pus13.err" | grep -caF -f "$PATS") $(cat -- "$T/io/pus13.out" "$T/io/pus13.err" | grep -caF -f <(pu_jwts)) $(find "$T/tmp" -maxdepth 1 -name 'platurum-play.*' | wc -l)" \
    "1 1 token 0 0 0"

# ---------- PU6: every refusal before anything is sent: its message, no request to the stub, no play container ----------
pu_ctl "{'listings': ['en-US']}"
pu_ref() {   # pu_ref CELL WHAT ID MESSAGE ARGS...: one refused run
    local cell=$1 what=$2 id=$3 msg=$4; shift 4
    pu_mark; shim_mark
    pu "$id" "$@"
    ok_eq "$cell" "$what: exit code, the refusal, nothing sent (stub requests, play containers)" \
        "$RC $(inerr "$id" "$msg") $(pu_since | wc -l) $(( $(runs_of play) + $(runs_of playup) ))" "1 1 0 0"
}
pu_rel "$PU/r/ok" 1.0.2 100020 "$PC2"
OK=(v1.0.2 --out-root "$PU/r/ok" "${STUBARGS[@]}" --confirm 100020)
pu_ref PU6 "no key file" pur1 "play-upload: refused: no service-account key $PU/k0/play-service-account.json (README \"The release command\", Google Play by API: the owner's one-time steps)" "${OK[@]}" --key-dir "$PU/k0"
pu_ref PU6 "a key this uid cannot read (mode 000)" pur2 "play-upload: refused: cannot read the service-account key $PU/k1/play-service-account.json" "${OK[@]}" --key-dir "$PU/k1"
chmod 600 "$PU/k1/play-service-account.json"
pu_ref PU6 "a key readable by others (644)" pur3 "play-upload: refused: the service-account key $PU/k2/play-service-account.json must be mode 0600 or 0400 and owned by uid $(id -u)" "${OK[@]}" --key-dir "$PU/k2"
# its own root: should the mode rule let it through, the run commits there and no other cell's root changes
pu_rel "$PU/r/k7" 1.0.2 100020 "$PC2"
pu_ref PU6 "a key readable by its group (640)" pur3b "play-upload: refused: the service-account key $PU/k7/play-service-account.json must be mode 0600 or 0400 and owned by uid $(id -u)" \
    v1.0.2 --out-root "$PU/r/k7" "${STUBARGS[@]}" --confirm 100020 --key-dir "$PU/k7"
pu_ref PU6 "a key that is a symbolic link" pur4 "play-upload: refused: the service-account key $PU/k3/play-service-account.json is a symbolic link" "${OK[@]}" --key-dir "$PU/k3"
pu_ref PU6 "a key inside a git work tree" pur5 "play-upload: refused: $PUREPO/keys is inside a git work tree ($PUREPO)" "${OK[@]}" --key-dir "$PUREPO/keys"
pu_ref PU6 "a key inside a Syncthing folder" pur6 "play-upload: refused: $PU/sync/keys is inside a Syncthing folder ($PU/sync)" "${OK[@]}" --key-dir "$PU/sync/keys"
pu_ref PU6 "a key naming another token_uri" pur7 "play-upload: refused: the service-account key $PU/k6/play-service-account.json names another token_uri than https://oauth2.googleapis.com/token" "${OK[@]}" --key-dir "$PU/k6"
pu_rel "$PU/r/sha" 1.0.2 100020 "$PC2"; printf 'x' >> "$PU/r/sha/Platurum-1.0.2-aab/Platurum-1.0.2.aab"
pu_ref PU6 "an AAB that is not the manifest's" pur8 "play-upload: refused: $PU/r/sha/Platurum-1.0.2-aab/Platurum-1.0.2.aab is not the AAB of its manifest (sha256 $(sha256sum < "$PU/r/sha/Platurum-1.0.2-aab/Platurum-1.0.2.aab" | cut -c1-64); manifest and SHA256SUMS say $PU_AAB_SHA); nothing was sent" \
    v1.0.2 --out-root "$PU/r/sha" --key-dir "$PU/keys" "${STUBARGS[@]}" --confirm 100020
pu_rel "$PU/r/nl" 1.0.2 100025 "$PC2"
pu_ref PU6 "a versionCode with no line on the codes log" pur9 "play-upload: refused: the codes log $PULOG holds 0 aab lines of versionCode 100025 (one expected: the line its release logged)" \
    v1.0.2 --out-root "$PU/r/nl" --key-dir "$PU/keys" "${STUBARGS[@]}" --confirm 100025
pu_log "$L101" "$L102" "$LAPK" "100030 aab arm64-v8a 1.0.3 v1.0.3 $PC3 2026-12-03T00:00:00Z $PU_CERT"
pu_ref PU6 "an AAB code above this one on the codes log" pur10 "play-upload: refused: the codes log $PULOG holds the aab versionCode 100030 above 100020: a newer AAB was released" "${OK[@]}" --key-dir "$PU/keys"
pu_rel "$PU/r/n3" 1.0.3 100030 "$PC3"
pu_mark; shim_mark
pu pur11 v1.0.3 --out-root "$PU/r/n3" --key-dir "$PU/keys" "${STUBARGS[@]}" --confirm 100030
ok_eq PU6 "notes over 500 characters (the tag's own check.py): exit code, the refusal, nothing sent" \
    "$RC $(grep -c '^play-upload: refused: release notes of 1\.0\.3: de_DE: [0-9]* characters (500 at most)$' "$T/io/pur11.err") $(pu_since | wc -l) $(( $(runs_of play) + $(runs_of playup) ))" "1 1 0 0"
pu_log "$L101" "$L102" "$LAPK" "100040 aab arm64-v8a 1.0.4 v1.0.4 $PC4 2026-12-03T00:00:00Z $PU_CERT"
pu_rel "$PU/r/n4" 1.0.4 100040 "$PC4"
pu_ref PU6 "a notes file missing" pur12 "play-upload: refused: release notes of 1.0.4: missing ru_RU" v1.0.4 --out-root "$PU/r/n4" --key-dir "$PU/keys" "${STUBARGS[@]}" --confirm 100040
pu_log "$L101" "$L102" "$LAPK" "100060 aab arm64-v8a 1.0.6 v1.0.6 $PC6 2026-12-03T00:00:00Z $PU_CERT"
pu_rel "$PU/r/n6" 1.0.6 100060 "$PC6"
pu_ref PU6 "a catalogue without a row in the table" pur13 "play-upload: refused: release notes of 1.0.6: kk_KZ.txt has no row in the table of Play languages (play-upload.py PLAY_LANG)" \
    v1.0.6 --out-root "$PU/r/n6" --key-dir "$PU/keys" "${STUBARGS[@]}" --confirm 100060
pu_log "$L101" "$L102" "$LAPK"
pu_ref PU6 "a wrong --confirm" pur15 "play-upload: refused: --confirm 100021 is not the versionCode 100020 of Platurum-1.0.2.aab" v1.0.2 --out-root "$PU/r/ok" --key-dir "$PU/keys" "${STUBARGS[@]}" --confirm 100021
pu_ref PU6 "no terminal and no --confirm" pur16 "play-upload: refused: no terminal for the question [y/N]; to commit without it give CONFIRM=100020 (make) or --confirm 100020" v1.0.2 --out-root "$PU/r/ok" --key-dir "$PU/keys" "${STUBARGS[@]}"
mkdir -p "$PU/r/both/Platurum-1.0.2"
pu_ref PU6 "only a release of both files" pur17 "play-upload: refused: $PU/r/both/Platurum-1.0.2 is a release of both files; upload its AAB by hand in Play Console, or release the next version with make release TAG=<next> SIGN=aab" \
    v1.0.2 --out-root "$PU/r/both" --key-dir "$PU/keys" "${STUBARGS[@]}" --confirm 100020
pu_ref PU6 "uploaded already (its record)" pur18 "play-upload: refused: $PU/r/pus1/Platurum-1.0.2-aab was uploaded already (play-upload.txt); a versionCode goes to Play once" \
    v1.0.2 --out-root "$PU/r/pus1" --key-dir "$PU/keys" "${STUBARGS[@]}" --confirm 100020
pu_ref PU6 "a stub container with the bridge network (created, never started)" pur19 "play-upload: refused: the stub container $PU_BR has the network bridge, not none: a rehearsal never runs where a network is" \
    v1.0.2 --out-root "$PU/r/ok" --key-dir "$PU/keys" --stub "$PU_BR" --confirm 100020
pu_ref PU6 "a rehearsal with the default key directory" pur20 "play-upload: refused: a rehearsal (--stub) needs a --key-dir other than the default one" \
    v1.0.2 --out-root "$PU/r/ok" --key-dir "$T/home/.local/share/platurum-release" "${STUBARGS[@]}" --confirm 100020
# F1: an empty value is refused like a missing one (--stub "" was real mode, --key-dir "" and --out-root "" the real
# defaults); the release of $PU/r/ok is a rehearsal, so before the fix --stub "" was refused only by its manifest
pu_ref PU6 "--stub with an empty value" pur23 "play-upload: refused: --stub needs a value" "${OK[@]}" --key-dir "$PU/keys" --stub ""
pu_ref PU6 "--key-dir with an empty value" pur24 "play-upload: refused: --key-dir needs a value" "${OK[@]}" --key-dir ""
pu_ref PU6 "--out-root with an empty value" pur25 "play-upload: refused: --out-root needs a value" "${OK[@]}" --key-dir "$PU/keys" --out-root ""
pu_ref PU6 "--confirm with an empty value" pur26 "play-upload: refused: --confirm needs a value" "${OK[@]}" --key-dir "$PU/keys" --confirm ""
RK_ENV=(DOCKER_HOST=tcp://127.0.0.1:1)
pu_ref PU6 "DOCKER_HOST=tcp://… (the key would go to another daemon)" pur21 "play-upload: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1" "${OK[@]}" --key-dir "$PU/keys"
# P2: the endpoint is the docker CLI's own (its context), not DOCKER_HOST alone: C24b's context rk-tcp, DOCKER_HOST unset
RK_ENV=("DOCKER_CONFIG=$T/dockercfg" DOCKER_CONTEXT=rk-tcp)
pu_ref PU6 "a docker context with a tcp endpoint (DOCKER_HOST unset)" pur27 "play-upload: refused: the docker endpoint is not a local socket: tcp://127.0.0.1:1" "${OK[@]}" --key-dir "$PU/keys"
# P3: a key directory that is a symbolic link into a Syncthing folder (the link is resolved before the walk up); its
# own root: should the rule let the link through, the run commits there and no other cell's root changes
ln -s -- "$PU/sync/keys" "$PU/ksync"
pu_rel "$PU/r/ksync" 1.0.2 100020 "$PC2"
pu_ref PU6 "a key directory that is a link into a Syncthing folder" pur28 "play-upload: refused: $PU/ksync is inside a Syncthing folder ($PU/sync)" \
    v1.0.2 --out-root "$PU/r/ksync" "${STUBARGS[@]}" --confirm 100020 --key-dir "$PU/ksync"
pu_rel "$PU/r/real" 1.0.2 100020 "$PC2" yes
pu_ref PU6 "a rehearsal release in real mode (no --stub)" pur22 "play-upload: refused: $PU/r/real/Platurum-1.0.2-aab/manifest.txt is a rehearsal release (rehearsal: yes); only a real one goes to Google Play" \
    v1.0.2 --out-root "$PU/r/real" --key-dir "$PU/keys" --confirm 100020
# MP: the make target (in this checkout; its refusals stop before anything is read)
mk pump1 -n play-upload TAG=v1.0.2 KEY_DIR="$PU/keys"
ok_eq MP "make -n play-upload: the command line" "$RC $(grep '^python3 ' "$T/io/pump1.out")" \
    "0 python3 -I -B play-upload.py \"\$TAG\" --key-dir \"\$KEY_DIR\" \${RELEASE_ROOT:+--out-root \"\$RELEASE_ROOT\"} \${CONFIRM:+--confirm \"\$CONFIRM\"}"
mk pump2 play-upload TAG=v1.0.2 KEY_DIR="$PU/keys" TRACK=production
ok_eq PU6 "make play-upload TRACK=production: make's exit code, the refusal, play-upload not started" \
    "$RC $(grep -c '^Makefile:[0-9]*: \*\*\* play-upload: TRACK= is not read; play-upload sends to the internal testing track only, production is a tap in Play Console\.' "$T/io/pump2.err") $(grep -c 'play-upload.py' "$T/trace/pump2.log")" "2 1 0"
RK_ENV=(CONFIRM=zz9)
mk pump3 play-upload TAG=v9.9.9 KEY_DIR="$PU/keys" RELEASE_ROOT="$PU/none"
mk pump4 play-upload TAG=v9.9.9 KEY_DIR="$PU/keys" RELEASE_ROOT="$PU/none" CONFIRM=zz9
ok_eq MP "CONFIRM exported in the environment is ignored; given on the command line it reaches --confirm" \
    "$(inerr pump3 "play-upload: refused: no release $PU/none/Platurum-9.9.9-aab (make -C contrib/platurum/release release TAG=v9.9.9 SIGN=aab makes it)") $(grep -c 'confirm' "$T/io/pump3.err") $(inerr pump4 'play-upload: refused: --confirm must be the versionCode (digits): zz9')" "1 0 1"

# ---------- PU15 (M5): real mode, with a fake docker first in PATH and DOCKER_HOST at a missing socket ----------
cat > "$PU/fake15/docker" <<'EOF'
#!/usr/bin/python3 -I
# a fake docker for play-upload's real mode: logs argv (the shim's format), answers, never runs anything
import hashlib, json, os, sys
D = os.environ['FAKE15']; a = sys.argv[1:]
with open(D + '/log', 'a') as f:   # the shim's format (the C5 parser reads it, real-mode variant)
    f.write('core=fake\x1f' + ''.join(x + '\x1f' for x in a) + '\n')
with open(D + '/log.json', 'a') as f:   # one JSON line per call (the multi-line script kept whole)
    f.write(json.dumps(a) + '\n')
if a[:2] == ['context', 'inspect']:
    print(os.environ.get('DOCKER_HOST', '')); sys.exit(0)
if a[:2] == ['image', 'inspect']:
    print('sha256:' + 'e' * 64); sys.exit(0)
if a[:1] != ['run']:
    sys.exit(3)
sys.stdin.buffer.read()   # the PEM: read and dropped, never kept
m = {}
for i, x in enumerate(a):
    if x == '-v':
        src, dst = a[i + 1].split(':')[:2]
        m[dst] = src
img = a.index('sha256:' + 'e' * 64)
proto, token, method, url, kind = a[img + 6:img + 11]
E = '/androidpublisher/v3/applications/app.platurum.wallet/edits'
API = 'https://androidpublisher.googleapis.com'
if method == 'POST' and url == API + E:
    out = {'id': 'realEdit-01', 'expiryTimeSeconds': '1796256000'}
elif method == 'GET' and url.endswith('/listings'):
    out = {'listings': [{'language': 'en-US'}, {'language': 'ru-RU'}]}
elif method == 'GET':
    out = {'track': 'internal', 'releases': [{'versionCodes': ['100010'], 'status': 'completed'}]}
elif kind == 'aab':
    out = {'versionCode': 100020, 'sha256': hashlib.sha256(open(m['/in/app.aab'], 'rb').read()).hexdigest()}
elif method == 'PUT':
    out = json.load(open(m['/req'] + '/body'))
else:
    out = {'id': 'realEdit-01'}
open(m['/out'] + '/body', 'w').write(json.dumps(out))
open(m['/out'] + '/status', 'w').write('200\n')
open(m['/out'] + '/rc', 'w').write('0\n')
EOF
chmod 700 "$PU/fake15/docker"
pu_rel "$PU/r/pus15" 1.0.2 100020 "$PC2" no
RK_ENV=("PATH=$PU/fake15:$T/bin:/usr/local/bin:/usr/bin:/bin" "DOCKER_HOST=unix://$PU/none.sock" "FAKE15=$PU/fake15")
pu pus15 v1.0.2 --out-root "$PU/r/pus15" --key-dir "$PU/keys" --confirm 100020
PU15=$(python3 -I - "$PU/fake15/log.json" <<'EOF'
import json, re, sys
runs = [a for a in map(json.loads, open(sys.argv[1])) if a[:1] == ['run']]
nets = sorted({a[a.index('--network') + 1] for a in runs})
calls = []
for a in runs:
    img = [i for i, x in enumerate(a) if re.match(r'^sha256:[0-9a-f]{64}$', x)][0]
    proto, token, method, url, kind = a[img + 6:img + 11]
    calls.append('%s %s %s %s' % (proto, token, method, url))
print(len(runs), ' '.join(nets))
for c in calls:
    print(c)
EOF
)
ok_eq PU15 "real mode: exit code, 6 containers, the network bridge only (curl's options: the cell after the next)" \
    "$RC $(head -n 1 <<<"$PU15")" "0 6 bridge"
ok_eq PU15 "real mode: https, Google's token URL, and the exact URLs of the six calls" "$(tail -n +2 <<<"$PU15" | tr '\n' '|')" \
    "https https://oauth2.googleapis.com/token POST https://androidpublisher.googleapis.com/androidpublisher/v3/applications/app.platurum.wallet/edits|https https://oauth2.googleapis.com/token GET https://androidpublisher.googleapis.com/androidpublisher/v3/applications/app.platurum.wallet/edits/realEdit-01/listings|https https://oauth2.googleapis.com/token GET https://androidpublisher.googleapis.com/androidpublisher/v3/applications/app.platurum.wallet/edits/realEdit-01/tracks/internal|https https://oauth2.googleapis.com/token POST https://androidpublisher.googleapis.com/upload/androidpublisher/v3/applications/app.platurum.wallet/edits/realEdit-01/bundles?uploadType=media|https https://oauth2.googleapis.com/token PUT https://androidpublisher.googleapis.com/androidpublisher/v3/applications/app.platurum.wallet/edits/realEdit-01/tracks/internal|https https://oauth2.googleapis.com/token POST https://androidpublisher.googleapis.com/androidpublisher/v3/applications/app.platurum.wallet/edits/realEdit-01:commit|"

# ---------- PU15 (P1): curl's options in every call of real mode, as curl receives them (not as the script spells them) ----------
# Each container run PU15's fake docker logged is replayed from its image on (entry, time limit, script, arguments: as
# logged) in the key image as the selftest's own container (--network none, never through the shim), with a recording
# curl first in PATH, the invented key on standard input and stand-in request files. The host splits each recorded
# argv into options (short-option clusters expanded, values attached, long aliases folded to the short form) and
# compares it with the exact expected list, spelled here: a -k or -L in a cluster, a dropped --proto or another value
# of it, an extra option or a third curl call all differ.
mkdir -p "$PU/cv/bin" "$PU/cv/req"
cat > "$PU/cv/bin/curl" <<'EOF'
#!/bin/bash
# a recording curl: its argv into /out/curl.N (NUL-separated), a token reply into its -o file, the status 200 on stdout
n=0; while [ -e "/out/curl.$n" ]; do n=$((n + 1)); done
printf '%s\0' "$@" > "/out/curl.$n"
o=; p=
for x in "$@"; do [ "$p" != -o ] || o=$x; p=$x; done
[ -z "$o" ] || printf '{"access_token": "selftest-fake"}' > "$o"
printf 200
EOF
chmod 700 "$PU/cv/bin/curl"
printf 'e30.e30' > "$PU/cv/req/jwt-input"; printf '{}' > "$PU/cv/req/body"
python3 -I - "$PU/fake15/log.json" "$PU/cv" <<'EOF'
import json, re, sys
runs = [a for a in map(json.loads, open(sys.argv[1])) if a[:1] == ['run']]
for i, a in enumerate(runs):
    img = [j for j, x in enumerate(a) if re.match(r'^sha256:[0-9a-f]{64}$', x)][0]
    with open('%s/argv.%d' % (sys.argv[2], i), 'wb') as f:
        f.write(b''.join(x.encode() + b'\0' for x in a[img + 1:]))
EOF
for f in "$PU"/cv/argv.*; do
    i=${f##*.}; mkdir -p "$PU/cv/o$i"
    mapfile -d '' -t CVA < "$f"
    binds "$PU/cv/bin:/fake:ro" "$PU/cv/req:/req:ro" "$PU/cv/o$i:/out:rw" "$PU/app.aab:/in/app.aab:ro"
    "$REAL_DOCKER" run --rm -i --pull never --network none --user "$UG" --read-only --tmpfs /tmp --workdir /tmp -e HOME=/tmp \
        -e PATH=/fake:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin --cap-drop ALL --security-opt no-new-privileges \
        --pids-limit 256 --ulimit core=0 --label platurum.selftest=pucurl "${BINDS[@]}" --entrypoint /bin/bash "$KEY_ID" "${CVA[@]}" \
        < "$PU/sa.pem" > /dev/null 2>&1
done
cat > "$PU/cv.py" <<'EOF'
import collections, glob, os, sys
d = sys.argv[1]
VAL_SHORT = set('AbcCdDeEFHKmoPQrtTuUwxXyYz')   # curl's short options that take a value
VAL_LONG = {'--proto', '--connect-timeout', '--max-time', '--data-binary', '--output', '--write-out', '--header', '--request'}
ALIAS = {'--silent': '-s', '--show-error': '-S', '--output': '-o', '--write-out': '-w', '--header': '-H', '--request': '-X',
         '--insecure': '-k', '--location': '-L'}
def parse(argv):
    opts, pos, i = [], [], 0
    while i < len(argv):
        t = argv[i]
        if t.startswith('--') and len(t) > 2:
            if t in VAL_LONG and i + 1 < len(argv):
                opts.append(ALIAS.get(t, t) + ' ' + argv[i + 1]); i += 1
            else:
                opts.append(ALIAS.get(t, t))
        elif t.startswith('-') and len(t) > 1:
            for j in range(1, len(t)):
                if t[j] in VAL_SHORT:
                    if j + 1 < len(t):
                        opts.append('-%s %s' % (t[j], t[j + 1:]))
                    elif i + 1 < len(argv):
                        opts.append('-%s %s' % (t[j], argv[i + 1])); i += 1
                    else:
                        opts.append('-' + t[j])
                    break
                opts.append('-' + t[j])
        else:
            pos.append(t)
        i += 1
    return opts, pos
def verdict(got, want):
    g, w = collections.Counter(got), collections.Counter(want)
    if g == w:
        return 'same'
    return 'differs: extra %s missing %s' % (sorted((g - w).elements()), sorted((w - g).elements()))
BASE = ['-s', '-S', '--fail-with-body', '--proto =https', '--connect-timeout 20', '-w %{http_code}']
TOKEN = BASE + ['--max-time 60', '-o /tmp/tok', '-H Content-Type: application/x-www-form-urlencoded', '--data-binary @/tmp/form',
                'https://oauth2.googleapis.com/token']
CALL = BASE + ['-o /out/body', '-H @/tmp/h']
KIND = {'none': ['--max-time 120'], 'json': ['--max-time 120', '-H Content-Type: application/json', '--data-binary @/req/body'],
        'aab': ['--max-time 1800', '-H Content-Type: application/octet-stream', '--data-binary @/in/app.aab'],
        'png': ['--max-time 300', '-H Content-Type: image/png', '--data-binary @/in/image.png']}
n = len(glob.glob(d + '/argv.*'))
for i in range(n):
    args = open('%s/argv.%d' % (d, i), 'rb').read().decode().split('\0')[:-1]
    proto, token, method, url, kind = args[5:10]
    curls = sorted(glob.glob('%s/o%d/curl.*' % (d, i)))
    got = []
    for c in curls:
        o, p = parse(open(c, 'rb').read().decode().split('\0')[:-1])
        got.append(o + p)
    while len(got) < 2:
        got.append([])
    print('%s %s curls=%d token=%s call=%s' % (method, kind, len(curls), verdict(got[0], TOKEN),
                                                 verdict(got[1], CALL + ['-X ' + method] + KIND.get(kind, ['?']) + [url])))
EOF
PUCV=$(python3 -I "$PU/cv.py" "$PU/cv")
ok_eq PU15 "real mode, each of the six runs replayed with a recording curl: two curl calls, the token call's and the API call's options exactly the expected ones (--proto =https; no -k, -L or any other)" \
    "$(tr '\n' '|' <<<"$PUCV")" \
    "POST json curls=2 token=same call=same|GET none curls=2 token=same call=same|GET none curls=2 token=same call=same|POST aab curls=2 token=same call=same|PUT json curls=2 token=same call=same|POST none curls=2 token=same call=same|"

# ---------- PU16 (E3): the shim's guard proven on a COPY of the shim (own log, canary and a recording fake docker) ----------
printf '#!/bin/sh\necho "$*" >> %q\n' "$PU/g/fake.log" > "$PU/g/fakedocker"; chmod 700 "$PU/g/fakedocker"
write_shim "$PU/g/docker" "$PU/g/log" "$PU/g/io" "$PU/g/canary" "$PU/g/fakedocker"
SL0=$(wc -l < "$SHIM_LOG")
"$PU/g/docker" run --rm -i --network bridge --label platurum.release=play x < /dev/null > /dev/null 2>&1; G1=$?
"$PU/g/docker" container run --network "container:${PU_BR}" x < /dev/null > /dev/null 2>&1; G2=$?
"$PU/g/docker" --context default create --net=host x < /dev/null > /dev/null 2>&1; G3=$?
ok_eq PU16 "the guard: a bridge run, a run in the created bridge container's network, a create with --net=host: 97 each, the copy's canary, the fake never called, the real shim log unchanged" \
    "$G1 $G2 $G3 $(absent "$PU/g/canary") $(absent "$PU/g/fake.log") $(( $(wc -l < "$SHIM_LOG") - SL0 ))" "97 97 97 present absent 0"

# ========== BR-365 (track play-listings): play-upload.py --listings against the same stub, never a network ==========
# Plan v2 + E16-E22. The listings mode runs from its OWN throwaway repository ($PU/l/repo, E18: built fresh, never a copy of
# the notes fixture) holding a byte-identical play-upload.py (PL0), the tree's store-listing texts and empty catalogue
# files, committed. The stub is the same container (one stub for the section: C5's boundary and the shim's allow-file);
# its live listings are set per cell by a control with 'live' and a new 'gen' (pl_ctl); PUTs are staged per edit, applied
# on commit, dropped on delete. Expected values: the language codes are spelled here by hand (PL_CAT, the plan's table
# spelled again); the texts are read by the cells themselves from the fixture's files.
PL="$PU/l"; LREPO="$PL/repo"; LPY="$LREPO/contrib/platurum/release/play-upload.py"; LTX="$LREPO/contrib/platurum/play-listing"
mkdir -p "$PL" "$LREPO/contrib/platurum/release" "$LREPO/contrib/platurum/locale/po" "$LTX"
lgit() { GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git -C "$LREPO" -c user.name=selftest -c user.email=selftest@invalid \
    -c commit.gpgsign=false "$@"; }
GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git init -q -b platurum "$LREPO"
cp -- "$SELF_DIR/play-upload.py" "$LREPO/contrib/platurum/release/"
cp -- "$REPO/contrib/platurum/play-listing/check.py" "$REPO/contrib/platurum/play-listing/README.md" "$LTX/"
for d in "$REPO"/contrib/platurum/play-listing/*/; do
    n=$(basename -- "$d"); [ "$n" = __pycache__ ] || cp -r -- "$d" "$LTX/$n"
done
for f in "$REPO"/contrib/platurum/locale/po/*.po; do : > "$LREPO/contrib/platurum/locale/po/$(basename -- "$f")"; done
lgit add contrib; lgit commit -qm l1; PL_HEAD=$(lgit rev-parse HEAD)
ok_eq PL0 "LINTER (reads the product file as bytes; a fixture check, not behaviour): the listings fixture's play-upload.py is the product's; its tree clean; 34 language directories" \
    "$(cmp -s -- "$SELF_DIR/play-upload.py" "$LPY" && echo same) $(lgit status --porcelain | wc -l) $(find "$LTX" -mindepth 1 -maxdepth 1 -type d | wc -l)" \
    "same 0 34"
# catalogue -> Play code, spelled here (the plan's table: PLAY34 above)
PL_CAT='en:en-US ar_SA:ar bg_BG:bg cs_CZ:cs-CZ da_DK:da-DK de_DE:de-DE el_GR:el-GR es_ES:es-ES fa_IR:fa-IR fr_FR:fr-FR hu_HU:hu-HU hy_AM:hy-AM id_ID:id it_IT:it-IT ja_JP:ja-JP ky_KG:ky-KG lv_LV:lv nb_NO:no-NO nl_NL:nl-NL pl_PL:pl-PL pt_BR:pt-BR pt_PT:pt-PT ro_RO:ro ru_RU:ru-RU sk_SK:sk sl_SI:sl sv_SE:sv-SE ta_IN:ta-IN th_TH:th tr_TR:tr-TR uk_UA:uk vi_VN:vi zh_CN:zh-CN zh_TW:zh-TW'
# pl_ctl PYTHON-LITERAL: the stub's control; 'live_spec' items become live rows: CODE (our texts of CODE), CODE:older (ours
# with another full description), CODE:other (a language without texts here), SPELLING:CODE (our texts of CODE under
# another spelling of its code); each call with a live_spec is a new generation (the stub resets its live set)
cat > "$PL/ctl.py" <<'EOF'
import json, os, sys
d, cat, lit, out, gen = sys.argv[1:6]
CAT = dict(x.split(':') for x in cat.split())
CODE = {v: k for k, v in CAT.items()}
ctl = eval(lit)
def ours(code):
    p = os.path.join(d, CODE[code])
    r = {'language': code}
    for f, n in (('title', 'title.txt'), ('shortDescription', 'short-description.txt'), ('fullDescription', 'full-description.txt')):
        r[f] = open(os.path.join(p, n), encoding='utf-8').read()
    return r
if 'live_spec' in ctl:
    rows = []
    for item in ctl.pop('live_spec'):
        code, _, how = item.partition(':')
        if how == '':
            rows.append(ours(code))
        elif how == 'older':
            rows.append(dict(ours(code), fullDescription='An older text.'))
        elif how == 'other':
            rows.append({'language': code, 'title': 'Platurum', 'shortDescription': 'Other.', 'fullDescription': 'Other text.'})
        else:
            rows.append(dict(ours(how), language=code))
    ctl['live'] = rows
    n = int(open(gen).read()) + 1 if os.path.exists(gen) else 1
    open(gen, 'w').write(str(n))
    ctl['gen'] = n
json.dump(ctl, open(out, 'w', encoding='utf-8'), ensure_ascii=False)
EOF
pl_ctl() { python3 -I "$PL/ctl.py" "$LTX" "$PL_CAT" "$1" "${2:-$PU/stub/control.json}" "$PL/gen"; }
printf '%s\n' "exec python3 -I -B $(printf '%q' "$LPY") \"\$@\"" > "$PL/launch.sh"
: > "$PL/ranges"
# pl / pl_tty: one listings run; its range of stub requests is kept for PL-ALL
pl() { local id=$1 a; shift; a=$(wc -l < "$PU/stub/log.jsonl"); RK_SCRIPT="$PL/launch.sh"; rk "$id" "$@"; echo "$a $(wc -l < "$PU/stub/log.jsonl")" >> "$PL/ranges"; }
pl_tty() { local id=$1 a; shift; a=$(wc -l < "$PU/stub/log.jsonl"); RK_SCRIPT="$PL/launch.sh"; rk_tty "$id" "$@"; echo "$a $(wc -l < "$PU/stub/log.jsonl")" >> "$PL/ranges"; }
pl_puts() { pu_q listing-put path | tr '|' '\n' | sed 's#.*/##' | tr '\n' ' '; }
pl_without() { local x; x=$(tr ' ' '\n' <<<"$PLAY34"); for e in "$@"; do x=$(grep -vxF -- "$e" <<<"$x"); done; tr '\n' ' ' <<<"$x"; }
pl_lit() { tr ' ' '\n' <<<"$*" | grep -v '^$' | sed "s/.*/'&'/" | paste -sd, -; }
pl_tail() { pu_calls | awk '{ print $(NF-2), $(NF-1), $NF }'; }
PLK=(--listings --key-dir "$PU/keys" "${STUBARGS[@]}")
PL_ALL_BUT_EN_RU=$(pl_without en-US ru-RU)
PL_SMALL=$(pl_lit "$(pl_without de-DE fa-IR ja-JP)")   # E15: three languages to create (fa_IR with ZWNJ, ja_JP)
pl_expect() {   # pl_expect N: the calls of a whole run creating N languages
    printf 'token insert token listings'; for ((i = 0; i < $1; i++)); do printf ' token listing-put'; done
    printf ' token listings token validate token commit'
}

# ---------- PL1-PL3, PL11, PL-S: the whole run; en-US listed with another full text, ru-RU listed, fr-CA not ours ----------
pl_ctl "{'live_spec': ['en-US:older', 'ru-RU', 'fr-CA:other']}"
pu_mark; shim_mark; TEES0=$(ls "$PU"/stdin.* 2>/dev/null | wc -l)
pl pl1 "${PLK[@]}" --confirm 32
ok_eq PL1 "the whole run: exit code; the calls in order (insert, the listings, 32 PUTs, the listings again, validate, commit; each with its own token)" \
    "$RC $(pu_calls)" "0 $(pl_expect 32)"
ok_eq PL2 "the PUTs: exactly the 32 languages of the texts Play did not list (not en-US, not ru-RU), sorted" "$(pl_puts)" "$PL_ALL_BUT_EN_RU"
cat > "$PL/bodies.py" <<'EOF'
import json, os, sys
d, cat = sys.argv[1:3]
CODE = {v: k for k, v in (x.split(':') for x in cat.split())}
good = bad = 0
for r in map(json.loads, sys.stdin):
    if r['call'] != 'listing-put':
        continue
    lang = r['path'].rsplit('/', 1)[1]
    b = json.loads(r['body'])
    p = os.path.join(d, CODE[lang])
    want = {'language': lang}
    for f, n in (('title', 'title.txt'), ('shortDescription', 'short-description.txt'), ('fullDescription', 'full-description.txt')):
        want[f] = open(os.path.join(p, n), encoding='utf-8').read()
    if b == want and r['ctype'].startswith('application/json') and r['method'] == 'PUT':
        good += 1
    else:
        bad += 1
print(good, bad)
EOF
PL3B=$(pu_since | python3 -I "$PL/bodies.py" "$LTX" "$PL_CAT")
ok_eq PL3 "the PUT bodies (E11): language = the path, exactly the four fields, the texts equal to the fixture's files (read here; fa_IR with ZWNJ, CJK): equal, not equal" \
    "$PL3B" "32 0"
ok_eq PL3 "what is printed of the listings Play has: en-US differs in its full text only, ru-RU the same, fr-CA untouched" \
    "$(inout pl1 'play-upload: listed in Play, not written: en-US (as en-US): title same, short same, full differs (Play 14, ours 3867 characters)') $(inout pl1 'play-upload: listed in Play, not written: ru-RU (as ru-RU): title same, short same, full same') $(inout pl1 'play-upload: listed in Play, no texts here, untouched (1): fr-CA')" \
    "1 1 1"
ok_eq PL7 "E9: the WARNING for fr-FR beside fr-CA, printed before the commit" \
    "$(inout pl1 'play-upload: WARNING: fr-FR is to be created while Play lists fr-CA of the same base language; if Play takes both for one language, answer n')" 1
ok_eq PL11 "E16, E7: the review line (no version number in the whole output), then the order HEAD, review, confirmation, the commit's OK" \
    "$(inout pl1 'play-upload: review: committed without changesNotSentForReview: Google decides whether these listings go to review now; Play Console -> Publishing overview shows them. To hold them for your own "Send for review", run with NOT_SENT_FOR_REVIEW=1 (--not-sent-for-review)') $(inout pl1 "play-upload: HEAD $PL_HEAD; to create (32): ${PL_ALL_BUT_EN_RU% }") $(grep -c '1\.0\.[0-9]' "$T/io/pl1.out") $(sed -n -e 's/^play-upload: HEAD .*/HEAD/p' -e 's/^play-upload: review: .*/review/p' -e 's/^play-upload: confirmed by --confirm 32$/confirmed/p' -e 's/^play-upload: OK: 32 store listings committed (edit selftestEdit-01): .*/OK/p' "$T/io/pl1.out" | tr '\n' ' ')" \
    "1 1 0 HEAD review confirmed OK "
ok_eq PL11 "the commit: no query (the default; E7)" "$(pu_q commit query)" ""
TEES=$(ls "$PU"/stdin.* 2>/dev/null | wc -l)
ok_eq PL-S "standard input of every container of the run (the shim's copies): 37, each exactly the invented PEM; the run's output holding a secret of the pattern file" \
    "$((TEES - TEES0)) $(for f in "$PU"/stdin.*; do cmp -s -- "$f" "$PU/sa.pem" && echo same; done | grep -c same) $(cat -- "$T/io/pl1.out" "$T/io/pl1.err" | grep -caF -f "$PATS")" \
    "37 $TEES 0"
ok_eq PL-S "the containers of the run: play 37 (the label of the notes mode's API calls), playup 0" "$(runs_of play) $(runs_of playup)" "37 0"

# ---------- PL4: the second run: nothing to send ----------
pu_mark
pl pl4 "${PLK[@]}" --confirm 1
ok_eq PL4 "a second run over what the first committed: exit code, nothing to send, the calls (no PUT), the edit deleted" \
    "$RC $(inout pl4 'play-upload: every language of the texts has a store listing: nothing to send') $(inout pl4 'play-upload: edit selftestEdit-01 deleted; nothing was published') $(pu_calls)" \
    "0 1 1 token insert token listings token delete"

# ---------- PL8 (item 8): after the listings exist, the notes upload sends to every listed language ----------
pu_rel "$PU/r/pl8" 1.0.2 100020 "$PC2"
pu_mark
pu pl8 v1.0.2 --key-dir "$PU/keys" --out-root "$PU/r/pl8" "${STUBARGS[@]}" --confirm 100020
ok_eq PL8 "item 8: play-upload v1.0.2 against the listings the stub now holds: exit code, release notes sent to the 34 Play codes, the update's languages" \
    "$RC $(inout pl8 "play-upload: release notes sent (34): $PLAY34") $(pu_q update body | python3 -I -c 'import json, sys; print(" ".join(n["language"] for n in json.load(sys.stdin)["releases"][0]["releaseNotes"]))')" \
    "0 1 $PLAY34"

# ---------- PL8b: --not-sent-for-review; the notes mode refuses it ----------
pl_ctl "{'live_spec': [$PL_SMALL]}"
pu_mark
pl pl8b "${PLK[@]}" --confirm 3 --not-sent-for-review
ok_eq PL8b "--not-sent-for-review: exit code, the PUTs, the commit's query, the review line" \
    "$RC $(pl_puts)$(pu_q commit query) $(inout pl8b 'play-upload: review: changesNotSentForReview=true: the listings are not sent for review; send them in Play Console -> Publishing overview')" \
    "0 de-DE fa-IR ja-JP changesNotSentForReview=true 1"
pu_mark; shim_mark
pu pl8c v1.0.2 --key-dir "$PU/keys" --out-root "$PU/r/ok" "${STUBARGS[@]}" --confirm 100020 --not-sent-for-review
ok_eq PL8b "the notes mode with --not-sent-for-review: exit code, the refusal, nothing sent" \
    "$RC $(inerr pl8c 'play-upload: refused: --not-sent-for-review is read with --listings or --images only') $(pu_since | wc -l) $(( $(runs_of play) + $(runs_of playup) ))" "1 1 0 0"

# ---------- PL5 (E10, E22): Play's answers that are not what was sent; the edit deleted, nothing validated or committed ----------
pl_case() {   # pl_case ID KNOBS: one run with --confirm 3 over the small live set and those knobs
    pl_ctl "{'live_spec': [$PL_SMALL], $2}"; pu_mark
    pl "$1" "${PLK[@]}" --confirm 3
}
DE_T=$(python3 -I -c 'import sys; print(len(open(sys.argv[1], encoding="utf-8").read()))' "$LTX/de_DE/title.txt")
pl_case pl5a "'put_echo': 'title'"
ok_eq PL5 "Play echoes another title: exit code, the refusal (lengths and the first difference, no text), the last calls" \
    "$RC $(inerr pl5a "play-upload: refused: edits.listings.update: Play's answer is not the listing that was sent: de-DE: title differs (Play $((DE_T + 2)), ours $DE_T characters; first difference at $DE_T)") $(pl_tail) $(pu_calls | grep -cE 'validate|commit')" \
    "1 1 listing-put token delete 0"
PL_L1_OVER="play-upload: refused: edits.listings.list (after): the listing en-US that Play already had is not the same; nothing is committed"
pl_case pl5b "'overwrite_on_put': 'title'"
ok_eq PL5 "Play changes en-US's title while the PUTs go in: exit code, the refusal, the last calls, no validate or commit" \
    "$RC $(inerr pl5b "$PL_L1_OVER") $(pl_tail) $(pu_calls | grep -cE 'validate|commit')" "1 1 listings token delete 0"
pl_case pl5c "'overwrite_on_put': 'video'"
ok_eq PL5 "Play adds a video to en-US: exit code, the refusal (the whole row compared), the last calls, no validate or commit" \
    "$RC $(inerr pl5c "$PL_L1_OVER") $(pl_tail) $(pu_calls | grep -cE 'validate|commit')" "1 1 listings token delete 0"
pl_case pl5d "'drop_on_put': True"
ok_eq PL5 "Play keeps none of the PUTs: exit code, the refusal, the last calls" \
    "$RC $(inerr pl5d 'play-upload: refused: edits.listings.list (after): Play lists 31; expected the earlier languages and the created ones: missing de-DE fa-IR ja-JP, extra none') $(pl_tail) $(pu_calls | grep -cE 'validate|commit')" \
    "1 1 listings token delete 0"
pl_case pl5e "'extra_on_put': 'xx-XX'"
ok_eq PL5 "Play lists one more language after the PUTs: exit code, the refusal (the set compared both ways), the last calls" \
    "$RC $(inerr pl5e 'play-upload: refused: edits.listings.list (after): Play lists 35; expected the earlier languages and the created ones: missing none, extra xx-XX') $(pl_tail) $(pu_calls | grep -cE 'validate|commit')" \
    "1 1 listings token delete 0"
pl_case pl5f "'respell_on_put': True"
ok_eq PL5 "E22: Play re-spells the created codes (de-de, fa-ir, ja-jp): exit code, the refusal (the set compared case-sensitively), the last calls" \
    "$RC $(inerr pl5f 'play-upload: refused: edits.listings.list (after): Play lists 34; expected the earlier languages and the created ones: missing de-DE fa-IR ja-JP, extra de-de fa-ir ja-jp') $(pl_tail) $(pu_calls | grep -cE 'validate|commit')" \
    "1 1 listings token delete 0"

# round 1 (review A F6): a created row whose short or full text comes back changed, or with a field of its own
DE_S=$(python3 -I -c 'import sys; print(len(open(sys.argv[1], encoding="utf-8").read()))' "$LTX/de_DE/short-description.txt")
DE_F=$(python3 -I -c 'import sys; print(len(open(sys.argv[1], encoding="utf-8").read()))' "$LTX/de_DE/full-description.txt")
pl_case pl5g "'put_echo': 'shortDescription'"
ok_eq PL5 "Play echoes another short description: exit code, the refusal, the last calls, no validate or commit" \
    "$RC $(inerr pl5g "play-upload: refused: edits.listings.update: Play's answer is not the listing that was sent: de-DE: shortDescription differs (Play $((DE_S + 2)), ours $DE_S characters; first difference at $DE_S)") $(pl_tail) $(pu_calls | grep -cE 'validate|commit')" \
    "1 1 listing-put token delete 0"
pl_case pl5h "'change_staged': 'fullDescription'"
ok_eq PL5 "Play keeps another full description than it echoed: exit code, the refusal at the second read, the last calls, no validate or commit" \
    "$RC $(inerr pl5h "play-upload: refused: edits.listings.list (after): the created listing is not ours: de-DE: fullDescription differs (Play $((DE_F + 2)), ours $DE_F characters; first difference at $DE_F)") $(pl_tail) $(pu_calls | grep -cE 'validate|commit')" \
    "1 1 listings token delete 0"
pl_case pl5i "'extra_field_on_put': True"
ok_eq PL5 "Play keeps a created listing with a field of its own (a video): exit code, the refusal, the last calls, no validate or commit" \
    "$RC $(inerr pl5i 'play-upload: refused: edits.listings.list (after): the created listing is not ours: de-DE: other fields video') $(pl_tail) $(pu_calls | grep -cE 'validate|commit')" \
    "1 1 listings token delete 0"

# ---------- PL6 (E1): L0 that is not a whole list of listings; a wrong --confirm ----------
pl_case pl6a "'l0_form': 'nokey'"
ok_eq PL6 "E1: L0 without its listings key while the stub's live set holds en-US: exit code, the refusal, the calls (no PUT), what the stub served" \
    "$RC $(inerr pl6a 'play-upload: refused: edits.listings.list: the reply holds no list of listings; nothing is sent') $(pu_calls) $(pu_q listings served | grep -c "'en-US'")" \
    "1 1 token insert token listings token delete 1"
pl_case pl6c "'l0_form': 'notlist'"
ok_eq PL6 "L0 whose listings is not a list: exit code, the refusal, the calls" \
    "$RC $(inerr pl6c 'play-upload: refused: edits.listings.list: the reply holds no list of listings; nothing is sent') $(pu_calls)" \
    "1 1 token insert token listings token delete"
pl_case pl6d "'l0_form': 'badrow'"
ok_eq PL6 "L0 with a row without a language: exit code, the refusal, the calls" \
    "$RC $(inerr pl6d 'play-upload: refused: edits.listings.list: a listing without a well-formed language (None)') $(pu_calls)" \
    "1 1 token insert token listings token delete"
pl_case pl6e "'l0_form': 'dup'"
ok_eq PL6 "L0 listing a language twice (ar and AR): exit code, the refusal, the calls" \
    "$RC $(inerr pl6e 'play-upload: refused: edits.listings.list: the language AR is listed twice') $(pu_calls)" \
    "1 1 token insert token listings token delete"
pl_ctl "{'live_spec': ['ru-RU']}"; pu_mark
pl pl6b "${PLK[@]}" --confirm 32
ok_eq PL6 "E1: L0 without en-US (['ru-RU']): exit code, the refusal, the calls (no PUT)" \
    "$RC $(inerr pl6b 'play-upload: refused: edits.listings.list: Play lists no en-US (the default listing); this run expects it and sends nothing') $(pu_calls)" \
    "1 1 token insert token listings token delete"
pl_ctl "{'live_spec': [$PL_SMALL]}"; pu_mark
pl pl6f "${PLK[@]}" --confirm 5
ok_eq PL6 "--confirm 5 where 3 are to be created: exit code, the refusal, the calls (no PUT)" \
    "$RC $(inerr pl6f 'play-upload: refused: --confirm 5 is not the number of languages to create, 3') $(pu_calls)" \
    "1 1 token insert token listings token delete"

# ---------- PL7 (E9, E21), PL9e: codes spelled otherwise by Play; answer n on a terminal ----------
pl_ctl "{'live_spec': [$(pl_lit "$(pl_without de-DE fa-IR ja-JP en-US ru-RU no-NO)"), 'EN-us:en-US', 'RU-ru:ru-RU', 'nb-NO:other']}"
pu_mark
pl_tty pl7 "[y/N] =$PU/ans-n" -- "${PLK[@]}"
ok_eq PL7 "E21: Play lists EN-us and RU-ru: no PUT to either; nb-NO beside our no-NO: the PUTs, the WARNING, the listed lines" \
    "$(pl_puts)$(pu_ts pl7 | grep -cxF 'play-upload: WARNING: no-NO is to be created while Play lists nb-NO of the same base language; if Play takes both for one language, answer n') $(pu_ts pl7 | grep -cxF 'play-upload: listed in Play, not written: ru-RU (as RU-ru): title same, short same, full same') $(pu_ts pl7 | grep -cxF 'play-upload: listed in Play, not written: en-US (as EN-us): title same, short same, full same')" \
    "de-DE fa-IR ja-JP no-NO 1 1 1"
ok_eq PL9e "answer n at the question: exit code, the question, not committed, the edit deleted after validate, no commit" \
    "$RC $(pu_ts pl7 | grep -c '^Commit: create 4 store listings of app.platurum.wallet? \[y/N\] ') $(pu_ts pl7 | grep -c 'play-upload: not committed$') $(pl_tail) $(pu_calls | grep -c commit)" \
    "1 1 1 validate token delete 0"

# round 1 (review A F2, brief item 7): only y/yes commits; no terminal and no --confirm is refused before anything is sent
printf '\n' > "$PU/ans-enter"; printf '\004' > "$PU/ans-eof"
for a in enter eof; do
    pl_ctl "{'live_spec': [$PL_SMALL]}"; pu_mark
    pl_tty "pl9j$a" "[y/N] =$PU/ans-$a" -- "${PLK[@]}"
    ok_eq PL9j "the answer $a at the question: exit code, the question, not committed, the edit deleted after validate, no commit" \
        "$RC $(pu_ts "pl9j$a" | grep -c '^Commit: create 3 store listings of app.platurum.wallet? \[y/N\] ') $(pu_ts "pl9j$a" | grep -c 'play-upload: not committed$') $(pl_tail) $(pu_calls | grep -c commit)" \
        "1 1 1 validate token delete 0"
done
pl_ctl "{'live_spec': [$PL_SMALL]}"
pu_mark; shim_mark
pl pl9i "${PLK[@]}"
ok_eq PL9i "--listings without a terminal and without --confirm: exit code, the refusal, nothing sent (stub requests, play containers)" \
    "$RC $(inerr pl9i 'play-upload: refused: no terminal for the question [y/N]; to commit without it give CONFIRM=<the number of languages to create> (make) or --confirm <that number>') $(pu_since | wc -l) $(( $(runs_of play) + $(runs_of playup) ))" \
    "1 1 0 0"

# ---------- PL9a-d (E3): Google's errors at a PUT, the second read, validate, the commit ----------
pl_case pl9a "'error': {'call': 'listing-put', 'nth': 1, 'status': 403, 'body': json.dumps({'error': {'code': 403, 'message': 'The caller does not have permission'}})}"
ok_eq PL9a "a PUT answered 403: exit code, Google's text, the permission hint (E4), one PUT only, the edit deleted" \
    "$RC $(inerr pl9a 'play-upload: refused: edits.listings.update de-DE: Google answered HTTP 403: The caller does not have permission') $(inerr pl9a 'play-upload: the service account may lack Play'"'"'s store-listing permission: Play Console -> Users and permissions -> the account -> Platurum -> "Manage store presence" (README "The release command", Google Play by API: the store listings)') $(pu_calls | grep -o listing-put | wc -l) $(pl_tail)" \
    "1 1 1 1 listing-put token delete"
pl_case pl9b "'error': {'call': 'listings', 'nth': 2, 'status': 500, 'body': json.dumps({'error': {'code': 500, 'message': 'Internal error'}})}"
ok_eq PL9b "the second read of the listings answered 500: exit code, the refusal, no validate, the edit deleted" \
    "$RC $(inerr pl9b 'play-upload: refused: edits.listings.list (after): Google answered HTTP 500: Internal error') $(pu_calls | grep -cE 'validate|commit') $(pl_tail)" \
    "1 1 0 listings token delete"
pl_case pl9c "'error': {'call': 'validate', 'status': 400, 'body': json.dumps({'error': {'code': 400, 'message': 'Validation failed'}})}"
ok_eq PL9c "validate answered 400: exit code, Google's text, no commit, the edit deleted" \
    "$RC $(inerr pl9c 'play-upload: refused: edits.validate: Google answered HTTP 400: Validation failed') $(pu_calls | grep -c commit) $(pl_tail)" \
    "1 1 0 validate token delete"
pl_case pl9d "'error': {'call': 'commit', 'status': 503, 'body': json.dumps({'error': {'code': 503, 'message': 'The service is currently unavailable.'}})}"
ok_eq PL9d "the commit answered 503 (E3d): exit code, the refusal, the outcome said unknown in listings words, no \"nothing was published\", no traceback, the last calls (no DELETE after the commit)" \
    "$RC $(inerr pl9d 'play-upload: refused: edits.commit: Google answered HTTP 503: The service is currently unavailable.') $(inout pl9d "play-upload: the commit of edit selftestEdit-01 was started and its outcome is unknown: look at the store listing's languages in Play Console; a new run creates only the languages still missing (an edit that was not committed expires at 2026-12-03 00:00:00 UTC)") $(cat -- "$T/io/pl9d.out" "$T/io/pl9d.err" | grep -c 'nothing was published') $(cat -- "$T/io/pl9d.out" "$T/io/pl9d.err" | grep -c 'Traceback') $(pl_tail)" \
    "1 1 1 0 0 validate token commit"

# ---------- PL9f-h (E3f, E3g, E19): refusals before anything is sent ----------
pl_ref() {   # pl_ref CELL WHAT ID MESSAGE ARGS...: one refused listings run, nothing sent
    local cell=$1 what=$2 id=$3 msg=$4; shift 4
    pu_mark; shim_mark
    pl "$id" "$@"
    ok_eq "$cell" "$what: exit code, the refusal, nothing sent (stub requests, play containers)" \
        "$RC $(inerr "$id" "$msg") $(pu_since | wc -l) $(( $(runs_of play) + $(runs_of playup) ))" "1 1 0 0"
}
printf 'x' >> "$LTX/de_DE/title.txt"
pl_ref PL9f "a text changed and not committed" pl9f1 "play-upload: refused: contrib/platurum/play-listing has uncommitted changes; what is sent is HEAD's texts: commit them first" "${PLK[@]}" --confirm 3
lgit checkout -q -- contrib/platurum/play-listing
lgit checkout -q -b bad-eo
mkdir "$LTX/eo_UY"; cp -- "$LTX"/en/*.txt "$LTX/eo_UY/"; lgit add contrib; lgit commit -qm eo
pl_ref PL9f "HEAD's texts with an eo_UY directory (HEAD's check.py refuses)" pl9f2 "play-upload: refused: play listing: eo_UY: Play offers no such language" "${PLK[@]}" --confirm 3
lgit checkout -q -f platurum; lgit checkout -q -b bad-kk
mkdir "$LTX/kk_KZ"; cp -- "$LTX"/en/*.txt "$LTX/kk_KZ/"; lgit add contrib; lgit commit -qm kk
pl_ref PL9f "HEAD's texts with a directory the table has no row for" pl9f3 "play-upload: refused: play listing: kk_KZ: no row in the table of Play languages (play-upload.py PLAY_LANG)" "${PLK[@]}" --confirm 3
lgit checkout -q -f platurum; lgit checkout -q -b bad-en
lgit rm -q -r contrib/platurum/play-listing/en; lgit commit -qm no-en
pl_ref PL9f "HEAD's texts without en" pl9f4 "play-upload: refused: play listing: missing en" "${PLK[@]}" --confirm 3
lgit checkout -q -f platurum; lgit checkout -q -b bad-table
cat > "$PL/table.py" <<'EOF'
import sys
p = sys.argv[1]
s = open(p).read()
assert s.count("'eo_UY': None,") == 1
open(p, 'w').write(s.replace("'eo_UY': None,", "'eo_UY': None, 'kk_KZ': None,"))
EOF
python3 -I "$PL/table.py" "$LPY"
lgit add contrib; lgit commit -qm table; PL_BADT=$(lgit rev-parse HEAD)
lgit show platurum:contrib/platurum/release/play-upload.py > "$LPY"
pl_ref PL9f "HEAD's table of Play languages differs from the running script's" pl9f5 "play-upload: refused: the table of Play languages of HEAD $PL_BADT is not this script's (play-upload.py PLAY_LANG): run the play-upload.py of HEAD" "${PLK[@]}" --confirm 3
lgit checkout -q -f platurum; lgit checkout -q -b bad-inj
cat > "$PL/inj.py" <<'EOF'
import sys
p = sys.argv[1]
s = open(p).read()
assert s.count("'pt_PT': 'pt-PT',") == 1
open(p, 'w').write(s.replace("'pt_PT': 'pt-PT',", "'pt_PT': 'pt-BR',"))
EOF
python3 -I "$PL/inj.py" "$LPY"
lgit add contrib; lgit commit -qm inj
pl_ref PL9k "a table mapping two catalogues to one Play code (HEAD's and the running script's alike)" pl9k "play-upload: refused: the store-listing texts: pt_BR and pt_PT map to one Play code pt-BR (play-upload.py PLAY_LANG)" "${PLK[@]}" --confirm 3
lgit checkout -q -f platurum
pl_ref PL9l "--listings with --confirm abc" pl9l "play-upload: refused: --confirm must be the number of languages to create (digits): abc" "${PLK[@]}" --confirm abc
ok_eq PL9f "the listings fixture back at its commit, clean, its script the product's" \
    "$([ "$(lgit rev-parse HEAD)" = "$PL_HEAD" ] && echo head) $(lgit status --porcelain | wc -l) $(cmp -s -- "$SELF_DIR/play-upload.py" "$LPY" && echo same)" "head 0 same"
pl_ref PL9g "--listings with a TAG" pl9g1 "play-upload: refused: --listings takes no TAG: it sends the store-listing texts of HEAD, not a release" "${PLK[@]}" v1.0.2 --confirm 3
pl_ref PL9g "--listings with --out-root" pl9g2 "play-upload: refused: --out-root is not read with --listings" "${PLK[@]}" --out-root "$PU/r/ok" --confirm 3
# E19 (verbatim in the go-ahead): a rehearsal with the default key directory, which holds a dummy key of mode 644 (no
# secret content); without a terminal and without --confirm: the rehearsal refusal comes first, not the key's mode nor the
# terminal
PL_DK="$DEF/play-service-account.json"
[ ! -e "$PL_DK" ] || fatal "$PL_DK exists before PL9h"
printf '{}\n' > "$PL_DK"; chmod 644 "$PL_DK"
pl_ref PL9h "E19: --listings --stub with the default key directory (a dummy key of mode 644 there), no terminal, no --confirm" pl9h \
    "play-upload: refused: a rehearsal (--stub) needs a --key-dir other than the default one" --listings "${STUBARGS[@]}"
# round 1 (review B 3): the same directory typed explicitly as --key-dir, with --confirm: still the rehearsal refusal, no key read
pl_ref PL9h "E19: --listings --stub --key-dir set explicitly to the default directory (the dummy key of mode 644 there), --confirm 3" pl9h2 \
    "play-upload: refused: a rehearsal (--stub) needs a --key-dir other than the default one" --listings --key-dir "$DEF" "${STUBARGS[@]}" --confirm 3
rm -f -- "$PL_DK"

# ---------- PL-ALL (E2, E17): every stub request of every listings run against the allow-list of its edit ----------
PLALL=$(python3 -I - "$PU/stub/log.jsonl" "$PL/ranges" <<'EOF'
import json, sys
log = open(sys.argv[1]).read().splitlines()
A = '/androidpublisher/v3/applications/app.platurum.wallet/edits'
bad = puts = n = 0
for line in open(sys.argv[2]):
    a, b = map(int, line.split())
    served = None
    for r in map(json.loads, log[a:b]):
        n += 1
        c = r['call']
        if c == 'insert':
            served = None
            ok = r['method'] == 'POST' and r['path'] == A
        elif c == 'listings':
            if served is None:
                served = {x.casefold() for x in r['served']}
            ok = r['method'] == 'GET'
        elif c == 'listing-put':
            lang = r['path'].rsplit('/', 1)[1]
            puts += 1
            ok = served is not None and lang.casefold() not in served and lang != 'en-US'
        elif c in ('token', 'validate', 'commit'):
            ok = r['method'] == 'POST'
        elif c == 'delete':
            ok = r['method'] == 'DELETE' and r['path'] == A + '/selftestEdit-01'
        else:
            ok = False
        bad += not ok
print(bad, puts, n)
EOF
)
ok_eq PL-ALL "every request of the listings runs (count printed: ${PLALL##* }) on the allow-list of its edit (a PUT only for a code the stub had not served, case folded): outside it; the PUTs counted" \
    "${PLALL% *}" "0 78"

# ---------- PL15 (E6, E18): real mode with its own stateful fake docker; the exact URLs ----------
mkdir -p "$PU/fake16"
cat > "$PU/fake16/docker" <<'EOF'
#!/usr/bin/python3 -I
# a fake docker for the listings mode's real mode: logs argv, keeps the listings in state.json, never runs anything
import json, os, sys
D = os.environ['FAKE16']; a = sys.argv[1:]
with open(D + '/log', 'a') as f:   # the shim's format (the C5 parser reads it, real-mode variant)
    f.write('core=fake\x1f' + ''.join(x + '\x1f' for x in a) + '\n')
with open(D + '/log.json', 'a') as f:
    f.write(json.dumps(a) + '\n')
if a[:2] == ['context', 'inspect']:
    print(os.environ.get('DOCKER_HOST', '')); sys.exit(0)
if a[:2] == ['image', 'inspect']:
    print('sha256:' + 'e' * 64); sys.exit(0)
if a[:1] != ['run']:
    sys.exit(3)
sys.stdin.buffer.read()   # the PEM: read and dropped, never kept (E18)
m = {}
for i, x in enumerate(a):
    if x == '-v':
        src, dst = a[i + 1].split(':')[:2]
        m[dst] = src
img = a.index('sha256:' + 'e' * 64)
proto, token, method, url, kind = a[img + 6:img + 11]
st = json.load(open(D + '/state.json', encoding='utf-8'))
API = 'https://androidpublisher.googleapis.com/androidpublisher/v3/applications/app.platurum.wallet/edits'
if method == 'POST' and url == API:
    out = {'id': 'realEdit-01', 'expiryTimeSeconds': '1796256000'}
elif method == 'GET' and url.endswith('/listings'):
    out = {'listings': st['live'] + st['staged']}
elif method == 'PUT':
    out = json.load(open(m['/req'] + '/body', encoding='utf-8'))
    st['staged'].append(out)
elif url.endswith(':commit'):
    st['live'] += st['staged']; st['staged'] = []
    out = {'id': 'realEdit-01'}
else:
    out = {'id': 'realEdit-01'}
json.dump(st, open(D + '/state.json', 'w', encoding='utf-8'), ensure_ascii=False)
open(m['/out'] + '/body', 'w', encoding='utf-8').write(json.dumps(out, ensure_ascii=False))
open(m['/out'] + '/status', 'w').write('200\n')
open(m['/out'] + '/rc', 'w').write('0\n')
EOF
chmod 700 "$PU/fake16/docker"
pl_ctl "{'live_spec': [$(pl_lit "$(pl_without de-DE)")]}" "$PU/fake16/ctl.json"
python3 -I -c 'import json, sys; c = json.load(open(sys.argv[1])); json.dump({"live": c["live"], "staged": []}, open(sys.argv[2], "w"), ensure_ascii=False)' \
    "$PU/fake16/ctl.json" "$PU/fake16/state.json"
RK_ENV=("PATH=$PU/fake16:$T/bin:/usr/local/bin:/usr/bin:/bin" "DOCKER_HOST=unix://$PU/none.sock" "FAKE16=$PU/fake16")
RK_SCRIPT="$PL/launch.sh"; rk pl15 --listings --key-dir "$PU/keys" --confirm 1
PL15=$(python3 -I - "$PU/fake16/log.json" <<'EOF'
import json, re, sys
runs = [a for a in map(json.loads, open(sys.argv[1])) if a[:1] == ['run']]
nets = sorted({a[a.index('--network') + 1] for a in runs})
print(len(runs), ' '.join(nets))
for a in runs:
    img = [i for i, x in enumerate(a) if re.match(r'^sha256:[0-9a-f]{64}$', x)][0]
    proto, token, method, url, kind = a[img + 6:img + 11]
    print('%s %s %s %s %s' % (proto, token, method, url, kind))
EOF
)
E16="https https://oauth2.googleapis.com/token"; A16="https://androidpublisher.googleapis.com/androidpublisher/v3/applications/app.platurum.wallet/edits"
ok_eq PL15 "real mode (fake docker of its own): exit code, 6 containers on the bridge, the exact URLs, methods and body kinds" \
    "$RC $(tr '\n' '|' <<<"$PL15")" \
    "0 6 bridge|$E16 POST $A16 json|$E16 GET $A16/realEdit-01/listings none|$E16 PUT $A16/realEdit-01/listings/de-DE json|$E16 GET $A16/realEdit-01/listings none|$E16 POST $A16/realEdit-01:validate none|$E16 POST $A16/realEdit-01:commit none|"

# ---------- MP-L (E8): the make target ----------
mk plmk1 -n play-listings KEY_DIR="$PU/keys"
mk plmk2 -n play-listings KEY_DIR="$PU/keys" NOT_SENT_FOR_REVIEW=1
RK_ENV=(NOT_SENT_FOR_REVIEW=1)
mk plmk3 -n play-listings KEY_DIR="$PU/keys"
ok_eq MP-L "make -n play-listings: the recipe line (trailing spaces cut) without, with NOT_SENT_FOR_REVIEW=1, and with it exported only" \
    "$(grep '^python3 ' "$T/io/plmk1.out" | sed 's/ *$//')|$(grep '^python3 ' "$T/io/plmk2.out" | sed 's/ *$//')|$(grep '^python3 ' "$T/io/plmk3.out" | sed 's/ *$//')" \
    "python3 -I -B play-upload.py --listings --key-dir \"\$KEY_DIR\" \${CONFIRM:+--confirm \"\$CONFIRM\"}|python3 -I -B play-upload.py --listings --key-dir \"\$KEY_DIR\" \${CONFIRM:+--confirm \"\$CONFIRM\"} --not-sent-for-review|python3 -I -B play-upload.py --listings --key-dir \"\$KEY_DIR\" \${CONFIRM:+--confirm \"\$CONFIRM\"}"
mk plmk4 play-listings KEY_DIR="$PU/keys" NOT_SENT_FOR_REVIEW=0
mk plmk5 play-upload TAG=v1.0.2 KEY_DIR="$PU/keys" NOT_SENT_FOR_REVIEW=1
ok_eq MP-L "make play-upload NOT_SENT_FOR_REVIEW=1 (an option of the listings only): make's exit code, the refusal, play-upload.py not started" \
    "$RC $(grep -cx 'play-upload: NOT_SENT_FOR_REVIEW= is read by make play-listings and play-images only (the store listings and screenshots)' "$T/io/plmk5.err") $(grep -c 'play-upload.py' "$T/trace/plmk5.log")" "2 1 0"
ok_eq MP-L "make play-listings NOT_SENT_FOR_REVIEW=0: make's exit code, the refusal, play-upload not started" \
    "$RC $(grep -c '^Makefile:[0-9]*: \*\*\* play-listings: NOT_SENT_FOR_REVIEW= takes 1 or nothing\.' "$T/io/plmk4.err") $(grep -c 'play-upload.py' "$T/trace/plmk4.log")" "2 1 0"

# ========== BR-474 (track play-images): play-upload.py --images against the same stub, never a network ==========
# Plan v1 + E1-E12. The frames are PNGs this section makes itself (stdlib zlib, a solid colour per catalogue and scene,
# 360x640, written 07 first); the stub keeps a live list of images per 'language type' set per cell by a control with
# 'img_live' and a new 'img_gen' (pi_ctl), copies it into the edit at insert, applies the copy on commit and drops it on
# delete. Expected values: the sha256 of the frames by `sha256sum` of the files listed here in numeric order (pi_ours), the
# language codes spelled by hand (PL_CAT), the call sequences spelled by hand below. Only PI1 and PI5 use the big SHOTS
# (E5; its catalogues counted by PI0); every other network cell uses one to three catalogues.
PI="$PU/i"; mkdir -p "$PI"
SCENES="01-home 02-invoice 03-paid 04-receive 05-history 06-explain 07-channels"
cat > "$PI/mkpng.py" <<'EOF'
import json, os, struct, sys, zlib
def chunk(t, d):
    return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
def png(w, h, rgb, depth=8, ctype=2, trns=False, pad_to=None, after=b'', badcrc=False):
    px = bytes(rgb) + (b'\xff' if ctype == 6 else b'')
    if depth == 16:
        px = b''.join(bytes([v, v]) for v in px)
    raw = (b'\x00' + px * w) * h
    out = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, depth, ctype, 0, 0, 0))
    if trns:
        out += chunk(b'tRNS', b'\x00\x00\x00\x00\x00\x00')
    idat = chunk(b'IDAT', zlib.compress(raw, 9))
    if badcrc:
        idat = idat[:-5] + bytes([idat[-5] ^ 1]) + idat[-4:]
    out += idat
    end = chunk(b'IEND', b'')
    if pad_to:
        out += chunk(b'prVt', b'\x00' * (pad_to - len(out) - len(end) - 12))
    return out + end + after
mode = sys.argv[1]
if mode == 'shots':   # shots DIR CAT...: the 7 frames of each catalogue, written 07 first (E4)
    d, scenes = sys.argv[2], sys.argv[3].split()
    for i, cat in enumerate(sys.argv[4:]):
        os.makedirs(os.path.join(d, cat), exist_ok=True)
        for s in reversed(range(7)):
            open(os.path.join(d, cat, scenes[s] + '.png'), 'wb').write(png(360, 640, (10 + i, 30 + 20 * s, 200)))
else:                 # one PATH JSON: one frame with the given parameters
    kw = json.loads(sys.argv[3])
    w, h, rgb = kw.pop('w'), kw.pop('h'), kw.pop('rgb', [1, 2, 3])
    if 'after' in kw:
        kw['after'] = kw['after'].encode()
    open(sys.argv[2], 'wb').write(png(w, h, rgb, **kw))
EOF
# pi_ours DIR CAT: the sha256 of its frames 01..07, by sha256sum, in the order spelled here
pi_ours() { local s; for s in $SCENES; do sha256sum < "$1/$2/$s.png" | cut -c1-64; done | paste -sd' ' -; }
# the big SHOTS: every catalogue of the listings but vi_VN; tablets under en/ and ru_RU/ (en/tablet7 holds a
# file that is not a PNG: opening it would refuse the run), a sheet/ beside them
PIS="$PI/shots"
PI_CATS=$(tr ' ' '\n' <<<"$PL_CAT" | cut -d: -f1 | grep -vx vi_VN | paste -sd' ' -)
# shellcheck disable=SC2086
python3 -I "$PI/mkpng.py" shots "$PIS" "$SCENES" $PI_CATS
mkdir -p "$PIS/en/tablet7" "$PIS/en/tablet10" "$PIS/ru_RU/tablet7" "$PIS/sheet"
printf 'not a png\n' > "$PIS/en/tablet7/01-home.png"
python3 -I "$PI/mkpng.py" one "$PIS/en/tablet10/01-home.png" '{"w": 1200, "h": 1920, "rgb": [9, 9, 9]}'
python3 -I "$PI/mkpng.py" one "$PIS/ru_RU/tablet7/01-home.png" '{"w": 1200, "h": 1920, "rgb": [8, 8, 8]}'
python3 -I "$PI/mkpng.py" one "$PIS/sheet/all.png" '{"w": 1000, "h": 1000, "rgb": [7, 7, 7]}'
# small SHOTS: S2 = de_DE, ru_RU; SE = en; S1 = de_DE (the base of the refusals)
python3 -I "$PI/mkpng.py" shots "$PI/s2" "$SCENES" de_DE ru_RU
python3 -I "$PI/mkpng.py" shots "$PI/se" "$SCENES" en
python3 -I "$PI/mkpng.py" shots "$PI/s1" "$SCENES" de_DE
ok_eq PI0 "fixture: 33 catalogues of 7 frames in the big SHOTS, sheet/ and three tablet frames beside them, the tablet7 'frame' not a PNG" \
    "$(find "$PIS" -mindepth 2 -maxdepth 2 -name '0[1-7]-*.png' | wc -l) $(find "$PIS" -mindepth 1 -maxdepth 1 -type d | wc -l) $(find "$PIS" -path '*tablet*' -type f | wc -l) $(head -c 4 "$PIS/en/tablet7/01-home.png")" \
    "231 34 3 not "
# pi_ctl PYTHON-LITERAL: the stub's control for an images cell: 'shots' (a SHOTS dir), 'listings' (codes), 'phone' {code:
# how} (ours, OURS = upper-case hex, rev = ours reversed, b64 = ours in base64, old:N = N others; absent = none),
# 'other' {code: [type, ...]} (two others each), any further knob as is; each call is a new image generation
cat > "$PI/ctl.py" <<'EOF'
import base64, hashlib, json, os, re, sys
cat, lit, out, gen = sys.argv[1:5]
CAT = {v: k for k, v in (x.split(':') for x in cat.split())}
spec = eval(lit)
def frames(code):
    p = os.path.join(spec['shots'], CAT[code])
    fs = sorted((f for f in os.listdir(p) if re.match(r'^0[1-7]-.*\.png$', f)), key=lambda f: f[:2])
    return [open(os.path.join(p, f), 'rb').read() for f in fs]
def old(code, typ, n):
    return [{'sha256': hashlib.sha256(('old %s %s %d' % (code, typ, i)).encode()).hexdigest(),
             'sha1': hashlib.sha1(('old %s %s %d' % (code, typ, i)).encode()).hexdigest()} for i in range(n)]
live = {}
for code, how in spec.pop('phone', {}).items():
    k = code + ' phoneScreenshots'
    if how.startswith('old:'):
        live[k] = old(code, 'phone', int(how[4:]))
        continue
    rows = [{'sha256': hashlib.sha256(b).hexdigest(), 'sha1': hashlib.sha1(b).hexdigest()} for b in frames(code)]
    if how == 'OURS':
        rows = [dict(r, sha256=r['sha256'].upper()) for r in rows]
    elif how == 'rev':
        rows = rows[::-1]
    elif how == 'b64':
        rows = [{'sha256': base64.b64encode(hashlib.sha256(b).digest()).decode()} for b in frames(code)]
    live[k] = rows
for code, types in spec.pop('other', {}).items():
    for t in types:
        live[code + ' ' + t] = old(code, t, 2)
spec.pop('shots')
n = int(open(gen).read()) + 1 if os.path.exists(gen) else 1
open(gen, 'w').write(str(n))
spec.update({'img_live': live, 'img_gen': 'i%d' % n})
json.dump(spec, open(out, 'w'))
print('i%d' % n)
EOF
pi_ctl() { PI_GEN=$(python3 -I "$PI/ctl.py" "$PL_CAT" "$1" "$PU/stub/control.json" "$PI/gen"); }
PIK=(--key-dir "$PU/keys" "${STUBARGS[@]}")
: > "$PI/ranges"
# pi ID DIR ARGS... / pi_tty ID DIR FEED... -- ARGS...: one images run over SHOTS=DIR; its range of stub requests is kept for PI4
pi() { local id=$1 dir=$2 a; shift 2; a=$(wc -l < "$PU/stub/log.jsonl"); RK_SCRIPT="$PU/launch.sh"; rk "$id" --images "$dir" "${PIK[@]}" "$@"; echo "$a $(wc -l < "$PU/stub/log.jsonl") $dir" >> "$PI/ranges"; }
pi_tty() {
    local id=$1 dir=$2 a f=(); shift 2
    while [ "$1" != -- ]; do f+=("$1"); shift; done; shift
    a=$(wc -l < "$PU/stub/log.jsonl"); RK_SCRIPT="$PU/launch.sh"; rk_tty "$id" "${f[@]}" -- --images "$dir" "${PIK[@]}" "$@"
    echo "$a $(wc -l < "$PU/stub/log.jsonl") $dir" >> "$PI/ranges"
}
# pi_seq: the calls since the mark without the token requests; an image call as call:language:type (P, 7, 10)
pi_seq() { pu_since | python3 -I -c '
import json, sys
T = {"phoneScreenshots": "P", "sevenInchScreenshots": "7", "tenInchScreenshots": "10"}
out = []
for r in map(json.loads, sys.stdin):
    if r["call"] == "token":
        continue
    out.append(r["call"] + (":%s:%s" % (r["lang"], T.get(r["type"], r["type"])) if r["call"].startswith("img-") else ""))
print(" ".join(out))'; }
# pi_same: the stub's live images now equal to those of the cell's generation as loaded (nothing committed)
pi_same() { cmp -s -- "$PU/stub/img-before.$PI_GEN.json" "$PU/stub/img-live.json" && echo same || echo changed; }
pi_nets() { echo $(( $(runs_of play) + $(runs_of playup) + $(runs_of playimg) )); }

# ---------- PI1-PI3, PI6, PI-S, PI9t: the whole run over 33 languages; 5 replaced, 28 already ours, vi not in SHOTS ----------
PI_EQ=$(tr ' ' '\n' <<<"$PLAY34" | grep -vxE 'vi|en-US|de-DE|fa-IR|fr-FR|ja-JP|ru-RU' | sed "s/.*/'&': 'ours'/" | paste -sd, -)
pi_ctl "{'shots': '$PIS', 'listings': '$PLAY34'.split(), 'phone': {$PI_EQ, 'en-US': 'old:8', 'de-DE': 'rev', 'fr-FR': 'old:3', 'fa-IR': 'b64', 'ru-RU': 'OURS', 'vi': 'old:2'}, 'other': {'en-US': ['sevenInchScreenshots', 'tenInchScreenshots', 'featureGraphic', 'icon'], 'ru-RU': ['sevenInchScreenshots', 'tenInchScreenshots', 'featureGraphic', 'icon'], 'vi': ['sevenInchScreenshots']}}"
PI1_GEN=$PI_GEN
pu_mark; shim_mark; TEES0=$(ls "$PU"/stdin.* 2>/dev/null | wc -l)
pi pi1 "$PIS" --confirm 5
S33=$(tr ' ' '\n' <<<"$PLAY34" | grep -vx vi | paste -sd' ' -)
PI1_WANT="insert listings"
for c in $S33; do PI1_WANT+=" img-list:$c:P"; done
for c in de-DE en-US fa-IR fr-FR ja-JP; do
    [ "$c" != en-US ] || PI1_WANT+=" img-list:en-US:7 img-list:en-US:10"
    [ "$c" = ja-JP ] || PI1_WANT+=" img-deleteall:$c:P"
    for i in 1 2 3 4 5 6 7; do PI1_WANT+=" img-upload:$c:P"; done
    [ "$c" != en-US ] || PI1_WANT+=" img-list:en-US:7 img-list:en-US:10"
done
for c in $S33; do PI1_WANT+=" img-list:$c:P"; done
PI1_WANT+=" validate commit"
ok_eq PI1 "the whole run: exit code; the calls in order (insert, listings, 33 lists, per replaced language its deleteall when Play had some and 7 uploads, en-US's tablets read before and after, 33 lists again, validate, commit)" \
    "$RC $(pi_seq)" "0 $PI1_WANT"
ok_eq PI1 "every call carried its own token: token requests = the other requests" \
    "$(pu_since | grep -c '"call": "token"') $(pu_since | grep -vc '"call": "token"')" "113 113"
cat > "$PI/uploads.py" <<'EOF'
import json, sys
want = dict(x.split('=') for x in sys.argv[1:])   # code=h1,h2,...,h7
U = '/upload/androidpublisher/v3/applications/app.platurum.wallet/edits/selftestEdit-01/listings/'
got = {}
for r in map(json.loads, sys.stdin):
    if r['call'] != 'img-upload':
        continue
    ok = r['method'] == 'POST' and r['path'] == U + r['lang'] + '/phoneScreenshots' and r['query'] == 'uploadType=media' \
        and r['ctype'] == 'image/png'
    got.setdefault(r['lang'], []).append(r['sha256'] if ok else 'BAD')
for c in sorted(set(want) | set(got)):
    print('%s %s' % (c, 'ours' if got.get(c) == want.get(c, '').split(',') else 'differs'))
EOF
pi_want() { local c=$1 cat; cat=$(tr ' ' '\n' <<<"$PL_CAT" | grep ":$c\$" | cut -d: -f1); echo "$c=$(pi_ours "$2" "$cat" | tr ' ' ',')"; }
ok_eq PI2 "E4: per replaced language, its uploads: POST to the upload path, uploadType=media, image/png, the sha256 sequence = sha256sum of 01..07 (files written 07 first); no other language uploaded" \
    "$(pu_since | python3 -I "$PI/uploads.py" "$(pi_want de-DE "$PIS")" "$(pi_want en-US "$PIS")" "$(pi_want fa-IR "$PIS")" "$(pi_want fr-FR "$PIS")" "$(pi_want ja-JP "$PIS")" | tr '\n' '|')" \
    "de-DE ours|en-US ours|fa-IR ours|fr-FR ours|ja-JP ours|"
cat > "$PI/live.py" <<'EOF'
import json, sys
before, live = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
want = dict(x.split('=') for x in sys.argv[3:])
same = rep = bad = 0
for k in sorted(set(before) | set(live)):
    code, typ = k.split(' ')
    if code in want and typ == 'phoneScreenshots':
        if [x['sha256'] for x in live.get(k, [])] == want[code].split(','): rep += 1
        else: bad += 1; print('BAD ' + k, file=sys.stderr)
    elif before.get(k) == live.get(k): same += 1
    else: bad += 1; print('BAD ' + k, file=sys.stderr)
print(same, rep, bad)
EOF
ok_eq PI3 "E6: the stub's live images after the commit: every list but the replaced phone ones exactly as seeded (ids too: ru-RU's upper-case ones, vi's phone and tablets, en-US's and ru-RU's tablets, feature graphic, icon), the 5 replaced ones our 7 in order" \
    "$(python3 -I "$PI/live.py" "$PU/stub/img-before.$PI1_GEN.json" "$PU/stub/img-live.json" "$(pi_want de-DE "$PIS")" "$(pi_want en-US "$PIS")" "$(pi_want fa-IR "$PIS")" "$(pi_want fr-FR "$PIS")" "$(pi_want ja-JP "$PIS")")" \
    "38 5 0"
PI_DIGEST=$(for c in $S33; do cat=$(tr ' ' '\n' <<<"$PL_CAT" | grep ":$c\$" | cut -d: -f1); i=0; for h in $(pi_ours "$PIS" "$cat"); do i=$((i + 1)); printf '%s %d %s\n' "$c" "$i" "$h"; done; done | sha256sum | cut -c1-64)
ok_eq PI6 "the summary: per language replaced (with what Play had) or already ours; vi untouched; the en-US line (N2); the digest (N3, recomputed here); to replace; not a catalogue: sheet" \
    "$(inout pi1 'play-upload: de-DE (de_DE): replaced: Play had our 7 in another order; now our 7') $(inout pi1 'play-upload: en-US (en): replaced: Play had 8 others; now our 7') $(inout pi1 'play-upload: fa-IR (fa_IR): replaced: Play had 7, some without a sha256 in hex (they cannot be ours); now our 7') $(inout pi1 'play-upload: fr-FR (fr_FR): replaced: Play had 3 others; now our 7') $(inout pi1 'play-upload: ja-JP (ja_JP): replaced: Play had none of its own; now our 7') $(inout pi1 'play-upload: ru-RU (ru_RU): already our 7, untouched') $(inout pi1 'play-upload: listed in Play, not in SHOTS, untouched (1): vi') $(inout pi1 "play-upload: en-US is replaced (Play had 8, uploaded in Play Console): every listed language without phone screenshots of its own shows en-US's") $(inout pi1 "play-upload: digest of every code, position and sha256 of SHOTS: $PI_DIGEST") $(inout pi1 'play-upload: to replace (5): de-DE en-US fa-IR fr-FR ja-JP') $(inout pi1 'play-upload: not a catalogue, not read: sheet') $(grep -c 'already our 7, untouched$' "$T/io/pi1.out")" \
    "1 1 1 1 1 1 1 1 1 1 1 28"
ok_eq PI6 "the order: validate, the summary, the review line, confirmation, the commit's OK" \
    "$(sed -n -e 's/^play-upload: edit validated by Google$/validated/p' -e 's/^play-upload: to replace (5): .*/summary/p' -e 's/^play-upload: review: committed without changesNotSentForReview: .*/review/p' -e 's/^play-upload: confirmed by --confirm 5$/confirmed/p' -e 's/^play-upload: OK: the phone screenshots of 5 languages committed (edit selftestEdit-01): de-DE en-US fa-IR fr-FR ja-JP$/OK/p' "$T/io/pi1.out" | tr '\n' ' ')" \
    "validated summary review confirmed OK "
TEES=$(ls "$PU"/stdin.* 2>/dev/null | wc -l)
ok_eq PI-S "E2: the containers of the run: play 78, playimg 35, playup 0; standard input of each (the shim's copies) exactly the invented PEM; no secret in the output" \
    "$(runs_of play) $(runs_of playimg) $(runs_of playup) $((TEES - TEES0)) $(for f in "$PU"/stdin.*; do cmp -s -- "$f" "$PU/sa.pem" && echo same; done | grep -c same) $(cat -- "$T/io/pi1.out" "$T/io/pi1.err" | grep -caF -f "$PATS")" \
    "78 35 0 113 $TEES 0"
ok_eq PI-M "an upload's mounts: the private copy of that frame read-only, its request dir read-only, its reply dir" \
    "$(mounts_of playimg | head -n 1 | sed -E "s#$T/tmp/platurum-play\.[A-Za-z0-9_]{8}/#P/#g")" "P/img/de_DE/1.png:/in/image.png:ro|P/c37/req:/req:ro|P/c37/out:/out:rw|"
ok_eq PI9t "the tablets and sheet/ never read: the run passed with a non-PNG en/tablet7 frame, no upload carries a tablet or sheet hash" \
    "$RC $(for f in "$PIS/en/tablet10/01-home.png" "$PIS/ru_RU/tablet7/01-home.png" "$PIS/en/tablet7/01-home.png" "$PIS/sheet/all.png"; do pu_q img-upload sha256 | tr '|' '\n' | grep -cx "$(sha256sum < "$f" | cut -c1-64)"; done | awk '{ n += $1 } END { print n + 0 }')" "0 0"

# ---------- PI5 (N7): the second run: nothing to change, before the count ----------
pu_mark; shim_mark
pi pi5 "$PIS" --confirm 32
PI5_WANT="insert listings"; for c in $S33; do PI5_WANT+=" img-list:$c:P"; done; PI5_WANT+=" delete"
ok_eq PI5 "a second run over what the first committed, --confirm 32: exit code, nothing to change (before the count), the edit deleted, the calls (no write)" \
    "$RC $(inout pi5 'play-upload: every language of SHOTS already shows our 7 phone screenshots in order: nothing to change') $(inout pi5 'play-upload: edit selftestEdit-01 deleted; nothing was published') $(pi_seq)" \
    "0 1 1 $PI5_WANT"

# ---------- PI7 (I3, E9, E10, N5): Play's answers that are not ours; the edit deleted, nothing validated or committed ----------
# S2: de-DE holds 3 others (replaced), ru-RU ours (untouched); --confirm 1
pi_case() {   # pi_case ID KNOBS [ARGS...]: one run over S2 with those knobs (ARGS default: --confirm 1)
    local id=$1 k=$2; shift 2
    [ $# -gt 0 ] || set -- --confirm 1
    pi_ctl "{'shots': '$PI/s2', 'listings': '$PLAY34'.split(), 'phone': {'de-DE': 'old:3', 'ru-RU': 'ours'}, $k}"; pu_mark
    pi "$id" "$PI/s2" "$@"
}
pi_tail() { pu_calls | awk '{ print $(NF-2), $(NF-1), $NF }'; }
pi_vc() { pu_calls | grep -oE 'validate|commit' | wc -l; }
PI_RB="play-upload: refused: edits.images.list de-DE (after): Play's phone screenshots of de-DE are not our 7 in order"
for v in swap:7 drop:6 extra:8 change:7; do
    pi_case "pi7${v%:*}" "'rb_lang': 'de-DE', 'rb': '${v%:*}'"
    ok_eq PI7 "the read-back of de-DE ${v%:*} (Play keeps ${v#*:}): exit code, the refusal, no validate or commit, the last calls, the stub's live images unchanged" \
        "$RC $(inerr "pi7${v%:*}" "$PI_RB (Play lists ${v#*:}; replaced in this edit); nothing is committed") $(pi_vc) $(pi_tail) $(pi_same)" \
        "1 1 0 img-list token delete same"
done
H3=$(sha256sum < "$PI/s2/de_DE/03-paid.png" | cut -c1-64)
pi_case pi7b "'echo_wrong': 3"
ok_eq PI7 "the third upload's echo carries another sha256: exit code, the refusal, 3 uploads, the last calls, live unchanged" \
    "$RC $(inerr pi7b "play-upload: refused: edits.images.upload de-DE 03: Play read another image (sha256 $(printf 'b%.0s' {1..64})), not 03-paid.png $H3") $(pu_calls | grep -o img-upload | wc -l) $(pi_tail) $(pi_same)" \
    "1 1 3 img-upload token delete same"
S2H=$(sha1sum < "$PI/s2/de_DE/02-invoice.png" | cut -c1-40)
pi_case pi7j "'echo_wrong_sha1': 2"
ok_eq PI7 "the second upload's echo carries another sha1: exit code, the refusal, the last calls, live unchanged" \
    "$RC $(inerr pi7j "play-upload: refused: edits.images.upload de-DE 02: Play read another image (sha1 $(printf 'b%.0s' {1..40})), not 02-invoice.png $S2H") $(pi_tail) $(pi_same)" \
    "1 1 img-upload token delete same"
pi_case pi7f "'error': {'call': 'img-list', 'nth': 3, 'status': 500, 'body': json.dumps({'error': {'code': 500, 'message': 'Internal error'}})}"
ok_eq PI7 "the read-back of de-DE answered 500: exit code, the refusal, no validate or commit, live unchanged" \
    "$RC $(inerr pi7f 'play-upload: refused: edits.images.list de-DE (after): Google answered HTTP 500: Internal error') $(pi_vc) $(pi_tail) $(pi_same)" \
    "1 1 0 img-list token delete same"
pi_case pi7g "'img_form': {'de-DE': 'notlist'}"
ok_eq PI7 "L0 of de-DE whose images is not a list: exit code, the refusal, the calls (no write)" \
    "$RC $(inerr pi7g 'play-upload: refused: edits.images.list de-DE: the reply holds no list of images; nothing is committed') $(pi_seq)" \
    "1 1 insert listings img-list:de-DE:P delete"
pi_case pi7g2 "'img_form': {'de-DE': 'noid'}"
ok_eq PI7 "L0 of de-DE with an image without an id: exit code, the refusal, the calls (no write)" \
    "$RC $(inerr pi7g2 'play-upload: refused: edits.images.list de-DE: an image without an id; nothing is committed') $(pi_seq)" \
    "1 1 insert listings img-list:de-DE:P delete"
pi_case pi7h "'under': 'ru-RU'"
ok_eq PI7 "E9: ru-RU (already ours, untouched) changed in Play during the run: exit code, the refusal at its read-back, no validate or commit, live unchanged" \
    "$RC $(inerr pi7h "play-upload: refused: edits.images.list ru-RU (after): Play's phone screenshots of ru-RU are not our 7 in order (Play lists 7; untouched in this edit); nothing is committed") $(pi_vc) $(pi_tail) $(pi_same)" \
    "1 1 0 img-list token delete same"
pi_case pi7k "'deleted_form': 'missing'" --dry-run
ok_eq PI7 "N5: a deleteall answer without its deleted list is not refused (dry run): exit code, the line, validate reached" \
    "$RC $(inout pi7k 'play-upload: de-DE: phone screenshots deleted in the edit') $(pi_tail)" "0 1 validate token delete"
pi_ctl "{'shots': '$PI/se', 'listings': '$PLAY34'.split(), 'phone': {'en-US': 'old:2'}, 'other': {'en-US': ['sevenInchScreenshots', 'tenInchScreenshots']}, 'tablet_change': True}"
pu_mark
pi pi7i "$PI/se" --confirm 1
ok_eq PI7 "E10: en-US's 7-inch screenshots change while its phone ones are replaced: exit code, the refusal, the calls, live unchanged" \
    "$RC $(inerr pi7i 'play-upload: refused: edits.images.list en-US: its 7-inch or 10-inch screenshots changed while its phone screenshots were replaced; nothing is committed') $(pi_seq) $(pi_same)" \
    "1 1 insert listings img-list:en-US:P img-list:en-US:7 img-list:en-US:10 img-deleteall:en-US:P img-upload:en-US:P img-upload:en-US:P img-upload:en-US:P img-upload:en-US:P img-upload:en-US:P img-upload:en-US:P img-upload:en-US:P img-list:en-US:7 img-list:en-US:10 delete same"
# round 1 (review A F4, review B B5): en-US's tablets are compared as (id, sha256), never by count or url alone
PI_SE7="insert listings img-list:en-US:P img-list:en-US:7 img-list:en-US:10 img-deleteall:en-US:P"
for i in 1 2 3 4 5 6 7; do PI_SE7+=" img-upload:en-US:P"; done
PI_SE7+=" img-list:en-US:7 img-list:en-US:10"
pi_ctl "{'shots': '$PI/se', 'listings': '$PLAY34'.split(), 'phone': {'en-US': 'old:2'}, 'other': {'en-US': ['sevenInchScreenshots', 'tenInchScreenshots']}, 'tablet_change': 'inplace'}"
pu_mark
pi pi7l "$PI/se" --confirm 1
ok_eq PI7 "F4: en-US's first 7-inch screenshot changed in place (the same id, url and count, another sha256) while its phone ones are replaced: exit code, the refusal, the calls, live unchanged" \
    "$RC $(inerr pi7l 'play-upload: refused: edits.images.list en-US: its 7-inch or 10-inch screenshots changed while its phone screenshots were replaced; nothing is committed') $(pi_seq) $(pi_same)" \
    "1 1 $PI_SE7 delete same"
pi_ctl "{'shots': '$PI/se', 'listings': '$PLAY34'.split(), 'phone': {'en-US': 'old:2'}, 'other': {'en-US': ['sevenInchScreenshots', 'tenInchScreenshots']}, 'url_per_read': True, 'upper': True}"
pu_mark
pi pi7m "$PI/se" --confirm 1
ok_eq PI7 "B5: every list answered with a preview url of that read's own and the hashes in upper-case hex, every upload's echo in upper-case hex: exit code, the calls (committed), the stub's live images (en-US's phone ones our 7, its tablets as seeded)" \
    "$RC $(pi_seq) $(python3 -I "$PI/live.py" "$PU/stub/img-before.$PI_GEN.json" "$PU/stub/img-live.json" "$(pi_want en-US "$PI/se")")" \
    "0 $PI_SE7 img-list:en-US:P validate commit 2 1 0"

# ---------- PI8 (D5, D6): the confirmation, the dry run, the question ----------
pi_ctl "{'shots': '$PI/s2', 'listings': '$PLAY34'.split(), 'phone': {'de-DE': 'old:3', 'ru-RU': 'ours'}}"
pu_mark; shim_mark
pi pi8a "$PI/s2"
ok_eq PI8 "no terminal, no --confirm, no --dry-run: exit code, the refusal, nothing sent (stub requests, containers)" \
    "$RC $(inerr pi8a 'play-upload: refused: no terminal for the question [y/N]; to commit without it give CONFIRM=<the number of languages to replace> (make) or --confirm <that number>; DRY_RUN=1 (--dry-run) commits nothing') $(pu_since | wc -l) $(pi_nets)" \
    "1 1 0 0"
pu_mark
pi pi8b "$PI/s2" --confirm 2
ok_eq PI8 "--confirm 2 where 1 is to be replaced: exit code, the refusal, the calls (no write)" \
    "$RC $(inerr pi8b 'play-upload: refused: --confirm 2 is not the number of languages to replace, 1') $(pi_seq)" \
    "1 1 insert listings img-list:de-DE:P img-list:ru-RU:P delete"
pu_mark
pi pi8c "$PI/s2" --dry-run
ok_eq PI8 "the dry run: exit code, the DRY RUN lines, everything up to validate, no commit, the edit deleted, live unchanged" \
    "$RC $(inout pi8c "play-upload: DRY RUN: everything up to Google's validate, then the edit is deleted; nothing is committed") $(inout pi8c 'play-upload: DRY RUN: not committed') $(pi_seq) $(pi_same)" \
    "0 1 1 insert listings img-list:de-DE:P img-list:ru-RU:P img-deleteall:de-DE:P img-upload:de-DE:P img-upload:de-DE:P img-upload:de-DE:P img-upload:de-DE:P img-upload:de-DE:P img-upload:de-DE:P img-upload:de-DE:P img-list:de-DE:P img-list:ru-RU:P validate delete same"
pu_mark
pi_tty pi8d "$PI/s2" "[y/N] =$PU/ans-n" --
ok_eq PI8 "answer n at the question: exit code, the question, not committed, the edit deleted after validate, live unchanged" \
    "$RC $(pu_ts pi8d | grep -c '^Commit: replace the phone screenshots of 1 languages of app.platurum.wallet? \[y/N\] ') $(pu_ts pi8d | grep -c 'play-upload: not committed$') $(pi_tail) $(pi_same)" \
    "1 1 1 validate token delete same"
printf 'y\n' > "$PI/ans-y"
pu_mark
pi_tty pi8e "$PI/s2" "[y/N] =$PI/ans-y" --
ok_eq PI8 "answer y at the question: exit code, committed, de-DE's live phone screenshots ours" \
    "$RC $(pi_tail) $(python3 -I -c 'import json, sys; print(",".join(x["sha256"] for x in json.load(open(sys.argv[1]))["de-DE phoneScreenshots"]))' "$PU/stub/img-live.json")" \
    "0 validate token commit $(pi_ours "$PI/s2" de_DE | tr ' ' ',')"
# round 1 (review A F1): only y/yes commits — Enter and EOF at the question (PL9j's answers) do not
for a in enter eof; do
    pi_ctl "{'shots': '$PI/s2', 'listings': '$PLAY34'.split(), 'phone': {'de-DE': 'old:3', 'ru-RU': 'ours'}}"; pu_mark
    pi_tty "pi8f$a" "$PI/s2" "[y/N] =$PU/ans-$a" --
    ok_eq PI8f "the answer $a at the question: exit code, the question, not committed, the edit deleted after validate, no commit, live unchanged" \
        "$RC $(pu_ts "pi8f$a" | grep -c '^Commit: replace the phone screenshots of 1 languages of app.platurum.wallet? \[y/N\] ') $(pu_ts "pi8f$a" | grep -c 'play-upload: not committed$') $(pi_tail) $(pu_calls | grep -c commit) $(pi_same)" \
        "1 1 1 validate token delete 0 same"
done
# round 1 (review A F2): --confirm SMALLER than the languages to replace (PI8b gives a larger one)
pi_ctl "{'shots': '$PI/s2', 'listings': '$PLAY34'.split(), 'phone': {'de-DE': 'old:3', 'ru-RU': 'old:3'}}"; pu_mark
pi pi8g "$PI/s2" --confirm 1
ok_eq PI8g "--confirm 1 where 2 are to be replaced: exit code, the refusal, the calls (no write), live unchanged" \
    "$RC $(inerr pi8g 'play-upload: refused: --confirm 1 is not the number of languages to replace, 2') $(pi_seq) $(pi_same)" \
    "1 1 insert listings img-list:de-DE:P img-list:ru-RU:P delete same"

# ---------- PI9 (acceptance 4): files refused before anything is sent; PI9b (E11): the boundaries accepted ----------
pi_ref() {   # pi_ref CELL WHAT DIR MESSAGE: one refused run over SHOTS=DIR, nothing sent
    local cell=$1 what=$2 dir=$3 msg=$4
    pu_mark; shim_mark
    pi "pi9-$cell" "$dir" --confirm 1
    ok_eq PI9 "$what: exit code, the refusal, nothing sent (stub requests, containers)" \
        "$RC $(inerr "pi9-$cell" "$msg") $(pu_since | wc -l) $(pi_nets)" "1 1 0 0"
}
pi_bad() { rm -rf -- "$PI/b/$1"; mkdir -p "$PI/b/$1"; cp -r -- "$PI/s1/de_DE" "$PI/b/$1/"; PB="$PI/b/$1"; }
pi_bad notpng; printf 'hello\n' > "$PB/de_DE/01-home.png"
pi_ref notpng "a frame that is not a PNG" "$PB" "play-upload: refused: SHOTS: $PB/de_DE/01-home.png: not a PNG (no PNG signature)"
pi_bad crc; python3 -I "$PI/mkpng.py" one "$PB/de_DE/02-invoice.png" '{"w": 360, "h": 640, "badcrc": true}'
pi_ref crc "a PNG with a bad CRC" "$PB" "play-upload: refused: SHOTS: $PB/de_DE/02-invoice.png: not a PNG (chunk IDAT: bad CRC)"
pi_bad after; python3 -I "$PI/mkpng.py" one "$PB/de_DE/02-invoice.png" '{"w": 360, "h": 640, "after": "x"}'
pi_ref after "bytes after IEND" "$PB" "play-upload: refused: SHOTS: $PB/de_DE/02-invoice.png: not a PNG (bytes after IEND)"
pi_bad rgba; python3 -I "$PI/mkpng.py" one "$PB/de_DE/03-paid.png" '{"w": 360, "h": 640, "ctype": 6}'
pi_ref rgba "an RGBA frame" "$PB" "play-upload: refused: SHOTS: $PB/de_DE/03-paid.png: not a 24-bit RGB PNG (bit depth 8, colour type 6; Google takes \"24-bit PNG (no alpha)\")"
pi_bad d16; python3 -I "$PI/mkpng.py" one "$PB/de_DE/03-paid.png" '{"w": 360, "h": 640, "depth": 16}'
pi_ref d16 "a 48-bit frame" "$PB" "play-upload: refused: SHOTS: $PB/de_DE/03-paid.png: not a 24-bit RGB PNG (bit depth 16, colour type 2; Google takes \"24-bit PNG (no alpha)\")"
pi_bad trns; python3 -I "$PI/mkpng.py" one "$PB/de_DE/04-receive.png" '{"w": 360, "h": 640, "trns": true}'
pi_ref trns "an RGB frame with a tRNS chunk" "$PB" "play-upload: refused: SHOTS: $PB/de_DE/04-receive.png: a tRNS chunk (transparency; Google takes \"24-bit PNG (no alpha)\")"
pi_bad w319; python3 -I "$PI/mkpng.py" one "$PB/de_DE/05-history.png" '{"w": 319, "h": 640}'
pi_ref w319 "a side of 319 px" "$PB" "play-upload: refused: SHOTS: $PB/de_DE/05-history.png: 319x640 px: each side must be 320 to 3840 px"
pi_bad h3841; python3 -I "$PI/mkpng.py" one "$PB/de_DE/05-history.png" '{"w": 1700, "h": 3841}'
pi_ref h3841 "a side of 3841 px" "$PB" "play-upload: refused: SHOTS: $PB/de_DE/05-history.png: 1700x3841 px: each side must be 320 to 3840 px"
pi_bad ratio; python3 -I "$PI/mkpng.py" one "$PB/de_DE/06-explain.png" '{"w": 320, "h": 737}'
pi_ref ratio "E11: 320x737, the tightest ratio above 2.3" "$PB" "play-upload: refused: SHOTS: $PB/de_DE/06-explain.png: 320x737 px: the long side is more than 2.3 times the short one"
pi_bad big; python3 -I "$PI/mkpng.py" one "$PB/de_DE/07-channels.png" '{"w": 360, "h": 640, "pad_to": 8000001}'
pi_ref big "a frame of 8 000 001 bytes" "$PB" "play-upload: refused: SHOTS: $PB/de_DE/07-channels.png is larger than 8000000 bytes (Google: up to 8 MB)"
pi_bad six; rm -f -- "$PB/de_DE/07-channels.png"
pi_ref six "6 frames" "$PB" "play-upload: refused: SHOTS: de_DE holds 6 phone frames numbered 01 02 03 04 05 06; exactly 7 expected, 01 to 07 once each"
pi_bad eight; cp -- "$PB/de_DE/03-paid.png" "$PB/de_DE/03-other.png"
pi_ref eight "8 frames, 03 twice" "$PB" "play-upload: refused: SHOTS: de_DE holds 8 phone frames numbered 01 02 03 03 04 05 06 07; exactly 7 expected, 01 to 07 once each"
pi_bad stray; printf 'x\n' > "$PB/de_DE/notes.txt"
pi_ref stray "a stray file" "$PB" "play-upload: refused: SHOTS: de_DE/notes.txt is neither a phone frame (a file 0[1-7]-<scene>.png) nor tablet7/ or tablet10/"
pi_bad link; mv -- "$PB/de_DE/05-history.png" "$PB/h.png"; ln -s -- "$PB/h.png" "$PB/de_DE/05-history.png"
pi_ref link "a frame that is a symbolic link (refused at the listing, by its lstat, before any frame is opened)" "$PB" "play-upload: refused: SHOTS: de_DE/05-history.png is neither a phone frame (a file 0[1-7]-<scene>.png) nor tablet7/ or tablet10/"
pi_bad fifo; rm -f -- "$PB/de_DE/06-explain.png"; mkfifo "$PB/de_DE/06-explain.png"
pi_ref fifo "a frame that is a FIFO (refused at the listing, by its lstat, before any frame is opened: the run does not hang on it; N4's guard in frame() is not reached here)" "$PB" "play-upload: refused: SHOTS: de_DE/06-explain.png is neither a phone frame (a file 0[1-7]-<scene>.png) nor tablet7/ or tablet10/"
pi_bad subdir; mkdir "$PB/de_DE/tablet5"
pi_ref subdir "another subdirectory" "$PB" "play-upload: refused: SHOTS: de_DE/tablet5 is neither a phone frame (a file 0[1-7]-<scene>.png) nor tablet7/ or tablet10/"
pi_bad dup; cp -- "$PB/de_DE/01-home.png" "$PB/de_DE/02-invoice.png"
pi_ref dup "two equal frames in a language" "$PB" "play-upload: refused: SHOTS: de_DE holds two equal frames"
pi_bad names; cp -r -- "$PI/s2/ru_RU" "$PB/"; mv -- "$PB/ru_RU/07-channels.png" "$PB/ru_RU/07-other.png"
pi_ref names "names that differ between catalogues" "$PB" "play-upload: refused: SHOTS: the frames of ru_RU are not named as those of de_DE (01-home.png 02-invoice.png 03-paid.png 04-receive.png 05-history.png 06-explain.png 07-channels.png)"
pi_bad kk; cp -r -- "$PB/de_DE" "$PB/kk_KZ"
pi_ref kk "a catalogue without a row in the table" "$PB" "play-upload: refused: SHOTS: kk_KZ has no row in the table of Play languages (play-upload.py PLAY_LANG)"
pi_bad eo; cp -r -- "$PB/de_DE" "$PB/eo_UY"
pi_ref eo "eo_UY (Play offers no such language)" "$PB" "play-upload: refused: SHOTS: eo_UY: Play offers no such language"
pi_bad catlink; mv -- "$PB/de_DE" "$PB/x"; ln -s -- "$PB/x" "$PB/de_DE"
pi_ref catlink "a catalogue that is a symbolic link" "$PB" "play-upload: refused: SHOTS: de_DE must be a directory (not a link or a file)"
rm -rf -- "$PI/b/none"; mkdir -p "$PI/b/none/sheet"
pi_ref none "a SHOTS without catalogues (sheet/ only)" "$PI/b/none" "play-upload: refused: SHOTS $PI/b/none holds no catalogue directory (en, ru_RU, ...)"
pi_ref absent "a SHOTS that does not exist" "$PI/b/absent" "play-upload: refused: SHOTS $PI/b/absent is not a directory"
# two catalogues of one Play code: a copy of the script whose table maps pt_PT to pt-BR (PL9k's injection)
mkdir -p "$PI/inj"; cp -- "$SELF_DIR/play-upload.py" "$PI/inj/"; python3 -I "$PL/inj.py" "$PI/inj/play-upload.py"
printf '%s\n' "exec python3 -I -B $(printf '%q' "$PI/inj/play-upload.py") \"\$@\"" > "$PI/inj/launch.sh"
python3 -I "$PI/mkpng.py" shots "$PI/b/two" "$SCENES" pt_BR pt_PT
pu_mark; shim_mark
RK_SCRIPT="$PI/inj/launch.sh"; rk pi9-two --images "$PI/b/two" "${PIK[@]}" --confirm 1
ok_eq PI9 "two catalogues of one Play code (a copy of the script with such a table): exit code, the refusal, nothing sent" \
    "$RC $(inerr pi9-two 'play-upload: refused: SHOTS: pt_BR and pt_PT map to one Play code pt-BR (play-upload.py PLAY_LANG)') $(pu_since | wc -l) $(pi_nets)" "1 1 0 0"
# E11: the boundaries accepted — one dry run over a de_DE of boundary frames; the stub's upload hashes are the files'
mkdir -p "$PI/bd/de_DE"
python3 -I "$PI/mkpng.py" one "$PI/bd/de_DE/01-home.png" '{"w": 320, "h": 736}'
python3 -I "$PI/mkpng.py" one "$PI/bd/de_DE/02-invoice.png" '{"w": 736, "h": 320}'
python3 -I "$PI/mkpng.py" one "$PI/bd/de_DE/03-paid.png" '{"w": 3840, "h": 1670}'
python3 -I "$PI/mkpng.py" one "$PI/bd/de_DE/04-receive.png" '{"w": 1670, "h": 3840}'
python3 -I "$PI/mkpng.py" one "$PI/bd/de_DE/05-history.png" '{"w": 320, "h": 320}'
python3 -I "$PI/mkpng.py" one "$PI/bd/de_DE/06-explain.png" '{"w": 3840, "h": 3840}'
python3 -I "$PI/mkpng.py" one "$PI/bd/de_DE/07-channels.png" '{"w": 360, "h": 640, "pad_to": 8000000}'
pi_ctl "{'shots': '$PI/bd', 'listings': ['en-US', 'de-DE']}"
pu_mark
pi pi9b "$PI/bd" --dry-run
ok_eq PI9b "E11: 320x736, 736x320, 3840x1670, 1670x3840, 320x320, 3840x3840 and 8 000 000 bytes accepted (dry run): exit code, the size of the last file, the uploads' sha256 = sha256sum of the files" \
    "$RC $(stat -c %s -- "$PI/bd/de_DE/07-channels.png") $(pu_since | python3 -I "$PI/uploads.py" "$(pi_want de-DE "$PI/bd")")" "0 8000000 de-DE ours"

# ---------- PI10 (D3): a SHOTS language Play has no listing for ----------
pi_ctl "{'shots': '$PI/s2', 'listings': ['en-US', 'ru-RU'], 'phone': {'ru-RU': 'ours'}}"
pu_mark
pi pi10 "$PI/s2" --confirm 1
ok_eq PI10 "de-DE in SHOTS, not listed in Play: exit code, the refusal, the calls (nothing written), live unchanged" \
    "$RC $(inerr pi10 'play-upload: refused: SHOTS holds languages Play has no store listing for: de-DE (de_DE); nothing is sent (their listings first: make play-listings)') $(pi_seq) $(pi_same)" \
    "1 1 insert listings delete same"

# ---------- PI11 (D7): --not-sent-for-review ----------
pi_ctl "{'shots': '$PI/s2', 'listings': '$PLAY34'.split(), 'phone': {'de-DE': 'old:3', 'ru-RU': 'ours'}}"
pu_mark
pi pi11 "$PI/s2" --confirm 1 --not-sent-for-review
ok_eq PI11 "--not-sent-for-review: exit code, the commit's query, the review line" \
    "$RC $(pu_q commit query) $(inout pi11 'play-upload: review: changesNotSentForReview=true: the screenshots are not sent for review; send them in Play Console -> Publishing overview')" \
    "0 changesNotSentForReview=true 1"

# ---------- PI12 (N1): Google's errors at an upload, a deleteall, validate, the commit ----------
PI_HINT='play-upload: the service account may lack Play'"'"'s store-listing permission: Play Console -> Users and permissions -> the account -> Platurum -> "Manage store presence" (README "The release command", Google Play by API: the store listings)'
pi_case pi12a "'error': {'call': 'img-upload', 'nth': 1, 'status': 403, 'body': json.dumps({'error': {'code': 403, 'message': 'The caller does not have permission'}})}"
ok_eq PI12 "the first upload answered 403: exit code, Google's text, the permission hint, one upload, the edit deleted, live unchanged" \
    "$RC $(inerr pi12a 'play-upload: refused: edits.images.upload de-DE 01: Google answered HTTP 403: The caller does not have permission') $(inerr pi12a "$PI_HINT") $(pu_calls | grep -o img-upload | wc -l) $(pi_tail) $(pi_same)" \
    "1 1 1 1 img-upload token delete same"
pi_case pi12b "'error': {'call': 'img-deleteall', 'status': 403, 'body': json.dumps({'error': {'code': 403, 'message': 'The caller does not have permission'}})}"
ok_eq PI12 "the deleteall answered 403: exit code, Google's text, the permission hint, no upload, the edit deleted" \
    "$RC $(inerr pi12b 'play-upload: refused: edits.images.deleteall de-DE: Google answered HTTP 403: The caller does not have permission') $(inerr pi12b "$PI_HINT") $(pu_calls | grep -o img-upload | wc -l) $(pi_tail)" \
    "1 1 1 0 img-deleteall token delete"
pi_case pi12c "'error': {'call': 'validate', 'status': 400, 'body': json.dumps({'error': {'code': 400, 'message': 'Validation failed'}})}"
ok_eq PI12 "validate answered 400: exit code, Google's text, no commit, the edit deleted, live unchanged" \
    "$RC $(inerr pi12c 'play-upload: refused: edits.validate: Google answered HTTP 400: Validation failed') $(pu_calls | grep -c commit) $(pi_tail) $(pi_same)" \
    "1 1 0 validate token delete same"
pi_case pi12d "'error': {'call': 'commit', 'status': 503, 'body': json.dumps({'error': {'code': 503, 'message': 'The service is currently unavailable.'}})}"
ok_eq PI12 "the commit answered 503: exit code, the refusal, the outcome unknown in images words, no \"nothing was published\", no traceback, no DELETE after the commit" \
    "$RC $(inerr pi12d 'play-upload: refused: edits.commit: Google answered HTTP 503: The service is currently unavailable.') $(inout pi12d 'play-upload: the commit of edit selftestEdit-01 was started and its outcome is unknown: look at the phone screenshots in Play Console; a new run replaces only the languages whose screenshots still differ (an edit that was not committed expires at 2026-12-03 00:00:00 UTC)') $(cat -- "$T/io/pi12d.out" "$T/io/pi12d.err" | grep -c 'nothing was published') $(cat -- "$T/io/pi12d.out" "$T/io/pi12d.err" | grep -c Traceback) $(pi_tail)" \
    "1 1 1 0 0 validate token commit"

# ---------- PI13 (E7): option combinations refused before anything is sent ----------
pi_opt() {   # pi_opt WHAT ID MESSAGE ARGS...: one refused run of the script with ARGS as given
    local what=$1 id=$2 msg=$3; shift 3
    pu_mark; shim_mark
    pu "$id" "$@"
    ok_eq PI13 "$what: exit code, the refusal, nothing sent (stub requests, containers)" \
        "$RC $(inerr "$id" "$msg") $(pu_since | wc -l) $(pi_nets)" "1 1 0 0"
}
pi_opt "--dry-run with a TAG (the notes mode)" pi13a "play-upload: refused: --dry-run is read with --images only" v1.0.2 --out-root "$PU/r/ok" "${PIK[@]}" --dry-run
pi_opt "--dry-run with --listings" pi13b "play-upload: refused: --dry-run is read with --images only" --listings "${PIK[@]}" --dry-run
pi_opt "--images with --listings" pi13c "play-upload: refused: --images and --listings are two runs: give one of them" --images "$PI/s2" --listings "${PIK[@]}" --confirm 1
pi_opt "--images with a TAG" pi13d "play-upload: refused: --images takes no TAG: it sends the phone screenshots of SHOTS, not a release" --images "$PI/s2" v1.0.2 "${PIK[@]}" --confirm 1
pi_opt "--images with --out-root" pi13e "play-upload: refused: --out-root is not read with --images" --images "$PI/s2" --out-root "$PU/r/ok" "${PIK[@]}" --confirm 1
pi_opt "--images with an empty value" pi13f "play-upload: refused: --images needs a value" --images "" "${PIK[@]}" --confirm 1
pi_opt "--images with a relative path" pi13g "play-upload: refused: --images must be an absolute path: i/s2" --images i/s2 "${PIK[@]}" --confirm 1
pi_opt "--dry-run with --confirm" pi13h "play-upload: refused: --dry-run commits nothing: --confirm is not read with it" --images "$PI/s2" "${PIK[@]}" --dry-run --confirm 1
pi_opt "--images with --confirm abc" pi13i "play-upload: refused: --confirm must be the number of languages to replace (digits): abc" --images "$PI/s2" "${PIK[@]}" --confirm abc
pi_opt "a rehearsal with the default key directory" pi13j "play-upload: refused: a rehearsal (--stub) needs a --key-dir other than the default one" --images "$PI/s2" "${STUBARGS[@]}" --confirm 1

# ---------- PI4 (I1, I2): every stub request of every images run against the allow-list of its edit ----------
PIALL=$(python3 -I - "$PU/stub/log.jsonl" "$PI/ranges" "$PL_CAT" <<'EOF'
import hashlib, json, os, re, sys
log = open(sys.argv[1]).read().splitlines()
CAT = {k: v for k, v in (x.split(':') for x in sys.argv[3].split())}
A = '/androidpublisher/v3/applications/app.platurum.wallet/edits'
def ours(d):
    out = {}
    for cat in os.listdir(d):
        if cat in CAT and os.path.isdir(os.path.join(d, cat)):
            fs = sorted((f for f in os.listdir(os.path.join(d, cat)) if re.match(r'^0[1-7]-.*\.png$', f)
                         and os.path.isfile(os.path.join(d, cat, f))), key=lambda f: f[:2])
            out[CAT[cat]] = [hashlib.sha256(open(os.path.join(d, cat, f), 'rb').read()).hexdigest() for f in fs]
    return out
bad = writes = n = 0
for line in open(sys.argv[2]):
    a, b, d = line.split(' ', 2)
    want = ours(d.strip()) if int(b) > int(a) and os.path.isdir(d.strip()) else {}
    served = {}
    for r in map(json.loads, log[int(a):int(b)]):
        n += 1
        c = r['call']
        if c == 'insert':
            served = {}
            ok = r['method'] == 'POST' and r['path'] == A
        elif c == 'listings':
            ok = r['method'] == 'GET'
        elif c in ('token', 'validate', 'commit'):
            ok = r['method'] == 'POST'
        elif c == 'delete':
            ok = r['method'] == 'DELETE' and r['path'] == A + '/selftestEdit-01'
        elif c == 'img-list':
            if r['type'] == 'phoneScreenshots' and r['lang'] in want:
                served.setdefault(r['lang'], [str(h).lower() for h in r['served']])
                ok = True
            else:   # only en-US's tablets, only when en-US is written
                ok = r['type'] in ('sevenInchScreenshots', 'tenInchScreenshots') and r['lang'] == 'en-US' \
                    and served.get('en-US') not in (None, want.get('en-US'))
        elif c in ('img-deleteall', 'img-upload'):
            writes += 1
            ok = r['type'] == 'phoneScreenshots' and r['lang'] in want and r['lang'] in served \
                and served[r['lang']] != want[r['lang']] and (c == 'img-upload' or served[r['lang']] != []) \
                and (c == 'img-deleteall' or (r['method'] == 'POST' and r['query'] == 'uploadType=media'))
        else:
            ok = False
        bad += not ok
print(bad, writes, n)
EOF
)
ok_eq PI4 "I1, I2: every request of the images runs (count printed: ${PIALL##* }) on the allow-list of its edit (phone screenshots only, SHOTS languages only, a write only to a language Play did not already show as ours, en-US's tablets read only when en-US is written): outside it; the writes counted" \
    "${PIALL% *}" "0 200"

# ---------- PI15 (E3): real mode with its own stateful fake docker; the exact URLs; curl's options replayed ----------
mkdir -p "$PU/fake17"
cat > "$PU/fake17/docker" <<'EOF'
#!/usr/bin/python3 -I
# a fake docker for the images mode's real mode: logs argv, keeps en-US's images in state.json, never runs anything
import hashlib, json, os, sys
D = os.environ['FAKE17']; a = sys.argv[1:]
with open(D + '/log', 'a') as f:   # the shim's format (the C5 parser reads it, real-mode variant)
    f.write('core=fake\x1f' + ''.join(x + '\x1f' for x in a) + '\n')
with open(D + '/log.json', 'a') as f:
    f.write(json.dumps(a) + '\n')
if a[:2] == ['context', 'inspect']:
    print(os.environ.get('DOCKER_HOST', '')); sys.exit(0)
if a[:2] == ['image', 'inspect']:
    print('sha256:' + 'e' * 64); sys.exit(0)
if a[:1] != ['run']:
    sys.exit(3)
sys.stdin.buffer.read()   # the PEM: read and dropped, never kept
m = {}
for i, x in enumerate(a):
    if x == '-v':
        src, dst = a[i + 1].split(':')[:2]
        m[dst] = src
img = a.index('sha256:' + 'e' * 64)
proto, token, method, url, kind = a[img + 6:img + 11]
st = json.load(open(D + '/state.json'))
API = 'https://androidpublisher.googleapis.com/androidpublisher/v3/applications/app.platurum.wallet/edits'
L = API + '/realEdit-01/listings/en-US/'
UP = 'https://androidpublisher.googleapis.com/upload/androidpublisher/v3/applications/app.platurum.wallet/edits/realEdit-01/listings/en-US/phoneScreenshots?uploadType=media'
if method == 'POST' and url == API:
    out = {'id': 'realEdit-01', 'expiryTimeSeconds': '1796256000'}
elif method == 'GET' and url == API + '/realEdit-01/listings':
    out = {'listings': [{'language': 'en-US'}, {'language': 'de-DE'}]}
elif method == 'GET' and url.startswith(L):
    out = {'images': st.get(url[len(L):], [])}
elif method == 'DELETE' and url == L + 'phoneScreenshots':
    out = {'deleted': st.pop('phoneScreenshots', [])}
elif method == 'POST' and url == UP and kind == 'png':
    b = open(m['/in/image.png'], 'rb').read()
    x = {'id': 'R%d' % len(st.get('phoneScreenshots', [])), 'sha256': hashlib.sha256(b).hexdigest(), 'sha1': hashlib.sha1(b).hexdigest()}
    st.setdefault('phoneScreenshots', []).append(x)
    out = {'image': x}
else:
    out = {'id': 'realEdit-01'}
json.dump(st, open(D + '/state.json', 'w'))
open(m['/out'] + '/body', 'w').write(json.dumps(out))
open(m['/out'] + '/status', 'w').write('200\n')
open(m['/out'] + '/rc', 'w').write('0\n')
EOF
chmod 700 "$PU/fake17/docker"
printf '%s\n' '{"phoneScreenshots": [{"id": "R0", "sha256": "'"$(printf '0%.0s' {1..64})"'"}], "sevenInchScreenshots": [{"id": "T7", "sha256": "'"$(printf '7%.0s' {1..64})"'"}]}' > "$PU/fake17/state.json"
RK_ENV=("PATH=$PU/fake17:$T/bin:/usr/local/bin:/usr/bin:/bin" "DOCKER_HOST=unix://$PU/none.sock" "FAKE17=$PU/fake17")
RK_SCRIPT="$PU/launch.sh"; rk pi15 --images "$PI/se" --key-dir "$PU/keys" --confirm 1
PI15=$(python3 -I - "$PU/fake17/log.json" <<'EOF'
import json, re, sys
runs = [a for a in map(json.loads, open(sys.argv[1])) if a[:1] == ['run']]
print(len(runs), ' '.join(sorted({a[a.index('--network') + 1] for a in runs})))
for a in runs:
    img = [i for i, x in enumerate(a) if re.match(r'^sha256:[0-9a-f]{64}$', x)][0]
    proto, token, method, url, kind = a[img + 6:img + 11]
    print('%s %s %s %s %s' % (proto, token, method, url, kind))
EOF
)
E17="https https://oauth2.googleapis.com/token"; A17="https://androidpublisher.googleapis.com/androidpublisher/v3/applications/app.platurum.wallet/edits/realEdit-01"
U17="https://androidpublisher.googleapis.com/upload/androidpublisher/v3/applications/app.platurum.wallet/edits/realEdit-01/listings/en-US/phoneScreenshots?uploadType=media"
PI15_WANT="0 18 bridge|$E17 POST https://androidpublisher.googleapis.com/androidpublisher/v3/applications/app.platurum.wallet/edits json|$E17 GET $A17/listings none|$E17 GET $A17/listings/en-US/phoneScreenshots none|$E17 GET $A17/listings/en-US/sevenInchScreenshots none|$E17 GET $A17/listings/en-US/tenInchScreenshots none|$E17 DELETE $A17/listings/en-US/phoneScreenshots none|"
for i in 1 2 3 4 5 6 7; do PI15_WANT+="$E17 POST $U17 png|"; done
PI15_WANT+="$E17 GET $A17/listings/en-US/sevenInchScreenshots none|$E17 GET $A17/listings/en-US/tenInchScreenshots none|$E17 GET $A17/listings/en-US/phoneScreenshots none|$E17 POST $A17:validate none|$E17 POST $A17:commit none|"
ok_eq PI15 "real mode (fake docker of its own): exit code, 18 containers on the bridge, the exact URLs (Google's documented templates, the upload host), methods and body kinds" \
    "$RC $(tr '\n' '|' <<<"$PI15")" "$PI15_WANT"
# E3: each of PI15's runs replayed through PU15's recording curl and its analyzer ($PU/cv.py, KIND['png'] spelled by hand)
mkdir -p "$PU/cvi/req"; printf 'e30.e30' > "$PU/cvi/req/jwt-input"; printf '{}' > "$PU/cvi/req/body"
python3 -I "$PI/mkpng.py" one "$PU/cvi/image.png" '{"w": 360, "h": 640}'
python3 -I - "$PU/fake17/log.json" "$PU/cvi" <<'EOF'
import json, re, sys
runs = [a for a in map(json.loads, open(sys.argv[1])) if a[:1] == ['run']]
for i, a in enumerate(runs):
    img = [j for j, x in enumerate(a) if re.match(r'^sha256:[0-9a-f]{64}$', x)][0]
    with open('%s/argv.%d' % (sys.argv[2], i), 'wb') as f:
        f.write(b''.join(x.encode() + b'\0' for x in a[img + 1:]))
EOF
for f in "$PU"/cvi/argv.*; do
    i=${f##*.}; mkdir -p "$PU/cvi/o$i"
    mapfile -d '' -t CVA < "$f"
    binds "$PU/cv/bin:/fake:ro" "$PU/cvi/req:/req:ro" "$PU/cvi/o$i:/out:rw" "$PU/cvi/image.png:/in/image.png:ro"
    "$REAL_DOCKER" run --rm -i --pull never --network none --user "$UG" --read-only --tmpfs /tmp --workdir /tmp -e HOME=/tmp \
        -e PATH=/fake:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin --cap-drop ALL --security-opt no-new-privileges \
        --pids-limit 256 --ulimit core=0 --label platurum.selftest=pucurl "${BINDS[@]}" --entrypoint /bin/bash "$KEY_ID" "${CVA[@]}" \
        < "$PU/sa.pem" > /dev/null 2>&1
done
PI15_CV="POST json curls=2 token=same call=same|"
for i in 1 2 3 4; do PI15_CV+="GET none curls=2 token=same call=same|"; done
PI15_CV+="DELETE none curls=2 token=same call=same|"
for i in 1 2 3 4 5 6 7; do PI15_CV+="POST png curls=2 token=same call=same|"; done
for i in 1 2 3; do PI15_CV+="GET none curls=2 token=same call=same|"; done
PI15_CV+="POST none curls=2 token=same call=same|POST none curls=2 token=same call=same|"
ok_eq PI15 "E3: real mode, each of the 18 runs replayed with a recording curl: two curl calls, the token call's and the API call's options exactly the expected ones (png: --max-time 300, image/png, the copy; --proto =https; no -k, -L or any other)" \
    "$(python3 -I "$PU/cv.py" "$PU/cvi" | tr '\n' '|')" "$PI15_CV"

# ---------- MP-I (D1, D7, E8): the make target ----------
mk pimk1 -n play-images KEY_DIR="$PU/keys" SHOTS="$PI/s2"
mk pimk2 -n play-images KEY_DIR="$PU/keys" SHOTS="$PI/s2" NOT_SENT_FOR_REVIEW=1 DRY_RUN=1
ok_eq MP-I "make -n play-images: the recipe line (trailing spaces cut) without, and with NOT_SENT_FOR_REVIEW=1 DRY_RUN=1" \
    "$(grep '^python3 ' "$T/io/pimk1.out" | sed 's/ *$//')|$(grep '^python3 ' "$T/io/pimk2.out" | sed 's/ *$//')" \
    "python3 -I -B play-upload.py --images \"\$SHOTS\" --key-dir \"\$KEY_DIR\" \${CONFIRM:+--confirm \"\$CONFIRM\"}|python3 -I -B play-upload.py --images \"\$SHOTS\" --key-dir \"\$KEY_DIR\" \${CONFIRM:+--confirm \"\$CONFIRM\"} --not-sent-for-review --dry-run"
mk pimk3 play-images KEY_DIR="$PU/keys" SHOTS=i/s2
ok_eq MP-I "a relative SHOTS: make's exit code, the refusal, play-upload.py not started" \
    "$RC $(grep -cx 'play-images: give SHOTS=/absolute/dir (one directory per store-listing catalogue)' "$T/io/pimk3.err") $(grep -c 'play-upload.py' "$T/trace/pimk3.log")" "2 1 0"
RK_ENV=("SHOTS=$PI/s2")
mk pimk4 play-images KEY_DIR="$PU/keys"
ok_eq MP-I "SHOTS exported in the environment only: ignored (the same refusal), play-upload.py not started" \
    "$RC $(grep -cx 'play-images: give SHOTS=/absolute/dir (one directory per store-listing catalogue)' "$T/io/pimk4.err") $(grep -c 'play-upload.py' "$T/trace/pimk4.log")" "2 1 0"
mk pimk5 play-images KEY_DIR="$PU/keys" SHOTS="$PI/s2" DRY_RUN=2
ok_eq MP-I "DRY_RUN=2: make's exit code, the refusal, play-upload.py not started" \
    "$RC $(grep -c '^Makefile:[0-9]*: \*\*\* play-images: DRY_RUN= takes 1 or nothing\.' "$T/io/pimk5.err") $(grep -c 'play-upload.py' "$T/trace/pimk5.log")" "2 1 0"
RK_ENV=(DRY_RUN=1)
mk pimk6 play-images KEY_DIR="$PU/keys" SHOTS="$PI/s2" CONFIRM=1
ok_eq MP-I "E8: DRY_RUN=1 exported in the environment with CONFIRM=1 on the command line: make's exit code, the refusal, play-upload.py not started" \
    "$RC $(grep -c '^Makefile:[0-9]*: \*\*\* play-images: DRY_RUN= counts only on the make command line; unset it in the environment\.' "$T/io/pimk6.err") $(grep -c 'play-upload.py' "$T/trace/pimk6.log")" "2 1 0"
mk pimk7 play-listings KEY_DIR="$PU/keys" SHOTS="$PI/s2"
ok_eq MP-I "SHOTS= given to play-listings: make's exit code, the refusal, play-upload.py not started" \
    "$RC $(grep -cx 'play-listings: SHOTS= and DRY_RUN= are read by make play-images only; play-listings has no dry run' "$T/io/pimk7.err") $(grep -c 'play-upload.py' "$T/trace/pimk7.log")" "2 1 0"
mk pimk8 play-upload TAG=v1.0.2 KEY_DIR="$PU/keys" DRY_RUN=1
ok_eq MP-I "DRY_RUN=1 given to play-upload: make's exit code, the refusal, play-upload.py not started" \
    "$RC $(grep -cx 'play-upload: SHOTS= and DRY_RUN= are read by make play-images only; play-upload has no dry run' "$T/io/pimk8.err") $(grep -c 'play-upload.py' "$T/trace/pimk8.log")" "2 1 0"

# ---------- the end of the section: the reader's findings, the private dirs, the canary ----------
: > "$PU/reader-stop"; wait "$PU_READER" 2>/dev/null
"$REAL_DOCKER" rm -f "$PU_STUB" "$PU_BR" > /dev/null 2>&1; PU_STUB=""; PU_BR=""
HOLDS=$(awk '{ n++; for (i = 2; i <= NF; i++) { split($i, kv, "="); v[kv[1]] = kv[2] } if (v["curl"] < 1) nc++; h += v["hits"]; if (v["files"] < 1) nf++; th += v["tmphits"] }
    END { print n + 0, nc + 0, h + 0, nf + 0, th + 0 }' "$PU/holds.txt")
NREQ=$(wc -l < "$PU/stub/log.jsonl")
ok_eq PU5b "every request the stub received was held and read (count printed: $NREQ); none unreleased" \
    "$([ "$NREQ" -ge 50 ] && echo yes) $(cut -d' ' -f1 <<<"$HOLDS") $(ls "$PU"/stub/unreleased.* 2>/dev/null | wc -l)" "yes $NREQ 0"
# a held request where no curl was seen: the containers found, their processes, the docker ps tries, exit codes and
# stderr, the stub's record of that request (printed for the reader of the log, not asserted). BR-474: the final full
# run of 22de7d07e (no retry) had three, each a container's first request, with cids=0 (no labelled container listed)
awk '$2 == "curl=0"' "$PU/holds.txt" | while read -r n rest; do
    echo "selftest: PU5b: held request $n without a curl seen: $rest; the stub's record: $(sed -n "${n}p" "$PU/stub/log.jsonl" | cut -c1-300)"
done
# round 1 (review B, B1): the reader's own liveness apart from what it found, so a leak is never hidden in a cell
# already red for a request the reader could not sample
ok_eq PU5b "held requests where the reader saw no curl in a labelled container, after its docker ps tries" \
    "$(cut -d' ' -f2 <<<"$HOLDS")" "0"
ok_eq PU5b "held requests: hits of the token/JWT/key in a container's argv or environment, no file in the private dir, hits of the token/key/signatures in it" \
    "$(cut -d' ' -f3- <<<"$HOLDS")" "0 0 0"
PUV=$(python3 -I - "$PU/stub" "$PU/sa.pub" "$PU/v" <<'EOF'
import base64, glob, json, os, subprocess, sys
d, pub, v = sys.argv[1:4]
def dec(s): return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))
ok = bad = 0
shapes = set()
for f in sorted(glob.glob(d + '/jwt.*')):
    h, c, s = open(f).read().strip().split('.')
    base = os.path.join(v, os.path.basename(f))
    open(base + '.sig', 'wb').write(dec(s)); open(base + '.in', 'w').write(h + '.' + c)
    r = subprocess.run(['openssl', 'dgst', '-sha256', '-verify', pub, '-signature', base + '.sig', base + '.in'], capture_output=True)
    if r.returncode == 0: ok += 1
    else: bad += 1
    cl = json.loads(dec(c))
    shapes.add('%s %s %s %s %d %s' % (dec(h).decode(), cl['iss'], cl['scope'], cl['aud'], cl['exp'] - cl['iat'], ','.join(sorted(cl))))
print(ok, bad)
for s in sorted(shapes): print(s)
EOF
)
ok_eq PU3 "every JWT the stub received verifies with the invented PUBLIC key (count printed: $(head -n 1 <<<"$PUV" | cut -d' ' -f1)), none fails" \
    "$([ "$(head -n 1 <<<"$PUV" | cut -d' ' -f1)" -ge 20 ] && echo yes) $(head -n 1 <<<"$PUV" | cut -d' ' -f2)" "yes 0"
ok_eq PU3 "the JWT: its header bytes and its claims (iss, scope, aud: Google's token URI in a rehearsal too, 600 s)" "$(tail -n +2 <<<"$PUV")" \
    '{"alg":"RS256","typ":"JWT"} uploader@example-project.iam.gserviceaccount.com https://www.googleapis.com/auth/androidpublisher https://oauth2.googleapis.com/token 600 aud,exp,iat,iss,scope'
ok_eq PU14 "no private directory of play-upload left after any run" "$(find "$T/tmp" -maxdepth 1 -name 'platurum-play.*' | wc -l)" 0
ok_eq PU16 "no selftest run reached the guard (the shim's canary)" "$(absent "$T/net-canary")" absent

# ---------- stop the sampler ----------
: > "$T/sample/stop"
wait "$SAMPLER_PID"; SAMPLER_PID=""
SUM=$(cat "$T/sample/summary" 2>/dev/null)
echo "selftest: sampler: $SUM"
val() { sed -n "s/.*\b$1=\([0-9]*\).*/\1/p" <<<"$SUM"; }
ok_eq C4b "sampler saw the signing java in >= 2 rounds" "$([ "$(val java_rounds_sign)" -ge 2 ] 2>/dev/null && echo yes || echo no)" yes
ok_eq C4b "sampler saw the create java in >= 2 rounds" "$([ "$(val java_rounds_create)" -ge 2 ] 2>/dev/null && echo yes || echo no)" yes
ok_eq C4b "sampler saw the token-signing java in >= 2 rounds" "$([ "$(val java_rounds_tsign)" -ge 2 ] 2>/dev/null && echo yes || echo no)" yes
# T1J (one login per run, never a retry): one signer process per token-signing container; step 0 measured one C_Login per JVM
TJ=$(awk '{ n[$1]++ } END { m = 0; for (c in n) if (n[c] > m) m = n[c]; print length(n), m }' "$T/sample/tsign-java.txt" 2>/dev/null)
ok_eq T1J "token-signing containers with a java seen (>= 3: two signs, a wrong PIN; count printed: ${TJ% *})" \
    "$([ "${TJ% *}" -ge 3 ] 2>/dev/null && echo yes || echo no)" yes
ok_eq T1J "java processes in one token-signing container (the most seen)" "${TJ#* }" 1
ok_eq C4b "password in a container process cmdline or environ (hits)" "$(val hits)" 0
ok_eq C5 "every sampled java runs with -XX:-CreateCoredumpOnCrash (missing)" "$(val nocore_missing)" 0

# ---------- C5: the container boundary ----------
ok_eq C5 "inspected containers of create and sign (both >= 1)" \
    "$([ "$(grep -c '^create ' "$T/sample/inspect.txt" 2>/dev/null)" -ge 1 ] && [ "$(grep -c '^sign ' "$T/sample/inspect.txt" 2>/dev/null)" -ge 1 ] && echo yes || echo no)" yes
ok_eq C5 "inspected containers of the token kinds tcheck and tsign (both >= 1)" \
    "$([ "$(grep -c '^tcheck ' "$T/sample/inspect.txt" 2>/dev/null)" -ge 1 ] && [ "$(grep -c '^tsign ' "$T/sample/inspect.txt" 2>/dev/null)" -ge 1 ] && echo yes || echo no)" yes
# network, user, read-only root, capabilities, core limit, security options, privileged, pid and ipc namespaces
BOUNDARY="none|$UG|true|[\"ALL\"]|[{\"Name\":\"core\",\"Hard\":0,\"Soft\":0}]|[\"no-new-privileges\"]|false||private"
# BR-252: play-upload's containers (play, playup) run in the stub's network namespace, everything else of the boundary equal
BOUNDARY_PU="container:$PU_STUB_ID|${BOUNDARY#none|}"
ok_eq C5 "inspected containers not matching the boundary (play, playup and playimg: in the stub's network)" \
    "$(awk -v b="$BOUNDARY" -v p="$BOUNDARY_PU" '{ l = $1; sub(/^[^ ]* /, ""); if ((l == "play" || l == "playup" || l == "playimg") ? $0 != p : $0 != b) n++ } END { print n + 0 }' "$T/sample/inspect.txt" 2>/dev/null)" 0
awk -v b="$BOUNDARY" -v p="$BOUNDARY_PU" '{ x = $0; l = $1; sub(/^[^ ]* /, ""); if ((l == "play" || l == "playup" || l == "playimg") ? $0 != p : $0 != b) print "selftest: inspect mismatch: " x }' "$T/sample/inspect.txt" 2>/dev/null
ok_eq C5 "inspected containers of play-upload, play and playup (both >= 1; BR-252)" \
    "$([ "$(grep -c '^play ' "$T/sample/inspect.txt" 2>/dev/null)" -ge 1 ] && [ "$(grep -c '^playup ' "$T/sample/inspect.txt" 2>/dev/null)" -ge 1 ] && echo yes || echo no)" yes
ok_eq C5 "inspected containers of play-upload --images, playimg (>= 1; BR-474)" \
    "$([ "$(grep -c '^playimg ' "$T/sample/inspect.txt" 2>/dev/null)" -ge 1 ] && echo yes || echo no)" yes
# the parser of the shim's log (written to a file: BR-252 runs it a second time, on PU15's fake docker log, real mode)
cat > "$T/c5.py" <<'EOF'
import re, sys
log, T, home, image, ug, tag, key_id, z_id, key_tag, token_id, derived = sys.argv[1:12]
# BR-252: play-upload's containers (play, playup) join the stub's network (stub mode) or the bridge (real mode, PU15)
stub_id, pu_mode, pu_image = sys.argv[12:15]
PU_NET = ('container:' + stub_id) if pu_mode == 'stub' else 'bridge'
# the token image and the selftest's images committed from it or from the builder image (F, G40, GX)
TOKEN_IDS = {token_id} | set(derived.split())
# BR-640: X1 pins the image the Makefile's SIGN_IMAGE names by default (DEFAULT_SIGN_ID, = image unless
# PLATURUM_BUILDER_TAG names another builder), and X's signings run it
import os
SIGN_IDS = {image} | ({z_id} if z_id else set()) | TOKEN_IDS | ({os.environ['C5_DEFAULT_SIGN_ID']} if os.environ.get('C5_DEFAULT_SIGN_ID') else set())
IMAGES = {'create': {key_id}, 'check': {key_id}, 'precheck': SIGN_IDS, 'sign': SIGN_IDS, 'verify': SIGN_IDS,
          'pin': SIGN_IDS | {key_id}, 'tprobe': TOKEN_IDS, 'tcheck': TOKEN_IDS, 'tsign': TOKEN_IDS,
          'typrobe': TOKEN_IDS, 'tyimport': TOKEN_IDS, 'tykman': TOKEN_IDS, 'tyslot': TOKEN_IDS, 'pepk': {key_id},
          'play': {pu_image}, 'playup': {pu_image}, 'playimg': {pu_image}}
# ykman's own prompts need a terminal: -t only for these (BR-237 D2/D3); PEPK asks for the passwords too (BR-361)
TTY_LABELS = {'tyimport', 'tykman', 'tyslot', 'pepk'}
K_TAGS = ('eclipse-temurin:21-jre', key_tag)
VAL = {'--network', '--user', '--tmpfs', '--workdir', '-e', '--cap-drop', '--security-opt', '--pids-limit', '--ulimit',
       '--log-driver', '--label', '-v', '--entrypoint', '--pull'}
# --log-driver none (A F-A1): the daemon keeps no copy of what a container prints, e.g. a typed secret echoed by its
# terminal before ykman turned echo off
REQ = {('--rm', None), ('-i', None), ('--pull', 'never'), ('--network', 'none'), ('--user', ug), ('--read-only', None), ('--tmpfs', '/tmp'),
       ('--workdir', '/tmp'), ('-e', 'HOME=/tmp'), ('--cap-drop', 'ALL'), ('--security-opt', 'no-new-privileges'),
       ('--pids-limit', '256'), ('--ulimit', 'core=0'), ('--log-driver', 'none'), ('--entrypoint', '/bin/bash')}
st = r'[A-Za-z0-9]{6}'
MOUNTS = {
    'create': [r'^(?P<s>/.+/\.create\.' + st + '/ks):/out:rw$'],
    'precheck': [r'^(?P<s>/.+):/in/input\.(apk|aab):ro$'],
    'sign': [r'^(?P<s>/.+):/key/ks\.p12:ro$', r'^(?P<s>/.+):/in/input\.(apk|aab):ro$', r'^(?P<s>/.+/\.sign\.' + st + '):/out:rw$'],
    'verify': [r'^(?P<s>/.+):/in/input\.(apk|aab):ro$'],
    'check': [r'^(?P<s>/.+/[a-z][a-z0-9-]*\.p12):/key/ks\.p12:ro$', r'^(?P<s>/.+/[a-z][a-z0-9-]*\.cert\.pem):/key/cert\.pem:ro$'],
    'pin': [],
    'tprobe': [],
    # the token's module: the PC/SC daemon's directory (named pcscd) read-only, or a SoftHSM store read-write
    'tcheck': [r'^(?P<s>/.+/pcscd):/run/pcscd:ro$|^(?P<s2>/.+):/softhsm:rw$'],
    'tsign': [r'^(?P<s>/.+):/in/input\.(apk|aab):ro$', r'^(?P<s>/.+/\.sign\.' + st + '):/out:rw$',
              r'^(?P<s>/.+/pcscd):/run/pcscd:ro$|^(?P<s2>/.+):/softhsm:rw$'],
    # PEPK (BR-361): the keystore, the jar and Google's encryption key read-only, a fresh staging next to OUT
    'pepk': [r'^(?P<s>/.+/[a-z][a-z0-9-]*\.p12):/k/key\.p12:ro$', r'^(?P<s>/.+):/w/pepk\.jar:ro$',
             r'^(?P<s>/.+):/w/encryption_public_key\.pem:ro$', r'^(?P<s>/.+/\.pepk\.' + st + '):/out:rw$'],
    # play-upload (BR-252): one call's request dir read-only and reply dir; the upload also the private AAB copy
    'play': [r'^(?P<s>/.+/platurum-play\.[A-Za-z0-9_]{8}/c[0-9]+/req):/req:ro$', r'^(?P<s>/.+/platurum-play\.[A-Za-z0-9_]{8}/c[0-9]+/out):/out:rw$'],
    'playup': [r'^(?P<s>/.+/platurum-play\.[A-Za-z0-9_]{8}/app\.aab):/in/app\.aab:ro$',
               r'^(?P<s>/.+/platurum-play\.[A-Za-z0-9_]{8}/c[0-9]+/req):/req:ro$', r'^(?P<s>/.+/platurum-play\.[A-Za-z0-9_]{8}/c[0-9]+/out):/out:rw$'],
    # BR-474: one screenshot's private copy read-only, the call's request and reply dirs
    'playimg': [r'^(?P<s>/.+/platurum-play\.[A-Za-z0-9_]{8}/img/[a-z]{2,3}(_[A-Z]{2})?/[1-7]\.png):/in/image\.png:ro$',
                r'^(?P<s>/.+/platurum-play\.[A-Za-z0-9_]{8}/c[0-9]+/req):/req:ro$', r'^(?P<s>/.+/platurum-play\.[A-Za-z0-9_]{8}/c[0-9]+/out):/out:rw$'],
}
# ykman (BR-237): the key's certificate, its keystore only when the key is written, the PC/SC daemon's directory
CERT_M = r'^(?P<s>/.+/(?P<n>[a-z][a-z0-9-]*)\.cert\.pem):/key/(?P=n)\.cert\.pem:ro$'
P12_M = r'^(?P<s>/.+/(?P<n>[a-z][a-z0-9-]*)\.p12):/key/(?P=n)\.p12:ro$'
PCSCD_M = r'^(?P<s>/.+/pcscd):/run/pcscd:ro$'
MOUNTS_ALT = {'typrobe': [[CERT_M, PCSCD_M]], 'tyimport': [[CERT_M, P12_M, PCSCD_M], [CERT_M, PCSCD_M]],
              'tykman': [[PCSCD_M]], 'tyslot': [[CERT_M, PCSCD_M]]}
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
    seen, mounts, label, i, has_t, flags = set(), [], None, 1, False, []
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
            flags.append((t, v))
        else:
            if t == '-t': has_t = True; i += 1; continue
            flags.append((t, None)); i += 1
    # the flag set of the label (known only once the whole argv is read): play-upload's network is its own
    req = REQ if label not in ('play', 'playup', 'playimg') else (REQ - {('--network', 'none')}) | {('--network', PU_NET)}
    for f in flags:
        if f not in req: bad.append(('flag %s %s' % f) if f[1] is not None else ('token ' + f[0]))
        seen.add(f)
    if i >= len(a): bad.append('no image'); continue
    if a[i] not in IMAGES.get(label, set()): bad.append('image %s for %s' % (a[i], label))
    miss = req - seen
    if miss: bad.append('missing %s' % sorted(miss, key=str))
    counts[label] = counts.get(label, 0) + 1
    if has_t and label not in TTY_LABELS: bad.append('-t for %s' % label)
    pats = MOUNTS.get(label)
    if label in MOUNTS_ALT:
        pats = next((alt for alt in MOUNTS_ALT[label] if len(alt) == len(mounts)), None)
    if pats is None or len(mounts) != len(pats):
        bad.append('mounts of %s: %d' % (label, len(mounts))); continue
    for m, p in zip(mounts, pats):
        mm = re.match(p, m)
        if not mm: bad.append('mount %s' % m); continue
        s = mm.group('s') if mm.group('s') is not None else mm.group('s2')
        if not s.startswith(T + '/'): bad.append('mount source outside the temp tree')
        for h in (home, T + '/home'):
            if s == h or h.startswith(s.rstrip('/') + '/'): bad.append('mount of HOME or a parent')
        if re.search(r'(^|/)(\.ssh|\.docker)(/|$)|docker\.sock', s): bad.append('forbidden mount')
print('runs ' + ' '.join('%s=%d' % (k, counts.get(k, 0)) for k in ('create', 'precheck', 'sign', 'verify', 'check', 'pin', 'tprobe', 'tcheck', 'tsign', 'typrobe', 'tyimport', 'tykman', 'tyslot')))
print('violations %d' % len(bad))
print('pepk %d' % counts.get('pepk', 0))
print('ktag %d' % ktag)
print('play %d playup %d' % (counts.get('play', 0), counts.get('playup', 0)))
print('playimg %d' % counts.get('playimg', 0))
for b in bad[:5]: print('  ' + b)
EOF
SHIM=$(C5_DEFAULT_SIGN_ID="$DEFAULT_SIGN_ID" python3 -I "$T/c5.py" "$SHIM_LOG" "$T" "$HOME" "$PIN_ID" "$UG" "$IMAGE" "$KEY_ID" "$(cat -- "$T/z-id" 2>/dev/null)" "$KEY_TAG" \
    "$TOKEN_ID" "${DERIVED[*]}" "$PU_STUB_ID" stub "$KEY_ID")
while IFS= read -r l; do echo "selftest: shim: $l"; done <<<"$SHIM"
ok_eq C5 "shim saw runs of every container kind (each >= 1)" \
    "$(sed -n 's/^runs //p' <<<"$SHIM" | grep -cE '^create=[1-9][0-9]* precheck=[1-9][0-9]* sign=[1-9][0-9]* verify=[1-9][0-9]* check=[1-9][0-9]* pin=[1-9][0-9]* tprobe=[1-9][0-9]* tcheck=[1-9][0-9]* tsign=[1-9][0-9]* typrobe=[1-9][0-9]* tyimport=[1-9][0-9]* tykman=[1-9][0-9]* tyslot=[1-9][0-9]*$')" 1
ok_eq C5 "docker run calls violating the flag set, the image per kind or the mount whitelist" "$(sed -n 's/^violations //p' <<<"$SHIM")" 0
ok_eq C5 "pepk runs seen by the shim (PE1, PE5; BR-361)" "$(sed -n 's/^pepk //p' <<<"$SHIM")" 2
sed -n 's/^play //p' <<<"$SHIM" | sed 's/^/selftest: shim: play-upload containers of the whole run (printed, not asserted): play /'
# PU15d (B5): the real-mode runs of PU15 (the fake docker's log) through the same parser: the full flag set with the bridge
SHIMR=$(python3 -I "$T/c5.py" "$T/pu/fake15/log" "$T" "$HOME" "$PIN_ID" "$UG" "$IMAGE" "$KEY_ID" "" "$KEY_TAG" "$TOKEN_ID" "" "" real \
    "sha256:$(printf 'e%.0s' {1..64})")
ok_eq PU15 "real mode (the fake docker's log): the C5 parser's violations (flags, image, mounts), the play and playup runs" \
    "$(sed -n 's/^violations //p' <<<"$SHIMR") $(sed -n 's/^play //p' <<<"$SHIMR")" "0 5 playup 1"
# PI15d (BR-474, E3): the images mode's real-mode runs (PI15's fake docker log) through the same parser
SHIMI=$(python3 -I "$T/c5.py" "$T/pu/fake17/log" "$T" "$HOME" "$PIN_ID" "$UG" "$IMAGE" "$KEY_ID" "" "$KEY_TAG" "$TOKEN_ID" "" "" real \
    "sha256:$(printf 'e%.0s' {1..64})")
ok_eq PI15 "E3: real mode of --images (the fake docker's log): the C5 parser's violations (flags with the bridge, image, mounts), the play, playup and playimg runs" \
    "$(sed -n 's/^violations //p' <<<"$SHIMI") $(sed -n 's/^play //p' <<<"$SHIMI") $(sed -n 's/^playimg //p' <<<"$SHIMI")" "0 11 playup 0 7"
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
        "$T"/{k0,k2,k3,k4,k5a,k5b,k6,k9,k10a,k10b,k10d,mk2,sync/k11}/developer.password "$T/secrets/k5.pw" \
        "$KD/dev-t.password" "$KD/dev-u.password" "$KD/dev-t.token-pin" "$KD/dev-r.token-pin" "$T/sync/dev-t.token-pin" \
        "$T/pwk/upload.password" "$T/secrets/pwwrong.pw"
    # BR-252: the invented service-account key, its copies, the decoys, the stub's token, the reader's lists, stdin copies
    printf '%s\n' "$T/pu/sa.pem" "$T/pu/keys/play-service-account.json" "$T/pu/keys/upload.p12" "$T/pu/keys/upload.password" \
        "$T/pu/keys/developer.token-pin" "$T/pu/k1/play-service-account.json" "$T/pu/k2/play-service-account.json" \
        "$T/pu/k6/play-service-account.json" "$T/pu/k7/play-service-account.json" "$T/pu/repo/keys/play-service-account.json" "$T/pu/sync/keys/play-service-account.json" \
        "$T/pu/stub/token" "$T/pu/holdlist" "$T/pu/pemlines" "$T/pu/tmplist.cur" "$T"/pu/stdin.*
    find "$D17" -path "$D17/.create.*/k17.password"
    find "$T/pins" -type f
} > "$KNOWN"
HITS="$T/hits.list"
grep -rlaF -D skip -f "$PATS" -- "$T" > "$HITS" 2>/dev/null
ok_eq C4e "files holding a password that are not known password files" "$(grep -vxcF -f "$KNOWN" "$HITS")" 0
ok_eq C4e "known password files that hold a password (each of the list)" "$(grep -xcF -f "$KNOWN" "$HITS")" "$(wc -l < "$KNOWN")"
ok_eq C4e "pattern file: passwords and PINs known (tty 4 + generated 10 + own 1 + token PINs 4: right, wrong, differing, SO + PUK, new PIN, management key 3, password-file's wrong one 1; play-upload 9: 3 lines of the invented service-account key, its private_key_id and client_id, 3 decoys, the stub's token), no empty line" \
    "$(awk 'length == 0 { e++ } END { print NR, e + 0 }' "$PATS")" "32 0"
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
REF = re.compile(r'\$\{?#?(pw2?|tpin2?|__v|raw)\b')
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
    (r'^\s*valid_token_pin "\$tpin"$', 1),                                  # token-pin-file
    (r'^\s*\[ "\$tpin" = "\$tpin2" \] \|\| \{ tpin=; tpin2=; die ', 2),
    (r'^\s*\( set -o noclobber; printf \'%s\\n\' "\$tpin" > "\$f" \)$', 1),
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
# B1: a failed cell's evidence outlives the temp tree (not in a flip run, where every cell fails by design)
KEEP=""
if [ "$FAIL" -gt 0 ] && [ "$FLIP" != 1 ]; then
    KEEP=$(mktemp -d "${TMPDIR:-/tmp}/platurum-release-selftest-failed.XXXXXX")
    cp -a -- "$T/io" "$T/tty" "$KEEP/"
fi
rm -rf -- "$T"
ok_eq C12 "temp dir with all throwaway keys removed" "$(absent "$T")" absent

KEPT=""; [ -z "$KEEP" ] || KEPT="; the stdout, stderr and terminal transcripts of the runs are kept in $KEEP (remove it by hand)"
echo "selftest: $PASS passed, $FAIL failed$KEPT"
[ "$FAIL" = 0 ]
