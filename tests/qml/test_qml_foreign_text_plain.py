"""Platurum: another person's or a server's words are drawn as they are, never as markup, on the Qt of PyPI.

Qt for Android is built with a patch: a Text is Text.PlainText unless it says otherwise. The Qt of PyPI (a computer, and the
image these cells run in) guesses instead (Text.AutoText): '<b>x</b>' is a bold x and '<img src="...">' asks for a picture; in
the label Qt draws inside a button or a list row the picture ends the process (Qt 6.10.2, a segmentation fault).

Behaviour (offscreen Qt in a subprocess, the app's Material style): the REAL components get a hostile text at the place where
the app puts foreign words — a wallet's name in the list (Wallets.qml) and in the password dialog (OpenWalletDialog.qml), a
label (history, address), an invoice's description, a node's alias, the texts of the 2FA server through the REAL
TrustedcoinPluginQObject (only its `server` is a stand-in: the terms, an error of `create`), an error in MessageDialog and
M3InfoText — and to every shared control that shows a text it is given. Per place:
- a drawn item reads as the hostile text typed here, and is as wide and as high as a reference Text beside it that is told
  to be plain, not as one that is told to read markup (the two references differ, or the place proves nothing);
- no picture was asked of the image provider named in the text.
A node's alias comes from anyone (the gossip of Lightning) and stands inside the app's own markup, Text.StyledText, in the
REAL ExplainMoneySheet.qml: a channel's row, the next step under the total, the two next steps of an invoice too large. There
the format is StyledText and the words are escaped; a stand-in for the wallet and the invoice gives the sheet its maps.
The password dialog keeps its own markup: the name is bold, the rest is not, and the name reads as typed.
Positive controls: the same text in a bare Text of this Qt IS drawn as markup and DOES ask for its picture, and so does a
Text told to be Text.StyledText.

Expected values: the hostile texts are typed here by hand, the bold name too.
Limits: a wallet's file name cannot hold a '/', so the real list never gets the whole text; its row is given it all the same.
"""
import json
import os
import subprocess
import sys
import unittest

from .test_qml_swipe_open_delegates import _address, _channel, _invoice

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
PLUGIN = os.path.join(ROOT, 'electrum', 'plugins', 'trustedcoin', 'qml_m3')


def hostile(place):
    return '<b>x</b><img src="image://probe/%s">' % place


