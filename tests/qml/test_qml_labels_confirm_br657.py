"""BR-657 (track labels, plan v2 Р4 + Q1, E3/E5 of the second check): the optional «Label» field of the REAL on-chain
payment window (ConfirmTxDialog.qml), under the amount.

Behaviour (TestLabelField, TestNoFieldForASweep): the confirmation scene of test_qml_fiat_show (the REAL ConfirmTxDialog
over a stand-in finalizer built on the real TxFeeSlider; offscreen Qt in a subprocess, Material style, a 360 dp window)
opened as the payment's factory opens it (labelShown, the URI's BIP21 label as the prefill, the invoice's message as
`labelDefault`), and as a sweep opens it (none of them). Steps: the window as opened; a real click into the field,
Ctrl+A and digits typed by real key events; the field emptied. What a cell reads: the field shown (every parent
visible), its text, the line under it, and what takeLabel() — the value PaymentFlow.payOnchain hands the finalizer —
returns.

Linter (reads a product file as text): TestPaymentFlowHandsTheLabel — PaymentFlow.qml's payOnchain opens the window with
the field (prefilled by the amount screen's label, else the URI's — BR-669) and hands takeLabel() to the finalizer before
signing, in both of its handlers (BR-665); the factory's behaviour on a device is S27's s27.send and s27.amount_label.
Expected values: literals written here (the URI's label 'Luke', the message 'Order 42', the digits typed).
"""
import os
import re
import unittest

from .test_qml_fiat_show import _HEAD, _run_light

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PAYMENT_FLOW = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'PaymentFlow.qml')

_TAIL = r'''
    Component.onCompleted: target.open()
    function find(item, test) {
        if (!item)
            return null
        if (test(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = find(kids[i], test)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return find(item.contentItem, test)
        return null
    }
    function fieldOf() { return find(target.contentItem, function(it) { return it.objectName === 'confirmTxLabelField' }) }
    function pointOf(name) {
        var f = fieldOf().field
        var p = f.mapToItem(null, f.width / 2, f.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    function clearField() { fieldOf().field.clear() }
    function measure() {
        var f = fieldOf()
        return JSON.stringify({ shown: !!f && shown(f), text: f ? f.text : null, under: f ? f.supportingText : null,
                                taken: target.takeLabel() })
    }
}
'''

_SCENE_PAY = _HEAD + r'''
    ConfirmTxDialog { id: target; finalizer: theFinalizer; satoshis: theAmount
                      labelShown: true; labelPrefill: 'Luke'; labelDefault: 'Order 42' }
''' + _TAIL

_SCENE_SWEEP = _HEAD + r'''
    ConfirmTxDialog { id: target; finalizer: theFinalizer; satoshis: theAmount }
''' + _TAIL


def _steps(out):
    return {s['name']: s['state'] for s in out['steps']}


class TestLabelField(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = _run_light('script', _SCENE_PAY, script=[
            ['measure', 'opened'], ['click', 'field'], ['type', '777'], ['measure', 'typed'],
            ['call', 'clearField'], ['measure', 'cleared']])
        cls.s = _steps(cls.out)

    def test_s1_opened_prefilled_by_the_uris_label(self):
        self.assertEqual({'shown': True, 'text': 'Luke', 'under': '', 'taken': 'Luke'}, self.s['opened'])

    def test_s1_typed_reaches_the_payment(self):
        self.assertEqual({'shown': True, 'text': '777', 'under': '', 'taken': '777'}, self.s['typed'])

    def test_s1_empty_shows_the_default_label_under_it(self):
        self.assertEqual({'shown': True, 'text': '', 'under': 'Order 42', 'taken': ''}, self.s['cleared'])

    def test_s1_the_window_says_nothing(self):
        self.assertEqual([], [m for m in self.out['messages'] if 'ConfirmTxDialog.qml' in m])


class TestNoFieldForASweep(unittest.TestCase):

    def test_s1_no_field_unless_the_payment_asks(self):
        out = _run_light('script', _SCENE_SWEEP, script=[['measure', 'opened']])
        self.assertFalse(_steps(out)['opened']['shown'])


class TestPaymentFlowHandsTheLabel(unittest.TestCase):
    """linter: PaymentFlow.qml as text"""

    def test_s1_pay_onchain_opens_the_field_and_hands_the_label_before_signing(self):
        with open(PAYMENT_FLOW, encoding='utf-8') as f:
            text = f.read()
        body = text[text.index('    function payOnchain(invoicedialog, invoice) {'):]
        body = body[:body.index('\n    }\n') + 6]
        for line in ('labelShown: true',
                     # BR-669 (track send-outcome plan v2 D8): the amount screen's label first, else the URI's
                     'labelPrefill: pageLabel ? invoicedialog.takeLabel() : invoice.bip21Label',
                     'labelDefault: invoice.message'):
            self.assertIn(line, body)
        # BR-665 (plan v2 D5): two handlers — a wallet that cannot complete alone (accepted) and the window that shows
        # the outcome (sendRequested); in both the label is handed first, before saveOrShow / sign / signAndSend
        for start in ('dialog.accepted.connect(function() {', 'dialog.sendRequested.connect(function() {'):
            handler = body[body.index(start):]
            handler = handler[:handler.index('\n        })\n')]
            first = re.search(r'dialog\.finalizer\.(\w+)', handler)
            self.assertEqual('label', first.group(1), start)
            self.assertIn('dialog.finalizer.label = dialog.takeLabel()', handler)
