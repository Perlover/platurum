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
- Round 2: TestAmountBreaks (R-1: a wrapped amount breaks only between groups of digits or before its unit / currency
  code; the currency code of a fiat value goes below whole), TestDigitsNotSmallerThanTheUnit (R-2 in the shared
  control: the digits are never drawn smaller than their unit), TestRowIdentifierKeepsItsPlace (reviewer B: the row's
  identifier keeps half the row or is whole beside an amount).

Linter (reads product sources as text): TestAmountBlocksOfPages — the same check on the amount blocks of the pages
(InvoicePage, ConfirmTxDialog with its "Extra fee", the fee row of M3FeePicker, HomeTab's balance and its parts,
BalanceDetailsPage with its "Can send" / "Can receive", SwapDialog, ChannelDetailsPage): the pages need the whole app, so their blocks are cut out of the
product files to build the scene; the emulator run of the report is the behaviour evidence for the pages. On the same
scene: TestInvoiceHeroBaseline, and round 2's TestPageAmountBreaks (R-1), TestHeroDigitsOfPages (R-2: the main amount of
InvoicePage / ConfirmTxDialog) and TestInvoiceHeroFallback (R-3: InvoicePage's fallback, inside the column).
The connection after the track translations: TestInvoiceAmountLabel (the label above InvoicePage's amount wraps inside
the column instead of running past both edges; at 100 % it stands where it stood) — its own scene, the label cut out
of the product file as text.
Fix round 3 (reviewer A, N-1), linter as well: TestHomeBalanceDigits (the balance on HomeTab, on the pages scene: the
digits not smaller than at 100 % nor than their unit) and TestHomeBalanceAt100 (at 100 % HomeFitAmount, cut out of the
product file, draws as the component before the round, kept in this file as the reference), TestHomeBalanceHidden
(hidden while offline, the balance settles — no endless relayout — and shown later draws as one shown from the start).
Track sats-display (BR-31), at the end of the file: the bold amounts whole and wrapped between groups (rows, pages,
M3AmountText), the balance bold at x3 and, fix round 1 (linter), at 100 % over widths (TestHomeBalanceBoldAt100).
"""
import json
import math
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
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QRegularExpression, pyqtProperty, pyqtSignal, pyqtSlot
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
    # what M3AmountField reads (fix round 3): the amount regexes, the conversions
    @pyqtProperty('QRegularExpression', constant=True)
    def btcAmountRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtProperty('QRegularExpression', constant=True)
    def btcAmountRegexMsat(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    # BR-618 (track amount-btc): the field's validator in sat and its question «a typed fraction in sat?» (the rule,
    # written by hand for these scenes: the unit sat and a point in the text); the parse in a unit as the one above
    @pyqtProperty('QRegularExpression', constant=True)
    def satFieldRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtSlot(str, result=bool)
    def typedFractionIsBtc(self, t): return args['unit'] == 'sat' and '.' in t
    # (fix round 2: «a typed text that is no amount?» — a leading zero before a digit in sat, by hand)
    @pyqtSlot(str, result=bool)
    def typedTextIsNoAmount(self, t): return args['unit'] == 'sat' and len(t) > 1 and t[0] == '0' and t[1].isdigit()
    @pyqtSlot(str, result='QVariantMap')
    @pyqtSlot(str, str, result='QVariantMap')
    def unitsToSats(self, t, unit=None): return AMOUNT
    @pyqtSlot('QVariant', result=str)
    def satsToUnits(self, v): return args['amount']

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['system']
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
    # BR-357: the rows and M3Amount show the fiat value only with a known rate — here always known
    @pyqtProperty(bool, constant=True)
    def rateKnown(self): return True
    @pyqtSlot(int, result=bool)
    def historicRateKnown(self, t): return True
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return args.get('ccy', 'EUR')
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return args['fiat']
    @pyqtSlot('QVariant', int, result=str)
    def fiatValueHistoric(self, v, t): return args['fiat']
    @pyqtSlot(int, result=bool)
    def isRecent(self, t): return True
    @pyqtProperty('QRegularExpression', constant=True)
    def fiatAmountRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtSlot(str, result='QVariantMap')
    def satoshiValue(self, t): return AMOUNT

class Wallet(QObject):  # what the Lightning rows read of Daemon.currentWallet
    @pyqtProperty('QVariantMap', constant=True)
    def lightningCanSend(self): return AMOUNT
    @pyqtProperty('QVariantMap', constant=True)
    def lightningCanReceive(self): return AMOUNT
    # BR-540 (receive-parts-ui): the rows show M; = X (one channel, no «≈») unless the run asks for M above X (`approx`:
    # one sat more — the stub formats every amount as the run's literal, so the shown digits are the same)
    @pyqtProperty('QVariantMap', constant=True)
    def lightningCanReceiveParts(self): return AMOUNT_MORE if args.get('approx') else AMOUNT

class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._fx = Fx()
        self._wallet = Wallet()
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._wallet

# (the sign of the amount the run shows: a history row marks an incoming amount with '+' by satsInt > 0 — a negative
# literal with a positive satsInt would be shown '+-…', a state the app never reaches; review A, fix round 1 of BR-31)
AMOUNT_MORE = {'satsInt': 150000001, 'msatsInt': 0, 'isEmpty': False, 'isMax': False}
AMOUNT = {'satsInt': -150000000 if args['amount'].startswith('-') else 150000000, 'msatsInt': 0, 'isEmpty': False,
          'isMax': False}
ROLES = dict(amount=AMOUNT, balance=AMOUNT, capacity=AMOUNT, value=AMOUNT, local_capacity=AMOUNT,
             remote_capacity=AMOUNT, can_send=AMOUNT, can_receive=AMOUNT, held=False, label='Coffee with a friend',
             outpoint='ab' * 32 + ':1', short_id='123x4x1', addridx=1, numtx=3, type='receive',
             address='bcrt1qw508d6qejxtdg4y5r3zarvary0c5xw7kygt080', is_backup=False, is_imported=False,
             is_trampoline=False, node_alias='Alice', node_id='02' + 'ab' * 32, receive_frozen=False,
             send_frozen=False, short_cid='123x4x1', state='OPEN', state_code=3, state_text='Open', is_lightning=False,
             key='k1',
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
# the window rectangle cut by every clipping parent, its item width, elided or not. A Text.StyledText (an amount in sat /
# BTC, BR-31: the whole bitcoins in <b>) is reported by its characters as shown (`text`, tags dropped, entities read)
# and its markup (`markup`); a plain text's `markup` is its text
_MEASURE = r'''
    function plainOf(t) {
        if (t.textFormat !== Text.StyledText)
            return t.text
        return t.text.replace(/<[^>]*>/g, '').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')
    }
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
            r.push({ text: plainOf(t), markup: t.text, styled: t.textFormat === Text.StyledText, weight: t.font.weight,
                     x: x, y: p.y, h: t.height, w: cw, inner: inner, clip: v, truncated: t.truncated,
                     pixelSize: t.fontInfo.pixelSize, lines: t.lineCount, split: null, cuts: [] })
            if (t.lineCount > 1) {
                r[r.length - 1].split = splitOf(t)
                r[r.length - 1].cuts = cutsOf(t, r[r.length - 1].split)
            }
        }
        return r
    }
    // the lines of a wrapped text as laid out: a TextEdit with the text's font, width and wrap mode (a styled text as
    // rich text: its bold part as wide as drawn); per character its line (a character on a lower line than the one
    // before it starts a line)
    TextEdit { id: splitProbe; visible: false; readOnly: true; textFormat: TextEdit.PlainText }
    function splitOf(t) {
        var plain = plainOf(t)
        splitProbe.font = t.font
        splitProbe.width = t.width - t.leftPadding - t.rightPadding
        splitProbe.wrapMode = t.wrapMode === Text.WrapAnywhere ? TextEdit.WrapAnywhere
            : t.wrapMode === Text.WordWrap ? TextEdit.WordWrap : t.wrapMode === Text.NoWrap ? TextEdit.NoWrap : TextEdit.Wrap
        splitProbe.textFormat = t.textFormat === Text.StyledText ? TextEdit.RichText : TextEdit.PlainText
        splitProbe.text = t.text
        var lines = [], cur = '', lastY = null
        for (var i = 0; i < plain.length; i++) {
            var y = splitProbe.positionToRectangle(i).y
            if (lastY !== null && y > lastY + 0.5) {
                lines.push(cur)
                cur = ''
            }
            lastY = y
            cur += plain[i]
        }
        lines.push(cur)
        splitProbe.textFormat = TextEdit.PlainText
        return lines
    }
    // a line of a wrapped text that does not end at a space cuts a group: the group (the characters between the spaces
    // around the cut) and its width on one line at the text's font
    function cutsOf(t, lines) {
        var cuts = [], at = 0
        var plain = plainOf(t)
        for (var k = 0; k + 1 < lines.length; k++) {
            at += lines[k].length
            if (lines[k].endsWith(' '))
                continue
            var a = plain.lastIndexOf(' ', at - 1) + 1, b = plain.indexOf(' ', at)
            var group = plain.substring(a, b < 0 ? plain.length : b)
            splitProbe.wrapMode = TextEdit.NoWrap
            // (the first group of a styled amount whose markup starts with a bold part: measured bold)
            var bold = t.textFormat === Text.StyledText && a === 0 && t.text.indexOf('<b>') >= 0
            splitProbe.textFormat = bold ? TextEdit.RichText : TextEdit.PlainText
            splitProbe.text = bold ? t.text.substring(0, t.text.indexOf('</b>') + 4) : group
            cuts.push({ group: group, width: splitProbe.contentWidth })
            splitProbe.textFormat = TextEdit.PlainText
        }
        return cuts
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


def run_scene(qml, setting, system, amount, unit, ink=False, fiat=FIAT, ccy='EUR', timeout=180, approx=False):
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(qml)
        scene.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': setting, 'system': system, 'amount': amount, 'unit': unit, 'fiat': fiat, 'ccy': ccy, 'ink': ink,
                'approx': approx}
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, json.dumps(args), scene.name],
                              capture_output=True, text=True, env=env, timeout=timeout)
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


def scene(name, qml, setting, system, amount, unit, ink=False, fiat=FIAT, ccy='EUR', timeout=180, approx=False):
    key = (name, setting, system, amount, unit, ink, fiat, ccy, approx)
    if key not in _RUNS:
        _RUNS[key] = run_scene(qml, setting, system, amount, unit, ink, fiat, ccy, timeout, approx)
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


def _fiat_shown(boxes, value, code):
    """the fiat value of an M3Amount as shown: the one text 'value code' while it fits its place on one line, else the
    two texts 'value' and 'code' (the code below, as a unit — round 2, R-1); expected exactly, not guarded on"""
    return [value + ' ' + code] if any(b['text'] == value + ' ' + code for b in boxes) else [value, code]


class TestAmountRows(_WholeTexts):

    def test_every_amount_of_a_row_is_whole(self):
        for amount, unit in AMOUNTS:
            fiat = FIAT + ' EUR'
            for setting, phone in SCALES:
                controls = scene('rows', _SCENE_ROWS, setting, phone, amount, unit)['controls']
                expected = {
                    'address': [amount + ' ' + unit],
                    'coin': [amount + ' ' + unit],
                    'invoice': [amount, unit, FIAT, 'EUR'],
                    'channel': [amount, unit],
                    'history': ['+' + amount, fiat],
                    'txInput': [amount, unit],
                    'txOutput': [amount, unit],
                    'txAmountRow': [amount, unit] + _fiat_shown(controls['txAmountRow'], FIAT, 'EUR'),
                    'hero': [amount, unit] + _fiat_shown(controls['hero'], FIAT, 'EUR'),
                    'beside': [amount, unit] + _fiat_shown(controls['beside'], FIAT, 'EUR'),
                }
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
        # beside its unit the digits are not fitted below the unit's size (titleLarge: 22 px at 100 %, 44 at x2): at
        # 100 % they fit beside the unit at 22 px (13 x 13.2 - 13 x 0.5 = 165, + 8 + 'sat' < 328); at x2 at 44 px they
        # do not (13 x 26.4 - 13 = 330 > 328): the unit goes below, and alone the digits fit at the 22 px floor (165 <
        # 328): not wrapped; at x2.6 / x4 the unit is larger still — the same.
        # titleMedium, not fitted (Roboto Medium: a digit 0.56 em, '.' 0.28 em, 'sat' about 1.4 em, spacing 0.15 x
        # scale): at 100 % (16 px) the amount is about 114 px, + 4 + 'sat' 23 — one line in 250 and in 160; at x2
        # (32 px) about 229 + 4 + 46 > 250: the unit below in 250 (229 fits), and in 160 the digits wrap too; at x2.6
        # (42 px) about 300 > 250: wrapped in both; at x4 too
        expected = {(100, 1.0): ((False, False), (False, False)), (200, 1.0): ((True, False), (True, True)),
                    (200, 1.3): ((True, True), (True, True)), (200, 2.0): ((True, True), (True, True))}
        for (setting, phone), (medium, narrow) in expected.items():
            with self.subTest(setting=setting, phone=phone):
                out = scene('text', _SCENE_AMOUNT_TEXT, setting, phone, '100000000.123', 'sat')
                self.assertEqual((out['hero']['unitBelow'], out['hero']['wraps']), (setting * phone > 100, False))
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


# --- round 2 (R-1, R-2): where a wrapped amount breaks, and its digits against its unit ------------------------------

# the reviewer's amounts (review A, round 1): grouped digits, one long group, a grouped fraction; the fiat value grouped
# (as the pages format it) and plain (as M3Amount formats it: Daemon.fx.fiatValue(amount) without separators)
BREAK_RUNS = (('1 000 000', 'sat', '1 234 567.89'), ('1500000000', 'sat', '1 234 567.89'),
              ('0.001 500 001 23', 'BTC', '1 234 567.89'), ('1 000 000', 'sat', '1234567.89'))
CCY = 'USD'

_SCENE_WIDTHS = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 6000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    Column {
        x: 16
        spacing: 8
        // a row's amount (titleMedium in the fixed font, its unit bodyMedium), fitted down to its 100 % size, in the
        // widths a large text size can leave it, up to the whole content column
        Repeater {
            id: fitted
            model: [80, 110, 160, 250, 328]
            M3AmountText {
                required property int modelData
                width: modelData
                fit: true
                role: 'titleMedium'
                fontFamily: FixedFont
                unitRole: 'bodyMedium'
                spacing: m3.space8
                horizontalAlignment: Qt.AlignRight
                amountText: Config.formatSats(0)
            }
        }
        // a fiat value with its currency code as the unit, not fitted (as ConfirmTxDialog shows it), in the column
        M3AmountText {
            id: fiat
            width: 328
            role: 'bodyMedium'
            horizontalAlignment: Qt.AlignHCenter
            amountText: Daemon.fx.fiatValue(0)
            unitText: Daemon.fx.fiatCurrency
        }
    }
""" + _MEASURE + r"""
    function measure() {
        var out = { fiat: boxes(fiat) }
        for (var i = 0; i < fitted.count; i++)
            out['fitted' + fitted.itemAt(i).width] = boxes(fitted.itemAt(i))
        return JSON.stringify({ textScale: m3.textScale, controls: out })
    }
}
"""


class _Breaks(unittest.TestCase):

    def assert_breaks_between_groups(self, where, boxes, texts):
        """every text of `texts` laid out on more than one line breaks between two groups of digits or before a unit /
        currency code: every line but the last ends with a space — or cuts a group that alone is wider than the line
        at the size the text is drawn (no break could keep it whole). Returns how many of them are wrapped."""
        wrapped = 0
        for b in boxes:
            if b['text'] not in texts or b['lines'] < 2:
                continue
            wrapped += 1
            split = b['split']
            # the probe lays the text out as the text itself does: as many lines, the same characters
            self.assertEqual((len(split), ''.join(split)), (b['lines'], b['text']), (where, b))
            cut = [line for line in split[:-1] if not line.endswith(' ')]
            self.assertEqual(len(cut), len(b['cuts']), (where, b))
            for c in b['cuts']:
                self.assertGreater(c['width'], b['inner'] + 0.5, (where, split, c))
        return wrapped


def _break_texts(amount, unit, fiat, ccy):
    return {amount, unit, '+' + amount, amount + ' ' + unit, fiat, ccy, fiat + ' ' + ccy}


class TestAmountBreaks(_Breaks):
    """R-1: a wrapped amount breaks only between groups of digits or before its unit / currency code — at x2, x2.6 and
    x4 on 360 dp, in M3AmountText at the widths a large text size leaves it and in every row and control of the app
    that shows an amount (the rows scene above)."""

    def test_a_wrapped_amount_breaks_between_groups(self):
        for amount, unit, fiat in BREAK_RUNS:
            for setting, phone in SCALES:
                texts = _break_texts(amount, unit, fiat, CCY)
                widths = scene('widths', _SCENE_WIDTHS, setting, phone, amount, unit, fiat=fiat, ccy=CCY)['controls']
                rows = scene('rows', _SCENE_ROWS, setting, phone, amount, unit, fiat=fiat, ccy=CCY)['controls']
                for name, boxes in list(widths.items()) + list(rows.items()):
                    with self.subTest(amount=amount, fiat=fiat, setting=setting, phone=phone, control=name):
                        self.assert_breaks_between_groups((name, setting, phone), boxes, texts)

    def test_the_state_is_produced(self):
        # x4 (200 % x 2.0), M3AmountText fitted down to titleMedium at 100 % (16 px, PT Mono: a character 0.6 em =
        # 9.6 px, letter spacing 0.15 x 4 = 0.6 px): '0.001 500 001 23' is 16 x 10.2 = 163 px > 110 and > 80, and
        # '1 000 000' is 9 x 10.2 = 92 px > 80 — those amounts are wrapped there, the check above is not vacuous
        for amount, widths in (('0.001 500 001 23', ('fitted80', 'fitted110')), ('1 000 000', ('fitted80',))):
            out = scene('widths', _SCENE_WIDTHS, 200, 2.0, amount, 'BTC', fiat='1 234 567.89', ccy=CCY)['controls']
            for name in widths:
                with self.subTest(amount=amount, control=name):
                    lines = [b['lines'] for b in out[name] if b['text'] == amount]
                    self.assertEqual(len(lines), 1)
                    self.assertGreaterEqual(lines[0], 2)

    def test_the_currency_code_goes_below_whole(self):
        # the centered hero of TxDetails (M3Amount, its fiat value bodyMedium, x4 = 56 px Roboto) in the 328 px column:
        # '1 234 567.89 USD' on one line is wider than 328 (nine digits alone 9 x 0.56 em x 56 = 283 px, three
        # spaces, a point and 'USD' more than 45) — the value and its code are shown as two texts, the code below
        out = scene('rows', _SCENE_ROWS, 200, 2.0, '1 000 000', 'sat', fiat='1 234 567.89', ccy=CCY)['controls']['hero']
        value = [b for b in out if b['text'] == '1 234 567.89']
        code = [b for b in out if b['text'] == CCY]
        self.assertEqual((len(value), len(code)), (1, 1), out)
        self.assertGreater(code[0]['y'], value[0]['y'] + 0.5)


class TestDigitsNotSmallerThanTheUnit(unittest.TestCase):
    """R-2 (in the shared control): the digits of an amount are never drawn smaller than its unit — fitting the digits
    beside the unit stops at the unit's size, the unit goes below first (rows and controls of the rows scene, x2 / x2.6
    / x4; the font size each text is drawn at)."""

    PAIRS = {'invoice': (('A', 'U'), ('F', 'EUR')), 'channel': (('A', 'U'),), 'txInput': (('A', 'U'),),
             'txOutput': (('A', 'U'),), 'txAmountRow': (('A', 'U'),), 'hero': (('A', 'U'),), 'beside': (('A', 'U'),)}

    def test_the_digits_are_not_smaller_than_the_unit(self):
        for amount, unit in AMOUNTS:
            for setting, phone in SCALES:
                controls = scene('rows', _SCENE_ROWS, setting, phone, amount, unit)['controls']
                for name, pairs in self.PAIRS.items():
                    for digits, code in pairs:
                        d = {'A': amount, 'F': FIAT}[digits]
                        u = {'U': unit}.get(code, code)
                        with self.subTest(amount=amount, setting=setting, phone=phone, control=name, digits=d):
                            ds = [b['pixelSize'] for b in controls[name] if b['text'] == d]
                            us = [b['pixelSize'] for b in controls[name] if b['text'] == u]
                            self.assertEqual((len(ds), len(us)), (1, 1), controls[name])
                            self.assertGreaterEqual(ds[0], us[0])


class TestRowIdentifierKeepsItsPlace(unittest.TestCase):
    """Reviewer B, round 1: in a list row whose amount stays beside the row's identifier, the identifier keeps half the
    row or is shown whole (brief acceptance 3; the round-0 class «the amount took the row, its label kept a sliver»).
    Real delegates in the rows scene ('100000000.123' sat); 136 = half of the 272 px a list row leaves beside its 40 px
    avatar and the 16 px gap (360 - 2 x 16 - 40 - 16); the input / output rows, with no avatar, are held to the same 136
    (less than half of theirs)."""

    IDENTIFIER = {'coin': lambda t: t.startswith('abab'), 'invoice': lambda t: t == 'Coffee with a friend',
                  'channel': lambda t: t == 'Alice', 'txInput': lambda t: t == '123x4x1:0',
                  'txOutput': lambda t: t == '123x4x1:0'}

    def test_the_identifier_keeps_half_the_row_or_is_whole(self):
        for setting, phone in SCALES:
            controls = scene('rows', _SCENE_ROWS, setting, phone, '100000000.123', 'sat')['controls']
            for name, match in self.IDENTIFIER.items():
                ids = [b for b in controls[name] if match(b['text'])]
                with self.subTest(setting=setting, phone=phone, control=name):
                    self.assertEqual(len(ids), 1)
                    b = ids[0]
                    self.assertTrue(b['inner'] >= 136 - 0.5 or (not b['truncated'] and b['w'] <= b['inner'] + 0.5), b)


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
            # BR-313 (plan v2 D8): the total's fiat line is the ▼ line now — its value beside the 24 dp icon
            + '\n' + _enclosing('HomeTab.qml', 'Item', 'id: homeFiatLine'))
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
        # the rounding of two fonts). Before round 1, at x2.6 a fitted amount kept the line of its full size and the
        # unit stood high above the digits (the emulator: 113 physical px). The amounts stay beside the unit and are
        # fitted below their full size at x2 and x2.6 (6 digits of PT Mono at 0.6 x 80 / 104 px = 288 / 374 px are
        # wider than 328 - 8 - the unit, and fit at or above the unit's 44 / 57 px)
        qml = _invoice_hero_scene()
        for amount, unit in (('150000', 'sat'), ('0.0015', 'BTC')):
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
            for setting, phone in SCALES:
                controls = scene('pages', qml, setting, phone, amount, unit)['controls']
                expected = {
                    'invoicePage': [amount, unit, fiat],
                    'confirmTx': [amount, unit, FIAT, 'EUR'],
                    'home': [amount, unit, fiat],
                    'homeParts': [amount, unit, amount, unit],
                    'swapRow': [amount, unit],
                }
                for name in ('extraFee', 'feeRow', 'balanceRow', 'channelRow', 'canSend', 'canReceive'):  # M3Amount
                    expected[name] = [amount, unit] + _fiat_shown(controls[name], FIAT, 'EUR')
                for name, texts in expected.items():
                    with self.subTest(amount=amount, setting=setting, phone=phone, block=name):
                        self.assert_whole((name, setting, phone), controls[name], texts)



