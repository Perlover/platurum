"""Platurum, track gossip-default (BR-17): the QML GUI's side of own pathfinding by default.

Behaviour (the real code; stand-ins only for the core objects it reads):
- TestGossipMapState (C5, edits E1/E2 of the plan check): rules R0-R6 of plan v3 §2 on stand-in networks
  (channel_db: data_loaded + num_usable_channels; lngossip: the estimate + unknown ids), with an injected clock
  for the latch. Expected values are literals from the plan's rules.
- TestQENetworkMapState (C5): the real QENetwork recomputes on its events and notifies QML on every change of the
  state, also of the loading flag alone (the checker's mutation of plan v1), never on an unchanged one; the
  notice texts as literals; while loading it rechecks on a timer (the core fires no event when the gossip peers
  go away), driven directly by the cells.
- TestPaymentErrors (C6): the real QEWallet.on_event_payment_failed and QEInvoice.on_event_payment_failed with
  stand-in selves: what the user is told for each reason and map state.
- TestTrampolineOnWarning (C8): the real QEWallet.trampolineOnWarning on stand-in channels.
- TestStartWritesNoKey (C1d): the start paths of a fresh Android install write no `use_gossip` into the config
  file (QEConfig, QENetwork, the background manager, Daemon.start_network), after a forced save.
- TestChannelOpenerNodes (C7, C9): the real QEChannelOpener: suggestion, "another", search, the worker thread and
  the life cycle; the node lists themselves are stand-ins here (they are measured on a real ChannelDB in
  tests/test_gossip_default.py).
- TestNodeDetailsText: the dialog's JavaScript helper of a node row's supporting line, run in a QJSEngine.
"""
import gc
import json
import os
import shutil
import tempfile
import threading
import types
import unittest
from unittest import mock

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication

from electrum.daemon import Daemon
from electrum.gossip_catch_up import BackgroundCatchUpManager
from electrum.lnutil import NoPathFound
from electrum.simple_config import SimpleConfig

from electrum.gui.qml import qenetwork
from electrum.gui.qml.qechannelopener import QEChannelOpener
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qeinvoice import QEInvoice
from electrum.gui.qml.qenetwork import GossipMapState, QENetwork
from electrum.gui.qml.qepeersuggestion import MapNotLoaded, NodeEntry
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qewallet import QEWallet

from .qt_util import create_qcoreapplication, delete_qobject

NOTICE_45 = ('The map of the Lightning Network is still downloading (45%). Until it is complete, payments may not '
             'find a route. The first download takes tens of megabytes; Wi-Fi is recommended.')
NOTICE_NO_PCT = ('The map of the Lightning Network is still downloading. Until it is complete, payments may not '
                 'find a route. The first download takes tens of megabytes; Wi-Fi is recommended.')
NOTICE_DISK = 'The map of the Lightning Network is loading.'
ERROR_45 = 'No route found: the map of the Lightning Network is still downloading (45%). Try again in a few minutes.'
ERROR_DISK = 'No route found: the map of the Lightning Network is still loading. Try again in a moment.'


class FakeEvent:
    def __init__(self, is_set=True):
        self._set = is_set

    def is_set(self):
        return self._set


class FakeDB:
    def __init__(self, *, loaded=True, usable=40_000):
        self.data_loaded = FakeEvent(loaded)
        self.num_usable_channels = usable


class FakeGossip:
    def __init__(self, estimate=(None, None, None), unknown=0):
        self.estimate = estimate
        self.unknown_ids = set(range(unknown))

    def get_sync_progress_estimate(self):
        return self.estimate


def net(db=None, gossip=None):
    return types.SimpleNamespace(channel_db=db, lngossip=gossip)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


MAINNET = types.SimpleNamespace(NET_NAME='mainnet')
TESTNET = types.SimpleNamespace(NET_NAME='testnet')


