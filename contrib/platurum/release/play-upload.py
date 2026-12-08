#!/usr/bin/env python3
"""Platurum release (BR-252): send a signed Google Play bundle and its release notes to Play's INTERNAL testing track
through the Google Play Developer API (Android Publisher v3), without a browser.

usage: python3 -I -B play-upload.py TAG [--key-dir DIR] [--out-root DIR] [--confirm VERSIONCODE]
       python3 -I -B play-upload.py --listings [--key-dir DIR] [--confirm N] [--not-sent-for-review]
       python3 -I -B play-upload.py --images SHOTS [--key-dir DIR] [--confirm N | --dry-run] [--not-sent-for-review]
       rehearsal only: [--stub CONTAINER]
  TAG          vMAJOR.MINOR.PATCH: a tag of this repository whose AAB-only release (make release TAG=… SIGN=aab) lies in
               <out-root>/Platurum-<version>-aab/
  --key-dir    the key directory (default ~/.local/share/platurum-release); of it only play-service-account.json is read
  --out-root   the release root (default ~/platurum-releases)
  --confirm    the versionCode being sent (with --listings: the number of languages to create; with --images: the number
               of languages whose phone screenshots are replaced): commit without asking
               (a run driven from the phone); without it the run asks [y/N] on its terminal and refuses without one
  --stub       a REHEARSAL against a stub of the API: the API's calls go to http://127.0.0.1:8080 inside the network
               namespace of CONTAINER, which must have been started with --network none (refused otherwise); needs a
               --key-dir other than the default (and, for a TAG, an --out-root other than the default)

The track is always "internal": production is never sent by this script (it is the owner's tap in Play Console).
README "The release command" (Google Play by API) has the owner's one-time steps and the whole procedure.

Steps. Everything that can be checked is checked before anything is started: the tag and its commit, the release's
manifest (kind: aab, the package, the version, not a rehearsal), no earlier upload of it (play-upload.txt), the codes
log (this AAB's line is on it, no AAB code above it), the confirmation, the service-account key file (a regular file
of this uid, mode 0600 or 0400, outside any git work tree and Syncthing folder, its shape), the release notes of the
tag's commit (that commit's own check.py --release), every notes language in the table below, a private copy of the
AAB whose sha256 is the manifest's and SHA256SUMS', a local docker daemon (a unix socket: the key goes to the docker
CLI's standard input), the key image. Then one container per API call, each with its own short token: insert an edit →
read the store listings' languages → read the internal track (refused if it holds a code not below this one) → upload
the bundle (Play's versionCode and sha256 must be ours) → update the internal track (its echo must be what was sent)
→ the summary and the question → commit, or delete the edit. Any refusal after the edit was made and before the commit
deletes it; a failure once the commit has started is reported with the commit's outcome unknown (nothing deleted).

The trust boundary. The containers run the key image (curl, openssl) by its ID, as release-key.sh's containers do
(read-only root, no capabilities, no home, core limit 0, no log in the daemon), with the network (a stub's namespace
in a rehearsal). Each receives: the private key alone on standard input (the PEM, taken out of the JSON here; the JSON
itself is never mounted), a request directory (the JWT's signing input and the request body, the notes inside the
track's body) read-only, a reply directory, and the upload call the private AAB copy read-only. Inside, the key, the
JWT, the token and its header live in /tmp (memory) only and curl reads them from files: no secret is in any argv or
environment. Nothing of the key, the JWT or the token is printed; Google's error text is printed as printable ASCII,
at most 400 characters. This process sets its core limit to 0 (it holds the PEM) and removes its private temporary
directory at the end. Unexpected errors print the exception's type only.

--listings (BR-365): the store listings. In one edit, it creates the listing (title, short and full description) of every
language of contrib/platurum/play-listing of the repository's HEAD that Play does not list yet; a language Play lists —
en-US, typed by the owner in Play Console, and any other — is never written: the run prints whether its texts differ from
ours. No TAG and no --out-root; --confirm N is the number of languages to create; --not-sent-for-review commits with
changesNotSentForReview=true (the owner then sends them for review in Play Console). Checked first, in this order: the
options; a rehearsal's non-default --key-dir; a terminal or --confirm; the texts — no uncommitted change under
contrib/platurum/play-listing, HEAD's own check.py (run as a subprocess) on HEAD's texts, HEAD's table of Play languages
equal to this script's, no two catalogues mapped to one Play code; the service-account key; docker and the key image. Then one container per call: insert an edit
→ list the listings (L0: a list of rows with well-formed, unique languages, en-US among them) → one PUT per language to
create (Play's echo must be ours) → list again (L1: exactly L0's languages and the created ones, L0's rows unchanged, the
created rows ours and nothing else) → Google's validate → the summary, the review line and the question → commit, or
delete the edit. Any refusal before the commit deletes the edit; a failure once the commit has started leaves its outcome
unknown (nothing deleted). Nothing local is written: Play's own list is the record, and a second run creates only what is
still missing.

--images SHOTS (BR-474): the phone screenshots of the store listings. SHOTS (an absolute path) holds one directory per
store-listing catalogue, named as contrib/platurum/play-listing/<cat>/ (en = en-US; the code from PLAY_LANG below), each
with exactly 7 frames 0[1-7]-<scene>.png (the same 7 names in every catalogue); tablet7/ and tablet10/ beside them are
never opened; a top-level name that is not shaped like a catalogue (e.g. sheet/) is printed and not read. Each frame is
copied into the private directory and the COPY is checked (a PNG: every chunk's CRC, IHDR first, IEND last, 8-bit RGB
without alpha or tRNS, sides 320-3840 px, the long side at most 2.3 times the short one, at most 8 000 000 bytes; no two
equal frames in a language), hashed and uploaded. Checked first: the options; a rehearsal's non-default --key-dir; a
terminal, --confirm or --dry-run; SHOTS; the service-account key; docker and the key image. Then one container per call:
insert an edit -> the listings (every SHOTS language must be listed: else refused, nothing written) -> L0: the phone
screenshots of every SHOTS language (a language whose list is our 7 sha256 in order is already ours and untouched; an
image without a hex sha256 cannot be ours: that language is replaced) -> --confirm N = the number to replace -> per
language to replace: deleteall of its phone screenshots, our 7 uploaded 01..07 (each echo's sha256 ours), and for en-US
its 7-inch and 10-inch screenshots read before and after, required unchanged -> the phone screenshots of every SHOTS
language read back (exactly our 7 sha256, in order) -> Google's validate -> the summary (per language replaced or
already ours; the listed languages not in SHOTS, untouched; one digest of every code, position and sha256) -> --dry-run
ends here by deleting the edit; else the question or --confirm -> commit. No other image type and no language outside
SHOTS is ever written. Any refusal before the commit deletes the edit; a failure once the commit has started leaves its
outcome unknown; a second run replaces only what still differs.
"""
import base64
import hashlib
import json
import os
import re
import resource
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zlib

PACKAGE = 'app.platurum.wallet'
TRACK = 'internal'
# the key image of release-key.sh (curl 8.18, OpenSSL 3.5.5): the same digest, found locally only
KEY_IMAGE = 'eclipse-temurin@sha256:7a65df4b22d2de92d4e04056e884f3b9122d70b21e2847fd66084278bd0ce037'
KEY_FILE = 'play-service-account.json'
RECORD = 'play-upload.txt'
TOKEN_URI = 'https://oauth2.googleapis.com/token'           # the JWT's aud in every mode
SCOPE = 'https://www.googleapis.com/auth/androidpublisher'
REAL_API = 'https://androidpublisher.googleapis.com'
STUB_API = 'http://127.0.0.1:8080'
STUB_TOKEN = STUB_API + '/token'
# Play language codes of the app's catalogues (contrib/platurum/locale/po) and en.txt.
# Source: the list of languages of Google Play Console Help, "Add translations and localized store listing"
# (support.google.com/googleplay/android-developer, languages for store listings and release notes), from memory —
# VERIFY at the owner's first real run (a code Play does not know is refused by Play before the commit). None: Play
# offers no such language; that language's notes are skipped and listed. A catalogue without a row here is REFUSED.
PLAY_LANG = {
    'en': 'en-US', 'ar_SA': 'ar', 'bg_BG': 'bg', 'cs_CZ': 'cs-CZ', 'da_DK': 'da-DK', 'de_DE': 'de-DE', 'el_GR': 'el-GR',
    'eo_UY': None, 'es_ES': 'es-ES', 'fa_IR': 'fa-IR', 'fr_FR': 'fr-FR', 'hu_HU': 'hu-HU', 'hy_AM': 'hy-AM', 'id_ID': 'id',
    'it_IT': 'it-IT', 'ja_JP': 'ja-JP', 'ky_KG': 'ky-KG', 'lv_LV': 'lv', 'nb_NO': 'no-NO', 'nl_NL': 'nl-NL', 'pl_PL': 'pl-PL',
    'pt_BR': 'pt-BR', 'pt_PT': 'pt-PT', 'ro_RO': 'ro', 'ru_RU': 'ru-RU', 'sk_SK': 'sk', 'sl_SI': 'sl', 'sv_SE': 'sv-SE',
    'ta_IN': 'ta-IN', 'th_TH': 'th', 'tr_TR': 'tr-TR', 'uk_UA': 'uk', 'vi_VN': 'vi', 'zh_CN': 'zh-CN', 'zh_TW': 'zh-TW',
}
TAG_RE = re.compile(r'^v((0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*))$')
CODE_RE = re.compile(r'^[1-9][0-9]{0,9}$')
# the codes log's line (release-tag.sh LOG_LINE_RE)
LOG_LINE_RE = re.compile(r'^([1-9][0-9]{0,9}) (apk|aab) (arm64-v8a|x86_64|armeabi-v7a|x86|null) '
                         r'((0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)) (v[0-9.]+) ([0-9a-f]{40}) '
                         r'([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z) ([0-9a-f]{64})$')