class TestPageAmountBreaks(_Breaks):
    """linter: R-1 on the amount blocks of the pages, cut out of the product files as text (the scene of
    TestAmountBlocksOfPages)."""

    def test_a_wrapped_amount_of_a_page_breaks_between_groups(self):
        """linter"""
        qml = _pages_scene()
        for amount, unit, fiat in BREAK_RUNS:
            for setting, phone in SCALES:
                controls = scene('pages', qml, setting, phone, amount, unit, fiat=fiat, ccy=CCY)['controls']
                for name, boxes in controls.items():
                    with self.subTest(amount=amount, fiat=fiat, setting=setting, phone=phone, block=name):
                        self.assert_breaks_between_groups((name, setting, phone), boxes,
                                                          _break_texts(amount, unit, fiat, CCY))


class TestHeroDigitsOfPages(unittest.TestCase):
    """linter: R-2 — the main amount of InvoicePage (amountHero, 40 px at 100 %, its unit titleLarge) and of
    ConfirmTxDialog (headlineSmall, 24 px at 100 %, its unit titleMedium), blocks cut out of the product files as text:
    at x2, x2.6 and x4 the digits are drawn at least as large as at 100 % and not smaller than the unit."""

    def test_the_digits_are_not_smaller_than_at_100_nor_than_the_unit(self):
        """linter"""
        qml = _pages_scene()
        for amount, unit in (('1.50000000', 'BTC'), ('1500000000', 'sat'), ('0.001 500 001 23', 'BTC'),
                             ('100000000.123', 'sat')):
            for setting, phone in SCALES:
                controls = scene('pages', qml, setting, phone, amount, unit)['controls']
                for name, at100 in (('invoicePage', 40), ('confirmTx', 24)):
                    with self.subTest(amount=amount, setting=setting, phone=phone, block=name):
                        ds = [b['pixelSize'] for b in controls[name] if b['text'] == amount]
                        us = [b['pixelSize'] for b in controls[name] if b['text'] == unit]
                        self.assertEqual((len(ds), len(us)), (1, 1), controls[name])
                        self.assertGreaterEqual(ds[0], at100)
                        self.assertGreaterEqual(ds[0], us[0])


