"""S35 hold-outgoing-settles-away (inventory §4 Б, P1, row hold-outgoing-settles-away; BR-150, BR-502; scenario BR-738, track
emu-away): the person pays and goes to another app while the payment is being sent. The wallet neither sleeps nor stops: the
payment ends without them.

Stand Ф1, the live gate first. B makes a hold invoice (its preimage is the harness's) → a `lightning:` intent → «Pay...» →
«Pay lightning invoice?» Yes → Android's Settings in front of the app within LEAVE_S of the Yes, then two apps more (OTHERS):
only an app that is not the last one left is frozen soon. B holds the
payment; every SAMPLE_S one look at the device (Sampler). RELEASE_S after the leave B is given the preimage; the looks go on
until B's channel has nothing in flight and its side has grown, then until the notification is gone. Then the app is opened.
Named checks:
  s35.outcome_away ← fault s35-no-hold [py] (pay_lightning_invoice tells the hold nothing: the process is frozen some seconds
                     after the leave): B's side +AMOUNT with nothing in flight before the person came back — B's channel comes
                     to that only by the wallet's own signature and revocation after it was shown the preimage
                     (the order by two marks: the harness's clock, and another app in front at a look after it: judge_order);
  s35.paid         — B's invoice «settled» with AMOUNT, B's side, read settled at the end, grown by exactly that: once;
  s35.process      — from the leave to that outcome no look saw the process frozen, gone or under another pid;
  s35.connection   — by the device's table of TCP sockets: one connection of the app to B's Lightning port (the same local
                     address and inode) stands in every look up to the release, and on while the notification stands. Not by
                     the app's words;
  s35.notice       — the notification id 2 «Sending a payment» stands from NOTICE_S after the leave at the latest (Android 12
                     and later may hold a service's notification back for 10 s) until the release, and is gone before the
                     return;
  s35.page         — after the return the invoice page says «Paid!» with «Done», and Home's Lightning balance is less by AMOUNT
                     and the fee; the channel is direct: the fee is 0.
  s35.next_path    — the second pass: the first path refuses while the person is away, and the wallet pays by another one
                     without them; red under s35-no-hold too (the proof's `other_checks`).
**The second pass** (Ф6, once a session): C1's channel with the app is closed by agreement; C2 and C3 forward
(`lightning_forward_payments`) and each opens a channel to C1 through a relay of the runner (lnurlpay.Link). C1's hold invoice
names both ways in. Both relays hold; the person pays and leaves; one of the two — which, the wallet draws — has the payment and
its relay keeps it HOLD_S, longer than Android waits before it freezes an app. Then C1 refuses it (`test_fail_malformed_htlc`: only
a refusal on the way, never the recipient's own, lets a payer try again), the relays open, and C1 must hold the payment by the
OTHER node while the person is still away; it takes it, FREEZE_S after the refusal at the earliest: a hold that ended with the
first path would leave the app frozen by then; the person comes back. Read of the nodes: the first forwarder has
nothing in flight and nothing earned, the second has earned the fee, C1 has NEXT_AMOUNT once; the app paid that and 1 010 msat
(1 sat and a millionth of the amount), which Home, without fractions, shows as 10 001 or 10 002.
Diagnostics: s35.times, s35.next_times (the seconds; the app's log, whether «htlc succeeded» stands before the return).

**What S35 does not see:** the battery setting «Restricted»: Android freezes such an app whatever it does, and the hold ends by
itself then (qepaymenthold.py, «Restricted»); a payment longer on its way than the minute here: the hold's bound is ten minutes, a
hold that fell to its last 150 s at the leave would pass (the desktop cells see that one); a screen turned off; a phone of a maker
with rules of its own. One red of s35.paid or s35.process is the defect: `smoke` does not try again (NO_RETRY).
"""
import hashlib
import os
import re
import time
import types

from emutest import android, away, br31, places, safety
from emutest.device import PKG, HarnessError, find, subtree
from emutest.lnurlpay import Link
from emutest.runner import Check

