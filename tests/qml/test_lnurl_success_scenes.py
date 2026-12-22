"""Platurum, track lnurl-success (BR-193; plan v2 Q1-Q12 + E19-E21, E25): the REAL QML of the service's reply.

- block (Q1-Q6): the real controls/M3SuccessActionBlock.qml with the maps QEInvoice.successAction gives (written here by
  hand): the header «Message / Link / Code from <domain>», the service's words as they are, ONE icon per content (the QR
  code; a copy icon over the QR limit), its tap opens app.genericShareDialog with the header as title, the content as
  text and qrEncoded (the QR draws exactly the text); «Open» only for an openable link, its tap hands the raw link to the
  system (QDesktopServices URL handler); otherwise the line «The app does not open such links.»; a foreign host's warning
  stands ABOVE the link; an aes text that could not be decrypted: the failure line and «Proof of payment» with its QR.
  The map of the real producer (lnurl.success_action_view) for a host written with %N or a mark of direction: no
  server text in the warning sentence (round 1, F-A3/F-A4).
- qr (Q4', D8″): the real M3QRImage with the real providers qrgen and qrexact (recording the data each hands to the QR
  encoder: what is drawn) and the real QRIP helper: with encodeData the code draws exactly the content (a %2F, #, ?&=,
  a space, a literal %20, a lone %, Cyrillic, a line break, U+FFFD) and the white frame is sized from the same string
  (frame - 2 * space8 == the drawn image); without it the image's source is 'image://qrgen/' + qrdata, as at the base.
  The real ShareDialog passes qrEncoded to its M3QRImage.
- invoice (Q7, Q8, Q12): the real InvoicePage over a REAL QEInvoice (keyed) and QEWallet on a real wallet with
  Lightning; the record saved through the real pending -> save_invoice; the page shown UNPAID, then Paid produced by the
  core's own calls on the core's loop thread (save_preimage, set_invoice_status(PR_PAID), trigger_callback(
  'payment_succeeded')) — the block appears AFTER the status card with the decrypted code, Save and Cancel go, Done
  stays; without a record nothing appears; at 150 % in 360 x 800 (status bar, gestures and the top app bar taken: a page
  of 360 x 688) each kind of block lies wholly on the first screen; on a short page the paid moment scrolls the block
  into view, once: scrolled back to the top, a later change of the content's height leaves it there (round 1, B-2); in
  flight (PR_INFLIGHT set by the core on its loop) the bar keeps «Save» and «Hide» (round 1, B-3).
- payment (Q9): the real LightningPaymentPage with the real QELnPaymentDetails (its history item given by a stub of
  get_lightning_history): the block between the amount and the details.
- snackbar (Q10, Q11): the real NotificationPopup: showPaymentSucceeded with a reply while another page is on top —
  the second line and «Show», a tap opens the payment page of THIS key once; a sideways swipe hides it without opening,
  a short drag returns it, the next show is centred; the page of this very invoice on top -> nothing (BR-656, track
  pay-notice: the page's green status is the notice), so is the offer page whose press attempted this key, and (BR-676) the LNURL-pay page
  whose press paid it; an offer page of other keys -> plain; an LNURL-pay page of other keys -> with the line; the page of another key, or this key's superseded page -> with the line; no reply -> plain; a plain snackbar hides on a tap and does not
  move under a drag; the 5 s timer runs as for every snackbar. Round 1: the swipe to the left as to the right (B-1);
  another wallet opened before the tap -> the tap only hides it (B-7). A linter: main.qml calls showPaymentSucceeded
  with the key.
- every scene: no Python error, and (round 1, B-9) no QML message but QTest's own about a drag released beyond the
  window's edge (the block scene: none from the block's file or the scene).
Expected values: literals (the English texts of design-v2 §8, the contents, the route name, the 5 s of
NotificationPopup's own contract at the base).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
KEY_HEX = ''.join('%02x' % i for i in range(32))        # the preimage of the vectors of tests/test_lnurl_success.py
IV_B64 = 'oKGio6SlpqeoqaqrrK2urw=='
CT_CODE = 'cWJlzlKQTthOBfbP0jSXAA=='                    # 'QX7F-22KD-9M4P'

_DRIVER = r'''
import asyncio, json, os, sys, time, traceback
sys.path.insert(0, sys.argv[1])
args = json.loads(sys.argv[2])
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, QPoint, Qt, pyqtProperty, pyqtSignal, pyqtSlot,
                          qInstallMessageHandler, QRegularExpression)
from PyQt6.QtGui import QGuiApplication, QFont, QDesktopServices
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtTest import QTest
from electrum import constants
constants.BitcoinTestnet.set_as_network()
from electrum.simple_config import SimpleConfig
import electrum.gui.qml.qeapp  # noqa: every module of the mobile GUI loaded, as in the app
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qeinvoice import QEInvoice
from electrum.gui.qml.qelnpaymentdetails import QELnPaymentDetails
from electrum.gui.qml.qeqr import QEQRImageProvider, QEQRImageProviderHelper

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qml_messages = []
qInstallMessageHandler(lambda _t, _c, text: qml_messages.append(text))
python_errors = []
sys.excepthook = lambda kind, value, tb: python_errors.append(''.join(traceback.format_exception(kind, value, tb))[-800:])

class Dummy(QObject):
    pass
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')   # before the types whose properties are Amounts
qmlRegisterType(QEInvoice, 'org.electrum', 1, 0, 'Invoice')
qmlRegisterType(QELnPaymentDetails, 'org.electrum', 1, 0, 'LnPaymentDetails')

class Fx(QObject):
    enabledUpdated = pyqtSignal()   # (as qefx.py: the invoice page listens to it since BR-273)
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'
    # the 1- and 2-argument slots as the real qefx.py has them (M3Amount.qml calls them so; round 1, B-9)
    @pyqtSlot(QEAmount, result=str)
    @pyqtSlot(QEAmount, bool, result=str)
    def fiatValue(self, v, plain=True): return ''
    @pyqtProperty(bool, constant=True)
    def historicRates(self): return False
    @pyqtSlot(int, result=bool)
    def isRecent(self, timestamp): return True
    @pyqtSlot(QEAmount, int, result=str)
    @pyqtSlot(QEAmount, int, bool, result=str)
    def fiatValueHistoric(self, v, ts, plain=True): return ''
    quotesUpdated = pyqtSignal()
    historyUpdated = pyqtSignal()   # (as qefx.py: M3Amount listens to it since BR-357)
    @pyqtProperty(QRegularExpression, constant=True)
    def fiatAmountRegex(self): return QRegularExpression('[0-9]*')

class Network(QObject):
    @pyqtProperty(bool, constant=True)
    def isConnected(self): return True
    @pyqtProperty(str, constant=True)
    def gossipMapNotice(self): return ''
    @pyqtProperty(bool, constant=True)
    def isTestNet(self): return True

class AppController(QObject):
    def __init__(self):
        super().__init__()
        self.clipboard = []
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
    @pyqtSlot(result=bool)
    def isMaxBrightnessOnQrDisplayEnabled(self): return False
    @pyqtSlot()
    def setMaxScreenBrightness(self): pass
    @pyqtSlot()
    def resetScreenBrightness(self): pass
    @pyqtSlot(str)
    def textToClipboard(self, text): self.clipboard.append(text)

class Daemon(QObject):
    walletLoaded = pyqtSignal()
    def __init__(self, wallet):
        super().__init__()
        self._w = wallet
        self._fx = Fx()
    @pyqtProperty(QObject, notify=walletLoaded)
    def currentWallet(self): return self._w
    def switch_to(self, wallet):
        """another wallet opened (as QEDaemon.currentWallet changes, notify walletLoaded)"""
        self._w = wallet
        self.walletLoaded.emit()
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx

class StubWallet(QObject):
    """the current wallet of the snackbar scene: its name only (QEWallet.name)"""
    def __init__(self, name):
        super().__init__()
        self._name = name
    @pyqtProperty(str, constant=True)
    def name(self): return self._name

import qrcode
from electrum.gui.qml.qeqr import QEQRExactImageProvider
_drawing = []   # the provider now drawing; the data it hands to the QR encoder is recorded (what is drawn)
_add_data = qrcode.main.QRCode.add_data
def _recording_add_data(self, data, *a, **kw):
    if _drawing:
        RecordingQR.asked.append([_drawing[-1], data])
    return _add_data(self, data, *a, **kw)
qrcode.main.QRCode.add_data = _recording_add_data

class RecordingQR(QEQRImageProvider):
    asked = []
    def requestImage(self, qstr, size):
        _drawing.append('qrgen')
        try:
            return super().requestImage(qstr, size)
        finally:
            _drawing.pop()

class RecordingExactQR(QEQRExactImageProvider):
    def requestImage(self, qstr, size):
        _drawing.append('qrexact')
        try:
            return super().requestImage(qstr, size)
        finally:
            _drawing.pop()

class Opened(QObject):
    """the system's handler of https links (Qt.openUrlExternally)"""
    def __init__(self):
        super().__init__()
        self.urls = []
    @pyqtSlot(QUrl)
    def handle(self, url):
        self.urls.append(url.toString(QUrl.ComponentFormattingOption.FullyEncoded))
