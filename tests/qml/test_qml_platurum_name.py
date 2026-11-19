"""Platurum: where the mobile app names ITSELF to the user, through the QML GUI or through Android, it says Platurum.

Behaviour (the real code, fakes only for what the device provides):
- TestShownMessages calls the real slots that hand shared messages (electrum/gui/messages.py) to the Material 3
  QML: QEConfig.getTranslatedMessage (the server help of M3ServerConfig.qml, in the first-run wizard and in
  Network), QEChannelListModel.lightningWarningMessage and QEChannelDetails.channelBackupHelpText. Their texts are
  compared with literals: the Platurum wording of track app-face, fix round 1, item 1 (the meaning of upstream's
  text kept).
- TestNotification calls the real QEAppController.doNotify; on Android with the real _notify_android and recording
  stand-ins for the Android classes (jnius autoclass, cast, String, the activity): the notification title, its
  channel name, the small icon resource and the large icon file are what Android gets. On the desktop, plyer's
  notify is a recorder.
- TestLogShare calls the real QEAppController._on_log_file_ready (the end of the log share) with the share helpers
  as recorders: the share title and the saved file name.

Linters (they read product sources as text):
- TestMessageKeysLinter: the message keys that the Material 3 QML and the QML GUI's Python hand to the user, and
  that none of them says "Electrum" except the Terms of Use (its text is the owner's call).
- TestBiometricPromptLinter: the title of the biometric prompt in BiometricActivity.java.
"""
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from electrum.gui import messages
from electrum.gui.qml import qeapp, platurum_messages
from electrum.gui.qml.qeapp import QEAppController
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qechannellistmodel import QEChannelListModel
from electrum.gui.qml.qechanneldetails import QEChannelDetails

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

LIGHTNING_WARNING = (
    "Platurum uses static channel backups. If you lose your wallet file, you will need to request your channel to be "
    "force-closed by the remote peer in order to recover your funds. This assumes that the remote peer is reachable, "
    "and has not lost its own data.")

CHANNEL_BACKUP_HELP = (
    "Channel backups can be imported in another instance of the same wallet. "
    "In Platurum, use the 'Send' button to scan this QR code. "
    "\n\n"
    "Please note that channel backups cannot be used to restore your channels. "
    "If you lose your wallet file, the only thing you can do with a backup is to request your channel to be closed, "
    "so that your funds will be sent on-chain.")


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
        self.assertEqual(QEChannelDetails.channelBackupHelpText(None), CHANNEL_BACKUP_HELP)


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
        android = _AndroidClasses()
        activity = mock.MagicMock(name='PythonActivity.mActivity')
        activity.getPackageName.return_value = PACKAGE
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
        self.assertEqual(channel.call_args_list, [mock.call(PACKAGE, 'Platurum', 3)])
        builder = android.classes['android.app.Notification$Builder'].return_value
        self.assertEqual(builder.setContentTitle.call_args_list, [mock.call('Platurum')])
        self.assertEqual(builder.setContentText.call_args_list, [mock.call('Payment received')])
        self.assertEqual(activity.getResources.return_value.getIdentifier.call_args_list,
                         [mock.call('platurum_notification_icon', 'drawable', PACKAGE)])
        self.assertEqual(builder.setSmallIcon.call_args_list, [mock.call(2131165300)])
        decode = android.classes['android.graphics.BitmapFactory'].decodeFile
        self.assertEqual(len(decode.call_args_list), 1)
        self.assertEqual(os.path.basename(decode.call_args_list[0].args[0]), 'platurum_notification_large.png')
        nm = activity.getSystemService.return_value
        self.assertEqual(len(nm.notify.call_args_list), 1)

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


class TestLogShare(unittest.TestCase):

    def _fake(self):
        shared = []
        fake = SimpleNamespace(logger=mock.Mock(), userNotify=_Signal(), _log_file_busy=True,
                               doShare=lambda data, title: shared.append((data, title)))
        return fake, shared

    def test_android_9_shares_the_text_under_the_platurum_title(self):
        fake, shared = self._fake()
        with mock.patch.object(qeapp, 'systemSdkVersion', 28, create=True):
            QEAppController._on_log_file_ready(fake, 'line 1\nline 2\n', '')
        self.assertEqual(shared, [('line 1\nline 2\n', 'Platurum log')])
        fake.logger.exception.assert_not_called()

    def test_android_10_saves_a_platurum_file_and_shares_it(self):
        fake, shared = self._fake()
        saved, files = [], []
        with mock.patch.object(qeapp, 'systemSdkVersion', 34, create=True), \
                mock.patch.object(qeapp, '_save_text_to_downloads',
                                  lambda filename, text: saved.append((filename, text)) or 'content://downloads/7'), \
                mock.patch.object(qeapp, '_share_file', lambda uri, title: files.append((uri, title))), \
                mock.patch.object(qeapp, 'time',
                                  SimpleNamespace(strftime=lambda fmt: {'%Y%m%d-%H%M%S': '20261119-051500'}[fmt])):
            QEAppController._on_log_file_ready(fake, 'line 1\n', '')
        fake.logger.exception.assert_not_called()
        self.assertEqual(saved, [('platurum-log-20261119-051500.txt', 'line 1\n')])
        self.assertEqual(files, [('content://downloads/7', 'Platurum log')])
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
        self.assertEqual(sorted(reworded), ['MSG_LIGHTNING_WARNING', 'MSG_LN_EXPLAIN_SCB_BACKUPS'])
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
