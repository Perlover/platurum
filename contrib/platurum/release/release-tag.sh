#!/usr/bin/env bash
{ set +x; } 2>/dev/null   # nothing secret is ever held here; still, a caller's `bash -x` traces nothing below
# Platurum release: one command turns a tag into the signed release files for the website and Google Play.
#
# usage: release-tag.sh TAG [--sign both|aab|apk] [--key-dir DIR] [--sign-with token|keystore] [--out-root DIR]
#                           [--seed-cache DIR]
#        release-tag.sh TAG --export DIR [--out-root DIR]
#        release-tag.sh TAG --finish SIGNED.apk [--key-dir DIR] [--out-root DIR]
#        rehearsal only: [--arch x86_64] [--module softhsm --softhsm-dir DIR] [--pcscd-dir DIR] [--codes-log FILE]
#   TAG           vMAJOR.MINOR.PATCH: a tag of this repository on the local branch platurum whose commit carries
#                 PLATURUM_VERSION = MAJOR.MINOR.PATCH
#   --sign        both (default): the APK for the website and the AAB for Google Play, in Platurum-<version>/;
#                 aab: only the AAB, signed with the upload key FILE (upload.password required: never a prompt, no
#                 token, no PIN, no terminal), in Platurum-<version>-aab/, and the unsigned APK kept for --export in
#                 <root>/.pending/Platurum-<version>-apk/ (its versionCode is not spent yet);
#                 apk: only the APK, signed with the developer key, in Platurum-<version>-apk/.
#                 Every mode builds both files (the AAB's permissions are compared with the APK's).
#   --export      write the pending unsigned APK of TAG and its .sha256 into DIR (e.g. a Syncthing folder) for
#                 signing on another computer (make token-sign there); nothing is logged
#   --finish      accept SIGNED.apk only if it is the pending unsigned APK of TAG byte for byte plus a v2 + v3 signing
#                 block of the developer certificate (apk-entries.py, then release-key.sh verify); log its versionCode
#                 and place Platurum-<version>-apk/
#   --key-dir     the key directory (default ~/.local/share/platurum-release): developer.cert-sha256 and its image
#                 pin, developer.token-pin (token) or developer.p12 (+ developer.password, else typed) (keystore);
#                 always the Play upload key: upload.p12, upload.cert-sha256 and its image pin, upload.password (else
#                 typed)
#   --sign-with   token (default: release-key.sh sign --token, the YubiKey) or keystore (the .p12, e.g. from KeePass)
#   --out-root    where the release directory Platurum-<version>/ is made (default ~/platurum-releases)
#   --seed-cache  passed to build-release-apk.sh, resolved (a first build without a cache takes hours); never the key
#                 directory, the default one, any key file of either (whatever --sign-with), inside one of them or
#                 around one
#   --codes-log   the log of released versionCodes (default: released-codes.txt next to this script, in the
#                 repository); any other file makes the run a REHEARSAL
#
# The release order (README "The release order", BR-534): commit the raised PLATURUM_VERSION, smoke THAT commit (make
# -C contrib/platurum/emulator smoke REF=<commit>, every scenario), tag that same commit, then this script.
# Steps (README "The release command"): check everything that can be checked before a build (the tag, the branch, the
# version, a green emulator smoke of the tag's commit by an unmodified harness — also for --finish and a rehearsal, not
# for --export —, the versionCodes this run spends — the APK's, the AAB's or both — against the codes already
# released: each above every code of its own kind, never the other kind's, its version not below any released one;
# the release root and directory, the key files, a terminal) → build the release-unsigned APK and then the AAB of the tag's commit
# (contrib/platurum/build-release-apk.sh, which takes the build lock itself) → cross-check what was built (both records,
# and the AAB's permissions = the APK's without REQUEST_IGNORE_BATTERY_OPTIMIZATIONS) → sign the APK with the developer
# key (release-key.sh) → verify it → sign the AAB with the upload key FILE (release-key.sh sign --keystore … --name
# upload; never the token) → verify it, and that it is the unsigned AAB plus its signature (aab-entries.py) → write
# SHA256SUMS, developer-cert-sha256.txt and manifest.txt → log both versionCodes → place the directory (--sign aab and
# --sign apk: the steps of their one file, its one code; --sign aab then keeps the unsigned APK). Nothing is
# overwritten: an existing release directory or a released code refuses the run. Any step's failure stops the run;
# exit 3: the token refused the PIN (one try used, nothing retried). Of the key directory this script reads only the
# public certificate digest files; the PIN, password and keystore files are checked by name and stat and their paths
# handed to release-key.sh. A codes log inside the key directory, resolving to one of its files, or named *.token-pin,
# *.password or *.p12 is refused before it is read, and a malformed log line is named by its number, never printed.
# The builders' output (stdout and stderr) reaches the terminal as printable ASCII only.
# A rehearsal (--module softhsm, --arch x86_64, or a --codes-log that is not the repository's) needs its own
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
BATTERY=REQUEST_IGNORE_BATTERY_OPTIMIZATIONS
ENTRIES="$SELF_DIR/aab-entries.py"
APK_ENTRIES="$SELF_DIR/apk-entries.py"
# what reaches the terminal of the builders' output: printable ASCII, tab and newline (no escape sequence of a build)
term() { LC_ALL=C tr -cd '\011\012\040-\176'; }

# ---------- arguments ----------
TAG=""; KEY_DIR=""; SIGN_WITH=token; ROOT=""; SEED=""; ARCH=arm64-v8a; MODULE=""; SOFTHSM_DIR=""; PCSCD_DIR=""
CODES_LOG=""; SIGN=both; ACTION=run; EXPORT=""; SIGNED=""; SIGN_GIVEN=0; SIGN_WITH_GIVEN=0
need() { [ "$1" -ge 2 ] || die "$2 needs a value"; }
while [ $# -gt 0 ]; do
    case "$1" in
        --key-dir) need $# "$1"; KEY_DIR=$2; shift 2 ;;
        --sign-with) need $# "$1"; SIGN_WITH=$2; SIGN_WITH_GIVEN=1; shift 2 ;;
        --sign) need $# "$1"; SIGN=$2; SIGN_GIVEN=1; shift 2 ;;
        --export) need $# "$1"; [ "$ACTION" = run ] || die "refused: give one of --export and --finish"; ACTION=export; EXPORT=$2; shift 2 ;;
        --finish) need $# "$1"; [ "$ACTION" = run ] || die "refused: give one of --export and --finish"; ACTION=finish; SIGNED=$2; shift 2 ;;
        --out-root) need $# "$1"; ROOT=$2; shift 2 ;;
        --seed-cache) need $# "$1"; SEED=$2; shift 2 ;;
        --arch) need $# "$1"; ARCH=$2; shift 2 ;;
        --module) need $# "$1"; MODULE=$2; shift 2 ;;
        --softhsm-dir) need $# "$1"; SOFTHSM_DIR=$2; shift 2 ;;
        --pcscd-dir) need $# "$1"; PCSCD_DIR=$2; shift 2 ;;
        --codes-log) need $# "$1"; CODES_LOG=$2; shift 2 ;;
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


# read_log FILE NAME: validates one codes log; appends its codes to ACC_CODES ("CODE KIND"), its certificates to
# ACC_CERTS and its data lines to ACC_LINES (runs in this shell, so that a refusal stops the run). A malformed line is
# named by its number only: a file given as a log by mistake may hold a secret.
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
        ACC_CODES+=("${BASH_REMATCH[1]} ${BASH_REMATCH[2]}"); ACC_CERTS+=("${BASH_REMATCH[11]}"); ACC_LINES+=("$line")
    done < "$f"
}

