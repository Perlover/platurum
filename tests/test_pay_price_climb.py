"""Platurum (BR-721, track dry-partner, plan v1 + edits E1-E12 of its check): a payment climbs in price when many channels had no
liquidity.

A partner of ours with one low price for all its channels, most of them empty, is the cheapest way to anywhere: a payment tried
its channels one by one, each into another node, until its time was up. After more than 10 failures for liquidity (temporary
channel failure) the search after every other one adds a penalty to the channels, the more the cheaper they are and the more have
failed (PaySession.price_climb, LiquidityHintMgr.penalty). No channel is excluded; the memory lives for one payment.

The numbers are worked out by hand in the docstrings, for 46 000 000 msat where nothing else is said. There a channel of unknown
liquidity costs 5000 + 100 ppm = 9600 msat ("one penalty"), and the climb adds c * (1 - ln(1 + f) / ln(2001)) of them, f being the
price of the channel in millionths of the amount, its base fee included: the whole of c for a free channel, 0.5875 of it for
1000 msat + 1 ppm (f = 22), 0.1822 for 500 ppm, nothing from 2000 ppm on."""
import contextlib
import copy
import logging
from math import inf
from unittest import mock

from electrum import constants
from electrum.crypto import sha256
from electrum.lnonion import OnionFailureCode, OnionRoutingFailure
from electrum.lnrouter import LiquidityHintMgr, LNPathFinder
from electrum.lnutil import HtlcLog, ShortChannelID
from electrum.lnworker import PaySession
from electrum.util import OldTaskGroup
from electrum_ecc import ECPrivkey

from . import test_bolt12_pay as bolt12  # (the modules, not their classes: pytest would collect those here again)
from . import test_discount_search as search
from . import test_lnpeer
from . import test_lnwallet as wallet_cells
from . import test_pay_ceiling as ceiling
from .lnhelpers import low_fee_channel
from .test_inbound_fee import scid
from .test_pay_own_refusal import SQUARE, Done, FORWARDS

AMOUNT = 46_000_000
A, B = b'\x02' + b'a' * 32, b'\x02' + b'b' * 32


def _session() -> PaySession:
    return PaySession(
        payment_hash=b'\x01' * 32, payment_secret=b'\x02' * 32, initial_trampoline_fee_level=0, invoice_features=0, r_tags=[],
        min_final_cltv_delta=144, amount_to_pay=100_000_000, invoice_pubkey=b'\x03' * 33, uses_trampoline=False)


class _Climbs:
    """records the price_climb that reaches LiquidityHintMgr.penalty, as a set per path finding pass"""
    def __init__(self, test):
        self.passes = []
        orig_pass, orig_penalty = LNPathFinder.get_shortest_path_hops, LiquidityHintMgr.penalty

        def one_pass(finder, **kwargs):
            self.passes.append(set())
            return orig_pass(finder, **kwargs)

        def penalty(hints, *args, **kwargs):
            self.passes[-1].add(kwargs['price_climb'])
            return orig_penalty(hints, *args, **kwargs)
        for cls, name, f in ((LNPathFinder, 'get_shortest_path_hops', one_pass), (LiquidityHintMgr, 'penalty', penalty)):
            patcher = mock.patch.object(cls, name, f)
            patcher.start()
            test.addCleanup(patcher.stop)


