"""Platurum (BR-536; the rule of BR-138, track rtl-mirror): in Arabic and Persian the amount and the fiat value of the REAL
on-chain send confirmation (ConfirmTxDialog: the payment, the sweep and the channel opening open it) read "digits, then
unit" — "50 000 sat", "92.00 EUR", as in English — at the text sizes 100 % and 150 %; the two-line form a large text
size falls back to (btcLines, fiatLines: the unit below the digits) stands as in English too.

The scene is the confirmation scene of test_qml_fiat_show (ConfirmTxDialog over a stand-in finalizer built on the real
TxFeeSlider, the REAL QEConfig, the REAL QEFX over an FxThread whose cache the cell fills; offscreen Qt in a subprocess
with the app's Material style and Roboto, a 360 dp wide window), run with the language of the run (ar_SA, fa_IR: QEConfig
mirrors the app; en_UK, ru_RU: it does not), its window carrying the window's two LayoutMirroring lines CUT OUT of
main.qml as text (linter part: explain_money_scene.mirror_from_main_qml), as test_qml_rtl_invoice_amount does.

Where the expected values come from (outside the code under test): the order of the digits and the unit is a literal
rule of the brief (the unit right of the digits on one line; below them in the two-line form); the unit texts are the
config's base unit and the currency the cell chose ('sat', 'EUR'); the digits are computed by hand (50 000 sat; at a
MADE-UP rate of 184 000 EUR per bitcoin, 0.0005 BTC = 92.00 EUR); a centred pair that keeps its order stands where it
stands in English, so the Arabic and Persian x of the digits and of the unit equal the English run's (within 1 px);
the run is mirrored or not by its language (the amount block's own LayoutMirroring.enabled is read back, so an
unmirrored Arabic run cannot pass for a cured one); the line form is produced (50 000 sat at 100 % and at 150 %: one
line; a long amount at a rate that makes a long figure, at 150 % of a phone font of 2.0: two lines) and asserted, never
guarded on.
"""
import json
import re
import unittest

from .explain_money_scene import mirror_from_main_qml
from .test_qml_fiat_show import _HEAD, _run_light

TOL = 1.0
LANGUAGES = ('en_UK', 'ru_RU', 'ar_SA', 'fa_IR')
RTL = {'ar_SA', 'fa_IR'}
CCY = 'EUR'
RATE = '184000'                  # made-up EUR per bitcoin
SATS, SATS_DIGITS, FIAT_DIGITS = 50000, '50000', '9200'   # 50 000 sat; 0.0005 BTC x 184 000 = 92.00 EUR
LONG_SATS, LONG_RATE = 1234567890123, '98765432'           # a long amount and a long figure (the two-line form)
RUNS = {                         # name -> the text size (setting, phone font scale), the amount, the rate
    '100': (dict(setting=100, system=1.0), SATS, RATE),
    '150': (dict(setting=150, system=1.0), SATS, RATE),
    'long': (dict(setting=150, system=2.0), LONG_SATS, LONG_RATE),
}

# the scene: the window of test_qml_fiat_show with the window's mirroring of main.qml, the dialog, and the probe
_SCENE = _HEAD.replace('    id: app\n', '    id: app\n' + mirror_from_main_qml() + '\n', 1) + r'''
    ConfirmTxDialog { id: target; finalizer: theFinalizer; satoshis: theAmount }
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
    function box(it) {
        var p = it.mapToItem(null, 0, 0)
        var t = it.textFormat === Text.StyledText
            ? ('' + it.text).replace(/<[^>]*>/g, '').replace(/&nbsp;/g, ' ') : '' + it.text
        return { x: p.x, y: p.y, w: it.width, h: it.height, text: t, visible: it.visible }
    }
    // the amount block: the one-line amount (btcRow: the only item with `besideSize`), its digits (the StyledText
    // child) and its unit; the one-line fiat (fiatRow: the other child with `oneLine` and `amountText`), its figure and
    // its currency code (the child showing Daemon.fx.fiatCurrency); the two-line forms beside them (btcLines: the
    // stacked M3AmountText; fiatLines: the other M3AmountText)
    function measure() {
        var btc = find(target.contentItem, function (it) { return it.besideSize !== undefined })
        var block = btc.parent, fiat = null, btcLines = null, fiatLines = null
        for (var i = 0; i < block.children.length; i++) {
            var c = block.children[i]
            if (c !== btc && c.oneLine !== undefined && c.amountText !== undefined) fiat = c
            else if (c.stacked === true) btcLines = c
            else if (c.stacked === false) fiatLines = c
        }
        var digits = null, unit = null, figure = null, code = null
        for (var j = 0; j < btc.children.length; j++) {
            if (btc.children[j].textFormat === Text.StyledText) digits = btc.children[j]
            else if (btc.children[j].text !== undefined) unit = btc.children[j]
        }
        for (var k = 0; k < fiat.children.length; k++) {
            if (fiat.children[k].text === Daemon.fx.fiatCurrency) code = fiat.children[k]
            else if (fiat.children[k].text !== undefined) figure = fiat.children[k]
        }
        return JSON.stringify({ mirrored: block.LayoutMirroring.enabled,
            btcOneLine: btc.oneLine, btcRowVisible: btc.visible, btcLinesVisible: btcLines.visible,
            fiatOneLine: fiat.oneLine, fiatRowVisible: fiat.visible, fiatLinesVisible: fiatLines.visible,
            digits: box(digits), unit: box(unit), figure: box(figure), code: box(code),
            lineDigits: box(btcLines.amountItem), lineUnit: box(btcLines.unitItem),
            lineFigure: box(fiatLines.amountItem), lineCode: box(fiatLines.unitItem) })
    }
}
'''


