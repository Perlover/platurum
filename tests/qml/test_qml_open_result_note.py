"""Platurum, BR-399 (audit A-11; track light-audit-small): an opening that ends for a reason of this phone records no
failure of the node; a refusal of the node itself still does (the record keeps the node out of «Suggest node»).

Behaviour: the real QEChannelOpener (the scaffold of test_qml_channel_window: its own asyncio loop, a stand-in
lnworker whose open_channel raises what the core raises at that point, or returns a channel), the real do_open_channel
body and its open thread, the real config the node skip list lives in (read back with qepeersuggestion.failed_nodes).
- TestNoFailureOfTheNode: «Cancel opening» in the backup-wait window (ChannelOpeningCancelled), the wallet closed
  (GateStopped), the funding not sent (ChannelOpeningNotSent), a capacity over the maximum the core checks before it
  asks the node, the wallet's own node (ErrorAddingPeer), no network on the phone (no server either) with the core's
  timeout or its refusal — nothing recorded, and a record made earlier stays as it was.
- TestFailureOfTheNode: with the network up, the node's refusal and the node's silence (timeout) — the node recorded;
  a capacity AT the maximum (the core asks the node then) refused by the node — recorded.
- TestSuccess (control): an opening that succeeds clears the node's record.
BR-412 (the rest of A-11; track light-412-413). «Reached» is judged from the attempt: the node answered `init` since
the attempt started, or the attempt started over a live initialized peer of it and that same peer received a message
from the node since the start (fix round 2: Peer.last_message_time). The reach is noted by the core's own
code (LNPeerManager.on_peer_successfully_established → LNWallet._on_ln_node_reached / node_reached_since, the real
methods on a stand-in lnworker without imported channel backups: CoreReach). CorePeerMgr keeps the peer table as the
core keeps it: add_peer gives the node's live peer, else a new one that shakes hands (or never does); a refusal ends
the connection and the peer leaves the table (Peer.on_error → GracefulDisconnect → peer_closed).
- TestConnectWithoutNetwork: Connect (no channel) with no network on the phone — add_peer failing (a stand-in OSError
  and the timeout text; the core's errors are not told apart by the rule) and a peer that never answers — records
  nothing; a success then clears an earlier record as before.
- TestConnectToTheNode: with the network up, the node refuses, does not answer, or sends incompatible features — the
  node recorded, as before.
- TestLocalEndsOfTheOpening: the wallet stopped between the backup decision and the send mark (WalletStopped), the
  opening cancelled while the wallet is stopping (lnpeermgr.stopping_soon) — nothing recorded; the core's own timeout
  shape, and the core's cancel of a handshake that never ended (fix round 2: the shared peer.initialized cancelled),
  stay the node's with the network up.
- TestServerDown (CorePeerMgr, the core's shape of lnworker._open_channel): the Electrum server unreachable; the node
  reached during the opening and refusing (an `error`, the connection kept: the core drops the peer itself), dropping
  the connection (`open_channel timed out`, the peer gone) or silent — recorded; an opening over a live connection
  (Connect first) refused — recorded; the node never reached (its host does not resolve; a peer that never shakes
  hands; the core's cancel of that handshake) — not recorded; a reach of an earlier Connect, the opening now unreached
  — not recorded; a live connection on which the node says nothing during the opening — not recorded; a handshake
  pending at the start — judged by the reach during the attempt (completed and refused: recorded; the node's init
  refused by this wallet: not recorded).
Expected values: the node's id written here by hand; the record's presence, never the code's own classification.
"""
import asyncio
import concurrent.futures
import logging
import time
import types

from PyQt6.QtCore import QCoreApplication

from unittest import mock

from electrum.interface import GracefulDisconnect
from electrum.lntransport import ConnStringFormatError
from electrum.lnutil import IncompatibleLightningFeatures
from electrum.lnworker import ErrorAddingPeer, LNPeerManager, LNWallet, _saved_state_wallets
from electrum.gui.qml.qechannelbackup import WalletStopped
from electrum.gui.qml.qechannelgate import ChannelOpeningCancelled, ChannelOpeningNotSent, GateStopped
from electrum.gui.qml.qepeersuggestion import failed_nodes, record_failure

