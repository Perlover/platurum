"""Platurum, track home-buttons (BR-565): the row of three buttons of the home tab — Receive · Scan QR code · Send.

The owner (12.12.2026): «three buttons on one horizontal line. On wide screens — icon plus word… on narrow ones keep only
the icons, because the words are not readable anyway. Left „receive", in the middle „scan QR code" with the QR icon, right
„send"». The rule of the track: all three show their word only while the word of EVERY one fits in its button (the app's
language, the text size); otherwise all three show the icon only — never a mix, never a cut word.

Behaviour (the REAL HomeTab.qml, offscreen Qt, the app's Material style, Roboto, the device scale of a phone; the REAL
QEConfig for the theme, the text size and the app's direction; a stand-in translator holding the words of a language as
literals written here; a stand-in payment flow that records what it was asked):
- TestRow: the order, left to right (mirrored in Arabic), the icons, the texts kept in both forms (a button keeps its
  text in both forms; whether TalkBack reads it when only the icon shows is not verified on a device), all three in one form, a shown word never cut; where
  only icons show, each icon in the middle of its button.
- TestRule: the form against a SECOND measure — a bare text in the buttons' type role (labelLarge) and the layout
  constants of M3Button and the home column written here as literals (the padding beside the content, the icon, the gap,
  the column's margins and the row's spacing) — and against frames decided by hand with a wide margin.
- TestTaps: a tap on each button, a long press on each; Scan and Send disabled while the payment flow is busy.
Frames as PNG: set HOME_BUTTONS_FRAMES=<dir> (the evidence run); the cells do not write files otherwise.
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

_DRIVER = r'''
import json, os, sys, time
from decimal import Decimal
sys.path.insert(0, sys.argv[1])
args = json.loads(open(sys.argv[2], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QCoreApplication, QEvent, QPoint, Qt, QTranslator
from PyQt6.QtCore import QAbstractListModel, QModelIndex
from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtTest import QTest
from electrum import constants
constants.BitcoinRegtest.set_as_network()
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

WORDS = {(c, s): t for c, s, t in args['words']}

class Translator(QTranslator):  # (the form of the app's ElectrumTranslator)
    def translate(self, context, source_text, disambiguation, n):
        return WORDS.get((context, source_text), source_text)

config = SimpleConfig({'electrum_path': args['tmp']})
config.BTC_AMOUNTS_DECIMAL_POINT = 0
config.FX_USE_EXCHANGE_RATE = False
if args.get('language'):  # the app's language at its start: Arabic mirrors the app (QEConfig.layoutRightToLeft)
    config.LOCALIZATION_LANGUAGE = args['language']
qeconfig = QEConfig(config)

class StandFxThread(FxThread):
    """FxThread without its network job (the fiat value is off in these frames)"""
    def __init__(self, config):
        self.config = config
        self.ccy = self.get_currency()
    def exchange_rate(self):
        return Decimal('NaN')
    def trigger_update(self):
        pass
    def on_quotes(self, *, received_new_data=False):
        pass

qefx = QEFX(StandFxThread(config), config)
calls = []

class EmptyHistory(QAbstractListModel):
    """a wallet's history without a transaction (what the tab reads of QETransactionListModel: count, initModel)"""
    countChanged = pyqtSignal()
    def rowCount(self, parent=QModelIndex()): return 0
    def data(self, index, role): return None
    @pyqtProperty(int, notify=countChanged)
    def count(self): return 0
    @pyqtSlot()
    def initModel(self): pass

class StubWallet(QObject):
    """what the tab reads of a wallet: its figures (QEAmount, as QEWallet's)"""
    balanceChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._a = {k: QEAmount(amount_sat=0, parent=self) for k in ('c', 'l', 't', 's', 'r', 'u')}
        for k, v in zip(('c', 'l', 't', 's', 'r'), (150000, 50000, 200000, 40000, 60000)):
            self._a[k].satsInt = v
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return True
    @pyqtProperty(bool, constant=True)
    def synchronizing(self): return False
    @pyqtProperty(str, constant=True)
    def synchronizingProgress(self): return ''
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
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanReceiveParts(self): return self._a['r']
    @pyqtProperty(QEAmount, notify=balanceChanged)
    def unconfirmedBalance(self): return self._a['u']
    @pyqtProperty(QObject, constant=True)
    def historyModel(self): return history
    @pyqtSlot()
    def deleteExpiredRequests(self): calls.append(['wallet.deleteExpiredRequests'])

