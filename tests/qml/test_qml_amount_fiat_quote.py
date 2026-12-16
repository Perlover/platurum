"""Platurum, track amount-fiat-quote (BR-384, BR-388, BR-387; plan v2 + edits F1-F6 of its check).

Behaviour, offscreen Qt in a subprocess: the light driver of tests/qml/test_qml_fiat_show.py (the app's Material style,
Roboto, PT Mono, the REAL QEConfig, the REAL QEFX over an FxThread whose cache the cell fills, a quote sent with the
signal QEFX sends) and its place 'script': the steps of a cell in order — a quote at a rate, its death, fiat off and
on, a click, keys typed one by one, Return, a call of the scene, a measure. The places, each the REAL file:
- TestAQuoteNeverMovesTheAmount (BR-384, plan D1.1-D1.3): controls/M3AmountField.qml in a 360 dp window — a quote
  while the fiat field has the focus (typed into, read-only, or the bitcoin field focused), focus leaving, Return, the
  quote dying in both orders of the field's `enabled` binding and its quote handler (the order is read from the
  scene's own log of the field), the quote coming back, an amount written by the app while the fiat field has the
  focus (typed into, then typed into again; read-only), a change of the look after another parse.
- TestTheFiatFigureIsWhole (BR-388, plan D2): the same control at x3 (150 % x 2.0) in the page column (328) and the
  dialog column (264), and at x2 (100 % x 2.0): the figure drawn whole — the first glyph not left of the text area,
  the end not right of it (TextField.positionToRectangle, which follows the field's scroll), the currency code below
  or beside, the font not below its size at 100 %, the field as tall with a long figure as with a short one; at 100 %
  (phone 1.0 and 0.85, both columns) the fiat row against the row of the base built in the same scene (a second
  implementation: controls/M3AmountField.qml of 10ed764a5, its fiat RowLayout without the input logic): BR-619 (track
  amount-btc) — its x, y, height, font and code's line as that row's; the field as wide as the bitcoin field, P =
  min(320, the column less 2 x 8 and the wider of the unit and the code), its code 8 px after it in a column as wide as
  the wider of the two.
- TestMaxConfirmation (BR-387, plan D3): the confirmation scene of test_qml_fiat_show (ConfirmTxDialog over a stand-in
  finalizer built on the real TxFeeSlider) with a MAX amount — without a figure and with an estimate — not valid, then
  valid, then not valid again.

Expected values: literals computed by hand. Amounts in sat (the config's base unit sat); a fiat value is the amount
over the sats of a bitcoin times a MADE-UP rate, two decimals (USD, RUB, CZK per bitcoin below); the sats the fiat
field gives are the typed fiat over the rate times the sats of a bitcoin, rounded to a whole sat. The bitcoin field's
text is parsed back by the cell itself (its digits, no separators). Sizes: the field's font is bodyLarge, 16 px at
100 % (the design's value), times the text size. No cell reads a product file as text.
"""
import re
import unittest

from .test_qml_fiat_show import _HEAD, _SCENE_CONFIRM, _run_light

USD, RUB, CZK = 'USD', 'RUB', 'CZK'
BODY_LARGE = 16       # the field's font at 100 % (M3 bodyLarge)
X3 = dict(setting=150, system=2.0)
X2 = dict(setting=100, system=2.0)

