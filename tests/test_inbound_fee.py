"""Platurum (BR-698 + BR-699, track inbound-fee, plan v2, edits F1-F5 of its check, fix rounds 1, 2): what a node takes for
the way IN.

A channel_update may carry, after its fields, the TLV record 55555 of eight bytes: two signed 32-bit numbers, a base in
msat and a rate in millionths, charged by the node that made the update for an htlc that ARRIVES over that channel.

- TestInboundFeePayment: the real pay loop of LNWallet with peers in memory (the harness of test_lnpeer.py). alice's map of
  the network is made of signed raw updates. Every node on the way is wrapped: before it forwards it demands its outgoing
  fee plus what IT takes for the way in (self.takes, or what it announces), counted here with fractions and a rounding of
  its own, and refuses with FEE_INSUFFICIENT and its true update for the channel out. The product's own forwarding knows no
  inbound fee, so for a discount the wrapper sets the outgoing fee aside while the product forwards.
- TestInboundFeeSearch: path finding over a small graph of raw updates.
- TestInboundFeeRecord: reading the record, the database.

Amounts in msat, worked out by hand in each docstring: O is the outgoing fee, I the inbound one, F what is forwarded."""
import asyncio
import copy
import faulthandler
import math
import os
import sys
import time
from fractions import Fraction
from types import SimpleNamespace

from electrum_ecc import ECPrivkey
import electrum_ecc as ecc

from electrum import constants, util
from electrum.channel_db import ChannelDB, Policy, UpdateStatus
from electrum.crypto import sha256d
from electrum.lnmsg import decode_msg, encode_msg
from electrum.lnonion import (OnionFailureCode, OnionRoutingFailure, calc_hops_data_for_payment,
                              calc_hops_data_for_blinded_payment)
from electrum.lnrouter import LNPathFinder, PathEdge, RefusedWaysIn, RouteEdge, is_route_within_budget
from electrum.lnutil import (HtlcLog, LnFeatures, PaymentFeeBudget, ShortChannelID, SENT)
from electrum.lnworker import NoPathFound, PaySession, _htlc_fee_msat, _route_fee_msat
from electrum.mpp_split import SplitConfig, SplitConfigRating
from electrum.simple_config import SimpleConfig
from electrum.util import OldTaskGroup, bfh

from . import ElectrumTestCase
from . import test_lnpeer
from . import test_bolt12_pay as bolt12  # (the module, not its classes: pytest would collect those here again)
from .lnhelpers import low_fee_channel, depleted_channel

FORWARDS = {SimpleConfig.EXPERIMENTAL_LN_FORWARD_PAYMENTS: True}
T_FEE_BUDGET = 'Fee budget exceeded'
OWNER_AMOUNT = 241_543_000
REFUSED, OK, DRY = 'FEE_INSUFFICIENT', 'ok', 'TEMPORARY_CHANNEL_FAILURE'
NO_UPDATE = bytes(2)


class Done(Exception): pass


def record(base: int, ppm: int) -> bytes:
    return bfh('fdd90308') + base.to_bytes(4, 'big', signed=True) + ppm.to_bytes(4, 'big', signed=True)


def signed_update(raw: bytes, *, privkey: bytes, tail: bytes = b'', **changed) -> bytes:
    """the channel_update with other fields and bytes after them, signed by privkey"""
    name, fields = decode_msg(raw)
    unsigned = encode_msg(name, **{**fields, **changed}) + tail
    sig = ECPrivkey(privkey).ecdsa_sign(sha256d(unsigned[2 + 64:]), sigencode=ecc.ecdsa_sig64_from_r_and_s)
    return unsigned[:2] + sig + unsigned[2 + 64:]


def payload_of(raw: bytes) -> dict:
    payload = decode_msg(raw)[1]
    payload['raw'] = raw
    return payload


def _chan(base: int = 0, ppm: int = 0, **kwargs) -> dict:
    """a channel both ends of which have funds; base, ppm: the outgoing fee of the end that is named first"""
    return {**low_fee_channel, 'local_base_fee_msat': base, 'local_fee_rate_millionths': ppm,
            'remote_base_fee_msat': 0, 'remote_fee_rate_millionths': 0, **kwargs}


def _graph(**nodes) -> dict:
    """{node: {next node: channel}}; every node but alice forwards"""
    g = {}
    for name, channels in nodes.items():
        g[name] = {'channels': {b: (c if isinstance(c, list) else [c]) for b, c in channels.items()}}
        if name != 'alice':
            g[name]['config'] = FORWARDS
    return g


class _HardLimit(ElectrumTestCase):
    """A cell that never ends (a loop in path finding runs in a thread, nothing interrupts it) would hold the test queue:
    after HARD_LIMIT seconds the whole test process ends, telling where it was. A cell here takes a few seconds."""
    HARD_LIMIT = 900

    def setUp(self):
        faulthandler.dump_traceback_later(self.HARD_LIMIT, exit=True, file=sys.__stderr__)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)
        super().setUp()


