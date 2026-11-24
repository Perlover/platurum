"""Platurum, track tx-pair (BR-161, BR-162, review B-F3 of bg-notify; plan v2 + edits of its two checks): two messages of
new transactions in the background are both seen in the shade, and a message waiting in the app's queue in front is
not held until the return when the user leaves.

Behaviour, through the real code: TxNotifier made by the product's factory start_tx_notifier, registered with the core's
real util.register_callback; real testnet wallets, real incoming transactions (adb.receive_tx_callback), so the real
'new_transaction' event and the real wallet.get_user_notifications_for_new_txns make the messages; the app's queue is
the real QEAppController functions (on_wallet_usernotify, on_notification_timer, _on_state_for_tx_notifications,
doNotify, _notify_android, _post_tx_notification) over a stand-in `self` (App). The Android side is a RECORDING
stand-in of NotificationManager that keeps the shade as Android does: one entry per id, a post with a taken id
replaces that entry, getActiveNotifications lists the entries with their post times, a swipe removes one.
The clock of the notifier and of the app's queue is a list the cell moves. Qt is modelled: the queued hand-over
(_txNotify) and the app's timer run only when the cell runs Qt (App.qt); while the app is away nothing of Qt runs.
On this loop the "GUI thread" is the asyncio thread: the cross-thread schedule of take_back is measured only by T19a
(test_qml_bg_notify, the subprocess driver).

- TestTwoMessagesInTheBackground (BR-161): two of one wallet, one of each of two wallets: two entries; three: one
  message, one entry; all entries of the range shown: the oldest post is replaced; a swiped entry is taken first; a
  new process sees the entries of the earlier one; a failing read of the shade posts nothing and hands the message to
  the app once.
- TestTheTwoPaths (B-F3): around a return and around a leave, the app's post and a background post keep their entries;
  a message of the log does not take a background entry.
- TestTheLeave (BR-162): a waiting message is posted in the background when due, not earlier, and not again at the
  return; two waiting: in the queue's order, spaced; not shown: once, at the return, the permission asked only there;
  refused hand-over: they stay in the app's queue in order; Inactive, not Android: nothing moves; Hidden moves; the
  moved ones go before the ones already waiting in the background; a moved one waits its slot from the later of the
  two clocks; the slot alone is enough (no order of slots).
- TestTheResidue: a hand-over still in Qt's queue at the leave waits for the return (plan v2: the residue, pinned).
"""
import asyncio
import gc
import logging
import queue
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import Qt

from electrum import SimpleConfig, util
from electrum.gui.qml import qeapp
from electrum.gui.qml.qeapp import QEAppController, start_tx_notifier

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from .qt_util import create_qcoreapplication, receive_incoming_tx

PACKAGE = 'app.platurum.test.electrum'
PERMISSION = 'android.permission.POST_NOTIFICATIONS'
NB = ' '
SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
SEED_2 = 'wild father tree among universe such mobile favorite target dynamic credit identify'
SEED_3 = 'frost repair depend effort salon ring foam oak cancel receive save usage'
SUSPENDED = Qt.ApplicationState.ApplicationSuspended
HIDDEN = Qt.ApplicationState.ApplicationHidden
INACTIVE = Qt.ApplicationState.ApplicationInactive
ACTIVE = Qt.ApplicationState.ApplicationActive


def received(grouped):
    """a hand-written amount with its spaces as the formatter's non-breaking spaces"""
    return 'New transaction: received ' + grouped.replace(' ', NB) + ' sat'


