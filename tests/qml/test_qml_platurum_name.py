"""Platurum: where the mobile app names ITSELF to the user, through the QML GUI or through Android, it says Platurum.

Behaviour (the real code, fakes only for what the device provides):
- TestShownMessages calls the real slots that hand shared messages (electrum/gui/messages.py) to the Material 3
  QML: QEConfig.getTranslatedMessage (the server help of M3ServerConfig.qml, in the first-run wizard and in
  Network) and QEChannelListModel.lightningWarningMessage. Their texts are compared with literals: the Platurum
  wording of track app-face, fix round 1, item 1 (the meaning of upstream's text kept); BR-369 (track drive-account,
  plan v2 D6 + check E4): the warning at the first channel says what the app does now, and the dead
  channelBackupHelpText is gone.
- TestNotification calls the real QEAppController.doNotify; on Android with the real _notify_android and recording
  stand-ins for the Android classes (jnius autoclass, cast, String, the activity): the notification title, its
  channel name, the small icon resource and the large icon file are what Android gets. On the desktop, plyer's
  notify is a recorder.
- TestIncomingChannelNotifier, TestIncomingChannelNotificationSlots (BR-78): the background notification of a channel
  another node opened (see their docblocks).
- TestLogShare calls the real QEAppController._on_log_file_ready (the end of the log share) with the share helpers
  as recorders: the share title and the saved file name.

Linters (they read product sources as text):
- TestMessageKeysLinter: the message keys that the Material 3 QML and the QML GUI's Python hand to the user, and
  that none of them says "Electrum" except the Terms of Use (its text is the owner's call).
- TestBiometricPromptLinter: the title of the biometric prompt in BiometricActivity.java.
- TestNotifierKeptLinter (BR-78): QEAppController keeps the incoming channel notifier as an attribute.
"""
import gc
import os
import asyncio
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import QObject, Qt, pyqtSignal

from electrum import util
from electrum.gui import messages
from electrum.gui.qml import qeapp, platurum_messages
from electrum.gui.qml.qeapp import QEAppController, IncomingChannelNotifier, start_incoming_channel_notifier
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qechannellistmodel import QEChannelListModel
from electrum.gui.qml.qechanneldetails import QEChannelDetails

from ..lnhelpers import create_test_channels
from .test_qml_qechannellistmodel import _Case as _ChannelCase

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PACKAGE = 'app.platurum.test.electrum'

SERVER_HELP = {
    'MSG_CONNECTMODE_SERVER_HELP':
        "Platurum connects to a unique server in order to receive your transaction history. "
        "This server will learn your wallet addresses.",
    'MSG_CONNECTMODE_NODES_HELP':
        "In addition to your history server, Platurum will try to maintain connections with ~10 extra servers, in "
        "order to download block headers and find out the longest blockchain. These servers are only used for block "
        "header notifications and fee estimates; they do not learn your wallet addresses. Getting block headers from "
        "multiple sources is useful to detect lagging servers and forks. Fork detection is security-critical for "
        "determining number of confirmations.",
    'MSG_CONNECTMODE_AUTOCONNECT': 'Auto-connect',
    'MSG_CONNECTMODE_AUTOCONNECT_HELP':
        "Platurum will always use a history server that is on the longest blockchain. "
        "If your current server is unresponsive or lagging, Platurum will switch to another server.",
    'MSG_CONNECTMODE_MANUAL': 'Manual server selection',
    'MSG_CONNECTMODE_MANUAL_HELP':
        "Platurum will stay with the server you selected. It will warn you if your server is lagging.",
    'MSG_CONNECTMODE_ONESERVER': 'Connect only to a single server',
    'MSG_CONNECTMODE_ONESERVER_HELP':
        "Platurum will stay with the server you selected, and it will not connect to additional nodes. "
        "This will disable fork detection. This mode is only intended for connecting to your own fully trusted "
        "server. Using this option on a public server is a security risk and is discouraged.",
}