class TestInvoiceHeroFallback(unittest.TestCase):
    """linter: R-3 (reviewer A's cell): amounts that do not fit beside their unit on InvoicePage at x2.6 and x4 — the
    page shows its fallback (the unit below the digits) and every text of the block stays inside the content column
    (16..344 in the 360 dp window: 360 - 2 x 16), not elided; the digits' lines are no taller than the design's line of
    amountHero for the size they are drawn at (48 / 40 of it): no empty band between the digits and the unit below them
    (the emulator, fix round 2: a fitted text kept the height of its full size). The block is cut out of the product
    file as text."""

    def test_the_fallback_is_inside_the_column(self):
        """linter"""
        qml = _pages_scene()
        # (the grouped amounts wrap between their groups at 40 px; '0.00150001', one group, is fitted on its line)
        for amount, unit in (('0.001 500 001 23', 'BTC'), ('1 000 000 000.123', 'sat'), ('0.00150001', 'BTC')):
            for setting, phone in ((200, 1.3), (200, 2.0)):
                boxes = scene('pages', qml, setting, phone, amount, unit)['controls']['invoicePage']
                with self.subTest(amount=amount, setting=setting, phone=phone):
                    ds = [b for b in boxes if b['text'] == amount]
                    us = [b for b in boxes if b['text'] == unit]
                    self.assertEqual((len(ds), len(us)), (1, 1), boxes)
                    self.assertGreater(us[0]['y'], ds[0]['y'] + 0.5)     # the fallback: the unit below the digits
                    self.assertLessEqual(ds[0]['h'] / ds[0]['lines'], ds[0]['pixelSize'] * 48 / 40 + 1, ds[0])
                    for b in boxes:
                        self.assertFalse(b['truncated'], b)
                        self.assertGreaterEqual(b['x'], 16 - 0.5, b)
                        self.assertLessEqual(b['x'] + b['w'], 344 + 0.5, b)


