"""Platurum (BR-700, track big-rest, plan v1 + edits E1-E8 of its check): a payment of nearly everything we can send does not stand
still on one large part.

Its largest part fits one channel of ours only. When that partner refuses it over one of his channels after another (temporary channel
failure), it is split: from the fifth refusal on, in every other round, the split configurations without the refused piece are tried
first; after six refused halves, none passed on, no longer; nor while the other nodes together had no liquidity more often than
that partner (PaySession.refused_pieces_last). Configurations are only put in another order.

Amounts in msat; the expected values are worked out by hand in the docstrings. A piece of 40 000 000 is refused by refusals of up to
40 000 000 / 0.75 = 53 333 333; its halves are those of 12 000 000 to 26 800 000. A channel to dave costs 1000 msat + 1 ppm."""
import contextlib
import copy
import logging
import random
from unittest import mock

from electrum import lnworker
from electrum.crypto import sha256
from electrum.lnonion import OnionFailureCode, OnionRoutingFailure
from electrum.lnutil import HtlcLog, LnFeatures, LOCAL, NoPathFound, PaymentFailure, PaymentFeeBudget
from electrum.lnworker import PaySession
from electrum.mpp_split import SplitConfig, SplitConfigRating, suggest_splits
from electrum_ecc import ECPrivkey

from . import test_lnpeer
from . import test_pay_ceiling as ceiling  # (the modules, not their classes: pytest would collect those here again)
from . import test_pay_price_climb as climb
from .lnhelpers import low_fee_channel
from .test_pay_own_refusal import FORWARDS, Done

WHOLE, HALF, QUARTER = 40_000_000, 20_000_000, 10_000_000
BOB, CAROL = (ECPrivkey(sha256(name)).get_public_key_bytes() for name in ('bob', 'carol'))
CHAN_B, CHAN_C, CHAN_B2 = b'B' * 32, b'C' * 32, b'b' * 32


def _session(**kwargs) -> PaySession:
    return PaySession(**{**dict(
        payment_hash=b'\x01' * 32, payment_secret=b'\x02' * 32, initial_trampoline_fee_level=0, invoice_features=0, r_tags=[],
        min_final_cltv_delta=144, amount_to_pay=100_000_000, invoice_pubkey=b'\x03' * 33, uses_trampoline=False), **kwargs})


def _split(*amounts, chan=CHAN_B, partner=BOB, rest=()) -> SplitConfigRating:
    """`amounts` over one channel; rest: [(channel, partner, amounts)] of others"""
    config = SplitConfig({(chan, partner): list(amounts)})
    for c, p, a in rest:
        config[(c, p)] = list(a)
    return SplitConfigRating(config=config, rating=0)


def _amounts(configs) -> list:
    return [sorted(a for parts in sc.config.values() for a in parts) for sc in configs]


