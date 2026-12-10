"""Platurum, track sats-rows (BR-111, BR-112): the rows that show one amount draw its whole bitcoins bold, as every other
amount of the app (BR-31); the amount inside a sentence is never split; the line of an amount alone breaks only between
its groups.

The scenes of test_qml_amounts_never_cut (offscreen Qt in a subprocess, the Material style, Roboto, a 360 dp window, a
stub Config that formats every amount as the literal of the run); x3 is the brief's 150 % with the phone at 2.0.
Expected values are literals written by hand from the brief and BR-31's rule, never taken from the code; U+00A0 is
written as an escape.

Behaviour (real QML components):
- TestStyledTextHelpers: m3.styledText and m3.satsMarkupLine of M3Theme on literals — the amount as BR-31's markup, the
  text around it escaped ('&', '<', '>'), a non-breaking space as '&nbsp;', a run of spaces as wide as in a plain text.
- TestSharedRowsWithAnAmount: M3DetailRow (textFormat), M3ListItem and M3RadioRow (supportingTextFormat) and M3Text,
  fed by m3.satsMarkupLine: the markup is shown (the whole bitcoins in <b>, the rest at weight 400), the characters
  drawn are those of the plain row before (the gap before the fiat value: a non-breaking space and a space, as wide as
  the two spaces); at x3 the line wraps and no group of the amount is cut (no exception: BR-115), never elided — in the
  full-width column and in a narrower one; a row of M3ListItem whose markup is longer than its
  column but whose characters fit is one line high; the fiat value as the app builds it (no separators) after the
  amount, shown as written and not cut.
- TestPlainConsumersUnchanged: the same elements left at their default show a text with '<', '&' and tags as written.
- TestTheBillingUnitStaysWhole (BR-116): rows of M3RadioRow fed by m3.satsMarkupLine with the tail of the 2FA billing
  row, at x3: with a WORD JOINER after the slash no row breaks inside 'sat/tx' or 'BTC/tx'; with the bare '/tx' at
  least one row does (the cell can see the break); the joiner draws no glyph (a width within a pixel of the text
  without it).
- TestPhrasesKeepTheAmountWhole (BR-112): the sentences that hold an amount (the shapes of LnurlPayDialog,
  LnurlWithdrawDialog, ReceiveRequestDialog, PaymentFlow) in their renderers (M3InfoText, MessageDialog, M3Banner) at
  x3: every sentence is drawn as a plain text and wraps, no amount with its non-breaking spaces is split across
  lines; the same sentences with breaking spaces split at least one amount (the cell can see a split).

Linter (the rows are cut out of the product pages as text; the device screenshots of the report are the behaviour
evidence for the pages):
- TestTheRowsOfThePages: the amount row of ReceivePage, «Can send» of InvoicePage, the fee and both maximums of
  NostrSwapServersDialog and the billing row of WalletDetailsPage show the markup (bold whole bitcoins at weight 400;
  below one bitcoin nothing bold; unit BTC '1.50 000 000'; the billing row's '/tx' with a WORD JOINER after the slash,
  BR-116), the fiat value of ReceivePage after it escaped; at x3 every one of them wraps and no group of its amount is
  cut (no exception, BR-115); the details grid of a Nostr server keeps two columns at x1 and puts each label above its
  value at x3 (BR-115); the amount row of ReceivePage and «Can send» take the text of formatMilliSats when the
  amount has msat (the stub then gives a text of its own) and of formatSats when not; ReceivePage's «unspecified» is a
  plain text.
"""
import json
import unittest
from unittest import mock

from . import test_qml_amounts_never_cut as _never_cut
from .test_qml_amounts_never_cut import _MEASURE, _Breaks, _component, _enclosing, scene

NB = '\u00a0'


def nb(text):
    """a hand-written amount with its spaces as the formatter's non-breaking spaces"""
    return text.replace(' ', NB)


FONT_NORMAL = 400
X3 = (150, 2.0)
X1 = (100, 1.0)

# the measure of test_qml_amounts_never_cut, reading also '&nbsp;' and '<br>' of a styled text as the characters drawn
_MEASURE_STYLED = _MEASURE.replace(
    """return t.text.replace(/<[^>]*>/g, '')""",
    """return t.text.replace(/<br>/g, '\\n').replace(/<[^>]*>/g, '').replace(/&nbsp;/g, '\\u00a0')""")
assert _MEASURE_STYLED != _MEASURE
# ... and a cut first group measured whole: its bold whole bitcoins and the rest of the group ('1.50' of '1.50 000 000
# BTC': the measure of test_qml_amounts_never_cut takes the bold part alone)
_MEASURE_STYLED_GROUP = _MEASURE_STYLED.replace(
    """splitProbe.text = bold ? t.text.substring(0, t.text.indexOf('</b>') + 4) : group""",
    """splitProbe.text = bold ? t.text.substring(0, t.text.indexOf('</b>') + 4)
                + group.substring(t.text.substring(t.text.indexOf('<b>') + 3, t.text.indexOf('</b>')).length) : group""")
assert _MEASURE_STYLED_GROUP != _MEASURE_STYLED
_MEASURE_STYLED = _MEASURE_STYLED_GROUP
# ... and only the texts (an item with a font and a contentWidth that has no fontInfo, as the banner's button, is not one)
_MEASURE_TEXTS = _MEASURE.replace("item.contentWidth !== undefined && item.text !== ''",
                                  "item.contentWidth !== undefined && item.fontInfo !== undefined && item.text !== ''")
assert _MEASURE_TEXTS != _MEASURE

_HEAD = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 6000
    visible: true
    property int statusBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    readonly property var amt: ({ satsInt: 150000000, msatsInt: 0, isEmpty: false, isMax: false })
    readonly property string fiatText: Daemon.fx.fiatValue(0) + ' ' + Daemon.fx.fiatCurrency
