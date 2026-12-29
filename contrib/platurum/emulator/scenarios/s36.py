"""S36 quit-after-payment (BR-819; BR-794): the person leaves by Back → «Close Platurum?» → Yes right after a payment, while the
calm record of the channel still waits to be written (5 s of rest): the quit writes it.

Stand Ф1, a written file place whose record is B's ctn. The question is opened BEFORE B pays, so that the moment of the Yes is this
scenario's. The product's own times (qechannelbackup.py), counted from the channel's last change: DEBOUNCE, before which no round has
seen the calm; QUIET, after which the calm writes the record by itself. A quit is measured only between the two, so the last change is
read from the app's log on the device's clock (its last `sending revoke_and_ack`), the Yes comes LEAD_S after it, and the file, read
last before the Yes, does not hold (the newest ctn, clean). After the end the app's log must agree: the quit began inside WINDOW_S and
no round had written since DEBOUNCE. Anything else is a harness error, never a green and never a red. B's ctn is read once the
process is gone: a settled read takes seconds.
Expected values: B's `remote_ctn` (its count of the app's commitments); the file read by the decoder pinned to v1.0.3.
Named checks:
  s36.record  ← fault s36-quit-hands-out-nothing [py] (QEChannelBackup.stop_all: the quit hands out nothing): once the process
                is gone the file holds (B's ctn, clean);
  s36.log     — the app's log: one wallet had something to hand out, none was left (red under the fault too);
  s36.gone    — the process is gone within GONE_S of the Yes (Android's «not responding» is the detector `anr`);
  s36.record2, s36.gone2 — a second pass, the Yes LEAD2_S after the change: the calm has written the record by itself (required), the
                quit has nothing to hand out and leaves the file as it is. It says nothing of what a quit writes.
Not seen here: a quit before any round saw the calm (stop_all's own words); a slow or failing place; the app swept out of Recents.
"""
import datetime
import os
import re
import time

from emutest import away, places
from emutest.device import HarnessError, find
from emutest.runner import Check

ID = 'S36'
TITLE = 'quit-after-payment'
FAULTS = {'s36-quit-hands-out-nothing': 's36.record'}
STIMULI = ()
SETTLES_B = True
PAY_SAT = 300
DEBOUNCE, QUIET = 2.0, 5.0       # s: qechannelbackup.py, typed here; both are judged by the app's log of every run
LEAD_S, LEAD2_S = 3.0, 6.5       # the file is read then, the Yes follows at once
TAP_BY_S = 4.2                   # no Yes later than this after the change
WINDOW_S = (DEBOUNCE + 0.3, QUIET - 0.5)     # the quit began, by the app's log
GONE_S = 20
CHANGES = 2                      # a payment of one part to the app: the app revokes twice, the second time is the last change
QUIT = re.compile(r'channel backup: the quit: (\d+) wallets had something to hand out, (\d+) not done, ([0-9.]+) s')


def quit_lines(lines) -> list:
    """[(wallets that had something to hand out, not done, seconds)] of the app's log"""
    return [m.groups() for m in (QUIT.search(x) for x in lines) if m]


STAMP = re.compile(r'^(\d{8}T\d{6}\.\d+)Z \|')
REVOKED = re.compile(r'sending revoke_and_ack: .*ctn=(\d+)')


def stamp(line: str):
    """the time of a line of the app's log file (UTC), in seconds; None for a line without one"""
    m = STAMP.match(line)
    return None if not m else \
        datetime.datetime.strptime(m[1], '%Y%m%dT%H%M%S.%f').replace(tzinfo=datetime.timezone.utc).timestamp()


