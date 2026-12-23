"""Platurum (BR-709, track discount-search): path finding that does not miss the discounts for the way in.

A node may give a part of its outgoing fee back for an htlc that arrives over some of its channels. The search runs from the
destination, so it learns that one step late: these cells are about paths that a search which looks at every node once, in the
order of the outgoing fees, does not find, and about the map's list of such ways in (ChannelDB.get_ways_in_with_discount).

In the graphs: s pays, d is paid 100 000 000 msat unless said otherwise. Channels cost what the cell says and nothing where it
says nothing; `back` is a record 55555 with a discount. Fees in msat, worked out by hand in the docstrings. To compare paths, the
search adds penalties: 15 060 for a channel here (5000 + 100 ppm, and 60 for 40 blocks), 500 for the first one."""
import functools
import itertools
import json
import os
import random
import threading
from types import SimpleNamespace
from unittest import mock

from electrum.channel_db import ChannelDB, ChannelInfo, NodeInfo, Policy, UpdateStatus, WaysInWithDiscount
from electrum import lnrouter
from electrum.lnrouter import LNPathFinder, RefusedWaysIn, RouteEdge, _add_early_label, _EarlyLabel
from electrum.lnutil import LnFeatures, NUM_MAX_EDGES_IN_PAYMENT_PATH
from electrum.lnworker import _route_fee_msat

from . import test_inbound_fee as inbound  # (the module, not its classes: pytest would collect those here again)
from .test_inbound_fee import node, payload_of, record, scid, signed_update

AMOUNT = 100_000_000


class _OwnChannel:
    """what path finding asks of a channel of ours, with the messages of a real one; back: the inbound fee the peer states"""
    def __init__(self, number: int, peer: str, *, back=(0, 0), can_send=10**12):
        self.short_channel_id, self.node_id, self.can_send = scid(number), node(peer), can_send
        self.constraints = SimpleNamespace(capacity=10**9)
        self._announcement = inbound._WithChannelDB._announcement(number, 's', peer)
        self._ours = inbound._WithChannelDB._update(number, 's', peer)
        self._theirs = inbound._WithChannelDB._update(number, peer, 's', tail=record(*back) if any(back) else b'')

    def get_local_pubkey(self):
        return node('s')

    def get_remote_update(self):
        return self._theirs

    def get_outgoing_gossip_channel_update(self):
        return self._ours

    def construct_channel_announcement_without_sigs(self):
        return self._announcement, False

    def can_pay(self, amount_msat, *, check_frozen=False):
        return amount_msat <= self.can_send


@functools.lru_cache
def _names() -> dict:
    return {node(chr(c)): chr(c) for c in range(ord('!'), ord('~') + 1)}


class _Search(inbound._WithChannelDB):

    def _map(self, *channels) -> ChannelDB:
        """channels: (number, a, b, fee of a, what b takes for the way in from a, and with one more what a takes from b)"""
        cdb = self._new_cdb()
        cdb.data_loaded.set()  # (an empty file: nothing to load)
        for number, a, b, fee, into_b, *into_a in channels:
            self._add(cdb, number, a, b, ab=dict(base=fee, tail=self._tail(*into_a)), ba=dict(tail=self._tail(into_b)))
        return cdb

    @staticmethod
    def _tail(takes=(0, 0)) -> bytes:
        return record(*takes) if any(takes) else b''

    def _find(self, cdb: ChannelDB, a: str = 's', b: str = 'd', *, finder=None, ours=(), info=None, amount=AMOUNT, **kwargs):
        """(the nodes of the path, the fee), or None"""
        channels = {chan.short_channel_id: chan for chan in ours}
        route = (finder or LNPathFinder(cdb)).find_route(
            nodeA=node(a), nodeB=node(b), invoice_amount_msat=amount, my_sending_channels=channels,
            private_route_edges=kwargs.pop('hints', {}), search_info={} if info is None else info, **kwargs)
        if route is None:
            return None
        names = _names()
        return a + ''.join(names[edge.end_node] for edge in route), _route_fee_msat(route, amount)


