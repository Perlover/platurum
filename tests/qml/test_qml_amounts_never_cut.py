"""Platurum, track text-size (BR-55), fix round 1: a money amount is never cut at a large text size (brief acceptance 3:
«no text cut in the middle of a line … everything reachable»; at x4 «all reachable»).

The scenes run as the app does on a phone: the Material style, the application font Roboto, the fixed font PT Mono, a
360 dp window; a long amount ('100000000.123' sat, '1.50000000' BTC) with a fiat value ('1 234 567.89' EUR), at an
effective x2 (200 % with the phone at 1.0), x2.6 (200 % with the phone at 1.3, the font size the owner's phone is
believed to have) and x4 (200 % with the phone at 2.0). For every text that carries the amount, its unit or its fiat
value: the text is whole (not elided), inside the window and every clipping parent, not wider than its own item, and
the scene shows exactly the texts the control is expected to show (a missing one fails: the state is produced, not
guarded on). Expected values are literals: the window's width (360) and the texts the stubs format.

Behaviour (real QML files):
- TestAmountRows: the list rows and controls of the app that show an amount — M3AddressDelegate, M3CoinDelegate,
  M3InvoiceDelegate, M3ChannelDelegate, M3HistoryDelegate, M3TxInput, M3TxOutput, TxAmountRow, M3Amount (a centered
  hero as on TxDetailsPage, the fiat value beside as on AddressDetailsPage).
- TestAmountText: the new control M3AmountText — one line at the full size, the amount fitted down to its 100 % size,
  the unit below, the digits wrapped — and that its font never goes below the 100 % size.
- TestAmountTextAt100: at 100 % M3AmountText draws the amount and the unit exactly as a RowLayout of the two texts (the
  reference, built in the same scene) — the rows that took it look as before (brief acceptance 1).

Linter (reads product sources as text): TestAmountBlocksOfPages — the same check on the amount blocks of the pages
(InvoicePage, ConfirmTxDialog with its "Extra fee", the fee row of M3FeePicker, HomeTab's balance and its parts,
BalanceDetailsPage with its "Can send" / "Can receive", SwapDialog, ChannelDetailsPage): the pages need the whole app, so their blocks are cut out of the
product files to build the scene; the emulator run of the report is the behaviour evidence for the pages.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

AMOUNTS = (('100000000.123', 'sat'), ('1.50000000', 'BTC'))
FIAT = '1 234 567.89'
SCALES = ((200, 1.0), (200, 1.3), (200, 2.0))

_SCRIPT = r'''
import json, os, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont, QFontDatabase
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtQuick import QQuickWindow  # (the created window is a QQuickWindow: grabWindow)
from PyQt6.QtGui import QColor

args = json.loads(sys.argv[2])

class Dummy(QObject):  # the themes import org.electrum
    pass

class Config(QObject):
    baseUnitChanged = pyqtSignal()
    thousandsSeparatorChanged = pyqtSignal()
    m3TextScaleChanged = pyqtSignal()
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'
    @pyqtProperty(str, constant=True)
    def baseUnit(self): return args['unit']
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def formatSats(self, v, with_unit=True): return args['amount']
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def formatMilliSats(self, v, with_unit=True): return args['amount']
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self): return args['setting']

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['system']
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

class Fx(QObject):
    quotesUpdated = pyqtSignal()
    enabledUpdated = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def enabled(self): return True
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return args['fiat']
    @pyqtSlot('QVariant', int, result=str)
    def fiatValueHistoric(self, v, t): return args['fiat']
    @pyqtSlot(int, result=bool)
    def isRecent(self, t): return True

class Wallet(QObject):  # what the Lightning rows read of Daemon.currentWallet
    @pyqtProperty('QVariantMap', constant=True)
    def lightningCanSend(self): return AMOUNT
    @pyqtProperty('QVariantMap', constant=True)
    def lightningCanReceive(self): return AMOUNT

class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._fx = Fx()
        self._wallet = Wallet()
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._wallet

AMOUNT = {'satsInt': 150000000, 'msatsInt': 0, 'isEmpty': False, 'isMax': False}
ROLES = dict(amount=AMOUNT, balance=AMOUNT, capacity=AMOUNT, value=AMOUNT, local_capacity=AMOUNT,
             remote_capacity=AMOUNT, can_send=AMOUNT, can_receive=AMOUNT, held=False, label='Coffee with a friend',
             outpoint='ab' * 32 + ':1', short_id='123x4x1', addridx=1, numtx=3, type='receive',
             address='bcrt1qw508d6qejxtdg4y5r3zarvary0c5xw7kygt080', is_backup=False, is_imported=False,
             is_trampoline=False, node_alias='Alice', node_id='02' + 'ab' * 32, receive_frozen=False,
             send_frozen=False, short_cid='123x4x1', state='OPEN', state_code=3, is_lightning=False, key='k1',
             message='Coffee with a friend', onchain_fallback=False, status=0, status_str='Unpaid', lightning=False,
             date='2026-11-20 12:34', timestamp=0, confirmations=10, section='older', complete=True)

def _role(value):
    return pyqtProperty('QVariantMap' if isinstance(value, dict) else type(value), lambda self: value, constant=True)

Row = type('Row', (QObject,), {name: _role(value) for name, value in ROLES.items()})

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))  # as on Android
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
m3dir = sys.argv[1]
for f in ('PTMono-Regular.ttf', 'PTMono-Bold.ttf'):
    QFontDatabase.addApplicationFont(os.path.join(os.path.dirname(os.path.dirname(m3dir)), 'fonts', f))
engine = QQmlEngine()
ctx = engine.rootContext()
config, appcontroller, daemon, row = Config(), AppController(), Daemon(), Row()
ctx.setContextProperty('Config', config)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('model', row)
ctx.setContextProperty('FixedFont', 'PT Mono')

qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(sys.argv[3], encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)
t0 = time.monotonic()
while time.monotonic() - t0 < 0.4:
    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
    time.sleep(0.005)
out = json.loads(w.measure())
if args.get('ink'):
    # the ink of the window (white background): per run of inked columns, its x range and its lowest inked row
    img = w.grabWindow()
    runs, cur = [], None
    for x in range(img.width()):
        ys = [y for y in range(img.height()) if QColor(img.pixel(x, y)).lightness() < 200]
        if ys and cur and x - cur[1] <= 6:
            cur = [cur[0], x, max(cur[2], max(ys))]
        elif ys:
            if cur:
                runs.append(cur)
            cur = [x, x, max(ys)]
    if cur:
        runs.append(cur)
    out['ink'] = runs
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

# the measure, shared by the scenes: for every visible text under a control, its painted box in window coordinates,
# the window rectangle cut by every clipping parent, its item width, elided or not
_MEASURE = r'''
    function texts(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.text !== undefined && item.font !== undefined && item.contentWidth !== undefined && item.text !== '')
            acc.push(item)
        var kids = item.children
        for (var i = 0; i < kids.length; i++)
            texts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            texts(item.contentItem, acc)
        return acc
    }
    function boxes(control) {
        var list = texts(control, [])
        var r = []
        for (var i = 0; i < list.length; i++) {
            var t = list[i]
            var p = t.mapToItem(app.contentItem, 0, 0)
            var inner = t.width - t.leftPadding - t.rightPadding
            var cw = t.contentWidth
            var x = p.x + t.leftPadding + (t.horizontalAlignment === Text.AlignHCenter ? (inner - cw) / 2
                    : t.horizontalAlignment === Text.AlignRight ? inner - cw : 0)
            var v = [0, app.width]
            for (var q = t.parent; q && q !== app.contentItem; q = q.parent) {
                if (q.clip) {
                    var a = q.mapToItem(app.contentItem, 0, 0)
                    v = [Math.max(v[0], a.x), Math.min(v[1], a.x + q.width)]
                }
            }
            r.push({ text: t.text, x: x, w: cw, inner: inner, clip: v, truncated: t.truncated,
                     pixelSize: t.fontInfo.pixelSize })
        }
        return r
    }
'''

_SCENE_ROWS = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 16000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    readonly property var amt: ({ satsInt: 150000000, msatsInt: 0, isEmpty: false, isMax: false })
    readonly property var io: ({ value: amt, short_id: '123x4x1:0', address: 'bcrt1qw508d6qejxtdg4y5r3zarvary0c5xw7kygt080',
                                 is_mine: false, is_change: false, is_accounting: false, is_swap: false,
                                 is_billing: false, is_reserve: false, prevout_txid: '' })
    Column {
        width: parent.width
        M3AddressDelegate { id: address; width: parent.width }
        M3CoinDelegate { id: coin; width: parent.width }
        M3InvoiceDelegate { id: invoice; width: parent.width }
        M3ChannelDelegate { id: channel; width: parent.width }
        M3HistoryDelegate { id: history; width: parent.width }
        ColumnLayout { width: parent.width; M3TxInput { id: txInput; model: app.io; idx: 0 } }
        ColumnLayout { width: parent.width; M3TxOutput { id: txOutput; model: app.io; idx: 0 } }
        ColumnLayout { width: parent.width; TxAmountRow { id: txAmountRow; label: 'Transaction fee'; amount: app.amt } }
        // a centered hero, as TxDetailsPage / LightningPaymentPage (content column 360 - 2 x 16)
        ColumnLayout {
            id: hero
            x: 16; width: 328
            M3Amount { Layout.alignment: Qt.AlignHCenter; amount: app.amt; role: 'headlineSmall'; unitRole: 'titleMedium' }
        }
        // the fiat value beside, as AddressDetailsPage (16 on each side)
        ColumnLayout {
            id: beside
            x: 16; width: 328
            M3Amount { amount: app.amt; fiatBelow: false }
        }
    }
''' + _MEASURE + r'''
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, controls: {
            address: boxes(address), coin: boxes(coin), invoice: boxes(invoice), channel: boxes(channel),
            history: boxes(history), txInput: boxes(txInput), txOutput: boxes(txOutput),
            txAmountRow: boxes(txAmountRow), hero: boxes(hero), beside: boxes(beside) } })
    }
}
'''

_SCENE_AMOUNT_TEXT = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 3000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    Column {
        x: 16
        width: 328
        spacing: 8
        // the hero of a page: amountHero in the fixed font, fitted down to titleLarge at 100 % (22), centered
        M3AmountText {
            id: hero; width: parent.width; amountText: Config.formatSats(0); role: 'amountHero'; unitRole: 'titleLarge'
            fontFamily: FixedFont; spacing: m3.space8; fit: true; horizontalAlignment: Qt.AlignHCenter
            minimumPixelSize: Math.min(m3.textStyle('amountHero').size, m3.typeScale['titleLarge'].size)
        }
        // a row's amount: bodyLarge, fitted down to its 100 % size (16)
        M3AmountText { id: rowAmount; width: parent.width; amountText: Config.formatSats(0); fit: true }
        // 250 and 160 wide places, not fitted: the unit goes below, then the digits wrap
        M3AmountText { id: medium; width: 250; amountText: Config.formatSats(0); role: 'titleMedium' }
        M3AmountText { id: narrow; width: 160; amountText: Config.formatSats(0); role: 'titleMedium' }
    }
''' + _MEASURE + r'''
    function one(item) {
        return { boxes: boxes(item), unitBelow: item.unitBelow, wraps: item.wraps,
                 amountPixelSize: item.amountItem.fontInfo.pixelSize, width: item.width }
    }
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, hero: one(hero), rowAmount: one(rowAmount),
                                medium: one(medium), narrow: one(narrow) })
    }
}
'''


def run_scene(qml, setting, system, amount, unit, ink=False):
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(qml)
        scene.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': setting, 'system': system, 'amount': amount, 'unit': unit, 'fiat': FIAT, 'ink': ink}
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, json.dumps(args), scene.name],
                              capture_output=True, text=True, env=env, timeout=180)
    finally:
        os.unlink(scene.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


_RUNS = {}


def scene(name, qml, setting, system, amount, unit, ink=False):
    key = (name, setting, system, amount, unit, ink)
    if key not in _RUNS:
        _RUNS[key] = run_scene(qml, setting, system, amount, unit, ink)
    return _RUNS[key]


class _WholeTexts(unittest.TestCase):

    def assert_whole(self, where, boxes, expected):
        """the texts of `expected` (a list, in any order) are shown, each whole: not elided, inside the window
        (0..360) and every clipping parent, not wider than its own item"""
        shown = [b for b in boxes if b['text'] in expected]
        self.assertEqual(sorted(b['text'] for b in shown), sorted(expected), where)
        for b in shown:
            self.assertFalse(b['truncated'], (where, b))
            self.assertGreaterEqual(b['x'], max(0, b['clip'][0]) - 0.5, (where, b))
            self.assertLessEqual(b['x'] + b['w'], min(360, b['clip'][1]) + 0.5, (where, b))
            self.assertLessEqual(b['w'], b['inner'] + 0.5, (where, b))


class TestAmountRows(_WholeTexts):

    def test_every_amount_of_a_row_is_whole(self):
        for amount, unit in AMOUNTS:
            fiat = FIAT + ' EUR'
            expected = {
                'address': [amount + ' ' + unit],
                'coin': [amount + ' ' + unit],
                'invoice': [amount, unit, FIAT, 'EUR'],
                'channel': [amount, unit],
                'history': ['+' + amount, fiat],
                'txInput': [amount, unit],
                'txOutput': [amount, unit],
                'txAmountRow': [amount, unit, fiat],
                'hero': [amount, unit, fiat],
                'beside': [amount, unit, fiat],
            }
            for setting, phone in SCALES:
                controls = scene('rows', _SCENE_ROWS, setting, phone, amount, unit)['controls']
                self.assertEqual(sorted(controls), sorted(expected))
                for name, texts in expected.items():
                    with self.subTest(amount=amount, setting=setting, phone=phone, control=name):
                        self.assert_whole((name, setting, phone), controls[name], texts)


class TestAmountText(_WholeTexts):

    def test_the_amount_and_its_unit_are_whole(self):
        for amount, unit in AMOUNTS:
            for setting, phone in ((100, 1.0),) + SCALES:
                out = scene('text', _SCENE_AMOUNT_TEXT, setting, phone, amount, unit)
                for name in ('hero', 'rowAmount', 'medium', 'narrow'):
                    with self.subTest(amount=amount, setting=setting, phone=phone, control=name):
                        self.assert_whole((name, setting, phone), out[name]['boxes'], [amount, unit])

    def test_the_lines_it_takes(self):
        # '100000000.123 sat'. The hero in 328 px (amountHero in PT Mono, 0.6 em a digit, letter spacing -0.5 x scale):
        # even at x4 (the unit 'sat' in 88 px Roboto, about 121 px) the amount fits beside it at the 22 px lower limit
        # (13 x 13.2 - 13 x 2 = 146, + 8 + 121 < 328): the unit stays beside, nothing wraps.
        # titleMedium, not fitted (Roboto Medium: a digit 0.56 em, '.' 0.28 em, 'sat' about 1.4 em, spacing 0.15 x
        # scale): at 100 % (16 px) the amount is about 114 px, + 4 + 'sat' 23 — one line in 250 and in 160; at x2
        # (32 px) about 229 + 4 + 46 > 250: the unit below in 250 (229 fits), and in 160 the digits wrap too; at x2.6
        # (42 px) about 300 > 250: wrapped in both; at x4 too
        expected = {(100, 1.0): ((False, False), (False, False)), (200, 1.0): ((True, False), (True, True)),
                    (200, 1.3): ((True, True), (True, True)), (200, 2.0): ((True, True), (True, True))}
        for (setting, phone), (medium, narrow) in expected.items():
            with self.subTest(setting=setting, phone=phone):
                out = scene('text', _SCENE_AMOUNT_TEXT, setting, phone, '100000000.123', 'sat')
                self.assertEqual((out['hero']['unitBelow'], out['hero']['wraps']), (False, False))
                self.assertEqual((out['medium']['unitBelow'], out['medium']['wraps']), medium)
                self.assertEqual((out['narrow']['unitBelow'], out['narrow']['wraps']), narrow)

    def test_a_fitted_amount_is_never_below_its_100_size(self):
        # the hero never below titleLarge at 100 % (22), a row's amount never below bodyLarge at 100 % (16)
        for setting, phone in ((100, 1.0),) + SCALES:
            with self.subTest(setting=setting, phone=phone):
                out = scene('text', _SCENE_AMOUNT_TEXT, setting, phone, '100000000.123', 'sat')
                self.assertGreaterEqual(out['hero']['amountPixelSize'], 22)
                self.assertGreaterEqual(out['rowAmount']['amountPixelSize'], 16)


_SCENE_AT_100 = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 400
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    // the reference: the two texts in a RowLayout, as the rows had them before M3AmountText (a second implementation)
    Column {
        width: parent.width
        spacing: 8
        RowLayout {
            id: refRow
            spacing: m3.space8
            M3Text { id: refAmount; role: 'titleMedium'; font.family: FixedFont; text: Config.formatSats(0) }
            M3Text { id: refUnit; role: 'bodyMedium'; color: m3.surfaceVariantOn; text: Config.baseUnit }
        }
        M3AmountText {
            id: amountText
            horizontalAlignment: Qt.AlignRight
            fit: true
            role: 'titleMedium'
            fontFamily: FixedFont
            unitRole: 'bodyMedium'
            spacing: m3.space8
            amountText: Config.formatSats(0)
        }
    }
    function geometry(amount, unit, origin) {
        var a = amount.mapToItem(origin, 0, 0), u = unit.mapToItem(origin, 0, 0)
        function painted(t, p) {
            var inner = t.width - t.leftPadding - t.rightPadding
            return p.x + t.leftPadding + (t.horizontalAlignment === Text.AlignHCenter ? (inner - t.contentWidth) / 2
                   : t.horizontalAlignment === Text.AlignRight ? inner - t.contentWidth : 0)
        }
        return { amount: [painted(amount, a), a.y, amount.contentWidth, amount.fontInfo.pixelSize],
                 unit: [painted(unit, u), u.y, unit.contentWidth, unit.fontInfo.pixelSize],
                 width: origin.implicitWidth, height: origin.implicitHeight }
    }
    function measure() {
        return JSON.stringify({ reference: geometry(refAmount, refUnit, refRow),
                                control: geometry(amountText.amountItem, amountText.unitItem, amountText) })
    }
}
"""


