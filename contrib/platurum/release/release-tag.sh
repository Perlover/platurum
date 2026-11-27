#!/usr/bin/env bash
{ set +x; } 2>/dev/null   # nothing secret is ever held here; still, a caller's `bash -x` traces nothing below
# Platurum release: one command turns a tag into the signed release files for the website (and, from BR-182, Play).
#
# usage: release-tag.sh TAG [--key-dir DIR] [--sign-with token|keystore] [--out-root DIR] [--seed-cache DIR]
#        rehearsal only: [--arch x86_64] [--module softhsm --softhsm-dir DIR] [--pcscd-dir DIR] [--codes-log FILE]
#                        [--aab UNSIGNED.aab]
#   TAG           vMAJOR.MINOR.PATCH: a tag of this repository on the local branch platurum whose commit carries
#                 PLATURUM_VERSION = MAJOR.MINOR.PATCH
#   --key-dir     the key directory (default ~/.local/share/platurum-release): developer.cert-sha256 and its image
#                 pin, developer.token-pin (token) or developer.p12 (+ developer.password, else typed) (keystore)
#   --sign-with   token (default: release-key.sh sign --token, the YubiKey) or keystore (the .p12, e.g. from KeePass)
#   --out-root    where the release directory Platurum-<version>/ is made (default ~/platurum-releases)
#   --seed-cache  passed to build-release-apk.sh (a first build without a cache takes hours)
#   --codes-log   the log of released versionCodes (default: released-codes.txt next to this script, in the
#                 repository); any other file makes the run a REHEARSAL
#
# Steps (README "The release command"): check everything that can be checked before a build (the tag, the branch, the
# version, the versionCode against every code already released, the release root and directory, the key files, a
# terminal) → build the release-unsigned APK of the tag's commit (contrib/platurum/build-release-apk.sh, which takes
# the build lock itself) → cross-check what it built → sign it with the developer key (release-key.sh) → verify it →
# write SHA256SUMS, developer-cert-sha256.txt and manifest.txt → log the versionCode → place the directory. Nothing is
# overwritten: an existing release directory or a released code refuses the run. Any step's failure stops the run;
# exit 3: the token refused the PIN (one try used, nothing retried). Of the key directory this script reads only the
# public certificate digest files; the PIN, password and keystore files are checked by name and stat and their paths
# handed to release-key.sh. A codes log inside the key directory, resolving to one of its files, or named *.token-pin,
# *.password or *.p12 is refused before it is read, and a malformed log line is named by its number, never printed.
# A rehearsal (--module softhsm, --arch x86_64, --aab, or a --codes-log that is not the repository's) needs its own
# --codes-log (outside any git work tree and Syncthing folder, not the repository's log under another name),
# --out-root (not the default root, inside it or containing it) and --key-dir (not the default one); it reads the
# repository's codes log for the certificates on it and never writes it. Only the DEFAULT root and key directory are
# known here: another real root is refused once it holds a real release (a root never mixes them), another copy of the
# released key once its certificate is on the repository's log.

set -Eeuo pipefail
umask 022

die() { echo "release-tag: $*" >&2; exit 1; }
STEP=start
trap 'echo "release-tag: FAILED at step $STEP (line $LINENO)" >&2' ERR

SELF_DIR=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
RK="$SELF_DIR/release-key.sh"
REPO=$(git -C "$SELF_DIR" rev-parse --show-toplevel) || die "$SELF_DIR is not inside a git work tree"
COMMON_DIR=$(git -C "$SELF_DIR" rev-parse --path-format=absolute --git-common-dir)
MAIN=$(dirname "$COMMON_DIR")
BUILDER="$REPO/contrib/platurum/build-release-apk.sh"
REPO_LOG="$SELF_DIR/released-codes.txt"
LOG_PATH_IN_REPO=contrib/platurum/release/released-codes.txt
DEFAULT_KEY_DIR=""; DEFAULT_ROOT=""
if [ -n "${HOME:-}" ]; then
    DEFAULT_KEY_DIR="$HOME/.local/share/platurum-release"
    DEFAULT_ROOT="$HOME/platurum-releases"
fi
PACKAGE=app.platurum.wallet

# ---------- arguments ----------
TAG=""; KEY_DIR=""; SIGN_WITH=token; ROOT=""; SEED=""; ARCH=arm64-v8a; MODULE=""; SOFTHSM_DIR=""; PCSCD_DIR=""
CODES_LOG=""; AAB=""
need() { [ "$1" -ge 2 ] || die "$2 needs a value"; }
while [ $# -gt 0 ]; do
    case "$1" in
        --key-dir) need $# "$1"; KEY_DIR=$2; shift 2 ;;
        --sign-with) need $# "$1"; SIGN_WITH=$2; shift 2 ;;
        --out-root) need $# "$1"; ROOT=$2; shift 2 ;;
        --seed-cache) need $# "$1"; SEED=$2; shift 2 ;;
        --arch) need $# "$1"; ARCH=$2; shift 2 ;;
        --module) need $# "$1"; MODULE=$2; shift 2 ;;
        --softhsm-dir) need $# "$1"; SOFTHSM_DIR=$2; shift 2 ;;
        --pcscd-dir) need $# "$1"; PCSCD_DIR=$2; shift 2 ;;
        --codes-log) need $# "$1"; CODES_LOG=$2; shift 2 ;;
        --aab) need $# "$1"; AAB=$2; shift 2 ;;
        -h|--help) sed -n '3,/^$/p' "$0"; exit 0 ;;
        -*) die "unknown option: $1" ;;
        *) [ -z "$TAG" ] || die "extra argument: $1"; TAG=$1; shift ;;
    esac
