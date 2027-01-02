"""Platurum, track lnurl-pay-page (BR-676, plan v2 + edits E1-E4 of its check; acceptance 1-5): the REAL object of the
LNURL-pay page (QELnurlPay) over the REAL QEWallet of a mock Lightning wallet (testnet), its press the real LnurlPayment:
the service's answer comes through the REAL PaymentIdentifier.finalize and lnurl.callback_lnurl (only
Network.async_send_http_on_proxy replaced: it records the query and answers a real BOLT-11 invoice), the core's
LNWallet.pay_invoice replaced by a script (what the core would do), the htlcs still unresolved kept in a set the cell
writes (LNWallet.has_unresolved_sent_htlcs), the authentication answered as main.qml answers it (authProceed /
authCancel), the payment hold counted. Inside ElectrumTestCase the loop runs on the main thread: the hub's signals are
delivered at once, and util.trigger_callback calls its listeners inline, as on the app's loop thread.

- the money (D3): the amount typed is the amount asked (msat) and the amount of the invoice paid; the comment as it is
  sent (D13); the fixed amount; BR-626's bounds; «Can send»; a wallet without Lightning (N6);
- the order of one press: the finalize of a caller that shows the reply (BR-193), the checks of today and their
  sentences, the msat check, the gate on the invoice's state in the wallet (D11), nothing saved or paid on a refusal;
- the outcome once (D4, D5): on the page, or the general dialog when the page is gone; parts in flight; the listener
  order of payment_failed (check v2 E1); the session held by the registry (N3); one live payment per recipient (D10);
  the run never scheduled; a save that raises; the authentication cancelled; the retry with the same amount and comment.
- TestWhatMovesWhileThePageWaits (fix round 1): «Can send» falling while the authentication is open (review A1) and
  coming back; an htlc event of a part in flight, in the core's order — the event first, the payment's status after it —
  as the outcome (plan v2 V6); the same payment hash failing in ANOTHER wallet object (review A2); numbers of the
  service past the page's types (review A6). A second class of this file on purpose: the object works in a process where
  an earlier test class ended (review I2).
- TestTheRefusalInRussian (BR-716): the service's invoice for another amount, in sat and in msat, refused in Russian.
Expected values: literals written here by hand (the amounts, the query, the sentences of the app).
"""
import asyncio
import gc
import json
import sys
import types
from unittest import mock

from electrum import util
from electrum.invoices import Invoice, PR_PAID
from electrum.lnurl import LNURL6Data
from electrum.lnutil import PaymentFailure
from electrum.lnworker import LNWallet
from electrum.network import Network
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType
from electrum.util import InvoiceError
from electrum.wallet import Abstract_Wallet
from electrum.gui.qml import qelnurlpay
from electrum.gui.qml.qelnurlpay import QELnurlPay
from electrum.gui.qml.qepaymenthold import PaymentHold
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qewallet import QEWallet

from .lnurl_pay_scene import fresh_registry
from .qt_util import delete_qobject
from .test_qml_privacy_send import _Labels
from ..i18n_fixtures import LoaderStateMixin
from ..test_lnurl_success import ln_invoice, CANARY
from ..test_lnurl_error import RECORDED, PAY_ERROR, RECORDED_SHOWN

T_SENT = 'Payment succeeded'
T_REFUSED = "The recipient's invoice did not pass the checks, so nothing was paid."
T_EXPIRED = 'This invoice has expired'
T_GENERAL = 'The payment could not be made.'
T_NOLN = 'Lightning is not available for this wallet.'
ADDRESS = 'pay@coffee.example'
FIRST_STEP = 'https://coffee.example/.well-known/lnurlp/pay'


def lnurl_pi(wallet, *, min_sat=1, max_sat=100_000, comment_allowed=0, text=ADDRESS, first_step=FIRST_STEP):
    """a resolved LNURL-pay request (what QEPIResolver hands the parser)"""
    pi = PaymentIdentifier(wallet, text)
    pi._type = PaymentIdentifierType.LNADDR
    pi.lnurl = first_step
    pi.lnurl_data = LNURL6Data(callback_url='https://pay.cb.example/cb', max_sendable_sat=max_sat,
                               min_sendable_sat=min_sat, metadata_plaintext='coffee', comment_allowed=comment_allowed)
    pi.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
    return pi


def key_of(pr: str) -> str:
    return Invoice.from_bech32(pr).get_id()


class Service:
    """Network.async_send_http_on_proxy for the callback: records the query, answers `replies` in turn (the last one
    again), each after `gate` is set when given"""
    def __init__(self, *replies):
        self.replies = list(replies)
        self.queries = []
        self.gate = None

    async def __call__(self, method, url, **kwargs):
        self.queries.append(dict(kwargs.get('params') or {}))
        if self.gate is not None:
            await self.gate.wait()
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return json.dumps(reply)


class Hold:
    def __init__(self):
        self.notes, self.ends = 0, 0

    def note_payment(self, wallet):
        self.notes += 1
        return self.notes

    def payment_done(self, token):
        self.ends += 1