def story(lines) -> dict:
    """the app's log after the payment, in seconds since the channel's last change: {'ctn': of that change, 'quit': when the quit
    began (its line says how long it took; under the fault there is none: the daemon's stop, right after it), 'written',
    'held': the rounds that wrote the file, or found the record there}"""
    change = ctn = None
    for line in lines:
        m = REVOKED.search(line)
        if m and stamp(line) is not None:
            change, ctn = stamp(line), int(m[1])
    out = {'ctn': ctn, 'quit': None, 'written': [], 'held': []}
    for line in lines:
        t = stamp(line)
        if change is None or t is None or t < change:
            continue
        q = QUIT.search(line)
        if q or ('stop() entered' in line and out['quit'] is None):
            out['quit'] = round(t - change - (float(q[3]) if q else 0), 2)
        for word, key in (('written and read back', 'written'), ('holds it already', 'held')):
            if word in line and 'channel backup: place' in line:
                out[key].append(round(t - change, 2))
    return out


def not_waiting(told: dict, c1: int):
    """why this run's quit did not find a waiting record (then it measures nothing), or None"""
    lo, hi = WINDOW_S
    if told['ctn'] != c1:
        return f'the last change in the app\'s log is ctn {told["ctn"]}, B has {c1}'
    if told['quit'] is None or not lo <= told['quit'] <= hi:
        return f'the quit began {told["quit"]} s after the channel\'s last change, expected {lo} to {hi}'
    own = [t for t in told['written'] + told['held'] if DEBOUNCE <= t < told['quit']]
    if own or told['held']:
        return f'the calm had its own round before the quit: written at {told["written"]}, found there at {told["held"]}'
    return None


def judge_record(c0: int, c1: int, after):
    ok = c1 > c0 and after == (c1, 'clean')
    return ok, f'B\'s ctn {c0} → {c1}; after the quit the file holds {after}, expected {(c1, "clean")}'


def judge_log(found: list):
    ok = [x[:2] for x in found] == [('1', '0')]
    return ok, f'the quit in the app\'s log: {found}, expected one line: 1 wallet, 0 not done'


def judge_gone(gone):
    return gone is not None and gone <= GONE_S, f'the process gone {gone} s after the Yes, expected within {GONE_S}'


def record(ctx, name):
    return places.state_record(places.read_backup(ctx, name), ctx.stand.f1['channel_id'])


def wait_clean(ctx, name, want, bound=60):
    t0 = time.time()
    while True:
        got = record(ctx, name)
        if got == (want, 'clean'):
            return
        if time.time() - t0 > bound:
            raise HarnessError(f'{ID}: before the payment the place file holds {got}, B has ctn {want}')
        time.sleep(1)


def yes_of_the_question(ctx):
    """Back on Home → «Close Platurum?»: the item of its enabled «Yes», the dialog standing still"""
    ctx.dev.keyevent('4')
    if not ctx.wait_for(lambda its: away.CLOSE_APP in away.open_popups(its) or None, 10, step=0.3):
        raise HarnessError(f'{ID}: no «{away.CLOSE_APP}» after Back on Home')
    time.sleep(1)
    its = ctx.tree()
    yes = [i for i in find(its, text='Yes') if its[i].get('enabled', True)]
    if not yes:
        raise HarnessError(f'{ID}: «{away.CLOSE_APP}» has no enabled «Yes»')
    return its[yes[-1]]


def last_change(ctx, log: str):
    """the channel's last change by the app's log and how old it is on the device's clock, in one command: (ctn, seconds)"""
    out = ctx.dev.runas(f'grep "sending revoke_and_ack" {log} | tail -n 1; date +%s%3N').decode(errors='replace').split('\n')
    m = REVOKED.search(out[0])
    now = next((x.strip() for x in out[1:] if x.strip().isdigit()), None)
    if not m or stamp(out[0]) is None or now is None:
        return None, None
    return int(m[1]), int(now) / 1000 - stamp(out[0])


def wait_change(ctx, log: str, want: int, bound=5.0) -> float:
    """the host's time of the change that brought the app to `want`; early by the command's length at most, so an age reckoned from
    it is never too small"""
    t0, ctn = time.time(), None
    while time.time() - t0 < bound:
        asked = time.time()
        ctn, age = last_change(ctx, log)
        if ctn is not None and ctn >= want:
            return asked - age
        time.sleep(0.1)
    raise HarnessError(f'{ID}: B was told the payment passed, the app\'s log is at ctn {ctn} {bound:.0f} s later, expected {want}')


