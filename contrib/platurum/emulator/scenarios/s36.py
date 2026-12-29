"""S36 quit-after-payment (BR-819; BR-794): the person leaves by Back → «Close Platurum?» → Yes right after a payment, while the
calm record of the channel still waits to be written (5 s of rest): the quit writes it.

Stand Ф1, a written file place whose record is B's ctn. The question is opened BEFORE B pays, so that the time from B's settled
payment to the Yes is this scenario's: LEAD_S. The file, read just before the Yes, must not hold (B's ctn, clean) — the waiting is
produced, else a harness error. Then the process is watched to its end, and the app is started again: nothing is left closed.
Expected values: B's `remote_ctn` (its count of the app's commitments); the file read by the decoder pinned to v1.0.3.
Named checks:
  s36.record  ← fault s36-quit-hands-out-nothing [py] (QEChannelBackup.stop_all: the quit hands out nothing): once the process
                is gone the file holds (B's ctn, clean);
  s36.log     — the app's log: one wallet had something to hand out, none was left (red under the fault too);
  s36.gone    — the process is gone within GONE_S of the Yes (Android's «not responding» is the detector `anr`);
  s36.record2, s36.gone2 — a second pass, the Yes LEAD2_S after the payment: the writing is on its way or just over.
Not seen here: a quit in the pause right after the last event, before any round saw it (stop_all's own words); a slow or failing
place; the app swept out of Recents.
"""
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
LEAD_S, LEAD2_S = 3.0, 6.0
GONE_S = 20
QUIT = re.compile(r'channel backup: the quit: (\d+) wallets had something to hand out, (\d+) not done, ([0-9.]+) s')


def quit_lines(lines) -> list:
    """[(wallets that had something to hand out, not done, seconds)] of the app's log"""
    return [m.groups() for m in (QUIT.search(x) for x in lines) if m]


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


def one(ctx, name, lead, tag, must_wait):
    """a payment, the Yes `lead` s after it, the process watched to its end: (ctn before, ctn after, the record, the log's lines,
    the seconds to the end or None, a note)"""
    b = ctx.stand.b
    ctx.ensure_home()
    ctx.ln_gate()
    c0 = b.settled()['remote_ctn']
    wait_clean(ctx, name, c0)
    bolt11 = away.create_ln_request(ctx, PAY_SAT)
    away.back_home(ctx)
    yes = yes_of_the_question(ctx)
    pid, sizes = ctx.dev.pid(), ctx.dev.app_log_sizes()
    r = b.lnpay(bolt11, timeout=60)
    if not r.get('success'):
        raise HarnessError(f'{ID}: B could not pay the request (the stimulus): {r.get("log", [])[-1:]}')
    c1 = b.settled()['remote_ctn']
    t_paid = time.time()
    before = record(ctx, name) if must_wait else None
    time.sleep(max(0.0, lead - (time.time() - t_paid)))
    ctx.dev.stopped_pids.add(pid)                        # its end is the person's, no crash
    tapped = round(time.time() - t_paid, 1)
    if must_wait and before == (c1, 'clean'):
        raise HarnessError(f'{ID}: nothing waited any more {tapped} s after the payment: the file held {before} already')
    ctx.tap_item(yes)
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
    found = quit_lines(ctx.dev.app_log_since(sizes))
    note = f'the file before the Yes {before}, the Yes {tapped} s after the payment, the process gone after {gone} s; {found}'
    return c0, c1, after, found, gone, note


def run(ctx):
    ctx.ensure_home()
    ctx.ln_gate()
    places.ensure_place(ctx)
    name = places.place_files(ctx)[0]
    c0, c1, after, found, gone, note = one(ctx, name, LEAD_S, 'a', True)
    checks = [Check('s36.record', *judge_record(c0, c1, after)), Check('s36.log', *judge_log(found)),
              Check('s36.gone', *judge_gone(gone)), Check('s36.pass1', True, note, diagnostic=True)]
    ctx.boot()
    c0, c1, after, _found, gone, note = one(ctx, name, LEAD2_S, 'b', False)
    checks += [Check('s36.record2', *judge_record(c0, c1, after)), Check('s36.gone2', *judge_gone(gone)),
               Check('s36.pass2', True, note, diagnostic=True)]
    ctx.boot()
    return checks