done
[ -n "$TAG" ] || die "usage: release-tag.sh TAG [options] (release-tag.sh --help)"

# ---------- helpers ----------

# a path handed to docker -v or to release-key.sh: release-key.sh refuses these characters only when it signs
safe_path() {
    case "$1" in *:*|*,*) die "refused: path contains ':' or ',': $1" ;; esac
    [[ "$1" != *$'\n'* ]] || die "refused: path contains a newline"
}
# the same rule as given and as resolved (a link to such a path is refused here, not after the build)
safe_real() { safe_path "$1"; safe_path "$(realpath -m -- "$1")"; }

# 0 if canonical path $1 is $2 or inside it
is_within() { case "$1/" in "$2"/*) return 0 ;; esac; return 1; }

# guard_private PATH [WHAT]: refuse a path inside a git work tree or a Syncthing folder (as release-key.sh guard_private)
guard_private() {
    local d a w=${2:+$2 }
    d=$(realpath -m -- "$1")
    a=$d
    while :; do
        [ ! -e "$a/.git" ] || die "refused: $w$1 is inside a git work tree ($a)"
        [ ! -e "$a/.stfolder" ] || die "refused: $w$1 is inside a Syncthing folder ($a)"
        [ "$a" != / ] || break
        a=$(dirname -- "$a")
    done
    a=$d
    while [ ! -d "$a" ]; do a=$(dirname -- "$a"); done
    if [ "$(git -C "$a" rev-parse --is-inside-work-tree 2>/dev/null || true)" = true ] \
        || [ "$(git -C "$a" rev-parse --is-inside-git-dir 2>/dev/null || true)" = true ]; then
        die "refused: $w$1 is inside a git work tree"
    fi
}

# a certificate digest file normalized exactly as release-key.sh read_expect does
cert_of() {
    local f=$1 v
    [ -f "$f" ] || die "refused: certificate file not found: $f"
    v=$(tr -d ' :\n\r\t' < "$f" | tr 'A-F' 'a-f')
    [[ "$v" =~ ^[0-9a-f]{64}$ ]] || die "refused: $f does not hold one SHA-256 hex digest"
    printf '%s\n' "$v"
}

# a key file: stat only, never opened
need_file() { [ -f "$1" ] || die "refused: $2 not found: $1"; safe_real "$1"; }

# the image pin release-key.sh reads: next to the RESOLVED certificate file
need_pin() {
    local r
    r=$(realpath -e -- "$1") || die "refused: certificate file not found: $1"
    [ -f "${r%.cert-sha256}.image-id" ] || die "refused: no image pin ${r%.cert-sha256}.image-id next to $r (release-key.sh pin)"
}

has_tty() { { exec 4<>/dev/tty; } 2>/dev/null || return 1; exec 4>&-; return 0; }

# the identity of the resolved PIN file, never its content
pin_identity() { LC_ALL=C stat -L -c '%d %i %.9Y %s' -- "$1"; }


# read_log FILE NAME: validates one codes log; appends its codes to ACC_CODES, its certificates to ACC_CERTS and its
# data lines to ACC_LINES (runs in this shell, so that a refusal stops the run). A malformed line is named by its
# number only: a file given as a log by mistake may hold a secret.
LOG_LINE_RE='^([1-9][0-9]{0,9}) (apk|aab) (arm64-v8a|x86_64|armeabi-v7a|x86|null) ((0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)) (v[0-9.]+) ([0-9a-f]{40}) ([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z) ([0-9a-f]{64})$'
ACC_CODES=(); ACC_CERTS=(); ACC_LINES=()
read_log() {
    local f=$1 name=$2 line n=0
    if [ -s "$f" ] && [ "$(tail -c 1 -- "$f" | od -An -tx1 | tr -d ' \n')" != 0a ]; then
        die "refused: the codes log $name does not end with a newline"
    fi
    while IFS= read -r line; do
        n=$((n + 1))
        case "$line" in ''|'#'*) continue ;; esac
        [[ "$line" =~ $LOG_LINE_RE ]] || die "refused: the codes log $name line $n is malformed (the line is not printed)"
        ACC_CODES+=("${BASH_REMATCH[1]}"); ACC_CERTS+=("${BASH_REMATCH[11]}"); ACC_LINES+=("$line")
    done < "$f"
}

# note_partials LOGGED_LINE...: the stagings that interrupted runs left in the root are never reused (D3). One whose
# manifest is the release of a line on this run's codes log (a run stopped after logging its code) is a whole
# release: it is moved by hand. Any other is deleted by hand.
mfield() {   # mfield MANIFEST KEY -> the value of its first "KEY: " line, or nothing
    awk -v k="$2: " 'index($0, k) == 1 { print substr($0, length(k) + 1); exit }' "$1" 2>/dev/null || true
}
note_partials() {
    local p m want vn l hit
    for p in "$ROOT"/.Platurum-*.partial.*; do
        [ -e "$p" ] || continue
        want=""; vn=""; hit=0
        m="$p/manifest.txt"
        if [ -f "$m" ]; then
            vn=$(mfield "$m" versionName)
            want="$(mfield "$m" versionCode) apk $(mfield "$m" abi) $vn $(mfield "$m" tag) $(mfield "$m" commit) $(mfield "$m" date) $(mfield "$m" developer-cert-sha256)"
            for l in "$@"; do [ "$l" != "$want" ] || hit=1; done
        fi
        if [ "$hit" = 1 ]; then
            echo "release-tag: note: $p holds the release logged as versionCode ${want%% *}: move it to $ROOT/Platurum-$vn by hand (it is not reused)"
        else
            echo "release-tag: note: $p is left by an interrupted run; it is not reused (delete it by hand)"
        fi
    done
}

# read_root_manifests: the release directories of the root (D5''); appends their codes to ACC_CODES; refuses a broken
# one, or one of the other kind (rehearsal vs real, D9'')
MANIFEST_NAME_RE='^Platurum-(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'
read_root_manifests() {
    local e b m r
    [ -d "$ROOT" ] || return 0
    for e in "$ROOT"/Platurum-*; do
        [ -e "$e" ] || [ -L "$e" ] || continue
        b=$(basename -- "$e")
        [[ "$b" =~ $MANIFEST_NAME_RE ]] || continue
        m="$e/manifest.txt"
        [ -d "$e" ] && [ ! -L "$e" ] && [ -f "$m" ] || die "refused: $e is not a release directory with a manifest.txt"
        [ "$(grep -cE '^versionCode: [1-9][0-9]{0,9}$' "$m" || true)" = 1 ] && [ "$(grep -c '^versionCode:' "$m" || true)" = 1 ] \
            || die "refused: $m must hold exactly one versionCode line"
        r=$(grep -E '^rehearsal: (yes|no)$' "$m" || true)
        [ "$(grep -c '^rehearsal:' "$m" || true)" = 1 ] && [ -n "$r" ] || die "refused: $m must hold one rehearsal: line"
        [ "${r#rehearsal: }" = "$REHEARSAL_WORD" ] \
            || die "refused: $m has rehearsal: ${r#rehearsal: }; this run (rehearsal: $REHEARSAL_WORD) may not share its root"
        ACC_CODES+=("$(sed -n 's/^versionCode: //p' "$m")")
    done
}

# check_codes [notes]: the highest released code over this run's sources (D5, D9) and the certificate rule (D10, D10');
# dies on any violation. Sets MAX_CODE. With "notes" (preflight) it names the root's leftover stagings first.
check_codes() {
    local codes=() certs=() lines=() c cert
    # the repository's logs: the working tree and the tip of platurum (D5: a stale checkout; D10: the key's certificate)
    ACC_CODES=(); ACC_CERTS=(); ACC_LINES=()
    read_log "$REPO_LOG" "$REPO_LOG"
    if git -C "$REPO" cat-file -e "refs/heads/platurum:$LOG_PATH_IN_REPO" 2>/dev/null; then
        git -C "$REPO" show "refs/heads/platurum:$LOG_PATH_IN_REPO" > "$TMPD/tip-log"
        read_log "$TMPD/tip-log" "platurum:$LOG_PATH_IN_REPO"
    elif [ "$REHEARSAL" = 0 ]; then
        die "refused: the branch platurum has no $LOG_PATH_IN_REPO"
    fi
    certs=("${ACC_CERTS[@]}")
    if [ "$REHEARSAL" = 0 ]; then
        codes=("${ACC_CODES[@]}"); lines=("${ACC_LINES[@]}")
    else
        # a rehearsal counts only its own log (D9): an already released version can be rehearsed
        ACC_CODES=(); ACC_CERTS=(); ACC_LINES=()
        read_log "$LOG" "$LOG"
        codes=("${ACC_CODES[@]}"); lines=("${ACC_LINES[@]}")
    fi
    [ "${1:-}" != notes ] || note_partials "${lines[@]}"
    ACC_CODES=()
    read_root_manifests
    codes+=("${ACC_CODES[@]}")
    for cert in "${certs[@]}"; do
        if [ "$REHEARSAL" = 0 ]; then
            [ "$cert" = "$DEV_CERT" ] \
                || die "refused: this key ($DEV_CERT) is not the key of the released codes ($cert, $LOG_PATH_IN_REPO)"
        else
            [ "$cert" != "$DEV_CERT" ] || die "refused: the released key may not rehearse: $DEV_CERT is on the repository's codes log"
        fi
    done
    MAX_CODE=0
    for c in "${codes[@]}"; do
        [[ "$c" =~ ^[1-9][0-9]{0,9}$ ]] || die "refused: bad versionCode '$c' in a source of the codes"
        if (( 10#$c > 10#$MAX_CODE )); then MAX_CODE=$c; fi
    done
    (( 10#$CODE > 10#$MAX_CODE )) \
        || die "refused: versionCode $CODE of $TAG is not above every code already released (highest: $MAX_CODE)"
}


# ---------- cleanup ----------
TMPD=""; STAGING=""; LOGGED=0; SUCCESS=0; LOCKED=0
cleanup() {
    if [ -n "$STAGING" ] && [ -e "$STAGING" ] && [ "$SUCCESS" != 1 ]; then
        if [ "$LOGGED" = 1 ]; then
            echo "release-tag: code $CODE is logged; the files are in $STAGING (move it to $FINAL by hand)" >&2
        else
            rm -rf -- "$STAGING"
        fi
    fi
    if [ -n "$TMPD" ] && [ -d "$TMPD" ]; then rm -rf -- "$TMPD"; fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

# ---------- preflight: nothing is built or written before every check below passed ----------
STEP=preflight
command -v docker >/dev/null || die "docker not found"
command -v flock >/dev/null || die "flock not found"
case "$SIGN_WITH" in token|keystore) ;; *) die "refused: --sign-with must be token or keystore" ;; esac
case "$ARCH" in arm64-v8a|x86_64) ;; *) die "refused: --arch must be arm64-v8a or x86_64" ;; esac
if [ "$SIGN_WITH" = token ]; then
    [ -n "$MODULE" ] || MODULE=ykcs11
    case "$MODULE" in ykcs11|softhsm) ;; *) die "refused: --module must be ykcs11 or softhsm" ;; esac
    [ "$MODULE" = softhsm ] || [ -z "$SOFTHSM_DIR" ] || die "refused: --softhsm-dir is for --module softhsm"
    [ "$MODULE" != softhsm ] || [ -n "$SOFTHSM_DIR" ] || die "refused: --module softhsm needs --softhsm-dir DIR"
    [ "$MODULE" = ykcs11 ] || [ -z "$PCSCD_DIR" ] || die "refused: --pcscd-dir is for the token (ykcs11)"
else
    [ -z "$MODULE$SOFTHSM_DIR$PCSCD_DIR" ] || die "refused: --module, --softhsm-dir and --pcscd-dir are for --sign-with token"
fi

# the tag (S1-S4)
[[ "$TAG" =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || die "refused: TAG must be vMAJOR.MINOR.PATCH, got '$TAG'"
V=${TAG#v}
COMMIT=$(git -C "$REPO" rev-parse --verify --quiet "refs/tags/$TAG^{commit}") || die "refused: no tag $TAG in $REPO"
git -C "$REPO" rev-parse --verify --quiet refs/heads/platurum >/dev/null || die "refused: no local branch platurum in $REPO"
git -C "$REPO" merge-base --is-ancestor "$COMMIT" refs/heads/platurum || die "refused: $TAG ($COMMIT) is not on the branch platurum"
TMPD=$(mktemp -d)
TV=$(git -C "$REPO" show "$COMMIT:electrum/version.py" | python3 -I -c 'import re, sys
m = re.search(r"PLATURUM_VERSION = '"'"'(.*)'"'"'", sys.stdin.read())
print(m.group(1) if m else "")') || die "refused: could not read electrum/version.py of $COMMIT"
[ "$TV" = "$V" ] || die "refused: $TAG names version $V, its commit carries PLATURUM_VERSION '$TV'"
mkdir "$TMPD/v"
git -C "$REPO" archive "$COMMIT" electrum/version.py contrib/android/get_apk_versioncode.py | tar -x -C "$TMPD/v"
CODE=$(python3 -I -B "$TMPD/v/contrib/android/get_apk_versioncode.py" --release "$ARCH") \
    || die "refused: no release versionCode for $V on $ARCH"
[[ "$CODE" =~ ^[1-9][0-9]{0,9}$ ]] || die "refused: unexpected versionCode '$CODE'"

# the codes log, and with it rehearsal or real (D9)
LOG_GIVEN=${CODES_LOG:-$REPO_LOG}
LOG=$(realpath -e -- "$LOG_GIVEN") || die "refused: the codes log does not exist: $LOG_GIVEN (an empty file is an empty log)"
[ -f "$LOG" ] || die "refused: the codes log is not a regular file: $LOG"
# a codes log is never a key file (it is read, and appended to): by its name as given and as resolved; the key
# directory itself is checked below, once it is known
for n in "${LOG_GIVEN##*/}" "${LOG##*/}"; do
    case "${n,,}" in
        *.token-pin|*.password|*.p12) die "refused: the codes log $LOG_GIVEN is named like a key file (*.token-pin, *.password, *.p12; resolved: $LOG); it is not read" ;;
    esac
