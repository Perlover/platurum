"""S34 share-log (BR-747; the behaviour: BR-733, BR-767, BR-743): «Share log file» and «Share full log file» on a real
Android. The log is collected and its file written by a thread of its own; that thread, and the one that deletes the file of a cancelled
request, call Java - what ends the app there (an abort of the Java VM) no desktop run can see.

Stand Ф0. INJECTED: the app's log directory gets SEED_FILES files of an invented log (`seeded`, names older than any real
one), so that the app reads its full 20 MB and the work lasts long enough for a press to land inside it; removed at the
end. «Write a log file» is switched on in Settings when it is off (the two rows are hidden without it).

For the anonymised log, then for the full one:
  cancel - the row -> the consent -> «Collecting the log...» -> «Cancel»: the window goes; after the work has ended no
           «Share» and no new file in Download;
  share  - the row -> the consent -> the window stays, its button off and saying «Collecting the log...» -> the system
           chooser resumed (`dumpsys activity activities`) -> BACK: the window is closed; one new file in Download, its
           name the log's, with the line of the app's version (Android's versionName), the same bytes on the disk and
           through Android's list of Downloads; the full log's holds the end of the invented log whole.
  then the app that was given it plays a file manager told to «Replace» in the same Download (BR-767): it deletes the file of
           that name and only then copies what it was given. The address is read from Android's list of grants while the
           chooser is open; root reads it (root needs no grant: who holds one is told by that list).
Then «Cancel» pressed the moment the full log's file appears in Download under its hidden name, WRITE_TRIES times at most (a
loop on the device presses; it asks only whether the name is there, and reads no size): the file must go. Whether a press landed there is luck, so that
it did is a diagnostic; what it leaves is not.
Then a slow receiver: a real app picked in the chooser (TARGET), Home, and once Android says that the wallet is off the screen
its own process killed; only then the address is read; then the process that reads the copies out killed too, and the address read once more. (Android ends the picked app
with that second one, if it has the copy open: its rule for any provider, README, «Measured 26.12.2026».) And the wallet
killed over the full log's file: stopped by a loop on the device at the sight of a hidden file with something in it, or of
one in view; killed while it is hidden; started again. (A stop that came too late is tried again; never landed: a harness
error.)
Named checks, each with its fault:
  s34.collecting - the window stays while the work lasts, its button off, «Collecting the log...» on it, both logs
                   <- s34-button-on, s34-full-button-on [qml];
  s34.shared     - the chooser, the window closed on return, the file, both logs (no fault of its own);
  s34.cancelled  - no «Share», no file after a cancel, both logs <- s34-cancel-keeps-file [py]; and after a
                   «Cancel» at the sight of the file (no fault turns that part red);
  s34.alive      - one process from before the first tap to ALIVE_S after the last one of these requests (before the two that
                   end in a kill) <- s34-window-slot [py]: the crash of 1.4.9 (BR-755),
                   which this check was the first to see;
  s34.replaced   - after «Replace» Download holds every byte again, and the receiver is told the file's name and size, both
                   logs <- s34-shares-downloads [py];
  s34.access     - the address is refused to an app without a grant (the shell's uid), in Android's words; root, which passes
                   Android by, is refused by the wallet's own class at every address but the one of the copy, and may not
                   write there (no fault: they are Python and QML, the rule is Java and the manifest);
  s34.slow       - the wallet left and dead, every byte is at the address; with both processes dead the one that reads them
                   out comes up by itself; the wallet is not started for either. The picked app lives on and holds the grant: judged when
                   there is one, else the diagnostic s34.target says «not measured» and why
                   <- s34-copy-gone-early [py];
  s34.killed     - nothing of the file is seen in Download, and after a start of the app the hidden piece is gone too
                   <- s34-piece-in-view [py].
The work is seen from outside: a loop on the device reads every thread of the app (/proc/<pid>/task/*/stat); the thread that
was born after the consent and used the processor is the work. A cancel pressed when that thread was not alive proves
nothing: a harness error, never green.
"""
import hashlib
import os
import random
import re
import subprocess
import time

from emutest import away, detectors, places, safety, update
from emutest.device import ADB, PKG, HarnessError, center, find, items
from emutest.runner import Check

ID = 'S34'
TITLE = 'share-log'
FAULTS = {'s34-button-on': 's34.collecting', 's34-full-button-on': 's34.collecting', 's34-cancel-keeps-file': 's34.cancelled',
          's34-window-slot': 's34.alive', 's34-shares-downloads': 's34.replaced', 's34-copy-gone-early': 's34.slow',
          's34-piece-in-view': 's34.killed'}
STIMULI = ()
NAMED = ('s34.collecting', 's34.shared', 's34.replaced', 's34.access', 's34.cancelled', 's34.alive', 's34.slow', 's34.killed')
NO_RETRY = ('s34.replaced', 's34.access', 's34.cancelled', 's34.alive', 's34.killed')  # one red is the defect (runner.smoke)

COLLECTING = 'Collecting the log...'             # BR-733, the owner's decision on the words
SWITCH = 'Write a log file, to send it to the developers if something goes wrong'
SAVED = 'Saved to Downloads'
LOGS = {
    'anonymised': {'row': 'Share log file', 'yes': 'shareLogYes', 'cancel': ('shareLogNo', 'shareLogCancelAbove'),
                   'file': r'platurum-log-\d{8}-\d{6}\.txt'},
    'full': {'row': 'Share full log file', 'yes': 'fullLogConsentShare', 'cancel': ('fullLogConsentCancel',),
             'file': r'platurum-full-log-\d{8}-\d{6}\.txt'},
}
SEED_FILES, SEED_BYTES = 3, 8_000_000            # the app reads the last 20 MB of its log files
SEED_NAME = 'electrum_log_20200101T00000{}Z_1.log'
WORK_S = 240                                     # a bound of one work, two of them queued included
MIN_TICKS = 10                                   # 1/100 s of processor time: a thread below it is not the work
WRITE_TRIES = 2
CHOOSER_S = 30                                   # from the end of the work to the system chooser (seen: 0.2–0.7 s)
ALIVE_S = 15
AUTHORITY = PKG + '.sharedfile'
# a real app on the first page of the chooser that keeps the window it was given the file in, and so the grant (README,
# «Measured 26.12.2026»): its name there, its package, the process of that window
TARGET = ('Nearby Share', 'com.google.android.gms', 'com.google.android.gms.ui')
OFF_SCREEN = 15                                  # curProcState of an app whose window is no longer seen (LAST_ACTIVITY), or more
ON_DISK = '/data/media/0/Download'               # Download under FUSE: only root looks there
STOP_LOOP = '/data/local/tmp/s34-stop.sh'


