import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

import "controls"

// Confirmation of an on-chain payment ("Transaction Fee") of the Material 3 GUI (a full-screen dialog,
// created by PaymentFlow.payOnchain / startSweep and later by the channel opening, the result goes out by
// `accepted`). The API is that of the classic dialog: finalizer, satoshis, address, message, showOptions,
// amountLabelText, sendButtonText, title, accepted/rejected, doAccept/doReject.
// repeats: components/ConfirmTxDialog.qml:10-298 (the API, address and amount copied to the finalizer,
// updateAmountText() with the effective amount while valid, the fee picker with the extra fee, the options:
// multiple change addresses and output value rounding with their helps, the warning, inputs and outputs without
// taps and sharing, the send button text by the wallet kind, enabled while valid -> doAccept(), doReject() when
// the dialog closes). Only the look differs, and the options are written on onToggled instead of
// onCheckedChanged + activeFocus (the same "user change only" rule for a row that takes no focus on press).
// Strings keep the translation context of the classic file (qsTranslate('ConfirmTxDialog', ...)).
M3FullScreenDialog {
    id: dialog

    required property QtObject finalizer
    required property var satoshis  // type: Amount
    property string address
    property string message
    property bool showOptions: true
    property alias amountLabelText: amountLabel.text
    property alias sendButtonText: sendBar.text
    // Platurum (BR-657, track labels plan v2 Р4 + Q1): the optional «Label» field under the amount — shown only by the
    // payment's factory (PaymentFlow confirmPaymentDialog), never for a sweep or a channel opening. Prefilled with the
    // URI's BIP21 `label`; while it is empty the line under it shows `labelDefault` (the invoice's message: the label the
    // transaction gets when nothing is typed). takeLabel() is what the payment carries (PaymentFlow.payOnchain).
    property bool labelShown: false
    property string labelPrefill
    property string labelDefault
    // Platurum (BR-665, track send-outcome plan v2 D2): the window shows the outcome of the payment it sends — set by
    // PaymentFlow.payOnchain for a wallet that signs and broadcasts by itself. «Pay...» then emits sendRequested() and
    // the window stays: the finalizer's sendState ('' / 'sending' / 'failed' / 'sent', QETxFinalizer) drives the button,
    // the content (editable only before anything was broadcast: after a refusal the signed tx is frozen) and the green
    // line «Transaction sent»; «Close» closes. Off (sweep, channel opening, the other payments): doAccept() as before.
    property bool showsOutcome: false
    signal sendRequested()
    // the finalizer's state; a finalizer without one (a scene's stand-in, a sweep) reads as '' (check v1 E6)
    readonly property string _sendState: typeof finalizer.sendState === 'string' ? finalizer.sendState : ''
    // Platurum (BR-887, track one-coin plan v2 D10): the invoice of this window is being paid, or was, by another one. Only as
    // long as this window has sent nothing: its own payment, or its retry, is not another one
    property bool invoicePaidElsewhere: false
    readonly property bool turnedOff: _sendState === '' && invoicePaidElsewhere
    // told to the finalizer only when true (check-2 N7), once both are set (their order at creation is not given)
    onShowsOutcomeChanged: if (showsOutcome && finalizer) finalizer.outcomeShown = true
    onFinalizerChanged: if (showsOutcome && finalizer) finalizer.outcomeShown = true

    // the typed label; the word the keyboard is still composing is committed first (check-2 E5)
    function takeLabel() {
        Qt.inputMethod.commit()
        return labelField.text
    }

    title: qsTranslate('ConfirmTxDialog', 'Transaction Fee')
    iconName: 'help'

    // copy these to finalizer
    onAddressChanged: finalizer.address = address
    // (BR-822, plan v2 D12: the finalizer keeps a copy; the payment's Amount goes with the invoice page, which leaves when
    // the tx was sent, while this window stays: no amount then, never a 0)
    onSatoshisChanged: if (satoshis) finalizer.amount = satoshis

    // Platurum (BR-387, plan amount-fiat-quote v2 D3): a MAX send before its transaction is valid has no amount to show
    // (an estimate the page carried may be built with a zero fee and is not what will be sent): both money lines empty,
    // the unit and the currency code with them; valid — the effective amount; valid again lost — empty again
    function updateAmountText() {
        if (finalizer.valid) {
            btcRow.amountText = Config.formatSats(finalizer.effectiveAmount, false)
            fiatRow.amountText = _fiatOf(finalizer.effectiveAmount)
        } else if (finalizer.amount.isMax) {
            btcRow.amountText = ''
            fiatRow.amountText = ''
        } else {
            btcRow.amountText = Config.formatSats(finalizer.amount, false)
            fiatRow.amountText = _fiatOf(finalizer.amount)
        }
    }
    // Platurum (BR-363, plan fiat-show v2 D1, D3): Python's figure or '' (the line stays, empty), never «No data»; the
    // rate is read again after the figure (a quote that died between the two reads gives ''). Written again on every
    // quotesUpdated: the figure comes with the quote on the open dialog, and goes when the quote dies
    function _fiatOf(a) {
        var v = Daemon.fx.enabled && Daemon.fx.rateKnown ? Daemon.fx.fiatValue(a, false) : ''
        return Daemon.fx.rateKnown ? v : ''
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Flickable {
            id: flickable
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentHeight: content.implicitHeight + 2 * m3.space16
            interactive: height < contentHeight
            boundsBehavior: Flickable.StopAtBounds

            ColumnLayout {
                id: content
                readonly property int margin: m3.screenMargin(dialog.width)
                x: Math.max(margin, (flickable.width - width) / 2)
                y: m3.space16
                width: Math.min(m3.maxContentWidth, flickable.width - 2 * margin)
                spacing: m3.space16
                // BR-665 (plan v2 D2, E3 of the first check): nothing changes the tx once a broadcast was asked
                enabled: !dialog.showsOutcome || dialog._sendState === ''

                // --- amount (ConfirmTxDialog.qml:67-120) ---
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: m3.space4

                    M3Text {
                        id: amountLabel
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        role: 'labelLarge'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        text: qsTranslate('ConfirmTxDialog', 'Amount to send')
                    }

                    // the amount's font shrinks to fit the line, down to its size at 100 % and not below the unit's
                    // size; an amount that does not fit even then (a large text size) is shown by btcLines: the unit
                    // below, the digits fitted or wrapped between groups — never cut. The whole bitcoins bold, the other
                    // digits regular (BR-31): measured as the two parts
                    Row {
                        id: btcRow
                        Layout.alignment: Qt.AlignHCenter
                        visible: oneLine
                        // Platurum (BR-536, the rule of BR-138): mirrored (Arabic, Persian) the pair still reads "digits,
                        // then unit" ("50 000 sat"): the row is not mirrored, it stays centred
                        LayoutMirroring.enabled: false
                        LayoutMirroring.childrenInherit: true
                        // Platurum (BR-387, plan amount-fiat-quote v2 D3): with no amount (a MAX send not yet valid) the
                        // line stays, empty, one line high — at 100 % nothing below moves when the amount comes
                        Layout.minimumHeight: btcValue.lineHeight
                        spacing: m3.space8
                        property string amountText
                        readonly property int fullSize: m3.textStyle('headlineSmall').size
                        readonly property int minSize: Math.min(fullSize, m3.typeScale['headlineSmall'].size)
                        readonly property int besideSize: Math.min(fullSize,
                            Math.max(minSize, m3.textStyle('titleMedium').size))
                        readonly property real amountAdvance: btcMetricsBold.advanceWidth + btcMetrics.advanceWidth
                        readonly property bool oneLine: amountAdvance * besideSize / fullSize
                            + spacing + btcUnit.implicitWidth <= content.width
                        TextMetrics {
                            id: btcMetricsBold
                            font.family: btcValue.font.family
                            font.weight: Font.Bold
                            font.pixelSize: btcRow.fullSize
                            text: m3.satsParts(btcRow.amountText, Config.baseUnit).whole
                        }
                        TextMetrics {
                            id: btcMetrics
                            font.family: btcValue.font.family
                            font.weight: Font.Normal
                            font.pixelSize: btcRow.fullSize
                            text: m3.satsRegular(btcRow.amountText, Config.baseUnit)
                        }
                        M3Text {
                            id: btcValue
                            role: 'headlineSmall'
                            font.weight: Font.Normal
                            textFormat: Text.StyledText
                            font.pixelSize: Math.max(btcRow.minSize, Math.min(btcRow.fullSize, Math.floor(btcRow.fullSize
                                * (content.width - btcUnit.implicitWidth - btcRow.spacing)
                                / Math.max(1, btcRow.amountAdvance))))
                            // the line of a smaller font is smaller in proportion: its baseline stays on the unit's
                            lineHeight: Math.round(m3.textStyle('headlineSmall').line * font.pixelSize / btcRow.fullSize)
                            text: m3.satsMarkup(btcRow.amountText, Config.baseUnit)
                        }
                        M3Text {
                            id: btcUnit
                            anchors.baseline: btcValue.baseline
                            role: 'titleMedium'
                            color: m3.surfaceVariantOn
                            text: btcRow.amountText !== '' ? Config.baseUnit : ''
                        }
                    }
                    M3AmountText {
                        id: btcLines
                        sats: true  // the whole bitcoins bold, groups between which it wraps (BR-31)
                        Layout.alignment: Qt.AlignHCenter
                        visible: !btcRow.oneLine
                        stacked: true
                        horizontalAlignment: Qt.AlignHCenter
                        fit: true
                        role: 'headlineSmall'
                        unitRole: 'titleMedium'
                        spacing: m3.space8
                        amountText: btcRow.amountText
                        unitText: btcRow.amountText !== '' ? Config.baseUnit : ''
                    }

                    // the fiat value; wider than the column, its digits wrap (fiatLines)
                    Row {
                        id: fiatRow
                        Layout.alignment: Qt.AlignHCenter
                        visible: Daemon.fx.enabled && oneLine
                        // Platurum (BR-536, the rule of BR-138): "92.00 EUR" in Arabic and Persian too, as btcRow
                        LayoutMirroring.enabled: false
                        LayoutMirroring.childrenInherit: true
                        // Platurum (BR-363, plan fiat-show v2 D3): with no figure the line stays, empty, one line high —
                        // nothing below it moves when the quote comes or goes
                        Layout.minimumHeight: fiatCurrency.lineHeight
                        spacing: m3.space4
                        property string amountText
                        readonly property bool oneLine: fiatValue.implicitWidth + spacing + fiatCurrency.implicitWidth
                            <= content.width
                        M3Text {
                            id: fiatValue
                            role: 'bodyMedium'
                            color: m3.surfaceVariantOn
                            text: fiatRow.amountText
                        }
                        M3Text {
                            id: fiatCurrency
                            role: 'bodyMedium'
                            color: m3.surfaceVariantOn
                            text: fiatRow.amountText !== '' ? Daemon.fx.fiatCurrency : ''
                        }
                    }
                    M3AmountText {
                        id: fiatLines
                        Layout.alignment: Qt.AlignHCenter
                        visible: Daemon.fx.enabled && !fiatRow.oneLine
                        horizontalAlignment: Qt.AlignHCenter
                        role: 'bodyMedium'
                        color: m3.surfaceVariantOn
                        amountText: fiatRow.amountText
                        unitText: fiatRow.amountText !== '' ? Daemon.fx.fiatCurrency : ''
                    }

                    Component.onCompleted: updateAmountText()
                    Connections {
                        target: Daemon.fx
                        function onQuotesUpdated() {
                            updateAmountText()
                        }
                    }
                    Connections {
                        target: finalizer
                        function onEffectiveAmountChanged() {
                            updateAmountText()
                        }
                        function onValidChanged() {
                            updateAmountText()
                        }
                    }
                }

                // Platurum (BR-657): the label of the transaction, typed in the same window as the amount
                M3TextField {
                    id: labelField
                    objectName: 'confirmTxLabelField'
                    Layout.fillWidth: true
                    visible: dialog.labelShown
                    label: qsTranslate('TxDetails', 'Label')
                    text: dialog.labelPrefill
                    supportingText: displayText === '' ? dialog.labelDefault : ''
                }

                // --- fee (ConfirmTxDialog.qml:122-149) ---
                M3SectionHeader {
                    Layout.fillWidth: true
                    Layout.bottomMargin: -m3.space8
                    flushStart: true
                    text: qsTranslate('ConfirmTxDialog', 'Fee')
                }

                M3Card {
                    Layout.fillWidth: true

                    M3FeePicker {
                        id: feepicker
                        width: parent.width
                        finalizer: dialog.finalizer

                        M3Text {
                            id: extraFeeLabel
                            Layout.fillWidth: true
                            visible: !finalizer.extraFee.isEmpty
                            role: 'bodyMedium'
                            color: m3.surfaceVariantOn
                            wrapMode: Text.Wrap
                            text: qsTranslate('ConfirmTxDialog', 'Extra fee')
                        }

                        // beside its label: the room the label leaves, at least half the row (the amount fits it, or
                        // shrinks and wraps inside it, M3Amount)
                        M3Amount {
                            Layout.alignment: Qt.AlignRight
                            Layout.fillWidth: false
                            Layout.preferredWidth: Math.min(oneLineWidth, Math.max(feepicker.width / 2,
                                feepicker.width - m3.space8 - extraFeeLabel.implicitWidth))
                            visible: !finalizer.extraFee.isEmpty
                            amount: finalizer.extraFee
                            fiatRole: 'bodySmall'
                        }
                    }
                }

                // --- options (ConfirmTxDialog.qml:151-210) ---
                M3ListGroup {
                    Layout.fillWidth: true
                    visible: showOptions

                    M3ListItem {
                        id: optionstoggle
                        property bool collapsed: true
                        headline: qsTranslate('ConfirmTxDialog', 'Options')
                        onClicked: collapsed = !collapsed
                        trailing: Component {
                            M3Icon {
                                iconName: optionstoggle.collapsed ? 'expand_more' : 'expand_less'
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        visible: !optionstoggle.collapsed
                        spacing: 0

                        M3CheckRow {
                            Layout.fillWidth: true
                            text: qsTranslate('ConfirmTxDialog', 'Use multiple change addresses')
                            // the classic writes on a user change only (onCheckedChanged + activeFocus: a
                            // CheckBox takes the focus on press); a CheckDelegate takes no focus on press, so
                            // the user change is onToggled (emitted on a tap, a click or Space only)
                            onToggled: {
                                Daemon.currentWallet.multipleChange = checked
                                finalizer.doUpdate()
                            }
                            Component.onCompleted: {
                                checked = Daemon.currentWallet.multipleChange
                            }
                        }

                        M3HelpButton {
                            heading: qsTranslate('ConfirmTxDialog', 'Use multiple change addresses')
                            helptext: [qsTranslate('ConfirmTxDialog', 'In some cases, use up to 3 change addresses in order to break up large coin amounts and obfuscate the recipient address.'),
                                       qsTranslate('ConfirmTxDialog', 'This may result in higher transaction fees.')].join(' ')
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        visible: !optionstoggle.collapsed
                        spacing: 0

                        M3CheckRow {
                            Layout.fillWidth: true
                            text: Config.shortDescFor('WALLET_COIN_CHOOSER_OUTPUT_ROUNDING')
                            // user change only: onToggled (see above)
                            onToggled: {
                                Config.outputValueRounding = checked
                                finalizer.doUpdate()
                            }
                            Component.onCompleted: {
                                checked = Config.outputValueRounding
                            }
                        }

                        M3HelpButton {
                            heading: Config.shortDescFor('WALLET_COIN_CHOOSER_OUTPUT_ROUNDING')
                            helptext: Config.longDescFor('WALLET_COIN_CHOOSER_OUTPUT_ROUNDING')
                        }
                    }
                }

                // --- warning (ConfirmTxDialog.qml:212-221) ---
                M3InfoText {
                    Layout.fillWidth: true
                    visible: finalizer.warning != ''
                    text: finalizer.warning
                    iconStyle: M3InfoText.IconStyle.Warn
                }

                // --- inputs and outputs (ConfirmTxDialog.qml:223-276) ---
                TxIoSection {
                    Layout.fillWidth: true
                    context: 'ConfirmTxDialog'
                    shown: finalizer.valid
                    inputs: finalizer.inputs
                    outputs: finalizer.outputs
                    allowClickInputs: false
                    allowShareOutputs: false
                    allowClickOutputs: false
                }
            }
        }

        // Platurum (BR-665, plan v2 D2): the outcome, in the green of a paid Lightning invoice's status card
        // (InvoicePage statusCard 'done'); between the content and the button, so the button does not move
        Rectangle {
            id: sentLine
            objectName: 'confirmTxSent'
            Layout.fillWidth: true
            visible: dialog.showsOutcome && dialog._sendState === 'sent'
            color: m3.successContainer
            implicitHeight: sentRow.implicitHeight + 2 * m3.space12
            RowLayout {
                id: sentRow
                readonly property int margin: m3.screenMargin(sentLine.width)
                x: Math.max(margin, (sentLine.width - width) / 2)
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(m3.maxContentWidth, sentLine.width - 2 * margin)
                spacing: m3.space12
                M3Icon {
                    iconName: 'check_circle'
                    color: m3.successContainerOn
                    mono: true  // one colour on the green container (as the paid status card's)
                }
                M3Text {
                    Layout.fillWidth: true
                    role: 'titleMedium'
                    color: m3.successContainerOn
                    wrapMode: Text.Wrap
                    text: qsTranslate('ConfirmTxDialog', 'Transaction sent')
                }
            }
        }

        // ConfirmTxDialog.qml:281-294
        TxDialogButtonBar {
            id: sendBar
            objectName: 'confirmTxSendBar'
            Layout.fillWidth: true
            text: dialog.showsOutcome && dialog._sendState === 'sent'
                    ? qsTranslate('HelpDialog', 'Close')
                    : (Daemon.currentWallet.isWatchOnly || !Daemon.currentWallet.canSignWithoutCosigner)
                        ? qsTranslate('ConfirmTxDialog', 'Finalize...')
                        : qsTranslate('ConfirmTxDialog', 'Pay...')
            iconName: dialog.showsOutcome && dialog._sendState === 'sent' ? '' : 'send'
            // BR-665: in the outcome mode off while sending (no second press), on for «Close» and for the retry of the
            // same signed tx after a refusal
            enabled: !dialog.showsOutcome
                ? finalizer.valid && !dialog.turnedOff
                : dialog._sendState === 'sent' || dialog._sendState === 'failed'
                    || (dialog._sendState === '' && finalizer.valid && !dialog.turnedOff)
            onClicked: {
                if (!dialog.showsOutcome) {
                    doAccept()
                } else if (dialog._sendState === 'sent') {
                    dialog.doReject()
                } else {
                    dialog.sendRequested()
                }
            }
        }
    }

    // BR-665 (plan v2 D2, D4): closed while sending — the hold is released as the window starts to close, the snackbar
    // tells what comes
    onAboutToHide: {
        if (showsOutcome && _sendState === 'sending')
            finalizer.releaseNotice()
    }
    onClosed: doReject()
}
