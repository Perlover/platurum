"""Platurum, track text-size (BR-55), fix round 3 (reviewer A, D-1): the amount input M3AmountField with the "Max"
switch after its unit (InvoicePage: an invoice or address without an amount; OpenChannelDialog) at a large text size.

Behaviour: the real control (controls/M3AmountField.qml) with a real Switch as its trailing item, offscreen Qt with the
app's Material style, Roboto and the fixed font PT Mono (the stubs and the measure of test_qml_amounts_never_cut.py), in
the content column of a 360 dp phone (x 16, 360 - 2 x 16 = 328 wide), the window font as main.qml sets it
(m3.scaled(15)), '1500000' typed.
- TestAmountFieldKeepsEightDigits: above 100 % (125 %, 150 %, 200 % with the phone at 1.0 and 200 % with the phone at
  1.3), with the switch 'Max' and 'Максимум' and the units 'sat' and 'BTC', the text area of the field (its width less
  its paddings) holds at least 8 digits of its font: PT Mono draws every glyph 0.6 em wide, the field's font is
  bodyLarge (16 px at 100 %, rounded after scaling), so 8 digits are 8 x 0.6 x round(16 x scale) px. The field, its
  unit and the switch stay inside the column. The state is produced: at 200 % the switch is below the field. Before
  the cure the field had no lower bound: 'Максимум' at 200 % left it narrower than its own paddings.
- TestAmountFieldAt100: at 100 % (the phone at 1.0 and at 0.85), with the switch beside the field the row is drawn
  exactly as the row before the cure — a RowLayout of the same field, the unit and a Row of the trailing items, built
  in the same scene from the control's source of f23f242a9 (a second implementation): the field, the unit and the
  switch at the same x, y, width and height, for 'Max' and 'Максимум'. BR-619 (track amount-btc): without a visible
  trailing item (none, or a hidden one) the bitcoin field is as wide as the fiat field — min(320, the column less 2 x 8
  and the wider of the unit and the currency code), its unit 8 px after it, the rest as the reference row. Fix round 1
  (review B F4, the coordinator's decision R4): with the switch beside the bitcoin field the FIAT row is the fiat row of
  the base 417903491 — a GridLayout of its field and the currency code built in the same scene from that source (a
  second implementation): the fiat field at the same x, width and height.
"""
import unittest

from .test_qml_amounts_never_cut import _MEASURE, scene

# (a scene is cached by its name and arguments, not by its text: the name carries the switch's label)

TYPED = '1500000'
SWITCHES = ('Max', 'Максимум')
UNITS = ('sat', 'BTC')

# the bitcoin row of M3AmountField before the cure (controls/M3AmountField.qml of f23f242a9, lines 38-95, without the
# input logic that does not change the geometry): the reference of TestAmountFieldAt100
_ROW_BEFORE = r'''
    component RowBefore: RowLayout {
        id: before
        property list<Item> trailing
        readonly property alias field: amount
        readonly property alias unit: unitText
        spacing: m3.space8
        TextField {
            id: amount
            Layout.fillWidth: true
            Layout.maximumWidth: 320
            Material.containerStyle: Material.Outlined
            font.pixelSize: m3.textStyle('bodyLarge').size
            color: m3.surfaceOn
            font.family: FixedFont
            placeholderText: 'Amount'
            inputMethodHints: Qt.ImhDigitsOnly
            text: app.typed
        }
        M3Text {
            id: unitText
            role: 'bodyLarge'
            color: m3.surfaceVariantOn
            text: Config.baseUnit
        }
        Row {
            Layout.fillWidth: implicitWidth <= 0
            Layout.alignment: Qt.AlignVCenter
            spacing: m3.space8
            children: before.trailing
        }
    }
    // BR-619 fix round 1 (review B F4): the fiat row of M3AmountField at 100 % before BR-619 (controls/M3AmountField.qml
    // of 417903491, the GridLayout `fiatRow` without the input logic that does not change the geometry): the reference of
    // the fiat row beside a trailing item
    component FiatRowBefore: GridLayout {
        id: fiatRowBefore
        readonly property alias field: fiatBefore
        property string figure
        columns: 2
        columnSpacing: m3.space8
        rowSpacing: m3.space8
        TextField {
            id: fiatBefore
            Layout.row: 0
            Layout.column: 0
            Layout.fillWidth: true
            Layout.maximumWidth: 320
            Material.containerStyle: Material.Outlined
            font.pixelSize: m3.textStyle('bodyLarge').size
            color: m3.surfaceOn
            font.family: FixedFont
            placeholderText: 'Amount'
            inputMethodHints: Qt.ImhDigitsOnly
            text: fiatRowBefore.figure
        }
        M3Text {
            Layout.row: 0
            Layout.column: 1
            Layout.fillWidth: true
            role: 'bodyLarge'
            color: m3.surfaceVariantOn
            text: Daemon.fx.fiatCurrency
        }
    }
'''


