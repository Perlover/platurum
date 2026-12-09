"""Platurum (BR-441, track pay-splits-441): the split of a Lightning payment proposes only configurations our channels can
carry — per channel, its parts with the route fees they carry and the commitment-fee cost of every extra HTLC fit what
the channel can add.

The model (the owner's failed payment, without any of its identifiers): alice has three channels, she opened them all
(she pays the commitment fee), with what they can send in the proportions of the owner's three channels; each peer
(bob, carol, edward) forwards to dave for a fee of 1 sat + 1000 ppm; dave's invoice supports MPP; the payment is about
97.6 % of what alice's channels can send. The real split and pay loop of LNWallet with peers in memory (the harness of
test_lnpeer.py); alice splits as the real wallet does (MPP_SPLIT_PART_FRACTION of LNWallet, not the test wallet's 1).

What a channel can carry is computed BY HAND here, never by the code under test: a part p over a peer costs alice
p + 1000 + p * 1000 // 1_000_000 msat (the peer's fee); every part after the first on one channel costs
2 * 172 * feerate msat more (the fee spike buffer at twice the feerate grows by one HTLC output of weight 172; alice is the
funder); the first part is already counted in available_to_spend."""
import asyncio
import copy
import random
from unittest import mock

from electrum import util, lnworker, mpp_split
from electrum.invoices import PR_PAID
from electrum.lnutil import LnFeatures, PaymentFailure, LOCAL, REMOTE, RECEIVED
from electrum.lnworker import LNWallet
from electrum.simple_config import SimpleConfig
from electrum.util import OldTaskGroup

from . import ElectrumTestCase, test_lnpeer
from .lnhelpers import low_fee_channel
from .test_lnchannel import force_state_transition
from .test_lnpeer_only_way_in import _refusal

FORWARDS = {SimpleConfig.EXPERIMENTAL_LN_FORWARD_PAYMENTS: True}
HOP_BASE_MSAT = 1_000
HOP_PPM = 1_000
HOP = dict(low_fee_channel, local_base_fee_msat=HOP_BASE_MSAT, local_fee_rate_millionths=HOP_PPM)
FEERATE = 6000  # sat/kw: create_test_channels' default (a premise each cell checks)
EXTRA_HTLC_MSAT = 2 * 172 * FEERATE  # the cost of every extra HTLC on one channel for its funder, by hand


def _alice_chan(local_sat: int) -> dict:
    return dict(low_fee_channel, local_balance_msat=local_sat * 1000, remote_balance_msat=1_000_000 * 1000)


# what alice's channels can send is the local balance minus 19 308 sat (by hand: the fee spike buffer of the commitment
# with 2 htlcs at 2 * 6000 sat/kw = (1124 + 2 * 172) * 12 = 17 616 sat, the two anchors 660 sat, one htlc output
# 172 * 6 = 1 032 sat): 288 154 / 235 818 / 34 690 sat, the owner's three channels
OWNER = {
    'alice': {'channels': {'bob': [_alice_chan(307_462)], 'carol': [_alice_chan(255_126)],
                           'edward': [_alice_chan(53_998)]}},
    'bob': {'channels': {'dave': [HOP.copy()]}, 'config': FORWARDS},
    'carol': {'channels': {'dave': [HOP.copy()]}, 'config': FORWARDS},
    'edward': {'channels': {'dave': [HOP.copy()]}, 'config': FORWARDS},
    'dave': {},
}
ONE_CHANNEL = {  # alice-bob only (what it can send: as in OWNER)
    'alice': {'channels': {'bob': [_alice_chan(307_462)]}},
    'bob': {'channels': {'dave': [HOP.copy()]}, 'config': FORWARDS},
    'dave': {},
}
DEAD_END = {  # alice-bob (bob reaches dave) and alice-carol (carol reaches no one)
    'alice': {'channels': {'bob': [_alice_chan(307_462)], 'carol': [_alice_chan(255_126)]}},
    'bob': {'channels': {'dave': [HOP.copy()]}, 'config': FORWARDS},
    'carol': {'config': FORWARDS},
    'dave': {},
}
CAN_SEND_SAT = {'bob': 288_154, 'carol': 235_818, 'edward': 34_690}  # by hand, above
PEERS = ('bob', 'carol', 'edward')
SEEDS = range(8)
# the splits the payment took per seed on the base 4bd6e3b26 (run-20261205-180528-2871018; paid only with seed 0)
BASE_SPLITS = {0: 2, 1: 2, 2: 3, 3: 2, 4: 2, 5: 2, 6: 2, 7: 2}
ADDED = 'added'


def hop_fee(part_msat: int) -> int:
    """what a peer takes for forwarding part_msat to dave, by hand"""
    return HOP_BASE_MSAT + part_msat * HOP_PPM // 1_000_000


def owner_amount_msat() -> int:
    """the payment: 545 111 / 558 661.8 of what the channels can send (the owner's ratio), floored to the sat"""
    total_msat = sum(CAN_SEND_SAT.values()) * 1000
    return total_msat * 545_111 // 558_662 // 1000 * 1000


class Done(Exception): pass