class TestInboundFeePayment(_HardLimit, test_lnpeer.TestPeer):

    # -- the harness --

    def _setup(self, graph, *, announced: dict = None, private=()):
        """announced: {(node, the node an htlc comes from): (base, ppm)}: the record in the node's update for that channel.
        private: pairs of nodes whose channel alice's map does not have"""
        self.graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(graph))
        self.alice = self.graph.workers['alice']
        self.name_of = {w.node_keypair.pubkey: name for name, w in self.graph.workers.items()}
        self.key_of = {name: key for key, name in self.name_of.items()}
        self.announced = dict(announced or {})
        self.takes = dict(self.announced)  # what the nodes really charge for the way in
        self.extra = {}  # (node, the next node) -> msat it wants on top of what it announces for that way out
        self.rounding = math.ceil
        self.false_update = {}  # node -> the raw update it sends with a refusal instead of its own (NO_UPDATE: none)
        self.kept = []  # (node, from, to, what the node got) of every htlc forwarded, in order
        self.sessions, self.inflight, self.before_round = [], [], {}
        self.started = int(time.time())
        self.reasons = {}

        def on_failed(*args):
            wallet, key, reason = args[-3:]
            if wallet is self.alice.wallet:
                self.reasons[key] = reason
        self._on_failed = on_failed  # (callbacks are held weakly)
        util.register_callback(on_failed, ['payment_failed'])
        self.addCleanup(util.unregister_callback, on_failed)
        for (a, b), chans in self.graph.channels.items():
            if a > b or 'alice' in (a, b) or (a, b) in private or (b, a) in private:
                continue
            for i, chan in enumerate(chans):
                ann = decode_msg(chan.construct_channel_announcement_without_sigs()[0])[1]
                self.alice.channel_db.add_channel_announcements(ann, trusted=True)
                self.assertEqual(UpdateStatus.GOOD, self._announce(a, b, i=i))
                self.assertEqual(UpdateStatus.GOOD, self._announce(b, a, i=i))
        for name, worker in self.graph.workers.items():
            if name != 'alice':
                self._wrap_node(name, worker)
        orig_routes, orig_pay = self.alice.create_routes_for_payment, self.alice.pay_to_route

        def create_routes_for_payment(*, paysession, **kwargs):
            if paysession not in self.sessions:
                self.sessions.append(paysession)
            self.rounds += 1
            self.before_round.get(self.rounds, lambda: None)()
            return orig_routes(paysession=paysession, **kwargs)

        async def pay_to_route(*, paysession, **kwargs):
            await orig_pay(paysession=paysession, **kwargs)
            self.inflight.append(paysession.fee_msat_inflight)
        self.alice.create_routes_for_payment = create_routes_for_payment
        self.alice.pay_to_route = pay_to_route

    def _raw(self, node: str, other: str, *, i: int = 0, age: int = 1000, tail: bytes = None, **changed) -> bytes:
        """the update of `node` for its channel with `other`, with the record it announces for the way in from there"""
        if tail is None:
            tail = record(*self.announced[(node, other)]) if (node, other) in self.announced else b''
        return signed_update(
            self.graph.channels[(node, other)][i].get_outgoing_gossip_channel_update(),
            privkey=self.graph.workers[node].node_keypair.privkey, tail=tail, timestamp=self.started - age, **changed)

    def _announce(self, node: str, other: str, **kwargs) -> UpdateStatus:
        return self.alice.channel_db.add_channel_update(payload_of(self._raw(node, other, **kwargs)), verify=True)

    def _wrap_node(self, name: str, worker):
        orig = worker._maybe_forward_htlc

        async def _maybe_forward_htlc(*, incoming_chan, htlc, processed_onion):
            amount = processed_onion.amt_to_forward
            chan = worker.get_channel_by_short_id(processed_onion.next_chan_scid)
            before, after = self.name_of[incoming_chan.node_id], self.name_of[chan.node_id]
            base, ppm = chan.forwarding_fee_base_msat, chan.forwarding_fee_proportional_millionths
            outgoing = base + amount * ppm // 10**6
            in_base, in_ppm = self.takes.get((name, before), (0, 0))
            wanted = max(0, outgoing + in_base + self.rounding(Fraction((amount + outgoing) * in_ppm, 10**6)))
            wanted += self.extra.get((name, after), 0)
            got = htlc.amount_msat - amount
            if got < wanted:
                upd = (self.false_update.get(name) or chan.get_outgoing_gossip_channel_update(scid=chan.short_channel_id))[2:]
                raise OnionRoutingFailure(
                    code=OnionFailureCode.FEE_INSUFFICIENT,
                    data=amount.to_bytes(8, 'big') + len(upd).to_bytes(2, 'big') + upd)
            if got < outgoing:
                chan.forwarding_fee_base_msat = chan.forwarding_fee_proportional_millionths = 0
            try:
                next_htlc = await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
            finally:
                chan.forwarding_fee_base_msat, chan.forwarding_fee_proportional_millionths = base, ppm
            self.kept.append((name, before, after, got))
            return next_htlc
        worker._maybe_forward_htlc = _maybe_forward_htlc

    async def _run(self, scenario):
        async def f():
            async with OldTaskGroup() as group:
                for peer in self.graph.peers.values():
                    await group.spawn(peer._message_loop())
                    await group.spawn(peer.htlc_switch())
                for peer in self.graph.peers.values():
                    await peer.initialized
                async with util.async_timeout(60):
                    await scenario()
        with self.assertRaises(Done):
            await f()

    async def _tell_alice(self, *nodes):
        """the peers of alice send her their update for their channel with her, with its record, as a peer does; hers for
        the channel is what alice keeps (Channel.set_remote_update), after the plain one of the harness has come"""
        for node in nodes:
            for i, chan in enumerate(self.graph.channels[('alice', node)]):
                async with util.async_timeout(5):
                    while chan.get_remote_update() is None:
                        await asyncio.sleep(0.01)
                chan.set_remote_update(payload_of(self._raw(node, 'alice', i=i)))

    async def _pay(self, amount: int, *, attempts: int, to: str = 'r', told_by=(), full_path=None, hints=False) -> list:
        """alice pays `to`: [(the path, 'ok' or the failure)] of the attempts"""
        self.rounds, self.kept = 0, []
        await self._tell_alice(*told_by)
        lnaddr, invoice = self.prepare_invoice(self.graph.workers[to], amount_msat=amount, include_routing_hints=hints)
        self.payment_hash = lnaddr.paymenthash
        self.paid, self.log = await self.alice.pay_invoice(invoice, attempts=attempts, full_path=full_path)
        result = [('-'.join(['alice'] + [self.name_of[e.end_node] for e in h.route]),
                   OK if h.success else h.failure_msg.code_name()) for h in self.log]
        print(f'{self.id()}: paid={self.paid} attempts={result} kept={self.kept}')
        return result

    async def _pay_once(self, graph, amount: int, *, attempts: int = 5, announced=None, private=(), prepare=None, **kwargs):
        self._setup(graph, announced=announced, private=private)
        if prepare:
            prepare()

        async def scenario():
            self.result = await self._pay(amount, attempts=attempts, **kwargs)
            if self.paid:
                self.history_fee = await self._history_fee()
            else:
                self.reason = await self._reason()
            raise Done()
        await self._run(scenario)
        return self.result

    async def _pay_in_a_row(self, graph, *payments: dict, announced: dict, takes: dict = None, private=(), prepare=None) -> list:
        """payments of 100 000 000 one after another: [(the attempts, the fee in the history)], None for one that failed.
        announced is what alice's map says, takes what the nodes really charge (nothing). payments: arguments of _pay, and
        `before`, called first."""
        self._setup(graph, announced=announced, private=private)
        self.takes = dict(takes or {})
        if prepare:
            prepare()
        done = []

        async def scenario():
            for payment in payments:
                kwargs = {'attempts': 5, **payment}
                kwargs.pop('before', lambda: None)()
                attempts = await self._pay(100_000_000, **kwargs)
                done.append((attempts, await self._history_fee() if self.paid else None))
            raise Done()
        await self._run(scenario)
        return done

    def _path(self, *names) -> list:
        """a path for the caller to give"""
        return [PathEdge(start_node=self.key_of[a], end_node=self.key_of[b], short_channel_id=self._scid(a, b))
                for a, b in zip(names, names[1:])]

    def _split_in_two(self, *parts):
        """r takes parts, and alice splits 100 000 000 into these: (the node of her channel, the amount)"""
        self.graph.workers['r'].features |= LnFeatures.BASIC_MPP_OPT
        self.graph.workers['r'].MPP_EXPIRY = 30
        orig = self.alice.suggest_payment_splits

        def suggest_payment_splits(*, amount_msat, **kwargs):
            if amount_msat != 100_000_000:
                return orig(amount_msat=amount_msat, **kwargs)
            config = SplitConfig()
            for name, part_msat in parts:
                chan = self.graph.channels[('alice', name)][0]
                config.setdefault((chan.channel_id, chan.node_id), []).append(part_msat)
            return [SplitConfigRating(config=config, rating=0)]
        self.alice.suggest_payment_splits = suggest_payment_splits

    def _budget(self, msat: int):
        self.alice.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 0
        self.alice.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = msat

    async def _history_fee(self) -> int:
        """the fee the payments list shows"""
        async with util.async_timeout(5):
            while not (plist := self.alice.get_payments(status='settled', direction=SENT).get(self.payment_hash)):
                await asyncio.sleep(0.01)
        info = self.alice.get_payment_info(self.payment_hash, direction=SENT)
        return self.alice.get_payment_value(info, plist)[2]

    def _scid(self, a: str, b: str) -> ShortChannelID:
        return self.graph.channels[(a, b)][0].short_channel_id

    def _banned(self) -> set:
        """the pairs of nodes whose channel path finding avoids for an hour"""
        banned = self.alice.network.path_finder._edge_blacklist
        return {frozenset(pair) for pair, chans in self.graph.channels.items() if chans[0].short_channel_id in banned}

    async def _reason(self) -> str:
        """what alice is told the payment failed for"""
        async with util.async_timeout(5):
            while self.payment_hash.hex() not in self.reasons:
                await asyncio.sleep(0.01)
        return self.reasons[self.payment_hash.hex()]

    # -- BR-698: the fee --

    async def test_c1_the_first_part_pays_the_way_in(self):
        """C1 (acceptance 1): alice -> h -> p -> r, h free, p 0 for the way out and 1600 ppm for the way in from h;
        100 000 000 msat. I = 100 000 000 * 1600 / 10^6 = 160 000. Expected: paid by the first part, p keeps 160 000, the
        fees counted in flight and the fee in the history are 160 000. The same with p's record left out: refused."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan()}, r={})
        attempts = await self._pay_once(graph, 100_000_000, announced={('p', 'h'): (0, 1600)}, attempts=1)
        self.assertEqual([('alice-h-p-r', OK)], attempts)
        self.assertEqual([('h', 'alice', 'p', 0), ('p', 'h', 'r', 160_000)], self.kept)
        self.assertEqual([160_000], self.inflight)
        self.assertEqual(160_000, self.history_fee)

    async def test_c1_without_the_record_the_node_refuses(self):
        """C1, the other half: the node of the cell above does check the way in."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan()}, r={})
        attempts = await self._pay_once(
            graph, 100_000_000, attempts=1, prepare=lambda: self.takes.update({('p', 'h'): (0, 1600)}))
        self.assertEqual([('alice-h-p-r', REFUSED)], attempts)
        self.assertEqual([('h', 'alice', 'p', 0)], self.kept)

    async def test_c2_enough_however_the_node_rounds(self):
        """C2: 241 543 000 * 1600 / 10^6 = 386 468.8. Expected: 386 469 paid, accepted by a node that rounds down, up, or
        toward zero; and with a discount, O = 1 000 000 and -1600 ppm: (241 543 000 + 1 000 000) * 1600 / 10^6 =
        388 068.8, given back 388 068, p keeps 611 932, accepted by the same three."""
        for rounding in (math.floor, math.ceil, math.trunc):
            for out, ppm, kept in ((0, 1600, 386_469), (1_000_000, -1600, 611_932)):
                with self.subTest(rounding=rounding.__name__, ppm=ppm):
                    graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(out)}, r={})
                    attempts = await self._pay_once(
                        graph, OWNER_AMOUNT, announced={('p', 'h'): (0, ppm)}, attempts=1,
                        prepare=lambda: setattr(self, 'rounding', rounding))
                    self.assertEqual([('alice-h-p-r', OK)], attempts)
                    self.assertEqual(('p', 'h', 'r', kept), self.kept[-1])

    async def test_c2a_the_way_in_is_counted_on_the_amount_with_the_outgoing_fee(self):
        """C2a: p 1000 + 200 ppm out, 1600 ppm in. O = 1000 + 48 308 = 49 308 (241 543 000 * 200 / 10^6 = 48 308.6);
        I = 241 592 308 * 1600 / 10^6 = 386 547.7 -> 386 548. Expected: p keeps 435 856. (On F alone I would be 386 469,
        together 435 777: refused.)"""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(1000, 200)}, r={})
        attempts = await self._pay_once(graph, OWNER_AMOUNT, announced={('p', 'h'): (0, 1600)}, attempts=1)
        self.assertEqual([('alice-h-p-r', OK)], attempts)
        self.assertEqual(('p', 'h', 'r', 435_856), self.kept[-1])
        self.assertEqual(435_856, self.history_fee)

    async def test_c2b_two_nodes_and_our_own_channel(self):
        """C2b (acceptance 1, 6): C2a, and h 1000 + 100 ppm out, 500 ppm in on alice's channel, told by h to alice. h
        forwards 241 978 856: O = 1000 + 24 197 = 25 197; I = 242 004 053 * 500 / 10^6 = 121 002.03 -> 121 003; h keeps
        146 200. Expected: the whole fee 435 856 + 146 200 = 582 056."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan(1000, 100)}, p={'r': _chan(1000, 200)}, r={})
        attempts = await self._pay_once(
            graph, OWNER_AMOUNT, announced={('p', 'h'): (0, 1600), ('h', 'alice'): (0, 500)}, attempts=1, told_by=['h'])
        self.assertEqual([('alice-h-p-r', OK)], attempts)
        self.assertEqual([('h', 'alice', 'p', 146_200), ('p', 'h', 'r', 435_856)], self.kept)
        self.assertEqual(582_056, self.history_fee)
        self.assertEqual([582_056], self.inflight)

    async def test_c3_of_two_ways_the_one_that_is_cheaper_with_the_way_in(self):
        """C3 (acceptance 2; F3: with the roles swapped): h -> p1 -> r and h -> p2 -> r. One of them 100 000 out and 500 ppm
        in (100 100 000 * 500 / 10^6 = 50 050), the other 120 000 out: the other is taken, for 120 000. One of them 100 000
        out and -400 ppm in (40 040 back), the other 99 000 out: the first is taken, for 59 960. (By the outgoing fees
        alone it would be the wrong one each time.)"""
        for ppm, other_fee in ((500, 120_000), (-400, 99_000)):
            for special, other in (('p1', 'p2'), ('p2', 'p1')):
                with self.subTest(ppm=ppm, special=special):
                    graph = _graph(alice={'h': _chan()}, h={'p1': _chan(), 'p2': _chan()}, r={},
                                   **{special: {'r': _chan(100_000)}, other: {'r': _chan(other_fee)}})
                    attempts = await self._pay_once(graph, 100_000_000, announced={(special, 'h'): (0, ppm)}, attempts=1)
                    taken, kept = (other, 120_000) if ppm > 0 else (special, 59_960)
                    self.assertEqual([(f'alice-h-{taken}-r', OK)], attempts)
                    self.assertEqual((taken, 'h', 'r', kept), self.kept[-1])

    async def test_c3_the_discount_that_is_seen_late(self):
        """BR-709 (acceptance 1): as above, p1 100 000 out and 400 ppm back (59 960), p2 80 000 out. By the outgoing fees alone
        the search comes to h over p2 before it looks at p1. Expected: over p1, for 59 960, at the first attempt."""
        graph = _graph(alice={'h': _chan()}, h={'p1': _chan(), 'p2': _chan()}, p1={'r': _chan(100_000)}, p2={'r': _chan(80_000)}, r={})
        attempts = await self._pay_once(graph, 100_000_000, announced={('p1', 'h'): (0, -400)}, attempts=1)
        self.assertEqual([('alice-h-p1-r', OK)], attempts)
        self.assertEqual(59_960, self.history_fee)

    async def test_c3_a_discount_brings_the_payment_back_within_the_budget(self):
        """BR-709 (acceptance 2): both 100 000 out, p1 gives 400 ppm back: 59 960. Expected: with a budget of 59 960 it is paid
        for that; with 59 959 nothing is sent, and the payment ends as one over the fee budget."""
        graph = _graph(alice={'h': _chan()}, h={'p1': _chan(), 'p2': _chan()}, p1={'r': _chan(100_000)}, p2={'r': _chan(100_000)}, r={})
        attempts = await self._pay_once(
            graph, 100_000_000, announced={('p1', 'h'): (0, -400)}, prepare=lambda: self._budget(59_960))
        self.assertEqual([('alice-h-p1-r', OK)], attempts)
        self.assertEqual(59_960, self.history_fee)
        attempts = await self._pay_once(
            graph, 100_000_000, announced={('p1', 'h'): (0, -400)}, prepare=lambda: self._budget(59_959))
        self.assertEqual([], attempts)
        self.assertEqual(T_FEE_BUDGET, self.reason)

    async def test_c3_a_discount_beyond_the_fee_leaves_the_neighbour_its_own(self):
        """C3: h 5000 out, p 10 000 out and -500 ppm in (100 010 000 * 500 / 10^6 = 50 005 back). Expected: p gets 0, h
        its 5000 in full, the whole fee 5000. And without p's record: p 10 000, the whole fee 15 000."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan(5000)}, p={'r': _chan(10_000)}, r={})
        for announced, kept_by_p, fee in (({('p', 'h'): (0, -500)}, 0, 5000), ({}, 10_000, 15_000)):
            with self.subTest(announced=announced):
                await self._pay_once(graph, 100_000_000, announced=announced, attempts=1)
                self.assertIs(True, self.paid)
                self.assertEqual([('h', 'alice', 'p', 5000), ('p', 'h', 'r', kept_by_p)], self.kept)
                self.assertEqual(fee, self.history_fee)

    async def test_c3a_of_two_own_channels_the_one_whose_peer_takes_less(self):
        """C3a (acceptance 2, 6; F3: with the roles swapped): alice -> b -> r and alice -> c -> r, both 100 000 out; one of
        the peers takes 500 ppm (50 050) on alice's channel. Expected: the other, for 100 000."""
        graph = _graph(alice={'b': _chan(), 'c': _chan()}, b={'r': _chan(100_000)}, c={'r': _chan(100_000)}, r={})
        for special, other in (('b', 'c'), ('c', 'b')):
            with self.subTest(special=special):
                attempts = await self._pay_once(
                    graph, 100_000_000, announced={(special, 'alice'): (0, 500)}, attempts=1, told_by=['b', 'c'])
                self.assertEqual([(f'alice-{other}-r', OK)], attempts)
                self.assertEqual(100_000, self.history_fee)

    async def test_c5_the_budget_counts_the_way_in(self):
        """C5 (acceptance 3): C1's graph, the fee 160 000. Expected: with a budget of 159 999 nothing is sent and the
        payment ends as one over the fee budget; with 160 000 it is paid."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan()}, r={})

        def budget(msat):
            self.alice.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 0
            self.alice.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = msat
        attempts = await self._pay_once(
            graph, 100_000_000, announced={('p', 'h'): (0, 1600)}, prepare=lambda: budget(159_999))
        self.assertEqual([], attempts)
        self.assertEqual(T_FEE_BUDGET, self.reason)
        attempts = await self._pay_once(
            graph, 100_000_000, announced={('p', 'h'): (0, 1600)}, prepare=lambda: budget(160_000))
        self.assertEqual([('alice-h-p-r', OK)], attempts)

    async def test_c5_two_parts_share_the_budget_with_the_way_in(self):
        """C5 for two parts (fix round 1, A5): 60 000 000 over h -> p (500 ppm for the way in: 30 000) and 40 000 000 over
        g -> p (1600 ppm: 64 000). The larger part is routed first and leaves the budget less 30 000 to the other. Expected:
        with 93 999 nothing is sent, over the fee budget; with 94 000 both go. Then p refuses the one over g (it takes 10 000
        more there), whose 64 000 is free again: with the 40 000 000 sent again over h for 20 000, 50 000 are in flight."""
        graph = _graph(alice={'h': _chan(), 'g': _chan()}, h={'p': _chan()}, g={'p': _chan()}, p={'r': _chan()}, r={})
        for budget, expected, inflight in ((93_999, [], []),
                                           (94_000, [('alice-g-p-r', REFUSED), ('alice-h-p-r', OK)], [30_000, 94_000, 50_000])):
            with self.subTest(budget=budget):
                def prepare():
                    self._budget(budget)
                    self._split_in_two(('h', 60_000_000), ('g', 40_000_000))
                    self.takes[('p', 'g')] = (10_000, 1600)
                attempts = await self._pay_once(
                    graph, 100_000_000, announced={('p', 'h'): (0, 500), ('p', 'g'): (0, 1600)}, prepare=prepare)
                self.assertEqual(expected, attempts)
                self.assertEqual(inflight, self.inflight)
                if not expected:
                    self.assertEqual(T_FEE_BUDGET, self.reason)

    async def test_c6_an_absurd_record(self):
        """C6 (acceptance 4): a discount of 2^31 millionths, or of 2^31 msat, is not believed: p gets its 10 000 in full.
        A surcharge of 2^31 - 1 millionths or msat makes the way dear: the way past p is taken."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan(), 'q': _chan()},
                       p={'r': _chan(10_000)}, q={'r': _chan(50_000)}, r={})
        for absurd, path, fee in (((0, -2**31), 'alice-h-p-r', 10_000), ((-2**31, 0), 'alice-h-p-r', 10_000),
                                  ((0, 2**31 - 1), 'alice-h-q-r', 50_000), ((2**31 - 1, 0), 'alice-h-q-r', 50_000)):
            with self.subTest(absurd=absurd):
                attempts = await self._pay_once(
                    graph, 100_000_000, announced={('p', 'h'): absurd}, attempts=1, prepare=lambda: self.takes.clear())
                self.assertEqual([(path, OK)], attempts)
                self.assertEqual(fee, self.history_fee)

    # -- BR-699: the way in is to blame --

    async def test_c8_past_a_refused_way_in_at_the_second_attempt(self):
        """C8 (acceptance 5): h -> p, p -> x1, x2, x3 -> r, and h -> q -> r at 90 000. p takes 50 000 more for the way in
        than it says. Expected: refused once, then the way past p: paid at the second attempt; no channel is banned."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan(), 'q': _chan()},
                       p={'x1': _chan(1000), 'x2': _chan(2000), 'x3': _chan(3000)},
                       x1={'r': _chan()}, x2={'r': _chan()}, x3={'r': _chan()}, q={'r': _chan(90_000)}, r={})
        attempts = await self._pay_once(
            graph, 100_000_000, prepare=lambda: self.takes.update({('p', 'h'): (50_000, 0)}))
        self.assertEqual([('alice-h-p-x1-r', REFUSED), ('alice-h-q-r', OK)], attempts)
        self.assertEqual(set(), self._banned())

    async def test_c9a_a_real_price_change_is_retried_with_the_new_price(self):
        """C9a (acceptance 5): p raised its price for p -> r from 1000 to 7000 after alice heard of it. Expected: refused,
        then the same way for 7000; nothing remembered against the way in."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(1000)}, r={})

        def raise_price():
            self.graph.channels[('p', 'r')][0].forwarding_fee_base_msat = 7000
        attempts = await self._pay_once(graph, 100_000_000, prepare=raise_price)
        self.assertEqual([('alice-h-p-r', REFUSED), ('alice-h-p-r', OK)], attempts)
        self.assertEqual(7000, self.history_fee)
        self.assertEqual(set(), self.sessions[0]._refused_ways_in)

    async def test_c9b_the_only_way_in_ends_the_payment(self):
        """C9b: the only way on is over h -> p, where p takes 50 000 more than it says. Expected: one attempt, then the
        payment ends (the same refusal would come back)."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'x1': _chan(), 'x2': _chan()},
                       x1={'r': _chan()}, x2={'r': _chan()}, r={})
        attempts = await self._pay_once(
            graph, 100_000_000, prepare=lambda: self.takes.update({('p', 'h'): (50_000, 0)}))
        self.assertIs(False, self.paid)
        self.assertEqual([REFUSED], [failure for _path, failure in attempts])

    async def test_c9b_a_new_record_opens_the_way_again(self):
        """C9b: as above, but before the second round alice hears p's new record for h -> p, the 50 000 it takes. Expected:
        paid at the second attempt over the same way in, for 50 000."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan()}, r={})

        def prepare():
            self.takes.update({('p', 'h'): (50_000, 0)})
            self.before_round[2] = lambda: self.assertEqual(
                UpdateStatus.GOOD, self._announce('p', 'h', age=500, tail=record(50_000, 0)))
        attempts = await self._pay_once(graph, 100_000_000, prepare=prepare)
        self.assertEqual([('alice-h-p-r', REFUSED), ('alice-h-p-r', OK)], attempts)
        self.assertEqual(50_000, self.history_fee)

    async def test_c9b_the_memory_is_of_one_payment(self):
        """C9b: h -> p is refused in a first payment, the only way; p then takes what it says. Expected: a second payment
        goes over h -> p at its first attempt."""
        self._setup(_graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan()}, r={}))

        async def scenario():
            self.takes[('p', 'h')] = (50_000, 0)
            first = await self._pay(100_000_000, attempts=5)
            self.assertEqual([('alice-h-p-r', REFUSED)], first)
            self.takes.clear()
            second = await self._pay(100_000_000, attempts=5)
            self.assertEqual([('alice-h-p-r', OK)], second)
            raise Done()
        await self._run(scenario)

    async def test_c9c_our_only_channel_stays_when_our_peer_refuses(self):
        """C9c (E1): alice's one channel leads to bob, who wants 50 000 more than he says for the way out to x1 (1000), not
        for x2 (2000). Expected: his channel to x1 is banned, as before this track, and the second attempt over x2 pays."""
        graph = _graph(alice={'bob': _chan()}, bob={'x1': _chan(1000), 'x2': _chan(2000)},
                       x1={'r': _chan()}, x2={'r': _chan()}, r={})
        attempts = await self._pay_once(graph, 100_000_000, prepare=lambda: self.extra.update({('bob', 'x1'): 50_000}))
        self.assertEqual([('alice-bob-x1-r', REFUSED), ('alice-bob-x2-r', OK)], attempts)
        self.assertEqual({frozenset(('bob', 'x1'))}, self._banned())

    # alice reaches p over a (1000), b (2000), c (3000), or over a channel of her own
    WAYS_IN = _graph(alice={'a': _chan(), 'b': _chan(), 'c': _chan(), 'p': _chan()},
                     a={'p': _chan(1000)}, b={'p': _chan(2000)}, c={'p': _chan(3000)}, p={'r': _chan()}, r={})

    def _refuse_a_and_b(self):
        """p takes 50 000 more than it says on the ways in from a and b, nothing from c. alice's own channel to p comes
        first otherwise, so the person has frozen it for sending; before the third round they unfreeze it, or not"""
        self.takes.update({('p', 'a'): (50_000, 0), ('p', 'b'): (50_000, 0)})
        self.graph.channels[('alice', 'p')][0].set_frozen_for_sending(True)

    async def test_c9d_after_two_ways_in_no_third_remote_one(self):
        """C9d (E2): the own channel to p stays frozen. Expected: refused over a and over b, then the payment ends: c, over
        which p would forward, is not tried."""
        attempts = await self._pay_once(self.WAYS_IN, 100_000_000, prepare=self._refuse_a_and_b)
        self.assertEqual([('alice-a-p-r', REFUSED), ('alice-b-p-r', REFUSED)], attempts)
        self.assertIs(False, self.paid)

    async def test_c9d_after_two_ways_in_our_own_channel_still_leads_there(self):
        """C9d (E2): the own channel to p is unfrozen before the third round. Expected: it pays at the third attempt."""
        def prepare():
            self._refuse_a_and_b()
            self.before_round[3] = lambda: self.graph.channels[('alice', 'p')][0].set_frozen_for_sending(False)
        attempts = await self._pay_once(self.WAYS_IN, 100_000_000, prepare=prepare)
        self.assertEqual([('alice-a-p-r', REFUSED), ('alice-b-p-r', REFUSED), ('alice-p-r', OK)], attempts)

    async def test_c9d_a_new_record_lifts_the_limit(self):
        """C9d (E2, F4): the own channel stays frozen; before the third round alice hears p's new record for a -> p, the
        50 000 it takes. Expected: one refusal left that counts, so c (3000, the cheapest now) is tried and pays."""
        def prepare():
            self._refuse_a_and_b()
            self.before_round[3] = lambda: self.assertEqual(
                UpdateStatus.GOOD, self._announce('p', 'a', age=500, tail=record(50_000, 0)))
        attempts = await self._pay_once(self.WAYS_IN, 100_000_000, prepare=prepare)
        self.assertEqual([('alice-a-p-r', REFUSED), ('alice-b-p-r', REFUSED), ('alice-c-p-r', OK)], attempts)

    async def test_c9e_the_search_without_penalties_leaves_it_out_too(self):
        """C9e (E4): h -> p is refused; the only other way, over q, costs 50 000, the budget is 20 000. Expected: one
        attempt, then the payment ends as one over the fee budget (the way over p does not come back from the search that
        looks for the lowest fees)."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan(), 'q': _chan()}, p={'r': _chan(1000)}, q={'r': _chan(50_000)}, r={})

        def prepare():
            self.takes.update({('p', 'h'): (50_000, 0)})
            self.alice.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 0
            self.alice.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = 20_000
        attempts = await self._pay_once(graph, 100_000_000, prepare=prepare)
        self.assertEqual([('alice-h-p-r', REFUSED)], attempts)
        self.assertEqual(T_FEE_BUDGET, self.reason)

    async def test_c9f_an_update_that_is_not_the_nodes_own_word_leaves_todays_way(self):
        """C9f (E6, F2): p refuses, and the update it sends: has a broken signature; is the one of x1 for the same channel,
        which alice knows, signed by x1 and as dear as p's; is p's for another channel of p. Expected in each: nothing is
        remembered against the way in, p's channel to x1 is banned, the second attempt goes over x2."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, x1={'r': _chan()}, x2={'r': _chan()}, r={},
                       p={'x1': _chan(1000, remote_base_fee_msat=1000), 'x2': _chan(2000)})
        broken = lambda: (lambda raw: raw[:10] + bytes([raw[10] ^ 1]) + raw[11:])(self._raw('p', 'x1', age=0))
        for what, make in (('broken signature', broken), ('the other end', lambda: self._raw('x1', 'p')),
                           ('another channel', lambda: self._raw('p', 'x2'))):
            with self.subTest(update=what):
                def prepare():
                    self.false_update['p'] = make()
                    self.extra[('p', 'x1')] = 50_000
                attempts = await self._pay_once(graph, 100_000_000, prepare=prepare)
                self.assertEqual([('alice-h-p-x1-r', REFUSED), ('alice-h-p-x2-r', OK)], attempts)
                self.assertEqual({frozenset(('p', 'x1'))}, self._banned())
                self.assertEqual(set(), self.sessions[-1]._refused_ways_in)

    async def test_c9g_a_given_path_is_refused_as_before(self):
        """D5, «as today»: the caller gave the path, so nothing is searched. Expected: p's channel out is banned, nothing
        is remembered against the way in."""
        def prepare():
            self.takes.update({('p', 'h'): (50_000, 0)})
            path.extend(self._path('alice', 'h', 'p', 'r'))
        path = []
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan()}, r={})
        attempts = await self._pay_once(graph, 100_000_000, prepare=prepare, attempts=1, full_path=path)
        self.assertEqual([('alice-h-p-r', REFUSED)], attempts)
        self.assertEqual({frozenset(('p', 'r'))}, self._banned())
        self.assertEqual(set(), self.sessions[0]._refused_ways_in)

    async def test_c9h_a_payment_we_forward_remembers_no_way_in(self):
        """D5, «as today», for a payment alice forwards for others: p refuses it although its price for p -> x1 was paid.
        Expected: that channel is banned, nothing is remembered against the way in."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'x1': _chan(1000), 'x2': _chan(2000)},
                       x1={'r': _chan()}, x2={'r': _chan()}, r={})
        self._setup(graph)
        session = self._session_to_r()
        for expected in ('alice-h-p-x1-r', 'alice-h-p-x2-r'):
            route = await self._route_forwarded(session)
            self.assertEqual(expected, self._names(route))
            if expected == 'alice-h-p-x1-r':
                await self._refused_forwarded(session, route, 'p', 'x1')
        self.assertEqual({frozenset(('p', 'x1'))}, self._banned())
        self.assertEqual(set(), session._refused_ways_in)

    def _names(self, route) -> str:
        return '-'.join(['alice'] + [self.name_of[e.end_node] for e in route])

    def _session_to_r(self) -> PaySession:
        return PaySession(payment_hash=bytes(32), payment_secret=bytes(32), initial_trampoline_fee_level=0, invoice_features=0,
                          r_tags=[], min_final_cltv_delta=144, amount_to_pay=100_000_000, invoice_pubkey=self.key_of['r'],
                          uses_trampoline=False)

    async def _route_forwarded(self, session: PaySession) -> list:
        """the route of the one part of 100 000 000 to r, in a payment that alice forwards"""
        budget = PaymentFeeBudget.from_invoice_amount(invoice_amount_msat=100_000_000, config=self.alice.config)
        self.rounds = 0
        [(shi, _cltv, _onion)] = [r async for r in self.alice.create_routes_for_payment(
            amount_msat=100_000_000, paysession=session, budget=budget, we_are_forwarding=True,
            channels=list(self.alice.channels.values()))]
        return shi.route

    async def _refused_forwarded(self, session: PaySession, route: list, node: str, after: str):
        """`node`, the second one of the route, refuses the fee, with its update for its channel to `after`"""
        update = self._raw(node, after)[2:]
        await self.alice._process_htlc_log(
            paysession=session, is_forwarding_trampoline=False, is_forwarding=True,
            htlc_log=HtlcLog(success=False, amount_msat=100_000_000, route=route, sender_idx=1, failure_msg=OnionRoutingFailure(
                code=OnionFailureCode.FEE_INSUFFICIENT, data=bytes(8) + len(update).to_bytes(2, 'big') + update)))

    async def test_p1_a_raised_rate_is_retried_with_the_new_rate(self):
        """D5, a real change of price, in the RATE: p raised p -> r from 10 to 500 ppm. Expected: refused, then the same way
        for 50 000."""
        def raise_rate():
            self.graph.channels[('p', 'r')][0].forwarding_fee_proportional_millionths = 500
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(0, 10)}, r={})
        attempts = await self._pay_once(graph, 100_000_000, prepare=raise_rate)
        self.assertEqual([('alice-h-p-r', REFUSED), ('alice-h-p-r', OK)], attempts)
        self.assertEqual(50_000, self.history_fee)

    async def test_p2_a_lower_price_with_the_refusal_blames_the_way_in(self):
        """D5, «not above»: p lowered p -> x1 from 1000 to 400 and wants 50 000 for the way in that it does not announce; q is
        dearer (90 000). Expected: past p at the second attempt, no channel banned, and the new price is known."""
        def prepare():
            self.takes.update({('p', 'h'): (50_000, 0)})
            self.graph.channels[('p', 'x1')][0].forwarding_fee_base_msat = 400
        graph = _graph(alice={'h': _chan()}, h={'p': _chan(), 'q': _chan()}, p={'x1': _chan(1000), 'x2': _chan(2000)},
                       x1={'r': _chan()}, x2={'r': _chan()}, q={'r': _chan(90_000)}, r={})
        attempts = await self._pay_once(graph, 100_000_000, prepare=prepare)
        self.assertEqual([('alice-h-p-x1-r', REFUSED), ('alice-h-q-r', OK)], attempts)
        self.assertEqual(set(), self._banned())
        policy = self.alice.channel_db.get_policy_for_node(self._scid('p', 'x1'), self.key_of['p'])
        self.assertEqual(400, policy.fee_base_msat)

    async def test_p3_our_channel_has_to_hold_the_way_in(self):
        """§5: b takes 160 000 on alice's channel, which can send the amount and 100 000 more, not the 160 000. c is dearer
        (200 000) and roomy. Expected: over c at the first attempt."""
        graph = _graph(alice={'b': _chan(), 'c': _chan()}, b={'r': _chan()}, c={'r': _chan(200_000)}, r={})
        attempts = await self._pay_once(
            graph, 100_000_000, announced={('b', 'alice'): (0, 1600)}, told_by=['b', 'c'], attempts=1,
            prepare=lambda: self._our_channel_sends_at_most('b', 100_100_000))
        self.assertEqual([('alice-c-r', OK)], attempts)

    def _our_channel_sends_at_most(self, peer: str, limit_msat: int):
        chan = self.graph.channels[('alice', peer)][0]
        orig = chan.can_pay
        chan.can_pay = lambda amount, check_frozen=False: amount <= limit_msat and orig(amount, check_frozen=check_frozen)

    async def test_p5_two_parts_refused_together(self):
        """Two parts of 50 000 000, over h and over g, both into p, which takes 50 000 more on each way in than it says; the
        ways past p, over q, cost 90 000. Expected: both refused, both ways in remembered, then paid over q; no channel is
        banned."""
        graph = _graph(alice={'h': _chan(), 'g': _chan()}, h={'p': _chan(), 'q': _chan(90_000)},
                       g={'p': _chan(), 'q': _chan(90_000)}, p={'r': _chan()}, q={'r': _chan()}, r={})

        def prepare():
            self._split_in_two(('h', 50_000_000), ('g', 50_000_000))
            self.takes.update({('p', 'h'): (50_000, 0), ('p', 'g'): (50_000, 0)})
        attempts = await self._pay_once(graph, 100_000_000, prepare=prepare, attempts=12)
        self.assertIs(True, self.paid)
        self.assertEqual([REFUSED, REFUSED, OK], [result for _path, result in attempts])
        self.assertEqual({(self.key_of['p'], self._scid(n, 'p'), 0, 0) for n in 'hg'}, self.sessions[0]._refused_ways_in)
        self.assertEqual(set(), self._banned())

    async def test_p6_the_other_ways_out_of_the_node_are_not_made_dear(self):
        """D5, «update_outdated_policy is not called»: p refuses over h for the way in; g -> p is open and costs 3000, the
        detour of g 30 000. Expected: the second attempt goes over g -> p."""
        graph = _graph(alice={'h': _chan(), 'g': _chan()}, h={'p': _chan()}, g={'p': _chan(3000), 'q': _chan(30_000)},
                       p={'r': _chan(1000)}, q={'r': _chan()}, r={})
        attempts = await self._pay_once(graph, 100_000_000, prepare=lambda: self.takes.update({('p', 'h'): (50_000, 0)}))
        self.assertEqual([('alice-h-p-r', REFUSED), ('alice-g-p-r', OK)], attempts)

    async def test_p7_a_dry_channel_behind_a_node_does_not_close_the_way_into_it(self):
        """D5 is about FEE_INSUFFICIENT alone: h -> p is the only way to p; p -> x1 (1000) is dry, p -> x2 (2000) is not. p
        answers temporary_channel_failure with its true, unraised update. Expected: over h -> p again, to x2."""
        dry = {**depleted_channel, 'local_base_fee_msat': 1000, 'local_fee_rate_millionths': 0}
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'x1': dry, 'x2': _chan(2000)}, x1={'r': _chan()},
                       x2={'r': _chan()}, r={})
        attempts = await self._pay_once(graph, 100_000_000)
        self.assertEqual([('alice-h-p-x1-r', DRY), ('alice-h-p-x2-r', OK)], attempts)

    async def test_p9_a_refused_way_in_over_a_channel_of_the_invoice(self):
        """An invoice names h -> s -> r, both channels private; s takes 50 000 for the way in from h and tells nobody.
        Expected: refused once, then the payment ends (not the same way again and again); paid when s takes nothing."""
        graph = _graph(alice={'h': _chan()}, h={'s': _chan()}, s={'r': _chan(1000)}, r={})
        for takes, expected in ((0, [('alice-h-s-r', OK)]), (50_000, [('alice-h-s-r', REFUSED)])):
            with self.subTest(takes=takes):
                def prepare():
                    self.takes[('s', 'h')] = (takes, 0)
                    self._invoice_names(('h', 's', 0), ('s', 'r', 1000))
                attempts = await self._pay_once(
                    graph, 100_000_000, private=[('h', 's'), ('s', 'r')], prepare=prepare, hints=True)
                self.assertEqual(expected, attempts)

    def _invoice_names(self, *channels):
        """the invoices of r carry one route hint of these private channels: (from, to, the outgoing fee)"""
        self.graph.workers['r'].calc_routing_hints_for_invoice = lambda *_args, **_kwargs: [
            ('r', [(self.key_of[a], self._scid(a, b), base, 0, 144) for a, b, base in channels])]

    # -- fix round 1 (review B, 1): a discount that is given no more. In all of these p's way out costs O = 100 000 and its
    # record gives 500 ppm of 100 100 000 back, 50 050: alice first pays 49 950

    WITHDRAWN = {('p', 'h'): (0, -500)}
    REFUSED_THEN_IN_FULL = [('alice-h-p-r', REFUSED), ('alice-h-p-r', OK)], 100_000

    async def test_d1_a_discount_no_longer_given_costs_one_attempt(self):
        """s1: h -> p -> r is the only way. Expected: refused, then the same way for the 100 000 in full, no way in
        remembered, no channel banned; the person pays again: at the first attempt. Then alice hears a newer update of p that
        says the same as the old one, and p gives it: it is believed again, 49 950. What the graph stores never changed."""
        record_of_p = lambda: self.alice.channel_db.get_node_policies()[(self.key_of['p'], self._scid('h', 'p'))]

        def renewed():
            self.assertEqual((0, -500), record_of_p()[-2:])
            self.takes.update(self.WITHDRAWN)
            self.assertEqual(UpdateStatus.UNCHANGED, self._announce('p', 'h', age=500))
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(100_000)}, r={})
        done = await self._pay_in_a_row(graph, {}, {}, dict(before=renewed), announced=self.WITHDRAWN)
        self.assertEqual([self.REFUSED_THEN_IN_FULL, ([('alice-h-p-r', OK)], 100_000), ([('alice-h-p-r', OK)], 49_950)], done)
        self.assertEqual(set(), self._banned())
        self.assertEqual([set()] * 3, [session._refused_ways_in for session in self.sessions])

    async def test_d2_a_discount_made_smaller(self):
        """s2: p gives 300 ppm now, not 500. Expected: as if it gave none (it does not say what it gives)."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(100_000)}, r={})
        done = await self._pay_in_a_row(graph, {}, announced=self.WITHDRAWN, takes={('p', 'h'): (0, -300)})
        self.assertEqual([self.REFUSED_THEN_IN_FULL], done)

    async def test_d3_our_peer_no_longer_gives_its_discount(self):
        """s3: bob is alice's only peer and gave 500 ppm back on her channel; bob -> x1, x2, x3 -> r cost 100 000, 110 000,
        120 000, and x3 leads to r2 too. Expected: refused, then paid over x1 in full, no exit of bob banned; r2 paid at the
        first attempt. What alice's wallet file keeps of bob's update is as it was. A newer one of bob is believed again."""
        graph = _graph(alice={'bob': _chan()}, bob={'x1': _chan(100_000), 'x2': _chan(110_000), 'x3': _chan(120_000)},
                       x1={'r': _chan()}, x2={'r': _chan()}, x3={'r': _chan(remote_base_fee_msat=50_000), 'r2': _chan()},
                       r={}, r2={})  # (r -> x3 costs: no way to r2 over x1 and r)
        discount = {('bob', 'alice'): (0, -500)}

        def renewed():
            chan = self.graph.channels[('alice', 'bob')][0]
            self.assertEqual(self._raw('bob', 'alice').hex(), chan.storage['remote_update'])
            self.assertEqual(set(), self._banned())
            self.takes.update(discount)
            chan.set_remote_update(payload_of(self._raw('bob', 'alice', age=500)))
        done = await self._pay_in_a_row(
            graph, dict(told_by=['bob']), dict(to='r2'), dict(before=renewed), announced=discount)
        self.assertEqual([([('alice-bob-x1-r', REFUSED), ('alice-bob-x1-r', OK)], 100_000),
                          ([('alice-bob-x3-r2', OK)], 120_000), ([('alice-bob-x1-r', OK)], 49_950)], done)

    async def test_d4_the_node_of_a_route_hint(self):
        """s4: r is behind a private channel with p, which its invoice names. Expected: as in d1."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(100_000)}, r={})
        done = await self._pay_in_a_row(graph, dict(hints=True), announced=self.WITHDRAWN, private=[('p', 'r')],
                                        prepare=lambda: self._invoice_names(('p', 'r', 100_000)))
        self.assertEqual([self.REFUSED_THEN_IN_FULL], done)

    async def test_d5_each_way_in_has_its_own_record(self):
        """s5: a, b, c -> p for 1000, 2000, 3000; p gave 500 ppm back from a and from b. Expected: refused over a, refused
        over b (51 950 against 101 000 over a), then paid over a for 101 000."""
        graph = _graph(alice={'a': _chan(), 'b': _chan(), 'c': _chan()}, a={'p': _chan(1000)}, b={'p': _chan(2000)},
                       c={'p': _chan(3000)}, p={'r': _chan(100_000)}, r={})
        done = await self._pay_in_a_row(graph, {}, announced={('p', 'a'): (0, -500), ('p', 'b'): (0, -500)})
        self.assertEqual([([('alice-a-p-r', REFUSED), ('alice-b-p-r', REFUSED), ('alice-a-p-r', OK)], 101_000)], done)

    async def test_d6_a_dearer_detour_is_not_taken_instead(self):
        """s6: as d1 with h -> q -> r for 110 000. Expected: as in d1: p -> r is not made dear by the refusal either."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan(), 'q': _chan()}, p={'r': _chan(100_000)},
                       q={'r': _chan(110_000)}, r={})
        done = await self._pay_in_a_row(graph, {}, announced=self.WITHDRAWN)
        self.assertEqual([self.REFUSED_THEN_IN_FULL], done)

    async def test_d7_the_amounts_tell_a_discount_not_a_sign_in_the_record(self):
        """-60 000 msat and +500 ppm is a discount for this amount (50 050 - 60 000 = -9950): refused, then in full. -1 msat
        and +1000 ppm is a surcharge (100 099), and p wants 250 000: the way in is refused, as in c9b, one attempt."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(100_000)}, r={})
        for mixed, takes, expected, remembered in (
                ((-60_000, 500), {}, self.REFUSED_THEN_IN_FULL, []),
                ((-1, 1000), {('p', 'h'): (250_000, 0)}, ([('alice-h-p-r', REFUSED)], None), [(-1, 1000)])):
            with self.subTest(record=mixed):
                done = await self._pay_in_a_row(graph, {}, announced={('p', 'h'): mixed}, takes=takes)
                self.assertEqual([expected], done)
                self.assertEqual({(self.key_of['p'], self._scid('h', 'p'), *price) for price in remembered},
                                 self.sessions[-1]._refused_ways_in)

    async def test_d8_the_outgoing_fee_in_full_is_refused_too(self):
        """The payment ends. p, behind h, takes 50 000 on top of its 100 000: refused less the discount, refused in full, then
        the way in is remembered, as c9b does. bob, alice's peer, takes that on the way out to x1 only: his channel to x1 is
        banned after the second refusal, as in c9c, and x2 pays."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(100_000)}, r={})
        done = await self._pay_in_a_row(graph, {}, announced=self.WITHDRAWN, takes={('p', 'h'): (50_000, 0)})
        self.assertEqual([([('alice-h-p-r', REFUSED), ('alice-h-p-r', REFUSED)], None)], done)
        self.assertEqual({(self.key_of['p'], self._scid('h', 'p'), 0, 0)}, self.sessions[0]._refused_ways_in)
        self.assertEqual(set(), self._banned())
        graph = _graph(alice={'bob': _chan()}, bob={'x1': _chan(100_000), 'x2': _chan(110_000)}, x1={'r': _chan()},
                       x2={'r': _chan()}, r={})
        done = await self._pay_in_a_row(graph, dict(told_by=['bob']), announced={('bob', 'alice'): (0, -500)},
                                        prepare=lambda: self.extra.update({('bob', 'x1'): 50_000}))
        self.assertEqual([([('alice-bob-x1-r', REFUSED), ('alice-bob-x1-r', REFUSED), ('alice-bob-x2-r', OK)], 110_000)], done)
        self.assertEqual({frozenset(('bob', 'x1'))}, self._banned())

    async def test_d9_two_parts_over_the_same_way_in(self):
        """Both parts of 50 000 000 go over h -> p, 100 000 less 500 ppm of 50 100 000 each: 74 950. Expected: both refused, the
        second refusal, about a record no longer believed, blames nothing; then both in full; the log says it once."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(100_000)}, r={})
        with self.assertLogs('electrum', level='INFO') as logs:
            [(attempts, fee)] = await self._pay_in_a_row(
                graph, {}, announced=self.WITHDRAWN,
                prepare=lambda: self._split_in_two(('h', 50_000_000), ('h', 50_000_000)))
        self.assertEqual([('alice-h-p-r', REFUSED), ('alice-h-p-r', REFUSED), ('alice-h-p-r', OK)], attempts)
        self.assertEqual([74_950, 149_900], self.inflight[:2])
        self.assertEqual(200_000, fee)
        self.assertEqual(set(), self.sessions[0]._refused_ways_in)
        self.assertEqual(set(), self._banned())
        [line] = [line for line in logs.output if 'is not believed until' in line]
        for part in (self.key_of['p'].hex(), str(self._scid('h', 'p')), ' 0+-500ppm '):
            self.assertIn(part, line)

    async def test_d10_a_given_path(self):
        """The caller gives the path, one attempt a press. Expected: the first press is refused and bans nothing, the second
        pays in full."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(100_000)}, r={})
        path = []
        press = dict(full_path=path, attempts=1)
        done = await self._pay_in_a_row(graph, press, press, announced=self.WITHDRAWN,
                                        prepare=lambda: path.extend(self._path('alice', 'h', 'p', 'r')))
        self.assertEqual([([('alice-h-p-r', REFUSED)], None), ([('alice-h-p-r', OK)], 100_000)], done)
        self.assertEqual(set(), self._banned())

    async def test_d11_a_refusal_that_states_no_price(self):
        """The channel_update of a refusal is optional. p sends none. Expected: with a discount taken off, as in d1; without
        one, as before this track: p's channel out is banned, the next one pays."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'x1': _chan(100_000), 'x2': _chan(110_000)},
                       x1={'r': _chan()}, x2={'r': _chan()}, r={})
        for announced, second, fee, banned in ((self.WITHDRAWN, 'alice-h-p-x1-r', 100_000, set()),
                                               ({}, 'alice-h-p-x2-r', 110_000, {frozenset(('p', 'x1'))})):
            with self.subTest(announced=announced):
                def prepare():
                    self.false_update['p'] = NO_UPDATE
                    self.extra.update({} if announced else {('p', 'x1'): 50_000})
                done = await self._pay_in_a_row(graph, {}, announced=announced, prepare=prepare)
                self.assertEqual([([('alice-h-p-x1-r', REFUSED), (second, OK)], fee)], done)
                self.assertEqual(banned, self._banned())

    async def test_d12_a_raised_price_does_not_cost_the_discount(self):
        """p raised p -> r from 100 000 to 150 000 and gives its 500 ppm as before. Expected: refused, then 500 ppm of
        100 150 000 (50 075) less than the new price: 99 925."""
        def raise_price():
            self.graph.channels[('p', 'r')][0].forwarding_fee_base_msat = 150_000
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(100_000)}, r={})
        done = await self._pay_in_a_row(
            graph, {}, announced=self.WITHDRAWN, takes=self.WITHDRAWN, prepare=raise_price)
        self.assertEqual([([('alice-h-p-r', REFUSED), ('alice-h-p-r', OK)], 99_925)], done)

    async def test_d13_a_payment_we_forward(self):
        """The memory is the graph's: a payment alice forwards for others goes on over the same way in full too."""
        self._setup(_graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(100_000)}, r={}), announced=self.WITHDRAWN)
        session = self._session_to_r()
        route = await self._route_forwarded(session)
        self.assertEqual(('alice-h-p-r', 49_950), (self._names(route), _route_fee_msat(route, 100_000_000)))
        await self._refused_forwarded(session, route, 'p', 'r')
        self.assertEqual(set(), self._banned())
        route = await self._route_forwarded(session)
        self.assertEqual(('alice-h-p-r', 100_000), (self._names(route), _route_fee_msat(route, 100_000_000)))

    # -- fix round 2 (re-review A, 1): a node that took its discounts back on all its channels, and an old map. p's way out
    # costs 100 000 and its records give 500 ppm back, 50 050; the ways into p cost 1000, 2000, .. --

    def _ways_into_p(self, names: str, **more) -> dict:
        """the nodes `names` between alice and p, dearer one by one; more: channels of alice and other nodes"""
        return _graph(alice={**{x: _chan() for x in names}, **more.pop('alice', {})},
                      **{x: {'p': _chan(1000 * i), **more.pop(x, {})} for i, x in enumerate(names, start=1)},
                      p={'r': _chan(100_000)}, r={}, **more)

    def _believed(self, node: str, after: str) -> tuple:
        """(base, ppm) that alice counts with for the way into `node` from `after`"""
        return self.alice.channel_db.get_policy_for_node(
            self._scid(after, node), self.key_of[node],
            my_channels={chan.short_channel_id: chan for chan in self.alice.channels.values()})[-2:]

    async def test_e1_the_second_refused_discount_ends_those_of_the_node(self):
        """Five ways into p, a .. e, all with the discount it took back. Expected: refused over a and over b, then paid over a
        for 101 000. Still believed: p's record for m, which is a surcharge for other amounts, and one of the node q. Then a
        newer update of p for d is believed again: 4000 + 49 950. The log has one line, with the three channels."""
        discount, mixed = (0, -500), (-60_000, 500)
        graph = self._ways_into_p('abcde', alice={'m': _chan()}, m={'p': _chan(30_000)}, a={'q': _chan(200_000)},
                                  q={'r': _chan()})
        believed = []

        def renewed():
            believed.extend(self._believed('p', x) for x in 'abcdem')
            believed.append(self._believed('q', 'a'))
            self.takes[('p', 'd')] = discount
            self.assertEqual(UpdateStatus.UNCHANGED, self._announce('p', 'd', age=500))
        with self.assertLogs('electrum', level='INFO') as logs:
            done = await self._pay_in_a_row(
                graph, dict(attempts=9), dict(before=renewed),
                announced={**{('p', x): discount for x in 'abcde'}, ('p', 'm'): mixed, ('q', 'a'): discount})
        self.assertEqual([([('alice-a-p-r', REFUSED), ('alice-b-p-r', REFUSED), ('alice-a-p-r', OK)], 101_000),
                          ([('alice-d-p-r', OK)], 53_950)], done)
        self.assertEqual([(0, 0)] * 5 + [mixed, discount], believed)
        [line] = [line for line in logs.output if 'for a second way in' in line]
        for part in (self.key_of['p'].hex(), ' 3 other channels '):
            self.assertIn(part, line)

    async def test_e2_the_second_one_in_another_payment(self):
        """Three ways into p, one attempt a press. Expected: the first press is refused over a, the second over b; the third
        does not try the discount of c, and pays over a in full."""
        press = dict(attempts=1)
        done = await self._pay_in_a_row(
            self._ways_into_p('abc'), press, press, press, announced={('p', x): (0, -500) for x in 'abc'})
        self.assertEqual([([('alice-a-p-r', REFUSED)], None), ([('alice-b-p-r', REFUSED)], None),
                          ([('alice-a-p-r', OK)], 101_000)], done)

    async def test_e3_two_parts_over_one_way_in_are_one(self):
        """Both parts of 50 000 000 go over a and are refused. Expected: p's record for b is still believed."""
        [(attempts, _fee)] = await self._pay_in_a_row(
            self._ways_into_p('ab'), {}, announced={('p', x): (0, -500) for x in 'ab'},
            prepare=lambda: self._split_in_two(('a', 50_000_000), ('a', 50_000_000)))
        self.assertEqual([('alice-a-p-r', REFUSED), ('alice-a-p-r', REFUSED), ('alice-a-p-r', OK)], attempts)
        self.assertEqual([(0, 0), (0, -500)], [self._believed('p', x) for x in 'ab'])

    async def test_e4_our_own_channel_with_the_node_goes_too(self):
        """alice has a channel with p, which cannot send the first payment. Expected: refused over a and over b, paid over a.
        The second payment goes over that channel, for 100 000 in full, at the first attempt; what the wallet file keeps of
        p's update for it is as it was."""
        def ours():
            return self.graph.channels[('alice', 'p')][0]

        def has_room():
            del ours().can_pay
        done = await self._pay_in_a_row(
            self._ways_into_p('ab', alice={'p': _chan()}), dict(told_by=['p']), dict(before=has_room),
            announced={('p', x): (0, -500) for x in ('alice', 'a', 'b')},
            prepare=lambda: self._our_channel_sends_at_most('p', 0))
        self.assertEqual([([('alice-a-p-r', REFUSED), ('alice-b-p-r', REFUSED), ('alice-a-p-r', OK)], 101_000),
                          ([('alice-p-r', OK)], 100_000)], done)
        self.assertEqual(self._raw('p', 'alice').hex(), ours().storage['remote_update'])

    async def test_e5_a_discount_stated_with_the_second_refusal_is_believed(self):
        """The update that p sends with its second refusal, for its channel with r, is newer than the one alice has and states
        a discount for the way in from r. Expected: that one is believed."""
        def prepare():
            self.false_update['p'] = self._raw('p', 'r', age=300)
            self.before_round[2] = lambda: self.false_update.update(p=self._raw('p', 'r', age=100, tail=record(0, -300)))
        done = await self._pay_in_a_row(
            self._ways_into_p('abc'), {}, announced={('p', x): (0, -500) for x in 'abc'}, prepare=prepare)
        self.assertEqual([([('alice-a-p-r', REFUSED), ('alice-b-p-r', REFUSED), ('alice-a-p-r', OK)], 101_000)], done)
        self.assertEqual([(0, 0), (0, -300)], [self._believed('p', x) for x in 'cr'])

    # -- fix round 1 (review A, 1): our channel cannot carry the fees of the one path kept for its peer --

    # review A's graph, without the channels that play no part: b -> r directly costs 120 771 (500 ppm), over c, e, d 77 468
    # (0 + 0 + 29 154 + 48 314) and three channels more, which weigh more than the difference. d -> e is over any budget here.
    TWO_WAYS_FROM_OUR_PEER = _graph(
        alice={'b': _chan()}, b={'r': _chan(0, 500), 'c': _chan(0, 200)}, c={'e': _chan(5000, 100)},
        e={'d': _chan(remote_base_fee_msat=5000, remote_fee_rate_millionths=5000)}, d={'r': _chan()}, r={})

    def _count_searches(self) -> list:
        """[(the fee budget, the weight of the penalties)] of the searches made from now on"""
        path_finder, searches = self.alice.network.path_finder, []
        orig = path_finder.find_route

        def find_route(**kwargs):
            searches.append((kwargs.get('max_fee_msat'), kwargs.get('penalty_weight', 1)))
            return orig(**kwargs)
        path_finder.find_route = find_route
        return searches

    async def test_a1_our_channel_can_carry_the_fees_of_another_path(self):
        """alice's channel can send the amount and 100 000, the budget is 500 000; no node has a record. Expected: the first
        search ends at b, the next ones find the path for 77 468, which pays at the first attempt."""
        def prepare():
            self._budget(500_000)
            self._our_channel_sends_at_most('b', OWNER_AMOUNT + 100_000)
            self.searches = self._count_searches()
        attempts = await self._pay_once(self.TWO_WAYS_FROM_OUR_PEER, OWNER_AMOUNT, prepare=prepare)
        self.assertEqual([('alice-b-c-e-d-r', OK)], attempts)
        self.assertEqual(77_468, self.history_fee)
        self.assertEqual([(500_000, 1), (None, 0), (500_000, 0.25)], self.searches)

    async def test_a1_a_channel_too_small_for_the_payment_is_searched_for_once(self):
        """alice's channel cannot send even the amount. Expected: no path, after one search: the fees are not what is in the
        way. With room for the amount, but without a budget (then nothing is cut): no path after one search as well."""
        self._setup(self.TWO_WAYS_FROM_OUR_PEER)
        searches = self._count_searches()
        for limit, budget in ((OWNER_AMOUNT, None), (OWNER_AMOUNT - 1, 500_000)):
            with self.subTest(limit=limit, budget=budget):
                searches.clear()
                self._our_channel_sends_at_most('b', limit)
                with self.assertRaises(NoPathFound):
                    self.alice.create_route_for_single_htlc(
                        amount_msat=OWNER_AMOUNT, invoice_pubkey=self.key_of['r'], r_tags=(), invoice_features=LnFeatures(0),
                        my_sending_channels=list(self.alice.channels.values()), full_path=None, max_fee_msat=budget)
                self.assertEqual([(budget, 1)], searches)

    # -- which channels can have an inbound fee --

    async def test_c10_the_way_into_the_node_of_a_route_hint(self):
        """C10 (acceptance 6): r has only a private channel, with s; its invoice names s (0 out). s takes 1600 ppm for the
        way in from h: 160 000. r, too, has a record for its channel with s (5000 ppm): it does not forward, nothing is
        paid for it. Expected: paid at the first attempt for 160 000."""
        graph = _graph(alice={'h': _chan()}, h={'s': _chan()}, s={'r': _chan()}, r={})
        attempts = await self._pay_once(
            graph, 100_000_000, announced={('s', 'h'): (0, 1600), ('r', 's'): (0, 5000)}, private=[('s', 'r')],
            attempts=1, hints=True)
        self.assertEqual([('alice-h-s-r', OK)], attempts)
        self.assertEqual(('s', 'h', 'r', 160_000), self.kept[-1])
        self.assertEqual(160_000, self.history_fee)

    async def test_c10_nothing_for_the_way_into_the_recipient(self):
        """C10: r announces 5000 ppm for the way in, from p and from alice. Expected: over p, only p's 1000 is paid, also
        when the fee budget is 1000; over a channel of alice's with r, nothing."""
        def budget():
            self.alice.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 0
            self.alice.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = 1000
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan(1000)}, r={})
        await self._pay_once(graph, 100_000_000, announced={('r', 'p'): (0, 5000)}, attempts=1, prepare=budget)
        self.assertIs(True, self.paid)
        self.assertEqual(1000, self.history_fee)
        await self._pay_once(_graph(alice={'r': _chan()}, r={}), 100_000_000, announced={('r', 'alice'): (0, 5000)},
                             attempts=1, told_by=['r'])
        self.assertIs(True, self.paid)
        self.assertEqual(0, self.history_fee)

    async def test_c10_a_rebalance_pays_both_nodes_between(self):
        """C10: alice -> a -> b -> alice, 100 000 000. b: 2000 out, 300 ppm for the way in from a: 100 002 000 * 300 / 10^6
        = 30 000.6 -> 30 001, keeps 32 001. a: 1000 out, 500 ppm on alice's channel: (100 032 001 + 1000) * 500 / 10^6 =
        50 016.5 -> 50 017, keeps 51 017. alice's own update names 5000 ppm: not paid to ourselves. Expected: 83 018."""
        graph = _graph(alice={'a': _chan(), 'b': _chan(remote_base_fee_msat=2000)}, a={'b': _chan(1000)}, b={})
        self._setup(graph, announced={('b', 'a'): (0, 300), ('a', 'alice'): (0, 500), ('alice', 'b'): (0, 5000)})

        async def scenario():
            self.rounds = 0
            await self._tell_alice('a', 'b')
            chan1, chan2 = (self.graph.channels[('alice', n)][0] for n in 'ab')
            paid, log = await self.alice.rebalance_channels(chan1, chan2, amount_msat=100_000_000)
            self.assertIs(True, paid)
            self.assertEqual(1, len(log))
            self.assertEqual([('a', 'alice', 'b', 51_017), ('b', 'a', 'alice', 32_001)], self.kept)
            self.assertEqual([83_018], self.inflight)
            raise Done()
        await self._run(scenario)

    # -- a blinded path (BOLT12) --

    def _blinded_session(self, *paths) -> PaySession:
        return bolt12._make_blinded_paysession(paths, uses_trampoline=False)

    async def _blinded_part(self, session: PaySession, amount: int):
        """(index of the blinded path, the route to its introduction node, the htlc info) of the one part of a round"""
        budget = PaymentFeeBudget.from_invoice_amount(invoice_amount_msat=amount, config=self.alice.config)
        self.rounds = 0
        [(shi, _cltv, _onion)] = [r async for r in self.alice.create_routes_for_payment(
            amount_msat=amount, paysession=session, budget=budget, we_are_forwarding=False)]
        return shi.blinded_path_idx, '-'.join(['alice'] + [self.name_of[e.end_node] for e in shi.route]), shi

    async def test_c10_nothing_for_the_way_into_an_introduction_node(self):
        """C10: alice -> h -> i -> l, l the introduction node of a path that costs 5000; i 1000 out and 1600 ppm in; l
        announces 5000 ppm in, not paid (its price is the path's). To l go 1 005 000; i: O = 1000, I = 1 006 000 * 1600 /
        10^6 = 1609.6 -> 1610, keeps 2610. Expected: the onion's first amount 1 007 610, the fee counted 7610."""
        graph = _graph(alice={'h': _chan()}, h={'i': _chan()}, i={'l': _chan(1000)}, l={})
        self._setup(graph, announced={('i', 'h'): (0, 1600), ('l', 'i'): (0, 5000)})
        path = bolt12.blinded_path(self.key_of['l'], bolt12.payinfo(base=5000))
        _idx, route, shi = await self._blinded_part(self._blinded_session(path), 1_000_000)
        self.assertEqual('alice-h-i-l', route)
        self.assertEqual(7610, _htlc_fee_msat(shi.route, 1_000_000, path))
        _hops, _nodes, first_amount, _cltv = calc_hops_data_for_blinded_payment(
            shi.route, 1_000_000, final_cltv_abs=800_000, total_msat=1_000_000, invoice_blinded_path_info=path)
        self.assertEqual(1_007_610, first_amount)

    async def test_f1_a_refused_way_in_still_leads_to_the_node_itself(self):
        """F1: the invoice has a path from l2 (cheaper) and one from l1; l2 is reached over l1 only. l1 refuses the fee for
        the way in from h. Expected: the next part takes l1's own path, over the same channel h -> l1: there l1 is the
        destination. And the same with two such refusals (over h and over g)."""
        graph = _graph(alice={'h': _chan(), 'g': _chan()}, h={'l1': _chan()}, g={'l1': _chan(500)}, l1={'l2': _chan()}, l2={})
        self._setup(graph)
        session = self._blinded_session(bolt12.blinded_path(self.key_of['l2'], bolt12.payinfo()),
                                        bolt12.blinded_path(self.key_of['l1'], bolt12.payinfo(base=5000)))
        update = self._raw('l1', 'l2')[2:]
        failure = OnionRoutingFailure(code=OnionFailureCode.FEE_INSUFFICIENT,
                                      data=bytes(8) + len(update).to_bytes(2, 'big') + update)
        for expected in ('alice-h-l1-l2', 'alice-g-l1-l2'):
            idx, route, shi = await self._blinded_part(session, 1_000_000)
            self.assertEqual((0, expected), (idx, route))
            if expected == 'alice-g-l1-l2':
                # (with h refused, the path from l1 is open over h)
                self.assertEqual('alice-h-l1', '-'.join(['alice'] + [self.name_of[e.end_node] for e in (
                    self.alice.create_route_for_single_htlc(
                        amount_msat=1_005_000, invoice_pubkey=self.key_of['l1'], r_tags=(), invoice_features=LnFeatures(0),
                        my_sending_channels=list(self.alice.channels.values()), full_path=None,
                        refused_ways_in=session.refused_ways_in(self.alice.channel_db)))]))
            await self.alice._process_htlc_log(
                paysession=session, is_forwarding_trampoline=False,
                htlc_log=HtlcLog(success=False, amount_msat=1_000_000, route=shi.route, sender_idx=1, failure_msg=failure,
                                 blinded_path=shi.blinded_path, blinded_path_idx=idx))
        idx, route, _shi = await self._blinded_part(session, 1_000_000)
        self.assertEqual((1, 'alice-h-l1'), (idx, route))

    # -- the dry directions of a node (BR-501) beside a priced way in --

    async def _pay_past_dry_exits(self, *, detour_is_dry: bool) -> list:
        dry = {**depleted_channel, 'local_base_fee_msat': 0, 'local_fee_rate_millionths': 0}
        graph = _graph(alice={'h': _chan()},
                       h={'e1': dict(dry), 'e2': dict(dry), 'e3': dict(dry), 'p': _chan(), 'y': dict(dry) if detour_is_dry else _chan()},
                       e1={'r': _chan()}, e2={'r': _chan()}, e3={'r': _chan()}, p={'r': _chan()},
                       y={'z': _chan()}, z={'w': _chan()}, w={'r': _chan()}, r={})
        return await self._pay_once(graph, OWNER_AMOUNT, announced={('p', 'h'): (0, 1600)}, attempts=8)

    async def test_c11_the_attempt_at_which_a_priced_liquid_way_is_reached(self):
        """C11 (E5, the numbers this track records): h has three cheap dry exits toward r, and p, liquid, 1600 ppm for the
        way in; one detour h -> y -> z -> w -> r. After two dry exits the direction r of h counts as dry (BR-501), and p is
        in it although it never refused. Expected, by hand: with a liquid detour paid over it at the third attempt, p not
        reached; with a dry one, two exits, the detour, the third exit, and p at the fifth."""
        attempts = await self._pay_past_dry_exits(detour_is_dry=False)
        self.assertEqual(3, len(attempts))
        self.assertEqual(('alice-h-y-z-w-r', OK), attempts[-1])
        attempts = await self._pay_past_dry_exits(detour_is_dry=True)
        self.assertEqual(5, len(attempts))
        self.assertEqual(('alice-h-y-z-w-r', DRY), attempts[2])
        self.assertEqual(('alice-h-p-r', OK), attempts[4])

    # -- the log (linter: reads a text) --

    async def test_linter_the_route_in_the_log_names_the_way_in(self):
        """linter: the line of a route in the log names a non-zero inbound fee at the channel it is for, and only there."""
        graph = _graph(alice={'h': _chan()}, h={'p': _chan()}, p={'r': _chan()}, r={})
        await self._pay_once(graph, 100_000_000, announced={('p', 'h'): (7, 1600)}, attempts=1)
        line = self.alice._route_to_str_for_log(self.log[0].route, with_source=False)
        self.assertEqual(1, line.count('way in'))
        self.assertIn(f"[{self._scid('h', 'p')} 0+0ppm cltv 144, way in 7+1600ppm]", line)


