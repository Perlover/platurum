"""Platurum (BR-440, track own-refusal-440; BR-272 checked): our OWN refusal to add one part of a payment to a channel —
a check of Channel._assert_can_add_htlc (not enough balance, the in-flight value limit, ...) — is a failed part, not the
end of the payment: the other parts of the split still go, and what was refused is split again.

The real pay loop of LNWallet with peers in memory (the harness of test_lnpeer.py). Where a cell needs a given split, a
wrapper of alice's suggest_payment_splits returns the cell's split at the calls the cell names and the wallet's own at
every other call; a wrapper of alice's pay_to_route records every part alice tries: the channel, the amount, and whether
it was added or refused (with the refusal's text)."""
import asyncio
import copy
import time
from unittest import mock

from electrum import util
from electrum import lnworker as lnworker_module
from electrum.invoices import PR_PAID, PR_FAILED, PR_INFLIGHT, PR_UNPAID, LN_EXPIRY_NEVER
from electrum.lnutil import LnFeatures, PaymentFailure, PaymentFeeBudget, LOCAL, REMOTE, RECEIVED, SENT
from electrum.lnworker import PaymentInfo
from electrum.mpp_split import SplitConfig, SplitConfigRating
from electrum.simple_config import SimpleConfig
from electrum.util import OldTaskGroup

from . import test_lnpeer
from .lnhelpers import low_fee_channel
from .test_lnpeer_only_way_in import _refusal

FORWARDS = {SimpleConfig.EXPERIMENTAL_LN_FORWARD_PAYMENTS: True}
#        alice
#       /     \
#    bob       carol      every channel: low fee (1000 msat + 1 ppm per forward), 5 BTC on each side
#       \     /
#        dave
SQUARE = {
    'alice': {'channels': {'bob': [low_fee_channel.copy()], 'carol': [low_fee_channel.copy()]}},
    'bob': {'channels': {'dave': [low_fee_channel.copy()]}, 'config': FORWARDS},
    'carol': {'channels': {'dave': [low_fee_channel.copy()]}, 'config': FORWARDS},
    'dave': {},
}

ADDED = 'added'


class Done(Exception): pass


def _bob_fee(amount_msat: int) -> int:
    """the fee bob takes for forwarding amount_msat to dave: low_fee_channel's 1000 msat + 1 ppm (by hand)"""
    return 1000 + amount_msat // 1_000_000


