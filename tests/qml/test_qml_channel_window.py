"""Platurum, track channel-window: Connect without a channel (BR-39), node rows without a capacity (BR-47), the search
by name with its pale completion and Enter (BR-50). Plan v1 of the track + edits E1-E6 of its check.

Behaviour (real objects; the expected values are literals from the brief or the plan, never taken from the code):
- TestConnect: the real QEChannelOpener with a real asyncio loop on its own thread (handed to the opener in place of
  the app's global loop, which stays unset) and a stand-in peer manager whose add_peer the cell holds and releases;
  the stand-in peer has a real future `initialized` and a real asyncio.Event `got_disconnected`. One add_peer at a
  time (repeated taps, Connect beside the channel opening, both ways), the busy state ends on every exit (including a
  future cancelled by the core, a coroutine that raises, a future already done when scheduled), the result line and
  its texts, the core's shared future never cancelled, nothing written into a destroyed opener, the line of an earlier
  text dropped or cleared (also by a new tap on the same text); a host or port the core's LNPeerAddr refuses and spaces
  around the node text (round 1 of the fixes). The waits in these cells are hang guards (processEvents until a state), never assertions.
  Track incoming-channels (BR-52, cells Я1-Я3): the stand-in worker holds the core's real allowances recording every
  set(); Connect with the check allows the node (its id as bytes, before the opener goes busy) and says so in the
  result line, Connect without it takes the allowance back, the refused connects allow nothing.
- TestConnectGate: connectStrValid for no wallet, no text, ids, connect strings, bad hex, trampoline mode; the slot's
  refusals call nothing.
- TestOpenStillWorks: the positive control of the opening path the connect guards sit on (edit E5); the opening gets
  the node text without the spaces around it.
- TestBindings: a QML binding in a real QQmlEngine follows the gate and the busy states of the Connect button's
  `enabled:` expression (their change notifications).
- TestSearchOrderAndCompletion: search() puts the names starting with the typed text first, then the others, under one
  limit; completion_of() (case, leading spaces, a trailing space, a lowercase mapping that changes the length,
  right-to-left text); the opener's searchCompletion.
- TestTheMiddleOfANameIsFound (BR-499): on an index where more than ten names start with the typed text, the real
  QEChannelOpener's searchResults (the list the dialog shows) hold the names that have it in their middle, after the
  names starting with it (the pale completion still of the first); with many of both, half the list for each.
- TestCompletionInTheField: the real M3TextField with the real Material 3 theme in a real window (offscreen, in a
  subprocess): the pale part stands right after the typed text, plain text, cut at the right padding, right after a
  word the keyboard still composes (track node-search, BR-53), hidden with the cursor elsewhere, drawn pale, without
  the focus or without a completion; Enter emits accepted and the typed text never changes.
- TestRecoverableChannelsOfTheWallet (track incoming-channels, fix round 1: review A Н2, review B N7): the real QEWallet
  over real wallets without network; lightningHasRecoverableChannels, the condition of the Channels tab's text, holds
  exactly while the core refuses incoming channels from nodes not allowed (deterministic node id, not listening, the
  setting on).
- BR-78: Connect is the allowance (no check): every press allows one channel, a failed connect keeps it, the result
  line follows the core's rule.

Linters (they read product sources as text): TestChannelWindowLinters — the Connect block of the dialog, its gate and
the Open button's, what the press calls and in which order (BR-78: connectPeer, then the request for the permission to
notify; no check), the search's Enter and completion bindings, the hint without the capacity, the Channels tab's node
id row and its two texts about incoming channels; TestAllowanceWriters — every place of electrum/ that names the
allowances (BR-78, plan v2 P1-3).
"""
import asyncio
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QUrl
from PyQt6.QtQml import QQmlComponent, QQmlEngine

from electrum import SimpleConfig
from electrum.bip32 import BIP32Node
from electrum.lntransport import ConnStringFormatError
from electrum.lnutil import IncompatibleLightningFeatures
from electrum.lnworker import ErrorAddingPeer, IncomingChannelAllowances
from electrum.gui.qml.qechannelopener import QEChannelOpener
from electrum.gui.qml.qepeersuggestion import NodeEntry, search, completion_of
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qewallet import QEWallet
from electrum.mnemonic import Mnemonic

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from .qt_util import create_qcoreapplication, delete_qobject

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
MOD = 'electrum.gui.qml.qechannelopener'

PK = bytes.fromhex('02' + '11' * 32)
TARGET = PK.hex() + '@5.9.0.1:9735'
OTHER = '03' + '22' * 32 + '@5.9.0.2:9736'
OWN = bytes.fromhex('03' + '44' * 32)  # the wallet's own node id in the stand-in

CONNECTED = 'Connected to Kestrel. No channel was opened.'
CONNECTED_ALLOWED = 'Connected to Kestrel. It can now open a channel to you.'  # brief BR-52, acceptance 2
NO_ANSWER = 'The node did not answer.'


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class FakePeer:
    def __init__(self, loop, pubkey=PK):
        self.pubkey = pubkey
        self.initialized = loop.create_future()
        self.got_disconnected = asyncio.Event()

    def is_initialized(self):
        f = self.initialized
        return f.done() and not f.cancelled() and f.exception() is None and f.result() is True


class FakePeerMgr:
    """add_peer records its calls, waits for its gate when there is one, then raises `exc` or returns `peer`"""

    def __init__(self, peer=None, exc=None, gated=False):
        self.calls = []
        self.peer = peer
        self.exc = exc
        self.gate = asyncio.Event() if gated else None

    async def add_peer(self, connect_str):
        self.calls.append(connect_str)
        if self.gate is not None:
            await self.gate.wait()
        if self.exc is not None:
            raise self.exc
        return self.peer


class RecordingAllowances(IncomingChannelAllowances):
    """the core's real allowances (BR-52) recording every set(): (node id, allowed, the opener busy at that moment)"""

    def __init__(self, opener_of):
        super().__init__()
        self.calls = []
        self._opener_of = opener_of

    def set(self, node_id, allowed):
        self.calls.append((node_id, allowed, self._opener_of().connecting))
        super().set(node_id, allowed)


