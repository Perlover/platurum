"""S25 bolt12-offer-pay (BR-632, track emu-offer; review B of bolt12-offer F4 and re-review A N3): a BOLT12 offer pasted
on the Send page opens the offer window with the real OfferPay object, «Pay» pays it, and the recipient — CLN, never the
app — says it received exactly the offer's amount; an offer without an amount carried by a BIP21 URI opens with the URI's
amount in the field.

Stand Ф1 + CLN (stand.sh `pemu-<run>-cln`, REF's pinned CLN_IMAGE; emutest/cln.py). Once per session (by state, not by a
flag): C1–C5 stopped by their RPC (Ф6's peers relay no onion message, and each one tried first eats 10 s of the request's
60: six of them ahead of CLN would leave it none — onion_message.py request_with_reply, step 1; B stays and is tried at
most once), a file place made if none (S10's steps), and the app opens a channel of 400 000 sat to CLN through its own
opening window (S11's steps: CLN's connect string typed, Connect, the amount, «Open Channel...», Yes, «Success!»), mined
until CLN calls it CHANNELD_NORMAL. Every run then waits until CLN lists W1 connected with that channel normal.
Path: CLN `offer amount=10000000msat` (a description new per run) → Home → Send → the offer typed into the Recipient field
(letters and digits through `adb input text`, read back, ≤ 3 typings), select-all and copy by keys (Ctrl+A, then Ctrl+C;
else the COPY key), the field emptied, «Paste» → the offer window (objectName offerPay) → «Pay...» → «Pay lightning
invoice?» Yes → the page's outcome; then CLN `offer amount=any` → `am start -a VIEW -d 'bitcoin:?amount=0.000025&lno=…'`
→ the window of that offer → «Cancel».
Expected values by hand: the offer's amount 10 000 sat (BR-31's form «10 000», the stand's unit sat: «10 000 sat»);
0.000025 BTC = 2 500 sat, the field's text in sat holds the digits «2500» (spaces of any kind aside); CLN's view: exactly
one invoice of the offer «paid» with 10 000 000 msat received; the page's outcome «Payment succeeded» (BR-655: the words of
the wallet's every paid Lightning payment, main.qml's notice) with the button «Done», no dialog open over it; the page's
outcome the ONE notice of the payment (BR-656): no snackbar «Payment succeeded» besides it, nothing over «Done», which
closes the page at once.
Named checks:
  s25.window          — after «Paste» the offer window opened: «Pay...» enabled, «Amount to send» «10 000 sat», the
                        description this run gave CLN ← fault s25-no-offer-page [qml] (PaymentFlow's handler renamed: the
                        Connections ignores unknown signals, nothing opens);
  s25.outcome         — the page shows «Payment succeeded» and «Done», no dialog over it ← fault s25-outcome-silent [py]
                        (the hub never hands the outcome to the page);
  s25.one-notice      — (BR-656) for NOTICE_WATCH_S s after the outcome no text «Payment succeeded» is on the screen
                        outside the page's own status (no snackbar), nothing lies over «Done», and «Done» tapped at once
                        closes the page within DONE_CLOSES_S s ← fault s25-snackbar-on-page [qml] (NotificationPopup
                        shows the snackbar while the payment's page is on top: its text, over «Done»);
  s25.cln.received    — CLN: exactly one invoice of this run's offer paid, 10 000 000 msat received ← fault
                        s25-total-plus-sat [py] (the track's own break: one sat more requested and paid);
  s25.bip21           — the BIP21 URI's window: the amount field holds «2500», «Pay...» enabled ← fault
                        s25-bip21-amount-sign [qml] (`uriAmountSat > 0` → `< 0`).
After a red window nothing is pressed: s25.outcome, s25.one-notice and s25.cln.received are then `missing` (not reached).
Diagnostics: the progress texts seen after the press, the seconds from the press to the outcome, the copy method, the
retypes, CLN's version, the setup's steps.
"""
import re
import time

from emutest import away, places, safety
from emutest.cln import Cln
from emutest.device import PKG, HarnessError, find, subtree
from emutest.runner import Check
from emutest.stand import port_open

ID = 'S25'
TITLE = 'bolt12-offer-pay'
FAULTS = {'s25-no-offer-page': 's25.window', 's25-outcome-silent': 's25.outcome',
          's25-snackbar-on-page': 's25.one-notice',
          's25-total-plus-sat': 's25.cln.received', 's25-bip21-amount-sign': 's25.bip21'}
