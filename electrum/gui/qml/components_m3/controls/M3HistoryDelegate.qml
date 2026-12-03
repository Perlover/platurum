import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

// One row of the wallet history (Wallet tab "Recent" and the History tab), a delegate of a view over
// Daemon.currentWallet.historyModel: reads the roles of qetransactionlistmodel.py through the context
// property `model`, as the classic delegate does.
// repeats: components/controls/HistoryItemDelegate.qml:45-49 (details), :60-82 (state of the tx),
// :86-133 (label, amount, date, fiat), :149-160 (refresh on unit / fx changes) @ 4f36c4489.
// Height: one line of label, one line of state (m3.listItemTwoLineHeight, 72 at 100 %, more with a large text size);
// a state that does not fit its line takes more, at most three (BR-70, below). A non-interactive view of N rows sums
// their heights (HomeTab's recent rows). The value has the sign: '+' added before an incoming amount (the core formats
// an outgoing one with '-').
M3ListItem {
    id: root

    // the roles used below; `model` comes from the view (ListView/Repeater delegate context)
    readonly property bool txLightning: model.lightning
    readonly property string txLabel: model.label
    readonly property var txValue: model.value
    readonly property string txDate: model.date ? model.date : ''
    readonly property int txTimestamp: model.timestamp ? model.timestamp : 0
    readonly property int txConfirmations: model.confirmations ? model.confirmations : 0
    // read only for on-chain rows: lightning rows have no 'complete' role (the model logs a missing key)
    readonly property string txSection: !model.lightning && model.section ? model.section : ''
    readonly property bool txComplete: !model.lightning && model.complete === true
    readonly property string txKey: model.key

    readonly property bool _incoming: txValue && txValue.satsInt >= 0
    // as the classic icon choice: complete and not local -> confirmations (0 = unconfirmed), else 'local'
    readonly property bool _local: !txLightning && !(txComplete && txSection != 'local')
    readonly property bool _unconfirmed: !txLightning && !_local && txConfirmations == 0
    readonly property bool _fewConfirmations: !txLightning && !_local && txConfirmations > 0 && txConfirmations < 6

    property string _valueText
    property string _fiatText

    // Platurum (BR-70): a state wider than its place beside the amount (a long status, «On-chain · date» of an older
    // row, a fee rate in brackets) wraps onto the lines it needs, at word boundaries (inside a word only when the word
    // alone is wider than the line: Text.Wrap), and the row grows by those lines (88 at 100 % with two; at least the
    // three-line height of a list item); a state that fits keeps the row as before. At most _stateMaxLines lines (what
    // the longest status needs at 100 % on a 360 dp phone): with a large text size a longer state ends with "…" on its
    // last line (M3ListItem's supportingEllipsis), and the row stays lower than a phone's screen. The amount is never
    // narrowed for it. The lines are counted by stateProbe (the state's font and width, no line limit), not by the
    // shown text's lineCount, which follows the height it sets.
    readonly property int _stateMaxLines: 3
    readonly property int _stateLines: Math.min(_stateMaxLines, Math.max(1, stateProbe.lineCount))
    implicitHeight: _stateLines > 1
        ? Math.max(88, m3.textStyle('bodyLarge').line + _stateLines * m3.textStyle('bodyMedium').line + 2 * m3.space8)
        : m3.listItemTwoLineHeight
    height: implicitHeight
    supportingMaxLines: _stateLines
    supportingEllipsis: true

    M3Text {
        id: stateProbe
        visible: false
        role: 'bodyMedium'
        wrapMode: Text.Wrap
        lineHeightMode: Text.ProportionalHeight
        lineHeight: 1.0
        // the width of the state's column: the row less its paddings, the avatar, the amounts and the two gaps
        width: Math.max(0, root.availableWidth - 40 - m3.space16
                        - (root.trailingItem ? root.trailingItem.width + m3.space16 : 0))
        text: root.supporting
    }

    headline: txLabel !== '' ? txLabel : qsTranslate('HistoryItemDelegate', '<no label>')
    // unconfirmed and local rows: the status string of the model alone (it is long, and says on-chain).
    // 1-5 confirmations: the count first, then the date, without "On-chain" (only on-chain rows have
    // confirmations, and the icon says it): a narrow row with a long amount elides the date, not the count.
    supporting: _local || _unconfirmed
        ? txDate
        : _fewConfirmations
            ? qsTr('%1 conf.', '%1 conf.', txConfirmations).arg(txConfirmations) + (txDate !== '' ? ' \u00B7 ' + txDate : '')
            : (txLightning ? qsTranslate('BalanceSummary', 'Lightning') : qsTranslate('BalanceSummary', 'On-chain'))
                + (txDate !== '' ? ' \u00B7 ' + txDate : '')

    leading: Component {
        Rectangle {
            implicitWidth: 40
            implicitHeight: 40
            radius: 20
            color: root._local
                ? m3.errorContainer
                : root._unconfirmed
                    ? m3.surfaceContainerHighest
                    : root.txLightning ? m3.tertiaryContainer : m3.primaryContainer
            M3Icon {
                anchors.centerIn: parent
                size: 24
                iconName: root._local
                    ? 'warning'
                    : root._unconfirmed
                        ? 'sync'
                        : root.txLightning ? 'bolt' : 'link'
                color: root._local
                    ? m3.errorContainerOn
                    : root._unconfirmed
                        ? m3.surfaceVariantOn
                        : root.txLightning ? m3.tertiaryContainerOn : m3.primaryContainerOn
                // on the coloured circle: one colour
                mono: true
            }
        }
    }

    // The amounts take at most half of the width beside the avatar (40) and its two gaps, so that the label and the
    // state keep the other half with a large text size; an amount wider than that shrinks to fit, never below its
    // 100 % size, and is never elided (with 100 % text an amount is never narrowed: the limit is at least its width).
    readonly property real _trailingMaxWidth: (availableWidth - 40 - 2 * m3.space16) / 2
    trailing: Component {
        ColumnLayout {
            spacing: 0
            M3HistoryAmount {
                role: 'titleMedium'
                color: root._incoming ? m3.success : m3.surfaceOn
                sats: true
                amountText: root._valueText
            }
            M3HistoryAmount {
                visible: amountText !== ''
                role: 'bodySmall'
                color: m3.surfaceVariantOn
                amountText: root._fiatText
            }
        }
    }

    // sats (BR-31): the amount in the base unit — the whole bitcoins bold, the other digits regular whatever the role's
    // weight (Text.StyledText of m3.satsMarkup), measured as its two parts; off (the fiat value): the text as given
    component M3HistoryAmount: M3Text {
        id: amount
        property bool sats: false
        property string amountText
        text: sats ? m3.satsMarkup(amountText, Config.baseUnit) : amountText
        textFormat: sats ? Text.StyledText : Text.PlainText
        font.weight: sats ? Font.Normal : _style.weight
        Layout.alignment: Qt.AlignRight
        // (the implicit width stays the width of the whole text at the full size while the text is fitted; whole px,
        // as the layout sized the amount before the text size)
        Layout.preferredWidth: Math.min(Math.ceil(implicitWidth),
                                        Math.max(Math.ceil(boldMetrics.advanceWidth + baseMetrics.advanceWidth) + 1,
                                                 root._trailingMaxWidth))
        // fitted (narrower than its text at the full size): drawn at the right edge; else from the left of its own
        // width, as a label in the column (at 100 % exactly where it was before the text size)
        horizontalAlignment: implicitWidth > width + 0.5 ? Text.AlignRight : Text.AlignLeft
        fontSizeMode: Text.HorizontalFit
        minimumPixelSize: Math.min(m3.typeScale[role].size, font.pixelSize)
        TextMetrics {
            id: boldMetrics
            font.family: amount.font.family
            font.pixelSize: m3.typeScale[amount.role].size
            font.weight: Font.Bold
            font.letterSpacing: amount.font.letterSpacing
            text: amount.sats ? m3.satsParts(amount.amountText, Config.baseUnit).whole : ''
        }
        TextMetrics {
            id: baseMetrics
            font.family: amount.font.family
            font.pixelSize: m3.typeScale[amount.role].size
            font.weight: amount.sats ? Font.Normal : m3.typeScale[amount.role].weight
            // the letter spacing as drawn: fitting the text makes the letters smaller, not the spacing
            font.letterSpacing: amount.font.letterSpacing
            text: amount.sats ? m3.satsRegular(amount.amountText, Config.baseUnit) : amount.text
        }
    }

    function updateValueText() {
        if (!root.txValue) {
            root._valueText = ''
            return
        }
        var s = Config.formatSats(root.txValue)
        root._valueText = root.txValue.satsInt > 0 ? '+' + s : s
    }

    // as the classic fiat label: historic rate when enabled and known, else a recent rate, else nothing
    // Platurum (BR-357): a figure or nothing, never «NaN <CCY>» / «No data <CCY>» — the historic value only when its
    // day's rate is known (historicRateKnown), the current one only with a quote (rateKnown); the figure comes with
    // quotesUpdated / historyUpdated
    // Platurum (BR-362, plan fiat-show v3 D4): the row is the tightest place of the screen and holds 72 at 100 % (BR-357) —
    // its figure is compact in BOTH branches (plain: no thousands separator, no «+»), one look in one list.
    // (plan v3 G3) the rate is read again after the figure in both branches: a quote or a day's rate that died between
    // the two reads gives no line, not «NaN <CCY>»
    function updateFiatText() {
        var v = ''
        if (!Daemon.fx.enabled || !root.txValue) {
            v = ''
        } else if (Daemon.fx.historicRates && root.txTimestamp) {
            v = Daemon.fx.historicRateKnown(root.txTimestamp)
                ? Daemon.fx.fiatValueHistoric(root.txValue, root.txTimestamp) : ''
            if (!Daemon.fx.historicRateKnown(root.txTimestamp))
                v = ''
        } else if (Daemon.fx.isRecent(root.txTimestamp) && Daemon.fx.rateKnown) {
            v = Daemon.fx.fiatValue(root.txValue)
            if (!Daemon.fx.rateKnown)
                v = ''
        }
        root._fiatText = v === '' ? '' : v + ' ' + Daemon.fx.fiatCurrency
    }

    onTxValueChanged: { updateValueText(); updateFiatText() }
    onTxTimestampChanged: updateFiatText()

    onClicked: {
        if (root.txLightning)
            app.pushPage(app.routes.lightningPaymentDetails, {'key': root.txKey})
        else
            app.pushPage(app.routes.txDetails, {'txid': root.txKey})
    }

    // the model items are not QObjects: refresh the formatted strings on the events that change them
    Connections {
        target: Config
        function onBaseUnitChanged() { root.updateValueText() }
        function onThousandsSeparatorChanged() { root.updateValueText() }
    }

    Connections {
        target: Daemon.fx
        function onHistoricRatesChanged() { root.updateFiatText() }
        function onQuotesUpdated() { root.updateFiatText() }
        function onHistoryUpdated() { root.updateFiatText() }
        function onEnabledUpdated() { root.updateFiatText() }
    }

    Component.onCompleted: { updateValueText(); updateFiatText() }
}
