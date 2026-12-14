import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// The LNURL-withdraw window of the Material 3 GUI — money comes TO this wallet («Receive from <service>»), opened by
// PaymentFlow (requestDetails.onNeedsLNURLUserInput); replaces the classic LnurlWithdrawRequestDialog.
// repeats: components/LnurlWithdrawRequestDialog.qml:10-182 (contract: wallet, requestDetails; the
// limits: walletCanReceive, provider min / max, effective min / max, insufficientLiquidity, liquidityWarning,
// amountValid / valid; walletCanReceive taken on completion and on balanceChanged unless busy; the
// three notices with their conditions and texts; provider, description; the amount field prefilled with the
// effective maximum and editable only when the provider's min and max differ; the button (the classic's
// Withdraw..., Receive here) enabled when valid and not busy, it requests the withdrawal of the entered amount and
// closes).
// Look: an M3Dialog titled «Receive from <service>» with a first line saying the money comes to this wallet
// (BR-566); notices as M3InfoText, provider and description as detail rows, the amount as
// M3AmountField. A fixed amount is shown read-only in both fields (the classic disables the bitcoin field and
// keeps it in the normal color).
// Strings carried over keep the translation context of LnurlWithdrawRequestDialog.qml.
M3Dialog {
    id: dialog

    // Platurum (BR-566, plan pay-parse v1 D6 + N1, N7): the window says RECEIVE — the title names the service that pays
    // (the callback's host, QERequestDetails' 'service_host'), the first line says where the money goes, the button
    // receives
    title: qsTranslate('LnurlWithdrawRequestDialog', 'Receive from %1')
        .arg(m3.isolated(requestDetails.lnurlData['service_host']))
    iconName: 'link'

    property var wallet: Daemon.currentWallet  // type: Wallet
    property var requestDetails  // type: RequestDetails

    // Platurum (BR-289): every sat sum here is a `real` (a QML `int` is 32 bits: above 21.47483647 BTC it wraps)
    // Platurum (BR-541, plan receive-parts-ui v1 D4 + check E3, E6): the wallet's limit is M («in parts up to ≈ M»,
    // lightningCanReceiveParts: the owner's decision — the service is asked for up to what the channels take in parts);
    // X (lightningCanReceive, one payment) is read in the same two places only for the «≈» before M in the texts. The
    // limit that decides (the «between» note, the field, the Receive button) is the exact M; with one channel M = X
    property real walletCanReceive: 0
    property real walletCanReceiveOne: 0
    readonly property string _approx: walletCanReceive > walletCanReceiveOne ? m3.approxPrefix : ''
    property real providerMinWithdrawable: parseInt(requestDetails.lnurlData['min_withdrawable_sat'])
    property real providerMaxWithdrawable: parseInt(requestDetails.lnurlData['max_withdrawable_sat'])
    property real effectiveMinWithdrawable: Math.max(providerMinWithdrawable, 1)
    property real effectiveMaxWithdrawable: Math.min(providerMaxWithdrawable, walletCanReceive)
    property bool insufficientLiquidity: effectiveMinWithdrawable > walletCanReceive
    property bool liquidityWarning: providerMaxWithdrawable > walletCanReceive

    property bool amountValid: !dialog.insufficientLiquidity &&
        amountBtc.textAsSats.satsInt >= dialog.effectiveMinWithdrawable &&
        amountBtc.textAsSats.satsInt <= dialog.effectiveMaxWithdrawable
    property bool valid: amountValid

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

    Component.onCompleted: {
        dialog.walletCanReceiveOne = wallet.lightningCanReceive.satsInt
        dialog.walletCanReceive = wallet.lightningCanReceiveParts.satsInt
        amountBtc.text = Config.formatSatsForEditing(dialog.effectiveMaxWithdrawable)
    }
    // Platurum (BR-99): the field is filled here, not bound — M3AmountField rewrites its own text (groups while it is
    // not edited), which would drop a binding; a new maximum (the wallet's capacity changed) fills it again, as the
    // binding of the classic does
    onEffectiveMaxWithdrawableChanged: amountBtc.text = Config.formatSatsForEditing(dialog.effectiveMaxWithdrawable)

    Connections {
        // assign walletCanReceive directly to prevent a binding loop
        // (Platurum BR-289: the notify of lightningCanReceive is balanceChanged, named here; the classic's
        // onLightningCanReceiveChanged reached the same notify — QML ties on<Property>Changed to the property's
        // notify signal; measured, track can-receive)
        target: wallet
        function onBalanceChanged() {
            if (!requestDetails.busy) {
                // don't assign while busy to prevent the view from changing while receiving
                // the incoming payment
                dialog.walletCanReceiveOne = wallet.lightningCanReceive.satsInt
                dialog.walletCanReceive = wallet.lightningCanReceiveParts.satsInt
            }
        }
    }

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

            M3Text {
                objectName: 'withdrawDirection'
                Layout.fillWidth: true
                role: 'bodyMedium'
                wrapMode: Text.Wrap
                text: qsTranslate('LnurlWithdrawRequestDialog', '%1 sends the money to this wallet. Nothing is paid from your balance.')
                        .arg(m3.isolated(requestDetails.lnurlData['service_host']))
            }

            M3InfoText {
                Layout.fillWidth: true
                compact: true
                visible: dialog.insufficientLiquidity
                text: qsTranslate('LnurlWithdrawRequestDialog', 'Too little incoming liquidity to satisfy this withdrawal request.')
                          + '\n\n'
                          + qsTranslate('LnurlWithdrawRequestDialog', 'Can receive: %1')
                            .arg(m3.isolated(dialog._approx + Config.formatSats(dialog.walletCanReceive) + ' ' + Config.baseUnit))
                          + '\n'
                          + qsTranslate('LnurlWithdrawRequestDialog', 'Minimum withdrawal amount: %1')
                            .arg(m3.isolated(Config.formatSats(dialog.providerMinWithdrawable) + ' ' + Config.baseUnit))
                          + '\n\n'
                          + qsTranslate('LnurlWithdrawRequestDialog', 'Do a submarine swap in the \'Channels\' tab to get more incoming liquidity.')
                iconStyle: M3InfoText.IconStyle.Error
            }

            M3InfoText {
                Layout.fillWidth: true
                compact: true
                visible: !dialog.insufficientLiquidity && dialog.providerMinWithdrawable != dialog.providerMaxWithdrawable
                text: qsTranslate('LnurlWithdrawRequestDialog', 'Amount must be between %1 and %2 %3')
                        .arg(Config.formatSats(dialog.effectiveMinWithdrawable))
                        .arg(Config.formatSats(dialog.effectiveMaxWithdrawable))
                        .arg(Config.baseUnit)
            }

            M3InfoText {
                Layout.fillWidth: true
                compact: true
                visible: dialog.liquidityWarning && !dialog.insufficientLiquidity
                text: qsTranslate('LnurlWithdrawRequestDialog', 'The maximum withdrawable amount (%1) is larger than what your channels can receive (%2).')
                            .arg(m3.isolated(Config.formatSats(dialog.providerMaxWithdrawable) + ' ' + Config.baseUnit))
                            .arg(m3.isolated(dialog._approx + Config.formatSats(dialog.walletCanReceive) + ' ' + Config.baseUnit))
                        + ' '
                        + qsTranslate('LnurlWithdrawRequestDialog', 'You may need to do a submarine swap to increase your incoming liquidity.')
                iconStyle: M3InfoText.IconStyle.Warn
            }

            M3ListGroup {
                Layout.fillWidth: true
                color: m3.surfaceContainer

                // Platurum (BR-585, plan lnurl-safety v2 D4): the host the title names (the callback's, ASCII, no
                // userinfo or port), not the callback's raw netloc
                M3DetailRow {
                    objectName: 'lnurlProvider'
                    label: qsTranslate('LnurlWithdrawRequestDialog', 'Provider')
                    text: requestDetails.lnurlData['service_host']
                }
                M3DetailRow {
                    visible: requestDetails.lnurlData['default_description']
                    label: qsTranslate('LnurlWithdrawRequestDialog', 'Description')
                    text: requestDetails.lnurlData['default_description']
                }
            }

            // the label 'Amount' of the classic form is the label of the field
            M3AmountField {
                id: amountBtc
                Layout.fillWidth: true
                readOnly: !(!dialog.insufficientLiquidity && (dialog.providerMinWithdrawable != dialog.providerMaxWithdrawable))
            }
        }
    }

    buttons: [
        M3Button {
            variant: 'filled'
            text: qsTranslate('LnurlWithdrawRequestDialog', 'Receive')
            iconName: 'check'
            enabled: valid && !requestDetails.busy
            onClicked: {
                var satsAmount = amountBtc.textAsSats.satsInt;
                requestDetails.lnurlRequestWithdrawal(satsAmount);
                dialog.close();
            }
        }
    ]
}
