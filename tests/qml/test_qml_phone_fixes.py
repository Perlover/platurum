"""Platurum, track phone-fixes: the mobile layer (plan v2 + v3 of the track).

Behaviour (real objects; expected values are literals from the brief or the plan, never taken from the code):
- TestQEConfigTermsAndEditing (C2, C8): QEConfig's terms acceptance on Platurum's own key (an Electrum acceptance is
  not Platurum's, accepting leaves Electrum's key alone, declining resets only Platurum's); the text the QML wizard
  shows; the editing text of an amount at dp 0 has no point and passes the field's own regex.
- TestNodeDetailsWithoutCapacity (C9, BR-47): the dialog's own _nodeDetails (QJSEngine) never shows a capacity (the
  cells of the approximate capacity in BTC, C3/BR-32, went with it: track channel-window).
- TestChannelFundingNote (C5a, C5c, BR-30; BR-372 and node-address fix round 1: the note follows the open-channel
  window's rule, the coins «Spend unconfirmed» allows above the reserve): a real wallet (testnet WIF, no network): empty
  -> "receive some first"; an incoming unconfirmed tx -> "once it is confirmed" with the setting off, no note with it on;
  the same tx confirmed -> no note; the balance figures (get_balance) no longer decide it; confirmed funds with an
  incoming unconfirmed payment -> no note; the property's notify signal is balanceChanged and a QML binding to it
  follows the wallet.
- TestNoBatteryQuestionAfterTheWarnings (BR-26, fix round 1): main.qml's own showStartupWarnings() in a QJSEngine over
  stand-ins: after the wallet's warnings no request to the OS and no other dialog.
- TestMaterial3QmlCompiles (fix round 1): every components_m3 QML file compiles to Ready in a real QQmlEngine
  (subprocess).
- TestEditingTextInARealField (C8 in QML, fix round 1): a real TextField with the amount fields' validator accepts
  the editing text at dp 0 (subprocess).

Linters (they read product sources as text): TestPhoneFixesLinters — the Open Channel bindings and notes (C5b), no
battery question in Material 3 (every file of components_m3/**; the one request to the OS is the onClicked of
Settings' "Allow") and the Settings text (C6), the permission in the buildozer spec (C7).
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
import types
import unittest

from PyQt6.QtCore import QCoreApplication, QUrl

from electrum import SimpleConfig
from electrum import util
from electrum.util import TxMinedInfo
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qewallet import QEWallet

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from ..test_platurum_defaults import TERMS_TEXT
from .qt_util import create_qcoreapplication, delete_qobject, receive_incoming_tx

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

NOTE_RECEIVE = 'A channel is funded from regular (on-chain) bitcoin: receive some first.'
NOTE_CONFIRM = ('A channel is funded from regular (on-chain) bitcoin. Your incoming bitcoin can be used once it is '
                'confirmed.')


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class TestQEConfigTermsAndEditing(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)
        cls._saved_instance = QEConfig.instance

    @classmethod
    def tearDownClass(cls):
        QEConfig.instance = cls._saved_instance
        super().tearDownClass()

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='electrum-unittest-phone-fixes-')
        self.addCleanup(shutil.rmtree, self.base)

    def _qeconfig(self, user_config=None) -> QEConfig:
        config = SimpleConfig({'electrum_path': os.path.join(self.base, 'electrum')})
        for k, v in (user_config or {}).items():
            config.set_key(k, v, save=True)
        QEConfig.instance = None
        return QEConfig(config)

    def test_an_electrum_acceptance_is_not_platurums(self):
        q = self._qeconfig({'terms_of_use_accepted': 1})
        self.assertIs(False, q.termsOfUseAccepted)
        q = self._qeconfig({'platurum_terms_of_use_accepted': 1})
        self.assertIs(True, q.termsOfUseAccepted)

    def test_accepting_and_declining_touch_only_platurums_key(self):
        q = self._qeconfig({'terms_of_use_accepted': 1})
        q.termsOfUseAccepted = True
        self.assertEqual(1, q.config.user_config.get('platurum_terms_of_use_accepted'))
        self.assertEqual(1, q.config.user_config.get('terms_of_use_accepted'))
        q.termsOfUseAccepted = False
        self.assertEqual(0, q.config.user_config.get('platurum_terms_of_use_accepted'))
        self.assertEqual(1, q.config.user_config.get('terms_of_use_accepted'))

    def test_the_qml_wizard_shows_platurums_text(self):
        from electrum.gui.qml.qewizard import QETermsOfUseWizard
        q = self._qeconfig()
        wizard = QETermsOfUseWizard(types.SimpleNamespace(daemon=types.SimpleNamespace(config=q.config)))
        self.addCleanup(delete_qobject, wizard)
        self.assertEqual(TERMS_TEXT, wizard.termsOfUseText)

    def test_editing_text_at_dp0_has_no_point_and_passes_the_field_regex(self):  # C8 (P2)
        q = self._qeconfig({'decimal_point': 0})
        self.assertEqual('123456', q.formatSatsForEditing(123456))
        self.assertTrue(q.btcAmountRegex.match('123456').hasMatch())
        # the screen's look (track sats-display, BR-31: groups, non-breaking spaces); the editing text above stays plain
        self.assertEqual('123\u00a0456', q.formatSats(123456))
        q = self._qeconfig({'decimal_point': 5})
        self.assertEqual('1.23456', q.formatSatsForEditing(123456))


class TestNodeDetailsWithoutCapacity(unittest.TestCase):  # C9 (P3)
    """linter: takes the dialog's _nodeDetails out of OpenChannelDialog.qml as text, then runs it in a QJSEngine."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def _node_details(self, **node):
        from PyQt6.QtQml import QJSEngine
        src = _read('electrum', 'gui', 'qml', 'components_m3', 'OpenChannelDialog.qml')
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

    def test_capacity_is_never_shown(self):
        # BR-47 (the owner's decision 19.11): the row shows the id and the channels, never a capacity, even for a node
        # map that still carries one
        base = dict(nodeIdPrefix='0325262728292a2b', channelOpen=False, otherDevice=False)
        self.assertEqual('0325262728292a2b… · 3 channels', self._node_details(channels=3, **base))
        self.assertEqual('0325262728292a2b… · 3 channels',
                         self._node_details(capacity='≈ 0.42 BTC', channels=3, **base))