from .test_qml_channel_window import _OpenerCase, _FakeTx, FakePeer, FakePeerMgr, TARGET, MOD

NODE = bytes.fromhex('02' + '11' * 32)  # the node of TARGET, by hand
OTHER_NODE = bytes.fromhex('03' + '55' * 32)


class PeerMgr(FakePeerMgr):
    """FakePeerMgr plus the core's lookup (LNPeerManager.get_peer_by_pubkey): the peer add_peer gives, by its id"""

    def get_peer_by_pubkey(self, pubkey):
        peer = self.peer
        return peer if peer is not None and peer.pubkey == pubkey else None


class CoreReach:
    """the core's bookkeeping of reaches: LNWallet's own methods, on a wallet without imported channel backups"""
    _ss_init = LNWallet._ss_init
    _on_ln_node_reached = LNWallet._on_ln_node_reached
    _ss_note_reach = LNWallet._ss_note_reach
    _ss_node_channels = LNWallet._ss_node_channels
    _ss_entry = LNWallet._ss_entry
    node_reached_since = LNWallet.node_reached_since
    channel_backups = {}
    _channels = {}


class CorePeerMgr:
    """the peer table as LNPeerManager keeps it (see the module's docblock); `answers`: a new peer shakes hands;
    `stopping_soon`: the core's flag set by LNWallet.stop before it cancels anything"""
    logger = logging.getLogger('test.core-peer-mgr')
    stopping_soon = False

    def __init__(self, answers=True, unresolved=False):
        self.answers, self.unresolved, self.peers = answers, unresolved, {}

    def new_peer(self, loop):
        peer = FakePeer(loop, pubkey=NODE)
        peer.transport = None  # not an LNTransport: only the reach part of the core's method runs
        peer.last_message_time = 0  # Peer.__init__
        self.peers[NODE] = peer
        return peer

    @staticmethod
    def received(peer):
        """a message from the node arrived on this peer: Peer._process_message writes the time before it handles it"""
        peer.last_message_time = time.time()

    def init(self, peer):
        """Peer.on_init: the message, the reach noted for every wallet, then the peer initialized"""
        self.received(peer)
        LNPeerManager.on_peer_successfully_established(self, peer)
        peer.initialized.set_result(True)

    async def add_peer(self, connect_str):
        if self.unresolved:  # lnworker.py add_peer: the DNS check before any connection
            raise ConnStringFormatError('Hostname does not resolve (getaddrinfo failed)')
        if NODE in self.peers:
            return self.peers[NODE]
        peer = self.new_peer(asyncio.get_running_loop())
        if self.answers:
            self.init(peer)
        return peer

    def get_peer_by_pubkey(self, pubkey):
        return self.peers.get(pubkey)

    def peer_closed(self):
        self.peers.pop(NODE, None)