# BR-369 (track drive-account): typed from the literal of check E4 of plan v2 (drive-account/.track/report.plan-check.v2.md)
# with its last sentence replaced by E4′ (coord57, 03.12: a backup sent by hand holds no state, BR-267 D9) and its second
# clause by the coordinator's wording of review round 1 A-F1 (a truly recoverable opening is sent at once, lnworker)
LIGHTNING_WARNING = (
    "Your channels are backed up in the places you tick in Settings → Channel backup: the backup of your channels and of "
    "their latest state, updated by the wallet itself. A new channel's backup is written there when you open it: the "
    "opening waits until it is written, or until you confirm you saved it yourself, unless your seed words alone can find "
    "that channel. With “Share manually” only, the wallet asks you to send the backup right after the opening. If you lose "
    "this phone, your seed words and the backup in a place you ticked get your Lightning funds back: you can close a "
    "channel yourself, even if its node does not answer, as long as that backup is up to date. A backup you send yourself "
    "only lets you ask the node to close the channel.")


class TestShownMessages(unittest.TestCase):

    def test_server_help_as_the_qml_gets_it(self):
        for key, text in SERVER_HELP.items():
            with self.subTest(key=key):
                self.assertEqual(QEConfig.getTranslatedMessage(None, key), text)

    def test_other_messages_pass_through_unchanged(self):
        self.assertEqual(QEConfig.getTranslatedMessage(None, 'MSG_RELAYFEE'),
                         'This transaction requires a higher fee, or it will not be propagated by your current server. '
                         'Try to raise your transaction fee, or use a server with a lower relay fee.')

    def test_channel_texts_as_the_qml_gets_them(self):
        self.assertEqual(QEChannelListModel.lightningWarningMessage(None), LIGHTNING_WARNING)
        # BR-369 (plan v2 D6): the help text of a QR code no screen shows is gone with its slot and its Platurum wording
        self.assertEqual((False, None), (hasattr(QEChannelDetails, 'channelBackupHelpText'),
                                         platurum_messages._platurum_texts().get('MSG_LN_EXPLAIN_SCB_BACKUPS')))


class _AndroidClasses:
    """Stand-ins for the Android classes that _notify_android gets through jnius' autoclass: each class is a Mock
    that records how it was constructed and called."""

    def __init__(self):
        self.classes = {}

    def autoclass(self, name):
        if name not in self.classes:
            cls = mock.MagicMock(name=name)
            cls.NOTIFICATION_SERVICE = 'notification'
            cls.IMPORTANCE_DEFAULT = 3
            cls.FLAG_IMMUTABLE = 67108864
            self.classes[name] = cls
        return self.classes[name]


