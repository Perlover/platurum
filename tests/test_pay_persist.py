"""Platurum (BR-780 + BR-734, track pay-persist): an own Lightning payment does not give up while the recipient still
holds parts of it, nor because the connection to our partner was down.

The rule: the recipient gave a part back by its own time (MPP_TIMEOUT). Nothing else of ours comes back within a short
wait and something is still in flight: what came back is to be sent again, first by the way that carried it, all or
nothing with the rest. Everything came back, or the payment is 300 s old: the end, as before. Every cell checks, for every
part alice sends, that her htlcs not irrevocably removed and those claimed (read from the channels, not from the session) never
are more than the invoice's amount.

The real pay loop of LNWallet with peers in memory (the harness of test_lnpeer.py). dave, the recipient, is scripted: he
holds every part he gets, and the cell gives one back (with a code) or claims it, one by one or all at once, whenever it
wants; the htlcs, their commitments and alice's reading of the answers are the real code. The age of a payment is set
by moving the session's start_time back (no cell waits for real minutes); the constants are the production ones, but for
the short wait after a part came back, where a cell says so."""
import asyncio
import copy
import inspect
import time
from types import SimpleNamespace

from electrum.commands import Commands
from electrum.lnchannel import PeerState
from electrum.lnmsg import encode_msg
from electrum.lnonion import OnionFailureCode, OnionRoutingFailure
from electrum.invoices import PR_INFLIGHT, PR_PAID, PR_FAILED
from electrum.lnrouter import PathEdge
from electrum.lnutil import LnFeatures, LOCAL, SENT, HtlcLog, NoPathFound, PaymentFailure, PaymentFeeBudget
from electrum.lnworker import LNWallet
from electrum.mpp_split import SplitConfig, SplitConfigRating
from electrum.util import OldTaskGroup
from electrum import util

from . import test_lnpeer, test_bolt12_pay as b12
from .lnhelpers import PeerInTests, transport_pair
from .test_lnpeer import inject_chan_into_gossipdb
from .test_pay_own_refusal import SQUARE, Done

A, B, R = 20_000_000, 30_000_000, 10_000_000
TOTAL = A + B + R
T_RELEASED = 'The recipient did not receive the whole amount in time and returned the parts.'


def on_the_way_or_taken(worker, payment_hash) -> int:
    """what the htlcs worker sent for payment_hash bring to the recipient, those claimed and those not irrevocably removed,
    read from its channels"""
    total = 0
    for chan in worker.channels.values():
        unresolved = {x.htlc_id for x in chan.hm.get_all_not_irrevocably_removed_htlcs(htlc_proposer=LOCAL)}
        for (h, scid, htlc_id), shi in worker.sent_htlcs_info.items():
            if h == payment_hash and scid == chan.short_channel_id and (
                    htlc_id in unresolved or htlc_id in chan.hm.log[LOCAL]['settles']):
                total += shi.amount_receiver_msat
    return total


