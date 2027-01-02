"""Platurum, track one-coin (BR-882, BR-885, BR-887): the same on the app's own pages and windows.

Behaviour: the stories of test_qml_second_link (WalletMainView, PaymentFlow, InvoicePage, ConfirmTxDialog, real clicks, a real
wallet with two coins of 300 000 sat, a stand-in network; 5 sat/vB), with one step more: «under» — the page on top asks for its
payment while a window lies over it (what an accessibility press or a lost focus does on a computer). What the network of the
scene answers: «untold»: the server accepted and has not told the wallet; «told», «replaced», «denied»: what it says then.
- TestTwoPayments (BR-882): one coin, equal coins, a window opened before; Max.
- TestWhatWasTyped (BR-882).
- TestOneWindowAnInvoice (BR-887). TestTheShownStatus (BR-885).
Expected values: literals.
"""
from unittest import mock

from . import test_qml_second_link as scene
from .test_qml_bg_notify import NB
from .test_qml_second_link import SAVE, SAVE_WATCH, SEND, SHARE, cosigner, onchain, watchonly

CLOSE = ['click', 'Close']
HELD = 'Held for a pending transaction: '
A0 = (['link', 'A0'], ['type', 'amount', '400000'], ['click', 'Pay...'], *SEND, CLOSE)   # both coins (steps 0-6)
SENT_A = ('A', 400_000)


def _with(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new + old)


_SCENE = _with(scene._SCENE, "    function back() { mainStackView.pop(); return '1' }\n", """
    function payUnder() { mainStackView.currentItem.doPay(); return '1' }
    // the status card of the invoice page on top: its colour is the one of «in progress», its busy mark, its icon; the limit
    // that can be tapped, the note under a locked amount
    function card() {
        var p = mainStackView.currentItem
        if (!p || p.m3InvoicePage !== true) return JSON.stringify(null)
        var busy = _find(p, function(i) { return i.animating !== undefined && i.phase !== undefined })
        var card = busy
        while (card && card.contentColor === undefined) card = card.parent
        var note = _find(p, function(i) { return i.objectName === 'amountTakenNote' })
        return JSON.stringify({ busy: busy !== null, colour: card !== null && Qt.colorEqual(card.color, m3.secondaryContainer),
                                tap: p._limitTappable === true, note: note !== null })
    }
""")
_DRIVER = _with(_with(scene._DRIVER, "      elif op == 'quote':", "      elif op == 'under': w.payUnder(); settle(0.8); r = None\n"),
                "    s = json.dumps(r)\n", "    r['card'], r['inputs'] = json.loads(w.card()), list(INPUTS)\n")
# «elsewhere»: 50 000 sat to A are being sent from another place of the app; then «no»: refused
_DRIVER = _with(_DRIVER, "      elif op == 'quote':", '''      elif op == 'elsewhere':
          from electrum.invoices import PR_BROADCASTING
          if arg is None:
              from electrum.transaction import PartialTxOutput
              from electrum.fee_policy import FixedFeePolicy
              LAST['elsewhere'] = wallet.make_unsigned_transaction(
                  fee_policy=FixedFeePolicy(1000), outputs=[PartialTxOutput.from_address_and_value(ADDR['A'], 50_000)])
          wallet.set_broadcasting(LAST['elsewhere'], broadcasting_status=PR_BROADCASTING if arg is None else None)
          settle(0.5); r = None
''')
_DRIVER = _with(_DRIVER, "class Net:\n", "INPUTS = []   # the coins of every transaction the server was given\n")
_DRIVER = _with(_DRIVER, "        a = answers.pop(0) if answers else 'ok'\n", "        INPUTS.extend(i.prevout.to_str() for i in tx.inputs())\n")


class _Pages(scene.Stories):

    @classmethod
    def setUpClass(cls):
        if cls.STORIES:
            with mock.patch.object(scene, '_SCENE', _SCENE), mock.patch.object(scene, '_DRIVER', _DRIVER):
                super().setUpClass()

    def texts(self, name, n):
        """every text of the page on top and of the windows"""
        k = self.out[name]['out'][n][2]
        return k['top'] + [t for d in k['dialogs'] for t in d['texts']]

    def paid(self, name):
        return [p[:2] for p in self.after(name, -1)[4]]

    def pay_button(self, name, n):
        return self.after(name, n)[2].split(' | ')[-1]