class TestGossipMapState(unittest.TestCase):

    def setUp(self):
        self.clock = Clock()
        self.state = GossipMapState(clock=self.clock)
        patcher = mock.patch('electrum.constants.net', MAINNET)
        patcher.start()
        self.addCleanup(patcher.stop)

    def read(self, network, t=None):
        if t is not None:
            self.clock.t = t
        return tuple(self.state.update(network))

    def test_r0_trampoline(self):
        self.assertEqual((False, None, 'none', 0), self.read(net()))
        self.assertEqual((False, None, 'none', 0), self.read(net(FakeDB(), None)))

    def test_r2_stored_map_being_read(self):
        self.assertEqual((True, None, 'disk', -1), self.read(net(FakeDB(loaded=False), FakeGossip())))
        self.assertEqual((True, None, 'disk', 0), self.read(net(FakeDB(loaded=False, usable=0), FakeGossip())))

    def test_r2b_empty_mainnet_map_with_a_peer_before_its_first_reply(self):  # E2
        self.assertEqual((True, None, 'download', 0),
                         self.read(net(FakeDB(usable=0), FakeGossip((0, 0, 0), unknown=0))))

    def test_r2b_empty_mainnet_map_without_peers(self):
        self.assertEqual((True, None, 'download', 0), self.read(net(FakeDB(usable=0), FakeGossip())))

    def test_r3_no_estimate_on_testnet_empty_map(self):
        with mock.patch('electrum.constants.net', TESTNET):
            self.assertEqual((False, None, 'none', 0), self.read(net(FakeDB(usable=0), FakeGossip())))

    def test_r3_no_estimate_with_a_loaded_map(self):
        self.assertEqual((False, None, 'none', -1), self.read(net(FakeDB(usable=40_000), FakeGossip())))

    def test_r4_small_graph_nothing_to_fetch(self):
        self.assertEqual((False, 0, 'none', 0), self.read(net(FakeDB(usable=150), FakeGossip((150, 150, 0)))))
        with mock.patch('electrum.constants.net', TESTNET):
            self.assertEqual((False, 0, 'none', 0), self.read(net(FakeDB(usable=3), FakeGossip((3, 3, 0)))))

    def test_r5_small_graph_fetching(self):
        self.assertEqual((True, 0, 'download', 0),
                         self.read(net(FakeDB(usable=150), FakeGossip((150, 150, 0), unknown=12))))

    def test_r6_downloading(self):
        self.assertEqual((True, 45, 'download', 45), self.read(net(FakeDB(), FakeGossip((20_000, 44_000, 45)))))

    def _full_then(self, times, probe_t, db=None):
        db = db or FakeDB()
        g = FakeGossip((40_000, 40_000, 100))
        for t in times:
            g.estimate = (40_000, 40_000, 100) if t[1] == 100 else (38_000, 40_000, t[1])
            self.read(net(db, g), t[0])
        g.estimate = (38_000, 40_000, 97)
        return self.read(net(db, g), probe_t)

    def test_e1_three_readings_within_30_seconds_do_not_latch(self):
        self.assertEqual((True, 97, 'download', 97), self._full_then([(0, 100), (10, 100), (20, 100)], 25))

    def test_e1_three_readings_over_30_seconds_latch_the_flag_not_the_percentage(self):
        self.assertEqual((False, 97, 'none', 97), self._full_then([(0, 100), (15, 100), (30, 100)], 31))

    def test_e1_a_lower_reading_restarts_the_count(self):
        self.assertEqual((True, 97, 'download', 97),
                         self._full_then([(0, 100), (10, 97), (20, 100), (35, 100)], 36))
        self.state = GossipMapState(clock=self.clock)
        self.assertEqual((False, 97, 'none', 97),
                         self._full_then([(0, 100), (10, 97), (20, 100), (35, 100), (50, 100)], 51))

    def test_e1_no_estimate_restarts_the_count(self):
        db = FakeDB()
        g = FakeGossip((40_000, 40_000, 100))
        self.read(net(db, g), 0)
        g.estimate = (None, None, None)  # no peers for a moment
        self.assertEqual((False, None, 'none', -1), self.read(net(db, g), 10))
        g.estimate = (40_000, 40_000, 100)
        self.read(net(db, g), 20)
        self.read(net(db, g), 30)
        g.estimate = (38_000, 40_000, 97)
        self.assertEqual((True, 97, 'download', 97), self.read(net(db, g), 31))  # 0 and 30 would have latched

    def test_e1_a_disk_reading_restarts_the_count(self):
        db = FakeDB()
        g = FakeGossip((40_000, 40_000, 100))
        self.read(net(db, g), 0)
        db.data_loaded = FakeEvent(False)
        self.read(net(db, g), 10)
        db.data_loaded = FakeEvent(True)
        self.read(net(db, g), 20)
        self.read(net(db, g), 30)
        g.estimate = (38_000, 40_000, 97)
        self.assertEqual((True, 97, 'download', 97), self.read(net(db, g), 31))

    def test_latch_belongs_to_one_map(self):
        db = FakeDB()
        self.assertEqual((False, 97, 'none', 97), self._full_then([(0, 100), (15, 100), (30, 100)], 31, db=db))
        self.assertEqual((False, None, 'none', 0), self.read(net(None, None), 32))  # trampoline: R0
        del db
        gc.collect()  # the old map is gone: a new db object cannot pass for it
        self.assertEqual((True, 45, 'download', 45), self.read(net(FakeDB(), FakeGossip((20_000, 44_000, 45))), 40))


