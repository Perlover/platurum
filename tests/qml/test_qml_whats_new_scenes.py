"""Platurum, track whats-new (BR-256): the REAL QML of the red dots and of the sheet "What's new" (design whats-new v2,
sections 4.3, 4.4, 4.8, 5, 6, 7; the brief's acceptance 3-7).

Every scene is a subprocess (offscreen Qt, Material style, Roboto as on the phone) over a COPY of the Material 3 QML
whose main.qml is the scene, loaded as the product loads its root file; Config is the REAL QEConfig and News the REAL
QENews (electrum/gui/qml/qenews.py) over a real SimpleConfig in a temporary directory (its config file read back from
the disk) and a temporary notes directory; AppController is a stub (the phone's font scale, isAndroid false).

- TestAboutUpdate / TestAboutFresh / TestAboutLongPress / TestAboutBrokenNotes: the real AboutPage.qml. After an
  update from a build without the mechanism (terms key 1): the version row «Version 1.0.1» / «What's new» with a
  chevron and a dot; a tap opens the real WhatsNewSheet with the notes of 1.0.1 (its title, «Version 1.0.1», the three
  items), the dot goes out as the sheet starts to show and the config file holds news_seen and «shown from»; a second
  tap writes nothing; nothing opened by itself before the tap. A fresh install (terms key 0): no dot, the tap opens
  the notes of 1.0.1 and writes nothing. The long press: in a debug build the record is erased and the dot is back; in
  a release build nothing changes. Unreadable notes: the tap opens nothing and the dot stays. Without News (no notes)
  the row is the details row «Version» / «1.0.1» as before.
- TestSettingsAboutRow: the real SettingsTab.qml: the row «About» has a dot while settings/about is lit, none after.
- TestNavigationBarDot: the real M3NavigationBar: the dot of the Settings item, 6 x 6, its right edge 2 dp right of
  the 24 dp icon and its top 2 dp above it; no dot on the other items; colour m3.badge (#BA1A1A light, #FF5449 dark).
- TestExternalLink (acceptance 5, design 4.3, 7, the cells of §15): the real WalletMainView.qml with the real
  PaymentFlow.qml (its four tabs, the invoice page and the LNURL dialogs replaced in the copy by plain stand-ins; the
  org.electrum types PIResolver, InvoiceParser, RequestDetails, Invoice, Bitcoin by stand-ins whose signals the scene
  emits as the real ones do): the dot of the Settings tab is gone from the moment a link comes in from outside
  (app.pendingIntent) until the invoice page stands, or the resolution fails, or an LNURL dialog is cancelled; an LNURL
  pay that asks for its invoice keeps it gone until the page; a paste inside the app (PaymentFlow.dispatch) never
  touches it; a cold start by a link: the view is created with the link held and no state of the view ever had the
  dot before the invoice page.
- TestBadgePlaces (acceptance 7): the dot after the headline of a list row — 4 dp after the last letter (the text's
  width measured by a SECOND implementation, a TextMetrics of the same font), 6 dp at 100 %, 8 dp above; after the "…"
  of a shortened one-line headline (inside the row); after the last word of a wrapped headline; on the left of an
  Arabic headline (it ends on the left); its top at the top of the capitals (the first row of ink of the headline,
  measured on the grabbed image of the row with the dot hidden).
- TestTimesThree (acceptance 7, design 15): the system font 2.0 × «Text size» 150 % at 360 and at 320 dp: the version
  row (headline whole — «Version 1.0.1» not cut — the dot 8 dp inside the row, «What's new», the chevron inside the
  row), the row «About» of Settings with its dot inside the row, the sheet (every item drawn whole, nothing wider than
  the sheet; the first version's items wholly on the first screen of the sheet or the sheet scrolls).

Expected values: literals (the English texts of design 9, the notes written here, the colours and sizes of design
4.8, the nodes).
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
ICONS = os.path.join(ROOT, 'electrum', 'gui', 'icons')
FONTS = os.path.join(ROOT, 'electrum', 'gui', 'fonts')

NOTES_101 = ['The first thing that changed.', 'The second thing.', 'And a third one.']

_DRIVER = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[3])
m3dir, args = sys.argv[1], json.loads(sys.argv[2])
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, qInstallMessageHandler, QVariant
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlApplicationEngine, qmlRegisterType
from PyQt6.QtCore import QSortFilterProxyModel

from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qenews import QENews
from electrum.gui.qml import qeapp

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
said = []
qInstallMessageHandler(lambda kind, context, text: said.append(text))

# the org.electrum types of the app (qeapp.py), except the five the payment flow scene stands in for
STANDIN = {'PIResolver', 'Invoice', 'InvoiceParser', 'RequestDetails', 'Bitcoin'}
REAL = [(qeapp.QEAmount, 'Amount'), (qeapp.QEBytes, 'Bytes'), (qeapp.QENewWalletWizard, 'QNewWalletWizard'),
        (qeapp.QETermsOfUseWizard, 'QTermsOfUseWizard'), (qeapp.QEServerConnectWizard, 'QServerConnectWizard'),
        (qeapp.QEFilterProxyModel, 'FilterProxyModel'), (QSortFilterProxyModel, 'QSortFilterProxyModel'),
        (qeapp.QEWallet, 'Wallet'), (qeapp.QEQRParser, 'QRParser'), (qeapp.QEFX, 'FX'),
        (qeapp.QETxFinalizer, 'TxFinalizer'), (qeapp.QEAddressDetails, 'AddressDetails'),
        (qeapp.QETxDetails, 'TxDetails'), (qeapp.QEChannelOpener, 'ChannelOpener'),
        (qeapp.QELnPaymentDetails, 'LnPaymentDetails'), (qeapp.QEChannelDetails, 'ChannelDetails'),
        (qeapp.QESwapHelper, 'SwapHelper'), (qeapp.QETxRbfFeeBumper, 'TxRbfFeeBumper'),
        (qeapp.QETxCpfpFeeBumper, 'TxCpfpFeeBumper'), (qeapp.QETxCanceller, 'TxCanceller'),
        (qeapp.QETxSweepFinalizer, 'SweepFinalizer'), (qeapp.QEBip39RecoveryListModel, 'Bip39RecoveryListModel'),
        (qeapp.FeeSlider, 'FeeSlider')]
for cls, name in REAL:
    qmlRegisterType(cls, 'org.electrum', 1, 0, name)

recipients = []   # every recipient the payment flow handed to the resolver, in order


class PIResolver(QObject):
    busyChanged = pyqtSignal()
    recipientChanged = pyqtSignal()
    walletChanged = pyqtSignal()
    resolveError = pyqtSignal([str, str], arguments=['code', 'message'])
    invoiceResolved = pyqtSignal([object], arguments=['pi'])
    requestResolved = pyqtSignal([object], arguments=['pi'])

    last = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self._r = ''
        PIResolver.last = self

    @pyqtProperty(str, notify=recipientChanged)
    def recipient(self):
        return self._r

    @recipient.setter
    def recipient(self, r):
        self._r = r
        recipients.append(r)
        # sync: as the real resolver for a link that needs no resolving (bitcoin:, BOLT11), invoiceResolved is emitted
        # inside the setter (qepiresolver.py, recipient)
        if args.get('sync') and r.startswith('bitcoin:'):
            self.invoiceResolved.emit(object())

    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self):
        return None

    @wallet.setter
    def wallet(self, w):
        pass

    @pyqtProperty(bool, notify=busyChanged)
    def busy(self):
        return False


class Invoice(QObject):
    from enum import IntEnum
    from PyQt6.QtCore import pyqtEnum

    @pyqtEnum
    class Type(IntEnum):
        Invalid = -1
        OnchainInvoice = 0
        LightningInvoice = 1
        LNURLPayRequest = 2

    walletChanged = pyqtSignal()

    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self):
        return None

    @wallet.setter
    def wallet(self, w):
        pass


class InvoiceParser(Invoice):
    busyChanged = pyqtSignal()
    invoiceTypeChanged = pyqtSignal()
    validationError = pyqtSignal([str, str], arguments=['code', 'message'])
    validationWarning = pyqtSignal([str, str], arguments=['code', 'message'])
    validationSuccess = pyqtSignal()
    invoiceCreateError = pyqtSignal([str, str], arguments=['code', 'message'])
    lnurlRetrieved = pyqtSignal()
    lnurlError = pyqtSignal([str, str], arguments=['code', 'message'])

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._type = -1

    @pyqtProperty(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @pyqtSlot(bool)
    def setBusy(self, b):
        self._busy = b
        self.busyChanged.emit()

    @pyqtProperty(int, notify=invoiceTypeChanged)
    def invoiceType(self):
        return self._type

    @pyqtSlot(int)
    def setType(self, t):
        self._type = t
        self.invoiceTypeChanged.emit()

    @pyqtProperty(bool, notify=invoiceTypeChanged)
    def isLnurlPay(self):
        return self._type == 2

    @pyqtSlot(object)
    def fromResolvedPaymentIdentifier(self, pi):
        if args.get('sync'):  # an on-chain invoice validates at once (qeinvoice.py, validateRecipient)
            self.validationSuccess.emit()


class RequestDetails(QObject):
    walletChanged = pyqtSignal()
    needsLNURLUserInput = pyqtSignal()
    lnurlError = pyqtSignal([str, str], arguments=['code', 'message'])

    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self):
        return None

    @wallet.setter
    def wallet(self, w):
        pass

    @pyqtSlot(object)
    def fromResolvedPaymentIdentifier(self, pi):
        pass


class Bitcoin(QObject):
    @pyqtSlot(str, result=bool)
    def isRawTx(self, s):
        return False


for cls in (PIResolver, Invoice, InvoiceParser, RequestDetails, Bitcoin):
    qmlRegisterType(cls, 'org.electrum', 1, 0, cls.__name__)


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self):
        return float(args.get('system', 1.0))

    @pyqtSlot(result=bool)
    def isAndroid(self):
        return False

    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self):
        return False

    @pyqtSlot(str, result=bool)
    def isPluginEnabled(self, name):
        return False

    @pyqtSlot()
    def linkShown(self):
        pass


class Wallet(QObject):
    nameChanged = pyqtSignal()

    @pyqtProperty(str, constant=True)
    def name(self):
        return 'w'

    @pyqtProperty(bool, constant=True)
    def isLightning(self):
        return True

    @pyqtProperty(bool, constant=True)
    def isWatchOnly(self):
        return False

    @pyqtSlot(str, result=bool)
    def isValidChannelBackup(self, s):
        return False


class Daemon(QObject):
    walletLoaded = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._w = Wallet()

    @pyqtProperty(QObject, constant=True)
    def currentWallet(self):
        return self._w


class Network(QObject):
    @pyqtProperty(bool, constant=True)
    def isConnected(self):
        return False

    @pyqtProperty(str, constant=True)
    def server(self):
        return ''

    @pyqtProperty(bool, constant=True)
    def isTestNet(self):
        return False

    @pyqtProperty(str, constant=True)
    def networkName(self):
        return 'regtest'


sc = SimpleConfig({'electrum_path': args['data']})
for k, v in args.get('keys', {}).items():
    sc.set_key(k, v, save=True)
config = QEConfig(sc)
engine = QQmlApplicationEngine()
ctx = engine.rootContext()
controller, daemon, network = AppController(), Daemon(), Network()
ctx.setContextProperty('Config', config)
ctx.setContextProperty('AppController', controller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('Network', network)
ctx.setContextProperty('FixedFont', 'Roboto')
ctx.setContextProperty('BUILD', {'app_version': '1.0.1', 'electrum_version': '4.8.4', 'protocol_version': '[1.4, 1.6]',
                                 'qt_version': 'qt-x', 'pyqt_version': 'pyqt-x'})
ctx.setContextProperty('SCENE_WIDTH', args.get('width', 360))
if args.get('news', True):
    news = QENews(sc, current_version='1.0.1', notes_dir=args['notes'], debug_build=args.get('debug', False),
                  language=args.get('language', 'en_UK'))
    ctx.setContextProperty('News', news)
engine.load(os.path.join(m3dir, 'main.qml'))
if not engine.rootObjects():
    print('JSON ' + json.dumps({'error': said[-8:]}), flush=True)
    os._exit(0)
w = engine.rootObjects()[0]


def settle(seconds):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


def stored():
    with open(os.path.join(args['data'], 'config'), encoding='utf-8') as f:
        d = json.load(f)
    return [d.get('platurum_news_installed_from'), d.get('platurum_news_seen'), d.get('platurum_whatsnew_from')]


settle(0.5)
out = []
for op, arg in args['steps']:
    if op == 'q':
        out.append(json.loads(getattr(w, arg[0])(*arg[1:])))
    elif op == 'settle':
        settle(arg)
        out.append(None)
    elif op == 'stored':
        out.append(stored())
    elif op == 'resolved':  # the resolver hands its payment identifier on, as the real one does (a Python object)
        PIResolver.last.invoiceResolved.emit(object())
        settle(0.05)
        out.append(json.loads(w.state()))
    elif op == 'recipients':
        out.append(list(recipients))
    elif op == 'grab':  # the first row of ink (any pixel darker than the light page) inside the box `head` of answer arg
        x, y, bw, bh = out[arg]['head']
        img = w.grabWindow()
        k = w.devicePixelRatio()
        rows = [yy for yy in range(int(y * k), int((y + bh) * k))
                if any(img.pixelColor(xx, yy).lightness() < 200 for xx in range(int(x * k), int((x + bw) * k)))]
        out.append(rows[0] / k - out[arg]['box'][1] if rows else None)
    else:
        raise SystemExit('unknown step ' + op)
out = {'results': out, 'said': said}
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''

_WINDOW_HEAD = r'''
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

import "controls"

ApplicationWindow {
    id: app
    width: SCENE_WIDTH
    height: 800
    visible: true
    color: m3.surface
    property int statusBarHeight: 24
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn

    function _box(item) {
        var p = item.mapToItem(null, 0, 0)
        return [Math.round(p.x * 100) / 100, Math.round(p.y * 100) / 100, item.width, item.height]
    }
    function _named(item, name) {
        if (!item)
            return null
        if (item.objectName === name)
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var found = _named(kids[i], name)
            if (found)
                return found
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return _named(item.contentItem, name)
        return null
    }
    function _all(item, name, acc) {
        if (!item)
            return acc
        if (item.objectName === name)
            acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _all(kids[i], name, acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _all(item.contentItem, name, acc)
        return acc
    }
    function _texts(item, acc) {
        if (!item || !item.visible)
            return acc
        if (item.lineCount !== undefined && ('' + item.text) !== '' && item.width > 0)
            acc.push('' + item.text)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _texts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _texts(item.contentItem, acc)
        return acc
    }
    // a list row with its headline text, the dot and the trailing item, in window coordinates
    function _row(row) {
        if (!row)
            return null
        var head = null
        var kids = row.contentItem.children
        for (var i = 0; i < kids.length && !head; i++)
            if (kids[i].children)
                for (var j = 0; j < kids[i].children.length; j++)
                    if (kids[i].children[j].text === row._headlineShown) { head = kids[i].children[j]; break }
        var dot = row.badgeItem
        return { visible: row.visible, box: _box(row), headline: row._headlineShown, supporting: row.supporting,
                 head: head ? _box(head) : null, headLines: head ? head.lineCount : 0,
                 headTruncated: head ? head.truncated : null,
                 headTextWidth: head ? head.contentWidth : 0,
                 dot: dot.visible ? { box: _box(dot), size: dot.width, radius: dot.radius, color: '' + dot.color } : null,
                 trailing: row.trailingItem ? _box(row.trailingItem) : null,
                 font: head ? { pixelSize: head.font.pixelSize, letterSpacing: head.font.letterSpacing,
                                weight: head.font.weight } : null }
    }
    function _sheet(s) {
        if (!s)
            return null
        var flick = _named(s.contentItem, 'whatsNewFlick') || s.contentItem
        var items = _all(flick, 'whatsNewItem', [])
        var versions = _all(flick, 'whatsNewVersion', [])
        var out = { title: s.title, opened: s.opened, visible: s.visible, box: _box(s.background),
                    flick: _box(flick), contentHeight: flick.contentHeight, interactive: flick.interactive,
                    indicator: flick.ScrollIndicator.vertical ? true : false,
                    versions: versions.map(function(v) { return { text: v.text, box: _box(v), truncated: v.truncated } }),
                    items: items.map(function(t) { return { text: t.text, box: _box(t), truncated: t.truncated,
                                                            lines: t.lineCount } }) }
        return out
    }
'''

_ABOUT = _WINDOW_HEAD + r'''
    AboutPage { id: page; anchors.fill: parent }
    function _versionRow() { return _named(page, 'versionRow') }
    function measure() {
        return JSON.stringify({ row: _row(_versionRow()), texts: _texts(page, []).slice(0, 4),
                                lit: News ? News.lit : null, sheet: _sheet(page._whatsNewSheet),
                                sheets: page._whatsNewSheet ? 1 : 0 })
    }
    function tap() { _versionRow().clicked(); return measure() }
    function hold() { _versionRow().pressAndHold(); return measure() }
    function closeSheet() { page._whatsNewSheet.doClose(); return measure() }
}
'''

_ABOUT_NO_NEWS = _WINDOW_HEAD + r'''
    AboutPage { id: page; anchors.fill: parent }
    function measure() {
        var row = _named(page, 'versionRow')
        return JSON.stringify({ rowVisible: row.visible, texts: _texts(page, []).slice(0, 4) })
    }
}
'''

_SETTINGS = _WINDOW_HEAD + r'''
    property var routes: ({ about: 'about', networkOverview: 'net', preferences: 'pref' })
    function pushPage(url) {}
    function pushPageOnRoot(url) {}
    SettingsTab { id: tab; anchors.fill: parent }
    function measure() { return JSON.stringify({ row: _row(_named(tab, 'settingsAboutRow')) }) }
    function markSeen() { News.markSeen('whatsnew'); return measure() }
}
'''

_NAVBAR = _WINDOW_HEAD + r'''
    M3NavigationBar {
        id: bar
        anchors.bottom: parent.bottom
        width: parent.width
        model: [
            { iconName: 'account_balance_wallet', text: 'Wallet' },
            { iconName: 'hub', text: 'Channels' },
            { iconName: 'history', text: 'History' },
            { iconName: 'settings', text: 'Settings', badge: true }
        ]
    }
    function measure() {
        var dots = _all(bar, 'm3Badge', [])
        var out = []
        for (var i = 0; i < dots.length; i++) {
            var d = dots[i]
            var item = d.parent
            while (item && item.modelData === undefined)
                item = item.parent
            var icon = null
            var kids = d.parent.children
            for (var k = 0; k < kids.length; k++)
                if (kids[k].iconName !== undefined)
                    icon = kids[k]
            out.push({ visible: d.visible, index: item.index, item: _box(item), dot: _box(d), icon: _box(icon),
                       color: '' + d.color, radius: d.radius })
        }
        return JSON.stringify(out)
    }
}
'''

_LIST = _WINDOW_HEAD + r'''
    Column {
        width: parent.width
        M3ListItem {
            id: row
            objectName: 'probeRow'
            width: parent.width
            headline: SCENE_HEADLINE
            headlineMaxLines: SCENE_LINES
            badge: true
            leadingIconName: 'info'
            trailing: Component { M3Icon { iconName: 'chevron_right'; color: m3.surfaceVariantOn } }
        }
    }
    TextMetrics { id: tm }
    function measure() {
        var r = _row(row)
        // the second implementation: the width of the shown headline in the same font
        tm.font.family = row.font.family
        tm.font.pixelSize = r.font.pixelSize
        tm.font.letterSpacing = r.font.letterSpacing
        tm.font.weight = r.font.weight
        tm.text = r.headline
        r.advance = tm.advanceWidth
        r.capTop = null
        return JSON.stringify(r)
    }
    function hideDot() { row.badge = false; return JSON.stringify({}) }
}
'''

_STUB_TAB = 'import QtQuick\nItem { property var paymentFlow }\n'
_STUB_PAGE = 'import QtQuick\nItem { objectName: "stubInvoicePage"; property var flow; property var invoice; ' \
             'property bool payImmediately; readonly property bool m3InvoicePage: true; ' \
             'function paymentUnderway() { return false } }\n'
_STUB_DIALOG = 'import QtQuick\nimport QtQuick.Controls\nPopup { objectName: "stubLnurlDialog"; ' \
               'property var invoiceParser; property var requestDetails; Component.onCompleted: app.lastDialog = this }\n'

_WALLET = _WINDOW_HEAD + r'''
    property string pendingIntent: ''
    property var routes: ({})
    property alias stack: stackView
    property Component messageDialog: Component { Popup { property string title; property string iconName;
                                                         property string text; objectName: 'stubMessage' } }
    function showScreenError() {}
    function loadPage(url) { var c = Qt.createComponent(url); return c.status === Component.Ready ? c : null }
    function makePage(component, properties) { return component }
    function stackPage(component, properties, target, done) {
        var page = target ? stackView.replace(target, component, properties)
                          : stackView.push(component, properties, StackView.Immediate)
        if (done)
            done(page)
        return page
    }
    StackView { id: stackView; anchors.fill: parent }
    Component { id: viewComponent; WalletMainView {} }
    property var view: null
    property var seen: []       // the dot's state at every change of it, from the view's creation
    function _note() { seen.push(view._settingsBadge) }
    function open() {
        view = stackView.push(viewComponent, {}, StackView.Immediate)
        _note()
        view._settingsBadgeChanged.connect(_note)
        return state()
    }
    function state() {
        var dots = _all(view, 'm3Badge', [])
        return JSON.stringify({ badge: view._settingsBadge, flag: view.paymentFlow.externalLinkInProgress,
                                pending: app.pendingIntent, depth: stackView.depth, seen: seen,
                                top: stackView.currentItem ? stackView.currentItem.objectName : null,
                                dotsDrawn: dots.filter(function(d) { return d.visible }).length })
    }
    function link(uri) { app.pendingIntent = uri; return state() }
    function coldStart(uri) { app.pendingIntent = uri; return open() }
    function valid() { view.paymentFlow.invoiceParser.validationSuccess(); return state() }
    function resolveError() { view.paymentFlow.piResolver.resolveError('resolve', 'Could not resolve'); return state() }
    function lnurlPay() {
        view.paymentFlow.invoiceParser.setType(2)
        view.paymentFlow.invoiceParser.lnurlRetrieved()
        return state()
    }
    property var lastDialog: null
    function _dialog() { return app.lastDialog }
    function payInDialog() {   // "Pay" of the LNURL dialog: it asks for the invoice (busy), then closes
        view.paymentFlow.invoiceParser.setBusy(true)
        _dialog().close()
        return state()
    }
    function cancelDialog() { _dialog().close(); return state() }
    function invoiceFetched() { view.paymentFlow.invoiceParser.setBusy(false); return valid() }
    function lnurlError() { view.paymentFlow.invoiceParser.lnurlError('lnurl', 'no'); return state() }
    function back() { stackView.pop(StackView.Immediate); return state() }
    function paste(text) { view.paymentFlow.dispatch(text); return state() }
}
'''


class _Scenes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='whats-new-scene-')
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        for name in ('real', 'wallet'):
            m3 = os.path.join(cls.tmp, name, 'electrum', 'gui', 'qml', 'components_m3')
            shutil.copytree(M3, m3)
            shutil.copytree(ICONS, os.path.join(cls.tmp, name, 'electrum', 'gui', 'icons'))
            shutil.copytree(FONTS, os.path.join(cls.tmp, name, 'electrum', 'gui', 'fonts'))
        w = os.path.join(cls.tmp, 'wallet', 'electrum', 'gui', 'qml', 'components_m3')
        for tab in ('HomeTab', 'ChannelsTab', 'HistoryTab', 'SettingsTab'):
            with open(os.path.join(w, tab + '.qml'), 'w', encoding='utf-8') as f:
                f.write(_STUB_TAB)
        with open(os.path.join(w, 'InvoicePage.qml'), 'w', encoding='utf-8') as f:
            f.write(_STUB_PAGE)
        for d in ('LnurlPayDialog', 'LnurlWithdrawDialog'):
            with open(os.path.join(w, d + '.qml'), 'w', encoding='utf-8') as f:
                f.write(_STUB_DIALOG)
        cls.notes = os.path.join(cls.tmp, 'notes')
        os.makedirs(os.path.join(cls.notes, '1.0.1'))
        with open(os.path.join(cls.notes, '1.0.1', 'en.txt'), 'w', encoding='utf-8') as f:
            f.write(''.join('• ' + x + '\n' for x in NOTES_101))

    def play(self, scene, steps, copy='real', **args):
        return _play(self.tmp, self.notes, self.addCleanup, self, scene, steps, copy, **args)


def _play(tmp, default_notes, cleanup, owner, scene, steps, copy='real', **args):
    m3 = os.path.join(tmp, copy, 'electrum', 'gui', 'qml', 'components_m3')
    with open(os.path.join(m3, 'main.qml'), 'w', encoding='utf-8') as f:
        f.write(scene)
    data = tempfile.mkdtemp(prefix='whats-new-data-')
    cleanup(shutil.rmtree, data)
    args = dict({'notes': default_notes}, **args, steps=steps, data=data)
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _DRIVER, m3, json.dumps(args), ROOT],
                          capture_output=True, text=True, env=env, timeout=240)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: %r' % out['error'])
    owner.said = out['said']
    return out['results']


UPDATE = {'platurum_terms_of_use_accepted': 1}
FRESH = {'platurum_terms_of_use_accepted': 0}
NODES = ['settings', 'settings/about', 'settings/about/version']
M = ['q', ['measure']]


class TestAboutUpdate(_Scenes):
    """behaviour: the real AboutPage and WhatsNewSheet, an update from a build without the mechanism"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.r = _play(cls.tmp, cls.notes, cls.addClassCleanup, cls, _ABOUT, [M, ['stored', None], ['q', ['tap']], ['settle', 0.6], M, ['stored', None],
                                         ['q', ['closeSheet']], ['settle', 0.5], ['q', ['tap']], ['settle', 0.6], M,
                                         ['stored', None]], keys=UPDATE)

    def test_the_version_row_before_the_tap(self):
        before = self.r[0]
        row = before['row']
        self.assertEqual((row['visible'], row['headline'], row['supporting']), (True, 'Version 1.0.1', "What's new"))
        self.assertEqual(before['lit'], NODES)
        self.assertEqual(row['dot']['size'], 6)
        self.assertEqual(row['dot']['color'], '#ba1a1a')
        self.assertIsNotNone(row['trailing'])
        self.assertEqual(row['box'][3], 72)  # design 5: 72 dp at 100 %
        self.assertEqual((before['sheet'], before['sheets']), (None, 0))  # nothing opened by itself
        self.assertEqual(self.r[1], ['1.0.0', None, None])

    def test_the_tap_opens_the_notes_and_puts_the_dots_out(self):
        after = self.r[4]
        sheet = after['sheet']
        self.assertEqual(sheet['title'], "What's new")
        self.assertTrue(sheet['opened'])
        self.assertEqual([v['text'] for v in sheet['versions']], ['Version 1.0.1'])
        self.assertEqual([i['text'] for i in sheet['items']], NOTES_101)
        self.assertTrue(sheet['indicator'])
        self.assertIsNone(after['row']['dot'])
        self.assertEqual(after['lit'], [])
        self.assertEqual(self.r[5], ['1.0.0', {'whatsnew': '1.0.1'}, '1.0.0'])

    def test_a_second_tap_writes_nothing_and_shows_the_same(self):
        again = self.r[10]
        self.assertEqual([i['text'] for i in again['sheet']['items']], NOTES_101)
        self.assertEqual(again['sheets'], 1)
        self.assertEqual(self.r[11], ['1.0.0', {'whatsnew': '1.0.1'}, '1.0.0'])

    def test_no_qml_error(self):
        self.assertEqual([x for x in self.said if 'qml' in x.lower() and ('error' in x.lower() or 'TypeError' in x
                                                                          or 'ReferenceError' in x)], [])


