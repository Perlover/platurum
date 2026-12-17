import dataclasses
import io
import json
import logging
import threading
import types
import os
import asyncio
import time
import unittest
from unittest import mock
from decimal import Decimal
from typing import Callable, Optional, Sequence
from unittest.mock import patch

import electrum_ecc as ecc
from electrum_ecc import ECPrivkey

from electrum.address_synchronizer import TX_HEIGHT_LOCAL
from electrum import bitcoin, keystore, lnworker
from electrum.bitcoin import COIN
import electrum.trampoline
from electrum import constants
from electrum.bolt12 import BOLT12Offer, BOLT12InvoiceRequest, BOLT12Invoice
from electrum.onion_message import Bolt12RequestError, RequestFailure, create_blinded_path
from electrum.lnmsg import OnionWireSerializer, read_bigsize_int
from electrum.lnonion import BlindedPath, BlindedPathHop, BlindedPathInfo, BlindedPayInfo
from electrum.channel_db import UpdateStatus
from electrum.lnutil import (
    HtlcLog, ShortChannelID,
    NoPathFound, FeeBudgetExceeded,
    RECEIVED, SENT, MIN_FINAL_CLTV_DELTA_ACCEPTED, serialize_htlc_key, LnFeatures, HTLCOwner, PaymentFailure,
    LOCAL, REMOTE, ImportedChannelBackupStorage, make_commitment_output_to_anchor_address, UpdateAddHtlc,
    NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE,
)
from electrum.logging import console_stderr_handler
from electrum.lnmsg import decode_msg
from electrum.lnrouter import RouteEdge
from electrum.lnworker import PaySession
from electrum.bolt11 import encode_bolt11_invoice, BOLT11Addr
from electrum.lntransport import LNPeerAddr
from electrum.invoices import LN_EXPIRY_NEVER, PR_UNPAID, PR_INFLIGHT, Invoice
from electrum.lnpeer import Peer
from electrum.lnchannel import Channel, ChannelBackup, ChannelState
from electrum.lnonion import (
    OnionPacket, OnionRoutingFailure, OnionFailureCode, ProcessedOnionPacket, OnionHopsDataSingle,
)
from electrum.mpp_split import SplitConfig, SplitConfigRating
from electrum.crypto import sha256, pw_encode_with_version_and_mac, hmac_oneshot
from electrum.simple_config import SimpleConfig
from electrum.transaction import Transaction, TxOutpoint, BCDataStream
from electrum.util import bfh, UserFacingException
from electrum.storage import WalletStorage
from electrum.wallet import Abstract_Wallet
from electrum.wallet_db import WalletDB

from . import ElectrumTestCase, lnhelpers
from .lnhelpers import create_test_channels, find_free_port
from .test_onion_message import OnionNet, TIME_STEP as OM_TIME_STEP
from .toyserver.testcase import SEED, ToyInstance, ToyServerTestCase


