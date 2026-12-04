#!/usr/bin/env bash
# shellcheck disable=SC2016  # file-wide: the container scripts are single-quoted, they expand inside the container
{ set +x; } 2>/dev/null   # a caller's `bash -x` or SHELLOPTS=xtrace must not trace the password handling below
# Platurum release signing key: create a keystore, check it, pin the signing image, sign an APK or an AAB, verify a
# signed file.
#
# usage:
#   release-key.sh image
#   release-key.sh create --dir DIR --name NAME --password generate
#   release-key.sh create --dir DIR --name NAME --password tty [--store-password]
#   release-key.sh check  --dir DIR --name NAME
#   release-key.sh password-file --dir DIR --name NAME   (an existing keystore; the password typed twice)
#   release-key.sh pepk   --dir DIR --name NAME --jar PEPK_JAR --enc-key ENC_KEY --out OUT.zip
#   release-key.sh pin    --expect CERT_SHA256_FILE --image IMAGE --reviewed IMAGE_ID
#   release-key.sh sign   --keystore KS --name NAME --expect CERT_SHA256_FILE
#                         (--password-file FILE | --password-tty) IN OUT
#   release-key.sh verify --expect CERT_SHA256_FILE FILE
#   release-key.sh token-image    --expect CERT_SHA256_FILE
#   release-key.sh token-import   --dir DIR --name NAME [--pcscd-dir DIR]
#   release-key.sh token-ykman    --expect CERT_SHA256_FILE [--pcscd-dir DIR] [--out FILE] OP
#                  OP: info | piv-info | change-pin | change-puk | change-management-key | unblock-pin | piv-reset
#                      | slot-clear | cert-export (with --out)
#   release-key.sh token-polkit   [--root DIR]   (--root: the selftest's substituted /, never given by make)
#   release-key.sh token-pin-file --dir DIR --name NAME
#   release-key.sh token-check    --expect CERT_SHA256_FILE [TOKEN_OPTIONS]
#   release-key.sh sign --token   --expect CERT_SHA256_FILE --pin-file PIN_FILE [TOKEN_OPTIONS] IN OUT
#                  TOKEN_OPTIONS: [--module ykcs11|softhsm] [--pcscd-dir DIR] [--softhsm-dir DIR]
#   release-key.sh selftest [--apk TEST_APK]   (run it as `make -C contrib/platurum/release selftest`: the test queue, then the heavy-work lock)
#
# Two images. The key image (KEY_IMAGE below: a public JRE image fixed by its digest, reviewed with this file) is the
# only one create and check run; image obtains it (the only step that may use the network). The signing image (one
# with apksigner) is pinned per key and per machine by pin, after its Dockerfile and inputs were reviewed: pin writes
# its ID into NAME.image-id next to NAME.cert-sha256 and tags it so that docker image prune keeps it; sign and verify
# run only that ID. Nothing runs by a tag.
# create writes DIR/NAME.p12 (PKCS12, RSA 4096, alias NAME, DN "CN=Platurum, O=Perlover Traffic s.r.o."), DIR/NAME.password
# (--password generate, or tty with --store-password), and the public DIR/NAME.cert.pem and DIR/NAME.cert-sha256. It
# never overwrites a file, and refuses any DIR inside a git work tree or a Syncthing folder. The keystore is placed
# last: if NAME.p12 exists, its companions exist too.
# check opens DIR/NAME.p12 with DIR/NAME.password (or a typed password when there is no password file) and proves the
# entry, the DN, RSA 4096, that the private key matches the certificate, and that NAME.cert.pem and NAME.cert-sha256
# are that certificate. It writes nothing.
# password-file writes DIR/NAME.password (0600) for an existing keystore once the typed password passed check's proof.
# pepk runs Google Play's PEPK jar on DIR/NAME.p12 in the key image, offline, and places its zip at OUT (0600).
# sign writes OUT only after OUT has verified against CERT_SHA256_FILE; on any failure nothing is left at OUT.
# APK: v2 + v3 signatures (no v1, no v4), zip layout of the input preserved (F-Droid can copy the signature);
# AAB: one JAR signature (jarsigner, SHA-256), for the Play upload key.
#
# The token (README "The token"): the developer key imported into slot 9c of a YubiKey (token-import), its PIN in
# DIR/NAME.token-pin (token-pin-file), the token image (token-image: the pinned signing image plus ykcs11, pkcs11-tool,
# SoftHSM and ykman; pinned like any signing image). Every ykman operation (token-import, token-ykman) runs in that
# image, offline, against the host's pcscd through its socket; ykman on the host is never called. token-check and
# sign --token find the one inserted token whose certificate is CERT_SHA256 before the PIN is presented; sign --token
# then signs with the key in the token (one login, never a retry; a touch for every signature: one line
# "TOUCH the token now (k of N)" when each signing operation starts) and verifies as sign does. Exit code 3: the token
# refused the PIN. token-polkit writes the polkit rule that lets this user's containers reach pcscd (sudo, after y).
#
# The password and the token PIN never travel in argv, in an environment variable or in a temporary file: they reach
# the tools only through the standard input of an offline container (--network none, own uid, read-only root, no
# capabilities, core size limit 0, no daemon log), read there as a file descriptor, or, for ykman, typed into the
# terminal of such a container (docker run -t), and only through a local docker daemon (a unix socket). Inside the
# signing container the PIN reaches the signer and, through pkcs11-spy's dump of C_Login, the touch-prompt reader,
# which prints only its fixed line. No option of this script takes a password or a PIN value.
# Details, storage options and the release procedure: README.md next to this script.

set -Eeuo pipefail
# core size 0 for this script and its children (it stops cores where the kernel writes them as files; README
# "Core dumps"); the selftest, which handles throwaway keys only, keeps the caller's limits to show this takes effect
[ "${1:-}" = selftest ] || ulimit -c 0
umask 077

# the key image: eclipse-temurin 21 JRE (keytool, openssl), by the digest of its official Docker Hub image; changing
# this line is a code change to review, never a tag move
KEY_IMAGE=eclipse-temurin@sha256:7a65df4b22d2de92d4e04056e884f3b9122d70b21e2847fd66084278bd0ce037
KEY_IMAGE_TAG=platurum-release-jre:7a65df4b22d2   # a tag of its own, so that docker image prune keeps it
SIGNER_REPO=platurum-release-signer                # pin tags a pinned signing image SIGNER_REPO:<the 64 hex of its ID>
IMAGE_REF=""                                       # the image ID every container of this run uses
BT=/opt/android/android-sdk/build-tools/36.0.0
DNAME="CN=Platurum, O=Perlover Traffic s.r.o."   # permanent and public: every signed release carries it
VALIDITY_DAYS=12000
GEN_LEN=43
TTY_MIN_LEN=16
SELF_DIR=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
# the token (README "The token")
TOKEN_REPO=platurum-release-token                       # token-image tags its result TOKEN_REPO:<64 hex of its ID>
TOKEN_BASE_REPO=localhost/platurum-release-token-base   # the build's temporary base tag: a miss can only reach 127.0.0.1
TOKEN_DOCKERFILE="$SELF_DIR/Dockerfile.token"
YKMAN_MIN=5.5.0      # RSA 4096 in PIV needs ykman 5.5+
FIRMWARE_MIN=5.7.0   # and YubiKey firmware 5.7+
PCSCD_DIR=/run/pcscd
SOFTHSM_DIR=""
MODULE=ykcs11

STEP=start
SUCCESS=0
STAGING=""
TMP_TAG=""
PLACED=()
EXPECT=""
GOT=""

die() { echo "release-key: $*" >&2; exit 1; }
# die with an exit code of its own (3: the token refused the PIN)
die_code() { local c=$1; shift; echo "release-key: $*" >&2; exit "$c"; }
# the ERR trap names only the step and the line, never the command text
trap 'echo "release-key: FAILED at step $STEP (line $LINENO)" >&2' ERR
cleanup() {
    local p
    if [ "$SUCCESS" != 1 ]; then
        for p in "${PLACED[@]}"; do rm -f -- "$p"; done
    fi
    # a staging directory or a staging file (pin's .pin.XXXXXX)
    if [ -n "$STAGING" ] && { [ -e "$STAGING" ] || [ -L "$STAGING" ]; }; then rm -rf -- "$STAGING"; fi
    # token-image's temporary base tag, also after a failed or interrupted build
    if [ -n "$TMP_TAG" ]; then docker rmi "$TMP_TAG" >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

# ---------- helpers ----------

# A path is handed to `docker run -v SRC:DST`: refuse what would break that syntax.
safe_path() {
    case "$1" in
        *:*|*,*) die "refused: path contains ':' or ',': $1" ;;
    esac
    [[ "$1" != *$'\n'* ]] || die "refused: path contains a newline"
}

# Refuse a path that lives inside a git work tree / git dir or inside a Syncthing folder.
# Every ancestor is checked for a .git entry (file or dir) and a .stfolder marker; then git itself is asked, and
# only its two booleans are read (never its localized text or its exit code).
guard_private() {
    local path=$1 d a
    d=$(realpath -m -- "$path")
    a=$d
    while :; do
        [ ! -e "$a/.git" ] || die "refused: $path is inside a git work tree ($a)"
        [ ! -e "$a/.stfolder" ] || die "refused: $path is inside a Syncthing folder ($a)"
        [ "$a" != / ] || break
        a=$(dirname -- "$a")
    done
    a=$d
    while [ ! -d "$a" ]; do a=$(dirname -- "$a"); done
    if [ "$(git -C "$a" rev-parse --is-inside-work-tree 2>/dev/null || true)" = true ] \
        || [ "$(git -C "$a" rev-parse --is-inside-git-dir 2>/dev/null || true)" = true ]; then
        die "refused: $path is inside a git work tree"
    fi
}