# note_partials LOGGED_LINE...: the stagings that interrupted runs left in the root are never reused (D3). One whose
# manifest is the release of a line on a codes log (this run's own, and the repository's: a real run killed after
# logging its code may have left it in a root a rehearsal now uses) is a whole release: it is moved by hand to
# Platurum-<the staging's version>. Any other is deleted by hand.
mfield() {   # mfield MANIFEST KEY -> the value of its first "KEY: " line, or nothing
    awk -v k="$2: " 'index($0, k) == 1 { print substr($0, length(k) + 1); exit }' "$1" 2>/dev/null || true
}
note_partials() {
    local p m want vn l hit kind sfx code
    for p in "$ROOT"/.Platurum-*.partial.*; do
        [ -e "$p" ] || continue
        want=""; vn=""; hit=0; sfx=""
        m="$p/manifest.txt"
        if [ -f "$m" ]; then
            vn=$(mfield "$m" versionName)
            # the line its run logged, by the manifest's kind (D8): an AAB-only staging logged its aab-versionCode
            kind=$(mfield "$m" kind)
            case "$kind" in
                aab) sfx=-aab; code=$(mfield "$m" aab-versionCode); kind=aab ;;
                apk) sfx=-apk; code=$(mfield "$m" versionCode); kind=apk ;;
                *) code=$(mfield "$m" versionCode); kind=apk ;;
            esac
            want="$code $kind $(mfield "$m" abi) $vn $(mfield "$m" tag) $(mfield "$m" commit) $(mfield "$m" date) $(mfield "$m" developer-cert-sha256)"
            for l in "$@"; do [ "$l" != "$want" ] || hit=1; done
        fi
        if [ "$hit" = 1 ]; then
            echo "release-tag: note: $p holds the release logged as versionCode ${want%% *}: move it to $ROOT/Platurum-$vn$sfx by hand (it is not reused)"
        else
            echo "release-tag: note: $p is left by an interrupted run; it is not reused (delete it by hand)"
        fi
    done
}

