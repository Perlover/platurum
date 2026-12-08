"""S7 ln-pay-fixed-amount (inventory §4 Б, P1; brief acceptance 1–3; critic §2a, §2k): a Lightning invoice with an
amount, delivered by an intent, is paid by Pay — and B, the payee, is paid exactly that amount.

Stand Ф1: the channel W1–B (B's side 500 000 sat at the hand-over). The live gate first (plan v2 D4'(c)): the app holds
a live channel with B, else a harness error — never a baseline red.
Path: B `add_request 0.0005 --lightning` → `am start -a VIEW -d lightning:<bolt11>` (inventory §2.5 rule 1: payment
data by intent, never typed) → the invoice page → Pay → (a confirmation, if any) → B's request status.
Expected values from B only (D4): the request B made is «Paid» (status 3, REF's invoices.py), and B's side of the
channel, read settled (D4'(d), E13), is the side before + 50 000 exactly — the amount the stand asked for.
Named checks (D3): s7.b.paid ← fault s7-dopay-noop [qml] (PaymentFlow.qml `doPay`: «About to pay» logged, nothing
paid). B answering «unpaid» is an assertion (D13); B not answering is a timeout.
s7.no_modal ← fault s7-close-app-left [harness] (the harness presses Back on Home before the intent and leaves
«Close Platurum?» open): no popup is open over the invoice page when Pay... is pressed. ONE press, never repeated
(BR-467, track keyboard-tap-104: the press S7 lost after S6 was taken by a «Close Platurum?» the harness had left open
— the press outside a modal dialog only closes it; the re-press of 06.12 hid that, and is gone).
Diagnostics: the page's «Amount to send» shows «50 000»; W1's Lightning side (B's remote side) after;
s7.press_answered — PaymentFlow.doPay's first line («About to pay lightning invoice») logged within 6 s of the press.
"""
import time

from emutest import br31
from emutest.away import CLOSE_APP, back_home, open_popups, texts
from emutest.device import PKG, HarnessError, find
from emutest.peer import PR_PAID, OracleTimeout
from emutest.runner import Check

ID = 'S7'
TITLE = 'ln-pay-fixed-amount'
FAULTS = {'s7-dopay-noop': 's7.b.paid', 's7-close-app-left': 's7.no_modal'}
STIMULI = ()
SETTLES_B = True
AMOUNT_SAT = 50_000
AMOUNT_BTC = '0.0005'
MEMO = 's7 xqz'      # BR-462 F1: no BIP39 word (a seed word on a screen is a verdict error; «coffee» is one)
WAIT_PAID_S = 30


def pay_enabled(its):
    return [i for i in find(its, text='Pay...') if its[i].get('enabled', True)]


