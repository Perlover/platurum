"""The fork's translation catalog (track i18n-core, BR-51 + BR-23), through the REAL loader electrum/i18n.py and the
SHIPPED compiler/extractor contrib/platurum/locale/i18n_tool.py.

C1 overlay: the fork's catalog wins, Electrum's is the fallback, English last; key-form order; a refused fork entry
   falls to Electrum's; an English-identical fork entry pins English; a broken fork catalog never stops the app.
C2 compiler: fuzzy, obsolete, empty and partial plural entries never reach the .mo.
C3 plural forms on the Python path: ru from the committed ru_RU.po, ar six forms, English without a catalog, the
   legacy one-form lookup (also under a QML context), the single-n relaxation.
C6 validator: every committed fork catalog is clean (linter); synthetic offenders are reported.
C8 extractor and merge on a fixture tree; slices.
C9 the converted Python call sites in Russian (behaviour).
C10 (linter) the shipped extractor over the live tree yields exactly the committed template; every language file
    has every template entry.
C11 the Plural-Forms table covers exactly the selectable languages, and each formula is what the runtime parses.
Expected values are literals written by hand.
"""

import datetime
import importlib
import os
import tempfile
import types
import unittest
import gettext

from electrum import i18n
from electrum.i18n import _, ngettext

from .i18n_fixtures import TOOL, ROOT, LoaderStateMixin, po_text, AR_PLURAL, RU_PLURAL

RULES = TOOL.load_rules(ROOT)


class TestOverlay(LoaderStateMixin):  # C1

    def test_fork_wins_over_electrum(self):
        self.install(fork=[dict(id='Send', str='ФОРК')], electrum=[dict(id='Send', str='ЭЛЕКТРУМ')])
        self.assertEqual('ФОРК', _('Send'))

    def test_electrum_when_the_fork_lacks_it(self):
        self.install(fork=[dict(id='Other', str='Другое')], electrum=[dict(id='Send', str='Отправить')])
        self.assertEqual('Отправить', _('Send'))

    def test_electrum_when_there_is_no_fork_file(self):
        self.install(fork=None, electrum=[dict(id='Send', str='Отправить')])
        self.assertEqual('Отправить', _('Send'))

    def test_english_when_neither_has_it(self):
        self.install(fork=[dict(id='Send', str='ФОРК')], electrum=[dict(id='Send', str='ЭЛЕКТРУМ')])
        self.assertEqual('Receive', _('Receive'))

    def test_english_identical_fork_entry_pins_english(self):  # E1
        self.install(fork=[dict(id='The recipient will receive {} less.', str='The recipient will receive {} less.')],
                     electrum=[dict(id='The recipient will receive {} less.', str='Penerima akan mendapatkan kurang dari {}')])
        self.assertEqual('The recipient will receive {} less.', _('The recipient will receive {} less.'))

    def test_qml_context_key_of_the_fork_wins(self):
        self.install(fork=[dict(ctx='NetworkOverview|', id='Gossip', str='Карта (форк)')],
                     electrum=[dict(ctx='NetworkOverview|', id='Gossip', str='Сплетни')])
        self.assertEqual('Карта (форк)', _('Gossip', context='NetworkOverview'))

    def test_electrum_context_entry_before_a_fork_plain_entry(self):  # R1: specificity first
        self.install(fork=[dict(id='Ok', str='Хорошо')], electrum=[dict(ctx='Dialog|', id='Ok', str='ОК')])
        self.assertEqual('ОК', _('Ok', context='Dialog'))
        self.assertEqual('Хорошо', _('Ok'))

    def test_refused_fork_entry_falls_to_electrum(self):
        self.install(fork=[dict(id='Open {} file', str='Открыть файл')],
                     electrum=[dict(id='Open {} file', str='Открыть файл {}')])
        self.assertEqual('Открыть файл {}', _('Open {} file'))

    def test_refused_everywhere_stays_english(self):
        self.install(fork=[dict(id='Pay %1', str='Оплатить')], electrum=[dict(id='Pay %1', str='Оплатить %2')])
        self.assertEqual('Pay %1', _('Pay %1'))

    def test_english_language_ignores_both_catalogs(self):
        self.install(fork=[dict(id='Send', str='ФОРК')], electrum=[dict(id='Send', str='ЭЛЕКТРУМ')])
        i18n.set_language('en_UK')
        self.assertEqual('Send', _('Send'))
        self.assertEqual('2 blocks', ngettext('{} block', '{} blocks', 2).format(2))

    def test_corrupt_fork_mo_does_not_stop_the_app(self):  # E8
        fork_dir = os.path.join(self.tmp, 'corrupt')
        os.makedirs(os.path.join(fork_dir, 'ru_RU', 'LC_MESSAGES'))
        with open(os.path.join(fork_dir, 'ru_RU', 'LC_MESSAGES', 'platurum.mo'), 'wb') as f:
            f.write(b'\xde\x12\x04\x95' + b'\x00' * 7)
        i18n.LOCALE_DIR = self.compile_dir('electrum', 'ru_RU', po_text([dict(id='Send', str='Отправить')]))
        i18n.FORK_LOCALE_DIR = fork_dir
        i18n.set_language('ru_RU')  # must not raise
        self.assertEqual('Отправить', _('Send'))

    def test_bad_plural_formula_in_the_fork_does_not_stop_the_app(self):  # E8
        i18n.FORK_LOCALE_DIR = self.compile_dir('platurum', 'ru_RU', po_text(
            [dict(id='Send', str='ФОРК')], plural_forms='nplurals=2; plural=(n import os);'))
        i18n.LOCALE_DIR = self.compile_dir('electrum', 'ru_RU', po_text([dict(id='Send', str='Отправить')]))
        i18n.set_language('ru_RU')
        self.assertEqual('Отправить', _('Send'))