class _NoteCase(_OpenerCase):

    def setUp(self):
        super().setUp()
        self.up = True
        self.wallet.wallet.network.is_connected = lambda: self.up
        # BR-412: the stand-in open_channel never calls add_peer: the node is not reached unless a cell says so
        self.use(PeerMgr())
        self.reach = CoreReach()
        self.reach._ss_init()  # registered as every LNWallet is (_saved_state_wallets)
        self.addCleanup(_saved_state_wallets.discard, self.reach)
        self.lnworker.node_reached_since = self.reach.node_reached_since

    def open_with(self, raises=None, result=None):
        """the body of do_open_channel after the confirmation and the authentication; the open thread ends"""
        def open_channel(**kw):
            self.open_calls.append(kw)
            if raises is not None:
                raise raises
            return result
        self.lnworker.open_channel = open_channel
        self.opener.do_open_channel(_FakeTx(), TARGET, 'pw')
        self.opener.authProceed()
        self.settle(lambda: len(self.open_calls) == 1 and not self.opener.opening, 'the opening to end')
        QCoreApplication.processEvents()
        return set(failed_nodes(self.config))

    def open_core(self, then):
        """lnworker._open_channel's shape over `self.mgr` (a CorePeerMgr): add_peer on the loop (its error as it is),
        then the node's answer `then`:
        'refuse' — an `error` on the channel (a message received), the connection kept: the core drops the peer
          itself, the opening gets GracefulDisconnect;
        'drop' — the connection dropped: the peer gone, `open_channel timed out`;
        'silent' — the peer kept, `open_channel timed out`;
        'unreached' — the handshake never ended: the peer gone, the same timeout;
        'cancelled' — the handshake never ended and Peer.main_loop's wait on the SHARED peer.initialized timed out:
          it cancels the future, the opening's own wait on it (lnpeer.py:1134) ends cancelled — the result of the
          opening's future raises concurrent.futures.CancelledError, as the core's does; the peer gone;
        'quiet' — the connection stays silent (the phone's network gone): no message, `open_channel timed out`;
        'init-refuse' — a handshake pending at the start completes now (init received, the reach noted), then the
          node refuses as in 'refuse';
        'init-incompatible' — a handshake pending at the start ends with the node's init this wallet cannot take
          (a message received, no reach: Peer.on_init sets the exception), the opening gets that exception"""
        def open_channel(**kw):
            self.open_calls.append(kw)
            peer = asyncio.run_coroutine_threadsafe(self.mgr.add_peer(kw['connect_str']), self.loop).result(5)
            if then in ('cancelled', 'stop-cancelled'):
                async def opening_waits():
                    await peer.initialized
                waiting = asyncio.run_coroutine_threadsafe(opening_waits(), self.loop)
                self.on_loop(lambda: None)  # the opening waits now
                if then == 'stop-cancelled':  # LNWallet.stop: the flag first, during the opening, then the cancel
                    self.on_loop(lambda: setattr(self.mgr, 'stopping_soon', True))
                self.on_loop(peer.initialized.cancel)
                self.on_loop(self.mgr.peer_closed)
                waiting.result(5)  # raises concurrent.futures.CancelledError
            if then == 'init-refuse':
                self.on_loop(lambda: self.mgr.init(peer))
            if then == 'init-incompatible':
                def incompatible():
                    self.mgr.received(peer)
                    peer.initialized.set_exception(IncompatibleLightningFeatures('no common features'))
                    self.mgr.peer_closed()
                self.on_loop(incompatible)
                raise IncompatibleLightningFeatures('no common features')
            if then in ('refuse', 'init-refuse'):
                self.on_loop(lambda: self.mgr.received(peer))
            if then not in ('silent', 'quiet'):
                self.on_loop(self.mgr.peer_closed)
            if then in ('refuse', 'init-refuse'):
                raise GracefulDisconnect('remote peer sent error [DO NOT TRUST THIS MESSAGE]: channel too small')
            raise Exception('open_channel timed out')
        self.lnworker.open_channel = open_channel
        self.opener.do_open_channel(_FakeTx(), TARGET, 'pw')
        self.opener.authProceed()
        self.settle(lambda: len(self.open_calls) == 1 and not self.opener.opening, 'the opening to end')
        QCoreApplication.processEvents()
        return set(failed_nodes(self.config))


class TestNoFailureOfTheNode(_NoteCase):

    def test_reasons_of_the_phone(self):
        got = {}
        for name, exc in (('cancelled', ChannelOpeningCancelled('Opening cancelled. Your funds have not moved.')),
                          ('wallet closed', GateStopped()),
                          ('not sent', ChannelOpeningNotSent('not sent')),
                          ('own node', ErrorAddingPeer('cannot connect to self'))):
            self.config.set_key('platurum_suggest_failed_nodes', None)
            self.open_calls.clear()
            got[name] = self.open_with(raises=exc)
        self.assertEqual({'cancelled': set(), 'wallet closed': set(), 'not sent': set(), 'own node': set()}, got)

    def test_capacity_over_the_maximum(self):
        self.config.LIGHTNING_MAX_FUNDING_SAT = 200_000  # _FakeTx funds 300 000 sat
        got = self.open_with(raises=Exception('Requested channel capacity is over maximum.\n300000 sat > 200000 sat'))
        self.assertEqual(set(), got)

    def test_no_network(self):
        self.up = False
        got = []
        for exc in (concurrent.futures.TimeoutError(), Exception('Connection refused')):
            self.open_calls.clear()
            got.append(self.open_with(raises=exc))
        self.assertEqual([set(), set()], got)

    def test_an_earlier_record_stays(self):
        record_failure(self.config, NODE, now=int(time.time()) - 60)
        record_failure(self.config, OTHER_NODE, now=int(time.time()) - 60)
        before = dict(failed_nodes(self.config))
        self.open_with(raises=ChannelOpeningCancelled('Opening cancelled. Your funds have not moved.'))
        self.assertEqual(before, failed_nodes(self.config))
        self.assertEqual({NODE, OTHER_NODE}, set(before))