class TestTheOrder(test_lnpeer.TestPeer):
    """PaySession alone: the memory of a payment, and the order of given configurations"""

    ONLY_BOB = {CHAN_B: 50_000_000}

    def _after(self, *, refused=(), passed=(), session=None) -> PaySession:
        session = session or _session()
        route = [mock.Mock(end_node=BOB)] * 3
        for sender_idx, amounts in ((0, refused), (1, passed)):
            for amount in amounts:
                session.count_failure_for_liquidity()
                session.record_failure_at_or_after_partner(route=route, sender_idx=sender_idx, amount_msat=amount)
        return session

    def _rounds(self, session: PaySession, n: int, configs=None, **kwargs) -> list:
        """the first configuration of n rounds in a row"""
        configs = configs or [_split(WHOLE), _split(HALF, HALF)]
        return [_amounts(session.refused_pieces_last(configs, **{'sendable_msat': self.ONLY_BOB, **kwargs}))[0] for _ in range(n)]

    def test_b1_from_the_fifth_refusal(self):
        """B1 (plan I10): four refusals of the whole piece: the whole goes. Five: its halves."""
        self.assertEqual([[WHOLE]], self._rounds(self._after(refused=[WHOLE] * 4), 1))
        self.assertEqual([[HALF, HALF]], self._rounds(self._after(refused=[WHOLE] * 5), 1))

    def test_b2_which_refusals_are_about_the_piece(self):
        """B2 (plan P2, I10): refusals of 40 000 000 / 0.75 = 53 333 333 count for a piece of 40 000 000, of 53 333 334 do not;
        a smaller one does. (From 26 666 666 on down it would refuse the halves as well: B6.)"""
        for amount, first in ((53_333_333, [HALF, HALF]), (53_333_334, [WHOLE]), (26_666_667, [HALF, HALF])):
            with self.subTest(amount=amount):
                self.assertEqual([first], self._rounds(self._after(refused=[amount] * 5), 1))

    def test_b3_every_other_round(self):
        """B3 (plan P3, I7): rounds 1, 3 and 5 split, 2 and 4 are as before."""
        self.assertEqual([[HALF, HALF], [WHOLE], [HALF, HALF], [WHOLE], [HALF, HALF]],
                         self._rounds(self._after(refused=[WHOLE] * 5), 5))

    def test_b4_splitting_is_given_up_after_six_refused_halves(self):
        """B4 (plan P2, I8). Five refusals of the whole and six of about half: the whole goes in every round. A half is 0.3 to 0.67
        of 40 000 000: 12 000 000 and 26 800 000 are, one msat less or more is not (then only five are)."""
        for sixth, given_up in ((HALF, True), (12_000_000, True), (11_999_999, False), (26_800_000, True), (26_800_001, False)):
            with self.subTest(sixth=sixth):
                # five of 26 800 000, not of 20 000 000: a half of 20 000 000 is no refused piece itself then (26 666 666 at most)
                session = self._after(refused=[WHOLE] * 5 + [26_800_000] * 5 + [sixth])
                self.assertEqual([[WHOLE]] * 3 if given_up else [[HALF, HALF], [WHOLE], [HALF, HALF]], self._rounds(session, 3))

    def test_b5_not_given_up_once_a_half_was_passed_on(self):
        """B5 (plan P2, E2): as B4, but the partner passed on a part of 0.3 of the piece, 12 000 000: it is split on. One of
        11 999 999 tells nothing about the halves."""
        refused = [WHOLE] * 5 + [26_800_000] * 6
        self.assertEqual([[HALF, HALF]], self._rounds(self._after(refused=refused, passed=[12_000_000]), 1))
        self.assertEqual([[WHOLE]], self._rounds(self._after(refused=refused, passed=[11_999_999]), 1))

    def test_b6_a_refused_half_is_split_in_turn(self):
        """B6 (plan P3, E2; I8 corrected). Five halves of 20 000 000 refused, one passed on: the halves are refused pieces as well,
        so of [whole, halves] the whole goes, and of [whole, halves, quarters] the quarters."""
        whole, halves, quarters = _split(WHOLE), _split(HALF, HALF), _split(*[QUARTER] * 4)
        refused = [WHOLE] * 5 + [HALF] * 5
        self.assertEqual([[WHOLE]], self._rounds(self._after(refused=refused, passed=[HALF]), 1, [whole, halves]))
        self.assertEqual([[QUARTER] * 4], self._rounds(self._after(refused=refused, passed=[HALF]), 1, [whole, halves, quarters]))

    def test_b7_another_channel_could_send_the_piece(self):
        """B7 (plan P2, I9, E6): another channel of the round that can send 40 000 000 switches the rule off, one msat less does
        not; whether it leads to carol or to bob himself does not matter, the channels are told apart by their id."""
        for other in (CHAN_C, CHAN_B2):
            for msat, first in ((WHOLE, [WHOLE]), (WHOLE - 1, [HALF, HALF])):
                with self.subTest(other=other[:1], msat=msat):
                    self.assertEqual([first], self._rounds(
                        self._after(refused=[WHOLE] * 5), 1, sendable_msat={**self.ONLY_BOB, other: msat}))

    def test_b8_another_partners_piece_is_not_refused(self):
        """B8 (plan P1): bob refused, the piece goes over carol: as before."""
        configs = [_split(WHOLE, chan=CHAN_C, partner=CAROL), _split(HALF, HALF, chan=CHAN_C, partner=CAROL)]
        self.assertEqual([[WHOLE]], self._rounds(self._after(refused=[WHOLE] * 5), 1, configs, sendable_msat={CHAN_C: 50_000_000}))

    def test_b9_only_the_order_changes(self):
        """B9 (plan I1, the invariant): the configurations the wallet makes of 180 000 000 over three channels, 150 000 000 of it
        at least over bob's. Expected: another order, the same configurations, each 180 000 000 in sum; those without the refused
        piece first, and within both groups the order of before."""
        random.seed(700)
        funds = {(CHAN_B, BOB): (190_000_000, 30), (CHAN_C, CAROL): (16_000_000, 30), (CHAN_B2, CAROL): (14_000_000, 30)}
        before = suggest_splits(180_000_000, funds)
        session = self._after(refused=[150_000_000] * 5)
        # bob refused five of 150 000 000: from 112 500 000 on a piece over his channel is refused, no other can send it
        kept = list(before)
        after = session.refused_pieces_last(before, sendable_msat={c: msat for (c, _p), (msat, _slots) in funds.items()})
        big = [max(sc.config.get((CHAN_B, BOB), [0])) >= 112_500_000 for sc in before]
        self.assertIs(True, big[0])  # (premise)
        self.assertIn(False, big)
        self.assertEqual(kept, before)
        self.assertEqual([sc for sc, b in zip(before, big) if not b] + [sc for sc, b in zip(before, big) if b], after)
        self.assertEqual({180_000_000}, {sc.config.total_config_amount() for sc in after})

    def test_b10_nothing_to_order(self):
        """B10: no configuration at all; one whose first has no refused piece: both as they are, no round counted."""
        session = self._after(refused=[WHOLE] * 5)
        self.assertEqual([], session.refused_pieces_last([], sendable_msat=self.ONLY_BOB))
        configs = [_split(HALF, HALF), _split(WHOLE)]
        self.assertEqual(configs, session.refused_pieces_last(configs, sendable_msat=self.ONLY_BOB))
        self.assertEqual(0, session.num_rounds_with_refused_piece)

    def test_b11_only_while_the_partner_refuses_as_often_as_all_others(self):
        """B11 (the coordinator's decision C, 28.12.2026). Bob refused five. Five failures elsewhere, 2 * 5 = 10 of 10: split. Six,
        2 * 5 = 10 of 11: as before, and the round is not counted. "Elsewhere" is after bob, or at carol, another partner of
        ours, or both. Failures that are not about liquidity do not matter: a hundred of them."""
        def elsewhere(after_bob: int, at_carol: int) -> PaySession:
            session = self._after(refused=[WHOLE] * 5, passed=[1000] * after_bob)
            session.num_failed_htlcs = 100
            for _ in range(at_carol):
                session.count_failure_for_liquidity()
                session.record_failure_at_or_after_partner(route=[mock.Mock(end_node=CAROL)] * 3, sender_idx=0, amount_msat=1000)
            return session
        for after_bob, at_carol, first, counted in (
                (5, 0, [HALF, HALF], 1), (0, 5, [HALF, HALF], 1), (2, 3, [HALF, HALF], 1),
                (6, 0, [WHOLE], 0), (0, 6, [WHOLE], 0), (3, 3, [WHOLE], 0)):
            with self.subTest(after_bob=after_bob, at_carol=at_carol):
                session = elsewhere(after_bob, at_carol)
                self.assertEqual([first], self._rounds(session, 1))
                self.assertEqual(counted, session.num_rounds_with_refused_piece)

    def test_b12_on_again_once_his_share_is_back(self):
        """B12 (decision C). 5 of 11: the whole, twice. Bob refuses one more, 6 of 12: split, and that is the first round counted.
        Then two failures after him, 6 of 14: the whole; two more refusals of his, 8 of 16: the second round counted, the whole;
        then the third: split."""
        session = self._after(refused=[WHOLE] * 5, passed=[1000] * 6)
        self.assertEqual([[WHOLE]] * 2, self._rounds(session, 2))
        self._after(refused=[WHOLE], session=session)
        self.assertEqual([[HALF, HALF]], self._rounds(session, 1))
        self._after(passed=[1000] * 2, session=session)
        self.assertEqual([[WHOLE]], self._rounds(session, 1))
        self.assertEqual(1, session.num_rounds_with_refused_piece)
        self._after(refused=[WHOLE] * 2, session=session)
        self.assertEqual([[WHOLE], [HALF, HALF]], self._rounds(session, 2))


