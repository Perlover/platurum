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
from decimal import Decimal

from .android import norm
from .device import HarnessError
from .stand import RpcError, rpc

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


def choose_ci(f6: list, funding_unspent, alive=None) -> dict:
    """S12's (S22's, S23's) channel for this run: the first Ci (by its number) whose funding output bitcoind still holds
    unspent — a breached or closed channel is never used twice; `alive` (S23): and whose daemon still answers (a stopped
    Ci whose closing never came is not used again); none left is a harness error of the caller"""
    for e in sorted(f6, key=lambda e: e['i']):
        if funding_unspent(e['channel_point']) and (alive is None or alive(e)):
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


# --- the opening gate (BR-538, S11 + S13–S16): bitcoind and B as the oracles (brief item 3), moved here from s11.py ---
def mine(n, rpc=rpc):
    rpc('generatetoaddress', n, rpc('getnewaddress', wallet='miner'))


def funding_seen(txid, rpc=rpc):
    """where bitcoind holds `txid`: 'mempool', 'chain' or None"""
    if txid in rpc('getrawmempool'):
        return 'mempool'
    try:
        rpc('getrawtransaction', txid, True)
        return 'chain'
    except RpcError:
        return None


def spent(snapshot, rpc=rpc):
    """the outpoints of `snapshot` ('txid:n') bitcoind no longer holds unspent (the mempool included)"""
    out = []
    for o in snapshot:
        t, n = o.split(':')
        if rpc('gettxout', t, int(n), True) is None:
            out.append(o)
    return out


def b_points(st) -> set:
    return {c['channel_point'] for c in st.b.call('list_channels')}


def b_state(st, point):
    """B's state of the channel at `point` (None: B does not list it)"""
    return next((c.get('state') for c in st.b.call('list_channels') if c['channel_point'] == point), None)


def quiet_mempool(rpc=rpc) -> int:
    """a block for whatever an earlier run left in the mempool (an opening sent late), so that a snapshot of W1's
    outpoints is taken from a settled chain; returns how many transactions the mempool held"""
    n = len(rpc('getrawmempool'))
    if n:
        mine(1, rpc=rpc)
    return n


# the inventory's texts (inventory-2026-12-05 rows open-blocked-until-place, open-gate-backup-failed-cancel,
# open-gate-save-manually, open-gate-held-after-restart; the English interface), each found as a msgid of
# contrib/platurum/locale/platurum.pot at the brief's base — never read from the app at run time
BLOCKED_LINE = 'First choose where to keep it. Until then you cannot connect or open a channel.'
FAILED_TITLE = 'Backup not saved'
NOT_SENT_LINE = 'The opening transaction has not been sent yet: your funds have not moved.'
DECIDE_BUTTONS = ['Retry', 'Save manually', 'Cancel opening']
CANCELLED = 'Opening cancelled. Your funds have not moved.'
ASK_TITLE = 'Did you send the backup?'
ASK_YES, ASK_NO = 'Yes, open the channel', 'No'     # the inventory's «Yes» / «No» (the track's report: the labels' line)
ROW_TITLE = re.compile(r'^The channel with (.+) is waiting for its backup$')


def judge_blocked(read: dict):
    """S13's named check `s13.blocked`. read:
    badge_line      the badge's line in the opening window before any place
    connect, open   `enabled` of the «Connect» / «Open Channel...» buttons then (the connect string and the amount typed)
    connected_line  a «Connected to …» line appeared after both were pressed
    b_new, spent    B's new channels and W1's spent outpoints (bitcoind) after the presses
    opening_log     the app log's «opening channel» lines (QEChannelOpener's debug line): at the start, after the presses,
                    after the opening — none added by the presses, some by the opening (the log is read, not blind)
    after          {connect, open: `enabled` once the place was chosen in the badge's sheet; funding: where B's new
                    channel's funding txid is ('mempool'/'chain'/None); b_new: B's new channels} — None: no place made"""
    bad = []
    if read['badge_line'] != BLOCKED_LINE:
        bad.append(f'the badge says {read["badge_line"]!r}, not «{BLOCKED_LINE}»')
    if read['connect'] != [False]:
        bad.append(f'«Connect» enabled before a place: {read["connect"]}')
    if read['open'] != [False]:
        bad.append(f'«Open Channel...» enabled before a place: {read["open"]}')
    if read['connected_line']:
        bad.append('«Connected to …» after the presses without a place')
    if read['b_new']:
        bad.append(f'B gained {read["b_new"]} without a place')
    if read['spent']:
        bad.append(f'{len(read["spent"])} of W1\'s outpoints spent without a place: {read["spent"][:4]}')
    start, pressed, opened = read['opening_log']
    if pressed != start:
        bad.append(f'«opening channel» logged without a place ({start} → {pressed} lines)')
    if opened <= pressed:
        bad.append(f'no «opening channel» in the app log after the opening either ({opened} lines): the log is blind')
    a = read.get('after')
    if a is None:
        bad.append('the place was never chosen')
    else:
        if a['connect'] != [True]:
            bad.append(f'«Connect» after the place: {a["connect"]}, expected enabled')
        if a['open'] != [True]:
            bad.append(f'«Open Channel...» after the place: {a["open"]}, expected enabled')
        if len(a['b_new']) != 1:
            bad.append(f'B gained {len(a["b_new"])} channels after the place, expected 1')
        elif a['funding'] not in ('mempool', 'chain'):
            bad.append(f'the opening after the place: its funding {a["b_new"][0]} not sent')
    return (not bad), '; '.join(bad)