class _QEConfigMixin:
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)
        cls._base = tempfile.mkdtemp(prefix='electrum-unittest-gossip-')
        cls._saved_instance = QEConfig.instance
        cls.config = SimpleConfig({'electrum_path': os.path.join(cls._base, 'electrum')})
        QEConfig.instance = None
        QEConfig(cls.config)

    @classmethod
    def tearDownClass(cls):
        QEConfig.instance = cls._saved_instance
        shutil.rmtree(cls._base)
        super().tearDownClass()


class FakeNetwork:
    def __init__(self, db=None, gossip=None):
        self.channel_db = db
        self.lngossip = gossip
        self.config = None

    def get_local_height(self):
        return 0

    def get_server_height(self):
        return 0


class TestQENetworkMapState(_QEConfigMixin, unittest.TestCase):

    def setUp(self):
        patcher = mock.patch.object(qenetwork, 'GOSSIP_MAP_STATE', GossipMapState())
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch('electrum.constants.net', MAINNET)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.network = FakeNetwork()
        self.qe = QENetwork(self.network)
        self.addCleanup(self._delete)
        self.emitted = []
        self.qe.gossipMapChanged.connect(lambda: self.emitted.append(
            (self.qe.gossipMapLoading, self.qe.gossipSyncProgress, self.qe.gossipMapNotice)))

    def _delete(self):
        self.qe.unregister_callbacks()
        delete_qobject(self.qe)

    def test_flag_change_alone_is_notified(self):  # the checker's mutation of plan v1
        self.network.channel_db = FakeDB(usable=150)
        self.network.lngossip = FakeGossip((150, 150, 0), unknown=12)
        self.qe.on_event_ln_gossip_sync_progress()
        self.assertEqual([(True, 0, 'The map of the Lightning Network is still downloading (0%). Until it is complete, '
                                    'payments may not find a route. The first download takes tens of megabytes; '
                                    'Wi-Fi is recommended.')], self.emitted)
        self.network.channel_db = None  # trampoline turned on: shown 0 % before and after
        self.network.lngossip = None
        self.qe.on_event_ln_gossip_sync_progress()
        self.assertEqual((False, 0, ''), self.emitted[-1])
        self.assertEqual(2, len(self.emitted))
        self.assertFalse(self.qe.gossipMapLoading)

    def test_unchanged_state_is_not_notified(self):
        self.network.channel_db = FakeDB()
        self.network.lngossip = FakeGossip((20_000, 44_000, 45))
        self.qe.on_event_gossip_peers(3)
        self.qe.on_event_unknown_channels(0)
        self.qe.on_event_ln_gossip_sync_progress()
        self.assertEqual([(True, 45, NOTICE_45)], self.emitted)

    def test_db_loaded_event_recomputes(self):  # finding 3 of the v1 check
        self.assertEqual((False, 0, ''), (self.qe.gossipMapLoading, self.qe.gossipSyncProgress,
                                          self.qe.gossipMapNotice))  # no db yet: today's behaviour
        self.network.channel_db = FakeDB(loaded=False)
        self.network.lngossip = FakeGossip((20_000, 44_000, 45))
        self.qe.on_event_gossip_peers(0)
        self.assertEqual((True, -1, NOTICE_DISK), self.emitted[-1])
        self.network.channel_db.data_loaded = FakeEvent(True)
        self.qe.on_event_gossip_db_loaded()
        self.assertEqual((True, 45, NOTICE_45), self.emitted[-1])

    def test_notice_without_percentage(self):
        self.network.channel_db = FakeDB(usable=0)
        self.network.lngossip = FakeGossip()
        self.qe.on_event_gossip_peers(0)
        self.assertEqual((True, 0, NOTICE_NO_PCT), self.emitted[-1])

    def test_peers_gone_without_an_event_end_the_notice_at_the_next_recheck(self):  # review of round 1
        """The core fires no event when the gossip peers go away; while the map is said to be loading the
        QENetwork rechecks it on a timer, so the notice does not stay at "still downloading (45%)"
        once the estimate is gone. The tick is driven directly, no waiting."""
        timer = self.qe._gossip_map_timer
        self.assertFalse(timer.isActive())  # no map (trampoline): no timer
        self.network.channel_db = FakeDB()
        self.network.lngossip = FakeGossip((20_000, 44_000, 45))
        # the state changes on the core's event thread: the timer is started on the Qt thread
        worker = threading.Thread(target=self.qe.on_event_ln_gossip_sync_progress)
        worker.start()
        worker.join(10)
        QCoreApplication.processEvents()
        self.assertEqual([(True, 45, NOTICE_45)], self.emitted)
        self.assertTrue(timer.isActive())
        self.assertEqual(10_000, timer.interval())
        self.network.lngossip.estimate = (None, None, None)  # the last gossip peer went away: no event
        self.assertTrue(self.qe.gossipMapLoading)  # stale until the recheck
        timer.timeout.emit()
        self.assertEqual([(True, 45, NOTICE_45), (False, -1, '')], self.emitted)
        self.assertFalse(timer.isActive())  # not loading: no more rechecks
        timer.timeout.emit()
        self.assertEqual(2, len(self.emitted))

    def test_trampoline_stops_the_recheck(self):  # review of round 1
        timer = self.qe._gossip_map_timer
        self.network.channel_db = FakeDB()
        self.network.lngossip = FakeGossip((20_000, 44_000, 45))
        self.qe.on_event_gossip_peers(3)
        self.assertTrue(timer.isActive())
        self.network.channel_db = None  # trampoline turned on
        self.network.lngossip = None
        self.qe.on_event_ln_gossip_sync_progress()
        self.assertEqual((False, 0, ''), self.emitted[-1])
        self.assertFalse(timer.isActive())


