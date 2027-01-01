"""Platurum, track bolt12-offer (BR-616, plan v2 Р4-Р8 + checks E2-E4, check-2 E2 cell; acceptance 2, 4-6): the REAL
object of the offer page (QEOfferPay) over the REAL QEWallet of a mock Lightning wallet (testnet), its payment the real
offer_pay.OfferPayment, the core's call LNWallet.pay_bolt12_offer replaced by a script (what the core would do), the
authentication answered as main.qml answers it (QEWallet.authProceed / authCancel), the payment hold counted
(PaymentHold.instance). Expected values: literals by hand (the amounts of plan v2 Р4 and check E3, the sentences of Г).

- the payment_failed filter (Р7): an offer payment's hash is never the general dialog's; any other still is;
- one press, one call: a second tap, a cancelled authentication, a live session at the authentication's end (0 holds);
- the payment hold: one note and one end per press, on a return, an exception and a call never scheduled (E4);
- the outcome once: on the page while it is there, in the general dialog when it is gone (a success: nothing more);
- the question: asked on the page, answered there; the page gone, "no";
- the amounts: total × quantity in msat, «Can send» compared in msat (E3), the field's "no amount" (BR-626).
- fix round 1 (reviews A and B): what one press hands to the core — the total and the quantity (A1 = B-F1); the
  question closed when the page leaves (A3); an expiry and a maximum past what the page shows (A4); the note checked
  as it is sent (A5).
- track offer-parity: a page that left starts nothing, a press confirmed before it left goes on (acceptance 4); a hash's
  failure is silenced only in the wallet object whose offer payment attempted it (BR-684); a first invoice's failure and
  a late event add no dialog.
"""
import asyncio
import types
from unittest import mock

from electrum import offer_pay, constants, util
from electrum.bolt12 import BOLT12Offer
from electrum_ecc import ECPrivkey
from electrum.gui.qml import qewallet as qewallet_module
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qeofferpay import QEOfferPay
from electrum.gui.qml.qepaymenthold import PaymentHold
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qewallet import QEWallet
from electrum.lnutil import RecipientUnavailable
from electrum.lnworker import LNWallet
from electrum.payment_identifier import PaymentIdentifier
from electrum.wallet import Abstract_Wallet

from .qt_util import delete_qobject
from .test_qml_privacy_send import _Labels

T_SENT = 'Payment succeeded'  # BR-655 (track pay-notice): main.qml's words, by hand
T_UNAVAILABLE = 'The recipient is unavailable right now or cannot receive this amount. Try again later.'
T_GENERAL = 'The payment could not be made.'


def offer_text(**fields) -> str:
    fields.setdefault('offer_description', 'coffee')
    return BOLT12Offer(offer_issuer_id=ECPrivkey(bytes([9]) * 32).get_public_key_bytes(),
                       offer_chains=[constants.net.rev_genesis_bytes()], **fields).encode(as_bech32=True)


class FakeInvoice:
    def __init__(self, n):
        self.payment_hash = bytes([n]) * 32


class Hold:
    def __init__(self):
        self.notes, self.ends = 0, 0

    def note_payment(self, wallet):
        self.notes += 1
        return self.notes

    def payment_done(self, token):
        self.ends += 1