# The password reaches the docker daemon through the CLI's standard input: only a local daemon may receive it.
# The endpoint is the one the CLI uses (DOCKER_HOST, else DOCKER_CONTEXT, else the configured context).
check_docker_endpoint() {
    local ep
    ep=$(docker context inspect -f '{{.Endpoints.docker.Host}}' 2>/dev/null) \
        || die "refused: cannot read the docker endpoint (docker context inspect)"
    [[ "$ep" == unix:///* ]] || die "refused: the docker endpoint is not a local socket: $ep"
}

# An image ID as docker prints it: sha256: and 64 hex digits (a short or a tag form never counts).
valid_image_id() { [[ "$1" =~ ^sha256:[0-9a-f]{64}$ ]]; }

# sets IMAGE_REF from the image pin NAME.image-id next to NAME.cert-sha256 (written by pin). The image under that ID is
# the reviewed signing image; a later image build moves the tag, never the ID, so it cannot reach the key.
read_pin() {
    # the pin lies next to the resolved CERT_SHA256 file, where pin writes it (through a symlink too)
    local f pin id got
    f=$(realpath -e -- "$1" 2>/dev/null) || f=$1
    pin=${f%.cert-sha256}.image-id
    [ -f "$pin" ] && [ ! -L "$pin" ] \
        || die "refused: image pin $pin is not a regular file; pin the reviewed signing image first: release-key.sh pin (README \"The image pin\")"
    if [ "$(stat -c %u -- "$pin")" != "$(id -u)" ] || [ $((8#$(stat -c %a -- "$pin") & 8#022)) != 0 ]; then
        die "refused: image pin $pin must be owned by uid $(id -u) and not writable by group or others"
    fi
    id=$(tr -d ' \n\r\t' < "$pin")
    valid_image_id "$id" || die "refused: $pin does not hold one image ID (sha256: and 64 hex digits)"
    got=$(docker image inspect -f '{{.Id}}' "$id" 2>/dev/null) || got=""
    [ "$got" = "$id" ] || die "refused: the pinned image $id is not present; re-pin only after a deliberate image update (README)"
    IMAGE_REF=$id
}

# sets IMAGE_REF to the local ID of the key image, found only by its digest reference (content-addressed)
key_image() {
    local id
    id=$(docker image inspect -f '{{.Id}}' "$KEY_IMAGE" 2>/dev/null) || id=""
    valid_image_id "$id" || die "refused: the key image $KEY_IMAGE is not present; get it with: release-key.sh image (make image)"
    IMAGE_REF=$id
}

# A typed password is held in memory while a core-dump handler may store it: say so once per run (README "Core dumps")
warn_core_pipe() {
    local cp
    cp=$( { cat /proc/sys/kernel/core_pattern; } 2>/dev/null ) || return 0
    [ "${cp:0:1}" = '|' ] || return 0
    echo "release-key: WARNING: kernel.core_pattern pipes core dumps to a handler, which the core limit does not stop; a crash while the typed password is held may store it (README \"Core dumps\")" >&2
}

# One offline container of the pinned image, never pulled. usage: box LABEL MOUNT... -- SCRIPT ARG...
# MOUNT is SRC:DST:ro or SRC:DST:rw. The sources are: a keystore, a certificate, an input, a staging directory, and for
# the token only the PC/SC daemon's socket directory (PCSCD_DIR:/run/pcscd:ro, check_pcscd_dir) or a SoftHSM token
# store (SOFTHSM_DIR:/softhsm:rw, check_softhsm_dir), and for ykman the key's certificate and keystore files
# (read-only). Nothing else is ever mounted. BOX_TTY=1 gives the container a terminal (-t) for ykman's own prompts;
# the caller then hands it /dev/tty as standard input. The daemon keeps no log of the output (--log-driver none: what
# a terminal echoes before ykman turns echo off stays on the terminal); docker run itself still passes it here.
BOX_TTY=0
box() {
    local label=$1; shift
    valid_image_id "$IMAGE_REF" || die "no pinned image for this run"
    local mounts=() tty=()
    [ "$BOX_TTY" != 1 ] || tty=(-t)
    while [ "$1" != -- ]; do mounts+=(-v "$1"); shift; done
    shift
    local script=$1; shift
    docker run --rm -i "${tty[@]}" --pull never --network none --user "$(id -u):$(id -g)" --read-only --tmpfs /tmp --workdir /tmp \
        -e HOME=/tmp --cap-drop ALL --security-opt no-new-privileges --pids-limit 256 --ulimit core=0 --log-driver none \
        --label "platurum.release=$label" "${mounts[@]}" --entrypoint /bin/bash "$IMAGE_REF" \
        -c "umask 077; set -euo pipefail; BT=$BT; $script" box "$@"
}

# A secret file: a regular file owned by this uid, no group/other bits.
check_secret_file() {
    local what=$1 f=$2 mode
    [ -f "$f" ] && [ ! -L "$f" ] || die "refused: $what $f is not a regular file"
    mode=$(stat -c %a -- "$f")
    if [ "$(stat -c %u -- "$f")" != "$(id -u)" ] || [ $((8#$mode & 8#077)) != 0 ]; then
        die "refused: $what $f must be mode 0600 or 0400 and owned by uid $(id -u)"
    fi
}

valid_name() { [[ "$1" =~ ^[a-z][a-z0-9-]{0,30}$ ]] || die "refused: NAME must match [a-z][a-z0-9-]{0,30}: $1"; }

# sets EXPECT from a public CERT_SHA256 file
read_expect() {
    local f=$1
    [ -f "$f" ] || die "expected certificate file not found: $f"
    EXPECT=$(tr -d ' :\n\r\t' < "$f" | tr 'A-F' 'a-f')
    [[ "$EXPECT" =~ ^[0-9a-f]{64}$ ]] || die "refused: $f does not hold one SHA-256 hex digest"
}

# typed password: prompt on the terminal, no echo, never on stdout/stderr
read_tty_password() {
    local prompt=$1 __v
    { exec 3<>/dev/tty; } 2>/dev/null || die "refused: typing a password or a PIN needs a terminal (/dev/tty)"
    printf '%s' "$prompt" >&3
    IFS= read -rs __v <&3 || { exec 3>&-; die "refused: no password entered"; }
    printf '\n' >&3
    exec 3>&-
    printf -v "$2" '%s' "$__v"
    __v=
}

valid_tty_password() {
    local LC_ALL=C
    [ "${#1}" -ge "$TTY_MIN_LEN" ] || die "refused: the password must have at least $TTY_MIN_LEN characters"
    [[ "$1" =~ ^[!-~]([\ -~]*[!-~])?$ ]] \
        || die "refused: the password must be printable ASCII without leading or trailing spaces"
}

# ---------- verify ----------

# field TEXT PREFIX: the rest of the one line of TEXT that starts with PREFIX; empty unless exactly one line does
field() { awk -v p="$2" 'index($0, p) == 1 { n++; v = substr($0, length(p) + 1) } END { if (n == 1) print v }' <<<"$1"; }

# verify_file HOSTFILE KIND EXPECTED_HEX -> dies on any mismatch, sets GOT to the verified digest
verify_file() {
    local f=$1 kind=$2 expect=$3 out got n signer
    safe_path "$f"
    STEP="verify $kind"
    if [ "$kind" = apk ]; then
        # every line comes back prefixed: E = an entry name, A = apksigner's output, R = apksigner's exit code,
        # so no entry name can stand for a line of apksigner's output or hide an entry
        out=$(box verify "$f:/in/input.apk:ro" -- '
            unzip -Z1 /in/input.apk > /tmp/entries
            rc=0; "$BT/apksigner" -JXX:-CreateCoredumpOnCrash verify -v --print-certs /in/input.apk > /tmp/apksigner 2>&1 || rc=$?
            sed "s/^/E /" /tmp/entries; sed "s/^/A /" /tmp/apksigner; echo "R $rc"' < /dev/null 2>/dev/null) \
            || die "verification container failed for $f"
        rc=$(sed -n 's/^R //p' <<<"$out")
        [ "$rc" = 0 ] || die "verification failed (apksigner exit $rc): $f"
        signer=$(sed -n 's/^A //p' <<<"$out")
        n=$(grep -c '^Signer #[0-9]* certificate SHA-256 digest:' <<<"$signer" || true)
        if [ "$n" != 1 ] || [ "$(field "$signer" 'Number of signers: ')" != 1 ]; then
            die "expected exactly one signer, found $n: $f"
        fi
        [ "$(field "$signer" 'Verified using v2 scheme (APK Signature Scheme v2): ')" = true ] || die "v2 signature missing: $f"
        [ "$(field "$signer" 'Verified using v3 scheme (APK Signature Scheme v3): ')" = true ] || die "v3 signature missing: $f"
        # grep -c reads its whole input (grep -q would stop early and kill the writer under pipefail)
        n=$(sed -n 's/^E //p' <<<"$out" | grep -cE '^META-INF/([^/]+\.(SF|RSA|DSA|EC)|MANIFEST\.MF)$' || true)
        [ "$n" = 0 ] || die "v1 signature entries present: $f"
        got=$(field "$signer" 'Signer #1 certificate SHA-256 digest: ' | tr -d ': ' | tr 'A-F' 'a-f')
    else
        out=$(box verify "$f:/in/input.aab:ro" -- '
            rc=0; jarsigner -J-XX:-CreateCoredumpOnCrash -verify -strict /in/input.aab >/dev/null 2>&1 || rc=$?
            echo "### jarsigner-rc $rc"
            keytool -J-XX:-CreateCoredumpOnCrash -printcert -jarfile /in/input.aab 2>&1' < /dev/null 2>/dev/null) \
            || die "verification container failed for $f"
        rc=$(sed -n 's/^### jarsigner-rc //p' <<<"$out")
        # -strict exits 4 for a self-signed chain and nothing else; 16 = an unsigned entry, 1 = broken
        [ "$rc" = 4 ] || die "bundle verification failed (jarsigner exit $rc): $f"
        n=$(grep -cE '^[[:space:]]*SHA256:' <<<"$out" || true)
        if [ "$n" != 1 ] || [ "$(grep -c '^Signer #' <<<"$out" || true)" != 1 ]; then
            die "expected exactly one signer certificate, found $n: $f"
        fi
        got=$(sed -n 's/^[[:space:]]*SHA256: *//p' <<<"$out" | tr -d ': ' | tr 'A-F' 'a-f')
    fi
    [[ "$got" =~ ^[0-9a-f]{64}$ ]] || die "could not read the signer certificate of $f"
    [ "$got" = "$expect" ] || die "certificate mismatch: expected $expect got $got"
    GOT=$got
}

kind_of() {
    case "${1,,}" in
        *.apk) echo apk ;;
        *.aab) echo aab ;;
        *) die "refused: $1 is neither .apk nor .aab" ;;
    esac
}

cmd_verify() {
    local expect_file="" f="" kind
    while [ $# -gt 0 ]; do
        case "$1" in
            --expect) [ $# -ge 2 ] || die "--expect needs a file"; expect_file=$2; shift 2 ;;
            -*) die "unknown option: $1" ;;
            *) [ -z "$f" ] || die "extra argument: $1"; f=$1; shift ;;
        esac
    done
    [ -n "$expect_file" ] && [ -n "$f" ] || die "usage: release-key.sh verify --expect CERT_SHA256_FILE FILE"
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint
    f=$(realpath -e -- "$f") || die "file not found"
    kind=$(kind_of "$f")
    read_expect "$expect_file"
    read_pin "$expect_file"
    verify_file "$f" "$kind" "$EXPECT"
    SUCCESS=1
    echo "verified: $f"
    echo "certificate SHA-256: $GOT"
}

# ---------- create ----------

cmd_create() {
    local dir="" name="" mode="" store=0 t pw="" pw2="" raw out fp
    while [ $# -gt 0 ]; do
        case "$1" in
            --dir) [ $# -ge 2 ] || die "--dir needs a value"; dir=$2; shift 2 ;;
            --name) [ $# -ge 2 ] || die "--name needs a value"; name=$2; shift 2 ;;
            --password) [ $# -ge 2 ] || die "--password needs generate or tty"; mode=$2; shift 2 ;;
            --store-password) store=1; shift ;;
            *) die "unknown argument: $1" ;;
        esac
    done
    [ -n "$dir" ] && [ -n "$name" ] || die "usage: release-key.sh create --dir DIR --name NAME --password generate|tty"
    valid_name "$name"
    case "$mode" in
        generate) store=1 ;;
        tty) ;;
        *) die "--password must be generate or tty" ;;
    esac
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint
    STEP="key image"
    key_image   # before anything is created: without the key image nothing is made

    STEP="check targets"
    dir=$(realpath -m -- "$dir")
    safe_path "$dir"
    guard_private "$dir"
    local ks="$dir/$name.p12" pwf="$dir/$name.password" pem="$dir/$name.cert.pem" sha="$dir/$name.cert-sha256"
    local pin="$dir/$name.image-id"   # not written by create; a leftover pin of an earlier key is refused too
    for t in "$ks" "$pwf" "$pem" "$sha" "$pin"; do
        [ ! -e "$t" ] && [ ! -L "$t" ] || die "refused: $t already exists"
    done
    if [ -d "$dir" ]; then
        [ "$(stat -c %u -- "$dir")" = "$(id -u)" ] || die "refused: $dir is not owned by uid $(id -u)"
        [ $((8#$(stat -c %a -- "$dir") & 8#022)) = 0 ] || die "refused: $dir is writable by group or others"
    else
        mkdir -p -- "$dir"   # umask 077: every new level is 0700
    fi

    STEP="staging"
    STAGING=$(mktemp -d "$dir/.create.XXXXXX")
    mkdir -m 700 "$STAGING/ks"

    STEP="password"
    if [ "$mode" = generate ]; then
        # 43 characters of [A-Za-z0-9] (~256 bits) from the kernel CSPRNG; no pipe is cut short (pipefail holds)
        raw=$(LC_ALL=C tr -dc 'A-Za-z0-9' < <(head -c 4096 /dev/urandom))
        pw=${raw:0:$GEN_LEN}
        raw=
        [ "${#pw}" = "$GEN_LEN" ] || die "password generator returned too few characters"
    else
        warn_core_pipe
        read_tty_password "New password for key '$name': " pw
        valid_tty_password "$pw"
        read_tty_password "Repeat the password for key '$name': " pw2
        [ "$pw" = "$pw2" ] || { pw=; pw2=; die "refused: the two entries differ"; }
        pw2=
    fi
    if [ "$store" = 1 ]; then
        ( set -o noclobber; printf '%s\n' "$pw" > "$STAGING/$name.password" )
        pw=
    fi

    STEP="generate key in container"
    local script='
        IFS= read -r pw
        J=-J-XX:-CreateCoredumpOnCrash
        printf "%s\n" "$pw" | keytool $J -genkeypair -keystore /out/ks.p12 -storetype PKCS12 \
            -storepass:file /dev/stdin -alias "$1" -keyalg RSA -keysize 4096 -sigalg SHA256withRSA \
            -validity "$2" -dname "$3" >/dev/null 2>&1 || { echo "keytool -genkeypair failed" >&2; exit 1; }
        printf "%s\n" "$pw" | keytool $J -exportcert -rfc -keystore /out/ks.p12 -storetype PKCS12 \
            -storepass:file /dev/stdin -alias "$1" -file /out/cert.pem >/dev/null 2>&1 \
            || { echo "keytool -exportcert failed" >&2; exit 1; }
        pw=
        keytool $J -printcert -file /out/cert.pem'
    if [ "$store" = 1 ]; then
        out=$(box create "$STAGING/ks:/out:rw" -- "$script" "$name" "$VALIDITY_DAYS" "$DNAME" \
            < "$STAGING/$name.password" 2>/dev/null) || die "key generation failed"
    else
        out=$(printf '%s\n' "$pw" | box create "$STAGING/ks:/out:rw" -- "$script" "$name" "$VALIDITY_DAYS" "$DNAME" \
            2>/dev/null) || { pw=; die "key generation failed"; }
        pw=
    fi

    STEP="check generated files"
    [ -s "$STAGING/ks/ks.p12" ] || die "keystore was not written"
    head -n1 "$STAGING/ks/cert.pem" | grep -qx -- '-----BEGIN CERTIFICATE-----' || die "certificate was not written"
    fp=$(sed -n 's/^[[:space:]]*SHA256: *//p' <<<"$out" | tr -d ': ' | tr 'A-F' 'a-f')
    [[ "$fp" =~ ^[0-9a-f]{64}$ ]] || die "could not read the certificate fingerprint"
    printf '%s\n' "$fp" > "$STAGING/cert-sha256"
    chmod 600 "$STAGING/ks/ks.p12"
    [ "$(stat -c %a "$STAGING/ks/ks.p12")" = 600 ] || die "keystore mode is not 0600"
    chmod 644 "$STAGING/ks/cert.pem" "$STAGING/cert-sha256"

    STEP="place files"
    # no-clobber links; the keystore goes last, so a keystore never exists without its companions
    if [ "$store" = 1 ]; then ln -T -- "$STAGING/$name.password" "$pwf"; PLACED+=("$pwf"); fi
    ln -T -- "$STAGING/ks/cert.pem" "$pem"; PLACED+=("$pem")
    ln -T -- "$STAGING/cert-sha256" "$sha"; PLACED+=("$sha")
    ln -T -- "$STAGING/ks/ks.p12" "$ks"; PLACED+=("$ks")
    SUCCESS=1
    rm -rf -- "$STAGING"; STAGING=""
    echo "created: $ks"
    [ "$store" = 1 ] && echo "password file: $pwf" || echo "password file: none (typed password not stored)"
    echo "certificate: $pem"
    echo "certificate SHA-256: $fp (also in $sha)"
    echo "key image: $IMAGE_REF ($KEY_IMAGE)"
    echo "signing needs a pinned signing image on the machine that signs: release-key.sh pin (README \"The image pin\")"
}

# ---------- image ----------

# the only step that may use the network: pull the key image by its digest when it is not present, then give it its tag
cmd_image() {
    local id=""
    [ $# = 0 ] || die "usage: release-key.sh image"
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint
    STEP="key image"
    id=$(docker image inspect -f '{{.Id}}' "$KEY_IMAGE" 2>/dev/null) || id=""
    if valid_image_id "$id"; then
        echo "present: $KEY_IMAGE (nothing downloaded)"
    else
        echo "downloading $KEY_IMAGE (eclipse-temurin 21 JRE, Docker Hub)"
        docker pull "$KEY_IMAGE" || die "could not download $KEY_IMAGE"
        id=$(docker image inspect -f '{{.Id}}' "$KEY_IMAGE" 2>/dev/null) || id=""
        valid_image_id "$id" || die "the key image $KEY_IMAGE is not present after the download"
    fi
    docker tag "$id" "$KEY_IMAGE_TAG" >/dev/null || die "could not tag $id as $KEY_IMAGE_TAG"
    SUCCESS=1
    echo "key image: $id (tag $KEY_IMAGE_TAG)"
}

# ---------- check ----------

# every line comes back prefixed (R/X/Q exit codes, L keytool's listing, D/P certificate digests, V/M key match);
# the private key never leaves the keystore: keytool signs a certificate request with it, openssl checks that
# signature against the certificate's public key; a password file without a final newline is read as its one line
CHECK_SCRIPT='
    IFS= read -r pw || [ -n "$pw" ]
    J=-J-XX:-CreateCoredumpOnCrash
    rc=0
    printf "%s\n" "$pw" | keytool $J -list -v -keystore /key/ks.p12 -storetype PKCS12 -storepass:file /dev/stdin \
        > /tmp/list 2>&1 || rc=$?
    echo "R $rc"
    if [ "$rc" = 0 ]; then
        sed "s/^/L /" /tmp/list
        rc=0
        printf "%s\n" "$pw" | keytool $J -exportcert -keystore /key/ks.p12 -storetype PKCS12 -storepass:file /dev/stdin \
            -alias "$1" -file /tmp/cert.der >/dev/null 2>&1 || rc=$?
        echo "X $rc"
        rc=0
        printf "%s\n" "$pw" | keytool $J -certreq -keystore /key/ks.p12 -storetype PKCS12 -storepass:file /dev/stdin \
            -alias "$1" -file /tmp/req.csr >/dev/null 2>&1 || rc=$?
        echo "Q $rc"
    fi
    pw=
    if [ -s /tmp/cert.der ]; then
        echo "D $(sha256sum < /tmp/cert.der | cut -d " " -f1)"
        echo "P $( { openssl x509 -in /key/cert.pem -outform DER | sha256sum | cut -d " " -f1; } 2>/dev/null)"
    fi
    if [ -s /tmp/req.csr ]; then
        if openssl req -in /tmp/req.csr -noout -verify >/dev/null 2>&1; then echo "V ok"; else echo "V bad"; fi
        a=$( { openssl req -in /tmp/req.csr -noout -pubkey | sha256sum; } 2>/dev/null)
        b=$( { openssl x509 -in /tmp/cert.der -inform DER -noout -pubkey | sha256sum; } 2>/dev/null)
        if [ -n "$a" ] && [ "$a" = "$b" ]; then echo "M ok"; else echo "M bad"; fi
    fi'

# check_results OUT KS SRC: the lines CHECK_SCRIPT printed prove that KS opened with the password from SRC, holds
# exactly one PrivateKeyEntry of alias $name with the DN, RSA 4096, the certificate EXPECT, $pem being that certificate,
# and a private key that matches it; sets fp; dies otherwise
check_results() {
    local out=$1 ks=$2 src=$3 list v
    STEP="check results"
    [ "$(sed -n 's/^R //p' <<<"$out")" = 0 ] || die "check failed: $ks does not open with the password from $src"
    list=$(sed -n 's/^L //p' <<<"$out")
    if [ "$(field "$list" 'Your keystore contains ')" != "1 entry" ] || [ "$(field "$list" 'Alias name: ')" != "$name" ] \
        || [ "$(field "$list" 'Entry type: ')" != PrivateKeyEntry ]; then
        die "check failed: $ks must hold exactly one PrivateKeyEntry with alias $name"
    fi
    v=$(field "$list" 'Owner: ')
    [ "$v" = "$DNAME" ] || die "check failed: the certificate's DN is '$v', expected '$DNAME'"
    v=$(field "$list" 'Issuer: ')
    [ "$v" = "$DNAME" ] || die "check failed: the certificate's issuer is '$v', expected '$DNAME'"
    v=$(field "$list" 'Subject Public Key Algorithm: ')
    [ "$v" = "4096-bit RSA key" ] || die "check failed: the key is '$v', expected '4096-bit RSA key'"
    [ "$(grep -cE '^[[:space:]]*SHA256:' <<<"$list" || true)" = 1 ] || die "check failed: expected one certificate in $ks"
    fp=$(sed -n 's/^[[:space:]]*SHA256: *//p' <<<"$list" | tr -d ': ' | tr 'A-F' 'a-f')
    [[ "$fp" =~ ^[0-9a-f]{64}$ ]] || die "check failed: could not read the certificate fingerprint of $ks"
    [ "$fp" = "$EXPECT" ] || die "check failed: certificate mismatch: expected $EXPECT got $fp"
    if [ "$(sed -n 's/^X //p' <<<"$out")" != 0 ] || [ "$(sed -n 's/^D //p' <<<"$out")" != "$fp" ]; then
        die "check failed: could not export the certificate of $ks"
    fi
    [ "$(sed -n 's/^P //p' <<<"$out")" = "$fp" ] || die "check failed: $pem is not the keystore's certificate"
    if [ "$(sed -n 's/^Q //p' <<<"$out")" != 0 ] || [ "$(sed -n 's/^V //p' <<<"$out")" != ok ] \
        || [ "$(sed -n 's/^M //p' <<<"$out")" != ok ]; then
        die "check failed: the private key does not match the certificate"
    fi
}


cmd_check() {
    local dir="" name="" ks pwf pem sha src pw="" out fp list v
    while [ $# -gt 0 ]; do
        case "$1" in
            --dir) [ $# -ge 2 ] || die "--dir needs a value"; dir=$2; shift 2 ;;
            --name) [ $# -ge 2 ] || die "--name needs a value"; name=$2; shift 2 ;;
            *) die "unknown argument: $1" ;;
        esac
    done
    [ -n "$dir" ] && [ -n "$name" ] || die "usage: release-key.sh check --dir DIR --name NAME"
    valid_name "$name"
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint

    STEP="check inputs"
    dir=$(realpath -e -- "$dir") || die "key directory not found"
    safe_path "$dir"
    guard_private "$dir"
    ks="$dir/$name.p12" pwf="$dir/$name.password" pem="$dir/$name.cert.pem" sha="$dir/$name.cert-sha256"
    safe_path "$ks"; safe_path "$pem"
    check_secret_file keystore "$ks"
    [ -f "$pem" ] && [ ! -L "$pem" ] || die "refused: certificate $pem is not a regular file"
    read_expect "$sha"
    if [ -e "$pwf" ] || [ -L "$pwf" ]; then
        check_secret_file "password file" "$pwf"
        [ -s "$pwf" ] || die "refused: password file $pwf is empty"
        src=$pwf
    else
        src="the terminal"
    fi
    key_image

    STEP="check key in container"
    local mounts=("$ks:/key/ks.p12:ro" "$pem:/key/cert.pem:ro")
    if [ "$src" = "the terminal" ]; then
        warn_core_pipe
        read_tty_password "Password for key '$name': " pw
        out=$(printf '%s\n' "$pw" | box check "${mounts[@]}" -- "$CHECK_SCRIPT" "$name" 2>/dev/null) \
            || { pw=; die "check container failed"; }
        pw=
    else
        out=$(box check "${mounts[@]}" -- "$CHECK_SCRIPT" "$name" < "$pwf" 2>/dev/null) || die "check container failed"
    fi

    check_results "$out" "$ks" "$src"
    SUCCESS=1
    echo "key ok: $ks"
    echo "certificate SHA-256: $fp"
    echo "DN: $DNAME"
    echo "key: 4096-bit RSA key"
}

# ---------- password-file (BR-252, BR-366) ----------

# password-file writes DIR/NAME.password for an EXISTING keystore DIR/NAME.p12 (make password-file: the upload key), so
# that make release SIGN=aab signs the Play bundle unattended. The password is typed twice, written 0600 into a staging
# directory of DIR, proven by check's own container script (it opens the keystore: one PrivateKeyEntry NAME, the DN,
# RSA 4096, the certificate NAME.cert-sha256, NAME.cert.pem that certificate, a matching private key) and only then
# linked into place (no clobber). From then on any process of this uid (and root) can read it and sign with that key.
cmd_password_file() {
    local dir="" name="" ks pwf pem sha src pw="" pw2="" out fp
    while [ $# -gt 0 ]; do
        case "$1" in
            --dir) [ $# -ge 2 ] || die "--dir needs a value"; dir=$2; shift 2 ;;
            --name) [ $# -ge 2 ] || die "--name needs a value"; name=$2; shift 2 ;;
            *) die "unknown argument: $1" ;;
        esac
    done
    [ -n "$dir" ] && [ -n "$name" ] || die "usage: release-key.sh password-file --dir DIR --name NAME"
    valid_name "$name"
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint

    STEP="check target"
    dir=$(realpath -m -- "$dir")
    check_key_dir "$dir"
    ks="$dir/$name.p12" pwf="$dir/$name.password" pem="$dir/$name.cert.pem" sha="$dir/$name.cert-sha256"
    safe_path "$ks"; safe_path "$pem"
    [ ! -e "$pwf" ] && [ ! -L "$pwf" ] || die "refused: $pwf already exists"
    [ -e "$ks" ] || [ -L "$ks" ] || die "refused: no keystore $ks (make upload-key creates one)"
    check_secret_file keystore "$ks"
    [ -f "$pem" ] && [ ! -L "$pem" ] || die "refused: certificate $pem is not a regular file"
    read_expect "$sha"
    key_image

    STEP=password
    warn_core_pipe
    read_tty_password "Password for key '$name': " pw
    valid_tty_password "$pw"
    read_tty_password "Repeat the password for key '$name': " pw2
    [ "$pw" = "$pw2" ] || { pw=; pw2=; die "refused: the two entries differ"; }
    pw2=
    STEP=staging
    STAGING=$(mktemp -d "$dir/.password.XXXXXX")
    ( set -o noclobber; printf '%s\n' "$pw" > "$STAGING/$name.password" )
    pw=
    [ "$(stat -c %a -- "$STAGING/$name.password")" = 600 ] || die "password file mode is not 0600"

    STEP="check key in container"
    src="the typed password"
    out=$(box check "$ks:/key/ks.p12:ro" "$pem:/key/cert.pem:ro" -- "$CHECK_SCRIPT" "$name" < "$STAGING/$name.password" 2>/dev/null) \
        || die "check container failed"
    check_results "$out" "$ks" "$src"

    STEP="place password file"
    ln -T -- "$STAGING/$name.password" "$pwf" || die "refused: $pwf appeared meanwhile; it is not overwritten"
    PLACED+=("$pwf")
    SUCCESS=1
    rm -rf -- "$STAGING"; STAGING=""
    echo "password file: $pwf (0600)"
    echo "it opens $ks (certificate SHA-256: $fp)"
    echo "from now on any process of this user can read it and sign with this key (README \"Where the key and the password live\")"
}

# ---------- pepk (BR-361) ----------

# pepk runs Google Play's PEPK tool (a jar from the Play Console page, foreign code holding the open key) on
# DIR/NAME.p12 in the key image by its digest, offline: --network none, a terminal for PEPK's own password prompts, and
# exactly four mounts — the keystore, the jar and Google's encryption public key read-only, a fresh staging directory
# next to OUT read-write. OUT (the encrypted key for the Play Console upload) is placed with no clobber, mode 0600, and
# must lie outside any git work tree and Syncthing folder. The arguments are the README's ("Google Play", step 2).
cmd_pepk() {
    local dir="" name="" jar="" enc="" out="" ks outdir rc
    while [ $# -gt 0 ]; do
        case "$1" in
            --dir) [ $# -ge 2 ] || die "--dir needs a value"; dir=$2; shift 2 ;;
            --name) [ $# -ge 2 ] || die "--name needs a value"; name=$2; shift 2 ;;
            --jar) [ $# -ge 2 ] || die "--jar needs a file"; jar=$2; shift 2 ;;
            --enc-key) [ $# -ge 2 ] || die "--enc-key needs a file"; enc=$2; shift 2 ;;
            --out) [ $# -ge 2 ] || die "--out needs a file"; out=$2; shift 2 ;;
            *) die "unknown argument: $1" ;;
        esac
    done
    [ -n "$dir" ] && [ -n "$name" ] && [ -n "$jar" ] && [ -n "$enc" ] && [ -n "$out" ] \
        || die "usage: release-key.sh pepk --dir DIR --name NAME --jar PEPK_JAR --enc-key ENC_KEY --out OUT.zip"
    valid_name "$name"
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint

    STEP="check inputs"
    dir=$(realpath -e -- "$dir") || die "key directory not found"
    safe_path "$dir"
    guard_private "$dir"
    ks="$dir/$name.p12"
    safe_path "$ks"
    check_secret_file keystore "$ks"
    jar=$(realpath -e -- "$jar") || die "refused: the PEPK jar not found"
    [ -f "$jar" ] || die "refused: the PEPK jar is not a regular file: $jar"
    safe_path "$jar"
    enc=$(realpath -e -- "$enc") || die "refused: the encryption public key not found"
    [ -f "$enc" ] || die "refused: the encryption public key is not a regular file: $enc"
    safe_path "$enc"
    case "$out" in *.zip) ;; *) die "refused: OUT must end with .zip: $out" ;; esac
    out=$(realpath -m -- "$out")
    safe_path "$out"
    [ ! -e "$out" ] && [ ! -L "$out" ] || die "refused: $out already exists; it is never overwritten"
    outdir=$(dirname -- "$out")
    [ -d "$outdir" ] || die "refused: the output directory does not exist: $outdir"
    guard_private "$out"
    { exec 3<>/dev/tty; } 2>/dev/null || die "refused: PEPK asks for the keystore's passwords: it needs a terminal"
    exec 3>&-
    key_image
    echo "PEPK jar: $jar"
    echo "PEPK jar SHA-256: $(sha256sum -- "$jar" | cut -d' ' -f1)"

    STEP="pepk in container"
    STAGING=$(mktemp -d "$outdir/.pepk.XXXXXX")
    rc=0
    BOX_TTY=1 box pepk "$ks:/k/key.p12:ro" "$jar:/w/pepk.jar:ro" "$enc:/w/encryption_public_key.pem:ro" "$STAGING:/out:rw" -- \
        'java -XX:-CreateCoredumpOnCrash -jar /w/pepk.jar --keystore=/k/key.p12 --alias="$1" --output=/out/out.zip --include-cert --rsa-aes-encryption --encryption-key-path=/w/encryption_public_key.pem' \
        "$name" < /dev/tty || rc=$?
    [ "$rc" = 0 ] || die "PEPK failed (exit $rc); nothing was written to $out"
    # the staging was writable by the foreign jar: a symbolic link there is never followed (chmod, -f) nor placed (ln)
    [ ! -L "$STAGING/out.zip" ] || die "refused: the PEPK output is a symbolic link, not a file; nothing was written to $out"
    [ -f "$STAGING/out.zip" ] && [ -s "$STAGING/out.zip" ] || die "PEPK wrote no output; nothing was written to $out"
    chmod 600 -- "$STAGING/out.zip"
    STEP="place output"
    ln -T -- "$STAGING/out.zip" "$out" || die "refused: $out appeared meanwhile; it is not overwritten"
    PLACED+=("$out")
    SUCCESS=1
    rm -rf -- "$STAGING"; STAGING=""
    echo "PEPK output: $out (0600): upload it in Play Console, then delete it"
}

# ---------- pin ----------

# pin the reviewed signing image for one key on this machine: tag it, then write NAME.image-id
cmd_pin() {
    local expect_file="" ref="" reviewed="" pin dir id tag old="" tmp
    while [ $# -gt 0 ]; do
        case "$1" in
            --expect) [ $# -ge 2 ] || die "--expect needs a file"; expect_file=$2; shift 2 ;;
            --image) [ $# -ge 2 ] || die "--image needs a value"; ref=$2; shift 2 ;;
            --reviewed) [ $# -ge 2 ] || die "--reviewed needs an image ID"; reviewed=$2; shift 2 ;;
            *) die "unknown argument: $1" ;;
        esac
    done
    [ -n "$expect_file" ] && [ -n "$ref" ] \
        || die "usage: release-key.sh pin --expect DIR/NAME.cert-sha256 --image IMAGE --reviewed IMAGE_ID"
    [ -n "$reviewed" ] \
        || die "refused: --reviewed IMAGE_ID is required: the ID of the image whose Dockerfile and inputs you reviewed (README \"The image pin\")"
    valid_image_id "$reviewed" || die "refused: --reviewed must be an image ID (sha256: and 64 hex digits)"
    [[ "$expect_file" == *.cert-sha256 ]] || die "refused: --expect must name NAME.cert-sha256"
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint

    STEP="check pin target"
    read_expect "$expect_file"
    expect_file=$(realpath -e -- "$expect_file")
    valid_name "$(basename -- "${expect_file%.cert-sha256}")"
    dir=$(dirname -- "$expect_file")
    safe_path "$dir"
    guard_private "$dir"
    [ "$(stat -c %u -- "$dir")" = "$(id -u)" ] || die "refused: $dir is not owned by uid $(id -u)"
    [ $((8#$(stat -c %a -- "$dir") & 8#022)) = 0 ] || die "refused: $dir is writable by group or others"
    pin=${expect_file%.cert-sha256}.image-id
    if [ -L "$pin" ] || { [ -e "$pin" ] && [ ! -f "$pin" ]; }; then die "refused: $pin is not a regular file"; fi

    STEP="resolve image"
    id=$(docker image inspect -f '{{.Id}}' "$ref" 2>/dev/null) || id=""
    valid_image_id "$id" || die "refused: image $ref not found"
    [ "$id" = "$reviewed" ] || die "refused: the image $ref is $id, not the reviewed $reviewed"

    STEP="probe image"
    IMAGE_REF=$id
    box pin -- '[ -x "$BT/apksigner" ] && [ -x "$BT/zipalign" ] && command -v jarsigner && command -v keytool && command -v unzip' \
        < /dev/null > /dev/null 2>&1 \
        || die "refused: the image $id lacks the signing tools (apksigner, zipalign, jarsigner, keytool, unzip)"

    STEP="tag image"
    # the tag comes first: a pin never names an image that docker image prune may remove
    tag="$SIGNER_REPO:${id#sha256:}"
    docker tag "$id" "$tag" >/dev/null || die "could not tag $id as $tag"

    STEP="write pin"
    if [ -f "$pin" ]; then old=$(tr -d ' \n\r\t' < "$pin"); fi
    if [ "$old" = "$id" ] && [ "$(stat -c %u -- "$pin")" = "$(id -u)" ] && [ $((8#$(stat -c %a -- "$pin") & 8#022)) = 0 ]; then
        SUCCESS=1
        echo "already pinned: $pin = $id"
    else
        tmp=$(mktemp "$dir/.pin.XXXXXX")
        STAGING=$tmp
        printf '%s\n' "$id" > "$tmp"
        chmod 644 "$tmp"
        mv -T -- "$tmp" "$pin"
        STAGING=""
        SUCCESS=1
        if [ -n "$old" ]; then echo "re-pinned: $pin: $old -> $id"; else echo "pinned: $pin = $id"; fi
    fi
    echo "tag: $tag (docker image prune keeps a tagged image)"
}

# ---------- sign ----------

cmd_sign() {
    local ks="" name="" expect_file="" pwfile="" pwtty=0 in="" out="" pw="" kind outdir rc a
    for a in "$@"; do [ "$a" != --token ] || { cmd_sign_token "$@"; return; }; done
    while [ $# -gt 0 ]; do
        case "$1" in
            --keystore) [ $# -ge 2 ] || die "--keystore needs a value"; ks=$2; shift 2 ;;
            --name) [ $# -ge 2 ] || die "--name needs a value"; name=$2; shift 2 ;;
            --expect) [ $# -ge 2 ] || die "--expect needs a file"; expect_file=$2; shift 2 ;;
            --password-file) [ $# -ge 2 ] || die "--password-file needs a file"; pwfile=$2; shift 2 ;;
            --password-tty) pwtty=1; shift ;;
            -*) die "unknown option: $1" ;;
            *) if [ -z "$in" ]; then in=$1; elif [ -z "$out" ]; then out=$1; else die "extra argument: $1"; fi; shift ;;
        esac
    done
    [ -n "$ks" ] && [ -n "$name" ] && [ -n "$expect_file" ] && [ -n "$in" ] && [ -n "$out" ] \
        || die "usage: release-key.sh sign --keystore KS --name NAME --expect FILE (--password-file F | --password-tty) IN OUT"
    if [ -n "$pwfile" ] && [ "$pwtty" = 1 ]; then die "use either --password-file or --password-tty"; fi
    if [ -z "$pwfile" ] && [ "$pwtty" != 1 ]; then die "one of --password-file or --password-tty is required"; fi
    valid_name "$name"
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint

    STEP="check inputs"
    ks=$(realpath -e -- "$ks") || die "keystore not found"
    safe_path "$ks"; guard_private "$ks"; check_secret_file keystore "$ks"
    if [ -n "$pwfile" ]; then
        pwfile=$(realpath -e -- "$pwfile") || die "password file not found"
        guard_private "$pwfile"; check_secret_file "password file" "$pwfile"
    fi
    read_expect "$expect_file"
    read_pin "$expect_file"
    in=$(realpath -e -- "$in") || die "input not found"
    [ -f "$in" ] || die "input is not a regular file: $in"
    safe_path "$in"
    kind=$(kind_of "$in")
    [ "$(kind_of "$out")" = "$kind" ] || die "refused: OUT must have the same extension as IN"
    out=$(realpath -m -- "$out")
    safe_path "$out"
    [ ! -e "$out" ] && [ ! -L "$out" ] || die "refused: $out already exists"
    outdir=$(dirname -- "$out")
    [ -d "$outdir" ] || die "output directory does not exist: $outdir"

    STEP="check input layout"
    if [ "$kind" = apk ]; then
        # an unaligned input is refused, not re-aligned: a re-aligned file is no longer the build that was made
        box precheck "$in:/in/input.apk:ro" -- '"$BT/zipalign" -c -P 16 4 /in/input.apk >/dev/null 2>&1' \
            < /dev/null 2>/dev/null || die "refused: input is not aligned (zipalign -c -P 16 4): $in"
    else
        rc=0
        box precheck "$in:/in/input.aab:ro" -- \
            'unzip -Z1 /in/input.aab > /tmp/entries || exit 4; grep -qE "^META-INF/[^/]+\.(SF|RSA|DSA|EC)$" /tmp/entries && exit 3; exit 0' \
            < /dev/null 2>/dev/null || rc=$?
        [ "$rc" != 3 ] || die "refused: bundle is already signed: $in"
        [ "$rc" = 0 ] || die "could not read the bundle: $in"
    fi

    if [ "$pwtty" = 1 ]; then
        warn_core_pipe
        read_tty_password "Password for key '$name': " pw
    fi

    STEP="sign in container"
    STAGING=$(mktemp -d "$outdir/.sign.XXXXXX")
    local script
    if [ "$kind" = apk ]; then
        script='"$BT/apksigner" -JXX:-CreateCoredumpOnCrash sign --ks /key/ks.p12 --ks-key-alias "$1" \
            --ks-pass file:/dev/stdin --alignment-preserved true --v1-signing-enabled false \
            --v2-signing-enabled true --v3-signing-enabled true --v4-signing-enabled false \
            --out /out/signed.apk /in/input.apk >/dev/null 2>&1 || exit $?'
    else
        script='jarsigner -J-XX:-CreateCoredumpOnCrash -keystore /key/ks.p12 -storetype PKCS12 \
            -storepass:file /dev/stdin -sigalg SHA256withRSA -digestalg SHA-256 \
            -signedjar /out/signed.aab /in/input.aab "$1" >/dev/null 2>&1 || exit $?'
    fi
    local mounts=("$ks:/key/ks.p12:ro" "$in:/in/input.$kind:ro" "$STAGING:/out:rw")
    rc=0
    if [ "$pwtty" = 1 ]; then
        printf '%s\n' "$pw" | box sign "${mounts[@]}" -- "$script" "$name" 2>/dev/null || rc=$?
        pw=
    else
        box sign "${mounts[@]}" -- "$script" "$name" < "$pwfile" 2>/dev/null || rc=$?
    fi
    local tool=apksigner; [ "$kind" = apk ] || tool=jarsigner
    [ "$rc" = 0 ] || die "signing failed ($tool exit $rc)"
    [ -s "$STAGING/signed.$kind" ] || die "signing produced no file"

    verify_file "$STAGING/signed.$kind" "$kind" "$EXPECT"
    chmod 644 "$STAGING/signed.$kind"
    STEP="place output"
    ln -T -- "$STAGING/signed.$kind" "$out"; PLACED+=("$out")
    SUCCESS=1
    rm -rf -- "$STAGING"; STAGING=""
    echo "signed and verified: $out"
    echo "certificate SHA-256: $GOT"
}

# ---------- the token: image ----------

# the image's RootFS layers as one JSON line
layers_of() { docker image inspect -f '{{json .RootFS.Layers}}' "$1" 2>/dev/null; }
label_of() { docker image inspect -f "{{index .Config.Labels \"$2\"}}" "$1" 2>/dev/null; }

# a check of the token tools in IMAGE_REF; prints one line per package, then "pcsc-4.4 yes|no"
TOKEN_TOOLS='[ -r /usr/lib/x86_64-linux-gnu/libykcs11.so.2 ] && [ -r /usr/lib/x86_64-linux-gnu/softhsm/libsofthsm2.so ] \
    && command -v pkcs11-tool >/dev/null && command -v python3 >/dev/null && [ -x "$BT/apksigner" ] && command -v jarsigner >/dev/null \
    && [ -r /opt/pcsc-4.4/libpcsclite.so.1 ] && [ -r /usr/lib/x86_64-linux-gnu/pkcs11-spy.so ] && [ -x /usr/local/bin/ykman ] || exit 40'

# build the token image FROM the pinned signing image of a key (the one network step besides image), check it, tag it;
# the pin of the result stays the reviewed step (pin)
cmd_token_image() {
    local expect_file="" base lb df dsha id bl il pk
    while [ $# -gt 0 ]; do
        case "$1" in
            --expect) [ $# -ge 2 ] || die "--expect needs a file"; expect_file=$2; shift 2 ;;
            *) die "unknown argument: $1" ;;
        esac
    done
    [ -n "$expect_file" ] || die "usage: release-key.sh token-image --expect DIR/NAME.cert-sha256"
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint

    STEP="token image base"
    read_expect "$expect_file"
    read_pin "$expect_file"
    base=$IMAGE_REF
    # a pinned token image is rebuilt from the signing image it was built from
    lb=$(label_of "$base" platurum.release.token-base) || lb=""
    [ "$lb" != "<no value>" ] || lb=""
    if [ -n "$lb" ]; then
        valid_image_id "$lb" || die "refused: the pinned image $base carries a malformed token-base label"
        [ "$(docker image inspect -f '{{.Id}}' "$lb" 2>/dev/null || true)" = "$lb" ] \
            || die "refused: the signing image $lb that the pinned token image was built from is not present"
        base=$lb
    fi
    df=$TOKEN_DOCKERFILE
    [ -f "$df" ] && [ ! -L "$df" ] || die "refused: $df is not a regular file"
    # a parser directive (# syntax=…) would make BuildKit fetch a frontend from a registry
    if head -n 1 -- "$df" | grep -qE '^[[:space:]]*#[[:space:]]*[A-Za-z]+[[:space:]]*='; then
        die "refused: $df starts with a parser directive"
    fi
    dsha=$(sha256sum < "$df" | cut -c1-64)

    STEP="token image build"
    STAGING=$(mktemp -d "${TMPDIR:-/tmp}/platurum-token-image.XXXXXX")
    mkdir -m 700 "$STAGING/ctx"
    TMP_TAG="$TOKEN_BASE_REPO:${base#sha256:}"
    docker tag "$base" "$TMP_TAG" >/dev/null || die "could not tag $base as $TMP_TAG"
    [ "$(docker image inspect -f '{{.Id}}' "$TMP_TAG" 2>/dev/null || true)" = "$base" ] \
        || die "refused: $TMP_TAG does not resolve to $base"
    echo "building the token image from $base (network: snapshot.debian.org only; the build log follows on stderr)"
    docker build --progress=plain --iidfile "$STAGING/iid" --build-arg "BASE=$TMP_TAG" --build-arg "BASE_ID=$base" \
        --build-arg "DOCKERFILE_SHA=$dsha" --file "$df" "$STAGING/ctx" >&2 || die "the token image build failed"
    docker rmi "$TMP_TAG" >/dev/null 2>&1 || die "could not remove the temporary tag $TMP_TAG"
    TMP_TAG=""

    STEP="token image check"
    id=$(tr -d ' \n\r\t' < "$STAGING/iid" 2>/dev/null || true)
    valid_image_id "$id" || die "refused: the build wrote no image ID (--iidfile)"
    [ "$(docker image inspect -f '{{.Id}}' "$id" 2>/dev/null || true)" = "$id" ] \
        || die "refused: the built image $id is not in the local image store (a buildx builder of another driver? docker buildx use default)"
    bl=$(layers_of "$base") || bl=""
    il=$(layers_of "$id") || il=""
    [ -n "$bl" ] && [ "${il#"${bl%]},"}" != "$il" ] || die "refused: the layers of $id do not start with those of $base"
    [ "$(label_of "$id" platurum.release.token-base || true)" = "$base" ] || die "refused: $id does not name $base as its base"
    [ "$(label_of "$id" platurum.release.token-dockerfile || true)" = "$dsha" ] \
        || die "refused: $id does not carry the sha256 of $df"
    IMAGE_REF=$id
    # P: the packages; Y: ykman's version and one sha256 over its copied CLI tree (sorted file list and contents), which
    # dpkg does not list (Dockerfile.token)
    pk=$(box tprobe -- "$TOKEN_TOOLS"'
        dpkg-query -W ykcs11 libykpiv2 opensc softhsm2 libsofthsm2 libpcsclite1 python3-ykman python3-cryptography python3-pyscard | sed "s/^/P /"
        echo "Y $(/usr/local/bin/ykman --version)"
        cd /usr/lib/python3/dist-packages/ykman/_cli
        echo "Y ykman/_cli tree sha256 $(find . -type f | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -c1-64)"' < /dev/null 2>/dev/null) \
        || die "refused: the built image $id lacks the token tools"
    docker tag "$id" "$TOKEN_REPO:${id#sha256:}" >/dev/null || die "could not tag $id"
    SUCCESS=1
    rm -rf -- "$STAGING"; STAGING=""
    echo "token image: $id (tag $TOKEN_REPO:${id#sha256:})"
    echo "built from: $base; Dockerfile.token sha256 $dsha"
    sed -n 's/^P /package: /p' <<<"$pk"
    sed -n 's/^Y //p' <<<"$pk"
    echo "review Dockerfile.token, then pin it for the key: make -C contrib/platurum/release pin KEY_NAME=$(basename -- "${expect_file%.cert-sha256}") SIGN_IMAGE=$id REVIEWED_ID=$id"
}

# ---------- the token: PIN file, import ----------

# a typed token PIN: 6 to 8 printable ASCII characters (PIV), never the factory value
valid_token_pin() {
    local LC_ALL=C
    [[ "$1" =~ ^[!-~]{6,8}$ ]] || die "refused: the token PIN must be 6 to 8 printable ASCII characters without spaces"
    [ "$1" != 123456 ] || die "refused: that is the factory PIN; change it on the token first (README \"The token\")"
}

# the token PIN file before it goes to a container: a secret file of this uid outside git and Syncthing that is the PIN
# and at most one final newline — exactly one line (a last line without a newline counts too) and that line of the PIN's
# form; read only by grep, as text (-a: GNU grep would split a binary file at a NUL), never into a variable (the signer
# presents the first line: any other form would burn a PIV try)
check_token_pin_file() {
    local f=$1 l n
    guard_private "$f"
    check_secret_file "token PIN file" "$f"
    [ -s "$f" ] || die "refused: token PIN file $f is empty"
    l=$(LC_ALL=C grep -a -c '' < "$f" || true)
    n=$(LC_ALL=C grep -a -c -x -E '[!-~]{6,8}' < "$f" || true)
    if [ "$l" != 1 ] || [ "$n" != 1 ]; then
        die "refused: token PIN file $f must hold one line of 6 to 8 printable ASCII characters (make token-pin-file)"
    fi
    if LC_ALL=C grep -qxF 123456 < "$f"; then
        die "refused: token PIN file $f holds the factory PIN; change the PIN on the token first (README \"The token\")"
    fi
}

# a key directory for a new file: outside git and Syncthing, existing, of this uid, not writable by group or others
check_key_dir() {
    local dir=$1
    safe_path "$dir"
    guard_private "$dir"
    [ -d "$dir" ] || die "refused: key directory $dir does not exist"
    [ "$(stat -c %u -- "$dir")" = "$(id -u)" ] || die "refused: $dir is not owned by uid $(id -u)"
    [ $((8#$(stat -c %a -- "$dir") & 8#022)) = 0 ] || die "refused: $dir is writable by group or others"
}

cmd_token_pin_file() {
    local dir="" name="" f tpin="" tpin2=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --dir) [ $# -ge 2 ] || die "--dir needs a value"; dir=$2; shift 2 ;;
            --name) [ $# -ge 2 ] || die "--name needs a value"; name=$2; shift 2 ;;
            *) die "unknown argument: $1" ;;
        esac
    done
    [ -n "$dir" ] && [ -n "$name" ] || die "usage: release-key.sh token-pin-file --dir DIR --name NAME"
    valid_name "$name"
    STEP="check target"
    dir=$(realpath -m -- "$dir")
    check_key_dir "$dir"
    f="$dir/$name.token-pin"
    [ ! -e "$f" ] && [ ! -L "$f" ] || die "refused: $f already exists"
    STEP="token PIN"
    warn_core_pipe
    read_tty_password "New token PIN for key '$name': " tpin
    valid_token_pin "$tpin"
    read_tty_password "Repeat the token PIN for key '$name': " tpin2
    [ "$tpin" = "$tpin2" ] || { tpin=; tpin2=; die "refused: the two entries differ"; }
    tpin2=
    STEP="write token PIN file"
    ( set -o noclobber; printf '%s\n' "$tpin" > "$f" )
    tpin=
    PLACED+=("$f")
    [ "$(stat -c %a -- "$f")" = 600 ] || die "token PIN file mode is not 0600"
    SUCCESS=1
    echo "token PIN file: $f (0600)"
}

# a >= b for dotted versions
version_ge() { [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n 1)" = "$2" ]; }

# the SHA-256 of the DER of the first certificate in a PEM file, with coreutils only (keytool -rfc ends its base64
# lines with CR LF)
pem_digest() {
    awk '/^-----BEGIN CERTIFICATE-----\r?$/ { on = 1; next } /^-----END CERTIFICATE-----\r?$/ { if (on) exit } on' "$1" \
        | tr -d '\r' | base64 -d 2>/dev/null | sha256sum | cut -c1-64
}

# ---------- the token: check and sign ----------

# a directory mounted into the token container (a real path): not HOME, not inside it, not an ancestor of it
outside_home() {   # outside_home OPTION DIR
    local h d=${2%/}
    h=$(realpath -m -- "${HOME:-/nonexistent}")
    case "$d/" in "${h%/}/"*) die "refused: $1 $2 is inside HOME" ;; esac
    case "${h%/}/" in "$d/"*) die "refused: $1 $2 contains HOME" ;; esac
}

check_pcscd_dir() {
    local d
    d=$(realpath -e -- "$1" 2>/dev/null) \
        || die "refused: no PC/SC daemon directory $1: install and start pcscd (README \"The token\")"
    [ -d "$d" ] || die "refused: --pcscd-dir $d is not a directory"
    safe_path "$d"
    [ "$(basename -- "$d")" = pcscd ] || die "refused: --pcscd-dir must be the PC/SC daemon's directory named pcscd (e.g. /run/pcscd): $d"
    outside_home --pcscd-dir "$d"
    PCSCD_DIR=$d
}

# the SoftHSM store is mounted read-write next to the PIN: never HOME or a part of it (a write there reaches the host's
# logins and shells), a key directory's rules, and files only (a socket there, e.g. the session bus of
# /run/user/UID, would be reachable from the container)
check_softhsm_dir() {
    local d
    d=$(realpath -e -- "$1" 2>/dev/null) || die "refused: SoftHSM directory $1 not found"
    [ -d "$d" ] || die "refused: --softhsm-dir $d is not a directory"
    outside_home --softhsm-dir "$d"
    check_key_dir "$d"
    [ -z "$(find "$d" -type s -print -quit 2>/dev/null || true)" ] || die "refused: --softhsm-dir $d holds a socket; a SoftHSM store holds files only"
    SOFTHSM_DIR=$d
}

# the PC/SC probe inside the token container: one SCardEstablishContext; prints the result as 8 hex digits
PCSC_PROBE='import ctypes
lib = ctypes.CDLL("libpcsclite.so.1")
f = lib.SCardEstablishContext
f.restype = ctypes.c_long
f.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_long)]
c = ctypes.c_long(0)
rv = f(2, None, None, ctypes.byref(c)) & 0xffffffff
if rv == 0:
    lib.SCardReleaseContext(c)
print("%08x" % rv)'

# the PC/SC client of a token container (ykcs11 and ykman): the image's own client (protocol 4:5), or, when pcscd
# refused that protocol, the 4:4 client through LIBPCSCLITE_DELEGATE (exported for every later process of the
# container); prints "C client rv"; exits 41 no socket, 42 polkit, 43 protocol, 44 other PC/SC, 49 no answer in 30 s.
# Needs $probe (PCSC_PROBE).
PCSC_CLIENT='    client="native 4:5"
    rv=$(timeout -k 5 30 python3 -I -c "$probe" 2>/dev/null) || rv="rc$?"
    if [ "$rv" = 8010001e ] && [ -r /opt/pcsc-4.4/libpcsclite.so.1 ]; then
        export LIBPCSCLITE_DELEGATE=/opt/pcsc-4.4/libpcsclite.so.1
        client="delegate 4:4"
        rv=$(timeout -k 5 30 python3 -I -c "$probe" 2>/dev/null) || rv="rc$?"
    fi
    echo "C $client $rv"
    case "$rv" in
        00000000) ;; 8010001d) exit 41 ;; 8010006a) exit 42 ;; 8010001e) exit 43 ;; rc124|rc137) exit 49 ;; *) exit 44 ;;
    esac
'

# the token container: ARGS mode (check|apk|aab) module expect probe. Every step before the signer runs in one block
# with fd 3 closed (one `3<&-` on the block: every process it starts, awk and sed included) and stdin never the PIN:
# /dev/null, or inside the object loop that loop's list file (its pkcs11-tool call gets /dev/null); the PIN (the
# container's stdin, kept on fd 3) reaches the signer only, and only after exactly one certificate object of the
# inserted tokens matched and its token is not at the final PIN try or locked. The signer loads the token's module
# through pkcs11-spy, whose dump (C_Login's PIN included) goes into a FIFO of this container's tmpfs, read by the
# touch-prompt reader only: it prints "TOUCH the token now (k of N) / …" to the container's stderr (fd 4, the only
# writer there; everything else of the script's stderr goes to /dev/null) when the k-th C_SignInit returned 0 — the
# signing operation that waits for the touch follows at once (N: 2 for an APK, v2 + v3; 1 for an AAB).
# Lines: C client rv | S slot flags | M slot id | W count-low | OK slot | K CKR_name | A flags-after | R exit-of-signer.
# Exits: 40 tools, 41 no socket, 42 polkit, 43 protocol, 44 other PC/SC, 45 no match, 46 several, 47 final try/locked,
# 48 module, 49 no answer in 30 s, 50 no label, 51 the prompt FIFO could not be made (the signer did not start).
TOKEN_SCRIPT='
exec 3<&0 </dev/null 4>&2 2>/dev/null
mode=$1 module=$2 expect=$3 probe=$4
{
case "$module" in
    ykcs11) MOD=/usr/lib/x86_64-linux-gnu/libykcs11.so.2 ;;
    softhsm) MOD=/usr/lib/x86_64-linux-gnu/softhsm/libsofthsm2.so
        printf "directories.tokendir = /softhsm\nobjectstore.backend = file\nlog.level = ERROR\n" > /tmp/softhsm2.conf
        export SOFTHSM2_CONF=/tmp/softhsm2.conf ;;
    *) exit 40 ;;
