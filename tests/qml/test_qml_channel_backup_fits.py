"""Platurum, BR-294: the texts of «Channel backup» (the page) and of the place sheet are never cut — they wrap; the
translations are not shortened, the layout gives them the lines (rule of the app: no "…", no line cap that hides text).

Behaviour, over the REAL ChannelBackupPage.qml and ChannelBackupSheet.qml as tests/qml/test_qml_channel_backup_ui.py
loads them (its scene and its script: the app's style, the real QEConfig for the text size and the theme, the app's
translator over the shipped catalogue, the state and rows computed by the real qechannelbackup), run here in LANGS (the
languages with the longest texts), at the text sizes and themes of RUNS. The scene is extended to report every DRAWN
text item (a visible item with a lineCount): the text it draws and Qt's `truncated`. A drawn text counts as CUT when
- Qt marks it `truncated` (elided on one line, or cut by maximumLineCount), or
- it ends in «…» and no text of the catalogue ends so: M3ListItem shortens a headline of more than one line (and, with
  supportingEllipsis, its supporting text) itself, to a beginning with «…», and hands THAT to the drawn text, which Qt
  does not mark `truncated`. The texts that end in «…» themselves (a «Checking the file…») are the catalogue's: the
  template's source strings and the translations of LANGS, read with the catalogue tool's own parser (a placeholder
  of such a text stands for any value). The catalogue is the oracle of "whole" here, not the code measured (the layout).
Measured:
- no drawn text of the page, and (a separate subtest) none of the sheet, is cut, in every language, size, theme and
  state of the runs, before and after the Syncthing answer;
- the rows the item names are on the screen WHOLE, in their shipped translation: «Add another file» (page and sheet),
  «Share the backup» and its explanation (page);
- nothing of the page or of the sheet reaches past the window's width (the shared scene's measure) in these languages.
Expected texts: the catalogue's translations, written here by hand from contrib/platurum/locale/po (WHOLE).
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

from . import test_qml_channel_backup_ui as ui

RUNS = [(s, t) for s in (100, 150) for t in ('light', 'dark')]
LANGS = ('en_UK', 'ru_RU', 'de_DE', 'el_GR', 'uk_UA')
STATES = 3   # the shared script's states (ui._SCRIPT: `for i in range(3)`)
# (page «Add another file», page «Share the backup», its explanation, sheet «Add another file»)
WHOLE = {
    'en_UK': ('Add another file', 'Share the backup',
              'A file, a string or a QR code, to any app. Does not count as saved.'),
    'ru_RU': ('Добавить ещё файл', 'Поделиться копией',
              'Файл, строка или QR-код — в любую программу. Не считается сохранением.'),
    'de_DE': ('Weitere Datei hinzufügen', 'Backup teilen',
              'Als Datei, Text oder QR-Code an eine beliebige App. Gilt nicht als gespeichert.'),
    'el_GR': ('Προσθήκη άλλου αρχείου', 'Κοινοποίηση αντιγράφου ασφαλείας',
              'Αρχείο, κείμενο ή κωδικός QR, σε οποιαδήποτε εφαρμογή. Δεν μετράει ως αποθήκευση.'),
    'uk_UA': ('Додати ще файл', 'Поширити копію',
              'Файл, рядок або QR-код — у будь-який застосунок. Не вважається збереженням.'),
}

# the shared scene, extended: every drawn text item with its `truncated`
_EDITS = [
    ("        var texts = []\n", "        var texts = []\n        var drawn = []\n"),
    ("                if (c.text !== undefined && ('' + c.text) !== '') texts.push('' + c.text)\n",
     "                if (c.text !== undefined && ('' + c.text) !== '') texts.push('' + c.text)\n"
     "                if (c.lineCount !== undefined && c.text !== undefined && ('' + c.text) !== '')\n"
     "                    drawn.push({ text: '' + c.text, truncated: c.truncated === true, lines: c.lineCount })\n"),
    ("        return { bad: bad, texts: texts }\n", "        return { bad: bad, texts: texts, drawn: drawn }\n"),
    ("{ bad: [], texts: [] }", "{ bad: [], texts: [], drawn: [] }"),
    ("            pageBad: po.bad, sheetBad: so.bad,", "            pageBad: po.bad, sheetBad: so.bad, pageDrawn: po.drawn, sheetDrawn: so.drawn,"),
]


def run(setting, theme):
    scene_text = ui._SCENE
    for old, new in _EDITS:
        assert scene_text.count(old) == 1, old
        scene_text = scene_text.replace(old, new)
    assert ui._SCRIPT.count('for i in range(%d):' % STATES) == 1
    with tempfile.TemporaryDirectory(prefix='backup-fits-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(scene_text)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=ui.M3, scene=scene, setting=setting, theme=theme, langs=list(LANGS)), f)
        proc = subprocess.run([sys.executable, '-c', ui._SCRIPT, argf], capture_output=True, text=True, cwd=ui.ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=900)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


def _catalogue_ellipsis_texts(langs=LANGS):
    """the catalogue's texts that end in «…» themselves (the template's source strings, the translations of `langs`),
    each as a pattern: a placeholder ({}, {name}, %1) stands for any value"""
    locale = os.path.join(ui.ROOT, 'contrib', 'platurum', 'locale')
    spec = importlib.util.spec_from_file_location('platurum_i18n_tool', os.path.join(locale, 'i18n_tool.py'))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    files = [os.path.join(locale, 'platurum.pot')] + [os.path.join(locale, 'po', lang + '.po') for lang in langs
                                                       if os.path.exists(os.path.join(locale, 'po', lang + '.po'))]
    texts = set()
    for path in files:
        _header, entries = tool.parse_po(path)
        for e in entries:
            if not e.obsolete:
                texts.update(t for t in (e.id, e.id_plural, *e.strs.values()) if t and t.endswith('…'))
    return [re.compile(re.sub(r'\\\{\w*\\\}|%\d', '.+', re.escape(t)) + r'\Z', re.S) for t in sorted(texts)]


_WHOLE_ELLIPSIS = _catalogue_ellipsis_texts()


def cut(drawn):
    """the drawn texts that are cut (their beginnings): Qt's `truncated`, or a «…» at the end that no text of the
    catalogue has there"""
    return [d['text'][:60] for d in drawn
            if d['truncated'] or (d['text'].endswith('…') and not any(p.match(d['text']) for p in _WHOLE_ELLIPSIS))]


class TestChannelBackupTextsWhole(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {key: run(*key) for key in RUNS}

    def views(self):
        for key, r in self.runs.items():
            self.assertIsInstance(r, list, r)
            self.assertEqual(len(LANGS) * STATES + 1, len(r))   # + the page's switch
            for one in r[:-1]:
                for phase in ('before', 'after'):
                    yield key, one, phase, one[phase]

    def test_no_drawn_text_is_cut(self):
        n = 0
        for key, one, phase, v in self.views():
            n += 1   # the views measured (every language, size, theme, state, phase)
            # the page and the sheet in subtests of their own: a cut on the page does not hide one in the sheet
            with self.subTest(key=key, lang=one['lang'], state=one['state'], phase=phase, where='page'):
                self.assertEqual([], cut(v['pageDrawn']))
            with self.subTest(key=key, lang=one['lang'], state=one['state'], phase=phase, where='sheet'):
                self.assertEqual([], cut(v['sheetDrawn']))
        self.assertEqual(len(RUNS) * len(LANGS) * STATES * 2, n)

    def test_the_rows_are_drawn_whole(self):
        for key, one, phase, v in self.views():
            add, share, why = WHOLE[one['lang']]
            page = [d['text'] for d in v['pageDrawn']]
            sheet = [d['text'] for d in v['sheetDrawn']]
            with self.subTest(key=key, lang=one['lang'], state=one['state'], phase=phase):
                self.assertEqual((1, 1, 1), (page.count(add), page.count(share), page.count(why)))
                self.assertEqual(1, sheet.count(add))

    def test_nothing_past_the_window(self):
        for key, one, phase, v in self.views():
            with self.subTest(key=key, lang=one['lang'], state=one['state'], phase=phase):
                self.assertEqual(([], []), (v['pageBad'], v['sheetBad']))


class TestTheCutDetector(unittest.TestCase):

    def test_cut(self):
        """the rule of `cut` on hand-written items, with the catalogue's own «…» texts as its oracle (no scene)"""
        drawn = [dict(text='Add another file', truncated=False), dict(text='Weitere Datei hinzuf…', truncated=False),
                 dict(text='Share the backup', truncated=True), dict(text='Checking the file…', truncated=False),
                 dict(text='Close 3 channels and get the funds back…', truncated=False),
                 dict(text='Close 3 channels and get the funds…', truncated=False)]
        self.assertEqual(['Weitere Datei hinzuf…', 'Share the backup', 'Close 3 channels and get the funds…'],
                         cut(drawn))


if __name__ == '__main__':
    unittest.main()