# --- fix round 3 (reviewer A, N-1): the balance on HomeTab ------------------------------------------------------------

class TestHomeBalanceDigits(unittest.TestCase):
    """linter: N-1 — the balance on HomeTab (HomeFitAmount: the total in amountHero, 40 px at 100 %, its unit
    titleLarge; each part in titleMedium, 16 px at 100 %, its unit bodySmall, down to labelMedium, 12 px), blocks cut out
    of the product file as text (the pages scene: the card's content 280 wide, a part's 112 = (280 - 8) / 2 - 2 x 12):
    at x2, x2.6 and x4 the digits are drawn not smaller than their unit and not smaller than at 100 % — the total and the
    parts at least at their role's size at 100 %. Except '100000000.123' in a part: one group wider than the part at
    16 px (Roboto Medium: 12 digits of 0.56 em and a point of 0.27 em, 112 px at 16 px, plus titleMedium's letter
    spacing of 0.15 px x the scale per character), so it is fitted down to minimumPixelSize, 12 px — what it has at
    100 % already, where the unit beside it leaves it less. A grouped amount wraps between its groups
    (TestPageAmountBreaks). The short amounts in sat (6 to 9 digits) fit beside their unit only below the unit's size at
    one scale or another: the state where «not smaller than the unit» sends the unit below (fix round 3's own mutation:
    the beside floor without the unit's size survived the longer amounts)."""

    FLOORS = {'1.50000000': (40, 16), '1500000000': (40, 16), '0.001 500 001 23': (40, 16), '100000000.123': (40, 12),
              '150000': (40, 16), '1500000': (40, 16), '15000000': (40, 16), '150000000': (40, 16)}

    def test_the_digits_are_not_smaller_than_at_100_nor_than_the_unit(self):
        """linter"""
        qml = _pages_scene()
        for amount, unit in (('1.50000000', 'BTC'), ('1500000000', 'sat'), ('0.001 500 001 23', 'BTC'),
                             ('100000000.123', 'sat'), ('150000', 'sat'), ('1500000', 'sat'), ('15000000', 'sat'),
                             ('150000000', 'sat')):
            for setting, phone in SCALES:
                controls = scene('pages', qml, setting, phone, amount, unit)['controls']
                for name, floor, count in (('home', self.FLOORS[amount][0], 1), ('homeParts', self.FLOORS[amount][1], 2)):
                    with self.subTest(amount=amount, setting=setting, phone=phone, block=name):
                        ds = [b for b in controls[name] if b['text'] == amount]
                        us = [b for b in controls[name] if b['text'] == unit]
                        self.assertEqual((len(ds), len(us)), (count, count), controls[name])
                        for d, u in zip(ds, us):
                            self.assertGreaterEqual(d['pixelSize'], floor, d)
                            self.assertGreaterEqual(d['pixelSize'], u['pixelSize'], (d, u))
                            self.assertFalse(d['truncated'], d)


