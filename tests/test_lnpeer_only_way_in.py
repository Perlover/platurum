"""Platurum (BR-394, track hint-fail-394, plan v2): a failure on the recipient's ONLY way in — the private channel of the
one route hint of the invoice, the recipient in no public channel of our map and in no channel with us — ends the
payment at once with a plain reason, splits no parts through that channel, and leaves nothing that path finding reads
(no liquidity hint in memory or in the wallet file, no blacklist entry, no cached channel update): a new payment tries
that channel again. Every other failure is handled as before.

The real pay loop of LNWallet with peers in memory (the harness of test_lnpeer.py). The node before the recipient (the
LSP, carol) answers as the test says by a wrapper of its _maybe_forward_htlc: "the recipient is offline"."""
import asyncio
import copy
import json
import time

import electrum_ecc as ecc

from electrum import util, constants
from electrum.crypto import sha256d
from electrum.lnchannel import ChannelState
from electrum.lnmsg import encode_msg, decode_msg
from electrum.lnonion import OnionFailureCode, OnionRoutingFailure
from electrum.lnrouter import LNPathFinder
from electrum.lnutil import LnFeatures, PaymentFailure, NoPathFound
from electrum.lnworker import LNWallet, PaymentFeeBudget
from electrum.simple_config import SimpleConfig
from electrum.util import OldTaskGroup

from . import test_lnpeer
from .lnhelpers import low_fee_channel
from .test_lnpeer import inject_chan_into_gossipdb

# the text the user is shown (hand-written, the English master of the catalog key)
PLAIN = 'The recipient is unavailable right now or cannot receive this amount. Try again later.'
NOTHING_RECORDED = {'blacklisted': False, 'cached_update': False, 'cannot_send': None, 'saved': False}
AMOUNT = 100_000_000  # msat

FORWARDS = {SimpleConfig.EXPERIMENTAL_LN_FORWARD_PAYMENTS: True}
# alice -- carol -- dave; dave's only channel is private, his invoice carries ONE route hint (carol -> dave)
LINE3 = {
    'alice': {'channels': {'carol': [low_fee_channel.copy()]}},
    'carol': {'channels': {'dave': [low_fee_channel.copy()]}, 'config': FORWARDS},
    'dave': {},
}


class Done(Exception): pass


def _resigned_update(chan, scid, privkey, *, disable=False, htlc_maximum_msat=None) -> bytes:
    """the channel_update of chan, newer, with the disable bit or another htlc_maximum_msat, signed by privkey"""
    _, p = decode_msg(chan.get_outgoing_gossip_channel_update(scid=scid))
    flags = p['channel_flags'][0] if isinstance(p['channel_flags'], bytes) else p['channel_flags']
    upd = encode_msg(
        "channel_update", short_channel_id=p['short_channel_id'], channel_flags=bytes([flags | (2 if disable else 0)]),
        message_flags=b'\x01', cltv_expiry_delta=p['cltv_expiry_delta'], htlc_minimum_msat=p['htlc_minimum_msat'],
        htlc_maximum_msat=p['htlc_maximum_msat'] if htlc_maximum_msat is None else htlc_maximum_msat,
        fee_base_msat=p['fee_base_msat'], fee_proportional_millionths=p['fee_proportional_millionths'],
        chain_hash=constants.net.rev_genesis_bytes(), timestamp=p['timestamp'] + 1)
    sig = ecc.ECPrivkey(privkey).ecdsa_sign(sha256d(upd[2 + 64:]), sigencode=ecc.ecdsa_sig64_from_r_and_s)
    _, p2 = decode_msg(upd)
    p2['signature'] = sig
    return encode_msg('channel_update', **p2)


