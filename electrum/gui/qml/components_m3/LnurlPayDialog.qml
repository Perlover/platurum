import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// "LNURL Payment request" of the Material 3 GUI, opened by PaymentFlow (invoiceParser.onLnurlRetrieved);
// replaces the classic LnurlPayRequestDialog.
// repeats: components/LnurlPayRequestDialog.qml:10-148 (contract: invoiceParser; commentValid,
// amountValid between min_sendable_sat and max_sendable_sat, valid; the range notice when min and max differ;
// provider and description; the amount prefilled with the minimum, editable only when min and max differ, every
// change copied to invoiceParser.amountOverride; the message field with its limit, color and counter, shown
// when comments are allowed; Pay... enabled when valid, it asks for the invoice with the message and closes).
// Look: an M3Dialog; the notice as M3InfoText, provider and description as detail rows, the
// amount as M3AmountField, the message as M3TextArea (over the limit: the error outline). A fixed amount is shown
// read-only in both fields (the classic disables the bitcoin field and keeps it in the normal color).
// Strings carried over keep the translation context of LnurlPayRequestDialog.qml.
M3Dialog {
    id: dialog

    title: qsTranslate('LnurlPayRequestDialog', 'LNURL Payment request')
    iconName: 'link'

    property var invoiceParser  // type: InvoiceParser

    property bool commentValid: comment.text.length <= invoiceParser.lnurlData['comment_allowed']
    // Platurum (BR-592): the range is checked on the last amount the field handed out (_amountSat), never on
    // textAsSats itself: another field's parse deletes the object the field holds (null until the field parses again,
    // the text still showing the amount) — as onTextAsSatsChanged skips that null, so does the check
    property var _amountSat: null
    // Platurum (BR-626): the service is never asked for 0 sat. It is asked for the amount in whole sats
    // (qeinvoice.lnurlGetInvoice: amountOverride.satsInt, the same parse as _amountSat) and lnurl.py floors minSendable to
    // whole sats, so a minimum below 1 sat reads 0: the lower bound is never below 1 sat. Every amount of 0 sat stays
    // invalid — the window's own «0», «0» typed, the field emptied, a text that is no amount («00015», BR-618; a lone
    // decimal sign: each parsed to the empty amount) and a fixed request whose both ends floor to 0
    property bool amountValid: _amountSat !== null
        && _amountSat >= Math.max(1, parseInt(invoiceParser.lnurlData['min_sendable_sat']))
        && _amountSat <= parseInt(invoiceParser.lnurlData['max_sendable_sat'])
    property bool valid: commentValid && amountValid

    // Platurum (BR-273, plan amounts-tile D7, check N4): «⚡ Can send: N sat» under the amount (and «≈ N CZK» under the
    // fiat amount while a rate is known) when the amount is the user's to choose; a tap puts min(N, the maximum) into the
    // field, read from the wallet at the tap — tappable only when that is at least the minimum. N is the wallet's «Can
    // send» (the total of that window). The texts are calls, refreshed on the events that change them. Every sat figure
    // here is a `real` (a QML `int` is 32 bits: above 21.47483647 BTC it wraps; review 1, F2)
    readonly property real _minSat: parseInt(invoiceParser.lnurlData['min_sendable_sat'])
    readonly property real _maxSat: parseInt(invoiceParser.lnurlData['max_sendable_sat'])
    readonly property bool _limitShown: Daemon.currentWallet !== null && Daemon.currentWallet.isLightning
        && invoiceParser.lnurlData['min_sendable_sat'] != invoiceParser.lnurlData['max_sendable_sat']
    property real _limitSat: 0
    property string _limitText
    property string _limitFiat
    readonly property real _limitPut: Math.min(_limitSat, _maxSat)
    readonly property bool _limitTappable: _limitPut > 0 && _limitPut >= _minSat
    function _refreshLimit() {
        if (!dialog._limitShown) {
            dialog._limitSat = 0
            dialog._limitText = ''
            dialog._limitFiat = ''
            return
        }
        var n = Daemon.currentWallet.lightningCanSend
        dialog._limitSat = n.satsInt
        dialog._limitText = qsTranslate('AmountLimit', 'Can send: %1').arg(m3.styledText(Config.formatSats(n.satsInt, true).replace(/ (?=\S+$)/, '\u00a0')))
        dialog._limitFiat = Daemon.fx.enabled && Daemon.fx.rateKnown
            ? '\u2248 ' + m3.styledText(Daemon.fx.fiatValue(n, false) + '\u00a0' + Daemon.fx.fiatCurrency) : ''
    }
    function _putLimit() {
        var v = Math.min(Daemon.currentWallet.lightningCanSend.satsInt, dialog._maxSat)
        if (v > 0 && v >= dialog._minSat)
            amountBtc.text = Config.formatSatsForEditing(v)
    }
    Connections {
        target: Daemon.currentWallet
        function onBalanceChanged() { dialog._refreshLimit() }
    }
    Connections {
        target: Config
        function onBaseUnitChanged() { dialog._refreshLimit() }
        function onThousandsSeparatorChanged() { dialog._refreshLimit() }
    }
    Connections {
        target: Daemon.fx
        function onEnabledUpdated() { dialog._refreshLimit() }
        function onQuotesUpdated() { dialog._refreshLimit() }
    }
    on_LimitShownChanged: _refreshLimit()
    Component.onCompleted: _refreshLimit()

    // the dialog never grows past the free zone (keyboard included): the content scrolls instead
    // (centered: the same margin above and below, clear of the status bar and of the navigation bar; while the
    // keyboard is open the navigation bar is under it and the margin is smaller, the height is short then;
    // as PasswordDialog.qml)
    height: Math.min(implicitHeight, parent
        ? parent.height - 2 * (app.keyboardFreeZone.state != 'visible'
            ? m3.space24 + Math.max(app.statusBarHeight, app.navigationBarHeight)
            : m3.space8 + app.statusBarHeight)
        : implicitHeight)
    onClosed: destroy()

    contentItem: Flickable {
        id: flick
        implicitHeight: form.implicitHeight
        contentHeight: form.implicitHeight
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: form
            width: flick.width
            spacing: m3.space12

            M3InfoText {
                Layout.fillWidth: true
                compact: true
                visible: invoiceParser.lnurlData['min_sendable_sat'] != invoiceParser.lnurlData['max_sendable_sat']
                text: qsTranslate('LnurlPayRequestDialog', 'Amount must be between %1 and %2 %3').arg(Config.formatSats(invoiceParser.lnurlData['min_sendable_sat'])).arg(Config.formatSats(invoiceParser.lnurlData['max_sendable_sat'])).arg(Config.baseUnit)
            }

            M3ListGroup {
                Layout.fillWidth: true
                color: m3.surfaceContainer

                // Platurum (BR-585, plan lnurl-safety v2 D4): the callback's host in ASCII, without userinfo or port
                // (QEInvoiceParser's 'service_host'), not its raw netloc
                M3DetailRow {
                    objectName: 'lnurlProvider'
                    label: qsTranslate('LnurlPayRequestDialog', 'Provider')
                    text: invoiceParser.lnurlData['service_host']
                }
                M3DetailRow {
                    label: qsTranslate('LnurlPayRequestDialog', 'Description')
                    text: invoiceParser.lnurlData['metadata_plaintext']
                }
            }

            // the label 'Amount' of the classic form is the label of the field
            M3AmountField {
                id: amountBtc
                Layout.fillWidth: true
                text: Config.formatSatsForEditing(invoiceParser.lnurlData['min_sendable_sat'])
                readOnly: !(invoiceParser.lnurlData['min_sendable_sat'] != invoiceParser.lnurlData['max_sendable_sat'])
                // Platurum (BR-392, plan lnurl-amount v2 D2): an amount another field's parse deleted comes as null —
                // skipped (it would write 0); every other value is a parse of this field's own text
                onTextAsSatsChanged: {
                    if (textAsSats) {
                        dialog._amountSat = textAsSats.satsInt
                        invoiceParser.amountOverride = textAsSats
                    }
                }
                belowShown: dialog._limitShown
                below: [
                    M3AmountLimit {
                        objectName: 'amountLimitSend'
                        text: dialog._limitText
                        enabled: dialog._limitTappable
                        onClicked: dialog._putLimit()
                    }
                ]
                fiatBelowShown: dialog._limitShown && dialog._limitFiat !== ''
                fiatBelow: [
                    M3AmountLimit {
                        objectName: 'amountLimitSendFiat'
                        text: dialog._limitFiat
                        enabled: dialog._limitTappable
                        onClicked: dialog._putLimit()
                    }
                ]
            }

            M3Text {
                visible: invoiceParser.lnurlData['comment_allowed'] > 0
                role: 'labelLarge'
                color: m3.surfaceVariantOn
                text: qsTranslate('LnurlPayRequestDialog', 'Message')
            }
            M3TextArea {
                id: comment
                Layout.fillWidth: true
                Layout.minimumHeight: 160
                visible: invoiceParser.lnurlData['comment_allowed'] > 0
                wrapMode: TextEdit.Wrap
                placeholderText: qsTranslate('LnurlPayRequestDialog', 'Enter an (optional) message for the receiver')
                color: text.length > invoiceParser.lnurlData['comment_allowed'] ? m3.error : m3.surfaceOn
                errorText: text.length > invoiceParser.lnurlData['comment_allowed'] ? ' ' : ''
            }
            M3Text {
                Layout.leftMargin: m3.space16
                visible: invoiceParser.lnurlData['comment_allowed'] > 0
                role: 'bodySmall'
                color: m3.surfaceVariantOn
                text: qsTranslate('LnurlPayRequestDialog', '%1 character remaining', '%1 characters remaining', Math.max(0, (invoiceParser.lnurlData['comment_allowed'] - comment.text.length) )).arg(Math.max(0, (invoiceParser.lnurlData['comment_allowed'] - comment.text.length) ))
            }
        }
    }

    buttons: [
        M3Button {
            variant: 'filled'
            text: qsTranslate('LnurlPayRequestDialog', 'Pay...')
            iconName: 'check'
            enabled: valid
            onClicked: {
                invoiceParser.lnurlGetInvoice(comment.text)
                dialog.close()
            }
        }
    ]
}