# the field scene: the control in a column of `col` (x 16), its fiat field's events logged; the base fiat row as a
# reference below it (only for the 100 % cell)
_SCENE_FIELD = _HEAD + r'''
    property var log: []
    property int handOuts: 0
    ColumnLayout {
        id: column
        x: 16
        width: args_col
        spacing: 24
        M3AmountField { id: target; Layout.fillWidth: true }
        // the fiat row of controls/M3AmountField.qml on 10ed764a5 (lines 264-323, without the input logic)
        RowLayout {
            id: before
            Layout.fillWidth: true
            visible: args_reference
            spacing: m3.space8
            TextField {
                id: beforeField
                Layout.fillWidth: true
                Layout.maximumWidth: 320
                Material.containerStyle: Material.Outlined
                font.pixelSize: m3.textStyle('bodyLarge').size
                font.family: FixedFont
                placeholderText: qsTranslate('FiatField', 'Amount')
                text: target.fiatText
            }
            M3Text {
                id: beforeUnit
                Layout.fillWidth: true
                role: 'bodyLarge'
                color: m3.surfaceVariantOn
                text: Daemon.fx.fiatCurrency
            }
        }
    }
    Connections {
        target: target.fiatfield
        function onTextChanged() { app.log.push('text:' + target.fiatfield.text + ':' + target.fiatfield.activeFocus) }
        function onEnabledChanged() { app.log.push('enabled:' + target.fiatfield.enabled) }
        function onActiveFocusChanged() { app.log.push('focus:' + target.fiatfield.activeFocus) }
    }
    Connections {
        target: target.btcfield
        function onTextAsSatsChanged() {
            app.handOuts++
            app.log.push('handout:' + (target.textAsSats ? target.textAsSats.satsInt : 'none'))
        }
    }
    function setSats(s) { target.text = s }
    function setReadOnly(v) { target.readOnly = v }
    function clearLog() { app.log = []; app.handOuts = 0 }
    function externalParse() { Config.unitsToSats('5') }     // another field's parse: deletes the object textAsSats held
    function setColumn(w) { column.width = w }
    function pointOf(name) {
        var f = name === 'fiat' ? target.fiatfield : target.btcfield
        var p = f.mapToItem(null, f.width / 2, f.height / 2)
        return JSON.stringify([p.x, p.y])
    }
    function unitOf(field) {
        var kids = field.parent.children
        for (var i = 0; i < kids.length; i++)
            if (kids[i] !== field && kids[i].text !== undefined)
                return kids[i]
        return null
    }
    // the style's floating label of a field (the placeholder item: it has `largestHeight`): its drawn top and bottom
    // in the field (scaled about its left middle), and the top of the field's text line
    function labelOf(f) {
        var kids = f.children
        for (var i = 0; i < kids.length; i++) {
            var k = kids[i]
            if (k.largestHeight !== undefined) {
                var mid = k.y + k.height / 2
                return { top: mid - k.height * k.scale / 2, bottom: mid + k.height * k.scale / 2,
                         textTop: f.cursorRectangle.y, largest: k.largestHeight, height: k.height, scale: k.scale }
            }
        }
        return null
    }
    function geo(f, u, origin) {
        var p = f.mapToItem(origin, 0, 0), q = u.mapToItem(origin, 0, 0)
        return { x: p.x, y: p.y, w: f.width, h: f.height, lp: f.leftPadding, rp: f.rightPadding, px: f.font.pixelSize,
                 first: f.positionToRectangle(0).x, end: f.positionToRectangle(f.length).x,
                 ux: q.x, uy: q.y, uw: u.width, uh: u.height, utext: u.text, label: labelOf(f) }
    }
    function measure() {
        var a = target.textAsSats
        var f = target.fiatfield
        return JSON.stringify({ fiat: f.text, fiatFocus: f.activeFocus, fiatEnabled: f.enabled,
            sats: a ? a.satsInt : null, btc: target.btcfield.text, log: app.log, handOuts: app.handOuts,
            fiatReadOnly: f.readOnly, geo: geo(f, unitOf(f), f.parent), colW: column.width,
            // BR-619 (track amount-btc): the units' own widths (Qt's measure of their texts) and the bitcoin field's
            units: { sat: unitOf(target.btcfield).implicitWidth, code: unitOf(f).implicitWidth,
                     btcW: target.btcfield.width },
            ref: args_reference ? geo(beforeField, beforeUnit, before) : null })
    }
}
'''


def field(script, ccy=USD, col=328, reference=False, **extra):
    scene = (_SCENE_FIELD.replace('args_col', str(col))
             .replace('args_reference', 'true' if reference else 'false'))
    out = _run_light('script', scene, script=script, ccy=ccy, **extra)
    return out, {s['name']: s['state'] for s in out['steps']}


def digits(text):
    """the cell's own parse of the bitcoin field's text in sat: its digits"""
    return int(re.sub(r'[^0-9]', '', text)) if re.search(r'[0-9]', text) else None


def seen(st):
    return st['fiat'], st['sats'], st['fiatFocus']


