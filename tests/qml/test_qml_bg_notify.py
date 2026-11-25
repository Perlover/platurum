"""Platurum, track bg-notify (BR-108, BR-151; plan v1 + edits E1-E8 of its check): money that arrives while the app is in
the background is announced at once, by one owner — qeapp.TxNotifier on the asyncio thread — and exactly once.

Behaviour (the notifier made by the product's factory start_tx_notifier, registered through the core's real
util.register_callback; every transaction enters through the real wallet: a real testnet wallet, a real incoming
transaction added by adb.receive_tx_callback / adb.add_transaction, so the real 'new_transaction' event and the real
wallet.get_user_notifications_for_new_txns make the messages; the two routes are recorders; the clock of the notifier
is a list the cell moves; its tick is shortened, the scheduling stays real). The wallet's 'synced' state: the address
synchronizer's answer stands in for a server (no server in a unit test), the wallet's own listener sets the state.
- TestRoutes: in the background on Android one post and nothing for the app (T1, with the log line in plain digits,
  E3); in front one message for the app (T2); not Android: always the app (T8); two wallets (T9).
- TestTheWalletStage: nothing while syncing (T3); a batch of three is one message, two are two, the next batch waits
  for the rate limit (T4); a stopped wallet leaves no entry, both shapes (T10, E7); a failing batch does not stop the
  wallet's notifications (T17, E2); a failing scheduler does not reach the emitter or the other listeners (T16, E1).
- TestTheBackgroundQueue: the second message waits for the rate limit (T5); the app back in front takes it (T7); a post
  that says 'not shown' or fails hands it to the app, once (T6).
- TestThePost: QEAppController._post_tx_notification and _post_incoming_channel_notification under stand-ins of the
  Android classes: an entry of its own for a transaction (track tx-pair, BR-161: the first id of its range while the
  shade is empty; test_qml_tx_pair measures the choice), the app's notifications or only its channel off (BR-151) -> nothing posted,
  False, never a request of the permission (T6, C1); the incoming-channel notifier with the real post: a channel that
  was off does not mark the channel as told, the next event posts (C2).
- TestTheFactory: the notifier follows the application's signal (T13).
- TestOnTheRealController (subprocess, the REAL QEAppController.__init__, a real QEWallet and the real on_wallet_loaded,
  a running event loop; E4, E6): in the background one post and, after the Qt events ran (the return), still one post
  and no message for the app (T18); in front the message reaches the real on_wallet_usernotify only when Qt's events
  run, on Qt's main thread (T14); not on Android, the app's queue holds the second message across the leave until Qt
  runs again (T19); on Android it hands it to the notifier when the app leaves (the stand-in of QGuiApplication's
  signal, the real connections of __init__): posted while Qt is stopped, nothing more at the return (T19a, track
  tx-pair, BR-162 — the only cell of take_back called from a thread where no event loop runs).
Linters (read product sources as text; not behaviour coverage): TestOneOwnerLinter (T11), TestKeptLinter (T15).
Not measured here: that Android delivers Inactive/Suspended before Qt stops, a frozen process, the system notification
itself — the device steps of the track's report.
"""
import asyncio
import gc
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import Qt

from electrum import SimpleConfig, util
from electrum.gui.qml import qeapp
from electrum.gui.qml.qeapp import QEAppController, IncomingChannelNotifier, start_tx_notifier

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from .qt_util import create_qcoreapplication, receive_incoming_tx
from .test_qml_platurum_name import _AndroidClasses, _GuiAppStandIn, PACKAGE

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NB = ' '
SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
SEED_2 = 'wild father tree among universe such mobile favorite target dynamic credit identify'
SEED_3 = 'frost repair depend effort salon ring foam oak cancel receive save usage'

SUSPENDED = Qt.ApplicationState.ApplicationSuspended
ACTIVE = Qt.ApplicationState.ApplicationActive


def nb(text):
    """a hand-written amount with its spaces as the formatter's non-breaking spaces"""
    return text.replace(' ', NB)


def received(grouped):
    return 'New transaction: received ' + nb(grouped) + ' sat'