ID = 'S35'
TITLE = 'hold-outgoing-settles-away'
FAULTS = {'s35-no-hold': 's35.outcome_away'}
STIMULI = ()
SETTLES_B = True
NO_RETRY = ('s35.paid', 's35.process')         # money paid twice, or the app frozen once with a payment on its way
AMOUNT = 40_000
AMOUNT_BTC = '0.0004'
MEMO = 's35 xqz'            # no BIP39 word (a seed word on a screen is a verdict error)
CONFIRM = 'Pay lightning invoice?'
SENDING = 'Sending a payment'
LEAVE_S = 5                 # another app in front, after the Yes (measured: 0.6 to 1.8)
# the person goes on from Settings: the app one leaves last is «previous» to Android and is not frozen for a minute at least
# (measured, README P3): with Settings alone the fault below changed nothing but the notification
OTHERS = ('com.google.android.contacts', 'com.google.android.dialer')
HELD_S = 20                 # the payee holds the payment
RELEASE_S = 60
KNOWN_S = 30                # the outcome, after the release
GONE_S = 30                 # the notification, after the outcome
NOTICE_S = 15
SAMPLE_S = 3
PAYEE, FORWARDERS = 1, (2, 3)
RELAY_PORT = 9760           # + the forwarder's number
FORWARD_BTC, COINS_SAT = '0.01', 1_200_000     # a channel of 0.002 cannot forward: its fee reserve is most of it
NEXT_AMOUNT, NEXT_BTC = 10_000, '0.0001'        # the app can send 41 515 sat over C2 and over C3 each: four runs
HOLD_S = 25                 # a peer that hears nothing for 30 s asks, and hangs up 20 s after that (lnpeer.ping_if_required)
NEXT_S = 25                 # the payment by the other way, after the refusal
SETTLE_S = 60               # the payment by the other way is taken, after the leave
FREEZE_S = 20               # Android freezes an app without a hold 11 to 13 s after it is left (README P3)
FEE_COST = (NEXT_AMOUNT + 1, NEXT_AMOUNT + 2)

_way = {}                   # the second pass's channels and relays, once a session (this file is loaded once per session)


# --- one look at the device --------------------------------------------------------------------------------------------
CUT = '__pemu_cut__'


def sockets(table: str, uid: str, port: int) -> set:
    """{(local address:port, inode)} of the established connections of `uid` to a remote `port`, of /proc/net/tcp{,6}"""
    out = set()
    for line in table.split('\n'):
        w = line.split()
        if len(w) >= 10 and w[7] == uid and w[3] == '01' and ':' in w[2] and int(w[2].split(':')[1], 16) == port:
            out.add((w[1], w[9]))
    return out


class At(float):
    """seconds after the leave: whole as they were read, a tenth in a text — an order is judged by the first, never by the second"""
    def __format__(self, spec):
        return super().__format__(spec or '.1f')


class Sampler:
    """looks at the app from the moment of the leave: {'t', 'pid', 'frozen', 'hold': the text of the notification id 2 or None,
    'conns': the app's connections to `port`, read before the notification, 'resumed': what stands in front}"""

    def __init__(self, ctx, port: int):
        self.ctx, self.port, self.looks = ctx, port, []
        self.uid = ctx.dev.runas('id -u').decode().strip()
        if not self.uid.isdigit():
            raise HarnessError(f'{ID}: the uid of the app: {self.uid!r}')
        self.pid0 = ctx.dev.pid()
        self.t0 = time.time()

    def t(self) -> At:
        return At(time.time() - self.t0)

    def look(self) -> dict:
        at = self.t()
        parts = self.ctx.dev.shell(
            f'dumpsys activity processes {PKG}; echo {CUT}; pidof {PKG}; echo {CUT}; cat /proc/net/tcp /proc/net/tcp6; '
            f'echo {CUT}; dumpsys notification --noredact; echo {CUT}; dumpsys activity activities', check=False).split(CUT)
        if len(parts) != 5:
            raise HarnessError(f'{ID}: a look at the device came back in {len(parts)} parts of 5')
        pid = parts[1].split()
        hold = [n['text'] for n in android.notifications(parts[3], PKG) if n['id'] == away.HOLD_ID]
        s = {'t': at, 'pid': int(pid[0]) if pid else None, 'frozen': android.process_state(parts[0])['frozen'],
             'hold': hold[0] if hold else None, 'conns': sockets(parts[2], self.uid, self.port),
             'resumed': safety.resumed_activity(parts[4])}
        self.looks.append(s)
        return s