esac
{ [ -r "$MOD" ] && command -v pkcs11-tool && command -v python3 && [ -x "$BT/apksigner" ] && command -v jarsigner \
    && [ -r /usr/lib/x86_64-linux-gnu/pkcs11-spy.so ]; } >/dev/null 2>&1 || exit 40
if [ "$module" = ykcs11 ]; then
'"$PCSC_CLIENT"'fi
flags_of() { awk -v s="$1" '"'"'/^Slot [0-9]+ \(0x[0-9a-f]+\)/ { c = $3; gsub(/[():]/, "", c) } /^  token flags *: / && c == s { sub(/^  token flags *: /, ""); print; exit }'"'"' "$2"; }
# a flag by its pkcs11-tool name (recorded from opensc 0.26.1) or by its bit in "other flags=0x…"
has_flag() {
    local name=$2 bit=$3 o
    case ", $1," in *", $name,"*) return 0 ;; esac
    o=$(sed -n "s/.*other flags=0x\([0-9a-f]*\).*/\1/p" <<<"$1")
    [ -n "$o" ] && [ $(( 16#$o & bit )) != 0 ]
}
rc=0; L=$(timeout -k 5 30 pkcs11-tool --module "$MOD" -L 2>/dev/null) || rc=$?
case "$rc" in 0) ;; 124|137) exit 49 ;; *) exit 48 ;; esac
printf "%s\n" "$L" > /tmp/L1
n=0 mslot="" mlabel=""
for slot in $(awk '"'"'/^Slot [0-9]+ \(0x[0-9a-f]+\)/ { c = $3; gsub(/[():]/, "", c) } /^  token flags *: / && c != "" { print c; c = "" }'"'"' /tmp/L1); do
    echo "S $slot $(flags_of "$slot" /tmp/L1)"
    O=$(timeout -k 5 30 pkcs11-tool --module "$MOD" --slot "$slot" -O --type cert 2>/dev/null) || { rc=$?; [ "$rc" != 124 ] && [ "$rc" != 137 ] || exit 49; O=""; }
    printf "%s\n" "$O" | awk '"'"'/^Certificate Object/ { if (have) print id "\t" label; have = 1; id = ""; label = "" }
        /^  label: / { sub(/^  label: */, ""); label = $0 } /^  ID: / { sub(/^  ID: */, ""); id = $0 }
        END { if (have) print id "\t" label }'"'"' > /tmp/objs
    while IFS=$'"'\t'"' read -r id label; do
        [[ "$id" =~ ^[0-9a-f]+$ ]] || continue
        rm -f /tmp/c.der
        rc=0; timeout -k 5 30 pkcs11-tool --module "$MOD" --slot "$slot" --read-object --type cert --id "$id" -o /tmp/c.der \
            >/dev/null 2>&1 </dev/null || rc=$?
        [ "$rc" != 124 ] && [ "$rc" != 137 ] || exit 49
        [ -s /tmp/c.der ] || continue
        if [ "$(sha256sum < /tmp/c.der | cut -c1-64)" = "$expect" ]; then
            n=$((n + 1)); mslot=$slot; mlabel=$label; echo "M $slot $id"
        fi
    done < /tmp/objs