class TestNotification(unittest.TestCase):

    def test_android_gets_the_platurum_name_and_icons(self):
        self._android_notification(PACKAGE)

    def test_android_under_the_release_package_id(self):
        """BR-20: a release build is app.platurum.wallet; its channel and its icon lookup follow the package id"""
        self._android_notification('app.platurum.wallet')

    def _android_notification(self, package):
        android = _AndroidClasses()
        activity = mock.MagicMock(name='PythonActivity.mActivity')
        activity.getPackageName.return_value = package
        activity.getResources.return_value.getIdentifier.return_value = 2131165300
        fake = SimpleNamespace(logger=mock.Mock(), isAndroid=lambda: True)
        fake._notify_android = lambda title, message, *, large_icon: QEAppController._notify_android(
            fake, title, message, large_icon=large_icon)
        with mock.patch.object(qeapp, 'autoclass', android.autoclass, create=True), \
                mock.patch.object(qeapp, 'cast', lambda _cls, obj: obj, create=True), \
                mock.patch.object(qeapp, 'jString', lambda s: s, create=True), \
                mock.patch.object(qeapp, 'jpythonActivity', activity, create=True):
            QEAppController.doNotify(fake, 'wallet_1', 'Payment received')
        fake.logger.error.assert_not_called()
        channel = android.classes['android.app.NotificationChannel']
        self.assertEqual(channel.call_args_list, [mock.call(package, 'Platurum', 3)])
        builder = android.classes['android.app.Notification$Builder'].return_value
        self.assertEqual(builder.setContentTitle.call_args_list, [mock.call('Platurum')])
        self.assertEqual(builder.setContentText.call_args_list, [mock.call('Payment received')])
        self.assertEqual(activity.getResources.return_value.getIdentifier.call_args_list,
                         [mock.call('platurum_notification_icon', 'drawable', package)])
        self.assertEqual(builder.setSmallIcon.call_args_list, [mock.call(2131165300)])
        decode = android.classes['android.graphics.BitmapFactory'].decodeFile
        self.assertEqual(len(decode.call_args_list), 1)
        self.assertEqual(os.path.basename(decode.call_args_list[0].args[0]), 'platurum_notification_large.png')
        nm = activity.getSystemService.return_value
        self.assertEqual(len(nm.notify.call_args_list), 1)
        self.assertEqual(0, nm.notify.call_args_list[0].args[0])  # BR-78: a transaction keeps id 0 (the channel's: 1)

    def test_desktop_notification_title_and_app_name(self):
        calls = []
        plyer = SimpleNamespace(notify=lambda *args, **kwargs: calls.append((args, kwargs)))
        fake = SimpleNamespace(logger=mock.Mock(), isAndroid=lambda: False)
        with mock.patch.object(qeapp, 'notification', plyer):
            QEAppController.doNotify(fake, 'wallet_1', 'Payment received')
        fake.logger.error.assert_not_called()
        self.assertEqual(len(calls), 1)
        args, kwargs = calls[0]
        self.assertEqual(args, ('Platurum', 'Payment received'))
        self.assertEqual(kwargs['app_name'], 'Platurum')
        self.assertEqual(os.path.basename(kwargs['app_icon']), 'platurum_notification_large.png')


class _Signal:
    def __init__(self):
        self.emitted = []

    def emit(self, *args):
        self.emitted.append(args)


PERMISSION = 'android.permission.POST_NOTIFICATIONS'


class _GuiAppStandIn(QObject):
    """stands for QGuiApplication in qeapp (the tests run a bare QCoreApplication, which has no application state): the
    class (instance(), applicationState()) and its one instance with the signal applicationStateChanged (review B, N1)"""
    applicationStateChanged = pyqtSignal(Qt.ApplicationState)
    state = Qt.ApplicationState.ApplicationActive
    the = None

    @classmethod
    def instance(cls):
        return cls.the

    @classmethod
    def applicationState(cls):
        return cls.state