class TestDiscountSearch(_Search):

    # p's outgoing fee is 100 000, and it gives 400 ppm of 100 100 000 back for the way in from h: 40 040, so 59 960
    BACK_400 = (0, -400)

    def _two_ways(self, p: int, q: int, back=BACK_400, **kwargs):
        """s - h, h - p - d, h - q - d; p and q: their outgoing fees"""
        return self._map((1, 's', 'h', 0, (0, 0)), (2, 'h', 'p', 0, back), (3, 'p', 'd', p, (0, 0)),
                         (4, 'h', 'q', 0, (0, 0)), (5, 'q', 'd', q, (0, 0)))

    async def test_s1_the_discount_that_is_seen_late(self):
        """S1 (acceptance 1): p 100 000 less 40 040, q 80 000. Expected: over p for 59 960; without the record over q."""
        self.assertEqual(('shpd', 59_960), self._find(self._two_ways(100_000, 80_000)))
        self.assertEqual(('shqd', 80_000), self._find(self._two_ways(100_000, 80_000, back=(0, 0))))

    async def test_s3_the_budget_counts_what_is_given_back(self):
        """S3 (acceptance 2): p and q 100 000. Expected: within 59 960 over p; within 59 959 none, and search_info tells that
        a path was left out for its fee."""
        cdb = self._two_ways(100_000, 100_000)
        self.assertEqual(('shpd', 59_960), self._find(cdb, max_fee_msat=59_960))
        self.assertIsNone(self._find(cdb, max_fee_msat=59_959, info=(info := {})))
        self.assertEqual({'budget_pruned': True}, info)

    async def test_s3_over_the_budget_is_not_in_the_way(self):
        """S3: v - d is 100 000 and v - e - f - d 80 000, which with two channels more costs more in penalties (30 120). v gives
        100 000 back for the way in from x, which leads nowhere. From s there is a way past v too, over five nodes for 88 000.
        Expected: within a budget of 90 000 over e and f for 80 000; without one over v - d for 100 000."""
        cdb = self._map((1, 's', 'v', 0, (0, 0)), (2, 'v', 'd', 100_000, (0, 0)), (3, 'x', 'v', 0, (-100_000, 0)),
                        (4, 'v', 'e', 80_000, (0, 0)), (5, 'e', 'f', 0, (0, 0)), (6, 'f', 'd', 0, (0, 0)),
                        *((10 + i, a, b, 88_000 if a == 'g' else 0, (0, 0)) for i, (a, b) in enumerate(zip('sghijk', 'ghijkd'))))
        self.assertEqual(('svefd', 80_000), self._find(cdb, max_fee_msat=90_000))
        self.assertEqual(('svd', 100_000), self._find(cdb))

    async def test_s4_no_path_over_a_node_twice(self):
        """S4: s - x - d, x takes 1 000 000 and gives it all back for the way in from z; x - z is free. The price of
        s-x-z-x-d would be 0. Expected: s-x-d for 1 000 000; within a budget of 500 000 none, told in search_info."""
        cdb = self._map((1, 's', 'x', 0, (0, 0)), (2, 'x', 'd', 1_000_000, (0, 0)), (3, 'z', 'x', 0, (-1_000_000, 0)))
        self.assertEqual(('sxd', 1_000_000), self._find(cdb))
        self.assertIsNone(self._find(cdb, max_fee_msat=500_000, info=(info := {})))
        self.assertEqual({'budget_pruned': True}, info)

    async def test_s5_a_node_needs_two_paths_at_once(self):
        """S5: u has two ways on: over w for 100 000, and over v for 50 000 and 10 000 to v. It gives up to 100 000 back for
        the way in from x and up to 50 000 for that from y. So over w it is 0 from x and 50 000 from y, over v 10 000 from
        both. y has another way too, over q for 40 000. Expected: from x over w for nothing, from y over v for 10 000."""
        cdb = self._map((1, 'u', 'w', 100_000, (0, 0)), (2, 'w', 'd', 0, (0, 0)),
                        (3, 'u', 'v', 50_000, (0, 0)), (4, 'v', 'd', 10_000, (0, 0)),
                        (5, 'x', 'u', 0, (-100_000, 0)), (6, 'y', 'u', 0, (-50_000, 0)),
                        (7, 'y', 'q', 0, (0, 0)), (8, 'q', 'd', 40_000, (0, 0)), (9, 'a', 'x', 0, (0, 0)), (10, 'b', 'y', 0, (0, 0)))
        self.assertEqual(('axuwd', 0), self._find(cdb, 'a'))
        self.assertEqual(('byuvd', 10_000), self._find(cdb, 'b'))

    async def test_s5_which_paths_are_kept(self):
        """S5 (plan D3): at most three of a node. (key, distance, distance without the fee), in thousands. Expected: of 10/100,
        20/90, 30/80 and a new 15/95 the 30/80 goes; a new 40/70 is not taken; one that was looked at stays, then the worst of
        the others goes; a new one that is as good as others in both takes their place, but not that of one looked at."""
        def label(key, distance, looked_at=None):
            return _EarlyLabel(key=key, distance=distance, distance_without_fee=key, looked_at=looked_at)

        def add(kept, new):
            added = _add_early_label(kept, new)
            return added, [k.key for k in kept]
        kept = [label(10, 100), label(20, 90), worst := label(30, 80)]
        self.assertEqual((False, [10, 20, 30]), add(kept, label(40, 70)))
        self.assertEqual((True, [10, 20, 15]), add(kept, label(15, 95)))
        self.assertEqual([False, False, False, True], [k.dropped for k in (*kept, worst)])
        kept = [label(10, 100), label(20, 90), label(30, 80, looked_at=set())]
        self.assertEqual((True, [10, 30, 15]), add(kept, label(15, 95)))
        kept = [label(10, 100, looked_at=set()), label(20, 90), label(30, 80)]
        self.assertEqual((True, [10, 9]), add(kept, label(9, 75)))
        self.assertEqual((False, [10, 9]), add(kept, label(12, 75)))

    async def test_s6_a_circular_payment(self):
        """S6 (acceptance 4): s pays itself over its channel with h, back over its channel with r (known as a hint); between
        them p and q as in S1. Expected: over p for 59 960, and s only at both ends."""
        cdb = self._map((2, 'h', 'p', 0, self.BACK_400), (3, 'p', 'r', 100_000, (0, 0)),
                        (4, 'h', 'q', 0, (0, 0)), (5, 'q', 'r', 80_000, (0, 0)))
        hint = RouteEdge(start_node=node('r'), end_node=node('s'), short_channel_id=scid(9), fee_base_msat=0,
                         fee_proportional_millionths=0, cltv_delta=40, node_features=0)
        self.assertEqual(('shprs', 59_960), self._find(
            cdb, 's', 's', ours=[_OwnChannel(1, 'h')], hints={scid(9): hint}))

    async def test_s7_a_dry_direction_is_that_of_the_path_itself(self):
        """S7: p over v for 100 000 (all given back for the way in from h) or over w for 50 000 and 10 000 to w (50 000 given
        back). Expected: over v for nothing; if h is dry toward v, over w for 10 000."""
        cdb = self._map((1, 's', 'h', 0, (0, 0)), (2, 'h', 'p', 0, (-100_000, 0)),
                        (3, 'p', 'v', 100_000, (0, 0)), (4, 'v', 'd', 0, (0, 0)),
                        (5, 'p', 'w', 50_000, (0, 0)), (6, 'w', 'd', 10_000, (0, 0)))
        self.assertEqual(('shpvd', 0), self._find(cdb))
        self.assertEqual(('shpwd', 10_000), self._find(cdb, dry_directions={node('h'): {node('v'): AMOUNT}}))

    async def test_s8_the_discount_of_our_own_peer(self):
        """S8 (acceptance 5): s has two channels with p and one with q; p (100 000 out) gives 400 ppm back on one of its two and
        told only us; for the way in from x it gives 10 ppm back and told everybody, or nothing. q takes 80 000. Expected: over
        that channel for 59 960, whether the channels are announced or not (then the map has them, without policies); if it
        cannot carry the fee over q, and with a budget of 60 000 none, which is told."""
        for announced, from_x in itertools.product((False, True), ((0, 0), (0, -10))):
            with self.subTest(announced=announced, from_x=from_x):
                cdb = self._map((3, 'p', 'd', 100_000, (0, 0)), (5, 'q', 'd', 80_000, (0, 0)), (6, 'x', 'p', 0, from_x))
                ours = [_OwnChannel(1, 'p'), _OwnChannel(2, 'p', back=self.BACK_400), _OwnChannel(4, 'q')]
                if announced:
                    for number, peer in ((1, 'p'), (2, 'p'), (4, 'q')):
                        cdb.add_channel_announcements(payload_of(self._announcement(number, 's', peer)), trusted=True)
                self.assertEqual(('spd', 59_960), self._find(cdb, ours=ours))
                ours[1].can_send = AMOUNT + 59_960
                self.assertEqual(('spd', 59_960), self._find(cdb, ours=ours, max_fee_msat=60_000))
                ours[1].can_send = AMOUNT + 59_959
                self.assertEqual(('sqd', 80_000), self._find(cdb, ours=ours))
                self.assertIsNone(self._find(cdb, ours=ours[1:2], max_fee_msat=60_000, info=(info := {})))
                self.assertEqual({'budget_pruned': True}, info)

    async def test_s9_halves_of_opposite_sign(self):
        """S9 (check E1): h - p is the only way, p 5000 out, +1000 msat and -1 ppm for the way in: 1000 - 100 = 900 more.
        Expected: 5900, also within that budget, and where there is a dearer way, over q for 80 000. Then p 100 000 out, -60 000 msat and +500 ppm, against q's 95 000: for
        100 000 000 it is -60 000 + 50 050 (of 100 100 000), so over p for 90 050; for 200 000 000 -60 000 + 100 050, so over q."""
        cdb = self._map((1, 's', 'h', 0, (0, 0)), (2, 'h', 'p', 0, (1000, -1)), (3, 'p', 'd', 5000, (0, 0)))
        self.assertEqual(('shpd', 5900), self._find(cdb))
        self.assertEqual(('shpd', 5900), self._find(cdb, max_fee_msat=5900))
        self.assertEqual(('shpd', 5900), self._find(self._two_ways(5000, 80_000, back=(1000, -1))))
        cdb = self._two_ways(100_000, 95_000, back=(-60_000, 500))
        self.assertEqual(('shpd', 90_050), self._find(cdb))
        self.assertEqual(('shqd', 95_000), self._find(cdb, amount=2 * AMOUNT))

    async def test_s12_a_refused_way_in_is_not_looked_at_early(self):
        """S12 (BR-699; fix round 1): S1's prices, and p refused what we pay it for the way in from h: that way, or every way
        into p. Expected: over q for 80 000."""
        cdb = self._two_ways(100_000, 80_000)
        for refused in (dict(channels=frozenset({(scid(2), node('p'))})), dict(nodes=frozenset({node('p')}))):
            with self.subTest(**refused):
                self.assertEqual(('shqd', 80_000), self._find(cdb, refused_ways_in=RefusedWaysIn(**refused)))

    def _chain(self, length: int, *, all_give_back: bool) -> ChannelDB:
        """a way from s to d of `length` channels, over A, B, C ... The node after s takes 100 000 and gives 400 ppm back for the
        way in from s, the others are free; or each of them takes 100 000 and gives it all back. Beside it s - q - d for 80 000"""
        middle = [chr(c) for c in range(ord('A'), ord('~')) if chr(c) not in 'sqd'][:length - 1]
        channels = [(number, a, b, 0, (0, 0)) for number, (a, b) in enumerate(zip(['s', *middle], [*middle, 'd']), start=10)]
        if all_give_back:
            channels = [(n, a, b, 0 if a == 's' else 100_000, (0, 0) if b == 'd' else (-100_000, 0)) for n, a, b, *_ in channels]
        else:
            channels[0] = (10, 's', 'A', 0, self.BACK_400)
            channels[1] = (11, 'A', 'B', 100_000, (0, 0))
        return self._map((1, 's', 'q', 0, (0, 0)), (2, 'q', 'd', 80_000, (0, 0)), *channels)

    async def test_s13_the_longest_path_a_payment_takes(self):
        """S13 (fix round 1): a payment takes at most 20 channels. Without penalties. Expected: a way of 20 is found over its
        discount at the first node after s, for 59 960; of 21 it is not looked for, over q for 80 000."""
        self.assertEqual(20, NUM_MAX_EDGES_IN_PAYMENT_PATH)
        self.assertEqual(('sABCDEFGHIJKLMNOPQRSd', 59_960), self._find(self._chain(20, all_give_back=False), penalty_weight=0))
        self.assertEqual(('sqd', 80_000), self._find(self._chain(21, all_give_back=False), penalty_weight=0))

    async def test_s13_a_long_chain_of_discounts_is_left_early(self):
        """S13 (fix round 1): 50 channels, every node between takes 100 000 and gives it all back, so all of them cost nothing
        to a search that looks early. Without penalties. Expected: looked at early are the 19 nodes nearest to d, the longest of
        their paths with one channel more has 20; and over q for 80 000. (The others in their own turn, after s is found.)"""
        cdb = self._chain(50, all_give_back=True)
        looked_at = []

        def add(kept, label):
            looked_at.append(label)
            return _add_early_label(kept, label)
        with mock.patch.object(lnrouter, '_add_early_label', side_effect=add):
            self.assertEqual(('sqd', 80_000), self._find(cdb, penalty_weight=0))
        self.assertEqual(19, len(looked_at))

    # -- the examples of the design (notes/design/inbound-fee-search) --

    async def test_g1_a_discount_nobody_on_the_way_gets(self):
        """v - d 100 000, v - w - d 20 000. v gives 100 000 back, but only for the way in from x, which leads nowhere. (Looking
        at v once, but early, would give 100 000.) Expected: s-v-w-d for 20 000."""
        cdb = self._map((1, 's', 'v', 0, (0, 0)), (2, 'v', 'd', 100_000, (0, 0)), (3, 'x', 'v', 0, (-100_000, 0)),
                        (4, 'v', 'w', 0, (0, 0)), (5, 'w', 'd', 20_000, (0, 0)))
        self.assertEqual(('svwd', 20_000), self._find(cdb))

    async def test_g2_after_the_last_discount_is_gone(self):
        """v has four ways on, for 90 + 10, 70 + 20, 50 + 30 and 30 + 40 thousand (its own fee and the next node's). It gave
        100 000 back for the way in from x and has taken that back. Expected: 70 000, and the list is empty. (Only the list can
        go red for a discount that is kept there: every node is looked at in its own turn too, so the path is the same.)"""
        cdb = self._map((1, 's', 'v', 0, (0, 0)), (2, 'x', 'v', 0, (-100_000, 0)),
                        *((10 + i, 'v', w, own, (0, 0)) for i, (w, own) in enumerate(
                            (('e', 90_000), ('f', 70_000), ('g', 50_000), ('h', 30_000)))),
                        *((20 + i, w, 'd', fee, (0, 0)) for i, (w, fee) in enumerate(
                            (('e', 10_000), ('f', 20_000), ('g', 30_000), ('h', 40_000)))))
        self.assertEqual({node('v')}, set(cdb.get_ways_in_with_discount()))
        cdb.add_channel_update(payload_of(self._update(2, 'v', 'x', timestamp=1_700_000_100)), verify=False)
        self.assertEqual({}, cdb.get_ways_in_with_discount())
        self.assertEqual(('svhd', 70_000), self._find(cdb))

    async def test_g3_known_limit_rings(self):
        """The known limit (check E2), recorded and not promised: a cheaper answer is progress. s - u, u - d 200 000, x - d
        50 000, u - x free both ways; u gives 200 000 back for the way in from x. x gets the free path over u, which u cannot
        take, and forgets its own for 50 000. Expected: 200 000 (50 000 is possible), at no penalties too. But where the budget
        rules that out, the search without early looks finds the 50 000: a payment does not end for this (E12).
        And the design's third example: v - d 120 000 where u - d is 200 000 and u gives 150 000 back for the way in from v; the
        discount of v itself, 10 000 from y, changes nothing: 200 000, within 150 000 it is 120 000."""
        ring = self._map((1, 's', 'u', 0, (0, 0)), (2, 'u', 'd', 200_000, (0, 0)), (3, 'x', 'd', 50_000, (0, 0)),
                         (4, 'x', 'u', 0, (-200_000, 0)))
        self.assertEqual(('sud', 200_000), self._find(ring))
        self.assertEqual(('sud', 200_000), self._find(ring, penalty_weight=0))
        self.assertEqual(('suxd', 50_000), self._find(ring, max_fee_msat=100_000))
        third = self._map((1, 's', 'u', 0, (0, 0)), (2, 'u', 'd', 200_000, (0, 0)), (3, 'v', 'u', 0, (-150_000, 0)),
                          (4, 'v', 'd', 120_000, (0, 0)), (5, 'y', 'v', 0, (-10_000, 0)))
        self.assertEqual(('sud', 200_000), self._find(third))
        self.assertEqual(('suvd', 120_000), self._find(third, max_fee_msat=150_000))

    # -- E12: where there is a path without looking early, there is one --

    async def test_e12_a_channel_that_does_not_take_so_little(self):
        """s - g - h, h - p - d 100 000 less 40 040, h - q - d 80 000; h takes 100 000 for the way in from p; g - h takes no
        htlc below 100 070 000. h is reached over p first, for 100 059 960. Expected: over q, 100 080 000, for 80 000."""
        cdb = self._map((1, 's', 'g', 0, (0, 0)), (3, 'h', 'p', 0, self.BACK_400, (100_000, 0)), (4, 'p', 'd', 100_000, (0, 0)),
                        (5, 'h', 'q', 0, (0, 0)), (6, 'q', 'd', 80_000, (0, 0)))
        self._add(cdb, 2, 'g', 'h', ab=dict(htlc_min=100_070_000))
        self.assertEqual(('sghqd', 80_000), self._find(cdb))
        self.assertEqual(('sghqd', 80_000), self._find(cdb, max_fee_msat=500_000))

    async def test_e12_how_often_is_searched(self):
        """A search that ends without a path runs once more, without early looks, if it had any to make. s has no channel here.
        Expected: twice, the second time with an empty list, whether the discount is in the map or of our own peer; once if
        the map has none, or there is no amount (an onion message), or a path is found."""
        def searches(cdb, a, **kwargs):
            finder = LNPathFinder(cdb)
            with mock.patch.object(finder, 'get_shortest_path_hops', wraps=finder.get_shortest_path_hops) as search:
                self._find(cdb, a, finder=finder, **kwargs) if kwargs.get('amount', 1) else finder.find_path_for_onion_message(
                    nodeA=node(a), nodeB=node('d'))
            return [len(call.kwargs['ways_in_with_discount']) for call in search.call_args_list]
        channels = (2, 'h', 'p', 0), (3, 'p', 'd', 100_000, (0, 0))
        with_discount = self._map((*channels[0], self.BACK_400), channels[1])
        without = self._map((*channels[0], (0, 0)), channels[1])
        self.assertEqual([1, 0], searches(with_discount, 's'))
        self.assertEqual([1], searches(with_discount, 'h'))
        self.assertEqual([0], searches(with_discount, 's', amount=None))
        self.assertEqual([0], searches(without, 's'))
        self.assertEqual([1, 0], searches(without, 's', ours=[_OwnChannel(1, 'p', back=self.BACK_400, can_send=0)]))

    # -- against something that is not this search --

    async def test_s10_recorded_paths_without_discounts(self):
        """S10 (acceptance 3): the paths, fees and flags of a search without discounts are those that version 1.4.6 (d8788f073)
        found on the same seeded maps, recorded once from its code. (One in three has surcharges; budgets, dry directions,
        liquidity hints, nodes without the var_onion feature.)"""
        with open(os.path.join(os.path.dirname(__file__), 'discount_search_paths_of_1_4_6.json')) as f:
            recorded = json.load(f)
        self.assertEqual(NUM_RECORDED, len(recorded))
        for seed, expected in enumerate(recorded):
            with self.subTest(seed=seed):
                self.assertEqual(expected, recorded_search(LNPathFinder, random_map(seed), seed))

    async def test_s11_the_cheapest_of_all_paths(self):
        """S11: on seeded maps with discounts on 40 % of the directions, against all paths, priced here with a rounding of its own.
        Without penalties the search has to find the least fee of all. Expected: it does, but for the seeds in LIMITS (what it
        finds, what is possible: rings, see g3). Without early looks it misses the cheapest one often: the maps are not too easy."""
        # 175: the way s-b-a-e-d. a gets a cheaper path first, over b, which b cannot take. (1.4.6: 196 205)
        LIMITS = {175: (150_011, 149_003)}
        dearer, looked_at, dearer_without = {}, 0, 0
        for seed in range(400):
            cdb = random_map(seed, discounts=.4)
            fees = {path: fee_of(cdb, path) for path in all_paths(cdb, 's', 'd')}
            found = self._find(cdb, penalty_weight=0)
            if not fees:
                self.assertIsNone(found)
                continue
            looked_at += 1
            self.assertIn(found[1], [fee for path, fee in fees.items() if 's' + ''.join(b for _n, _a, b in path) == found[0]])
            if found[1] != min(fees.values()):
                dearer[seed] = found[1], min(fees.values())
            with mock.patch.object(cdb, 'get_ways_in_with_discount', return_value={}):
                dearer_without += self._find(cdb, penalty_weight=0)[1] > min(fees.values())
        self.assertGreater(looked_at, 300)
        self.assertGreater(dearer_without, 20)
        self.assertEqual(LIMITS, dearer)

    async def test_b_a_node_without_the_onion_we_need_is_left_out(self):
        """Saving B: p (free) announced features without var_onion, q (5000) with it. Expected: over q, for payments and their
        searches one after another; over p once it announces the feature."""
        cdb = self._two_ways(0, 5000, back=(0, 0))
        finder = LNPathFinder(cdb)

        def announce(name, features):
            cdb._nodes[node(name)] = NodeInfo(node_id=node(name), features=int(features), timestamp=0, alias='', raw=None)
        for name, features in (('h', LnFeatures.VAR_ONION_OPT), ('q', LnFeatures.VAR_ONION_REQ), ('p', 0)):
            announce(name, features)
        for _ in range(2):
            self.assertEqual(('shqd', 5000), self._find(cdb, finder=finder))
        announce('p', LnFeatures.VAR_ONION_OPT)
        self.assertEqual(('shpd', 0), self._find(cdb, finder=finder))