# --- the judges (pure: the cells of tests/test_android_emulator_harness.py) ------------------------------------------------
def judge_paid(status: dict, before: int, after: int):
    """`status` — the payee's check_hold_invoice; its side of the channel before and after, both read settled"""
    bad = []
    if (status.get('status'), status.get('received_amount_sat')) != ('settled', AMOUNT):
        bad.append(f'the payee\'s invoice is {status.get("status")!r} with {status.get("received_amount_sat")} sat, expected '
                   f'\'settled\' with {AMOUNT}')
    if after - before != AMOUNT:
        bad.append(f'the payee\'s side {before} → {after} ({after - before:+d}), expected +{AMOUNT} once')
    return not bad, '; '.join(bad)


def judge_order(known, back, front_after):
    """the outcome before the return, by two marks that do not know of each other: the harness's clock — `known`, read when the
    node had answered, `back`, read just before the command that opens the app; and Android — `front_after`, what stood in front
    at a look begun after `known`. Two moments that are one tell no order: red, and it says so"""
    if known == back:
        return False, f'the outcome and the return fall on one moment (+{back:.3f} s): which was first is not told'
    if known > back:
        return False, f'the outcome at +{known:.3f} s came after the return at +{back:.3f} s'
    if front_after is None or front_after.startswith(PKG + '/'):
        return False, f'after the outcome at +{known:.3f} s another app did not stand in front, but {front_after}'
    return True, ''


def judge_outcome_away(read: dict):
    """read: 'held' — seconds after the leave when the payee held the payment (None: never); 'released'; 'known' — when the
    payee's side had it with nothing in flight (None: not before the return); 'left' — the seconds after the release that were
    given to it; 'front' — what stood in front at the looks up to then, the app's own among them or not; 'back', 'after' — of
    judge_order"""
    if read['held'] is None:
        return False, 'the payment never came to the payee while the person was away'
    if read['known'] is None:
        return False, (f'{read["left"]} s after the release (+{read["released"]} s away) the payment is still in flight at the '
                       f'payee: the wallet does not know the outcome while the person is away')
    if any(a is None or a.startswith(PKG + '/') for a in read['front']):
        return False, f'the app was not away all the time: in front stood {sorted(set(map(str, read["front"])))}'
    return judge_order(read['known'], read['back'], read['after'])


def judge_process(looks: list, pid0: int):
    if not looks:
        return False, 'no look at the process'
    bad = [f'+{s["t"]} s: ' + ('frozen' if s['pid'] == pid0 else f'pid {s["pid"]}, it was {pid0}')
           for s in looks if s['pid'] != pid0 or s['frozen'] is not False]
    return not bad, '' if not bad else f'{len(bad)} of {len(looks)} looks: ' + '; '.join(bad[:5])


def on_its_way(looks: list, released: float) -> list:
    """the looks up to the release, and on to the last one that still shows the notification: once the payment is settled the
    hold ends, and an app that is away with nothing on its way closes its connections by itself (BR-141; measured, README P2)"""
    last = max([released] + [s['t'] for s in looks if s['hold'] is not None])
    return [s for s in looks if s['t'] <= last]


def judge_connection(looks: list):
    """the connections to the payee's port that stand in EVERY look: one at least. (Another may come and go beside it: the
    app's gossip asks the same node and leaves.)"""
    if not looks:
        return False, 'no look at the connections'
    same = set.intersection(*(s['conns'] for s in looks))
    if same:
        return True, ''
    n = next(n for n in range(1, len(looks) + 1) if not set.intersection(*(s['conns'] for s in looks[:n])))
    return False, (f'no connection to the payee outlived the time away: at +{looks[n - 1]["t"]} s the ones of the first look '
                   f'({sorted(looks[0]["conns"])}) were gone, there stood {sorted(looks[n - 1]["conns"])}')