STIMULI = ()
SETTLES_B = False
OPEN_SAT = 400_000
FIXED_MSAT = 10_000_000          # the offer's price: 10 000 sat
SHOWN_FIXED = '10 000 sat'       # BR-31 (below 1 BTC: the sat part, groups of three) and the stand's unit
URI_BTC = '0.000025'
URI_DIGITS = '2500'              # 0.000025 BTC × 100 000 000 = 2 500 sat
SUCCEEDED = 'Payment succeeded'  # BR-655: main.qml's notice, by hand
DONE = 'Done'
PAY = 'Pay...'
CONFIRM = 'Pay lightning invoice?'
CLIP_EMPTY = 'Clipboard is empty'
OUTCOME_BOUND = 120              # s: the request (≤ 10 s at B, then CLN) and the payment
SILENT_GRACE = 20                # s the page gets to show the outcome once CLN says paid
NOTICE_WATCH_S = 3.0             # s the screen is watched after the outcome for a second notice (a snackbar: 5 s)
DONE_CLOSES_S = 3.0              # s «Done» gets to close the page
_FORMAT_CHARS = re.compile('[\u200e\u200f\u202a-\u202e\u2066-\u2069]')
_SPACES = re.compile('[ \u00a0\u202f\u2009]+')
_COPY = (('ctrl+c', 'input keycombination 113 31'), ('copy key', 'input keyevent 278'))
_state = {'copy': None}           # the copy method that worked in this session (it is tried first)


def norm(text) -> str:
    return _SPACES.sub(' ', _FORMAT_CHARS.sub('', text or '')).strip()


def seed_free(ctx, text: str) -> bool:
    """no letter run of `text` is a word of the run's seed (a seed word on a screen is a verdict error)"""
    seed = {w.lower() for w in ctx.stand.seed_words}
    return not any(w.lower() in seed for w in re.findall(r'[A-Za-z]+', text))


def make_offer(ctx, cln, amount, label):
    """a new CLN offer whose string shows no seed word (≤ 5 descriptions); its description has no letters but «s» and
    «xqz» (BR-462 F1: no BIP39 word on a screen)"""
    for k in range(5):
        desc = f's25 xqz {label}{int(time.time() * 1000) % 10 ** 9}{k}'
        got = cln.offer(amount, desc)
        if seed_free(ctx, got['bolt12']):
            return got, desc
    raise HarnessError('S25: five CLN offers in a row showed a word of the run\'s seed')


# --- once per session, by state ---
def stop_ci(ctx) -> list:
    st, out = ctx.stand, []
    for e in st.f6:
        if port_open(e['port']):
            out.append((e['i'], st.c[e['i']].stop(e['port'])))
    return out


def wait_normal(ctx, cln, w1, bound=90.0, mine=False):
    t0, mined = time.time(), 0
    while time.time() - t0 < bound:
        if cln.normal_channel(w1) and cln.connected(w1):
            return round(time.time() - t0, 1), mined
        if mine:
            safety.mine(1)
            mined += 1
        time.sleep(2)
    raise HarnessError(f'S25: CLN does not hold a normal channel with W1, connected, after {bound:.0f} s '
                       f'(states {[c.get("state") for c in cln.channels_with(w1)]}, connected {cln.connected(w1)})')


def ensure_channel(ctx, cln, w1) -> dict:
    """the app's channel with CLN: opened through the app's own window when CLN holds none"""
    if cln.channels_with(w1):
        return {'opened': False}
    t0 = time.time()
    places.ensure_place(ctx)
    places.open_dialog(ctx, cln.connect_string(), OPEN_SAT)
    places.tap_button(ctx, 'Yes')
    if not ctx.wait_for(lambda its: find(its, text='Success!'), 90):
        raise HarnessError(f'S25: the opening to CLN showed no «Success!» '
                           f'({[t for t in away.texts(ctx.tree()) if len(t) > 12][-4:]})')
    places.tap_button(ctx, 'Ok')
    places.leave_page(ctx)
    away.dismiss_close_app(ctx)
    seconds, mined = wait_normal(ctx, cln, w1, bound=120.0, mine=True)
    return {'opened': True, 'seconds': round(time.time() - t0, 1), 'mined': mined, 'normal_after_s': seconds}


# --- the Send page's paste ---
def recipient(its):
    idx = [i for i, it in enumerate(its) if 'TextArea' in it.get('class', '') and it.get('placeholderText') == 'Recipient']
    return idx[0] if idx else None


def field_text(ctx):
    its = ctx.tree()
    i = recipient(its)
    return None if i is None else its[i].get('text', '')