class _Case(ElectrumTestCase):
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        from electrum.gui.qml.qeconfig import QEConfig
        saved = QEConfig.instance
        self.addCleanup(setattr, QEConfig, 'instance', saved)
        QEConfig.instance = None
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        QEConfig(self.config)  # the grouped amounts of a QML process (BR-31) on, as the app sets them
        self.clock = [1000.0]
        self.posts, self.fronts = [], []
        self.post_result = True
        self.kept = []

    async def wallet(self, seed=SEED):
        w = restore_wallet_from_text__for_unittest(seed, path=None, config=self.config, gap_limit=6)['wallet']
        w.start_network(None)  # started without a server (its task group exists, not joined)
        await self.synced(w, True)
        return w

    async def synced(self, w, value):
        """the address synchronizer's answer stands in for a server; the wallet's own listener sets its state"""
        w.adb.is_up_to_date = lambda: value
        util.trigger_callback('adb_set_up_to_date', w.adb)
        for _ in range(50):
            await asyncio.sleep(0.01)
            if w.is_up_to_date() is value:
                break
        self.assertIs(value, w.is_up_to_date())

    def notifier(self, *, android=True, state=SUSPENDED):
        def post(message):
            self.posts.append(message)
            if isinstance(self.post_result, Exception):
                raise self.post_result
            return self.post_result
        n = start_tx_notifier(to_front=lambda wallet, message: self.fronts.append((wallet, message)),
                              post_background=post, is_android=lambda: android)
        n._now = lambda: self.clock[0]
        n.TICK = 0.01
        n.on_application_state(state)
        self.kept.append(n)  # the registry holds the notifier weakly: the cell keeps it, as QEAppController does
        gc.collect()
        return n

    def receive(self, w, byte, *amounts):
        addrs = w.get_receiving_addresses()
        return receive_incoming_tx(w, byte, [(addrs[i], a) for i, a in enumerate(amounts)])

    async def ticks(self, n=8):
        for _ in range(n):
            await asyncio.sleep(0.02)


class TestRoutes(_Case):

    async def test_in_the_background_one_post(self):  # T1 (+ E3: the log line in plain digits)
        w = await self.wallet()
        n = self.notifier()
        with self.assertLogs(n.logger, 'INFO') as logs:
            self.receive(w, '21', 1_000_000)
            await self.ticks()
        self.assertEqual([received('1 000 000')], self.posts)
        self.assertEqual([], self.fronts)
        self.assertIn("notified in the background: 'New transaction: received 1000000 sat'",
                      [r.getMessage() for r in logs.records])

    async def test_in_front_one_message_for_the_app(self):  # T2
        w = await self.wallet()
        self.notifier(state=ACTIVE)
        self.receive(w, '21', 1_000_000)
        await self.ticks()
        self.assertEqual([], self.posts)
        self.assertEqual([(w, received('1 000 000'))], self.fronts)

    async def test_not_android_always_the_app(self):  # T8
        w = await self.wallet()
        self.notifier(android=False)
        self.receive(w, '21', 1_000_000)
        await self.ticks()
        self.assertEqual([], self.posts)
        self.assertEqual([(w, received('1 000 000'))], self.fronts)

    async def test_every_application_state(self):  # T20 (the implementer's own mutation: Inactive taken as in front)
        """only Active is in front: Inactive (the notification shade pulled down, a system dialog over the app),
        Suspended and Hidden take the background route"""
        w = await self.wallet()
        n = self.notifier(state=ACTIVE)
        routes = []
        for i, state in enumerate((Qt.ApplicationState.ApplicationInactive, SUSPENDED,
                                   Qt.ApplicationState.ApplicationHidden, ACTIVE)):
            n.on_application_state(state)
            self.clock[0] += 20
            self.receive(w, '%02x' % (0x51 + i), 10_000 + i)
            await self.ticks()
            routes.append((len(self.posts), len(self.fronts)))
        self.assertEqual([(1, 0), (2, 0), (3, 0), (3, 1)], routes)

    async def test_two_wallets_two_batches(self):  # T9
        a, b = await self.wallet(), await self.wallet(SEED_2)
        self.notifier(state=ACTIVE)
        self.receive(a, '21', 10_000)
        self.receive(b, '22', 20_000)
        await self.ticks()
        self.assertEqual(sorted([(id(a), received('10 000')), (id(b), received('20 000'))]),
                         sorted((id(w), m) for w, m in self.fronts))


