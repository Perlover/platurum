"""S40 process-death-restore (inventory §4, P1, row process-death-restore; critic §2j; BR-820): Android ends the process of the app
in the background; the person comes back through Recents and has everything as it was.

Stand Ф1 + Ф6 (six channels). Home's two balances and the rows of the Channels tab read, B's channel read settled; HOME; no payment
held; `am kill` (what Android does to a cached process: its saved state stays, unlike a force-stop) until the process is gone;
Recents → the app's card → the same task, another process → «Open Wallet», the password → the same reads again. Then the app makes a
request and B pays it.
Expected values: the reads of before the death, and B's `list_channels`; 700 is what the harness typed.
Named checks:
  s40.as_before ← fault s40-channel-forgotten [py] (LNWallet leaves out one channel it stored; laid over the RUNNING app, so only the
                  process that comes back runs it — critic §2j): both balances and every channel's row as before, B's channel OPEN
                  with the same sides;
  s40.paid      — B's payment passes, its side −700 (no fault of its own: the judge's cells).
Premises, else a harness error: all six channels «Open» before the death; the process ended while in the background; the app came back in front by a tap on Recents, under
another pid. Not seen here: a page or a typed text open at the death, a payment on its way, a phone that ends the app for its battery.
"""
import time

from emutest import away, daily, safety
from emutest.device import PKG, HarnessError, find
from emutest.runner import Check, DialogGone

ID = 'S40'
TITLE = 'process-death-restore'
BOOTS = True                # the overlay is laid over the running app: the process of before the death does not run it
FAULTS = {'s40-channel-forgotten': 's40.as_before'}
STIMULI = ()
SETTLES_B = True
SAT = 700
KILL_S = 60
BACK_S = 90


def judge_as_before(before: dict, after: dict):
    bad = [f'{k}: {before[k]!r} → {after.get(k)!r}' for k in before if after.get(k) != before[k]]
    return not bad, '; '.join(bad)


def judge_paid(success, before: int, after: int):
    return success is True and before - after == SAT, \
        f'B\'s lnpay: success={success}, its side {before} → {after}, expected −{SAT}'


def b_side(ctx) -> tuple:
    c = ctx.stand.b.settled()
    return c['state'], int(c['local_balance']), int(c['remote_balance'])


def read(ctx) -> dict:
    return {'onchain': daily.still(ctx, daily.onchain), 'lightning': daily.still(ctx, daily.lightning),
            'channels': daily.channel_rows(ctx), 'b': b_side(ctx)}


def all_open(rows: list, count: int) -> bool:
    """every channel of the stand in the list, each «Open» (a row says its peer's state instead when that is not good)"""
    return len(rows) == count and all('Open' in r.split(' | ') for r in rows)


def wait_all_open(ctx, bound=BACK_S):
    """the premise of «as before»: B's channel and one of each Ci, all «Open»"""
    count, t0 = 1 + len(ctx.stand.f6), time.time()
    while True:
        rows = daily.channel_rows(ctx, count)
        if all_open(rows, count):
            return
        if time.time() - t0 > bound:
            raise HarnessError(f'{ID}: before the death not all {count} channels are «Open» in {bound:.0f} s: {rows}')
        time.sleep(3)


def read_until(ctx, want: dict, bound=BACK_S) -> dict:
    """the reads once they are `want`, else the last ones at the bound (the peers come back one after another)"""
    t0 = time.time()
    while True:
        got = read(ctx)
        if got == want or time.time() - t0 > bound:
            return got
        time.sleep(3)


def in_front(ctx) -> str:
    return safety.resumed_activity(ctx.dev.shell('dumpsys activity activities', check=False)) or ''


def die_in_background(ctx) -> dict:
    """HOME, then `am kill` until the process is gone: it ends a cached process only"""
    pid = ctx.dev.pid()
    ctx.dev.keyevent('3')
    t0 = time.time()
    while in_front(ctx).startswith(PKG + '/'):
        if time.time() - t0 > 15:
            raise HarnessError(f'{ID}: the app still in front 15 s after HOME')
        time.sleep(0.5)
    away.wait_no_hold(ctx)
    time.sleep(3)
    ctx.dev.stopped_pids.update(ctx.dev.pids())
    t0 = time.time()
    while ctx.dev.pid() is not None:
        if time.time() - t0 > KILL_S:
            raise HarnessError(f'{ID}: `am kill` did not end the app in the background in {KILL_S} s ({away.process(ctx)})')
        ctx.dev.shell(f'am kill {PKG}', check=False)
        time.sleep(1)
    return {'pid': pid, 'killed_s': round(time.time() - t0, 1)}


def through_recents(ctx, old: int) -> int:
    """the Recents screen, its middle card (the app left last) tapped: the new pid"""
    ctx.dev.keyevent('187')
    time.sleep(3)
    if in_front(ctx).startswith(PKG + '/') or ctx.dev.pid() is not None:
        raise HarnessError(f'{ID}: the app is back before its card was tapped')
    ctx.dev.tap(540, 1100)
    t0 = time.time()
    while time.time() - t0 < 30:
        pid = ctx.dev.pid()
        if pid and in_front(ctx).startswith(PKG + '/'):
            if pid == old:
                raise HarnessError(f'{ID}: the process {old} is the one of before')
            return pid
        time.sleep(0.5)
    ctx.dev.screenshot(ctx.evidence + '/s40-recents.png')
    raise HarnessError(f'{ID}: the app did not come back from Recents (in front: {in_front(ctx)})')


def unlock(ctx):
    ctx.probe.wait_ready()
    if not ctx.wait_for(lambda its: find(its, text='Open Wallet') or find(its, text='Not loaded') or None, 90):
        raise HarnessError(f'{ID}: neither the «Open Wallet» dialog nor the wallet list after the return')
    try:
        ctx._unlock(None)
    except DialogGone:
        ctx._unlock(None)


def run(ctx):
    b = ctx.stand.b
    ctx.ensure_home()
    ctx.ln_gate()
    wait_all_open(ctx)
    before = read(ctx)
    py = [ctx.faults[f]['target'] for f in ctx.options.get('overlaid', []) if ctx.faults[f]['layer'] == 'py']
    died = die_in_background(ctx)
    if py:
        ctx.dev.wipe_caches(py)
    pid = through_recents(ctx, died['pid'])
    unlock(ctx)
    if ctx.dev.pid() != pid:
        raise HarnessError(f'{ID}: the process {pid} did not live to the unlock')
    after = read_until(ctx, before)
    same = Check('s40.as_before', *judge_as_before(before, after))
    if not same.ok:
        same.evidence = ctx.save_evidence('s40-after')
    ctx.ln_gate()
    side = b.balance_sat()
    bolt11 = away.create_ln_request(ctx, SAT)
    success = b.lnpay(bolt11, timeout=60).get('success')
    paid = Check('s40.paid', *judge_paid(success, side, b.balance_sat()))
    if not paid.ok:
        paid.evidence = ctx.save_evidence('s40-paid')
    away.back_home(ctx)
    return [same, paid, Check('s40.process', True, f'{died["pid"]} → {pid}, ended {died["killed_s"]} s after the first `am kill`; '
                              f'{len(before["channels"])} channels', diagnostic=True)]
