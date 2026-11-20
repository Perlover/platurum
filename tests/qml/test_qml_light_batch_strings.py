"""Platurum, track light-batch: strings of the app shown in the language chosen after start (BR-62, BR-66).

Every catalog here is a small .po written in the cell and compiled with the shipped compiler, or the committed fork
catalog compiled the same way (tests/i18n_fixtures.py); the expected texts are literals written by hand.

- TestTxStatusAtDisplayTime (BR-66): the statuses of the history list (Abstract_Wallet.get_tx_status, called on a
  stand-in wallet) are translated when they are asked for — the language is chosen after electrum.wallet was imported,
  and a second language chosen later applies too; the status number is unchanged.
- TestChannelDetailsStrings (BR-62, BR-66): the initiator "Local" / "Remote" and the type of a backup channel are
  translated, in the context of the Channel details page ("ChannelDetails"; the QML page's own keys are "ChannelDetails|").
- TestNetworkServerLine (BR-62): the server line while connecting is one translated phrase with the server in it.
- TestNewStringsInEveryLanguage (BR-62, BR-66, fix round 1 F4): the new keys of the fork catalog — the connecting
  phrase and the initiator «Local» / «Remote» of Channel details — are translated in each of the 34 languages of the
  committed catalog (through the real loader); in Russian the initiator is a noun naming who opened the channel.
- TestChannelBackupTitle (fix round 1): the French title / type of a backup channel names the channel, not a chain or
  a TV channel (the committed fork entry of the page's key, through the real loader).
"""
from types import SimpleNamespace

from electrum import i18n
from electrum.address_synchronizer import TX_HEIGHT_LOCAL, TX_HEIGHT_UNCONF_PARENT, TX_HEIGHT_UNCONFIRMED
from electrum.lnchannel import Channel
from electrum.util import TxMinedInfo
from electrum.wallet import Abstract_Wallet, _tx_status_text
from electrum.gui.qml.qechanneldetails import QEChannelDetails
from electrum.gui.qml.qenetwork import QENetwork

from ..i18n_fixtures import LoaderStateMixin

JA_PLURAL = 'nplurals=1; plural=0;'

RU_STATUSES = [
    {'id': 'Unconfirmed', 'str': 'Не подтверждено'},
    {'id': 'Unconfirmed parent', 'str': 'Родительская транзакция не подтверждена'},
    {'id': 'Not Verified', 'str': 'Не проверено'},
    {'id': 'Local', 'str': 'Локальная'},
]
JA_STATUSES = [
    {'id': 'Unconfirmed', 'str': '未承認'},
    {'id': 'Local', 'str': 'ローカル'},
]


class _Tx:
    def is_complete(self):
        return True


def _wallet():
    """a stand-in with what get_tx_status reads for an unmined transaction without a known fee"""
    return SimpleNamespace(db=SimpleNamespace(get_transaction=lambda h: _Tx()),
                           adb=SimpleNamespace(get_tx_fee=lambda h: None), network=None)


def _status(height):
    return Abstract_Wallet.get_tx_status(_wallet(), 'ab' * 32, TxMinedInfo(_height=height, conf=0))


class TestTxStatusAtDisplayTime(LoaderStateMixin):

    def test_the_statuses_follow_the_language_chosen_after_import(self):
        self.install('ru_RU', electrum=RU_STATUSES)
        self.assertEqual(_status(TX_HEIGHT_LOCAL), (3, 'Локальная'))
        self.assertEqual(_status(TX_HEIGHT_UNCONF_PARENT), (1, 'Родительская транзакция не подтверждена'))
        self.assertEqual(_status(TX_HEIGHT_UNCONFIRMED), (0, 'Не подтверждено'))
        self.assertEqual(_tx_status_text(2), 'Не проверено')

    def test_a_later_language_applies_too(self):
        self.install('ru_RU', electrum=RU_STATUSES)
        self.assertEqual(_status(TX_HEIGHT_LOCAL), (3, 'Локальная'))
        self.install('ja_JP', electrum=JA_STATUSES, plural_forms=JA_PLURAL)
        self.assertEqual(_status(TX_HEIGHT_LOCAL), (3, 'ローカル'))
        self.assertEqual(_status(TX_HEIGHT_UNCONFIRMED), (0, '未承認'))
        # a status without a Japanese entry stays English
        self.assertEqual(_status(TX_HEIGHT_UNCONF_PARENT), (1, 'Unconfirmed parent'))

    def test_the_fork_wording_wins(self):
        self.install('ru_RU', fork=[{'id': 'Local', 'str': 'Локально'}], electrum=RU_STATUSES)
        self.assertEqual(_status(TX_HEIGHT_LOCAL), (3, 'Локально'))


class _FakeChannel(Channel):
    """a Channel without its storage: only what QEChannelDetails.initiator reads"""
    def __init__(self, initiator):
        self.constraints = SimpleNamespace(is_initiator=initiator)

    def is_backup(self):
        return False