done
[ "$n" -ge 1 ] || exit 45
[ "$n" = 1 ] || exit 46
fl=$(flags_of "$mslot" /tmp/L1)
if has_flag "$fl" "final user PIN try" $((0x20000)) || has_flag "$fl" "user PIN locked" $((0x40000)); then exit 47; fi
if has_flag "$fl" "user PIN count low" $((0x10000)); then echo "W count-low"; fi
[ -n "$mlabel" ] || exit 50
echo "OK $mslot"
[ "$mode" != check ] || exit 0
# SunPKCS11 is given the slot by its INDEX in C_GetSlotList (slotListIndex), never by its id (slot =): with an id it
# skips C_GetSlotList, and ykcs11 (YubiKey) learns its slots only in that call, so C_OpenSession on an id it has not
# listed answers CKR_SLOT_ID_INVALID (02.12.2026, the first release with a real token; the fixed ids of SoftHSM hid it).
# pkcs11-tool -L prints each slot as "Slot <index> (0x<id>)", in C_GetSlotList(FALSE) order, which SunPKCS11 also takes.
idx=$(awk -v s="$mslot" '"'"'/^Slot [0-9]+ \(0x[0-9a-f]+\)/ { c = $3; gsub(/[():]/, "", c); if (c == s) { print $2; exit } }'"'"' /tmp/L1)
[[ "$idx" =~ ^[0-9]+$ ]] || exit 53
printf "name = platurum\nlibrary = %s\nslotListIndex = %d\n" /usr/lib/x86_64-linux-gnu/pkcs11-spy.so "$idx" > /tmp/p11.cfg
printf "security.provider.13=SunPKCS11 /tmp/p11.cfg\n" > /tmp/p11.security
mkfifo /tmp/spy.fifo || exit 51
} 3<&-
if [ "$mode" = apk ]; then N=2; else N=1; fi
# the touch-prompt reader: opened on the FIFO before the signer (the spy blocks in fopen until a reader exists); a
# header line "<n>: C_<name>" starts a call, "Returned:  0 …" ends it with success
{
    k=0 f=""
    while IFS= read -r l; do
        if [[ "$l" =~ ^[0-9]+:\ C_ ]]; then
            if [[ "$l" =~ ^[0-9]+:\ C_SignInit$ ]]; then f=1; else f=""; fi
        elif [[ "$l" =~ ^Returned:\ +0\  ]]; then
            if [ -n "$f" ]; then
                k=$((k + 1))
                printf "TOUCH the token now (%d of %d) / Коснитесь токена (%d из %d)\n" "$k" "$N" "$k" "$N" >&4
            fi
            f=""
        elif [[ "$l" =~ ^Returned: ]]; then
            f=""
        fi
    done
} < /tmp/spy.fifo 3<&- &
rp=$!
rc=0
export PKCS11SPY="$MOD" PKCS11SPY_OUTPUT=/tmp/spy.fifo
if [ "$mode" = apk ]; then
    timeout -k 5 300 "$BT/apksigner" -JXX:-CreateCoredumpOnCrash -JDjava.security.properties=/tmp/p11.security sign \
        --ks NONE --ks-type PKCS11 --ks-provider-name SunPKCS11-platurum --ks-key-alias "$mlabel" --ks-pass file:/dev/fd/3 \
        --alignment-preserved true --v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true \
        --v4-signing-enabled false --out /out/signed.apk /in/input.apk > /tmp/sig.out 2>&1 || rc=$?
