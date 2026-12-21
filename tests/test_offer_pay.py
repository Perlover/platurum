"""Platurum, track bolt12-offer (BR-616, plan v2 Р4-Р8 + checks E1-E3, N2, check-2 N9, N10): electrum/offer_pay.py, the
part of the offer window without Qt.

- TestAmounts: amount × quantity in msat (the worked examples of plan v2 Р4), the quantities an offer allows, the note.
- TestOutcomeTexts: the sentence of each way a press ends (plan v2 Г).
- TestOneOutcome: a real OfferPayment over a stand-in lnworker that fires the core's events in the core's ORDER
  (lnworker.htlc_fulfilled / htlc_failed: the `htlc_*` callback first, the status and `payment_*` after it, in the same
  call): the outcome is decided once, after the call returned, on the final events (E1); a reason is kept per payment
  hash, so the first invoice's never becomes the second's (N9).
- TestConsent: the question once per press, the three sources of "no" (N2).
- TestRegistry: one live session per offer; every way out of a session frees it (E2); the hashes the window filters,
  each belonging to the wallet object whose offer payment attempted it (BR-684).
Expected values are literals written here by hand (sentences of plan v2 Г, amounts of Р4).
"""
import asyncio
import gc
import weakref

from electrum import offer_pay, util
from electrum.bolt12 import BOLT12Offer
from electrum_ecc import ECPrivkey
from electrum.invoices import PR_PAID, PR_UNPAID
from electrum.lnutil import RecipientUnavailable
from electrum.offer_pay import (OfferPayment, OfferPaymentHooks, Outcome, total_msat, quantity_allowed,
                                payer_note_allowed, outcome_text, live_session, owns_failure)
from electrum.onion_message import Bolt12RequestError, RequestFailure

from . import ElectrumTestCase


T_SENT = 'Payment succeeded'  # BR-655 (track pay-notice): main.qml's words, by hand
T_GENERAL = 'The payment could not be made.'
T_DECLINED = 'You did not allow a direct connection to the recipient.'
T_NO_ANSWER = 'The recipient did not answer the request for an invoice. Try again later.'
T_UNAVAILABLE = 'The recipient is unavailable right now or cannot receive this amount. Try again later.'


def offer(**fields) -> BOLT12Offer:
    return BOLT12Offer(offer_issuer_id=ECPrivkey(bytes([7]) * 32).get_public_key_bytes(),
                       offer_description=fields.pop('offer_description', 'coffee'), **fields)


class TestAmounts(ElectrumTestCase):

    def test_total_msat(self):
        self.assertEqual(3_000_000, total_msat(offer(offer_amount=1_000_000, offer_quantity_max=5),
                                               entered_msat=None, quantity=3))
        self.assertEqual(4_500, total_msat(offer(offer_amount=1_500, offer_quantity_max=0), entered_msat=None,
                                           quantity=3))
        self.assertEqual(5_000_000, total_msat(offer(offer_quantity_max=9), entered_msat=2_500_000, quantity=2))
        # the offer's amount wins over anything entered; an amount-free offer needs one
        self.assertEqual(12_000, total_msat(offer(offer_amount=12_000), entered_msat=99_000, quantity=1))
        self.assertIsNone(total_msat(offer(), entered_msat=None, quantity=1))
        self.assertIsNone(total_msat(offer(), entered_msat=0, quantity=1))

    def test_quantities(self):
        self.assertEqual([True, False, False], [quantity_allowed(offer(), q) for q in (1, 2, 0)])
        five = offer(offer_quantity_max=5)
        self.assertEqual([False, True, True, False], [quantity_allowed(five, q) for q in (0, 1, 5, 6)])
        unbounded = offer(offer_quantity_max=0)
        self.assertEqual([False, True, True], [quantity_allowed(unbounded, q) for q in (0, 1, 10 ** 6)])
        self.assertIsNone(total_msat(five, entered_msat=None, quantity=6))

    def test_note(self):
        self.assertEqual([True, True, False, False, False],
                         [payer_note_allowed(n) for n in ('', 'x' * 64, 'x' * 65, 'two\nlines', 'tab\there')])


