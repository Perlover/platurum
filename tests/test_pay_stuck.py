"""Platurum (BR-790 + BR-789, track pay-stuck): a payment of ours ends — an amount of a few msat, and an answer of our
partner without a reason in it.

The real pay loop of LNWallet with peers in memory (the harness of test_lnpeer.py). bob, alice's partner, can be scripted:
he holds the htlcs of alice and the cell answers them, one by one or several within one commitment, with the bytes it
gives; the messages, the commitments and what alice makes of them are the real code. As in the app, an exception while a
message is handled ends that peer's loop only (here it is written down in self.broken)."""
import asyncio
import copy
import random
from unittest import mock

from electrum import util
from electrum.invoices import PR_FAILED, PR_INFLIGHT, PR_PAID
from electrum.lnonion import OnionFailureCode, OnionRoutingFailure
from electrum.lnutil import LnFeatures, LOCAL, PaymentFailure, RECEIVED
from electrum.mpp_split import SplitConfig, SplitConfigRating
from electrum.util import OldTaskGroup

from . import test_lnpeer, test_bolt12_pay as b12
from .test_pay_own_refusal import SQUARE, Done

A, B, C, D = 20_000_000, 30_000_000, 40_000_000, 60_000_000
T_ON_THE_WAY = 'Nodes on the way could not pass the payment on (a temporary failure). Try again later.'
MAX_DRAWS = 5_000  # many times more than the payments of these cells need


class TooManyDraws(Exception): pass