# HomeFitAmount before fix round 3 (HomeTab.qml of f23f242a9, lines 434-476, renamed): the reference of
# TestHomeBalanceAt100 (a second implementation of the balance at 100 %)
_HOME_FIT_BEFORE = r'''
    component HomeFitAmountBefore: Flow {
        id: fit
        property string amountText
        property string amountRole
        property string unitRole
        property int minimumPixelSize
        property color color
        property color unitColor

        readonly property var _style: m3.textStyle(amountRole)
        readonly property real _available: width - unitLabel.implicitWidth - spacing
        readonly property int _pixelSize: metrics.advanceWidth > 0 && _available > 0
            ? Math.max(minimumPixelSize, Math.min(_style.size, Math.floor(_style.size * _available / metrics.advanceWidth)))
            : _style.size

        // (track sats-display, BR-31: the digits at weight 400 whatever the role's weight — the coordinator's decision)
        TextMetrics {
            id: metrics
            font.pixelSize: fit._style.size
            font.weight: Font.Normal
            font.letterSpacing: fit._style.tracking
            text: fit.amountText
        }

        M3Text {
            id: amountLabel
            width: Math.min(implicitWidth, fit.width)
            role: fit.amountRole
            font.weight: Font.Normal
            font.pixelSize: fit._pixelSize
            lineHeight: Math.round(fit._style.line * fit._pixelSize / fit._style.size)
            wrapMode: Text.WrapAnywhere
            color: fit.color
            text: fit.amountText
        }
        M3Text {
            id: unitLabel
            height: Math.max(implicitHeight, amountLabel.lineHeight)
            verticalAlignment: Text.AlignBottom
            bottomPadding: Math.round(amountLabel.lineHeight * 0.12)
            role: fit.unitRole
            color: fit.unitColor
            text: Config.baseUnit
        }
    }
'''


def _home_at_100_scene():
    def pair(prefix, component):
        return r'''
        Column { id: %(p)sTotalBox; width: 280
            %(c)s { width: parent.width; amountText: Config.formatSats(app.amt); amountRole: 'amountHero'
                unitRole: 'titleLarge'; minimumPixelSize: m3.typeScale['headlineSmall'].size; spacing: m3.space8 } }
        Column { id: %(p)sPartBox; width: 112
            %(c)s { width: parent.width; amountText: Config.formatSats(app.amt); amountRole: 'titleMedium'
                unitRole: 'bodySmall'; minimumPixelSize: m3.typeScale['labelMedium'].size; spacing: m3.space4 } }
''' % {'p': prefix, 'c': component}
    return r'''
ApplicationWindow {
    id: app
    width: 360
    height: 1600
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    readonly property var amt: ({ satsInt: 150000000, msatsInt: 0, isEmpty: false, isMax: false })
''' + _component('HomeTab.qml', 'HomeFitAmount') + _HOME_FIT_BEFORE + r'''
    Column {
        x: 40
        width: 280
        spacing: 24
''' + pair('now', 'HomeFitAmount') + pair('before', 'HomeFitAmountBefore') + r'''
    }
''' + _MEASURE + r'''
    function rel(box) {
        var p = box.mapToItem(app.contentItem, 0, 0)
        var b = boxes(box)
        for (var i = 0; i < b.length; i++)
            b[i].y -= p.y
        return { h: box.height, texts: b }
    }
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, nowTotal: rel(nowTotalBox), nowPart: rel(nowPartBox),
                                beforeTotal: rel(beforeTotalBox), beforePart: rel(beforePartBox) })
    }
}
'''


class TestHomeBalanceAt100(unittest.TestCase):
    """linter: at 100 % (the phone at 1.0 and at 0.85) the balance of HomeTab — HomeFitAmount cut out of the product file
    as text — is drawn exactly as HomeFitAmount before fix round 3 (the reference above, in the same scene): every text
    at the same x, y, width, height, font size and line count, the block as high (brief acceptance 1: at 1.0 the app
    looks exactly as before), for a short, a long, a grouped amount and one of one group, the total and a part."""

    def test_the_balance_is_drawn_as_before(self):
        """linter"""
        qml = _home_at_100_scene()
        keys = ('text', 'x', 'y', 'w', 'h', 'pixelSize', 'lines', 'truncated')
        for amount, unit in (('1.50000000', 'BTC'), ('100000000.123', 'sat'), ('0.001 500 001 23', 'BTC'),
                             ('1500000000', 'sat'), ('0', 'sat')):
            for phone in (1.0, 0.85):
                out = scene('home-at-100', qml, 100, phone, amount, unit)
                for block in ('Total', 'Part'):
                    with self.subTest(amount=amount, phone=phone, block=block):
                        now, before = out['now' + block], out['before' + block]
                        self.assertEqual([{k: b[k] for k in keys} for b in now['texts']],
                                         [{k: b[k] for k in keys} for b in before['texts']])
                        self.assertEqual(now['h'], before['h'])
                        self.assertEqual(len(now['texts']), 2, now)