opened = Opened()
QDesktopServices.setUrlHandler('https', opened, 'handle')
QDesktopServices.setUrlHandler('http', opened, 'handle')

tmp = args['tmp']
config = SimpleConfig({'electrum_path': tmp})
config.GUI_QML_M3_TEXT_SCALE = args.get('setting', 100)
config.BTC_AMOUNTS_DECIMAL_POINT = 0
qeconfig = QEConfig(config)

wallet = qw = None
if args['mode'] in ('invoice', 'payment'):
    from tests import restore_wallet_from_text__for_unittest
    from electrum.gui.qml.qewallet import QEWallet
    from electrum import util
    loop, stop_loop, loop_thread = util.create_and_start_event_loop()
    wallet = restore_wallet_from_text__for_unittest(args['seed'], path=None, config=config)['wallet']
    wallet.db.put('stored_height', 1010)
    assert wallet.lnworker, 'no lnworker'
    qw = QEWallet(wallet)
    daemon = Daemon(qw)
    the_invoice = QEInvoice()   # the page's object (a context property, as the app's PaymentFlow holds one)
    the_invoice.wallet = qw
else:
    # the snackbar is shown for the wallet 'w' (the scene passes 'w' where main.qml passes Daemon.currentWallet.name)
    wallets = {name: StubWallet(name) for name in ('w', 'other')}
    daemon = Daemon(wallets['w'])
    the_invoice = QObject()

engine = QQmlEngine()
qr_ip = RecordingQR(320)
engine.addImageProvider('qrgen', qr_ip)
qr_ip_exact = RecordingExactQR(320)
engine.addImageProvider('qrexact', qr_ip_exact)   # as qeapp.py registers both
ctx = engine.rootContext()
appc = AppController()
keep = [appc, Network(), QEQRImageProviderHelper(320)]
for name, obj in (('Config', qeconfig), ('AppController', keep[0]), ('Daemon', daemon), ('Network', keep[1]),
                  ('QRIP', keep[2])):
    ctx.setContextProperty(name, obj)
ctx.setContextProperty('FixedFont', 'Monospace')
ctx.setContextProperty('TheInvoice', the_invoice)
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       'import org.electrum 1.0\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + args['scene'])
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)

def settle(s=0.4):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

def point(name):
    p = json.loads(w.pointOf(name))
    return QPoint(round(p[0]), round(p[1]))

def tap(name):
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point(name))
    settle(0.3)

