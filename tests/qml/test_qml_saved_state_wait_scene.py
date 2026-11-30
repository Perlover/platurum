"""Platurum, track state-restore-ui-2 (BR-302), plan v2 D6′, D7′: the REAL SavedStateChoiceSheet.qml over the REAL
QESavedStateChoice (Python), on a 360 dp phone, light and dark, text 100 % and 150 %, en / ru / de / el.

Behaviour, in a subprocess (offscreen Qt, the app's Material style with Roboto, the real QEConfig for the text scale and
the theme, the app's translator over the shipped catalog — the frame of test_qml_close_from_state_scene): the sheet file
is loaded as it ships, its object is the product's class; what stands in is only the core under it (a recorder of
LNWallet's calls with the facts of one or two channels of one silent node) and the window's authentication (it proceeds
at once and records the method). What the cells measure:
- C-S1: nothing visible reaches past 360 dp (nor before 0) in every phase, scale, theme and language;
- C-S2: before the ack every choice is off; ticked → on; «Wait one day» → the authentication (method 'wallet') and
  exactly one core call set_saved_state_choice(cid, '1d'); no choice is made by opening the sheet (no default);
- the wait mode (a 7-day deadline waits): «Wait one day» is not offered (earlier), «Wait 7 days» and «Close now» are;
- the mode `none` (our network refuses): the reason line, no ack, no choice — only «Close».
Expected values: the plan's rules and the English texts typed by hand.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .test_qml_close_from_state_scene import _SCRIPT as _CLOSE_SCRIPT, _PAGE_SCRIPT, _enclosing, M3, ROOT

_HEAD = _CLOSE_SCRIPT.split("NODE = 'Kestrel")[0]

_SCRIPT = _HEAD + r'''
import types
from electrum.lnworker import SavedStateCheck
from electrum.gui.qml.qechannelrestore import QESavedStateChoice

NODE = 'Kestrel Mountain Lightning Node'
C1, C2 = b'\x11' * 32, b'\x22' * 32

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

class LW:
    SAVED_STATE_DELAYS = {'1d': 86400, '7d': 604800}
    SAVED_STATE_REACH_WINDOW = 600
    def __init__(self):
        self.calls = []
        self.network_off = False
        self.choice = None
        self.channel_backups = {c: types.SimpleNamespace(node_id=b'\x02' + b'\xab' * 32, short_channel_id=None,
                                                         cb=types.SimpleNamespace(remote_delay=1008)) for c in (C1, C2)}
        self.lnpeermgr = types.SimpleNamespace(get_peer_by_pubkey=lambda n: None, get_node_alias=lambda n: NODE)
        self.wallet = types.SimpleNamespace(is_up_to_date=lambda: True, network=None, storage=None)
    def check_close_from_saved_state(self, cid):
        return SavedStateCheck(None, 'clean', 1021, 1764338520, 'ab' * 32, 1336115, 1008, self.choice, None, None, 2000)
    def our_network_refusal(self):
        return 'our_network' if self.network_off else None
    def node_reached_since(self, node, ts):
        return False
    def _ss_proxy_on(self):
        return False
    def set_saved_state_choice(self, cid, kind, **kw):
        self.calls.append((cid.hex()[:2], kind))
        return None
    def saved_state_summary(self, cid):
        return {'choice': {'kind': '1d', 'ts': int(time.time()), 'deadline_ts': int(time.time()) + 86400}}

LWI = LW()

class Wallet(QObject):
    def __init__(self):
        super().__init__()
        self.wallet = types.SimpleNamespace(lnworker=LWI)

class FX(QObject):
    changed = pyqtSignal()
    quotesUpdated = pyqtSignal()
    historyUpdated = pyqtSignal()
    @pyqtProperty(bool, notify=changed)
    def enabled(self): return False
    @pyqtProperty(bool, notify=changed)
    def historicRates(self): return False
    @pyqtProperty(str, notify=changed)
    def fiatCurrency(self): return ''
    @pyqtSlot(QVariant, result=str)
    def fiatValue(self, a): return ''
    @pyqtSlot(QVariant, int, result=str)
    def fiatValueHistoric(self, a, t): return ''
    @pyqtSlot(int, result=bool)
    def isRecent(self, t): return True

class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._w = Wallet()
        self._fx = FX()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(QESavedStateChoice, 'org.electrum', 1, 0, 'SavedStateChoice')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
config.GUI_QML_M3_TEXT_SCALE = args['setting']
config.GUI_QML_M3_THEME = args['theme']
qeconfig = QEConfig(config)
engine = QQmlEngine()
ctx = engine.rootContext()
appcontroller, daemon = AppController(), Daemon()
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('FixedFont', 'monospace')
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

def m():
    return json.loads(w.measure())

out = []
for lang in args['langs']:
    i18n.set_language(lang)
    engine.retranslate()
    settle()
    r = {'lang': lang}
    LWI.calls.clear(); LWI.choice = None; LWI.network_off = False
    w.openSheet(json.dumps([C1.hex()]), 1.0)
    settle()
    r['before'] = m()
    r['calls_opened'] = list(LWI.calls)
    w.tick('savedStateChoiceAck')
    settle()
    r['ticked'] = m()
    w.tick('savedStateChoiceWait1d')
    settle()
    r['after'] = m()
    r['calls'] = list(LWI.calls)
    r['auth'] = json.loads(w.authsJson())
    w.closeSheet(); settle()
    # a group of two channels of the node
    w.openSheet(json.dumps([C1.hex(), C2.hex()]), 1.0)
    settle()
    r['group'] = m()
    w.closeSheet(); settle()
    # the wait mode: a 7-day deadline waits
    LWI.choice = {'kind': '7d', 'ts': int(time.time()) - 10, 'deadline_ts': int(time.time()) - 10 + 604800}
    w.openSheet(json.dumps([C1.hex()]), 0)
    settle()
    r['wait'] = m()
    w.closeSheet(); settle()
    # fix2 B-N4: the sheet's 5-s timer brings the choices back after a moment without network (one language: ~12 s)
    if lang == 'en_UK':
        LWI.choice = None; LWI.network_off = False
        w.openSheet(json.dumps([C1.hex()]), 1.0)
        settle()
        LWI.network_off = True
        settle(6.5)
        r['net_off'] = m()['items']['savedStateChoiceWait1d']['visible']
        LWI.network_off = False
        settle(6.5)
        r['net_back'] = m()['items']['savedStateChoiceWait1d']['visible']
        w.closeSheet(); settle()
    # our network refuses: no choice
    LWI.choice = None; LWI.network_off = True
    w.openSheet(json.dumps([C1.hex()]), 1.0)
    settle()
    r['none'] = m()
    w.closeSheet(); settle()
    out.append(r)
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property alias keyboardFreeZone: _kfz
    property var _sheet: null
    property var auths: []
    Item {
        id: _kfz
        parent: Overlay.overlay
        width: parent.width
        height: parent.height
        property string state: 'hidden'
    }
    function handleAuthRequired(o, method, text) {
        var a = auths
        a.push(method + '|' + text)
        auths = a
        o.authProceed()
    }
    function authsJson() { var a = JSON.stringify(auths); auths = []; return a }
    function openSheet(j, since) {
        var component = Qt.createComponent(Qt.resolvedUrl('SavedStateChoiceSheet.qml'))
        if (component.status !== Component.Ready) console.log('ERR ' + component.errorString())
        _sheet = component.createObject(app, { cids: JSON.parse(j), since: since })
        _sheet.open()
    }
    function closeSheet() {
        if (_sheet) { _sheet.closeNow() }
        _sheet = null
    }
    function walk(item, fn) {
        fn(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) walk(kids[i], fn)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0) walk(item.contentItem, fn)
    }
    function root() { return _sheet.contentItem.parent }
    function byName(name) {
        var found = null
        walk(root(), function(it) { if (!found && it.objectName === name) found = it })
        return found
    }
    function tick(name) { byName(name).click() }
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
        fit(root())
        var names = ['savedStateChoiceAmount', 'savedStateChoiceAck', 'savedStateChoiceWait1d', 'savedStateChoiceWait7d', 'savedStateChoiceNow',
                     'savedStateChoiceLater', 'savedStateChoiceLine', 'savedStateChoiceWarning', 'savedStateChoiceF5']
        var st = {}
        for (var i = 0; i < names.length; i++) {
            var it = byName(names[i])
            st[names[i]] = it ? { visible: it.visible, enabled: it.enabled, checked: it.checked === true,
                                  text: it.text !== undefined ? '' + it.text : '' } : null
        }
        var rows = 0
        walk(root(), function(it) { if (it.objectName === 'savedStateChoiceRow' && it.visible) rows++ })
        return JSON.stringify({ outside: outside, items: st, rows: rows, title: '' + _sheet.title, texts: texts })
    }
}
'''


def run(setting, theme, langs=('en_UK', 'ru_RU', 'de_DE', 'el_GR')):
    with tempfile.TemporaryDirectory(prefix='saved-wait-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, setting=setting, theme=theme, langs=list(langs)), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


class TestTheSheet(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {(s, t): run(s, t) for s, t in ((100, 'light'), (150, 'dark'))}

    def each(self):
        for key, r in self.runs.items():
            self.assertIsInstance(r, list, r)
            for one in r:
                yield key, one

    def test_c_s2_the_ack_gates_every_choice_and_one_call(self):
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                b, t = one['before']['items'], one['ticked']['items']
                self.assertEqual(([], True, False, False, False, False),
                                 (one['calls_opened'], b['savedStateChoiceAck']['visible'],
                                  b['savedStateChoiceAck']['checked'], b['savedStateChoiceWait1d']['enabled'],
                                  b['savedStateChoiceWait7d']['enabled'], b['savedStateChoiceNow']['enabled']))
                self.assertEqual((True, True, True, True),
                                 (t['savedStateChoiceAck']['checked'], t['savedStateChoiceWait1d']['enabled'],
                                  t['savedStateChoiceWait7d']['enabled'], t['savedStateChoiceNow']['enabled']))
                self.assertEqual(([['11', '1d']], ['wallet|Let the wallet close the channel by itself at the deadline?']
                                  if one['lang'] == 'en_UK' else 1),
                                 (one['calls'], one['auth'] if one['lang'] == 'en_UK' else len(one['auth'])))
                self.assertEqual((False, False), (one['after']['items']['savedStateChoiceAck']['visible'],
                                                  one['after']['items']['savedStateChoiceWait1d']['visible']))

    def test_the_amount_of_one_channel_only(self):
        """frames F1 (the warning's «your part shown above»): one channel → its amount row; a group → none"""
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                self.assertEqual((True, False), (one['before']['items']['savedStateChoiceAmount']['visible'],
                                                 one['group']['items']['savedStateChoiceAmount']['visible']))

    def test_fix2_b_n4_the_choices_come_back_with_the_network(self):
        """the sheet's timer (its QML condition) keeps refreshing while the sheet offers nothing for a moment"""
        for key, one in self.each():
            if one['lang'] != 'en_UK':
                continue
            with self.subTest(key=key):
                self.assertEqual((False, True), (one.get('net_off'), one.get('net_back')))

    def test_the_wait_mode_offers_only_later(self):
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                s = one['wait']['items']
                self.assertEqual((False, True, True), (s['savedStateChoiceWait1d']['visible'],
                                                       s['savedStateChoiceWait7d']['visible'],
                                                       s['savedStateChoiceNow']['visible']))

    def test_the_mode_none_has_no_choice(self):
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                s = one['none']['items']
                self.assertEqual((True, False, False, False, True),
                                 (s['savedStateChoiceLine']['visible'], s['savedStateChoiceAck']['visible'],
                                  s['savedStateChoiceNow']['visible'], s['savedStateChoiceWarning']['visible'],
                                  s['savedStateChoiceLater']['visible']))
                if one['lang'] == 'en_UK':
                    self.assertEqual(('The wallet has no working connection to the network right now, so it cannot tell '
                                      'whether Kestrel Mountain Lightning Node is silent. Try again when it is connected.',
                                      'Close', 'The wallet cannot tell whether Kestrel Mountain Lightning Node answers'),
                                     (s['savedStateChoiceLine']['text'], s['savedStateChoiceLater']['text'],
                                      one['none']['title']))

    def test_c_s1_nothing_past_360_dp(self):
        for key, one in self.each():
            for phase in ('before', 'ticked', 'after', 'group', 'wait', 'none'):
                with self.subTest(key=key, lang=one['lang'], phase=phase):
                    self.assertEqual([], one[phase]['outside'])
            with self.subTest(key=key, lang=one['lang'], phase='group rows'):
                self.assertEqual((1, 2), (one['before']['rows'], one['group']['rows']))


# --- linter (reads ChannelDetailsPage.qml as text): the deadline block and its timer --------------------------------

def _deadline_scene():
    src = open(os.path.join(M3, 'ChannelDetailsPage.qml'), encoding='utf-8').read()
    blocks = (_enclosing(src, 'ColumnLayout', "objectName: 'channelDetailsOffline'") + '\n'
              + _enclosing(src, 'ColumnLayout', "objectName: 'channelDetailsDeadline'"))
    return r'''ApplicationWindow {
    id: root
    width: 360
    height: 800
    visible: true
    property QtObject m3: M3Theme {}
    property int refreshed: 0
    property int cancelled: 0
    function closeChannel() {}
    function openSavedStateChoice() {}
    QtObject {
        id: channeldetails
        property bool isBackup: true
        property string backupRequestState: 'offline'
        property string backupOfflineText: 'Kestrel did not answer. Try again later.'
        property bool canRequestForceClose: true
        property string fromStateProgress: ''
        property string fromStateDeadline: ''
        function refreshDeadline() { root.refreshed++ }
        function cancelSavedStateChoice() { root.cancelled++ }
    }
    function setCase(j) {
        var c = JSON.parse(j)
        for (var k in c) channeldetails[k] = c[k]
    }
    function find(item, name) {
        if (item.objectName === name) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var r = find(kids[i], name); if (r) return r }
        var d = item.data || []
        for (var i2 = 0; i2 < d.length; i2++) if (d[i2] && d[i2].objectName === name) return d[i2]
        return null
    }
    function measure() {
        var timer = find(col, 'channelDetailsDeadlineTimer')
        return JSON.stringify({ offline: find(col, 'channelDetailsOffline').visible,
                                deadline: find(col, 'channelDetailsDeadline').visible,
                                timer: timer ? timer.running : null, interval: timer ? timer.interval : null })
    }
    ColumnLayout {
        id: col
        width: root.width
''' + blocks + '''
    }
}
''', src


class TestTheDeadlineBlock(unittest.TestCase):
    """linter (ChannelDetailsPage.qml cut as text, a stand-in channeldetails): C-S3 — the deadline block shows with its
    line, hides the offline line and «Retry», and its 60 s timer runs only while the line shows"""

    def test_c_s3_the_block_and_its_timer(self):
        scene, _src = _deadline_scene()
        cases = [dict(fromStateDeadline=''), dict(fromStateDeadline='We will close the channel ourselves …'),
                 dict(fromStateDeadline='')]
        with tempfile.TemporaryDirectory(prefix='deadline-page-') as d:
            path = os.path.join(d, 'scene.qml')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(scene)
            argf = os.path.join(d, 'args.json')
            with open(argf, 'w', encoding='utf-8') as f:
                json.dump(dict(m3=M3, scene=path, langs=[], cases=cases), f)
            proc = subprocess.run([sys.executable, '-c', _PAGE_SCRIPT, argf], capture_output=True, text=True,
                                  cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM='offscreen',
                                                     QT_QUICK_CONTROLS_STYLE='Material'), timeout=300)
        line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
        self.assertIsNotNone(line, proc.stdout[-2000:] + proc.stderr[-3000:])
        got = json.loads(line[5:])
        self.assertIsInstance(got, list, got)
        self.assertEqual([{'offline': True, 'deadline': False, 'timer': False, 'interval': 60000},
                          {'offline': False, 'deadline': True, 'timer': True, 'interval': 60000},
                          {'offline': True, 'deadline': False, 'timer': False, 'interval': 60000}], got)