class _OpenerCase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='electrum-unittest-channel-window-')
        self.addCleanup(shutil.rmtree, self.base)
        # a loop of the cell's own; the opener gets it in place of the app's global loop (which stays None)
        self.loop = asyncio.new_event_loop()
        self.loop_errors = []
        self.loop.set_exception_handler(lambda loop, context: self.loop_errors.append(context))
        self.loop_thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.loop_thread.start()
        self.addCleanup(self._stop_loop)
        patcher = mock.patch(MOD + '.get_asyncio_loop', lambda: self.loop)
        patcher.start()
        self.addCleanup(patcher.stop)
        # exceptions of threads and of slots (PyQt hands those to sys.excepthook)
        self.thread_errors = []
        self.slot_errors = []
        for target, sink in (('threading.excepthook', lambda args: self.thread_errors.append(args.exc_value)),
                             ('sys.excepthook', lambda *args: self.slot_errors.append(args[1]))):
            p = mock.patch(target, sink)
            p.start()
            self.addCleanup(p.stop)
        self.config = SimpleConfig({'electrum_path': os.path.join(self.base, 'electrum')})
        self.config.LIGHTNING_USE_GOSSIP = True
        self.info = types.SimpleNamespace(alias='Kestrel')
        self.open_calls = []
        self.open_release = threading.Event()
        self.rule = False  # lnworker.has_recoverable_channels(): the core's rule of incoming channels (BR-52)
        self.lnworker = types.SimpleNamespace(
            uses_trampoline=lambda: False,
            has_recoverable_channels=lambda: self.rule,
            node_keypair=types.SimpleNamespace(pubkey=OWN),
            lnpeermgr=None,
            channel_db=types.SimpleNamespace(get_node_info_for_node_id=lambda node_id: self.info),
            has_conflicting_backup_with=lambda node_id: False,
            open_channel=self._open_channel,
            incoming_channel_allowances=RecordingAllowances(lambda: self.opener))
        self.wallet = types.SimpleNamespace(
            wallet=types.SimpleNamespace(config=self.config, lnworker=self.lnworker,
                                         get_spendable_coins=lambda *a, **kw: [],
                                         network=types.SimpleNamespace(proxy=None, is_proxy_tor=None)),
            password='pw',
            # track open-gate (plan v2 §5): a place of the channel backup is chosen, no gate
            channelBackup=types.SimpleNamespace(place_chosen=lambda: True), channelGate=types.SimpleNamespace())
        self.opener = QEChannelOpener()
        self.opener._wallet = self.wallet
        self.connecting_changes = []
        self.opener.connectingChanged.connect(lambda: self.connecting_changes.append(self.opener.connecting))

    def tearDown(self):
        if not sip.isdeleted(self.opener):
            delete_qobject(self.opener)

    def _stop_loop(self):
        def cancel_all():
            for task in asyncio.all_tasks(self.loop):
                task.cancel()
        self.on_loop(cancel_all)
        self.on_loop(lambda: None)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.loop_thread.join(10)
        self.loop.close()

    def _open_channel(self, **kw):
        self.open_calls.append(kw)
        self.open_release.wait(10)
        raise Exception('peer gone')

    def on_loop(self, fn):
        """runs fn on the loop's thread and returns its result (after everything queued before it ran)"""
        done = concurrent.futures.Future()

        def run():
            try:
                done.set_result(fn())
            except BaseException as e:
                done.set_exception(e)
        self.loop.call_soon_threadsafe(run)
        return done.result(10)

    def settle(self, cond, what):
        """hang guard, not an assertion: lets the Qt thread take queued signals until cond() holds"""
        deadline = time.monotonic() + 10
        while not cond():
            QCoreApplication.processEvents()
            if time.monotonic() > deadline:
                raise AssertionError('hang guard: ' + what)
            time.sleep(0.002)

    def peer(self, init=None):
        peer = self.on_loop(lambda: FakePeer(self.loop))
        if init is True:
            self.on_loop(lambda: peer.initialized.set_result(True))
        return peer

    def release(self, mgr):
        self.loop.call_soon_threadsafe(mgr.gate.set)

    def use(self, mgr):
        self.lnworker.lnpeermgr = mgr
        self.opener.connectStr = TARGET
        return mgr

    def connect_and_finish(self, mgr):
        self.use(mgr)
        self.opener.connectPeer()
        self.settle(lambda: not self.opener.connecting, 'the connect to end')