def drag(name, dx, steps=10):
    p = point(name)
    QTest.mousePress(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    mid = None
    for k in range(1, steps + 1):
        QTest.mouseMove(w, QPoint(p.x() + round(dx * k / steps), p.y()), 15)
        if k == steps // 2:
            mid = json.loads(w.state())
    QTest.mouseRelease(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(p.x() + dx, p.y()), 15)
    settle(0.4)
    return mid

out = {}
settle(0.5)
if args['mode'] == 'block':
    for job in args['jobs']:
        appc.clipboard.clear()
        opened.urls.clear()
        w.setReply(json.dumps(job['reply']))
        settle(0.3)
        r = dict(json.loads(w.state()))
        for t in job.get('taps', []):
            w.clear()
            tap(t)
            r.setdefault('taps', {})[t] = dict(calls=json.loads(w.calls()), clipboard=list(appc.clipboard),
                                               opened=list(opened.urls))
            appc.clipboard.clear()
            opened.urls.clear()
        out.setdefault('jobs', []).append(r)
elif args['mode'] == 'qr':
    for job in args['jobs']:
        RecordingQR.asked.clear()
        w.setQr(json.dumps(job))
        settle(0.5)
        out.setdefault('jobs', []).append(dict(json.loads(w.state()), asked=list(RecordingQR.asked)))
    out['share'] = json.loads(w.shareDialogEncodes())
elif args['mode'] == 'snackbar':
    for job in args['jobs']:
        w.reset()
        w.setTop(json.dumps(job.get('top')))
        if job['how'] == 'payment':
            w.showPayment(job['key'], json.dumps(job['header']))
        else:
            w.showPlain()
        settle(0.5)
        r = dict(shown=json.loads(w.state()))
        if job.get('switch'):              # another wallet opened while the snackbar is shown
            daemon.switch_to(wallets[job['switch']])
            settle(0.2)
        if job.get('act') == 'tap':
            tap('snackbar')
        elif job.get('act') == 'swipe':
            r['mid'] = drag('snackbar', job['dx'])
        r['after'] = json.loads(w.state())
        r['calls'] = json.loads(w.calls())
        daemon.switch_to(wallets['w'])
        if job.get('again'):
            w.showPlain()
            settle(0.5)
            r['again'] = json.loads(w.state())
        out.setdefault('jobs', []).append(r)
else:
    from electrum.invoices import Invoice, PR_PAID, PR_UNPAID, PR_INFLIGHT
    from electrum.lnutil import LnFeatures, SENT
    from electrum.lnworker import PaymentDirection, PaymentInfo
    from tests.test_lnurl_success import ln_invoice
    lnworker = wallet.lnworker
    def on_loop(fn):
        async def run():
            fn()
        asyncio.run_coroutine_threadsafe(run(), loop).result(timeout=30)
    for job in args['jobs']:
        preimage = bytes.fromhex(job.get('preimage', os.urandom(32).hex()))
        inv = Invoice.from_bech32(ln_invoice(amount_msat=job.get('msat', 21_000_000), preimage=preimage,
                                             description_hash=True))
        key = inv.get_id()
        if job.get('record'):
            wallet.set_lnurl_pending(key, job['record'])
        wallet.save_invoice(inv)
        lnworker.save_payment_info(PaymentInfo(payment_hash=bytes.fromhex(key), amount_msat=inv.get_amount_msat(),
                                               direction=SENT, status=PR_UNPAID, min_final_cltv_delta=144,
                                               expiry_delay=3600, invoice_features=LnFeatures(0)))
        def pay():
            lnworker.save_preimage(bytes.fromhex(key), preimage)
            lnworker.set_invoice_status(key, PR_PAID)
            util.trigger_callback('payment_succeeded', wallet, key)
        if args['mode'] == 'payment':
            on_loop(pay)
            from types import SimpleNamespace
            item = SimpleNamespace(fee_msat=1_000, amount_msat=-inv.get_amount_msat(), label=wallet.get_label_for_rhash(key),
                                   timestamp=1_700_000_000, payment_hash=key, preimage=preimage.hex(),
                                   direction=PaymentDirection.SENT)
            lnworker.get_lightning_history = lambda: {key: item}
            w.showPayment(key)
            settle(0.8)
            r = json.loads(w.state())
        else:
            if job.get('paidBefore'):
                on_loop(pay)
            the_invoice.key = key
            w.showPage(job.get('height', 688))
            settle(0.8)
            r = dict(before=json.loads(w.state()))
            if job.get('inflight'):
                # the payment under way: the core's own mark, on its loop (as pay_invoice sets it)
                on_loop(lambda: lnworker.set_invoice_status(key, PR_INFLIGHT))
                settle(1.0)
                r['after'] = json.loads(w.state())
            elif not job.get('paidBefore'):
                on_loop(pay)
                settle(1.0)
                r['after'] = json.loads(w.state())
                if job.get('later'):
                    # the user scrolls back to the top, then the content's height changes once (the page gets
                    # narrower: the text wraps anew)
                    w.toTop()
                    settle(0.5)
                    r['top'] = json.loads(w.state())
                    w.setPageWidth(job['later']['width'])
                    settle(1.0)
                    r['later'] = json.loads(w.state())
            w.hidePage()
            settle(0.2)
            from PyQt6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
            settle(0.1)
        r['name'] = job['name']
        out.setdefault('jobs', []).append(r)
    loop.call_soon_threadsafe(stop_loop.set_result, 1)
out['pythonErrors'] = python_errors
out['qmlMessages'] = [m for m in qml_messages if 'pipewire' not in m][:40]
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_COMMON = r'''
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn
    font.pixelSize: m3.scaled(15)
    property var routes: ({ lightningPaymentDetails: 'lightningPaymentDetails' })
    property var log: []
    function pushPage(page, props) { log.push(['pushPage', '' + page, props && props.key !== undefined ? props.key : null]) }
    property var genericShareDialog: QtObject {
        function createObject(parent, props) {
            app.log.push(['shareDialog', props.title, props.text, props.qrEncoded === true, props.text_qr === undefined])
            return { open: function() { app.log.push(['open']) } }
        }
    }
    function clear() { log = [] }
    function calls() { return JSON.stringify(log) }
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
    function mid(item) {
        var p = item.mapToItem(null, item.width / 2, item.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    function shown(item) {
        // the item and every ancestor are visible
        for (var it = item; it; it = it.parent)
            if (!it.visible) return false
        return true
    }
    function yIn(item, ref) { return item.mapToItem(ref, 0, 0).y }
'''

_BLOCK_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
''' + _COMMON + r'''
    M3SuccessActionBlock { id: block; x: 16; y: 16; width: 328 }
    function setReply(json) { block.reply = JSON.parse(json); return 'null' }
    function pointOf(name) { return mid(find(block, name)) }
    function iconsOf(item) {
        // the icon buttons (M3IconButton: iconName + tooltip) shown inside `item`
        var out = [], stack = [item]
        while (stack.length) {
            var it = stack.pop()
            if (it.iconName !== undefined && it.tooltip !== undefined && shown(it)) out.push(it.objectName + ':' + it.iconName)
            var kids = it.children || []
            for (var i = 0; i < kids.length; i++) stack.push(kids[i])
        }
        return out.sort()
    }
    function state() {
        var h = find(block, 'replyHeader'), warn = find(block, 'replyWarning'), content = find(block, 'replyContent')
        var open = find(block, 'replyOpen'), noOpen = find(block, 'replyNoOpen'), txt = find(block, 'replyText')
        return JSON.stringify({
            visible: block.visible, header: shown(h) ? h.text : null, headerWraps: h.wrapMode === Text.Wrap,
            description: shown(find(block, 'replyDescription')) ? find(block, 'replyDescription').text : null,
            text: shown(txt) ? txt.text : null, textFormatPlain: txt.textFormat === Text.PlainText,
            icons: iconsOf(block), open: shown(open), noOpen: shown(noOpen) ? noOpen.text : null,
            warning: shown(warn) ? warn.text : null, warningPlain: warn.textFormat === Text.PlainText,
            warningAbove: shown(warn) ? yIn(warn, block) + warn.height <= yIn(content, block) : null,
            failed: shown(find(block, 'replyFailedText')) ? find(block, 'replyFailedText').text : null,
            proof: shown(find(block, 'replyProofText')) ? find(block, 'replyProofText').text : null })
    }
}
'''

_QR_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
''' + _COMMON + r'''
    property Item qr: null
    Component { id: qrComponent; M3QRImage { } }
    Component { id: shareComponent; ShareDialog { } }
    function setQr(json) {
        var a = JSON.parse(json)
        if (qr) qr.destroy()
        qr = qrComponent.createObject(app.contentItem, { qrdata: a.data, encodeData: a.encode, render: true })
        return 'null'
    }
    function image() {
        for (var i = 0; i < qr.children.length; i++)
            if (qr.children[i].source !== undefined && qr.children[i].sourceSize !== undefined) return qr.children[i]
        return null
    }
    function state() {
        var im = image()
        return JSON.stringify({ source: '' + im.source, imageWidth: im.implicitWidth, frameInner: qr.width - 2 * m3.space8,
                                status: im.status })
    }
    function shareDialogEncodes() {
        var out = {}
        var flags = [true, false]
        for (var f = 0; f < flags.length; f++) {
            var d = shareComponent.createObject(app, { title: 't', text: 'x', qrEncoded: flags[f] })
            var stack = [d.contentItem], q = null
            while (stack.length && !q) {
                var it = stack.pop()
                if (it.encodeData !== undefined && it.qrdata !== undefined) q = it
                var kids = it.children || []
                for (var i = 0; i < kids.length; i++) stack.push(kids[i])
            }
            out['' + flags[f]] = q ? q.encodeData : null
            d.destroy()
        }
        return JSON.stringify(out)
    }
}
'''

