"""Platurum, track state-behind (BR-328), plan v2 + edits E1-E5 of its check: a channel whose saved state in a backup place
is NEWER than this wallet's — «behind» — gets no own force-close on any path, and «Request» lets the node prove it first.

Behaviour, on the core's real objects: channels made by tests/lnhelpers.create_test_channels and moved by the core's
commitment steps, the lnpeer harness of tests/test_lnpeer.py (two Peers over an in-memory transport), MockNetwork whose
broadcasts land in `network.tx_queue`. The mark is set through the product's own LNWallet.note_channels_behind. The
expected values come from outside the code under test: the close options as upstream defines them for each state, typed
here; ctns counted from the steps a cell makes; the brief's acceptance items.

- TestTheOptions (C2): get_close_options per state × peer state, without the mark, with it, inert, mid-update.
- TestTheRefusals (C3, C5, C5b, C6, C7, R-CTX): every path that publishes our commitment refuses a behind channel and
  works as before for the others.
- TestTheMark (C9, C9-merge, C9-node, C11): one channel's mark never touches another; never lowered; another node's
  record is no mark; the product's save.
- TestTheRequest (C7b, C7c, C7d, E1, R-NODEFIRST, R-RESTART): «Request» on a behind channel — the node's proof first, the
  request after it, the flag dropped at CLOSED.

Fix round 1 (reviews A and B of tip c31579d24; A's and B's probes taken as cells):
- TestTheRequest (A1 = B1): a press on a behind channel already WE_ARE_TOXIC (R-RESTART's «the person presses again»,
  after a rebuilt Channel and the proof) or already REQUESTED_FCLOSE sets the upstream flag, opens the loop's gate, and
  the next round sends the request.
- TestTheRequest (B3): a channel not proven behind (no mark; an inert mark), node offline: the upstream flag.
- TestTheMark C11 (B4): reads the wallet file the product wrote, instead of catching the call to save_db.
- next_round (found while writing them): the graph harness re-opens every channel it is given, so the round after a
  proof ran on an OPEN channel; it now runs on the states the channels had.
"""
import asyncio
import os
from unittest import mock

from electrum import util
from electrum.commands import Commands
from electrum.lnchannel import ChannelState, PeerState, ChanCloseOption, Channel
from electrum.lnpeer import Peer
from electrum.lnsweep import sweep_their_ctx
from electrum.lnutil import LOCAL, REMOTE, UpdateAddHtlc
from electrum.lnworker import ChannelBehind
from electrum.crypto import sha256
from electrum.util import OldTaskGroup
from electrum.interface import GracefulDisconnect
from electrum.storage import WalletStorage
from electrum.wallet_db import WalletDB

from . import restore_wallet_from_text__for_unittest
from . import test_lnpeer as _lp
from .channel_backup_helpers import AnyKeystoreFactory, ELECTRUM_WORDS, _config, _finish
from .lnhelpers import create_test_channels
from .test_lnchannel import force_state_transition

COOP, REQUEST, LOCAL_FC = ChanCloseOption.COOP_CLOSE, ChanCloseOption.REQUEST_REMOTE_FCLOSE, ChanCloseOption.LOCAL_FCLOSE
CS = ChannelState


def pay_and_settle(a: Channel, b: Channel, tag: bytes) -> None:
    """one payment a → b, settled: each side's local ctn grows by 2"""
    preimage = tag * 32
    htlc = UpdateAddHtlc(payment_hash=sha256(preimage), amount_msat=10_000_000, cltv_abs=5, timestamp=0)
    a_id = a.add_htlc(htlc).htlc_id
    b_id = b.receive_htlc(htlc).htlc_id
    force_state_transition(a, b)
    b.settle_htlc(preimage, b_id)
    a.receive_htlc_settle(preimage, a_id)
    force_state_transition(b, a)