class TestConnect(_OpenerCase):

    def test_a_second_tap_while_connecting_does_nothing(self):  # C1, C2
        mgr = self.use(FakePeerMgr(peer=self.peer(init=True), gated=True))
        self.opener.connectPeer()
        self.settle(lambda: len(mgr.calls) == 1, 'add_peer to be called')
        self.assertTrue(self.opener.connecting)
        self.opener.connectPeer()
        self.assertEqual([TARGET], self.on_loop(lambda: list(mgr.calls)))
        self.release(mgr)
        self.settle(lambda: not self.opener.connecting, 'the connect to end')
        self.assertEqual([TARGET], mgr.calls)
        self.assertEqual(CONNECTED, self.opener.connectResult)
        self.assertEqual('', self.opener.connectError)
        self.assertEqual([True, False], self.connecting_changes)
        # once it ended, Connect works again
        mgr.gate = None
        self.opener.connectPeer()
        self.settle(lambda: not self.opener.connecting and len(mgr.calls) == 2, 'the second connect to end')
        self.assertEqual([TARGET, TARGET], mgr.calls)

    def test_scheduling_fails(self):  # C3
        def boom(coro, loop):
            coro.close()
            raise RuntimeError('loop closed')
        self.use(FakePeerMgr(peer=self.peer(init=True)))
        with mock.patch(MOD + '.asyncio.run_coroutine_threadsafe', boom):
            self.opener.connectPeer()
        self.assertFalse(self.opener.connecting)
        self.assertEqual('Could not connect: loop closed', self.opener.connectError)
        self.assertEqual('', self.opener.connectResult)

    def test_a_future_done_when_scheduled(self):  # C22 (edit E3): busy is set before scheduling
        def done_already(coro, loop):
            coro.close()
            f = concurrent.futures.Future()
            f.set_exception(RuntimeError('boom'))
            return f
        self.use(FakePeerMgr(peer=self.peer(init=True)))
        with mock.patch(MOD + '.asyncio.run_coroutine_threadsafe', done_already):
            self.opener.connectPeer()
        # right after the slot returned, nothing queued taken yet
        self.assertFalse(self.opener.connecting)
        self.assertEqual('Could not connect: boom', self.opener.connectError)
        self.assertEqual([True, False], self.connecting_changes)

    def test_success_with_and_without_an_alias(self):  # C7, C8
        self.connect_and_finish(FakePeerMgr(peer=self.peer(init=True)))
        self.assertEqual(CONNECTED, self.opener.connectResult)
        self.info = None
        self.opener.connectStr = ''
        self.connect_and_finish(FakePeerMgr(peer=self.peer(init=True)))
        # round 1 (P2): the start of the id without an ellipsis, so that no '….' ends the sentence
        self.assertEqual('Connected to 0211111111111111. No channel was opened.', self.opener.connectResult)

    def test_the_old_line_goes_when_connect_is_tapped_again(self):  # round 1 (N1/T2 of the reviews, reviewer A's cell)
        self.connect_and_finish(FakePeerMgr(peer=self.peer(init=True)))
        self.assertEqual(CONNECTED, self.opener.connectResult)
        mgr = FakePeerMgr(peer=self.peer(init=True), gated=True)
        self.lnworker.lnpeermgr = mgr  # the same text: the setter does not clear the line
        self.opener.connectPeer()
        self.assertTrue(self.opener.connecting)
        self.assertEqual(('', ''), (self.opener.connectResult, self.opener.connectError))
        self.release(mgr)
        self.settle(lambda: not self.opener.connecting, 'the connect to end')

    def test_a_host_or_port_the_core_cannot_take(self):  # round 1 (P1)
        # split_host_port takes them, the core's LNPeerAddr does not (its error is not translated): the dialog's own
        # line, the core is not called, the button never turns busy
        mgr = FakePeerMgr(peer=self.peer(init=True))
        self.lnworker.lnpeermgr = mgr
        for text in (PK.hex() + '@203.0.113.1:99999', PK.hex() + '@203.0.113.1:0'):
            with self.subTest(text=text):
                self.opener.connectStr = text
                self.assertIs(True, self.opener.connectStrValid)
                self.opener.connectPeer()
                self.assertEqual('Invalid node-id or connect string', self.opener.connectError)
                self.assertEqual('', self.opener.connectResult)
        self.assertEqual([], self.on_loop(lambda: list(mgr.calls)))
        self.assertEqual([], self.connecting_changes)

    def test_spaces_around_the_node_text(self):  # round 1 (P4): a paste from the web brings them
        mgr = FakePeerMgr(peer=self.peer(init=True))
        self.lnworker.lnpeermgr = mgr
        self.opener.connectStr = '  ' + TARGET + ' '
        self.assertIs(True, self.opener.connectStrValid)
        self.opener.connectPeer()
        self.settle(lambda: not self.opener.connecting, 'the connect to end')
        self.assertEqual([TARGET], mgr.calls)
        self.assertEqual(('Connected to Kestrel. No channel was opened.', ''),
                         (self.opener.connectResult, self.opener.connectError))

    def test_the_handshake_ends_later(self):
        mgr = FakePeerMgr(peer=self.peer())
        self.use(mgr)
        self.opener.connectPeer()
        self.settle(lambda: len(mgr.calls) == 1, 'add_peer to be called')
        self.on_loop(lambda: None)
        self.assertTrue(self.opener.connecting)
        self.on_loop(lambda: mgr.peer.initialized.set_result(True))
        self.settle(lambda: not self.opener.connecting, 'the connect to end')
        self.assertEqual(CONNECTED, self.opener.connectResult)

    def test_incompatible_features(self):  # C9
        peer = self.peer()
        self.on_loop(lambda: peer.initialized.set_exception(IncompatibleLightningFeatures('no common features')))
        self.connect_and_finish(FakePeerMgr(peer=peer))
        self.assertEqual('Could not connect: no common features', self.opener.connectError)
        self.assertEqual('', self.opener.connectResult)

    def test_disconnected_before_the_handshake(self):  # C10
        peer = self.peer()
        mgr = self.use(FakePeerMgr(peer=peer))
        self.opener.connectPeer()
        self.settle(lambda: len(mgr.calls) == 1, 'add_peer to be called')
        self.loop.call_soon_threadsafe(peer.got_disconnected.set)
        self.settle(lambda: not self.opener.connecting, 'the connect to end')
        self.assertEqual(NO_ANSWER, self.opener.connectError)
        self.assertFalse(self.on_loop(lambda: peer.initialized.cancelled()))

    def test_no_answer_in_time_leaves_the_core_future_alone(self):  # C11, C19
        peer = self.peer()
        with mock.patch(MOD + '.LN_P2P_NETWORK_TIMEOUT', 0.05):
            self.connect_and_finish(FakePeerMgr(peer=peer))
        self.assertEqual(NO_ANSWER, self.opener.connectError)
        self.assertEqual((False, False), self.on_loop(lambda: (peer.initialized.done(), peer.initialized.cancelled())))

    def test_the_core_cancels_the_shared_future(self):  # C20 (edit E1)
        # before our wait: add_peer returned a peer whose future the core had cancelled already
        peer = self.peer()
        self.on_loop(peer.initialized.cancel)
        self.connect_and_finish(FakePeerMgr(peer=peer))
        self.assertEqual(NO_ANSWER, self.opener.connectError)
        # during our wait
        self.opener.connectStr = ''
        peer = self.peer()
        mgr = self.use(FakePeerMgr(peer=peer))
        self.opener.connectPeer()
        self.settle(lambda: len(mgr.calls) == 1, 'add_peer to be called')
        self.on_loop(lambda: None)
        self.assertTrue(self.opener.connecting)
        self.loop.call_soon_threadsafe(peer.initialized.cancel)
        self.settle(lambda: not self.opener.connecting, 'the connect to end')
        self.assertEqual(NO_ANSWER, self.opener.connectError)

    def test_any_end_of_the_coroutine_ends_the_busy_state(self):  # C21 (edit E1)
        # the coroutine raises outside its own handlers
        peer = self.peer()
        peer.is_initialized = lambda: 1 / 0
        self.connect_and_finish(FakePeerMgr(peer=peer))
        self.assertEqual('Could not connect: division by zero', self.opener.connectError)
        # its future is cancelled
        self.opener.connectStr = ''
        mgr = self.use(FakePeerMgr(peer=self.peer(init=True), gated=True))
        self.opener.connectPeer()
        self.settle(lambda: len(mgr.calls) == 1, 'add_peer to be called')
        self.opener._connect_future.cancel()
        self.settle(lambda: not self.opener.connecting, 'the connect to end')
        self.assertEqual(NO_ANSWER, self.opener.connectError)

    def test_errors_of_add_peer(self):  # C12, C13
        cases = (
            (ConnStringFormatError("Don't know any addresses for node: 0211"), "Don't know any addresses for node: 0211"),
            (ErrorAddingPeer('cannot connect to self'), 'This is your own node.'),
            (Exception('boom'), 'Could not connect: boom'),
            (Exception(), 'Could not connect: Exception()'),
        )
        for exc, text in cases:
            with self.subTest(exc=repr(exc)):
                self.opener.connectStr = ''
                self.connect_and_finish(FakePeerMgr(exc=exc))
                self.assertEqual(text, self.opener.connectError)
                self.assertEqual('', self.opener.connectResult)

    def test_a_format_error_the_core_does_not_translate(self):  # C14
        mgr = FakePeerMgr(peer=self.peer(init=True))
        self.lnworker.lnpeermgr = mgr
        self.opener.connectStr = PK.hex() + '@host:abc'
        self.assertTrue(self.opener.connectStrValid)  # the node id part is fine: the button is enabled
        self.opener.connectPeer()
        self.assertEqual('Invalid node-id or connect string', self.opener.connectError)
        self.assertEqual([], self.on_loop(lambda: list(mgr.calls)))
        self.assertEqual([], self.connecting_changes)

    def test_the_wallets_own_node_id(self):  # amendment A1
        # a bare own id: the core would first fail on its address and never say it is our node
        mgr = FakePeerMgr(peer=self.peer(init=True))
        self.lnworker.lnpeermgr = mgr
        for text in (OWN.hex(), OWN.hex() + '@127.0.0.1:9735'):
            with self.subTest(text=text):
                self.opener.connectStr = text
                self.opener.connectPeer()
                self.assertEqual('This is your own node.', self.opener.connectError)
                self.assertEqual('', self.opener.connectResult)
        self.assertEqual([], self.on_loop(lambda: list(mgr.calls)))
        self.assertEqual([], self.connecting_changes)

    def test_connect_with_the_allowance(self):  # BR-52 plan v2, cell Я1; BR-78: Connect is the allowance
        allowances = self.lnworker.incoming_channel_allowances
        self.rule = True
        self.use(FakePeerMgr(peer=self.peer(init=True)))
        self.opener.connectPeer()
        self.settle(lambda: not self.opener.connecting, 'the connect to end')
        # the node's own id (bytes, as Peer.pubkey), written before the opener went busy, i.e. before the coroutine
        self.assertEqual([(PK, True, False)], allowances.calls)
        self.assertIs(True, allowances.is_allowed(PK))
        self.assertEqual(CONNECTED_ALLOWED, self.opener.connectResult)
        # the allowance is taken by a channel; a second press allows one more (one channel per press)
        entry = allowances.take(PK)
        self.assertIsNotNone(entry)
        self.assertIs(False, allowances.is_allowed(PK))
        self.opener.connectPeer()
        self.settle(lambda: not self.opener.connecting, 'the connect to end')
        self.assertEqual([(PK, True, False), (PK, True, False)], allowances.calls)
        self.assertIs(True, allowances.is_allowed(PK))
        self.assertEqual(CONNECTED_ALLOWED, self.opener.connectResult)

    def test_connect_allows_one_channel(self):  # BR-52 plan v2, cell Я2 → BR-78 (plan v1 R1, R4)
        allowances = self.lnworker.incoming_channel_allowances
        self.connect_and_finish(FakePeerMgr(peer=self.peer(init=True)))
        self.assertEqual([(PK, True, False)], allowances.calls)
        self.assertIs(True, allowances.is_allowed(PK))
        # the rule off (any node may open a channel then): the line says Connect opened none
        self.assertEqual(CONNECTED, self.opener.connectResult)

    def test_a_failed_connect_keeps_the_allowance(self):  # BR-78 plan v1 R3, surface P1-7
        allowances = self.lnworker.incoming_channel_allowances
        self.rule = True
        self.use(FakePeerMgr(exc=OSError('connection refused')))
        self.opener.connectPeer()
        self.settle(lambda: not self.opener.connecting, 'the connect to end')
        self.assertEqual('', self.opener.connectResult)
        self.assertNotEqual('', self.opener.connectError)
        self.assertEqual([(PK, True, False)], allowances.calls)
        self.assertIs(True, allowances.is_allowed(PK))

    def test_refused_connects_allow_nothing(self):  # BR-52 plan v2, cell Я3: the format and own-node refusals
        allowances = self.lnworker.incoming_channel_allowances
        mgr = FakePeerMgr(peer=self.peer(init=True))
        self.lnworker.lnpeermgr = mgr
        for text in (OWN.hex() + '@127.0.0.1:9735', PK.hex() + '@host:abc'):
            with self.subTest(text=text):
                self.opener.connectStr = text
                self.opener.connectPeer()
        self.assertEqual([], allowances.calls)
        self.assertIs(False, allowances.is_allowed(PK))
        self.assertEqual([], self.on_loop(lambda: list(mgr.calls)))

    def test_destroyed_while_connecting(self):  # C15 (edit E2)
        mgr = self.use(FakePeerMgr(peer=self.peer(init=True), gated=True))
        self.opener.connectPeer()
        self.settle(lambda: len(mgr.calls) == 1, 'add_peer to be called')
        fut = self.opener._connect_future
        delete_qobject(self.opener)
        with self.assertNoLogs('concurrent.futures', level='ERROR'):
            self.release(mgr)
            self.assertEqual((True, CONNECTED), fut.result(10))
            self.on_loop(lambda: None)  # the done callback ran (on the loop's thread, before this)
        QCoreApplication.processEvents()
        self.assertEqual([], self.slot_errors)
        self.assertEqual([], self.loop_errors)

    def test_destroyed_with_the_result_queued(self):  # C15, second phase
        mgr = self.use(FakePeerMgr(peer=self.peer(init=True), gated=True))
        self.opener.connectPeer()
        self.settle(lambda: len(mgr.calls) == 1, 'add_peer to be called')
        fut = self.opener._connect_future
        self.release(mgr)
        fut.result(10)
        self.on_loop(lambda: None)  # _connectDone is in the Qt thread's queue now
        self.assertTrue(self.opener.connecting)
        delete_qobject(self.opener)  # it takes the posted events
        QCoreApplication.processEvents()
        self.assertEqual([], self.slot_errors)

    def test_another_node_typed_while_connecting(self):  # C17
        mgr = self.use(FakePeerMgr(peer=self.peer(init=True), gated=True))
        self.opener.connectPeer()
        self.settle(lambda: len(mgr.calls) == 1, 'add_peer to be called')
        self.opener.connectStr = OTHER
        self.assertTrue(self.opener.connecting)
        self.release(mgr)
        self.settle(lambda: not self.opener.connecting, 'the connect to end')
        self.assertEqual(('', ''), (self.opener.connectResult, self.opener.connectError))

    def test_editing_clears_the_line(self):  # C18
        self.connect_and_finish(FakePeerMgr(peer=self.peer(init=True)))
        self.assertEqual(CONNECTED, self.opener.connectResult)
        changes = []
        self.opener.connectResultChanged.connect(lambda: changes.append(1))
        self.opener.connectStr = TARGET + ' '
        self.assertEqual(('', ''), (self.opener.connectResult, self.opener.connectError))
        self.assertEqual([1], changes)
        self.connect_and_finish(FakePeerMgr(exc=Exception('boom')))
        self.assertEqual('Could not connect: boom', self.opener.connectError)
        self.opener.connectStr = TARGET + ' '
        self.assertEqual(('', ''), (self.opener.connectResult, self.opener.connectError))

    def test_no_connect_while_a_channel_opens(self):  # C4, C16 preparation
        mgr = FakePeerMgr(peer=self.peer(init=True))
        self.use(mgr)
        self._start_opening()
        self.assertTrue(self.opener.opening)
        self.opener.connectPeer()
        self.assertEqual([], self.on_loop(lambda: list(mgr.calls)))
        self.assertFalse(self.opener.connecting)
        self.open_release.set()
        self.settle(lambda: not self.opener.opening, 'the opening to end')
        self.opener.connectPeer()
        self.settle(lambda: not self.opener.connecting and len(mgr.calls) == 1, 'the connect to end')
        self.assertEqual([TARGET], mgr.calls)

    def test_destroyed_while_a_channel_opens(self):  # C16 (edit E2: the thread's exceptions are the oracle)
        started = []
        real_thread = threading.Thread

        class RecordingThread(real_thread):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                started.append(self)
        self.use(FakePeerMgr(peer=self.peer(init=True)))
        with mock.patch(MOD + '.threading.Thread', RecordingThread):
            self._start_opening()
        delete_qobject(self.opener)
        self.open_release.set()
        started[0].join(10)
        self.assertFalse(started[0].is_alive())
        QCoreApplication.processEvents()
        self.assertEqual([], self.thread_errors)
        self.assertEqual([], self.slot_errors)

    def test_no_opening_while_connecting(self):  # C5, C6
        made = []
        mgr = self.use(FakePeerMgr(peer=self.peer(init=True), gated=True))
        self.opener.amount = QEAmount(amount_sat=300_000)
        self.assertTrue(self.opener.valid)
        self.opener.finalizerChanged.connect(lambda: made.append(1))
        self.opener.connectPeer()
        self.settle(lambda: len(mgr.calls) == 1, 'add_peer to be called')
        with mock.patch(MOD + '.QETxFinalizer', _FakeFinalizer):
            self.opener.openChannel()
        self.assertEqual([], made)
        # the body of do_open_channel (after the confirmation and the authentication) while connecting
        events = []
        self.opener.channelOpening.connect(lambda peer: events.append(('opening', peer)))
        self.opener.channelOpenError.connect(lambda message: events.append(('error', message)))
        self.opener.do_open_channel(_FakeTx(), TARGET, 'pw')
        self.opener.authProceed()
        self.assertEqual([('opening', TARGET), ('error', 'Could not connect to channel peer')], events)
        self.assertEqual([], self.open_calls)
        self.assertFalse(self.opener.opening)
        self.release(mgr)
        self.settle(lambda: not self.opener.connecting, 'the connect to end')

    def _start_opening(self):
        self.opener.do_open_channel(_FakeTx(), TARGET, 'pw')
        self.opener.authProceed()
        self.settle(lambda: len(self.open_calls) == 1, 'open_channel to be called')