class TestAboutFresh(_Scenes):
    """behaviour: a fresh install (terms key 0): no dot; the tap shows the notes of 1.0.1 and writes nothing"""

    def test_fresh(self):
        r = self.play(_ABOUT, [M, ['q', ['tap']], ['settle', 0.6], M, ['stored', None]], keys=FRESH)
        self.assertIsNone(r[0]['row']['dot'])
        self.assertEqual(r[0]['lit'], [])
        self.assertEqual([i['text'] for i in r[3]['sheet']['items']], NOTES_101)
        self.assertEqual(r[4], ['1.0.1', None, None])


class TestAboutLongPress(_Scenes):
    """behaviour: the long press of the version row, debug build and release build"""

    def test_debug_build_brings_the_dots_back(self):
        r = self.play(_ABOUT, [['q', ['tap']], ['settle', 0.6], ['q', ['closeSheet']], ['settle', 0.5], M,
                               ['q', ['hold']], ['stored', None]], keys=UPDATE, debug=True)
        self.assertIsNone(r[4]['row']['dot'])
        self.assertEqual(r[5]['row']['dot']['size'], 6)
        self.assertEqual(r[5]['lit'], NODES)
        self.assertEqual(r[5]['sheets'], 0)  # nothing opens
        self.assertEqual(r[6], ['1.0.0', None, None])

    def test_release_build_does_nothing(self):
        r = self.play(_ABOUT, [['q', ['tap']], ['settle', 0.6], ['q', ['closeSheet']], ['settle', 0.5],
                               ['q', ['hold']], ['stored', None]], keys=UPDATE, debug=False)
        self.assertIsNone(r[4]['row']['dot'])
        self.assertEqual(r[4]['lit'], [])
        self.assertEqual(r[5], ['1.0.0', {'whatsnew': '1.0.1'}, '1.0.0'])