class _BobRefuses(test_lnpeer.TestPeer):
    """alice pays dave WHOLE. Her one channel (or the one that can send it) goes to bob, who has eight channels to dave"""
    WAYS = 8
    _run = ceiling.TestDryDirection._run

    def _setup(self, *, alice_channels=None, mpp=True):
        chan = low_fee_channel
        graph = {'alice': {'channels': {'bob': [chan.copy()], **(alice_channels or {})}},
                 'bob': {'channels': {'dave': [chan.copy() for _ in range(self.WAYS)]}, 'config': FORWARDS}, 'dave': {}}
        for name in alice_channels or {}:
            if name != 'bob':
                graph[name] = {'channels': {'dave': [chan.copy()]}, 'config': FORWARDS}
        ceiling.TestDryDirection._setup(self, graph, mpp=mpp)
        self.bob = self.graph.workers['bob']
        # the splits alice makes: the whole amount, halves, over the first channel to bob
        self.chan_ab = self.graph.channels[('alice', 'bob')][0]
        self.alice.suggest_payment_splits = lambda *, amount_msat, **kwargs: self._splits(amount_msat)
        self.sent, self.most_in_flight = [], 0
        orig = self.alice.pay_to_route

        async def pay_to_route(*, paysession, sent_htlc_info, **kwargs):
            await orig(paysession=paysession, sent_htlc_info=sent_htlc_info, **kwargs)
            self.sent.append(sent_htlc_info.amount_receiver_msat)
            # counted here, not by the session: what was sent less what came back
            back = sum(h.amount_msat for h in self.alice.logs[paysession.payment_hash.hex()] if not h.success)
            self.most_in_flight = max(self.most_in_flight, sum(self.sent) - back)
        self.alice.pay_to_route = pay_to_route
        # the failures of one round are collected together, however slow the machine is; dave holds a half meanwhile
        self.dave.MPP_EXPIRY = 60
        patcher = mock.patch.object(PaySession, 'TIMEOUT_WAIT_FOR_NEXT_RESOLVED_HTLC', 5)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _splits(self, amount_msat: int) -> list:
        at = dict(chan=self.chan_ab.channel_id, partner=self.chan_ab.node_id)
        halves = [_split(amount_msat // 2, amount_msat - amount_msat // 2, **at)] if amount_msat == WHOLE else []
        return [_split(amount_msat, **at)] + halves

    def _refuse(self, is_refused):
        orig = self.bob._maybe_forward_htlc

        async def fwd(*, incoming_chan, htlc, processed_onion):
            if is_refused(processed_onion.amt_to_forward):
                raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=bytes(2))
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        self.bob._maybe_forward_htlc = fwd

    async def _pay(self, **kwargs) -> bool:
        self.alice.network.path_finder.reset_liquidity_hints()
        self.sent.clear()
        _lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=WHOLE, include_routing_hints=False)
        paid, self.log = await self.alice.pay_invoice(invoice, **kwargs)
        return paid

    def _without_the_rule(self):
        return mock.patch.object(PaySession, 'refused_pieces_last', lambda session, configs, **kwargs: configs)


