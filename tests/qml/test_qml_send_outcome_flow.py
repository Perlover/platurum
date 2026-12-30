"""BR-665 (track send-outcome, plan v2 D5; review 1 B-P1, A-F5): an on-chain payment's «Close» leaves the person where «Ok»
of the old «Payment sent.» did — the payment's page leaves the stack under the window when the finalizer tells that its
tx was broadcast (sendSucceeded), so «Close» shows the page the payment page was opened from; and an accept of the window
that shows the outcome never signs a tx without broadcasting it.

Behaviour (offscreen Qt in a subprocess, Material style): the scene of tests/qml/test_qml_whats_new_scenes.py
(TestExternalLink's copy of the Material 3 QML: the REAL WalletMainView.qml with the REAL PaymentFlow.qml, whose
payOnchain makes the REAL ConfirmTxDialog of its confirmPaymentDialog; the tabs plain stand-ins), its stand-in wallet a
wallet that signs alone (canSignWithoutCosigner, not watch-only: the window in the outcome mode). Stand-ins:
- the payment page (InvoicePage.qml in the copy): what payOnchain reads and writes of it (m3InvoicePage, labelFieldShown,
  takeLabel, broadcastTxid, paymentWindow — BR-822) and InvoicePage's own close(), cut from the shipped InvoicePage.qml (linter in that part:
  the file is read as TEXT to cut the function out; nothing is asserted on that text);
- the invoice handed to payOnchain (address, amount, message; nothing to save);
- TxFinalizer (org.electrum): the REAL QETxFinalizer over the scene's wallet — its outcome state, its sendSucceeded and
  the slot that emits it (_on_broadcast_succeeded, which QEWallet's broadcastSucceeded reaches) are the real ones; no tx
  is built (it stays valid), signAndSend starts the attempt as the real one does up to the broadcast (the state
  'sending', the txid it waits for), sign / saveOrShow / signAndSend and the hold's calls are recorded.
The pay path: payOnchain over the page on top (the routes R1-R4 all reach it through doPay); «Pay...» and «Close» are
real mouse clicks at the centre of the window's button (QtTest); the broadcast's success is the real slot called with
the txid the finalizer waits for.
- TestFromHome: Home → the page → «Pay...» (sending: the page still under the window) → broadcast → the page gone, the
  window shows «Close» over Home → «Close» → Home on top, no window.
- TestFromTheList: the list of invoices → the page → the same → «Close» → the list on top.
- TestAnAcceptSignsNothing (A-F5): the window in the outcome mode accepted (doAccept): no sign, no saveOrShow, no
  signAndSend; the window gone, the page left as it was.
- TestCosigner / TestWatchOnly (re-review of round 1): the branch behind A-F5's `if (canComplete) return` — a wallet
  that cannot complete the tx alone (the stand-in wallet edited: canSignWithoutCosigner false / isWatchOnly true): the
  window not in the outcome mode, «Finalize...», its real click accepts it: the window closes, the page stays, and the
  finalizer signs (co-signer) / saves or shows the tx (watch-only), as before the track.
Expected values: literals written here by hand (the names of the pages, the depths, the English texts «Pay...»,
«Close» and «Finalize...», the recorded calls).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from .test_qml_whats_new_scenes import _Scenes, _DRIVER, _WALLET, UPDATE, ROOT, M3

TXID = '6f' * 32


def _driver():
    d = _DRIVER
    for old, new in (
            # Qt's messages also on stderr: a scene that aborts (a fatal message) says why
            ("qInstallMessageHandler(lambda kind, context, text: said.append(text))",
             "def _said(kind, context, text):\n    said.append(text)\n    print(text, file=sys.stderr, flush=True)\n\n\n"
             "qInstallMessageHandler(_said)"),
            # the wallet signs alone: the payment window shows the outcome (PaymentFlow.payOnchain's canComplete)
            ("class Wallet(QObject):\n    nameChanged = pyqtSignal()\n",
             "class Wallet(QObject):\n    nameChanged = pyqtSignal()\n\n"
             "    @pyqtProperty(bool, constant=True)\n    def canSignWithoutCosigner(self):\n        return True\n"),
            # TxFinalizer: the stand-in below instead of the real class
            ("(qeapp.QETxFinalizer, 'TxFinalizer'), ", ""),
            ("\nsc = SimpleConfig(", r'''
TXID = '%s'


class Holds:
    """what the finalizer tells the wallet's notice registry, recorded"""
    def quiet_notice_of(self, txid):
        TxFinalizer.calls.append('quiet')

    def release_notice_of(self, txid):
        TxFinalizer.calls.append('release')