class TestPaymentErrors(unittest.TestCase):

    def setUp(self):
        patcher = mock.patch.object(qenetwork, 'GOSSIP_MAP_STATE', GossipMapState())
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch('electrum.constants.net', MAINNET)
        patcher.start()
        self.addCleanup(patcher.stop)

    def told(self, network, reason):
        wallet = types.SimpleNamespace(network=network)
        fake = types.SimpleNamespace(wallet=wallet, paymentFailed=mock.Mock())
        QEWallet.on_event_payment_failed(fake, wallet, 'k', reason)
        (key, text), = [c.args for c in fake.paymentFailed.emit.call_args_list]
        self.assertEqual('k', key)
        # the invoice page says the same
        inv = types.SimpleNamespace(_wallet=types.SimpleNamespace(wallet=wallet), key='k', statusChanged=mock.Mock(),
                                    update_status=mock.Mock(), set_userinfo=mock.Mock(), _set_insufficient=mock.Mock())
        # (BR-164, explain-next plan v3 D4'': the handler is a qt_event_listener; its body is __wrapped__)
        QEInvoice.on_event_payment_failed.__wrapped__(inv, wallet, 'k', reason)
        inv.set_userinfo.assert_called_once_with('Payment failed: ' + text, QEInvoice.UserinfoStatus.Error)
        return text

    def test_no_path_found_while_downloading(self):
        loading = FakeNetwork(FakeDB(), FakeGossip((20_000, 44_000, 45)))
        for reason in (str(NoPathFound()), str(NoPathFound('Cannot distribute payment over channels.')),
                       'channelDB data not loaded yet!'):
            with self.subTest(reason=reason):
                self.assertEqual(ERROR_45, self.told(loading, reason))

    def test_while_the_stored_map_is_read(self):
        self.assertEqual(ERROR_DISK, self.told(FakeNetwork(FakeDB(loaded=False), FakeGossip()), 'No path found'))

    def test_empty_mainnet_map(self):
        self.assertEqual('No route found: the map of the Lightning Network is still downloading. Try again in a few '
                         'minutes.', self.told(FakeNetwork(FakeDB(usable=0), FakeGossip()), 'No path found'))

    def test_todays_message_otherwise(self):
        for name, network in (
                ('no peers, loaded map (R3)', FakeNetwork(FakeDB(), FakeGossip())),
                ('small graph (R4)', FakeNetwork(FakeDB(usable=150), FakeGossip((150, 150, 0)))),
                ('complete map (R6)', FakeNetwork(FakeDB(), FakeGossip((40_000, 40_000, 100)))),
                ('trampoline (R0)', FakeNetwork())):
            with self.subTest(name):
                self.assertEqual('No path found', self.told(network, 'No path found'))

    def test_other_reasons_unchanged_while_loading(self):
        loading = FakeNetwork(FakeDB(), FakeGossip((20_000, 44_000, 45)))
        self.assertEqual('Insufficient balance', self.told(loading, 'Insufficient balance'))


