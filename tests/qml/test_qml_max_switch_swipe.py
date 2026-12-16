"""Platurum, track max-and-history (BR-69): a vertical swipe that starts on the «Максимум» switch scrolls, never toggles.

Behaviour (real objects; the expected values are literals from the brief, never taken from the code): the REAL
OpenChannelDialog and the REAL InvoicePage (components_m3), offscreen Qt in a subprocess with the app's Material style,
Roboto and the fixed font PT Mono, in Russian (a translator that knows the strings below, written by hand), stand-ins
for the Python objects they talk to (the channel opener, the invoice, Config, Daemon) that record what the page asks of
them. The gestures are real pointer events: touch sequences of QtTest's TestCase (the path Qt for Android delivers a
finger through) and mouse drags, started on the switch's knob or on its label.

The defect (measured on the base, see the track report): the window's Flickable takes a swipe only while it can move
that way; at its top a swipe down, at its bottom a swipe up, and any swipe while the content fits the window, stayed
with the switch, and Qt's Switch toggled on the release wherever the finger was — the amount became «all funds».

- TestSwipeOnMaxDoesNotToggle: in each state (the window at its top, at its bottom, in the middle; for the Open channel
  window also a window where the content fits) and each scale (x1 = 100 % with the phone at 1.0, x4 = 200 % x 2.0), a
  swipe up and a swipe down started on the switch (touch and mouse, knob and label) leave the switch off, ask nothing
  of the opener / invoice (no «max» set, no max amount computed); where the window can move that way it moved.
  A swipe that drifts sideways on the way (more up than sideways, past the knob) leaves it off too. The states the
  cases leave out cannot be reached with the whole switch in view (asserted from the scene's info()).
  Fix round 1 (review A, F1): the same swipes started on a switch that is ON — turned on by a real tap first, the
  amount handed to the core «max» (asserted before each swipe) — leave it on: still «max», nothing asked again, the
  field keeps the maximum and stays read only; a swipe that drifts to the LEFT on the way (towards «off», where Qt's own
  knob drag turns the switch off) too, touch and mouse.
- TestTapStillToggles: a tap on the switch turns it on: the opener's / invoice's amount becomes «max», the max amount is
  asked for once, and the amount field then shows the maximum the stand-in answered (as today); a second tap — on a
  switch turned on by a real first tap, the core at «max» (asserted; fix round 1, review A F2) — turns it off and the
  amount stops being «max». A drag of the knob sideways (to the right) still turns it on.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# (context, source) -> the Russian text (hand-written; the fork's catalog has the same)
RU = {
    ('OpenChannelDialog', 'Max'): 'Максимум',
    ('InvoiceDialog', 'Max'): 'Максимум',
}
MAX_SATS = 1234567  # what the stand-ins answer for the max amount
# what the field shows of it (BTC; track amount-units, BR-99): in groups, or (plan v2 Q1-a) the same digits without
# them where the groups are wider than the field — on both pages, with «Максимум» beside the field at x1 (102 px inside,
# 12 x 0.6 x 16 px of groups) and at x4 (296 inside, 12 x 0.6 x 64): measured on 6fbd793da + the track's diff
MAX_TEXT = {'x1': '0.01234567', 'x4': '0.01234567'}

_SCRIPT = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[4])
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, QTranslator, QRegularExpression, QVariant, pyqtProperty,
                          pyqtSignal, pyqtSlot, pyqtEnum)
from PyQt6.QtGui import QGuiApplication, QFont, QFontDatabase
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType, qmlRegisterUncreatableType
from enum import IntEnum
from electrum.gui.qml.qetypes import QEAmount

m3dir, scene, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
RU = {(c, s): t for c, s, t in args['ru']}
CALLS = []


class Dummy(QObject):
    pass


class Translator(QTranslator):
    def translate(self, context, source_text, disambiguation, n):
        return RU.get((context, source_text), source_text)


class Config(QObject):
    m3TextScaleChanged = pyqtSignal()
    baseUnitChanged = pyqtSignal()
    def __init__(self, scale):
        super().__init__()
        self._scale = scale
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self): return self._scale
    @pyqtProperty(str, constant=True)
    def baseUnit(self): return 'BTC'
    @pyqtProperty(bool, constant=True)
    def useGossip(self): return True
    @pyqtProperty(bool, constant=True)
    def useRecoverableChannels(self): return True
    @pyqtProperty('QRegularExpression', constant=True)
    def btcAmountRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtProperty('QRegularExpression', constant=True)
    def btcAmountRegexMsat(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    # BR-618 (track amount-btc): the field's validator in sat and its question «a typed fraction in sat?» — this
    # stand-in works in BTC, where no text is read as bitcoins in sat (the rule, written by hand)
    @pyqtProperty('QRegularExpression', constant=True)
    def satFieldRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtSlot(str, result=bool)
    def typedFractionIsBtc(self, t): return False
    # (fix round 2: «a typed text that is no amount?» — a leading zero before a digit in sat; never here)
    @pyqtSlot(str, result=bool)
    def typedTextIsNoAmount(self, t): return False
    @pyqtSlot(str, result=QEAmount)
    def unitsToSats(self, t):
        t = ''.join(c for c in t if c not in ' \u00a0\u202f\u2009')  # the field's groups (BR-99)
        return QEAmount(amount_sat=int(round(float(t) * 1e8)) if t not in ('', '.') else 0, parent=self)
    @pyqtSlot('QVariant', result=str)
    def satsToUnits(self, v): return ''
    @pyqtSlot('qint64', result=str)
    def formatSatsForEditing(self, v): return '%.8f' % (v / 1e8)
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def formatSats(self, v, with_unit=True):
        # the app's BTC look, written by hand: whole bitcoins, the point, 8 digits 2-3-3 with no-break spaces
        sats = v.satsInt if hasattr(v, 'satsInt') else int(v)
        frac = '%08d' % (sats % 100000000)
        return '%d.%s\u00a0%s\u00a0%s' % (sats // 100000000, frac[:2], frac[2:5], frac[5:])


class Fx(QObject):
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty('QRegularExpression', constant=True)
    def fiatAmountRegex(self): return QRegularExpression(r'^[0-9]*(\.[0-9]*)?$')
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return ''
    @pyqtSlot(str, result=QEAmount)
    def satoshiValue(self, t): return QEAmount(parent=self)


class Wallet(QObject):
    saveTxSuccess = pyqtSignal(str)
    @pyqtProperty(bool, constant=True)
    def lightningHasDeterministicNodeId(self): return True
    @pyqtProperty(bool, constant=True)
    def lightningHasRecoverableChannels(self): return True
    @pyqtProperty(str, constant=True)
    def seedType(self): return 'segwit'
    @pyqtProperty(bool, constant=True)
    def isWatchOnly(self): return False
    @pyqtProperty(bool, constant=True)
    def canSignWithoutCosigner(self): return True
    @pyqtProperty(str, constant=True)
    def channelFundingNote(self): return ''
    @pyqtProperty(QEAmount, constant=True)
    def lightningCanSend(self): return QEAmount(parent=self)


class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self._w = Wallet()
        self._fx = Fx()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx


class Network(QObject):
    @pyqtProperty(bool, constant=True)
    def gossipMapLoading(self): return False
    @pyqtProperty(str, constant=True)
    def gossipMapNotice(self): return ''


class AppController(QObject):
    def __init__(self, scale):
        super().__init__()
        self._scale = scale
    @pyqtSlot(result=float)
    def systemFontScale(self): return self._scale
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(result=str)
    def clipboardToText(self): return ''


class ChannelOpener(QObject):  # the stand-in of QEChannelOpener: what the window reads, the calls it makes recorded
    walletChanged = pyqtSignal()
    connectStrChanged = pyqtSignal()
    amountChanged = pyqtSignal()
    validChanged = pyqtSignal()
    warningChanged = pyqtSignal()
    finalizerChanged = pyqtSignal()
    suggestionChanged = pyqtSignal()
    searchChanged = pyqtSignal()
    dataChanged = pyqtSignal()
    connectingChanged = pyqtSignal()
    connectResultChanged = pyqtSignal()
    validationError = pyqtSignal(str, str, arguments=['code', 'message'])
    conflictingBackup = pyqtSignal(str, arguments=['message'])
    channelOpening = pyqtSignal(str, arguments=['peer'])
    channelOpenError = pyqtSignal(str, arguments=['message'])
    channelOpenSuccess = pyqtSignal(str, bool, int, bool, arguments=['cid', 'has_onchain_backup', 'min_depth',
                                                                       'tx_complete'])
    authRequired = pyqtSignal(str, str, arguments=['method', 'authMessage'])

    def __init__(self, parent=None):
        super().__init__(parent)
        self._amount = QEAmount(parent=self)
        self._connect = ''
        self._wallet = None
        OPENERS.append(self)
    @pyqtProperty(QObject, notify=walletChanged)
    def wallet(self): return self._wallet
    @wallet.setter
    def wallet(self, w): self._wallet = w
    @pyqtProperty(str, notify=connectStrChanged)
    def connectStr(self): return self._connect
    @connectStr.setter
    def connectStr(self, s): self._connect = s
    @pyqtProperty(QVariant, notify=amountChanged)
    def amount(self): return self._amount
    @amount.setter
    def amount(self, a):
        self._amount.copyFrom(a)
        self.amountChanged.emit()
    @pyqtProperty(bool, notify=validChanged)
    def valid(self): return False
    @pyqtProperty(str, notify=warningChanged)
    def warning(self): return ''
    @pyqtProperty(QObject, notify=finalizerChanged)
    def finalizer(self): return None
    @pyqtProperty(bool, notify=suggestionChanged)
    def suggesting(self): return False
    @pyqtProperty('QVariantMap', notify=suggestionChanged)
    def suggestion(self): return {}
    @pyqtProperty(str, notify=suggestionChanged)
    def suggestionError(self): return ''
    @pyqtProperty(str, notify=searchChanged)
    def searchText(self): return ''
    @searchText.setter
    def searchText(self, t): pass
    @pyqtProperty(list, notify=searchChanged)
    def searchResults(self): return []
    @pyqtProperty(bool, notify=searchChanged)
    def searchIndexReady(self): return True
    @pyqtProperty(bool, notify=searchChanged)
    def searchBusy(self): return False
    @pyqtProperty(str, notify=searchChanged)
    def searchError(self): return ''
    @pyqtProperty(str, notify=searchChanged)
    def searchCompletion(self): return ''
    @pyqtProperty(list, notify=dataChanged)
    def trampolineNodeNames(self): return []
    @pyqtProperty(bool, notify=connectStrChanged)
    def connectStrValid(self): return False
    @pyqtProperty(bool, notify=connectingChanged)
    def connecting(self): return False
    @pyqtProperty(bool, notify=connectingChanged)
    def opening(self): return False
    @pyqtProperty(str, notify=connectResultChanged)
    def connectResult(self): return ''
    @pyqtProperty(str, notify=connectResultChanged)
    def connectError(self): return ''
    @pyqtSlot(str, result=bool)
    def validateConnectString(self, s): return False
    @pyqtSlot()
    def suggestPeer(self): pass
    @pyqtSlot()
    def suggestAnother(self): pass
    @pyqtSlot(int)
    def chooseSearchResult(self, i): pass
    @pyqtSlot()
    @pyqtSlot(bool)
    def connectPeer(self, allow=False): CALLS.append(('connectPeer',))
    @pyqtSlot()
    @pyqtSlot(bool)
    def openChannel(self, confirm=False): CALLS.append(('openChannel',))
    @pyqtSlot()
    def updateMaxAmount(self):
        CALLS.append(('updateMaxAmount',))
        self._amount.satsInt = args['max_sats']


OPENERS = []


class Invoice(QObject):  # the stand-in of QEInvoice for the pay page: an on-chain invoice without an amount
    @pyqtEnum
    class Type(IntEnum):
        Invalid = -1
        OnchainInvoice = 0
        LightningInvoice = 1
    @pyqtEnum
    class Status(IntEnum):
        Unpaid = 0
        Expired = 1
        Unknown = 2
        Inflight = 3
        Failed = 4
        Routing = 5
        Paid = 6
        Unconfirmed = 7
    invoiceChanged = pyqtSignal()
    statusChanged = pyqtSignal()
    amountOverrideChanged = pyqtSignal()
    def __init__(self, parent=None):
        super().__init__(parent)
        self._amount = QEAmount(parent=self)
        self._override = QEAmount(parent=self)
    @pyqtProperty(int, notify=invoiceChanged)
    def invoiceType(self): return 0
    @pyqtProperty(int, notify=statusChanged)
    def status(self): return 0
    @pyqtProperty(str, notify=statusChanged)
    def statusString(self): return ''
    @pyqtProperty(QEAmount, notify=invoiceChanged)
    def amount(self): return self._amount
    @pyqtProperty(QEAmount, notify=amountOverrideChanged)
    def amountOverride(self): return self._override
    @amountOverride.setter
    def amountOverride(self, a):
        self._override.copyFrom(a)
        self.amountOverrideChanged.emit()
    @pyqtProperty(str, notify=invoiceChanged)
    def address(self): return 'bcrt1qrah5z3w9tntl0xny3fsjkv0p35pjcwynqe63z4'
    @pyqtProperty(str, notify=invoiceChanged)
    def message(self): return ''
    @pyqtProperty(str, notify=invoiceChanged)
    def key(self): return ''
    @pyqtProperty(bool, notify=invoiceChanged)
    def canSave(self): return False
    @pyqtProperty(bool, notify=invoiceChanged)
    def canPay(self): return False
    @pyqtProperty(bool, notify=invoiceChanged)
    def isSaved(self): return False
    @pyqtProperty(str, notify=invoiceChanged)
    def userinfo(self): return ''
    @pyqtProperty(int, notify=invoiceChanged)
    def time(self): return 0
    @pyqtProperty(int, notify=invoiceChanged)
    def expiration(self): return 0
    @pyqtProperty('QVariantMap', notify=invoiceChanged)
    def lnprops(self): return {}
    @pyqtSlot()
    def updateMaxAmount(self):
        CALLS.append(('updateMaxAmount',))
        self._override.satsInt = args['max_sats']


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
for f in ('PTMono-Regular.ttf', 'PTMono-Bold.ttf'):
    QFontDatabase.addApplicationFont(os.path.join(os.path.dirname(os.path.dirname(m3dir)), 'fonts', f))
tr = Translator()
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(ChannelOpener, 'org.electrum', 1, 0, 'ChannelOpener')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')  # (as qeapp.py registers it)
qmlRegisterUncreatableType(Invoice, 'org.electrum', 1, 0, 'stand-in', 'Invoice')
engine = QQmlEngine()
ctx = engine.rootContext()
objs = [Config(args['setting']), AppController(args['phone']), Daemon(), Network()]
for name, o in zip(('Config', 'AppController', 'Daemon', 'Network'), objs):
    ctx.setContextProperty(name, o)
ctx.setContextProperty('FixedFont', 'PT Mono')
invoice = Invoice()
ctx.setContextProperty('standInInvoice', invoice)
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport QtTest\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
app.installTranslator(tr)
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)
t0 = time.monotonic()
while time.monotonic() - t0 < 0.5:
    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
    time.sleep(0.005)
results = []

def target_amount():  # the amount the page hands to the core: the opener's (Open channel) or the invoice's override
    return OPENERS[-1].amount if OPENERS else invoice.amountOverride


for g in args['gestures']:
    target_amount().isMax = False
    target_amount().satsInt = 0
    start = None
    if g['start'] == 'on':  # the switch turned on first by a real tap on its knob, where the gesture starts
        del CALLS[:]
        tap = json.loads(w.gesture(json.dumps(dict(g, kind='touch', where='knob', dx=0, dy=0, start='off'))))
        start = {'checked': tap['checked'], 'isMax': target_amount().isMax, 'calls': [list(x) for x in CALLS],
                 'amountText': tap['amountText'], 'readOnly': tap['readOnly']}
    del CALLS[:]
    r = json.loads(w.gesture(json.dumps(g)))
    r['calls'] = [list(x) for x in CALLS]
    r['isMax'] = target_amount().isMax
    r['start'] = start
    results.append(r)
print('JSON ' + json.dumps({'results': results, 'info': json.loads(w.info())}), flush=True)
os._exit(0)
'''

# the gestures and the measure every scene includes: the switch found by its label, its Flickable by walking up
_GESTURES = r'''
    TestCase { id: tc; when: false; name: 'gestures' }
    function _find(item, label) {
        if (!item)
            return null
        if (item.text === label && item.indicator !== undefined && item.checkable !== undefined)
            return item
        var kids = item.children
        for (var i = 0; i < kids.length; i++) {
            var f = _find(kids[i], label)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return _find(item.contentItem, label)
        return null
    }
    function _switch() { return _find(app.contentItem.Overlay.overlay, 'Максимум') || _find(app.contentItem, 'Максимум') }
    function _flick(item) {
        for (var p = item.parent; p; p = p.parent)
            if (p.contentY !== undefined && p.interactive !== undefined && p.flicking !== undefined)
                return p
        return null
    }
    function _point(sw, where) {
        var it = where === 'knob' ? sw.indicator : sw.contentItem
        return it.mapToItem(app.contentItem, it.width / 2, it.height / 2)
    }
    function info() {
        var sw = _switch()
        var fl = _flick(sw)
        var top = sw.mapToItem(fl.contentItem, 0, 0).y
        var maxY = Math.max(0, fl.contentHeight - fl.height)
        // where the window can stand with the whole switch in view: at its top, at its bottom, between them
        return JSON.stringify({ interactive: fl.interactive, drag: Qt.styleHints.startDragDistance,
                                inViewAtTop: top + sw.height <= fl.height, inViewAtBottom: top >= maxY,
                                swTop: top, swHeight: sw.height, flickHeight: fl.height, maxContentY: maxY })
    }
    function _drag(kind, x0, y0, dx, dy) {
        var steps = 20
        var target = app.contentItem
        if (kind === 'touch') {
            var s = tc.touchEvent(target)
            s.press(0, target, x0, y0); s.commit()
            for (var i = 1; i <= steps; i++) {
                tc.wait(8)
                s = tc.touchEvent(target); s.move(0, target, x0 + dx * i / steps, y0 + dy * i / steps); s.commit()
            }
            s = tc.touchEvent(target); s.release(0, target, x0 + dx, y0 + dy); s.commit()
        } else {
            tc.mousePress(target, x0, y0)
            for (var j = 1; j <= steps; j++) {
                tc.wait(8)
                tc.mouseMove(target, x0 + dx * j / steps, y0 + dy * j / steps)
            }
            tc.mouseRelease(target, x0 + dx, y0 + dy)
        }
        tc.wait(400)
    }
    // g: { kind: touch|mouse, where: knob|label, at: top|bottom|middle|none, dx, dy, start: off|on }; start off: the
    // switch off and the field empty (the core's amount not «max»); on: as a real tap left it (the script taps first)
    function gesture(json) {
        var g = JSON.parse(json)
        var sw = _switch()
        var fl = _flick(sw)
        if (g.kind === 'flip') {
            // track amount-units (В1, E20a): the switch off and back on in one JS turn, as BR-69's code puts a drifted
            // knob back; counts the amounts the field handed out meanwhile
            var fl0 = sw
            while (fl0 && fl0.textAsSats === undefined)
                fl0 = fl0.parent
            var handed = 0
            var count = function() { handed++ }
            fl0.textAsSatsChanged.connect(count)
            sw.checked = false
            sw.checked = true
            fl0.textAsSatsChanged.disconnect(count)
            return JSON.stringify({ checked: sw.checked, moved: 0, y: 0, x: 0, contentY: fl.contentY, state: 'flip',
                                    inView: true, amountText: fl0.text, readOnly: fl0.readOnly, handed: handed })
        }
        if (g.start !== 'on') {
            sw.checked = false
            var f0 = sw
            while (f0 && f0.textAsSats === undefined)
                f0 = f0.parent
            f0.text = ''
        }
        var maxY = Math.max(0, fl.contentHeight - fl.height)
        // the switch where the finger can reach it: the window at its top, its bottom, or between them with the whole
        // switch in view (the middle of the positions that show it)
        var top = sw.mapToItem(fl.contentItem, 0, 0).y
        var lo = Math.max(0, top + sw.height - fl.height), hi = Math.min(maxY, top)
        fl.contentY = g.at === 'bottom' ? maxY : g.at === 'middle' ? Math.round((lo + hi) / 2) : 0
        tc.wait(100)
        var p = _point(sw, g.where)
        var y0 = fl.contentY
        var inView = sw.mapToItem(fl, 0, 0).y >= 0 && sw.mapToItem(fl, 0, sw.height).y <= fl.height
        var state = !fl.interactive ? 'fits' : y0 === 0 ? 'top' : y0 === maxY ? 'bottom' : 'middle'
        _drag(g.kind, p.x, p.y, g.dx, g.dy)
        var field = sw
        while (field && field.textAsSats === undefined)
            field = field.parent
        return JSON.stringify({ checked: sw.checked, moved: fl.contentY - y0, y: p.y, x: p.x, contentY: y0,
                                state: state, inView: inView, amountText: field.text, readOnly: field.readOnly })
    }
'''

_OPEN_CHANNEL = r'''
ApplicationWindow {
    id: app
    width: 360
    height: %HEIGHT%
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    OpenChannelDialog { id: dialog; Component.onCompleted: open() }
%GESTURES%
}
'''

_PAY = r'''
ApplicationWindow {
    id: app
    width: 360
    height: %HEIGHT%
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    InvoicePage { id: page; anchors.fill: parent; invoice: standInInvoice; Component.onCompleted: _editmode = true }
%GESTURES%
}
'''


def run(scene, setting, phone, gestures, height=740):
    text = scene.replace('%GESTURES%', _GESTURES).replace('%HEIGHT%', str(height))
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': setting, 'phone': phone, 'ru': [[c, s, t] for (c, s), t in RU.items()],
                'gestures': gestures, 'max_sats': MAX_SATS}
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=300)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    out['log'] = proc.stderr[-4000:]
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


def _g(kind, where, at, dx, dy, start='off'):
    return {'kind': kind, 'where': where, 'at': at, 'dx': dx, 'dy': dy, 'start': start}


SWIPE = 300  # px of the finger's way, up (-) or down (+)
DRIFT = 30  # px sideways on the way: more than the drag distance of the offscreen platform (asserted below)

# (page, scale name, setting, phone, window height) -> the states the window can stand in with the whole switch in view
# (measured by the scene's info() at 1ceaaa158 and asserted below): the content fits (no scrolling at all), or it is
# taller than the window — at its top / its bottom / between them
CASES = {
    ('open channel', 'x1', 100, 1.0, 740): ('fits',),  # at 100 % the content fits a 360 x 740 window
    ('open channel', 'x1', 100, 1.0, 420): ('bottom', 'middle'),  # a lower window: the content scrolls
    ('open channel', 'x4', 200, 2.0, 740): ('bottom', 'middle'),  # (the amount is near the end of the content)
    ('pay', 'x1', 100, 1.0, 740): ('fits',),
    # (the amount is near the beginning; the unit's row under the field puts Max on a third row, not whole in view at
    # the top: track amount-units, E12)
    ('pay', 'x4', 200, 2.0, 740): ('middle',),
    # (fix round 1, review B3: a taller window, 840, brings the whole switch into view at the top again — swTop 448 +
    # 90 <= 612 — so a swipe on Max at x4 with the window at its top is measured again)
    ('pay', 'x4', 200, 2.0, 840): ('top', 'middle'),
}
SCENES = {'open channel': _OPEN_CHANNEL, 'pay': _PAY}


def _swipes(states):
    """the vertical swipes started on the switch: in every state, both ways, touch and mouse, knob and label, and a
    swipe that drifts sideways on the way"""
    out = []
    for at in states:
        for dy in (-SWIPE, SWIPE):
            out += [_g('touch', 'knob', at, 0, dy), _g('touch', 'label', at, 0, dy), _g('mouse', 'knob', at, 0, dy),
                    _g('touch', 'knob', at, DRIFT, dy)]
    return out


def _swipes_on(states):
    """the vertical swipes started on a switch that is ON: in every state, both ways, touch and mouse, knob and label,
    and a swipe that drifts to the left (towards «off») on the way, touch and mouse"""
    out = []
    for at in states:
        for dy in (-SWIPE, SWIPE):
            out += [_g('touch', 'knob', at, 0, dy, 'on'), _g('touch', 'label', at, 0, dy, 'on'),
                    _g('mouse', 'knob', at, 0, dy, 'on'), _g('touch', 'knob', at, -DRIFT, dy, 'on'),
                    _g('mouse', 'knob', at, -DRIFT, dy, 'on')]
    return out


def ON(name):
    return {'checked': True, 'isMax': True, 'calls': [['updateMaxAmount']], 'amountText': MAX_TEXT[name],
            'readOnly': True}


class TestSwipeOnMaxDoesNotToggle(unittest.TestCase):

    def _assert_window(self, r, g):
        # at an end the window cannot move that way, nor at all when the content fits (where the defect lived): it
        # stays; else it moves with the finger (a swipe up: contentY grows)
        blocked = (r['state'] == 'fits' or (r['state'] == 'top' and g['dy'] > 0)
                   or (r['state'] == 'bottom' and g['dy'] < 0))
        if blocked:
            self.assertEqual(r['moved'], 0, r)
        else:
            self.assertNotEqual(r['moved'], 0, r)
            self.assertEqual(r['moved'] > 0, g['dy'] < 0, r)

    def test_a_vertical_swipe_started_on_the_switch_leaves_it_off(self):
        for (page, name, setting, phone, height), states in CASES.items():
            gestures = _swipes(['top' if at == 'fits' else at for at in states])
            out = run(SCENES[page], setting, phone, gestures, height=height)
            self.assertGreater(DRIFT, out['info']['drag'])  # the drift is a real sideways drag
            self.assertEqual(len(out['results']), len(gestures))
            # the states the case leaves out cannot be reached with the whole switch in view (fix round 1, review A F3)
            info, fits = out['info'], states == ('fits',)
            self.assertEqual((info['interactive'], info['inViewAtTop'], info['inViewAtBottom']),
                             (not fits, fits or 'top' in states, fits or 'bottom' in states), (page, name, info))
            for g, r in zip(gestures, out['results']):
                with self.subTest(page=page, scale=name, height=height, gesture=g):
                    expected_state = 'fits' if states == ('fits',) else g['at']
                    self.assertEqual(r['state'], expected_state, r)  # the state is produced, not guarded on
                    self.assertEqual(r['inView'], True, r)  # the finger lands on the switch
                    self.assertEqual(r['checked'], False, r)
                    self.assertEqual(r['isMax'], False, r)  # the amount handed to the core is not «max»
                    self.assertEqual(r['calls'], [], r)  # no max amount asked for
                    self.assertEqual(r['amountText'], '', r)  # the amount field is not filled
                    self.assertEqual(r['readOnly'], False, r)
                    self._assert_window(r, g)

    def test_a_vertical_swipe_started_on_an_on_switch_leaves_it_on(self):
        for (page, name, setting, phone, height), states in CASES.items():
            gestures = _swipes_on(['top' if at == 'fits' else at for at in states])
            out = run(SCENES[page], setting, phone, gestures, height=height)
            self.assertEqual(len(out['results']), len(gestures))
            for g, r in zip(gestures, out['results']):
                with self.subTest(page=page, scale=name, height=height, gesture=g):
                    # the state is produced: a real tap turned the switch on, the core's amount «max», the max shown
                    self.assertEqual(r['start'], ON(name), r)
                    expected_state = 'fits' if states == ('fits',) else g['at']
                    self.assertEqual(r['state'], expected_state, r)
                    self.assertEqual(r['inView'], True, r)
                    self.assertEqual(r['checked'], True, r)  # still on
                    self.assertEqual(r['isMax'], True, r)  # the amount handed to the core is still «max»
                    self.assertEqual(r['calls'], [], r)  # nothing asked again
                    self.assertEqual(r['amountText'], MAX_TEXT[name], r)  # the field keeps the maximum
                    self.assertEqual(r['readOnly'], True, r)
                    self._assert_window(r, g)


class TestMaxPutBackKeepsTheMaximum(unittest.TestCase):
    """Track amount-units (В1, plan check E20a): a switch that is ON, turned off and back on in one JS turn (what the
    code of BR-69 does to a knob dragged sideways): the amount handed to the core stays «max» and the amount field
    hands no amount out meanwhile (its read-only state changed, its text did not)."""

    def test_off_and_on_in_one_turn(self):
        flip = _g('flip', 'knob', 'top', 0, 0, 'on')
        for page in ('open channel', 'pay'):
            out = run(SCENES[page], 100, 1.0, [flip])
            (r,) = out['results']
            with self.subTest(page=page):
                self.assertEqual(r['start'], ON('x1'), r)
                self.assertEqual((True, True, 0, MAX_TEXT['x1']),
                                 (r['checked'], r['isMax'], r['handed'], r['amountText']), r)


class TestTapStillToggles(unittest.TestCase):

    def test_a_tap_and_a_sideways_drag_of_the_knob_toggle_as_before(self):
        for (page, name, setting, phone, height), states in CASES.items():
            at = 'top' if states[0] == 'fits' else states[0]
            gestures = [_g('touch', 'knob', at, 0, 0), _g('touch', 'knob', at, 0, 0, 'on'),
                        _g('mouse', 'label', at, 0, 0), _g('touch', 'knob', at, 2 * DRIFT, 0)]
            out = run(SCENES[page], setting, phone, gestures, height=height)
            on, off, mouse_on, knob_on = out['results']
            with self.subTest(page=page, scale=name, height=height):
                self.assertEqual([r['inView'] for r in out['results']], [True] * 4)
                for r in (on, mouse_on, knob_on):  # turned on: the amount is «max», the max asked for once and shown
                    self.assertEqual(r['checked'], True, r)
                    self.assertEqual(r['isMax'], True, r)
                    self.assertEqual(r['calls'], [['updateMaxAmount']], r)
                    self.assertEqual(r['amountText'], MAX_TEXT[name], r)
                    self.assertEqual(r['readOnly'], True, r)
                # a tap on an «on» switch turns it off: the switch turned on first by a real tap (the core at «max»)
                self.assertEqual(off['start'], ON(name), off)
                self.assertEqual(off['checked'], False, off)
                self.assertEqual(off['isMax'], False, off)
                self.assertEqual(off['calls'], [], off)
                self.assertEqual(off['readOnly'], False, off)


if __name__ == '__main__':
    unittest.main()