def _refusal(node, chan, scid, code: str, *, amount_msat: int) -> OnionRoutingFailure:
    """what node answers for an htlc of amount_msat it cannot forward over chan: TCF (Electrum, peer offline), TCF0 (TCF
    without a channel update: optional since BOLT 4), CD (eclair: the channel disabled, with an update carrying the
    disable bit), UNP, TNF, TCFMAX (TCF whose update says the channel takes at most 30 000 000 msat per htlc), or TCFEQ
    (TCF whose update says the channel takes at most exactly amount_msat per htlc)"""
    if code == 'TCF0':
        return OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=(0).to_bytes(2, 'big'))
    if code == 'CD':
        upd = _resigned_update(chan, scid, node.node_keypair.privkey, disable=True)[2:]
        return OnionRoutingFailure(code=OnionFailureCode.CHANNEL_DISABLED,
                                   data=(2).to_bytes(2, 'big') + len(upd).to_bytes(2, 'big') + upd)
    if code == 'UNP':
        return OnionRoutingFailure(code=OnionFailureCode.UNKNOWN_NEXT_PEER, data=b'')
    if code == 'TNF':
        return OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_NODE_FAILURE, data=b'')
    if code == 'TCFMAX':
        upd = _resigned_update(chan, scid, node.node_keypair.privkey, htlc_maximum_msat=30_000_000)[2:]
    elif code == 'TCFEQ':
        upd = _resigned_update(chan, scid, node.node_keypair.privkey, htlc_maximum_msat=amount_msat)[2:]
    else:
        assert code == 'TCF', code
        upd = chan.get_outgoing_gossip_channel_update(scid=scid)[2:]
    return OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=len(upd).to_bytes(2, 'big') + upd)


