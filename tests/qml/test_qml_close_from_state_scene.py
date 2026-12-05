"""Platurum, track state-restore-ui (BR-296 slice 1), plan v2 + edits E1–E8: the REAL CloseChannelDialog.qml with its
4th way «Close now from the saved state», on a 360 dp phone, light and dark, text 100 % and 150 %, en / ru / de / el.

Behaviour, in a subprocess (offscreen Qt, the app's Material style with Roboto, the real QEConfig for the text scale and
the theme, the app's translator over the shipped catalog compiled by the shipped compiler — as test_qml_channel_backup_ui):
the dialog file is loaded as it ships. Its `ChannelDetails` is a stand-in registered under the same QML name — it holds
the state of the plan's rows (D4: live, waiting, refused) and its texts are COMPUTED BY THE REAL module functions of
qechanneldetails under the language of the run (the honest warning, the F5 line, the reason lines, the delay, the busy
line); it records every closeChannel() call. What the cells measure (the plan's V2, V3, V15, S2/S5 of the checker):
- S1: the default choice of a channel that can be asked to close is «Request Force-close» (the handler is live); then
  «Close now» chosen: the facts, the warning, the F5 line and the ack are shown, the top message hidden, the button says
  «Close from the copy» and is off until the ack is ticked;
- S2: ticked → on; pressed → exactly one closeChannel('from_state');
- S3: ticked, then the row stops being live → the ack is cleared and the button is off;
- S7: «Close now» chosen and ticked, then a channel event → still chosen, still ticked;
- S6: a run of «Close now» → the busy line is the one of «Close now», and the back button cannot close the dialog;
- S4: «Close now» the only live way of a backup → nothing is chosen by itself, the button is off (the code before
  this track chose the disabled «Local Force-close»);
- S5: a refused row (a stale copy) → off, its reason shown, a tap does not choose it, no facts, no ack;
- fit: no visible item reaches past 360 dp (nor before 0), at every scale, theme and language.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

_SCRIPT = r'''
import importlib.util, json, os, sys, tempfile, time
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, QCoreApplication, QEvent, QVariant
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum import i18n
from electrum.simple_config import SimpleConfig
from electrum.gui.common_qt.i18n import ElectrumTranslator
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml import qechanneldetails as cdm

spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
tmp = tempfile.mkdtemp(prefix='close-state-')
fork, empty = os.path.join(tmp, 'fork'), os.path.join(tmp, 'empty')
os.makedirs(empty)
for lang in args['langs']:
    po = os.path.join('contrib', 'platurum', 'locale', 'po', lang + '.po')
    if os.path.exists(po):
        tool.compile_po(po, os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty

NODE = 'Kestrel Mountain Lightning Node'

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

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
        self._fx = FX()
        self._w = QObject()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx

INSTANCES = []

class Details(QObject):
    """the stand-in of QEChannelDetails: the state of a row of the plan's table D4"""
    channelChanged = pyqtSignal()
    fromStateChanged = pyqtSignal()
    isClosingChanged = pyqtSignal()
    walletChanged = pyqtSignal()
    channelidChanged = pyqtSignal()
    channelCloseSuccess = pyqtSignal()
    channelCloseFailed = pyqtSignal([str], arguments=['message'])
    savedStateOffered = pyqtSignal(str, float, arguments=['cid', 'since'])  # BR-302 (plan v2 D5 b)
    authRequired = pyqtSignal([str, str], arguments=['method', 'authMessage'])

    def __init__(self, parent=None):
        super().__init__(parent)
        self.s = dict(STATE)
        self.calls = []
        self._amount = QEAmount(amount_sat=1336115)
        self._wallet = None
        self._cid = ''
        INSTANCES.append(self)

    def set(self, **kw):
        self.s.update(kw)
        self.fromStateChanged.emit()
        self.isClosingChanged.emit()

    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self): return self._wallet
    @wallet.setter
    def wallet(self, w): self._wallet = w
    @pyqtProperty(str, notify=channelidChanged)
    def channelid(self): return self._cid
    @channelid.setter
    def channelid(self, c): self._cid = c

    def _p(name, kind=str, sig='fromStateChanged'):
        return pyqtProperty(kind, lambda self: self.s[name], notify=sig)
    name = pyqtProperty(str, lambda self: NODE, notify=channelChanged)
    shortCid = pyqtProperty(str, lambda self: '812x3x0', notify=channelChanged)
    pubkey = pyqtProperty(str, lambda self: '02' + 'ab' * 32, notify=channelChanged)
    messageForceClose = pyqtProperty(str, lambda self: 'If you request a force-close, the other node will be asked to close the channel.', notify=channelChanged)
    messageForceCloseBackup = pyqtProperty(str, lambda self: '', notify=channelChanged)
    toSelfDelay = pyqtProperty(int, lambda self: 1008, notify=channelChanged)
    isBackup = pyqtProperty(bool, lambda self: self.s.get('backup', True), notify=channelChanged)
    canCoopClose = pyqtProperty(bool, lambda self: self.s['coop'], notify=channelChanged)
    canRequestForceClose = pyqtProperty(bool, lambda self: self.s['request'], notify=channelChanged)
    canLocalForceClose = pyqtProperty(bool, lambda self: self.s['local'], notify=channelChanged)
    canClose = pyqtProperty(bool, lambda self: self.s['coop'] or self.s['request'] or self.s['live'], notify=fromStateChanged)
    isClosing = pyqtProperty(bool, lambda self: self.s['closing'], notify=isClosingChanged)
    fromStateShown = pyqtProperty(bool, lambda self: self.s['shown'], notify=fromStateChanged)
    fromStateLive = pyqtProperty(bool, lambda self: self.s['live'] and not self.s['closing'], notify=fromStateChanged)
    fromStateWaiting = pyqtProperty(bool, lambda self: self.s.get('waiting', False), notify=fromStateChanged)
    fromStateFacts = pyqtProperty(bool, lambda self: self.s['facts'], notify=fromStateChanged)
    fromStateReason = pyqtProperty(str, lambda self: self.s['reason'], notify=fromStateChanged)
    fromStateSaved = pyqtProperty(str, lambda self: '2026-11-28 14:02', notify=fromStateChanged)
    fromStateNumber = pyqtProperty(str, lambda self: '1021', notify=fromStateChanged)
    fromStateDelay = pyqtProperty(str, lambda self: cdm.from_state_delay_text(1008), notify=fromStateChanged)
    fromStateLowFee = pyqtProperty(str, lambda self: cdm.from_state_lowfee_text(), notify=fromStateChanged)
    fromStateWarning = pyqtProperty(str, lambda self: cdm.from_state_warning_text(1764338520, NODE), notify=fromStateChanged)
    fromStateF5 = pyqtProperty(str, lambda self: cdm.from_state_f5_text(), notify=fromStateChanged)
    fromStateBusyText = pyqtProperty(str, lambda self: cdm.from_state_busy_text(NODE), notify=fromStateChanged)
    fromStateDoneText = pyqtProperty(str, lambda self: '', notify=fromStateChanged)
    @pyqtProperty(QEAmount, notify=fromStateChanged)
    def fromStateAmount(self): return self._amount

    @pyqtSlot(str)
    def closeChannel(self, t): self.calls.append(t)
    @pyqtSlot(result=str)
    def channelBackup(self): return ''
    @pyqtSlot()
    def refreshFromState(self): pass
    @pyqtSlot()
    def authProceed(self): pass
    @pyqtSlot()
    def authCancel(self): pass

