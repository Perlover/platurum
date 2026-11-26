"""Platurum, track lnurl-success (plan v2 P13, E16): when the core announces a sent payment as succeeded
(`payment_succeeded`), the payer already holds the payment's preimage — the key of an aes reply (LUD-10). The invoice
page reads the reply at that very event; without the preimage it would show «Could not decrypt» at «Paid!».

A real payment over a real channel between two in-process Lightning wallets (the harness of tests/test_lnpeer.py,
`single_chan`, both with and without trampoline); a callback registered for `payment_succeeded` records what the payer's
get_preimage returns for that payment hash at the moment the event runs. Expected value: the preimage the cell itself made
for the invoice.
"""
import asyncio
import os

import electrum.trampoline
from electrum import util
from electrum.lntransport import LNPeerAddr
from electrum.util import OldTaskGroup

from . import lnhelpers
from .test_lnpeer import TestPeer as _PeerHarness, PaymentDone


class TestPreimageAtPaymentSucceeded(_PeerHarness):

    async def _pay_and_watch(self, *, trampoline: bool):
        graph = self.prepare_chans_and_peers_in_graph(self.GRAPH_DEFINITIONS['single_chan'])
        p1, p2 = graph.peers.values()
        w1, w2 = graph.workers.values()
        preimage = os.urandom(32)
        lnaddr, pay_req = lnhelpers.prepare_invoice(w2, payment_preimage=preimage)
        key = lnaddr.paymenthash.hex()
        seen = []

        def on_payment_succeeded(wallet, payment_key):
            if payment_key == key:
                seen.append(w1.get_preimage(lnaddr.paymenthash))

        util.register_callback(on_payment_succeeded, ['payment_succeeded'])
        if trampoline:
            await self._activate_trampoline(w1)
            electrum.trampoline._TRAMPOLINE_NODES_UNITTESTS = {
                'bob': LNPeerAddr(host="127.0.0.1", port=9735, pubkey=w2.node_keypair.pubkey),
            }

        async def f():
            async with OldTaskGroup() as group:
                await group.spawn(p1._message_loop())
                await group.spawn(p1.htlc_switch())
                await group.spawn(p2._message_loop())
                await group.spawn(p2.htlc_switch())
                await asyncio.sleep(0.01)
                result, _log = await w1.pay_invoice(pay_req)
                self.assertTrue(result)
                await asyncio.sleep(0.05)
                raise PaymentDone()

        with self.assertRaises(PaymentDone):
            await f()
        util.unregister_callback(on_payment_succeeded)
        return preimage, seen

    async def test_the_payer_has_the_preimage_at_payment_succeeded(self):
        for trampoline in (False, True):
            with self.subTest(trampoline=trampoline):
                preimage, seen = await self._pay_and_watch(trampoline=trampoline)
                self.assertEqual([preimage], seen)