class TestAmountTextAt100(unittest.TestCase):
    """At 100 % (and on one line) M3AmountText draws the amount and the unit exactly where a RowLayout of the two texts
    draws them — the rows and controls that took it look as before (brief acceptance 1). The reference is that
    RowLayout, built in the same scene (a second implementation)."""

    def test_it_draws_as_a_row_of_the_two_texts(self):
        for amount, unit in AMOUNTS + (('0.00150000', 'BTC'),):
            with self.subTest(amount=amount):
                out = scene('at100', _SCENE_AT_100, 100, 1.0, amount, unit)
                self.assertEqual(out['control'], out['reference'])


# --- linter: the amount blocks of the pages, cut out of the product files -------------------------------------------

def _block_from(src, start):
    depth = 0
    for j in range(src.index('{', start), len(src)):
        depth += {'{': 1, '}': -1}.get(src[j], 0)
        if depth == 0:
            return src[start:j + 1]
    raise ValueError('unbalanced braces')


def _component(path, name):
    src = open(os.path.join(M3, path), encoding='utf-8').read()
    return _block_from(src, re.search(r'^\s*component\s+' + name + r'\s*:', src, re.M).start())


def _enclosing(path, typ, marker):
    """the `typ {` block of `path` that holds the line `marker` ('' when the file has no such line)"""
    src = open(os.path.join(M3, path), encoding='utf-8').read()
    if marker not in src:
        return ''
    start = src.rfind(typ + ' {', 0, src.index(marker))
    if start < 0:
        return ''
    block = _block_from(src, src.rfind('\n', 0, start) + 1)
    return block if marker in block else ''   # (the nearest `typ {` above the line may be a block that ended before it)