# -- seeded maps --

NUM_RECORDED = 120
NAMES = 'sabcefgd'


def _map_without_file() -> ChannelDB:
    """only what path finding reads"""
    cdb = ChannelDB.__new__(ChannelDB)
    cdb.data_loaded = SimpleNamespace(is_set=lambda: True)
    cdb.lock = threading.RLock()
    cdb._channels, cdb._policies, cdb._nodes, cdb._channels_for_node = {}, {}, {}, {}
    cdb._refused_discounts, cdb._channel_updates_for_private_channels = set(), {}
    cdb._ways_in_with_discount, cdb._nodes_with_stale_discounts = {}, set()
    return cdb


def random_map(seed: int, *, discounts: float = 0):
    rng = random.Random(seed)
    cdb = _map_without_file()
    names = NAMES[:rng.randrange(4, 8)] + 'd'
    pairs = [pair for pair in itertools.combinations(names, 2) if pair != ('s', 'd')]
    for number, (a, b) in enumerate(rng.sample(pairs, min(len(pairs), rng.randrange(len(names), 2 * len(names))))):
        cdb._channels[scid(number)] = ChannelInfo(scid(number), *sorted((node(a), node(b))), None)
        for x in (a, b):
            takes = 0, 0
            if rng.random() < discounts:
                takes = -rng.randrange(0, 20_000), -rng.randrange(0, 1500)
            elif not discounts and seed % 3 == 0 and rng.random() < .3:
                takes = rng.randrange(0, 20_000), rng.randrange(0, 1500)
            cdb._policies[(node(x), scid(number))] = Policy(
                key=bytes(scid(number)) + node(x), cltv_delta=rng.choice([40, 80, 144]), htlc_minimum_msat=1,
                htlc_maximum_msat=10**12, fee_base_msat=rng.randrange(0, 60_000), fee_proportional_millionths=rng.randrange(0, 2000),
                channel_flags=0, message_flags=1, timestamp=0, raw=None,
                inbound_fee_base_msat=takes[0], inbound_fee_proportional_millionths=takes[1])
            cdb._channels_for_node.setdefault(node(x), set()).add(scid(number))
            cdb._nodes_with_stale_discounts.add(node(x))
    return cdb