def digits_of(text):
    return re.sub(r'[^0-9]', '', text)


class TestConfirmAmountReadsDigitsThenUnit(unittest.TestCase):
    """linter part (the window's two LayoutMirroring lines cut out of main.qml as text); the dialog, the config and the
    fiat object are the real ones"""

    @classmethod
    def setUpClass(cls):
        cls.geo, cls.outs = {}, []
        for language in LANGUAGES:
            for name, (size, sats, rate) in RUNS.items():
                out = _run_light('script', _SCENE, script=[['quote', rate], ['measure', name]], ccy=CCY, sats=sats,
                                 language=language, **size)
                cls.outs.append(out)
                cls.geo[(language, name)] = out['steps'][0]['state']
        print('BR-536 geo', json.dumps({'%s/%s' % k: v for k, v in cls.geo.items()}))

    def test_the_runs_are_what_they_say(self):
        """produced, not guarded: mirrored exactly in ar/fa; one line for 50 000 sat at 100 % and 150 %, two lines (the
        amount and the figure) for the long amount; the row shown exactly when its line form is one line"""
        for (language, name), g in self.geo.items():
            with self.subTest(language=language, run=name):
                one = name != 'long'
                self.assertEqual((language in RTL, one, one), (g['mirrored'], g['btcOneLine'], g['fiatOneLine']))
                self.assertEqual((one, not one, one, not one), (g['btcRowVisible'], g['btcLinesVisible'],
                                                                g['fiatRowVisible'], g['fiatLinesVisible']))

    def test_one_line_digits_then_unit(self):
        """the brief's rule: on one line the unit stands right of the digits (its left edge past their right edge),
        the currency code right of the figure"""
        for language in LANGUAGES:
            for name in ('100', '150'):
                g = self.geo[(language, name)]
                with self.subTest(language=language, run=name, line='amount'):
                    d, u = g['digits'], g['unit']
                    self.assertEqual((SATS_DIGITS, 'sat'), (digits_of(d['text']), u['text']))
                    self.assertGreaterEqual(u['x'] + TOL, d['x'] + d['w'])
                with self.subTest(language=language, run=name, line='fiat'):
                    f, c = g['figure'], g['code']
                    self.assertEqual((FIAT_DIGITS, CCY), (digits_of(f['text']), c['text']))
                    self.assertGreaterEqual(c['x'] + TOL, f['x'] + f['w'])

    def test_one_line_stands_where_it_stands_in_english(self):
        """a centred pair that keeps its order: the x of the digits, the unit, the figure and the code in ar, fa (and
        ru) equal en's"""
        for language in ('ru_RU', 'ar_SA', 'fa_IR'):
            for name in ('100', '150'):
                g, e = self.geo[(language, name)], self.geo[('en_UK', name)]
                for part in ('digits', 'unit', 'figure', 'code'):
                    with self.subTest(language=language, run=name, part=part):
                        self.assertAlmostEqual(e[part]['x'], g[part]['x'], delta=TOL)

    def test_two_lines_unit_below_the_digits(self):
        """the two-line form: the unit below the digits, the code below the figure, all where they stand in English"""
        for language in LANGUAGES:
            g, e = self.geo[(language, 'long')], self.geo[('en_UK', 'long')]
            for top, below, unit in (('lineDigits', 'lineUnit', 'sat'), ('lineFigure', 'lineCode', CCY)):
                with self.subTest(language=language, line=top):
                    d, u = g[top], g[below]
                    self.assertEqual(unit, u['text'])
                    self.assertGreaterEqual(u['y'] + TOL, d['y'] + d['h'])
                    self.assertAlmostEqual(e[top]['x'], d['x'], delta=TOL)
                    self.assertAlmostEqual(e[below]['x'], u['x'], delta=TOL)

    def test_no_errors(self):
        for out in self.outs:
            self.assertEqual((out['pythonErrors'], out['messages']), ([], []))


if __name__ == '__main__':
    unittest.main()