class TestOwnRefusalIsAFailedPart(test_lnpeer.TestPeer):

    # -- the harness --

    def _setup(self):
        self.graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(SQUARE))
        self.alice = self.graph.workers['alice']
        self.dave = self.graph.workers['dave']
        self.dave.features |= LnFeatures.BASIC_MPP_OPT
        self.chan_ab = self.graph.channels[('alice', 'bob')][0]
        self.chan_ac = self.graph.channels[('alice', 'carol')][0]
        self.chan_ba = self.graph.channels[('bob', 'alice')][0]
        self.tried = []  # (channel, receiver amount in msat, ADDED or the refusal's text)
        self.counted = []  # (channel, what its in-flight check counts of alice's htlcs, before the part is added)
        self.before_part = {}  # i: what happens right before alice tries her i-th part (from 0), after its route was found
        self.at_split = {}  # i: what happens when alice asks for her i-th split (from 0), before it is made
        self.reasons = []  # (payment hash hex, reason) of alice's payment_failed

        def on_failed(*args):
            wallet, key, reason = args[-3:]
            if wallet is self.alice.wallet:
                self.reasons.append((key, reason))
        self._on_failed = on_failed  # (callbacks are held weakly)
        util.register_callback(on_failed, ['payment_failed'])
        self.addCleanup(util.unregister_callback, on_failed)
        orig_pay_to_route = self.alice.pay_to_route

        async def pay_to_route(*, paysession, sent_htlc_info, **kwargs):
            scid = sent_htlc_info.route[0].short_channel_id
            name = {self.chan_ab.short_channel_id: 'ab', self.chan_ac.short_channel_id: 'ac'}[scid]
            chan = self.alice.get_channel_by_short_id(scid)
            if len(self.tried) in self.before_part:
                self.before_part[len(self.tried)]()
            ctn = chan.get_next_ctn(REMOTE)
            self.counted.append((name, sum(h.amount_msat for h in chan.hm.htlcs_by_direction(REMOTE, RECEIVED, ctn=ctn).values())))
            try:
                await orig_pay_to_route(paysession=paysession, sent_htlc_info=sent_htlc_info, **kwargs)
            except PaymentFailure as e:
                self.tried.append((name, sent_htlc_info.amount_receiver_msat, str(e)))
                raise
            self.tried.append((name, sent_htlc_info.amount_receiver_msat, ADDED))
        self.alice.pay_to_route = pay_to_route

    def _given_splits(self, splits: dict):
        """splits: {i: [(channel, [amounts]), ...]} — the i-th call (from 0) of alice's suggest_payment_splits returns
        that split; every other call returns the wallet's own"""
        orig = self.alice.suggest_payment_splits
        self.split_calls = []

        def suggest_payment_splits(*, amount_msat, **kwargs):
            i = len(self.split_calls)
            self.split_calls.append(amount_msat)
            if i in self.at_split:
                self.at_split[i]()
            if i in splits:
                config = SplitConfig()
                for chan, amounts in splits[i]:
                    config[(chan.channel_id, chan.node_id)] = list(amounts)
                self.assertEqual(amount_msat, config.total_config_amount())  # the cell's split is of what is asked
                return [SplitConfigRating(config=config, rating=0)]
            return orig(amount_msat=amount_msat, **kwargs)
        self.alice.suggest_payment_splits = suggest_payment_splits

    def _bob_refuses_the_first(self, n: int):
        """bob answers temporary_channel_failure (without a channel update) for the first n htlcs he is asked to
        forward to dave: a lack of liquidity further on the path"""
        bob = self.graph.workers['bob']
        orig = bob._maybe_forward_htlc
        self.bob_refused = 0

        async def fwd(*, incoming_chan, htlc, processed_onion):
            if self.bob_refused < n:
                self.bob_refused += 1
                scid = processed_onion.next_chan_scid
                raise _refusal(bob, bob.get_channel_by_short_id(scid), scid, 'TCF0',
                               amount_msat=processed_onion.amt_to_forward)
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        bob._maybe_forward_htlc = fwd

    def _refuses_the_first(self, name: str, n: int, *, hold_until: asyncio.Event = None):
        """node `name` (bob or carol) answers temporary_channel_failure (without a channel update) for the first n htlcs
        it is asked to forward to dave; self.refused_by[name] counts them. hold_until: the answer is given only once
        that event is set (the forwarding runs in a task of its own, so nothing else waits for it)"""
        node = self.graph.workers[name]
        orig = node._maybe_forward_htlc
        self.refused_by = getattr(self, 'refused_by', {})
        self.refused_by[name] = 0

        async def fwd(*, incoming_chan, htlc, processed_onion):
            if self.refused_by[name] < n:
                self.refused_by[name] += 1
                if hold_until is not None:
                    await hold_until.wait()
                scid = processed_onion.next_chan_scid
                raise _refusal(node, node.get_channel_by_short_id(scid), scid, 'TCF0',
                               amount_msat=processed_onion.amt_to_forward)
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        node._maybe_forward_htlc = fwd

    def _records_what_path_finding_raises(self):
        """self.no_route: the class name of every PaymentFailure alice's create_routes_for_payment raises (no path,
        fee budget), in order"""
        orig = self.alice.create_routes_for_payment
        self.no_route = []

        async def create_routes_for_payment(**kwargs):
            try:
                async for route in orig(**kwargs):
                    yield route
            except PaymentFailure as e:
                self.no_route.append(type(e).__name__)
                raise
        self.alice.create_routes_for_payment = create_routes_for_payment

    def _round_waits_for_queued(self, calls: int, k: int):
        """the route search of the round whose split is alice's calls-th (from 1) waits, in its thread, until k of her
        htlcs are back in her payment session's queue, not yet collected (at most 8 s); self.queued: how many were there
        when it went on (None: that round was not reached). It produces, without a fixed sleep, the state of the end of
        that round: what came back during it is in the queue when the end rule runs"""
        orig_routes = self.alice.create_routes_for_payment

        def create_routes_for_payment(**kwargs):
            self.paysession = kwargs['paysession']
            return orig_routes(**kwargs)
        self.alice.create_routes_for_payment = create_routes_for_payment
        orig = self.alice.create_route_for_single_htlc
        self.queued = None

        def create_route_for_single_htlc(**kwargs):
            if len(self.split_calls) == calls and self.queued is None:
                deadline = time.monotonic() + 8
                while self.paysession.sent_htlcs_q.qsize() < k and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.queued = self.paysession.sent_htlcs_q.qsize()
            return orig(**kwargs)
        self.alice.create_route_for_single_htlc = create_route_for_single_htlc

    def _told_at_return(self, payment_hash) -> list:
        """the reasons alice's payment_failed told for payment_hash so far (no waiting)"""
        return [r for k, r in self.reasons if k == payment_hash.hex()]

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

    # -- K1 (brief item 1): two parts on one channel use all it can send; the second is refused by our own check --

    async def test_k1_a_second_part_refused_on_one_channel_does_not_end_the_payment(self):
        """K1: the first split puts two parts on alice-bob that together are all that channel can send, and one part on
        alice-carol. The second part on alice-bob is refused by alice herself (with the first one added, what is left
        does not cover the second part plus bob's fee). Expected: the part over alice-carol is still sent, the refused
        amount is split again, dave is paid. On the base the payment ended at that refusal and alice-carol was never
        tried."""
        self._setup()
        can_send_ab = self.chan_ab.available_to_spend(LOCAL)
        p1 = can_send_ab // 2
        p2 = can_send_ab - p1
        p3 = 50_000_000
        self._given_splits({0: [(self.chan_ab, [p1, p2]), (self.chan_ac, [p3])]})

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p2 + p3, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            # the first round: p1 added, p2 refused by our own balance check, p3 still sent over alice-carol
            self.assertEqual([('ab', p1, ADDED), 'ab', ('ac', p3, ADDED)],
                             [self.tried[0], self.tried[1][0], self.tried[2] if len(self.tried) > 2 else None])
            self.assertEqual(p2, self.tried[1][1])
            self.assertTrue(self.tried[1][2].startswith('Not enough balance. can send: '), self.tried[1][2])
            self.assertIs(True, result)  # not 'hung'
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            # what dave got is the invoice's amount, and the refused amount went out again (the second round)
            self.assertEqual(p1 + p2 + p3, sum(a for _n, a, outcome in self.tried if outcome == ADDED))
            raise Done()
        await self._run(scenario)

    # -- K2 (brief item 2): when nothing can deliver, the payment still ends, does not wait forever, does not spin --

    async def _pay_bounded(self, invoice, **kwargs):
        """pay_invoice, or ('hung', None) when it has not returned after 10 s: the state the cell asserts on"""
        try:
            return await util.wait_for2(self.alice.pay_invoice(invoice, **kwargs), timeout=10)
        except asyncio.TimeoutError:
            return 'hung', None

    async def _reason(self, payment_hash) -> str | None:
        """the reason alice's payment_failed told for payment_hash (waits at most 5 s for it)"""
        for _ in range(100):
            told = [r for k, r in self.reasons if k == payment_hash.hex()]
            if told:
                self.assertEqual(1, len(told), told)
                return told[0]
            await asyncio.sleep(0.05)
        return None

    async def _no_htlc_of_alice_left(self, payment_hash) -> list:
        """waits (at most 10 s) until alice has no htlc of payment_hash unresolved; returns alice's htlcs still in
        either channel's next commitment"""
        for _ in range(200):
            if not self.alice.has_unresolved_sent_htlcs(payment_hash):
                break
            await asyncio.sleep(0.05)
        left = []
        for name, chan in (('ab', self.chan_ab), ('ac', self.chan_ac)):
            for _direction, htlc in chan.hm.htlcs(REMOTE, ctn=chan.get_next_ctn(REMOTE)):
                left.append((name, htlc.amount_msat))
        return left

    async def test_k2a_every_part_refused_and_nothing_in_flight_splits_once_more_and_pays_over_the_other_channel(self):
        """K2a: two parts over alice-bob (two, so that their routes must start on alice-bob); after their routes were
        found and before the first is added, alice stops sending updates on alice-bob (set by the cell, as she does when
        she begins to close the channel; bob stays connected), so alice refuses both ('Channel cannot send
        update_add_htlc'); nothing is in flight. Expected (plan v2 R2b'): ONE more split, whose path finding leaves
        alice-bob out (its check that the channel can add the part: can_pay), dave is paid over alice-carol. A peer that
        drops (left out of the split by is_active instead) is not what this cell does. On the base the payment ended at
        the first refusal."""
        self._setup()
        amount = 30_000_000
        self._given_splits({0: [(self.chan_ab, [amount // 2, amount // 2])]})
        self.before_part[0] = lambda: self.chan_ab.set_can_send_ctx_updates(False)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual(('ab', amount // 2, 'Channel cannot send update_add_htlc'), self.tried[0])
            self.assertEqual(2, len(self.split_calls))
            self.assertIs(True, result)  # not 'hung'
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            self.assertEqual([], [t for t in self.tried if t[0] == 'ab' and t[2] == ADDED])
            self.assertEqual(amount, sum(a for n, a, outcome in self.tried if n == 'ac' and outcome == ADDED))
            raise Done()
        await self._run(scenario)

    async def test_k2d_a_second_split_refused_whole_with_nothing_in_flight_ends_with_the_refusal(self):
        """K2d: as K2a, and the one more split (given by the cell: two parts over alice-carol) is refused whole too —
        after its routes were found, alice stops sending updates on alice-carol in the same way (set by the cell; carol
        stays connected). Nothing is in flight. Expected (plan v2 R2b'): the payment ends with that refusal after TWO
        splits — not a third; nothing in any channel."""
        self._setup()
        amount = 30_000_000
        self._given_splits({0: [(self.chan_ab, [amount // 2, amount // 2])],
                            1: [(self.chan_ac, [amount // 2, amount // 2])]})
        self.before_part[0] = lambda: self.chan_ab.set_can_send_ctx_updates(False)
        self.before_part[2] = lambda: self.chan_ac.set_can_send_ctx_updates(False)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual((False, []), (result, log))
            self.assertEqual(2, len(self.split_calls))
            self.assertEqual([('ab', amount // 2, 'Channel cannot send update_add_htlc')] * 2
                             + [('ac', amount // 2, 'Channel cannot send update_add_htlc')] * 2, self.tried)
            # pay-honest-end (plan v2 expected-red row 1): our own refusal in words
            self.assertEqual(self.T1, await self._reason(lnaddr.paymenthash))
            self.assertEqual([], await self._no_htlc_of_alice_left(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_k2f_no_path_after_a_refused_round_with_nothing_in_flight_ends_at_once(self):
        """K2f (brief item 2; plan v2 D4': R3 waits only with parts in flight): as K2a, with alice-carol frozen for
        sending (set by the cell), so the one more split finds no path. A part was refused before, but nothing is in
        flight: nothing can come back. Expected: the payment ends at once on finding no path, after TWO splits — it
        does not wait on an empty queue, which would never return (the cell's bound then gives 'hung'); the reason told
        is our own limit (T1; pay-honest-end plan v2 D2: our refusal stays the cause), not 'No path found'; nothing in
        any channel."""
        self._setup()
        amount = 30_000_000
        self.chan_ac.set_frozen_for_sending(True)
        self._given_splits({0: [(self.chan_ab, [amount // 2, amount // 2])]})
        self.before_part[0] = lambda: self.chan_ab.set_can_send_ctx_updates(False)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual((False, []), (result, log))
            self.assertEqual(2, len(self.split_calls))
            self.assertEqual([('ab', amount // 2, 'Channel cannot send update_add_htlc')] * 2, self.tried)
            # pay-honest-end (plan v2 expected-red rows 2-4): our own refusal stays the cause, not «no route»
            self.assertEqual(self.T1, await self._reason(lnaddr.paymenthash))
            self.assertEqual([], await self._no_htlc_of_alice_left(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_k2b_a_rest_that_never_fits_waits_for_the_parts_in_flight_and_ends_within_the_limits(self):
        """K2b: the first split puts all of alice-bob in two parts and nearly all of alice-carol in one (it leaves
        1 000 000 msat, more than carol's fee for it); the second part over alice-bob is refused by alice, the other two
        go. What is left cannot be split over what the channels still can send (no path). Expected: the payment does
        not end at that, it waits for the parts in flight; dave, who holds them for the rest, fails them after his MPP
        timeout; the payment ends with that failure once both are back (pay-persist D1), after TWO splits, nothing left in any channel."""
        self._setup()
        can_send_ab = self.chan_ab.available_to_spend(LOCAL)
        p1 = can_send_ab // 2
        p2 = can_send_ab - p1
        p3 = self.chan_ac.available_to_spend(LOCAL) - 1_000_000
        self._given_splits({0: [(self.chan_ab, [p1, p2]), (self.chan_ac, [p3])]})

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p2 + p3, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual([('ab', p1, ADDED), ('ab', p2), ('ac', p3, ADDED)],
                             [self.tried[0], self.tried[1][:2], self.tried[2] if len(self.tried) > 2 else None])
            self.assertEqual(3, len(self.tried))
            self.assertEqual(2, len(self.split_calls))
            self.assertFalse(result)
            self.assertEqual(['MPP_TIMEOUT'] * 2, [h.failure_msg.code_name() for h in log])
            self.assertEqual([], await self._no_htlc_of_alice_left(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_k2h_a_fee_budget_exceeded_after_a_refusal_waits_for_the_parts_in_flight(self):
        """K2h (plan v2 R3, its fee-budget half): as K2b, but the split after the refusal fails on the fee budget, not
        on a path. The payment's fee budget is 6600 msat (the cell's literal). Round 1 — six parts of 10 000 000 msat
        over alice-bob, each within its share of the budget; alice-bob has five slots for alice's htlcs (asserted
        below), so the sixth is refused, the others go and dave holds them for the rest. Round 2 (given) — the sixth's
        amount in two parts over alice-carol, whose shares of the budget do not cover carol's fee: FeeBudgetExceeded
        (recorded by the cell). Expected: the payment does not end at that, it waits for the parts in flight, as after
        no path; dave fails them after his MPP timeout; the payment ends with that failure once
        all five are back (pay-persist D1), after TWO splits, nothing
        left in any channel."""
        self._setup()
        amount = 60_000_000
        self.assertEqual(5, self.chan_ab.htlc_slots_left(LOCAL))
        self._given_splits({0: [(self.chan_ab, [10_000_000] * 6)], 1: [(self.chan_ac, [5_000_000, 5_000_000])]})
        self._records_what_path_finding_raises()
        budget = PaymentFeeBudget.from_invoice_amount(
            invoice_amount_msat=amount, config=self.alice.config)._replace(fee_msat=6600)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice, budget=budget)
            self.assertEqual([('ab', 10_000_000, ADDED)] * 5 + [('ab', 10_000_000, 'Too many HTLCs already in channel')],
                             self.tried)
            self.assertEqual(2, len(self.split_calls))
            self.assertEqual(['FeeBudgetExceeded'], self.no_route)
            self.assertIs(False, result)
            self.assertEqual(['MPP_TIMEOUT'] * 5, [h.failure_msg.code_name() for h in log])
            self.assertEqual([], await self._no_htlc_of_alice_left(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_k2c_a_split_refused_whole_while_a_part_is_in_flight_waits_for_it(self):
        """K2c: the first split puts all of alice-bob in two parts; the first goes, the second is refused. The second
        split (given by the cell) is the refused amount over alice-carol, which stops taking new htlcs after its route
        was found (set by the cell): refused too, nothing added in that round. Expected: the payment does not end there;
        it splits once more at once (BR-447, R2b''), and that third split (the wallet's own) finds no path (alice-bob
        cannot carry p2 with bob's fee, alice-carol cannot add), so it waits for the part in flight, which dave fails
        after his MPP timeout; it ends with that failure, nothing left in any channel."""
        self._setup()
        can_send_ab = self.chan_ab.available_to_spend(LOCAL)
        p1 = can_send_ab // 2
        p2 = can_send_ab - p1
        self._given_splits({0: [(self.chan_ab, [p1, p2])], 1: [(self.chan_ac, [p2])]})
        self.before_part[2] = lambda: self.chan_ac.set_can_send_ctx_updates(False)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=can_send_ab, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual([('ab', p1, ADDED), ('ab', p2), ('ac', p2, 'Channel cannot send update_add_htlc')],
                             [self.tried[0], self.tried[1][:2], self.tried[2] if len(self.tried) > 2 else None])
            self.assertEqual(3, len(self.tried))
            self.assertEqual(3, len(self.split_calls))
            self.assertFalse(result)
            self.assertEqual(['MPP_TIMEOUT'], [h.failure_msg.code_name() for h in log])
            self.assertEqual([], await self._no_htlc_of_alice_left(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    # -- K9: a session WITHOUT a refusal keeps today's end on "no path" (plan v2 R3's guard; check E1) --

    async def test_k9_no_path_without_a_refusal_still_ends_at_once(self):
        """K9: the first split puts 20 000 000 msat over alice-bob and nearly all of alice-carol (it leaves 1 000 000
        msat) in one part; bob cannot forward the first (temporary channel failure), the part over alice-carol is held
        by dave for the rest. When alice asks for her second split, alice-bob is frozen for sending (set by the cell), so
        no path is found for the 20 000 000 msat. No part was ever refused by alice. Expected (as on the base): the
        payment ends at once with that failure — it does not wait for dave's MPP timeout."""
        self._setup()
        p1 = 20_000_000
        p2 = self.chan_ac.available_to_spend(LOCAL) - 1_000_000
        self._given_splits({0: [(self.chan_ab, [p1]), (self.chan_ac, [p2])]})
        self._bob_refuses_the_first(1)
        self.at_split[1] = lambda: self.chan_ab.set_frozen_for_sending(True)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p2, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual([('ab', p1, ADDED), ('ac', p2, ADDED)], self.tried)
            self.assertEqual(2, len(self.split_calls))
            self.assertFalse(result)
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'], [h.failure_msg.code_name() for h in log])
            raise Done()
        await self._run(scenario)

    async def test_k2e_the_one_more_split_is_not_spent_by_an_earlier_immediate_split(self):
        """K2e (plan-check v2 E1, break B5): round 1 — six parts of 10 000 000 msat over alice-bob, which has five slots
        for alice's htlcs (asserted below): the sixth is refused, the others go (an immediate split follows); round 2
        (given) — the sixth's amount over alice-carol, added. Bob and carol cannot forward any of them (temporary
        channel failure), so nothing is in flight. Round 3 (given; the liquidity hints of rounds 1–2 forgotten first) —
        all 60 000 000 msat in two parts over alice-bob, which stops taking new htlcs after their routes were found (set
        by the cell): every part refused, nothing in flight. Expected (plan v2 R2b'): the immediate split of round 2
        did not spend the one more split — a fourth split is made, dave is paid over alice-carol."""
        self._setup()
        amount = 60_000_000
        self.assertEqual(5, self.chan_ab.htlc_slots_left(LOCAL))
        self._given_splits({0: [(self.chan_ab, [10_000_000] * 6)],
                            1: [(self.chan_ac, [10_000_000])],
                            2: [(self.chan_ab, [amount // 2, amount // 2])]})
        self._refuses_the_first('bob', 5)
        self._refuses_the_first('carol', 1)
        self.before_part[7] = lambda: self.chan_ab.set_can_send_ctx_updates(False)
        # what bob's and carol's failures taught path finding (cannot send 10 000 000 msat on to dave) would leave no
        # path for round 3's parts at all; forgotten before round 3, so that round 3 reaches the add
        self.at_split[2] = lambda: self.alice.network.path_finder.reset_liquidity_hints()

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual([('ab', 10_000_000, ADDED)] * 5 + [('ab', 10_000_000, 'Too many HTLCs already in channel'),
                                                                ('ac', 10_000_000, ADDED)], self.tried[:7])
            self.assertEqual({'bob': 5, 'carol': 1}, self.refused_by)
            self.assertEqual([('ab', amount // 2, 'Channel cannot send update_add_htlc')] * 2, self.tried[7:9])
            self.assertEqual(4, len(self.split_calls))
            self.assertIs(True, result)  # not 'hung'
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            raise Done()
        await self._run(scenario)

    async def test_k2g_a_round_that_waits_does_not_spend_the_one_more_split(self):
        """K2g (plan v2 R2b'; BR-447 plan v1 + E1): round 1 — six parts of 10 000 000 msat over alice-bob, which has five
        slots for alice's htlcs (asserted below): the sixth is refused, the others go and bob cannot forward them
        (temporary channel failure). Round 2 (given) — the sixth's amount over alice-carol, after whose route was found
        alice stops sending updates on alice-carol (set by the cell): refused whole while five parts are in flight —
        bob's answers are held by the cell until alice asks for the split of round 3, so nothing has come back when round
        2 ends (BR-461 plan-check E1) — and alice splits once more at once (R2b''). Round 3 (given) — that amount in two halves
        over alice-carol (two, so that their routes must start there): no path (alice-carol cannot add), so alice waits
        for the parts in flight (R3). Round 4 (given; the liquidity hints of rounds 1–2 forgotten first, as in K2e) — all
        60 000 000 msat in two parts over alice-bob, after whose routes were found alice stops sending updates on
        alice-bob too: refused whole, nothing in flight. Expected: neither the split of round 3 nor the wait spent the
        one more split — a fifth split is made; it finds no path (neither channel can add) and the payment ends there,
        nothing left in any channel; the reason told is our own limit (T1; pay-honest-end plan v2 D2), not 'No path
        found'."""
        self._setup()
        amount = 60_000_000
        self.assertEqual(5, self.chan_ab.htlc_slots_left(LOCAL))
        self._given_splits({0: [(self.chan_ab, [10_000_000] * 6)],
                            1: [(self.chan_ac, [10_000_000])],
                            2: [(self.chan_ac, [5_000_000, 5_000_000])],
                            3: [(self.chan_ab, [amount // 2, amount // 2])]})
        bob_answers = asyncio.Event()
        self._refuses_the_first('bob', 5, hold_until=bob_answers)
        self.before_part[6] = lambda: self.chan_ac.set_can_send_ctx_updates(False)
        self.at_split[2] = bob_answers.set
        self.before_part[7] = lambda: self.chan_ab.set_can_send_ctx_updates(False)
        self.at_split[3] = lambda: self.alice.network.path_finder.reset_liquidity_hints()

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual([('ab', 10_000_000, ADDED)] * 5
                             + [('ab', 10_000_000, 'Too many HTLCs already in channel'),
                                ('ac', 10_000_000, 'Channel cannot send update_add_htlc')]
                             + [('ab', amount // 2, 'Channel cannot send update_add_htlc')] * 2, self.tried)
            self.assertEqual({'bob': 5}, self.refused_by)
            self.assertIs(False, result)  # not 'hung'
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'] * 5, [h.failure_msg.code_name() for h in log])
            self.assertEqual(5, len(self.split_calls))
            # pay-honest-end (plan v2 expected-red rows 2-4): our own refusal stays the cause, not «no route»
            self.assertEqual(self.T1, await self._reason(lnaddr.paymenthash))
            self.assertEqual([], await self._no_htlc_of_alice_left(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_k2g2_the_wait_of_a_second_round_refused_whole_does_not_spend_the_one_more_split(self):
        """K2g'' (BR-440 plan v2 R2b': what K2g measured before BR-447; BR-447 review B F2): the WAIT of a round refused
        whole with parts in flight (R2b) does not spend the one more split. Since BR-447 that wait comes only at the
        second such round. Round 1 as K2g: six parts of 10 000 000 msat over alice-bob, which has five slots for alice's
        htlcs (asserted below): the sixth is refused, the others go and bob cannot forward them (temporary channel
        failure). Round 2 (given) — the sixth's amount over alice-carol, after whose route was found alice stops
        sending updates on alice-carol (set by the cell): refused whole while five parts are in flight — bob's answers
        are held by the cell until alice asks for the split of round 3, so nothing has come back when round 2 ends
        (BR-461 plan-check E1) — so alice splits once more at once (R2b''). Round 3 (given; alice-carol takes updates again when alice asks for that
        split and stops once more after the routes were found, both set by the cell) — that amount in two halves over
        alice-carol: refused whole again with parts in flight, so alice waits (R2b) and collects bob's failures. Round 4
        (given; the liquidity hints of rounds 1–3 forgotten first, as in K2e) — all 60 000 000 msat in two parts over
        alice-bob, after whose routes were found alice stops sending updates on alice-bob too: refused whole, nothing in
        flight. Expected: the wait of round 3 did not spend the one more split — a fifth split is made (the wallet's
        own); it finds no path (neither channel can add) and the payment ends there, nothing left in any channel; the
        reason told is our own limit (T1; pay-honest-end plan v2 D2), not 'No path found'."""
        self._setup()
        amount = 60_000_000
        self.assertEqual(5, self.chan_ab.htlc_slots_left(LOCAL))
        self._given_splits({0: [(self.chan_ab, [10_000_000] * 6)],
                            1: [(self.chan_ac, [10_000_000])],
                            2: [(self.chan_ac, [5_000_000, 5_000_000])],
                            3: [(self.chan_ab, [amount // 2, amount // 2])]})
        bob_answers = asyncio.Event()
        self._refuses_the_first('bob', 5, hold_until=bob_answers)
        self.before_part[6] = lambda: self.chan_ac.set_can_send_ctx_updates(False)

        def at_split_2():
            bob_answers.set()
            self.chan_ac.set_can_send_ctx_updates(True)
        self.at_split[2] = at_split_2
        self.before_part[7] = lambda: self.chan_ac.set_can_send_ctx_updates(False)
        self.at_split[3] = lambda: self.alice.network.path_finder.reset_liquidity_hints()
        self.before_part[9] = lambda: self.chan_ab.set_can_send_ctx_updates(False)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'K2g2: result={result} failed htlcs={codes} splits={len(self.split_calls)} tried={self.tried}')
            self.assertEqual([('ab', 10_000_000, ADDED)] * 5
                             + [('ab', 10_000_000, 'Too many HTLCs already in channel'),
                                ('ac', 10_000_000, 'Channel cannot send update_add_htlc')]
                             + [('ac', 5_000_000, 'Channel cannot send update_add_htlc')] * 2
                             + [('ab', amount // 2, 'Channel cannot send update_add_htlc')] * 2, self.tried)
            self.assertEqual({'bob': 5}, self.refused_by)
            self.assertIs(False, result)  # not 'hung'
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'] * 5, codes)
            self.assertEqual(5, len(self.split_calls))
            # pay-honest-end (plan v2 expected-red rows 2-4): our own refusal stays the cause, not «no route»
            self.assertEqual(self.T1, await self._reason(lnaddr.paymenthash))
            self.assertEqual([], await self._no_htlc_of_alice_left(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    # -- R (BR-447, track own-refusal-447): a round refused whole by our own check while parts are in flight --

    def _part_in_flight_then_round_refused_on_alice_bob(self, p1: int, p3: int, later: dict = None):
        """The common start of the R cells. Round 1 (given): p1 over alice-bob, p3 over alice-carol; bob cannot forward
        p1 (temporary channel failure), dave holds p3 for the rest (MPP). Round 2 (given; the liquidity hint of bob's
        failure forgotten first, so that path finding takes alice-bob again): p1 in two halves over alice-bob (two, so
        that their routes must start on alice-bob), after whose routes were found alice stops sending updates on
        alice-bob (set by the cell; bob stays connected): refused whole by alice ('Channel cannot send
        update_add_htlc'), nothing added in that round, p3 in flight. later: the splits given from the third call on
        (as _given_splits)."""
        self._given_splits({0: [(self.chan_ab, [p1]), (self.chan_ac, [p3])], 1: [(self.chan_ab, [p1 // 2, p1 // 2])],
                            **(later or {})})
        self._bob_refuses_the_first(1)
        self.at_split[1] = lambda: self.alice.network.path_finder.reset_liquidity_hints()
        self.before_part[2] = lambda: self.chan_ab.set_can_send_ctx_updates(False)

    async def test_r1_a_round_refused_whole_while_a_part_is_at_the_receiver_is_carried_by_the_other_channel(self):
        """R1 (BR-447 brief item 1): the start of the R cells, with p3 small enough that alice-carol can carry p1 as
        well. Expected: alice does not wait for p3 (which dave would fail after his MPP timeout): she splits at once
        once more (her own split), path finding leaves alice-bob out (it cannot add now), p1 goes over alice-carol and
        dave is paid; p1 never added on alice-bob. Printed: how it ended and how many rounds (splits) ran. On the base
        it waited and ended with dave's MPP_TIMEOUT."""
        await self._r1('R1', with_channels=False)

    async def test_r1b_as_r1_with_the_channels_given_by_the_caller(self):
        """R1b (BR-447 plan check N1): R1, with the payment given its channels (alice-bob and alice-carol), as a swap
        or a rebalance passes them to pay_invoice. Expected: as R1."""
        await self._r1('R1b', with_channels=True)

    async def _r1(self, name: str, *, with_channels: bool):
        self._setup()
        p1 = 20_000_000
        p3 = 30_000_000
        self._part_in_flight_then_round_refused_on_alice_bob(p1, p3)
        pay_kwargs = {'channels': [self.chan_ab, self.chan_ac]} if with_channels else {}

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p3, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice, **pay_kwargs)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'{name}: result={result} failed htlcs={codes} splits={len(self.split_calls)} tried={self.tried}')
            self.assertEqual(1, self.bob_refused)
            self.assertEqual([('ab', p1, ADDED), ('ac', p3, ADDED)]
                             + [('ab', p1 // 2, 'Channel cannot send update_add_htlc')] * 2, self.tried[:4])
            self.assertIs(True, result)  # not 'hung', not dave's MPP timeout
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'], codes)
            self.assertEqual(3, len(self.split_calls))
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            # the third split: all of p1 added over alice-carol, nothing over alice-bob
            self.assertEqual([], [t for t in self.tried[4:] if t[0] == 'ab'])
            self.assertEqual(p1, sum(a for n, a, outcome in self.tried[4:] if n == 'ac' and outcome == ADDED))
            raise Done()
        await self._run(scenario)

    async def test_r2_the_immediate_split_with_parts_in_flight_is_made_once_then_the_payment_waits(self):
        """R2 (BR-447 brief item 2, the bound): the start of the R cells, with p3 nearly all alice-carol can send (it
        leaves 1 000 000 msat), so alice-carol cannot carry p1 too. The split made at once after round 2 (given: p1 in
        two halves over alice-bob, which takes updates again when alice asks for that split and stops once more after
        their routes were found, both set by the cell — a refusal path finding cannot foresee) is refused whole as well,
        p3 still in flight. Expected: no further split at once — alice waits for p3, dave fails it after his MPP timeout, the
        payment ends with that failure after THREE splits, nothing left in any channel. Printed: the splits."""
        self._setup()
        p1 = 20_000_000
        p3 = self.chan_ac.available_to_spend(LOCAL) - 1_000_000
        self._part_in_flight_then_round_refused_on_alice_bob(
            p1, p3, later={2: [(self.chan_ab, [p1 // 2, p1 // 2])]})
        self.at_split[2] = lambda: self.chan_ab.set_can_send_ctx_updates(True)
        self.before_part[4] = lambda: self.chan_ab.set_can_send_ctx_updates(False)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p3, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'R2: result={result} failed htlcs={codes} splits={len(self.split_calls)} tried={self.tried}')
            self.assertEqual([('ab', p1, ADDED), ('ac', p3, ADDED)]
                             + [('ab', p1 // 2, 'Channel cannot send update_add_htlc')] * 4, self.tried)
            self.assertEqual(3, len(self.split_calls))
            self.assertIs(False, result)  # not 'hung'
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE', 'MPP_TIMEOUT'], codes)
            self.assertEqual([], await self._no_htlc_of_alice_left(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_r4_the_one_more_split_with_nothing_in_flight_does_not_spend_the_one_with_parts_in_flight(self):
        """R4 (BR-447 plan check E2, the two flags in the other order than K2g): round 1 (given) — 60 000 000 msat in two
        halves over alice-bob, after whose routes were found alice stops sending updates on alice-bob (set by the cell):
        refused whole, nothing in flight, so alice splits once more (R2b'). Round 2 (given) — six parts of 10 000 000
        msat over alice-carol, which has five slots for alice's htlcs (asserted below): the sixth is refused, the others
        go and dave holds them for the rest, so alice splits again at once (R2a). Round 3 (given; alice-bob takes
        updates again when alice asks for that split, and stops once more after the routes were found, both set by the
        cell) — the sixth's amount in two halves over alice-bob: refused whole while five parts are in flight. Round 4
        (the wallet's own; alice-bob takes updates again when alice asks for it). Expected: the one more split of round
        1 did not spend the one with parts in flight — round 4 is made at once, the rest goes over alice-bob and dave
        is paid, before his MPP timeout. Printed: how it ended and the splits."""
        self._setup()
        amount = 60_000_000
        self.assertEqual(5, self.chan_ac.htlc_slots_left(LOCAL))
        self._given_splits({0: [(self.chan_ab, [amount // 2, amount // 2])],
                            1: [(self.chan_ac, [10_000_000] * 6)],
                            2: [(self.chan_ab, [5_000_000, 5_000_000])]})
        self.before_part[0] = lambda: self.chan_ab.set_can_send_ctx_updates(False)
        self.at_split[2] = lambda: self.chan_ab.set_can_send_ctx_updates(True)
        self.before_part[8] = lambda: self.chan_ab.set_can_send_ctx_updates(False)
        self.at_split[3] = lambda: self.chan_ab.set_can_send_ctx_updates(True)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'R4: result={result} failed htlcs={codes} splits={len(self.split_calls)} tried={self.tried}')
            self.assertEqual([('ab', amount // 2, 'Channel cannot send update_add_htlc')] * 2
                             + [('ac', 10_000_000, ADDED)] * 5
                             + [('ac', 10_000_000, 'Too many HTLCs already in channel')]
                             + [('ab', 5_000_000, 'Channel cannot send update_add_htlc')] * 2, self.tried[:10])
            self.assertIs(True, result)  # not 'hung', not dave's MPP timeout
            self.assertEqual([], codes)
            self.assertEqual(4, len(self.split_calls))
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            self.assertEqual([], [t for t in self.tried[10:] if t[0] == 'ac'])
            self.assertEqual(10_000_000, sum(a for n, a, outcome in self.tried[10:] if n == 'ab' and outcome == ADDED))
            raise Done()
        await self._run(scenario)

    async def test_r5_a_final_failure_that_comes_during_the_immediate_split_still_ends_the_payment(self):
        """R5 (BR-447 plan check E4, the honest limit; worded by review A I1): R1, except that path finding of the split
        made at once after round 2 takes longer than dave holds p3 (the cell makes alice's route search sleep, in its
        thread, 4 s — beyond dave's MPP_EXPIRY of the harness, asserted below). What it measures: dave's failure of p3
        (MPP_TIMEOUT) ARRIVES DURING the immediate round's path finding — the queue is still empty when alice decides to
        split at once, so whether a failure already in the queue is collected before that split is not measured here
        (R7 does). Expected: the immediate split still adds p1 over alice-carol, and after dave's
        MPP_TIMEOUT for p3 alice waits for p1, still in flight (pay-persist D1); dave fails it too, within her wait, and
        the payment ends with that, not paid, nothing left in any channel."""
        self._setup()
        p1 = 20_000_000
        p3 = 30_000_000
        self.assertLess(self.dave.MPP_EXPIRY + 1, 4)
        self._part_in_flight_then_round_refused_on_alice_bob(p1, p3)
        orig = self.alice.create_route_for_single_htlc
        self.slept = 0

        def create_route_for_single_htlc(**kwargs):
            if len(self.split_calls) == 3 and not self.slept:
                self.slept += 1
                time.sleep(4)
            return orig(**kwargs)
        self.alice.create_route_for_single_htlc = create_route_for_single_htlc

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p3, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            in_flight_at_end = self.alice.has_unresolved_sent_htlcs(lnaddr.paymenthash)
            print(f'R5: result={result} failed htlcs={codes} splits={len(self.split_calls)} tried={self.tried} '
                  f'in flight at the end={in_flight_at_end}')
            self.assertEqual(1, self.slept)
            self.assertEqual(3, len(self.split_calls))
            self.assertEqual([('ab', p1, ADDED), ('ac', p3, ADDED)]
                             + [('ab', p1 // 2, 'Channel cannot send update_add_htlc')] * 2, self.tried[:4])
            self.assertEqual(p1, sum(a for n, a, outcome in self.tried[4:] if n == 'ac' and outcome == ADDED))
            self.assertIs(False, result)
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE', 'MPP_TIMEOUT', 'MPP_TIMEOUT'], codes)
            self.assertIs(False, in_flight_at_end)
            self.assertEqual([], await self._no_htlc_of_alice_left(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_r6_the_split_with_parts_in_flight_is_not_given_back_by_a_wait_nor_by_a_partly_added_round(self):
        """R6 (BR-447 plan v1 D1, «Bound»: once PER PAYMENT; review A P1 / B F1): neither a wait nor a round that added
        parts gives the immediate split with parts in flight back. The start of the R cells, dave holding parts for
        4 s (his MPP_EXPIRY, set by the cell so that rounds 1–4 end before his MPP timeout): round 2 is refused whole
        with p3 in flight, so alice splits at once (R2b''). Round 3 (given, that immediate split) — p1 in two halves
        over alice-carol: both added; carol cannot forward the first (temporary channel failure), alice waits and
        collects it. Round 4 (given; the liquidity hints forgotten and alice-bob taking updates again when alice asks
        for that split, set by the cell) — the failed half as a quarter of p1 over alice-carol and a quarter over
        alice-bob, after whose routes were found alice stops sending updates on alice-bob: the first added, the second
        refused, so alice splits again at once (R2a). Round 5 (given; alice-bob takes updates again when alice asks for
        that split and stops once more after the routes were found) — that quarter in two parts over alice-bob: refused
        whole with parts in flight (p3, the second half, the quarter over alice-carol). Expected: no further split at
        once — alice waits, dave fails the three parts he holds after his MPP timeout, the payment ends with that failure after
        FIVE splits, not paid, nothing left in any channel. Printed: how it ended and the splits."""
        self._setup()
        self.dave.MPP_EXPIRY = 4
        p1 = 20_000_000
        p3 = 30_000_000
        half = p1 // 2
        quarter = p1 // 4
        self._part_in_flight_then_round_refused_on_alice_bob(
            p1, p3, later={2: [(self.chan_ac, [half, half])],
                           3: [(self.chan_ac, [quarter]), (self.chan_ab, [quarter])],
                           4: [(self.chan_ab, [quarter // 2, quarter // 2])]})
        self.at_split[2] = lambda: self._refuses_the_first('carol', 1)

        def at_split_3():
            self.alice.network.path_finder.reset_liquidity_hints()
            self.chan_ab.set_can_send_ctx_updates(True)
        self.at_split[3] = at_split_3
        self.before_part[7] = lambda: self.chan_ab.set_can_send_ctx_updates(False)
        self.at_split[4] = lambda: self.chan_ab.set_can_send_ctx_updates(True)
        self.before_part[8] = lambda: self.chan_ab.set_can_send_ctx_updates(False)
        # only if a sixth split were made (the bound broken): what carol's failure taught path finding is forgotten
        self.at_split[5] = lambda: self.alice.network.path_finder.reset_liquidity_hints()

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p3, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'R6: result={result} failed htlcs={codes} splits={len(self.split_calls)} tried={self.tried}')
            cannot = 'Channel cannot send update_add_htlc'
            self.assertEqual([('ab', p1, ADDED), ('ac', p3, ADDED), ('ab', half, cannot), ('ab', half, cannot),
                              ('ac', half, ADDED), ('ac', half, ADDED),
                              ('ac', quarter, ADDED), ('ab', quarter, cannot),
                              ('ab', quarter // 2, cannot), ('ab', quarter // 2, cannot)], self.tried[:10])
            self.assertEqual({'carol': 1}, self.refused_by)
            self.assertEqual(5, len(self.split_calls))
            self.assertIs(False, result)  # not 'hung', not paid
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'] * 2 + ['MPP_TIMEOUT'] * 3, codes)
            self.assertEqual(10, len(self.tried))
            self.assertNotEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            self.assertEqual([], await self._no_htlc_of_alice_left(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    # -- R7–R10b (BR-461, track drain-before-resplit-461): before the split made at once with parts in flight, what has
    #    already come back is collected, without waiting --

    async def test_r7_a_receivers_timeout_already_back_ends_the_payment_before_the_split_made_at_once(self):
        """R7 (BR-461 brief item 1; review B of BR-447, probe4 reversed): the start of the R cells, with p3 small enough
        that alice-carol could carry p1 as well; the route search of round 2 (the round then refused whole) waits until
        dave's failure of p3 is back in alice's queue (dave's MPP_EXPIRY of the harness; the cell produces it and asserts
        it below). Expected: alice collects that failure before splitting again, and the payment ends with it after TWO
        splits — no part goes to dave after his MPP timeout. At return: nothing of the payment unresolved, the invoice
        failed (not in flight, so a retry is not refused), the payment session gone, the reason told: our own limit
        (T1; pay-honest-end plan v2 D2 + E2: the rest left unsent after our refusal outranks dave's MPP_TIMEOUT).
        Printed: how it ended."""
        self._setup()
        p1 = 20_000_000
        p3 = 30_000_000
        self._part_in_flight_then_round_refused_on_alice_bob(p1, p3)
        self._round_waits_for_queued(2, 1)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p3, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            in_flight_at_return = self.alice.has_unresolved_sent_htlcs(lnaddr.paymenthash)
            status_at_return = self.alice.get_invoice_status(invoice)
            session_at_return = (lnaddr.paymenthash + lnaddr.payment_secret) in self.alice._paysessions
            told_at_return = self._told_at_return(lnaddr.paymenthash)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'R7: result={result} failed htlcs={codes} splits={len(self.split_calls)} tried={self.tried} '
                  f'in flight at return={in_flight_at_return} status={status_at_return} told={told_at_return}')
            self.assertEqual(1, self.queued, "precondition: dave's failure of p3 back in the queue during round 2")
            self.assertIs(False, in_flight_at_return)
            self.assertEqual(PR_FAILED, status_at_return)
            self.assertIs(False, session_at_return)
            # pay-honest-end (plan v2 expected-red row 5, E2): the rest unsent after our refusal is the cause
            self.assertEqual([self.T1], told_at_return)
            self.assertEqual(2, len(self.split_calls))
            self.assertEqual([('ab', p1, ADDED), ('ac', p3, ADDED)]
                             + [('ab', p1 // 2, 'Channel cannot send update_add_htlc')] * 2, self.tried)
            self.assertIs(False, result)
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE', 'MPP_TIMEOUT'], codes)
            self.assertEqual([], await self._no_htlc_of_alice_left(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    def _bob_dave_cannot_send(self):
        """what alice's path finding holds as the amount bob cannot send on to dave (None: nothing)"""
        chan_bd = self.graph.channels[('bob', 'dave')][0]
        bob = self.graph.workers['bob'].node_keypair.pubkey
        dave = self.dave.node_keypair.pubkey
        hint = self.alice.network.path_finder.liquidity_hints.get_hint(chan_bd.short_channel_id)
        return hint.cannot_send(bob < dave)

    async def test_r8_the_split_made_at_once_knows_a_failure_already_back(self):
        """R8 (BR-461 brief item 3: limit (v) of the BR-447 plan lifted; plan-check E5): round 1 (given) — six parts of
        10 000 000 msat over alice-bob, which has five slots for alice's htlcs (asserted below): the sixth is refused, the
        others go (R2a), and bob cannot forward the first (temporary channel failure); dave holds the others (his
        MPP_EXPIRY set to 4 s by the cell). Round 2 (given) — the sixth's amount in two halves over alice-carol, after
        whose routes were found alice stops sending updates on alice-carol (set by the cell): refused whole; its route
        search waits until bob's failure is back in alice's queue (produced and asserted below). Expected: the split
        made at once asks for the refused amount AND the failed one, 20 000 000 msat; when alice asks for it, her path
        finding already holds what bob's failure taught (bob cannot send 10 000 000 msat on to dave) and the payment's
        one failed part weighs in its penalty (1 + 1/10, by hand); alice-carol takes updates again then (set by the
        cell), dave is paid after THREE splits."""
        self._setup()
        self.dave.MPP_EXPIRY = 4
        amount = 60_000_000
        self.assertEqual(5, self.chan_ab.htlc_slots_left(LOCAL))
        self._given_splits({0: [(self.chan_ab, [10_000_000] * 6)], 1: [(self.chan_ac, [5_000_000, 5_000_000])]})
        self._refuses_the_first('bob', 1)
        self.before_part[6] = lambda: self.chan_ac.set_can_send_ctx_updates(False)
        self._round_waits_for_queued(2, 1)
        self.at_the_split_made_at_once = None

        def at_split_2():
            self.at_the_split_made_at_once = (self._bob_dave_cannot_send(), self.paysession.penalty_weight())
            self.chan_ac.set_can_send_ctx_updates(True)
        self.at_split[2] = at_split_2

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'R8: result={result} failed htlcs={codes} splits={self.split_calls} tried={self.tried} '
                  f'at the split made at once={self.at_the_split_made_at_once}')
            self.assertEqual(1, self.queued, "precondition: bob's failure back in the queue during round 2")
            self.assertEqual([60_000_000, 10_000_000, 20_000_000], self.split_calls[:3])
            self.assertEqual((10_000_000, 1.1), self.at_the_split_made_at_once)
            self.assertEqual([('ab', 10_000_000, ADDED)] * 5 + [('ab', 10_000_000, 'Too many HTLCs already in channel')]
                             + [('ac', 5_000_000, 'Channel cannot send update_add_htlc')] * 2, self.tried[:8])
            self.assertEqual({'bob': 1}, self.refused_by)
            self.assertIs(True, result)
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'], codes)
            self.assertEqual(3, len(self.split_calls))
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            raise Done()
        await self._run(scenario)

    async def test_r9_everything_back_before_the_split_made_at_once_does_not_spend_it(self):
        """R9 (BR-461 plan v1 D4 (c)): as R8, but bob cannot forward any of the five: when round 2 is refused whole, all
        five failures are back in alice's queue (produced and asserted below) — nothing is in flight any more once they
        are collected. Expected: the next round is the one after a collection, made without waiting: it asks for all
        60 000 000 msat, and the split made at once with parts in flight is not spent by it. Round 3 (given; the
        liquidity hints forgotten first) — 50 000 000 msat over alice-carol and 10 000 000 over alice-bob, which stops
        taking updates after their routes were found (set by the cell): one added, one refused (R2a). Round 4 (given;
        alice-bob takes updates again when alice asks for that split and stops once more after the routes were found) —
        the refused amount in two halves over alice-bob: refused whole, 50 000 000 msat in flight, nothing back. So
        alice splits at once (round 5, the wallet's own) and dave is paid, after FIVE splits."""
        self._setup()
        self.dave.MPP_EXPIRY = 4
        amount = 60_000_000
        self.assertEqual(5, self.chan_ab.htlc_slots_left(LOCAL))
        self._given_splits({0: [(self.chan_ab, [10_000_000] * 6)], 1: [(self.chan_ac, [5_000_000, 5_000_000])],
                            2: [(self.chan_ac, [50_000_000]), (self.chan_ab, [10_000_000])],
                            3: [(self.chan_ab, [5_000_000, 5_000_000])]})
        self._refuses_the_first('bob', 5)
        self.before_part[6] = lambda: self.chan_ac.set_can_send_ctx_updates(False)
        self._round_waits_for_queued(2, 5)

        def at_split_2():
            self.alice.network.path_finder.reset_liquidity_hints()
            self.chan_ac.set_can_send_ctx_updates(True)
        self.at_split[2] = at_split_2
        self.before_part[8] = lambda: self.chan_ab.set_can_send_ctx_updates(False)
        self.at_split[3] = lambda: self.chan_ab.set_can_send_ctx_updates(True)
        self.before_part[10] = lambda: self.chan_ab.set_can_send_ctx_updates(False)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'R9: result={result} failed htlcs={codes} splits={self.split_calls} tried={self.tried}')
            cannot = 'Channel cannot send update_add_htlc'
            self.assertEqual(5, self.queued, "precondition: bob's five failures back in the queue during round 2")
            self.assertEqual([60_000_000, 10_000_000, 60_000_000, 10_000_000, 10_000_000], self.split_calls)
            self.assertEqual([('ab', 10_000_000, ADDED)] * 5 + [('ab', 10_000_000, 'Too many HTLCs already in channel')]
                             + [('ac', 5_000_000, cannot)] * 2, self.tried[:8])
            self.assertEqual(sorted([('ac', 50_000_000, ADDED), ('ab', 10_000_000, cannot)]), sorted(self.tried[8:10]))
            self.assertEqual([('ab', 5_000_000, cannot)] * 2, self.tried[10:12])
            self.assertEqual({'bob': 5}, self.refused_by)
            self.assertIs(True, result)  # not dave's MPP timeout: round 4 did not wait
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'] * 5, codes)
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            self.assertEqual(10_000_000, sum(a for n, a, outcome in self.tried[12:] if outcome == ADDED))
            raise Done()
        await self._run(scenario)

    def _r10_start(self) -> int:
        """R10's start. Round 1 (given) — 60 000 000 msat in two halves over alice-bob, after whose routes were found
        alice stops sending updates on alice-bob (set by the cell): refused whole, nothing in flight, so alice splits
        once more (R2b' spent). Round 2 (given) — six parts of 10 000 000 msat over alice-carol, which has five slots for
        alice's htlcs (asserted below): the sixth is refused, the others go (R2a), and carol cannot forward any of the
        five (temporary channel failure). Round 3 (given; alice-bob takes updates again when alice asks for that split
        and stops once more after the routes were found) — the sixth's amount in two halves over alice-bob: refused
        whole; its route search waits until carol's five failures are back in alice's queue. Round 4: the wallet's own
        (the liquidity hints forgotten and alice-bob taking updates again when alice asks for it). Returns the amount."""
        self._setup()
        amount = 60_000_000
        self.assertEqual(5, self.chan_ac.htlc_slots_left(LOCAL))
        self._given_splits({0: [(self.chan_ab, [amount // 2, amount // 2])],
                            1: [(self.chan_ac, [10_000_000] * 6)],
                            2: [(self.chan_ab, [5_000_000, 5_000_000])]})
        self.before_part[0] = lambda: self.chan_ab.set_can_send_ctx_updates(False)
        self._refuses_the_first('carol', 5)
        self.at_split[2] = lambda: self.chan_ab.set_can_send_ctx_updates(True)
        self.before_part[8] = lambda: self.chan_ab.set_can_send_ctx_updates(False)
        self._round_waits_for_queued(3, 5)

        def at_split_3():
            self.alice.network.path_finder.reset_liquidity_hints()
            self.chan_ab.set_can_send_ctx_updates(True)
        self.at_split[3] = at_split_3
        return amount

    async def test_r10_everything_back_after_the_one_more_split_was_spent_goes_on_paying(self):
        """R10 (BR-461 plan v1 D4 (c), not R2b'): the start above. Expected: once carol's five failures are collected
        nothing is in flight, and the payment goes on as after a collection — it does not end with alice's own refusal
        although the one more split with nothing in flight was spent in round 1: round 4 asks for all 60 000 000 msat
        and dave is paid, after FOUR splits."""
        amount = self._r10_start()

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'R10: result={result} failed htlcs={codes} splits={self.split_calls} tried={self.tried}')
            cannot = 'Channel cannot send update_add_htlc'
            self.assertEqual(5, self.queued, "precondition: carol's five failures back in the queue during round 3")
            self.assertEqual([('ab', amount // 2, cannot)] * 2 + [('ac', 10_000_000, ADDED)] * 5
                             + [('ac', 10_000_000, 'Too many HTLCs already in channel')]
                             + [('ab', 5_000_000, cannot)] * 2, self.tried[:10])
            self.assertEqual({'carol': 5}, self.refused_by)
            self.assertEqual([60_000_000, 60_000_000, 10_000_000, 60_000_000], self.split_calls)
            self.assertIs(True, result)
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'] * 5, codes)
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            raise Done()
        await self._run(scenario)

    async def test_r10b_everything_back_still_counts_the_attempts(self):
        """R10b (BR-461 plan-check E2: the attempts check after a collection without waiting): R10, the payment limited
        to 5 attempts. Expected: the five failures collected before round 4 use them up — the payment gives up there,
        after THREE splits, nothing of it unresolved at return; the reason told is our own limit (T1; pay-honest-end
        plan v2 D2 + E2: the rest left unsent after our refusal outranks 'Giving up after 5 attempts')."""
        amount = self._r10_start()

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice, attempts=5)
            in_flight_at_return = self.alice.has_unresolved_sent_htlcs(lnaddr.paymenthash)
            told_at_return = self._told_at_return(lnaddr.paymenthash)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'R10b: result={result} failed htlcs={codes} splits={self.split_calls} tried={self.tried} '
                  f'in flight at return={in_flight_at_return} told={told_at_return}')
            self.assertEqual(5, self.queued, "precondition: carol's five failures back in the queue during round 3")
            self.assertEqual(3, len(self.split_calls))
            self.assertIs(False, in_flight_at_return)
            self.assertIs(False, result)
            # pay-honest-end (plan v2 expected-red row 6, E2): the rest unsent after our refusal is the cause
            self.assertEqual([self.T1], told_at_return)
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'] * 5, codes)
            self.assertEqual(10, len(self.tried))
            raise Done()
        await self._run(scenario)

    # -- R11–R13 (BR-461, fix round 1 of track drain-before-resplit-461): what the collection without waiting meets
    #    besides the receiver's MPP timeout, and the wait of step 3 skipped only after it --

    async def test_r11_a_success_already_back_ends_the_payment_before_the_split_made_at_once(self):
        """R11 (review B F1 of BR-461): the start of R7, but dave takes p3 alone as the whole payment — when alice asks
        for round 2's split, the cell puts on dave's channel with carol a just-in-time opening fee equal to p1, so what
        dave holds covers the invoice's amount less that fee, and he settles p3. Round 2's route search waits until that
        success is back in alice's queue (produced and asserted below). Expected: alice knows the preimage before
        she tries round 2's parts and tries none (pay-persist D3), collects the success, and the payment ends paid after
        TWO splits — nothing more is sent, so nothing is paid twice:
        what alice added in all is the invoice's amount once (p1, which bob failed, and p3). At return the payment
        session is gone. Printed: how it ended."""
        await self._r11(tried_in_round_2=0)

    async def test_r11b_the_same_with_the_attempts_given(self):
        """R11b (pay-persist, check E5): R11 with the attempts limited to 10, a payment the preimage does not stop before its
        next part (pay-persist D3 is for a payment whose attempts are not given). Expected: round 2's two parts are
        tried and refused by alice, and the collection without waiting (BR-461) finds the success: the rest as R11."""
        await self._r11(tried_in_round_2=2, attempts=10)

    async def _r11(self, *, tried_in_round_2: int, **pay_kwargs):
        self._setup()
        p1 = 20_000_000
        p3 = 30_000_000
        self._part_in_flight_then_round_refused_on_alice_bob(p1, p3)
        self._round_waits_for_queued(2, 1)
        chan_dc = self.graph.channels[('dave', 'carol')][0]
        forget_hints = self.at_split[1]

        def at_split_1():
            forget_hints()
            chan_dc.jit_opening_fee = p1
        self.at_split[1] = at_split_1

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p3, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice, **pay_kwargs)
            session_at_return = (lnaddr.paymenthash + lnaddr.payment_secret) in self.alice._paysessions
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'R11: result={result} failed htlcs={codes} splits={self.split_calls} tried={self.tried} '
                  f'session at return={session_at_return}')
            self.assertEqual(1, self.queued, "precondition: dave's settling of p3 back in the queue during round 2")
            self.assertEqual([p1 + p3, p1], self.split_calls)
            self.assertEqual([('ab', p1, ADDED), ('ac', p3, ADDED)]
                             + [('ab', p1 // 2, 'Channel cannot send update_add_htlc')] * tried_in_round_2, self.tried)
            self.assertEqual(p1 + p3, sum(a for _n, a, outcome in self.tried if outcome == ADDED))
            self.assertIs(True, result)
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'], codes)
            self.assertIs(False, session_at_return)
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            raise Done()
        await self._run(scenario)

    async def test_r12_a_final_answer_of_the_receiver_already_back_ends_the_payment_with_it(self):
        """R12 (review B F2 of BR-461): the start of R7, but when alice asks for round 2's split dave forgets the
        invoice (the cell makes his lookup of the payment he is to receive find nothing), so he fails p3 with
        incorrect_or_unknown_payment_details — a final answer of the receiver other than his MPP timeout. Round 2's
        route search waits until that failure is back in alice's queue (produced and asserted below). Expected: alice
        collects it before splitting again, and the payment ends with it after TWO splits, nothing more sent; at return
        nothing of the payment unresolved, the payment session gone, and dave's answer told as the reason. Printed: how
        it ended."""
        self._setup()
        p1 = 20_000_000
        p3 = 30_000_000
        self._part_in_flight_then_round_refused_on_alice_bob(p1, p3)
        self._round_waits_for_queued(2, 1)
        forget_hints = self.at_split[1]
        dave_payment_info = self.dave.get_payment_info

        def at_split_1():
            forget_hints()
            self.dave.get_payment_info = lambda payment_hash, *, direction: (
                None if direction == RECEIVED else dave_payment_info(payment_hash, direction=direction))
        self.at_split[1] = at_split_1

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p3, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            in_flight_at_return = self.alice.has_unresolved_sent_htlcs(lnaddr.paymenthash)
            session_at_return = (lnaddr.paymenthash + lnaddr.payment_secret) in self.alice._paysessions
            told_at_return = self._told_at_return(lnaddr.paymenthash)
            codes = [h.failure_msg.code_name() for h in (log or []) if not h.success]
            print(f'R12: result={result} failed htlcs={codes} splits={self.split_calls} tried={self.tried} '
                  f'in flight at return={in_flight_at_return} session at return={session_at_return} '
                  f'told={told_at_return}')
            self.assertEqual(1, self.queued, "precondition: dave's failure of p3 back in the queue during round 2")
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE', 'INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS'], codes)
            self.assertEqual([p1 + p3, p1], self.split_calls)
            self.assertEqual([('ab', p1, ADDED), ('ac', p3, ADDED)]
                             + [('ab', p1 // 2, 'Channel cannot send update_add_htlc')] * 2, self.tried)
            self.assertIs(False, result)
            self.assertIs(False, in_flight_at_return)
            self.assertIs(False, session_at_return)
            self.assertEqual(['The recipient did not accept the payment: this invoice may already be paid, cancelled or '
                              'expired. The money returns to your wallet.'], told_at_return)
            raise Done()
        await self._run(scenario)

    async def test_r13_nothing_to_send_and_nothing_in_flight_waits_without_holding_the_event_loop(self):
        """R13 (reviews A F1, B F3 of BR-461): step 3's wait is skipped only in a round whose collection without waiting
        took the last part in flight; on every other path it is as on the base. Here pay_to_node is called as a
        forwarding (fw_payment_key) with nothing to send (amount_to_pay 0) and nothing in flight, the attempts not
        limited, alice's PAYMENT_TIMEOUT lowered by the cell (it bounds a loop that never yields: the attempts check
        ends it then). The cell gives the event loop a given number of turns and counts those after which the call is
        still under way. Expected, as on the base: the call waits in step 3, so after every turn it is still under way
        (the count equals the turns given); cancelled then, it recorded no attempt. A round loop that never yields
        gives the cell no turn before it ends at the attempts check: the count is then nothing."""
        self._setup()
        self.alice.PAYMENT_TIMEOUT = 1  # seconds: what a round loop that never yields spins before the attempts check
        turns = 5

        async def scenario():
            lnaddr, _invoice = self.prepare_invoice(self.dave, amount_msat=1_000_000, include_routing_hints=True)
            call = asyncio.ensure_future(self.alice.pay_to_node(
                node_pubkey=self.dave.node_keypair.pubkey, payment_hash=lnaddr.paymenthash,
                payment_secret=lnaddr.payment_secret, amount_to_pay=0,
                min_final_cltv_delta=lnaddr.get_min_final_cltv_delta(), r_tags=lnaddr.get_routing_info(),
                invoice_features=lnaddr.get_features(), fw_payment_key='forwarding-of-nothing',
                budget=PaymentFeeBudget.from_invoice_amount(invoice_amount_msat=1_000_000, config=self.alice.config)))
            under_way = 0  # turns after which the call was still under way
            for _ in range(turns):
                await asyncio.sleep(0)
                if call.done():
                    break
                under_way += 1
            ended = 'under way' if not call.done() else repr(call.exception())
            call.cancel()
            try:
                await call
            except (asyncio.CancelledError, PaymentFailure):
                pass
            attempts = self.alice.logs[lnaddr.paymenthash.hex()]
            print(f'R13: turns given={turns} under way after={under_way} the call={ended} attempts={attempts}')
            self.assertEqual((turns, 'under way'), (under_way, ended))
            self.assertEqual([], attempts)
            raise Done()
        await self._run(scenario)

    async def test_r14_a_refused_round_counts_no_fee_and_a_failure_collected_without_waiting_gives_its_fee_back(self):
        """R14 (track pay-ceiling plan v1 D3; its check E9: S8b, S10). The payment's fee budget 1 000 000 msat (the
        cell's literal). The start of the R cells, but carol, not dave, fails p3 (temporary channel failure), and only
        once alice asked for round 2's split; round 2's route search waits until that failure is back in her queue. So:
        round 1 — p1 (20 000 000) over alice-bob fails at bob, p3 (30 000 000) over alice-carol is in flight; round 2 —
        p1's halves over alice-bob, refused whole by alice; BR-461's collection without waiting then takes p3's failure;
        round 3 — what is left. By hand: carol's fee for p3 is 1000 + 30 = 1 030 msat. Expected budgets handed to the
        route search: round 1 1 000 000 (nothing in flight); round 2 1 000 000 − 1 030 = 998 970 (p1's fee back, p3's
        in flight); round 3 1 000 000 (p3's fee back by that collection; the refused halves never counted)."""
        self._setup()
        p1, p3 = 20_000_000, 30_000_000
        self._part_in_flight_then_round_refused_on_alice_bob(p1, p3)
        carol_fails = asyncio.Event()
        self._refuses_the_first('carol', 1, hold_until=carol_fails)
        forget_hints = self.at_split[1]

        def at_split_1():
            forget_hints()
            carol_fails.set()
        self.at_split[1] = at_split_1
        self._round_waits_for_queued(2, 1)
        rounds = []
        orig_routes = self.alice.create_routes_for_payment

        def create_routes_for_payment(**kwargs):
            rounds.append(kwargs['budget'].fee_msat)
            return orig_routes(**kwargs)
        self.alice.create_routes_for_payment = create_routes_for_payment
        budget = PaymentFeeBudget.from_invoice_amount(
            invoice_amount_msat=p1 + p3, config=self.alice.config)._replace(fee_msat=1_000_000)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p3, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice, budget=budget)
            print(f'R14: result={result} rounds={rounds} tried={self.tried} queued={self.queued}')
            self.assertEqual(1, self.queued, "precondition: carol's failure of p3 back in the queue during round 2")
            self.assertEqual([('ab', p1, ADDED), ('ac', p3, ADDED)]
                             + [('ab', p1 // 2, 'Channel cannot send update_add_htlc')] * 2, self.tried[:4])
            self.assertEqual([1_000_000, 998_970, 1_000_000], rounds[:3])
            raise Done()
        await self._run(scenario)

    # -- K4: the slot count of a channel --

    async def test_k4_a_part_refused_for_the_slot_count_does_not_end_the_payment(self):
        """K4: six parts of 10 000 000 msat over alice-bob, which has five slots for alice's htlcs (the harness's
        max_accepted_htlcs; asserted below). Expected: the sixth is refused by alice ('Too many HTLCs already in
        channel'), split again, dave is paid."""
        self._setup()
        self.assertEqual(5, self.chan_ab.htlc_slots_left(LOCAL))
        self._given_splits({0: [(self.chan_ab, [10_000_000] * 6)]})

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=60_000_000, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual([('ab', 10_000_000, ADDED)] * 5 + [('ab', 10_000_000, 'Too many HTLCs already in channel')],
                             self.tried[:6])
            self.assertIs(True, result)  # not 'hung'
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            raise Done()
        await self._run(scenario)

    # -- K7: a PaymentFailure raised AFTER the htlc was added is not a refusal (plan D2) --

    async def test_k7_a_failure_after_the_htlc_was_added_still_ends_the_payment(self):
        """K7: the first part's htlc is added to alice-bob and sent, and only then a PaymentFailure comes up (made by
        the cell: a wrapper of alice's peer's send_htlc). That htlc is in the channel, so splitting its amount again
        could pay it twice. Expected (as on the base): the payment ends with that failure; no second split, the second
        part is not tried."""
        self._setup()
        p1 = p2 = 20_000_000
        self._given_splits({0: [(self.chan_ab, [p1, p2])]})
        peer = self.alice.lnpeermgr.get_peer_by_pubkey(self.chan_ab.node_id)
        orig_send_htlc = peer.send_htlc
        self.sent_then_failed = 0

        def send_htlc(**kwargs):
            htlc = orig_send_htlc(**kwargs)
            if self.sent_then_failed == 0:
                self.sent_then_failed += 1
                raise PaymentFailure('failed after the add (test)')
            return htlc
        peer.send_htlc = send_htlc

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p2, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual((False, []), (result, log))
            self.assertEqual(1, self.sent_then_failed)
            self.assertEqual([('ab', p1, 'failed after the add (test)')], self.tried)
            self.assertEqual(1, len(self.split_calls))
            raise Done()
        await self._run(scenario)

    async def test_k7b_a_failure_after_the_add_still_ends_a_payment_that_refused_a_part_before(self):
        """K7b (plan D2', in a session that already refused a part and has parts in flight): round 1 — six parts of
        10 000 000 msat over alice-bob, which has five slots for alice's htlcs (asserted below): the sixth is refused,
        the others go and dave holds them for the rest. Round 2 (given) — the sixth's amount over alice-carol: its htlc
        is added and sent, and only then a PaymentFailure comes up (made by the cell, as in K7). Expected (as K7): the
        payment ends with that failure at once — the htlc it did not count is not split again (that could pay twice),
        no third split, no wait for the parts in flight."""
        self._setup()
        amount = 60_000_000
        self.assertEqual(5, self.chan_ab.htlc_slots_left(LOCAL))
        self._given_splits({0: [(self.chan_ab, [10_000_000] * 6)], 1: [(self.chan_ac, [10_000_000])]})
        peer = self.alice.lnpeermgr.get_peer_by_pubkey(self.chan_ac.node_id)
        orig_send_htlc = peer.send_htlc
        self.sent_then_failed = 0

        def send_htlc(**kwargs):
            htlc = orig_send_htlc(**kwargs)
            if self.sent_then_failed == 0:
                self.sent_then_failed += 1
                raise PaymentFailure('failed after the add (test)')
            return htlc
        peer.send_htlc = send_htlc

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual([('ab', 10_000_000, ADDED)] * 5
                             + [('ab', 10_000_000, 'Too many HTLCs already in channel'),
                                ('ac', 10_000_000, 'failed after the add (test)')], self.tried)
            self.assertEqual((False, []), (result, log))
            self.assertEqual(1, self.sent_then_failed)
            self.assertEqual(2, len(self.split_calls))
            raise Done()
        await self._run(scenario)

    # -- K8: a forwarding session (fw_payment_key) keeps today's end (plan D3, brief item 5) --

    async def test_k8_a_forwarding_session_still_ends_at_the_refusal(self):
        """K8: pay_to_node called as the forwarding of a payment does (fw_payment_key given; no trampoline setting, no
        trampoline onion), with the split of K1. Expected (as on the base): PaymentFailure at the refused second part,
        alice-carol never tried. pay-honest-end (plan v2 D2 + E5; review A F1): a forwarding session is not a payment of
        our own — it keeps no reason for the user (nothing would ever drop it)."""
        self._setup()
        can_send_ab = self.chan_ab.available_to_spend(LOCAL)
        p1 = can_send_ab // 2
        p2 = can_send_ab - p1
        p3 = 50_000_000
        self._given_splits({0: [(self.chan_ab, [p1, p2]), (self.chan_ac, [p3])]})
        key = 'forwarding-k8'
        self.alice.active_forwardings[key] = []

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p2 + p3, include_routing_hints=True)
            with self.assertRaises(PaymentFailure) as ctx:
                await util.wait_for2(self.alice.pay_to_node(
                    node_pubkey=self.dave.node_keypair.pubkey,
                    payment_hash=lnaddr.paymenthash,
                    payment_secret=lnaddr.payment_secret,
                    amount_to_pay=p1 + p2 + p3,
                    min_final_cltv_delta=lnaddr.get_min_final_cltv_delta(),
                    r_tags=lnaddr.get_routing_info(),
                    invoice_features=lnaddr.get_features(),
                    budget=PaymentFeeBudget.from_invoice_amount(invoice_amount_msat=p1 + p2 + p3, config=self.alice.config),
                    fw_payment_key=key,
                ), timeout=10)
            self.assertTrue(str(ctx.exception).startswith('Not enough balance. can send: '), str(ctx.exception))
            self.assertEqual([('ab', p1, ADDED), ('ab', p2)], [self.tried[0], self.tried[1][:2]])
            self.assertEqual(2, len(self.tried))
            self.assertEqual({}, self.alice._payment_failure_reasons)
            raise Done()
        await self._run(scenario)

    # -- K3 (brief item 3, BR-272): the in-flight value limit of a channel, after the first parts failed on the path --

    async def test_k3_a_part_refused_by_the_in_flight_limit_after_failed_parts_does_not_end_the_payment(self):
        """K3: alice-bob takes at most amount + 2600 msat in flight (bob's limit). Round 1: two parts of 50 000 000
        msat over alice-bob (with bob's two fees: within the limit — asserted below); bob cannot forward either
        (temporary channel failure). Round 2: three parts over alice-bob, 40 000 000 + 30 000 000 + 30 000 000 msat: with
        bob's three fees above the limit (asserted below), so the third is refused by alice's own in-flight check.
        Measured on the way: when round 2 starts, the failed parts of round 1 are no longer counted in the channel
        (BR-272's premise). Expected: the refused part is split again (alice-carol), dave is paid."""
        self._setup()
        amount = 100_000_000
        limit = amount + 2600
        self.chan_ab.config[REMOTE].max_htlc_value_in_flight_msat = limit
        self.chan_ba.config[LOCAL].max_htlc_value_in_flight_msat = limit
        round2 = [40_000_000, 30_000_000, 30_000_000]
        self.assertGreater(sum(round2) + sum(_bob_fee(a) for a in round2), limit)
        self.assertLessEqual(amount + 2 * _bob_fee(amount // 2), limit)
        self._given_splits({0: [(self.chan_ab, [amount // 2, amount // 2])], 1: [(self.chan_ab, round2)]})
        self._bob_refuses_the_first(2)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual(2, self.bob_refused)
            # round 1: both parts added (nothing counted before the first, the first before the second)
            self.assertEqual([('ab', 50_000_000, ADDED), ('ab', 50_000_000, ADDED)], self.tried[:2])
            self.assertEqual([('ab', 0), ('ab', 50_000_000 + _bob_fee(50_000_000))], self.counted[:2])
            # round 2 starts with nothing of round 1 counted: the failed parts were removed before alice saw the failure
            self.assertEqual(('ab', 0), self.counted[2])
            self.assertEqual([('ab', 40_000_000, ADDED), ('ab', 30_000_000, ADDED)], self.tried[2:4])
            self.assertEqual(('ab', 30_000_000), self.tried[4][:2])
            self.assertEqual('HTLC value sum (sum of pending htlcs plus new htlc) would exceed max allowed: '
                             f'{limit / 1000} sat', self.tried[4][2])
            self.assertIs(True, result)  # not 'hung'
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            raise Done()
        await self._run(scenario)

    # -- pay-honest-end (BR-476 + BR-442; plan v2 + E11-E15): the reason a payment fails with, kept until the last part
    #    resolves and told in words; the invoice page's line while parts are held or waited for. Expected texts: the
    #    English masters below, typed by hand from plan v2 D2/D4 (never read from the code) --

    T1 = ('Your channels cannot send this amount right now: not enough room in them for it with the fees, '
          'or a channel is not ready.')
    T2 = 'No route was found for part of the amount.'
    T3 = 'The recipient did not receive the whole amount in time and returned the parts.'
    T4 = 'Nodes on the way could not pass the payment on (a temporary failure). Try again later.'
    T5 = 'The reason is unknown: the app was closed while the payment was on the way.'
    T7 = ('Payment in progress... The rest of the amount cannot be sent yet; waiting for the parts on the way to come '
          'back.')

    def _held(self, payment_hash):
        """what the wallet tells the invoice page while the session is over and parts are held (None on the base,
        which has no such reading: the cells then fail on their assertion, not on a missing attribute)"""
        return getattr(self.alice, 'held_payment_failure', lambda h: None)(payment_hash)

    def _wait_note(self, payment_hash):
        """what the wallet tells the invoice page while its session waits for parts with part of the amount unsent
        (None on the base)"""
        return getattr(self.alice, 'payment_wait_note', lambda h: None)(payment_hash)

    def _record_at_invoice_status(self, payment_hash, read) -> list:
        """read(payment_hash) at every invoice_status of alice's wallet for that hash, in order (the listener runs on
        the loop's thread, at the moment of the trigger)"""
        seen = []

        def on_status(*args):
            wallet, key, _status = args[-3:]
            if wallet is self.alice.wallet and key == payment_hash.hex():
                seen.append(read(payment_hash))
        self._on_status = on_status  # (callbacks are held weakly)
        util.register_callback(on_status, ['invoice_status'])
        self.addCleanup(util.unregister_callback, on_status)
        return seen

    def _k9_held(self) -> int:
        """K9's shape, the brief's regtest case: p1 over alice-bob fails at bob (temporary channel failure; no other
        path for it: alice-bob frozen for sending when alice asks for her second split), p2 over alice-carol reaches
        dave, who holds it for the rest until his MPP timeout. Returns the invoice amount"""
        self._setup()
        p1 = 20_000_000
        p2 = self.chan_ac.available_to_spend(LOCAL) - 1_000_000
        self._given_splits({0: [(self.chan_ab, [p1]), (self.chan_ac, [p2])]})
        self._bob_refuses_the_first(1)
        self.at_split[1] = lambda: self.chan_ab.set_frozen_for_sending(True)
        return p1 + p2

    async def test_h1_no_route_for_the_rest_ends_at_once_and_keeps_its_reason_until_the_held_part_resolves(self):
        """H1 (brief items 1-3; plan v2 D1-D3, E6): K9's shape. Expected: the payment ends at once (one failure in the
        log, nothing told yet), the invoice stays in flight while dave holds p2, and the page's reading is the reason
        «No route was found for part of the amount.» — already at the last trigger before pay_invoice returns (so the
        line shows at once, not at the next part's resolution). After dave's MPP timeout that same reason is told once
        (on the base: an empty reason), the invoice is failed, nothing is kept; a retry is allowed and, alice-bob still
        frozen and alice-carol too small for the whole amount, ends with 'No path found' (nothing in flight)."""
        amount = self._k9_held()

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            h = lnaddr.paymenthash
            at_trigger = self._record_at_invoice_status(h, self._held)
            result, log = await self._pay_bounded(invoice)
            held_at_trigger = list(at_trigger)
            told_at_return = self._told_at_return(h)
            status_at_return = self.alice.get_invoice_status(invoice)
            unresolved_at_return = self.alice.has_unresolved_sent_htlcs(h)
            held_at_return = self._held(h)
            told = await self._reason(h)
            self.assertEqual(self.T2, told)
            self.assertEqual(self.T2, held_at_return)
            self.assertEqual(self.T2, held_at_trigger[-1] if held_at_trigger else None)
            self.assertIs(False, result)
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'], [x.failure_msg.code_name() for x in log])
            self.assertEqual([], told_at_return)
            self.assertEqual(PR_INFLIGHT, status_at_return)
            self.assertIs(True, unresolved_at_return)
            self.assertEqual([], await self._no_htlc_of_alice_left(h))
            self.assertEqual(PR_FAILED, self.alice.get_invoice_status(invoice))
            self.assertEqual({}, getattr(self.alice, '_payment_failure_reasons', None))
            self.assertIsNone(self._held(h))
            result2, _log2 = await self._pay_bounded(invoice)
            self.assertIs(False, result2)
            self.assertEqual([self.T2, 'No path found'], [r for k, r in self.reasons if k == h.hex()])
            raise Done()
        await self._run(scenario)

    async def test_h11_nothing_kept_while_a_part_is_held_reads_as_in_progress(self):
        """H11 (plan v2 D3 + E3): K9's shape; at return the kept reason is dropped, as after a restart of the app (the
        session that chose it did not run in this process). Expected: the page's reading is None (the page keeps
        «Payment in progress...»: the outcome is not known) although a part is held and nothing is being paid; once
        dave's MPP timeout fails it, the reason told is the one for an unknown outcome."""
        amount = self._k9_held()

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            h = lnaddr.paymenthash
            result, _log = await self._pay_bounded(invoice)
            self.assertIs(False, result)
            self.assertEqual(self.T2, self._held(h))  # (the state is produced: a reason kept, a part held)
            self.alice._payment_failure_reasons.clear()
            self.assertIs(True, self.alice.has_unresolved_sent_htlcs(h))
            self.assertIsNone(self._held(h))
            self.assertEqual(self.T5, await self._reason(h))
            raise Done()
        await self._run(scenario)

    def _k2b_shape(self) -> int:
        """K2b's shape — the owner's: two parts over alice-bob that together are all it can send (the second refused by
        alice's balance check) and nearly all of alice-carol in one; the rest finds no path, alice waits for the parts
        in flight (R3), dave fails them after his MPP timeout. Returns the invoice amount"""
        self._setup()
        can_send_ab = self.chan_ab.available_to_spend(LOCAL)
        p1 = can_send_ab // 2
        p2 = can_send_ab - p1
        p3 = self.chan_ac.available_to_spend(LOCAL) - 1_000_000
        self._given_splits({0: [(self.chan_ab, [p1, p2]), (self.chan_ac, [p3])]})
        return p1 + p2 + p3

    async def test_h2_the_owners_shape_ends_with_our_own_limit_not_the_receivers_timeout(self):
        """H2 (brief item 2, BR-442; plan v2 D2 winner (2)): K2b's shape. Expected: the reason told is our own limit in
        words, not 'MPP_TIMEOUT' (the base)."""
        amount = self._k2b_shape()

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual(self.T1, await self._reason(lnaddr.paymenthash))
            self.assertIs(False, result)
            self.assertEqual(['MPP_TIMEOUT'] * 2, [x.failure_msg.code_name() for x in log])
            raise Done()
        await self._run(scenario)

    async def test_h9_the_wait_for_held_parts_with_the_rest_unsent_is_told_while_it_lasts(self):
        """H9 (brief item 3; plan v2 D4): K2b's shape. Expected: while alice waits for the parts in flight with the rest
        unsent (R3), the page's reading is «Payment in progress... The rest of the amount cannot be sent yet; …»
        (recorded at the trigger of the wait); after the payment ended it is None."""
        amount = self._k2b_shape()

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            h = lnaddr.paymenthash
            notes = self._record_at_invoice_status(h, self._wait_note)
            result, _log = await self._pay_bounded(invoice)
            self.assertIn(self.T7, notes)
            self.assertIsNone(notes[-1])
            self.assertIsNone(self._wait_note(h))
            self.assertIs(False, result)
            raise Done()
        await self._run(scenario)

    async def test_h9b_the_wait_note_is_gone_once_the_wait_returns_and_the_payment_goes_on(self):
        """H9b (plan-recheck E11): K2g's shape — round 3 finds no path after alice's refusals while bob's five failures
        are held, so alice waits (R3) with the rest unsent; bob's answers come, the wait returns, round 4 follows.
        Expected: the wait note was read during round 3's wait, and when alice asks for round 4's split it is None."""
        self._setup()
        amount = 60_000_000
        self.assertEqual(5, self.chan_ab.htlc_slots_left(LOCAL))
        self._given_splits({0: [(self.chan_ab, [10_000_000] * 6)],
                            1: [(self.chan_ac, [10_000_000])],
                            2: [(self.chan_ac, [5_000_000, 5_000_000])],
                            3: [(self.chan_ab, [amount // 2, amount // 2])]})
        bob_answers = asyncio.Event()
        self._refuses_the_first('bob', 5, hold_until=bob_answers)
        self.before_part[6] = lambda: self.chan_ac.set_can_send_ctx_updates(False)
        self.at_split[2] = bob_answers.set
        self.before_part[7] = lambda: self.chan_ab.set_can_send_ctx_updates(False)
        at_round_4 = []
        hashes = []

        def round_4():
            self.alice.network.path_finder.reset_liquidity_hints()
            at_round_4.append(self._wait_note(hashes[0]))
        self.at_split[3] = round_4

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            hashes.append(lnaddr.paymenthash)
            notes = self._record_at_invoice_status(lnaddr.paymenthash, self._wait_note)
            result, _log = await self._pay_bounded(invoice)
            self.assertIn(self.T7, notes)
            self.assertEqual([None], at_round_4)
            self.assertEqual(5, len(self.split_calls))
            self.assertIs(False, result)
            raise Done()
        await self._run(scenario)

    def _bob_delays_the_first(self, seconds: float):
        """bob forwards the first htlc he is asked to forward to dave only after `seconds` (longer than dave's MPP
        timeout, MockLNWallet.MPP_EXPIRY of tests/lnhelpers.py): dave holds the other part alone meanwhile"""
        bob = self.graph.workers['bob']
        orig = bob._maybe_forward_htlc
        state = {'n': 0}

        async def fwd(*, incoming_chan, htlc, processed_onion):
            state['n'] += 1
            if state['n'] == 1:
                await asyncio.sleep(seconds)
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        bob._maybe_forward_htlc = fwd

    async def _reason_after_all(self, payment_hash):
        """the reason told once nothing of payment_hash is unresolved any more (bounded, as _no_htlc_of_alice_left)"""
        await self._no_htlc_of_alice_left(payment_hash)
        return await self._reason(payment_hash)

    async def test_h3_the_whole_amount_sent_and_the_receiver_timing_out_tells_it_returned_the_parts(self):
        """H3 (plan v2 D2 RELEASED): the whole amount goes in one round (p1 over alice-bob, p2 over alice-carol); bob
        forwards p1 only after dave's MPP timeout has failed p2. Expected: the reason told is «The recipient did not
        receive the whole amount in time …», not an empty one (the base: the session ended while p1 was still at bob,
        and the last part's failure told nothing). Also (plan v2 D4 / I4; review B §1): alice's wait for the parts is the
        ordinary one — everything was sent in the one round —, until dave gives p2 back: then part of the amount is unsent
        and alice waits for p1 (pay-persist D1, D6), so the page reads the line of a wait with the rest unsent, and no
        line any more at the end."""
        self._setup()
        p1, p2 = 20_000_000, 30_000_000
        self._given_splits({0: [(self.chan_ab, [p1]), (self.chan_ac, [p2])]})
        self._bob_delays_the_first(4)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p2, include_routing_hints=True)
            notes = self._record_at_invoice_status(lnaddr.paymenthash, self._wait_note)
            result, log = await self._pay_bounded(invoice)
            self.assertEqual(self.T3, await self._reason_after_all(lnaddr.paymenthash))
            self.assertIs(False, result)
            self.assertEqual('MPP_TIMEOUT', log[-1].failure_msg.code_name())
            # the ordinary wait: one round, both parts added in it
            self.assertEqual(1, len(self.split_calls))
            self.assertEqual([('ab', p1, ADDED), ('ac', p2, ADDED)], self.tried)
            self.assertNotEqual([], notes, 'precondition: the page was told to read its line during the payment')
            self.assertEqual({self.T7}, {n for n in notes if n is not None})
            self.assertIsNone(notes[-1])
            raise Done()
        await self._run(scenario)

    async def test_h5_a_refusal_whose_rest_was_sent_after_all_does_not_stay_the_cause(self):
        """H5 (plan v2 D2: the cause cleared when a round leaves nothing to send): round 1 — two parts over alice-bob
        that together are all it can send: the second is refused by alice (balance), the first goes; round 2 (given) —
        the refused amount over alice-carol, added: nothing is left to send. Bob forwards the first part only after
        dave's MPP timeout. Expected: the reason told is the receiver's timeout in words, not our own limit."""
        self._setup()
        can_send_ab = self.chan_ab.available_to_spend(LOCAL)
        p1 = can_send_ab // 2
        p2 = can_send_ab - p1
        self._given_splits({0: [(self.chan_ab, [p1, p2])], 1: [(self.chan_ac, [p2])]})
        self._bob_delays_the_first(4)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p2, include_routing_hints=True)
            result, _log = await self._pay_bounded(invoice)
            self.assertEqual(self.T3, await self._reason_after_all(lnaddr.paymenthash))
            self.assertEqual([('ab', p1, ADDED), ('ab', p2), ('ac', p2, ADDED)],
                             [self.tried[0], self.tried[1][:2], self.tried[2] if len(self.tried) > 2 else None])
            self.assertIs(False, result)
            raise Done()
        await self._run(scenario)

    async def test_h4_attempts_used_up_tell_a_temporary_failure_on_the_way(self):
        """H4 (plan v2 D2 ON_THE_WAY, attempts): K9's split without the freeze, the payment limited to one attempt:
        bob's failure of p1 uses it up while dave holds p2. Expected: once p2 resolves, the reason told is the temporary
        failure on the way in words, not an empty one (the base: the session ended while dave held p2, and p2's failure
        told nothing)."""
        self._setup()
        p1, p2 = 20_000_000, 30_000_000
        self._given_splits({0: [(self.chan_ab, [p1]), (self.chan_ac, [p2])]})
        self._bob_refuses_the_first(1)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p2, include_routing_hints=True)
            result, _log = await self._pay_bounded(invoice, attempts=1)
            self.assertEqual(self.T4, await self._reason_after_all(lnaddr.paymenthash))
            self.assertIs(False, result)
            raise Done()
        await self._run(scenario)

    async def test_h10_a_failure_whose_sender_is_unknown_tells_a_temporary_failure_on_the_way(self):
        """H10 (plan v2 E9, D2 ON_THE_WAY, the «no sender» branch): K9's split without the freeze; alice cannot decode
        bob's failure of p1 (decode_onion_error raises for it, as for a garbled onion error), so its sender is unknown
        and the payment ends there while dave holds p2. Expected: the reason told is the temporary failure on the way
        in words, not an empty one (the base: the session ended while dave held p2, and p2's failure told nothing)."""
        self._setup()
        p1, p2 = 20_000_000, 30_000_000
        self._given_splits({0: [(self.chan_ab, [p1]), (self.chan_ac, [p2])]})
        self._bob_refuses_the_first(1)
        orig = lnworker_module.decode_onion_error
        calls = {'n': 0}

        def garbled(*args, **kwargs):
            calls['n'] += 1
            if calls['n'] == 1:
                raise ValueError('garbled onion error (set by the cell)')
            return orig(*args, **kwargs)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p2, include_routing_hints=True)
            with mock.patch.object(lnworker_module, 'decode_onion_error', garbled):
                result, log = await self._pay_bounded(invoice)
                self.assertEqual(self.T4, await self._reason_after_all(lnaddr.paymenthash))
            # two of alice's htlcs failed, each decoded once: p1 (garbled by the cell), then p2 (dave's MPP timeout)
            self.assertEqual(2, calls['n'])
            self.assertEqual(['INVALID_ONION_PAYLOAD'], [x.failure_msg.code_name() for x in log])
            self.assertIs(False, result)
            raise Done()
        await self._run(scenario)

    async def test_h12_no_route_while_the_last_failure_is_back_but_not_collected_is_no_route_for_the_whole(self):
        """H12 (plan v2 D2, the PART/WHOLE note: a failure already back but not collected yet is not in flight; review B
        §2): round 1 (given) — p1 over alice-bob, p2 over alice-carol; after p2's route was found alice freezes
        alice-carol for sending (set by the cell; p2 is still added). Bob cannot forward p1 (temporary channel failure:
        alice's path finding then holds that bob cannot send p1 on to dave); carol holds p2 until alice asks for her
        second split, then cannot forward it either. Round 2 (given) — p1 in one part over alice-bob, the only channel
        alice can send on: its route search waits until carol's failure is back in alice's queue (produced and asserted
        below), then finds no path. No part was ever refused by alice. Expected: the payment ends at once, nothing of it
        unresolved — p2's failure is back, only not collected — so the reason told at return is the one for no route
        for the whole amount, 'No path found', not «No route was found for part of the amount.»; the invoice failed."""
        self._setup()
        p1, p2 = 20_000_000, 30_000_000
        self._given_splits({0: [(self.chan_ab, [p1]), (self.chan_ac, [p2])], 1: [(self.chan_ab, [p1])]})
        self.before_part[1] = lambda: self.chan_ac.set_frozen_for_sending(True)
        self._refuses_the_first('bob', 1)
        carol_answers = asyncio.Event()
        self._refuses_the_first('carol', 1, hold_until=carol_answers)
        self.at_split[1] = carol_answers.set
        self._round_waits_for_queued(2, 1)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p2, include_routing_hints=True)
            h = lnaddr.paymenthash
            result, log = await self._pay_bounded(invoice)
            in_flight_at_return = self.alice.has_unresolved_sent_htlcs(h)
            status_at_return = self.alice.get_invoice_status(invoice)
            told_at_return = self._told_at_return(h)
            codes = [x.failure_msg.code_name() for x in (log or []) if not x.success]
            self.assertEqual(1, self.queued, "precondition: carol's failure of p2 back in alice's queue during round 2")
            self.assertEqual(p1, self._bob_dave_cannot_send())  # why round 2 finds no path
            self.assertEqual({'bob': 1, 'carol': 1}, self.refused_by)
            self.assertEqual([('ab', p1, ADDED), ('ac', p2, ADDED)], self.tried)
            self.assertEqual(2, len(self.split_calls))
            self.assertIs(False, result)
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'], codes)  # bob's; carol's was never collected
            self.assertIs(False, in_flight_at_return)
            self.assertEqual(PR_FAILED, status_at_return)
            self.assertEqual(['No path found'], told_at_return)
            raise Done()
        await self._run(scenario)

    async def test_h6b_an_unexpected_error_while_a_part_is_held_keeps_its_own_text_not_the_restart_one(self):
        """H6b (plan v2 E4/E14): K9's split without the freeze; handling bob's failure of p1 raises an error that is not
        a payment failure (set by the cell), while dave holds p2. pay_invoice lets it through. Expected: once p2
        resolves, the reason told is pay_invoice's own «unknown», not the text for a restarted app nor an empty one."""
        self._setup()
        p1, p2 = 20_000_000, 30_000_000
        self._given_splits({0: [(self.chan_ab, [p1]), (self.chan_ac, [p2])]})
        self._bob_refuses_the_first(1)
        orig = self.alice._process_htlc_log

        async def broken(**kwargs):
            if not kwargs['htlc_log'].success:
                raise RuntimeError('broken (set by the cell)')
            return await orig(**kwargs)
        self.alice._process_htlc_log = broken

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=p1 + p2, include_routing_hints=True)
            with self.assertRaises(RuntimeError):
                await self.alice.pay_invoice(invoice)
            self.assertEqual('unknown', await self._reason_after_all(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_h6_a_last_part_failing_with_nothing_kept_tells_the_reason_is_unknown(self):
        """H6 (plan v2 D2, E3/E4): a payment in flight whose session did not run in this process (nothing kept, as after
        a restart) and nothing unresolved: its failure is told with the text for an unknown outcome, not an empty one"""
        self._setup()
        h = bytes(range(32))
        self.alice.save_payment_info(PaymentInfo(
            payment_hash=h, amount_msat=1000, direction=SENT, status=PR_UNPAID, min_final_cltv_delta=144,
            expiry_delay=LN_EXPIRY_NEVER, invoice_features=LnFeatures(0)))
        self.alice.set_invoice_status(h.hex(), PR_INFLIGHT)
        self.alice._set_sent_payment_failed(h)
        self.assertEqual(self.T5, await self._reason(h))

    async def test_h7_a_held_part_fulfilled_after_all_drops_the_kept_reason(self):
        """H7 (plan v2 D2 store): a reason kept for a payment, then a part of it fulfilled: nothing is kept any more"""
        self._setup()
        h = bytes(range(32))
        self.alice._payment_failure_reasons[h] = self.T2
        self.alice._set_sent_payment_succeeded(h)
        self.assertEqual({}, self.alice._payment_failure_reasons)