def recorded_search(finder_class, cdb, seed: int) -> list:
    """[the channels of the path or None, its cost and fee, whether the budget left something out]"""
    rng = random.Random(f'search {seed}')
    finder = finder_class(cdb)
    names = {node(x): x for x in NAMES}
    for (start, number), _policy in list(cdb._policies.items()):
        channel = cdb._channels[number]
        end = channel.node2_id if channel.node1_id == start else channel.node1_id
        kind = rng.randrange(12)
        if kind == 0:
            finder.liquidity_hints.update_cannot_send(start, end, number, amount_msat=2 * AMOUNT)
        elif kind == 1:
            finder.liquidity_hints.update_can_send(start, end, number, amount_msat=2 * AMOUNT)
    middle = [x for x in NAMES[1:-1]]
    for x in middle:
        if rng.random() < .15:
            cdb._nodes[node(x)] = NodeInfo(node(x), rng.choice([0, 1 << 9, 1 << 8]), 0, '', None)
    dry = {node(rng.choice(middle)): {node(rng.choice(middle + ['d'])): AMOUNT}} if rng.random() < .3 else None
    info = {}
    route = finder.find_route(
        nodeA=node('s'), nodeB=node('d'), invoice_amount_msat=AMOUNT, my_sending_channels={}, private_route_edges={},
        max_fee_msat=rng.choice([None, 50_000, 120_000, 200_000]), penalty_weight=rng.choice([1, 1, 0, .25, 3]),
        dry_directions=dry, search_info=info)
    return [route and [int.from_bytes(e.short_channel_id, 'big') for e in route], route and names[route[0].end_node],
            route and _route_fee_msat(route, AMOUNT), bool(info.get('budget_pruned'))]


