"""Platurum, track rtl-mirror (BR-138): in Arabic and Persian the app is the mirror image of the English one — what
stands at the left in English stands at the right — and a figure keeps its digits before its unit ("381 188 sat").

The scene runs the REAL controls (M3TopAppBar, M3NavigationBar, M3Dialog, M3Text, M3Icon, M3InfoLabel, M3AmountText,
M3Amount, M3AmountField, HomeTab's HomeFitAmount, SwapDialog over a stand-in helper, M3TextField with a completion,
M3SeedKeyboard, M3PasswordField) with the REAL QEConfig of a SimpleConfig whose language is the one of the run
(Arabic: QEConfig mirrors the app; English: it does not), in an ApplicationWindow that carries the window's two
LayoutMirroring lines CUT OUT of main.qml as text (linter part: explain_money_scene.mirror_from_main_qml) — offscreen
Qt in a subprocess with the app's Material style and Roboto, a 360 dp wide window.

Where the expected values come from (outside the code under test): the English run of the same scene records where
each element stands today (the English code path is unchanged by the track: the existing cells of these controls
guard it), and the Arabic one must stand at its mirror image — x' = W - x - w, within 1 px; the order of a figure and
its unit is a literal rule of the brief (the digits left of the unit); the list of the icons drawn mirrored is the
literal list of plan v2 D2b (the coordinator's answer (c)), every other name of the catalogue never; the first line of
the ⓘ label is measured by a Text of this scene (its own font and width, not the control's twin).

Behaviour:
- TestBars: the top bar's back button at the mirror place, its arrow drawn mirrored; the bottom bar's labels in the
  mirrored order; a dialog's buttons at their mirror places; a full-width M3Text with a Latin word ends at the right.
- TestIcons: over every name of the catalogue, the drawing is flipped (its left edge drawn at the right) exactly for the
  10 names of the list in Arabic, for none in English.
- TestInfoLabel: in Arabic the ⓘ stands 4 dp left of the first line's left end, the label at the right edge.
- TestPairs: a figure and its unit side by side read "digits, then unit" — M3AmountText beside and with the unit
  below, M3Amount (its amount at the start, the fiat value after it), M3AmountField's two rows (with a trailing button,
  at 100 % and at a large text size where the unit goes below), HomeFitAmount — and the pair ends at the start edge.
- TestSwap: SwapDialog's slider in Arabic: the zero mark at its mirror place, the chosen part spans from the zero mark to
  the handle on both sides of zero; the receiving label stands at the right with its arrow at its right end, the
  sending one at the left with its arrow at its left end; English as today.
- TestExempt: the node-search field (a completion field) and the seed keyboard are not mirrored: the field's arrow
  button at the right and drawn as in English; 'q' left of 'p', the backspace not flipped.
- TestPasswordField (fix round 1): M3PasswordField keeps the style's padding on the side without its reveal button and
  the button's room on its side: the base's English values (review B), swapped in Arabic; the button mirrored.
- TestHomeCard (fix round 1): the Home balance card with the fiat value beside the sats, through the scene of
  test_qml_home_fiat_tiles: every line the mirror image of the English one, the sats at the start edge, apart from the
  fiat value (its own docblock).
- TestSettingsIndent (fix round 1): the battery note of the real SettingsTab indented from the start, as wide as in
  English (its own docblock).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .explain_money_scene import mirror_from_main_qml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
W = 360
TOL = 1.0
# plan v2 D2b (the coordinator's answer (c))
MIRRORED = {'arrow_back', 'arrow_forward', 'chevron_right', 'send', 'open_in_new', 'help', 'list', 'north_east',
            'south_west', 'backspace'}

_SCRIPT = r'''
import json, os, sys, time, tempfile
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QRegularExpression, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont, QFontDatabase
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

m3dir, scene, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
for f in ('PTMono-Regular.ttf', 'PTMono-Bold.ttf'):
    QFontDatabase.addApplicationFont(os.path.join(os.path.dirname(os.path.dirname(m3dir)), 'fonts', f))

import electrum.util
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qeswaphelper import QESwapHelper


class Dummy(QObject):
    pass


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False


class Fx(QObject):
    quotesUpdated = pyqtSignal()
    historyUpdated = pyqtSignal()
    enabledUpdated = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def enabled(self): return True
    @pyqtProperty(bool, constant=True)
    def rateKnown(self): return True
    @pyqtSlot(int, result=bool)
    def historicRateKnown(self, t): return True
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return '92.00'
    @pyqtSlot('QVariant', int, result=str)
    def fiatValueHistoric(self, v, t): return '92.00'
    @pyqtSlot(int, result=bool)
    def isRecent(self, t): return True
    @pyqtProperty('QRegularExpression', constant=True)
    def fiatAmountRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtSlot(str, result=QEAmount)
    def satoshiValue(self, t): return QEAmount(amount_sat=0)


class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._fx = Fx()
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx


qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QESwapHelper, 'org.electrum', 1, 0, 'SwapHelper')
sc = SimpleConfig({'electrum_path': tempfile.mkdtemp(prefix='rtl-scenes-')})
sc.LOCALIZATION_LANGUAGE = args['language']
sc.BTC_AMOUNTS_DECIMAL_POINT = 0
sc.set_key('qml_m3_text_scale', args['setting'], save=True)
config = QEConfig(sc)
amount = QEAmount(amount_sat=381188)
engine = QQmlEngine()
ctx = engine.rootContext()
objs = [config, AppController(), Daemon(), amount]
ctx.setContextProperty('Config', objs[0])
ctx.setContextProperty('AppController', objs[1])
ctx.setContextProperty('Daemon', objs[2])
ctx.setContextProperty('theAmount', objs[3])
ctx.setContextProperty('FixedFont', 'PT Mono')
ctx.setContextProperty('UI_UNIT_NAME', {'FEERATE_SAT_PER_VB': electrum.util.UI_UNIT_NAME_FEERATE_SAT_PER_VB,
                                        'FIXED_SAT': electrum.util.UI_UNIT_NAME_FIXED_SAT})
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       'import org.electrum 1.0\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)

def settle(s=0.6):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

settle()
w.openDialog()
settle(1.0)
out = {'rtl': config.layoutRightToLeft}
out.update(json.loads(w.measure()))
w.openSwap()
settle(1.0)
for pos in args['swapPositions']:
    w.setSwap(pos)
    settle(0.5)
    out.setdefault('swap', []).append(json.loads(w.measureSwap()))
print('JSON ' + json.dumps(out, ensure_ascii=False), flush=True)
os._exit(0)
'''

_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 2400
    visible: true
%MIRROR%
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property QtObject m3: M3Theme {}

    M3TopAppBar { id: topBar; y: 0; width: 360; title: 'Title'; showBack: true; showOverflow: false }
    M3NavigationBar { id: navBar; y: 80; width: 360
        model: [{ iconName: '', text: 'One' }, { iconName: '', text: 'Two' }, { iconName: '', text: 'Three' }] }
    M3Text { id: latin; y: 180; width: 360; text: 'Lightning' }
    M3InfoLabel { id: info; y: 220; width: 200; wrapMode: Text.Wrap; text: 'Can send over Lightning right now' }
    Text { id: infoTwin; visible: false; property real first: -1
           onLineLaidOut: (line) => { if (line.number === 0) first = line.implicitWidth } }
    M3AmountText { id: amountBeside; y: 300; width: 360; amountText: '381 188'; unitText: 'sat' }
    M3AmountText { id: amountBelow; y: 340; width: 360; amountText: '381 188'; unitText: 'sat'; stacked: true }
    M3Amount { id: amountFiat; y: 420; width: 360; amount: theAmount; fiatBelow: false }
    M3AmountField { id: field; y: 480; width: 360
        trailing: [ M3Button { id: maxButton; variant: 'text'; text: 'Max' } ] }
    M3AmountField { id: narrowField; y: 600; width: 160; fiatVisible: false
        trailing: [ M3Button { id: narrowMax; variant: 'text'; text: 'Max' } ] }
    Item { id: homeBox; y: 700; width: 360; height: 80
        HomeTab.HomeFitAmount { id: homeFit; width: 360; amountText: '381 188'; amountRole: 'displaySmall'
            unitRole: 'titleMedium'; minimumPixelSize: 20; color: 'black'; unitColor: 'black' } }
    M3TextField { id: search; y: 800; width: 360; label: 'Node'; text: 'ACI'; completion: 'NQ'
        completionAcceptable: true }
    M3SeedKeyboard { id: seedKeyboard; y: 900; width: 360; target: null; keyHeight: 40 }
    M3PasswordField { id: pwd; y: 1400; width: 360; label: 'Password' }
    M3PasswordField { id: pwdPlain; y: 1500; width: 360; label: 'Password'; showReveal: false }
    Repeater {
        id: icons
        model: Object.keys(m3.icons.sets[m3.icons.defaultSet])
        M3Icon { y: 1300; x: 10; iconName: modelData; size: 24 }
    }
    M3Dialog { id: dialog; title: 'Title'; text: 'Text'
        buttons: [ M3Button { id: cancelButton; variant: 'text'; text: 'Cancel' },
                   M3Button { id: nextButton; variant: 'text'; text: 'Next' } ] }
    QtObject {
        id: helper
        property int state: SwapHelper.ServiceReady
        property real rangeMin: -1000
        property real rangeMax: 1000
        property real leftVoid: 0.1
        property real rightVoid: 0.2
        property real sliderPos: 0
        property bool isReverse: false
        property bool valid: true
        property bool canCancel: false
        property string userinfo: 'Swap'
        property int tosend: 1000
        property int toreceive: 900
        property int serverMiningfee: 50
        property string serverfeeperc: '0.5%'
        property int miningfee: 50
        property var availableSwapServers: ({ count: 0 })
        function isNostr() { return false }
        function executeSwap() {}
        function cancelNormalSwap() {}
        function setReadyState() {}
    }
    SwapDialog { id: swap; swaphelper: helper }
    TextEdit { id: arrowTwin; visible: false; readOnly: true; LayoutMirroring.enabled: false }

    function rect(it) {
        var p = it.mapToItem(null, 0, 0)
        var q = it.mapToItem(null, it.width, it.height)
        return [Math.min(p.x, q.x), Math.min(p.y, q.y), Math.abs(q.x - p.x), Math.abs(q.y - p.y)]
    }
    // the drawn left and right edges of a text's widest line (its padding and effective alignment), in the window
    function ink(t) {
        var p = t.mapToItem(null, 0, 0)
        var q = t.mapToItem(null, t.width, 0)
        var left = Math.min(p.x, q.x)
        var inner = t.width - t.leftPadding - t.rightPadding
        var cw = Math.min(t.contentWidth, inner)
        var a = t.effectiveHorizontalAlignment
        var x = left + t.leftPadding + (a === Text.AlignRight ? inner - cw : a === Text.AlignHCenter ? (inner - cw) / 2 : 0)
        return [x, x + cw]
    }
    function find(item, test, acc) {
        if (!item) return acc
        if (test(item)) acc.push(item)
        for (var i = 0; i < item.children.length; i++) find(item.children[i], test, acc)
        if (item.contentItem && item.contentItem !== item && item.children.indexOf(item.contentItem) < 0)
            find(item.contentItem, test, acc)
        return acc
    }
    function byText(root, text) {
        return find(root, function(it) { return it.text === text && it.contentWidth !== undefined && it.font !== undefined }, [])[0]
    }
    function iconOf(root, name) {
        return find(root, function(it) { return it.iconName === name && it.drawnMirrored !== undefined }, [])[0]
    }
    // an icon's drawn direction: its own left edge mapped into the window lies right of its right edge when flipped
    function flipped(icon) {
        return icon.mapToItem(null, 0, 0).x > icon.mapToItem(null, icon.width, 0).x
    }
    function openDialog() { dialog.open() }
    function openSwap() { dialog.close(); swap.open() }
    function measure() {
        var back = find(topBar, function(it) { return it.iconName === 'arrow_back' && it.tooltip !== undefined }, [])[0]
        var navLabels = find(navBar, function(it) { return it.objectName === 'navigationLabel' }, [])
        var iconsOut = {}
        for (var i = 0; i < icons.count; i++) {
            var ic = icons.itemAt(i)
            iconsOut[ic.iconName] = flipped(ic)
        }
        infoTwin.font = info.label.font
        infoTwin.width = info.label.width
        infoTwin.wrapMode = info.label.wrapMode
        infoTwin.lineHeightMode = info.label.lineHeightMode
        infoTwin.lineHeight = info.label.lineHeight
        infoTwin.text = info.text
        var infoIcon = find(info, function(it) { return it.iconName === 'info' && it.drawnMirrored !== undefined }, [])[0]
        var fieldUnit = find(field, function(it) { return it.text === Config.baseUnit && it.role !== undefined }, [])[0]
        var fiatUnit = find(field, function(it) { return it.text === 'EUR' && it.role !== undefined }, [])[0]
        var narrowUnit = find(narrowField, function(it) { return it.text === Config.baseUnit && it.role !== undefined }, [])[0]
        var amtLabels = find(amountFiat, function(it) { return it.text !== undefined && it.role !== undefined && it.visible && it.text !== '' }, [])
        var keyQ = find(seedKeyboard, function(it) { return it.key === 'q' }, [])[0]
        var keyP = find(seedKeyboard, function(it) { return it.key === 'p' }, [])[0]
        var backspace = iconOf(seedKeyboard, 'backspace')
        var searchButton = find(search, function(it) { return it.objectName === 'completionButton' }, [])[0]
        var reveal = find(pwd, function(it) { return it.iconName !== undefined && it.tooltip !== undefined }, [])[0]
        return JSON.stringify({
            back: rect(back), backFlipped: flipped(iconOf(back, 'arrow_back')),
            title: ink(byText(topBar, 'Title')),
            nav: navLabels.map(function(l) { return [l.text, rect(l)] }),
            cancel: rect(cancelButton), next: rect(nextButton), dialogBox: rect(dialog.background),
            latin: ink(latin), icons: iconsOut,
            info: { label: rect(info.label), labelInk: ink(info.label), icon: rect(infoIcon), first: infoTwin.first,
                    lines: info.label.lineCount },
            beside: { digits: ink(byText(amountBeside, '381 188') || find(amountBeside, function(it) { return it.textFormat !== undefined && typeof it.text === 'string' && it.text.indexOf('381') >= 0 }, [])[0]),
                      unit: ink(byText(amountBeside, 'sat')) },
            below: { digits: ink(find(amountBelow, function(it) { return it.role !== undefined && typeof it.text === 'string' && it.text.indexOf('381') >= 0 }, [])[0]),
                     unit: ink(byText(amountBelow, 'sat')), unitRect: rect(byText(amountBelow, 'sat')) },
            fiatPair: amtLabels.map(function(t) { return [t.text, ink(t)] }),
            field: { field: rect(field.btcfield), unit: rect(fieldUnit), max: rect(maxButton),
                     fiat: rect(field.fiatfield), ccy: ink(fiatUnit), fieldAlign: field.btcfield.effectiveHorizontalAlignment,
                     textScale: m3.textScale },
            narrow: { field: rect(narrowField.btcfield), unit: rect(narrowUnit), max: rect(narrowMax) },
            home: { digits: rect(find(homeFit, function(it) { return it.role !== undefined && typeof it.text === 'string' && it.text.indexOf('381') >= 0 && it.visible }, [])[0]),
                    unit: rect(find(homeFit, function(it) { return it.role !== undefined && it.text === Config.baseUnit && it.visible }, [])[0]) },
            search: { mirrored: search.field.LayoutMirroring.enabled, align: search.field.effectiveHorizontalAlignment,
                      button: rect(searchButton), buttonFlipped: flipped(iconOf(search, 'arrow_forward') || searchButton),
                      field: rect(search.field) },
            seed: { q: rect(keyQ), p: rect(keyP), backspaceFlipped: flipped(backspace) },
            password: { reveal: [pwd.field.leftPadding, pwd.field.rightPadding],
                        plain: [pwdPlain.field.leftPadding, pwdPlain.field.rightPadding], button: rect(reveal),
                        field: rect(pwd.field) }
        })
    }
    function slider() {
        return find(swap.contentItem, function(it) { return it.visualPosition !== undefined && it.vcenter !== undefined }, [])[0]
    }
    function setSwap(pos) {
        var s = slider()
        helper.sliderPos = pos
        s.value = pos
    }
    // the arrow's place in its label: the x of the arrow character drawn by a twin of the label (same text, font, width
    // and effective alignment, not mirrored itself), relative to the label's drawn middle
    function arrowSide(t, arrow) {
        arrowTwin.font = t.font
        arrowTwin.width = t.width
        arrowTwin.wrapMode = TextEdit.Wrap
        arrowTwin.horizontalAlignment = t.effectiveHorizontalAlignment
        arrowTwin.text = t.text
        var i = t.text.indexOf(arrow)
        var a = arrowTwin.positionToRectangle(i).x, b = arrowTwin.positionToRectangle(i + 1).x
        var x = (a + b) / 2
        var r = rect(t)
        return { arrowX: r[0] + x, label: r, middle: r[0] + r[2] / 2 }
    }
    function measureSwap() {
        var s = slider()
        var bg = s.background
        var fill = bg.children[0], zero = bg.children[1]
        var labels = find(swap.contentItem, function(it) {
            return typeof it.text === 'string' && it.role !== undefined && (it.text.indexOf('Add receiving capacity') >= 0
                || it.text.indexOf('Add sending capacity') >= 0) }, [])
        var recv = labels.filter(function(l) { return l.text.indexOf('receiving') >= 0 })[0]
        var send = labels.filter(function(l) { return l.text.indexOf('sending') >= 0 })[0]
        var rArrow = recv.text.indexOf('←') >= 0 ? '←' : '→'
        var sArrow = send.text.indexOf('←') >= 0 ? '←' : '→'
        return JSON.stringify({ pos: s.value, slider: rect(s), handle: rect(s.handle), fill: rect(fill), zero: rect(zero),
                                recv: arrowSide(recv, rArrow), send: arrowSide(send, sArrow),
                                recvArrow: rArrow, sendArrow: sArrow })
    }
}
'''


def _run(language, setting=100, positions=(500, -500)):
    text = _SCENE.replace('%MIRROR%', mirror_from_main_qml())
    with tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8') as f:
        f.write(text)
    try:
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, f.name,
                               json.dumps({'language': language, 'setting': setting, 'swapPositions': list(positions)})],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
    finally:
        os.unlink(f.name)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'no result (exit {proc.returncode}):\n{proc.stdout[-3000:]}\n{proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'] + '\n' + proc.stderr[-3000:])
    return out


_CACHE = {}


def scene(language, setting=100):
    key = (language, setting)
    if key not in _CACHE:
        _CACHE[key] = _run(language, setting)
    return _CACHE[key]


def mirror(r):
    """the mirror image of a rect [x, y, w, h] across the window's width"""
    return [W - r[0] - r[2], r[1], r[2], r[3]]