class TestPayPersist(test_lnpeer.TestPeer):

    def _setup(self):
        self.graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(SQUARE))
        self.alice, self.dave = self.graph.workers['alice'], self.graph.workers['dave']
        self.dave.features |= LnFeatures.BASIC_MPP_OPT
        self.alice.PARTS_BACK_WAIT = 0.5  # (the product's constant, see K1)
        self.chan_ab = self.graph.channels[('alice', 'bob')][0]
        self.chan_ac = self.graph.channels[('alice', 'carol')][0]
        self.names = {self.chan_ab.short_channel_id: 'ab', self.chan_ac.short_channel_id: 'ac'}
        self.reasons = []

        def on_failed(*args):
            if args[-3] is self.alice.wallet:
                self.reasons.append(args[-1])
        self._on_failed = on_failed  # (callbacks are held weakly)
        util.register_callback(on_failed, ['payment_failed'])
        self.addCleanup(util.unregister_callback, on_failed)
        self.sent, self.session = [], None  # sent: (channel, amount to dave) of every part alice added
        self.tried = []  # the same of every part she tried, with 'added' or her own refusal
        self.on_refused = None  # called when she refused one herself
        self.before_try = {}  # i: called before her i-th try (from 0)
        self.peak = 0  # the most that was ever on its way to dave or taken by him, by the channels
        self.violations = []  # (the part added, what was on its way or taken then, the invoice's amount): see _run
        orig_pay_to_route = self.alice.pay_to_route

        async def pay_to_route(*, paysession, sent_htlc_info, **kwargs):
            shi = sent_htlc_info
            what = (self.names[shi.route[0].short_channel_id], shi.amount_receiver_msat)
            if len(self.tried) in self.before_try:
                self.before_try[len(self.tried)]()
            try:
                await orig_pay_to_route(paysession=paysession, sent_htlc_info=shi, **kwargs)
            except PaymentFailure as e:
                self.tried.append((*what, str(e)))
                if self.on_refused is not None:
                    self.on_refused()
                raise
            self.tried.append((*what, 'added'))
            self.sent.append(what)
            total = on_the_way_or_taken(self.alice, paysession.payment_hash)
            self.peak = max(self.peak, total)
            if total > paysession.amount_to_pay:
                self.violations.append((what, total, paysession.amount_to_pay))
        self.alice.pay_to_route = pay_to_route
        orig_routes = self.alice.create_routes_for_payment

        self.rounds = []  # (amount, fee budget) of every search alice makes

        def create_routes_for_payment(**kwargs):
            self.session = kwargs['paysession']
            self.rounds.append((kwargs['amount_msat'], kwargs['budget'].fee_msat))
            return orig_routes(**kwargs)
        self.alice.create_routes_for_payment = create_routes_for_payment
        # her splits: the whole amount as given, the rest R alone over alice-bob, anything else her own
        self.first_split = None
        self.rest = R
        self.splits = []
        orig_splits = self.alice.suggest_payment_splits

        def suggest_payment_splits(*, amount_msat, **kwargs):
            self.splits.append(amount_msat)
            self.alice.network.path_finder.reset_liquidity_hints()  # the same nodes are asked again
            given = self.first_split if len(self.splits) == 1 else (
                [(self.chan_ab, [amount_msat])] if amount_msat == self.rest else None)
            if given is None:
                return orig_splits(amount_msat=amount_msat, **kwargs)
            config = SplitConfig()
            for chan, amounts in given:
                config[(chan.channel_id, chan.node_id)] = list(amounts)
            return [SplitConfigRating(config=config, rating=0)]
        self.alice.suggest_payment_splits = suggest_payment_splits
        self.at_dave = self._script('dave')

    def _script(self, name: str) -> list:
        """node `name` holds every htlc it gets, for the cell to fail or claim; returns the list they are put in:
        dict(peer, chan, htlc, amount, onion_hex, back)"""
        got, node = [], self.graph.workers[name]
        orig_update = node.update_or_create_mpp_with_received_htlc

        def update(*, payment_key, **kwargs):
            if payment_key != 'scripted':
                orig_update(payment_key=payment_key, **kwargs)
        node.update_or_create_mpp_with_received_htlc = update
        for (a, _b), peer in self.graph.peers.items():
            if a == name:
                def check(*, chan, htlc, processed_onion, outer_onion_payment_secret=None, peer=peer):
                    got.append(dict(peer=peer, chan=chan, htlc=htlc, amount=htlc.amount_msat, back=False,
                                    onion_hex=chan.unfulfilled_htlcs[htlc.htlc_id]))
                    return 'scripted'
                peer._check_unfulfilled_htlc = check
        return got

    def _give_back(self, entry, code=OnionFailureCode.MPP_TIMEOUT):
        peer = entry['peer']
        entry['back'] = True
        peer.fail_htlc(chan=entry['chan'], htlc_id=entry['htlc'].htlc_id, error_bytes=OnionRoutingFailure(
            code=code, data=b'').to_wire_msg(
                peer._parse_onion_packet(entry['onion_hex']), peer.privkey, peer.network.get_local_height()))

    def _claim(self, entry):
        entry['peer']._fulfill_htlc(entry['chan'], entry['htlc'].htlc_id, self.dave.get_preimage(entry['htlc'].payment_hash))

    def _unresolved(self, payment_hash) -> list:
        """the amounts to dave of alice's htlcs not irrevocably removed, read from her channels"""
        return [self.alice.sent_htlcs_info[(htlc.payment_hash, chan.short_channel_id, htlc.htlc_id)].amount_receiver_msat
                for chan in (self.chan_ab, self.chan_ac)
                for htlc in chan.hm.get_all_not_irrevocably_removed_htlcs(htlc_proposer=LOCAL)
                if htlc.payment_hash == payment_hash]

    def _of(self, amount: int) -> dict:
        """the first part of that amount dave got"""
        return next(e for e in self.at_dave if e['amount'] == amount)

    def _held(self) -> list:
        return [e for e in self.at_dave if not e['back']]

    def _nobody_passes_on(self, amount: int, while_: asyncio.Event):
        """neither bob nor carol can forward an htlc of that amount until the event is set (a temporary channel failure,
        after 0.1 s). Both: a split of one part is routed over all of alice's channels"""
        self.refused = 0

        def refuses(node):
            orig = node._maybe_forward_htlc

            async def fwd(*, incoming_chan, htlc, processed_onion):
                if processed_onion.amt_to_forward == amount and not while_.is_set():
                    self.refused += 1
                    await asyncio.sleep(0.1)
                    raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=bytes(2))
                return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
            node._maybe_forward_htlc = fwd
        refuses(self.graph.workers['bob'])
        refuses(self.graph.workers['carol'])

    def _age(self, seconds: float):
        self.session.start_time = time.time() - seconds

    async def _until(self, predicate, what: str, *, seconds: float = 5) -> bool:
        deadline = time.monotonic() + seconds
        while not predicate():
            if time.monotonic() > deadline:
                print(f'not reached: {what}')
                return False
            await asyncio.sleep(0.01)
        return True

    async def _pay(self, invoice, **kwargs):
        try:
            return await util.wait_for2(self.alice.pay_invoice(invoice, **kwargs), timeout=15)
        except asyncio.TimeoutError:
            return 'hung', None

    async def _start_peers(self, group, pairs):
        for ab in pairs:
            peer = self.graph.peers[ab]
            self.loops[ab] = [await group.spawn(peer._message_loop()), await group.spawn(peer.htlc_switch())]

    async def _run(self, scenario):
        self.loops = {}

        async def f():
            async with OldTaskGroup() as group:
                self.group = group
                await self._start_peers(group, list(self.graph.peers))
                for peer in self.graph.peers.values():
                    await peer.initialized
                await group.spawn(scenario())
        with self.assertRaises(Done):
            await f()
        # (here, not where alice sends: an error raised in her task is lost in a cell that does not wait for it)
        self.assertEqual([], self.violations)

    async def _reconnect_alice_and_bob(self):
        """the connection between alice and bob goes down and comes up again: new transports, new peers, the channel
        reestablished"""
        pairs = [('alice', 'bob'), ('bob', 'alice')]
        for ab in pairs:
            for task in self.loops[ab]:
                task.cancel()
            self.graph.peers[ab].close_and_cleanup()
        workers = [self.graph.workers[ab[0]] for ab in pairs]
        transports = transport_pair(workers[0].node_keypair, workers[1].node_keypair, 'alice2', 'bob2')
        for ab, w, other, t in zip(pairs, workers, reversed(workers), transports):
            peer = PeerInTests(w, other.node_keypair.pubkey, t)
            self.graph.peers[ab] = w.lnpeermgr._peers[peer.pubkey] = peer
        await self._start_peers(self.group, pairs)
        await asyncio.gather(*(self.graph.peers[ab].reestablish_channel(self.graph.channels[ab][0]) for ab in pairs))

    async def test_f780_one_part_given_back_while_the_others_are_held_the_payment_goes_on(self):
        """F780 (BR-780, acceptance 1): 60 000 000 msat: A 20 000 000 over alice-carol and B 30 000 000 over alice-bob
        reach dave, who holds them; neither bob nor carol can pass the rest R, 10 000 000, on. At the payment's age of 121 s dave
        gives back A alone (MPP_TIMEOUT); 0.7 s later they can pass R on. Expected: A goes again over alice-carol, R
        goes too; once dave holds 60 000 000 again he claims all: paid, exactly 60 000 000."""
        self._setup()
        self.first_split = [(self.chan_ac, [A]), (self.chan_ab, [B, R])]
        route_open = asyncio.Event()
        self._nobody_passes_on(R, route_open)

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=A + B + R, include_routing_hints=True)
            pay = asyncio.ensure_future(self._pay(invoice))
            await self._until(lambda: len(self.at_dave) == 2 and self.refused >= 2, 'A and B held, R refused twice')
            self._age(121)
            self._give_back(next(e for e in self.at_dave if e['amount'] == A))
            await asyncio.sleep(0.7)
            route_open.set()
            whole = await self._until(lambda: sum(e['amount'] for e in self._held()) == A + B + R, 'the whole at dave')
            held = sorted(e['amount'] for e in self._held())
            for e in self._held() if whole else ():
                self._claim(e)
            result, _log = await pay
            print(f'F780: result={result} sent={self.sent} held={held} reasons={self.reasons}')
            self.assertIs(True, result)
            self.assertEqual([R, A, B], held)
            self.assertEqual(TOTAL, self.peak)
            self.assertEqual(('ac', A), next(s for s in self.sent[3:] if s[1] != R))
            raise Done()
        await self._run(scenario)

    async def test_f780s_the_whole_set_given_back_at_once_ends_the_payment_as_before(self):
        """F780s (BR-780, acceptance 4): A and B as above, at the age of 121 s dave gives both back at once, while R is
        still refused on the way. Expected: the payment ends, nothing of it unresolved, nothing sent to dave again, and the
        reason told is that the recipient returned the parts."""
        self._setup()
        self.first_split = [(self.chan_ac, [A]), (self.chan_ab, [B, R])]
        self._nobody_passes_on(R, asyncio.Event())

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=A + B + R, include_routing_hints=True)
            pay = asyncio.ensure_future(self._pay(invoice))
            await self._until(lambda: len(self.at_dave) == 2 and self.refused >= 2, 'A and B held, R refused twice')
            self._age(121)
            for e in self._held():
                self._give_back(e)
            result, _log = await pay
            await self._until(lambda: not self.alice.has_unresolved_sent_htlcs(lnaddr.paymenthash), 'all resolved')
            await self._until(lambda: self.reasons, 'a reason told')
            print(f'F780s: result={result} sent={self.sent} at dave={len(self.at_dave)} reasons={self.reasons}')
            self.assertIs(False, result)
            self.assertEqual(2, len(self.at_dave))
            self.assertEqual([T_RELEASED], self.reasons)
            raise Done()
        await self._run(scenario)

    async def _f734(self, name: str, *, reconnect: bool, age: float = 125):
        self._setup()
        self.first_split = [(self.chan_ab, [B])]
        self.chan_ac.set_frozen_for_sending(True)  # (a split of one part is routed over all of alice's channels)
        bob = self.graph.workers['bob']
        orig = bob._maybe_forward_htlc
        self.bob_got, bob_answers = 0, asyncio.Event()

        async def fwd(*, incoming_chan, htlc, processed_onion):
            self.bob_got += 1
            if self.bob_got == 1:
                await bob_answers.wait()
                raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=bytes(2))
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        bob._maybe_forward_htlc = fwd
        out = {}

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=B, include_routing_hints=True)
            pay = asyncio.ensure_future(self._pay(invoice))
            await self._until(lambda: self.bob_got == 1, 'the part at bob')
            if reconnect:
                await self._reconnect_alice_and_bob()
            self._age(age)
            bob_answers.set()
            if await self._until(lambda: self._held() or pay.done(), 'a part at dave, or the end') and not pay.done():
                for e in self._held():
                    self._claim(e)
            out['result'], log = await pay
            print(f'{name}: result={out["result"]} attempts={len(log or [])} sent={self.sent}')
            raise Done()
        await self._run(scenario)
        return out['result']

    async def test_f734_an_answer_late_because_the_connection_was_down_does_not_end_the_payment(self):
        """F734 (BR-734, acceptance 2): one part of 30 000 000 at bob; the connection between alice and bob goes down and
        comes up again; bob's answer to that part (a temporary channel failure) comes at the payment's age of 125 s.
        Expected: the payment goes on, the second attempt reaches dave: paid."""
        self.assertIs(True, await self._f734('F734', reconnect=True))

    async def test_f734l_an_answer_as_late_over_a_live_connection_ends_the_payment_as_before(self):
        """F734l (BR-734, acceptance 2, the other half): as F734, the connection up all the time. Expected: the limit of
        120 s holds, the payment gives up after its one attempt."""
        self.assertIs(False, await self._f734('F734l', reconnect=False))

    async def test_f734b_the_partner_was_missing_already_when_the_wait_began(self):
        """F734b (plan D4 «or it was not there», review B 2, its Z7): B is at bob, A at carol. bob's connection goes down;
        carol refuses A, and alice-carol takes no parts: alice waits anew, for B alone, bob missing from the start.
        bob comes back and refuses B at the age of 125 s; alice-carol takes parts again. Expected: the payment goes on,
        dave gets both."""
        self._setup()
        self.first_split = [(self.chan_ab, [B]), (self.chan_ac, [A])]
        got, answers = {'bob': 0, 'carol': 0}, {'bob': asyncio.Event(), 'carol': asyncio.Event()}

        def refuses_the_first(name):
            node = self.graph.workers[name]
            orig = node._maybe_forward_htlc

            async def fwd(*, incoming_chan, htlc, processed_onion):
                got[name] += 1
                if got[name] == 1:
                    await answers[name].wait()
                    raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=bytes(2))
                return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
            node._maybe_forward_htlc = fwd
        refuses_the_first('bob')
        refuses_the_first('carol')
        self.before_try[2] = lambda: self.chan_ac.set_can_send_ctx_updates(False)

        async def scenario():
            _lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=A + B, include_routing_hints=True)
            task = asyncio.ensure_future(self._pay(invoice))
            self.assertTrue(await self._until(lambda: got == {'bob': 1, 'carol': 1}, 'both on the way'))
            self.chan_ab.peer_state = PeerState.DISCONNECTED
            self.alice.lnpeermgr._peers.pop(self.graph.workers['bob'].node_keypair.pubkey)
            answers['carol'].set()
            self.assertTrue(await self._until(lambda: len(self.tried) >= 3, 'the second round'))
            await asyncio.sleep(1)
            self.assertEqual(1, self.session.number_htlcs_inflight)
            await self._reconnect_alice_and_bob()
            self.chan_ac.set_can_send_ctx_updates(True)
            self._age(125)
            answers['bob'].set()
            await self._until(lambda: task.done() or sum(e['amount'] for e in self._held()) == A + B, 'both at dave')
            self.assertEqual(A + B, sum(e['amount'] for e in self._held()))
            task.cancel()
            raise Done()
        await self._run(scenario)

    async def test_f734c_two_breaks_add_up(self):
        """F734c (plan D4, review B 2, its Z9): bob refuses the first two attempts, each time over a connection that broke
        meanwhile: the first answer at the age of 130 s, the second at 260 s. Expected: neither 130 s counts as search,
        the third attempt reaches dave."""
        self._setup()
        self.first_split = [(self.chan_ab, [B])]
        self.chan_ac.set_frozen_for_sending(True)
        bob, got, answers = self.graph.workers['bob'], [], [asyncio.Event(), asyncio.Event()]
        orig = bob._maybe_forward_htlc

        async def fwd(*, incoming_chan, htlc, processed_onion):
            i = len(got)
            got.append(i)
            if i < 2:
                await answers[i].wait()
                raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=bytes(2))
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        bob._maybe_forward_htlc = fwd

        async def scenario():
            _lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=B, include_routing_hints=True)
            task = asyncio.ensure_future(self._pay(invoice))
            for i in (0, 1):
                self.assertTrue(await self._until(lambda: len(got) == i + 1, f'attempt {i + 1} at bob'))
                await asyncio.sleep(0.3)
                await self._reconnect_alice_and_bob()
                self._age(130 * (i + 1))
                answers[i].set()
            await self._until(lambda: task.done() or self._held(), 'dave has it')
            self.assertEqual(([B], 3), ([e['amount'] for e in self._held()], len(self.sent)))
            task.cancel()
            raise Done()
        await self._run(scenario)

    async def test_f3p_a_preimage_learnt_during_path_finding_stops_the_sending(self):
        """F3p (acceptance 3): A and B at dave, R refused on the way. While alice looks for a path for R, dave claims A (he
        may: he gives the preimage for less than the amount). Expected: the search ends there: once alice has the
        preimage no part leaves her any more, and the payment succeeded."""
        self._setup()
        self.first_split = [(self.chan_ac, [A]), (self.chan_ab, [B, R])]
        self._nobody_passes_on(R, asyncio.Event())
        orig = self.alice.create_route_for_single_htlc
        loop = asyncio.get_running_loop()
        seen = {}

        def create_route_for_single_htlc(**kwargs):  # (runs in a thread)
            if len(self.at_dave) == 2 and 'sent' not in seen:
                seen['sent'] = None
                loop.call_soon_threadsafe(self._claim, next(e for e in self.at_dave if e['amount'] == A))
                deadline = time.monotonic() + 5
                while not any(x.success for x in list(self.session.sent_htlcs_q._queue)) and time.monotonic() < deadline:
                    time.sleep(0.01)
                seen['sent'] = len(self.sent)
                seen['claimed'] = any(x.success for x in list(self.session.sent_htlcs_q._queue))
            return orig(**kwargs)
        self.alice.create_route_for_single_htlc = create_route_for_single_htlc

        async def scenario():
            _lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=A + B + R, include_routing_hints=True)
            result, _log = await self._pay(invoice)
            print(f'F3p: result={result} {seen=} sent={self.sent}')
            self.assertIs(True, seen.get('claimed'), 'precondition: the preimage came during path finding')
            self.assertIs(True, result)
            self.assertEqual(seen['sent'], len(self.sent))
            raise Done()
        await self._run(scenario)

    # -- the cells of plan v1 (sections 4 and 5) and of the edits E1-E9 of its check --

    async def _persist(self, act, *, amount=TOTAL, split=None, pay=None, r_passes: asyncio.Event = None,
                       n_held: int = None):
        """A over alice-carol and B over alice-bob are at dave, who holds them; the rest R was refused on the way twice
        (until r_passes is set, if given). Then act(payment hash, the pay task) runs; it returns when it is done"""
        self.first_split = split or [(self.chan_ac, [A]), (self.chan_ab, [B, R])]
        if amount == TOTAL:
            self._nobody_passes_on(R, r_passes or asyncio.Event())

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount, include_routing_hints=True)
            self.invoice, self.lnaddr = invoice, lnaddr
            task = asyncio.ensure_future((pay or self._pay)(invoice))
            held = n_held or len([a for _chan, amounts in self.first_split for a in amounts if a != R])
            self.assertTrue(await self._until(
                lambda: len(self.at_dave) == held and (amount != TOTAL or self.refused >= 2), 'the parts at dave'))
            await act(lnaddr.paymenthash, task)
            if not task.done():
                task.cancel()
            raise Done()
        await self._run(scenario)

    async def _claim_the_whole(self, task, amount=TOTAL):
        """dave claims what he holds once it is the whole amount; the payment succeeded"""
        self.assertTrue(await self._until(lambda: sum(e['amount'] for e in self._held()) == amount, 'the whole at dave'),
                        (self.tried, [e['amount'] for e in self._held()]))
        for e in self._held():
            self._claim(e)
        self.assertIs(True, (await task)[0])
        self.assertEqual(amount, self.peak)

    async def _ends_with(self, task, payment_hash, reason: str, *, sent: int):
        """the payment ended, nothing more was sent than `sent` parts, and once all is resolved that reason is told"""
        self.assertIs(False, (await task)[0])
        self.assertEqual(sent, len(self.sent), self.sent)
        for e in self._held():
            self._give_back(e)
        self.assertTrue(await self._until(lambda: not self._unresolved(payment_hash) and self.reasons, 'all resolved'))
        self.assertEqual([reason], self.reasons)

    def test_k1_the_constants(self):
        """K1: 10 s for the other parts, 120 s of search, 300 s in all (acceptance 2; plan v1 D1). The command line waits
        longer (review B 1): 300, the 120 a recipient holds the last part, and 60 for path finding and the chain tip"""
        self.assertEqual((10, 120, 300), (
            LNWallet.PARTS_BACK_WAIT, LNWallet.PAYMENT_TIMEOUT, LNWallet.PAYMENT_TIMEOUT_PARTS_IN_FLIGHT))
        self.assertEqual(480, inspect.signature(Commands.lnpay).parameters['timeout'].default)

    async def test_i1_a_returned_part_goes_again_once_also_when_our_own_channel_refuses_another(self):
        """I1: A 20 000 000 and C 15 000 000 over alice-carol, B over alice-bob, all at dave, who gives A and C back. Before
        C is added again alice-carol stops taking parts (set by the cell). Expected: A again over alice-carol, C refused
        there by alice, then C over alice-bob; nothing goes a third time: 65 000 000 at dave, claimed."""
        self._setup()
        c = 15_000_000

        async def act(_h, task):
            self.before_try[4] = lambda: self.chan_ac.set_can_send_ctx_updates(False)
            self._give_back(self._of(A))
            self._give_back(self._of(c))
            await self._until(lambda: len(self.sent) == 5, 'A and C again')
            await asyncio.sleep(0.3)
            self.chan_ac.set_can_send_ctx_updates(True)
            await self._claim_the_whole(task, A + B + c)
            self.assertEqual({A, c}, {self.tried[3][1], self.tried[4][1]})
            self.assertEqual(('ac', 'added'), self.tried[3][::2])
            self.assertEqual(('ac', 'Channel cannot send update_add_htlc'), self.tried[4][::2])
            self.assertEqual([('ab', self.tried[4][1], 'added')], self.tried[5:])
        await self._persist(act, amount=A + B + c, split=[(self.chan_ac, [A, c]), (self.chan_ab, [B])])

    async def test_i1b_a_returned_part_is_not_kept_for_the_rounds_after_it_went_again(self):
        """I1b (found by the break M1): a 10 000 000 over alice-carol, B over alice-bob at dave, the rest r 15 000 000
        refused on the way. dave gives a back; a goes again with r, r is refused once more, more than a. Expected: the
        rounds after it search for the whole 15 000 000, none for the 5 000 000 beside a second a; paid."""
        self._setup()
        a, r, opened = 10_000_000, 15_000_000, asyncio.Event()
        self.rest = r
        self._nobody_passes_on(r, opened)

        async def act(_h, task):
            await self._until(lambda: self.refused >= 1, 'r refused')
            self._give_back(self._of(a))
            self.assertTrue(await self._until(lambda: len(self.at_dave) == 3, 'a again at dave'))
            n, n_refused = len(self.rounds), self.refused
            await self._until(lambda: self.refused >= n_refused + 2, 'r refused again after it')
            opened.set()
            await self._claim_the_whole(task, a + B + r)
            self.assertEqual({r}, {amount for amount, _budget in self.rounds[n:]})
            self.assertEqual(2, [amount for _chan, amount in self.sent].count(a))
        await self._persist(act, amount=a + B + r, split=[(self.chan_ac, [a]), (self.chan_ab, [B, r])], n_held=2)

    async def test_i2_a_part_failed_but_not_irrevocably_is_not_sent_again(self):
        """I2: A and B are the whole amount. dave gives A back, carol passes the failure to alice and does not sign.
        Expected: A stays on its way for alice, nothing is sent; once carol signs, A goes again."""
        self._setup()

        async def act(h, task):
            carol = self.graph.peers[('carol', 'alice')]
            orig, carol.maybe_send_commitment = carol.maybe_send_commitment, lambda chan: False
            self._give_back(self._of(A))
            await self._until(lambda: self.chan_ac.hm.log[LOCAL]['fails'], 'the failure at alice')
            await asyncio.sleep(1)
            self.assertEqual(1, len(self.chan_ac.hm.log[LOCAL]['fails']))
            self.assertEqual([A, B], sorted(self._unresolved(h)))
            self.assertEqual(2, len(self.sent))
            carol.maybe_send_commitment = orig
            carol.maybe_send_commitment(self.graph.channels[('carol', 'alice')][0])
            await self._claim_the_whole(task, A + B)
            self.assertEqual([('ac', A)], self.sent[2:])
        await self._persist(act, amount=A + B, split=[(self.chan_ac, [A]), (self.chan_ab, [B])])

    async def test_i3_a_preimage_while_alice_waits_for_the_other_parts_ends_it_with_success(self):
        """I3: dave gives A back and 0.2 s later claims B. Expected: success, nothing sent after."""
        self._setup()

        async def act(h, task):
            self._give_back(self._of(A))
            await asyncio.sleep(0.2)
            n = len(self.sent)
            self._claim(self._of(B))
            self.assertIs(True, (await task)[0])
            self.assertEqual(n, len(self.sent))
            self.assertEqual(PR_PAID, self.alice.get_payment_status(h, direction=SENT))
        self.alice.PARTS_BACK_WAIT = 5
        await self._persist(act)

    async def test_i4_a_preimage_of_the_held_part_after_the_other_went_again(self):
        """I4: A and B are the whole amount; A came back and went again; then dave claims B, and after it A. Expected:
        success at the first, nothing more sent; taken: A and B once each, the invoice's amount."""
        self._setup()

        async def act(h, task):
            self._give_back(self._of(A))
            await self._until(lambda: len(self.at_dave) == 3, 'A again at dave')
            before = self.chan_ab.balance(LOCAL) + self.chan_ac.balance(LOCAL)
            self._claim(self._of(B))
            self.assertIs(True, (await task)[0])
            self._claim(self.at_dave[2])
            self.assertTrue(await self._until(lambda: not self._unresolved(h), 'all resolved'))
            self.assertEqual(3, len(self.sent))
            # (carol: 1000 msat + 1 ppm of 20 000 000; bob: the same of 30 000 000)
            self.assertEqual(A + B + 1020 + 1030, before - self.chan_ab.balance(LOCAL) - self.chan_ac.balance(LOCAL))
        await self._persist(act, amount=A + B, split=[(self.chan_ac, [A]), (self.chan_ab, [B])])

    async def _collected_without_waiting(self, *, b_comes_back: bool):
        """the round of R is refused whole by alice's own check while A and B are at dave, and A's return is already in
        her queue then (the branch of BR-461); from the refusal on her channels take parts again and R can pass; B is given
        back 0.3 s after the refusal, within the wait for the others (1 s here), or held"""
        self._setup()
        orig, loop, seen = self.alice.create_route_for_single_htlc, asyncio.get_running_loop(), {}
        chans = (self.chan_ab, self.chan_ac)
        route_open = asyncio.Event()
        self.alice.PARTS_BACK_WAIT = 1

        def create_route_for_single_htlc(**kwargs):  # (runs in a thread)
            route = orig(**kwargs)
            if len(self.at_dave) == 2 and self.refused >= 2 and not seen:
                seen['queued'] = None
                loop.call_soon_threadsafe(self._give_back, self._of(A))
                deadline = time.monotonic() + 5
                while self.session.sent_htlcs_q.qsize() < 1 and time.monotonic() < deadline:
                    time.sleep(0.01)
                seen['queued'] = self.session.sent_htlcs_q.qsize()
                for chan in chans:
                    chan.set_can_send_ctx_updates(False)

                def on_refused():
                    for chan in chans:
                        chan.set_can_send_ctx_updates(True)
                    route_open.set()
                    if b_comes_back:
                        loop.call_later(0.3, self._give_back, self._of(B))
                self.on_refused = on_refused
            return route
        self.alice.create_route_for_single_htlc = create_route_for_single_htlc

        async def act(h, task):
            await self._until(lambda: seen.get('queued'), "A's return in the queue during a round")
            self.assertEqual(1, seen.get('queued'))
            n = len(self.sent)
            if b_comes_back:
                # (alice's own refusal of R is why the rest was not sent: that reason is told, as before)
                await self._ends_with(task, h, (
                    'Your channels cannot send this amount right now: not enough room in them for it with the fees, '
                    'or a channel is not ready.'), sent=n)
                self.assertEqual(2, len(self.at_dave))
            else:
                await self._claim_the_whole(task)
            self.assertEqual('Channel cannot send update_add_htlc', self.tried[n][2])
        await self._persist(act, r_passes=route_open)

    async def test_i5_a_return_collected_without_waiting_while_another_part_is_held(self):
        """I5: B held. Expected: A and R go, paid."""
        await self._collected_without_waiting(b_comes_back=False)

    async def test_i5b_the_set_given_back_the_first_part_collected_without_waiting(self):
        """I5b (check E4, its probe Q6): B comes back 0.3 s later. Expected: the end, nothing sent to dave again."""
        await self._collected_without_waiting(b_comes_back=True)

    async def test_i6_a_second_report_of_the_same_htlc_changes_nothing(self):
        """I6: LNWallet.htlc_failed is called again for A's first htlc after it went again. Expected: the session still
        counts A and B, the invoice's 50 000 000, and nothing more is sent; paid."""
        self._setup()

        async def act(h, task):
            self._give_back(self._of(A))
            await self._until(lambda: len(self.at_dave) == 3, 'A again at dave')
            self.assertEqual((2, 0), (self.session.number_htlcs_inflight, self.session.get_outstanding_amount_to_send()))
            self.alice.htlc_failed(self.chan_ac, h, 0, None, OnionRoutingFailure(code=OnionFailureCode.MPP_TIMEOUT, data=b''))
            await asyncio.sleep(0.2)
            self.assertEqual((2, 0), (self.session.number_htlcs_inflight, self.session.get_outstanding_amount_to_send()))
            self.assertEqual(0, self.session.sent_htlcs_q.qsize())
            await self._claim_the_whole(task, A + B)
            self.assertEqual(3, len(self.sent))
        await self._persist(act, amount=A + B, split=[(self.chan_ac, [A]), (self.chan_ab, [B])])

    async def test_i7_after_a_restart_the_invoice_is_not_paid_again_while_a_part_is_out(self):
        """I7: A went again, B is held; then the app restarts (the cell drops what is kept in memory only: the session,
        the marks of the payment). Expected: paying the invoice again is refused until both have come back, and
        nothing is sent; then it is not refused any more: alice splits again."""
        self._setup()

        async def act(h, task):
            self._give_back(self._of(A))
            await self._until(lambda: len(self.at_dave) == 3, 'A again at dave')
            task.cancel()
            await asyncio.sleep(0.05)
            self.alice._paysessions.clear()
            kept, self.alice.sent_htlcs_info = self.alice.sent_htlcs_info, {}
            self.alice.inflight_payments.clear()
            self.alice._payment_failure_reasons.clear()
            for e in (self._of(B), self.at_dave[2]):
                with self.assertRaises(PaymentFailure) as ctx:
                    await self.alice.pay_invoice(self.invoice)
                self.assertEqual('A previous attempt to pay this invoice did not clear', str(ctx.exception))
                self._give_back(e)
                await asyncio.sleep(0.5)
            self.assertIs(False, self.alice.has_unresolved_sent_htlcs(h))
            self.assertEqual(3, len(self.sent))
            self.alice.sent_htlcs_info = kept
            n, again = len(self.splits), asyncio.ensure_future(self._pay(self.invoice))
            self.assertTrue(await self._until(lambda: len(self.splits) > n, 'a new split'))
            again.cancel()
        await self._persist(act, amount=A + B, split=[(self.chan_ac, [A]), (self.chan_ab, [B])])

    async def test_e1a_a_partner_who_passes_the_preimage_and_withholds_the_commitment(self):
        """E1a (check E1, its probe Q2): A came back; before the next round dave claims B, bob passes the preimage to alice
        and never signs. Expected: nothing leaves alice after she learnt it; once bob signs: success."""
        self._setup()
        route_open = asyncio.Event()

        async def act(h, task):
            self._give_back(self._of(A))
            await asyncio.sleep(0.7)
            route_open.set()
            bob = self.graph.peers[('bob', 'alice')]
            orig, bob.maybe_send_commitment = bob.maybe_send_commitment, lambda chan: False
            self._claim(self._of(B))
            self.assertTrue(await self._until(lambda: self.alice.get_preimage(h) is not None, 'the preimage at alice'))
            n = len(self.sent)
            await asyncio.sleep(2)
            self.assertEqual([], self.sent[n:])
            self.assertIs(False, task.done())
            bob.maybe_send_commitment = orig
            bob.maybe_send_commitment(self.graph.channels[('bob', 'alice')][0])
            self.assertIs(True, (await task)[0])
        self.alice.PARTS_BACK_WAIT = 1.5
        await self._persist(act, r_passes=route_open)

    async def test_e1b_a_preimage_public_before_the_session_does_not_stop_it(self):
        """E1b (check E1, «in this session»): the preimage was public before alice pays (an earlier attempt brought it, and
        its part failed after all). Expected: as without it: the rest, refused twice, is tried on; paid."""
        self._setup()
        route_open = asyncio.Event()

        async def pay(invoice):
            preimage = self.dave.get_preimage(self.lnaddr.paymenthash)
            self.alice.save_preimage(self.lnaddr.paymenthash, preimage, mark_as_public=True)
            return await self._pay(invoice)

        async def act(_h, task):
            route_open.set()
            await self._claim_the_whole(task)
        await self._persist(act, pay=pay, r_passes=route_open)

    async def _preimage_then_failure(self, second_split: list, *, once_more: bool = False):
        """B is the whole amount, in one part, at bob. bob gives alice the right preimage (update_fulfill_htlc), does not
        sign, the connection breaks and comes back, and bob fails the part: alice has a preimage and nothing in flight.
        second_split: her next split. once_more: bob does the same with the first part of it, once dave holds all: after
        the reconnection dave gives that part back (MPP_TIMEOUT)"""
        self._setup()
        self.first_split = [(self.chan_ab, [B])]
        self.chan_ac.set_frozen_for_sending(True)
        bob, bob_answers, got = self.graph.workers['bob'], asyncio.Event(), []
        orig = bob._maybe_forward_htlc

        async def fwd(*, incoming_chan, htlc, processed_onion):
            got.append(htlc)
            if len(got) == 1:
                await bob_answers.wait()
                raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=bytes(2))
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        bob._maybe_forward_htlc = fwd
        orig_splits = self.alice.suggest_payment_splits

        def suggest_payment_splits(**kwargs):
            if len(self.splits) == 1:
                self.first_split = None
                self.splits.append(kwargs['amount_msat'])
                self.alice.network.path_finder.reset_liquidity_hints()
                return [SplitConfigRating(rating=0, config=SplitConfig(
                    {(self.chan_ab.channel_id, self.chan_ab.node_id): list(second_split)}))]
            return orig_splits(**kwargs)
        self.alice.suggest_payment_splits = suggest_payment_splits
        out = {}

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=B, include_routing_hints=True)
            task = asyncio.ensure_future(self._pay(invoice))
            await self._until(lambda: got, 'the part at bob')

            def preimage_unsigned(htlc):  # (past bob's Peer, which would send it again after the reconnection)
                self.graph.peers[('bob', 'alice')].transport.send_bytes(encode_msg(
                    'update_fulfill_htlc', channel_id=self.chan_ab.channel_id, id=htlc.htlc_id,
                    payment_preimage=self.dave.get_preimage(lnaddr.paymenthash)))
            preimage_unsigned(got[0])
            self.assertTrue(await self._until(
                lambda: self.alice.is_preimage_public(lnaddr.paymenthash), 'the preimage at alice'))
            await self._reconnect_alice_and_bob()
            bob_answers.set()
            await self._until(lambda: sum(e['amount'] for e in self._held()) == B, 'the whole at dave', seconds=3)
            out['at dave'] = sorted(e['amount'] for e in self._held())
            print(f'{second_split}: {out} sent={self.sent}')
            if sum(out['at dave']) == B:
                if once_more:
                    n, first = len(self.sent), self.at_dave[0]
                    preimage_unsigned(got[1])
                    await self._until(lambda: got[1].htlc_id in self.chan_ab.hm.log[LOCAL]['settles'], 'the preimage again')
                    out['sent after it'] = self.sent[n:]
                    await self._reconnect_alice_and_bob()
                    self._give_back(first)
                    await self._until(lambda: len(self.at_dave) == len(second_split) + 1, 'the part again', seconds=3)
                    out['sent then'] = self.sent[n:]
                for e in self._held():
                    self._claim(e)
                out['result'] = (await task)[0]
                await self._until(lambda: not self._unresolved(lnaddr.paymenthash), 'all resolved')
                out['taken'] = on_the_way_or_taken(self.alice, lnaddr.paymenthash)
            task.cancel()
            raise Done()
        await self._run(scenario)
        return out

    async def test_e1c_a_preimage_whose_part_failed_after_all_does_not_stop_the_payment(self):
        """E1c (check E1, «with a part in flight»): Expected: the payment goes on with a second attempt, paid (not a
        wait for an answer that cannot come)."""
        self.assertEqual({'at dave': [B], 'result': True, 'taken': B}, await self._preimage_then_failure([B]))

    async def test_e1d_the_same_with_a_second_attempt_of_two_parts(self):
        """E1d (the coordinator's decision on E1): as E1c, the second attempt in two halves. Expected: both leave alice (the
        first one in flight does not make the old preimage a new one), paid, the invoice's 30 000 000 taken once."""
        self.assertEqual({'at dave': [B // 2, B // 2], 'result': True, 'taken': B},
                         await self._preimage_then_failure([B // 2, B // 2]))

    async def test_e1e_the_partner_does_it_again_in_the_second_attempt(self):
        """E1e (the other half of that decision): as E1d; with both halves at dave bob again passes the preimage and does not
        sign, the connection breaks and comes back, and dave gives the first half back. Expected: nothing leaves alice at
        the preimage; the first half goes again once it is back; paid, 30 000 000 taken, not more, and no hang."""
        self.assertEqual({'at dave': [B // 2, B // 2], 'sent after it': [], 'sent then': [('ab', B // 2)],
                          'result': True, 'taken': B},
                         await self._preimage_then_failure([B // 2, B // 2], once_more=True))

    async def test_e2_the_rest_is_not_routed_over_the_room_the_returned_part_takes(self):
        """E2 (check E2, its probe Q1): a fills 97 % of alice-carol, r, 10 % of it, was at bob, who refuses it after a came
        back. Expected: a again over alice-carol, r over alice-bob, neither refused by alice."""
        self._setup()
        room = self.chan_ac.available_to_spend(LOCAL)
        a, r = room * 97 // 100, room // 10
        self.first_split = [(self.chan_ac, [a]), (self.chan_ab, [B, r])]
        self.alice.network.path_finder.reset_liquidity_hints = lambda: None  # what bob's refusal taught stays
        bob_answers, bob, at_bob = asyncio.Event(), self.graph.workers['bob'], []
        orig = bob._maybe_forward_htlc

        async def fwd(*, incoming_chan, htlc, processed_onion):
            if processed_onion.amt_to_forward == r and not at_bob:
                at_bob.append(r)
                await bob_answers.wait()
                raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=bytes(2))
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        bob._maybe_forward_htlc = fwd

        async def scenario():
            _lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=a + B + r, include_routing_hints=True)
            task = asyncio.ensure_future(self._pay(invoice))
            await self._until(lambda: len(self.at_dave) == 2 and at_bob, 'a and B at dave, r at bob')
            self._give_back(self._of(a))
            await asyncio.sleep(0.2)
            bob_answers.set()
            await self._until(lambda: len(self.tried) >= 5 or task.done(), 'the round after')
            self.assertEqual(['added'] * 2, [t[2] for t in self.tried[3:5]], self.tried)
            self.assertEqual(('ac', a), self.sent[3])
            task.cancel()
            raise Done()
        await self._run(scenario)

    def _carol_announces(self, **changes):
        """alice's map of the network gets the channels into dave, with carol's prices and limits for hers changed"""
        for node in ('bob', 'carol'):
            inject_chan_into_gossipdb(channel_db=self.alice.channel_db, chanAB=self.graph.channels[(node, 'dave')][0],
                                      chanBA=self.graph.channels[('dave', node)][0])
        self._announces('carol', **changes)

    def _announces(self, node: str, **changes):
        chan, policies = self.graph.channels[(node, 'dave')][0], self.alice.channel_db._policies
        key = (self.graph.workers[node].node_keypair.pubkey, chan.short_channel_id)
        policies[key] = policies[key]._replace(**changes)
        if 'fee_base_msat' in changes:
            chan.forwarding_fee_base_msat = changes['fee_base_msat']  # what the node takes in fact

    async def _way_after_carol_announces(self, expected: str, *, budget: dict = None, **changes):
        """A over alice-carol and B over alice-bob are the whole amount; A comes back after carol's announcement.
        Expected: A goes again over the channel `expected`, paid. Returns the fees in flight then, in msat, and how many
        times a route was searched for A (none when it goes by its way again)"""
        self._setup()
        fees = []
        budget = PaymentFeeBudget.from_invoice_amount(
            invoice_amount_msat=A + B, config=self.alice.config)._replace(**(budget or {}))

        async def act(_h, task):
            self._carol_announces(**changes)
            n = len(self.rounds)
            self._give_back(self._of(A))
            await self._until(lambda: len(self.sent) == 3, 'A again')
            fees.append((self.session.fee_msat_inflight, len(self.rounds) - n))
            self.assertEqual([(expected, A)], self.sent[2:])
            await self._claim_the_whole(task, A + B)
        await self._persist(act, amount=A + B, split=[(self.chan_ac, [A]), (self.chan_ab, [B])],
                            pay=lambda invoice: self._pay(invoice, budget=budget))
        return fees[0]

    async def test_e6_the_way_back_must_fit_what_is_left_of_the_time_lock_limit(self):
        """E6 (check E6; rebuilt in fix round 1, as a dearer way is not taken at all now, see P1c): the time lock limit is 500
        blocks; carol, who took 144 when she carried A, asks 1000 at the same price. Expected: A goes over alice-bob."""
        await self._way_after_carol_announces('ab', budget={'cltv': 500}, cltv_delta=1000)

    async def test_p1c_the_way_is_not_taken_at_a_higher_price_although_the_fee_limit_allows_it(self):
        """P1c (review A F1, money): the fee limit is 500 000 msat; carol, who took 1000 + 20 = 1020 for A, saw it come back
        and asks 450 000 now; bob is as cheap as before. Expected: A goes over alice-bob; the fees in flight are
        bob's 1000 + 20 for A and 1000 + 30 for B: 2050."""
        self.assertEqual((2050, 1), await self._way_after_carol_announces(
            'ab', budget={'fee_msat': 500_000}, fee_base_msat=450_000))

    async def test_p1d_the_way_over_a_channel_announced_closed_is_not_taken(self):
        """P1d (review A F3): carol announced carol-dave disabled (bit 1 of channel_flags, BOLT 7)"""
        await self._way_after_carol_announces('ab', channel_flags=2)

    async def test_p1e_the_way_over_a_channel_that_takes_less_per_htlc_is_not_taken(self):
        """P1e (review A F3): carol-dave takes at most A - 1 msat per htlc now"""
        await self._way_after_carol_announces('ab', htlc_maximum_msat=A - 1)

    async def test_p1f_the_way_over_a_channel_that_takes_more_per_htlc_is_not_taken(self):
        """P1f (review A F3): carol-dave takes at least A + 1 msat per htlc now"""
        await self._way_after_carol_announces('ab', htlc_minimum_msat=A + 1)

    async def test_p1h_the_way_over_a_channel_that_wants_a_longer_time_lock_is_not_taken(self):
        """P1h (review A, fix round 1): carol wants 2017 blocks for carol-dave now, for the same price; a search takes no
        channel over two weeks (14 * 144 = 2016)."""
        await self._way_after_carol_announces('ab', cltv_delta=2017)

    async def test_p1g_the_way_is_taken_at_its_limits(self):
        """P1g, the contrast of P1c-P1f: the same price, and a channel that takes exactly A. Expected: over alice-carol
        without a search (a search might choose alice-carol too)."""
        self.assertEqual((2050, 0), await self._way_after_carol_announces(
            'ac', fee_base_msat=1000, htlc_minimum_msat=A, htlc_maximum_msat=A, cltv_delta=2016))

    async def test_i8_two_returned_parts_share_what_is_left_of_the_fee_limit(self):
        """I8 (review A F2, money): the fee limit is 500 000 msat; A over alice-carol and C 15 000 000 over alice-bob came
        back, B is at dave; carol and bob ask 300 000 now, 0.6 of the limit each. Expected: the fees in flight never
        exceed 500 000; paid."""
        self._setup()
        c, fees = 15_000_000, []
        budget = PaymentFeeBudget.from_invoice_amount(
            invoice_amount_msat=A + B + c, config=self.alice.config)._replace(fee_msat=500_000)
        orig_pay = self.alice.pay_to_route

        async def pay_to_route(*, paysession, **kwargs):
            await orig_pay(paysession=paysession, **kwargs)
            fees.append(paysession.fee_msat_inflight)
        self.alice.pay_to_route = pay_to_route

        async def act(_h, task):
            self._carol_announces(fee_base_msat=300_000)
            self._announces('bob', fee_base_msat=300_000)
            self._give_back(self._of(A))
            self._give_back(self._of(c))
            await self._claim_the_whole(task, A + B + c)
            self.assertLessEqual(max(fees), 500_000)
        await self._persist(act, amount=A + B + c, split=[(self.chan_ac, [A]), (self.chan_ab, [B, c])],
                            pay=lambda invoice: self._pay(invoice, budget=budget))

    async def test_i9_a_part_larger_than_what_is_left_does_not_leave(self):
        """I9 (review B 2, its Z13): the round after A came back is handed, by the cell, a route for 1000 msat more than is
        left to send. Expected: no htlc is added to alice-carol, the call ends with an error."""
        self._setup()

        async def act(_h, task):
            orig = self.alice._create_routes_returned_parts_first

            async def routes(**kwargs):
                async for shi, cltv_delta, onion in orig(**kwargs):
                    yield shi._replace(amount_msat=A + 1000, amount_receiver_msat=A + 1000), cltv_delta, onion
            self.alice._create_routes_returned_parts_first = routes
            next_htlc_id = self.chan_ac.hm.get_next_htlc_id(LOCAL)
            self._give_back(self._of(A))
            with self.assertRaises(Exception) as ctx:
                await task
            self.assertEqual('a part of 20001000 msat is more than what is left to send', str(ctx.exception))
            self.assertEqual(next_htlc_id, self.chan_ac.hm.get_next_htlc_id(LOCAL))
        await self._persist(act, amount=A + B, split=[(self.chan_ac, [A]), (self.chan_ab, [B])])

    async def test_e2b_the_rest_does_not_count_on_the_fee_and_the_output_the_returned_part_takes(self):
        """E2b (check E2, review B 2, its Z11): a leaves room on alice-carol for R by the amounts alone (1 000 000 msat over
        both), not with the fee and the output of one more htlc; alice-bob is frozen meanwhile. Expected (all or nothing):
        a does not go beside an R that alice then refuses: a + R go as one part."""
        self._setup()
        a = self.chan_ac.available_to_spend(LOCAL) - R - 1_000_000
        self.first_split, self.rest = [(self.chan_ac, [a]), (self.chan_ab, [B, R])], None
        bob_answers, bob, at_bob = asyncio.Event(), self.graph.workers['bob'], []
        orig = bob._maybe_forward_htlc

        async def fwd(*, incoming_chan, htlc, processed_onion):
            if processed_onion.amt_to_forward == R and not at_bob:
                at_bob.append(R)
                await bob_answers.wait()
                raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=bytes(2))
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        bob._maybe_forward_htlc = fwd

        async def scenario():
            _lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=a + B + R, include_routing_hints=True)
            task = asyncio.ensure_future(self._pay(invoice))
            self.assertTrue(await self._until(lambda: len(self.at_dave) == 2 and at_bob, 'a and B at dave, R at bob'))
            self.chan_ab.set_frozen_for_sending(True)
            self._give_back(self._of(a))
            await asyncio.sleep(0.2)
            bob_answers.set()
            await self._until(lambda: task.done() or len(self.tried) >= 4, 'the round after')
            await asyncio.sleep(0.3)
            self.assertEqual([('ac', a + R, 'added')], self.tried[3:])
            task.cancel()
            raise Done()
        await self._run(scenario)

    async def test_b1_the_rest_is_searched_with_what_the_returned_part_leaves_of_the_fee_limit(self):
        """B1: the fee limit is 1 000 000 msat. In flight after A came back: B, 1000 + 30 = 1030; A again: 1000 + 20 = 1020.
        Expected: the rest R is searched with 1 000 000 - 1030 - 1020 = 997 950, all in one round with A."""
        self._setup()
        route_open = asyncio.Event()
        budget = PaymentFeeBudget.from_invoice_amount(
            invoice_amount_msat=TOTAL, config=self.alice.config)._replace(fee_msat=1_000_000)

        async def act(_h, task):
            self._give_back(self._of(A))
            await self._until(lambda: not self._held()[1:], 'A back')
            await self._until(lambda: self.session.returned_parts, "A's return collected")
            n = len(self.rounds)
            route_open.set()
            await self._claim_the_whole(task)
            self.assertEqual([(R, 997_950)], self.rounds[n:])
            self.assertEqual(('ac', A), self.sent[-2])
        await self._persist(act, pay=lambda invoice: self._pay(invoice, budget=budget), r_passes=route_open)

    async def _way_no_longer_lawful(self, make_unlawful):
        self._setup()

        async def act(_h, task):
            make_unlawful()
            self._give_back(self._of(A))
            await self._claim_the_whole(task, A + B)
            self.assertEqual([('ab', A)], self.sent[2:])
        await self._persist(act, amount=A + B, split=[(self.chan_ac, [A]), (self.chan_ab, [B])])

    async def test_p1_the_way_over_a_channel_frozen_meanwhile_is_not_taken(self):
        """P1: alice-carol was frozen for sending while dave held A. Expected: A goes over alice-bob, paid."""
        await self._way_no_longer_lawful(lambda: self.chan_ac.set_frozen_for_sending(True))

    async def test_p1b_the_way_over_a_blacklisted_channel_is_not_taken(self):
        """P1b (check E10, the coordinator's decision): path finding avoids carol-dave now. Expected: as P1."""
        await self._way_no_longer_lawful(lambda: self.alice.network.path_finder.add_edge_to_blacklist(
            self.graph.channels[('carol', 'dave')][0].short_channel_id))

    async def test_p2_no_route_for_the_rest_nothing_is_sent(self):
        """P2 (plan D2, all or nothing): A came back, and from then on path finding finds nothing. Expected: the payment
        ends, A is not sent for nothing, and the reason is that a part has no route."""
        self._setup()
        orig, no_route = self.alice.create_route_for_single_htlc, []

        def create_route_for_single_htlc(**kwargs):
            if no_route and kwargs['full_path'] is None:
                raise NoPathFound()
            return orig(**kwargs)
        self.alice.create_route_for_single_htlc = create_route_for_single_htlc

        async def act(h, task):
            self._give_back(self._of(A))
            await self._until(lambda: self.session.returned_parts, "A's return collected")
            no_route.append(1)
            await self._ends_with(task, h, 'No route was found for part of the amount.', sent=len(self.sent))
            self.assertEqual(2, len(self.at_dave))
            self.assertEqual([R, A + R], [a for a, _b in self.rounds[-2:]])
        await self._persist(act)

    async def test_s2_the_whole_set_given_back_before_120_s(self):
        """S2 (acceptance 4): as F780s at the age of 61 s. Expected: the end, nothing sent to dave again."""
        self._setup()

        async def act(h, task):
            self._age(61)
            for e in self._held():
                self._give_back(e)
            self.assertIs(False, (await task)[0])
            await self._until(lambda: not self._unresolved(h) and self.reasons, 'all resolved')
            self.assertEqual((2, [T_RELEASED]), (len(self.at_dave), self.reasons))
        await self._persist(act)

    async def test_s3_the_whole_set_given_back_in_two_goes(self):
        """S3 (acceptance 4): dave gives back A, and B 1 s later, within the wait for the others (2 s here). Expected: as
        S2."""
        self._setup()

        async def act(h, task):
            self._give_back(self._of(A))
            await asyncio.sleep(1)
            self._give_back(self._of(B))
            self.assertIs(False, (await task)[0])
            await self._until(lambda: not self._unresolved(h) and self.reasons, 'all resolved')
            self.assertEqual((2, [T_RELEASED]), (len(self.at_dave), self.reasons))
        self.alice.PARTS_BACK_WAIT = 2
        await self._persist(act)

    async def test_s4_every_return_starts_the_wait_for_the_others_anew(self):
        """S4 (plan D1, review B 2, its Z8): A, B and C 15 000 000 are the whole amount; the wait for the others is 1.5 s
        here; dave gives them back 1.05 s apart: the last one 2.1 s after the first. Expected: the end, nothing sent
        again."""
        self._setup()
        self.alice.PARTS_BACK_WAIT = 1.5
        c = 15_000_000

        async def act(_h, task):
            for amount in (A, B, c):
                self._give_back(self._of(amount))
                await asyncio.sleep(1.05)
            self.assertIs(False, (await task)[0])
            self.assertEqual(3, len(self.at_dave))
        await self._persist(act, amount=A + B + c, split=[(self.chan_ac, [A, c]), (self.chan_ab, [B])])

    async def test_x1_a_part_back_after_300_s_ends_it_and_the_invoice_stays_locked_until_the_last_part(self):
        """X1 (acceptance 2, 6): dave gives A back at the age of 301 s. Expected: the end, nothing sent again; the invoice
        is in flight, and nothing is told, while dave holds B; then it is failed, with the recipient's reason."""
        self._setup()

        async def act(h, task):
            self._age(301)
            n = len(self.sent)
            self._give_back(self._of(A))
            self.assertIs(False, (await task)[0])
            self.assertEqual((PR_INFLIGHT, []), (self.alice.get_invoice_status(self.invoice), self.reasons))
            self.assertEqual([B], [a for a in self._unresolved(h) if a != R])
            await self._ends_with(task, h, T_RELEASED, sent=n)
            self.assertEqual(PR_FAILED, self.alice.get_invoice_status(self.invoice))
        await self._persist(act, amount=A + B, split=[(self.chan_ac, [A]), (self.chan_ab, [B])])

    async def test_x2_the_wait_for_the_other_parts_ends_with_the_payments_last_bound(self):
        """X2 (check E4 b): the wait for the others is 60 s here, A comes back at the age of 299 s, B is held. Expected: the
        payment ends at 300 s (the cell gives up on it after 15 s: 'hung')."""
        self._setup()
        self.alice.PARTS_BACK_WAIT = 60

        async def act(h, task):
            self._age(299)
            self._give_back(self._of(A))
            await self._ends_with(task, h, T_RELEASED, sent=2)
        await self._persist(act, amount=A + B, split=[(self.chan_ac, [A]), (self.chan_ab, [B])])

    async def _as_before(self, reason: str, *, pay, split=None):
        """A comes back while dave holds B: the payment ends at once, B still held, nothing sent"""
        async def act(h, task):
            self._give_back(self._of(A))
            result = await task
            self.assertEqual([B], self._unresolved(h))
            self.assertEqual(2, len(self.sent))
            self.assertEqual(reason, result)
        await self._persist(act, amount=A + B, split=split or [(self.chan_ac, [A]), (self.chan_ab, [B])], pay=pay)

    async def _pay_to_node(self, invoice, **kwargs):
        lnaddr = self.lnaddr
        try:
            await util.wait_for2(self.alice.pay_to_node(
                node_pubkey=self.dave.node_keypair.pubkey, payment_hash=lnaddr.paymenthash,
                payment_secret=lnaddr.payment_secret, amount_to_pay=A + B,
                min_final_cltv_delta=lnaddr.get_min_final_cltv_delta(), r_tags=lnaddr.get_routing_info(),
                invoice_features=lnaddr.get_features(),
                budget=PaymentFeeBudget.from_invoice_amount(invoice_amount_msat=A + B, config=self.alice.config),
                **kwargs), timeout=5)
        except PaymentFailure as e:
            return str(e)
        except asyncio.TimeoutError:
            return 'hung'

    async def test_n0_the_same_call_for_a_payment_of_our_own_goes_on(self):
        """N0, the contrast of N1-N4: the same call of pay_to_node without what they add. Expected: it does not end."""
        self._setup()

        async def act(_h, task):
            self._give_back(self._of(A))
            self.assertTrue(await self._until(lambda: len(self.at_dave) == 3, 'A again at dave'))
            self.assertIs(False, task.done())
        await self._persist(act, amount=A + B, split=[(self.chan_ac, [A]), (self.chan_ab, [B])], pay=self._pay_to_node)

    async def test_n1_a_forwarded_payment_ends_as_before(self):
        """N1 (acceptance 7): pay_to_node called for a forwarding."""
        self._setup()

        async def pay(invoice):
            self.alice.active_forwardings['n1'] = []
            return await self._pay_to_node(invoice, fw_payment_key='n1')
        await self._as_before('MPP_TIMEOUT', pay=pay)

    async def test_n2_a_given_number_of_attempts_ends_as_before(self):
        """N2 (acceptance 7): attempts given"""
        self._setup()
        await self._as_before('MPP_TIMEOUT', pay=lambda invoice: self._pay_to_node(invoice, attempts=10))

    async def test_n3_a_given_path_ends_as_before(self):
        """N3 (acceptance 7): the path given, both parts over it"""
        self._setup()
        nodes = [self.graph.workers[n].node_keypair.pubkey for n in ('alice', 'bob', 'dave')]
        scids = [self.chan_ab.short_channel_id, self.graph.channels[('bob', 'dave')][0].short_channel_id]
        path = [PathEdge(start_node=x, end_node=y, short_channel_id=c) for x, y, c in zip(nodes, nodes[1:], scids)]
        await self._as_before('MPP_TIMEOUT', pay=lambda invoice: self._pay_to_node(invoice, full_path=path),
                              split=[(self.chan_ab, [A, B])])

    async def test_n4_a_node_on_the_way_that_says_mpp_timeout_ends_it_as_before(self):
        """N4 (plan §1): carol, not dave, answers A with MPP_TIMEOUT: not true, and signed by her"""
        self._setup()
        at_carol = self._script('carol')
        self.first_split = [(self.chan_ac, [A]), (self.chan_ab, [B])]

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=A + B, include_routing_hints=True)
            task = asyncio.ensure_future(self._pay(invoice))
            await self._until(lambda: len(self.at_dave) == 1 and at_carol, 'B at dave, A at carol')
            self._give_back(at_carol[0])
            self.assertIs(False, (await task)[0])
            self.assertEqual([B], self._unresolved(lnaddr.paymenthash))
            self.assertEqual(2, len(self.sent))
            raise Done()
        await self._run(scenario)

    async def test_n6_the_introduction_node_of_a_blinded_path_of_two_nodes_is_not_the_recipient(self):
        """N6 (check E3 a, its probe Q8): the last node of our route answers MPP_TIMEOUT; on a blinded path of two nodes it
        is the introduction node: the end, as for any node on the way. On a path of one node it is the recipient."""
        self._setup()
        lnaddr, _invoice = self.prepare_invoice(self.dave, amount_msat=A, include_routing_hints=True)
        route = self.alice.create_route_for_single_htlc(
            amount_msat=A, r_tags=lnaddr.get_routing_info(), invoice_features=0, my_sending_channels=[self.chan_ac],
            invoice_pubkey=lnaddr.pubkey.serialize(), full_path=None)

        def log(n_nodes: int) -> HtlcLog:
            return HtlcLog(
                success=False, route=route, amount_msat=A, sender_idx=len(route) - 1,
                failure_msg=OnionRoutingFailure(code=OnionFailureCode.MPP_TIMEOUT, data=b''),
                blinded_path=SimpleNamespace(path=SimpleNamespace(path=[None] * n_nodes)), blinded_path_idx=0)
        session, one, two = SimpleNamespace(returned_parts=[]), log(1), log(2)
        with self.assertRaises(PaymentFailure):
            await self.alice._process_htlc_log(
                paysession=session, htlc_log=two, is_forwarding_trampoline=False, keep_returned_parts=True)
        self.assertEqual([], session.returned_parts)
        await self.alice._process_htlc_log(
            paysession=session, htlc_log=one, is_forwarding_trampoline=False, keep_returned_parts=True)
        self.assertEqual([one], session.returned_parts)

    async def test_t1_after_a_broken_connection_nothing_is_sent_past_300_s(self):
        """T1 (check E8, money): as F734, bob's answer at the age of 301 s. Expected: the payment gives up, and nothing was
        sent after the answer: the last bound counts the time of the break too."""
        self.assertIs(False, await self._f734('T1', reconnect=True, age=301))
        self.assertEqual([('ab', B)], self.sent)
        self.assertEqual(1, self.bob_got)


class TestPayPersistBolt12(b12.TestBolt12Payment):
    """the harness of test_bolt12_pay.py, for the one cell below (its own cells are not run again here)"""

    def _setup(self, graph_definition):
        super()._setup(graph_definition)
        self.violations = []
        orig_pay_to_route = self.alice.pay_to_route

        async def pay_to_route(*, paysession, **kwargs):
            await orig_pay_to_route(paysession=paysession, **kwargs)
            total = on_the_way_or_taken(self.alice, paysession.payment_hash)
            if total > paysession.amount_to_pay:
                self.violations.append((total, paysession.amount_to_pay))
        self.alice.pay_to_route = pay_to_route

    async def _run(self, scenario):
        await super()._run(scenario)
        self.assertEqual([], self.violations)

    async def test_n5_a_part_of_a_bolt12_payment_given_back_by_the_recipient_goes_again(self):
        """N5 (plan D5, check E3 b): alice -- x -- ip, the blinded path of one node: ip is the recipient. 900 000 msat in two
        parts of 300 000 and 600 000; ip gives the first back (MPP_TIMEOUT) and holds the other. Expected: 300 000 goes
        again, routed as any other part; then ip fulfills both: paid, one request for an invoice."""
        self._setup(b12.VIA_X)
        self._fake_requests()
        self.alice.PARTS_BACK_WAIT = 0.5
        self._given_splits({0: [300_000, 600_000]})
        self.invoices = [self.invoice([b12.blinded_path(self.ip, b12.payinfo(), hops=1)], amount_msat=900_000, mpp=True)]
        self.ip_script = lambda entry: ('hold',)

        async def go():
            task = asyncio.ensure_future(self.offer_pay(900_000))
            await self._until(lambda: len(self.at_ip) == 2)
            first = next(e for e in self.at_ip if e['htlc'].amount_msat == 300_000)
            held = next(e for e in self.at_ip if e is not first)
            self.fail_at_ip(first, OnionFailureCode.MPP_TIMEOUT)
            await self._until(lambda: len(self.at_ip) == 3 or task.done())
            for e in (held, *self.at_ip[2:]):
                self.fulfill(e)
            return await task
        result = await self._pay(go)
        self.assertEqual(True, result[0] if isinstance(result, tuple) else result)
        self.assertEqual([300_000, 300_000, 600_000], sorted(a for _h, _i, a, _r in self.sent))
        self.assertEqual(1, self.requests)


for _name in [n for n in dir(b12.TestBolt12Payment) if n.startswith('test_')]:
    setattr(TestPayPersistBolt12, _name, None)  # (not collected twice)
