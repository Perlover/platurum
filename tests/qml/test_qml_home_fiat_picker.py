"""Platurum, track fiat-home (BR-313; plan v2 D6, D7, D8, §4 + plan v3 D6 + edit E1): the home card's ▼ and the
currency sheet, and the OPENING of the wallet that may switch the currency — asked of Python only when the home screen
shows with nothing over it.

Behaviour: the REAL HomeTab.qml and CurrencySheet.qml (and the real M3Dialog / M3BottomSheet over them) in an
application window as the app's — a StackView whose root page holds the tab (app.stack), app.activeDialogs, the
overlay — offscreen Qt, the app's Material style, Roboto; the REAL QEConfig and the REAL QEFX over a stand-in FxThread
(no network: made-up rates, a real exchange class as the provider), the countries from a made-up source on the Android
branch. QEFX.followCountry is counted (then runs). Fingers are QtTest touch events.
- TestOpening (I1, the gate): O1 the tab created by a load, O2 a wallet loaded, O1b back to the front — one call each;
  O3 a dialog closing at the load — none during its exit, one after; O4 a dialog opened by the same load — none while
  it is up, one after; O4b two chained ones — one call, between them; O5 a NEW window while waiting — none, ever; O6
  another tab; O7 a page pushed; O8 the app away; O9 no wallet; O10 back to the front onto a window fully open; O11 onto
  one opening; O12 a front arm refused drops the waiting load; E1 load and front in one turn — the load waits, one call;
  O13 a non-modal popup while waiting — none.
- TestPicker (the ▼, lens 2): P1 shown only with fiat on and the figures shown; P2 a press on ▼ (its centre, 2 dp under
  its line) opens the sheet, not «Wallet balance»; P3 a press on the total's digits and on the card's empty corner opens
  «Wallet balance», no sheet; P4 a swipe from ▼ opens nothing; P9 its press area 40 dp high at 100 %, never over the
  total; P7 360 dp at 150 % with a long RUB total — the line wraps, nothing cut, ▼ shown.
- TestSheet: P5 the rows (where now, home, a divider, the rest by code; the current one checked), a pick — the
  currency and the country recorded; P8 (F2) the home card shows the new currency's figures at once, no quote event.
- TestSettingsRow: P6 the REAL SettingsTab's currency row hands its pick to pickCurrency (the country is recorded).
Expected values: literals by hand (made-up rates, the plan's rows), never the code's own.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
APPROX = chr(0x2248) + chr(0xa0)

_DRIVER = r'''
import json, os, sys, time
from decimal import Decimal
sys.path.insert(0, sys.argv[1])
args = json.loads(open(sys.argv[2], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QCoreApplication, QEvent, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum import constants
constants.BitcoinRegtest.set_as_network()
from electrum import exchange_rate
from electrum.simple_config import SimpleConfig
from electrum.exchange_rate import FxThread
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qefx import QEFX
from electrum.gui.qml.qetypes import QEAmount

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
messages = []
from PyQt6.QtCore import qInstallMessageHandler
qInstallMessageHandler(lambda _t, _c, text: messages.append(text))

class Dummy(QObject):
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')

config = SimpleConfig({'electrum_path': args['tmp']})
config.BTC_AMOUNTS_DECIMAL_POINT = 0
config.GUI_QML_M3_THEME = 'light'
config.FX_USE_EXCHANGE_RATE = True
config.FX_CURRENCY = args.get('currency', 'EUR')
config.FX_COUNTRY = args.get('recorded', 'CZ')
qeconfig = QEConfig(config)
RATES = {k: Decimal(v) for k, v in args['rates'].items()}

class StandFxThread(FxThread):
    """FxThread without its network job; its on_quotes does NOTHING (no quote event ever comes: F2)"""
    def __init__(self, config):
        self.config = config
        self.ccy = self.get_currency()
        self.exchange = exchange_rate.CoinGecko(None, None)
    def exchange_rate(self):
        if not self.is_enabled():
            return Decimal('NaN')
        return RATES.get(self.ccy, Decimal('NaN'))
    def trigger_update(self):
        pass
    def on_quotes(self, *, received_new_data=False):
        pass

class Source:
    def __init__(self, network, sim):
        self.network_cc, self.sim_cc = network, sim
    def network(self): return self.network_cc
    def sim(self): return self.sim_cc
    def locale_region(self): return ''
    def display_name(self, cc): return 'name-of-' + cc

calls = []   # each followCountry call: what was on the screen then

class CountingQEFX(QEFX):
    @pyqtSlot()
    def followCountry(self):
        calls.append(json.loads(w.snapshot()))
        super().followCountry()

fxthread = StandFxThread(config)
source = Source(*args.get('countries', ['DE', 'CZ']))
qefx = CountingQEFX(fxthread, config, country_source=source, is_android=True)

class StubWallet(QObject):
    balanceChanged = pyqtSignal()
    synchronizingChanged = pyqtSignal()
    away = False
    def __init__(self):
        super().__init__()
        self._a = {k: QEAmount(amount_sat=0, parent=self) for k in ('c', 'l', 't', 's', 'r')}
    def set(self, sums):
        for k, v in zip(('c', 'l', 't', 's', 'r'), sums):
            self._a[k].satsInt = v
        self.balanceChanged.emit()
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return True
    @pyqtProperty(bool, notify=synchronizingChanged)
    def synchronizing(self): return self.away
    @pyqtProperty(str, notify=synchronizingChanged)
    def synchronizingProgress(self): return 'Synchronizing' if self.away else ''
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def confirmedBalance(self): return self._a['c']
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningBalance(self): return self._a['l']
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def totalBalance(self): return self._a['t']
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanSend(self): return self._a['s']
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanReceive(self): return self._a['r']
    # BR-540 (receive-parts-ui D1): the tile's «↙» is M; one channel here, M = X (the same object)
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanReceiveParts(self): return self._a['r']
    @pyqtProperty(QObject, constant=True)
    def historyModel(self): return None

class Daemon(QObject):
    walletLoaded = pyqtSignal()
    currentWalletChanged = pyqtSignal()
    def __init__(self, wallet, fx):
        super().__init__()
        self._w, self._fx = wallet, fx
    @pyqtProperty(QObject, notify=currentWalletChanged)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx

class Network(QObject):
    statusChanged = pyqtSignal()
    away = False
    @pyqtProperty(bool, notify=statusChanged)
    def isConnected(self): return not self.away
    @pyqtProperty(str, notify=statusChanged)
    def serverStatus(self): return 'Disconnected' if self.away else 'Connected'
    @pyqtProperty(int, constant=True)
    def gossipSyncProgress(self): return -1
    @pyqtProperty(int, constant=True)
    def chaintips(self): return 1
    @pyqtProperty('QVariantMap', constant=True)
    def proxy(self): return {'enabled': False}
    @pyqtProperty(str, constant=True)
    def networkName(self): return 'regtest'
    @pyqtProperty(bool, constant=True)
    def isTestNet(self): return False
    @pyqtProperty(bool, constant=True)
    def isLagging(self): return False
    @pyqtProperty(str, constant=True)
    def gossipMapNotice(self): return ''
    @pyqtProperty(bool, constant=True)
    def gossipMapLoading(self): return False

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(str, result=bool)
    def isPluginEnabled(self, _name): return False
    @pyqtSlot()
    def haptic(self): pass

wallet = StubWallet()
daemon = Daemon(wallet, qefx)
engine = QQmlEngine()
ctx = engine.rootContext()
keep = [AppController(), Network()]
for name, obj in (('Config', qeconfig), ('AppController', keep[0]), ('Daemon', daemon), ('Network', keep[1])):
    ctx.setContextProperty(name, obj)
ctx.setContextProperty('FixedFont', 'PT Mono')
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       'import QtTest\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + args['scene'])
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)

def settle(s):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

STATES = {'suspended': 0, 'hidden': 1, 'inactive': 2, 'active': 4}  # Qt::ApplicationState
_call = []
def set_app_state(name):
    """the state as the system sets it: the platform's call, synchronous delivery (as test_qml_icon_themes)"""
    if not _call:
        import ctypes, glob
        import PyQt6
        lib = None
        own = sorted(glob.glob(os.path.join(os.path.dirname(PyQt6.__file__), 'Qt6', 'lib', 'libQt6Gui.so*')))
        for path in own + ['libQt6Gui.so.6']:
            try:
                lib = ctypes.CDLL(path)
                break
            except OSError:
                continue
        call = getattr(lib, '_ZN22QWindowSystemInterface29handleApplicationStateChanged'
                            'INS_19SynchronousDeliveryEEEvN2Qt16ApplicationStateEb')
        call.argtypes = [ctypes.c_int, ctypes.c_bool]
        call.restype = None
        _call.append(call)
    _call[0](STATES[name], False)