'''


# --- the helpers -----------------------------------------------------------------------------------------------------

_HELPER_CASES = [
    # (before, amount as the formatter gives it, unit, after) -> the markup
    (('', nb('1 50 000 000'), 'sat', ''), '<b>1</b> 50 000 000 sat'),
    (('', nb('20 000'), 'sat', ''), '20 000 sat'),
    (('', nb('1.50 000 000'), 'BTC', ''), '<b>1</b>.50 000 000 BTC'),
    (('', nb('1 50 000 000.123'), 'sat', ''), '<b>1</b> 50 000 000.123 sat'),
    (('', nb('23 00 000 000'), 'sat', '/tx'), '<b>23</b> 00 000 000 sat/tx'),
    (('0.5% + ', nb('1 50 000 000'), 'sat', ''), '0.5% + <b>1</b> 50 000 000 sat'),
    (('', nb('1 50 000 000'), 'sat', '  (' + nb('1 234,56') + ' CZK)'),
     '<b>1</b> 50 000 000 sat&nbsp; (1&nbsp;234,56 CZK)'),
    (('<b>x</b> & ', nb('20 000'), 'sat', ' <i>'), '&lt;b&gt;x&lt;/b&gt; &amp; 20 000 sat &lt;i&gt;'),
    (('', 'MAX', 'sat', ''), 'MAX sat'),
]
_STYLED_CASES = [
    ('a < b & c > d', 'a &lt; b &amp; c &gt; d'),
    ('a' + NB + 'b', 'a&nbsp;b'),
    ('a   b', 'a&nbsp;&nbsp; b'),
    ('a\nb', 'a<br>b'),
    ('', ''),
]

_SCENE_HELPERS = _HEAD + r'''
    function measure() {
        var cases = JSON.parse(Daemon.fx.fiatValue(0))
        var lines = [], styled = []
        for (var i = 0; i < cases.lines.length; i++) {
            var c = cases.lines[i]
            lines.push(m3.satsMarkupLine(c[0], c[1], c[2], c[3]))
        }
        for (var j = 0; j < cases.styled.length; j++)
            styled.push(m3.styledText(cases.styled[j]))
        return JSON.stringify({ lines: lines, styled: styled })
    }
}
'''


class TestStyledTextHelpers(unittest.TestCase):

    def test_the_line_and_the_escape(self):
        cases = {'lines': [list(args) for args, _ in _HELPER_CASES], 'styled': [t for t, _ in _STYLED_CASES]}
        out = scene('rows-helpers', _SCENE_HELPERS, 100, 1.0, '0', 'sat', fiat=json.dumps(cases))
        self.assertEqual(len(out['lines']), len(_HELPER_CASES))
        for (args, expected), got in zip(_HELPER_CASES, out['lines']):
            with self.subTest(args=args):
                self.assertEqual(got, expected)
        for (text, expected), got in zip(_STYLED_CASES, out['styled']):
            with self.subTest(text=text):
                self.assertEqual(got, expected)


# --- the shared elements ---------------------------------------------------------------------------------------------

# a fiat value with non-breaking spaces — NOT the app's shape (the app's thousands are separated by a plain space:
# _FIAT_APP below);
# it shows that a U+00A0 around the amount stays non-breaking in the styled row
_FIAT = nb('1 234 567,89')
_CCY = 'CZK'
# the fiat value as the app builds it on the request page (track fiat-show, BR-362: qefx.fiatValue(…, false), the core's
# value_str — the thousands separated by a plain space, a point), written by hand for 1 234 567.891 CZK at two decimals
_FIAT_APP = '1 234 567.89'
_PLAIN_TEXT = '<b>Bob</b> & <i>Alice</i> 1 < 2'

_SCENE_SHARED = _HEAD + r'''
    Column {
        width: parent.width
        M3DetailRow {
            id: detail; width: parent.width; label: 'Amount'; textFormat: Text.StyledText
            text: m3.satsMarkupLine('', Config.formatSats(0), Config.baseUnit, '  (' + app.fiatText + ')')
        }
        M3ListItem {
            id: listItem; width: parent.width; headline: 'Can send'; supportingMaxLines: 4
            supportingTextFormat: Text.StyledText
            supporting: m3.satsMarkupLine('', Config.formatSats(0), Config.baseUnit, '')
        }
        ColumnLayout {
            width: parent.width
            M3RadioRow {
                id: radio; headline: '1 tx'; supportingTextFormat: Text.StyledText
                supporting: m3.satsMarkupLine('', Config.formatSats(0), Config.baseUnit, '/tx')
            }
        }
        M3Text {
            id: feeText; width: parent.width; role: 'bodyMedium'; wrapMode: Text.Wrap; textFormat: Text.StyledText
            text: m3.satsMarkupLine('0.5% + ', Config.formatSats(0), Config.baseUnit, '')
        }
        // the default format of each: a plain text as written
        M3DetailRow { id: detailPlain; width: parent.width; label: 'Name'; text: app.plainText }
        M3ListItem { id: listPlain; width: parent.width; headline: 'Name'; supporting: app.plainText }
        ColumnLayout { width: parent.width; M3RadioRow { id: radioPlain; headline: 'Name'; supporting: app.plainText } }
        M3DetailRow { id: detailAmountPlain; width: parent.width; label: 'Amount'; text: Config.formatSats(0) + ' sat' }
        // a supporting markup longer than its column whose characters fit it: one line, the row 72 high
        M3ListItem {
            id: listFit; width: 300; headline: 'Can send'; supportingMaxLines: 4; supportingTextFormat: Text.StyledText
            supporting: m3.satsMarkupLine('', Config.formatSats(0), Config.baseUnit, '  (' + app.fiatText + ')')
        }
    }
    readonly property string plainText: '<b>Bob</b> & <i>Alice</i> 1 < 2'
    TextMetrics { id: rawMarkup }