class TestChannelFundingNote(ElectrumTestCase):  # C5a, C5c
    """A real wallet without network. An incoming tx arrives unconfirmed through qt_util.receive_incoming_tx; it
    gets confirmed the way the SPV verifier confirms it (adb.add_verified_tx at height 100), with the chain tip — which
    only the network would give — stood in by adb.get_local_height = 200. In C5c the cell fires the wallet's
    'wallet_updated' event itself (what the synchronizer sends; there is none without network)."""
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.addClassCleanup(gc.collect)
        create_qcoreapplication(cls)

    def _qewallet(self):
        config = SimpleConfig({'electrum_path': self.electrum_path})
        wallet = restore_wallet_from_text__for_unittest(
            'p2pkh:cN9spWsvaxA8taS7DFMxnk1yJD2gaF2PX1npuTpy3vuZFJdwavaw', path=None, config=config)['wallet']
        qewallet = QEWallet(wallet)
        self.addCleanup(delete_qobject, qewallet)
        self.addCleanup(qewallet.unregister_callbacks)
        return wallet, qewallet

    def _confirm(self, wallet, txid):
        wallet.adb.get_local_height = lambda: 200
        wallet.adb.add_verified_tx(txid, TxMinedInfo(_height=100, timestamp=0, txpos=1, header_hash='00' * 32))

    async def _wallet_updated(self, wallet):
        util.trigger_callback('wallet_updated', wallet)
        for _ in range(10):
            await asyncio.sleep(0.02)
            QCoreApplication.processEvents()

    async def test_note_follows_the_funds(self):
        # BR-372 (node-address fix round 1): «Spend unconfirmed» off -> the unconfirmed coin waits ("once it is
        # confirmed"); on (the default) -> it is a funding coin already (as the window's Max), no note
        for spend_unconfirmed, while_unconfirmed in ((False, NOTE_CONFIRM), (True, '')):
            with self.subTest(spend_unconfirmed=spend_unconfirmed):
                wallet, qewallet = self._qewallet()
                wallet.config.WALLET_SPEND_CONFIRMED_ONLY = not spend_unconfirmed
                self.assertEqual(NOTE_RECEIVE, qewallet.channelFundingNote)
                self.assertEqual(0, qewallet.confirmedBalance.satsInt)
                txid = receive_incoming_tx(wallet, 'aa', [(wallet.get_addresses()[0], 100_000)])
                self.assertEqual(while_unconfirmed, qewallet.channelFundingNote)
                self.assertEqual(0, qewallet.confirmedBalance.satsInt)
                self.assertEqual(100_000, qewallet.unconfirmedBalance.satsInt)
                self._confirm(wallet, txid)
                self.assertEqual('', qewallet.channelFundingNote)
                self.assertEqual(100_000, qewallet.confirmedBalance.satsInt)

    async def test_the_balance_figures_no_longer_decide_the_note(self):
        # BR-30 had the note follow confirmedBalance (confirmed + unmatured), the rule of the buttons then; BR-372 made
        # the window's button follow the coins of Max (node-address fix round 1: the note too). The wallet's
        # get_balance stood in as in BR-30's cell (confirmed 0, unconfirmed 0, unmatured 5000): the figure says 5000,
        # the wallet has no coin to spend -> "receive some first"
        wallet, qewallet = self._qewallet()
        wallet.get_balance = lambda **kwargs: (0, 0, 5000)
        self.assertEqual(5000, qewallet.confirmedBalance.satsInt)
        self.assertEqual(NOTE_RECEIVE, qewallet.channelFundingNote)

    async def test_confirmed_funds_and_an_incoming_payment_have_no_note(self):
        # confirmed 100 000 and an incoming 50 000 unconfirmed at the same time: the buttons are enabled, so no note
        # (review A, I-2: with the unconfirmed check first the note would say "once it is confirmed" above an
        # enabled button)
        wallet, qewallet = self._qewallet()
        txid = receive_incoming_tx(wallet, 'cc', [(wallet.get_addresses()[0], 100_000)])
        self._confirm(wallet, txid)
        receive_incoming_tx(wallet, 'dd', [(wallet.get_addresses()[0], 50_000)])
        self.assertEqual(100_000, qewallet.confirmedBalance.satsInt)
        self.assertEqual(50_000, qewallet.unconfirmedBalance.satsInt)
        self.assertEqual('', qewallet.channelFundingNote)
        self.assertEqual('', QEWallet.funding_note_for(100_000, 50_000))

    async def test_the_note_notifies_with_the_balance(self):
        from PyQt6.QtQml import QQmlComponent, QQmlEngine
        wallet, qewallet = self._qewallet()
        wallet.config.WALLET_SPEND_CONFIRMED_ONLY = True  # BR-372: else the unconfirmed step has no note of its own
        mo = qewallet.metaObject()
        prop = mo.property(mo.indexOfProperty('channelFundingNote'))
        self.assertTrue(prop.hasNotifySignal())
        self.assertEqual(b'balanceChanged', bytes(prop.notifySignal().name()))
        engine = QQmlEngine()
        self.addCleanup(engine.deleteLater)
        engine.rootContext().setContextProperty('w', qewallet)
        component = QQmlComponent(engine)
        component.setData(b'import QtQml\nQtObject { property string t: w.channelFundingNote }', QUrl())
        obj = component.create()
        self.assertIsNotNone(obj, component.errorString())
        self.addCleanup(obj.deleteLater)
        self.assertEqual(NOTE_RECEIVE, obj.property('t'))
        txid = receive_incoming_tx(wallet, 'bb', [(wallet.get_addresses()[0], 100_000)])
        await self._wallet_updated(wallet)
        self.assertEqual(NOTE_CONFIRM, obj.property('t'))
        self._confirm(wallet, txid)
        await self._wallet_updated(wallet)
        self.assertEqual('', obj.property('t'))