class TestOfferPayObject(_Labels):

    def setUp(self):
        super().setUp()
        for registry in (offer_pay._sessions, offer_pay._offer_hashes):
            registry.clear()
            self.addCleanup(registry.clear)   # (a session left live holds its wallet past this file)

    async def make(self, text, *, can_send_msat=10 ** 9, script=None):
        """(QEWallet, QEOfferPay, record) — record: the general dialogs (paymentFailed), the authentications asked, the
        core's calls (their kwargs), the hold"""
        qw = QEWallet(self.wallet())
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        rec = types.SimpleNamespace(failed=[], auth=[], calls=[], hold=Hold())
        qw.paymentFailed.connect(lambda key, reason: rec.failed.append((key, reason)))
        qw.authRequired.connect(lambda method, message: rec.auth.append(method))

        async def pay_bolt12_offer(lnworker, offer, **kwargs):
            rec.calls.append(kwargs)
            if script is None:
                return True, []
            return await script(lnworker, kwargs)
        for p in (mock.patch.object(QEWallet, 'lightning_can_send_msat', new=lambda self: can_send_msat),
                  mock.patch.object(QEWallet, 'isLightning', new=property(lambda self: True)),
                  mock.patch.object(LNWallet, 'pay_bolt12_offer', new=pay_bolt12_offer),
                  mock.patch.object(PaymentHold, 'instance', new=lambda: rec.hold)):
            p.start()
            self.addCleanup(p.stop)
        op = QEOfferPay()
        self.addCleanup(delete_qobject, op)
        op.wallet = qw
        op.pi = PaymentIdentifier(qw.wallet, text)
        return qw, op, rec

    @staticmethod
    async def settle():
        for _ in range(20):
            await asyncio.sleep(0)

    # -- the amounts (plan v2 Р4, check E3) --

    async def test_total_and_quantity(self):
        qw, op, rec = await self.make(offer_text(offer_amount=1_000_000, offer_quantity_max=5))
        self.assertEqual((True, 5, True), (op.quantityShown, op.quantityMax, op.hasFixedAmount))
        op.quantityText = '3'
        self.assertEqual((True, 3_000_000, True), (op.totalKnown, op.total.msatsInt, op.canPay))
        for text in ('6', '0', '', 'x', '٣'):
            op.quantityText = text
            self.assertEqual((False, False), (op.quantityValid, op.canPay), text)

    async def test_amount_free_offer(self):
        qw, op, rec = await self.make(offer_text(offer_quantity_max=0))
        self.assertEqual((False, False), (op.hasFixedAmount, op.canPay))   # an empty field
        op.amount = QEAmount(amount_sat=2500, amount_msat=2_500_000)
        op.quantityText = '2'
        self.assertEqual((5_000_000, True), (op.total.msatsInt, op.canPay))
        op.amountIsNoAmount = True   # «00015» (BR-626): no amount, whatever the field held before
        self.assertEqual((False, False), (op.totalKnown, op.canPay))

    async def test_texts_that_are_no_amount(self):
        # BR-626/627 (the coordinator's note): «.», «0», «00015» and '' parse to no amount (the REAL
        # QEConfig.unitsToSats, the base unit sat); the total is then unknown and «Pay» off, whatever the text; «1500»
        # is 1 500 sat
        qw, op, rec = await self.make(offer_text())
        qw.wallet.config.BTC_AMOUNTS_DECIMAL_POINT = 0
        saved = QEConfig.instance   # a singleton: restored after (as test_explain_money_b)
        QEConfig.instance = None
        qc = QEConfig(qw.wallet.config)
        self.addCleanup(setattr, QEConfig, 'instance', saved)
        self.addCleanup(delete_qobject, qc)
        got = {}
        for text in ('.', '0', '00015', '', '1500'):
            op.amount = qc.unitsToSats(text)
            got[text] = (op.totalKnown, op.canPay)
        self.assertEqual({'.': (False, False), '0': (False, False), '00015': (False, False), '': (False, False),
                          '1500': (True, True)}, got)
        self.assertEqual(1_500_000, op.total.msatsInt)

    async def test_can_send_in_msat(self):
        # E3: 1 800 msat can be sent; an offer of 1 500 msat is payable, though «Can send» floors to 1 sat
        qw, op, rec = await self.make(offer_text(offer_amount=1_500), can_send_msat=1_800)
        self.assertEqual((True, False), (op.canPay, op.overCanSend))
        qw, op, rec = await self.make(offer_text(offer_amount=1_500), can_send_msat=1_400)
        self.assertEqual((False, True), (op.canPay, op.overCanSend))

    async def test_the_wallets_can_send_in_msat(self):
        # E3, the source: 1.8 sat in the wallet's snapshot is 1 800 msat (lightningCanSend shows 1 sat)
        qw = QEWallet(self.wallet())
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        snap = types.SimpleNamespace(can_send=types.SimpleNamespace(total=1.8))
        with mock.patch.object(QEWallet, '_money_snapshot', new=lambda self: snap), \
                mock.patch.object(QEWallet, 'isLightning', new=property(lambda self: True)):
            self.assertEqual(1_800, qw.lightning_can_send_msat())
        with mock.patch.object(QEWallet, 'isLightning', new=property(lambda self: False)):
            self.assertEqual(0, qw.lightning_can_send_msat())

    async def test_note(self):
        qw, op, rec = await self.make(offer_text(offer_amount=1_500))
        op.note = 'x' * 65
        self.assertEqual((False, False), (op.noteValid, op.canPay))
        op.note = 'thanks'
        self.assertEqual((True, True), (op.noteValid, op.canPay))

    # -- one press, one call (E2) --

    async def test_a_second_tap_starts_nothing(self):
        qw, op, rec = await self.make(offer_text(offer_amount=1_500))
        op.note = 'thanks'
        op.pay()
        op.pay()
        self.assertEqual((['payment_auth'], 'auth', False), (rec.auth, op.state, op.canPay))
        qw.authProceed()
        await self.settle()
        self.assertEqual(1, len(rec.calls))
        self.assertEqual((1_500, None, 'thanks'), (rec.calls[0]['amount_msat'], rec.calls[0]['quantity'],
                                                   rec.calls[0]['payer_note']))
        self.assertEqual((1, 1), (rec.hold.notes, rec.hold.ends))

    async def test_cancelled_authentication(self):
        text = offer_text(offer_amount=1_500)
        qw, op, rec = await self.make(text)
        op.pay()
        qw.authCancel()
        await self.settle()
        self.assertEqual(('edit', True, [], 0, {}), (op.state, op.canPay, rec.calls, rec.hold.notes, offer_pay._sessions))
        other = QEOfferPay()
        self.addCleanup(delete_qobject, other)
        other.wallet = qw
        other.pi = PaymentIdentifier(qw.wallet, text)
        self.assertEqual((True, False), (other.canPay, other.busyElsewhere))

    async def test_a_live_session_at_the_end_of_the_authentication(self):
        # check-2 E2: another page started this offer's payment while this one was asked to authenticate: 0 holds
        text = offer_text(offer_amount=1_500)
        qw, op, rec = await self.make(text)
        op.pay()
        elsewhere = offer_pay.OfferPayment(qw.wallet, op.pi.bolt12_offer, amount_msat=1_500, quantity=None,
                                           payer_note=None)
        self.assertTrue(elsewhere.try_start())
        qw.authProceed()
        await self.settle()
        self.assertEqual(([], 0, 'edit', True, False), (rec.calls, rec.hold.notes, op.state, op.busyElsewhere,
                                                         op.canPay))

    # -- the payment hold (E4) --

    async def test_hold_on_an_exception(self):
        async def script(ln, kw):
            raise RecipientUnavailable()
        qw, op, rec = await self.make(offer_text(offer_amount=1_500), script=script)
        op.pay()
        qw.authProceed()
        await self.settle()
        self.assertEqual((1, 1, 'done', T_UNAVAILABLE, False), (rec.hold.notes, rec.hold.ends, op.state,
                                                               op.outcomeText, op.paid))
        self.assertEqual([], rec.failed)   # on the page, not in the general dialog
        self.assertTrue(op.canPay)          # a new press may follow

    async def test_hold_when_never_scheduled(self):
        def refuse(coro, loop):
            coro.close()   # never awaited, it goes into pytest's record of warnings, and its wallet with it
            raise RuntimeError('no')
        qw, op, rec = await self.make(offer_text(offer_amount=1_500))
        op.pay()
        with mock.patch.object(qewallet_module.asyncio, 'run_coroutine_threadsafe', refuse):
            with self.assertRaises(RuntimeError):
                qw.authProceed()
        await self.settle()
        self.assertEqual((1, 1, {}, 'done', T_GENERAL), (rec.hold.notes, rec.hold.ends, offer_pay._sessions,
                                                         op.state, op.outcomeText))

    # -- the outcome, once --

    async def test_paid_on_the_page(self):
        qw, op, rec = await self.make(offer_text(offer_amount=1_500))
        with mock.patch.object(Abstract_Wallet, 'save_invoice') as save_invoice:   # acceptance 7: nothing saved
            op.pay()
            qw.authProceed()
            await self.settle()
        self.assertEqual(('done', True, T_SENT, False, []), (op.state, op.paid, op.outcomeText, op.canPay, rec.failed))
        self.assertEqual(0, save_invoice.call_count)

    async def test_the_page_gone(self):
        go = asyncio.Event()

        async def script(ln, kw):
            await go.wait()
            raise RecipientUnavailable()
        qw, op, rec = await self.make(offer_text(offer_amount=1_500), script=script)
        op.pay()
        qw.authProceed()
        await self.settle()
        self.assertEqual('requesting', op.state)
        op.leave()
        go.set()
        await self.settle()
        self.assertEqual([('', T_UNAVAILABLE)], rec.failed)   # the general dialog, once
        self.assertEqual('requesting', op.state)              # the page was not told

    async def test_the_page_gone_paid_says_nothing_more(self):
        go = asyncio.Event()

        async def script(ln, kw):
            await go.wait()
            return True, []
        qw, op, rec = await self.make(offer_text(offer_amount=1_500), script=script)
        op.pay()
        qw.authProceed()
        await self.settle()
        op.leave()
        go.set()
        await self.settle()
        self.assertEqual([], rec.failed)

    # -- the filter of payment_failed (Р7) --

    async def test_payment_failed_of_an_offer_payment_is_not_the_general_dialog(self):
        inv = FakeInvoice(1)

        async def script(ln, kw):
            kw['on_invoice'](inv)
            util.trigger_callback('payment_failed', qw.wallet, inv.payment_hash.hex(), 'invoice one used up')
            return False, []
        qw, op, rec = await self.make(offer_text(offer_amount=1_500), script=script)
        op.pay()
        qw.authProceed()
        await self.settle()
        self.assertEqual([], rec.failed)
        self.assertEqual(('done', 'invoice one used up'), (op.state, op.outcomeText))
        util.trigger_callback('payment_failed', qw.wallet, '77' * 32, 'Payment failed: test')   # a BOLT11 payment
        await self.settle()
        self.assertEqual([('77' * 32, 'Payment failed: test')], rec.failed)

    async def test_two_invoices_one_outcome_and_a_late_event(self):
        """the first invoice's failure while the payment goes on to a second one shows nothing; the end is told once — on
        the page, or, the page gone, by the general dialog — and a late payment_failed of either hash adds nothing"""
        for left in (False, True):
            with self.subTest(left=left):
                offer_pay._sessions.clear()
                offer_pay._offer_hashes.clear()
                first, second = FakeInvoice(1), FakeInvoice(2)
                go = asyncio.Event()

                async def script(ln, kw):
                    kw['on_invoice'](first)
                    util.trigger_callback('payment_failed', ln.wallet, first.payment_hash.hex(), 'one (cell)')
                    kw['on_invoice'](second)
                    await go.wait()
                    util.trigger_callback('payment_failed', ln.wallet, second.payment_hash.hex(), 'two (cell)')
                    return False, []
                qw, op, rec = await self.make(offer_text(offer_amount=1_500), script=script)
                op.pay()
                qw.authProceed()
                await self.settle()
                self.assertEqual(('paying', '', []), (op.state, op.outcomeText, rec.failed))
                if left:
                    op.leave()
                go.set()
                await self.settle()
                told = [('', 'two (cell)')] if left else []
                self.assertEqual((told, '' if left else 'two (cell)', {}), (rec.failed, op.outcomeText,
                                                                            offer_pay._sessions))
                for inv in (first, second):
                    util.trigger_callback('payment_failed', qw.wallet, inv.payment_hash.hex(), 'late (cell)')
                await self.settle()
                self.assertEqual(told, rec.failed)

    async def test_the_same_hash_failing_in_another_wallet_object(self):
        """BR-684: a part of an offer payment stuck, the wallet renamed (a new wallet object): the old object's session
        stays in the registry; the hash failing in the new object is told there, once; the old session's end by its own"""
        inv = FakeInvoice(1)
        key = inv.payment_hash.hex()
        unresolved = {inv.payment_hash}

        async def script(ln, kw):
            kw['on_invoice'](inv)
            return False, []
        with mock.patch.object(LNWallet, 'has_unresolved_sent_htlcs', new=lambda ln, h: h in unresolved):
            qw, op, rec = await self.make(offer_text(offer_amount=1_500), script=script)
            op.pay()
            qw.authProceed()
            await self.settle()
            op.leave()
            renamed = QEWallet(self.wallet())
            self.addCleanup(delete_qobject, renamed)
            self.addCleanup(renamed.unregister_callbacks)
            shown = []
            renamed.paymentFailed.connect(lambda k, reason: shown.append((k, reason)))
            self.assertEqual((1, []), (len(offer_pay._sessions), rec.failed))   # (the premise: the old session is stuck)
            util.trigger_callback('payment_failed', renamed.wallet, key, 'New object (cell)')
            await self.settle()
            self.assertEqual(([(key, 'New object (cell)')], []), (shown, rec.failed))
            unresolved.clear()
            util.trigger_callback('payment_failed', qw.wallet, key, 'Old object (cell)')
            await self.settle()
            self.assertEqual(([(key, 'New object (cell)')], [('', 'Old object (cell)')]), (shown, rec.failed))

    # -- the page leaves around the authentication (track offer-parity, D3) --

    async def test_confirmed_after_the_page_left_starts_nothing(self):
        qw, op, rec = await self.make(offer_text(offer_amount=1_500))
        op.pay()
        self.assertEqual('auth', op.state)
        op.leave()
        qw.authProceed()
        await self.settle()
        self.assertEqual(('edit', [], 0, {}, []), (op.state, rec.calls, rec.hold.notes, offer_pay._sessions, rec.failed))
        op.pay()   # (a key pressed while the page slides out)
        self.assertEqual((['payment_auth'], 'edit'), (rec.auth, op.state))

    async def test_confirmed_then_the_page_left_goes_on(self):
        async def script(ln, kw):
            raise RecipientUnavailable()
        qw, op, rec = await self.make(offer_text(offer_amount=1_500), script=script)
        op.pay()
        qw.authProceed()
        self.assertEqual('requesting', op.state)   # (no turn of the loop yet: «Hide» already, the press has started)
        op.leave()
        op.leave()
        await self.settle()
        self.assertEqual((1, [('', T_UNAVAILABLE)], ''), (len(rec.calls), rec.failed, op.outcomeText))

    # -- BR-656 (track pay-notice): the page knows its own payment hashes --

    async def test_pays_key_names_the_hashes_of_its_press(self):
        """the hashes the core attempted for this page's press (on_invoice: two invoices, the first used up) are the
        page's, before and after the outcome; a hash of another payment, and any hash before a press, are not; a new
        press of the page names only its own"""
        first, second, third = FakeInvoice(1), FakeInvoice(2), FakeInvoice(3)
        scripts = []

        async def script(ln, kw):
            return await scripts.pop(0)(kw)

        async def press_one(kw):
            kw['on_invoice'](first)
            kw['on_invoice'](second)
            return False, []

        async def press_two(kw):
            kw['on_invoice'](third)
            return False, []
        scripts += [press_one, press_two]
        qw, op, rec = await self.make(offer_text(offer_amount=1_500), script=script)
        h = lambda inv: inv.payment_hash.hex()
        before = op.paysKey(h(first))
        op.pay()
        qw.authProceed()
        await self.settle()
        self.assertEqual((False, True, True, False, False),
                         (before, op.paysKey(h(first)), op.paysKey(h(second)), op.paysKey(h(third)),
                          op.paysKey('77' * 32)))
        self.assertEqual('done', op.state)
        op.pay()
        qw.authProceed()
        await self.settle()
        self.assertEqual((False, False, True), (op.paysKey(h(first)), op.paysKey(h(second)), op.paysKey(h(third))))

    # -- the question (Р8) --

    async def test_the_question_on_the_page(self):
        answers = []

        async def script(ln, kw):
            answers.append(await kw['direct_consent'](b'\x02' * 33, None))
            answers.append(await kw['direct_consent'](b'\x03' * 33, None))
            return True, []
        qw, op, rec = await self.make(offer_text(offer_amount=1_500), script=script)
        op.pay()
        qw.authProceed()
        await self.settle()
        self.assertEqual((True, []), (op.asking, answers))
        op.answerConsent(True)
        await self.settle()
        self.assertEqual((False, [True, True]), (op.asking, answers))

    async def test_the_page_gone_answers_no(self):
        answers = []

        async def script(ln, kw):
            answers.append(await kw['direct_consent'](b'\x02' * 33, None))
            return True, []
        qw, op, rec = await self.make(offer_text(offer_amount=1_500), script=script)
        op.pay()
        qw.authProceed()
        await self.settle()
        self.assertTrue(op.asking)
        op.leave()
        await self.settle()
        self.assertEqual([False], answers)

    # -- fix round 1 (reviews A and B of the track) --

    async def test_the_press_requests_total_and_quantity(self):
        # A1 = B-F1, brief acceptance 2: an offer of 1 000 sat, quantity 3 typed — the press asks the core for
        # 3 000 000 msat with the quantity 3 (the total is requested, never multiplied again)
        qw, op, rec = await self.make(offer_text(offer_amount=1_000_000, offer_quantity_max=5))
        op.quantityText = '3'
        op.pay()
        qw.authProceed()
        await self.settle()
        self.assertEqual([(3_000_000, 3)], [(c['amount_msat'], c['quantity']) for c in rec.calls])

    async def test_the_press_of_an_offer_without_an_amount(self):
        # A1 = B-F1, plan v2 Р4: 2 500 sat entered for one item, quantity 2 — 5 000 000 msat with the quantity 2
        qw, op, rec = await self.make(offer_text(offer_quantity_max=0))
        op.amount = QEAmount(amount_sat=2500, amount_msat=2_500_000)
        op.quantityText = '2'
        op.pay()
        qw.authProceed()
        await self.settle()
        self.assertEqual([(5_000_000, 2)], [(c['amount_msat'], c['quantity']) for c in rec.calls])

    async def test_leaving_closes_the_question(self):
        # A3: the page leaves while the question is open — the question closes (the page closes its dialog when
        # `asking` goes false) and the core gets "no"
        answers = []

        async def script(ln, kw):
            answers.append(await kw['direct_consent'](b'\x02' * 33, None))
            return True, []
        qw, op, rec = await self.make(offer_text(offer_amount=1_500), script=script)
        op.pay()
        qw.authProceed()
        await self.settle()
        self.assertTrue(op.asking)
        op.leave()
        await self.settle()
        self.assertEqual((False, [False]), (op.asking, answers))

    async def test_an_offer_past_what_the_page_can_show(self):
        # A4: an expiry and a maximum quantity past what the page can show (tu64 up to 2**64 - 1) never reach the
        # 'qint64' properties: «Valid until» hidden and the quantity unbounded (0, as for an offer without them); the
        # last values it can show stay (the year 9999's last second; nine digits, what the quantity field takes); the
        # offer's own maximum still rules the quantity
        qw, op, rec = await self.make(offer_text(offer_amount=1_000, offer_absolute_expiry=2 ** 64 - 1,
                                                 offer_quantity_max=2 ** 64 - 1))
        got = [(op.expiry, op.quantityMax, op.quantityShown)]
        for expiry, most in ((253402300800, 1_000_000_000), (253402300799, 999_999_999)):
            other = QEOfferPay()
            self.addCleanup(delete_qobject, other)
            other.wallet = qw
            other.pi = PaymentIdentifier(qw.wallet, offer_text(offer_amount=1_000, offer_absolute_expiry=expiry,
                                                               offer_quantity_max=most))
            got.append((other.expiry, other.quantityMax, other.quantityShown))
        self.assertEqual([(0, 0, True), (0, 0, True), (253402300799, 999_999_999, True)], got)
        self.assertEqual((0, 0), (op.property('expiry'), op.property('quantityMax')))   # as QML reads them
        op.quantityText = '3'
        self.assertEqual((True, 3_000, True), (op.quantityValid, op.total.msatsInt, op.canPay))

    async def test_the_note_is_checked_as_it_is_sent(self):
        # A5: one rule for the check and the press — the note without the spaces around it: 64 characters with a
        # space on each side are allowed and sent as the 64; 65 are not; a tab and a line break around a note go
        qw, op, rec = await self.make(offer_text(offer_amount=1_500))
        got = []
        for note in ('x' * 64, ' ' + 'x' * 64 + ' ', 'x' * 65, '\tthanks\n'):
            op.note = note
            got.append((op.noteValid, op.canPay))
        self.assertEqual([(True, True), (True, True), (False, False), (True, True)], got)
        op.note = ' ' + 'x' * 64 + ' '
        op.pay()
        qw.authProceed()
        await self.settle()
        self.assertEqual(['x' * 64], [c['payer_note'] for c in rec.calls])
