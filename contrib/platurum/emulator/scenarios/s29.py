"""S29 lnurl-pay (BR-679, track emu-lnurl; the behaviour: BR-676, its label: BR-696): a Lightning address is paid on ONE
page - whom, the service's text, the amount, a message, "Pay...", "Requesting an invoice...", "Paying...", the green outcome
and the service's answer - and CLN, never the app, says what it was paid; an LNURL-pay code whose service answers with an
invoice for ten times the amount is refused on the same page and nothing is paid.

Stand: Ф1 + CLN + the LNURL-pay service (stand/lnurlpay.py, `pemu-<run>-lnurl`; emutest/lnurlpay.py is the runner's side).
STIMULUS, no break (faults/s29-stand-ca.json, its `why`): for the scenario's time the run's CA stands at the end of the
app's own list of CAs and the device's hosts file names pemu.invalid; both are taken back at its end.
Once per session (by state): a file place, and the app opens a channel of 400 000 sat to CLN in its own window, THROUGH the
runner's relay (lnurlpay.Link, 10.0.2.2:9751), mined until CLN calls it normal. The relay lets the runner hold the payment
on its way: only so "the outcome before the end of the payment" is told by a state and not by a race.
Path 1, the address: Home -> Send -> p<nonce>@pemu.invalid typed into Recipient (adb, read back) -> "Next" -> the page; 12345
and a message with spaces typed; the relay held; "Pay..." -> "Pay lightning invoice?" Yes -> "Requesting...", "Paying...",
HOLD_S more -> the relay released -> the outcome -> "Done" -> History.
Path 2, the code: `am start -a VIEW -d lightning:lnurl1...` of m<nonce>, whose invoices are for ten times the amount; 1500
typed; "Pay..." -> Yes -> the refusal -> "Cancel".
So the address goes the person's way through Send and the code comes as from a browser or a QR scanner; the address by an
intent and the code by Send are left out: past PaymentFlow.dispatch both are the same steps (S25 pastes, S7 sends an intent).
Expected values by hand: 12 345 sat = 12 345 000 msat; the service's words as stand/lnurlpay.py makes them of the name.
Named checks, each with its fault (all of the product):
  s29.page             - the page: the typed address, the service's host, its text, "Pay..." enabled <- s29-text-lost [py];
  s29.paying           - while CLN has not been paid the page says "Requesting...", then "Paying..." and no outcome
                         <- s29-early-outcome [py];
  s29.same_page        - from Yes to the outcome no other page and no dialog <- s29-page-replaced [qml];
  s29.outcome          - "Payment succeeded" and "Done" on the page <- s29-outcome-silent [py];
  s29.reply            - the service's answer under it <- s29-reply-lost [py];
  s29.once             - no second notice of the payment, nothing over "Done", which closes the page
                         <- s29-snackbar-too [qml];
  s29.service.amount   - the service was asked once, for 12 345 000 msat <- s29-amount-lost [py];
  s29.service.comment  - it got the message, letter for letter <- s29-comment-lost [py];
  s29.cln.received     - CLN: one invoice of the address, paid, 12 345 000 msat <- s29-asks-plus-sat [py];
  s29.history          - one History row labelled with the message, "-12 345" <- s29-label-lost [py];
  s29.refused          - the wrong invoice: the page says so, "Pay..." is enabled again, no dialog
                         <- s29-refusal-silent [py];
  s29.refused.unpaid   - CLN holds that invoice unpaid <- s29-invoice-trusted [py] (both guards of the amount blinded).
Not reached after a red: `missing`. Diagnostics, proven by no fault: s29.error_line, the seconds, the retypes,
whether the stimulus was taken back. The refusal makes the core log one ERROR line (WRONG_AMOUNT_LOG): expected and counted
(s29.error_line), as S28's.
"""
import random
import re
import time

from emutest import away, lnurlpay, places, safety
from emutest.br31 import normalize
from emutest.cln import Cln
from emutest.device import PKG, HarnessError, find, subtree
from emutest.runner import Check

ID = 'S29'
TITLE = 'lnurl-pay'
FAULTS = {'s29-text-lost': 's29.page', 's29-early-outcome': 's29.paying', 's29-page-replaced': 's29.same_page',
          's29-outcome-silent': 's29.outcome', 's29-reply-lost': 's29.reply', 's29-snackbar-too': 's29.once',
          's29-amount-lost': 's29.service.amount', 's29-comment-lost': 's29.service.comment',
          's29-asks-plus-sat': 's29.cln.received', 's29-label-lost': 's29.history',
          's29-refusal-silent': 's29.refused', 's29-invoice-trusted': 's29.refused.unpaid'}