class _FakeFinalizer:
    def __init__(self, parent, make_tx, accept, amount_of=None):  # amount_of: BR-79 (track max-channel)
        self.make_tx, self.accept, self.amount_of = make_tx, accept, amount_of


class _FakeTx:
    def output_value_for_address(self, address):
        return 300_000

    def is_complete(self):
        return True


class TestOpenStillWorks(_OpenerCase):  # edit E5: the guards leave the opening path working

    def test_open_channel_makes_the_finalizer(self):
        self.use(FakePeerMgr(peer=self.peer(init=True)))
        self.opener.amount = QEAmount(amount_sat=300_000)
        made = []
        self.opener.finalizerChanged.connect(lambda: made.append(1))
        with mock.patch(MOD + '.QETxFinalizer', _FakeFinalizer):
            self.opener.openChannel()
        self.assertEqual([1], made)

    def test_the_body_starts_the_open_thread(self):
        self.use(FakePeerMgr(peer=self.peer(init=True)))
        events = []
        self.opener.channelOpening.connect(lambda peer: events.append(('opening', peer)))
        self.opener.channelOpenError.connect(lambda message: events.append(('error', message)))
        self.opener.do_open_channel(_FakeTx(), self.opener._connect_str_resolved, 'pw')
        self.opener.authProceed()
        self.assertTrue(self.opener.opening)
        self.settle(lambda: len(self.open_calls) == 1, 'open_channel to be called')
        self.assertEqual(TARGET, self.open_calls[0]['connect_str'])
        self.assertEqual(300_000, self.open_calls[0]['funding_sat'])
        self.open_release.set()
        self.settle(lambda: not self.opener.opening, 'the opening to end')
        self.assertEqual([('opening', TARGET), ('error', 'peer gone')], events)

    def test_a_successful_opening_frees_connect_too(self):
        # the implementer's own mutation (the open thread freed Connect only after a failure) left every cell green
        chan = types.SimpleNamespace(channel_id=bytes(32), has_onchain_backup=lambda: True,
                                     constraints=types.SimpleNamespace(funding_txn_minimum_depth=3))

        def open_channel(**kw):
            self.open_calls.append(kw)
            self.open_release.wait(10)
            return chan, kw['funding_tx']
        self.lnworker.open_channel = open_channel
        mgr = self.use(FakePeerMgr(peer=self.peer(init=True)))
        successes = []
        self.opener.channelOpenSuccess.connect(lambda *args: successes.append(args))
        started = []
        real_thread = threading.Thread

        class RecordingThread(real_thread):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                started.append(self)
        with mock.patch(MOD + '.threading.Thread', RecordingThread):
            self.opener.do_open_channel(_FakeTx(), TARGET, 'pw')
            self.opener.authProceed()
        self.settle(lambda: len(self.open_calls) == 1, 'open_channel to be called')
        self.assertTrue(self.opener.opening)
        self.open_release.set()
        started[0].join(10)
        self.assertFalse(started[0].is_alive())
        QCoreApplication.processEvents()  # the thread's signals, queued in its order
        self.assertEqual([('00' * 32, True, 3, True)], successes)
        self.assertFalse(self.opener.opening)
        self.opener.connectPeer()
        self.settle(lambda: not self.opener.connecting and len(mgr.calls) == 1, 'the connect to end')
        self.assertEqual([TARGET], mgr.calls)

    def test_the_opening_gets_the_node_text_without_spaces(self):  # round 1 (P4)
        self.use(FakePeerMgr(peer=self.peer(init=True)))
        self.opener.connectStr = ' ' + TARGET + '  '
        self.opener.amount = QEAmount(amount_sat=300_000)
        self.assertIs(True, self.opener.valid)
        with mock.patch(MOD + '.QETxFinalizer', _FakeFinalizer):
            self.opener.openChannel()
        self.opener._finalizer.accept(_FakeTx())  # what the finalizer calls once the transaction is signed
        self.opener.authProceed()
        self.settle(lambda: len(self.open_calls) == 1, 'open_channel to be called')
        self.assertEqual(TARGET, self.open_calls[0]['connect_str'])
        self.open_release.set()
        self.settle(lambda: not self.opener.opening, 'the opening to end')