class TestNoBatteryQuestionAfterTheWarnings(unittest.TestCase):  # BR-26, review B gap 1 / review A I-3
    """main.qml's own showStartupWarnings() (cut from the file, run in a QJSEngine) over stand-ins for Daemon, Network,
    Config and app, with Android restricting the app in the background and the battery question never asked — the
    state in which upstream asks after the wallet's warnings. Expected: the warnings' dialogs one after another and
    nothing else: no request to the OS, no other dialog. A call the stand-ins do not provide raises in the engine,
    which fails the cell too. (Reviewer B's startup_warnings_probe.py, round 1.)"""

    STANDS = r'''
var calls = [];
var Qt = { resolvedUrl: function (u) { return u } };
var Network = { backgroundRestricted: true, requestUnrestrictedBackground: function () { calls.push('os-request') } };
var Config = { gossipBackgroundSyncBatteryAsked: false };
var closedHandlers = [];
var app = {
    askUnrestrictedBackground: function () { calls.push('battery-question') },
    messageDialog: { createObject: function (parent, props) {
        calls.push('dialog:' + props.title);
        return { accepted: { connect: function () {} }, closed: { connect: function (f) { closedHandlers.push(f) } },
                 open: function () {} };
    } }
};
var Daemon = { currentWallet: { startupWarnings: WARNINGS, acknowledgeWarning: function () {} } };
'''

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def _calls_after_the_warnings(self, warnings: str) -> str:
        from PyQt6.QtQml import QJSEngine
        src = _read('electrum', 'gui', 'qml', 'components_m3', 'main.qml')
        start = src.index('    function showStartupWarnings() {')
        end = src.index('\n    }\n', start) + len('\n    }\n')
        engine = QJSEngine()
        # every dialog is closed by the user in turn (its closed handler shows the next one)
        result = engine.evaluate(
            '(function () {\n' + self.STANDS.replace('WARNINGS', warnings) + src[start:end]
            + '\nshowStartupWarnings();\nwhile (closedHandlers.length) closedHandlers.shift()();\n'
            + 'return calls.join(",");\n})()')
        self.assertFalse(result.isError(), result.toString())
        return result.toString()

    def test_only_the_warnings_and_no_battery_question(self):
        for warnings, expected in (
                ('[]', ''),
                ("[{title: 'w1', message: 'm1', key: 'k1'}]", 'dialog:w1'),
                ("[{title: 'w1', message: 'm1', key: 'k1'}, {title: 'w2', message: 'm2', key: 'k2'}]",
                 'dialog:w1,dialog:w2')):
            with self.subTest(warnings=warnings):
                self.assertEqual(expected, self._calls_after_the_warnings(warnings))