class Daemon(QObject):
    currentWalletChanged = pyqtSignal()
    def __init__(self, wallet, fx):
        super().__init__()
        self._w, self._fx = wallet, fx
    @pyqtProperty(QObject, notify=currentWalletChanged)
    def currentWallet(self): return self._w
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx

class Network(QObject):
    @pyqtProperty(bool, constant=True)
    def isConnected(self): return True
    @pyqtProperty(str, constant=True)
    def serverStatus(self): return 'Connected'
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
    def haptic(self): calls.append(['haptic'])

# BR-583: a wallet without a transaction shows the empty-wallet card (args 'empty_history'); else no history model
history = EmptyHistory() if args.get('empty_history') else None
wallet = StubWallet()
engine = QQmlEngine()
ctx = engine.rootContext()
keep = [AppController(), Network(), Daemon(wallet, qefx)]
for name, obj in (('Config', qeconfig), ('AppController', keep[0]), ('Network', keep[1]), ('Daemon', keep[2])):
    ctx.setContextProperty(name, obj)
ctx.setContextProperty('FixedFont', 'PT Mono')
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       'import "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + args['scene'])
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
# installed after the compile (as test_qml_light_batch_layouts): the QML type loader's thread calls the translator, and
# a Python translator called from there while setData() holds the interpreter would deadlock
tr = Translator()
app.installTranslator(tr)
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)
from PyQt6 import sip
from PyQt6.QtQuick import QQuickWindow
win = sip.cast(w, QQuickWindow)

def settle(s):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

def point(name):
    p = json.loads(w.pointOf(name))
    return QPoint(round(p[0]), round(p[1]))