class Stop(Exception):
    """a red after which nothing more can be read"""


# --- the invented log -----------------------------------------------------------------------------------------------------
def seeded(n: int, size: int) -> bytes:
    """the n-th file of the invented log: entries of the kinds the app writes, about half of them of the loggers that
    «Share log file» keeps, with node ids, hashes, channels and addresses of nobody; no error, no version"""
    r = random.Random(n)

    def hexa(digits):
        return f'{r.getrandbits(4 * digits):0{digits}x}'
    out, total, i = [], 0, 0
    while total < size:
        head = f'20200101T{i // 3600 % 24:02}{i // 60 % 60:02}{i % 60:02}.{r.randrange(10**6):06}Z |    DEBUG | '
        node, scid = '02' + hexa(64), f'{r.randrange(10**6)}x{r.randrange(3000)}x{r.randrange(9)}'
        out.append(head + (
            f'lnpeer.Peer.[LNGossip, {node[:10]}] | Received CHANNEL_UPDATE of {scid} from {node}',
            f'lnworker.LNGossip | applied channel update {scid}: payment_hash {hexa(64)}',
            f'interface.[203.0.113.{r.randrange(250)}:50002] | get_merkle_for_transaction {hexa(64)}',
            f'synchronizer.[w9] | receiving history of {hexa(64)}: {r.randrange(9)} transactions',
        )[i % 4] + '\n')
        total += len(out[-1])
        i += 1
    return ''.join(out).encode()


# --- the watch: the threads of the app -------------------------------------------------------------------------------------
def parse_watch(lines) -> list:
    """the loop's output as samples [{'t': the device's clock, 'threads': {(tid, start time): ticks}}]; the last one may be
    under way and is left out"""
    out = []
    for line in lines:
        if line.startswith('T '):
            try:
                out.append({'t': float(line[2:]), 'threads': {}})
            except ValueError:
                raise HarnessError(f'S34: the watch has no clock: {line!r}')
        elif out and ')' in line:
            f = line[line.rindex(')') + 1:].split()
            tid = line.split(' ', 1)[0]
            if tid.isdigit() and len(f) > 19:
                out[-1]['threads'][(int(tid), int(f[19]))] = int(f[11]) + int(f[12])
    return out[:-1]


def work_of(samples, since):
    """the work of a consent pressed at `since`: of the threads never seen before it the one that used the processor most:
    {'first', 'last' (when it was seen), 'gone' (the first look without it, None: it lives), 'ticks'}; None: no such
    thread"""
    old = {k for s in samples if s['t'] < since for k in s['threads']}
    seen = {}
    for s in samples:
        if s['t'] >= since:
            for k, ticks in s['threads'].items():
                if k not in old:
                    w = seen.setdefault(k, {'first': s['t'], 'last': s['t'], 'ticks': ticks})
                    w.update(last=s['t'], ticks=ticks)
    if not seen:
        return None
    key = max(seen, key=lambda k: seen[k]['ticks'])
    gone = next((s['t'] for s in samples if s['t'] > seen[key]['last']), None)
    return {**seen[key], 'gone': gone} if seen[key]['ticks'] >= MIN_TICKS else None


class Watch:
    """the loop on the device. It never looks into Download: the app writes its file past FUSE, and whoever looks at it
    through /sdcard meanwhile leaves an old size behind there (README, «Measured 25.12.2026»)"""

    def __init__(self, ctx, pid):
        self.path = os.path.join(ctx.raw, f's34-watch-{time.time_ns()}.txt')
        self.out = open(self.path, 'wb')
        loop = (f'while :; do echo "T $EPOCHREALTIME"; '
                f'cat /proc/{pid}/task/*/stat 2>/dev/null; sleep 0.05; done')
        self.proc = subprocess.Popen([ADB, 'shell', loop], stdout=self.out, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL)

    def samples(self) -> list:
        with open(self.path, 'rb') as f:
            return parse_watch(f.read().decode(errors='replace').replace('\r', '').split('\n'))

    def stop(self):
        self.proc.kill()
        self.proc.wait()
        self.out.close()


# --- the judges -----------------------------------------------------------------------------------------------------------
def judge_collecting(trees, end) -> str:
    """trees: [{'t', 'window' (is it there), 'text', 'enabled'}] since the consent, end: when the work was last seen. From
    the first tree that says COLLECTING to the end of the work every one shows the window, the words and a button that is
    off; '' when so"""
    first = next((i for i, x in enumerate(trees) if x['window'] and x['text'] == COLLECTING), None)
    if first is None:
        return f'the button never said «{COLLECTING}» ({len(trees)} looks, last {trees[-1:]})'
    during = [x for x in trees[first:] if x['t'] < end]
    if not during:
        return f'«{COLLECTING}» only after the work had ended'
    bad = [x for x in during if not x['window'] or x['text'] != COLLECTING or x['enabled'] is not False]
    if not bad:
        return ''
    x = bad[0]
    return (f'while the log was collected, {len(bad)} of {len(during)} looks: '
            + ('the window is gone' if not x['window'] else f'the button says «{x["text"]}», enabled {x["enabled"]}'))