def judge_notice(looks: list, released: float, gone):
    """`gone` — the seconds after the leave when the notification was no longer there (None: it stayed until the return)"""
    bad = []
    due = [s for s in looks if NOTICE_S <= s['t'] <= released]
    off = [s for s in due if s['hold'] != SENDING]
    if not due:
        bad.append(f'no look between +{NOTICE_S} s and the release')
    if off:
        bad.append(f'«{SENDING}» missing in {len(off)} of {len(due)} looks from +{NOTICE_S} s to the release (at '
                   f'+{off[0]["t"]} s: {off[0]["hold"]!r})')
    if gone is None:
        bad.append('the notification was still there at the return')
    return not bad, '; '.join(bad)


def judge_page(page: dict, before: int, after, cost: tuple):
    """page: the texts and the buttons of the invoice page after the return; Home's Lightning balance before the payment and
    after it; `cost` — by how much it may be less, by hand"""
    bad = []
    if 'Paid!' not in page['texts'] or 'Done' not in page['buttons']:
        bad.append(f'the invoice page does not say «Paid!» with «Done»: {page["texts"][:20]}, buttons {page["buttons"]}')
    if after is None or before - after not in cost:
        bad.append(f'Home\'s Lightning balance {before} → {after}, expected less by {" or ".join(map(str, cost))}')
    return not bad, '; '.join(bad)


def judge_next_path(read: dict):
    """read: 'first' — when after the leave a forwarder was seen with the payment (None: never), 'refused' — when it had passed
    C1's refusal back, 'next' — when C1 held the payment that came by the other one, 'taken' — when it was given the preimage, 'known' — when that one's side of its
    channel with the app had grown by it, 'back', 'after' — of judge_order; 'earned' — {'first', 'second'}: by how much each forwarder's side of its two channels grew, in sat; 'status' — C1's check_hold_invoice; 'c1' — by
    how much C1's side grew; 'process', 'page' — judge_process and judge_page of this pass"""
    if read['first'] is None:
        return False, 'the payment never came to a forwarder while the person was away'
    if read['refused'] is None:
        return False, f'the refusal of the first path (the payment there at +{read["first"]} s) was not passed back by the forwarder'
    if read['next'] is None:
        return False, (f'the first path refused at +{read["refused"]} s and no second attempt came to the payee before the return at '
                       f'+{read["back"]} s')
    bad = []
    if read['taken'] - read['refused'] < FREEZE_S:
        bad.append(f'the payment was taken at +{read["taken"]} s, less than {FREEZE_S} s after the refusal at +{read["refused"]} s: a wallet '
                   'that rests after its first path was not told from one that goes on')
    if read['known'] is None:
        bad.append(f'the second attempt came at +{read["next"]} s and was not finished before the return at +{read["back"]} s')
    else:
        bad += [msg for ok, msg in [judge_order(read['known'], read['back'], read['after'])] if not ok]
    if (read['status'].get('status'), read['status'].get('received_amount_sat')) != ('settled', NEXT_AMOUNT) or read['c1'] != NEXT_AMOUNT:
        bad.append(f'the payee: {read["status"].get("status")!r}, {read["status"].get("received_amount_sat")} sat, its side '
                   f'{read["c1"]:+d}, expected \'settled\', {NEXT_AMOUNT}, +{NEXT_AMOUNT} once')
    if read['earned']['first'] != 0 or read['earned']['second'] not in (1, 2):
        bad.append(f'the forwarders earned {read["earned"]} sat, expected nothing by the one that refused and the fee by the other')
    bad += [msg for ok, msg in (read['process'], read['page']) if not ok]
    return not bad, '; '.join(bad)


# --- the steps ---------------------------------------------------------------------------------------------------------
def lightning_sat(its):
    """Home's Lightning balance: the first text of its part that is a number"""
    idx = find(its, name='homePartLightning')
    if not idx:
        return None
    shown = [br31.normalize(x.get('text') or '') for x in subtree(its, idx[0])]
    n = next((t for t in shown if re.fullmatch(r'\d[\d ]*', t)), None)
    return None if n is None else int(n.replace(' ', ''))


def wait_lightning(ctx, want, bound=30.0):
    """Home's Lightning balance once `want` says yes to it, or what it last was"""
    t0, got = time.time(), None
    while True:
        got = lightning_sat(ctx.tree())
        if (got is not None and want(got)) or time.time() - t0 > bound:
            return got
        time.sleep(1)