def node(character: str) -> bytes:
    return ECPrivkey(character.encode() * 32).get_public_key_bytes()


def scid(number: int) -> ShortChannelID:
    return ShortChannelID(number.to_bytes(8, 'big'))


class _FakeNetwork:
    trigger_callback = register_callback = staticmethod(lambda *args: None)
    interface = None

    def __init__(self, config):
        self.config = config
        self.asyncio_loop = util.get_asyncio_loop()


class _WithChannelDB(_HardLimit):
    TESTNET = True

    def setUp(self):
        super().setUp()
        self.cdbs = []

    async def asyncTearDown(self):
        for cdb in self.cdbs:
            await self._stop(cdb)
        await super().asyncTearDown()

    async def _stop(self, cdb):
        cdb.stop()
        async with util.async_timeout(10):
            await cdb.stopped_event.wait()

    def _new_cdb(self, *, folder: str = None) -> ChannelDB:
        """a database in a folder of its own, unless given (two that are open at once cannot share a file)"""
        path = os.path.join(self.electrum_path, folder or f'db{len(self.cdbs)}')
        os.makedirs(path, exist_ok=True)
        cdb = ChannelDB(_FakeNetwork(SimpleConfig({'electrum_path': path})))
        self.cdbs.append(cdb)
        return cdb

    @staticmethod
    def _announcement(number: int, a: str, b: str) -> bytes:
        n1, n2 = sorted((node(a), node(b)))
        return encode_msg(
            'channel_announcement', node_signature_1=bytes(64), node_signature_2=bytes(64),
            bitcoin_signature_1=bytes(64), bitcoin_signature_2=bytes(64), len=0, features=b'',
            chain_hash=constants.net.rev_genesis_bytes(), short_channel_id=scid(number),
            node_id_1=n1, node_id_2=n2, bitcoin_key_1=n1, bitcoin_key_2=n2)

    @staticmethod
    def _update(number: int, a: str, b: str, *, base=0, ppm=0, tail: bytes = b'', timestamp=1_700_000_000,
                htlc_min=1, htlc_max=10**12) -> bytes:
        """the raw update of a for its channel with b"""
        return encode_msg(
            'channel_update', signature=bytes(64), chain_hash=constants.net.rev_genesis_bytes(),
            short_channel_id=scid(number), timestamp=timestamp, message_flags=b'\x01',
            channel_flags=b'\x00' if node(a) < node(b) else b'\x01', cltv_expiry_delta=40, htlc_minimum_msat=htlc_min,
            fee_base_msat=base, fee_proportional_millionths=ppm, htlc_maximum_msat=htlc_max) + tail

    def _add(self, cdb: ChannelDB, number: int, a: str, b: str, *, ab: dict = None, ba: dict = None):
        """a channel between a and b, with the update of each"""
        cdb.add_channel_announcements(payload_of(self._announcement(number, a, b)), trusted=True)
        for x, y, kwargs in ((a, b, ab), (b, a, ba)):
            cdb.add_channel_update(payload_of(self._update(number, x, y, **(kwargs or {}))), verify=False)