done
REPO_LOG_R=$(realpath -e -- "$REPO_LOG") || die "refused: the repository's codes log does not exist: $REPO_LOG"
REHEARSAL=0; [ "$LOG" = "$REPO_LOG_R" ] || REHEARSAL=1
if [ "$REHEARSAL" = 1 ]; then
    # a rehearsal never writes the repository's log, nor any other tracked log (another checkout's, a hard link)
    [ ! "$LOG" -ef "$REPO_LOG_R" ] || die "refused: the codes log $LOG is the repository's codes log under another name (a hard link)"
    guard_private "$LOG" "the rehearsal's codes log"
fi
# the AAB (D6'): only a rehearsal with an invented developer key in SoftHSM
if [ -n "$AAB" ]; then
    if [ "$SIGN_WITH" != token ] || [ "$MODULE" != softhsm ] || [ "$REHEARSAL" != 1 ]; then
        die "refused: no AAB build exists yet (BR-182); --aab is only for a rehearsal with --module softhsm and its own --codes-log"
    fi
fi
# rehearsal or real (D9)
if [ "$SIGN_WITH" = token ] && [ "$MODULE" = ykcs11 ] && [ "$REHEARSAL" = 1 ]; then
    die "refused: a run with the token (ykcs11) logs into the repository's codes log; --codes-log is for rehearsals"