def ready_to_pay(ctx) -> int:
    """no payment held any more, Home; its Lightning balance, the same on two looks 3 s apart"""
    away.wait_no_hold(ctx)
    for _ in range(10):
        home = wait_lightning(ctx, lambda n: True)
        time.sleep(3)
        if home is not None and lightning_sat(ctx.tree()) == home:
            return home
    raise HarnessError(f'{ID}: Home shows no Lightning balance that stands still')


def hold_invoice(peer, btc: str) -> dict:
    preimage = os.urandom(32)
    h = hashlib.sha256(preimage).hexdigest()
    return {'preimage': preimage.hex(), 'hash': h,
            'bolt11': peer.call('add_hold_invoice', payment_hash=h, amount=btc, memo=MEMO)['invoice']}


def held(peer, inv: dict) -> bool:
    return peer.call('check_hold_invoice', payment_hash=inv['hash'])['status'] == 'paid'


def pay_buttons(its) -> list:
    return [i for i in find(its, text='Pay...') if its[i].get('enabled', True)]


def open_invoice(ctx, inv: dict):
    ctx.dev.shell(f"am start -a android.intent.action.VIEW -d 'lightning:{inv['bolt11']}' {PKG}")
    if not ctx.wait_for(lambda its: pay_buttons(its) or None, 30):
        raise HarnessError(f'{ID}: no invoice page with an enabled «Pay...» after the intent')


def press_pay(ctx):
    """«Pay...» pressed once its place is still; the question on the screen"""
    rect = None
    for _ in range(20):
        its = ctx.tree()
        idx = pay_buttons(its)
        if idx and its[idx[-1]]['rect'] == rect:
            break
        rect = its[idx[-1]]['rect'] if idx else None
        time.sleep(0.5)
    else:
        raise HarnessError(f'{ID}: «Pay...» never held still')
    ctx.tap_item(its[idx[-1]])
    if not ctx.wait_for(lambda its: find(its, text=CONFIRM) or CONFIRM in away.open_popups(its) or None, 15, step=0.5):
        raise HarnessError(f'{ID}: no «{CONFIRM}» after «Pay...»')
    time.sleep(0.5)


def in_front(ctx):
    return safety.resumed_activity(ctx.dev.shell('dumpsys activity activities', check=False))


def yes_and_leave(ctx, port: int) -> tuple:
    """Yes, then Android's Settings over the app, then two apps more (OTHERS): (the Sampler from the moment another app stands in
    front, the seconds from the Yes to the command that leaves, to the other app in front)"""
    sampler = Sampler(ctx, port)
    places.tap_button(ctx, 'Yes')
    t_yes = time.time()
    time.sleep(0.5)
    sent = round(time.time() - t_yes, 1)
    ctx.dev.shell('am start -a android.settings.SETTINGS')
    while True:
        front = in_front(ctx)
        if front and not front.startswith(PKG + '/'):
            break
        if time.time() - t_yes > LEAVE_S:
            raise HarnessError(f'{ID}: the app is not left {LEAVE_S} s after the Yes (in front: {front})')
        time.sleep(0.2)
    sampler.t0 = time.time()
    for pkg in OTHERS:
        ctx.dev.shell(f'monkey -p {pkg} -c android.intent.category.LAUNCHER 1', check=False)
        t0 = time.time()
        while not (in_front(ctx) or '').startswith(pkg + '/'):
            if time.time() - t0 > 10:
                raise HarnessError(f'{ID}: {pkg} did not come to the front in 10 s: the app would stay the previous one')
            time.sleep(0.3)
    return sampler, sent, round(sampler.t0 - t_yes, 1)


def look_until(sampler, done, until: float, every=SAMPLE_S):
    """looks `every` some seconds until `done()` gives something, or `until` seconds after the leave: (what it gave, when)"""
    while True:
        sampler.look()
        got = done()
        if got:
            return got, sampler.t()
        if sampler.t() >= until:
            return None, None
        time.sleep(min(every, max(0.0, until - sampler.t())))


def quiet_side(peer):
    """the payee's side of its channel, or None while something is in flight"""
    c = peer.channel()
    return None if c['local_unsettled_sent'] or c['remote_unsettled_sent'] else int(c['local_balance'])