class TestTheRule(search._Search):
    """the strength of the climb, what it adds to a channel, and path finding with a given one"""

    def test_p1_the_strength_by_the_number_of_failures(self):
        """P1 (plan P2, edit E2): min(5, 0.2 * (n - 10)) at n = 11, 13, 15, ...; else nothing. 0.2 * 1, * 3, * 11 = 0.2, 0.6, 2.2;
        at 35 it is 0.2 * 25 = 5, and stays there: 37 and 67 would give 5.4 and 11.4."""
        session = _session()
        got = {}
        for n in range(70):
            session.num_failed_for_liquidity = n
            got[n] = session.price_climb()
        self.assertEqual({0}, {got[n] for n in range(11)})
        self.assertEqual({0}, {got[n] for n in range(0, 70, 2)})
        for n, strength in ((11, 0.2), (13, 0.6), (21, 2.2), (33, 4.6), (35, 5), (37, 5), (67, 5)):
            self.assertAlmostEqual(strength, got[n], places=9, msg=str(n))

    def test_p4_what_it_adds_to_a_channel(self):
        """P4 (plan P3, edit E5), at a climb of 2.2. For 46 000 000 msat, 9600 * (1 + 2.2 * share): free 30 720; 500 ppm (share
        0.182176) 13 447.6; 1000 msat + 1 ppm (f = 21 + 1, share 0.587511) 22 008.2; 2000 and 5000 ppm the 9600 as ever. For
        3 000 000 msat a penalty is 3300, and 1000 msat + 1 ppm are f = 333 + 1: share 0.235125, 5007.0."""
        hints = LiquidityHintMgr()
        for amount, policy, expected in (
                (AMOUNT, (0, 0, 40), 30_720), (AMOUNT, (0, 500, 40), 13_447.6), (AMOUNT, (1000, 1, 40), 22_008.2),
                (AMOUNT, (0, 2000, 40), 9600), (AMOUNT, (0, 5000, 40), 9600), (3_000_000, (1000, 1, 40), 5007.0)):
            got = hints.penalty(A, B, scid(1), amount_msat=amount, policy=policy, price_climb=2.2)
            self.assertAlmostEqual(expected, got, delta=0.1, msg=f'{amount} {policy}')
        self.assertEqual(9600, hints.penalty(A, B, scid(1), amount_msat=AMOUNT, policy=(0, 0, 40)))
        self.assertEqual(9600, hints.penalty(A, B, scid(1), amount_msat=AMOUNT, price_climb=2.2))  # its price is not known

    def test_p4b_what_is_known_of_a_channel_comes_first(self):
        """P4 (plan P4): a channel that carried the amount costs nothing, one that failed for it is out, at any climb; and the
        climb adds to the other factors: 1 + 10 (the node pair failed) + 5 for a free parallel channel = 16 penalties."""
        hints, free = LiquidityHintMgr(), (0, 0, 40)
        hints.update_can_send(A, B, scid(1), amount_msat=AMOUNT, policy=free)
        self.assertEqual(0, hints.penalty(A, B, scid(1), amount_msat=AMOUNT, policy=free, price_climb=5))
        hints = LiquidityHintMgr()
        hints.update_cannot_send(A, B, scid(1), amount_msat=AMOUNT, policy=free)
        self.assertEqual(inf, hints.penalty(A, B, scid(1), amount_msat=AMOUNT, policy=free, price_climb=5))
        self.assertAlmostEqual(16 * 9600, hints.penalty(A, B, scid(2), amount_msat=AMOUNT, policy=free, price_climb=5), delta=0.1)

    def test_p4c_it_adds_to_the_penalty_of_a_node_that_cannot_receive(self):
        """P4 (plan P4; review B5): two nodes failed to forward to B. A third one's free channel to it costs 1 + 10 = 11 penalties
        of 9600, 105 600; at a climb of 5 it is 16 of them, 153 600."""
        hints, free = LiquidityHintMgr(), (0, 0, 40)
        for i, sender in enumerate((b'\x02' + b'c' * 32, b'\x02' + b'd' * 32)):
            hints.update_cannot_send(sender, B, scid(i + 1), amount_msat=AMOUNT, policy=free)
        self.assertAlmostEqual(105_600, hints.penalty(A, B, scid(3), amount_msat=AMOUNT, policy=free), delta=0.1)
        self.assertAlmostEqual(153_600, hints.penalty(A, B, scid(3), amount_msat=AMOUNT, policy=free, price_climb=5), delta=0.1)

    def test_p4d_small_amounts(self):
        """P4 (edit E5; review B5): the base fee makes a channel dear for a small amount. At 1000 msat + 1 ppm and a climb of 5:
        1 000 000 msat, f = 1001, share 0.090990: 1100 * (1 + 5 * 0.090990) = 1600.4; 100 000 msat, f = 10 001, past 2000: the
        500 + 10 as ever; 1000 msat and 1 msat: 500."""
        hints = LiquidityHintMgr()
        for amount, expected in ((1_000_000, 1600.4), (100_000, 510), (1000, 500), (1, 500)):
            got = hints.penalty(A, B, scid(1), amount_msat=amount, policy=(1000, 1, 40), price_climb=5)
            self.assertAlmostEqual(expected, got, delta=0.1, msg=str(amount))

    def _cheap_or_dear(self):
        """s - h, h - p - d for nothing, h - q - d for 23 000 msat (q's channel: 500 ppm of the amount)"""
        return self._map((1, 's', 'h', 0, (0, 0)), (2, 'h', 'p', 0, (0, 0)), (3, 'p', 'd', 0, (0, 0)),
                         (4, 'h', 'q', 0, (0, 0)), (5, 'q', 'd', 23_000, (0, 0)))

    async def test_p6_the_search_for_the_lowest_fees_does_not_climb(self):
        """P6 (plan P5). q's channel is short of the free one by 23 000 msat of fee and wins back 9600 * c * (1 - 0.1822) =
        7851 * c: a climb of 2 does not do (15 702), one of 5 does (39 255). With no penalties (weight 0) the free path at any
        climb, and no channel is asked with one."""
        cdb = self._cheap_or_dear()
        self.assertEqual(('shpd', 0), self._find(cdb, amount=AMOUNT))
        self.assertEqual(('shpd', 0), self._find(cdb, amount=AMOUNT, price_climb=2))
        self.assertEqual(('shqd', 23_000), self._find(cdb, amount=AMOUNT, price_climb=5))
        climbs = _Climbs(self)
        self.assertEqual(('shpd', 0), self._find(cdb, amount=AMOUNT, price_climb=5, penalty_weight=0))
        self.assertEqual([{0}], climbs.passes)

    async def test_p7_the_limit_of_the_fees_holds(self):
        """P7 (acceptance 4): at a climb of 5 the path for 23 000 msat is taken within 23 000, and not within 22 999."""
        cdb = self._cheap_or_dear()
        self.assertEqual(('shqd', 23_000), self._find(cdb, amount=AMOUNT, price_climb=5, max_fee_msat=23_000))
        self.assertEqual(('shpd', 0), self._find(cdb, amount=AMOUNT, price_climb=5, max_fee_msat=22_999))

    async def test_p5c_the_search_again_without_discounts_climbs_too(self):
        """P5 (edit E4): the ring of BR-709's G3, within a budget where the first pass finds nothing: two passes, both with the
        climb. (The path is the one that cell found.)"""
        ring = self._map((1, 's', 'u', 0, (0, 0)), (2, 'u', 'd', 200_000, (0, 0)), (3, 'x', 'd', 50_000, (0, 0)),
                         (4, 'x', 'u', 0, (-200_000, 0)))
        climbs = _Climbs(self)
        self.assertEqual(('suxd', 50_000), self._find(ring, max_fee_msat=100_000, price_climb=2.2))
        self.assertEqual([{2.2}, {2.2}], climbs.passes)


