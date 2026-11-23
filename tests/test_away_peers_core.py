"""Platurum (BR-141, track away-peers, plans v2-v4 + edits E1-E2 of the plan check v4): the core of the pause of a
wallet's Lightning peers while the app is away (electrum/lnworker.py: LNWallet.pause_peers / resume_peers /
why_peers_are_needed, the reconnect loop reestablish_peers_and_channels, the redial of a fresh Connect allowance).

Every cell is behaviour, on real MockLNWallet objects and real test channels (tests/lnhelpers.py, unchanged):
- K1, K1b, K1c: the REAL reconnect loop, run as a task; asyncio.sleep is sped up for the duration of the cell (the loop
  waits one second per round); spies wrap the loop's own calls (the real methods run underneath). K1 is the behaviour,
  K1b goes red without the round's check, K1c without the check before each channel.
- K2: pause_peers closes real peers (PeerInTests), the flag is set before the first close, a late peer is closed by
  the repeat; resume_peers only clears the flag.
- K3: an attempt spawned before the pause returns without dialling (both early returns), with its positive control.
- K4, K4b: why_peers_are_needed — a pay session, a sent HTLC, a channel open in progress; only OPEN/SHUTDOWN count.
- K5: the pause is not stored; a paused wallet stops.
- K6: who the repeat closes — a fresh Connect allowance keeps its node, and a busy channel keeps its peer, once per
  busy term (edit E2): unsettled HTLC, pending change, our add signed and not revoked.
- K7: the redial of a fresh Connect allowance in the REAL loop, with fakes only at lnworker's LNTransport and Peer.
The expected values are written here by hand from the plans' decisions, never read from the module.
"""
import asyncio
import time
from types import SimpleNamespace
from unittest import mock

from electrum import bitcoin, lnworker
from electrum.lnchannel import ChannelState, PeerState
from electrum.lntransport import LNPeerAddr
from electrum.lnutil import UpdateAddHtlc
from electrum.lnworker import ErrorAddingPeer
from electrum_ecc import ECPrivkey

from . import ElectrumTestCase
from .lnhelpers import create_test_channels, prepare_chans_and_peers_in_graph, PeerInTests, PutIntoOthersQueueTransport

_real_sleep = asyncio.sleep


def _node(n: int) -> bytes:
    return ECPrivkey(bytes([n]) * 32).get_public_key_bytes(compressed=True)


class _FastSleep:
    """asyncio.sleep, a hundred times faster; counts the loop's one-second waits (its rounds)"""

    def __init__(self):
        self.rounds = 0

    async def __call__(self, delay, *args, **kwargs):
        if delay == 1:
            self.rounds += 1
        await _real_sleep(min(delay, 1) / 100, *args, **kwargs)


def _htlc(n: int) -> UpdateAddHtlc:
    preimage = bytes([n]) * 32
    return UpdateAddHtlc(payment_hash=bitcoin.sha256(preimage), amount_msat=100_000_000, cltv_abs=5, timestamp=0)


def _transition(chan_a, chan_b):
    """the full commitment exchange, A signs first (as tests/test_lnchannel.py force_state_transition)"""
    chan_b.receive_new_commitment(*chan_a.sign_next_commitment())
    rev = chan_b.revoke_current_commitment()
    bob_sig, bob_htlc_sigs = chan_b.sign_next_commitment()
    chan_a.receive_revocation(rev)
    chan_a.receive_new_commitment(bob_sig, bob_htlc_sigs)
    chan_b.receive_revocation(chan_a.revoke_current_commitment())