class TestAboutBrokenNotes(_Scenes):
    """behaviour: notes that cannot be read: the tap opens nothing, the dots stay; no News: the old details row"""

    def test_unreadable(self):
        broken = os.path.join(self.tmp, 'broken')
        os.makedirs(os.path.join(broken, '1.0.1'), exist_ok=True)
        with open(os.path.join(broken, '1.0.1', 'en.txt'), 'wb') as f:
            f.write(b'\xff\xfe\n')
        r = self.play(_ABOUT, [['q', ['tap']], ['settle', 0.6], M, ['stored', None]], keys=UPDATE, notes=broken)
        self.assertEqual((r[2]['sheet'], r[2]['sheets']), (None, 0))
        self.assertEqual(r[2]['lit'], NODES)
        self.assertEqual(r[3], ['1.0.0', None, None])

    def test_without_news_the_details_row(self):
        r = self.play(_ABOUT_NO_NEWS, [M], news=False)
        self.assertFalse(r[0]['rowVisible'])
        self.assertEqual(r[0]['texts'][:2], ['Version', '1.0.1'])


class TestSettingsAboutRow(_Scenes):
    """behaviour: the real SettingsTab: the dot of the row About follows settings/about"""

    def test_the_row(self):
        r = self.play(_SETTINGS, [M, ['q', ['markSeen']]], keys=UPDATE)
        row = r[0]['row']
        self.assertEqual(row['headline'], 'About')
        self.assertEqual((row['dot']['size'], row['dot']['color']), (6, '#ba1a1a'))
        self.assertIsNone(r[1]['row']['dot'])
        fresh = self.play(_SETTINGS, [M], keys=FRESH)
        self.assertIsNone(fresh[0]['row']['dot'])