class _Mirror(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.en, cls.ar = scene('en_UK'), scene('ar_SA')

    def assertMirrored(self, en, ar, what):
        m = mirror(en)
        self.assertTrue(abs(m[0] - ar[0]) <= TOL and abs(m[2] - ar[2]) <= TOL,
                        f'{what}: English {en}, its mirror {m}, Arabic {ar}')

    def assertBefore(self, left, right, what):
        """the drawn spans [x0, x1]: `left` ends before `right` starts"""
        self.assertLessEqual(left[1], right[0] + TOL, f'{what}: {left} is not left of {right}')


class TestBars(_Mirror):

    def test_the_runs_are_what_they_say(self):
        self.assertEqual([False, True], [self.en['rtl'], self.ar['rtl']])

    def test_back_button(self):
        self.assertMirrored(self.en['back'], self.ar['back'], 'back button')
        self.assertLessEqual(self.en['back'][0], 8)
        self.assertEqual([False, True], [self.en['backFlipped'], self.ar['backFlipped']])

    def test_title_starts_at_the_start(self):
        self.assertLess(self.en['title'][0], W / 2)
        self.assertGreater(self.ar['title'][1], W / 2)
        self.assertLess(self.ar['title'][1], self.ar['back'][0] + TOL)

    def test_navigation_bar(self):
        en, ar = dict(self.en['nav']), dict(self.ar['nav'])
        self.assertEqual(['One', 'Two', 'Three'], [t for t, _r in sorted(self.en['nav'], key=lambda x: x[1][0])])
        self.assertEqual(['Three', 'Two', 'One'], [t for t, _r in sorted(self.ar['nav'], key=lambda x: x[1][0])])
        for t in en:
            self.assertMirrored(en[t], ar[t], 'label ' + t)

    def test_dialog_buttons(self):
        self.assertMirrored(self.en['dialogBox'], self.ar['dialogBox'], 'dialog')
        self.assertMirrored(self.en['cancel'], self.ar['cancel'], 'Cancel')
        self.assertMirrored(self.en['next'], self.ar['next'], 'Next')
        self.assertGreater(self.en['cancel'][0], self.en['next'][0])
        self.assertLess(self.ar['cancel'][0], self.ar['next'][0])

    def test_latin_text_starts_at_the_start(self):
        self.assertAlmostEqual(0, self.en['latin'][0], delta=TOL)
        self.assertAlmostEqual(W, self.ar['latin'][1], delta=TOL)


class TestIcons(_Mirror):

    def test_flipped_exactly_the_list(self):
        names = set(self.en['icons'])
        self.assertTrue(MIRRORED <= names, MIRRORED - names)
        self.assertEqual(set(), {n for n, f in self.en['icons'].items() if f})
        self.assertEqual(MIRRORED, {n for n, f in self.ar['icons'].items() if f})
        print(f'\nicons: {len(names)} names in the catalogue, {len(MIRRORED)} drawn mirrored in Arabic')


class TestInfoLabel(_Mirror):

    def test_the_glyph_after_the_first_line(self):
        ar, en = self.ar['info'], self.en['info']
        self.assertEqual(2, ar['lines'])
        first = ar['first']
        label = ar['label']
        # the first line ends at the label's right edge (it starts at the right), its left end is right - first
        line_left = label[0] + label[2] - first
        self.assertAlmostEqual(line_left - 4, ar['icon'][0] + ar['icon'][2], delta=TOL)
        self.assertAlmostEqual(200, label[0] + label[2], delta=TOL)
        # English as before: right after the first line
        self.assertAlmostEqual(en['label'][0] + en['first'] + 4, en['icon'][0], delta=TOL)


class TestPairs(_Mirror):

    def test_amount_text_beside(self):
        for run in (self.en, self.ar):
            self.assertBefore(run['beside']['digits'], run['beside']['unit'], 'beside')
        self.assertAlmostEqual(0, self.en['beside']['digits'][0], delta=TOL)
        self.assertAlmostEqual(W, self.ar['beside']['unit'][1], delta=TOL)

    def test_amount_text_unit_below(self):
        self.assertGreater(self.ar['below']['unitRect'][1], 340 + 1)
        self.assertAlmostEqual(W, self.ar['below']['digits'][1], delta=TOL)
        self.assertAlmostEqual(W, self.ar['below']['unit'][1], delta=TOL)
        self.assertAlmostEqual(0, self.en['below']['unit'][0], delta=TOL)

    def test_amount_with_its_fiat_value(self):
        for run, primary_first in ((self.en, True), (self.ar, False)):
            texts = dict((t, x) for t, x in run['fiatPair'])
            digits = next(x for t, x in run['fiatPair'] if '381' in t)
            unit = texts['sat']
            fiat = next(x for t, x in run['fiatPair'] if 'EUR' in t)
            self.assertBefore(digits, unit, 'amount')
            if primary_first:
                self.assertBefore(unit, fiat, 'English: the fiat value after the amount')
            else:
                self.assertBefore(fiat, digits, 'Arabic: the fiat value after the amount, at its left')

    def test_amount_field_rows(self):
        for run in (self.en, self.ar):
            f = run['field']
            self.assertLessEqual(f['field'][0] + f['field'][2], f['unit'][0] + TOL, f'unit after the field: {f}')
        en, ar = self.en['field'], self.ar['field']
        self.assertGreater(ar['max'][0] + ar['max'][2], 0)
        self.assertLess(ar['max'][0], ar['field'][0], 'Max at the left in Arabic')
        self.assertAlmostEqual(W, ar['unit'][0] + ar['unit'][2], delta=TOL + 0.5)
        self.assertEqual(2, ar['fieldAlign'])  # Qt.AlignRight: the digits at the field's right, next to the unit
        self.assertLessEqual(ar['fiat'][0] + ar['fiat'][2], ar['ccy'][0] + TOL, f'EUR after the fiat field: {ar}')
        # the two fields line up: in English at their start (left), mirrored at their end next to the units (right)
        self.assertAlmostEqual(en['field'][0], en['fiat'][0], delta=TOL, msg=f'{en}')
        self.assertAlmostEqual(ar['field'][0] + ar['field'][2], ar['fiat'][0] + ar['fiat'][2], delta=TOL, msg=f'{ar}')

    def test_amount_field_at_a_large_text_size(self):
        en, ar = scene('en_UK', 150), scene('ar_SA', 150)
        self.assertEqual([1.5, 1.5], [en['field']['textScale'], ar['field']['textScale']])
        # the wide field (360): the unit still beside the field, after its digits; mirrored at the start (the right)
        for f in (en['field'], ar['field']):
            self.assertLessEqual(f['field'][0] + f['field'][2], f['unit'][0] + TOL, f'unit after the field: {f}')
        self.assertAlmostEqual(W, ar['field']['unit'][0] + ar['field']['unit'][2], delta=TOL + 0.5)
        # the narrow field (160 wide, at x 0 in both runs): the unit goes below the field (its top under the
        # field's bottom), at the control's start — its left edge 0 in English, its right edge 160 in Arabic
        for f in (en['narrow'], ar['narrow']):
            self.assertGreaterEqual(f['unit'][1], f['field'][1] + f['field'][3] - TOL, f'the unit below: {f}')
        self.assertAlmostEqual(0, en['narrow']['unit'][0], delta=TOL + 0.5)
        self.assertAlmostEqual(160, ar['narrow']['unit'][0] + ar['narrow']['unit'][2], delta=TOL + 0.5)
        m = [160 - en['narrow']['max'][0] - en['narrow']['max'][2]] + en['narrow']['max'][1:]
        self.assertAlmostEqual(m[0], ar['narrow']['max'][0], delta=TOL, msg=f"Max: {en['narrow']} {ar['narrow']}")

    def test_home_balance(self):
        for run in (self.en, self.ar):
            h = run['home']
            self.assertLessEqual(h['digits'][0] + h['digits'][2], h['unit'][0] + TOL, f'digits, then unit: {h}')
        self.assertAlmostEqual(W, self.ar['home']['unit'][0] + self.ar['home']['unit'][2], delta=TOL)
        self.assertAlmostEqual(0, self.en['home']['digits'][0], delta=TOL)


class TestSwap(_Mirror):

    def test_slider_drawn_once_mirrored(self):
        for run, label in ((self.en, 'en'), (self.ar, 'ar')):
            for s in run['swap']:
                zero = s['zero'][0]
                handle = s['handle'][0] + s['handle'][2] / 2
                lo, hi = s['fill'][0], s['fill'][0] + s['fill'][2]
                half = s['handle'][2] / 2
                self.assertAlmostEqual(min(zero, handle), lo, delta=half + TOL, msg=f'{label} {s}')
                self.assertAlmostEqual(max(zero, handle), hi, delta=half + TOL, msg=f'{label} {s}')
        for en, ar in zip(self.en['swap'], self.ar['swap']):
            self.assertMirrored(en['zero'], ar['zero'], 'zero mark')
            self.assertMirrored(en['slider'], ar['slider'], 'slider with its voids')
            self.assertMirrored(en['handle'], ar['handle'], 'handle')

    def test_arrows_point_to_their_edges(self):
        en, ar = self.en['swap'][0], self.ar['swap'][0]
        self.assertEqual(['←', '→'], [en['recvArrow'], en['sendArrow']])
        self.assertEqual(['→', '←'], [ar['recvArrow'], ar['sendArrow']])
        # English: receiving at the left, its arrow at its left end; sending at the right, its arrow at its right end
        self.assertLess(en['recv']['label'][0], en['send']['label'][0])
        self.assertLess(en['recv']['arrowX'], en['recv']['middle'])
        self.assertGreater(en['send']['arrowX'], en['send']['middle'])
        # Arabic: receiving at the right, its arrow at its right end; sending at the left, its arrow at its left end
        self.assertGreater(ar['recv']['label'][0], ar['send']['label'][0])
        self.assertGreater(ar['recv']['arrowX'], ar['recv']['middle'])
        self.assertLess(ar['send']['arrowX'], ar['send']['middle'])


class TestExempt(_Mirror):

    def test_completion_field(self):
        for run in (self.en, self.ar):
            s = run['search']
            self.assertFalse(s['mirrored'])
            self.assertEqual(1, s['align'])  # Qt.AlignLeft: the typed Latin name and its hint from the left
        self.assertEqual(self.en['search']['field'], self.ar['search']['field'])

    def test_seed_keyboard(self):
        for run in (self.en, self.ar):
            self.assertLess(run['seed']['q'][0], run['seed']['p'][0])
            self.assertFalse(run['seed']['backspaceFlipped'])
        self.assertEqual(self.en['seed']['q'], self.ar['seed']['q'])


class TestPasswordField(_Mirror):
    """review B, P1 (fix round 1): the real M3PasswordField keeps the style's padding on the side without the reveal
    button and the button's room on its side — in English exactly as on the base, mirrored in Arabic"""

    def test_paddings(self):
        # [left, right]: the base's English values (review B measured them on the base with its two lines restored):
        # with the reveal button 16 and 52 (its 48 dp and 4 dp), without it 16 and 16; mirrored: the sides swapped
        en, ar = self.en['password'], self.ar['password']
        self.assertEqual({'reveal': [16, 52], 'plain': [16, 16]}, {'reveal': en['reveal'], 'plain': en['plain']})
        self.assertEqual({'reveal': [52, 16], 'plain': [16, 16]}, {'reveal': ar['reveal'], 'plain': ar['plain']})
        self.assertMirrored(en['button'], ar['button'], 'reveal button')
        self.assertMirrored(en['field'], ar['field'], 'password field')


def _span(drawn):
    """a drawn text of test_qml_home_fiat_tiles' measure: its box [left, right] in the window"""
    return [drawn['x'], drawn['x'] + drawn['boxW']]


def _home_lines(m):
    lines = {'on': m['tiles']['on'], 'ln': m['tiles']['ln']}
    lines.update(m['tiles']['ln']['rows'])
    return lines


class TestHomeCard(unittest.TestCase):
    """review B, P2 (fix round 1): the Home balance card with the fiat value beside the sats, through the scene of
    test_qml_home_fiat_tiles (the REAL HomeTab over the real QEConfig and QEFX, a made-up rate in EUR, a phone's device
    scale), 360 dp wide, x1.0, 2 BTC and 21 000 sat in each part; Arabic: QEConfig started in ar_SA and the window
    given the two LayoutMirroring lines cut out of main.qml (linter part); English: as the cells of that file run it.
    Every line of the card (the two balances, the rows «↗ / ↙») is the mirror image of its English line: the sats with
    their unit, read «digits, then unit», end at the start edge (the right), the fiat value stands at the end (the
    left), and the two do not meet"""

    @classmethod
    def setUpClass(cls):
        from .test_qml_home_fiat_tiles import _run as fiat_run, SUMS
        frames = [dict(name='rtl-' + s, sum=s, ccy='EUR', width=W, scale='x1.0', theme='light', fx='on', sums=SUMS[s],
                       setting=100, system=1.0) for s in ('2btc', '21k')]
        cls.en = fiat_run(frames)
        cls.ar = fiat_run(frames, language='ar_SA', mirrored=True)

    def test_each_line_is_the_mirror_image(self):
        self.assertEqual(['rtl-2btc', 'rtl-21k'], [m['name'] for m in self.ar])
        for en, ar in zip(self.en, self.ar):
            el, al = _home_lines(en), _home_lines(ar)
            self.assertEqual(['ln', 'on', 'receive', 'send'], sorted(al))
            self.assertEqual(sorted(el), sorted(al))
            for name in sorted(al):
                e, a = el[name], al[name]
                with self.subTest(frame=ar['name'], line=name):
                    self.assertEqual(['beside', 'beside'], [e['fiatWhere'], a['fiatWhere']])
                    e_pair = [min(_span(e['sats'])[0], _span(e['satUnit'])[0]),
                              max(_span(e['sats'])[1], _span(e['satUnit'])[1])]
                    a_pair = [min(_span(a['sats'])[0], _span(a['satUnit'])[0]),
                              max(_span(a['sats'])[1], _span(a['satUnit'])[1])]
                    e_fiat = [e['fiatBox']['x'], e['fiatBox']['x'] + e['fiatBox']['width']]
                    a_fiat = [a['fiatBox']['x'], a['fiatBox']['x'] + a['fiatBox']['width']]
                    # digits, then unit
                    self.assertLessEqual(_span(a['sats'])[1], _span(a['satUnit'])[0] + TOL, f'{a}')
                    # the sats and their unit at the mirror place of the English pair (at the start edge)
                    self.assertAlmostEqual(W - e_pair[1], a_pair[0], delta=TOL, msg=f'sats {e_pair} / {a_pair}')
                    self.assertAlmostEqual(W - e_pair[0], a_pair[1], delta=TOL, msg=f'sats {e_pair} / {a_pair}')
                    # the fiat value at the mirror place of the English one, left of the sats, apart
                    self.assertAlmostEqual(W - e_fiat[1], a_fiat[0], delta=TOL, msg=f'fiat {e_fiat} / {a_fiat}')
                    self.assertAlmostEqual(W - e_fiat[0], a_fiat[1], delta=TOL, msg=f'fiat {e_fiat} / {a_fiat}')
                    self.assertLessEqual(a_fiat[1], a_pair[0], f'the fiat value {a_fiat} meets the sats {a_pair}')
                    if name in ('send', 'receive'):
                        # the row's icon at its mirror place: «↗ / ↙» are drawn mirrored in Arabic (M3Icon's list,
                        # TestIcons), so the corner (0, 0) the harness maps is the icon's right edge there
                        self.assertAlmostEqual(W - e['icon']['x'], a['icon']['x'], delta=TOL,
                                               msg=f"{e['icon']} {a['icon']}")


_SETTINGS_FUNCTIONS = r'''
    // the battery note of the tab (its column: the parent of the M3InfoText «Usually not needed…») and the row that
    // holds it, in the window
    function noteColumn() {
        var info = null
        var walk = function(item) {
            if (!item || info)
                return
            if (item.compact !== undefined && typeof item.text === 'string'
                    && item.text.indexOf('Usually not needed') === 0)
                info = item
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++)
                walk(kids[i])
            if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
                walk(item.contentItem)
        }
        walk(tab)
        var column = info.parent
        return JSON.stringify({ visible: column.parent.visible, column: _box(column), row: _box(column.parent),
                                mirrored: column.LayoutMirroring.enabled })
    }

    TestCase { id: tc; when: false; name: 'gestures' }'''

_SETTINGS_NETWORK = r'''
ctx.setContextProperty('Config', config)
from PyQt6.QtCore import pyqtProperty


class NetworkStandIn(QObject):  # what SettingsTab's rows read of Network: the OS restricts the app in the background
    changed = pyqtSignal()

    @pyqtProperty(bool, notify=changed)
    def unusedAppRestricted(self):
        return False

    @pyqtProperty(bool, notify=changed)
    def backgroundRestricted(self):
        return True

    @pyqtSlot()
    def requestUnrestrictedBackground(self):
        pass


network_stand_in = NetworkStandIn()
ctx.setContextProperty('Network', network_stand_in)
'''


class TestSettingsIndent(unittest.TestCase):
    """review B, P5 (fix round 1): the battery note of Settings («Usually not needed…», shown while the OS restricts the
    app in the background) is indented under its row's text. The REAL SettingsTab in the scene of test_qml_full_log, run
    as test_qml_unused_app runs it (a COPY of the Material 3 QML whose main.qml is the scene, the product's controller
    over a real QEConfig), a `Network` stand-in whose backgroundRestricted is true; Arabic: the config's language ar_SA
    read by QEConfig at its start, and the window given the two LayoutMirroring lines cut out of main.qml (linter part).
    The note's column in Arabic is the mirror image of the English one inside its row: indented from the right by as
    much, as wide"""

    @classmethod
    def setUpClass(cls):
        import shutil
        from . import test_qml_full_log as full_log
        cls.runs = {}
        for name, rtl in (('en', False), ('ar', True)):
            scene = full_log._SCENE
            for old, new in (("    TestCase { id: tc; when: false; name: 'gestures' }", _SETTINGS_FUNCTIONS),) + (
                    (('    visible: true\n', '    visible: true\n' + mirror_from_main_qml() + '\n'),) if rtl else ()):
                assert scene.count(old) == 1, old
                scene = scene.replace(old, new)
            driver = full_log._DRIVER
            for old, new in (("ctx.setContextProperty('Config', config)\n", _SETTINGS_NETWORK),
                             ('config = QEConfig(sc)\n', "sc.LOCALIZATION_LANGUAGE = args['startLanguage']\n"
                                                         'config = QEConfig(sc)\n')):
                assert driver.count(old) == 1, old
                driver = driver.replace(old, new)
            tmp = tempfile.mkdtemp(prefix='rtl-settings-')
            cls.addClassCleanup(shutil.rmtree, tmp)
            m3 = os.path.join(tmp, 'electrum', 'gui', 'qml', 'components_m3')
            shutil.copytree(M3, m3)
            shutil.copytree(full_log.ICONS, os.path.join(tmp, 'electrum', 'gui', 'icons', 'm3'))
            shutil.copytree(os.path.join(ROOT, 'electrum', 'gui', 'fonts'),
                            os.path.join(tmp, 'electrum', 'gui', 'fonts'))
            with open(os.path.join(m3, 'main.qml'), 'w', encoding='utf-8') as f:
                f.write(scene)
            args = dict(steps=[['q', ['noteColumn']]], path=os.path.join(tmp, 'data'),
                        startLanguage='ar_SA' if rtl else 'en_UK')
            os.makedirs(args['path'])
            env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
            proc = subprocess.run([sys.executable, '-c', driver, m3, json.dumps(args), ROOT],
                                  capture_output=True, text=True, env=env, timeout=240)
            lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
            if not lines:
                raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} '
                                     f'{proc.stderr[-4000:]}')
            out = json.loads(lines[-1][5:])
            if 'error' in out:
                raise AssertionError('scene did not load: %r' % (out['error'],))
            cls.runs[name] = out['results'][0]

    def test_the_note_is_indented_from_the_start(self):
        en, ar = self.runs['en'], self.runs['ar']
        self.assertEqual([True, False, True, True], [en['visible'], en['mirrored'], ar['visible'], ar['mirrored']])
        # in its row: [left inset, right inset] — English as on the base (16 + 24 at the left, 16 at the right)
        def insets(r):
            return [r['column'][0] - r['row'][0], r['row'][0] + r['row'][2] - r['column'][0] - r['column'][2]]
        for got, want in ((insets(en), [40, 16]), (insets(ar), [16, 40])):
            self.assertTrue(all(abs(g - w) <= 0.5 for g, w in zip(got, want)),
                            f'insets {got}, expected {want}: {en} {ar}')


if __name__ == '__main__':
    unittest.main()