def _home_hidden_scene():
    def fit(ident, extra):
        return ("HomeFitAmount { id: %s; Layout.fillWidth: true; %s amountText: Config.formatSats(app.amt); "
                "amountRole: 'amountHero'; unitRole: 'titleLarge'; minimumPixelSize: m3.typeScale['headlineSmall'].size; "
                "spacing: m3.space8 }" % (ident, extra))
    return r"""
ApplicationWindow {
    id: app
    width: 360
    height: 1600
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    readonly property var amt: ({ satsInt: 150000000, msatsInt: 0, isEmpty: false, isMax: false })
    // connected a moment after the start (HomeTab: visible: root._showBalance)
    property bool connected: false
    Timer { interval: 150; running: true; onTriggered: app.connected = true }
""" + _component('HomeTab.qml', 'HomeFitAmount') + r"""
    // the balance card's content on a 360 dp phone (280 wide): offline the total is hidden, out of its layout; one
    // shown once connected; one shown from the start
    ColumnLayout { id: hiddenBox; x: 40; width: 280; spacing: 0
        """ + fit('hidden', 'visible: false;') + r"""
        M3Text { id: below; role: 'bodyLarge'; text: 'below' } }
    ColumnLayout { id: laterBox; x: 40; y: 500; width: 280
        """ + fit('later', 'visible: app.connected;') + r""" }
    ColumnLayout { id: shownBox; x: 40; y: 1000; width: 280
        """ + fit('shown', '') + r""" }
""" + _MEASURE + r"""
    function rel(box) {
        var p = box.mapToItem(app.contentItem, 0, 0)
        var b = boxes(box)
        for (var i = 0; i < b.length; i++)
            b[i].y -= p.y
        return b
    }
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, connected: app.connected, belowY: below.y,
                                later: rel(laterBox), shown: rel(shownBox) })
    }
}
"""


class TestHomeBalanceHidden(unittest.TestCase):
    """linter: the balance of HomeTab while it is hidden (offline: the card shows the network state instead, HomeTab:
    visible: root._showBalance) — HomeFitAmount cut out of the product file as text — at x2, x2.6 and x4. A hidden item
    is out of its layout and takes its implicit width (the width of what it holds): fix round 3's first version sized
    the amount from that width and so the width from the amount again, an endless relayout (on the emulator the app
    hung after unlocking the wallet at 200 %). The scene settles and returns its measure (a hang guard: a scene that
    never settles fails here, not by the harness's timeout); the hidden balance takes no room in its column; shown a
    moment later (connected), it is drawn exactly as a balance shown from the start: every text at the same x, y,
    width, height, font size and line count."""

    def test_the_hidden_balance_settles_and_shows_as_from_the_start(self):
        """linter"""
        qml = _home_hidden_scene()
        keys = ('text', 'x', 'y', 'w', 'h', 'pixelSize', 'lines', 'truncated')
        for amount, unit in (('1.50000000', 'BTC'), ('0.001 500 001 23', 'BTC')):
            for setting, phone in SCALES:
                with self.subTest(amount=amount, setting=setting, phone=phone):
                    try:
                        out = scene('home-hidden', qml, setting, phone, amount, unit, timeout=60)
                    except subprocess.TimeoutExpired:
                        out = None
                    self.assertIsNotNone(out, 'the scene with the hidden balance never settled: an endless relayout')
                    self.assertTrue(out['connected'], out)
                    self.assertEqual(out['belowY'], 0, out)
                    self.assertEqual([{k: b[k] for k in keys} for b in out['later']],
                                     [{k: b[k] for k in keys} for b in out['shown']])
                    self.assertEqual(sorted(b['text'] for b in out['later']), sorted([amount, unit]))

# --- the connection after the track translations: the label above the amount of InvoicePage --------------------------

_LABEL_MARKER = "text: qsTranslate('InvoiceDialog', 'Amount to send')"


def _invoice_label_scene():
    label = _enclosing('InvoicePage.qml', 'M3Text', _LABEL_MARKER)
    # the reference: the same label without its wrap mode, as the page had it before the connection (a second
    # implementation of the label at 100 %)
    before = re.sub(r'\n[ \t]*//[^\n]*\n([ \t]*wrapMode:[^\n]*\n)', '\n', label)
    before = re.sub(r'\n[ \t]*wrapMode:[^\n]*\n', '\n', before)
    # the Russian label as Electrum's catalog translates it (ru_RU, context InvoiceDialog)
    russian = label.replace(_LABEL_MARKER, "text: 'Сумма к отправке'")
    return r'''
ApplicationWindow {
    id: app
    width: 360
    height: 1600
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    // the hero column of InvoicePage on a 360 dp phone (its content column: 16 px margins)
    Column {
        width: parent.width
        spacing: 8
        ColumnLayout { id: english; x: 16; width: 328; spacing: 8
''' + label + r'''
        }
        ColumnLayout { id: russian; x: 16; width: 328; spacing: 8
''' + russian + r'''
        }
        ColumnLayout { id: before; x: 16; width: 328; spacing: 8
''' + before + r'''
        }
    }
''' + _MEASURE + r'''
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, english: boxes(english), russian: boxes(russian),
                                before: boxes(before) })
    }
}
'''


class TestInvoiceAmountLabel(unittest.TestCase):
    """linter: the label above the amount of InvoicePage ('Amount to send'; Russian 'Сумма к отправке'), cut out of the
    product file as text, in the page's content column of a 360 dp phone (x 16, the column 16..344): at 100 % on one
    line and exactly where the label without a wrap mode stands (the page before the connection); at x2, x2.6 and x4
    whole inside the column, never elided; at x4 wrapped onto two lines."""

    def test_the_label_is_whole_inside_the_column(self):
        """linter"""
        qml = _invoice_label_scene()
        # labelLarge: 14 px at 100 %, Roboto Medium. 'Amount to send' is about 7.1 em: 100 px at 100 %, about 400 px at
        # x4 (56 px) > 328: two lines, 'Amount to' (about 4.7 em, 263 px) and 'send'. 'Сумма к отправке' is about
        # 8.5 em: 119 px at 100 %, about 477 px at x4 > 328: 'Сумма к' (about 3.9 em) and 'отправке' (about 4.4 em,
        # 244 px). At x2 / x2.6 the line count is not asserted (the Russian label is near the column's width at x2.6)
        lines = {(100, 1.0): 1, (200, 2.0): 2}
        for setting, phone in ((100, 1.0),) + SCALES:
            out = scene('invoice-label', qml, setting, phone, '0', 'sat')
            for name, text in (('english', 'Amount to send'), ('russian', 'Сумма к отправке')):
                with self.subTest(setting=setting, phone=phone, label=name):
                    shown = [b for b in out[name] if b['text'] == text]
                    self.assertEqual(len(shown), 1, out[name])
                    b = shown[0]
                    self.assertFalse(b['truncated'], b)
                    self.assertGreaterEqual(b['x'], 16 - 0.5, b)
                    self.assertLessEqual(b['x'] + b['w'], 344 + 0.5, b)
                    self.assertLessEqual(b['w'], b['inner'] + 0.5, b)
                    if (setting, phone) in lines:
                        self.assertEqual(b['lines'], lines[(setting, phone)], b)

    def test_at_100_it_stands_where_it_stood(self):
        """linter"""
        out = scene('invoice-label', _invoice_label_scene(), 100, 1.0, '0', 'sat')
        label, = [b for b in out['english'] if b['text'] == 'Amount to send']
        before, = [b for b in out['before'] if b['text'] == 'Amount to send']
        geometry = ('x', 'w', 'h', 'pixelSize', 'lines', 'inner')
        self.assertEqual({k: label[k] for k in geometry}, {k: before[k] for k in geometry})