class _Behind(_lp.TestPeer):

    def wallets(self):
        alice, bob = self.prepare_lnwallets(self.GRAPH_DEFINITIONS['single_chan']).values()
        return alice, bob

    def channels(self, alice, bob, seed=None):
        a, b = create_test_channels(alice_lnwallet=alice, bob_lnwallet=bob, random_seed=seed or os.urandom(32))
        alice._add_channel(a)
        return a, b

    @staticmethod
    def mark(w, chan, ctn, final=False, node=None):
        return w.note_channels_behind({chan.channel_id: (ctn, final, chan.node_id if node is None else node)})

    def prepare_peers(self, alice_channel, bob_channel):  # as TestPeerDirect (not imported: its tests would run here)
        graph = self.prepare_chans_and_peers_in_graph(
            self.GRAPH_DEFINITIONS['single_chan'],
            channels={('alice', 'bob'): [alice_channel], ('bob', 'alice'): [bob_channel]},
        )
        p1, p2 = graph.peers.values()
        w1, w2 = graph.workers.values()
        return p1, p2, w1, w2

    @staticmethod
    def sent(w) -> int:
        return w.network.tx_queue.qsize()


class TestTheOptions(_Behind):
    """C2: the close options, typed per state (upstream lnchannel.get_close_options) — without a mark exactly today's"""

    async def test_the_matrix(self):
        alice, bob = self.wallets()
        a, b = self.channels(alice, bob)
        pay_and_settle(a, b, b'\x01')
        self.assertEqual(2, a.get_latest_ctn(LOCAL))
        rows = [  # (state, peer state, options without a mark, options with a mark at ctn 4)
            (CS.OPEN, PeerState.DISCONNECTED, [LOCAL_FC], [REQUEST]),
            (CS.OPEN, PeerState.GOOD, [COOP, REQUEST, LOCAL_FC], [COOP, REQUEST]),
            (CS.FUNDED, PeerState.DISCONNECTED, [LOCAL_FC], [REQUEST]),
            (CS.SHUTDOWN, PeerState.DISCONNECTED, [LOCAL_FC], [REQUEST]),
            (CS.REQUESTED_FCLOSE, PeerState.DISCONNECTED, [LOCAL_FC], [REQUEST]),
            (CS.WE_ARE_TOXIC, PeerState.BAD, [REQUEST], [REQUEST]),
            (CS.FORCE_CLOSING, PeerState.DISCONNECTED, [], []),  # R-FC: no Request either
            (CS.CLOSED, PeerState.DISCONNECTED, [], []),
        ]
        got_plain, got_marked = [], []
        for state, peer, _plain, _marked in rows:
            a._state, a.peer_state = state, peer
            got_plain.append(a.get_close_options())
        self.mark(alice, a, 4)
        for state, peer, _plain, _marked in rows:
            a._state, a.peer_state = state, peer
            got_marked.append(a.get_close_options())
        self.assertEqual([r[2] for r in rows], got_plain)
        self.assertEqual([r[3] for r in rows], got_marked)

    async def test_an_inert_mark_gives_local_back(self):  # C2-inert: the falsifier of a stale mark (plan v2 D2)
        alice, bob = self.wallets()
        a, b = self.channels(alice, bob)
        pay_and_settle(a, b, b'\x01')  # our local ctn 2
        got = []
        for ctn, final in ((2, False), (2, True), (1, True), (3, False)):
            a.storage.pop(Channel.BEHIND_KEY, None)
            self.mark(alice, a, ctn, final)
            got.append((ctn, final, a.is_behind(), LOCAL_FC in a.get_close_options()))
        self.assertEqual([(2, False, False, True), (2, True, True, False), (1, True, False, True), (3, False, True, False)],
                         got)

    async def test_mid_update_compares_our_local_ctn(self):  # F9: LOCAL ≠ REMOTE
        alice, bob = self.wallets()
        a, b = self.channels(alice, bob)
        htlc = UpdateAddHtlc(payment_hash=sha256(b'\x02' * 32), amount_msat=10_000_000, cltv_abs=5, timestamp=0)
        a.add_htlc(htlc)
        b.receive_htlc(htlc)
        b.receive_new_commitment(*a.sign_next_commitment())  # our REMOTE ctn moved, our LOCAL not yet
        self.assertEqual((0, 1), (a.get_latest_ctn(LOCAL), a.get_latest_ctn(REMOTE)))
        a.peer_state = PeerState.DISCONNECTED
        self.mark(alice, a, 1)
        self.assertEqual((True, [REQUEST]), (a.is_behind(), a.get_close_options()))