class TestIncomingChannelNotifier(_ChannelCase):
    """BR-78 plan v2 R7' (cells Ув1-Ув3, Ув5); BR-259 plan v2 Р-О: the notifier made by the same factory as
    QEAppController.__init__ (start_incoming_channel_notifier), registered through the core's real util.register_callback
    for the event 'channel_backup_incoming' that the wallet's channel backup sends once the first round holding a NEW
    incoming channel ended (qechannelbackup.py; which channel is new and when — tests/qml/test_qml_channel_backup_writer.py
    Ц18), fired here through the real util.trigger_callback on the running loop; the post is a recorder. Ув1-Ув3 set the
    state by calling on_application_state; the cells of review B (hb1, hb2) run the factory under a stand-in
    QGuiApplication, so its branch is executed: the initial state read from the application and the notifier following
    the signal applicationStateChanged. Not measured here: that Android delivers Inactive/Suspended before Qt stops
    (device, plan v2 O2/У2)."""

    def text(self, saved=True):
        # design v1 §7 notif.saved / notif.notsaved (typed from the design)
        if saved:
            return ('Another node opened a channel to your wallet “%s”. The channel backup is updated.'
                    % self.wallet.basename())
        return ('Another node opened a channel to your wallet “%s”. Its backup is not saved yet: open the wallet.'
                % self.wallet.basename())

    def start(self, result=True):
        self.posts = []

        def post(text):
            self.posts.append(text)
            if isinstance(result, list):
                return result.pop(0)
            return result
        notifier = start_incoming_channel_notifier(post)
        gc.collect()  # the registry holds the notifier weakly: the cell holds it, as QEAppController does
        return notifier

    async def told(self, chan, saved=True):
        """the event the wallet's channel backup sends for a new incoming channel (its round ended)"""
        util.trigger_callback('channel_backup_incoming', self.wallet, chan.channel_id, saved)
        for _ in range(3):
            await asyncio.sleep(0)

    async def test_one_notification_in_the_background(self):  # Ув1 (edits E11, E16)
        notifier = self.start()
        inc = self.incoming()
        notifier.on_application_state(Qt.ApplicationState.ApplicationActive)
        await self.told(inc)
        self.assertEqual([], self.posts)  # in front: the state row says it
        notifier.on_application_state(Qt.ApplicationState.ApplicationSuspended)
        await self.told(inc)
        self.assertEqual([self.text()], self.posts)
        await self.told(inc)
        await self.told(inc)
        self.assertEqual([self.text()], self.posts)  # three events of one channel (O4): one notification
        inc2 = self.incoming()
        await self.told(inc2, saved=False)
        self.assertEqual([self.text(), self.text(saved=False)], self.posts)  # another channel: its own

    async def test_the_core_s_channel_event_alone_posts_nothing(self):  # Ув2 → BR-259 Р-О
        notifier = self.start()
        notifier.on_application_state(Qt.ApplicationState.ApplicationSuspended)
        await self.fire(self.wallet, self.own())
        await self.fire(self.wallet, self.incoming())  # an incoming channel before its backup round ended
        self.assertEqual([], self.posts)

    async def test_a_notification_not_posted_is_not_remembered(self):  # Ув3 (edit E11)
        notifier = self.start(result=[False, True])  # no permission yet, then granted
        notifier.on_application_state(Qt.ApplicationState.ApplicationInactive)
        inc = self.incoming()
        await self.told(inc)
        self.assertEqual([self.text()], self.posts)
        await self.told(inc)
        self.assertEqual([self.text(), self.text()], self.posts)
        await self.told(inc)
        self.assertEqual([self.text(), self.text()], self.posts)

    async def test_a_failing_post_does_not_escape(self):  # Ув3
        def post(text):
            raise RuntimeError('jnius')
        notifier = IncomingChannelNotifier(post)
        notifier.on_application_state(Qt.ApplicationState.ApplicationSuspended)
        inc = self.incoming()
        notifier.on_incoming_backup(self.wallet, inc.channel_id, True)  # no exception
        self.assertEqual(set(), notifier._notified)

    def test_the_application_state(self):  # Ув5
        notifier = IncomingChannelNotifier(lambda text: True)
        for state, in_front in ((Qt.ApplicationState.ApplicationActive, True),
                                (Qt.ApplicationState.ApplicationInactive, False),
                                (Qt.ApplicationState.ApplicationSuspended, False),
                                (Qt.ApplicationState.ApplicationHidden, False),
                                (Qt.ApplicationState.ApplicationActive, True)):
            with self.subTest(state=state):
                notifier.on_application_state(state)
                self.assertIs(in_front, notifier.in_front)

    def start_in(self, initial):
        """the factory under a stand-in QGuiApplication whose state is `initial` (review B hb1-hb3)"""
        _GuiAppStandIn.state = initial
        _GuiAppStandIn.the = _GuiAppStandIn()
        self.addCleanup(setattr, _GuiAppStandIn, 'the', None)
        with mock.patch.object(qeapp, 'QGuiApplication', _GuiAppStandIn):
            return self.start()

    async def test_the_notifier_follows_the_application_state(self):  # review B N1, hb1
        notifier = self.start_in(Qt.ApplicationState.ApplicationActive)
        self.addCleanup(setattr, _GuiAppStandIn, 'state', Qt.ApplicationState.ApplicationActive)  # for the next cell
        _GuiAppStandIn.state = Qt.ApplicationState.ApplicationSuspended  # as Qt: stored before its signal (BR-160)
        _GuiAppStandIn.the.applicationStateChanged.emit(Qt.ApplicationState.ApplicationSuspended)
        await self.told(self.incoming())
        self.assertEqual([self.text()], self.posts)  # the signal of the application, not a call of the cell
        _GuiAppStandIn.state = Qt.ApplicationState.ApplicationActive
        _GuiAppStandIn.the.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)
        await self.told(self.incoming())
        self.assertEqual([self.text()], self.posts)  # in front again: the state row says it
        del notifier

    async def test_in_front_at_the_start_nothing(self):  # review B N1, hb2
        notifier = self.start_in(Qt.ApplicationState.ApplicationActive)
        await self.told(self.incoming())
        self.assertEqual([], self.posts)
        del notifier

    async def test_the_channel_event_of_a_stray_object_posts_nothing(self):  # review B N3, hb3 → BR-259 Р-О
        notifier = self.start_in(Qt.ApplicationState.ApplicationSuspended)
        _alice_side, stray = create_test_channels(alice_lnwallet=self.alice_lw, bob_lnwallet=self.bob_lw)
        await self.fire(self.wallet, stray)  # the core's 'channel' event: not the notifier's input any more
        self.assertEqual([], self.posts)
        del notifier