''' + _MEASURE_STYLED + r'''
    function measure() {
        var col = listFit.contentItem.children[1]
        var supportingText = col.children[1]
        rawMarkup.font = supportingText.font
        rawMarkup.text = listFit.supporting
        return JSON.stringify({ textScale: m3.textScale, controls: {
            detail: boxes(detail), listItem: boxes(listItem), radio: boxes(radio), text: boxes(feeText),
            detailPlain: boxes(detailPlain), listPlain: boxes(listPlain), radioPlain: boxes(radioPlain),
            detailAmountPlain: boxes(detailAmountPlain), listFit: boxes(listFit) },
            listFit: { height: listFit.height, column: supportingText.width, markupWidth: rawMarkup.advanceWidth,
                       drawn: supportingText.contentWidth, lines: supportingText.lineCount } })
    }
}
'''
# the same rows in a narrower column (review B, fix round 1: one width lets a line break land on a space by chance);
# the window stays 360 dp
_NARROW = 296
_SCENE_SHARED_NARROW = _SCENE_SHARED.replace('    Column {\n        width: parent.width\n        M3DetailRow {',
                                             '    Column {\n        width: %d\n        M3DetailRow {' % _NARROW)
assert _SCENE_SHARED_NARROW != _SCENE_SHARED
_SHARED_SCENES = (('rows-shared', _SCENE_SHARED), ('rows-shared-narrow', _SCENE_SHARED_NARROW))

# the amount of each run, the unit and the markup of the amount with its unit
_RUNS = (
    (nb('1 50 000 000'), 'sat', '<b>1</b> 50 000 000 sat'),
    (nb('20 000'), 'sat', '20 000 sat'),
    (nb('1.50 000 000'), 'BTC', '<b>1</b>.50 000 000 BTC'),
    (nb('21000000 00 000 000'), 'sat', '<b>21000000</b> 00 000 000 sat'),
)
_FIAT_MARKUP = '&nbsp; (1&nbsp;234&nbsp;567,89 CZK)'
_FIAT_SHOWN = '  (' + _FIAT + ' CZK)'


def _line_starts(box):
    """where each line starts, in the characters of a wrapped text (the probe of _MEASURE)"""
    starts, at = [], 0
    for line in box['split'] or [box['text']]:
        starts.append(at)
        at += len(line)
    return starts


def _breaks_inside_groups(box, amount, word_wider_than_the_line_may_be_cut=False):
    """the line starts that fall inside the amount `amount` of `box` (its groups joined by spaces; found whether the
    box shows them with spaces or non-breaking spaces) other than right after a space: a group of the rule (the whole
    bitcoins, then 2-3-3; split at a space or a non-breaking space) cut in two. For an amount there is no exception
    (BR-115): a group wider than its line is a cut too. Only a text that is not an amount (the fiat value) may pass
    `word_wider_than_the_line_may_be_cut`: a word of it that alone is wider than the line is cut wherever it must be
    (the probe measures the word between two breaking spaces, so a run glued by non-breaking spaces is never taken for
    one)."""
    text = box['text']
    rule = text.replace(NB, ' ')
    i = rule.find(amount)
    assert i >= 0, (amount, box)
    bad = []
    for s in _line_starts(box)[1:]:
        if not i < s < i + len(amount) or text[s - 1] == ' ':
            continue
        a, e = rule.rfind(' ', 0, s) + 1, rule.find(' ', s)
        group = rule[a:e if e >= 0 else len(rule)]
        if not (word_wider_than_the_line_may_be_cut
                and any(c['group'] == group and c['width'] > box['inner'] + 0.5 for c in box['cuts'])):
            bad.append((s, group))
    return bad


def _plain(markup):
    """the characters a markup draws (written for the literals of this file)"""
    return markup.replace('<b>', '').replace('</b>', '').replace('&nbsp;', NB).replace('&lt;', '<') \
        .replace('&gt;', '>').replace('&amp;', '&')


class TestSharedRowsWithAnAmount(_Breaks):

    SHAPES = {  # control: (before, after) of the markup
        'detail': ('', _FIAT_MARKUP), 'listItem': ('', ''), 'radio': ('', '/tx'), 'text': ('0.5% + ', '')}

    def _one(self, controls, name, markup):
        found = [b for b in controls[name] if b['styled']]
        self.assertEqual([b['markup'] for b in found], [markup], controls[name])
        return found[0]

    def test_the_markup_is_shown(self):
        for amount, unit, amount_markup in _RUNS:
            for setting, phone in (X1, X3):
                controls = scene('rows-shared', _SCENE_SHARED, setting, phone, amount, unit, fiat=_FIAT,
                                 ccy=_CCY)['controls']
                for name, (before, after) in self.SHAPES.items():
                    markup = before + amount_markup + after
                    with self.subTest(amount=amount, setting=setting, control=name):
                        b = self._one(controls, name, markup)
                        self.assertEqual((b['text'], b['weight'], b['truncated']), (_plain(markup), FONT_NORMAL, False))

    def test_the_fiat_value_keeps_its_gap_and_its_non_breaking_spaces(self):
        # the plain row before BR-111 drew the amount's groups with spaces, then two spaces; StyledText draws one space
        # for a run, so the gap is a non-breaking space and a space — as wide, the line still breaks after it — and a
        # non-breaking space inside the fiat text stays one (_FIAT is not the app's shape: the case below is)
        controls = scene('rows-shared', _SCENE_SHARED, 100, 1.0, _RUNS[0][0], 'sat', fiat=_FIAT, ccy=_CCY)['controls']
        b = self._one(controls, 'detail', '<b>1</b> 50 000 000 sat' + _FIAT_MARKUP)
        self.assertEqual(b['text'], '1 50 000 000 sat\u00a0 (1\u00a0234\u00a0567,89 CZK)')

    def test_the_fiat_value_as_the_app_builds_it(self):
        # review B, fix round 1 (I-5): the fiat value as the request page gives it — its thousands separated by a space, a
        # point (track fiat-show); a break between its groups is allowed, inside a group it is not (plan fiat-show v2 N5)
        for scene_name, qml in _SHARED_SCENES:
            for setting, phone in (X1, X3):
                with self.subTest(scene=scene_name, setting=setting):
                    controls = scene(scene_name, qml, setting, phone, _RUNS[0][0], 'sat', fiat=_FIAT_APP,
                                     ccy=_CCY)['controls']
                    b = self._one(controls, 'detail', '<b>1</b> 50 000 000 sat&nbsp; (1 234 567.89 CZK)')
                    self.assertEqual((b['text'], b['weight'], b['truncated']),
                                     ('1 50 000 000 sat' + NB + ' (1 234 567.89 CZK)', FONT_NORMAL, False))
                    if setting == X3[0]:
                        self.assertGreaterEqual(b['lines'], 2, b)  # the state is produced: the line wraps
                        self.assertEqual(_breaks_inside_groups(b, '1 50 000 000 sat'), [], b)
                        # the fiat value is not cut either (a text, not an amount: a word of it that alone is wider
                        # than the line is cut wherever it must be — the narrow column at x3; the full one keeps it
                        # whole)
                        self.assertEqual(_breaks_inside_groups(b, '(1 234 567.89 CZK)',
                                                               word_wider_than_the_line_may_be_cut=True), [], b)

    def test_at_x3_the_line_breaks_between_groups(self):
        for (scene_name, qml), (amount, unit, amount_markup) in [(s, r) for s in _SHARED_SCENES for r in _RUNS]:
            out = scene(scene_name, qml, X3[0], X3[1], amount, unit, fiat=_FIAT, ccy=_CCY)
            self.assertEqual(out['textScale'], 3)
            for name, (before, after) in self.SHAPES.items():
                markup = before + amount_markup + after
                with self.subTest(scene=scene_name, amount=amount, control=name):
                    b = self._one(out['controls'], name, markup)
                    if amount == nb('21000000 00 000 000') or name == 'detail':
                        self.assertGreaterEqual(b['lines'], 2, b)  # the state is produced: the line wraps
                    self.assertFalse(b['truncated'], b)
                    if b['lines'] > 1:  # the probe lays the text out as the text itself does
                        self.assertEqual((len(b['split']), ''.join(b['split'])), (b['lines'], b['text']), b)
                    self.assertEqual(_breaks_inside_groups(b, amount.replace(NB, ' ') + ' ' + unit), [], b)

    def test_a_list_row_is_measured_by_its_characters(self):
        out = scene('rows-shared', _SCENE_SHARED, 100, 1.0, _RUNS[0][0], 'sat', fiat=_FIAT, ccy=_CCY)['listFit']
        # the state: the characters fit the column, the markup as text would not
        self.assertLess(out['drawn'], out['column'], out)
        self.assertGreater(out['markupWidth'], out['column'], out)
        self.assertEqual((out['lines'], out['height']), (1, 72), out)


class TestPlainConsumersUnchanged(unittest.TestCase):

    def test_a_plain_text_is_shown_as_written(self):
        controls = scene('rows-shared', _SCENE_SHARED, 100, 1.0, _RUNS[0][0], 'sat', fiat=_FIAT, ccy=_CCY)['controls']
        for name in ('detailPlain', 'listPlain', 'radioPlain'):
            with self.subTest(control=name):
                got = [(b['styled'], b['markup']) for b in controls[name] if b['text'] == _PLAIN_TEXT]
                self.assertEqual(got, [(False, _PLAIN_TEXT)], controls[name])
        got = [(b['styled'], b['markup']) for b in controls['detailAmountPlain'] if b['text'] != 'Amount']
        self.assertEqual(got, [(False, nb('1 50 000 000') + ' sat')])


# --- the unit of the 2FA billing row (BR-116) -------------------------------------------------------------------------

WJ = '⁠'  # WORD JOINER: no line break on either side of it
# the per-tx amounts of the billing rows, as the formatter gives them (sat and BTC), from short to long
_BILLING_AMOUNTS = (nb('500'), nb('2 500'), nb('5 000'), nb('25 000'), nb('50 000'), nb('2 50 000'), nb('1 50 000 000'),
                    nb('0.00 002 500'), nb('0.00 050 000'))

_SCENE_BILLING = _HEAD + r"""
    readonly property var cases: JSON.parse(Daemon.fx.fiatValue(0))
    Column {
        id: rows
        x: 16
        width: 328
        Repeater {
            model: app.cases.rows
            delegate: ColumnLayout {
                width: rows.width
                M3RadioRow {
                    headline: 'Pay every 20 transactions'; supportingTextFormat: Text.StyledText
                    supporting: m3.satsMarkupLine('', modelData[0], modelData[1], modelData[2])
                }
            }
        }
    }
    // the joiner draws nothing: the same width with and without it, at the font of the row's supporting line
    M3Text { id: withJoiner; role: 'bodyMedium'; textFormat: Text.StyledText; text: m3.styledText('sat/' + app.cases.wj + 'tx') }
    M3Text { id: withoutJoiner; role: 'bodyMedium'; textFormat: Text.StyledText; text: m3.styledText('sat/tx') }
""" + _MEASURE_STYLED + r"""
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, rows: boxes(rows),
                                joiner: { with: withJoiner.contentWidth, without: withoutJoiner.contentWidth,
                                          text: withJoiner.text, lines: withJoiner.lineCount } })
    }
}
"""


def _billing_rows(tail):
    return [[a, 'BTC' if '.' in a else 'sat', tail] for a in _BILLING_AMOUNTS]


def _unit_split(box, unit_with_tail):
    """True when the characters of `unit_with_tail` (the unit and its '/tx') lie on more than one line of `box`"""
    starts, at = [], 0
    for line in box['split'] or [box['text']]:
        starts.append(at)
        at += len(line)
    i = box['text'].rfind(unit_with_tail)
    assert i >= 0, (unit_with_tail, box)
    line_of = lambda k: max(n for n, st in enumerate(starts) if st <= k)
    return line_of(i) != line_of(i + len(unit_with_tail) - 1)


class TestTheBillingUnitStaysWhole(unittest.TestCase):
    """BR-116: the per-tx unit of the 2FA billing row ('sat/tx', 'BTC/tx') at x3 in M3RadioRow rows 328 wide, fed by
    m3.satsMarkupLine as WalletDetailsPage feeds it: with a WORD JOINER after the slash no row breaks inside the unit;
    without it at least one row breaks after the slash (the cell can see the break); the joiner draws no glyph."""

    def _run(self, tail):
        out = scene('rows-billing', _SCENE_BILLING, X3[0], X3[1], '0', 'sat',
                    fiat=json.dumps({'rows': _billing_rows(tail), 'wj': WJ}))
        self.assertEqual(out['textScale'], 3)
        found = []
        for amount, unit, _tail in _billing_rows(tail):
            text = amount + ' ' + unit + tail
            boxes = [b for b in out['rows'] if b['styled'] and b['text'].replace(NB, ' ') == text.replace(NB, ' ')]
            self.assertEqual(len(boxes), 1, (text, out['rows']))
            b = boxes[0]
            self.assertFalse(b['truncated'], b)
            if b['lines'] > 1:  # the probe lays the text out as the text itself does
                self.assertEqual((len(b['split']), ''.join(b['split'])), (b['lines'], b['text']), b)
            found.append((amount, b['lines'], _unit_split(b, unit + tail)))
        return out, found

    def test_with_the_joiner_the_unit_is_never_split(self):
        out, found = self._run('/' + WJ + 'tx')
        print('billing rows with the joiner (amount, lines, unit split):', found)
        self.assertEqual([split for _a, _l, split in found], [False] * len(_BILLING_AMOUNTS), found)
        self.assertGreaterEqual(max(lines for _a, lines, _s in found), 2, found)  # the state: rows do wrap
        joiner = out['joiner']
        print('sat/tx with and without the joiner (px):', joiner['with'], joiner['without'])
        self.assertEqual((joiner['text'], joiner['lines']), ('sat/' + WJ + 'tx', 1), joiner)
        # it draws no glyph: the width differs by less than a pixel (the kerning of '/' and 't'), a missing-glyph box
        # would be as wide as a letter
        self.assertLess(abs(joiner['with'] - joiner['without']), 1, joiner)

    def test_without_the_joiner_a_unit_is_split(self):
        _out, found = self._run('/tx')
        print('billing rows without the joiner (amount, lines, unit split):', found)
        self.assertIn(True, [split for _a, _l, split in found], found)


# --- the sentences with an amount (BR-112) ---------------------------------------------------------------------------

def _sentences(a):
    """the English sentences of the app that hold an amount `a` (the source strings with their arguments, by hand)"""
    return {
        'lnurlPay': 'Amount must be between %s and %s sat' % (a, a),
        'withdrawLow': ('Too little incoming liquidity to satisfy this withdrawal request.\n\nCan receive: %s sat\n'
                        'Minimum withdrawal amount: %s sat\n\nDo a submarine swap in the \'Channels\' tab to get more '
                        'incoming liquidity.') % (a, a),
        'withdrawBetween': 'Amount must be between %s and %s sat' % (a, a),
        'withdrawWarn': ('The maximum withdrawable amount (%s sat) is larger than what your channels can receive (%s '
                         'sat). You may need to do a submarine swap to increase your incoming liquidity.') % (a, a),
        'receiveDialog': ("You don't have channels with enough inbound liquidity to receive this payment. Request at "
                          "least %s to open a channel just-in-time.") % a,
        'banner': ('You do not have enough on-chain funds to protect your Lightning channels. You should have at least '
                   '%s sat on-chain in order to be able to sweep channel outputs.') % a,
    }


_SCENE_PHRASES = _HEAD + r'''
    readonly property var phrases: JSON.parse(Daemon.fx.fiatValue(0))
    ColumnLayout {
        x: 16
        width: 328
        M3InfoText { id: lnurlPay; Layout.fillWidth: true; compact: true; text: app.phrases.lnurlPay }
        M3InfoText { id: withdrawLow; Layout.fillWidth: true; compact: true; text: app.phrases.withdrawLow
                     iconStyle: M3InfoText.IconStyle.Error }
        M3InfoText { id: withdrawBetween; Layout.fillWidth: true; compact: true; text: app.phrases.withdrawBetween }
        M3InfoText { id: withdrawWarn; Layout.fillWidth: true; compact: true; text: app.phrases.withdrawWarn
                     iconStyle: M3InfoText.IconStyle.Warn }
        M3Banner { id: banner; Layout.fillWidth: true; Component.onCompleted: show(app.phrases.banner, function() {}) }
    }
    MessageDialog { id: dialog; text: app.phrases.receiveDialog; Component.onCompleted: open() }