class TestTrampolineOnWarning(unittest.TestCase):

    def warning(self, chans, trampoline_peers):
        lnworker = types.SimpleNamespace(
            channels={i: c for i, c in enumerate(chans)},
            is_trampoline_peer=lambda node_id: node_id in trampoline_peers)
        return QEWallet.trampolineOnWarning(types.SimpleNamespace(wallet=types.SimpleNamespace(lnworker=lnworker)))

    @staticmethod
    def chan(node_id, closed=False):
        return types.SimpleNamespace(node_id=node_id, is_closed=lambda: closed)

    def test_one_channel(self):
        self.assertEqual('1 channel of this wallet is with a node that is not a trampoline node. It cannot send '
                         'payments while trampoline routing is on.\n\nTurn trampoline routing on?',
                         self.warning([self.chan(b'a'), self.chan(b't'), self.chan(b'c', closed=True)], {b't'}))

    def test_several_channels(self):
        self.assertEqual('2 channels of this wallet are with nodes that are not trampoline nodes. They cannot send '
                         'payments while trampoline routing is on.\n\nTurn trampoline routing on?',
                         self.warning([self.chan(b'a'), self.chan(b'b'), self.chan(b't')], {b't'}))

    def test_none(self):
        self.assertEqual('', self.warning([self.chan(b't'), self.chan(b'c', closed=True)], {b't'}))
        self.assertEqual('', QEWallet.trampolineOnWarning(types.SimpleNamespace(
            wallet=types.SimpleNamespace(lnworker=None))))


class TestStartWritesNoKey(unittest.TestCase):  # C1d

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def test_fresh_android_start_writes_no_use_gossip(self):
        base = tempfile.mkdtemp(prefix='electrum-unittest-gossip-')
        self.addCleanup(shutil.rmtree, base)
        saved = QEConfig.instance
        self.addCleanup(setattr, QEConfig, 'instance', saved)
        with mock.patch('electrum.platform.is_android', return_value=True):
            config = SimpleConfig({'electrum_path': os.path.join(base, 'electrum')})
            QEConfig.instance = None
            QEConfig(config)
            qe = QENetwork(FakeNetwork())
            qe.unregister_callbacks()
            delete_qobject(qe)
            job_service = mock.Mock()
            manager = BackgroundCatchUpManager(config, job_service=job_service, context=object())
            manager.LOCK_TIMEOUT = 0.3
            manager.on_app_start()
            manager.lock.release()
            Daemon.start_network(types.SimpleNamespace(config=config, network=mock.Mock(), fx=mock.Mock(),
                                                       logger=mock.Mock()))
            self.assertIs(True, config.LIGHTNING_USE_GOSSIP)
            config.set_key('platurum_test_marker', 1, save=True)  # forces a save of the file
            with open(os.path.join(base, 'electrum', 'config'), encoding='utf-8') as f:
                saved_config = json.load(f)
        self.assertEqual(1, saved_config['platurum_test_marker'])
        self.assertNotIn('use_gossip', saved_config)