class _LoopCase(ElectrumTestCase):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.lnw = self.create_mock_lnwallet(name='alice')
        self.lnw.lnpeermgr.network.daemon = None  # is_our_lnwallet reads it; MockNetwork has none
        self.other = self.create_mock_lnwallet(name='bob')
        self.loop_task = None
        self.sleep = _FastSleep()

    async def asyncTearDown(self):
        if self.loop_task is not None:
            self.loop_task.cancel()
        await self.lnw.taskgroup.cancel_remaining()
        await self.lnw.lnpeermgr.taskgroup.cancel_remaining()
        await super().asyncTearDown()

    def channel(self):
        chan, _other_side = create_test_channels(alice_lnwallet=self.lnw, bob_lnwallet=self.other)
        self.lnw._add_channel(chan)
        chan.peer_state = PeerState.DISCONNECTED
        return chan

    def start_loop(self):
        self.loop_task = asyncio.get_running_loop().create_task(self.lnw.reestablish_peers_and_channels())

    async def rounds(self, n: int):
        target = self.sleep.rounds + n
        for _ in range(2000):
            if self.sleep.rounds >= target:
                return
            await _real_sleep(0.001)
        raise AssertionError(f'the loop made {self.sleep.rounds} rounds, not {target}')  # a hang guard


class TestTheRealReconnectLoop(_LoopCase):

    async def test_k1_paused_no_attempt_then_resumed(self):
        """K1: the loop asks for the channel's peer every round; paused, it asks for nothing; resumed, it asks again"""
        self.channel()
        mgr = self.lnw.lnpeermgr
        with mock.patch.object(asyncio, 'sleep', self.sleep), \
                mock.patch.object(mgr, 'reestablish_peer_for_given_channel',
                                  wraps=mgr.reestablish_peer_for_given_channel) as given:
            self.start_loop()
            await self.rounds(2)
            self.assertGreaterEqual(given.await_count, 1)
            self.lnw.pause_peers()
            await self.rounds(1)  # a round that may have begun before the pause
            given.reset_mock()
            await self.rounds(3)
            self.assertEqual(0, given.await_count)
            self.lnw.resume_peers()
            await self.rounds(2)
            self.assertGreaterEqual(given.await_count, 1)

    async def test_k1b_the_round_check(self):
        """K1b: paused, the round does not even reach the zero-conf node (asked first in each round)"""
        mgr = self.lnw.lnpeermgr
        with mock.patch.object(asyncio, 'sleep', self.sleep), \
                mock.patch.object(mgr, 'reestablish_peer_for_zero_conf_trusted_node',
                                  wraps=mgr.reestablish_peer_for_zero_conf_trusted_node) as zero_conf:
            self.start_loop()
            await self.rounds(2)
            self.assertGreaterEqual(zero_conf.await_count, 1)
            self.lnw.pause_peers()
            await self.rounds(1)
            zero_conf.reset_mock()
            await self.rounds(3)
            self.assertEqual(0, zero_conf.await_count)

    async def test_k1c_a_pause_in_the_middle_of_a_round(self):
        """K1c: the pause lands while the round waits on the first channel: the second is not asked for"""
        self.channel()
        self.channel()
        mgr = self.lnw.lnpeermgr
        asked = []

        async def first_pauses(chan):
            asked.append(chan)
            self.lnw.pause_peers()
        with mock.patch.object(asyncio, 'sleep', self.sleep), \
                mock.patch.object(mgr, 'reestablish_peer_for_given_channel', side_effect=first_pauses):
            self.start_loop()
            await self.rounds(4)
        self.assertEqual(1, len(asked))


class TestPauseClosesThePeers(ElectrumTestCase):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.graph = prepare_chans_and_peers_in_graph(self)
        self.alice = self.graph.workers['alice']
        self.bob_id = self.graph.workers['bob'].node_keypair.pubkey
        self.chan = self.graph.channels[('alice', 'bob')][0]

    async def test_k2_flag_first_then_every_peer_closed_and_a_late_one_by_the_repeat(self):
        mgr = self.alice.lnpeermgr
        peer = mgr.peers[self.bob_id]
        seen = []
        real_close = peer.close_and_cleanup

        def close():
            seen.append(mgr.paused)
            real_close()
        peer.close_and_cleanup = close
        self.assertEqual(1, self.alice.pause_peers())
        self.assertEqual([True], seen)  # the flag was set before the close
        self.assertTrue(mgr.paused)
        self.assertEqual({}, dict(mgr.peers))
        self.assertEqual(PeerState.DISCONNECTED, self.chan.peer_state)
        late = PeerInTests(self.alice, self.bob_id, PutIntoOthersQueueTransport(self.alice.node_keypair, 'late'))
        mgr._peers[self.bob_id] = late  # a connection made while paused (another path)
        self.assertEqual(1, self.alice.pause_peers())
        self.assertEqual({}, dict(mgr.peers))
        self.assertTrue(mgr.paused)
        self.alice.resume_peers()
        self.assertFalse(mgr.paused)
        self.assertEqual({}, dict(mgr.peers))  # resume only clears the flag: the loop reconnects


