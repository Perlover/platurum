"""Plural forms on the QML path (track i18n-core, BR-23).

C4 (behaviour): Qt's numerus call qsTranslate(ctx, singular, plural, n).arg(n) / qsTr(singular, plural, n), evaluated in
   a QJSEngine with the app's translator (ElectrumTranslator) installed, against the committed ru_RU catalog compiled by
   the shipped compiler, against an Electrum-only legacy entry, and in English without a catalog; a call with a
   context falls back to the entry without one; qsTr in a QML file takes the file's name as its context.
C9q (behaviour): the converted gui/qml Python sites in Russian.
C4f (behaviour, round 1 of track translations, review B-F4): the shipped catalogs of the languages with more than two
   forms give the right form for 1, 2, 5, 21 through the app's translator.
C4t (behaviour, round 1, review B-F1): the real TxIoSection.qml, created in a QML engine with the app's translator over
   the shipped ru_RU catalog, shows its headings translated.
C4l (linter — reads NetworkPage.qml / M3AddressDelegate.qml as text): their converted count lines, cut out and evaluated
   with the translator.
C7 (linter — reads product source as text): every numerus call in the shipped QML passes the count as its last argument
   and gives the same expression to .arg() (or, for a text without a marker, is preceded by that expression and a
   space); the converted files keep no single-form call of an old count string.
Expected values are literals written by hand.
"""

import json
import os
import re
import subprocess
import sys
import types
import unittest

from PyQt6.QtCore import QCoreApplication

from electrum import i18n

from .qt_util import create_qcoreapplication
from ..i18n_fixtures import ROOT, LoaderStateMixin, AR_PLURAL

M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')


class TranslatorMixin(LoaderStateMixin):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def setUp(self):
        super().setUp()
        from PyQt6.QtQml import QJSEngine
        from electrum.gui.common_qt.i18n import ElectrumTranslator
        self.translator = ElectrumTranslator()
        self.assertTrue(QCoreApplication.installTranslator(self.translator))
        self.addCleanup(QCoreApplication.removeTranslator, self.translator)
        self.engine = QJSEngine()
        self.engine.installExtensions(QJSEngine.Extension.TranslationExtension)

    def js(self, expr):
        v = self.engine.evaluate(expr)
        self.assertFalse(v.isError(), v.toString())
        return v.toString()