class TestTheBackupPlaceFirst(_OpenerCase):
    """track open-gate (design v2 §2.1, plan v2 Р1, Р11; Ц14 / V14): Connect and "Open Channel..." refuse until a place
    of the channel backup is chosen — the Python slots too, so no QML can go round the badge; once chosen, the wallet's
    gate reaches lnworker.open_channel"""

    def chosen(self, value):
        self.wallet.channelBackup = types.SimpleNamespace(place_chosen=lambda: value)

    def test_refused_without_a_place(self):
        mgr = self.use(FakePeerMgr(peer=self.peer(init=True)))
        self.opener.amount = QEAmount(amount_sat=300_000)
        made = []
        self.opener.finalizerChanged.connect(lambda: made.append(1))
        events = []
        self.opener.channelOpenError.connect(lambda message: events.append(message))
        got = {}
        for name, backup, gate in (('no place', types.SimpleNamespace(place_chosen=lambda: False), object()),
                                   ('no backup', None, object()),
                                   ('no gate (fix round 1, A N1)', types.SimpleNamespace(place_chosen=lambda: True), None)):
            self.wallet.channelBackup = backup
            self.wallet.channelGate = gate
            self.opener.connectPeer()
            with mock.patch(MOD + '.QETxFinalizer', _FakeFinalizer):
                self.opener.openChannel()
            self.opener.do_open_channel(_FakeTx(), TARGET, 'pw')
            self.opener.authProceed()
            QCoreApplication.processEvents()
            got[name] = (len(mgr.calls), len(made), len(self.open_calls), self.opener.connecting, self.opener.opening)
        self.assertEqual({'no place': (0, 0, 0, False, False), 'no backup': (0, 0, 0, False, False),
                          'no gate (fix round 1, A N1)': (0, 0, 0, False, False)}, got)
        self.assertEqual(['First choose where to keep the channel backup: the “Channel backup” line at the top.'] * 3,
                         events)

    def test_with_a_place_the_gate_reaches_the_core(self):
        self.use(FakePeerMgr(peer=self.peer(init=True)))
        gate = object()
        self.chosen(True)
        self.wallet.channelGate = gate
        self.opener.do_open_channel(_FakeTx(), TARGET, 'pw')
        self.opener.authProceed()
        self.settle(lambda: len(self.open_calls) == 1, 'open_channel to be called')
        self.assertIs(gate, self.open_calls[0]['gate'])
        self.open_release.set()
        self.settle(lambda: not self.opener.opening, 'the opening to end')


class TestBindings(_OpenerCase):  # round 1 (N2): what a QML binding sees, i.e. the change notifications

    def test_the_connect_buttons_binding(self):
        engine = QQmlEngine()
        engine.rootContext().setContextProperty('channelopener', self.opener)
        c = QQmlComponent(engine)
        # the gate alone, and the whole expression of the Connect button's `enabled:`
        c.setData(b'import QtQml\nQtObject {\n property bool valid: channelopener.connectStrValid\n'
                  b' property bool enabled: channelopener.connectStrValid && !channelopener.connecting'
                  b' && !channelopener.opening\n}', QUrl())
        obj = c.create()
        self.assertIsNotNone(obj, c.errorString())
        try:
            self.assertEqual((False, False), (obj.property('valid'), obj.property('enabled')))
            self.lnworker.lnpeermgr = FakePeerMgr(peer=self.peer(init=True))
            self.opener.connectStr = TARGET
            self.assertEqual((True, True), (obj.property('valid'), obj.property('enabled')))
            self.opener.connectStr = 'not a node'
            self.assertEqual((False, False), (obj.property('valid'), obj.property('enabled')))
            self.opener.connectStr = TARGET
            self.assertEqual((True, True), (obj.property('valid'), obj.property('enabled')))
            # while a channel opens, and once it ended
            self._start_opening()
            self.assertEqual((True, False), (obj.property('valid'), obj.property('enabled')))
            self.open_release.set()
            self.settle(lambda: not self.opener.opening, 'the opening to end')
            self.assertEqual((True, True), (obj.property('valid'), obj.property('enabled')))
            # while it connects, and once it ended
            mgr = FakePeerMgr(peer=self.peer(init=True), gated=True)
            self.lnworker.lnpeermgr = mgr
            self.opener.connectPeer()
            self.assertEqual((True, False), (obj.property('valid'), obj.property('enabled')))
            self.release(mgr)
            self.settle(lambda: not self.opener.connecting, 'the connect to end')
            self.assertEqual((True, True), (obj.property('valid'), obj.property('enabled')))
        finally:
            delete_qobject(obj)
            delete_qobject(c)
            delete_qobject(engine)

    def _start_opening(self):
        self.opener.do_open_channel(_FakeTx(), TARGET, 'pw')
        self.opener.authProceed()
        self.settle(lambda: len(self.open_calls) == 1, 'open_channel to be called')