# ---------------------------------------------------------------- the open-channel dialog's object

PK1 = bytes.fromhex('02' + '11' * 32)
PK2 = bytes.fromhex('03' + '22' * 32)
E1 = NodeEntry(PK1, 'ACINQ', 900_000_000_000, 15, '5.9.0.1', 9735)
E2 = NodeEntry(PK2, 'ACINQ', 3_000_000, 3, '5.9.0.2', 9736, channel_open=True)


class Blocking:
    """a stand-in for a node-list function that waits until released; records its calls and thread"""

    def __init__(self, result=None, exc=None):
        self.result, self.exc = result, exc
        self.release = threading.Event()
        self.calls = 0
        self.threads = []

    def __call__(self, *args, **kwargs):
        self.calls += 1
        self.threads.append(threading.current_thread())
        assert self.release.wait(10)
        if self.exc:
            raise self.exc
        return self.result


class TestChannelOpenerNodes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='electrum-unittest-gossip-')
        self.addCleanup(shutil.rmtree, self.base)
        config = SimpleConfig({'electrum_path': os.path.join(self.base, 'electrum')})
        config.LIGHTNING_USE_GOSSIP = True
        self.lnworker = types.SimpleNamespace(uses_trampoline=lambda: False)
        self.wallet = types.SimpleNamespace(
            wallet=types.SimpleNamespace(config=config, lnworker=self.lnworker,
                                         network=types.SimpleNamespace(proxy=None, is_proxy_tor=None)))
        self.opener = QEChannelOpener()
        self.opener._wallet = self.wallet
        self.started = []
        real_thread = threading.Thread
        started = self.started

        class RecordingThread(real_thread):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                started.append(self)
        patcher = mock.patch('electrum.gui.qml.qechannelopener.threading.Thread', RecordingThread)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.errors = []
        hook = mock.patch('threading.excepthook', lambda args: self.errors.append(args.exc_value))
        hook.start()
        self.addCleanup(hook.stop)

    def tearDown(self):
        if not sip.isdeleted(self.opener):
            delete_qobject(self.opener)

    def finish(self, fake):
        """releases the stand-in, waits for the worker to end, then lets the Qt thread take its result"""
        fake.release.set()
        for t in self.started:
            t.join(10)
            self.assertFalse(t.is_alive())
        QCoreApplication.processEvents()

    def test_suggestion_on_a_worker_fills_connect_str(self):  # C7
        fake = Blocking([E1, E2])
        self.opener.amount = QEAmount(amount_sat=300_000)
        with mock.patch('electrum.gui.qml.qechannelopener.top_candidates', fake), \
                mock.patch('electrum.gui.qml.qechannelopener.pick', lambda c, rng, exclude=None: c[0]):
            self.opener.suggestPeer()
            # the slot returned while the analysis is running
            self.assertTrue(self.opener.suggesting)
            self.assertEqual(1, fake.calls)
            self.assertEqual({}, self.opener.suggestion)
            self.opener.suggestPeer()  # a second tap while running: no second analysis
            self.assertEqual(1, fake.calls)
            fake.release.set()
            self.started[0].join(10)
            # the worker is done, but the state is written only by the Qt thread
            self.assertIsNot(threading.main_thread(), fake.threads[0])
            self.assertIsNone(self.opener.connectStr)
            self.assertTrue(self.opener.suggesting)
            QCoreApplication.processEvents()
        self.assertFalse(self.opener.suggesting)
        self.assertEqual('02' + '11' * 32 + '@5.9.0.1:9735', self.opener.connectStr)
        self.assertEqual({'alias': 'ACINQ', 'nodeIdPrefix': '0211111111111111',
                          'channels': 15, 'channelOpen': False, 'otherDevice': False}, self.opener.suggestion)
        self.assertTrue(self.opener.valid)
        self.assertEqual('', self.opener.suggestionError)

    def test_another_node(self):
        fake = Blocking([E1, E2])
        with mock.patch('electrum.gui.qml.qechannelopener.top_candidates', fake):
            self.opener.suggestPeer()
            self.finish(fake)
        first = self.opener.connectStr
        self.opener.suggestAnother()
        self.assertNotEqual(first, self.opener.connectStr)
        self.assertEqual({'02' + '11' * 32 + '@5.9.0.1:9735', '03' + '22' * 32 + '@5.9.0.2:9736'},
                         {first, self.opener.connectStr})
        self.assertEqual(1, fake.calls)  # "another" does not analyse again

    def test_typing_another_node_drops_the_chosen_line(self):
        fake = Blocking([E1])
        with mock.patch('electrum.gui.qml.qechannelopener.top_candidates', fake):
            self.opener.suggestPeer()
            self.finish(fake)
        self.assertEqual('ACINQ', self.opener.suggestion['alias'])
        self.opener.connectStr = '03' + '33' * 32
        self.assertEqual({}, self.opener.suggestion)

    def test_no_suitable_node(self):
        fake = Blocking([])
        with mock.patch('electrum.gui.qml.qechannelopener.top_candidates', fake):
            self.opener.suggestPeer()
            self.finish(fake)
        self.assertEqual('No node in the network map meets the conditions yet. You can paste the address of a node.',
                         self.opener.suggestionError)
        self.assertIsNone(self.opener.connectStr)

    def test_map_gone(self):
        fake = Blocking(exc=MapNotLoaded())
        with mock.patch('electrum.gui.qml.qechannelopener.top_candidates', fake):
            self.opener.suggestPeer()
            self.finish(fake)
        self.assertEqual('The map of the Lightning Network is still loading.', self.opener.suggestionError)
        self.assertFalse(self.opener.suggesting)

    def test_trampoline_mode_does_not_analyse(self):
        self.lnworker.uses_trampoline = lambda: True
        fake = Blocking([E1])
        with mock.patch('electrum.gui.qml.qechannelopener.top_candidates', fake):
            self.opener.suggestPeer()
        self.assertEqual(0, fake.calls)
        self.assertEqual([], self.started)
        self.assertEqual('No node in the network map meets the conditions yet. You can paste the address of a node.',
                         self.opener.suggestionError)

    def test_destroyed_before_the_worker_ends(self):
        fake = Blocking([E1])
        with mock.patch('electrum.gui.qml.qechannelopener.top_candidates', fake):
            self.opener.suggestPeer()
            delete_qobject(self.opener)
            self.finish(fake)
        self.assertEqual([], self.errors)

    # --- search (C9)

    INDEX = [('acinq', E1), ('acinq', E2), ('kraken', NodeEntry(bytes.fromhex('02' + '44' * 32), 'Kraken', 1_000, 1,
                                                                 '5.9.0.4', 9735))]

    def test_search_builds_the_index_on_a_worker(self):
        fake = Blocking(self.INDEX)
        with mock.patch('electrum.gui.qml.qechannelopener.build_alias_index', fake):
            self.opener.searchText = 'aci'
            self.assertFalse(self.opener.searchIndexReady)
            self.assertTrue(self.opener.searchBusy)
            self.assertEqual([], self.opener.searchResults)
            self.opener.searchText = 'acinq'  # typed meanwhile: no second build
            self.assertEqual(1, fake.calls)
            self.finish(fake)
        self.assertTrue(self.opener.searchIndexReady)
        self.assertFalse(self.opener.searchBusy)
        self.assertEqual([
            {'alias': 'ACINQ', 'nodeIdPrefix': '0211111111111111', 'channels': 15,
             'channelOpen': False, 'otherDevice': False},
            {'alias': 'ACINQ', 'nodeIdPrefix': '0322222222222222', 'channels': 3,
             'channelOpen': True, 'otherDevice': False},
        ], self.opener.searchResults)
        self.opener.searchText = 'KRA'  # the index is reused
        self.assertEqual(['Kraken'], [r['alias'] for r in self.opener.searchResults])
        self.assertEqual(1, fake.calls)
        self.opener.searchText = 'acinq'
        self.opener.chooseSearchResult(1)
        self.assertEqual('03' + '22' * 32 + '@5.9.0.2:9736', self.opener.connectStr)
        self.assertEqual('0322222222222222', self.opener.suggestion['nodeIdPrefix'])

    def test_search_error_and_retry(self):
        fake = Blocking(exc=RuntimeError('boom'))
        with mock.patch('electrum.gui.qml.qechannelopener.build_alias_index', fake):
            self.opener.searchText = 'aci'
            self.finish(fake)
            self.assertEqual('Could not read the map of the Lightning Network. Try again.', self.opener.searchError)
            self.assertFalse(self.opener.searchIndexReady)
            fake.exc = None
            fake.result = self.INDEX
            fake.release = threading.Event()
            self.opener.searchText = 'acin'  # the next change of the text tries again
            self.assertEqual(2, fake.calls)
            self.finish(fake)
        self.assertEqual('', self.opener.searchError)
        self.assertEqual(2, len(self.opener.searchResults))

    def test_search_destroyed_during_the_build(self):
        fake = Blocking(self.INDEX)
        with mock.patch('electrum.gui.qml.qechannelopener.build_alias_index', fake):
            self.opener.searchText = 'aci'
            delete_qobject(self.opener)
            self.finish(fake)
        self.assertEqual([], self.errors)