class TestNavigationBarDot(_Scenes):
    """behaviour: the real M3NavigationBar with a badge on its fourth item"""

    def test_place_size_colour(self):
        for theme, colour in (('light', '#ba1a1a'), ('dark', '#ff5449')):
            with self.subTest(theme=theme):
                r = self.play(_NAVBAR, [M], keys={'qml_m3_theme': theme})[0]
                shown = [d for d in r if d['visible']]
                self.assertEqual([d['index'] for d in shown], [3])
                d = shown[0]
                self.assertEqual((d['dot'][2], d['dot'][3], d['radius'], d['color']), (6, 6, 3, colour))
                icon, dot = d['icon'], d['dot']
                self.assertEqual(icon[2], 24)
                self.assertEqual(dot[0] + dot[2], icon[0] + icon[2] + 2)   # right edge 2 dp right of the icon
                self.assertEqual(dot[1], icon[1] - 2)                       # top 2 dp above it
                # the item is the fourth of four on 360: x 270..360; the icon centred in it
                self.assertEqual((d['item'][0], d['item'][2]), (270, 90))
                self.assertEqual(icon[0], 303)


class TestExternalLink(_Scenes):
    """behaviour: the real WalletMainView and PaymentFlow; no dot while a link from outside is in progress"""

    def walk(self, steps, **kw):
        return self.play(_WALLET, steps, copy='wallet', keys=UPDATE, **kw)

    def test_a_link_while_open_hides_the_dot_until_the_page(self):
        r = self.walk([['q', ['open']], ['q', ['link', 'bitcoin:bcrt1qexample?amount=0.001']], ['resolved', None],
                       ['q', ['valid']], ['recipients', None], ['q', ['back']]])
        self.assertEqual((r[0]['badge'], r[0]['dotsDrawn']), (True, 1))
        self.assertEqual((r[1]['badge'], r[1]['flag'], r[1]['pending']), (False, True, ''))
        self.assertEqual(r[2]['badge'], False)
        self.assertEqual((r[3]['badge'], r[3]['flag'], r[3]['top'], r[3]['depth']), (True, False, 'stubInvoicePage', 2))
        self.assertEqual(r[4], ['bitcoin:bcrt1qexample?amount=0.001'])
        self.assertEqual((r[5]['dotsDrawn'], r[5]['depth']), (1, 1))
        self.assertEqual(r[5]['seen'], [True, False, True])

    def test_a_link_resolved_at_once(self):
        # bitcoin: with an amount: the resolver and the parser answer inside the setter, the page stands before the
        # flow's handler returns; the dot is back under the page, not stuck out
        r = self.walk([['q', ['open']], ['q', ['link', 'bitcoin:bcrt1qexample?amount=0.001']], ['q', ['back']]],
                      sync=True)
        self.assertEqual((r[1]['badge'], r[1]['flag'], r[1]['top'], r[1]['pending']), (True, False, 'stubInvoicePage', ''))
        self.assertEqual((r[2]['badge'], r[2]['dotsDrawn']), (True, 1))

    def test_a_resolution_error_brings_the_dot_back(self):
        r = self.walk([['q', ['open']], ['q', ['link', 'lightning:LNURL1EXAMPLE']], ['q', ['resolveError']]])
        self.assertEqual(r[1]['badge'], False)
        self.assertEqual((r[2]['badge'], r[2]['flag'], r[2]['depth']), (True, False, 1))

    def test_lnurl_pay_keeps_it_until_the_invoice_page(self):
        r = self.walk([['q', ['open']], ['q', ['link', 'lightning:LNURL1EXAMPLE']], ['resolved', None],
                       ['q', ['lnurlPay']], ['settle', 0.3], ['q', ['payInDialog']], ['settle', 0.3],
                       ['q', ['invoiceFetched']]])
        self.assertEqual([x['badge'] for x in (r[1], r[2], r[3], r[5])], [False, False, False, False])
        self.assertEqual((r[7]['badge'], r[7]['top']), (True, 'stubInvoicePage'))
        self.assertEqual(r[7]['seen'], [True, False, True])

    def test_lnurl_dialog_cancelled_brings_it_back(self):
        r = self.walk([['q', ['open']], ['q', ['link', 'lightning:LNURL1EXAMPLE']], ['resolved', None],
                       ['q', ['lnurlPay']], ['settle', 0.3], ['q', ['cancelDialog']], ['settle', 0.3], ['q', ['state']]])
        self.assertEqual(r[3]['badge'], False)
        self.assertEqual((r[7]['badge'], r[7]['flag']), (True, False))

    def test_lnurl_error_brings_it_back(self):
        r = self.walk([['q', ['open']], ['q', ['link', 'lightning:LNURL1EXAMPLE']], ['resolved', None],
                       ['q', ['lnurlPay']], ['settle', 0.3], ['q', ['payInDialog']], ['q', ['lnurlError']]])
        self.assertEqual(r[5]['badge'], False)
        self.assertEqual((r[6]['badge'], r[6]['flag']), (True, False))

    def test_a_paste_inside_the_app_never_touches_it(self):
        r = self.walk([['q', ['open']], ['q', ['paste', 'bcrt1qexample']], ['q', ['resolveError']], ['recipients', None]])
        self.assertEqual([x['badge'] for x in r[:3]], [True, True, True])
        self.assertEqual(r[2]['seen'], [True])
        self.assertEqual(r[3], ['bcrt1qexample'])

    def test_a_cold_start_by_a_link_never_shows_the_dot_before_the_page(self):
        r = self.walk([['q', ['coldStart', 'lightning:LNURL1EXAMPLE']], ['settle', 0.3], ['q', ['state']],
                       ['resolved', None], ['q', ['valid']]])
        self.assertEqual((r[0]['badge'], r[0]['pending']), (False, 'lightning:LNURL1EXAMPLE'))
        self.assertEqual((r[2]['badge'], r[2]['flag'], r[2]['pending']), (False, True, ''))
        self.assertEqual((r[4]['badge'], r[4]['top']), (True, 'stubInvoicePage'))
        self.assertEqual(r[4]['seen'], [False, True])  # no state of the view had the dot before the page


