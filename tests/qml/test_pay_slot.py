"""Platurum, track pay-slot (BR-680): the place above «Pay...» of the LNURL-pay page and of the offer page (M3PayNote) —
why «Pay...» is off, or the amount the press sends.

Behaviour; every expected value is a literal written here by hand (amounts, the pages' English sentences, 0 px).

Over the REAL objects, with the real pages, keys and presses of test_lnurl_pay_real_page and test_offer_pay_real_page
(imported; their docblocks say what stands in for the wallet and the network). Each step carries what the place must show
and whether «Pay...» is on; the amount shown is compared with the amount of the session the press made:
- L the LNURL page: the prefilled minimum; the press; «Can send» at 0 while the payment runs (E1: the amount stays); a
  refusal; then too much for «Can send»; the amount typed anew after the failure; nothing typed; above the range; the page
  opened again while its hidden payment runs, and once that ended; a comment too long; «Can send» tapped; the service's
  fixed amount; a fixed amount below 1 sat («0», «Pay...» off, no reason: the design's exception); paid — no place.
- W the REAL QEConfig in sat (test_lnurl_pay_real_page R6's wallet): sat typed, bitcoins typed into the sat field, a text
  that is no amount; the parse the field handed out deleted by a later parse; the base unit changed under a typed amount and
  under the service's fixed one.
- F the offer page: nothing typed; typed; typed × quantity; a quantity of 0; a note too long; more than «Can send»; a
  failure and another amount; the price × quantity with a fraction of a satoshi (E3); one item; the amount of a BIP21 URI;
  the offer opened again while its hidden payment runs.
- T typing valid → too much → empty → valid → a comment (a note), in a window as short as a page above the keyboard:
  «Pay...» and the scrolled content do not move, the place keeps its height.
Review round 1:
- N (A-F2) the offer page under which another wallet loads, Lightning not enabled in it (the object's wallet replaced, as
  the page's binding to Daemon.currentWallet replaces it): its reason first — before more than «Can send», a quantity not
  allowed, nothing typed —, «Pay...» off, no amount; the real object's predicates read at each step.
- O (A-F4) two reasons at once, the first of the page's order shown: a payment to the recipient still running from a page
  that was left, with more than «Can send» (and, on the offer, with nothing typed) → «still in progress»; on the LNURL
  page an amount above the range and above «Can send» → the range; the real object's predicates read at each step.
- B (B-F1, reviewer B's cell) after a failed press the offer page keeps its outcome; a quantity not allowed, more than «Can
  send», nothing typed, a note too long: each its reason with «Pay...» off; valid inputs between them: the amount, on.
Over the stand-ins of the objects (lnurl_pay_scene, offer_pay_scene) — these cells measure ONLY the page's mapping flag ->
text -> button and the geometry, never the flags against canPay (test_lnurl_pay_object, test_offer_pay_object and the
scenes above do):
- G both pages in a phone's window with the app's bar, at each text size, the keyboard open and closed, a long
  description: every reason — one of three lines among them; the offer's without Lightning too (A-F2) — and the amount
  whole: inside the panel, not elided, not under «Pay...», and each reason inside the place itself (B-F3); the place's
  height the same for all of them; the largest total in msat whole too; no QML message.
- P paid: no place; the outcome's sentence once on the page. While it runs, more than «Can send»: the amount (E1).
- K (A-F2) the reason of a wallet without Lightning taller than every other reason of the page: the place grows to hold it
  (it is among the reasons the place is kept for), on both pages.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from . import lnurl_pay_scene, offer_pay_scene
from . import test_lnurl_pay_real_page as lreal
from . import test_offer_pay_real_page as oreal
from .test_lnurl_pay_page import _STAND_INS as _L_STAND_INS
from .test_offer_pay_scenes import _STAND_INS as _O_STAND_INS
from .test_qml_max_switch_swipe import _SCRIPT
from .test_qml_keyboard_tap import M3, ROOT

T_OVER = 'This is more than you can send over Lightning right now.'
T_ELSEWHERE = 'A payment to this recipient is still in progress.'
T_NOLN = 'Lightning is not available for this wallet.'
T_ENTER = 'Enter the amount you want to send'
T_QUANTITY = 'This quantity is not allowed.'
T_NOTE = 'At most 64 characters, without control characters.'
T_RANGE = 'Amount must be between 0.00\u00a0000\u00a0100 and 0.00\u00a0100\u00a0000 BTC'
T_LEFT = '0 characters remaining'

ON, OFF, HIDDEN = 'on', 'off', 'hidden'   # «Pay...»


# --- over the real objects ---

def slot(r, pay):
    """what the place shows: (the reason, the amount with its unit, «Pay...»); None for what is not shown"""
    def seen(name, key):
        return r[name][key] if r[name] is not None and r[name]['shown'] else None
    button = r[pay]
    return (seen('payReason', 'text'), seen('payAmount', 'read'),
            HIDDEN if not button['shown'] else ON if button['enabled'] else OFF)


_BACK = '    function back() { stackView.pop() }\n'
_GEOMETRY = _BACK + r'''
    // where «Pay...» and the scrolled content stand, and the height of the place above it
    function place() {
        var s = _named('paySlot'), pay = _named('lnurlPay') || _named('offerPay')
        var f = (_named('lnurlStatus') || _named('offerStatus')).parent
        while (f && !(f.contentY !== undefined && f.contentHeight !== undefined && f.originY !== undefined))
            f = f.parent
        return JSON.stringify({ pay: pay.mapToItem(app.contentItem, 0, 0).y, contentY: f.contentY, view: f.height,
                                slot: s.height, overflows: f.contentHeight > f.height })
    }
'''


_SELECT = '        f.selectAll()\n'


def with_place(scene):
    for anchor in (_BACK, _SELECT):
        assert scene.count(anchor) == 1, anchor
    # nothing typed = the selected text deleted, as a person empties a field
    return scene.replace(_BACK, _GEOMETRY).replace(_SELECT, _SELECT + "        if (text === '')\n            tc.keyClick(Qt.Key_Backspace)\n")


def with_steps(tail, before, extra):
    """the driver of a real page with the steps of this file, and the place's geometry at every step"""
    for anchor in (before, "    r['object'] = obj()\n"):
        assert tail.count(anchor) == 1, anchor
    tail = tail.replace(before, extra + before)
    return tail.replace("    r['object'] = obj()\n", "    r['object'] = obj()\n"
                        "    r['place'] = json.loads(w.place()) if w.property('stack').property('depth') > 1 else None\n")