class TestAQuoteNeverMovesTheAmount(unittest.TestCase):
    """BR-384, plan v2 D1: a quote never moves the amount or the text in the focused fiat field"""

    @classmethod
    def setUpClass(cls):
        typed = [['quote', '100000'], ['click', 'fiat'], ['type', '1.2']]
        cls.k1 = field(typed + [['measure', 'typed'], ['quote', '100400'], ['measure', 'quote'], ['return'],
                                ['measure', 'return'], ['click', 'btc'], ['measure', 'left']])
        cls.k3 = field([['quote', '100000'], ['click', 'btc'], ['type', '1500'], ['measure', 'typed'],
                        ['quote', '100400'], ['measure', 'quote']])
        cls.k6 = field(typed + [['quote', '100400'], ['type', '1.2'], ['measure', 'retyped'], ['click', 'btc'],
                                ['measure', 'left']])
        cls.ro = field([['quote', '100000'], ['call', 'setSats', '1234'], ['call', 'setReadOnly', True],
                        ['measure', 'written'], ['click', 'fiat'], ['measure', 'focused'], ['quote', '100400'],
                        ['measure', 'quote'], ['click', 'btc'], ['measure', 'left']])
        died = [['call', 'clearLog'], ['dies', '100000'], ['measure', 'died'], ['quote', '100400'], ['measure', 'back']]
        cls.k5a = field(typed + died)
        cls.k5b = field([['quote', '100000'], ['toggle', '100000'], ['click', 'fiat'], ['type', '1.2']] + died)
        cls.k15 = field(typed + [['call', 'setSats', '1234'], ['measure', 'written'], ['type', '2'],
                                 ['measure', 'retyped']])
        cls.k15ro = field([['quote', '100000'], ['call', 'setReadOnly', True], ['click', 'fiat'],
                           ['call', 'setSats', '1234'], ['measure', 'written']])
        cls.k16 = field(typed + [['call', 'clearLog'], ['call', 'externalParse'], ['call', 'setColumn', 300],
                                 ['measure', 'look']])

    def test_k1_a_quote_while_typing_in_fiat(self):
        # 1.2 USD at 100 000 USD/BTC: 1.2 / 100 000 x 10^8 = 1200 sat; the quote 100 400 leaves the text and the sats;
        # Return keeps the focus and writes nothing (E8)
        _, s = self.k1
        self.assertEqual({n: seen(s[n]) for n in ('typed', 'quote', 'return')},
                         {'typed': ('1.2', 1200, True), 'quote': ('1.2', 1200, True), 'return': ('1.2', 1200, True)})

    def test_k2_the_fiat_follows_when_the_focus_leaves(self):
        # 1200 sat at 100 400 USD/BTC: 1200 x 100 400 / 10^8 = 1.2048 -> 1.20
        _, s = self.k1
        self.assertEqual((seen(s['left']), digits(s['left']['btc'])), (('1.20', 1200, False), 1200))

    def test_k3_a_quote_while_typing_in_bitcoin(self):
        _, s = self.k3
        got = {n: (s[n]['btc'], s[n]['sats'], s[n]['fiat']) for n in ('typed', 'quote')}
        # 1500 sat at 100 000 USD/BTC = 1.50; at 100 400 = 1.506 -> 1.51 (the fiat follows, the sats stay as typed)
        self.assertEqual(got, {'typed': ('1500', 1500, '1.50'), 'quote': ('1500', 1500, '1.51')})

    def test_k6_the_persons_own_translation_after_a_missed_quote(self):
        # typed again at 100 400: 1.2 / 100 400 x 10^8 = 1195.2 -> 1195 sat; leaving the field rewrites nothing
        _, s = self.k6
        self.assertEqual({n: seen(s[n]) for n in ('retyped', 'left')},
                         {'retyped': ('1.2', 1195, True), 'left': ('1.2', 1195, False)})

    def test_k1ro_a_read_only_field_with_the_focus(self):
        # E3: 1234 sat at 100 000 = 1.234 -> 1.23; at 100 400 = 1.2389 -> 1.24 once the focus leaves
        _, s = self.ro
        self.assertEqual({n: seen(s[n]) for n in ('written', 'focused', 'quote', 'left')},
                         {'written': ('1.23', 1234, False), 'focused': ('1.23', 1234, True),
                          'quote': ('1.23', 1234, True), 'left': ('1.24', 1234, False)})

    def _died(self, run):
        _, s = run
        return {n: (s[n]['fiat'], s[n]['fiatEnabled'], s[n]['fiatFocus'], s[n]['sats']) for n in ('died', 'back')}

    def test_k5a_the_quote_dies_with_the_focus(self):
        # the binding first (F2: `enabled` false is logged before the field's text is written); back: 1.20, no focus
        self.assertEqual(self._died(self.k5a), {'died': ('', False, False, 1200), 'back': ('1.20', True, False, 1200)})

    def test_k5b_the_quote_dies_with_the_focus_handler_first(self):
        self.assertEqual(self._died(self.k5b), {'died': ('', False, False, 1200), 'back': ('1.20', True, False, 1200)})

    def test_f2_the_two_orders_are_the_two_orders(self):
        # the precondition of K5a / K5b, from the scene's log of the step where the quote dies: the first event of
        # the field's text against its `enabled` false
        def order(run):
            log = run[1]['died']['log']
            t = next((i for i, e in enumerate(log) if e.startswith('text:')), None)
            e = log.index('enabled:false') if 'enabled:false' in log else None
            if t is None or e is None:
                return 'missing: ' + ' '.join(log)
            return 'enabled first' if e < t else 'text first'
        self.assertEqual((order(self.k5a), order(self.k5b)), ('enabled first', 'text first'))

    def test_k15_an_amount_written_by_the_app_while_the_fiat_field_has_the_focus(self):
        # F1: 1234 sat at 100 000 = 1.23 at once, the amount handed out exactly as written, the text parses to it
        _, s = self.k15
        st = s['written']
        self.assertEqual((seen(st), digits(st['btc'])), (('1.23', 1234, True), 1234))

    def test_k15_typed_into_again_after_the_apps_write(self):
        # F4 (review B, PROOF-2): the app's write lets its latch go — the person's next key is translated again:
        # 2 USD at 100 000 USD/BTC = 2 / 100 000 x 10^8 = 2000 sat
        _, s = self.k15
        st = s['retyped']
        self.assertEqual((seen(st), digits(st['btc'])), (('2', 2000, True), 2000))

    def test_k15ro_an_amount_written_by_the_app_into_a_read_only_fiat_field_with_the_focus(self):
        # E3 + D1.3 (review A, PROOF-1; Max on the invoice page, LNURL): 1234 sat at 100 000 USD/BTC = 1.234 -> 1.23
        # at once, the amount handed out exactly as written, the text parses to it; the field read-only and focused
        _, s = self.k15ro
        st = s['written']
        self.assertEqual((seen(st), digits(st['btc']), st['fiatReadOnly']), (('1.23', 1234, True), 1234, True))

    def test_k16_the_same_amount_after_another_parse_and_a_change_of_the_look(self):
        # F3: the precondition, from the scene's log of textAsSats: the other parse deleted the object it held (none),
        # then the width change handed the amount out again (a parse in _update) — the same 1200
        _, s = self.k16
        st = s['look']
        handouts = [e for e in st['log'] if e.startswith('handout:')]
        self.assertEqual((seen(st), handouts, st['colW']),
                         (('1.2', 1200, True), ['handout:none', 'handout:1200'], 300))

    def test_no_errors(self):
        for run in (self.k1, self.k3, self.k6, self.ro, self.k5a, self.k5b, self.k15, self.k15ro, self.k16):
            self.assertEqual((run[0]['pythonErrors'], run[0]['messages']), ([], []))