_SNACK_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
''' + _COMMON + r'''
    property var stack: ({ currentItem: null })
    NotificationPopup { id: popup; width: app.contentItem.width; parent: app.contentItem }
    QtObject { id: walletRoot; property bool m3WalletRoot: false }
    function reset() { popup._hide = true; popup._dx = 0; log = []; return 'null' }
    function setTop(json) {
        var t = JSON.parse(json)
        // BR-656: {offer: [keys]} — an offer page whose press attempted those payment hashes (OfferPayPage.paysKey)
        app.stack = { currentItem: t === null ? walletRoot
                      : t.offer !== undefined ? { m3OfferPayPage: true,
                                                  paysKey: function(k) { return t.offer.indexOf(k) >= 0 } }
                      // BR-676: {lnurl: [keys]} — an LNURL-pay page whose press paid those hashes (LnurlPayPage.paysKey)
                      : t.lnurl !== undefined ? { m3LnurlPayPage: true,
                                                  paysKey: function(k) { return t.lnurl.indexOf(k) >= 0 } }
                      : { m3InvoicePage: true, superseded: t.superseded === true, invoice: { key: t.key } } }
        return 'null'
    }
    function showPayment(key, header) {
        popup.showPaymentSucceeded('w', key, JSON.parse(header), 'Payment succeeded')
        return 'null'
    }
    function showPlain() { popup.show('w', 'Payment failed: x'); return 'null' }
    function pointOf(name) { return mid(find(popup, 'snackbarTouch')) }
    function state() {
        var touch = find(popup, 'snackbarTouch'), bar = touch.parent
        var line = find(popup, 'snackbarLine'), show = find(popup, 'snackbarShow')
        var timer = null
        for (var i = 0; i < popup.resources.length; i++)
            if (popup.resources[i].interval !== undefined) timer = popup.resources[i]
        return JSON.stringify({ hidden: popup._hide, message: popup.message, line: shown(line) ? line.text : null,
                                show: shown(show) ? show.text : null, x: bar.x, centre: (popup.width - bar.width) / 2,
                                timerRunning: timer ? timer.running : null, interval: timer ? timer.interval : null })
    }
}
'''

_INVOICE_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
''' + _COMMON + r'''
    property var stack: ({ currentItem: null })
    property Item page: null
    Component { id: pageComponent; InvoicePage { } }
    function showPage(height) {
        page = pageComponent.createObject(app.contentItem, { invoice: TheInvoice, width: 360, height: height })
        return 'null'
    }
    function hidePage() { page.destroy(); page = null; return 'null' }
    function flickOf() {
        var flick = find(page, 'invoiceReply').parent
        while (flick && flick.contentY === undefined) flick = flick.parent
        return flick
    }
    function toTop() { flickOf().contentY = 0; return 'null' }
    function setPageWidth(width) { page.width = width; return 'null' }
    function button(text) {
        var stack = [page], b = null
        while (stack.length) {
            var it = stack.pop()
            if (it.variant !== undefined && it.text === text) { b = it; break }
            var kids = it.children || []
            for (var i = 0; i < kids.length; i++) stack.push(kids[i])
        }
        return b
    }
    function state() {
        var block = find(page, 'invoiceReply'), why = find(page, 'invoiceWhy')
        var card = why.parent
        while (card && card.clickable === undefined) card = card.parent
        var flick = block.parent
        while (flick && flick.contentY === undefined) flick = flick.parent
        var txt = find(block, 'replyText')
        var blockTop = block.mapToItem(flick.contentItem, 0, 0).y
        return JSON.stringify({
            status: page.invoice.status, block: shown(block), kind: block.kind, header: find(block, 'replyHeader').text,
            text: shown(txt) ? txt.text : null, afterCard: blockTop >= card.mapToItem(flick.contentItem, 0, 0).y + card.height,
            save: button('Save') ? shown(button('Save')) : null, cancel: button('Cancel') ? shown(button('Cancel')) : null,
            done: button('Done') ? shown(button('Done')) : null, pay: button('Pay...') ? shown(button('Pay...')) : null,
            hide: button('Hide') ? shown(button('Hide')) : null,
            contentY: flick.contentY, flickHeight: flick.height, blockBottom: blockTop + block.height,
            contentHeight: flick.contentHeight, textScale: m3.textScale })
    }
}
'''

