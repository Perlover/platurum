"""Platurum, track amount-units (BR-99): what an amount field accepts and how its text becomes satoshis.

Behaviour, against the REAL QEConfig (electrum/gui/qml/qeconfig.py) on a SimpleConfig in a temporary directory:
- TestFieldRegex (S1): the validator of the amount fields (QRegularExpressionValidator over Config.btcAmountRegex /
  btcAmountRegexMsat, as M3AmountField sets it) — a pasted amount with a space, a no-break, narrow no-break or thin
  space between its digits is Acceptable in sat, BTC and with msat; a trailing separator or newline is Intermediate
  (kept while typing, cleaned by the field); a leading separator, two separators, a letter, a separator before the
  point and two points are Invalid; the number of digits is as before.
- TestUnitsToSats (S2): the parse removes the four separators; anything else than ASCII digits and one point is an
  empty amount; the unit of the text may be given (the field's base unit change).
- TestShownTextParsesBack (S3): the text the field shows (Config.formatSats / formatMilliSats, groups) parses back to
  the same amount — hand-picked amounts and seeded random ones, in sat, BTC, mBTC and bits, with and without the
  stored thousands separators; the expectation is the amount itself.
- TestSatsToUnits: exact digits as a string (1 sat in BTC is 0.00000001, never 1e-08).
- TestTheField (S4, S5): the real controls/M3AmountField.qml in an offscreen window, the real QEConfig as Config, fake
  Daemon.fx and AppController: a paste with each separator (or with a trailing newline) while editing gives plain
  digits and the amount; leaving the field shows the groups (no-break spaces) with the same amount, coming back shows
  plain digits with the cursor on the same digit; a fill by the app and a read-only field show groups; rubbish is
  refused; an msat amount keeps its fraction through focus out and in; 1 sat in BTC; a base unit change converts the
  amount, and one that leaves the text as it is still leaves an amount; the fiat field fills the bitcoin field in
  groups; a call of Config.unitsToSats from elsewhere (it deletes the object textAsSats held) before focus out, a unit
  change or a fiat quote changes nothing of the amount; a fill rewrites the text once.
- TestTheFieldAtLargeSizes (E13, E14): at x3 in the page column (328) 8 digits show their groups, and an msat amount
  whose groups do not fit shows its plain digits with the fraction; in the dialog column (264) a prefill before the
  first layout shows groups at x2 and plain digits at x3, and a change of the text size from x3 to x2 brings the
  groups back.
- TestLnurlWithdrawFollowsTheMaximum (S6): the real LnurlWithdrawDialog.qml — its field shows the maximum the wallet
  can receive, and a new capacity after opening fills it again.
- TestTheShownRatesFollowTheTx (BR-102): the rate texts the screens bind follow each new transaction.
"""
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

NB = ' '
SEPARATORS = (' ', ' ', ' ', ' ')