class _ObjectCells(_Labels):
    """what every cell of this file starts from: a wallet, a page's object over it, the script of the core"""

    def setUp(self):
        super().setUp()
        fresh_registry()
        self.addCleanup(fresh_registry)   # (a session left live holds its wallet past this file)
        self._pages = []
        self.addCleanup(lambda: [delete_qobject(p) for p in self._pages])

    async def make(self, service, *, can_send_msat=10 ** 9, lightning=True, script=None, **pi_kw):
        """(QEWallet, QELnurlPay, rec) — rec: the general dialogs, the authentications asked, the invoices handed to the
        core (amount msat), the hold, the htlcs unresolved (a set of keys the cell writes), the outcomes shown, «Can
        send» (msat; the cell moves it)"""
        qw = QEWallet(self.wallet())
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        rec = types.SimpleNamespace(failed=[], auth=[], paid=[], hold=Hold(), unresolved=set(), outcomes=[],
                                    states=[], service=service, door=[], can_send=can_send_msat)
        qw.paymentFailed.connect(lambda key, reason: rec.failed.append((key, reason)))

        async def pay_invoice(lnworker, invoice, **kwargs):
            rec.paid.append(invoice.amount_msat)
            if script is None:
                return True, []
            return await script(lnworker, invoice)
        real_unresolved = LNWallet.has_unresolved_sent_htlcs
        real_show = QELnurlPay._show_outcome

        def show(view, paid, text):
            rec.outcomes.append((paid, text))
            return real_show(view, paid, text)
        for p in (mock.patch.object(QEWallet, 'lightning_can_send_msat', new=lambda self: rec.can_send),
                  mock.patch.object(QEWallet, 'isLightning', new=property(lambda self: lightning)),
                  mock.patch.object(LNWallet, 'pay_invoice', new=pay_invoice),
                  mock.patch.object(LNWallet, 'has_unresolved_sent_htlcs',
                                    new=lambda ln, h: h.hex() in rec.unresolved or real_unresolved(ln, h)),
                  mock.patch.object(QELnurlPay, '_show_outcome', new=show),
                  mock.patch.object(Network, 'async_send_http_on_proxy', new=service),
                  mock.patch.object(PaymentHold, 'instance', new=lambda: rec.hold),
                  # the invoice page's pay door: never this page's (the out-of-surface row of plan v2)
                  mock.patch.object(QEWallet, 'pay_lightning_invoice', new=lambda self, *a, **k: rec.door.append(a))):
            p.start()
            self.addCleanup(p.stop)
        lp = self.page(qw, rec, **pi_kw)
        return qw, lp, rec

    def page(self, qw, rec, **pi_kw):
        lp = QELnurlPay()
        self._pages.append(lp)
        lp.authRequired.connect(lambda method, message: rec.auth.append(method))
        lp.stateChanged.connect(lambda: rec.states.append(lp.state) if (not rec.states or rec.states[-1] != lp.state)
                                else None)
        lp.wallet = qw
        lp.pi = lnurl_pi(qw.wallet, **pi_kw)
        return lp

    @staticmethod
    def typed(lp, sat):
        lp.amount = QEAmount(amount_sat=sat, amount_msat=sat * 1000)

    async def press(self, lp):
        lp.pay()
        lp.authProceed()
        await self.settle()

    async def held_part(self):
        """a press whose call returned False with a part still in flight: (qw, lp, rec, key)"""
        pr = ln_invoice(amount_msat=1_000_000)
        key = key_of(pr)

        async def script(ln, inv):
            rec_.unresolved.add(inv.get_id())
            return False, []
        qw, lp, rec_ = await self.make(Service({'pr': pr}), script=script)
        self.typed(lp, 1_000)
        await self.press(lp)
        return qw, lp, rec_, key


