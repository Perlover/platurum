"""BR-654 (track labels, plan v2 E7 of the first check, E6 of the second): the label of a Lightning payment (its invoice's
description, set by LNWallet.pay_invoice) is carried by the write that save_payment_info already makes — set_label's own
write (plan v2 Р1) adds no second full write before the payment's HTLC goes out.

The cell: Alice pays Bob over their direct channel (the graph of tests/test_lnpeer.py, no trampoline); Alice's wallet's
save_db calls are recorded, each with whether the label is already in the wallet at that moment, and the first
update_add_htlc Alice sends. Expected value — a literal measured on the base by hand: from the start of pay_invoice to
the first update_add_htlc the base made 1 call of save_db (measured on b147478eb, the cell run against the base's
electrum/lnworker.py and electrum/wallet.py: the count held, and the label was NOT in the wallet at that write — it was
set after it, in memory only); after the cure the same count, and the label is in the wallet at that write.
"""
import asyncio

from electrum.util import OldTaskGroup

from .test_lnpeer import TestPeer as _LnPeerCase, PaymentDone

SAVES_BEFORE_THE_HTLC_ON_THE_BASE = 1  # measured on b147478eb (see the docblock)


class TestLightningPayLabelWrite(_LnPeerCase):

    async def test_l1_the_label_rides_the_payment_infos_write(self):
        graph = self.prepare_chans_and_peers_in_graph(self.GRAPH_DEFINITIONS['single_chan'])
        p1, p2 = graph.peers.values()
        w1, w2 = graph.workers.values()
        lnaddr, pay_req = self.prepare_invoice(w2)
        self.prepare_recipient(w2, lnaddr.paymenthash, False, False)
        key = lnaddr.paymenthash.hex()
        events = []
        real_save, real_send = w1.wallet.save_db, p1.send_message

        def save_db():
            events.append(['save', w1.wallet._labels.get(key)])
            real_save()

        def send_message(name, **kw):
            if name == 'update_add_htlc':
                events.append(['htlc'])
            return real_send(name, **kw)

        w1.wallet.save_db = save_db
        p1.send_message = send_message
        results = []

        async def pay():
            events.append(['pay'])
            result, log = await w1.pay_invoice(pay_req)
            results.append(result)

        async def f():
            async with OldTaskGroup() as group:
                for coro in (p1._message_loop(), p1.htlc_switch(), p2._message_loop(), p2.htlc_switch()):
                    await group.spawn(coro)
                await asyncio.sleep(0.01)
                await group.spawn(pay())
                for _ in range(80):
                    if results:
                        break
                    await asyncio.sleep(0.05)
                raise PaymentDone()

        with self.assertRaises(PaymentDone):
            await f()
        self.assertEqual([True], results)
        window = events[events.index(['pay']) + 1:events.index(['htlc'])]
        self.assertEqual(SAVES_BEFORE_THE_HTLC_ON_THE_BASE, len(window), events[:12])
        self.assertEqual('coffee', window[-1][1])  # the invoice's description, written with the payment info