def overlaps(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def covering(its, rect):
    """texts over the button that are not its own (the app's in-app notification, «New transaction: sent …» after S6 in a
    smoke, can lie there for a few seconds): waited out before a press"""
    return [it.get('text') for it in its if it.get('text') and it.get('text') != 'Pay...' and overlaps(it['rect'], rect)]


ABOUT_TO_PAY = 'About to pay lightning invoice'   # PaymentFlow.doPay's console.log, kept by the fault (it removes the call)


def about_to_pay(ctx) -> int:
    return sum(ABOUT_TO_PAY in line for line in ctx.dev.app_log(ctx.dev.pid() or 0))


def press_pay(ctx, answer_s=6):
    """the page's Pay... pressed ONCE, when its place is still and no other text covers it (the app's in-app
    notification «New transaction: sent …» can lie there for a few seconds after S6 in a smoke); returns (the popups
    open over the window just before the press, whether the app logged «About to pay lightning invoice» within
    `answer_s` — PaymentFlow.doPay's first line, written under the fault s7-dopay-noop too: a diagnostic, never an
    expected value)"""
    rect, its = None, ctx.tree()
    for _ in range(20):
        its = ctx.tree()
        idx = pay_enabled(its)
        if not idx:
            raise HarnessError('S7: no enabled Pay... on the invoice page')
        if its[idx[-1]]['rect'] == rect:
            break
        rect = its[idx[-1]]['rect']
        time.sleep(0.5)
    for _ in range(40):
        if not covering(its, rect):
            break
        time.sleep(0.5)
        its = ctx.tree()
    else:
        raise HarnessError(f'S7: Pay... stays covered by {covering(its, rect)}')
    popups = open_popups(its)
    before = about_to_pay(ctx)
    ctx.tap_item(its[pay_enabled(its)[-1]])
    for _ in range(answer_s):
        time.sleep(1.0)
        if about_to_pay(ctx) > before:
            return popups, True
    return popups, False


def judge_no_modal(popups) -> Check:
    """the popups open over the invoice page when Pay... was pressed: none"""
    ok = popups == []
    return Check('s7.no_modal', ok, '' if ok else f'expected no popup over the invoice page at the press; open: {popups}')


def leave_close_app_open(ctx):
    """the fault s7-close-app-left: Back on Home opens «Close Platurum?», left open (the state S6's Back left, BR-467)"""
    ctx.dev.keyevent('4')
    if not ctx.wait_for(lambda its: CLOSE_APP in open_popups(its) or None, 10, step=0.5):
        raise HarnessError(f'S7 (fault): Back on Home did not open «{CLOSE_APP}»')


def judge(status, before, after) -> Check:
    """B's request status and B's side of the channel before and after, both read settled"""
    ok = status == PR_PAID and after - before == AMOUNT_SAT
    return Check('s7.b.paid', ok, '' if ok else
                 f'expected B\'s request «Paid» (status {PR_PAID}) and B\'s side +{AMOUNT_SAT} sat; got status '
                 f'{status}, B\'s side {before} → {after} ({after - before:+d})')


def run(ctx):
    b = ctx.stand.b
    ctx.ensure_home()
    ctx.ln_gate()
    if ctx.options.get('close_app') == 'left':
        leave_close_app_open(ctx)
    before = b.balance_sat()
    req = b.add_request(AMOUNT_BTC, memo=MEMO)
    bolt11, key = req['lightning_invoice'], req['request_id']
    ctx.dev.shell(f"am start -a android.intent.action.VIEW -d 'lightning:{bolt11}' {PKG}")
    page = ctx.wait_for(lambda its: find(its, text='Amount to send') and find(its, text='Pay...'), 30)
    if not page:
        raise HarnessError('S7: no invoice page with «Amount to send» and «Pay...» after the intent')
    shown = [br31.normalize(t) for t in texts(ctx.tree())]
    checks = [Check('s7.page.amount', br31.format_sat(AMOUNT_SAT) in shown,
                    '' if br31.format_sat(AMOUNT_SAT) in shown else f'no «50 000» on the invoice page: {shown[:40]}',
                    diagnostic=True)]
    popups, answered = press_pay(ctx)
    c = judge_no_modal(popups)
    if not c.ok:
        c.evidence = ctx.save_evidence('s7-modal')
    checks.append(c)
    checks.append(Check('s7.press_answered', answered, '' if answered else
                        'no «About to pay lightning invoice» within 6 s of the one press', diagnostic=True))
    # a confirmation on some builds: «Pay» / «Yes» / «OK» within a few seconds, else none
    for label in ('Pay', 'Yes', 'OK'):
        its = ctx.tree()
        if CLOSE_APP in open_popups(its):
            break                               # never its «Yes»: that closes the app
        idx = [i for i in find(its, text=label) if its[i].get('enabled', True)]
        if idx:
            ctx.tap_item(its[idx[-1]])
            break
    status = None
    t0 = time.time()
    while time.time() - t0 < WAIT_PAID_S:
        status = b.request(key)['status']
        if status == PR_PAID:
            break
        time.sleep(1)
    try:
        after = b.balance_sat()
    except OracleTimeout as e:
        checks.insert(0, Check('s7.b.paid', False, f'B did not settle: {e}', kind='timeout'))
        return checks
    c = judge(status, before, after)
    if not c.ok:
        c.evidence = ctx.save_evidence('s7-invoice')
    checks.insert(0, c)
    remote = b.settled()['remote_balance']
    checks.append(Check('s7.w1.side_after', True, f'W1\'s side by B: {remote} sat', diagnostic=True))
    back_home(ctx)
    return checks