class TestTheRefusals(_Behind):
    """C3, C5, C5b, C6, C7, R-CTX: every caller that would publish our commitment"""

    async def test_c3_force_close_channel(self):
        alice, bob = self.wallets()
        a, b = self.channels(alice, bob)
        a2, b2 = self.channels(alice, bob)
        self.mark(alice, a, 1)
        ctx_txid = a.get_latest_commitment(LOCAL).txid()
        with self.assertRaises(ChannelBehind) as ctx:
            await alice.force_close_channel(a.channel_id)
        self.assertEqual((CS.OPEN, 0, None, True),
                         (a.get_state(), self.sent(alice), alice.wallet.adb.db.get_transaction(ctx_txid),
                          isinstance(ctx.exception, util.UserFacingException)))
        # contrast: a channel not behind closes as today
        txid = await alice.force_close_channel(a2.channel_id)
        self.assertEqual((CS.FORCE_CLOSING, 1, a2.get_latest_commitment(LOCAL).txid()), (a2.get_state(), self.sent(alice), txid))

    async def test_c5_schedule_force_closing_is_finished_and_silent(self):
        alice, bob = self.wallets()
        a, b = self.channels(alice, bob)
        a2, b2 = self.channels(alice, bob)
        self.mark(alice, a, 1)
        f = alice.schedule_force_closing(a.channel_id)
        self.assertEqual((True, False, CS.OPEN, 0), (f.done(), f.result(), a.get_state(), self.sent(alice)))
        f2 = alice.schedule_force_closing(a2.channel_id)
        self.assertEqual(CS.FORCE_CLOSING, a2.get_state())  # «the state is set immediately» (upstream's promise)
        await f2
        self.assertEqual(1, self.sent(alice))

    async def _expiring(self, alice, a, b):
        """an HTLC we offered, committed on both sides, its deadline passed: the core's own predicate says «close»"""
        htlc = UpdateAddHtlc(payment_hash=sha256(b'\x03' * 32), amount_msat=10_000_000, cltv_abs=100, timestamp=0)
        a.add_htlc(htlc)
        b.receive_htlc(htlc)
        force_state_transition(a, b)
        alice.instantiation_timestamp = 0  # past the grace time after a start
        return 100_000

    async def test_c5_the_expiring_htlc_path(self):  # the expiring-HTLC branch of handle_onchain_state (F6)
        alice, bob = self.wallets()
        a, b = self.channels(alice, bob)
        a2, b2 = self.channels(alice, bob)
        height = await self._expiring(alice, a, b)
        await self._expiring(alice, a2, b2)
        self.mark(alice, a, a.get_latest_ctn(LOCAL) + 1)
        with mock.patch.object(alice.wallet.adb, 'get_local_height', return_value=height):
            self.assertEqual((True, True), (a.should_be_closed_due_to_expiring_htlcs(height),
                                            a2.should_be_closed_due_to_expiring_htlcs(height)))
            await alice.handle_onchain_state(a)
            self.assertEqual((CS.OPEN, 0), (a.get_state(), self.sent(alice)))
            await alice.handle_onchain_state(a2)  # contrast: not behind → closed and broadcast
            self.assertEqual((CS.FORCE_CLOSING, 1), (a2.get_state(), self.sent(alice)))

    async def test_c5b_the_rebroadcast(self):  # the FORCE_CLOSING branch of handle_onchain_state
        alice, bob = self.wallets()
        a, b = self.channels(alice, bob)
        a2, b2 = self.channels(alice, bob)
        for chan in (a, a2):
            chan._state = CS.FORCE_CLOSING  # a force-close tried before the mark: the tx only local (TX_HEIGHT_LOCAL)
            alice.wallet.adb.add_transaction(chan.force_close_tx(), allow_unrelated=True)
        self.mark(alice, a, 1)
        await alice.handle_onchain_state(a)
        self.assertEqual(0, self.sent(alice))
        await alice.handle_onchain_state(a2)
        self.assertEqual(1, self.sent(alice))

    async def test_c6_the_command(self):
        alice, bob = self.wallets()
        a, b = self.channels(alice, bob)
        self.mark(alice, a, 1)
        cmds = Commands(config=alice.config)
        point = a.funding_outpoint.to_str()
        with self.assertRaises(util.UserFacingException) as ctx:
            await cmds.close_channel(point, force=True, wallet=alice.wallet)
        self.assertEqual((f'Refusing to force-close channel {a.channel_id.hex()}: a backup of this wallet holds a newer '
                          f'state of it, so the latest state this wallet has is revoked and publishing it would lose the '
                          f'funds. Ask the node to close the channel (request_force_close).', CS.OPEN, 0),
                         (str(ctx.exception), a.get_state(), self.sent(alice)))
        # R-CTX (recorded): the expert's raw command still hands the signed commitment over; it publishes nothing
        raw = await cmds.get_channel_ctx(point, iknowwhatimdoing=True, wallet=alice.wallet)
        self.assertEqual((a.force_close_tx().serialize(), 0), (raw, self.sent(alice)))

    async def test_c7_the_peer_wrapper(self):  # Peer.schedule_force_closing and one of its callers (on_error)
        alice, bob = self.wallets()
        a, b = create_test_channels(alice_lnwallet=alice, bob_lnwallet=bob, random_seed=os.urandom(32))
        p1, p2, w1, w2 = self.prepare_peers(a, b)
        self.mark(w1, a, 1)
        with mock.patch.object(w1, 'schedule_force_closing', wraps=w1.schedule_force_closing) as core:
            p1.schedule_force_closing(a.channel_id)
            with self.assertRaises(GracefulDisconnect):
                p1.on_error({'channel_id': a.channel_id, 'data': b'', 'len': 0})
            self.assertEqual((CS.OPEN, 0, 0), (a.get_state(), core.call_count, self.sent(w1)))
            a.storage.pop(Channel.BEHIND_KEY)  # contrast: the same calls on a channel not behind
            p1.schedule_force_closing(a.channel_id)
            self.assertEqual((CS.FORCE_CLOSING, 1), (a.get_state(), core.call_count))


