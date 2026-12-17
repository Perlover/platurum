"""Platurum (BR-501 + BR-502 + BR-483, track pay-ceiling, plan v1 + edits E1-E14 of its check): a Lightning payment
near the sending ceiling.

- 501 (plan D1): a part through a node whose channels into one direction keep failing (temporary channel failure) tries
  that node's other directions first, after DRY_DIRECTION_MIN_CHANNELS (K) such failures; never excluded.
- 502 (plan D2): an own payment with parts still in flight is not given up after PAYMENT_TIMEOUT, only after
  PAYMENT_TIMEOUT_PARTS_IN_FLIGHT; with nothing in flight, as before.
- 483 (plan D3): the fee budget of a round is the payment's budget less the fees of the parts in flight; inside a round
  the parts are routed from the largest, each with its share by amount of what is left (a configuration in which a
  later part is left short is routed once more with equal shares); the fees of the parts in flight never exceed the
  budget (also through the NWC plugin's check).
- the normal end of a failed payment is logged at INFO without a traceback (plan D4).

The real pay loop of LNWallet with peers in memory (the harness of test_lnpeer.py). In the graphs of the 501 cells,
alice's map of the network holds every channel (injected as gossip) and dave's invoice carries no route hint; the cells
on the square graph borrow the harness of test_pay_own_refusal.py (given splits, refusals, the record of the parts
tried). Amounts in msat; the expected values are worked out by hand in each docstring."""
import asyncio
import copy
import logging
import time

from electrum import util
from electrum.gui.qml.qepaymenthold import PaymentHold
from electrum.lnonion import OnionFailureCode, OnionRoutingFailure
from electrum.lnrouter import RouteEdge
from electrum.lnutil import LnFeatures, PaymentFeeBudget, HtlcLog, ShortChannelID, RECEIVED
from electrum.lnworker import LNWallet, PaySession, SentHtlcInfo
from electrum.invoices import PR_PAID
from electrum.mpp_split import SplitConfig, SplitConfigRating
from electrum.plugins.nwc.nwcserver import NWCServer
from electrum.simple_config import SimpleConfig
from electrum.util import OldTaskGroup

from . import test_lnpeer
from .lnhelpers import low_fee_channel, depleted_channel
from .test_lnpeer import inject_chan_into_gossipdb
from . import test_pay_own_refusal as own  # (the module, not its class: pytest would collect that class here again)
from .test_pay_own_refusal import SQUARE, ADDED, Done

FORWARDS = {SimpleConfig.EXPERIMENTAL_LN_FORWARD_PAYMENTS: True}
T_ON_THE_WAY = 'Nodes on the way could not pass the payment on (a temporary failure). Try again later.'
T_FEE_BUDGET = 'Fee budget exceeded'
PART_MSAT = 13_331_000  # the owner's stuck part, rounded (BR-501)


def _chan(**fees) -> dict:
    return {**low_fee_channel, **fees}


def _dry() -> dict:
    return depleted_channel.copy()


def _bob_dry_toward(f: dict) -> dict:
    """bob's side of the graph: f maps a far node to the x nodes whose channel from bob is dry and leads to it"""
    g = {'bob': {'channels': {}, 'config': FORWARDS}}
    for far, xs in f.items():
        for x in xs:
            g['bob']['channels'][x] = [_dry()]
            g[x] = {'channels': {far: [_chan()]}, 'config': FORWARDS}
        if far != 'dave':
            g[far] = {'channels': {'dave': [_chan()]}, 'config': FORWARDS}
    return g


def _with_long_path(g: dict) -> dict:
    """bob -> y -> z -> w -> dave, liquid"""
    g['bob']['channels']['y'] = [_chan()]
    g['y'] = {'channels': {'z': [_chan()]}, 'config': FORWARDS}
    g['z'] = {'channels': {'w': [_chan()]}, 'config': FORWARDS}
    g['w'] = {'channels': {'dave': [_chan()]}, 'config': FORWARDS}
    return g


# C1a: bob's short channels lead straight to dave (the direction after them is dave itself)
DRY_TO_PAYEE = _with_long_path({'alice': {'channels': {'bob': [_chan()]}}, **_bob_dry_toward({'dave': ['x1', 'x2', 'x3']}),
                                'dave': {}})
# C1h (check E1): the owner's shape — bob -> xi -> f -> dave, f a node next to dave (not dave)
DRY_TO_F = _with_long_path({'alice': {'channels': {'bob': [_chan()]}}, **_bob_dry_toward({'f': ['x1', 'x2', 'x3']}),
                            'dave': {}})
# C1i (check E1, optional): two directions, three dry channels into each
DRY_TO_TWO = _with_long_path({'alice': {'channels': {'bob': [_chan()]}},
                              **_bob_dry_toward({'f1': ['x1', 'x2', 'x3'], 'f2': ['x4', 'x5', 'x6']}), 'dave': {}})
# C1c: bob's ONLY way: x1, x2 dry, x3 liquid and dearer (5000 msat: tried after the other two), no longer path
ONLY_WAY = {'alice': {'channels': {'bob': [_chan()]}},
            'bob': {'channels': {'x1': [_dry()], 'x2': [_dry()], 'x3': [_chan(local_base_fee_msat=5_000)]},
                    'config': FORWARDS},
            'x1': {'channels': {'dave': [_chan()]}, 'config': FORWARDS},
            'x2': {'channels': {'dave': [_chan()]}, 'config': FORWARDS},
            'x3': {'channels': {'dave': [_chan()]}, 'config': FORWARDS},
            'dave': {}}
# C1g (acceptance 4): alice's three channels A (to a), B (to b), C (to bob); bob as in C1h
OWNER = copy.deepcopy(DRY_TO_F)
OWNER['alice']['channels'].update({'a': [_chan()], 'b': [_chan()]})
OWNER['a'] = {'channels': {'dave': [_chan()]}, 'config': FORWARDS}
OWNER['b'] = {'channels': {'dave': [_chan()]}, 'config': FORWARDS}
# C3j (check E6): the reverse side of the shares by amount. bob -> dave costs 400 000 msat, bob -> p -> dave 700 000
# (350 000 each), carol -> dave 450 000; no fee per amount
REVERSE = {'alice': {'channels': {'bob': [_chan()], 'carol': [_chan()]}},
           'bob': {'channels': {'dave': [_chan(local_base_fee_msat=400_000, local_fee_rate_millionths=0)],
                                'p': [_chan(local_base_fee_msat=350_000, local_fee_rate_millionths=0)]},
                   'config': FORWARDS},
           'p': {'channels': {'dave': [_chan(local_base_fee_msat=350_000, local_fee_rate_millionths=0)]},
                 'config': FORWARDS},
           'carol': {'channels': {'dave': [_chan(local_base_fee_msat=450_000, local_fee_rate_millionths=0)]},
                     'config': FORWARDS},
           'dave': {}}


class _LogRecords(logging.Handler):
    """the records of electrum's loggers at INFO and above while installed"""
    def __init__(self):
        super().__init__(level=logging.INFO)
        self.records = []

    def emit(self, record):
        self.records.append(record)

    def messages(self, *, level=logging.INFO, at_least=False) -> list:
        return [r.getMessage() for r in self.records if (r.levelno >= level if at_least else r.levelno == level)]