def whole(g):
    """the figure inside the field's text area: the first glyph not left of it, the end not right of it
    (positionToRectangle: in the text area's coordinates, less the field's scroll)"""
    return g['first'] >= -0.5 and g['end'] <= g['w'] - g['lp'] - g['rp'] + 0.5


class TestTheFiatOfBitcoinsTyped(unittest.TestCase):
    """BR-618 (track amount-btc, plan v2 F1f + check E3): bitcoins typed into the sat field (ru: «0,0015», en:
    «0.0015», keys one by one) — the fiat field shows the fiat of 150 000 sat at the made-up rate 2 000 000 CZK/BTC:
    150 000 / 100 000 000 x 2 000 000 = 3000.00 (by hand), with the language's decimal sign"""

    @classmethod
    def setUpClass(cls):
        cls.runs = {lang: field([['quote', '2000000'], ['click', 'btc'], ['type', typed], ['measure', 'm']],
                                ccy=CZK, language=lang)[1]['m']
                    for lang, typed in (('ru_RU', '0,0015'), ('en_UK', '0.0015'))}

    def test_the_fiat_of_150000_sat(self):
        for lang, fiat in (('ru_RU', '3000,00'), ('en_UK', '3000.00')):
            with self.subTest(language=lang):
                st = self.runs[lang]
                self.assertEqual((fiat, 150000), (st['fiat'], st['sats']))


