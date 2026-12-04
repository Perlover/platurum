"""The translation workflow of the fork's catalog (track translations, plan v3 + v4-d6), through the SHIPPED tool
contrib/platurum/locale/i18n_tool.py and the REAL loader electrum/i18n.py, on small fixture trees.

W1 check warnings (D8): one synthetic offender per kind, a clean text without warnings; a line break at an edge is
   an error (msgfmt -c).
W2 extraction: the brace advice by how the string is used (N1); a qsTr() disambiguation without a count is warned
   at extraction (D7); a call the template cannot see (a context or text that is not a literal) is named by
   file:line (round 1, B-F1).
W3 import (D1'): refuses row by row for every reason; writes the accepted entries without fuzzy and references.
W4 revert / override: a money key is reverted only onto a checked text (E22 a); revert drops the overrides row.
W5 money-record (E25): canaries required and all caught; OK rows carry the sheet's sha.
W6 update.sh --check bits on a fixture tree: 1 (lag, line moves ignored, a reference in a new file), 2 / 4 by the
   registry's history (E26 b), 2 for a shown text judged FLIP (round 1, A-1), 8 (unclassified translated key), 16
   (fork over Electrum vs overrides.tsv, the X / X| pair, the recorded commit), 32 (a translation lost since the
   recorded state, round 1, B-F3), 64 (a catalog of another commit, E27); record-commit refuses a dirty state.
W7 pins (D5, E8, F9): a pin is reported with Electrum's CURRENT text; an identity is not a pin; a copy of
   Electrum's text is warned; a pin's row stays in newly-admitted.tsv.
W8 (linters) the committed catalog: language files without #: references; every plural entry translated in every
   language; no English copied into a fork entry; every money text of the fork checked (money_lint).
Expected values are literals written by hand (hashes: hashlib over literal texts).
"""

import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest

from electrum import i18n

from .i18n_fixtures import TOOL, ROOT, LoaderStateMixin, po_text, RU_PLURAL

RULES = TOOL.load_rules(ROOT)
COMMIT_A = 'a' * 40
COMMIT_B = 'b' * 40


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def tok(ctx, msgid):
    return hashlib.sha256((msgid if ctx is None else f'{ctx}\x04{msgid}').encode('utf-8')).hexdigest()[:8]


def quiet(fn, *a, **k):
    """(result, printed text, exit code or None) of a tool call"""
    buf = io.StringIO()
    code = None
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            res = fn(*a, **k)
        except SystemExit as e:
            res, code = None, e.code
    return res, buf.getvalue(), code


class TestCheckWarnings(unittest.TestCase):  # W1

    def test_each_kind(self):
        cases = [
            ('ru_RU', 'Send ', 'Отправить', 'spaces or line breaks at the edges differ from the source'),
            ('ru_RU', 'Send it', 'Отправить  его', 'double space'),
            ('ru_RU', 'Pay now.', 'Оплатить сейчас', "end punctuation differs ('.' -> None)"),
            ('ja_JP', 'Pay now.', '今すぐ支払う。', None),  # 。 is a full stop
            ('el_GR', 'Pay now?', 'Πληρωμή τώρα;', None),  # the Greek question mark
            ('th_TH', 'Pay now.', 'ชำระเงินตอนนี้', None),  # Thai: no end punctuation check
            ('de_DE', 'Fee: {} sat', 'Gebühr: {}', 'unit lost: sat'),
            ('ru_RU', 'Your wallet', 'Ваш кошелек', '«е» instead of «ё»: кошелек -> кошелёк'),
            ('ru_RU', 'All of it', 'Все это', None),  # все/всё is ambiguous: not flagged
            ('de_DE', 'Open the wallet', 'Open the wallet', 'identity translation (the English source copied)'),
            ('de_DE', 'Lightning BTC', 'Lightning BTC', None),  # terms only
            ('ru_RU', 'Open the wallet', 'Open wallet now', 'left in Latin script'),
            ('ru_RU', 'Open the wallet', 'Открыть кошелёк', None),
        ]
        for lang, src, tr, want in cases:
            with self.subTest(lang=lang, tr=tr):
                got = TOOL.text_warnings(lang, src, tr)
                self.assertEqual([want] if want else [], got)

    def test_edge_line_break_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'ru_RU.po')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(po_text([dict(id='Error renaming wallet:\n', str='Ошибка переименования кошелька:'),
                                 dict(id='Fine:\n', str='Хорошо:\n')]))
            errors, _w = TOOL.check_language_file(RULES, 'ru_RU', path)
        self.assertEqual(1, len(errors), errors)
        self.assertIn('a line break at the start or the end differs from the source', errors[0])


class TestFormKeepsTheCount(unittest.TestCase):  # W1 (msgfmt -c, found by the track's msgfmt run on 34 files)
    """msgfmt -c refuses a form without the count in a qt-format entry only; a python-brace-format entry may say "one
    block" in words in a form that serves a single n, as the app accepts (round 1, B-F2)"""

    def test_a_single_number_form_without_the_count_is_an_error_for_qt_format_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'ar_SA.po')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(po_text([dict(id='{} block', plural='{} blocks', flags=['python-brace-format'],
                                      strs=['{} كتلة', 'كتلة واحدة', 'كتلتان', '{} كتل', '{} كتلةً', '{} كتلة']),
                                 dict(id='%1 block', plural='%1 blocks', flags=['qt-format'],
                                      strs=['%1 كتلة', 'كتلة واحدة', '%1 كتلتان', '%1 كتل', '%1 كتلةً', '%1 كتلة']),
                                 dict(id='{} day', plural='{} days', flags=['python-brace-format'],
                                      strs=['{} يوم', '{} يوم', '{} يومان', '{} أيام', '{} يومًا', '{} يوم'])],
                                TOOL.PLURAL_FORMS['ar_SA'], 'ar_SA'))
            errors, _w = TOOL.check_language_file(RULES, 'ar_SA', path)
        self.assertEqual(["ar_SA: '%1 block': form [1] 'كتلة واحدة': the form lacks a placeholder of the plural text "
                          "(msgfmt -c refuses the file; keep the count)"], errors)


