"""S28 settings-damaged (BR-704; the behaviour: BR-694): the settings file `config` is cut in half while the app is dead, as a
power cut leaves it. The app comes up all the same and says so; nothing goes to the network - neither from the app nor
from the background check of the channels (job 7615) - until the person has answered the terms of use and the server
question again; then the person is back at the same wallet.

INJECTED, one overlay for the whole run (s28-chain-by-build, its `why`): the chain and the probe's key come as options of
the start, as the release's chain comes from its build. So every file the app keeps by its settings lies in
files/data/regtest here. The damage itself is the harness's write of the first half of the file's own bytes.

Order: W1 with the stand's six open channels (B, C1-C5), job 7615 scheduled, Back tried over Home (it opens «Close
Platurum?», a second one closes it) -> the app SIGKILLed (`am force-stop` would cancel the job: the last step) -> `config` cut
in half -> the job forced -> the app started: the message, Back, taps above and below it -> SIGKILL with the message on the
screen -> the job forced -> the app started: the message again -> Ok, the terms, the server typed by hand -> the list of
wallets -> W1 unlocked: Home, Channels -> SIGKILL -> the job forced (the control) -> `config` cut again and `am force-stop`,
which takes the job away -> the app started: the message, Ok, the terms: the job is back.
Named checks, each with its faults (all of the product):
  s28.message    - at the start with half a `config` the message is on the screen <- s28-reader-throws [py];
  s28.back       - Back does not close it; claimed only when a press of Back was seen to arrive over Home
                   <- s28-back-closes [qml];
  s28.outside    - a tap above it and one below it do not close it <- s28-tap-closes [qml];
  s28.told_again - killed with the message on the screen, the app tells it again <- s28-told-once [py];
  s28.app_quiet  - from each of the two starts, up to the press that answers the server question, the app opens no connection
                   and asks nobody by name <- s28-app-connects [qml], s28-rates-asked [py];
  s28.job_quiet  - neither does the job, forced over the cut file and once more over the reset settings
                   <- s28-job-connects [py];
  s28.job_kept   - the reset does not cancel the job: scheduled at both messages and between them <- s28-job-cancelled [py];
  s28.job_back   - taken away by `am force-stop`, the job is `waiting` again once the terms are accepted, in the same session
                   (BR-712) <- s28-job-not-back [py];
  s28.copy       - the job leaves the cut file alone; from the first start on config.damaged.1 is the only copy and holds
                   the cut bytes, after the kill and after the answer too <- s28-copy-emptied [py];
  s28.list       - after the answer the list of wallets with W1 alone, no wizard over it <- s28-wizard-over-wallet [qml];
  s28.balance    - Home's on-chain and Lightning amounts are the stand's <- s28-balance-zero [py];
  s28.channels   - the six rows of the Channels tab are those of before the damage <- s28-channels-closed [py].
"No connection" is read three ways: what the core logs when it opens one (the app's log; `:channelwatch`'s lines in logcat),
the device's table of TCP sockets by the app's uid (read in a loop on the device), and a listener in the place of the
chain's default server, 127.0.0.1:51002 and :51001 (`adb reverse`), which a core without a chosen server goes to. Each of
the three must SEE the app connect, and the job, after the answer in the same run; one that saw nothing is blind and the
check is red (`missing`), never green. A request BY NAME (the exchange rates) opens no socket here - the container has no
network, it dies at the name - so the line the core logs before it is read (NAMES): none before the answer, and after it the
app's own one is demanded, as the control. The job asks for no rates: for it that line has no control.
One red of «no connection» or of s28.copy proves the defect: `smoke` does not try again (NO_RETRY).
Expected values: bitcoind's UTXO sum of W1; the peers' own sides of the six channels; the bytes the harness wrote.
After a red the run goes on while it can; what was not reached is `missing`; what was judged before a harness error stays in
the verdict. The scenario ends as it began: the overlay reverted, the settings whole, the app at Home.
Diagnostics, proven by no fault: the bytes and sha256 of the file before and after the cut, the reminder of the job, the
job's state after each stage, the check of the channels working again, the product's one ERROR line, the seconds. Parts of a
named check no fault reddens: the second Back, the tap below, the job leaving the cut file alone, the copy being the only one.
"""
import hashlib
import json
import os
import re
import socket
import sqlite3
import subprocess
import threading
import time

from emutest import away, br31, detectors, places, restore, safety, update
from emutest.device import ADB, DATA_DIR, END_MARK, PKG, TESTKIT_DIR, HarnessError, find, items, subtree
from emutest.runner import WALLET, Check, DialogGone

ID = 'S28'
TITLE = 'settings-damaged'
BOOTS = True                     # the scenario starts the app itself (a fault is overlaid before it)
FAULTS = {'s28-reader-throws': 's28.message', 's28-back-closes': 's28.back', 's28-tap-closes': 's28.outside',
          's28-told-once': 's28.told_again', 's28-app-connects': 's28.app_quiet', 's28-rates-asked': 's28.app_quiet',
          's28-job-connects': 's28.job_quiet', 's28-job-cancelled': 's28.job_kept', 's28-job-not-back': 's28.job_back',
          's28-copy-emptied': 's28.copy', 's28-wizard-over-wallet': 's28.list', 's28-balance-zero': 's28.balance',
          's28-channels-closed': 's28.channels'}
STIMULI = ('s28-chain-by-build',)
NAMED = tuple(dict.fromkeys(FAULTS.values()))
NO_RETRY = ('s28.app_quiet', 's28.job_quiet', 's28.copy')      # one red proves the defect (runner.smoke)