NAMED = tuple(FAULTS.values())
STIMULI = ('s29-stand-ca',)
OPEN_SAT = 400_000
LINK_PORT = 9751
ASKED, ASKED_MSAT, ASKED_ROW = '12345', '12345000', '-12 345'
WRONG_ASKED, WRONG_ASKED_MSAT, WRONG_MSAT = '1500', '1500000', 15_000_000      # ten times: stand/lnurlpay.py WRONG_TIMES
PAGE = 'LnurlPayPage'
PAY, DONE = 'Pay...', 'Done'
CONFIRM = 'Pay lightning invoice?'
REQUESTING, PAYING = 'Requesting an invoice from the recipient…', 'Paying…'
SUCCEEDED = 'Payment succeeded'
REFUSED = 'lnurl returned invoice with wrong amount'
WRONG_AMOUNT_LOG = r"_do_finalize\(\) got error: Exception\('lnurl returned invoice with wrong amount'\)$"
PHASE_BOUND = 60                 # s from Yes to «Paying…»
HOLD_S = 5.0                     # s the payment is held on its way once «Paying…» is there
GONE_S = 10.0                    # s without the page before the harness stops waiting for it
OUTCOME_BOUND = 60               # s from the release to the outcome
SILENT_GRACE = 15                # s the page gets to say it once CLN is paid
NOTICE_WATCH_S = 3.0
QUIET_S = 25.0                   # s without a new notice after the opening (the app's own pause between two: 20 s)
NOTICE_LOG = 'sending push notification to OS'
DONE_CLOSES_S = 3.0
_FORMAT_CHARS = re.compile('[\u200e\u200f\u202a-\u202e\u2066-\u2069]')
_link = []                       # the session's one relay (this file is loaded once per session)


def norm(text) -> str:
    return normalize(_FORMAT_CHARS.sub('', text or ''))


# --- what is on the screen ---
def pages(its) -> list:
    """the pages of the app's stack that are on screen: the QML types of its visible children"""
    for i, it in enumerate(its):
        if it.get('class', '').startswith('StackView_QMLTYPE'):
            return [x['class'].split('_QMLTYPE')[0] for x in subtree(its, i)
                    if x['depth'] == it['depth'] + 1 and x.get('opacity', 1) > 0.01]
    return []


def window(its) -> dict:
    """the LNURL-pay page as a person reads it (None: not there)"""
    def text(name):
        idx = find(its, name=name)
        return norm(its[idx[0]].get('text')) if idx else None
    pay = find(its, name='lnurlPay')
    reply = find(its, name='lnurlReply')
    return {'pages': pages(its), 'popups': away.open_popups(its), 'recipient': text('lnurlRecipient'),
            'provider': text('lnurlProvider'), 'description': text('lnurlDescription'),
            'status': text('lnurlStatus') or None, 'progress': text('lnurlProgressText') or None,
            'pay': norm(its[pay[0]].get('text')) if pay else None,
            'enabled': bool(pay) and bool(its[pay[0]].get('enabled', True)),
            'reply': list(dict.fromkeys(norm(x['text']) for x in subtree(its, reply[0]) if x.get('text')))
            if reply else []}


def editor(its, name):
    """the index of the text field inside the control `name`"""
    idx = find(its, name=name)
    if not idx:
        return None
    return next((j for j in range(idx[0] + 1, idx[0] + 1 + len(subtree(its, idx[0])))
                 if 'TextField' in its[j].get('class', '')), None)


def shown(it) -> str:
    return norm(it.get('displayText') or it.get('text'))