def _qml_subprocess(script: str, *args: str) -> dict:
    """Runs `script` in a fresh interpreter (QGuiApplication, offscreen, the Material style as the app sets it), the
    tree's root as the working directory; returns the JSON it prints on its last 'JSON ' line."""
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', script, *args], capture_output=True, text=True, env=env, cwd=ROOT,
                          timeout=180)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if proc.returncode != 0 or not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-2000:]}')
    return json.loads(lines[-1][5:])


_COMPILE_SCRIPT = r'''
import json, os, re, sys
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QCoreApplication, QUrl
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
app = QGuiApplication(sys.argv[:1])
import electrum.gui.qml.qeapp as qeapp
# the types of org.electrum 1.0, registered as the app registers them (qeapp.py)
src = open(qeapp.__file__, encoding='utf-8').read()
registered = 0
for cls, name in re.findall(r"^\s*qmlRegisterType\((\w+), 'org\.electrum', 1, 0, '(\w+)'\)", src, re.M):
    qmlRegisterType(getattr(qeapp, cls), 'org.electrum', 1, 0, name)
    registered += 1
engine = QQmlEngine()
out = {'registered': registered, 'files': {}}
root = sys.argv[1]
for dirpath, dirnames, filenames in os.walk(root):
    dirnames.sort()
    for name in sorted(filenames):
        if not name.endswith('.qml'):
            continue
        path = os.path.join(dirpath, name)
        c = QQmlComponent(engine, QUrl.fromLocalFile(os.path.abspath(path)))
        while c.status() == QQmlComponent.Status.Loading:
            QCoreApplication.processEvents()
        out['files'][os.path.relpath(path, root).replace(os.sep, '/')] = (
            [c.status().name] + [e.toString() for e in c.errors()][:3])
print('JSON ' + json.dumps(out))
'''


