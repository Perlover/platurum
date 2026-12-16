import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// "Create Invoice" of the Material 3 GUI: the parameters of a new payment request, opened by the Receive button
// (PaymentFlow.openReceiveDetailsDialog); replaces the classic ReceiveDetailsDialog.
// repeats: components/ReceiveDetailsDialog.qml:11-150 (the API read by the factory on accept:
// amount, description, expiry, isLightning; the message, amount and expiry fields; Onchain accepts at once;
// Lightning: its enabled condition, then accept on an existing channel, the confirmation of a just-in-time
// channel, or "Amount too low") and components/controls/RequestExpiryComboBox.qml:6-35 (the five
// expiry choices, the initial choice from Config.requestExpiry, else the first; a choice of the user is saved
// to Config.requestExpiry unless it is "Never" (0)).
// Look: an M3Dialog with an outlined message field, M3AmountField (bitcoin and, with fx, fiat), the
// expiry as a choice row, and the two classic buttons Onchain / Lightning as Material 3 buttons.
// Strings carried over keep the translation context of their classic file.
M3Dialog {
    id: dialog

    title: qsTranslate('ReceiveDetailsDialog', 'Create Invoice')

    // Platurum (BR-618): the text of the amount in the base unit (the sats of a text read as bitcoins), which
    // PaymentFlow parses when the request is made
    readonly property string amount: amountBtc.amountText
    property alias description: message.text
    property int expiry: _expiryChoices[0].value
    property bool isLightning: false

    // Platurum (BR-273, plan amounts-tile D8, F3, check E4): under the amount «⚡ Can receive: N sat» and under the fiat
    // amount (while a rate is known) «⚡ ≈ N CZK», each followed by the on-chain chain icon and «∞» (on-chain takes any
    // amount); a Lightning wallet only. An amount above N turns them to the error colour. The Lightning button takes an
    // amount on the channels by the core's rule (wallet.py: N > 0 and amount <= N): an amount above N is red and not
    // taken; at N = 0 nothing is taken, while the line stays grey until an amount is typed. A tap opens «Can
    // receive» (the field gives up its focus and the keyboard goes first: the window is at the bottom of the screen).
    // N is the wallet's «Can receive» (the total of that window); the texts are calls, refreshed on the events that
    // change them. Every sat figure here is a `real` (a QML `int` is 32 bits: above 21.47483647 BTC it wraps; review 1,
    // F1)
    readonly property bool _limitShown: Daemon.currentWallet !== null && Daemon.currentWallet.isLightning
    property real _limitSat: 0
    property string _limitText
    property string _limitFiat
    readonly property real _amountSat: amountBtc.textAsSats ? amountBtc.textAsSats.satsInt : 0
    // Platurum (BR-290, plan receive-parts v1 D4, D5 + check E6, E8): with M («in parts up to ≈ M», the wallet's
    // lightningCanReceiveParts, = N with one channel) above N the line reads «One payment up to N · in parts up to ≈ M»
    // (the fiat line: the same words with both fiat values); the channels take an amount up to M (the payer's wallet
    // splits it above N), so the line turns red and the Lightning button stops above M (was above N). M = N: as before.
    // «Max» puts M into the field.
    readonly property bool _channelsTake: Daemon.currentWallet.isLightning
        && Daemon.currentWallet.lightningCanReceiveParts.satsInt > 0
        && Daemon.currentWallet.lightningCanReceiveParts.satsInt >= _amountSat
    readonly property bool _limitWarn: _amountSat > _limitSat
    function _fiat(a) {
        return m3.styledText(Daemon.fx.fiatValue(a, false) + '\u00a0' + Daemon.fx.fiatCurrency)
    }
    function _refreshLimit() {
        if (!dialog._limitShown) {
            dialog._limitSat = 0
            dialog._limitText = ''
            dialog._limitFiat = ''
            return
        }
        var n = Daemon.currentWallet.lightningCanReceive
        var m = Daemon.currentWallet.lightningCanReceiveParts
        var parts = m.satsInt > n.satsInt
        dialog._limitSat = parts ? m.satsInt : n.satsInt
        dialog._limitText = parts
            ? m3.approxIsolated(m3.styledText(qsTranslate('AmountLimit', 'One payment up to %1 · in parts up to ≈ %2'))).arg(m3.styledText(Config.formatSats(n.satsInt, true).replace(/ (?=\S+$)/, '\u00a0'))).arg(m3.styledText(Config.formatSats(m.satsInt, true).replace(/ (?=\S+$)/, '\u00a0')))
            : qsTranslate('AmountLimit', 'Can receive: %1').arg(m3.styledText(Config.formatSats(n.satsInt, true).replace(/ (?=\S+$)/, '\u00a0')))
        dialog._limitFiat = !(Daemon.fx.enabled && Daemon.fx.rateKnown) ? ''
            : parts ? m3.approxIsolated(m3.styledText(qsTranslate('AmountLimit', 'One payment up to %1 · in parts up to ≈ %2'))).arg(m3.isolated('\u2248 ' + _fiat(n))).arg(m3.isolated(_fiat(m)))
            : '\u2248 ' + _fiat(n)
    }
    function _putMax() {
        amountBtc.text = Config.formatSatsForEditing(Daemon.currentWallet.lightningCanReceiveParts.satsInt)
    }
    function _explainLimit() {
        amountBtc.btcfield.focus = false
        amountBtc.fiatfield.focus = false
        Qt.inputMethod.hide()
        app.explainMoney('canReceive', false)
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

    // RequestExpiryComboBox.qml:16-20
    readonly property var _expiryChoices: [
        { text: qsTranslate('RequestExpiryComboBox', '10 minutes'), value: 10*60 },
        { text: qsTranslate('RequestExpiryComboBox', '1 hour'), value: 60*60 },
        { text: qsTranslate('RequestExpiryComboBox', '1 day'), value: 24*60*60 },
        { text: qsTranslate('RequestExpiryComboBox', '1 week'), value: 7*24*60*60 },
        { text: qsTranslate('RequestExpiryComboBox', 'Never'), value: 0 }
    ]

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

    // Platurum (BR-413): while the on-screen keyboard is open, the field being typed into is shown with what belongs
    // to it below: an amount field with its «⚡» line (at 150 % the follower's margin under the field left the
    // «≈ … CZK» line cut at the edge of the content, right above the buttons), the message with its supporting text;
    // with M3KeyboardFollower's margins (16 above the field, 32 below it). As little as needed; a block taller than
    // the view is shown from the field's top. Nothing moves while the keyboard is closed, nor while typing
    // Platurum (BR-427): nothing moves under a press the keyboard zone holds: a run that falls inside the hold is
    // deferred to its end; a hold that deferred nothing asks nothing (a scroll by hand stays where the finger left it)
    property bool _keepDeferred: false
    function _keepInView() {
        if (app.keyboardFreeZone.held === true) {
            _keepDeferred = true
            return
        }
        if (app.keyboardFreeZone.state !== 'visible' || flick.height <= 0)
            return
        var field = null, last = null
        if (message.field.activeFocus) {
            field = message.field
            last = message
        } else if (amountBtc.btcfield.activeFocus) {
            field = amountBtc.btcfield
            // (BR-618, plan v2 N10) the badge's line under the field when the «⚡» line is not there
            last = limitSat.visible ? limitSat : amountBtc.badgeRowShown ? amountBtc.badgeRow : null
        } else if (amountBtc.fiatfield.activeFocus) {
            field = amountBtc.fiatfield
            last = limitFiat.visible ? limitFiat : null
        }
        if (!field)
            return
        var top = field.mapToItem(flick.contentItem, 0, 0).y - 16
        var bottom = field.mapToItem(flick.contentItem, 0, field.height).y + 32
        if (last)
            bottom = Math.max(bottom, last.mapToItem(flick.contentItem, 0, last.height).y)
        var y = flick.contentY
        if (bottom - top > flick.height || top < y)
            y = top
        else if (bottom > y + flick.height)
            y = bottom - flick.height
        flick.contentY = Math.max(0, Math.min(y, flick.contentHeight - flick.height))
    }
    // after the zone has stopped changing (main.qml animates it over 100 ms), as M3KeyboardFollower
    Timer {
        id: keepInView
        interval: 150
        onTriggered: dialog._keepInView()
    }
    Connections {
        target: app.keyboardFreeZone
        ignoreUnknownSignals: true  // (a zone without `held` — the scenes' stand-ins — has no heldChanged)
        function onStateChanged() { keepInView.restart() }
        function onHeldChanged() {
            if (app.keyboardFreeZone.held !== true && dialog._keepDeferred) {
                dialog._keepDeferred = false
                keepInView.restart()
            }
        }
    }
    Connections {
        target: message.field
        function onActiveFocusChanged() { if (message.field.activeFocus) keepInView.restart() }
    }
    Connections {
        target: amountBtc.btcfield
        function onActiveFocusChanged() { if (amountBtc.btcfield.activeFocus) keepInView.restart() }
    }
    // Platurum (BR-618, plan v2 N10): the badge's line appears under the field while typing: kept in view
    Connections {
        target: amountBtc
        function onBadgeRowShownChanged() { keepInView.restart() }
    }
    Connections {
        target: amountBtc.fiatfield
        function onActiveFocusChanged() { if (amountBtc.fiatfield.activeFocus) keepInView.restart() }
    }

    contentItem: Flickable {
        id: flick
        implicitHeight: form.implicitHeight
        contentHeight: form.implicitHeight
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds
        // Platurum (BR-413): its own rule (_keepInView), not M3KeyboardFollower's
        readonly property bool scrollsToFocusItself: true
        onHeightChanged: keepInView.restart()

        ColumnLayout {
            id: form
            width: flick.width
            spacing: m3.space16

            M3TextField {
                id: message
                Layout.fillWidth: true
                label: qsTranslate('ReceiveDetailsDialog', 'Message')
                // the placeholder of the classic field (the label of an outlined field takes the placeholder's place)
                supportingText: qsTranslate('ReceiveDetailsDialog', 'Description of payment request')
            }

            // the label 'Amount' of the classic form is the label of the field
            M3AmountField {
                id: amountBtc
                Layout.fillWidth: true
                // Platurum (BR-290, plan receive-parts v1 D5): «Max» = M, one tap (a plain button, not the on-chain
                // Switch: a request's amount is fixed when it is made, nothing to follow)
                trailing: [
                    M3Button {
                        objectName: 'receiveMax'
                        variant: 'text'
                        visible: dialog._limitShown && Daemon.currentWallet.lightningCanReceiveParts.satsInt > 0
                        width: Math.min(implicitWidth, form.width)
                        text: qsTranslate('InvoiceDialog', 'Max')
                        onClicked: dialog._putMax()
                    }
                ]
                belowShown: dialog._limitShown
                below: [
                    M3AmountLimit {
                        id: limitSat
                        objectName: 'amountLimitReceive'
                        text: dialog._limitText
                        warn: dialog._limitWarn
                        onchainAny: true
                        onClicked: dialog._explainLimit()
                    }
                ]
                fiatBelowShown: dialog._limitShown && dialog._limitFiat !== ''
                fiatBelow: [
                    M3AmountLimit {
                        id: limitFiat
                        objectName: 'amountLimitReceiveFiat'
                        text: dialog._limitFiat
                        warn: dialog._limitWarn
                        onchainAny: true
                        onClicked: dialog._explainLimit()
                    }
                ]
            }

            M3SelectRow {
                id: expires
                Layout.fillWidth: true
                leftPadding: 0
                rightPadding: 0
                headline: qsTranslate('ReceiveDetailsDialog', 'Expires after')
                model: dialog._expiryChoices
                currentValue: dialog.expiry
                onSelected: (value) => {
                    dialog.expiry = value
                    // RequestExpiryComboBox.qml:31-34: only a choice of the user, and not "Never"
                    if (value)
                        Config.requestExpiry = value
                }
            }
        }
    }

    // Platurum (BR-618, track amount-btc fix round 2, review B N3 — the coordinator's decision): a sat text that is no
    // amount («00015»: a leading zero before a digit) makes no request — the request would be one without an amount, for
    // ANY amount; an empty field still makes one
    buttons: [
        M3Button {
            variant: 'tonal'
            // (Platurum BR-273 F3: the channels take an amount equal to «Can receive» too, as the core; was `>`;
            // BR-290: up to M, «in parts up to ≈ M»)
            enabled: !amountBtc.textIsNoAmount && Daemon.currentWallet.isLightning
                && (dialog._channelsTake || Daemon.currentWallet.canGetZeroconfChannel)
            text: qsTranslate('ReceiveDetailsDialog', 'Lightning')
            iconName: 'bolt'
            onClicked: {
                if (dialog._channelsTake) {
                    // can receive on existing channel
                    dialog.isLightning = true
                    doAccept()
                } else if (Daemon.currentWallet.canGetZeroconfChannel && amountBtc.textAsSats.satsInt
                            >= Daemon.currentWallet.minChannelFunding.satsInt) {
                    // ask for confirmation of zeroconf channel to prevent fee surprise
                    var confirmdialog = app.messageDialog.createObject(dialog, {
                        title: qsTranslate('ReceiveDetailsDialog', 'Confirm just-in-time channel'),
                        text: [qsTranslate('ReceiveDetailsDialog', 'Receiving this payment will purchase a Lightning channel from your service provider.'),
                               qsTranslate('ReceiveDetailsDialog', 'Fees will be deducted from the payment.'),
                               qsTranslate('ReceiveDetailsDialog', 'Do you want to continue?')].join(' '),
                        yesno: true
                    })
                    confirmdialog.accepted.connect(function () {
                        dialog.isLightning = true
                        doAccept()
                    })
                    confirmdialog.open()
                } else {
                    // show error that amnt > 200k is necessary to get zeroconf channel
                    var confirmdialog = app.messageDialog.createObject(dialog, {
                        title: qsTranslate('ReceiveDetailsDialog', "Amount too low"),
                        text: [qsTranslate('ReceiveDetailsDialog', "You don't have channels with enough inbound liquidity to receive this payment."),
                               qsTranslate('ReceiveDetailsDialog', "Request at least %1 to open a channel just-in-time.").arg(
                                   Config.formatSats(Daemon.currentWallet.minChannelFunding.satsInt, true))].join(' ')
                    })
                    confirmdialog.open()
                }
                // can't get zeroconf channel and doesn't have enough inbound liquidity
            }
        },
        M3Button {
            variant: 'tonal'
            text: qsTranslate('ReceiveDetailsDialog', 'Onchain')
            iconName: 'link'
            enabled: !amountBtc.textIsNoAmount
            onClicked: { dialog.isLightning = false; doAccept() }
        }
    ]

    // RequestExpiryComboBox.qml:21-27
    Component.onCompleted: {
        _refreshLimit()
        for (let i = 0; i < _expiryChoices.length; i++) {
            if (_expiryChoices[i].value == Config.requestExpiry) {
                dialog.expiry = _expiryChoices[i].value
                break
            }
        }
    }
}
