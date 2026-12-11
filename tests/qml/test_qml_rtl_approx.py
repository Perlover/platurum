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
- TestRequestLimitLine (fix round 1, review finding 2): the REAL ReceiveRequestDialog over the stub wallet of
  test_amounts_tile (its driver, mode 'receive', run here with the app's language: the real QEConfig of that language,
  the app's translator over the shipped catalog, the window's mirroring cut out of main.qml — a linter part), M above X:
  in Arabic and Persian the line «One payment up to X · in parts up to ≈ M» draws its «≈» left of M's digits, on their
  line, and so does its fiat twin for the «≈» of M (the one BR-549 moved; its «≈ X» stood inside X's isolate before)
  (M = 262 080 sat; the stub's fiat 1 sat = 0.0001 EUR: X 23.60, M 26.21).
- TestClosingOut (fix round 1, review finding 2): the REAL ExplainMoneySheet over the maps recorded from the real
  QEWallet over real channels (explain_money_scene's case 'closing': regtest-henry closing, already out of Lightning,
  its side 210 000 sat), in Arabic and Persian: its row in «Can receive» («closing, already out of Lightning · ≈ %1 …»)
  and its «Local balance» window («… ≈ %1 will come back as regular (on-chain) bitcoin.») draw the «≈» left of the
  digits of 210 000, on their line.
- TestHelpers: M3Theme.approxFigure / approxIsolated in the mirrored app put «≈» into the figure's isolate (a figure with
  its own isolate, one without, the Arabic and Persian sentences with «≈ %N» read out of the shipped catalogs — fix round
  1, review finding 2: every such sentence of both, not a copy), and outside the mirrored app give exactly the text of
  before. The expected sentence is the catalog's with its «≈ %N» replaced by «LRI ≈&nbsp;%N PDI» here (a second
  implementation of the rule).
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from .. import ElectrumTestCase
from .explain_money_scene import run_sheet, build_case, record_wallet, mirror_from_main_qml
from .qt_util import create_qcoreapplication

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
# the sentences with «≈ %N» the app shows (BR-549: the request window's limit line, the two of a channel closing out of
# Lightning) — their keys, in English; their Arabic and Persian msgstr are read out of the shipped catalogs
KEYS = [('AmountLimit|', 'One payment up to %1 · in parts up to ≈ %2'),
        ('ExplainMoney|', 'closing, already out of Lightning · ≈ %1 will come back as regular bitcoin'),
        ('ExplainMoney|', 'The channel is closing: this money is no longer in your Lightning balance, so the row says '
                          '“n/a”; ≈ %1 will come back as regular (on-chain) bitcoin.')]
APPROX_N = re.compile('\u2248[ \u00a0]+(%[0-9])')