class TestPayStuck(test_lnpeer.TestPeer):

    # -- the harness --

    def _setup(self):
        self.graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(SQUARE))
        self.alice, self.dave = self.graph.workers['alice'], self.graph.workers['dave']
        self.dave.features |= LnFeatures.BASIC_MPP_OPT
        self.chan_ab = self.graph.channels[('alice', 'bob')][0]
        self.chan_ac = self.graph.channels[('alice', 'carol')][0]
        self.names = {self.chan_ab.short_channel_id: 'ab', self.chan_ac.short_channel_id: 'ac'}
        self.reasons = []  # (payment hash, reason) of alice's payment_failed
        self.broken = []  # the exceptions that ended a peer's loop

        def on_failed(*args):
            if args[-3] is self.alice.wallet:
                self.reasons.append((bytes.fromhex(args[-2]), args[-1]))
        self._on_failed = on_failed  # (callbacks are held weakly)
        util.register_callback(on_failed, ['payment_failed'])
        self.addCleanup(util.unregister_callback, on_failed)
        self.sent = []  # (payment hash, channel, amount to dave) of every part alice added
        orig_pay_to_route = self.alice.pay_to_route

        async def pay_to_route(*, paysession, sent_htlc_info, **kwargs):
            await orig_pay_to_route(paysession=paysession, sent_htlc_info=sent_htlc_info, **kwargs)
            self.sent.append((paysession.payment_hash, self.names[sent_htlc_info.route[0].short_channel_id],
                              sent_htlc_info.amount_receiver_msat))
        self.alice.pay_to_route = pay_to_route
        self.splits = {}  # amount: the split alice makes of it, [(channel, [amounts])]; any other: her own
        orig_splits = self.alice.suggest_payment_splits

        def suggest_payment_splits(*, amount_msat, **kwargs):
            if amount_msat not in self.splits:
                return orig_splits(amount_msat=amount_msat, **kwargs)
            config = SplitConfig()
            for chan, amounts in self.splits[amount_msat]:
                config[(chan.channel_id, chan.node_id)] = list(amounts)
            return [SplitConfigRating(config=config, rating=0)]
        self.alice.suggest_payment_splits = suggest_payment_splits
        self.reported = []  # per revocation of bob that ended htlcs of alice: [(how, htlc id)], as told to her wallet
        orig_revocation = self.chan_ab.receive_revocation

        def receive_revocation(rev):
            self.reported.append([])
            try:
                orig_revocation(rev)
            finally:
                if not self.reported[-1]:
                    self.reported.pop()
        self.chan_ab.receive_revocation = receive_revocation
        for how in ('htlc_failed', 'htlc_fulfilled'):
            self._record_reports(how)
        # a split that does not end becomes an error: every turn of its loop draws once
        orig_gauss, self.draws = random.gauss, 0

        def gauss(mu, sigma):
            self.draws += 1
            if self.draws > MAX_DRAWS:
                raise TooManyDraws()
            return orig_gauss(mu, sigma)
        patcher = mock.patch.object(random, 'gauss', gauss)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.holding, self.held = set(), []
        self._script('bob')
        self._script('carol')

    def _record_reports(self, how: str):
        orig = getattr(self.alice, how)

        def report(chan, payment_hash, htlc_id, *args, **kwargs):
            if chan is self.chan_ab and self.reported:
                self.reported[-1].append((how, htlc_id))
            return orig(chan, payment_hash, htlc_id, *args, **kwargs)
        setattr(self.alice, how, report)

    def _script(self, name: str):
        """while `name` is in self.holding, that node keeps every htlc of alice's in self.held, for the cell to answer"""
        node, peer = self.graph.workers[name], self.graph.peers[(name, 'alice')]
        orig_update, orig_check = node.update_or_create_mpp_with_received_htlc, peer._check_unfulfilled_htlc

        def update(*, payment_key, **kwargs):
            if payment_key != 'scripted':
                orig_update(payment_key=payment_key, **kwargs)

        def check(*, chan, htlc, processed_onion, outer_onion_payment_secret=None):
            if name not in self.holding:
                return orig_check(chan=chan, htlc=htlc, processed_onion=processed_onion,
                                  outer_onion_payment_secret=outer_onion_payment_secret)
            self.held.append(dict(peer=peer, chan=chan, htlc=htlc, amount=processed_onion.amt_to_forward,
                                  onion_hex=chan.unfulfilled_htlcs[htlc.htlc_id]))
            return 'scripted'
        node.update_or_create_mpp_with_received_htlc = update
        peer._check_unfulfilled_htlc = check

    def _of(self, amount: int) -> dict:
        """the last htlc held that brings `amount` to dave"""
        return [e for e in self.held if e['amount'] == amount][-1]

    def _answer(self, *answers):
        """[(entry, what)] of one partner's htlcs, answered within one commitment. what: b'...' — the reason as it is;
        a code — a failure alice can read; 'fulfill' — dave's preimage"""
        peer, chan = answers[0][0]['peer'], answers[0][0]['chan']
        with mock.patch.object(peer, 'maybe_send_commitment', lambda chan: False):
            for entry, what in answers:
                htlc = entry['htlc']
                if what == 'fulfill':
                    peer._fulfill_htlc(chan, htlc.htlc_id, self.dave.get_preimage(htlc.payment_hash))
                    continue
                if not isinstance(what, bytes):
                    what = OnionRoutingFailure(code=what, data=bytes(2)).to_wire_msg(
                        peer._parse_onion_packet(entry['onion_hex']), peer.privkey, peer.network.get_local_height())
                peer.fail_htlc(chan=chan, htlc_id=htlc.htlc_id, error_bytes=what)
        peer.maybe_send_commitment(chan)

    async def _until(self, predicate, *, seconds: float = 5) -> bool:
        for _ in range(int(seconds * 100)):
            if predicate():
                return True
            await asyncio.sleep(0.01)
        return False

    async def _pay(self, invoice):
        """what pay_invoice returned; 'hung' when it has not within 8 s; 'endless split'"""
        self.draws = 0
        try:
            return (await util.wait_for2(self.alice.pay_invoice(invoice), timeout=8))[0]
        except asyncio.TimeoutError:
            return 'hung'
        except TooManyDraws:
            return 'endless split'

    def _invoice(self, amount: int):
        lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
        return lnaddr.paymenthash, invoice

    def _sent(self, payment_hash) -> list:
        return [(chan, amount) for h, chan, amount in self.sent if h == payment_hash]

    def _reasons(self, payment_hash) -> list:
        return [reason for h, reason in self.reasons if h == payment_hash]

    def _slots_and_money_free(self) -> tuple:
        """alice's htlcs not irrevocably removed, her live pay sessions, the invoices she takes for being on the way"""
        return (sum(len(list(chan.hm.get_all_not_irrevocably_removed_htlcs(htlc_proposer=LOCAL)))
                    for chan in (self.chan_ab, self.chan_ac)),
                len(self.alice._paysessions), len(self.alice.inflight_payments))

    async def _run(self, scenario):
        async def message_loop(peer):
            try:
                await peer._message_loop()
            except Exception as e:
                self.broken.append(repr(e))

        async def f():
            async with OldTaskGroup() as group:
                for peer in self.graph.peers.values():
                    await group.spawn(message_loop(peer))
                    await group.spawn(peer.htlc_switch())
                for peer in self.graph.peers.values():
                    await peer.initialized
                await group.spawn(scenario())
        with self.assertRaises(Done):
            await f()

    async def _dave_got(self, payment_hash) -> bool:
        return await self._until(
            lambda: self.dave.get_payment_status(payment_hash, direction=RECEIVED) == PR_PAID)

    # -- an amount of a few msat --

    async def test_m1_an_invoice_of_a_few_msat_is_paid(self):
        """alice has two channels, neither to dave, each with 5 BTC of hers; the invoices are of 1, 2, 3 and 4 msat, and
        can be paid in parts. Expected: each is paid, in one part of the whole amount."""
        self._setup()

        async def scenario():
            for amount in (1, 2, 3, 4):
                with self.subTest(amount=amount):
                    h, invoice = self._invoice(amount)
                    self.assertTrue(invoice.lightning_invoice and self.alice.can_pay_invoice(invoice))
                    self.assertIs(True, await self._pay(invoice))
                    self.assertTrue(await self._dave_got(h))
                    self.assertEqual([amount], [a for _chan, a in self._sent(h)])
            raise Done()
        await self._run(scenario)

    # -- an answer without a reason --

    async def test_e1_the_only_part_comes_back_without_a_reason_and_the_invoice_is_paid_again(self):
        """bob fails the only htlc with a reason of 0 bytes. Expected: the payment ends as failed, in the words of a node on
        the way; nothing of it is left; the invoice can be paid at once, over the same channel and connection, and is."""
        self._setup()
        self.chan_ac.set_frozen_for_sending(True)
        self.holding = {'bob'}

        async def scenario():
            h, invoice = self._invoice(A)
            task = asyncio.ensure_future(self._pay(invoice))
            self.assertTrue(await self._until(lambda: self.held))
            self._answer((self._of(A), b''))
            self.assertIs(False, await task)
            self.assertEqual([T_ON_THE_WAY], self._reasons(h))
            self.assertEqual(PR_FAILED, self.alice.get_invoice_status(invoice))
            self.assertEqual((0, 0, 0), self._slots_and_money_free())
            self.assertEqual([[('htlc_failed', 0)]], self.reported)
            self.holding = set()
            self.assertIs(True, await self._pay(invoice))
            self.assertTrue(await self._dave_got(h))
            self.assertEqual([('ab', A), ('ab', A)], self._sent(h))
            self.assertEqual([], self.broken)
            raise Done()
        await self._run(scenario)

    async def test_e2_one_part_without_a_reason_while_the_other_is_held(self):
        """Two parts, A over bob and B over carol. bob fails his without a reason, carol holds hers. Expected: the payment
        has failed, but the invoice stays on the way with that reason and cannot be paid again; once carol gives B back
        it can, and is paid."""
        self._setup()
        self.splits = {A + B: [(self.chan_ab, [A]), (self.chan_ac, [B])]}
        self.holding = {'bob', 'carol'}

        async def scenario():
            h, invoice = self._invoice(A + B)
            task = asyncio.ensure_future(self._pay(invoice))
            self.assertTrue(await self._until(lambda: len(self.held) == 2))
            self._answer((self._of(A), b''))
            self.assertIs(False, await task)
            self.assertEqual(PR_INFLIGHT, self.alice.get_invoice_status(invoice))
            self.assertEqual(T_ON_THE_WAY, self.alice.held_payment_failure(h))
            with self.assertRaises(PaymentFailure):
                await self.alice.pay_invoice(invoice)
            self.assertEqual(2, len(self._sent(h)))
            self._answer((self._of(B), OnionFailureCode.TEMPORARY_CHANNEL_FAILURE))
            self.assertTrue(await self._until(lambda: self.alice.get_invoice_status(invoice) == PR_FAILED))
            self.assertEqual((0, 0, 0), self._slots_and_money_free())
            self.assertEqual([T_ON_THE_WAY], self._reasons(h))
            self.holding = set()
            self.alice.network.path_finder.reset_liquidity_hints()  # (carol's answer was about liquidity)
            self.assertIs(True, await self._pay(invoice))
            self.assertTrue(await self._dave_got(h))
            self.assertEqual(4, len(self._sent(h)))
            self.assertEqual([], self.broken)
            raise Done()
        await self._run(scenario)

    async def test_e3_one_revocation_ends_htlcs_of_four_payments(self):
        """All over bob: a payment in two parts, A and B, and three of one part, C, D and 2 * D. One revocation ends them
        all: A without a reason, B and C with one alice can read, D fulfilled, 2 * D without a reason. Expected: alice's
        wallet is told of all five; D is paid, the others have failed (C is not sent again: no way is left for it);
        nothing is on the way; those are paid then, over the same connection, and dave gets every invoice once."""
        self._setup()
        self.chan_ac.set_frozen_for_sending(True)
        self.splits = {A + B: [(self.chan_ab, [A, B])], **{x: [(self.chan_ab, [x])] for x in (C, D, 2 * D)}}
        self.holding = {'bob'}

        async def scenario():
            invoices, tasks = {}, {}
            for i, amount in enumerate((A + B, C, D, 2 * D)):  # one after the other: the htlc ids are 0 to 4
                invoices[amount] = self._invoice(amount)
                tasks[amount] = asyncio.ensure_future(self._pay(invoices[amount][1]))
                self.assertTrue(await self._until(lambda: len(self.held) == i + 2))
            unreadable, readable = b'', OnionFailureCode.PERMANENT_CHANNEL_FAILURE
            self._answer((self._of(A), unreadable), (self._of(B), readable), (self._of(C), readable),
                         (self._of(D), 'fulfill'), (self._of(2 * D), unreadable))
            self.assertEqual({A + B: False, C: False, D: True, 2 * D: False},
                             {amount: await task for amount, task in tasks.items()})
            self.assertEqual([[('htlc_fulfilled', 3), ('htlc_failed', 0), ('htlc_failed', 1), ('htlc_failed', 2),
                               ('htlc_failed', 4)]], self.reported)
            self.assertEqual({A + B: PR_FAILED, C: PR_FAILED, D: PR_PAID, 2 * D: PR_FAILED},
                             {amount: self.alice.get_invoice_status(inv) for amount, (_h, inv) in invoices.items()})
            self.assertEqual((0, 0, 0), self._slots_and_money_free())
            for amount in (A + B, 2 * D):
                self.assertEqual([T_ON_THE_WAY], self._reasons(invoices[amount][0]))
            self.assertEqual(5, len(self.sent))
            self.holding = set()
            self.alice.network.path_finder.clear_blacklist()  # (what bob said about his channel to dave)
            for amount in (A + B, C, 2 * D):
                h, invoice = invoices[amount]
                self.assertIs(True, await self._pay(invoice))
                self.assertTrue(await self._dave_got(h))
                self.assertEqual(2 * amount, sum(a for _chan, a in self._sent(h)))  # once back, once at dave
            with self.assertRaises(PaymentFailure):
                await self.alice.pay_invoice(invoices[D][1])  # paid already
            self.assertEqual([('ab', D)], self._sent(invoices[D][0]))
            self.assertEqual([], self.broken)
            raise Done()
        await self._run(scenario)

    async def test_e4_one_part_fulfilled_and_the_other_without_a_reason_in_one_revocation(self):
        """Two parts over bob: he passes dave's preimage for B and fails A without a reason, in one commitment. Expected:
        the payment has succeeded, nothing more is sent, nothing is left on the way."""
        self._setup()
        self.chan_ac.set_frozen_for_sending(True)
        self.splits = {A + B: [(self.chan_ab, [A, B])]}
        self.holding = {'bob'}

        async def scenario():
            h, invoice = self._invoice(A + B)
            task = asyncio.ensure_future(self._pay(invoice))
            self.assertTrue(await self._until(lambda: len(self.held) == 2))
            self._answer((self._of(A), b''), (self._of(B), 'fulfill'))
            self.assertIs(True, await task)
            self.assertEqual([[('htlc_fulfilled', 1), ('htlc_failed', 0)]], self.reported)
            self.assertEqual(PR_PAID, self.alice.get_invoice_status(invoice))
            self.assertEqual((0, 0, 0), self._slots_and_money_free())
            self.assertEqual([], self._reasons(h))
            self.assertEqual([('ab', A), ('ab', B)], self._sent(h))
            self.assertEqual([], self.broken)
            raise Done()
        await self._run(scenario)

    async def test_e5_a_restart_between_the_answer_and_its_revocation(self):
        """bob's answer without a reason has reached alice, his revocation has not; then the app restarts (the cell drops
        what is kept in memory only, and marks what is on the way as LNWallet does at start). Expected: the invoice is on
        the way as long as the htlc is, and no longer; then it is paid."""
        self._setup()
        self.chan_ac.set_frozen_for_sending(True)
        self.holding = {'bob'}

        async def scenario():
            h, invoice = self._invoice(A)
            task = asyncio.ensure_future(self._pay(invoice))
            self.assertTrue(await self._until(lambda: self.held))
            bob = self.graph.peers[('bob', 'alice')]
            with mock.patch.object(bob, 'maybe_send_commitment', lambda chan: False):
                bob.fail_htlc(chan=self.held[0]['chan'], htlc_id=0, error_bytes=b'')
                self.assertTrue(await self._until(lambda: self.chan_ab._receive_fail_reasons))
                self.assertEqual({0: (b'', None)}, self.chan_ab._receive_fail_reasons)
                task.cancel()
                await asyncio.sleep(0)
                self.chan_ab._receive_fail_reasons.clear()
                self.alice._paysessions.clear()
                self.alice.sent_htlcs_info.clear()
                self.alice._payment_failure_reasons.clear()
                self.alice.inflight_payments.clear()
                for payment_hash in self.alice.get_payments_with_unresolved_sent_htlcs():
                    self.alice.set_invoice_status(payment_hash.hex(), PR_INFLIGHT)
                self.assertEqual(PR_INFLIGHT, self.alice.get_invoice_status(invoice))
            bob.maybe_send_commitment(self.held[0]['chan'])
            self.assertTrue(await self._until(lambda: not self.alice.has_unresolved_sent_htlcs(h)))
            self.assertNotEqual(PR_INFLIGHT, self.alice.get_invoice_status(invoice))
            self.assertEqual((0, 0, 0), self._slots_and_money_free())
            self.holding = set()
            self.assertIs(True, await self._pay(invoice))
            self.assertTrue(await self._dave_got(h))
            self.assertEqual([], self.broken)
            raise Done()
        await self._run(scenario)

    async def test_e6_a_part_comes_back_without_a_reason_after_the_payment_has_ended(self):
        """Two parts, A over bob and B over carol. bob's answer (nobody can read it) ends the payment while carol holds B;
        then carol fails B with a reason of 0 bytes. Expected: on the way until then; then failed, in the words the payment
        ended with, told once; nothing of it is left; the invoice can be paid again, and is."""
        self._setup()
        self.splits = {A + B: [(self.chan_ab, [A]), (self.chan_ac, [B])]}
        self.holding = {'bob', 'carol'}

        async def scenario():
            h, invoice = self._invoice(A + B)
            task = asyncio.ensure_future(self._pay(invoice))
            self.assertTrue(await self._until(lambda: len(self.held) == 2))
            self._answer((self._of(A), bytes(292)))
            self.assertIs(False, await task)
            self.assertEqual(PR_INFLIGHT, self.alice.get_invoice_status(invoice))
            self.assertEqual([], self._reasons(h))
            self._answer((self._of(B), b''))
            self.assertTrue(await self._until(lambda: not self.alice.has_unresolved_sent_htlcs(h)))
            self.assertTrue(await self._until(lambda: self.alice.get_invoice_status(invoice) == PR_FAILED))
            self.assertEqual([T_ON_THE_WAY], self._reasons(h))
            self.assertEqual((0, 0, 0), self._slots_and_money_free())
            self.assertEqual([], self.broken)
            self.holding = set()
            self.assertIs(True, await self._pay(invoice))
            self.assertTrue(await self._dave_got(h))
            self.assertEqual(4, len(self._sent(h)))
            raise Done()
        await self._run(scenario)


