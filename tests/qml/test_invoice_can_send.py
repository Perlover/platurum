"""Platurum, track invoice-can-send (BR-286, plan v2 D3, Q2): PaymentFlow's «Pay on-chain instead?» compares the amount
with the INVOICE's «Can send» (what one channel can send for an invoice without the MPP bit), not with the wallet's.
Track pay-msat (BR-310, plan v1 D1): doPay no longer compares itself — it asks the invoice (QEInvoice.aboveLightningCanSend,
the comparison in msat in Python: tests/qml/test_pay_msat.py); the scene's invoice answers by a stub, and its whole-sat
fields say the OPPOSITE, so a doPay back on the sat comparison goes red.

linter: the function doPay is cut out of PaymentFlow.qml AS TEXT and run in a small scene (the registered Invoice type
for its enum, an invoice and a wallet as plain objects, a recording message dialog and payOnchain) in a subprocess.
Expected values: literals (the question's text, the recorded calls).
"""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')


def do_pay_from_payment_flow():
    """linter: the function doPay of PaymentFlow.qml, cut out as text"""
    src = open(os.path.join(M3, 'PaymentFlow.qml'), encoding='utf-8').read()
    start = src.index('    function doPay(invoicedialog, invoice) {')
    end = src.index('\n    }\n', start) + len('\n    }\n')
    return src[start:end]


_DRIVER = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
args = json.loads(sys.argv[2])
from PyQt6.QtCore import QObject, QUrl, pyqtProperty, QVariant
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
app = QGuiApplication(sys.argv[:1])
from electrum.gui.qml.qetypes import QEAmount
qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')
from electrum.gui.qml.qeinvoice import QEInvoice
qmlRegisterType(QEInvoice, 'org.electrum', 1, 0, 'Invoice')

class Daemon(QObject):
    @pyqtProperty(QVariant, constant=True)
    def currentWallet(self):
        return {'lightningCanSend': {'satsInt': args['wallet']}}

engine = QQmlEngine()
daemon = Daemon()
engine.rootContext().setContextProperty('Daemon', daemon)
c = QQmlComponent(engine)
c.setData(args['scene'].encode(), QUrl.fromLocalFile(args['m3'] + '/scene.qml'))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.exit(0)
out = {}
for case in args['cases']:
    out[case['name']] = json.loads(w.run(case['amount'], case['invoice'], case['above'], case['kind']))
print('JSON ' + json.dumps(out))
'''

_SCENE = r'''
import QtQuick
import org.electrum
Item {
    id: mainView
    property var log: []
    QtObject {
        id: app
        property var messageDialog: ({ createObject: function(parent, props) {
            mainView.log.push('ask: ' + props.title)
            return { accepted: { connect: function(f) {} }, open: function() {} } } })
    }
    function payOnchain(dialog, invoice) { log.push('chain') }
%DOPAY%
    // kind: 'ln' (a Lightning invoice with a fallback address), 'nofallback' (without one), 'chain' (on-chain)
    function run(amount, figure, above, kind) {
        log = []
        var inv = { invoiceType: kind === 'chain' ? Invoice.OnchainInvoice : Invoice.LightningInvoice,
                    payableAddress: kind === 'nofallback' ? '' : 'tb1qfallback',
                    amountOverride: { isEmpty: true, satsInt: 0 }, amount: { satsInt: amount },
                    lightningCanSend: { satsInt: figure },
                    aboveLightningCanSend: function() { return above },
                    payLightningInvoice: function() { mainView.log.push('ln') } }
        doPay(null, inv)
        return JSON.stringify(log)
    }
}
'''


class TestPayOnChainInstead(unittest.TestCase):
    """linter (reads PaymentFlow.qml as text): the question follows the invoice's figure"""

    @classmethod
    def setUpClass(cls):
        scene = _SCENE.replace('%DOPAY%', do_pay_from_payment_flow())
        # BR-310 (plan pay-msat v1 D1): the invoice's own answer decides; its whole-sat fields say the opposite (equal: the
        # old rule paid over Lightning; above: the old rule asked)
        a = dict(m3=M3, scene=scene, wallet=110_000,
                 cases=[dict(name='above', amount=60_000, invoice=60_000, above=True, kind='ln'),
                        dict(name='within', amount=80_000, invoice=60_000, above=False, kind='ln'),
                        dict(name='chain', amount=80_000, invoice=60_000, above=True, kind='chain'),
                        dict(name='nofallback', amount=80_000, invoice=60_000, above=True, kind='nofallback')])
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, json.dumps(a)], capture_output=True, text=True,
                              env=env, timeout=300, cwd=ROOT)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        cls.out = json.loads(lines[-1][5:])
        if 'error' in cls.out:
            raise AssertionError('scene did not load: ' + cls.out['error'])

    def test_above_the_invoices_figure_asks(self):
        """linter (doPay cut out of PaymentFlow.qml as text): the invoice answers «above its figure» (equal whole sat) —
        asked"""
        self.assertEqual(['ask: Insufficient balance to pay over Lightning. Pay on-chain instead?'], self.out['above'])

    def test_within_it_pays_over_lightning(self):
        """linter (doPay cut out of PaymentFlow.qml as text): the invoice answers «within» (more whole sat) — paid over
        Lightning"""
        self.assertEqual(['ln'], self.out['within'])

    def test_an_onchain_invoice_is_paid_on_chain(self):
        """linter (doPay cut out of PaymentFlow.qml as text), BR-310 acceptance 3: an on-chain invoice — paid on-chain, no
        question (the dispatch unchanged)"""
        self.assertEqual(['chain'], self.out['chain'])

    def test_without_a_fallback_address_never_asks(self):
        """linter (doPay cut out of PaymentFlow.qml as text), BR-310 acceptance 3: a Lightning invoice without a fallback
        address is paid over Lightning even when it answers «above» — the answer is read only under the condition"""
        self.assertEqual(['ln'], self.out['nofallback'])