class TestTwoPayments(_Pages):
    STORIES = {
        'one coin left nothing, told': dict(steps=[*A0, ['link', 'B'], ['told'], ['click', 'Pay...'], *SEND], broadcast=['untold', 'ok']),
        'one coin left nothing, replaced': dict(steps=[*A0, ['link', 'B'], ['replaced']], broadcast=['untold']),
        'one coin left nothing, denied': dict(steps=[*A0, ['link', 'B'], ['denied']], broadcast=['untold'], asks=True),
        'one coin left nothing, refused': dict(steps=[*A0[:5], ['close'], ['link', 'B'], ['settle', 8]], broadcast=['holdlongno']),
        'two equal coins, in the silence': onchain(*SEND, CLOSE, ['link', 'B'], ['click', 'Pay...'], *SEND, broadcast=['untold', 'untold']),
        'a window opened in the silence, pressed after it': onchain(
            *SEND, CLOSE, ['link', 'B'], ['click', 'Pay...'], ['told'], *SEND, broadcast=['untold', 'ok']),
        'a window opened before the press of the first': dict(steps=[
            ['link', 'B'], ['click', 'Pay...'], ['link', 'A'], ['under'], ['click', 'Pay...'], ['click', 'Yes'], ['close'],
            ['click', 'Pay...'], ['click', 'Yes'], ['settle', 0.6]], broadcast=['holdlong', 'ok']),
        'Max, every coin on its way, told': dict(steps=[*A0, ['link', 'B0'], ['click', 'Max'], ['settle', 0.5], ['told'], ['settle', 1]],
                                                 broadcast=['untold']),
        'Max, one of two, told': onchain(*SEND, CLOSE, ['link', 'B0'], ['click', 'Max'], ['settle', 0.5], ['told'], ['settle', 1],
                                         broadcast=['untold']),
    }

    def test_it_waits_and_turns_itself_on(self):
        for end in ('told', 'replaced', 'denied', 'refused'):
            name = f'one coin left nothing, {end}'
            waits = 6 if end == 'refused' else 7   # the step that opens the page of B
            with self.subTest(end):
                self.assertEqual('Pay... off', self.pay_button(name, waits))
                self.assertIn(HELD + '600 000 sat', self.texts(name, waits))
                self.assertNotIn('Insufficient balance', self.texts(name, waits))
                self.assertEqual('B | 70 000 sat | book | Unpaid | Pay... ON', self.after(name, waits + 1)[2])
        self.assertEqual([SENT_A, ('B', 70_000)], self.paid('one coin left nothing, told'))

    def test_both_are_paid_from_different_coins(self):
        for name in ('two equal coins, in the silence', 'a window opened in the silence, pressed after it',
                     'a window opened before the press of the first'):
            with self.subTest(name):
                self.assertEqual({('A', 50_000), ('B', 70_000)}, set(self.paid(name)))
                inputs = self.out[name]['out'][-1][2]['inputs']
                self.assertEqual((2, 2), (len(inputs), len(set(inputs))))
                self.assertFalse([t for n in range(len(self.out[name]['out'])) for t in self.texts(name, n) if 'increase the fee' in t])

    def test_max_waits_for_everything(self):
        # 600 000 - 400 000 - 890 of fee (178 vbytes) come back in one coin: 110 vbytes more at 5 sat/vB
        for name, at, held, everything in (('Max, every coin on its way, told', 9, '600 000', f'[198{NB}350]'),
                                           ('Max, one of two, told', 8, '300 000', f'[548{NB}310]')):
            with self.subTest(name):
                self.assertEqual('Pay... off', self.pay_button(name, at))
                self.assertIn(HELD + held + ' sat', self.texts(name, at))
                self.assertEqual(f'B | {everything} | - | Unpaid | Pay... ON', self.after(name, at + 2)[2])