_L_REQUESTS = {
    # a range up to more than «Can send» (a recipient of its own)
    'wide': dict(text='bar@coffee.example', first='https://coffee.example/.well-known/lnurlp/bar',
                 callback='https://coffee.example/cb', lo=100, hi=1_000_000, comment=10),
    'nothing': dict(text='zero@coffee.example', first='https://coffee.example/.well-known/lnurlp/zero',
                    callback='https://coffee.example/cb', lo=0, hi=0, comment=0),
}
_L_EXTRA = r'''    if 'unit' in step:
        objs[0].baseUnit = step['unit']
    if step.get('parse'):   # another parse of Config: it deletes the amount the field handed out
        r = objs[0].unitsToSats('1')
'''
_L_TAIL = (f"args['requests'].update({_L_REQUESTS!r})\n"
           + with_steps(lreal._TAIL, "    if step.get('back'):\n", _L_EXTRA))

_O_OFFERS = {
    'odd': oreal._offer(offer_amount=1_000_001, offer_quantity_max=5, offer_description='beans'),   # msat
    'uri': 'bitcoin:?amount=0.00002500&lno=' + oreal._offer(offer_description='jar'),
}
# the press's session goes live, as QEWallet schedules it (the harness records it only)
_O_EXTRA = r'''    if step.get('live'):
        assert PAGES[-1]._session.try_start()
'''
_O_TAIL = (f"args['offers'].update({_O_OFFERS!r})\n"
           + with_steps(oreal._TAIL, "    if step.get('back'):\n", _O_EXTRA))


def run_lnurl(steps, tail=_L_TAIL, **kw):
    return lreal.run([s for s, _ in steps], scene=with_place(lreal._SCENE), tail=tail, **kw)


def run_offer(steps, tail=_O_TAIL, **kw):
    return oreal.run([s for s, _ in steps], scene=with_place(oreal._SCENE), tail=tail, **kw)


# (review round 1) the predicates of the reasons as the real object holds them after each step — the premise of a step
# where two reasons hold at once
_FLAGS = r'''
def flags(names):
    try:
        return {n: getattr(PAGES[-1], n) for n in names} if PAGES else None
    except RuntimeError:
        return None


'''


def with_flags(tail, names):
    anchor = "    r['object'] = obj()\n"
    assert tail.count(anchor) == 1, anchor
    return _FLAGS + tail.replace(anchor, anchor + f"    r['flags'] = flags({list(names)!r})\n")


# (review round 1, A-F2) another wallet of the person's loads under the offer page: the page's binding to
# Daemon.currentWallet hands it to the object (its wallet setter); Lightning is not enabled in it
_NO_LIGHTNING = r'''
class WalletWithoutLightning(Wallet):
    wallet = types.SimpleNamespace(lnworker=None)   # its own (a session keys on it)
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return False
    def lightning_can_send_msat(self): return 0   # (as QEWallet.lightning_can_send_msat without Lightning)


'''
_O_SWITCH = r'''    if step.get('noLightning'):
        PAGES[-1].wallet = WalletWithoutLightning()
'''
L_FLAGS = ('busyElsewhere', 'amountValid', 'overCanSend')
O_FLAGS = ('noLightningText', 'busyElsewhere', 'quantityValid', 'totalKnown', 'overCanSend', 'canPay')
_L_TAIL_FLAGS = (f"args['requests'].update({_L_REQUESTS!r})\n"
                 + with_flags(with_steps(lreal._TAIL, "    if step.get('back'):\n", _L_EXTRA), L_FLAGS))
_O_TAIL_FLAGS = (f"args['offers'].update({_O_OFFERS!r})\n" + _NO_LIGHTNING
                 + with_flags(with_steps(oreal._TAIL, "    if step.get('back'):\n", _O_EXTRA + _O_SWITCH), O_FLAGS))


REFUSED = ['refused', lreal.T_REFUSED]