NET_DIR = f'{DATA_DIR}/regtest'
CONFIG = f'{NET_DIR}/config'
COPY = f'{CONFIG}.damaged.1'
STORE = f'{NET_DIR}/channel_watch.sqlite'
SERVER = '10.0.2.2:51001:t'                      # the stand's electrumx, as the device reaches it
STAND_SERVER = '10.0.2.2:51001'
MESSAGE = 'The settings file was damaged'        # the start of the message, from BR-694
REMINDER_ID = 10                                 # ChannelWatchJobService.REMINDER_NOTIFICATION_ID
DEFAULT_PORTS = (51002, 51001)                   # electrum/chains/regtest/servers.json: 127.0.0.1, s and t
CHANNELS = 6                                     # the stand: B's and C1-C5's
SCREEN_S = 90
QUIET_JOB_S = 60                                 # a run without a network ends in about 5 s
JOB_S = 300                                      # the job's own bound (240 s) and the process's start
JOB_BACK_S = 15                                  # from the accepted terms to the job's `waiting`
MIN_READS_PER_S = 1.0                            # of the table of sockets, below it a window was not read
# what the core logs when it opens a connection
NET = re.compile(r'starting network|as new interface|switching to \S+:\d+:[st]|\| interface\.|\| lnpeer\.')
# what the core logs right before it asks a named host for the exchange rates (exchange_rate.py)
NAMES = re.compile(r'\| (?:getting fx quotes|requesting fx history) for ')
# the product's own ERROR line of the damage: expected once a run, counted (s28.error_line)
SET_ASIDE = r'the config file is damaged: kept as \S+/config\.damaged\.1, starting with the default settings\. .*$'
_LAST_LINE = re.compile(r'^(?:\w+\.)*\w*(?:Error|Exception|Damaged)\b: ')


class Stop(Exception):
    """a red after which nothing more can be read"""


def sha(data) -> str:
    return 'none' if data is None else hashlib.sha256(data).hexdigest()


# --- "no connection": the readers -----------------------------------------------------------------------------------------
def remote(hexaddr: str):
    """an address of /proc/net/tcp{,6} (its words in host byte order): (text, port)"""
    a, p = hexaddr.split(':')
    if len(a) == 32 and a.upper().startswith('0000000000000000FFFF0000'):
        a = a[24:]
    if len(a) == 8:
        a = '.'.join(str(b) for b in reversed(bytes.fromhex(a)))
    return a, int(p, 16)


def socket_reads(lines, uid: str):
    """(how many times the table was read, {remote address: reads that saw it}) of the loop's output: a line `T` begins each
    read; a listening socket and one without a remote port are no connections"""
    reads, seen = 0, {}
    for line in lines:
        w = line.split()
        if w == ['T']:
            reads += 1
        elif len(w) >= 10 and w[7] == uid and w[3] != '0A':
            addr, port = remote(w[2])
            if port:
                seen[f'{addr}:{port}'] = seen.get(f'{addr}:{port}', 0) + 1
    return reads, seen


def lines_between(body: bytes, a: int, b: int) -> list:
    """the lines of a growing file that were finished between its sizes `a` and `b`: one under way at `a` counts whole, one
    under way at `b` is the next window's"""
    start = body.rfind(b'\n', 0, a) + 1
    end = body.rfind(b'\n', 0, b) + 1
    return body[start:end].decode(errors='replace').replace('\r', '').split('\n')[:-1] if end > start else []


def said(lines) -> dict:
    """what a log says of connections: how many lines were read, those of a connection, those of a request by name"""
    lines = [l for l in lines if l.strip()]
    return {'log_lines': len(lines), 'net_lines': [l[:200] for l in lines if NET.search(l)][:4],
            'name_lines': [l[:200] for l in lines if NAMES.search(l)][:4]}


def unread(read: dict) -> str:
    """why a window cannot be called quiet: a reader that did not read; '' when both did"""
    if read['log_lines'] and read['socket_reads'] and read['socket_reads'] >= MIN_READS_PER_S * read['window_s']:
        return ''
    return (f'not read ({read["log_lines"]} log lines, {read["socket_reads"]} reads of the sockets in '
            f'{read["window_s"]} s)')


def connections(read: dict) -> list:
    """what the readers saw, in words; []: no connection and no request by name"""
    out = []
    if read['net_lines']:
        out.append(f'log {read["net_lines"][:2]}')
    if read['name_lines']:
        out.append(f'by name {read["name_lines"][:2]}')
    if read['remotes']:
        out.append(f'sockets {read["remotes"]}')
    if read['default_server']:
        out.append(f'{read["default_server"]} connection(s) to the default server')
    return out


def blind(read: dict, by_name=False) -> list:
    """the readers that saw no connection in a reading where there was one (the control after the answer); `by_name`: a
    request by name is due in it too"""
    out = []
    if not read['net_lines']:
        out.append('the log')
    if by_name and not read['name_lines']:
        out.append('the log of requests by name')
    if STAND_SERVER not in read['remotes']:
        out.append('the table of sockets')
    if not read['default_server']:
        out.append('the listener at the default server')
    return out


class Sockets:
    """the device's TCP sockets of the app's uid, read in a loop on the device for the whole run"""

    def __init__(self, ctx):
        self.uid = ctx.dev.runas('id -u').decode().strip()
        if not self.uid.isdigit():
            raise HarnessError(f'S28: the uid of the app: {self.uid!r}')
        self.path = os.path.join(ctx.raw, f's28-sockets-{time.time_ns()}.txt')
        self.out = open(self.path, 'wb')
        loop = f'while :; do echo T; grep -hE " {self.uid} +[0-9]+ [0-9]+ " /proc/net/tcp /proc/net/tcp6; sleep 0.25; done'
        self.proc = subprocess.Popen([ADB, 'shell', loop], stdout=self.out, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL)

    def mark(self) -> int:
        return os.path.getsize(self.path)

    def between(self, a: int, b: int):
        with open(self.path, 'rb') as f:
            return socket_reads(lines_between(f.read(b), a, b), self.uid)

    def stop(self):
        self.proc.kill()
        self.proc.wait()
        self.out.close()