def _scene(switch):
    return r'''
import QtQuick.Controls.Material
ApplicationWindow {
    id: app
    width: 360
    height: 2400
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)   // as main.qml
    readonly property string typed: '%(typed)s'
''' % {'typed': TYPED} + _ROW_BEFORE + r'''
    // each control in a column of its own, 328 wide (a layout gives all its items the width of the widest minimum: the
    // reference row with a long switch at a large size would widen the controls beside it)
    Column {
        x: 16
        width: 328
        spacing: 24
        ColumnLayout { width: parent.width
            M3AmountField { id: withSwitch; Layout.fillWidth: true; text: app.typed
                trailing: [ Switch { id: sw; text: '%(switch)s' } ] } }
        ColumnLayout { width: parent.width
            M3AmountField { id: noTrailing; Layout.fillWidth: true; text: app.typed } }
        ColumnLayout { width: parent.width
            M3AmountField { id: hiddenTrailing; Layout.fillWidth: true; text: app.typed
                trailing: [ Switch { visible: false; text: '%(switch)s' } ] } }
        ColumnLayout { width: parent.width
            RowBefore { id: refSwitch; Layout.fillWidth: true; trailing: [ Switch { id: refSw; text: '%(switch)s' } ] } }
        ColumnLayout { width: parent.width
            RowBefore { id: refNoTrailing; Layout.fillWidth: true } }
        ColumnLayout { width: parent.width
            RowBefore { id: refHiddenTrailing; Layout.fillWidth: true
                trailing: [ Switch { visible: false; text: '%(switch)s' } ] } }
        ColumnLayout { width: parent.width
            FiatRowBefore { id: refFiat; Layout.fillWidth: true; figure: withSwitch.fiatText } }
    }
''' % {'switch': switch} + _MEASURE + r'''
    function g(it) {
        var p = it.mapToItem(app.contentItem, 0, 0)
        return { x: p.x, y: p.y, w: it.width, h: it.height }
    }
    // the unit label of a row (a Text child with the unit's text; boxes() would also take the TextField, which has no
    // fontInfo): its painted box in window coordinates
    function unitBox(row) {
        var kids = row.children
        for (var i = 0; i < kids.length; i++) {
            var t = kids[i]
            if (t.text === Config.baseUnit && t.lineCount !== undefined) {
                var p = t.mapToItem(app.contentItem, 0, 0)
                return { x: p.x + t.leftPadding, y: p.y, w: t.contentWidth, h: t.height,
                         pixelSize: t.fontInfo.pixelSize }
            }
        }
        return null
    }
    function field(control) {
        var f = control.btcfield
        var r = g(f)
        r.inner = f.width - f.leftPadding - f.rightPadding
        r.unit = unitBox(f.parent)
        // BR-619 (track amount-btc): the fiat field's width and the two units' own widths (Qt's measure of their texts)
        r.fiatW = control.fiatfield.width
        r.unitImplicit = textOf(f.parent, Config.baseUnit).implicitWidth
        r.codeImplicit = textOf(control.fiatfield.parent, Daemon.fx.fiatCurrency).implicitWidth
        return r
    }
    function textOf(row, text) {
        for (var i = 0; i < row.children.length; i++)
            if (row.children[i].text === text && row.children[i].lineCount !== undefined)
                return row.children[i]
        return null
    }
    function ref(row) {
        var r = g(row.field)
        r.inner = row.field.width - row.field.leftPadding - row.field.rightPadding
        r.unit = unitBox(row)
        return r
    }
    function measure() {
        return JSON.stringify({ textScale: m3.textScale,
            withSwitch: field(withSwitch), sw: g(sw), noTrailing: field(noTrailing), hiddenTrailing: field(hiddenTrailing),
            refSwitch: ref(refSwitch), refSw: g(refSw), refNoTrailing: ref(refNoTrailing),
            refHiddenTrailing: ref(refHiddenTrailing),
            // (fix round 1, review B F4) the fiat field beside the switch's row, and the reference fiat row's
            fiatWithSwitch: g(withSwitch.fiatfield), refFiat: g(refFiat.field),
            fiatTexts: [withSwitch.fiatText, refFiat.field.text, withSwitch.fiatfield.font.pixelSize,
                        refFiat.field.font.pixelSize] })
    }
}
'''


