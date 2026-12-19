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
C10 (linter) the shipped extractor runs over the live tree without an error and finds the same plural entries as the
    committed template (exact equality of the whole template is the tool's own check: update.sh); every language
    file has every template entry.
C11 the Plural-Forms table covers exactly the selectable languages, and each formula is what the runtime parses and
    computes over the same range of counts.
C12 the half of the tool that reads Electrum's catalogs (old/new rule counts, offenders, the proof through the real
    loader, the newly admitted list, the untranslated statistics) on a small sample catalog.
C13 (linter) every ngettext() call of the shipped Python is formatted with its own count.
C14 the paid outcome of an offer (electrum/offer_pay.py) in a language whose fork catalog has main.qml's notice entry
    filled: that entry's translation (track pay-notice, fix round 1, review F2).
Expected values are literals written by hand.
"""

import ast
import datetime
import glob
import importlib
import os
import sys
import tempfile
import types
import unittest
import gettext
from collections import Counter, OrderedDict
from unittest import mock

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

    def test_fork_formula_that_fails_to_compute_leaves_the_fork_empty(self):  # F4: parses, raises when computed
        i18n.FORK_LOCALE_DIR = self.compile_dir('platurum', 'ru_RU', po_text(
            [dict(id='Send', str='ФОРК'), dict(id='{} block', plural='{} blocks', strs=['{} Ф0', '{} Ф1'])],
            plural_forms='nplurals=2; plural=n/0;'))
        i18n.LOCALE_DIR = self.compile_dir('electrum', 'ru_RU', po_text(
            [dict(id='Send', str='Отправить'),
             dict(id='{} block', plural='{} blocks', strs=['{} блок', '{} блока', '{} блоков'])]))
        i18n.set_language('ru_RU')  # must not raise
        self.assertEqual('Отправить', _('Send'))
        self.assertEqual(['1 блок', '5 блоков'], [ngettext('{} block', '{} blocks', n).format(n) for n in (1, 5)])

    def test_fork_formula_failing_beyond_the_checked_counts_skips_the_fork_for_that_count(self):  # F4
        self.install(fork=[dict(id='{} block', plural='{} blocks', strs=['{} Ф0', '{} Ф1'])],
                     plural_forms='nplurals=2; plural=(n != 1) + 0*(1/(20000-n));')
        self.assertEqual(['1 Ф0', '5 Ф1', '20000 blocks'],
                         [ngettext('{} block', '{} blocks', n).format(n) for n in (1, 5, 20000)])

    def test_context_call_falls_back_to_a_plain_electrum_entry(self):  # F3/B1
        self.install(fork=[dict(id='Other', str='Другое')], electrum=[dict(id='Save', str='Сохранить')])
        self.assertEqual('Сохранить', _('Save', context='AddressDetailsPage'))

    def test_context_call_falls_back_to_a_plain_fork_entry(self):  # F3/B1
        self.install(fork=[dict(id='Send', str='ФОРК')])
        self.assertEqual('ФОРК', _('Send', context='WalletMainView'))

    def test_electrum_entry_equal_to_english_is_skipped(self):  # B5: the plain translation is shown instead
        self.install(electrum=[dict(ctx='WalletMainView|', id='Send', str='Send'), dict(id='Send', str='Отправить')])
        self.assertEqual('Отправить', _('Send', context='WalletMainView'))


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
        self.assertEqual(['1 узел на связи', '3 узла на связи', '5 узлов на связи', '11 узлов на связи', '21 узел на связи'],
                         got)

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

    def test_arabic_python_entries_say_one_and_two_in_words(self):  # round 1, review B-F2
        """the shipped ar_SA catalog: a Python entry says one and two in words (the dual), keeps the number from 3 on:
        plural 3..10, accusative singular 11..99, singular 100+ (written by hand from Arabic grammar)"""
        self.install_shipped_fork('ar_SA')
        self.assertEqual(['تأكيد واحد', 'تأكيدان', '3 تأكيدات', '11 تأكيدًا', '100 تأكيد'],
                         [ngettext('{} confirmation', '{} confirmations', n).format(n) for n in (1, 2, 3, 11, 100)])
        self.assertEqual(['بعد كتلة واحدة', 'بعد كتلتين', 'بعد 5 كتل'],
                         [ngettext('in {} block', 'in {} blocks', n).format(n) for n in (1, 2, 5)])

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

    def test_plural_entry_of_electrum(self):  # B4: no fork catalog, Electrum's own plural entry
        self.install(electrum=[dict(id='{} block', plural='{} blocks', strs=['{} блок', '{} блока', '{} блоков'])])
        self.assertEqual(['1 блок', '3 блока', '5 блоков', '21 блок'],
                         [ngettext('{} block', '{} blocks', n).format(n) for n in (1, 3, 5, 21)])

    def test_form_is_chosen_by_the_formula_of_the_catalog_holding_the_entry(self):  # I1 (review-A round 1)
        crowdin_cs = 'nplurals=4; plural=(n==1) ? 0 : (n>=2 && n<=4) ? 1 : 3;'  # Electrum's cs_CZ header @553395f
        i18n.FORK_LOCALE_DIR = self.compile_dir('platurum', 'cs_CZ', po_text([dict(id='Other', str='Jiné')],
                                                                             TOOL.PLURAL_FORMS['cs_CZ'], 'cs_CZ'))
        i18n.LOCALE_DIR = self.compile_dir('electrum', 'cs_CZ', po_text([dict(
            id='{} block', plural='{} blocks', strs=['{} blok', '{} bloky', '{} bloku', '{} bloků'])], crowdin_cs,
            'cs_CZ'))
        i18n.set_language('cs_CZ')
        self.assertEqual(['1 blok', '3 bloky', '5 bloků'],
                         [ngettext('{} block', '{} blocks', n).format(n) for n in (1, 3, 5)])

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

    def test_source_that_is_not_a_format_string_is_refused(self):  # F7: Python and QML sources alike
        for rel, text in [('electrum/broken.py', 'x = _("Fee {: sat")\n'),
                          ('electrum/gui/qml/components_m3/Broken.qml', "Text { text: qsTr('a } b') }\n")]:
            with self.subTest(rel=rel), tempfile.TemporaryDirectory() as tmp:
                make_tree(tmp, {rel: text})
                with self.assertRaises(TOOL.ExtractError) as cm:
                    TOOL.build_template(tmp, RULES)
                self.assertIn(f'{rel}:1', str(cm.exception))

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
    """linter (reads product source and the committed catalog as text, through the shipped extractor and parser).
    A new ordinary string in the code does not turn this red (update.sh adds it to the template); a count string whose
    plural entry the template lacks or holds with another text does: its forms would be missing in every language."""

    HINT = 'the committed template is stale: run contrib/platurum/locale/update.sh'

    def test_extraction_over_the_live_tree_finds_the_template_plural_entries(self):
        try:
            entries, _stats = TOOL.build_template(ROOT, RULES)
        except TOOL.ExtractError as e:
            self.fail(f'the shipped extractor refuses the live tree: {e}')
        live = {k: e.id_plural for k, e in entries.items() if e.is_plural}
        committed = {k: e.id_plural for k, e in TOOL.load_template(ROOT).items() if e.is_plural}
        print(f'C10: plural entries in the code {len(live)}, in the committed template {len(committed)}')
        self.assertEqual({k: v for k, v in live.items() if committed.get(k) != v}, {},
                         f'count strings of the code missing from the template or changed in it; {self.HINT}')
        self.assertEqual({k: v for k, v in committed.items() if live.get(k) != v}, {},
                         f'plural entries of the template the code no longer has; {self.HINT}')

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

    def test_strict_check_computes_the_formula_over_the_runtime_range(self):  # F4: i18n_rules.SINGLE_N_RANGE
        self.assertEqual([], TOOL.check_formula('xx', 'nplurals=2; plural=(n != 1) + 0*(1/(10001-n));'))
        errors = TOOL.check_formula('xx', 'nplurals=2; plural=(n != 1) + 0*(1/(10000-n));')
        self.assertEqual(1, len(errors), errors)
        self.assertIn('ZeroDivisionError', errors[0])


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


class TestOfferPaidWord(LoaderStateMixin):  # C14

    def test_a_paid_offer_in_the_words_of_the_payment_notice(self):
        # BR-655: the paid offer's outcome is the existing entry `main|Payment succeeded` (the key of main.qml's
        # «Payment succeeded», no new msgid); the translations are the committed uk_UA.po and fr_FR.po entries
        from electrum import offer_pay
        got = []
        for lang in ('uk_UA', 'fr_FR'):
            self.install_shipped_fork(lang)
            got.append(offer_pay.paid_text())
        self.assertEqual(['Платіж успішний', 'Paiement réussi'], got)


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


class TestCompileOut(unittest.TestCase):  # F8: compile deletes its --out only if it holds compiled catalogs only

    def _root(self, tmp):
        os.makedirs(os.path.join(tmp, 'contrib', 'platurum', 'locale', 'po'))
        with open(os.path.join(tmp, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po'), 'w', encoding='utf-8') as f:
            f.write(po_text([dict(id='Send', str='Отправить')], TOOL.PLURAL_FORMS['ru_RU']))
        return tmp

    def _write(self, path, data=b'x'):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data)

    def test_out_with_a_foreign_file_is_refused_and_left_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            out = os.path.join(tmp, 'out')
            self._write(os.path.join(out, 'ru_RU', 'LC_MESSAGES', 'platurum.mo'), b'old')
            self._write(os.path.join(out, 'notes.txt'), b'keep me')
            with self.assertRaises(SystemExit) as cm:
                TOOL.cmd_compile(root, RULES, out, strict=False)
            with open(os.path.join(out, 'notes.txt'), 'rb') as f, \
                    open(os.path.join(out, 'ru_RU', 'LC_MESSAGES', 'platurum.mo'), 'rb') as g:
                self.assertEqual((1, b'keep me', b'old'), (cm.exception.code, f.read(), g.read()))

    def test_out_that_is_a_package_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            self._write(os.path.join(tmp, 'pkg', '__init__.py'), b'')
            with self.assertRaises(SystemExit):
                TOOL.cmd_compile(root, RULES, os.path.join(tmp, 'pkg'), strict=False)
            self.assertEqual(['__init__.py'], os.listdir(os.path.join(tmp, 'pkg')))

    def test_out_with_compiled_catalogs_only_is_replaced(self):  # a removed language's catalog goes
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            out = os.path.join(tmp, 'out')
            self._write(os.path.join(out, 'xx_XX', 'LC_MESSAGES', 'platurum.mo'), b'stale')
            TOOL.cmd_compile(root, RULES, out, strict=False)
            self.assertEqual(['ru_RU'], os.listdir(out))
            with open(os.path.join(out, 'ru_RU', 'LC_MESSAGES', 'platurum.mo'), 'rb') as f:
                self.assertEqual('Отправить', gettext.GNUTranslations(f).gettext('Send'))


UP_RU = [
    dict(id='Open {} file', str='Открыть файл {}'),  # moved field: refused by the old rule, admitted by the new one
    dict(id='Fee: {} sat', str='Комиссия в сат: {}'),  # moved field, money
    dict(id='Line {}\nnext', str='Строка далее\n{}'),  # moved field, a line break (escaped in the tsv)
    dict(id='Pay {} now', str='Оплатить сейчас'),  # dropped field: refused by both rules
    dict(ctx='TxDetails|', id='Outputs (%1)', str='Выходы (1)'),  # dropped Qt marker: refused by the new rule only
    dict(id='Send', str='Отправить'),  # fine for both
    dict(id='{} hour', plural='{} hours', strs=['{} час', '{} часа', '{} часов']),  # plural: not the rule's subject
    dict(id='Receive {}', str='Получить', fuzzy=True),  # fuzzy: not a translation
]
UP_DE = [dict(id='{} ago', str='vor {}')]


class TestUpstreamHalfOfTheTool(LoaderStateMixin):  # C12 (B3)

    def _tree(self, fork_ru=()):
        root = os.path.join(self.tmp, 'root')
        up = os.path.join(self.tmp, 'up')
        os.makedirs(os.path.join(root, 'contrib', 'platurum', 'locale', 'po'))
        for lang, entries, forms in (('ru_RU', UP_RU, RU_PLURAL), ('de_DE', UP_DE, 'nplurals=2; plural=(n != 1);')):
            os.makedirs(os.path.join(up, lang))
            with open(os.path.join(up, lang, 'electrum.po'), 'w', encoding='utf-8') as f:
                f.write(po_text(entries, forms, lang))
        with open(os.path.join(root, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po'), 'w', encoding='utf-8') as f:
            f.write(po_text(list(fork_ru), TOOL.PLURAL_FORMS['ru_RU']))
        self.addCleanup(lambda: root in sys.path and sys.path.remove(root))  # the tool's loader puts root on sys.path
        return root, up

    def test_old_rule(self):
        self.assertEqual([False, True, True, False, True],
                         [TOOL.old_rule_accepts(*p) for p in (('Open {} file', 'Открыть файл {}'), ('{} ago', '{} назад'),
                                                               ('Outputs (%1)', 'Выходы (1)'), ('a {} b', 'A {'),
                                                               ('{} of {}', '{} из {}'))])

    def test_offenders_admitted_and_counts(self):
        root, up = self._tree()
        offenders, admitted, counts = TOOL.check_upstream(root, RULES, up)
        self.assertEqual([('ru_RU', None, 'Pay {} now', 'Оплатить сейчас', 'number of replacement fields differs'),
                          ('ru_RU', 'TxDetails|', 'Outputs (%1)', 'Выходы (1)', 'Qt markers (%1, %n) differ')],
                         offenders)
        self.assertEqual([('de_DE', None, '{} ago', 'vor {}', False),
                          ('ru_RU', None, 'Open {} file', 'Открыть файл {}', False),
                          ('ru_RU', None, 'Fee: {} sat', 'Комиссия в сат: {}', True),
                          ('ru_RU', None, 'Line {}\nnext', 'Строка далее\n{}', False)], admitted)
        self.assertEqual(OrderedDict([('de_DE', (1, 0)), ('ru_RU', (4, 2))]), counts)

    def test_proof_through_the_real_loader_and_the_admitted_list(self):
        root, up = self._tree(fork_ru=[dict(id='Fee: {} sat', str='Fee: {} sat')])  # English pinned by the fork
        self.assertEqual([], TOOL.cmd_check_upstream(root, RULES, up))
        with open(os.path.join(root, 'contrib', 'platurum', 'locale', 'newly-admitted.tsv'), encoding='utf-8') as f:
            rows = [ln.rstrip('\n') for ln in f if not ln.startswith('#')]
        self.assertEqual(['lang\tmsgctxt\tmsgid\tmsgstr\tmoney\tpinned',
                          'de_DE\t\t{} ago\tvor {}\t0\t0',
                          'ru_RU\t\tOpen {} file\tОткрыть файл {}\t0\t0',
                          'ru_RU\t\tFee: {} sat\tКомиссия в сат: {}\t1\t1',
                          'ru_RU\t\tLine {}\\nnext\tСтрока далее\\n{}\t0\t0'], rows)

    def test_proof_reports_an_offender_the_loader_would_show(self):  # a runtime that checks nothing is caught
        root, up = self._tree()
        with mock.patch.object(i18n, '_rejected', lambda *a, **k: False):
            served = TOOL.cmd_check_upstream(root, RULES, up)
        self.assertEqual([('ru_RU', None, 'Pay {} now'), ('ru_RU', 'TxDetails|', 'Outputs (%1)')], served)

    def test_untranslated_statistics(self):
        root, up = self._tree(fork_ru=[dict(id='Desktop', str='Рабочий стол'),
                                       dict(id='{} day', plural='{} days', strs=['{} день', '{} дня', '{} дней'])])
        with open(os.path.join(up, 'ru_RU', 'electrum.po'), 'a', encoding='utf-8') as f:
            f.write('\n' + po_text([dict(id='{} blocks', str='{} блоков'),
                                    dict(ctx='Ctx|', id='Same', str='Same')]).split('\n\n', 1)[1])
        template = OrderedDict()
        for ctx, mid, plural, refs in [
                (None, 'Send', None, ['electrum/gui/qml/qeapp.py:1']),  # mobile; Electrum translates it
                (None, 'Receive', None, ['electrum/wallet.py:1']),  # shared; nobody translates it
                (None, 'Desktop', None, ['electrum/gui/qt/main_window.py:1']),  # desktop; the fork translates it
                (None, '{} block', '{} blocks', ['electrum/util.py:1', 'electrum/gui/qml/qewallet.py:2']),  # legacy only
                (None, '{} day', '{} days', ['electrum/util.py:2']),  # the fork's plural entry
                (None, '{} hour', '{} hours', ['electrum/util.py:3']),  # Electrum's plural entry
                ('Ctx|', 'Same', None, ['electrum/gui/qml/components_m3/Ctx.qml:1'])]:  # Electrum's equals English
            e = TOOL.Entry(ctx, mid, plural)
            e.refs = refs
            template[(ctx, mid)] = e
        rows, totals = TOOL.cmd_stats(root, up, template)
        self.assertEqual(Counter(mobile=3, shared=4, all=7), totals)
        self.assertEqual((Counter(mobile=2, shared=2, all=3), Counter(mobile=1, shared=1, all=1)), rows['ru_RU'])
        self.assertEqual((Counter(mobile=3, shared=4, all=7), Counter()), rows['de_DE'])


class TestNgettextCallsLinter(unittest.TestCase):  # C13 (B8)
    """linter (reads product source as text, by its syntax tree): every ngettext() call of the shipped Python is
    formatted on the spot with its own count, `.format(<the n expression>)`, and when the plural text has a single
    placeholder the count is the only argument. So the relaxation of electrum/i18n_rules.py (a form the language
    selects for exactly one n may omit its only placeholder) can only ever omit the count, never an amount."""

    EXEMPT = ('electrum/i18n.py', 'electrum/gui/common_qt/i18n.py')  # the definition; the Qt delegator (C7 checks QML)

    @staticmethod
    def _same(n, arg):
        if isinstance(n, ast.NamedExpr) and isinstance(arg, ast.Name):
            return arg.id == n.target.id
        return ast.dump(n) == ast.dump(arg)

    def test_every_ngettext_call_is_formatted_with_its_count(self):
        calls = []
        for path in sorted(glob.glob(os.path.join(ROOT, 'electrum', '**', '*.py'), recursive=True)):
            rel = os.path.relpath(path, ROOT).replace(os.sep, '/')
            if rel.startswith(('electrum/locale/', 'electrum/platurum_locale/')) or rel in self.EXEMPT:
                continue
            with open(path, encoding='utf-8') as f:
                tree = ast.parse(f.read())
            parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'ngettext':
                    attr = parent.get(node)
                    fmt = parent.get(attr)
                    ok = (isinstance(attr, ast.Attribute) and attr.attr == 'format' and isinstance(fmt, ast.Call)
                          and fmt.func is attr and len(node.args) == 3 and isinstance(node.args[1], ast.Constant))
                    if ok:
                        single = RULES.placeholder_count(node.args[1].value) == 1
                        n = node.args[2]
                        # BR-296 (coordinator's answers (a), (c)): with several placeholders the count may also be a
                        # keyword value, `.format(days=<the n expression>, n=…)`; with one placeholder the count is the
                        # only argument — one positional, or one keyword (`.format(n=<the n expression>)`)
                        ok = (((len(fmt.args) == 1 and not fmt.keywords and self._same(n, fmt.args[0]))
                               or (not fmt.args and len(fmt.keywords) == 1 and self._same(n, fmt.keywords[0].value)))
                              if single
                              else (any(self._same(n, a) for a in fmt.args)
                                    or any(self._same(n, k.value) for k in fmt.keywords)))
                    calls.append((f'{rel}:{node.lineno}', ok))
        print(f'C13: ngettext calls in the shipped Python: {len(calls)}')
        self.assertEqual(40, len(calls))   # 18 before track trampoline-ui (BR-192) removed one; app-texts (BR-213) +6;
        # backup-places (BR-259) +2; open-gate (BR-259) +2; restore-lightning (BR-259) +9 (qechannelrestore.py);
        # state-restore-ui (BR-296) +3 (qechanneldetails.py); state-justice (BR-297) +1 (qechanneldetails.py)
        for where, ok in calls:
            with self.subTest(at=where):
                self.assertTrue(ok, f'{where}: ngettext(...) must be followed by .format(<its count>)')