class TestIncomingChannelNotificationSlots(unittest.TestCase):
    """BR-78: QEAppController's post (asyncio thread), the cancel (edit E12) and the request of the permission to notify
    (cell Ув4), the real methods over a stand-in `self` and recording stand-ins of the Android classes."""

    def _fake(self, granted=False, android=True):
        requests, notifies = [], []
        fake = SimpleNamespace(
            logger=mock.Mock(), isAndroid=lambda: android, _notification_permission_asked=False, _permissions={},
            hasPermission=lambda p: granted, requestPermission=lambda p: requests.append(p),
            _notify_android=lambda title, message, *, large_icon, notification_id=0:
                notifies.append((title, message, notification_id)))
        return fake, requests, notifies

    def _permissions(self):
        return mock.patch.object(qeapp, 'permissions', SimpleNamespace(
            Permission=SimpleNamespace(POST_NOTIFICATIONS=PERMISSION)), create=True)

    def test_asks_once(self):  # Ув4
        fake, requests, _ = self._fake()
        with self._permissions():
            QEAppController.askNotificationPermissionOnce(fake)
            QEAppController.askNotificationPermissionOnce(fake)
        self.assertEqual([PERMISSION], requests)

    def test_does_not_ask(self):  # Ув4: granted, answered before, not Android
        for what, fake_args, answered in (('granted', {'granted': True}, None), ('answered', {}, False),
                                          ('desktop', {'android': False}, None)):
            with self.subTest(what=what):
                fake, requests, _ = self._fake(**fake_args)
                if answered is not None:
                    fake._permissions[PERMISSION] = answered
                with self._permissions():
                    QEAppController.askNotificationPermissionOnce(fake)
                self.assertEqual([], requests)

    def test_the_post(self):  # review A-1 (fix round 1); review B hb4: the real _notify_android, the channel's id
        """decided by NotificationManager.areNotificationsEnabled, not by the permission (before Android 13 there is no
        POST_NOTIFICATIONS and checkSelfPermission says denied); the real _notify_android under stand-ins of the Android
        classes: the notification goes out with the channel's id 1 (a transaction's is 0, TestNotification)"""
        for what, granted, enabled, posted, ids, texts, info in (
                ('Android 8-12L: no such permission, notifications on', False, True, True, [1], ['text'], []),
                ('notifications off (by the user; on 13+ also the permission not granted)', False, False, False, [], [],
                 [mock.call('incoming channel: notifications of the app are off')]),
                ('Android 13+: the permission granted', True, True, True, [1], ['text'], [])):
            with self.subTest(what=what):
                fake, _, _ = self._fake(granted=granted)
                fake._notify_android = lambda title, message, *, large_icon, notification_id=0, fake=fake: \
                    QEAppController._notify_android(fake, title, message, large_icon=large_icon,
                                                    notification_id=notification_id)
                android = _AndroidClasses()
                activity = mock.MagicMock(name='PythonActivity.mActivity')
                activity.getPackageName.return_value = PACKAGE
                activity.getResources.return_value.getIdentifier.return_value = 2131165300
                nm = activity.getSystemService.return_value
                nm.areNotificationsEnabled.return_value = enabled
                with self._permissions(), \
                        mock.patch.object(qeapp, 'autoclass', android.autoclass, create=True), \
                        mock.patch.object(qeapp, 'cast', lambda _cls, obj: obj, create=True), \
                        mock.patch.object(qeapp, 'jString', lambda s: s, create=True), \
                        mock.patch.object(qeapp, 'jpythonActivity', activity, create=True):
                    self.assertIs(posted, QEAppController._post_incoming_channel_notification(fake, 'text'))
                self.assertEqual(ids, [c.args[0] for c in nm.notify.call_args_list])
                self.assertEqual(info, fake.logger.info.call_args_list)
                fake.logger.exception.assert_not_called()
                builder = android.autoclass('android.app.Notification$Builder').return_value
                self.assertEqual(texts, [c.args[0] for c in builder.setContentText.call_args_list])

    def test_the_cancel(self):  # edit E12
        android = _AndroidClasses()
        activity = mock.MagicMock(name='PythonActivity.mActivity')
        fake = SimpleNamespace(logger=mock.Mock(), isAndroid=lambda: True)
        with mock.patch.object(qeapp, 'autoclass', android.autoclass, create=True), \
                mock.patch.object(qeapp, 'cast', lambda _cls, obj: obj, create=True), \
                mock.patch.object(qeapp, 'jpythonActivity', activity, create=True):
            QEAppController.cancelIncomingChannelNotification(fake)
        fake.logger.error.assert_not_called()
        self.assertEqual([mock.call(1)], activity.getSystemService.return_value.cancel.call_args_list)