class Shade:
    """the recording NotificationManager and the Android classes _notify_android takes through autoclass"""

    def __init__(self, clock):
        self.clock = clock
        self.entries = {}  # id -> text: what the shade shows
        self.posted_at = {}  # id -> post time, ms
        self.notify_calls = []  # (id, text), in order
        self.channels = {}
        self.enabled = True
        self.read_error = None
        shade = self

        class NotificationManager:
            IMPORTANCE_NONE = 0
            IMPORTANCE_DEFAULT = 3

        class Manager:
            def createNotificationChannel(self, channel):
                shade.channels.setdefault(channel.id, channel)

            def getNotificationChannel(self, cid):
                return shade.channels.get(cid)

            def areNotificationsEnabled(self):
                return shade.enabled

            def getActiveNotifications(self):
                if shade.read_error is not None:
                    raise shade.read_error
                return [SimpleNamespace(getId=(lambda n=n: n), getPostTime=(lambda n=n: shade.posted_at[n]))
                        for n in shade.entries]

            def notify(self, nid, notification):
                shade.notify_calls.append((nid, notification['text']))
                shade.put(nid, notification['text'])

        class Channel:
            def __init__(self, cid, title, importance):
                self.id, self.importance = cid, importance

            def getImportance(self):
                return self.importance

        class Builder:
            def __init__(self, _ctx, _channel):
                self.text = None

            def setContentText(self, text):
                self.text = text

            def build(self):
                return {'text': self.text}

            def __getattr__(self, name):  # setSmallIcon, setContentTitle, setLargeIcon, ...: nothing to record
                return lambda *a, **k: None

        self.classes = {
            'android.content.Context': SimpleNamespace(NOTIFICATION_SERVICE='notification'),
            'android.app.NotificationManager': NotificationManager,
            'android.app.NotificationChannel': Channel,
            'android.app.Notification$Builder': Builder,
            'android.app.PendingIntent': SimpleNamespace(FLAG_IMMUTABLE=67108864, getActivity=lambda *a: None),
            'android.graphics.BitmapFactory': SimpleNamespace(decodeFile=lambda path: None),
        }
        activity = mock.MagicMock(name='PythonActivity.mActivity')
        activity.getPackageName.return_value = PACKAGE
        activity.getSystemService.return_value = Manager()
        activity.getResources.return_value.getIdentifier.return_value = 2131165300
        self.activity = activity

    def put(self, nid, text):
        self.entries[nid] = text
        self.posted_at[nid] = int(self.clock[0] * 1000)

    def swipe(self, nid):
        del self.entries[nid]
        del self.posted_at[nid]

    def patches(self):
        return [mock.patch.object(qeapp, 'autoclass', lambda name: self.classes[name], create=True),
                mock.patch.object(qeapp, 'cast', lambda _cls, obj: obj, create=True),
                mock.patch.object(qeapp, 'jString', lambda s: s, create=True),
                mock.patch.object(qeapp, 'jpythonActivity', self.activity, create=True),
                mock.patch.object(qeapp, 'permissions', SimpleNamespace(
                    Permission=SimpleNamespace(POST_NOTIFICATIONS=PERMISSION)), create=True)]


class Timer:
    def __init__(self):
        self.active = False

    def isActive(self):
        return self.active

    def start(self):
        self.active = True

    def stop(self):
        self.active = False


class App:
    """the app's queue and its leave: the real QEAppController functions over this `self`"""
    on_wallet_usernotify = QEAppController.on_wallet_usernotify
    on_notification_timer = QEAppController.on_notification_timer
    _on_state_for_tx_notifications = QEAppController._on_state_for_tx_notifications
    doNotify = QEAppController.doNotify
    _notify_android = QEAppController._notify_android
    _post_tx_notification = QEAppController._post_tx_notification

    def __init__(self, *, android=True):
        self.logger = logging.getLogger('tests.tx_pair.app')
        self.user_notification_queue = queue.Queue()
        self.user_notification_last_time = 0
        self.notification_timer = Timer()
        self._permissions = {}
        self.granted = True
        self.android = android
        self.requests = []
        self.snackbars = []
        self.in_flight = []  # the queued hand-overs (_txNotify) Qt has not run yet
        self._tx_notifier = None
        app = self
        self.userNotify = SimpleNamespace(emit=lambda w, m: (app.snackbars.append(m), app.doNotify(w, m)))

    def isAndroid(self):
        return self.android

    def hasPermission(self, _p):
        return self.granted

    def requestPermission(self, p):
        self.requests.append(p)

    def qt(self):
        """Qt runs once: the queued hand-overs, then one tick of the app's timer"""
        pending, self.in_flight = self.in_flight, []
        for wallet, message in pending:
            self.on_wallet_usernotify(wallet, message)
        if self.notification_timer.isActive():
            self.on_notification_timer()

    def waiting(self):
        return [m for _w, m in list(self.user_notification_queue.queue)]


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
        self.shade = Shade(self.clock)
        for p in self.shade.patches() + [mock.patch.object(qeapp, 'time', SimpleNamespace(time=lambda: self.clock[0]))]:
            p.start()
            self.addCleanup(p.stop)
        self.kept = []
        self.app, self.n = self.process()

    def process(self, *, android=True):
        """one app process: its queue and its notifier (kept: the registry holds the notifier weakly)"""
        app = App(android=android)
        n = start_tx_notifier(to_front=lambda w, m: app.in_flight.append((w, m)),
                              post_background=app._post_tx_notification, is_android=lambda: android)
        n._now = lambda: self.clock[0]
        n.TICK = 0.01
        app._tx_notifier = n
        self.kept.append(n)
        gc.collect()
        return app, n

    async def wallet(self, seed=SEED):
        w = restore_wallet_from_text__for_unittest(seed, path=None, config=self.config, gap_limit=6)['wallet']
        w.start_network(None)
        w.adb.is_up_to_date = lambda: True
        util.trigger_callback('adb_set_up_to_date', w.adb)
        for _ in range(50):
            await asyncio.sleep(0.01)
            if w.is_up_to_date():
                break
        self.assertIs(True, w.is_up_to_date())
        return w

    def receive(self, w, byte, amount, i=0):
        return receive_incoming_tx(w, byte, [(w.get_receiving_addresses()[i], amount)])

    async def run_loop(self, *, qt, n=8):
        """the asyncio loop runs (the notifier's ticks); Qt too when the app is in front"""
        for _ in range(n):
            await asyncio.sleep(0.02)
            if qt:
                self.app.qt()

    def leave(self, state=SUSPENDED):
        """as the real wiring: the notifier's slot, then the controller's (connected after it)"""
        self.n.on_application_state(state)
        self.app._on_state_for_tx_notifications(state)

    def back(self):
        self.n.on_application_state(ACTIVE)
        self.app._on_state_for_tx_notifications(ACTIVE)