class TestTheFiatFigureIsWhole(unittest.TestCase):
    """BR-388, plan v2 D2"""

    @classmethod
    def setUpClass(cls):
        cls.page_usd = field([['quote', '100000'], ['call', 'setSats', '1840000'], ['measure', 'm']], **X3)
        cls.page_rub = field([['quote', '1000000'], ['call', 'setSats', '19999999'], ['measure', 'm']], ccy=RUB, **X3)
        cls.x2 = field([['quote', '100000000'], ['call', 'setSats', '1000000000'], ['measure', 'm']], **X2)
        cls.dialog = field([['quote', '1000000'], ['call', 'setSats', '184000'], ['measure', 'short'],
                            ['call', 'setSats', '19999999'], ['measure', 'long']], ccy=RUB, col=264, **X3)
        cls.typed = field([['quote', '1000000'], ['click', 'fiat'], ['type', '199999.99'], ['measure', 'm']],
                          ccy=RUB, col=264, **X3)
        cls.at100 = {(col, phone): field([['quote', '2000000'], ['call', 'setSats', '150000'], ['measure', 'm']],
                                         ccy=CZK, col=col, reference=True, setting=100, system=phone)
                     for col in (328, 264) for phone in (1.0, 0.85)}

    def _check(self, g, text, fiat, below, size):
        """the figure's text, whole; the code below the field (or beside it); the font size (or its bounds)"""
        got = (fiat, whole(g), g['uy'] >= g['y'] + g['h'] if below else g['uy'] < g['y'] + g['h'],
               g['ux'] + g['uw'] <= g['colW'] + 0.5 if 'colW' in g else True)
        self.assertEqual(got, (text, True, True, True), g)
        if isinstance(size, int):
            self.assertEqual(g['px'], size)
        else:
            self.assertTrue(size[0] <= g['px'] < size[1], (g['px'], size))

    def _g(self, run, name='m'):
        st = run[1][name]
        g = dict(st['geo'], colW=st['colW'])
        return g, st

    def test_k11_x3_page_column(self):
        # 1 840 000 sat at 100 000 USD = 1840.00; 19 999 999 sat at 1 000 000 RUB = 199999.99; the full size 16 x 3
        for run, text in ((self.page_usd, '1840.00'), (self.page_rub, '199999.99')):
            with self.subTest(text=text):
                g, st = self._g(run)
                self._check(g, text, st['fiat'], True, 3 * BODY_LARGE)

    def test_k11b_x2_page_column_a_long_figure_beside_its_code(self):
        # 1 000 000 000 sat at 100 000 000 USD = 1000000000.00 (13 glyphs): the code beside, the font fitted
        g, st = self._g(self.x2)
        self._check(g, '1000000000.00', st['fiat'], False, (BODY_LARGE, 2 * BODY_LARGE))

    def test_k11c_x3_dialog_column(self):
        g, st = self._g(self.dialog, 'long')
        self._check(g, '199999.99', st['fiat'], True, (BODY_LARGE, 3 * BODY_LARGE))

    def test_k13_typed_with_the_focus(self):
        g, st = self._g(self.typed)
        self.assertEqual(st['fiatFocus'], True)
        self._check(g, '199999.99', st['fiat'], True, (BODY_LARGE, 3 * BODY_LARGE))
        self.assertEqual(st['sats'], 19999999)

    def test_k14_the_field_holds_its_height(self):
        # 184 000 sat at 1 000 000 RUB = 1840.00 (full size) and 199999.99 (fitted): the same height, the code as low
        (short, s1), (long, s2) = self._g(self.dialog, 'short'), self._g(self.dialog, 'long')
        self.assertEqual((s1['fiat'], short['px'], s2['fiat']), ('1840.00', 3 * BODY_LARGE, '199999.99'))
        self.assertLess(long['px'], 3 * BODY_LARGE)
        self.assertEqual((long['h'], long['uy']), (short['h'], short['uy']))

    def test_k17_the_floating_label_stays_on_the_outline(self):
        # the evidence check's find (a cold look at the captures): the style's floating label is centred on the
        # field's outline (the field's top, 0) at the full size; with the figure fitted it is not lower than there —
        # never over the digits
        def mid(g):
            return round((g['label']['top'] + g['label']['bottom']) / 2, 1)
        full = [self._g(r, n)[0] for r, n in ((self.page_usd, 'm'), (self.page_rub, 'm'), (self.dialog, 'short'))]
        fitted = self._g(self.dialog, 'long')[0]
        self.assertEqual([mid(g) for g in full], [0.0, 0.0, 0.0])
        self.assertLessEqual(fitted['label']['bottom'], full[2]['label']['bottom'])

    def test_k12_at_100_the_row_as_before_and_as_wide_as_the_bitcoin_field(self):
        # BR-619 (track amount-btc, plan v2 E1b + check R2): the fiat field is as wide as the bitcoin field, P =
        # min(320, the column less 2 x 8 and the wider of the unit and the code); its code after it, as wide as that
        keys = ('x', 'y', 'h', 'px', 'uy', 'uh', 'utext')
        for (col, phone), run in self.at100.items():
            with self.subTest(col=col, phone=phone):
                st = run[1]['m']
                g, u = st['geo'], st['units']
                p = min(320, col - 16 - max(u['sat'], u['code']))
                self.assertEqual(st['fiat'], '3000.00')   # 150 000 sat at 2 000 000 CZK/BTC
                self.assertEqual({k: g[k] for k in keys}, {k: st['ref'][k] for k in keys})
                # (1 px: the layout rounds the field's width to whole pixels)
                self.assertAlmostEqual(p, g['w'], delta=1, msg=g)
                self.assertAlmostEqual(u['btcW'], g['w'], delta=0.5, msg=u)
                self.assertAlmostEqual(g['x'] + p + 8, g['ux'], delta=1, msg=g)
                self.assertAlmostEqual(max(u['sat'], u['code']), g['uw'], delta=0.5, msg=g)

    def test_no_errors(self):
        runs = [self.page_usd, self.page_rub, self.x2, self.dialog, self.typed] + list(self.at100.values())
        for run in runs:
            self.assertEqual((run[0]['pythonErrors'], run[0]['messages']), ([], []))