# read_root_manifests: the release directories of the root (D5''); appends their codes to ACC_CODES ("CODE KIND");
# refuses a broken one, or one of the other kind (rehearsal vs real, D9''). Three names (BR-366): Platurum-<V> (both
# files; no kind: line), Platurum-<V>-aab (kind: aab, its aab-versionCode only) and Platurum-<V>-apk (kind: apk, its
# versionCode only); any other name in the root is not a release directory and is skipped.
MANIFEST_NAME_RE='^Platurum-(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-aab|-apk)?$'
read_root_manifests() {
    local e b m r form kl
    [ -d "$ROOT" ] || return 0
    for e in "$ROOT"/Platurum-*; do
        [ -e "$e" ] || [ -L "$e" ] || continue
        b=$(basename -- "$e")
        [[ "$b" =~ $MANIFEST_NAME_RE ]] || continue
        form=${BASH_REMATCH[4]#-}
        m="$e/manifest.txt"
        [ -d "$e" ] && [ ! -L "$e" ] && [ -f "$m" ] || die "refused: $e is not a release directory with a manifest.txt"
        kl=$(grep -c '^kind:' "$m" || true)
        if [ -z "$form" ]; then
            [ "$kl" = 0 ] || die "refused: $m of a release of both files may not hold a kind: line"
        else
            [ "$kl" = 1 ] && grep -qx "kind: $form" "$m" || die "refused: $m must hold the one line kind: $form"
        fi
        if [ "$form" = aab ]; then
            [ "$(grep -c '^versionCode:' "$m" || true)" = 0 ] || die "refused: $m of an AAB release may not hold a versionCode line"
        else
            [ "$(grep -cE '^versionCode: [1-9][0-9]{0,9}$' "$m" || true)" = 1 ] && [ "$(grep -c '^versionCode:' "$m" || true)" = 1 ] \
                || die "refused: $m must hold exactly one versionCode line"
        fi
        r=$(grep -E '^rehearsal: (yes|no)$' "$m" || true)
        [ "$(grep -c '^rehearsal:' "$m" || true)" = 1 ] && [ -n "$r" ] || die "refused: $m must hold one rehearsal: line"
        [ "${r#rehearsal: }" = "$REHEARSAL_WORD" ] \
            || die "refused: $m has rehearsal: ${r#rehearsal: }; this run (rehearsal: $REHEARSAL_WORD) may not share its root"
        [ "$form" = aab ] || ACC_CODES+=("$(sed -n 's/^versionCode: //p' "$m") apk")
        # the AAB's code (BR-182): none in a manifest written before the AAB existed, else exactly one well-formed line
        case "$(grep -c '^aab-versionCode:' "$m" || true)/$form" in
            0/aab) die "refused: $m of an AAB release must hold one aab-versionCode line" ;;
            0/*) ;;
            1/apk) die "refused: $m of an APK release may not hold an aab-versionCode line" ;;
            1/*) grep -qE '^aab-versionCode: [1-9][0-9]{0,9}$' "$m" || die "refused: $m holds a malformed aab-versionCode line"
               ACC_CODES+=("$(sed -n 's/^aab-versionCode: //p' "$m") aab") ;;
            *) die "refused: $m must hold at most one aab-versionCode line" ;;
        esac
    done
}

# vname CODE: the version a release versionCode stands for (get_apk_versioncode.py: version * 10 + the ABI digit)
vname() { local v=$(( 10#$1 / 10 )); echo "$(( v / 10000 )).$(( v / 100 % 100 )).$(( v % 100 ))"; }

# code_refusal KIND CODE: the rule of a new code (BR-366 D5) against SRC_CODES ("CODE KIND", gathered by
# check_codes); prints the refusal, or nothing. In order: (a) above every code of its own kind, (b) not released as
# the other kind, (c) its version not below the version of any released code. Codes of one version may so be
# released in either order (the AAB's 100020 after the APK's 100023, and back), each kind only grows, no code twice.
code_refusal() {
    local kind=$1 code=$2 K O e c k hi=0 hv=0
    K=${kind^^}; [ "$kind" = apk ] && O=AAB || O=APK
    for e in "${SRC_CODES[@]}"; do
        c=${e% *}; k=${e#* }
        if [ "$k" = "$kind" ] && (( 10#$c > 10#$hi )); then hi=$c; fi
    done
    if (( 10#$code <= 10#$hi )); then
        echo "refused: versionCode $code of $TAG (the $K) is not above every $K code already released (highest: $hi)"; return
    fi
    for e in "${SRC_CODES[@]}"; do
        c=${e% *}; k=${e#* }
        if [ "$k" != "$kind" ] && (( 10#$c == 10#$code )); then
            echo "refused: versionCode $code of $TAG (the $K) is already released as an $O"; return
        fi
        if (( 10#$c / 10 > 10#$hv / 10 )); then hv=$c; fi
    done
    if (( 10#$code / 10 < 10#$hv / 10 )); then
        echo "refused: versionCode $code of $TAG (the $K) belongs to version $(vname "$code"), below version $(vname "$hv") already released (versionCode $hv)"
    fi
}

# check_codes [notes]: the codes of this run's kinds (CHECK_KINDS: apk, aab or both) against this run's sources (D5,
# D9, BR-366 D5) and the certificate rule (D10, D10'); dies on any violation. Sets SRC_CODES. With "notes" (preflight)
# it names the root's leftover stagings first.
check_codes() {
    local codes=() certs=() lines=() replines=() c cert k why
    # the repository's logs: the working tree and the tip of platurum (D5: a stale checkout; D10: the key's certificate)
    ACC_CODES=(); ACC_CERTS=(); ACC_LINES=()
    read_log "$REPO_LOG" "$REPO_LOG"
    if git -C "$REPO" cat-file -e "refs/heads/platurum:$LOG_PATH_IN_REPO" 2>/dev/null; then
        git -C "$REPO" show "refs/heads/platurum:$LOG_PATH_IN_REPO" > "$TMPD/tip-log"
        read_log "$TMPD/tip-log" "platurum:$LOG_PATH_IN_REPO"
    elif [ "$REHEARSAL" = 0 ]; then
        die "refused: the branch platurum has no $LOG_PATH_IN_REPO"
    fi
    certs=("${ACC_CERTS[@]}"); replines=("${ACC_LINES[@]}")
    if [ "$REHEARSAL" = 0 ]; then
        codes=("${ACC_CODES[@]}"); lines=("${ACC_LINES[@]}")
    else
        # a rehearsal counts only its own log (D9): an already released version can be rehearsed
        ACC_CODES=(); ACC_CERTS=(); ACC_LINES=()
        read_log "$LOG" "$LOG"
        codes=("${ACC_CODES[@]}"); lines=("${ACC_LINES[@]}" "${replines[@]}")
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
    SRC_CODES=()
    for c in "${codes[@]}"; do
        [[ "$c" =~ ^[1-9][0-9]{0,9}\ (apk|aab)$ ]] || die "refused: bad versionCode '${c% *}' in a source of the codes"
        SRC_CODES+=("$c")
    done
    for k in $CHECK_KINDS; do
        if [ "$k" = apk ]; then why=$(code_refusal apk "$CODE"); else why=$(code_refusal aab "$AAB_CODE"); fi
        [ -z "$why" ] || die "$why"
    done
}
# highest_code: the highest code of SRC_CODES, any kind (the preflight line)
highest_code() {
    local e m=0
    for e in "${SRC_CODES[@]}"; do if (( 10#${e% *} > 10#$m )); then m=${e% *}; fi; done
    echo "$m"
}


# ---------- cleanup ----------
TMPD=""; STAGING=""; LOGGED=0; SUCCESS=0; LOCKED=0; PSTAGING=""; LOG_CODE=""
cleanup() {
    if [ -n "$STAGING" ] && [ -e "$STAGING" ] && [ "$SUCCESS" != 1 ]; then
        if [ "$LOGGED" = 1 ]; then
            # the code and the folder of this run's kind (D8): both and apk name the APK's code, aab the AAB's
            echo "release-tag: code ${LOG_CODE:-$CODE} is logged; the files are in $STAGING (move it to $FINAL by hand)" >&2
        else
            rm -rf -- "$STAGING"
        fi
    fi
    # the pending APK's staging is never a release: removed whatever happened
    if [ -n "$PSTAGING" ] && [ -e "$PSTAGING" ]; then rm -rf -- "$PSTAGING"; fi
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
case "$SIGN" in both|aab|apk) ;; *) die "refused: --sign must be both, aab or apk" ;; esac
if [ "$ACTION" != run ]; then
    # export and finish sign nothing here and build nothing
    [ "$SIGN_GIVEN$SIGN_WITH_GIVEN" = 00 ] || die "refused: --sign and --sign-with are for a release run, not --$ACTION"
    [ -z "$SEED$MODULE$SOFTHSM_DIR$PCSCD_DIR" ] || die "refused: --seed-cache, --module, --softhsm-dir and --pcscd-dir are for a release run, not --$ACTION"
    SIGN_WITH=none
elif [ "$SIGN" = aab ]; then
    # the AAB alone is signed with the upload key FILE: no token, no PIN, no developer keystore
    [ "$SIGN_WITH" = token ] || die "refused: --sign aab signs only with the upload key file; --sign-with keystore is for the APK"
    [ -z "$MODULE$SOFTHSM_DIR$PCSCD_DIR" ] || die "refused: --module, --softhsm-dir and --pcscd-dir are for the APK's token; --sign aab uses none"
    SIGN_WITH=none
fi
# the kinds whose codes this run spends (BR-366 D5)
case "$ACTION/$SIGN" in
    run/both) CHECK_KINDS="apk aab" ;;
    run/aab) CHECK_KINDS=aab ;;
    *) CHECK_KINDS=apk ;;
esac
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

# the emulator smoke (BR-534): nothing is built, signed, logged or placed for a commit without a green smoke of it —
# ONE run in the main checkout's evidence (.apk-build/emulator-runs/<run>/part-<k>/verdict.json, every session of it; a run
# of before BR-553: <run>/verdict.json; contrib/platurum/emulator README "Evidence") with target smoke, ref = the commit's
# full sha, result green, exit 0, every scenario of the harness AT THAT COMMIT green (a smoke narrowed by ONLY= is not
# one), run by a committed harness (harness.commit not ending in -dirty), and accepted by the harness's own validation
# (emu.py verdict). Judged by this checkout's emu.py
# smoke-gate. A rehearsal is gated as a release (no flag, no other log skips it); --finish too (it spends the APK's
# code and places a release); --export builds, signs and spends nothing.
STEP=emulator-smoke
if [ "$ACTION" != export ]; then
    EMU_PY="$REPO/contrib/platurum/emulator/emu.py"
    [ -f "$EMU_PY" ] || die "refused: no emulator harness in $REPO (contrib/platurum/emulator/emu.py): the smoke of $TAG cannot be judged"
    if ! GATE_OUT=$(python3 -I -B "$EMU_PY" smoke-gate --repo "$REPO" --commit "$COMMIT" \
            --runs "$MAIN/.apk-build/emulator-runs" 2>&1); then
        # its lines, printable ASCII only (a verdict's fields are quoted in them), each as a line of this script
        GATE_OUT=$(printf '%s\n' "$GATE_OUT" | LC_ALL=C tr -cd '\n -~')
        [[ "$GATE_OUT" == refused:* ]] || GATE_OUT="refused: the emulator smoke of $COMMIT could not be judged (emu.py smoke-gate failed)"
        die "$(printf '%s\n' "$GATE_OUT" | sed '2,$s/^/release-tag: /')"
    fi
    echo "release-tag: $(printf '%s\n' "$GATE_OUT" | LC_ALL=C tr -cd '\n -~')"
fi
mkdir "$TMPD/v"
git -C "$REPO" archive "$COMMIT" electrum/version.py contrib/android/get_apk_versioncode.py | tar -x -C "$TMPD/v"
CODE=$(python3 -I -B "$TMPD/v/contrib/android/get_apk_versioncode.py" --release "$ARCH") \
    || die "refused: no release versionCode for $V on $ARCH"
[[ "$CODE" =~ ^[1-9][0-9]{0,9}$ ]] || die "refused: unexpected versionCode '$CODE'"
# the Google Play bundle's code (BR-182): the release scheme's digit of null, 0, whatever ABI the bundle carries
AAB_CODE=$(python3 -I -B "$TMPD/v/contrib/android/get_apk_versioncode.py" --release null) \
    || die "refused: no release versionCode for the AAB of $V"
[[ "$AAB_CODE" =~ ^[1-9][0-9]{0,9}$ ]] || die "refused: unexpected versionCode '$AAB_CODE' of the AAB"
[ "$AAB_CODE" != "$CODE" ] || die "refused: the APK and the AAB of $V would share versionCode $CODE"

# the release notes (BR-256, design whats-new v2 8.6): a version above WHATSNEW_FLOOR (the last one without "What's
# new"; electrum/gui/qml/qenews.py and contrib/platurum/release-notes/check.py carry the same number) is released only
# with complete notes for itself and for every version up to it: en.txt and one file per language of locale/po, in the
# format — checked by the commit's own check.py on the commit's own files, before anything is built (a release run; export
# and finish handle a build that passed it)
STEP=release-notes
WHATSNEW_FLOOR=1.0.0
if [ "$ACTION" = run ] && [ "$V" != "$WHATSNEW_FLOOR" ] && [ "$(printf '%s\n' "$WHATSNEW_FLOOR" "$V" | sort -V | tail -n 1)" = "$V" ]; then
    git -C "$REPO" cat-file -e "$COMMIT:contrib/platurum/release-notes/check.py" 2>/dev/null \
        || die "refused: release notes of $V: no contrib/platurum/release-notes in $TAG ($COMMIT)"
    mkdir "$TMPD/n"
    git -C "$REPO" archive "$COMMIT" contrib/platurum/release-notes contrib/platurum/locale/po | tar -x -C "$TMPD/n"
    if ! NOTES_OUT=$(python3 -I -B "$TMPD/n/contrib/platurum/release-notes/check.py" --root "$TMPD/n" --release "$V" 2>&1); then
        # its refusal lines, printable ASCII only (as every builder's output here), each as a line of this script
        NOTES_REFUSED=$(printf '%s\n' "$NOTES_OUT" | grep '^refused: ' | LC_ALL=C tr -cd '\n -~' || true)
        [ -n "$NOTES_REFUSED" ] || NOTES_REFUSED="refused: release notes of $V: the check of the notes failed"
        die "$(printf '%s\n' "$NOTES_REFUSED" | sed '2,$s/^/release-tag: /')"
    fi
fi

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
    [ "$ACTION" = export ] || [ -n "$KEY_DIR" ] || die "refused: a rehearsal needs --key-dir (not the default key directory)"
    R=$(realpath -m -- "$ROOT")
    if [ -n "$DEF_ROOT_R" ]; then
        ! is_within "$R" "$DEF_ROOT_R" || die "refused: a rehearsal root may not be the default release root or inside it: $ROOT"
        ! is_within "$DEF_ROOT_R" "$R" || die "refused: a rehearsal root may not contain the default release root: $ROOT"
    fi
    [ -z "$DEF_KEYS_R" ] || [ -z "$KEY_DIR" ] || [ "$(realpath -m -- "$KEY_DIR")" != "$DEF_KEYS_R" ] \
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
# the release directory of this run's kind (BR-366 D2): both files, the AAB alone, the APK alone
case "$ACTION/$SIGN" in
    run/both) SFX="" ;;
    run/aab) SFX=-aab ;;
    *) SFX=-apk ;;
esac
FINAL="$ROOT/Platurum-$V$SFX"
if [ "$ACTION" != export ]; then
    [ ! -e "$FINAL" ] && [ ! -L "$FINAL" ] || die "refused: $FINAL already exists; a release is never overwritten"
fi
# the root's leftover stagings are named with the codes (check_codes notes, below)

# the pending unsigned APK of TAG (BR-366 D3): kept by --sign aab, read by --export and --finish
PEND="$ROOT/.pending/Platurum-$V-apk"
UNSIGNED_NAME="Platurum-$V-$ARCH-release-unsigned.apk"
pfield() { mfield "$PEND/pending.txt" "$1"; }
# pend_check: the pending directory is whole and is TAG's: every field of pending.txt, our APK's sha256 = pending.txt's
# = the copied build record's (D3'); sets P_SHA, P_BUILD, P_CERT, P_APK
pend_check() {
    local rec sz
    [ -d "$PEND" ] && [ ! -L "$PEND" ] && [ -f "$PEND/pending.txt" ] \
        || die "refused: no unsigned APK of $TAG is kept in $PEND; make release TAG=$TAG SIGN=aab keeps one (or sign the website APK on this computer: SIGN=apk)"
    [ "$(pfield kind)" = pending-apk ] && [ "$(pfield tag)" = "$TAG" ] && [ "$(pfield commit)" = "$COMMIT" ] \
        && [ "$(pfield versionName)" = "$V" ] && [ "$(pfield versionCode)" = "$CODE" ] && [ "$(pfield abi)" = "$ARCH" ] \
        && [ "$(pfield package)" = "$PACKAGE" ] && [ "$(pfield rehearsal)" = "$REHEARSAL_WORD" ] \
        || die "refused: $PEND/pending.txt is not the pending APK of $TAG ($COMMIT, versionCode $CODE, $ARCH, rehearsal: $REHEARSAL_WORD); nothing was changed"
    P_SHA=$(pfield unsigned-apk-sha256); P_BUILD=$(pfield unsigned-build); P_CERT=$(pfield developer-cert-sha256)
    [[ "$P_SHA" =~ ^[0-9a-f]{64}$ ]] && [[ "$P_CERT" =~ ^[0-9a-f]{64}$ ]] && [ -n "$P_BUILD" ] \
        || die "refused: $PEND/pending.txt is malformed; nothing was changed"
    P_APK="$PEND/$UNSIGNED_NAME"; rec="$PEND/${UNSIGNED_NAME%.apk}.txt"
    [ -f "$P_APK" ] && [ ! -L "$P_APK" ] && [ -f "$rec" ] || die "refused: $PEND lacks $UNSIGNED_NAME or its build record; nothing was changed"
    sz=$(grep -E '^size bytes: [0-9]+  sha256: [0-9a-f]{64}$' "$rec" || true)
    [ "$(sha256sum -- "$P_APK" | cut -d' ' -f1)" = "$P_SHA" ] && [ "${sz##* }" = "$P_SHA" ] \
        || die "refused: the kept unsigned APK in $PEND is not the build recorded with it (its sha256 differs); nothing was changed — build the website APK again: make release TAG=$TAG SIGN=apk"
}
# root_lock: the root's lock for export and finish — taken at once, or refused with what to do (P4: a release run keeps
# its own refusal line)
root_lock() {
    mkdir -p -- "$ROOT"
    exec 7>>"$ROOT/.release.lock"
    flock -n 7 || die "refused: a release run holds $ROOT/.release.lock (a build is running); nothing was changed — run the same command again when it has ended"
}
# in_git DIR: 0 if the existing directory DIR is inside a git work tree or a git dir
in_git() {
    [ "$(git -C "$1" rev-parse --is-inside-work-tree 2>/dev/null || true)" = true ] \
        || [ "$(git -C "$1" rev-parse --is-inside-git-dir 2>/dev/null || true)" = true ]
}

if [ "$ACTION" = export ]; then
    # ---------- export: the pending unsigned APK and its sha256 into DIR, for the token on another computer ----------
    STEP=export
    pend_check
    # A6: the pending's code must still be releasable (the token is never touched for a dead file); the certificate rule
    # with the pending's developer certificate
    DEV_CERT=$P_CERT
    CHECK_KINDS=""
    check_codes
    WHY=$(code_refusal apk "$CODE")
    [ -z "$WHY" ] || die "refused: the kept unsigned APK of $TAG can no longer be released (${WHY#refused: }); nothing was exported — release the website APK of a newer version instead (make release TAG=<newer> SIGN=apk, or its SIGN=aab and export)"
    E=$(realpath -e -- "$EXPORT") || die "refused: the export directory does not exist: $EXPORT"
    [ -d "$E" ] || die "refused: the export directory is not a directory: $EXPORT"
    ! in_git "$E" || die "refused: the export directory $EXPORT is inside a git work tree"
    XNAME="Platurum-$V-$ARCH-unsigned.apk"
    for f in "$E/$XNAME" "$E/$XNAME.sha256"; do
        [ ! -e "$f" ] && [ ! -L "$f" ] || die "refused: $f already exists; nothing is overwritten"
    done
    root_lock
    pend_check
    STAGING=$(mktemp "$E/.$XNAME.XXXXXX")
    cp -- "$P_APK" "$STAGING"
    chmod 644 -- "$STAGING"
    [ "$(sha256sum -- "$STAGING" | cut -d' ' -f1)" = "$P_SHA" ] || die "FAILED at step export: the copy in $E is not the kept APK"
    ln -T -- "$STAGING" "$E/$XNAME" || die "refused: $E/$XNAME appeared during the export; nothing is overwritten"
    rm -f -- "$STAGING"; STAGING=""
    ( set -o noclobber; printf '%s  %s\n' "$P_SHA" "$XNAME" > "$E/$XNAME.sha256" ) \
        || die "FAILED at step export: could not write $E/$XNAME.sha256"
    chmod 644 -- "$E/$XNAME.sha256"
    SUCCESS=1
    echo "release-tag: exported $E/$XNAME (sha256 $P_SHA; versionCode $CODE is not spent yet)"
    echo "release-tag: on the computer with the token: make -C contrib/platurum/release token-sign IN=$E/$XNAME OUT=$E/Platurum-$V-$ARCH.apk"
    echo "release-tag: then here: make -C contrib/platurum/release release-finish TAG=$TAG SIGNED=$E/Platurum-$V-$ARCH.apk"
    exit 0
fi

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
# its pin is for signing or verifying an APK; --sign aab only logs the certificate (Play signs with that key, PEPK)
[ "$ACTION/$SIGN" = run/aab ] || need_pin "$DEV_CERT_FILE"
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
elif [ "$SIGN_WITH" = keystore ]; then
    need_file "$KEY_DIR/developer.p12" "developer keystore"
    if [ -f "$KEY_DIR/developer.password" ]; then PW_ARGS=(--password-file "$KEY_DIR/developer.password")
    else has_tty || die "refused: no developer.password in $KEY_DIR and no terminal to type it"; PW_ARGS=(--password-tty); fi
fi
# the Play upload key (BR-182): a run that makes the AAB signs it with this key FILE only (never the token)
UP_PW_ARGS=()
if [ "$ACTION" = run ] && [ "$SIGN" != apk ]; then
    need_file "$KEY_DIR/upload.p12" "upload keystore"
    need_file "$KEY_DIR/upload.cert-sha256" "upload certificate file"
    need_pin "$KEY_DIR/upload.cert-sha256"
    UP_CERT=$(cert_of "$KEY_DIR/upload.cert-sha256")
    if [ -f "$KEY_DIR/upload.password" ]; then UP_PW_ARGS=(--password-file "$KEY_DIR/upload.password")
    elif [ "$SIGN" = aab ]; then
        # an AAB-only run is meant to run unattended (from the phone, through the chain): never a prompt
        die "refused: no upload.password in $KEY_DIR: SIGN=aab never asks for the upload key's password; write it once with make -C contrib/platurum/release password-file (README \"Google Play\")"
    else has_tty || die "refused: no upload.password in $KEY_DIR and no terminal to type it"; UP_PW_ARGS=(--password-tty); fi
fi
# the secret files of this run, resolved: never inside a git work tree or a Syncthing folder — the release clone is a git
# work tree that a networked build container mounts read-write (release-key.sh refuses them too, but only when it signs)
SECRETS=()
for f in developer.p12 developer.password developer.token-pin upload.p12 upload.password; do
    [ -e "$KEY_DIR/$f" ] || continue
    case "$f" in
        developer.p12|developer.password) [ "$SIGN_WITH" = keystore ] || continue ;;
        developer.token-pin) [ "$SIGN_WITH" = token ] || continue ;;
    esac
    r=$(realpath -e -- "$KEY_DIR/$f") || die "refused: $KEY_DIR/$f does not resolve"
    guard_private "$r" "the key file"
    SECRETS+=("$r")
done
# the build cache seed (BR-243): it is copied into the clone, which the networked build container mounts read-write —
# never the key directory, the default one, any key file of the key directory (this run's or the other mode's: a
# developer.p12 next to a token run is still a key), inside any of them or around any of them; the builder gets the
# path resolved here (S), so a link retargeted after this check is not followed again
S=""
if [ -n "$SEED" ]; then
    safe_path "$SEED"
    S=$(realpath -e -- "$SEED") || die "refused: --seed-cache directory does not exist: $SEED"
    # the key files of KEY_DIR and of the default key directory (a rehearsal's KEY_DIR is another one, and the real keys'
    # names there may be links into other folders), resolved: stat and link reading only, no content read
    KEYFILES=()
    for d in "$KEY_DIR" ${DEF_KEYS_R:+"$DEF_KEYS_R"}; do
        for f in developer.p12 developer.password developer.token-pin upload.p12 upload.password; do
            [ -e "$d/$f" ] || continue
            r=$(realpath -e -- "$d/$f") || die "refused: $d/$f does not resolve"
            KEYFILES+=("$r")
        done
    done
    for k in "$KEY_DIR" ${DEF_KEYS_R:+"$DEF_KEYS_R"} "${KEYFILES[@]}"; do
        if is_within "$S" "$k" || is_within "$k" "$S"; then
            die "refused: --seed-cache $SEED is, is inside or contains $k (a key directory or key file); it would be copied into the build"
        fi
    done
fi

# the codes (D5, D9, D10), after naming the root's leftover stagings
check_codes notes
case "$ACTION/$SIGN" in
    run/aab)
        echo "release-tag: $TAG = $COMMIT, version $V, the AAB only: versionCode $AAB_CODE (highest released: $(highest_code)), $ARCH, rehearsal: $REHEARSAL_WORD"
        echo "release-tag: root $ROOT, codes log $LOG, signing: the upload key file (no token)" ;;
    run/*)
        echo "release-tag: $TAG = $COMMIT, version $V, versionCode $CODE (highest released: $(highest_code)), $ARCH, rehearsal: $REHEARSAL_WORD"
        [ "$SIGN" = apk ] || echo "release-tag: the AAB's versionCode $AAB_CODE"
        echo "release-tag: root $ROOT, codes log $LOG, signing: $SIGN_WITH${MODULE:+ ($MODULE)}" ;;
    finish/*)
        echo "release-tag: $TAG = $COMMIT, version $V, versionCode $CODE (highest released: $(highest_code)), $ARCH, rehearsal: $REHEARSAL_WORD"
        echo "release-tag: root $ROOT, codes log $LOG, finish: $SIGNED against the kept $UNSIGNED_NAME" ;;
esac

# verify_signed FILE CERT_FILE EXPECTED: release-key.sh verify, and the certificate it printed
verify_signed() {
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
APK_NAME="Platurum-$V-$ARCH.apk"
AAB_NAME="Platurum-$V.aab"
LOG_CODE=$CODE; [ "$ACTION/$SIGN" != run/aab ] || LOG_CODE=$AAB_CODE

if [ "$ACTION" = finish ]; then
    # ---------- finish: the kept APK and the signed file, before anything is written (BR-366 D3', A4, A12) ----------
    pend_check
    [ "$P_CERT" = "$DEV_CERT" ] \
        || die "refused: the kept APK of $TAG is for the developer certificate $P_CERT, the key directory's is $DEV_CERT; nothing was changed"
    # the signed file came from another computer (a Syncthing folder): not a link, a regular file, never a key file,
    # at most the kept APK plus 1 MiB (a signing block is a few KiB)
    [ ! -L "$SIGNED" ] || die "refused: $SIGNED is a symbolic link; give the signed file itself; nothing was changed"
    SG=$(realpath -e -- "$SIGNED") \
        || die "refused: the signed APK does not exist: $SIGNED; sign the exported file first (make token-sign on the computer with the token); nothing was changed"
    [ -f "$SG" ] && [ ! -L "$SG" ] || die "refused: $SIGNED is not a regular file; nothing was changed"
    ! is_within "$SG" "$KEY_DIR" || die "refused: $SIGNED is inside the key directory $KEY_DIR; nothing was changed"
    for e in "$KEY_DIR"/*; do
        [ -e "$e" ] || continue
        [ ! "$SG" -ef "$e" ] || die "refused: $SIGNED is the key directory's $(basename -- "$e"); nothing was changed"
    done
    MAXSZ=$(( $(stat -c %s -- "$P_APK") + 1048576 ))
    [ "$(stat -c %s -- "$SG")" -le "$MAXSZ" ] \
        || die "refused: $SIGNED is larger than the kept APK plus 1 MiB, so it is not its signed copy; nothing was changed"
fi

# ---------- 1. the root and its lock ----------
STEP="lock the release root"
if [ "$ACTION" = finish ]; then
    root_lock
else
    mkdir -p -- "$ROOT"
    exec 7>>"$ROOT/.release.lock"
    flock -n 7 || die "refused: another release run holds $ROOT/.release.lock"
fi

# steps 2 to 6 are a release run's (build, check, sign); --finish takes its own 2f to 4f below
if [ "$ACTION" = run ]; then

# ---------- 2. build: the APK, then the AAB (every build before any signing: the token is asked for once) ----------
STEP=build
BARGS=("$ARCH" --ref "$COMMIT")
[ -z "$S" ] || BARGS+=(--seed-cache "$S")
# build_kind apk|aab: the builder's stdout kept raw in builder-KIND.out, a printable copy on the terminal; its stderr
# (where its failures, a failing build's log tail and the verification containers' stderr go) into builder-KIND.err,
# shown printable once the builder exited
build_kind() {
    local kind=$1 rc label="" args=("${BARGS[@]}")
    [ "$kind" = apk ] || { label=" ($kind)"; args+=(--aab); }
    echo "release-tag: building the $kind for $ARCH of $COMMIT (build-release-apk.sh; it takes the build lock itself)"
    set +e
    bash "$BUILDER" "${args[@]}" < /dev/null 2> "$TMPD/builder-$kind.err" | tee "$TMPD/builder-$kind.out" | term
    rc=${PIPESTATUS[0]}
    set -e
    term < "$TMPD/builder-$kind.err" >&2
    [ "$rc" = 0 ] || die "FAILED at step build$label (exit $rc): build-release-apk.sh"
}
build_kind apk
build_kind aab

# ---------- 3. what was built ----------
STEP="check the build"
AREA_OUT=$(realpath -m -- "${PLATURUM_RELEASE_BUILD_DIR:-$MAIN/.apk-build/release}/out")
VE=${V//./\\.}
# check_record apk|aab CODE: the builder's record of one kind (its stdout line, the file in the area's out/, its name,
# its .txt: path, commit, with-diff none, arch, mode, sha256, package, versionName, code). An APK failure reads
# "FAILED at step check the build: …", an AAB failure "FAILED at step check the build (aab): …". Sets REC_DEST, REC_SHA,
# REC_TXT.
check_record() {
    local kind=$1 code=$2 label="" out name txt mode sz dest
    [ "$kind" = apk ] || label=" ($kind)"
    out="$TMPD/builder-$kind.out"
    one() {   # one FILE ERE -> the one matching line, or die
        local n
        n=$(grep -cE -- "$2" "$1" || true)
        [ "$n" = 1 ] || die "FAILED at step check the build$label: $n lines of $(basename -- "$1") match $2, expected 1"
        grep -E -- "$2" "$1"
    }
    dest=$(one "$out" "^$kind: /.+\$"); dest=${dest#"$kind: "}
    dest=$(realpath -e -- "$dest") || die "FAILED at step check the build$label: the built ${kind^^} does not exist"
    [ "$(dirname -- "$(dirname -- "$dest")")" = "$AREA_OUT" ] \
        || die "FAILED at step check the build$label: $dest is not in the build area's out/ ($AREA_OUT)"
    name="Platurum-$V-$ARCH-release-unsigned.$kind"
    [ "$(basename -- "$dest")" = "$name" ] || die "FAILED at step check the build$label: built $(basename -- "$dest"), expected $name"
    if [ "$kind" = apk ]; then txt="${dest%.apk}.txt"; mode=release-unsigned
    else txt="${dest%.aab}-aab.txt"; mode=release-unsigned-aab; fi
    [ -f "$txt" ] || die "FAILED at step check the build$label: no $txt"
    one "$txt" "^$kind: ${dest//./\\.}\$" >/dev/null
    one "$txt" "^ref: [^ ]+  commit: $COMMIT  with-diff: none  arch: $ARCH  mode: $mode\$" >/dev/null
    sz=$(one "$txt" '^size bytes: [0-9]+  sha256: [0-9a-f]{64}$')
    REC_SHA=$(sha256sum -- "$dest" | cut -d' ' -f1)
    [ "${sz##* }" = "$REC_SHA" ] || die "FAILED at step check the build$label: the ${kind^^}'s sha256 is not the one the build recorded"
    one "$txt" "^package: ${PACKAGE//./\\.}  versionName: $VE  versionCode: $code\$" >/dev/null
    REC_DEST=$dest; REC_TXT=$txt
}
# the names of the uses-permission and uses-permission-sdk-23 lines of a record's aapt section, sorted
perms_of() {
    sed -n '/^### aapt permissions$/,/^### /p' "$1" | sed -nE "s/^uses-permission(-sdk-23)?: name='([^']+)'.*/\\2/p" | sort
}
check_record apk "$CODE"
DEST=$REC_DEST; UNSIGNED_SHA=$REC_SHA; TXT=$REC_TXT
UNSIGNED_NAME="Platurum-$V-$ARCH-release-unsigned.apk"
check_record aab "$AAB_CODE"
AAB_DEST=$REC_DEST; AAB_UNSIGNED_SHA=$REC_SHA; AAB_TXT=$REC_TXT
# acceptance 2 (BR-27): the AAB lacks exactly REQUEST_IGNORE_BATTERY_OPTIMIZATIONS of the APK, every other permission equal
APK_PERMS=$(perms_of "$TXT"); AAB_PERMS=$(perms_of "$AAB_TXT")
[ "$(grep -cxF "android.permission.$BATTERY" <<<"$APK_PERMS" || true)" = 1 ] \
    || die "FAILED at step check the build: the APK does not carry $BATTERY exactly once"