out = []
settle(0.3)
for f in args['frames']:
    seen = len(messages)
    qeconfig.m3Theme = f['theme']
    qeconfig.m3TextScale = f['setting']
    w.setProperty('width', f['width'])
    w.setBusy(f.get('busy', ''))
    settle(args['settle'])
    m = json.loads(w.measure())
    if args.get('frames_dir') and f.get('png'):
        win.grabWindow().save(os.path.join(args['frames_dir'], f['png'] + '.png'))
    m['taps'] = []
    for name, hold in f.get('taps', []):
        w.clear()
        del calls[:]
        p = point(name)
        if hold:
            QTest.mousePress(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
            settle(1.2)   # (Qt's press-and-hold interval: 800 ms)
            QTest.mouseRelease(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
        else:
            QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
        settle(args['settle'])
        m['taps'].append([name, hold, json.loads(w.calls()) + calls])
    m['name'] = f['name']
    m['messages'] = sorted(set(x for x in messages[seen:] if 'pipewire' not in x))
    out.append(m)
print('JSON ' + json.dumps({'frames': out}))
sys.stdout.flush()
os._exit(0)  # (the teardown of a scene with a Python translator may abort; the result is already out)
'''

_SCENE = r'''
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
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn
    Material.accent: m3.primary
    font.pixelSize: m3.scaled(15)
    property var routes: ({ balanceDetails: 'balanceDetails', receiveRequests: 'receiveRequests', invoices: 'invoices',
                            networkOverview: 'networkOverview' })
    property var stack: ({ getRoot: function() { return null } })
    property var log: []
    function pushPage(page, props) { log.push(['app.pushPage', page]) }
    function pushPageOnRoot(page, props) { log.push(['app.pushPageOnRoot', page]) }
    function explainMoney(topic, replace, channelid, invoice) { log.push(['app.explainMoney', topic]) }
    function clear() { log = [] }
    function calls() { return JSON.stringify(log) }

    // the payment flow (PaymentFlow.qml) as the tab uses it: its three busy flags and the three calls
    QtObject {
        id: flow
        property QtObject invoiceParser: QtObject { property bool busy: false }
        property QtObject piResolver: QtObject { property bool busy: false }
        property QtObject requestDetails: QtObject { property bool busy: false }
        function openReceiveDetailsDialog() { app.log.push(['flow.openReceiveDetailsDialog', arguments.length]) }
        // PaymentFlow.scanRecipient(onFound): what it was given for onFound (absent and null are the same there)
        function scanRecipient(onFound) {
            var given = onFound === undefined || onFound === null ? 'no onFound' : 'onFound ' + typeof onFound
            app.log.push(['flow.scanRecipient', given])
        }
        function openSendDialog() { app.log.push(['flow.openSendDialog', arguments.length]) }
    }
    function setBusy(which) {
        flow.invoiceParser.busy = which === 'invoiceParser'
        flow.piResolver.busy = which === 'piResolver'
        flow.requestDetails.busy = which === 'requestDetails'
    }

    HomeTab { id: tab; anchors.fill: parent; paymentFlow: flow }

    // the second measure: a bare text in the type role of the buttons' label (M3Button: labelLarge)
    Text {
        id: ruler
        visible: false
        font.pixelSize: m3.textStyle('labelLarge').size
        font.weight: m3.textStyle('labelLarge').weight
        font.letterSpacing: m3.textStyle('labelLarge').tracking
    }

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
        return null
    }
    function pointOf(name) {
        var it = find(tab, name)
        var p = it.mapToItem(null, it.width / 2, it.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    // a button: its text, where it is, its form, and what its content shows (M3IconLabel: an M3Icon, a Text)
    function button(name) {
        var b = find(tab, name)
        if (!b)
            return null
        var p = b.mapToItem(null, 0, 0)
        var kids = b.contentItem.children
        var icon = null, label = null
        for (var i = 0; i < kids.length; i++) {
            if (kids[i].iconName !== undefined)
                icon = kids[i]
            else if (kids[i].truncated !== undefined)
                label = kids[i]
        }
        ruler.text = b.text
        return { text: b.text, x: p.x, width: b.width, height: b.height, visible: b.visible, enabled: b.enabled,
                 display: b.display, iconName: icon.iconName, iconShown: icon.visible && icon.width > 0,
                 labelShown: label.visible && label.width > 0, labelText: label.text, truncated: label.truncated,
                 labelWidth: label.width, ruler: ruler.implicitWidth, wordFits: b.wordFits,
                 labelHeight: label.height, rulerHeight: ruler.implicitHeight, labelY: label.mapToItem(b, 0, 0).y,
                 iconY: icon.mapToItem(b, 0, 0).y, iconSize: icon.height,
                 // the icon's middle in the button (M3Icon draws an arrow mirrored in Arabic around its middle, so
                 // its left edge maps to the right one there)
                 iconCentre: icon.mapToItem(b, icon.width / 2, 0).x }
    }
    // where an item is in the window, its size and whether it shows (itself and everything it is in)
    function place(name) {
        var it = find(tab, name)
        if (!it)
            return null
        var p = it.mapToItem(null, 0, 0)
        return { x: p.x, y: p.y, width: it.width, height: it.height, visible: it.visible }
    }
    // BR-583: the busy knot of Scan QR code, the button's content, the blocks of the tab above and below the row,
    // the empty-wallet hint (its text, the icon beside it: the icon's name and its spoken name)
    function home() {
        var knot = find(tab, 'homeScanBusy')
        var scan = find(tab, 'homeScan')
        var k = place('homeScanBusy'), s = place('homeScan')
        var hint = find(tab, 'homeEmptyHint'), icon = find(tab, 'homeEmptyHintIcon')
        var glyph = null
        for (var i = 0; icon && i < icon.children.length; i++)
            if (icon.children[i].iconName !== undefined)
                glyph = icon.children[i]
        var h = place('homeEmptyHint'), ic = place('homeEmptyHintIcon')
        if (h) {
            h.text = hint.text
            h.truncated = hint.truncated
            h.lineCount = hint.lineCount
            h.contentWidth = hint.contentWidth
        }
        if (ic)
            ic.iconName = glyph ? glyph.iconName : null
        return { knot: { visible: knot.visible, running: knot.running, centreX: k.x + k.width / 2,
                         centreY: k.y + k.height / 2 },
                 scan: { centreX: s.x + s.width / 2, centreY: s.y + s.height / 2,
                         contentOpacity: scan.contentItem.opacity },
                 card: place('homeBalanceCard'), row: place('homeActions'), empty: place('homeEmptyCard'),
                 hint: h, hintIcon: ic }
    }
    function measure() {
        var row = find(tab, 'homeActions')
        var p = row.mapToItem(null, 0, 0)
        return JSON.stringify({ row: { x: p.x, width: row.width },
                                buttons: ['homeReceive', 'homeScan', 'homeSend'].map(button),
                                mirrored: row.LayoutMirroring.enabled, labelPx: m3.textStyle('labelLarge').size,
                                home: home() })
    }
}
'''

# the words of a language, as the stand-in translator returns them (hand-written; the app's catalogs, the fork's over
# Electrum's, give the same)
EN = {}
RU = {('WalletMainView', 'Receive'): 'Получить', ('ScanDialog', 'Scan QR code'): 'Сканировать QR-код',
      ('WalletMainView', 'Send'): 'Отправить'}
DE = {('WalletMainView', 'Receive'): 'Empfangen', ('ScanDialog', 'Scan QR code'): 'QR-Code scannen',
      ('WalletMainView', 'Send'): 'Senden'}
AR = {('WalletMainView', 'Receive'): 'استقبل', ('ScanDialog', 'Scan QR code'): 'مسح رمز QR',
      ('WalletMainView', 'Send'): 'أرسل'}
TEXTS = {'en': ['Receive', 'Scan QR code', 'Send'], 'ru': ['Получить', 'Сканировать QR-код', 'Отправить'],
         'de': ['Empfangen', 'QR-Code scannen', 'Senden'], 'ar': ['استقبل', 'مسح رمز QR', 'أرسل']}
WORDS = {'en': EN, 'ru': RU, 'de': DE, 'ar': AR}
LANGUAGE = {'en': 'en_UK', 'ru': 'ru_RU', 'de': 'de_DE', 'ar': 'ar_SA'}

# the layout as M3Button and the home column draw it, written here (M3Button.qml: 24 dp padding on each side of a
# filled or tonal button, an 18 dp icon, 8 dp between the icon and the word; HomeTab.qml: the column 16 dp from each
# edge of a phone screen (24 from 600 dp), 12 dp between the buttons)
PAD, ICON, GAP, SPACING = 24, 18, 8, 12


def _margin(width):
    return 24 if width >= 600 else 16


def _button_width(width):
    """the column (at most 640 dp wide: M3Theme.maxContentWidth) less its margins and two gaps, in three"""
    return (min(width, 640) - 2 * _margin(width) - 2 * SPACING) / 3


def _fits_by_ruler(m):
    """the second measure: every word, as a bare text of the label's role, beside the icon fits in its button"""
    return all(b['ruler'] + ICON + GAP + 2 * PAD <= b['width'] for b in m['buttons'])


def _assert_icons_centred(case, name, m):
    """a frame where only icons show: the middle of each icon is the middle of its button (the button's own width,
    as the layout gave it), within a dp"""
    for x in m['buttons']:
        with case.subTest(frame=name, button=x['text']):
            case.assertAlmostEqual(x['iconCentre'], x['width'] / 2, delta=1)


def _run(lang, frames, *, settle=0.25, timeout=600, frames_dir=None, words=None, language=None, empty_history=False):
    scene = _SCENE
    if (language or LANGUAGE[lang]).startswith(('ar', 'fa')):
        # the window's mirroring: its two LayoutMirroring lines cut out of main.qml (linter, explain_money_scene)
        from .explain_money_scene import mirror_from_main_qml
        assert scene.count('    visible: true\n') == 1
        scene = scene.replace('    visible: true\n', '    visible: true\n' + mirror_from_main_qml() + '\n')
    tmp = tempfile.mkdtemp(prefix='home-buttons-')
    try:
        words = WORDS[lang] if words is None else words
        a = dict(frames=frames, m3=M3, scene=scene, tmp=tmp, settle=settle, language=language or LANGUAGE[lang],
                 empty_history=empty_history,
                 words=[[c, s, t] for (c, s), t in words.items()],
                 frames_dir=frames_dir if frames_dir is not None else os.environ.get('HOME_BUTTONS_FRAMES', ''))
        path = os.path.join(tmp, 'args.json')
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(a, fh)
        # a phone's device scale (2.625, a Pixel 7 class phone)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material', QT_SCALE_FACTOR='2.625')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, path], capture_output=True, text=True, env=env,
                              timeout=timeout, cwd=ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        err = '\n'.join(x for x in proc.stderr.splitlines() if ' | D | ' not in x and ' | I | ' not in x)
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {err[-6000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out['frames']


WIDTHS = (344, 360, 412, 600, 690)
SETTINGS = (100, 150)
# the owner's frames (the brief, item 7): ru light 412 dp, ru 360 dp, de 360 dp, ar 412 dp, dark, text 150 %
PNG = {('ru', 412, 100, 'light'): 'home-ru-412dp-light', ('ru', 360, 100, 'light'): 'home-ru-360dp-light',
       ('de', 360, 100, 'light'): 'home-de-360dp-light', ('ar', 412, 100, 'light'): 'home-ar-412dp-light',
       ('ru', 412, 100, 'dark'): 'home-ru-412dp-dark', ('ru', 412, 150, 'light'): 'home-ru-412dp-text150',
       ('en', 412, 100, 'light'): 'home-en-412dp-light', ('en', 690, 100, 'light'): 'home-en-690dp-light',
       ('ru', 690, 100, 'light'): 'home-ru-690dp-light', ('ar', 690, 100, 'light'): 'home-ar-690dp-light'}


def _frames(lang):
    out = []
    for width in WIDTHS:
        for setting in SETTINGS:
            for theme in ('light', 'dark'):
                if theme == 'dark' and (width, setting) != (412, 100):
                    continue
                out.append(dict(name=f'{lang}-{width}-{setting}-{theme}', width=width, setting=setting, theme=theme,
                                png=PNG.get((lang, width, setting, theme))))
    return out


_cache = {}


def _frames_of(lang):
    if lang not in _cache:
        _cache[lang] = {f['name']: f for f in _run(lang, _frames(lang))}
    return _cache[lang]


class TestRow(unittest.TestCase):

    def test_order_icons_and_texts(self):
        for lang in ('en', 'ru', 'de', 'ar'):
            for name, m in _frames_of(lang).items():
                with self.subTest(frame=name):
                    b = m['buttons']
                    self.assertEqual([x['text'] for x in b], TEXTS[lang])
                    self.assertEqual([x['iconName'] for x in b], ['south_west', 'qr_code_scanner', 'north_east'])
                    xs = [x['x'] for x in b]
                    # left to right Receive · Scan · Send; Arabic: right to left (the row mirrored as the app)
                    self.assertEqual(xs, sorted(xs, reverse=(lang == 'ar')))
                    self.assertEqual(m['mirrored'], lang == 'ar')
                    # three equal buttons over the column's width (the layout gives whole dp: one may be 1 dp wider)
                    for x in b:
                        self.assertAlmostEqual(x['width'], _button_width(int(name.split('-')[1])), delta=1)
                    self.assertEqual(m['messages'], [])

    def test_all_three_in_one_form_and_no_word_cut(self):
        both = set()
        for lang in ('en', 'ru', 'de', 'ar'):
            for name, m in _frames_of(lang).items():
                with self.subTest(frame=name):
                    b = m['buttons']
                    words = [x['labelShown'] for x in b]
                    self.assertIn(words, ([True] * 3, [False] * 3))
                    self.assertEqual([x['iconShown'] for x in b], [True] * 3)
                    self.assertEqual([x['truncated'] for x in b if x['labelShown']], [False] * sum(words))
                    # the text (the spoken name) is the same in both forms
                    self.assertEqual([x['text'] for x in b], TEXTS[lang])
                    both.add(words[0])
        self.assertEqual(both, {True, False})  # (the frames hold both forms)

    def test_the_icon_sits_in_the_middle_when_only_icons_show(self):
        icon_frames = set()
        for lang in ('en', 'ru', 'de', 'ar'):
            for name, m in _frames_of(lang).items():
                if any(x['labelShown'] for x in m['buttons']):
                    continue  # (a frame with words: the icon is at the start of the pair icon + word)
                icon_frames.add(name)
                _assert_icons_centred(self, name, m)
        # (the filter above lets through the icon frames decided by hand: TestRule.test_frames_decided_by_hand)
        self.assertEqual({'en-360-100-light', 'ru-360-100-light', 'de-360-100-light', 'ar-360-150-light'} - icon_frames,
                         set())


class TestRule(unittest.TestCase):

    def test_the_form_is_the_second_measure(self):
        for lang in ('en', 'ru', 'de', 'ar'):
            for name, m in _frames_of(lang).items():
                with self.subTest(frame=name):
                    self.assertEqual(m['buttons'][0]['labelShown'], _fits_by_ruler(m))

    def test_frames_decided_by_hand(self):
        # (by hand, from the constants of M3Theme, M3Button and HomeTab at e31640f60: PAD, ICON, GAP, SPACING above)
        # 690 dp, x1.0: the column at most 640 dp less 2 x 24 margins (592), less two gaps of 12, in three: 189.3 dp a
        # button; less 48 padding, the 18 dp icon and the 8 dp gap, 115.3 dp for a word of 14 px. «Scan QR code» has 12
        # characters, under 9.6 px each: words. 360 dp: (360 - 32 - 24) / 3 - 74 = 27.3 dp, less than «Send» (4 letters
        # of 14 px): icons. 360 dp at 150 %: the labels 21 px, icons in every language
        expected = {('en', 690, 100): True, ('en', 360, 100): False, ('ru', 360, 100): False,
                    ('de', 360, 100): False, ('ar', 360, 150): False, ('en', 360, 150): False, ('ru', 360, 150): False}
        got = {(lang, w, s): _frames_of(lang)[f'{lang}-{w}-{s}-light']['buttons'][0]['labelShown']
               for (lang, w, s) in expected}
        self.assertEqual(got, expected)


class TestNarrowFirst(unittest.TestCase):
    """the app starts on a narrow screen (icons only) and the screen gets wider (turned, a Fold unfolded): the words
    come, each as wide as its text (M3IconLabel: a label hidden from the start once kept the width 0, so no word came)"""

    def test_the_words_come_after_a_narrow_start(self):
        frames = [dict(name='narrow', width=360, setting=100, theme='light'),
                  dict(name='wide', width=690, setting=100, theme='light'),
                  dict(name='narrow-again', width=360, setting=100, theme='light'),
                  dict(name='wide-again', width=690, setting=100, theme='light')]
        f = {m['name']: m for m in _run('en', frames)}
        for name in ('narrow', 'narrow-again'):
            self.assertEqual([b['labelShown'] for b in f[name]['buttons']], [False] * 3)
            _assert_icons_centred(self, name, f[name])  # (also back from words: no room kept for a word)
        for name in ('wide', 'wide-again'):
            with self.subTest(frame=name):
                b = f[name]['buttons']
                self.assertEqual([x['labelShown'] for x in b], [True] * 3)
                # each word as wide as the same text measured bare (the second measure), not cut
                self.assertEqual([x['labelWidth'] for x in b], [x['ruler'] for x in b])
                self.assertEqual([x['labelHeight'] for x in b], [x['rulerHeight'] for x in b])
                self.assertEqual([x['truncated'] for x in b], [False] * 3)


class TestTaps(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        taps = [['homeReceive', False], ['homeScan', False], ['homeSend', False], ['homeReceive', True],
                ['homeScan', True], ['homeSend', True]]
        frames = [dict(name='icons', width=360, setting=100, theme='light', taps=taps),
                  dict(name='words', width=690, setting=100, theme='light', taps=taps)]
        for busy in ('invoiceParser', 'piResolver', 'requestDetails'):
            frames.append(dict(name='busy-' + busy, width=360, setting=100, theme='light', busy=busy, taps=taps))
        cls.f = {m['name']: m for m in _run('en', frames)}

    def test_what_each_button_asks(self):
        expected = [
            # BR-596: a tap pulses once (M3Button); a hold the place handles pulses once, from its own handler
            ['homeReceive', False, [['flow.openReceiveDetailsDialog', 0], ['haptic']]],
            ['homeScan', False, [['flow.scanRecipient', 'no onFound'], ['haptic']]],  # the Send page's camera, no field
            ['homeSend', False, [['flow.openSendDialog', 0], ['haptic']]],
            ['homeReceive', True, [['app.pushPage', 'receiveRequests'], ['wallet.deleteExpiredRequests'], ['haptic']]],
            ['homeScan', True, [['flow.scanRecipient', 'no onFound'], ['haptic']]],  # no long press of its own: a tap
            ['homeSend', True, [['app.pushPage', 'invoices'], ['haptic']]],
        ]
        for name in ('icons', 'words'):
            with self.subTest(frame=name):
                self.assertEqual(self.f[name]['buttons'][0]['labelShown'], name == 'words')
                self.assertEqual(self.f[name]['taps'], expected)

    def test_scan_and_send_wait_while_the_flow_is_busy(self):
        for busy in ('invoiceParser', 'piResolver', 'requestDetails'):
            with self.subTest(busy=busy):
                m = self.f['busy-' + busy]
                self.assertEqual([b['enabled'] for b in m['buttons']], [True, False, False])
                self.assertEqual([t[2] for t in m['taps']],
                                 [[['flow.openReceiveDetailsDialog', 0], ['haptic']], [], [],
                                  [['app.pushPage', 'receiveRequests'], ['wallet.deleteExpiredRequests'], ['haptic']],
                                  [], []])
        self.assertEqual([b['enabled'] for b in self.f['icons']['buttons']], [True, True, True])


class TestVerticalMiddle(unittest.TestCase):
    """BR-583 (item 3): the fields `button()` measures are read — the icon and the word in the vertical middle of the
    button, the icon at its size, the word the button's own, and each button's own fit against the second measure"""

    def test_icon_and_word_in_the_vertical_middle(self):
        for lang in ('en', 'ru', 'de', 'ar'):
            for name, m in _frames_of(lang).items():
                for x in m['buttons']:
                    with self.subTest(frame=name, button=x['text']):
                        self.assertEqual(x['iconSize'], ICON)
                        self.assertAlmostEqual(x['iconY'] + x['iconSize'] / 2, x['height'] / 2, delta=1)
                        if x['labelShown']:
                            self.assertAlmostEqual(x['labelY'] + x['labelHeight'] / 2, x['height'] / 2, delta=1)

    def test_the_label_holds_the_word_and_each_button_knows_its_fit(self):
        fits = set()
        for lang in ('en', 'ru', 'de', 'ar'):
            for name, m in _frames_of(lang).items():
                for x, word in zip(m['buttons'], TEXTS[lang]):
                    with self.subTest(frame=name, button=word):
                        self.assertEqual(x['labelText'], word)
                        # the second measure, per button: the bare word beside the icon in the button's own width
                        self.assertEqual(x['wordFits'], x['ruler'] + ICON + GAP + 2 * PAD <= x['width'])
                        fits.add(x['wordFits'])
        self.assertEqual(fits, {True, False})  # (the frames hold both)


# BR-583 (item 1): the hint of an empty wallet, as the stand-in translator returns it (hand-written; the catalog's
# entries were written from the same words)
HINT = 'To receive your first funds, tap the button with this icon above.'
HINT_WORDS = {'en': HINT, 'ru': 'Чтобы получить первые средства, нажмите кнопку с этим значком выше.',
              'ar': 'لاستلام أموالك الأولى، انقر على الزر الذي يحمل هذه الأيقونة في الأعلى.'}
HINT_PNG = {('ru', 'light'): 'home-empty-ru-360dp-light', ('ru', 'dark'): 'home-empty-ru-360dp-dark',
            ('en', 'light'): 'home-empty-en-360dp-light', ('en', 'dark'): 'home-empty-en-360dp-dark',
            ('ar', 'light'): 'home-empty-ar-360dp-light'}


class TestEmptyHint(unittest.TestCase):
    """BR-583 (item 1): a wallet without a transaction — the hint points at the Receive button by the button's own
    icon (↙, south_west), beside the sentence at its start (mirrored in Arabic), never by the button's word; on a
    phone the button shows only that icon"""

    @classmethod
    def setUpClass(cls):
        cls.f = {}
        for lang in ('en', 'ru', 'ar'):
            words = dict(WORDS[lang])
            words[('HomeTab', HINT)] = HINT_WORDS[lang]
            frames = [dict(name=f'{lang}-{w}-{theme}', width=w, setting=100, theme=theme,
                           png=HINT_PNG.get((lang, theme)) if w == 360 else None)
                      for w in (360, 690) for theme in ('light', 'dark')]
            for m in _run(lang, frames, words=words, empty_history=True):
                cls.f[m['name']] = m

    def test_the_hint_names_no_word_of_the_button_and_shows_its_icon(self):
        for name, m in self.f.items():
            lang = name.split('-')[0]
            with self.subTest(frame=name):
                h, ic, receive = m['home']['hint'], m['home']['hintIcon'], m['buttons'][0]
                self.assertTrue(m['home']['empty']['visible'])
                self.assertEqual(h['text'], HINT_WORDS[lang])
                self.assertNotIn(TEXTS[lang][0], h['text'])   # «Receive», «Получить», «استقبل»: not named
                self.assertEqual([ic['visible'], ic['iconName'], receive['iconName']], [True, 'south_west', 'south_west'])
                self.assertFalse(h['truncated'])
                self.assertEqual(m['messages'], [])

    def test_the_icon_stands_beside_the_sentence_at_its_start(self):
        phone_icons = set()
        for name, m in self.f.items():
            lang = name.split('-')[0]
            with self.subTest(frame=name):
                h, ic, card = m['home']['hint'], m['home']['hintIcon'], m['home']['empty']
                # at the start of the sentence: left of it, right of it in Arabic (the row mirrored), 12 dp apart
                if lang == 'ar':
                    self.assertAlmostEqual(ic['x'], h['x'] + h['width'] + 12, delta=1)
                else:
                    self.assertAlmostEqual(ic['x'] + ic['width'] + 12, h['x'], delta=1)
                # beside it: the icon's middle at the middle of the sentence's lines
                self.assertAlmostEqual(ic['y'] + ic['height'] / 2, h['y'] + h['height'] / 2, delta=1)
                # the sentence's item as wide as its widest line (what shows), so the middle below is the middle seen
                self.assertAlmostEqual(h['contentWidth'], h['width'], delta=1)
                # both inside the card, the pair in its middle
                left, right = min(ic['x'], h['x']), max(ic['x'] + ic['width'], h['x'] + h['width'])
                self.assertGreaterEqual(left, card['x'])
                self.assertLessEqual(right, card['x'] + card['width'])
                self.assertAlmostEqual(left - card['x'], card['x'] + card['width'] - right, delta=1)
                if name.endswith(('-360-light', '-360-dark')):
                    phone_icons.add(m['buttons'][0]['labelShown'])
        # on the phone frames the Receive button shows only its icon (the case the hint is for)
        self.assertEqual(phone_icons, {False})


class TestBusy(unittest.TestCase):
    """BR-583 (item 2): while the payment flow resolves a recipient (a parser of the flow busy), the busy knot shows
    in Scan QR code, in place of the button's content, from the moment the flow is busy until it is not; nothing on
    the tab moves when it comes or goes (the balance card, the row, the card below)"""

    @classmethod
    def setUpClass(cls):
        frames = []
        for width in (360, 690):
            frames.append(dict(name=f'idle-{width}', width=width, setting=100, theme='light'))
            for busy in ('invoiceParser', 'piResolver', 'requestDetails'):
                frames.append(dict(name=f'{busy}-{width}', width=width, setting=100, theme='light', busy=busy))
                frames.append(dict(name=f'{busy}-done-{width}', width=width, setting=100, theme='light'))
        cls.f = {m['name']: m for m in _run('en', frames, empty_history=True)}

    def test_the_knot_shows_while_the_flow_is_busy_and_only_then(self):
        for name, m in self.f.items():
            busy = not name.startswith('idle') and '-done-' not in name
            with self.subTest(frame=name):
                hm = m['home']
                self.assertEqual([hm['knot']['visible'], hm['knot']['running']], [busy, busy])
                self.assertEqual(hm['scan']['contentOpacity'], 0 if busy else 1)
                # in the middle of Scan QR code
                self.assertAlmostEqual(hm['knot']['centreX'], hm['scan']['centreX'], delta=1)
                self.assertAlmostEqual(hm['knot']['centreY'], hm['scan']['centreY'], delta=1)
                self.assertEqual([b['enabled'] for b in m['buttons']], [True, not busy, not busy])

    def test_nothing_moves_when_the_knot_comes_or_goes(self):
        for width in (360, 690):
            idle = self.f[f'idle-{width}']['home']
            self.assertTrue(idle['empty']['visible'])
            for name, m in self.f.items():
                if not name.endswith(f'-{width}'):
                    continue
                with self.subTest(frame=name):
                    for block in ('card', 'row', 'empty'):
                        self.assertEqual(m['home'][block], idle[block])
                    # the buttons keep their form and width
                    self.assertEqual([(b['labelShown'], b['width']) for b in m['buttons']],
                                     [(b['labelShown'], b['width']) for b in self.f[f'idle-{width}']['buttons']])


if __name__ == '__main__':
    unittest.main()
