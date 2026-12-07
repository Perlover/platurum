"""Platurum, BR-197 (track ui-batch-104): the QR code that «Sign/verify message» shares draws EXACTLY the message (and the
signature) the person typed — a line break, a lone «%», a literal «%20», a «#» included.

The defect (base fb505de17): the two Share buttons of SignVerifyMessageDialog.qml opened app.genericShareDialog with
`text_qr` only; the dialog's M3QRImage then asked the generic provider 'image://qrgen/' + text, and Qt hands an image
URL to its provider nearly as written (measured by track lnurl-success, BR-193): a line break reached the QR encoder as
«%0A», a lone «%» as «%25» (this cell's run on the base, fb505de17) — the QR code carried another text than the message
shown.

Behaviour, in a subprocess (offscreen Qt, the app's Material style with Roboto): the REAL SignVerifyMessageDialog.qml,
whose app.genericShareDialog is the REAL ShareDialog.qml (as main.qml declares it), whose M3QRImage asks the REAL
providers of qeqr.py registered under the names qeapp.py gives them ('qrgen', 'qrexact') — each subclassed only to
record which provider is drawing; what is drawn is what the provider hands to the QR encoder (qrcode's add_data,
recorded, then called as it is). The flow is the person's: the message's (or the signature's) Paste button with the
clipboard holding the text (AppController.clipboardToText of the stand-in), then its Share button; the QR code is drawn
once the share dialog's enter animation is over, as in the app. Per text the cell asserts:
- the encoder got exactly ONE text, and it is the text typed here by hand (MESSAGE, PLAIN, SIGNATURE, EDGE,
  SIGNATURE_EDGE), from the provider that draws a text as it is ('qrexact'); EDGE goes through the message's field,
  SIGNATURE_EDGE through the signature's: spaces at the start and a line break at the end are part of the field's text
  and of the QR code (nothing trimmed);
- the white frame is the drawn image: the image's width equals the frame's inner square, which M3QRImage sizes from
  QRIP.getDimensions(qrdata) (a second QR layout of the same text; at the base the two were different strings).
Expected values: the texts are literals of this file; the provider's name is the one qeapp.py registers.

Not here: the generic provider itself ('qrgen', its bitcoin:/lightning: re-encoding, qeqr.py) is unchanged by this track;
its callers (requests, the other share dialogs) keep it — tests/qml/test_lnurl_success_scenes.py TestQr
(test_without_encoding_qrgen_draws_as_before, test_without_encoding_the_url_is_as_before,
test_share_dialog_passes_the_flag) pins that an M3QRImage without encodeData, and a share dialog without qrEncoded,
still ask 'image://qrgen/' + text.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# the message of the defect: a line break, a lone «%», a literal «%20», a «#» (typed by hand); its length is chosen so
# that the text Qt hands to the generic provider (the two «%» and the line break each written as three characters) needs
# a larger QR version than the message itself — at the base the frame sized from the message differs from the image
MESSAGE = 'Pay 5% to Alice\nthen 10%20 to Bob #2!'
# a message with none of them: drawn as it is, before and after the fix (typed by hand)
PLAIN = 'I own this address'
# a signature as the wallet gives it, base64 (letters, «+», «/», «=»; typed by hand)
SIGNATURE = 'H3vZq+8sKjW/0aB1cD2eF3gH4iJ5kL6mN7oP8qR9sT0uV1wX2yZ3aB4cD5eF6gH7iJ8kL9mN0oP1qR2sT3uV4wX5yZ6aB0='
# a text with its edges: spaces at the start, Cyrillic, a «%», a tab, a line break at the end (typed by hand; no «\r»:
# the text field turns «\r\n» into «\n» itself, upstream behaviour) — a trimmed or re-encoded QR code is not this text
EDGE = '  Подпись 100%\tмоя\n'
# a signature pasted with its edges: a space and a tab at the start, a line break at the end (typed by hand). Not EDGE
# itself: the QR image keeps Qt's image cache, so the same text drawn again right after is not asked of the provider
SIGNATURE_EDGE = ' \tIGx7Qm3sP0aZ9+kV2/rT8wN1yB4cE6fH5jL0oU3iX7dR9gK2mS4tW8vY1zA6bC5eF0hJ3nM7pQ9uZ2xD4sG8kL1qE=\n'

_SCRIPT = r'''
import json, os, sys, tempfile, time, traceback
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import (QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, QCoreApplication, QEvent,
                          qInstallMessageHandler)
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum.simple_config import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qeqr import QEQRImageProvider, QEQRExactImageProvider, QEQRImageProviderHelper
import qrcode

tmp = tempfile.mkdtemp(prefix='sign-qr-')
python_errors = []
sys.excepthook = lambda kind, value, tb: python_errors.append(''.join(traceback.format_exception(kind, value, tb))[-800:])
qml_messages = []
qInstallMessageHandler(lambda _t, _c, text: qml_messages.append(text))

# what is drawn: the data each provider hands to the QR encoder
_drawing, asked = [], []
_add_data = qrcode.main.QRCode.add_data
def _recording_add_data(self, data, *a, **kw):
    if _drawing:
        asked.append([_drawing[-1], data])
    return _add_data(self, data, *a, **kw)
qrcode.main.QRCode.add_data = _recording_add_data

class RecordingQR(QEQRImageProvider):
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

class AppController(QObject):
    def __init__(self):
        super().__init__()
        self.clipboard = ''
    @pyqtSlot(result=float)
    def systemFontScale(self): return 1.0
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(result=str)
    def clipboardToText(self): return self.clipboard
    @pyqtSlot(str)
    def textToClipboard(self, s): pass
    @pyqtSlot(str, str)
    def doShare(self, data, title): pass
    @pyqtSlot(str, result=QObject)
    def plugin(self, name): return None
    @pyqtSlot(result=bool)
    def isMaxBrightnessOnQrDisplayEnabled(self): return False
    @pyqtSlot()
    def setMaxScreenBrightness(self): pass
    @pyqtSlot()
    def resetScreenBrightness(self): pass

class Bitcoin(QObject):
    @pyqtSlot(str, result=bool)
    def isAddress(self, s): return False

class Wallet(QObject):
    messageSigned = pyqtSignal(str)
    signMessageError = pyqtSignal(str)
    @pyqtProperty(bool, constant=True)
    def canSignMessage(self): return True
    @pyqtSlot(str, result=bool)
    def isAddressMine(self, s): return False

class Daemon(QObject):
    verifyMessageError = pyqtSignal(str)
    def __init__(self):
        super().__init__()
        self._w = Wallet()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Bitcoin, 'org.electrum', 1, 0, 'Bitcoin')
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
qeconfig = QEConfig(config)
engine = QQmlEngine()
engine.addImageProvider('qrgen', RecordingQR(320))
engine.addImageProvider('qrexact', RecordingExactQR(320))   # the names qeapp.py registers
ctx = engine.rootContext()
appcontroller, daemon, qrip = AppController(), Daemon(), QEQRImageProviderHelper(320)
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('QRIP', qrip)
ctx.setContextProperty('FixedFont', 'monospace')
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(args['scene'], encoding='utf-8').read())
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
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

w.openDialog()
settle(0.8)
out = {'buttons': json.loads(w.buttons())}
for name, which, text in args['jobs']:
    appcontroller.clipboard = text
    w.paste(which)                 # the field's own Paste button: the field now holds the text
    settle(0.3)
    del asked[:]
    w.share(which)                 # the field's own Share button: the share dialog opens, its QR code is drawn
    settle(1.2)
    out[name] = dict(asked=list(asked), shown=json.loads(w.shownQr()))
    w.closeShare()
    settle(0.6)
out['python_errors'] = python_errors
out['qml_messages'] = qml_messages
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property alias keyboardFreeZone: _kfz
    Item {  // as main.qml: the first child of the overlay, the dialogs' parent
        id: _kfz
        parent: Overlay.overlay
        width: parent.width
        height: parent.height
        property string state: 'hidden'
    }
    // as main.qml declares it
    property Component genericShareDialog: Component { ShareDialog { onClosed: destroy() } }
    property Component messageDialog: null
    property var _dialog: null
    function handleAuthRequired(o, m, t) {}

    function openDialog() {
        var component = Qt.createComponent(Qt.resolvedUrl('SignVerifyMessageDialog.qml'))
        if (component.status !== Component.Ready) console.log('ERR ' + component.errorString())
        _dialog = component.createObject(app, {})
        _dialog.open()
    }
    function itemsOf(root, keep) {
        var found = [], seen = []
        function walk(item) {
            if (!item || seen.indexOf(item) >= 0) return
            seen.push(item)
            if (keep(item)) found.push(item)
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) walk(kids[i])
            if (item.contentItem && item.contentItem !== item) walk(item.contentItem)
        }
        walk(root)
        return found
    }
    // the icon buttons of the dialog named `icon`, top to bottom
    function iconButtons(icon) {
        var found = itemsOf(_dialog.contentItem, function(c) { return c.visible && c.iconName === icon && c.tooltip !== undefined })
        found.sort(function(a, b) { return a.mapToItem(null, 0, 0).y - b.mapToItem(null, 0, 0).y })
        return found
    }
    function buttons() {
        return JSON.stringify({ paste: iconButtons('content_paste').length, share: iconButtons('share').length })
    }
    // which: 'message' or 'signature' — the Paste buttons are those of the address, the message, the signature
    function paste(which) { iconButtons('content_paste')[which === 'message' ? 1 : 2].clicked() }
    function share(which) { iconButtons('share')[which === 'message' ? 0 : 1].clicked() }
    function qrOnTop() {
        var found = itemsOf(Overlay.overlay, function(c) { return c.visible && c.qrdata !== undefined && c.encodeData !== undefined })
        return found.length ? found[found.length - 1] : null
    }
    function shownQr() {
        var q = qrOnTop()
        if (!q) return JSON.stringify(null)
        var img = itemsOf(q, function(c) { return c.source !== undefined && c.sourceSize !== undefined && c.status !== undefined })[0]
        var frame = itemsOf(q, function(c) { return c.radius !== undefined && c !== q && c.width < q.width && c.x > 0 })[0]
        return JSON.stringify({ qrdata: '' + q.qrdata, source: '' + img.source, image: img.implicitWidth,
                                inner: frame ? frame.width : null })
    }
    function closeShare() {
        var q = qrOnTop()
        for (var p = q; p; p = p.parent) if (p.close !== undefined && p.opened !== undefined) { p.close(); return }
    }
}
'''


def run(jobs):
    with tempfile.TemporaryDirectory(prefix='sign-qr-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, jobs=jobs), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    out = json.loads(line[5:])
    if 'error' in out:
        raise AssertionError('scene did not load: %s' % out['error'])
    return out


class TestTheSharedQrIsTheText(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = run([['message', 'message', MESSAGE], ['plain', 'message', PLAIN],
                       ['signature', 'signature', SIGNATURE],
                       ['edge', 'message', EDGE], ['edge_signature', 'signature', SIGNATURE_EDGE]])

    def test_the_flow_is_produced(self):
        # three Paste buttons (address, message, signature) and two Share buttons (message, signature)
        self.assertEqual({'paste': 3, 'share': 2}, self.out['buttons'])
        self.assertEqual([MESSAGE, PLAIN, SIGNATURE, EDGE, SIGNATURE_EDGE],
                         [self.out[k]['shown']['qrdata'] for k in ('message', 'plain', 'signature', 'edge', 'edge_signature')])

    def test_a_message_with_a_line_break_and_percent_signs_is_drawn_as_typed(self):
        self.assertEqual([['qrexact', MESSAGE]], self.out['message']['asked'])

    def test_a_plain_message_is_drawn_as_typed(self):
        self.assertEqual([['qrexact', PLAIN]], self.out['plain']['asked'])

    def test_the_signature_is_drawn_as_given(self):
        self.assertEqual([['qrexact', SIGNATURE]], self.out['signature']['asked'])

    def test_a_message_with_spaces_and_a_line_break_at_its_ends_is_drawn_as_typed(self):
        self.assertEqual([['qrexact', EDGE]], self.out['edge']['asked'])

    def test_a_signature_field_with_spaces_and_a_line_break_at_its_ends_is_drawn_as_given(self):
        self.assertEqual([['qrexact', SIGNATURE_EDGE]], self.out['edge_signature']['asked'])

    def test_the_frame_is_the_drawn_image(self):
        for k in ('message', 'plain', 'signature', 'edge', 'edge_signature'):
            with self.subTest(k):
                shown = self.out[k]['shown']
                self.assertEqual(shown['inner'], shown['image'])

    def test_no_error(self):
        self.assertEqual([], self.out['python_errors'])
        self.assertEqual([], [m for m in self.out['qml_messages'] if 'SignVerifyMessageDialog' in m
                              or 'ShareDialog' in m or 'M3QRImage' in m or 'scene.qml' in m])


if __name__ == '__main__':
    unittest.main()