def judge_failed_window(window: dict) -> list:
    """the window of a held opening whose file failed: window = {'title': shown, 'lines': [...], 'buttons': [...]}"""
    bad = []
    if not window['title']:
        bad.append(f'no «{FAILED_TITLE}»')
    if NOT_SENT_LINE not in window['lines']:
        bad.append(f'no line «{NOT_SENT_LINE}» (lines {window["lines"]})')
    if window['buttons'] != DECIDE_BUTTONS:
        bad.append(f'buttons {window["buttons"]}, expected {DECIDE_BUTTONS}')
    return bad


def judge_failed_cancel(read: dict):
    """S14's named check `s14.funds_not_moved`: read = S11's read (judge_held_opening) after «Cancel opening», plus
    'window' (judge_failed_window), 'ever' — where the held funding was seen while the window was polled (None: never),
    and 'b_state' — B's state of that channel (never OPEN: «not funded»)"""
    bad = judge_failed_window(read['window'])
    if read['ever']:
        bad.append(f'the held funding seen in the {read["ever"]} while the window showed')
    ok, msg = judge_held_opening(read)
    if not ok:
        bad.append(msg)
    if read['b_state'] == 'OPEN':
        bad.append('B lists the held channel OPEN')
    return (not bad), '; '.join(bad)


def judge_save_manually(no: dict, yes):
    """S15's named check `s15.no_keeps_held`. no = {'asked': the question with [ASK_YES, ASK_NO] shown after the
    return from the chooser, 'window': the window after «No» (judge_failed_window), 'spent', 'funding_seen'};
    yes = {'asked', 'funding_seen'} after the second «Save manually» and «Yes» — None when it was not reached"""
    bad = []
    if not no['asked']:
        bad.append(f'no «{ASK_TITLE}» with [{ASK_YES}, {ASK_NO}] after the chooser')
    bad += [f'after «No»: {b}' for b in judge_failed_window(no['window'])]
    if no['funding_seen']:
        bad.append(f'after «No»: the held funding is in the {no["funding_seen"]}')
    if no['spent']:
        bad.append(f'after «No»: {len(no["spent"])} of W1\'s outpoints spent: {no["spent"][:4]}')
    if yes is None:
        bad.append('«Yes» was never reached')
    else:
        if not yes['asked']:
            bad.append(f'the second time: no «{ASK_TITLE}» with [{ASK_YES}, {ASK_NO}]')
        if yes['funding_seen'] not in ('mempool', 'chain'):
            bad.append('after «Yes»: the funding not sent')
    return (not bad), '; '.join(bad)


def judge_held_row(read: dict):
    """S16's named check `s16.row_after_restart`: read = {'title': the state row's title (None: no row), 'buttons',
    'cancel_tapped', 'row_gone': the row gone after «Cancel opening», 'spent', 'funding_seen'}. The tab's dot is a
    diagnostic (the place's own failure raises it as well), and a failed end of the gate is the detector `error`'s: an
    ERROR of any process of the scenario (BR-454 notes (2), (3))"""
    bad = []
    if read['title'] is None or not ROW_TITLE.match(read['title']):
        bad.append(f'no row «The channel with … is waiting for its backup» on the Channels tab (title {read["title"]!r})')
    elif 'Cancel opening' not in read['buttons']:
        bad.append(f'the row has no «Cancel opening» ({read["buttons"]})')
    if not read['cancel_tapped']:
        bad.append('«Cancel opening» never tapped')
    elif not read['row_gone']:
        bad.append('the row still there after «Cancel opening»')
    if read['funding_seen']:
        bad.append(f'the held opening\'s funding is in the {read["funding_seen"]}')
    if read['spent']:
        bad.append(f'{len(read["spent"])} of W1\'s outpoints spent: {read["spent"][:4]}')
    return (not bad), '; '.join(bad)


