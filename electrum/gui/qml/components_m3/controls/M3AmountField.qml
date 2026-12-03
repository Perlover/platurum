import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

// Amount input of the Material 3 GUI: the pair of the classic BtcField and FiatField in one control, two
// outlined fields with the unit after each (the fiat row only while Daemon.fx is enabled, `fiatVisible`).
// repeats: components/controls/BtcField.qml:6-37 and FiatField.qml:6-34 (fixed font, digits
// input, the amount regexes, textAsSats, the conversion to fiat while the bitcoin field is edited and back while
// the fiat field is edited, the re-format on a base unit change, the fiat update on new quotes).
// API as the classic pair, so screens move their logic over verbatim: `text` (the bitcoin field, in the base
// unit), `textAsSats`, `msatPrecision`, `readOnly` (both fields; read-only text in m3.primary, as the classic
// screens color it), `btcfield` / `fiatfield` (the two TextFields, e.g. for `font` or focus).
// Added: `fiatText`, `fiatVisible`, `fieldMaximumWidth` (320 by default), `trailing` (items after the unit of the
// bitcoin row, e.g. the "Max" switch).
// Platurum (BR-273, plan amounts-tile D6): `below` / `fiatBelow` — items on their own rows under the bitcoin row (after
// its unit and trailing rows) and under the fiat row (only while that row is shown), e.g. M3AmountLimit. Each is shown
// while its flag `belowShown` / `fiatBelowShown` is set by the screen (never judged from the children: a visible
// zero-height row still costs the column's spacing, a hidden one hides its children); both false by default, so a field
// without them is laid out as before.
// With a text size above 100 % (BR-55; BR-99: 8 digits WITH their groups, `00 000 000`) the bitcoin field keeps room
// for them: when the trailing items beside the unit would leave it less, they go to a second row below the field (as
// an amount goes below its title in a row); when the unit beside it already leaves it less, the field takes the whole
// row and the unit starts the second row, the trailing items after it while they fit there, else on a third row at
// the left edge. At 100 % the row is as before.
// Platurum (BR-99): what the bitcoin field shows. While it is edited (focused and not read-only): plain digits; a
// pasted amount with spaces between its digits (a space, a no-break, narrow no-break or thin space) is accepted and
// cleaned to its digits. Otherwise (not focused, read-only as with Max, filled by the app): the amount in groups as the
// app shows amounts (Config.formatSats / formatMilliSats, no bold); when that string is wider than the field, the same
// digits without the separators (the msat fraction kept). The amount (textAsSats) is handed out on a change of the text
// (a fresh parse of the text the field ends up showing; Config.unitsToSats deletes the object its previous call
// returned), on a base unit change that leaves the text as it is, and on a fiat quote only; a change
// of the look alone (focus, read-only, msat precision, width, paddings, font) rewrites the text from the live
// textAsSats and hands nothing out — a Max switch put back in one turn (BR-69) must not see an amount — and parses
// afresh only when textAsSats is gone (deleted by another parse). A base unit change converts from the unit the text
// was written in (_textUnit); until it has, a change of the look waits.
// Moving a classic BtcField + FiatField pair here: `font: amountBtc.font` (FontMetrics) -> `amountBtc.btcfield.font`;
// `Layout.preferredWidth` of each field -> `fieldMaximumWidth` (both fields fill their row up to it; paddings:
// `btcfield.leftPadding`...); `visible: Daemon.fx.enabled` of the fiat field -> `fiatVisible` (the default);
// `color` and the `fiatfield:` / `btcfield:` cross-links -> drop (the control colors and links the pair itself).
ColumnLayout {
    id: root

    property alias text: amount.text
    property alias textAsSats: amount.textAsSats
    property alias msatPrecision: amount.msatPrecision
    property alias fiatText: amountFiat.text
    property alias btcfield: amount
    property alias fiatfield: amountFiat
    property bool readOnly: false
    property bool fiatVisible: Daemon.fx.enabled
    property real fieldMaximumWidth: 320
    property list<Item> trailing
    property list<Item> below
    property bool belowShown: false
    property list<Item> fiatBelow
    property bool fiatBelowShown: false

    spacing: m3.space8

    // above 100 % the field keeps room for 8 digits with their groups (widths from this control's own width, not from
    // the row: that one changes with its rows):
    // - the unit leaves it less beside it: the field takes the whole row, the unit starts the second row;
    readonly property bool _unitBelow: m3.textScale > 1
        && Math.min(root.fieldMaximumWidth, root.width - amountRow.columnSpacing - unitLabel.implicitWidth)
           - amount.leftPadding - amount.rightPadding < eightDigits.advanceWidth
    // - else the trailing items beside the unit leave it less: they go to the second row below the field;
    readonly property bool _trailingBelow: m3.textScale > 1 && trailingRow.implicitWidth > 0 && !root._unitBelow
        && Math.min(root.fieldMaximumWidth,
                    root.width - 2 * amountRow.columnSpacing - unitLabel.implicitWidth - trailingRow.implicitWidth)
           - amount.leftPadding - amount.rightPadding < eightDigits.advanceWidth
    // - with the unit below, the trailing items follow it on its row while they fit beside it, else a row of their own
    readonly property bool _trailingBesideUnit: root._unitBelow
        && unitLabel.implicitWidth + amountRow.columnSpacing + trailingRow.implicitWidth <= root.width

    TextMetrics {
        id: eightDigits
        font: amount.font
        text: '00\u00a0000\u00a0000'  // as the field shows it (Config.formatSats: no-break spaces)
    }
    // (its font is set before every measure: on a text size change onFontChanged runs before a binding would follow)
    FontMetrics {
        id: fieldMetrics
    }

    // the unit the bitcoin text is written in: set on completion and by the base unit change only (never bound: a
    // binding could follow Config.baseUnit before the change is handled)
    property string _textUnit: ''
    property bool _rewriting: false

    function _edited() {
        return amount.activeFocus && !amount.readOnly
    }
    // the shown text of a non-zero amount while the field is not edited: groups, or the same digits without them when
    // the groups do not fit the field; a part below one sat is never dropped (with or without msatPrecision)
    function _shownText(sats) {
        var text = amount.msatPrecision || sats.msatsInt % 1000 != 0
            ? Config.formatMilliSats(sats) : Config.formatSats(sats)
        fieldMetrics.font = amount.font
        if (fieldMetrics.advanceWidth(text) > amount.width - amount.leftPadding - amount.rightPadding)
            text = text.replace(/[^0-9.]/g, '')
        return text
    }
    // rewrites the bitcoin text keeping the cursor on the same digit (only digits and the point are counted)
    function _rewrite(text) {
        var before = amount.text.slice(0, amount.cursorPosition).replace(/[^0-9.]/g, '').length
        root._rewriting = true
        amount.text = text
        root._rewriting = false
        var pos = 0
        for (var seen = 0; pos < text.length && seen < before; pos++) {
            if (/[0-9.]/.test(text[pos]))
                seen++
        }
        amount.cursorPosition = pos
    }
    // the text the field should show for the amount `sats` of its current text, or null (as it is)
    function _shown(sats) {
        if (root._edited())
            return /[^0-9.]/.test(amount.text) ? amount.text.replace(/[^0-9.]/g, '') : null  // plain digits to edit
        if (sats && (sats.satsInt != 0 || sats.msatsInt != 0))
            return root._shownText(sats)
        return null
    }
    // Platurum (BR-363, plan fiat-show v2 D1, D2): the fiat field's text of an amount — Python's plain figure (the field
    // is edited: no separators) or '', never «NaN»; the rate is read again after the figure
    function _fiatOf(sats) {
        var v = Daemon.fx.enabled && Daemon.fx.rateKnown ? Daemon.fx.fiatValue(sats) : ''
        return Daemon.fx.rateKnown ? v : ''
    }
    // a change of the text: the parse, the amount handed out (textAsSats), the fiat, the shown form
    function _update() {
        if (root._rewriting)
            return
        var sats = Config.unitsToSats(amount.text)
        var shown = root._shown(sats)  // from this parse, before any handler of textAsSats runs
        // while edited the text is cleaned to its digits: the amount is that of the text the field ends up showing (a
        // pasted line's trailing newline passes the validator, and the raw text parses to nothing)
        if (shown !== null && shown !== amount.text && root._edited())
            sats = Config.unitsToSats(shown)
        amount.textAsSats = sats
        if (!amountFiat.activeFocus)
            amountFiat.text = amount.text == '' ? '' : root._fiatOf(amount.textAsSats)
        if (shown !== null && shown !== amount.text)
            root._rewrite(shown)
    }
    // a change of the look only: the shown form from the live textAsSats, nothing handed out; a parse (handed out)
    // only when textAsSats is gone or not there yet
    function _look() {
        if (root._rewriting || root._textUnit !== Config.baseUnit)
            return
        if (!amount.textAsSats) {
            root._update()
            return
        }
        var shown = root._shown(amount.textAsSats)
        if (shown !== null && shown !== amount.text)
            root._rewrite(shown)
    }

    GridLayout {
        id: amountRow
        Layout.fillWidth: true
        columns: root._trailingBelow || root._unitBelow ? 2 : 3
        columnSpacing: m3.space8
        rowSpacing: m3.space8

        TextField {
            id: amount

            property bool msatPrecision: false

            Layout.fillWidth: true
            Layout.columnSpan: root._unitBelow ? 2 : 1
            Layout.maximumWidth: root._unitBelow ? Number.POSITIVE_INFINITY : root.fieldMaximumWidth
            Material.containerStyle: Material.Outlined
            font.pixelSize: m3.textStyle('bodyLarge').size
            readOnly: root.readOnly
            color: readOnly ? m3.primary : m3.surfaceOn

            font.family: FixedFont
            placeholderText: qsTranslate('BtcField', 'Amount')
            inputMethodHints: Qt.ImhDigitsOnly
            validator: RegularExpressionValidator {
                regularExpression: amount.msatPrecision ? Config.btcAmountRegexMsat : Config.btcAmountRegex
            }

            property var textAsSats
            onTextChanged: root._update()
            // the shown form follows the editing state and the room of the field (a prefill before the first layout
            // is judged again once the field has its width; a text size change)
            onActiveFocusChanged: root._look()
            onReadOnlyChanged: root._look()
            onMsatPrecisionChanged: root._look()
            onWidthChanged: root._look()
            onLeftPaddingChanged: root._look()
            onRightPaddingChanged: root._look()
            onFontChanged: root._look()

            Connections {
                target: Config
                function onBaseUnitChanged() {
                    // from the unit the text is written in (Platurum BR-99: satsToUnits(textAsSats) gave '0' here)
                    var sats = Config.unitsToSats(amount.text, root._textUnit)
                    root._textUnit = Config.baseUnit
                    var text = ''
                    if (sats.satsInt != 0 || sats.msatsInt != 0) {
                        text = root._shownText(sats)
                        if (root._edited())
                            text = text.replace(/[^0-9.]/g, '')
                    }
                    // the text written parses afresh (onTextChanged); a text left as it is (empty, or the same unit
                    // again) hands out this parse, which deleted the object textAsSats held
                    if (text === amount.text)
                        amount.textAsSats = sats
                    else
                        amount.text = text
                }
            }

            Component.onCompleted: {
                root._textUnit = Config.baseUnit
                root._update()
            }
        }
        M3Text {
            id: unitLabel
            role: 'bodyLarge'
            color: m3.surfaceVariantOn
            text: Config.baseUnit
        }
        // as the classic rows: the trailing items follow the unit; without a visible one this (empty) row fills
        // the rest itself, as a spacer would, so a hidden "Max" costs no extra spacing. The row stays visible:
        // an invisible parent hides its children, so `visible: implicitWidth > 0` would never come back.
        // On the second row (_trailingBelow) it starts under the field and asks for no more than the control's width
        // (a wider one would widen the field's column and push the unit past the edge; -1: its implicit width).
        // With the unit below: beside it while it fits, filling the rest of that row (its items from the left), so the
        // field above spans the whole width; else on a row of its own at the left edge.
        Row {
            id: trailingRow
            readonly property bool _ownRow: root._trailingBelow || (root._unitBelow && !root._trailingBesideUnit)
            Layout.fillWidth: implicitWidth <= 0 || root._trailingBesideUnit
            Layout.columnSpan: _ownRow ? 2 : 1
            Layout.preferredWidth: _ownRow ? Math.min(implicitWidth, root.width) : -1
            Layout.alignment: Qt.AlignVCenter
            spacing: m3.space8
            children: root.trailing
        }
    }

    ColumnLayout {
        id: belowRows
        objectName: 'amountFieldBelow'
        Layout.fillWidth: true
        visible: root.belowShown
        spacing: 0
        // (closer to its field than the next row: a supporting line; the 48 dp target keeps the text off the edge)
        Layout.topMargin: -m3.space4
        children: root.below
    }

    RowLayout {
        Layout.fillWidth: true
        visible: root.fiatVisible
        spacing: m3.space8

        TextField {
            id: amountFiat

            Layout.fillWidth: true
            Layout.maximumWidth: root.fieldMaximumWidth
            Material.containerStyle: Material.Outlined
            font.pixelSize: m3.textStyle('bodyLarge').size
            readOnly: root.readOnly
            // Platurum (BR-363, plan fiat-show v2 D2): no rate — empty and off, in its place; it comes back with the quote
            // Off, it looks off (fix1, review B3: the style draws a disabled outlined field as an enabled empty
            // one): content and outline at the disabled opacity, as the other disabled controls (M3AmountLimit, M3Chip)
            enabled: Daemon.fx.enabled && Daemon.fx.rateKnown
            opacity: enabled ? 1 : m3.disabledContentOpacity
            color: readOnly ? m3.primary : m3.surfaceOn

            font.family: FixedFont
            placeholderText: qsTranslate('FiatField', 'Amount')
            inputMethodHints: Qt.ImhDigitsOnly
            validator: RegularExpressionValidator {
                regularExpression: Daemon.fx.fiatAmountRegex
            }

            // Platurum (BR-363, plan fiat-show v2 D2): without a rate (read again here: a quote dies without a signal) the
            // fiat field never changes the amount — the whole assignment is skipped, '' included, and a typed text goes
            onTextChanged: {
                if (!amountFiat.activeFocus)
                    return
                if (!(Daemon.fx.enabled && Daemon.fx.rateKnown)) {
                    if (text !== '')
                        text = ''
                    return
                }
                amount.text = text == ''
                    ? ''
                    : Config.satsToUnits(Daemon.fx.satoshiValue(amountFiat.text))
            }

            Connections {
                target: Daemon.fx
                function onQuotesUpdated() {
                    // Platurum (BR-99): the parse made here is the field's amount from now on (it deletes the object
                    // textAsSats held)
                    var sats = Config.unitsToSats(amount.text)
                    amount.textAsSats = sats
                    amountFiat.text = amount.text == '' ? '' : root._fiatOf(sats)
                }
            }
        }
        M3Text {
            Layout.fillWidth: true
            role: 'bodyLarge'
            color: m3.surfaceVariantOn
            text: Daemon.fx.fiatCurrency
        }
    }

    ColumnLayout {
        id: fiatBelowRows
        objectName: 'amountFieldFiatBelow'
        Layout.fillWidth: true
        visible: root.fiatVisible && root.fiatBelowShown
        spacing: 0
        Layout.topMargin: -m3.space4
        children: root.fiatBelow
    }
}