def type_into(ctx, find_field, text, same):
    """the field emptied and `text` typed through adb, read back by `same`, the keyboard put down; <= 3 typings"""
    for attempt in range(3):
        its = ctx.tree()
        i = find_field(its)
        if i is None:
            raise HarnessError(f'S29: no field to type {text!r} into')
        ctx.tap_item(its[i])
        time.sleep(1.0)
        ctx.dev.shell('input keycombination 113 29', check=False)      # Ctrl+A
        ctx.dev.keyevent('67')
        ctx.dev.keyevent('123')
        ctx.dev.shell('input keyevent ' + ' '.join(['67'] * (len(text) + 12)))
        ctx.dev.shell(f"input text '{text.replace(' ', '%s')}'")       # `input text` writes %s as a space
        time.sleep(1.0)
        its = ctx.tree()
        i = find_field(its)
        if i is not None and same(shown(its[i])):
            if attempt:
                m = ctx.measure.setdefault('S29', {})
                m['retyped'] = m.get('retyped', 0) + attempt
            ctx.dev.keyevent('4')
            time.sleep(1.0)
            return
    raise HarnessError(f'S29: {text!r} never arrived whole in 3 typings (the field shows '
                       f'{shown(its[i]) if i is not None else None!r})')


def type_amount(ctx, digits):
    type_into(ctx, lambda its: editor(its, 'lnurlAmountField'), digits, lambda t: t.replace(' ', '') == digits)


# --- once per session, by state ---
def wait_normal(cln, w1, bound, mine=False) -> int:
    t0, mined = time.time(), 0
    while time.time() - t0 < bound:
        if cln.normal_channel(w1) and cln.connected(w1):
            return mined
        if mine:
            safety.mine(1)
            mined += 1
        time.sleep(2)
    raise HarnessError(f'S29: CLN holds no normal channel with W1, connected, after {bound} s '
                       f'(states {[c.get("state") for c in cln.channels_with(w1)]}, connected {cln.connected(w1)})')


def quiet_notices(ctx, quiet=QUIET_S, bound=120.0):
    """the opening's own notices told and gone: the app tells its transactions at most every 20 s, a snackbar of 5 s over the
    bottom of any page, and a tap on it only hides it (measured, prove 1f84e98f7-20261223-113207: «Next» under the second
    «New transaction», 20 s after the first). `quiet` s without one in the app's log"""
    t0 = last = time.time()
    sizes = ctx.dev.app_log_sizes()
    while time.time() - last < quiet:
        if time.time() - t0 > bound:
            raise HarnessError(f'S29: the app was never {quiet:.0f} s without a new notice in {bound:.0f} s')
        time.sleep(2)
        now = ctx.dev.app_log_sizes()
        if any(NOTICE_LOG in line for line in ctx.dev.app_log_since(sizes)):
            last = time.time()
        sizes = now


def ensure_channel(ctx, cln, w1):
    if not _link:
        _link.append(lnurlpay.Link(cln.port, LINK_PORT))
    if not cln.channels_with(w1):
        t0 = time.time()
        places.ensure_place(ctx)
        places.open_dialog(ctx, f'{cln.node}@10.0.2.2:{LINK_PORT}', OPEN_SAT)
        places.tap_button(ctx, 'Yes')
        if not ctx.wait_for(lambda its: find(its, text='Success!'), 90):
            raise HarnessError('S29: the opening to CLN showed no «Success!»')
        places.tap_button(ctx, 'Ok')
        places.leave_page(ctx)
        away.dismiss_close_app(ctx)
        mined = wait_normal(cln, w1, 120, mine=True)
        quiet_notices(ctx)
        ctx.measure.setdefault('S29', {})['setup'] = {'seconds': round(time.time() - t0), 'mined': mined}
    wait_normal(cln, w1, 90)


# --- the steps of a payment ---
def covering(its, i) -> list:
    """the texts of other items that lie over the button `i` (a snackbar), as S25: not its own label"""
    own = set(range(i, i + 1 + len(subtree(its, i))))
    return [it['text'] for j, it in enumerate(its) if j not in own and it.get('text') and it['text'] != its[i].get('text')
            and it.get('opacity', 1) > 0.01 and over(it['rect'], its[i]['rect'])]


def press(ctx, button, what):
    """one press of the button, once nothing lies over it (<= 20 s)"""
    t0 = time.time()
    while True:
        its = ctx.tree()
        i = button(its)
        if i is None or not its[i].get('enabled', True):
            raise HarnessError(f'S29: «{what}» cannot be pressed: {window(its)}')
        if not covering(its, i):
            break
        if time.time() - t0 > 20:
            raise HarnessError(f'S29: «{what}» stays covered by {covering(its, i)}')
        time.sleep(0.5)
    ctx.tap_item(its[i])


def press_pay(ctx):
    press(ctx, lambda its: next((i for i in find(its, name='lnurlPay') if its[i].get('text') == PAY), None), PAY)
    if not ctx.wait_for(lambda its: find(its, text=CONFIRM) or CONFIRM in away.open_popups(its) or None, 15, step=0.5):
        raise HarnessError(f'S29: no «{CONFIRM}» after «{PAY}»')
    places.tap_button(ctx, 'Yes')