# (the step, what the place shows after it)
L_STEPS = [
    ({'open': 'address'}, (None, '0.00000100BTC', ON)),                                              # 0
    ({'tap': 'lnurlPay'}, (None, '0.00000100BTC', HIDDEN)),                                          # 1
    ({'canSend': 0}, (None, '0.00000100BTC', HIDDEN)),                                               # 2  (E1)
    ({'finish': REFUSED}, (T_OVER, None, OFF)),                                                      # 3
    ({'canSend': 250_000}, (None, '0.00000100BTC', ON)),                                             # 4
    ({'type': ['lnurlAmountField', '0.0009']}, (None, '0.00090000BTC', ON)),                         # 5
    ({'type': ['lnurlAmountField', '']}, (T_RANGE, None, OFF)),                                      # 6
    ({'type': ['lnurlAmountField', '0.0011']}, (T_RANGE, None, OFF)),                                # 7
    ({'type': ['lnurlAmountField', '0.00007']}, (None, '0.00007000BTC', ON)),                        # 8
    ({'type': ['lnurlComment', '12345678901']}, (T_LEFT, None, OFF)),                                # 9
    ({'type': ['lnurlComment', 'tip']}, (None, '0.00007000BTC', ON)),                                # 10
    ({'tap': 'lnurlPay'}, (None, '0.00007000BTC', HIDDEN)),                                          # 11
    ({'tap': 'lnurlCancel'}, None),                                                                  # 12 («Hide»)
    ({'open': 'address'}, (T_ELSEWHERE, None, OFF)),                                                 # 13
    ({'finish': REFUSED}, (None, '0.00000100BTC', ON)),                                              # 14
    ({'click': 'amountLimitSend'}, (None, '0.00100000BTC', ON)),                                     # 15 (the maximum)
    ({'tap': 'lnurlPay'}, (None, '0.00100000BTC', HIDDEN)),                                          # 16
    ({'finish': ['ok', True]}, (None, None, ON)),                                                    # 17 («Done»)
    ({'open': 'idn'}, (None, '0.00000900BTC', ON)),                                                  # 18
    ({'tap': 'lnurlPay'}, (None, '0.00000900BTC', HIDDEN)),                                          # 19
    ({'open': 'nothing'}, (None, '0.00000000BTC', OFF)),                                             # 20
]

W_STEPS = [
    ({'open': 'address'}, (None, '100sat', ON)),                                                     # 0
    ({'type': ['lnurlAmountField', '7000']}, (None, '7000sat', ON)),                                 # 1
    ({'type': ['lnurlAmountField', '00015']}, ('Amount must be between 100 and 100\u00a0000 sat', None, OFF)),   # 2
    ({'type': ['lnurlAmountField', '0.00005']}, (None, '5000sat', ON)),                              # 3
    ({'parse': True}, (None, '5000sat', ON)),                                                        # 4
    ({'tap': 'lnurlPay', 'until': 'done'}, (None, '5000sat', ON)),                                   # 5
    ({'type': ['lnurlAmountField', '7000']}, (None, '7000sat', ON)),                                 # 6
    ({'unit': 'BTC'}, (None, '0.00007000BTC', ON)),                                                  # 7
    ({'tap': 'lnurlPay', 'until': 'done'}, (None, '0.00007000BTC', ON)),                             # 8
    ({'open': 'idn'}, (None, '0.00000900BTC', ON)),                                                  # 9
    ({'unit': 'sat'}, (None, '900sat', ON)),                                                         # 10
]

F_STEPS = [
    ({'open': 'free'}, (T_ENTER, None, OFF)),                                                        # 0
    ({'type': ['offerAmountField', '0.001']}, (None, '0.00100000000BTC', ON)),                       # 1
    ({'type': ['offerQuantity', '2']}, (None, '0.00200000000BTC', ON)),                              # 2
    ({'type': ['offerQuantity', '0']}, (T_QUANTITY, None, OFF)),                                     # 3
    ({'type': ['offerQuantity', '3']}, (T_OVER, None, OFF)),                                         # 4
    ({'type': ['offerQuantity', '2']}, (None, '0.00200000000BTC', ON)),                              # 5
    ({'type': ['offerNote', 'n' * 65]}, (T_NOTE, None, OFF)),                                        # 6
    ({'type': ['offerNote', 'thanks']}, (None, '0.00200000000BTC', ON)),                             # 7
    ({'click': 'offerPay'}, (None, '0.00200000000BTC', HIDDEN)),                                     # 8
    ({'outcome': [False, 'nope (cell)']}, (None, '0.00200000000BTC', ON)),                           # 9
    ({'type': ['offerAmountField', '0.0005']}, (None, '0.00100000000BTC', ON)),                      # 10
    ({'click': 'offerPay'}, (None, '0.00100000000BTC', HIDDEN)),                                     # 11
    ({'outcome': [True, 'Payment succeeded']}, (None, None, ON)),                                    # 12 («Done»)
    ({'open': 'odd'}, (None, '0.00001000001BTC', ON)),                                               # 13
    ({'type': ['offerQuantity', '3']}, (None, '0.00003000003BTC', ON)),                              # 14
    ({'click': 'offerPay', 'live': True}, (None, '0.00003000003BTC', HIDDEN)),                       # 15
    ({'click': 'offerCancel'}, None),                                                                # 16 («Hide»)
    ({'open': 'odd'}, (T_ELSEWHERE, None, OFF)),                                                     # 17
    ({'open': 'single'}, (None, '0.00001000000BTC', ON)),                                            # 18
    ({'click': 'offerPay'}, (None, '0.00001000000BTC', HIDDEN)),                                     # 19
    ({'open': 'uri'}, (None, '0.00002500000BTC', ON)),                                               # 20
    ({'click': 'offerPay'}, (None, '0.00002500000BTC', HIDDEN)),                                     # 21
]

