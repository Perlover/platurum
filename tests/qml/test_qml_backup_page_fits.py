"""Platurum, BR-380: on the «Channel backup» page, at the phone's font scale ×3 (the system font 2.0 × «Text size» 150 %)
on a 360 dp phone, the section header «Where to keep it» (the shared M3SectionHeader) and the row «Share the backup»
(its headline AND its second line) are WHOLE — wrapped onto more lines, never elided, cut by a line limit or clipped by
their box; at ×1 the header stays on one line.

Behaviour, over the REAL ChannelBackupPage.qml in the scene and script of tests/qml/test_qml_channel_backup_ui.py (the
app's style, the real QEConfig for the text size and the theme, the app's translator over the shipped catalogue, the
state computed by the real qechannelbackup), with its AppController reporting the phone's font scale of the run. For
each measured text the scene reports what Qt laid out — the drawn text, `truncated`, `lineCount`, the item's box and
the text's content size — and the lines the FULL text takes in a free Text of the same font and width (no line limit,
no elide): a second layout, not the one under test. A text is whole when
- the drawn text is the full text (M3ListItem shortens a headline it cannot fit to a beginning with «…» by itself, and
  Qt does not mark that `truncated`), and the full text is the catalogue's translation typed here by hand (WHOLE);
- Qt does not mark it `truncated` (elided on one line, or cut by maximumLineCount);
- it is laid out on exactly the lines the free Text needs for it;
- its content fits its box (width and height inside the paddings), and the box ends inside the row that holds it (the
  share row): offscreen scenes do not show a sub-pixel cut, so it is measured, not looked at.
Languages: en_UK and the three languages whose texts of the two items take the most lines at ×3 on this page, measured
over every catalogue language of contrib/platurum/locale/po at the snapshot named in LANGS' comment, of the scripts
the test image has a font for; and Tamil, which it has none for, as a stress case (boxes wider than letters).
Sizes and themes: RUNS (×1 and ×3, light and dark).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from . import test_qml_channel_backup_ui as ui

# (phone font scale, «Text size» setting, theme): ×1 and ×3 (2.0 × 150 %)
RUNS = [(f, s, t) for f, s in ((1.0, 100), (2.0, 150)) for t in ('light', 'dark')]
# en_UK + the three languages whose two items take the most lines at ×3 (free layout, measured over the 34 catalogue
# languages and en_UK at 774cf3b5c: hy_AM 18, el_GR 17, fr_FR 15; en_UK 11) + ta_IN as a stress case: the test image has
# no Tamil font (fc-list :lang=ta is empty at 774cf3b5c), its text is drawn as boxes wider than a phone's glyphs (27 lines)
LANGS = ('en_UK', 'hy_AM', 'el_GR', 'fr_FR', 'ta_IN')
# per language: the header, the share row's headline, its second line (contrib/platurum/locale/po, typed by hand)
WHOLE = {
    'en_UK': ('Where to keep it', 'Share the backup',
              'A file, a string or a QR code, to any app. Does not count as saved.'),
    'ta_IN': ('எங்கே வைத்திருப்பது', 'காப்புப்பிரதியைப் பகிர்',
              'கோப்பு, உரைச்சரம் அல்லது QR குறியீடாக, எந்தச் செயலிக்கும். சேமித்ததாகக் கருதப்படாது.'),
    'hy_AM': ('Որտեղ պահել', 'Կիսվել պահուստային պատճենով',
              'Ֆայլ, տող կամ QR կոդ՝ ցանկացած հավելվածի։ Պահպանում չի համարվում։'),
    'el_GR': ('Πού θα φυλάσσεται', 'Κοινοποίηση αντιγράφου ασφαλείας',
              'Αρχείο, κείμενο ή κωδικός QR, σε οποιαδήποτε εφαρμογή. Δεν μετράει ως αποθήκευση.'),
    'fr_FR': ('Où la conserver', 'Partager la sauvegarde',
              "Un fichier, un texte ou un code QR, vers n'importe quelle application. Ne compte pas comme enregistré."),
}

_SCRIPT_EDITS = [
    ("    def systemFontScale(self): return 1.0\n",
     "    def systemFontScale(self): return float(args.get('font', 1.0))\n"),
]

# the shared scene, extended: a free Text (the second layout) and the measure of the two items
_SCENE_EDITS = [
    ("    property var _sheet: null\n",
     "    property var _sheet: null\n"
     "    Text { id: freeProbe; visible: false; wrapMode: Text.Wrap; textFormat: Text.PlainText }\n"
     "    function itemsOf(root, keep) {\n"
     "        var found = [], seen = []   // an item is reached as a child and as a contentItem: once\n"
     "        function walk(item) {\n"
     "            if (seen.indexOf(item) >= 0) return\n"
     "            seen.push(item)\n"
     "            if (keep(item)) found.push(item)\n"
     "            var kids = item.children || []\n"
     "            for (var i = 0; i < kids.length; i++) walk(kids[i])\n"
     "            if (item.contentItem && item.contentItem !== item) walk(item.contentItem)\n"
     "        }\n"
     "        walk(root)\n"
     "        return found\n"
     "    }\n"
     "    function geometry(t, full, holder) {\n"
     "        freeProbe.font = t.font\n"
     "        freeProbe.lineHeightMode = t.lineHeightMode\n"
     "        freeProbe.lineHeight = t.lineHeight\n"
     "        freeProbe.width = t.width - t.leftPadding - t.rightPadding\n"
     "        freeProbe.text = full\n"
     "        var bottom = holder ? t.mapToItem(holder, 0, t.height).y : 0\n"
     "        return { full: full, drawn: '' + t.text, truncated: t.truncated === true, lines: t.lineCount,\n"
     "                 free: freeProbe.lineCount, cw: t.contentWidth, ch: t.contentHeight,\n"
     "                 roomW: t.width - t.leftPadding - t.rightPadding, roomH: t.height - t.topPadding - t.bottomPadding,\n"
     "                 bottom: bottom, holderH: holder ? holder.height : 0 }\n"
     "    }\n"
     "    function probeFits() {\n"
     "        var headers = itemsOf(page, function(c) { return c.visible && ('' + c).indexOf('M3SectionHeader') === 0 })\n"
     "        var share = find(page, 'channelBackupPageShare')\n"
     "        var texts = share ? itemsOf(share, function(c) {\n"
     "            return c.visible && ('' + c).indexOf('M3Text') === 0 && ('' + c.text) !== '' }) : []\n"
     "        return {\n"
     "            headers: headers.map(function(h) { return geometry(h, '' + h.text, null) }),\n"
     "            share: texts.length === 2 ? [geometry(texts[0], share.headline, share), geometry(texts[1], share.supporting, share)]\n"
     "                                      : 'texts: ' + texts.length\n"
     "        }\n"
     "    }\n"),
    ("            pageBad: po.bad, sheetBad: so.bad,", "            pageBad: po.bad, sheetBad: so.bad, fits: probeFits(),"),
]


def _edited(text, edits):
    for old, new in edits:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def run(font, setting, theme, langs=LANGS):
    script = _edited(ui._SCRIPT, _SCRIPT_EDITS)
    with tempfile.TemporaryDirectory(prefix='backup-page-fits-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_edited(ui._SCENE, _SCENE_EDITS))
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=ui.M3, scene=scene, setting=setting, theme=theme, font=font, langs=list(langs)), f)
        proc = subprocess.run([sys.executable, '-c', script, argf], capture_output=True, text=True, cwd=ui.ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=900)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


def problems(g):
    """what keeps the measured text `g` from being whole, as words ([] = whole)"""
    out = []
    if g['drawn'] != g['full']:
        out.append('drawn %r' % g['drawn'][-24:])
    if g['truncated']:
        out.append('truncated')
    if g['lines'] != g['free']:
        out.append('lines %d of %d' % (g['lines'], g['free']))
    if g['cw'] > g['roomW'] + 0.5 or g['ch'] > g['roomH'] + 0.5:
        out.append('content %gx%g in %gx%g' % (g['cw'], g['ch'], g['roomW'], g['roomH']))
    if g['holderH'] and g['bottom'] > g['holderH'] + 0.5:
        out.append('ends at %g in a row of %g' % (g['bottom'], g['holderH']))
    return out


class TestBackupPageTextsWhole(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {key: run(*key) for key in RUNS}

    def views(self):
        """one view per run and language: the first state of the shared script, before the Syncthing answer"""
        n = 0
        for key, r in self.runs.items():
            self.assertIsInstance(r, list, r)
            for lang in LANGS:
                one = next(o for o in r[:-1] if o['lang'] == lang and o['state'] == 0)
                n += 1
                yield key, lang, one['before']['fits']
        self.assertEqual(len(RUNS) * len(LANGS), n)

    def test_the_header_and_the_share_row_are_whole(self):
        for key, lang, fits in self.views():
            header, headline, supporting = WHOLE[lang]
            with self.subTest(key=key, lang=lang):
                self.assertEqual([header], [h['full'] for h in fits['headers']])   # the page's only section header
                self.assertEqual([headline, supporting], [g['full'] for g in fits['share']])
                self.assertEqual({'header': [], 'headline': [], 'supporting': []},
                                 {'header': problems(fits['headers'][0]), 'headline': problems(fits['share'][0]),
                                  'supporting': problems(fits['share'][1])})

    def test_at_x1_the_header_keeps_one_line(self):
        for key, lang, fits in self.views():
            if key[:2] != (1.0, 100):
                continue
            with self.subTest(key=key, lang=lang):
                self.assertEqual(1, fits['headers'][0]['lines'])


class TestTheWholeRule(unittest.TestCase):

    def test_problems(self):
        """the rule of `problems` on hand-written measures (no scene)"""
        whole = dict(full='Share the backup', drawn='Share the backup', truncated=False, lines=2, free=2, cw=200, ch=48,
                     roomW=240, roomH=48, bottom=60, holderH=88)
        self.assertEqual([], problems(whole))
        self.assertEqual(['drawn \'Share the…\''], problems(dict(whole, drawn='Share the…')))
        self.assertEqual(['truncated', 'lines 1 of 2'], problems(dict(whole, truncated=True, lines=1)))
        self.assertEqual(['content 200x72 in 240x48'], problems(dict(whole, ch=72)))
        self.assertEqual(['ends at 100 in a row of 88'], problems(dict(whole, bottom=100)))


if __name__ == '__main__':
    unittest.main()