class TestTwoMessagesInTheBackground(_Case):

    async def test_two_of_one_wallet_two_entries(self):  # P1
        w = await self.wallet()
        self.leave()
        self.receive(w, '21', 10_000, 0)
        self.receive(w, '22', 20_000, 1)  # one batch: two messages
        await self.run_loop(qt=False)
        self.clock[0] += 20
        await self.run_loop(qt=False)
        self.assertEqual([(100, received('10 000')), (101, received('20 000'))], self.shade.notify_calls)
        self.assertEqual({100: received('10 000'), 101: received('20 000')}, self.shade.entries)
        self.back()  # the return: no snackbar of either ("never twice")
        await self.run_loop(qt=True)
        self.assertEqual([], self.app.snackbars)
        self.assertEqual({100: received('10 000'), 101: received('20 000')}, self.shade.entries)  # not cancelled

    async def test_one_of_each_of_two_wallets_two_entries(self):  # P2
        a, b = await self.wallet(), await self.wallet(SEED_2)
        self.leave()
        self.receive(a, '21', 10_000)
        self.receive(b, '22', 20_000)
        await self.run_loop(qt=False)
        self.clock[0] += 20
        await self.run_loop(qt=False)
        self.assertEqual([100, 101], [nid for nid, _t in self.shade.notify_calls])
        self.assertEqual(sorted([received('10 000'), received('20 000')]), sorted(self.shade.entries.values()))

    async def test_three_are_one_message_one_entry(self):  # P3: the wallet's grouping, as before
        w = await self.wallet()
        self.leave()
        self.receive(w, '21', 10_000, 0)
        self.receive(w, '22', 20_000, 1)
        self.receive(w, '23', 30_000, 2)
        await self.run_loop(qt=False)
        self.clock[0] += 20
        await self.run_loop(qt=False)
        self.assertEqual({100: '3 new transactions:\nTotal amount received ' + '60 000'.replace(' ', NB) + ' sat'},
                         self.shade.entries)

    async def test_all_shown_the_oldest_post_is_replaced(self):  # P4
        for i, nid in enumerate((103, 100, 108, 104, 101, 109, 102, 105, 107, 106)):
            self.clock[0] = 500.0 + i  # 103 is the oldest post, 106 the newest
            self.shade.put(nid, 'old %d' % nid)
        self.clock[0] = 1000.0
        w = await self.wallet()
        self.leave()
        self.receive(w, '21', 10_000)
        await self.run_loop(qt=False)
        self.assertEqual([(103, received('10 000'))], self.shade.notify_calls)
        self.assertEqual(10, len(self.shade.entries))

    async def test_a_swiped_entry_is_taken_first(self):  # P4a
        self.shade.put(100, 'old 100')
        self.shade.put(101, 'old 101')
        self.shade.put(102, 'old 102')
        self.shade.swipe(101)
        w = await self.wallet()
        self.leave()
        self.receive(w, '21', 10_000)
        await self.run_loop(qt=False)
        self.assertEqual([(101, received('10 000'))], self.shade.notify_calls)

    async def test_a_new_process_sees_the_entries_of_the_earlier_one(self):  # P4b
        w = await self.wallet()
        self.leave()
        self.receive(w, '21', 10_000)
        await self.run_loop(qt=False)
        self.assertEqual({100: received('10 000')}, self.shade.entries)
        util.unregister_callback(self.n.on_new_transaction)  # the first process is gone; its entry is not swiped
        self.app, self.n = self.process()  # a new process over the same shade
        self.clock[0] += 60
        self.leave()
        self.receive(w, '22', 20_000, 1)
        await self.run_loop(qt=False)
        self.assertEqual([(100, received('10 000')), (101, received('20 000'))], self.shade.notify_calls)
        self.assertEqual({100: received('10 000'), 101: received('20 000')}, self.shade.entries)

    async def test_a_failing_read_posts_nothing_and_hands_it_over_once(self):  # P4c
        self.shade.read_error = RuntimeError('jnius')
        w = await self.wallet()
        self.leave()
        with self.assertLogs(self.n.logger, 'ERROR') as logs:
            self.receive(w, '21', 10_000)
            await self.run_loop(qt=False)
        self.assertEqual(['could not post the notification of new transactions'],
                         [r.getMessage() for r in logs.records])
        self.assertEqual([], self.shade.notify_calls)
        self.assertEqual([received('10 000')], [m for _w, m in self.app.in_flight])
        self.back()
        await self.run_loop(qt=True)
        self.assertEqual([received('10 000')], self.app.snackbars)


