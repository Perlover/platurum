"""Platurum, track sats-display (BR-31, plan v2): the whole bitcoins of an amount bold, the other digits regular.

Behaviour (offscreen Qt in a subprocess, the scenes of test_qml_amounts_never_cut: the Material style, Roboto, PT Mono,
a stub Config that formats every amount as the literal of the run; expected values are literals written by hand from
the brief and the plan, never taken from the code; U+00A0 written as an escape, review edit E12):
- TestSatsHelpers: m3.satsParts / satsMarkup / satsRegular / satsSpaces of M3Theme on the owner's amounts in sat and
  BTC, signs, msat, a unit glued after the digits, and on the texts that are not such an amount (MAX, <unknown amount>,
  below one bitcoin, zero, mBTC, a fiat value) — those get no bold and are escaped for Text.StyledText.
- TestBoldInTheRenderers: the amount renderers of the app (M3AmountText with sats, M3Amount, the history row, the
  address / coin / invoice / channel rows, the inputs and outputs of a transaction, TxAmountRow) show the markup with
  the whole bitcoins in <b>, the digits at weight 400 whatever the role's weight, drawn as wide as a second
  implementation measures the two parts (a bold and a regular TextMetrics of the same font); at 100 % the history
  row's amount is never narrowed below that width; a fiat value and an M3AmountText without sats stay plain text at
  their role's weight. Linter in it: the one-line headers of InvoicePage and ConfirmTxDialog (cut out of the pages).

Linters (read product sources as text; not behaviour coverage):
- TestEveryCallSiteClassified: every Config.formatSats / formatMilliSats call of components_m3, per file, and the way
  it is shown — a bold renderer, an amount alone on its line (m3.satsSpaces; since BR-111 m3.satsMarkupLine, the
  line's markup) or an amount inside a sentence (the
  non-breaking spaces of the formatter) — against a table written by hand; every M3AmountText fed by an amount in the
  base unit has `sats: true`. A new call site or a renderer without sats turns it red.
- TestDataLeavingTheApp: the copy / share / QR outputs of ReceivePage, ShareDialog and ExportTxDialog never take a
  formatted amount; no shareable M3DetailRow shows one; the desktop GUI never imports the QML config, and only
  SimpleConfig and QEConfig write the flag.
- TestEveryMeasureIsTheMarkup: every text of HomeFitAmount (cut out of HomeTab.qml) and of a fitted M3AmountText with
  sats, the hidden measures included, is the amount's markup at weight 400 (the track's own mutation: a measure on the
  plain text survived every other cell).
Behaviour: TestBip21PlainWithTheFlag — a BIP21 link built in a QML process keeps the plain amount (a regression trap:
the link never reads the config, see its docblock).
"""
import math
import os
import re
import shutil
import tempfile
import unittest

from .test_qml_amounts_never_cut import M3, _MEASURE, _SCENE_ROWS, _component, _pages_scene, scene

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NB = '\u00a0'


def nb(text):
    """a hand-written amount with its spaces as the formatter's non-breaking spaces"""
    return text.replace(' ', NB)


# --- the helpers of M3Theme ------------------------------------------------------------------------------------------