def all_paths(cdb, a: str, b: str):
    """[(channel, from, to)] of every way from a to b that is nowhere twice"""
    names = {node(x): x for x in NAMES}
    ways = {}
    for number, channel in cdb._channels.items():
        x, y = names[channel.node1_id], names[channel.node2_id]
        ways.setdefault(x, []).append((number, y))
        ways.setdefault(y, []).append((number, x))

    def go(at, seen, path):
        if at == b:
            yield tuple(path)
            return
        for number, to in ways.get(at, ()):
            if to not in seen:
                yield from go(to, seen | {to}, [*path, (number, at, to)])
    return go(a, {a}, [])


def fee_of(cdb, path) -> int:
    """what the nodes between take, the discount rounded down, a surcharge up (inbound-fee D1)"""
    amount = AMOUNT
    for (number_in, _a, x), (number_out, _x, _b) in reversed(list(zip(path, path[1:]))):
        out, way_in = cdb._policies[(node(x), number_out)], cdb._policies[(node(x), number_in)]
        fee = out.fee_base_msat + amount * out.fee_proportional_millionths // 10**6
        rate = way_in.inbound_fee_proportional_millionths
        part, rest = divmod((amount + fee) * abs(rate), 10**6)
        fee += way_in.inbound_fee_base_msat + (-part if rate < 0 else part + bool(rest))
        amount += max(0, fee)
    return amount - AMOUNT