def make_tree(root, files):
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        with open(os.path.join(root, rel), 'w', encoding='utf-8') as f:
            f.write(text)


class TestExtraction(unittest.TestCase):  # W2

    def _error(self, files):
        with tempfile.TemporaryDirectory() as tmp:
            make_tree(tmp, files)
            with self.assertRaises(TOOL.ExtractError) as cm:
                TOOL.build_template(tmp, RULES)
        return str(cm.exception)

    def test_brace_advice_by_use(self):
        qml = self._error({'electrum/gui/qml/components_m3/B.qml': "Text { text: qsTr('a } b') }\n"})
        self.assertIn('{{ would be shown doubled', qml)
        self.assertNotIn('write a literal brace as {{ or }}', qml)
        plain = self._error({'electrum/b.py': 'x = _("a } b")\n'})
        self.assertIn('{{ would be shown doubled', plain)
        self.assertNotIn('write a literal brace as {{ or }}', plain)
        formatted = self._error({'electrum/c.py': 'x = _("a {: b").format(1)\n'})
        self.assertIn('write a literal brace as {{ or }}', formatted)
        self.assertNotIn('{{ would be shown doubled', formatted)

    def test_disambiguation_without_a_count_is_warned(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_tree(tmp, {'electrum/gui/qml/components_m3/D.qml':
                            "Text { text: qsTr('enabled', 'proxy') }\nText { text: qsTr('%1 dog', '%1 dogs', n) }\n"})
            entries, stats = TOOL.build_template(tmp, RULES)
        self.assertEqual(1, len(stats['warnings']))
        self.assertIn('electrum/gui/qml/components_m3/D.qml:1', stats['warnings'][0])
        self.assertIn("'D|proxy'", stats['warnings'][0])
        self.assertIn(('D|proxy', 'enabled'), entries)

    def test_a_call_the_template_cannot_see_is_named(self):  # round 1, B-F1 / A-6: never only a counter
        with tempfile.TemporaryDirectory() as tmp:
            make_tree(tmp, {'electrum/gui/qml/components_m3/N.qml':
                            "Text { text: qsTr('Plain') }\n"
                            "Text { text: qsTranslate(root.context, 'Hidden (%1)').arg(n) }\n"
                            "Text { text: qsTr(label) }\n",
                            'electrum/n.py': 'from electrum.i18n import _\nx = _("Hi", context=ctx)\n'})
            entries, stats = TOOL.build_template(tmp, RULES)
        self.assertEqual(['electrum/n.py:2: _() with a context that is not a string literal: filed under no context '
                          '(the app falls back to it); write the context as a literal',
                          'electrum/gui/qml/components_m3/N.qml:2: qsTranslate() with a context that is not a string '
                          'literal: the call is not in the template (never translated, counted or checked); write the '
                          'context as a literal',
                          'electrum/gui/qml/components_m3/N.qml:3: qsTr() with a text that is not a string literal: the '
                          'call is not in the template (never translated, counted or checked); write the text as a '
                          'literal'], stats['warnings'])
        self.assertEqual([(None, 'Hi'), ('N|', 'Plain')], sorted(entries, key=lambda k: k[0] or ''))


# ---- a fixture tree of the whole workflow

FIX_FILES = {
    'electrum/wallet.py': 'from electrum.i18n import _\n'
                          'a = _("Hello there")\n'
                          'b = _("Receive {} less").format(x)\n'
                          'c = _("Amount sent")\n',
    'electrum/gui/qml/components_m3/Pay.qml': "Text { text: qsTr('Amount sent') }\n"
                                              "Text { text: qsTr('Frozen') }\n"
                                              "Text { text: qsTranslate('Pay', '%1 coin', '%1 coins', n).arg(n) }\n",
}
UP_RU_FIX = [dict(id='Hello there', str='Привет'),
             dict(id='Amount sent', str='Отправленная сумма'),  # served to the QML key Pay| through the twin
             dict(id='Frozen', str='Заморожено')]


class FixtureTree(LoaderStateMixin):

    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp, 'root')
        self.up = os.path.join(self.tmp, 'up')
        make_tree(self.root, FIX_FILES)
        os.makedirs(os.path.join(self.root, 'contrib', 'platurum', 'locale', 'po'))
        self.write_upstream(UP_RU_FIX)
        quiet(TOOL.cmd_extract, self.root, RULES)
        quiet(TOOL.cmd_merge, self.root)
        self.addCleanup(lambda: self.root in sys.path and sys.path.remove(self.root))

    def write_upstream(self, ru_entries, commit=COMMIT_A):
        os.makedirs(os.path.join(self.up, 'ru_RU'), exist_ok=True)
        with open(os.path.join(self.up, 'ru_RU', 'electrum.po'), 'w', encoding='utf-8') as f:
            f.write(po_text(ru_entries, RU_PLURAL, 'ru_RU'))
        with open(os.path.join(self.up, 'COMMIT'), 'w', encoding='utf-8') as f:
            f.write(commit + '\n')

    def keys(self, money_keys, others=()):
        rows = [{'msgctxt': c, 'msgid': m, 'money': '1', 'by': 'agent', 'referent': 'amount', 'reason': 'x'}
                for c, m in money_keys]
        rows += [{'msgctxt': c, 'msgid': m, 'money': '0', 'by': 'agent', 'referent': '', 'reason': 'x'}
                 for c, m in others]
        TOOL.write_tsv(TOOL.keys_path(self.root), TOOL.KEYS_COLUMNS, rows, 'test')

    def classify_all(self, money=(('Pay|', 'Amount sent'), (None, 'Amount sent'), (None, 'Receive {} less'))):
        template = TOOL.load_template(self.root)
        self.keys(money, [k for k in template if k not in money])

    def sheet(self, name, header, rows):
        path = os.path.join(self.tmp, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(json.dumps(header, ensure_ascii=False) + '\n')
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + '\n')
        return path

    def fork_ru(self):
        _h, entries = TOOL.parse_po(os.path.join(self.root, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po'))
        return {e.key: e for e in entries if not e.obsolete}

    def check(self, commit=COMMIT_A):
        _r, out, code = quiet(TOOL.cmd_check_all, self.root, RULES, self.up, commit)
        return _r, out, code


class TestImport(FixtureTree):  # W3

    def test_refusals_and_acceptance(self):
        self.classify_all()
        self.keys([('Pay|', 'Amount sent')], [(None, 'Receive {} less'), (None, 'Hello there'),
                                               ('Pay|', '%1 coin')])  # 'Pay|Frozen' left unclassified
        rows = [
            {'t': 'deadbeef', 'str': 'x'},  # unknown token
            {'t': tok('Pay|', 'Frozen'), 'str': 'Заморожено'},  # no classification
            {'t': tok(None, 'Hello there'), 'str': 'Здравствуйте'},  # Electrum translates it, not listed
            {'t': tok(None, 'Receive {} less'), 'str': 'Получить меньше'},  # lost field
            {'t': tok('Pay|', '%1 coin'), 'strs': ['%1 монета', '%1 монеты']},  # 2 forms, ru has 3
            {'t': tok('Pay|', '%1 coin'), 'strs': ['%1 монета', '', '%1 монет']},  # an empty form
            {'t': tok(None, 'Receive {} less'), 'str': '\nПолучить на {} меньше'},  # a line break at an edge
        ]
        _r, out, code = quiet(TOOL.cmd_import, self.root, RULES, self.up, 'ru_RU',
                              self.sheet('s.jsonl', {'lang': 'ru_RU'}, rows))
        accepted, refused = _r
        self.assertEqual([], accepted)
        self.assertEqual(["unknown token 'deadbeef'",
                          'no money classification (money-review/keys.tsv): classify it first',
                          'Electrum translates this key now and overrides.tsv does not list it',
                          'form [0]: number of replacement fields differs',
                          'a plural entry needs strs: a list of 3 texts',
                          'form [1] is empty',
                          'form [0]: a line break at the start or the end differs from the source (msgfmt -c refuses '
                          'the file)'], [why for _row, why in refused])

    def test_a_form_without_the_count_is_refused(self):
        self.classify_all()
        # es: form 0 serves n == 1 only, so the app's rule lets it omit the count; msgfmt -c does not
        _r, out, code = quiet(TOOL.cmd_import, self.root, RULES, self.up, 'es_ES',
                              self.sheet('s.jsonl', {'lang': 'es_ES'},
                                         [{'t': tok('Pay|', '%1 coin'), 'strs': ['una moneda', '%1 monedas']}]))
        self.assertEqual(['form [0]: the form lacks a placeholder of the plural text (msgfmt -c refuses the file; keep '
                          'the count)'], [w for _x, w in _r[1]])

    def test_a_python_form_for_one_n_may_say_it_in_words(self):  # round 1, B-F2: msgfmt -c checks qt-format only
        make_tree(self.root, {'electrum/blocks.py': 'from electrum.i18n import ngettext\n'
                                                    'x = ngettext("{} block", "{} blocks", n).format(n)\n'})
        quiet(TOOL.cmd_extract, self.root, RULES)
        quiet(TOOL.cmd_merge, self.root)
        self.classify_all()
        _r, out, code = quiet(TOOL.cmd_import, self.root, RULES, self.up, 'es_ES',
                              self.sheet('s.jsonl', {'lang': 'es_ES'},
                                         [{'t': tok(None, '{} block'), 'strs': ['un bloque', '{} bloques']},
                                          {'t': tok('Pay|', '%1 coin'), 'strs': ['una moneda', '%1 monedas']}]))
        self.assertEqual(([(None, '{} block')], ['form [0]: the form lacks a placeholder of the plural text (msgfmt -c '
                                                 'refuses the file; keep the count)']),
                         (_r[0], [w for _x, w in _r[1]]))

    def test_wrong_language_sheet_is_refused_whole(self):
        self.classify_all()
        _r, out, code = quiet(TOOL.cmd_import, self.root, RULES, self.up, 'ru_RU',
                              self.sheet('s.jsonl', {'lang': 'uk_UA'},
                                         [{'t': tok(None, 'Receive {} less'), 'str': 'Отримати на {} менше'}]))
        self.assertEqual(([], ["the sheet is for 'uk_UA', not 'ru_RU'"]), (_r[0], [w for _x, w in _r[1]]))

    def test_accepted_entries_are_written_clean(self):
        self.classify_all()
        rows = [{'t': tok(None, 'Receive {} less'), 'str': 'Получить на {} меньше'},
                {'t': tok('Pay|', '%1 coin'), 'strs': ['%1 монета', '%1 монеты', '%1 монет']}]
        _r, out, code = quiet(TOOL.cmd_import, self.root, RULES, self.up, 'ru_RU',
                              self.sheet('s.jsonl', {'lang': 'ru_RU'}, rows))
        self.assertEqual([], _r[1])
        got = self.fork_ru()
        self.assertEqual({0: 'Получить на {} меньше'}, got[(None, 'Receive {} less')].strs)
        self.assertEqual({0: '%1 монета', 1: '%1 монеты', 2: '%1 монет'}, got[('Pay|', '%1 coin')].strs)
        self.assertEqual(['qt-format'], got[('Pay|', '%1 coin')].flags)
        with open(os.path.join(self.root, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po'), encoding='utf-8') as f:
            self.assertNotIn('#:', f.read())


class TestImportOverLegacy(FixtureTree):  # W3 (closes the hole of the track's own mutation, report §mutation)

    def test_plural_entry_is_imported_over_electrums_old_one_form_translation(self):
        """Electrum has only the old one-form translation of the plural text ("%1 coins"): that is what the plural
        entry replaces, not an Electrum translation of this key, so import takes it without an overrides row."""
        self.write_upstream(UP_RU_FIX + [dict(id='%1 coins', str='%1 монет')])
        self.classify_all()
        _r, out, code = quiet(TOOL.cmd_import, self.root, RULES, self.up, 'ru_RU',
                              self.sheet('s.jsonl', {'lang': 'ru_RU'},
                                         [{'t': tok('Pay|', '%1 coin'), 'strs': ['%1 монета', '%1 монеты', '%1 монет']}]))
        self.assertEqual(([('Pay|', '%1 coin')], []), (_r[0], _r[1]))
        self.assertEqual({0: '%1 монета', 1: '%1 монеты', 2: '%1 монет'}, self.fork_ru()[('Pay|', '%1 coin')].strs)


class TestRevertAndOverride(FixtureTree):  # W4

    def _fork_amount(self):
        self.classify_all()
        quiet(TOOL.cmd_override, self.root, 'ru_RU', 'flip', 'test', [tok(None, 'Amount sent')])
        _r, out, code = quiet(TOOL.cmd_import, self.root, RULES, self.up, 'ru_RU',
                              self.sheet('s.jsonl', {'lang': 'ru_RU'},
                                         [{'t': tok(None, 'Amount sent'), 'str': 'Отправлено'}]))
        self.assertEqual([], _r[1])

    def test_money_key_reverted_only_onto_a_checked_text(self):
        self._fork_amount()
        _r, out, code = quiet(TOOL.cmd_revert, self.root, self.up, 'ru_RU', [tok(None, 'Amount sent')])
        self.assertEqual(1, code)
        self.assertIn('has no OK row of the money check', out)
        self.assertEqual({0: 'Отправлено'}, self.fork_ru()[(None, 'Amount sent')].strs)  # untouched
        TOOL.write_tsv(TOOL.registry_path(self.root, 'ru_RU'), TOOL.REGISTRY_COLUMNS,
                       [{'msgctxt': None, 'msgid': 'Amount sent', 'variant': 'both', 'sha': sha('Отправленная сумма'),
                         'source': 'electrum', 'verdict': 'OK', 'referent': 'amount', 'back': 'Sent amount'}], 't')
        _r, out, code = quiet(TOOL.cmd_revert, self.root, self.up, 'ru_RU', [tok(None, 'Amount sent')])
        self.assertIsNone(code, out)
        self.assertEqual({0: ''}, self.fork_ru()[(None, 'Amount sent')].strs)
        self.assertEqual([], list(TOOL.read_overrides(self.root)))

    def test_term_review_reason_replaces_electrums_word(self):  # BR-415
        """term-review (a second reader found Electrum's word for a term misleading in a language) lists a key as the
        other reasons do: import then writes the fork's word over Electrum's text, the real loader shows it and the
        check gives no bit 16. A reason outside the tool's list is refused and writes no row."""
        self.classify_all()
        _r, out, code = quiet(TOOL.cmd_override, self.root, 'ru_RU', 'misread', 'test', [tok(None, 'Hello there')])
        self.assertEqual((1, []), (code, list(TOOL.read_overrides(self.root))), out)
        self.assertIn("override: unknown reason 'misread'", out)
        _r, out, code = quiet(TOOL.cmd_override, self.root, 'ru_RU', 'term-review', 'glossary/ru_RU.md',
                              [tok(None, 'Hello there')])
        self.assertIsNone(code, out)
        self.assertEqual([('ru_RU', 'Hello there', 'term-review', 'glossary/ru_RU.md')],
                         [(r['lang'], r['msgid'], r['reason'], r['ref']) for r in TOOL.read_overrides(self.root).values()])
        _r, out, code = quiet(TOOL.cmd_import, self.root, RULES, self.up, 'ru_RU',
                              self.sheet('s.jsonl', {'lang': 'ru_RU'},
                                         [{'t': tok(None, 'Hello there'), 'str': 'Здравствуйте'}]))
        self.assertEqual(([(None, 'Hello there')], []), _r, out)
        loader = TOOL.RealLoader(self.root, self.up)
        try:
            loader.set('ru_RU')
            shown = loader.served(TOOL.load_template(self.root)[(None, 'Hello there')])
        finally:
            loader.close()
        self.assertEqual('Здравствуйте', shown)  # Electrum's own text is 'Привет' (UP_RU_FIX)
        bits, out, _code = self.check()
        self.assertEqual(0, bits & 16, out)


class TestMoneyRecord(FixtureTree):  # W5

    def _sheets(self, canary_verdicts):
        rows = [{'t': tok(None, 'Amount sent'), 'variant': 'both', 'sha': 'f' * 64, 'source': 'electrum',
                 'verdict': 'OK', 'referent': 'amount', 'back': 'Sent amount'},
                {'t': tok('Pay|', 'Amount sent'), 'variant': 'both', 'sha': 'e' * 64, 'source': 'electrum',
                 'verdict': 'FLIP', 'referent': 'amount', 'back': 'Received amount'}]
        rows += [{'t': f'c{i}', 'verdict': v} for i, v in enumerate(canary_verdicts)]
        verdicts = self.sheet('b.jsonl', {'lang': 'ru_RU'}, rows)
        canaries = self.sheet('c.jsonl', {'lang': 'ru_RU'}, [{'t': f'c{i}'} for i in range(len(canary_verdicts))])
        return verdicts, canaries

    def test_needs_two_canaries(self):
        v, c = self._sheets(['FLIP'])
        _r, out, code = quiet(TOOL.cmd_money_record, self.root, 'ru_RU', v, c)
        self.assertEqual((1, []), (code, TOOL.read_registry(self.root, 'ru_RU')))
        self.assertIn('1 canaries in the sheet; at least 2 are required', out)

    def test_a_passed_canary_refuses_the_sheet(self):
        v, c = self._sheets(['FLIP', 'OK'])
        _r, out, code = quiet(TOOL.cmd_money_record, self.root, 'ru_RU', v, c)
        self.assertEqual((1, []), (code, TOOL.read_registry(self.root, 'ru_RU')))
        self.assertIn("the judge passed canaries ['c1']", out)

    def test_rows_with_the_sheet_sha(self):
        v, c = self._sheets(['FLIP', 'FLIP'])
        _r, out, code = quiet(TOOL.cmd_money_record, self.root, 'ru_RU', v, c)
        self.assertIsNone(code, out)
        self.assertEqual([(None, 'Amount sent', 'f' * 64, 'OK'), ('Pay|', 'Amount sent', 'e' * 64, 'FLIP')],
                         [(r['msgctxt'], r['msgid'], r['sha'], r['verdict'])
                          for r in TOOL.read_registry(self.root, 'ru_RU')])


class TestCheckBits(FixtureTree):  # W6

    def bits(self, commit=COMMIT_A):
        code, out, exit_code = self.check(commit)
        return code, out

    def test_clean_tree_after_update(self):
        self.classify_all()
        TOOL.write_tsv(TOOL.registry_path(self.root, 'ru_RU'), TOOL.REGISTRY_COLUMNS,
                       [{'msgctxt': k, 'msgid': 'Amount sent', 'variant': 'both', 'sha': sha('Отправленная сумма'),
                         'source': 'electrum', 'verdict': 'OK', 'referent': 'amount', 'back': 'Sent amount'}
                        for k in (None, 'Pay|')], 't')
        code, out = self.bits()
        self.assertEqual(0, code, out)

    def test_lag_line_moves_ignored_new_file_counted(self):
        self.classify_all()
        qml = os.path.join(self.root, 'electrum', 'gui', 'qml', 'components_m3', 'Pay.qml')
        with open(qml, encoding='utf-8') as f:
            src = f.read()
        with open(qml, 'w', encoding='utf-8') as f:
            f.write('// moved\n\n' + src)
        code, out = self.bits()
        self.assertEqual(0, code & 1, out)
        make_tree(self.root, {'electrum/gui/qml/components_m3/Other.qml': "Text { text: qsTranslate('Pay', 'Frozen') }\n"})
        code, out = self.bits()
        self.assertEqual(1, code & 1, out)
        self.assertIn("referenced files changed: ('Pay|', 'Frozen')", out)
        make_tree(self.root, {'electrum/gui/qml/components_m3/New.qml': "Text { text: qsTr('Brand new') }\n"})
        code, out = self.bits()
        self.assertIn("LAG: new in the code: ('New|', 'Brand new')", out)

    def test_unclassified_translated_key(self):
        template = TOOL.load_template(self.root)
        self.keys([('Pay|', 'Amount sent'), (None, 'Amount sent'), (None, 'Receive {} less')],
                  [k for k in template if k not in {('Pay|', 'Amount sent'), (None, 'Amount sent'),
                                                    (None, 'Receive {} less'), ('Pay|', 'Frozen')}])
        code, out = self.bits()
        self.assertEqual(8, code & 8, out)
        self.assertIn("UNCLASSIFIED (bit 8): ('Pay|', 'Frozen')", out)
        self.classify_all()
        code, out = self.bits()
        self.assertEqual(0, code & 8, out)

    def test_bit_4_for_a_new_electrum_money_text_and_2_for_a_fork_one(self):
        self.classify_all()
        code, out = self.bits()
        self.assertEqual(4, code & 6, out)  # Electrum's text of a money key, never checked: 4, not 2
        quiet(TOOL.cmd_override, self.root, 'ru_RU', 'flip', 'test', [tok(None, 'Amount sent')])
        quiet(TOOL.cmd_import, self.root, RULES, self.up, 'ru_RU',
              self.sheet('s.jsonl', {'lang': 'ru_RU'}, [{'t': tok(None, 'Amount sent'), 'str': 'Отправлено'}]))
        code, out = self.bits()
        self.assertEqual(2, code & 2, out)  # the fork's text unchecked
        self.assertIn("MONEY (bit 2): ru_RU: (None, 'Amount sent'): the fork text", out)

    def test_a_flip_verdict_of_the_shown_text_blocks(self):  # round 1, review A-1 (its mutation M2)
        """the judge found Electrum's text wrong (FLIP) and the fix was never imported: the shown text has a verdict,
        it is not a new or unchecked one -> bit 2 (blocks), not 4; a later OK for the same text lifts it"""
        self.classify_all()
        row = {'msgid': 'Amount sent', 'variant': 'both', 'sha': sha('Отправленная сумма'), 'source': 'electrum',
               'verdict': 'FLIP', 'referent': 'amount', 'back': 'Received amount'}
        TOOL.write_tsv(TOOL.registry_path(self.root, 'ru_RU'), TOOL.REGISTRY_COLUMNS,
                       [dict(row, msgctxt=k) for k in (None, 'Pay|')], 't')
        code, out = self.bits()
        self.assertEqual(2, code & 6, out)
        self.assertIn("MONEY (bit 2): ru_RU: (None, 'Amount sent'): the electrum text shown judged FLIP", out)
        TOOL.write_tsv(TOOL.registry_path(self.root, 'ru_RU'), TOOL.REGISTRY_COLUMNS,
                       [dict(row, msgctxt=k) for k in (None, 'Pay|')]
                       + [dict(row, msgctxt=k, verdict='OK', back='Sent amount') for k in (None, 'Pay|')], 't')
        code, out = self.bits()
        self.assertEqual(0, code & 6, out)

    def test_removed_fork_money_entry_is_bit_2_by_history(self):  # E26 b
        self.classify_all()
        quiet(TOOL.cmd_override, self.root, 'ru_RU', 'flip', 'test', [tok(None, 'Amount sent')])
        quiet(TOOL.cmd_import, self.root, RULES, self.up, 'ru_RU',
              self.sheet('s.jsonl', {'lang': 'ru_RU'}, [{'t': tok(None, 'Amount sent'), 'str': 'Отправлено'}]))
        TOOL.write_tsv(TOOL.registry_path(self.root, 'ru_RU'), TOOL.REGISTRY_COLUMNS,
                       [{'msgctxt': k, 'msgid': 'Amount sent', 'variant': 'both', 'sha': sha('Отправлено'),
                         'source': 'fork', 'verdict': 'OK', 'referent': 'amount', 'back': 'Sent'}
                        for k in (None, 'Pay|')], 't')
        code, out = self.bits()
        self.assertEqual(0, code & 6, out)
        po = os.path.join(self.root, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po')
        with open(po, encoding='utf-8') as f:
            text = f.read()
        with open(po, 'w', encoding='utf-8') as f:
            f.write(text.replace('msgstr "Отправлено"', 'msgstr ""'))  # removed past import and revert
        code, out = self.bits()
        self.assertEqual(2, code & 6, out)

    def test_fork_over_electrum_and_the_recorded_commit(self):
        self.classify_all()
        po = os.path.join(self.root, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po')
        with open(po, encoding='utf-8') as f:
            text = f.read()
        with open(po, 'w', encoding='utf-8') as f:  # a fork entry over Electrum's 'Frozen', past import
            f.write(text.replace('msgctxt "Pay|"\nmsgid "Frozen"\nmsgstr ""', 'msgctxt "Pay|"\nmsgid "Frozen"\nmsgstr "Заблокировано"'))
        code, out = self.bits()
        self.assertEqual(16, code & 16, out)
        self.assertIn("OVERRIDE (bit 16): ru_RU: ('Pay|', 'Frozen')", out)
        os.makedirs(TOOL.money_dir(self.root), exist_ok=True)
        with open(TOOL.commit_path(self.root), 'w', encoding='utf-8') as f:
            f.write(COMMIT_B + '\n')  # checked at another commit: Electrum's later translation is a board item
        code, out = self.bits()
        self.assertEqual(0, code & 16, out)
        self.assertIn("board item: ru_RU: ('Pay|', 'Frozen'): Electrum now translates a key the fork filled", out)
        quiet(TOOL.cmd_override, self.root, 'ru_RU', 'kept-over-electrum', 'test', [tok('Pay|', 'Frozen')])
        os.remove(TOOL.commit_path(self.root))
        code, out = self.bits()
        self.assertEqual(0, code & 16, out)

    def test_disagreeing_pair_is_bit_16(self):
        make_tree(self.root, {'electrum/gui/qml/qepay.py': 'x = _("Frozen", context="Pay")\n'})
        quiet(TOOL.cmd_extract, self.root, RULES)
        quiet(TOOL.cmd_merge, self.root)
        self.classify_all()
        po = os.path.join(self.root, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po')
        with open(po, encoding='utf-8') as f:
            text = f.read()
        text = text.replace('msgctxt "Pay"\nmsgid "Frozen"\nmsgstr ""', 'msgctxt "Pay"\nmsgid "Frozen"\nmsgstr "А"')
        text = text.replace('msgctxt "Pay|"\nmsgid "Frozen"\nmsgstr ""', 'msgctxt "Pay|"\nmsgid "Frozen"\nmsgstr "Б"')
        with open(po, 'w', encoding='utf-8') as f:
            f.write(text)
        code, out = self.bits()
        self.assertIn("fork entries 'Pay' and 'Pay|' disagree on 'Frozen'", out)
        self.assertEqual(16, code & 16, out)

    def test_catalog_of_another_commit_is_refused(self):  # E27
        self.classify_all()
        self.write_upstream(UP_RU_FIX, commit=COMMIT_B)
        _r, out, code = self.check(COMMIT_A)
        self.assertEqual(64, code, out)
        self.assertIn('COMMIT is', out)

    def test_record_commit_refuses_a_dirty_state(self):
        self.classify_all()  # Electrum's money text unchecked: bit 4
        _r, out, code = quiet(TOOL.cmd_record_commit, self.root, RULES, self.up, COMMIT_A)
        self.assertEqual(1, code, out)
        self.assertFalse(os.path.exists(TOOL.commit_path(self.root)))
        TOOL.write_tsv(TOOL.registry_path(self.root, 'ru_RU'), TOOL.REGISTRY_COLUMNS,
                       [{'msgctxt': k, 'msgid': 'Amount sent', 'variant': 'both', 'sha': sha('Отправленная сумма'),
                         'source': 'electrum', 'verdict': 'OK', 'referent': 'amount', 'back': 'Sent amount'}
                        for k in (None, 'Pay|')], 't')
        _r, out, code = quiet(TOOL.cmd_record_commit, self.root, RULES, self.up, COMMIT_A)
        self.assertIsNone(code, out)
        with open(TOOL.commit_path(self.root), encoding='utf-8') as f:
            self.assertEqual(COMMIT_A, f.read().strip())

    def test_a_lost_translation_is_bit_32(self):  # round 1, review B-F3 (its mutation M1)
        """record-commit writes what each language shows translated; a translation erased later (past import and
        revert) is bit 32 at the recorded commit and refuses a new record; at another commit it is a board item"""
        self.classify_all()
        TOOL.write_tsv(TOOL.registry_path(self.root, 'ru_RU'), TOOL.REGISTRY_COLUMNS,
                       [{'msgctxt': k, 'msgid': 'Amount sent', 'variant': 'both', 'sha': sha('Отправленная сумма'),
                         'source': 'electrum', 'verdict': 'OK', 'referent': 'amount', 'back': 'Sent amount'}
                        for k in (None, 'Pay|')], 't')
        quiet(TOOL.cmd_import, self.root, RULES, self.up, 'ru_RU',
              self.sheet('s.jsonl', {'lang': 'ru_RU'},
                         [{'t': tok('Pay|', '%1 coin'), 'strs': ['%1 монета', '%1 монеты', '%1 монет']}]))
        _r, out, code = quiet(TOOL.cmd_record_commit, self.root, RULES, self.up, COMMIT_A)
        self.assertIsNone(code, out)
        self.assertEqual({'ru_RU'}, TOOL.read_translated(self.root)[tok('Pay|', '%1 coin')])
        code, out = self.bits()
        self.assertEqual(0, code, out)
        po = os.path.join(self.root, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po')
        with open(po, encoding='utf-8') as f:
            text = f.read()
        with open(po, 'w', encoding='utf-8') as f:
            f.write(text.replace('msgstr[0] "%1 монета"\nmsgstr[1] "%1 монеты"\nmsgstr[2] "%1 монет"',
                                 'msgstr[0] ""\nmsgstr[1] ""\nmsgstr[2] ""'))  # erased past import and revert
        code, out = self.bits()
        self.assertEqual(32, code, out)
        self.assertIn("LOST (bit 32): ru_RU: ('Pay|', '%1 coin'): translated at the recorded state, shown in English now",
                      out)
        _r, out, code = quiet(TOOL.cmd_record_commit, self.root, RULES, self.up, COMMIT_A)
        self.assertEqual((1, True), (code, 'record-commit: the check gives bits 32;' in out), out)
        with open(TOOL.commit_path(self.root), 'w', encoding='utf-8') as f:
            f.write(COMMIT_B + '\n')
        code, out = self.bits()
        self.assertEqual(0, code & 32, out)
        self.assertIn("board item: ru_RU: ('Pay|', '%1 coin'): translated at the recorded state, shown in English now at "
                      "another Electrum commit", out)

    def test_a_star_row_claims_every_language(self):  # round 1: closes the hole of the round's own mutation
        """a row "*" of translated-keys.tsv (the shipped file is all "*") claims every selectable language: the key
        translated only in ru_RU here is a loss in de_DE, and the row is written back as "*" """
        self.classify_all()
        TOOL.write_tsv(TOOL.registry_path(self.root, 'ru_RU'), TOOL.REGISTRY_COLUMNS,
                       [{'msgctxt': k, 'msgid': 'Amount sent', 'variant': 'both', 'sha': sha('Отправленная сумма'),
                         'source': 'electrum', 'verdict': 'OK', 'referent': 'amount', 'back': 'Sent amount'}
                        for k in (None, 'Pay|')], 't')
        quiet(TOOL.cmd_import, self.root, RULES, self.up, 'ru_RU',
              self.sheet('s.jsonl', {'lang': 'ru_RU'},
                         [{'t': tok('Pay|', '%1 coin'), 'strs': ['%1 монета', '%1 монеты', '%1 монет']}]))
        TOOL.write_translated(self.root, TOOL.load_template(self.root), {('Pay|', '%1 coin'): set(TOOL.PLURAL_FORMS)})
        with open(TOOL.translated_path(self.root), encoding='utf-8') as f:
            self.assertEqual(['token\tlangs', tok('Pay|', '%1 coin') + '\t*'],
                             [ln.rstrip('\n') for ln in f if not ln.startswith('#')])
        code, out = self.bits()
        self.assertEqual(32, code, out)
        self.assertIn("LOST (bit 32): de_DE: ('Pay|', '%1 coin')", out)
        self.assertNotIn("LOST (bit 32): ru_RU:", out)

    def test_record_commit_refuses_an_unclassified_key(self):  # d6 small item: bit 8 refuses too
        self.classify_all()
        TOOL.write_tsv(TOOL.registry_path(self.root, 'ru_RU'), TOOL.REGISTRY_COLUMNS,
                       [{'msgctxt': k, 'msgid': 'Amount sent', 'variant': 'both', 'sha': sha('Отправленная сумма'),
                         'source': 'electrum', 'verdict': 'OK', 'referent': 'amount', 'back': 'Sent amount'}
                        for k in (None, 'Pay|')], 't')
        keys = TOOL.read_keys(self.root)
        dropped = next(k for k, r in keys.items() if r['money'] == '0')
        del keys[dropped]
        TOOL.write_tsv(TOOL.keys_path(self.root), TOOL.KEYS_COLUMNS, list(keys.values()), TOOL.KEYS_COMMENT)
        _r, out, code = quiet(TOOL.cmd_record_commit, self.root, RULES, self.up, COMMIT_A)
        self.assertEqual((1, True), (code, 'record-commit: the check gives bits 8;' in out), out)
        self.assertFalse(os.path.exists(TOOL.commit_path(self.root)))


class TestPins(FixtureTree):  # W7

    def _pin(self, ru_text):
        self.write_upstream([dict(id='Hello there', str=ru_text)] + UP_RU_FIX[1:])
        po = os.path.join(self.root, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po')
        with open(po, encoding='utf-8') as f:
            text = f.read()
        with open(po, 'w', encoding='utf-8') as f:
            f.write(text.replace('msgid "Hello there"\nmsgstr ""', 'msgid "Hello there"\nmsgstr "Hello there"')
                    .replace('msgctxt "Pay|"\nmsgid "%1 coin"\nmsgid_plural "%1 coins"\nmsgstr[0] ""\nmsgstr[1] ""\n'
                             'msgstr[2] ""', 'msgctxt "Pay|"\nmsgid "%1 coin"\nmsgid_plural "%1 coins"\n'
                             'msgstr[0] "%1 монета"\nmsgstr[1] "%1 монеты"\nmsgstr[2] "%1 монет"'))
        _r, out, code = quiet(TOOL.report_overrides, self.root, self.up, TOOL.load_template(self.root), {}, COMMIT_A)
        return out

    def test_pin_is_reported_with_electrums_current_text(self):
        self.assertIn("pin: ru_RU: (None, 'Hello there'): the fork shows English over Electrum's current text "
                      "'Привет'", self._pin('Привет'))
        self.assertIn("current text 'Здравствуйте'", self._pin('Здравствуйте'))

    def test_identity_is_not_a_pin(self):
        out = self._pin('Hello there')  # Electrum's entry equals English: not a translation
        self.assertNotIn('pin:', out)
        self.assertIn('pins 0, identities 1', out)

    def test_copy_of_electrum_is_warned(self):
        self.write_upstream(UP_RU_FIX)
        po = os.path.join(self.root, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po')
        with open(po, encoding='utf-8') as f:
            text = f.read()
        with open(po, 'w', encoding='utf-8') as f:
            f.write(text.replace('msgid "Hello there"\nmsgstr ""', 'msgid "Hello there"\nmsgstr "Привет"'))
        _r, out, code = quiet(TOOL.report_overrides, self.root, self.up, TOOL.load_template(self.root), {}, COMMIT_A)
        self.assertIn("warning: ru_RU: (None, 'Hello there'): the fork entry copies Electrum's text 'Привет'", out)

    def test_pin_row_stays_in_the_admitted_list(self):
        self._pin('Привет')
        quiet(TOOL.cmd_check_upstream, self.root, RULES, self.up)
        with open(os.path.join(self.root, 'contrib', 'platurum', 'locale', 'newly-admitted.tsv'), encoding='utf-8') as f:
            rows = [ln.rstrip('\n') for ln in f if not ln.startswith('#')]
        self.assertEqual(['lang\tmsgctxt\tmsgid\tmsgstr\tmoney\tpinned', 'ru_RU\t\tHello there\tПривет\t0\t1'], rows)


class TestCommittedCatalog(unittest.TestCase):  # W8
    """linter (reads the committed contrib/platurum/locale files as text, through the shipped parser and loader)"""

    def test_language_files_carry_no_references(self):
        for lang in TOOL.PLURAL_FORMS:
            with self.subTest(lang=lang):
                with open(os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po', f'{lang}.po'), encoding='utf-8') as f:
                    self.assertFalse(any(ln.startswith('#:') for ln in f))

    def test_every_plural_entry_is_translated_in_every_language(self):
        for lang in TOOL.PLURAL_FORMS:
            _h, entries = TOOL.parse_po(os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po', f'{lang}.po'))
            missing = [e.id for e in entries if e.is_plural and not e.obsolete and not e.translated()]
            with self.subTest(lang=lang):
                self.assertEqual([], missing)

    def test_no_english_copied_into_a_fork_entry(self):
        """the shipped checker's identity warning, minus the reviewed glossary/identity-ok.tsv"""
        for lang in TOOL.PLURAL_FORMS:
            path = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po', f'{lang}.po')
            _errors, warnings = TOOL.check_language_file(RULES, lang, path)
            copied = [w for w in warnings if w.endswith('identity translation (the English source copied)')]
            with self.subTest(lang=lang):
                self.assertEqual([], copied)

    def test_a_reviewed_identity_is_not_warned_and_another_is(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'po'))
            os.makedirs(os.path.join(tmp, 'glossary'))
            path = os.path.join(tmp, 'po', 'cs_CZ.po')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(po_text([dict(id='Proxy server:', str='Proxy server:'), dict(id='Open the wallet', str='Open the wallet')],
                                TOOL.PLURAL_FORMS['cs_CZ'], 'cs_CZ'))
            with open(os.path.join(tmp, 'glossary', 'identity-ok.tsv'), 'w', encoding='utf-8') as f:
                f.write('lang\tmsgctxt\tmsgid\treason\ncs_CZ\t\tProxy server:\tCzech writes it the same\n')
            _e, warnings = TOOL.check_language_file(RULES, 'cs_CZ', path)
        self.assertEqual(["cs_CZ: 'Open the wallet': identity translation (the English source copied)"], warnings)

    def test_every_money_text_of_the_fork_is_checked(self):
        problems = TOOL.money_lint(ROOT)
        print(f'W8: money / classification problems of the committed catalog: {len(problems)}')
        self.assertEqual([], problems[:20])