class TestMaterial3QmlCompiles(unittest.TestCase):  # review A I-1, review B gap 2
    """Every QML file of components_m3 (its subdirectories included) and of the Material 3 pages of the two plugins
    compiles to Ready in a real QQmlEngine, with the types of org.electrum 1.0 registered as the app registers them. QML ships as source and is compiled when a screen
    opens: a syntax error, an unknown type or a property a type does not have would otherwise ship unseen. The files
    this track edited are named, so that the walk cannot lose them."""
    EDITED = ('BalanceDetailsPage.qml', 'ChannelsTab.qml', 'OpenChannelDialog.qml', 'SettingsTab.qml', 'main.qml',
              'StartupError.qml')

    def test_every_file_compiles(self):
        out = _qml_subprocess(_COMPILE_SCRIPT, M3)
        self.assertGreater(out['registered'], 20)
        for name in self.EDITED:
            self.assertIn(name, out['files'])
        self.assertIn('wizard/WCCreateSeed.qml', out['files'])
        for name, status in out['files'].items():
            with self.subTest(name=name):
                self.assertEqual(['Ready'], status)

    # the Material 3 QML of the two plugins (BR-82, fix round 1): the app loads these files by path when the plugin
    # is used, and they import the shared controls of components_m3
    PLUGIN_FILES = {
        'trustedcoin': ['ChooseSeed.qml', 'Disclaimer.qml', 'KeepDisable.qml', 'ShowConfirmOTP.qml', 'Terms.qml'],
        'psbt_nostr': ['PsbtReceiveDialog.qml', 'main.qml'],
    }

    def test_every_plugin_file_compiles(self):
        for plugin, files in self.PLUGIN_FILES.items():
            out = _qml_subprocess(_COMPILE_SCRIPT, os.path.join(ROOT, 'electrum', 'plugins', plugin, 'qml_m3'))
            self.assertEqual(files, sorted(out['files']))
            for name, status in out['files'].items():
                with self.subTest(plugin=plugin, name=name):
                    self.assertEqual(['Ready'], status)


_FIELD_SCRIPT = r'''
import atexit, json, os, shutil, sys, tempfile
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication(sys.argv[:1])
from electrum import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
base = tempfile.mkdtemp(prefix='electrum-unittest-phone-fixes-')
atexit.register(shutil.rmtree, base, True)
out = []
for i, (dp, sats) in enumerate(json.loads(sys.argv[1])):
    config = SimpleConfig({'electrum_path': os.path.join(base, str(i))})
    config.set_key('decimal_point', dp, save=True)
    QEConfig.instance = None
    qeconfig = QEConfig(config)
    engine = QQmlEngine()
    engine.rootContext().setContextProperty('Config', qeconfig)
    c = QQmlComponent(engine)
    c.setData(("import QtQuick\nimport QtQuick.Controls\nTextField {\n"
               "    validator: RegularExpressionValidator { regularExpression: Config.btcAmountRegex }\n"
               "    text: Config.formatSatsForEditing(%d)\n}\n" % sats).encode(), QUrl())
    obj = c.create()
    if obj is None:
        print('JSON ' + json.dumps({'error': c.errorString()}))
        sys.exit(0)
    out.append([dp, sats, obj.property('text'), obj.property('acceptableInput')])
print('JSON ' + json.dumps({'rows': out}))
'''


class TestEditingTextInARealField(unittest.TestCase):  # C8 in QML, review B gap 3
    """A real QML TextField with the validator of the amount fields (M3AmountField: RegularExpressionValidator over
    Config.btcAmountRegex) and the editing text the dialogs put into it (Config.formatSatsForEditing): at dp 0 the
    text has no trailing point and the field accepts it (acceptableInput); mBTC as before (plan v2 C8)."""

    def test_the_field_accepts_its_own_editing_text(self):
        out = _qml_subprocess(_FIELD_SCRIPT, json.dumps([[0, 123456], [5, 123456], [5, 100000]]))
        self.assertNotIn('error', out)
        self.assertEqual([[0, 123456, '123456', True], [5, 123456, '1.23456', True], [5, 100000, '1.', True]],
                         out['rows'])