class TestLnurlPayObject(_ObjectCells):

    # -- the money (D3, D13) --

    async def test_the_typed_amount_is_asked_and_paid(self):
        pr = ln_invoice(amount_msat=7_000_000)
        qw, lp, rec = await self.make(Service({'pr': pr}))
        self.typed(lp, 7_000)
        self.assertTrue(lp.canPay)
        await self.press(lp)
        self.assertEqual([{'amount': 7_000_000}], rec.service.queries)
        self.assertEqual([7_000_000], rec.paid)
        self.assertEqual((['payment_auth'], ['auth', 'requesting', 'paying', 'done']), (rec.auth, rec.states))
        self.assertEqual(('done', True, T_SENT, [], [(True, T_SENT)]), (lp.state, lp.paid, lp.outcomeText, rec.failed,
                                                                      rec.outcomes))
        key = key_of(pr)
        self.assertIsNotNone(qw.wallet.get_invoice(key))   # saved, as the pay door saves it
        self.assertEqual({'v': 1, 'address': ADDRESS, 'domain': 'coffee.example', 'callback_host': 'pay.cb.example',
                          'action': None}, qw.wallet.get_lnurl_record(key))
        self.assertEqual(((1, 1), []), ((rec.hold.notes, rec.hold.ends), rec.door))
        self.assertEqual((True, False), (lp.paysKey(key), lp.paysKey('77' * 32)))
        self.assertFalse(lp.canPay)   # paid: «Done»

    async def test_the_reply_is_asked_for_and_shown(self):
        # BR-193: the press finalizes as a caller that shows the reply (the desktop's default would refuse it); paid,
        # the page's successAction is the reply's view
        pr = ln_invoice(amount_msat=2_100_000)
        asked = []
        real = PaymentIdentifier.finalize

        def recording(self_, **kwargs):
            asked.append(kwargs.get('can_show_success_action', 'not given'))
            return real(self_, **kwargs)
        qw, lp, rec = await self.make(Service({'pr': pr, 'successAction': {'tag': 'message', 'message': CANARY}}))
        self.typed(lp, 2_100)
        with mock.patch.object(PaymentIdentifier, 'finalize', new=recording):
            await self.press(lp)
        self.assertEqual(([True], True), (asked, lp.paid))
        self.assertEqual(('message', CANARY, 'coffee.example'),
                         (lp.successAction.get('kind'), lp.successAction.get('text'), lp.successAction.get('domain')))

    async def test_the_comment_as_it_is_sent(self):
        # D13: stripped, counted in code points, sent only when allowed and not empty
        pr = ln_invoice(amount_msat=1_000_000)
        qw, lp, rec = await self.make(Service({'pr': pr}), comment_allowed=5)
        self.typed(lp, 1_000)
        got = []
        for text in ('  héllo  ', 'héllos', '   '):
            lp.comment = text
            got.append((lp.commentLength, lp.commentValid, lp.canPay))
        self.assertEqual([(5, True, True), (6, False, False), (0, True, True)], got)
        lp.comment = '  héllo  '
        await self.press(lp)
        lp2 = self.page(qw, rec, comment_allowed=5)
        self.typed(lp2, 1_000)
        lp2.comment = '   '
        await self.press(lp2)
        self.assertEqual([{'amount': 1_000_000, 'comment': 'héllo'}, {'amount': 1_000_000}],
                         rec.service.queries)

    async def test_a_comment_where_none_is_allowed(self):
        qw, lp, rec = await self.make(Service({'pr': ln_invoice(amount_msat=1_000_000)}))
        self.typed(lp, 1_000)
        lp.comment = 'x'
        self.assertEqual((0, False, False), (lp.commentAllowed, lp.commentValid, lp.canPay))

    async def test_the_fixed_amount(self):
        pr = ln_invoice(amount_msat=900_000)
        qw, lp, rec = await self.make(Service({'pr': pr}), min_sat=900, max_sat=900)
        self.assertEqual((True, 900, True), (lp.hasFixedAmount, lp.fixedAmount.satsInt, lp.canPay))
        await self.press(lp)
        self.assertEqual(([{'amount': 900_000}], [900_000]), (rec.service.queries, rec.paid))

    async def test_never_zero_sat(self):
        # BR-626: the lower bound is at least 1 sat (a minimum floored to 0); «00015» is no amount; a fixed request whose
        # both ends floor to 0 cannot be paid; above the maximum is not allowed
        qw, lp, rec = await self.make(Service({'pr': ln_invoice()}), min_sat=0, max_sat=100_000)
        got = []
        for sat in (0, 1, 100_000, 100_001):
            self.typed(lp, sat)
            got.append((lp.amountValid, lp.canPay))
        self.assertEqual([(False, False), (True, True), (True, True), (False, False)], got)
        self.typed(lp, 1_000)
        lp.amountIsNoAmount = True
        self.assertEqual((False, False), (lp.amountValid, lp.canPay))
        lp.amountIsNoAmount = False
        lp.amount = QEAmount()   # the field emptied
        self.assertEqual((False, False), (lp.amountValid, lp.canPay))
        lpf = self.page(qw, rec, min_sat=0, max_sat=0)
        self.assertEqual((True, False, False), (lpf.hasFixedAmount, lpf.amountValid, lpf.canPay))
        lpf.pay()
        self.assertEqual(([], 'edit'), (rec.auth, lpf.state))

    async def test_can_send_in_msat(self):
        qw, lp, rec = await self.make(Service({'pr': ln_invoice()}), can_send_msat=1_500_000)
        self.typed(lp, 1_500)
        self.assertEqual((True, False), (lp.canPay, lp.overCanSend))
        self.typed(lp, 1_501)
        self.assertEqual((False, True), (lp.canPay, lp.overCanSend))

    async def test_a_wallet_without_lightning(self):
        # N6: «Pay» off and the line of the wallet; no «more than you can send»
        qw, lp, rec = await self.make(Service({'pr': ln_invoice()}), lightning=False, can_send_msat=0)
        self.typed(lp, 1_000)
        self.assertEqual((False, T_NOLN, False), (lp.canPay, lp.noLightningText, lp.overCanSend))
        qw2, lp2, rec2 = await self.make(Service({'pr': ln_invoice()}))
        self.assertEqual('', lp2.noLightningText)

    async def test_what_the_page_shows(self):
        qw, lp, rec = await self.make(Service({'pr': ln_invoice()}), min_sat=10, max_sat=20_000, comment_allowed=140)
        self.assertEqual((True, ADDRESS, 'pay.cb.example', 'coffee', 10, 20_000, False, 140),
                         (lp.valid, lp.recipient, lp.provider, lp.description, lp.minSat, lp.maxSat,
                          lp.hasFixedAmount, lp.commentAllowed))

    # -- the service's answer and the checks of today (P1), the gate (D11) --

    async def assert_refused(self, lp, rec, qw, text, *, key=None):
        self.assertEqual(('done', False, text, [], []), (lp.state, lp.paid, lp.outcomeText, rec.paid, rec.failed))
        if key is not None:
            self.assertIsNone(qw.wallet.get_invoice(key))
            self.assertFalse(qelnurlpay.owns_failure(qw.wallet, key))
        self.assertEqual(({}, (1, 1), True), (qelnurlpay._sessions, (rec.hold.notes, rec.hold.ends), lp.canPay))

    async def test_the_servers_error(self):
        qw, lp, rec = await self.make(Service(RECORDED))
        self.typed(lp, 1_000)
        await self.press(lp)
        await self.assert_refused(lp, rec, qw, PAY_ERROR + '\n' + RECORDED_SHOWN)

    async def test_an_invoice_of_another_amount(self):
        # today's two checks: the sat amount (finalize) and the msat amount (the parser's rule, here D3 step 4)
        for amount_msat, text in ((1_001_000, T_REFUSED), (1_000_001, T_REFUSED)):
            with self.subTest(amount_msat=amount_msat):
                pr = ln_invoice(amount_msat=amount_msat)
                qw, lp, rec = await self.make(Service({'pr': pr}))
                self.typed(lp, 1_000)
                await self.press(lp)
                await self.assert_refused(lp, rec, qw, text, key=key_of(pr))

    async def test_an_invoice_this_wallet_already_knows(self):
        # D11 (check N2): paid, in flight, a part unresolved, expired — refused before anything is saved; never green
        for case in ('paid', 'inflight', 'unresolved', 'expired'):
            with self.subTest(case=case):
                qelnurlpay._sessions.clear()
                pr = ln_invoice(amount_msat=1_000_000)
                key = key_of(pr)
                qw, lp, rec = await self.make(Service({'pr': pr}))
                if case == 'paid':
                    qw.wallet._paid_invoice_keys_cache.add(key)
                elif case == 'inflight':
                    qw.wallet.lnworker.inflight_payments.add(key)
                elif case == 'unresolved':
                    rec.unresolved.add(key)
                self.typed(lp, 1_000)
                with mock.patch.object(Invoice, 'has_expired', new=lambda inv: case == 'expired'):
                    await self.press(lp)
                await self.assert_refused(lp, rec, qw, T_EXPIRED if case == 'expired' else T_REFUSED, key=key)

    async def test_an_invoice_that_failed_before_is_paid(self):
        pr = ln_invoice(amount_msat=1_000_000)
        qw, lp, rec = await self.make(Service({'pr': pr}))
        qw.wallet.lnworker.logs[bytes.fromhex(key_of(pr)).hex()] = []   # a failed attempt: PR_FAILED
        self.typed(lp, 1_000)
        await self.press(lp)
        self.assertEqual(([1_000_000], True), (rec.paid, lp.paid))

    async def test_the_cores_refusals_in_their_words(self):
        # check N12: an InvoiceError and a PaymentFailure of pay_invoice give their own text
        for exc, text in ((InvoiceError('Invoice wants us to risk locking funds (cell)'),
                           'Invoice wants us to risk locking funds (cell)'),
                          (PaymentFailure('No route (cell)'), 'No route (cell)'),
                          (ValueError('inner'), T_GENERAL)):
            with self.subTest(exc=type(exc).__name__):
                async def script(ln, inv, exc=exc):
                    raise exc
                qw, lp, rec = await self.make(Service({'pr': ln_invoice(amount_msat=1_000_000)}), script=script)
                self.typed(lp, 1_000)
                await self.press(lp)
                self.assertEqual(('done', False, text, []), (lp.state, lp.paid, lp.outcomeText, rec.failed))

    # -- the retry (D7), one press at a time --

    async def test_a_failure_then_pay_again_with_the_same_amount_and_comment(self):
        pr1, pr2 = ln_invoice(amount_msat=3_000_000), ln_invoice(amount_msat=3_000_000)
        runs = []

        async def script(ln, inv):
            runs.append(inv.get_id())
            if len(runs) == 1:
                util.trigger_callback('payment_failed', ln.wallet, inv.get_id(), 'Route refused (cell)')
                return False, []
            return True, []
        qw, lp, rec = await self.make(Service({'pr': pr1}, {'pr': pr2}), script=script, comment_allowed=10)
        self.typed(lp, 3_000)
        lp.comment = 'tip'
        await self.press(lp)
        self.assertEqual(('done', False, 'Route refused (cell)', True), (lp.state, lp.paid, lp.outcomeText, lp.canPay))
        self.assertEqual((3_000, 'tip'), (lp.amount.satsInt, lp.comment))
        await self.press(lp)
        self.assertEqual(([key_of(pr1), key_of(pr2)], True, T_SENT, []), (runs, lp.paid, lp.outcomeText, rec.failed))
        self.assertEqual([{'amount': 3_000_000, 'comment': 'tip'}] * 2, rec.service.queries)

    async def test_the_list_of_invoices_shows_the_saved_invoice(self):
        # D3 step 5: the wallet's list, open before the press, is read again once the invoice is saved
        pr = ln_invoice(amount_msat=1_000_000)

        async def script(ln, inv):
            return False, []
        qw, lp, rec = await self.make(Service({'pr': pr}), script=script)
        model = qw.invoiceModel
        self.assertEqual(0, model.rowCount(None))
        self.typed(lp, 1_000)
        await self.press(lp)
        self.assertEqual((1, True), (model.rowCount(None), model.get_model_invoice(key_of(pr)) is not None))

    async def test_a_second_tap_starts_nothing(self):
        service = Service({'pr': ln_invoice(amount_msat=1_000_000)})
        service.gate = asyncio.Event()
        qw, lp, rec = await self.make(service)
        self.typed(lp, 1_000)
        lp.pay()
        lp.pay()
        self.assertEqual((['payment_auth'], 'auth', False), (rec.auth, lp.state, lp.canPay))
        lp.authProceed()
        await self.settle()
        lp.pay()
        self.assertEqual(('requesting', False, 1), (lp.state, lp.canPay, len(service.queries)))
        service.gate.set()
        await self.settle()
        self.assertEqual((1, [1_000_000]), (len(service.queries), rec.paid))

    async def test_the_authentication_cancelled(self):
        service = Service({'pr': ln_invoice()})
        qw, lp, rec = await self.make(service)
        self.typed(lp, 1_000)
        lp.pay()
        lp.authCancel()
        await self.settle()
        self.assertEqual(('edit', True, [], [], 0, {}), (lp.state, lp.canPay, service.queries, rec.paid,
                                                         rec.hold.notes, qelnurlpay._sessions))

    async def test_confirmed_after_the_page_left_starts_nothing(self):
        # track offer-parity (D3): the page slides out, the person confirms: as for a page that is gone, nothing starts
        service = Service({'pr': ln_invoice(amount_msat=1_000_000)})
        qw, lp, rec = await self.make(service)
        self.typed(lp, 1_000)
        lp.pay()
        self.assertEqual('auth', lp.state)
        lp.leave()
        lp.authProceed()
        await self.settle()
        self.assertEqual(('edit', [], [], 0, {}, []), (lp.state, service.queries, rec.paid, rec.hold.notes,
                                                      qelnurlpay._sessions, rec.failed))
        lp.pay()   # (a key pressed while the page slides out)
        self.assertEqual((['payment_auth'], 'edit'), (rec.auth, lp.state))

    async def test_confirmed_then_the_page_left_goes_on(self):
        async def script(ln, inv):
            return False, []
        qw, lp, rec = await self.make(Service({'pr': ln_invoice(amount_msat=1_000_000)}), script=script)
        self.typed(lp, 1_000)
        lp.pay()
        lp.authProceed()
        self.assertEqual('requesting', lp.state)
        lp.leave()
        lp.leave()
        await self.settle()
        self.assertEqual(([1_000_000], [('', 'The payment could not be made.')], []), (rec.paid, rec.failed, rec.outcomes))

    async def test_never_scheduled(self):
        def refuse(coro, loop):
            coro.close()   # never awaited, it goes into pytest's record of warnings, and its wallet with it
            raise RuntimeError('no')
        qw, lp, rec = await self.make(Service({'pr': ln_invoice()}))
        self.typed(lp, 1_000)
        lp.pay()
        with mock.patch.object(qelnurlpay.asyncio, 'run_coroutine_threadsafe', refuse):
            lp.authProceed()
        await self.settle()
        self.assertEqual(('done', T_GENERAL, (1, 1), {}, [], True),
                         (lp.state, lp.outcomeText, (rec.hold.notes, rec.hold.ends), qelnurlpay._sessions,
                          list(qelnurlpay._releasing), lp.canPay))

    async def test_a_save_that_raises(self):
        pr = ln_invoice(amount_msat=1_000_000)
        qw, lp, rec = await self.make(Service({'pr': pr}))
        self.typed(lp, 1_000)
        with mock.patch.object(Abstract_Wallet, 'save_invoice', side_effect=RuntimeError('disk (cell)')):
            await self.press(lp)
        self.assertEqual(('done', T_GENERAL, [], [], False), (lp.state, lp.outcomeText, rec.paid, rec.failed,
                                                              qelnurlpay.owns_failure(qw.wallet, key_of(pr))))

    async def test_a_cancellation(self):
        async def script(ln, inv):
            raise asyncio.CancelledError()
        qw, lp, rec = await self.make(Service({'pr': ln_invoice(amount_msat=1_000_000)}), script=script)
        self.typed(lp, 1_000)
        await self.press(lp)
        self.assertEqual(('done', T_GENERAL, [(False, T_GENERAL)], (1, 1), {}),
                         (lp.state, lp.outcomeText, rec.outcomes, (rec.hold.notes, rec.hold.ends),
                          qelnurlpay._sessions))

    # -- the outcome once (D4, D5) --

    async def test_two_events_and_many_reads_one_outcome(self):
        pr = ln_invoice(amount_msat=1_000_000)

        async def script(ln, inv):
            util.trigger_callback('payment_succeeded', ln.wallet, inv.get_id())
            util.trigger_callback('payment_succeeded', ln.wallet, inv.get_id())
            return True, []
        qw, lp, rec = await self.make(Service({'pr': pr}), script=script)
        self.typed(lp, 1_000)
        await self.press(lp)
        for _ in range(3):
            lp._session._recheck()
        self.assertEqual([(True, T_SENT)], rec.outcomes)

    async def test_parts_in_flight_then_paid(self):
        # V6: no outcome at the return while a part is unresolved; its fulfilment decides «paid» once
        qw, lp, rec, key = await self.held_part()
        self.assertEqual(('paying', [], True), (lp.state, rec.outcomes, qelnurlpay.owns_failure(qw.wallet, key)))
        rec.unresolved.discard(key)
        with mock.patch.object(LNWallet, 'get_payment_status', new=lambda ln, h, direction: PR_PAID):
            util.trigger_callback('payment_succeeded', qw.wallet, key)
            await self.settle()
        self.assertEqual(([(True, T_SENT)], []), (rec.outcomes, rec.failed))

    async def test_parts_in_flight_then_failed_the_page_gone(self):
        qw, lp, rec, key = await self.held_part()
        lp.leave()
        rec.unresolved.discard(key)
        util.trigger_callback('payment_failed', qw.wallet, key, 'Last part failed (cell)')
        await self.settle()
        self.assertEqual(([('', 'Last part failed (cell)')], []), (rec.failed, rec.outcomes))

    async def test_the_listener_order_of_payment_failed(self):
        # check v2 E1 (the predicted break): the held part resolved BEFORE the first call, so the session decides inside
        # its own listener; QEWallet's listener of the same trigger then runs in the same turn — and in the reverse
        # order: no general dialog, one outcome
        for order in ('session first', 'wallet first'):
            with self.subTest(order=order):
                qelnurlpay._sessions.clear()
                qelnurlpay._releasing.clear()
                qw, lp, rec, key = await self.held_part()
                rec.unresolved.discard(key)
                session = lp._session
                calls = [lambda: session._on_payment_failed(qw.wallet, key, 'Gone (cell)'),
                         lambda: qw.on_event_payment_failed(qw.wallet, key, 'Gone (cell)')]
                for call in (calls if order == 'session first' else calls[::-1]):
                    call()
                await self.settle()
                self.assertEqual(([], [(False, 'Gone (cell)')]), (rec.failed, rec.outcomes))

    async def test_after_the_release_the_hash_is_the_wallets_again(self):
        # the out-of-surface row «a saved invoice re-paid after the outcome»: one loop turn after the release a new
        # failure of that hash is the general dialog's, as for every payment
        qw, lp, rec, key = await self.held_part()
        rec.unresolved.discard(key)
        util.trigger_callback('payment_failed', qw.wallet, key, 'First (cell)')
        await self.settle()
        self.assertEqual(([], False), (rec.failed, qelnurlpay.owns_failure(qw.wallet, key)))
        util.trigger_callback('payment_failed', qw.wallet, key, 'Again (cell)')
        await self.settle()
        self.assertEqual([(key, 'Again (cell)')], rec.failed)

    async def test_the_session_outlives_its_page(self):
        # check N3: the page's object deleted, every reference dropped, a garbage collection — the held part's failure
        # still ends in exactly one general dialog
        qw, lp, rec, key = await self.held_part()
        lp.leave()
        self._pages.remove(lp)
        lp._session = None   # the page's object freed: nothing of the page holds the session
        delete_qobject(lp)
        del lp
        gc.collect()
        rec.unresolved.discard(key)
        util.trigger_callback('payment_failed', qw.wallet, key, 'After gc (cell)')
        await self.settle()
        self.assertEqual([('', 'After gc (cell)')], rec.failed)

    async def test_the_page_left_while_requesting(self):
        # V7: the answer comes after the page left — paid anyway; a failure then is the general dialog's, once
        for paid in (True, False):
            with self.subTest(paid=paid):
                service = Service({'pr': ln_invoice(amount_msat=1_000_000)})
                service.gate = asyncio.Event()

                async def script(ln, inv, paid=paid):
                    if not paid:
                        util.trigger_callback('payment_failed', ln.wallet, inv.get_id(), 'Left (cell)')
                    return paid, []
                qw, lp, rec = await self.make(service, script=script)
                self.typed(lp, 1_000)
                await self.press(lp)
                self.assertEqual('requesting', lp.state)
                lp.leave()
                service.gate.set()
                await self.settle()
                self.assertEqual(([1_000_000], [] if paid else [('', 'Left (cell)')], 'requesting'),
                                 (rec.paid, rec.failed, lp.state))

    async def test_the_object_deleted_without_leave(self):
        # V8: `destroyed` marks the link gone
        service = Service({'pr': ln_invoice(amount_msat=1_000_000)})
        service.gate = asyncio.Event()

        async def script(ln, inv):
            raise PaymentFailure('Deleted (cell)')
        qw, lp, rec = await self.make(service, script=script)
        self.typed(lp, 1_000)
        await self.press(lp)
        self._pages.remove(lp)
        delete_qobject(lp)
        service.gate.set()
        await self.settle()
        self.assertEqual([('', 'Deleted (cell)')], rec.failed)

    # -- one live payment per recipient (D10) --

    async def test_a_reopened_page_of_a_live_recipient(self):
        qw, lp, rec, key = await self.held_part()
        lp.leave()
        other = self.page(qw, rec)
        self.typed(other, 1_000)
        self.assertEqual((False, True), (other.canPay, other.busyElsewhere))
        read = []   # what QML reads at every `changed` of that page: «Pay» comes back by itself
        other.changed.connect(lambda: read.append(other.canPay))
        other.pay()
        self.assertEqual([], rec.auth[1:])   # nothing asked
        rec.unresolved.discard(key)
        util.trigger_callback('payment_failed', qw.wallet, key, 'Freed (cell)')
        await self.settle()
        self.assertEqual((True, False), (other.canPay, other.busyElsewhere))
        self.assertEqual([True], read[-1:])
        # another letter case is another key (check v2 E2)
        self.assertNotEqual(qelnurlpay.recipient_key(qw.wallet, lnurl_pi(qw.wallet, first_step=FIRST_STEP)),
                            qelnurlpay.recipient_key(qw.wallet, lnurl_pi(qw.wallet, first_step=FIRST_STEP.replace(
                                'coffee.example', 'Coffee.Example'))))

    async def test_a_live_session_at_the_end_of_the_authentication(self):
        qw, lp, rec = await self.make(Service({'pr': ln_invoice()}))
        self.typed(lp, 1_000)
        lp.pay()
        elsewhere = qelnurlpay.LnurlPayment(qw.wallet, lnurl_pi(qw.wallet), amount_sat=1_000, comment=None)
        self.assertTrue(elsewhere.try_start())
        lp.authProceed()
        await self.settle()
        self.assertEqual(([], 0, 'edit', True, False), (rec.paid, rec.hold.notes, lp.state, lp.busyElsewhere,
                                                         lp.canPay))