[ "$AAB_PERMS" = "$(grep -vxF "android.permission.$BATTERY" <<<"$APK_PERMS")" ] \
    || die "FAILED at step check the build (aab): its permissions are not the APK's without $BATTERY"
echo "release-tag: built $UNSIGNED_NAME, versionCode $CODE, sha256 $UNSIGNED_SHA"
echo "release-tag: built $(basename -- "$AAB_DEST"), versionCode $AAB_CODE, sha256 $AAB_UNSIGNED_SHA"

# ---------- 4. sign ----------
STEP=sign
STAGING=$(mktemp -d "$ROOT/.Platurum-$V$SFX.partial.XXXXXX")
chmod 755 -- "$STAGING"
OUT="$STAGING/$APK_NAME"
UNSIGNED_BUILD=${DEST#"$(dirname -- "$AREA_OUT")"/}
# --sign aab signs no APK (SIGN_WITH is none): neither branch below runs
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
elif [ "$SIGN_WITH" = keystore ]; then
    set +e
    bash "$RK" sign --keystore "$KEY_DIR/developer.p12" --name developer --expect "$DEV_CERT_FILE" "${PW_ARGS[@]}" "$DEST" "$OUT" < /dev/null
    rc=$?
    set -e
    [ "$rc" = 0 ] || die "FAILED at step sign (exit $rc): release-key.sh sign --keystore"
    SIGNED_WITH=keystore
fi

# ---------- 5. verify ----------
STEP=verify
if [ "$SIGN" != aab ]; then
    verify_signed "$OUT" "$DEV_CERT_FILE" "$DEV_CERT"
    APK_SHA=$(sha256sum -- "$OUT" | cut -d' ' -f1)
fi

# ---------- 6. the AAB ----------
if [ "$SIGN" != apk ]; then
    STEP="sign the AAB"
    set +e
    bash "$RK" sign --keystore "$KEY_DIR/upload.p12" --name upload --expect "$KEY_DIR/upload.cert-sha256" "${UP_PW_ARGS[@]}" \
        "$AAB_DEST" "$STAGING/$AAB_NAME" < /dev/null
    rc=$?
    set -e
    [ "$rc" = 0 ] || die "FAILED at step sign the AAB (exit $rc): release-key.sh sign --keystore upload"
    verify_signed "$STAGING/$AAB_NAME" "$KEY_DIR/upload.cert-sha256" "$UP_CERT"
    # the signed bundle is the unsigned one that was verified, plus its signature and nothing else
    python3 -I "$ENTRIES" "$AAB_DEST" "$STAGING/$AAB_NAME" < /dev/null \
        || die "FAILED at step sign the AAB: $AAB_NAME is not $(basename -- "$AAB_DEST") plus its signature"
    AAB_SHA=$(sha256sum -- "$STAGING/$AAB_NAME" | cut -d' ' -f1)
    # the bundle's versionCode as READ from it (bundletool, in its build record) and checked = AAB_CODE above
    AAB_READ_CODE=$(sed -n "s/^package: .*  versionCode: \([0-9]*\)$/\1/p" "$AAB_TXT")
    [ "$AAB_READ_CODE" = "$AAB_CODE" ] || die "FAILED at step sign the AAB: its recorded versionCode is not $AAB_CODE"
    echo "release-tag: AAB: $AAB_NAME signed with the upload key"
fi

# ---------- 6a. --sign aab: our unsigned APK kept for --export and --finish (BR-366 D3) ----------
if [ "$SIGN" = aab ]; then
    STEP="keep the unsigned APK"
    mkdir -p -- "$ROOT/.pending"
    PSTAGING=$(mktemp -d "$ROOT/.pending/.Platurum-$V-apk.partial.XXXXXX")
    cp -- "$DEST" "$PSTAGING/$UNSIGNED_NAME"
    cp -- "$TXT" "$PSTAGING/${UNSIGNED_NAME%.apk}.txt"
    [ "$(sha256sum -- "$PSTAGING/$UNSIGNED_NAME" | cut -d' ' -f1)" = "$UNSIGNED_SHA" ] \
        || die "FAILED at step keep the unsigned APK: its copy is not the build that was checked"
fi

else
# ---------- 2f. finish: our own copy of the signed file (every check reads the copy, never the given file again) ----------
STEP="check the signed APK"
pend_check
STAGING=$(mktemp -d "$ROOT/.Platurum-$V-apk.partial.XXXXXX")
chmod 700 -- "$STAGING"
OUT="$STAGING/$APK_NAME"
# -P: should a Syncthing peer have put a symbolic link in its place since the checks above, the link itself is copied
# (never what it points to: /dev/zero, a key file) and refused right here, before anything reads the copy
cp -P -- "$SG" "$OUT"
[ -f "$OUT" ] && [ ! -L "$OUT" ] \
    || die "refused: $SIGNED was replaced by a symbolic link or another kind of file while it was copied; nothing was changed"
[ "$(stat -c %s -- "$OUT")" -le "$MAXSZ" ] \
    || die "refused: $SIGNED grew while it was copied, beyond the kept APK plus 1 MiB; nothing was changed"
# ---------- 3f. it is our kept build plus a v2 + v3 signing block of the developer certificate, and nothing else ----------
python3 -I "$APK_ENTRIES" "$P_APK" "$OUT" "$DEV_CERT" < /dev/null \
    || die "refused: $SIGNED is not the kept $UNSIGNED_NAME plus a v2 + v3 signature of the developer certificate $DEV_CERT (the line above names the difference); nothing was changed — export it again and sign the exported file with make token-sign"
# ---------- 4f. its signatures (release-key.sh verify: one signer, v2 and v3, no v1, the certificate) ----------
STEP=verify
verify_signed "$OUT" "$DEV_CERT_FILE" "$DEV_CERT"
APK_SHA=$(sha256sum -- "$OUT" | cut -d' ' -f1)
UNSIGNED_SHA=$P_SHA; UNSIGNED_BUILD=$P_BUILD; SIGNED_WITH="elsewhere (release-finish)"
fi

# ---------- 7. the files ----------
STEP="write the files"
DATE=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
if [ "$ACTION/$SIGN" = run/both ]; then
(
    set -o noclobber
    cd -- "$STAGING"
    sha256sum -- "$APK_NAME" "$AAB_NAME" > SHA256SUMS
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
        echo "unsigned-build: $UNSIGNED_BUILD"
        echo "signed-with: $SIGNED_WITH"
        echo "developer-cert-sha256: $DEV_CERT"
        echo "rehearsal: $REHEARSAL_WORD"
        echo "aab: $AAB_NAME"
        echo "aab-sha256: $AAB_SHA"
        echo "aab-versionCode: $AAB_READ_CODE"
        echo "unsigned-aab-sha256: $AAB_UNSIGNED_SHA"
        echo "unsigned-aab-build: ${AAB_DEST#"$(dirname -- "$AREA_OUT")"/}"
        echo "upload-cert-sha256: $UP_CERT"
        echo "date: $DATE"
    } > manifest.txt
    chmod 644 -- SHA256SUMS developer-cert-sha256.txt manifest.txt
)
elif [ "$ACTION/$SIGN" = run/aab ]; then
# the AAB alone (BR-366 D2): kind: aab first, no line of the APK; the developer certificate is the one Play signs with
(
    set -o noclobber
    cd -- "$STAGING"
    sha256sum -- "$AAB_NAME" > SHA256SUMS
    {
        echo "kind: aab"
        echo "tag: $TAG"
        echo "commit: $COMMIT"
        echo "versionName: $V"
        echo "abi: $ARCH"
        echo "package: $PACKAGE"
        echo "developer-cert-sha256: $DEV_CERT"
        echo "rehearsal: $REHEARSAL_WORD"
        echo "aab: $AAB_NAME"
        echo "aab-sha256: $AAB_SHA"
        echo "aab-versionCode: $AAB_READ_CODE"
        echo "unsigned-aab-sha256: $AAB_UNSIGNED_SHA"
        echo "unsigned-aab-build: ${AAB_DEST#"$(dirname -- "$AREA_OUT")"/}"
        echo "upload-cert-sha256: $UP_CERT"
        echo "date: $DATE"
    } > manifest.txt
    chmod 644 -- SHA256SUMS manifest.txt
    # the kept APK's record (D3'): what --export and --finish check it against
    cd -- "$PSTAGING"
    {
        echo "kind: pending-apk"
        echo "tag: $TAG"
        echo "commit: $COMMIT"
        echo "versionName: $V"
        echo "versionCode: $CODE"
        echo "abi: $ARCH"
        echo "package: $PACKAGE"
        echo "unsigned-apk-sha256: $UNSIGNED_SHA"
        echo "unsigned-build: $UNSIGNED_BUILD"
        echo "developer-cert-sha256: $DEV_CERT"
        echo "rehearsal: $REHEARSAL_WORD"
        echo "date: $DATE"
    } > pending.txt
    chmod 644 -- pending.txt "$UNSIGNED_NAME" "${UNSIGNED_NAME%.apk}.txt"
)
else
# the APK alone (--sign apk here, or --finish of an APK signed elsewhere): kind: apk first, no line of the AAB
(
    set -o noclobber
    cd -- "$STAGING"
    sha256sum -- "$APK_NAME" > SHA256SUMS
    printf '%s\n' "$DEV_CERT" > developer-cert-sha256.txt
    {
        echo "kind: apk"
        echo "tag: $TAG"
        echo "commit: $COMMIT"
        echo "versionName: $V"
        echo "versionCode: $CODE"
        echo "abi: $ARCH"
        echo "package: $PACKAGE"
        echo "apk: $APK_NAME"
        echo "apk-sha256: $APK_SHA"
        echo "unsigned-apk-sha256: $UNSIGNED_SHA"
        echo "unsigned-build: $UNSIGNED_BUILD"
        echo "signed-with: $SIGNED_WITH"
        echo "developer-cert-sha256: $DEV_CERT"
        echo "rehearsal: $REHEARSAL_WORD"
        echo "date: $DATE"
    } > manifest.txt
    chmod 644 -- "$APK_NAME" SHA256SUMS developer-cert-sha256.txt manifest.txt
)
fi
cp -- "$STAGING/manifest.txt" "$TMPD/manifest.txt"