def judge_file(pattern, new, reads, want, whole=b'') -> str:
    """new: the names Download gained; reads: {'disk', 'provider': the bytes of that one file, read under FUSE and by its
    address in Android's list of Downloads (not what a «Share» gives: `receive`)}; want: the version its log must name; whole: what must stand in it unbroken"""
    if len(new) != 1 or not re.fullmatch(pattern, new[0]):
        return f'expected one new file {pattern} in Download, got {new}'
    disk, given = reads['disk'], reads['provider']
    if not disk:
        return f'{new[0]} is empty'
    if want not in versions(disk):
        return f'{new[0]} ({len(disk)} bytes) names the versions {versions(disk)}, not {want}'
    if whole not in disk:
        return f'{new[0]} ({len(disk)} bytes) does not hold the {len(whole)} bytes of the log\'s end unbroken'
    if given != disk:
        return f'{new[0]}: {len(disk)} bytes on the disk, another {len(given)} through Android\'s list of Downloads'
    return ''


def versions(data: bytes) -> list:
    return sorted({v.decode(errors='replace') for v in re.findall(rb'Platurum version: (\S+)', data)})


_GRANT = re.compile(r'UriPermission\{\S+ (\S+) \[user \d+\]\}\s*\n\s*targetUserId=\d+ sourcePkg=\S+ targetPkg=(\S+)')


def grants_of(dump: str) -> list:
    """`dumpsys activity permissions`: [(address, the package that holds a grant of it)]"""
    return _GRANT.findall(dump)


def given(grants, name) -> list:
    """of them those of the copy of the file `name`: [(address, holder)]"""
    return [(u, who) for u, who in grants if re.fullmatch(rf'content://{re.escape(AUTHORITY)}/[^/]+/{re.escape(name)}', u)]


def judge_replaced(name, before, after, rows) -> str:
    """before, after: the bytes of the file in Download; rows: `content query` of the address, in several ways"""
    if after != before:
        return f'{name} had {len(before)} bytes; after «Replace» in the same folder {len(after)}: {after[:200]!r}'
    for row in rows:
        m = re.search(r'_display_name=(.*), _size=(\d+)\s*$', row, re.M)
        if not m or (m.group(1), int(m.group(2))) != (name, len(before)):
            return f'{name}, {len(before)} bytes; the app it is shared with is told {row.strip()[:200]!r}'
    return ''


def judge_access(answers) -> str:
    """answers: [(who asked for what, the answer, the words of the refusal it must hold)]"""
    bad = [f'{what}: {answer.strip()[:200]!r}' for what, answer, words in answers if words not in answer]
    return '; '.join(bad)


def proc_state(dump: str, pid: int):
    """`dumpsys activity processes`: Android's state of this one process (curProcState), None: not told"""
    m = re.search(rf'\*APP\* UID \d+ ProcessRecord\{{\S+ {pid}:(?:(?!\*APP\*).)*?\bcurProcState=(\d+)', dump, re.S)
    return int(m.group(1)) if m else None


def judge_slow(holders, target, pids, data, want, processes) -> str:
    """the wallet's own process was killed. holders: who holds a grant of the address; pids: the picked app's before and after;
    data: what is read there; processes: the wallet's (names), once it was read"""
    bad = []
    if pids[0] is None or pids[0] != pids[1]:
        bad.append(f'{target} did not live through it: its process {pids[0]}, then {pids[1]}')
    if target not in holders:
        bad.append(f'{target} holds no grant any more (held by {holders})')
    bad.append(judge_alone(data, want, processes))
    return '; '.join(b for b in bad if b)


def judge_alone(data, want, processes) -> str:
    """what is read at the address, and by whom: the process of the provider, never the wallet itself"""
    bad = []
    if data != want:
        bad.append(f'{len(data)} bytes of {len(want)} at the address: {data[:200]!r}')
    if processes != [f'{PKG}:sharedfile']:
        bad.append(f'the processes of the wallet then: {processes}')
    return '; '.join(bad)


def told(reads: dict) -> str:
    return ', '.join(f'{who} {len(b)} bytes sha256 {hashlib.sha256(b).hexdigest()[:16]} versions {versions(b)}'
                     for who, b in reads.items())


def in_time(press, work, left) -> bool:
    """the press landed while the work was under way. The thread is looked at about ten times a second, so between the last
    look with it and the first without it either may have come first: `left` tells - a work that ended by itself leaves a
    «Share» and a file"""
    return work['first'] <= press <= (work['last'] if left else work['gone'])


