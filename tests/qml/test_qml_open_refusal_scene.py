"""Platurum, track min-funding-50k (BR-488 item 2), plan v2 «Scene»: the REAL ChannelOpenProgressDialog.qml in its
state `failed` shows a node's refusal of the opening — before this track (the texts the base code produced, typed
from the red run of tests/test_min_funding_50k.py on the base, d812efaf6) and after it (the text built by the real
electrum.lnpeer.refusal_text under the language of the run, from the cleaned node text) — on a 360 dp phone, in
English and Russian.

Behaviour, in a subprocess (offscreen Qt, the app's Material style with Roboto, the real QEConfig, the app's translator
over the shipped catalog compiled by the shipped compiler — as tests/qml/test_qml_close_from_state_scene.py): the cell
asserts the text the dialog shows (literals typed from the plan's T1–T3 and from the Russian catalog row) and that
no visible item reaches past 360 dp. With PLATURUM_SHOTS=<dir> in the environment it also saves one PNG per case
(the track's before/after screens; not an assertion).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
PEER = '02a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90@203.0.113.7:9735'
LND = 'chan size of 0.0005 BTC is below min chan size of 0.001 BTC'

# the base's texts (d812efaf6): an `error` -> GracefulDisconnect's text; a `warning` -> the 20 s timeout's
BEFORE_ERROR = "remote peer sent error [DO NOT TRUST THIS MESSAGE]: 'chan size of 0.0005 BTC is below min chan size of 0.001 BTC'"
BEFORE_WARNING = 'open_channel timed out'
# plan v2 D5 (English) and the Russian catalog row of this track (ru_RU.po)
AFTER_EN = ('The node refused to open the channel: it accepts only larger channels. Try a larger amount or another '
            'node.\n\nThe node\'s reply: “' + LND + '”')
AFTER_EN_T1 = ('The node refused to open the channel. Try another node, or try this one again later.\n\n'
               'The node\'s reply: “internal error 42”')  # T1 with its next step since BR-493

_SCRIPT = r'''
import importlib.util, json, os, sys, tempfile, time
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSlot, QCoreApplication, QEvent
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum import i18n
from electrum.gui.qml.qetypes import QEAmount
from electrum.simple_config import SimpleConfig
from electrum.gui.common_qt.i18n import ElectrumTranslator
from electrum.gui.qml.qeconfig import QEConfig

spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
tmp = tempfile.mkdtemp(prefix='open-refusal-')
fork, empty = os.path.join(tmp, 'fork'), os.path.join(tmp, 'empty')
os.makedirs(empty)
for lang in {c['lang'] for c in args['cases']}:
    po = os.path.join('contrib', 'platurum', 'locale', 'po', lang + '.po')
    if os.path.exists(po):
        tool.compile_po(po, os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty
from electrum import lnpeer

class AppController(QObject):
    @pyqtProperty(float, constant=True)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

class Daemon(QObject):
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return None

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')  # the module org.electrum the components import
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
qeconfig = QEConfig(config)
engine = QQmlEngine()
ctx = engine.rootContext()
appcontroller, daemon = AppController(), Daemon()
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('FixedFont', 'monospace')
ctx.setContextProperty('QRIP', None)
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
translator = ElectrumTranslator()
app.installTranslator(translator)

def settle(s=0.4):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

out = []
for case in args['cases']:
    i18n.set_language(case['lang'])
    engine.retranslate()
    settle(0.1)
    if case.get('text') is not None:
        text = case['text']
    else:  # after: the real functions of the core under this language
        peer_text = lnpeer.peer_text_for_user(case['node'].encode())
        text = lnpeer.refusal_text(peer_text, lnpeer.peer_wants_larger_channel(peer_text, case['funding']))
    w.showRefusal(args['peer'], text)
    settle()
    r = dict(json.loads(w.measure()), name=case['name'], lang=case['lang'], given=text)
    if args.get('shots'):
        w.grabWindow().save(os.path.join(args['shots'], 'open-refusal-%s.png' % case['name']))
    out.append(r)
print('JSON ' + json.dumps(out, ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property alias keyboardFreeZone: _kfz
    property var genericShareDialog: null
    property var messageDialog: null
    property var _dlg: null
    Item {  // as main.qml: the first child of the overlay, the dialogs' parent
        id: _kfz
        parent: Overlay.overlay
        width: parent.width
        height: parent.height
        property string state: 'hidden'
    }
    function handleAuthRequired(o, m, t) {}

    function showRefusal(peer, text) {  // what OpenChannelDialog.qml's onChannelOpening / onChannelOpenError do
        if (_dlg) { _dlg.allowClose = true; _dlg.close(); _dlg.destroy() }
        var component = Qt.createComponent(Qt.resolvedUrl('ChannelOpenProgressDialog.qml'))
        if (component.status !== Component.Ready) console.log('ERR ' + component.errorString())
        _dlg = component.createObject(app)
        _dlg.resetDialog()
        _dlg.peer = peer
        _dlg.open()
        _dlg.state = 'failed'
        _dlg.error = text
    }

    function measure() {
        var outside = [], texts = []
        function fit(item) {
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) {
                var c = kids[i]
                if (!c.visible || c.width <= 0 || c.height <= 0) continue
                var p = c.mapToItem(null, 0, 0)
                if (c.text !== undefined && ('' + c.text) !== '') texts.push('' + c.text)
                if (p.x < -0.5 || p.x + c.width > app.width + 0.5)
                    outside.push({ type: ('' + c).split('(')[0], x: p.x, w: c.width,
                                   text: c.text !== undefined ? ('' + c.text).slice(0, 50) : '' })
                fit(c)
            }
        }
        fit(_dlg.contentItem.parent)
        return JSON.stringify({ outside: outside, texts: texts, title: '' + _dlg.title })
    }
}
'''


def run(cases, shots=None):
    with tempfile.TemporaryDirectory(prefix='open-refusal-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, peer=PEER, cases=cases, shots=shots), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


CASES = [
    dict(name='before-error-en', lang='en_UK', text=BEFORE_ERROR),
    dict(name='before-warning-en', lang='en_UK', text=BEFORE_WARNING),
    dict(name='before-error-ru', lang='ru_RU', text=BEFORE_ERROR),
    dict(name='after-lnd-en', lang='en_UK', node=LND, funding=200_000),
    dict(name='after-unknown-en', lang='en_UK', node='internal error 42', funding=200_000),
    dict(name='after-lnd-ru', lang='ru_RU', node=LND, funding=200_000),
    dict(name='after-long-cln-ru', lang='ru_RU', funding=200_000,
         node=('You gave bad parameters: channel capacity with funding 200000sat, reserves 2000sat/2000sat, '
               'max_htlc_value_in_flight_msat is 200000000msat, htlc_minimum_msat is 0msat, max_accepted_htlcs is 30, '
               'to_self_delay is 1008/144, channel capacity is 195000sat, which is below 250000sat')),
]


class TestTheRefusalOnTheScreen(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.res = run(CASES, shots=os.environ.get('PLATURUM_SHOTS') or None)
        if isinstance(cls.res, dict):
            raise AssertionError(cls.res)
        cls.by = {r['name']: r for r in cls.res}

    def test_the_texts_shown(self):
        self.assertEqual({'after-lnd-en': AFTER_EN, 'after-unknown-en': AFTER_EN_T1},
                         {n: self.by[n]['given'] for n in ('after-lnd-en', 'after-unknown-en')})
        for r in self.res:
            with self.subTest(case=r['name']):
                self.assertIn(r['given'], r['texts'])  # the dialog shows the text it was given, whole

    def test_the_russian_text(self):
        self.assertEqual('Узел отказался открыть канал: он принимает только каналы большего размера. Попробуйте '
                         'сумму больше или другой узел.\n\nОтвет узла: «' + LND + '»',
                         self.by['after-lnd-ru']['given'])
        self.assertEqual('Не удалось открыть канал', self.by['after-lnd-ru']['title'])  # ru_RU.po's row

    def test_the_long_cln_reason_is_on_the_screen(self):
        # BR-493 (brief ui-batch-110a item 4): the item's CLN answer names its reason at its end; the dialog shows the
        # whole reply, that end included (typed from the case above, not from the code)
        reply = ('Ответ узла: «You gave bad parameters: channel capacity with funding 200000sat, reserves '
                 '2000sat/2000sat, max_htlc_value_in_flight_msat is 200000000msat, htlc_minimum_msat is 0msat, '
                 'max_accepted_htlcs is 30, to_self_delay is 1008/144, channel capacity is 195000sat, which is below '
                 '250000sat»')
        self.assertTrue(self.by['after-long-cln-ru']['given'].endswith('\n\n' + reply),
                        self.by['after-long-cln-ru']['given'])
        self.assertIn(self.by['after-long-cln-ru']['given'], self.by['after-long-cln-ru']['texts'])

    def test_nothing_past_the_screen(self):
        self.assertEqual({r['name']: [] for r in self.res}, {r['name']: r['outside'] for r in self.res})
