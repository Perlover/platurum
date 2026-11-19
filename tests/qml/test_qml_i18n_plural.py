"""Plural forms on the QML path (track i18n-core, BR-23).

C4 (behaviour): Qt's numerus call qsTranslate(ctx, singular, plural, n).arg(n) / qsTr(singular, plural, n), evaluated in
   a QJSEngine with the app's translator (ElectrumTranslator) installed, against the committed ru_RU catalog compiled by
   the shipped compiler, against an Electrum-only legacy entry, and in English without a catalog. Also the converted
   expressions taken from the live QML files.
C9q (behaviour): the converted gui/qml Python sites in Russian.
C4l (linter — reads NetworkPage.qml as text): its converted gossip lines, cut out and evaluated with the translator.
C7 (linter — reads product source as text): every numerus call in the shipped QML passes the count as its last argument
   and gives the same expression to .arg(); the converted files keep no single-form call of an old count string.
Expected values are literals written by hand.
"""

import os
import re
import types
import unittest

from PyQt6.QtCore import QCoreApplication

from electrum import i18n

from .qt_util import create_qcoreapplication
from ..i18n_fixtures import ROOT, LoaderStateMixin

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
        self.assertEqual(['1 пир', '2 пира', '5 пиров', '11 пиров', '21 пир'], got)

    def test_russian_qsTr_uses_the_file_context(self):
        self.install_shipped_fork('ru_RU')
        # qsTr outside a QML file has no file context; the M3HistoryDelegate entry is reached with qsTranslate
        self.assertEqual('3 подтв.', self.js("qsTranslate('M3HistoryDelegate', '%1 conf.', '%1 conf.', 3).arg(3)"))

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
        self.assertEqual('21 пир|3 канала ждут загрузки|12 узлов, 1 канал', got)


class TestQmlPythonSitesInRussian(LoaderStateMixin):  # C9q

    def test_trampoline_warning(self):
        from electrum.gui.qml.qewallet import QEWallet
        self.install_shipped_fork('ru_RU')

        def warning(n_bad):
            chans = {i: types.SimpleNamespace(node_id=b'x%d' % i, is_closed=lambda: False) for i in range(n_bad)}
            lnworker = types.SimpleNamespace(channels=chans, is_trampoline_peer=lambda node_id: False)
            return QEWallet.trampolineOnWarning(types.SimpleNamespace(wallet=types.SimpleNamespace(lnworker=lnworker)))
        self.assertTrue(warning(1).startswith('1 канал этого кошелька открыт с узлом, который не является '
                                              'trampoline-узлом.'), warning(1))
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
    """(file, line, call args, .arg() argument or None) of every qsTr/qsTranslate call with a count argument"""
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
                    out.append((os.path.relpath(path, ROOT), src.count('\n', 0, m.start()) + 1, args, arg))
    return out


class TestCountCallsLinter(unittest.TestCase):  # C7 (linter)

    def test_every_numerus_call_passes_its_count_to_arg(self):
        plugins = os.path.join(ROOT, 'electrum', 'plugins')
        dirs = [M3] + [os.path.join(plugins, p, 'qml_m3') for p in sorted(os.listdir(plugins))
                       if os.path.isdir(os.path.join(plugins, p, 'qml_m3'))]
        calls = numerus_calls(dirs)
        print(f'C7: numerus calls in shipped QML: {len(calls)}')
        self.assertEqual(10, len(calls))
        for rel, line, args, arg in calls:
            with self.subTest(at=f'{rel}:{line}'):
                self.assertEqual(args[-1], arg)

    OLD_SINGLE_FORM = {
        'electrum/gui/qml/components_m3/NetworkPage.qml': ["'%1 peers')", "'%1 channels to fetch')", "'%1 nodes, %2 channels'"],
        'electrum/gui/qml/components_m3/TxDetailsPage.qml': ["broadcast after %1 blocks.')", "next %1 blocks.')"],
        'electrum/gui/qml/components_m3/CloseChannelDialog.qml': ["because of CSV delays')"],
        'electrum/gui/qml/components_m3/LnurlPayDialog.qml': ["'%1 characters remaining')"],
        'electrum/gui/qml/components_m3/wizard/WCCreateSeed.qml': ["(order is important).')"],
        'electrum/gui/qml/components_m3/controls/M3HistoryDelegate.qml': ["qsTr('%1 conf.')"],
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
        for rel, needles in self.OLD_SINGLE_FORM.items():
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                src = f.read()
            for needle in needles:
                with self.subTest(file=rel, old=needle):
                    self.assertNotIn(needle, src)