class Watch:
    """every look at the screen from Yes on: the progress texts in order, the pages and dialogs that are not the page's"""

    def __init__(self, ctx):
        self.ctx, self.progress, self.foreign, self.asked = ctx, [], [], True
        self.gone_since, self.last = None, None

    def look(self) -> dict:
        w = self.last = window(self.ctx.tree())
        popups = w['popups']
        if self.asked:                                # the question that was just answered fades away
            popups = [p for p in popups if CONFIRM not in p]
            self.asked = popups != w['popups']
        for x in [p for p in w['pages'] if p != PAGE] + [f'dialog «{p}»' for p in popups]:
            if x not in self.foreign:
                self.foreign.append(x)
        if PAGE in w['pages']:
            self.gone_since = None
        elif self.gone_since is None:
            self.gone_since = time.time()
            if 'no LNURL-pay page' not in self.foreign:
                self.foreign.append('no LNURL-pay page')
        if w['progress'] and w['progress'] not in self.progress:
            self.progress.append(w['progress'])
        return w

    def gone(self) -> bool:
        return self.gone_since is not None and time.time() - self.gone_since > GONE_S


def paid(inv) -> bool:
    return any(s == 'paid' for s, _ in inv)


def not_produced(callbacks) -> str:
    """'' when the service was asked once for the sum typed and answered with ten times it; else why there is no refusal to
    judge - the app asked for something else (a red). Asked rightly and no such invoice: the stand failed"""
    asked = [(r['amount'], (r['invoice'] or {}).get('msat')) for r in callbacks]
    if [a for a, _ in asked] != [WRONG_ASKED_MSAT]:
        return f'not reached: the service was asked {asked}, not once for {WRONG_ASKED_MSAT} msat'
    if asked != [(WRONG_ASKED_MSAT, WRONG_MSAT)]:
        raise HarnessError(f'S29: the service made no wrong invoice: {callbacks}')
    return ''


def other_notices(its) -> int:
    """the items reading «Payment succeeded» outside the page's own status (BR-656, as S25)"""
    own = {j for i in find(its, name='lnurlStatus') for j in range(i, i + 1 + len(subtree(its, i)))}
    return len([i for i in find(its, text=SUCCEEDED) if i not in own])


def over(a, b) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def one_notice(ctx) -> dict:
    """the page after its outcome, NOTICE_WATCH_S long: the most other notices at once, the texts over «Done»; then «Done»"""
    most, covered, button, t0 = 0, [], None, time.time()
    while time.time() - t0 < NOTICE_WATCH_S:
        its = ctx.tree()
        most = max(most, other_notices(its))
        idx = [i for i in find(its, name='lnurlPay') if its[i].get('text') == DONE]
        if idx:
            button = its[idx[0]]
            covered += [it['text'] for it in its if it.get('text') and it['text'] != DONE and it['text'] not in covered
                        and over(it['rect'], button['rect'])]
        time.sleep(0.3)
    if button is None:
        return {'notices': most, 'over_done': covered, 'closed': False}
    ctx.tap_item(button)
    closed = ctx.wait_for(lambda its: PAGE not in pages(its) or None, DONE_CLOSES_S, step=0.3)
    return {'notices': most, 'over_done': covered, 'closed': bool(closed)}


def rows(its) -> list:
    """the History rows on screen, each as its texts"""
    return [list(dict.fromkeys(norm(x['text']) for x in subtree(its, i) if x.get('text')))
            for i in find(its, cls='M3HistoryDelegate')]


