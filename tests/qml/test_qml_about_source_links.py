"""Platurum, BR-472 (brief ui-batch-110a item 3; the owner's word of 08.12.2026): «About» has a row «Source code»
that SHOWS the address of the app's repository and opens it on a tap, and beside it «Report a problem»: the
repository's issues, and a security problem privately, the way SECURITY.md of the repository says (its «Report a
vulnerability» flow, /security/advisories/new). Electrum's attribution stays.

Behaviour, over the REAL AboutPage.qml in a 360 dp window, in a subprocess (offscreen Qt, the app's Material style
with Roboto, the app's translator over the shipped fork catalogue compiled by the shipped compiler): each row is
found by its objectName and shows its headline and its address; a real tap (a mouse press and release at the row's
centre, QTest) asks the system to open a link (Qt.openUrlExternally reaches the https handler the scene installs,
QDesktopServices.setUrlHandler) — exactly the address the row shows, once. At the phone's font scale ×3 (2.0 × 150 %)
and in Russian nothing of the three rows is cut with «…». The Electrum row keeps its address.
The addresses are typed here from SECURITY.md and the owner's word, not read from the page's source.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

REPO = 'https://github.com/Perlover/platurum'
ROWS = {  # objectName -> (headline in English, the address shown and opened)
    'sourceCodeRow': ('Source code', REPO),
    'reportProblemRow': ('Report a problem', REPO + '/issues'),
    'reportVulnerabilityRow': ('Report a security problem privately', REPO + '/security/advisories/new'),
}
# the Russian headlines (ru_RU.po of this batch, read by the second reader)
RU = {'sourceCodeRow': 'Исходный код', 'reportProblemRow': 'Сообщить о проблеме',
      'reportVulnerabilityRow': 'Сообщить об уязвимости конфиденциально'}
# (language, phone font scale, «Text size» setting)
RUNS = (('en_UK', 1.0, 100), ('en_UK', 2.0, 150), ('ru_RU', 2.0, 150))

_SCRIPT = r'''
import importlib.util, json, os, sys, tempfile, time
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QPoint, Qt, pyqtProperty, pyqtSignal, pyqtSlot, QCoreApplication
from PyQt6.QtGui import QGuiApplication, QFont, QDesktopServices
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtTest import QTest
from electrum import i18n
from electrum.gui.common_qt.i18n import ElectrumTranslator

spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
tmp = tempfile.mkdtemp(prefix='about-links-')
fork, empty = os.path.join(tmp, 'fork'), os.path.join(tmp, 'empty')
os.makedirs(empty)
po = os.path.join('contrib', 'platurum', 'locale', 'po', args['lang'] + '.po')
if os.path.exists(po):
    tool.compile_po(po, os.path.join(fork, args['lang'], 'LC_MESSAGES', 'platurum.mo'))
i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty
i18n.set_language(args['lang'])

class Config(QObject):
    m3TextScaleChanged = pyqtSignal()
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self): return int(args['setting'])

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return float(args['font'])
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

class Dummy(QObject):
    pass

class Opened(QObject):
    """the system's handler of https links (Qt.openUrlExternally)"""
    def __init__(self):
        super().__init__()
        self.urls = []
    @pyqtSlot(QUrl)
    def handle(self, url):
        self.urls.append(url.toString(QUrl.ComponentFormattingOption.FullyEncoded))

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
opened = Opened()
QDesktopServices.setUrlHandler('https', opened, 'handle')
QDesktopServices.setUrlHandler('http', opened, 'handle')
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')  # M3Theme imports org.electrum (as the own-version scene)
engine = QQmlEngine()
ctx = engine.rootContext()
config, appcontroller = Config(), AppController()
ctx.setContextProperty('Config', config)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('BUILD', {'app_version': '1.1.0', 'electrum_version': '4.8.4', 'protocol_version': '[1.4, 1.6]',
                                 'qt_version': 'qt-x', 'pyqt_version': 'pyqt-x'})
ctx.setContextProperty('FixedFont', 'Roboto')
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(args['scene'], encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)

def settle(s=0.4):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