def clear_field(ctx, n):
    ctx.dev.shell('input keycombination 113 29', check=False)      # Ctrl+A
    ctx.dev.keyevent('67')
    time.sleep(0.5)
    if field_text(ctx):
        ctx.dev.shell('input keyevent 123 ' + ' '.join(['67'] * (n + 5)), check=False)   # the end, then Delete
        time.sleep(0.5)


def type_field(ctx, text) -> int:
    for attempt in range(3):
        clear_field(ctx, len(text))
        ctx.dev.input_text(text)
        time.sleep(1.0)
        if field_text(ctx) == text:
            return attempt
    raise HarnessError('S25: the offer never arrived whole in the Recipient field in 3 typings')


def open_send(ctx):
    ctx.ensure_home()
    its = ctx.tree()
    s = find(its, name='homeSend')
    if not s:
        raise HarnessError('S25: no homeSend on Home')
    ctx.tap_item(its[s[0]])
    if not ctx.wait_for(lambda its: recipient(its) is not None, 20):
        raise HarnessError('S25: no Recipient field after Send')
    its = ctx.tree()
    ctx.tap_item(its[recipient(its)])
    time.sleep(1.2)


def paste(ctx, text) -> dict:
    """the offer into the clipboard by the app's own field (typed, selected, copied, emptied), then «Paste»; returns
    what was measured. A paste that never puts `text` into the field (the clipboard empty or another text) is a harness
    error: the window's check needs the paste done"""
    m = ctx.measure.setdefault('S25', {})
    methods = sorted(_COPY, key=lambda c: c[0] != _state['copy'])
    tried, retyped = [], 0
    for name, cmd in methods:
        retyped += type_field(ctx, text)
        ctx.dev.shell('input keycombination 113 29', check=False)
        time.sleep(0.5)
        ctx.dev.shell(cmd, check=False)
        time.sleep(1.0)
        clear_field(ctx, len(text))
        if field_text(ctx):
            raise HarnessError('S25: the Recipient field could not be emptied before «Paste»')
        places.tap_button(ctx, 'Paste')
        got = ctx.wait_for(lambda its: find(its, name='offerPay') or find(its, text=CLIP_EMPTY)
                           or (recipient(its) is not None and its[recipient(its)].get('text')) or None, 10, step=0.5)
        its = ctx.tree()
        if find(its, name='offerPay') or (recipient(its) is not None and its[recipient(its)].get('text') == text):
            _state['copy'] = name
            m.setdefault('copy', []).append(name)
            m.setdefault('retyped', []).append(retyped)
            return {'copy': name, 'tried': tried}
        if find(its, text=CLIP_EMPTY):
            tried.append(name)
            continue
        raise HarnessError(f'S25: «Paste» after the copy by {name} put another text into the field ({got!r})')
    raise HarnessError(f'S25: the clipboard stayed empty after every copy ({tried}): «{CLIP_EMPTY}»')


# --- the offer window ---
def window(its) -> dict:
    def text(name, prop='text'):
        idx = find(its, name=name)
        return its[idx[0]].get(prop) if idx else None
    pay = find(its, name='offerPay')
    return {'open': bool(pay), 'pay_text': its[pay[0]].get('text') if pay else None,
            'pay_enabled': bool(pay) and its[pay[0]].get('enabled', True), 'amount': norm(text('offerAmount')),
            'description': text('offerDescription'), 'field': text('offerAmountField'),
            'status': text('offerStatus'), 'progress': text('offerProgressText'),
            'question': bool(find(its, name='directConnectionQuestion')), 'popups': away.open_popups(its)}


def covering(its, rect):
    def over(a, b):
        return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
    return [it.get('text') for it in its if it.get('text') and it.get('text') != PAY and it.get('name') != 'offerPay'
            and 'Button' not in it.get('class', '') and over(it['rect'], rect)]


def press_pay(ctx):
    for _ in range(40):
        its = ctx.tree()
        idx = find(its, name='offerPay')
        if not idx or not its[idx[0]].get('enabled', True):
            raise HarnessError('S25: «Pay...» is gone or disabled before the press')
        if not covering(its, its[idx[0]]['rect']):
            break
        time.sleep(0.5)
    else:
        raise HarnessError(f'S25: «Pay...» stays covered by {covering(its, its[idx[0]]["rect"])}')
    ctx.tap_item(its[idx[0]])
    t0 = time.time()
    if not ctx.wait_for(lambda its: find(its, text=CONFIRM) or CONFIRM in away.open_popups(its) or None, 15, step=0.5):
        raise HarnessError(f'S25: no «{CONFIRM}» after «Pay...»')
    places.tap_button(ctx, 'Yes')
    return t0