class TestDryDirection(test_lnpeer.TestPeer):
    """501: the real pay loop over a graph whose channels alice knows from gossip"""

    def _setup(self, graph_definition, *, mpp=False):
        self.graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(graph_definition))
        self.alice = self.graph.workers['alice']
        self.dave = self.graph.workers['dave']
        if mpp:
            self.dave.features |= LnFeatures.BASIC_MPP_OPT
        self.name_of = {w.node_keypair.pubkey: name for name, w in self.graph.workers.items()}
        self.key_of = {name: w.node_keypair.pubkey for name, w in self.graph.workers.items()}
        for (a, b), chans in self.graph.channels.items():
            if a < b and 'alice' not in (a, b):
                for chan_ab, chan_ba in zip(chans, self.graph.channels[(b, a)]):
                    inject_chan_into_gossipdb(channel_db=self.alice.channel_db, chanAB=chan_ab, chanBA=chan_ba)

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

    def _path(self, route) -> str:
        return '-'.join(['alice'] + [self.name_of[e.end_node] for e in route])

    def _attempts(self, log) -> list:
        return [(self._path(h.route), 'ok' if h.success else h.failure_msg.code_name()) for h in log]

    async def _pay_part(self, graph, *, attempts: int):
        self._setup(graph)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=PART_MSAT, include_routing_hints=False)
            self.result, self.log = await self.alice.pay_invoice(invoice, attempts=attempts)
            print(f'{self.id()}: result={self.result} attempts={self._attempts(self.log)}')
            raise Done()
        await self._run(scenario)
        return self._attempts(self.log)

    async def test_c1a_dry_toward_the_payee_itself_the_longer_path_in_k_plus_1_attempts(self):
        """C1a (brief item 1, K = 2): alice's only channel goes to bob; bob's side of bob-x1/x2/x3 is empty and each xi
        has a channel to dave; bob -> y -> z -> w -> dave is liquid. One part of 13 331 000 msat, at most K + 1 = 3
        attempts. Expected: two failures at bob's short channels (one failure alone does not change the direction:
        the second attempt is a short one again), then the longer path: paid. On the base: the three short channels one
        by one, the attempts used up (measured: red on 862aa6976)."""
        attempts = await self._pay_part(DRY_TO_PAYEE, attempts=3)
        self.assertIs(True, self.result)
        shorts = {f'alice-bob-x{i}-dave' for i in (1, 2, 3)}
        self.assertEqual(3, len(attempts))
        self.assertIn(attempts[0][0], shorts)
        self.assertIn(attempts[1][0], shorts)
        self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'] * 2, [a[1] for a in attempts[:2]])
        self.assertEqual(('alice-bob-y-z-w-dave', 'ok'), attempts[2])

    async def test_c1h_dry_toward_a_node_next_to_the_payee_the_longer_path_in_k_plus_1_attempts(self):
        """C1h (check E1, the owner's shape): as C1a, but bob's short channels lead to xi -> f -> dave, f not dave: the
        direction is f. Expected: two failures, then bob -> y -> z -> w -> dave: paid within 3 attempts. On the base,
        x1..x3 one by one; and code that took dave (the payee) for the direction would not see f dry: red too."""
        attempts = await self._pay_part(DRY_TO_F, attempts=3)
        self.assertIs(True, self.result)
        shorts = {f'alice-bob-x{i}-f-dave' for i in (1, 2, 3)}
        self.assertEqual(3, len(attempts))
        self.assertEqual([True, True], [a[0] in shorts for a in attempts[:2]])
        self.assertEqual(('alice-bob-y-z-w-dave', 'ok'), attempts[2])

    async def test_c1i_two_dry_directions_cost_k_failures_each(self):
        """C1i (check E1, optional): bob's dry channels lead to two directions, x1..x3 -> f1 and x4..x6 -> f2. Expected:
        at most K failures in each, then the longer path: paid within 2K + 1 = 5 attempts, the last over y. On the
        base: the six short channels first, the attempts used up."""
        attempts = await self._pay_part(DRY_TO_TWO, attempts=5)
        self.assertIs(True, self.result)
        self.assertEqual(('alice-bob-y-z-w-dave', 'ok'), attempts[-1])
        self.assertEqual(4, sum(1 for a in attempts if a[1] == 'TEMPORARY_CHANNEL_FAILURE'))

    async def test_c1c_a_neighbour_whose_every_path_is_in_the_dry_direction_is_still_used(self):
        """C1c (plan D1: never excluded): bob's only paths to dave go through x1, x2, x3 (x1, x2 dry; x3 liquid and
        dearer, so tried last), all into the same direction (dave). Expected: after x1 and x2 failed, x3 — penalised
        like them — is still tried and carries the part: paid in 3 attempts, the last over x3."""
        attempts = await self._pay_part(ONLY_WAY, attempts=3)
        self.assertIs(True, self.result)
        self.assertEqual(('alice-bob-x3-dave', 'ok'), attempts[-1])
        self.assertEqual(3, len(attempts))

    async def test_c1g_the_owners_141_700_over_three_channels(self):
        """C1g (brief items 3, 4; check E2): 141 700 000 msat; the first split (given): A 94 375 000 over alice-a,
        B 33 993 000 over alice-b, C 13 331 000 over alice-bob (bob as in C1h). From the second split on, A and B
        are frozen for sending (the cell's way of «loaded to what they can send», BR-501), so every later part goes
        through C. The fee budget: 1 % of 141 700 000 = 1 417 000 msat (the config's 10 000 millionths, no cutoff).
        Expected: paid; the C part fails K = 2 times at bob's dry channels (not 3: red on the base); and at every
        round, the budget handed to the route search plus the fees in flight is 1 417 000."""
        self._setup(OWNER, mpp=True)
        self.dave.MPP_EXPIRY = 30
        self.alice.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 10_000
        self.alice.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = 0
        chan = {n: self.graph.channels[('alice', n)][0] for n in ('a', 'b', 'bob')}
        calls = []
        orig_split = self.alice.suggest_payment_splits

        def suggest_payment_splits(*, amount_msat, **kwargs):
            calls.append(amount_msat)
            if len(calls) == 1:
                config = SplitConfig()
                for n, amt in (('a', 94_375_000), ('b', 33_993_000), ('bob', PART_MSAT)):
                    config[(chan[n].channel_id, chan[n].node_id)] = [amt]
                return [SplitConfigRating(config=config, rating=0)]
            return orig_split(amount_msat=amount_msat, **kwargs)
        self.alice.suggest_payment_splits = suggest_payment_splits
        rounds = []
        orig_routes = self.alice.create_routes_for_payment

        def create_routes_for_payment(**kwargs):
            if rounds:
                chan['a'].set_frozen_for_sending(True)
                chan['b'].set_frozen_for_sending(True)
            rounds.append((kwargs['budget'].fee_msat, getattr(kwargs['paysession'], 'fee_msat_inflight', None)))
            return orig_routes(**kwargs)
        self.alice.create_routes_for_payment = create_routes_for_payment

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=141_700_000, include_routing_hints=False)
            result, log = await self.alice.pay_invoice(invoice)
            attempts = self._attempts(log)
            print(f'C1g: result={result} attempts={attempts} rounds={rounds}')
            self.assertIs(True, result)
            self.assertEqual(PR_PAID, self.dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            failed = [a for a in attempts if a[1] != 'ok']
            self.assertEqual(2, len(failed))
            self.assertEqual([True, True], [a[0].startswith('alice-bob-x') for a in failed])
            self.assertEqual([1_417_000] * len(rounds), [b + f for b, f in rounds])
            raise Done()
        await self._run(scenario)

    async def test_c1j_the_memory_lives_for_one_payment(self):
        """C1j (check E10): after C1h's payment (bob's direction f dried), a second payment of the same part: its first
        route search is handed no dry direction."""
        self._setup(DRY_TO_F)
        handed = []
        orig = self.alice.create_route_for_single_htlc

        def create_route_for_single_htlc(**kwargs):
            handed.append(kwargs.get('dry_directions'))
            return orig(**kwargs)
        self.alice.create_route_for_single_htlc = create_route_for_single_htlc

        async def scenario():
            for i in range(2):
                lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=PART_MSAT, include_routing_hints=False)
                if i == 1:
                    first_of_second = len(handed)
                result, log = await self.alice.pay_invoice(invoice, attempts=3)
                self.assertIs(True, result)
            bob, f = self.key_of['bob'], self.key_of['f']
            self.assertEqual({bob: {f: PART_MSAT}}, handed[first_of_second - 1])  # premise: dried in the first
            self.assertEqual({}, handed[first_of_second])
            raise Done()
        await self._run(scenario)

    # -- the path finder with given dry directions (no payment) --

    def _find(self, *, amount_msat, dry, weight=1) -> str:
        chan_ab = self.graph.channels[('alice', 'bob')][0]
        route = self.alice.network.path_finder.find_route(
            nodeA=self.key_of['alice'], nodeB=self.key_of['dave'], invoice_amount_msat=amount_msat,
            my_sending_channels={chan_ab.short_channel_id: chan_ab}, penalty_weight=weight, dry_directions=dry)
        return self._path(route)

    async def test_c1d_the_penalty_applies_from_the_threshold_amount_and_only_into_that_direction(self):
        """C1d, C1e (router, plan D1): on C1h's graph, bob's direction f given as dry from 13 331 000 msat. Expected: a
        search for that amount leaves bob over y (the longer path); for 1 msat less, over a short channel into f; with
        no dry direction, a short one; with dry directions but the penalty weight 0 (the lowest-fee search), a short
        one; with only bob's direction toward dave dry (not f), a short one."""
        self._setup(DRY_TO_F)
        dry = {self.key_of['bob']: {self.key_of['f']: PART_MSAT}}
        self.assertEqual('alice-bob-y-z-w-dave', self._find(amount_msat=PART_MSAT, dry=dry))
        self.assertRegex(self._find(amount_msat=PART_MSAT - 1, dry=dry), r'^alice-bob-x[123]-f-dave$')
        self.assertRegex(self._find(amount_msat=PART_MSAT, dry=None), r'^alice-bob-x[123]-f-dave$')
        self.assertRegex(self._find(amount_msat=PART_MSAT, dry=dry, weight=0), r'^alice-bob-x[123]-f-dave$')
        other = {self.key_of['bob']: {self.key_of['dave']: 1}}
        self.assertRegex(self._find(amount_msat=PART_MSAT, dry=other), r'^alice-bob-x[123]-f-dave$')


