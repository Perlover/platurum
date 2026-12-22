"""BR-654 (track labels, plan v2 E7 of the first check, E6 of the second): the words of a Lightning payment (set by
LNWallet.pay_invoice) ride the one write the payment info already had before the payment's HTLC goes out — set_label's own write (plan v2 Р1) adds no second full write there.

l1: Alice pays Bob over their direct channel; Alice's wallet's save_db calls are recorded, each with whether the label is
already in the wallet at that moment, and the first update_add_htlc Alice sends. Expected value — a literal measured on
the base by hand: from the start of pay_invoice to the first update_add_htlc the base made 1 call of save_db (measured on
b147478eb, the cell run against the base's electrum/lnworker.py and electrum/wallet.py: the count held, and the label was
NOT in the wallet at that write — it was set after it, in memory only); after the cure the same count, and the label is
in the wallet at that write.
BR-696 (track pay-label): the invoice's description is no label any more — it is in the payment's record at that same
write, `labels` has nothing of a payment without the person's words, and what the payment is shown by is «coffee», as before.

l2 (review A 1 of fix round 1, its probe P1): a payment that save_payment_info refuses — «payment_hash already in use»: an
earlier attempt of the same hash was saved with another min_final_cltv_delta — leaves the label the person gave that hash
as it was (the invoice's description is not set on a payment that never started). Expected value: the person's label,
a literal written here. BR-696: nor does it get a record or the text sent with it.
"""
import asyncio

from electrum.invoices import PR_UNPAID, LN_EXPIRY_NEVER
from electrum.lnutil import SENT
from electrum.lnworker import PaymentInfo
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
            events.append(['save', w1.wallet._labels.get(key), w1.wallet.get_label_for_rhash(key)])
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
        self.assertEqual([None, 'coffee'], window[-1][1:])  # the invoice's description, written with the payment info: no label

    async def test_l2_a_refused_payment_leaves_the_label(self):
        graph = self.prepare_chans_and_peers_in_graph(self.GRAPH_DEFINITIONS['single_chan'])
        w1, w2 = graph.workers.values()
        lnaddr, pay_req = self.prepare_invoice(w2)
        key = lnaddr.paymenthash.hex()
        self.assertTrue(w1.wallet.set_label(key, 'my own label'))
        w1.save_payment_info(PaymentInfo(  # an earlier attempt of this hash, unpaid, with another min_final_cltv_delta
            payment_hash=lnaddr.paymenthash,
            amount_msat=lnaddr.get_amount_msat(),
            direction=SENT,
            status=PR_UNPAID,
            min_final_cltv_delta=lnaddr.get_min_final_cltv_delta() + 1,
            expiry_delay=LN_EXPIRY_NEVER,
            invoice_features=lnaddr.get_features(),
        ))
        with self.assertRaises(Exception) as refused:
            await w1.pay_invoice(pay_req, message='thanks')
        self.assertIn('payment_hash already in use', str(refused.exception))  # the premise: refused there
        self.assertEqual(('my own label', None), (w1.wallet._labels.get(key), w1.wallet.get_payment_note(key)))