def _catalog_sentences():
    """the msgstr of KEYS in ar_SA.po and fa_IR.po (the shipped catalogs, parsed by the shipped i18n_tool), then the
    first key itself (English)"""
    spec = importlib.util.spec_from_file_location(
        'i18n_tool', os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'i18n_tool.py'))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    out = []
    for lang in ('ar_SA', 'fa_IR'):
        _header, entries = tool.parse_po(os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po', lang + '.po'))
        found = {e.key: e.strs.get(0, '') for e in entries if not e.obsolete}
        out += [found[k] for k in KEYS]
    return out + [k[1] for k in KEYS[:1]]


SENTENCES = _catalog_sentences()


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
    """linter part: the sentences are read out of the shipped catalogs (po) as text"""

    def test_mirrored(self):
        """linter part: the sentences are read out of the shipped catalogs (po) as text"""
        out = _helpers(True)
        self.assertEqual([LRI + '≈' + NB + '262' + NB + '080' + NB + 'sat' + PDI,
                          LRI + '≈' + NB + '262' + NB + '080' + PDI,
                          LRI + '≈ 262' + NB + '080' + NB + 'sat' + PDI], out['figure'])
        # (the state: three translated sentences in each of the two languages, each with one «≈ %N», and the English)
        self.assertEqual(7, len(SENTENCES))
        self.assertEqual([1] * 7, [len(APPROX_N.findall(t)) for t in SENTENCES], SENTENCES)
        self.assertEqual(6, len({t for t in SENTENCES[:6] if t and t not in [k[1] for k in KEYS]}))
        self.assertEqual([APPROX_N.sub(lambda m: LRI + '≈&nbsp;' + m.group(1) + PDI, t) for t in SENTENCES],
                         out['sentence'])

    def test_not_mirrored_as_before(self):
        """linter part: the sentences are read out of the shipped catalogs (po) as text"""
        # the texts of before: '≈' + a no-break space (m3.approxPrefix) or a space, then the figure; sentences as given
        out = _helpers(False)
        self.assertEqual(['≈' + NB + LRI + '262' + NB + '080' + NB + 'sat' + PDI, '≈' + NB + '262' + NB + '080',
                          '≈ ' + LRI + '262' + NB + '080' + NB + 'sat' + PDI], out['figure'])
        self.assertEqual(SENTENCES, out['sentence'])


# ------------------------------------------------ the request window's limit line (fix round 1, review finding 2)

X, M = 236_000, 262_080   # the brief's receive-parts wallet (BR-540): one payment up to X, in parts up to ≈ M

# the app as it starts in the run's language (before QEConfig, which decides the mirroring and the amounts' isolates at
# its start): the translations get the right-to-left mark (run_electrum's switch), the app's translator reads the
# shipped catalog compiled by the shipped compiler (as explain_money_scene)
_LANGUAGE = r"""
import importlib.util
from electrum import i18n
spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
lang = args['language']
tool.compile_po(os.path.join('contrib', 'platurum', 'locale', 'po', lang + '.po'),
                os.path.join(tmp, 'fork', lang, 'LC_MESSAGES', 'platurum.mo'))
os.makedirs(os.path.join(tmp, 'empty'))
i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = os.path.join(tmp, 'fork'), os.path.join(tmp, 'empty')
config.LOCALIZATION_LANGUAGE = lang
i18n.set_rtl_paragraph_marks(True)
i18n.set_language(lang)
"""
# the app's translator, installed after the scene is compiled (explain_money_scene: installed before, a deadlock)
_TRANSLATOR = r"""
from electrum.gui.common_qt.i18n import ElectrumTranslator
translator = ElectrumTranslator()
app.installTranslator(translator)
engine.retranslate()
"""
# the line's measure: the side and the line of each «≈» of its text (explain_money_scene's approxSides), its markup
_APPROX_OF = r"""
    function approxOf(name) {
        var b = find(dlg.contentItem, name)
        if (!b || !b.visible)
            return null
        var t = find(b.contentItem, 'amountLimitText')
        return { measure: approxSides(t), markup: '' + t.text }
    }
"""


def _receive_driver():
    from . import test_amounts_tile as tile
    d = tile._DRIVER
    for old, new in (("config.BTC_AMOUNTS_DECIMAL_POINT = 0\nqeconfig = QEConfig(config)\n",
                      "config.BTC_AMOUNTS_DECIMAL_POINT = 0\n" + _LANGUAGE + "qeconfig = QEConfig(config)\n"),
                     ("    os._exit(0)\n\ndef click(p):\n", "    os._exit(0)\n" + _TRANSLATOR + "\ndef click(p):\n")):
        if d.count(old) != 1:
            raise AssertionError('test_amounts_tile driver changed: %r' % old)
        d = d.replace(old, new)
    return d


def _receive_scene():
    from . import test_amounts_tile as tile
    from .explain_money_scene import _SCENE
    twin = _SCENE[_SCENE.index('    TextEdit { id: orderTwin'):_SCENE.index('    function unitOrder(t) {')]
    a = _SCENE.index('    function approxSides(t) {')
    probe = twin + _SCENE[a:_SCENE.index('\n    }\n', a) + len('\n    }\n')]
    if '%' in probe:
        raise AssertionError('explain_money_scene: the probe carries a format mark')
    s = tile._RECEIVE_SCENE
    for old, new in (('    visible: true\n', '    visible: true\n' + mirror_from_main_qml() + '\n'),
                     ('field: fieldState(f), lightningButton: [ln.text, ln.enabled] })',
                      "field: fieldState(f), lightningButton: [ln.text, ln.enabled], rtl: m3.rtl,\n"
                      "                                approx: { sat: approxOf('amountLimitReceive'),\n"
                      "                                          fiat: approxOf('amountLimitReceiveFiat') } })"),
                     ('    function pointOf(name)', _APPROX_OF + probe + '    function pointOf(name)')):
        if s.count(old) != 1:
            raise AssertionError('test_amounts_tile receive scene changed: %r' % old)
        s = s.replace(old, new)
    return s


def _run_receive(language):
    from . import test_amounts_tile as tile
    tmp = tempfile.mkdtemp(prefix='rtl-approx-receive-')
    try:
        a = dict(mode='receive', setting=100, system=1.0, fx=[True, True], wallets={'p': [0, X, True, M]},
                 jobs=[dict(wallet='p', fx=[True, True])], parsers=[], m3=tile.M3, scene=_receive_scene(), tmp=tmp,
                 seed=tile.SEED, language=language)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _receive_driver(), tile.ROOT, json.dumps(a)], capture_output=True,
                              text=True, env=env, timeout=600, cwd=tile.ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'] + '\n' + proc.stderr[-3000:])
    return out