class TestWaysInWithDiscount(_Search):
    """acceptance 5: the list follows the map without a restart. p has ways in from a (1), b (2) and c (3)."""

    T = 1_700_000_000

    def _p(self, **back) -> ChannelDB:
        return self._map(*((number, x, 'p', 0, back.get(x, (0, 0))) for number, x in ((1, 'a'), (2, 'b'), (3, 'c'))))

    def _hear(self, cdb, number: int, x: str, back=(0, 0), *, after: int = 100):
        """a newer update of p for the way in from x"""
        self.assertIn(cdb.add_channel_update(
            payload_of(self._update(number, 'p', x, tail=self._tail(back), timestamp=self.T + after)), verify=False),
            (UpdateStatus.GOOD, UpdateStatus.UNCHANGED))

    def _listed(self, cdb) -> dict:
        """{node: (largest base, largest rate given back, {(base, rate): the nodes and channels})}"""
        names = {node(x): x for x in 'abcpq'}
        return {names[n]: (ways.max_base_msat, ways.max_proportional_millionths, {
            price: sorted(names[start] + str(int.from_bytes(number, 'big')) for start, number in channels)
            for price, channels in ways.channels.items()}) for n, ways in cdb.get_ways_in_with_discount().items()}

    async def test_i1_loading_the_file(self):
        """I1: the tables as 1.4.6 fills them (the raw messages). Expected: after load_data the way in from a is listed."""
        cdb = self._new_cdb(folder='same')
        await cdb._db_save_channel(scid(1), self._announcement(1, 'a', 'p'))
        await cdb._db_save_policy(scid(1) + node('p'), self._update(1, 'p', 'a', tail=record(-7, -400)))
        await cdb._db_save_policy(scid(1) + node('a'), self._update(1, 'a', 'p', tail=record(7, 400)))
        self.cdbs.remove(cdb)
        await self._stop(cdb)
        cdb = self._new_cdb(folder='same')
        self.assertEqual({}, self._listed(cdb))
        await cdb.load_data()
        self.assertEqual({'p': (7, 400, {(-7, -400): ['a1']})}, self._listed(cdb))

    async def test_i2_a_new_or_larger_discount(self):
        """I2: none, then one from a, a larger rate from b with a surcharge as its base, the same as a's from c."""
        cdb = self._p()
        self.assertEqual({}, self._listed(cdb))
        self._hear(cdb, 1, 'a', (-7, -400))
        self.assertEqual({'p': (7, 400, {(-7, -400): ['a1']})}, self._listed(cdb))
        self._hear(cdb, 2, 'b', (5, -900))
        self._hear(cdb, 3, 'c', (-7, -400))
        self.assertEqual({'p': (7, 900, {(-7, -400): ['a1', 'c3'], (5, -900): ['b2']})}, self._listed(cdb))

    async def test_i3_a_smaller_discount_or_none(self):
        """I3: the largest one shrinks, then goes; then the last one goes."""
        cdb = self._p(a=(0, -900), b=(-3, 0))
        self.assertEqual({'p': (3, 900, {(0, -900): ['a1'], (-3, 0): ['b2']})}, self._listed(cdb))
        self._hear(cdb, 1, 'a', (0, -100))
        self.assertEqual({'p': (3, 100, {(0, -100): ['a1'], (-3, 0): ['b2']})}, self._listed(cdb))
        self._hear(cdb, 1, 'a', after=200)
        self.assertEqual({'p': (3, 0, {(-3, 0): ['b2']})}, self._listed(cdb))
        self._hear(cdb, 2, 'b', (4, 0))
        self.assertEqual({}, self._listed(cdb))

    async def test_i4_an_old_policy_is_pruned(self):
        """I4: p's update for a is of 2023, that for b was made now."""
        cdb = self._p(a=(0, -900), b=(0, -100))
        with mock.patch('time.time', return_value=self.T + 1000):
            self._hear(cdb, 2, 'b', (0, -100), after=900)
            self.assertEqual({'p': (0, 900, {(0, -900): ['a1'], (0, -100): ['b2']})}, self._listed(cdb))
            cdb.prune_old_policies(500)
        self.assertEqual({'p': (0, 100, {(0, -100): ['b2']})}, self._listed(cdb))

    async def test_i5_a_channel_is_removed_and_announced_again(self):
        """I5 and I7: remove_channel leaves the policies where they are. Expected: not listed without the channel; listed again when
        it is announced again, by the policy that was left."""
        cdb = self._p(a=(0, -900))
        self.assertEqual(['p'], list(self._listed(cdb)))
        cdb.remove_channel(scid(1))
        self.assertEqual({}, self._listed(cdb))
        cdb.add_channel_announcements(payload_of(self._announcement(1, 'a', 'p')), trusted=True)
        self.assertEqual({'p': (0, 900, {(0, -900): ['a1']})}, self._listed(cdb))

    async def test_i6_a_channel_the_peers_do_not_list(self):
        """I6: remove_channels_absent_from_peers takes the channel and its policies."""
        cdb = self._p(a=(0, -900), b=(0, -100))
        self.assertEqual(['p'], list(self._listed(cdb)))
        cdb.remove_channels_absent_from_peers({scid(1)})
        self.assertEqual({'p': (0, 100, {(0, -100): ['b2']})}, self._listed(cdb))

    async def test_i8_a_discount_that_is_not_believed(self):
        """I8 (BR-699): p refuses its discount for a. Expected: that one is not listed; believed again with p's next update."""
        cdb = self._p(a=(0, -900), b=(0, -100))
        self.assertEqual(['p'], list(self._listed(cdb)))
        self.assertIs(True, cdb.disbelieve_inbound_discount(scid(1), node('p'), refused=(0, -900)))
        self.assertEqual({'p': (0, 100, {(0, -100): ['b2']})}, self._listed(cdb))
        self._hear(cdb, 1, 'a', (0, -900))
        self.assertEqual({'p': (0, 900, {(0, -900): ['a1'], (0, -100): ['b2']})}, self._listed(cdb))

    async def test_i9_all_discounts_of_a_node_are_not_believed(self):
        """I9 (BR-699): p refuses a second one, over b: the one for c goes too."""
        cdb = self._p(a=(0, -900), b=(0, -100), c=(0, -50))
        cdb.disbelieve_inbound_discount(scid(1), node('p'), refused=(0, -900))
        self.assertEqual({'p': (0, 100, {(0, -100): ['b2'], (0, -50): ['c3']})}, self._listed(cdb))
        cdb.disbelieve_inbound_discount(scid(2), node('p'), refused=(0, -100))
        self.assertEqual({}, self._listed(cdb))

    async def test_i10_an_update_of_a_private_channel_and_its_end(self):
        """I10: a hint of the invoice names h -> p; the map has s - h, p - d for 100 000, h - q - d for 80 000. p's update for its
        private channel with h gives 400 ppm back; we keep it for 600 s. Expected: 59 960 over p, after 601 s 80 000 over
        q; the list of the map has nothing of it."""
        cdb = self._map((1, 's', 'h', 0, (0, 0)), (3, 'p', 'd', 100_000, (0, 0)),
                        (4, 'h', 'q', 0, (0, 0)), (5, 'q', 'd', 80_000, (0, 0)))
        raw = signed_update(self._update(2, 'p', 'h'), privkey=b'p' * 32, tail=record(0, -400))
        hint = RouteEdge(start_node=node('h'), end_node=node('p'), short_channel_id=scid(77), onion_short_channel_id=scid(2),
                         fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=40, node_features=0)
        for seconds, expected in ((0, ('shpd', 59_960)), (599, ('shpd', 59_960)), (601, ('shqd', 80_000))):
            with self.subTest(seconds=seconds):
                with mock.patch('time.time', return_value=self.T):
                    cdb._channel_updates_for_private_channels.clear()
                    self.assertIs(True, cdb.add_channel_update_for_private_channel(payload_of(raw), node('p'), cache_ttl=600))
                with mock.patch('time.time', return_value=self.T + seconds):
                    self.assertEqual(expected, self._find(cdb, hints={scid(77): hint}))
                self.assertEqual({}, self._listed(cdb))

    async def test_i12_the_list_a_search_has_does_not_change(self):
        """A search runs in a thread while the map changes. Expected: the list it took is as it was."""
        cdb = self._p(a=(0, -900))
        taken = cdb.get_ways_in_with_discount()
        before = WaysInWithDiscount(0, 900, {(0, -900): [(node('a'), scid(1))]})
        self.assertEqual({node('p'): before}, taken)
        self._hear(cdb, 2, 'b', (0, -100))
        self._hear(cdb, 1, 'a')
        self.assertEqual({'p': (0, 100, {(0, -100): ['b2']})}, self._listed(cdb))
        self.assertEqual({node('p'): before}, taken)

    async def test_i14_nobody_changes_the_map_while_the_list_is_made(self):
        """Fix round 1: the list is made anew from the channels and policies of a node. Expected: meanwhile another thread, one
        that brings gossip, does not get the lock; afterwards it does."""
        cdb = self._p(a=(0, -900))
        got_lock = []

        def gossip():
            got_lock.append(cdb.lock.acquire(blocking=False))
            if got_lock[-1]:
                cdb.lock.release()

        def in_another_thread():
            thread = threading.Thread(target=gossip)
            thread.start()
            thread.join()
        make = WaysInWithDiscount.from_policies

        def meanwhile(policies):
            in_another_thread()
            return make(policies)
        with mock.patch.object(WaysInWithDiscount, 'from_policies', side_effect=meanwhile):
            self.assertEqual({'p': (0, 900, {(0, -900): ['a1']})}, self._listed(cdb))
        in_another_thread()
        self.assertEqual([False, True], got_lock)

    async def test_i13_two_updates_at_once(self):
        """E7: gossip (in a worker thread) and a failed payment bring updates of p for a at the same time. The one that was
        looked at first, without a discount, is written last. Expected: what the list says is what the map has: nothing."""
        cdb = self._p()
        from_msg = Policy.from_msg

        def meanwhile(payload):
            if payload['timestamp'] == self.T + 100:
                self._hear(cdb, 1, 'a', (0, -900), after=200)
                self.assertEqual(['p'], list(self._listed(cdb)))
            return from_msg(payload)
        with mock.patch.object(Policy, 'from_msg', side_effect=meanwhile):
            self._hear(cdb, 1, 'a')
        self.assertEqual((0, 0), cdb.get_node_policies()[(node('p'), scid(1))][-2:])
        self.assertEqual({}, self._listed(cdb))