class TestOutcomeTexts(ElectrumTestCase):

    def test_texts(self):
        explain = lambda r: 'explained: ' + r
        self.assertEqual('explained: No path found',
                         outcome_text(('ok', False), reason='No path found', declined=False, explain=explain))
        self.assertEqual(T_GENERAL, outcome_text(('ok', False), reason=None, declined=False, explain=explain))
        self.assertEqual(T_UNAVAILABLE, outcome_text(('exc', RecipientUnavailable()), reason=None, declined=False,
                                                     explain=explain))
        kinds = {
            RequestFailure.NO_RELAY: 'None of your channel partners or connected nodes could pass the request on to '
                                     'the recipient.',
            RequestFailure.UNREACHABLE: 'The request for an invoice could not be sent to the recipient.',
            RequestFailure.NO_ANSWER: T_NO_ANSWER,
            RequestFailure.INVOICE_INVALID: "The recipient's invoice did not pass the checks, so nothing was paid.",
            RequestFailure.RECIPIENT_ERROR: 'The recipient refused to issue an invoice.',
            RequestFailure.OFFER_NOT_REQUESTABLE: 'This offer has expired.',
        }
        self.assertEqual(set(RequestFailure), set(kinds))
        for kind, text in kinds.items():
            e = Bolt12RequestError(kind, 'the recipient said <b>hi</b>')
            self.assertEqual(text, outcome_text(('exc', e), reason=None, declined=False, explain=explain))
            self.assertEqual(text + ' ' + T_DECLINED, outcome_text(('exc', e), reason=None, declined=True,
                                                                   explain=explain))
        for e in (Exception('payment_hash already in use'), ValueError('x'), None):
            self.assertEqual(T_GENERAL, outcome_text(('exc', e), reason=None, declined=False, explain=explain))


class FakeInvoice:
    def __init__(self, n: int):
        self.payment_hash = bytes([n]) * 32


class FakeLN:
    """the parts of LNWallet an OfferPayment reads; `script` is the body of pay_bolt12_offer"""

    def __init__(self, script):
        self.script = script
        self.unresolved = set()   # payment hashes with an htlc not irrevocably removed
        self.paid = set()
        self.calls = 0
        self.kwargs = None

    def has_unresolved_sent_htlcs(self, h: bytes) -> bool:
        return h in self.unresolved

    def get_payment_status(self, h: bytes, *, direction) -> int:
        return PR_PAID if h in self.paid else PR_UNPAID

    async def pay_bolt12_offer(self, offer_, **kwargs):
        self.calls += 1
        self.kwargs = kwargs
        return await self.script(self, kwargs)


class FakeWallet:
    def __init__(self, ln):
        self.lnworker = ln


class Recorder(OfferPaymentHooks):
    def __init__(self, answer=None):
        self.outcomes = []
        self.phases = []
        self.answer = answer
        self.asked = 0

    def on_phase(self, phase):
        self.phases.append(phase)

    def on_outcome(self, outcome):
        self.outcomes.append(outcome)

    async def ask_direct(self):
        self.asked += 1
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer

    def explain(self, reason):
        return 'explained: ' + reason


# the core's order (lnworker.htlc_fulfilled / htlc_failed / _set_sent_payment_*): one synchronous call each
def core_fulfil(ln, wallet, inv):
    ln.unresolved.discard(inv.payment_hash)
    util.trigger_callback('htlc_fulfilled', inv.payment_hash, None, 0)   # status still UNPAID here
    ln.paid.add(inv.payment_hash)
    util.trigger_callback('payment_succeeded', wallet, inv.payment_hash.hex())


def core_fail(ln, wallet, inv, reason):
    ln.unresolved.discard(inv.payment_hash)
    util.trigger_callback('htlc_failed', inv.payment_hash, None, 0)
    util.trigger_callback('payment_failed', wallet, inv.payment_hash.hex(), reason)