class TestBadgePlaces(_Scenes):
    """behaviour: the real M3ListItem with badge: true; the text's width by a TextMetrics (a second implementation)"""

    def row(self, headline, lines=1, **kw):
        scene = _LIST.replace('SCENE_HEADLINE', json.dumps(headline)).replace('SCENE_LINES', str(lines))
        return self.play(scene, [M], keys=kw.pop('keys', {}), **kw)[0]

    def test_after_a_short_headline(self):
        r = self.row('Version 1.0.1')
        head, dot = r['head'], r['dot']
        self.assertEqual(dot['size'], 6)
        self.assertAlmostEqual(dot['box'][0], head[0] + r['advance'] + 4, delta=1)

    def test_eight_dp_above_100_percent(self):
        r = self.row('Version 1.0.1', keys={'qml_m3_text_scale': 125})
        self.assertEqual(r['dot']['size'], 8)
        self.assertAlmostEqual(r['dot']['box'][0], r['head'][0] + r['advance'] + 4, delta=1)

    def test_after_the_ellipsis_of_a_cut_headline_inside_the_row(self):
        r = self.row('A headline far too long to be shown on one line of a phone')
        head, dot, row = r['head'], r['dot'], r['box']
        self.assertTrue(r['headTruncated'])
        # the headline's column is narrower by the dot + 4: the dot right of it, before the chevron, in the row
        self.assertGreaterEqual(dot['box'][0], head[0] + head[2] - 1)
        self.assertLessEqual(dot['box'][0] + dot['size'], r['trailing'][0])
        self.assertLessEqual(dot['box'][0] + dot['size'], row[0] + row[2])

    def test_after_the_last_word_of_a_wrapped_headline(self):
        r = self.row('Version 1.0.1 of a headline that wraps on two lines here', lines=2)
        self.assertEqual(r['headLines'], 2)
        head, dot = r['head'], r['dot']
        self.assertGreater(dot['box'][1], head[1] + head[3] / 2 - 4)  # on the second line
        self.assertLess(dot['box'][0], head[0] + head[2])             # after a last line shorter than the column

    def test_rtl_on_the_left_of_the_headline(self):
        r = self.row('حول البرنامج')
        head, dot = r['head'], r['dot']
        # (1.5: the shaped Arabic run and the TextMetrics differ by a fraction of a pixel more than a Latin one)
        self.assertAlmostEqual(dot['box'][0] + dot['size'], head[0] + head[2] - r['advance'] - 4, delta=1.5)

    def test_top_at_the_top_of_the_capitals(self):
        # one line at 100 % and 150 %, and the second line of a wrapped headline (two lines of capitals)
        for text, lines, scale in (('VERSION', 1, 100), ('VERSION', 1, 150), ('VERSION ' * 6, 2, 100)):
            with self.subTest(text=text, scale=scale):
                scene = _LIST.replace('SCENE_HEADLINE', json.dumps(text.strip())).replace('SCENE_LINES', str(lines))
                r = self.play(scene, [M, ['q', ['hideDot']], ['settle', 0.3], ['grab', 0]],
                              keys={'qml_m3_text_scale': scale})
                self.assertEqual(r[0]['headLines'], lines)
                dot_top = r[0]['dot']['box'][1] - r[0]['box'][1]
                ink_top = r[3]  # of the first line
                self.assertIsNotNone(ink_top)
                line = (r[0]['head'][3] / lines) if lines > 1 else 0
                self.assertAlmostEqual(dot_top, ink_top + line, delta=1)