class TestPaySplits441(test_lnpeer.TestPeer):

    # -- the harness --

    def _setup(self, graph=OWNER, *, dave_mpp=True):
        self.graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(graph))
        self.alice = self.graph.workers['alice']
        self.dave = self.graph.workers['dave']
        if dave_mpp:
            self.dave.features |= LnFeatures.BASIC_MPP_OPT
        else:
            self.dave.features &= ~(LnFeatures.BASIC_MPP_OPT | LnFeatures.BASIC_MPP_REQ)
        self.alice.MPP_SPLIT_PART_FRACTION = LNWallet.MPP_SPLIT_PART_FRACTION  # split as the real wallet does
        self.chans = {p: self.graph.channels[('alice', p)][0] for p in PEERS if ('alice', p) in self.graph.channels}
        self.name_of = {c.short_channel_id: p for p, c in self.chans.items()}
        self.name_of_key = {(c.channel_id, c.node_id): p for p, c in self.chans.items()}
        for chan in self.chans.values():  # premises of the hand arithmetic
            self.assertTrue(chan.constraints.is_initiator)
            self.assertEqual(FEERATE, chan.get_latest_feerate(LOCAL))
            self.assertEqual(FEERATE, chan.get_latest_feerate(REMOTE))

    def _premise_can_send(self):
        self.assertEqual({p: CAN_SEND_SAT[p] * 1000 for p in self.chans},
                         {p: c.available_to_spend(LOCAL) for p, c in self.chans.items()})

    def _overfilled(self, parts_by_peer: dict, can_send: dict) -> list:
        """the channels whose parts (receiver amounts) with the peer's fee and the extra htlcs do not fit, by hand"""
        out = []
        for peer, parts in parts_by_peer.items():
            if not parts:
                continue
            need = sum(p + hop_fee(p) for p in parts) + (len(parts) - 1) * EXTRA_HTLC_MSAT
            if need > can_send[peer]:
                out.append((peer, need - can_send[peer]))
        return out

    def _record(self):
        """self.splits: per call of alice's suggest_payment_splits, what each channel could send then; self.tried: per
        configuration the routes generator went to (in order), (split call index, {peer: [parts]}); self.parts: every
        part alice tried to add (peer, receiver amount, ADDED or the refusal's text); self.split_raised: (split call
        index, repr of the failure) of every split that raised"""
        self.splits, self.tried, self.parts, self.split_raised = [], [], [], []
        orig_split = self.alice.suggest_payment_splits
        test = self

        def suggest_payment_splits(**kwargs):
            i = len(test.splits)
            test.splits.append({p: c.available_to_spend(LOCAL) for p, c in test.chans.items()})
            try:
                configs = orig_split(**kwargs)
            except PaymentFailure as e:
                test.split_raised.append((i, repr(e)))
                raise

            class Recorded(list):
                def __iter__(self_):
                    for sc in list.__iter__(self_):
                        test.tried.append((i, {test.name_of_key[k]: list(v) for k, v in sc.config.items() if v}))
                        yield sc
            return Recorded(configs)
        self.alice.suggest_payment_splits = suggest_payment_splits
        orig_pay_to_route = self.alice.pay_to_route

        async def pay_to_route(*, paysession, sent_htlc_info, **kwargs):
            name = self.name_of[sent_htlc_info.route[0].short_channel_id]
            try:
                await orig_pay_to_route(paysession=paysession, sent_htlc_info=sent_htlc_info, **kwargs)
            except PaymentFailure as e:
                self.parts.append((name, sent_htlc_info.amount_receiver_msat, str(e)))
                raise
            self.parts.append((name, sent_htlc_info.amount_receiver_msat, ADDED))
        self.alice.pay_to_route = pay_to_route

    @staticmethod
    def _key(config) -> tuple:
        """a configuration, comparable whatever the order of its channels and parts"""
        return tuple(sorted((k, tuple(sorted(v))) for k, v in config.items() if v))

    def _split_calls(self):
        """records, for every call of alice's suggest_payment_splits, what it returned (self.proposed) and the calls of
        mpp_split.suggest_splits made during it (self.mpp_calls: (has an extra part cost, configurations or None if it
        raised); self.mpp_excludes: the exclude_* arguments of every mpp_split call, in order); returns the patch of mpp_split's entry point in lnworker, to be used as a context manager"""
        self.proposed, self.mpp_calls, self.mpp_excludes = [], [], []
        orig_split = self.alice.suggest_payment_splits
        orig_mpp = lnworker.suggest_splits
        test = self

        def suggest_payment_splits(**kwargs):
            test.mpp_calls.append([])
            configs = orig_split(**kwargs)
            test.proposed.append(list(configs))
            return configs

        def spy(*args, **kwargs):
            has_cost = kwargs.get('extra_part_cost_msat') is not None
            test.mpp_excludes.append({k: v for k, v in kwargs.items() if k.startswith('exclude_')})
            try:
                out = orig_mpp(*args, **kwargs)
            except PaymentFailure:
                test.mpp_calls[-1].append((has_cost, None))
                raise
            test.mpp_calls[-1].append((has_cost, list(out)))
            return out
        self.alice.suggest_payment_splits = suggest_payment_splits
        return mock.patch.object(lnworker, 'suggest_splits', spy)

    def _own_balance_refusals(self) -> list:
        return [p for p in self.parts if p[2] != ADDED and p[2].startswith('Not enough balance')]

    def _overfilled_tried(self) -> list:
        return [(i, cfg, bad) for i, cfg in self.tried if (bad := self._overfilled(cfg, self.splits[i]))]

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

    async def _pay(self, amount_msat: int, seed: int, *, receiver='dave', channels=None):
        """pays receiver amount_msat with the random generator seeded (over `channels` only, if given); (result, paid)
        — result 'hung' after 60 s"""
        w = self.graph.workers[receiver]
        lnaddr, invoice = self.prepare_invoice(w, amount_msat=amount_msat, include_routing_hints=True)
        random.seed(seed)
        try:
            result, _log = await util.wait_for2(self.alice.pay_invoice(invoice, channels=channels), timeout=60)
        except asyncio.TimeoutError:
            result = 'hung'
        paid = w.get_payment_status(lnaddr.paymenthash, direction=RECEIVED) == PR_PAID
        return result, paid

    def _say(self, what: str):
        print(f'BR-441 {self._testMethodName}: {what}')

    # -- K1 (brief item 1): the configurations the split proposes all fit their channels --

    async def test_k1_every_proposed_configuration_fits_its_channels(self):
        """K1 (plan v3 D3″): in the owner-like model, for the payment asked by the real caller (create_routes_for_payment,
        with what it passes; 20 seeds), every split makes a reserved attempt (mpp_split called with an extra part cost),
        every configuration that attempt proposes fits its channels (by hand: parts + the peer's fee + the extra htlcs
        within what the channel can send), and those configurations lead the list the split returns. Printed: all the
        configurations proposed and those that cannot be carried, and the same for the reserved ones. (v1's and v2's K1
        counted every proposed configuration; v3 appends today's after the reserved ones, so the count moves to them.)
        Every reserved attempt returned configurations (review A I1 / B-1: counting the attempts alone stays green
        when the reserved split always raises — then nothing is reserved, no configuration is checked, none leads)."""
        self._setup()
        self._premise_can_send()
        amount = owner_amount_msat()
        can_send = {p: c.available_to_spend(LOCAL) for p, c in self.chans.items()}
        lnaddr, _invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
        with self._split_calls():
            for seed in range(20):
                random.seed(seed)
                await self.alice.create_routes_from_invoice(amount, lnaddr)
                self.alice._paysessions.clear()

        def dead(configs):
            return sum(bool(self._overfilled({self.name_of_key[k]: list(v) for k, v in sc.config.items() if v},
                                             can_send)) for sc in configs)
        proposed = [sc for lst in self.proposed for sc in lst]
        reserved = [out for calls in self.mpp_calls for has_cost, out in calls if has_cost and out]
        reserved_flat = [sc for out in reserved for sc in out]
        attempts = [len([c for c in calls if c[0]]) for calls in self.mpp_calls]
        self._say(f'amount={amount} msat; proposed={len(proposed)} cannot be carried={dead(proposed)}; '
                  f'reserved attempts per split={attempts}; reserved={len(reserved_flat)} '
                  f'cannot be carried={dead(reserved_flat)}')
        self.assertEqual([1] * len(self.mpp_calls), attempts)
        # per split, the reserved attempt returned configurations (None: it raised; []: none was left)
        self.assertEqual([True] * len(self.mpp_calls),
                         [bool(out) for calls in self.mpp_calls for has_cost, out in calls if has_cost])
        self.assertEqual(0, dead(reserved_flat))
        for lst, calls in zip(self.proposed, self.mpp_calls):
            res = next((out for has_cost, out in calls if has_cost), None) or []
            self.assertEqual([self._key(sc.config) for sc in res], [self._key(sc.config) for sc in lst[:len(res)]])

    async def test_k1b_the_routes_generator_yields_only_what_fits(self):
        """K1b: the parts the routes generator (create_routes_for_payment) yields for the payment, 20 seeds, with the
        peers running (so that alice knows their fees): per channel the htlc amounts (by hand: the receiver amount + the
        peer's fee; every route is alice-peer-dave, and its second edge carries the peer's fee — premises) and the extra
        htlcs must fit what the channel can send, else our own add check refuses a part. Expected: no seed yields such
        a set. The count is printed."""
        self._setup()
        self._premise_can_send()
        amount = owner_amount_msat()
        can_send = {p: c.available_to_spend(LOCAL) for p, c in self.chans.items()}

        async def scenario():
            lnaddr, _invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            bad_seeds = []
            for seed in range(20):
                random.seed(seed)
                routes = await self.alice.create_routes_from_invoice(amount, lnaddr)
                self.alice._paysessions.clear()
                parts = {}
                for shi, _cltv, _onion in routes:
                    self.assertEqual(2, len(shi.route))  # premises of the hand fee: alice-peer-dave, the peer's fee
                    self.assertEqual((HOP_BASE_MSAT, HOP_PPM),
                                     (shi.route[1].fee_base_msat, shi.route[1].fee_proportional_millionths))
                    parts.setdefault(self.name_of[shi.route[0].short_channel_id], []).append(shi.amount_receiver_msat)
                self.assertEqual(amount, sum(sum(v) for v in parts.values()))
                if bad := self._overfilled(parts, can_send):
                    bad_seeds.append((seed, bad))
            self._say(f'seeds whose yielded parts cannot all be added: {len(bad_seeds)} of 20: {bad_seeds}')
            self.assertEqual([], bad_seeds)
            raise Done()
        await self._run(scenario)

    # -- K2 (brief items 1, 2): the payment completes with no refusal of our own, no dead configuration tried --

    async def _k2(self, seed: int):
        self._setup()
        self._premise_can_send()
        self._record()
        amount = owner_amount_msat()

        async def scenario():
            result, paid = await self._pay(amount, seed)
            refusals = self._own_balance_refusals()
            dead = self._overfilled_tried()
            self._say(f'seed={seed} amount={amount}: result={result} paid={paid} splits={len(self.splits)} '
                      f'(base {BASE_SPLITS[seed]}) '
                      f'configurations tried={len(self.tried)} of them cannot be carried={len(dead)} '
                      f'own balance refusals={len(refusals)} parts={len(self.parts)}')
            self.assertEqual([], refusals)
            self.assertEqual([], dead)
            self.assertIs(True, result)
            self.assertTrue(paid)
            self.assertLessEqual(len(self.splits), BASE_SPLITS[seed])
            raise Done()
        await self._run(scenario)

    # -- K3 (brief item 3): what pays today still pays --

    async def test_k3a_can_send_still_gets_a_configuration_and_pays(self):
        """K3a: the amount alice's «Can send» shows (num_sats_can_send, floored to the sat) still gets a configuration
        and pays, with no refusal of our own"""
        self._setup()
        self._premise_can_send()
        self._record()
        amount = int(self.alice.num_sats_can_send()) * 1000

        async def scenario():
            result, paid = await self._pay(amount, 0)
            self._say(f'amount={amount} result={result} paid={paid} splits={len(self.splits)} '
                      f'tried={len(self.tried)} own refusals={len(self._own_balance_refusals())}')
            self.assertEqual((True, True), (result, paid))
            self.assertEqual([], self._own_balance_refusals())
            raise Done()
        await self._run(scenario)

    async def test_k3b_one_part_payment_without_mpp(self):
        """K3b: an invoice without MPP for 200 000 sat (fits alice-bob or alice-carol with the fee) pays in one part"""
        self._setup(dave_mpp=False)
        self._record()

        async def scenario():
            result, paid = await self._pay(200_000_000, 0)
            added = [p for p in self.parts if p[2] == ADDED]
            self._say(f'result={result} paid={paid} parts={self.parts}')
            self.assertEqual((True, True), (result, paid))
            self.assertEqual(1, len(added))
            self.assertEqual(200_000_000, added[0][1])
            raise Done()
        await self._run(scenario)

    async def test_k3c_direct_channel_payment_of_all_the_channel_can_send(self):
        """K3c: alice pays bob, her direct peer, all that alice-bob can send (no route fee on a direct channel): one
        part, paid, as today"""
        self._setup()
        self._premise_can_send()
        self._record()
        bob = self.graph.workers['bob']
        bob.features |= LnFeatures.BASIC_MPP_OPT

        async def scenario():
            result, paid = await self._pay(CAN_SEND_SAT['bob'] * 1000, 0, receiver='bob')
            self._say(f'result={result} paid={paid} parts={self.parts}')
            self.assertEqual((True, True), (result, paid))
            self.assertEqual([('bob', CAN_SEND_SAT['bob'] * 1000, ADDED)], self.parts)
            raise Done()
        await self._run(scenario)

    async def test_k3d_a_small_payment(self):
        """K3d: a small payment, 50 000 sat, pays in one part"""
        self._setup()
        self._record()

        async def scenario():
            result, paid = await self._pay(50_000_000, 0)
            added = [p for p in self.parts if p[2] == ADDED]
            self._say(f'result={result} paid={paid} parts={self.parts}')
            self.assertEqual((True, True), (result, paid))
            self.assertEqual([50_000_000], [a for _n, a, _o in added])
            raise Done()
        await self._run(scenario)

    async def test_k3e_above_can_send_the_first_split_still_answers(self):
        """K3e: 1 000 sat above «Can send» (below what the channels can send): the first split of the payment still
        returns configurations, as on the base — when none fits with the fee reserve, it splits as before (plan D3). The
        re-splits after a refusal and the payment's outcome are printed, not asserted: above «Can send» nothing is
        promised (on 4bd6e3b26 the re-split of a refused part raised 'Cannot distribute payment over channels.')."""
        self._setup()
        self._premise_can_send()
        self._record()
        amount = int(self.alice.num_sats_can_send()) * 1000 + 1_000_000

        async def scenario():
            result, paid = await self._pay(amount, 0)
            self._say(f'amount={amount} result={result} paid={paid} splits={len(self.splits)} '
                      f'tried={len(self.tried)} own refusals={len(self._own_balance_refusals())} '
                      f'raised={self.split_raised}')
            self.assertGreaterEqual(len(self.splits), 1)
            self.assertEqual([], [r for r in self.split_raised if r[0] == 0])
            self.assertGreaterEqual(len([t for t in self.tried if t[0] == 0]), 1)
            raise Done()
        await self._run(scenario)

    async def test_k3f_over_the_channels_the_caller_names(self):
        """K3f: a payment restricted to alice-bob and alice-carol (pay_invoice's `channels`, as a swap passes them):
        400 000 sat pays over those two only, with no refusal of our own"""
        self._setup()
        self._premise_can_send()
        self._record()

        async def scenario():
            result, paid = await self._pay(400_000_000, 0, channels=[self.chans['bob'], self.chans['carol']])
            self._say(f'result={result} paid={paid} parts={self.parts}')
            self.assertEqual((True, True), (result, paid))
            self.assertEqual([], self._own_balance_refusals())
            self.assertEqual(set(), {n for n, _a, o in self.parts if o == ADDED} - {'bob', 'carol'})
            raise Done()
        await self._run(scenario)

    async def test_k3g_one_channel_at_can_send(self):
        """K3g (plan v2 E2, check F1 shape 1): ONE channel, alice-bob, the real split fraction (one part excluded), an
        MPP invoice, dave not alice's peer, the amount «Can send» shows: paid, as on the base (two parts on alice-bob
        fit with bob's fees and one extra htlc; on 4bd6e3b26 it went in one part: today's split drops the exclusion when
        a two-part attempt has a part under MIN_PART_SIZE_MSAT). Under plan v1 the split with the reserve kept only the
        one-part configuration, which is excluded: no configuration."""
        self._setup(ONE_CHANNEL)
        self._premise_can_send()
        self._record()
        amount = int(self.alice.num_sats_can_send()) * 1000

        async def scenario():
            result, paid = await self._pay(amount, 0)
            self._say(f'amount={amount} result={result} paid={paid} splits={len(self.splits)} tried={len(self.tried)} '
                      f'own refusals={len(self._own_balance_refusals())} raised={self.split_raised} parts={self.parts}')
            self.assertEqual((True, True), (result, paid))
            raise Done()
        await self._run(scenario)

    async def test_k3h_without_mpp_one_part_near_the_largest_channel(self):
        """K3h (plan v2 E2, check F1 shape 2): an invoice without MPP for 287 000 000 msat (alice-bob can send
        288 154 000; with bob's fee 287 288 000 fits): one part over alice-bob, paid, as on the base"""
        self._setup(dave_mpp=False)
        self._premise_can_send()
        self._record()

        async def scenario():
            result, paid = await self._pay(287_000_000, 0)
            self._say(f'result={result} paid={paid} parts={self.parts} raised={self.split_raised}')
            self.assertEqual((True, True), (result, paid))
            self.assertEqual([('bob', 287_000_000, ADDED)], self.parts)
            raise Done()
        await self._run(scenario)

    async def test_k2r_a_re_split_round_fits_too(self):
        """K2r (plan v2 E4, row 5): the owner-like payment (seed 0) where carol cannot forward the first htlc she is
        asked to (temporary channel failure, made by the cell) — carol must carry a part, since bob and edward together
        cannot send the amount — so alice splits again while her other parts are in flight. Expected: at least two
        splits; every configuration tried in every round fits its channels (by hand, against what they could send at
        that split); no refusal of our own; paid."""
        self._setup()
        self._premise_can_send()
        self._record()
        self.assertLess(CAN_SEND_SAT['bob'] + CAN_SEND_SAT['edward'], owner_amount_msat() // 1000)
        self._refuses_the_first('carol', 1)

        async def scenario():
            result, paid = await self._pay(owner_amount_msat(), 0)
            dead = self._overfilled_tried()
            self._say(f'result={result} paid={paid} splits={len(self.splits)} tried={len(self.tried)} '
                      f'cannot be carried={len(dead)} own refusals={len(self._own_balance_refusals())} '
                      f'carol refused={self.refused_by["carol"]} raised={self.split_raised}')
            self.assertEqual(1, self.refused_by['carol'])
            self.assertGreaterEqual(len(self.splits), 2)
            self.assertEqual([], dead)
            self.assertEqual([], self._own_balance_refusals())
            self.assertEqual((True, True), (result, paid))
            raise Done()
        await self._run(scenario)

    def _refuses_the_first(self, name: str, n: int):
        """node `name` answers temporary_channel_failure (without a channel update) for the first n htlcs it is asked
        to forward to dave; self.refused_by[name] counts them (BR-440's harness)"""
        node = self.graph.workers[name]
        orig = node._maybe_forward_htlc
        self.refused_by = getattr(self, 'refused_by', {})
        self.refused_by[name] = 0

        async def fwd(*, incoming_chan, htlc, processed_onion):
            if self.refused_by[name] < n:
                self.refused_by[name] += 1
                scid = processed_onion.next_chan_scid
                raise _refusal(node, node.get_channel_by_short_id(scid), scid, 'TCF0',
                               amount_msat=processed_onion.amt_to_forward)
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        node._maybe_forward_htlc = fwd

    async def test_k3i_a_dead_end_channel_does_not_hide_today_s_configuration(self):
        """K3i (plan v3 E2; check v2 G1): alice-bob (bob reaches dave) and alice-carol (carol does not reach dave), an MPP
        invoice, the real split fraction (one part excluded), 285 000 000 msat. Two parts over alice-bob fit what it can
        send with bob's fees and one extra htlc (by hand: 285 000 000 + 287 000 + 2 064 000 = 287 351 000 <= 288 154 000)
        but not alice-bob's funds net of the reserve (285 000 000 + 2 064 000 > 285 300 991): every reserved configuration
        has a part over carol, which finds no path. Expected: paid over alice-bob, as on the base."""
        self._setup(DEAD_END)
        self._premise_can_send()
        self._record()

        async def scenario():
            result, paid = await self._pay(285_000_000, 0)
            added = [p for p in self.parts if p[2] == ADDED]
            self._say(f'result={result} paid={paid} splits={len(self.splits)} tried={len(self.tried)} parts={self.parts}')
            self.assertEqual((True, True), (result, paid))
            self.assertEqual({'bob'}, {n for n, _a, _o in added})
            raise Done()
        await self._run(scenario)

    async def test_k8_the_reserved_configurations_then_today_s_not_among_them(self):
        """K8 (plan v3 D3″): for the owner-like payment one split returns the reserved configurations (in their order),
        then those of today's call (in theirs) that are not already among them; both calls get the same exclusions,
        the one part excluded (by hand: the whole amount is above MPP_SPLIT_PART_FRACTION of itself, dave is not a peer).
        The lengths are printed: what path finding may run over when nothing routes at all."""
        self._setup()
        self._premise_can_send()
        amount = owner_amount_msat()
        random.seed(0)
        with self._split_calls():
            self.alice.suggest_payment_splits(
                amount_msat=amount, final_total_msat=amount, my_active_channels=list(self.chans.values()),
                invoice_features=self.dave.features, r_tags=[], receiver_pubkey=self.dave.node_keypair.pubkey,
                fee_budget_msat=5_451_110)
        calls = self.mpp_calls[0]
        self.assertEqual([True, False], [has_cost for has_cost, _out in calls])
        reserved, today = calls[0][1], calls[1][1]
        keys = {self._key(sc.config) for sc in reserved}
        expected = [self._key(sc.config) for sc in reserved] + \
                   [self._key(sc.config) for sc in today if self._key(sc.config) not in keys]
        self._say(f'reserved={len(reserved)} today={len(today)} today not among the reserved='
                  f'{len(expected) - len(reserved)} returned={len(self.proposed[0])}')
        self.assertEqual(expected, [self._key(sc.config) for sc in self.proposed[0]])
        # plan-check v3 E2's break: the reserved call keeps the caller's exclusions — the one part excluded here
        self.assertEqual(2, len(self.mpp_excludes))
        self.assertEqual(self.mpp_excludes[1], self.mpp_excludes[0])
        self.assertIs(True, self.mpp_excludes[0]['exclude_single_part_payments'])

    async def test_k8b_a_configuration_both_calls_propose_is_returned_once(self):
        """K8b (plan v3 D3″, today's configurations «not already among» the reserved ones; review A P1: K8's two calls
        share no configuration, so dropping the de-duplication turned no cell red). The owner-like model, an own MPP
        payment of 4 000 000 msat to dave, the default fee budget. By hand, from outside the code:
        - the budget: 4 000 000 * 10 000 // 1 000 000 = 40 000 msat (above the 10 000 msat cutoff);
        - the one part is not excluded: 4 000 000 <= MPP_SPLIT_PART_MINAMT_MSAT = 5 000 000;
        - every split into 2-4 parts has a part under MIN_PART_SIZE_MSAT = 10 000 000 (its parts sum to 4 000 000)
          and is dropped, so a configuration is the one part of 4 000 000 on one channel, no extra part on any;
        - that part fits every channel in both calls: today's funds 288 154 000 / 235 818 000 / 34 690 000; the reserved
          ones can_send - can_send * 40 000 // 4 040 000 = 285 300 991 / 233 483 169 / 34 346 535 msat.
        So each call proposes exactly the three one-part configurations, {bob: [4 000 000]}, {carol: [4 000 000]},
        {edward: [4 000 000]} (asserted: 20 rounds of shuffled channels reach all three), and the split returns each of
        them exactly once — three configurations, not six."""
        self._setup()
        self._premise_can_send()
        amount = 4_000_000
        budget = lnworker.PaymentFeeBudget.from_invoice_amount(invoice_amount_msat=amount, config=self.alice.config)
        self.assertEqual(40_000, budget.fee_msat)  # premise, by hand above
        one_part = [(('bob', (4_000_000,)),), (('carol', (4_000_000,)),), (('edward', (4_000_000,)),)]

        def named(sc) -> tuple:
            return tuple(sorted((self.name_of_key[k], tuple(sorted(v))) for k, v in sc.config.items() if v))
        random.seed(0)
        with self._split_calls():
            self.alice.suggest_payment_splits(
                amount_msat=amount, final_total_msat=amount, my_active_channels=list(self.chans.values()),
                invoice_features=self.dave.features, r_tags=[], receiver_pubkey=self.dave.node_keypair.pubkey,
                fee_budget_msat=budget.fee_msat)
        calls = self.mpp_calls[0]
        self.assertEqual([True, False], [has_cost for has_cost, _out in calls])
        self.assertEqual([one_part, one_part], [sorted(named(sc) for sc in out) for _has_cost, out in calls])
        returned = [named(sc) for sc in self.proposed[0]]
        self._say(f'reserved={len(calls[0][1])} today={len(calls[1][1])} returned={len(returned)}: {returned}')
        self.assertEqual(one_part, sorted(returned))

    # -- K5 (brief item 5): forwarding keeps what the split is given --

    async def test_k5_forwarding_hands_the_split_what_the_channels_can_send(self):
        """K5: when alice forwards (create_routes_for_payment with we_are_forwarding), the split is handed what each
        channel can send as it is, and no extra part cost, as today"""
        self._setup()
        self._premise_can_send()
        seen = []
        orig = lnworker.suggest_splits

        def spy(amount_msat, channels_with_funds, **kwargs):
            seen.append({self.name_of_key[k]: v[0] for k, v in channels_with_funds.items()})
            costs.append(kwargs.get('extra_part_cost_msat'))
            return orig(amount_msat, channels_with_funds, **kwargs)
        costs = []
        amount = owner_amount_msat()
        lnaddr, _invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
        paysession = lnworker.PaySession(
            payment_hash=lnaddr.paymenthash, payment_secret=lnaddr.payment_secret, initial_trampoline_fee_level=0,
            invoice_features=lnaddr.get_features(), r_tags=lnaddr.get_routing_info(),
            min_final_cltv_delta=lnaddr.get_min_final_cltv_delta(), amount_to_pay=amount,
            invoice_pubkey=lnaddr.pubkey.serialize(), uses_trampoline=False)
        with mock.patch.object(lnworker, 'suggest_splits', spy):
            gen = self.alice.create_routes_for_payment(
                paysession=paysession, amount_msat=amount, budget=lnworker.PaymentFeeBudget.from_invoice_amount(
                    invoice_amount_msat=amount, config=self.alice.config), we_are_forwarding=True)
            try:
                await gen.__anext__()
            except (StopAsyncIteration, PaymentFailure):
                pass
            await gen.aclose()
        self.assertEqual([{p: s * 1000 for p, s in CAN_SEND_SAT.items()}], seen)
        self.assertEqual([None], costs)  # plan v2 E5: no extra part cost either

    async def test_k5b_an_own_payment_without_mpp_is_split_as_today(self):
        """K5b (plan v2 D4': the reserve only for an MPP invoice; added after the code: mutation M9 — the rule also
        without MPP — turned no cell red): alice's own payment of 200 000 sat to an invoice without MPP — the split is
        called once, handed what each channel can send as it is, with no extra part cost, as today"""
        self._setup(dave_mpp=False)
        self._premise_can_send()
        seen, costs = [], []
        orig = lnworker.suggest_splits

        def spy(amount_msat, channels_with_funds, **kwargs):
            seen.append({self.name_of_key[k]: v[0] for k, v in channels_with_funds.items()})
            costs.append(kwargs.get('extra_part_cost_msat'))
            return orig(amount_msat, channels_with_funds, **kwargs)
        amount = 200_000_000
        lnaddr, _invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
        self.assertFalse(lnaddr.get_features().supports(LnFeatures.BASIC_MPP_OPT))  # premise
        paysession = lnworker.PaySession(
            payment_hash=lnaddr.paymenthash, payment_secret=lnaddr.payment_secret, initial_trampoline_fee_level=0,
            invoice_features=lnaddr.get_features(), r_tags=lnaddr.get_routing_info(),
            min_final_cltv_delta=lnaddr.get_min_final_cltv_delta(), amount_to_pay=amount,
            invoice_pubkey=lnaddr.pubkey.serialize(), uses_trampoline=False)
        with mock.patch.object(lnworker, 'suggest_splits', spy):
            gen = self.alice.create_routes_for_payment(
                paysession=paysession, amount_msat=amount, budget=lnworker.PaymentFeeBudget.from_invoice_amount(
                    invoice_amount_msat=amount, config=self.alice.config), we_are_forwarding=False)
            try:
                await gen.__anext__()
            except (StopAsyncIteration, PaymentFailure):
                pass
            await gen.aclose()
        self.assertEqual([{p: s * 1000 for p, s in CAN_SEND_SAT.items()}], seen)
        self.assertEqual([None], costs)


    # -- K6 (plan D1, D2): what the split is handed for an own payment --

    def _handed(self, amount: int, receiver_pubkey: bytes, *, final_total: int = None, fee_budget: int = None) -> list:
        """what alice's split hands mpp_split.suggest_splits (funds per peer, the extra part cost per peer) for an own
        payment of `amount` (of `final_total`, default: the same) with `fee_budget` (default: the default budget)"""
        seen = []
        orig = lnworker.suggest_splits

        def spy(amount_msat, channels_with_funds, **kwargs):
            costs = kwargs.get('extra_part_cost_msat') or {}
            seen.append(({self.name_of_key[k]: v[0] for k, v in channels_with_funds.items()},
                         {self.name_of_key[k]: c for k, c in costs.items()}))
            return orig(amount_msat, channels_with_funds, **kwargs)
        if fee_budget is None:
            fee_budget = lnworker.PaymentFeeBudget.from_invoice_amount(
                invoice_amount_msat=amount, config=self.alice.config).fee_msat
        with mock.patch.object(lnworker, 'suggest_splits', spy):
            self.alice.suggest_payment_splits(
                amount_msat=amount, final_total_msat=final_total or amount, my_active_channels=list(self.chans.values()),
                invoice_features=self.dave.features, r_tags=[], receiver_pubkey=receiver_pubkey,
                fee_budget_msat=fee_budget)
        return seen

    async def test_k6_the_split_gets_the_funds_net_of_the_fee_reserve_and_the_extra_htlc_cost(self):
        """K6: for the owner-like payment (545 111 000 msat, fee budget 5 451 110 msat = 1 %) each channel is handed
        what it can send minus its share of the fee budget, can_send * 5 451 110 // 550 562 110 (by hand: bob 2 853 009,
        carol 2 334 831, edward 343 465 msat), and the cost of every extra part 2 * 172 * 6000 = 2 064 000 msat (alice is
        the funder of all three); then today's call: what each channel can send, no cost (plan v3 D3″)"""
        self._setup()
        self._premise_can_send()
        self.assertEqual(545_111_000, owner_amount_msat())
        seen = self._handed(owner_amount_msat(), self.dave.node_keypair.pubkey)
        self.assertEqual([({'bob': 285_300_991, 'carol': 233_483_169, 'edward': 34_346_535},
                           {'bob': 2_064_000, 'carol': 2_064_000, 'edward': 2_064_000}),
                          ({p: s * 1000 for p, s in CAN_SEND_SAT.items()}, {})], seen)  # plan v3: then today's

    async def test_k6b_a_direct_channel_keeps_all_it_can_send(self):
        """K6b: paying bob, alice's direct peer, 100 000 sat (budget 1 000 sat): alice-bob is handed all it can send (no
        route fee on it) but keeps the cost of every extra part, 2 064 000 msat; the other channels their share,
        can_send * 1 000 000 // 101 000 000 off (by hand: carol 2 334 831, edward 343 465 msat)"""
        self._setup()
        self._premise_can_send()
        seen = self._handed(100_000_000, self.chans['bob'].node_id)
        self.assertEqual({'bob': 288_154_000, 'carol': 233_483_169, 'edward': 34_346_535}, seen[0][0])
        self.assertEqual(2_064_000, seen[0][1]['bob'])  # plan v3 E3: the direct channel keeps the extra part cost

    async def test_k6c_no_extra_htlc_cost_when_the_peer_opened_the_channel(self):
        """K6c: a channel bob opened to alice (bob pays its commitment fee): its extra parts cost alice nothing"""
        graph = copy.deepcopy(OWNER)
        del graph['alice']['channels']['bob']
        graph['bob']['channels']['alice'] = [dict(low_fee_channel, local_balance_msat=1_000_000 * 1000,
                                                  remote_balance_msat=307_462 * 1000)]
        self.graph = self.prepare_chans_and_peers_in_graph(graph)
        self.alice = self.graph.workers['alice']
        self.dave = self.graph.workers['dave']
        self.chans = {p: self.graph.channels[('alice', p)][0] for p in PEERS}
        self.name_of_key = {(c.channel_id, c.node_id): p for p, c in self.chans.items()}
        self.assertFalse(self.chans['bob'].constraints.is_initiator)
        seen = self._handed(100_000_000, self.dave.node_keypair.pubkey)
        self.assertEqual({'bob': 0, 'carol': 2_064_000, 'edward': 2_064_000}, seen[0][1])


    async def test_k6d_a_re_split_round_reserves_by_the_round_amount(self):
        """K6d (plan v2 E4; BR-440 rounds): a round that splits 150 000 000 msat of the 545 111 000 msat payment with its
        share of the budget, 5 451 110 * 150 000 000 // 545 111 000 = 1 500 000 msat (the cell's round budget; since
        track pay-ceiling D3, pay_to_node hands a round the payment's budget less the fees in flight instead): each
        channel is handed can_send - can_send * 1 500 000 // 151 500 000 (by hand: bob 285 300 991, carol 233 483 169,
        edward 34 346 535 msat — the same ratio as the first round). Taking the payment's total instead of the round's
        amount would hand bob 288 154 000 - 790 746."""
        self._setup()
        self._premise_can_send()
        seen = self._handed(150_000_000, self.dave.node_keypair.pubkey, final_total=545_111_000, fee_budget=1_500_000)
        self.assertEqual({'bob': 285_300_991, 'carol': 233_483_169, 'edward': 34_346_535}, seen[0][0])

    async def test_k6e_a_custom_fee_budget(self):
        """K6e (plan v2 E7): with a fee budget the caller set (pay_invoice's `budget`, e.g. the command line's max fee),
        50 000 000 msat for the 545 111 000 msat payment: the reserve is can_send * 50 000 000 // 595 111 000 (by hand:
        bob 263 943 895, carol 216 005 058, edward 31 775 418 msat handed)"""
        self._setup()
        self._premise_can_send()
        seen = self._handed(545_111_000, self.dave.node_keypair.pubkey, fee_budget=50_000_000)
        self.assertEqual({'bob': 263_943_895, 'carol': 216_005_058, 'edward': 31_775_418}, seen[0][0])

    async def test_k6f_the_extra_part_cost_takes_the_higher_next_feerate(self):
        """K6f (plan D2: the extra part cost at the higher of the two next feerates; review A P2: every other cell has
        both at 6000 sat/kw). alice's fee update on alice-bob in flight, the real channel state (lnchannel's update_fee
        and the commitment exchange of test_lnchannel): (1) alice proposed 7500 sat/kw, not yet signed: bob's next
        commitment has 7500, hers 6000; (2) that update signed and revoked on both sides, then alice proposes 6000 back:
        hers next 7500, bob's 6000. In both the cost of every extra part handed for alice-bob is, by hand,
        2 * 172 * 7500 = 2 580 000 msat; carol and edward keep 2 * 172 * 6000 = 2 064 000. (The lower feerate would
        undercount every extra part on alice-bob by 2 * 172 * 1500 = 516 000 msat: available_to_spend takes the lower of
        the two commitments.) A 100 000 000 msat payment to dave."""
        self._setup()
        ab, ba = self.chans['bob'], self.graph.channels[('bob', 'alice')][0]
        expected = {'bob': 2_580_000, 'carol': 2_064_000, 'edward': 2_064_000}
        costs = []
        ab.update_fee(7500, True)
        self.assertEqual((6000, 7500), (ab.get_next_feerate(LOCAL), ab.get_next_feerate(REMOTE)))  # premise (1)
        costs.append(self._handed(100_000_000, self.dave.node_keypair.pubkey)[0][1])
        ba.update_fee(7500, False)
        force_state_transition(ab, ba)
        ab.update_fee(6000, True)
        self.assertEqual((7500, 6000), (ab.get_next_feerate(LOCAL), ab.get_next_feerate(REMOTE)))  # premise (2)
        costs.append(self._handed(100_000_000, self.dave.node_keypair.pubkey)[0][1])
        self._say(f'extra part cost handed: {costs}')
        self.assertEqual([expected, expected], costs)


def _k2_cell(seed: int):
    async def cell(self):
        """K2 (brief items 1, 2): the owner-like payment with the random generator seeded: paid, no part refused by
        our own balance check, no configuration tried that a channel cannot carry (by hand); the numbers printed"""
        await self._k2(seed)
    cell.__name__ = f'test_k2_the_owner_payment_completes_seed_{seed}'
    return cell


for _seed in SEEDS:
    setattr(TestPaySplits441, f'test_k2_the_owner_payment_completes_seed_{_seed}', _k2_cell(_seed))
del _seed



class TestSuggestSplitsExtraPartCost(ElectrumTestCase):
    """K7 (plan D2): mpp_split.suggest_splits with a cost per extra part on a channel"""

    async def test_k7_no_configuration_overfills_a_channel_with_its_extra_parts(self):
        """K7: two channels of 100 000 000 msat (3 slots) and 50 000 000 msat (2 slots), every part after the first on
        a channel costs 5 000 000 msat; 140 000 000 msat over 20 seeds. Expected: every configuration has the amount,
        positive parts, and per channel the parts plus 5 000 000 per extra part within the funds (by hand)"""
        funds = {(b'a', b'a'): (100_000_000, 3), (b'b', b'b'): (50_000_000, 2)}
        cost = {(b'a', b'a'): 5_000_000, (b'b', b'b'): 5_000_000}
        total = 0
        for seed in range(20):
            random.seed(seed)
            for sc in mpp_split.suggest_splits(140_000_000, funds, extra_part_cost_msat=cost):
                total += 1
                self.assertEqual(140_000_000, sc.config.total_config_amount())
                for key, parts in sc.config.items():
                    self.assertTrue(all(p > 0 for p in parts), parts)
                    self.assertLessEqual(sum(parts) + 5_000_000 * max(len(parts) - 1, 0), funds[key][0], parts)
        print(f'BR-441 K7: configurations checked={total}')
        self.assertGreater(total, 0)