class TestPaymentAtTheOnlyWayIn(test_lnpeer.TestPeer):

    # -- the harness --

    def _setup(self, graph_definition=LINE3, *, mpp=True):
        self.graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(graph_definition))
        self.alice = self.graph.workers['alice']
        self.dave = self.graph.workers['dave']
        if mpp:
            self.dave.features |= LnFeatures.BASIC_MPP_OPT
        self.reasons = []
        def on_failed(*args):
            wallet, key, reason = args[-3:]
            if wallet is self.alice.wallet:
                self.reasons.append((key, reason))
        self._on_failed = on_failed  # (callbacks are held weakly)
        util.register_callback(on_failed, ['payment_failed'])
        self.addCleanup(util.unregister_callback, on_failed)

    def _refuse(self, name: str, codes, *, hold: asyncio.Event = None, before=None):
        """node `name` refuses every htlc it is asked to forward while self.offline[name] is set: the i-th with codes[i]
        (the last one repeated). With hold, the second waits for it first."""
        node = self.graph.workers[name]
        self.offline = getattr(self, 'offline', {})
        self.offline[name] = False
        counter = {'n': 0}
        orig = node._maybe_forward_htlc

        async def fwd(*, incoming_chan, htlc, processed_onion):
            if self.offline[name]:
                i = counter['n']
                counter['n'] += 1
                if hold is not None and i == 1:
                    await hold.wait()
                if before is not None:
                    before()
                scid = processed_onion.next_chan_scid
                chan = node.get_channel_by_short_id(scid)
                raise _refusal(node, chan, scid, codes[min(i, len(codes) - 1)],
                               amount_msat=processed_onion.amt_to_forward)
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        node._maybe_forward_htlc = fwd
        return counter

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

    def _invoice(self, amount_msat=AMOUNT):
        lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=amount_msat, include_routing_hints=True)
        return lnaddr, invoice

    async def _pay(self, *, n_hints=1, amount_msat=AMOUNT):
        """pays a new invoice of dave; returns (result, log, the reason told by payment_failed or None, the hash)"""
        lnaddr, invoice = self._invoice(amount_msat)
        self.assertEqual(n_hints, len(lnaddr.get_routing_info()))
        result, log = await self.alice.pay_invoice(invoice)
        reason = await self._reason(lnaddr.paymenthash, wait=not result)
        return result, log, reason, lnaddr.paymenthash

    async def _reason(self, payment_hash, *, wait=True):
        for _ in range(100 if wait else 1):
            told = [r for k, r in self.reasons if k == payment_hash.hex()]
            if told:
                self.assertEqual(1, len(told), told)
                return told[0]
            await asyncio.sleep(0.05)
        return None

    def _recorded(self, scid, start_node):
        """what alice keeps about the channel scid from start_node to dave, as path finding reads it"""
        pf = self.alice.network.path_finder
        now = int(time.time())
        pk_d = self.dave.node_keypair.pubkey
        saved = json.loads(self.alice.db.get(LNWallet.LIQUIDITY_HINTS_DB_KEY) or '{"channels": {}}')
        return {
            'blacklisted': pf._is_edge_blacklisted(scid, now=now),
            'cached_update': self.alice.channel_db._get_channel_update_for_private_channel(start_node, scid, now=now) is not None,
            'cannot_send': pf.liquidity_hints.get_hint(scid).cannot_send(start_node < pk_d),
            'saved': scid.hex() in saved['channels'],
        }

    def _restart(self):
        """what a restart of the app changes for path finding: a new path finder (no blacklist, no hints), the hints
        loaded again from the wallet file at its first use"""
        self.alice.network.path_finder = LNPathFinder(self.alice.network.channel_db)
        self.alice._our_liquidity_hints = None

    # -- C1: the three answers of the LSP at the only way in --

    async def test_c1_tcf_ends_at_once_records_nothing_and_the_next_payment_tries_again(self):
        await self._c1('TCF', restart=True)

    async def test_c1_channel_disabled_ends_at_once_records_nothing_and_the_next_payment_tries_again(self):
        await self._c1('CD')

    async def test_c1_unknown_next_peer_ends_at_once_records_nothing_and_the_next_payment_tries_again(self):
        await self._c1('UNP')

    async def _c1(self, code, *, restart=False):
        """C1 (plan v2 S1, S3, S5): an MPP-capable invoice (on the base the TCF case splits: 3 htlcs, all through the same
        channel); one htlc, the plain reason, nothing recorded; dave still offline, a new payment sends one htlc again;
        dave back, it is paid"""
        self._setup()
        self._refuse('carol', [code])
        carol_pk = self.graph.workers['carol'].node_keypair.pubkey

        async def scenario():
            self.offline['carol'] = True
            result, log, reason, _ = await self._pay()
            self.assertFalse(result)
            self.assertEqual(1, len(log))
            self.assertEqual(
                {'TCF': 'TEMPORARY_CHANNEL_FAILURE', 'CD': 'CHANNEL_DISABLED', 'UNP': 'UNKNOWN_NEXT_PEER'}[code],
                log[0].failure_msg.code_name())
            self.assertEqual((2, 0), (len(log[0].route), log[0].sender_idx))  # at the channel into dave
            self.assertEqual(PLAIN, reason)
            scid = log[0].route[-1].short_channel_id
            self.assertEqual(NOTHING_RECORDED, self._recorded(scid, carol_pk))
            result, log, reason, _ = await self._pay()
            self.assertEqual((False, 1, PLAIN), (result, len(log), reason))
            if restart:
                self._restart()
                result, log, reason, _ = await self._pay()
                self.assertEqual((False, 1, PLAIN), (result, len(log), reason))
            self.offline['carol'] = False
            result, log, reason, _ = await self._pay()
            self.assertEqual((True, None), (result, reason))
            raise Done()
        await self._run(scenario)

    async def test_c1b_without_mpp_the_failure_is_not_saved_in_the_wallet_file(self):
        """C1b (plan v2 E2): without MPP the base also sends one htlc, but writes cannot_send = the amount into memory
        and into the wallet file; here neither"""
        self._setup(mpp=False)
        self._refuse('carol', ['TCF'])
        carol_pk = self.graph.workers['carol'].node_keypair.pubkey

        async def scenario():
            self.offline['carol'] = True
            result, log, reason, _ = await self._pay()
            self.assertEqual((False, 1, PLAIN), (result, len(log), reason))
            self.assertEqual(NOTHING_RECORDED, self._recorded(log[0].route[-1].short_channel_id, carol_pk))
            self.assertIsNone(self.alice.db.get(LNWallet.LIQUIDITY_HINTS_DB_KEY))
            raise Done()
        await self._run(scenario)

    # -- C2: a part still in flight when the payment ends --

    async def test_c2_the_reason_is_told_when_the_part_still_in_flight_failed(self):
        """C2 (plan v2 S2, S4, D4): two own channels, so the payment is split at once (into a random number of parts);
        carol HOLDS the second part to reach her until pay_invoice returned (the state is produced, not hoped for), then
        refuses it too. The plain reason is told once no part is in flight any more (on the base: an empty reason),
        nothing is recorded from any part, the kept reason is gone"""
        small = dict(low_fee_channel, local_balance_msat=80_000_000)
        graph = copy.deepcopy(LINE3)
        graph['alice']['channels']['carol'] = [small.copy(), small.copy()]
        self._setup(graph)
        hold = asyncio.Event()
        self._refuse('carol', ['TCF'], hold=hold)
        carol_pk = self.graph.workers['carol'].node_keypair.pubkey

        async def scenario():
            self.offline['carol'] = True
            lnaddr, invoice = self._invoice()
            result, log = await self.alice.pay_invoice(invoice)
            self.assertFalse(result)
            self.assertEqual(1, len(log))
            self.assertTrue(self.alice.has_unresolved_sent_htlcs(lnaddr.paymenthash))
            self.assertIsNone(await self._reason(lnaddr.paymenthash, wait=False))
            self.assertEqual({lnaddr.paymenthash: PLAIN}, self.alice._payment_failure_reasons)
            hold.set()
            self.assertEqual(PLAIN, await self._reason(lnaddr.paymenthash))
            self.assertFalse(self.alice.has_unresolved_sent_htlcs(lnaddr.paymenthash))
            self.assertEqual({}, self.alice._payment_failure_reasons)
            self.assertEqual(NOTHING_RECORDED, self._recorded(log[0].route[-1].short_channel_id, carol_pk))
            raise Done()
        await self._run(scenario)

    # -- what stays as today --

    async def test_c3_two_route_hints_split_and_remember_as_before(self):
        """C3 (plan v2 S6 (c)): dave behind TWO private channels to carol, so his invoice carries two route hints; carol
        refuses on both: today's handling — more than one htlc, «No path found», the failure kept in the wallet file"""
        graph = copy.deepcopy(LINE3)
        graph['carol']['channels']['dave'] = [low_fee_channel.copy(), low_fee_channel.copy()]
        self._setup(graph)
        self._refuse('carol', ['TCF'])

        async def scenario():
            self.offline['carol'] = True
            result, log, reason, _ = await self._pay(n_hints=2)
            self.assertFalse(result)
            self.assertGreater(len(log), 1)
            self.assertEqual('No path found', reason)
            saved = json.loads(self.alice.db.get(LNWallet.LIQUIDITY_HINTS_DB_KEY))
            self.assertIn(log[0].route[-1].short_channel_id.hex(), saved['channels'])
            raise Done()
        await self._run(scenario)

    async def test_c4_a_recipient_in_our_map_is_handled_as_before(self):
        """C4 (plan v2 S6 (d)): the channel carol -- dave is in alice's map of the network (public): today's handling"""
        self._setup()
        carol_pk = self.graph.workers['carol'].node_keypair.pubkey
        chan_cd, chan_dc = self.graph.channels[('carol', 'dave')][0], self.graph.channels[('dave', 'carol')][0]
        inject_chan_into_gossipdb(channel_db=self.alice.channel_db, chanAB=chan_cd, chanBA=chan_dc)
        self.assertEqual({chan_cd.short_channel_id}, self.alice.channel_db.get_channels_for_node(self.dave.node_keypair.pubkey))
        self._refuse('carol', ['TCF'])

        async def scenario():
            self.offline['carol'] = True
            result, log, reason, _ = await self._pay()
            self.assertFalse(result)
            self.assertGreater(len(log), 1)
            self.assertEqual('No path found', reason)
            self.assertIsNotNone(self._recorded(log[0].route[-1].short_channel_id, carol_pk)['cannot_send'])
            raise Done()
        await self._run(scenario)

    async def test_c5_a_failure_before_the_last_channel_is_handled_as_before(self):
        """C5 (plan v2 S6 (c1)): alice -- bob -- carol -- dave, bob -- carol in alice's map, one hint (carol -> dave);
        bob refuses to forward to carol: the failing channel is not the one into dave — today's handling, the failure
        kept for bob -> carol"""
        graph = {
            'alice': {'channels': {'bob': [low_fee_channel.copy()]}},
            'bob': {'channels': {'carol': [low_fee_channel.copy()]}, 'config': FORWARDS},
            'carol': {'channels': {'dave': [low_fee_channel.copy()]}, 'config': FORWARDS},
            'dave': {},
        }
        self._setup(graph)
        chan_bc, chan_cb = self.graph.channels[('bob', 'carol')][0], self.graph.channels[('carol', 'bob')][0]
        inject_chan_into_gossipdb(channel_db=self.alice.channel_db, chanAB=chan_bc, chanBA=chan_cb)
        self._refuse('bob', ['TCF'])
        pk_b, pk_c = (self.graph.workers[n].node_keypair.pubkey for n in ('bob', 'carol'))

        async def scenario():
            self.offline['bob'] = True
            result, log, reason, _ = await self._pay()
            self.assertFalse(result)
            self.assertEqual((3, 0), (len(log[0].route), log[0].sender_idx))  # at bob -> carol
            self.assertEqual('No path found', reason)
            hint = self.alice.network.path_finder.liquidity_hints.get_hint(chan_bc.short_channel_id)
            self.assertIsNotNone(hint.cannot_send(pk_b < pk_c))
            raise Done()
        await self._run(scenario)

    async def test_c6_an_open_channel_with_the_recipient_is_a_second_way_in(self):
        """C6 open (plan v2 S6 (e)): alice also has a channel with dave, open, frozen for sending by alice and for
        receiving by dave (so the payment and the invoice do not use it): the rule stays off — today's handling"""
        await self._c6(closed=False)

    async def test_c6_a_closed_channel_with_the_recipient_is_no_way_in(self):
        """C6 closed (plan v2 E10): the same channel, closed: the rule applies"""
        await self._c6(closed=True)

    async def _c6(self, *, closed):
        graph = copy.deepcopy(LINE3)
        graph['alice']['channels']['dave'] = [low_fee_channel.copy()]
        self._setup(graph)
        chan_ad, chan_da = self.graph.channels[('alice', 'dave')][0], self.graph.channels[('dave', 'alice')][0]
        chan_ad.set_frozen_for_sending(True)
        chan_da.set_frozen_for_receiving(True)
        if closed:
            chan_ad.set_state(ChannelState.CLOSED, force=True)
            chan_da.set_state(ChannelState.CLOSED, force=True)
        self.assertEqual(closed, chan_ad.is_closed())
        self._refuse('carol', ['TCF'])

        async def scenario():
            self.offline['carol'] = True
            result, log, reason, _ = await self._pay()
            self.assertFalse(result)
            if closed:
                self.assertEqual((1, PLAIN), (len(log), reason))
            else:
                self.assertGreater(len(log), 1)
                self.assertEqual('No path found', reason)
            raise Done()
        await self._run(scenario)

    async def test_c7_a_smaller_maximum_per_htlc_is_split_under_as_before(self):
        """C7 (plan v2 S6 (f), E13): carol's TCF carries a channel update with htlc_maximum_msat 30 000 000, below the
        part that failed: the rule stays off for that failure, it is handled as today (the update applied, the next
        parts no larger than the maximum); a part within the maximum that fails too ends the payment"""
        self._setup()
        self._refuse('carol', ['TCFMAX'])

        async def scenario():
            self.offline['carol'] = True
            result, log, reason, _ = await self._pay()
            self.assertFalse(result)
            self.assertEqual(2, len(log))
            self.assertEqual(AMOUNT, log[0].amount_msat)
            self.assertLessEqual(log[1].amount_msat, 30_000_000)
            self.assertEqual(PLAIN, reason)
            raise Done()
        await self._run(scenario)

    def test_c8_the_reason_reaches_the_app_unchanged_also_while_the_map_loads(self):
        """C8 (plan v2 S10): explain_payment_failure, which turns «No path found» into a notice while the map of the
        network is loading, passes the plain reason as it is"""
        from electrum.gui.qml.qenetwork import explain_payment_failure, GossipMapReading, GossipMapPhase

        class Loading:
            def update(self, network):
                return GossipMapReading(loading=True, percent=40, phase=GossipMapPhase.DOWNLOAD, displayed=40)
        # the state is produced: «No path found» is explained as the map loading
        self.assertNotEqual('No path found', explain_payment_failure(None, 'No path found', state=Loading()))
        self.assertEqual(PLAIN, explain_payment_failure(None, PLAIN, state=Loading()))

    async def test_c9_a_failure_of_the_node_itself_is_handled_as_before(self):
        """C9 (plan v2 S6 (a)): carol answers temporary_node_failure (the node, not the channel): today's handling —
        «No path found», the channel blacklisted"""
        self._setup()
        self._refuse('carol', ['TNF'])
        carol_pk = self.graph.workers['carol'].node_keypair.pubkey

        async def scenario():
            self.offline['carol'] = True
            result, log, reason, _ = await self._pay()
            self.assertEqual((False, 'TEMPORARY_NODE_FAILURE'), (result, log[0].failure_msg.code_name()))
            self.assertEqual('No path found', reason)
            self.assertTrue(self._recorded(log[0].route[-1].short_channel_id, carol_pk)['blacklisted'])
            raise Done()
        await self._run(scenario)

    async def test_c10_a_failure_from_the_recipient_itself_is_handled_as_before(self):
        """C10 (plan v2 S6 (b), N1): dave himself answers temporary_channel_failure (his hold-invoice callback fails, his
        answer for the failed set made TCF): the destination's error, as today"""
        self._setup()
        tcf = OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=(0).to_bytes(2, 'big'))

        async def scenario():
            lnaddr, invoice = self._invoice()
            self.dave._preimages.pop(lnaddr.paymenthash.hex())

            async def cb(payment_hash):
                raise tcf
            self.dave.register_hold_invoice(lnaddr.paymenthash, cb)
            orig = self.dave.get_forwarding_failure

            def gff(payment_key):
                error_bytes, failure_message = orig(payment_key)
                return (error_bytes, failure_message) if (error_bytes or failure_message) else (None, tcf)
            self.dave.get_forwarding_failure = gff
            result, log = await self.alice.pay_invoice(invoice)
            self.assertFalse(result)
            # the state is produced: TCF from dave, the last node of the route
            self.assertEqual(('TEMPORARY_CHANNEL_FAILURE', 1, 2),
                             (log[0].failure_msg.code_name(), log[0].sender_idx, len(log[0].route)))
            self.assertEqual('payment destination reported error: TEMPORARY_CHANNEL_FAILURE',
                             await self._reason(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_c11_two_parts_with_different_answers_record_nothing(self):
        """C11 (plan v2 E5, S7): two own channels, the parts get unknown_next_peer and temporary_channel_failure: the
        payment ends with the plain reason, nothing is recorded (on the base: the channel blacklisted for an hour), and
        dave back, a new payment is paid"""
        small = dict(low_fee_channel, local_balance_msat=80_000_000)
        graph = copy.deepcopy(LINE3)
        graph['alice']['channels']['carol'] = [small.copy(), small.copy()]
        self._setup(graph)
        self._refuse('carol', ['UNP', 'TCF'])
        carol_pk = self.graph.workers['carol'].node_keypair.pubkey

        async def scenario():
            self.offline['carol'] = True
            result, log, reason, _ = await self._pay()
            self.assertEqual((False, 1, PLAIN), (result, len(log), reason))
            self.assertEqual(NOTHING_RECORDED, self._recorded(log[0].route[-1].short_channel_id, carol_pk))
            self.offline['carol'] = False
            result, log, reason, _ = await self._pay()
            self.assertEqual((True, None), (result, reason))
            raise Done()
        await self._run(scenario)

    async def test_c12_a_forwarding_pay_session_is_handled_as_before(self):
        """C12 (plan v2 E1, S8): a pay session that forwards a payment (fw_payment_key, as the legacy trampoline
        forwarding passes it, with no trampoline onion) is not ours to end: today's handling — several htlcs, the
        failure recorded; the hooks towards the upstream htlc are stubbed (there is none)"""
        self._setup()
        self._refuse('carol', ['TCF'])
        carol_pk = self.graph.workers['carol'].node_keypair.pubkey
        seen = []
        orig = self.alice._process_htlc_log

        async def spy(**kwargs):
            seen.append(kwargs.get('is_forwarding', 'not passed'))
            return await orig(**kwargs)
        self.alice._process_htlc_log = spy
        self.alice.notify_upstream_peer = lambda *args, **kwargs: None
        self.alice.save_forwarding_failure = lambda *args, **kwargs: None

        async def scenario():
            self.offline['carol'] = True
            lnaddr, _ = self._invoice()
            key = 'forwarded-payment'
            self.alice.active_forwardings[key] = []
            with self.assertRaises(PaymentFailure) as raised:
                await self.alice.pay_to_node(
                    node_pubkey=lnaddr.pubkey.serialize(), payment_hash=lnaddr.paymenthash,
                    payment_secret=lnaddr.payment_secret, amount_to_pay=AMOUNT,
                    min_final_cltv_delta=lnaddr.get_min_final_cltv_delta() + 10, r_tags=lnaddr.get_routing_info(),
                    invoice_features=lnaddr.get_features(), attempts=10, fw_payment_key=key,
                    budget=PaymentFeeBudget.from_invoice_amount(invoice_amount_msat=AMOUNT, config=self.alice.config))
            self.assertIsInstance(raised.exception, NoPathFound)
            self.assertGreater(len(seen), 1)
            self.assertEqual({True}, set(seen))
            recorded = self._recorded(self.alice.logs[lnaddr.paymenthash.hex()][0].route[-1].short_channel_id, carol_pk)
            self.assertEqual((True, True), (recorded['blacklisted'], recorded['saved']))
            raise Done()
        await self._run(scenario)

    async def test_c15_tcf_without_a_channel_update_ends_at_once_and_records_nothing(self):
        """C15 (fix round 1, review A F1 = B F2; plan v2 D1/E9): carol answers temporary_channel_failure WITHOUT a channel
        update (its length 0): nothing says the channel takes less per htlc, so the rule applies — one htlc, the plain
        reason, nothing recorded, and a new payment sends one htlc again"""
        self._setup()
        self._refuse('carol', ['TCF0'])
        carol_pk = self.graph.workers['carol'].node_keypair.pubkey

        async def scenario():
            self.offline['carol'] = True
            result, log, reason, _ = await self._pay()
            self.assertEqual(b'\x00\x00', log[0].failure_msg.data)  # the state is produced: no update
            self.assertEqual((False, 1, PLAIN), (result, len(log), reason))
            self.assertEqual(NOTHING_RECORDED, self._recorded(log[0].route[-1].short_channel_id, carol_pk))
            result, log, reason, _ = await self._pay()
            self.assertEqual((False, 1, PLAIN), (result, len(log), reason))
            raise Done()
        await self._run(scenario)

    async def test_c16_a_second_press_while_a_part_is_in_flight_is_refused_and_keeps_the_reason(self):
        """C16 (fix round 1, review B F1; plan v2 D4/E12): while a part of the payment is still held at carol, paying the
        same invoice again is refused (an earlier attempt did not clear), and that refusal does not drop the kept reason:
        when the held part fails, the plain reason is told"""
        small = dict(low_fee_channel, local_balance_msat=80_000_000)
        graph = copy.deepcopy(LINE3)
        graph['alice']['channels']['carol'] = [small.copy(), small.copy()]
        self._setup(graph)
        hold = asyncio.Event()
        self._refuse('carol', ['TCF'], hold=hold)

        async def scenario():
            self.offline['carol'] = True
            lnaddr, invoice = self._invoice()
            result, log = await self.alice.pay_invoice(invoice)
            self.assertEqual((False, 1), (result, len(log)))
            self.assertTrue(self.alice.has_unresolved_sent_htlcs(lnaddr.paymenthash))
            with self.assertRaises(PaymentFailure):
                await self.alice.pay_invoice(invoice)
            self.assertEqual({lnaddr.paymenthash: PLAIN}, self.alice._payment_failure_reasons)
            hold.set()
            self.assertEqual(PLAIN, await self._reason(lnaddr.paymenthash))
            raise Done()
        await self._run(scenario)

    async def test_c17_a_maximum_per_htlc_equal_to_the_part_is_not_a_smaller_one(self):
        """C17 (fix round 1, review B F3; plan v2 D1 (f) «below the failed part's amount»): carol's update says the channel
        takes at most exactly the part that failed: parts would not help — the rule applies"""
        self._setup()
        self._refuse('carol', ['TCFEQ'])
        carol_pk = self.graph.workers['carol'].node_keypair.pubkey

        async def scenario():
            self.offline['carol'] = True
            result, log, reason, _ = await self._pay()
            self.assertEqual((False, 1, PLAIN), (result, len(log), reason))
            self.assertEqual(AMOUNT, log[0].amount_msat)  # the update's maximum (the forwarded part) is this amount
            self.assertEqual(NOTHING_RECORDED, self._recorded(log[0].route[-1].short_channel_id, carol_pk))
            raise Done()
        await self._run(scenario)

    async def test_c18_the_same_invoice_paid_again_sends_again(self):
        """C18 (fix round 1, review B F4; the owner's rule «the same or a new invoice»): after the failure at the only way
        in, paying the SAME invoice again sends one htlc again; dave back, it is paid. Without MPP: with it, a hint
        remembered by mistake would still let parts below it through, and the cell could not tell"""
        self._setup(mpp=False)
        self._refuse('carol', ['TCF'])

        async def scenario():
            self.offline['carol'] = True
            lnaddr, invoice = self._invoice()
            result, log = await self.alice.pay_invoice(invoice)
            self.assertEqual((False, 1, PLAIN), (result, len(log), await self._reason(lnaddr.paymenthash)))
            self.reasons.clear()
            result, log = await self.alice.pay_invoice(invoice)
            self.assertEqual((False, 1, PLAIN), (result, len(log), await self._reason(lnaddr.paymenthash)))
            self.offline['carol'] = False
            result, log = await self.alice.pay_invoice(invoice)
            self.assertEqual((True, 1), (result, len(log)))
            raise Done()
        await self._run(scenario)

    async def test_c14_while_the_map_loads_the_failure_is_handled_as_before(self):
        """C14 (plan v2 E14, N4): alice's map is (again) loading when carol's answer arrives: the rule cannot tell
        whether dave is in the map and stays off — today's handling, the failure recorded, the reason of the map"""
        self._setup(mpp=False)
        self._refuse('carol', ['TCF'], before=lambda: self.alice.channel_db.data_loaded.clear())
        carol_pk = self.graph.workers['carol'].node_keypair.pubkey

        async def scenario():
            self.offline['carol'] = True
            try:
                result, log, reason, _ = await self._pay()
            finally:
                self.alice.channel_db.data_loaded.set()
            self.assertEqual((False, 1), (result, len(log)))
            self.assertEqual('channelDB data not loaded yet!', reason)
            recorded = self._recorded(log[0].route[-1].short_channel_id, carol_pk)
            self.assertEqual((AMOUNT, True), (recorded['cannot_send'], recorded['saved']))
            raise Done()
        await self._run(scenario)

    async def test_h8_the_recipients_only_way_in_outranks_our_own_refusal_before(self):
        """H8 (track pay-honest-end, plan v2 D2 winner (1) over (2), E9 + plan-recheck E13): LINE3. Alice's first split
        (given by the cell) puts two parts on alice-carol that together are all it can send: the second is refused by
        alice's own balance check (the cause of the unsent rest: our own limit), the first goes; the refused rest finds
        no path (alice-carol cannot carry it with carol's fee), so alice waits for the part in flight (R3). Carol, the
        last node before dave, refuses it at dave's only way in. Expected: the reason told is the plain «recipient
        unavailable» text — final, independent of our channels — not our own limit"""
        from electrum.lnutil import LOCAL
        from electrum.mpp_split import SplitConfig, SplitConfigRating
        self._setup()
        self._refuse('carol', ['TCF'])
        chan = self.graph.channels[('alice', 'carol')][0]
        can_send = chan.available_to_spend(LOCAL)
        p1 = can_send // 2
        p2 = can_send - p1
        orig = self.alice.suggest_payment_splits
        calls = []

        def suggest_payment_splits(*, amount_msat, **kwargs):
            calls.append(amount_msat)
            if len(calls) == 1:
                config = SplitConfig()
                config[(chan.channel_id, chan.node_id)] = [p1, p2]
                return [SplitConfigRating(config=config, rating=0)]
            return orig(amount_msat=amount_msat, **kwargs)
        self.alice.suggest_payment_splits = suggest_payment_splits

        async def scenario():
            self.offline['carol'] = True
            lnaddr, invoice = self._invoice(p1 + p2)
            result, log = await util.wait_for2(self.alice.pay_invoice(invoice), timeout=10)
            self.assertEqual(PLAIN, await self._reason(lnaddr.paymenthash))
            self.assertIs(False, result)
            self.assertEqual(['TEMPORARY_CHANNEL_FAILURE'], [x.failure_msg.code_name() for x in log])
            self.assertEqual(p1 + p2, calls[0])
            self.assertEqual(p2, calls[1] if len(calls) > 1 else None)  # the refused rest was split again
            raise Done()
        await self._run(scenario)
