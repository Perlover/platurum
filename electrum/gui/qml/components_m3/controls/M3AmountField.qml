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
// Platurum (BR-618, track amount-btc, plan v2 R1-R6 + check edits R1-R7): with the base unit sat, a number typed or pasted
// with the decimal sign is an amount in bitcoins (Config.typedFractionIsBtc decides, Config.unitsToSats(text, 'BTC')
// parses): a badge «= N sat» stands right after the digits (on the line under the field while it does not fit there)
// and a tap on it, the keyboard's action key (editingFinished) or the focus leaving puts the sats into the field. The
// flag `_btcText` is set ONLY when the person changes the text (each writer of the text has its rule: _textChanged);
// every parse of the field reads it, and `amountText` is the text of the amount in the base unit for the screens that
// parse the field's text again. A fraction of a sat is never typed in sat (Config.satFieldRegex), only written by the app.
// Platurum (BR-618, fix round 2, review B N3 — the coordinator's decision): a sat text the person types with a leading
// zero before another digit («000», «00015») may be typed and edited, but it is no amount (Python says so:
// Config.typedTextIsNoAmount; Config.unitsToSats gives the empty amount for it): no badge, the fiat empty, the focus
// leaving leaves it as it is; `textIsNoAmount` tells a screen whose empty amount means something (Create Invoice: a
// request for any amount) not to act on it.
// Platurum (BR-619): while the units stand beside their fields and no trailing item stands beside the bitcoin field,
// both fields are as wide (_sharedWidth); the predicates of the rows below judge that width.
ColumnLayout {
    id: root

    property alias text: amount.text
    property alias textAsSats: amount.textAsSats
    property alias msatPrecision: amount.msatPrecision
    property alias fiatText: amountFiat.text
    property alias btcfield: amount
    property alias fiatfield: amountFiat
    // Platurum (BR-618): the text of the amount in the base unit — the text itself, or the sats of a text read as
    // bitcoins (the screens that parse the field's text again: InvoicePage's Pay / Save, the request of Receive)
    readonly property string amountText: root._btcText ? root._btcSatsText : amount.text
    // Platurum (BR-618, plan v2 N10): the badge stands on the line under the field (a screen keeps it in view)
    readonly property alias badgeRowShown: root._badgeRowShown
    readonly property alias badgeRow: badgeRow
    // (fix round 2, review B N1) the line kept in view with the field by M3KeyboardFollower while it is shown
    readonly property Item keptInViewBelow: root._badgeRowShown ? badgeRow : null
    // (fix round 2, review B N3) the person's text is no amount (a leading zero before a digit in sat)
    readonly property alias textIsNoAmount: root._noAmount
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
    // Platurum (BR-619, plan v2 R7 + check R1): the width both fields take while the units stand beside them and no
    // trailing item stands beside the bitcoin field — the row less the spacings of the unit's and of the trailing
    // column (the trailing row stays a cell of the grid) and the wider of the two units; the predicates of both rows
    // judge it, so the units go below together
    readonly property real _sharedWidth: Math.min(root.fieldMaximumWidth,
                                                  root.width - 2 * amountRow.columnSpacing - root._unitColumn)
    readonly property bool _unitBelow: m3.textScale > 1
        && root._sharedWidth - amount.leftPadding - amount.rightPadding < eightDigits.advanceWidth
    // - else the trailing items beside the unit leave it less: they go to the second row below the field;
    // (its own room: the trailing items beside the unit; check R1)
    readonly property bool _trailingBelow: m3.textScale > 1 && trailingRow.implicitWidth > 0 && !root._unitBelow
        && Math.min(root.fieldMaximumWidth,
                    root.width - 2 * amountRow.columnSpacing - unitLabel.implicitWidth - trailingRow.implicitWidth)
           - amount.leftPadding - amount.rightPadding < eightDigits.advanceWidth
    // - with the unit below, the trailing items follow it on its row while they fit beside it, else a row of their own
    readonly property bool _trailingBesideUnit: root._unitBelow
        && unitLabel.implicitWidth + amountRow.columnSpacing + trailingRow.implicitWidth <= root.width
    // - a trailing item stands beside the bitcoin field: its field and the fiat field keep the widths they had before
    //   BR-619 (the coordinator's decision R4); else both are _sharedWidth
    readonly property bool _trailingBeside: trailingRow.implicitWidth > 0 && !root._trailingBelow && !root._unitBelow
    // - else, both units beside their fields: the two rows are laid out alike — the units' columns one width
    //   (_unitColumn) and the bitcoin row's empty trailing column twinned in the fiat row — so the fields, which fill
    //   their rows, are as wide: _sharedWidth (widths from the units' texts only, never read back from the layout)
    readonly property bool _sharedColumns: root.fiatVisible && !root._trailingBeside && !root._unitBelow
        && !root._trailingBelow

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
    // Platurum (BR-618, plan v2 R2): the text is the person's and reads as bitcoins (set by _textChanged only);
    // `_appWrite`: a text the control writes itself (never the person's); the sats of the last parse of such a text as
    // the text the screens parse again, and the badge's text (strings: textAsSats may be deleted by another parse)
    property bool _btcText: false
    // (fix round 2, review B N3) the person's text is no amount (set by _textChanged only, from Python's answer)
    property bool _noAmount: false
    property bool _appWrite: false
    property string _btcSatsText: ''
    property string _badgeText: ''
    readonly property bool _badgeShown: root._btcText && !amount.readOnly
    // the badge stands right after the digits while it fits the field's text area, else on the line under the field
    // (fix round 1, review B F3 — the coordinator's decision: the gap and the badge's own side paddings narrowed so that
    // «0,0015» keeps it beside the digits in the owner's window, LnurlPay at 360 dp, 100 %, CZK; at least 4 px clear.
    // Fix round 2, review B N2: measured with the app's fixed font — the badge inside the field draws its text in it
    // too, the field's font being inherited — the gap 5 and the paddings 4 leave it 2 px inside; 6 and 6 put it below)
    readonly property real _badgeGap: 5
    readonly property bool _badgeBelow: badgeIn._end - badgeIn._left + root._badgeGap + badgeIn.implicitWidth
        > amount.width - amount.leftPadding - amount.rightPadding
    // (check R3, BR-427) the line under the field is shown and hidden only outside a press the keyboard zone holds:
    // a change during the hold (the focus taken by a button pressed with the keyboard open puts the sats into the field
    // and the badge goes) is made at its end, so nothing moves under the finger
    property bool _badgeRowShown: false
    readonly property var _zone: typeof app !== 'undefined' && app && app.keyboardFreeZone ? app.keyboardFreeZone : null
    function _syncBadgeRow() {
        var want = root._badgeShown && root._badgeBelow
        if (want === root._badgeRowShown || (root._zone && root._zone.held === true))
            return
        root._badgeRowShown = want
    }
    on_BadgeShownChanged: root._syncBadgeRow()
    on_BadgeBelowChanged: root._syncBadgeRow()
    Connections {
        target: root._zone
        ignoreUnknownSignals: true  // (a zone without `held` — the scenes' stand-ins — has no heldChanged)
        function onHeldChanged() {
            root._syncBadgeRow()
            if (root._zone.held !== true && root._rowRunDeferred) {
                root._rowRunDeferred = false
                badgeRowInView.restart()
            }
        }
    }
    // (fix round 1, review B F1 + review A F8, plan v2 N10) the line appears while typing, and M3KeyboardFollower acts on
    // the focus and the keyboard only, never while typing: on its screens (InvoicePage, Open Channel, LnurlPay,
    // LnurlWithdraw) the field brings the line into the part of its Flickable above the keyboard itself, once the
    // layout has settled (as the follower waits), as little as needed and never the field's top out of view; a run
    // that falls inside a press the zone holds waits for its end (BR-427: nothing moves under the finger). A Flickable
    // with its own rule (`scrollsToFocusItself`: Create Invoice's keepInView, which keeps this line itself) is left to
    // it. Nothing without the on-screen keyboard. (Fix round 2, review B N1: when the follower acts while the line is
    // shown — the keyboard opening again after «Back», another keyboard height — it keeps the line too, through
    // `keptInViewBelow`: one scroll, its own.)
    property bool _rowRunDeferred: false
    on_BadgeRowShownChanged: if (root._badgeRowShown) badgeRowInView.restart()
    Timer {
        id: badgeRowInView
        interval: 150
        onTriggered: root._badgeRowIntoView()
    }
    function _badgeRowIntoView() {
        if (!root._badgeRowShown || !amount.activeFocus || !root._zone || root._zone.state !== 'visible')
            return
        if (root._zone.held === true) {
            root._rowRunDeferred = true
            return
        }
        var f = root.parent
        while (f && !(f.contentY !== undefined && f.contentHeight !== undefined && f.originY !== undefined
                      && f.contentItem !== undefined && typeof f.returnToBounds === 'function'))
            f = f.parent
        if (!f || f.scrollsToFocusItself === true || f.height <= 0)
            return
        var viewBottom = Math.min(f.height, root._zone.mapToItem(f, 0, root._zone.height).y)
        var top = amount.mapToItem(f.contentItem, 0, 0).y - m3.space16
        var bottom = badgeRow.mapToItem(f.contentItem, 0, badgeRow.height).y
        var y = f.contentY
        if (bottom - top > viewBottom || top < y)
            y = top
        else if (bottom > y + viewBottom)
            y = bottom - viewBottom
        else
            return
        var maxY = f.originY + f.contentHeight + f.bottomMargin - f.height
        f.contentY = Math.max(f.originY - f.topMargin, Math.min(y, maxY))
    }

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
        // (BR-618, plan v2 R2) outside the editing a rewrite is the shown form of textAsSats: never bitcoins again;
        // while editing it is the cleaning of the person's text, whose flag _textChanged set from that cleaned text
        if (!root._edited())
            root._btcText = false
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
    // Platurum (BR-618, plan v2 R1, R2): the parse of a text of the field — as bitcoins while the flag says so
    function _parse(text) {
        return root._btcText ? Config.unitsToSats(text, 'BTC') : Config.unitsToSats(text)
    }
    // a change of the text by anyone but the control's rewrite: the flag from its writer, then the parse. The
    // person's text (edited, not written by the control nor translated from the fiat field) is judged as the field
    // ends up showing it — cleaned while edited (a pasted «0,0015\n» is «0,0015»: check E1)
    function _textChanged() {
        if (root._rewriting)
            return
        var person = root._edited() && !root._appWrite && !root._fromFiat
        var text = person && root._notPlain(amount.text) ? root._plain(amount.text) : amount.text
        root._btcText = person && Config.typedFractionIsBtc(text)
        root._noAmount = person && Config.typedTextIsNoAmount(text)
        root._update()
    }
    // the sats of a text read as bitcoins put into the field (the badge's tap, the keyboard's action key, the focus
    // leaving): a fresh parse (textAsSats may be gone), written by the control — the flag falls, the parse follows.
    // Only while the field is enabled (plan v2 R5 as changed with the coordinator 16.12): a field turned off (the amount
    // taken by the invoice) puts nothing into its text and hands out no OTHER amount — its look shows the sats of the
    // same parse (_look; when another parse deleted textAsSats the look parses afresh and hands that same amount out
    // again, as a quote does: fix round 1, review A F5) and the screen writes its own
    function _takeSats() {
        if (!root._btcText || !amount.enabled)
            return
        var sats = Config.unitsToSats(root._notPlain(amount.text) ? root._plain(amount.text) : amount.text, 'BTC')
        root._appWrite = true
        try {
            amount.text = Config.formatSatsForEditing(sats)
        } finally {
            root._appWrite = false
        }
        root._btcText = false  // (a text equal to the one there changes nothing: no _textChanged)
    }
    // a change of the text: the parse, the amount handed out (textAsSats), the fiat, the shown form
    function _update() {
        if (root._rewriting)
            return
        var sats = root._parse(amount.text)
        var shown = root._shown(sats)  // from this parse, before any handler of textAsSats runs
        // while edited the text is cleaned to its digits: the amount is that of the text the field ends up showing (a
        // pasted line's trailing newline passes the validator, and the raw text parses to nothing)
        if (shown !== null && shown !== amount.text && root._edited())
            sats = root._parse(shown)
        if (root._btcText) {
            root._btcSatsText = Config.formatSatsForEditing(sats)
            root._badgeText = '= ' + Config.formatSats(sats, true)
        }
        var moved = sats.satsInt !== root._lastSat || sats.msatsInt !== root._lastMsat
        root._lastSat = sats.satsInt
        root._lastMsat = sats.msatsInt
        amount.textAsSats = sats
        // (fix round 2, review B N3) a text that is no amount has no fiat, as an empty one
        if (!amountFiat.activeFocus)
            amountFiat.text = amount.text == '' || root._noAmount ? '' : root._fiatOf(amount.textAsSats)
        else if (moved && !root._fromFiat)
            root._writeFiat(amount.text == '' || root._noAmount ? '' : root._fiatOf(amount.textAsSats))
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
        var sats = root._parse(amount.text)
        amount.textAsSats = sats
        amountFiat.text = amount.text == '' || root._noAmount ? '' : root._fiatOf(sats)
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
    // place (in English they line up at their start, the units after them); each unit next to its digits. BR-619: that
    // width serves _sharedColumns too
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
                // Platurum (BR-618, plan v2 R3): in sat no fraction of a sat is typed; a fraction is bitcoins
                regularExpression: Config.baseUnit === 'sat' ? Config.satFieldRegex
                    : amount.msatPrecision ? Config.btcAmountRegexMsat : Config.btcAmountRegex
            }

            property var textAsSats
            onTextChanged: root._textChanged()
            // Platurum (BR-618): the keyboard's action key («Next» on Gboard's digits: editingFinished, then the focus
            // leaves — measured on the emulator) puts the sats in; so does the focus leaving, whatever the amount (a
            // zero «0,» too: check N8)
            onEditingFinished: root._takeSats()
            // the shown form follows the editing state and the room of the field (a prefill before the first layout
            // is judged again once the field has its width; a text size change)
            onActiveFocusChanged: {
                if (!activeFocus)
                    root._takeSats()
                root._look()
            }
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
                    // (BR-618) a text read as bitcoins is converted from bitcoins; the text written is the control's
                    var sats = Config.unitsToSats(amount.text, root._btcText ? 'BTC' : root._textUnit)
                    root._textUnit = Config.baseUnit
                    var text = ''
                    if (sats.satsInt != 0 || sats.msatsInt != 0) {
                        text = root._shownText(sats)
                        if (root._edited())
                            text = root._plain(text)
                    }
                    // the text written parses afresh (onTextChanged); a text left as it is (empty, or the same unit
                    // again) hands out this parse, which deleted the object textAsSats held
                    if (text === amount.text) {
                        root._btcText = false
                        amount.textAsSats = sats
                    } else {
                        root._appWrite = true
                        try {
                            amount.text = text
                        } finally {
                            root._appWrite = false
                        }
                    }
                }
            }

            Component.onCompleted: {
                root._textUnit = Config.baseUnit
                root._update()
            }

            TextMetrics {
                id: typedMetrics
                font: amount.font
                text: amount.displayText
            }
            // Platurum (BR-618): the badge right after the digits (in the mirrored app at their left: the text starts
            // at the right), centred on the text line
            Badge {
                id: badgeIn
                objectName: 'amountBtcBadge'
                visible: root._badgeShown && !root._badgeBelow
                // the typed text's two ends: from the field's padding on its side of alignment and the text's advance in
                // the field's font (TextMetrics: never the positions of the text being laid out in the same change)
                readonly property real _left: amount.effectiveHorizontalAlignment === TextInput.AlignRight
                    ? amount.width - amount.rightPadding - typedMetrics.advanceWidth : amount.leftPadding
                readonly property real _end: _left + typedMetrics.advanceWidth
                x: amount.effectiveHorizontalAlignment === TextInput.AlignRight ? _left - root._badgeGap - width
                                                                               : _end + root._badgeGap
                y: amount.topPadding + (amount.height - amount.topPadding - amount.bottomPadding - height) / 2
            }
        }
        M3Text {
            id: unitLabel
            Layout.row: root._unitBelow ? 1 : 0
            Layout.column: root._unitBelow || root._swapUnit ? 0 : 1
            // (BR-619: one width for both unit columns also while the fields are as wide, _sharedColumns)
            Layout.preferredWidth: root._unitsBeside || root._sharedColumns ? root._unitColumn : -1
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
            // (BR-619: no longer when it is empty — it took a share of the room from the field; its column's spacing
            // stays, and the fiat row twins it)
            Layout.fillWidth: root._trailingBesideUnit
            Layout.columnSpan: _ownRow ? 2 : 1
            Layout.preferredWidth: _ownRow ? Math.min(implicitWidth, root.width) : -1
            Layout.alignment: Qt.AlignVCenter
            spacing: m3.space8
            children: root.trailing
        }
    }

    // Platurum (BR-618): the badge on the line under the field, while it does not fit right after the digits
    Item {
        id: badgeRow
        objectName: 'amountBtcBadgeRow'
        Layout.fillWidth: true
        Layout.topMargin: -m3.space4
        visible: root._badgeRowShown
        implicitHeight: Math.max(48, badgeBelowItem.implicitHeight)
        Badge {
            id: badgeBelowItem
            objectName: 'amountBtcBadgeBelow'
            anchors.verticalCenter: parent.verticalCenter
            x: LayoutMirroring.enabled ? parent.width - width : 0
        }
    }

    // Platurum (BR-618): «= N sat» — the amount the field holds, in sat. Takes no focus (the coordinator's decision): a
    // tap leaves the focus and the keyboard with the field; the word the keyboard may still compose is committed first
    // (BR-427: a button without the focus does not commit it by itself), then the sats are put into the field
    component Badge: AbstractButton {
        focusPolicy: Qt.NoFocus
        text: root._badgeText
        leftPadding: 4
        rightPadding: 4
        topPadding: m3.space4
        bottomPadding: m3.space4
        background: Rectangle {
            radius: m3.radiusS
            color: m3.secondaryContainer
        }
        contentItem: M3Text {
            text: parent.text
            role: 'labelLarge'
            color: m3.secondaryContainerOn
            wrapMode: Text.NoWrap
        }
        onClicked: {
            Qt.inputMethod.commit()
            root._takeSats()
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
    // Platurum (BR-619, check R4, R6): the room of the figure is the width the field gets — _sharedWidth, or beside a
    // trailing item of the bitcoin row the width it had before (the coordinator's decision R4); the code goes below
    // when _sharedWidth leaves less than the reserve, as the bitcoin row's unit does
    readonly property real _fiatBesideRoom: (root._trailingBeside
            ? Math.min(root.fieldMaximumWidth, root.width - fiatRow.columnSpacing - fiatUnit.implicitWidth)
            : root._sharedWidth)
        - amountFiat.leftPadding - amountFiat.rightPadding
    readonly property bool _fiatUnitBelow: m3.textScale > 1
        && root._sharedWidth - amountFiat.leftPadding - amountFiat.rightPadding < eightDigits.advanceWidth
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
        columns: root._fiatUnitBelow ? 1 : root._sharedColumns ? 3 : 2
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
                        amount.textAsSats = root._parse(amount.text)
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
            // (BR-619: with the columns shared, the unit's column width, the field the rest — as the bitcoin field)
            Layout.fillWidth: (m3.textScale <= 1 && !root._unitsBeside && !root._sharedColumns) || root._fiatUnitBelow
            Layout.preferredWidth: root._unitsBeside || root._sharedColumns ? root._unitColumn : -1
            // (BR-138) mirrored beside the field, the code stands next to the digits: at the left of its cell (an
            // explicit AlignRight, which Qt mirrors); else at the start of its line as every text (M3Text)
            horizontalAlignment: !LayoutMirroring.enabled ? undefined
                : root._swapUnit && !root._fiatUnitBelow ? Text.AlignRight : Text.AlignLeft
            role: 'bodyLarge'
            color: m3.surfaceVariantOn
            text: Daemon.fx.fiatCurrency
        }
        // Platurum (BR-619): the twin of the bitcoin row's trailing column (empty there: its spacing stays), so that
        // the fiat field is as wide as the bitcoin field
        Item {
            Layout.row: 0
            Layout.column: 2
            visible: root._sharedColumns && !root._fiatUnitBelow
            implicitWidth: 0
            implicitHeight: 0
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
