"""Platurum, BR-368 (track drive-account, plan v2 D5 + acceptance 1, 2): the account on the screen — the second line of a Drive
place on Settings' page and in the sheet, and the line after its untick on the Drive row — drawn WHOLE at 360 dp, text 150 %,
in every language of LANGS (as tests/qml/test_qml_cloud_place_press.py, whose machinery and language set it reuses: the REAL
ChannelBackupPage.qml and ChannelBackupSheet.qml over P13's stand-in object, the app's translator over the shipped catalogue).

The stand-in's rows are made by the REAL QEChannelBackup._row_of (it reads nothing of the object); the untick line by the real
cbm.cloud_second and the shipped catalogue. Modes: a Drive place of a short address, one of a long address (shortened), and
the Drive row after the untick of the long one. A drawn text counts as CUT when Qt marks it truncated, when it reaches past the
window, or when it ends in «…» and no text of that language's catalogue does (the press cell's rule).
Never an empty pass: in every language the shortened address (a literal computed by hand: plan v2 D5, 30 characters) is drawn
on the place rows and on the Drive row.
No cell reads product source as text.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from . import test_qml_cloud_place as cp
from . import test_qml_cloud_place_press as press

LONG = 'alexander.longname-backups@example-mail.com'
LONG_SHORT = 'alexander.lo…@example-mail.com'  # by hand: 12 + «…@» + the 16 characters of the domain = 30
SHORT = 'bob@example.com'

_ROWS_PY = r''',
    'acct': [dict(cbm.PLACE_DEFAULTS, id='f1', uri='drive:0001', name=NAME, account='%s')],
    'acct_long': [dict(cbm.PLACE_DEFAULTS, id='f1', uri='drive:0001', name=NAME, account='%s')]}[kind]''' % (SHORT, LONG)

_LEFT_PY = r'''    @pyqtProperty(str, notify=draftChanged)
    def cloudLeftText(self):
        if not self.mode.get('left'):
            return ''
        from electrum.i18n import _ as tr
        return tr('The copy stays in {} and is no longer updated.', context='ChannelBackup').format(
            cbm.cloud_second({'uri': 'drive:0001', 'account': '%s'}))
    @pyqtProperty(bool, notify=changed)
    def switchShown(self)''' % LONG

_MEASURE_PY = r'''
out['ellipsisCatalogue'] = sorted(_ell)
out['full'] = {}
out['rows'] = {}
for key, mode in args['modes']:
    b.set(**mode)
    settle()
    out['full'][key + ':page'] = json.loads(w.fullPage())
    w.openSheetForMeasure()
    settle(0.8)
    out['full'][key + ':sheet'] = json.loads(w.fullSheetAndClose())
    settle(0.3)
    w.openSheet()
    settle()
    m = json.loads(w.measure())
    out['rows'][key] = {k: m[k] for k in ('sheetPlace', 'pagePlace', 'sheetCloud', 'pageCloud')}
'''

MODES = [('acct', dict(rows='acct', present=True, available=True, busy=False, error='', left=False)),
         ('acct_long', dict(rows='acct_long', present=True, available=True, busy=False, error='', left=False)),
         ('left', dict(rows='none', present=True, available=True, busy=False, error='', left=True))]


def run(lang, setting=150):
    scene = cp._SCENE.rstrip()
    assert scene.endswith('}')
    scene = scene[:-1] + press._PRESS_QML
    m_rows = "}[kind]"
    m_switch = "    @pyqtProperty(bool, notify=changed)\n    def switchShown(self)"
    m_lang, m_end = 'out = {}\nb = THE_BACKUP\n', "# the lone Drive place's row toggled in Settings\n"
    script = cp._SCRIPT
    for m in (m_rows, m_switch, m_lang, m_end):
        assert script.count(m) == 1, m
    script = (script.replace(m_rows, _ROWS_PY, 1).replace(m_switch, _LEFT_PY, 1)
              .replace(m_lang, press._LANG_PY + m_lang, 1).replace(m_end, _MEASURE_PY + m_end, 1))
    with tempfile.TemporaryDirectory(prefix='drive-account-scene-') as d:
        path = os.path.join(d, 'scene.qml')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(scene)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=cp.M3, scene=path, setting=setting, cloud=True, modes=MODES, lang=lang), f)
        proc = subprocess.run([sys.executable, '-c', script, argf], capture_output=True, text=True, cwd=cp.ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError(lang + ': no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


class TestTheAccountDrawnWhole(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        with ThreadPoolExecutor(max_workers=press.WORKERS) as pool:
            cls.res = dict(zip(press.LANGS, pool.map(run, press.LANGS)))

    def test_the_scenes_ran(self):
        self.assertIn('en_UK', self.res)
        self.assertEqual({lang: (None, []) for lang in self.res},
                         {lang: (r.get('error'), r['warnings']) for lang, r in self.res.items()})

    def test_en_the_lines(self):
        rows = self.res['en_UK']['rows']
        self.assertEqual(('Google Drive · bob@example.com', 'Google Drive · bob@example.com'),
                         (rows['acct']['sheetPlace']['supporting'][:30], rows['acct']['pagePlace']['supporting'][:30]))
        self.assertEqual('The copy stays in Google Drive · ' + LONG_SHORT + ' and is no longer updated.',
                         rows['left']['pageCloud']['supporting'])
        self.assertEqual((True, True), (rows['left']['pageCloud']['visible'], rows['left']['sheetCloud']['visible']))

    def test_the_shortened_address_is_drawn_in_every_language(self):
        got = {}
        for lang, r in self.res.items():
            texts = {k: [d['text'] for d in v] for k, v in r['full'].items()}
            got[lang] = tuple(any(LONG_SHORT in t for t in texts[k])
                              for k in ('acct_long:page', 'acct_long:sheet', 'left:page', 'left:sheet'))
        self.assertEqual({lang: (True, True, True, True) for lang in self.res}, got)

    def test_nothing_cut_in_any_language(self):
        bad = {}
        for lang, r in self.res.items():
            ok = press.OK_ELLIPSIS_EN | set(r['ellipsisCatalogue'])
            for state, drawn in r['full'].items():
                for d in drawn:
                    t = d['text']
                    if d['truncated'] or d['outside'] or (t.endswith('…') and t not in ok):
                        bad.setdefault(lang, []).append((state, t[:80], d['truncated'], d['outside']))
        self.assertEqual({}, bad)


if __name__ == '__main__':
    unittest.main()