HEIGHT_ABOVE_KEYBOARD = 341   # a page in a phone's window with its bar and its keyboard
T_L_STEPS = [
    ({'open': 'wide'}, None),
    ({'type': ['lnurlAmountField', '0.0009']}, (None, '0.00090000BTC', ON)),                         # 1
    ({'type': ['lnurlAmountField', '0.009']}, (T_OVER, None, OFF)),                                  # 2
    ({'type': ['lnurlAmountField', '']}, ('Amount must be between 0.00\u00a0000\u00a0100 and 0.01\u00a0000\u00a0000 BTC',
                                          None, OFF)),                                               # 3
    ({'type': ['lnurlAmountField', '0.00007']}, (None, '0.00007000BTC', ON)),                        # 4
    ({'type': ['lnurlComment', 'tip']}, (None, '0.00007000BTC', ON)),                                # 5
    ({'type': ['lnurlComment', '12345678901']}, (T_LEFT, None, OFF)),                                # 6
]
T_O_STEPS = [
    ({'open': 'uri'}, None),
    ({'type': ['offerAmountField', '0.0009']}, (None, '0.00090000000BTC', ON)),                      # 1
    ({'type': ['offerAmountField', '0.009']}, (T_OVER, None, OFF)),                                  # 2
    ({'type': ['offerAmountField', '']}, (T_ENTER, None, OFF)),                                      # 3
    ({'type': ['offerAmountField', '0.00007']}, (None, '0.00007000000BTC', ON)),                     # 4
    ({'type': ['offerNote', 'thanks']}, (None, '0.00007000000BTC', ON)),                             # 5
    ({'type': ['offerNote', 'n' * 65]}, (T_NOTE, None, OFF)),                                        # 6
]


class _Expected:

    def assert_steps(self, steps, results, pay, first, last):
        want = [(i, steps[i][1]) for i in range(first, last + 1)]
        self.assertEqual(want, [(i, None if want_i is None else slot(results[i], pay)) for i, want_i in want])