_SCENE = r'''
ApplicationWindow {
    id: app
    width: 700
    height: 3000
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property var _pendingBiometricAuth: null
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.Overlay.overlay; anchors.fill: parent; property string state: '' }
    property QtObject stack: QtObject { property var currentItem: null }

    function h(place) { return '<b>x</b><img src="image://probe/' + place + '">' }

    TestCase { id: tc; when: false; name: 'pointer' }
    Text { id: plainRef; visible: false; textFormat: Text.PlainText }
    Text { id: styledRef; visible: false; textFormat: Text.StyledText }

    Component { id: control; Text { text: app.h('control') } }
    Component { id: styledControl; Text { textFormat: Text.StyledText; text: app.h('styledControl') } }
    Component { id: wallets; Wallets { width: 600; height: 500 } }
    Component { id: walletDialog; OpenWalletDialog { name: app.h('dialogname'); path: '/w'; isStartup: false } }
    Component { id: history; ListView { height: 200; model: Histories; delegate: M3HistoryDelegate { width: 600 } } }
    Component { id: address; ListView { height: 200; model: Addresses; delegate: M3AddressDelegate { width: 600 } } }
    Component { id: invoice; ListView { height: 200; model: Invoices; delegate: M3InvoiceDelegate { width: 600 } } }
    Component { id: channel; ListView { height: 200; model: Channels; delegate: M3ChannelDelegate { width: 600 } } }
    Component { id: terms; Loader { height: 500; source: PLUGIN + '/Terms.qml' } }
    Component { id: otp; Loader { height: 900; source: PLUGIN + '/ShowConfirmOTP.qml' } }
    Component { id: money; ExplainMoneySheet { topic: 'canSend'; wallet: Purse } }
    Component { id: payment; ExplainMoneySheet { topic: 'pay'; wallet: Purse; invoice: Purse } }
    Component { id: message; MessageDialog { text: app.h('message') } }
    Component { id: infoText; M3InfoText { text: app.h('infoText') } }
    Component { id: detailRow; M3DetailRow { label: 'Description'; text: app.h('detailRow') } }
    Component { id: button; M3Button { width: 600; text: app.h('button') } }
    // too long for its width: the measuring twin of the label works too
    Component { id: wrappedButton; M3Button { width: 200; text: 'aa bb cc dd ' + app.h('wrappedButton') } }
    Component { id: menu; M3Menu { M3MenuItem { text: app.h('menu') } } }
    Component { id: options; M3OptionsDialog { width: 650; model: [app.h('options'), 'other']; currentValue: 'other' } }
    Component { id: tooltip; M3IconButton { x: 300; hoverEnabled: true; iconName: 'share'; tooltip: app.h('tooltip') } }
    Component { id: toaster; Item { width: 600; height: 200; Item { id: spot; y: 150; width: 600; height: 20 }
        M3Toaster { id: toast }
        Component.onCompleted: toast.show(spot, app.h('toaster')) } }
    Component { id: qr; M3QRImage { qrdata: app.h('qr'); enableToggleText: true } }
    Component { id: textArea; M3TextArea { width: 600; text: app.h('textArea') } }
    Component { id: seedField; M3SeedField { width: 600; text: app.h('seedField') } }

    property var _made: null
    function make(place) {
        var c = { control: control, wallets: wallets, dialogname: walletDialog, history: history, address: address,
                  invoice: invoice, channel: channel, terms: terms, otp: otp, message: message, infoText: infoText,
                  detailRow: detailRow, button: button, wrappedButton: wrappedButton, menu: menu, options: options,
                  tooltip: tooltip, toaster: toaster, qr: qr, textArea: textArea, seedField: seedField,
                  styledControl: styledControl, explainRow: money, explainNext: money, explainPay: payment,
                  explainPayLow: payment }[place]
        _made = c.createObject(app.contentItem)
        if (_made.width === 0 && _made.open === undefined)
            _made.width = 600
        if (_made.open !== undefined)
            _made.open()
    }
    function act(place) {
        if (place === 'qr')       // a tap turns the code into its text
            tc.mouseClick(_made, _made.width / 2, _made.height / 2)
        else if (place === 'tooltip')
            for (var i = 0; i < 3; i++)
                tc.mouseMove(app.contentItem, 324 + i, 24 - i)
    }
    function _walk(item, acc) {
        if (!item || !item.visible)
            return acc
        // (a TextEdit or a Text: M3InfoText and M3DetailRow have a text and a format too, their Text is inside)
        if (item.textFormat !== undefined && item.lineCount !== undefined && item.text !== '')
            acc.push(item)
        for (var i = 0; i < item.children.length; i++)
            _walk(item.children[i], acc)
        return acc
    }
    function _size(ref, like, text) {
        ref.font = like.font
        ref.width = like.width
        ref.leftPadding = like.leftPadding
        ref.rightPadding = like.rightPadding
        ref.wrapMode = like.wrapMode
        ref.elide = like.elide === undefined ? Text.ElideNone : like.elide
        ref.maximumLineCount = like.maximumLineCount
        ref.text = text
        return [Math.round(ref.contentWidth), ref.lineCount]
    }
    // all that is drawn: the window's content and the popups over it
    function _texts() { return _walk(app.Overlay.overlay, _walk(app.contentItem, [])) }
    // what a person reads in it: of a Text.StyledText its tags are dropped and its entities are signs
    function _reads(t) {
        return t.textFormat !== Text.StyledText ? t.text
            : t.text.replace(/<[^>]*>/g, '').replace(/&nbsp;/g, '\u00a0').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
                    .replace(/&amp;/g, '&')
    }
    // every text drawn now: what it reads as, its format, its drawn size and those of the two references
    function drawn() {
        return JSON.stringify(_texts().map(function(t) {
            var reads = _reads(t)
            return { reads: reads, format: t.textFormat, size: [Math.round(t.contentWidth), t.lineCount],
                     plain: _size(plainRef, t, reads), styled: _size(styledRef, t, reads) }
        }))
    }
    // the drawn notice of the password dialog against a sentence written here by hand
    function notice() {
        var n = _texts().filter(function(t) { return t.objectName === 'openWalletNotice' })[0]
        return JSON.stringify({ text: n.text, format: n.textFormat })
    }
    function drop() {
        if (_made.close !== undefined)
            _made.close()
        _made.destroy()
        _made = null
    }
}
'''

