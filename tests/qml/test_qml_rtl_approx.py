"""Platurum (BR-549): in Arabic and Persian «≈» stands with its figure — inside the figure's left-to-right isolate, left
of its digits, as in every other language — on every screen that shows an estimate, not on the other side of the digits
where a translated «≈ %N» or a «≈» glued in front of an isolated figure left it.

The scene is the shared one of the explanation windows (explain_money_scene: the REAL ExplainMoneySheet.qml, the real
QEConfig, the app's translator over the shipped catalog, the window's two LayoutMirroring lines cut out of main.qml as
text — a linter part), with `rtl` the app as it starts in that language; the maps are hand-made, the brief's
receive-parts wallet: M = 262 080 above X = 236 000 (two channels), the «≈» of an estimate shown.

Where the expected values come from (outside the code under test): the side is measured where the text is DRAWN — a twin
TextEdit lays out the text as shown and gives the x of the «≈» and of the middle of the first digits after it
(explain_money_scene.approxSides); 'left' is the brief's rule (inside the left-to-right isolate, before the digits).

Behaviour:
- TestSheetSides: the «Lightning» window's link «Can receive: ≈ 262 080 sat» and the «Can receive» window's row «In
  parts — up to ≈» with its amount: in Arabic and in Persian every «≈» that stands before a figure is drawn left of its
  digits, and no «≈» is left elsewhere (the row's name ends without it; its amount carries it); in English the texts are
  those of before (the name ends with «≈», the amount has none, the link reads «≈ 262 080 sat»).
- TestHomeTile: the Home card's «↙ ≈ M» row (the scene of test_qml_home_fiat_tiles, its own docblock) in Arabic,
  Persian and English: «≈» drawn left of the digits.
- TestHelpers: M3Theme.approxFigure / approxIsolated in the mirrored app put «≈» into the figure's isolate (a figure with
  its own isolate, one without, the catalog's Arabic and Persian sentences with «≈ %N»), and outside the mirrored app give
  exactly the text of before.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .explain_money_scene import run_sheet

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
LRI, PDI, NB = '⁦', '⁩', ' '


def _ln_map(m, x):
    return {'kind': 'lightning', 'total': 500_000, 'frozen': 0, 'canSend': 400_000, 'canReceive': m,
            'canReceiveOne': x, 'rows': [], 'backups': 0, 'channels': 2, 'gen': 1}


def _recv_map(x, m):
    return {'kind': 'canReceive', 'total': x, 'parts': m, 'rows': [], 'backups': 0, 'channels': 2, 'counted': 2,
            'anyOpen': True, 'gen': 1}


JOBS = [dict(name='link', topic='lightning', maps={'lightning': _ln_map(262_080, 236_000)}),
        dict(name='parts', topic='canReceive', maps={'canReceive': _recv_map(236_000, 262_080)})]


class TestSheetSides(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {}
        for lang in ('ar_SA', 'fa_IR'):
            out = run_sheet(JOBS, langs=(lang,), rtl=lang, keep_texts=True)
            cls.runs[lang] = {r['job']: dict(r, texts=r['textsKept']) for r in out['runs']}
        out = run_sheet(JOBS, keep_texts=True)
        cls.runs['en_UK'] = {r['job']: dict(r, texts=r['textsKept']) for r in out['runs']}

    def test_the_sign_is_left_of_the_digits_in_arabic_and_persian(self):
        """linter part: the scene cuts the explanation window's factory and the mirroring out of main.qml as text"""
        for lang in ('ar_SA', 'fa_IR'):
            for job in ('link', 'parts'):
                with self.subTest(lang=lang, job=job):
                    r = self.runs[lang][job]
                    sides = [s for a in r['approx'] for s in a['sides']]
                    self.assertEqual(['left'], sides, r['approx'])
                    # every «≈» of the window is one that stands before a figure (none left at a name's end)
                    signs = sum(t['text'].count('≈') for t in r['texts'])
                    self.assertEqual(1, signs, [t['text'] for t in r['texts'] if '≈' in t['text']])
                    self.assertIn('262', r['approx'][0]['text'])

    def test_english_as_before(self):
        """linter part: the scene cuts the explanation window's factory and the mirroring out of main.qml as text"""
        link = self.runs['en_UK']['link']
        self.assertEqual(['left'], [s for a in link['approx'] for s in a['sides']])
        self.assertIn('Can receive: ≈' + NB + '262' + NB + '080' + NB + 'sat', [a['text'] for a in link['approx']])
        parts = self.runs['en_UK']['parts']
        texts = [t['text'] for t in parts['texts']]
        self.assertIn('In parts — up to ≈', texts)
        self.assertEqual([], parts['approx'])  # the amount of the row has no «≈»: the name carries it