class TestWhatWasTyped(_Pages):
    """a page is asked again at every change of what is on its way: the typed amount and label stay on it, and are saved"""
    TYPED = (['type', 'amount', '70000'], ['type', 'invoiceLabelField', '7305'])
    STORIES = {
        'it waits, then saved': dict(
            steps=[*A0, ['link', 'B0'], *TYPED, ['told'], ['click', 'Save'], ['row']], broadcast=['untold']),
        'saved while it waits': dict(
            steps=[*A0, ['link', 'B0'], *TYPED, ['click', 'Save'], ['row'], ['told']], broadcast=['untold']),
        'Max, saved while it waits': dict(
            steps=[*A0, ['link', 'B0'], ['click', 'Max'], ['settle', 0.5], ['click', 'Save'], ['row'], ['told']],
            broadcast=['untold']),
        # the same address is paid from another page, and refused: «being sent», «unpaid»
        'told anew': dict(steps=[
            ['link', 'A0'], *TYPED, ['about'], ['link', 'A0'], ['type', 'amount', '700'], ['click', 'Pay...'],
            ['click', 'Pay...'], ['click', 'Yes'], ['close'], ['settle', 8], ['click', 'Ok'], ['back'], ['back']],
            broadcast=['holdlongno']),
    }

    def page(self, name, n):
        """the page (no status line while it waits: the line says why), it waits, its label"""
        texts = self.texts(name, n)
        return self.after(name, n)[2], HELD + '600 000 sat' in texts, '[7305]' in texts

    def test_it_stays_and_is_saved(self):
        waits, goes = ' | - | - | Pay... off', ' | - | Unpaid | Pay... ON'
        typed, saved = f'B | [70{NB}000]', 'B | 70 000 sat'
        for name, seen in (('it waits, then saved', {9: (typed, waits), 10: (typed, goes), 12: (saved, goes)}),
                           ('saved while it waits', {9: (typed, waits), 11: (saved, waits), 12: (saved, goes)})):
            for n, (amount, rest) in seen.items():
                with self.subTest(name, step=n):
                    self.assertEqual((amount + rest, rest == waits, True), self.page(name, n))
        with self.subTest('told anew'):
            self.assertEqual((f'A | [70{NB}000] | coffee | Unpaid | Pay... ON', False, True), self.page('told anew', -1))
        name = 'Max, saved while it waits'
        self.assertIn(('B', '!', ''), self.after(name, 10)[3])
        self.assertEqual(['Pay... off', 'Pay... ON'], [self.pay_button(name, n) for n in (11, 12)])