''' + _MEASURE_TEXTS + r'''
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, controls: {
            lnurlPay: boxes(lnurlPay), withdrawLow: boxes(withdrawLow), withdrawBetween: boxes(withdrawBetween),
            withdrawWarn: boxes(withdrawWarn), banner: boxes(banner), receiveDialog: boxes(dialog.contentItem) } })
    }
}
'''

_PHRASE_AMOUNTS = (nb('20 000 000'), nb('20 000'))
# the amounts each sentence holds
_AMOUNTS_PER_SENTENCE = {'lnurlPay': 2, 'withdrawLow': 2, 'withdrawBetween': 2, 'withdrawWarn': 2, 'receiveDialog': 1,
                         'banner': 1}


def _split_amounts(box, amount):
    """per occurrence of `amount` in the text of `box`: True when its characters lie on more than one line"""
    starts, at = [], 0
    for line in box['split']:
        starts.append(at)
        at += len(line)
    line_of = lambda i: max(k for k, s in enumerate(starts) if s <= i)
    text, out, i = box['text'], [], box['text'].find(amount)
    while i >= 0:
        out.append(line_of(i) != line_of(i + len(amount) - 1))
        i = text.find(amount, i + 1)
    return out


class TestPhrasesKeepTheAmountWhole(unittest.TestCase):

    def _run(self, amount):
        phrases = _sentences(amount)
        out = scene('rows-phrases', _SCENE_PHRASES, X3[0], X3[1], '0', 'sat', fiat=json.dumps(phrases))
        self.assertEqual(out['textScale'], 3)
        found = {}
        for name, text in phrases.items():
            boxes = [b for b in out['controls'][name] if b['text'] == text]
            self.assertEqual(len(boxes), 1, (name, out['controls'][name]))
            # drawn as a plain text: a non-breaking space holds there (Text.StyledText lays a bare U+00A0 out as a
            # breaking space — the probe of this track's log)
            self.assertEqual(boxes[0]['styled'], False, boxes[0])
            self.assertGreaterEqual(boxes[0]['lines'], 2, boxes[0])  # the state is produced: the sentence wraps
            self.assertEqual(len(boxes[0]['split']), boxes[0]['lines'], boxes[0])  # the probe lays it out alike
            found[name] = _split_amounts(boxes[0], amount)
        return found

    def test_no_amount_is_split(self):
        for amount in _PHRASE_AMOUNTS:
            found = self._run(amount)
            for name, splits in found.items():
                with self.subTest(amount=amount, sentence=name):
                    self.assertEqual(splits, [False] * _AMOUNTS_PER_SENTENCE[name])

    def test_with_breaking_spaces_an_amount_is_split(self):
        # the cell can see a split: the same sentences with the groups joined by breaking spaces
        found = self._run(nb('20 000 000').replace(NB, ' '))
        self.assertIn(True, [s for splits in found.values() for s in splits], found)


# --- the rows of the pages (linter) ----------------------------------------------------------------------------------

def _pages_rows_scene():
    receive = _enclosing('ReceivePage.qml', 'M3DetailRow', "label: qsTranslate('ReceiveDialog', 'Amount')")
    can_send = _enclosing('InvoicePage.qml', 'InfoItem', "headline: qsTranslate('BalanceDetails', 'Can send')")
    # (the scene's wallet stub has no isLightning: the row is shown as on a Lightning wallet)
    can_send = can_send.replace('Daemon.currentWallet.isLightning', 'true')
    nostr = _enclosing('NostrSwapServersDialog.qml', 'GridLayout', 'model.max_reverse_amount').replace('model.',
                                                                                                    'nostrModel.')
    billing = _enclosing('WalletDetailsPage.qml', 'M3RadioRow', 'modelData.sats_per_tx').replace(
        'ButtonGroup.group: billinggroup', '').replace('delegate: M3RadioRow', 'M3RadioRow')
    for block in (receive, can_send, nostr, billing):
        assert block, 'a row was not found in its page'
    return _HEAD + '\n'.join((_component('InvoicePage.qml', 'InfoItem'),
                              _component('NostrSwapServersDialog.qml', 'ServerLabel'))) + r'''
    // (_limitShown: BR-273, the line under the amount being entered is not shown here — the row is: amounts-tile N8)
    QtObject { id: root; property bool _ready: true; property bool _isLightning: true; property string _fiatText: app.fiatText
               property bool _limitShown: false }
    QtObject { id: request; property var amount: app.amt }
    // (invoice-can-send, plan v2 D3: the row reads the invoice's «Can send»; here the wallet stub's amount)
    QtObject { id: invoice; property var lightningCanSend: Daemon.currentWallet.lightningCanSend }
    QtObject { id: nostrModel; property string server_pubkey: 'ab'.repeat(32); property real percentage_fee: 0.5
               property var mining_fee: 1500; property string timestamp: '2026-11-22'; property var max_forward_amount: 1
               property var max_reverse_amount: 1 }
    QtObject { id: modelData; property string text: '1 tx'; property int value: 1; property var sats_per_tx: 1 }
    Column {
        x: 16
        width: 328
        ColumnLayout { id: receiveRow; width: parent.width
''' + receive + r'''
        }
        ColumnLayout { id: canSendRow; width: parent.width
''' + can_send + r'''
        }
        // the details grid of a server row: the full-screen dialog's row 360 wide, its paddings 16 + 16, the colour
        // strip 8 and the spacing 16 before the grid
        ColumnLayout { id: nostrRow; width: 304
''' + nostr + r'''
        }
        ColumnLayout { id: billingRow; width: parent.width
''' + billing + r'''
        }
    }
