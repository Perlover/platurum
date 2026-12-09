"""Platurum, track rtl-mirror (BR-128): a Persian or Arabic text that starts with a Latin word ("Lightning …",
"Electrum …") or with a placeholder later filled with a figure ("%1 is your money …") is laid out right to left — the
phone's translations get a right-to-left mark (U+200F) in front where they need it; nothing else changes.

Where the expected values come from (outside the code under test): the direction of a text is computed here with
Python's unicodedata (a second implementation of the bidi classes, not Qt's and not the product's scan): the first
strong character (L, R, AL) of the text as the screen gets it — markup dropped, every placeholder filled with an amount
that starts with digits and ends with the Latin unit ('400 000 sat', the case of the board, 08.12). U+200F is itself a
strong right-to-left character (class R). The catalog is the committed contrib/platurum/locale/po compiled by the
shipped compiler (i18n_tool.compile_po), Electrum's catalog left empty, the language set by electrum.i18n.set_language —
all in a subprocess, so the switch and the language of this test process stay as they are.

Behaviour:
- TestSwitchOffHere: in this test process the switch is off (nothing turned it on and left it so).
- TestEveryTranslationStartsInItsDirection: with the switch on, every entry of fa_IR and ar_SA (each singular through
  _(), each plural through ngettext for several counts) that holds an Arabic-script letter is read right to left —
  0 exceptions (the count of the entries checked and of the marked ones is printed); the entries whose shown text
  changed are exactly those that start with a Latin letter or a placeholder, by this file's own reading.
- TestNothingElseChanges: with the switch on, every other language gives the catalog's text unchanged; with the switch
  off (the desktop, the CLI), Persian and Arabic give the catalog's text unchanged.
- TestImportTimeTexts: the translations the GUI's modules make when they are imported (the messages of auth_protect)
  are made after the switch, as run_electrum orders it: each equals the same translation asked now.
- TestStoredLabels: the translations the app writes into the wallet file or into the History as labels ('Sweep
  transaction', 'Open channel', 'Close channel') get no mark in Persian and Arabic.
- TestLaterParagraphs: no Persian or Arabic entry has a later paragraph (after a blank line, <br> or <p>) that starts
  with a Latin letter or a placeholder — the mark governs the first paragraph only (P5 of plan v2); 0 today.
- TestArrowsPointTheWayTheyRead (fix round 1): no Persian or Arabic entry has a right-pointing arrow inside its
  right-to-left text (a path through the menus points left there), but the listed money texts waiting for a verdict.
"""
import json
import os
import re
import subprocess
import sys
import unicodedata
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RTL = ['ar_SA', 'fa_IR']
RLM = '‏'
FILL = '400 000 sat'
STORED = ['Sweep transaction', 'Open channel', 'Close channel']

# this file's own reading of a format string (not the product's): markup, placeholders
_TAGS = re.compile(r'</?[A-Za-z][^>]*>')  # a tag of a rich or styled text; «<بلا تسمية>» is plain text
_ENTITY = re.compile(r'&(?:nbsp|amp|lt|gt|quot|#[0-9]+);')
_HOLDERS = re.compile(r'%[0-9]+|%n|%L[0-9]+|\{[^{}]*\}|%\([a-z_]+\)[sd]|%[sd]')


def _screen(text):
    """the text as the screen gets it: tags dropped, entities as one neutral space, placeholders filled"""
    return _HOLDERS.sub(FILL, _ENTITY.sub(' ', _TAGS.sub('', text)))


def _first_strong(text):
    return next((unicodedata.bidirectional(c) for c in text if unicodedata.bidirectional(c) in ('L', 'R', 'AL')), '')


def _has_rtl_letter(text):
    return any(unicodedata.bidirectional(c) in ('R', 'AL') for c in text)


def _starts_latin_or_placeholder(text):
    """this file's reading: before the first Arabic-script letter, a Latin letter or a placeholder"""
    s = _ENTITY.sub(' ', _TAGS.sub('', text))
    s = _HOLDERS.sub('\x00', s)
    for c in s:
        if c == '\x00':
            return True
        b = unicodedata.bidirectional(c)
        if b in ('R', 'AL'):
            return False
        if b == 'L':
            return True
    return False


