import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

import "controls"

// Platurum (BR-676, track lnurl-pay-page, plan v2): the page that pays a Lightning address (`name@domain`) or an
// LNURL-pay link (`lnurl1…`, `lightning:`, LUD-17, a QR), opened by PaymentFlow (invoiceParser.onLnurlPayResolved), in
// the form of «Pay an offer» (OfferPayPage, BR-616). Everything is decided by its object, LnurlPay (qelnurlpay.py): what
// the service says, the amount it is asked for, «Pay» (canPay), the states, the one outcome, the service's reply after
// paying. Shown: the typed address («Recipient»), the service's host («Provider»), its description; the service's fixed
// amount read-only, or the amount field with its range and «Can send» under it; the comment, when the service allows
// one, with its limit. Above «Pay...», outside the scrolled part, why it is off or the amount that will be paid (M3PayNote,
// BR-680). While the payment runs the button gives way to the progress and «Requesting an invoice from the
// recipient…», then «Paying…»; the outcome, and after a payment the service's reply (BR-193), on this page. The page may
// be left: the payment goes on and its outcome comes once — here, or in the general dialog when the page is gone
// (LnurlPay.leave). The words of the offer page and of the former LNURL window keep their translation contexts.
M3Page {
    id: root
    noticeArea: flickable  // BR-715: the notice stands above the rows below it
    mainButton: payButton

    readonly property bool m3LnurlPayPage: true

    property QtObject flow  // PaymentFlow, set on creation
    property var pi         // the resolved PaymentIdentifier (an LNURL-pay request), set on creation

    title: qsTranslate('WalletMainView', 'Send')

    readonly property bool _running: lnurlPay.state === 'auth' || lnurlPay.state === 'requesting'
        || lnurlPay.state === 'paying'
    // Platurum: paid: nothing is left to do here (read by the wide window, desktop/DesktopShell.qml)
    readonly property bool finished: lnurlPay.paid
    // what the person typed, until it is sent: a comment, an amount other than the service's (its fixed one, or the smallest
    // one, which the field starts with)
    holdsInput: !_running && !lnurlPay.paid && (commentField.text !== ''
        || (!lnurlPay.hasFixedAmount && amountBtc.text !== '' && lnurlPay.amount.satsInt !== lnurlPay.minSat))

    LnurlPay {
        id: lnurlPay
        wallet: Daemon.currentWallet
        pi: root.pi
        amountIsNoAmount: amountBtc.textIsNoAmount
        comment: commentField.text
        onAuthRequired: (method, authMessage) => {
            app.handleAuthRequired(lnurlPay, method, authMessage)
        }
    }

    function close() {
        if (app.stack.currentItem === root)
            app.stack.pop()
    }

    // BR-656: is `key` (a payment hash) the invoice this page's press paid or tried? While this page is on top, the
    // wallet's «Payment succeeded» snackbar of that payment is not shown (NotificationPopup): the page's green outcome is
    // the notice
    function paysKey(key) {
        return lnurlPay.paysKey(key)
    }

    // the outcome (and after a payment the service's reply under it) is the last item of the content: when it arrives
    // its bottom is brought into view once, after the next frame, never under a press the keyboard zone holds (BR-427) —
    // as OfferPayPage
    property bool _statusScrollPending: false
    Connections {
        target: lnurlPay
        function onStateChanged() {
            root._statusScrollPending = lnurlPay.state === 'done'
            if (root._statusScrollPending)
                root._afterNextFrame()
        }
    }
    Connections {
        target: app.keyboardFreeZone || null
        ignoreUnknownSignals: true  // (a zone without `held` has no heldChanged)
        function onHeldChanged() {
            if (!root._held() && root._statusScrollPending)
                Qt.callLater(root._showStatus)
        }
    }
    function _held() {
        return !!app.keyboardFreeZone && app.keyboardFreeZone.held === true
    }
    function _afterNextFrame() {
        var win = root.Window.window
        if (!win) {
            Qt.callLater(_showStatus)
            return
        }
        var once = function() {
            win.frameSwapped.disconnect(once)
            Qt.callLater(root._showStatus)
        }
        win.frameSwapped.connect(once)
    }
    function _showStatus() {
        if (!_statusScrollPending || _held())
            return
        var last = replyBlock.visible && replyBlock.height > 0 ? replyBlock : status
        if (!last.visible || last.height <= 0)
            return
        var bottom = last.mapToItem(flickable.contentItem, 0, last.height).y
        if (bottom > flickable.contentHeight)
            return  // the content's height has not caught up with the outcome yet: again when it has
        _statusScrollPending = false
        var want = Math.min(bottom + m3.space16, flickable.contentHeight)
        if (want > flickable.contentY + flickable.height)
            flickable.contentY = Math.min(want - flickable.height,
                                          Math.max(0, flickable.contentHeight - flickable.height))
    }
    StackView.onActivated: {
        if (_statusScrollPending)
            _afterNextFrame()
    }

    // the page leaves the stack (back, «Cancel», «Hide», another page in its place): its payment goes on without it.
    // BR-682: told when the way out BEGINS (the stack has taken the page off its elements, the exit animation is still to run): a
    // failure during the animation goes to the general dialog. Deactivated but still an element: another page only covers
    // this one, which keeps its outcome. A page taken from under another one, or by clear(), gives `removed` alone
    function _onStack() {
        var view = root.StackView.view
        for (var i = 0; view && i < view.depth; i++)
            if (view.get(i) === root)
                return true
        return false
    }
    StackView.onDeactivating: if (!root._onStack()) lnurlPay.leave()
    StackView.onRemoved: lnurlPay.leave()
    Component.onDestruction: lnurlPay.leave()

    // BR-273: «Can send: N» under the amount (and «≈ N CZK» under the fiat amount while a rate is known) when the amount
    // is the person's to choose; a tap puts min(N, the maximum) into the field, read at the tap — tappable only when that
    // is at least the minimum. Every sat figure is a `real` (a QML `int` is 32 bits)
    readonly property real _minSat: lnurlPay.minSat
    readonly property real _maxSat: lnurlPay.maxSat
    readonly property bool _limitShown: Daemon.currentWallet !== null && Daemon.currentWallet.isLightning
        && !lnurlPay.hasFixedAmount
    property real _limitSat: 0
    property string _limitText
    property string _limitFiat
    readonly property real _limitPut: Math.min(_limitSat, _maxSat)
    readonly property bool _limitTappable: _limitPut > 0 && _limitPut >= _minSat && !root._running && !lnurlPay.paid
    function _refreshLimit() {
        if (!root._limitShown) {
            root._limitSat = 0
            root._limitText = ''
            root._limitFiat = ''
            return
        }
        var n = Daemon.currentWallet.lightningCanSend
        root._limitSat = n.satsInt
        root._limitText = qsTranslate('AmountLimit', 'Can send: %1').arg(m3.styledText(Config.formatSats(n.satsInt, true).replace(/ (?=\S+$)/, '\u00a0')))
        root._limitFiat = Daemon.fx.enabled && Daemon.fx.rateKnown
            ? '\u2248 ' + m3.styledText(Daemon.fx.fiatValue(n, false) + '\u00a0' + Daemon.fx.fiatCurrency) : ''
    }
    function _putLimit() {
        var v = Math.min(Daemon.currentWallet.lightningCanSend.satsInt, root._maxSat)
        if (v > 0 && v >= root._minSat && !root._running && !lnurlPay.paid)
            amountBtc.text = Config.formatSatsForEditing(v)
    }
    Connections {
        target: Daemon.currentWallet
        function onBalanceChanged() { root._refreshLimit() }
    }
    Connections {
        target: Config
        function onBaseUnitChanged() { root._refreshLimit() }
        function onThousandsSeparatorChanged() { root._refreshLimit() }
    }
    Connections {
        target: Daemon.fx
        function onEnabledUpdated() { root._refreshLimit() }
        function onQuotesUpdated() { root._refreshLimit() }
    }
    on_LimitShownChanged: _refreshLimit()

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
            onContentHeightChanged: if (root._statusScrollPending) root._afterNextFrame()  // the outcome brought in

            ColumnLayout {
                id: content
                readonly property int margin: m3.screenMargin(root.width)
                x: Math.max(margin, (flickable.width - width) / 2)
                y: m3.space16
                width: Math.min(m3.maxContentWidth, flickable.width - 2 * margin)
                spacing: m3.space16

                Rectangle {
                    Layout.alignment: Qt.AlignHCenter
                    implicitWidth: 56
                    implicitHeight: 56
                    radius: 28
                    color: m3.tertiaryContainer
                    M3Icon {
                        anchors.centerIn: parent
                        iconName: 'bolt'
                        color: m3.tertiaryContainerOn
                        mono: true
                    }
                }

                M3ListGroup {
                    Layout.fillWidth: true
                    color: m3.surfaceContainer
                    M3DetailRow {
                        objectName: 'lnurlRecipient'
                        visible: lnurlPay.recipient !== ''
                        label: qsTranslate('SendDialog', 'Recipient')
                        text: lnurlPay.recipient
                    }
                    // BR-585: the callback's host in ASCII, without userinfo or port
                    M3DetailRow {
                        objectName: 'lnurlProvider'
                        label: qsTranslate('LnurlPayRequestDialog', 'Provider')
                        text: lnurlPay.provider
                    }
                    M3DetailRow {
                        objectName: 'lnurlDescription'
                        visible: lnurlPay.description !== ''
                        label: qsTranslate('LnurlPayRequestDialog', 'Description')
                        text: lnurlPay.description
                    }
                }

                // the service's own amount: read-only
                M3ListGroup {
                    Layout.fillWidth: true
                    visible: lnurlPay.hasFixedAmount
                    color: m3.surfaceContainer
                    M3DetailRow {
                        objectName: 'lnurlAmount'
                        label: qsTranslate('InvoiceDialog', 'Amount to send')
                        textFormat: Text.StyledText   // the app's look of an amount (m3.satsMarkupLine)
                        text: lnurlPay.hasFixedAmount
                            ? m3.satsMarkupLine('', Config.formatSats(lnurlPay.fixedAmount), Config.baseUnit, '') : ''
                    }
                }

                // the range of an amount the person chooses
                M3InfoText {
                    id: rangeLine
                    objectName: 'lnurlRange'
                    Layout.fillWidth: true
                    compact: true
                    visible: !lnurlPay.hasFixedAmount
                    text: qsTranslate('LnurlPayRequestDialog', 'Amount must be between %1 and %2 %3').arg(Config.formatSats(lnurlPay.minSat)).arg(Config.formatSats(lnurlPay.maxSat)).arg(Config.baseUnit)
                }

                // the person's amount (in whole sat: the service is asked in sat; Python reads it: lnurlPay.amount)
                M3AmountField {
                    id: amountBtc
                    objectName: 'lnurlAmountField'
                    Layout.fillWidth: true
                    visible: !lnurlPay.hasFixedAmount
                    readOnly: root._running || lnurlPay.paid
                    // an amount another field's parse deleted comes as null: skipped (BR-392, BR-592)
                    onTextAsSatsChanged: {
                        if (textAsSats)
                            lnurlPay.amount = textAsSats
                    }
                    belowShown: root._limitShown
                    below: [
                        M3AmountLimit {
                            objectName: 'amountLimitSend'
                            text: root._limitText
                            enabled: root._limitTappable
                            onClicked: root._putLimit()
                        }
                    ]
                    fiatBelowShown: root._limitShown && root._limitFiat !== ''
                    fiatBelow: [
                        M3AmountLimit {
                            objectName: 'amountLimitSendFiat'
                            text: root._limitFiat
                            enabled: root._limitTappable
                            onClicked: root._putLimit()
                        }
                    ]
                }

                // the comment, when the service allows one (LUD-12), with its limit: counted as it is sent (Python)
                M3TextField {
                    id: commentField
                    objectName: 'lnurlComment'
                    Layout.fillWidth: true
                    visible: lnurlPay.commentAllowed > 0
                    readOnly: root._running || lnurlPay.paid
                    label: qsTranslate('LnurlPayRequestDialog', 'Message')
                    readonly property int _left: Math.max(0, lnurlPay.commentAllowed - lnurlPay.commentLength)
                    readonly property string _leftText: qsTranslate('LnurlPayRequestDialog', '%1 character remaining', '%1 characters remaining', commentField._left).arg(commentField._left)
                    // over the limit the same count in the error colour
                    supportingText: lnurlPay.commentValid ? _leftText : ''
                    errorText: lnurlPay.commentValid ? '' : _leftText
                }

                // the outcome of the payment (why «Pay» is off: the place above it, BR-680): a paid outcome is green with
                // its check (BR-655), as on the offer page
                M3InfoText {
                    id: status
                    objectName: 'lnurlStatus'
                    Layout.fillWidth: true
                    compact: true
                    visible: text !== ''
                    textFormat: Text.PlainText   // a failure may carry the service's own words: never markup
                    iconStyle: lnurlPay.state === 'done' && lnurlPay.paid
                        ? M3InfoText.IconStyle.Done
                        : M3InfoText.IconStyle.Info
                    text: lnurlPay.state === 'done' ? lnurlPay.outcomeText : ''
                }

                // BR-193: the reply of the service after the payment, under the outcome (never inside it)
                M3SuccessActionBlock {
                    id: replyBlock
                    objectName: 'lnurlReply'
                    Layout.fillWidth: true
                    reply: lnurlPay.paid ? lnurlPay.successAction : ({})
                    onHeightChanged: if (root._statusScrollPending) root._afterNextFrame()
                }
            }
        }

        // --- actions: below the content, above the keyboard (the page shrinks with the keyboard) ---
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: actions.implicitHeight + 2 * m3.space16
            color: m3.surface

            ColumnLayout {
                id: actions
                readonly property int margin: m3.screenMargin(root.width)
                x: Math.max(margin, (parent.width - width) / 2)
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(m3.maxContentWidth, parent.width - 2 * margin)
                spacing: m3.space8

                // BR-680: why «Pay...» is off — the first reason that holds, in the terms of LnurlPay.canPay —, else the
                // amount the press sends (the object's, in whole sat, never the field's text). While the payment runs the
                // amount stays: «Can send» falls by the very htlcs that carry it. (Config.baseUnit is read for the
                // digits to follow the unit.) A service's fixed amount below 1 sat: «0», «Pay...» off, no reason
                M3PayNote {
                    objectName: 'paySlot'
                    visible: !lnurlPay.paid
                    readonly property string _busyText: qsTranslate('OfferPayPage', 'A payment to this recipient is still in progress.')
                    readonly property string _overText: qsTranslate('OfferPayPage', 'This is more than you can send over Lightning right now.')
                    reserve: [lnurlPay.noLightningText, _busyText, _overText, commentField._leftText]
                        .concat(lnurlPay.hasFixedAmount ? [] : [rangeLine.text])
                    reason: root._running || lnurlPay.paid ? ''
                        : lnurlPay.noLightningText !== '' ? lnurlPay.noLightningText
                        : lnurlPay.busyElsewhere ? _busyText
                        : !lnurlPay.hasFixedAmount && !lnurlPay.amountValid ? rangeLine.text
                        : lnurlPay.overCanSend ? _overText
                        : !lnurlPay.commentValid ? commentField.errorText : ''
                    label: qsTranslate('InvoiceDialog', 'Amount to send')
                    amountText: Config.baseUnit !== ''
                        ? Config.formatSats(lnurlPay.hasFixedAmount ? lnurlPay.fixedAmount : lnurlPay.amount) : ''
                }
                // while the payment runs the button gives way to the progress
                RowLayout {
                    objectName: 'lnurlProgress'
                    Layout.fillWidth: true
                    Layout.preferredHeight: 56
                    visible: root._running
                    spacing: m3.space12
                    M3BusyIndicator {
                        Layout.preferredWidth: 24
                        Layout.preferredHeight: 24
                        running: parent.visible
                    }
                    M3Text {
                        objectName: 'lnurlProgressText'
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        role: 'bodyMedium'
                        text: lnurlPay.state === 'paying'
                            ? qsTranslate('OfferPayPage', 'Paying…')
                            : lnurlPay.state === 'requesting'
                                ? qsTranslate('OfferPayPage', 'Requesting an invoice from the recipient…') : ''
                    }
                }
                M3Button {
                    id: payButton
                    objectName: 'lnurlPay'
                    Layout.fillWidth: true
                    visible: !root._running
                    variant: 'filled'
                    size: 56
                    text: lnurlPay.paid ? qsTranslate('OfferPayPage', 'Done') : qsTranslate('InvoiceDialog', 'Pay...')
                    enabled: lnurlPay.paid || lnurlPay.canPay
                    onClicked: {
                        if (lnurlPay.paid) {
                            root.close()
                            return
                        }
                        lnurlPay.pay()
                    }
                }
                M3Button {
                    objectName: 'lnurlCancel'
                    Layout.fillWidth: true
                    variant: 'text'
                    visible: !lnurlPay.paid
                    // a payment in progress goes on when the page is left; before the authentication is answered nothing
                    // has started, and nothing does once the page is left: «Cancel»
                    text: root._running && lnurlPay.state !== 'auth' ? qsTranslate('OfferPayPage', 'Hide') : qsTranslate('ScanDialog', 'Cancel')
                    onClicked: root.close()
                }
            }
        }
    }

    Component.onCompleted: {
        if (!lnurlPay.hasFixedAmount)
            amountBtc.text = Config.formatSatsForEditing(lnurlPay.minSat)
        root._refreshLimit()
    }
}