else
    timeout -k 5 300 jarsigner -J-XX:-CreateCoredumpOnCrash -J-Djava.security.properties=/tmp/p11.security \
        -keystore NONE -storetype PKCS11 -providerName SunPKCS11-platurum -storepass:file /dev/fd/3 \
        -sigalg SHA256withRSA -digestalg SHA-256 -signedjar /out/signed.aab /in/input.aab "$mlabel" > /tmp/sig.out 2>&1 || rc=$?
fi
exec 3<&-
unset PKCS11SPY PKCS11SPY_OUTPUT
# a reader still blocked in open (the signer never loaded the module) gets a writer and EOF; never blocks itself
exec 5<>/tmp/spy.fifo; exec 5<&-
i=0
while kill -0 "$rp" 2>/dev/null && [ "$i" -lt 50 ]; do sleep 0.1; i=$((i + 1)); done
kill "$rp" 2>/dev/null || true; wait "$rp" 2>/dev/null || true
# the PKCS#11 error names of the signer, never from a pkcs11-spy hex-dump line ("    <8 hex digits>  …"): the spy
# writes its dump here only when it could not open the FIFO, and its dump of C_Login holds the PIN
{ grep -vE "^    [0-9A-F]{8}  " /tmp/sig.out | grep -oE "CKR_[A-Z_]+" || true; } | sort -u | sed "s/^/K /"
if [ "$rc" != 0 ]; then
    rc2=0; L=$(timeout -k 5 30 pkcs11-tool --module "$MOD" -L 2>/dev/null) || rc2=$?
    printf "%s\n" "$L" > /tmp/L2
    echo "A $(flags_of "$mslot" /tmp/L2)"
