"""Platurum, batch close-first (BR-597): the on-chain transaction page that opened BY ITSELF after a payment arrived on
the open receive page puts «Close» first — filled — and «Bump fee...» after it, outlined and enabled at once; «Close»
goes back where the receive page was opened from and stays after the transaction confirms. The same page opened from
History is as before: no «Close», «Bump fee...» filled.

Behaviour (offscreen Qt in a subprocess, Material style): the scene of tests/qml/test_qml_whats_new_scenes.py
(TestExternalLink's copy of the Material 3 QML: the REAL WalletMainView.qml with the REAL PaymentFlow.qml; the tabs and
the invoice page plain stand-ins), here with the REAL routes (M3Routes.qml, as main.qml's app.routes) and pushPage as
main.qml's, and the REAL TxDetailsPage.qml reached by the route app.routes.txDetails. Stand-ins:
- the receive page (ReceivePage.qml in the copy): what PaymentFlow.openRequest reads of it — m3ReceivePage, isLightning
  false, getPaidTxid(), the signal requestPaid that the scene emits as the real page does for a payment made while it
  is open;
- the wallet (the scene's stand-in) gets the four signals of QEWallet the page connects to;
- TxDetails (org.electrum): the REAL QETxDetails with its wallet and txid replaced — the txid it is given makes it an
  incoming transaction in the mempool that can be sped up by CPFP (canCpfp), until the scene confirms it (canCpfp off,
  mined), as the real object reads a wallet.
The flag reaches the page only by the real flow: requestPaid → PaymentFlow's handler → the route → the page.

What a cell reads: the page on top (its objectName, or its title) and the depth of the stack; the buttons of the
page's action bar that are shown, in the order the eye meets them (top to bottom, then left to right), each with its
text, variant and enabled; the first one, when it is the page's «Close», is tapped by a real mouse click at its centre
(QtTest) — otherwise nothing is tapped and the page stays on top.
- TestFromHome: Home → receive → paid → «Close» (filled) then «Bump fee...» (outlined, enabled); confirmed → «Close»
  alone; the tap on the first button → Home on top.
- TestFromTheList: the list of requests → receive → paid → the same order; the tap → the list on top.
- TestCovered: a page over the receive page when the payment arrives (the details are pushed, not put in its place):
  the same order; the tap → that page on top.
- TestFromHistory: the page opened as M3HistoryDelegate opens it (app.pushPage(app.routes.txDetails, {txid})): «Bump
  fee...» filled and alone, no «Close».
Expected values: literals written here by hand (the English texts «Close» and «Bump fee...», the variants of the brief,
the names of the pages, the txid of the scene).
"""
import os
import unittest

from .test_qml_whats_new_scenes import _Scenes, _DRIVER, _WALLET, UPDATE

TXID = '5e' * 32
TX_TITLE = 'On-chain Transaction'
CLOSE = ['Close', 'filled', True]
BUMP_AFTER = ['Bump fee...', 'outlined', True]

_RECEIVE_PAGE = ('import QtQuick\n'
                 'Item { objectName: "stubReceivePage"; property string key; readonly property bool m3ReceivePage: true\n'
                 '       readonly property bool isLightning: false; signal requestPaid()\n'
                 '       function getPaidTxid() { return "%s" } }\n' % TXID)