def _edge(a: bytes, b: bytes, scid: int, *, base=1000, ppm=1) -> RouteEdge:
    return RouteEdge(start_node=a, end_node=b, short_channel_id=ShortChannelID(scid.to_bytes(8, 'big')),
                     fee_base_msat=base,
                     fee_proportional_millionths=ppm, cltv_delta=144, node_features=0)


class TestPaySessionBookkeeping(test_lnpeer.TestPeer):
    """PaySession alone: the dry directions it hands path finding, and its fees in flight"""

    def _session(self) -> PaySession:
        return PaySession(payment_hash=b'\x01' * 32, payment_secret=b'\x02' * 32, initial_trampoline_fee_level=0,
                          invoice_features=0, r_tags=[], min_final_cltv_delta=144, amount_to_pay=100_000_000,
                          invoice_pubkey=b'\x03' * 33, uses_trampoline=False)

    def test_c1f_dry_directions_count_different_channels_from_the_kth_smallest_amount(self):
        """C1f (plan D1): failures recorded at node n (sender_idx 0 of routes us -> n -> x -> f -> payee). The same
        channel failing twice counts once (no direction); a second channel into f makes f dry from the larger of the
        two smallest failed amounts (5 000 000 and 9 000 000 → 9 000 000); a failure whose channel ends at the payee
        records nothing; a channel into another node g does not count for f. A third channel into f failing for
        7 000 000 (review A F1): f dry from the K-th smallest, sorted [5 000 000, 7 000 000, 9 000 000][1] = 7 000 000,
        not the largest."""
        us, n, x1, x2, x3, f, g, payee = (bytes([i]) * 33 for i in range(2, 10))
        s = self._session()

        def fail(x, scid, amount, after=f, *, to_payee=False):
            route = ([_edge(us, n, 1), _edge(n, payee, scid)] if to_payee
                     else [_edge(us, n, 1), _edge(n, x, scid), _edge(x, after, scid + 100), _edge(after, payee, 999)])
            s.record_failed_direction(route=route, sender_idx=0, amount_msat=amount)
        fail(x1, 11, 9_000_000)
        fail(x1, 11, 12_000_000)
        self.assertEqual({}, s.dry_directions())
        fail(None, 50, 1_000_000, to_payee=True)
        fail(x3, 13, 1_000_000, after=g)
        self.assertEqual({}, s.dry_directions())
        fail(x2, 12, 5_000_000)
        self.assertEqual({n: {f: 9_000_000}}, s.dry_directions())
        fail(x3, 14, 7_000_000)
        self.assertEqual({n: {f: 7_000_000}}, s.dry_directions())

    def test_c1k_a_dry_node_beyond_our_neighbour(self):
        """C1k (review B F2, the erring node of plan D1): failures at sender_idx 1 (routes us -> m -> n -> x -> f ->
        payee, n's channels 11 and 12 into x1, x2) dry n's direction f, not m's."""
        s = self._session()
        us, m, n, x1, x2, f, payee = (bytes([i]) * 33 for i in range(2, 9))
        for x, scid in ((x1, 11), (x2, 12)):
            route = [_edge(us, m, 1), _edge(m, n, 2), _edge(n, x, scid), _edge(x, f, scid + 100), _edge(f, payee, 999)]
            s.record_failed_direction(route=route, sender_idx=1, amount_msat=5_000_000)
        self.assertEqual({n: {f: 5_000_000}}, s.dry_directions())

    async def test_c1l_only_a_temporary_channel_failure_dries_a_direction(self):
        """C1l (review A F2, the trigger of plan D1): alice's handler of a failed htlc of her own payment
        (_process_htlc_log) gets failures at node n, sender_idx 0 of routes alice -> n -> xi -> f -> the payee, each
        for 5 000 000 msat. Two answered unknown_next_peer (no channel update needed), on n's channels 11 and 12 into f:
        no direction dry. Then two temporary channel failures, on n's channels 13 and 14 into f: f dry from
        5 000 000."""
        graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(SQUARE))
        alice = graph.workers['alice']
        s = self._session()
        us, payee = alice.node_keypair.pubkey, s.invoice_pubkey
        n, x1, x2, x3, x4, f = (bytes([i]) * 33 for i in range(10, 16))

        async def fail(x, scid, failure_msg):
            route = [_edge(us, n, 1), _edge(n, x, scid), _edge(x, f, scid + 100), _edge(f, payee, 999)]
            await alice._process_htlc_log(
                paysession=s, is_forwarding_trampoline=False,
                htlc_log=HtlcLog(success=False, amount_msat=5_000_000, route=route, sender_idx=0,
                                 failure_msg=failure_msg))
        unknown_next_peer = OnionRoutingFailure(code=OnionFailureCode.UNKNOWN_NEXT_PEER, data=b'')
        await fail(x1, 11, unknown_next_peer)
        await fail(x2, 12, unknown_next_peer)
        self.assertEqual({}, s.dry_directions())
        await fail(x3, 13, OnionRoutingFailure0())
        await fail(x4, 14, OnionRoutingFailure0())
        self.assertEqual({n: {f: 5_000_000}}, s.dry_directions())

    def test_c3g_fees_in_flight_count_the_route_past_our_channel_and_come_back(self):
        """C3g + the symmetry of S9 (plan D3, check E9): a part over our direct channel to the payee adds no fee; a part
        over us -> n -> payee (n: 1000 msat + 1 ppm) of 10 000 000 msat adds 1010; each, resolved as the htlc_failed /
        htlc_fulfilled handlers report it (the same route, the receiver's amount), takes back what it added: 0."""
        us, n, payee = (bytes([i]) * 33 for i in range(2, 5))
        s = self._session()
        direct = [_edge(us, payee, 1)]
        over_n = [_edge(us, n, 2), _edge(n, payee, 3)]
        for route, amount in ((direct, 20_000_000), (over_n, 10_000_000)):
            s.add_new_htlc(SentHtlcInfo(route=route, payment_secret_orig=s.payment_secret,
                                        payment_secret_bucket=s.payment_secret, amount_msat=amount,
                                        bucket_msat=s.amount_to_pay, amount_receiver_msat=amount,
                                        trampoline_fee_level=None, trampoline_route=None))
        self.assertEqual(1010, s.fee_msat_inflight)
        s.sent_htlcs_q.put_nowait(HtlcLog(success=False, route=over_n, amount_msat=10_000_000))
        s.take_resolved_htlc_nowait()
        self.assertEqual(0, s.fee_msat_inflight)
        s.sent_htlcs_q.put_nowait(HtlcLog(success=True, route=direct, amount_msat=20_000_000))
        s.take_resolved_htlc_nowait()
        self.assertEqual(0, s.fee_msat_inflight)

    def test_c2d_the_payment_hold_outlasts_the_search_with_parts_in_flight(self):
        """C2d (check E14; a guard of two constants): the payment hold keeps the app's process for
        HOLD_AFTER_LEAVING_S after the user left it; the search with parts in flight ends at
        PAYMENT_TIMEOUT_PARTS_IN_FLIGHT after the payment's start, plus at most the chain-tip wait before it
        (WAIT_FOR_CHAIN_TIP_TIMEOUT). The first must exceed the second."""
        self.assertGreater(PaymentHold.HOLD_AFTER_LEAVING_S,
                           LNWallet.PAYMENT_TIMEOUT_PARTS_IN_FLIGHT + LNWallet.WAIT_FOR_CHAIN_TIP_TIMEOUT)