class TestTheMark(_Behind):
    """C9, C9-merge, C9-node, C11"""

    async def test_c9_one_channel_never_touches_another(self):
        alice, bob = self.wallets()
        x, bx = self.channels(alice, bob)
        y, by = self.channels(alice, bob)
        x.peer_state = y.peer_state = PeerState.DISCONNECTED
        self.mark(alice, x, 1)
        self.assertEqual(((True, [REQUEST]), (False, [LOCAL_FC])),
                         ((x.is_behind(), x.get_close_options()), (y.is_behind(), y.get_close_options())))

    async def test_c9_merge_never_lowers(self):
        alice, bob = self.wallets()
        x, bx = self.channels(alice, bob)
        got = []
        for ctn, final in ((9, False), (7, False), (9, True), (9, False), (8, True), (10, False)):
            changed = self.mark(alice, x, ctn, final)
            got.append((bool(changed), dict(x.storage[Channel.BEHIND_KEY])))
        self.assertEqual([(True, {'ctn': 9, 'final': False}), (False, {'ctn': 9, 'final': False}),
                          (True, {'ctn': 9, 'final': True}), (False, {'ctn': 9, 'final': True}),
                          (False, {'ctn': 9, 'final': True}), (True, {'ctn': 10, 'final': False})], got)

    async def test_c9_node_another_nodes_record_is_no_mark(self):  # F7
        alice, bob = self.wallets()
        x, bx = self.channels(alice, bob)
        other = bytes([3]) + b'\x55' * 32
        got = [self.mark(alice, x, 5, node=other), x.is_behind(), alice.note_channels_behind({x.channel_id: (5, False, None)}),
               x.is_behind(), self.mark(alice, x, 5), x.is_behind()]
        self.assertEqual([[], False, [], False, [x.channel_id], True], got)

    async def test_c11_the_product_saves_it(self):
        """F9 (fix round 1: review B4): the mark is in the wallet FILE as the product left it — a wallet over a file, the
        channel put into its db by the product's add_new_channel, the file read afresh before and after the mark"""
        path = os.path.join(self.electrum_path, 'alice-file')
        config = _config(self, self.TEST_ANCHOR_CHANNELS)
        alice = _finish(self, restore_wallet_from_text__for_unittest(
            ELECTRUM_WORDS, path=path, passphrase='alice', password=None, config=config,
            wallet_factory=AnyKeystoreFactory, encrypt_file=False)['wallet'], config, None)
        bob = self.create_mock_lnwallet(name='bob')
        temp, _b = create_test_channels(alice_lnwallet=alice, bob_lnwallet=bob, random_seed=os.urandom(32))
        x = alice.add_new_channel(temp)
        events = []

        def on_channel(wallet, chan):  # a strong reference: callbacks are held weakly
            events.append(chan.channel_id)
        util.register_callback(on_channel, ['channel'])
        self.addCleanup(util.unregister_callback, on_channel)

        def in_the_file():
            db = WalletDB(WalletStorage(path).read(), storage=None, upgrade=True)
            return dict(db.get_dict('channels')[x.channel_id.hex()].get(Channel.BEHIND_KEY) or {})
        before = in_the_file()
        self.mark(alice, x, 4, True)
        self.mark(alice, x, 4, True)  # unchanged: nothing
        await asyncio.sleep(0.05)  # the callback runs on the loop
        self.assertEqual(({}, {'ctn': 4, 'final': True}, [x.channel_id]), (before, in_the_file(), events))