def wait_gone(sampler, bound: float):
    t0 = time.time()
    while time.time() - t0 < bound:
        if sampler.look()['hold'] is None:
            return sampler.t()
        time.sleep(1)
    return None


def front_after(sampler, looks: list):
    """what stood in front at the first look after `looks`, the ones up to the outcome; None: there was no other"""
    return next((s['resumed'] for s in sampler.looks[len(looks):]), None)


def come_back(ctx) -> dict:
    """the app in front again: what the invoice page shows, once it says «Paid!» or after 20 s"""
    away.come_back(ctx)
    ctx.wait_for(lambda its: 'Paid!' in away.texts(its) or None, 20)
    its = ctx.tree()
    return {'texts': [t for t in away.texts(its) if t],
            'buttons': [x for x in ('Done', 'Pay...') if places.buttons(its, x)]}


def one_path(ctx) -> list:
    """the payment over the direct channel with B"""
    b = ctx.stand.b
    home = ready_to_pay(ctx)
    before = b.balance_sat()
    inv = hold_invoice(b, AMOUNT_BTC)
    open_invoice(ctx, inv)
    press_pay(ctx)
    sizes = ctx.dev.app_log_sizes()
    sampler, sent, left = yes_and_leave(ctx, ctx.stand.f1['b_ln_port'])
    _, at_b = look_until(sampler, lambda: held(b, inv), HELD_S)
    look_until(sampler, lambda: None, RELEASE_S)
    released = known = None
    if at_b is not None:
        b.call('settle_hold_invoice', preimage=inv['preimage'])
        released = sampler.t()
        _, known = look_until(sampler, lambda: quiet_side(b) == before + AMOUNT, released + KNOWN_S, every=0.3)
    looks = list(sampler.looks)                       # up to the outcome: afterwards the app may rest
    gone = wait_gone(sampler, GONE_S)
    succeeded = any('htlc succeeded' in line for line in ctx.dev.app_log_since(sizes))
    back = sampler.t()
    page = come_back(ctx)
    if at_b is None:                                  # sent on the return only, or never: ended before B's side is read
        end_it(b, inv)
    after = b.balance_sat()
    away.back_home(ctx)
    cost = (AMOUNT,)
    home_after = wait_lightning(ctx, lambda n: home - n in cost)
    read = {'held': at_b, 'released': released, 'known': known, 'left': KNOWN_S, 'front': [s['resumed'] for s in looks],
            'back': back, 'after': front_after(sampler, looks)}
    judged = [('s35.outcome_away', judge_outcome_away(read)),
              ('s35.paid', judge_paid(b.call('check_hold_invoice', payment_hash=inv['hash']), before, after)),
              ('s35.process', judge_process(looks, sampler.pid0)), ('s35.connection', judge_connection(on_its_way(looks, released or RELEASE_S))),
              ('s35.notice', judge_notice(looks, released or RELEASE_S, gone)), ('s35.page', judge_page(page, home, home_after, cost))]
    shown = next((s['t'] for s in looks if s['hold']), None)
    conns = sorted({c for s in looks for c in s['conns']})
    return [Check(c, ok, msg) for c, (ok, msg) in judged] + [
        Check('s35.times', True, f'the Yes, {sent} s later the leave, {left} s later {looks[0]["resumed"]} in front; from there: B held '
              f'the payment at +{at_b} s, «{SENDING}» at +{shown} s, released at +{released} s, known at +{known} s, the '
              f'notification gone at +{gone} s, back at +{back} s; {len(looks)} looks; «htlc succeeded» in the app\'s log before the '
              f'return: {succeeded}; the connections to B seen: {conns}', diagnostic=True)]


# --- the second pass ---------------------------------------------------------------------------------------------------
def channels_with(peer, node: str) -> list:
    return [c for c in peer.call('list_channels') if c['remote_pubkey'] == node and c['state'] == 'OPEN']


def in_flight(chans: list) -> bool:
    return any(c['local_unsettled_sent'] or c['remote_unsettled_sent'] for c in chans)