def _driver():
    d = _DRIVER
    for old, new in (
            # the wallet: the four signals the transaction page connects to (QEWallet's)
            ("class Wallet(QObject):\n    nameChanged = pyqtSignal()\n",
             "class Wallet(QObject):\n    nameChanged = pyqtSignal()\n"
             "    broadcastSucceeded = pyqtSignal([str], arguments=['txid'])\n"
             "    broadcastFailed = pyqtSignal([str, str, str], arguments=['txid', 'code', 'reason'])\n"
             "    saveTxSuccess = pyqtSignal([str], arguments=['txid'])\n"
             "    saveTxError = pyqtSignal([str, str, str], arguments=['txid', 'code', 'message'])\n"),
            # TxDetails: the stand-in below instead of the real class
            ("(qeapp.QETxDetails, 'TxDetails'), ", ""),
            ("\nsc = SimpleConfig(", r'''
class TxDetails(qeapp.QETxDetails):
    # the REAL QETxDetails; its wallet takes the scene's stand-in, its txid makes it an incoming transaction in the
    # mempool that CPFP can speed up, until confirm()
    made = []
    sceneWalletChanged = pyqtSignal()
    sceneTxidChanged = pyqtSignal()

    @pyqtProperty(QVariant, notify=sceneWalletChanged)
    def wallet(self):
        return getattr(self, '_scene_wallet', None)

    @wallet.setter
    def wallet(self, w):
        self._scene_wallet = w

    @pyqtProperty(str, notify=sceneTxidChanged)
    def txid(self):
        return self._txid

    @txid.setter
    def txid(self, txid):
        self._txid = txid
        self._in_mempool, self._mempool_depth, self._can_cpfp, self._is_mined = True, '1 vMB', True, False
        self._is_complete = True
        TxDetails.made.append(self)
        self.sceneTxidChanged.emit()
        self.detailsChanged.emit()

    def confirm(self):
        self._in_mempool, self._mempool_depth, self._can_cpfp, self._is_mined = False, '', False, True
        self._confirmations = 1
        self.detailsChanged.emit()


qmlRegisterType(TxDetails, 'org.electrum', 1, 0, 'TxDetails')

sc = SimpleConfig('''),
            ("    else:\n        raise SystemExit('unknown step ' + op)", r'''    elif op == 'confirm':  # the transaction of the last page made gets its first confirmation
        TxDetails.made[-1].confirm()
        settle(0.3)
        out.append(None)
    elif op == 'tap':  # a real mouse click at the centre of answer arg's first button, when that one is «Close»
        from PyQt6.QtTest import QTest
        from PyQt6.QtCore import Qt, QPoint
        if out[arg]['tapAt']:
            x, y = out[arg]['tapAt']
            QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(x), round(y)))
            settle(0.8)
        out.append(None)
    else:
        raise SystemExit('unknown step ' + op)'''),
    ):
        assert d.count(old) == 1, old
        d = d.replace(old, new)
    return d


_ROUTES = "    property var routes: ({})\n"
assert _WALLET.count(_ROUTES) == 1 and _WALLET.endswith('}\n')
_SCENE = _WALLET.replace(_ROUTES, "    property var routes: M3Routes {}\n")[:-2] + r'''
    // as main.qml's pushPage
    function pushPage(url, properties) {
        var component = loadPage(url)
        return component ? stackPage(component, properties) : null
    }
    Component { id: plainPage; Item {} }
    function _name(page) { return page ? (page.objectName || page.title || ('' + page)) : null }
    function where() { return JSON.stringify({ top: _name(stackView.currentItem), depth: stackView.depth }) }
    function receive(key) { view.paymentFlow.openRequest(key); return where() }
    function paid() { stackView.currentItem.requestPaid(); return where() }
    // the payment arrives while another page lies over the receive page (the second page of the stack)
    function paidBelow() { stackView.get(1).requestPaid(); return where() }
    // a plain page on the stack, named (the list of requests, a page over the receive page)
    function pushNamed(name) { stackView.push(plainPage, { objectName: name }, StackView.Immediate); return where() }
    function toHome() { stackView.pop(view, StackView.Immediate); return where() }
    // as M3HistoryDelegate.qml opens a transaction of the history
    function fromHistory(txid) { app.pushPage(app.routes.txDetails, { 'txid': txid }); return where() }
    // the shown buttons of the action bar of the page on top, in the order the eye meets them
    function actions() {
        var page = stackView.currentItem
        var bump = _named(page, 'txDetailsBumpFee')
        var grid = bump.parent
        var shown = []
        for (var i = 0; i < grid.children.length; i++) {
            var b = grid.children[i]
            if (b.variant !== undefined && b.visible) {
                var p = b.mapToItem(null, 0, 0)
                shown.push({ b: b, x: p.x, y: p.y })
            }
        }
        shown.sort(function(a, c) { return a.y - c.y || a.x - c.x })
        // the first button is tapped only when it is the page's «Close» (another first button, e.g. «Bump fee...»,
        // would open its own dialog; then nothing is tapped and the page stays on top)
        var first = shown.length && shown[0].b.objectName === 'txDetailsClose' ? shown[0] : null
        return JSON.stringify({ top: _name(page), depth: stackView.depth, txid: page.txid, barShown: grid.parent.visible,
                                buttons: shown.map(function(s) { return [s.b.text, s.b.variant, s.b.enabled] }),
                                tapAt: first ? [first.x + first.b.width / 2, first.y + first.b.height / 2] : null })
    }
}
'''

ACT = ['q', ['actions']]