class TestTheWalletStage(_Case):

    async def test_nothing_while_syncing(self):  # T3
        w = await self.wallet()
        self.notifier(state=ACTIVE)
        await self.synced(w, False)
        self.receive(w, '21', 1_000_000)
        await self.ticks()
        self.assertEqual([], self.fronts)
        await self.synced(w, True)
        await self.ticks()
        self.assertEqual([(w, received('1 000 000'))], self.fronts)

    async def test_grouping_and_the_rate_limit(self):  # T4
        w = await self.wallet()
        self.notifier(state=ACTIVE)
        self.receive(w, '21', 10_000)
        self.receive(w, '22', 20_000)
        self.receive(w, '23', 30_000)
        await self.ticks()
        self.assertEqual([(w, '3 new transactions:\nTotal amount received ' + nb('60 000') + ' sat')], self.fronts)
        self.clock[0] += 5
        self.receive(w, '24', 40_000)
        self.receive(w, '25', 50_000)
        await self.ticks()
        self.assertEqual(1, len(self.fronts))  # 5 s after the last batch
        self.clock[0] += 14.9
        await self.ticks()
        self.assertEqual(1, len(self.fronts))  # 19.9 s
        self.clock[0] += 0.1
        await self.ticks()
        self.assertEqual([received('40 000'), received('50 000')], [m for _w, m in self.fronts[1:]])  # 20 s: two
        # the same transaction once more (removed and back: RBF, reorg) is announced again, as before (plan v1)
        tx = w.db.get_transaction(self.receive(w, '26', 70_000))
        self.clock[0] += 20
        await self.ticks()
        w.adb.remove_transaction(tx.txid())
        self.assertTrue(w.adb.add_transaction(tx))
        self.clock[0] += 20
        await self.ticks()
        self.assertEqual([received('70 000'), received('70 000')], [m for _w, m in self.fronts[3:]])

    async def test_a_stopped_wallet_leaves_no_entry(self):  # T10 (E7): taskgroup None after the real stop()
        w = await self.wallet()
        n = self.notifier(state=ACTIVE)
        self.receive(w, '21', 1_000_000)  # pending, its tick not run yet
        await w.stop()
        self.assertIsNone(w.taskgroup)
        self.assertIs(True, w.is_up_to_date())  # the stale shape the check names: still 'synced' after stop()
        await self.ticks()
        self.assertEqual([], self.fronts)
        self.assertEqual(0, len(n._wallets))

    async def test_a_joined_taskgroup_leaves_no_entry(self):  # T10 (E7): taskgroup joined
        w = await self.wallet()
        n = self.notifier(state=ACTIVE)
        self.receive(w, '21', 1_000_000)
        await w.taskgroup.join()  # as when the wallet's main loop ends (the task group died)
        self.assertIs(True, w.taskgroup.joined)
        await self.ticks()
        self.assertEqual([], self.fronts)
        self.assertEqual(0, len(n._wallets))

    async def test_a_failing_batch_does_not_stop_the_wallet(self):  # T17 (E2)
        w = await self.wallet()
        self.notifier(state=ACTIVE)
        real = w.get_user_notifications_for_new_txns
        calls = []

        def once_failing(txns):
            calls.append(len(txns))
            if len(calls) == 1:
                raise AssertionError('value is None')  # as get_wallet_delta's assert
            return real(txns)
        w.get_user_notifications_for_new_txns = once_failing
        self.receive(w, '21', 10_000)
        await self.ticks()
        self.assertEqual([], self.fronts)  # that batch is lost, as before
        self.clock[0] += 20
        self.receive(w, '22', 20_000)
        await self.ticks()
        self.assertEqual([(w, received('20 000'))], self.fronts)
        self.assertEqual([1, 1], calls)

    async def test_a_failing_scheduler_stays_inside(self):  # T16 (E1): through the real emitter, adb.add_transaction
        w = await self.wallet()
        n = self.notifier(state=ACTIVE)
        others = []

        def other(wallet, tx):
            others.append(tx.txid())
        util.register_callback(other, ['new_transaction'])
        addr = w.get_receiving_addresses()[0]
        from electrum.transaction import Transaction
        from electrum.bitcoin import address_to_script
        spk = address_to_script(addr)
        tx = Transaction('02000000' + '01' + '21' * 32 + '00000000' + '00' + 'fdffffff' + '01'
                         + (10_000).to_bytes(8, 'little').hex() + bytes([len(spk)]).hex() + spk.hex() + '00000000')
        n.TICK = None  # loop.call_later raises TypeError inside the handler
        with self.assertLogs(n.logger, 'ERROR') as logs:
            self.assertIs(True, w.adb.add_transaction(tx))
        self.assertEqual([tx.txid()], others)
        self.assertEqual(['could not queue the notification of a new transaction'],
                         [r.getMessage() for r in logs.records])
        await self.ticks()
        self.assertEqual([], self.fronts)