fi
if [ "$REHEARSAL" = 0 ]; then
    [ "$MODULE" != softhsm ] || die "refused: --module softhsm is a rehearsal: give it its own --codes-log, --out-root and --key-dir"
    [ "$ARCH" = arm64-v8a ] || die "refused: --arch $ARCH is a rehearsal: give it its own --codes-log, --out-root and --key-dir"
fi
REHEARSAL_WORD=no; [ "$REHEARSAL" = 0 ] || REHEARSAL_WORD=yes
DEF_ROOT_R=""; [ -z "$DEFAULT_ROOT" ] || DEF_ROOT_R=$(realpath -m -- "$DEFAULT_ROOT")
DEF_KEYS_R=""; [ -z "$DEFAULT_KEY_DIR" ] || DEF_KEYS_R=$(realpath -m -- "$DEFAULT_KEY_DIR")
if [ "$REHEARSAL" = 1 ]; then
    [ -n "$ROOT" ] || die "refused: a rehearsal needs --out-root (not the default release root)"
    [ -n "$KEY_DIR" ] || die "refused: a rehearsal needs --key-dir (not the default key directory)"
    R=$(realpath -m -- "$ROOT")
    if [ -n "$DEF_ROOT_R" ]; then
        ! is_within "$R" "$DEF_ROOT_R" || die "refused: a rehearsal root may not be the default release root or inside it: $ROOT"
        ! is_within "$DEF_ROOT_R" "$R" || die "refused: a rehearsal root may not contain the default release root: $ROOT"
    fi
    [ -z "$DEF_KEYS_R" ] || [ "$(realpath -m -- "$KEY_DIR")" != "$DEF_KEYS_R" ] \
        || die "refused: a rehearsal may not use the default key directory: $KEY_DIR"
