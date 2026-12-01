"""Platurum, track pay-msat (BR-310, plan v1 D1, D2 + plan check E1-E8): «Pay on-chain instead?» of PaymentFlow.doPay is
decided by QEInvoice.aboveLightningCanSend() — the amount to pay (the entered one, else the invoice's) above the
invoice's «Can send», both in millisatoshi — not by whole sat rounded down on both sides.

The objects are the real ones (as tests/qml/test_explain_next_pay.py): QEInvoiceParser fed through
fromResolvedPaymentIdentifier, QEWallet, a MockLNWallet with real channels (ChannelKit) whose balances carry a part below
one sat, real BOLT-11 invoices with a fallback address, an amount entered through the real QEConfig.unitsToSats.
Expected values: literal True / False written by hand from acceptance 1 of the brief; the figures the amounts are placed
around come from the unchanged core (num_sats_can_send, available_to_spend, estimate_fee_reserve_for_total_amount) and
hand arithmetic, never from the code under test. Every cell also checks the invariant I of plan D2: the msat figure the
question compares with, floored to the sat, is the «Can send» the page shows, and the page still shows whole sat.
M6 (E1) calls the slot THROUGH Qt (a QQmlEngine with the invoice as a context property), the way doPay calls it.
Fixer round 1: M8 (review A5) — an invoice that cannot be split while one channel can send nothing and the wallet can;
M9 (review A1) — an amount below one sat is never offered on-chain (it would be 0 sat there); M10 — the contrast: from
one sat up the rule stays in msat.
"""
from decimal import Decimal

from PyQt6.QtQml import QQmlEngine, QQmlExpression

from electrum.invoices import PR_UNPAID
from electrum.lnutil import LOCAL
from electrum.gui.qml.qeinvoice import QEInvoice
from electrum.gui.qml.qetypes import QEAmount

from ..explain_money_helpers import ChannelKit
from ..explain_next_helpers import address, bolt11, outside_address, receive
from .qt_util import delete_qobject
from .test_explain_next_pay import _PayKit, M