class TestTheBackgroundQueue(_Case):

    async def test_the_second_waits_for_the_rate_limit(self):  # T5
        w = await self.wallet()
        self.notifier()
        self.receive(w, '21', 10_000)
        self.receive(w, '22', 20_000)  # one batch, two messages
        await self.ticks()
        self.assertEqual([received('10 000')], self.posts)
        self.clock[0] += 19.9
        await self.ticks()
        self.assertEqual([received('10 000')], self.posts)
        self.clock[0] += 0.1
        await self.ticks()
        self.assertEqual([received('10 000'), received('20 000')], self.posts)
        self.assertEqual([], self.fronts)

    async def test_back_in_front_the_app_takes_it(self):  # T7
        w = await self.wallet()
        n = self.notifier()
        self.receive(w, '21', 10_000)
        self.receive(w, '22', 20_000)
        await self.ticks()
        self.assertEqual([received('10 000')], self.posts)
        n.on_application_state(ACTIVE)
        self.clock[0] += 20
        await self.ticks()
        self.assertEqual([received('10 000')], self.posts)
        self.assertEqual([(w, received('20 000'))], self.fronts)

    async def test_not_shown_or_failing_goes_to_the_app_once(self):  # T6 (the notifier's side)
        for what, result in (('not shown', False), ('failing', RuntimeError('jnius'))):
            with self.subTest(what=what):
                self.posts, self.fronts, self.post_result = [], [], result
                w = await self.wallet()
                n = self.notifier()
                try:
                    self.receive(w, '21', 10_000)
                    await self.ticks()
                    self.clock[0] += 20
                    await self.ticks()
                    self.assertEqual([received('10 000')], self.posts)
                    self.assertEqual([(w, received('10 000'))], self.fronts)
                finally:
                    util.unregister_callback(n.on_new_transaction)


class TestThePost(unittest.TestCase):
    """the real posts under stand-ins of the Android classes (as test_qml_platurum_name.TestNotification)"""

    def _run(self, method, message, *, enabled=True, channel_importance=None):
        android = _AndroidClasses()
        android.autoclass('android.app.NotificationManager').IMPORTANCE_NONE = 0
        activity = mock.MagicMock(name='PythonActivity.mActivity')
        activity.getPackageName.return_value = PACKAGE
        activity.getResources.return_value.getIdentifier.return_value = 2131165300
        nm = activity.getSystemService.return_value
        nm.areNotificationsEnabled.return_value = enabled
        if channel_importance is None:
            nm.getNotificationChannel.return_value = None
        else:
            nm.getNotificationChannel.return_value.getImportance.return_value = channel_importance
        requests = []
        fake = SimpleNamespace(logger=mock.Mock(), isAndroid=lambda: True, requestPermission=requests.append)
        fake._notify_android = lambda title, msg, *, large_icon, notification_id=0: QEAppController._notify_android(
            fake, title, msg, large_icon=large_icon, notification_id=notification_id)
        with mock.patch.object(qeapp, 'autoclass', android.autoclass, create=True), \
                mock.patch.object(qeapp, 'cast', lambda _cls, obj: obj, create=True), \
                mock.patch.object(qeapp, 'jString', lambda s: s, create=True), \
                mock.patch.object(qeapp, 'jpythonActivity', activity, create=True):
            result = method(fake, message)
        builder = android.classes['android.app.Notification$Builder'].return_value \
            if 'android.app.Notification$Builder' in android.classes else None
        texts = [c.args[0] for c in builder.setContentText.call_args_list] if builder else []
        return (result, [c.args[0] for c in nm.notify.call_args_list], texts, fake.logger.info.call_args_list,
                requests, [c.args[0] for c in nm.getNotificationChannel.call_args_list])

    def test_the_post_of_a_transaction(self):  # T6
        m = received('1 000 000')
        for what, kw, expected in (
                ('no channel yet', {}, (True, [100], [m], [], [], [PACKAGE])),  # BR-161: an entry of its own
                ('channel on', {'channel_importance': 3}, (True, [100], [m], [], [], [PACKAGE])),
                ('channel off (BR-151)', {'channel_importance': 0},
                 (False, [], [], [mock.call('new transactions: the notification channel of the app is off')], [],
                  [PACKAGE])),
                ('notifications off', {'enabled': False},
                 (False, [], [], [mock.call('new transactions: notifications of the app are off')], [], []))):
            with self.subTest(what=what):
                self.assertEqual(expected, self._run(QEAppController._post_tx_notification, m, **kw))

    def test_the_post_of_an_incoming_channel(self):  # C1 (BR-151)
        for what, kw, expected in (
                ('no channel yet', {}, (True, [1], ['text'], [], [], [PACKAGE])),
                ('channel on', {'channel_importance': 3}, (True, [1], ['text'], [], [], [PACKAGE])),
                ('channel off', {'channel_importance': 0},
                 (False, [], [], [mock.call('incoming channel: the notification channel of the app is off')], [],
                  [PACKAGE])),
                ('notifications off', {'enabled': False},
                 (False, [], [], [mock.call('incoming channel: notifications of the app are off')], [], []))):
            with self.subTest(what=what):
                self.assertEqual(expected, self._run(QEAppController._post_incoming_channel_notification, 'text', **kw))


