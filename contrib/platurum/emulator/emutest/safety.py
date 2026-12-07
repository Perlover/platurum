"""What S10–S12 share (BR-462, track emu-safety-1, plan v2 + edits E1–E16): Android's and the stand's answers read as
values, and the judges of the named checks. Pure functions over recorded text where they can be (the cells feed them
excerpts recorded on the emulator, fixtures/), so each judge is shown red on its own.

Oracles (brief item 3): Android (`dumpsys`, `cmd jobscheduler`, logcat), bitcoind (the chain, the mempool, the watch-only
wallet `w1watch`), electrumx (the server the app's job asks), the pinned decoder — never a figure of the app.
"""
import hashlib
import json
import re
import socket
import time

from .android import norm

PKG = 'app.platurum.test.electrum'
WATCH_PROC = PKG + ':channelwatch'          # contrib/android/p4a_hook.py: ChannelWatchService's process
JOB_ID = 7615                               # ChannelWatchJobService.JOB_ID
BREACH_ID = 3                               # ChannelWatchJobService.NOTIFICATION_ID
# the inventory's text of the notification (watch-breach-app-killed row), not the app's string table
BREACH_TEXT = ("A channel peer tried to cheat by publishing an old channel state. Open the wallet so it can claim the "
               "channel's funds.")
STARTING_BG = 'starting the background process'        # ChannelWatchJobService.onStartJob, the app not running
KEEPING_AWAKE = 'keeping the app awake'                  # ChannelWatchJobService.onStartJob, the app running

# `adb logcat -v threadtime`: «MM-DD HH:MM:SS.mmm  PID  TID L TAG: message»
_LINE = re.compile(r'^\d\d-\d\d \d\d:\d\d:\d\d\.\d+\s+(\d+)\s+(\d+)\s+([VDIWEFA])\s+(.*?)\s*: (.*)$')
_START = re.compile(r'Start proc (\d+):([^/\s]+)/\S+ for ([\w ]+?) \{([^}]*)\}')


def parse_line(line: str):
    """(pid, tag, message) of a threadtime line, or None"""
    m = _LINE.match(line or '')
    if not m:
        return None
    return int(m.group(1)), m.group(4).strip(), m.group(5)


def job_host(lines, pkg=PKG) -> dict:
    """plan v2 E1 + recheck E14 — what happened past `run -f`, from logcat lines only:
    host_pid      the process Android started to host ChannelWatchJobService (`Start proc … for service {…JobService}`)
    watch_pid     the process started for ChannelWatchService, named `<pkg>:channelwatch`
    started_bg    the job host logged «starting the background process»; kept_awake: «keeping the app awake»
    checked       [(pid, message)] of `channels checked:`; done: [(pid, message)] of `done:`; marker: [(pid, message)] of
                  a fault's marker line"""
    out = {'host_pid': None, 'watch_pid': None, 'started_bg': False, 'kept_awake': False, 'checked': [], 'done': [],
           'marker': []}
    for line in lines:
        m = _START.search(line)
        if m:
            pid, proc, comp = int(m.group(1)), m.group(2), m.group(4)
            if proc == pkg and comp.endswith('ChannelWatchJobService'):
                out['host_pid'] = pid
            elif proc == pkg + ':channelwatch':
                out['watch_pid'] = pid
            continue
        p = parse_line(line)
        if p is None:
            continue
        pid, tag, msg = p
        if STARTING_BG in msg and 'ChannelWatchJob' in tag:
            out['started_bg'] = True
        if KEEPING_AWAKE in msg and 'ChannelWatchJob' in tag:
            out['kept_awake'] = True
        if 'channels checked:' in msg:
            out['checked'].append((pid, msg))
        if re.search(r'\bdone: \{', msg):
            out['done'].append((pid, msg))
        if 'PLATURUM-' + 'FAULT' in msg:
            out['marker'].append((pid, msg))
    return out


def background_path_problems(h: dict) -> list:
    """E1's conditions 1–2 on job_host()'s answer (3 — no app log of the host pid — is read on the device): empty when
    the check ran in `:channelwatch` and nowhere else"""
    bad = []
    if h['host_pid'] is None:
        bad.append('no «Start proc … ChannelWatchJobService» after `run -f`')
    if not h['started_bg']:
        bad.append(f'the job host never logged «{STARTING_BG}»')
    if h['kept_awake']:
        bad.append(f'the job host logged «{KEEPING_AWAKE}»: the in-app path')
    if h['watch_pid'] is None:
        bad.append('no process `:channelwatch` started')
    pids = {pid for pid, _ in h['checked'] + h['done']}
    if h['watch_pid'] is not None and pids - {h['watch_pid']}:
        bad.append(f'`channels checked:`/`done:` from pids {sorted(pids)}, not only `:channelwatch` {h["watch_pid"]}')
    return bad


def job_state(out: str) -> str:
    """`cmd jobscheduler get-job-state <pkg> <id>`: its first line — measured on API 34 (fixtures/s12-job-state-*.txt):
    `waiting` for a scheduled job, `unknown(<uid>/jid<id>)` for none; 'unknown' when the job is not scheduled"""
    first = (out or '').strip().split('\n')[0].strip()
    return 'unknown' if not first or first.lower().startswith('unknown') else first


# --- `dumpsys activity permissions` (P2, fixtures/s10-uri-permissions.dumpsys.txt) ---
_GRANT = re.compile(r'^\s*UriPermission\{\S+ (\S+) \[user \d+\]\}\s*$')
_TARGET = re.compile(r'\btargetPkg=(\S+)')
_PERSISTED = re.compile(r'\bpersisted=0x([0-9a-f]+)')
EXTERNAL_DOC = 'content://com.android.externalstorage.documents/document/'