class _MsatKit(_PayKit):

    def wallet_with(self, *chans, qeconfig=False):
        """a wallet whose channels are `chans` (ChannelKit.chan keyword sets, one peer each)"""
        kit = ChannelKit(self, n_peers=max(1, len(chans)))
        for i, kw in enumerate(chans):
            kit.chan(i, **kw)
        return self.adopt(kit, qeconfig=qeconfig)

    def wallet_with_coins(self, *chans):
        """the kit of `wallet_with`'s channels plus confirmed on-chain coins (the gate's on-chain branch then lets a
        fallback invoice be paid), not adopted yet"""
        kit = ChannelKit(self, n_peers=max(1, len(chans)))
        for i, kw in enumerate(chans):
            kit.chan(i, **kw)
        receive(kit.me.wallet, 200_000, address(kit.me.wallet, 0), height=600_000 - 10)
        return kit

    def wallet_figure_msat(self):
        """F: the wallet's «Can send» in msat, from the core (exact: a Decimal sat with msat precision)"""
        return int(self.me.num_sats_can_send() * 1000)

    def one_channel_figure_msat(self):
        """O: what the largest sending channel can send net of the routing allowance of its own amount, in msat (hand
        arithmetic over the core's per-channel amount and allowance)"""
        g = max(c.available_to_spend(LOCAL) for c in self.me.get_channels_for_sending())
        return g - 1000 * self.me.estimate_fee_reserve_for_total_amount(Decimal(g) / 1000)

    def ln(self, amount_msat, *, mpp=True, override=None):
        return self.parser(bolt11(amount_msat=amount_msat, fallback=outside_address(), mpp=mpp), override=override)

    def check_invariant(self, p, figure_msat):
        """plan D2, invariant I: the question's figure floored to the sat is the page's «Can send», shown in whole sat"""
        self.assertEqual(figure_msat, p._lightning_can_send_msat())
        self.assertEqual(figure_msat // 1000, p.lightningCanSend.satsInt)
        self.assertEqual(0, p.lightningCanSend.msatsInt)   # the row keeps formatSats (InvoicePage, «Can send»)


ONE_CHANNEL = dict(local_msat=300_000_400, remote_msat=199_999_600)          # a part of 400 msat below the sat
TWO_CHANNELS = (dict(local_msat=300_000_400, remote_msat=199_999_600),
                dict(local_msat=200_000_700, remote_msat=199_999_300))


class TestPayOnChainInsteadInMsat(_MsatKit):

    async def test_m1_an_invoice_that_can_be_split(self):
        """acceptance 1: amount (msat) above the wallet's figure (msat) in the same whole sat — asked; equal or below —
        Lightning"""
        self.wallet_with(ONE_CHANNEL)
        F = self.wallet_figure_msat()
        self.assertEqual(400, F % 1000)   # premise: the figure has a part below the sat (the brief's example's shape)
        for amount, above in ((F + 100, True), (F, False), (F - 100, False), (F + 600, True)):
            with self.subTest(amount=amount):
                p = self.ln(amount)
                self.assertEqual(PR_UNPAID, p.status)
                self.assertIs(above, p.aboveLightningCanSend())
                self.check_invariant(p, F)

    async def test_m2_an_invoice_that_cannot_be_split(self):
        """acceptance 1, BR-286: an invoice without the MPP bit is compared with what ONE channel can send (msat); the same
        amount as an MPP invoice — with the wallet's figure"""
        self.wallet_with(*TWO_CHANNELS)
        F = self.wallet_figure_msat()
        O = self.one_channel_figure_msat()
        self.assertLessEqual(O + 100, F)        # E6: one channel below the wallet, room for the MPP twin
        self.assertNotEqual(0, O % 1000)        # premise: a part below the sat
        self.assertLessEqual(O % 1000, 899)     # E6: O + 100 stays in O's sat
        for amount, above in ((O + 100, True), (O, False)):
            with self.subTest(amount=amount):
                p = self.ln(amount, mpp=False)
                self.assertIs(above, p.aboveLightningCanSend())
                self.check_invariant(p, O)
        q = self.ln(O + 100)
        self.assertIs(False, q.aboveLightningCanSend())
        self.check_invariant(q, F)

    async def test_m3_an_amount_entered_for_an_invoice_without_one(self):
        """acceptance 1: an invoice without an amount, the amount entered (QEConfig.unitsToSats, as the page's field):
        whole sat count as that × 1000 msat; a part below the sat counts too"""
        self.wallet_with(ONE_CHANNEL, qeconfig=True)
        F = self.wallet_figure_msat()
        self.assertEqual(400, F % 1000)
        X = F // 1000
        for text, above in ((str(X), False), (str(X + 1), True), (f'{X}.5', True), (f'{X}.4', False)):
            with self.subTest(text=text):
                p = self.ln(None)
                p.amountOverride = self.qeconfig.unitsToSats(text, 'sat')   # the setter, as _takeEnteredAmount
                self.assertIs(above, p.aboveLightningCanSend())
                self.check_invariant(p, F)

    async def test_m4_a_wallet_without_lightning(self):
        """D2: without Lightning the figure is 0 (as the page's), so any amount asks (E7: an invoice with a fallback
        address, Lightning gone before any figure is read)"""
        kit = ChannelKit(self, n_peers=1)
        wallet = kit.me.wallet
        lnworker = wallet.lnworker
        wallet.lnworker = None
        self.addCleanup(setattr, wallet, 'lnworker', lnworker)
        self.adopt(kit)
        p = self.ln(1_000 * M)
        self.assertEqual(QEInvoice.Type.LightningInvoice, p.invoiceType)
        self.assertIs(True, p.aboveLightningCanSend())
        self.check_invariant(p, 0)

    async def test_m5_an_onchain_invoice_is_never_above(self):
        """D1: only a Lightning invoice is compared (E2: the on-chain amount is above the Lightning figure, so a slot
        without its type check would answer True)"""
        self.wallet_with(ONE_CHANNEL)
        F = self.wallet_figure_msat()
        p = self.parser(f'bitcoin:{outside_address()}?amount=0.01')
        self.assertEqual(QEInvoice.Type.OnchainInvoice, p.invoiceType)
        self.assertGreater(p.amount.msatsInt, F)   # premise (E2)
        self.assertIs(False, p.aboveLightningCanSend())

    async def test_m7_no_wallet(self):
        """D2 (E4): an invoice whose wallet is gone — the figure is 0, so its amount asks"""
        self.wallet_with(ONE_CHANNEL)
        p = self.ln(1_000 * M)
        p.wallet = None
        self.assertEqual(QEInvoice.Type.LightningInvoice, p.invoiceType)
        self.assertIs(True, p.aboveLightningCanSend())
        self.check_invariant(p, 0)

    async def test_m6_through_qt_as_doPay_calls_it(self):
        """E1: the slot reached through Qt's meta-object from a QML expression (the call doPay makes): it returns a
        boolean, true above and false at the figure (JSON.stringify, so `undefined` cannot pass)"""
        self.wallet_with(ONE_CHANNEL)
        F = self.wallet_figure_msat()
        engine = QQmlEngine()
        self.addCleanup(delete_qobject, engine)
        for amount, want in ((F + 100, 'true'), (F, 'false')):
            with self.subTest(amount=amount):
                p = self.ln(amount)
                QQmlEngine.setObjectOwnership(p, QQmlEngine.ObjectOwnership.CppOwnership)
                engine.rootContext().setContextProperty('inv', p)
                expr = QQmlExpression(engine.rootContext(), None, 'JSON.stringify(inv.aboveLightningCanSend())')
                value = expr.evaluate()
                self.assertFalse(expr.hasError(), expr.error().toString())
                self.assertEqual(want, value[0] if isinstance(value, tuple) else value)
        engine.rootContext().setContextProperty('inv', None)

    async def test_m8_one_channel_can_send_nothing_the_wallet_something(self):
        """review A5, acceptance 1: an invoice that cannot be split is compared with what ONE channel can send even when
        that is nothing while the wallet as a whole could send the amount — asked; the page says «Can send» nothing.
        Several channels each within the «small payments» routing allowance (a user setting) give that shape."""
        chan = dict(local_msat=4_000_000, remote_msat=300_000_000, initiator=False)   # the peer pays the fees
        kit = self.wallet_with_coins(chan, chan, chan)
        kit.me.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = 5_000_000
        self.adopt(kit)
        amount = 1_000 * M
        self.assertGreater(self.wallet_figure_msat(), amount)                # premise: the wallet could send it
        self.assertEqual(0, self.one_channel_figure_msat())                  # premise (hand arithmetic): one channel 0
        self.assertEqual(0, self.qw.lightning_can_send_one_channel_msat())   # premise: the snapshot says the same
        p = self.ln(amount, mpp=False)
        self.assertIs(True, p.canPay)                                        # premise: payable on-chain
        self.assertIs(True, p.aboveLightningCanSend())
        self.check_invariant(p, 0)

    async def test_m9_an_amount_below_one_sat_is_never_offered_on_chain(self):
        """review A1: «Can send» nothing, on-chain coins, an invoice with a fallback address. An amount below one sat
        (the invoice's, or entered for an invoice without one) would be paid on-chain as 0 sat — not offered, doPay keeps
        the Lightning path; from one sat up it is offered (the page lets the person tap «Pay…» in every row)"""
        self.adopt(self.wallet_with_coins(), qeconfig=True)
        self.assertEqual(0, self.wallet_figure_msat())   # premise: Lightning can send nothing
        for amount, above in ((500, False), (999, False), (1_000, True)):
            with self.subTest(amount=amount):
                p = self.ln(amount)
                self.assertIs(True, p.canPay)
                self.assertIs(above, p.aboveLightningCanSend())
                self.check_invariant(p, 0)
        with self.subTest(text='0.5'):
            p = self.ln(None)
            p.amountOverride = self.qeconfig.unitsToSats('0.5', 'sat')   # the setter, as _takeEnteredAmount
            self.assertEqual(500, p.amountOverride.msatsInt)             # premise: half a sat entered
            self.assertIs(True, p.canPay)
            self.assertIs(False, p.aboveLightningCanSend())
            self.check_invariant(p, 0)

    async def test_m10_from_one_sat_up_the_rule_stays_in_msat(self):
        """the contrast to M9: «Can send» exactly one sat, an amount one msat above it — asked (in whole sat the two
        would be equal); the amount equal to it — Lightning"""
        self.adopt(self.wallet_with_coins(dict(local_msat=11_000, remote_msat=300_000_000, initiator=False)))
        self.assertEqual(1_000, self.wallet_figure_msat())   # premise: the core's figure is one sat exactly
        for amount, above in ((1_001, True), (1_000, False)):
            with self.subTest(amount=amount):
                p = self.ln(amount)
                self.assertIs(True, p.canPay)
                self.assertIs(above, p.aboveLightningCanSend())
                self.check_invariant(p, 1_000)