def load():
    daemon.walletLoaded.emit()

def front():
    qefx.openingDue.emit()

def state():
    return dict(calls=len(calls), pushed=json.loads(w.pushedJson()), sheet=w.sheetShown(),
                currency=config.FX_CURRENCY, country=config.FX_COUNTRY)

out = {}
qeconfig.m3TextScale = args.get('setting', 100)
w.setProperty('width', args.get('width', 360))
wallet.set(args.get('sums', [21_000, 21_000, 42_000, 20_790, 21_000]))
settle(0.4)                         # the window is in front now
set_app_state('active')
settle(0.2)
w.start()                           # the root page with the tab: as Wallets.qml replaceRoot after a load
settle(0.8)
out['created'] = state()            # O1

def step(name, fn, *waits):
    """fn runs (one Python turn: no event between its calls), then the calls are read after each wait"""
    base = len(calls)
    fn()
    seen = []
    for s in waits:
        settle(s)
        seen.append(len(calls) - base)
    out[name] = {'seen': seen, 'snap': calls[base:]}

mode = args['mode']
if mode == 'opening':
    step('O2', load, 0.6)
    step('O1b', front, 0.6)
    w.openDialog('a'); settle(0.6)
    step('O3', lambda: (w.closeDialog('a'), load()), 0.05, 0.8)
    step('O4', lambda: (load(), w.openDialog('b')), 0.8)
    step('O4-after', lambda: w.closeDialog('b'), 0.8)
    step('O4b', lambda: (load(), w.openChained()), 0.8)
    step('O4b-after', lambda: w.closeDialog('c1'), 0.8)
    step('O4b-end', lambda: w.closeDialog('c2'), 0.8)
    w.openDialog('a'); settle(0.6)
    step('O5', lambda: (w.closeDialog('a'), load()), 0.05)
    step('O5-new', lambda: w.openDialog('n'), 0.8)
    step('O5-after', lambda: w.closeDialog('n'), 0.8)
    w.openDialog('a'); settle(0.6)
    step('O6', lambda: (w.closeDialog('a'), load()), 0.05)
    step('O6-tab', lambda: w.setTabShown(False), 0.8)
    step('O6-back', lambda: w.setTabShown(True), 0.8)
    w.openDialog('a'); settle(0.6)
    step('O7', lambda: (w.closeDialog('a'), load()), 0.05)
    step('O7-page', lambda: w.pushPage2(), 0.8)
    step('O7-pop', lambda: w.popPage2(), 0.8)
    set_app_state('inactive'); settle(0.2)
    step('O8', front, 0.6)
    step('O8-back', lambda: set_app_state('active'), 0.6)     # a real return: QEFX's own follower → one call
    w.openDialog('a'); settle(0.6)
    step('O8b', lambda: (w.closeDialog('a'), load()), 0.05)
    step('O8b-away', lambda: set_app_state('inactive'), 0.8)
    step('O8b-back', lambda: set_app_state('active'), 0.8)    # its own return: one call (a new opening)
    w.openDialog('d'); settle(0.6)
    step('O10', front, 0.6)
    step('O10-after', lambda: w.closeDialog('d'), 0.8)
    step('O11', lambda: (w.openDialog('e'), front()), 0.8)
    step('O11-after', lambda: w.closeDialog('e'), 0.8)
    w.openDialog('a'); settle(0.6)
    step('O12', lambda: (w.closeDialog('a'), load()), 0.05)
    step('O12-front', front, 0.8)
    w.openDialog('a'); settle(0.6)
    step('E1', lambda: (w.closeDialog('a'), load(), front()), 0.05, 0.8)
    w.openDialog('a'); settle(0.6)
    step('O13', lambda: (w.closeDialog('a'), load()), 0.05)
    step('O13-popup', lambda: w.openPopup(), 0.8)
    step('O13-after', lambda: w.closePopup(), 0.8)
    w.openDialog('a'); settle(0.6)
    step('E1r', lambda: (w.closeDialog('a'), front(), load()), 0.05, 0.8)
    step('O9', lambda: (setattr(daemon, '_w', None), daemon.currentWalletChanged.emit(), load()), 0.8)