fi
[ -n "$ROOT" ] || ROOT=$DEFAULT_ROOT
[ -n "$ROOT" ] || die "refused: HOME is empty: give --out-root"
[ -n "$KEY_DIR" ] || KEY_DIR=$DEFAULT_KEY_DIR
[ -n "$KEY_DIR" ] || die "refused: HOME is empty: give --key-dir"

# the release root (D4) and the directory
safe_path "$ROOT"
ROOT=$(realpath -m -- "$ROOT")
safe_path "$ROOT"
guard_private "$ROOT"
if [ -e "$ROOT" ] || [ -L "$ROOT" ]; then
    [ -d "$ROOT" ] && [ ! -L "$ROOT" ] || die "refused: the release root is not a directory: $ROOT"
    [ "$(stat -c %u -- "$ROOT")" = "$(id -u)" ] || die "refused: the release root $ROOT is not owned by uid $(id -u)"
    [ $((8#$(stat -c %a -- "$ROOT") & 8#022)) = 0 ] || die "refused: the release root $ROOT is writable by group or others"
fi
FINAL="$ROOT/Platurum-$V"
[ ! -e "$FINAL" ] && [ ! -L "$FINAL" ] || die "refused: $FINAL already exists; a release is never overwritten"
# the root's leftover stagings are named with the codes (check_codes notes, below)

# the key files: checked by name, never opened (the certificate files are public)
safe_path "$KEY_DIR"
KEY_DIR=$(realpath -m -- "$KEY_DIR")
safe_path "$KEY_DIR"
[ -d "$KEY_DIR" ] || die "refused: the key directory does not exist: $KEY_DIR"
# the codes log is not in the key directory, nor any of its entries under another name (a link, a hard link)
! is_within "$LOG" "$KEY_DIR" || die "refused: the codes log $LOG is inside the key directory $KEY_DIR; it is not read"
for e in "$KEY_DIR"/*; do
    [ -e "$e" ] || continue
    [ ! "$LOG" -ef "$e" ] || die "refused: the codes log $LOG is the key directory's $(basename -- "$e"); it is not read"
done
DEV_CERT_FILE="$KEY_DIR/developer.cert-sha256"
need_file "$DEV_CERT_FILE" "developer certificate file"
need_pin "$DEV_CERT_FILE"
DEV_CERT=$(cert_of "$DEV_CERT_FILE")
PW_ARGS=(); PIN_FILE=""
if [ "$SIGN_WITH" = token ]; then
    PIN_FILE="$KEY_DIR/developer.token-pin"
    need_file "$PIN_FILE" "token PIN file"
    PIN_FILE=$(realpath -e -- "$PIN_FILE")
    PIN_NOW=$(pin_identity "$PIN_FILE")
    if [ -f "$ROOT/.pin-refused" ] && [ "$(cat -- "$ROOT/.pin-refused")" = "$PIN_NOW" ]; then
        die "refused: the token refused the PIN in $PIN_FILE in an earlier run; check the tries left (make -C contrib/platurum/release token-piv-info), remove that file and write it anew (make token-pin-file)"
    fi
    if [ "$MODULE" = ykcs11 ]; then has_tty || die "refused: the token run asks you to insert the token: it needs a terminal"; fi
    [ -z "$SOFTHSM_DIR" ] || safe_real "$SOFTHSM_DIR"
    [ -z "$PCSCD_DIR" ] || safe_real "$PCSCD_DIR"
else
    need_file "$KEY_DIR/developer.p12" "developer keystore"
    if [ -f "$KEY_DIR/developer.password" ]; then PW_ARGS=(--password-file "$KEY_DIR/developer.password")
    else has_tty || die "refused: no developer.password in $KEY_DIR and no terminal to type it"; PW_ARGS=(--password-tty); fi
fi
UP_PW_ARGS=()
if [ -n "$AAB" ]; then
    safe_path "$AAB"
    AAB=$(realpath -e -- "$AAB") || die "refused: --aab file not found"
    safe_path "$AAB"
    need_file "$KEY_DIR/upload.p12" "upload keystore"
    need_file "$KEY_DIR/upload.cert-sha256" "upload certificate file"
    need_pin "$KEY_DIR/upload.cert-sha256"
    UP_CERT=$(cert_of "$KEY_DIR/upload.cert-sha256")
    if [ -f "$KEY_DIR/upload.password" ]; then UP_PW_ARGS=(--password-file "$KEY_DIR/upload.password")
    else has_tty || die "refused: no upload.password in $KEY_DIR and no terminal to type it"; UP_PW_ARGS=(--password-tty); fi
fi
[ -z "$SEED" ] || safe_path "$SEED"

# the codes (D5, D9, D10), after naming the root's leftover stagings
check_codes notes
echo "release-tag: $TAG = $COMMIT, version $V, versionCode $CODE (highest released: $MAX_CODE), $ARCH, rehearsal: $REHEARSAL_WORD"
echo "release-tag: root $ROOT, codes log $LOG, signing: $SIGN_WITH${MODULE:+ ($MODULE)}"

# ---------- 1. the root and its lock ----------
STEP="lock the release root"
mkdir -p -- "$ROOT"
exec 7>>"$ROOT/.release.lock"
flock -n 7 || die "refused: another release run holds $ROOT/.release.lock"

# ---------- 2. build ----------
STEP=build
echo "release-tag: building $ARCH of $COMMIT (build-release-apk.sh; it takes the build lock itself)"
BARGS=("$ARCH" --ref "$COMMIT")
[ -z "$SEED" ] || BARGS+=(--seed-cache "$SEED")
set +e
bash "$BUILDER" "${BARGS[@]}" < /dev/null | tee "$TMPD/builder.out"
rc=${PIPESTATUS[0]}
set -e
[ "$rc" = 0 ] || die "FAILED at step build (exit $rc): build-release-apk.sh"

# ---------- 3. what was built ----------
STEP="check the build"
one() {   # one FILE ERE -> the one matching line, or die
    local n
    n=$(grep -cE -- "$2" "$1" || true)
    [ "$n" = 1 ] || die "FAILED at step check the build: $n lines of $(basename -- "$1") match $2, expected 1"
    grep -E -- "$2" "$1"
}
DEST=$(one "$TMPD/builder.out" '^apk: /.+$'); DEST=${DEST#apk: }
DEST=$(realpath -e -- "$DEST") || die "FAILED at step check the build: the built APK does not exist"
AREA_OUT=$(realpath -m -- "${PLATURUM_RELEASE_BUILD_DIR:-$MAIN/.apk-build/release}/out")
[ "$(dirname -- "$(dirname -- "$DEST")")" = "$AREA_OUT" ] \
    || die "FAILED at step check the build: $DEST is not in the build area's out/ ($AREA_OUT)"
UNSIGNED_NAME="Platurum-$V-$ARCH-release-unsigned.apk"
[ "$(basename -- "$DEST")" = "$UNSIGNED_NAME" ] || die "FAILED at step check the build: built $(basename -- "$DEST"), expected $UNSIGNED_NAME"
TXT="${DEST%.apk}.txt"
[ -f "$TXT" ] || die "FAILED at step check the build: no $TXT"
VE=${V//./\\.}
one "$TXT" "^apk: ${DEST//./\\.}\$" >/dev/null
one "$TXT" "^ref: [^ ]+  commit: $COMMIT  with-diff: none  arch: $ARCH  mode: release-unsigned\$" >/dev/null
SZ=$(one "$TXT" '^size bytes: [0-9]+  sha256: [0-9a-f]{64}$')
UNSIGNED_SHA=$(sha256sum -- "$DEST" | cut -d' ' -f1)
[ "${SZ##* }" = "$UNSIGNED_SHA" ] || die "FAILED at step check the build: the APK's sha256 is not the one the build recorded"
one "$TXT" "^package: ${PACKAGE//./\\.}  versionName: $VE  versionCode: $CODE\$" >/dev/null
echo "release-tag: built $UNSIGNED_NAME, versionCode $CODE, sha256 $UNSIGNED_SHA"

# ---------- 4. sign ----------
STEP=sign
STAGING=$(mktemp -d "$ROOT/.Platurum-$V.partial.XXXXXX")
chmod 755 -- "$STAGING"
APK_NAME="Platurum-$V-$ARCH.apk"
OUT="$STAGING/$APK_NAME"
if [ "$SIGN_WITH" = token ]; then
    if [ "$MODULE" = ykcs11 ]; then
        exec 4<>/dev/tty
        tries=0
        while :; do
            printf 'release-tag: insert the token, then press Enter (nothing is typed here; the PIN comes from the PIN file) ' >&4
            IFS= read -rs line <&4 || { exec 4>&-; die "refused: no answer at the insert prompt"; }
            printf '\n' >&4
            if [ -z "$line" ]; then break; fi
            line=
            tries=$((tries + 1))
            printf 'release-tag: nothing is typed here; the PIN comes from the PIN file\n' >&4
            [ "$tries" -lt 3 ] || { exec 4>&-; die "refused: text was typed at the insert prompt 3 times; nothing was signed"; }
        done
        line=
        exec 4>&-
    fi
    TOK=(--module "$MODULE")
    [ -z "$SOFTHSM_DIR" ] || TOK+=(--softhsm-dir "$SOFTHSM_DIR")
    [ -z "$PCSCD_DIR" ] || TOK+=(--pcscd-dir "$PCSCD_DIR")
    set +e
    bash "$RK" sign --token --expect "$DEV_CERT_FILE" --pin-file "$PIN_FILE" "${TOK[@]}" "$DEST" "$OUT" < /dev/null
    rc=$?
    set -e
    if [ "$rc" = 3 ]; then
        # the marker (D11'): mode 0600, placed whole or not at all; the line says which
        MARKED=0
        if ( set -o noclobber; umask 077; pin_identity "$PIN_FILE" > "$ROOT/.pin-refused.tmp.$$" ); then
            if mv -fT -- "$ROOT/.pin-refused.tmp.$$" "$ROOT/.pin-refused"; then MARKED=1; else rm -f -- "$ROOT/.pin-refused.tmp.$$"; fi
        fi
        if [ "$MARKED" = 1 ]; then
            echo "release-tag: the token refused the PIN: one try was used; nothing is retried. The next run with the same PIN file is refused; check the tries left (make -C contrib/platurum/release token-piv-info), remove $PIN_FILE and write it anew (make token-pin-file)" >&2
        else
            echo "release-tag: the token refused the PIN: one try was used; nothing is retried. The marker $ROOT/.pin-refused could not be written, so the next run with the same PIN file is NOT refused: check the tries left (make -C contrib/platurum/release token-piv-info), remove $PIN_FILE and write it anew (make token-pin-file) before running again" >&2
        fi
        exit 3
    fi
    [ "$rc" = 0 ] || die "FAILED at step sign (exit $rc): release-key.sh sign --token"
    rm -f -- "$ROOT/.pin-refused"
    SIGNED_WITH="token ($MODULE)"
else
    set +e
    bash "$RK" sign --keystore "$KEY_DIR/developer.p12" --name developer --expect "$DEV_CERT_FILE" "${PW_ARGS[@]}" "$DEST" "$OUT" < /dev/null
    rc=$?
    set -e
    [ "$rc" = 0 ] || die "FAILED at step sign (exit $rc): release-key.sh sign --keystore"
    SIGNED_WITH=keystore
fi

# ---------- 5. verify ----------
STEP=verify
verify_signed() {   # verify_signed FILE CERT_FILE EXPECTED
    local out rc
    set +e
    out=$(bash "$RK" verify --expect "$2" "$1" < /dev/null)
    rc=$?
    set -e
    printf '%s\n' "$out"
    [ "$rc" = 0 ] || die "FAILED at step verify (exit $rc): release-key.sh verify $1"
    [ "$(printf '%s\n' "$out" | sed -n 's/^certificate SHA-256: //p')" = "$3" ] \
        || die "FAILED at step verify: $1 is not signed by $3"
}
verify_signed "$OUT" "$DEV_CERT_FILE" "$DEV_CERT"
APK_SHA=$(sha256sum -- "$OUT" | cut -d' ' -f1)

# ---------- 6. the AAB ----------
STEP="sign the AAB"
AAB_NAME=""
if [ -n "$AAB" ]; then
    AAB_NAME="Platurum-$V.aab"
    set +e
    bash "$RK" sign --keystore "$KEY_DIR/upload.p12" --name upload --expect "$KEY_DIR/upload.cert-sha256" "${UP_PW_ARGS[@]}" \
        "$AAB" "$STAGING/$AAB_NAME" < /dev/null
    rc=$?
    set -e
    [ "$rc" = 0 ] || die "FAILED at step sign the AAB (exit $rc): release-key.sh sign --keystore upload"
    verify_signed "$STAGING/$AAB_NAME" "$KEY_DIR/upload.cert-sha256" "$UP_CERT"
    AAB_SHA=$(sha256sum -- "$STAGING/$AAB_NAME" | cut -d' ' -f1)
else
    echo "release-tag: AAB: no AAB build exists yet (BR-182); nothing signed with the upload key"
fi

# ---------- 7. the files ----------
STEP="write the files"
DATE=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
(
    set -o noclobber
    cd -- "$STAGING"
    if [ -n "$AAB_NAME" ]; then sha256sum -- "$APK_NAME" "$AAB_NAME" > SHA256SUMS; else sha256sum -- "$APK_NAME" > SHA256SUMS; fi
    printf '%s\n' "$DEV_CERT" > developer-cert-sha256.txt
    {
        echo "tag: $TAG"
        echo "commit: $COMMIT"
        echo "versionName: $V"
        echo "versionCode: $CODE"
        echo "abi: $ARCH"
        echo "package: $PACKAGE"
        echo "apk: $APK_NAME"
        echo "apk-sha256: $APK_SHA"
        echo "unsigned-apk-sha256: $UNSIGNED_SHA"
        echo "unsigned-build: ${DEST#"$(dirname -- "$AREA_OUT")"/}"
        echo "signed-with: $SIGNED_WITH"
        echo "developer-cert-sha256: $DEV_CERT"
        echo "rehearsal: $REHEARSAL_WORD"
        if [ -n "$AAB_NAME" ]; then
            echo "aab: $AAB_NAME (given on the command line, not built by this run; its versionCode not read: BR-182)"
            echo "aab-sha256: $AAB_SHA"
            echo "upload-cert-sha256: $UP_CERT"
        else
            echo "aab: none (no AAB build exists yet: BR-182)"
        fi
        echo "date: $DATE"
    } > manifest.txt
    chmod 644 -- SHA256SUMS developer-cert-sha256.txt manifest.txt
)
cp -- "$STAGING/manifest.txt" "$TMPD/manifest.txt"

# ---------- 8. log the code (under the log's lock, everything re-checked) ----------
STEP="log the code"
exec 8<"$LOG"
flock -w 60 8 || die "FAILED at step log the code: the codes log $LOG stays locked"
NOW=$(git -C "$REPO" rev-parse --verify --quiet "refs/tags/$TAG^{commit}" || true)
[ "$NOW" = "$COMMIT" ] || die "refused: tag $TAG moved during the run ($COMMIT → ${NOW:-gone}); nothing is logged"
check_codes
[ ! -e "$FINAL" ] && [ ! -L "$FINAL" ] || die "refused: $FINAL appeared during the run; a release is never overwritten"
LINE="$CODE apk $ARCH $V $TAG $COMMIT $DATE $DEV_CERT"
# no signal between the append and LOGGED=1: the trap would remove the staging of a logged code (D3 step 9)
trap '' INT TERM HUP
printf '%s\n' "$LINE" >> "$LOG"
LOGGED=1
trap 'exit 130' INT TERM HUP
exec 8<&-
echo "release-tag: logged in $LOG: $LINE"

# ---------- 9. place ----------
STEP=place
mv --no-clobber -T -- "$STAGING" "$FINAL" || die "FAILED at step place: could not move $STAGING to $FINAL"
[ ! -e "$STAGING" ] && cmp -s -- "$FINAL/manifest.txt" "$TMPD/manifest.txt" \
    || die "FAILED at step place: $STAGING was not moved to $FINAL"
SUCCESS=1
STEP=done
echo "release-tag: OK: $FINAL"
( cd -- "$FINAL" && ls -l )
echo "release-tag: SHA256SUMS:"; cat -- "$FINAL/SHA256SUMS"
echo "release-tag: developer certificate SHA-256: $DEV_CERT"
if [ "$REHEARSAL" = 0 ]; then
    echo "release-tag: commit the new line of $LOG_PATH_IN_REPO (git add $LOG_PATH_IN_REPO && git commit)"
fi