''' + _MEASURE_STYLED + r'''
    function measure() {
        return JSON.stringify({ textScale: m3.textScale, controls: {
            receive: boxes(receiveRow), canSend: boxes(canSendRow), nostr: boxes(nostrRow), billing: boxes(billingRow) },
            nostrGrid: nostrGridOf(nostrRow) })
    }
    // the details grid of the server row: its columns, and the x of each text (a label above its value: the same x)
    function nostrGridOf(item) {
        var grid = null
        for (var i = 0; i < item.children.length && !grid; i++)
            if (item.children[i].columns !== undefined)
                grid = item.children[i]
        var xs = []
        for (var j = 0; j < grid.children.length; j++)
            xs.push(Math.round(grid.children[j].x))
        return { columns: grid.columns, xs: xs }
    }
}
'''


# the msat branch (review A, fix round 1): the stub of test_qml_amounts_never_cut with formatMilliSats giving a text of
# its own (formatSats gives the run's amount) and the amounts of the scene carrying a given msatsInt
_STUB_MSAT = "def formatMilliSats(self, v, with_unit=True): return args['amount']"
_STUB_AMOUNT = "AMOUNT = {'satsInt': -150000000 if args['amount'].startswith('-') else 150000000, 'msatsInt': 0,"
_HEAD_AMOUNT = "readonly property var amt: ({ satsInt: 150000000, msatsInt: 0,"
_MSAT_TEXT = nb('1 50 000 000.123')


def _run_msat(qml, msats_int):
    """the pages scene at x1 with formatSats -> '1 50 000 000', formatMilliSats -> _MSAT_TEXT, msatsInt `msats_int` on
    the request's amount (QML) and on «Can send» (the wallet stub)"""
    script = _never_cut._SCRIPT
    assert script.count(_STUB_MSAT) == 1 and script.count(_STUB_AMOUNT) == 1 and qml.count(_HEAD_AMOUNT) == 1
    script = script.replace(_STUB_MSAT, _STUB_MSAT.replace("args['amount']", repr(_MSAT_TEXT))).replace(
        _STUB_AMOUNT, _STUB_AMOUNT.replace("'msatsInt': 0,", "'msatsInt': %d," % msats_int))
    qml = qml.replace(_HEAD_AMOUNT, _HEAD_AMOUNT.replace('msatsInt: 0,', 'msatsInt: %d,' % msats_int))
    with mock.patch.object(_never_cut, '_SCRIPT', script):
        return _never_cut.run_scene(qml, X1[0], X1[1], nb('1 50 000 000'), 'sat', fiat=_FIAT, ccy=_CCY)


class TestTheRowsOfThePages(_Breaks):
    """linter (the rows are cut out of ReceivePage.qml, InvoicePage.qml, NostrSwapServersDialog.qml and
    WalletDetailsPage.qml as text)"""

    def test_an_amount_with_msat_takes_the_msat_text(self):
        """linter — the amount row of ReceivePage and «Can send» of InvoicePage: msatsInt not zero → the text of
        formatMilliSats, zero → the text of formatSats (the two stubs give different texts)"""
        for msats_int, amount_markup in ((150000000123, '<b>1</b> 50 000 000.123 sat'),
                                         (0, '<b>1</b> 50 000 000 sat')):
            controls = _run_msat(_pages_rows_scene(), msats_int)['controls']
            with self.subTest(msatsInt=msats_int):
                got = {name: [(b['markup'], b['text']) for b in controls[name] if b['styled']]
                       for name in ('receive', 'canSend')}
                self.assertEqual(got, {'receive': [(amount_markup + _FIAT_MARKUP,
                                                    _plain(amount_markup + _FIAT_MARKUP))],
                                       'canSend': [(amount_markup, _plain(amount_markup))]})

    def test_an_unspecified_amount_stays_plain(self):
        """linter — the amount row of ReceivePage for a request with no amount: 'unspecified' as a plain text"""
        qml = _pages_rows_scene()
        row = 'QtObject { id: request; property var amount: app.amt }'
        self.assertEqual(qml.count(row), 1)
        qml = qml.replace(row, 'QtObject { id: request; property var amount: '
                               '({ satsInt: 0, msatsInt: 0, isEmpty: true, isMax: false }) }')
        controls = scene('rows-pages-unspecified', qml, X1[0], X1[1], nb('1 50 000 000'), 'sat', fiat=_FIAT,
                         ccy=_CCY)['controls']
        self.assertEqual([(b['text'], b['markup'], b['styled']) for b in controls['receive']],
                         [('Amount', 'Amount', False), ('unspecified', 'unspecified', False)])

    def _expected(self, amount_markup):
        return {'receive': [amount_markup + _FIAT_MARKUP], 'canSend': [amount_markup],
                'nostr': sorted(['0.5% + ' + amount_markup, amount_markup, amount_markup]),
                'billing': [amount_markup + '/' + WJ + 'tx']}

    def test_the_rows_show_the_markup(self):
        """linter"""
        for amount, unit, amount_markup in _RUNS:
            for setting, phone in (X1, X3):
                controls = scene('rows-pages', _pages_rows_scene(), setting, phone, amount, unit, fiat=_FIAT,
                                 ccy=_CCY)['controls']
                for name, markups in self._expected(amount_markup).items():
                    with self.subTest(amount=amount, setting=setting, row=name):
                        styled = [b for b in controls[name] if b['styled']]
                        self.assertEqual(sorted(b['markup'] for b in styled), markups, controls[name])
                        for b in styled:
                            self.assertEqual((b['text'], b['weight'], b['truncated']),
                                             (_plain(b['markup']), FONT_NORMAL, False))

    def test_the_nostr_grid_puts_the_label_above_its_value_only_at_x3(self):
        """linter — BR-115: the details grid of a Nostr server row (cut out of NostrSwapServersDialog.qml) keeps its
        two columns at x1 (the label left, the value right of it) and stacks at x3 (each text at the left edge, the
        label above its value)"""
        for amount, unit, _markup in _RUNS:
            for (setting, phone), columns in ((X1, 2), (X3, 1)):
                grid = scene('rows-pages', _pages_rows_scene(), setting, phone, amount, unit, fiat=_FIAT,
                             ccy=_CCY)['nostrGrid']
                with self.subTest(amount=amount, setting=setting):
                    self.assertEqual(grid['columns'], columns, grid)
                    # five labels and five values; at x1 the values right of the labels, at x3 all at x 0
                    self.assertEqual(len(grid['xs']), 10, grid)
                    if columns == 1:
                        self.assertEqual(set(grid['xs']), {0}, grid)
                    else:
                        self.assertEqual(set(grid['xs'][0::2]), {0}, grid)
                        self.assertEqual(len(set(grid['xs'][1::2])), 1, grid)
                        self.assertGreater(grid['xs'][1], 0, grid)

    def test_at_x3_the_rows_break_between_groups(self):
        """linter"""
        for amount, unit, amount_markup in _RUNS:
            if amount == nb('20 000'):
                continue  # (short: not every row wraps; its groups are whole in the cell above)
            out = scene('rows-pages', _pages_rows_scene(), X3[0], X3[1], amount, unit, fiat=_FIAT, ccy=_CCY)
            self.assertEqual(out['textScale'], 3)
            for name, markups in self._expected(amount_markup).items():
                with self.subTest(amount=amount, row=name):
                    # the texts that show the amount, whatever their format (a plain one with the formatter's
                    # non-breaking spaces included: the line then cannot break between the groups)
                    shown = amount.replace(NB, ' ') + ' ' + unit
                    texts = [b for b in out['controls'][name] if shown in b['text'].replace(NB, ' ')]
                    self.assertEqual(len(texts), len(markups), out['controls'][name])
                    for b in texts:
                        self.assertGreaterEqual(b['lines'], 2, b)  # the state is produced: the line wraps
                        self.assertFalse(b['truncated'], b)
                        self.assertEqual((len(b['split']), ''.join(b['split'])), (b['lines'], b['text']), b)
                        self.assertEqual(_breaks_inside_groups(b, amount.replace(NB, ' ') + ' ' + unit), [], b)


# --- BR-540 (receive-parts-ui plan v1 D3, check E1): «≈» before an estimate ------------------------------------------

APPROX = '\u2248' + NB   # «≈» and a no-break space, written by hand (m3.approxPrefix is what the cell measures)
LRI, PDI = '\u2066', '\u2069'

# (text, unit) -> the markup of m3.satsMarkup, literals by hand from BR-31's rule and the plan-check's E1
_APPROX_MARKUP = [
    ((APPROX + nb('262 080'), 'sat'), '≈&nbsp;262 080'),
    ((APPROX + nb('1 23 456 789'), 'sat'), '≈&nbsp;<b>1</b> 23 456 789'),
    ((APPROX + nb('0.00 262 080'), 'BTC'), '≈&nbsp;0.00 262 080'),
    ((LRI + APPROX + nb('262 080') + ' sat' + PDI, 'sat'), LRI + '≈&nbsp;262 080 sat' + PDI),
    ((LRI + APPROX + nb('1 23 456 789') + ' sat' + PDI, 'sat'), LRI + '≈&nbsp;<b>1</b> 23 456 789 sat' + PDI),
    # without the prefix: as on the base
    ((nb('262 080'), 'sat'), '262 080'),
    ((nb('-1 23 456 789'), 'sat'), '-<b>1</b> 23 456 789'),
]
# text -> m3.satsGroups: the prefix glued to the first group, never a group of its own
_APPROX_GROUPS = [
    (APPROX + nb('262 080'), [APPROX + '262', '080']),
    (APPROX + '1500000000', [APPROX + '1500000000']),
    (LRI + APPROX + nb('262 080'), [LRI + APPROX + '262', '080']),
    (nb('262 080'), ['262', '080']),
]

_SCENE_APPROX_HELPERS = _HEAD + r'''
    function measure() {
        var cases = JSON.parse(Daemon.fx.fiatValue(0))
        var markup = [], groups = []
        for (var i = 0; i < cases.markup.length; i++)
            markup.push(m3.satsMarkup(cases.markup[i][0], cases.markup[i][1]))
        for (var j = 0; j < cases.groups.length; j++)
            groups.push(m3.satsGroups(cases.groups[j]))
        return JSON.stringify({ prefix: m3.approxPrefix, markup: markup, groups: groups })
    }
}
'''


class TestApproxPrefix(_Breaks):
    """BR-540 (plan receive-parts-ui v1 D3, check E1): m3.satsParts reads «≈» + U+00A0 as a part of the sign in every
    branch — the whole bitcoins stay bold, the markup glues the sign to the digits ('&nbsp;'), the groups keep it on
    the first group; a text without it is as before. And the «Can receive» row of «Wallet balance» (M3Amount with the
    prefix: M above X) at x2 / x2.6 / x4: the amount whole, «≈» on the line of its first group, a wrapped line breaking
    only between groups."""

    def test_the_markup_and_the_groups(self):
        cases = {'markup': [list(a) for a, _ in _APPROX_MARKUP], 'groups': [t for t, _ in _APPROX_GROUPS]}
        out = scene('rows-approx-helpers', _SCENE_APPROX_HELPERS, 100, 1.0, '0', 'sat', fiat=json.dumps(cases))
        self.assertEqual(out['prefix'], APPROX)
        self.assertEqual(len(out['markup']), len(_APPROX_MARKUP))
        for (args, expected), got in zip(_APPROX_MARKUP, out['markup']):
            with self.subTest(args=args):
                self.assertEqual(got, expected)
        self.assertEqual(len(out['groups']), len(_APPROX_GROUPS))
        for (text, expected), got in zip(_APPROX_GROUPS, out['groups']):
            with self.subTest(text=text):
                self.assertEqual(got, expected)

    def test_the_can_receive_row_is_whole_with_its_prefix(self):
        """linter: the row is cut out of BalanceDetailsPage.qml as text (the pages scene of test_qml_amounts_never_cut);
        at x2 / x2.6 / x4 the prefixed amount is shown whole, «≈» first, not cut. (It never wraps here: M3AmountText
        shrinks the digits to their 100 % size first; the glue is measured in the narrow amount below.)"""
        qml = _never_cut._pages_scene().replace(_MEASURE, _MEASURE_STYLED)
        for amount, unit, fiat in _never_cut.BREAK_RUNS:
            for setting, phone in _never_cut.SCALES:
                boxes = scene('pages-approx', qml, setting, phone, amount, unit, fiat=fiat, ccy=_never_cut.CCY,
                              approx=True)['controls']['canReceive']
                with self.subTest(amount=amount, setting=setting, phone=phone):
                    shown = [b for b in boxes if b['text'].startswith('\u2248')]
                    self.assertEqual([b['text'] for b in shown], [APPROX + amount], boxes)
                    self.assertFalse(shown[0]['truncated'], shown[0])
                    self.assertLessEqual(shown[0]['x'] + shown[0]['w'], 360 + 0.5, shown[0])

    def test_a_wrapped_prefixed_amount_keeps_the_sign_on_its_first_group(self):
        """M3AmountText (sats) where each group fits its line but the amount does not — 60 dp at 100 %, 150 dp at x2.6
        (narrower, a group itself is wider than the line and R-1 lets it be cut): «≈ 262 080» and «≈ 1 23 456 789» wrap
        (the state is produced: 2 lines or more), the first line starts with «≈» + U+00A0 and the first group's digits,
        every line but the last ends between groups"""
        qml = _HEAD + r'''
    Column {
        width: parent.width
        M3AmountText { id: narrow; width: m3.textScale > 1 ? 150 : 60; sats: true; fit: false
                       amountText: m3.approxPrefix + Config.formatSats(0) }
    }
''' + _MEASURE_STYLED + r'''
    function measure() { return JSON.stringify({ textScale: m3.textScale, controls: { narrow: boxes(narrow) } }) }
}
'''
        for amount, first in ((nb('262 080'), '262'), (nb('1 23 456 789'), '1')):
            for setting, phone in ((100, 1.0), (200, 1.3)):
                boxes = scene('narrow-approx', qml, setting, phone, amount, 'sat', fiat=_FIAT, ccy=_CCY)['controls']['narrow']
                with self.subTest(amount=amount, setting=setting):
                    shown = [b for b in boxes if b['text'].startswith('\u2248')]
                    self.assertEqual([APPROX + amount.replace(NB, ' ')], [b['text'] for b in shown], boxes)
                    b = shown[0]
                    self.assertGreaterEqual(b['lines'], 2, b)
                    self.assertTrue(b['split'][0].startswith(APPROX + first), b['split'])
                    self.assert_breaks_between_groups(('narrow', setting), [b], {b['text']})
