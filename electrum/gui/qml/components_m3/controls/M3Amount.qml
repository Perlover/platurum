import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

// Amount in the base unit with its unit, and optionally the fiat value below or beside.
// amount: a QEAmount (as the classic FormattedAmount). Fiat follows the same rules as the classic
// controls/FormattedAmount.qml: historic rate when `historic` and `timestamp`, else a recent rate.
// Never cut (BR-55): its one-line width (oneLineWidth) is its preferred and maximum width in a layout; given less, the
// fiat value goes below, the unit below the amount, and the digits wrap (M3AmountText) — never elided or drawn outside.
// A fiat value wider than its place is shown as an amount whose unit is the currency code (fiatLines): the code goes
// below whole, the digits fit or wrap between groups as the amount's do.
GridLayout {
    id: root

    required property var amount
    property string role: 'bodyLarge'
    property string unitRole: role
    property color color: m3.surfaceOn
    property color unitColor: m3.surfaceVariantOn
    property bool showFiat: true
    property bool fiatBelow: true
    property string fiatRole: 'bodyMedium'
    property bool historic: Daemon.fx.historicRates
    property int timestamp: 0
    // the amount's font shrinks to fit the width given, down to its 100 % size, before the unit goes below (M3AmountText)
    property bool fit: true
    // Platurum (BR-540, plan receive-parts-ui v1 D3): '' or m3.approxPrefix — «≈» before the digits of an estimate, glued
    // to them (m3.satsParts reads it as a part of the sign); the fiat value is not prefixed
    property string prefix: ''
    // the amount as the formatter gives it (the prefix glued before it below)
    readonly property string _formatted: root.amount.msatsInt != 0 ? Config.formatMilliSats(root.amount) : Config.formatSats(root.amount)

    // the width of the amount, its unit and the fiat value (beside it unless fiatBelow) on one line, at the full size
    // (whole px per text, as a layout sizes them)
    readonly property real oneLineWidth: !_fiatShown ? amountText.implicitWidth
        : fiatBelow ? Math.max(amountText.implicitWidth, Math.ceil(fiatLabel.implicitWidth))
        : amountText.implicitWidth + columnSpacing + Math.ceil(fiatLabel.implicitWidth)
    readonly property bool _fiatShown: root.showFiat && Daemon.fx.enabled && fiatLabel.text !== ''
    // the fiat value on one line fits its place (beside the amount it fits by oneLineWidth; below, the whole width)
    readonly property bool _fiatOneLine: Math.ceil(fiatLabel.implicitWidth) <= width + 0.5

    columns: fiatBelow || width < oneLineWidth - 0.5 ? 1 : 2
    columnSpacing: m3.space8
    rowSpacing: 0
    Layout.fillWidth: true
    Layout.preferredWidth: oneLineWidth
    Layout.maximumWidth: oneLineWidth

    M3AmountText {
        id: amountText
        sats: true  // the whole bitcoins bold, groups between which it wraps (BR-31)
        role: root.role
        unitRole: root.unitRole
        color: root.color
        unitColor: root.unitColor
        spacing: m3.space4
        fit: root.fit
        amountText: root.prefix + root._formatted
    }

    M3Text {
        id: fiatLabel
        // its own width, as before (shown only when it fits its place)
        Layout.fillWidth: root.width < root.oneLineWidth - 0.5
        Layout.maximumWidth: Math.ceil(implicitWidth)
        visible: root._fiatShown && root._fiatOneLine
        role: root.fiatRole
        color: m3.surfaceVariantOn
    }
    // the fiat value wider than its place: the value fitted or wrapped between groups, the currency code below whole
    M3AmountText {
        id: fiatLines
        visible: root._fiatShown && !root._fiatOneLine
        role: root.fiatRole
        color: m3.surfaceVariantOn
        unitColor: m3.surfaceVariantOn
        spacing: m3.space4
        fit: root.fit
        unitText: Daemon.fx.fiatCurrency
    }

    // Platurum (BR-357): a figure or no line, never «NaN <CCY>» — the historic value only when its day's rate is known
    // (historicRateKnown), the current one (timestamp 0: unconfirmed, or a recent date) only with a quote (rateKnown);
    // the line appears with the quote or the history download, on the open page
    // Platurum (BR-362, plan fiat-show v2 D4): the figure with its thousands separated by Python (plain false), as the
    // home card's
    function _setFiatValue() {
        if (!root.showFiat)
            return
        var value = root.historic && root.timestamp
            ? (Daemon.fx.historicRateKnown(root.timestamp)
               ? Daemon.fx.fiatValueHistoric(root.amount, root.timestamp, false) : null)
            : Daemon.fx.isRecent(root.timestamp) && Daemon.fx.rateKnown ? Daemon.fx.fiatValue(root.amount, false) : null
        fiatLines.amountText = value === null ? '' : value
        fiatLabel.text = value === null ? '' : value + ' ' + Daemon.fx.fiatCurrency
    }

    onAmountChanged: _setFiatValue()

    Connections {
        target: Daemon.fx
        function onQuotesUpdated() { root._setFiatValue() }
        function onHistoryUpdated() { root._setFiatValue() }
    }

    Connections {
        target: root.amount
        function onValueChanged() { root._setFiatValue() }
    }

    Component.onCompleted: _setFiatValue()
}