class TestTheIncomingChannelRule(unittest.TestCase):

    def test_a_channel_off_does_not_mark_the_channel(self):  # C2: the notifier with the real post, channel off then on
        importance = [0]
        case = TestThePost()
        posted = []

        def post(text):
            result = case._run(QEAppController._post_incoming_channel_notification, text,
                               channel_importance=importance[0])
            posted.append(result[1])
            return result[0]
        notifier = IncomingChannelNotifier(post)
        notifier.on_application_state(SUSPENDED)
        wallet = SimpleNamespace(lnworker=SimpleNamespace(), basename=lambda: 'w')
        chan = SimpleNamespace(channel_id=b'\x01' * 32)
        with mock.patch('electrum.gui.qml.qechannellistmodel.is_unacknowledged_incoming', return_value=True):
            notifier.on_channel(wallet, chan)
            importance[0] = 3
            notifier.on_channel(wallet, chan)
            notifier.on_channel(wallet, chan)
        self.assertEqual([[], [1]], posted)  # off: nothing and not remembered; on: posted once, then remembered
        self.assertEqual({b'\x01' * 32}, notifier._notified)


class TestTheFactory(_Case):

    async def test_the_notifier_follows_the_application(self):  # T13
        w = await self.wallet()
        _GuiAppStandIn.state = ACTIVE
        _GuiAppStandIn.the = _GuiAppStandIn()
        self.addCleanup(setattr, _GuiAppStandIn, 'the', None)
        with mock.patch.object(qeapp, 'QGuiApplication', _GuiAppStandIn):
            n = start_tx_notifier(to_front=lambda wallet, message: self.fronts.append(message),
                                  post_background=lambda message: self.posts.append(message) or True,
                                  is_android=lambda: True)
        n._now, n.TICK = (lambda: self.clock[0]), 0.01
        self.assertIs(True, n.in_front)
        self.addCleanup(setattr, _GuiAppStandIn, 'state', ACTIVE)  # the class's state, for the next cell
        _GuiAppStandIn.state = SUSPENDED  # as Qt: the state stored before its signal (front-state, BR-160)
        _GuiAppStandIn.the.applicationStateChanged.emit(SUSPENDED)
        self.receive(w, '21', 10_000)
        await self.ticks()
        self.assertEqual(([received('10 000')], []), (self.posts, self.fronts))
        _GuiAppStandIn.state = ACTIVE
        _GuiAppStandIn.the.applicationStateChanged.emit(ACTIVE)
        self.clock[0] += 20
        self.receive(w, '22', 20_000)
        await self.ticks()
        self.assertEqual(([received('10 000')], [received('20 000')]), (self.posts, self.fronts))
        del n