class _Sessions(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        offer_pay._sessions.clear()
        offer_pay._offer_hashes.clear()

    def session(self, script, *, hooks=None, the_offer=None, amount_msat=12_000):
        ln = FakeLN(script)
        wallet = FakeWallet(ln)
        s = OfferPayment(wallet, the_offer or offer(offer_amount=12_000), amount_msat=amount_msat, quantity=None,
                         payer_note='hello', hooks=hooks or Recorder())
        return s, ln, wallet

    async def press(self, s) -> None:
        self.assertTrue(s.try_start())
        await s.run()
        await asyncio.sleep(0)   # the re-reads put on the loop (call_soon)


class TestOneOutcome(_Sessions):

    async def test_a_event_before_the_return(self):
        """N9 case A: nothing in flight, the invoice's payment_failed comes inside the call; outcome at the return"""
        inv = FakeInvoice(1)

        async def script(ln, kw):
            kw['on_invoice'](inv)
            util.trigger_callback('payment_failed', wallet, inv.payment_hash.hex(), 'No path found')
            self.assertEqual([], hooks.outcomes)   # not before the return
            return False, []
        hooks = Recorder()
        s, ln, wallet = self.session(script, hooks=hooks)
        await self.press(s)
        self.assertEqual([Outcome(False, 'explained: No path found')], hooks.outcomes)
        self.assertEqual(['requesting', 'paying'], hooks.phases)
        self.assertEqual((12_000, 'hello', None), (ln.kwargs['amount_msat'], ln.kwargs['payer_note'],
                                                   ln.kwargs['quantity']))

    async def test_b_late_fulfil_after_recipient_unavailable_is_paid(self):
        """E1: the call ends with RecipientUnavailable while invoice 1's htlc is held; the htlc is then fulfilled in the
        core's order (htlc_fulfilled while UNPAID, then PR_PAID and payment_succeeded): «Payment succeeded», once"""
        inv = FakeInvoice(1)

        async def script(ln, kw):
            kw['on_invoice'](inv)
            ln.unresolved.add(inv.payment_hash)
            raise RecipientUnavailable()
        hooks = Recorder()
        s, ln, wallet = self.session(script, hooks=hooks)
        await self.press(s)
        self.assertEqual([], hooks.outcomes)
        self.assertIs(s, live_session(wallet, s.offer))
        core_fulfil(ln, wallet, inv)
        await asyncio.sleep(0)
        self.assertEqual([Outcome(True, T_SENT)], hooks.outcomes)
        self.assertIsNone(live_session(wallet, s.offer))

    async def test_c_late_failure_takes_the_reason_of_its_event(self):
        """E1, the failing side: the call returned (False) with the htlc held; then htlc_failed and payment_failed"""
        inv = FakeInvoice(1)

        async def script(ln, kw):
            kw['on_invoice'](inv)
            ln.unresolved.add(inv.payment_hash)
            return False, []
        hooks = Recorder()
        s, ln, wallet = self.session(script, hooks=hooks)
        await self.press(s)
        self.assertEqual([], hooks.outcomes)
        core_fail(ln, wallet, inv, 'Payment failed: the recipient said no')
        await asyncio.sleep(0)
        self.assertEqual([Outcome(False, 'explained: Payment failed: the recipient said no')], hooks.outcomes)

    async def test_d_the_first_invoices_reason_is_not_the_seconds(self):
        """N9, attempt 2: invoice 1's payment_failed comes while the call goes on to invoice 2 (no outcome then); the
        outcome is invoice 2's reason"""
        one, two = FakeInvoice(1), FakeInvoice(2)

        async def script(ln, kw):
            kw['on_invoice'](one)
            util.trigger_callback('payment_failed', wallet, one.payment_hash.hex(), 'reason one')
            await asyncio.sleep(0)
            self.assertEqual([], hooks.outcomes)
            kw['on_invoice'](two)
            util.trigger_callback('payment_failed', wallet, two.payment_hash.hex(), 'reason two')
            return False, []
        hooks = Recorder()
        s, ln, wallet = self.session(script, hooks=hooks)
        await self.press(s)
        self.assertEqual([Outcome(False, 'explained: reason two')], hooks.outcomes)
        self.assertEqual(['requesting', 'paying', 'paying'], hooks.phases)

    async def test_e_paid_before_the_return_is_said_once(self):
        inv = FakeInvoice(1)

        async def script(ln, kw):
            kw['on_invoice'](inv)
            core_fulfil(ln, wallet, inv)
            return True, []
        hooks = Recorder()
        s, ln, wallet = self.session(script, hooks=hooks)
        await self.press(s)
        self.assertEqual([Outcome(True, T_SENT)], hooks.outcomes)

    async def test_f_another_wallets_event_is_not_ours(self):
        inv = FakeInvoice(1)

        async def script(ln, kw):
            kw['on_invoice'](inv)
            ln.unresolved.add(inv.payment_hash)
            return False, []
        hooks = Recorder()
        s, ln, wallet = self.session(script, hooks=hooks)
        await self.press(s)
        util.trigger_callback('payment_succeeded', object(), inv.payment_hash.hex())
        await asyncio.sleep(0)
        self.assertEqual([], hooks.outcomes)


class TestConsent(_Sessions):

    async def _ask_twice(self, answer, error):
        async def script(ln, kw):
            first = await kw['direct_consent'](b'\x02' * 33, None)
            second = await kw['direct_consent'](b'\x03' * 33, None)
            ln.answers = (first, second)
            raise error
        hooks = Recorder(answer=answer)
        s, ln, wallet = self.session(script, hooks=hooks)
        await self.press(s)
        return hooks, ln

    async def test_cancel_is_said(self):
        hooks, ln = await self._ask_twice(False, Bolt12RequestError(RequestFailure.NO_ANSWER))
        self.assertEqual((1, (False, False)), (hooks.asked, ln.answers))
        self.assertEqual([Outcome(False, T_NO_ANSWER + ' ' + T_DECLINED)], hooks.outcomes)

    async def test_connect_is_kept(self):
        hooks, ln = await self._ask_twice(True, Bolt12RequestError(RequestFailure.NO_ANSWER))
        self.assertEqual((1, (True, True)), (hooks.asked, ln.answers))
        self.assertEqual([Outcome(False, T_NO_ANSWER)], hooks.outcomes)

    async def test_no_window_is_no_but_not_declined(self):
        hooks, ln = await self._ask_twice(None, Bolt12RequestError(RequestFailure.NO_RELAY))
        self.assertEqual((1, (False, False)), (hooks.asked, ln.answers))
        self.assertEqual([Outcome(False, 'None of your channel partners or connected nodes could pass the request on '
                                         'to the recipient.')], hooks.outcomes)

    async def test_withdrawn_is_no_but_not_declined(self):
        async def script(ln, kw):
            task = asyncio.ensure_future(kw['direct_consent'](b'\x02' * 33, None))
            await asyncio.sleep(0)
            task.cancel()   # the invoice came first (LNWallet.request_bolt12_invoice)
            try:
                await task
            except asyncio.CancelledError:
                pass
            ln.later = await kw['direct_consent'](b'\x03' * 33, None)
            raise Bolt12RequestError(RequestFailure.NO_ANSWER)

        class Slow(Recorder):
            async def ask_direct(self):
                self.asked += 1
                await asyncio.sleep(60)
        hooks = Slow()
        s, ln, wallet = self.session(script, hooks=hooks)
        await self.press(s)
        self.assertEqual((1, False), (hooks.asked, ln.later))
        self.assertEqual([Outcome(False, T_NO_ANSWER)], hooks.outcomes)


class TestRegistry(_Sessions):

    async def test_one_live_session_per_offer(self):
        go = asyncio.Event()
        inv = FakeInvoice(1)

        async def script(ln, kw):
            kw['on_invoice'](inv)
            await go.wait()
            return True, []
        the_offer = offer(offer_amount=12_000)
        s, ln, wallet = self.session(script, the_offer=the_offer)
        self.assertTrue(s.try_start())
        task = asyncio.ensure_future(s.run())
        await asyncio.sleep(0)
        self.assertTrue(owns_failure(wallet, inv.payment_hash.hex()))
        self.assertFalse(owns_failure(wallet, '00' * 32))
        other = OfferPayment(wallet, the_offer, amount_msat=12_000, quantity=None, payer_note=None)
        self.assertFalse(other.try_start())        # the same offer, the same wallet: refused while live
        third = OfferPayment(wallet, offer(offer_amount=13_000), amount_msat=13_000, quantity=None, payer_note=None)
        self.assertTrue(third.try_start())         # another offer: its own
        go.set()
        await task
        await asyncio.sleep(0)
        self.assertIsNone(live_session(wallet, the_offer))
        self.assertTrue(other.try_start())         # free again after the outcome

    async def test_a_hash_belongs_to_the_wallet_objects_that_attempted_it(self):
        """BR-684: the owner is the pair (wallet object, hash) — another object, equal in everything, owns nothing until
        its own offer payment attempts the hash; the pair is kept after the outcome, and keeps no wallet alive"""
        inv = FakeInvoice(1)
        key = inv.payment_hash.hex()

        async def script(ln, kw):
            kw['on_invoice'](inv)
            return False, []
        s, ln, wallet = self.session(script)
        other_s, other_ln, other = self.session(script)
        await self.press(s)
        self.assertEqual((True, True, False), (s.released, owns_failure(wallet, key), owns_failure(other, key)))
        await self.press(other_s)
        self.assertEqual((True, True), (owns_failure(wallet, key), owns_failure(other, key)))
        ref = weakref.ref(wallet)
        del s, ln, wallet
        gc.collect()
        self.assertEqual((None, True), (ref(), owns_failure(other, key)))

    async def test_every_way_out_frees_the_offer(self):
        """E2: the hook raises, the call is cancelled, it is never scheduled — the registry is empty after each, and the
        payment hold's end (on_returned) is called exactly once"""
        async def hook_raises(ln, kw):
            raise RuntimeError('the hook')

        async def cancelled(ln, kw):
            raise asyncio.CancelledError()
        for name, script in (('raises', hook_raises), ('cancelled', cancelled), ('never', None)):
            hooks = Recorder()
            s, ln, wallet = self.session(script, hooks=hooks)
            ends = []
            s.on_returned = lambda: ends.append(1)
            self.assertTrue(s.try_start())
            if script is None:
                s.never_scheduled(RuntimeError('no loop'))
            elif name == 'cancelled':
                with self.assertRaises(asyncio.CancelledError):
                    await s.run()
            else:
                await s.run()
            await asyncio.sleep(0)
            self.assertEqual(([1], {}, [Outcome(False, T_GENERAL)]), (ends, offer_pay._sessions, hooks.outcomes), name)