class TxFinalizer(qeapp.QETxFinalizer):
    calls = []
    sceneWalletChanged = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._valid = True

    @pyqtProperty(QVariant, notify=sceneWalletChanged)
    def wallet(self):
        return getattr(self, '_scene_wallet', None)

    @wallet.setter
    def wallet(self, w):
        self._scene_wallet = w
        self._wallet = Holds()
        self._config = sc
        self.read_config()

    def update(self):
        pass

    @pyqtSlot()
    def signAndSend(self):
        TxFinalizer.calls.append('signAndSend')
        self._attempt_from = ''
        self._sending_txid = TXID
        self._set_send_state('sending')

    @pyqtSlot()
    def sign(self):
        TxFinalizer.calls.append('sign')

    @pyqtSlot()
    def saveOrShow(self):
        TxFinalizer.calls.append('saveOrShow')

    @pyqtSlot()
    def sceneBroadcastSucceeded(self):  # QEWallet.broadcastSucceeded(txid) of the tx this finalizer sent
        self._on_broadcast_succeeded(TXID)


qmlRegisterType(TxFinalizer, 'org.electrum', 1, 0, 'TxFinalizer')


class SceneInvoice(QObject):
    """the invoice handed to payOnchain: what it reads (an on-chain invoice of 50 000 sat, nothing to save)"""
    def __init__(self):
        super().__init__()
        self._amount = qeapp.QEAmount(amount_sat=50000)
        self._override = qeapp.QEAmount()

    address = pyqtProperty(str, lambda self: 'bcrt1qrah5z3w9tntl0xny3fsjkv0p35pjcwynqe63z4', constant=True)
    amount = pyqtProperty(QObject, lambda self: self._amount, constant=True)
    amountOverride = pyqtProperty(QObject, lambda self: self._override, constant=True)
    message = pyqtProperty(str, lambda self: 'Order 42', constant=True)
    bip21Label = pyqtProperty(str, lambda self: '', constant=True)
    canSave = pyqtProperty(bool, lambda self: False, constant=True)

    @pyqtSlot(result=bool)
    def saveInvoice(self):
        return True


scene_invoice = SceneInvoice()