_SAT_FIELD_SCRIPT = r"""
import atexit, json, os, shutil, sys, tempfile
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication(sys.argv[:1])
from electrum import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
base = tempfile.mkdtemp(prefix='electrum-unittest-phone-fixes-sat-')
atexit.register(shutil.rmtree, base, True)
config = SimpleConfig({'electrum_path': base})
config.set_key('decimal_point', 0, save=True)
QEConfig.instance = None
qeconfig = QEConfig(config)
out = []
for text in json.loads(sys.argv[1]):
    engine = QQmlEngine()
    engine.rootContext().setContextProperty('Config', qeconfig)
    c = QQmlComponent(engine)
    c.setData(("import QtQuick\nimport QtQuick.Controls\nTextField {\n"
               "    validator: RegularExpressionValidator { regularExpression: Config.satFieldRegex }\n"
               "    text: %s\n}\n" % json.dumps(text)).encode(), QUrl())
    obj = c.create()
    if obj is None:
        print('JSON ' + json.dumps({'error': c.errorString()}))
        sys.exit(0)
    out.append([text, obj.property('text'), obj.property('acceptableInput')])
print('JSON ' + json.dumps({'rows': out}))
"""


class TestEditingTextInTheSatField(unittest.TestCase):
    """BR-618 (track amount-btc, plan v2 N9): the validator of the sat field (Config.satFieldRegex, M3AmountField in
    sat) over the texts the app writes into it — the editing text of an amount (Config.formatSatsForEditing: digits),
    the shown groups, an msat amount of the app (kept as text; acceptable up to 8 digits before the point, so Return
    gives editingFinished; one of 9 digits is kept but not acceptable — no editingFinished on Return, nothing else
    changes) — on the base's language (en: the point)"""

    def test_the_field_keeps_the_apps_texts(self):
        texts = ['123456', '1 234 567', '1234567.891', '100000000.123']
        out = _qml_subprocess(_SAT_FIELD_SCRIPT, json.dumps(texts))
        self.assertNotIn('error', out)
        self.assertEqual([['123456', '123456', True], ['1 234 567', '1 234 567', True],
                          ['1234567.891', '1234567.891', True], ['100000000.123', '100000000.123', False]],
                         out['rows'])


