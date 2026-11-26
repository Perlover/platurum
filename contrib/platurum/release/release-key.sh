#!/usr/bin/env bash
# shellcheck disable=SC2016  # file-wide: the container scripts are single-quoted, they expand inside the container
{ set +x; } 2>/dev/null   # a caller's `bash -x` or SHELLOPTS=xtrace must not trace the password handling below
# Platurum release signing key: create a keystore, sign an APK or an AAB with it, verify a signed file.
#
# usage:
#   release-key.sh create --dir DIR --name NAME --password generate
#   release-key.sh create --dir DIR --name NAME --password tty [--store-password]
#   release-key.sh sign   --keystore KS --name NAME --expect CERT_SHA256_FILE
#                         (--password-file FILE | --password-tty) IN OUT
#   release-key.sh verify --expect CERT_SHA256_FILE FILE
#   release-key.sh selftest [--apk TEST_APK]
#
# create writes DIR/NAME.p12 (PKCS12, RSA 4096, alias NAME, DN "CN=Platurum, O=Perlover Traffic s.r.o."), DIR/NAME.password
# (--password generate, or tty with --store-password), DIR/NAME.cert.pem and DIR/NAME.cert-sha256 (public). It never
# overwrites a file, and refuses any DIR inside a git work tree or a Syncthing folder. The keystore is placed last:
# if NAME.p12 exists, its companions exist too.
# sign writes OUT only after OUT has verified against CERT_SHA256_FILE; on any failure nothing is left at OUT.
# APK: v2 + v3 signatures (no v1, no v4), zip layout of the input preserved (F-Droid can copy the signature);
# AAB: one JAR signature (jarsigner, SHA-256), for the Play upload key.
#
# The password never travels in argv, in an environment variable or in a temporary file: it reaches the tools only
# through the standard input of an offline container (--network none, own uid, read-only root, no capabilities,
# no core dumps), read there as file:/dev/stdin. No option of this script takes a password value.
# Details, storage options and the release procedure: README.md next to this script.

set -Eeuo pipefail
ulimit -c 0
umask 077

IMAGE=electrum-android-builder-img-platurum:latest
BT=/opt/android/android-sdk/build-tools/36.0.0
DNAME="CN=Platurum, O=Perlover Traffic s.r.o."   # permanent and public; confirmed by the owner 26.11.2026
VALIDITY_DAYS=12000
GEN_LEN=43
TTY_MIN_LEN=16
SELF_DIR=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)

STEP=start
SUCCESS=0
STAGING=""
PLACED=()
EXPECT=""
GOT=""