_HELPER_CASES = [
    # (text as the formatter gives it, unit) -> (sign, whole, rest as shown, markup, regular part)
    (nb('1234 56 789 012'), 'sat', ('', '1234', ' 56 789 012', '<b>1234</b> 56 789 012', ' 56 789 012')),
    (nb('1 00 000 000'), 'sat', ('', '1', ' 00 000 000', '<b>1</b> 00 000 000', ' 00 000 000')),
    (nb('23 00 000 000'), 'sat', ('', '23', ' 00 000 000', '<b>23</b> 00 000 000', ' 00 000 000')),
    (nb('21000000 00 000 000'), 'sat', ('', '21000000', ' 00 000 000', '<b>21000000</b> 00 000 000', ' 00 000 000')),
    (nb('-1 50 000 000'), 'sat', ('-', '1', ' 50 000 000', '-<b>1</b> 50 000 000', '- 50 000 000')),
    ('+' + nb('2 00 000 000'), 'sat', ('+', '2', ' 00 000 000', '+<b>2</b> 00 000 000', '+ 00 000 000')),
    (nb('1 00 001 234.567'), 'sat', ('', '1', ' 00 001 234.567', '<b>1</b> 00 001 234.567', ' 00 001 234.567')),
    (nb('-1 50 000 000.567'), 'sat', ('-', '1', ' 50 000 000.567', '-<b>1</b> 50 000 000.567', '- 50 000 000.567')),
    (nb('1 50 000 000') + ' sat', 'sat', ('', '1', ' 50 000 000 sat', '<b>1</b> 50 000 000 sat', ' 50 000 000 sat')),
    (nb('99 999 999'), 'sat', ('', '', '99 999 999', '99 999 999', '99 999 999')),
    (nb('20 000'), 'sat', ('', '', '20 000', '20 000', '20 000')),
    ('0', 'sat', ('', '', '0', '0', '0')),
    ('+' + nb('20 000'), 'sat', ('', '', '+20 000', '+20 000', '+20 000')),
    (nb('1.50 000 000'), 'BTC', ('', '1', '.50 000 000', '<b>1</b>.50 000 000', '.50 000 000')),
    (nb('1234.56 789 012'), 'BTC', ('', '1234', '.56 789 012', '<b>1234</b>.56 789 012', '.56 789 012')),
    (nb('-1.50 000 000 567'), 'BTC', ('-', '1', '.50 000 000 567', '-<b>1</b>.50 000 000 567', '-.50 000 000 567')),
    (nb('0.00 020 000'), 'BTC', ('', '', '0.00 020 000', '0.00 020 000', '0.00 020 000')),
    ('0', 'BTC', ('', '', '0', '0', '0')),
    ('1500.', 'mBTC', ('', '', '1500.', '1500.', '1500.')),
    ('MAX', 'sat', ('', '', 'MAX', 'MAX', 'MAX')),
    ('<unknown amount>', 'sat', ('', '', '<unknown amount>', '&lt;unknown amount&gt;', '<unknown amount>')),
    ('', 'sat', ('', '', '', '', '')),
    ('1 234 567.89', 'sat', ('', '', '1 234 567.89', '1 234 567.89', '1 234 567.89')),  # a fiat value: never bold
    # a sat amount read as BTC (or the other way round) is not taken for one
    (nb('1 50 000 000'), 'BTC', ('', '', '1 50 000 000', '1 50 000 000', '1 50 000 000')),
    (nb('1.50 000 000'), 'sat', ('', '', '1.50 000 000', '1.50 000 000', '1.50 000 000')),
]
# BR-383 (track decimal-sign): the same texts as a language with the decimal comma shows them
_HELPER_CASES_COMMA = [
    (nb('1,50 000 000'), 'BTC', ('', '1', ',50 000 000', '<b>1</b>,50 000 000', ',50 000 000')),
    (nb('-1,50 000 000 567'), 'BTC', ('-', '1', ',50 000 000 567', '-<b>1</b>,50 000 000 567', '-,50 000 000 567')),
    (nb('1234 56 789 012,5'), 'sat', ('', '1234', ' 56 789 012,5', '<b>1234</b> 56 789 012,5', ' 56 789 012,5')),
    (nb('1 00 001 234,567'), 'sat', ('', '1', ' 00 001 234,567', '<b>1</b> 00 001 234,567', ' 00 001 234,567')),
    (nb('0,00 020 000'), 'BTC', ('', '', '0,00 020 000', '0,00 020 000', '0,00 020 000')),
    ('1 234 567,89', 'sat', ('', '', '1 234 567,89', '1 234 567,89', '1 234 567,89')),  # a fiat value: never bold
]