class TestAPieceTooLargeForEveryChannel(_BobRefuses):

    async def test_c1_paid_in_halves_after_five_refusals(self):
        """C1 (plan I6, the acceptance; I12: the memory of one payment). Each of bob's eight channels to dave carries 20 000 000,
        none 40 000 000. Expected: five times the whole, then two halves: paid, 40 000 000 on its way at most. The next payment
        starts anew, with five times the whole. Without the rule: the whole over each of the eight channels, and halves only
        when there is no channel left to try it over (a partner with hundreds of them: the time is up before)."""
        self._setup()
        self._refuse(lambda amount: amount > HALF)
        records = ceiling._LogRecords()
        logging.getLogger('electrum').addHandler(records)
        self.addCleanup(logging.getLogger('electrum').removeHandler, records)

        async def scenario():
            for _ in range(2):
                self.assertIs(True, await self._pay())
                self.assertEqual([WHOLE] * 5 + [HALF] * 2, self.sent)
            self.assertEqual(WHOLE, self.most_in_flight)
            bob = self.bob.node_keypair.pubkey.hex()
            self.assertEqual([f'5 htlcs refused by our partner {bob}, a piece of 40000000 msat fits this channel only: looking for a '
                              f'split of it first'] * 2, [m for m in records.messages() if 'refused by our partner' in m])
            with self._without_the_rule():
                self.assertIs(True, await self._pay())
                self.assertEqual([WHOLE] * 8 + [HALF] * 2, self.sent)
            raise Done()
        await self._run(scenario)

    async def test_c2_only_the_refused_half_goes_again(self):
        """C2 (plan I2, the invariant): the second half is refused once, dave holds the first. Expected: exactly one half goes
        again, never more than 40 000 000 on its way, dave is paid."""
        self._setup()
        halves = []
        self._refuse(lambda amount: amount > HALF or halves.append(amount) or len(halves) == 2)

        async def scenario():
            self.assertIs(True, await self._pay())
            self.assertEqual([WHOLE] * 5 + [HALF] * 3, self.sent)
            self.assertEqual(WHOLE, self.most_in_flight)
            raise Done()
        await self._run(scenario)

    async def test_c3_a_half_our_own_channel_refuses(self):
        """C3 (plan I3, the invariant): the first half is added, our own channel refuses the second. Expected: the rest, one half,
        is split again and goes: 40 000 000 in all, never more."""
        self._setup()
        self._refuse(lambda amount: amount > HALF)
        orig, tried = self.alice.pay_to_route, []

        async def pay_to_route(*, sent_htlc_info, **kwargs):
            tried.append(sent_htlc_info.amount_receiver_msat)
            if len(tried) == 7:
                raise PaymentFailure('not enough balance')
            await orig(sent_htlc_info=sent_htlc_info, **kwargs)
        self.alice.pay_to_route = pay_to_route

        async def scenario():
            self.assertIs(True, await self._pay())
            self.assertEqual([WHOLE] * 5 + [HALF] * 3, tried)
            self.assertEqual([WHOLE] * 5 + [HALF] * 2, self.sent)
            self.assertEqual(WHOLE, self.most_in_flight)
            raise Done()
        await self._run(scenario)

    async def test_c4_every_channel_empty(self):
        """C4 (plan I7, I8): bob has no liquidity at all, in forty channels. Expected of the first fourteen htlcs: the whole five
        times, halves, whole, halves, whole, halves: 5 + 2 + 1 + 2 + 1 + 2 = 13 with six halves refused; after that the whole
        only."""
        self._setup()
        for i in range(40):
            x = ECPrivkey(sha256(f'x{i}')).get_public_key_bytes()
            self.name_of[x] = f'x{i}'
            for j, (a, b) in enumerate(((self.bob.node_keypair.pubkey, x), (x, self.dave.node_keypair.pubkey))):
                climb._FortyDry._announce(self, climb.ShortChannelID.from_components(700_000, i, j), a, b)
        self._refuse(lambda amount: True)

        async def scenario():
            self.assertIs(False, await self._pay(attempts=18))
            self.assertEqual([WHOLE] * 5 + [HALF, HALF, WHOLE] * 2 + [HALF, HALF] + [WHOLE] * 5, self.sent)
            raise Done()
        await self._run(scenario)