class TestTheRequest(_Behind):
    """«Request» on a behind channel (plan v2 D4/D6, edits E1, E5): the node proves it first, the request follows"""

    def old_and_new(self):
        """Bob and Alice two steps ahead; Alice's wallet holds the copy from before them (its channel object a0)"""
        seed = os.urandom(32)
        alice, bob = self.wallets()
        a, b = create_test_channels(alice_lnwallet=alice, bob_lnwallet=bob, random_seed=seed)
        a0, _b0 = create_test_channels(alice_lnwallet=alice, bob_lnwallet=bob, random_seed=seed)  # identical
        pay_and_settle(a, b, b'\x04')
        alice._add_channel(a0)
        a0.peer_state = PeerState.DISCONNECTED  # the old copy, freshly loaded: no link yet
        self.assertEqual((0, 2), (a0.get_latest_ctn(LOCAL), a.get_latest_ctn(LOCAL)))
        return alice, bob, a, b, a0

    async def reestablish(self, a0, b, *, timeout=5, before=None):
        """the reestablish of the two sides; Bob's message only after Alice's task moved (E5: the order is forced).
        prepare_peers makes NEW workers (the channel's lnworker changes): `before(w1)` runs on Alice's new one"""
        p1, p2, w1, w2 = self.prepare_peers(a0, b)
        if before is not None:
            before(w1)
        for chan in (a0, b):
            chan.peer_state = PeerState.DISCONNECTED

        async def alice_sends():
            await p1.reestablish_channel(a0)

        async def bob_sends():
            while a0.get_state() == CS.OPEN and a0.peer_state == PeerState.DISCONNECTED:
                await asyncio.sleep(0.01)
            await p2.reestablish_channel(b)
        try:
            async with util.async_timeout(timeout):
                async with OldTaskGroup() as group:
                    await group.spawn(p1._message_loop())
                    await group.spawn(p1.htlc_switch())
                    await group.spawn(p2._message_loop())
                    await group.spawn(p2.htlc_switch())
                    await group.spawn(alice_sends)
                    await group.spawn(bob_sends)
        except (GracefulDisconnect, asyncio.TimeoutError, TimeoutError):
            pass
        return p1, p2, w1, w2

    async def next_round(self, a0, b):
        """the next reconnect round, as the loop runs it once its gate is open: what Alice sends («init» left out). The
        graph harness re-opens every channel it is given (FUNDED, then mark_open): the round runs on the states the two
        channels had before it"""
        states = (a0.get_state(), b.get_state())
        p1, p2, w1, w2 = self.prepare_peers(a0, b)
        a0._state, b._state = states
        sent = []
        real_send = p1.send_message
        p1.send_message = lambda name, **kw: (sent.append((name, kw.get('next_commitment_number'))), real_send(name, **kw))[1]
        try:
            async with util.async_timeout(3):
                async with OldTaskGroup() as group:
                    await group.spawn(p1._message_loop())
                    await group.spawn(p2._message_loop())
                    await group.spawn(p1.reestablish_channel(a0))
                    await group.spawn(p2.reestablish_channel(b))
        except (GracefulDisconnect, asyncio.TimeoutError, TimeoutError):
            pass
        return [m for m in sent if m[0] != 'init']

    def money(self, a0, b):
        ctx = b.force_close_tx()
        their_ctn = b.get_latest_ctn(LOCAL)
        sweeps = sweep_their_ctx(chan=a0, ctx=ctx)
        names = sorted(s.name for s in (sweeps or {}).values())
        return their_ctn, a0.get_data_loss_protect_remote_pcp(their_ctn) is not None, 'their_ctx_to_remote' in names

    async def test_c7b_request_offline_lets_the_node_prove_first(self):
        alice, bob, a, b, a0 = self.old_and_new()
        self.mark(alice, a0, a.get_latest_ctn(LOCAL))
        hook = []

        def install(w1):
            real = w1._behind_request_hook

            def recording(chan):  # E5: at the hook the node's point is already stored
                hook.append((chan.get_state(), bool(chan.data_loss_protect_remote_pcp)))
                return real(chan)
            w1._behind_request_hook = recording
        await alice.request_force_close(a0.channel_id)  # no peer: «Request» pressed offline
        pressed = (a0.should_request_force_close, getattr(a0, 'request_after_proof', None))
        await self.reestablish(a0, b, before=install)
        their_ctn, point, swept = self.money(a0, b)
        self.assertEqual(((False, True), (CS.WE_ARE_TOXIC, 2, True, True, True)),
                         (pressed, (a0.get_state(), their_ctn, point, swept, a0.should_request_force_close)))
        self.assertIn((CS.WE_ARE_TOXIC, True), hook)

    async def test_c7c_the_request_goes_out_after_the_proof(self):
        alice, bob, a, b, a0 = self.old_and_new()
        self.mark(alice, a0, a.get_latest_ctn(LOCAL))
        await alice.request_force_close(a0.channel_id)
        await self.reestablish(a0, b)
        self.assertEqual(True, a0.should_request_force_close)
        # the next round, as the loop runs it: gated by should_try_to_reestablish_peer
        a0.peer_state = PeerState.DISCONNECTED  # as LNPeerManager does after the disconnect
        self.assertTrue(a0.should_try_to_reestablish_peer())
        sent = await self.next_round(a0, b)
        self.assertEqual(([('channel_reestablish', 0), ('error', None)], False, CS.WE_ARE_TOXIC),
                         (sent[:2], a0.should_request_force_close, a0.get_state()))

    async def test_c7c_contrast_no_press_no_flag(self):  # upstream: the proof alone sets no flag
        alice, bob, a, b, a0 = self.old_and_new()
        self.mark(alice, a0, a.get_latest_ctn(LOCAL))
        await self.reestablish(a0, b)
        self.assertEqual((CS.WE_ARE_TOXIC, False), (a0.get_state(), a0.should_request_force_close))

    async def test_c7d_a_good_peer_gets_the_upstream_request(self):  # a false mark keeps every way to close
        alice, bob = self.wallets()
        a, b = self.channels(alice, bob)
        self.mark(alice, a, 1)
        a.peer_state = PeerState.GOOD
        await alice.request_force_close(a.channel_id)
        self.assertEqual((True, None), (a.should_request_force_close, getattr(a, 'request_after_proof', None)))

    async def test_e1_closed_drops_the_flag(self):
        alice, bob, a, b, a0 = self.old_and_new()
        self.mark(alice, a0, a.get_latest_ctn(LOCAL))
        await alice.request_force_close(a0.channel_id)
        await self.reestablish(a0, b)
        flag_at_proof = a0.should_request_force_close
        a0.peer_state = PeerState.DISCONNECTED
        a0.set_state(CS.CLOSED)  # the node's commitment mined, before the next reconnect
        self.assertEqual((True, False, False), (flag_at_proof, a0.should_request_force_close,
                                                a0.should_try_to_reestablish_peer()))

    async def test_r_nodefirst_recorded(self):  # E3 (BR-329): the node closes before any proof — no point, to_remote is swept
        alice, bob, a, b, a0 = self.old_and_new()
        self.mark(alice, a0, a.get_latest_ctn(LOCAL))
        their_ctn, point, swept = self.money(a0, b)
        names = sorted(s.name for s in sweep_their_ctx(chan=a0, ctx=b.force_close_tx()).values())
        self.assertEqual((2, False, True, ['remote_anchor', 'their_ctx_to_remote']), (their_ctn, point, swept, names))

    async def test_r_restart_recorded(self):  # E4: the press is not stored; after a rebuild the proof sets no flag
        alice, bob, a, b, a0 = self.old_and_new()
        self.mark(alice, a0, a.get_latest_ctn(LOCAL))
        await alice.request_force_close(a0.channel_id)
        again = Channel(a0.storage, name='a0-again', lnworker=alice, initial_feerate=6000)  # the process restarted
        alice._channels[a0.channel_id] = again
        await self.reestablish(again, b)
        self.assertEqual((CS.WE_ARE_TOXIC, False, True, [REQUEST]),
                         (again.get_state(), again.should_request_force_close, again.is_behind(), again.get_close_options()))

    async def test_r_restart_the_press_again_sends_the_request(self):
        """R-RESTART's last step (fix round 1: review A1 = B1): the first press died with the process, the node proved
        it after the restart — WE_ARE_TOXIC, no flag, the loop's gate shut. The person presses «Request» again (the
        window's default for a toxic channel): the upstream flag, the gate open, and the next round sends the request (a
        zeroed channel_reestablish, then `error`)"""
        alice, bob, a, b, a0 = self.old_and_new()
        self.mark(alice, a0, a.get_latest_ctn(LOCAL))
        await alice.request_force_close(a0.channel_id)  # the first press, offline: memory only
        again = Channel(a0.storage, name='a0-again', lnworker=alice, initial_feerate=6000)  # the process restarted
        alice._channels[a0.channel_id] = again
        await self.reestablish(again, b)  # the proof
        again.peer_state = PeerState.DISCONNECTED  # as LNPeerManager does after the disconnect
        proven = (again.get_state(), again.should_request_force_close, again.should_try_to_reestablish_peer())
        await alice.request_force_close(again.channel_id)  # the press again
        pressed = (again.should_request_force_close, getattr(again, 'request_after_proof', None),
                   again.should_try_to_reestablish_peer())
        self.assertEqual(((CS.WE_ARE_TOXIC, False, False), (True, None, True)), (proven, pressed))
        sent = await self.next_round(again, b)  # the gate is open: the loop reconnects
        self.assertEqual(([('channel_reestablish', 0), ('error', None)], False, CS.WE_ARE_TOXIC),
                         (sent[:2], again.should_request_force_close, again.get_state()))

    async def test_requested_fclose_the_press_again_sends_the_request(self):
        """the REQUESTED_FCLOSE sibling (fix round 1: review A1 = B1): a Request pressed before the mark landed went out
        and left the channel REQUESTED_FCLOSE — the node's channel_reestablish is dropped in that state, so no proof can
        come. The mark lands; a new press: the upstream flag, the loop's gate open, the next round sends the request"""
        alice, bob, a, b, a0 = self.old_and_new()
        await alice.request_force_close(a0.channel_id)  # no mark yet: the upstream flag
        await self.reestablish(a0, b)  # the flag's round: REQUESTED_FCLOSE, the request sent, the flag served
        self.mark(alice, a0, a.get_latest_ctn(LOCAL))  # the place read after it
        a0.peer_state = PeerState.DISCONNECTED
        before = (a0.get_state(), a0.is_behind(), a0.should_request_force_close, a0.should_try_to_reestablish_peer())
        await alice.request_force_close(a0.channel_id)  # the press again
        pressed = (a0.should_request_force_close, getattr(a0, 'request_after_proof', None),
                   a0.should_try_to_reestablish_peer())
        self.assertEqual(((CS.REQUESTED_FCLOSE, True, False, False), (True, None, True)), (before, pressed))
        sent = await self.next_round(a0, b)  # the gate is open: the loop reconnects
        self.assertEqual(([('channel_reestablish', 0), ('error', None)], False, CS.REQUESTED_FCLOSE),
                         (sent[:2], a0.should_request_force_close, a0.get_state()))

    async def test_not_behind_offline_keeps_the_upstream_flag(self):
        """M2 (fix round 1: review B3): «Request» with the node offline on a channel NOT proven behind — no mark, or a
        mark our local ctn has passed (inert) — is today's: the upstream flag, nothing waits for a proof"""
        alice, bob = self.wallets()
        a, b = self.channels(alice, bob)
        a2, b2 = self.channels(alice, bob)
        self.mark(alice, a2, 1)
        pay_and_settle(a2, b2, b'\x06')  # our local ctn passes the mark
        got = []
        for chan in (a, a2):
            chan.peer_state = PeerState.DISCONNECTED
            await alice.request_force_close(chan.channel_id)
            got.append((chan.get_latest_ctn(LOCAL), Channel.BEHIND_KEY in chan.storage, chan.is_behind(),
                        chan.should_request_force_close, getattr(chan, 'request_after_proof', None)))
        self.assertEqual([(0, False, False, True, None), (2, True, False, True, None)], got)