# ---------- 8. log the code (under the log's lock, everything re-checked) ----------
STEP="log the code"
exec 8<"$LOG"
flock -w 60 8 || die "FAILED at step log the code: the codes log $LOG stays locked"
NOW=$(git -C "$REPO" rev-parse --verify --quiet "refs/tags/$TAG^{commit}" || true)
[ "$NOW" = "$COMMIT" ] || die "refused: tag $TAG moved during the run ($COMMIT → ${NOW:-gone}); nothing is logged"
check_codes
[ ! -e "$FINAL" ] && [ ! -L "$FINAL" ] || die "refused: $FINAL appeared during the run; a release is never overwritten"
# --sign aab: the APK is kept for --finish only while its code can still be released, and never over a kept one
KEEP=0
if [ "$ACTION/$SIGN" = run/aab ]; then
    WHY=$(code_refusal apk "$CODE")
    if [ -n "$WHY" ]; then
        echo "release-tag: note: the unsigned APK of $TAG is not kept for release-finish: ${WHY#refused: }"
    elif [ -e "$PEND" ] || [ -L "$PEND" ]; then
        echo "release-tag: note: the unsigned APK of $TAG is not kept for release-finish: $PEND already exists (delete it by hand and build the website APK with SIGN=apk)"
    else
        KEEP=1
    fi