class TestTheRound(_BobRefuses):
    """create_routes_for_payment and what calls it, for a session with a given memory"""

    def _preset(self, *, refused=(WHOLE,) * 5, passed=(), **kwargs) -> PaySession:
        lnaddr, _invoice = self.prepare_invoice(self.dave, amount_msat=WHOLE, include_routing_hints=False)
        session = _session(
            payment_hash=lnaddr.paymenthash, payment_secret=lnaddr.payment_secret, invoice_features=lnaddr.get_features(),
            min_final_cltv_delta=lnaddr.get_min_final_cltv_delta(), amount_to_pay=WHOLE, invoice_pubkey=lnaddr.pubkey.serialize())
        session._refused_by_partner[self.bob.node_keypair.pubkey].extend(refused)
        session._passed_by_partner[self.bob.node_keypair.pubkey].extend(passed)
        session.num_failed_for_liquidity = len(refused) + len(passed)
        return session

    def _budget(self, fee_msat=1_000_000) -> PaymentFeeBudget:
        return PaymentFeeBudget.from_invoice_amount(
            invoice_amount_msat=WHOLE, config=self.alice.config)._replace(fee_msat=fee_msat)

    async def _routed(self, session, *, fee_msat=1_000_000, create=None, **kwargs) -> list:
        create = create or self.alice.create_routes_for_payment
        return [shi async for shi, _cltv, _onion in create(
            paysession=session, **{**dict(amount_msat=WHOLE, budget=self._budget(fee_msat), we_are_forwarding=False), **kwargs})]

    @staticmethod
    def _parts(shis) -> list:
        return [shi.amount_receiver_msat for shi in shis]

    THREE = {'carol': [{**low_fee_channel, 'local_balance_msat': 30_000_000}], 'eve': [{**low_fee_channel, 'local_balance_msat': 30_000_000}]}

    async def test_d1_three_channels_the_piece_fits_one(self):
        """D1 (plan I13, E3): three channels to three partners; carol's and eve's hold 30 000 000, less than the piece. Expected:
        two halves, over bob's channel."""
        self._setup(alice_channels=self.THREE)
        self.assertEqual(3, len(self.alice.channels))
        shis = await self._routed(self._preset())
        self.assertEqual([HALF, HALF], self._parts(shis))
        self.assertEqual({self.chan_ab.short_channel_id}, {shi.route[0].short_channel_id for shi in shis})

    async def test_d2_the_channels_of_the_round(self):
        """D2 (plan I9, E6): carol's channel can send the piece: the whole goes. Halves again when that channel is not one of the
        round: frozen, or not among the channels the caller allows; when parts routed before take it (`taken`) down to
        39 999 999; and when they take its last htlc slot."""
        self._setup(alice_channels={'carol': [low_fee_channel.copy()]})
        chan_ac = self.graph.channels[('alice', 'carol')][0]
        self.assertEqual([WHOLE], self._parts(await self._routed(self._preset())))
        self.assertEqual([HALF, HALF], self._parts(await self._routed(self._preset(), channels=[self.chan_ab])))
        can_send = int(chan_ac.available_to_spend(LOCAL))
        for taken, expected in (((can_send - WHOLE, 1), [WHOLE]), ((can_send - WHOLE + 1, 1), [HALF, HALF]),
                                ((0, chan_ac.htlc_slots_left(LOCAL) - 1), [WHOLE]), ((0, chan_ac.htlc_slots_left(LOCAL)), [HALF, HALF])):
            with self.subTest(taken=taken):
                self.assertEqual(expected, self._parts(await self._routed(self._preset(), taken={chan_ac.channel_id: taken})))
        chan_ac.set_frozen_for_sending(True)
        self.assertEqual([HALF, HALF], self._parts(await self._routed(self._preset())))

    async def test_d3_a_second_channel_to_the_same_partner(self):
        """D3 (E6): a second channel to bob that can send the piece switches the rule off."""
        self._setup(alice_channels={'bob': [low_fee_channel.copy(), low_fee_channel.copy()]})
        self.assertEqual([WHOLE], self._parts(await self._routed(self._preset())))

    async def test_d4_the_limit_of_the_fees(self):
        """D4 (plan I5, P3). The whole costs 1000 + 40 = 1040, two halves 2 * (1000 + 20) = 2040. Within 2040 the halves go, for
        2040. Within 2039 they do not fit, and nothing is lost: the whole goes, as before."""
        self._setup()
        for limit, amounts, fee in ((2040, [HALF, HALF], 2040), (2039, [WHOLE], 1040)):
            with self.subTest(limit=limit):
                shis = await self._routed(self._preset(), fee_msat=limit)
                self.assertEqual(amounts, self._parts(shis))
                self.assertEqual(fee, sum(lnworker._route_fee_msat(shi.route, shi.amount_msat) for shi in shis))

    async def test_d5_whose_payments(self):
        """D5 (plan P4, I12): the payment of an invoice without MPP, one along a path the caller gave, and one we forward are not
        looked at: the round is not counted, the whole goes. (Premise, the last line: this session is, otherwise.)"""
        self._setup()
        [shi] = await self._routed(self._preset(refused=()))
        for what in ('no mpp', 'path given', 'forwarded', 'own'):
            with self.subTest(what=what):
                session = self._preset()
                if what == 'no mpp':
                    session.invoice_features &= ~LnFeatures.BASIC_MPP_OPT
                if what == 'forwarded':
                    self.chan_ab.is_public = lambda: True
                shis = await self._routed(session, full_path=shi.route if what == 'path given' else None,
                                          we_are_forwarding=what == 'forwarded')
                self.assertEqual(([HALF, HALF], 1) if what == 'own' else ([WHOLE], 0),
                                 (self._parts(shis), session.num_rounds_with_refused_piece))

    async def _given_back(self, session: PaySession) -> list:
        """what the round sends after dave gave a half back"""
        [shi] = await self._routed(self._preset(refused=()), amount_msat=HALF)
        back = HtlcLog(success=False, amount_msat=HALF, route=shi.route, sender_idx=1,
                       failure_msg=OnionRoutingFailure(code=OnionFailureCode.MPP_TIMEOUT, data=b''))
        return self._parts(await self._routed(
            session, create=self.alice._create_routes_returned_parts_first, returned_parts=[back], channels=None))

    async def test_e1_beside_a_part_given_back_the_rest_is_split(self):
        """E1 (plan I4, the invariant): dave gave a half back, the other half is a refused piece (five refusals of 20 000 000).
        Expected: the half given back and two quarters: 40 000 000 together; one round counted."""
        self._setup()
        at = dict(chan=self.chan_ab.channel_id, partner=self.chan_ab.node_id)
        self._splits = lambda amount: [_split(amount, **at), _split(amount // 2, amount // 2, **at)]
        session = self._preset(refused=[HALF] * 5)
        self.assertEqual([HALF, QUARTER, QUARTER], await self._given_back(session))
        self.assertEqual(1, session.num_rounds_with_refused_piece)

    async def test_e2_a_round_is_counted_once(self):
        """E2 (edit E5). As E1, but the rest has no route beside the half given back, so all of it is split as usual, in the same
        round: still the first round with a refused piece, so quarters go before the whole. Counted twice, it would be the
        second: the whole."""
        self._setup()
        at = dict(chan=self.chan_ab.channel_id, partner=self.chan_ab.node_id)
        self._splits = lambda amount: [_split(amount, **at)] + ([_split(*[QUARTER] * 4, **at)] if amount == WHOLE else [])
        orig, asked = self.alice.create_route_for_single_htlc, []

        def create_route_for_single_htlc(*, amount_msat, full_path, **kwargs):
            asked.append(amount_msat)
            if amount_msat == HALF and full_path is None and len(asked) > 1:
                raise NoPathFound()
            return orig(amount_msat=amount_msat, full_path=full_path, **kwargs)
        self.alice.create_route_for_single_htlc = create_route_for_single_htlc
        session = self._preset(refused=[HALF] * 5, passed=[HALF])
        self.assertEqual([QUARTER] * 4, await self._given_back(session))
        self.assertEqual([HALF, HALF, HALF] + [QUARTER] * 4, asked)  # (premise: the half to have it, again, the rest without a way)
        self.assertEqual(1, session.num_rounds_with_refused_piece)


class TestWhatIsRemembered(_BobRefuses):

    async def _remembered(self, code, *, data=bytes(2), sender_idx=0, is_forwarding=False) -> tuple:
        """(refused by bob, passed on by him) after one part of 5 000 000 failed at route[sender_idx]"""
        self._setup()
        carol, eve = (ECPrivkey(sha256(n)).get_public_key_bytes() for n in ('carol', 'eve'))
        bob, session = self.bob.node_keypair.pubkey, _session()
        nodes = [self.alice.node_keypair.pubkey, bob, carol, eve, b'\x03' * 33]
        route = [ceiling._edge(a, b, 800_000 + i) for i, (a, b) in enumerate(zip(nodes, nodes[1:]))]
        with contextlib.suppress(PaymentFailure):
            await self.alice._process_htlc_log(
                paysession=session, is_forwarding_trampoline=False, is_forwarding=is_forwarding,
                htlc_log=HtlcLog(success=False, amount_msat=5_000_000, route=route, sender_idx=sender_idx,
                                 failure_msg=OnionRoutingFailure(code=code, data=data)))
        self.assertEqual(set(), {*session._refused_by_partner, *session._passed_by_partner} - {bob})
        return session._refused_by_partner.get(bob, []), session._passed_by_partner.get(bob, [])

    async def test_f1_a_refusal_of_our_partner(self):
        """F1 (plan P1): temporary channel failure from bob himself: refused by him."""
        self.assertEqual(([5_000_000], []), await self._remembered(OnionFailureCode.TEMPORARY_CHANNEL_FAILURE))

    async def test_f2_a_refusal_after_him(self):
        """F2 (plan P1, I11): the same from the node after bob: bob passed it on."""
        self.assertEqual(([], [5_000_000]), await self._remembered(OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, sender_idx=1))

    async def test_f3_other_failures(self):
        """F3 (plan P1, I11): a node that is not there, a price that is out of date: nothing."""
        self.assertEqual(([], []), await self._remembered(OnionFailureCode.UNKNOWN_NEXT_PEER, data=b''))
        self.assertEqual(([], []), await self._remembered(OnionFailureCode.FEE_INSUFFICIENT, data=bytes(10)))

    async def test_f4_a_payment_we_forward(self):
        """F4 (plan P1, I12): nothing."""
        self.assertEqual(([], []), await self._remembered(OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, is_forwarding=True))