class TestAmountFieldKeepsEightDigits(unittest.TestCase):

    def test_the_field_holds_eight_digits(self):
        for switch in SWITCHES:
            for unit in UNITS:
                for setting, phone in ((125, 1.0), (150, 1.0), (200, 1.0), (200, 1.3), (150, 2.0)):
                    out = scene('amount-field-' + switch, _scene(switch), setting, phone, TYPED, unit)
                    f, sw = out['withSwitch'], out['sw']
                    eight = 8 * 0.6 * round(16 * setting / 100 * phone)
                    # track amount-units (BR-99): 8 digits WITH their groups, `00 000 000` (at x3: 10 x 0.6 x 48 = 288)
                    ten = 10 * 0.6 * round(16 * setting / 100 * phone)
                    with self.subTest(switch=switch, unit=unit, setting=setting, phone=phone):
                        self.assertGreaterEqual(f['inner'], eight - 0.5, out)
                        self.assertGreaterEqual(f['inner'], ten - 0.5, out)
                        # the field, its unit and the switch inside the column 16..344
                        self.assertGreaterEqual(f['x'], 16 - 0.5, f)
                        self.assertLessEqual(f['x'] + f['w'], 344 + 0.5, f)
                        self.assertIsNotNone(f['unit'], f)
                        self.assertLessEqual(f['unit']['x'] + f['unit']['w'], 344 + 0.5, f)
                        self.assertGreaterEqual(sw['x'], 16 - 0.5, sw)
                        self.assertLessEqual(sw['x'] + sw['w'], 344 + 0.5, sw)

    def test_at_200_the_switch_is_below_the_field(self):
        for switch in SWITCHES:
            for setting, phone in ((200, 1.0), (200, 1.3)):
                out = scene('amount-field-' + switch, _scene(switch), setting, phone, TYPED, 'sat')
                f, sw = out['withSwitch'], out['sw']
                with self.subTest(switch=switch, setting=setting, phone=phone):
                    self.assertGreaterEqual(sw['y'], f['y'] + f['h'] - 0.5, out)
                    if (setting, phone) == (200, 1.0):
                        self.assertEqual(sw['x'], 16, sw)
                    else:
                        self._assert_rows_below(switch, f, sw, out)

    def _assert_rows_below(self, switch, f, sw, out):
        # track amount-units, E12: the unit starts the row under the field; 'Max' follows it there, 'Максимум' (too
        # wide beside it) has a row of its own at the left edge
        unit = f['unit']
        self.assertGreaterEqual(unit['y'], f['y'] + f['h'] - 0.5, out)
        self.assertEqual(unit['x'], 16, unit)
        if switch == 'Max':
            self.assertGreaterEqual(sw['x'], unit['x'] + unit['w'] + 8 - 0.5, out)
            self.assertGreaterEqual(sw['y'], f['y'] + f['h'] - 0.5, out)
        else:
            self.assertEqual(sw['x'], 16, sw)
            self.assertGreaterEqual(sw['y'], unit['y'] + unit['h'] - 0.5, out)
        self.assertLessEqual(sw['x'] + sw['w'], 344 + 0.5, sw)

    def test_at_x3_the_field_has_the_row(self):
        # track amount-units, E12 / S7: at x3 (150 % x 2.0) in the page column the field spans the row (296 inside)
        for switch in SWITCHES:
            for unit in UNITS:
                out = scene('amount-field-' + switch, _scene(switch), 150, 2.0, TYPED, unit)
                f, sw = out['withSwitch'], out['sw']
                with self.subTest(switch=switch, unit=unit):
                    self.assertEqual((f['x'], f['w'], f['inner']), (16, 328, 296), f)
                    self._assert_rows_below(switch, f, sw, out)


