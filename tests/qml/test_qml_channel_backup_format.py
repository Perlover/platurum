"""Platurum, track backup-format (BR-258), plan v2: the QML GUI's side of the keyed channel backup.

Behaviour (real objects: QEWallet, QEChannelDetails, QEChannelOpener and QEChannelListModel over a MockLNWallet with
a real channel, tests/channel_backup_helpers.py; expected values typed from the plan or recorded, never taken from
the code under test):
- TestTheGate (cell K16, edit E1 of the plan check v1): isValidChannelBackup, the gate PaymentFlow.qml's dispatch
  passes a pasted or scanned string through before it imports, says yes to a keyed string for the wallet of the same
  words AND for a wallet of other words (so that importing reaches the refusal), no to a keyed body too short to hold
  a nonce and a tag, and for a legacy string what it said before (yes for its own wallet, no for another).
  importChannelBackup of another wallet emits importChannelBackupFailed with the refusal text itself (D5, no
  prefix); of the same words imports and emits nothing.
- TestTheExports (K11): the three QML callers of the export (channel page, channel opener, the incoming-channel
  announcement) give a keyed string the wallet of the same words opens.
- TestTheAnnouncementAndThePassword (K7, acceptance 7): the announcement of an incoming channel in a wallet with a
  password, unlocked as the QML GUI keeps every loaded wallet, carries a keyed backup and asks nothing; locked, it
  announces nothing (and never a legacy string), and announces once unlocked again.
"""
import base64

from electrum.lnutil import ImportedChannelBackupStorage
from electrum.gui.qml.qewallet import QEWallet
from electrum.gui.qml.qechanneldetails import QEChannelDetails
from electrum.gui.qml.qechannelopener import QEChannelOpener
from electrum.gui.qml.qechannellistmodel import QEChannelListModel

from .. import ElectrumTestCase
from .. import channel_backup_vectors as V
from ..channel_backup_helpers import wallet_from_text, open_channel, ELECTRUM_WORDS
from .qt_util import create_qcoreapplication, delete_qobject

MSG_OTHER_WALLET = ("This channel backup cannot be opened by this wallet: it was made by a wallet with other seed "
                    "words, another passphrase or another derivation path, or it was changed after it was made.")


def first_byte(s: str) -> int:
    return base64.b64decode(s[len('channel_backup:'):])[0]


class _Case(ElectrumTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def qobject(self, obj):
        self.addCleanup(delete_qobject, obj)
        if hasattr(obj, 'unregister_callbacks'):
            self.addCleanup(obj.unregister_callbacks)
        return obj

    def qewallet(self, lw) -> QEWallet:
        return self.qobject(QEWallet(lw.wallet))

    def wallet(self, passphrase, **kw):
        return wallet_from_text(self, ELECTRUM_WORDS, passphrase=passphrase, **kw)

    def opens(self, s: str) -> str:
        """the channel id the wallet of the same words (alice) reads out of `s`, through the core's one decoder"""
        same = self.wallet('alice')
        return ImportedChannelBackupStorage.from_bytes(same.decrypt_channel_backups(s)[0]).channel_id().hex()


class TestTheGate(_Case):

    async def test_is_valid_channel_backup(self):  # K16
        same, other = self.qewallet(self.wallet('bob')), self.qewallet(self.wallet('carol'))
        self.assertTrue(same.isValidChannelBackup(V.KEYED_STRING))
        self.assertTrue(other.isValidChannelBackup(V.KEYED_STRING))
        short = 'channel_backup:' + base64.b64encode(b'\x81' + b'\x00' * 27).decode()  # 1 + 27 < 1 + 12 + 16
        self.assertFalse(same.isValidChannelBackup(short))
        self.assertTrue(same.isValidChannelBackup(V.LEGACY_PLATURUM_1_0_0))
        self.assertFalse(other.isValidChannelBackup(V.LEGACY_PLATURUM_1_0_0))
        self.assertFalse(same.isValidChannelBackup('lnbc1notabackup'))

    async def test_import_of_another_wallet_says_why(self):  # K16
        lw = self.wallet('carol')
        qw = self.qewallet(lw)
        failures = []
        qw.importChannelBackupFailed.connect(lambda message: failures.append(message))
        qw.importChannelBackup(V.KEYED_STRING)
        self.assertEqual([MSG_OTHER_WALLET], failures)
        self.assertEqual({}, dict(lw.db.get_dict('imported_channel_backups')))

    async def test_import_of_the_same_words(self):  # K16
        lw = self.wallet('bob')
        qw = self.qewallet(lw)
        failures = []
        qw.importChannelBackupFailed.connect(lambda message: failures.append(message))
        qw.importChannelBackup(V.KEYED_STRING)
        self.assertEqual([], failures)
        self.assertEqual({V.CHANNEL_ID: V.RECORD}, dict(lw.db.get_dict('imported_channel_backups')))


class TestTheExports(_Case):

    async def test_the_channel_page(self):  # K11: qechanneldetails.py channelBackup
        lw = self.wallet('alice')
        chan = open_channel(self, lw)
        details = self.qobject(QEChannelDetails())
        details.wallet = self.qewallet(lw)
        details.channelid = chan.channel_id.hex()
        s = details.channelBackup()
        self.assertEqual(0x81, first_byte(s))
        self.assertEqual(V.CHANNEL_ID, self.opens(s))

    async def test_the_channel_opener(self):  # K11: qechannelopener.py channelBackup
        lw = self.wallet('alice')
        chan = open_channel(self, lw)
        opener = self.qobject(QEChannelOpener())
        opener.wallet = self.qewallet(lw)
        s = opener.channelBackup(chan.channel_id.hex())
        self.assertEqual(0x81, first_byte(s))
        self.assertEqual(V.CHANNEL_ID, self.opens(s))

    async def test_the_incoming_channel_announcement(self):  # K11: qechannellistmodel.py, with no prompt
        lw = self.wallet('alice')
        open_channel(self, lw)  # lw is the side the peer opened to: an incoming channel
        model = self.qobject(QEChannelListModel(lw.wallet))
        signals = []
        model.incomingChannelOpened.connect(lambda cid, backup, key: signals.append((cid, backup)))
        model.announceIncomingChannels()
        self.assertEqual([V.CHANNEL_ID], [cid for cid, _b in signals])
        self.assertEqual(0x81, first_byte(signals[0][1]))
        self.assertEqual(V.CHANNEL_ID, self.opens(signals[0][1]))


class TestTheAnnouncementAndThePassword(_Case):

    async def test_unlocked_then_locked_then_unlocked(self):  # K7
        lw = self.wallet('alice', password='pw')  # unlocked, as qedaemon.py does with every wallet it loads
        open_channel(self, lw)
        model = self.qobject(QEChannelListModel(lw.wallet))
        signals = []
        model.incomingChannelOpened.connect(lambda cid, backup, key: signals.append((cid, backup)))
        lw.wallet.lock_wallet()
        model.announceIncomingChannels()
        self.assertEqual([], signals)  # the export failed (InvalidPassword): nothing announced, no legacy string
        lw.wallet.unlock('pw')
        model.announceIncomingChannels()
        self.assertEqual([V.CHANNEL_ID], [cid for cid, _b in signals])
        self.assertEqual(0x81, first_byte(signals[0][1]))
        self.assertEqual(V.CHANNEL_ID, self.opens(signals[0][1]))