class TestTheTwoPaths(_Case):

    async def test_around_a_return(self):  # P5 (acceptance 0, c1, cured)
        a, b = await self.wallet(), await self.wallet(SEED_2)
        self.leave()
        self.receive(a, '21', 10_000)
        await self.run_loop(qt=False)
        self.clock[0] += 3
        self.back()  # from the launcher, not from the shade
        self.clock[0] += 1
        self.receive(b, '22', 20_000)  # another wallet's payment, for the app's queue
        await self.run_loop(qt=True)
        self.assertEqual([(100, received('10 000')), (0, received('20 000'))], self.shade.notify_calls)
        self.assertEqual({100: received('10 000'), 0: received('20 000')}, self.shade.entries)

    async def test_around_a_leave_and_a_message_of_the_log(self):  # P6 (acceptance 0, c2, cured)
        a, b = await self.wallet(), await self.wallet(SEED_2)
        self.back()
        self.receive(a, '21', 10_000)
        await self.run_loop(qt=True)
        self.assertEqual([received('10 000')], self.app.snackbars)
        self.clock[0] += 2
        self.leave()
        self.clock[0] += 1
        self.receive(b, '22', 20_000)
        await self.run_loop(qt=False)
        self.assertEqual({0: received('10 000'), 100: received('20 000')}, self.shade.entries)
        self.app.doNotify('', 'The log is empty')  # a message of the log takes id 0, not the background entry
        self.assertEqual({0: 'The log is empty', 100: received('20 000')}, self.shade.entries)


