"""Platurum, batch ui-batch-105a (BR-503): a failed payment tells its reason ONCE — before, the error dialog of
PaymentFlow and the snackbar of main.qml showed the same text at the same time.

Behaviour (real objects; the expected values are literals written here by hand — the reason, the wallet's name «w»,
«Payment failed: » before the reason, one display): the REAL WalletMainView.qml with the REAL PaymentFlow.qml in the
scene of test_qml_whats_new_scenes (TestExternalLink's: a copy of the Material 3 QML whose main.qml is the scene, the
tabs and the invoice page replaced by plain stand-ins — the page is an InvoicePage to PaymentFlow: m3InvoicePage, its
`invoice`), its stand-in wallet given the signal paymentFailed(key, reason) the scene emits as QEWallet does, and its
Invoice stand-in the `key` that PaymentFlow.openInvoice(key) writes. The scene's error dialog (app.messageDialog) and
snackbar (`notificationPopup`, the id main.qml gives its NotificationPopup) record what they are asked to show.
- On the page of the failed invoice (opened by PaymentFlow.openInvoice): the error dialog with the reason, no snackbar.
- On the page of another invoice, and on the wallet's own view: the snackbar «Payment failed: <reason>» for the wallet
  «w», no dialog.
Linter (reads main.qml as text): TestMainShowsNoSecond — main.qml has no handler of paymentFailed any more (its
snackbar was the second display).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import shutil
import unittest

from .test_qml_whats_new_scenes import _Scenes, _DRIVER, _WALLET, UPDATE, ROOT, M3

REASON = 'No path found'


def _driver():
    d = _DRIVER
    for old, new in (
            # the wallet: the signal of a failed payment (QEWallet.paymentFailed: key, reason)
            ("class Wallet(QObject):\n    nameChanged = pyqtSignal()\n",
             "class Wallet(QObject):\n    nameChanged = pyqtSignal()\n"
             "    paymentFailed = pyqtSignal([str, str], arguments=['key', 'reason'])\n"),
            # the invoice of PaymentFlow: the key openInvoice(key) writes (QEInvoice.key)
            ("    walletChanged = pyqtSignal()\n\n    @pyqtProperty(QVariant, notify=walletChanged)\n    def wallet(self):\n"
             "        return None\n\n    @wallet.setter\n    def wallet(self, w):\n        pass\n\n\nclass InvoiceParser",
             "    walletChanged = pyqtSignal()\n    keyChanged = pyqtSignal()\n\n"
             "    @pyqtProperty(QVariant, notify=walletChanged)\n    def wallet(self):\n"
             "        return None\n\n    @wallet.setter\n    def wallet(self, w):\n        pass\n\n"
             "    @pyqtProperty(str, notify=keyChanged)\n    def key(self):\n        return getattr(self, '_key', '')\n\n"
             "    @key.setter\n    def key(self, k):\n        self._key = k\n        self.keyChanged.emit()\n\n\n"
             "class InvoiceParser"),
    ):
        assert d.count(old) == 1, old
        d = d.replace(old, new)
    return d


_MESSAGE = ("    property Component messageDialog: Component { Popup { property string title; property string iconName;\n"
            "                                                         property string text; objectName: 'stubMessage' } }\n")
assert _WALLET.count(_MESSAGE) == 1 and _WALLET.endswith('}\n')
_SCENE = _WALLET.replace(_MESSAGE, r'''
    // what the screen shows: the error dialogs asked of app.messageDialog, the snackbars asked of notificationPopup
    property var shown: []
    property Component messageDialog: Component { Popup { property string title; property string iconName;
                                                         property string text; objectName: 'stubMessage'
                                                         Component.onCompleted: app.shown.push(['dialog', text]) } }
    QtObject {
        id: notificationPopup
        function show(wallet, text) { app.shown.push(['snackbar', wallet, text]) }
    }
''')[:-2] + r'''
    function page(key) { view.paymentFlow.openInvoice(key); return state() }
    function failed(key, reason) {
        app.shown = []
        Daemon.currentWallet.paymentFailed(key, reason)
        return JSON.stringify({ shown: app.shown, top: stackView.currentItem ? stackView.currentItem.objectName : null,
                                topKey: stackView.currentItem && stackView.currentItem.invoice
                                    ? stackView.currentItem.invoice.key : null })
    }
}
'''


class TestOneFailureOneDisplay(_Scenes):

    def play(self, scene, steps, copy='wallet', **args):
        m3 = os.path.join(self.tmp, copy, 'electrum', 'gui', 'qml', 'components_m3')
        with open(os.path.join(m3, 'main.qml'), 'w', encoding='utf-8') as f:
            f.write(scene)
        data = tempfile.mkdtemp(prefix='payment-failed-data-')
        self.addCleanup(shutil.rmtree, data)
        args = dict({'notes': self.notes}, **args, steps=steps, data=data)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _driver(), m3, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=240)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        out = json.loads(lines[-1][5:])
        if 'error' in out:
            raise AssertionError('scene did not load: %r' % out['error'])
        print('PAYMENT-FAILED', json.dumps(out['results']))
        return out['results']

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

    def setUp(self):
        if not hasattr(type(self), 'r'):
            type(self).r = self.play(_SCENE, [
                ['q', ['open']],
                ['q', ['page', 'k1']], ['q', ['failed', 'k1', REASON]],      # on the page of the failed invoice
                ['q', ['page', 'k2']], ['q', ['failed', 'k1', REASON]],      # on the page of another invoice
                ['q', ['back']], ['q', ['failed', 'k1', REASON]],            # on the wallet's view
            ], keys=UPDATE)

    def test_on_the_page_of_the_invoice_the_dialog_only(self):
        self.assertEqual({'shown': [['dialog', REASON]], 'top': 'stubInvoicePage', 'topKey': 'k1'}, self.r[2])

    def test_on_another_invoices_page_the_snackbar_only(self):
        self.assertEqual({'shown': [['snackbar', 'w', 'Payment failed: ' + REASON]], 'top': 'stubInvoicePage',
                          'topKey': 'k2'}, self.r[4])

    def test_on_the_wallets_view_the_snackbar_only(self):
        self.assertEqual({'shown': [['snackbar', 'w', 'Payment failed: ' + REASON]], 'top': 'M3WalletMainView',
                          'topKey': None}, self.r[6])


class TestMainShowsNoSecond(unittest.TestCase):

    def test_main_qml_has_no_payment_failed_handler(self):
        """linter: reads main.qml as text — no handler of the wallet's paymentFailed (its snackbar was the second
        display of one failure)"""
        with open(os.path.join(M3, 'main.qml'), encoding='utf-8') as f:
            text = f.read()
        self.assertEqual([], re.findall(r'function onPaymentFailed\b', text))


if __name__ == '__main__':
    unittest.main()