_SCENE_HELPERS = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 200
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    function measure() {
        var cases = JSON.parse(Daemon.fx.fiatValue(0))
        var out = []
        for (var i = 0; i < cases.length; i++) {
            var p = m3.satsParts(cases[i][0], cases[i][1])
            out.push([p.sign, p.whole, m3.satsSpaces(p.rest + p.suffix), m3.satsMarkup(cases[i][0], cases[i][1]),
                      m3.satsRegular(cases[i][0], cases[i][1])])
        }
        return JSON.stringify({ out: out })
    }
}
'''


class TestSatsHelpers(unittest.TestCase):

    def test_parts_and_markup(self):
        import json
        cases = [[text, unit] for text, unit, _ in _HELPER_CASES]
        got = scene('helpers', _SCENE_HELPERS, 100, 1.0, '0', 'sat', fiat=json.dumps(cases))['out']
        self.assertEqual(len(got), len(_HELPER_CASES))
        for (text, unit, expected), out in zip(_HELPER_CASES, got):
            with self.subTest(text=text, unit=unit):
                self.assertEqual(tuple(out), expected)

    def test_parts_and_markup_with_the_decimal_comma(self):
        import json
        cases = [[text, unit] for text, unit, _ in _HELPER_CASES_COMMA]
        got = scene('helpers', _SCENE_HELPERS, 100, 1.0, '0', 'sat', fiat=json.dumps(cases))['out']
        self.assertEqual([tuple(x[2]) for x in _HELPER_CASES_COMMA], [tuple(x) for x in got])

    def test_spaces_only_replace_the_non_breaking_ones(self):
        import json
        got = scene('helpers', _SCENE_HELPERS, 100, 1.0, '0', 'sat',
                    fiat=json.dumps([['a' + NB + 'b c', 'x']]))['out'][0]
        self.assertEqual(got[2], 'a b c')
        self.assertNotIn(NB, got[3])


# --- the renderers ---------------------------------------------------------------------------------------------------

# the rows of the app (test_qml_amounts_never_cut's scene) plus M3AmountText with and without sats; for every styled
# text its width by a second implementation: a bold and a regular TextMetrics of its own font
_SCENE_RENDERERS = _SCENE_ROWS.replace(r'''    Column {
        width: parent.width
        M3AddressDelegate''', r'''    TextMetrics { id: refBold }
    TextMetrics { id: refRegular }
    function refWidth(t) {
        var whole = /<b>([^<]*)<\/b>/.exec(t.text)
        refBold.font = t.font
        refBold.font.weight = Font.Bold
        refBold.text = whole ? whole[1] : ''
        refRegular.font = t.font
        refRegular.font.weight = Font.Normal
        refRegular.text = plainOf(t).replace(whole ? whole[1] : '', '')
        return [refBold.advanceWidth + refRegular.advanceWidth, refBold.advanceWidth]
    }
    Column {
        width: parent.width
        M3AmountText { id: satsText; amountText: Config.formatSats(0); role: 'titleMedium'; sats: true }
        M3AmountText { id: plainText; amountText: Config.formatSats(0); role: 'titleMedium' }
        M3AddressDelegate''').replace('''            txAmountRow: boxes(txAmountRow), hero: boxes(hero), beside: boxes(beside) } })''',
                                      '''            txAmountRow: boxes(txAmountRow), hero: boxes(hero), beside: boxes(beside),
            satsText: withRef(boxes(satsText), satsText), plainText: boxes(plainText) } })''')
_SCENE_RENDERERS = _SCENE_RENDERERS.replace('''    function measure() {''', '''    function withRef(list, control) {
        var all = texts(control, [])
        for (var i = 0; i < list.length; i++) {
            var t = all[i]
            if (t.textFormat === Text.StyledText) {
                var ref = refWidth(t)
                list[i].ref = ref[0]
                list[i].boldWidth = ref[1]
            }
        }
        return list
    }
    function measure() {''', 1)
# every control of the rows scene measured with the reference widths
_SCENE_RENDERERS = re.sub(r'(\w+): boxes\((\w+)\)(?=[,} ])', lambda m: '%s: withRef(boxes(%s), %s)' % (
    m.group(1), m.group(2), m.group(2)) if m.group(1) != 'plainText' else m.group(0), _SCENE_RENDERERS)

# the amount of each run, the unit, what the renderers show (non-breaking spaces as spaces) and its markup
_BOLD_RUNS = (
    (nb('1234 56 789 012'), 'sat', '1234 56 789 012', '<b>1234</b> 56 789 012'),
    (nb('21000000 00 000 000'), 'sat', '21000000 00 000 000', '<b>21000000</b> 00 000 000'),
    (nb('1.50 000 000'), 'BTC', '1.50 000 000', '<b>1</b>.50 000 000'),
    # (review A, fix round 1) an outgoing amount of more than one bitcoin: the sign regular, before the bold part
    (nb('-1234 56 789 012'), 'sat', '-1234 56 789 012', '-<b>1234</b> 56 789 012'),
)
# the controls of the scene that show an amount in the base unit, and how (the address and coin rows glue the unit)
_SATS_CONTROLS = ('satsText', 'address', 'coin', 'invoice', 'channel', 'history', 'txInput', 'txOutput',
                  'txAmountRow', 'hero', 'beside')
FONT_NORMAL = 400


class TestBoldInTheRenderers(unittest.TestCase):

    def _amount_box(self, boxes, shown, unit):
        found = [b for b in boxes if b['text'] in (shown, '+' + shown, shown + ' ' + unit)]
        self.assertEqual(len(found), 1, boxes)
        return found[0]

    def test_the_whole_bitcoins_are_bold_the_digits_regular(self):
        for amount, unit, shown, markup in _BOLD_RUNS:
            for setting, phone in ((100, 1.0), (200, 1.0)):
                controls = scene('renderers', _SCENE_RENDERERS, setting, phone, amount, unit)['controls']
                for name in _SATS_CONTROLS:
                    with self.subTest(amount=shown, setting=setting, control=name):
                        b = self._amount_box(controls[name], shown, unit)
                        expected = {shown: markup, '+' + shown: '+' + markup,
                                    shown + ' ' + unit: markup + ' ' + unit}[b['text']]
                        self.assertEqual((b['styled'], b['markup'], b['weight']), (True, expected, FONT_NORMAL))

    def test_drawn_as_wide_as_the_two_parts(self):
        # at 100 % nothing is fitted: the width drawn is the bold whole bitcoins plus the regular rest, measured apart
        for amount, unit, shown, markup in _BOLD_RUNS:
            controls = scene('renderers', _SCENE_RENDERERS, 100, 1.0, amount, unit)['controls']
            for name in ('satsText', 'channel', 'txOutput', 'hero', 'history'):
                with self.subTest(amount=shown, control=name):
                    b = self._amount_box(controls[name], shown, unit)
                    self.assertGreater(b['boldWidth'], 0, b)
                    self.assertAlmostEqual(b['w'], b['ref'], delta=0.5, msg=b)

    def test_the_history_amount_is_never_narrowed_at_100(self):
        # (review B, F3 of fix round 1) M3HistoryDelegate: at 100 % its amount's item is as wide as the amount drawn
        # in whole px — the bold whole bitcoins and the regular rest measured apart, rounded up — never a px narrower
        # (its own comment: «with 100 % text an amount is never narrowed»); a measure of the bold part at the regular
        # weight narrows it by a px on eight whole digits ('21000000'; measured on 579f2929b), the text then runs past
        # its item
        for amount, unit, shown, markup in _BOLD_RUNS:
            controls = scene('renderers', _SCENE_RENDERERS, 100, 1.0, amount, unit)['controls']
            with self.subTest(amount=shown):
                b = self._amount_box(controls['history'], shown, unit)
                self.assertEqual((b['pixelSize'], b['inner']), (16, math.ceil(b['ref'])), b)

    def test_the_one_line_headers_of_the_pages(self):
        """linter (the headers are cut out of InvoicePage.qml and ConfirmTxDialog.qml as text, the pages scene of
        test_qml_amounts_never_cut; review B, F1 of fix round 1): at 100 % the one-line header of InvoicePage (amountRow)
        and of ConfirmTxDialog (btcValue) shows the amount as the markup — the whole bitcoins bold — at weight 400, the
        role's Medium notwithstanding"""
        for amount, unit, shown, markup in _BOLD_RUNS:
            controls = scene('pages', _pages_scene(), 100, 1.0, amount, unit)['controls']
            for name in ('invoicePage', 'confirmTx'):
                with self.subTest(amount=shown, page=name):
                    got = [(b['markup'], b['styled'], b['weight']) for b in controls[name] if b['text'] == shown]
                    self.assertEqual(got, [(markup, True, FONT_NORMAL)], controls[name])

    def test_a_fiat_value_and_a_plain_amount_text_stay_plain(self):
        amount, unit, shown, _markup = _BOLD_RUNS[0]
        controls = scene('renderers', _SCENE_RENDERERS, 100, 1.0, amount, unit)['controls']
        plain = [b for b in controls['plainText'] if b['text'] == amount]
        self.assertEqual([(b['styled'], b['markup'], b['weight']) for b in plain], [(False, amount, 500)])
        fiat = [b for b in controls['hero'] if b['text'].startswith('1 234 567.89')]
        self.assertEqual(len(fiat), 1, controls['hero'])
        self.assertEqual((fiat[0]['styled'], fiat[0]['markup']), (False, fiat[0]['text']))


# --- linters ---------------------------------------------------------------------------------------------------------

def _read(rel):
    with open(os.path.join(M3, rel), encoding='utf-8') as f:
        return f.read()


# per file: the calls of Config.formatSats( / formatMilliSats( and how many of them are shown alone on their line
# (inside m3.satsSpaces or m3.satsMarkupLine) or inside a sentence; the rest feed a bold renderer
_CALLS = {
    # file: (calls, alone on the line, in a sentence)
    'ConfirmTxDialog.qml': (2, 0, 0),
    # BR-156 (explain-money-a plan v2 §7): every call alone (m3.satsMarkupLine / m3.satsSpaces) or in a sentence
    # BR-163 (explain-money-b plan v2 §7 row 3): + 2 alone, + 6 in a sentence; BR-164 (explain-next plan v1
    # expected-red 2): + 26 in a sentence (the sentences of the sheets 'pay' and 'onchain', the two links)
    # BR-273 (amounts-tile plan v1 §4 row 1): + 1 in a sentence (the «Can receive» link of the "Lightning" window)
    'ExplainMoneySheet.qml': (45, 4, 41),
    'HomeTab.qml': (6, 0, 0),   # BR-273: + 2, the «Can send» / «Can receive» rows of the Lightning part; BR-560
    # (home-pending plan v1 D2, check E1): + 1, the «🕒» row of the on-chain part
    'InvoicePage.qml': (6, 2, 1),   # BR-273: + 1 in a sentence, «Can send: %1» under the amount; BR-389: + 1 (the field
    # shows the amount an attempt fixed, plan invoice-retry-amount v2 D3)
    # BR-676: the LNURL-pay page (the window's (3, 0, 3) before): the fixed amount alone on its row; the range's two
    # amounts and «Can send: %1» in sentences; BR-680: + 1, the amount above «Pay...» (M3PayNote's M3AmountText)
    'LnurlPayPage.qml': (5, 1, 3),
    'LnurlWithdrawDialog.qml': (6, 0, 6),
    'NostrSwapServersDialog.qml': (3, 3, 0),
    # BR-616: the offer's amount and the total alone on their rows (m3.satsMarkupLine); «Can send: %1» in a sentence
    # BR-680: + 1, the total above «Pay...» (M3PayNote's M3AmountText)
    'OfferPayPage.qml': (4, 2, 1),
    'PaymentFlow.qml': (1, 0, 1),
    'ReceivePage.qml': (3, 2, 1),   # BR-290: + 1 in a sentence, «Can receive at most %1 in one payment»
    'ReceiveRequestDialog.qml': (4, 0, 4),   # BR-273: + 1 in a sentence, «Can receive: %1»; BR-290: + 2 in a sentence,
    # «One payment up to %1 · in parts up to ≈ %2»
    'SwapDialog.qml': (4, 0, 0),
    'WalletDetailsPage.qml': (1, 1, 0),
    'controls/M3AddressDelegate.qml': (1, 0, 0),
    'controls/M3AmountField.qml': (3, 0, 0),  # the field's groups (track amount-units, BR-99), no bold; BR-618 (track
    # amount-btc, plan v2 E5): + 1, the badge «= N sat» of a fraction typed in sat
    'controls/M3Amount.qml': (2, 0, 0),
    'controls/M3ChannelDelegate.qml': (1, 0, 0),
    'controls/M3CoinDelegate.qml': (1, 0, 0),
    'controls/M3HistoryDelegate.qml': (1, 0, 0),
    'controls/M3InvoiceDelegate.qml': (3, 0, 0),
    'controls/M3TxInput.qml': (1, 0, 0),
    'controls/M3TxOutput.qml': (1, 0, 0),
}
# the M3AmountText of the app that show an amount in the base unit (file, id): each has sats: true
_SATS_AMOUNT_TEXTS = {('controls/M3Amount.qml', 'amountText'), ('ConfirmTxDialog.qml', 'btcLines'),
                      ('SwapDialog.qml', 'swapValue'), ('InvoicePage.qml', 'amountLines'),
                      ('controls/M3TxInput.qml', 'valueText'), ('controls/M3CoinDelegate.qml', 'coinAmount'),
                      ('controls/M3InvoiceDelegate.qml', 'amount'), ('controls/M3ChannelDelegate.qml', 'capacityText'),
                      ('controls/M3AddressDelegate.qml', 'balanceText'), ('controls/M3TxOutput.qml', 'valueText'),
                      # BR-680: the amount above «Pay...» of the LNURL-pay and offer pages
                      ('controls/M3PayNote.qml', 'amount')}
# ... and those that show a fiat value or a fee rate: no sats
_PLAIN_AMOUNT_TEXTS = {('controls/M3Amount.qml', 'fiatLines'), ('ConfirmTxDialog.qml', 'fiatLines'),
                       ('controls/M3InvoiceDelegate.qml', 'fiatValue'), ('controls/M3FeePicker.qml', 'feeRate'),
                       # BR-295 (fiat-tiles-code, brief acceptance 1): the fiat value of a home part, beside / below its sats
                       ('HomeTab.qml', 'fiatRight'), ('HomeTab.qml', 'fiatBelow'),
                       # BR-312 (fiat-home, acc. 1): the fiat value of the «↗ / ↙» rows, beside / below their sats
                       ('HomeTab.qml', 'rowFiatRight'), ('HomeTab.qml', 'rowFiatBelow')}
_CALL = re.compile(r'Config\.format(?:Milli)?Sats\(')


def _qml_files():
    for base, _dirs, names in os.walk(M3):
        for n in names:
            if n.endswith('.qml'):
                yield os.path.relpath(os.path.join(base, n), M3)


def _balanced(src, start):
    """the text from `start` (an opening parenthesis) to its closing one"""
    depth = 0
    for j in range(start, len(src)):
        depth += {'(': 1, ')': -1}.get(src[j], 0)
        if depth == 0:
            return src[start:j + 1]
    raise ValueError('unbalanced')


def _block(src, start):
    depth = 0
    for j in range(src.index('{', start), len(src)):
        depth += {'{': 1, '}': -1}.get(src[j], 0)
        if depth == 0:
            return src[start:j + 1]
    raise ValueError('unbalanced')


class TestEveryCallSiteClassified(unittest.TestCase):

    def test_calls_per_file(self):
        """linter"""
        found = {}
        for rel in _qml_files():
            src = _read(rel)
            calls = len(_CALL.findall(src))
            if not calls:
                continue
            alone = sum(len(_CALL.findall(_balanced(src, m.end() - 1)))
                        for m in re.finditer(r'm3\.sats(?:Spaces|MarkupLine)\(', src))
            # a sentence: a qsTranslate(...).arg(...) chain or a [ ... ].join(' ') holding the call
            sentence = 0
            for m in _CALL.finditer(src):
                line_start = src.rfind('\n', 0, m.start()) + 1
                before = src[max(0, line_start - 600):m.start()]
                last_tr = before.rfind('qsTranslate(')
                if last_tr >= 0 and ('.arg(' in before[last_tr:] or '.arg(' in src[m.start() - 6:m.start()]):
                    sentence += 1
            found[rel] = (calls, alone, sentence)
        self.assertEqual(found, _CALLS)

    def test_every_amount_text_of_the_base_unit_has_sats(self):
        """linter"""
        ids_sats, ids_plain = set(), set()
        for rel in _qml_files():
            src = _read(rel)
            for m in re.finditer(r'M3AmountText\s*\{', src):
                body = _block(src, m.start())
                ident = re.search(r'\bid:\s*(\w+)', body)
                key = (rel, ident.group(1) if ident else '?')
                (ids_sats if re.search(r'^\s*sats:\s*true\b', body, re.M) else ids_plain).add(key)
        self.assertEqual(ids_sats, _SATS_AMOUNT_TEXTS)
        self.assertEqual(ids_plain, _PLAIN_AMOUNT_TEXTS)


_OUTPUTS = {  # file: the calls that hand data out of the app
    'ReceivePage.qml': ('AppController.textToClipboard(', 'AppController.doShare('),
    'ShareDialog.qml': ('AppController.textToClipboard(', 'AppController.doShare('),
    'ExportTxDialog.qml': ('AppController.textToClipboard(', 'AppController.doShare('),
}
_FORMATTED = re.compile(r'format(?:Milli)?Sats\(|satsMarkup|satsSpaces|formatted\w*Balance|_valueText|fiatValue')


class TestDataLeavingTheApp(unittest.TestCase):

    def test_copy_share_and_qr_take_no_formatted_amount(self):
        """linter"""
        counted = {}
        for rel, calls in _OUTPUTS.items():
            src = _read(rel)
            n = 0
            for call in calls:
                for m in re.finditer(re.escape(call), src):
                    arg = _balanced(src, m.end() - 1)
                    self.assertIsNone(_FORMATTED.search(arg), (rel, arg))
                    n += 1
            for m in re.finditer(r'qrdata:\s*([^\n]+)', src):
                self.assertIsNone(_FORMATTED.search(m.group(1)), (rel, m.group(1)))
                n += 1
            counted[rel] = n
        # copy + share and the QR code in each; ReceivePage also the source of its QR (_qrdata), ShareDialog also its
        # header comment naming doShare
        self.assertEqual(counted, {'ReceivePage.qml': 4, 'ShareDialog.qml': 4, 'ExportTxDialog.qml': 3})

    def test_no_shareable_detail_row_shows_an_amount(self):
        """linter"""
        rows = 0
        for rel in _qml_files():
            src = _read(rel)
            for m in re.finditer(r'M3DetailRow\s*\{', src):
                body = _block(src, m.start())
                if re.search(r'^\s*shareable:\s*true\b', body, re.M):
                    rows += 1
                    self.assertIsNone(_FORMATTED.search(body), (rel, body))
        self.assertEqual(rows, 11)

    def test_the_desktop_never_sees_the_flag(self):
        """linter"""
        qt = os.path.join(ROOT, 'electrum', 'gui', 'qt')
        for base, _dirs, names in os.walk(qt):
            for n in names:
                if n.endswith('.py'):
                    with open(os.path.join(base, n), encoding='utf-8') as f:
                        src = f.read()
                    self.assertNotRegex(src, r'gui\.qml|qeconfig|amt_grouped_sats|amt_decimal_sign', n)
        writers, sign_writers = [], []
        for base, _dirs, names in os.walk(os.path.join(ROOT, 'electrum')):
            for n in names:
                if n.endswith('.py'):
                    with open(os.path.join(base, n), encoding='utf-8') as f:
                        src = f.read()
                    if re.search(r'amt_grouped_sats\s*=', src):
                        writers.append(os.path.relpath(os.path.join(base, n), ROOT))
                    # BR-383 (track decimal-sign, E8 of its plan check): the decimal sign's flag, the same two writers
                    if re.search(r'amt_decimal_sign\s*=(?!=)', src):
                        sign_writers.append(os.path.relpath(os.path.join(base, n), ROOT))
        self.assertEqual(sorted(writers), ['electrum/gui/qml/qeconfig.py', 'electrum/simple_config.py'])
        self.assertEqual(sorted(sign_writers), ['electrum/gui/qml/qeconfig.py', 'electrum/simple_config.py'])

    def test_the_rtl_flags_have_their_writers(self):
        """linter (track rtl-mirror, plan v2 E8, check v2 N6): the amounts' isolate (SimpleConfig.amt_isolate) is
        written only by SimpleConfig (its default) and QEConfig (the phone's start), and the desktop GUI never names it;
        the right-to-left mark of the translations is switched only by run_electrum, for the qml GUI, after
        set_language, by the language it starts in (on only for a language written right to left: fix round 1, review
        A F5), and by nothing in electrum/"""
        isolate_writers, switch_callers = [], []
        for base, _dirs, names in os.walk(os.path.join(ROOT, 'electrum')):
            for n in names:
                if n.endswith('.py'):
                    with open(os.path.join(base, n), encoding='utf-8') as f:
                        src = f.read()
                    rel = os.path.relpath(os.path.join(base, n), ROOT)
                    if re.search(r'amt_isolate\s*=(?!=)', src):
                        isolate_writers.append(rel)
                    if re.search(r'(?<!def )set_rtl_paragraph_marks\(', src):
                        switch_callers.append(rel)
                    if rel.startswith(os.path.join('electrum', 'gui', 'qt')):
                        self.assertNotIn('amt_isolate', src, rel)
        self.assertEqual(['electrum/gui/qml/qeconfig.py', 'electrum/simple_config.py'], sorted(isolate_writers))
        self.assertEqual([], switch_callers)
        with open(os.path.join(ROOT, 'run_electrum'), encoding='utf-8') as f:
            src = f.read()
        self.assertEqual(1, len(re.findall(r'set_rtl_paragraph_marks\(', src.split('def main')[-1])))
        lang = src.index('        set_language(lang)\n')
        switch = src.index("        if gui_name == 'qml':\n", lang)
        call = 'set_rtl_paragraph_marks(is_rtl_language(lang))'
        self.assertEqual(1, src.count(call))
        self.assertLess(src.index(call), src.index('chain = config.get_selected_chain()'))
        self.assertEqual(src.index(call, switch), src.index(call))


class TestBip21PlainWithTheFlag(unittest.TestCase):
    """(review B, F6 of fix round 1) a regression trap, not the evidence of acceptance 7: bip21.create_bip21_uri builds
    the amount with util.format_satoshis_plain and reads no config, so no change of this track can turn its second
    half red; it keeps a later change of that path from taking the screen's grouped amount. Its first half — the flag
    is on in a QML process — is a real check"""

    def test_the_link_keeps_the_plain_amount(self):
        from electrum import bip21
        from electrum.gui.qml.qeconfig import QEConfig
        from electrum.simple_config import SimpleConfig
        base = tempfile.mkdtemp(prefix='electrum-unittest-sats-display-')
        self.addCleanup(shutil.rmtree, base)
        saved = QEConfig.instance
        self.addCleanup(setattr, QEConfig, 'instance', saved)
        QEConfig.instance = None
        q = QEConfig(SimpleConfig({'electrum_path': os.path.join(base, 'electrum')}))
        self.assertEqual(nb('20 000'), q.formatSats(20_000))  # the flag is on in this process
        uri = bip21.create_bip21_uri('bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq', 20_000, '')
        self.assertEqual('bitcoin:bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq?amount=0.0002', uri)


# --- every measure of a renderer is the markup (the track's own mutation found this unmeasured) -------------------------

def _measures_scene():
    return r'''
ApplicationWindow {
    id: app
    width: 360
    height: 2000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
''' + _component('HomeTab.qml', 'HomeFitAmount') + r'''
    Column {
        x: 40
        width: 280
        spacing: 8
        HomeFitAmount { id: home; width: parent.width; amountText: Config.formatSats(0); amountRole: 'amountHero'
                        unitRole: 'titleLarge'; minimumPixelSize: m3.typeScale['headlineSmall'].size; spacing: m3.space8 }
        M3AmountText { id: amountText; width: 160; sats: true; fit: true; role: 'titleMedium'; amountText: Config.formatSats(0) }
    }
    // every text under the control, shown or not (the hidden measures included)
    function all(item, acc) {
        if (!item)
            return acc
        if (item.text !== undefined && item.font !== undefined && item.textFormat !== undefined && item.text !== '')
            acc.push({ text: item.text, styled: item.textFormat === Text.StyledText, weight: item.font.weight })
        for (var i = 0; i < item.children.length; i++)
            all(item.children[i], acc)
        return acc
    }
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, home: all(home, []), amountText: all(amountText, []) })
    }
}
'''


class TestEveryMeasureIsTheMarkup(unittest.TestCase):
    """linter (HomeFitAmount is cut out of HomeTab.qml as text; M3AmountText is loaded as a component): at x3 (the
    brief's 150 % with the phone at 2.0) every text of the balance's HomeFitAmount and of a fitted M3AmountText with sats
    — the shown amount and every hidden measure of it (review edit E1) — that is not the unit is the markup of the
    amount or of its longest group, as Text.StyledText at weight 400: a measure left on the plain text at the role's
    weight sizes the amount for digits other than those drawn"""

    def test_every_measure_is_the_markup(self):
        """linter"""
        amount, unit = '21000000\u00a000\u00a0000\u00a0000', 'sat'
        out = scene('measures', _measures_scene(), 150, 2.0, amount, unit)
        self.assertEqual(out['textScale'], 3)
        allowed = {'<b>21000000</b> 00 000 000', '<b>21000000</b>'}
        for name, least in (('home', 4), ('amountText', 2)):
            with self.subTest(control=name):
                texts = [t for t in out[name] if t['text'] != unit]
                self.assertGreaterEqual(len(texts), least, out[name])  # the measures are there: the state is produced
                for t in texts:
                    self.assertEqual((t['text'] in allowed, t['styled'], t['weight']), (True, True, 400), t)