def _pages_scene():
    blocks = '\n'.join([
        _component('HomeTab.qml', 'HomeFitAmount'), _component('HomeTab.qml', 'HomeBalancePart'),
        _component('SwapDialog.qml', 'SwapRow'), _component('BalanceDetailsPage.qml', 'BalanceRow'),
        _component('ChannelDetailsPage.qml', 'ChannelAmountRow')])
    invoice = (_enclosing('InvoicePage.qml', 'Item', 'id: amountRow')
               + '\n' + _enclosing('InvoicePage.qml', 'M3Text', 'id: fiatValue').replace('id: fiatValue', 'id: invoiceFiat'))
    confirm = '\n'.join(b for b in (
        _enclosing('ConfirmTxDialog.qml', 'Row', 'id: btcValue'), _enclosing('ConfirmTxDialog.qml', 'M3AmountText', 'id: btcLines'),
        _enclosing('ConfirmTxDialog.qml', 'Row', 'id: fiatValue'), _enclosing('ConfirmTxDialog.qml', 'M3AmountText', 'id: fiatLines')) if b)
    extra_fee = (_enclosing('ConfirmTxDialog.qml', 'M3Text', "text: qsTranslate('ConfirmTxDialog', 'Extra fee')")
                 + '\n' + _enclosing('ConfirmTxDialog.qml', 'M3Amount', 'amount: finalizer.extraFee'))
    fee_row = _enclosing('controls/M3FeePicker.qml', 'GridLayout', 'id: feeRow') \
        or _enclosing('controls/M3FeePicker.qml', 'RowLayout', 'text: root.feeLabel')
    can_send = (_enclosing('BalanceDetailsPage.qml', 'GridLayout', 'id: sendRow')
                or _enclosing('BalanceDetailsPage.qml', 'RowLayout', 'id: sendRow'))
    can_receive = (_enclosing('BalanceDetailsPage.qml', 'GridLayout', 'id: receiveRow')
                   or _enclosing('BalanceDetailsPage.qml', 'RowLayout', 'id: receiveRow'))
    home = (_enclosing('HomeTab.qml', 'HomeFitAmount', "amountRole: 'amountHero'")
            + '\n' + _enclosing('HomeTab.qml', 'M3Text', 'text: root.formattedTotalBalanceFiat'))
    return r'''
ApplicationWindow {
    id: app
    width: 360
    height: 16000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    readonly property var amt: ({ satsInt: 150000000, msatsInt: 0, isEmpty: false, isMax: false })
    // what the blocks read from their pages (360 dp: content column 328)
    QtObject {
        id: root
        property bool _showBalance: true
        property string formattedTotalBalance: Config.formatSats(app.amt)
        property string formattedTotalBalanceFiat: Daemon.fx.fiatValue(app.amt, false)
        property bool _amountValid: true
        property bool _isLightning: false
        property var invoice: ({ amount: app.amt })
        property bool showTxInfo: true
        property var finalizer: ({ valid: true, fee: app.amt })
        property string feeLabel: 'Mining fee'
    }
    QtObject { id: finalizer; property var extraFee: ({ isEmpty: false, satsInt: 1000, msatsInt: 0 }) }
    Item { id: feepicker; width: 328 }
    Item { id: content; width: 328 }
    Item { id: rootLayout; width: 328 }
''' + blocks + r'''
    Column {
        width: parent.width
        ColumnLayout { id: invoicePage; x: 16; width: 328; spacing: 0
''' + invoice + r'''
        }
        ColumnLayout { id: confirmTx; x: 16; width: 328; spacing: m3.space4
''' + confirm + r'''
        }
        GridLayout { id: extraFee; x: 16; width: 328; columns: 2; columnSpacing: m3.space8; rowSpacing: m3.space8
''' + extra_fee + r'''
        }
        ColumnLayout { id: feeRowBlock; x: 16; width: 328
''' + fee_row + r'''
        }
        // HomeTab: the balance card's content (328 - 2 x 24) and its two parts
        ColumnLayout { id: home; x: 40; width: 280; spacing: m3.space4
''' + home + r'''
        }
        GridLayout { id: homeParts; x: 40; width: 280; columns: 2; rowSpacing: m3.space8; columnSpacing: m3.space8
            HomeBalancePart { Layout.fillWidth: true; Layout.preferredWidth: 1; title: 'On-chain'; amountText: Config.formatSats(app.amt) }
            HomeBalancePart { Layout.fillWidth: true; Layout.preferredWidth: 1; title: 'Lightning'; amountText: Config.formatSats(app.amt) }
        }
        ColumnLayout { width: parent.width; BalanceRow { id: balanceRow; label: 'On-chain'; amount: app.amt; swatch: 'blue' } }
        // BalanceDetailsPage "Can send" / "Can receive" (their rows are anchored in a 360 wide item)
        Item { id: canSend; width: parent.width; height: 120
''' + can_send + r'''
        }
        Item { id: canReceive; width: parent.width; height: 120
''' + can_receive + r'''
        }
        ColumnLayout { width: parent.width; SwapRow { id: swapRow; label: 'You send'; value: Config.formatSats(app.amt) } }
        ColumnLayout { width: parent.width; ChannelAmountRow { id: channelRow; label: 'Capacity'; amount: app.amt } }
    }
    Component.onCompleted: {
        var amount = Config.formatSats(app.amt, false), fiat = Daemon.fx.fiatValue(app.amt, false)
        try { btcRow.amountText = amount; fiatRow.amountText = fiat }       // this tree
        catch (e) { btcValue.text = amount; fiatValue.text = fiat }         // the base tip of the track
        invoiceFiat.value = fiat
    }
''' + _MEASURE + r'''
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, controls: {
            invoicePage: boxes(invoicePage), confirmTx: boxes(confirmTx), extraFee: boxes(extraFee),
            feeRow: boxes(feeRowBlock), home: boxes(home), homeParts: boxes(homeParts), balanceRow: boxes(balanceRow),
            swapRow: boxes(swapRow), channelRow: boxes(channelRow), canSend: boxes(canSend),
            canReceive: boxes(canReceive) } })
    }
}
'''