class TestTheCount(test_lnpeer.TestPeer):
    """what alice's handler of a failed htlc counts"""

    async def _climb_after(self, *failures, is_forwarding=False, sender_idx=0, parts_in_flight=0, blinded_path=None) -> float:
        """failures: (code, data, whether the channel that failed leads to the recipient); sender_idx: the node that answers"""
        graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(SQUARE))
        alice, session = graph.workers['alice'], _session()
        us, n, payee = alice.node_keypair.pubkey, b'\x02' + b'n' * 32, session.invoice_pubkey
        session._nhtlcs_inflight, session._amount_inflight = parts_in_flight, 1_000_000 * parts_in_flight
        for i, (code, data, to_payee) in enumerate(failures):
            x, f = (b'\x02' + bytes([c, i]) * 16 for c in b'xf')
            rest = [(n, payee)] if to_payee else [(n, x), (x, f), (f, payee)]
            route = [ceiling._edge(us, n, 1)] + [ceiling._edge(a, b, 100 * i + j + 2) for j, (a, b) in enumerate(rest)]
            await alice._process_htlc_log(
                paysession=session, is_forwarding_trampoline=False, is_forwarding=is_forwarding,
                htlc_log=HtlcLog(success=False, amount_msat=5_000_000, route=route, sender_idx=sender_idx,
                                 failure_msg=OnionRoutingFailure(code=code, data=data),
                                 blinded_path=blinded_path, blinded_path_idx=None if blinded_path is None else 0))
        return session.price_climb()

    NO_LIQUIDITY = (OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, bytes(2))

    async def test_p3_only_failures_for_liquidity_count(self):
        """P3 (plan P1): eleven temporary channel failures: 0.2. Eleven times the next peer unknown, or an outdated fee: 0; and
        with ten temporary channel failures among them still 0."""
        self.assertAlmostEqual(0.2, await self._climb_after(*[(*self.NO_LIQUIDITY, False)] * 11))
        for code, data in ((OnionFailureCode.UNKNOWN_NEXT_PEER, b''), (OnionFailureCode.FEE_INSUFFICIENT, bytes(10))):
            self.assertEqual(0, await self._climb_after(*[(code, data, False)] * 11))
            self.assertEqual(0, await self._climb_after(*[(code, data, False), (*self.NO_LIQUIDITY, False)] * 10))

    async def test_p3b_a_failure_of_the_last_channel_counts(self):
        """P3 (edit E1): eleven temporary channel failures on channels into the recipient itself (record_failed_direction
        leaves those out): 0.2."""
        self.assertAlmostEqual(0.2, await self._climb_after(*[(*self.NO_LIQUIDITY, True)] * 11))

    async def test_p3c_a_failure_beyond_our_partner_counts(self):
        """P3 (plan P1: any node on the way; review B1): the same partner n every time, and eleven different nodes after it (the
        senders of the errors) had no liquidity: 0.2."""
        self.assertAlmostEqual(0.2, await self._climb_after(*[(*self.NO_LIQUIDITY, False)] * 11, sender_idx=1))

    async def test_p3d_a_failure_counts_while_other_parts_are_in_flight(self):
        """P3 (plan P1: every part on its own; review A, R2): eleven failures, three other parts of the payment in flight: 0.2."""
        self.assertAlmostEqual(0.2, await self._climb_after(*[(*self.NO_LIQUIDITY, False)] * 11, parts_in_flight=3))

    async def test_p3e_a_failure_on_the_way_to_a_blinded_path_counts(self):
        """P3 (review B3): eleven failures of parts along a blinded path, before its introduction node: 0.2."""
        introduction_node = ECPrivkey(sha256('ip')).get_public_key_bytes()
        path = bolt12.blinded_path(introduction_node, bolt12.payinfo(base=1000, ppm=1000, cltv=221))
        self.assertAlmostEqual(0.2, await self._climb_after(*[(*self.NO_LIQUIDITY, False)] * 11, blinded_path=path))

    async def test_p10_not_when_forwarding(self):
        """P10 (plan P1): eleven temporary channel failures of a payment we forward: 0."""
        self.assertEqual(0, await self._climb_after(*[(*self.NO_LIQUIDITY, False)] * 11, is_forwarding=True))