class TestAnAttemptSpawnedBeforeThePause(_LoopCase):

    async def test_k3_given_channel(self):
        chan = self.channel()
        mgr = self.lnw.lnpeermgr
        addr = LNPeerAddr('10.0.2.2', 9735, chan.node_id)
        with mock.patch.object(chan, 'get_peer_addresses', return_value=[addr]), \
                mock.patch.object(mgr, '_add_peer', new_callable=mock.AsyncMock) as add_peer:
            mgr.paused = True
            await mgr._reestablish_peer_for_given_channel(chan)
            self.assertEqual(0, add_peer.await_count)
            mgr.paused = False  # the positive control: the same call, unpaused
            await mgr._reestablish_peer_for_given_channel(chan)
            add_peer.assert_awaited_once_with('10.0.2.2', 9735, chan.node_id)

    async def test_k3_zero_conf_node(self):
        mgr = self.lnw.lnpeermgr
        node = _node(7)
        self.lnw.config.ZEROCONF_TRUSTED_NODE = node.hex() + '@10.0.2.2:9735'
        with mock.patch.object(mgr, '_add_peer', new_callable=mock.AsyncMock) as add_peer:
            mgr.paused = True
            await mgr.reestablish_peer_for_zero_conf_trusted_node()
            self.assertEqual(0, add_peer.await_count)
            mgr.paused = False
            await mgr.reestablish_peer_for_zero_conf_trusted_node()
            add_peer.assert_awaited_once_with('10.0.2.2', 9735, node)