def _run(script, *args):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', script, *args], capture_output=True, text=True, env=env, cwd=ROOT,
                          timeout=300)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if proc.returncode != 0 or not lines:
        raise AssertionError(f'subprocess failed (exit {proc.returncode}): {proc.stdout[-3000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    return out


# --- the parse, in a subprocess of its own (QEConfig is one per process) -----------------------------------------

_PARSE_SCRIPT = r'''
import json, os, random, sys, tempfile
sys.path.insert(0, os.getcwd())
from PyQt6.QtGui import QGuiApplication, QRegularExpressionValidator
app = QGuiApplication(sys.argv[:1])
from electrum import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
with open(sys.argv[1], encoding='utf-8') as f:
    cases = json.load(f)
config = SimpleConfig({'electrum_path': tempfile.mkdtemp(prefix='electrum-unittest-amount-units-')})
q = QEConfig(config)
STATE = {0: 'Invalid', 1: 'Intermediate', 2: 'Acceptable'}
out = {}
for key, case in cases.items():
    kind = case[0]
    if kind == 'validate':
        _, dp, msat, text = case
        config.BTC_AMOUNTS_DECIMAL_POINT = dp
        v = QRegularExpressionValidator(q.btcAmountRegexMsat if msat else q.btcAmountRegex)
        state, _t, _p = v.validate(text, len(text))
        out[key] = STATE[state.value]
    elif kind == 'parse':
        _, dp, text, unit = case
        config.BTC_AMOUNTS_DECIMAL_POINT = dp
        a = q.unitsToSats(text) if unit is None else q.unitsToSats(text, unit)
        out[key] = [a.satsInt, a.msatsInt]
    elif kind == 'units':
        _, dp, sats = case
        config.BTC_AMOUNTS_DECIMAL_POINT = dp
        r = q.satsToUnits(sats)
        out[key] = [type(r).__name__, r]
    elif kind == 'roundtrip':
        # the shown text of every amount parses back to it: [dp, thousands_sep, msat, amounts] -> the failures
        _, dp, sep, msat, amounts = case
        config.BTC_AMOUNTS_DECIMAL_POINT = dp
        config.amt_add_thousands_sep = sep
        from electrum.gui.qml.qetypes import QEAmount
        bad = []
        for x in amounts:
            if msat:
                a = QEAmount(amount_msat=x)
                text = q.formatMilliSats(a)
                b = q.unitsToSats(text)
                got = b.msatsInt
            else:
                text = q.formatSats(x)
                b = q.unitsToSats(text)
                got = b.satsInt
            if got != x:
                bad.append([x, text, got])
        out[key] = bad
print('JSON ' + json.dumps(out))
'''


def _parse(cases):
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as f:
        json.dump(cases, f)
    try:
        return _run(_PARSE_SCRIPT, f.name)
    finally:
        os.unlink(f.name)


class TestFieldRegex(unittest.TestCase):

    def test_validator_states(self):
        cases, want = {}, {}

        def case(dp, msat, text, expected):
            k = str(len(cases))
            cases[k] = ['validate', dp, msat, text]
            want[k] = (dp, msat, text, expected)

        for sep in SEPARATORS:
            case(0, False, '20' + sep + '000', 'Acceptable')
            case(0, True, '20' + sep + '000.5', 'Acceptable')
            case(8, False, '0.00' + sep + '020' + sep + '000', 'Acceptable')
            case(8, True, '0.00' + sep + '020' + sep + '000' + sep + '500', 'Acceptable')
            case(0, False, '1' + sep + '50' + sep + '000' + sep + '000', 'Acceptable')
        case(0, False, '20000', 'Acceptable')
        case(0, False, '', 'Acceptable')
        case(0, False, '20 000 ', 'Intermediate')
        case(0, False, '20 000\n', 'Intermediate')
        for text in (' 20', '20 0a0', '20  000', '1.2.3'):
            case(0, False, text, 'Invalid')
        case(0, True, '2 .5', 'Invalid')
        case(0, True, '1.2.3', 'Invalid')
        # the number of digits: 16 in sat (21 000 000 BTC in sat), 8 before the point in BTC, 8 / 11 after it
        case(0, False, '2 100 000 000 000 000', 'Acceptable')
        case(0, False, '21 000 000 000 000 000', 'Invalid')
        case(8, False, '21 000 000.00 000 000', 'Acceptable')
        case(8, False, '121 000 000', 'Invalid')
        case(8, False, '1.000 000 000', 'Invalid')
        case(8, True, '1.00 000 000 000', 'Acceptable')
        case(8, True, '1.00 000 000 0000', 'Invalid')
        got = _parse(cases)
        for k, (dp, msat, text, expected) in want.items():
            with self.subTest(dp=dp, msat=msat, text=text):
                self.assertEqual(expected, got[k])


class TestUnitsToSats(unittest.TestCase):

    def test_the_parse(self):
        cases, want = {}, {}

        def case(dp, text, expected, unit=None):
            k = str(len(cases))
            cases[k] = ['parse', dp, text, unit]
            want[k] = (dp, text, unit, expected)

        for sep in SEPARATORS:
            case(0, '20' + sep + '000', [20000, 20000000])
            case(8, '0.00' + sep + '020' + sep + '000', [20000, 20000000])
            case(8, '0.00' + sep + '020' + sep + '000' + sep + '500', [20000, 20000500])
            case(0, '20' + sep + '000.5', [20000, 20000500])
        case(0, '20 000 ', [20000, 20000000])
        case(0, '1234567.891', [1234567, 1234567891])
        for text in ('', '.', '20 0a0', '1.2.3', '1e3', 'NaN', 'Infinity', '-5', '+5', '٢٠', '0x10'):
            case(0, text, [0, 0])
        # the unit of the text given (the field's base unit change): '20000' written in sat, BTC the base unit
        case(8, '20000', [20000, 20000000], 'sat')
        case(0, '0.0002', [20000, 20000000], 'BTC')
        got = _parse(cases)
        for k, (dp, text, unit, expected) in want.items():
            with self.subTest(dp=dp, text=text, unit=unit):
                self.assertEqual(expected, got[k])


class TestShownTextParsesBack(unittest.TestCase):

    def test_round_trip(self):
        rnd = random.Random(20261122)
        sats = [1, 9, 10, 999, 1000, 20000, 99999999, 100000000, 100000001, 150000000, 123456789012,
                2100000000000000]
        sats += [rnd.randrange(1, 2100000000000001) for _ in range(1000)]
        sats += [rnd.randrange(1, 100000000) for _ in range(1000)]
        msats = [1, 500, 1001, 20000500, 1234567891, 150000000567, 2100000000000000000]
        msats += [rnd.randrange(1, 2100000000000000001) for _ in range(1000)]
        cases = {}
        for dp in (0, 8, 5, 2):
            for sep in (False, True):
                cases[f'sat-{dp}-{sep}'] = ['roundtrip', dp, sep, False, sats]
                cases[f'msat-{dp}-{sep}'] = ['roundtrip', dp, sep, True, msats]
        got = _parse(cases)
        for k in cases:
            with self.subTest(case=k):
                self.assertEqual([], got[k][:5])


class TestSatsToUnits(unittest.TestCase):

    def test_exact_strings(self):
        cases = {'btc1': ['units', 8, 1], 'btc20000': ['units', 8, 20000], 'sat': ['units', 0, 20000],
                 'btc0': ['units', 8, 0], 'mbtc': ['units', 5, 100000]}
        got = _parse(cases)
        self.assertEqual(['str', '0.00000001'], got['btc1'])
        self.assertEqual(['str', '0.0002'], got['btc20000'])
        self.assertEqual(['str', '20000'], got['sat'])
        self.assertEqual(['str', '0'], got['btc0'])
        self.assertEqual(['str', '1'], got['mbtc'])


# --- the real field in a window ----------------------------------------------------------------------------------

_FIELD_SCRIPT = r'''
import json, os, sys, tempfile, time
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QRegularExpression, QMetaObject, Qt, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont, QFontDatabase
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
from electrum import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig

M3 = os.path.join(os.getcwd(), 'electrum', 'gui', 'qml', 'components_m3')
for f in ('PTMono-Regular.ttf', 'PTMono-Bold.ttf'):
    QFontDatabase.addApplicationFont(os.path.join(os.getcwd(), 'electrum', 'gui', 'qml', 'fonts', f))

class Dummy(QObject):
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')

SYSTEM = [1.0]

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return SYSTEM[0]
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

class Fx(QObject):
    quotesUpdated = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def enabled(self): return True
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtProperty('QRegularExpression', constant=True)
    def fiatAmountRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return '0.01'
    @pyqtSlot(str, result=str)
    @pyqtSlot(str, bool, result=str)
    def satoshiValue(self, t, plain=True): return '1'  # any fiat text is 1 sat here
    @pyqtProperty(bool, notify=quotesUpdated)
    def rateKnown(self): return True  # (as qefx.py: the fiat field is on only with a rate, track fiat-show)
    @pyqtSlot()
    def emitQuotes(self): self.quotesUpdated.emit()

from electrum.gui.qml.qetypes import QEAmount

class Wallet(QObject):  # what LnurlWithdrawDialog reads of Daemon.currentWallet (shaped as QEWallet: the notify of
    # lightningCanReceive is balanceChanged — can-receive ER9; the earlier stand-in had a lightningCanReceiveChanged
    # signal QEWallet does not have)
    balanceChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._can = QEAmount(amount_sat=300000)
    @pyqtProperty(QObject, notify=balanceChanged)
    def lightningCanReceive(self): return self._can
    # BR-541 (receive-parts-ui D4): the dialog's limit is M; one channel here, M = X (the same object)
    @pyqtProperty(QObject, notify=balanceChanged)
    def lightningCanReceiveParts(self): return self._can
    @pyqtSlot('qint64')
    def setCanReceive(self, sats):
        self._can = QEAmount(amount_sat=sats)
        self.balanceChanged.emit()

class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._fx = Fx()
        self._wallet = Wallet()
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._wallet

SCENE = r"""
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
ApplicationWindow {
    id: app
    width: 360
    height: 1600
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    property int changes: 0
    property int satsChanges: 0
    property var handedOut: []
    // a stand-in of the Max switch of the screens (OpenChannelDialog, InvoicePage): the field is read-only while it is
    // on, and the screen hands the field's amount to the core only while it is off — what the core got while Max was on
    property bool maxOn: false
    property var core: []
    property bool watchCore: false
    property bool flipOnUnit: false
%(fref)s
    // (created before the field's own Connections on Config: runs first on a unit change; E19)
    Connections { target: Config; function onBaseUnitChanged() { if (app.flipOnUnit) { app.maxOn = true; app.maxOn = false } } }
    Column {
        id: col
        x: 16
        width: %(column)d
        spacing: 24
        ColumnLayout { width: parent.width
%(field)s }
        TextField { id: other; width: 100 }
    }
    Connections { target: f.btcfield; function onTextChanged() { app.changes++ } }
    Connections { target: f; function onTextAsSatsChanged() {
        if (!app.maxOn && app.watchCore) app.core.push(f.textAsSats ? f.textAsSats.satsInt : null)
        app.satsChanges++
        app.handedOut.push(f.textAsSats ? f.textAsSats.satsInt : null) } }
    function step(name, arg) {
        if (name === 'focus') f.btcfield.forceActiveFocus()
        else if (name === 'blur') other.forceActiveFocus()
        else if (name === 'set') f.text = arg
        else if (name === 'paste') { f.btcfield.selectAll(); f.btcfield.paste() }
        else if (name === 'insert') f.btcfield.insert(f.btcfield.cursorPosition, arg)
        else if (name === 'cursor') f.btcfield.cursorPosition = arg
        else if (name === 'readOnly') f.readOnly = arg
        else if (name === 'external') Config.unitsToSats(arg)
        else if (name === 'reset') { app.changes = 0; app.satsChanges = 0; app.handedOut = []; app.core = [];
                                     app.watchCore = true }
        else if (name === 'max') app.maxOn = arg
        else if (name === 'width') col.width = arg
        else if (name === 'msat') f.msatPrecision = arg
        else if (name === 'flipOnUnit') app.flipOnUnit = arg
        else if (name === 'make') ld.active = true
        else if (name === 'drift') { app.maxOn = false; app.maxOn = true }  // BR-69: a drifted knob puts it back
        else if (name === 'fiatFocus') f.fiatfield.forceActiveFocus()
        else if (name === 'fiatInsert') f.fiatfield.insert(f.fiatfield.cursorPosition, arg)
        else if (name === 'unit') Config.baseUnit = arg
        else if (name === 'scale') Config.m3TextScale = arg
        else if (name === 'quotes') Daemon.fx.emitQuotes()
    }
    function state() {
        var a = f.textAsSats
        var b = f.btcfield
        return JSON.stringify({ text: f.text, focus: b.activeFocus, cursor: b.cursorPosition,
            sats: a ? a.satsInt : null, msats: a ? a.msatsInt : null, changes: app.changes,
            satsChanges: app.satsChanges, handedOut: app.handedOut, core: app.core, inner: b.width - b.leftPadding - b.rightPadding, px: b.font.pixelSize,
            textScale: m3.textScale })
    }
}
"""

LNURL_SCENE = r"""
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
ApplicationWindow {
    id: app
    width: 360
    height: 1600
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    property var dlg: null
    QtObject {
        id: details
        property var lnurlData: ({ 'min_withdrawable_sat': 1000, 'max_withdrawable_sat': 500000,
                                   'domain': 'example.org', 'default_description': 'test' })
        property bool busy: false
        function lnurlRequestWithdrawal(sats) {}
    }
    Component.onCompleted: {
        var c = Qt.createComponent(Qt.resolvedUrl('LnurlWithdrawDialog.qml'))
        if (c.status !== Component.Ready) { console.log('LNURL ' + c.errorString()); return }
        dlg = c.createObject(app, { requestDetails: details })
        dlg.open()
    }
    function find(item) {
        if (!item) return null
        if (item.btcfield !== undefined && item.textAsSats !== undefined) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var r = find(kids[i]); if (r) return r }
        if (item.contentItem && item.contentItem !== item) return find(item.contentItem)
        return null
    }
    function step(name, arg) {
        if (name === 'canReceive') Daemon.currentWallet.setCanReceive(arg)
    }
    function state() {
        var f = find(dlg ? dlg.contentItem : null)
        return JSON.stringify({ text: f ? f.text : null, sats: f && f.textAsSats ? f.textAsSats.satsInt : null,
                                max: dlg ? dlg.effectiveMaxWithdrawable : null, can: dlg ? dlg.walletCanReceive : null })
    }
}
"""

FEE_SCENE = r"""
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
ApplicationWindow {
    id: app
    width: 360
    height: 1600
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    QtObject {
        id: finalizer
        property bool valid: true
        property var fee: ({ satsInt: 2400, msatsInt: 0, isEmpty: false, isMax: false })
        property string feeRate: '12.0'
        property string feeRateText: '12'
        property string target: ''
        property int method: 3
        property int sliderSteps: 10
        property int sliderPos: 5
        property string userFee: ''
        property string userFeerate: ''
        property bool isUserFeerateLast: false
    }
    Item {
        x: 16
        width: 328
        height: picker.implicitHeight
        M3FeePicker { id: picker; width: parent.width; finalizer: finalizer; manualFeeEntry: true }
    }
    property int edited: 0
    Connections { target: app.find(picker, 'Total').field; function onTextEdited() { app.edited++ } }
    function find(item, label) {
        if (!item) return null
        if (item.label === label && item.field !== undefined) return item
        for (var i = 0; i < item.children.length; i++) { var r = find(item.children[i], label); if (r) return r }
        return null
    }
    function step(name, arg) {
        var total = find(picker, 'Total')
        if (name === 'focus') total.field.forceActiveFocus()
        else if (name === 'paste') { total.field.selectAll(); total.field.paste() }
    }
    function state() {
        var total = find(picker, 'Total')
        return JSON.stringify({ found: total !== null, text: total ? total.text : null, userFee: finalizer.userFee,
                                focus: total ? total.field.activeFocus : null, edited: app.edited })
    }
}
"""

FIELD = """M3AmountField { id: f; Layout.fillWidth: true; msatPrecision: %(msat)s; text: '%(prefill)s'
                            readOnly: app.maxOn }"""
# the field made later by a step ('make'): the scene's own handler on Config is connected before the field's
LATE_FIELD = """Loader { id: ld; Layout.fillWidth: true; active: false
                sourceComponent: Component { M3AmountField { msatPrecision: %(msat)s; readOnly: app.maxOn } } }"""


def _scene_args(sc):
    a = {'column': sc.get('column', 328), 'msat': 'true' if sc.get('msat') else 'false', 'prefill': sc.get('prefill', '')}
    a['field'] = (LATE_FIELD if sc.get('late') else FIELD) % a
    a['fref'] = '    property var f: ld.item' if sc.get('late') else ''
    return a


def pump(ms=60):
    t0 = time.monotonic()
    while time.monotonic() - t0 < ms / 1000:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.003)

scenarios = json.loads(sys.argv[1])
out = {}
for name, sc in scenarios.items():
    config = SimpleConfig({'electrum_path': tempfile.mkdtemp(prefix='electrum-unittest-amount-units-')})
    config.BTC_AMOUNTS_DECIMAL_POINT = {'sat': 0, 'BTC': 8}[sc['unit']]
    config.GUI_QML_M3_TEXT_SCALE = sc.get('setting', 100)
    if sc.get('language'):  # BR-383: the app's language, read by QEConfig at its start (the decimal sign)
        config.LOCALIZATION_LANGUAGE = sc['language']
    SYSTEM[0] = sc.get('system', 1.0)
    QEConfig.instance = None
    q = QEConfig(config)
    engine = QQmlEngine()
    ctx = engine.rootContext()
    appcontroller, daemon = AppController(), Daemon()
    ctx.setContextProperty('Config', q)
    ctx.setContextProperty('AppController', appcontroller)
    ctx.setContextProperty('Daemon', daemon)
    ctx.setContextProperty('FixedFont', 'PT Mono')
    from electrum import util
    ctx.setContextProperty('UI_UNIT_NAME', {'FEERATE_SAT_PER_VB': util.UI_UNIT_NAME_FEERATE_SAT_PER_VB,
                                            'FIXED_SAT': util.UI_UNIT_NAME_FIXED_SAT})
    qml = ('import "%s"\nimport "%s"\n' % (QUrl.fromLocalFile(M3).toString(),
                                            QUrl.fromLocalFile(os.path.join(M3, 'controls')).toString())
           + (LNURL_SCENE if sc.get('lnurl') else FEE_SCENE if sc.get('fee') else
              SCENE % _scene_args(sc)))
    c = QQmlComponent(engine)
    c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(M3, 'scene.qml')))
    w = c.create()
    if w is None:
        print('JSON ' + json.dumps({'error': c.errorString()}))
        sys.stdout.flush()
        os._exit(0)
    w.requestActivate()
    pump(300)
    states = []
    for step in sc['steps']:
        if step[0] == 'clip':
            QGuiApplication.clipboard().setText(step[1])
        elif step[0] == 'state':
            pump(100)
            from PyQt6.QtCore import Q_RETURN_ARG
            r = QMetaObject.invokeMethod(w, 'state', Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'))
            st = json.loads(r.toVariant() if hasattr(r, 'toVariant') else r)
            import types
            holder = types.SimpleNamespace(config=config)
            parsed = QEConfig.unitsToSats(holder, st['text'])
            st['parsed'] = [parsed.satsInt, parsed.msatsInt]
            states.append(st)
        else:
            from PyQt6.QtCore import Q_ARG, Q_RETURN_ARG
            QMetaObject.invokeMethod(w, 'step', Qt.ConnectionType.DirectConnection, Q_RETURN_ARG('QVariant'),
                                     Q_ARG('QVariant', step[0]), Q_ARG('QVariant', step[1] if len(step) > 1 else None))
            pump(60)
    out[name] = states
    w.close()
    w.deleteLater()
    engine.deleteLater()
    pump(50)
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

S = ['state']


def _fields(scenarios):
    return _run(_FIELD_SCRIPT, json.dumps(scenarios))


class TestTheField(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        sc = {}
        for i, sep in enumerate(SEPARATORS):
            # S4: a paste while editing, then out and back in
            sc[f'paste{i}'] = {'unit': 'sat', 'steps': [
                ['focus'], ['clip', '20' + sep + '000'], ['paste'], S, ['blur'], S, ['focus'], S]}
        sc['trailing'] = {'unit': 'sat', 'steps': [['focus'], ['clip', '20 000 '], ['paste'], S]}
        # fix round 1 (review A1): a line copied with its newline — the validator keeps it (Intermediate), the parse of
        # the raw text is empty; the field hands out the amount of the text it ends up showing
        sc['newline'] = {'unit': 'sat', 'steps': [['focus'], ['clip', '20000\n'], ['paste'], S, ['blur'], S]}
        sc['newlineGrouped'] = {'unit': 'sat', 'steps': [['focus'], ['clip', '20 000\n'], ['paste'], S, ['blur'], S]}
        # (review A4) a base unit change that leaves the text as it is (the same unit chosen again: Config emits the
        # change all the same) — its parse deleted the object textAsSats held, and no text change follows
        sc['sameUnitEmpty'] = {'unit': 'sat', 'steps': [['unit', 'sat'], S]}
        sc['sameUnit'] = {'unit': 'sat', 'steps': [['set', '20000'], ['unit', 'sat'], S]}
        sc['rubbish'] = {'unit': 'sat', 'steps': [['focus'], ['clip', '20 0a0'], ['paste'], S]}
        # the cursor stays on its digit: '1 234 567' with the cursor after '1 234' (4 digits) -> after '1234'
        sc['cursor'] = {'unit': 'sat', 'steps': [['set', '1234567'], S, ['cursor', 5], ['focus'], S]}
        # S5: a fill by the app rewrites the text once and hands one amount out
        sc['fill'] = {'unit': 'sat', 'steps': [['reset'], ['set', '150000000'], S]}
        sc['readonly'] = {'unit': 'sat', 'steps': [['focus'], ['insert', '20000'], S, ['readOnly', True], S]}
        # the checker's mutation of plan v1: msat kept at focus out AND in
        sc['msat'] = {'unit': 'sat', 'msat': True, 'steps': [
            ['focus'], ['insert', '20000.5'], S, ['blur'], S, ['focus'], S]}
        sc['btc'] = {'unit': 'BTC', 'steps': [
            ['set', '0.00000001'], S, ['focus'], ['clip', '0.00 020 000'], ['paste'], S, ['blur'], S]}
        # D4 and K2: the unit change converts from the unit the text was written in, whatever Config.unitsToSats
        # returned in between
        sc['unit'] = {'unit': 'sat', 'steps': [
            ['set', '20000'], ['external', '5'], ['unit', 'BTC'], S, ['unit', 'sat'], S]}
        sc['unitEdited'] = {'unit': 'sat', 'steps': [['focus'], ['insert', '20000'], ['unit', 'BTC'], S]}
        sc['focusOut'] = {'unit': 'sat', 'steps': [
            ['focus'], ['insert', '20000'], ['external', '5'], ['blur'], S]}
        sc['quotes'] = {'unit': 'sat', 'steps': [['set', '20000'], ['external', '5'], ['quotes'], S]}
        # K7 / brief item 3: the fiat field fills the bitcoin field in groups, never with an exponent
        sc['fiat'] = {'unit': 'BTC', 'steps': [['fiatFocus'], ['fiatInsert', '1'], S]}
        # В1 (the coordinator's question, 22.11): Max on and filled; a drifted knob turns it off and back at once
        sc['drift'] = {'unit': 'sat', 'steps': [['max', True], ['set', '1234567'], ['reset'], ['drift'], S]}
        # В1, the class: changes of the look only (read-only on and off, a text size change) hand no amount out
        sc['look'] = {'unit': 'sat', 'steps': [['set', '20000'], ['reset'], ['readOnly', True], ['readOnly', False],
                                               ['scale', 125], S]}
        cls.out = _fields(sc)

    def test_a_paste_with_each_separator(self):
        for i, sep in enumerate(SEPARATORS):
            pasted, out, back = self.out[f'paste{i}']
            with self.subTest(separator=hex(ord(sep))):
                self.assertEqual(('20000', True, 20000), (pasted['text'], pasted['focus'], pasted['sats']))
                self.assertEqual(('20' + NB + '000', False, 20000), (out['text'], out['focus'], out['sats']))
                self.assertEqual(('20000', True, 20000), (back['text'], back['focus'], back['sats']))

    def test_a_trailing_separator_is_cleaned_and_rubbish_refused(self):
        self.assertEqual(('20000', 20000), (self.out['trailing'][0]['text'], self.out['trailing'][0]['sats']))
        self.assertEqual(('', 0), (self.out['rubbish'][0]['text'], self.out['rubbish'][0]['sats']))

    def test_a_paste_with_a_trailing_newline(self):
        for name in ('newline', 'newlineGrouped'):
            focused, out = self.out[name]
            with self.subTest(case=name):
                self.assertEqual(('20000', True, 20000), (focused['text'], focused['focus'], focused['sats']))
                self.assertEqual(('20' + NB + '000', False, 20000), (out['text'], out['focus'], out['sats']))
                self.assertEqual([20000, 20000000], [out['sats'], out['msats']])

    def test_a_unit_change_that_keeps_the_text_keeps_an_amount(self):
        for name, expected in (('sameUnitEmpty', ('', 0)), ('sameUnit', ('20' + NB + '000', 20000))):
            (st,) = self.out[name]
            with self.subTest(case=name):
                self.assertEqual(expected, (st['text'], st['sats']))

    def test_the_cursor_stays_on_its_digit(self):
        grouped, editing = self.out['cursor']
        self.assertEqual('1' + NB + '234' + NB + '567', grouped['text'])
        self.assertEqual(('1234567', 4), (editing['text'], editing['cursor']))

    def test_a_fill_is_grouped_once(self):
        (st,) = self.out['fill']
        self.assertEqual(('1' + NB + '50' + NB + '000' + NB + '000', 150000000), (st['text'], st['sats']))
        # the text is written twice (the app's fill, then its groups); every amount handed to the screen's handlers
        # is the filled one (a relayout of the field hands it again: the row shares its width by the text's length)
        # (a null between two amounts is the old object deleted by the next parse — QEConfig.unitsToSats keeps one —
        # as on every keystroke at the base; the last one handed out is the amount)
        self.assertEqual(2, st['changes'])
        handed = [x for x in st['handedOut'] if x is not None]
        self.assertEqual([150000000] * len(handed), handed)
        self.assertEqual(150000000, st['handedOut'][-1])

    def test_read_only_shows_groups_even_focused(self):
        editing, ro = self.out['readonly']
        self.assertEqual(('20000', True), (editing['text'], editing['focus']))
        self.assertEqual(('20' + NB + '000', 20000), (ro['text'], ro['sats']))

    def test_msat_keeps_its_fraction(self):
        typed, out, back = self.out['msat']
        self.assertEqual(('20000.5', 20000500), (typed['text'], typed['msats']))
        self.assertEqual(('20' + NB + '000.5', 20000500), (out['text'], out['msats']))
        self.assertEqual(('20000.5', 20000500), (back['text'], back['msats']))

    def test_btc(self):
        one, pasted, out = self.out['btc']
        self.assertEqual(('0.00' + NB + '000' + NB + '001', 1), (one['text'], one['sats']))
        self.assertEqual(('0.00020000', 20000), (pasted['text'], pasted['sats']))
        self.assertEqual(('0.00' + NB + '020' + NB + '000', 20000), (out['text'], out['sats']))

    def test_a_unit_change_keeps_the_amount(self):
        btc, sat = self.out['unit']
        self.assertEqual(('0.00' + NB + '020' + NB + '000', 20000), (btc['text'], btc['sats']))
        self.assertEqual(('20' + NB + '000', 20000), (sat['text'], sat['sats']))
        (edited,) = self.out['unitEdited']
        self.assertEqual(('0.00020000', 20000), (edited['text'], edited['sats']))  # E13: the groups without spaces

    def test_another_parse_in_between_changes_nothing(self):
        (out,) = self.out['focusOut']
        self.assertEqual(('20' + NB + '000', 20000), (out['text'], out['sats']))
        (q,) = self.out['quotes']
        self.assertEqual(('20' + NB + '000', 20000), (q['text'], q['sats']))

    def test_a_drifted_max_hands_no_number_to_the_core(self):
        (st,) = self.out['drift']
        self.assertEqual(('1' + NB + '234' + NB + '567', 1234567), (st['text'], st['sats']))
        self.assertEqual([], st['core'])

    def test_a_change_of_the_look_hands_no_amount_out(self):
        (st,) = self.out['look']
        self.assertEqual(('20' + NB + '000', 20000), (st['text'], st['sats']))
        self.assertEqual(0, st['satsChanges'])

    def test_the_fiat_field_fills_in_groups(self):
        (st,) = self.out['fiat']
        self.assertEqual(('0.00' + NB + '000' + NB + '001', 1), (st['text'], st['sats']))


class TestLnurlWithdrawFollowsTheMaximum(unittest.TestCase):

    def test_a_new_capacity_fills_the_field_again(self):
        out = _fields({'lnurl': {'unit': 'sat', 'lnurl': True, 'steps': [S, ['canReceive', 400000], S]}})
        opened, later = out['lnurl']
        self.assertEqual(('300' + NB + '000', 300000), (opened['text'], opened['sats']))
        self.assertEqual(('400' + NB + '000', 400000), (later['text'], later['sats']))


class TestTheTotalFeeField(unittest.TestCase):
    """S8: the "Total" field of the fee picker (sat) takes a pasted "20 000" and hands the fee its digits."""

    def test_a_paste_with_spaces(self):
        sc = {}
        for i, sep in enumerate(SEPARATORS):
            sc[f'fee{i}'] = {'unit': 'sat', 'fee': True, 'steps': [['focus'], ['clip', '20' + sep + '000'], ['paste'], S]}
        sc['rubbish'] = {'unit': 'sat', 'fee': True, 'steps': [['focus'], ['clip', '20 0a0'], ['paste'], S]}
        out = _fields(sc)
        for i, sep in enumerate(SEPARATORS):
            (st,) = out[f'fee{i}']
            with self.subTest(separator=hex(ord(sep))):
                self.assertEqual((True, '20000'), (st['found'], st['userFee']))
        (st,) = out['rubbish']
        self.assertEqual((True, '', ''), (st['found'], st['text'], st['userFee']))


class TestTheShownTextIsTheAmount(unittest.TestCase):
    """Plan check E20 (b), (c): the amount the field holds (textAsSats) and its text agree after every step — the text
    parsed apart (Config.unitsToSats on the Python side, with a stand-in owner) equals textAsSats in sats and msats."""

    @classmethod
    def setUpClass(cls):
        run = [['focus'], ['clip', '20 000.5'], ['paste'], S, ['clip', '20 000.5\n'], ['paste'], S, ['blur'], S,
               ['focus'], S, ['blur'], S,
               ['scale', 150], S, ['scale', 100], S, ['readOnly', True], S, ['readOnly', False], S, ['quotes'], S,
               ['msat', False], S, ['unit', 'BTC'], S]
        sc = {
            # (c): x2 (100 % x 2.0) -> x3 -> x2 in the page column, an msat field
            'run': {'unit': 'sat', 'msat': True, 'setting': 100, 'system': 2.0, 'steps': run},
            # (b): another parse deletes textAsSats; then a width change, and separately a focus out
            'width': {'unit': 'sat', 'steps': [['set', '20000'], ['external', '5'], ['reset'], ['width', 300], S]},
            'out': {'unit': 'sat', 'steps': [['focus'], ['insert', '20000'], ['external', '5'], ['reset'], ['blur'], S]},
            # (c), E19: a handler on Config that runs before the field's own flips read-only during the unit change
            'unitFirst': {'unit': 'sat', 'late': True,
                          'steps': [['make'], ['set', '20000'], ['flipOnUnit', True], ['unit', 'BTC'], S]},
        }
        cls.out = _fields(sc)

    def test_every_step_of_the_run(self):
        states = self.out['run']
        self.assertEqual(12, len(states))
        for i, st in enumerate(states):
            with self.subTest(step=i, text=st['text']):
                self.assertNotIn('unknown', st['text'])
                self.assertEqual(st['parsed'], [st['sats'], st['msats']])
                self.assertEqual(20000500, st['msats'])

    def test_another_parse_then_the_look_changes(self):
        for name in ('width', 'out'):
            (st,) = self.out[name]
            with self.subTest(case=name):
                self.assertEqual(('20' + NB + '000', 20000, 1), (st['text'], st['sats'], st['satsChanges']))
                self.assertEqual(st['parsed'], [st['sats'], st['msats']])

    def test_a_handler_before_the_fields_own_on_a_unit_change(self):
        (st,) = self.out['unitFirst']
        self.assertEqual(('0.00' + NB + '020' + NB + '000', 20000), (st['text'], st['sats']))
        self.assertEqual(st['parsed'], [st['sats'], st['msats']])


class TestTheFieldAtLargeSizes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        sc = {
            # E13: x3 (150 % x 2.0) in the page column, an msat amount filled by the app: 13 characters do not fit
            'msat3': {'unit': 'sat', 'msat': True, 'setting': 150, 'system': 2.0, 'column': 328,
                      'steps': [['set', '1234567.891'], S]},
            # (fix round 1, review B4) x3 in the page column: 8 digits with their groups fit (brief item 2)
            'page3': {'unit': 'sat', 'setting': 150, 'system': 2.0, 'column': 328, 'steps': [['set', '12345678'], S]},
            # E14: a prefill before the first layout, the dialog column; x2 (100 % x 2.0) and x3, then x3 -> x2
            'dialog2': {'unit': 'sat', 'setting': 100, 'system': 2.0, 'column': 264, 'prefill': '12345678',
                        'steps': [S]},
            'dialog3': {'unit': 'sat', 'setting': 150, 'system': 2.0, 'column': 264, 'prefill': '12345678',
                        'steps': [S, ['scale', 100], S]},
        }
        cls.out = _fields(sc)

    def test_msat_at_x3_shows_plain_digits_with_the_fraction(self):
        (st,) = self.out['msat3']
        self.assertEqual(3, st['textScale'])
        self.assertEqual(('1234567.891', 1234567891), (st['text'], st['msats']))

    def test_the_page_column_at_x3_shows_groups(self):
        (st,) = self.out['page3']
        self.assertEqual(3, st['textScale'])
        self.assertEqual(('12' + NB + '345' + NB + '678', 12345678), (st['text'], st['sats']))

    def test_the_dialog_column(self):
        (x2,) = self.out['dialog2']
        self.assertEqual(('12' + NB + '345' + NB + '678', 12345678), (x2['text'], x2['sats']))
        x3, back = self.out['dialog3']
        self.assertEqual(3, x3['textScale'])
        self.assertEqual(('12345678', 12345678), (x3['text'], x3['sats']))
        self.assertEqual(2, back['textScale'])
        self.assertEqual(('12' + NB + '345' + NB + '678', 12345678), (back['text'], back['sats']))


# --- the shown fee rates follow the transaction (BR-102; fix round 1, review B1) ------------------------------------

_RATE_SCRIPT = r'''
import json, os, sys, tempfile
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication(sys.argv[:1])
from electrum import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetxfinalizer import TxFeeSlider, QETxRbfFeeBumper, QETxCanceller, QETxCpfpFeeBumper
from electrum.gui.qml.qetypes import QEAmount
from electrum.logging import get_logger
QEConfig(SimpleConfig({'electrum_path': tempfile.mkdtemp(prefix='electrum-unittest-amount-units-')}))

class Slider(TxFeeSlider):
    _logger = get_logger(__name__)  # (as the finalizers of the app declare it)

slider, bumper, canceller, cpfp = Slider(), QETxRbfFeeBumper(), QETxCanceller(), QETxCpfpFeeBumper()
engine = QQmlEngine()
ctx = engine.rootContext()
for name, obj in (('slider', slider), ('bumper', bumper), ('canceller', canceller), ('cpfp', cpfp)):
    ctx.setContextProperty(name, obj)
c = QQmlComponent(engine)
# the properties the screens bind (M3FeePicker, BumpFeeDialog, CancelTxDialog, CpfpDialog)
c.setData(b"""import QtQml
QtObject {
    property string picker: slider.feeRateText
    property string bump: bumper.oldfeeRateText
    property string cancel: canceller.oldfeeRateText
    property string total: cpfp.totalFeeRateText
}""", QUrl())
o = c.create()
if o is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)