class TestCompiler(LoaderStateMixin):  # C2

    def test_only_complete_entries_are_compiled(self):
        d = self.compile_dir('platurum', 'ru_RU', po_text([
            dict(id='A', str='А'),
            dict(id='B', str='Б', fuzzy=True),
            dict(id='C', str='В', obsolete=True),
            dict(id='D', str=''),
            dict(id='{} e', plural='{} es', strs=['{} е', '', '']),
            dict(ctx='Ctx|', id='{} f', plural='{} fs', strs=['{} ф0', '{} ф1', '{} ф2']),
        ]))
        with open(os.path.join(d, 'ru_RU', 'LC_MESSAGES', 'platurum.mo'), 'rb') as f:
            t = gettext.GNUTranslations(f)
        keys = {k for k in t._catalog if k != ''}
        self.assertEqual({'A', ('Ctx|\x04{} f', 0), ('Ctx|\x04{} f', 1), ('Ctx|\x04{} f', 2)}, keys)
        self.assertEqual('{} ф1', t._catalog[('Ctx|\x04{} f', 1)])


class TestPluralPython(LoaderStateMixin):  # C3

    def test_russian_from_the_committed_catalog(self):
        self.install_shipped_fork('ru_RU')
        got = [ngettext('{} confirmation', '{} confirmations', n).format(n) for n in (1, 2, 5, 11, 21, 0, 104)]
        self.assertEqual(['1 подтверждение', '2 подтверждения', '5 подтверждений', '11 подтверждений',
                          '21 подтверждение', '0 подтверждений', '104 подтверждения'], got)

    def test_russian_with_a_context(self):
        self.install_shipped_fork('ru_RU')
        got = [ngettext('%1 peer', '%1 peers', n, context='NetworkOverview').replace('%1', str(n))
               for n in (1, 3, 5, 11, 21)]
        self.assertEqual(['1 пир', '3 пира', '5 пиров', '11 пиров', '21 пир'], got)

    def test_arabic_six_forms(self):
        self.install('ar_SA', fork=[dict(id='{} channel', plural='{} channels',
                                         strs=[f'{{}} F{i}' for i in range(6)])], plural_forms=AR_PLURAL)
        got = [ngettext('{} channel', '{} channels', n).format(n) for n in (0, 1, 2, 3, 11, 100)]
        self.assertEqual(['0 F0', '1 F1', '2 F2', '3 F3', '11 F4', '100 F5'], got)

    def test_arabic_single_value_forms_may_omit_the_number(self):  # E4
        self.install('ar_SA', fork=[dict(id='{} channel', plural='{} channels',
                                         strs=['لا قنوات', 'قناة واحدة', 'قناتان', '{} قنوات', '{} قناة', '{} قناة.'])],
                     plural_forms=AR_PLURAL)
        got = [ngettext('{} channel', '{} channels', n).format(n) for n in (0, 1, 2, 3)]
        self.assertEqual(['لا قنوات', 'قناة واحدة', 'قناتان', '3 قنوات'], got)

    def test_russian_form_without_the_number_is_refused(self):  # E4: form 0 serves 1, 21, 31...
        self.install(fork=[dict(id='{} confirmation', plural='{} confirmations',
                                strs=['одно подтверждение', '{} подтверждения', '{} подтверждений'])])
        self.assertEqual('1 confirmation', ngettext('{} confirmation', '{} confirmations', 1).format(1))
        self.assertEqual('2 подтверждения', ngettext('{} confirmation', '{} confirmations', 2).format(2))

    def test_english_without_a_catalog(self):
        i18n.set_language('en_UK')
        self.assertEqual(['1 channel', '2 channels', '0 channels'],
                         [ngettext('{} channel', '{} channels', n).format(n) for n in (1, 2, 0)])

    def test_legacy_one_form_translation_is_kept(self):
        self.install('de_DE', electrum=[dict(id='{} confirmations', str='{} Bestätigungen')],
                     plural_forms='nplurals=2; plural=(n != 1);')
        self.assertEqual('5 Bestätigungen', ngettext('{} confirmation', '{} confirmations', 5).format(5))
        self.assertEqual('1 Bestätigungen', ngettext('{} confirmation', '{} confirmations', 1).format(1))

    def test_legacy_lookup_uses_the_singular_for_one(self):
        self.install('de_DE', electrum=[dict(id='Connected to {0} node.', str='Mit {0} Server verbunden.'),
                                        dict(id='Connected to {0} nodes.', str='Mit {0} Servern verbunden.')],
                     plural_forms='nplurals=2; plural=(n != 1);')
        self.assertEqual('Mit 1 Server verbunden.',
                         ngettext('Connected to {0} node.', 'Connected to {0} nodes.', 1).format(1))
        self.assertEqual('Mit 4 Servern verbunden.',
                         ngettext('Connected to {0} node.', 'Connected to {0} nodes.', 4).format(4))

    def test_legacy_lookup_under_a_qml_context(self):  # E2
        self.install('de_DE', electrum=[dict(ctx='NetworkOverview|', id='%1 peers', str='%1 Peers')],
                     plural_forms='nplurals=2; plural=(n != 1);')
        self.assertEqual('%1 Peers', ngettext('%1 peer', '%1 peers', 5, context='NetworkOverview'))

    def test_plural_entry_of_the_fork_beats_the_legacy_one(self):
        self.install(fork=[dict(id='{} block', plural='{} blocks', strs=['{} блок', '{} блока', '{} блоков'])],
                     electrum=[dict(id='{} blocks', str='{} блоков')])
        self.assertEqual('3 блока', ngettext('{} block', '{} blocks', 3).format(3))