class TestLnurlPayPlace(_Expected, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run_lnurl(L_STEPS)

    def test_l_the_press_and_can_send_falling_under_it(self):
        self.assert_steps(L_STEPS, self.r, 'lnurlPay', 0, 4)
        self.assertEqual('requesting', self.r[2]['object']['state'])

    def test_l_typed_after_a_failure(self):
        self.assert_steps(L_STEPS, self.r, 'lnurlPay', 5, 11)

    def test_l_the_hidden_payment(self):
        self.assert_steps(L_STEPS, self.r, 'lnurlPay', 12, 15)

    def test_l_paid_and_fixed(self):
        self.assert_steps(L_STEPS, self.r, 'lnurlPay', 16, 20)
        self.assertEqual([False, True], [self.r[i]['paySlot']['shown'] for i in (17, 18)])

    def test_l_the_amounts_sent(self):
        # sat, of the sessions made at the steps 1, 11, 16, 19
        self.assertEqual([[100, None], [7_000, 'tip'], [100_000, None], [900, None]], self.r[-1]['presses'])
        self.assertEqual([], self.r[-1]['pyErrors'])


class TestLnurlPayPlaceInSat(_Expected, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run_lnurl(W_STEPS, whole=True)

    def test_w_the_place(self):
        self.assert_steps(W_STEPS, self.r, 'lnurlPay', 0, 10)

    def test_w_the_amounts_sent(self):
        self.assertEqual(([5_000_000, 7_000_000], [5_000_000, 7_000_000], []),
                         (self.r[-1]['asked'], self.r[-1]['sent'], self.r[-1]['pyErrors']))   # msat


class TestOfferPayPlace(_Expected, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run_offer(F_STEPS)

    def test_f_typed(self):
        self.assert_steps(F_STEPS, self.r, 'offerPay', 0, 7)

    def test_f_the_press_and_another_after_the_failure(self):
        self.assert_steps(F_STEPS, self.r, 'offerPay', 8, 12)
        self.assertFalse(self.r[12]['paySlot']['shown'])

    def test_f_price_and_quantity_and_the_hidden_payment(self):
        self.assert_steps(F_STEPS, self.r, 'offerPay', 13, 17)

    def test_f_one_item_and_a_uri(self):
        self.assert_steps(F_STEPS, self.r, 'offerPay', 18, 21)

    def test_f_the_label(self):
        self.assertEqual(['Total', 'Total', 'Amount to send', 'Amount to send'],
                         [self.r[i]['payAmountLabel']['text'] for i in (1, 14, 18, 20)])

    def test_f_the_amounts_sent(self):
        self.assertEqual([[200_000_000, 2, 'thanks'], [100_000_000, 2, 'thanks'], [3_000_003, 3, None],
                          [1_000_000, None, None], [2_500_000, None, None]], self.r[-1]['presses'])   # msat


class TestTypingMovesNothing(_Expected, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.lnurl = run_lnurl(T_L_STEPS, height=HEIGHT_ABOVE_KEYBOARD)
        cls.offer = run_offer(T_O_STEPS, height=HEIGHT_ABOVE_KEYBOARD)

    def assert_still(self, r):
        first = r[0]['place']
        self.assertTrue(first['overflows'], first)   # (the premise: a content that could scroll)
        self.assertEqual([(0, 0, 0)] * 7,
                         [(s['place']['pay'] - first['pay'], s['place']['contentY'] - first['contentY'],
                           s['place']['slot'] - first['slot']) for s in r])

    def test_t_lnurl(self):
        self.assert_steps(T_L_STEPS, self.lnurl, 'lnurlPay', 1, 6)
        self.assert_still(self.lnurl)

    def test_t_offer(self):
        self.assert_steps(T_O_STEPS, self.offer, 'offerPay', 1, 6)
        self.assert_still(self.offer)


# (review round 1, A-F2) the offer page under which a wallet without Lightning loads
N_STEPS = [
    ({'open': 'free'}, (T_ENTER, None, OFF)),                                                        # 0
    ({'type': ['offerAmountField', '0.001']}, (None, '0.00100000000BTC', ON)),                       # 1
    ({'noLightning': True}, (T_NOLN, None, OFF)),                                                    # 2  (and over «Can send»)
    ({'type': ['offerQuantity', '0']}, (T_NOLN, None, OFF)),                                         # 3  (and the quantity)
    ({'type': ['offerQuantity', '1']}, (T_NOLN, None, OFF)),                                         # 4
    ({'type': ['offerAmountField', '']}, (T_NOLN, None, OFF)),                                       # 5  (and nothing typed)
]


class TestOfferWithoutLightning(_Expected, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run_offer(N_STEPS, tail=_O_TAIL_FLAGS)

    def test_n_the_reason_comes_first(self):
        self.assert_steps(N_STEPS, self.r, 'offerPay', 1, 5)

    def test_n_the_premises(self):
        # the real object: its reason, «Pay» off, and the other reason each step adds
        self.assertEqual([('', True, True, True, False), (T_NOLN, False, True, True, True),
                          (T_NOLN, False, False, False, False), (T_NOLN, False, True, True, True),
                          (T_NOLN, False, True, False, False)],
                         [(f['noLightningText'], f['canPay'], f['quantityValid'], f['totalKnown'], f['overCanSend'])
                          for f in (self.r[i]['flags'] for i in range(1, 6))])


# (review round 1, A-F4) the order of the reasons where two hold at once (plan D2: the first that holds is shown)
LO_STEPS = [
    ({'open': 'address'}, (None, '0.00000100BTC', ON)),                                              # 0
    ({'tap': 'lnurlPay'}, (None, '0.00000100BTC', HIDDEN)),                                          # 1
    ({'tap': 'lnurlCancel'}, None),                                                                  # 2  («Hide»)
    ({'open': 'address'}, (T_ELSEWHERE, None, OFF)),                                                 # 3
    ({'canSend': 0}, (T_ELSEWHERE, None, OFF)),                                                      # 4  busy + over
    ({'finish': REFUSED}, (T_OVER, None, OFF)),                                                      # 5  over alone
    ({'type': ['lnurlAmountField', '0.003']}, (T_RANGE, None, OFF)),                                 # 6  range + over
]
OO_STEPS = [
    ({'open': 'free'}, (T_ENTER, None, OFF)),                                                        # 0
    ({'type': ['offerAmountField', '0.001']}, (None, '0.00100000000BTC', ON)),                       # 1
    ({'click': 'offerPay', 'live': True}, (None, '0.00100000000BTC', HIDDEN)),                       # 2
    ({'click': 'offerCancel'}, None),                                                                # 3  («Hide»)
    ({'open': 'free'}, (T_ELSEWHERE, None, OFF)),                                                    # 4  busy + nothing typed
    ({'type': ['offerAmountField', '0.003']}, (T_ELSEWHERE, None, OFF)),                             # 5  busy + over
]


class TestTheOrderOfTheReasons(_Expected, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.lnurl = run_lnurl(LO_STEPS, tail=_L_TAIL_FLAGS)
        cls.offer = run_offer(OO_STEPS, tail=_O_TAIL_FLAGS)

    def test_o_lnurl(self):
        self.assert_steps(LO_STEPS, self.lnurl, 'lnurlPay', 3, 6)

    def test_o_lnurl_premises(self):
        # (busy elsewhere, the amount in the range, more than «Can send») of the real object
        self.assertEqual([(True, True, False), (True, True, True), (False, True, True), (False, False, True)],
                         [tuple(self.lnurl[i]['flags'][k] for k in L_FLAGS) for i in range(3, 7)])

    def test_o_offer(self):
        self.assert_steps(OO_STEPS, self.offer, 'offerPay', 4, 5)

    def test_o_offer_premises(self):
        # (busy elsewhere, a total, more than «Can send») of the real object
        self.assertEqual([(True, False, False), (True, True, True)],
                         [(f['busyElsewhere'], f['totalKnown'], f['overCanSend'])
                          for f in (self.offer[i]['flags'] for i in (4, 5))])


# (review round 1, B-F1) reviewer B's cell: after a FAILED payment the offer page keeps its outcome (state 'done') and the
# person edits again; «Pay...» is off exactly when the place above it gives the reason. The offer without an amount
# ('free', a quantity without upper bound); an amount typed; «Pay...»; the press fails; then a quantity not allowed, a
# total above the stand-in wallet's «Can send», an empty amount, a note too long — each must name its reason with «Pay...»
# off; valid inputs in between show the amount with «Pay...» on
B_STEPS = [
    ({'open': 'free'}, (T_ENTER, None, OFF)),                                                        # 0
    ({'type': ['offerAmountField', '0.001']}, (None, '0.00100000000BTC', ON)),                       # 1
    ({'click': 'offerPay'}, (None, '0.00100000000BTC', HIDDEN)),                                     # 2
    ({'outcome': [False, 'nope (cell)']}, (None, '0.00100000000BTC', ON)),                           # 3 the failure
    ({'type': ['offerQuantity', '0']}, (T_QUANTITY, None, OFF)),                                     # 4
    ({'type': ['offerQuantity', '3']}, (T_OVER, None, OFF)),                                         # 5
    ({'type': ['offerQuantity', '1']}, (None, '0.00100000000BTC', ON)),                              # 6
    ({'type': ['offerAmountField', '']}, (T_ENTER, None, OFF)),                                      # 7
    ({'type': ['offerAmountField', '0.001']}, (None, '0.00100000000BTC', ON)),                       # 8
    ({'type': ['offerNote', 'n' * 65]}, (T_NOTE, None, OFF)),                                        # 9
]


class TestOfferReasonsAfterAFailure(_Expected, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run_offer(B_STEPS)

    def test_the_premise_the_failure_stays_on_the_page(self):
        self.assertEqual(['done'] * 7, [self.r[i]['object']['state'] for i in range(3, 10)])
        self.assertEqual([True] * 7, [self.r[i]['offerStatus']['shown'] for i in range(3, 10)])

    def test_after_a_failure_off_exactly_with_a_reason(self):
        self.assert_steps(B_STEPS, self.r, 'offerPay', 3, 9)


# --- over the stand-ins: the geometry ---

_PHONE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 640
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property real keyboard: 0
    property Item keyboardFreeZone: zone
    Item { id: zone; width: app.width; height: app.height - app.keyboard; property string state: ''; property bool held: false }
    function handleAuthRequired(obj, method, message) { }
    M3TopAppBar { id: bar; width: app.width; title: page.title; showBack: true; showOverflow: false }
    %PAGE% { id: page; y: bar.height; width: app.width; height: zone.height - bar.height }

    function _all(item, pred, acc) {
        if (!item)
            return acc
        if (pred(item))
            acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _all(kids[i], pred, acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _all(item.contentItem, pred, acc)
        return acc
    }
    function _named(name) { return _all(page, function(x) { return x.objectName === name }, [])[0] }
    function _shown(item) {
        for (var p = item; p; p = p.parent)
            if (!p.visible)
                return false
        return true
    }
    function _texts(item) {
        return _all(item, function(x) { return x.contentWidth !== undefined && x.truncated !== undefined
                                                && x.lineCount !== undefined && x.text !== '' && _shown(x) }, [])
    }
    function _read(t) { return ('' + t).replace(/<[^>]*>/g, '').replace(/&nbsp;|\u00a0/g, ' ') }
    function measure() {
        var s = _named('paySlot'), pay = _named('%PRE%Pay'), f = _named('%PRE%Status').parent
        while (f && !(f.contentY !== undefined && f.contentHeight !== undefined && f.originY !== undefined))
            f = f.parent
        var top = f.mapToItem(null, 0, f.height).y   // the panel begins where the scrolled content ends
        var payTop = pay.mapToItem(null, 0, 0).y
        var slotTop = s.mapToItem(null, 0, 0).y, slotBottom = slotTop + s.height   // (review round 1, B-F3)
        var texts = _texts(s).map(function(t) {
            var y = t.mapToItem(null, 0, 0).y, x = t.mapToItem(null, 0, 0).x
            return { text: _read(t.text), lines: t.lineCount,
                     whole: !t.truncated && t.contentWidth <= t.width + 0.5 && t.contentHeight <= t.height + 0.5,
                     inside: x >= 0 && x + t.width <= app.width + 0.5 && y >= top - 0.01 && y + t.height <= payTop + 0.01,
                     inSlot: y >= slotTop - 0.01 && y + t.height <= slotBottom + 0.01 }
        })
        var every = _texts(page).map(function(t) { return _read(t.text) })
        return JSON.stringify({ texts: texts, slot: _shown(s) ? s.height : null, pay: payTop, payOn: pay.enabled,
                                payInside: payTop + pay.height <= zone.height, view: f.height, longer: f.contentHeight > f.height,
                                every: every })
    }
}
'''

_PHONE_TAIL = r'''
def spin(seconds):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.003)


results = []
for step in args['steps']:
    if 'keyboard' in step:
        w.setProperty('keyboard', step['keyboard'])
    STUBS[0].set(step.get('set', {}))
    spin(0.25)
    results.append(json.loads(w.measure()))
print('JSON ' + json.dumps({'results': results}), flush=True)
os._exit(0)
'''

# the wallet, Config's msat amounts, the fiat object's signals the LNURL page listens to
_PHONE_STAND_INS = _O_STAND_INS + (_L_STAND_INS[2],)
# the stand-in Config's msat amounts, exact and in the app's groups
_EXACT_MSAT = ("return '%.11f' % (v.msatsInt / 1e11)",
               "return ('{:,}'.format(v.msatsInt // 10**11).replace(',', '\\u00a0') + '.' + '%02d\\u00a0%03d\\u00a0%03d\\u00a0%03d'\n"
               "                                                       % (v.msatsInt // 10**9 % 100, v.msatsInt // 10**6 % 1000,"
               " v.msatsInt // 1000 % 1000, v.msatsInt % 1000))")

KEYBOARD = 235   # dp: a phone's keyboard (test_qml_keyboard_tap: the window without the zone above it)
DESCRIPTION = 'Fresh coffee, cakes and breakfast by the river, served every day from early morning until late. ' * 5
# a translation that needs three lines in 360 dp at the ordinary text size
T_LONG = ('Dieser Betrag übersteigt den Betrag, den Sie im Augenblick über Lightning senden können, denn ein Teil des '
          'Guthabens Ihrer Kanäle ist für laufende Zahlungen und für Gebühren zurückgelegt.')
LONG = ['OfferPayPage', T_OVER, T_LONG]
LARGEST_MSAT = 2_099_999_999_999_999_999   # 1 msat below all bitcoins

_EDIT = {'busyElsewhere': False, 'overCanSend': False, 'canPay': False}
PAGES = {
    'lnurl': dict(page='LnurlPayPage', prefix='lnurl', stand_in=lnurl_pay_scene,
                  base=dict(_EDIT, description=DESCRIPTION, commentAllowed=140, commentLength=0, hasFixedAmount=True, fixedSat=900),
                  reasons=[({'noLightningText': T_NOLN}, T_NOLN), ({'noLightningText': '', 'busyElsewhere': True}, T_ELSEWHERE),
                           ({'busyElsewhere': False, 'overCanSend': True}, T_LONG),
                           ({'overCanSend': False, 'commentValid': False, 'commentLength': 141}, T_LEFT)],
                  back={'commentValid': True, 'commentLength': 0, 'canPay': True},
                  amount=['Amount to send', '0.00 000 900', 'BTC']),
    'range': dict(page='LnurlPayPage', prefix='lnurl', stand_in=lnurl_pay_scene,
                  base=dict(_EDIT, description=DESCRIPTION, minSat=100, maxSat=100_000),
                  reasons=[({'amountValid': False}, 'Amount must be between 0.00 000 100 and 0.00 100 000 BTC'), ({'amountValid': True, 'overCanSend': True}, T_LONG)],
                  back={'overCanSend': False, 'canPay': True},
                  # (the field prefilled with the stand-in's minimum when the page was made: 1 sat)
                  amount=['Amount to send', '0.00 000 001', 'BTC']),
    'offer': dict(page='OfferPayPage', prefix='offer', stand_in=offer_pay_scene,
                  base=dict(_EDIT, description=DESCRIPTION, quantityShown=True, quantityMax=0, totalKnown=True,
                            totalMsat=LARGEST_MSAT),
                  reasons=[({'noLightningText': T_NOLN}, T_NOLN), ({'noLightningText': '', 'busyElsewhere': True}, T_ELSEWHERE),
                           ({'busyElsewhere': False, 'quantityValid': False}, T_QUANTITY),
                           ({'quantityValid': True, 'totalKnown': False}, T_ENTER),
                           ({'totalKnown': True, 'overCanSend': True}, T_LONG),
                           ({'overCanSend': False, 'noteValid': False}, T_NOTE)],
                  back={'noteValid': True, 'canPay': True},
                  amount=['Total', '20 999 999.99 999 999 999', 'BTC']),
}


def run_phone(what, percent, steps):
    """-> (results, the QML messages naming the pages or the place)"""
    spec = PAGES[what]
    script = _SCRIPT
    for old, new in _PHONE_STAND_INS + (_EXACT_MSAT,):
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    script = spec['stand_in'].with_stub(script[:script.index('results = []')]) + _PHONE_TAIL
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(_PHONE.replace('%PAGE%', spec['page']).replace('%PRE%', spec['prefix']))
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': percent, 'phone': 1.0, 'ru': [lreal.PLURAL, LONG], 'steps': steps}
        proc = subprocess.run([sys.executable, '-c', script, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=300, cwd=ROOT)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    print('PAY-SLOT', what, percent, json.dumps(out['results']))
    return out['results'], [x for x in proc.stderr.splitlines()
                            if any(name in x for name in ('M3PayNote.qml', 'LnurlPayPage.qml', 'OfferPayPage.qml'))]


class TestThePlaceIsWhole(unittest.TestCase):
    maxDiff = None
    PERCENTS = (100, 125, 150)

    @classmethod
    def setUpClass(cls):
        cases = [(what, percent) for what in PAGES for percent in cls.PERCENTS]

        def one(case):
            spec = PAGES[case[0]]
            round_ = [{'set': s} for s, _ in spec['reasons']] + [{'set': spec['back']}]
            steps = [{'set': spec['base']}] + round_
            return run_phone(*case, steps + [{'keyboard': KEYBOARD, 'set': {'canPay': False}}] + round_)
        with ThreadPoolExecutor(3) as pool:
            cls.out = dict(zip(cases, pool.map(one, cases)))

    def rounds(self, case):
        """the results without the keyboard and with it: every reason, then the amount"""
        r, n = self.out[case][0], len(PAGES[case[0]]['reasons']) + 1
        return r[1:n + 1], r[n + 2:]

    def test_g_every_reason_whole(self):
        for case in self.out:
            want = [[text] for _, text in PAGES[case[0]]['reasons']]
            for keyboard, results in enumerate(self.rounds(case)):
                with self.subTest(case=case, keyboard=keyboard):
                    got = results[:-1]
                    self.assertEqual(want, [[t['text'] for t in r['texts']] for r in got])
                    self.assertEqual([(True, True, True, False, True)] * len(want),
                                     [(r['texts'][0]['whole'], r['texts'][0]['inside'], r['texts'][0]['inSlot'], r['payOn'],
                                       r['payInside']) for r in got])

    def test_g_the_amount_whole(self):
        for case in self.out:
            for keyboard, results in enumerate(self.rounds(case)):
                with self.subTest(case=case, keyboard=keyboard):
                    r = results[-1]
                    self.assertEqual(PAGES[case[0]]['amount'], [t['text'] for t in r['texts']])
                    self.assertEqual(([(True, True)] * 3, True, True),
                                     ([(t['whole'], t['inside']) for t in r['texts']], r['payOn'], r['payInside']))

    def test_g_the_premises(self):
        # a description longer than the view above the panel, a reason of three lines or more
        for case in self.out:
            for keyboard, results in enumerate(self.rounds(case)):
                with self.subTest(case=case, keyboard=keyboard):
                    self.assertEqual([True] * len(results), [r['longer'] for r in results])
                    self.assertGreaterEqual(max(t['lines'] for r in results for t in r['texts']), 3)

    def test_g_nothing_moves_from_one_to_the_next(self):
        for case in self.out:
            for keyboard, results in enumerate(self.rounds(case)):
                with self.subTest(case=case, keyboard=keyboard):
                    first = results[0]
                    self.assertEqual([(0, 0, 0)] * len(results),
                                     [(r['slot'] - first['slot'], r['pay'] - first['pay'], r['view'] - first['view'])
                                      for r in results])

    def test_g_no_qml_message(self):
        self.assertEqual([], sorted({(case[0], x) for case, (_, err) in self.out.items() for x in err}))


class TestPaidAndRunning(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        running = {'state': 'paying', 'overCanSend': True, 'canPay': False}
        paid = {'state': 'done', 'paid': True, 'overCanSend': False, 'outcomeText': 'Payment succeeded'}
        cls.r = {what: run_phone(what, 100, [{'set': PAGES[what]['base']}, {'set': running}, {'set': paid}])[0]
                 for what in ('lnurl', 'offer')}

    def test_p_the_amount_while_it_runs(self):
        self.assertEqual({'lnurl': PAGES['lnurl']['amount'], 'offer': PAGES['offer']['amount']},
                         {what: [t['text'] for t in r[1]['texts']] for what, r in self.r.items()})

    def test_p_no_place_once_paid(self):
        self.assertEqual({'lnurl': (None, [], 1), 'offer': (None, [], 1)},
                         {what: (r[2]['slot'], r[2]['texts'], r[2]['every'].count('Payment succeeded'))
                          for what, r in self.r.items()})


# (review round 1, A-F2) the reason of a wallet without Lightning is kept for as well: a translation of it taller than every
# other reason of the page makes the place higher and lies inside it
T_NOLN_LONG = T_LONG + ' ' + T_LONG


class TestTheNoLightningReasonIsKept(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = {what: run_phone(what, 100, [{'set': PAGES[what]['base']}, {'set': {'noLightningText': T_NOLN_LONG}}])[0]
                 for what in ('lnurl', 'offer')}

    def test_k_whole_inside_the_place(self):
        self.assertEqual({'lnurl': [(T_NOLN_LONG, True, True, True)], 'offer': [(T_NOLN_LONG, True, True, True)]},
                         {what: [(t['text'], t['whole'], t['inside'], t['inSlot']) for t in r[1]['texts']]
                          for what, r in self.r.items()})

    def test_k_the_premise_taller_than_the_other_reasons(self):
        # the place was kept for the tallest of the others (the long «more than Can send») before the reason came
        self.assertEqual({'lnurl': True, 'offer': True}, {what: r[1]['slot'] > r[0]['slot'] for what, r in self.r.items()})


if __name__ == '__main__':
    unittest.main()