class TestConnectGate(_OpenerCase):  # edit E4

    def test_connect_str_valid(self):
        self.assertFalse(self.opener.connectStrValid)  # connectStr None at creation
        for text, valid in (('', False), (PK.hex(), True), (TARGET, True), (PK.hex() + '@host:abc', True),
                            ('zz' + PK.hex()[2:], False), (PK.hex()[:-2], False), (PK.hex() + '@', False)):
            with self.subTest(text=text):
                self.opener.connectStr = text
                self.assertIs(valid, self.opener.connectStrValid)
        self.opener.connectStr = TARGET
        self.config.LIGHTNING_USE_GOSSIP = False
        self.assertIs(False, self.opener.connectStrValid)
        self.config.LIGHTNING_USE_GOSSIP = True
        self.opener._wallet = None
        self.assertIs(False, self.opener.connectStrValid)

    def test_refusals_call_nothing(self):
        mgr = FakePeerMgr(peer=self.peer(init=True))
        self.lnworker.lnpeermgr = mgr
        self.opener.connectStr = 'not a node'
        self.opener.connectPeer()
        self.opener.connectStr = TARGET
        self.config.LIGHTNING_USE_GOSSIP = False
        self.opener.connectPeer()
        self.config.LIGHTNING_USE_GOSSIP = True
        self.wallet.wallet.lnworker = None
        self.opener.connectPeer()
        self.assertEqual([], self.on_loop(lambda: list(mgr.calls)))
        self.assertEqual([], self.connecting_changes)
        self.assertEqual(('', ''), (self.opener.connectResult, self.opener.connectError))


def _entry(n, alias):
    return NodeEntry(bytes([2]) + bytes([n]) * 32, alias, 1000 - n, 1, '5.9.0.%d' % n, 9735)