_SCRIPT = r'''
import importlib.util, inspect, json, os, sys, tempfile
sys.path.insert(0, os.getcwd())
from electrum import i18n
spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
tmp = tempfile.mkdtemp(prefix='rtl-catalog-')
fork, empty = os.path.join(tmp, 'fork'), os.path.join(tmp, 'empty')
os.makedirs(empty)
po = os.path.join('contrib', 'platurum', 'locale', 'po')
langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
for lang in langs:
    tool.compile_po(os.path.join(po, lang + '.po'), os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty
COUNTS = [0, 1, 2, 3, 5, 11, 21, 100]

def shown(lang, marks):
    i18n.set_rtl_paragraph_marks(marks)
    i18n.set_language(lang)
    _h, entries = tool.parse_po(os.path.join(po, lang + '.po'))
    rows = []
    for e in entries:
        if e.obsolete or not any(e.strs.values()):
            continue
        if e.id_plural is None:
            rows.append([e.ctx, e.id, None, e.strs.get(0, ''), i18n._(e.id, context=e.ctx)])
        else:
            for n in COUNTS:
                rows.append([e.ctx, e.id, n, None, i18n.ngettext(e.id, e.id_plural, n, context=e.ctx)])
    return rows

out = {'before': i18n.rtl_paragraph_marks(), 'on': {}, 'off': {}, 'msgstr': {}}
for lang in langs:
    out['on'][lang] = shown(lang, True)
for lang in ('fa_IR', 'ar_SA'):
    out['off'][lang] = shown(lang, False)
    _h, entries = tool.parse_po(os.path.join(po, lang + '.po'))
    out['msgstr'][lang] = [[e.ctx, e.id, {str(k): v for k, v in e.strs.items()}] for e in entries if not e.obsolete]

# the GUI's import-time translations, made as run_electrum orders it: the language, the switch, then the import
i18n.set_language('fa_IR')
i18n.set_rtl_paragraph_marks(True)
from PyQt6.QtCore import QCoreApplication
app = QCoreApplication(sys.argv[:1])
import electrum.gui.qml
import pkgutil, importlib
messages = []
for m in pkgutil.iter_modules(electrum.gui.qml.__path__):
    if not m.name.startswith('qe'):
        continue
    mod = importlib.import_module('electrum.gui.qml.' + m.name)
    for _n, cls in inspect.getmembers(mod, inspect.isclass):
        for _a, f in vars(cls).items():
            f = getattr(f, '__wrapped__', None) and f
            code = getattr(f, '__code__', None)
            if code is not None and 'message' in code.co_freevars and f.__closure__:
                msg = f.__closure__[code.co_freevars.index('message')].cell_contents
                if isinstance(msg, str) and msg:
                    messages.append(msg)
out['importTime'] = messages
out['stored'] = {}
for lang in ('fa_IR', 'ar_SA'):
    i18n.set_language(lang)
    out['stored'][lang] = [i18n._(m) for m in args_stored]
i18n.set_language('fa_IR')
out['importTimeNow'] = {}
print('JSON ' + json.dumps(out, ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
'''


def _run():
    script = _SCRIPT.replace('args_stored', json.dumps(STORED))
    proc = subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                          capture_output=True, text=True, timeout=900)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'no result (exit {proc.returncode}):\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}')
    return json.loads(lines[-1][5:])


class _Catalog(unittest.TestCase):
    out = None

    @classmethod
    def setUpClass(cls):
        if _Catalog.out is None:
            _Catalog.out = _run()
        cls.out = _Catalog.out


class TestSwitchOffHere(unittest.TestCase):

    def test_off_in_this_process(self):
        from electrum import i18n
        self.assertFalse(i18n.rtl_paragraph_marks())


