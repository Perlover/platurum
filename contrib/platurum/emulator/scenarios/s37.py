"""S37 request-create-paid (inventory §4 Б, P1, row ln-request-create-paid; BR-820): the person makes a Lightning request, keeps
its page open and is paid: the page itself becomes the details of the payment, and the money is on Home.

Stand Ф1, the live gate first. Path: Receive → 10000 → Lightning → the request page (its QR tapped: the bolt11 as text, handed
to B); nothing is touched any more; B `lnpay` → the page. Then ONE Back: the details took the place of the request page, so
Home is under them.
Expected values: 10 000 is what the harness typed; B's side of the channel, read settled, is less by exactly that (a direct
channel, no fee).
Named checks:
  s37.page ← fault s37-page-stays [qml] (ReceivePage.qml tells nobody that its request is paid: the page keeps its QR);
             within PAGE_S of B's success: «Amount received», right after it the figure «10 000», and no QR;
  s37.home ← fault s37-home-stale [qml] (HomeTab.qml keeps the first Lightning balance it read): Home's Lightning balance is
             the one before + 10 000;
  s37.b    — B paid, its side −10 000 (no fault of its own: the judge's cells).
S8 closes the page before the payment; this row is the page that stays.
Not seen here: a payment that comes while another app is in front (S9), an on-chain request, the QR's own picture.
"""
import time

from emutest import away, br31, daily
from emutest.device import HarnessError, find
from emutest.runner import Check

ID = 'S37'
TITLE = 'request-create-paid'
FAULTS = {'s37-page-stays': 's37.page', 's37-home-stale': 's37.home'}
STIMULI = ()
SETTLES_B = True
SAT = 10_000
PAGE_S = 30
RECEIVED = 'Amount received'


def judge_page(texts: list, qr: bool):
    """texts: the window's words in their order; qr: a request's QR is still on it"""
    at = texts.index(RECEIVED) if RECEIVED in texts else None
    figure = texts[at + 1] if at is not None and at + 1 < len(texts) else None
    bad = []
    if at is None:
        bad.append(f'no «{RECEIVED}» {PAGE_S} s after B paid')
    elif figure != '10 000':
        bad.append(f'under «{RECEIVED}» stands {figure!r}, expected «10 000»')
    if qr:
        bad.append('the QR of the request is still there')
    return not bad, '; '.join(bad) + (f' (the window: {texts[:25]})' if bad else '')


def judge_home(before: int, after):
    ok = after is not None and after - before == SAT
    return ok, f'Home\'s Lightning balance {before} → {after}, expected +{SAT}'


def judge_b(success, before: int, after: int):
    ok = success is True and before - after == SAT
    return ok, f'B\'s lnpay: success={success}, its side {before} → {after}, expected −{SAT}'


def run(ctx):
    b = ctx.stand.b
    ctx.ensure_home()
    ctx.ln_gate()
    home0 = daily.still(ctx, daily.lightning)
    b0 = b.balance_sat()
    bolt11 = away.create_ln_request(ctx, SAT)
    its = ctx.tree()
    if RECEIVED in daily.shown(its) or not find(its, cls='M3QRImage'):
        raise HarnessError(f'{ID}: before the payment the window is not the request page: {daily.shown(its)[:25]}')
    paid = b.lnpay(bolt11, timeout=60).get('success')
    t0 = time.time()
    became = ctx.wait_for(lambda its: RECEIVED in daily.shown(its) or None, PAGE_S, step=0.5)
    took = round(time.time() - t0, 1)
    if became:
        time.sleep(1)                 # the transition between the two pages over
    its = ctx.tree()
    texts = daily.shown(its)
    ok, msg = judge_page(texts, bool(find(its, cls='M3QRImage')))
    page = Check('s37.page', ok, msg)
    if not ok:
        page.evidence = ctx.save_evidence('s37-page')
    b1 = b.balance_sat()
    ctx.dev.keyevent('4')
    one_back = bool(ctx.wait_for(lambda its: find(its, name='homePartLightning') or None, 10, step=0.5))
    if not one_back:
        away.back_home(ctx)
    ok, msg = judge_home(home0, daily.wait_value(ctx, daily.lightning, home0 + SAT))
    home = Check('s37.home', ok, msg)
    if not ok:
        home.evidence = ctx.save_evidence('s37-home')
    return [page, home, Check('s37.b', *judge_b(paid, b0, b1)),
            Check('s37.one_back', one_back, 'Home after one Back' if one_back else 'Home not there after one Back',
                  diagnostic=True),
            Check('s37.seconds', True, f'the page {took} s after B\'s success, {br31.format_sat(home0)} before',
                  diagnostic=True)]