class Run:
    def __init__(self, ctx, cln, service):
        self.ctx, self.cln, self.service = ctx, cln, service
        self.got, self.m = {}, ctx.measure.setdefault('S29', {})

    def judge(self, cid, ok, message, kind='assert'):
        c = Check(cid, bool(ok), '' if ok else message, kind=kind)
        if not ok:
            c.evidence = self.ctx.save_evidence(cid.replace('.', '-'))
        self.got[cid] = c

    def checks(self, why='not reached') -> list:
        return [self.got.get(cid) or Check(cid, False, why, kind='missing') for cid in NAMED]

    # --- path 1: the address, paid ---
    def paid_address(self, name, message):
        ctx, link = self.ctx, _link[0]
        address = self.service.address(name)
        ctx.ensure_home()
        its = ctx.tree()
        ctx.tap_item(its[find(its, name='homeSend')[0]])

        def recipient(its):
            return next((i for i, it in enumerate(its) if 'TextArea' in it.get('class', '')
                         and it.get('placeholderText') == 'Recipient'), None)
        if not ctx.wait_for(lambda its: recipient(its) is not None, 20):
            raise HarnessError('S29: no Recipient field after Send')
        type_into(ctx, recipient, address, lambda t: t == address)
        press(ctx, lambda its: (places.buttons(its, 'Next') or [None])[-1], 'Next')
        opened = ctx.wait_for(lambda its: PAGE in pages(its) and find(its, name='lnurlPay') or None, 30)
        time.sleep(1.0)
        w = window(ctx.tree())
        want = {'recipient': address, 'provider': self.service.host, 'description': f'xqz {name}', 'pay': PAY,
                'enabled': True}
        self.judge('s29.page', {k: w[k] for k in want} == want, f'after «Next» expected the page with {want}, got {w}')
        if not opened:
            return
        type_amount(ctx, ASKED)
        type_into(ctx, lambda its: editor(its, 'lnurlComment'), message, lambda t: t == message)
        link.hold()
        try:
            press_pay(ctx)
            watch, t0 = Watch(ctx), time.time()
            w = watch.look()
            while w['progress'] != PAYING and not w['status'] and not watch.gone() and time.time() - t0 < PHASE_BOUND:
                time.sleep(0.3)
                w = watch.look()
            self.m.setdefault('paying_after_s', []).append(round(time.time() - t0, 1))
            seen, t1 = [w['status']], time.time()
            while time.time() - t1 < HOLD_S:
                time.sleep(0.5)
                seen.append(watch.look()['status'])
            held = lnurlpay.invoices(self.cln, name)
            if paid(held):
                raise HarnessError(f'S29: CLN was paid through the held relay: {held}')
            if watch.gone_since is None:
                early = [s for s in dict.fromkeys(seen) if s]
                self.judge('s29.paying', watch.progress == [REQUESTING, PAYING] and not early and watch.last['pay'] is None,
                           f'the payment held on its way (CLN: {held}): expected «{REQUESTING}», then «{PAYING}», no outcome '
                           f'and no button; got {watch.progress}, the outcome {early}, the button {watch.last["pay"]!r}')
        finally:
            link.release()
        t2, paid_at = time.time(), None
        while time.time() - t2 < OUTCOME_BOUND:
            w = watch.look()
            if w['status'] and w['pay'] or watch.gone():
                break
            if paid_at is None and paid(lnurlpay.invoices(self.cln, name)):
                paid_at = time.time()
            if paid_at is not None and time.time() - paid_at > SILENT_GRACE:
                break
            time.sleep(0.4)
        self.m.setdefault('outcome_after_release_s', []).append(round(time.time() - t2, 1))
        self.judge('s29.same_page', watch.foreign == [],
                   f'from «Yes» to the outcome expected the LNURL-pay page alone, saw also {watch.foreign}')
        if PAGE in w['pages']:
            self.judge('s29.outcome', (w['status'], w['pay'], w['popups']) == (SUCCEEDED, DONE, []),
                       f'expected «{SUCCEEDED}» with «{DONE}» and no dialog, got {w}')
            if w['status'] == SUCCEEDED:
                want = [f'Message from {self.service.host}', f'xqz ok {name}']
                self.judge('s29.reply', all(t in w['reply'] for t in want),
                           f'expected the service\'s answer {want} under the outcome, got {w["reply"]}')
                one = one_notice(ctx)
                self.judge('s29.once', one == {'notices': 0, 'over_done': [], 'closed': True},
                           f'expected the page\'s outcome as the one notice and «{DONE}» free and closing the page, got {one}')
        asked = self.service.callbacks(name)
        self.judge('s29.service.amount', [r['amount'] for r in asked] == [ASKED_MSAT],
                   f'expected one request of {ASKED_MSAT} msat, the service got {[r["amount"] for r in asked]}')
        self.judge('s29.service.comment', [r['comment'] for r in asked] == [message],
                   f'expected the message {message!r} once, the service got {[r["comment"] for r in asked]}')
        inv, t3 = lnurlpay.invoices(self.cln, name), time.time()
        while not paid(inv) and time.time() - t3 < 15:
            time.sleep(1)
            inv = lnurlpay.invoices(self.cln, name)
        self.judge('s29.cln.received', inv == [('paid', int(ASKED_MSAT))],
                   f'expected CLN to hold one invoice of the address, paid, {ASKED_MSAT} msat; it holds {inv}')
        self.leave()
        places.nav(ctx, 'History')
        ctx.wait_for(lambda its: [r for r in rows(its) if message in r] or None, 15)
        listed = rows(ctx.tree())
        ours = [r for r in listed if message in r]
        self.judge('s29.history', len(ours) == 1 and ASKED_ROW in ours[0],
                   f'expected one row labelled {message!r} with «{ASKED_ROW}», got {ours or listed[:2]}')
        places.nav(ctx, 'Wallet')

    # --- path 2: the code whose invoice is for another amount ---
    def refused_code(self, name):
        ctx = self.ctx
        ctx.ensure_home()
        ctx.dev.shell(f"am start -a android.intent.action.VIEW -d 'lightning:{self.service.lnurl(name)}' {PKG}")
        if not ctx.wait_for(lambda its: PAGE in pages(its) and find(its, name='lnurlPay') or None, 30):
            self.judge('s29.refused', False, 'no LNURL-pay page after the intent of the code', kind='missing')
            return
        time.sleep(1.0)
        type_amount(ctx, WRONG_ASKED)
        press_pay(ctx)
        watch, t0 = Watch(ctx), time.time()
        w = watch.look()
        while time.time() - t0 < OUTCOME_BOUND and not watch.gone():
            if watch.progress and w['pay']:
                break
            time.sleep(0.4)
            w = watch.look()
        time.sleep(2.0)                               # a dialog told besides the page would be there by now
        w = watch.look()
        why = not_produced(self.service.callbacks(name))
        if why:
            self.judge('s29.refused', False, why, kind='missing')
            self.leave()
            return
        self.judge('s29.refused', (w['status'], w['pay'], w['enabled'], watch.foreign) == (REFUSED, PAY, True, []),
                   f'an invoice for ten times the amount: expected «{REFUSED}» on the page with «{PAY}» enabled and nothing '
                   f'else, got {w}, besides the page {watch.foreign}')
        time.sleep(3.0)
        inv = lnurlpay.invoices(self.cln, name)
        self.judge('s29.refused.unpaid', inv == [('unpaid', None)],
                   f'expected CLN to hold the wrong invoice unpaid, it holds {inv}')
        self.leave()

    def leave(self):
        its = self.ctx.tree()
        for name, label in (('lnurlPay', DONE), ('lnurlCancel', 'Cancel')):
            idx = [i for i in find(its, name=name) if its[i].get('text') == label]
            if idx:
                self.ctx.tap_item(its[idx[0]])
                time.sleep(1.5)
                break
        away.back_home(self.ctx)