class TestSearchOrderAndCompletion(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    # the index order (largest first): a name containing 'kes' before the ones starting with it
    INDEX = [(e.alias.lower(), e) for e in (_entry(1, 'Big Kestrel'), _entry(2, 'Kestrel'), _entry(3, 'The kestrel'),
                                            _entry(4, 'kestrel two'), _entry(5, 'Osprey'))]

    def test_names_starting_with_the_text_first(self):
        self.assertEqual(['Kestrel', 'kestrel two', 'Big Kestrel', 'The kestrel'],
                         [e.alias for e in search(self.INDEX, 'kes')])
        self.assertEqual(['Kestrel', 'kestrel two', 'Big Kestrel', 'The kestrel'],
                         [e.alias for e in search(self.INDEX, '  KES ')])
        self.assertEqual(['Kestrel', 'kestrel two', 'Big Kestrel'], [e.alias for e in search(self.INDEX, 'kes', limit=3)])
        self.assertEqual(['Kestrel'], [e.alias for e in search(self.INDEX, 'kes', limit=1)])
        self.assertEqual(['The kestrel'], [e.alias for e in search(self.INDEX, 'the')])
        self.assertEqual([], search(self.INDEX, 'heron'))

    def test_completion_of(self):
        for alias, typed, rest in (
                ('ACINQ', 'ac', 'INQ'), ('ACINQ', '  ac', 'INQ'), ('Kestrel', 'KES', 'trel'),
                ('ACINQ', 'acinq', ''), ('ACINQ', 'x', ''), ('ACINQ', '', ''), ('ACINQ', None, ''), ('', 'a', ''),
                ('Big Kestrel', 'kes', ''),
                ('ACINQ Node', 'acinq ', 'Node'), ('ACINQ', 'acinq ', ''),
                # 'İ'.lower() is two characters: the rest is found on the alias, not at len(typed)
                ('İstanbul', 'i̇s', 'tanbul'), ('İstanbul', 'i', ''),
                # right to left: a hint after the typed text would stand on the wrong side
                ('שלום עולם', 'של', ''), ('Kestrel ש', 'kes', ''),
                # round 1 (T1a): the typed part right to left, the rest left to right
                ('שלום ACINQ', 'שלום ', ''),
        ):
            with self.subTest(alias=alias, typed=typed):
                self.assertEqual(rest, completion_of(alias, typed))

    def test_the_openers_completion(self):
        opener = QEChannelOpener()
        self.addCleanup(delete_qobject, opener)
        opener._search_index = self.INDEX
        self.assertEqual('', opener.searchCompletion)
        opener.searchText = 'kes'
        self.assertEqual('trel', opener.searchCompletion)
        opener.searchText = 'the k'
        self.assertEqual('estrel', opener.searchCompletion)
        opener.searchText = 'estrel'  # the first result contains it, does not start with it
        self.assertEqual('Big Kestrel', opener.searchResults[0]['alias'])
        self.assertEqual('', opener.searchCompletion)
        opener.searchText = 'heron'
        self.assertEqual('', opener.searchCompletion)


class TestTheMiddleOfANameIsFound(unittest.TestCase):
    """BR-499: a short text that starts more than ten names still shows the names with it in their middle"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def _opener(self, index):
        opener = QEChannelOpener()
        self.addCleanup(delete_qobject, opener)
        opener._search_index = [(e.alias.lower(), e) for e in index]
        return opener

    def test_eleven_and_more_names_start_with_it(self):
        # the index order (largest first): fourteen 'Lnd-…' nodes, then two with 'lnd' inside the name, the smallest
        index = [_entry(n, 'Lnd-%02d' % n) for n in range(1, 15)] + [_entry(20, 'Bitcoin LND'), _entry(21, 'My lnd box')]
        opener = self._opener(index)
        opener.searchText = 'lnd'
        self.assertEqual(['Lnd-01', 'Lnd-02', 'Lnd-03', 'Lnd-04', 'Lnd-05', 'Lnd-06', 'Lnd-07', 'Lnd-08',
                          'Bitcoin LND', 'My lnd box'], [r['alias'] for r in opener.searchResults])
        self.assertEqual('-01', opener.searchCompletion)  # the pale rest of the first name, as before (BR-50)

    def test_many_of_both_share_the_list(self):
        index = ([_entry(n, 'Lnd-%02d' % n) for n in range(1, 15)]
                 + [_entry(20 + k, 'Hub lnd %d' % k) for k in range(8)])
        opener = self._opener(index)
        opener.searchText = 'LND'
        self.assertEqual(['Lnd-01', 'Lnd-02', 'Lnd-03', 'Lnd-04', 'Lnd-05',
                          'Hub lnd 0', 'Hub lnd 1', 'Hub lnd 2', 'Hub lnd 3', 'Hub lnd 4'],
                         [r['alias'] for r in opener.searchResults])


_FIELD_SCRIPT = r'''
import json, os, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QMetaObject, Qt, pyqtProperty, QEvent, Q_RETURN_ARG, Q_ARG
from PyQt6.QtGui import QGuiApplication, QInputMethodEvent, QKeyEvent
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

class Dummy(QObject):  # M3Theme imports org.electrum
    pass

class Config(QObject):
    @pyqtProperty(str, constant=True)
    def m3Theme(self):
        return 'light'

app = QGuiApplication(sys.argv[:1])
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
m3dir = sys.argv[1]
engine = QQmlEngine()
config = Config()
engine.rootContext().setContextProperty('Config', config)
engine.rootContext().setContextProperty('FixedFont', 'monospace')

def spin(ms):
    t0 = time.monotonic()
    while (time.monotonic() - t0) * 1000 < ms:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Window\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + 'Window {\n id: win\n width: 400\n height: 400\n visible: true\n'
       + ' property QtObject m3: M3Theme {}\n property int acceptedCount: 0\n'
       + ' M3TextField { id: tf; objectName: "tf"; y: 20; width: 300; label: "Search"; completion: "NQ";'
       + ' onAccepted: win.acceptedCount++ }\n'
       + ' M3TextField { id: plain; objectName: "plain"; y: 200; width: 300; label: "Other" }\n'
       + ' function isPlain(t) { return t.textFormat === Text.PlainText }\n'
       + '}\n')
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)
w.requestActivate()
spin(50)
tf = w.findChild(QObject, 'tf')
field = tf.property('field')
hint = tf.findChild(QObject, 'completionHint')
plain = w.findChild(QObject, 'plain')
plain_hint = plain.findChild(QObject, 'completionHint')

def state():
    right = field.property('cursorRectangle').x() + field.property('cursorRectangle').width()
    return {'visible': hint.property('visible'), 'x': hint.property('x'), 'cursor_right': right,
            'right_edge': hint.property('x') + hint.property('width'),
            'field_inner_right': field.property('width') - field.property('rightPadding'),
            'text': hint.property('text'),
            'opacity': hint.property('opacity'), 'color': hint.property('color').name(),
            'field_color': field.property('color').name(),
            'plain': QMetaObject.invokeMethod(w, 'isPlain', Qt.ConnectionType.DirectConnection,
                                              Q_RETURN_ARG('QVariant'), Q_ARG('QVariant', hint)),
            'field_text': field.property('text')}

out = {}
field.setProperty('text', 'ACI')
QMetaObject.invokeMethod(field, 'forceActiveFocus', Qt.ConnectionType.DirectConnection)
field.setProperty('cursorPosition', 3)
spin(30)
out['typed'] = state()
QGuiApplication.sendEvent(field, QInputMethodEvent('n', []))
spin(30)
out['composing'] = [hint.property('visible'), field.property('preeditText'), hint.property('x'),
                    field.property('cursorRectangle').x() + field.property('cursorRectangle').width()]
QGuiApplication.sendEvent(field, QInputMethodEvent('', []))
spin(30)
out['composed_nothing'] = hint.property('visible')
field.setProperty('cursorPosition', 1)
spin(30)
out['cursor_inside'] = hint.property('visible')
field.setProperty('cursorPosition', 3)
spin(30)
out['cursor_back'] = hint.property('visible')
tf.setProperty('completion', 'X' * 40)
spin(30)
out['long_completion'] = state()
field.setProperty('text', 'ACINQ ' * 12)
field.setProperty('cursorPosition', len('ACINQ ' * 12))
spin(30)
out['long_typed'] = state()
field.setProperty('text', 'ACI')
tf.setProperty('completion', 'NQ')
field.setProperty('cursorPosition', 3)
spin(30)
for etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
    QGuiApplication.sendEvent(field, QKeyEvent(etype, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, '\r'))
spin(30)
out['enter'] = [w.property('acceptedCount'), field.property('text')]
tf.setProperty('completion', '')
spin(30)
out['no_completion'] = hint.property('visible')
tf.setProperty('completion', 'NQ')
QMetaObject.invokeMethod(plain.property('field'), 'forceActiveFocus', Qt.ConnectionType.DirectConnection)
spin(30)
out['no_focus'] = hint.property('visible')
plain.property('field').setProperty('text', 'abc')
spin(30)
out['plain'] = [plain.property('completion'), plain_hint.property('visible')]
print('JSON ' + json.dumps(out))
'''


class TestCompletionInTheField(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _FIELD_SCRIPT, M3], capture_output=True, text=True, env=env,
                              cwd=ROOT, timeout=180)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if proc.returncode != 0 or not lines:
            raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
        cls.out = json.loads(lines[-1][5:])
        if 'error' in cls.out:
            raise AssertionError(cls.out['error'] + '\n' + proc.stderr[-3000:])

    def test_right_after_the_typed_text(self):
        s = self.out['typed']
        self.assertIs(True, s['visible'])
        self.assertEqual(s['cursor_right'], s['x'])
        self.assertEqual('NQ', s['text'])
        self.assertIs(True, s['plain'])
        self.assertEqual('ACI', s['field_text'])
        # round 1 (N3): pale, a hint and not the field's text: drawn at the opacity of the plan, in a colour other
        # than the typed text's
        self.assertAlmostEqual(0.6, s['opacity'])
        self.assertNotEqual(s['field_color'], s['color'])

    def test_after_a_composed_word_and_hidden_with_the_cursor_elsewhere(self):
        # track node-search (BR-53, brief item 4): a word the keyboard still composes counts, so the hint shows at
        # once and stands right after that word (was: hidden while composing)
        self.assertEqual([True, 'n'], self.out['composing'][:2])
        self.assertEqual(self.out['composing'][2], self.out['composing'][3])
        self.assertGreater(self.out['composing'][2], self.out['typed']['x'])  # after 'ACI' + 'n', not after 'ACI'
        self.assertIs(True, self.out['composed_nothing'])
        self.assertIs(False, self.out['cursor_inside'])
        self.assertIs(True, self.out['cursor_back'])

    def test_a_long_name_is_cut_and_follows_the_scroll(self):
        # a long rest: drawn up to the field's right padding, not beyond
        s = self.out['long_completion']
        self.assertIs(True, s['visible'])
        self.assertEqual(s['cursor_right'], s['x'])
        self.assertEqual(s['field_inner_right'], s['right_edge'])
        # typed text longer than the field: the field scrolls it, the cursor stands at its right edge, the hint has no
        # room left and is not drawn
        s = self.out['long_typed']
        self.assertEqual(s['cursor_right'], s['x'])
        self.assertGreaterEqual(s['x'], s['field_inner_right'])
        self.assertIs(False, s['visible'])

    def test_enter_and_the_typed_text(self):
        self.assertEqual([1, 'ACI'], self.out['enter'])

    def test_nothing_without_a_completion_or_the_focus(self):
        self.assertIs(False, self.out['no_completion'])
        self.assertIs(False, self.out['no_focus'])
        self.assertEqual(['', False], self.out['plain'])


class TestChannelWindowLinters(unittest.TestCase):
    """linter: reads product sources as text (OpenChannelDialog.qml, ChannelsTab.qml)."""

    def setUp(self):
        self.dlg = _read('electrum', 'gui', 'qml', 'components_m3', 'OpenChannelDialog.qml')

    def _block_after(self, text, marker):
        start = text.index(marker)
        indent = text.rindex('\n', 0, start) + 1
        pad = text[indent:start]
        end = text.index('\n' + pad + '}\n', start)
        return text[start:end]

    def test_the_connect_block(self):
        dlg = self.dlg
        node = dlg.index('id: nodeUri')
        choice = dlg.index('id: nodeChoice')
        start = dlg.index('// Platurum (BR-39): Connect to the node of the field')
        self.assertLess(node, start)
        self.assertLess(start, choice)
        block = self._block_after(dlg, 'ColumnLayout {\n                    Layout.fillWidth: true\n'
                                       '                    visible: Config.useGossip\n                    spacing: m3.space8')
        self.assertIn('enabled: channelopener.connectStrValid && !channelopener.connecting && !channelopener.opening\n',
                      block)
        # BR-78 (plan v2 R7', N5): the press is the allowance; the request for the permission to notify comes AFTER
        # connectPeer, so that nothing of it can stop the Connect; no check any more
        clicked = self._block_after(block, 'onClicked: {')
        self.assertEqual(['onClicked: {', 'channelopener.connectPeer()', 'AppController.askNotificationPermissionOnce()'],
                         [x.strip() for x in clicked.split('\n') if x.strip()])
        self.assertNotIn('M3CheckRow', block)
        self.assertNotIn('allowIncoming', dlg)
        self.assertNotIn('Allow this node to open a channel to me', dlg)
        self.assertIn("? qsTranslate('OpenChannelDialog', 'Connecting…')\n", block)
        self.assertIn(": qsTranslate('OpenChannelDialog', 'Connect')\n", block)
        self.assertIn('visible: channelopener.connecting\n', block)  # the spinner
        line = block[block.index('M3Text {'):]
        self.assertIn('color: channelopener.connectError !== \'\' ? m3.error : m3.surfaceOn\n', line)
        self.assertIn("text: channelopener.connectError !== '' ? channelopener.connectError : channelopener.connectResult",
                      line)
        self.assertNotIn('textFormat', line)  # M3Text's own PlainText
        # track node-address (BR-372): the funds rule of Max (channelopener.canFund), not a confirmed balance
        self.assertIn('enabled: channelopener.valid && channelopener.canFund && !channelopener.connecting\n', dlg)

    def test_the_search_enter_and_completion(self):
        dlg = self.dlg
        search_field = dlg[dlg.index('id: searchField'):dlg.index('id: searchTimer')]
        # track node-search (BR-53): the shown text (with a word the keyboard still composes) drives the search
        self.assertIn('completion: channelopener.searchText === searchField.displayText'
                      ' ? channelopener.searchCompletion : \'\'\n', search_field)
        self.assertIn('onAccepted: root._acceptSearch()\n', search_field)
        # track node-search (BR-57): the arrow and the tap, the magnifier action key and the Search key pick as Enter
        for line in ('onCompletionAccepted: root._acceptSearch()', 'completionAcceptable: true',
                     'searchKeyAccepts: true', 'field.EnterKey.type: Qt.EnterKeySearch',
                     'onDisplayTextChanged: searchTimer.restart()'):
            with self.subTest(line=line):
                self.assertIn('\n                        ' + line + '\n', search_field)
        self.assertNotIn('onTextChanged', search_field)
        body = dlg[dlg.index('    function _acceptSearch() {\n'):]
        body = body[:body.index('\n    }\n') + len('\n    }\n')]
        lines = [x.strip() for x in body.split('\n') if x.strip() and not x.strip().startswith('//')]
        self.assertEqual(['function _acceptSearch() {', 'searchTimer.stop()',
                          'channelopener.searchText = searchField.displayText',
                          'if (channelopener.searchResults.length > 0)', 'root._pickSearchResult(0)', '}'], lines)

    def test_the_hint_without_the_capacity(self):
        self.assertIn("qsTranslate('OpenChannelDialog', 'Node names are chosen by their owners and are not verified: "
                      "check the node id.')", self.dlg)
        details = self.dlg[self.dlg.index('    function _nodeDetails(node) {'):]
        self.assertNotIn('node.capacity', details[:details.index('\n    }\n')])

    def test_the_node_id_row_of_the_channels_tab(self):
        tab = _read('electrum', 'gui', 'qml', 'components_m3', 'ChannelsTab.qml')
        summary = tab[tab.index('id: summary'):tab.index('id: actions')]
        row = self._block_after(summary, 'M3DetailRow {')
        for line in ("label: qsTranslate('WalletDetails', 'Lightning Node ID')",
                     "text: root._lightning ? Daemon.currentWallet.lightningNodePubkey : ''",
                     'visible: root._lightning', 'monospace: true', 'shareable: true', 'customShare: true',
                     'var help = Daemon.currentWallet.lightningHasRecoverableChannels',
                     "? qsTranslate('Channels', 'Other nodes can open a channel to you only after you connect to them "
                     "(Open channel → Connect).')",
                     ": qsTranslate('Channels', 'A channel another node opens to you cannot be recovered from your "
                     "seed: the wallet keeps it in the channel backup.')",  # BR-259 (design v1 §6)
                     'text_help: help'):
            with self.subTest(line=line):
                self.assertTrue(any(x.strip() == line for x in row.split('\n')), line)


class TestRecoverableChannelsOfTheWallet(ElectrumTestCase):
    """QEWallet.lightningHasRecoverableChannels, the condition of the check "Allow this node to open a channel to me"
    and of the Channels tab's text (review A Н2, review B N7): true exactly while the core refuses incoming channels
    from nodes not allowed — a deterministic node id, not listening (lightning_listen), "Create recoverable channels"
    on. Real wallets without network, made from fresh random keys; the expected values are that rule, by hand."""
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def _qewallet(self, text: str):
        wallet = restore_wallet_from_text__for_unittest(
            text, path=None, config=SimpleConfig({'electrum_path': self.electrum_path}))['wallet']
        qewallet = QEWallet(wallet)
        self.addCleanup(delete_qobject, qewallet)
        self.addCleanup(qewallet.unregister_callbacks)
        return wallet, qewallet

    async def test_true_exactly_while_the_core_refuses_incoming_channels(self):
        wallet, qewallet = self._qewallet(Mnemonic('en').make_seed(seed_type='segwit'))
        self.assertIs(True, wallet.lnworker.has_deterministic_node_id())
        self.assertIs(True, qewallet.lightningHasRecoverableChannels)
        wallet.config.LIGHTNING_LISTEN = '127.0.0.1:9735'  # the core accepts every incoming channel then
        self.assertIs(False, qewallet.lightningHasRecoverableChannels)
        wallet.config.LIGHTNING_LISTEN = None
        wallet.config.LIGHTNING_USE_RECOVERABLE_CHANNELS = False
        self.assertIs(False, qewallet.lightningHasRecoverableChannels)
        wallet.config.LIGHTNING_USE_RECOVERABLE_CHANNELS = True
        self.assertIs(True, qewallet.lightningHasRecoverableChannels)

    async def test_false_without_a_deterministic_node_id_or_lightning(self):
        # an imported master key: lightning gets a random node key (wallet.init_lightning, "bip39 seeds and imported
        # zprv")
        wallet, qewallet = self._qewallet(BIP32Node.from_rootseed(os.urandom(32), xtype='p2wpkh').to_xprv())
        wallet.init_lightning(password=None)
        self.assertIs(False, wallet.lnworker.has_deterministic_node_id())
        self.assertIs(False, qewallet.lightningHasRecoverableChannels)
        # imported addresses: no lightning
        address = wallet.get_receiving_addresses()[0]
        wallet, qewallet = self._qewallet(address)
        self.assertIsNone(wallet.lnworker)
        self.assertIs(False, qewallet.lightningHasRecoverableChannels)


class TestAllowanceWriters(unittest.TestCase):
    """linter: reads every electrum/**/*.py as text (parsed): the places that name the incoming channel allowances
    (BR-78, plan v2 P1-3) are exactly the closed list below — the store made in LNWallet.__init__, taken and finished by
    the core's rule (Peer), set by the Connect button only, read (fresh) by the pause of the peers and the reconnect loop
    (BR-141). An alias, a new caller or a new method on it is red."""

    EXPECTED = sorted([
        ('electrum/gui/qml/qechannelopener.py', 'QEChannelOpener.connectPeer', 'set'),
        ('electrum/lnpeer.py', 'Peer._on_open_channel', 'finish'),
        ('electrum/lnpeer.py', 'Peer._on_open_channel', 'take'),
        ('electrum/lnpeer.py', 'Peer.on_open_channel', 'finish'),
        ('electrum/lnworker.py', 'LNWallet.__init__', 'IncomingChannelAllowances()'),
        ('electrum/lnworker.py', 'LNWallet.__init__', 'store'),
        # BR-141 (track away-peers plan v3 D7'): the node of a fresh allowance is kept by the pause and redialled
        ('electrum/lnworker.py', 'LNWallet.pause_peers', 'fresh'),
        ('electrum/lnworker.py', 'LNWallet.reestablish_peers_and_channels', 'fresh'),
    ])

    @staticmethod
    def _uses(path, rel):
        import ast
        tree = ast.parse(open(path, encoding='utf-8').read())
        found = []

        def walk(node, scope, parent):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                scope = scope + [node.name]
            if isinstance(node, ast.Attribute) and node.attr == 'incoming_channel_allowances':
                if isinstance(parent, ast.Attribute) and isinstance(parent.ctx, ast.Load):
                    what = parent.attr
                elif isinstance(node.ctx, ast.Store):
                    what = 'store'
                else:
                    what = 'alias or other'
                found.append((rel, '.'.join(scope), what))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id == 'IncomingChannelAllowances':
                found.append((rel, '.'.join(scope), 'IncomingChannelAllowances()'))
            for child in ast.iter_child_nodes(node):
                walk(child, scope, node)
        walk(tree, [], None)
        return found

    def test_the_closed_list(self):
        found = []
        for base, _dirs, names in os.walk(os.path.join(ROOT, 'electrum')):
            for name in names:
                if name.endswith('.py'):
                    path = os.path.join(base, name)
                    found += self._uses(path, os.path.relpath(path, ROOT).replace(os.sep, '/'))
        self.assertEqual(self.EXPECTED, sorted(found))