def wait_until(what: str, done, bound: float):
    t0 = time.time()
    while True:
        got = done()
        if got:
            return got
        if time.time() - t0 > bound:
            raise HarnessError(f'{ID}: {what} did not come within {bound:.0f} s')
        time.sleep(1)


def side(peer, *nodes) -> int:
    """the peer's side of its open channels with `nodes`, once nothing is in flight in them on two reads 2 s apart"""
    def quiet():
        c = [c for n in nodes for c in channels_with(peer, n)]
        return None if in_flight(c) or not c else {x['channel_point']: x['local_balance'] for x in c}

    def twice():
        a = quiet()
        time.sleep(2)
        return a if a is not None and quiet() == a else None
    return sum(int(v) for v in wait_until('a quiet channel', twice, 60).values())


def make_way(ctx) -> dict:
    """once a session: C1 without a channel to the app, C2 and C3 with one to C1 each, through the relays"""
    if _way:
        return _way
    st = ctx.stand
    node = {i: st.ci_entry(i)['node'] for i in (PAYEE, *FORWARDERS)}
    c1, app = st.c[PAYEE], st.f1['w1_node']
    wait_until('C1\'s live connection with the app', lambda: c1.channel()['peer_state'] == 'GOOD', 90)
    c1.settled()
    c1.call('close_channel', channel_point=st.ci_entry(PAYEE)['channel_point'])
    links = {}
    for i in FORWARDERS:
        peer = st.c[i]
        safety.fund_b(types.SimpleNamespace(b=peer), COINS_SAT)
        peer.call('setconfig', key='lightning_forward_payments', value='true')
        links[i] = Link(st.ci_entry(PAYEE)['port'], RELAY_PORT + i)
        got = peer.open_channel(f'{node[PAYEE]}@127.0.0.1:{links[i].port}', FORWARD_BTC)
        if got['error']:
            raise HarnessError(f'{ID}: C{i} could not open a channel to C{PAYEE}: {got["error"]}')
    for _ in range(4):
        safety.mine(1)
        time.sleep(2)
    for i in FORWARDERS:
        wait_until(f'the open channel C{i}–C{PAYEE}', lambda i=i: channels_with(st.c[i], node[PAYEE])
                   and channels_with(c1, node[i]), 60)
        wait_until(f'the app\'s channel with C{i}', lambda i=i: st.c[i].channel()['peer_state'] == 'GOOD', 90)
    _way.update(node=node, app=app, links=links)
    return _way


