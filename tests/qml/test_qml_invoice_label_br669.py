"""BR-669 (track send-outcome, plan v2 D8): the optional label of an on-chain payment on the amount screen — the REAL
InvoicePage in its amount editing (the screen where the amount is typed in sat and in fiat): «Label (optional)» below the
fiat amount — directly below it, or, while Max is on and its explanation shown, below that explanation (review 1 B-N2:
the explanation of Max stays right under the amount) —, prefilled with the URI's BIP21 `label`, and what it holds is what
the page hands on (takeLabel(): PaymentFlow.payOnchain puts it into the payment window's field —
test_qml_labels_confirm_br657's linter; typed and paid with the keyboard open: test_qml_keyboard_tap K26). An invoice
paid by Lightning has no such field (review 1 B-P2).

Behaviour: the scene of tests/qml/test_qml_keyboard_tap.py (the REAL InvoicePage in a copy of main.qml's column, the
stand-in on-chain invoice without an amount of test_qml_max_switch_swipe, offscreen Qt in a subprocess, Material style),
the stand-in given the URI's label (`bip21Label`) the cell sets, the invoice's type the cell sets (on-chain or
Lightning), and the explanation of Max (`maxAmountMessage`, sent by its updateMaxAmount as QEInvoice's estimate sends
it; Max turned on as its switch's toggle does). What a cell reads: the field shown, its text and its label, the gap
between the bottom of the amount pair (sat, then fiat) and the field's top, the page's labelFieldShown and takeLabel();
with Max on: the explanation's card shown, its text, the gap from the amount pair to the card and from the card to the
field.
Expected values: literals written here (the label 'Luke', the field's text 'Label (optional)', the explanation's text,
the gap of the editor's column — m3.space8 = 8 dp, the design's value — between the amount pair, the explanation of Max
and the field, in the order of the design: amount, fiat, the explanation of Max, the label).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .test_qml_keyboard_tap import _SCENE, _INVOICE, _swipe_script, WIDTH, HEIGHT, FREE, NAV, STATUS, ROOT, M3

_MESSAGE = "    @pyqtProperty(str, notify=invoiceChanged)\n    def message(self): return ''\n"

_MEASURE = r'''
    function measureLabel() {
        var lf = _all(page, function(x) { return x.objectName === 'invoiceLabelField' }, [])[0]
        if (!lf)
            return JSON.stringify({ found: false })
        var af = _field()
        var shownAll = function(it) { for (; it; it = it.parent) if (!it.visible) return false; return true }
        var top = lf.mapToItem(page, 0, 0).y
        var pairBottom = af.mapToItem(page, 0, af.height).y
        var fiatBottom = af.fiatfield.mapToItem(page, 0, af.fiatfield.height).y
        return JSON.stringify({ found: true, shown: shownAll(lf), text: lf.text, label: lf.label,
                                gap: Math.round(top - pairBottom), belowFiat: fiatBottom <= top,
                                pageShown: page.labelFieldShown, taken: page.takeLabel() })
    }
'''


_MAX_MEASURE = r'''
    // Max turned on as its switch's toggle does (the stand-in's updateMaxAmount then sends the explanation)
    function maxOn() {
        var sw = _all(page, function(x) { return x.text === 'Max' && x.checkable !== undefined
                                                 && x.indicator !== undefined }, [])[0]
        sw.toggle()
        sw.toggled()
    }
    function measureMax() {
        var lf = _all(page, function(x) { return x.objectName === 'invoiceLabelField' }, [])[0]
        var card = _all(page, function(x) { return x.objectName === 'invoiceMaxAmountCard' }, [])[0]
        if (!lf || !card)
            return JSON.stringify({ found: false })
        var af = _field()
        var shownAll = function(it) { for (; it; it = it.parent) if (!it.visible) return false; return true }
        var note = _all(card, function(x) { return x.text !== undefined && x.font !== undefined && x.text !== '' }, [])[0]
        var pairBottom = af.mapToItem(page, 0, af.height).y
        var fiatBottom = af.fiatfield.mapToItem(page, 0, af.fiatfield.height).y
        var cardTop = card.mapToItem(page, 0, 0).y
        var cardBottom = card.mapToItem(page, 0, card.height).y
        var labelTop = lf.mapToItem(page, 0, 0).y
        return JSON.stringify({ found: true, cardShown: shownAll(card), note: note ? note.text : null,
                                cardGap: Math.round(cardTop - pairBottom), labelGap: Math.round(labelTop - cardBottom),
                                belowFiat: fiatBottom <= labelTop, labelShown: shownAll(lf) })
    }
'''

_TYPE = "    def invoiceType(self): return 0\n"
_ESTIMATE = "        self._override.satsInt = args['max_sats']\n"


def _run(bip21, lightning=False, max_note=''):
    text = (_SCENE.replace('%SCREEN%', _INVOICE + _MEASURE + _MAX_MEASURE).replace('%WIDTH%', str(WIDTH))
            .replace('%HEIGHT%', str(HEIGHT)).replace('%FREE%', str(FREE)).replace('%NAV%', str(NAV))
            .replace('%STATUS%', str(STATUS)))
    script = _swipe_script()
    assert script.count(_MESSAGE) == 1 and script.count(_TYPE) == 1 and script.count(_ESTIMATE) == 1, \
        'the stand-in invoice changed'
    script = script.replace(_MESSAGE, _MESSAGE + "    @pyqtProperty(str, notify=invoiceChanged)\n"
                                                  "    def bip21Label(self): return args.get('bip21', '')\n"
                                                  "    maxAmountMessage = pyqtSignal([str], arguments=['message'])\n")
    # the invoice's type the cell sets: 0 on-chain (the stand-in's own), 1 Lightning (Invoice.LightningInvoice)
    script = script.replace(_TYPE, "    def invoiceType(self): return args.get('invoice_type', 0)\n")
    # the estimate of Max sends its explanation, as QEInvoice.updateMaxAmount → maxAmountMessage
    script = script.replace(_ESTIMATE, _ESTIMATE + "        if args.get('max_note'):\n"
                                                   "            self.maxAmountMessage.emit(args['max_note'])\n")
    tail = "print('JSON ' + w.measureLabel(), flush=True)\nos._exit(0)\n"
    if max_note:
        tail = ("w.maxOn()\nt0 = time.monotonic()\nwhile time.monotonic() - t0 < 0.5:\n"
                "    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)\n    time.sleep(0.005)\n"
                "print('JSON ' + w.measureMax(), flush=True)\nos._exit(0)\n")
    script = script[:script.index('results = []')] + tail
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': 100, 'phone': 1.0, 'ru': [], 'gestures': [], 'max_sats': 0, 'bip21': bip21,
                'invoice_type': 1 if lightning else 0, 'max_note': max_note}
        proc = subprocess.run([sys.executable, '-c', script, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=600, cwd=ROOT)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


NOTE = 'Could not spend max: a security reserve was kept for your Lightning channels.'


class TestTheLabelOnTheAmountScreen(unittest.TestCase):

    def test_directly_below_the_fiat_amount_prefilled_by_the_uri(self):
        self.assertEqual({'found': True, 'shown': True, 'text': 'Luke', 'label': 'Label (optional)', 'gap': 8,
                          'belowFiat': True, 'pageShown': True, 'taken': 'Luke'}, _run('Luke'))

    def test_no_uri_label_empty(self):
        r = _run('')
        self.assertEqual((True, '', ''), (r['shown'], r['text'], r['taken']))

    def test_with_max_its_explanation_stays_under_the_amount(self):  # review 1 B-N2
        self.assertEqual({'found': True, 'cardShown': True, 'note': NOTE, 'cardGap': 8, 'labelGap': 8, 'belowFiat': True,
                          'labelShown': True}, _run('', max_note=NOTE))

    def test_a_lightning_invoice_has_no_label_field(self):  # review 1 B-P2
        r = _run('', lightning=True)
        self.assertEqual((True, False, False), (r['found'], r['shown'], r['pageShown']), r)