fi
echo "R $rc"'

# the token options of token-check and sign --token
parse_token_option() {   # sets MODULE / PCSCD_DIR / SOFTHSM_DIR; returns 1 when $1 is not a token option
    case "$1" in
        --module) [ $# -ge 2 ] || die "--module needs ykcs11 or softhsm"
            case "$2" in ykcs11|softhsm) MODULE=$2 ;; *) die "refused: --module must be ykcs11 or softhsm" ;; esac ;;
        --pcscd-dir) [ $# -ge 2 ] || die "--pcscd-dir needs a directory"; PCSCD_DIR=$2 ;;
        --softhsm-dir) [ $# -ge 2 ] || die "--softhsm-dir needs a directory"; SOFTHSM_DIR=$2 ;;
        *) return 1 ;;
    esac
}

# the mount of the token's module for box
TOKEN_MOUNT=""
# the one form of line that passes from a signing container's stderr to the terminal (TOKEN_SCRIPT's prompt reader)
TOUCH_FORM='^TOUCH the token now \([0-9]+ of [12]\) / Коснитесь токена \([0-9]+ из [12]\)$'
token_setup() {
    if [ "$MODULE" = softhsm ]; then
        [ -n "$SOFTHSM_DIR" ] || die "refused: --module softhsm needs --softhsm-dir DIR"
        check_softhsm_dir "$SOFTHSM_DIR"
        TOKEN_MOUNT="$SOFTHSM_DIR:/softhsm:rw"
    else
        [ -z "$SOFTHSM_DIR" ] || die "refused: --softhsm-dir is for --module softhsm"
        check_pcscd_dir "$PCSCD_DIR"
        TOKEN_MOUNT="$PCSCD_DIR:/run/pcscd:ro"
    fi
}

# the pinned image must be a token image of this checkout's Dockerfile.token
token_image_current() {
    local dsha lsha
    dsha=$(sha256sum < "$TOKEN_DOCKERFILE" | cut -c1-64)
    lsha=$(label_of "$IMAGE_REF" platurum.release.token-dockerfile || true)
    [ "$lsha" = "$dsha" ] || die "refused: the pinned image $IMAGE_REF is not a token image of this Dockerfile.token: build one (make token-image) and pin it (README \"The token\")"
}

# the host's reading of the token container's lines and exit code; dies with the cause
token_result() {   # token_result EXIT OUTPUT
    local rc=$1 out=$2 c
    c=$(sed -n 's/^C //p' <<<"$out")
    [ -z "$c" ] || echo "PC/SC client: ${c% *} (EstablishContext ${c##* })"
    case "$rc" in
        0) ;;
        40) die "refused: the pinned image $IMAGE_REF lacks the token tools: build the token image (make token-image) and pin it (README \"The token\")" ;;
        41) die "refused: no PC/SC daemon answers in $PCSCD_DIR (no socket): install and start pcscd (README \"The token\")" ;;
        42) die "refused: pcscd refused this process (polkit, 0x8010006a): install the polkit rule (README \"The token\")" ;;
        43) die "refused: pcscd refused both PC/SC protocols of the image (0x8010001e) (README \"The token\")" ;;
        44) die "refused: PC/SC error ${c##* } (README \"The token\")" ;;
        45) die "refused: no inserted token holds the certificate $EXPECT: insert the token" ;;
        46) die "refused: the certificate $EXPECT is in more than one place (several tokens or objects): leave one token inserted" ;;
        47) die "refused: the token reports the final PIN try or a locked PIN; the PIN is not presented (README \"The token\", a locked token)" ;;
        48) die "refused: the PKCS#11 module could not list the tokens" ;;
        49) die "refused: the PC/SC daemon or the token did not answer within 30 s (README \"The token\")" ;;
        50) die "refused: the certificate object on the token has no label (the key is named by it)" ;;
        51) die "refused: the token container could not prepare the touch prompt (mkfifo); nothing was signed" ;;
        53) die "refused: the token's slot was not found in the PKCS#11 slot list (pkcs11-tool -L); nothing was signed" ;;
        *) die "token container failed (exit $rc)" ;;
    esac
    if grep -qx 'W count-low' <<<"$out"; then
        echo "release-key: WARNING: the token reports a wrong PIN entered before (PIN count low); check the token PIN file and the tries left (make -C contrib/platurum/release token-piv-info) before the next run" >&2
    fi
}

cmd_token_check() {
    local expect_file="" out rc
    while [ $# -gt 0 ]; do
        if parse_token_option "$@"; then shift 2; continue; fi
        case "$1" in
            --expect) [ $# -ge 2 ] || die "--expect needs a file"; expect_file=$2; shift 2 ;;
            *) die "unknown argument: $1" ;;
        esac
    done
    [ -n "$expect_file" ] || die "usage: release-key.sh token-check --expect DIR/NAME.cert-sha256 [--module ykcs11|softhsm] [--pcscd-dir DIR] [--softhsm-dir DIR]"
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint
    STEP="check inputs"
    read_expect "$expect_file"
    read_pin "$expect_file"
    token_image_current
    token_setup
    STEP="token check in container"
    rc=0
    out=$(box tcheck "$TOKEN_MOUNT" -- "$TOKEN_SCRIPT" check "$MODULE" "$EXPECT" "$PCSC_PROBE" < /dev/null 2>/dev/null) || rc=$?
    token_result "$rc" "$out"
    SUCCESS=1
    echo "token ok: slot $(sed -n 's/^OK //p' <<<"$out") holds the certificate SHA-256 $EXPECT (no PIN was used)"
}

cmd_sign_token() {
    local expect_file="" pinfile="" in="" out="" kind outdir rc res tool
    while [ $# -gt 0 ]; do
        if parse_token_option "$@"; then shift 2; continue; fi
        case "$1" in
            --token) shift ;;
            --expect) [ $# -ge 2 ] || die "--expect needs a file"; expect_file=$2; shift 2 ;;
            --pin-file) [ $# -ge 2 ] || die "--pin-file needs a file"; pinfile=$2; shift 2 ;;
            --keystore|--name|--password-file|--password-tty) die "refused: $1 is not used with --token" ;;
            -*) die "unknown option: $1" ;;
            *) if [ -z "$in" ]; then in=$1; elif [ -z "$out" ]; then out=$1; else die "extra argument: $1"; fi; shift ;;
        esac
    done
    [ -n "$expect_file" ] && [ -n "$pinfile" ] && [ -n "$in" ] && [ -n "$out" ] \
        || die "usage: release-key.sh sign --token --expect FILE --pin-file PIN_FILE [--module ykcs11|softhsm] [--pcscd-dir DIR] [--softhsm-dir DIR] IN OUT"
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint

    STEP="check inputs"
    pinfile=$(realpath -e -- "$pinfile") || die "token PIN file not found"
    safe_path "$pinfile"
    check_token_pin_file "$pinfile"
    read_expect "$expect_file"
    read_pin "$expect_file"
    token_image_current
    token_setup
    in=$(realpath -e -- "$in") || die "input not found"
    [ -f "$in" ] || die "input is not a regular file: $in"
    safe_path "$in"
    kind=$(kind_of "$in")
    [ "$(kind_of "$out")" = "$kind" ] || die "refused: OUT must have the same extension as IN"
    out=$(realpath -m -- "$out")
    safe_path "$out"
    [ ! -e "$out" ] && [ ! -L "$out" ] || die "refused: $out already exists"
    outdir=$(dirname -- "$out")
    [ -d "$outdir" ] || die "output directory does not exist: $outdir"

    STEP="check input layout"
    if [ "$kind" = apk ]; then
        box precheck "$in:/in/input.apk:ro" -- '"$BT/zipalign" -c -P 16 4 /in/input.apk >/dev/null 2>&1' \
            < /dev/null 2>/dev/null || die "refused: input is not aligned (zipalign -c -P 16 4): $in"
    else
        rc=0
        box precheck "$in:/in/input.aab:ro" -- \
            'unzip -Z1 /in/input.aab > /tmp/entries || exit 4; grep -qE "^META-INF/[^/]+\.(SF|RSA|DSA|EC)$" /tmp/entries && exit 3; exit 0' \
            < /dev/null 2>/dev/null || rc=$?
        [ "$rc" != 3 ] || die "refused: bundle is already signed: $in"
        [ "$rc" = 0 ] || die "could not read the bundle: $in"
    fi

    STEP="sign with the token in container"
    [ "$MODULE" != ykcs11 ] || echo "touch the token when it flashes"
    STAGING=$(mktemp -d "$outdir/.sign.XXXXXX")
    rc=0
    # the container's stderr carries only the touch prompts; a second whitelist here passes nothing else to the terminal,
    # and the result waits for it
    local gp
    exec 6> >(LC_ALL=C grep --line-buffered -xE "$TOUCH_FORM" >&2 || true)
    gp=$!
    res=$(box tsign "$in:/in/input.$kind:ro" "$STAGING:/out:rw" "$TOKEN_MOUNT" -- \
        "$TOKEN_SCRIPT" "$kind" "$MODULE" "$EXPECT" "$PCSC_PROBE" < "$pinfile" 2>&6) || rc=$?
    exec 6>&-
    wait "$gp" || true
    token_result "$rc" "$res"
    tool=apksigner; [ "$kind" = apk ] || tool=jarsigner
    rc=$(sed -n 's/^R //p' <<<"$res")
    if [ "$rc" != 0 ]; then
        # the PIN was refused: a PKCS#11 PIN code in the output, or a PIN flag the token did not report before the run
        local after; after=$(sed -n 's/^A //p' <<<"$res")
        if grep -qxE 'K CKR_PIN_(INCORRECT|LEN_RANGE|LOCKED|EXPIRED)' <<<"$res" \
            || grep -qE 'final user PIN try|user PIN locked' <<<"$after" \
            || { ! grep -qx 'W count-low' <<<"$res" && grep -q 'user PIN count low' <<<"$after"; }; then
            die_code 3 "the token refused the PIN in $pinfile: one try used, not retried; check the tries left (make -C contrib/platurum/release token-piv-info), then remove that file and write it anew (make token-pin-file) before the next run"
        fi
        die "signing failed ($tool exit $rc)$(sed -n 's/^K / /p' <<<"$res" | tr -d '\n')"
    fi
    [ -s "$STAGING/signed.$kind" ] || die "signing produced no file"
    verify_file "$STAGING/signed.$kind" "$kind" "$EXPECT"
    chmod 644 "$STAGING/signed.$kind"
    STEP="place output"
    ln -T -- "$STAGING/signed.$kind" "$out"; PLACED+=("$out")
    SUCCESS=1
    rm -rf -- "$STAGING"; STAGING=""
    echo "signed with the token and verified: $out"
    echo "certificate SHA-256: $GOT"
}

# ---------- the token: ykman in the token image (import, the owner's ykman operations), the polkit rule ----------