if __name__ == '__main__':
    unittest.main()


# --- track sats-display (BR-31, plan v2): the whole bitcoins bold, the other digits regular ---------------------------
# The amounts as the app formats them (the formatter's non-breaking spaces written as escapes, review edit E12): the
# renderers show them with ordinary spaces (they wrap between groups) and the whole bitcoins in <b>. At 100 %, x2, x2.6,
# x4 and x3 (the brief's 150 % with the phone at 2.0). A negative amount of more than one bitcoin (review A, fix round 1:
# an outgoing transaction; its sign regular, right before the bold whole bitcoins) — the history row shows it without '+'.
BOLD_AMOUNTS = (('1234\u00a056\u00a0789\u00a0012', 'sat'), ('21000000\u00a000\u00a0000\u00a0000', 'sat'),
                ('1.50\u00a0000\u00a0000', 'BTC'), ('-1234\u00a056\u00a0789\u00a0012', 'sat'))
BOLD_SCALES = ((100, 1.0),) + SCALES + ((150, 2.0),)


def _shown(amount):
    return amount.replace('\u00a0', ' ')


class TestBoldAmountsAreWhole(_WholeTexts):
    """the rows and controls of the app (the rows scene) with a bold amount: every amount, unit and fiat text whole"""

    def test_every_bold_amount_of_a_row_is_whole(self):
        for amount, unit in BOLD_AMOUNTS:
            shown, fiat = _shown(amount), FIAT + ' EUR'
            for setting, phone in BOLD_SCALES:
                controls = scene('rows', _SCENE_ROWS, setting, phone, amount, unit)['controls']
                expected = {
                    'address': [shown + ' ' + unit], 'coin': [shown + ' ' + unit],
                    'invoice': [shown, unit, FIAT, 'EUR'], 'channel': [shown, unit],
                    'history': [shown if shown.startswith('-') else '+' + shown, fiat],
                    'txInput': [shown, unit], 'txOutput': [shown, unit],
                    'txAmountRow': [shown, unit] + _fiat_shown(controls['txAmountRow'], FIAT, 'EUR'),
                    'hero': [shown, unit] + _fiat_shown(controls['hero'], FIAT, 'EUR'),
                    'beside': [shown, unit] + _fiat_shown(controls['beside'], FIAT, 'EUR'),
                }
                for name, texts in expected.items():
                    with self.subTest(amount=shown, setting=setting, phone=phone, control=name):
                        self.assert_whole((name, setting, phone), controls[name], texts)

    def test_every_bold_amount_of_a_page_is_whole(self):
        """linter"""
        qml = _pages_scene()
        for amount, unit in BOLD_AMOUNTS:
            shown, fiat = _shown(amount), FIAT + ' EUR'
            for setting, phone in BOLD_SCALES:
                controls = scene('pages', qml, setting, phone, amount, unit)['controls']
                expected = {'invoicePage': [shown, unit, fiat], 'confirmTx': [shown, unit, FIAT, 'EUR'],
                            'home': [shown, unit, fiat], 'homeParts': [shown, unit, shown, unit],
                            'swapRow': [shown, unit]}
                for name in ('extraFee', 'feeRow', 'balanceRow', 'channelRow', 'canSend', 'canReceive'):
                    expected[name] = [shown, unit] + _fiat_shown(controls[name], FIAT, 'EUR')
                for name, texts in expected.items():
                    with self.subTest(amount=shown, setting=setting, phone=phone, block=name):
                        self.assert_whole((name, setting, phone), controls[name], texts)


# M3AmountText with sats, fitted in the widths a large text size leaves it, fed the formatter's non-breaking spaces
_SCENE_WIDTHS_SATS = _SCENE_WIDTHS.replace('''                horizontalAlignment: Qt.AlignRight
                amountText: Config.formatSats(0)''', '''                horizontalAlignment: Qt.AlignRight
                sats: true
                amountText: Config.formatSats(0)''')
assert _SCENE_WIDTHS_SATS != _SCENE_WIDTHS


class TestBoldAmountsBreakBetweenGroups(_Breaks):
    """a wrapped bold amount breaks only between groups (or before its unit): the rows, the pages (linter: their blocks
    cut out of the product files) and M3AmountText with sats fed non-breaking spaces (review edit E3: a measure or the
    text left with them could not break there, and would cut a group or run out of its place). A cut group counts as
    wider than its line by its width in whole px, the rule of M3AmountText and HomeFitAmount (Math.ceil of a group's
    width against the line): a group a fraction of a px wider than the line cannot be kept whole either"""

    def assert_breaks_between_groups(self, where, boxes, texts):
        wrapped = 0
        for b in boxes:
            if b['text'] not in texts or b['lines'] < 2:
                continue
            wrapped += 1
            split = b['split']
            self.assertEqual((len(split), ''.join(split)), (b['lines'], b['text']), (where, b))
            cut = [line for line in split[:-1] if not line.endswith(' ')]
            self.assertEqual(len(cut), len(b['cuts']), (where, b))
            for c in b['cuts']:
                self.assertGreater(math.ceil(c['width']), b['inner'], (where, split, c))
        return wrapped

    def test_rows_and_amount_texts(self):
        for amount, unit in BOLD_AMOUNTS:
            texts = _break_texts(_shown(amount), unit, FIAT, CCY)
            for setting, phone in BOLD_SCALES[1:]:
                rows = scene('rows', _SCENE_ROWS, setting, phone, amount, unit, fiat=FIAT, ccy=CCY)['controls']
                widths = scene('widths-sats', _SCENE_WIDTHS_SATS, setting, phone, amount, unit, fiat=FIAT,
                               ccy=CCY)['controls']
                for name, boxes in list(rows.items()) + list(widths.items()):
                    with self.subTest(amount=_shown(amount), setting=setting, phone=phone, control=name):
                        self.assert_breaks_between_groups((name, setting, phone), boxes, texts)

    def test_pages(self):
        """linter"""
        qml = _pages_scene()
        for amount, unit in BOLD_AMOUNTS:
            texts = _break_texts(_shown(amount), unit, FIAT, CCY)
            for setting, phone in BOLD_SCALES[1:]:
                controls = scene('pages', qml, setting, phone, amount, unit, fiat=FIAT, ccy=CCY)['controls']
                for name, boxes in controls.items():
                    with self.subTest(amount=_shown(amount), setting=setting, phone=phone, block=name):
                        self.assert_breaks_between_groups((name, setting, phone), boxes, texts)

    def test_the_state_is_produced(self):
        # x4: '21000000 00 000 000' (19 characters) is wider than every fitted width of the widths scene at its 100 %
        # floor (titleMedium in PT Mono, 16 px: 0.6 em a character), so each wraps — and it is shown with spaces,
        # the whole bitcoins bold
        amount = '21000000\u00a000\u00a0000\u00a0000'
        out = scene('widths-sats', _SCENE_WIDTHS_SATS, 200, 2.0, amount, 'sat', fiat=FIAT, ccy=CCY)['controls']
        for name in ('fitted80', 'fitted110', 'fitted160'):
            with self.subTest(control=name):
                b = [b for b in out[name] if b['text'] == _shown(amount)]
                self.assertEqual(len(b), 1, out[name])
                self.assertGreaterEqual(b[0]['lines'], 2)
                self.assertEqual(b[0]['markup'], '<b>21000000</b> 00 000 000')


