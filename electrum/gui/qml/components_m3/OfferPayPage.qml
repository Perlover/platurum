import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

import "controls"

// Platurum (BR-616, plan v2 Р4-Р8): the page that pays a BOLT12 offer (`lno1…`, `lightning:lno1…`, BIP21 `lno=`),
// opened by PaymentFlow (invoiceParser.onOfferResolved) for an offer the wallet can pay. Everything is decided by its
// object, OfferPay (qeofferpay.py): what the offer says, the total in msat, «Pay» (canPay), the states, the question
// about a direct connection, the one outcome. Shown: «Issued by», the description, «Valid until» (each when the offer
// has it; no node ids, no paths); the offer's amount read-only, or the amount field with «Can send» under it; the quantity
// and the total when the offer has a maximum quantity; an optional note to the recipient with its limit.
// Above «Pay...», outside the scrolled part, why it is off or the amount that will be paid (M3PayNote, BR-680). While the
// payment runs the button gives way to the progress and «Requesting an invoice from the recipient…», then «Paying…».
// The page may be left: the payment goes on and its outcome comes once — here, or in the general dialog when the page is
// gone (OfferPay.leave). No way to open a channel is offered anywhere (BR-605).
M3Page {
    id: root
    noticeArea: flickable  // BR-715: the notice stands above the rows below it
    mainButton: payButton

    readonly property bool m3OfferPayPage: true

    property QtObject flow  // PaymentFlow, set on creation
    property var pi         // the PaymentIdentifier of the offer, set on creation

    title: qsTr('Pay an offer')

    readonly property bool _wide: root.width >= 600
    readonly property bool _running: offerPay.state === 'auth' || offerPay.state === 'requesting'
        || offerPay.state === 'paying'
    // Platurum: paid: nothing is left to do here (read by the wide window, desktop/DesktopShell.qml)
    readonly property bool finished: offerPay.paid
    // what the person typed, until it is sent: a note, a quantity, an amount other than the one that came with the offer
    holdsInput: !_running && !offerPay.paid && (noteField.text !== '' || quantityField.text !== '1'
        || (!offerPay.hasFixedAmount && amountBtc.text !== '' && offerPay.amount.msatsInt !== offerPay.uriAmountSat * 1000))

    OfferPay {
        id: offerPay
        wallet: Daemon.currentWallet
        pi: root.pi
        amountIsNoAmount: amountBtc.textIsNoAmount
        quantityText: quantityField.text
        note: noteField.text
    }

    function close() {
        if (app.stack.currentItem === root)
            app.stack.pop()
    }

    // Platurum (BR-656, track pay-notice): is `key` (a payment hash) an invoice this page's press paid or tried? While
    // this page is on top, the wallet's «Payment succeeded» snackbar of that payment is not shown (NotificationPopup):
    // the page's own green outcome is the notice
    function paysKey(key) {
        return offerPay.paysKey(key)
    }

    // Platurum (track pay-notice, fix round 1, review F1): the outcome is the last item of the content, below the part
    // in view on a phone's page; when it arrives (paid or failed) its bottom is brought into view once, with the content's
    // margin under it, as InvoicePage brings in a service's reply: measured after the next frame, when the column has
    // placed it. Only the content moves; the buttons below it stay. Never under a press the keyboard zone holds (BR-427):
    // a run that falls inside the hold waits for its end
    property bool _statusScrollPending: false
    Connections {
        target: offerPay
        function onStateChanged() {
            root._statusScrollPending = offerPay.state === 'done'
            if (root._statusScrollPending)
                root._afterNextFrame()
        }
    }
    Connections {
        target: app.keyboardFreeZone || null
        ignoreUnknownSignals: true  // (a zone without `held` has no heldChanged)
        function onHeldChanged() {
            // (the column placed the outcome long ago: a hold's end alone draws no frame to wait for)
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
            return  // (held: again when the hold ends)
        if (!status.visible || status.height <= 0)
            return
        var bottom = status.mapToItem(flickable.contentItem, 0, status.height).y
        if (bottom > flickable.contentHeight)
            return  // the content's height has not caught up with the outcome yet: again when it has
        _statusScrollPending = false
        var want = Math.min(bottom + m3.space16, flickable.contentHeight)
        if (want > flickable.contentY + flickable.height)
            flickable.contentY = Math.min(want - flickable.height,
                                          Math.max(0, flickable.contentHeight - flickable.height))
    }
    // (fix round 2, review N1) an outcome that came while another page covered this one (the stack hides it: nothing to
    // measure) is brought into view when the page is back on top, before anything can be typed on it — never later,
    // when the content grows under the person's typing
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
    StackView.onDeactivating: if (!root._onStack()) offerPay.leave()
    StackView.onRemoved: offerPay.leave()
    Component.onDestruction: offerPay.leave()

    // «Can send» under the amount field of an offer without an amount (as LnurlPayDialog, BR-273)
    property string _limitText
    property real _limitSat: 0
    function _refreshLimit() {
        if (offerPay.hasFixedAmount || !Daemon.currentWallet || !Daemon.currentWallet.isLightning) {
            root._limitText = ''
            return
        }
        var n = Daemon.currentWallet.lightningCanSend
        root._limitSat = n.satsInt
        root._limitText = qsTranslate('AmountLimit', 'Can send: %1').arg(m3.styledText(Config.formatSats(n.satsInt, true).replace(/ (?=\S+$)/, '\u00a0')))
    }
    function _putLimit() {
        if (root._limitSat > 0 && !root._running && !offerPay.paid)   // (fix round 1) a paid page's field stays
            amountBtc.text = Config.formatSatsForEditing(root._limitSat)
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

    // the question about a direct connection (plan v2 Р8): Cancel is the default (back, a tap outside); it closes by
    // itself when the invoice arrives first (offerPay.asking goes false)
    property var _question: null
    Connections {
        target: offerPay
        function onAskingChanged() {
            if (offerPay.asking && root._question === null) {
                root._question = questionComponent.createObject(app)
                root._question.open()
            } else if (!offerPay.asking && root._question !== null) {
                var q = root._question
                root._question = null
                q.answered = true  // withdrawn: no answer
                q.close()
            }
        }
    }
    Component {
        id: questionComponent
        M3Dialog {
            id: question
            objectName: 'directConnectionQuestion'
            property bool answered: false
            title: qsTr('Connect to the recipient directly?')
            iconName: 'warning'
            onClosed: {
                if (!answered) {
                    answered = true
                    offerPay.answerConsent(false)
                }
                if (root._question === question)
                    root._question = null
                destroy()
            }
            contentItem: M3Text {
                wrapMode: Text.Wrap
                text: qsTr('Their node will see your IP address.')
            }
            buttons: [
                M3Button {
                    objectName: 'questionConnect'
                    variant: 'text'
                    text: qsTr('Connect')
                    onClicked: {
                        question.answered = true
                        offerPay.answerConsent(true)
                        question.close()
                    }
                },
                M3Button {
                    objectName: 'questionCancel'
                    variant: 'filled'
                    text: qsTranslate('ScanDialog', 'Cancel')
                    onClicked: {
                        question.answered = true
                        offerPay.answerConsent(false)
                        question.close()
                    }
                }
            ]
        }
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
                    visible: offerPay.issuer !== '' || offerPay.description !== '' || offerPay.expiry > 0
                    color: m3.surfaceContainer
                    M3DetailRow {
                        objectName: 'offerIssuer'
                        visible: offerPay.issuer !== ''
                        label: qsTr('Issued by')
                        text: offerPay.issuer
                    }
                    M3DetailRow {
                        objectName: 'offerDescription'
                        visible: offerPay.description !== ''
                        label: qsTranslate('LnurlPayRequestDialog', 'Description')
                        text: offerPay.description
                    }
                    M3DetailRow {
                        objectName: 'offerValidUntil'
                        visible: offerPay.expiry > 0
                        label: qsTr('Valid until')
                        text: offerPay.expiry > 0
                            ? Qt.formatDateTime(new Date(offerPay.expiry * 1000), 'yyyy-MM-dd HH:mm') : ''
                    }
                }

                // the offer's own amount: read-only
                M3ListGroup {
                    Layout.fillWidth: true
                    visible: offerPay.hasFixedAmount
                    color: m3.surfaceContainer
                    M3DetailRow {
                        objectName: 'offerAmount'
                        // (fix round 1, review A8) with a quantity it is the price of one item; «Total» is what is sent
                        label: offerPay.quantityShown ? qsTr('Price per item') : qsTranslate('InvoiceDialog', 'Amount to send')
                        textFormat: Text.StyledText   // the app's look of an amount (m3.satsMarkupLine)
                        text: offerPay.hasFixedAmount
                            ? m3.satsMarkupLine('', Config.formatMilliSats(offerPay.fixedAmount), Config.baseUnit, '') : ''
                    }
                }

                // an offer without an amount: the person's amount (in msat, Python reads it: offerPay.amount)
                M3AmountField {
                    id: amountBtc
                    objectName: 'offerAmountField'
                    Layout.fillWidth: true
                    visible: !offerPay.hasFixedAmount
                    readOnly: root._running || offerPay.paid
                    msatPrecision: true
                    // an amount another field's parse deleted comes as null: skipped (BR-392)
                    onTextAsSatsChanged: {
                        if (textAsSats)
                            offerPay.amount = textAsSats
                    }
                    belowShown: !offerPay.hasFixedAmount && root._limitText !== ''
                    below: [
                        M3AmountLimit {
                            objectName: 'amountLimitSend'
                            text: root._limitText
                            enabled: root._limitSat > 0 && !root._running && !offerPay.paid
                            onClicked: root._putLimit()
                        }
                    ]
                }

                // the quantity, when the offer has a maximum (0: no upper bound)
                M3TextField {
                    id: quantityField
                    objectName: 'offerQuantity'
                    Layout.fillWidth: true
                    visible: offerPay.quantityShown
                    readOnly: root._running || offerPay.paid
                    label: qsTr('Quantity')
                    text: '1'
                    inputMethodHints: Qt.ImhDigitsOnly
                    validator: RegularExpressionValidator { regularExpression: /[0-9]{0,9}/ }
                    supportingText: offerPay.quantityMax > 0 ? qsTr('At most %1').arg(offerPay.quantityMax) : ''
                    errorText: offerPay.quantityValid ? '' : qsTr('This quantity is not allowed.')
                }

                M3ListGroup {
                    Layout.fillWidth: true
                    visible: offerPay.quantityShown
                    color: m3.surfaceContainer
                    M3DetailRow {
                        objectName: 'offerTotal'
                        label: qsTr('Total')
                        textFormat: Text.StyledText   // the app's look of an amount (m3.satsMarkupLine)
                        text: offerPay.totalKnown
                            ? m3.satsMarkupLine('', Config.formatMilliSats(offerPay.total), Config.baseUnit, '') : '—'
                    }
                }

                // a note to the recipient (optional; the recipient sees it)
                M3TextField {
                    id: noteField
                    objectName: 'offerNote'
                    Layout.fillWidth: true
                    readOnly: root._running || offerPay.paid
                    label: qsTr('Note to the recipient (optional)')
                    // (fix round 1, review A5) the characters of the note that is sent (without the spaces around it)
                    supportingText: qsTr('%1 of %2 characters').arg(offerPay.noteLength).arg(offerPay.noteMax)
                    errorText: offerPay.noteValid ? '' : qsTr('At most %1 characters, without control characters.').arg(offerPay.noteMax)
                }

                // the outcome (why «Pay» is off: the place above it, BR-680). BR-655 (track pay-notice): a paid outcome is
                // green with its check (tone success), as the status of a paid invoice's page; a failure is unchanged
                M3InfoText {
                    id: status
                    objectName: 'offerStatus'
                    Layout.fillWidth: true
                    compact: true
                    visible: text !== ''
                    textFormat: Text.PlainText   // BR-681: a failure's words are never markup
                    iconStyle: offerPay.state === 'done' && offerPay.paid
                        ? M3InfoText.IconStyle.Done
                        : M3InfoText.IconStyle.Info
                    text: offerPay.state === 'done' ? offerPay.outcomeText : ''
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

                // BR-680: why «Pay...» is off — the first reason that holds, in the terms of OfferPay.canPay —, else the
                // amount the press sends: the total (the object's, in msat, never the field's text). While the payment runs
                // the amount stays: «Can send» falls by the very htlcs that carry it. (Config.baseUnit is read for the
                // digits to follow the unit.) A wallet without Lightning — another wallet loaded under the page — first,
                // as on the LNURL page
                M3PayNote {
                    objectName: 'paySlot'
                    visible: !offerPay.paid
                    readonly property string _busyText: qsTr('A payment to this recipient is still in progress.')
                    readonly property string _overText: qsTr('This is more than you can send over Lightning right now.')
                    readonly property string _quantityText: qsTr('This quantity is not allowed.')
                    readonly property string _noteText: qsTr('At most %1 characters, without control characters.').arg(offerPay.noteMax)
                    label: offerPay.quantityShown ? qsTr('Total') : qsTranslate('InvoiceDialog', 'Amount to send')
                    amountText: Config.baseUnit !== '' ? Config.formatMilliSats(offerPay.total) : ''
                    reserve: [offerPay.noLightningText, _busyText, _overText, _noteText]
                        .concat(offerPay.quantityShown ? [_quantityText] : [])
                        .concat(offerPay.hasFixedAmount ? [] : [offerPay.enterAmountText])
                    reason: root._running || offerPay.paid ? ''
                        : offerPay.noLightningText !== '' ? offerPay.noLightningText
                        : offerPay.busyElsewhere ? _busyText
                        : !offerPay.quantityValid ? _quantityText
                        : !offerPay.totalKnown ? offerPay.enterAmountText
                        : offerPay.overCanSend ? _overText
                        : !offerPay.noteValid ? _noteText : ''
                }
                // while the payment runs the button gives way to the progress (plan v2 Р5)
                RowLayout {
                    objectName: 'offerProgress'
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
                        objectName: 'offerProgressText'
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        role: 'bodyMedium'
                        text: offerPay.state === 'paying'
                            ? qsTr('Paying…')
                            : offerPay.state === 'requesting' ? qsTr('Requesting an invoice from the recipient…') : ''
                    }
                }
                M3Button {
                    id: payButton
                    objectName: 'offerPay'
                    Layout.fillWidth: true
                    visible: !root._running
                    variant: 'filled'
                    size: 56
                    text: offerPay.paid ? qsTr('Done') : qsTranslate('InvoiceDialog', 'Pay...')
                    enabled: offerPay.paid || offerPay.canPay
                    onClicked: {
                        if (offerPay.paid) {
                            root.close()
                            return
                        }
                        offerPay.pay()
                    }
                }
                M3Button {
                    objectName: 'offerCancel'
                    Layout.fillWidth: true
                    variant: 'text'
                    visible: !offerPay.paid
                    // a payment in progress goes on when the page is left; before the authentication is answered nothing
                    // has started, and nothing does once the page is left: «Cancel»
                    text: root._running && offerPay.state !== 'auth' ? qsTr('Hide') : qsTranslate('ScanDialog', 'Cancel')
                    onClicked: root.close()
                }
            }
        }
    }

    Component.onCompleted: {
        if (offerPay.uriAmountSat > 0)
            amountBtc.text = Config.formatSatsForEditing(offerPay.uriAmountSat)
        root._refreshLimit()
    }
}