class DefaultServer:
    """stands in the place of the chain's default server: the device's 127.0.0.1:51002 and :51001 lead here; whoever
    connects is counted and hung up on"""

    def __init__(self, ctx):
        self.ctx, self.hits = ctx, 0
        self.sock = socket.create_server(('127.0.0.1', 0))
        threading.Thread(target=self._loop, daemon=True).start()
        for p in DEFAULT_PORTS:
            ctx.dev.adb('reverse', f'tcp:{p}', f'tcp:{self.sock.getsockname()[1]}')

    def _loop(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            self.hits += 1
            c.close()

    def stop(self):
        self.ctx.dev.adb('reverse', '--remove-all', check=False)
        self.sock.close()


# --- the device -------------------------------------------------------------------------------------------------------------
def config_files(ctx) -> dict:
    """{name: sha256} of the settings file and its copies"""
    out = ctx.dev.runas(f'for f in {NET_DIR}/config {NET_DIR}/config.damaged.*; do [ -f $f ] && sha256sum $f; done; '
                        f'echo {END_MARK}', check=False).decode(errors='replace').replace('\r', '').strip().split('\n')
    if out[-1] != END_MARK:
        raise HarnessError(f'S28: the settings files could not be listed: {out[-1:]}')
    return {os.path.basename(p[1]): p[0] for p in (line.split() for line in out[:-1]) if len(p) == 2}


def job_state(ctx) -> str:
    return safety.job_state(ctx.dev.shell(f'cmd jobscheduler get-job-state {PKG} {safety.JOB_ID}', check=False))


def store_channels(ctx) -> int:
    """the channels the app's store watches, from a copy taken while no journal exists (as S12)"""
    local = os.path.join(ctx.raw, 's28-store.sqlite')
    if ctx.dev.exists(STORE + '-journal'):
        return 0
    data = ctx.dev.get(STORE)
    if not data or ctx.dev.exists(STORE + '-journal'):
        return 0
    with open(local, 'wb') as f:
        f.write(data)
    try:
        con = sqlite3.connect(f'file:{local}?mode=ro&immutable=1', uri=True)
        try:
            return con.execute('SELECT count(DISTINCT funding_outpoint) FROM channels').fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error:
        return 0


def kill(ctx):
    """SIGKILL of every process of the package through run-as, their pids registered as the harness's; none comes back"""
    alive = ctx.dev.pids()
    ctx.dev.stopped_pids.update(alive)
    if alive:
        ctx.dev.runas('kill -9 ' + ' '.join(str(p) for p in alive), check=False)
    time.sleep(2)
    left = ctx.dev.pids()
    if left:
        raise HarnessError(f'S28: processes of the app 2 s after its SIGKILL: {left}')


# --- the screen: the raw tree (the terms of use hold words the seed guard of ctx.tree() would count) -------------------------
def raw(ctx) -> list:
    return items(ctx.probe.tree())


def until(ctx, pred, timeout, step=0.7):
    t0 = time.time()
    while True:
        v = pred(raw(ctx))
        if v or time.time() - t0 > timeout:
            return v
        time.sleep(step)


def message(its):
    """(the index of the popup, the text) of the message about the damaged settings, or None when it is not on screen"""
    for i, it in enumerate(its):
        if (it.get('text') or '').startswith(MESSAGE) and it.get('opacity', 1) > 0.5:
            depth = it['depth']
            for j in range(i - 1, -1, -1):
                if its[j]['depth'] < depth:
                    depth = its[j]['depth']
                    if 'QQuickPopupItem' in its[j].get('class', ''):
                        return j, it['text']
    return None


def wallet_rows(its) -> list:
    """the rows of the list of wallets: the texts of each"""
    out = []
    for i in find(its, cls='M3ListItem'):
        t = [x['text'] for x in [its[i]] + subtree(its, i) if x.get('text')]
        if 'Not loaded' in t or 'Active' in t:
            out.append(sorted(set(t)))
    return out


def screen(its) -> str:
    """what is on the screen, in words"""
    return f'wizard page {restore.wizard_page(its)}, popups {away.open_popups(its)}, wallets {wallet_rows(its)}'


def python_end(ctx, off):
    """the last line of a Python traceback in the logcat since `off`, or None"""
    end, open_ = None, False
    for p in map(safety.parse_line, ctx.dev.logcat_since(off)):
        if p and p[1] == 'python':
            open_ = open_ or 'Traceback (most recent call last)' in p[2]
            if open_ and _LAST_LINE.match(p[2].strip()):
                end = p[2].strip()
    return end


def start(ctx):
    """the app started as a person does (no force-stop: it would cancel the job), up to its first screen: ('message', its
    text) | ('screen', another screen that stays 5 s) | ('ended', why the app is gone) | ('nothing', …) at the bound"""
    off, t0, other = ctx.dev.logcat_offset(), time.time(), None
    try:
        ctx.app_pid = ctx.dev.start(timeout=20)
    except HarnessError:
        ctx.app_pid = None
    while time.time() - t0 < SCREEN_S:
        try:
            its = items(ctx.probe.call('tree', timeout=5))
        except HarnessError:                       # no answer yet, or never
            its = []
        m = message(its)
        if m:
            return 'message', m[1]
        if restore.wizard_page(its) or wallet_rows(its) or away.open_popups(its):
            other = other or time.time()
            if time.time() - other > 5:
                return 'screen', screen(its)
        elif time.time() - t0 > 15 and not its:
            end = python_end(ctx, off)
            if end or not ctx.dev.pid():
                last = dead(ctx, off)
                return 'ended', (f'its Python ended with «{end}»' if end else 'the process is gone') + last
        time.sleep(0.7)
    return 'nothing', f'no screen the harness knows in {SCREEN_S} s (process {ctx.dev.pid()})'


def dead(ctx, off) -> str:
    """the app started at `off` has ended by itself. How its process went down - its «has died», the fatal signal a Python that
    ends in a half-built app leaves behind (measured: «pthread_mutex_lock called on a destroyed mutex») - is told in the
    red check of that start, once: only these lines, of these pids, are kept from the detectors; everything else in the
    logcat is judged as ever"""
    ctx.judge_logcat(until=off)
    end = ctx.dev.logcat_offset()
    lines = ctx.dev.logcat_since(off, end)
    own = {int(p) for p in re.findall(rf'Start proc (\d+):{re.escape(PKG)}/', '\n'.join(lines))}
    ctx.dev.stopped_pids.update(own | set(ctx.dev.pids()))
    fatal = [l for l in lines if (m := re.search(r'Fatal signal \d+ .* pid (\d+) \(', l)) and int(m.group(1)) in own]
    ctx.logcat_hits += detectors.scan_logcat([l for l in lines if l not in fatal], ctx.allowlist(),
                                             stopped_pids=ctx.dev.stopped_pids)
    ctx.logcat_mark = end
    return ''.join(f', then «{re.sub(r"^.*?(Fatal signal)", r"\1", l)[:60]}»' for l in fatal)


def back_arrives(ctx) -> str:
    """the control of s28.back: over Home a press of Back opens «Close Platurum?» and a second one closes it (main.qml,
    onClosing); '' when both were seen, else what was not. Whatever is left open is the caller's to answer (away.back_home)"""
    def is_open(its):
        return away.CLOSE_APP in away.open_popups(its)
    ctx.dev.keyevent('4')
    if not ctx.wait_for(lambda its: is_open(its) or None, 8, step=0.5):
        return f'over Home a press of Back opened no «{away.CLOSE_APP}»'
    ctx.dev.keyevent('4')
    if not ctx.wait_for(lambda its: not is_open(its) or None, 8, step=0.5):
        return f'a second press of Back did not close «{away.CLOSE_APP}»'
    return ''


def buttons(its, label) -> list:
    return [i for i in find(its, text=label) if its[i].get('class', '').startswith('M3Button') and its[i].get('enabled', True)]


def home_part(ctx, name) -> list:
    its = ctx.tree()
    idx = find(its, name=name)
    return update.norm(x.get('text') for x in subtree(its, idx[0])) if idx else []


def read_home(ctx, want: dict, bound=60) -> dict:
    """the amounts of Home's two parts, once they are `want` or at the bound"""
    def amount(texts):
        return next((t for t in texts if re.fullmatch(r'\d[\d ]*', t)), None)
    places.nav(ctx, 'Wallet')
    t0 = time.time()
    while True:
        got = {'onchain': amount(home_part(ctx, 'homePartOnchain')), 'lightning': amount(home_part(ctx, 'homePartLightning'))}
        if got == want or time.time() - t0 > bound:
            return got
        time.sleep(1.5)


def read_channels(ctx) -> list:
    """the rows of the Channels tab, scrolled through (the list makes only the rows near the window): the last read of each
    channel, by its short id"""
    places.nav(ctx, 'Channels')
    rows, n = {}, 0
    for n in range(6):
        for r in update.channel_rows(ctx.tree()):
            rows[next((t for t in r if re.fullmatch(r'\d+x\d+x\d+', t)), r[0] if r else '')] = ' | '.join(r)
        if len(rows) >= CHANNELS and n:
            break
        ctx.dev.shell('input swipe 540 1700 540 900 500')
        time.sleep(1.2)
    for _ in range(n):
        ctx.dev.shell('input swipe 540 900 540 1700 300')
        time.sleep(0.5)
    return sorted(rows.values())


def wait_channels(ctx, good, bound=90) -> list:
    t0 = time.time()
    while True:
        rows = read_channels(ctx)
        if good(rows) or time.time() - t0 > bound:
            return rows
        time.sleep(3)


# --- the run ----------------------------------------------------------------------------------------------------------------
class Run:
    def __init__(self, ctx):
        self.ctx = ctx
        self.reds, self.greens, self.notes = {}, {}, []       # {check: (kind, [messages])}, {check: message}, diagnostics
        self.why = 'the run stopped before it'
        self.evidence = {}
        self.sockets = self.server = None
        self.no_back = 'not tried'                             # back_arrives' answer over Home
        self.states, self.quiet, self.seconds = {}, {}, {}

    # --- the outcomes ---
    def red(self, cid, msg, kind='assert'):
        """one more reason of a red check (its first one's kind stays)"""
        self.reds.setdefault(cid, (kind, []))[1].append(msg)
        if cid not in self.evidence:
            self.evidence[cid] = self.ctx.save_evidence(cid.replace('.', '-'))

    def stop(self, cid, msg, kind='assert'):
        self.red(cid, msg, kind)
        self.why = f'not reached: {cid} is red'
        raise Stop()

    def note(self, cid, msg, ok=True):
        self.notes.append(Check(cid, ok, msg, diagnostic=True))

    def checks(self) -> list:
        out = []
        for cid in NAMED:
            if cid in self.reds:
                kind, msgs = self.reds[cid]
                c = Check(cid, False, '; '.join(msgs), kind=kind)
            elif cid in self.greens:
                c = Check(cid, True, self.greens[cid])
            else:
                c = Check(cid, False, self.why, kind='missing')
            c.evidence = self.evidence.get(cid)
            out.append(c)
        return out + self.notes

    # --- the readers of a connection ---
    def mark(self) -> dict:
        """where every reader is now: a window lies between two of them. The app's logs by their sizes: read later, up to
        here only"""
        log = self.ctx.dev.app_log_sizes()
        return {'log': log, 'sockets': self.sockets.mark(), 'hits': self.server.hits, 'at': time.time()}

    def log_between(self, a: dict, b: dict) -> list:
        out = []
        for name, size in sorted(b.items()):
            if size != a.get(name):
                out += lines_between(self.ctx.dev.get(name) or b'', a.get(name, 0), size)
        return out

    def read_between(self, mark, end, lines) -> dict:
        reads, remotes = self.sockets.between(mark['sockets'], end['sockets'])
        return {**said(lines), 'socket_reads': reads, 'remotes': remotes, 'default_server': end['hits'] - mark['hits'],
                'window_s': round(end['at'] - mark['at'], 1)}

    def app_read(self, mark, end=None) -> dict:
        end = end or self.mark()
        return self.read_between(mark, end, self.log_between(mark['log'], end['log']))

    def judge_quiet(self, cid, stage, read):
        self.quiet[stage] = read
        why = unread(read)
        if why:
            self.red(cid, f'{stage}: {why}', kind='missing')
        seen = connections(read)
        if seen:
            self.red(cid, f'{stage}: a connection before the person answered: {"; ".join(seen)}')

    def judge_control(self, cid, stage, read, by_name=False):
        """«no connection» is claimed only when each reader has seen one in this run"""
        self.quiet[stage] = read
        dark = blind(read, by_name)
        if dark:
            self.red(cid, f'not claimed: {" and ".join(dark)} saw no connection {stage} either', kind='missing')
        elif cid not in self.reds:
            before = [f'{s}: {r["log_lines"]} log lines, {r["socket_reads"]} reads of the sockets, none'
                      for s, r in self.quiet.items() if (s.startswith('job') == stage.startswith('job')) and s != stage]
            self.greens[cid] = f'{"; ".join(before)}; {stage} the same readers saw {"; ".join(connections(read))}'

    def kept(self, stage) -> bool:
        """is the job there? The app may not cancel it: a reset is no answer of the person (BR-694)"""
        self.states[stage] = job_state(self.ctx)
        if self.states[stage] == 'unknown':
            self.red('s28.job_kept', f'{stage}: job {safety.JOB_ID} is not scheduled any more: nobody watches the channels '
                                     f'while the app is closed')
        return self.states[stage] != 'unknown'

    def job(self, stage, bound, quiet) -> dict:
        """one forced run of the scheduled job 7615 with the app dead; a quiet one ends at the first connection seen"""
        ctx = self.ctx
        off, mark = ctx.dev.logcat_offset(), self.mark()
        ctx.dev.shell(f'cmd jobscheduler run -f {PKG} {safety.JOB_ID}', check=False)
        t0, end, read, py = time.time(), None, {}, []
        while time.time() - t0 < bound and not end:
            time.sleep(1)
            lines = ctx.dev.logcat_since(off)
            h = safety.job_host(lines)
            parsed = [p for p in map(safety.parse_line, lines) if p]
            end = next((p[2] for p in parsed if 'ChannelWatchJob' in p[1]
                        and ('the job is done' in p[2] or 'the job got stopped' in p[2])), None)
            py = [p[2] for p in parsed if p[0] == h['watch_pid'] and p[1] == 'channelwatch']
            read = self.read_between(mark, {'sockets': self.sockets.mark(), 'hits': self.server.hits, 'at': time.time()}, py)
            if quiet and connections(read):
                break
        read.update(end=end, seconds=round(time.time() - t0),
                    checked=[m for m in py if 'channels checked:' in m],
                    no_check=sum('the server and the proxy are not chosen yet: no check' in m for m in py),
                    reminder=[m for m in py if 'reminder to open the app posted' in m])
        ctx.write_text(f's28-job-{stage[5]}.txt', '\n'.join(py))
        if h['host_pid']:
            ctx.dev.stopped_pids.add(h['host_pid'])
        kill(ctx)
        return read

    def quiet_job(self, stage):
        self.judge_job(stage, self.job(stage, QUIET_JOB_S, quiet=True))

    def judge_job(self, stage, read):
        self.judge_quiet('s28.job_quiet', stage, read)
        if connections(read):
            return
        if not read['end']:
            self.red('s28.job_quiet', f'{stage}: the run did not end in {QUIET_JOB_S} s', kind='timeout')
        elif read['no_check'] != 1:
            self.red('s28.job_quiet', f'{stage}: the run did not end with «not chosen yet: no check» (end {read["end"]!r}, '
                                      f'that line {read["no_check"]} times)')

    def files(self, stage, want: dict):
        """the settings file and its copies: {name: bytes the harness wrote} of `want`, every copy named there"""
        got = config_files(self.ctx)
        bad = [f'{n} is {got.get(n, "none")[:16]}, the cut bytes are {sha(b)[:16]}' for n, b in want.items()
               if got.get(n) != sha(b)]
        extra = sorted(n for n in got if n not in want and '.damaged.' in n)
        if bad or extra:
            self.red('s28.copy', f'{stage}: {"; ".join(bad)}{f" copies beyond it {extra}" if extra else ""}')

    # --- the steps (the letters and the numbers in the names: the evidence's redaction takes three BIP39 words in a row, as
    # «damage», «job», «start» are, for a seed) ---
    def a_ready(self):
        """the app with W1 and its open channels, then dead; the values of before against the stand's"""
        ctx, st = self.ctx, self.ctx.stand
        overlaid = list(STIMULI) + list((ctx.options or {}).get('overlaid') or [])
        ctx.dev.stop_all()
        self.whole_settings()
        ctx.overlay(STIMULI[0])
        ctx.boot(py_targets=self.py_targets())
        ctx.check_overlaid(overlaid)
        self.sockets, self.server = Sockets(ctx), DefaultServer(ctx)
        st.b.wait_live(st.f1['w1_node'])
        mine = 0
        for peer in [st.b] + list(st.c.values()):
            c = peer.settled()
            mine += int(c['capacity']) - int(c['local_balance'])
        self.want = {'onchain': br31.format_sat(br31.btc_to_sat(st.w1_confirmed_btc())), 'lightning': br31.format_sat(mine)}
        home = read_home(ctx, self.want)
        self.rows = wait_channels(ctx, lambda rows: len(rows) == CHANNELS and all('Open' in r.split(' | ') for r in rows))
        t0 = time.time()
        while True:
            stored, state = store_channels(ctx), job_state(ctx)
            if (stored == CHANNELS and state != 'unknown') or time.time() - t0 > 60:
                break
            time.sleep(3)
        if home != self.want or len(self.rows) != CHANNELS or not all('Open' in r.split(' | ') for r in self.rows) \
                or stored != CHANNELS or state == 'unknown':
            raise HarnessError(f'S28: before the damage Home {home} (the stand {self.want}), channels {self.rows}, {stored} in '
                               f'the store, job {state}')
        places.nav(ctx, 'Wallet')
        away.back_home(ctx)
        self.no_back = back_arrives(ctx)
        away.back_home(ctx)
        ctx.dev.keyevent('3')
        time.sleep(1)
        away.wait_no_hold(ctx)
        kill(ctx)

    def b_damage(self):
        """the first half of the file's own bytes in its place"""
        ctx = self.ctx
        whole = ctx.dev.get(CONFIG)
        json.loads(whole)
        self.cut = whole[:len(whole) // 2]
        try:
            json.loads(self.cut)
        except ValueError:
            pass
        else:
            raise HarnessError('S28: half of the settings file is still JSON')
        ctx.write_text('s28-config-whole.txt', whole.decode())
        ctx.write_text('s28-config-cut.txt', self.cut.decode(errors='replace'))
        ctx.dev.put(CONFIG, self.cut)
        self.note('s28.config', f'config: {len(whole)} bytes, sha256 {sha(whole)} -> cut to {len(self.cut)} bytes, sha256 '
                                f'{sha(self.cut)}')

    def c_job(self):
        since, stage = away.device_ms(self.ctx), 'job №1 (config damaged)'
        self.states[stage] = job_state(self.ctx)
        if self.states[stage] == 'unknown':          # the app has not run over the damage yet: not its doing
            raise HarnessError(f'S28: job {safety.JOB_ID} is not scheduled ({stage})')
        self.quiet_job(stage)
        self.files('after that job', {'config': self.cut})
        self.reminders = [[n for n in away.shade(self.ctx) if n['id'] == REMINDER_ID and (n['when'] or 0) >= since]]

    def d_start(self):
        ctx, mark = self.ctx, self.mark()
        what, text = start(ctx)
        if what != 'message':
            self.stop('s28.message', f'expected the message «{MESSAGE}…», got: {text}',
                      kind='timeout' if what == 'nothing' else 'assert')
        self.greens['s28.message'] = f'«{text}»'
        self.files('at the first start', {'config.damaged.1': self.cut})
        for n in (1, 2):
            ctx.dev.keyevent('4')
            time.sleep(2)
            its = raw(ctx)
            if not message(its):
                self.stop('s28.back', f'the message is gone after Back number {n}: {screen(its)}')
        self.judge_back()
        for where in ('above', 'below'):
            self.tap_outside(where)
        self.greens['s28.outside'] = 'still there after a tap above it and one below it'
        self.judge_quiet('s28.app_quiet', 'the message on the screen', self.app_read(mark))
        self.kept('the message on the screen')

    def judge_back(self):
        """the message stood two presses of Back: claimed only when a press was seen to arrive in this run"""
        if self.no_back:
            self.red('s28.back', f'not claimed: {self.no_back}', kind='missing')
        else:
            self.greens['s28.back'] = f'still there after two presses of Back; over Home Back opened «{away.CLOSE_APP}» and ' \
                                      f'closed it'

    def tap_outside(self, where):
        """one tap over (or under) the message, proved by the probe to have reached the window outside its rectangle"""
        ctx = self.ctx
        its = raw(ctx)
        x, y, w, h = its[message(its)[0]]['rect']
        height = its[0]['rect'][3]
        before = ctx.probe.call('taps', since=0)['result']['count']
        ctx.dev.tap(*ctx.mapper.physical(x + w / 2, y / 2 if where == 'above' else (y + h + height) / 2))
        time.sleep(2)
        got = ctx.probe.call('taps', since=before)['result']['taps']
        if not [t for t in got if not (x <= t['x'] <= x + w and y <= t['y'] <= y + h)]:
            raise HarnessError(f'S28: the tap {where} the message did not reach the window outside it: {got}')
        its = raw(ctx)
        if not message(its):
            self.stop('s28.outside', f'the message is gone after a tap {where} it: {screen(its)}')

    def e_restart(self):
        ctx = self.ctx
        kill(ctx)
        stage = 'job №2 (config reset)'
        if self.kept(stage):
            self.quiet_job(stage)
        else:
            self.red('s28.job_quiet', f'{stage}: not run, the job is cancelled', kind='missing')
        self.reminders.append([n for n in away.shade(ctx) if n['id'] == REMINDER_ID])
        self.second = self.mark()
        what, text = start(ctx)
        if what != 'message':
            self.stop('s28.told_again', f'killed with the message on the screen; at the next start expected the message again, '
                                        f'got: {text}', kind='timeout' if what == 'nothing' else 'assert')
        self.greens['s28.told_again'] = 'killed with the message on the screen, the next start tells it again'
        self.files('at the second start', {'config.damaged.1': self.cut})
        if self.kept('the message told again') and 's28.job_kept' not in self.reds:
            self.greens['s28.job_kept'] = f'job {safety.JOB_ID}: {self.states}'

    def press(self, label, page=None, cid='s28.list'):
        """a button of the message or of the wizard, then the page it leads to; a way that does not lead there is a red
        `missing` of `cid` (s28.list: the person does not get back to the list). Returns the readers' mark taken right
        before the tap"""
        ctx = self.ctx
        if not until(ctx, lambda its: buttons(its, label), 30):
            self.stop(cid, f'no enabled button «{label}» in 30 s: {screen(raw(ctx))}', kind='missing')
        time.sleep(0.9)                          # Wizard.qml takes no press within 300 ms of a page change
        its = raw(ctx)
        mark = self.mark()
        ctx.tap_item(its[buttons(its, label)[-1]])
        if page and not until(ctx, lambda its: restore.wizard_page(its) == page, 30):
            self.stop(cid, f'no page {page} in 30 s after «{label}»: {screen(raw(ctx))}', kind='missing')
        time.sleep(0.9)
        return mark

    def type_server(self):
        """the address typed into the page's field (emptied first), read back with the keyboard down"""
        ctx, got = self.ctx, None
        for _ in range(3):
            its = raw(ctx)
            i = restore.field(its, 'WCServerConfig')
            if i is None:
                break
            ctx.tap_item(its[i])
            time.sleep(1.2)
            ctx.dev.shell('input keycombination 113 29', check=False)      # CTRL+A
            ctx.dev.keyevent('67')
            ctx.dev.shell('input keyevent 123 ' + ' '.join(['67'] * 30))
            ctx.dev.shell(f'input text {SERVER}')
            time.sleep(1)
            ctx.dev.keyevent('4')                # the keyboard down
            time.sleep(1.5)
            its = raw(ctx)
            i = restore.field(its, 'WCServerConfig')
            got = None if i is None else its[i].get('text')
            if got == SERVER:
                return
        raise HarnessError(f'S28: the address field never held {SERVER} (it holds {got!r}: {screen(raw(ctx))})')

    def f_answer(self):
        """Ok -> the terms -> «Select Server» -> the address -> the list of wallets"""
        ctx = self.ctx
        self.press('Ok', 'WCTermsOfUseRequest')
        self.press('Next', 'WCWelcome')
        its = raw(ctx)
        row = find(its, text='Select Server', cls='M3SwitchRow')
        if not row:
            self.stop('s28.list', f'the server is not asked for: {screen(its)}', kind='missing')
        ctx.tap_item(its[row[0]])
        time.sleep(1)
        self.press('Next', 'WCServerConfig')
        self.type_server()
        self.answered = self.press('Next')
        self.judge_quiet('s28.app_quiet', 'the second start up to the answer', self.app_read(self.second, self.answered))
        # the list lies under the wizard all the time: it counts once no page is over it, and stays so
        if not until(ctx, lambda its: restore.wizard_page(its) != 'WCServerConfig', 30):
            self.stop('s28.list', f'the server question stays 30 s after its answer: {screen(raw(ctx))}', kind='missing')
        t0, bad = time.time(), None
        while time.time() - t0 < 10:
            its = raw(ctx)
            rows = wallet_rows(its)
            good = restore.wizard_page(its) is None and len(rows) == 1 and WALLET in rows[0]
            bad = None if good else screen(its)
            time.sleep(0.8)
        if bad:
            self.stop('s28.list', f'10 s after the answer expected the list with {WALLET} alone, got: {bad}')
        self.greens['s28.list'] = f'the list of wallets: {rows}, no wizard'

    def g_wallet(self):
        ctx, st = self.ctx, self.ctx.stand
        for n in range(2):
            try:
                ctx._unlock(None)
                break
            except DialogGone:
                if n:
                    raise HarnessError('S28: the «Open Wallet» dialog closed twice before the password')
        home = read_home(ctx, self.want)
        if home == self.want:
            self.greens['s28.balance'] = f'{home}, as the stand says'
        else:
            self.red('s28.balance', f'expected {self.want} (the stand), got {home}')
        rows = wait_channels(ctx, lambda rows: rows == self.rows)
        if rows == self.rows:
            self.greens['s28.channels'] = f'the {len(rows)} rows of before: {rows[0]} …'
        else:
            self.red('s28.channels', f'expected the rows of before {self.rows}, got {rows}')
        self.files('after the answer', {'config.damaged.1': self.cut})
        if 's28.copy' not in self.reds:
            self.greens['s28.copy'] = (f'config.damaged.1 holds the {len(self.cut)} cut bytes, sha256 {sha(self.cut)}, '
                                       f'the only copy')
        self.judge_control('s28.app_quiet', 'after the answer', self.app_read(self.answered), by_name=True)
        log = ctx.dev.app_log_since(ctx.log_sizes)
        n = sum(bool(re.search(SET_ASIDE, l)) for l in log)
        self.note('s28.error_line', f'{n} ERROR line(s) «kept as …/config.damaged.1» in the app\'s logs, by design one', n == 1)
        self.states['answered'] = job_state(ctx)
        places.nav(ctx, 'Wallet')
        away.back_home(ctx)
        ctx.dev.keyevent('3')
        time.sleep(1)
        away.wait_no_hold(ctx)
        kill(ctx)

    def h_job(self):
        stage = 'job №3 (answered)'
        if not self.kept(stage):
            self.red('s28.job_quiet', f'{stage}: not claimed, the job is not there to be seen connecting', kind='missing')
            return
        read = self.job(stage, JOB_S, quiet=False)
        self.judge_control('s28.job_quiet', stage, read)
        self.note('s28.job_works_again', f'{read["checked"]} in {read["seconds"]} s',
                  any(f'channels checked: {CHANNELS} channels' in m for m in read['checked']))

    def i_stopped(self):
        """BR-712: the settings damaged AND the job taken away by `am force-stop` («Force stop» of Android's settings): the
        accepted terms bring it back in this very session, not only at the app's next start"""
        ctx, cid = self.ctx, 's28.job_back'
        ctx.dev.stop_all()
        self.whole_settings()
        ctx.dev.put(CONFIG, self.cut)
        gone = job_state(ctx)
        if gone != 'unknown':
            raise HarnessError(f'S28: job {safety.JOB_ID} is {gone!r} after `am force-stop`: nothing to bring back')
        what, text = start(ctx)
        if what != 'message':
            self.stop(cid, f'after `am force-stop` and the damage expected the message, got: {text}', kind='missing')
        pid, before = ctx.app_pid, job_state(ctx)
        self.press('Ok', 'WCTermsOfUseRequest', cid)
        self.press('Next', 'WCWelcome', cid)
        t0 = time.time()
        while True:
            state = job_state(ctx)
            if state == 'waiting' or time.time() - t0 > JOB_BACK_S:
                break
            time.sleep(1)
        self.judge_job_back(before, state, pid == ctx.dev.pid())

    def judge_job_back(self, before, after, same_session):
        if after == 'waiting' and same_session:
            self.greens['s28.job_back'] = (f'job {safety.JOB_ID} after `am force-stop`: unknown, at the message: {before}, the '
                                           f'terms accepted: {after}')
        else:
            self.red('s28.job_back', f'{JOB_BACK_S} s after the terms were accepted expected job {safety.JOB_ID} `waiting` in '
                                     f'the same session, got {after!r} (the same process: {same_session})')

    # --- the way in and out ---
    def py_targets(self) -> list:
        ids = list(STIMULI) + list((self.ctx.options or {}).get('overlaid') or [])
        return [self.ctx.faults[f]['target'] for f in ids if self.ctx.faults[f]['layer'] == 'py']

    def whole_settings(self):
        """the harness's settings and nothing of an earlier run's damage (the app is stopped)"""
        ctx = self.ctx
        ctx.dev.runas(f'rm -f {NET_DIR}/config.damaged.* {DATA_DIR}/channel_watch_reminder {DATA_DIR}/channel_watch_last_open '
                      f'{TESTKIT_DIR}/cmd/*.json')
        ctx.put_config(True, wallet=True)
        ctx.dev.runas(f'chmod 600 {DATA_DIR}/config {CONFIG}')

    def close(self):
        if self.server:
            self.server.stop()
        if self.sockets:
            self.sockets.stop()

    def as_before(self):
        """the overlay reverted, the settings whole, the app at Home: `prove` reads there what is loaded, and starts from it"""
        ctx = self.ctx
        ctx.dev.stop_all()
        ctx.revert(STIMULI[0])
        self.whole_settings()
        ctx.boot(py_targets=self.py_targets())
        if not ctx.check_reverted(list(STIMULI))[0]:
            raise HarnessError('S28: the overlay was not reverted (sha256 of the restored file differs)')


def run(ctx):
    ctx.options['expect_log'] = [SET_ASIDE]
    r = Run(ctx)
    try:
        for step in (r.a_ready, r.b_damage, r.c_job, r.d_start, r.e_restart, r.f_answer, r.g_wallet, r.h_job,
                     r.i_stopped):
            t0 = time.time()
            try:
                step()
            finally:
                r.seconds[step.__name__] = round(time.time() - t0)
    except Stop:
        pass
    except Exception as err:
        err.checks = r.checks()                  # what was judged before it stays in the verdict (runner.run_scenario)
        r.close()
        try:
            r.as_before()                        # the next run of a `prove` starts from it; this error is the one told
        except Exception as e:
            ctx.measure['s28_not_restored'] = f'{type(e).__name__}: {e}'
        raise
    r.close()
    r.as_before()
    when = [[n['when'] for n in x] for x in getattr(r, 'reminders', [])]
    if len(when) == 2:
        r.note('s28.reminder', f'notification {REMINDER_ID} after the first and the second quiet run of the job: {when}',
               len(when[0]) == 1 and when[0] == when[1])
    r.note('s28.job_state', f'{r.states}', 'unknown' not in r.states.values())
    r.note('s28.steps', f'seconds {r.seconds}')
    ctx.measure.setdefault('S28', []).append({'seconds': r.seconds, 'quiet': r.quiet, 'job_states': r.states})
    return r.checks()