class TestChannelDetailsStrings(LoaderStateMixin):

    def _initiator(self, initiator):
        return QEChannelDetails.initiator.fget(SimpleNamespace(_channel=_FakeChannel(initiator)))

    def _backup_type(self):
        return QEChannelDetails.channelType.fget(SimpleNamespace(_channel=SimpleNamespace(storage={})))

    def test_initiator_translated(self):
        self.install('ru_RU', fork=[{'ctx': 'ChannelDetails', 'id': 'Remote', 'str': 'Удалённо'}],
                     electrum=[{'id': 'Local', 'str': 'Локальная'}])
        # "Local" in the page's context falls back to the catalog's plain "Local"
        self.assertEqual(self._initiator(True), 'Локальная')
        self.assertEqual(self._initiator(False), 'Удалённо')

    def test_english_without_a_catalog(self):
        self.install('ru_RU')
        self.assertEqual(self._initiator(True), 'Local')
        self.assertEqual(self._initiator(False), 'Remote')
        self.assertEqual(self._backup_type(), 'Channel Backup')

    def test_backup_type_is_the_page_title_text(self):
        # the QML page's own key (context "ChannelDetails|") serves the Python property too
        self.install('ru_RU', fork=[{'ctx': 'ChannelDetails|', 'id': 'Channel Backup', 'str': 'Резервная копия канала'}],
                     electrum=[{'id': 'Channel Backup', 'str': 'Резервный Канал'}])
        self.assertEqual(self._backup_type(), 'Резервная копия канала')


class TestNetworkServerLine(LoaderStateMixin):

    def _line(self, connected):
        stub = SimpleNamespace(_server='electrum.example.org:50002:s',
                               network=SimpleNamespace(is_connected=lambda: connected))
        return QENetwork.serverWithStatus.fget(stub)

    def test_connecting_translated_whole(self):
        self.install('ru_RU', fork=[{'id': '{} (connecting…)', 'str': '{} (подключение…)'}])
        self.assertEqual(self._line(False), 'electrum.example.org:50002:s (подключение…)')
        self.assertEqual(self._line(True), 'electrum.example.org:50002:s')

    def test_the_server_may_move_in_the_phrase(self):
        self.install('ja_JP', fork=[{'id': '{} (connecting…)', 'str': '接続中: {}'}], plural_forms=JA_PLURAL)
        self.assertEqual(self._line(False), '接続中: electrum.example.org:50002:s')

    def test_english(self):
        self.install('ru_RU')
        self.assertEqual(self._line(False), 'electrum.example.org:50002:s (connecting…)')


LANGS = ['ar_SA', 'bg_BG', 'cs_CZ', 'da_DK', 'de_DE', 'el_GR', 'eo_UY', 'es_ES', 'fa_IR', 'fr_FR', 'hu_HU', 'hy_AM',
         'id_ID', 'it_IT', 'ja_JP', 'ky_KG', 'lv_LV', 'nb_NO', 'nl_NL', 'pl_PL', 'pt_BR', 'pt_PT', 'ro_RO', 'ru_RU',
         'sk_SK', 'sl_SI', 'sv_SE', 'ta_IN', 'th_TH', 'tr_TR', 'uk_UA', 'vi_VN', 'zh_CN', 'zh_TW']


class TestNewStringsInEveryLanguage(LoaderStateMixin):

    def test_both_new_keys_translated_in_34_languages(self):
        self.assertEqual(len(LANGS), 34)
        untranslated = []
        for lang in LANGS:
            self.install_shipped_fork(lang)
            line = i18n._('{} (connecting…)').format('srv')
            local = i18n._('Local', context='ChannelDetails')
            remote = i18n._('Remote', context='ChannelDetails')
            if line == 'srv (connecting…)' or 'srv' not in line:
                untranslated.append((lang, 'connecting', line))
            if local == 'Local':
                untranslated.append((lang, 'Local', local))
            if remote == 'Remote':
                untranslated.append((lang, 'Remote', remote))
        self.assertEqual(untranslated, [])
        # the Russian texts (the cold reviewer reads them a second time)
        self.install_shipped_fork('ru_RU')
        self.assertEqual(i18n._('{} (connecting…)').format('srv'), 'srv (подключение…)')
        self.assertEqual(i18n._('Local', context='ChannelDetails'), 'Локальный узел')
        self.assertEqual(i18n._('Remote', context='ChannelDetails'), 'Удалённый узел')
        # the tx status «Local» (no context) keeps its own wording
        self.assertEqual(i18n._('Local'), 'Локально')


class TestChannelBackupTitle(LoaderStateMixin):

    def test_french_names_the_channel(self):
        self.install_shipped_fork('fr_FR')
        # the page title (QML key "ChannelDetails|") and the type row (Python context "ChannelDetails") ask the same
        # key forms
        self.assertEqual(i18n._('Channel Backup', context='ChannelDetails|'), 'Sauvegarde du canal')
        self.assertEqual(i18n._('Channel Backup', context='ChannelDetails'), 'Sauvegarde du canal')