LIVE = dict(coop=False, request=True, local=True, shown=True, live=True, facts=True, reason='', closing=False)
STATE = dict(LIVE)

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Details, 'org.electrum', 1, 0, 'ChannelDetails')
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

def settle(s=0.3):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

def measure():
    return json.loads(w.measure())

def dialog(state):
    """a new dialog over a stand-in in `state`; the stand-in's first channelChanged comes after its properties, as the
    real object's load() emits it"""
    STATE.clear(); STATE.update(state)
    INSTANCES.clear()
    w.openDialog()
    settle()
    d = INSTANCES[-1]
    d.channelChanged.emit()
    settle()
    return d

out = []
for lang in args['langs']:
    i18n.set_language(lang)
    engine.retranslate()
    settle()
    r = {'lang': lang}
    d = dialog(LIVE)
    r['s1_default'] = measure()
    w.choose('from_state')
    settle()
    r['s1_chosen'] = measure()
    w.tickAck()
    settle()
    r['s2_ticked'] = measure()
    w.pressBar()
    settle()
    r['s2_calls'] = list(d.calls)
    # S7: a channel event keeps the choice and the ack
    d.channelChanged.emit()
    settle()
    r['s7_after_event'] = measure()
    # S6: the run of «Close now» (the bar pressed above set the dialog's closing method)
    d.set(closing=True)
    settle()
    r['s6_running'] = measure()
    d.set(closing=False)
    settle()
    # S3: the row stops being live
    d.set(live=False, reason=cdm.from_state_reason_text('reachable', NODE))
    settle()
    r['s3_left_live'] = measure()
    w.closeDialog()
    settle()
    # S4: «Close now» the only live way of a backup
    dialog(dict(LIVE, request=False))
    r['s4_only_way'] = measure()
    w.closeDialog()
    settle()
    # S5: a refused row (a stale copy)
    dialog(dict(LIVE, live=False, facts=False, reason=cdm.from_state_reason_text('stale', NODE)))
    w.choose('from_state')
    settle()
    r['s5_refused'] = measure()
    w.closeDialog()
    settle()
    # fix1 F-B3 (B's P1): ticked, another way chosen, «Close now» chosen again → the ack is cleared, the bar off
    dialog(LIVE)
    w.choose('from_state'); settle()
    w.tickAck(); settle()
    w.choose('remote_force'); settle()
    w.choose('from_state'); settle()
    r['b3_back_to_close_now'] = measure()
    w.closeDialog(); settle()
    # fix1 F-B2 (B's P2): an ORDINARY channel opened while only the local force-close is possible, then the peer is
    # good (a channel event) → the default moves to cooperative while the person has not chosen; once they chose, never
    d = dialog(dict(LIVE, backup=False, shown=False, live=False, facts=False, coop=False, request=False, local=True))
    r['b2_opened'] = measure()
    d.s['coop'] = True
    d.channelChanged.emit(); settle()
    r['b2_peer_good'] = measure()
    w.closeDialog(); settle()
    d = dialog(dict(LIVE, backup=False, shown=False, live=False, facts=False, coop=False, request=False, local=True))
    w.choose('local_force'); settle()
    d.s['coop'] = True
    d.channelChanged.emit(); settle()
    r['b2_person_chose'] = measure()
    w.closeDialog(); settle()
    # fix1 D-B5: the 5 s timer runs only while the row waits, and not once the dialog is closed
    d = dialog(dict(LIVE, live=False, waiting=True, reason=cdm.from_state_reason_text('history', NODE)))
    r['b5_waiting'] = measure()
    w.closeOnly(); settle()
    r['b5_closed_timer'] = w.timerRunning()
    w.closeDialog(); settle()
    dialog(LIVE)
    r['b5_live'] = measure()
    w.closeDialog(); settle()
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

    function openDialog() {
        var component = Qt.createComponent(Qt.resolvedUrl('CloseChannelDialog.qml'))
        if (component.status !== Component.Ready) console.log('ERR ' + component.errorString())
        _dlg = component.createObject(app, { channelid: 'ab' })
        _dlg.open()
    }
    function closeOnly() { if (_dlg) { _dlg.allowClose = true; _dlg.close() } }
    function timerRunning() {
        // a Timer is no Item: it sits in the popup's contentData, not among children
        var d = _dlg.contentData || []
        for (var i = 0; i < d.length; i++) if (d[i] && d[i].objectName === 'closeFromStateTimer') return d[i].running
        return null
    }
    function closeDialog() {
        if (_dlg) { _dlg.allowClose = true; _dlg.close(); _dlg.destroy() }
        _dlg = null
    }

    function walk(item, fn) {
        fn(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) walk(kids[i], fn)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0) walk(item.contentItem, fn)
    }
    function root() { return _dlg.contentItem.parent }
    function byName(name) {
        var found = null
        walk(root(), function(it) { if (!found && it.objectName === name) found = it })
        return found
    }
    function rows() {
        var r = []
        walk(root(), function(it) { if (it.closetype !== undefined && r.indexOf(it) < 0) r.push(it) })
        return r
    }
    function choose(t) {
        var rs = rows()
        for (var i = 0; i < rs.length; i++) if (rs[i].closetype === t) rs[i].click()
    }
    function tickAck() { byName('closeFromStateAck').click() }
    function pressBar() { byName('closeChannelBar').clicked() }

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
        var checked = null
        var rs = rows(), states = {}
        for (var i = 0; i < rs.length; i++) {
            states[rs[i].closetype] = { visible: rs[i].visible, enabled: rs[i].enabled, checked: rs[i].checked }
            if (rs[i].checked) checked = rs[i].closetype
        }
        var bar = byName('closeChannelBar'), ack = byName('closeFromStateAck'), facts = byName('closeFromStateFacts')
        var reason = byName('closeFromStateReason'), busy = byName('closeBusyText')
        var top = null
        walk(root(), function(it) {
            if (top === null && it.text !== undefined && ('' + it.text).indexOf('If you request a force-close') === 0) top = it
        })
        return JSON.stringify({
            checked: checked, rows: states, barEnabled: bar.enabled, barText: '' + bar.text,
            ackShown: ack.visible, ackChecked: ack.checked, factsShown: facts.visible,
            reasonShown: reason.visible, reason: '' + reason.text, busyShown: busy.visible, busy: '' + busy.text,
            topShown: top ? top.visible : null, allowClose: _dlg.allowClose, outside: outside, texts: texts,
            timer: timerRunning()
        })
    }
}
'''


def run(setting, theme, langs=('en_UK', 'ru_RU', 'de_DE', 'el_GR')):
    with tempfile.TemporaryDirectory(prefix='close-state-') as d:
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


BUSY_EN = ('Checking the copy: the wallet reads the backup files again, tries Kestrel Mountain Lightning Node once more '
           'and looks at the blockchain. This can take a few minutes.')
STALE_EN = ('This copy was saved while a payment was in progress, or when the wallet found that its channel state was '
            'behind: it may be out of date, so the channel cannot be closed from it.')  # BR-340


class TestTheCloseDialog(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {(s, t): run(s, t) for s, t in ((100, 'light'), (150, 'dark'))}

    def each(self):
        for key, r in self.runs.items():
            self.assertIsInstance(r, list, r)
            for one in r:
                yield key, one

    def test_s1_default_then_close_now_chosen(self):
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                a, b = one['s1_default'], one['s1_chosen']
                self.assertEqual(('remote_force', True, 'from_state', True, True, True, False, False),
                                 (a['checked'], a['topShown'], b['checked'], b['factsShown'], b['ackShown'],
                                  b['rows']['from_state']['enabled'], b['ackChecked'], b['barEnabled']))
                self.assertEqual(False, b['topShown'])
                if one['lang'] == 'en_UK':
                    self.assertEqual(('Close channel', 'Close from the copy'), (a['barText'], b['barText']))

    def test_s2_ticked_and_pressed_once(self):
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                self.assertEqual((True, True, ['from_state']),
                                 (one['s2_ticked']['ackChecked'], one['s2_ticked']['barEnabled'], one['s2_calls']))

    def test_s7_a_channel_event_keeps_the_choice(self):
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                e = one['s7_after_event']
                self.assertEqual(('from_state', True, True), (e['checked'], e['ackChecked'], e['barEnabled']))

    def test_s6_the_busy_line_of_close_now(self):
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                s = one['s6_running']
                self.assertEqual((True, False, False), (s['busyShown'], s['allowClose'], s['barEnabled']))
                if one['lang'] == 'en_UK':
                    self.assertEqual(BUSY_EN, s['busy'])

    def test_s3_leaving_live_clears_the_ack(self):
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                s = one['s3_left_live']
                self.assertEqual((False, False, False, True), (s['ackChecked'], s['barEnabled'],
                                                               s['rows']['from_state']['enabled'], s['reasonShown']))

    def test_s4_never_a_default_for_the_only_way(self):
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                s = one['s4_only_way']
                self.assertEqual((None, False, True), (s['checked'], s['barEnabled'], s['rows']['from_state']['enabled']))

    def test_s5_a_refused_row(self):
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                s = one['s5_refused']
                self.assertEqual(('remote_force', False, True, False, False, False),
                                 (s['checked'], s['rows']['from_state']['enabled'], s['reasonShown'], s['factsShown'],
                                  s['ackShown'], s['rows']['from_state']['checked']))
                if one['lang'] == 'en_UK':
                    self.assertEqual(STALE_EN, s['reason'])

    def test_b3_another_choice_clears_the_ack(self):
        """fix1 F-B3: ticked, «Request Force-close» chosen, «Close now» chosen again → unticked, the bar off"""
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                s = one['b3_back_to_close_now']
                self.assertEqual(('from_state', False, False), (s['checked'], s['ackChecked'], s['barEnabled']))

    def test_b2_the_default_follows_until_the_person_chooses(self):
        """fix1 F-B2: an ordinary channel — local force-close the default at open; the peer good → cooperative; a
        person who chose local force-close keeps it"""
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                self.assertEqual(('local_force', 'cooperative', 'local_force', False),
                                 (one['b2_opened']['checked'], one['b2_peer_good']['checked'],
                                  one['b2_person_chose']['checked'], one['b2_opened']['rows']['from_state']['visible']))

    def test_b5_the_timer_runs_only_while_waiting(self):
        """fix1 D-B5: the row waits → the timer runs; the dialog closed → it stops; the row live → it does not run"""
        for key, one in self.each():
            with self.subTest(key=key, lang=one['lang']):
                self.assertEqual((True, False, False),
                                 (one['b5_waiting']['timer'], one['b5_closed_timer'], one['b5_live']['timer']))

    def test_nothing_past_360_dp(self):
        for key, one in self.each():
            for phase in ('s1_default', 's1_chosen', 's2_ticked', 's6_running', 's3_left_live', 's4_only_way',
                          's5_refused'):
                with self.subTest(key=key, lang=one['lang'], phase=phase):
                    self.assertEqual([], one[phase]['outside'])


# --- linter (reads ChannelDetailsPage.qml as text): the page's progress block and its offline block -----------------

def _block_from(src, start):
    depth = 0
    for j in range(src.index('{', start), len(src)):
        depth += {'{': 1, '}': -1}.get(src[j], 0)
        if depth == 0:
            return src[start:j + 1]
    raise ValueError('unbalanced braces')


def _enclosing(src, typ, marker):
    start = src.rfind(typ + ' {', 0, src.index(marker))
    return _block_from(src, src.rfind('\n', 0, start) + 1)


_PAGE_SCRIPT = _SCRIPT.split("NODE = 'Kestrel")[0] + r'''
class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')  # the module M3Theme imports
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
qeconfig = QEConfig(config)
engine = QQmlEngine()
ctx = engine.rootContext()
ac = AppController()
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', ac)
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(args['scene'], encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()})); sys.stdout.flush(); os._exit(0)
def settle(s=0.2):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
out = []
for case in args['cases']:
    w.setCase(json.dumps(case))
    settle()
    out.append(json.loads(w.measure()))