class _CloseFirst(_Scenes):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        m3 = os.path.join(cls.tmp, 'wallet', 'electrum', 'gui', 'qml', 'components_m3')
        with open(os.path.join(m3, 'ReceivePage.qml'), 'w', encoding='utf-8') as f:
            f.write(_RECEIVE_PAGE)
        cls.r = cls._scene(cls.STEPS)

    @classmethod
    def _scene(cls, steps):
        import json, subprocess, sys, tempfile, shutil
        from .test_qml_whats_new_scenes import ROOT
        m3 = os.path.join(cls.tmp, 'wallet', 'electrum', 'gui', 'qml', 'components_m3')
        with open(os.path.join(m3, 'main.qml'), 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        data = tempfile.mkdtemp(prefix='close-first-data-')
        cls.addClassCleanup(shutil.rmtree, data)
        args = {'notes': cls.notes, 'steps': steps, 'data': data, 'keys': UPDATE}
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
        print('CLOSE-FIRST', json.dumps(out['results']))
        return out['results']


class TestFromHome(_CloseFirst):
    STEPS = [['q', ['open']], ['q', ['receive', 'r1']], ['q', ['paid']], ['settle', 0.6], ACT,   # 0-4
             ['confirm', None], ACT,                                                               # 5-6
             ['tap', 6], ['q', ['where']]]                                                         # 7-8

    def test_the_receive_page_was_on_top_over_home(self):
        self.assertEqual({'top': 'stubReceivePage', 'depth': 2}, self.r[1])

    def test_close_first_then_bump_fee_outlined(self):
        a = self.r[4]
        self.assertEqual((TX_TITLE, 2, TXID, True, [CLOSE, BUMP_AFTER]),
                         (a['top'], a['depth'], a['txid'], a['barShown'], a['buttons']))

    def test_close_stays_after_the_confirmation(self):
        a = self.r[6]
        self.assertEqual((TX_TITLE, True, [CLOSE]), (a['top'], a['barShown'], a['buttons']))

    def test_close_goes_back_home(self):
        self.assertEqual({'top': 'M3WalletMainView', 'depth': 1}, self.r[8])

    def test_the_page_says_nothing(self):
        # no QML message (error or warning) from the transaction page during the whole scene (the payment flow's
        # Connections to the scene's stand-in Daemon warn of a signal that stand-in lacks: not this page's)
        self.assertEqual([], [x for x in self.said if 'TxDetailsPage.qml' in x])


class TestFromTheList(_CloseFirst):
    STEPS = [['q', ['open']], ['q', ['pushNamed', 'requestList']], ['q', ['receive', 'r2']],      # 0-2
             ['q', ['paid']], ['settle', 0.6], ACT, ['tap', 5], ['q', ['where']]]                 # 3-7

    def test_close_first_then_bump_fee_outlined(self):
        a = self.r[5]
        self.assertEqual((TX_TITLE, 3, [CLOSE, BUMP_AFTER]), (a['top'], a['depth'], a['buttons']))

    def test_close_goes_back_to_the_list(self):
        self.assertEqual({'top': 'requestList', 'depth': 2}, self.r[7])


class TestCovered(_CloseFirst):
    STEPS = [['q', ['open']], ['q', ['receive', 'r3']], ['q', ['pushNamed', 'cover']],            # 0-2
             ['q', ['paidBelow']], ['settle', 0.6], ACT, ['tap', 5], ['q', ['where']]]            # 3-7

    def test_the_cover_was_over_the_receive_page(self):
        self.assertEqual({'top': 'cover', 'depth': 3}, self.r[2])

    def test_close_first_then_bump_fee_outlined(self):
        a = self.r[5]
        self.assertEqual((TX_TITLE, 4, [CLOSE, BUMP_AFTER]), (a['top'], a['depth'], a['buttons']))

    def test_close_goes_back_to_the_page_on_top(self):
        self.assertEqual({'top': 'cover', 'depth': 3}, self.r[7])


class TestFromHistory(_CloseFirst):
    STEPS = [['q', ['open']], ['q', ['fromHistory', TXID]], ['settle', 0.6], ACT]

    def test_bump_fee_filled_and_no_close(self):
        a = self.r[3]
        self.assertEqual((TX_TITLE, 2, TXID, True, [['Bump fee...', 'filled', True]]),
                         (a['top'], a['depth'], a['txid'], a['barShown'], a['buttons']))


if __name__ == '__main__':
    unittest.main()