def press_yes(ctx, name, yes, changed: float, want: int, waits: bool) -> tuple:
    """the file read last, then the Yes at once: (the record, the seconds from the change to the Yes). `waits`: the record must
    not be there yet, and the Yes not be late; else it must be there"""
    time.sleep(max(0.0, changed + (LEAD_S if waits else LEAD2_S) - time.time()))
    before = record(ctx, name)
    age = round(time.time() - changed, 2)
    if waits and (before == (want, 'clean') or age > TAP_BY_S):
        raise HarnessError(f'{ID}: nothing surely waits any more {age} s after the channel\'s last change: the file holds {before}')
    if not waits and before != (want, 'clean'):
        raise HarnessError(f'{ID}: the calm has not written the record by itself {age} s after the change: the file holds {before}')
    ctx.tap_item(yes)
    return before, age


def one(ctx, name, tag, waits):
    """a payment, the Yes, the process watched to its end: (ctn before, ctn after, the record, the lines of the quit, the seconds to
    the end or None, a note)"""
    b = ctx.stand.b
    ctx.ensure_home()
    ctx.ln_gate()
    c0 = b.settled()['remote_ctn']
    wait_clean(ctx, name, c0)
    bolt11 = away.create_ln_request(ctx, PAY_SAT)
    away.back_home(ctx)
    yes = yes_of_the_question(ctx)
    pid, sizes = ctx.dev.pid(), ctx.dev.app_log_sizes()
    log = ctx.dev.app_log_name(pid)
    r = b.lnpay(bolt11, timeout=60)
    if not r.get('success'):
        raise HarnessError(f'{ID}: B could not pay the request (the stimulus): {r.get("log", [])[-1:]}')
    changed = wait_change(ctx, log, c0 + CHANGES)
    ctx.dev.stopped_pids.add(pid)                        # its end is the person's, no crash
    before, age = press_yes(ctx, name, yes, changed, c0 + CHANGES, waits)
    t0, gone, shots = time.time(), None, 0
    while time.time() - t0 < GONE_S:
        if ctx.dev.pid() != pid:
            gone = round(time.time() - t0, 1)
            break
        if shots < 4:
            ctx.dev.screenshot(os.path.join(ctx.evidence, f's36-{tag}-{shots}.png'))
            shots += 1
        time.sleep(0.2)
    time.sleep(1)
    after = record(ctx, name)
    c1 = b.settled()['remote_ctn']
    lines = ctx.dev.app_log_since(sizes)
    told = story(lines)
    why = not_waiting(told, c1) if waits else None
    if why:
        raise HarnessError(f'{ID}: this quit measures nothing: {why}')
    note = (f'since the channel\'s last change: the file {before} and the Yes at {age} s, the quit at {told["quit"]} s, written at '
            f'{told["written"]} s, found there at {told["held"]} s; the process gone {gone} s after the Yes')
    return c0, c1, after, quit_lines(lines), gone, note


def run(ctx):
    ctx.ensure_home()
    ctx.ln_gate()
    places.ensure_place(ctx)
    name = places.place_files(ctx)[0]
    c0, c1, after, found, gone, note = one(ctx, name, 'a', True)
    checks = [Check('s36.record', *judge_record(c0, c1, after)), Check('s36.log', *judge_log(found)),
              Check('s36.gone', *judge_gone(gone)), Check('s36.pass1', True, note, diagnostic=True)]
    ctx.boot()
    c0, c1, after, _found, gone, note = one(ctx, name, 'b', False)
    checks += [Check('s36.record2', *judge_record(c0, c1, after)), Check('s36.gone2', *judge_gone(gone)),
               Check('s36.pass2', True, note, diagnostic=True)]
    ctx.boot()
    return checks