class TestValidator(unittest.TestCase):  # C6

    def test_every_committed_fork_catalog_is_clean(self):
        """linter (reads the committed po/*.po as text through the shipped checker)"""
        errors, _warnings = TOOL.check_fork(ROOT, RULES, quiet=True)
        self.assertEqual([], errors)

    def test_offenders_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'ru_RU.po')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(po_text([
                    dict(id='Pay %1 to %2', str='Оплатить %1'),  # dropped %2
                    dict(id='Amount: {}', str='Сумма: {0}'),  # renamed field
                    dict(id='<b>{}</b> sat', str='{}</b> сат'),  # broken markup
                    dict(id='{} block', plural='{} blocks', strs=['{} блок', '{} блока']),  # 2 forms, nplurals=3
                    dict(id='{} day', plural='{} days', strs=['{} день', '', '{} дней']),  # partial
                    dict(id='{} hour', plural='{} hours', strs=['час', '{} часа', '{} часов']),  # form 0 lost {}
                    dict(id='Open {} file', str='Открыть файл {}'),  # fine: moved field
                    dict(id='<no label>', str='<без метки>'),  # fine: not a Qt tag
                ]))
            errors, _w = TOOL.check_language_file(RULES, 'ru_RU', path)
        self.assertEqual(6, len(errors), errors)
        self.assertEqual(['Pay %1 to %2', 'Amount: {}', '<b>{}</b> sat', '{} block', '{} day', '{} hour'],
                         [e.split("'")[1] for e in errors])