def _invoice_hero_scene():
    return r'''
ApplicationWindow {
    id: app
    width: 360
    height: 400
    visible: true
    color: 'white'
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    readonly property var amt: ({ satsInt: 150000000, msatsInt: 0, isEmpty: false, isMax: false })
    QtObject { id: root; property bool _amountValid: true; property bool _isLightning: false; property var invoice: ({ amount: app.amt }) }
    Item { id: content; width: 328 }
    ColumnLayout {
        x: 16
        y: 100
        width: 328
        spacing: 0
''' + _enclosing('InvoicePage.qml', 'Item', 'id: amountRow') + r'''
    }
    function measure() { return JSON.stringify({ textScale: m3.textScale }) }
}
'''


class TestInvoiceHeroBaseline(unittest.TestCase):
    """linter: the amount block of InvoicePage, cut out of the product file as text, drawn on a white window; the ink
    of the digits and of the unit is read from the grabbed image."""

    def test_the_unit_stands_on_the_baseline_of_the_digits(self):
        """linter"""
        # digits and 'sat' / 'BTC' have no descenders: on one baseline their ink ends on the same row (within 3 px,
        # the rounding of two fonts). Before this round, at x2.6 a fitted amount kept the line of its full size and the
        # unit stood high above the digits (the emulator: 113 physical px)
        qml = _invoice_hero_scene()
        for amount, unit in (('150000000', 'sat'), ('1.50000000', 'BTC')):
            for setting, phone in ((100, 1.0), (200, 1.0), (200, 1.3)):
                with self.subTest(amount=amount, setting=setting, phone=phone):
                    runs = scene('hero-ink', qml, setting, phone, amount, unit, ink=True)['ink']
                    self.assertGreaterEqual(len(runs), 2)
                    digits = max(r[2] for r in runs[:-1])
                    self.assertLessEqual(abs(runs[-1][2] - digits), 3, runs)