class TestFailureOfTheNode(_NoteCase):

    def test_the_node_refuses(self):
        self.assertEqual({NODE}, self.open_with(raises=Exception('remote peer sent error: channel too small')))

    def test_the_node_does_not_answer(self):
        self.assertEqual({NODE}, self.open_with(raises=concurrent.futures.TimeoutError()))

    def test_a_capacity_at_the_maximum_is_asked_of_the_node(self):
        # the core refuses only a capacity OVER the maximum: at the maximum the node is asked, its refusal is its own
        self.config.LIGHTNING_MAX_FUNDING_SAT = 300_000  # _FakeTx funds 300 000 sat
        self.assertEqual({NODE}, self.open_with(raises=Exception('remote peer sent error: channel too large')))


class TestSuccess(_NoteCase):

    def test_success_clears_the_record(self):
        record_failure(self.config, NODE, now=int(time.time()) - 60)
        chan = types.SimpleNamespace(channel_id=bytes(32), has_onchain_backup=lambda: True,
                                     constraints=types.SimpleNamespace(funding_txn_minimum_depth=3))
        self.assertEqual(set(), self.open_with(result=(chan, _FakeTx())))


class _ConnectCase(_NoteCase):

    def connect(self, mgr):
        """Connect pressed for TARGET; the connect ends; the node skip list read back"""
        self.connect_and_finish(mgr)
        QCoreApplication.processEvents()
        return set(failed_nodes(self.config))

    def silent_peer(self):
        """add_peer gives a peer whose handshake never ends (the dialog's wait shortened)"""
        return PeerMgr(peer=self.peer())

    def incompatible_peer(self):
        """the node answered with init features this wallet cannot take (Peer.on_init sets the exception)"""
        peer = self.peer()
        self.on_loop(lambda: peer.initialized.set_exception(IncompatibleLightningFeatures('no common features')))
        return PeerMgr(peer=peer)


class TestConnectWithoutNetwork(_ConnectCase):

    def test_nothing_recorded(self):
        self.up = False
        got = {}
        for name, mgr in (('unreachable', PeerMgr(exc=OSError('[Errno 101] Network is unreachable'))),
                          ('timed out', PeerMgr(exc=Exception('add peer timed out'))),
                          ('silent', self.silent_peer())):
            self.opener.connectStr = ''
            with mock.patch(MOD + '.LN_P2P_NETWORK_TIMEOUT', 0.05):
                got[name] = self.connect(mgr)
        self.assertEqual({'unreachable': set(), 'timed out': set(), 'silent': set()}, got)

    def test_a_success_still_clears(self):
        record_failure(self.config, NODE, now=int(time.time()) - 60)
        self.up = False  # the server: the node itself answered
        self.assertEqual(set(), self.connect(PeerMgr(peer=self.peer(init=True))))


class TestConnectToTheNode(_ConnectCase):

    def test_the_node_refuses_or_is_silent(self):
        got = {}
        for name, mgr in (('refused', PeerMgr(exc=OSError('[Errno 111] Connection refused'))),
                          ('silent', self.silent_peer()),
                          ('incompatible', self.incompatible_peer())):
            self.config.set_key('platurum_suggest_failed_nodes', None)
            self.opener.connectStr = ''
            with mock.patch(MOD + '.LN_P2P_NETWORK_TIMEOUT', 0.05):
                got[name] = self.connect(mgr)
        self.assertEqual({'refused': {NODE}, 'silent': {NODE}, 'incompatible': {NODE}}, got)