class TestLNWallet(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        console_stderr_handler.setLevel(logging.DEBUG)

    async def asyncSetUp(self):
        self.lnwallet_anchors = self.create_mock_lnwallet(name='mock_lnwallet_anchors')
        await super().asyncSetUp()

    def test_create_payment_info(self):
        wallet = self.lnwallet_anchors
        tests = (
            (100_000, 200, 100),
            (None, 200, 100),
            (None, None, LN_EXPIRY_NEVER),
            (100_000, None, 0),
        )
        for amount_msat, min_final_cltv_delta, exp_delay in tests:
            payment_hash = wallet.create_payment_info(
                amount_msat=amount_msat,
                min_final_cltv_delta=min_final_cltv_delta,
                exp_delay=exp_delay,
            )
            self.assertIsNotNone(wallet.get_preimage(payment_hash))
            pi = wallet.get_payment_info(payment_hash, direction=RECEIVED)
            self.assertEqual(pi.amount_msat, amount_msat)
            self.assertEqual(pi.min_final_cltv_delta, min_final_cltv_delta or MIN_FINAL_CLTV_DELTA_ACCEPTED)
            self.assertEqual(pi.expiry_delay, exp_delay or LN_EXPIRY_NEVER)
            self.assertEqual(pi.db_key, f"{payment_hash.hex()}:{int(pi.direction)}")
            self.assertEqual(pi.status, PR_UNPAID)
        self.assertIsNone(wallet.get_payment_info(os.urandom(32), direction=RECEIVED))

    def test_create_payment_info__amount_must_not_be_zero(self):
        wallet = self.lnwallet_anchors
        amount_msat, min_final_cltv_delta, exp_delay = (0, 200, 100)
        with self.assertRaises(ValueError):
            wallet.create_payment_info(
                amount_msat=amount_msat,
                min_final_cltv_delta=min_final_cltv_delta,
                exp_delay=exp_delay,
            )

    async def test_route_hints_from_different_nodes_with_the_same_scid_alias(self):
        # Two nodes may give route hints to the receiver with the same scid alias. Both must be usable,
        # with the alias in the onion.
        from electrum.lnonion import calc_hops_data_for_payment
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        amount_to_pay = 100_000_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=False, amount_msat=amount_to_pay)
        bob = graph.workers['bob'].node_keypair.pubkey
        carol = graph.workers['carol'].node_keypair.pubkey
        alias = ShortChannelID.from_components(0, 1234567, 8901)
        r_tags = [[(bob, alias, 1000, 100, 40)], [(carol, alias, 1000, 100, 40)]]
        for frozen, expected_hop in (('carol', bob), ('bob', carol)):
            for chan in alice_w.channels.values():
                chan.set_frozen_for_sending(chan.node_id == graph.workers[frozen].node_keypair.pubkey)
            with mock.patch.object(BOLT11Addr, 'get_routing_info', lambda *args, **kwargs: r_tags):
                routes = await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
            self.assertEqual(1, len(routes))
            route = routes[0][0].route
            self.assertEqual(expected_hop, route[-1].start_node)
            # each hint got its own local short_channel_id
            self.assertNotEqual(alias, route[-1].short_channel_id)
            self.assertEqual(alias, route[-1].onion_short_channel_id)
            # what the user sees is the alias
            self.assertEqual(str(alias), HtlcLog(success=True, amount_msat=amount_to_pay, route=route).formatted_tuple()[1])
            # the onion has the alias
            hops_data, _, _ = calc_hops_data_for_payment(
                route, amount_to_pay, final_cltv_abs=1000, total_msat=amount_to_pay, payment_secret=bytes(32))
            onion_scids = [hop.payload['short_channel_id']['short_channel_id']
                           for hop in hops_data if 'short_channel_id' in hop.payload]
            self.assertEqual([alias], onion_scids)

    async def _routes_with_hints(self, graph, r_tags, *, frozen=None):
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=False, amount_msat=100_000_000)
        for chan in alice_w.channels.values():
            chan.set_frozen_for_sending(frozen is not None and chan.node_id == graph.workers[frozen].node_keypair.pubkey)
        with mock.patch.object(BOLT11Addr, 'get_routing_info', lambda *args, **kwargs: r_tags):
            return await alice_w.create_routes_from_invoice(100_000_000, decoded_invoice=lnaddr)

    async def test_route_hints_sharing_an_scid_alias_keep_their_blacklist_entry_whatever_their_order(self):
        # the order of the hints is shuffled for every payment
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w = graph.workers['alice']
        bob = graph.workers['bob'].node_keypair.pubkey
        carol = graph.workers['carol'].node_keypair.pubkey
        alias = ShortChannelID.from_components(0, 1234567, 8901)
        hint_bob, hint_carol = [(bob, alias, 1000, 100, 40)], [(carol, alias, 1000, 100, 40)]
        route = (await self._routes_with_hints(graph, [hint_bob, hint_carol]))[0][0].route
        failing = route[-1].start_node
        other = carol if failing == bob else bob
        # the node of the hint path finding prefers cannot reach the receiver
        alice_w.handle_error_code_from_failed_htlc(
            route=route, sender_idx=0, amount_msat=100_000_000,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.UNKNOWN_NEXT_PEER, data=b''))
        for r_tags in ([hint_carol, hint_bob], [hint_bob, hint_carol]):
            route = (await self._routes_with_hints(graph, r_tags))[0][0].route
            self.assertEqual(other, route[-1].start_node)

    async def test_route_hint_from_our_node_does_not_hide_another_one_with_the_same_scid(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice = graph.workers['alice'].node_keypair.pubkey
        bob = graph.workers['bob'].node_keypair.pubkey
        alias = ShortChannelID.from_components(0, 1234567, 8901)
        hint_alice, hint_bob = [(alice, alias, 1000, 100, 40)], [(bob, alias, 1000, 100, 40)]
        for r_tags in ([hint_alice, hint_bob], [hint_bob, hint_alice]):
            route = (await self._routes_with_hints(graph, r_tags))[0][0].route
            self.assertEqual(bob, route[-1].start_node)

    async def test_identical_route_hints_sharing_an_scid_alias_are_one_channel(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w = graph.workers['alice']
        bob = graph.workers['bob'].node_keypair.pubkey
        carol = graph.workers['carol'].node_keypair.pubkey
        alias = ShortChannelID.from_components(0, 1234567, 8901)
        r_tags = [[(bob, alias, 1000, 100, 40)], [(carol, alias, 1000, 100, 40)], [(carol, alias, 1000, 100, 40)]]
        route = (await self._routes_with_hints(graph, r_tags, frozen='bob'))[0][0].route
        self.assertEqual(carol, route[-1].start_node)
        alice_w.network.path_finder.add_edge_to_blacklist(route[-1].short_channel_id)
        with self.assertRaises(NoPathFound):
            await self._routes_with_hints(graph, r_tags, frozen='bob')

    async def test_local_scids_of_route_hints_are_not_taken_twice(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        bob = graph.workers['bob'].node_keypair.pubkey
        carol = graph.workers['carol'].node_keypair.pubkey
        dave = graph.workers['dave'].node_keypair.pubkey
        alias = ShortChannelID.from_components(0, 1234567, 8901)
        hints = [[(bob, alias, 1000, 100, 40)], [(carol, alias, 1000, 100, 40)]]
        # not one of the invoice: a crafted invoice uses the local id of the hint from bob for another hint
        local_bob = lnworker.local_scid_for_route_hint(alias, bob, dave, taken=set())
        r_tags = hints + [[(carol, local_bob, 1000, 100, 40)]]
        route = (await self._routes_with_hints(graph, r_tags, frozen='carol'))[0][0].route
        self.assertEqual(bob, route[-1].start_node)
        # nor one given to another hint (with a collision of the local ids)
        def colliding(alias, start_node, end_node, *, taken):
            return next(scid for scid in (ShortChannelID.from_components(0xFFFFFF, 0, i) for i in range(10))
                        if scid not in taken)
        with mock.patch.object(lnworker, 'local_scid_for_route_hint', colliding):
            for frozen, expected_hop in (('carol', bob), ('bob', carol)):
                route = (await self._routes_with_hints(graph, hints, frozen=frozen))[0][0].route
                self.assertEqual(expected_hop, route[-1].start_node)

    async def test_channel_update_from_the_node_of_a_route_hint_sharing_an_scid_alias(self):
        # the node of the second hint names the alias in its channel_update: the update is for that
        # hint (it must not be taken for another channel, and blacklisted)
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        amount_to_pay = 100_000_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=False, amount_msat=amount_to_pay)
        bob = graph.workers['bob'].node_keypair.pubkey
        carol = graph.workers['carol'].node_keypair.pubkey
        alias = ShortChannelID.from_components(0, 1234567, 8901)
        r_tags = [[(bob, alias, 1000, 100, 40)], [(carol, alias, 1000, 100, 40)]]
        for chan in alice_w.channels.values():
            chan.set_frozen_for_sending(chan.node_id == bob)
        with mock.patch.object(BOLT11Addr, 'get_routing_info', lambda *args, **kwargs: r_tags):
            routes = await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
        route = routes[0][0].route
        self.assertEqual(carol, route[-1].start_node)
        chan_cd = graph.channels[('carol', 'dave')][0]
        chan_upd_raw = chan_cd.get_outgoing_gossip_channel_update(scid=alias)
        failure_data = len(chan_upd_raw).to_bytes(2, 'big') + chan_upd_raw
        alice_w.handle_error_code_from_failed_htlc(
            route=route, sender_idx=0, amount_msat=amount_to_pay,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=failure_data))
        path_finder = alice_w.network.path_finder
        self.assertFalse(path_finder._is_edge_blacklisted(route[-1].short_channel_id, now=int(time.time())))
        self.assertIsNotNone(alice_w.channel_db._get_channel_update_for_private_channel(carol, alias))
        failure_log = HtlcLog(
            success=False, amount_msat=amount_to_pay, route=route, sender_idx=0,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=b''))
        self.assertEqual(str(alias), failure_log.formatted_tuple()[1])
        # the logs name the alias, as the network knows it
        self.assertIn(f'-[{alias} ', alice_w._route_to_str_for_log(route))
        self.assertNotIn(str(route[-1].short_channel_id), alice_w._route_to_str_for_log(route))
        # the same update again, e.g. for another part of the payment: the route used other parameters
        # than the update we now have, so this is not a reason to avoid the channel
        alice_w.handle_error_code_from_failed_htlc(
            route=route, sender_idx=0, amount_msat=amount_to_pay,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.FEE_INSUFFICIENT, data=bytes(8) + failure_data))
        self.assertFalse(path_finder._is_edge_blacklisted(route[-1].short_channel_id, now=int(time.time())))

    async def test_pay_invoice_rejects_second_attempt_while_first_is_inflight(self):
        """A second attempt to pay an invoice with equal payment hash must be rejected while an earlier attempt is
        still running, even before that attempt has committed any htlc to a channel yet.
        """
        sender = self.lnwallet_anchors
        recipient = self.create_mock_lnwallet(name='recipient')
        lnaddr, _pay_req = lnhelpers.prepare_invoice(recipient)
        payment_hash = lnaddr.paymenthash
        key = payment_hash.hex()
        # same payment hash, but different payment secret
        pay_req2 = Invoice.from_bech32(encode_bolt11_invoice(
            BOLT11Addr(
                paymenthash=payment_hash,
                amount=lnaddr.amount,
                tags=[
                    ('c', MIN_FINAL_CLTV_DELTA_ACCEPTED),
                    ('d', 'test'),
                    ('9', recipient.features.for_bolt11_invoice()),
                    ('x', 3600),
                ],
                payment_secret=os.urandom(32),
            ),
            recipient.node_keypair.privkey))
        self.assertEqual(key, pay_req2.rhash)

        # first payment attempt sets invoice status inflight but no htlcs have been added yet (e.g. during pathfinding)
        sender.set_invoice_status(key, PR_INFLIGHT)
        self.assertEqual({}, sender.get_payments(status='inflight'))

        with self.assertRaises(PaymentFailure):
            await sender.pay_invoice(pay_req2)
        self.assertNotIn(key, sender.logs)  # rejected before pay_to_node opened a session

    async def test_unknown_next_peer_from_several_nodes(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w = graph.workers['alice']
        alice = alice_w.node_keypair.pubkey
        bob, dave = graph.workers['bob'].node_keypair.pubkey, graph.workers['dave'].node_keypair.pubkey
        path_finder = alice_w.network.path_finder
        reporters = [bytes([2]) + bytes([i]) * 32 for i in range(1, 4)]
        def report(code, reporter, node_id, number):
            def edge(start, end, i):
                return RouteEdge(start_node=start, end_node=end, short_channel_id=ShortChannelID.from_components(1, number, i),
                                 fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=40, node_features=0)
            # the route goes on after node_id, as usual
            route = [edge(alice, reporter, 0), edge(reporter, node_id, 1), edge(node_id, reporters[-1], 2)]
            alice_w.handle_error_code_from_failed_htlc(
                route=route, sender_idx=0, amount_msat=1_000_000, failure_msg=OnionRoutingFailure(code=code, data=b''))
            return route[1].short_channel_id
        now = int(time.time())
        # other errors without a channel_update tell nothing about the next node
        for i, reporter in enumerate(reporters):
            report(OnionFailureCode.PERMANENT_CHANNEL_FAILURE, reporter, dave, i)
        self.assertFalse(path_finder._is_node_likely_offline(dave, now=now))
        for i, reporter in enumerate(reporters):
            scid = report(OnionFailureCode.UNKNOWN_NEXT_PEER, reporter, dave, 10 + i)
            self.assertTrue(path_finder._is_edge_blacklisted(scid, now=now))
        self.assertTrue(path_finder._is_node_likely_offline(dave, now=now))
        # until it returns an error itself
        route = [RouteEdge(start_node=start, end_node=end, short_channel_id=ShortChannelID.from_components(1, 40, i),
                           fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=40, node_features=0)
                 for i, (start, end) in enumerate([(alice, reporters[0]), (reporters[0], dave), (dave, reporters[1])])]
        alice_w.handle_error_code_from_failed_htlc(
            route=route, sender_idx=1, amount_msat=1_000_000,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.PERMANENT_CHANNEL_FAILURE, data=b''))
        self.assertFalse(path_finder._is_node_likely_offline(dave, now=now))
        # we are connected to bob, so it is online
        self.assertIsNotNone(alice_w.lnpeermgr.get_peer_by_pubkey(bob))
        for i, reporter in enumerate(reporters):
            report(OnionFailureCode.UNKNOWN_NEXT_PEER, reporter, bob, 20 + i)
        self.assertFalse(path_finder._is_node_likely_offline(bob, now=now))
        # nor ourselves, e.g. at the end of a circular payment
        for i, reporter in enumerate(reporters):
            report(OnionFailureCode.UNKNOWN_NEXT_PEER, reporter, alice, 30 + i)
        self.assertFalse(path_finder._is_node_likely_offline(alice, now=now))

    async def test_fee_insufficient_for_one_of_parallel_channels(self):
        await self._test_outdated_policy_of_one_of_parallel_channels(OnionFailureCode.FEE_INSUFFICIENT, 8)

    async def test_incorrect_cltv_expiry_for_one_of_parallel_channels(self):
        await self._test_outdated_policy_of_one_of_parallel_channels(OnionFailureCode.INCORRECT_CLTV_EXPIRY, 4)

    async def test_channel_disabled_for_one_of_parallel_channels(self):
        # other errors with a channel_update tell nothing about the parallel channel
        await self._test_outdated_policy_of_one_of_parallel_channels(OnionFailureCode.CHANNEL_DISABLED, 2, outdated=False)

    async def _test_outdated_policy_of_one_of_parallel_channels(self, code, offset, *, outdated=True):
        # the node rejects the policy of one of its channels to the receiver: its parallel channel with the
        # same, now likely outdated, policy is tried after the one with the new policy
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        amount_msat = 100_000_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=False, amount_msat=amount_msat)
        carol = graph.workers['carol'].node_keypair.pubkey
        hint_1, hint_2 = ShortChannelID.from_components(0, 1, 1), ShortChannelID.from_components(0, 1, 2)
        r_tags = [[(carol, hint_1, 0, 0, 40)], [(carol, hint_2, 0, 0, 40)]]
        for chan in alice_w.channels.values():
            chan.set_frozen_for_sending(chan.node_id == graph.workers['bob'].node_keypair.pubkey)
        async def last_edge():
            with mock.patch.object(BOLT11Addr, 'get_routing_info', lambda *args, **kwargs: r_tags):
                routes = await alice_w.create_routes_from_invoice(amount_msat, decoded_invoice=lnaddr)
            return routes[0][0].route
        route = await last_edge()
        failing_scid = route[-1].short_channel_id
        other_scid = ({hint_1, hint_2} - {failing_scid}).pop()
        hints = alice_w.network.path_finder.liquidity_hints
        def penalty_of_the_other():
            return hints.penalty(carol, dave_w.node_keypair.pubkey, other_scid, amount_msat=amount_msat, policy=(0, 0, 40))
        default = penalty_of_the_other()
        # an update that we cannot use (here: it cannot be decoded) tells nothing about the parallel channel
        alice_w.handle_error_code_from_failed_htlc(
            route=route, sender_idx=0, amount_msat=amount_msat,
            failure_msg=OnionRoutingFailure(code=code, data=bytes(offset) + bytes([0, 3]) + b'xyz'))
        self.assertEqual(default, penalty_of_the_other())
        alice_w.network.path_finder.clear_blacklist()
        chan_upd_raw = graph.channels[('carol', 'dave')][0].get_outgoing_gossip_channel_update(scid=failing_scid)
        self.assertGreater(decode_msg(chan_upd_raw)[1]['fee_base_msat'], 0)  # more than we paid
        alice_w.handle_error_code_from_failed_htlc(
            route=route, sender_idx=0, amount_msat=amount_msat,
            failure_msg=OnionRoutingFailure(
                code=code, data=bytes(offset) + len(chan_upd_raw).to_bytes(2, 'big') + chan_upd_raw))
        if not outdated:
            self.assertEqual(default, penalty_of_the_other())
            return
        self.assertGreater(penalty_of_the_other(), default)
        route = await last_edge()
        self.assertEqual(failing_scid, route[-1].short_channel_id)
        self.assertGreater(route[-1].fee_base_msat, 0)

    async def test_trampoline_invoice_features_and_routing_hints(self):
        """
        When the invoice_features signal trampoline support, routing hints must only
        contain trampoline nodes. When it does not, all channel can be added as r_tags.
        We only signal trampoline support in the invoice if all open channels do support trampoline.
        """
        wallet = self.lnwallet_anchors
        self.assertFalse(wallet.uses_trampoline())

        trampoline_peer = self.create_mock_lnwallet(name='trampoline_peer')
        trampoline_pubkey = trampoline_peer.node_keypair.pubkey

        regular_peer = self.create_mock_lnwallet(name='regular_peer')
        regular_pubkey = regular_peer.node_keypair.pubkey

        chan_t, _ = create_test_channels(alice_lnwallet=wallet, bob_lnwallet=trampoline_peer)
        chan_r, _ = create_test_channels(alice_lnwallet=wallet, bob_lnwallet=regular_peer)
        wallet._add_channel(chan_t)
        wallet._add_channel(chan_r)

        # only trampoline_peer is a known trampoline forwarder
        electrum.trampoline._TRAMPOLINE_NODES_UNITTESTS = {
            'trampoline_peer': LNPeerAddr(
                host="127.0.0.1",
                port=9735,
                pubkey=trampoline_pubkey,
            ),
        }
        self.addCleanup(lambda: electrum.trampoline._TRAMPOLINE_NODES_UNITTESTS.clear())

        amount_msat = 100_000

        # mixed peers: trampoline feature must be stripped, all peers in hints
        payment_hash = wallet.create_payment_info(amount_msat=amount_msat)
        pi = wallet.get_payment_info(payment_hash, direction=RECEIVED)
        self.assertFalse(
            pi.invoice_features.supports(LnFeatures.OPTION_TRAMPOLINE_ROUTING_OPT_ELECTRUM),
            "trampoline bit should be stripped when not all peers are trampoline",
        )

        lnaddr, _ = wallet.get_bolt11_invoice(payment_info=pi, message='test', fallback_address=None)
        hint_node_ids = {route[0][0] for route in lnaddr.get_routing_info()}
        self.assertEqual(hint_node_ids, {trampoline_pubkey, regular_pubkey})

        # trampoline feature should not be set if we use trampoline but one peer is not a trampoline
        old_check, wallet.uses_trampoline = wallet.uses_trampoline, lambda: True
        self.assertTrue(wallet.uses_trampoline())

        payment_hash = wallet.create_payment_info(amount_msat=amount_msat)
        pi = wallet.get_payment_info(payment_hash, direction=RECEIVED)
        self.assertFalse(
            pi.invoice_features.supports(LnFeatures.OPTION_TRAMPOLINE_ROUTING_OPT_ELECTRUM),
            "trampoline feature should not be set if we use trampoline but one peer is not a trampoline",
        )

        wallet.clear_invoices_cache()
        lnaddr, _ = wallet.get_bolt11_invoice(payment_info=pi, message='test', fallback_address=None)
        hint_node_ids = {route[0][0] for route in lnaddr.get_routing_info()}
        self.assertEqual(hint_node_ids, {trampoline_pubkey, regular_pubkey})

        wallet.uses_trampoline = old_check
        self.assertFalse(wallet.uses_trampoline())

        # all peers trampoline: we signal trampoline support, even with trampoline disabled
        electrum.trampoline._TRAMPOLINE_NODES_UNITTESTS['regular_peer'] = LNPeerAddr(
            host="127.0.0.1",
            port=9735,
            pubkey=regular_pubkey,
        )

        payment_hash2 = wallet.create_payment_info(amount_msat=amount_msat)
        pi2 = wallet.get_payment_info(payment_hash2, direction=RECEIVED)
        self.assertTrue(
            pi2.invoice_features.supports(LnFeatures.OPTION_TRAMPOLINE_ROUTING_OPT_ELECTRUM),
            "trampoline bit should be present when all peers are trampoline",
        )

        wallet.clear_invoices_cache()
        lnaddr2, _ = wallet.get_bolt11_invoice(payment_info=pi2, message='test', fallback_address=None)
        hint_node_ids2 = {route[0][0] for route in lnaddr2.get_routing_info()}
        self.assertEqual(hint_node_ids2, {trampoline_pubkey, regular_pubkey})

        # assert only trampoline peers are included in r_tags if the invoice_features signal trampoline
        del electrum.trampoline._TRAMPOLINE_NODES_UNITTESTS['regular_peer']
        wallet.clear_invoices_cache()
        lnaddr3, _ = wallet.get_bolt11_invoice(payment_info=pi2, message='test', fallback_address=None)
        hint_node_ids3 = {route[0][0] for route in lnaddr3.get_routing_info()}
        self.assertEqual(hint_node_ids3, {trampoline_pubkey})

    async def test_open_channel_just_in_time_success(self):
        wallet = self.lnwallet_anchors
        wallet.config.ZEROCONF_MIN_OPENING_FEE = 0
        wallet.config.OPEN_ZEROCONF_CHANNELS = True

        next_peer = mock.Mock(spec=Peer)
        next_chan = mock.Mock(spec=Channel)
        next_chan.get_scid_or_local_alias.return_value = bytes(8)

        funding_tx = mock.Mock()
        funding_tx.txid.return_value = os.urandom(32).hex()
        funding_tx.get_fee = lambda: 250

        wallet.open_channel_with_peer = mock.AsyncMock(return_value=(next_chan, funding_tx))
        wallet.network.try_broadcasting = mock.AsyncMock(return_value=True)

        preimage = os.urandom(32)
        payment_hash = sha256(preimage)

        htlc = mock.Mock()
        htlc.htlc_id = 0
        next_peer.send_htlc.return_value = htlc

        task = asyncio.create_task(wallet.open_channel_just_in_time(
            next_peer=next_peer,
            next_amount_msat_htlc=1000000,
            next_cltv_abs=500,
            payment_hash=payment_hash,
            next_onion=mock.Mock(spec=OnionPacket)
        ))

        await asyncio.sleep(0.1)
        wallet.save_preimage(payment_hash, preimage)
        htlc_key = await task
        htlc_key_correct = serialize_htlc_key(next_chan.get_scid_or_local_alias(), htlc.htlc_id)
        self.assertEqual(htlc_key, htlc_key_correct)

        wallet.open_channel_with_peer.assert_called_once()
        next_peer.send_htlc.assert_called_once()
        wallet.network.try_broadcasting.assert_called()

    async def test_open_channel_just_in_time_failure_channel_open(self):
        """The channel opening failed on the LSP side because the client rejected the incoming channel"""
        wallet = self.lnwallet_anchors
        wallet.config.ZEROCONF_MIN_OPENING_FEE = 0
        wallet.config.OPEN_ZEROCONF_CHANNELS = True
        next_peer = mock.Mock(spec=Peer)
        wallet.open_channel_with_peer = mock.AsyncMock(side_effect=Exception("peer rejected incoming channel"))
        preimage = os.urandom(32)
        wallet.save_preimage(sha256(preimage), preimage)
        wallet._cleanup_failed_jit_channel = mock.AsyncMock()

        with self.assertRaises(OnionRoutingFailure):
            await wallet.open_channel_just_in_time(
                next_peer=next_peer,
                next_amount_msat_htlc=1000000,
                next_cltv_abs=500,
                payment_hash=sha256(preimage),
                next_onion=mock.Mock(spec=OnionPacket)
            )

        self.assertIsNone(wallet.get_preimage(sha256(preimage)))
        wallet._cleanup_failed_jit_channel.assert_not_called()

    async def test_open_channel_just_in_time_failure_send_htlc(self):
        """The LSP fails to forward the htlc to the client"""
        wallet = self.lnwallet_anchors
        wallet.config.ZEROCONF_MIN_OPENING_FEE = 0
        wallet.config.OPEN_ZEROCONF_CHANNELS = True

        next_peer = mock.Mock(spec=Peer)
        chan = mock.Mock(spec=Channel)
        funding_tx = mock.Mock()

        wallet.open_channel_with_peer = mock.AsyncMock(return_value=(chan, funding_tx))
        next_peer.send_htlc.side_effect = Exception("couldn't send htlc, peer disconnected")
        preimage = os.urandom(32)
        wallet.save_preimage(sha256(preimage), preimage)
        wallet._cleanup_failed_jit_channel = mock.AsyncMock()

        with self.assertRaises(OnionRoutingFailure):
            await wallet.open_channel_just_in_time(
                next_peer=next_peer,
                next_amount_msat_htlc=1000000,
                next_cltv_abs=500,
                payment_hash=sha256(preimage),
                next_onion=mock.Mock(spec=OnionPacket)
            )

        self.assertIsNone(wallet.get_preimage(sha256(preimage)))
        wallet._cleanup_failed_jit_channel.assert_called_once_with(chan)

    async def test_open_channel_just_in_time_failure_preimage_timeout(self):
        """The client never releases the preimage"""
        wallet = self.lnwallet_anchors
        wallet.config.ZEROCONF_MIN_OPENING_FEE = 0
        wallet.config.OPEN_ZEROCONF_CHANNELS = True

        next_peer = mock.Mock(spec=Peer)
        chan = mock.Mock(spec=Channel)
        funding_tx = mock.Mock()

        wallet.open_channel_with_peer = mock.AsyncMock(return_value=(chan, funding_tx))

        htlc = mock.Mock()
        next_peer.send_htlc.return_value = htlc

        wallet._cleanup_failed_jit_channel = mock.AsyncMock()

        with mock.patch('electrum.lnworker.LN_P2P_NETWORK_TIMEOUT', 0.01):
            with self.assertRaises(OnionRoutingFailure):
                await wallet.open_channel_just_in_time(
                    next_peer=next_peer,
                    next_amount_msat_htlc=1000000,
                    next_cltv_abs=500,
                    payment_hash=os.urandom(32),
                    next_onion=mock.Mock(spec=OnionPacket)
                )

        wallet._cleanup_failed_jit_channel.assert_called_once_with(chan)

    async def test_open_channel_just_in_time_failure_broadcast(self):
        wallet = self.lnwallet_anchors
        wallet.config.ZEROCONF_MIN_OPENING_FEE = 0
        wallet.config.OPEN_ZEROCONF_CHANNELS = True

        next_peer = mock.Mock(spec=Peer)
        chan = mock.Mock(spec=Channel)

        funding_tx = mock.Mock()

        wallet.open_channel_with_peer = mock.AsyncMock(return_value=(chan, funding_tx))

        preimage = os.urandom(32)
        wallet.save_preimage(sha256(preimage), preimage)

        wallet.network.try_broadcasting = mock.AsyncMock(return_value=False)
        wallet.wallet.adb.get_tx_height = mock.Mock(return_value=mock.Mock(height=lambda: TX_HEIGHT_LOCAL))

        wallet._cleanup_failed_jit_channel = mock.AsyncMock()

        with mock.patch('electrum.lnworker.ZEROCONF_TIMEOUT', 0.01), \
             mock.patch('electrum.lnworker.asyncio.sleep', new_callable=mock.AsyncMock):
             with self.assertRaises(OnionRoutingFailure):
                await wallet.open_channel_just_in_time(
                    next_peer=next_peer,
                    next_amount_msat_htlc=1000000,
                    next_cltv_abs=500,
                    payment_hash=sha256(preimage),
                    next_onion=mock.Mock(spec=OnionPacket)
                )

        self.assertIsNone(wallet.get_preimage(sha256(preimage)))
        wallet._cleanup_failed_jit_channel.assert_called_once_with(chan)

    async def test_open_channel_just_in_time_config_disabled(self):
        """open_channel_just_in_time rejects to open a channel if the config is disabled"""
        wallet = self.lnwallet_anchors
        wallet.config.ZEROCONF_MIN_OPENING_FEE = 0
        wallet.config.OPEN_ZEROCONF_CHANNELS = False

        with self.assertRaises(AssertionError):
            await wallet.open_channel_just_in_time(
                next_peer=mock.Mock(spec=Peer),
                next_amount_msat_htlc=1000000,
                next_cltv_abs=500,
                payment_hash=os.urandom(32),
                next_onion=mock.Mock(spec=OnionPacket)
            )

    async def test_maybe_forward_htlc_jit_checks_incoming_htlc(self):
        """before opening a just-in-time channel, the incoming htlc must pass the same
        amount and cltv checks as for a regular forward"""
        wallet = self.lnwallet_anchors
        wallet.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS = True
        wallet.lnpeermgr.features |= LnFeatures.OPTION_ZEROCONF_OPT
        next_peer = mock.Mock(spec=Peer)
        next_peer.accepts_zeroconf.return_value = True
        next_peer.channels = {}
        wallet.get_peer_by_static_jit_scid_alias = lambda scid: next_peer
        wallet.open_channel_just_in_time = mock.AsyncMock(return_value='htlc_key')
        height = wallet.network.get_local_height()
        next_amount_msat = 1_000_000
        next_cltv_abs = height + 1000

        async def forward(*, amount_msat: int, cltv_abs: int, next_cltv_abs: int = next_cltv_abs) -> str:
            htlc = UpdateAddHtlc(
                amount_msat=amount_msat,
                payment_hash=os.urandom(32),
                cltv_abs=cltv_abs,
                htlc_id=0,
                timestamp=int(time.time()))
            processed_onion = ProcessedOnionPacket(
                are_we_final=False,
                hop_data=OnionHopsDataSingle(payload={
                    'short_channel_id': {'short_channel_id': os.urandom(8)},
                    'amt_to_forward': {'amt_to_forward': next_amount_msat},
                    'outgoing_cltv_value': {'outgoing_cltv_value': next_cltv_abs},
                }),
                next_packet=mock.Mock(spec=OnionPacket),
                trampoline_onion_packet=None)
            return await wallet._maybe_forward_htlc(
                incoming_chan=mock.Mock(spec=Channel),
                htlc=htlc,
                processed_onion=processed_onion)

        with self.subTest(msg="incoming amount lower than forwarded amount"):
            with self.assertRaises(OnionRoutingFailure) as ctx:
                await forward(amount_msat=next_amount_msat - 1, cltv_abs=next_cltv_abs + 144)
            self.assertEqual(ctx.exception.code, OnionFailureCode.FEE_INSUFFICIENT)
        with self.subTest(msg="incoming cltv delta too small"):
            with self.assertRaises(OnionRoutingFailure) as ctx:
                await forward(amount_msat=next_amount_msat, cltv_abs=next_cltv_abs + 143)
            self.assertEqual(ctx.exception.code, OnionFailureCode.INCORRECT_CLTV_EXPIRY)
        with self.subTest(msg="incoming htlc expires too soon"):
            with self.assertRaises(OnionRoutingFailure) as ctx:
                await forward(
                    amount_msat=next_amount_msat,
                    cltv_abs=height + MIN_FINAL_CLTV_DELTA_ACCEPTED,
                    next_cltv_abs=height + MIN_FINAL_CLTV_DELTA_ACCEPTED - 144)
            self.assertEqual(ctx.exception.code, OnionFailureCode.EXPIRY_TOO_SOON)
            self.assertEqual(ctx.exception.data, b'\x00\x00')  # empty channel_update
        wallet.open_channel_just_in_time.assert_not_called()

        with self.subTest(msg="valid htlc opens the channel"):
            htlc_key = await forward(amount_msat=next_amount_msat, cltv_abs=next_cltv_abs + 144)
            self.assertEqual(htlc_key, 'htlc_key')
            wallet.open_channel_just_in_time.assert_awaited_once()
            kwargs = wallet.open_channel_just_in_time.call_args.kwargs
            self.assertEqual(kwargs['next_amount_msat_htlc'], next_amount_msat)
            self.assertEqual(kwargs['next_cltv_abs'], next_cltv_abs)

    async def test_maybe_forward_trampoline_jit_checks_outgoing_cltv(self):
        """the outgoing cltv of a trampoline forward to a just-in-time channel is chosen by the sender.
        It must be checked before creating the onion, so that the incoming htlcs get failed"""
        wallet = self.lnwallet_anchors
        wallet.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS = True
        wallet.config.EXPERIMENTAL_LN_FORWARD_TRAMPOLINE_PAYMENTS = True
        wallet.lnpeermgr.features |= LnFeatures.OPTION_ZEROCONF_OPT
        next_node_id = ecc.ECPrivkey.generate_random_key().get_public_key_bytes()
        next_peer = mock.Mock(spec=Peer)
        next_peer.pubkey = next_node_id
        next_peer.accepts_zeroconf.return_value = True
        next_peer.channels = {}
        wallet.lnpeermgr.get_peer_by_pubkey = lambda pubkey: next_peer if pubkey == next_node_id else None
        wallet.open_channel_just_in_time = mock.AsyncMock(return_value='htlc_key')
        height = wallet.network.get_local_height()
        amount_msat = 1_000_000

        async def forward(*, out_cltv_abs: int, cltv_delta: int = 576) -> None:
            trampoline_onion = ProcessedOnionPacket(
                are_we_final=False,
                hop_data=OnionHopsDataSingle(payload={
                    'outgoing_node_id': {'outgoing_node_id': next_node_id},
                    'amt_to_forward': {'amt_to_forward': amount_msat},
                    'outgoing_cltv_value': {'outgoing_cltv_value': out_cltv_abs},
                    'invoice_features': {'invoice_features': 0},
                    'invoice_routing_info': {'invoice_routing_info': b''},
                }),
                next_packet=mock.Mock(spec=OnionPacket),
                trampoline_onion_packet=None)
            await wallet._maybe_forward_trampoline(
                payment_hash=os.urandom(32),
                closest_inc_cltv_abs=out_cltv_abs + cltv_delta,
                total_msat=amount_msat,
                any_trampoline_onion=trampoline_onion,
                fw_payment_key='fw_payment_key')

        with self.subTest(msg="outgoing htlc already expired"):
            with self.assertRaises(OnionRoutingFailure) as ctx:
                await forward(out_cltv_abs=height - 1)
            self.assertEqual(ctx.exception.code, OnionFailureCode.TRAMPOLINE_EXPIRY_TOO_SOON)
        with self.subTest(msg="outgoing htlc expires too soon for the recipient"):
            with self.assertRaises(OnionRoutingFailure) as ctx:
                await forward(out_cltv_abs=height + MIN_FINAL_CLTV_DELTA_ACCEPTED - 2)
            self.assertEqual(ctx.exception.code, OnionFailureCode.TRAMPOLINE_EXPIRY_TOO_SOON)
        with self.subTest(msg="outgoing htlc expires too far into the future"):
            with self.assertRaises(OnionRoutingFailure) as ctx:
                await forward(out_cltv_abs=height + NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE)
            self.assertEqual(ctx.exception.code, OnionFailureCode.EXPIRY_TOO_FAR)
        with self.subTest(msg="incoming cltv delta too small"):
            with self.assertRaises(OnionRoutingFailure) as ctx:
                await forward(out_cltv_abs=height + 1000, cltv_delta=144)
            self.assertEqual(ctx.exception.code, OnionFailureCode.TRAMPOLINE_EXPIRY_TOO_SOON)
        wallet.open_channel_just_in_time.assert_not_called()

        with self.subTest(msg="latest accepted outgoing cltv opens the channel"):
            await forward(out_cltv_abs=height + NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE - 1)
            wallet.open_channel_just_in_time.assert_awaited_once()
            kwargs = wallet.open_channel_just_in_time.call_args.kwargs
            self.assertEqual(kwargs['next_cltv_abs'], height + NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE)

    async def test_cleanup_failed_jit_channel(self):
        wallet = self.lnwallet_anchors

        chan = mock.Mock(spec=Channel)
        chan_id = os.urandom(32).hex()
        chan.channel_id = chan_id
        funding_txid = os.urandom(32).hex()
        chan.funding_outpoint = mock.Mock()
        chan.funding_outpoint.txid = funding_txid
        chan.get_funding_height.return_value = None

        # close_channel fails with exception
        wallet.close_channel = mock.AsyncMock(side_effect=Exception("peer disconnected"))
        wallet.remove_channel = mock.Mock()
        wallet.lnwatcher = mock.Mock()
        wallet.lnwatcher.stop = mock.AsyncMock()
        wallet.lnwatcher.adb = mock.Mock()
        wallet.lnwatcher.adb.remove_transaction = mock.Mock()

        await wallet._cleanup_failed_jit_channel(chan)

        wallet.close_channel.assert_called_once_with(chan_id)
        chan.set_state.assert_called_once_with(ChannelState.REDEEMED, force=True)
        wallet.lnwatcher.adb.remove_transaction.assert_called_once_with(funding_txid)
        wallet.remove_channel.assert_called_once_with(chan_id)

    async def test_receive_requires_jit_channel(self):
        wallet = self.lnwallet_anchors

        with self.subTest(msg="cannot get jit channel"):
            wallet.can_get_zeroconf_channel = mock.Mock(return_value=False)
            wallet.num_sats_can_receive = mock.Mock(return_value=Decimal(0))
            self.assertFalse(wallet.receive_requires_jit_channel(1_000_000))

        # Platurum (BR-290, receive-parts plan v1 D3 + check E3 d): an amount is compared with M (what the channels take
        # in parts, can_receive_in_parts_sat), not with X; X is mocked to 0 so that only M can decide
        with self.subTest(msg="could get zeroconf channel but doesn't need one"):
            wallet.can_get_zeroconf_channel = mock.Mock(return_value=True)
            wallet.num_sats_can_receive = mock.Mock(return_value=Decimal(0))
            wallet.can_receive_in_parts_sat = mock.Mock(return_value=2000)
            self.assertFalse(wallet.receive_requires_jit_channel(1_000_000))

        with self.subTest(msg="could get zeroconf channel and needs one"):
            wallet.can_get_zeroconf_channel = mock.Mock(return_value=True)
            wallet.num_sats_can_receive = mock.Mock(return_value=Decimal(0))
            wallet.can_receive_in_parts_sat = mock.Mock(return_value=500)
            self.assertTrue(wallet.receive_requires_jit_channel(1_000_000))

        with self.subTest(msg="could get one but can receive exactly the requested amount"):
            wallet.can_get_zeroconf_channel = mock.Mock(return_value=True)
            wallet.num_sats_can_receive = mock.Mock(return_value=Decimal(0))
            wallet.can_receive_in_parts_sat = mock.Mock(return_value=1000)
            self.assertFalse(wallet.receive_requires_jit_channel(1_000_000))

        with self.subTest(msg="0 amount invoice, could get channel but can receive something"):
            wallet.can_get_zeroconf_channel = mock.Mock(return_value=True)
            wallet.num_sats_can_receive = mock.Mock(return_value=Decimal(1))
            self.assertFalse(wallet.receive_requires_jit_channel(None))

        with self.subTest(msg="0 amount invoice (None amount), cannot receive anything and can get channel"):
            wallet.can_get_zeroconf_channel = mock.Mock(return_value=True)
            wallet.num_sats_can_receive = mock.Mock(return_value=Decimal(0))
            self.assertTrue(wallet.receive_requires_jit_channel(None))

        with self.subTest(msg="0 amount invoice (0 msat), cannot receive anything, could get channel"):
            wallet.can_get_zeroconf_channel = mock.Mock(return_value=True)
            wallet.num_sats_can_receive = mock.Mock(return_value=Decimal(0))
            self.assertTrue(wallet.receive_requires_jit_channel(0))

    async def test_can_get_zeroconf_channel(self):
        wallet = self.lnwallet_anchors
        valid_peer = "02" * 33 + "@localhost:9735"

        with self.subTest(msg="disabled in config"):
            wallet.config.OPEN_ZEROCONF_CHANNELS = False
            wallet.config.ZEROCONF_TRUSTED_NODE = valid_peer
            self.assertFalse(wallet.can_get_zeroconf_channel())

        with self.subTest(msg="enabled, but no trusted node configured"):
            wallet.config.OPEN_ZEROCONF_CHANNELS = True
            wallet.config.ZEROCONF_TRUSTED_NODE = ''
            self.assertFalse(wallet.can_get_zeroconf_channel())

        with self.subTest(msg="enabled, invalid trusted node string"):
            wallet.config.OPEN_ZEROCONF_CHANNELS = True
            wallet.config.ZEROCONF_TRUSTED_NODE = "invalid_node_string"
            self.assertFalse(wallet.can_get_zeroconf_channel())

        with self.subTest(msg="enabled, valid trusted node, but not connected"):
            wallet.config.OPEN_ZEROCONF_CHANNELS = True
            wallet.config.ZEROCONF_TRUSTED_NODE = valid_peer
            self.assertFalse(wallet.can_get_zeroconf_channel())

        with self.subTest(msg="enabled, valid trusted node, and connected"):
            wallet.lnpeermgr.get_peer_by_pubkey = mock.Mock(return_value=mock.Mock(spec=Peer))
            wallet.config.OPEN_ZEROCONF_CHANNELS = True
            wallet.config.ZEROCONF_TRUSTED_NODE = valid_peer
            self.assertTrue(wallet.can_get_zeroconf_channel())

    async def test_rebalance_channels(self):
        graph_def = {
            'alice': {
                'channels': {
                    'bob': [
                        {
                            'local_balance_msat': 10_000_000_000,
                            'remote_balance_msat': 50_000_000,
                        },
                        {
                            'local_balance_msat': 50_000_000,
                            'remote_balance_msat': 10_000_000_000,
                        },
                    ],
                },
            },
            'bob': {
                'config': {
                    SimpleConfig.EXPERIMENTAL_LN_FORWARD_PAYMENTS: True,
                },
            },
        }
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, graph_def)
        alice, bob = graph.workers.values()
        peer_ab, peer_ba = graph.peers.values()
        await alice.lnpeermgr.taskgroup.spawn(peer_ab.main_loop())
        await bob.lnpeermgr.taskgroup.spawn(peer_ba.main_loop())
        self.assertFalse(alice.uses_trampoline())
        chan0 = graph.channels[('alice', 'bob')][0]
        chan1 = graph.channels[('alice', 'bob')][1]

        # test num_sats_can_rebalance
        self.assertGreater(alice.num_sats_can_rebalance(chan0, chan1), 9_000_000)
        chan0.set_frozen_for_sending(True)
        self.assertEqual(alice.num_sats_can_rebalance(chan0, chan1), 0)
        chan0.set_frozen_for_sending(False)
        chan1.set_frozen_for_receiving(True)
        self.assertEqual(alice.num_sats_can_rebalance(chan0, chan1), 0)
        chan1.set_frozen_for_receiving(False)

        # simple rebalance: alice chan1 -> bob -> alice chan2
        rebalance_amount = 60_000_000
        self.assertEqual(chan0.balance(HTLCOwner.LOCAL), 10_000_000_000)
        success, log = await alice.rebalance_channels(chan0, chan1, amount_msat=rebalance_amount)
        self.assertTrue(success, msg=log)
        self.assertLessEqual(chan0.balance(HTLCOwner.LOCAL), 10_000_000_000 - rebalance_amount)
        self.assertEqual(chan1.balance(HTLCOwner.LOCAL), 50_000_000 + rebalance_amount)

        # test another rebalance, with partially frozen channels
        chan0.set_frozen_for_receiving(True)  # shouldn't matter, this channel will send
        chan1.set_frozen_for_sending(True)  # shouldn't matter, this channel will receive
        success, log = await alice.rebalance_channels(chan0, chan1, amount_msat=150_000_000)
        self.assertTrue(success, msg=log)

    async def test_payment_multipart_single_channel_split(self):
        """A split configuration can put multiple parts on a single channel. The parts
        must then be sent over that channel, instead of the pathfinder freely choosing
        a first hop, which would ignore the balance allocation of the config."""
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        dave_w.features |= LnFeatures.BASIC_MPP_OPT
        self.assertFalse(alice_w.uses_trampoline())
        amount_to_pay = 200_000_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=True, amount_msat=amount_to_pay)
        # force a split config with two parts on the high-fee alice-bob channel,
        # although the pathfinder considers the route via carol cheaper
        bob_chan = graph.channels[('alice', 'bob')][0]
        split_config = SplitConfig({(bob_chan.channel_id, bob_chan.node_id): [amount_to_pay // 2, amount_to_pay // 2]})
        alice_w.suggest_payment_splits = lambda **kwargs: [SplitConfigRating(config=split_config, rating=0)]
        routes = await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
        self.assertEqual(2, len(routes))
        for shi, _, _ in routes:
            # all constructed routes use the outgoing channel of the split config
            self.assertEqual(bob_chan.short_channel_id, shi.route[0].short_channel_id)

    async def test_mpp_parts_see_each_other_as_inflight_during_pathfinding(self):
        """While the routes of one split configuration are computed, none of the htlcs are sent
        yet, so without extra accounting all parts would pick the same (cheapest) path."""
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        dave_w.features |= LnFeatures.BASIC_MPP_OPT
        amount_to_pay = 200_000_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=True, amount_msat=amount_to_pay)
        bob_chan = graph.channels[('alice', 'bob')][0]
        split_config = SplitConfig({(bob_chan.channel_id, bob_chan.node_id): [amount_to_pay // 2, amount_to_pay // 2]})
        alice_w.suggest_payment_splits = lambda **kwargs: [SplitConfigRating(config=split_config, rating=0)]
        hints = alice_w.network.path_finder.liquidity_hints
        def num_inflight() -> int:
            return sum(h.num_inflight_htlcs(True) + h.num_inflight_htlcs(False) for h in hints._liquidity_hints.values())
        seen = []
        orig = alice_w.create_route_for_single_htlc
        def wrapped(**kwargs):
            seen.append(num_inflight())
            return orig(**kwargs)
        alice_w.create_route_for_single_htlc = wrapped
        routes = await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
        self.assertEqual(2, len(routes))
        self.assertEqual(0, seen[0])
        self.assertEqual(len(routes[0][0].route), seen[1])
        # the temporary accounting is undone: the real one happens in pay_to_route
        self.assertEqual(0, num_inflight())

    async def test_route_over_the_fee_budget_is_reported_as_such(self):
        # path finding only considers paths within the fee budget. When it finds none, it looks for the path
        # with the lowest fees: if that one exceeds the budget, the payment fails because of the budget,
        # and not with "no path found".
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        amount_to_pay = 100_000_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=True, amount_msat=amount_to_pay)
        path_finder = alice_w.network.path_finder
        orig = path_finder.find_route
        max_fees = []
        def wrapped(**kwargs):
            max_fees.append((kwargs.get('max_fee_msat'), kwargs.get('penalty_weight', 1)))
            return orig(**kwargs)
        path_finder.find_route = wrapped
        # the route hints of the invoice, with a fee of 1 sat
        r_tags = [[(pubkey, scid, 1000, fee_proportional_millionths, cltv_delta)
                   for (pubkey, scid, _fee_base_msat, fee_proportional_millionths, cltv_delta) in path]
                  for path in lnaddr.get_routing_info()]
        self.assertTrue(r_tags)
        alice_w.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 0
        alice_w.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = 0
        with mock.patch.object(BOLT11Addr, 'get_routing_info', lambda *args, **kwargs: r_tags):
            with self.assertRaises(FeeBudgetExceeded):
                await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
            self.assertEqual([(0, 1), (None, 0)], max_fees[:2])
            self.assertNotIn((0, 0.25), max_fees)  # no other search, as no path is within the budget
            # with a budget, the first search finds a route within it
            max_fees.clear()
            alice_w.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 10_000
            routes = await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
            self.assertEqual(1, len(routes))
            self.assertEqual([(10_000 * amount_to_pay // 1_000_000, 1)], max_fees)

    async def _create_routes_with_route_hints(self, hops_after_x, *, carol_to_x_fee_msat, budget_msat, penalty_weight=1):
        """Route hints of the invoice: carol -> x, then the paths from x to dave given as
        lists of (node after x or None for dave, fee_base_msat) per hop.
        Returns the channels of the route after ours, and the path finding searches.
        For 500 sat, the penalty for unknown liquidity is 550 msat per channel."""
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        amount_to_pay = 500_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=True, amount_msat=amount_to_pay)
        carol = graph.workers['carol'].node_keypair.pubkey
        x = bytes([2]) + b'x' * 32
        # channels are numbered from 60 (carol -> x), in the order of the hops
        paths, number = [], 61
        for hops_from_x in hops_after_x:
            path, start = [], x
            for node_after, fee_base_msat in hops_from_x:
                path.append((start, ShortChannelID.from_components(0, 0, number), fee_base_msat, 0, 40))
                start, number = node_after, number + 1
            paths.append(path)
        # a route hint starts at its first node and ends at dave: the first one goes from carol over x
        r_tags = [[(carol, ShortChannelID.from_components(0, 0, 60), carol_to_x_fee_msat, 0, 40)] + paths[0]]
        r_tags += paths[1:]
        alice_w.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 0
        alice_w.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = budget_msat
        path_finder = alice_w.network.path_finder
        orig = path_finder.find_route
        searches = []
        def wrapped(**kwargs):
            searches.append((kwargs.get('max_fee_msat'), kwargs.get('penalty_weight', 1)))
            return orig(**kwargs)
        path_finder.find_route = wrapped
        with mock.patch.object(BOLT11Addr, 'get_routing_info', lambda *args, **kwargs: r_tags), \
                mock.patch.object(PaySession, 'penalty_weight', lambda self: penalty_weight):
            routes = await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
        self.assertEqual(1, len(routes))
        route = routes[0][0].route
        return [edge.short_channel_id.output_index for edge in route[1:]], searches

    async def test_route_within_the_fee_budget_found_with_lower_penalties_is_used(self):
        # From x: to dave (2.2 sat), over y (1.9 sat), or over p and q (1.8 sat). With a budget of 32 sat,
        # path finding reaches x over the direct channel to dave, which is cheaper in fees and penalties,
        # and finds no path within the budget. The path with the lowest fees (over p and q) is within it,
        # so path finding is run again with lower penalties, and finds the path over y.
        y, p, q = (bytes([2]) + bytes([c]) * 32 for c in b'ypq')
        channels, searches = await self._create_routes_with_route_hints(
            [[(None, 2200)], [(y, 0), (None, 1900)], [(p, 0), (q, 0), (None, 1800)]],
            carol_to_x_fee_msat=30_000, budget_msat=32_000)
        self.assertEqual([60, 62, 63], channels)
        self.assertEqual([(32_000, 1), (None, 0), (32_000, 0.25)], searches)

    async def test_route_within_the_fee_budget_found_with_lower_penalties_keeps_the_weight_of_the_payment(self):
        # after 40 failed htlcs (weight 5), the search with lower penalties still prefers fewer channels:
        # from x, over y (1 sat) rather than over p and q (0.7 sat)
        y, p, q = (bytes([2]) + bytes([c]) * 32 for c in b'ypq')
        channels, searches = await self._create_routes_with_route_hints(
            [[(None, 2200)], [(y, 0), (None, 1000)], [(p, 0), (q, 0), (None, 700)]],
            carol_to_x_fee_msat=30_000, budget_msat=32_000, penalty_weight=5)
        self.assertEqual([60, 62, 63], channels)
        self.assertEqual([(32_000, 5), (None, 0), (32_000, 1.25)], searches)

    async def test_route_within_the_fee_budget_with_the_lowest_fees_is_used_as_the_last_resort(self):
        # From x: to dave (2.1 sat), or over p and q (1.9 sat). Even with lower penalties, path finding
        # reaches x over the direct channel, and the path with the lowest fees is used: its fees are
        # exactly the budget.
        p, q = (bytes([2]) + bytes([c]) * 32 for c in b'pq')
        channels, searches = await self._create_routes_with_route_hints(
            [[(None, 2100)], [(p, 0), (q, 0), (None, 1900)]],
            carol_to_x_fee_msat=30_000, budget_msat=31_900)
        self.assertEqual([60, 62, 63, 64], channels)
        self.assertEqual([(31_900, 1), (None, 0), (31_900, 0.25)], searches)

    async def test_no_further_search_if_the_budget_left_no_path_out(self):
        # without route hints, dave cannot be reached at all
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        amount_to_pay = 100_000_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=False, amount_msat=amount_to_pay)
        path_finder = alice_w.network.path_finder
        orig = path_finder.find_route
        searches = []
        def wrapped(**kwargs):
            searches.append((kwargs.get('max_fee_msat'), kwargs.get('penalty_weight', 1)))
            return orig(**kwargs)
        path_finder.find_route = wrapped
        with self.assertRaises(NoPathFound):
            await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
        self.assertTrue(searches)
        self.assertEqual({(amount_to_pay * 10_000 // 1_000_000, 1)}, set(searches))

    def _paysession(self) -> PaySession:
        return PaySession(
            payment_hash=bytes(32), payment_secret=bytes(32), initial_trampoline_fee_level=0,
            invoice_features=0, r_tags=[], min_final_cltv_delta=144, amount_to_pay=1_000_000,
            invoice_pubkey=bytes(33), uses_trampoline=False)

    def test_penalties_grow_with_the_failed_htlcs_of_a_payment(self):
        # when cheap paths keep failing, paths with fewer channels of unknown liquidity get preferred
        paysession = self._paysession()
        for num_failed, weight in ((0, 1), (5, 1.5), (10, 2), (25, 3.5), (90, 10), (200, 10)):
            paysession.num_failed_htlcs = num_failed
            self.assertEqual(weight, paysession.penalty_weight())

    async def test_paysession_counts_failed_htlcs(self):
        paysession = self._paysession()
        for success in (False, True, False):
            paysession._amount_inflight += 1000
            paysession._nhtlcs_inflight += 1
            paysession.sent_htlcs_q.put_nowait(HtlcLog(success=success, amount_msat=1000))
            await paysession.wait_for_one_htlc_to_resolve()
        self.assertEqual(2, paysession.num_failed_htlcs)

    async def test_path_finding_uses_the_penalty_weight_of_the_payment(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        amount_to_pay = 100_000_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=True, amount_msat=amount_to_pay)
        path_finder = alice_w.network.path_finder
        orig = path_finder.find_route
        weights = []
        def wrapped(**kwargs):
            weights.append(kwargs.get('penalty_weight', 1))
            return orig(**kwargs)
        path_finder.find_route = wrapped
        with mock.patch.object(PaySession, 'penalty_weight', lambda self: 3):
            routes = await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
        self.assertEqual(1, len(routes))
        self.assertEqual([3], weights)

    async def test_mpp_parts_get_their_share_of_the_fee_budget_in_path_finding(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        dave_w.features |= LnFeatures.BASIC_MPP_OPT
        amount_to_pay = 200_000_000
        alice_w.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 10_000
        alice_w.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = 0
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=True, amount_msat=amount_to_pay)
        bob_chan = graph.channels[('alice', 'bob')][0]
        split_config = SplitConfig({(bob_chan.channel_id, bob_chan.node_id): [amount_to_pay // 2, amount_to_pay // 2]})
        alice_w.suggest_payment_splits = lambda **kwargs: [SplitConfigRating(config=split_config, rating=0)]
        orig = alice_w.create_route_for_single_htlc
        max_fees, weights = [], []
        def wrapped(**kwargs):
            max_fees.append(kwargs['max_fee_msat'])
            weights.append(kwargs['penalty_weight'])
            return orig(**kwargs)
        alice_w.create_route_for_single_htlc = wrapped
        with mock.patch.object(PaySession, 'penalty_weight', lambda self: 3):
            routes = await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
        self.assertEqual(2, len(routes))
        budget_msat = amount_to_pay * 10_000 // 1_000_000
        # (track pay-ceiling D3) routed from the largest (equal here: in order), each part its share by amount of what is
        # left: the first half the budget; its route's fee is 0 (dave's route hint for bob -> dave carries fee 0: the
        # peers never exchanged channel updates in this cell), so the second part is handed the whole budget
        self.assertEqual([budget_msat // 2, budget_msat], max_fees)
        self.assertEqual([3, 3], weights)  # the penalty weight of the payment, for every part

    async def test_mpp_parts_inflight_accounting_is_undone_on_failure(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        dave_w.features |= LnFeatures.BASIC_MPP_OPT
        amount_to_pay = 200_000_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=True, amount_msat=amount_to_pay)
        bob_chan = graph.channels[('alice', 'bob')][0]
        split_config = SplitConfig({(bob_chan.channel_id, bob_chan.node_id): [amount_to_pay // 2, amount_to_pay // 2]})
        alice_w.suggest_payment_splits = lambda **kwargs: [SplitConfigRating(config=split_config, rating=0)]
        hints = alice_w.network.path_finder.liquidity_hints
        orig = alice_w.create_route_for_single_htlc
        calls = []
        def wrapped(**kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise NoPathFound()
            return orig(**kwargs)
        alice_w.create_route_for_single_htlc = wrapped
        with self.assertRaises(NoPathFound):
            await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
        self.assertEqual(2, len(calls))
        self.assertEqual(0, sum(h.num_inflight_htlcs(True) + h.num_inflight_htlcs(False) for h in hints._liquidity_hints.values()))

    async def test_mpp_parts_inflight_accounting_keeps_real_inflight_htlcs(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w, dave_w = graph.workers['alice'], graph.workers['dave']
        dave_w.features |= LnFeatures.BASIC_MPP_OPT
        amount_to_pay = 200_000_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(dave_w, include_routing_hints=True, amount_msat=amount_to_pay)
        bob_chan = graph.channels[('alice', 'bob')][0]
        split_config = SplitConfig({(bob_chan.channel_id, bob_chan.node_id): [amount_to_pay // 2, amount_to_pay // 2]})
        alice_w.suggest_payment_splits = lambda **kwargs: [SplitConfigRating(config=split_config, rating=0)]
        hints = alice_w.network.path_finder.liquidity_hints
        hints.add_htlc(alice_w.node_keypair.pubkey, graph.workers['bob'].node_keypair.pubkey, bob_chan.short_channel_id)
        await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
        self.assertEqual(1, sum(h.num_inflight_htlcs(True) + h.num_inflight_htlcs(False) for h in hints._liquidity_hints.values()))

    async def test_direct_payment_does_not_need_path_finder(self):
        # e.g. in trampoline mode there is no path finder
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['single_chan'])
        alice_w, bob_w = graph.workers['alice'], graph.workers['bob']
        bob_w.features |= LnFeatures.BASIC_MPP_OPT
        amount_to_pay = 100_000_000
        lnaddr, _pay_req = lnhelpers.prepare_invoice(bob_w, amount_msat=amount_to_pay)
        chan = graph.channels[('alice', 'bob')][0]
        split_config = SplitConfig({(chan.channel_id, chan.node_id): [amount_to_pay // 2, amount_to_pay // 2]})
        alice_w.suggest_payment_splits = lambda **kwargs: [SplitConfigRating(config=split_config, rating=0)]
        path_finder, alice_w.network.path_finder = alice_w.network.path_finder, None
        try:
            routes = await alice_w.create_routes_from_invoice(amount_to_pay, decoded_invoice=lnaddr)
        finally:
            alice_w.network.path_finder = path_finder
        self.assertEqual(2, len(routes))

    async def test_unchanged_channel_update_from_failed_htlc(self):
        # a TEMPORARY_CHANNEL_FAILURE carrying a channel update identical to what we
        # already have (UpdateStatus.UNCHANGED) is a liquidity issue: the recorded
        # liquidity hint is sufficient and the channel must not get blacklisted, so
        # that smaller (mpp) retry amounts can still use it. for other failure codes
        # an unchanged update still results in blacklisting.
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w = graph.workers['alice']
        path_finder = alice_w.network.path_finder
        amount_msat = 100_000_000
        now = int(time.time())

        def add_chan_to_alice_channel_db(chan: Channel) -> bytes:
            # inject with a backdated policy, so that presenting the current signed
            # update in an onion error below yields UpdateStatus.UNCHANGED
            chan_ann = decode_msg(chan.construct_channel_announcement_without_sigs()[0])[1]
            alice_w.channel_db.add_channel_announcements(chan_ann, trusted=True)
            chan_upd_raw = chan.get_outgoing_gossip_channel_update()
            chan_upd = decode_msg(chan_upd_raw)[1]
            chan_upd['timestamp'] -= 3600
            self.assertEqual(UpdateStatus.GOOD, alice_w.channel_db.add_channel_update(chan_upd, verify=False))
            return chan_upd_raw

        def two_hop_route(middle: str) -> Sequence[RouteEdge]:
            return [
                RouteEdge(
                    start_node=graph.workers[a].node_keypair.pubkey,
                    end_node=graph.workers[b].node_keypair.pubkey,
                    short_channel_id=graph.channels[(a, b)][0].short_channel_id,
                    fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=10, node_features=0,
                ) for a, b in [('alice', middle), (middle, 'dave')]
            ]

        # bob fails an htlc with a liquidity error: no blacklisting, only a liquidity hint
        chan_bd = graph.channels[('bob', 'dave')][0]
        chan_upd_raw = add_chan_to_alice_channel_db(chan_bd)
        failure_data = len(chan_upd_raw).to_bytes(2, 'big') + chan_upd_raw
        alice_w.handle_error_code_from_failed_htlc(
            route=two_hop_route('bob'), sender_idx=0, amount_msat=amount_msat,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=failure_data))
        self.assertFalse(path_finder._is_edge_blacklisted(chan_bd.short_channel_id, now=now))
        hint_bd = path_finder.liquidity_hints.get_hint(chan_bd.short_channel_id)
        pubkey_b = graph.workers['bob'].node_keypair.pubkey
        pubkey_d = graph.workers['dave'].node_keypair.pubkey
        self.assertEqual(amount_msat, hint_bd.cannot_send(pubkey_b < pubkey_d))

        # carol fails an htlc with a non-liquidity error: the channel gets blacklisted
        chan_cd = graph.channels[('carol', 'dave')][0]
        chan_upd_raw = add_chan_to_alice_channel_db(chan_cd)
        failure_data = amount_msat.to_bytes(8, 'big') + len(chan_upd_raw).to_bytes(2, 'big') + chan_upd_raw
        alice_w.handle_error_code_from_failed_htlc(
            route=two_hop_route('carol'), sender_idx=0, amount_msat=amount_msat,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.FEE_INSUFFICIENT, data=failure_data))
        self.assertTrue(path_finder._is_edge_blacklisted(chan_cd.short_channel_id, now=now))

    async def test_known_channel_update_from_failed_htlc(self):
        # a TEMPORARY_CHANNEL_FAILURE usually carries the very same channel_update we
        # already have in the db, so add_channel_update returns UpdateStatus.DEPRECATED
        # (not UNCHANGED, as the timestamp is not newer). this is still just a liquidity
        # issue: the channel must not get blacklisted, only a liquidity hint is recorded.
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w = graph.workers['alice']
        path_finder = alice_w.network.path_finder
        amount_msat = 100_000_000
        chan_bd = graph.channels[('bob', 'dave')][0]
        chan_ann = decode_msg(chan_bd.construct_channel_announcement_without_sigs()[0])[1]
        alice_w.channel_db.add_channel_announcements(chan_ann, trusted=True)
        chan_upd_raw = chan_bd.get_outgoing_gossip_channel_update()
        self.assertEqual(UpdateStatus.GOOD, alice_w.channel_db.add_channel_update(decode_msg(chan_upd_raw)[1], verify=False))
        self.assertEqual(UpdateStatus.DEPRECATED, alice_w.channel_db.add_channel_update(decode_msg(chan_upd_raw)[1], verify=False))
        # the route used the parameters of that update, as it normally does
        policy_bd = decode_msg(chan_upd_raw)[1]
        route = [
            RouteEdge(
                start_node=graph.workers[a].node_keypair.pubkey,
                end_node=graph.workers[b].node_keypair.pubkey,
                short_channel_id=graph.channels[(a, b)][0].short_channel_id,
                fee_base_msat=policy['fee_base_msat'],
                fee_proportional_millionths=policy['fee_proportional_millionths'],
                cltv_delta=policy['cltv_expiry_delta'], node_features=0,
            ) for (a, b), policy in [
                (('alice', 'bob'), {'fee_base_msat': 0, 'fee_proportional_millionths': 0, 'cltv_expiry_delta': 10}),
                (('bob', 'dave'), policy_bd)]
        ]
        failure_data = len(chan_upd_raw).to_bytes(2, 'big') + chan_upd_raw
        alice_w.handle_error_code_from_failed_htlc(
            route=route, sender_idx=0, amount_msat=amount_msat,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=failure_data))
        self.assertFalse(path_finder._is_edge_blacklisted(chan_bd.short_channel_id, now=int(time.time())))
        hint_bd = path_finder.liquidity_hints.get_hint(chan_bd.short_channel_id)
        pubkey_b = graph.workers['bob'].node_keypair.pubkey
        pubkey_d = graph.workers['dave'].node_keypair.pubkey
        self.assertEqual(amount_msat, hint_bd.cannot_send(pubkey_b < pubkey_d))

        # a non-liquidity failure with an update we already know still gets blacklisted
        chan_cd = graph.channels[('carol', 'dave')][0]
        chan_ann = decode_msg(chan_cd.construct_channel_announcement_without_sigs()[0])[1]
        alice_w.channel_db.add_channel_announcements(chan_ann, trusted=True)
        chan_upd_raw = chan_cd.get_outgoing_gossip_channel_update()
        self.assertEqual(UpdateStatus.GOOD, alice_w.channel_db.add_channel_update(decode_msg(chan_upd_raw)[1], verify=False))
        policy_cd = decode_msg(chan_upd_raw)[1]
        route_c = [
            RouteEdge(
                start_node=graph.workers[a].node_keypair.pubkey,
                end_node=graph.workers[b].node_keypair.pubkey,
                short_channel_id=graph.channels[(a, b)][0].short_channel_id,
                # the route already used the parameters of the update, so the node refused for no reason
                fee_base_msat=policy_cd['fee_base_msat'],
                fee_proportional_millionths=policy_cd['fee_proportional_millionths'],
                cltv_delta=policy_cd['cltv_expiry_delta'],
                node_features=0,
            ) for a, b in [('alice', 'carol'), ('carol', 'dave')]
        ]
        failure_data = amount_msat.to_bytes(8, 'big') + len(chan_upd_raw).to_bytes(2, 'big') + chan_upd_raw
        alice_w.handle_error_code_from_failed_htlc(
            route=route_c, sender_idx=0, amount_msat=amount_msat,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.FEE_INSUFFICIENT, data=failure_data))
        self.assertTrue(path_finder._is_edge_blacklisted(chan_cd.short_channel_id, now=int(time.time())))

    async def test_mpp_parts_failing_with_the_same_channel_update_do_not_blacklist(self):
        # All parts of a payment use the same stale policy, so they fail with the same update.
        # The first part makes us learn it. For the next one the update is not new anymore,
        # but the channel is fine: the retry will use the policy we just learned.
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w = graph.workers['alice']
        path_finder = alice_w.network.path_finder
        amount_msat = 100_000_000
        chan_bd = graph.channels[('bob', 'dave')][0]
        chan_ann = decode_msg(chan_bd.construct_channel_announcement_without_sigs()[0])[1]
        alice_w.channel_db.add_channel_announcements(chan_ann, trusted=True)
        chan_upd_raw = chan_bd.get_outgoing_gossip_channel_update()
        policy = decode_msg(chan_upd_raw)[1]
        route = [
            RouteEdge(
                start_node=graph.workers[a].node_keypair.pubkey,
                end_node=graph.workers[b].node_keypair.pubkey,
                short_channel_id=graph.channels[(a, b)][0].short_channel_id,
                fee_base_msat=policy['fee_base_msat'] + 1,  # outdated
                fee_proportional_millionths=policy['fee_proportional_millionths'],
                cltv_delta=policy['cltv_expiry_delta'],
                node_features=0,
            ) for a, b in [('alice', 'bob'), ('bob', 'dave')]
        ]
        failure_data = amount_msat.to_bytes(8, 'big') + len(chan_upd_raw).to_bytes(2, 'big') + chan_upd_raw
        for _ in range(2):  # one call per failed part
            alice_w.handle_error_code_from_failed_htlc(
                route=route, sender_idx=0, amount_msat=amount_msat,
                failure_msg=OnionRoutingFailure(code=OnionFailureCode.FEE_INSUFFICIENT, data=failure_data))
        self.assertFalse(path_finder._is_edge_blacklisted(chan_bd.short_channel_id, now=int(time.time())))

    async def test_route_is_logged_with_the_source_of_each_policy(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w = graph.workers['alice']
        chan_bd = graph.channels[('bob', 'dave')][0]
        chan_ann = decode_msg(chan_bd.construct_channel_announcement_without_sigs()[0])[1]
        alice_w.channel_db.add_channel_announcements(chan_ann, trusted=True)
        chan_upd = decode_msg(chan_bd.get_outgoing_gossip_channel_update())[1]
        chan_upd['timestamp'] = int(time.time()) - 3 * 3600
        self.assertEqual(UpdateStatus.GOOD, alice_w.channel_db.add_channel_update(chan_upd, verify=False))
        hint_scid = ShortChannelID.from_components(0, 1, 2)
        pubkey = {name: graph.workers[name].node_keypair.pubkey for name in ('alice', 'bob', 'dave')}
        payee = bytes.fromhex('03' + '33' * 32)
        route = [
            RouteEdge(start_node=pubkey['alice'], end_node=pubkey['bob'], short_channel_id=graph.channels[('alice', 'bob')][0].short_channel_id,
                      fee_base_msat=7, fee_proportional_millionths=7, cltv_delta=10, node_features=0),
            RouteEdge(start_node=pubkey['bob'], end_node=pubkey['dave'], short_channel_id=chan_bd.short_channel_id,
                      fee_base_msat=chan_upd['fee_base_msat'], fee_proportional_millionths=chan_upd['fee_proportional_millionths'],
                      cltv_delta=chan_upd['cltv_expiry_delta'], node_features=0),
            RouteEdge(start_node=pubkey['dave'], end_node=payee, short_channel_id=hint_scid,
                      fee_base_msat=0, fee_proportional_millionths=1000, cltv_delta=40, node_features=0),
        ]
        text = alice_w._route_to_str_for_log(route)
        self.assertIn(f"{pubkey['alice'].hex()[:10]} -[{route[0].short_channel_id} 7+7ppm cltv 10, own channel]->", text)
        bd = route[1]
        self.assertIn(f"{pubkey['bob'].hex()[:10]} -[{chan_bd.short_channel_id} {bd.fee_base_msat}+{bd.fee_proportional_millionths}ppm "
                      f"cltv {bd.cltv_delta}, update 3h old]->", text)
        self.assertIn(f"{pubkey['dave'].hex()[:10]} -[{hint_scid} 0+1000ppm cltv 40, route hint]->", text)
        self.assertTrue(text.endswith(payee.hex()[:10]))
        # fees of the route, not counting our own channel: 1000 msat + 1800 ppm of the forwarded amount, 1000 ppm of 10_000_000
        from electrum.lnworker import _route_fee_msat
        route[1].fee_base_msat, route[1].fee_proportional_millionths = 1000, 1800
        self.assertEqual(10_000 + 1000 + (10_010_000 * 1800 // 1_000_000), _route_fee_msat(route, 10_000_000))
        # this route uses other parameters than the update in our db, e.g. it was created before we learned it
        self.assertIn(f"{chan_bd.short_channel_id} 1000+1800ppm cltv {bd.cltv_delta}, route used an older update, db has one 3h old]->",
                      alice_w._route_to_str_for_log(route))

    async def test_gossip_status_for_log_does_not_touch_the_db_while_it_loads(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w = graph.workers['alice']
        self.assertIn('newest_policy_age=', alice_w._gossip_status_for_log())
        alice_w.channel_db.data_loaded.clear()
        try:
            with mock.patch.object(alice_w.channel_db, 'get_latest_policy_timestamp', side_effect=RuntimeError('dict changed size')):
                self.assertIn('newest_policy_age=loading', alice_w._gossip_status_for_log())
        finally:
            alice_w.channel_db.data_loaded.set()

    async def test_failed_htlc_logs_the_failing_edge_and_the_route(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w = graph.workers['alice']
        route = [
            RouteEdge(
                start_node=graph.workers[a].node_keypair.pubkey,
                end_node=graph.workers[b].node_keypair.pubkey,
                short_channel_id=graph.channels[(a, b)][0].short_channel_id,
                fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=10, node_features=0,
            ) for a, b in [('alice', 'bob'), ('bob', 'dave')]
        ]
        htlc_log = HtlcLog(
            success=False, amount_msat=100_000_000, route=route, sender_idx=0,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=(0).to_bytes(2, 'big')))
        paysession = mock.Mock(uses_trampoline=False)
        with self.assertLogs('electrum', level='INFO') as logs:
            await alice_w._process_htlc_log(paysession=paysession, htlc_log=htlc_log, is_forwarding_trampoline=False)
        line = [line for line in logs.output if 'htlc failed at edge' in line]
        self.assertEqual(1, len(line))
        self.assertIn(f"htlc failed at edge 2 of 2 (channel {route[1].short_channel_id})", line[0])
        # the policies used, without their source: our db might have changed since the route was created
        self.assertIn(f"-[{route[1].short_channel_id} 0+0ppm cltv 10]->", line[0])

    async def test_htlc_failing_at_the_destination_is_logged_as_such(self):
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w = graph.workers['alice']
        route = [RouteEdge(
            start_node=alice_w.node_keypair.pubkey, end_node=graph.workers['bob'].node_keypair.pubkey,
            short_channel_id=graph.channels[('alice', 'bob')][0].short_channel_id,
            fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=10, node_features=0)]
        htlc_log = HtlcLog(
            success=False, amount_msat=100_000_000, route=route, sender_idx=0,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS, data=b''))
        with self.assertLogs('electrum', level='INFO') as logs:
            with self.assertRaises(PaymentFailure):
                await alice_w._process_htlc_log(paysession=mock.Mock(), htlc_log=htlc_log, is_forwarding_trampoline=False)
        self.assertTrue(any('htlc failed at the destination. route:' in line for line in logs.output), logs.output)

    async def test_missing_channel_update_from_failed_htlc(self):
        # the channel_update in UPDATE-type failure messages is optional, nodes
        # omitting it set the channel_update len field to zero:
        # https://github.com/lightning/bolts/blob/93b7ee031b50acd59967a105f1326176a37628f9/04-onion-routing.md?plain=1#L1384-L1389
        # a TEMPORARY_CHANNEL_FAILURE without channel update is a liquidity issue:
        # we record a liquidity hint and must not blacklist the channel
        graph = lnhelpers.prepare_chans_and_peers_in_graph(self, lnhelpers._GRAPH_DEFINITIONS['square_graph'])
        alice_w = graph.workers['alice']
        path_finder = alice_w.network.path_finder
        amount_msat = 100_000_000
        route = [
            RouteEdge(
                start_node=graph.workers[a].node_keypair.pubkey,
                end_node=graph.workers[b].node_keypair.pubkey,
                short_channel_id=graph.channels[(a, b)][0].short_channel_id,
                fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=10, node_features=0,
            ) for a, b in [('alice', 'bob'), ('bob', 'dave')]
        ]
        failure_data = (0).to_bytes(2, 'big')  # channel_update len field set to zero
        alice_w.handle_error_code_from_failed_htlc(
            route=route, sender_idx=0, amount_msat=amount_msat,
            failure_msg=OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=failure_data))
        chan_bd = graph.channels[('bob', 'dave')][0]
        self.assertFalse(path_finder._is_edge_blacklisted(chan_bd.short_channel_id, now=int(time.time())))
        hint_bd = path_finder.liquidity_hints.get_hint(chan_bd.short_channel_id)
        pubkey_b = graph.workers['bob'].node_keypair.pubkey
        pubkey_d = graph.workers['dave'].node_keypair.pubkey
        self.assertEqual(amount_msat, hint_bd.cannot_send(pubkey_b < pubkey_d))

    async def test_request_bolt12_invoice(self):
        # Platurum (BR-614): the request goes through a channel peer that relays onion messages, the reply path back
        # through it; the issuer's invoice is returned (report §2: the rewritten expectation)
        wallet = self.lnwallet_anchors
        net, mgr, relay = _bolt12_net(wallet)
        issuer_priv = b'\x61' * 32
        offer_issuer_id = net.add_node(0x61)
        offer = BOLT12Offer(
            offer_chains=[constants.net.rev_genesis_bytes()],
            offer_description="test",
            offer_issuer_id=offer_issuer_id,
        )
        net.answer = lambda node_id, payload: _invoice_for(issuer_priv, payload)
        invoice, invoice_tlv = await wallet.request_bolt12_invoice(bolt12_offer=offer, amount_msat=21_000)
        self.assertEqual(21_000, invoice.invoice_amount)
        self.assertEqual(offer_issuer_id, invoice.invoice_node_id)
        self.assertEqual([relay.pubkey], net.handed)
        self.assertEqual([relay.pubkey], _reply_path_first_nodes(net))
        self.assertEqual({}, wallet._pending_bolt12_invoice_requests)
        self.assertEqual({}, mgr._reply_handlers)

    def test_create_bolt12_invoice_request_with_offer(self):
        wallet = self.lnwallet_anchors

        amount_msat = 10_000
        offer_issuer_id = ECPrivkey.generate_random_key().get_public_key_bytes()
        offer = BOLT12Offer(
            offer_chains=[constants.net.rev_genesis_bytes()],
            offer_amount=amount_msat,
            offer_description="test offer",
            offer_issuer_id=offer_issuer_id,
        )

        # raises if amount is much higher than offer_amount
        with self.assertRaises(ValueError):
            _ = wallet.create_bolt12_invoice_request(offer=offer, amount_msat=40000)

        unsigned_invreq, signing_key = wallet.create_bolt12_invoice_request(
            offer=offer,
            amount_msat=amount_msat,
            payer_note="pls send invoice",
        )

        self.assertIsInstance(unsigned_invreq, BOLT12InvoiceRequest)
        self.assertIsInstance(signing_key, ECPrivkey)

        # offer fields propagated into the invreq
        self.assertEqual(unsigned_invreq.offer_issuer_id, offer_issuer_id)
        self.assertEqual(unsigned_invreq.offer_amount, 10_000)
        self.assertEqual(unsigned_invreq.offer_description, "test offer")
        self.assertEqual(unsigned_invreq.offer_chains, [constants.net.rev_genesis_bytes()])

        # invreq fields set from our parameters
        self.assertEqual(unsigned_invreq.invreq_amount, amount_msat)
        self.assertEqual(unsigned_invreq.invreq_payer_note, "pls send invoice")
        self.assertEqual(unsigned_invreq.invreq_payer_id, signing_key.get_public_key_bytes())
        self.assertEqual(unsigned_invreq.invreq_chain, constants.net.rev_genesis_bytes())
        # invreq_metadata is the 16-byte entropy concatenated with sha256(signed_invreq_tlv)
        self.assertEqual(len(unsigned_invreq.invreq_metadata), 16 + 32)

        # standalone-only fields are absent
        self.assertIsNone(unsigned_invreq.invreq_paths)

        # derived signing key is not the node key
        self.assertNotEqual(signing_key.get_secret_bytes(), wallet.node_keypair.privkey)

        # test the stateless authenticity scheme
        entropy, invreq_sig_digest = unsigned_invreq.invreq_metadata[:16], unsigned_invreq.invreq_metadata[-32:]
        derived_privkey = hmac_oneshot(
            key=wallet.bolt12_secret_key,
            msg=b'invreq_key' + entropy,
            digest='sha-256',
        )
        self.assertEqual(derived_privkey, signing_key.get_secret_bytes())

        signable_invreq = dataclasses.replace(unsigned_invreq, invreq_metadata=entropy)
        resigned = signable_invreq.encode(signing_key=signing_key.get_secret_bytes(), as_bech32=False)
        self.assertEqual(sha256(resigned), invreq_sig_digest)


def _bolt12_net(wallet, *, relay_seed: int = 0x52):
    """Platurum (BR-614): the wallet's onion message net (tests/test_onion_message.py OnionNet) with one channel peer
    that relays onion messages; the manager's windows shortened"""
    mgr = wallet.onion_message_manager
    mgr.RELAY_WAIT = 5 * OM_TIME_STEP
    mgr.REQUEST_DEADLINE = 50 * OM_TIME_STEP
    mgr.SEND_GAP = OM_TIME_STEP
    net = OnionNet(wallet, lambda payload: mgr.on_onion_message(payload, reply_only=True))
    relay = net.add_peer(relay_seed)

    class _Open:
        def is_open(self):
            return True

        def is_closed(self):
            return False
    wallet.channels_for_peer = lambda node_id: {b'c': _Open()} if node_id == relay.pubkey else {}
    return net, mgr, relay


def _reply_path_first_nodes(net) -> list:
    return [BlindedPath.from_dict(dict(payload['reply_path']['path'])).first_node_id
            for _node, _rd, payload in net.received]


def _invoice_for(issuer_priv: bytes, payload, *, amount=None, invreq_changes=None, drop_unknown=False,
                 created_at=None, relative_expiry=None, features=None, invreq_bytes=None) -> dict:
    """the issuer's answer to an invoice_request, made here as a BOLT12 recipient makes it: the invoice repeats every
    field of the invoice request (unless the cell changes or drops one), adds its own, and is signed by the issuer"""
    invreq = BOLT12InvoiceRequest.decode(invreq_bytes or payload['invoice_request']['invoice_request'])
    repeated = {f.name: getattr(invreq, f.name) for f in dataclasses.fields(BOLT12InvoiceRequest)
                if not f.name.startswith('_')}
    repeated.update(invreq_changes or {})
    issuer = ecc.ECPrivkey(issuer_priv).get_public_key_bytes()
    path = create_blinded_path(os.urandom(32), [issuer], {'path_id': {'data': b'pay me'}})
    payinfo = BlindedPayInfo(fee_base_msat=0, fee_proportional_millionths=0, cltv_expiry_delta=144,
                             htlc_minimum_msat=1, htlc_maximum_msat=10 ** 9, features=LnFeatures(0))
    invoice = BOLT12Invoice(
        **repeated,
        _unknown_records={} if drop_unknown else dict(invreq._unknown_records),
        invoice_paths=(path,),
        invoice_blindedpay=(payinfo,),
        invoice_created_at=created_at if created_at is not None else int(time.time()),
        invoice_relative_expiry=relative_expiry if relative_expiry is not None else 7200,
        invoice_payment_hash=os.urandom(32),
        invoice_amount=amount if amount is not None else repeated['invreq_amount'],
        invoice_node_id=issuer,
        invoice_features=features,
    )
    return {'invoice': {'invoice': invoice.encode(signing_key=issuer_priv)}}


def _tlv_records(stream: bytes) -> dict:
    """{type: value} of a TLV stream, read here byte by byte (BigSize type, BigSize length, value)"""
    records = {}
    with io.BytesIO(stream) as fd:
        while (tlv_type := read_bigsize_int(fd)) is not None:
            records[tlv_type] = fd.read(read_bigsize_int(fd))
    return records


class TestBolt12InvoiceRequest(ElectrumTestCase):
    """Platurum (BR-614): requesting a BOLT12 invoice: the obligations of part 1 (an expired offer, a fiat offer, the
    unknown fields copied), the checks of the answer, the first good invoice wins. The recipient is the cell's
    (_invoice_for); expected values are literals of the cell or the offers vectors."""

    ISSUER_PRIV = b'\x61' * 32

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.wallet = self.create_mock_lnwallet(name='payer')
        self.net, self.mgr, self.relay = _bolt12_net(self.wallet)
        self.issuer = self.net.add_node(0x61)
        self.net.answer = lambda node_id, payload: _invoice_for(self.ISSUER_PRIV, payload)

    def offer(self, **fields) -> BOLT12Offer:
        return BOLT12Offer(**({'offer_description': 'coffee', 'offer_issuer_id': self.issuer} | fields))

    async def request_fails(self, offer, amount_msat=21_000) -> Bolt12RequestError:
        with self.assertRaises(Bolt12RequestError) as c:
            await self.wallet.request_bolt12_invoice(offer, amount_msat=amount_msat)
        return c.exception

    async def test_expired_offer_no_message(self):
        """F1: an offer past its absolute expiry: refused before any onion message"""
        e = await self.request_fails(self.offer(offer_absolute_expiry=int(time.time()) - 1))
        self.assertEqual(RequestFailure.OFFER_NOT_REQUESTABLE, e.kind)
        self.assertEqual('the offer has expired', e.detail)
        self.assertEqual([], self.net.handed)

    async def test_fiat_offer_no_message(self):
        """F2: an offer priced in USD: a clear error, no onion message"""
        e = await self.request_fails(self.offer(offer_currency='USD', offer_amount=100))
        self.assertEqual(RequestFailure.OFFER_NOT_REQUESTABLE, e.kind)
        self.assertEqual('the offer is priced in USD', e.detail)
        self.assertEqual([], self.net.handed)

    def test_unknown_offer_fields_copied_into_invoice_request(self):
        """F3a (N10): the offers vectors 18 and 19 (an unknown odd field, type 33 and type 1000000033, 'helloworld'):
        the invoice_request carries the same type and bytes, and its signature (covering them) verifies"""
        with open(os.path.join(os.path.dirname(__file__), 'bolt12_offers_test.json')) as f:
            vectors = {v['description']: v for v in json.load(f)}
        for description, tlv_type in (('unknown odd field', 33), ('unknown odd experimental field', 1_000_000_033)):
            with self.subTest(description):
                offer = BOLT12Offer.decode(vectors[description]['bolt12'])
                invreq, key = self.wallet.create_bolt12_invoice_request(offer, amount_msat=21_000)
                signed = invreq.encode(signing_key=key.get_secret_bytes(), as_bech32=False)
                self.assertEqual(b'helloworld', _tlv_records(signed)[tlv_type])
                self.assertEqual({tlv_type: b'helloworld'}, BOLT12InvoiceRequest.decode(signed)._unknown_records)

    async def test_invoice_repeating_unknown_fields_accepted(self):
        """F3b (N10): through bytes: the recipient repeats the unknown field in its invoice; the invoice passes our
        check, which re-signs the repeated invoice_request with that field (types 33 and 1000000033)"""
        for tlv_type in (33, 1_000_000_033):
            with self.subTest(tlv_type):
                offer = self.offer(_unknown_records={tlv_type: b'helloworld'})
                invoice, invoice_tlv = await self.wallet.request_bolt12_invoice(offer, amount_msat=21_000)
                self.assertEqual(b'helloworld', _tlv_records(invoice_tlv)[tlv_type])
                self.assertEqual({tlv_type: b'helloworld'}, invoice._unknown_records)

    async def test_invoice_dropping_unknown_field_rejected(self):
        """F3c: the recipient drops the unknown field: the invoice does not repeat our invoice_request"""
        self.net.answer = lambda node_id, payload: _invoice_for(self.ISSUER_PRIV, payload, drop_unknown=True)
        e = await self.request_fails(self.offer(_unknown_records={33: b'helloworld'}))
        self.assertEqual(RequestFailure.INVOICE_INVALID, e.kind)
        self.assertEqual('the invoice does not repeat our invoice request', e.detail)

    async def test_unknown_odd_invoice_field_accepted(self):
        """F3d (review 1 B-F1): the invoice carries an unknown odd field of the invoice's own ranges (181; the
        experimental 3000000001), not of the invoice_request's: our check re-signs the invoice_request without it, the
        invoice is accepted and keeps the field (BOLT12: only the invoice_request's ranges must repeat it)"""
        for extra in ({181: b'future'}, {3_000_000_001: b'future'}):
            with self.subTest(sorted(extra)):
                def answer(node_id, payload, extra=extra):
                    inv = BOLT12Invoice.decode(_invoice_for(self.ISSUER_PRIV, payload)['invoice']['invoice'])
                    inv = dataclasses.replace(inv, _unknown_records={**inv._unknown_records, **extra})
                    return {'invoice': {'invoice': inv.encode(signing_key=self.ISSUER_PRIV)}}
                self.net.answer = answer
                try:
                    invoice, _ = await self.wallet.request_bolt12_invoice(self.offer(), amount_msat=21_000)
                except Bolt12RequestError as e:
                    self.fail(f'the invoice was refused: {e}')
                self.assertEqual(extra, {t: v for t, v in invoice._unknown_records.items() if t in extra})

    async def test_invoice_for_another_request_rejected(self):
        """C1: on this request's reply path, an invoice for another invoice_request of ours: rejected"""
        other, other_key = self.wallet.create_bolt12_invoice_request(self.offer(), amount_msat=21_000)
        other_bytes = other.encode(signing_key=other_key.get_secret_bytes(), as_bech32=False)
        self.net.answer = lambda node_id, payload: _invoice_for(self.ISSUER_PRIV, payload, invreq_bytes=other_bytes)
        e = await self.request_fails(self.offer())
        self.assertEqual(RequestFailure.INVOICE_INVALID, e.kind)
        self.assertEqual('the invoice does not answer this invoice request', e.detail)

    async def test_check_that_raises_is_invoice_invalid(self):
        """C1b (review 1 A-F8): a check of the invoice that raises (here the invoice_request taken out of it) makes the
        answer a failed check with its reason, INVOICE_INVALID, not a silence (NO_ANSWER)"""
        with patch('electrum.lnworker.extract_shared_fields', side_effect=ValueError('cannot extract')):
            e = await self.request_fails(self.offer())
        self.assertEqual(RequestFailure.INVOICE_INVALID, e.kind)
        self.assertEqual("the invoice could not be checked: ValueError('cannot extract')", e.detail)

    async def test_expired_invoice_rejected(self):
        """C2: an invoice created 10 000 s ago valid for 60 s: rejected"""
        self.net.answer = lambda node_id, payload: _invoice_for(
            self.ISSUER_PRIV, payload, created_at=int(time.time()) - 10_000, relative_expiry=60)
        e = await self.request_fails(self.offer())
        self.assertEqual(RequestFailure.INVOICE_INVALID, e.kind)
        self.assertEqual('the invoice has expired', e.detail)

    async def test_invoice_requiring_unknown_feature_rejected(self):
        """C3: the invoice requires basic_mpp, which this wallet does not support: rejected"""
        self.assertFalse(self.wallet.features.supports(LnFeatures.BASIC_MPP_OPT))
        self.net.answer = lambda node_id, payload: _invoice_for(
            self.ISSUER_PRIV, payload, features=LnFeatures.BASIC_MPP_REQ)
        e = await self.request_fails(self.offer())
        self.assertEqual(RequestFailure.INVOICE_INVALID, e.kind)
        self.assertTrue(e.detail.startswith('incompatible features'), e.detail)

    async def test_invoice_error_ends_request(self):
        """C4: the recipient answers with invoice_error 'out of stock': the request ends with that message"""
        with io.BytesIO() as fd:
            OnionWireSerializer.write_tlv_stream(fd=fd, tlv_stream_name='invoice_error', error={'msg': 'out of stock'})
            error_tlv = fd.getvalue()
        self.net.answer = lambda node_id, payload: {'invoice_error': {'invoice_error': error_tlv}}
        e = await self.request_fails(self.offer())
        self.assertEqual(RequestFailure.RECIPIENT_ERROR, e.kind)
        self.assertEqual('out of stock', e.detail)

    async def test_raised_amount_rejected(self):
        """C5 (E5): an offer without an amount, our request for 21 000 msat; the invoice, signed by the issuer, raises
        invreq_amount and invoice_amount to 210 000: rejected. Control: the same recipient with our amount: accepted"""
        offer = self.offer()
        self.net.answer = lambda node_id, payload: _invoice_for(
            self.ISSUER_PRIV, payload, amount=210_000, invreq_changes={'invreq_amount': 210_000})
        e = await self.request_fails(offer)
        self.assertEqual(RequestFailure.INVOICE_INVALID, e.kind)
        self.assertEqual('the invoice does not repeat our invoice request', e.detail)
        self.net.answer = lambda node_id, payload: _invoice_for(self.ISSUER_PRIV, payload)
        invoice, _tlv = await self.wallet.request_bolt12_invoice(offer, amount_msat=21_000)
        self.assertEqual(21_000, invoice.invoice_amount)

    async def test_first_good_invoice_wins(self):
        """G5: answers on one reply path: a bad one, then a good one, then another good one: the first good one is
        returned"""
        sent = []

        def answer(node_id, payload):
            other, other_key = self.wallet.create_bolt12_invoice_request(self.offer(), amount_msat=21_000)
            bad = _invoice_for(self.ISSUER_PRIV, payload,
                               invreq_bytes=other.encode(signing_key=other_key.get_secret_bytes(), as_bech32=False))
            good1 = _invoice_for(self.ISSUER_PRIV, payload)
            good2 = _invoice_for(self.ISSUER_PRIV, payload)
            for reply in (bad, good1, good2):
                sent.append(reply['invoice']['invoice'])
                self.net.send_on_reply_path(payload['reply_path']['path'], reply)
            return None
        self.net.answer = answer
        _invoice, invoice_tlv = await self.wallet.request_bolt12_invoice(self.offer(), amount_msat=21_000)
        self.assertEqual(sent[1], invoice_tlv)

    async def test_malformed_invoice_then_good(self):
        """G8: an answer that is not an invoice at all, then a good one: no exception reaches the relay's peer, the
        good one is returned"""
        def answer(node_id, payload):
            self.net.send_on_reply_path(payload['reply_path']['path'], {'invoice': {'invoice': b'not an invoice'}})
            return _invoice_for(self.ISSUER_PRIV, payload)
        self.net.answer = answer
        invoice, _tlv = await self.wallet.request_bolt12_invoice(self.offer(), amount_msat=21_000)
        self.assertEqual(21_000, invoice.invoice_amount)

    async def test_peers_needed_while_requesting(self):
        """E7a (R1): while the request waits for its invoice, the away-peers pause is told why the peers are needed;
        after it, nothing"""
        seen = []

        def answer(node_id, payload):
            seen.append(self.wallet.why_peers_are_needed())
            return _invoice_for(self.ISSUER_PRIV, payload)
        self.net.answer = answer
        self.assertIsNone(self.wallet.why_peers_are_needed())
        await self.wallet.request_bolt12_invoice(self.offer(), amount_msat=21_000)
        self.assertEqual(['an invoice is being requested'], seen)
        self.assertIsNone(self.wallet.why_peers_are_needed())


# Platurum (BR-614): the lightning key of the stand's wallet (contrib/platurum/regtest-bolt12/wx.py): a synthetic constant,
# sha256(b'platurum regtest bolt12 stand'), not a seed phrase
STAND_LN_ROOTSEED = bytes.fromhex('bfd92c242d702291d25c20e37479ea0a454b9094930692f13a6c71fb430d023f')


class TestBolt12ClnInvoice(ElectrumTestCase):
    """Platurum (BR-614, N16): an invoice a real CLN node sent the stand's wallet (regtest-bolt12 request, M1), recorded
    with CLN's own decode of it (tests/bolt12_cln_invoice_test.json): the wallet's answer handler, with the stand
    wallet's key and the clock at the recording, accepts it, and its fields equal CLN's decode."""
    REGTEST = True

    async def test_recorded_cln_invoice_accepted(self):
        from electrum.bip32 import BIP32Node
        from electrum.lnutil import generate_keypair, LnKeyFamily
        from electrum.lnworker import PendingBolt12InvoiceRequest
        from electrum.bolt12 import bolt12_bech32_to_bytes
        with open(os.path.join(os.path.dirname(__file__), 'bolt12_cln_invoice_test.json')) as f:
            fixture = json.load(f)
        wallet = self.create_mock_lnwallet(name='stand')
        xprv = BIP32Node.from_rootseed(STAND_LN_ROOTSEED, xtype='standard').to_xprv()
        wallet.bolt12_secret_key = generate_keypair(BIP32Node.from_xkey(xprv), LnKeyFamily.BOLT12_SECRET_KEY).privkey
        for record in fixture['invoices']:
            with self.subTest(record['name']):
                invoice_tlv = bolt12_bech32_to_bytes(record['invoice'], hrp='lni')
                expected = record['cln_decode']
                # the request this invoice answers, rebuilt from its metadata as the wallet derived it
                entropy = bytes.fromhex(expected['invreq_metadata'])[:16]
                key = ecc.ECPrivkey(hmac_oneshot(key=wallet.bolt12_secret_key, msg=b'invreq_key' + entropy,
                                                 digest='sha-256'))
                self.assertEqual(expected['invreq_payer_id'], key.get_public_key_bytes().hex())
                request = PendingBolt12InvoiceRequest(payer_id=key.get_public_key_bytes())
                path_id = key.get_secret_bytes()
                wallet._pending_bolt12_invoice_requests[path_id] = request
                try:
                    with mock.patch('time.time', return_value=record['received_at']):
                        wallet.on_bolt12_invoice({'path_id': {'data': path_id}}, {'invoice': {'invoice': invoice_tlv}})
                finally:
                    del wallet._pending_bolt12_invoice_requests[path_id]
                self.assertEqual([], request.failures)
                invoice, tlv = request.future.result()
                self.assertEqual(invoice_tlv, tlv)
                self.assertEqual(expected['invoice_amount_msat'], invoice.invoice_amount)
                self.assertEqual(expected['invoice_node_id'], invoice.invoice_node_id.hex())
                self.assertEqual(expected['invoice_payment_hash'], invoice.invoice_payment_hash.hex())
                self.assertEqual([p['first_node_id'] for p in expected['invoice_paths']],
                                 [p.first_node_id.hex() for p in invoice.invoice_paths])


class TestChannelBackup(ToyServerTestCase):
    """Alice and Bob are two LNWallets sharing a ToyServer and talking to each other over a real BOLT-08 transport."""
    FUNDING_SAT = 5_000_000

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.alice_instance = await self.create_instance("alice")
        self.bob_instance = await self.create_instance("bob")
        self.bob_instance.config.LIGHTNING_LISTEN = f"127.0.0.1:{find_free_port()}"
        self.bob = self.create_wallet("bob", instance=self.bob_instance)
        await self.wait_until(lambda: self.bob.lnworker.lnpeermgr.listen_server is not None)

    def create_wallet(self, name: str, **kwargs) -> Abstract_Wallet:
        # increase gap limit for lightning
        return super().create_wallet(name, gap_limit=10, gap_limit_for_change=10, **kwargs)

    def create_deterministic_wallet(self, instance: ToyInstance) -> Abstract_Wallet:
        return self.create_wallet(instance.name, instance=instance)

    def create_non_deterministic_xprv_wallet(self, instance: ToyInstance) -> Abstract_Wallet:
        xprv = keystore.from_seed(SEED, passphrase=instance.name).get_master_private_key(None)
        wallet = self.create_wallet(instance.name, text=xprv, instance=instance)
        wallet.init_lightning(password=None)
        self.assertFalse(wallet.lnworker.has_deterministic_node_id())
        return wallet

    def create_config(self, name: Optional[str] = None) -> SimpleConfig:
        config = super().create_config(name)
        config.LIGHTNING_USE_RECOVERABLE_CHANNELS = False  # onchain backup tests opt in explicitly
        return config

    async def open_channel(self, from_wallet: Abstract_Wallet, to_wallet: Abstract_Wallet) -> Channel:
        to_nodeid = to_wallet.lnworker.node_keypair.pubkey
        peer = await from_wallet.lnworker.lnpeermgr.add_peer(f"{to_nodeid.hex()}@{to_wallet.config.LIGHTNING_LISTEN}")
        chan, funding_tx = await from_wallet.lnworker.open_channel_with_peer(peer, self.FUNDING_SAT, password=None)
        await self.mine_blocks(chan.funding_txn_minimum_depth() + 1)
        await self.wait_until(lambda: chan.is_open())
        chan_bob = to_wallet.lnworker.get_channel_by_id(chan.channel_id)
        await self.wait_until(lambda: chan_bob.is_open())
        return chan

    async def fund_and_open_channel(self, alice: Abstract_Wallet, *, anchors: bool) -> Channel:
        """Fund alice from the faucet, and open a channel from her to bob."""
        if not anchors:  # both peers have to agree on the channel type
            self.alice_instance.config.TEST_LN_OPEN_SRK_CHANNELS = True
            self.bob_instance.config.TEST_LN_OPEN_SRK_CHANNELS = True
        await self.pay_to_address(alice.get_receiving_address(), 1 * COIN)
        await self.mine_blocks(1)
        chan = await self.open_channel(alice, self.bob)
        self.assertEqual(anchors, chan.has_anchors())
        return chan

    async def claim_to_remote_from_their_ctx(self, alice: Abstract_Wallet, chan: Channel) -> Transaction:
        """Wait for bob to force-close with his own ctx, and for alice to get hold of what is hers in it.
        chan is alice's channel from before she lost her wallet db, we only read from it here."""
        ctx = await self.wait_for_spender_of(TxOutpoint.from_str(chan.funding_outpoint.to_str()))
        chan_bob = self.bob.lnworker.get_channel_by_id(chan.channel_id)
        if chan.has_anchors():
            # anchor spend needs to be checked before ctx confirms, otherwise TxBatcher will drop it.
            anchor_address = make_commitment_output_to_anchor_address(chan.config[LOCAL].multisig_key.pubkey)
            anchor_idx = ctx.get_output_idxs_from_address(anchor_address).pop()
            await self.wait_for_spender_of(TxOutpoint.from_str(f"{ctx.txid()}:{anchor_idx}"))
        await self.mine_blocks(1)  # mine to_remote csv delay
        await self.wait_until(lambda: chan_bob.get_state() == ChannelState.CLOSED)
        self.assertEqual(ctx.txid(), chan_bob.get_closing_height()[0])
        to_remote_idx = max(range(len(ctx.outputs())), key=lambda i: ctx.outputs()[i].value)
        if not chan.has_anchors():  # to_remote is one of alice's wallet addresses, nothing to sweep
            self.assertTrue(alice.is_mine(ctx.outputs()[to_remote_idx].address))
            return ctx
        await self.wait_for_spender_of(TxOutpoint.from_str(f"{ctx.txid()}:{to_remote_idx}"))
        return ctx

    async def assert_balance_recovered(
        self,
        alice: Abstract_Wallet,
        cb: ChannelBackup, *,
        balance_before: int,  # onchain balance before closing chan
        chan_balance_sat: int,
    ) -> None:
        """Alice got (most of) her channel balance back on-chain, and the backup is settled."""
        await self.mine_blocks(1)
        confirmed_balance, unconfirmed_balance, _ = alice.get_balance()
        self.assertEqual(0, unconfirmed_balance)
        self.assertGreater(confirmed_balance, balance_before + chan_balance_sat * 0.9)
        self.assertTrue(cb.is_closed())

    async def _test_request_fclose_from_chan_backup(
        self, *,
        create_alice_cb: Callable[[ToyInstance], Abstract_Wallet],
        anchors: bool,
    ) -> None:
        """Alice exports a channel backup, then loses her wallet db. She restores her wallet, imports
        the backup, and asks bob to force-close, so that she can claim her to_remote output."""
        alice = create_alice_cb(self.alice_instance)
        chan = await self.fund_and_open_channel(alice, anchors=anchors)
        chan_id = chan.channel_id
        alice_balance_sat = chan.balance(LOCAL) // 1000
        self.assertGreater(alice_balance_sat, self.FUNDING_SAT * 0.9)
        backup = alice.lnworker.export_channel_backup(chan_id)
        self.assertIsInstance(backup, str)
        self.assertTrue(backup.startswith('channel_backup:'))

        # alice loses her wallet db, and restores the wallet from her seed
        await self.stop_wallet(alice)
        alice = create_alice_cb(self.alice_instance)
        await self.sync()
        self.assertEqual({}, dict(alice.lnworker.channels))
        self.assertEqual({}, dict(alice.lnworker.channel_backups))
        onchain_balance_before = sum(alice.get_balance())

        # alice imports the channel backup, and asks bob to force-close
        alice.lnworker.import_channel_backup(backup)
        cb = alice.lnworker.channel_backups[chan_id]
        self.assertEqual(anchors, cb.has_anchors())
        self.assertEqual(alice.lnworker.has_deterministic_node_id(), alice.lnworker.node_keypair.privkey == cb.cb.privkey)
        await self.wait_until(lambda: cb.get_state() == ChannelState.FUNDED)
        await alice.lnworker.request_force_close(chan_id)

        # bob force-closes with his own ctx, and alice claims her balance out of it
        await self.claim_to_remote_from_their_ctx(alice, chan)
        await self.assert_balance_recovered(alice, cb, balance_before=onchain_balance_before, chan_balance_sat=alice_balance_sat)

    async def test_request_fclose_from_anchor_chan_backup_deterministic_lightning(self):
        await self._test_request_fclose_from_chan_backup(create_alice_cb=self.create_deterministic_wallet, anchors=True)

    async def test_request_fclose_from_anchor_chan_backup_non_deterministic_lightning(self):
        await self._test_request_fclose_from_chan_backup(create_alice_cb=self.create_non_deterministic_xprv_wallet, anchors=True)

    async def test_request_fclose_from_srk_chan_backup_deterministic_lightning(self):
        await self._test_request_fclose_from_chan_backup(create_alice_cb=self.create_deterministic_wallet, anchors=False)

    async def test_request_fclose_from_srk_chan_backup_non_deterministic_lightning(self):
        await self._test_request_fclose_from_chan_backup(create_alice_cb=self.create_non_deterministic_xprv_wallet, anchors=False)

    async def test_save_backup_includes_channel_backups(self):
        """Wallet backup files contain a channel backup blob for each open channel."""
        alice = self.create_deterministic_wallet(self.alice_instance)
        chan = await self.fund_and_open_channel(alice, anchors=True)
        chan_id = chan.channel_id
        alice.storage = WalletStorage(os.path.join(alice.config.get_datadir_wallet_path(), 'alice_wallet'))
        backup_path = alice.save_backup(self.electrum_path)
        with open(backup_path) as f:
            backup_db = WalletDB(f.read(), storage=None, upgrade=False)
        cb_blob = backup_db.get_dict('imported_channel_backups')[chan_id.hex()]
        self.assertEqual(
            alice.lnworker.create_channel_backup(chan_id),
            ImportedChannelBackupStorage.from_bytes(bfh(cb_blob)),
        )
        # check full channels are removed from file backups:
        self.assertEqual(1, len(alice.db.get_dict('channels')))
        self.assertEqual(0, len(backup_db.get_dict('channels')))

    @staticmethod
    def serialize_v2_channel_backup(cb: ImportedChannelBackupStorage) -> bytes:
        vds = BCDataStream()
        vds.write_uint16(2)  # version
        vds.write_boolean(cb.is_initiator)
        vds.write_bytes(cb.privkey, 32)
        vds.write_bytes(cb.channel_seed, 32)
        vds.write_bytes(cb.node_id, 33)
        vds.write_bytes(bfh(cb.funding_txid), 32)
        vds.write_uint16(cb.funding_index)
        vds.write_string(cb.funding_address)
        vds.write_bytes(cb.remote_payment_pubkey, 33)
        vds.write_bytes(cb.remote_revocation_pubkey, 33)
        vds.write_uint16(cb.local_delay)
        vds.write_uint16(cb.remote_delay)
        vds.write_string(cb.host)
        vds.write_uint16(cb.port)
        # v2 stores the payment pubkey (v3 stores the privkey for anchor chans)
        vds.write_bytes(ecc.ECPrivkey(cb.local_payment_basepoint).get_public_key_bytes(), 33)
        vds.write_bytes(cb.multisig_funding_privkey, 32)
        return bytes(vds.input)

    async def test_request_fclose_from_v2_anchor_chan_backup_deterministic_wallet(self):
        """Test recovery with a v2 channel backup (payment pubkey only) on a deterministic lnwallet with anchor channel"""
        alice = self.create_deterministic_wallet(self.alice_instance)
        chan = await self.fund_and_open_channel(alice, anchors=True)
        chan_id = chan.channel_id
        alice_balance_sat = chan.balance(LOCAL) // 1000
        backup = alice.lnworker.export_channel_backup(chan_id)

        # alice loses her wallet db, and restores the wallet from her seed
        await self.stop_wallet(alice)
        alice = self.create_deterministic_wallet(self.alice_instance)
        await self.sync()
        onchain_balance_before = sum(alice.get_balance())

        # downgrade the backup to v2: no channel_type, payment pubkey instead of privkey
        cb_storage = ImportedChannelBackupStorage.from_bytes(alice.lnworker.decrypt_channel_backups(backup)[0])
        v2_blob = self.serialize_v2_channel_backup(cb_storage)
        backup_v2 = 'channel_backup:' + pw_encode_with_version_and_mac(v2_blob, alice.get_fingerprint())
        alice.lnworker.import_channel_backup(backup_v2)
        self.assertEqual(v2_blob.hex(), alice.lnworker.db.get_dict("imported_channel_backups")[chan_id.hex()])
        cb = alice.lnworker.channel_backups[chan_id]
        self.assertEqual(2, cb.cb.backup_version)
        self.assertTrue(cb.has_anchors())  # inferred from the multisig key
        self.assertTrue(cb.can_sweep_their_ctx_to_remote())

        await self.wait_until(lambda: cb.get_state() == ChannelState.FUNDED)
        await alice.lnworker.request_force_close(chan_id)

        # bob force-closes with his own ctx, and alice sweeps to_remote and her anchor
        await self.claim_to_remote_from_their_ctx(alice, chan)
        await self.assert_balance_recovered(alice, cb, balance_before=onchain_balance_before, chan_balance_sat=alice_balance_sat)

    async def _test_local_fclose_then_sweep_to_local_from_chan_backup(
        self, *,
        create_alice_cb: Callable[[ToyInstance], Abstract_Wallet],
        anchors: bool,
    ) -> None:
        """Alice force-closes with her own ctx, then loses her wallet db. She restores her wallet,
        imports the channel backup, and sweeps her to_local output once the CSV delay expired."""
        csv_delay = 5  # demanded of alice by bob, hence set on bob's config
        self.bob_instance.config.LIGHTNING_TO_SELF_DELAY_CSV = csv_delay
        alice = create_alice_cb(self.alice_instance)
        chan = await self.fund_and_open_channel(alice, anchors=anchors)
        self.assertEqual(csv_delay, chan.config[REMOTE].to_self_delay)
        chan_id = chan.channel_id
        funding_outpoint = TxOutpoint.from_str(chan.funding_outpoint.to_str())
        alice_balance_sat = chan.balance(LOCAL) // 1000
        backup = alice.lnworker.export_channel_backup(chan_id)

        # alice force-closes with her own ctx, and loses her wallet db before she can sweep it
        ctx_txid = await alice.lnworker.force_close_channel(chan_id)
        await self.stop_wallet(alice)
        await self.mine_blocks(1)
        ctx = await self.wait_for_spender_of(funding_outpoint)
        self.assertEqual(ctx_txid, ctx.txid())

        # alice restores her wallet and imports the channel backup
        alice = create_alice_cb(self.alice_instance)
        await self.sync()
        self.assertEqual({}, dict(alice.lnworker.channels))
        onchain_balance_before = sum(alice.get_balance())
        alice.lnworker.import_channel_backup(backup)
        cb = alice.lnworker.channel_backups[chan_id]
        self.assertEqual(anchors, cb.has_anchors())

        # once the CSV delay expired, alice claims her balance out of her old ctx
        await self.mine_blocks(csv_delay)
        to_local_idx = max(range(len(ctx.outputs())), key=lambda i: ctx.outputs()[i].value)
        await self.wait_for_spender_of(TxOutpoint.from_str(f"{ctx.txid()}:{to_local_idx}"))
        await self.assert_balance_recovered(alice, cb, balance_before=onchain_balance_before, chan_balance_sat=alice_balance_sat)

    async def test_local_fclose_from_anchor_chan_backup_deterministic_lightning(self):
        await self._test_local_fclose_then_sweep_to_local_from_chan_backup(
            create_alice_cb=self.create_deterministic_wallet,
            anchors=True,
        )

    async def test_local_fclose_from_anchor_chan_backup_non_deterministic_lightning(self):
        await self._test_local_fclose_then_sweep_to_local_from_chan_backup(
            create_alice_cb=self.create_non_deterministic_xprv_wallet,
            anchors=True,
        )

    async def test_local_fclose_from_srk_chan_backup_deterministic_lightning(self):
        await self._test_local_fclose_then_sweep_to_local_from_chan_backup(
            create_alice_cb=self.create_deterministic_wallet,
            anchors=False,
        )

    async def test_local_fclose_from_srk_chan_backup_non_deterministic_lightning(self):
        await self._test_local_fclose_then_sweep_to_local_from_chan_backup(
            create_alice_cb=self.create_non_deterministic_xprv_wallet,
            anchors=False,
        )

    async def _test_request_fclose_from_onchain_chan_backup(self, *, anchors: bool) -> None:
        """Alice has a deterministic LNWallet, and her funding txs contain an OP_RETURN onchain backup.
        She loses her wallet db, restores from her seed, discovers the backup in the funding tx,
        and recovers her balance by asking bob to force-close."""
        self.alice_instance.config.LIGHTNING_USE_RECOVERABLE_CHANNELS = True
        alice = self.create_deterministic_wallet(self.alice_instance)
        self.assertTrue(alice.lnworker.has_recoverable_channels())
        chan = await self.fund_and_open_channel(alice, anchors=anchors)
        chan_id = chan.channel_id
        alice_balance_sat = chan.balance(LOCAL) // 1000

        # alice loses her wallet db, restores from seed, and finds the backup in the funding tx
        await self.stop_wallet(alice)
        alice = self.create_deterministic_wallet(self.alice_instance)
        await self.sync()
        self.assertEqual({}, dict(alice.lnworker.channels))
        onchain_balance_before = sum(alice.get_balance())
        await self.wait_until(lambda: chan_id in alice.lnworker.channel_backups)
        cb = alice.lnworker.channel_backups[chan_id]
        self.assertFalse(cb.is_imported)
        await self.wait_until(lambda: cb.get_state() == ChannelState.FUNDED)

        # the onchain backup only contains a node id prefix: bob must be findable as a hardcoded node
        bob_host, bob_port = self.bob_instance.config.LIGHTNING_LISTEN.rsplit(':', 1)
        electrum.trampoline._TRAMPOLINE_NODES_UNITTESTS = {
            'bob': LNPeerAddr(host=bob_host, port=int(bob_port), pubkey=self.bob.lnworker.node_keypair.pubkey),
        }
        self.addCleanup(lambda: electrum.trampoline._TRAMPOLINE_NODES_UNITTESTS.clear())
        await alice.lnworker.request_force_close(chan_id)

        # bob force-closes with his own ctx, and alice claims her balance out of it
        await self.claim_to_remote_from_their_ctx(alice, chan)
        await self.assert_balance_recovered(alice, cb, balance_before=onchain_balance_before, chan_balance_sat=alice_balance_sat)

    async def test_request_fclose_from_anchor_onchain_chan_backup(self):
        await self._test_request_fclose_from_onchain_chan_backup(anchors=True)

    async def test_request_fclose_from_srk_onchain_chan_backup(self):
        await self._test_request_fclose_from_onchain_chan_backup(anchors=False)

    async def test_imported_channel_backup_upgrade(self):
        """Alice has a v2 backup in her wallet, she then imports a v3 backup for the same channel."""
        alice = self.create_deterministic_wallet(self.alice_instance)
        chan = await self.fund_and_open_channel(alice, anchors=True)
        chan_id = chan.channel_id
        backup = alice.lnworker.export_channel_backup(chan_id)

        # alice loses her wallet db, and restores the wallet from her seed
        await self.stop_wallet(alice)
        alice = self.create_deterministic_wallet(self.alice_instance)

        # downgrade the backup to v2
        cb_storage = ImportedChannelBackupStorage.from_bytes(alice.lnworker.decrypt_channel_backups(backup)[0])
        v2_blob = self.serialize_v2_channel_backup(cb_storage)
        backup_v2 = 'channel_backup:' + pw_encode_with_version_and_mac(v2_blob, alice.get_fingerprint())
        alice.lnworker.import_channel_backup(backup_v2)
        self.assertEqual(v2_blob.hex(), alice.lnworker.db.get_dict("imported_channel_backups")[chan_id.hex()])
        cb = alice.lnworker.channel_backups[chan_id]
        self.assertEqual(2, cb.cb.backup_version)

        # now import the newer backup
        alice.lnworker.import_channel_backup(backup)
        self.assertEqual(cb_storage.to_bytes().hex(), alice.lnworker.db.get_dict("imported_channel_backups")[chan_id.hex()])
        cb = alice.lnworker.channel_backups[chan_id]
        self.assertGreater(cb.cb.backup_version, 2)

        # now try importing an older version again, this should not work
        with self.assertRaises(UserFacingException):
            alice.lnworker.import_channel_backup(backup_v2)

    async def test_channel_backup_with_same_funding_address_as_channel(self):
        """
        We restore from seed.
        The remote peer reuses their funding_pubkey to open a channel to us.
        We import a channel backup of a different channel using the same funding_pubkey.
        LNWatcher should watch both channels."""
        alice = self.create_deterministic_wallet(self.alice_instance)
        chan = await self.fund_and_open_channel(alice, anchors=True)
        lnwatcher = alice.lnworker.lnwatcher

        # alice imports a backup of another channel, with the same funding address
        backup = alice.lnworker.export_channel_backup(chan.channel_id)
        cb_storage = ImportedChannelBackupStorage.from_bytes(alice.lnworker.decrypt_channel_backups(backup)[0])
        cb_storage = dataclasses.replace(cb_storage, funding_txid=os.urandom(32).hex())
        alice.lnworker.import_channel_backup('channel_backup:' + pw_encode_with_version_and_mac(cb_storage.to_bytes(), alice.get_fingerprint()))
        cb = alice.lnworker.channel_backups[cb_storage.channel_id()]
        self.assertEqual(chan.get_funding_address(), cb.get_funding_address())
        self.assertEqual({chan.funding_outpoint.to_str(), cb.funding_outpoint.to_str()}, set(lnwatcher.callbacks))

        # wallet load
        lnwatcher.callbacks.clear()
        alice.lnworker.subscribe_to_channels()
        self.assertEqual({chan.funding_outpoint.to_str(), cb.funding_outpoint.to_str()}, set(lnwatcher.callbacks))

    # --- Platurum (BR-52, plan v2 of track incoming-channels): an incoming channel only from a node the user allowed ---
    # Alice has a deterministic node id and recoverable channels on (the core refuses incoming channels then) and does
    # not listen; she connects to bob, bob opens a channel to her over that connection. Whether bob's open_channel
    # reached alice's rule is told by a recorder around her allowances' take/finish (edit E2 of the plan's check), not
    # by bob's failure (bob is told no reason) or by alice having no channel.

    OTHER_NODE = bytes.fromhex('02' + '77' * 32)  # an allowed node that is not bob (edit E1)

    def _alice_with_the_rule(self, **config) -> Abstract_Wallet:
        self.alice_instance.config.LIGHTNING_USE_RECOVERABLE_CHANNELS = True
        for key, value in config.items():
            setattr(self.alice_instance.config, key, value)
        alice = self.create_deterministic_wallet(self.alice_instance)
        self.assertTrue(alice.lnworker.has_recoverable_channels())
        self.assertFalse(alice.config.LIGHTNING_LISTEN)
        return alice

    @staticmethod
    def _record_allowances(alice: Abstract_Wallet) -> list:
        """[('take', node_id, entry or None) | ('finish', node_id, entry, accepted)], in call order"""
        allowances = alice.lnworker.incoming_channel_allowances
        calls = []
        take, finish = allowances.take, allowances.finish

        def recording_take(node_id):
            entry = take(node_id)
            calls.append(('take', node_id, entry))
            return entry

        def recording_finish(node_id, entry, *, accepted):
            calls.append(('finish', node_id, entry, accepted))
            return finish(node_id, entry, accepted=accepted)
        allowances.take, allowances.finish = recording_take, recording_finish
        return calls

    async def _fund_bob(self):
        await self.pay_to_address(self.bob.get_receiving_address(), 1 * COIN)
        await self.mine_blocks(1)
        await self.wait_until(lambda: self.bob.get_balance()[0] > 0)

    async def _alice_connects_to_bob(self, alice: Abstract_Wallet) -> Peer:
        """alice's connection to bob, both ends initialized (an open one is kept); returns bob's peer of alice"""
        bob_id, alice_id = self.bob.lnworker.node_keypair.pubkey, alice.lnworker.node_keypair.pubkey
        apeer = alice.lnworker.lnpeermgr.get_peer_by_pubkey(bob_id)
        if apeer is None or not apeer.is_initialized():
            # a refused open drops the connection: wait until both sides of it are gone
            await self.wait_until(lambda: alice.lnworker.lnpeermgr.get_peer_by_pubkey(bob_id) is None)
            await self.wait_until(lambda: self.bob.lnworker.lnpeermgr.get_peer_by_pubkey(alice_id) is None)
        apeer = await alice.lnworker.lnpeermgr.add_peer(f"{bob_id.hex()}@{self.bob.config.LIGHTNING_LISTEN}")
        await asyncio.wait_for(apeer.initialized, 10)
        await self.wait_until(lambda: (p := self.bob.lnworker.lnpeermgr.get_peer_by_pubkey(alice_id)) is not None
                              and p.is_initialized())
        return self.bob.lnworker.lnpeermgr.get_peer_by_pubkey(alice_id)

    async def _bob_opens(self, bpeer: Peer, funding_sat: int = None, **kw) -> Channel:
        # the funding locktime is the entropy of bob's multisig key for the channel; the toy chain's tip is stale, so
        # it would be 0 every time and bob would refuse a second channel to alice himself ("Wait one block")
        self._locktime = getattr(self, '_locktime', 0) + 1
        with mock.patch('electrum.wallet.get_locktime_for_new_transaction', lambda *a, **k: self._locktime):
            chan, _tx = await self.bob.lnworker.open_channel_with_peer(
                bpeer, funding_sat or self.FUNDING_SAT, password=None, **kw)
        return chan

    async def _bob_opens_until(self, bpeer: Peer, done: Callable[[], bool], **kw) -> None:
        """bob opens until `done()` holds at alice's end; then his open is cancelled (no wait for his own timeout, F11)"""
        task = asyncio.ensure_future(self._bob_opens(bpeer, **kw))
        try:
            await self.wait_until(done)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _refused(self, alice: Abstract_Wallet, bpeer: Peer, calls: list, *, expected_calls: list, **kw):
        """bob opens; alice refuses and drops the connection; the recorder shows `expected_calls`. The wait also ends
        when the rule let the channel through (a take gave an allowance): then the assertion, not the wait, goes red"""
        bob_id = self.bob.lnworker.node_keypair.pubkey
        n_channels = len(alice.lnworker.channels)

        def done():
            return (alice.lnworker.lnpeermgr.get_peer_by_pubkey(bob_id) is None
                    or any(c[0] == 'take' and c[2] is not None for c in calls))
        await self._bob_opens_until(bpeer, done, **kw)
        self.assertEqual(expected_calls, calls)
        self.assertEqual(n_channels, len(alice.lnworker.channels))

    def _finished_or_dropped(self, alice: Abstract_Wallet, calls: list) -> Callable[[], bool]:
        """the end of a wait for take + finish: both recorded, or alice's connection to bob gone (a refusal after the
        take records the finish BEFORE the exception drops the connection): a missing finish goes red on the
        assertion, not on the wait's timeout (review B, N5)"""
        bob_id = self.bob.lnworker.node_keypair.pubkey
        return lambda: len(calls) == 2 or alice.lnworker.lnpeermgr.get_peer_by_pubkey(bob_id) is None

    async def _accepted(self, alice: Abstract_Wallet, bpeer: Peer, **kw) -> Channel:
        bchan = await self._bob_opens(bpeer, **kw)
        await self.wait_until(lambda: alice.lnworker.get_channel_by_id(bchan.channel_id) is not None)
        return alice.lnworker.get_channel_by_id(bchan.channel_id)

    async def test_incoming_channel_only_from_the_allowed_node_and_own_channels_stay_recoverable(self):  # К1
        alice = self._alice_with_the_rule()
        allowances = alice.lnworker.incoming_channel_allowances
        bob_id = self.bob.lnworker.node_keypair.pubkey
        calls = self._record_allowances(alice)
        await self._fund_bob()
        # another node is allowed, bob is not: refused by the rule (the take of bob's id gave nothing)
        allowances.set(self.OTHER_NODE, True)
        bpeer = await self._alice_connects_to_bob(alice)
        await self._refused(alice, bpeer, calls, expected_calls=[('take', bob_id, None)])
        self.assertEqual({}, dict(alice.lnworker.channels))
        self.assertIs(True, allowances.is_allowed(self.OTHER_NODE))
        # bob allowed: his channel is accepted and spends his allowance, not the other one
        calls.clear()
        allowances.set(bob_id, True)
        bpeer = await self._alice_connects_to_bob(alice)
        inc = await self._accepted(alice, bpeer)
        self.assertEqual(['take', 'finish'], [c[0] for c in calls])
        self.assertIsNotNone(calls[0][2])
        self.assertEqual(('finish', bob_id, calls[0][2], True), calls[1])
        self.assertIs(False, allowances.is_allowed(bob_id))
        self.assertIs(True, allowances.is_allowed(self.OTHER_NODE))
        self.assertIs(False, inc.constraints.is_initiator)
        self.assertIs(False, inc.has_onchain_backup())
        self.assertTrue(alice.lnworker.has_recoverable_channels())  # unchanged by the acceptance
        await self.mine_blocks(inc.funding_txn_minimum_depth() + 1)
        await self.wait_until(lambda: inc.is_open())
        in_id = inc.channel_id
        # alice's OWN channel, then she loses her db and restores from the seed: only her own channel is found and
        # its balance comes back on-chain (the probe's experiment)
        own = await self.fund_and_open_channel(alice, anchors=True)
        self.assertTrue(own.has_onchain_backup())
        own_id = own.channel_id
        alice_balance_sat = own.balance(LOCAL) // 1000
        await self.stop_wallet(alice)
        alice = self.create_deterministic_wallet(self.alice_instance)
        await self.sync()
        self.assertEqual({}, dict(alice.lnworker.channels))
        onchain_balance_before = sum(alice.get_balance())
        await self.wait_until(lambda: own_id in alice.lnworker.channel_backups)
        self.assertEqual([own_id], list(alice.lnworker.channel_backups))
        self.assertNotIn(in_id, alice.lnworker.channel_backups)
        cb = alice.lnworker.channel_backups[own_id]
        await self.wait_until(lambda: cb.get_state() == ChannelState.FUNDED)
        bob_host, bob_port = self.bob_instance.config.LIGHTNING_LISTEN.rsplit(':', 1)
        electrum.trampoline._TRAMPOLINE_NODES_UNITTESTS = {
            'bob': LNPeerAddr(host=bob_host, port=int(bob_port), pubkey=bob_id),
        }
        self.addCleanup(lambda: electrum.trampoline._TRAMPOLINE_NODES_UNITTESTS.clear())
        await alice.lnworker.request_force_close(own_id)
        await self.claim_to_remote_from_their_ctx(alice, own)
        await self.assert_balance_recovered(alice, cb, balance_before=onchain_balance_before,
                                            chan_balance_sat=alice_balance_sat)

    async def test_a_late_refusal_keeps_the_allowance_and_one_channel_spends_it(self):  # К2
        # alice takes channels only up to a limit below FUNDING_SAT, which bob opens: refused AFTER the rule
        alice = self._alice_with_the_rule(LIGHTNING_MAX_FUNDING_SAT=self.FUNDING_SAT - 1)
        allowances = alice.lnworker.incoming_channel_allowances
        bob_id = self.bob.lnworker.node_keypair.pubkey
        calls = self._record_allowances(alice)
        await self._fund_bob()
        allowances.set(bob_id, True)
        bpeer = await self._alice_connects_to_bob(alice)
        await self._bob_opens_until(bpeer, self._finished_or_dropped(alice, calls))
        entry = calls[0][2]
        self.assertIsNotNone(entry)
        self.assertEqual([('take', bob_id, entry), ('finish', bob_id, entry, False)], calls)
        self.assertIs(True, allowances.is_allowed(bob_id))
        self.assertEqual({}, dict(alice.lnworker.channels))
        # within the limit: accepted, the allowance spent
        alice.config.LIGHTNING_MAX_FUNDING_SAT = 2 * self.FUNDING_SAT
        calls.clear()
        bpeer = await self._alice_connects_to_bob(alice)
        await self._accepted(alice, bpeer)
        self.assertEqual(['take', 'finish'], [c[0] for c in calls])
        self.assertIs(True, calls[1][3])
        self.assertIs(False, allowances.is_allowed(bob_id))
        # a second channel of the same node: refused by the rule
        calls.clear()
        await self.mine_blocks(1)  # the change of bob's first funding tx confirmed
        bpeer = await self._alice_connects_to_bob(alice)
        await self._refused(alice, bpeer, calls, expected_calls=[('take', bob_id, None)], funding_sat=1_000_000)
        self.assertEqual(1, len(alice.lnworker.channels))

    async def test_a_revoked_allowance_lets_nothing_in(self):  # К3
        alice = self._alice_with_the_rule()
        allowances = alice.lnworker.incoming_channel_allowances
        bob_id = self.bob.lnworker.node_keypair.pubkey
        calls = self._record_allowances(alice)
        await self._fund_bob()
        allowances.set(bob_id, True)
        allowances.set(bob_id, False)  # Connect with the check off (cell Я1 measures that the window does this)
        bpeer = await self._alice_connects_to_bob(alice)
        await self._refused(alice, bpeer, calls, expected_calls=[('take', bob_id, None)])
        self.assertEqual({}, dict(alice.lnworker.channels))

    async def test_zeroconf_and_the_rule_off_take_no_allowance(self):  # К4
        bob_id = self.bob.lnworker.node_keypair.pubkey
        alice = self._alice_with_the_rule(
            OPEN_ZEROCONF_CHANNELS=True,
            ZEROCONF_TRUSTED_NODE=f"{bob_id.hex()}@{self.bob_instance.config.LIGHTNING_LISTEN}")
        allowances = alice.lnworker.incoming_channel_allowances
        calls = self._record_allowances(alice)
        self.bob.lnworker.lnpeermgr.features |= LnFeatures.OPTION_ZEROCONF_OPT  # as in TestLNWallet (zeroconf)
        await self._fund_bob()
        allowances.set(bob_id, True)
        # the trusted node's zeroconf channel: accepted as before, the allowance neither taken nor spent
        bpeer = await self._alice_connects_to_bob(alice)
        inc = await self._accepted(alice, bpeer, zeroconf=True)
        self.assertIs(True, inc.is_zeroconf())
        self.assertEqual([], calls)
        self.assertIs(True, allowances.is_allowed(bob_id))
        # the rule off (recoverable channels off): an ordinary channel accepted, no allowance taken, it stays (F10)
        alice.config.LIGHTNING_USE_RECOVERABLE_CHANNELS = False
        self.assertFalse(alice.lnworker.has_recoverable_channels())
        await self.mine_blocks(1)
        bpeer = self.bob.lnworker.lnpeermgr.get_peer_by_pubkey(alice.lnworker.node_keypair.pubkey)
        inc2 = await self._accepted(alice, bpeer, funding_sat=1_000_000)
        self.assertIs(False, inc2.is_zeroconf())
        self.assertEqual([], calls)
        self.assertIs(True, allowances.is_allowed(bob_id))

    async def test_a_connection_dropped_mid_acceptance_frees_the_allowance(self):  # К5 (F8)
        alice = self._alice_with_the_rule()
        allowances = alice.lnworker.incoming_channel_allowances
        bob_id = self.bob.lnworker.node_keypair.pubkey
        calls = self._record_allowances(alice)
        await self._fund_bob()
        allowances.set(bob_id, True)
        bpeer = await self._alice_connects_to_bob(alice)
        # bob's funding_created never leaves: alice waits for it inside the acceptance, holding the allowance
        send_message = Peer.send_message

        def holding_send_message(peer, message_name, **kwargs):
            if peer is bpeer and message_name == 'funding_created':
                return
            return send_message(peer, message_name, **kwargs)
        # the task of alice's acceptance (recorded by a pass-through around the body the wrapper awaits): the wait
        # also ends when it is over, so a missing finish goes red on the assertion, not on the wait's timeout (review
        # B, N5). Not alice's connection being gone, as in К2 and К7: the cell drops it itself, and the peer is gone at
        # once, before the cancelled acceptance runs its exception handler
        acceptances = []
        on_open_channel_body = Peer._on_open_channel

        async def recording_body(peer, payload, taken_list):
            if peer.lnworker is alice.lnworker:
                acceptances.append(asyncio.current_task())
            return await on_open_channel_body(peer, payload, taken_list)
        taken = []

        def taken_then_drop():
            if len(calls) == 1 and not taken:
                taken.append(allowances.is_allowed(bob_id))  # False while the acceptance holds it
                alice.lnworker.lnpeermgr.get_peer_by_pubkey(bob_id).close_and_cleanup()
            return len(calls) == 2 or bool(taken and acceptances and acceptances[0].done())
        with mock.patch.object(Peer, 'send_message', holding_send_message), \
                mock.patch.object(Peer, '_on_open_channel', recording_body):
            await self._bob_opens_until(bpeer, taken_then_drop)
        self.assertEqual(1, len(acceptances))
        entry = calls[0][2]
        self.assertIsNotNone(entry)
        self.assertEqual([False], taken)
        self.assertEqual([('take', bob_id, entry), ('finish', bob_id, entry, False)], calls)
        self.assertIs(True, allowances.is_allowed(bob_id))
        self.assertEqual({}, dict(alice.lnworker.channels))

    async def test_a_public_channel_through_an_allowance_is_refused(self):  # К6 (E7)
        alice = self._alice_with_the_rule()
        allowances = alice.lnworker.incoming_channel_allowances
        bob_id = self.bob.lnworker.node_keypair.pubkey
        calls = self._record_allowances(alice)
        await self._fund_bob()
        allowances.set(bob_id, True)
        self.bob.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS = True  # electrum opens public channels only then
        bpeer = await self._alice_connects_to_bob(alice)
        await self._refused(alice, bpeer, calls, expected_calls=[], public=True)
        self.assertEqual({}, dict(alice.lnworker.channels))
        self.assertIs(True, allowances.is_allowed(bob_id))
        self.bob.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS = False
        bpeer = await self._alice_connects_to_bob(alice)
        inc = await self._accepted(alice, bpeer)
        self.assertIs(False, inc.is_public())
        self.assertEqual(['take', 'finish'], [c[0] for c in calls])
        self.assertIs(False, allowances.is_allowed(bob_id))

    async def test_a_channel_that_could_not_be_stored_frees_the_allowance(self):  # К7 (re-check: add_new_channel)
        alice = self._alice_with_the_rule()
        allowances = alice.lnworker.incoming_channel_allowances
        bob_id = self.bob.lnworker.node_keypair.pubkey
        calls = self._record_allowances(alice)
        await self._fund_bob()
        allowances.set(bob_id, True)
        save_channel = alice.lnworker.save_channel
        failed = []

        def failing_save_channel(chan):
            # only the first save of the stored channel add_new_channel just made fails (the temporary channel of the
            # acceptance, saved before, has a plain dict as its storage; the rollback's own save goes through)
            if chan.node_id == bob_id and not chan.constraints.is_initiator and type(chan.storage) is not dict \
                    and not failed:
                failed.append(chan.channel_id)
                raise Exception('disk full')
            return save_channel(chan)
        alice.lnworker.save_channel = failing_save_channel
        bpeer = await self._alice_connects_to_bob(alice)
        await self._bob_opens_until(bpeer, self._finished_or_dropped(alice, calls))
        entry = calls[0][2]
        self.assertIsNotNone(entry)
        self.assertEqual(1, len(failed))
        self.assertEqual([('take', bob_id, entry), ('finish', bob_id, entry, False)], calls)
        self.assertIs(True, allowances.is_allowed(bob_id))
        self.assertEqual([], [c for c in alice.lnworker.channels.values() if not c.is_redeemed()])

    async def test_an_accepted_channel_reaches_the_channel_list_once(self):  # К8 (review B, N2)
        # the real acceptance (the core saves a temporary channel object with the channel's id, then stores the
        # channel) seen by the real channel list model of the Qt GUI over alice's wallet: one row, one count change;
        # BR-259 (plan v2 Р-О): no announcement any more — the channel's record is in the wallet's one package
        try:
            from PyQt6 import sip
            from PyQt6.QtCore import QCoreApplication
        except ImportError:
            raise unittest.SkipTest('the channel list model needs PyQt6')
        import locale
        from electrum.gui.qml.qechannellistmodel import QEChannelListModel
        from electrum.lnutil import ImportedChannelBackupStorage
        from .qml.qt_util import delete_qobject
        if QCoreApplication.instance() is None:
            saved_locale = locale.setlocale(locale.LC_ALL)
            app = QCoreApplication([])
            locale.setlocale(locale.LC_ALL, saved_locale)  # changed by QCoreApplication
            self.addCleanup(sip.delete, app)
        alice = self._alice_with_the_rule()
        bob_id = self.bob.lnworker.node_keypair.pubkey
        await self._fund_bob()
        alice.lnworker.incoming_channel_allowances.set(bob_id, True)
        model = QEChannelListModel(alice)
        self.addCleanup(delete_qobject, model)  # before the app's cleanup (last added, first run)
        self.assertEqual(0, model.rowCount(None))
        counts = []
        model.countChanged.connect(lambda: counts.append(model.count))
        bpeer = await self._alice_connects_to_bob(alice)
        inc = await self._accepted(alice, bpeer)  # the channel is stored: its events are scheduled already
        for _ in range(40):  # the events of the acceptance reach the model (a pace, not an assertion: no wait on the
            await asyncio.sleep(0.05)  # model's own output, so a model that shows nothing goes red on the assertions)
            QCoreApplication.processEvents()
        cid = inc.channel_id.hex()
        self.assertEqual(1, model.rowCount(None))
        self.assertEqual([1], counts)
        records = dict(alice.lnworker.wallet_channel_backup_records())
        self.assertEqual([cid], [c.hex() for c in records])
        self.assertEqual(cid, ImportedChannelBackupStorage.from_bytes(records[inc.channel_id]).channel_id().hex())


class TestIncomingChannelAllowances(unittest.TestCase):
    """Platurum (BR-52, plan v2 R1): the allowances alone, no wallet (cells Л1-Л4)."""
    X = bytes.fromhex('02' + '11' * 32)
    Y = bytes.fromhex('03' + '22' * 32)

    def test_one_take_at_a_time(self):  # Л1: two open_channel at once from one node
        a = lnworker.IncomingChannelAllowances()
        a.set(self.X, True)
        self.assertIsNotNone(a.take(self.X))
        self.assertIsNone(a.take(self.X))
        self.assertIs(False, a.is_allowed(self.X))

    def test_a_new_decision_during_an_acceptance_wins(self):  # Л2
        a = lnworker.IncomingChannelAllowances()
        a.set(self.X, True)
        entry = a.take(self.X)
        a.set(self.X, False)  # revoked meanwhile: the failing acceptance does not bring it back
        a.finish(self.X, entry, accepted=False)
        self.assertIs(False, a.is_allowed(self.X))
        a.set(self.X, True)
        entry = a.take(self.X)
        a.set(self.X, True)  # allowed anew meanwhile: the accepted channel spends only the old one
        a.finish(self.X, entry, accepted=True)
        self.assertIs(True, a.is_allowed(self.X))

    def test_finish(self):  # Л3: a failure frees, an accepted channel spends, a finish under another id touches nothing
        a = lnworker.IncomingChannelAllowances()
        a.set(self.X, True)
        entry = a.take(self.X)
        a.finish(self.X, entry, accepted=False)
        self.assertIs(True, a.is_allowed(self.X))
        entry = a.take(self.X)
        a.finish(self.Y, entry, accepted=True)
        self.assertIs(False, a.is_allowed(self.X))  # still taken
        a.finish(self.X, entry, accepted=True)
        self.assertIsNone(a.take(self.X))
        self.assertIs(False, a.is_allowed(self.X))

    def test_another_nodes_allowance_lets_nobody_else_in(self):  # Л4 (E1)
        a = lnworker.IncomingChannelAllowances()
        a.set(self.X, True)
        self.assertIsNone(a.take(self.Y))
        self.assertIsNotNone(a.take(self.X))


# ------------------------------------------------------------------------------------------------- track open-gate

class _RecordingGate:
    """the core's side of the gate (gui/qml/qechannelgate.py has the real one): every call recorded; hold() waits for
    the cell's decision and ends through the ONE helper of the core, as the real gate does"""

    def __init__(self, log, lw=None, *, begin_raises=None):
        self.log = log
        self.lw = lw
        self.begin_raises = begin_raises
        self.decision = None
        self.held = None

    def begin(self, chan):
        self.log.append('begin')
        if self.begin_raises is not None:
            raise self.begin_raises

    def abandon(self, chan):
        self.log.append('abandon')

    def mark_sent(self, chan):
        self.log.append('mark_sent')

    def refused(self, chan):
        self.log.append('refused')
        raise RuntimeError('refused')

    def end(self, chan):
        self.log.append('end')

    def unverified(self, chan):  # upstream-490 E10: the real gate's abandon + ChannelOpeningNotSent
        self.log.append('unverified')
        raise RuntimeError('unverified')

    async def hold(self, chan, funding_tx):
        self.log.append('hold')
        self.held = (chan, funding_tx)
        if self.lw is None:
            return
        self.decision = asyncio.get_running_loop().create_future()
        kind = await self.decision
        if kind == 'send':
            self.log.append(('sent', await self.lw.finish_held_opening(chan, send=True,
                                                                         mark_sent=lambda: self.mark_sent(chan))))
        else:
            self.log.append(('cancelled', await self.lw.finish_held_opening(chan, send=False)))


class TestOpenGateCoroutine(ElectrumTestCase):
    """track open-gate (plan v2 Р1, Р2 + edits E1, E2): _open_channel_coroutine with and without the gate — every branch
    and the order of its side effects, read from a recorder (the peer's flow, the wallet, the network replaced)"""

    async def run_open(self, *, gate=True, complete=True, recoverable=False, zeroconf=False, begin_raises=None,
                       sends=True):
        log = []
        state = {'complete': False}
        tx = mock.Mock()
        tx.is_complete = lambda: state['complete']
        chan = mock.Mock()

        async def flow(**kw):
            return chan, tx

        def add_transaction(t):
            log.append('add(signed)' if t.is_complete() else 'add(unsigned)')

        def sign(t, password):
            log.append('sign')
            state['complete'] = complete

        async def try_broadcasting(t, name):
            log.append('broadcast')
            return True

        async def finish(c, *, send, mark_sent=None):
            log.append('finish(send)' if send else 'finish(cancel)')
            if send and sends:
                mark_sent()
                log.append('broadcast')
            return sends
        me = types.SimpleNamespace(
            config=types.SimpleNamespace(LIGHTNING_MAX_FUNDING_SAT=10 ** 8),
            wallet=types.SimpleNamespace(adb=types.SimpleNamespace(add_transaction=add_transaction),
                                         sign_transaction=sign, save_db=lambda: log.append('save_db')),
            network=types.SimpleNamespace(try_broadcasting=try_broadcasting),
            is_truly_recoverable=lambda c: recoverable,
            finish_held_opening=finish,
            logger=mock.Mock())
        g = _RecordingGate(log, begin_raises=begin_raises) if gate else None
        peer = types.SimpleNamespace(channel_establishment_flow=flow)
        try:
            await lnworker.LNWallet._open_channel_coroutine(
                me, peer=peer, funding_tx=tx, funding_sat=100_000, push_sat=0, public=False, zeroconf=zeroconf,
                password=None, gate=g)
        except Exception as e:
            log.append(f'raised {type(e).__name__}')
        return log

    async def test_every_branch_and_its_order(self):  # Ц2 (V2) + Ц4 (V4), the core's part
        got = {
            'held': await self.run_open(),
            'truly recoverable': await self.run_open(recoverable=True),
            'recoverable, the send refused': await self.run_open(recoverable=True, sends=False),
            'not complete (no keys)': await self.run_open(complete=False),
            'zeroconf': await self.run_open(zeroconf=True),
            'no gate (CLI, JIT, desktop)': await self.run_open(gate=False),
            'begin raises': await self.run_open(begin_raises=RuntimeError('stopped')),
        }
        self.assertEqual({
            # amendment A1: the signed tx is saved (save_db) before anything waits or is sent
            'held': ['begin', 'add(unsigned)', 'sign', 'add(signed)', 'save_db', 'hold', 'end'],
            'truly recoverable': ['begin', 'add(unsigned)', 'sign', 'add(signed)', 'save_db', 'finish(send)',
                                  'mark_sent', 'broadcast', 'end'],
            'recoverable, the send refused': ['begin', 'add(unsigned)', 'sign', 'add(signed)', 'save_db',
                                              'finish(send)', 'refused', 'end', 'raised RuntimeError'],
            'not complete (no keys)': ['begin', 'add(unsigned)', 'sign', 'abandon', 'end'],
            'zeroconf': ['add(unsigned)', 'sign'],
            'no gate (CLI, JIT, desktop)': ['add(unsigned)', 'sign', 'broadcast'],
            'begin raises': ['begin', 'raised RuntimeError'],
        }, got)

    async def test_open_channel_hands_the_gate_down(self):  # Р1: the pass-through of open_channel / _open_channel
        seen = {}

        async def coro(**kw):
            seen.update(kw)
            return 'chan', 'tx'
        me = types.SimpleNamespace(lnpeermgr=types.SimpleNamespace(add_peer=mock.AsyncMock(return_value='peer')),
                                   _open_channel_coroutine=coro, _counting_open=lnworker.LNWallet._counting_open,
                                   _opens_lock=threading.Lock(), _opens=0)
        gate = object()
        result = await asyncio.get_running_loop().run_in_executor(None, lambda: lnworker.LNWallet._open_channel(
            me, connect_str='x', funding_tx='tx', funding_sat=1, push_amt_sat=0, public=False, password=None,
            gate=gate))
        self.assertEqual((('chan', 'tx'), gate), (result, seen['gate']))

    def test_truly_recoverable(self):  # Ц3 (V3): plan v2 Р6 + N1
        pub = bytes([2]) + b'\x07' * 32
        ip = LNPeerAddr('5.9.0.1', 9735, pub)
        onion = LNPeerAddr('pg6mmjiyjmcrsslvykfwnntlaru7p5svn6y2ymmju6nubxndf4pscryd.onion', 9735, pub)

        def judge(*, backup=True, db=True, info=True, raw=b'raw', addrs=(ip,), raises=False):
            chan = types.SimpleNamespace(has_onchain_backup=lambda: backup, node_id=pub)
            node_info = types.SimpleNamespace(raw=raw) if info else None
            # `_addresses` (the phone's own connections) is never asked: the stub has none to give
            channel_db = types.SimpleNamespace(get_node_info_for_node_id=lambda n: node_info) if db else None
            me = types.SimpleNamespace(channel_db=channel_db)

            def from_raw(r):
                if raises:
                    raise ValueError('cannot parse')
                return node_info, list(addrs)
            with mock.patch('electrum.channel_db.NodeInfo.from_raw_msg', from_raw):
                return lnworker.LNWallet.is_truly_recoverable(me, chan)
        self.assertEqual({
            'announced with an address': True,
            'announced, an onion and an address': True,
            'announced, onion only': False,
            'not announced (only the phone connected to it)': False,
            'an announcement without raw': False,
            'no data for the seed (has_onchain_backup False)': False,
            'no map of the network': False,
            'the announcement does not parse': False,
            'announced without any address': False,
        }, {
            'announced with an address': judge(),
            'announced, an onion and an address': judge(addrs=(onion, ip)),
            'announced, onion only': judge(addrs=(onion,)),
            'not announced (only the phone connected to it)': judge(info=False),
            'an announcement without raw': judge(raw=None),
            'no data for the seed (has_onchain_backup False)': judge(backup=False),
            'no map of the network': judge(db=False),
            'the announcement does not parse': judge(raises=True),
            'announced without any address': judge(addrs=()),
        })


class TestOpenGateOnTheToyServer(ToyServerTestCase):
    """track open-gate (plan v2 Р2, Р9 + edits F2, F3): a real own opening between two LNWallets over a real transport and
    the toy Electrum server; what reaches the server is read from its mempool (spender of the funding inputs)"""
    FUNDING_SAT = 2_000_000

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.alice_instance = await self.create_instance("alice")
        self.bob_instance = await self.create_instance("bob")
        self.bob_instance.config.LIGHTNING_LISTEN = f"127.0.0.1:{find_free_port()}"
        self.bob = self.create_wallet("bob", instance=self.bob_instance, gap_limit=10, gap_limit_for_change=10)
        await self.wait_until(lambda: self.bob.lnworker.lnpeermgr.listen_server is not None)

    def create_config(self, name: Optional[str] = None) -> SimpleConfig:
        config = super().create_config(name)
        config.LIGHTNING_USE_RECOVERABLE_CHANNELS = False
        return config

    async def held_opening(self):
        alice = self.create_wallet("alice", instance=self.alice_instance, gap_limit=10, gap_limit_for_change=10)
        await self.pay_to_address(alice.get_receiving_address(), 1 * COIN)
        await self.mine_blocks(1)
        bob_id = self.bob.lnworker.node_keypair.pubkey
        peer = await alice.lnworker.lnpeermgr.add_peer(f"{bob_id.hex()}@{self.bob.config.LIGHTNING_LISTEN}")
        await asyncio.wait_for(peer.initialized, 10)
        from electrum.fee_policy import FeePolicy
        funding_tx = alice.lnworker.mktx_for_open_channel(
            coins=alice.get_spendable_coins(None), funding_sat=self.FUNDING_SAT, node_id=peer.pubkey,
            fee_policy=FeePolicy(alice.config.FEE_POLICY))
        log = []
        gate = _RecordingGate(log, alice.lnworker)
        task = asyncio.ensure_future(alice.lnworker._open_channel_coroutine(
            peer=peer, funding_tx=funding_tx, funding_sat=self.FUNDING_SAT, push_sat=0, public=False, password=None,
            gate=gate))
        await self.wait_until(lambda: gate.decision is not None)
        chan, tx = gate.held
        prevouts = [txin.prevout for txin in tx.inputs()]
        return alice, peer, gate, task, chan, tx, prevouts, log

    async def test_held_then_sent(self):  # Ц1 (V1) + Ц16 (V16)
        alice, peer, gate, task, chan, tx, prevouts, log = await self.held_opening()
        txid = chan.funding_outpoint.txid
        self.assertIsNone(await self.spender_of_within(prevouts[0], timeout=1))
        stored = alice.db.get_transaction(txid)
        self.assertEqual((True, txid), (stored.is_complete(), stored.txid()))  # the SIGNED tx is in the wallet
        spendable = {c.prevout for c in alice.get_spendable_coins(None)}
        self.assertEqual(set(), spendable & set(prevouts))  # the gate's coins are not spent by another payment
        gate.decision.set_result('send')
        await asyncio.wait_for(task, 10)
        spender = await self.wait_for_spender_of(prevouts[0])
        self.assertEqual(txid, spender.txid())
        self.assertEqual(['hold', 'mark_sent', ('sent', True), 'end'], [x for x in log if x != 'begin'])

    async def test_upstream490_e10_a_funding_tx_the_interpreter_refuses_is_never_sent(self):
        """upstream-490 E10: upstream 4.9.0 (#11115) verifies the inputs of our signed funding tx with its script
        interpreter when it replaces the unsigned copy; here the interpreter is mocked to refuse. Expected (by hand):
        the gate is told (`unverified`) and ended, no tx reaches the server, the unsigned copy is gone from the wallet
        and its coins are spendable again"""
        from electrum.script_interpreter import ScriptVerificationError, ScriptError
        alice = self.create_wallet("alice", instance=self.alice_instance, gap_limit=10, gap_limit_for_change=10)
        await self.pay_to_address(alice.get_receiving_address(), 1 * COIN)
        await self.mine_blocks(1)
        bob_id = self.bob.lnworker.node_keypair.pubkey
        peer = await alice.lnworker.lnpeermgr.add_peer(f"{bob_id.hex()}@{self.bob.config.LIGHTNING_LISTEN}")
        await asyncio.wait_for(peer.initialized, 10)
        from electrum.fee_policy import FeePolicy
        funding_tx = alice.lnworker.mktx_for_open_channel(
            coins=alice.get_spendable_coins(None), funding_sat=self.FUNDING_SAT, node_id=peer.pubkey,
            fee_policy=FeePolicy(alice.config.FEE_POLICY))
        prevouts = [txin.prevout for txin in funding_tx.inputs()]
        log = []
        gate = _RecordingGate(log, alice.lnworker)
        refuse = mock.Mock(side_effect=ScriptVerificationError(list(ScriptError)[0], 0))
        with mock.patch('electrum.address_synchronizer.verify_input', refuse):
            try:
                await asyncio.wait_for(alice.lnworker._open_channel_coroutine(
                    peer=peer, funding_tx=funding_tx, funding_sat=self.FUNDING_SAT, push_sat=0, public=False,
                    password=None, gate=gate), 20)
            except RuntimeError as e:
                log.append(str(e))
        spendable = {c.prevout for c in alice.get_spendable_coins(None)}
        self.assertEqual((['begin', 'unverified', 'end', 'unverified'], None, True, True),
                         (log, alice.db.get_transaction(funding_tx.txid()), set(prevouts) <= spendable,
                          refuse.called))
        self.assertIsNone(await self.spender_of_within(prevouts[0], timeout=1))

    async def test_cancel_with_the_peer_connected(self):  # Ц17 (V17) — edit F2; fix round 1 P3
        alice, peer, gate, task, chan, tx, prevouts, log = await self.held_opening()
        txid = chan.funding_outpoint.txid
        cid = chan.channel_id
        said = []
        events = []  # fix round 1 (P3): every save and the error, in their order, with what the save carried
        real_send = peer.send_message
        real_save = alice.save_db

        def save_db():
            events.append(('save', cid.hex() in alice.db.get_dict('channels'), alice.db.get_transaction(txid) is None))
            real_save()
        alice.save_db = save_db

        def send_message(name, **kw):
            if name == 'error':  # what the wallet held when it spoke: the removal comes first
                said.append((name, kw.get('channel_id'), cid in alice.lnworker.channels,
                             alice.db.get_transaction(txid) is None))
                events.append(('error',))
            return real_send(name, **kw)
        peer.send_message = send_message
        gate.decision.set_result('cancel')
        await asyncio.wait_for(task, 10)
        self.assertEqual([('error', cid, False, True)], said)
        # P3: the save right before the error already holds neither the channel nor the local funding tx
        before_error = events[:events.index(('error',))]
        self.assertEqual(('save', False, True), [e for e in before_error if e[0] == 'save'][-1])
        self.assertNotIn(cid, alice.lnworker.channels)
        self.assertNotIn(cid.hex(), alice.db.get_dict('channels'))
        self.assertIsNone(alice.adb.db.get_transaction(txid))
        spendable = {c.prevout for c in alice.get_spendable_coins(None)}
        self.assertEqual(set(prevouts), spendable & set(prevouts))  # the coins are free again
        self.assertIsNone(await self.spender_of_within(prevouts[0], timeout=1))
        self.assertEqual([('cancelled', True), 'end'], log[-2:])

    async def test_the_mark_is_saved_before_the_broadcast(self):  # fix round 1 P1 (review B's cell, adopted)
        """inside the REAL finish_held_opening the persisted mark "a send was attempted" comes BEFORE the broadcast
        (plan v2 Р9, F3: a process killed between them must never leave a broadcast tx whose channel still offers
        «Cancel opening»)"""
        alice, peer, gate, task, chan, tx, prevouts, log = await self.held_opening()
        order = []
        real = alice.network.try_broadcasting

        async def try_broadcasting(t, name):
            order.append('broadcast')
            return await real(t, name)
        alice.network.try_broadcasting = try_broadcasting
        ok = await alice.lnworker.finish_held_opening(chan, send=True, mark_sent=lambda: order.append('mark_sent'))
        self.assertEqual((True, ['mark_sent', 'broadcast']), (ok, order))
        gate.decision.set_result('send')  # the recording gate's own end (the same tx again: harmless)
        await asyncio.gather(task, return_exceptions=True)

    async def test_a_mark_that_cannot_be_saved_sends_nothing(self):  # fix round 1 P1: `mark_sent` raises
        from electrum.gui.qml.qechannelbackup import WalletStopped
        alice, peer, gate, task, chan, tx, prevouts, log = await self.held_opening()
        order = []
        real = alice.network.try_broadcasting

        async def try_broadcasting(t, name):
            order.append('broadcast')
            return await real(t, name)
        alice.network.try_broadcasting = try_broadcasting

        def mark_sent():
            order.append('mark_sent')
            raise WalletStopped()  # the wallet stopped: the mark cannot be saved
        with self.assertRaises(WalletStopped):
            await alice.lnworker.finish_held_opening(chan, send=True, mark_sent=mark_sent)
        self.assertEqual(['mark_sent'], order)
        self.assertIsNone(await self.spender_of_within(prevouts[0], timeout=1))
        gate.decision.set_result('cancel')
        await asyncio.gather(task, return_exceptions=True)

    async def test_a_seen_funding_tx_is_never_cancelled(self):  # fix round 1 P4: the guard of the cancel
        alice, peer, gate, task, chan, tx, prevouts, log = await self.held_opening()
        txid = chan.funding_outpoint.txid
        await self.broadcast(tx)  # the server (and so the wallet) has seen the funding tx
        self.assertNotEqual(TX_HEIGHT_LOCAL, alice.adb.get_tx_height(txid).height())
        with self.assertRaises(Exception):
            await alice.lnworker.finish_held_opening(chan, send=False)
        self.assertIn(chan.channel_id, alice.lnworker.channels)
        self.assertIsNotNone(alice.adb.db.get_transaction(txid))
        gate.decision.set_result('send')
        await asyncio.gather(task, return_exceptions=True)

    async def test_the_send_is_refused_before_anything_is_written(self):  # Ц10 (V10) — edit F3
        alice, peer, gate, task, chan, tx, prevouts, log = await self.held_opening()
        lw = alice.lnworker
        txid = chan.funding_outpoint.txid
        other = '33' * 32
        refusals = {}
        marks = []
        for name, patch in (
                ('an input spent by another tx', mock.patch.object(alice.db, 'get_spent_outpoint',
                                                                   lambda h, n: other)),
                ('the tx is not complete', mock.patch.object(
                    alice.db, 'get_transaction', lambda h: types.SimpleNamespace(is_complete=lambda: False, txid=lambda: txid))),
                ('another tx under the txid', mock.patch.object(
                    alice.db, 'get_transaction', lambda h: types.SimpleNamespace(is_complete=lambda: True, txid=lambda: other))),
                ('no longer OPENING', mock.patch.object(chan, 'get_state', lambda: ChannelState.FORCE_CLOSING))):
            with patch:
                refusals[name] = await lw.finish_held_opening(chan, send=True, mark_sent=lambda: marks.append(name))
        self.assertEqual({k: False for k in refusals}, refusals)
        self.assertEqual([], marks)
        self.assertIsNone(await self.spender_of_within(prevouts[0], timeout=1))
        gate.decision.set_result('cancel')
        await asyncio.wait_for(task, 10)