# Every ykman of this script runs in a container of the pinned token image: --network none, the host's pcscd socket
# directory read-only, for the import the key's certificate and (only when the key is written) its keystore
# read-only; nothing else. ykman asks for every secret itself, on the container's terminal (docker run -t, standard
# input /dev/tty); no secret option is ever passed.

# the container side shared by the ykman scripts: one inserted token, the three-way reading of slot 9c
YK_LIB='
Y=/usr/local/bin/ykman
NOKEY="ERROR: No key stored in slot 9C (SIGNATURE)."
NOCERT="ERROR: No certificate found."
# S = the serial of the one inserted YubiKey; prints "N count"; exits 49 no answer, 52 could not list (ykman prints an
# ERROR line and exits 0 when PC/SC fails), 53 not exactly one, 54 an unexpected serial
one_token() {
    local out rc=0 n
    out=$(timeout -k 5 30 "$Y" list --serials 2>/tmp/list.err </dev/null) || rc=$?
    [ "$rc" != 124 ] && [ "$rc" != 137 ] || exit 49
    if [ "$rc" != 0 ] || grep -q "^ERROR: " /tmp/list.err; then exit 52; fi
    n=$(grep -c . <<<"$out" || true)
    echo "N $n"
    [ "$n" = 1 ] || exit 53
    S=$(tr -d " \r\t" <<<"$out")
    [[ "$S" =~ ^[0-9]{1,12}$ ]] || exit 54
}
# rd FILE NOTFOUND ARGS...: one read of slot 9c; prints PRESENT (exit 0), ABSENT (the not-found line is one of its
# stderr lines) or UNREADABLE (anything else, a timeout included)
rd() {
    local f=$1 nf=$2 rc=0
    shift 2
    timeout -k 5 30 "$Y" -d "$S" "$@" > "$f" 2>/tmp/rd.err </dev/null || rc=$?
    if [ "$rc" = 0 ]; then echo PRESENT
    elif [ "$rc" != 124 ] && [ "$rc" != 137 ] && grep -qxF -- "$nf" /tmp/rd.err; then echo ABSENT
    else echo UNREADABLE; fi
}
# KS (the key) and CS (the certificate) of slot 9c
slot_state() {
    KS=$(rd /tmp/keyinfo "$NOKEY" piv keys info 9c)
    CS=$(rd /tmp/cert.der "$NOCERT" piv certificates export -F der 9c -)
}
pol() { sed -n "s/^$1: *//p" /tmp/keyinfo | head -n 1; }
spki_of_cert() { openssl x509 -in "$1" -pubkey -noout | openssl pkey -pubin -outform DER | sha256sum | cut -c1-64; }
'

# the import check (no secret exists yet; output parsed by the host): ARGS probe name expect ykman-min.
# Lines: C client rv | V ykman version | N tokens | SER serial | F firmware | K key | E certificate (PRESENT, ABSENT,
# UNREADABLE) | P PIN policy | T touch policy | D certificate digest | M match|differ (the key without a certificate
# against the certificate's public key). Exits: as PCSC_CLIENT and one_token, 55 ykman info failed, 56 slot 9c
# unreadable, 57 ykman older than the minimum.
YK_PROBE='
exec </dev/null
probe=$1 name=$2 expect=$3 min=$4
'"$PCSC_CLIENT"'
v=$(timeout -k 5 30 "$Y" --version 2>/dev/null | sed -n "s/^YubiKey Manager (ykman) version: *\([0-9][0-9.]*\).*\$/\1/p" | head -n 1) || true
echo "V $v"
[ -n "$v" ] || exit 57
[ "$(printf "%s\n%s\n" "$min" "$v" | sort -V | head -n 1)" = "$min" ] || exit 57
one_token
echo "SER $S"
rc=0; info=$(timeout -k 5 30 "$Y" -d "$S" info 2>/dev/null) || rc=$?
[ "$rc" = 0 ] || exit 55
echo "F $(sed -n "s/^Firmware version: *\([0-9][0-9.]*\).*\$/\1/p" <<<"$info" | head -n 1)"
slot_state
echo "K $KS"
echo "E $CS"
[ "$KS" != UNREADABLE ] && [ "$CS" != UNREADABLE ] || exit 56
if [ "$KS" = PRESENT ]; then echo "P $(pol "PIN required for use")"; echo "T $(pol "Touch required for use")"; fi
if [ "$CS" = PRESENT ]; then echo "D $(sha256sum < /tmp/cert.der | cut -c1-64)"; fi
if [ "$KS" = PRESENT ] && [ "$CS" = ABSENT ]; then
    [ "$(rd /tmp/pub.der "$NOKEY" piv keys export -F der 9c -)" = PRESENT ] || exit 56
    if [ "$(sha256sum < /tmp/pub.der | cut -c1-64)" = "$(spki_of_cert "/key/$name.cert.pem")" ]; then echo "M match"; else echo "M differ"; fi
fi
exit 0'

# the import itself, on the container's terminal: ARGS probe name expect serial action (import: key and certificate;
# resume: the certificate only). Re-checks the token and the slot first. Exits: 56 unreadable, 60 the token or the
# slot changed since the check, 61 a failure left the slot empty, 62 it left the key without the certificate,
# 63 the certificate read back is another, 64 the policies read back are not ONCE and ALWAYS, 65 the state after a
# failure is unknown.
YK_IMPORT='
probe=$1 name=$2 expect=$3 serial=$4 action=$5
{
'"$PCSC_CLIENT"'} > /dev/null
one_token > /dev/null
[ "$S" = "$serial" ] || exit 60
slot_state
[ "$KS" != UNREADABLE ] && [ "$CS" != UNREADABLE ] || exit 56
case "$action/$KS/$CS" in import/ABSENT/ABSENT|resume/PRESENT/ABSENT) ;; *) exit 60 ;; esac
after() {
    slot_state
    if [ "$KS" = UNREADABLE ] || [ "$CS" = UNREADABLE ]; then exit 65; fi
    case "$KS/$CS" in ABSENT/ABSENT) exit 61 ;; PRESENT/ABSENT) exit 62 ;; *) exit 65 ;; esac
}
if [ "$action" = import ]; then
    echo "ykman asks for the keystore password, then for the management key or the PIN"
    timeout --foreground -k 5 600 "$Y" -d "$S" piv keys import --pin-policy once --touch-policy always 9c "/key/$name.p12" || after
fi
echo "importing $name.cert.pem into slot 9c: ykman checks it against the key (the PIN, then a touch)"
echo "TOUCH the token after the PIN (1 of 1) / Коснитесь токена после PIN (1 из 1)"
timeout --foreground -k 5 600 "$Y" -d "$S" piv certificates import --verify 9c "/key/$name.cert.pem" || after
c=$(rd /tmp/cert.der "$NOCERT" piv certificates export -F der 9c -)
case "$c" in PRESENT) ;; ABSENT) after ;; *) exit 65 ;; esac
got=$(sha256sum < /tmp/cert.der | cut -c1-64)
if [ "$got" != "$expect" ]; then echo "release-key: certificate mismatch in slot 9c: expected $expect got $got"; exit 63; fi
[ "$(rd /tmp/keyinfo "$NOKEY" piv keys info 9c)" = PRESENT ] || exit 65
p=$(pol "PIN required for use"); t=$(pol "Touch required for use")
if [ "$p" != ONCE ] || [ "$t" != ALWAYS ]; then echo "release-key: slot 9c: PIN policy $p, touch policy $t (expected ONCE and ALWAYS)"; exit 64; fi
exit 0'

# the owner's ykman operations: ARGS probe op expect name. Each needs exactly one inserted token. Exits: as one_token,
# 56 unreadable, 58 nothing in slot 9c (slot-clear, cert-export), 59 slot 9c is not this key's, 70 ykman failed,
# 71 not confirmed, 74 slot 9c not empty after the deletes.
YK_OPS='
probe=$1 op=$2 expect=$3 name=$4
{
'"$PCSC_CLIENT"'} > /dev/null
run() { timeout --foreground -k 5 600 "$Y" -d "$S" "$@" || exit 70; }
if [ "$op" = info ]; then
    timeout -k 5 30 "$Y" --version </dev/null || exit 70
    timeout -k 5 30 "$Y" list </dev/null || exit 70
fi
one_token > /dev/null
case "$op" in
    info) run info ;;
    piv-info) run piv info ;;
    change-pin) run piv access change-pin ;;
    change-puk) run piv access change-puk ;;
    change-management-key) run piv access change-management-key --generate --protect ;;
    unblock-pin) run piv access unblock-pin ;;
    cert-export)
        c=$(rd /tmp/c.pem "$NOCERT" piv certificates export 9c -)
        case "$c" in PRESENT) cat /tmp/c.pem ;; ABSENT) exit 58 ;; *) exit 56 ;; esac ;;
    piv-reset)
        timeout -k 5 30 "$Y" -d "$S" piv info </dev/null || true
        c=$(rd /tmp/cert.der "$NOCERT" piv certificates export -F der 9c -)
        if [ "$c" = PRESENT ] && [ "$(sha256sum < /tmp/cert.der | cut -c1-64)" = "$expect" ]; then
            echo "slot 9c holds the developer key ($name, certificate SHA-256 $expect): the reset erases it, the PIN, the PUK and the management key on THIS token"
        fi
        run piv reset ;;
    slot-clear)
        slot_state
        [ "$KS" != UNREADABLE ] && [ "$CS" != UNREADABLE ] || exit 56
        [ "$KS/$CS" != ABSENT/ABSENT ] || exit 58
        ours=""
        if [ "$CS" = PRESENT ]; then
            if [ "$(sha256sum < /tmp/cert.der | cut -c1-64)" = "$expect" ]; then ours="certificate SHA-256 $expect"; fi
            # a key beside it is ours only when its public key is the one of the certificate (a key written into
            # slot 9c later leaves the certificate there)
            if [ -n "$ours" ] && [ "$KS" = PRESENT ]; then
                [ "$(rd /tmp/pub.der "$NOKEY" piv keys export -F der 9c -)" = PRESENT ] || exit 56
                [ "$(sha256sum < /tmp/pub.der | cut -c1-64)" = "$(spki_of_cert "/key/$name.cert.pem")" ] || ours=""
            fi
        else
            [ "$(rd /tmp/pub.der "$NOKEY" piv keys export -F der 9c -)" = PRESENT ] || exit 56
            if [ "$(sha256sum < /tmp/pub.der | cut -c1-64)" = "$(spki_of_cert "/key/$name.cert.pem")" ]; then ours="the key of $name.cert.pem, no certificate"; fi
        fi
        [ -n "$ours" ] || exit 59
        pp=""
        if [ "$KS" = PRESENT ]; then pp=", PIN policy $(pol "PIN required for use"), touch policy $(pol "Touch required for use")"; fi
        echo "slot 9c holds the developer key ($ours$pp)"
        printf "Delete the key and the certificate of slot 9c on this token? [y/N] "
        a=""; IFS= read -r a < /dev/tty || a=""
        [ "$a" = y ] || exit 71
        if [ "$CS" = PRESENT ]; then run piv certificates delete 9c; fi
        if [ "$KS" = PRESENT ]; then run piv keys delete 9c; fi
        slot_state
        [ "$KS/$CS" = ABSENT/ABSENT ] || exit 74
        echo "slot 9c is empty" ;;
    *) exit 40 ;;
esac
exit 0'

# the host's reading of a ykman container's exit code; dies with the cause (EXTRA: the count for 53, the version for 57)
yk_fail() {   # yk_fail EXIT [EXTRA]
    case "$1" in
        40) die "refused: the pinned image $IMAGE_REF lacks the token tools: build the token image (make token-image) and pin it (README \"The token\")" ;;
        41|42|43|49) token_result "$1" "" ;;
        44) die "refused: PC/SC error (README \"The token\")" ;;
        52) die "refused: ykman could not list the tokens (PC/SC): check pcscd and the reader, then run again" ;;
        53) die "refused: insert exactly one YubiKey${2:+ (found $2)}" ;;
        54) die "refused: unexpected YubiKey serial" ;;
        55) die "refused: ykman could not read the token's information (ykman info)" ;;
        56) die "refused: slot 9c of the token could not be read: nothing was written; check the token and run again" ;;
        57) die "refused: ykman${2:+ $2} is older than $YKMAN_MIN (RSA 4096 needs it): rebuild the token image (make token-image) and pin it (README \"The token\")" ;;
        58) die "refused: slot 9c holds nothing to clear or export" ;;
        59) die "refused: slot 9c does not hold the developer key of this certificate: nothing was deleted" ;;
        60) die "refused: the token changed since the check (another token, or slot 9c changed): nothing was written; run make -C contrib/platurum/release token-import again" ;;
        61) die "the key was not imported: slot 9c is still empty; run make -C contrib/platurum/release token-import again" ;;
        62) die "the key is in slot 9c, its certificate is not (ykman stopped at the certificate): run make -C contrib/platurum/release token-import again; it adds the certificate after checking the key" ;;
        63) die "certificate mismatch in slot 9c (the line above)" ;;
        64) die "slot 9c does not have PIN policy once and touch policy always (the line above): clear the slot (make -C contrib/platurum/release token-slot-clear), then import again" ;;
        65) die "the state of slot 9c after the failure is unknown: run make -C contrib/platurum/release token-import again; its check reads the slot without a PIN" ;;
        70) die "ykman did not succeed (its message is above)" ;;
        71) die "nothing was deleted (not confirmed)" ;;
        74) die "slot 9c is not empty after the deletes: run make -C contrib/platurum/release token-slot-clear again" ;;
        *) die "token container failed (exit $1)" ;;
    esac
}