def wait_outcome(ctx, cln, offer_id, t0) -> dict:
    """polls the page until it shows an outcome (the status set and «Pay...» back), or CLN says paid and the page stays
    silent SILENT_GRACE s, or OUTCOME_BOUND s; a question about a direct connection is answered Cancel (recorded)"""
    progress, paid_at, w, asked = [], None, None, 0
    while time.time() - t0 < OUTCOME_BOUND:
        its = ctx.tree()
        w = window(its)
        if w['progress'] and w['progress'] not in progress:
            progress.append(w['progress'])
        if w['question']:
            asked += 1
            q = find(its, name='questionCancel')
            if q:
                ctx.tap_item(its[q[0]])
        if w['status'] and w['pay_text'] and not w['progress']:
            break
        if paid_at is None and any(s == 'paid' for s, _ in cln.invoices_of(offer_id)):
            paid_at = time.time()
        if paid_at is not None and time.time() - paid_at > SILENT_GRACE:
            break
        time.sleep(0.5)
    return {'window': w, 'progress': progress, 'seconds': round(time.time() - t0, 1), 'asked': asked}


def cln_paid(cln, offer_id, bound=30.0):
    t0, inv = time.time(), []
    while time.time() - t0 < bound:
        inv = cln.invoices_of(offer_id)
        if any(s == 'paid' for s, _ in inv):
            break
        time.sleep(1)
    return inv


def other_notices(its) -> int:
    """BR-656: the items reading «Payment succeeded» outside the page's own status (offerStatus — the M3InfoText and its
    text item both carry the text: measured, smoke 34d6bd2d0-20261219-072843 counted 2 with no snackbar)"""
    own = set()
    for i in find(its, name='offerStatus'):
        own |= set(range(i, i + 1 + len(subtree(its, i))))
    return len([i for i in find(its, text=SUCCEEDED) if i not in own])


def one_notice(ctx) -> dict:
    """BR-656: the screen right after the page's outcome — the most texts «Payment succeeded» seen at once outside the
    page's status (a snackbar) and the texts over «Done» within NOTICE_WATCH_S s, then «Done» tapped at once: did the
    page close within DONE_CLOSES_S s"""
    most, over, t0, done = 0, [], time.time(), None
    while time.time() - t0 < NOTICE_WATCH_S:
        its = ctx.tree()
        most = max(most, other_notices(its))
        idx = [i for i in find(its, name='offerPay') if its[i].get('text') == DONE]
        if idx:
            done = its[idx[0]]
            over += [t for t in covering(its, done['rect']) if t != DONE and t not in over]  # (the button's label)
        time.sleep(0.3)
    if done is None:
        return {'most': most, 'over_done': over, 'closed': False, 'seconds': None}
    t1 = time.time()
    ctx.tap_item(done)
    closed = bool(ctx.wait_for(lambda its: not find(its, name='offerPay') or None, DONE_CLOSES_S, step=0.3))
    return {'most': most, 'over_done': over, 'closed': closed, 'seconds': round(time.time() - t1, 1)}


def leave(ctx):
    its = ctx.tree()
    for name in ('offerPay', 'offerCancel'):
        idx = [i for i in find(its, name=name) if its[i].get('enabled', True) and its[i].get('text') in (DONE, 'Cancel')]
        if idx:
            ctx.tap_item(its[idx[0]])
            time.sleep(1.5)
            break
    away.back_home(ctx)