_DRIVER = r'''
import json, os, sys, threading, time, types
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QCoreApplication, QEventLoop, QObject, Qt, pyqtSignal
from electrum import constants, util
constants.BitcoinTestnet.set_as_network()
from electrum.simple_config import SimpleConfig
from electrum.gui.qml import qeapp
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qewallet import QEWallet
sys.path.insert(0, os.path.join(sys.argv[1], 'tests'))
from electrum.wallet import restore_wallet_from_text
from tests.qml.qt_util import receive_incoming_tx

app = QCoreApplication(sys.argv[:1])
config = SimpleConfig({'electrum_path': sys.argv[2]})


class GuiApp(QObject):  # stands for QGuiApplication (a bare QCoreApplication has no application state): the REAL
    applicationStateChanged = pyqtSignal(Qt.ApplicationState)  # connections of __init__ are made to its signal
    the = None
    state = Qt.ApplicationState.ApplicationActive  # set before each emit, as Qt stores it before its signal (BR-160)

    @classmethod
    def instance(cls):
        return cls.the

    @classmethod
    def applicationState(cls):
        return cls.state


GuiApp.the = GuiApp()
qeapp.QGuiApplication = GuiApp
QEConfig(config)
loop, stop_loop, loop_thread = util.create_and_start_event_loop()


class Daemon(QObject):  # QEDaemon.instance: what the controller's __init__ and on_wallet_loaded use
    walletLoaded = pyqtSignal()
    currentWallet = None


qeapp.QEDaemon.instance = Daemon()
qeapp.notification = types.SimpleNamespace(notify=lambda *a, **k: None)  # the desktop post: nothing leaves
posts, calls = [], []
qeapp.QEAppController._post_tx_notification = lambda self, message: posts.append(message) or True
real_usernotify = qeapp.QEAppController.on_wallet_usernotify


def usernotify(self, wallet, message):  # the real slot, each call recorded (its thread too)
    calls.append([str(wallet), message, threading.current_thread() is threading.main_thread()])
    return real_usernotify(self, wallet, message)


qeapp.QEAppController.on_wallet_usernotify = usernotify
controller = qeapp.QEAppController(types.SimpleNamespace(), types.SimpleNamespace(plugins={}))  # the REAL __init__
emitted = []
controller.userNotify.connect(lambda wallet, message: emitted.append(message))
notifier = controller._tx_notifier
notifier.TICK = 0.01


def wallet(seed):
    w = restore_wallet_from_text(seed, path=None, config=config, gap_limit=4, gap_limit_for_change=1)['wallet']
    w.start_network(None)
    w.adb.is_up_to_date = lambda: True  # the synchronizer's answer stands in for a server
    util.trigger_callback('adb_set_up_to_date', w.adb)  # the wallet's own listener sets its state
    t0 = time.monotonic()
    while not w.is_up_to_date() and time.monotonic() - t0 < 5:
        time.sleep(0.02)
    assert w.is_up_to_date()
    return w


def wait(pred, seconds=5):  # Qt's events NOT run: as while Qt is stopped
    t0 = time.monotonic()
    while not pred() and time.monotonic() - t0 < seconds:
        time.sleep(0.02)
    time.sleep(0.3)


def run_qt(seconds=1.2):  # Qt's events run: the return
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        time.sleep(0.01)


out = {}
# T18: the current wallet with its real QEWallet and the real on_wallet_loaded; Android, in the background
a = wallet(sys.argv[3])
qewallet = QEWallet(a)
Daemon.currentWallet = qewallet
controller.on_wallet_loaded()
os.environ['ANDROID_DATA'] = '/data'
notifier.on_application_state(Qt.ApplicationState.ApplicationSuspended)
receive_incoming_tx(a, '21', [(a.get_receiving_addresses()[0], 1_000_000)])
wait(lambda: posts)
out['t18_before_the_return'] = {'posts': list(posts), 'calls': len(calls), 'emitted': len(emitted)}
run_qt()
out['t18_after_the_return'] = {'posts': list(posts), 'calls': len(calls), 'emitted': len(emitted)}
# T14, T19: another wallet, not Android, in front; two transactions -> two messages handed to the app
del os.environ['ANDROID_DATA']
notifier.on_application_state(Qt.ApplicationState.ApplicationActive)
b = wallet(sys.argv[4])
addrs = b.get_receiving_addresses()
receive_incoming_tx(b, '31', [(addrs[0], 10_000)])
receive_incoming_tx(b, '32', [(addrs[1], 20_000)])
wait(lambda: False, 1)
out['t14_before_qt_runs'] = len(calls)
run_qt()
out['t14_calls'] = calls[:]
out['t19_emitted_after_first_run'] = emitted[:]
GuiApp.state = Qt.ApplicationState.ApplicationSuspended
GuiApp.the.applicationStateChanged.emit(Qt.ApplicationState.ApplicationSuspended)  # the user leaves; Qt stops
controller.user_notification_last_time -= 21  # 21 s pass without Qt's events
time.sleep(0.6)
out['t19_emitted_while_qt_stopped'] = emitted[:]
run_qt()
out['t19_emitted_after_the_return'] = emitted[:]
# T19a (BR-162): the same on Android — the app's queue hands its waiting message to the notifier when the app leaves
GuiApp.state = Qt.ApplicationState.ApplicationActive
GuiApp.the.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)
os.environ['ANDROID_DATA'] = '/data'
qeapp.permissions = types.SimpleNamespace(Permission=types.SimpleNamespace(POST_NOTIFICATIONS='p'))
controller.hasPermission = lambda permission: True
controller._notify_android = lambda *args, **kwargs: None  # doNotify's system notification: nothing leaves
c = wallet(sys.argv[5])
addrs = c.get_receiving_addresses()
receive_incoming_tx(c, '41', [(addrs[0], 30_000)])
receive_incoming_tx(c, '42', [(addrs[1], 40_000)])
wait(lambda: False, 1)
controller.user_notification_last_time -= 21  # the app's last post (T19's return) 21 s ago
run_qt()
out['t19a_emitted_in_front'] = emitted[len(out['t19_emitted_after_the_return']):]
out['t19a_waiting_in_the_app'] = controller.user_notification_queue.qsize()
controller.user_notification_last_time -= 21  # 21 s pass (both clocks: check v2, E4)
notifier._background_last -= 21
GuiApp.state = Qt.ApplicationState.ApplicationSuspended
GuiApp.the.applicationStateChanged.emit(Qt.ApplicationState.ApplicationSuspended)  # main thread; no Qt event after it
out['t19a_waiting_after_the_leave'] = controller.user_notification_queue.qsize()
wait(lambda: len(posts) > 1)
out['t19a_posts_while_qt_stopped'] = list(posts)
run_qt()
GuiApp.state = Qt.ApplicationState.ApplicationActive
GuiApp.the.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)  # the return
run_qt()
out['t19a_emitted_after_the_return'] = emitted[len(out['t19_emitted_after_the_return']):]
out['t19a_posts_after_the_return'] = list(posts)
out['wallet_names'] = [str(a), str(b)]
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''


class TestOnTheRealController(unittest.TestCase):
    """E4, E6: the REAL QEAppController.__init__ (its _txNotify wiring, its notifier) in a subprocess with a Qt core
    application, a running event loop, real wallets, a real QEWallet and the real on_wallet_loaded; the background post
    a recorder (TestThePost measures the real one); on_wallet_usernotify the real slot behind a recorder."""

    def test_the_wiring(self):
        path = tempfile.mkdtemp(prefix='bg-notify-data-')
        self.addCleanup(shutil.rmtree, path)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        env.pop('ANDROID_DATA', None)
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, path, SEED, SEED_2, SEED_3],
                              capture_output=True, text=True, env=env, timeout=240)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        out = json.loads(lines[-1][5:])
        a, b = out['wallet_names']
        one = received('1 000 000')
        # T18: one post in the background; the return (Qt's events, the QEWallet's queued listener) adds nothing
        self.assertEqual({'posts': [one], 'calls': 0, 'emitted': 0}, out['t18_before_the_return'])
        self.assertEqual({'posts': [one], 'calls': 0, 'emitted': 0}, out['t18_after_the_return'])
        # T14: handed over, run only by Qt's events, by the real slot on Qt's main thread
        self.assertEqual(0, out['t14_before_qt_runs'])
        self.assertEqual([[b, received('10 000'), True], [b, received('20 000'), True]], out['t14_calls'])
        # T19: the app's queue shows the first; the second waits its 20 s, and with Qt stopped it waits for the return
        self.assertEqual([received('10 000')], out['t19_emitted_after_first_run'])
        self.assertEqual([received('10 000')], out['t19_emitted_while_qt_stopped'])
        self.assertEqual([received('10 000'), received('20 000')], out['t19_emitted_after_the_return'])
        # T19a (BR-162, tx-pair plan v2 R2; the ONLY cell of take_back called from a thread where no event loop runs —
        # the driver's loop has its own thread, the leave is the signal on the main thread, no Qt event after it):
        # on Android the app shows the first; the second, waiting, goes to the background when the app leaves, is
        # posted while Qt is stopped, and the return announces nothing more
        self.assertEqual([received('30 000')], out['t19a_emitted_in_front'])
        self.assertEqual(1, out['t19a_waiting_in_the_app'])
        self.assertEqual(0, out['t19a_waiting_after_the_leave'])
        self.assertEqual([one, received('40 000')], out['t19a_posts_while_qt_stopped'])
        self.assertEqual([received('30 000')], out['t19a_emitted_after_the_return'])
        self.assertEqual([one, received('40 000')], out['t19a_posts_after_the_return'])


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class TestOneOwnerLinter(unittest.TestCase):
    """linter (T11): reads the QML Python sources as text — one maker of transaction messages (TxNotifier), and no
    notification stage left in QEWallet or in on_wallet_loaded. Not behaviour coverage (TestOnTheRealController is)."""

    def test_one_owner(self):
        qml = os.path.join(ROOT, 'electrum', 'gui', 'qml')
        sites = []
        for name in sorted(os.listdir(qml)):
            if name.endswith('.py'):
                sites += [name for _ in re.finditer(r'get_user_notifications_for_new_txns\(', _read(qml, name))]
        self.assertEqual(['qeapp.py'], sites)
        qewallet = _read('electrum', 'gui', 'qml', 'qewallet.py')
        for word in ('userNotify', 'notification_timer', 'tx_notification_queue', 'add_tx_notification'):
            self.assertNotIn(word, qewallet)
        src = _read('electrum', 'gui', 'qml', 'qeapp.py')
        loaded = src[src.index('    def on_wallet_loaded('):src.index('\n    def ', src.index('    def on_wallet_loaded(') + 1)]
        self.assertNotIn('on_wallet_usernotify', loaded)


class TestKeptLinter(unittest.TestCase):
    """linter (T15): QEAppController.__init__ keeps the notifier as an attribute (the registry holds it weakly) and
    connects the hand-over queued"""

    def test_kept(self):
        src = _read('electrum', 'gui', 'qml', 'qeapp.py')
        init = src[src.index('class QEAppController('):]
        init = init[init.index('    def __init__('):init.index('\n    def ', init.index('    def __init__(') + 1)]
        self.assertEqual(1, init.count('start_tx_notifier('))
        self.assertIn('        self._tx_notifier = start_tx_notifier(\n', init)
        self.assertIn('        self._txNotify.connect(self.on_wallet_usernotify, Qt.ConnectionType.QueuedConnection)\n',
                      init)


class TestStartAndRelease(_Case):
    """Two holes of the reviews (A F1 = B B-F1, A F2 = B B-F2), closed by reviewer B's cells: the notifier reads the state of the
    application when it is made, and a wallet closed after its batch is not kept by the notifier."""

    async def test_the_notifier_starts_in_the_state_of_the_application(self):
        w = await self.wallet()
        _GuiAppStandIn.state = SUSPENDED
        _GuiAppStandIn.the = _GuiAppStandIn()
        self.addCleanup(setattr, _GuiAppStandIn, 'the', None)
        self.addCleanup(setattr, _GuiAppStandIn, 'state', ACTIVE)
        with mock.patch.object(qeapp, 'QGuiApplication', _GuiAppStandIn):
            n = start_tx_notifier(to_front=lambda wallet, message: self.fronts.append(message),
                                  post_background=lambda message: self.posts.append(message) or True,
                                  is_android=lambda: True)
        n._now, n.TICK = (lambda: self.clock[0]), 0.01
        self.kept.append(n)
        self.receive(w, '21', 10_000)  # no signal of the application yet: the app started in the background
        await self.ticks()
        self.assertEqual(([received('10 000')], []), (self.posts, self.fronts))

    async def test_a_closed_wallet_is_not_kept(self):
        w = await self.wallet()
        n = self.notifier()  # background, Android: the posts are strings, nothing keeps the wallet
        self.receive(w, '21', 10_000)
        await self.ticks()
        self.assertEqual([received('10 000')], self.posts)
        self.assertEqual(1, len(n._wallets))  # its entry stays after the batch (no tick left to drop it)
        await w.stop()
        del w
        for _ in range(3):
            gc.collect()
        self.assertEqual(0, len(n._wallets))