class TestQmlPlural(TranslatorMixin):  # C4

    def test_russian_numerus_call(self):
        self.install_shipped_fork('ru_RU')
        got = [self.js(f"qsTranslate('NetworkOverview', '%1 peer', '%1 peers', {n}).arg({n})") for n in (1, 2, 5, 11, 21)]
        self.assertEqual(['1 узел на связи', '2 узла на связи', '5 узлов на связи', '11 узлов на связи', '21 узел на связи'],
                         got)

    def test_russian_channel_window_counts(self):  # track translations, D10 (BR-23): acceptance 3
        self.install_shipped_fork('ru_RU')
        got = [self.js(f"qsTranslate('OpenChannelDialog', '%1 channel', '%1 channels', {n}).arg({n})")
               for n in (1, 2, 5, 11, 21)]
        self.assertEqual(['1 канал', '2 канала', '5 каналов', '11 каналов', '21 канал'], got)
        got = [self.js(f"qsTranslate('OpenChannelDialog', 'This channel will be usable after %1 confirmation', "
                       f"'This channel will be usable after %1 confirmations', {n}).arg({n})") for n in (1, 2, 5)]
        self.assertEqual(['Этим каналом можно будет пользоваться после 1 подтверждения',
                          'Этим каналом можно будет пользоваться после 2 подтверждений',
                          'Этим каналом можно будет пользоваться после 5 подтверждений'], got)
        got = [self.js(f"qsTranslate('Channels', 'You have %1 open channel', 'You have %1 open channels', {n}).arg({n})")
               for n in (1, 2, 5)]
        self.assertEqual(['У вас 1 открытый канал', 'У вас 2 открытых канала', 'У вас 5 открытых каналов'], got)

    def test_forms_of_eight_languages_from_the_shipped_catalogs(self):  # round 1, review B-F4
        """the forms the shipped catalogs give for 1, 2, 5, 21 in the languages with more than two forms (ar: six),
        through the app's translator; each row written by hand from the language's grammar"""
        want = {
            'uk_UA': ['1 канал', '2 канали', '5 каналів', '21 канал'],
            'pl_PL': ['1 kanał', '2 kanały', '5 kanałów', '21 kanałów'],
            'cs_CZ': ['1 kanál', '2 kanály', '5 kanálů', '21 kanálů'],
            'sk_SK': ['1 kanál', '2 kanály', '5 kanálov', '21 kanálov'],
            'sl_SI': ['1 kanal', '2 kanala', '5 kanalov', '21 kanalov'],
            'lv_LV': ['1 kanāls', '2 kanāli', '5 kanāli', '21 kanāls'],
            'ro_RO': ['1 canal', '2 canale', '5 canale', '21 de canale'],
            'ar_SA': ['1 قناة', '2 قناتان', '5 قنوات', '21 قناةً'],  # dual for 2, plural 3-10, accusative 11-99
        }
        for lang, forms in want.items():
            with self.subTest(lang=lang):
                self.install_shipped_fork(lang)
                got = [self.js(f"qsTranslate('OpenChannelDialog', '%1 channel', '%1 channels', {n}).arg({n})")
                       for n in (1, 2, 5, 21)]
                self.assertEqual(forms, got)

    def test_russian_node_rows_of_the_open_channel_window(self):  # D10: the dialog's own _nodeDetails, in Russian
        """linter (takes _nodeDetails out of OpenChannelDialog.qml as text) + behaviour of the app's translator"""
        self.install_shipped_fork('ru_RU')
        with open(os.path.join(M3, 'OpenChannelDialog.qml'), encoding='utf-8') as f:
            src = f.read()
        start = src.index('    function _nodeDetails(node) {')
        end = src.index('\n    }\n', start) + len('\n    }\n')
        fn = self.engine.evaluate('(function () {\n' + src[start:end] + '\nreturn _nodeDetails; })()')
        self.assertTrue(fn.isCallable(), fn.toString())
        got = [fn.call([self.engine.toScriptValue(dict(nodeIdPrefix='03ab', channels=n, channelOpen=False,
                                                       otherDevice=False))]).toString() for n in (1, 2, 5)]
        self.assertEqual(['03ab… · 1 канал', '03ab… · 2 канала', '03ab… · 5 каналов'], got)

    def test_russian_numerus_call_under_the_history_delegate_context(self):
        self.install_shipped_fork('ru_RU')
        # qsTr outside a QML file has no file context; the M3HistoryDelegate entry is reached with qsTranslate
        self.assertEqual('3 подтв.', self.js("qsTranslate('M3HistoryDelegate', '%1 conf.', '%1 conf.', 3).arg(3)"))

    def test_qsTr_in_a_qml_file_takes_the_file_name_as_context(self):  # B6
        from PyQt6.QtCore import QUrl
        from PyQt6.QtQml import QQmlEngine, QQmlComponent
        self.install_shipped_fork('ru_RU')
        got = []
        for name in ('M3HistoryDelegate', 'SomeOtherDelegate'):
            path = os.path.join(self.tmp, f'{name}.qml')
            with open(path, 'w', encoding='utf-8') as f:
                f.write("import QtQml\nQtObject { property string t: qsTr('%1 conf.', '%1 conf.', 3).arg(3) }\n")
            engine = QQmlEngine()
            comp = QQmlComponent(engine, QUrl.fromLocalFile(path))
            obj = comp.create()
            self.assertIsNotNone(obj, comp.errorString())
            got.append(obj.property('t'))
        self.assertEqual(['3 подтв.', '3 conf.'], got)

    def test_call_with_a_context_falls_back_to_a_plain_entry(self):  # F3/B1
        self.install('de_DE', electrum=[dict(id='Send', str='Senden')], plural_forms='nplurals=2; plural=(n != 1);')
        self.assertEqual('Senden', self.js("qsTranslate('WalletMainView', 'Send')"))

    def test_address_delegate_count_word(self):  # F1: the shape of M3AddressDelegate.qml's count, in Russian
        self.install_shipped_fork('ru_RU')
        got = [self.js(f"{n} + ' ' + qsTranslate('AddressDelegate', 'tx', 'tx', {n})") for n in (1, 2, 5, 12, 21)]
        self.assertEqual(['1 транзакция', '2 транзакции', '5 транзакций', '12 транзакций', '21 транзакция'], got)

    def _live_line(self, file_rel, needle, end):
        with open(os.path.join(M3, file_rel), encoding='utf-8') as f:
            src = f.read()
        start = src.index(needle)
        return src[start:src.index(end, start)]

    def test_live_address_delegate_line(self):
        """linter (reads M3AddressDelegate.qml as text): its count expression, evaluated with a stand-in model —
        Russian forms from the committed catalog; an Electrum-only one-form translation of the old text is still
        found (legacy step, es: today's text); English without a catalog"""
        line = self._live_line('controls/M3AddressDelegate.qml', "model.numtx + ' ' + qsTranslate('AddressDelegate'", '\n')

        def run(n):
            self.engine.globalObject().setProperty('model', self.engine.toScriptValue({'numtx': n}))
            return self.js(line)
        self.install_shipped_fork('ru_RU')
        self.assertEqual(['1 транзакция', '3 транзакции', '5 транзакций', '11 транзакций', '21 транзакция'],
                         [run(n) for n in (1, 3, 5, 11, 21)])
        self.install('es_ES', electrum=[dict(ctx='AddressDelegate|', id='tx', str='transacción')],
                     plural_forms='nplurals=2; plural=(n != 1);')
        self.assertEqual('5 transacción', run(5))
        i18n.set_language('en_UK')
        self.assertEqual(['1 tx', '5 tx'], [run(n) for n in (1, 5)])

    def test_english_without_a_catalog(self):
        i18n.set_language('en_UK')
        got = [self.js(f"qsTranslate('NetworkOverview', '%1 channel', '%1 channels', {n}).arg({n})") for n in (1, 2, 0)]
        self.assertEqual(['1 channel', '2 channels', '0 channels'], got)

    def test_legacy_electrum_translation_under_the_context(self):  # E2
        self.install('de_DE', electrum=[dict(ctx='NetworkOverview|', id='%1 peers', str='%1 Peers')],
                     plural_forms='nplurals=2; plural=(n != 1);')
        self.assertEqual('5 Peers', self.js("qsTranslate('NetworkOverview', '%1 peer', '%1 peers', 5).arg(5)"))

    def test_call_without_a_count_is_a_plain_lookup(self):
        self.install_shipped_fork('ru_RU')
        self.assertEqual('5 peers', self.js("qsTranslate('NetworkOverview', '%1 peers').arg(5)"))

    def test_live_network_page_lines(self):
        """linter (reads NetworkPage.qml as text): its converted gossip lines, evaluated with a stand-in Network"""
        self.install_shipped_fork('ru_RU')
        with open(os.path.join(M3, 'NetworkPage.qml'), encoding='utf-8') as f:
            src = f.read()
        start = src.index("qsTranslate('NetworkOverview', '%1 peer'")
        end = src.index('\n                    ])', start)
        lines = src[start:end]
        self.engine.globalObject().setProperty('Network', self.engine.toScriptValue(
            {'gossipInfo': {'peers': 21, 'unknown_channels': 3, 'db_nodes': 12, 'db_channels': 1}}))
        got = self.js('[' + lines + '].join("|")')
        self.assertEqual('21 узел на связи|3 канала ждут загрузки|12 узлов, 1 канал', got)

    def test_live_network_page_separator_is_translated(self):  # F6
        """linter (reads NetworkPage.qml as text): the separator of nodes and channels is a translatable '%1, %2'
        (ar: the Arabic comma); the other lines have no ar entry here, so they are English by n == 1"""
        self.install('ar_SA', fork=[dict(ctx='NetworkOverview|', id='%1, %2', str='%1، %2')], plural_forms=AR_PLURAL)
        lines = self._live_line('NetworkPage.qml', "qsTranslate('NetworkOverview', '%1 peer'", '\n                    ])')
        self.engine.globalObject().setProperty('Network', self.engine.toScriptValue(
            {'gossipInfo': {'peers': 21, 'unknown_channels': 3, 'db_nodes': 12, 'db_channels': 1}}))
        self.assertEqual('21 peers|3 channels to fetch|12 nodes، 1 channel', self.js('[' + lines + '].join("|")'))