# --- the channel's state in the place file, and a channel another node opens (BR-553, S17–S20) ---
# the inventory's texts (rows incoming-allowed-after-connect, incoming-unprotected, place-persist-after-reboot; the English
# interface), each found as a msgid of contrib/platurum/locale/platurum.pot at the brief's base; “w1” is the stand's wallet
INCOMING_ID = 1                             # qeapp.py IncomingChannelNotifier: the notification of such a channel
INCOMING_SAVED = 'Another node opened a channel to your wallet “w1”. The channel backup is updated.'
INCOMING_UNSAVED = 'Another node opened a channel to your wallet “w1”. Its backup is not saved yet: open the wallet.'
UNPROTECTED_TITLE = re.compile(r'^The channel from (.+) is not protected yet$')
NO_ACCESS_TITLE = 'No access to the backup place'
WRITTEN_TITLE = 'Channel backup written'


def judge_state(before: int, b_ctn: int, record):
    """S17's named checks: the state record of the stand's channel in the place file after a payment. before — B's ctn of
    the app's commitment (its `remote_ctn`) ahead of the payment; b_ctn — the same once B settled after it; record —
    (ctn, kind) of the file by the pinned decoder, None: no record"""
    if b_ctn <= before:
        return False, f'B\'s ctn did not grow over the payment ({before} → {b_ctn})'
    if record == (b_ctn, 'clean'):
        return True, ''
    return False, f'expected the state of ctn {b_ctn} (B\'s), clean, in the place file; it holds {record} ({before} before)'


def judge_after_reboot(read: dict):
    """S18's named check `s18.after_reboot`: read = {'uri', 'grants': Android's grants read after the reboot, before any start
    of the app, 'rewritten': the file's bytes changed after the payment, 'state': judge_state's answer, 'title': the
    backup's row on the Channels tab (None: no row)}"""
    bad = []
    flags = read['grants'].get(read['uri'])
    if flags is None or flags & 3 != 3:
        bad.append(f'after the reboot Android holds no persisted read+write grant of {read["uri"]} (flags {flags})')
    if not read['rewritten']:
        bad.append('the place file was not rewritten after the payment')
    ok, msg = read['state']
    if not ok:
        bad.append(msg)
    if read['title'] == NO_ACCESS_TITLE:
        bad.append(f'the Channels tab says «{NO_ACCESS_TITLE}»')
    return (not bad), '; '.join(bad)


def judge_incoming_notification(notes: list, since_ms: int, text: str) -> list:
    """one notification id 1 with `text` (and no other text), posted at or after since_ms"""
    got = [n['text'] for n in notes if n['id'] == INCOMING_ID and (n['when'] or 0) >= since_ms]
    return [] if got == [norm(text)] else [f'expected the notification id {INCOMING_ID} «{text}», got {got}']


def judge_incoming(read: dict):
    """S19's named check `s19.incoming`: read = {'error': B's own answer to its open_channel (None: opened), 'notes',
    'since', 'in_file': the new channel's id in the place file — both before the app is opened again; 'b_new': [(point,
    B's state)] of B's new channels after it}"""
    bad = []
    if read['error']:
        bad.append(f'the app refused the channel: {read["error"]}')
    bad += judge_incoming_notification(read['notes'], read['since'], INCOMING_SAVED)
    if not read['in_file']:
        bad.append('the new channel is not in the place file')
    if [s for _p, s in read['b_new']] != ['OPEN']:
        bad.append(f'expected one new channel of B, OPEN; got {read["b_new"]}')
    return (not bad), '; '.join(bad)


def judge_unprotected(read: dict):
    """S20's named check `s20.honest`: read = {'error', 'notes', 'since', 'in_file': the new channel's id in the file that was
    moved out, 'title', 'buttons': the backup's row on the Channels tab once the app is opened}"""
    bad = []
    if read['error']:
        bad.append(f'the app refused the channel: {read["error"]}')
    bad += judge_incoming_notification(read['notes'], read['since'], INCOMING_UNSAVED)
    if read['in_file']:
        bad.append('the new channel is in the place file that was moved out (nothing was unsaved)')
    if not UNPROTECTED_TITLE.match(read['title'] or ''):
        bad.append(f'the row says {read["title"]!r}, not «The channel from … is not protected yet»')
    if 'Save manually' not in read['buttons']:
        bad.append(f'no «Save manually» in the row ({read["buttons"]})')
    return (not bad), '; '.join(bad)


def fund_b(st, sat: int, rpc=rpc, timeout=60):
    """coins for a channel B opens: the stand gives B none. The miner pays B's address, a block, B sees them confirmed"""
    def confirmed():
        return Decimal(str(st.b.call('getbalance').get('confirmed') or 0)) * 100_000_000
    if confirmed() >= sat:
        return
    rpc('sendtoaddress', st.b.call('getunusedaddress'), str(Decimal(sat) / 100_000_000), wallet='miner')
    mine(1, rpc=rpc)
    t0 = time.time()
    while confirmed() < sat:
        if time.time() - t0 > timeout:
            raise HarnessError(f'B never saw its {sat} sat')
        time.sleep(1)