class TestNodeDetailsText(unittest.TestCase):
    """The supporting line of a node row in the open-channel dialog: the dialog's own JavaScript function
    _nodeDetails, taken from OpenChannelDialog.qml and run in a QJSEngine with Qt's translation functions (no
    translator installed: the English source text). One channel is not "1 channels" (review of round 1).
    linter: the function is taken from the source as text (track channel-window labels it, cell rule 3)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def _node_details(self, **node):
        from PyQt6.QtQml import QJSEngine
        path = os.path.join(os.path.dirname(__file__), '..', '..', 'electrum', 'gui', 'qml', 'components_m3',
                            'OpenChannelDialog.qml')
        with open(path, encoding='utf-8') as f:
            src = f.read()
        start = src.index('    function _nodeDetails(node) {')
        end = src.index('\n    }\n', start) + len('\n    }\n')
        # the count goes through the plural API (track translations, D10): the app's own translator answers it,
        # in English (no catalog), as in the app; removed after the cell, so the order of the cells does not matter
        from PyQt6.QtCore import QCoreApplication
        from electrum import i18n
        from electrum.gui.common_qt.i18n import ElectrumTranslator
        i18n.set_language('en_UK')
        translator = ElectrumTranslator()
        self.assertTrue(QCoreApplication.installTranslator(translator))
        self.addCleanup(QCoreApplication.removeTranslator, translator)
        engine = QJSEngine()
        engine.installExtensions(QJSEngine.Extension.TranslationExtension)
        fn = engine.evaluate('(function () {\n' + src[start:end] + '\nreturn _nodeDetails; })()')
        self.assertTrue(fn.isCallable(), fn.toString())
        result = fn.call([engine.toScriptValue(node)])
        self.assertFalse(result.isError(), result.toString())
        return result.toString()

    def test_channel_count_singular_and_plural(self):
        base = dict(nodeIdPrefix='0325262728292a2b', channelOpen=False, otherDevice=False)
        self.assertEqual('0325262728292a2b… · 1 channel', self._node_details(channels=1, **base))
        self.assertEqual('0325262728292a2b… · 812 channels', self._node_details(channels=812, **base))
        self.assertEqual('0325262728292a2b… · 0 channels', self._node_details(channels=0, **base))
        marked = dict(base, channelOpen=True, otherDevice=True)
        self.assertEqual('0325262728292a2b… · 2 channels\nchannel open · channel on another device',
                         self._node_details(channels=2, **marked))