print('JSON ' + json.dumps(out)); sys.stdout.flush(); os._exit(0)
'''


def _page_scene():
    src = open(os.path.join(M3, 'ChannelDetailsPage.qml'), encoding='utf-8').read()
    blocks = (_enclosing(src, 'ColumnLayout', "objectName: 'channelDetailsOffline'") + '\n'
              + _enclosing(src, 'ColumnLayout', "objectName: 'channelDetailsFromState'") + '\n'
              # BR-297 (state-justice): the progress block's margin reads the open-often card — it is cut with it
              + _enclosing(src, 'M3InfoText', "objectName: 'channelDetailsOpenOften'"))
    return r'''ApplicationWindow {
    id: root
    width: 360
    height: 800
    visible: true
    property QtObject m3: M3Theme {}
    function closeChannel() {}
    QtObject {
        id: channeldetails
        property bool isBackup: true
        property string backupRequestState: ''
        property string backupOfflineText: 'Kestrel did not answer. Try again later.'
        property bool canRequestForceClose: true
        property string fromStateProgress: ''
        property string fromStateProgressText: ''
        property string fromStateBroadcastNote: ''
        property string fromStateDeadline: ''
        property string fromStateOpenOften: ''
    }
    function setCase(j) {
        var c = JSON.parse(j)
        for (var k in c) channeldetails[k] = c[k]
    }
    function find(item, name) {
        if (item.objectName === name) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var r = find(kids[i], name); if (r) return r }
        return null
    }
    function measure() {
        return JSON.stringify({ offline: find(col, 'channelDetailsOffline').visible,
                                progress: find(col, 'channelDetailsFromState').visible,
                                tone: find(col, 'channelDetailsFromStateLine') ? find(col, 'channelDetailsFromStateLine').tone : null,
                                note: find(col, 'channelDetailsBroadcastNote').visible })
    }
    ColumnLayout {
        id: col
        width: root.width
''' + blocks + '''
    }
}
''', src


def _justice_scene(width):
    """BR-297 (state-justice, check E5): the four blocks of the saved-state family on the page — offline, deadline,
    progress, open-often — cut from ChannelDetailsPage.qml, in their order, at `width`; measure() reports each block's
    visibility, geometry and bottom margin, and each card's text height against its wrapped need"""
    src = open(os.path.join(M3, 'ChannelDetailsPage.qml'), encoding='utf-8').read()
    blocks = '\n'.join([_enclosing(src, 'ColumnLayout', "objectName: 'channelDetailsOffline'"),
                         _enclosing(src, 'ColumnLayout', "objectName: 'channelDetailsDeadline'"),
                         _enclosing(src, 'ColumnLayout', "objectName: 'channelDetailsFromState'"),
                         _enclosing(src, 'M3InfoText', "objectName: 'channelDetailsOpenOften'")])
    return r'''ApplicationWindow {
    id: root
    width: %d
    height: 2000
    visible: true
    property QtObject m3: M3Theme {}
    function closeChannel() {}
    function openSavedStateChoice() {}
    QtObject {
        id: channeldetails
        property bool isBackup: true
        property string backupRequestState: ''
        property string backupOfflineText: 'Kestrel did not answer the request to close the channel. Try again later.'
        property bool canRequestForceClose: true
        property string fromStateProgress: ''
        property string fromStateProgressText: ''
        property string fromStateBroadcastNote: ''
        property string fromStateDeadline: ''
        property string fromStateOpenOften: ''
        function refreshDeadline() {}
        function cancelSavedStateChoice() {}
    }
    function setCase(j) {
        var c = JSON.parse(j)
        for (var k in c) channeldetails[k] = c[k]
    }
    function find(item, name) {
        if (item.objectName === name) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var r = find(kids[i], name); if (r) return r }
        return null
    }
    function measure() {
        var names = ['channelDetailsOffline', 'channelDetailsDeadline', 'channelDetailsFromState', 'channelDetailsOpenOften']
        var out = {}
        for (var i = 0; i < names.length; i++) {
            var it = find(col, names[i])
            out[names[i]] = { visible: it.visible, x: it.x, y: it.y, w: it.width, h: it.height,
                              ih: it.implicitHeight, bottom: it.Layout.bottomMargin }
        }
        var line = find(col, 'channelDetailsFromStateLine')
        out.tone = line.tone
        out.openTone = find(col, 'channelDetailsOpenOften').tone
        out.width = root.width
        out.space8 = m3.space8
        return JSON.stringify(out)
    }
    ColumnLayout {
        id: col
        width: root.width
''' % width + blocks + '''
    }
}
'''


class TestTheJusticeBlocks(unittest.TestCase):
    """linter (ChannelDetailsPage.qml cut as text, a stand-in channeldetails) — check E5: the open-often card beside the
    offline line, the deadline and the progress (the justice line, info) at 300 and 360 dp: every visible block inside
    the width, none over another, each as tall as its text needs; the bottom margin on the LAST visible block of the
    progress / open-often pair and on no other of the pair"""

    LONG = ('Open the wallet at least every 6 days until the channel is closed: this way it notices if Kestrel '
            'publishes an old state.')
    JUSTICE = ('Kestrel published an old state of the channel. The wallet takes the funds of that state, as the '
               'protocol allows.')

    def run_cases(self, width, cases):
        scene = _justice_scene(width)
        with tempfile.TemporaryDirectory(prefix='justice-page-') as d:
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
        return got

    def test_c_l2_the_open_often_card_beside_the_others(self):
        names = ['channelDetailsOffline', 'channelDetailsDeadline', 'channelDetailsFromState', 'channelDetailsOpenOften']
        cases = [
            dict(backupRequestState='offline', fromStateOpenOften=self.LONG),
            dict(fromStateDeadline='We will close the channel ourselves in about 23 h if Kestrel does not answer.',
                 fromStateProgress='sent', fromStateProgressText='The closing transaction from the saved copy is sent: '
                 'waiting for a block.', fromStateOpenOften=self.LONG),
            dict(fromStateDeadline='', fromStateProgress='justice', fromStateProgressText=self.JUSTICE,
                 fromStateOpenOften=''),
            dict(backupRequestState='', fromStateProgress='', fromStateProgressText='', fromStateOpenOften=self.LONG),
        ]
        want_visible = [[True, False, False, True], [False, True, True, True], [False, False, True, False],
                        [False, False, False, True]]
        got_rows = []
        for width in (300, 360):
            for case, got in zip(cases, self.run_cases(width, cases)):
                vis = [got[n]['visible'] for n in names]
                shown = sorted((got[n] for n in names if got[n]['visible']), key=lambda b: b['y'])
                inside = all(b['x'] >= 0 and b['x'] + b['w'] <= got['width'] + 0.5 for b in shown)
                apart = all(shown[i + 1]['y'] >= shown[i]['y'] + shown[i]['h'] - 0.5 for i in range(len(shown) - 1))
                tall = all(b['h'] >= b['ih'] - 0.5 for b in shown)
                pair = [n for n in names[2:] if got[n]['visible']]
                margins = [got[n]['bottom'] for n in pair]
                want_margins = [0] * (len(pair) - 1) + [got['space8']] if pair else []
                got_rows.append((vis, inside, apart, tall, margins == want_margins, got['openTone']))
        want_rows = [(v, True, True, True, True, 'info') for v in want_visible] * 2
        self.assertEqual(want_rows, got_rows)
        self.assertEqual('info', self.run_cases(360, [cases[2]])[0]['tone'])


class TestThePageBlocks(unittest.TestCase):
    """linter (ChannelDetailsPage.qml cut as text, a stand-in channeldetails): V14 — the offline line and its «Retry»
    hide while the progress of our own closing shows; the Broadcast note follows its text; V20 (C-L1b) — the page's
    «Close channel» and its bar read closeShown"""

    def test_c_l1_offline_hides_under_the_progress(self):
        scene, src = _page_scene()
        cases = [dict(backupRequestState='offline'),
                 dict(backupRequestState='offline', fromStateProgress='dropped', fromStateProgressText='x',
                      fromStateBroadcastNote='y'),
                 dict(backupRequestState='', fromStateProgress='sent', fromStateProgressText='x',
                      fromStateBroadcastNote=''),
                 # fix2 item 2 (B N-1): a loss is a warning, not a neutral card
                 dict(backupRequestState='', fromStateProgress='taken', fromStateProgressText='x'),
                 dict(backupRequestState='', fromStateProgress='withdrawn', fromStateProgressText='x'),
                 # BR-324 (track justice-tails, plan v2 D3 + check F9): the node took the old state's funds — a warning;
                 # the offline line and its «Retry» hide beside it
                 dict(backupRequestState='offline', fromStateProgress='justice_missed', fromStateProgressText='x')]
        with tempfile.TemporaryDirectory(prefix='close-page-') as d:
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
        self.assertEqual([{'offline': True, 'progress': False, 'note': False, 'tone': 'info'},
                          {'offline': False, 'progress': True, 'note': True, 'tone': 'info'},
                          {'offline': False, 'progress': True, 'note': False, 'tone': 'info'},
                          {'offline': False, 'progress': True, 'note': False, 'tone': 'warn'},
                          {'offline': False, 'progress': True, 'note': False, 'tone': 'warn'},
                          {'offline': False, 'progress': True, 'note': False, 'tone': 'warn'}], got)

    def test_c_l1b_close_shown_on_the_page(self):
        _scene, src = _page_scene()
        self.assertEqual((1, 1, 0), (src.count('visible: !channeldetails.isBackup || channeldetails.closeShown'),
                                     src.count('visible: channeldetails.closeShown'),
                                     src.count('channeldetails.canClose')))