# --- the system chooser over the app (S15: «Save manually» → ACTION_SEND) ---
_RESUMED = re.compile(r'(?:topResumedActivity=|ResumedActivity: ?)ActivityRecord\{\S+ u\d+ (\S+?)[ }]')


def resumed_activity(dump: str):
    """`dumpsys activity activities`: the component of the first resumed activity ('pkg/.Class'), or None"""
    m = _RESUMED.search(dump or '')
    return m.group(1) if m else None


# --- Ф7 (track emu-restore, plan v2/v3): the judges of S21–S23 ---
# the inventory's texts (inventory-2026-12-05 row restore-step-first-run; the English interface), each a msgid of
# contrib/platurum/locale/platurum.pot at the brief's base — never read from the app at run time
STEP_TITLE = 'Get your Lightning funds back'
STEP_ROWS = ['Open a backup file', 'Paste a backup string', 'Scan a backup QR code']
STEP_LATER_LINE = 'You can come back to this in Settings → “Channel backup”.'


def judge_step(read: dict):
    """S21's named check `s21.step`. read: {'page': the restore page seen after the wallet loaded (bool), 'title', 'rows':
    the source rows' texts, 'line': the page's texts include STEP_LATER_LINE, 'after_later': the page still in the tree
    after «Later» and a round of the tabs (bool)}"""
    bad = []
    if not read['page']:
        bad.append(f'no «{STEP_TITLE}» page after the restored wallet loaded and a round of the tabs')
    else:
        if read['title'] != STEP_TITLE:
            bad.append(f'the page is titled {read["title"]!r}, not «{STEP_TITLE}»')
        missing = [r for r in STEP_ROWS if r not in (read['rows'] or [])]
        if missing:
            bad.append(f'rows missing: {missing} (rows: {read["rows"]})')
        if not read['line']:
            bad.append(f'no line «{STEP_LATER_LINE}»')
        if read.get('after_later'):
            bad.append('the page is still there after «Later» and a round of the tabs')
    return (not bad), '; '.join(bad)


def judge_second_start(read: dict):
    """S21's named check `s21.later`: at the second start after «Later» the unlock ended on Home, and after a round of the
    tabs no restore page. read: {'outcome': 'home' | 'restore_step', 'title': the page's title if one, 'after_round':
    the page in the tree after the round (bool)}"""
    if read['outcome'] != 'home':
        return False, (f'the second start after «Later» opened the page {read.get("title")!r} over Home (the step must '
                       f'not come back)')
    if read['after_round']:
        return False, 'the restore page came over Home at the second start after «Later» (seen after a round of the tabs)'
    return True, ''


def commitment_to_local(outputs: list, ci_local_sat: int):
    """S23 (plan v3 F2): the to_local output of OUR published commitment — of `outputs` [(n, value sat)], the two anchors
    of 330 sat out, then the output paying Ci its balance (`local_balance` read settled before its stop) out; exactly one
    must be left, else None"""
    rest = [(n, v) for n, v in outputs if v != 330]
    rest = [(n, v) for n, v in rest if v != ci_local_sat]
    return rest[0][0] if len(rest) == 1 else None


def judge_close(read: dict):
    """S23's named check `s23.chain.close`. read:
    spender_txid      the transaction bitcoind holds spending Ci's funding (None: unspent)
    want_txid         the txid of the commitment of Ci's channel in copy B's state record (the pinned decoder)
    record_ctn        that record's ctn; ci_remote_ctn: Ci's remote_ctn read settled before its stop
    sweep             {'outpoint', 'spender' (getrawtransaction verbose or None), 'outputs_ismine': [(address, mine)]}
                      of our commitment's to_local after the CSV and a block — None: no commitment of ours to look at"""
    bad = []
    if read['spender_txid'] is None:
        bad.append('Ci\'s funding is unspent: no closing from the copy')
    elif read['spender_txid'] != read['want_txid']:
        bad.append(f'the funding is spent by {read["spender_txid"]}, not by the commitment of the newest copy '
                   f'{read["want_txid"]} (ctn {read["record_ctn"]})')
    if read['record_ctn'] != read['ci_remote_ctn']:
        bad.append(f'the newest copy\'s record has ctn {read["record_ctn"]}, Ci\'s remote ctn is {read["ci_remote_ctn"]}')
    sw = read.get('sweep')
    if not bad:
        if sw is None:
            bad.append('no to_local of our commitment to look at')
        else:
            ok, msg = judge_penalty(sw['spender'], sw['outputs_ismine'], sw['outpoint'])
            if not ok:
                bad.append('to_local not swept to W1: ' + msg)
    return (not bad), '; '.join(bad)