# the harness of test_bolt12_pay.py, without its cells
_Bolt12Kit = type('_Bolt12Kit', (test_lnpeer.TestPeer,), {
    name: f for name, f in vars(b12.TestBolt12Payment).items() if not name.startswith(('test', '__'))})


class TestPayStuckBlinded(_Bolt12Kit):

    async def test_b1_no_reason_from_the_introduction_node_takes_the_next_path(self):
        """A BOLT12 invoice with two paths of two nodes from ip, alice's partner. ip fails the htlc of the first path with a
        reason of 0 bytes. Expected (as with an answer nobody can read, test_bolt12_pay r2): paid over the second path,
        with one invoice."""
        self._setup(b12.DIRECT)
        self._fake_requests()
        self.invoices = [self.invoice([b12.blinded_path(self.ip, b12.payinfo()),
                                       b12.blinded_path(self.ip, b12.payinfo(base=10))])]
        self.fail_raw = lambda entry: entry['peer'].fail_htlc(
            chan=entry['chan'], htlc_id=entry['htlc'].htlc_id, error_bytes=b'')
        self._answers(('fail_raw',), ('fulfill',))

        async def scenario():
            try:
                self.result = await util.wait_for2(self.offer_pay(), timeout=8)
            except asyncio.TimeoutError:
                self.result = ('hung',)
            except PaymentFailure as e:
                self.result = (repr(e),)
            raise b12.Done()
        await self._run(scenario)
        self.assertIs(True, self.result[0])
        self.assertEqual([0, 1], self.sent_paths())
        self.assertEqual(1, self.requests)

    async def test_b2_no_reason_from_our_partner_before_the_introduction_node_takes_the_next_path(self):
        """The same invoice, ip behind alice's partner x. x fails the first htlc with a reason of 0 bytes, and passes the
        second one on. Nobody can tell where such an answer comes from. Expected (as with an answer nobody can read): paid
        over the second path, with one invoice."""
        self._setup(b12.VIA_X)
        self._fake_requests()
        self.invoices = [self.invoice([b12.blinded_path(self.ip, b12.payinfo()),
                                       b12.blinded_path(self.ip, b12.payinfo(base=10))])]
        self._answers(('fulfill',))
        x, peer = self.graph.workers['x'], self.graph.peers[('x', 'alice')]
        orig_forward, orig_fail, answered = x._maybe_forward_htlc, peer.fail_htlc, []

        async def forward(**kwargs):
            if not answered:
                raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_NODE_FAILURE, data=b'')
            return await orig_forward(**kwargs)

        def fail_htlc(*, chan, htlc_id, error_bytes):
            answered.append(htlc_id)
            orig_fail(chan=chan, htlc_id=htlc_id, error_bytes=b'')
        x._maybe_forward_htlc, peer.fail_htlc = forward, fail_htlc

        async def scenario():
            try:
                self.result = await util.wait_for2(self.offer_pay(), timeout=8)
            except asyncio.TimeoutError:
                self.result = ('hung',)
            except PaymentFailure as e:
                self.result = (repr(e),)
            raise b12.Done()
        await self._run(scenario)
        self.assertEqual([0], answered)
        self.assertIs(True, self.result[0])
        self.assertEqual([0, 1], self.sent_paths())
        self.assertEqual(1, self.requests)