FIXTURE_FILES = {
    'electrum/foo.py': 'from electrum.i18n import _, ngettext\n'
                       'a = _("Hello")\n'
                       'b = ngettext("{} cat", "{} cats", n).format(n)\n'
                       'c = _("Thing", context="Box")\n'
                       'd = _(variable)\n',
    'electrum/gui/qml/qefoo.py': 'x = _("Hello")\ny = _("Mobile only")\n',
    'electrum/gui/qt/bar.py': 'z = _("Desktop only")\nw = _("Hello")\n',
    'electrum/gui/qml/components_m3/Page.qml': "Text { text: qsTr('Hi') }\n"
                                               "Text { text: qsTranslate('Other', '%1 dog', '%1 dogs', n).arg(n) }\n",
    'electrum/plugins/x/qml_m3/P.qml': "Text { text: qsTr('Plug') } // qsTr('commented')\n",
    'electrum/gui/qml/components/Old.qml': "Text { text: qsTr('Classic') }\n",
    'electrum/locale/llm.py': 'q = _("Submodule")\n',
}


def make_tree(tmp, files):
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(tmp, rel)), exist_ok=True)
        with open(os.path.join(tmp, rel), 'w', encoding='utf-8') as f:
            f.write(text)


class TestExtractAndMerge(unittest.TestCase):  # C8

    def test_template_keys_references_and_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_tree(tmp, FIXTURE_FILES)
            entries, _stats = TOOL.build_template(tmp, RULES)
        self.assertEqual([(None, 'Hello'), (None, '{} cat'), ('Box', 'Thing'), (None, 'Mobile only'),
                          (None, 'Desktop only'), ('Page|', 'Hi'), ('Other|', '%1 dog'), ('P|', 'Plug')],
                         list(entries))
        self.assertEqual(['electrum/foo.py:2', 'electrum/gui/qml/qefoo.py:1', 'electrum/gui/qt/bar.py:2'],
                         entries[(None, 'Hello')].refs)
        self.assertEqual('{} cats', entries[(None, '{} cat')].id_plural)
        self.assertEqual('%1 dogs', entries[('Other|', '%1 dog')].id_plural)
        self.assertEqual(['qt-format'], entries[('Other|', '%1 dog')].flags)
        self.assertEqual(['python-brace-format'], entries[(None, '{} cat')].flags)
        self.assertEqual(['electrum/gui/qml/components_m3/Page.qml:2'], entries[('Other|', '%1 dog')].refs)

    def test_slices(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_tree(tmp, FIXTURE_FILES)
            entries, _stats = TOOL.build_template(tmp, RULES)
        got = {e.id: sorted(TOOL.slices_of(e)) for e in entries.values()}
        self.assertEqual({'Hello': ['all', 'mobile', 'shared'], '{} cat': ['all', 'shared'], 'Thing': ['all', 'shared'],
                          'Mobile only': ['all', 'mobile'], 'Desktop only': ['all'], 'Hi': ['all', 'mobile'],
                          '%1 dog': ['all', 'mobile'], 'Plug': ['all', 'mobile']}, got)

    def test_count_call_without_its_plural_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_tree(tmp, {'electrum/gui/qml/components_m3/Bad.qml': "Text { text: qsTr('%1 dogs', '', n) }\n"})
            with self.assertRaises(TOOL.ExtractError) as cm:
                TOOL.build_template(tmp, RULES)
        self.assertIn('Bad.qml:1', str(cm.exception))

    def test_merge_adds_marks_stale_and_obsolete(self):
        tmpl = TOOL.OrderedDict()
        for ctx, mid, plural in [(None, 'Hello world!', None), (None, 'Brand new', None),
                                 (None, '{} block', '{} blocks')]:
            tmpl[(ctx, mid)] = TOOL.Entry(ctx, mid, plural)
        old = []
        for mid, s in [('Hello world', 'Привет, мир'), ('Gone for good', 'Ушло')]:
            e = TOOL.Entry(None, mid)
            e.strs = {0: s}
            old.append(e)
        entries, rep = TOOL.merge_language('ru_RU', tmpl, old)
        by = {(e.id, e.obsolete): e for e in entries}
        stale = by[('Hello world!', False)]
        self.assertEqual(({0: 'Привет, мир'}, ['fuzzy'], 'Hello world'), (stale.strs, stale.flags, stale.prev_id))
        self.assertEqual({0: ''}, by[('Brand new', False)].strs)
        self.assertEqual({0: '', 1: '', 2: ''}, by[('{} block', False)].strs)
        self.assertEqual({0: 'Ушло'}, by[('Gone for good', True)].strs)
        self.assertEqual(4, len(entries))
        self.assertEqual([(None, 'Gone for good')], rep['obsoleted'])

    def test_merge_keeps_translations_and_drops_nothing_translated(self):
        tmpl = TOOL.OrderedDict({(None, 'Send'): TOOL.Entry(None, 'Send')})
        old = TOOL.Entry(None, 'Send')
        old.strs = {0: 'Отправить'}
        entries, _rep = TOOL.merge_language('ru_RU', tmpl, [old])
        self.assertEqual([('Send', {0: 'Отправить'}, [])], [(e.id, e.strs, e.flags) for e in entries])


class TestLiveTree(unittest.TestCase):  # C10
    """linter (reads product source and the committed catalog as text, through the shipped extractor and parser)"""

    def test_extractor_over_the_live_tree_is_the_committed_template(self):
        entries, _stats = TOOL.build_template(ROOT, RULES)
        committed = TOOL.load_template(ROOT)
        self.assertEqual(list(committed), list(entries))
        self.assertEqual({k: e.id_plural for k, e in committed.items() if e.is_plural},
                         {k: e.id_plural for k, e in entries.items() if e.is_plural})
        plural_keys = [k for k, e in committed.items() if e.is_plural]
        print(f'C10: template entries {len(committed)}, plural {len(plural_keys)}')
        self.assertEqual(26, len(plural_keys))

    def test_every_language_file_has_every_template_entry(self):
        committed = TOOL.load_template(ROOT)
        for lang in TOOL.PLURAL_FORMS:
            with self.subTest(lang=lang):
                _h, entries = TOOL.parse_po(os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po', f'{lang}.po'))
                self.assertEqual(list(committed), [e.key for e in entries if not e.obsolete])


class TestPluralFormsTable(unittest.TestCase):  # C11

    def test_table_covers_the_selectable_languages(self):
        self.assertEqual(sorted(k for k in i18n.languages if k not in ('', 'en_UK')), sorted(TOOL.PLURAL_FORMS))

    def test_russian_and_arabic_formulas_by_hand(self):
        ru = TOOL.plural_function(TOOL.PLURAL_FORMS['ru_RU'])
        self.assertEqual([2, 0, 1, 1, 1, 2, 2, 2, 0, 1, 2, 0, 2], [ru(n) for n in (0, 1, 2, 3, 4, 5, 11, 14, 21, 22, 25, 101, 111)])
        ar = TOOL.plural_function(TOOL.PLURAL_FORMS['ar_SA'])
        self.assertEqual([0, 1, 2, 3, 3, 4, 4, 5, 5, 3], [ar(n) for n in (0, 1, 2, 3, 10, 11, 99, 100, 102, 103)])

    def test_every_formula_passes_the_strict_check(self):
        self.assertEqual([], [e for lang, f in TOOL.PLURAL_FORMS.items() for e in TOOL.check_formula(lang, f)])
        self.assertEqual(1, len(TOOL.check_formula('xx', 'nplurals=3; plural=(n != 1);')))


class TestPythonSitesInRussian(LoaderStateMixin):  # C9

    def test_age(self):
        from electrum import util
        self.install_shipped_fork('ru_RU')
        td = datetime.timedelta
        got = [util.delta_time_str(td(seconds=1), include_seconds=True), util.delta_time_str(td(seconds=3), include_seconds=True),
               util.delta_time_str(td(minutes=21)), util.delta_time_str(td(minutes=5)), util.delta_time_str(td(minutes=150)),
               util.delta_time_str(td(days=21)), util.delta_time_str(td(days=4)), util.delta_time_str(td(days=60)),
               util.delta_time_str(td(days=365 * 5))]
        self.assertEqual(['1 секунду', '3 секунды', 'около 21 минуты', 'около 5 минут', 'около 2 часов',
                          'около 21 дня', 'около 4 дней', 'около 2 месяцев', 'более 5 лет'], got)

    def test_fee_target(self):
        from electrum.fee_policy import FeePolicy
        self.install_shipped_fork('ru_RU')
        self.assertEqual(['В течение 2 блоков', 'В течение 21 блока', 'В течение 25 блоков'],
                         [FeePolicy.eta_tooltip(x) for x in (2, 21, 25)])

    def test_network_status(self):
        from electrum.network import Network
        self.install_shipped_fork('ru_RU')
        got = [Network.get_status(types.SimpleNamespace(get_interfaces=lambda k=k: [object()] * k)) for k in (1, 3, 10, 0)]
        self.assertEqual(['Подключено к 1 серверу.', 'Подключено к 3 серверам.', 'Подключено к 10 серверам.',
                          'Not connected'], got)

    def test_new_transactions_notification(self):
        from electrum.wallet import Abstract_Wallet
        self.install_shipped_fork('ru_RU')
        self.assertEqual(['21 новая транзакция', '22 новые транзакции', '25 новых транзакций'],
                         [Abstract_Wallet.get_user_notifications_for_new_txns(None, [object()] * k)[0]
                          for k in (21, 22, 25)])

    def test_swap_message_of_the_mobile_dialog(self):
        from electrum.gui import messages
        self.install_shipped_fork('ru_RU')
        try:
            importlib.reload(messages)
            self.assertIn('Срок HTLC истекает через 432 блока.', messages.MSG_FORWARD_SWAP_FUNDING_MEMPOOL)
        finally:
            i18n.set_language('en_UK')
            importlib.reload(messages)
        self.assertIn('The HTLCs expire in 432 blocks.', messages.MSG_FORWARD_SWAP_FUNDING_MEMPOOL)


class TestCompileStrict(unittest.TestCase):  # closes the hole of mutation M2 (report: compile --strict disabled)

    def _root(self, tmp, entries):
        os.makedirs(os.path.join(tmp, 'contrib', 'platurum', 'locale', 'po'))
        with open(os.path.join(tmp, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po'), 'w', encoding='utf-8') as f:
            f.write(po_text(entries, TOOL.PLURAL_FORMS['ru_RU']))
        return tmp

    def test_strict_compile_refuses_a_broken_catalog_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp, [dict(id='Send {} sat', str='Отправить сат')])
            out = os.path.join(tmp, 'out')
            with self.assertRaises(SystemExit) as cm:
                TOOL.cmd_compile(root, RULES, out, strict=True)
            self.assertEqual((1, False), (cm.exception.code, os.path.exists(out)))

    def test_strict_compile_writes_a_clean_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp, [dict(id='Send {} sat', str='Отправить {} сат')])
            out = os.path.join(tmp, 'out')
            TOOL.cmd_compile(root, RULES, out, strict=True)
            with open(os.path.join(out, 'ru_RU', 'LC_MESSAGES', 'platurum.mo'), 'rb') as f:
                t = gettext.GNUTranslations(f)
            self.assertEqual('Отправить {} сат', t.gettext('Send {} sat'))