def next_path(ctx) -> list:
    """the payment to C1 whose first way in refuses while the person is away"""
    st = ctx.stand
    if _way.get('pid') == ctx.dev.pid():
        ctx.boot()                                # a refused way is left alone for an hour by the process that met it
    way = make_way(ctx)
    node, links, c1 = way['node'], way['links'], st.c[PAYEE]
    ctx.ensure_home()
    home = ready_to_pay(ctx)
    _way['pid'] = ctx.dev.pid()
    before = {i: side(st.c[i], node[PAYEE], way['app']) for i in FORWARDERS}
    inv = hold_invoice(c1, NEXT_BTC)
    open_invoice(ctx, inv)
    for i in FORWARDERS:                          # both links have just spoken: the peers will not ask while they are held
        r = st.c[i].call('lnpay', invoice=c1.call('add_request', amount='0.00000001', memo=MEMO, lightning=True)['lightning_invoice'])
        if not r.get('success'):
            raise HarnessError(f'{ID}: C{i} cannot pay C{PAYEE} over their channel: {r.get("log", [])[-1:]}')
        before[i] -= 1
    c1_before = side(c1, *(node[i] for i in FORWARDERS))
    app_before = {i: side(st.c[i], way['app']) for i in FORWARDERS}
    read = {'first': None, 'refused': None, 'next': None, 'taken': None, 'known': None}

    def app_side(i) -> int:
        # a forwarder's side of its channel with the app: it grows by the app's own signature and revocation, not by an HTLC settled
        # on the forwarder's word alone (the counters of what is in flight are at 0 already then)
        return sum(int(c['local_balance']) for c in channels_with(st.c[i], way['app']))

    def busy():
        # by its channel with the app: of the one with C1 a forwarder counts nothing before C1 has signed, and the relay holds that
        return next((i for i in FORWARDERS if in_flight(channels_with(st.c[i], way['app']))), None)
    try:
        for link in links.values():
            link.hold()
        press_pay(ctx)
        sampler, sent, left = yes_and_leave(ctx, st.ci_entry(FORWARDERS[0])['port'])
        first, read['first'] = look_until(sampler, busy, HELD_S)
        look_until(sampler, lambda: None, HOLD_S)
        if first is not None:
            second = next(i for i in FORWARDERS if i != first)
            c1.call('setconfig', key='test_fail_malformed_htlc', value='true')
            links[first].release()
            # refused at C1 and passed back by the forwarder (whether the app has heard it, its next attempt says)
            _, read['refused'] = look_until(sampler, lambda: not in_flight(
                channels_with(st.c[first], node[PAYEE]) + channels_with(st.c[first], way['app'])), sampler.t() + NEXT_S)
            c1.call('setconfig', key='test_fail_malformed_htlc', value='false')
            links[second].release()
            _, read['next'] = look_until(sampler, lambda: held(c1, inv), sampler.t() + NEXT_S)
            if read['next'] is not None:
                look_until(sampler, lambda: None, SETTLE_S)
                c1.call('settle_hold_invoice', preimage=inv['preimage'])
                read['taken'] = sampler.t()
                _, read['known'] = look_until(sampler, lambda: app_side(second) >= app_before[second] + NEXT_AMOUNT,
                                              sampler.t() + KNOWN_S, every=0.3)
        looks = list(sampler.looks)               # up to the outcome, as in the first pass
        gone = wait_gone(sampler, GONE_S)         # the person stays away until the wallet is at rest: the outcome is well before
    finally:
        c1.call('setconfig', key='test_fail_malformed_htlc', value='false')
        for link in links.values():
            link.release()
    read.update(back=sampler.t(), after=front_after(sampler, looks))
    page = come_back(ctx)
    if read['known'] is None:                     # the payment is ended before anything may follow this run
        end_it(c1, inv)
    away.back_home(ctx)
    home_after = wait_lightning(ctx, lambda n: home - n in FEE_COST, 30 if read['known'] else 5)
    after = {i: side(st.c[i], node[PAYEE], way['app']) for i in FORWARDERS}
    first = first or FORWARDERS[0]
    read.update(earned={('first' if i == first else 'second'): after[i] - before[i] for i in FORWARDERS},
                status=c1.call('check_hold_invoice', payment_hash=inv['hash']),
                c1=side(c1, *(node[i] for i in FORWARDERS)) - c1_before, process=judge_process(looks, sampler.pid0),
                page=judge_page(page, home, home_after, FEE_COST))
    return [Check('s35.next_path', *judge_next_path(read)),
            Check('s35.next_times', True, f'the Yes, {sent} s later the leave, {left} s later another app in front; from there: C{first} '
                  f'had the payment at +{read["first"]} s, its refusal passed back at +{read["refused"]} s, C{PAYEE} held it by the other '
                  f'way at +{read["next"]} s, the outcome known at +{read["known"]} s, the notification gone '
                  f'at +{gone} s, back at +{read["back"]} s; earned {read["earned"]} sat; Home {home} → {home_after}; {len(looks)} looks', diagnostic=True)]


def end_it(c1, inv: dict):
    """a payment of a failed run: taken if it comes to C1 within a minute, else its invoice is cancelled"""
    t0 = time.time()
    while time.time() - t0 < 60:
        status = c1.call('check_hold_invoice', payment_hash=inv['hash'])['status']
        if status == 'paid':
            c1.call('settle_hold_invoice', preimage=inv['preimage'])
            return
        if status == 'settled':
            return
        time.sleep(2)
    c1.call('cancel_hold_invoice', payment_hash=inv['hash'])


def run(ctx):
    ctx.ensure_home()
    ctx.ln_gate()
    checks = one_path(ctx)
    if not all(c.ok for c in checks):
        checks[0].evidence = ctx.save_evidence('s35-one-path')
    try:
        more = next_path(ctx)
    except HarnessError as x:
        x.checks = checks
        raise
    if not more[0].ok:
        more[0].evidence = ctx.save_evidence('s35-next-path')
    return checks + more