_DRIVER = r'''
import json, os, sys, tempfile, time
from types import SimpleNamespace
args = json.loads(sys.argv[1])
sys.path.insert(0, args['root'])
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, QAbstractListModel, QModelIndex, Qt, pyqtProperty, pyqtSignal,
                          pyqtSlot, qInstallMessageHandler)
from PyQt6.QtGui import QGuiApplication, QFont, QImage, QTextDocument
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtQuick import QQuickImageProvider

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qechanneldetails import QEChannelDetails
from electrum.gui.qml.qeqr import QEQRImageProvider, QEQRImageProviderHelper
from electrum.gui.qml.qetypes import QEAmount
from electrum.plugins.trustedcoin import common_qt
from electrum.plugins.trustedcoin.trustedcoin import TrustedCoinException

asked = []
class Pictures(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
    def requestImage(self, name, size):
        asked.append(name)
        picture = QImage(8, 8, QImage.Format.Format_RGB32)
        return picture, picture.size()

class Server:   # the 2FA server's answers
    def get_terms_of_service(self): return args['terms']
    def create(self, *a): raise TrustedCoinException(args['otp'], status_code=500)
common_qt.server = Server()
class Logger:
    def debug(self, *a): pass
    error = warning = info = debug
trustedcoin = common_qt.TrustedcoinPluginQObject(
    SimpleNamespace(logger=Logger(), create_keys=lambda data: ('a', 'b', 'c', 'd', 'e', 'f')),
    SimpleNamespace(get_wizard_data=lambda: {}), None)

class Dummy(QObject): pass

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def isMaxBrightnessOnQrDisplayEnabled(self): return False
    @pyqtSlot()
    def resetScreenBrightness(self): pass
    @pyqtSlot()
    def haptic(self): pass
    @pyqtSlot(str, result=QObject)
    def plugin(self, name): return trustedcoin

class Biometrics(QObject):
    @pyqtProperty(bool, constant=True)
    def isAvailable(self): return False
    @pyqtProperty(bool, constant=True)
    def isEnabled(self): return False

class Fx(QObject):
    quotesUpdated = pyqtSignal()
    enabledUpdated = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(bool, constant=True)
    def rateKnown(self): return False
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    @pyqtSlot('QVariant', result=str)
    @pyqtSlot('QVariant', bool, result=str)
    def fiatValue(self, v, plain=True): return ''
    @pyqtSlot('QVariant', int, result=str)
    def fiatValueHistoric(self, v, t): return ''
    @pyqtSlot(int, result=bool)
    def isRecent(self, t): return True

class Rows(QAbstractListModel):
    def __init__(self, row):
        super().__init__()
        self._row = {k: QEAmount(amount_sat=v['satsInt']) if isinstance(v, dict) else v for k, v in row.items()}
        self._names = sorted(row)
    @pyqtSlot(result=int)
    def rowCount(self, index=QModelIndex()): return 1
    def roleNames(self): return {Qt.ItemDataRole.UserRole + i: n.encode() for i, n in enumerate(self._names)}
    def data(self, index, role): return self._row[self._names[role - Qt.ItemDataRole.UserRole]]

class Daemon(QObject):
    walletRequiresPassword = pyqtSignal()
    walletLoaded = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._fx, self._wallets = Fx(), Rows(args['models']['Wallets'])
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx
    @pyqtProperty(QObject, constant=True)
    def availableWallets(self): return self._wallets
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return None
    @pyqtProperty(bool, constant=True)
    def singlePasswordEnabled(self): return False
    @pyqtProperty(bool, constant=True)
    def loading(self): return False

class Purse(QObject):   # the wallet and the invoice of the money windows
    maps = None
    def __init__(self):
        super().__init__()
        self._amount = QEAmount(parent=self)
    @pyqtSlot(str, 'QVariantList', result='QVariantMap')
    def explainMoney(self, topic, order): return self.maps['wallet']
    @pyqtSlot('qint64', result=QEAmount)
    def explainAmount(self, msat):
        self._amount.satsInt, self._amount.msatsInt = msat // 1000, msat
        return self._amount
    @pyqtSlot()
    def recheck(self): pass
    @pyqtSlot(result='QVariantMap')
    def explainPay(self): return self.maps['invoice']
    @pyqtProperty(bool, constant=True)
    def insufficient(self): return True
    @pyqtProperty(bool, constant=True)
    def canPay(self): return False

said = []
qInstallMessageHandler(lambda _type, _context, text: said.append(text))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QEChannelDetails, 'org.electrum', 1, 0, 'ChannelDetails')
class Bitcoin(QObject):
    @pyqtSlot(str, result='QVariantList')
    def mnemonicsFor(self, s): return []
qmlRegisterType(Bitcoin, 'org.electrum', 1, 0, 'Bitcoin')
engine = QQmlEngine()
keep = {'Config': QEConfig(SimpleConfig({'electrum_path': tempfile.mkdtemp()})), 'AppController': AppController(),
        'Daemon': Daemon(), 'Biometrics': Biometrics(), 'QRIP': QEQRImageProviderHelper(320), 'Purse': Purse()}
for name in ('Histories', 'Addresses', 'Invoices', 'Channels'):
    keep[name] = Rows(args['models'][name])
for name, o in keep.items():
    engine.rootContext().setContextProperty(name, o)
engine.rootContext().setContextProperty('FixedFont', 'monospace')
engine.rootContext().setContextProperty('PLUGIN', QUrl.fromLocalFile(args['plugin']).toString())
pictures, qrgen = Pictures(), QEQRImageProvider(320)
engine.addImageProvider('probe', pictures)
engine.addImageProvider('qrgen', qrgen)
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport QtQuick.Controls\nimport QtTest\nimport "%s"\nimport "%s"\n'
           % (QUrl.fromLocalFile(args['m3']).toString(), QUrl.fromLocalFile(args['m3'] + '/controls').toString())
           + args['scene']).encode(), QUrl.fromLocalFile(args['m3'] + '/scene.qml'))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)

def settle(s):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.002)

def ask(name):   # a QML function's answer; with its error, if it has none
    answer = getattr(w, name)()
    if answer is None:
        raise SystemExit('%s: %s' % (name, said))
    return json.loads(answer)

settle(0.3)
for place in args['places']:
    del asked[:], said[:]
    keep['Purse'].maps = args['money'].get(place)
    w.make(place)
    settle(0.4)
    w.act(place)
    settle(1.0 if place == 'tooltip' else 0.2)   # (the tooltip waits before it shows)
    pictures_asked = list(asked)   # (read first: the reference that reads markup asks for the picture itself)
    out = {'drawn': ask('drawn'), 'asked': pictures_asked, 'said': list(said)}
    if place == 'dialogname':
        notice = ask('notice')
        doc = QTextDocument()
        doc.setHtml(notice['text'])
        bold, it = '', doc.begin().begin()
        while not it.atEnd():
            if it.fragment().charFormat().fontWeight() > QFont.Weight.Normal:
                bold += it.fragment().text()
            it += 1
        out['notice'] = dict(format=notice['format'], reads=doc.toPlainText(), bold=bold)
    print('PLACE ' + json.dumps([place, out]), flush=True)
    w.drop()
    settle(0.1)
os._exit(0)
'''