# --- the run ----------------------------------------------------------------------------------------------------------------
class Run:
    def __init__(self, ctx):
        self.ctx = ctx
        self.pid = None
        self.watch = None
        self.logs_dir = None
        self.reds, self.greens, self.notes, self.evidence = {}, {c: [] for c in NAMED}, [], {}
        self.why = 'the run stopped before it'
        self.done = set()
        self.unread = []
        self.killed = False                      # by this scenario
        self.logcat_from = ctx.dev.logcat_offset()

    def red(self, cid, msg):
        self.reds.setdefault(cid, []).append(msg)
        if cid not in self.evidence:
            self.evidence[cid] = self.ctx.save_evidence(cid.replace('.', '-'))

    def note(self, cid, msg, ok=True):
        self.notes.append(Check(cid, ok, msg, diagnostic=True))

    def checks(self) -> list:
        out = []
        for cid in NAMED:
            if cid in self.reds:
                c = Check(cid, False, '; '.join(self.reds[cid]))
            elif cid in self.done and self.greens[cid]:
                c = Check(cid, True, '; '.join(self.greens[cid]))
            elif cid in self.done:               # the run went by it
                c = Check(cid, False, 'nothing was judged', kind='missing')
            else:
                c = Check(cid, False, self.why, kind='missing')
            c.evidence = self.evidence.get(cid)
            out.append(c)
        return out + self.notes

    # --- the app's life ---
    def alive(self, when):
        """the process of the first tap still lives; else red, with what Android wrote of its end, and the run stops. These
        lines (the fatal signal, the «has died» of this pid) are told here once and kept from the detectors; everything
        else in the logcat is judged as ever"""
        ctx = self.ctx
        now = ctx.dev.pid()
        if now == self.pid or self.killed:
            return
        time.sleep(3)                            # the crash dump is written after the death
        now = ctx.dev.pid()                      # asked twice: one empty answer of adb is no death
        if now == self.pid:
            return
        end = ctx.dev.logcat_offset()
        lines = ctx.dev.logcat_since(self.logcat_from, end)
        told = [l for l in lines if re.search(rf'Fatal signal \d+ .* pid {self.pid} \(', l)
                or re.search(rf'Process {re.escape(PKG)} \(pid {self.pid}\) has died', l)]
        why = [l for l in lines if re.search(r'Abort message|[Nn]ative thread exit|DetachCurrentThread|runtime\.cc:\d+\] Runtime '
                                             r'aborting', l)]
        ctx.judge_logcat(until=self.logcat_from)
        ctx.logcat_hits += detectors.scan_logcat([l for l in lines if l not in told], ctx.allowlist(),
                                                 stopped_pids=ctx.dev.stopped_pids)
        ctx.logcat_mark = end
        self.reds.setdefault('s34.alive', []).append(
            f'{when}: the app\'s process {self.pid} is gone (now {now}): ' + ' / '.join(l[:220] for l in (told + why)[:6]))
        self.why = 'not reached: s34.alive is red'
        raise Stop()

    # --- the screen and the device ---
    def look(self, timeout=20) -> dict:
        reply = self.ctx.probe.call('tree', timeout=timeout)
        return {'t': reply['time'], 'its': items(reply)}

    def resumed(self) -> str:
        return safety.resumed_activity(self.ctx.dev.shell('dumpsys activity activities', check=False)) or ''

    def files(self) -> set:
        out = self.ctx.dev.shell(f'ls -A {places.DOWNLOAD}', check=False)
        return {l.strip() for l in out.split('\n') if l.strip()}

    def drop_files(self):
        self.ctx.dev.shell(f'rm -f {places.DOWNLOAD}/platurum-log-* {places.DOWNLOAD}/platurum-full-log-* '
                           f'{places.DOWNLOAD}/.pending-*-platurum-*', check=False)

    def tapped(self, since: int, it):
        """(the app's time of the first press on the item after the index, the index of the next). The GUI thread shares the
        interpreter with the work, so the probe may answer before the press is there: asked again"""
        t0 = time.time()
        while time.time() - t0 < 10:
            got = self.ctx.probe.call('taps', since=since)['result']
            (x, y), hits = center(it), got['taps']
            on = [p['t'] for p in hits if abs(p['x'] - x) < 30 and abs(p['y'] - y) < 30]
            if on:
                return on[0], got['count']
            time.sleep(0.2)
        raise HarnessError(f'S34: the press on {it.get("text")!r} did not reach the window in 10 s (got {got["taps"]})')

    def ask(self, log):
        """the row tapped, the consent pressed: (the time of the press, the next index of the taps)"""
        ctx, spec = self.ctx, LOGS[log]
        ctx.wait_for(lambda its: not [1 for it in its if (it.get('text') or '').startswith(SAVED)] or None, 20)
        its, i = places.visible(ctx, index_of=lambda its: find(its, text=spec['row']), tries=30)
        ctx.tap_item(its[i])
        prev, t0 = None, time.time()
        while True:                              # armed, and still
            its = ctx.tree()
            b = find(its, name=spec['yes'])
            at = its[b[0]]['rect'] if b and its[b[0]].get('enabled') else None
            if at and at == prev:
                break
            if time.time() - t0 > 20:
                raise HarnessError(f'S34: no consent button «{spec["yes"]}» to press after a tap on «{spec["row"]}»')
            prev = at
            time.sleep(0.3)
        taps = ctx.probe.call('taps', since=0)['result']['count']
        self.close()
        self.watch = Watch(ctx, self.pid)
        time.sleep(1)                            # the threads of before the consent
        ctx.tap_item(its[b[0]])
        return self.tapped(taps, its[b[0]])

    def see(self, log, x) -> dict:
        b = find(x['its'], name=LOGS[log]['yes'])
        it = x['its'][b[0]] if b else {}
        return {'t': x['t'], 'window': bool(b), 'text': it.get('text'), 'enabled': it.get('enabled')}

    def collecting(self, log):
        """the first look that says COLLECTING: (the looks so far, its tree)"""
        trees, t0 = [], time.time()
        while time.time() - t0 < 20:
            x = self.look()
            trees.append(self.see(log, x))
            if trees[-1]['text'] == COLLECTING:
                return trees, x['its']
        self.red('s34.collecting', f'{log}: {judge_collecting(trees, 0)}')
        self.why = 'not reached: s34.collecting is red'
        raise Stop()

    def cancel_button(self, log, its) -> dict:
        got = [i for n in LOGS[log]['cancel'] for i in find(its, name=n) if its[i].get('text') == 'Cancel']
        if len(got) != 1:
            raise HarnessError(f'S34: {len(got)} «Cancel» buttons while the {log} log is collected')
        return its[got[0]]

    def ended(self, since) -> dict:
        """the work of the consent pressed at `since`, once its thread has ended"""
        t0 = time.time()
        while time.time() - t0 < WORK_S:
            samples = self.watch.samples()
            w = work_of(samples, since) if samples else None
            if w and w['gone']:
                return w
            self.alive('while the log was collected')
            time.sleep(1)
        raise HarnessError(f'S34: the work of the consent did not end in {WORK_S} s, or was never seen: {w}')

    def no_share(self, seconds) -> str:
        """the resumed activity stays the app's; else what was resumed"""
        t0 = time.time()
        while time.time() - t0 < seconds:
            comp = self.resumed()
            if comp and not comp.startswith(PKG + '/'):
                return comp
            time.sleep(0.5)
        return ''

    def back_to_app(self):
        for _ in range(3):
            self.ctx.dev.keyevent('4')
            t0 = time.time()
            while time.time() - t0 < 5:
                if self.resumed().startswith(PKG + '/'):
                    time.sleep(1)
                    return
                time.sleep(0.5)
        raise HarnessError(f'S34: the app is not back after BACK over the chooser ({self.resumed()})')

    def window_gone(self, log) -> bool:
        return bool(self.ctx.wait_for(lambda its: not find(its, name=LOGS[log]['yes']) or None, 10, step=0.5))

    # --- the steps ---
    def ready(self):
        ctx = self.ctx
        ctx.ensure_home()
        self.pid = ctx.dev.pid()
        name = ctx.dev.app_log_name(self.pid)
        if not name:
            raise HarnessError('S34: the app writes no log file')
        self.logs_dir = os.path.dirname(name)
        self.drop_files()
        for n in range(SEED_FILES):
            ctx.dev.put(f'{self.logs_dir}/{SEED_NAME.format(n)}', seeded(n, SEED_BYTES))
        self.version = update.installed(ctx).get('versionName')
        if not self.version:
            raise HarnessError('S34: Android names no version of the app')
        self.note('s34.log', f'{SEED_FILES} files of {SEED_BYTES} bytes of an invented log beside the app\'s own in '
                             f'{self.logs_dir}; version {self.version}')
        places.nav(ctx, 'Settings')
        its = ctx.tree()
        if not find(its, text=LOGS['full']['row']):
            its, i = places.visible(ctx, index_of=lambda its: find(its, text=SWITCH), tries=30)
            ctx.tap_item(its[i])
            if not ctx.wait_for(lambda its: find(its, text=LOGS['full']['row']) or None, 10):
                raise HarnessError(f'S34: no «{LOGS["full"]["row"]}» in Settings after «{SWITCH}»')

    def cancel(self, log):
        """«Cancel» while «Collecting the log...» stands"""
        ctx, before, copies = self.ctx, self.files(), self.copies()
        since, taps = self.ask(log)
        _, its = self.collecting(log)
        button = self.cancel_button(log, its)
        ctx.tap_item(button)
        press, _ = self.tapped(taps, button)
        work = self.ended(since)
        other = self.no_share(5)
        new = sorted(self.files() - before)
        if not in_time(press, work, bool(other or new)):
            raise HarnessError(f'S34: the press on «Cancel» came too late for the {log} log: {press - since:.1f} s after the '
                               f'consent, the work {work["first"] - since:.1f}-{work["last"] - since:.1f} s')
        if other:
            self.red('s34.cancelled', f'{log}: «{other}» came up after «Cancel»')
            self.back_to_app()
        if new:
            self.red('s34.cancelled', f'{log}: {new} in Download after «Cancel»')
        kept = self.copies() - copies
        if kept:
            self.red('s34.cancelled', f'{log}: {len(kept)} copies to share are kept after «Cancel»')
        if not self.window_gone(log):
            self.red('s34.cancelled', f'{log}: the window is still open after «Cancel»')
            raise Stop()
        self.greens['s34.cancelled'].append(
            f'{log}: pressed {press - since:.1f} s after the consent, the work ended {work["last"] - press:.1f} s later '
            f'({work["ticks"] / 100:.1f} s of processor), no «Share», no file')

    def share(self, log):
        ctx, before = self.ctx, self.files()
        since, _ = self.ask(log)
        trees, _ = self.collecting(log)
        t0, comp, over = time.time(), '', None
        while time.time() - t0 < WORK_S + CHOOSER_S:
            comp = self.resumed()
            if 'ChooserActivity' in comp:
                break
            self.alive(f'{log}: before the «Share»')
            try:
                trees.append(self.see(log, self.look(timeout=5)))
            except HarnessError:                 # no answer: the app is behind the chooser, or gone
                self.alive(f'{log}: before the «Share»')
            if (work_of(self.watch.samples(), since) or {}).get('gone'):
                over = over or time.time()       # counted from the end of the work, however long it lasted
                if time.time() - over > CHOOSER_S:
                    break
        work = self.ended(since)
        bad = judge_collecting(trees, work['last'])
        if bad:
            self.red('s34.collecting', f'{log}: {bad}')
        self.greens['s34.collecting'].append(f'{log}: {sum(x["t"] < work["last"] for x in trees)} looks')
        if 'ChooserActivity' not in comp:
            self.red('s34.shared', f'{log}: no chooser after the work had ended (resumed: {comp})')
        else:
            time.sleep(1)
            grants = self.grants(log)
            self.back_to_app()
        self.alive(f'{log}: after the «Share»')
        if not self.window_gone(log):
            self.red('s34.shared', f'{log}: the window is still open on return')
            raise Stop()
        new = sorted(self.files() - before)
        reads = self.read_file(new[0]) if len(new) == 1 else {}
        self.unread += [f'{new[0]} by {who}' for who, b in reads.items() if not b and who != 'sdcard']
        # the two newest files of the invented log lie whole in the last 20 MB, while the app's own logs are below 4 MB
        whole = seeded(1, SEED_BYTES) + seeded(2, SEED_BYTES) if log == 'full' else b''
        bad = judge_file(LOGS[log]['file'], new, reads, self.version, whole)
        if bad:
            self.red('s34.shared', f'{log}: {bad}')
            if reads:
                ctx.write_text(f's34-{new[0]}-end.txt', reads['disk'][-200_000:].decode(errors='replace'))
        else:
            self.greens['s34.shared'].append(f'{log}: {new[0]} {len(reads["disk"])} bytes, version {self.version}')
        if len(new) == 1 and 'ChooserActivity' in comp:
            self.receive(log, new[0], grants, reads['disk'])
        own = {n: b for n, b in ctx.dev.app_log_sizes().items() if '/electrum_log_20200101T' not in n}
        self.note('s34.file', f'{log}: {told(reads)}; the app\'s own logs {sum(own.values())} bytes in {len(own)} files; the '
                              f'work {work["last"] - work["first"]:.1f} s ({work["ticks"] / 100:.1f} s of processor)')

    def grants(self, why) -> list:
        """the grants Android lists now, kept in the evidence"""
        dump = self.ctx.dev.shell('dumpsys activity permissions', check=False)
        self.ctx.write_text(f's34-grants-{why}-{time.time_ns()}.txt', dump)
        return grants_of(dump)

    def copies(self) -> set:
        """the copies to share that the wallet keeps now: their directories (`receive` proves that this look sees one)"""
        out = self.ctx.dev.runas('ls cache/shared/copies 2>/dev/null; echo end', check=False).decode(errors='replace').split()
        if out[-1:] != ['end']:
            raise HarnessError(f'S34: the wallet\'s own storage was not read: {out[-3:]}')
        return set(out[:-1])

    def on_disk(self, name) -> bytes:
        return self.ctx.dev.adb('exec-out', f'su 0 cat {ON_DISK}/{name} 2>/dev/null', timeout=120, check=False)

    def at(self, address, uid='su 0 ') -> bytes:
        """what `content read` of the address answers, its error included"""
        return self.ctx.dev.adb('exec-out', f"{uid}content read --uri '{address}' 2>&1", timeout=120, check=False)

    def receive(self, log, name, grants, before):
        """the receiver: who may read, then «Replace»"""
        dev, found = self.ctx.dev, given(grants, name)
        if not found:
            self.red('s34.replaced', f'{log}: while the chooser was open nobody held a grant of a copy of {name}: {grants}')
            self.why = 'not reached: s34.replaced is red'
            raise Stop()
        address, holder = found[0]
        self.note('s34.given', f'{log}: {address}, the grant held by {[who for _, who in found]}')
        if address.split('/')[-2] not in self.copies():
            raise HarnessError(f'S34: the copy of {name} is not seen in the wallet\'s storage: a kept one would not be either')
        self.access(log, address)
        dev.shell(f'rm -f {places.DOWNLOAD}/{name}')
        if name in self.files():
            raise HarnessError(f'S34: {name} could not be deleted from Download')
        rows = [dev.shell(f"su 0 content query --uri '{address}'{asked} 2>&1", check=False)
                for asked in (' --projection _display_name:_size:flags', '')]    # as the chooser asks; every column there is
        dev.shell(f"su 0 sh -c 'content read --uri {address} > {places.DOWNLOAD}/{name}' 2>&1", timeout=120, check=False)
        bad = judge_replaced(name, before, self.on_disk(name), rows)
        if bad:
            self.red('s34.replaced', f'{log}: {bad}')
        else:
            self.greens['s34.replaced'].append(f'{log}: {name}, {len(before)} bytes again, name and size told')

    def access(self, log, address):
        """the address of the copy, whole and broken"""
        base, token, name = address.rsplit('/', 2)
        ours = 'no shared file at this address'
        answers = [('the shell, without a grant', self.at(address, uid='').decode(errors='replace'), 'Permission Denial')]
        for what, path in {'a way up': f'{token}/..%2F..%2F..%2F..%2Ffiles%2Fdata%2Fconfig', 'dots': f'{token}/..',
                           'the notes': '..%2Funfinished', 'one part more': f'{token}/{name}/{name}', 'no name': token,
                           'another name': f'{token}/x{name}', 'another copy': f'{"0" * 32}/{name}'}.items():
            answers.append((f'root, {what}', self.at(f'{base}/{path}').decode(errors='replace'), ours))
        wrote = self.ctx.dev.shell(f"echo x | su 0 content write --uri '{address}' 2>&1", check=False)
        answers.append(('root, to write', wrote, 'a shared file can only be read'))
        bad = judge_access(answers)
        if bad:
            self.red('s34.access', f'{log}: {bad}')
        else:
            self.greens['s34.access'].append(f'{log}: {len(answers)} refusals')

    def pick(self, address) -> str:
        """TARGET pressed on the first page of the chooser: '' once it holds the grant of the address, else why there is no
        real app to look at. S34 is a gate of every release: it does not hang on the system's window"""
        label, package, _ = TARGET
        hit = [n for n in places.uia_nodes(self.ctx) if n['pkg'] != PKG and n['text'] == label]
        if not hit:
            return f'no «{label}» in the chooser'
        self.ctx.dev.tap(*hit[0]['center'])
        t0 = time.time()
        while 'ChooserActivity' in self.resumed():
            if time.time() - t0 > 20:
                return f'a tap on «{label}» did not leave the chooser'
            time.sleep(0.5)
        time.sleep(2)
        return '' if (address, package) in self.grants('picked') else f'«{label}» was picked and holds no grant'

    def hand_over(self, log='anonymised') -> dict:
        """a log shared, a real app picked for it: {'address', 'want' (the bytes of the file), 'none' (why there is no such
        app)}"""
        before = self.files()
        self.ask(log)
        t0 = time.time()
        while 'ChooserActivity' not in self.resumed():
            if time.time() - t0 > WORK_S:
                raise HarnessError('S34: no chooser for the slow receiver')
            self.alive(f'{log}: before the slow receiver')
            time.sleep(0.5)
        time.sleep(1)
        (name,) = sorted(self.files() - before) or ['']
        want, found = self.on_disk(name), given(self.grants('slow'), name)
        if not want or not found:
            raise HarnessError(f'S34: a «Share» without a grant of a copy of {name!r} ({len(want)} bytes)')
        none = self.pick(found[0][0])
        return {'address': found[0][0], 'want': want, 'none': none}

    def off_screen(self) -> str:
        """Home, as a person who goes on to something else; waits until Android says the wallet is seen no more: its word"""
        ctx, state, t0 = self.ctx, None, time.time()
        ctx.dev.keyevent('3')
        while time.time() - t0 < 20:
            state = proc_state(ctx.dev.shell(f'dumpsys activity processes {PKG}', check=False), self.pid)
            if state is not None and state >= OFF_SCREEN:
                time.sleep(2)                    # what the wallet does as it leaves the screen has its time
                return f'the wallet off the screen (state {state})'
            time.sleep(0.5)
        if self.resumed().startswith(PKG + '/'):
            raise HarnessError(f'S34: the wallet is still in front 20 s after Home (state {state})')
        return f'the wallet not in front, its state {state}'

    def pid_of(self, process):
        out = self.ctx.dev.shell(f'pidof {process}', check=False).split()
        return int(out[0]) if out else None

    def ours(self) -> list:
        """the names of the wallet's processes"""
        return sorted(l.split()[-1] for l in self.ctx.dev.shell('ps -A -o PID,NAME', check=False).split('\n') if PKG in l)

    def kill(self, process):
        """one process of the wallet, by its name"""
        pid = self.pid_of(process)
        if pid is None:
            raise HarnessError(f'S34: no process {process} to kill')
        self.ctx.dev.stopped_pids.add(pid)
        self.killed = True
        self.ctx.dev.shell(f'su 0 kill -9 {pid}', check=False)
        time.sleep(3)
        if self.pid_of(process) == pid:
            raise HarnessError(f'S34: {process} outlived kill -9')

    def slow(self):
        """a receiver that reads late: the wallet is dead by then, then the process of the copies too"""
        it = self.hand_over()
        left, held = self.off_screen(), self.grants('home')
        it['pid'] = self.pid_of(TARGET[2])
        if not it['none'] and (it['pid'] is None or (it['address'], TARGET[1]) not in held):
            it['none'] = f'«{TARGET[0]}» holds no grant after Home (its process {it["pid"]})'
        self.kill(PKG)
        holders = [who for u, who in self.grants('after-the-kill') if u == it['address']]
        pid = self.pid_of(TARGET[2])
        data, ours = self.at(it['address']), self.ours()
        bad = (judge_alone(data, it['want'], ours) if it['none'] else
               judge_slow(holders, TARGET[1], (it['pid'], pid), data, it['want'], ours))
        self.note('s34.target', f'{left}; ' + (f'not measured: {it["none"]}' if it['none'] else
                  f'{TARGET[0]} was picked; the wallet killed: its process {it["pid"]}, then {pid}, a grant held by {holders}'))
        if not bad:
            self.kill(PKG + ':sharedfile')
            bad = judge_alone(self.at(it['address']), it['want'], self.ours())
            bad = bad and f'after {PKG}:sharedfile was killed too: {bad}'
        if bad:
            self.red('s34.slow', bad)
        else:
            self.greens['s34.slow'].append(f'{len(it["want"])} bytes after the wallet was killed, and again after {PKG}:sharedfile was')
        self.start_again()
        self.done.add('s34.slow')

    def start_again(self):
        """the wallet that was killed here, started: a process of its own"""
        self.ctx.dev.keyevent('3')
        self.ctx.boot()
        self.pid, self.killed = self.ctx.dev.pid(), False

    def killed_over_the_file(self, log='full'):
        """the wallet dies while the file is written"""
        ctx, got = self.ctx, []
        for _ in range(WRITE_TRIES):
            self.drop_files()
            before = self.files()
            places.nav(ctx, 'Settings')
            ctx.dev.adb('shell', '-T', f'cat > {STOP_LOOP}', data=(
                f'n=0; while [ $n -lt 9000 ]; do '
                f'for f in {ON_DISK}/.pending-*-platurum-full-log-* {ON_DISK}/platurum-full-log-*; do '
                f'if [ -s "$f" ]; then kill -STOP {self.pid}; echo "seen $f"; exit; fi; done; n=$((n+1)); sleep 0.01; done; '
                f'echo never\n').encode())
            loop = subprocess.Popen([ADB, 'shell', f'su 0 sh {STOP_LOOP}'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL)
            try:
                since, _ = self.ask(log)
                said = loop.communicate(timeout=WORK_S)[0].decode(errors='replace').strip()
            finally:
                loop.kill()
            if not said.startswith('seen'):
                raise HarnessError(f'S34: no file of the {log} log to stop the app over: {said!r}')
            names = sorted(self.files() - before)
            in_view = [n for n in names if not n.startswith('.pending-')]
            size = len(self.on_disk(names[0])) if names else 0
            if in_view or not size:              # whole already, or a piece that anyone can take; or nothing to judge
                piece = self.on_disk(in_view[0]) if in_view else b''
                ctx.dev.shell(f'su 0 kill -CONT {self.pid}', check=False)
                self.ended(since)
                t0 = time.time()
                while time.time() - t0 < CHOOSER_S and 'ChooserActivity' not in self.resumed():
                    time.sleep(0.5)
                whole = self.on_disk(in_view[0]) if in_view else b''
                if 'ChooserActivity' in self.resumed():
                    self.back_to_app()
                    self.window_gone(log)
                if piece != whole:
                    self.red('s34.killed', f'{in_view[0]} was seen in Download with {len(piece)} bytes of {len(whole)}')
                    self.done.add('s34.killed')
                    return
                got.append('too late' if in_view else 'nothing in it')
                continue
            rows = self.rows()
            ctx.dev.stopped_pids.update(ctx.dev.pids())
            self.killed = True
            self.close()
            ctx.dev.shell(f'su 0 kill -9 {self.pid}', check=False)
            time.sleep(3)
            left = sorted(self.files() - before)
            if [n for n in left if not n.startswith('.pending-')] or rows or self.rows():
                self.red('s34.killed', f'killed over its file, the app left {left} in Download, listed for other apps: '
                                       f'{rows or self.rows()}')
            if left != names:
                raise HarnessError(f'S34: Download changed by the kill itself: {names}, then {left}')
            self.start_again()
            t0 = time.time()
            while time.time() - t0 < 10 and self.files() - before:
                time.sleep(0.5)
            after = sorted(self.files() - before)
            notes = ctx.dev.runas('ls cache/shared/unfinished', check=False).decode(errors='replace').split()
            if after or notes:
                self.red('s34.killed', f'after a start of the app {after} is still in Download, notes of it: {notes}')
            self.greens['s34.killed'].append(f'killed over {names} ({size} bytes by then): listed for nobody, gone after a start')
            self.done.add('s34.killed')
            return
        raise HarnessError(f'S34: the app was never stopped over an unfinished file: {got}')

    def rows(self) -> list:
        """the files of the full log that Android lists for other apps in Download"""
        out = self.ctx.dev.shell('content query --uri content://media/external/downloads --projection _display_name', check=False)
        return re.findall(r'_display_name=(\S*platurum-full-log-\S+)', out)

    def read_file(self, name) -> dict:
        """{reader: the file's bytes}: the disk, under FUSE; Android's provider of Downloads; /sdcard"""
        dev = self.ctx.dev
        rows = dev.shell('content query --uri content://media/external/downloads --projection _id:_display_name', check=False)
        m = re.search(rf'_id=(\d+), _display_name={re.escape(name)}\s*$', rows, re.M)
        readers = {'disk': f'su 0 cat /data/media/0/Download/{name}',
                   'provider': f'content read --uri content://media/external/downloads/{m.group(1) if m else 0}',
                   'sdcard': f'cat {places.DOWNLOAD}/{name}'}
        return {who: dev.adb('exec-out', f'{cmd} 2>/dev/null', timeout=120, check=False) for who, cmd in readers.items()}

    def cancel_the_write(self, log='full'):
        """«Cancel» the moment the file appears in Download, pressed by a loop on the device"""
        ctx, got = self.ctx, []
        for _ in range(WRITE_TRIES):
            self.drop_files()
            before, copies = self.files(), self.copies()
            since, taps = self.ask(log)
            _, its = self.collecting(log)
            button = self.cancel_button(log, its)
            x, y = ctx.mapper.physical(*center(button))
            said = ctx.dev.shell(
                f'n=0; while [ $n -lt 9000 ]; do '
                f'for f in {places.DOWNLOAD}/.pending-*-platurum-full-log-* {places.DOWNLOAD}/platurum-full-log-*; do '
                f'if [ -e "$f" ]; then input tap {round(x)} {round(y)}; echo "seen $f"; exit; fi; done; n=$((n+1)); sleep 0.01; done; '
                f'echo never',
                timeout=WORK_S, check=False).strip()
            work = self.ended(since)
            comp = self.no_share(6)
            if comp:                             # too late: the file is the person's
                got.append('too late')
                self.back_to_app()
                self.alive('after a cancel of the write that came too late')
                self.window_gone(log)
                continue
            new = sorted(self.files() - before)
            if new:
                self.red('s34.cancelled', f'{log}: «Cancel» during the write left {new} in Download, no «Share»')
            if self.copies() - copies:
                self.red('s34.cancelled', f'{log}: «Cancel» during the write left a copy to share')
            if not self.window_gone(log):
                self.red('s34.cancelled', f'{log}: the window is still open after a «Cancel» during the write')
                raise Stop()
            press, _ = self.tapped(taps, button)
            got.append(f'{said.split("/")[-1]}, pressed {press - work["last"]:+.2f} s from the last look at its thread, then '
                       f'{"still there" if new else "gone"}')
            if said.startswith('seen'):
                break
        self.note('s34.write_cancelled', f'«Cancel» at the sight of the file: {got}', ok=got[-1] != 'too late')

    def last(self):
        ctx = self.ctx
        places.nav(ctx, 'Wallet')
        time.sleep(ALIVE_S + 1)
        self.alive(f'{ALIVE_S} s after the last tap')
        self.greens['s34.alive'].append(f'process {self.pid} from the first tap to {ALIVE_S} s after the last one')
        # an error after this one hides none of what is judged by now
        self.done.update(('s34.collecting', 's34.shared', 's34.replaced', 's34.access', 's34.cancelled', 's34.alive'))

    def close(self):
        if self.watch:
            self.watch.stop()
            self.watch = None

    def clean(self):
        """the invented log goes (the detectors read every new log file), and the shared files"""
        self.close()
        if self.logs_dir:
            self.ctx.dev.runas(f'rm -f {" ".join(f"{self.logs_dir}/{SEED_NAME.format(n)}" for n in range(SEED_FILES))}')
        self.drop_files()


def run(ctx):
    r = Run(ctx)
    took = {}
    steps = [('ready', r.ready, ())]
    steps += [(f'{what.__name__} {log}', what, (log,)) for log in LOGS for what in (r.cancel, r.share)]
    steps += [('cancel the write', r.cancel_the_write, ()), ('last', r.last, ()), ('settings', places.nav, (ctx, 'Settings')),
              ('slow', r.slow, ()), ('killed over the file', r.killed_over_the_file, ())]
    try:
        for name, step, args in steps:
            t0 = time.time()
            try:
                step(*args)
                r.alive(f'after «{name}»')
            except HarnessError:
                if r.pid is not None:
                    r.alive(f'during «{name}»')  # a dead app answers no question: that is the red, not the question
                raise
            finally:
                r.close()
                took[name] = round(time.time() - t0)
        r.done.update(NAMED)
        if r.unread:
            raise HarnessError(f'S34: a reader of the shared file read nothing: {r.unread}')
    except Stop:
        pass
    except Exception as err:
        r.note('s34.seconds', str(took))
        err.checks = r.checks()                  # what was judged before it stays in the verdict (runner.run_scenario)
        raise
    finally:
        r.clean()
    r.note('s34.seconds', str(took))
    if ctx.dev.pid() == r.pid:
        try:
            away.back_home(ctx)
        except HarnessError as err:
            err.checks = r.checks()              # a red judged above stays in the verdict
            raise
    return r.checks()