class TestNotifierKeptLinter(unittest.TestCase):
    """linter: reads qeapp.py as text — QEAppController.__init__ keeps the notifier as an attribute (the registry of
    events holds it weakly: a local or a lambda is gone after a garbage collection; plan check v2 N15)."""

    def test_kept(self):
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'qeapp.py'), encoding='utf-8') as f:
            src = f.read()
        init = src[src.index('class QEAppController('):]
        init = init[init.index('    def __init__('):init.index('\n    def ', init.index('    def __init__(') + 1)]
        self.assertEqual(1, init.count('start_incoming_channel_notifier('))
        self.assertIn('        self._incoming_channel_notifier = start_incoming_channel_notifier('
                      'self._post_incoming_channel_notification)\n', init)


class TestLogShare(unittest.TestCase):

    def _fake(self):
        shared = []
        fake = SimpleNamespace(logger=mock.Mock(), userNotify=_Signal(), config=None, MAX_SHARED_LOG_SIZE=1,
                               _log_run=None, isAndroid=lambda: True,
                               doShare=lambda data, title: shared.append((data, title)))
        return fake, shared

    @staticmethod
    def _share(fake, text):
        """The product's slot makes the run; what its thread does with the collected `text`, and then what the GUI
        thread does with the file (BR-733: before it, one method did both)."""
        runs = []
        fake._start_log_run = runs.append
        with mock.patch.object(qeapp, 'what_identifies_us_in_logs', lambda wallets: {}), \
                mock.patch.object(qeapp, 'log_sharing_key', lambda config: b''), \
                mock.patch.object(qeapp.QEDaemon, 'instance', None):
            QEAppController.shareLogFile(fake)
        (run,) = runs
        run.collect = lambda between_parts: text
        run.between_parts = lambda: None
        QEAppController._make_log_file(fake, run)
        QEAppController._share_log_run(fake, run, run.saved)

    def test_android_9_shares_the_text_under_the_platurum_title(self):
        fake, shared = self._fake()
        with mock.patch.object(qeapp, 'systemSdkVersion', 28, create=True):
            self._share(fake, 'line 1\nline 2\n')
        self.assertEqual(shared, [('line 1\nline 2\n', 'Platurum log')])
        fake.logger.exception.assert_not_called()

    def test_android_10_saves_a_platurum_file_and_shares_it(self):
        fake, shared = self._fake()
        saved, files = [], []
        made = qeapp._SavedFile('content://downloads/7', '/copies/7/platurum-log.txt')
        with mock.patch.object(qeapp, 'systemSdkVersion', 34, create=True), \
                mock.patch.object(qeapp, '_save_text_to_downloads',
                                  lambda filename, text, each: saved.append((filename, text)) or made), \
                mock.patch.object(qeapp, '_share_file', lambda file, title: files.append((file.copy, title))), \
                mock.patch.object(qeapp, 'time',
                                  SimpleNamespace(strftime=lambda fmt: {'%Y%m%d-%H%M%S': '20261119-051500'}[fmt])):
            self._share(fake, 'line 1\n')
        fake.logger.exception.assert_not_called()
        self.assertEqual(saved, [('platurum-log-20261119-051500.txt', 'line 1\n')])
        self.assertEqual(files, [('/copies/7/platurum-log.txt', 'Platurum log')])
        self.assertEqual(fake.userNotify.emitted, [('', 'Saved to Downloads: platurum-log-20261119-051500.txt')])
        self.assertEqual(shared, [])