class TestWhatMovesWhileThePageWaits(_ObjectCells):

    # -- «Can send» moves (D12: balanceChanged; review A1, P6) --

    async def test_can_send_falls_during_the_authentication(self):
        # review A1: a peer goes offline while the password is typed — nothing is asked or paid, the page is back to
        # editing with the reason (overCanSend); «Can send» back: «Pay» by itself, and it pays
        service = Service({'pr': ln_invoice(amount_msat=1_000_000)})
        qw, lp, rec = await self.make(service)
        self.typed(lp, 1_000)
        lp.pay()
        self.assertEqual(('auth', ['payment_auth']), (lp.state, rec.auth))   # (the premise)
        rec.can_send = 0
        qw.balanceChanged.emit()   # as QEWallet._balance_changed on the core's channel event
        lp.authProceed()
        await self.settle()
        self.assertEqual(('edit', False, True, [], [], 0, {}),
                         (lp.state, lp.canPay, lp.overCanSend, service.queries, rec.paid, rec.hold.notes,
                          qelnurlpay._sessions))
        read = []
        lp.changed.connect(lambda: read.append(lp.canPay))
        rec.can_send = 10 ** 9
        qw.balanceChanged.emit()
        self.assertEqual([True], read[-1:])
        await self.press(lp)
        self.assertEqual(([{'amount': 1_000_000}], [1_000_000], True), (service.queries, rec.paid, lp.paid))

    async def test_pay_follows_the_wallets_can_send(self):
        # D12: a link opened the app, its channels connect after the page stands: «Pay» comes on, and goes off, with the
        # wallet's own signal — read as QML reads it, at `changed`
        qw, lp, rec = await self.make(Service({'pr': ln_invoice()}), can_send_msat=0)
        self.typed(lp, 1_000)
        self.assertFalse(lp.canPay)
        read = []
        lp.changed.connect(lambda: read.append((lp.canPay, lp.overCanSend)))
        for can_send, expected in ((1_000_000, (True, False)), (999_999, (False, True))):
            with self.subTest(can_send=can_send):
                del read[:]
                rec.can_send = can_send
                qw.balanceChanged.emit()
                self.assertEqual([expected], read[-1:])

    # -- a part in flight after the return resolves by its htlc event alone (V6, P6) --

    async def part_resolves(self, event, *, paid, left):
        """the last part of held_part ends: the core's event, THEN the payment's status, in one turn (as
        LNWallet.htlc_fulfilled sets it); no payment_succeeded or payment_failed comes"""
        qw, lp, rec, key = await self.held_part()
        self.assertEqual(('paying', []), (lp.state, rec.outcomes))   # (the premise: no outcome at the return)
        if left:
            lp.leave()
        status = []
        real = LNWallet.get_payment_status
        with mock.patch.object(LNWallet, 'get_payment_status',
                               new=lambda ln, h, direction: PR_PAID if status else real(ln, h, direction=direction)):
            rec.unresolved.discard(key)
            util.trigger_callback(event, bytes.fromhex(key), None, 0)
            if paid:
                status.append(PR_PAID)
            await self.settle()
        return rec.outcomes, rec.failed, qelnurlpay._sessions, qelnurlpay.owns_failure(qw.wallet, key)

    async def test_the_last_part_fulfilled(self):
        self.assertEqual(([(True, T_SENT)], [], {}, False),
                         await self.part_resolves('htlc_fulfilled', paid=True, left=False))

    async def test_the_last_part_failed(self):
        for left, expected in ((False, ([(False, T_GENERAL)], [], {}, False)),
                               (True, ([], [('', T_GENERAL)], {}, False))):
            with self.subTest(left=left):
                self.assertEqual(expected, await self.part_resolves('htlc_failed', paid=False, left=left))

    async def test_paid_while_a_part_is_still_out(self):
        # the first part fulfilled — paid at once; another part still out keeps the recipient (D10) until its own htlc
        # event, which says nothing a second time
        paid = []

        async def script(ln, inv):
            rec_.unresolved.add(inv.get_id())
            paid.append(True)
            util.trigger_callback('payment_succeeded', ln.wallet, inv.get_id())
            return True, []
        pr = ln_invoice(amount_msat=1_000_000)
        key = key_of(pr)
        real = LNWallet.get_payment_status
        qw, lp, rec_ = await self.make(Service({'pr': pr}), script=script)
        self.typed(lp, 1_000)
        with mock.patch.object(LNWallet, 'get_payment_status',
                               new=lambda ln, h, direction: PR_PAID if paid else real(ln, h, direction=direction)):
            await self.press(lp)
            other = self.page(qw, rec_)
            self.typed(other, 1_000)
            held = (list(rec_.outcomes), other.canPay, other.busyElsewhere)
            rec_.unresolved.discard(key)
            util.trigger_callback('htlc_fulfilled', bytes.fromhex(key), None, 1)
            await self.settle()
        self.assertEqual((([(True, T_SENT)], False, True), ([(True, T_SENT)], True, False), {}),
                         (held, (rec_.outcomes, other.canPay, other.busyElsewhere), qelnurlpay._sessions))

    # -- the hash belongs to one wallet object (D5, review A2) --

    async def test_the_same_hash_failing_in_another_wallet_object(self):
        # a part stuck, the wallet renamed (QEDaemon.renameWallet: a new wallet object): the old object's session stays
        # in the registry; the invoice, saved, is paid again from the list in the new object and fails — one general
        # dialog, the new object's. The second half: the old session released in the very turn of the new failure
        qw, lp, rec, key = await self.held_part()
        lp.leave()
        renamed = QEWallet(self.wallet())
        self.addCleanup(delete_qobject, renamed)
        self.addCleanup(renamed.unregister_callbacks)
        shown = []
        renamed.paymentFailed.connect(lambda k, reason: shown.append((k, reason)))
        self.assertEqual(1, len(qelnurlpay._sessions))   # (the premise: the old session is there)
        util.trigger_callback('payment_failed', renamed.wallet, key, 'New object (cell)')
        await self.settle()
        self.assertEqual(([(key, 'New object (cell)')], [], []), (shown, rec.failed, rec.outcomes))
        del shown[:]
        rec.unresolved.discard(key)
        util.trigger_callback('payment_failed', qw.wallet, key, 'Old object (cell)')
        util.trigger_callback('payment_failed', renamed.wallet, key, 'Same turn (cell)')
        await self.settle()
        self.assertEqual(([(key, 'Same turn (cell)')], [('', 'Old object (cell)')], []),
                         (shown, rec.failed, rec.outcomes))

    async def test_an_invoice_held_by_another_wallet_objects_session(self):
        # D11 (point re-review N1): the hash is in a session of the OLD wallet object (its part resolved, its event not
        # yet heard); the service gives the same invoice to a page over the NEW object, which knows nothing of the hash —
        # refused before anything is saved: one invoice is never paid from two wallet objects
        qw, lp, rec, key = await self.held_part()
        rec.unresolved.discard(key)
        other = QEWallet(self.wallet())
        self.addCleanup(delete_qobject, other)
        self.addCleanup(other.unregister_callbacks)
        page = self.page(other, rec)
        self.typed(page, 1_000)
        self.assertEqual((True, 1), (page.canPay, len(qelnurlpay._sessions)))   # (the premise)
        await self.press(page)
        self.assertEqual(('done', False, T_REFUSED, [1_000_000], None, 1),
                         (page.state, page.paid, page.outcomeText, rec.paid, other.wallet.get_invoice(key),
                          len(qelnurlpay._sessions)))

    # -- the service's numbers (review A6) --

    async def test_numbers_past_the_pages_types(self):
        # read as QML reads them, through Qt's property system ('qint64', 'int'): no exception, and by hand — at most
        # 21 000 000 BTC in sat, at most the largest 'int'; below zero is zero, for a comment «none»
        pr = ln_invoice(amount_msat=1_000_000)
        qw, lp, rec = await self.make(Service({'pr': pr}))
        raised = []
        for (lo, hi, comment), shown, can_pay in (
                ((1, 9_223_372_036_854_775_808, 0), (1, 2_100_000_000_000_000, 0), True),
                ((-5, 100_000, 2_147_483_648), (0, 100_000, 2_147_483_647), True),
                ((1, 100_000, -1), (1, 100_000, 0), True),
                ((9_223_372_036_854_775_808, 9_223_372_036_854_775_808, 0),
                 (2_100_000_000_000_000, 2_100_000_000_000_000, 0), False)):
            with self.subTest(lo=lo, hi=hi, comment=comment), \
                    mock.patch.object(sys, 'excepthook', new=lambda kind, *a: raised.append(kind.__name__)):
                del raised[:]
                page = self.page(qw, rec, min_sat=lo, max_sat=hi, comment_allowed=comment)
                self.typed(page, 1_000)
                got = tuple(page.property(name) for name in ('minSat', 'maxSat', 'commentAllowed'))
                fixed = page.fixedAmount
                self.assertEqual((shown, [], can_pay), (got, raised, page.property('canPay')))
                self.assertEqual((shown[0], shown[0] * 1000, []),
                                 (fixed.property('satsInt'), fixed.property('msatsInt'), raised))
        # a negative comment limit is «no comment», and the payment goes without one
        page = self.page(qw, rec, comment_allowed=-1)
        self.typed(page, 1_000)
        await self.press(page)
        self.assertEqual(([{'amount': 1_000_000}], [1_000_000], True), (rec.service.queries, rec.paid, page.paid))


class TestTheRefusalInRussian(LoaderStateMixin, _ObjectCells):
    """BR-716 (track notice-place): with the shipped Russian catalog"""

    async def test_an_invoice_of_another_amount(self):
        self.install_shipped_fork('ru_RU')
        for amount_msat in (1_001_000, 1_000_001):   # each of the two checks of the amount
            with self.subTest(amount_msat=amount_msat):
                qw, lp, rec = await self.make(Service({'pr': ln_invoice(amount_msat=amount_msat)},
                                                      {'pr': ln_invoice(amount_msat=1_000_000)}))
                self.typed(lp, 1_000)
                await self.press(lp)
                self.assertEqual(('done', False, 'Счёт получателя не прошёл проверку, поэтому ничего не оплачено.', []),
                                 (lp.state, lp.paid, lp.outcomeText, rec.paid))
                self.assertTrue(lp.canPay)   # the page is used again: the next press pays
                await self.press(lp)
                self.assertEqual((True, [1_000_000]), (lp.paid, rec.paid))
