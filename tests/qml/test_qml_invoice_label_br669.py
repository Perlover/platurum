"""BR-669 (track send-outcome, plan v2 D8): the optional label of an on-chain payment on the amount screen — the REAL
InvoicePage in its amount editing (the screen where the amount is typed in sat and in fiat): «Label (optional)» directly
below the fiat amount, prefilled with the URI's BIP21 `label`, and what it holds is what the page hands on
(takeLabel(): PaymentFlow.payOnchain puts it into the payment window's field — test_qml_labels_confirm_br657's linter;
typed and paid with the keyboard open: test_qml_keyboard_tap K26).

Behaviour: the scene of tests/qml/test_qml_keyboard_tap.py (the REAL InvoicePage in a copy of main.qml's column, the
stand-in on-chain invoice without an amount of test_qml_max_switch_swipe, offscreen Qt in a subprocess, Material style),
the stand-in given the URI's label (`bip21Label`) the cell sets. What a cell reads: the field shown, its text and its
label, the gap between the bottom of the amount pair (sat, then fiat) and the field's top, the page's labelFieldShown and
takeLabel().
Expected values: literals written here (the label 'Luke', the field's text 'Label (optional)', the gap of the editor's
column — m3.space8 = 8 dp, the design's value).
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


def _run(bip21):
    text = (_SCENE.replace('%SCREEN%', _INVOICE + _MEASURE).replace('%WIDTH%', str(WIDTH))
            .replace('%HEIGHT%', str(HEIGHT)).replace('%FREE%', str(FREE)).replace('%NAV%', str(NAV))
            .replace('%STATUS%', str(STATUS)))
    script = _swipe_script()
    assert script.count(_MESSAGE) == 1, 'the stand-in invoice changed'
    script = script.replace(_MESSAGE, _MESSAGE + "    @pyqtProperty(str, notify=invoiceChanged)\n"
                                                  "    def bip21Label(self): return args.get('bip21', '')\n")
    script = script[:script.index('results = []')] + "print('JSON ' + w.measureLabel(), flush=True)\nos._exit(0)\n"
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': 100, 'phone': 1.0, 'ru': [], 'gestures': [], 'max_sats': 0, 'bip21': bip21}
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


class TestTheLabelOnTheAmountScreen(unittest.TestCase):

    def test_directly_below_the_fiat_amount_prefilled_by_the_uri(self):
        self.assertEqual({'found': True, 'shown': True, 'text': 'Luke', 'label': 'Label (optional)', 'gap': 8,
                          'belowFiat': True, 'pageShown': True, 'taken': 'Luke'}, _run('Luke'))

    def test_no_uri_label_empty(self):
        r = _run('')
        self.assertEqual((True, '', ''), (r['shown'], r['text'], r['taken']))