_TXIO_SCRIPT = r'''
import importlib.util, json, os, sys, tempfile
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QObject, QUrl, QMetaObject, Qt, Q_RETURN_ARG, pyqtProperty
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

class Dummy(QObject):  # M3Theme imports org.electrum
    pass

class Config(QObject):
    @pyqtProperty(str, constant=True)
    def m3Theme(self):
        return 'light'

app = QGuiApplication(sys.argv[:1])
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
from electrum import i18n
from electrum.gui.common_qt.i18n import ElectrumTranslator
spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
lang, m3dir = sys.argv[1], sys.argv[2]
tmp = tempfile.mkdtemp(prefix='txio-')
fork, empty = os.path.join(tmp, 'fork'), os.path.join(tmp, 'empty')
os.makedirs(empty)
tool.compile_po(os.path.join('contrib', 'platurum', 'locale', 'po', f'{lang}.po'),
                os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty  # the shipped fork catalog alone
i18n.set_language(lang)
translator = ElectrumTranslator()
engine = QQmlEngine()
config = Config()
engine.rootContext().setContextProperty('Config', config)
engine.rootContext().setContextProperty('FixedFont', 'monospace')
qml = ('import QtQuick\nimport QtQuick.Window\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + 'Window {\n width: 400\n height: 600\n property QtObject m3: M3Theme {}\n'
       + ' TxIoSection { id: io; width: 380; context: "ConfirmTxDialog"; inputs: [{}, {}]; outputs: [{}, {}, {}, {}, {}] }\n'
       + ' function headlines() { var out = []; for (var i = 0; i < io.children.length; i++)'
       + ' if (io.children[i].headline !== undefined) out.push(io.children[i].headline); return out }\n}\n')
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
# installed after the compile: the QML type loader's thread calls the translator, and a Python translator called from
# there while setData() holds the interpreter would deadlock; the headings are translated when they are created
app.installTranslator(translator)
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)
got = QMetaObject.invokeMethod(w, 'headlines', Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'))
got = got.toVariant() if hasattr(got, 'toVariant') else got
print('JSON ' + json.dumps({'headlines': got}, ensure_ascii=False))
'''