def _code_lines(path, marker):
    with open(path, encoding='utf-8') as f:
        for line in f:
            code = line.split(marker, 1)[0] if line.lstrip().startswith(marker) else line
            if code.strip():
                yield code


class TestMessageKeysLinter(unittest.TestCase):
    """linter: reads Material 3 QML and the QML GUI's Python as text to find the message keys they hand over; the
    texts themselves come from the real slots."""

    def test_material3_qml_message_keys(self):
        keys = []
        for d in ('electrum/gui/qml/components_m3', 'electrum/plugins/trustedcoin/qml_m3',
                  'electrum/plugins/psbt_nostr/qml_m3'):
            for root, _dirs, names in os.walk(os.path.join(ROOT, d)):
                for name in sorted(names):
                    if name.endswith('.qml'):
                        for code in _code_lines(os.path.join(root, name), '//'):
                            keys += re.findall(r"getTranslatedMessage\('(\w+)'\)", code)
        self.assertEqual(sorted(keys), sorted(SERVER_HELP))
        self.assertEqual([k for k in keys if 'Electrum' in QEConfig.getTranslatedMessage(None, k)], [])

    def test_python_of_the_qml_gui_hands_over_no_electrum_name(self):
        qml_dir = os.path.join(ROOT, 'electrum', 'gui', 'qml')
        direct, reworded = set(), set()
        for name in sorted(os.listdir(qml_dir)):
            if name.endswith('.py') and name != 'platurum_messages.py':
                for code in _code_lines(os.path.join(qml_dir, name), '#'):
                    direct.update(re.findall(r'\bmessages\.(MSG_\w+)', code))
                    reworded.update(re.findall(r"platurum_messages\.message\('(MSG_\w+)'\)", code))
        self.assertEqual(sorted(reworded), ['MSG_LIGHTNING_WARNING'])
        self.assertEqual(sorted(direct), ['MSG_CONFLICTING_BACKUP_INSTANCE', 'MSG_NON_TRAMPOLINE_CHANNEL_FROZEN_WITHOUT_GOSSIP',
                                          'MSG_RELAYFEE', 'MSG_REQUEST_FORCE_CLOSE', 'MSG_TERMS_OF_USE'])
        shown = {k: getattr(messages, k) for k in direct}
        shown.update({k: platurum_messages.message(k) for k in reworded})
        # Platurum's terms (BR-16) name Electrum only as what the app is based on
        self.assertEqual(sorted(k for k, text in shown.items() if 'Electrum' in text.replace('based on Electrum', '')),
                         [])


class TestBiometricPromptLinter(unittest.TestCase):
    """linter: reads BiometricActivity.java as text."""

    def test_prompt_title(self):
        path = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'biometry',
                            'BiometricActivity.java')
        code = ''.join(_code_lines(path, '//'))
        self.assertEqual(re.findall(r'\.setTitle\(([^)]*)\)', code), ['"Platurum"'])


if __name__ == '__main__':
    unittest.main()