fi
LINE="$CODE apk $ARCH $V $TAG $COMMIT $DATE $DEV_CERT"
# the AAB's line carries the developer certificate too: Google Play signs what it delivers with that key (PEPK)
LINE2="$AAB_CODE aab $ARCH $V $TAG $COMMIT $DATE $DEV_CERT"
# no signal between the append and LOGGED=1: the trap would remove the staging of a logged code (D3 step 9); both
# lines in ONE write: bash's own printf writes line by line (measured: two write calls), cat copies the small file in
# one; cat inherits the ignored signals. This run's kinds only (BR-366): the APK's code of --sign aab is spent at
# --finish, not here.
case "$ACTION/$SIGN" in
    run/both) printf '%s\n%s\n' "$LINE" "$LINE2" > "$TMPD/log-lines" ;;
    run/aab) printf '%s\n' "$LINE2" > "$TMPD/log-lines" ;;
    *) printf '%s\n' "$LINE" > "$TMPD/log-lines" ;;
esac
trap '' INT TERM HUP
cat -- "$TMPD/log-lines" >> "$LOG"
LOGGED=1
trap 'exit 130' INT TERM HUP
exec 8<&-
while IFS= read -r l; do echo "release-tag: logged in $LOG: $l"; done < "$TMPD/log-lines"