PLAIN, RICH, AUTO, STYLED = 0, 1, 2, 4   # Text.PlainText, Text.RichText, Text.AutoText, Text.StyledText

# the place -> how the text is drawn there around the hostile part ({} = that part); by hand
PLACES = {
    'wallets': '{}', 'history': '{}', 'address': '{}', 'invoice': '{}', 'channel': '{}', 'terms': '{}',
    'message': '{}', 'infoText': '{}', 'detailRow': '{}', 'button': '{}', 'wrappedButton': 'aa bb cc dd {}',
    'menu': '{}', 'options': '{}', 'tooltip': '{}', 'toaster': '{}', 'qr': '{}', 'textArea': '{}', 'seedField': '{}',
    # the plugin's own words around the server's (TrustedCoinException quotes them)
    'otp': "Service error: Received error from 2FA server\n[DO NOT TRUST THIS MESSAGE]:\n\nstatus_code=500\n\n'{}'",
    # a node's alias in the app's own markup
    'explainRow': '{}', 'explainNext': 'Once {} is back online: up to 5\u00a0sat.',
    'explainPay': 'Once {} is back online: up to 5\u00a0sat, at least the invoice.',
    'explainPayLow': 'Once {} is back online: up to 5\u00a0sat, still less than the invoice.',
}
_STYLED = ('explainRow', 'explainNext', 'explainPay', 'explainPayLow')
# drawn by a TextEdit, not by a Text: the references (of Text) wrap it their own way
_EDITS = ('textArea', 'seedField')