class TestAmountFieldAt100(unittest.TestCase):
    """BR-619 (track amount-btc, plan v2 E1 + check R2): without a visible trailing item the bitcoin field is as wide
    as the fiat field — min(320, the column less 2 x 8 and the wider of the unit and the currency code); with the
    switch beside it the row is drawn as before, and (fix round 1, review B F4) the fiat row too."""

    def test_the_fiat_row_beside_the_switch_as_before(self):
        # review B F4 (R4): the fiat field of a control whose bitcoin row has the switch beside it = the base's fiat row
        # (the same figure and font; the reference stands lower in the scene: x, width and height are compared)
        for switch in SWITCHES:
            for unit in UNITS:
                for phone in (1.0, 0.85):
                    out = scene('amount-field-' + switch, _scene(switch), 100, phone, TYPED, unit)
                    got, want = out['fiatWithSwitch'], out['refFiat']
                    with self.subTest(switch=switch, unit=unit, phone=phone):
                        a, b, pa, pb = out['fiatTexts']
                        self.assertEqual((a, pa), (b, pb))
                        self.assertEqual((want['x'], want['w'], want['h']), (got['x'], got['w'], got['h']),
                                         (got, want))

    def test_with_the_switch_as_before_without_it_as_wide_as_fiat(self):
        geometry = ('x', 'y', 'w', 'h', 'inner')
        for switch in SWITCHES:
            for unit in UNITS:
                for phone in (1.0, 0.85):
                    out = scene('amount-field-' + switch, _scene(switch), 100, phone, TYPED, unit)
                    with self.subTest(switch=switch, unit=unit, phone=phone):
                        # the reference rows stand 3 controls lower: compare against the first reference's top
                        dy = out['refSwitch']['y'] - out['withSwitch']['y']
                        got, want = out['withSwitch'], out['refSwitch']
                        self.assertEqual({k: got[k] for k in geometry if k != 'y'},
                                         {k: want[k] for k in geometry if k != 'y'}, (got, want))
                        self.assertEqual((got['unit']['x'], got['unit']['w'], got['unit']['pixelSize']),
                                         (want['unit']['x'], want['unit']['w'], want['unit']['pixelSize']))
                        self.assertAlmostEqual(got['unit']['y'] - got['y'], want['unit']['y'] - want['y'], 3)
                        for name, refname in (('noTrailing', 'refNoTrailing'), ('hiddenTrailing', 'refHiddenTrailing')):
                            got, want = out[name], out[refname]
                            p = min(320, 328 - 16 - max(got['unitImplicit'], got['codeImplicit']))
                            with self.subTest(row=name):
                                self.assertEqual((got['x'], got['h'], got['unit']['w'], got['unit']['pixelSize']),
                                                 (want['x'], want['h'], want['unit']['w'], want['unit']['pixelSize']))
                                # (1 px: the layout rounds the field's width to whole pixels)
                                self.assertAlmostEqual(p, got['w'], delta=1, msg=got)
                                self.assertAlmostEqual(got['fiatW'], got['w'], delta=0.5, msg=got)
                                self.assertAlmostEqual(p - (want['w'] - want['inner']), got['inner'], delta=1)
                                self.assertAlmostEqual(got['x'] + p + 8, got['unit']['x'], delta=1)
                                self.assertAlmostEqual(got['unit']['y'] - got['y'], want['unit']['y'] - want['y'], 3)
                        self.assertEqual((out['sw']['x'], out['sw']['w'], out['sw']['h']),
                                         (out['refSw']['x'], out['refSw']['w'], out['refSw']['h']))
                        self.assertAlmostEqual(out['sw']['y'] - out['withSwitch']['y'],
                                               out['refSw']['y'] - out['refSwitch']['y'], 3)
                        self.assertGreater(dy, 0)


if __name__ == '__main__':
    unittest.main()