class TestWhyPeersAreNeeded(ElectrumTestCase):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.alice_lw = self.create_mock_lnwallet(name='alice')
        self.bob_lw = self.create_mock_lnwallet(name='bob')
        self.alice, self.bob = create_test_channels(alice_lnwallet=self.alice_lw, bob_lnwallet=self.bob_lw)
        self.alice_lw._add_channel(self.alice)

    async def test_k4_nothing(self):
        self.assertIsNone(self.alice_lw.why_peers_are_needed())

    async def test_k4_a_sent_htlc(self):
        htlc = _htlc(1)
        self.alice.add_htlc(htlc)
        self.bob.receive_htlc(htlc)
        self.assertEqual('a sent HTLC is unresolved', self.alice_lw.why_peers_are_needed())

    async def test_k4_a_pay_session_without_an_htlc_yet(self):
        self.alice_lw._paysessions[b'k' * 64] = SimpleNamespace(payment_hash=b'h' * 32)
        self.assertEqual('a payment is being sent', self.alice_lw.why_peers_are_needed())

    async def test_k4_an_open_in_progress_async(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def blocked_open(*args, **kwargs):
            started.set()
            await release.wait()
            raise Exception('the peer refused')  # the open fails
        with mock.patch.object(self.alice_lw, '_open_channel_with_peer', side_effect=blocked_open):
            task = asyncio.get_running_loop().create_task(self.alice_lw.open_channel_with_peer(None, 100_000))
            await asyncio.wait_for(started.wait(), 5)
            self.assertEqual('a channel is being opened', self.alice_lw.why_peers_are_needed())
            release.set()
            with self.assertRaises(Exception):
                await task
        self.assertIsNone(self.alice_lw.why_peers_are_needed())

    async def test_k4_an_open_in_progress_from_the_opener_thread(self):
        """the GUI's open: LNWallet.open_channel on the opener's thread, its add_peer included"""
        import threading
        inside = threading.Event()
        release = threading.Event()

        def blocked_open(**kwargs):
            inside.set()
            release.wait(5)
            raise Exception('add peer timed out')
        with mock.patch.object(self.alice_lw, '_open_channel', side_effect=blocked_open):
            fut = asyncio.get_running_loop().run_in_executor(
                None, lambda: self.alice_lw.open_channel(
                    connect_str='x', funding_tx=None, funding_sat=100_000, push_amt_sat=0))
            await asyncio.get_running_loop().run_in_executor(None, inside.wait, 5)
            self.assertEqual('a channel is being opened', self.alice_lw.why_peers_are_needed())
            release.set()
            with self.assertRaises(Exception):
                await fut
        self.assertIsNone(self.alice_lw.why_peers_are_needed())

    async def test_k4b_only_channels_that_can_settle_offchain(self):
        htlc = _htlc(2)
        self.alice.add_htlc(htlc)
        self.bob.receive_htlc(htlc)
        _transition(self.alice, self.bob)
        self.alice_lw._paysessions[b'k' * 64] = SimpleNamespace(payment_hash=htlc.payment_hash)
        for state, reason in ((ChannelState.OPEN, 'a sent HTLC is unresolved'),
                              (ChannelState.SHUTDOWN, 'a sent HTLC is unresolved'),
                              (ChannelState.FORCE_CLOSING, None),
                              (ChannelState.CLOSED, None)):
            with self.subTest(state=state), mock.patch.object(self.alice, 'get_state', return_value=state):
                self.assertEqual(reason, self.alice_lw.why_peers_are_needed())


class TestNotStored(ElectrumTestCase):

    async def test_k5_a_new_wallet_starts_unpaused(self):
        lnw = self.create_mock_lnwallet(name='alice')
        lnw.pause_peers()
        self.assertTrue(lnw.lnpeermgr.paused)
        again = self.create_mock_lnwallet(name='alice')
        self.assertIs(False, again.lnpeermgr.paused)

    async def test_k5b_a_paused_wallet_stops(self):
        graph = prepare_chans_and_peers_in_graph(self)
        alice = graph.workers['alice']
        alice.pause_peers()
        await asyncio.wait_for(alice.stop(), 10)  # a hang guard
        self.assertTrue(alice.lnpeermgr.stopping_soon)


class TestWhoTheRepeatCloses(ElectrumTestCase):
    """K6 (plan v3 D7', v4 D1''' and edit E2): bob is alice's channel peer; alice's wallet is paused"""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.graph = prepare_chans_and_peers_in_graph(self)
        self.alice_lw = self.graph.workers['alice']
        self.bob_id = self.graph.workers['bob'].node_keypair.pubkey
        self.alice = self.graph.channels[('alice', 'bob')][0]
        self.bob = self.graph.channels[('bob', 'alice')][0]
        self.allowances = self.alice_lw.incoming_channel_allowances

    def connected(self) -> bool:
        return self.bob_id in self.alice_lw.lnpeermgr.peers

    def terms(self):
        return (self.alice.has_unsettled_htlcs(),
                self.alice.has_pending_changes(lnworker.LOCAL) or self.alice.has_pending_changes(lnworker.REMOTE),
                bool(self.alice.hm.get_all_not_irrevocably_removed_htlcs(htlc_proposer=lnworker.LOCAL)))

    async def test_k6_a_fresh_allowance_keeps_its_node_free_or_taken(self):
        self.allowances.set(self.bob_id, True)
        self.assertEqual(0, self.alice_lw.pause_peers())
        self.assertTrue(self.connected())
        self.assertIsNotNone(self.allowances.take(self.bob_id))  # an open from bob in negotiation
        self.assertEqual(0, self.alice_lw.pause_peers())
        self.assertTrue(self.connected())

    async def test_k6_a_stale_allowance_does_not(self):
        self.allowances.set(self.bob_id, True)
        self.allowances._allowed[self.bob_id].created = time.time() - 601
        self.assertEqual(1, self.alice_lw.pause_peers())
        self.assertFalse(self.connected())

    async def test_k6_a_spent_allowance_does_not(self):
        self.allowances.set(self.bob_id, True)
        entry = self.allowances.take(self.bob_id)
        self.allowances.finish(self.bob_id, entry, accepted=True)
        self.assertEqual(1, self.alice_lw.pause_peers())
        self.assertFalse(self.connected())

    async def spent_and_paused(self):
        self.allowances.set(self.bob_id, True)
        self.assertEqual(0, self.alice_lw.pause_peers())  # kept while fresh
        entry = self.allowances.take(self.bob_id)
        self.allowances.finish(self.bob_id, entry, accepted=True)  # bob's channel is stored: spent

    async def test_k6_busy_unsettled_htlc_keeps_the_peer_until_settled(self):
        await self.spent_and_paused()
        preimage = bytes([3]) * 32
        htlc = UpdateAddHtlc(payment_hash=bitcoin.sha256(preimage), amount_msat=100_000_000, cltv_abs=5, timestamp=0)
        htlc_id = self.bob.add_htlc(htlc).htlc_id  # bob pays alice
        self.alice.receive_htlc(htlc)
        _transition(self.bob, self.alice)
        self.assertEqual((True, False, False), self.terms())  # only the first term
        self.assertEqual(0, self.alice_lw.pause_peers())
        self.assertTrue(self.connected())
        self.alice.settle_htlc(preimage, htlc_id)
        self.bob.receive_htlc_settle(preimage, htlc_id)
        _transition(self.alice, self.bob)
        self.assertEqual((False, False, False), self.terms())
        self.assertEqual(1, self.alice_lw.pause_peers())  # settled: the next repeat closes it
        self.assertFalse(self.connected())

    async def test_k6_busy_pending_change(self):
        await self.spent_and_paused()
        htlc = _htlc(4)
        self.bob.add_htlc(htlc)
        self.alice.receive_htlc(htlc)  # proposed to alice, not yet signed
        self.assertEqual((False, True, False), self.terms())  # only the second term
        self.assertEqual(0, self.alice_lw.pause_peers())
        self.assertTrue(self.connected())

    async def test_k6_busy_our_add_signed_not_revoked(self):
        await self.spent_and_paused()
        htlc = _htlc(5)
        self.alice.add_htlc(htlc)
        self.bob.receive_htlc(htlc)
        self.bob.receive_new_commitment(*self.alice.sign_next_commitment())  # signed by alice, bob has not revoked
        self.assertEqual((False, False, True), self.terms())  # only the third term
        self.assertEqual(0, self.alice_lw.pause_peers())
        self.assertTrue(self.connected())

    async def test_k6_a_stale_allowance_with_a_busy_channel_keeps_the_peer(self):
        await self.spent_and_paused()
        htlc = _htlc(6)
        self.bob.add_htlc(htlc)
        self.alice.receive_htlc(htlc)
        self.allowances.set(self.bob_id, True)
        self.allowances._allowed[self.bob_id].created = time.time() - 601
        self.assertEqual(0, self.alice_lw.pause_peers())
        self.assertTrue(self.connected())


class _FakeTransport:
    def __init__(self, privkey, peer_addr, *, e_proxy=None):
        self.peer_addr = peer_addr

    def close(self):
        pass


class TestTheRedialOfAConnectAllowance(_LoopCase):
    """K7 (plan v3 D7', v4 J3): the real loop and the real _add_peer; fakes only at lnworker's LNTransport and Peer"""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.node = _node(9)
        self.addr = LNPeerAddr('10.0.2.2', 9735, self.node)
        self.dials = []
        self.fail_dials = False
        case = self

        class FakePeer:
            def __init__(self, lnw, node_id, transport):
                self.lnworker = lnw
                self.pubkey = node_id
                self.transport = transport
                case.dials.append((transport.peer_addr.host, transport.peer_addr.port, node_id))

            async def main_loop(self):
                if case.fail_dials:
                    self.close_and_cleanup()  # the connection fails at once

            def is_initialized(self):
                return True

            def close_and_cleanup(self):
                self.lnworker.lnpeermgr.peer_closed(self)
        self.patches = [mock.patch.object(lnworker, 'LNTransport', _FakeTransport),
                        mock.patch.object(lnworker, 'Peer', FakePeer),
                        mock.patch.object(asyncio, 'sleep', self.sleep)]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self):
        if self.loop_task is not None:
            self.loop_task.cancel()
        self.lnw.lnpeermgr._peers.clear()  # the fake peers do not take part in the wallet's stop
        for p in reversed(self.patches):
            p.stop()
        await super().asyncTearDown()

    def allow(self, node=None, tried_ago=10.0):
        node = node or self.node
        self.lnw.incoming_channel_allowances.set(node, True)
        addr = LNPeerAddr('10.0.2.2', 9735, node)
        self.lnw.lnpeermgr._last_tried_addr[addr] = (time.time() - tried_ago, 0)  # Connect dialled it before

    async def test_k7_i_a_fresh_allowance_not_connected_is_dialled_at_its_last_address(self):
        self.allow()
        self.start_loop()
        await self.rounds(3)
        self.assertEqual([('10.0.2.2', 9735, self.node)], self.dials)
        self.assertIn(self.node, self.lnw.lnpeermgr.peers)

    async def test_k7_ii_a_stale_peer_closed_after_resume_is_dialled_again(self):
        self.allow()
        self.lnw.pause_peers()  # away; the fresh allowance keeps nothing here: not connected
        self.start_loop()
        await self.rounds(3)
        self.assertEqual([], self.dials)  # paused: no dial
        self.lnw.resume_peers()
        await self.rounds(3)
        self.assertEqual(1, len(self.dials))
        peer = self.lnw.lnpeermgr.peers[self.node]
        peer.close_and_cleanup()  # the old connection turns out dead
        self.lnw.lnpeermgr._last_tried_addr[self.addr] = (time.time() - 1000, 0)
        await self.rounds(3)
        self.assertEqual(2, len(self.dials))

    async def test_k7_iii_a_raising_dial_leaves_the_loop_and_the_task_group_alive(self):
        own = self.lnw.node_keypair.pubkey  # _add_peer raises ErrorAddingPeer: «cannot connect to self»
        self.allow(node=own)
        mgr = self.lnw.lnpeermgr
        main = asyncio.get_running_loop().create_task(mgr.main_loop())  # the group's REAL life
        sentinel = await mgr.taskgroup.spawn(asyncio.Event().wait())
        raised = []
        real_add_peer = mgr._add_peer

        async def recording(*args, **kwargs):
            try:
                return await real_add_peer(*args, **kwargs)
            except Exception as e:
                raised.append(e)
                raise
        with mock.patch.object(mgr, '_add_peer', side_effect=recording):
            self.start_loop()
            await self.rounds(3)
        self.assertEqual([ErrorAddingPeer], [type(e) for e in raised])
        self.assertFalse(sentinel.done())  # the group was not torn down by the error
        self.assertFalse(self.loop_task.done())
        self.assertFalse(main.done())
        main.cancel()

    async def test_k7_iv_a_failed_dial_waits_for_the_backoff(self):
        self.fail_dials = True
        self.allow()
        self.start_loop()
        await self.rounds(3)
        self.assertEqual(1, len(self.dials))
        self.assertNotIn(self.node, self.lnw.lnpeermgr.peers)
        await self.rounds(20)  # rounds inside the backoff
        self.assertEqual(1, len(self.dials))
        _ts, attempts = self.lnw.lnpeermgr._last_tried_addr[self.addr]
        self.lnw.lnpeermgr._last_tried_addr[self.addr] = (time.time() - 1000, attempts)  # the backoff has passed
        await self.rounds(3)
        self.assertEqual(2, len(self.dials))

    async def test_k7_v_stale_spent_or_paused_is_not_dialled(self):
        stale, spent, paused_node = _node(10), _node(11), _node(12)
        self.allow(node=stale)
        self.lnw.incoming_channel_allowances._allowed[stale].created = time.time() - 601
        self.allow(node=spent)
        entry = self.lnw.incoming_channel_allowances.take(spent)
        self.lnw.incoming_channel_allowances.finish(spent, entry, accepted=True)
        self.start_loop()
        await self.rounds(3)
        self.assertEqual([], self.dials)
        self.lnw.pause_peers()
        self.allow(node=paused_node)
        await self.rounds(3)
        self.assertEqual([], self.dials)