EMAIL_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,62}@[a-z0-9][a-z0-9-]{0,62}\.iam\.gserviceaccount\.com$')
EDIT_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,128}$')
PEM_BEGIN, PEM_END = '-----BEGIN PRIVATE KEY-----', '-----END PRIVATE KEY-----'
JWT_HEADER = b'{"alg":"RS256","typ":"JWT"}'
# seconds: curl's limits inside the container (token, a call, the upload) and the container's own timeout above them
T_TOKEN, T_CALL, T_UPLOAD = 60, 120, 1800
# seconds: curl's limit for one screenshot upload (--images); SCRIPT's png branch spells the same number
T_IMAGE = 300

# The container's script, constant (bash in the key image). Its arguments: proto (https, or http for the stub), the
# token URL, the method, the API URL, the body kind (none, json, aab, png). Standard input: the PEM. /req/jwt-input: the
# JWT's signing input; /req/body: the JSON body. Writes /out/status, /out/rc, /out/body; on a failed token request
# /out/token-status (and /out/token-body when it is not 200; a 200 reply holds the token and stays in /tmp).
SCRIPT = r'''umask 077
set -u
proto=$1; token_url=$2; method=$3; url=$4; kind=$5
cat > /tmp/k
sig=$(openssl dgst -sha256 -sign /tmp/k -binary /req/jwt-input | base64 -w0 | tr '+/' '-_' | tr -d '=')
rm -f /tmp/k
[ -n "$sig" ] || { printf 'sign\n' > /out/token-status; exit 3; }
{ printf 'grant_type=urn%%3Aietf%%3Aparams%%3Aoauth%%3Agrant-type%%3Ajwt-bearer&assertion='; tr -d '\n' < /req/jwt-input; printf '.%s' "$sig"; } > /tmp/form
sig=
tcode=$(curl -sS --fail-with-body --proto "=$proto" --connect-timeout 20 --max-time 60 -o /tmp/tok -w '%{http_code}' \
    -H 'Content-Type: application/x-www-form-urlencoded' --data-binary @/tmp/form "$token_url")
rm -f /tmp/form
if [ "$tcode" != 200 ]; then
    printf '%s\n' "${tcode:-none}" > /out/token-status
    [ ! -f /tmp/tok ] || cp /tmp/tok /out/token-body
    exit 3
fi
tok=$(sed -n 's/^.*"access_token"[[:space:]]*:[[:space:]]*"\([A-Za-z0-9._~+/=-]*\)".*$/\1/p' /tmp/tok | head -n 1)
rm -f /tmp/tok
[ -n "$tok" ] || { printf 'noparse\n' > /out/token-status; exit 3; }
printf 'Authorization: Bearer %s\n' "$tok" > /tmp/h
tok=
args=(-sS --fail-with-body --proto "=$proto" --connect-timeout 20 -o /out/body -w '%{http_code}' -H @/tmp/h -X "$method")
case "$kind" in
    json) args+=(--max-time 120 -H 'Content-Type: application/json' --data-binary @/req/body) ;;
    aab) args+=(--max-time 1800 -H 'Content-Type: application/octet-stream' --data-binary @/in/app.aab) ;;
    png) args+=(--max-time 300 -H 'Content-Type: image/png' --data-binary @/in/image.png) ;;
    *) args+=(--max-time 120) ;;
esac
code=$(curl "${args[@]}" "$url")
rc=$?
rm -f /tmp/h
printf '%s\n' "${code:-none}" > /out/status
printf '%s\n' "$rc" > /out/rc
'''
# the entry: the script under `timeout` inside the container
ENTRY = 'exec timeout "$1" /bin/bash -c "$2" play "${@:3}"'


class Refused(Exception):
    pass


def shown(text, limit=400):
    """printable ASCII only (every other character dropped), at most limit characters"""
    s = ''.join(c for c in str(text) if ' ' <= c <= '~')
    return s if len(s) <= limit else s[:limit] + '...'


def say(msg):
    print('play-upload: ' + msg, flush=True)


def b64url(b):
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode('ascii')


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    return subprocess.run(['git', '-C', repo] + list(args), stdin=subprocess.DEVNULL, capture_output=True, env=env)


def guard_private(path):
    """release-key.sh guard_private: refuse a path inside a git work tree / git dir or inside a Syncthing folder"""
    d = os.path.realpath(path)
    a = d
    while True:
        if os.path.lexists(os.path.join(a, '.git')):
            raise Refused('%s is inside a git work tree (%s)' % (path, a))
        if os.path.lexists(os.path.join(a, '.stfolder')):
            raise Refused('%s is inside a Syncthing folder (%s)' % (path, a))
        if a == '/':
            break
        a = os.path.dirname(a)
    a = d
    while not os.path.isdir(a):
        a = os.path.dirname(a)
    for q in ('--is-inside-work-tree', '--is-inside-git-dir'):
        if git(a, 'rev-parse', q).stdout.decode('ascii', 'replace').strip() == 'true':
            raise Refused('%s is inside a git work tree' % path)


def read_manifest(path):
    fields = {}
    with open(path, 'rb') as f:
        data = f.read(65536)
    for line in data.decode('utf-8', 'replace').splitlines():
        k, sep, v = line.partition(': ')
        if not sep:
            raise Refused('%s holds a line that is not "key: value"' % path)
        if k in fields:
            raise Refused('%s holds %s twice' % (path, k))
        fields[k] = v
    return fields


def read_key(key_dir):
    """the service-account key: (client_email, PEM). Nothing of the file's content is ever shown."""
    p = os.path.join(key_dir, KEY_FILE)
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        raise Refused('no service-account key %s (README "The release command", Google Play by API: the owner\'s one-time steps)' % p)
    if stat.S_ISLNK(st.st_mode):
        raise Refused('the service-account key %s is a symbolic link' % p)
    if not stat.S_ISREG(st.st_mode):
        raise Refused('the service-account key %s is not a regular file' % p)
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise Refused('the service-account key %s must be mode 0600 or 0400 and owned by uid %d' % (p, os.getuid()))
    if st.st_size > 65536:
        raise Refused('the service-account key %s is larger than 64 KiB' % p)
    guard_private(key_dir)
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as f:
            raw = f.read(65537)
    except OSError:
        raise Refused('cannot read the service-account key %s' % p)
    bad = Refused('%s is not a Google service-account JSON key' % p)
    try:
        k = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        raise bad
    if not isinstance(k, dict) or k.get('type') != 'service_account':
        raise bad
    email, pem = k.get('client_email'), k.get('private_key')
    if not isinstance(email, str) or not EMAIL_RE.match(email):
        raise bad
    if not isinstance(pem, str) or not pem.startswith(PEM_BEGIN + '\n') or pem.rstrip('\n')[-len(PEM_END):] != PEM_END:
        raise bad
    if 'token_uri' in k and k['token_uri'] != TOKEN_URI:
        raise Refused('the service-account key %s names another token_uri than %s' % (p, TOKEN_URI))
    return email, pem.rstrip('\n') + '\n'