class TestLocalEndsOfTheOpening(_NoteCase):

    def test_the_wallet_stopped(self):
        self.assertEqual(set(), self.open_with(raises=WalletStopped()))

    def test_the_task_cancelled(self):
        # fix round 2 (F3): the wallet stopping (LNWallet.stop sets the flag before it cancels anything)
        self.mgr = self.use(CorePeerMgr(answers=False))
        self.mgr.stopping_soon = True
        self.assertEqual(set(), self.open_core('cancelled'))

    def test_the_wallet_starting_to_stop_during_the_opening(self):
        # (review round 2) the flag is set DURING the opening, as LNWallet.stop does, not before it starts
        self.mgr = self.use(CorePeerMgr(answers=False))
        self.assertEqual(set(), self.open_core('stop-cancelled'))

    def test_a_cancel_by_the_core_while_running_is_the_nodes(self):
        # fix round 2 (F3): the node never completed the handshake; the core cancelled the shared future
        self.mgr = self.use(CorePeerMgr(answers=False))
        self.assertEqual({NODE}, self.open_core('cancelled'))

    def test_the_cores_timeout_stays_the_nodes(self):
        # lnworker._open_channel wraps the node's silence so (Python >= 3.11)
        self.assertEqual({NODE}, self.open_with(raises=Exception('open_channel timed out')))


class TestServerDown(_NoteCase):

    def setUp(self):
        super().setUp()
        self.up = False
        self.mgr = self.use(CorePeerMgr())

    def connect_first(self):
        """a Connect that reaches the node (server down): the live peer stays; the success clears any record"""
        self.connect_and_finish(self.mgr)
        QCoreApplication.processEvents()
        self.open_calls.clear()
        time.sleep(0.01)  # the opening starts later than the Connect's messages

    def test_a_reached_node_that_refuses_is_recorded(self):
        got = {}
        for then in ('refuse', 'drop'):
            self.config.set_key('platurum_suggest_failed_nodes', None)
            self.open_calls.clear()
            got[then] = self.open_core(then)
        self.assertEqual({'refuse': {NODE}, 'drop': {NODE}}, got)

    def test_a_reached_node_that_is_silent_is_recorded(self):
        self.assertEqual({NODE}, self.open_core('silent'))

    def test_an_opening_over_a_live_connection_refused_is_recorded(self):
        self.connect_first()
        self.assertEqual(set(), set(failed_nodes(self.config)))
        self.assertEqual({NODE}, self.open_core('refuse'))

    def test_a_node_never_reached_is_not(self):
        got = []
        for mgr in (CorePeerMgr(unresolved=True), CorePeerMgr(answers=False)):
            self.mgr = self.use(mgr)
            self.open_calls.clear()
            got.append(self.open_core('unreached'))
        self.assertEqual([set(), set()], got)

    def test_a_reach_of_an_earlier_attempt_does_not_count(self):
        self.connect_first()  # reached now; the connection then ends
        self.on_loop(self.mgr.peer_closed)
        self.mgr.answers = False
        time.sleep(0.01)
        self.assertEqual(set(), self.open_core('unreached'))

    def test_a_cancel_by_the_core_of_a_node_never_reached_is_not(self):
        # fix round 2 (F3): judged as a timeout — the server down, the node never answered
        self.mgr = self.use(CorePeerMgr(answers=False))
        self.assertEqual(set(), self.open_core('cancelled'))

    def test_a_live_connection_on_which_the_node_says_nothing_is_not(self):
        # fix round 2 (F4, the review's case D): live at the start, then the phone's network goes: nothing received
        self.connect_first()
        self.assertEqual(set(), self.open_core('quiet'))

    def test_a_handshake_pending_at_the_start_is_judged_by_the_reach(self):
        # fix round 2 (F4): a peer still shaking hands at the start is not a live connection; the attempt is judged by
        # a reach during it — the handshake completed and the node refused: recorded; the node's init refused by this
        # wallet (a message, no reach): not recorded
        got = {}
        for then in ('init-refuse', 'init-incompatible'):
            self.config.set_key('platurum_suggest_failed_nodes', None)
            self.mgr = self.use(CorePeerMgr(answers=False))
            self.on_loop(lambda: self.mgr.new_peer(self.loop))  # pending: in the table, not initialized
            time.sleep(0.01)
            self.open_calls.clear()
            got[then] = self.open_core(then)
        self.assertEqual({'init-refuse': {NODE}, 'init-incompatible': set()}, got)