class TestOneWindowAnInvoice(_Pages):
    TWO = (['link', 'A'], ['under'])   # steps 2, 3: a second page of the same payment, its window over the first one
    STORIES = {
        'asked twice': onchain(['under'], *SEND),
        'closed, asked again': onchain(['close'], ['click', 'Pay...']),
        'watch-only: closed, asked again': watchonly(['close'], ['click', 'Pay...']),
        'co-signer: closed, asked again': cosigner(['close'], ['click', 'Pay...']),
        'watch-only: paid elsewhere, refused': watchonly(
            ['elsewhere'], ['click', 'Finalize...'], ['elsewhere', 'no'], *SAVE_WATCH),
        'co-signer: paid elsewhere, refused': cosigner(
            ['elsewhere'], ['click', 'Finalize...'], ['elsewhere', 'no'], *SAVE),
        'another amount while the closed window sends': onchain(['click', 'Pay...'], ['click', 'Yes'], ['close'], ['link', 'A60'],
                                                                ['click', 'Pay...'], broadcast=['holdlong']),
        'two windows, the upper one sends, refused': onchain(
            *TWO, ['click', 'Pay...'], ['click', 'Yes'], ['close'], ['click', 'Pay...'], ['settle', 8], ['click', 'Ok'], *SEND,
            broadcast=['holdlongno', 'ok']),
        'two windows, the upper one pays': onchain(*TWO, *SEND, CLOSE, broadcast=['untold']),
        'typed, a No above, then the lower page': dict(steps=[
            ['link', 'A0'], ['type', 'amount', '40000'], ['about'], ['link', 'A0'], ['type', 'amount', '700'], ['click', 'Pay...'],
            ['click', 'Pay...'], ['synced'], ['click', 'No'], ['close'], ['back'], ['back'], ['click', 'Pay...'], *SEND]),
    }

    def windows(self, name, n):
        return len(self.after(name, n)[0])

    def test_one_at_a_time(self):
        self.assertEqual((1, 1), (self.windows('asked twice', 1), self.windows('asked twice', 2)))
        self.assertEqual([('A', 50_000)], self.paid('asked twice'))

    def test_a_closed_window_is_none(self):
        for name in ('closed, asked again', 'watch-only: closed, asked again', 'co-signer: closed, asked again',
                     'another amount while the closed window sends'):
            with self.subTest(name):
                self.assertEqual(1, self.windows(name, -1))

    def test_it_does_not_pay_what_is_being_paid(self):
        name = 'two windows, the upper one sends, refused'
        r = self.out[name]['out']
        self.assertEqual([], self.out[name]['errors'])
        self.assertEqual([['click', 'Pay...'], 'DISABLED'], r[7][:2])
        # refused: the lower window pays
        self.assertEqual([None] * 4, [x[1] for x in r[9:13]])
        self.assertEqual(['A 50 000 sat 5.00 EUR [beans] sent Close'], scene.state(r[-1][2])[0])

    def test_a_window_that_does_not_send_is_off_meanwhile_too(self):
        """a co-signer's, a watch-only one: what it would hand on pays the same once more"""
        for name in ('watch-only: paid elsewhere, refused', 'co-signer: paid elsewhere, refused'):
            with self.subTest(name):
                r = self.out[name]['out']
                self.assertEqual([], self.out[name]['errors'])
                self.assertEqual(([['click', 'Finalize...'], 'DISABLED'], ['A 50 000 sat 5.00 EUR [beans] Finalize...']),
                                 (r[3][:2], scene.state(r[3][2])[0]))
                # refused: it is on again, and hands on what it made
                self.assertEqual([None] * (len(r) - 4), [x[1] for x in r[4:]])
                self.assertEqual([SHARE], scene.state(r[-1][2])[0])

    def test_paid_above_the_lower_window_goes(self):
        name = 'two windows, the upper one pays'
        self.assertEqual(([], 'Home', [('A', 50_000)]), (*self.after(name, -1)[:2], self.paid(name)))

    def test_a_declined_payment_above_leaves_nothing(self):
        self.assertEqual([('A', 40_000)], self.paid('typed, a No above, then the lower page'))


class TestTheShownStatus(_Pages):
    LN0 = (['link', 'lnA0fb'], ['type', 'amount', '700'])
    STORIES = {
        'being sent': onchain(['click', 'Pay...'], ['click', 'Yes'], ['close'], broadcast=['holdlong']),
        'accepted': onchain(*SEND, CLOSE, ['link', 'A'], broadcast=['untold']),
        'Lightning, its amount typed': dict(steps=[*LN0, ['click', 'Pay...'], ['click', 'Yes'], ['click', 'Pay...'], ['click', 'Yes'], ['close'],
                                                   ['settle', 8], ['click', 'Ok']], broadcast=['holdlongno']),
        # 500 can be sent by Lightning, 700 is paid on-chain from a second page of the invoice
        'Lightning, paid from another page': dict(lnmax=500, steps=[
            *LN0, ['about'], *LN0, ['click', 'Pay...'], ['click', 'Yes'], ['click', 'Pay...'], ['click', 'Yes'], ['close'], ['back'],
            ['back'], ['settle', 8], ['click', 'Ok']], broadcast=['holdlongno']),
    }

    def card(self, name, n):
        self.after(name, n)
        return self.out[name]['out'][n][2]['card']

    def test_the_colour_and_the_mark_of_in_progress(self):
        progress = {'busy': True, 'colour': True, 'tap': False, 'note': False}
        self.assertEqual(progress, self.card('being sent', 4))
        self.assertEqual(progress, self.card('accepted', 6))
        self.assertFalse(self.card('accepted', 0)['busy'])

    def test_what_the_page_offers_meanwhile(self):
        """the limit cannot be tapped and «a new try pays the same amount» is not said while it is being sent"""
        name = 'Lightning, paid from another page'
        self.assertEqual([True, False, True], [self.card(name, n)['tap'] for n in (1, 11, 13)])   # typed, being sent, refused
        name = 'Lightning, its amount typed'
        self.assertEqual({'busy': True, 'colour': True, 'tap': False, 'note': False}, self.card(name, 6))
        self.assertEqual((False, True), (self.card(name, 8)['busy'], self.card(name, 8)['note']))   # refused: a new try
