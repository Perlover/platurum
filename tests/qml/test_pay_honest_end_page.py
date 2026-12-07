"""Platurum, track pay-honest-end (BR-476 + BR-442; plan v2 D3/D4 + E6, E8): the invoice page's line for a Lightning
payment in flight, when it says more than «Payment in progress...».

The objects are the real ones (the harness of test_explain_next_pay.py: QEInvoiceParser fed a real BOLT-11 invoice over a
QEWallet whose LNWallet has real channels). The state is produced through the core's own writers, never by the cell's
own trigger_callback: the invoice is in flight (inflight_payments, as pay_invoice marks it); Q1 — the reason kept for
it and a part still unresolved (has_unresolved_sent_htlcs patched to say so for this hash), then the REAL
_set_sent_payment_failed, whose early return tells the page to read again; Q2 — the REAL _set_waiting_for_parts of a
session object that carries only the payment hash. The page refreshes through its own queued listener.
Expected texts: typed by hand from plan v2 D3/D4 (the English masters). Only the text is asserted: the M3 card of an
invoice in flight is the progress card whatever userinfoStatus says (E8).
"""
import asyncio
import types

from PyQt6.QtCore import QCoreApplication

from electrum.invoices import PR_INFLIGHT

from ..explain_next_helpers import bolt11
from .test_explain_next_pay import _PayKit, M

IN_PROGRESS = 'Payment in progress...'
# the sentence about the part on the way on a line of its own (fix round 1, R4 — review A F4: a reason without a full
# stop ran into it); the status label is plain text, a line break shows as one
HELD_T2 = ('Payment failed: No route was found for part of the amount.\nPart of the amount is still on the way; this '
           'invoice can be paid again once it is released.')
WAIT_T7 = ('Payment in progress... The rest of the amount cannot be sent yet; waiting for the parts on the way to come '
           'back.')
REASON_T2 = 'No route was found for part of the amount.'


class TestPageInFlight(_PayKit):

    def _in_flight_page(self):
        self.wallet_of('3')
        p = self.parser(bolt11(amount_msat=100_000 * M))
        h = bytes.fromhex(p.key)
        self.me.set_invoice_status(p.key, PR_INFLIGHT)
        return p, h

    async def _settle(self, p, until):
        """lets the core's callback reach the page (the loop, then Qt's queue), at most ~2 s"""
        for _ in range(100):
            await asyncio.sleep(0.01)
            QCoreApplication.processEvents()
            if p.userinfo == until:
                break
        return p.userinfo

    async def test_q1_held_after_the_session_the_page_tells_the_failure_and_the_part_on_the_way(self):
        p, h = self._in_flight_page()
        self.assertEqual(PR_INFLIGHT, p.status)
        p.update_status()
        self.assertEqual(IN_PROGRESS, p.userinfo)  # (the state before: in flight, nothing kept)
        held = {h}
        self.me.has_unresolved_sent_htlcs = lambda payment_hash: payment_hash in held
        self.me._payment_failure_reasons[h] = REASON_T2
        self.me._set_sent_payment_failed(h)
        self.assertEqual(HELD_T2, await self._settle(p, HELD_T2))
        # being paid again: the ordinary line
        self.me._paying.add(h)
        p.update_status()
        self.assertEqual(IN_PROGRESS, p.userinfo)
        self.me._paying.discard(h)
        # nothing kept (as after a restart): the outcome is not known, the ordinary line (E3)
        self.me._payment_failure_reasons.clear()
        p.update_status()
        self.assertEqual(IN_PROGRESS, p.userinfo)

    async def test_q2_the_wait_for_held_parts_is_told_while_it_lasts(self):
        p, h = self._in_flight_page()
        p.update_status()
        self.assertEqual(IN_PROGRESS, p.userinfo)
        session = types.SimpleNamespace(payment_hash=h, waiting_for_parts=False)
        self.me._set_waiting_for_parts(session, True)
        self.assertEqual(WAIT_T7, await self._settle(p, WAIT_T7))
        self.me._set_waiting_for_parts(session, False)
        self.assertEqual(IN_PROGRESS, await self._settle(p, IN_PROGRESS))