class TestTxIoSectionHeadings(unittest.TestCase):  # round 1, review B-F1 / A-6
    """The real TxIoSection.qml (the inputs / outputs of the send confirmation, the transaction details, bump fee,
    CPFP, cancel), created in a QML engine with the app's translator over the shipped catalog: its headings come
    translated whatever context the caller passes (a variable context used to keep them out of the catalog)."""

    def _headlines(self, lang):
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _TXIO_SCRIPT, lang, M3], capture_output=True, text=True,
                              env=env, cwd=ROOT, timeout=180)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if proc.returncode != 0 or not lines:
            raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-2000:]}')
        return json.loads(lines[-1][5:])

    def test_russian_headings(self):
        self.assertEqual({'headlines': ['Входы (2)', 'Выходы (5)']}, self._headlines('ru_RU'))


class TestQmlPythonSitesInRussian(LoaderStateMixin):  # C9q

    def test_trampoline_warning(self):
        from electrum.gui.qml.qewallet import QEWallet
        self.install_shipped_fork('ru_RU')

        def warning(n_bad):
            chans = {i: types.SimpleNamespace(node_id=b'x%d' % i, is_closed=lambda: False) for i in range(n_bad)}
            lnworker = types.SimpleNamespace(channels=chans, is_trampoline_peer=lambda node_id: False)
            return QEWallet.trampolineOnWarning(types.SimpleNamespace(wallet=types.SimpleNamespace(lnworker=lnworker)))
        self.assertTrue(warning(1).startswith('1 канал этого кошелька открыт с узлом, который не является '
                                              'трамплинным.'), warning(1))
        self.assertTrue(warning(3).startswith('3 канала этого кошелька открыты с узлами'), warning(3))
        self.assertTrue(warning(5).startswith('5 каналов этого кошелька открыты с узлами'), warning(5))

    def test_force_close_backup_message(self):
        from electrum.gui.qml.qechanneldetails import QEChannelDetails
        self.install_shipped_fork('ru_RU')
        msg = QEChannelDetails.messageForceCloseBackup.fget(types.SimpleNamespace(toSelfDelay=144))
        self.assertTrue(msg.startswith('Если вы принудительно закроете этот канал, ваши средства в нём будут '
                                       'недоступны в течение 144 блоков.'), msg)
        msg = QEChannelDetails.messageForceCloseBackup.fget(types.SimpleNamespace(toSelfDelay=1001))
        self.assertTrue(msg.startswith('Если вы принудительно закроете этот канал, ваши средства в нём будут '
                                       'недоступны в течение 1001 блока.'), msg)


def _balanced_args(s, i):
    """s[i] == '(' -> ([argument texts], index after ')'); strings and nested brackets respected"""
    depth, args, cur, j = 0, [], '', i
    while j < len(s):
        c = s[j]
        if c in '"\'':
            k = j + 1
            while s[k] != c:
                k += 2 if s[k] == '\\' else 1
            cur += s[j:k + 1]
            j = k + 1
            continue
        if c in '([{':
            depth += 1
            if depth > 1:
                cur += c
        elif c in ')]}':
            depth -= 1
            if depth == 0:
                args.append(cur.strip())
                return args, j + 1
            cur += c
        elif c == ',' and depth == 1:
            args.append(cur.strip())
            cur = ''
        else:
            cur += c
        j += 1
    raise ValueError('unbalanced')