def _figures(text):
    """the figures after the «≈» of a text, as written (group spaces dropped): '262080', '23.60'"""
    return [re.sub('[ \u00a0]', '', f)
            for f in re.findall('\u2248[ \u00a0\u2066-\u2069]*([0-9][0-9. \u00a0]*[0-9])', text)]


class TestRequestLimitLine(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {lang: _run_receive(lang) for lang in ('ar_SA', 'fa_IR')}

    def test_the_sign_left_of_the_digits(self):
        """linter part: the window's mirroring is cut out of main.qml as text; the dialog, the config and the
        translator are the real ones"""
        for lang, out in self.runs.items():
            e = out['jobs'][0]['empty']
            with self.subTest(lang=lang):
                self.assertEqual([], out['pythonErrors'])
                # (the state: the app mirrored, both lines shown, translated — no English word of the key left)
                self.assertTrue(e['rtl'])
                self.assertEqual((True, True), (e['sat']['shown'], e['fiat']['shown']))
                sat, fiat = e['approx']['sat']['measure'], e['approx']['fiat']['measure']
                self.assertNotIn('payment', sat['text'])
                self.assertEqual(['262080'], _figures(sat['text']))
                self.assertEqual((['left'], [True]), (sat['sides'], sat['sameLine']), sat)
                # the fiat twin: its first «≈» stood inside its figure's isolate before BR-549 (m3.isolated('≈ ' + …),
                # a breaking space); the second is the sentence's «≈ %2», the one BR-549 moved
                self.assertEqual(['23.60', '26.21'], _figures(fiat['text']))
                self.assertEqual(('left', True), (fiat['sides'][1], fiat['sameLine'][1]), fiat)


# ------------------------------------------- the rows of a channel closing out of Lightning (fix round 1, finding 2)

class TestClosingOut(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def test_the_sign_left_of_the_digits(self):
        """linter part: the scene cuts the explanation window's factory and the mirroring out of main.qml as text; the
        window and the maps are the real ones"""
        kit, qw = build_case(self, 'closing')
        maps = json.loads(json.dumps(record_wallet(kit, qw)))
        henry = maps['channels']['regtest-henry']
        self.assertEqual('closing_out', henry['local']['status'])  # (the state: henry is out of Lightning)
        jobs = [dict(name='row', topic='canReceive', maps=maps),
                dict(name='window', topic='channel.local', maps={'channel': henry}, channelid=henry['cid'])]
        for lang in ('ar_SA', 'fa_IR'):
            out = run_sheet(jobs, langs=(lang,), rtl=lang, keep_texts=True)
            self.assertEqual(['row', 'window'], [r['job'] for r in out['runs']])
            for r in out['runs']:
                with self.subTest(lang=lang, job=r['job']):
                    # henry's «≈», before his side (210 000 sat, the case's input): one text of the window
                    henry_texts = [a for a in r['approx'] if _figures(a['text']) == ['210000']]
                    self.assertEqual(1, len(henry_texts), r['approx'])
                    a = henry_texts[0]
                    self.assertEqual((['left'], [True]), (a['sides'], a['sameLine']), a)
                    # (and any other «≈» before a figure in the window: left of its digits as well)
                    self.assertEqual([], [s for x in r['approx'] for s in x['sides'] if s != 'left'], r['approx'])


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
