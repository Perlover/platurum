"""Platurum, BR-231 (track ui-batch-104): in Settings on a 360 dp phone the switch row «Write a log file, to send it to
the developers if something goes wrong» shows its WHOLE name — wrapped onto as many lines as it needs, never shortened
with «…» — in Russian and in the two other languages whose name of this row takes the most lines, at the normal size
(×1) and at the largest (×3: the phone's font 2.0 × «Text size» 150 %).

The defect (base fb505de17): the row was declared with headlineMaxLines: 3, and M3ListItem shortens a headline that
does not fit its lines to the longest beginning that fits with «…» (BR-60) — the Russian name did not fit three lines.

Behaviour, over the REAL SettingsTab in the scene of tests/qml/test_qml_full_log.py (the product's QEAppController over
a real QEConfig for the text size, the app's translator over the fork's catalogue compiled by its own tool, isAndroid
true: the row is an Android row), with two additions of this file: the phone's font size, read by the product's
QEAppController.systemFontScale from Android's Configuration.fontScale, comes from a stand-in of the Android activity
holding the run's number; and the scene function freeLines, which lays out a text in a free Text item of the SAME font
and width as the row's headline item, with no line limit and no elide — a second layout, not the one under test. Per
language and size the cell asserts:
- the theme's text scale is the run's (×1 or ×3), read back from M3Theme, so ×3 is proven by the run itself;
- the row's headline item shows the full name, typed here by hand from the catalogue (NAMES), and Qt has cut nothing
  (`truncated` false);
- it is laid out on exactly the lines the free layout needs for the full name;
- the headline item lies inside the row (its bottom above the row's bottom);
and, so that the case is produced and not assumed: at ×3 every name of NAMES needs more than the three lines of the
base's limit (free layout).
Expected values: the names are the catalogue's texts typed by hand; the scales are typed by hand.
Which languages: see the comment above NAMES (the measurement behind the choice, with its snapshot).
"""
import json
import os
import subprocess
import sys
import tempfile
import shutil
import unittest

from . import test_qml_full_log as fl

# the name of the row in Russian and in the two other languages whose name takes the most lines (contrib/platurum/locale
# /po, typed by hand)
NAMES = {
    'ru_RU': 'Записывать журнал в файл, чтобы отправить его разработчикам, если что-то пойдёт не так',
    'hy_AM': 'Գրել մատյանի ֆայլ՝ այն մշակողներին ուղարկելու համար, եթե ինչ-որ բան սխալ գնա',
    'ky_KG': 'Бир нерсе туура эмес болуп калса, иштеп чыгуучуларга жөнөтүү үчүн журнал файлын жазуу',
    # a stress case: the test image draws Tamil as boxes wider than letters (no Tamil font, as
    # test_qml_backup_page_fits notes), so its lines say nothing of a phone — but it is the most lines of all
    'ta_IN': 'ஏதேனும் தவறு நடந்தால் டெவலப்பர்களுக்கு அனுப்ப, பதிவுக் கோப்பை எழுது',
}
# Which languages: the free layout's lines of the name of this row in every language of contrib/platurum/locale/po and
# en_UK, in the row's headline font and width (freeLines), measured by this track's probe on fb505de17: at ×1 ta_IN 7,
# hy_AM 5, ky_KG 5, then ru_RU and others 4; at ×3 ta_IN 19, hy_AM 15, ky_KG 14, then ru_RU, bg_BG, nl_NL, pt_PT, uk_UA
# 13 — so hy_AM and ky_KG are the two longest besides ru_RU (and Tamil, kept as the stress case above)
# (phone font size, «Text size» %) → the theme's text scale, by hand
SIZES = {(1.0, 100): 1.0, (2.0, 150): 3.0}
# the base's limit of lines of this row (fb505de17, SettingsTab.qml)
BASE_LIMIT = 3