class TestInboundFeeSearch(_WithChannelDB):

    def _new_cdb(self, **kwargs) -> ChannelDB:
        cdb = super()._new_cdb(**kwargs)
        cdb.data_loaded.set()  # (an empty file: nothing to load)
        return cdb

    async def test_c4_a_discount_does_not_close_a_loop(self):
        """C4 (D3): s - x - d, x takes 1 000 000 for x -> d and gives it all back for the way in from z; x -> z and z -> x
        are free. Backwards from d: x at about 1 000 000, z at about 0 over x, and x again over z at about 0. Expected: the
        map of next hops leads from s to d, over x once (walked at most as many steps as there are nodes)."""
        cdb = self._new_cdb()
        self._add(cdb, 1, 's', 'x')
        self._add(cdb, 2, 'x', 'd', ab=dict(base=1_000_000))
        self._add(cdb, 3, 'x', 'z', ab=dict(tail=record(-1_000_000, 0)))
        finder = LNPathFinder(cdb)
        next_hops = finder.get_shortest_path_hops(
            nodeA=node('s'), nodeB=node('d'), invoice_amount_msat=100_000,
            my_sending_channels={}, private_route_edges={})
        walked, at = [], node('s')
        for _ in range(4):
            if at == node('d'):
                break
            walked.append(next_hops[at].short_channel_id)
            at = next_hops[at].end_node
        self.assertEqual([scid(1), scid(2)], walked)
        self.assertIn(node('z'), next_hops)  # (the way over x to z was looked at)

    async def test_c12_the_channel_has_to_take_the_amount_with_the_way_in(self):
        """§5: a -> h -> p -> d and a -> h -> q -> d (dearer: 200 000). p takes 160 000 for the way in from h, and h -> p
        takes at most 100 100 000 an htlc: enough for the 100 000 000 to d, not for the 100 160 000 to p. Expected: over
        q; over p when the channel takes 100 160 000."""
        for htlc_max, middle in ((100_100_000, 'q'), (100_160_000, 'p')):
            with self.subTest(htlc_max=htlc_max):
                cdb = self._new_cdb()
                self._add(cdb, 1, 'a', 'h')
                self._add(cdb, 2, 'h', 'p', ab=dict(htlc_max=htlc_max), ba=dict(tail=record(0, 1600)))
                self._add(cdb, 3, 'p', 'd')
                self._add(cdb, 4, 'h', 'q')
                self._add(cdb, 5, 'q', 'd', ab=dict(base=200_000))
                path = LNPathFinder(cdb).find_path_for_payment(
                    nodeA=node('a'), nodeB=node('d'), invoice_amount_msat=100_000_000)
                self.assertEqual([node('h'), node(middle), node('d')], [e.end_node for e in path])

    async def test_p4_the_search_is_cut_at_the_budget_by_the_way_in(self):
        """a -> h -> p -> d: p takes 25 000 for the way in from h; h -> q .. x -> d is free, but has seven channels more.
        Expected: over p without a budget (the others cost more than 25 000 of penalties), over the others within 20 000."""
        cdb = self._new_cdb()
        self._add(cdb, 1, 'a', 'h')
        self._add(cdb, 2, 'h', 'p', ba=dict(tail=record(25_000, 0)))
        self._add(cdb, 3, 'p', 'd')
        way = ['h', *'qrstuvwx', 'd']
        for i, (x, y) in enumerate(zip(way, way[1:])):
            self._add(cdb, 10 + i, x, y)
        for budget, expected in ((None, ['h', 'p', 'd']), (20_000, way)):
            with self.subTest(budget=budget):
                path = LNPathFinder(cdb).find_path_for_payment(
                    nodeA=node('a'), nodeB=node('d'), invoice_amount_msat=100_000_000, max_fee_msat=budget)
                self.assertEqual([node(x) for x in expected], path and [e.end_node for e in path])

    async def test_p8_a_refused_way_in_closes_one_direction_of_its_channel(self):
        """a -> p -> h -> d, and the way INTO p over its channel with h is refused. Expected: out of p over that channel the path
        is open; with the way into h refused instead there is none."""
        cdb = self._new_cdb()
        self._add(cdb, 1, 'a', 'p')
        self._add(cdb, 2, 'h', 'p')
        self._add(cdb, 3, 'h', 'd')
        for into, expected in (('p', ['p', 'h', 'd']), ('h', None)):
            with self.subTest(into=into):
                path = LNPathFinder(cdb).find_path_for_payment(
                    nodeA=node('a'), nodeB=node('d'), invoice_amount_msat=100_000_000,
                    refused_ways_in=RefusedWaysIn(channels=frozenset({(scid(2), node(into))})))
                self.assertEqual(expected and [node(x) for x in expected], path and [e.end_node for e in path])

    async def test_c10_the_search_adds_nothing_for_the_way_into_the_destination(self):
        """C10: a -> p -> d, p 1000 out; d takes 5000 ppm for the way in, but forwards nothing. Expected: a path within a fee
        budget of 1000, none within 999."""
        cdb = self._new_cdb()
        self._add(cdb, 1, 'a', 'p')
        self._add(cdb, 2, 'p', 'd', ab=dict(base=1000), ba=dict(tail=record(0, 5000)))
        for budget, found in ((1000, [node('p'), node('d')]), (999, None)):
            path = LNPathFinder(cdb).find_path_for_payment(
                nodeA=node('a'), nodeB=node('d'), invoice_amount_msat=100_000_000, max_fee_msat=budget)
            self.assertEqual(found, path and [e.end_node for e in path])

    async def test_c13_every_sum_of_the_fees_of_a_route_is_the_same(self):
        """D4: a -> h -> p -> d of C2b's prices, h's way in from a included: 582 056 (worked out there). Expected: the onion
        sends that much more, the fee counted is that, and the route fits a budget of 582 056 and not one of 582 055. When a
        forwards somebody else's payment, its own 700 for a -> h come on top: 582 756."""
        cdb = self._new_cdb()
        self._add(cdb, 1, 'a', 'h', ab=dict(base=700), ba=dict(tail=record(0, 500)))
        self._add(cdb, 2, 'h', 'p', ab=dict(base=1000, ppm=100), ba=dict(tail=record(0, 1600)))
        self._add(cdb, 3, 'p', 'd', ab=dict(base=1000, ppm=200), ba=dict(tail=record(0, 5000)))
        route = LNPathFinder(cdb).find_route(nodeA=node('a'), nodeB=node('d'), invoice_amount_msat=OWNER_AMOUNT)
        self.assertEqual([(0, 500), (0, 1600), (0, 0)],
                         [(e.inbound_fee_base_msat, e.inbound_fee_proportional_millionths) for e in route])
        self.assertEqual(582_056, _route_fee_msat(route, OWNER_AMOUNT))
        _hops, amount, _cltv = calc_hops_data_for_payment(
            route, OWNER_AMOUNT, final_cltv_abs=800_000, total_msat=OWNER_AMOUNT, payment_secret=bytes(32))
        self.assertEqual(OWNER_AMOUNT + 582_056, amount)
        for forwarding, fee, fits in ((False, 582_056, True), (False, 582_055, False),
                                      (True, 582_756, True), (True, 582_755, False)):
            self.assertIs(fits, is_route_within_budget(
                route, budget=PaymentFeeBudget(fee_msat=fee, cltv=10_000), amount_msat_for_dest=OWNER_AMOUNT,
                cltv_delta_for_dest=144, we_are_forwarding=forwarding), msg=(forwarding, fee))