die() { echo "release-key: $*" >&2; exit 1; }
# the ERR trap names only the step and the line, never the command text
trap 'echo "release-key: FAILED at step $STEP (line $LINENO)" >&2' ERR
cleanup() {
    local p
    if [ "$SUCCESS" != 1 ]; then
        for p in "${PLACED[@]}"; do rm -f -- "$p"; done
    fi
    if [ -n "$STAGING" ] && [ -d "$STAGING" ]; then rm -rf -- "$STAGING"; fi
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

# Refuse a path that lives inside a git work tree / git dir or inside a Syncthing folder (acceptance 4; E10, E11).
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

# One offline container. usage: box LABEL MOUNT... -- SCRIPT ARG...
# MOUNT is SRC:DST:ro or SRC:DST:rw. Nothing else is ever mounted (E13).
box() {
    local label=$1; shift
    local mounts=()
    while [ "$1" != -- ]; do mounts+=(-v "$1"); shift; done
    shift
    local script=$1; shift
    docker run --rm -i --network none --user "$(id -u):$(id -g)" --read-only --tmpfs /tmp --workdir /tmp \
        -e HOME=/tmp --cap-drop ALL --security-opt no-new-privileges --pids-limit 256 --ulimit core=0 \
        --label "platurum.release=$label" "${mounts[@]}" --entrypoint /bin/bash "$IMAGE" \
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

# typed password: prompt on the terminal, no echo, never on stdout/stderr (D3)
read_tty_password() {
    local prompt=$1 __v
    { exec 3<>/dev/tty; } 2>/dev/null || die "refused: --password tty needs a terminal (/dev/tty)"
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

# verify_file HOSTFILE KIND EXPECTED_HEX -> dies on any mismatch, sets GOT to the verified digest
verify_file() {
    local f=$1 kind=$2 expect=$3 out got n
    safe_path "$f"
    STEP="verify $kind"
    if [ "$kind" = apk ]; then
        out=$(box verify "$f:/in/input.apk:ro" -- '
            echo "### entries"; unzip -Z1 /in/input.apk
            echo "### apksigner"
            rc=0; "$BT/apksigner" -JXX:-CreateCoredumpOnCrash verify -v --print-certs /in/input.apk 2>&1 || rc=$?
            echo "### apksigner-rc $rc"' < /dev/null 2>/dev/null) || die "verification container failed for $f"
        rc=$(sed -n 's/^### apksigner-rc //p' <<<"$out")
        [ "$rc" = 0 ] || die "verification failed (apksigner exit $rc): $f"
        n=$(grep -c '^Signer #[0-9]* certificate SHA-256 digest:' <<<"$out" || true)
        if [ "$n" != 1 ] || ! grep -qx 'Number of signers: 1' <<<"$out"; then
            die "expected exactly one signer, found $n: $f"
        fi
        grep -qx 'Verified using v2 scheme (APK Signature Scheme v2): true' <<<"$out" || die "v2 signature missing: $f"
        grep -qx 'Verified using v3 scheme (APK Signature Scheme v3): true' <<<"$out" || die "v3 signature missing: $f"
        if sed -n '/^### entries$/,/^### apksigner$/p' <<<"$out" \
            | grep -qE '^META-INF/([^/]+\.(SF|RSA|DSA|EC)|MANIFEST\.MF)$'; then
            die "v1 signature entries present: $f"
        fi
        got=$(sed -n 's/^Signer #1 certificate SHA-256 digest: *//p' <<<"$out" | tr -d ': ' | tr 'A-F' 'a-f')
    else
        out=$(box verify "$f:/in/input.aab:ro" -- '
            rc=0; jarsigner -J-XX:-CreateCoredumpOnCrash -verify -strict /in/input.aab >/dev/null 2>&1 || rc=$?
            echo "### jarsigner-rc $rc"
            keytool -J-XX:-CreateCoredumpOnCrash -printcert -jarfile /in/input.aab 2>&1' < /dev/null 2>/dev/null) \
            || die "verification container failed for $f"
        rc=$(sed -n 's/^### jarsigner-rc //p' <<<"$out")
        # -strict exits 4 for a self-signed chain and nothing else; 16 = an unsigned entry, 1 = broken (E5a)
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
    f=$(realpath -e -- "$f") || die "file not found"
    kind=$(kind_of "$f")
    read_expect "$expect_file"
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

    STEP="check targets"
    dir=$(realpath -m -- "$dir")
    safe_path "$dir"
    guard_private "$dir"
    local ks="$dir/$name.p12" pwf="$dir/$name.password" pem="$dir/$name.cert.pem" sha="$dir/$name.cert-sha256"
    for t in "$ks" "$pwf" "$pem" "$sha"; do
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
}

# ---------- sign ----------

cmd_sign() {
    local ks="" name="" expect_file="" pwfile="" pwtty=0 in="" out="" pw="" kind outdir rc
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

    STEP="check inputs"
    ks=$(realpath -e -- "$ks") || die "keystore not found"
    safe_path "$ks"; guard_private "$ks"; check_secret_file keystore "$ks"
    if [ -n "$pwfile" ]; then
        pwfile=$(realpath -e -- "$pwfile") || die "password file not found"
        guard_private "$pwfile"; check_secret_file "password file" "$pwfile"
    fi
    read_expect "$expect_file"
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
        # an unaligned input is refused, not re-aligned: a re-aligned file is no longer the build that was made (E4)
        box precheck "$in:/in/input.apk:ro" -- '"$BT/zipalign" -c -P 16 4 /in/input.apk >/dev/null 2>&1' \
            < /dev/null 2>/dev/null || die "refused: input is not aligned (zipalign -c -P 16 4): $in"
    else
        rc=0
        box precheck "$in:/in/input.aab:ro" -- \
            'unzip -Z1 /in/input.aab | grep -qE "^META-INF/[^/]+\.(SF|RSA|DSA|EC)$" && exit 3; exit 0' \
            < /dev/null 2>/dev/null || rc=$?
        [ "$rc" != 3 ] || die "refused: bundle is already signed: $in"
        [ "$rc" = 0 ] || die "could not read the bundle: $in"
    fi

    if [ "$pwtty" = 1 ]; then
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

# ---------- main ----------

[ $# -ge 1 ] || { sed -n '3,12p' "$0" >&2; exit 2; }
sub=$1; shift
case "$sub" in
    create) cmd_create "$@" ;;
    sign) cmd_sign "$@" ;;
    verify) cmd_verify "$@" ;;
    selftest) SUCCESS=1; exec bash "$SELF_DIR/selftest.sh" "$@" ;;
    -h|--help) sed -n '3,24p' "$0"; SUCCESS=1 ;;
    *) die "unknown command: $sub (create | sign | verify | selftest)" ;;
esac