def run(ctx):
    st = ctx.stand
    cln = Cln(st.dir)
    cln.wait_up()
    w1 = st.f1['w1_node']
    m = ctx.measure.setdefault('S25', {})
    m.setdefault('cln_version', cln.call('getinfo').get('version'))
    ctx.ensure_home()
    m.setdefault('ci_stopped', stop_ci(ctx))
    setup = ensure_channel(ctx, cln, w1)
    if setup['opened']:
        m['setup'] = setup
    m.setdefault('gate_s', []).append(wait_normal(ctx, cln, w1)[0])
    checks = []
    try:
        # the pasted offer with an amount
        offer, desc = make_offer(ctx, cln, f'{FIXED_MSAT}msat', 'f')
        open_send(ctx)
        m.setdefault('pasted', []).append(paste(ctx, offer['bolt12']))
        got = ctx.wait_for(lambda its: find(its, name='offerPay') or None, 30)
        time.sleep(1.0)
        w = window(ctx.tree())
        ok = bool(got) and w['pay_enabled'] and w['pay_text'] == PAY and w['amount'] == SHOWN_FIXED \
            and w['description'] == desc
        c = Check('s25.window', ok, '' if ok else
                  f'after «Paste» expected the offer window with «{PAY}» enabled, «{SHOWN_FIXED}» and the description '
                  f'{desc!r}; got open {w["open"]}, «Pay» {w["pay_text"]!r} enabled {w["pay_enabled"]}, amount '
                  f'{w["amount"]!r}, description {w["description"]!r}')
        if not ok:
            c.evidence = ctx.save_evidence('s25-window')
            checks += [c, Check('s25.outcome', False, 'not reached: no offer window', kind='missing'),
                       Check('s25.one-notice', False, 'not reached: no offer window', kind='missing'),
                       Check('s25.cln.received', False, 'not reached: no offer window', kind='missing')]
            away.back_home(ctx)
        else:
            checks.append(c)
            t0 = press_pay(ctx)
            out = wait_outcome(ctx, cln, offer['offer_id'], t0)
            w = out['window']
            m.setdefault('press', []).append({'progress': out['progress'], 'seconds': out['seconds'],
                                              'asked': out['asked']})
            ok = w['status'] == SUCCEEDED and w['pay_text'] == DONE and w['popups'] == []
            c = Check('s25.outcome', ok, '' if ok else
                      f'expected the page\'s «{SUCCEEDED}» with «{DONE}» and no dialog; got status {w["status"]!r}, the '
                      f'button {w["pay_text"]!r}, progress {w["progress"]!r}, dialogs {w["popups"]} '
                      f'({out["seconds"]} s after the press, the question asked {out["asked"]} times)')
            if not ok:
                c.evidence = ctx.save_evidence('s25-outcome')
            checks.append(c)
            if ok:
                one = one_notice(ctx)
                m.setdefault('notice', []).append(one)
                ok = one['most'] == 0 and one['over_done'] == [] and one['closed']
                c = Check('s25.one-notice', ok, '' if ok else
                          f'expected the page\'s «{SUCCEEDED}» as the one notice (no such text outside its status), nothing '
                          f'over «{DONE}» and the page closed by «{DONE}» at once; got at most {one["most"]} such texts '
                          f'outside the status within '
                          f'{NOTICE_WATCH_S} s, over «{DONE}» {one["over_done"]}, closed {one["closed"]}')
                if not ok:
                    c.evidence = ctx.save_evidence('s25-one-notice')
            else:
                c = Check('s25.one-notice', False, 'not reached: no outcome on the page', kind='missing')
            checks.append(c)
            inv = cln_paid(cln, offer['offer_id'])
            paid = [a for s, a in inv if s == 'paid']
            ok = paid == [FIXED_MSAT]
            checks.append(Check('s25.cln.received', ok, '' if ok else
                                f'expected CLN to hold exactly one paid invoice of the offer with {FIXED_MSAT} msat '
                                f'received; CLN\'s invoices (status, msat received): {inv}'))
            leave(ctx)
        # the BIP21 URI with an offer without an amount (N3)
        free, _desc = make_offer(ctx, cln, 'any', 'n')
        ctx.dev.shell(f"am start -a android.intent.action.VIEW -d 'bitcoin:?amount={URI_BTC}&lno={free['bolt12']}' {PKG}")
        got = ctx.wait_for(lambda its: find(its, name='offerPay') or None, 30)
        time.sleep(1.5)
        w = window(ctx.tree())
        digits = _SPACES.sub('', w['field'] or '')
        ok = bool(got) and digits == URI_DIGITS and w['pay_enabled'] and w['pay_text'] == PAY
        c = Check('s25.bip21', ok, '' if ok else
                  f'bitcoin:?amount={URI_BTC}&lno=<an offer without amount>: expected the field «{URI_DIGITS}» and '
                  f'«{PAY}» enabled; got open {w["open"]}, the field {w["field"]!r}, «Pay» {w["pay_text"]!r} enabled '
                  f'{w["pay_enabled"]}')
        if not ok:
            c.evidence = ctx.save_evidence('s25-bip21')
        checks.append(c)
        leave(ctx)
    finally:
        if not checks or not all(c.ok for c in checks):
            ctx.write_text(f's25-cln-log-{len(m.setdefault("gate_s", []))}.txt', cln.log_tail())
    return checks
