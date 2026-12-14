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
  (app.pendingIntent) until the invoice page stands, or the resolution or the validation fails, or an LNURL dialog is
  cancelled, or the LNURL withdrawal dialog closes; an LNURL pay that asks for its invoice keeps it gone until the page,
  and an LNURL-pay request that ends with no answer (busy false, no signal) brings it back; a page the stack does not
  give brings it back; a paste inside the app (PaymentFlow.dispatch) never touches it; a cold start by a link: the
  view is created with the link held and no state of the view ever had the dot before the invoice page. With the
  stand-in stack pushing as main.qml's stackPage does (the style's transition, `done` at its start; also refused once
  and asked again after the event): the state at every change of the dot, of the view's visibility and opacity and of
  the stack's busy never has the dot on a drawn view (visible, opacity above 0), and the dot is back once the stack is
  idle — for an LNURL pay, a link asked again by the stack and a BOLT11 invoice with the warning of no channels (whose
  page that follows ends the link).
- TestSheetAndLink: the real AboutPage's sheet "What's new" open over the real WalletMainView, a link from outside: the
  sheet is closed in the same event as the invoice page goes on top; the config file holds what the sheet's opening
  wrote, before and after.
- TestSheetBullets: the real WhatsNewSheet over notes in English and in Arabic (ar_SA): the "•" of an item on the side
  where its text starts (left / right, the text's own alignment), the text 20 dp from that side (design 6.1).
- TestBadgePlaces (acceptance 7): the dot after the headline of a list row — 4 dp after the last letter (the text's
  width measured by a SECOND implementation, a TextMetrics of the same font), 6 dp at 100 %, 8 dp above; after the "…"
  of a shortened one-line headline (inside the row); after the last word of a wrapped headline; on the left of an
  Arabic headline (it ends on the left); its top at the top of the capitals (the first row of ink of the headline,
  measured on the grabbed image of the row with the dot hidden).
- TestBadgePlacesMirrored (track rtl-mirror): the same row in the mirrored app (QEConfig started in Arabic, the window's
  two LayoutMirroring lines cut out of main.qml as text — a linter part): a Latin headline and its dot at the mirror
  images of their English places, a cut one's dot between the chevron and the headline, an Arabic one's on its left.
- TestTimesThree (acceptance 7, design 15): the system font 2.0 × «Text size» 150 % at 360 and at 320 dp: the version
  row (headline whole — «Version 1.0.1» not cut — the dot 8 dp inside the row, «What's new», the chevron inside the
  row), the row «About» of Settings with its dot inside the row, the sheet (every item drawn whole, nothing wider than
  the sheet; the first version's items wholly on the first screen of the sheet or the sheet scrolls).
- TestEarlierVersions (BR-263, design 6.3): the real AboutPage, WhatsNewSheet and QENews at 1.0.2 over a seen 1.0.1:
  the sheet shows «Version 1.0.2» and, below its last item, the text button «Earlier versions» (its label in line
  with the heading, the ⌄ 4 dp after it); a tap appends «Version 1.0.1» below and the button goes; the config file the
  same before and after the tap, no dot back; shown again, 1.0.2 and the button again. Eight invented versions: each
  tap appends the next five, the button stays while an older one exists. A fresh install of 1.0.2: the button too.
  Notes of one version only: no button.
- TestEarlierNothingCut (BR-263): the button and the versions it appends at 360 dp ×1, 360 and 320 dp ×3, light and
  dark: the label whole and inside the sheet (it wraps at ×3 rather than being cut), the ⌄ 4 dp after the end of its
  last line (measured by a TextMetrics of that line, a second implementation) and centred on it, inside the sheet; the
  label in primary.
- TestEarlierRightToLeft (BR-263, design 6.1 and B6: mirrored as the "•" of the items): the label from the app's
  translator over the shipped catalog — Arabic (ar_SA) and Persian (fa_IR), laid out from the right — at 320 dp ×3 (it
  wraps) and Arabic at 360 dp ×1 (one line): the button at the right edge (the label's right edge in line with the
  heading's), the ⌄ on the LEFT of the label's last line, 4 dp before where that line starts (its advance by a
  TextMetrics, a second implementation) and centred on it, no ink of the label under the ⌄ nor beside it over the line
  (the grabbed image with the ⌄ hidden), nothing cut, inside the sheet; English at 320 dp ×3 in the same cell as before
  (in line with the heading on the left, the ⌄ on the right of the last line).

Expected values: literals (the English texts of design 9, the notes written here, the colours and sizes of design
4.8, the hanging indent of design 6.1, the nodes).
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
        (qeapp.FeeSlider, 'FeeSlider'), (qeapp.QELnurlAuth, 'LnurlAuth')]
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
    authRequested = pyqtSignal([object, str], arguments=['pi', 'message'])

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
ctx.setContextProperty('BUILD', {'app_version': args.get('current', '1.0.1'), 'electrum_version': '4.8.4', 'protocol_version': '[1.4, 1.6]',
                                 'qt_version': 'qt-x', 'pyqt_version': 'pyqt-x'})
ctx.setContextProperty('SCENE_WIDTH', args.get('width', 360))
ctx.setContextProperty('SCENE_STACK', args.get('stack', 'immediate'))
if args.get('news', True):
    news = QENews(sc, current_version=args.get('current', '1.0.1'), notes_dir=args['notes'], debug_build=args.get('debug', False),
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
    elif op == 'translate':  # BR-263: the app's translator over the shipped catalog of language arg, compiled by the
        # shipped compiler (as tests/qml/explain_money_scene.py), installed once the scene stands (installed before, the
        # QML loader thread would call the Python translator: a deadlock), every text re-translated
        import importlib.util
        from electrum import i18n
        from electrum.gui.common_qt.i18n import ElectrumTranslator
        locale = os.path.join(sys.argv[3], 'contrib', 'platurum', 'locale')
        spec = importlib.util.spec_from_file_location('i18n_tool', os.path.join(locale, 'i18n_tool.py'))
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        fork, empty = os.path.join(args['data'], 'fork'), os.path.join(args['data'], 'empty')
        os.makedirs(empty, exist_ok=True)
        tool.compile_po(os.path.join(locale, 'po', arg + '.po'), os.path.join(fork, arg, 'LC_MESSAGES', 'platurum.mo'))
        i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty
        translator = ElectrumTranslator()
        app.installTranslator(translator)
        i18n.set_language(arg)
        engine.retranslate()
        settle(0.3)
        out.append(None)
    elif op == 'ink':  # BR-263: the ink (a pixel darker than the light page) of answer arg's boxes: the first and last
        # column with ink inside `band`, and the count of ink pixels inside `icon` (window coordinates)
        img = w.grabWindow()
        k = w.devicePixelRatio()
        x, y, bw, bh = out[arg]['band']
        cols = [xx / k for xx in range(int(x * k), int((x + bw) * k))
                if any(img.pixelColor(xx, yy).lightness() < 200 for yy in range(int(y * k), int((y + bh) * k)))]
        x, y, bw, bh = out[arg]['icon']
        under = sum(1 for xx in range(int(x * k), int((x + bw) * k)) for yy in range(int(y * k), int((y + bh) * k))
                    if img.pixelColor(xx, yy).lightness() < 200)
        out.append({'cols': [min(cols), max(cols)] if cols else None, 'under': under})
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
        // BR-263: the button "Earlier versions", its label and its ⌄
        var b = _named(flick, 'whatsNewEarlier')
        if (b) {
            var label = _named(b, 'whatsNewEarlierLabel')
            var icon = null
            var kids = label.parent.children
            for (var k = 0; k < kids.length; k++)
                if (kids[k].iconName === 'expand_more')
                    icon = kids[k]
            // the second implementation: the advance of the label's last line in the same font (the label is two
            // words: one line, or the last word on the second)
            var tm = Qt.createQmlObject('import QtQuick; TextMetrics {}', app)
            tm.font.family = label.font.family
            tm.font.pixelSize = label.font.pixelSize
            tm.font.letterSpacing = label.font.letterSpacing
            tm.font.weight = label.font.weight
            tm.text = label.lineCount === 1 ? label.text : label.text.split(' ').slice(-1)[0]
            var lastAdvance = tm.advanceWidth
            tm.destroy()
            out.earlier = { visible: b.visible, box: _box(b), text: label.text, label: _box(label),
                            lastAdvance: lastAdvance, align: label.effectiveHorizontalAlignment,
                            truncated: label.truncated, lines: label.lineCount, color: '' + label.color,
                            contentWidth: label.contentWidth,
                            icon: icon ? _box(icon) : null, iconVisible: icon ? icon.visible : null }
        } else {
            out.earlier = null
        }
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
    // BR-263: a tap on "Earlier versions" of the open sheet
    function earlier() { _named(page._whatsNewSheet.contentItem, 'whatsNewEarlier').clicked(); return measure() }
    // BR-263: the open sheet scrolled to its end (the button in view for a grab)
    function earlierInView() {
        var flick = _named(page._whatsNewSheet.contentItem, 'whatsNewFlick')
        flick.contentY = Math.max(0, flick.contentHeight - flick.height)
        return 'null'
    }
    // BR-263: the ⌄ of "Earlier versions" hidden (the label's ink alone is grabbed next): the band of the label's last
    // line across the whole button and the ⌄'s box, in window coordinates
    function earlierInk() {
        var b = _named(page._whatsNewSheet.contentItem, 'whatsNewEarlier')
        var label = _named(b, 'whatsNewEarlierLabel')
        var icon = null
        var kids = label.parent.children
        for (var k = 0; k < kids.length; k++)
            if (kids[k].iconName === 'expand_more')
                icon = kids[k]
        var lb = _box(label), bb = _box(b), ib = _box(icon)
        var line = label.height / Math.max(1, label.lineCount)
        icon.visible = false
        return JSON.stringify({ band: [bb[0], lb[1] + lb[3] - line, bb[2], line], icon: ib })
    }
    // every item of the open sheet: its row, its text (the box and the alignment the text takes: 1 left, 2 right) and
    // the "•" of the row (the other Text of the row that shows "•"), in window coordinates
    function bullets() {
        var flick = _named(page._whatsNewSheet.contentItem, 'whatsNewFlick')
        return JSON.stringify(_all(flick, 'whatsNewItem', []).map(function(t) {
            var row = t.parent
            var bullet = null
            for (var i = 0; i < row.children.length; i++)
                if (row.children[i] !== t && row.children[i].text === '•')
                    bullet = row.children[i]
            return { text: t.text, row: _box(row), box: _box(t), align: t.effectiveHorizontalAlignment,
                     bullet: bullet ? _box(bullet) : null }
        }))
    }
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
               'property var invoiceParser; property var requestDetails; property var pi; ' \
               'Component.onCompleted: app.lastDialog = this }\n'

_WALLET = _WINDOW_HEAD + r'''
    property string pendingIntent: ''
    property var routes: ({})
    property alias stack: stackView
    property Component messageDialog: Component { Popup { property string title; property string iconName;
                                                         property string text; objectName: 'stubMessage' } }
    function showScreenError() {}
    function loadPage(url) { var c = Qt.createComponent(url); return c.status === Component.Ready ? c : null }
    function makePage(component, properties) { return component }
    // SCENE_STACK: 'immediate' — the page at once; 'animated' — pushed with the style's transition, `done(page)` at
    // its start (as main.qml's stackPage: mainStackView.push(component, props), then done); 'refuse' — no page and no
    // `done` (as main.qml when the page it was to replace is gone, or the stack refused it a second time); 'again' —
    // refused once and asked again after the event (Qt.callLater, as main.qml when the stack is busy), then 'animated'
    function stackPage(component, properties, target, done, failed, _retry) {
        if (SCENE_STACK === 'refuse' || (SCENE_STACK === 'again' && !_retry)) {
            if (SCENE_STACK === 'again')
                Qt.callLater(function() { app.stackPage(component, properties, target, done, failed, true) })
            return null
        }
        var page = target ? stackView.replace(target, component, properties)
                          : SCENE_STACK === 'immediate' ? stackView.push(component, properties, StackView.Immediate)
                                                        : stackView.push(component, properties)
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
                                dotsDrawn: dots.filter(function(d) { return d.visible }).length, busy: stackView.busy })
    }
    // from watch(): the state at every change of the dot, of the view's visibility and opacity and of the stack's busy
    property var trace: []
    function _trace() {
        trace.push({ badge: view._settingsBadge, visible: view.visible, opacity: view.opacity, busy: stackView.busy })
    }
    function watch() {
        trace = []
        _trace()
        view._settingsBadgeChanged.connect(_trace)
        view.visibleChanged.connect(_trace)
        view.opacityChanged.connect(_trace)
        stackView.busyChanged.connect(_trace)
        return state()
    }
    function traced() { return JSON.stringify(trace) }
    function invalid() { view.paymentFlow.invoiceParser.validationError('unknown', 'Unknown invoice'); return state() }
    function withdraw() { view.paymentFlow.requestDetails.needsLNURLUserInput(); return state() }
    // as the real parser for a BOLT11 invoice while the wallet has no channels (qeinvoice.py,
    // _update_from_payment_identifier): the warning, then the invoice is valid
    function noChannels() {
        view.paymentFlow.invoiceParser.validationWarning('no_channels', 'no channels')
        view.paymentFlow.invoiceParser.validationSuccess()
        return state()
    }
    // the LNURL-pay invoice request ends with no answer: busy false and nothing else (qeinvoice.py _on_lnurl_finished
    // catching an exception, e.g. on_lnurl_invoice refusing an invoice for another amount)
    function busyOff() { view.paymentFlow.invoiceParser.setBusy(false); return state() }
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

# the wallet scene with the real AboutPage beside it (hidden): its sheet "What's new" opened over the wallet's view
assert _WALLET.endswith('}\n')
_WALLET_ABOUT = _WALLET[:-2] + r'''
    AboutPage { id: about; visible: false; width: 360; height: 100 }
    function openSheet() { about.openWhatsNew(); return sheetState() }
    function sheetState() {
        var s = about._whatsNewSheet
        return JSON.stringify({ sheet: s ? { opened: s.opened, visible: s.visible } : null,
                                top: stackView.currentItem ? stackView.currentItem.objectName : null })
    }
    function linkOverSheet(uri) { app.pendingIntent = uri; return sheetState() }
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
        for d in ('LnurlPayDialog', 'LnurlWithdrawDialog', 'LnurlAuthDialog'):  # BR-567: the login window too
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

    # the ends of the link without its page (B3, B2, A3): an error, the withdrawal dialog, a request with no answer,
    # a page that is not shown

    def test_a_validation_error_brings_the_dot_back(self):
        r = self.walk([['q', ['open']], ['q', ['link', 'bitcoin:garbage']], ['resolved', None], ['q', ['invalid']]])
        self.assertEqual((r[1]['badge'], r[1]['flag']), (False, True))
        self.assertEqual((r[3]['badge'], r[3]['flag'], r[3]['dotsDrawn']), (True, False, 1))

    def test_the_withdrawal_dialog_closed_brings_the_dot_back(self):
        r = self.walk([['q', ['open']], ['q', ['link', 'lightning:LNURL1WITHDRAW']], ['q', ['withdraw']],
                       ['settle', 0.3], ['q', ['state']], ['q', ['cancelDialog']], ['settle', 0.3], ['q', ['state']]])
        self.assertEqual((r[4]['badge'], r[4]['flag']), (False, True))   # the dialog is the link's page
        self.assertEqual((r[7]['badge'], r[7]['flag'], r[7]['dotsDrawn']), (True, False, 1))

    def test_an_lnurl_pay_request_with_no_answer_brings_the_dot_back(self):
        r = self.walk([['q', ['open']], ['q', ['link', 'lightning:LNURL1EXAMPLE']], ['resolved', None],
                       ['q', ['lnurlPay']], ['settle', 0.3], ['q', ['payInDialog']], ['settle', 0.3],
                       ['q', ['busyOff']], ['settle', 0.3], ['q', ['state']]])
        self.assertEqual((r[5]['badge'], r[5]['flag']), (False, True))
        self.assertEqual((r[9]['badge'], r[9]['flag'], r[9]['depth'], r[9]['dotsDrawn']), (True, False, 1, 1))

    def test_a_page_that_is_not_shown_brings_the_dot_back(self):
        r = self.walk([['q', ['open']], ['q', ['link', 'bitcoin:bcrt1qexample?amount=0.001']], ['resolved', None],
                       ['q', ['valid']], ['settle', 0.3], ['q', ['state']]], stack='refuse')
        self.assertEqual((r[1]['badge'], r[1]['flag']), (False, True))
        self.assertEqual((r[5]['badge'], r[5]['flag'], r[5]['depth'], r[5]['dotsDrawn']), (True, False, 1, 1))

    # the page with the style's transition (B1): the dot comes back once the page stands, never on the view it leaves

    def _drawn(self, trace):
        return [t for t in trace if t['badge'] and t['visible'] and t['opacity'] > 0]

    def _busy(self, trace):  # the stack's busy along the trace, repeats dropped
        return [b for i, b in enumerate(t['busy'] for t in trace) if i == 0 or trace[i - 1]['busy'] != b]

    def test_lnurl_pay_the_dot_comes_back_when_the_page_stands(self):
        r = self.walk([['q', ['open']], ['q', ['link', 'lightning:LNURL1EXAMPLE']], ['resolved', None],
                       ['q', ['lnurlPay']], ['settle', 0.3], ['q', ['payInDialog']], ['settle', 0.3], ['q', ['watch']],
                       ['q', ['invoiceFetched']], ['settle', 0.6], ['q', ['state']], ['q', ['traced']]],
                      stack='animated')
        self.assertEqual((r[8]['flag'], r[8]['busy'], r[8]['top']), (True, True, 'stubInvoicePage'))
        self.assertEqual((r[10]['badge'], r[10]['flag'], r[10]['busy'], r[10]['top']),
                         (True, False, False, 'stubInvoicePage'))
        trace = r[11]
        self.assertEqual((trace[0]['badge'], trace[0]['visible'], trace[0]['opacity']), (False, True, 1))
        self.assertEqual(self._busy(trace), [False, True, False])
        self.assertEqual(self._drawn(trace), [])

    def test_no_channels_the_page_that_follows_ends_it(self):
        # the real parser warns of no channels, then the invoice is valid: its page ends the link, not the warning
        r = self.walk([['q', ['open']], ['q', ['link', 'lightning:lnbcrt1example']], ['resolved', None],
                       ['q', ['watch']], ['q', ['noChannels']], ['settle', 0.6], ['q', ['state']], ['q', ['traced']]],
                      stack='animated')
        self.assertEqual((r[4]['flag'], r[4]['busy'], r[4]['top']), (True, True, 'stubInvoicePage'))
        self.assertEqual((r[6]['badge'], r[6]['flag'], r[6]['busy'], r[6]['top']),
                         (True, False, False, 'stubInvoicePage'))
        self.assertEqual(self._busy(r[7]), [False, True, False])
        self.assertEqual(self._drawn(r[7]), [])

    def test_a_page_asked_again_after_the_event_ends_it_when_it_stands(self):
        r = self.walk([['q', ['open']], ['q', ['link', 'bitcoin:bcrt1qexample?amount=0.001']], ['resolved', None],
                       ['q', ['watch']], ['q', ['valid']], ['settle', 0.6], ['q', ['state']], ['q', ['traced']]],
                      stack='again')
        self.assertEqual((r[4]['flag'], r[4]['depth']), (True, 1))    # not taken yet: asked again after this event
        self.assertEqual((r[6]['badge'], r[6]['flag'], r[6]['busy'], r[6]['top']),
                         (True, False, False, 'stubInvoicePage'))
        self.assertEqual(self._busy(r[7]), [False, True, False])
        self.assertEqual(self._drawn(r[7]), [])


class TestAnswerDuringTheDialogsExit(_Scenes):
    """behaviour (BR-256 §4.3, re-review B of round 1): the LNURL service answers while the dialog's exit transition runs
    (the stand-in dialog is a Material Popup, closing like the real M3 dialog), so the invoice page's push starts before
    the dialog's `closed`; that `closed` must not end the link while the page still slides in -- the bar's dot is never
    drawn on the leaving view"""

    def test_no_dot_while_the_page_slides_in(self):
        for delay in (0.12, 0.18):
            with self.subTest(delay=delay):
                r = self.play(_WALLET, [['q', ['open']], ['q', ['link', 'lightning:LNURL1EXAMPLE']],
                                        ['resolved', None], ['q', ['lnurlPay']], ['settle', 0.3], ['q', ['watch']],
                                        ['q', ['payInDialog']], ['settle', delay], ['q', ['invoiceFetched']],
                                        ['settle', 0.6], ['q', ['state']], ['q', ['traced']]],
                              copy='wallet', keys=UPDATE, stack='animated')
                drawn = [t for t in r[11] if t['badge'] and t['visible'] and t['opacity'] > 0]
                self.assertEqual([], drawn)


class TestSheetAndLink(_Scenes):
    """behaviour: the real AboutPage's sheet "What's new" open over the real WalletMainView, then a payment link from
    outside: the sheet closes, the payment's page is on top, the record of the news stays as the sheet's opening wrote
    it (A2/B5)"""

    def test_a_link_from_outside_closes_the_sheet(self):
        r = self.play(_WALLET_ABOUT, [['q', ['open']], ['q', ['openSheet']], ['settle', 0.6], ['q', ['sheetState']],
                                      ['stored', None], ['q', ['linkOverSheet', 'bitcoin:bcrt1qexample?amount=0.001']],
                                      ['settle', 0.6], ['q', ['sheetState']], ['stored', None]],
                      copy='wallet', keys=UPDATE, sync=True)
        self.assertEqual((r[3]['sheet'], r[3]['top']), ({'opened': True, 'visible': True}, 'M3WalletMainView'))
        self.assertEqual(r[4], ['1.0.0', {'whatsnew': '1.0.1'}, '1.0.0'])
        self.assertEqual(r[5]['top'], 'stubInvoicePage')
        self.assertEqual(r[5]['sheet'], None)   # closed in the same event as the page went on top
        self.assertEqual((r[7]['sheet'], r[7]['top']), (None, 'stubInvoicePage'))
        self.assertEqual(r[8], ['1.0.0', {'whatsnew': '1.0.1'}, '1.0.0'])


class TestSheetBullets(_Scenes):
    """behaviour: the real WhatsNewSheet: the "•" of an item stands where the item's text starts, the text 20 dp from
    it (design 6.1, a hanging indent of 20): on the left of an English item, on the right of an Arabic one (A1/B6)"""

    def bullets(self, language, items):
        notes = os.path.join(self.tmp, 'notes-' + language)
        os.makedirs(os.path.join(notes, '1.0.1'), exist_ok=True)
        for lang, texts in (('en', NOTES_101), (language, items)):
            with open(os.path.join(notes, '1.0.1', lang + '.txt'), 'w', encoding='utf-8') as f:
                f.write(''.join('• ' + x + '\n' for x in texts))
        return self.play(_ABOUT, [['q', ['tap']], ['settle', 0.6], ['q', ['bullets']]], keys=UPDATE, notes=notes,
                         language=language)[2]

    def test_left_to_right(self):
        r = self.bullets('en', NOTES_101)
        self.assertEqual([x['text'] for x in r], NOTES_101)
        for x in r:
            with self.subTest(text=x['text']):
                row, box, bullet = x['row'], x['box'], x['bullet']
                self.assertEqual(x['align'], 1)                                  # left
                self.assertAlmostEqual(bullet[0], row[0], delta=0.5)             # the "•" at the row's left edge
                self.assertAlmostEqual(box[0], row[0] + 20, delta=0.5)           # the text 20 right of it
                self.assertAlmostEqual(box[0] + box[2], row[0] + row[2], delta=0.5)

    def test_right_to_left(self):
        arabic = ['تغيير أول.', 'تغيير ثان في التطبيق.', 'وثالث.']
        r = self.bullets('ar_SA', arabic)
        self.assertEqual([x['text'] for x in r], arabic)
        for x in r:
            with self.subTest(text=x['text']):
                row, box, bullet = x['row'], x['box'], x['bullet']
                self.assertEqual(x['align'], 2)                                  # right: the text starts on the right
                self.assertAlmostEqual(bullet[0] + bullet[2], row[0] + row[2], delta=0.5)   # the "•" at the right edge
                self.assertAlmostEqual(box[0] + box[2], row[0] + row[2] - 20, delta=0.5)    # the text 20 left of it
                self.assertAlmostEqual(box[0], row[0], delta=0.5)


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


class TestBadgePlacesMirrored(_Scenes):
    """behaviour (track rtl-mirror, review B P3 of fix round 1): the same real M3ListItem in the mirrored app — the real
    QEConfig started in Arabic (ar_SA) and the window given the two LayoutMirroring lines cut out of main.qml as text
    (a linter part): the dot stands where the headline ends, at its left — for a Latin headline the mirror image of its
    English place (the row and its headline mirrored, the dot 4 dp left of the text), after the "…" of a cut one inside
    the row (between the chevron, now at the left, and the headline), and on the left of an Arabic headline"""

    def row(self, headline, mirrored):
        scene = _LIST.replace('SCENE_HEADLINE', json.dumps(headline)).replace('SCENE_LINES', '1')
        keys = {}
        if mirrored:
            from .explain_money_scene import mirror_from_main_qml
            assert scene.count('    visible: true\n') == 1
            scene = scene.replace('    visible: true\n', '    visible: true\n' + mirror_from_main_qml() + '\n')
            keys = {'language': 'ar_SA'}
        return self.play(scene, [M], keys=keys)[0]

    def test_a_short_latin_headline_at_the_mirror_place(self):
        en, ar = self.row('Version 1.0.1', False), self.row('Version 1.0.1', True)
        width = en['box'][2]
        self.assertEqual((0, 0, width, 6, 6), (en['box'][0], ar['box'][0], ar['box'][2], en['dot']['size'],
                                               ar['dot']['size']))
        # the headline's box and the dot at the mirror images of their English places (across the row, at x 0)
        self.assertAlmostEqual(width - en['head'][0] - en['head'][2], ar['head'][0], delta=1, msg=f'{en} {ar}')
        self.assertAlmostEqual(en['head'][2], ar['head'][2], delta=1, msg=f'{en} {ar}')
        self.assertAlmostEqual(width - en['dot']['box'][0] - en['dot']['size'], ar['dot']['box'][0], delta=1,
                               msg=f'{en} {ar}')
        # 4 dp left of the text, which ends at the headline's right edge (the second implementation's width)
        self.assertAlmostEqual(ar['head'][0] + ar['head'][2] - ar['advance'] - 4, ar['dot']['box'][0] + 6, delta=1)

    def test_after_the_ellipsis_of_a_cut_headline_inside_the_row(self):
        en = self.row('A headline far too long to be shown on one line of a phone', False)
        ar = self.row('A headline far too long to be shown on one line of a phone', True)
        self.assertEqual([True, True], [en['headTruncated'], ar['headTruncated']])
        width = en['box'][2]
        self.assertAlmostEqual(width - en['head'][0] - en['head'][2], ar['head'][0], delta=1, msg=f'{en} {ar}')
        self.assertAlmostEqual(width - en['dot']['box'][0] - en['dot']['size'], ar['dot']['box'][0], delta=1,
                               msg=f'{en} {ar}')
        # left of the headline, right of the chevron (now at the left), in the row. The chevron is drawn mirrored in the
        # mirrored app (M3Icon's list, test_qml_rtl_scenes TestIcons): the corner (0, 0) that _box maps is its RIGHT
        # edge there — at the mirror image of its English left edge
        trailing, dot, head = ar['trailing'], ar['dot']['box'], ar['head']
        self.assertAlmostEqual(width - en['trailing'][0], trailing[0], delta=1, msg=f'{en} {ar}')
        self.assertLessEqual(dot[0] + ar['dot']['size'], head[0] + 1)
        self.assertGreaterEqual(dot[0], trailing[0])
        self.assertGreaterEqual(dot[0], ar['box'][0])

    def test_an_arabic_headline_on_its_left(self):
        r = self.row('حول البرنامج', True)
        head, dot = r['head'], r['dot']
        # (1.5: the shaped Arabic run and the TextMetrics differ by a fraction of a pixel more than a Latin one)
        self.assertAlmostEqual(dot['box'][0] + dot['size'], head[0] + head[2] - r['advance'] - 4, delta=1.5)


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


# BR-263: "Earlier versions" (design 6.3) — notes of several versions, written here
NOTES_102 = ['A change of 1.0.2.', 'Another change of 1.0.2.']
SEEN_101 = {'platurum_terms_of_use_accepted': 1, 'platurum_news_installed_from': '1.0.0',
            'platurum_news_seen': {'whatsnew': '1.0.1'}, 'platurum_whatsnew_from': '1.0.0'}
NO_QML_ERROR = ('error', 'TypeError', 'ReferenceError')


def _notes(tmp, name, notes):
    top = os.path.join(tmp, 'notes-' + name)
    for v, items in notes.items():
        os.makedirs(os.path.join(top, v), exist_ok=True)
        with open(os.path.join(top, v, 'en.txt'), 'w', encoding='utf-8') as f:
            f.write(''.join('• ' + x + '\n' for x in items))
    return top


def _versions(sheet):
    return [v['text'] for v in sheet['versions']]


class TestEarlierVersions(_Scenes):
    """behaviour (BR-263, design 6.3, acceptance 1-4): the real AboutPage, WhatsNewSheet and QENews; the button
    "Earlier versions" at the bottom of the sheet appends the next 5 older versions and goes when none is left; the
    config file read back from the disk is the same before and after a tap, the dots as they were"""

    def qml_errors(self):
        return [x for x in self.said if 'qml' in x.lower() and any(k in x for k in NO_QML_ERROR)]

    def test_1_0_2_over_a_seen_1_0_1(self):
        notes = _notes(self.tmp, 'two', {'1.0.1': NOTES_101, '1.0.2': NOTES_102})
        r = self.play(_ABOUT, [M, ['q', ['tap']], ['settle', 0.6], M, ['stored', None],
                               ['q', ['earlier']], ['settle', 0.3], M, ['stored', None],
                               ['q', ['closeSheet']], ['settle', 0.5], ['q', ['tap']], ['settle', 0.6], M,
                               ['stored', None]],
                      keys=SEEN_101, notes=notes, current='1.0.2')
        self.assertEqual(r[0]['lit'], NODES)
        opened = r[3]['sheet']
        self.assertEqual(_versions(opened), ['Version 1.0.2'])
        self.assertEqual([i['text'] for i in opened['items']], NOTES_102)
        button = opened['earlier']
        self.assertEqual((button['visible'], button['text']), (True, 'Earlier versions'))
        # at the bottom, below the last item; its label in line with the heading (a text button pulled out by its
        # padding, the design's mockup v2), the ⌄ 4 dp after the label
        last = opened['items'][-1]['box']
        self.assertGreaterEqual(button['box'][1], last[1] + last[3])
        self.assertAlmostEqual(button['label'][0], opened['versions'][0]['box'][0], delta=0.5)
        self.assertAlmostEqual(button['icon'][0], button['label'][0] + button['label'][2] + 4, delta=0.5)
        self.assertEqual(r[4], ['1.0.0', {'whatsnew': '1.0.2'}, '1.0.1'])
        after = r[7]
        self.assertEqual(_versions(after['sheet']), ['Version 1.0.2', 'Version 1.0.1'])   # newer above older
        self.assertEqual([i['text'] for i in after['sheet']['items']], NOTES_102 + NOTES_101)
        self.assertFalse(after['sheet']['earlier']['visible'])   # nothing older has notes
        self.assertEqual(after['lit'], [])
        self.assertIsNone(after['row']['dot'])
        self.assertEqual(r[8], ['1.0.0', {'whatsnew': '1.0.2'}, '1.0.1'])   # the tap wrote nothing
        again = r[13]['sheet']   # acceptance 3: the repeat show (no dots) — 1.0.2 again, the button again
        self.assertEqual(_versions(again), ['Version 1.0.2'])
        self.assertTrue(again['earlier']['visible'])
        self.assertEqual(r[14], ['1.0.0', {'whatsnew': '1.0.2'}, '1.0.1'])
        self.assertEqual(self.qml_errors(), [])

    def test_five_at_a_time(self):
        # acceptance 2: eight invented versions; 1.0.8 shown, a tap: 1.0.7-1.0.3, the button stays; a tap: 1.0.2, 1.0.1
        many = {'1.0.%d' % k: ['Item of 1.0.%d' % k] for k in range(1, 9)}
        notes = _notes(self.tmp, 'many', many)
        keys = dict(SEEN_101, platurum_news_seen={'whatsnew': '1.0.7'})
        r = self.play(_ABOUT, [['q', ['tap']], ['settle', 0.6], M, ['q', ['earlier']], ['settle', 0.3], M,
                               ['q', ['earlier']], ['settle', 0.3], M, ['stored', None]],
                      keys=keys, notes=notes, current='1.0.8')
        self.assertEqual(_versions(r[2]['sheet']), ['Version 1.0.8'])
        self.assertTrue(r[2]['sheet']['earlier']['visible'])
        self.assertEqual(_versions(r[5]['sheet']), ['Version 1.0.8', 'Version 1.0.7', 'Version 1.0.6',
                                                    'Version 1.0.5', 'Version 1.0.4', 'Version 1.0.3'])
        self.assertTrue(r[5]['sheet']['earlier']['visible'])
        self.assertEqual([i['text'] for i in r[8]['sheet']['items']],
                         ['Item of 1.0.8', 'Item of 1.0.7', 'Item of 1.0.6', 'Item of 1.0.5', 'Item of 1.0.4',
                          'Item of 1.0.3', 'Item of 1.0.2', 'Item of 1.0.1'])
        self.assertFalse(r[8]['sheet']['earlier']['visible'])
        self.assertEqual(r[9], ['1.0.0', {'whatsnew': '1.0.8'}, '1.0.7'])
        self.assertEqual(self.qml_errors(), [])

    def test_a_fresh_install_of_1_0_2(self):
        # acceptance 3: no dots, the newest version and the button
        notes = _notes(self.tmp, 'two', {'1.0.1': NOTES_101, '1.0.2': NOTES_102})
        r = self.play(_ABOUT, [['q', ['tap']], ['settle', 0.6], M, ['q', ['earlier']], ['settle', 0.3], M,
                               ['stored', None]], keys=FRESH, notes=notes, current='1.0.2')
        self.assertEqual(r[2]['lit'], [])
        self.assertEqual(_versions(r[2]['sheet']), ['Version 1.0.2'])
        self.assertTrue(r[2]['sheet']['earlier']['visible'])
        self.assertEqual(_versions(r[5]['sheet']), ['Version 1.0.2', 'Version 1.0.1'])
        self.assertFalse(r[5]['sheet']['earlier']['visible'])
        self.assertEqual(r[6], ['1.0.2', None, None])

    def test_one_version_no_button(self):
        # the app with notes of one version only (the scenes' own 1.0.1): no button
        r = self.play(_ABOUT, [['q', ['tap']], ['settle', 0.6], M], keys=UPDATE)
        self.assertEqual(_versions(r[2]['sheet']), ['Version 1.0.1'])
        self.assertFalse(r[2]['sheet']['earlier']['visible'])


# BR-263: the label of the button in a language laid out from the right — the shipped catalog's text (the cell's
# expectation, written here) — and the notes of 1.0.1 and 1.0.2 in that language (written here)
RTL_NOTES = {'ar_SA': {'1.0.1': ['تغيير أول.', 'تغيير ثان في التطبيق.', 'وثالث.'],
                       '1.0.2': ['تغيير جديد.', 'وآخر.']},
             'fa_IR': {'1.0.1': ['تغییر اول.', 'تغییر دوم در برنامه.', 'و سومی.'],
                       '1.0.2': ['تغییر تازه.', 'و دیگری.']}}
# (language, width, system font, Text size, the label, its lines)
RTL_CASES = (('ar_SA', 320, 2.0, 150, 'الإصدارات السابقة', 2),
             ('fa_IR', 320, 2.0, 150, 'نسخه\u200cهای قبلی', 2),
             ('ar_SA', 360, 1.0, 100, 'الإصدارات السابقة', 1),
             ('en_UK', 320, 2.0, 150, 'Earlier versions', 2))


class TestEarlierRightToLeft(_Scenes):
    """behaviour (BR-263, design 6.1 and B6): the button "Earlier versions" with the label of the app's translator over
    the shipped catalog, laid out from the right (ar_SA, fa_IR) — mirrored as the "•" of the items: the button at the
    right edge, the ⌄ on the left of the label's last line 4 dp before where it starts, centred on it, clear of its ink
    (the grabbed image with the ⌄ hidden); English as before. Nothing cut, inside the sheet."""

    def test_mirrored(self):
        notes = _notes(self.tmp, 'rtl', {'1.0.1': NOTES_101, '1.0.2': NOTES_102})
        for lang, texts in RTL_NOTES.items():
            for v, items in texts.items():
                with open(os.path.join(notes, v, lang + '.txt'), 'w', encoding='utf-8') as f:
                    f.write(''.join('• ' + x + '\n' for x in items))
        for lang, width, system, scale, text, lines in RTL_CASES:
            with self.subTest(lang=lang, width=width, system=system):
                rtl = lang != 'en_UK'
                steps = [['q', ['tap']], ['settle', 0.6]] + ([['translate', lang]] if rtl else []) + \
                        [['q', ['earlierInView']], ['settle', 0.3], M, ['q', ['earlierInk']]]
                steps.append(['ink', len(steps) - 1])
                r = self.play(_ABOUT, steps, keys=dict(SEEN_101, qml_m3_text_scale=scale, qml_m3_theme='light'),
                              notes=notes, current='1.0.2', system=system, width=width, language=lang)
                sheet, ink = r[-3]['sheet'], r[-1]
                b, heading = sheet['earlier'], sheet['versions'][0]['box']
                label, icon = b['label'], b['icon']
                print('BR-263 rtl', lang, width, system, 'label', label, 'icon', icon, 'ink', ink)
                self.assertEqual((b['visible'], b['text'], b['truncated'], b['align'], b['lines']),
                                 (True, text, False, 2 if rtl else 1, lines))
                # the last line's box by the second implementation: it starts at the label's right edge when laid out
                # from the right, at its left edge otherwise; the ⌄ 4 dp beyond where the line ends, the heading's
                # edge on the side where the text starts
                if rtl:
                    line = (label[0] + label[2] - b['lastAdvance'], label[0] + label[2])
                    want, edge = line[0] - 4 - icon[2], (label[0] + label[2], heading[0] + heading[2])
                else:
                    line = (label[0], label[0] + b['lastAdvance'])
                    want, edge = line[1] + 4, (label[0], heading[0])
                self.assertEqual(ink['under'], 0)   # no ink of the label inside the ⌄'s box
                cols = ink['cols']
                self.assertLessEqual(min(icon[0] + icon[2], cols[1] + 1) - max(icon[0], cols[0]), 0)  # clear of the ink
                self.assertLessEqual(min(icon[0] + icon[2], line[1]) - max(icon[0], line[0]), 0)  # and of the line
                self.assertAlmostEqual(icon[0], want, delta=1.5)
                self.assertAlmostEqual(icon[1] + icon[3] / 2, label[1] + label[3] - label[3] / lines / 2, delta=1)
                self.assertAlmostEqual(edge[0], edge[1], delta=0.5)
                self.assertLessEqual(b['contentWidth'], label[2] + 0.5)
                self.assertGreaterEqual(min(label[0], icon[0]), sheet['box'][0])
                self.assertLessEqual(max(label[0] + label[2], icon[0] + icon[2]), sheet['box'][0] + sheet['box'][2])


class TestEarlierNothingCut(_Scenes):
    """behaviour (BR-263, acceptance 6): the button "Earlier versions" and the versions it appends at 360 dp ×1 and at
    360 and 320 dp ×3 (system font 2.0 × Text size 150 %), light and dark: the label whole (not cut, no wider than
    itself), the label and its ⌄ inside the sheet; the label in primary (design 6.5: #A0CAFD dark; the mockups v2:
    #36618E light)"""

    def test_nothing_cut(self):
        notes = _notes(self.tmp, 'two', {'1.0.1': NOTES_101, '1.0.2': NOTES_102})
        for width, system, scale in ((360, 1.0, 100), (360, 2.0, 150), (320, 2.0, 150)):
            for theme, primary in (('light', '#36618e'), ('dark', '#a0cafd')):
                with self.subTest(width=width, system=system, theme=theme):
                    r = self.play(_ABOUT, [['q', ['tap']], ['settle', 0.6], M, ['q', ['earlier']], ['settle', 0.3], M],
                                  keys=dict(SEEN_101, qml_m3_text_scale=scale, qml_m3_theme=theme), notes=notes,
                                  current='1.0.2', system=system, width=width)
                    sheet = r[2]['sheet']
                    right = sheet['box'][0] + sheet['box'][2]
                    b = sheet['earlier']
                    self.assertEqual((b['visible'], b['text'], b['truncated']), (True, 'Earlier versions', False))
                    self.assertLessEqual(b['contentWidth'], b['label'][2] + 0.5)
                    self.assertGreaterEqual(b['label'][0], sheet['box'][0])
                    self.assertLessEqual(b['label'][0] + b['label'][2], right)
                    self.assertTrue(b['iconVisible'])
                    # the ⌄ 4 dp after the END of the label's last line (not after the box of a wrapped label),
                    # centred on that line
                    self.assertIn(b['lines'], (1, 2))
                    label, icon = b['label'], b['icon']
                    self.assertAlmostEqual(icon[0], label[0] + b['lastAdvance'] + 4, delta=1.5)
                    line = label[3] / b['lines']
                    self.assertAlmostEqual(icon[1] + icon[3] / 2, label[1] + label[3] - line / 2, delta=1)
                    self.assertLessEqual(icon[0] + icon[2], right)
                    self.assertEqual(b['color'], primary)
                    print('BR-263 label lines', width, system, theme, b['lines'])
                    after = r[5]['sheet']
                    self.assertEqual(_versions(after), ['Version 1.0.2', 'Version 1.0.1'])
                    for t in after['items'] + after['versions']:
                        self.assertFalse(t['truncated'])
                        self.assertLessEqual(t['box'][0] + t['box'][2], after['box'][0] + after['box'][2])