class TestTheWayToTheSearch(test_lnpeer.TestPeer):
    """P5 (plan P3 + P5, edit E4): what the payment says gets to every search of the liquidity penalties: of an ordinary part and
    of one along a blinded path, in the first search, in none for the lowest fees, and in the last one with lower penalties"""
    _setup = bolt12.TestBolt12Payment._setup
    _script_ip = bolt12.TestBolt12Payment._script_ip
    _fake_requests = bolt12.TestBolt12Payment._fake_requests
    _pay = bolt12.TestBolt12Payment._pay
    _run = bolt12.TestBolt12Payment._run
    invoice = bolt12.TestBolt12Payment.invoice
    offer_pay = bolt12.TestBolt12Payment.offer_pay
    fulfill = bolt12.TestBolt12Payment.fulfill

    async def test_p5a_all_three_searches_of_an_ordinary_part(self):
        """The invoice of test_lnwallet's "found with lower penalties": the budget of 32 000 msat makes three searches."""
        climbs = _Climbs(self)
        with mock.patch.object(PaySession, 'price_climb', lambda session: 2.2):
            _channels, searches = await wallet_cells.TestLNWallet._create_routes_with_route_hints(
                self, [[(None, 2200)], [(bytes([2]) + b'y' * 32, 0), (None, 1900)],
                       [(bytes([2]) + b'p' * 32, 0), (bytes([2]) + b'q' * 32, 0), (None, 1800)]],
                carol_to_x_fee_msat=30_000, budget_msat=32_000)
        self.assertEqual([(32_000, 1), (None, 0), (32_000, 0.25)], searches)
        self.assertEqual([{2.2}, {0}, {2.2}], climbs.passes)

    async def test_p5b_a_part_along_a_blinded_path(self):
        """alice - x - ip, the introduction node of the invoice's one path. Expected: paid, one search, with the climb."""
        self._setup(bolt12.VIA_X)
        self._fake_requests()
        self.invoices = [self.invoice([bolt12.blinded_path(self.ip, bolt12.payinfo(base=1000, ppm=1000, cltv=221))])]
        climbs = _Climbs(self)
        with mock.patch.object(PaySession, 'price_climb', lambda session: 2.2):
            result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([{2.2}], climbs.passes)