class TestTheLeave(_Case):

    async def _front_two(self, w):
        """in front: one batch of two messages; the app shows the first at once, the second waits its slot"""
        self.back()
        self.receive(w, '21', 10_000, 0)
        self.receive(w, '22', 20_000, 1)
        await self.run_loop(qt=True)
        self.assertEqual([received('10 000')], self.app.snackbars)
        self.assertEqual([received('20 000')], self.app.waiting())

    async def test_one_waiting_is_posted_when_due(self):  # P7
        w = await self.wallet()
        await self._front_two(w)
        self.clock[0] += 5
        with self.assertLogs(self.app.logger, 'INFO') as logs:
            self.leave()
        self.assertEqual(['1 waiting notification(s) of new transactions handed to the background'],
                         [r.getMessage() for r in logs.records])
        self.assertEqual([], self.app.waiting())
        self.clock[0] += 14.9  # 19.9 s after the app's post
        await self.run_loop(qt=False)
        self.assertEqual([(0, received('10 000'))], self.shade.notify_calls)
        self.clock[0] += 0.1  # 20 s
        await self.run_loop(qt=False)
        self.assertEqual([(0, received('10 000')), (100, received('20 000'))], self.shade.notify_calls)
        self.back()
        await self.run_loop(qt=True)
        self.assertEqual([received('10 000')], self.app.snackbars)
        self.assertEqual([(0, received('10 000')), (100, received('20 000'))], self.shade.notify_calls)

    async def test_two_waiting_in_the_order_of_the_queue(self):  # P7b
        a, b = await self.wallet(), await self.wallet(SEED_2)
        self.back()
        self.receive(a, '21', 10_000, 0)
        self.receive(a, '22', 20_000, 1)
        self.receive(b, '23', 30_000)
        await self.run_loop(qt=True)
        self.assertEqual([received('10 000')], self.app.snackbars)
        self.assertEqual([received('20 000'), received('30 000')], self.app.waiting())
        self.clock[0] += 5
        self.leave()
        self.clock[0] += 15
        await self.run_loop(qt=False)
        self.clock[0] += 20
        await self.run_loop(qt=False)
        self.assertEqual([(0, received('10 000')), (100, received('20 000')), (101, received('30 000'))],
                         self.shade.notify_calls)
        self.back()
        await self.run_loop(qt=True)
        self.assertEqual([received('10 000')], self.app.snackbars)

    async def test_not_shown_once_at_the_return_and_asked_only_there(self):  # P8
        w = await self.wallet()
        await self._front_two(w)
        self.shade.enabled = False  # Android 13+: the permission revoked, the app's notifications off
        self.app.granted = False
        self.clock[0] += 5
        self.leave()
        self.clock[0] += 30
        await self.run_loop(qt=False)
        self.assertEqual([(0, received('10 000'))], self.shade.notify_calls)
        self.assertEqual([], self.app.requests)
        self.assertEqual([received('20 000')], [m for _w, m in self.app.in_flight])  # for the app, Qt stopped
        self.back()
        await self.run_loop(qt=True)
        self.assertEqual([PERMISSION], self.app.requests)  # asked in front
        self.app._permissions[PERMISSION] = False  # the answer
        self.clock[0] += 20
        await self.run_loop(qt=True)
        self.assertEqual([received('10 000'), received('20 000')], self.app.snackbars)
        self.clock[0] += 40
        await self.run_loop(qt=True)
        self.assertEqual([received('10 000'), received('20 000')], self.app.snackbars)

    async def test_a_refused_hand_over_keeps_them_in_order(self):  # P9
        a, b = await self.wallet(), await self.wallet(SEED_2)
        self.back()
        self.receive(a, '21', 10_000, 0)
        self.receive(a, '22', 20_000, 1)
        self.receive(b, '23', 30_000)
        await self.run_loop(qt=True)
        self.assertEqual([received('20 000'), received('30 000')], self.app.waiting())

        def no_loop():
            raise Exception('event loop not set')
        with mock.patch.object(qeapp, 'get_asyncio_loop', no_loop), \
                self.assertLogs(self.app.logger, 'ERROR') as logs:
            self.leave()
        self.assertEqual(['could not hand the waiting notifications of new transactions to the background'],
                         [r.getMessage() for r in logs.records])
        self.assertEqual([received('20 000'), received('30 000')], self.app.waiting())
        self.assertEqual([], self.n._background)
        self.clock[0] += 60
        await self.run_loop(qt=False)
        self.assertEqual([(0, received('10 000'))], self.shade.notify_calls)

    async def test_inactive_moves_nothing(self):  # P10: the shade or a dialog over the app; Qt runs (a MODEL: whether
        # Qt's Android plugin keeps GUI timers running in Inactive is not measured — review of tx-pair, F4)
        w = await self.wallet()
        await self._front_two(w)
        self.leave(INACTIVE)
        self.assertEqual([received('20 000')], self.app.waiting())
        self.clock[0] += 20
        await self.run_loop(qt=True)  # Qt runs: the app's queue shows it, as before
        self.assertEqual([received('10 000'), received('20 000')], self.app.snackbars)
        self.assertEqual([(0, received('10 000')), (0, received('20 000'))], self.shade.notify_calls)

    async def test_not_android_moves_nothing(self):  # P11
        util.unregister_callback(self.n.on_new_transaction)
        self.app, self.n = self.process(android=False)
        desktop = mock.patch.object(qeapp, 'notification', SimpleNamespace(notify=lambda *a, **k: None), create=True)
        desktop.start()
        self.addCleanup(desktop.stop)
        w = await self.wallet()
        await self._front_two(w)
        self.leave()
        self.assertEqual([received('20 000')], self.app.waiting())
        self.assertEqual([], self.n._background)

    async def test_hidden_moves_them(self):  # P12
        w = await self.wallet()
        await self._front_two(w)
        self.clock[0] += 20
        self.leave(HIDDEN)
        self.assertEqual([], self.app.waiting())
        await self.run_loop(qt=False)
        self.assertEqual([(0, received('10 000')), (100, received('20 000'))], self.shade.notify_calls)

    async def test_the_moved_go_first(self):  # P13 (check v1, E6: the app's queue first, not always the oldest)
        a, b, c = await self.wallet(), await self.wallet(SEED_2), await self.wallet(SEED_3)
        self.back()
        self.receive(b, '31', 1_000)  # in front: the app's post
        await self.run_loop(qt=True)
        self.assertEqual([(0, received('1 000'))], self.shade.notify_calls)
        self.clock[0] += 1
        self.leave()
        self.clock[0] += 20
        self.receive(a, '21', 10_000, 0)
        self.receive(a, '22', 20_000, 1)  # in the background: the first posted, the second waits
        await self.run_loop(qt=False)
        self.assertEqual([received('20 000')], [m for _w, m in self.n._background])
        self.clock[0] += 3
        self.back()
        self.receive(b, '32', 2_000)  # in front: the app's post at once
        await self.run_loop(qt=True)
        self.clock[0] += 1
        self.receive(c, '41', 30_000)  # in front: waits in the app's queue (its last post 1 s ago)
        await self.run_loop(qt=True)
        self.assertEqual([received('30 000')], self.app.waiting())
        self.clock[0] += 1
        self.leave()
        self.assertEqual([received('30 000'), received('20 000')], [m for _w, m in self.n._background])
        self.clock[0] += 20
        await self.run_loop(qt=False)
        self.clock[0] += 20
        await self.run_loop(qt=False)
        self.assertEqual([(0, received('1 000')), (100, received('10 000')), (0, received('2 000')),
                          (101, received('30 000')), (102, received('20 000'))], self.shade.notify_calls)

    async def test_the_later_of_the_two_clocks(self):  # P13b (the implementer's own mutation: the app's clock taken as is)
        """the background posted after the app's last post: a moved message waits its slot from the background post"""
        a, b, c = await self.wallet(), await self.wallet(SEED_2), await self.wallet(SEED_3)
        self.back()
        self.receive(a, '21', 10_000)
        await self.run_loop(qt=True)  # the app's post
        self.clock[0] += 1
        self.leave()
        self.clock[0] += 4
        self.receive(b, '22', 20_000)
        await self.run_loop(qt=False)  # the background post, 5 s after the app's
        self.clock[0] += 1
        self.back()
        self.clock[0] += 1
        self.receive(c, '23', 30_000)
        await self.run_loop(qt=True)
        self.assertEqual([received('30 000')], self.app.waiting())  # the app's 20 s have not passed
        self.clock[0] += 1
        self.leave()
        self.clock[0] += 12  # 20 s after the app's post, 15 s after the background one
        await self.run_loop(qt=False)
        self.assertEqual([(0, received('10 000')), (100, received('20 000'))], self.shade.notify_calls)
        self.clock[0] += 5  # 20 s after the background post
        await self.run_loop(qt=False)
        self.assertEqual([(0, received('10 000')), (100, received('20 000')), (101, received('30 000'))],
                         self.shade.notify_calls)

    async def test_the_slot_alone(self):  # P14: no dependence on the order of the two slots
        w = await self.wallet()
        await self._front_two(w)
        self.clock[0] += 20
        self.app._on_state_for_tx_notifications(SUSPENDED)  # the notifier's own slot not run
        await self.run_loop(qt=False)
        self.assertEqual([(0, received('10 000')), (100, received('20 000'))], self.shade.notify_calls)
        self.assertEqual([], self.app.in_flight)


class TestTheResidue(_Case):

    async def test_a_hand_over_in_flight_at_the_leave_waits_for_the_return(self):  # R1 (plan v2, the residue)
        a, b = await self.wallet(), await self.wallet(SEED_2)
        self.back()
        self.receive(a, '21', 10_000)
        await self.run_loop(qt=True)
        self.clock[0] += 5
        self.receive(b, '22', 20_000)
        await self.run_loop(qt=False)  # routed to the app; Qt has not run it yet
        self.assertEqual([received('20 000')], [m for _w, m in self.app.in_flight])
        self.leave()
        self.app.qt()  # Qt's tail: delivered after the slot, into the app's queue; its 20 s have not passed
        self.assertEqual([received('20 000')], self.app.waiting())
        self.clock[0] += 30
        await self.run_loop(qt=False)
        self.assertEqual([(0, received('10 000'))], self.shade.notify_calls)
        self.back()
        await self.run_loop(qt=True)
        self.assertEqual([received('10 000'), received('20 000')], self.app.snackbars)
