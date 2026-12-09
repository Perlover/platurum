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
// returned), on a base unit change that leaves the text as it is, on a fiat quote, and when the fiat field loses the
// focus after a quote it skipped (_quoteFiat: the same text parsed afresh) only; a change of the look alone (the
// bitcoin field's focus, read-only, msat precision, width, paddings, font) rewrites the text from the live
// textAsSats and hands nothing out — a Max switch put back in one turn (BR-69) must not see an amount — and parses
// afresh only when textAsSats is gone (deleted by another parse). A base unit change converts from the unit the text
// was written in (_textUnit); until it has, a change of the look waits.
// Platurum (BR-384, BR-388, track amount-fiat-quote): a quote never moves the amount — while the fiat field has the
// focus nothing is written into it, the fiat follows when the focus leaves; above 100 % the fiat figure is never cut
// (the currency code below the field, then a smaller font, not below 100 %). Details at the fiat row.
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
    // Platurum (BR-384, BR-387 of track amount-fiat-quote, plan v2 D1): while the fiat field has the focus its text is
    // the person's and the amount is exactly theirs. A quote then writes nothing into it (`_fiatStale`: the fiat is
    // written from the amount when the field loses the focus); an amount written by anything else than the field's own
    // translation (`_fromFiat`) is shown in it at once, under `_fiatWriting` (its text is not translated back: the
    // amount stays as written). `_lastSat` / `_lastMsat`: the amount last handed out, kept as its two values only to be
    // compared (QML compares amounts, never counts them), never read back from textAsSats (another parse deletes it)
    property bool _fiatStale: false
    property bool _fromFiat: false
    property bool _fiatWriting: false
    property var _lastSat: null
    property var _lastMsat: null

    function _edited() {
        return amount.activeFocus && !amount.readOnly
    }
    // Platurum (BR-383): the characters of an amount the field keeps when it cleans a text to plain digits: the digits
    // and the point, and on a language with the decimal comma (m3.decimalSign) the comma too — a text of the app there
    // carries its comma, and one typed carries either sign (Config.unitsToSats reads both, one of them, once). Removing
    // the comma there would read «0,0005» as «00005».
    readonly property bool _comma: m3.decimalSign === ','
    function _plain(text) {
        return text.replace(root._comma ? /[^0-9.,]/g : /[^0-9.]/g, '')
    }
    function _notPlain(text) {
        return (root._comma ? /[^0-9.,]/ : /[^0-9.]/).test(text)
    }
    function _isKept(c) {
        return (root._comma ? /[0-9.,]/ : /[0-9.]/).test(c)
    }
    // the shown text of a non-zero amount while the field is not edited: groups, or the same digits without them when
    // the groups do not fit the field; a part below one sat is never dropped (with or without msatPrecision)
    function _shownText(sats) {
        var text = amount.msatPrecision || sats.msatsInt % 1000 != 0
            ? Config.formatMilliSats(sats) : Config.formatSats(sats)
        fieldMetrics.font = amount.font
        if (fieldMetrics.advanceWidth(text) > amount.width - amount.leftPadding - amount.rightPadding)
            text = root._plain(text)
        return text
    }
    // rewrites the bitcoin text keeping the cursor on the same digit (only digits and the decimal sign are counted)
    function _rewrite(text) {
        var before = root._plain(amount.text.slice(0, amount.cursorPosition)).length
        root._rewriting = true
        amount.text = text
        root._rewriting = false
        var pos = 0
        for (var seen = 0; pos < text.length && seen < before; pos++) {
            if (root._isKept(text[pos]))
                seen++
        }
        amount.cursorPosition = pos
    }
    // the text the field should show for the amount `sats` of its current text, or null (as it is)
    function _shown(sats) {
        if (root._edited())
            return root._notPlain(amount.text) ? root._plain(amount.text) : null  // plain digits to edit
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
        var moved = sats.satsInt !== root._lastSat || sats.msatsInt !== root._lastMsat
        root._lastSat = sats.satsInt
        root._lastMsat = sats.msatsInt
        amount.textAsSats = sats
        if (!amountFiat.activeFocus)
            amountFiat.text = amount.text == '' ? '' : root._fiatOf(amount.textAsSats)
        else if (moved && !root._fromFiat)
            root._writeFiat(amount.text == '' ? '' : root._fiatOf(amount.textAsSats))
        if (shown !== null && shown !== amount.text)
            root._rewrite(shown)
    }
    // the fiat field's text written by the control while the field has the focus: never translated back into the amount
    function _writeFiat(text) {
        root._fiatWriting = true
        try {
            amountFiat.text = text
        } finally {
            root._fiatWriting = false
        }
        root._fiatStale = false
    }
    // the fiat of the amount at the current quote (a fresh parse of the unchanged bitcoin text, handed out: it deletes
    // the object textAsSats held); written only while the fiat field has no focus, where its text is never translated
    function _quoteFiat() {
        var sats = Config.unitsToSats(amount.text)
        amount.textAsSats = sats
        amountFiat.text = amount.text == '' ? '' : root._fiatOf(sats)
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

    // Platurum (BR-138): mirrored (Arabic, Persian), Qt lays the grid out from the right; beside the field the unit
    // stays after the digits ("381 188 sat") — the unit takes the first column (the right) and the field the second.
    // Every child has its cell spelled out (the places Qt gives them in English, swapped only then)
    readonly property bool _swapUnit: LayoutMirroring.enabled
    // mirrored, both units beside their fields: one width for the two unit columns, so the two fields end at the same
    // place (in English they line up at their start, the units after them); each unit next to its digits
    readonly property bool _unitsBeside: _swapUnit && !_unitBelow && (!fiatVisible || !_fiatUnitBelow)
    readonly property real _unitColumn: Math.max(unitLabel.implicitWidth, fiatVisible ? fiatUnit.implicitWidth : 0)

    GridLayout {
        id: amountRow
        Layout.fillWidth: true
        columns: root._trailingBelow || root._unitBelow ? 2 : 3
        columnSpacing: m3.space8
        rowSpacing: m3.space8

        TextField {
            id: amount
            Layout.row: 0
            Layout.column: root._swapUnit && !root._unitBelow ? 1 : 0

            // Platurum (BR-138): in the mirrored app the text starts at the right (Qt mirrors an explicit AlignLeft; the
            // field's floating label follows it); otherwise the implicit alignment as before
            horizontalAlignment: LayoutMirroring.enabled ? TextInput.AlignLeft : undefined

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
                            text = root._plain(text)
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
            Layout.row: root._unitBelow ? 1 : 0
            Layout.column: root._unitBelow || root._swapUnit ? 0 : 1
            Layout.preferredWidth: root._unitsBeside ? root._unitColumn : -1
            horizontalAlignment: !LayoutMirroring.enabled ? undefined
                : root._unitsBeside ? Text.AlignRight : Text.AlignLeft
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
            Layout.row: root._trailingBelow ? 1 : root._unitBelow ? (_ownRow ? 2 : 1) : 0
            Layout.column: _ownRow ? 0 : root._unitBelow ? 1 : 2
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

    // Platurum (BR-388, track amount-fiat-quote, plan v2 D2): the fiat figure is never cut. Above 100 % the currency code
    // takes only its own width, and when the field beside it would hold less than the bitcoin field's reserve (the same
    // 10 glyphs of the same fixed font, `eightDigits`) the code starts a row of its own below the field, which takes the
    // whole row; a figure still wider than the field's text area (less the 2 dp of the Material cursor) is drawn in a
    // smaller font, never below its size at 100 %, the field as tall as at its full size (the row below stays). The
    // size is judged on the figure at the FULL size (`fiatFull`), never on the field's own font or contentWidth. (The
    // order — the code below first, the font then — is the bitcoin field's, BR-55/BR-99: an input does not change its
    // layout with every digit typed.) At 100 % the row is as before.
    // (the room of the text is the one the layout gives the field — never read from the field's own width, which
    // follows its font through its implicit width)
    readonly property real _fiatBesideRoom: Math.min(root.fieldMaximumWidth,
                                                     root.width - fiatRow.columnSpacing - fiatUnit.implicitWidth)
                                            - amountFiat.leftPadding - amountFiat.rightPadding
    readonly property bool _fiatUnitBelow: m3.textScale > 1 && root._fiatBesideRoom < eightDigits.advanceWidth
    readonly property int _figureFullPx: m3.textStyle('bodyLarge').size
    readonly property int _figurePx: {
        var room = (root._fiatUnitBelow ? root.width - amountFiat.leftPadding - amountFiat.rightPadding
                                        : root._fiatBesideRoom) - 2
        // (no room yet — the field is created before its layout — is the full size: the style's floating label takes
        // its height from the font the field has when it is completed, so a size there smaller than the full one
        // would lay the label over the digits once the font grows)
        if (m3.textScale <= 1 || room <= 0 || fiatFull.advanceWidth <= room)
            return root._figureFullPx
        return Math.max(Math.min(root._figureFullPx, m3.typeScale['bodyLarge'].size),
                        Math.floor(root._figureFullPx * room / fiatFull.advanceWidth))
    }
    TextMetrics {
        id: fiatFull
        font.family: FixedFont
        font.pixelSize: root._figureFullPx
        text: amountFiat.text
    }
    FontMetrics {
        id: fiatFullFont
        font.family: FixedFont
        font.pixelSize: root._figureFullPx
    }

    GridLayout {
        id: fiatRow
        Layout.fillWidth: true
        visible: root.fiatVisible
        columns: root._fiatUnitBelow ? 1 : 2
        columnSpacing: m3.space8
        rowSpacing: m3.space8

        TextField {
            id: amountFiat
            Layout.row: 0
            Layout.column: root._swapUnit && !root._fiatUnitBelow ? 1 : 0

            // Platurum (BR-138): in the mirrored app the text starts at the right (Qt mirrors an explicit AlignLeft; the
            // field's floating label follows it); otherwise the implicit alignment as before
            horizontalAlignment: LayoutMirroring.enabled ? TextInput.AlignLeft : undefined

            Layout.fillWidth: true
            Layout.maximumWidth: root._fiatUnitBelow ? Number.POSITIVE_INFINITY : root.fieldMaximumWidth
            // (the style's own implicitHeight with the line of the full size: only while the figure is drawn smaller)
            Layout.minimumHeight: root._figurePx < root._figureFullPx
                ? Math.max(implicitBackgroundHeight + topInset + bottomInset,
                           Math.ceil(fiatFullFont.height) + topPadding + bottomPadding)
                : 0
            Material.containerStyle: Material.Outlined
            font.pixelSize: root._figurePx
            readOnly: root.readOnly
            // Platurum (BR-363, plan fiat-show v2 D2): no rate — empty and off, in its place; it comes back with the quote
            // Off, it looks off (fix1, review B3: the style draws a disabled outlined field as an enabled empty
            // one): content and outline at the disabled opacity, as the other disabled controls (M3AmountLimit, M3Chip)
            enabled: Daemon.fx.enabled && Daemon.fx.rateKnown
            opacity: enabled ? 1 : m3.disabledContentOpacity
            color: readOnly ? m3.primary : m3.surfaceOn
            // Platurum (plan amount-fiat-quote v2 D1.2): turned off, the field lets the focus go — Qt takes the active
            // focus from a disabled item but keeps `focus` and gives it back when the item is enabled again, so a quote
            // that comes back would find the field focused and write nothing into it
            onEnabledChanged: {
                if (!enabled)
                    focus = false
            }
            // Platurum (plan amount-fiat-quote v2 D1.1): a quote missed while the field had the focus is written when the
            // field loses it (only then: Return / editingFinished leave the focus, and a write in focus would be
            // translated back into the amount)
            // Platurum (BR-383): on a language with the decimal comma a figure typed with the point shows the comma once the
            // field is left — the same figure: a text written without the focus is never translated into the amount
            onActiveFocusChanged: {
                if (!activeFocus && root._fiatStale) {
                    root._fiatStale = false
                    root._quoteFiat()
                } else if (!activeFocus && root._comma && text.indexOf('.') >= 0) {
                    text = text.replace('.', ',')
                }
            }

            font.family: FixedFont
            placeholderText: qsTranslate('FiatField', 'Amount')
            inputMethodHints: Qt.ImhDigitsOnly
            validator: RegularExpressionValidator {
                regularExpression: Daemon.fx.fiatAmountRegex
            }

            // Platurum (BR-363, plan fiat-show v2 D2): without a rate (read again here: a quote dies without a signal) the
            // fiat field never changes the amount — the whole assignment is skipped, '' included, and a text typed then
            // is cleared.
            // Platurum (plan amount-fiat-quote v2 D1.3): a text the control writes in focus (`_fiatWriting`) is not
            // translated; the person's own translation is marked (`_fromFiat`), so _update leaves the text as typed
            onTextChanged: {
                if (!amountFiat.activeFocus || root._fiatWriting)
                    return
                if (!(Daemon.fx.enabled && Daemon.fx.rateKnown)) {
                    if (text !== '')
                        text = ''
                    return
                }
                root._fromFiat = true
                try {
                    amount.text = text == ''
                        ? ''
                        : Config.satsToUnits(Daemon.fx.satoshiValue(amountFiat.text))
                } finally {
                    root._fromFiat = false
                }
                root._fiatStale = false
            }

            Connections {
                target: Daemon.fx
                function onQuotesUpdated() {
                    // Platurum (BR-99): the parse made here is the field's amount from now on (it deletes the object
                    // textAsSats held). Platurum (BR-384, plan amount-fiat-quote v2 D1.1): while the fiat field has the
                    // focus (edited or read-only) nothing is written into it — its text is the person's, and a text
                    // written in focus would be translated back into the amount; the fiat follows on focus loss
                    if (amountFiat.activeFocus) {
                        amount.textAsSats = Config.unitsToSats(amount.text)
                        root._fiatStale = true
                        return
                    }
                    root._quoteFiat()
                }
            }
        }
        M3Text {
            id: fiatUnit
            Layout.row: root._fiatUnitBelow ? 1 : 0
            Layout.column: root._fiatUnitBelow || root._swapUnit ? 0 : 1
            // (at 100 % it shares the rest of the row with the field, as before; above, its own width only: the room
            // _fiatUnitBelow judges is the room the field gets)
            Layout.fillWidth: (m3.textScale <= 1 && !root._unitsBeside) || root._fiatUnitBelow
            Layout.preferredWidth: root._unitsBeside ? root._unitColumn : -1
            // (BR-138) mirrored beside the field, the code stands next to the digits: at the left of its cell (an
            // explicit AlignRight, which Qt mirrors); else at the start of its line as every text (M3Text)
            horizontalAlignment: !LayoutMirroring.enabled ? undefined
                : root._swapUnit && !root._fiatUnitBelow ? Text.AlignRight : Text.AlignLeft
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