class TestHomeBalanceBold(unittest.TestCase):
    """linter (review edit E1): the balance of HomeTab (HomeFitAmount cut out of the product file) at x3 — the brief's
    150 % with the phone at 2.0 — with the largest amount: the total and the parts whole, inside their card, the digits
    not smaller than at 100 % (the total's and a part's role size at 100 %) nor than their unit, the whole bitcoins bold"""

    def test_the_largest_balance_at_x3(self):
        """linter"""
        amount, unit = '21000000\u00a000\u00a0000\u00a0000', 'sat'
        controls = scene('pages', _pages_scene(), 150, 2.0, amount, unit)['controls']
        for name, floor, count in (('home', 40, 1), ('homeParts', 16, 2)):
            with self.subTest(block=name):
                ds = [b for b in controls[name] if b['text'] == _shown(amount)]
                us = [b for b in controls[name] if b['text'] == unit]
                self.assertEqual((len(ds), len(us)), (count, count), controls[name])
                for d, u in zip(ds, us):
                    self.assertEqual(d['markup'], '<b>21000000</b> 00 000 000')
                    self.assertFalse(d['truncated'], d)
                    self.assertGreaterEqual(d['x'], 40 - 0.5, d)
                    self.assertLessEqual(d['x'] + d['w'], 320 + 0.5, d)
                    self.assertGreaterEqual(d['pixelSize'], floor, d)
                    self.assertGreaterEqual(d['pixelSize'], u['pixelSize'], (d, u))


# the balance of HomeTab at 100 % with a bold amount, in every width from 200 to 360 (step 2): per width the size the
# amount is drawn at, whether its unit is below it, and a second implementation of its width — the bold whole bitcoins
# and the regular rest, each by its own TextMetrics of the drawn font — at that size, at 24 (the floor, headlineSmall)
# and two px above it
def _home_sweep_scene():
    items = '\n'.join(
        "        HomeFitAmount { width: %d; amountText: Config.formatSats(0); amountRole: 'amountHero';"
        " unitRole: 'titleLarge'; minimumPixelSize: m3.typeScale['headlineSmall'].size; spacing: m3.space8 }" % w
        for w in range(200, 361, 2))
    return r'''
ApplicationWindow {
    id: app
    width: 400
    height: 9000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
''' + _component('HomeTab.qml', 'HomeFitAmount') + r'''
    TextMetrics { id: refBold }
    TextMetrics { id: refRegular }
    function ref(a, px) {
        var whole = /<b>([^<]*)<\/b>/.exec(a.text)
        refBold.font = a.font
        refBold.font.pixelSize = px
        refBold.font.weight = Font.Bold
        refBold.text = whole ? whole[1] : ''
        refRegular.font = a.font
        refRegular.font.pixelSize = px
        refRegular.font.weight = Font.Normal
        refRegular.text = a.text.replace(/<b>[^<]*<\/b>/, '')
        return refBold.advanceWidth + refRegular.advanceWidth
    }
    Column {
        id: sweep
        width: 400
''' + items + r'''
    }
    function measure() {
        var out = []
        for (var i = 0; i < sweep.children.length; i++) {
            var f = sweep.children[i], a = f.children[0], u = f.children[1]
            out.push({ width: f.width, markup: a.text, px: a.font.pixelSize, drawn: a.contentWidth,
                       room: f.width - f.spacing - u.implicitWidth, unitBelow: u.y > a.y + 1,
                       ref: ref(a, a.font.pixelSize), refFloor: ref(a, 24), refAbove: ref(a, a.font.pixelSize + 2) })
        }
        return JSON.stringify({ textScale: m3.textScale, rows: out })
    }
}
'''


class TestHomeBalanceBoldAt100(unittest.TestCase):
    """linter (review B, F2 of fix round 1: HomeFitAmount is cut out of HomeTab.qml as text): at 100 % the balance with
    the bold amount '1234 56 789 012' sat, in every width from 200 to 360 — the unit stays beside the amount whenever
    the amount fits there at its floor (24 px, headlineSmall), and goes below only when it does not; beside it, the
    amount is drawn as wide as its bold and regular parts measured apart, not wider than the room the unit leaves it, at
    the largest whole px that fits or one less (the floor of its size rule): a measure of the bold part at the regular
    weight sizes the font for a narrower amount, and the unit falls to the next line (reviewer B's m1)"""

    def test_the_unit_stays_beside_while_the_amount_fits(self):
        """linter"""
        out = scene('home-sweep', _home_sweep_scene(), 100, 1.0, '1234\u00a056\u00a0789\u00a0012', 'sat')
        self.assertEqual(out['textScale'], 1)
        rows = out['rows']
        self.assertEqual([r['width'] for r in rows], list(range(200, 361, 2)))
        # both states are produced: the narrowest widths put the unit below, the widest keep it beside
        self.assertEqual((rows[0]['unitBelow'], rows[-1]['unitBelow']), (True, False))
        for r in rows:
            with self.subTest(width=r['width']):
                self.assertEqual(r['markup'], '<b>1234</b> 56 789 012')
                self.assertEqual(r['unitBelow'], r['refFloor'] > r['room'], r)
                self.assertGreaterEqual(r['px'], 24, r)
                self.assertLessEqual(r['px'], 40, r)
                if r['unitBelow']:
                    self.assertEqual(r['px'], 24, r)
                    continue
                self.assertAlmostEqual(r['drawn'], r['ref'], delta=0.5, msg=r)
                self.assertLessEqual(r['ref'], r['room'], r)
                if r['px'] + 2 <= 40:
                    self.assertGreater(r['refAbove'], r['room'], r)
