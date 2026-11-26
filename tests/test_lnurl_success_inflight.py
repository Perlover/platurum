"""Platurum, track lnurl-success round 1 (review A, F-A2): the record of an LNURL payment whose HTLC is still out is
neither replaced nor deleted with its invoice after a restart of the app.

The wallet's «in flight» mark of an invoice (lnworker.inflight_payments) and the log of its attempts (lnworker.logs)
are not persisted: after a restart the wallet reads such an invoice as unpaid, and «Invoices» offers to delete it. The
channels' HTLC logs are persisted: lnworker.has_unresolved_sent_htlcs says the receiver may still take the money.

A real payment over a real channel between two in-process Lightning wallets (the harness of tests/test_lnpeer.py,
`single_chan`): the receiver holds the HTLC (a hold invoice whose callback never settles, as a swap server holds one),
so the payer's payment stays in flight; the payer's own real wallet holds the invoice, saved with its record through
the real pending -> save_invoice. The «restart» empties the two structures a new LNWallet starts without. Then the two
doors of D5' on the payer's wallet: a newer pending record for the same invoice + save_invoice (the replace door), and
delete_invoice (the delete door).
Expected values: the record the cell stored itself; the statuses from invoices.py (PR_INFLIGHT before the restart,
PR_UNPAID after it: an unsettled payment with no in-flight mark and no attempt log).
"""
import asyncio
import json

from electrum import util
from electrum.invoices import PR_INFLIGHT, PR_UNPAID
from electrum.util import OldTaskGroup

from . import lnhelpers
from .test_lnpeer import TestPeer as _PeerHarness, SuccessfulTest
from .test_lnurl_success import A, B


class TestInflightRecordAfterRestart(_PeerHarness):

    async def test_the_record_stays_while_the_htlc_is_out(self):
        graph = self.prepare_chans_and_peers_in_graph(self.GRAPH_DEFINITIONS['single_chan'])
        p1, p2 = graph.peers.values()
        w1, w2 = graph.workers.values()
        lnaddr, pay_req = lnhelpers.prepare_invoice(w2)
        del w2._preimages[pay_req.rhash]        # the receiver cannot settle the payment ...
        held = asyncio.Event()

        async def hold(_payment_hash):          # ... and holds its HTLC: the payer's payment stays in flight
            held.set()
        w2.register_hold_invoice(lnaddr.paymenthash, hold)
        wallet, key = w1.wallet, pay_req.get_id()
        wallet.set_lnurl_pending(key, A)
        wallet.save_invoice(pay_req)
        seen = {}

        async def restart_and_try_the_doors():
            await util.wait_for2(held.wait(), timeout=5)
            seen['before'] = (wallet.get_invoice_status(pay_req), w1.has_unresolved_sent_htlcs(lnaddr.paymenthash))
            w1.inflight_payments.clear()        # the restart: neither is persisted
            w1.logs.clear()
            seen['after'] = (wallet.get_invoice_status(pay_req), w1.has_unresolved_sent_htlcs(lnaddr.paymenthash))
            wallet.set_lnurl_pending(key, B)    # a newer reply for the same invoice ...
            wallet.save_invoice(pay_req)        # ... saved: the replace door
            seen['replace'] = json.loads(json.dumps(wallet.get_lnurl_record(key)))
            wallet.delete_invoice(key)          # «Invoices» -> delete: the delete door
            seen['delete'] = json.loads(json.dumps(wallet.db.get_dict('platurum_lnurl_pay_records').get(key)))
            raise SuccessfulTest()

        async def f():
            async with OldTaskGroup() as group:
                await group.spawn(p1._message_loop())
                await group.spawn(p1.htlc_switch())
                await group.spawn(p2._message_loop())
                await group.spawn(p2.htlc_switch())
                await asyncio.sleep(0.01)
                await group.spawn(w1.pay_invoice(pay_req))
                await group.spawn(restart_and_try_the_doors())

        with self.assertRaises(SuccessfulTest):
            await f()
        self.assertEqual(((PR_INFLIGHT, True), (PR_UNPAID, True), A, A),
                         (seen['before'], seen['after'], seen['replace'], seen['delete']))