elif mode == 'picker':
    out['line'] = json.loads(w.pickerState())
    for name, fn in (('fiatOff', lambda: setattr(qefx, 'enabled', False)), ('fiatOn', lambda: setattr(qefx, 'enabled', True)),
                     ('offline', lambda: (setattr(keep[1], 'away', True), keep[1].statusChanged.emit())),
                     ('online', lambda: (setattr(keep[1], 'away', False), keep[1].statusChanged.emit())),
                     ('sync', lambda: (setattr(wallet, 'away', True), wallet.synchronizingChanged.emit())),
                     ('synced', lambda: (setattr(wallet, 'away', False), wallet.synchronizingChanged.emit()))):
        fn(); settle(0.3)
        out[name] = json.loads(w.pickerState())['shown']
    for name, how in args['taps']:
        w.resetPushed()
        if how == 'swipe':
            w.swipeFrom(name)
        else:
            w.tapAt(name)
        settle(0.6)
        out['tap-' + name + '-' + how] = state()
        w.closeSheets(); settle(0.6)
elif mode == 'sheet':
    out['before'] = json.loads(w.cardTexts())
    w.tapAt('picker'); settle(0.8)
    out['rows'] = json.loads(w.sheetRows())
    w.tapRow(args['pick']); settle(0.8)
    out['after'] = state()
    out['afterTexts'] = json.loads(w.cardTexts())
elif mode == 'current':   # fix1 (review B2, B3)
    w.tapAt('picker'); settle(0.9)
    out['vis'] = json.loads(w.currentVisible())
    if args.get('how') == 'tap':
        w.tapRow(config.FX_CURRENCY)
    elif args.get('how') == 'swipe':
        w.swipeRow(config.FX_CURRENCY)
    settle(0.8)
    out['after'] = state()