class TestBudgetAndDeadline(test_lnpeer.TestPeer):
    """502, 483, the log: the square graph and the harness of test_pay_own_refusal.py"""

    _given_splits = own.TestOwnRefusalIsAFailedPart._given_splits
    _refuses_the_first = own.TestOwnRefusalIsAFailedPart._refuses_the_first
    _pay_bounded = own.TestOwnRefusalIsAFailedPart._pay_bounded
    _reason = own.TestOwnRefusalIsAFailedPart._reason
    _run = own.TestOwnRefusalIsAFailedPart._run

    def _setup(self, graph=SQUARE, *, budget_msat: int = None):
        """the square graph (or a copy with other fees), alice's tries recorded as in test_pay_own_refusal.py"""
        self.graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(graph))
        self.alice = self.graph.workers['alice']
        self.dave = self.graph.workers['dave']
        self.dave.features |= LnFeatures.BASIC_MPP_OPT
        self.chan_ab = self.graph.channels[('alice', 'bob')][0]
        self.chan_ac = self.graph.channels[('alice', 'carol')][0]
        self.tried, self.before_part, self.at_split = [], {}, {}
        self.reasons = []  # (payment hash hex, reason) of alice's payment_failed

        def on_failed(*args):
            wallet, key, reason = args[-3:]
            if wallet is self.alice.wallet:
                self.reasons.append((key, reason))
        self._on_failed = on_failed  # (callbacks are held weakly)
        util.register_callback(on_failed, ['payment_failed'])
        self.addCleanup(util.unregister_callback, on_failed)
        names = {self.chan_ab.short_channel_id: 'ab', self.chan_ac.short_channel_id: 'ac'}
        orig_pay_to_route = self.alice.pay_to_route

        async def pay_to_route(*, paysession, sent_htlc_info, **kwargs):
            name = names.get(sent_htlc_info.route[0].short_channel_id, '?')
            await orig_pay_to_route(paysession=paysession, sent_htlc_info=sent_htlc_info, **kwargs)
            self.tried.append((name, sent_htlc_info.amount_receiver_msat, ADDED))
        self.alice.pay_to_route = pay_to_route
        self.budget = None
        if budget_msat is not None:
            self.budget = PaymentFeeBudget.from_invoice_amount(
                invoice_amount_msat=100_000_000, config=self.alice.config)._replace(fee_msat=budget_msat)
        # every round: the budget handed to the route search, the fees in flight then, the session
        self.rounds = []
        self.carol_frozen_from_round = None
        orig_routes = self.alice.create_routes_for_payment

        def create_routes_for_payment(**kwargs):
            if self.carol_frozen_from_round is not None and len(self.rounds) >= self.carol_frozen_from_round:
                self.chan_ac.set_frozen_for_sending(True)
            self.paysession = kwargs['paysession']
            self.rounds.append((kwargs['budget'].fee_msat, getattr(self.paysession, 'fee_msat_inflight', None)))
            return orig_routes(**kwargs)
        self.alice.create_routes_for_payment = create_routes_for_payment
        # every route search of a part: its amount, its fee budget
        self.searches = []
        orig_search = self.alice.create_route_for_single_htlc

        def create_route_for_single_htlc(**kwargs):
            self.searches.append((kwargs['amount_msat'], kwargs['max_fee_msat']))
            return orig_search(**kwargs)
        self.alice.create_route_for_single_htlc = create_route_for_single_htlc

    def _refuse_slowly(self, name: str, *, delay: float, forget_before_each_round=True):
        """node `name` answers temporary_channel_failure (no channel update) for every htlc it is asked to forward,
        `delay` seconds after it got it; alice's liquidity hints are forgotten before each of her splits from the
        second on (so path finding takes that node again)"""
        node = self.graph.workers[name]

        async def fwd(*, incoming_chan, htlc, processed_onion):
            await asyncio.sleep(delay)
            raise OnionRoutingFailure0()
        node._maybe_forward_htlc = fwd
        if forget_before_each_round:
            for i in range(1, 100):
                self.at_split[i] = lambda: self.alice.network.path_finder.reset_liquidity_hints()

    def _carol_frozen_from_round(self, i: int):
        """alice-carol frozen for sending from alice's i-th round (from 0) on, before the round lists her channels (a
        split of ONE part is routed over all of her channels, whatever channel the split names: the cell keeps such
        parts on alice-bob this way)"""
        self.carol_frozen_from_round = i

    def _logs(self) -> _LogRecords:
        h = _LogRecords()
        logging.getLogger('electrum').addHandler(h)
        self.addCleanup(logging.getLogger('electrum').removeHandler, h)
        return h

    def _invoice(self, amount_msat):
        return self.prepare_invoice(self.dave, amount_msat=amount_msat, include_routing_hints=True)

    def _aged_rounds(self, ages: dict):
        """ages: {r: s} — when alice's round r (from 0) starts, the payment's age is set to s seconds by moving the
        session's start_time back (its only reader is the time check after the round's collection): the cells of the
        deadline run with the production constants and no wall-clock margin (coordinator, round 3)"""
        inner = self.alice.create_routes_for_payment
        calls = []

        def create_routes_for_payment(**kwargs):
            r = len(calls)
            calls.append(r)
            if r in ages:
                kwargs['paysession'].start_time = time.time() - ages[r]
            return inner(**kwargs)
        self.alice.create_routes_for_payment = create_routes_for_payment

    # -- 502 --

    async def test_c2a_parts_held_past_the_timeout_the_rest_finds_its_path_after_it(self):
        """C2a (brief item 2): the production constants; round 0 starts at the payment's age of 200 s (_aged_rounds),
        so the collection after it is past PAYMENT_TIMEOUT; dave holds parts 30 s (MPP_EXPIRY). Split 1 (given):
        p1 20 000 000 over alice-carol (dave holds it), p2 30 000 000 over alice-bob, which bob answers with
        temporary_channel_failure 0.1 s after he got it. Then the second split (given) puts p2 over alice-carol, which
        carries it. Expected: paid, the INFO line «going on» once. On the base: «Giving up» at that collection, not
        paid."""
        self._setup()
        self.assertEqual((120, 300), (self.alice.PAYMENT_TIMEOUT, self.alice.PAYMENT_TIMEOUT_PARTS_IN_FLIGHT))
        self.dave.MPP_EXPIRY = 30
        p1, p2 = 20_000_000, 30_000_000
        self._given_splits({0: [(self.chan_ac, [p1]), (self.chan_ab, [p2])], 1: [(self.chan_ac, [p2])]})
        self._refuse_slowly('bob', delay=0.1, forget_before_each_round=False)
        self._aged_rounds({0: 200})
        logs = self._logs()

        async def scenario():
            lnaddr, invoice = self._invoice(p1 + p2)
            result, log = await self._pay_bounded(invoice)
            going_on = [m for m in logs.messages() if 'going on, at most until' in m]
            print(f'C2a: result={result} tried={self.tried} going on={going_on}')
            self.assertIs(True, result)
            self.assertEqual(['pay_to_node: past 120 s with 1 part(s) in flight: going on, at most until 300 s'],
                             going_on)
            self.assertEqual([('ac', p1, ADDED), ('ab', p2, ADDED), ('ac', p2, ADDED)], self.tried)
            raise Done()
        await self._run(scenario)

    async def test_c2b_parts_held_forever_the_search_ends_at_its_bound(self):
        """C2b (brief item 2, «never unbounded»; check E3): the production constants; round 0 starts at the payment's
        age of 200 s, round 1 at 350 s (_aged_rounds). As C2a, but bob answers every htlc (0.1 s after he got it) and
        the splits from the second on are given too: p2 over alice-bob each time (alice's hints forgotten before each,
        so path finding takes bob again; alice-carol frozen for sending from then on); dave holds p1 30 s. Expected:
        the collection after round 0 goes on (once), the one after round 1 ends the payment by the bound: 2 attempts,
        the INFO «Giving up after 2 attempts», the reason the temporary failure on the way, the last failure bob's (not
        dave's MPP timeout, not «no route»); without the bound it would still be searching at the cell's 10 s
        ('hung')."""
        self._setup()
        self.assertEqual((120, 300), (self.alice.PAYMENT_TIMEOUT, self.alice.PAYMENT_TIMEOUT_PARTS_IN_FLIGHT))
        self.dave.MPP_EXPIRY = 30
        p1, p2 = 20_000_000, 30_000_000
        self._given_splits({0: [(self.chan_ac, [p1]), (self.chan_ab, [p2])],
                            **{i: [(self.chan_ab, [p2])] for i in range(1, 100)}})
        self._refuse_slowly('bob', delay=0.1)
        self._carol_frozen_from_round(1)
        self._aged_rounds({0: 200, 1: 350})
        logs = self._logs()

        async def scenario():
            lnaddr, invoice = self._invoice(p1 + p2)
            result, log = await self._pay_bounded(invoice)
            print(f'C2b: result={result} attempts={len(log) if log is not None else None}')
            self.assertIs(False, result)  # ('hung' without the bound)
            self.assertEqual(2, len(log))
            self.assertEqual('TEMPORARY_CHANNEL_FAILURE', log[-1].failure_msg.code_name())
            self.assertEqual(['pay_to_node: Giving up after 2 attempts'],
                             [m for m in logs.messages() if m.startswith('pay_to_node: Giving up after')])
            self.assertEqual(['pay_to_node: past 120 s with 1 part(s) in flight: going on, at most until 300 s'],
                             [m for m in logs.messages() if 'going on' in m])
            self.assertEqual(T_ON_THE_WAY, self.alice._payment_failure_reasons.get(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_c2c_nothing_in_flight_gives_up_at_the_timeout_as_before(self):
        """C2c (plan D2): the production constants; round 1 starts at the payment's age of 200 s, round 2 at 350 s
        (_aged_rounds; round 0 at its real age, about 0). One part of 30 000 000 over alice-bob every round (given;
        alice-carol frozen for sending), bob answering temporary_channel_failure 0.1 s after he got it, nothing else in
        flight. Expected: the collection after round 0 is before PAYMENT_TIMEOUT; the one after round 1 (200 s,
        nothing in flight) gives up: exactly 2 attempts, no «going on», the INFO «pay_to_node: Giving up after 2
        attempts» (going on with nothing in flight would end by the bound after round 2: 3 attempts)."""
        self._setup()
        self.assertEqual((120, 300), (self.alice.PAYMENT_TIMEOUT, self.alice.PAYMENT_TIMEOUT_PARTS_IN_FLIGHT))
        p = 30_000_000
        self._given_splits({i: [(self.chan_ab, [p])] for i in range(100)})
        self._refuse_slowly('bob', delay=0.1)
        self._carol_frozen_from_round(0)
        self._aged_rounds({1: 200, 2: 350})
        logs = self._logs()

        async def scenario():
            lnaddr, invoice = self._invoice(p)
            result, log = await self._pay_bounded(invoice)
            print(f'C2c: result={result} attempts={len(log) if log is not None else None}')
            self.assertIs(False, result)
            self.assertEqual(2, len(log))
            self.assertEqual([], [m for m in logs.messages() if 'going on' in m])
            self.assertEqual(['pay_to_node: Giving up after 2 attempts'],
                             [m for m in logs.messages() if m.startswith('pay_to_node: Giving up after')])
            raise Done()
        await self._run(scenario)

    async def test_c2e_the_bound_is_300_s_from_the_payments_start(self):
        """C2e (review B F1, the bound's origin, plan D2 «up to 300 s, counted from its start»): the production
        constants; the payment's age set by moving the session's start_time back when each round starts (its only
        reader is the time check). C2b's scenario, bob answering 0.1 s after he got the htlc. Round ages 0, 200, 350,
        500, 1000 s. Expected by hand: after round 1 (200 s) it goes on, after round 2 (350 s) it gives up: 3 attempts
        (a bound counted from PAYMENT_TIMEOUT, 420 s, would give 4)."""
        self._setup()
        self.assertEqual((120, 300), (self.alice.PAYMENT_TIMEOUT, self.alice.PAYMENT_TIMEOUT_PARTS_IN_FLIGHT))
        self.dave.MPP_EXPIRY = 30
        p1, p2 = 20_000_000, 30_000_000
        self._given_splits({0: [(self.chan_ac, [p1]), (self.chan_ab, [p2])],
                            **{i: [(self.chan_ab, [p2])] for i in range(1, 100)}})
        self._refuse_slowly('bob', delay=0.1)
        self._carol_frozen_from_round(1)
        self._aged_rounds({1: 200, 2: 350, 3: 500, 4: 1000})
        logs = self._logs()

        async def scenario():
            lnaddr, invoice = self._invoice(p1 + p2)
            result, log = await self._pay_bounded(invoice)
            print(f'C2e: result={result} attempts={len(log) if log is not None else None}')
            self.assertIs(False, result)
            self.assertEqual(3, len(log))
            self.assertEqual(['pay_to_node: past 120 s with 1 part(s) in flight: going on, at most until 300 s'],
                             [m for m in logs.messages() if 'going on' in m])
            self.assertEqual(['pay_to_node: Giving up after 3 attempts'],
                             [m for m in logs.messages() if m.startswith('pay_to_node: Giving up after')])
            raise Done()
        await self._run(scenario)

    # -- 483 --

    async def test_c3a_the_owners_example_the_rest_may_spend_994_sat(self):
        """C3a (BR-483's example, brief item 4): 100 000 000 msat, budget 1 % = 1 000 000 msat. carol takes no base fee
        and 100 ppm toward dave. Split 1 (given): 60 000 000 over alice-carol (fee 60 000 000 * 100 / 10^6 = 6 000),
        40 000 000 over alice-bob, which bob refuses. Expected: round 1 is handed 1 000 000 and routes the 60 000 000
        first, with 600 000 (its share), then the 40 000 000 with 1 000 000 - 6 000 = 994 000; round 2 (the 40 000 000
        again, bob's fee back) is handed 1 000 000 - 6 000 = 994 000 (today 400 000); paid."""
        graph = copy.deepcopy(SQUARE)
        graph['carol']['channels']['dave'] = [_chan(local_base_fee_msat=0, local_fee_rate_millionths=100)]
        self._setup(graph, budget_msat=1_000_000)
        self.dave.MPP_EXPIRY = 30  # holds the part across the retry round (not a race with 2 s)
        self._given_splits({0: [(self.chan_ac, [60_000_000]), (self.chan_ab, [40_000_000])]})
        self._refuses_the_first('bob', 1)

        async def scenario():
            lnaddr, invoice = self._invoice(100_000_000)
            result, log = await self._pay_bounded(invoice, budget=self.budget)
            print(f'C3a: result={result} rounds={self.rounds} searches={self.searches} tried={self.tried}')
            self.assertIs(True, result)
            self.assertEqual([(60_000_000, 600_000), (40_000_000, 994_000)], self.searches[:2])
            self.assertEqual([(1_000_000, 0), (994_000, 6_000)], self.rounds)
            raise Done()
        await self._run(scenario)

    async def test_c3b_shares_by_amount_routed_from_the_largest_sent_in_the_configurations_order(self):
        """C3b (plan D3; check E7): budget 1 000 000; split 1 (given) lists the SMALL part first: 10 000 000 over
        alice-carol, then 90 000 000 over alice-bob (bob: 1000 + 90 = 1090 msat). Expected: the 90 000 000 is searched
        first with 900 000, then the 10 000 000 with 1 000 000 - 1 090 = 998 910; sent in the configuration's order
        (carol's part first); paid."""
        self._setup(budget_msat=1_000_000)
        self._given_splits({0: [(self.chan_ac, [10_000_000]), (self.chan_ab, [90_000_000])]})

        async def scenario():
            lnaddr, invoice = self._invoice(100_000_000)
            result, log = await self._pay_bounded(invoice, budget=self.budget)
            self.assertIs(True, result)
            self.assertEqual([(90_000_000, 900_000), (10_000_000, 998_910)], self.searches)
            self.assertEqual([('ac', 10_000_000, ADDED), ('ab', 90_000_000, ADDED)], self.tried)
            raise Done()
        await self._run(scenario)

    async def test_c3b2_every_configuration_starts_from_the_whole_round_budget(self):
        """C3b2 (check E9, S3): split 1 (given) returns two configurations. The first, 90 000 000 over alice-bob and
        10 000 000 over alice-eve (eve has no other channel: no path), fails on its last part; the second, 10 000 000
        over alice-carol and 90 000 000 over alice-bob, is routed from the whole 1 000 000 again. Expected searches:
        (90 000 000, 900 000), (10 000 000, 998 910) for the first, the same two for the second; paid."""
        graph = copy.deepcopy(SQUARE)
        graph['alice']['channels']['eve'] = [_chan()]
        graph['eve'] = {}
        self._setup(graph, budget_msat=1_000_000)
        chan_ae = self.graph.channels[('alice', 'eve')][0]
        conf1, conf2 = SplitConfig(), SplitConfig()
        conf1[(self.chan_ab.channel_id, self.chan_ab.node_id)] = [90_000_000]
        conf1[(chan_ae.channel_id, chan_ae.node_id)] = [10_000_000]
        conf2[(self.chan_ac.channel_id, self.chan_ac.node_id)] = [10_000_000]
        conf2[(self.chan_ab.channel_id, self.chan_ab.node_id)] = [90_000_000]
        self.alice.suggest_payment_splits = lambda **kw: [SplitConfigRating(config=conf1, rating=0),
                                                          SplitConfigRating(config=conf2, rating=0)]

        async def scenario():
            lnaddr, invoice = self._invoice(100_000_000)
            result, log = await self._pay_bounded(invoice, budget=self.budget)
            self.assertIs(True, result)
            self.assertEqual([(90_000_000, 900_000), (10_000_000, 998_910)] * 2, self.searches)
            raise Done()
        await self._run(scenario)

    async def test_c3c_a_route_over_its_share_is_rejected_not_sent(self):
        """C3c (plan §2, is_route_within_budget): budget 2 000 msat; split 1 (given) 50 000 000 over alice-bob and
        50 000 000 over alice-carol: shares 1 000 each, bob's fee 1000 + 50 = 1 050. Expected: nothing sent, no htlc
        logged, the payment fails with «Fee budget exceeded»."""
        self._setup(budget_msat=2_000)
        self._given_splits({0: [(self.chan_ab, [50_000_000]), (self.chan_ac, [50_000_000])]})

        async def scenario():
            lnaddr, invoice = self._invoice(100_000_000)
            result, log = await self._pay_bounded(invoice, budget=self.budget)
            self.assertIs(False, result)
            self.assertEqual([], self.tried)
            self.assertEqual([], log)
            self.assertEqual(T_FEE_BUDGET, await self._reason(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_c3d_parts_that_come_back_give_their_fees_back(self):
        """C3d (plan D3, S8a, S9's falsifier): budget 1 000 000; split 1 (given) 20 000 000 over alice-bob (fee 1020)
        and 30 000 000 over alice-carol (fee 1030); bob and carol refuse every htlc; one attempt. Expected: the payment
        ends after collecting both failures, and the session's fees in flight are 0."""
        self._setup(budget_msat=1_000_000)
        self._given_splits({0: [(self.chan_ab, [20_000_000]), (self.chan_ac, [30_000_000])]})
        self._refuse_slowly('bob', delay=0, forget_before_each_round=False)
        self._refuse_slowly('carol', delay=0, forget_before_each_round=False)

        async def scenario():
            lnaddr, invoice = self._invoice(50_000_000)
            result, log = await self._pay_bounded(invoice, budget=self.budget, attempts=2)
            self.assertIs(False, result)
            self.assertEqual(2, len(log))
            self.assertEqual([(1_000_000, 0)], self.rounds)
            self.assertEqual(0, self.paysession.fee_msat_inflight)
            raise Done()
        await self._run(scenario)

    async def test_c3h_forwarding_keeps_equal_shares(self):
        """C3h (plan D3: forwarding as before): create_routes_for_payment with we_are_forwarding, budget 1 000 000, one
        configuration 90 000 000 over alice-bob and 10 000 000 over alice-carol. Expected: each part searched with
        1 000 000 // 2 = 500 000, in the configuration's order."""
        self._setup()
        conf = SplitConfig()
        conf[(self.chan_ab.channel_id, self.chan_ab.node_id)] = [90_000_000]
        conf[(self.chan_ac.channel_id, self.chan_ac.node_id)] = [10_000_000]
        self.alice.suggest_payment_splits = lambda **kw: [SplitConfigRating(config=conf, rating=0)]
        lnaddr, _invoice = self._invoice(100_000_000)
        paysession = PaySession(
            payment_hash=lnaddr.paymenthash, payment_secret=lnaddr.payment_secret, initial_trampoline_fee_level=0,
            invoice_features=lnaddr.get_features(), r_tags=lnaddr.get_routing_info(),
            min_final_cltv_delta=lnaddr.get_min_final_cltv_delta(), amount_to_pay=100_000_000,
            invoice_pubkey=lnaddr.pubkey.serialize(), uses_trampoline=False)
        budget = PaymentFeeBudget.from_invoice_amount(
            invoice_amount_msat=100_000_000, config=self.alice.config)._replace(fee_msat=1_000_000)
        routes = [r async for r in self.alice.create_routes_for_payment(
            paysession=paysession, amount_msat=100_000_000, budget=budget, we_are_forwarding=True)]
        self.assertEqual(2, len(routes))
        self.assertEqual([(90_000_000, 500_000), (10_000_000, 500_000)], self.searches)

    async def test_c3f_nwc_the_plugins_budget_check_holds(self):
        """C3f (BR-448, check E8): the NWC plugin's pay_invoice (its real code and get_payment_info, on a stub that
        keeps no budget book) pays dave 100 000 000 msat; budget 1 % = 1 000 000 (config). bob takes 850 000 msat
        toward dave, carol 450 000, nothing per amount; carol refuses every htlc of 50 000 000 msat or more. Split 1
        (given): 10 000 000 and 90 000 000, both over alice-carol. Today: each part's share 500 000, carol fails the
        90 000 000, the rest gets 900 000 and goes over bob: 450 000 + 850 000 = 1 300 000 settled > 1 000 000 and the
        plugin's assert fails. Expected now: the rest gets 1 000 000 - 450 000 = 550 000, bob's 850 000 is over it:
        the plugin answers PAYMENT_FAILED — since upstream #11357 only once every htlc of the payment is resolved: the
        10 000 000 part dave holds (30 s) is failed back first, so none is left on the way."""
        graph = copy.deepcopy(SQUARE)
        graph['bob']['channels']['dave'] = [_chan(local_base_fee_msat=850_000, local_fee_rate_millionths=0)]
        graph['carol']['channels']['dave'] = [_chan(local_base_fee_msat=450_000, local_fee_rate_millionths=0)]
        self._setup(graph)
        self.dave.MPP_EXPIRY = 30  # dave holds the part he got for the cell's whole run
        self.alice.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = 10_000
        self.alice.config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT = 0
        self._given_splits({0: [(self.chan_ac, [10_000_000, 90_000_000])]})
        carol = self.graph.workers['carol']
        orig_fwd = carol._maybe_forward_htlc

        async def fwd(*, incoming_chan, htlc, processed_onion):
            if processed_onion.amt_to_forward >= 50_000_000:
                raise OnionRoutingFailure0()
            return await orig_fwd(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        carol._maybe_forward_htlc = fwd

        class Stub:
            pass
        stub = Stub()
        stub.wallet = self.alice.wallet
        stub.logger = self.alice.logger
        stub.add_to_budget = lambda pub, *, msat_requested: [msat_requested, 0]
        stub.remove_from_budget = lambda pub, item: None
        stub._update_budget_item_amount = lambda pub, *, old_budget_item, new_msat: None
        stub.get_error_response = lambda code, message: {'error': {'code': code, 'message': message}}
        stub.get_payment_info = NWCServer.get_payment_info.__get__(stub)

        async def scenario():
            lnaddr, invoice = self._invoice(100_000_000)
            response = await NWCServer.pay_invoice(stub, invoice.lightning_invoice, None, 'client')
            print(f'C3f: response={response} rounds={self.rounds} tried={self.tried}')
            self.assertEqual('PAYMENT_FAILED', response['error']['code'])
            plist = self.alice.get_payments(status=None).get(lnaddr.paymenthash, [])
            active = sorted(h.htlc.amount_msat for h in plist if h.status in ('settled', 'inflight'))
            # upstream #11357: the plugin answers once every htlc of the payment is resolved (dave's held part included)
            self.assertEqual([], active)
            raise Done()
        await self._run(scenario)

    async def test_c3i_the_liquidity_memory_does_not_depend_on_the_budget(self):
        """C3i (BR-483 11:10): the same part paid twice over alice-bob-dave (two invoices; alice-carol frozen), once with a budget of
        5 000 msat, once with 900 000: what alice tells her liquidity memory is the same — (the channels, the amount,
        no failing channel) — for both."""
        self._setup()
        told = []
        orig = self.alice._update_liquidity_hints

        def _update_liquidity_hints(path_finder, route, amount_msat, *, failing_channel=None):
            told.append((tuple(e.short_channel_id for e in route), amount_msat, failing_channel))
            return orig(path_finder, route, amount_msat, failing_channel=failing_channel)
        self.alice._update_liquidity_hints = _update_liquidity_hints
        self._given_splits({i: [(self.chan_ab, [10_000_000])] for i in range(2)})
        self._carol_frozen_from_round(0)

        async def scenario():
            seen = []
            for fee in (5_000, 900_000):
                told.clear()
                lnaddr, invoice = self._invoice(10_000_000)
                budget = PaymentFeeBudget.from_invoice_amount(
                    invoice_amount_msat=10_000_000, config=self.alice.config)._replace(fee_msat=fee)
                result, log = await self._pay_bounded(invoice, budget=budget)
                self.assertIs(True, result)
                for _ in range(100):  # the success is told when the htlc is fulfilled
                    if told:
                        break
                    await asyncio.sleep(0.05)
                seen.append(list(told))
            self.assertEqual(1, len(seen[0]))
            self.assertEqual(seen[0], seen[1])
            raise Done()
        await self._run(scenario)

    # -- the log --

    async def test_c5_giving_up_is_logged_at_info_without_a_traceback(self):
        """C5 (brief item 5): one part over alice-bob (alice-carol frozen), bob refusing, one attempt. Expected: one INFO record
        «pay_to_node: Giving up after 1 attempts» (both patterns the log export keeps: 'pay_to_node', 'Giving up'), and
        no record at ERROR or above. On the base: «Exception in pay_to_node: PaymentFailure('Giving up …')» at ERROR."""
        self._setup()
        self._given_splits({0: [(self.chan_ab, [30_000_000])]})
        self._refuse_slowly('bob', delay=0, forget_before_each_round=False)
        self._carol_frozen_from_round(0)
        logs = self._logs()

        async def scenario():
            lnaddr, invoice = self._invoice(30_000_000)
            result, log = await self._pay_bounded(invoice, attempts=1)
            self.assertIs(False, result)
            self.assertEqual(['pay_to_node: Giving up after 1 attempts'],
                             [m for m in logs.messages() if 'Giving up after' in m and m.startswith('pay_to_node')])
            self.assertEqual([], [m for m in logs.messages(level=logging.ERROR, at_least=True) if 'pay_to_node' in m])
            raise Done()
        await self._run(scenario)

    async def test_c5b_an_unexpected_error_is_still_logged_with_its_traceback(self):
        """C5b (plan D4, the reverse side): the route search of alice raises RuntimeError('boom'). Expected: an ERROR
        record «Exception in pay_to_node: RuntimeError('boom')» with its traceback, and the error reaches the caller."""
        self._setup()

        def boom(**kwargs):
            raise RuntimeError('boom')
        self.alice.create_route_for_single_htlc = boom
        logs = self._logs()

        async def scenario():
            lnaddr, invoice = self._invoice(30_000_000)
            with self.assertRaises(RuntimeError):
                await self.alice.pay_invoice(invoice)
            errors = [r for r in logs.records if r.levelno >= logging.ERROR
                      and r.getMessage() == "Exception in pay_to_node: RuntimeError('boom')"]
            self.assertEqual(1, len(errors))
            self.assertIsNotNone(errors[0].exc_info)
            raise Done()
        await self._run(scenario)


class TestReverseSideOfSharesByAmount(test_lnpeer.TestPeer):
    """C3j, C3k (check E6; review A F3, round 1 R1): what the shares by amount do when a wider share picks a pricier
    path"""

    _run = TestDryDirection._run

    def _setup(self):
        """the graph REVERSE, alice's map of it from gossip; bob -> dave dearer by a liquidity penalty of 1 000 000 in
        alice's hints; alice's one configuration: 90 000 000 over alice-bob, 10 000 000 over alice-carol; her route
        searches recorded (amount, fee budget, the route's channels); the payment's budget 1 000 000"""
        self.graph = graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(REVERSE))
        self.alice, self.dave = alice, dave = graph.workers['alice'], graph.workers['dave']
        dave.features |= LnFeatures.BASIC_MPP_OPT
        for (a, b), chans in graph.channels.items():
            if a < b and 'alice' not in (a, b):
                inject_chan_into_gossipdb(channel_db=alice.channel_db, chanAB=chans[0],
                                          chanBA=graph.channels[(b, a)][0])
        self.chan_ab = chan_ab = graph.channels[('alice', 'bob')][0]
        chan_ac = graph.channels[('alice', 'carol')][0]
        self.scid_bd = scid_bd = graph.channels[('bob', 'dave')][0].short_channel_id
        self.scid_bp = graph.channels[('bob', 'p')][0].short_channel_id
        self.hints = hints = alice.network.path_finder.liquidity_hints
        orig_penalty = hints.penalty

        def penalty(node_from, node_to, channel_id, **kwargs):
            return orig_penalty(node_from, node_to, channel_id, **kwargs) + (1_000_000 if channel_id == scid_bd else 0)
        hints.penalty = penalty
        conf = SplitConfig()
        conf[(chan_ab.channel_id, chan_ab.node_id)] = [90_000_000]
        conf[(chan_ac.channel_id, chan_ac.node_id)] = [10_000_000]
        alice.suggest_payment_splits = lambda **kw: [SplitConfigRating(config=conf, rating=0)]
        self.searches = []
        orig = alice.create_route_for_single_htlc

        def create_route_for_single_htlc(**kwargs):
            route = orig(**kwargs)
            self.searches.append((kwargs['amount_msat'], kwargs['max_fee_msat'],
                                  [e.short_channel_id for e in route]))
            return route
        alice.create_route_for_single_htlc = create_route_for_single_htlc
        self.budget = PaymentFeeBudget.from_invoice_amount(
            invoice_amount_msat=100_000_000, config=alice.config)._replace(fee_msat=1_000_000)

    async def test_c3j_a_part_left_short_by_a_wider_share_the_configuration_again_with_equal_shares(self):
        """C3j (plan D3's reverse side; check E6; review A F3: the second pass with equal shares, the coordinator's
        round 1). Budget 1 000 000; one configuration: 90 000 000 over alice-bob, 10 000 000 over alice-carol. The
        large part has bob -> dave (400 000 msat; the cell adds a liquidity penalty of 1 000 000 to that channel) and
        bob -> p -> dave (700 000, no penalty); the small part has only carol -> dave (450 000). By amount, the large
        part's share is 900 000: it takes bob -> p -> dave; the small one is left 1 000 000 - 700 000 = 300 000 <
        450 000. Then the same configuration with equal shares, 1 000 000 // 2 = 500 000 each: the large part takes
        bob -> dave (700 000 is over 500 000), the small one carol -> dave. Expected: paid; searches
        (90 000 000, 900 000), (10 000 000, 300 000), (90 000 000, 500 000), (10 000 000, 500 000); the large part
        over bob -> p, then over bob -> dave; alice's htlcs of the payment exactly 10 000 000 + 450 000 and
        90 000 000 + 400 000: fees 850 000, within 1 000 000. Without the second pass a round whose every configuration
        fails on the budget ends the payment («Fee budget exceeded»). The second pass is told in one line that the
        owner's log export keeps (review A round 1, R2: it starts with «trying split», one of the export's
        patterns)."""
        self._setup()
        alice, dave, searches = self.alice, self.dave, self.searches
        logs = _LogRecords()
        logging.getLogger('electrum').addHandler(logs)
        self.addCleanup(logging.getLogger('electrum').removeHandler, logs)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(dave, amount_msat=100_000_000, include_routing_hints=False)
            try:
                result, log = await util.wait_for2(alice.pay_invoice(invoice, budget=self.budget), timeout=10)
            except asyncio.TimeoutError:
                result, log = 'hung', None
            htlcs = sorted(h.htlc.amount_msat for h in alice.get_payments(status=None).get(lnaddr.paymenthash, []))
            print(f'C3j: result={result} searches={[(a, f) for a, f, _r in searches]} htlcs={htlcs}')
            self.assertIs(True, result)
            self.assertEqual(PR_PAID, dave.get_payment_status(lnaddr.paymenthash, direction=RECEIVED))
            self.assertEqual([(90_000_000, 900_000), (10_000_000, 300_000), (90_000_000, 500_000), (10_000_000, 500_000)],
                             [(a, f) for a, f, _r in searches])
            # the large part's second hop, first pass then second
            self.assertEqual([self.scid_bp, self.scid_bd], [searches[0][2][1], searches[2][2][1]])
            self.assertEqual([10_450_000, 90_400_000], htlcs)
            self.assertLessEqual(sum(htlcs) - 100_000_000, 1_000_000)
            self.assertEqual(['trying split configuration again with equal shares: a part of 10000000 msat is over its '
                              'share by amount of the fee budget'],
                             [m for m in logs.messages() if 'again with equal shares' in m])
            raise Done()
        await self._run(scenario)

    async def test_c3k_each_pass_undoes_the_in_flight_counts_it_used_for_path_finding(self):
        """C3k (review A round 1, R1: what a pass counted as in flight for path finding is undone after that pass):
        C3j's setup without peers; alice's create_routes_for_payment for her own payment of 100 000 000, consumed
        whole. Before it, one htlc in flight alice -> bob is counted in alice's liquidity hints (as pay_to_route counts
        a real one). The first pass counts the large part's route alice-bob, bob-p, p-dave (3), then the small part
        fails on its share; the second counts alice-bob, bob-dave and alice-carol, carol-dave (4). Expected: C3j's four
        searches, 2 routes, and then an in-flight count over all of alice's hints of 1, the real one (by hand: the
        first pass's counts left over would give 1 + 3 = 4; the first pass undone twice, 0)."""
        self._setup()
        lnaddr, _invoice = self.prepare_invoice(self.dave, amount_msat=100_000_000, include_routing_hints=False)
        paysession = PaySession(
            payment_hash=lnaddr.paymenthash, payment_secret=lnaddr.payment_secret, initial_trampoline_fee_level=0,
            invoice_features=lnaddr.get_features(), r_tags=lnaddr.get_routing_info(),
            min_final_cltv_delta=lnaddr.get_min_final_cltv_delta(), amount_to_pay=100_000_000,
            invoice_pubkey=lnaddr.pubkey.serialize(), uses_trampoline=False)
        self.hints.add_htlc(self.alice.node_keypair.pubkey, self.graph.workers['bob'].node_keypair.pubkey,
                            self.chan_ab.short_channel_id)
        routes = [r async for r in self.alice.create_routes_for_payment(
            paysession=paysession, amount_msat=100_000_000, budget=self.budget, we_are_forwarding=False)]
        inflight = sum(h.num_inflight_htlcs(True) + h.num_inflight_htlcs(False)
                       for h in self.hints._liquidity_hints.values())
        print(f'C3k: searches={[(a, f) for a, f, _r in self.searches]} routes={len(routes)} inflight={inflight}')
        self.assertEqual([(90_000_000, 900_000), (10_000_000, 300_000), (90_000_000, 500_000), (10_000_000, 500_000)],
                         [(a, f) for a, f, _r in self.searches])
        self.assertEqual(2, len(routes))
        self.assertEqual(1, inflight)


def OnionRoutingFailure0():
    """temporary_channel_failure without a channel update (optional since BOLT 4)"""
    return OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=(0).to_bytes(2, 'big'))