def uri_grants(dump: str, pkg=PKG) -> dict:
    """{uri: persisted mode flags} of the URI grants Android holds for `pkg` (0 = a temporary grant only)"""
    out, uri, target = {}, None, None
    for line in (dump or '').split('\n'):
        m = _GRANT.match(line)
        if m:
            uri, target = m.group(1), None
            continue
        if uri is None:
            continue
        t = _TARGET.search(line)
        if t:
            target = t.group(1)
        p = _PERSISTED.search(line)
        if p and target == pkg:
            out[uri] = int(p.group(1), 16)
            uri = None
    return out


def download_uri(name: str) -> str:
    """the document URI of `/sdcard/Download/<name>` in the device storage's provider — DocumentsContract's encoding of
    the id `primary:Download/<name>` (Uri.encode: `-_.!~*'()` and alphanumerics kept), as recorded in P2"""
    from urllib.parse import quote
    return EXTERNAL_DOC + quote('primary:Download/' + name, safe="-_.!~*'()")


def judge_persisted(before: dict, after: dict, new_files: list):
    """S10's named check `s10.place.persisted`: the grants gained between before and after are exactly the URIs of the
    files the system window created, each persisted for read and write (flags 0x3)"""
    want = {download_uri(n) for n in new_files}
    gained = {u: f for u, f in after.items() if u not in before}
    persisted = {u for u, f in gained.items() if f & 3 == 3}
    if new_files and persisted == want and set(gained) == want:
        return True, ''
    return False, (f'expected the persisted read+write grants of {sorted(new_files)}; gained {gained} '
                   f'(persisted: {sorted(persisted)})')


def judge_penalty(spender: dict, outputs_ismine: list, outpoint: str):
    """S12's named check `s12.chain.penalty` from bitcoind: spender — the transaction spending the revoked commitment's
    to_local output (getrawtransaction verbose) or None; outputs_ismine — [(address, ismine in w1watch)] of its
    outputs. Returns (ok, message)."""
    if spender is None:
        return False, f'expected a confirmed transaction spending {outpoint} (Ci\'s to_local) to W1; it is unspent'
    if not spender.get('confirmations'):
        return False, f'the spender {spender.get("txid")} of {outpoint} is not in a block'
    foreign = [a for a, mine in outputs_ismine if not mine]
    if not outputs_ismine or foreign:
        return False, (f'the spender {spender.get("txid")} of {outpoint} pays addresses that are not W1\'s '
                       f'(w1watch): {foreign or "no output"}')
    return True, ''


def judge_breach_notification(notes: list, since_ms: int):
    """S12's named check `s12.notif.breach`: notes — the package's notifications (android.notifications); since_ms — the
    device clock read before `run -f`. One id 3 with the inventory's text, posted at or after since_ms."""
    want = norm(BREACH_TEXT)
    got = [n for n in notes if n['id'] == BREACH_ID and n['text'] == want and (n['when'] or 0) >= since_ms]
    if len(got) == 1:
        return True, ''
    return False, (f'expected one notification id {BREACH_ID} «{BREACH_TEXT}» posted at or after {since_ms}; got '
                   f'{len(got)}; the package\'s notifications: {[(n["id"], n["text"], n["when"]) for n in notes]}')


def judge_held_opening(read: dict):
    """S11's named check `s11.mempool.empty`, one read: read = {'cancel_tapped': bool, 'cancelled_seen': bool,
    'spent': [W1 outpoints of the snapshot no longer unspent], 'funding_seen': where the held opening's funding txid
    is ('mempool', 'chain' or None)}"""
    bad = []
    if read['funding_seen']:
        bad.append(f'the held opening\'s funding is in the {read["funding_seen"]}')
    if read['spent']:
        bad.append(f'{len(read["spent"])} of W1\'s outpoints spent: {read["spent"][:4]}')
    if not read['cancel_tapped']:
        bad.append('no «Cancel opening» to tap while the funding was not out')
    elif not read['cancelled_seen']:
        bad.append('no «Opening cancelled» after «Cancel opening»')
    return (not bad), '; '.join(bad)


def choose_ci(f6: list, funding_unspent) -> dict:
    """S12's channel for this run: the first Ci (by its number) whose funding output bitcoind still holds unspent —
    a breached channel is never used twice; none left is a harness error of the caller"""
    for e in sorted(f6, key=lambda e: e['i']):
        if funding_unspent(e['channel_point']):
            return e
    return None


# --- electrumx (the server the app's job asks), stdlib socket ---
def scripthash(script_hex: str) -> str:
    return hashlib.sha256(bytes.fromhex(script_hex)).digest()[::-1].hex()


def electrum_call(method: str, params: list, host='127.0.0.1', port=51001, timeout=10):
    with socket.create_connection((host, port), timeout=timeout) as s:
        f = s.makefile('rwb')
        for n, (m, p) in enumerate((('server.version', ['emutest', '1.4']), (method, params)), 1):
            f.write((json.dumps({'jsonrpc': '2.0', 'id': n, 'method': m, 'params': p}) + '\n').encode())
        f.flush()
        replies = {}
        t0 = time.time()
        while 2 not in replies and time.time() - t0 < timeout:
            line = f.readline()
            if not line:
                break
            r = json.loads(line)
            if 'id' in r:
                replies[r['id']] = r
        if 2 not in replies:
            raise OSError(f'electrumx: no answer to {method}')
        if replies[2].get('error'):
            raise OSError(f'electrumx {method}: {replies[2]["error"]}')
        return replies[2]['result']