# import DIR/NAME.p12 into slot 9c of the one inserted YubiKey (BR-236: a key of this certificate left without it by an
# earlier import gets the certificate only)
cmd_token_import() {
    local dir="" name="" ks pem sha out rc c v n s fw k e p t m action mounts
    while [ $# -gt 0 ]; do
        case "$1" in
            --dir) [ $# -ge 2 ] || die "--dir needs a value"; dir=$2; shift 2 ;;
            --name) [ $# -ge 2 ] || die "--name needs a value"; name=$2; shift 2 ;;
            --pcscd-dir) [ $# -ge 2 ] || die "--pcscd-dir needs a directory"; PCSCD_DIR=$2; shift 2 ;;
            *) die "unknown argument: $1" ;;
        esac
    done
    [ -n "$dir" ] && [ -n "$name" ] || die "usage: release-key.sh token-import --dir DIR --name NAME [--pcscd-dir DIR]"
    valid_name "$name"
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint
    STEP="check inputs"
    dir=$(realpath -e -- "$dir") || die "key directory not found"
    safe_path "$dir"
    guard_private "$dir"
    ks="$dir/$name.p12" pem="$dir/$name.cert.pem" sha="$dir/$name.cert-sha256"
    check_secret_file keystore "$ks"
    [ -f "$pem" ] && [ ! -L "$pem" ] || die "refused: certificate $pem is not a regular file"
    read_expect "$sha"
    [ "$(pem_digest "$pem")" = "$EXPECT" ] || die "refused: $pem is not the certificate of $sha"
    { exec 3<>/dev/tty; } 2>/dev/null || die "refused: token-import needs a terminal (ykman asks for the secrets)"
    exec 3>&-
    read_pin "$sha"
    token_image_current
    check_pcscd_dir "$PCSCD_DIR"

    STEP="token check in container"
    rc=0
    out=$(box typrobe "$pem:/key/$name.cert.pem:ro" "$PCSCD_DIR:/run/pcscd:ro" -- "$YK_LIB$YK_PROBE" \
        "$PCSC_PROBE" "$name" "$EXPECT" "$YKMAN_MIN" < /dev/null 2>/dev/null) || rc=$?
    c=$(sed -n 's/^C //p' <<<"$out")
    [ -z "$c" ] || echo "PC/SC client: ${c% *} (EstablishContext ${c##* })"
    v=$(field "$out" 'V ') n=$(field "$out" 'N ') s=$(field "$out" 'SER ')
    case "$rc" in
        0) ;;
        44) die "refused: PC/SC error ${c##* } (README \"The token\")" ;;
        53) yk_fail 53 "$n" ;;
        55) die "refused: ykman -d $s info failed" ;;
        57) yk_fail 57 "$v" ;;
        *) yk_fail "$rc" ;;
    esac
    fw=$(field "$out" 'F ')
    [ -n "$fw" ] || die "refused: could not read the firmware version of YubiKey $s"
    version_ge "$fw" "$FIRMWARE_MIN" || die "refused: YubiKey $s has firmware $fw; RSA 4096 in PIV needs $FIRMWARE_MIN or newer"
    k=$(field "$out" 'K ') e=$(field "$out" 'E ')
    [ "$e" != PRESENT ] || die "refused: slot 9c of YubiKey $s is occupied; import only into an empty slot (README \"The token\")"
    if [ "$k" = ABSENT ] && [ "$e" = ABSENT ]; then
        action=import
    elif [ "$k" = PRESENT ] && [ "$e" = ABSENT ]; then
        p=$(field "$out" 'P ') t=$(field "$out" 'T ') m=$(field "$out" 'M ')
        [ "$m" = match ] \
            || die "refused: slot 9c of YubiKey $s holds a key without a certificate that is not the key of $pem; import only into an empty slot (README \"The token\")"
        [ "$p" = ONCE ] && [ "$t" = ALWAYS ] \
            || die "refused: slot 9c of YubiKey $s holds the key of $pem without its certificate, with PIN policy $p and touch policy $t (not once and always): clear the slot (make -C contrib/platurum/release token-slot-clear), then import again"
        action=resume
        echo "slot 9c of YubiKey $s holds the key of $pem without its certificate (an earlier import stopped after the key): adding the certificate only"
    else
        die "refused: slot 9c of YubiKey $s could not be classified (key $k, certificate $e)"
    fi

    STEP="import in container"
    mounts=("$pem:/key/$name.cert.pem:ro")
    if [ "$action" = import ]; then
        mounts+=("$ks:/key/$name.p12:ro")
        echo "YubiKey $s, firmware $fw: importing $ks into slot 9c (PIN policy once, touch policy always: a touch for every signature, two per APK)"
    fi
    # the PIN is typed in both cases (the resume: for the certificate's check), the keystore password on an import
    warn_core_pipe
    mounts+=("$PCSCD_DIR:/run/pcscd:ro")
    rc=0
    BOX_TTY=1
    box tyimport "${mounts[@]}" -- "$YK_LIB$YK_IMPORT" "$PCSC_PROBE" "$name" "$EXPECT" "$s" "$action" < /dev/tty || rc=$?
    BOX_TTY=0
    [ "$rc" = 0 ] || yk_fail "$rc"
    SUCCESS=1
    echo "token: slot 9c certificate SHA-256 $EXPECT (= $sha); PIN policy once, touch policy always"
}

# one of the owner's ykman operations (README "The token"), on the one inserted token
cmd_token_ykman() {
    local expect_file="" op="" out="" f name pem label rc res outdir mounts=()
    while [ $# -gt 0 ]; do
        case "$1" in
            --expect) [ $# -ge 2 ] || die "--expect needs a file"; expect_file=$2; shift 2 ;;
            --pcscd-dir) [ $# -ge 2 ] || die "--pcscd-dir needs a directory"; PCSCD_DIR=$2; shift 2 ;;
            --out) [ $# -ge 2 ] || die "--out needs a file"; out=$2; shift 2 ;;
            -*) die "unknown option: $1" ;;
            *) [ -z "$op" ] || die "extra argument: $1"; op=$1; shift ;;
        esac
    done
    case "$op" in
        info|piv-info|change-pin|change-puk|change-management-key|unblock-pin|piv-reset|slot-clear|cert-export) ;;
        *) die "usage: release-key.sh token-ykman --expect DIR/NAME.cert-sha256 [--pcscd-dir DIR] [--out FILE] info|piv-info|change-pin|change-puk|change-management-key|unblock-pin|piv-reset|slot-clear|cert-export" ;;
    esac
    [ -n "$expect_file" ] || die "usage: release-key.sh token-ykman --expect DIR/NAME.cert-sha256 … $op"
    if [ "$op" = cert-export ]; then [ -n "$out" ] || die "refused: cert-export needs --out FILE"
    else [ -z "$out" ] || die "refused: --out is for cert-export"; fi
    command -v docker >/dev/null || die "docker not found"
    check_docker_endpoint
    STEP="check inputs"
    read_expect "$expect_file"
    read_pin "$expect_file"
    token_image_current
    check_pcscd_dir "$PCSCD_DIR"
    f=$(realpath -e -- "$expect_file")
    name=$(basename -- "${f%.cert-sha256}")
    valid_name "$name"
    label=tykman
    if [ "$op" = slot-clear ]; then
        pem="${f%.cert-sha256}.cert.pem"
        [ -f "$pem" ] && [ ! -L "$pem" ] || die "refused: certificate $pem is not a regular file"
        [ "$(pem_digest "$pem")" = "$EXPECT" ] || die "refused: $pem is not the certificate of $expect_file"
        mounts+=("$pem:/key/$name.cert.pem:ro")
        label=tyslot
    fi
    mounts+=("$PCSCD_DIR:/run/pcscd:ro")
    STEP="ykman $op in container"
    rc=0
    if [ "$op" = cert-export ]; then
        out=$(realpath -m -- "$out")
        safe_path "$out"
        [ ! -e "$out" ] && [ ! -L "$out" ] || die "refused: $out already exists"
        outdir=$(dirname -- "$out")
        [ -d "$outdir" ] || die "output directory does not exist: $outdir"
        res=$(box "$label" "${mounts[@]}" -- "$YK_LIB$YK_OPS" "$PCSC_PROBE" "$op" "$EXPECT" "$name" < /dev/null 2>/dev/null) || rc=$?
        [ "$rc" = 0 ] || yk_fail "$rc"
        STAGING=$(mktemp "$outdir/.cert.XXXXXX")
        printf '%s\n' "$res" > "$STAGING"
        [ "$(pem_digest "$STAGING")" = "$EXPECT" ] || die "refused: the certificate in slot 9c is not the certificate of $expect_file; nothing written"
        chmod 644 "$STAGING"
        ln -T -- "$STAGING" "$out"; PLACED+=("$out")
        SUCCESS=1
        rm -f -- "$STAGING"; STAGING=""
        echo "certificate of slot 9c (SHA-256 $EXPECT) written: $out"
        return 0
    fi
    { exec 3<>/dev/tty; } 2>/dev/null || die "refused: token-ykman $op needs a terminal (ykman asks and answers there)"
    exec 3>&-
    case "$op" in change-pin|change-puk|change-management-key|unblock-pin|piv-reset|slot-clear) warn_core_pipe ;; esac
    BOX_TTY=1
    box "$label" "${mounts[@]}" -- "$YK_LIB$YK_OPS" "$PCSC_PROBE" "$op" "$EXPECT" "$name" < /dev/tty || rc=$?
    BOX_TTY=0
    [ "$rc" = 0 ] || yk_fail "$rc"
    SUCCESS=1
}

# the polkit rule that lets this user's processes outside the desktop session (the token containers) reach pcscd:
# the form the installed polkit reads, printed whole, written by sudo only after y and never over another file
cmd_token_polkit() {
    local root="" u v form file dir parent note="" ans rc
    while [ $# -gt 0 ]; do
        case "$1" in
            --root) [ $# -ge 2 ] || die "--root needs a directory"; root=$2; shift 2 ;;
            *) die "unknown argument: $1" ;;
        esac
    done
    if [ -n "$root" ]; then case "$root" in /*) root=${root%/} ;; *) die "refused: --root must be an absolute path" ;; esac; fi
    [ "$(id -u)" != 0 ] || die "refused: run token-polkit as yourself, not as root (it asks before it uses sudo)"
    u=$(id -un)
    [[ "$u" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || die "refused: the user name '$u' is not of the form [a-z_][a-z0-9_-]*; write the rule by hand (README \"The token\")"
    v=$(pkaction --version 2>/dev/null | sed -n 's/^pkaction version *//p' | head -n 1) || v=""
    if [[ "$v" =~ ^0\.([0-9]+)$ ]]; then
        if [ "$((10#${BASH_REMATCH[1]}))" -le 105 ]; then form=pkla; else form=js; fi
    elif [[ "$v" =~ ^[0-9]+$ ]]; then
        form=js
    else
        die "refused: could not read the polkit version (pkaction --version: '${v}'); write the rule by hand (README \"The token\")"
    fi
    STAGING=$(mktemp "${TMPDIR:-/tmp}/platurum-polkit.XXXXXX")
    if [ "$form" = pkla ]; then
        file="$root/etc/polkit-1/localauthority/50-local.d/60-platurum-pcsc.pkla"
        printf '%s\n' "[Platurum: allow $u to reach the token]" "Identity=unix-user:$u" \
            "Action=org.debian.pcsc-lite.access_pcsc;org.debian.pcsc-lite.access_card" \
            "ResultAny=yes" "ResultInactive=yes" "ResultActive=yes" > "$STAGING"
    else
        file="$root/etc/polkit-1/rules.d/60-platurum-pcsc.rules"
        printf '%s\n' 'polkit.addRule(function(action, subject) {' \
            '    if ((action.id == "org.debian.pcsc-lite.access_pcsc" ||' \
            '         action.id == "org.debian.pcsc-lite.access_card") &&' \
            "        subject.user == \"$u\") {" \
            '        return polkit.Result.YES;' \
            '    }' \
            '});' > "$STAGING"
    fi
    chmod 644 "$STAGING"
    dir=$(dirname -- "$file")
    parent=$(dirname -- "$dir")
    echo "polkit $v reads $([ "$form" = pkla ] && echo '.pkla files' || echo 'JavaScript rules'): the rule for user $u, file $file:"
    sed 's/^/    /' "$STAGING"
    if [ -x "$parent" ] && [ -r "$parent" ]; then
        [ -d "$dir" ] || die "refused: $dir does not exist: is polkit installed? nothing was written"
        if [ -x "$dir" ]; then
            if [ -e "$file" ] || [ -L "$file" ]; then
                if [ -r "$file" ]; then
                    if cmp -s -- "$STAGING" "$file"; then
                        SUCCESS=1
                        echo "already installed: $file holds this rule; nothing to do"
                        echo "to remove it: sudo rm $file"
                        return 0
                    fi
                    echo "a different file is already there (- the file, + the rule):"
                    diff -u -- "$file" "$STAGING" || true
                    die "refused: $file exists and differs; it is not overwritten (README \"The token\")"
                fi
                note="$file is not readable by you: root checks it after y (a different file is never overwritten)"
            fi
        else
            note="cannot read $dir as you: root checks it after y (a different file is never overwritten)"
        fi
    else
        note="cannot read $parent as you: root checks $dir after y (a different file is never overwritten)"
    fi
    [ -z "$note" ] || echo "$note"
    { exec 3<>/dev/tty; } 2>/dev/null || die "refused: token-polkit needs a terminal (it asks before it uses sudo)"
    printf 'Install it with sudo? [y/N] ' >&3
    ans=""; IFS= read -r ans <&3 || ans=""
    exec 3>&-
    [ "$ans" = y ] || die "nothing was installed (the answer was not y)"
    rc=0
    sudo sh -c 'd=$(dirname -- "$2"); [ -d "$d" ] || exit 4; if [ -e "$2" ] || [ -L "$2" ]; then cmp -s -- "$1" "$2" && exit 0; diff -u -- "$2" "$1"; exit 3; fi; install -m 0644 -- "$1" "$2"' \
        platurum-polkit "$STAGING" "$file" || rc=$?
    case "$rc" in
        0) if [ -n "$note" ]; then echo "installed (or already present, identical): $file"; else echo "installed: $file"; fi ;;
        3) die "refused: $file exists and differs (the difference above); it is not overwritten" ;;
        4) die "refused: $dir does not exist: is polkit installed? nothing was written" ;;
        *) die "sudo or install failed (exit $rc); nothing more was done" ;;
    esac
    SUCCESS=1
    echo "to remove it: sudo rm $file"
}

# ---------- main ----------

[ $# -ge 1 ] || { sed -n '/^# usage:$/,/^#$/p' "$0" >&2; exit 2; }
sub=$1; shift
case "$sub" in
    image) cmd_image "$@" ;;
    create) cmd_create "$@" ;;
    check) cmd_check "$@" ;;
    password-file) cmd_password_file "$@" ;;
    pepk) cmd_pepk "$@" ;;
    pin) cmd_pin "$@" ;;
    sign) cmd_sign "$@" ;;
    verify) cmd_verify "$@" ;;
    token-image) cmd_token_image "$@" ;;
    token-import) cmd_token_import "$@" ;;
    token-ykman) cmd_token_ykman "$@" ;;
    token-polkit) cmd_token_polkit "$@" ;;
    token-pin-file) cmd_token_pin_file "$@" ;;
    token-check) cmd_token_check "$@" ;;
    selftest) SUCCESS=1; exec bash "$SELF_DIR/selftest.sh" "$@" ;;
    -h|--help) sed -n '4,/^# Details, storage options/p' "$0"; SUCCESS=1 ;;
    *) die "unknown command: $sub (image | create | check | pin | sign | verify | token-image | token-import | token-ykman | token-polkit | token-pin-file | token-check | selftest)" ;;
esac