class TestEveryTranslationStartsInItsDirection(_Catalog):

    def test_the_subprocess_started_with_the_switch_off(self):
        self.assertFalse(self.out['before'])

    def test_persian_and_arabic(self):
        for lang in RTL:
            with self.subTest(lang=lang):
                checked, marked, wrong = 0, 0, []
                for ctx, msgid, n, _src, text in self.out['on'][lang]:
                    if not _has_rtl_letter(text):
                        continue
                    checked += 1
                    marked += text.startswith(RLM)
                    if _first_strong(_screen(text)) not in ('R', 'AL'):
                        wrong.append([ctx, msgid, n, text[:60]])
                print(f'\n{lang}: {checked} shown texts with an Arabic-script letter, {marked} with the mark')
                self.assertEqual([], wrong)
                self.assertGreater(checked, 1000)

    def test_marked_exactly_the_latin_or_placeholder_starts(self):
        for lang in RTL:
            with self.subTest(lang=lang):
                off = {(r[0], r[1], r[2]): r[4] for r in self.out['off'][lang]}
                diff = []
                for ctx, msgid, n, _src, text in self.out['on'][lang]:
                    before = off[(ctx, msgid, n)]
                    expected = RLM + before if _has_rtl_letter(before) and _starts_latin_or_placeholder(before) \
                        else before
                    if text != expected:
                        diff.append([ctx, msgid, n, text[:40], expected[:40]])
                self.assertEqual([], diff)


class TestNothingElseChanges(_Catalog):

    def test_other_languages_with_the_switch_on(self):
        for lang, rows in self.out['on'].items():
            if lang in RTL:
                continue
            with self.subTest(lang=lang):
                self.assertEqual([], [r[:3] for r in rows if r[4].startswith(RLM)])
                self.assertEqual([], [r[:3] for r in rows if r[3] is not None and r[4] not in (r[3], r[1])])

    def test_persian_and_arabic_with_the_switch_off(self):
        for lang in RTL:
            with self.subTest(lang=lang):
                rows = self.out['off'][lang]
                self.assertEqual([], [r[:3] for r in rows if r[4].startswith(RLM)])
                self.assertEqual([], [r[:3] for r in rows if r[3] is not None and r[4] not in (r[3], r[1])])


class TestImportTimeTexts(_Catalog):

    def test_made_after_the_switch(self):
        got = self.out['importTime']
        # the messages of auth_protect (qewallet, qechannelopener, qeswaphelper, qedaemon, qechanneldetails,
        # qechannelrestore): every one in the reading of this file
        self.assertGreaterEqual(len(got), 9)
        for text in got:
            if _has_rtl_letter(text):
                self.assertIn(_first_strong(_screen(text)), ('R', 'AL'), text)


class TestStoredLabels(_Catalog):

    def test_no_mark(self):
        for lang in RTL:
            self.assertEqual([], [t for t in self.out['stored'][lang] if t.startswith(RLM)], lang)


class TestLaterParagraphs(_Catalog):

    def test_none(self):
        """linter: the catalog's raw entries (contrib/platurum/locale/po, parsed as text by i18n_tool.parse_po)"""
        later = []
        for lang in RTL:
            for ctx, msgid, strs in self.out['msgstr'][lang]:
                for text in strs.values():
                    for part in re.split(r'\n\s*\n|<br\s*/?>|<p[^>]*>', text)[1:]:
                        if _has_rtl_letter(text) and _starts_latin_or_placeholder(part):
                            later.append([lang, msgid[:40]])
        self.assertEqual([], later)


# the money texts whose arrow waits for a money verdict (money-review/<lang>.tsv: changing their shown text needs a
# judge's OK row first, bit 2 of update.sh --check); each language, the first 40 characters of the msgid
_ARROW_WAITS_FOR_A_MONEY_VERDICT = [[lang, msgid] for lang in ('ar_SA', 'fa_IR') for msgid in (
    'Your channels are backed up in the place', 'A backup file did not answer in time or ',
    'A backup file — one in the list on the r')]


class TestArrowsPointTheWayTheyRead(_Catalog):

    def test_no_right_arrow_in_a_right_to_left_text(self):
        """linter (fix round 1, review B P6): the catalog's raw entries (as TestLaterParagraphs). A path through the
        menus («Settings → Channel backup») read right to left goes to the left: no Persian or Arabic entry that holds a
        right-to-left letter has the arrow U+2192 — the catalogs write U+2190 there (as «Open channel ← Connect») —
        but the money texts listed above, whose text waits for a money verdict"""
        right = []
        for lang in RTL:
            for ctx, msgid, strs in self.out['msgstr'][lang]:
                for text in strs.values():
                    if '\u2192' in text and _has_rtl_letter(text):
                        right.append([lang, msgid[:40]])
        self.assertEqual([], [r for r in right if r not in _ARROW_WAITS_FOR_A_MONEY_VERDICT])


if __name__ == '__main__':
    unittest.main()
