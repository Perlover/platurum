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
BR-412 (the rest of A-11; track light-412-413). «Reached» is the core's peer of the node, initialized (the handshake
and both init messages done), as LNPeerManager.get_peer_by_pubkey finds it when the attempt ended; the stand-in peer
manager below answers that lookup the way the core does: the peer add_peer gave, else none.
- TestConnectWithoutNetwork: Connect (no channel) with no network on the phone — the core's errors, and a peer that
  never answers — records nothing; a success then clears an earlier record as before.
- TestConnectToTheNode: with the network up, the node refuses, does not answer, or sends incompatible features — the
  node recorded, as before.
- TestLocalEndsOfTheOpening: the wallet stopped between the backup decision and the send mark (WalletStopped), the
  opening task cancelled (the app stopping) — nothing recorded; the core's own timeout shape stays the node's with the
  network up.
- TestServerDown: the Electrum server unreachable, the node reached (an initialized peer) and refusing, or silent —
  the node recorded; the node never reached — nothing recorded.
Expected values: the node's id written here by hand; the record's presence, never the code's own classification.
"""
import concurrent.futures
import time
import types

from PyQt6.QtCore import QCoreApplication

from unittest import mock

from electrum.interface import GracefulDisconnect
from electrum.lnutil import IncompatibleLightningFeatures
from electrum.lnworker import ErrorAddingPeer
from electrum.gui.qml.qechannelbackup import WalletStopped
from electrum.gui.qml.qechannelgate import ChannelOpeningCancelled, ChannelOpeningNotSent, GateStopped
from electrum.gui.qml.qepeersuggestion import failed_nodes, record_failure

from .test_qml_channel_window import _OpenerCase, _FakeTx, FakePeerMgr, TARGET, MOD

NODE = bytes.fromhex('02' + '11' * 32)  # the node of TARGET, by hand
OTHER_NODE = bytes.fromhex('03' + '55' * 32)


class PeerMgr(FakePeerMgr):
    """FakePeerMgr plus the core's lookup (LNPeerManager.get_peer_by_pubkey): the peer add_peer gives, by its id"""

    def get_peer_by_pubkey(self, pubkey):
        peer = self.peer
        return peer if peer is not None and peer.pubkey == pubkey else None


class _NoteCase(_OpenerCase):

    def setUp(self):
        super().setUp()
        self.up = True
        self.wallet.wallet.network.is_connected = lambda: self.up
        # BR-412: the stand-in open_channel never calls add_peer: the node is not reached unless a cell says so
        self.use(PeerMgr())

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
        self.assertEqual(set(), self.open_with(raises=concurrent.futures.CancelledError()))

    def test_the_cores_timeout_stays_the_nodes(self):
        # lnworker._open_channel wraps the node's silence so (Python >= 3.11)
        self.assertEqual({NODE}, self.open_with(raises=Exception('open_channel timed out')))


class TestServerDown(_NoteCase):

    def setUp(self):
        super().setUp()
        self.up = False

    def test_a_reached_node_that_refuses_is_recorded(self):
        self.use(PeerMgr(peer=self.peer(init=True)))
        got = self.open_with(raises=GracefulDisconnect('remote peer sent error [DO NOT TRUST THIS MESSAGE]: '
                                                       'channel too small'))
        self.assertEqual({NODE}, got)

    def test_a_reached_node_that_is_silent_is_recorded(self):
        self.use(PeerMgr(peer=self.peer(init=True)))
        self.assertEqual({NODE}, self.open_with(raises=Exception('open_channel timed out')))

    def test_a_node_never_reached_is_not(self):
        got = []
        for mgr in (PeerMgr(), PeerMgr(peer=self.peer())):  # no peer; a peer whose handshake never ended
            self.use(mgr)
            self.open_calls.clear()
            got.append(self.open_with(raises=Exception('add peer timed out')))
        self.assertEqual([set(), set()], got)