class Uploader:
    def __init__(self, a):
        self.a = a
        self.work = None
        self.edit = None
        self.committing = False   # set when the commit call starts: from then on its outcome may be unknown
        self.n = 0
        self.expiry = 'not given'
        self.stub = a['stub']

    # ---------- the checks before anything is started ----------
    def check(self):
        a = self.a
        m = TAG_RE.match(a['tag'])
        if not m:
            raise Refused('TAG must be vMAJOR.MINOR.PATCH: %s' % shown(a['tag']))
        self.tag, self.v = a['tag'], m.group(1)
        home = os.environ.get('HOME', '')
        dkey = os.path.join(home, '.local/share/platurum-release') if home else ''
        droot = os.path.join(home, 'platurum-releases') if home else ''
        key_dir = a['key_dir'] or dkey
        root = a['out_root'] or droot
        for what, p in (('--key-dir', key_dir), ('--out-root', root)):
            if not p.startswith('/'):
                raise Refused('%s must be an absolute path (with HOME empty give it)' % what)
        if self.stub:
            for what, p, dp in (('--key-dir', key_dir, dkey), ('--out-root', root, droot)):
                if not a[what[2:].replace('-', '_')] or (dp and os.path.realpath(p) == os.path.realpath(dp)):
                    raise Refused('a rehearsal (--stub) needs a %s other than the default one' % what)
        self.key_dir, self.root = key_dir, root
        # the release directory and its manifest
        rel = os.path.join(root, 'Platurum-%s-aab' % self.v)
        if not os.path.lexists(rel):
            both = os.path.join(root, 'Platurum-%s' % self.v)
            if os.path.isdir(both):
                raise Refused('%s is a release of both files; upload its AAB by hand in Play Console, or release the next '
                              'version with make release TAG=<next> SIGN=aab' % both)
            raise Refused('no release %s (make -C contrib/platurum/release release TAG=%s SIGN=aab makes it)' % (rel, self.tag))
        if os.path.islink(rel) or not os.path.isdir(rel):
            raise Refused('%s is not a release directory' % rel)
        mpath = os.path.join(rel, 'manifest.txt')
        if os.path.islink(mpath) or not os.path.isfile(mpath):
            raise Refused('%s is not a regular file' % mpath)
        mf = read_manifest(mpath)
        self.aab_name = 'Platurum-%s.aab' % self.v
        want = {'kind': 'aab', 'tag': self.tag, 'versionName': self.v, 'package': PACKAGE, 'aab': self.aab_name}
        for k, v in want.items():
            if mf.get(k) != v:
                raise Refused('%s: %s must be %s' % (mpath, k, v))
        if not self.stub and mf.get('rehearsal') != 'no':
            raise Refused('%s is a rehearsal release (rehearsal: %s); only a real one goes to Google Play'
                          % (mpath, shown(mf.get('rehearsal', 'missing'))))
        if self.stub and mf.get('rehearsal') not in ('yes', 'no'):
            raise Refused('%s: rehearsal must be yes or no' % mpath)
        if not re.match(r'^[0-9a-f]{40}$', mf.get('commit', '')) or not re.match(r'^[0-9a-f]{64}$', mf.get('aab-sha256', '')) \
                or not CODE_RE.match(mf.get('aab-versionCode', '')):
            raise Refused('%s: malformed commit, aab-sha256 or aab-versionCode' % mpath)
        self.rel, self.commit, self.aab_sha, self.code = rel, mf['commit'], mf['aab-sha256'], mf['aab-versionCode']
        # the tag's commit
        self_dir = os.path.dirname(os.path.realpath(__file__))
        r = git(self_dir, 'rev-parse', '--show-toplevel')
        if r.returncode:
            raise Refused('%s is not inside a git work tree' % self_dir)
        self.repo = r.stdout.decode().strip()
        r = git(self.repo, 'rev-parse', '--verify', '--quiet', 'refs/tags/%s^{commit}' % self.tag)
        now = r.stdout.decode().strip()
        if now != self.commit:
            raise Refused('tag %s is %s, not the commit %s of the release' % (self.tag, now or 'absent', self.commit))
        # uploaded before
        if os.path.lexists(os.path.join(rel, RECORD)):
            raise Refused('%s was uploaded already (%s); a versionCode goes to Play once' % (rel, RECORD))
        # the codes log
        self.check_log(os.path.join(self_dir, 'released-codes.txt'))
        # the confirmation
        if a['confirm'] is not None:
            if a['confirm'] != self.code:
                raise Refused('--confirm %s is not the versionCode %s of %s' % (a['confirm'], self.code, self.aab_name))
        elif not sys.stdin.isatty():
            raise Refused('no terminal for the question [y/N]; to commit without it give CONFIRM=%s (make) or --confirm %s'
                          % (self.code, self.code))
        # the key
        self.email, self.pem = read_key(key_dir)
        # the private directory: the notes, the AAB copy, one directory per call; removed at the end
        self.work = tempfile.mkdtemp(prefix='platurum-play.')
        os.chmod(self.work, 0o700)
        self.check_notes()
        self.copy_aab()
        self.check_docker()

    def check_log(self, log):
        try:
            with open(log, 'rb') as f:
                lines = f.read().decode('ascii').splitlines()
        except (OSError, UnicodeDecodeError):
            raise Refused('cannot read the codes log %s' % log)
        mine, above = [], []
        for i, l in enumerate(lines, 1):
            if l.startswith('#'):
                continue
            m = LOG_LINE_RE.match(l)
            if not m:
                raise Refused('the codes log %s: line %d is malformed' % (log, i))
            if m.group(2) != 'aab':
                continue
            if m.group(1) == self.code:
                mine.append(m)
            elif int(m.group(1)) > int(self.code):
                above.append(m.group(1))
        if len(mine) != 1:
            raise Refused('the codes log %s holds %d aab lines of versionCode %s (one expected: the line its release logged)'
                          % (log, len(mine), self.code))
        m = mine[0]
        if (m.group(4), m.group(8), m.group(9)) != (self.v, self.tag, self.commit):
            raise Refused('the codes log %s: the line of %s is not this release (version, tag, commit)' % (log, self.code))
        if above:
            raise Refused('the codes log %s holds the aab versionCode %s above %s: a newer AAB was released'
                          % (log, max(above, key=int), self.code))

    def check_notes(self):
        n = os.path.join(self.work, 'notes')
        os.mkdir(n)
        if git(self.repo, 'cat-file', '-e', '%s:contrib/platurum/release-notes/check.py' % self.commit).returncode:
            raise Refused('release notes of %s: no contrib/platurum/release-notes in %s (%s)' % (self.v, self.tag, self.commit))
        arch = git(self.repo, 'archive', self.commit, 'contrib/platurum/release-notes', 'contrib/platurum/locale/po')
        if arch.returncode:
            raise Refused('release notes of %s: git archive of %s failed' % (self.v, self.commit))
        if subprocess.run(['tar', '-x', '-C', n], input=arch.stdout, capture_output=True).returncode:
            raise Refused('release notes of %s: the archive could not be unpacked' % self.v)
        r = subprocess.run([sys.executable, '-I', '-B', os.path.join(n, 'contrib/platurum/release-notes/check.py'),
                            '--root', n, '--release', self.v], stdin=subprocess.DEVNULL, capture_output=True)
        if r.returncode:
            # check.py's own lines are "refused: …": shown here after this script's own "refused: "
            out = [shown(l[len('refused: '):]) for l in r.stdout.decode('utf-8', 'replace').splitlines()
                   + r.stderr.decode('utf-8', 'replace').splitlines() if l.startswith('refused: ')]
            raise Refused('\n'.join(out) if out else 'release notes of %s: the check of the notes failed' % self.v,)
        d = os.path.join(n, 'contrib/platurum/release-notes', self.v)
        if not os.path.isdir(d):
            raise Refused('release notes of %s: no directory %s in %s' % (self.v, self.v, self.tag))
        self.notes, self.no_play = {}, []
        for name in sorted(os.listdir(d)):
            if not name.endswith('.txt'):
                continue
            cat = name[:-4]
            if cat not in PLAY_LANG:
                raise Refused('release notes of %s: %s has no row in the table of Play languages (play-upload.py PLAY_LANG)'
                              % (self.v, name))
            if PLAY_LANG[cat] is None:
                self.no_play.append(cat)
                continue
            with open(os.path.join(d, name), 'rb') as f:
                text = f.read().decode('utf-8')
            self.notes[PLAY_LANG[cat]] = (cat, text[:-1] if text.endswith('\n') else text)
        if 'en-US' not in self.notes:
            raise Refused('release notes of %s: no en.txt' % self.v)

    def copy_aab(self):
        src = os.path.join(self.rel, self.aab_name)
        try:
            fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            raise Refused('%s is missing or a symbolic link' % src)
        self.aab = os.path.join(self.work, 'app.aab')
        with os.fdopen(fd, 'rb') as f, open(self.aab, 'xb') as o:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise Refused('%s is not a regular file' % src)
            shutil.copyfileobj(f, o, 1 << 20)
        got = sha256_of(self.aab)
        sums = os.path.join(self.rel, 'SHA256SUMS')
        try:
            with open(sums, 'rb') as f:
                listed = f.read(65536).decode('ascii', 'replace').splitlines()
        except OSError:
            listed = []
        if got != self.aab_sha or listed != ['%s  %s' % (self.aab_sha, self.aab_name)]:
            raise Refused('%s is not the AAB of its manifest (sha256 %s; manifest and SHA256SUMS say %s); nothing was sent'
                          % (src, got, self.aab_sha))
        self.size = os.path.getsize(self.aab)

    def docker(self, args, **kw):
        return subprocess.run([self.docker_exe] + args, capture_output=True, **kw)

    def check_docker(self):
        self.docker_exe = shutil.which('docker')
        if not self.docker_exe:
            raise Refused('docker not found')
        # the key reaches the docker daemon through the CLI's standard input: only a local daemon may receive it
        r = self.docker(['context', 'inspect', '-f', '{{.Endpoints.docker.Host}}'], stdin=subprocess.DEVNULL)
        ep = r.stdout.decode('utf-8', 'replace').strip()
        if r.returncode or not ep:
            raise Refused('cannot read the docker endpoint (docker context inspect)')
        if not ep.startswith('unix:///'):
            raise Refused('the docker endpoint is not a local socket: %s' % shown(ep))
        r = self.docker(['image', 'inspect', '-f', '{{.Id}}', KEY_IMAGE], stdin=subprocess.DEVNULL)
        self.image = r.stdout.decode('ascii', 'replace').strip()
        if r.returncode or not re.match(r'^sha256:[0-9a-f]{64}$', self.image):
            raise Refused('the key image %s is not present; get it with make -C contrib/platurum/release image' % KEY_IMAGE)
        if self.stub:
            r = self.docker(['inspect', '-f', '{{.Id}} {{.HostConfig.NetworkMode}}', self.stub], stdin=subprocess.DEVNULL)
            parts = r.stdout.decode('ascii', 'replace').split()
            if r.returncode or len(parts) != 2 or not re.match(r'^[0-9a-f]{64}$', parts[0]):
                raise Refused('the stub container %s does not exist' % shown(self.stub))
            if parts[1] != 'none':
                raise Refused('the stub container %s has the network %s, not none: a rehearsal never runs where a network is'
                              % (shown(self.stub), shown(parts[1])))
            self.network, self.proto, self.api, self.token_url = 'container:' + parts[0], 'http', STUB_API, STUB_TOKEN
        else:
            self.network, self.proto, self.api, self.token_url = 'bridge', 'https', REAL_API, TOKEN_URI

    # ---------- one container per call ----------
    def call(self, name, method, url, body=None, upload=False, image=None):
        """one API call in its own container with its own token: (HTTP status, reply bytes); image: the private copy of
        one screenshot, sent as the body (--images)"""
        self.n += 1
        d = os.path.join(self.work, 'c%d' % self.n)
        req, out = os.path.join(d, 'req'), os.path.join(d, 'out')
        os.makedirs(req)
        os.mkdir(out)
        now = int(time.time())
        claims = json.dumps({'iss': self.email, 'scope': SCOPE, 'aud': TOKEN_URI, 'exp': now + 600, 'iat': now},
                            separators=(',', ':')).encode()
        with open(os.path.join(req, 'jwt-input'), 'w') as f:
            f.write(b64url(JWT_HEADER) + '.' + b64url(claims))
        kind = 'none'
        if body is not None:
            with open(os.path.join(req, 'body'), 'wb') as f:
                f.write(body)
            kind = 'json'
        mounts, label = [], 'play'
        if upload:
            kind, label = 'aab', 'playup'
            mounts += ['-v', '%s:/in/app.aab:ro' % self.aab]
        elif image is not None:
            kind, label = 'png', 'playimg'
            mounts += ['-v', '%s:/in/image.png:ro' % image]
        mounts += ['-v', '%s:/req:ro' % req, '-v', '%s:/out:rw' % out]
        limit = T_TOKEN + (T_UPLOAD if upload else T_IMAGE if image is not None else T_CALL) + 60
        argv = ['run', '--rm', '-i', '--pull', 'never', '--network', self.network, '--user', '%d:%d' % (os.getuid(), os.getgid()),
                '--read-only', '--tmpfs', '/tmp', '--workdir', '/tmp', '-e', 'HOME=/tmp', '--cap-drop', 'ALL',
                '--security-opt', 'no-new-privileges', '--pids-limit', '256', '--ulimit', 'core=0', '--log-driver', 'none',
                '--label', 'platurum.release=' + label] + mounts + \
               ['--entrypoint', '/bin/bash', self.image, '-c', ENTRY, 'play', str(limit), SCRIPT,
                self.proto, self.token_url, method, url, kind]
        r = self.docker(argv, input=self.pem.encode('ascii'))
        ts = os.path.join(out, 'token-status')
        if os.path.exists(ts):
            st = open(ts).read().strip()
            detail = ''
            tb = os.path.join(out, 'token-body')
            if os.path.exists(tb):
                detail = ': ' + google_error(open(tb, 'rb').read())
            raise Refused('%s: the token request failed (%s)%s' % (name, shown(st, 40), detail))
        try:
            status = open(os.path.join(out, 'status')).read().strip()
            rc = open(os.path.join(out, 'rc')).read().strip()
        except OSError:
            raise Refused('%s: the container failed (exit %d): %s' % (name, r.returncode,
                                                                      shown(r.stderr.decode('utf-8', 'replace'))))
        reply = b''
        if os.path.exists(os.path.join(out, 'body')):
            with open(os.path.join(out, 'body'), 'rb') as f:
                reply = f.read(1 << 20)
        if not re.match(r'^[0-9]{3}$', status):
            raise Refused('%s: no HTTP answer (curl exit %s)' % (name, shown(rc, 10)))
        return int(status), reply

    def ok(self, name, status, reply, want=200):
        if status != want:
            raise Refused('%s: Google answered HTTP %d: %s' % (name, status, google_error(reply)))
        if want == 204:
            return None
        try:
            return json.loads(reply.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            raise Refused('%s: the reply is not JSON' % name)

    def edits(self, tail=''):
        return '%s/androidpublisher/v3/applications/%s/edits%s' % (self.api, PACKAGE, tail)

    def run(self):
        self.check()
        say('package %s, track %s, versionName %s, versionCode %s, %s (%d bytes, sha256 %s)'
            % (PACKAGE, TRACK, self.v, self.code, self.aab_name, self.size, self.aab_sha))
        if self.stub:
            say('REHEARSAL against the stub container %s (no network)' % shown(self.stub))
        # C1 insert
        j = self.ok('edits.insert', *self.call('edits.insert', 'POST', self.edits(), body=b'{}'))
        eid = j.get('id') if isinstance(j, dict) else None
        if not isinstance(eid, str) or not EDIT_ID_RE.match(eid):
            raise Refused('edits.insert: the reply holds no edit id')
        self.edit = eid
        exp = j.get('expiryTimeSeconds')
        if isinstance(exp, str) and re.match(r'^[0-9]{1,12}$', exp):
            self.expiry = time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(int(exp)))
        else:
            self.expiry = 'not given'
        say('edit %s made (it expires at %s)' % (eid, self.expiry))
        # C2 the listings' languages
        j = self.ok('edits.listings.list', *self.call('edits.listings.list', 'GET', self.edits('/%s/listings' % eid)))
        listings = j.get('listings', []) if isinstance(j, dict) else None
        if not isinstance(listings, list) or not all(isinstance(x, dict) and isinstance(x.get('language'), str) for x in listings):
            raise Refused('edits.listings.list: unexpected reply')
        listed = {x['language'] for x in listings}
        send = {lang: v for lang, v in self.notes.items() if lang in listed}
        not_listed = sorted(v[0] for lang, v in self.notes.items() if lang not in listed)
        if not send:
            raise Refused('no language of the release notes has a store listing (listings: %s)'
                          % shown(' '.join(sorted(listed)) or 'none'))
        # C3 the internal track now
        j = self.ok('edits.tracks.get', *self.call('edits.tracks.get', 'GET', self.edits('/%s/tracks/%s' % (eid, TRACK))))
        now = []
        for rel in (j.get('releases') or []) if isinstance(j, dict) else []:
            codes = rel.get('versionCodes') if isinstance(rel, dict) else None
            for c in codes or []:
                if not isinstance(c, str) or not CODE_RE.match(c):
                    raise Refused('edits.tracks.get: unexpected versionCode in the reply')
                now.append((c, shown(rel.get('status', '?'), 20), shown(rel.get('name', '?'), 40)))
        for c, s, nm in now:
            if int(c) >= int(self.code):
                raise Refused('the internal track already holds versionCode %s (%s, %s), not below %s' % (c, nm, s, self.code))
        # C4 the bundle
        j = self.ok('edits.bundles.upload', *self.call('edits.bundles.upload', 'POST',
                    '%s/upload/androidpublisher/v3/applications/%s/edits/%s/bundles?uploadType=media' % (self.api, PACKAGE, eid),
                    upload=True))
        vc, sh = (j.get('versionCode'), j.get('sha256')) if isinstance(j, dict) else (None, None)
        if not (isinstance(vc, int) and not isinstance(vc, bool) and str(vc) == self.code) or sh != self.aab_sha:
            raise Refused('edits.bundles.upload: Play read another bundle (versionCode %s, sha256 %s), not %s %s'
                          % (shown(vc, 20), shown(sh, 70), self.code, self.aab_sha))
        say('bundle uploaded: Play reads versionCode %s, sha256 %s' % (self.code, self.aab_sha))
        # C5 the internal track: this release only, completed, its notes
        notes = [{'language': lang, 'text': send[lang][1]} for lang in sorted(send)]
        track = {'track': TRACK, 'releases': [{'name': self.v, 'versionCodes': [self.code], 'status': 'completed',
                                               'releaseNotes': notes}]}
        j = self.ok('edits.tracks.update', *self.call('edits.tracks.update', 'PUT', self.edits('/%s/tracks/%s' % (eid, TRACK)),
                    body=json.dumps(track, ensure_ascii=False, separators=(',', ':')).encode('utf-8')))
        if not echo_matches(j, track):
            raise Refused('edits.tracks.update: Play\'s answer is not the track that was sent')
        # the summary and the question
        say('the internal track now: %s' % (', '.join('%s (%s, %s)' % (c, nm, s) for c, s, nm in now) or 'empty'))
        say('after the commit: versionCode %s (%s), completed, replaces what the internal track holds' % (self.code, self.v))
        say('release notes sent (%d): %s' % (len(send), ' '.join(sorted(send))))
        skipped = ['%s (no Play language)' % c for c in sorted(self.no_play)] + ['%s (no store listing)' % c for c in not_listed]
        say('release notes skipped (%d): %s' % (len(skipped), ', '.join(skipped) or 'none'))
        say('the edit expires at %s' % self.expiry)
        if self.a['confirm'] is None:
            sys.stdout.write('Commit: versionCode %s of %s to the internal testing track of %s? [y/N] '
                             % (self.code, self.v, PACKAGE))
            sys.stdout.flush()
            ans = sys.stdin.readline().strip().lower()
            if ans not in ('y', 'yes'):
                say('not committed')
                self.delete()
                return 1
        else:
            say('confirmed by --confirm %s' % self.code)
        # C6 commit: once it has started, a failure (an error answer, no answer, a timeout, Ctrl-C) leaves its outcome
        # unknown; the edit is then neither deleted nor called unpublished (delete)
        self.committing = True
        self.ok('edits.commit', *self.call('edits.commit', 'POST', self.edits('/%s:commit' % eid)))
        committed, self.edit = eid, None
        lines = 'track: %s\nversionCode: %s\nversionName: %s\nedit: %s\ndate: %s\n' % (
            TRACK, self.code, self.v, committed, time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
        say('OK: versionCode %s committed to the internal testing track; production stays a tap in Play Console' % self.code)
        try:
            fd = os.open(os.path.join(self.rel, RECORD), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            os.fchmod(fd, 0o644)   # public, as the manifest (the umask here is 077)
            with os.fdopen(fd, 'w') as f:
                f.write(lines)
            say('recorded in %s' % os.path.join(self.rel, RECORD))
        except OSError:
            say('WARNING: could not write %s; write these lines into it by hand:\n%s' % (os.path.join(self.rel, RECORD), lines))
        return 0

    def delete(self):
        """edits.delete of the open edit (nothing of it is published); best effort. Not after the commit has started:
        the commit may have landed, so its outcome is said to be unknown and nothing more is sent."""
        if not self.edit:
            return
        eid, self.edit = self.edit, None
        if self.committing:
            say('the commit of edit %s was started and its outcome is unknown: look at the internal testing track in Play '
                'Console (a new run is refused while that track holds versionCode %s; an edit that was not committed '
                'expires at %s)' % (eid, self.code, self.expiry))
            return
        try:
            status, reply = self.call('edits.delete', 'DELETE', self.edits('/%s' % eid))
            if status in (200, 204):
                say('edit %s deleted; nothing was published' % eid)
                return
            say('edit %s could not be deleted (HTTP %d); nothing was published, it expires at %s' % (eid, status, self.expiry))
        except Exception:   # never a traceback from the clean-up either
            say('edit %s could not be deleted; nothing was published, it expires by itself' % eid)

    def cleanup(self):
        if self.work:
            shutil.rmtree(self.work, ignore_errors=True)
            self.work = None


LISTING_FIELDS = ('title', 'shortDescription', 'fullDescription')
LANG_RE = re.compile(r'^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*$')
TEXTS = 'contrib/platurum/play-listing'
TEXT_FILES = (('title', 'title.txt'), ('shortDescription', 'short-description.txt'), ('fullDescription', 'full-description.txt'))
DEFAULT_LISTING = 'en-US'   # the listing the owner typed in Play Console; never created, never written by this script
# a base language that Play may spell another way (Norwegian: nb, no); used for the WARNING lines only
BASE_ALIAS = {'nb': 'no', 'nn': 'no'}
PERMISSION_HINT = ('the service account may lack Play\'s store-listing permission: Play Console -> Users and permissions -> the '
                   'account -> Platurum -> "Manage store presence" (README "The release command", Google Play by API: the store '
                   'listings)')


def table_of(path):
    """PLAY_LANG of a play-upload.py file, read as a literal (the file is never run)"""
    import ast
    with open(path, encoding='utf-8') as f:
        tree = ast.parse(f.read(), path)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'PLAY_LANG' for t in node.targets):
            table = ast.literal_eval(node.value)
            if isinstance(table, dict):
                return table
    raise ValueError('no PLAY_LANG')


def first_difference(a, b):
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return i
    return min(len(a), len(b))


def base_language(code):
    b = code.split('-')[0].lower()
    return BASE_ALIAS.get(b, b)


class Lister(Uploader):
    """--listings (BR-365, plan v2): create, in one edit, the store listing of every language of HEAD's
    contrib/platurum/play-listing that Play does not list yet; a language Play lists is never written"""

    def check(self):
        a = self.a
        home = os.environ.get('HOME', '')
        dkey = os.path.join(home, '.local/share/platurum-release') if home else ''
        key_dir = a['key_dir'] or dkey
        if not key_dir.startswith('/'):
            raise Refused('--key-dir must be an absolute path (with HOME empty give it)')
        # the notes mode's order (plan v2 + E19): the rehearsal guard, the terminal, the texts, then the key, then docker
        if self.stub and (not a['key_dir'] or (dkey and os.path.realpath(key_dir) == os.path.realpath(dkey))):
            raise Refused('a rehearsal (--stub) needs a --key-dir other than the default one')
        self.key_dir = key_dir
        if a['confirm'] is None and not sys.stdin.isatty():
            raise Refused('no terminal for the question [y/N]; to commit without it give CONFIRM=<the number of languages to '
                          'create> (make) or --confirm <that number>')
        self_dir = os.path.dirname(os.path.realpath(__file__))
        r = git(self_dir, 'rev-parse', '--show-toplevel')
        if r.returncode:
            raise Refused('%s is not inside a git work tree' % self_dir)
        self.repo = r.stdout.decode().strip()
        self.work = tempfile.mkdtemp(prefix='platurum-play.')
        os.chmod(self.work, 0o700)
        self.check_texts()
        self.email, self.pem = read_key(key_dir)
        self.check_docker()

    def check_texts(self):
        """D2: the texts of HEAD, checked by HEAD's own check.py, with HEAD's table equal to this script's"""
        r = git(self.repo, 'status', '--porcelain', '--', TEXTS)
        if r.returncode:
            raise Refused('git status of %s failed' % TEXTS)
        if r.stdout.strip():
            raise Refused('%s has uncommitted changes; what is sent is HEAD\'s texts: commit them first' % TEXTS)
        r = git(self.repo, 'rev-parse', '--verify', '--quiet', 'HEAD^{commit}')
        self.head = r.stdout.decode().strip()
        if r.returncode or not re.match(r'^[0-9a-f]{40}$', self.head):
            raise Refused('no HEAD commit in %s' % self.repo)
        n = os.path.join(self.work, 'texts')
        os.mkdir(n)
        # HEAD's check.py reads only the texts and HEAD's table (play-upload.py); nothing reads the catalogues here
        arch = git(self.repo, 'archive', self.head, TEXTS, 'contrib/platurum/release/play-upload.py')
        if arch.returncode:
            raise Refused('the store-listing texts: git archive of HEAD %s failed (no %s in it?)' % (self.head, TEXTS))
        if subprocess.run(['tar', '-x', '-C', n], input=arch.stdout, capture_output=True).returncode:
            raise Refused('the store-listing texts: the archive could not be unpacked')
        r = subprocess.run([sys.executable, '-I', '-B', os.path.join(n, TEXTS, 'check.py'), '--root', n],
                           stdin=subprocess.DEVNULL, capture_output=True)
        if r.returncode:
            out = [shown(l[len('refused: '):]) for l in r.stdout.decode('utf-8', 'replace').splitlines()
                   + r.stderr.decode('utf-8', 'replace').splitlines() if l.startswith('refused: ')]
            raise Refused('\n'.join(out) if out else 'the store-listing texts: the check of HEAD %s failed' % self.head)
        try:
            head_table = table_of(os.path.join(n, 'contrib/platurum/release/play-upload.py'))
        except (OSError, SyntaxError, ValueError):
            raise Refused('the store-listing texts: cannot read PLAY_LANG of HEAD\'s play-upload.py')
        if head_table != PLAY_LANG:
            raise Refused('the table of Play languages of HEAD %s is not this script\'s (play-upload.py PLAY_LANG): run the '
                          'play-upload.py of HEAD' % self.head)
        d = os.path.join(n, TEXTS)
        self.ours = {}
        for cat in sorted(os.listdir(d)):
            p = os.path.join(d, cat)
            if not os.path.isdir(p):
                continue
            if cat not in PLAY_LANG:
                raise Refused('the store-listing texts: %s has no row in the table of Play languages (play-upload.py PLAY_LANG)'
                              % cat)
            if PLAY_LANG[cat] is None:
                raise Refused('the store-listing texts: %s: Play offers no such language' % cat)
            body = {'language': PLAY_LANG[cat]}
            for field, name in TEXT_FILES:
                with open(os.path.join(p, name), 'rb') as f:
                    body[field] = f.read().decode('utf-8')
            if PLAY_LANG[cat] in self.ours:
                raise Refused('the store-listing texts: %s and %s map to one Play code %s (play-upload.py PLAY_LANG)'
                              % (self.ours[PLAY_LANG[cat]][0], cat, PLAY_LANG[cat]))
            self.ours[PLAY_LANG[cat]] = (cat, body)
        if DEFAULT_LISTING not in self.ours:
            raise Refused('the store-listing texts: no en')
        self.no_play = sorted(c for c, code in PLAY_LANG.items() if code is None)

    def read_listings(self, name, eid):
        """one edits.listings.list: {code: row}; refused unless the reply is a dict whose `listings` is a list of rows,
        each with a well-formed language of its own (case-insensitively unique)"""
        j = self.ok(name, *self.call(name, 'GET', self.edits('/%s/listings' % eid)))
        rows = j.get('listings') if isinstance(j, dict) else None
        if not isinstance(rows, list):
            raise Refused('%s: the reply holds no list of listings; nothing is sent' % name)
        out, folded = {}, set()
        for x in rows:
            lang = x.get('language') if isinstance(x, dict) else None
            if not isinstance(lang, str) or not LANG_RE.match(lang):
                raise Refused('%s: a listing without a well-formed language (%s)' % (name, shown(lang, 40)))
            if lang.casefold() in folded:
                raise Refused('%s: the language %s is listed twice' % (name, shown(lang, 40)))
            folded.add(lang.casefold())
            out[lang] = x
        return out

    def field_mismatch(self, lang, got, want):
        """the first field of the four where got differs from want: its name, both lengths and the first differing index"""
        for field in ('language',) + LISTING_FIELDS:
            g = got.get(field) if isinstance(got, dict) else None
            w = want[field]
            if g != w:
                if not isinstance(g, str):
                    return '%s: %s is missing or not text' % (lang, field)
                return '%s: %s differs (Play %d, ours %d characters; first difference at %d)' % (
                    lang, field, len(g), len(w), first_difference(g, w))
        return None

    def run(self):
        self.check()
        say('store listings of HEAD %s: %d languages of texts (%s)' % (self.head, len(self.ours), ' '.join(sorted(self.ours))))
        if self.stub:
            say('REHEARSAL against the stub container %s (no network)' % shown(self.stub))
        # C1 insert
        j = self.ok('edits.insert', *self.call('edits.insert', 'POST', self.edits(), body=b'{}'))
        eid = j.get('id') if isinstance(j, dict) else None
        if not isinstance(eid, str) or not EDIT_ID_RE.match(eid):
            raise Refused('edits.insert: the reply holds no edit id')
        self.edit = eid
        exp = j.get('expiryTimeSeconds')
        if isinstance(exp, str) and re.match(r'^[0-9]{1,12}$', exp):
            self.expiry = time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(int(exp)))
        say('edit %s made (it expires at %s)' % (eid, self.expiry))
        # C2 L0: what Play lists now
        l0 = self.read_listings('edits.listings.list', eid)
        folded = {c.casefold(): c for c in l0}
        if DEFAULT_LISTING.casefold() not in folded:
            raise Refused('edits.listings.list: Play lists no %s (the default listing); this run expects it and sends nothing'
                          % DEFAULT_LISTING)
        say('Play lists now (%d): %s' % (len(l0), ' '.join(shown(c, 40) for c in sorted(l0))))
        create = sorted(c for c in self.ours if c.casefold() not in folded and c != DEFAULT_LISTING)
        ours_folded = {c.casefold() for c in self.ours}
        for c in sorted(self.ours):
            if c.casefold() not in folded:
                continue
            row, body = l0[folded[c.casefold()]], self.ours[c][1]
            parts = []
            for field, label in zip(LISTING_FIELDS, ('title', 'short', 'full')):
                g = row.get(field) if isinstance(row.get(field), str) else ''
                parts.append('%s %s' % (label, 'same' if g == body[field] else
                                        'differs (Play %d, ours %d characters)' % (len(g), len(body[field]))))
            say('listed in Play, not written: %s (as %s): %s' % (c, shown(folded[c.casefold()], 40), ', '.join(parts)))
        untouched = sorted(c for c in l0 if c.casefold() not in ours_folded)
        say('listed in Play, no texts here, untouched (%d): %s' % (len(untouched), ' '.join(shown(c, 40) for c in untouched)
                                                                    or 'none'))
        for c in create:
            for u in untouched:
                if base_language(u) == base_language(c):
                    say('WARNING: %s is to be created while Play lists %s of the same base language; if Play takes both '
                        'for one language, answer n' % (c, shown(u, 40)))
        if not create:
            say('every language of the texts has a store listing: nothing to send')
            self.delete()
            return 0
        if self.a['confirm'] is not None and self.a['confirm'] != str(len(create)):
            raise Refused('--confirm %s is not the number of languages to create, %d' % (self.a['confirm'], len(create)))
        # C3 one PUT per language to create, and nothing else
        for c in create:
            body = self.ours[c][1]
            status, reply = self.call('edits.listings.update', 'PUT', self.edits('/%s/listings/%s' % (eid, c)),
                                      body=json.dumps(body, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
            if status == 403:
                raise Refused('edits.listings.update %s: Google answered HTTP 403: %s\n%s' % (c, google_error(reply), PERMISSION_HINT))
            j = self.ok('edits.listings.update %s' % c, status, reply)
            bad = self.field_mismatch(c, j, body)
            if bad:
                raise Refused('edits.listings.update: Play\'s answer is not the listing that was sent: %s' % bad)
        say('listings written in the edit (%d): %s' % (len(create), ' '.join(create)))
        # C4 L1: exactly L0 and the created ones; L0's rows unchanged as whole rows; the created ones ours, nothing else
        l1 = self.read_listings('edits.listings.list (after)', eid)
        want = set(l0) | set(create)
        if set(l1) != want:
            raise Refused('edits.listings.list (after): Play lists %s; expected the earlier languages and the created ones: '
                          'missing %s, extra %s' % (len(l1), shown(' '.join(sorted(want - set(l1))) or 'none'),
                                                    shown(' '.join(sorted(set(l1) - want)) or 'none')))
        for c in l0:
            if l1[c] != l0[c]:
                raise Refused('edits.listings.list (after): the listing %s that Play already had is not the same; nothing is '
                              'committed' % shown(c, 40))
        for c in create:
            bad = self.field_mismatch(c, l1[c], self.ours[c][1])
            extra = sorted(k for k, v in l1[c].items() if k not in ('language',) + LISTING_FIELDS and v not in ('', None, [], {}))
            if bad or extra:
                raise Refused('edits.listings.list (after): the created listing is not ours: %s'
                              % (bad or '%s: other fields %s' % (c, shown(' '.join(extra), 80))))
        # C5 Google's own check of the edit
        self.ok('edits.validate', *self.call('edits.validate', 'POST', self.edits('/%s:validate' % eid)))
        say('edit validated by Google')
        # the summary and the question
        say('HEAD %s; to create (%d): %s' % (self.head, len(create), ' '.join(create)))
        say('no Play language, skipped: %s' % (' '.join(self.no_play) or 'none'))
        if self.a['nsfr']:
            say('review: changesNotSentForReview=true: the listings are not sent for review; send them in Play Console -> '
                'Publishing overview')
        else:
            say('review: committed without changesNotSentForReview: Google decides whether these listings go to review now; '
                'Play Console -> Publishing overview shows them. To hold them for your own "Send for review", run with '
                'NOT_SENT_FOR_REVIEW=1 (--not-sent-for-review)')
        say('the edit expires at %s' % self.expiry)
        if self.a['confirm'] is None:
            sys.stdout.write('Commit: create %d store listings of %s? [y/N] ' % (len(create), PACKAGE))
            sys.stdout.flush()
            ans = sys.stdin.readline().strip().lower()
            if ans not in ('y', 'yes'):
                say('not committed')
                self.delete()
                return 1
        else:
            say('confirmed by --confirm %s' % self.a['confirm'])
        # C6 commit: from its start the outcome may be unknown (delete() then sends nothing)
        self.committing = True
        self.ok('edits.commit', *self.call('edits.commit', 'POST', self.edits('/%s:commit' % eid)
                                           + ('?changesNotSentForReview=true' if self.a['nsfr'] else '')))
        self.edit = None
        say('OK: %d store listings committed (edit %s): %s' % (len(create), eid, ' '.join(create)))
        return 0

    def delete(self):
        if not self.edit:
            return
        if self.committing:
            eid, self.edit = self.edit, None
            say('the commit of edit %s was started and its outcome is unknown: look at the store listing\'s languages in Play '
                'Console; a new run creates only the languages still missing (an edit that was not committed expires at %s)'
                % (eid, self.expiry))
            return
        Uploader.delete(self)


# --images (BR-474): the phone screenshots of the store listings
IMG_TYPE = 'phoneScreenshots'                               # the only image type this script ever writes
TABLET_TYPES = ('sevenInchScreenshots', 'tenInchScreenshots')   # read only: en-US's, before its deleteall and after its uploads
TABLET_DIRS = ('tablet7', 'tablet10')                       # beside the phone frames of a catalogue: never opened
CAT_RE = re.compile(r'^[a-z]{2,3}(_[A-Z]{2})?$')            # a top-level name shaped like a catalogue
FRAME_RE = re.compile(r'^0([1-7])-[a-z0-9][a-z0-9-]*\.png$')
FRAMES = 7
# Google Play Console Help, "Add preview assets" (support.google.com/googleplay/android-developer/answer/9866151, read
# 08.12.2026): phone screenshots "JPEG or 24-bit PNG (no alpha)", "up to 8 MB each", "each side between 320 px and 3,840 px",
# "the maximum dimension can't be more than 2.3 times as long as the minimum dimension"; 8 MB taken as 8 000 000 bytes
IMG_MAX_BYTES = 8000000
IMG_MIN_SIDE, IMG_MAX_SIDE = 320, 3840
RATIO_NUM, RATIO_DEN = 23, 10                               # long * 10 <= short * 23
PNG_SIG = b'\x89PNG\r\n\x1a\n'
HEX64_RE = re.compile(r'^[0-9a-fA-F]{64}$')
HEX40_RE = re.compile(r'^[0-9a-fA-F]{40}$')


def png_problem(b):
    """(None, (width, height)) for a PNG Play takes as a phone screenshot; else (the reason, None). Nothing is decoded:
    the signature, every chunk's length and CRC, IHDR first, at least one IDAT, IEND last and nothing after it,
    8-bit RGB without tRNS, the sides and the ratio."""
    if b[:8] != PNG_SIG:
        return 'not a PNG (no PNG signature)', None
    i, chunks = 8, []
    while True:
        if i + 12 > len(b):
            return 'not a PNG (no IEND chunk at its end)', None
        n = int.from_bytes(b[i:i + 4], 'big')
        if n > 0x7fffffff or i + 12 + n > len(b):
            return 'not a PNG (a chunk runs past the end of the file)', None
        t = b[i + 4:i + 8]
        if zlib.crc32(b[i + 4:i + 8 + n]) != int.from_bytes(b[i + 8 + n:i + 12 + n], 'big'):
            return 'not a PNG (chunk %s: bad CRC)' % shown(t.decode('latin-1'), 8), None
        chunks.append((t, b[i + 8:i + 8 + n]))
        i += 12 + n
        if t == b'IEND':
            break
    if i != len(b):
        return 'not a PNG (bytes after IEND)', None
    if chunks[0][0] != b'IHDR' or len(chunks[0][1]) != 13:
        return 'not a PNG (no IHDR first)', None
    h = chunks[0][1]
    w, ht = int.from_bytes(h[0:4], 'big'), int.from_bytes(h[4:8], 'big')
    depth, ctype, comp, filt, inter = h[8], h[9], h[10], h[11], h[12]
    names = [t for t, _ in chunks]
    if b'IDAT' not in names:
        return 'not a PNG (no IDAT chunk)', None
    if comp != 0 or filt != 0 or inter not in (0, 1):
        return 'not a PNG (IHDR: compression %d, filter %d, interlace %d)' % (comp, filt, inter), None
    if depth != 8 or ctype != 2:
        return ('not a 24-bit RGB PNG (bit depth %d, colour type %d; Google takes "24-bit PNG (no alpha)")'
                % (depth, ctype)), None
    if b'tRNS' in names:
        return 'a tRNS chunk (transparency; Google takes "24-bit PNG (no alpha)")', None
    if not (IMG_MIN_SIDE <= w <= IMG_MAX_SIDE and IMG_MIN_SIDE <= ht <= IMG_MAX_SIDE):
        return '%dx%d px: each side must be %d to %d px' % (w, ht, IMG_MIN_SIDE, IMG_MAX_SIDE), None
    if max(w, ht) * RATIO_DEN > min(w, ht) * RATIO_NUM:
        return '%dx%d px: the long side is more than 2.3 times the short one' % (w, ht), None
    return None, (w, ht)


class Imager(Uploader):
    """--images (BR-474, plan v1 + E1-E12): in one edit, make the phone screenshots of every SHOTS language our 7 frames
    in order; a language already showing them, a language Play lists that SHOTS lacks and every other image type are
    never written"""

    def check(self):
        a = self.a
        home = os.environ.get('HOME', '')
        dkey = os.path.join(home, '.local/share/platurum-release') if home else ''
        key_dir = a['key_dir'] or dkey
        if not key_dir.startswith('/'):
            raise Refused('--key-dir must be an absolute path (with HOME empty give it)')
        if self.stub and (not a['key_dir'] or (dkey and os.path.realpath(key_dir) == os.path.realpath(dkey))):
            raise Refused('a rehearsal (--stub) needs a --key-dir other than the default one')
        self.key_dir = key_dir
        if a['confirm'] is None and not a['dry'] and not sys.stdin.isatty():
            raise Refused('no terminal for the question [y/N]; to commit without it give CONFIRM=<the number of languages to '
                          'replace> (make) or --confirm <that number>; DRY_RUN=1 (--dry-run) commits nothing')
        self.work = tempfile.mkdtemp(prefix='platurum-play.')
        os.chmod(self.work, 0o700)
        self.check_shots()
        self.email, self.pem = read_key(key_dir)
        self.check_docker()

    def frame(self, src, dst):
        """the private copy of one frame: (sha256, sha1, (width, height)); refused unless a regular file Play takes"""
        try:
            fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            raise Refused('SHOTS: %s cannot be opened (a symbolic link?)' % src)
        with os.fdopen(fd, 'rb') as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise Refused('SHOTS: %s is not a regular file' % src)
            data = f.read(IMG_MAX_BYTES + 1)
        if len(data) > IMG_MAX_BYTES:
            raise Refused('SHOTS: %s is larger than %d bytes (Google: up to 8 MB)' % (src, IMG_MAX_BYTES))
        with open(dst, 'xb') as o:
            o.write(data)
        why, size = png_problem(data)
        if why:
            raise Refused('SHOTS: %s: %s' % (src, why))
        return hashlib.sha256(data).hexdigest(), hashlib.sha1(data).hexdigest(), size

    def check_shots(self):
        """D2: SHOTS's catalogues and their 7 frames, copied, checked and hashed before anything is sent"""
        d = self.a['images']
        if not os.path.isdir(d):
            raise Refused('SHOTS %s is not a directory' % d)
        cats, self.ignored, codes = [], [], {}
        for name in sorted(os.listdir(d)):
            if not CAT_RE.match(name):
                self.ignored.append(name)
                continue
            st = os.lstat(os.path.join(d, name))
            if not stat.S_ISDIR(st.st_mode):
                raise Refused('SHOTS: %s must be a directory (not a link or a file)' % name)
            if name not in PLAY_LANG:
                raise Refused('SHOTS: %s has no row in the table of Play languages (play-upload.py PLAY_LANG)' % name)
            if PLAY_LANG[name] is None:
                raise Refused('SHOTS: %s: Play offers no such language' % name)
            if PLAY_LANG[name] in codes:
                raise Refused('SHOTS: %s and %s map to one Play code %s (play-upload.py PLAY_LANG)'
                              % (codes[PLAY_LANG[name]], name, PLAY_LANG[name]))
            codes[PLAY_LANG[name]] = name
            cats.append(name)
        if not cats:
            raise Refused('SHOTS %s holds no catalogue directory (en, ru_RU, ...)' % d)
        os.mkdir(os.path.join(self.work, 'img'))
        self.shots, names, first = {}, None, None
        for cat in cats:
            p = os.path.join(d, cat)
            files = []
            for e in sorted(os.listdir(p)):
                st = os.lstat(os.path.join(p, e))
                if e in TABLET_DIRS and stat.S_ISDIR(st.st_mode):
                    continue   # the tablets: never opened
                if FRAME_RE.match(e) and stat.S_ISREG(st.st_mode):
                    files.append(e)
                    continue
                raise Refused('SHOTS: %s/%s is neither a phone frame (a file 0[1-7]-<scene>.png) nor tablet7/ or tablet10/'
                              % (cat, shown(e, 80)))
            files.sort(key=lambda f: int(FRAME_RE.match(f).group(1)))
            if [int(FRAME_RE.match(f).group(1)) for f in files] != list(range(1, FRAMES + 1)):
                raise Refused('SHOTS: %s holds %d phone frames numbered %s; exactly 7 expected, 01 to 07 once each'
                              % (cat, len(files), ' '.join(f[:2] for f in files) or 'none'))
            if names is None:
                names, first = files, cat
            elif files != names:
                raise Refused('SHOTS: the frames of %s are not named as those of %s (%s)' % (cat, first, ' '.join(names)))
            q = os.path.join(self.work, 'img', cat)
            os.mkdir(q)
            rows = []
            for i, f in enumerate(files, 1):
                dst = os.path.join(q, '%d.png' % i)
                s256, s1, size = self.frame(os.path.join(p, f), dst)
                rows.append({'file': f, 'copy': dst, 'sha256': s256, 'sha1': s1, 'size': size})
            if len({r['sha256'] for r in rows}) != FRAMES:
                raise Refused('SHOTS: %s holds two equal frames' % cat)
            self.shots[PLAY_LANG[cat]] = (cat, rows)
        self.names = names
        self.digest = hashlib.sha256(''.join('%s %d %s\n' % (code, i, r['sha256']) for code in sorted(self.shots)
                                             for i, r in enumerate(self.shots[code][1], 1)).encode('ascii')).hexdigest()

    def img_url(self, eid, code, typ, upload=False):
        if upload:
            return '%s/upload/androidpublisher/v3/applications/%s/edits/%s/listings/%s/%s?uploadType=media' % (
                self.api, PACKAGE, eid, code, typ)
        return self.edits('/%s/listings/%s/%s' % (eid, code, typ))

    def read_images(self, name, eid, code, typ):
        """one edits.images.list: (the images as Play sent them, [(id, sha256 lower-cased or None)]); refused unless
        `images` is absent (the reference: "The response may be empty") or a list of images with an id each"""
        j = self.ok(name, *self.call(name, 'GET', self.img_url(eid, code, typ)))
        if not isinstance(j, dict):
            raise Refused('%s: unexpected reply' % name)
        rows = j.get('images', [])
        if not isinstance(rows, list):
            raise Refused('%s: the reply holds no list of images; nothing is committed' % name)
        out = []
        for x in rows:
            if not isinstance(x, dict) or not isinstance(x.get('id'), str) or not x['id']:
                raise Refused('%s: an image without an id; nothing is committed' % name)
            h = x.get('sha256')
            out.append((x['id'], h.lower() if isinstance(h, str) and HEX64_RE.match(h) else None))
        return rows, out

    def image_pairs(self, name, eid, code, typ):
        """E10 (round 1, review B5): one edits.images.list as [(id, sha256 as Play sent it)], in Play's order: what names
        an image; its url (a preview link) is left out, as Google may give it anew on every read"""
        return [(x['id'], x.get('sha256')) for x in self.read_images(name, eid, code, typ)[0]]

    def run(self):
        self.check()
        say('phone screenshots of SHOTS %s: %d languages, 7 frames each (%s): %s'
            % (shown(self.a['images']), len(self.shots), ' '.join(self.names), ' '.join(sorted(self.shots))))
        if self.ignored:
            say('not a catalogue, not read: %s' % ' '.join(shown(n, 40) for n in self.ignored))
        if self.stub:
            say('REHEARSAL against the stub container %s (no network)' % shown(self.stub))
        if self.a['dry']:
            say('DRY RUN: everything up to Google\'s validate, then the edit is deleted; nothing is committed')
        # C1 insert
        j = self.ok('edits.insert', *self.call('edits.insert', 'POST', self.edits(), body=b'{}'))
        eid = j.get('id') if isinstance(j, dict) else None
        if not isinstance(eid, str) or not EDIT_ID_RE.match(eid):
            raise Refused('edits.insert: the reply holds no edit id')
        self.edit = eid
        exp = j.get('expiryTimeSeconds')
        if isinstance(exp, str) and re.match(r'^[0-9]{1,12}$', exp):
            self.expiry = time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(int(exp)))
        say('edit %s made (it expires at %s)' % (eid, self.expiry))
        # C2 the listings: every SHOTS language must be one of them (D3)
        j = self.ok('edits.listings.list', *self.call('edits.listings.list', 'GET', self.edits('/%s/listings' % eid)))
        rows = j.get('listings') if isinstance(j, dict) else None
        if not isinstance(rows, list) or not all(isinstance(x, dict) and isinstance(x.get('language'), str) for x in rows):
            raise Refused('edits.listings.list: the reply holds no list of listings; nothing is sent')
        listed = {x['language'] for x in rows}
        missing = sorted(c for c in self.shots if c not in listed)
        if missing:
            raise Refused('SHOTS holds languages Play has no store listing for: %s; nothing is sent (their listings first: '
                          'make play-listings)' % ' '.join('%s (%s)' % (c, self.shots[c][0]) for c in missing))
        untouched = sorted(listed - set(self.shots))
        # C3 L0: the phone screenshots of every SHOTS language; ours = our 7 sha256 in order (E9: lower-cased)
        l0, replace, why = {}, [], {}
        for c in sorted(self.shots):
            _, l0[c] = self.read_images('edits.images.list %s' % c, eid, c, IMG_TYPE)
            ours = [r['sha256'] for r in self.shots[c][1]]
            if [h for _, h in l0[c]] == ours:
                continue
            replace.append(c)
            if any(h is None for _, h in l0[c]):   # E12: an image without a hex sha256 cannot be ours
                why[c] = 'Play had %d, some without a sha256 in hex (they cannot be ours)' % len(l0[c])
            elif not l0[c]:
                why[c] = 'Play had none of its own'
            elif sorted(h for _, h in l0[c]) == sorted(ours):
                why[c] = 'Play had our 7 in another order'
            else:
                why[c] = 'Play had %d others' % len(l0[c])
        if not replace:
            say('every language of SHOTS already shows our 7 phone screenshots in order: nothing to change')
            self.delete()
            return 0
        if self.a['confirm'] is not None and self.a['confirm'] != str(len(replace)):
            raise Refused('--confirm %s is not the number of languages to replace, %d' % (self.a['confirm'], len(replace)))
        # C4 per language to replace: deleteall, then our 7 in order; en-US's tablets read before and after (E10)
        for c in replace:
            tablets = None
            if c == DEFAULT_LISTING:
                tablets = [self.image_pairs('edits.images.list %s %s' % (c, t), eid, c, t) for t in TABLET_TYPES]
            if l0[c]:
                name = 'edits.images.deleteall %s' % c
                status, reply = self.call(name, 'DELETE', self.img_url(eid, c, IMG_TYPE))
                if status == 403:
                    raise Refused('%s: Google answered HTTP 403: %s\n%s' % (name, google_error(reply), PERMISSION_HINT))
                j = self.ok(name, status, reply)
                gone = j.get('deleted') if isinstance(j, dict) else None   # N5: counted, not trusted
                say('%s: %s' % (c, ('%d phone screenshots deleted in the edit' % len(gone)) if isinstance(gone, list)
                                else 'phone screenshots deleted in the edit'))
            for i, r in enumerate(self.shots[c][1], 1):
                name = 'edits.images.upload %s %02d' % (c, i)
                status, reply = self.call(name, 'POST', self.img_url(eid, c, IMG_TYPE, upload=True), image=r['copy'])
                if status == 403:
                    raise Refused('%s: Google answered HTTP 403: %s\n%s' % (name, google_error(reply), PERMISSION_HINT))
                j = self.ok(name, status, reply)
                img = j.get('image') if isinstance(j, dict) else None
                h = img.get('sha256') if isinstance(img, dict) else None
                h1 = img.get('sha1') if isinstance(img, dict) else None
                if not (isinstance(h, str) and HEX64_RE.match(h) and h.lower() == r['sha256']):
                    raise Refused('%s: Play read another image (sha256 %s), not %s %s'
                                  % (name, shown(h, 70), r['file'], r['sha256']))
                if h1 is not None and not (isinstance(h1, str) and HEX40_RE.match(h1) and h1.lower() == r['sha1']):
                    raise Refused('%s: Play read another image (sha1 %s), not %s %s'
                                  % (name, shown(h1, 50), r['file'], r['sha1']))
            say('%s: our 7 phone screenshots uploaded in the edit' % c)
            if tablets is not None:
                after = [self.image_pairs('edits.images.list %s %s (after)' % (c, t), eid, c, t) for t in TABLET_TYPES]
                if after != tablets:   # the same images, by id and sha256, in the same order
                    raise Refused('edits.images.list %s: its 7-inch or 10-inch screenshots changed while its phone screenshots '
                                  'were replaced; nothing is committed' % c)
        # C5 the read-back of every SHOTS language: exactly our 7, in order (replaced and untouched alike)
        for c in sorted(self.shots):
            name = 'edits.images.list %s (after)' % c
            _, got = self.read_images(name, eid, c, IMG_TYPE)
            if [h for _, h in got] != [r['sha256'] for r in self.shots[c][1]]:
                raise Refused('%s: Play\'s phone screenshots of %s are not our 7 in order (Play lists %d; %s in this edit); '
                              'nothing is committed' % (name, c, len(got), 'replaced' if c in replace else 'untouched'))
        # C6 Google's own check of the edit
        self.ok('edits.validate', *self.call('edits.validate', 'POST', self.edits('/%s:validate' % eid)))
        say('edit validated by Google')
        # the summary and the question
        for c in sorted(self.shots):
            if c in replace:
                say('%s (%s): replaced: %s; now our 7' % (c, self.shots[c][0], why[c]))
            else:
                say('%s (%s): already our 7, untouched' % (c, self.shots[c][0]))
        say('listed in Play, not in SHOTS, untouched (%d): %s' % (len(untouched), ' '.join(shown(c, 40) for c in untouched)
                                                                  or 'none'))
        if DEFAULT_LISTING in replace:   # N2
            say('en-US is replaced (Play had %d, uploaded in Play Console): every listed language without phone screenshots '
                'of its own shows en-US\'s' % len(l0[DEFAULT_LISTING]))
        say('digest of every code, position and sha256 of SHOTS: %s' % self.digest)   # N3
        say('to replace (%d): %s' % (len(replace), ' '.join(replace)))
        if self.a['nsfr']:
            say('review: changesNotSentForReview=true: the screenshots are not sent for review; send them in Play Console -> '
                'Publishing overview')
        else:
            say('review: committed without changesNotSentForReview: Google decides whether these screenshots go to review now')
        say('the edit expires at %s' % self.expiry)
        if self.a['dry']:
            say('DRY RUN: not committed')
            self.delete()
            return 0
        if self.a['confirm'] is None:
            sys.stdout.write('Commit: replace the phone screenshots of %d languages of %s? [y/N] ' % (len(replace), PACKAGE))
            sys.stdout.flush()
            ans = sys.stdin.readline().strip().lower()
            if ans not in ('y', 'yes'):
                say('not committed')
                self.delete()
                return 1
        else:
            say('confirmed by --confirm %s' % self.a['confirm'])
        # C7 commit: from its start the outcome may be unknown (delete() then sends nothing)
        self.committing = True
        self.ok('edits.commit', *self.call('edits.commit', 'POST', self.edits('/%s:commit' % eid)
                                           + ('?changesNotSentForReview=true' if self.a['nsfr'] else '')))
        self.edit = None
        say('OK: the phone screenshots of %d languages committed (edit %s): %s' % (len(replace), eid, ' '.join(replace)))
        return 0

    def delete(self):
        if not self.edit:
            return
        if self.committing:
            eid, self.edit = self.edit, None
            say('the commit of edit %s was started and its outcome is unknown: look at the phone screenshots in Play '
                'Console; a new run replaces only the languages whose screenshots still differ (an edit that was not '
                'committed expires at %s)' % (eid, self.expiry))
            return
        Uploader.delete(self)


def google_error(reply):
    """Google's error message (error.message of its JSON, else the text), printable ASCII, at most 400 characters"""
    try:
        j = json.loads(reply.decode('utf-8'))
        if isinstance(j, dict):
            e = j.get('error')
            if isinstance(e, dict) and isinstance(e.get('message'), str):
                return shown(e['message'])
            if isinstance(e, str):
                return shown(e + ((': ' + j['error_description']) if isinstance(j.get('error_description'), str) else ''))
    except (UnicodeDecodeError, ValueError):
        pass
    return shown(reply.decode('utf-8', 'replace'))


def echo_matches(j, track):
    """Play's track answer is the track sent: the track, one release with this code, completed, the same notes"""
    try:
        r, s = j['releases'], track['releases'][0]
        if j.get('track') != TRACK or len(r) != 1:
            return False
        r = r[0]
        got = sorted((n['language'], n['text']) for n in r.get('releaseNotes', []))
        want = sorted((n['language'], n['text']) for n in s['releaseNotes'])
        return r.get('versionCodes') == s['versionCodes'] and r.get('status') == 'completed' and got == want
    except (KeyError, TypeError, AttributeError):
        return False


def parse(argv):
    a = {'tag': None, 'key_dir': '', 'out_root': '', 'confirm': None, 'stub': '', 'listings': False, 'nsfr': False,
         'images': None, 'dry': False}
    i = 0
    while i < len(argv):
        t = argv[i]
        if t in ('--key-dir', '--out-root', '--confirm', '--stub', '--images'):
            # an empty value is refused like a missing one: --stub "" would otherwise be real mode, and --key-dir "" or
            # --out-root "" the real defaults (a wrapper's unset variable)
            if i + 1 >= len(argv) or argv[i + 1] == '':
                raise Refused('%s needs a value' % t)
            v = argv[i + 1]
            if t == '--confirm' and not CODE_RE.match(v):
                if '--images' in argv:
                    raise Refused('--confirm must be the number of languages to replace (digits): %s' % shown(v, 40))
                if '--listings' in argv:
                    raise Refused('--confirm must be the number of languages to create (digits): %s' % shown(v, 40))
                raise Refused('--confirm must be the versionCode (digits): %s' % shown(v, 40))
            a[t[2:].replace('-', '_')] = v
            i += 2
        elif t == '--listings':
            a['listings'] = True
            i += 1
        elif t == '--not-sent-for-review':
            a['nsfr'] = True
            i += 1
        elif t == '--dry-run':
            a['dry'] = True
            i += 1
        elif t in ('-h', '--help'):
            print(__doc__)
            sys.exit(0)
        elif t.startswith('-'):
            raise Refused('unknown option: %s' % shown(t, 40))
        elif a['tag'] is None:
            a['tag'] = t
            i += 1
        else:
            raise Refused('extra argument: %s' % shown(t, 40))
    if a['images'] is not None:
        # BR-474: the phone screenshots of SHOTS; no release, no texts (E7: every other combination refused)
        if a['listings']:
            raise Refused('--images and --listings are two runs: give one of them')
        if a['tag'] is not None:
            raise Refused('--images takes no TAG: it sends the phone screenshots of SHOTS, not a release')
        if a['out_root']:
            raise Refused('--out-root is not read with --images')
        if not a['images'].startswith('/'):
            raise Refused('--images must be an absolute path: %s' % shown(a['images'], 80))
        if a['dry'] and a['confirm'] is not None:
            raise Refused('--dry-run commits nothing: --confirm is not read with it')
        return a
    if a['dry']:
        raise Refused('--dry-run is read with --images only')
    if a['listings']:
        # BR-365: the store listings of HEAD's texts; no release is read
        if a['tag'] is not None:
            raise Refused('--listings takes no TAG: it sends the store-listing texts of HEAD, not a release')
        if a['out_root']:
            raise Refused('--out-root is not read with --listings')
        return a
    if a['nsfr']:
        raise Refused('--not-sent-for-review is read with --listings or --images only')
    if a['tag'] is None:
        raise Refused('usage: play-upload.py TAG [--key-dir DIR] [--out-root DIR] [--confirm VERSIONCODE]')
    return a


def main(argv):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    up = None
    try:
        a = parse(argv)
        up = Imager(a) if a['images'] is not None else Lister(a) if a['listings'] else Uploader(a)
        return up.run()
    except Refused as e:
        msg = str(e).split('\n')
        print('play-upload: refused: ' + msg[0], file=sys.stderr)
        for l in msg[1:]:
            print('play-upload: ' + l, file=sys.stderr)
        if up:
            up.delete()
        return 1
    except KeyboardInterrupt:
        print('\nplay-upload: interrupted', file=sys.stderr)
        if up:
            up.delete()
        return 130
    except Exception as e:   # never a traceback: a value from a reply or the key could be in it
        print('play-upload: FAILED: internal error (%s)' % type(e).__name__, file=sys.stderr)
        if up:
            up.delete()
        return 1
    finally:
        if up:
            up.cleanup()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
