"""Platurum, track light-batch-5 (BR-450): a FAILED Lightning invoice past its expiry time is shown as expired by ONE rule
— QEInvoice.shownExpired (the status Expired, or a failed invoice past its expiry, BR-446) — and the «Why?» sheet
(ExplainMoneySheet, topic 'pay') open on it at the moment it passes its expiry closes, as for an Expired invoice.

The objects are the real ones: QEInvoiceParser fed a real BOLT-11 invoice through fromResolvedPaymentIdentifier, QEWallet
over a MockLNWallet with real channels and coins (explain_next_scene.build, the falsifier's wallet PAY_SETS['3']). The
invoice is FAILED by the core's own rule (LNWallet.get_invoice_status: an unpaid payment with attempt logs is
PR_FAILED) — a log entry is put under its payment hash, as a failed attempt leaves. The clock is the core's seam «for
unit tests», BaseInvoice._get_cur_time (read by has_expired); the expiry timer's slot QEInvoice.updateStatusString is
called, as the real timer does.
The sheet: the REAL ExplainMoneySheet.qml in the first batch's scene (explain_next_scene.run_pay_sheet) with an invoice
object replaying the maps and flags RECORDED from the real parser before and after the clock passes the expiry.
Expected values: statuses (PR_UNPAID 0, PR_EXPIRED 1, PR_FAILED 5), codes, texts and flags written by hand from the
brief's acceptance; the money figure («Short by» = the invoice's amount minus the page's «Can send») from the invoice's
amount literal and the unchanged core's num_sats_can_send.
"""
import time
from unittest import mock

from electrum.invoices import BaseInvoice
from electrum.payment_identifier import PaymentIdentifier
from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser

from .. import ElectrumTestCase
from ..explain_next_helpers import bolt11
from .explain_next_scene import PAY_SETS, build, run_pay_sheet
from .qt_util import create_qcoreapplication, delete_qobject

M = 1000
ERR, INFO = QEInvoice.UserinfoStatus.Error, QEInvoice.UserinfoStatus.Info
EXPIRED_LINE = 'This invoice has expired'   # typed by hand: the core's line for the status Expired
TWO_HOURS = 7200                            # the clock moved past an expiry of one hour


class TestFailedPastExpiry(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def setUp(self):
        super().setUp()
        self.real_clock = BaseInvoice.__dict__['_get_cur_time']
        self.addCleanup(setattr, BaseInvoice, '_get_cur_time', self.real_clock)

    def clock_back(self):
        """the invoices' clock put back (before the next invoice is made: the clock is the class's, shared)"""
        BaseInvoice._get_cur_time = self.real_clock

    def clock(self, p, seconds):
        """the invoices' clock moved by `seconds`, then the slot the invoice's expiry timer calls"""
        BaseInvoice._get_cur_time = staticmethod(lambda off=seconds: time.time() + off)
        p.updateStatusString()

    def parser(self, *, amount_msat=800_000 * M, failed=False):
        """the falsifier's wallet (3 channels, carol offline) and a real invoice made now, expiring in one hour; `failed`:
        a failed attempt's log under its payment hash (the core then says PR_FAILED)"""
        kit, wallet, qw = build(self, PAY_SETS['3'])
        self.kit, self.wallet, self.qw = kit, wallet, qw
        p = QEInvoiceParser()
        self.addCleanup(delete_qobject, p)
        self.addCleanup(p.unregister_callbacks)
        p.wallet = qw
        p.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, bolt11(amount_msat=amount_msat, expiry=3600)))
        if failed:
            kit.me.logs[p.key] = []
            p.update_status()
        return p

    @staticmethod
    def page(p):
        """what the page shows: (status, shownExpired, canPay, the line's style, the line, insufficient)"""
        return (p.status, p.shownExpired, p.canPay, p.userinfoStatus, p.userinfo, p.insufficient)

    async def test_shown_expired_one_rule(self):
        """shownExpired: an unpaid invoice — False, past its expiry (the core's status Expired 1) — True; a failed one
        (5) — False before its expiry, True past it (the status stays 5), False again with the clock back"""
        u = self.parser()
        before_u = (u.status, u.shownExpired)
        self.clock(u, TWO_HOURS)
        past_u = (u.status, u.shownExpired)
        self.clock_back()
        f = self.parser(failed=True)
        before_f = (f.status, f.shownExpired)
        self.clock(f, TWO_HOURS)
        past_f = (f.status, f.shownExpired)
        self.clock(f, 0)
        back_f = (f.status, f.shownExpired)
        self.assertEqual(((0, False), (1, True), (5, False), (5, True), (5, False)),
                         (before_u, past_u, before_f, past_f, back_f))

    async def test_failed_past_expiry_explain_pay_gone(self):
        """«Why?» on a failed invoice: before its expiry the refusal and the short.ln map whose «Short by» figure is the
        invoice's amount minus the page's «Can send» (unchanged by BR-450); the clock past the expiry — the page shows it
        expired (no refusal) and explainPay says gone/status, as for the status Expired"""
        p = self.parser(failed=True)
        C = int(self.kit.me.num_sats_can_send())
        before, m0 = self.page(p), p.explainPay()
        self.clock(p, TWO_HOURS)
        after, m1 = self.page(p), p.explainPay()
        self.assertEqual(((5, False, False, ERR, 'Insufficient balance', True), ('short.ln', 800_000 * M - C * M),
                          (5, True, False, INFO, EXPIRED_LINE, False), {'code': 'gone', 'why': 'status'}),
                         (before, (m0['code'], m0['D']), after, m1))

    async def test_the_sheet_closes_at_expiry(self):
        """the REAL sheet open on the failed invoice's recorded refusal (it draws «Short by»), then the invoice's maps and
        flags recorded after the clock passed the expiry, with the signals the real page emits: the sheet is closed — as
        for an Expired invoice (that job: the unpaid invoice's maps recorded the same way)"""
        rec = {}
        for name, failed in (('failed', True), ('expired', False)):
            p = self.parser(failed=failed)
            p.update_status()
            pay0 = dict(map=p.explainPay(), insufficient=p.insufficient, canPay=p.canPay)
            maps = {'canSend': self.qw.explainMoney('canSend', []), 'onchain': self.qw.explainMoney('onchain', [])}
            self.clock(p, TWO_HOURS)
            pay1 = dict(map=p.explainPay(), insufficient=p.insufficient, canPay=p.canPay)
            self.clock_back()
            rec[name] = (pay0, pay1, maps)
        jobs = [dict(name=n, topic='pay', maps=maps, pay=pay0, actions=[
                    dict(do='invoice', set=pay1, emit=['statusChanged', 'userinfoChanged', 'insufficientChanged'],
                         settle=0.5)])
                for n, (pay0, pay1, maps) in rec.items()]
        runs = {r['job']: r for r in run_pay_sheet(jobs)['runs']}
        f, e = runs['failed'], runs['expired']
        self.assertEqual((('Short by', False), ('Short by', False)),
                         ((f['pay']['card']['explainPayShort'][0], f['after'][0]['alive']),
                          (e['pay']['card']['explainPayShort'][0], e['after'][0]['alive'])))
