"""S34 share-log (BR-747; the behaviour: BR-733): «Share log file» and «Share full log file» on a real Android. The log is
collected and its file written by a thread of its own; that thread, and the one that deletes the file of a cancelled
request, call Java - what ends the app there (an abort of the Java VM) no desktop run can see.

Stand Ф0. INJECTED: the app's log directory gets SEED_FILES files of an invented log (`seeded`, names older than any real
one), so that the app reads its full 20 MB and the work lasts long enough for a press to land inside it; removed at the
end. «Write a log file» is switched on in Settings when it is off (the two rows are hidden without it).

For the anonymised log, then for the full one:
  cancel - the row -> the consent -> «Collecting the log...» -> «Cancel»: the window goes; after the work has ended no
           «Share» and no new file in Download;
  share  - the row -> the consent -> the window stays, its button off and saying «Collecting the log...» -> the system
           chooser resumed (`dumpsys activity activities`) -> BACK: the window is closed; one new file in Download, its
           name the log's, with the line of the app's version (Android's versionName), the same bytes on the disk and for
           the app it is shared with; the full log's holds the end of the invented log whole.
Then «Cancel» pressed the moment the full log's file appears in Download, WRITE_TRIES times at most (a loop on the device
presses; it asks only whether the name is there, and reads no size): the file must go. Whether a press landed there is luck, so that it did is a diagnostic; what it leaves is not.
Named checks, each with its fault:
  s34.collecting - the window stays while the work lasts, its button off, «Collecting the log...» on it, both logs
                   <- s34-button-on, s34-full-button-on [qml];
  s34.shared     - the chooser, the window closed on return, the file, both logs (no fault of its own);
  s34.cancelled  - no «Share», no file after a cancel, both logs <- s34-cancel-keeps-file [py]; and after a
                   «Cancel» at the sight of the file (no fault turns that part red);
  s34.alive      - one process from before the first tap to ALIVE_S after the last one <- s34-window-slot [py]: the crash of 1.4.9 (BR-755),
                   which this check was the first to see.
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
          's34-window-slot': 's34.alive'}
STIMULI = ()
NAMED = ('s34.collecting', 's34.shared', 's34.cancelled', 's34.alive')
NO_RETRY = ('s34.cancelled', 's34.alive')        # one red of them is the defect (runner.smoke)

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
    """new: the names Download gained; reads: {'disk', 'provider': the bytes of that one file, read under FUSE and as the app
    that is given the file reads it}; want: the version its log must name; whole: what must stand in it unbroken"""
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
        return f'{new[0]}: {len(disk)} bytes on the disk, another {len(given)} for the app it is shared with'
    return ''


def versions(data: bytes) -> list:
    return sorted({v.decode(errors='replace') for v in re.findall(rb'Platurum version: (\S+)', data)})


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
            elif cid in self.done:
                c = Check(cid, True, '; '.join(self.greens[cid]))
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
        if now == self.pid:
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
        self.ctx.dev.shell(f'rm -f {places.DOWNLOAD}/platurum-log-* {places.DOWNLOAD}/platurum-full-log-*', check=False)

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
        ctx, before = self.ctx, self.files()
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
        own = {n: b for n, b in ctx.dev.app_log_sizes().items() if '/electrum_log_20200101T' not in n}
        self.note('s34.file', f'{log}: {told(reads)}; the app\'s own logs {sum(own.values())} bytes in {len(own)} files; the '
                              f'work {work["last"] - work["first"]:.1f} s ({work["ticks"] / 100:.1f} s of processor)')

    def read_file(self, name) -> dict:
        """{reader: the file's bytes}: the disk, under FUSE; the provider, as an app that is given the file reads it; /sdcard"""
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
            before = self.files()
            since, taps = self.ask(log)
            _, its = self.collecting(log)
            button = self.cancel_button(log, its)
            x, y = ctx.mapper.physical(*center(button))
            said = ctx.dev.shell(
                f'n=0; while [ $n -lt 9000 ]; do set -- {places.DOWNLOAD}/platurum-full-log-*; if [ -e "$1" ]; then '
                f'input tap {round(x)} {round(y)}; echo "seen $1"; exit; fi; n=$((n+1)); sleep 0.01; done; echo never',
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
        self.done.add('s34.alive')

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
    steps += [('cancel the write', r.cancel_the_write, ()), ('last', r.last, ())]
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