class TestAmountBlocksOfPages(_WholeTexts):
    """linter: the scene is built from the amount blocks of the pages, cut out of the product files as text (the pages
    need the whole app); not behaviour coverage — the emulator run of the report is."""

    def test_every_amount_of_a_page_is_whole(self):
        """linter"""
        qml = _pages_scene()
        for amount, unit in AMOUNTS:
            fiat = FIAT + ' EUR'
            expected = {
                'invoicePage': [amount, unit, fiat],
                'confirmTx': [amount, unit, FIAT, 'EUR'],
                'extraFee': [amount, unit, fiat],
                'feeRow': [amount, unit, fiat],
                'home': [amount, unit, fiat],
                'homeParts': [amount, unit, amount, unit],
                'balanceRow': [amount, unit, fiat],
                'swapRow': [amount, unit],
                'channelRow': [amount, unit, fiat],
                'canSend': [amount, unit, fiat],
                'canReceive': [amount, unit, fiat],
            }
            for setting, phone in SCALES:
                controls = scene('pages', qml, setting, phone, amount, unit)['controls']
                for name, texts in expected.items():
                    with self.subTest(amount=amount, setting=setting, phone=phone, block=name):
                        self.assert_whole((name, setting, phone), controls[name], texts)


if __name__ == '__main__':
    unittest.main()