_SCRIPT = r'''
import json, os, sys
from PyQt6.QtCore import QObject, QUrl, pyqtProperty
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
m3dir, args = sys.argv[1], json.loads(sys.argv[2])


class Dummy(QObject):
    pass


class Config(QObject):
    @pyqtProperty(bool, constant=True)
    def layoutRightToLeft(self): return args['rtl']
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'
    @pyqtProperty(int, constant=True)
    def m3TextScale(self): return 100


app = QGuiApplication(sys.argv[:1])
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')  # (M3Theme imports the module, as the app registers it)
engine = QQmlEngine()
config = Config()
engine.rootContext().setContextProperty('Config', config)
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport "%s"\nM3Theme {}' % QUrl.fromLocalFile(m3dir).toString()).encode(),
          QUrl.fromLocalFile(os.path.join(m3dir, 'probe.qml')))
while c.isLoading():
    app.processEvents()
m3 = c.create()
if m3 is None:
    print('JSON ' + json.dumps({'error': c.errorString() + ' ' + str(c.status())}), flush=True)
    os._exit(0)
out = {'figure': [m3.approxFigure(f, b) for f, b in args['figures']],
       'sentence': [m3.approxIsolated(s) for s in args['sentences']]}
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''

FIGURES = [[LRI + '262' + NB + '080' + NB + 'sat' + PDI, False], ['262' + NB + '080', False],
           [LRI + '262' + NB + '080' + NB + 'sat' + PDI, True]]
# the catalog's sentences with «≈ %N» (contrib/platurum/locale/po/ar_SA.po, fa_IR.po: msgstr, copied by hand)
SENTENCES = ['دفعة واحدة حتى %1 · على أجزاء حتى ≈ %2',
             'قيد الإغلاق، خارج Lightning بالفعل · ≈ %1 ستعود كبيتكوين عادي',
             'کانال در حال بسته شدن است: این پول دیگر در موجودی Lightning نیست، پس اینجا «در دسترس نیست»؛ ≈ %1 '
             'به‌صورت بیت‌کوین معمولی (درون‌زنجیره‌ای) برمی‌گردد.',
             'One payment up to %1 · in parts up to ≈ %2']


def _helpers(rtl):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, json.dumps({'rtl': rtl, 'figures': FIGURES,
                                                                         'sentences': SENTENCES})],
                          capture_output=True, text=True, env=env, timeout=120)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'probe failed: {proc.stdout[-1000:]} {proc.stderr[-2000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    return out


class TestHelpers(unittest.TestCase):

    def test_mirrored(self):
        out = _helpers(True)
        self.assertEqual([LRI + '≈' + NB + '262' + NB + '080' + NB + 'sat' + PDI,
                          LRI + '≈' + NB + '262' + NB + '080' + PDI,
                          LRI + '≈ 262' + NB + '080' + NB + 'sat' + PDI], out['figure'])
        self.assertEqual(['دفعة واحدة حتى %1 · على أجزاء حتى ' + LRI + '≈&nbsp;%2' + PDI,
                          'قيد الإغلاق، خارج Lightning بالفعل · ' + LRI + '≈&nbsp;%1' + PDI + ' ستعود كبيتكوين عادي',
                          'کانال در حال بسته شدن است: این پول دیگر در موجودی Lightning نیست، پس اینجا «در دسترس نیست»؛ '
                          + LRI + '≈&nbsp;%1' + PDI + ' به‌صورت بیت‌کوین معمولی (درون‌زنجیره‌ای) برمی‌گردد.',
                          'One payment up to %1 · in parts up to ' + LRI + '≈&nbsp;%2' + PDI], out['sentence'])

    def test_not_mirrored_as_before(self):
        # the texts of before: '≈' + a no-break space (m3.approxPrefix) or a space, then the figure; sentences as given
        out = _helpers(False)
        self.assertEqual(['≈' + NB + LRI + '262' + NB + '080' + NB + 'sat' + PDI, '≈' + NB + '262' + NB + '080',
                          '≈ ' + LRI + '262' + NB + '080' + NB + 'sat' + PDI], out['figure'])
        self.assertEqual(SENTENCES, out['sentence'])


class TestHomeTile(unittest.TestCase):
    """the Home card's Lightning part, its «↙» row with «≈ M» (M above X: the stub of test_qml_home_fiat_tiles with
    `approx`, sums of 21 000 sat and 2 BTC), the app started in Arabic and in Persian (QEConfig of that language,
    the window's mirroring cut out of main.qml — a linter part) and in English: the «≈» is drawn left of the digits"""

    @classmethod
    def setUpClass(cls):
        from .test_qml_home_fiat_tiles import _frame, _run, SUMS
        frames = [_frame('approx-%s' % s, SUMS[s], 'EUR', 360, 'x1.0', approx=True, sum=s) for s in ('21k', '2btc')]
        cls.runs = {lang: _run(frames, language=lang, mirrored=lang != 'en_UK') for lang in ('ar_SA', 'fa_IR', 'en_UK')}

    def test_the_sign_left_of_the_digits(self):
        """linter part: the mirrored runs cut the window's mirroring out of main.qml as text"""
        for lang, frames in self.runs.items():
            for m in frames:
                with self.subTest(lang=lang, frame=m.get('name')):
                    receive = m['tiles']['ln']['rows']['receive']
                    self.assertTrue(receive['sats']['text'].replace('⁦', '').startswith('≈'),
                                    receive['sats']['text'])  # (the state: the row draws «≈»)
                    self.assertEqual('left', receive['approx'])