class TestThePartsOfAPayment(test_lnpeer.TestPeer):
    _setup = ceiling.TestReverseSideOfSharesByAmount._setup

    async def test_p5d_every_part_in_both_passes_of_a_configuration(self):
        """P5 (plan P6: the parts of one round see one count; review A F1, B2, B4). C3k's configuration, 90 000 000 msat over bob
        and 10 000 000 over carol, is routed twice, by amount and with equal shares. Before that 25 htlcs of the payment failed,
        21 of them for liquidity: 0.2 * (21 - 10) = 2.2 for each of the four searches, and the log tells the two numbers apart."""
        self._setup()
        handed, orig = [], self.alice.create_route_for_single_htlc

        def create_route_for_single_htlc(**kwargs):
            handed.append((kwargs['amount_msat'], round(kwargs['price_climb'], 9)))
            return orig(**kwargs)
        self.alice.create_route_for_single_htlc = create_route_for_single_htlc
        records = ceiling._LogRecords()
        logging.getLogger('electrum').addHandler(records)
        self.addCleanup(logging.getLogger('electrum').removeHandler, records)
        lnaddr, _invoice = self.prepare_invoice(self.dave, amount_msat=100_000_000, include_routing_hints=False)
        session = PaySession(
            payment_hash=lnaddr.paymenthash, payment_secret=lnaddr.payment_secret, initial_trampoline_fee_level=0,
            invoice_features=lnaddr.get_features(), r_tags=lnaddr.get_routing_info(),
            min_final_cltv_delta=lnaddr.get_min_final_cltv_delta(), amount_to_pay=100_000_000,
            invoice_pubkey=lnaddr.pubkey.serialize(), uses_trampoline=False)
        session.num_failed_htlcs, session.num_failed_for_liquidity = 25, 21
        routes = [r async for r in self.alice.create_routes_for_payment(
            paysession=session, amount_msat=100_000_000, budget=self.budget, we_are_forwarding=False)]
        self.assertEqual(2, len(routes))
        self.assertEqual([(90_000_000, 2.2), (10_000_000, 2.2)] * 2, handed)
        self.assertEqual(['after 25 failed htlcs; price climb 2.2, after 21 failures for liquidity'],
                         [m.split(', ', 1)[1] for m in records.messages() if 'price climb' in m])