_ANCHOR = '    // the name of a row as the row shows it'
_EXTRA = r'''
    // Platurum, BR-231: the row whose name is `headline`, its headline item as laid out, and the lines each text of
    // `texts` takes in a free Text of the same font and width (no line limit, no elide)
    function freeLines(headline, textsJson) {
        var row = _find(tab, headline)
        if (!row)
            return JSON.stringify({ found: false })
        _reveal(row)
        var item = null
        ;(function walk(it) {
            if (item || !it) return
            if (it.lineCount !== undefined && it.truncated !== undefined && it.text !== '' && it.visible) { item = it; return }
            var kids = it.children || []
            for (var i = 0; i < kids.length; i++) walk(kids[i])
        })(row.contentItem)
        var probe = Qt.createQmlObject('import QtQuick; Text { visible: false; wrapMode: Text.Wrap; textFormat: Text.PlainText }', app)
        probe.font = item.font
        probe.lineHeightMode = item.lineHeightMode
        probe.lineHeight = item.lineHeight
        probe.width = item.width
        var texts = JSON.parse(textsJson), free = {}
        for (var k in texts) { probe.text = texts[k]; free[k] = probe.lineCount }
        probe.destroy()
        var ib = _box(item), rb = _box(row)
        return JSON.stringify({ found: true, scale: m3.textScale, shown: item.text, truncated: item.truncated,
                                lines: item.lineCount, item: ib, row: rb, free: free })
    }

'''
_SCENE = fl._SCENE.replace(_ANCHOR, _EXTRA + _ANCHOR)

_FONT_AT = 'config = QEConfig(sc)\n'
_FONT = r'''
if 'font' in args:  # the phone's font size: what QEAppController.systemFontScale reads on Android
    class _Configuration:
        fontScale = args['font']
    class _Resources:
        def getConfiguration(self): return _Configuration()
    class _Activity:
        def getResources(self): return _Resources()
    qeapp.jpythonActivity = _Activity()
'''
_DRIVER = fl._DRIVER.replace(_FONT_AT, _FONT_AT + _FONT)


class _WithFreeLines(fl._Scenes):

    @classmethod
    def setUpClass(cls):
        assert fl._SCENE.count(_ANCHOR) == 1 and fl._DRIVER.count(_FONT_AT) == 1, 'the scene of test_qml_full_log moved'
        super().setUpClass()
        with open(os.path.join(cls.m3, 'main.qml'), 'w', encoding='utf-8') as f:
            f.write(_SCENE)

    def play(self, steps, logs=True, **args):
        """fl._Scenes.play with this file's driver"""
        path = tempfile.mkdtemp(prefix='log-row-data-')
        self.addCleanup(shutil.rmtree, path)
        args = dict(args, steps=steps, path=path)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, self.m3, json.dumps(args), fl.ROOT],
                              capture_output=True, text=True, env=env, timeout=240)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        out = json.loads(lines[-1][5:])
        if 'error' in out:
            raise AssertionError('scene did not load: %r' % out['error'])
        return out['results']

    def shown(self, language, name, font, setting, texts=None):
        args = dict(language=language, locale=self.locale()) if language else {}
        return self.play([['q', ['freeLines', name, json.dumps(texts or {'name': name})]]], width=360, scale=setting,
                         font=font, **args)[0]


class TestTheLogFileRowIsWhole(_WithFreeLines):

    def test_the_name_is_whole(self):
        for language, name in NAMES.items():
            for (font, setting), scale in SIZES.items():
                with self.subTest(language=language, size=scale):
                    r = self.shown(language, name, font, setting)
                    self.assertEqual(True, r['found'])            # the row has this name in this language
                    self.assertEqual(scale, r['scale'])           # the size of the run
                    self.assertEqual((name, False, r['free']['name']), (r['shown'], r['truncated'], r['lines']))
                    item_bottom, row_bottom = r['item'][1] + r['item'][3], r['row'][1] + r['row'][3]
                    self.assertLessEqual(item_bottom, row_bottom)
                    if scale == 3.0:                              # the case is produced: more than the base's lines
                        self.assertGreater(r['free']['name'], BASE_LIMIT)


if __name__ == '__main__':
    unittest.main()