elif mode == 'settings':
    w.settingsPick(args['pick']); settle(0.4)
    out['after'] = state()
elif mode == 'frames':   # evidence only (no cell): the card with ▼ and the sheet, as PNG in args['frames_dir']
    from PyQt6 import sip
    from PyQt6.QtQuick import QQuickWindow
    win = sip.cast(w, QQuickWindow)
    qeconfig.m3Theme = args.get('theme', 'light')
    settle(0.6)
    win.grabWindow().save(os.path.join(args['frames_dir'], args['name'] + '-card.png'))
    w.tapAt('picker'); settle(0.9)
    win.grabWindow().save(os.path.join(args['frames_dir'], args['name'] + '-sheet.png'))
    out['rows'] = json.loads(w.sheetRows())
out['messages'] = sorted(set(x for x in messages if 'pipewire' not in x))
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 1000
    visible: true
    color: m3.surface
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn
    Material.accent: m3.primary
    font.pixelSize: m3.scaled(15)
    property var routes: ({ balanceDetails: 'balanceDetails', receiveRequests: 'r', invoices: 'i', networkOverview: 'n' })
    property var pushed: []
    function pushPage(page, props) { pushed.push(page) }
    function pushPageOnRoot(page, props) { pushed.push(page) }
    function explainMoney(topic, replace, channelid, invoice) { pushed.push('explain:' + topic) }
    function pushedJson() { return JSON.stringify(pushed) }
    function resetPushed() { pushed = [] }

    property alias stack: mainStack
    StackView { id: mainStack; anchors.fill: parent }
    Component {
        id: rootPage
        Item {
            readonly property bool m3WalletRoot: true
            property alias tab: homeTab
            HomeTab { id: homeTab; anchors.fill: parent }
        }
    }
    Component { id: plainPage; Item {} }
    function start() { mainStack.push(rootPage, {}, StackView.Immediate) }
    function tab() { return mainStack.get(0).tab }
    function setTabShown(on) { tab().visible = on }
    function pushPage2() { mainStack.push(plainPage, {}, StackView.Immediate) }
    function popPage2() { mainStack.pop(StackView.Immediate) }

    // windows over the home screen: real M3Dialogs by name
    property var dialogs: ({})
    property bool c2Made: false
    Component { id: dialogComponent; M3Dialog { title: 'A window'; text: 'over the home screen' } }
    function openDialog(name) {
        var d = dialogComponent.createObject(app)
        dialogs[name] = d
        d.closed.connect(function() { d.destroy() })
        d.open()
    }
    function closeDialog(name) { dialogs[name].close() }
    // two chained, as main.qml's startup warnings: the second opens on the first's `closed`
    function openChained() {
        c2Made = false
        var d = dialogComponent.createObject(app)
        dialogs['c1'] = d
        d.closed.connect(function() {
            c2Made = true
            openDialog('c2')
            d.destroy()
        })
        d.open()
    }
    Popup { id: plainPopup; modal: false; x: 10; y: 10; width: 100; height: 60 }
    function openPopup() { plainPopup.open() }
    function closePopup() { plainPopup.close() }

    function _popups() {
        var n = 0, kids = Overlay.overlay.children
        for (var i = 0; i < kids.length; i++)
            if (kids[i].visible && String(kids[i]).indexOf('QQuickPopupItem') === 0)
                n++
        return n
    }
    function snapshot() {
        return JSON.stringify({ popups: _popups(), dialogs: activeDialogs.length, depth: mainStack.depth, c2Made: c2Made })
    }

    // ---- the ▼ and the card
    TestCase { id: tc; when: false; name: 'fingers' }
    function find(item, name) {
        if (!item)
            return null
        if (item.objectName === name)
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = find(kids[i], name)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return find(item.contentItem, name)
        return null
    }
    function all(item, pred, acc) {
        if (!item)
            return acc
        if (pred(item))
            acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            all(kids[i], pred, acc)
        return acc
    }
    function shown(item) {
        for (var p = item; p; p = p.parent)
            if (!p.visible || p.opacity === 0)
                return false
        return true
    }
    function rect(item) {
        var p = item.mapToItem(null, 0, 0)
        return { x: p.x, y: p.y, width: item.width, height: item.height }
    }
    function picker() { return find(tab(), 'homeFiatPicker') }
    function hero() { return all(tab(), function(x) { return x.amountRole === 'amountHero' }, [])[0] }
    function card() {
        var c = find(tab(), 'homeCardTap').parent
        while (c && c.clickable === undefined)
            c = c.parent
        return c
    }
    function fiatLabel() {
        return all(card(), function(x) { return x.role === 'bodyLarge' && x.text !== undefined && x.lineCount !== undefined }, [])[0]
    }
    function pickerState() {
        var b = picker(), h = hero(), label = fiatLabel()
        var icon = all(b.parent, function(x) { return x.iconName === 'expand_more' }, [])[0]
        return JSON.stringify({ shown: shown(b), button: rect(b), hero: rect(h), heroDigits: rect(h.children[0]),
                                label: rect(label), labelLines: label.lineCount, labelCut: label.truncated,
                                labelText: label.text, icon: rect(icon), iconShown: shown(icon), card: rect(card()),
                                name: b.text })
    }
    function cardTexts() {
        var label = fiatLabel()
        var fiats = all(card(), function(x) { return x.objectName && x.objectName.indexOf('homeFiat') === 0
                                                  && x.amountItem !== undefined && shown(x) }, [])
        return JSON.stringify({ total: label.text,
                                parts: fiats.map(function(x) { return [x.objectName, x.amountItem.text, x.unitItem.text] }) })
    }
    // a point by name: the ▼'s centre, 2 dp under its line, the total's lowest digits' row, the card's empty corner
    function point(name) {
        var b = rect(picker()), d = rect(hero().children[0]), c = rect(card()), l = rect(fiatLabel())
        if (name === 'picker')
            return [b.x + b.width / 2, l.y + l.height / 2]
        if (name === 'underLine')
            return [b.x + b.width / 2, l.y + l.height + 2]
        if (name === 'heroDigits')
            return [d.x + d.width / 2, d.y + d.height - 3]
        if (name === 'cardCorner')
            return [c.x + c.width - 12, c.y + 12]
        return null
    }
    function tapAt(name) {
        var p = point(name), target = app.contentItem
        var s = tc.touchEvent(target)
        s.press(0, target, p[0], p[1]); s.commit()
        tc.wait(30)
        s = tc.touchEvent(target); s.release(0, target, p[0], p[1]); s.commit()
    }
    function swipeFrom(name) {
        var p = point(name), target = app.contentItem
        var s = tc.touchEvent(target)
        s.press(0, target, p[0], p[1]); s.commit()
        for (var i = 1; i <= 8; i++) {
            tc.wait(16)
            s = tc.touchEvent(target); s.move(0, target, p[0], p[1] + 6 * i); s.commit()
        }
        s = tc.touchEvent(target); s.release(0, target, p[0], p[1] + 48); s.commit()
    }
    function sheets() {
        return all(Overlay.overlay, function(x) { return x.objectName === 'currencySheetList' && shown(x) }, [])
    }
    function sheetShown() { return sheets().length }
    function closeSheets() {
        for (var i = 0; i < activeDialogs.length; i++)
            activeDialogs[i].close()
    }
    function sheetRows() {
        var list = sheets()[0]
        var out = []
        for (var i = 0; i < list.count; i++) {
            list.positionViewAtIndex(i, ListView.Contain)
            var row = list.itemAtIndex(i)
            var radio = all(row, function(x) { return x.objectName && x.objectName.indexOf('currencyRow_') === 0 }, [])[0]
            var divider = all(row, function(x) { return x.objectName === 'currencySheetDivider' }, [])[0]
            out.push([radio.headline, radio.supporting, radio.checked, divider ? divider.visible : false])
        }
        list.positionViewAtIndex(0, ListView.Beginning)
        return JSON.stringify(out)
    }
    // the checked row of the sheet as it opened (nothing scrolled): its place in the list's view (index -1: not made)
    function currentVisible() {
        var list = sheets()[0]
        for (var i = 0; i < list.count; i++) {
            var it = list.itemAtIndex(i)
            if (!it)
                continue
            var radio = all(it, function(x) { return x.objectName && x.objectName.indexOf('currencyRow_') === 0 }, [])[0]
            if (radio && radio.checked)
                return JSON.stringify({ index: i, y: it.y, h: it.height, contentY: list.contentY, height: list.height,
                                        count: list.count, code: radio.headline })
        }
        return JSON.stringify({ index: -1, contentY: list.contentY, height: list.height, count: list.count })
    }
    // a finger that starts on the row of `code` (where it is now) and moves 24 dp down — released still on the row, so
    // Qt emits clicked (a swipe released outside it would emit nothing and test nothing)
    function swipeRow(code) {
        var list = sheets()[0]
        for (var i = 0; i < list.count; i++) {
            var row = list.itemAtIndex(i)
            var radio = row ? all(row, function(x) { return x.objectName === 'currencyRow_' + code }, [])[0] : null
            if (radio) {
                var p = radio.mapToItem(null, radio.width / 2, radio.height / 2), target = app.contentItem
                var s = tc.touchEvent(target)
                s.press(0, target, p.x, p.y); s.commit()
                for (var k = 1; k <= 6; k++) {
                    tc.wait(16)
                    s = tc.touchEvent(target); s.move(0, target, p.x, p.y + 4 * k); s.commit()
                }
                s = tc.touchEvent(target); s.release(0, target, p.x, p.y + 24); s.commit()
                return
            }
        }
    }
    function tapRow(code) {
        var list = sheets()[0]
        for (var i = 0; i < list.count; i++) {
            list.positionViewAtIndex(i, ListView.Contain)
            var row = list.itemAtIndex(i)
            var radio = all(row, function(x) { return x.objectName === 'currencyRow_' + code }, [])[0]
            if (radio) {
                tc.wait(50)
                var p = radio.mapToItem(null, radio.width / 2, radio.height / 2), target = app.contentItem
                var s = tc.touchEvent(target)
                s.press(0, target, p.x, p.y); s.commit()
                tc.wait(30)
                s = tc.touchEvent(target); s.release(0, target, p.x, p.y); s.commit()
                return
            }
        }
    }
}
'''

_SETTINGS_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    property var pushed: []
    function pushedJson() { return JSON.stringify(pushed) }
    function sheetShown() { return 0 }
    function snapshot() { return '{}' }
    function start() { }
    SettingsTab { id: settings; anchors.fill: parent }
    function find(item, headline) {
        if (!item)
            return null
        if (item.headline !== undefined && item.headline === headline && item.model !== undefined)
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = find(kids[i], headline)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return find(item.contentItem, headline)
        return null
    }
    // the person's pick in the currency row (its signal, as its options dialog emits it)
    function settingsPick(code) { find(settings, 'Currency').selected(code) }
}
'''