class _FortyDry(test_lnpeer.TestPeer):
    """alice pays dave 46 000 000 msat. bob, her partner, has 40 channels at 1000 msat + 1 ppm to 40 different nodes, each with a
    way of its own to dave at that price: alice - bob - xi - zi - dave. Alice's map has them; bob has no liquidity in any
    (he answers temporary channel failure)."""
    WAYS = 40

    def _setup(self, graph_definition):
        self.graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(graph_definition))
        self.alice, self.bob, self.dave = (self.graph.workers[name] for name in ('alice', 'bob', 'dave'))
        self.name_of = {w.node_keypair.pubkey: name for name, w in self.graph.workers.items()}
        for (a, b), chans in self.graph.channels.items():
            if a < b and 'alice' not in (a, b):
                for ab, ba in zip(chans, self.graph.channels[(b, a)]):
                    test_lnpeer.inject_chan_into_gossipdb(channel_db=self.alice.channel_db, chanAB=ab, chanBA=ba)
        dry = set()
        for i in range(self.WAYS):
            x, z = (ECPrivkey(sha256(f'{c}{i}')).get_public_key_bytes() for c in 'xz')
            self.name_of.update({x: f'x{i}', z: f'z{i}'})
            hops = [self.bob.node_keypair.pubkey, x, z, self.dave.node_keypair.pubkey]
            for j, (a, b) in enumerate(zip(hops, hops[1:])):
                self._announce(ShortChannelID.from_components(700_000, i, j), a, b)
            dry.add(ShortChannelID.from_components(700_000, i, 0))
        orig = self.bob._maybe_forward_htlc

        async def fwd(*, incoming_chan, htlc, processed_onion):
            if processed_onion.next_chan_scid in dry:
                raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=bytes(2))
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        self.bob._maybe_forward_htlc = fwd
        self.handed = []  # the price_climb of every route search
        orig_route = self.alice.create_route_for_single_htlc

        def create_route_for_single_htlc(**kwargs):
            self.handed.append(kwargs['price_climb'])
            return orig_route(**kwargs)
        self.alice.create_route_for_single_htlc = create_route_for_single_htlc

    def _announce(self, short_channel_id, a: bytes, b: bytes):
        n1, n2 = sorted((a, b))
        common = {'short_channel_id': short_channel_id, 'chain_hash': constants.net.rev_genesis_bytes()}
        self.alice.channel_db.add_channel_announcements({
            **common, 'node_id_1': n1, 'node_id_2': n2, 'bitcoin_key_1': n1, 'bitcoin_key_2': n2, 'len': 0, 'features': b''}, trusted=True)
        for flags in (b'\x00', b'\x01'):
            self.alice.channel_db.add_channel_update({
                **common, 'message_flags': b'\x00', 'channel_flags': flags, 'cltv_expiry_delta': 144, 'htlc_minimum_msat': 1,
                'fee_base_msat': 1000, 'fee_proportional_millionths': 1, 'timestamp': 0}, verify=False)

    async def _run(self, scenario):
        async def f():
            async with OldTaskGroup() as group:
                for peer in self.graph.peers.values():
                    await group.spawn(peer._message_loop())
                    await group.spawn(peer.htlc_switch())
                for peer in self.graph.peers.values():
                    await peer.initialized
                await group.spawn(scenario())
        with self.assertRaises(Done):
            await f()

    async def _pay(self, *, attempts: int, climbs=True) -> tuple:
        """(paid, the ways of the attempts), on a path finder that knows nothing of earlier payments"""
        self.alice.network.path_finder.reset_liquidity_hints()
        self.handed.clear()
        _lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=AMOUNT, include_routing_hints=False)
        with contextlib.nullcontext() if climbs else mock.patch.object(PaySession, 'price_climb', lambda session: 0):
            paid, log = await self.alice.pay_invoice(invoice, attempts=attempts)
        return paid, ['-'.join(self.name_of[e.end_node] for e in h.route) for h in log]


_CHAN, _DEAR = low_fee_channel, {**low_fee_channel, 'local_base_fee_msat': 0, 'local_fee_rate_millionths': 500}
_REST = {'y': {'channels': {'w': [_CHAN]}, 'config': FORWARDS}, 'w': {'channels': {'dave': [_CHAN]}, 'config': FORWARDS}, 'dave': {}}
# the way that works, as long as the dry ones, its first channel after our partner at 500 ppm: over another channel of ours, or
# over the same partner
OVER_CAROL = {'alice': {'channels': {'bob': [_CHAN], 'carol': [_CHAN]}}, 'bob': {'channels': {}, 'config': FORWARDS},
              'carol': {'channels': {'y': [_DEAR]}, 'config': FORWARDS}, **_REST}
OVER_BOB = {'alice': {'channels': {'bob': [_CHAN]}}, 'bob': {'channels': {'y': [_DEAR]}, 'config': FORWARDS}, **_REST}
ONLY_DRY = {'alice': {'channels': {'bob': [_CHAN]}}, 'bob': {'channels': {}, 'config': FORWARDS}, 'dave': {}}