class TestInboundFeeRecord(_WithChannelDB):

    TAIL_1600 = bfh('fdd903' '08' '00000000' '00000640')  # type 55555, eight bytes, 0 msat, 1600 millionths

    async def test_c6_only_the_way_in_changed_is_a_change(self):
        """C6 (acceptance 4): the same update with another record is news (GOOD); with the same one it is not."""
        cdb = self._new_cdb()
        cdb.add_channel_announcements(payload_of(self._announcement(1, 'a', 'b')), trusted=True)
        t = 1_700_000_000
        for seconds, tail, status in ((0, b'', UpdateStatus.GOOD), (100, self.TAIL_1600, UpdateStatus.GOOD),
                                      (200, self.TAIL_1600, UpdateStatus.UNCHANGED),
                                      (300, record(1, 1600), UpdateStatus.GOOD), (400, b'', UpdateStatus.GOOD)):
            raw = self._update(1, 'a', 'b', tail=tail, timestamp=t + seconds)
            self.assertEqual(status, cdb.add_channel_update(payload_of(raw), verify=False), msg=seconds)

    async def test_c6_what_follows_the_fields(self):
        """C6 (acceptance 4): records that are well-formed are read, signed; anything else gives 0 + 0. The update itself
        is taken in every case, with its other fields."""
        absent = (0, 0)
        cases = {
            'nothing': (b'', absent),
            '1600 ppm': (self.TAIL_1600, (0, 1600)),
            'negative': (bfh('fdd90308' 'fffffc18' 'fffffe70'), (-1000, -400)),
            'behind another record': (bfh('0102abcd') + self.TAIL_1600, (0, 1600)),
            'before another record': (self.TAIL_1600 + bfh('fdd90502abcd'), (0, 1600)),
            'the largest discount believed': (record(-1_000_000, -1_000_000), (-1_000_000, -1_000_000)),
            'one msat more': (record(-1_000_001, 0), absent),
            'one millionth more': (record(0, -1_000_001), absent),
            'one msat more, beside a surcharge': (record(-1_000_001, 10_000), (0, 10_000)),
            'one millionth more, beside a surcharge': (record(5000, -1_000_001), (5000, 0)),
            'length 0': (bfh('fdd90300'), absent),
            'length 7': (bfh('fdd90307' '00000000' '000006'), absent),
            'length 9': (bfh('fdd90309' '00000000' '00000640' '00'), absent),
            'cut': (self.TAIL_1600[:-1], absent),
            'cut in the type': (bfh('fdd9'), absent),
            'no length': (bfh('fdd903'), absent),
            'junk': (bfh('ff00'), absent),
            'a length beyond any': (bfh('01' 'ffffffffffffffffff'), absent),
            'an unknown even type': (bfh('0201ab'), absent),
        }
        for name, (tail, expected) in cases.items():
            with self.subTest(tail=name):
                cdb = self._new_cdb()
                cdb.add_channel_announcements(payload_of(self._announcement(1, 'a', 'b')), trusted=True)
                raw = self._update(1, 'a', 'b', base=1234, ppm=56, tail=tail)
                self.assertEqual(UpdateStatus.GOOD, cdb.add_channel_update(payload_of(raw), verify=False))
                policy = cdb.get_policy_for_node(scid(1), node('a'))
                self.assertEqual((1234, 56), (policy.fee_base_msat, policy.fee_proportional_millionths))
                self.assertEqual(expected, (policy.inbound_fee_base_msat, policy.inbound_fee_proportional_millionths))

    async def test_c7_a_database_that_has_the_messages_has_the_record(self):
        """C7 (acceptance 4): the tables as version 1.4.4 fills them (the raw messages, whole), written here by hand.
        Expected: after load_data the record is there, nothing was asked of the network."""
        cdb = self._new_cdb(folder='same')
        ann, upd = self._announcement(1, 'a', 'b'), self._update(1, 'a', 'b', base=1234, tail=self.TAIL_1600)
        await cdb._db_save_channel(scid(1), ann)
        await cdb._db_save_policy(scid(1) + node('a'), upd)
        self.cdbs.remove(cdb)
        await self._stop(cdb)
        cdb = self._new_cdb(folder='same')
        await cdb.load_data()
        policy = cdb.get_policy_for_node(scid(1), node('a'))
        self.assertEqual((1234, 0, 1600),
                         (policy.fee_base_msat, policy.inbound_fee_base_msat, policy.inbound_fee_proportional_millionths))

    async def test_d14_a_refused_discount_is_forgotten_in_memory_only(self):
        """Fix round 1: a's record for its channel with b, -7 msat and -500 ppm, is refused. Expected: it counts as 0 + 0, a's
        outgoing fee as before; the same update again changes nothing; the graph and the database still have the record: it is
        believed after a restart. A newer update that says the same is no news, and is believed. A refusal of another price
        than the one we have now takes nothing away."""
        old, new = (self._update(1, 'a', 'b', base=1234, tail=record(-7, -500), timestamp=1_700_000_000 + t) for t in (0, 100))
        key = scid(1), node('a')

        def price(policy):
            return policy.fee_base_msat, policy.inbound_fee_base_msat, policy.inbound_fee_proportional_millionths
        cdb = self._new_cdb(folder='same')
        cdb.add_channel_announcements(payload_of(self._announcement(1, 'a', 'b')), trusted=True)
        self.assertEqual(UpdateStatus.GOOD, cdb.add_channel_update(payload_of(old), verify=False))
        self.assertIs(False, cdb.disbelieve_inbound_discount(*key, refused=(0, -500)))
        self.assertEqual((1234, -7, -500), price(cdb.get_policy_for_node(*key)))
        self.assertIs(True, cdb.disbelieve_inbound_discount(*key, refused=(-7, -500)))
        self.assertIs(False, cdb.disbelieve_inbound_discount(*key, refused=(-7, -500)))
        self.assertEqual(UpdateStatus.DEPRECATED, cdb.add_channel_update(payload_of(old), verify=False))
        self.assertEqual((1234, 0, 0), price(cdb.get_policy_for_node(*key)))
        self.assertEqual((1234, -7, -500), price(cdb.get_node_policies()[(node('a'), scid(1))]))
        await cdb.save_synced_until(1)  # (what was asked of the database before this is written)
        self.cdbs.remove(cdb)
        await self._stop(cdb)
        cdb = self._new_cdb(folder='same')
        await cdb.load_data()
        self.assertEqual((1234, -7, -500), price(cdb.get_policy_for_node(*key)))
        self.assertIs(True, cdb.disbelieve_inbound_discount(*key, refused=(-7, -500)))
        self.assertEqual((1234, 0, 0), price(cdb.get_policy_for_node(*key)))
        self.assertEqual(UpdateStatus.UNCHANGED, cdb.add_channel_update(payload_of(new), verify=False))
        self.assertEqual((1234, -7, -500), price(cdb.get_policy_for_node(*key)))

    async def test_d15_a_refused_discount_of_a_channel_not_in_the_map(self):
        """Fix round 1: a's update for a private channel, learned from a refusal, has a record; it is refused. Expected: 0 + 0."""
        cdb = self._new_cdb()
        raw = signed_update(self._update(2, 'a', 'b', base=1234), privkey=b'a' * 32, tail=record(0, -500))
        self.assertIs(True, cdb.add_channel_update_for_private_channel(payload_of(raw), node('a')))
        for expected in ((0, -500), (0, 0)):
            policy = cdb.get_policy_for_node(scid(2), node('a'))
            self.assertEqual((1234, *expected), (policy.fee_base_msat, *policy[-2:]))
            cdb.disbelieve_inbound_discount(scid(2), node('a'), refused=(0, -500))

    async def test_e6_which_updates_the_second_refusal_ends(self):
        """Fix round 2: a refuses its discounts for the channels 1 and 2. Expected: every other record of a without a half above
        zero counts as 0 + 0 too, whether its channel is in the map (3), only learned from a refusal (6) or ours (7); those
        with one (4, 5) and b's (1) are believed, and what the map keeps is as it was. A newer update is believed again, and
        the next refusal is a first one."""
        records = {1: (-7, -500), 2: (0, -500), 3: (-7, 0), 4: (-7, 500), 5: (7, -500), 6: (0, -500), 7: (0, -500)}
        cdb = self._new_cdb()
        a = node('a')
        raws = {i: signed_update(self._update(i, 'a', 'bcdefgh'[i - 1]), privkey=b'a' * 32, tail=record(*r))
                for i, r in records.items()}
        for i in range(1, 6):
            self._add(cdb, i, 'a', 'bcdef'[i - 1], ab=dict(tail=record(*records[i])), ba=dict(tail=record(0, -500)))
        self.assertIs(True, cdb.add_channel_update_for_private_channel(payload_of(raws[6]), a))
        ours = {scid(7): SimpleNamespace(node_id=a, get_remote_update=lambda: raws[7], get_local_pubkey=lambda: node('h'))}

        def believed():
            return {i: cdb.get_policy_for_node(scid(i), a, my_channels=ours)[-2:] for i in records}
        self.assertEqual(records, believed())
        self.assertIs(True, cdb.disbelieve_inbound_discount(scid(1), a, refused=records[1], my_channels=ours))
        self.assertEqual({**records, 1: (0, 0)}, believed())
        self.assertIs(True, cdb.disbelieve_inbound_discount(scid(2), a, refused=records[2], my_channels=ours))
        self.assertEqual({**dict.fromkeys(records, (0, 0)), 4: (-7, 500), 5: (7, -500)}, believed())
        self.assertEqual((0, -500), cdb.get_policy_for_node(scid(1), node('b'))[-2:])
        self.assertEqual([records[i] for i in range(1, 6)], [cdb.get_node_policies()[(a, scid(i))][-2:] for i in range(1, 6)])
        for i in (1, 2):
            newer = self._update(i, 'a', 'bc'[i - 1], tail=record(0, -9), timestamp=1_700_000_100)
            self.assertEqual(UpdateStatus.GOOD, cdb.add_channel_update(payload_of(newer), verify=False))
        self.assertIs(True, cdb.disbelieve_inbound_discount(scid(1), a, refused=(0, -9), my_channels=ours))
        self.assertEqual([(0, 0), (0, -9)], [believed()[i] for i in (1, 2)])

    async def test_c10_the_policy_of_a_route_hint_has_no_way_in(self):
        """C10 (§5): the policy made of a route edge is the START node's; what the edge says of its END node is not in it."""
        edge = RouteEdge(start_node=node('a'), end_node=node('b'), short_channel_id=scid(1), fee_base_msat=1, cltv_delta=2,
                         fee_proportional_millionths=3, node_features=0, inbound_fee_base_msat=7,
                         inbound_fee_proportional_millionths=8)
        policy = Policy.from_route_edge(edge)
        self.assertEqual((1, 3, 0, 0), (policy.fee_base_msat, policy.fee_proportional_millionths,
                                        policy.inbound_fee_base_msat, policy.inbound_fee_proportional_millionths))