_PAYMENT_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
''' + _COMMON + r'''
    property Item page: null
    Component { id: pageComponent; LightningPaymentPage { } }
    function showPayment(key) {
        page = pageComponent.createObject(app.contentItem, { key: key, width: 360, height: 776 })
        return 'null'
    }
    function textItem(text) {
        var stack = [page]
        while (stack.length) {
            var it = stack.pop()
            if (it.text === text && it.visible) return it
            var kids = it.children || []
            for (var i = 0; i < kids.length; i++) stack.push(kids[i])
            if (it.contentItem && it.contentItem !== it && kids.indexOf(it.contentItem) < 0) stack.push(it.contentItem)
        }
        return null
    }
    function state() {
        var block = find(page, 'paymentReply')
        var amountLabel = textItem('Amount sent'), date = textItem('Date')
        return JSON.stringify({ block: shown(block), kind: block.kind, text: find(block, 'replyText').text,
                                afterAmount: yIn(block, page) > yIn(amountLabel, page),
                                beforeDetails: yIn(block, page) + block.height <= yIn(date, page) })
    }
}
'''


def _run(mode, jobs, *, setting=100):
    tmp = tempfile.mkdtemp(prefix='lnurl-success-scenes-')
    scene = {'block': _BLOCK_SCENE, 'qr': _QR_SCENE, 'snackbar': _SNACK_SCENE, 'invoice': _INVOICE_SCENE,
             'payment': _PAYMENT_SCENE}[mode]
    try:
        a = dict(mode=mode, jobs=jobs, m3=M3, scene=scene, tmp=tmp, seed=SEED, setting=setting)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, json.dumps(a)], capture_output=True, text=True,
                              env=env, timeout=600, cwd=ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'] + '\n' + proc.stderr[-3000:])
    return out


_QTEST_OUTSIDE = re.compile(r'Mouse event at -?\d+, -?\d+ occurs outside target window \(\d+x\d+\)\.')


def _qml_messages(out):
    """the QML messages of a scene run, without QTest's own warning about a synthetic mouse event beyond the window's
    edge (a drag of a cell released there; Qt still delivers the event)"""
    return [m for m in out['qmlMessages'] if not _QTEST_OUTSIDE.fullmatch(m)]


def _reply(kind, **kw):
    r = dict(kind=kind, domain='coffee.example', description='', text='', qr=True, openable=False, url='',
             foreignHost='', failed=False, preimage='')
    r.update(kw)
    return r


LINK = 'https://coffee.example/order/4217?t=a%2Fb&x=1'


class TestBlock(unittest.TestCase):
    """Q1-Q6"""

    @classmethod
    def setUpClass(cls):
        jobs = [
            dict(reply=_reply('message', text='Thanks!\nOrder 4217'), taps=['replyQr']),
            dict(reply=_reply('url', description='Your receipt', text=LINK, openable=True, url=LINK),
                 taps=['replyOpen', 'replyLinkQr']),
            dict(reply=_reply('url', text='http://coffee.example/r', openable=False)),
            dict(reply=_reply('url', text='https://other.example/r', openable=True, url='https://other.example/r',
                              foreignHost='other.example')),
            dict(reply=_reply('aes', description='Drink code', text='QX7F-22KD-9M4P'), taps=['replyQr']),
            dict(reply=_reply('aes', description='Drink code', failed=True, preimage='ab' * 32), taps=['replyProofQr']),
            dict(reply=_reply('message', text='x' * 601, qr=False), taps=['replyQr']),
            dict(reply={}),
        ]
        # round 1, F-A3/F-A4 (= B-8): the map of the REAL producer (lnurl.success_action_view) for a link whose host a
        # server wrote with %N or a mark of direction, handed to the block as QEInvoice.successAction hands it
        from electrum.lnurl import success_action_view
        for url in ('https://%2/x', 'https://%1/x', 'https://evil‮.example/x'):
            record = {'v': 1, 'address': 'pay@coffee.example', 'domain': 'coffee.example',
                      'callback_host': 'pay.cb.example', 'action': {'tag': 'url', 'description': '', 'url': url}}
            jobs.append(dict(reply=success_action_view(record, None)))
        cls.out = _run('block', jobs)
        cls.j = cls.out['jobs']

    def test_no_errors(self):
        self.assertEqual(([], []), (self.out['pythonErrors'], [m for m in self.out['qmlMessages']
                                                               if 'M3SuccessActionBlock' in m or 'scene.qml' in m]))

    def test_message(self):
        s = self.j[0]
        self.assertEqual((True, 'Message from coffee.example', True, 'Thanks!\nOrder 4217', True, ['replyQr:qr_code'],
                          False, None, None),
                         (s['visible'], s['header'], s['headerWraps'], s['text'], s['textFormatPlain'], s['icons'],
                          s['open'], s['noOpen'], s['warning']))
        self.assertEqual([['shareDialog', 'Message from coffee.example', 'Thanks!\nOrder 4217', True, True], ['open']],
                         s['taps']['replyQr']['calls'])

    def test_link(self):
        s = self.j[1]
        self.assertEqual(('Link from coffee.example', 'Your receipt', True, None, ['replyLinkQr:qr_code'], None),
                         (s['header'], s['description'], s['open'], s['noOpen'], s['icons'], s['warning']))
        # on the screen: zero-width spaces after / ? & = (breaks); in the QR and on open: the link as it came
        self.assertEqual(LINK.replace('/', '/​').replace('?', '?​').replace('&', '&​')
                         .replace('=', '=​'), s['text'])
        self.assertEqual(([LINK], []), (s['taps']['replyOpen']['opened'], s['taps']['replyOpen']['calls']))
        self.assertEqual([['shareDialog', 'Link from coffee.example', LINK, True, True], ['open']],
                         s['taps']['replyLinkQr']['calls'])

    def test_link_not_opened(self):
        s = self.j[2]
        self.assertEqual((False, 'The app does not open such links.', ['replyLinkQr:qr_code']),
                         (s['open'], s['noOpen'], s['icons']))

    def test_foreign_host(self):
        s = self.j[3]
        self.assertEqual(('The link leads to other.example, not to coffee.example.', True, True, True),
                         (s['warning'], s['warningPlain'], s['warningAbove'], s['open']))

    def test_code(self):
        s = self.j[4]
        self.assertEqual(('Code from coffee.example', 'Drink code', 'QX7F-22KD-9M4P', ['replyQr:qr_code']),
                         (s['header'], s['description'], s['text'], s['icons']))
        self.assertEqual([['shareDialog', 'Code from coffee.example', 'QX7F-22KD-9M4P', True, True], ['open']],
                         s['taps']['replyQr']['calls'])

    def test_code_not_decrypted(self):
        s = self.j[5]
        self.assertEqual(('Could not decrypt what the service sent.', 'ab' * 32, None, ['replyProofQr:qr_code']),
                         (s['failed'], s['proof'], s['text'], s['icons']))
        self.assertEqual([['shareDialog', 'Code from coffee.example', 'ab' * 32, True, True], ['open']],
                         s['taps']['replyProofQr']['calls'])

    def test_over_the_qr_limit_copies(self):
        s = self.j[6]
        self.assertEqual(['replyQr:content_copy'], s['icons'])
        self.assertEqual(([], ['x' * 601]), (s['taps']['replyQr']['calls'], s['taps']['replyQr']['clipboard']))

    def test_nothing(self):
        self.assertEqual(False, self.j[7]['visible'])

    def test_the_warning_names_no_server_text(self):
        # round 1, F-A3/F-A4: a host with %2 or %1 is no plain host name: no warning sentence (the link is not opened,
        # the line says so); a host with U+202E is named as the link is shown, without the mark
        no_open = 'The app does not open such links.'
        self.assertEqual([(None, no_open), (None, no_open),
                          ('The link leads to evil.example, not to coffee.example.', no_open)],
                         [(s['warning'], s['noOpen']) for s in self.j[8:11]])


QR_TEXTS = ['https://coffee.example/order/4217?t=a%2Fb', 'a#b', '?&=', 'a b', 'a%20b as typed', '100% sure',
            'Спасибо! Заказ №4217', 'line 1\nline 2', 'bad � byte']
BITCOIN_URI = 'bitcoin:tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx?amount=0.001'


class TestQr(unittest.TestCase):
    """Q4' (D8″): the real M3QRImage with the real providers 'qrgen' and 'qrexact' (as qeapp.py registers them); what is
    drawn is the data the provider hands to the QR encoder"""

    @classmethod
    def setUpClass(cls):
        jobs = [dict(data=t, encode=True) for t in QR_TEXTS]
        jobs.append(dict(data=BITCOIN_URI, encode=False))
        cls.out = _run('qr', jobs)
        cls.j = cls.out['jobs']

    def test_the_provider_draws_exactly_the_text(self):
        self.assertEqual([[['qrexact', t]] for t in QR_TEXTS], [j['asked'] for j in self.j[:len(QR_TEXTS)]])

    def test_without_encoding_qrgen_draws_as_before(self):
        self.assertEqual([['qrgen', BITCOIN_URI]], self.j[-1]['asked'])

    def test_the_frame_fits_the_drawing(self):
        for t, j in zip(QR_TEXTS, self.j):
            with self.subTest(text=t):
                self.assertEqual((1, j['frameInner']), (j['status'], j['imageWidth']))

    def test_without_encoding_the_url_is_as_before(self):
        self.assertEqual('image://qrgen/bitcoin:tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx?amount=0.001',
                         self.j[-1]['source'])

    def test_share_dialog_passes_the_flag(self):
        self.assertEqual({'true': True, 'false': False}, self.out['share'])


KEY = 'k' * 64


class TestSnackbar(unittest.TestCase):
    """Q10, Q11"""

    @classmethod
    def setUpClass(cls):
        code = {'kind': 'aes', 'domain': 'coffee.example'}
        jobs = [
            dict(how='payment', key=KEY, header=code, top=None, act='tap'),                                  # 0
            dict(how='payment', key=KEY, header=code, top=None, act='swipe', dx=200, again=True),            # 1
            dict(how='payment', key=KEY, header=code, top=None, act='swipe', dx=40),                         # 2
            dict(how='payment', key=KEY, header=code, top={'key': KEY}, act='tap'),                          # 3
            dict(how='payment', key=KEY, header=code, top={'key': 'other'}, act='tap'),                      # 4
            dict(how='payment', key=KEY, header=code, top={'key': KEY, 'superseded': True}),                 # 5
            dict(how='payment', key=KEY, header={}, top=None, act='tap'),                                    # 6
            dict(how='plain', top=None, act='swipe', dx=200),                                                # 7
            dict(how='payment', key=KEY, header={'kind': 'message', 'domain': 'shop.example'}, top=None),    # 8
            dict(how='payment', key=KEY, header={'kind': 'url', 'domain': 'shop.example'}, top=None),        # 9
            dict(how='plain', top=None, act='tap'),                                                          # 10
            # round 1: B-1 a swipe to the LEFT, past 30 % and short of it; B-7 another wallet opened before the tap
            dict(how='payment', key=KEY, header=code, top=None, act='swipe', dx=-200),                       # 11
            dict(how='payment', key=KEY, header=code, top=None, act='swipe', dx=-40),                        # 12
            dict(how='payment', key=KEY, header=code, top=None, act='tap', switch='other'),                  # 13
            # BR-656 (track pay-notice): the payment's own page on top shows its outcome itself — no snackbar
            dict(how='payment', key=KEY, header={}, top={'key': KEY}),                                       # 14
            dict(how='payment', key=KEY, header={}, top={'offer': ['other', KEY]}),                          # 15
            dict(how='payment', key=KEY, header={}, top={'offer': ['other']}),                               # 16
            dict(how='payment', key=KEY, header={}, top={'key': KEY, 'superseded': True}),                   # 17
            # BR-676 (track lnurl-pay-page plan v2 D6): the LNURL-pay page whose press paid this key — none; of another
            # payment — the snackbar, with the reply's line
            dict(how='payment', key=KEY, header=code, top={'lnurl': [KEY]}),                                 # 18
            dict(how='payment', key=KEY, header=code, top={'lnurl': ['other']}),                             # 19
        ]
        cls.out = _run('snackbar', jobs)
        cls.j = cls.out['jobs']

    def test_no_errors(self):
        # round 1, B-9: no Python error and no QML message (a TypeError of NotificationPopup would be one); QTest's own
        # warning about the cells' drags released beyond the window's edge is not a message of the QML under test
        self.assertEqual(([], []), (self.out['pythonErrors'], _qml_messages(self.out)))

    def test_with_a_reply_a_tap_opens_the_payment(self):
        j = self.j[0]
        self.assertEqual(('Payment succeeded', 'Code from coffee.example', 'Show', True, 5000),
                         (j['shown']['message'], j['shown']['line'], j['shown']['show'], j['shown']['timerRunning'],
                          j['shown']['interval']))
        self.assertEqual(([['pushPage', 'lightningPaymentDetails', KEY]], True), (j['calls'], j['after']['hidden']))

    def test_a_swipe_only_hides(self):
        j = self.j[1]
        self.assertEqual(([], True), (j['calls'], j['after']['hidden']))
        self.assertGreater(j['mid']['x'], j['mid']['centre'] + 50)   # it moved with the finger
        self.assertEqual((False, j['again']['centre']), (j['again']['hidden'], j['again']['x']))

    def test_a_short_drag_returns(self):
        j = self.j[2]
        self.assertEqual(([], False, j['after']['centre']), (j['calls'], j['after']['hidden'], j['after']['x']))

    def test_on_this_invoice_page_nothing(self):
        # BR-656 (track pay-notice): the page of this very invoice is on top — its green status and its reply block are
        # the notice; no snackbar over its buttons (a tap where it would be opens nothing)
        j = self.j[3]
        self.assertEqual((True, [], True), (j['shown']['hidden'], j['calls'], j['after']['hidden']))

    def test_without_a_reply_on_this_invoice_page_nothing(self):
        self.assertEqual(True, self.j[14]['shown']['hidden'])

    def test_on_the_offer_page_that_paid_it_nothing(self):
        # BR-656: the offer page whose press attempted this payment hash is on top: its green outcome is the notice
        self.assertEqual(True, self.j[15]['shown']['hidden'])

    def test_on_the_lnurl_pay_page_that_paid_it_nothing(self):
        # BR-676 (D6): the LNURL-pay page whose press paid this hash is on top: its green outcome and its reply are the
        # notice
        self.assertEqual(True, self.j[18]['shown']['hidden'])

    def test_on_an_lnurl_pay_page_of_another_payment_with_the_line(self):
        # V17 (as BR-656 for offers): a page that did not pay this hash, or none of the payment's on top — the snackbar
        j = self.j[19]
        self.assertEqual((False, 'Payment succeeded', 'Code from coffee.example', 'Show'),
                         (j['shown']['hidden'], j['shown']['message'], j['shown']['line'], j['shown']['show']))

    def test_on_an_offer_page_of_another_payment_plain(self):
        j = self.j[16]
        self.assertEqual((False, 'Payment succeeded', None, None),
                         (j['shown']['hidden'], j['shown']['message'], j['shown']['line'], j['shown']['show']))

    def test_without_a_reply_on_a_superseded_page_plain(self):
        j = self.j[17]
        self.assertEqual((False, 'Payment succeeded', None), (j['shown']['hidden'], j['shown']['message'], j['shown']['line']))

    def test_on_another_invoice_page_with_the_line(self):
        j = self.j[4]
        self.assertEqual(('Code from coffee.example', [['pushPage', 'lightningPaymentDetails', KEY]]),
                         (j['shown']['line'], j['calls']))

    def test_on_a_superseded_page_with_the_line(self):
        self.assertEqual(('Code from coffee.example', 'Show'), (self.j[5]['shown']['line'], self.j[5]['shown']['show']))

    def test_without_a_reply_plain(self):
        j = self.j[6]
        self.assertEqual((None, None, [], True), (j['shown']['line'], j['shown']['show'], j['calls'], j['after']['hidden']))

    def test_a_plain_snackbar_does_not_move(self):
        # a drag is not a tap (released off the snackbar it neither hides nor opens anything, as at the base)
        j = self.j[7]
        self.assertEqual((j['mid']['centre'], [], False), (j['mid']['x'], j['calls'], j['after']['hidden']))
        self.assertEqual((5000, True, None, None), (j['shown']['interval'], j['shown']['timerRunning'],
                                                    j['shown']['line'], j['shown']['show']))

    def test_a_plain_snackbar_hides_on_a_tap(self):
        j = self.j[10]
        self.assertEqual(([], True), (j['calls'], j['after']['hidden']))

    def test_the_lines(self):
        self.assertEqual(('Message from shop.example', 'Link from shop.example'),
                         (self.j[8]['shown']['line'], self.j[9]['shown']['line']))

    def test_a_swipe_to_the_left_only_hides(self):
        # round 1, B-1: «смахиванием вбок» (design §15 p.1) is either way
        # (half-way through the drag the finger is 100 px left of where it was pressed, and so is the snackbar)
        j = self.j[11]
        self.assertEqual(([], True, j['mid']['centre'] - 100), (j['calls'], j['after']['hidden'], j['mid']['x']))

    def test_a_short_drag_to_the_left_returns(self):
        j = self.j[12]
        self.assertEqual(([], False, j['after']['centre']), (j['calls'], j['after']['hidden'], j['after']['x']))

    def test_show_after_a_wallet_switch_only_hides(self):
        # round 1, B-7: «Show» belongs to the wallet the snackbar was shown for; another wallet opened by the tap ->
        # the tap only hides it (the payment page reads the current wallet's history)
        j = self.j[13]
        self.assertEqual(('Code from coffee.example', 'Show', [], True),
                         (j['shown']['line'], j['shown']['show'], j['calls'], j['after']['hidden']))

    def test_main_qml_hands_the_key(self):
        """linter: main.qml's onPaymentSucceeded calls showPaymentSucceeded with the key and the wallet's header"""
        text = open(os.path.join(M3, 'main.qml'), encoding='utf-8').read()
        handler = text[text.index('function onPaymentSucceeded(key)'):]
        handler = handler[:handler.index('\n        }\n')]  # (to the handler's closing brace)
        self.assertIn('notificationPopup.showPaymentSucceeded(Daemon.currentWallet.name, key,', handler)
        self.assertIn('Daemon.currentWallet.successActionHeader(key), qsTr(\'Payment succeeded\'))', handler)


def _aes_record():
    return {'v': 1, 'address': 'pay@coffee.example', 'domain': 'coffee.example', 'callback_host': 'coffee.example',
            'action': {'tag': 'aes', 'description': 'Drink code', 'ciphertext': CT_CODE, 'iv': IV_B64}}


def _record(action):
    return dict(_aes_record(), action=action)


class TestInvoicePage(unittest.TestCase):
    """Q7, Q8"""

    @classmethod
    def setUpClass(cls):
        jobs = [
            dict(name='aes', record=_aes_record(), preimage=KEY_HEX),
            dict(name='no record'),
            # (round 1, B-2: after the paid-moment scroll, back to the top and the page made narrower once)
            dict(name='short page', height=330, record=_record({'tag': 'message', 'message': 'Thanks! ' * 30}),
                 later=dict(width=300)),
            dict(name='in flight', record=_aes_record(), inflight=True),   # round 1, B-3 (its own payment hash)
        ]
        cls.out = _run('invoice', jobs)
        cls.j = {j['name']: j for j in cls.out['jobs']}

    def test_no_errors(self):
        # round 1, B-9: no Python error and no QML message (a TypeError of InvoicePage or of the block would be one)
        self.assertEqual(([], []), (self.out['pythonErrors'], _qml_messages(self.out)))

    def test_paid_on_the_page_shows_the_code(self):
        b, a = self.j['aes']['before'], self.j['aes']['after']
        self.assertEqual((0, False, True, True, None, True),
                         (b['status'], b['block'], b['save'], b['cancel'], b['done'], b['pay']))
        self.assertEqual((3, True, 'aes', 'Code from coffee.example', 'QX7F-22KD-9M4P', True, False, False, True),
                         (a['status'], a['block'], a['kind'], a['header'], a['text'], a['afterCard'], a['save'],
                          a['cancel'], a['done']))

    def test_paid_without_a_record(self):
        a = self.j['no record']['after']
        self.assertEqual((3, False, False, False, True), (a['status'], a['block'], a['save'], a['cancel'], a['done']))

    def test_the_paid_moment_scrolls_to_the_block(self):
        b, a = self.j['short page']['before'], self.j['short page']['after']
        self.assertEqual(0, b['contentY'])
        self.assertGreater(a['blockBottom'], a['flickHeight'])        # the block ends below the first screen
        self.assertGreater(a['contentY'], 0)
        self.assertLessEqual(a['blockBottom'], a['contentY'] + a['flickHeight'])

    def test_the_paid_moment_scrolls_once(self):
        # round 1, B-2: the user scrolled back to the top; the content's height then changes (the page narrower) while
        # the block still ends below the first screen — the page stays where the user put it
        t, later = self.j['short page']['top'], self.j['short page']['later']
        self.assertEqual((0, 0, True, True),
                         (t['contentY'], later['contentY'], later['contentHeight'] != t['contentHeight'],
                          later['blockBottom'] > later['flickHeight']))

    def test_in_flight_the_page_keeps_save_and_hide(self):
        # round 1, B-3: the bottom bar in the third state of its parent — a payment under way (PR_INFLIGHT): not paid,
        # so «Save» and «Hide» (the «Cancel» of an unpaid page) stay, no «Done», no reply block
        a = self.j['in flight']['after']
        self.assertEqual((4, True, True, None, None, False),
                         (a['status'], a['save'], a['hide'], a['cancel'], a['done'], a['block']))


class TestRoomAt150(unittest.TestCase):
    """Q12 (acceptance 10): at 150 % in 360 x 800 the paid page shows the whole block on its first screen"""

    @classmethod
    def setUpClass(cls):
        jobs = [
            dict(name='message', paidBefore=True,
                 record=_record({'tag': 'message', 'message': 'Спасибо! Заказ №4217 готовится, заберите его у стойки.'})),
            dict(name='url', paidBefore=True,
                 record=_record({'tag': 'url', 'description': 'Ваш чек и статус заказа',
                                 'url': 'https://coffee.example/order/4217?t=8f3a2c'})),
            dict(name='aes', paidBefore=True, record=_aes_record(), preimage=KEY_HEX),
        ]
        cls.out = _run('invoice', jobs, setting=150)
        cls.j = {j['name']: j for j in cls.out['jobs']}

    def test_each_kind_whole_on_the_first_screen(self):
        for name in ('message', 'url', 'aes'):
            with self.subTest(kind=name):
                s = self.j[name]['before']
                self.assertEqual((1.5, True, 0, False, False, True),
                                 (s['textScale'], s['block'], s['contentY'], s['save'], s['cancel'], s['done']))
                self.assertLessEqual(s['blockBottom'], s['flickHeight'])


class TestPaymentPage(unittest.TestCase):
    """Q9"""

    @classmethod
    def setUpClass(cls):
        cls.out = _run('payment', [dict(name='aes', record=_aes_record(), preimage=KEY_HEX)])

    def test_the_block_under_the_amount(self):
        s = self.out['jobs'][0]
        self.assertEqual((True, 'aes', 'QX7F-22KD-9M4P', True, True),
                         (s['block'], s['kind'], s['text'], s['afterAmount'], s['beforeDetails']))
        self.assertEqual([], self.out['pythonErrors'])

    def test_no_errors(self):
        # round 1, B-9: no Python error and no QML message (a TypeError of LightningPaymentPage or of the block)
        self.assertEqual(([], []), (self.out['pythonErrors'], _qml_messages(self.out)))