def _money(place):
    """What the wallet and the invoice say of a channel whose node has the hostile name, in its row or in the next step
    (the keys of explain_can_send in qewallet.py and of _explain_pay in qeinvoice.py that the window reads)"""
    row = {'id': 'c', 'name': hostile(place) if place == 'explainRow' else 'node', 'amount': 5, 'right': '', 'reason': 'ok',
           'hold': '', 'closingNote': False, 'frozenMark': '', 'L': 5, 'P': 0, 'R': 0, 'F': 0, 'N': 5}
    step = None if place == 'explainRow' else {
        'key': 'offline.low' if place == 'explainPayLow' else 'offline', 'name': hostile(place), 'n': 1,
        'N': 5 if place == 'explainNext' else 5000}   # (sat in the wallet's window, msat in the invoice's)
    return {'wallet': {'kind': 'canSend', 'total': 5, 'lightning': 10, 'less': 5, 'fee': 0, 'rows': [row], 'backups': 0,
                       'channels': 1, 'counted': 1, 'anyOpen': True, 'next': step},
            'invoice': {'kind': 'ln', 'code': 'short.ln', 'lead': 'ln', 'A': 10000, 'D': 5000, 'C': 5, 'L': 10, 'S': 0,
                        'H': 0, 'chainRow': '', 'lnMore': '', 'next': [step], 'one': False}}


def _run(places):
    history = {'lightning': False, 'label': hostile('history'), 'value': {'satsInt': 150000}, 'date': '2026-11-20 12:34',
               'timestamp': 1795000000, 'confirmations': 3, 'section': 'older', 'complete': True, 'key': 'k'}
    args = {'root': ROOT, 'm3': M3, 'plugin': PLUGIN, 'scene': _SCENE,
            'terms': hostile('terms'), 'otp': hostile('otp'), 'money': {place: _money(place) for place in _STYLED},
            'models': {'Wallets': {'name': hostile('wallets'), 'path': '/w', 'active': False},
                       'Histories': history,
                       'Addresses': dict(_address(1), label=hostile('address')),
                       'Invoices': dict(_invoice(1), message=hostile('invoice')),
                       'Channels': dict(_channel(1), node_alias=hostile('channel'))}}
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    out = {}
    while places:   # a place that ends the process has that for its result; the places after it get a new process
        args['places'] = places
        proc = subprocess.run([sys.executable, '-c', _DRIVER, json.dumps(args)], capture_output=True, text=True,
                              env=env, timeout=240, cwd=ROOT)
        out.update(json.loads(x[6:]) for x in proc.stdout.splitlines() if x.startswith('PLACE '))
        places = [p for p in places if p not in out]
        if places:
            out[places.pop(0)] = {'ended': 'exit %s: %s' % (proc.returncode, (proc.stdout + proc.stderr)[-1500:])}
    return out


class TestForeignTextIsPlain(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = _run(['control', 'styledControl', 'dialogname'] + list(PLACES))

    def test_the_control_is_markup_on_this_qt(self):
        got = self.out['control']
        self.assertIsNone(got.get('ended'))
        item, = [t for t in got['drawn'] if t['reads'] == hostile('control')]
        self.assertEqual(AUTO, item['format'])
        self.assertEqual(item['styled'], item['size'])
        self.assertNotEqual(item['plain'], item['size'])
        self.assertEqual(['control'], got['asked'])
        # and Text.StyledText, the format of the app's own markup, is no safer
        got = self.out['styledControl']
        self.assertIsNone(got.get('ended'))
        self.assertEqual(['x'], [t['reads'] for t in got['drawn'] if t['format'] == STYLED])
        self.assertEqual(['styledControl'], got['asked'])

    def test_every_place_draws_the_text_as_typed(self):
        for place, around in PLACES.items():
            with self.subTest(place=place):
                got = self.out[place]
                self.assertIsNone(got.get('ended'))
                text = around.format(hostile(place))
                items = [t for t in got['drawn'] if hostile(place) in t['reads']]
                self.assertEqual({'reads': [text], 'asked': []},
                                 {'reads': [t['reads'] for t in items], 'asked': got['asked']}, got['said'])
                self.assertEqual(STYLED if place in _STYLED else PLAIN, items[0]['format'])
                if place not in _EDITS:
                    self.assertNotEqual(items[0]['styled'], items[0]['plain'])
                    self.assertEqual(items[0]['plain'], items[0]['size'])

    def test_the_password_dialog_keeps_its_bold_and_reads_the_name_as_typed(self):
        got = self.out['dialogname']
        self.assertIsNone(got.get('ended'))
        self.assertEqual({'format': RICH, 'reads': 'Wallet ' + hostile('dialogname') + ' requires password to unlock',
                          'bold': hostile('dialogname')}, got['notice'])
        self.assertEqual([], got['asked'])


if __name__ == '__main__':
    unittest.main()