sc = SimpleConfig(''' % TXID),
            ("ctx.setContextProperty('FixedFont', 'Roboto')\n",
             "ctx.setContextProperty('FixedFont', 'Roboto')\nctx.setContextProperty('inv', scene_invoice)\n"),
            ("    else:\n        raise SystemExit('unknown step ' + op)", r'''    elif op == 'tap':  # a real mouse click at answer arg's tapAt
        from PyQt6.QtTest import QTest
        from PyQt6.QtCore import Qt, QPoint
        x, y = out[arg]['tapAt']
        QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(x), round(y)))
        settle(0.6)
        out.append(None)
    elif op == 'calls':
        out.append(list(TxFinalizer.calls))
    else:
        raise SystemExit('unknown step ' + op)'''),
    ):
        assert d.count(old) == 1, old
        d = d.replace(old, new)
    return d


def _page():
    """the payment page: what payOnchain reads and writes of InvoicePage, and InvoicePage's close() cut from the shipped
    file (linter part)"""
    with open(os.path.join(M3, 'InvoicePage.qml'), encoding='utf-8') as f:
        text = f.read()
    start = text.index('    function close() {\n')
    close = text[start:text.index('\n    }\n', start) + 7]
    return ('import QtQuick\nItem {\n    id: root\n    objectName: "stubInvoicePage"\n    property var flow\n'
            '    property var invoice\n    property bool payImmediately\n    property string broadcastTxid\n'
            '    property var paymentWindow: null\n'
            '    readonly property bool m3InvoicePage: true\n    readonly property bool labelFieldShown: false\n'
            '    function takeLabel() { return "" }\n    function paymentUnderway() { return false }\n'
            + close + '}\n')


assert _WALLET.endswith('}\n')
_SCENE = _WALLET[:-2] + r'''
    // `inv`: the invoice handed to payOnchain (the driver's SceneInvoice)
    Component { id: plainPage; Item {} }
    function _find(item, test) {
        if (!item)
            return null
        if (test(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = _find(kids[i], test)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return _find(item.contentItem, test)
        return null
    }
    function _window() { return activeDialogs.length ? activeDialogs[activeDialogs.length - 1] : null }
    function where() {
        var d = _window()
        return JSON.stringify({ top: stackView.currentItem ? stackView.currentItem.objectName : null,
                                depth: stackView.depth, window: !!d && d.showsOutcome === true,
                                dialogs: activeDialogs.length })
    }
    // a plain page on the stack, named (the list of invoices)
    function pushNamed(name) { stackView.push(plainPage, { objectName: name }, StackView.Immediate); return where() }
    // the payment's page on top
    function openPage() {
        stackView.push(app.loadPage(Qt.resolvedUrl('InvoicePage.qml')), { flow: view.paymentFlow, invoice: inv },
                       StackView.Immediate)
        return where()
    }
    // PaymentFlow.doPay's on-chain branch: the payment window over the page on top
    function pay() { view.paymentFlow.payOnchain(stackView.currentItem, inv); return where() }
    // the window's button: its text, enabled, and the point a tap takes
    function button() {
        var bar = _named(_window().contentItem, 'confirmTxSendBar')
        var b = _find(bar, function(it) { return it.variant === 'filled' })
        var p = b.mapToItem(null, b.width / 2, b.height / 2)
        var r = JSON.parse(where())
        r.text = b.text
        r.enabled = b.enabled
        r.state = _window().finalizer.sendState
        r.tapAt = [p.x, p.y]
        return JSON.stringify(r)
    }
    function broadcastOk() { _window().finalizer.sceneBroadcastSucceeded(); return where() }
    function acceptWindow() { _window().doAccept(); return where() }
}
'''


class _Flow(_Scenes):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        m3 = os.path.join(cls.tmp, 'wallet', 'electrum', 'gui', 'qml', 'components_m3')
        with open(os.path.join(m3, 'InvoicePage.qml'), 'w', encoding='utf-8') as f:
            f.write(_page())
        with open(os.path.join(m3, 'main.qml'), 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        data = tempfile.mkdtemp(prefix='send-outcome-flow-data-')
        cls.addClassCleanup(shutil.rmtree, data)
        args = {'notes': cls.notes, 'steps': cls.STEPS, 'data': data, 'keys': UPDATE}
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _driver(), m3, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=240)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        out = json.loads(lines[-1][5:])
        if 'error' in out:
            raise AssertionError('scene did not load: %r' % out['error'])
        cls.said = out['said']
        cls.r = out['results']
        print('SEND-OUTCOME-FLOW', json.dumps(cls.r))


_PAID = [['q', ['pay']], ['settle', 0.8], ['q', ['button']],                 # +0 .. +2: the window, «Pay...»
         ['tap', None], ['q', ['button']],                                   # +3, +4: pressed — sending
         ['q', ['broadcastOk']], ['settle', 0.4], ['q', ['button']],         # +5 .. +7: sent — «Close»
         ['tap', None], ['settle', 0.4], ['q', ['where']], ['calls', None]]  # +8 .. +11: «Close»


def _paid(at):
    steps = [list(s) for s in _PAID]
    steps[3][1] = at + 2
    steps[8][1] = at + 7
    return steps


class TestFromHome(_Flow):
    STEPS = [['q', ['open']], ['q', ['openPage']]] + _paid(2)

    def test_the_page_over_home_the_window_pay(self):
        b = self.r[4]
        self.assertEqual(({'top': 'stubInvoicePage', 'depth': 2, 'window': False, 'dialogs': 0},
                          ('Pay...', True, '', 'stubInvoicePage', 2, True)),
                         (self.r[1], (b['text'], b['enabled'], b['state'], b['top'], b['depth'], b['window'])))

    def test_while_sending_the_page_stays_under_the_window(self):
        b = self.r[6]
        self.assertEqual(('sending', 'stubInvoicePage', 2, True), (b['state'], b['top'], b['depth'], b['window']))

    def test_sent_the_page_left_and_close_over_home(self):
        b = self.r[9]
        self.assertEqual(('sent', 'Close', True, 'M3WalletMainView', 1, True),
                         (b['state'], b['text'], b['enabled'], b['top'], b['depth'], b['window']))

    def test_close_lands_on_home(self):
        self.assertEqual({'top': 'M3WalletMainView', 'depth': 1, 'window': False, 'dialogs': 0}, self.r[12])

    def test_sent_once_and_quiet(self):
        self.assertEqual(['signAndSend', 'quiet'], self.r[13])


class TestFromTheList(_Flow):
    STEPS = [['q', ['open']], ['q', ['pushNamed', 'invoiceList']], ['q', ['openPage']]] + _paid(3)

    def test_sent_the_page_left_and_close_over_the_list(self):
        b = self.r[10]
        self.assertEqual(('sent', 'Close', 'invoiceList', 2, True),
                         (b['state'], b['text'], b['top'], b['depth'], b['window']))

    def test_close_lands_on_the_list(self):
        self.assertEqual({'top': 'invoiceList', 'depth': 2, 'window': False, 'dialogs': 0}, self.r[13])


class TestAnAcceptSignsNothing(_Flow):
    STEPS = [['q', ['open']], ['q', ['openPage']], ['q', ['pay']], ['settle', 0.8], ['q', ['button']],
             ['q', ['acceptWindow']], ['settle', 0.6], ['q', ['where']], ['calls', None]]

    def test_the_window_was_in_the_outcome_mode(self):
        b = self.r[4]
        self.assertEqual(('Pay...', '', True), (b['text'], b['state'], b['window']))

    def test_nothing_signed_the_window_gone_the_page_left_as_it_was(self):
        self.assertEqual(({'top': 'stubInvoicePage', 'depth': 2, 'window': False, 'dialogs': 0}, []),
                         (self.r[7], self.r[8]))


class _NotAlone(_Flow):
    """the scene's stand-in wallet edited by EDIT (each replacement in this file's driver, found once): a wallet that
    cannot complete the tx alone, so payOnchain opens the window as before the track (no outcome mode)"""
    EDIT = ()

    @classmethod
    def setUpClass(cls):
        global _driver
        real = _driver

        def edited():
            d = real()
            for old, new in cls.EDIT:
                assert d.count(old) == 1, old
                d = d.replace(old, new)
            return d
        _driver = edited
        try:
            super().setUpClass()
        finally:
            _driver = real


# the window over the page, its button read (+4), a real click on it, then where the person is and the recorded calls
_FINALIZE = [['q', ['open']], ['q', ['openPage']], ['q', ['pay']], ['settle', 0.8], ['q', ['button']],
             ['tap', 4], ['settle', 0.6], ['q', ['where']], ['calls', None]]


class TestCosigner(_NotAlone):
    """a co-signer wallet (canSignWithoutCosigner false): «Finalize...» signs — the accepted handler's branch that the
    outcome mode's early return leaves to the wallets that cannot complete alone"""
    EDIT = (("    def canSignWithoutCosigner(self):\n        return True\n",
             "    def canSignWithoutCosigner(self):\n        return False\n"),)
    STEPS = _FINALIZE

    def test_finalize_accepts_and_signs(self):
        b = self.r[4]
        self.assertEqual((('Finalize...', True, False, 1),
                          {'top': 'stubInvoicePage', 'depth': 2, 'window': False, 'dialogs': 0}, ['sign']),
                         ((b['text'], b['enabled'], b['window'], b['dialogs']), self.r[7], self.r[8]))


class TestWatchOnly(_NotAlone):
    """a watch-only wallet: «Finalize...» saves or shows the tx (export), nothing signed"""
    EDIT = (("    def isWatchOnly(self):\n        return False\n",
             "    def isWatchOnly(self):\n        return True\n"),)
    STEPS = _FINALIZE

    def test_finalize_accepts_and_saves_or_shows(self):
        b = self.r[4]
        self.assertEqual((('Finalize...', True, False, 1),
                          {'top': 'stubInvoicePage', 'depth': 2, 'window': False, 'dialogs': 0}, ['saveOrShow']),
                         ((b['text'], b['enabled'], b['window'], b['dialogs']), self.r[7], self.r[8]))


if __name__ == '__main__':
    unittest.main()