class TestPhoneFixesLinters(unittest.TestCase):
    """linter: reads product sources as text (QML, the buildozer spec)."""

    def test_open_channel_buttons_and_notes(self):  # C5b
        tab = _read('electrum', 'gui', 'qml', 'components_m3', 'ChannelsTab.qml')
        self.assertIn('enabled: root._lightning && Daemon.currentWallet.canHaveLightning\n', tab)
        self.assertNotIn('confirmedBalance', tab[tab.index('id: channelButton'):tab.index("'Open Channel')")])
        self.assertIn('Daemon.currentWallet.channelFundingNote', tab)
        details = _read('electrum', 'gui', 'qml', 'components_m3', 'BalanceDetailsPage.qml')
        button = details[details.index('id: channelButton'):details.index("iconName: 'bolt'")]
        self.assertNotIn('enabled:', button)
        self.assertIn('text: Daemon.currentWallet.channelFundingNote', details)
        dlg = _read('electrum', 'gui', 'qml', 'components_m3', 'OpenChannelDialog.qml')
        # BR-39: not while Connect runs; track node-address (BR-372): the funds rule of Max, channelopener.canFund
        self.assertIn('enabled: channelopener.valid && channelopener.canFund && !channelopener.connecting\n', dlg)
        # the note's box is a direct child of the outer ColumnLayout (8 spaces), after the scrolled Flickable, before
        # the bar (track light-batch, BR-61: the note scrolls inside a box of its own when it is taller than its share)
        note = dlg.index('\n        Flickable {\n            id: fundingNoteBox\n')
        self.assertLess(dlg.index('\n        Flickable {\n            id: flickable\n'), note)
        self.assertLess(note, dlg.index('\n        TxDialogButtonBar {\n'))
        block = dlg[note:dlg.index('\n        }\n', note)]
        self.assertIn('channelopener.fundingNote', block)  # track node-address (BR-372): the button's own rule
        self.assertIn('Layout.maximumWidth: m3.maxContentWidth', block)
        self.assertIn('Layout.alignment: Qt.AlignHCenter', block)
        self.assertIn("\n            visible: fundingNote.text !== '' && !root._searching\n", block)
        self.assertEqual(1, block.count('M3InfoText {'))
        for name, text in (('ChannelsTab', tab), ('BalanceDetailsPage', details), ('OpenChannelDialog', dlg)):
            # exactly one note block per file, else (a '}' inside the block) the check below would run on nothing
            # track node-address (BR-372): the dialog's note is channelopener.fundingNote
            note_name = r'channelopener\.fundingNote' if name == 'OpenChannelDialog' else 'channelFundingNote'
            matches = list(re.finditer(r'M3InfoText \{[^}]*' + note_name + r'[^}]*\}', text))
            self.assertEqual(1, len(matches), name)
            self.assertIn('textFormat: Text.PlainText', matches[0].group(0), name)
            # shown exactly while there is a reason (the fixer's own mutation of round 1: the inverse hid the reason
            # and left an empty box above an enabled button, and no cell saw it); in the dialog it also steps aside
            # while the node search is typed into (track keyboard-fields, BR-44, brief acceptance 1)
            # (in the dialog the visibility is the note box's, checked above)
            if name != 'OpenChannelDialog':
                self.assertIn("\n visible: text !== ''\n",
                              '\n'.join(' ' + x.strip() for x in matches[0].group(0).split('\n')) + '\n', name)

    def test_no_battery_question_in_material3(self):  # C6
        # every QML file of components_m3, its subdirectories included (wizard/, controls/: the owner saw the question
        # while creating a wallet)
        files = {}
        for dirpath, dirnames, filenames in os.walk(M3):
            dirnames.sort()
            for name in sorted(filenames):
                if name.endswith('.qml'):
                    with open(os.path.join(dirpath, name), encoding='utf-8') as f:
                        files[os.path.relpath(os.path.join(dirpath, name), M3).replace(os.sep, '/')] = f.read()
        self.assertIn('wizard/WCCreateSeed.qml', files)
        self.assertIn('controls/M3InfoText.qml', files)
        for name, text in files.items():
            with self.subTest(name=name):
                self.assertNotIn('askUnrestrictedBackground', text)
                self.assertNotIn('gossipBackgroundSyncBatteryAsked', text)
        settings = files['SettingsTab.qml']
        self.assertIn("qsTranslate('Preferences', 'Usually not needed. If the background map updates stop arriving even "
                      "on Wi-Fi, let Platurum run in the background without battery restrictions.')", settings)
        # the one request to the OS in components_m3/**: the onClicked of Settings' "Allow" button
        calls = [name for name, text in files.items() for _m in re.finditer('requestUnrestrictedBackground', text)]
        self.assertEqual(['SettingsTab.qml'], calls)
        buttons = [m.group(0) for m in re.finditer(r'^( *)M3Button \{.*?\n\1\}', settings, re.M | re.S)
                   if 'requestUnrestrictedBackground' in m.group(0)]
        self.assertEqual(1, len(buttons))
        self.assertIn('\nonClicked: Network.requestUnrestrictedBackground()\n',
                      '\n'.join(x.strip() for x in buttons[0].split('\n')) + '\n')
        self.assertIn("text: qsTranslate('Preferences', 'Allow')", buttons[0])

    def test_the_permission_is_declared(self):  # C7
        spec = _read('contrib', 'android', 'buildozer_qml.spec')
        line = [x for x in spec.split('\n') if x.startswith('android.permissions = ')]
        self.assertEqual(1, len(line))
        self.assertIn('REQUEST_IGNORE_BATTERY_OPTIMIZATIONS', [p.strip() for p in line[0].split('=', 1)[1].split(',')])