# made-up rates (NOT market data): 1 BTC = 87 654.32 EUR; 1 BTC = 2 000 000 CZK; 1 BTC = 8 123 456.78 RUB
RATES = {'EUR': '87654.32', 'CZK': '2000000', 'RUB': '8123456.78', 'USD': '91234.56'}


def _run(mode, scene=_SCENE, **kw):
    tmp = tempfile.mkdtemp(prefix='fiat-picker-')
    try:
        a = dict(mode=mode, rates=RATES, m3=M3, scene=scene, tmp=tmp, **kw)
        path = os.path.join(tmp, 'args.json')
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(a, fh)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material', QT_SCALE_FACTOR='2.625')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, path], capture_output=True, text=True, env=env,
                              timeout=600, cwd=ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        err = '\n'.join(x for x in proc.stderr.splitlines() if ' | D | ' not in x and ' | I | ' not in x)
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {err[-6000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


class TestOpening(unittest.TestCase):
    """I1, the gate of the opening (plan v2 D6, v3 D6, E1): followCountry is asked only with the home screen showing and
    nothing over it — the number of calls after each step, by hand. The made-up network country DE and the recorded
    CZ: a call switches to EUR (already the currency: only the country is recorded)"""

    @classmethod
    def setUpClass(cls):
        cls.out = _run('opening')

    def seen(self, name):
        return self.out[name]['seen']

    def test_o1_o2_o1b_one_call_each(self):
        self.assertEqual(1, self.out['created']['calls'])
        self.assertEqual([1], self.seen('O2'))
        self.assertEqual([1], self.seen('O1b'))

    def test_o3_a_dialog_closing_at_the_load(self):
        """during its exit (50 ms) none; after it has left, one — with no window up then"""
        self.assertEqual([0, 1], self.seen('O3'))
        self.assertEqual({'popups': 0, 'dialogs': 0, 'depth': 1}, {k: self.out['O3']['snap'][0][k]
                                                                    for k in ('popups', 'dialogs', 'depth')})

    def test_o4_a_dialog_opened_by_the_same_load(self):
        self.assertEqual(([0], [1]), (self.seen('O4'), self.seen('O4-after')))

    def test_o4b_chained_dialogs(self):
        """one call, made after the first left and before the second was made (F12: harmless, between them)"""
        self.assertEqual(([0], [1], [0]), (self.seen('O4b'), self.seen('O4b-after'), self.seen('O4b-end')))
        self.assertEqual(False, self.out['O4b-after']['snap'][0]['c2Made'])

    def test_o5_a_new_window_while_waiting(self):
        self.assertEqual(([0], [0], [0]), (self.seen('O5'), self.seen('O5-new'), self.seen('O5-after')))

    def test_o6_another_tab(self):
        self.assertEqual(([0], [0], [0]), (self.seen('O6'), self.seen('O6-tab'), self.seen('O6-back')))

    def test_o7_a_page_pushed(self):
        self.assertEqual(([0], [0], [0]), (self.seen('O7'), self.seen('O7-page'), self.seen('O7-pop')))

    def test_o8_the_app_away(self):
        """away: no call; its real return (the system's state call, QEFX's own follower) is an opening: one"""
        self.assertEqual(([0], [1]), (self.seen('O8'), self.seen('O8-back')))
        self.assertEqual(([0], [0], [1]), (self.seen('O8b'), self.seen('O8b-away'), self.seen('O8b-back')))

    def test_o9_no_wallet(self):
        self.assertEqual([0], self.seen('O9'))

    def test_o10_back_onto_a_window_fully_open(self):
        self.assertEqual(([0], [0]), (self.seen('O10'), self.seen('O10-after')))

    def test_o11_back_onto_a_window_opening(self):
        self.assertEqual(([0], [0]), (self.seen('O11'), self.seen('O11-after')))

    def test_o12_a_refused_front_drops_the_load(self):
        self.assertEqual(([0], [0]), (self.seen('O12'), self.seen('O12-front')))

    def test_e1_load_and_front_in_one_turn(self):
        """F13 / E1: the load's arm wins in its turn — it waits for the closing dialog: one call, after it left"""
        self.assertEqual([0, 1], self.seen('E1'))

    def test_e1r_front_then_load_in_one_turn(self):
        """fix1 (review A2): E1 in the other order — a front trigger, then a load, in one turn while a dialog closes:
        the load still wins in its turn — one call, after the dialog left"""
        self.assertEqual([0, 1], self.seen('E1r'))

    def test_o13_a_non_modal_popup(self):
        self.assertEqual(([0], [0], [0]), (self.seen('O13'), self.seen('O13-popup'), self.seen('O13-after')))

    def test_the_switch_and_no_message(self):
        """the first call ran the real decision: the network's DE recorded over CZ, EUR stays (row B7); no Qt message
        on the way"""
        self.assertEqual(('EUR', 'DE'), (self.out['created']['currency'], self.out['created']['country']))
        self.assertEqual([], self.out['messages'])


class TestPicker(unittest.TestCase):
    """the ▼ of the home card (plan v2 D8, lens 2)"""

    @classmethod
    def setUpClass(cls):
        taps = [['picker', 'tap'], ['underLine', 'tap'], ['heroDigits', 'tap'], ['cardCorner', 'tap'],
                ['picker', 'swipe']]
        cls.out = _run('picker', taps=taps)
        cls.mid = _run('picker', taps=[], setting=150, sums=[21_000_000, 21_000_000, 42_000_000, 20_790_000, 21_000_000])
        cls.big = _run('picker', taps=[], setting=150, currency='RUB', recorded='DE',
                       sums=[2_100_000_000, 2_100_000_000, 4_200_000_000, 2_079_000_000, 2_100_000_000])

    def test_p1_shown_only_with_fiat_on_and_the_figures(self):
        o = self.out
        self.assertEqual((True, False, True, False, True, False, True),
                         (o['line']['shown'], o['fiatOff'], o['fiatOn'], o['offline'], o['online'], o['sync'],
                          o['synced']))

    def test_p2_the_sheet_not_the_balance(self):
        for name in ('picker', 'underLine'):
            with self.subTest(at=name):
                r = self.out['tap-%s-tap' % name]
                self.assertEqual((1, []), (r['sheet'], r['pushed']))

    def test_p3_the_rest_of_the_card(self):
        for name in ('heroDigits', 'cardCorner'):
            with self.subTest(at=name):
                r = self.out['tap-%s-tap' % name]
                self.assertEqual((0, ['balanceDetails']), (r['sheet'], r['pushed']))

    def test_p4_a_swipe_opens_nothing(self):
        r = self.out['tap-picker-swipe']
        self.assertEqual((0, []), (r['sheet'], r['pushed']))

    def test_p9_the_press_area(self):
        """40 dp at 100 % (the line 24 + 4 above + 12 below: plan v2 F5), its top at the total's layout bottom — never
        over the total"""
        line = self.out['line']
        self.assertAlmostEqual(40, line['button']['height'], delta=0.5)
        self.assertGreaterEqual(line['button']['y'] + 0.5, line['hero']['y'] + line['hero']['height'])
        self.assertEqual('≈' + chr(0xa0) + '36.81 EUR, Currency', line['name'])
        # the ▼ right after the value (4 dp), not at the far edge (found on the emulator, track's report)
        self.assertAlmostEqual(line['label']['x'] + line['label']['width'] + 4, line['icon']['x'], delta=1)

    def test_p10_a_total_that_fits_at_150(self):
        """150 %: a value that fits its line stays on one line, the ▼ 4 dp after it (found by the frames' review: the
        first fix wrapped it and left the ▼ at its one-line end) — 0.42 x 87 654.32 = 36 814.81, by hand"""
        line = self.mid['line']
        self.assertEqual((APPROX + '36 814.81 EUR', 1), (line['labelText'], line['labelLines']))
        self.assertAlmostEqual(line['label']['x'] + line['label']['width'] + 4, line['icon']['x'], delta=1)
        # centred on the value's line (the emulator showed it 4 px under the baseline with a bottom alignment)
        self.assertAlmostEqual(line['label']['y'] + line['label']['height'] / 2, line['icon']['y'] + line['icon']['height'] / 2,
                               delta=1)

    def test_p7_a_long_total_at_150(self):
        line = self.big['line']
        self.assertEqual(APPROX + '341 185 184.76 RUB', line['labelText'])   # 42 x 8 123 456.78, by hand
        self.assertEqual((True, False, True), (line['labelLines'] >= 2, line['labelCut'], line['iconShown']))
        # the ▼ after the wrapped value's box, centred on its last line
        last = line['label']['height'] / line['labelLines']
        self.assertAlmostEqual(line['label']['x'] + line['label']['width'] + 4, line['icon']['x'], delta=1)
        self.assertAlmostEqual(line['label']['y'] + line['label']['height'] - last / 2,
                               line['icon']['y'] + line['icon']['height'] / 2, delta=1)
        card = line['card']
        self.assertLessEqual(line['icon']['x'] + line['icon']['width'], card['x'] + card['width'] - 16 + 0.5)
        # (but the known binding loop of the parts' HomeFitAmount above 100 %, as test_qml_home_fiat_tiles allows it)
        self.assertEqual([], [x for x in self.big['messages'] if not ('HomeTab.qml' in x and '"width"' in x
                                                                      and 'Binding loop detected for property' in x)])


class TestSheet(unittest.TestCase):
    """P5, P8: the sheet of currencies from the card (network DE, SIM CZ, recorded CZ) and a pick of CZK"""

    @classmethod
    def setUpClass(cls):
        cls.out = _run('sheet', pick='CZK', countries=['DE', 'CZ'])

    def test_p5_the_rows(self):
        rows = self.out['rows']
        self.assertEqual([['EUR', 'name-of-DE', True, False], ['CZK', 'name-of-CZ', False, False]], rows[:2])
        self.assertEqual(True, rows[2][3])                        # the divider before the rest
        rest = [r[0] for r in rows[2:]]
        self.assertEqual(sorted(rest), rest)
        self.assertNotIn('EUR', rest)
        self.assertNotIn('CZK', rest)
        self.assertEqual([False] * len(rest), [r[2] for r in rows[2:]])
        self.assertEqual([False] * (len(rest) - 1), [r[3] for r in rows[3:]])

    def test_p5_the_pick(self):
        after = self.out['after']
        self.assertEqual((0, 'CZK', 'DE'), (after['sheet'], after['currency'], after['country']))

    def test_p8_the_figures_at_once(self):
        """F2: no quote event ever comes (the stand's on_quotes does nothing): the total and the parts are the CZK
        figures by hand — 42 000 sat x 2 000 000 / 10^8 = 840.00, 21 000 -> 420.00, 20 790 -> 415.80"""
        self.assertEqual(APPROX + '36.81 EUR', self.out['before']['total'])
        after = self.out['afterTexts']
        self.assertEqual(APPROX + '840.00 CZK', after['total'])
        self.assertEqual({'homeFiatRight': [APPROX + '420.00', 'CZK'], 'homeFiatSendRight': [APPROX + '415.80', 'CZK'],
                          'homeFiatReceiveRight': [APPROX + '420.00', 'CZK']},
                         {name: [a, u] for name, a, u in after['parts']})
        self.assertEqual([], self.out['messages'])


class TestCurrentRow(unittest.TestCase):
    """fix1 (review B2, B3): the sheet opens with its checked row in view — far down the list (USD: no country row
    names it, network DE, SIM CZ) and at its top (EUR, the control); a tap on the checked row closes the sheet and
    changes nothing; a swipe that starts on it closes nothing and changes nothing"""

    @classmethod
    def setUpClass(cls):
        cls.far = _run('current', countries=['DE', 'CZ'], currency='USD', recorded='DE')
        cls.near = _run('current', countries=['DE', 'CZ'], currency='EUR', recorded='DE', how='tap')
        cls.swiped = _run('current', countries=['DE', 'CZ'], currency='EUR', recorded='DE', how='swipe')

    def test_b2_the_checked_row_in_view(self):
        for name, v, code in (('far', self.far['vis'], 'USD'), ('near', self.near['vis'], 'EUR')):
            with self.subTest(case=name):
                self.assertEqual(code, v.get('code'), v)
                self.assertGreaterEqual(v['y'] + 0.5, v['contentY'])
                self.assertLessEqual(v['y'] + v['h'], v['contentY'] + v['height'] + 0.5)

    def test_b3_a_tap_on_the_checked_row(self):
        self.assertEqual((0, 'EUR', 'DE'), (self.near['after']['sheet'], self.near['after']['currency'],
                                            self.near['after']['country']))

    def test_b3_a_swipe_on_the_checked_row(self):
        self.assertEqual((1, 'EUR', 'DE'), (self.swiped['after']['sheet'], self.swiped['after']['currency'],
                                            self.swiped['after']['country']))
        self.assertEqual([], self.swiped['messages'] + self.near['messages'] + self.far['messages'])


class TestSettingsRow(unittest.TestCase):
    """P6: the currency row of the REAL SettingsTab hands the person's pick to pickCurrency — the country is recorded
    (the bare setter would not)"""

    def test_p6(self):
        out = _run('settings', scene=_SETTINGS_SCENE, pick='CZK', countries=['AT', 'CZ'])
        self.assertEqual(('CZK', 'AT'), (out['after']['currency'], out['after']['country']))


if __name__ == '__main__':
    unittest.main()