def block(st):
    """the texts of the amount block as a person reads them (no-break spaces as spaces), without the label"""
    return [t.replace(' ', ' ') for t, _x, _y in st['texts'] if t != 'Amount to send']


class TestMaxConfirmation(unittest.TestCase):
    """BR-387, plan v2 D3: a MAX send not valid — no money line; valid — the effective amount; not valid again — none"""

    @classmethod
    def setUpClass(cls):
        script = [['quote', '2000000'], ['measure', 'invalid'], ['valid', True, 4990000], ['measure', 'valid'],
                  ['valid', False, 4990000], ['measure', 'again']]
        cls.x1 = _run_light('script', _SCENE_CONFIRM, script=script, ccy=CZK, valid=False, max=True)
        cls.x3 = _run_light('script', _SCENE_CONFIRM, script=script, ccy=CZK, valid=False, max=True, **X3)
        cls.est = _run_light('script', _SCENE_CONFIRM, script=[['quote', '2000000'], ['measure', 'invalid']],
                             ccy=CZK, valid=False, max=True, maxSats=150000)

    def _steps(self, out):
        return {s['name']: s['state'] for s in out['steps']}

    def test_k7_k8_k8b(self):
        # 4 990 000 sat at 2 000 000 CZK/BTC = 99 800.00 CZK
        for name, out in (('x1', self.x1), ('x3', self.x3)):
            with self.subTest(scale=name):
                s = self._steps(out)
                got = {n: ''.join(block(s[n])).replace(' ', '') for n in ('invalid', 'valid', 'again')}
                self.assertEqual(got, {'invalid': '', 'valid': '4990000sat99800.00CZK', 'again': ''})

    def test_k7_the_label_is_there(self):
        s = self._steps(self.x1)
        self.assertEqual([t for t, _x, _y in s['invalid']['texts']], ['Amount to send'])

    def test_k8b_at_100_nothing_below_moves(self):
        s = self._steps(self.x1)
        self.assertIsNotNone(s['invalid']['fee'])
        self.assertEqual((s['valid']['fee'], s['again']['fee']), (s['invalid']['fee'], s['invalid']['fee']))

    def test_k9_an_estimate_is_not_shown_before_valid(self):
        s = self._steps(self.est)
        self.assertEqual(block(s['invalid']), [])

    def test_no_errors(self):
        for out in (self.x1, self.x3, self.est):
            self.assertEqual((out['pythonErrors'], out['messages']), ([], []))