# ---------- 9. place ----------
STEP=place
# a finish's staging stayed 0700 while it held a file from another computer (A4)
[ "$ACTION" != finish ] || chmod 755 -- "$STAGING"
mv --no-clobber -T -- "$STAGING" "$FINAL" || die "FAILED at step place: could not move $STAGING to $FINAL"
[ ! -e "$STAGING" ] && cmp -s -- "$FINAL/manifest.txt" "$TMPD/manifest.txt" \
    || die "FAILED at step place: $STAGING was not moved to $FINAL"
SUCCESS=1
STEP=done
echo "release-tag: OK: $FINAL"
( cd -- "$FINAL" && ls -l )
echo "release-tag: SHA256SUMS:"; cat -- "$FINAL/SHA256SUMS"
if [ "$ACTION/$SIGN" = run/aab ]; then
    echo "release-tag: upload certificate SHA-256: $UP_CERT"
else
    echo "release-tag: developer certificate SHA-256: $DEV_CERT"
fi
if [ "$REHEARSAL" = 0 ]; then
    echo "release-tag: commit the new lines of $LOG_PATH_IN_REPO (git add $LOG_PATH_IN_REPO && git commit)"
fi

# ---------- 10. the kept APK (BR-366 D3, D3') ----------
STEP="the kept APK"
if [ "$KEEP" = 1 ]; then
    chmod 755 -- "$PSTAGING"
    if mv --no-clobber -T -- "$PSTAGING" "$PEND" && [ ! -e "$PSTAGING" ]; then
        PSTAGING=""
        echo "release-tag: kept the unsigned APK for the website: $PEND (versionCode $CODE is not spent yet)"
        echo "release-tag: next: make -C contrib/platurum/release release-export TAG=$TAG EXPORT=<a folder the computer with the token sees>"
    else
        echo "release-tag: WARNING: the AAB is released and logged, but the unsigned APK was not kept in $PEND; build the website APK with make release TAG=$TAG SIGN=apk" >&2
    fi
fi
if [ "$ACTION" = finish ]; then
    rm -rf -- "$PEND" || echo "release-tag: note: $PEND could not be removed; delete it by hand" >&2
fi
# a kept APK that can no longer be released (its code is below a released APK's, or its version below a released one)
# is named, never deleted here (D3')
if [ "$ACTION" = finish ] || [ "$SIGN" = apk ]; then
    SRC_CODES+=("$CODE apk")
    for d in "$ROOT"/.pending/Platurum-*-apk; do
        [ -d "$d" ] && [ -f "$d/pending.txt" ] || continue
        c=$(mfield "$d/pending.txt" versionCode)
        [[ "$c" =~ ^[1-9][0-9]{0,9}$ ]] || continue
        WHY=$(code_refusal apk "$c")
        [ -z "$WHY" ] || echo "release-tag: note: $d can no longer be finished (versionCode $c: ${WHY#*\(the APK\) }); delete it by hand"
    done
fi