def numerus_calls(root_dirs):
    """(file, line, call args, .arg() argument or None, the source just before the call) of every qsTr/qsTranslate
    call with a count argument"""
    out = []
    for d in root_dirs:
        for dirpath, _dirs, files in os.walk(d):
            for name in sorted(files):
                if not name.endswith('.qml'):
                    continue
                path = os.path.join(dirpath, name)
                with open(path, encoding='utf-8') as f:
                    src = f.read()
                for m in re.finditer(r'(?<![\w.])(qsTr|qsTranslate)\s*\(', src):
                    args, end = _balanced_args(src, m.end() - 1)
                    if len(args) != (3 if m.group(1) == 'qsTr' else 4):
                        continue
                    arg = None
                    if src.startswith('.arg(', end):
                        arg = _balanced_args(src, end + 4)[0]
                        arg = arg[0] if len(arg) == 1 else arg
                    out.append((os.path.relpath(path, ROOT), src.count('\n', 0, m.start()) + 1, args, arg,
                                src[max(0, m.start() - 120):m.start()]))
    return out


class TestCountCallsLinter(unittest.TestCase):  # C7 (linter)

    def test_every_numerus_call_passes_its_count_to_arg(self):
        """linter (reads the shipped QML as text)"""
        plugins = os.path.join(ROOT, 'electrum', 'plugins')
        dirs = [M3] + [os.path.join(plugins, p, 'qml_m3') for p in sorted(os.listdir(plugins))
                       if os.path.isdir(os.path.join(plugins, p, 'qml_m3'))]
        calls = numerus_calls(dirs)
        print(f'C7: numerus calls in shipped QML: {len(calls)}')
        # + 2 of ExplainMoneySheet.qml (BR-156); + 2 more there (BR-164, explain-next expected-red 3: the sheet 'pay')
        self.assertEqual(18, len(calls))
        for rel, line, args, arg, before in calls:
            with self.subTest(at=f'{rel}:{line}'):
                if any(re.search(r'%L?[1-9n]', t) for t in args[-3:-1]):
                    self.assertEqual(args[-1], arg)  # the count fills the text's marker
                else:  # no marker: the count is shown just before the word, `<count> + ' ' + qsTranslate(...)`
                    m = re.search(r'([\w.\[\]]+)\s*\+\s*([\'"]) \2\s*\+\s*$', before)
                    self.assertEqual((args[-1], None), (m.group(1) if m else None, arg))

    OLD_SINGLE_FORM = {
        'electrum/gui/qml/components_m3/NetworkPage.qml': ["'%1 peers')", "'%1 channels to fetch')", "'%1 nodes, %2 channels'"],
        'electrum/gui/qml/components_m3/TxDetailsPage.qml': ["broadcast after %1 blocks.')", "next %1 blocks.')"],
        'electrum/gui/qml/components_m3/CloseChannelDialog.qml': ["because of CSV delays')"],
        'electrum/gui/qml/components_m3/LnurlPayDialog.qml': ["'%1 characters remaining')"],
        'electrum/gui/qml/components_m3/wizard/WCCreateSeed.qml': ["(order is important).')"],
        'electrum/gui/qml/components_m3/controls/M3HistoryDelegate.qml': ["qsTr('%1 conf.')"],
        'electrum/gui/qml/components_m3/controls/M3AddressDelegate.qml': ["qsTranslate('AddressDelegate', 'tx')"],
        'electrum/gui/qml/components_m3/OpenChannelDialog.qml': ["'1 channel')", "'%1 channels')",
                                                                "after %1 confirmations')"],
        'electrum/gui/qml/components_m3/ChannelsTab.qml': ["'You have %1 open channels')"],
        'electrum/gui/qml/qewallet.py': ["_('1 channel of this wallet", "_('{} channels of this wallet"],
        'electrum/gui/qml/qechanneldetails.py': ["_('If you force-close this channel"],
        'electrum/gui/qml/qetxdetails.py': ['_("Are you sure you want to remove this transaction and {}'],
        'electrum/wallet.py': ['_("{} confirmations")', "_('in {} blocks')", "_('{} new transactions"],
        'electrum/util.py': ['_("{} seconds")', '_("about {} minutes")', '_("about {} hours")', '_("about {} days")',
                             '_("about {} months")', '_("over {} years")'],
        'electrum/fee_policy.py': ["_('Within {} blocks')"],
        'electrum/network.py': ['_("Connected to {0} node'],
        'electrum/gui/messages.py': ['_("After the funding transaction is mined'],
    }

    def test_converted_files_keep_no_single_form_count_call(self):
        """linter (reads the converted product files as text)"""
        for rel, needles in self.OLD_SINGLE_FORM.items():
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                src = f.read()
            for needle in needles:
                with self.subTest(file=rel, old=needle):
                    self.assertNotIn(needle, src)