class TestAPartnerWithoutLiquidity(_FortyDry):

    async def _paid_at_the_22nd(self, graph, way):
        self._setup(graph)

        records = ceiling._LogRecords()
        logging.getLogger('electrum').addHandler(records)
        self.addCleanup(logging.getLogger('electrum').removeHandler, records)

        async def scenario():
            paid, ways = await self._pay(attempts=34)
            lines = [m.split('; ')[1] for m in records.messages() if '; price climb ' in m]
            self.assertEqual(['price climb 1.8, after 19 failures for liquidity', 'price climb 0.0, after 20 failures for liquidity',
                              'price climb 2.2, after 21 failures for liquidity'], lines[-3:])
            self.assertIs(True, paid)
            self.assertEqual(22, len(ways))
            self.assertEqual(way, ways[-1])
            self.assertEqual(21, len({w for w in ways[:-1] if w.startswith('bob-x')}))
            expected = [0] * 11 + [0.2, 0, 0.6, 0, 1.0, 0, 1.4, 0, 1.8, 0, 2.2]
            self.assertEqual(expected, [round(c, 9) for c in self.handed])
            # as it was: as many attempts as fit in the time of a payment, all of them at the channels without liquidity
            paid, ways = await self._pay(attempts=34, climbs=False)
            self.assertIs(False, paid)
            self.assertEqual(34, len({w for w in ways if w.startswith('bob-x')}))
            raise Done()
        await self._run(scenario)

    async def test_p11_the_way_over_another_channel_of_ours(self):
        """P11 (acceptance 1a, P2). The way over carol costs 23 001 - 1046 = 21 955 msat more. After n failures the climb takes
        9600 * (1 + n / 10) * 0.2 * (n - 10) * (0.5875 - 0.1822) off that: enough when (1 + n / 10) * 0.2 * (n - 10) > 5.64.
        n = 19: 2.9 * 1.8 = 5.22; n = 20 does not climb; n = 21: 3.1 * 2.2 = 6.82. Expected: paid at the 22nd attempt, the
        searches after 0 ... 10 failures without a climb; the log tells the climb of each search (edit E9). Without the rule: 34 attempts, all over bob's dry channels."""
        await self._paid_at_the_22nd(OVER_CAROL, 'carol-y-w-dave')

    async def test_p12_the_way_over_the_same_partner(self):
        """P12 (acceptance 1b): the same numbers with bob's 41st channel, to y, at 500 ppm: the partner itself is not avoided."""
        await self._paid_at_the_22nd(OVER_BOB, 'bob-y-w-dave')

    async def test_p8_the_only_way_out_is_tried_on_as_before(self):
        """P8 + P9 (acceptance 2, 5): bob is the only way out and has nothing but the 40 dry channels, all at one price. Expected:
        40 attempts over 40 different ones, in the order without the rule (the same process, so that ties fall the same); what
        is kept of the channels' liquidity is the same; and the second payment starts at no climb."""
        self._setup(ONLY_DRY)

        def kept() -> dict:
            state = self.alice.network.path_finder.liquidity_hints.export_state()
            return {'version': state['version'], 'pairs': [p[:3] + p[4:] for p in state['pairs']],
                    'channels': {s: [a and a[0] for a in amounts] for s, amounts in state['channels'].items()},
                    'nodes': {n: {s: [f[0]] + f[2:] for s, f in failures.items()} for n, failures in state['nodes'].items()}}

        async def scenario():
            paid, before = await self._pay(attempts=40, climbs=False)
            kept_before = kept()
            self.assertEqual({0}, set(self.handed))
            paid_now, now = await self._pay(attempts=40)
            self.assertEqual((False, False), (paid, paid_now))
            self.assertEqual(40, len(set(now)))
            self.assertEqual(before, now)
            self.assertAlmostEqual(5, self.handed[35])  # (premise: it did climb)
            self.assertEqual(kept_before, kept())
            await self._pay(attempts=1)
            self.assertEqual([0], self.handed)
            raise Done()
        await self._run(scenario)