def step(x):
    sys.stderr.write('STEP %s\n' % x)
    sys.stderr.flush()

step('created')
translator = ElectrumTranslator()  # after the page is made, as the other scenes do; then the texts are asked again
app.installTranslator(translator)
engine.retranslate()
settle(0.6)
step('settled')
out = {'scale': w.property('m3').property('textScale'), 'rows': {}, 'electrum': json.loads(w.electrumRow())}
step('measured')
for name in args['rows']:
    row = json.loads(w.row(name))
    step('row ' + name)
    out['rows'][name] = row
    if not row.get('found'):
        continue
    before = len(opened.urls)
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(row['cx']), int(row['cy'])))
    step('clicked ' + name)
    settle(0.3)
    row['opened'] = opened.urls[before:]
print('JSON ' + json.dumps(out, ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''ApplicationWindow {
    id: app
    width: 360
    height: 3000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    AboutPage { id: page; anchors.fill: parent }

    function find(item, keep) {
        if (!item) return null
        if (keep(item)) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = find(kids[i], keep)
            if (f) return f
        }
        if (item.contentItem && item.contentItem !== item) return find(item.contentItem, keep)
        return null
    }
    function texts(item, acc) {
        if (!item || item.visible === false) return acc
        if (item.lineCount !== undefined && ('' + item.text) !== '' && item.width > 0)
            acc.push({ text: '' + item.text, truncated: item.truncated === true, lines: item.lineCount })
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) texts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            texts(item.contentItem, acc)
        return acc
    }
    function row(name) {
        var r = find(page, function(c) { return c.objectName === name })
        if (!r) return JSON.stringify({ found: false })
        var p = r.mapToItem(null, r.width / 2, r.height / 2)
        return JSON.stringify({ found: true, visible: r.visible, headline: '' + r.headline,
                                supporting: '' + r.supporting, texts: texts(r, []), cx: p.x, cy: p.y })
    }
    function electrumRow() {
        var r = find(page, function(c) { return c.headline !== undefined && ('' + c.headline).indexOf('Electrum ') === 0 })
        return JSON.stringify(r ? { headline: '' + r.headline, supporting: '' + r.supporting } : null)
    }
}
'''


def run(lang, font, setting):
    with tempfile.TemporaryDirectory(prefix='about-links-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, lang=lang, font=font, setting=setting, rows=list(ROWS)), f)
        try:
            proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                                  env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                                  timeout=300)
        except subprocess.TimeoutExpired as e:
            raise AssertionError('the scene hung:\n%s\n%s' % ((e.stdout or b'')[-2000:], (e.stderr or b'')[-4000:]))
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    out = json.loads(line[5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


class TestSourceAndReportRows(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {key: run(*key) for key in RUNS}

    def test_the_runs_font_scale(self):
        self.assertEqual([1.0, 3.0, 3.0], [self.runs[key]['scale'] for key in RUNS])

    def test_the_rows_show_their_headline_and_address(self):
        for key in RUNS:
            for name, (headline, address) in ROWS.items():
                with self.subTest(run=key, row=name):
                    r = self.runs[key]['rows'][name]
                    self.assertEqual((True, True), (r['found'], r['visible']))
                    want = RU[name] if key[0] == 'ru_RU' else headline
                    self.assertEqual((want, address), (r['headline'], r['supporting']))
                    # drawn: the headline, then the address, both whole
                    self.assertEqual([(want, False), (address, False)],
                                     [(t['text'], t['truncated']) for t in r['texts']])

    def test_a_tap_opens_exactly_the_address_shown(self):
        for key in RUNS:
            for name, (_headline, address) in ROWS.items():
                with self.subTest(run=key, row=name):
                    self.assertEqual([address], self.runs[key]['rows'][name]['opened'])

    def test_electrums_attribution_stays(self):
        for key in RUNS:
            with self.subTest(run=key):
                self.assertEqual({'headline': 'Electrum 4.8.4', 'supporting': 'https://electrum.org'},
                                 self.runs[key]['electrum'])


if __name__ == '__main__':
    unittest.main()