def tx(fee, rate):
    # in the order of the app: update_from_tx sets the fee, then the rate; get_tx of the bumper and the canceller
    # then copies them, the fee first (oldfee, oldfeeRate); the CPFP bumper's total fee and rate, the fee first
    for obj in (slider, bumper, canceller):
        obj.fee = QEAmount(amount_sat=fee)
        obj.feeRate = rate
    for obj in (bumper, canceller):
        obj.oldfee = obj.fee
        obj.oldfeeRate = obj.feeRate
    cpfp.totalFee = QEAmount(amount_sat=fee)
    cpfp.totalFeeRate = rate
    app.processEvents()
    return {k: o.property(k) for k in ('picker', 'bump', 'cancel', 'total')}

out = {'first': tx(2400, '12.0'), 'second': tx(2700, '13.5')}
print('JSON ' + json.dumps(out))
'''


class TestTheShownRatesFollowTheTx(unittest.TestCase):
    """BR-102 (fix round 1, review B1): what the screens bind of a fee rate (feeRateText of the fee picker,
    oldfeeRateText of Bump and Cancel, totalFeeRateText of CPFP: QML bindings in an engine, against the REAL
    TxFeeSlider, QETxRbfFeeBumper, QETxCanceller and QETxCpfpFeeBumper) follows the rate of each new transaction, fed
    in the order the app sets them (the fee first, then the rate): the short form of the second transaction's rate,
    never the first's. (The CPFP bumper is fed through its setters; its own update() writes the total rate and then
    emits validChanged, which CpfpDialog's binding reads as well.)"""

    def test_each_new_rate_is_shown(self):
        out = _run(_RATE_SCRIPT)
        for place in ('picker', 'bump', 'cancel', 'total'):
            with self.subTest(place=place):
                self.assertEqual('12', out['first'][place])
                self.assertEqual('13.5', out['second'][place])


class TestAmountUnitsLinters(unittest.TestCase):
    """linter: reads QML sources of components_m3 as text.
    - S11 (BR-100): Settings offers BTC and sat only, and no thousands-separator switch.
    - S16 (BR-102): the six places that show a fee rate read its shown form (feeRateText, oldfeeRateText,
      totalFeeRateText, or a whole string made by SimpleConfig.format_fee_rate) with the unit sat/vB; no file of
      components_m3 names the unit sat/vbyte."""

    M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

    def _read(self, rel):
        with open(os.path.join(self.M3, rel), encoding='utf-8') as f:
            return f.read()

    def test_settings_units(self):
        src = self._read('SettingsTab.qml')
        self.assertIn("readonly property var _baseunits: ['BTC', 'sat']\n", src)
        self.assertNotIn('thousandsSeparator', src)
        self.assertNotIn('Add thousands separators', src)

    def test_fee_rate_places(self):
        places = {
            'controls/M3FeePicker.qml': ("amountText: root.finalizer.valid ? root.finalizer.feeRateText : ''",
                                         "unitText: root.finalizer.valid ? UI_UNIT_NAME.FEERATE_SAT_PER_VB : ''"),
            'BumpFeeDialog.qml': ("text: dialog.rbffeebumper.oldfeeRateText + ' ' + UI_UNIT_NAME.FEERATE_SAT_PER_VB",),
            'CancelTxDialog.qml': ("text: dialog.txcanceller.oldfeeRateText + ' ' + UI_UNIT_NAME.FEERATE_SAT_PER_VB",),
            'CpfpDialog.qml': ("? dialog.cpfpfeebumper.totalFeeRateText + ' ' + UI_UNIT_NAME.FEERATE_SAT_PER_VB",),
            'TxDetailsPage.qml': ('text: txdetails.feeRateStr',),
            'ChannelDetailsPage.qml': ('text: channeldetails.currentFeerate',),
        }
        for rel, lines in places.items():
            src = self._read(rel)
            for line in lines:
                with self.subTest(file=rel, line=line):
                    self.assertIn(line, src)
        for dirpath, _dirs, files in os.walk(self.M3):
            for name in files:
                if name.endswith('.qml'):
                    rel = os.path.relpath(os.path.join(dirpath, name), self.M3)
                    src = self._read(rel)
                    with self.subTest(file=rel):
                        self.assertNotIn('FEERATE_SAT_PER_VBYTE', src)
                        self.assertNotIn('.feeRate +', src)
                        self.assertNotIn('oldfeeRate +', src)
                        self.assertNotIn('totalFeeRate +', src)


if __name__ == '__main__':
    unittest.main()