class TestTimesThree(_Scenes):
    """behaviour: ×3 (system font 2.0 × Text size 150 %) at 360 and 320 dp"""

    def test_version_row_and_sheet(self):
        for width in (360, 320):
            with self.subTest(width=width):
                r = self.play(_ABOUT, [M, ['q', ['tap']], ['settle', 0.6], M], keys=dict(UPDATE, qml_m3_text_scale=150),
                              system=2.0, width=width)
                row = r[0]['row']
                self.assertEqual(row['headline'], 'Version 1.0.1')   # whole: not cut
                self.assertFalse(row['headTruncated'])
                self.assertEqual(row['dot']['size'], 8)
                box, dot = row['box'], row['dot']['box']
                self.assertGreaterEqual(dot[0], box[0])
                self.assertLessEqual(dot[0] + dot[2], box[0] + box[2])
                self.assertLessEqual(row['trailing'][0] + row['trailing'][2], box[0] + box[2])
                self.assertEqual(row['supporting'], "What's new")
                sheet = r[3]['sheet']
                self.assertEqual([i['text'] for i in sheet['items']], NOTES_101)
                for t in sheet['items'] + sheet['versions']:
                    self.assertFalse(t['truncated'])
                    self.assertLessEqual(t['box'][0] + t['box'][2], sheet['box'][0] + sheet['box'][2])
                last = sheet['items'][-1]['box']
                wholly = last[1] + last[3] <= sheet['flick'][1] + sheet['flick'][3]
                self.assertTrue(wholly or sheet['interactive'], sheet)

    def test_settings_about_row(self):
        for width in (360, 320):
            with self.subTest(width=width):
                r = self.play(_SETTINGS, [M], keys=dict(UPDATE, qml_m3_text_scale=150), system=2.0, width=width)
                row = r[0]['row']
                self.assertEqual((row['headline'], row['headTruncated'], row['dot']['size']), ('About', False, 8))
                box, dot = row['box'], row['dot']['box']
                self.assertLessEqual(dot[0] + dot[2], box[0] + box[2])