def run(ctx):
    ctx.options['expect_log'] = [WRONG_AMOUNT_LOG] + list(ctx.options.get('expect_log') or [])
    cln = Cln(ctx.stand.dir)
    service = lnurlpay.Service(ctx.stand.dir)
    cln.wait_up()
    service.wait_up()
    ctx.ensure_home()
    bundle = ctx.faults[STIMULI[0]]['harness']['ca_append']
    shipped = lnurlpay.reach(ctx, service, bundle)
    r = Run(ctx, cln, service)
    try:
        ensure_channel(ctx, cln, ctx.stand.f1['w1_node'])
        # digits and spaces only: letters through `adb input text` may arrive scrambled (BR-59)
        nonce = f'{random.randrange(10 ** 9):09d}'
        r.paid_address(f'p{nonce}', f'29 {nonce[:4]} {nonce[4:]}')
        r.refused_code(f'm{nonce}')
        n = sum(bool(re.search(WRONG_AMOUNT_LOG, line)) for line in ctx.dev.app_log_since(ctx.log_sizes))
        return r.checks() + [Check('s29.error_line', n == 1, f'{n} ERROR line(s) of the refusal in the app\'s log, by '
                                                             f'design one', diagnostic=True)]
    finally:
        if len(r.got) < len(NAMED) or not all(c.ok for c in r.got.values()):
            ctx.write_text(f's29-cln-log-{ctx.evidence_n}.txt', cln.log_tail())
        ctx.measure.setdefault('S29', {}).setdefault('taken_back', []).append(lnurlpay.unreach(ctx, service, bundle, shipped))
