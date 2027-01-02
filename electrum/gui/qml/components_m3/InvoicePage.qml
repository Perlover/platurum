import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

import "controls"

// "Pay invoice" of the Material 3 GUI (replaces the classic InvoiceDialog, see PaymentFlow).
// repeats: components/InvoiceDialog.qml:13-27, 56-71, 75-461, 465-545 @ 4f36c4489 (contract, status, address,
// description, amount and its editing with Max and fiat, technical properties, Save / Pay..., onCompleted,
// fiat updates). Only the look differs; the logic and its conditions are those of the classic. Platurum (BR-665, track
// send-outcome plan v2 D5): no «Payment sent.» on broadcast success — the payment window shows the outcome and
// PaymentFlow.payOnchain takes this page off the stack when its tx was broadcast. BR-669 (plan v2 D8): the amount screen of
// an on-chain payment has the optional label of the transaction (labelFieldShown, takeLabel()); BR-673: «Save» keeps it
// with the invoice (saveInvoiceWithLabel), and the saved invoice opened again shows it (_savedLabelShown).
// Contract = the contract of InvoiceDialog used by PaymentFlow and Invoices.qml: invoice, payImmediately,
// broadcastTxid, doPay, invoiceAmountChanged, close() (takes this page off the stack; under another page it leaves when it is reached);
// plus `flow` (PaymentFlow, set on creation: the page is loaded by URL, PaymentFlow.doPay() pays).
// Strings carried over from InvoiceDialog.qml keep its translation context (qsTranslate('InvoiceDialog', ...)).
M3Page {
    id: root
    noticeArea: flickable  // BR-715: the notice stands above the rows below it
    mainButton: payButton

    readonly property bool m3InvoicePage: true

    property QtObject flow  // PaymentFlow, set on creation
    property var invoice  // type Invoice; this page's own (BR-822, PaymentFlow._showInvoice): it never holds another one
    property bool payImmediately: false
    property string broadcastTxid

    // Platurum (BR-669, plan v2 D8): the label field is shown on the amount screen of an on-chain invoice; what it holds
    // goes into the payment window's field (PaymentFlow.payOnchain); the word the keyboard is still composing is
    // committed first, as ConfirmTxDialog.takeLabel() does
    readonly property bool labelFieldShown: labelField.visible
    // Platurum (BR-673, track label-saved plan v2 D4): a saved invoice opened with its amount (no amount editing) shows
    // the field when «Save» kept a label with it and the invoice can still be paid (not paid, not under way, not shown
    // as expired)
    readonly property bool _savedLabelShown: invoice.isSaved === true && (invoice.bip21Label || '') !== ''
        && !root._paid && !root._shownInProgress && invoice.shownExpired !== true
    function takeLabel() {
        Qt.inputMethod.commit()
        return labelField.text
    }

    signal doPay
    signal invoiceAmountChanged

    // the handlers of the classic InvoiceDialog factory (WalletMainView.qml:508-536, 540-545 @ 4f36c4489);
    // the payment itself is PaymentFlow.doPay(), shared with the classic InvoiceDialog
    onDoPay: flow.doPay(root, invoice)

    // Platurum (BR-822, track second-link plan v2 D6): the payment window of this page — «Pay on-chain instead?», then
    // «Confirm Payment» —, set by PaymentFlow before it opens; null once it is destroyed. While it is visible the page is
    // not replaced (paymentUnderway): the window pays, shows and stores this page's invoice
    property var paymentWindow: null

    // a wallet that does not send by itself (a co-signer, watch-only): the page leaves when its transaction was saved.
    // Platurum (BR-822, plan v2 D5, edit E1): only the page of THAT transaction — the one its own window made, or one that
    // pays exactly what the page's invoice asks (a second page of the same invoice); a later link's page stays
    Connections {
        target: Daemon.currentWallet
        function onSaveTxSuccess(txid) {
            var made = root.paymentWindow && root.paymentWindow.finalizer ? root.paymentWindow.finalizer.finalizedTxid : ''
            if ((made && made === txid) || root.invoice.paidBy(txid))
                root.close()
        }
    }

    // Platurum (BR-847): this page holds a TYPED amount, and ANOTHER page starts a payment to the same address (the same link
    // opened again over a page that covered this one). While that payment is being sent «Pay...» is off here; refused — it is
    // on again, the amount intact; sent — this page leaves as the one that paid does (close()). It follows the payments
    // started while it is there, each by its own finalizer (two can be on their way): a page opened later is a new payment,
    // and no older one of the address counts
    property int _sendingElsewhere: 0
    on_SendingElsewhereChanged: invoice.setSendingElsewhere(_sendingElsewhere > 0)
    Connections {
        target: root.flow
        ignoreUnknownSignals: true
        function onPaymentStarted(page, address, finalizer) {
            if (page !== root && root.invoice.typedFor(address))
                otherPayment.createObject(root, { target: finalizer })
        }
    }
    Component {
        id: otherPayment
        Connections {
            property bool underway: false
            function onSendStateChanged() {
                var now = target.sendState === 'sending' || target.sendState === 'sent'
                if (now !== underway) {
                    underway = now
                    root._sendingElsewhere += now ? 1 : -1
                }
            }
            function onSendSucceeded(txid) { root.close() }
        }
    }

    title: invoice.invoiceType == Invoice.OnchainInvoice
        ? qsTranslate('InvoiceDialog', 'On-chain Invoice')
        : qsTranslate('InvoiceDialog', 'Lightning Invoice')

    property bool _canMax: invoice.invoiceType == Invoice.OnchainInvoice

    property var _invoice_amount: invoice.amount  // type: Amount

    readonly property bool _isLightning: invoice.invoiceType == Invoice.LightningInvoice
    readonly property bool _inProgress: invoice.status == Invoice.Inflight
        || invoice.status == Invoice.Routing
        || invoice.status == Invoice.Unconfirmed
    // Platurum (BR-885): an on-chain payment being sent, or accepted and not heard of yet, too: for all the page shows and
    // offers. Not for paymentUnderway(): what a later link does with the page does not depend on it
    readonly property bool _shownInProgress: _inProgress
        || invoice.status == Invoice.Broadcasting
        || invoice.status == Invoice.Broadcast
    readonly property bool _paid: invoice.status == Invoice.Paid
    // the amount is shown as a figure only when it is a real amount (InvoiceDialog.qml:166-214)
    readonly property bool _amountValid: !_invoice_amount.isMax && !_invoice_amount.isEmpty
    property bool _editmode: false
    // Platurum (BR-273, plan amounts-tile D7, check E3, N6): a Lightning invoice without amount — «⚡ Can send: N sat»
    // under the amount being entered (and «≈ N CZK» under the fiat amount while a rate is known); a tap puts N, read from
    // the wallet at the tap, into the field. Never on an on-chain invoice (its edit mode is entered too) nor without
    // Lightning; disabled with the editor (expired), at N = 0, while paying and when paid. The old «Can send» row is hidden
    // while this line is shown. N is the invoice's «Can send» (QEInvoice.lightningCanSend: the wallet's, the total of
    // that window — or, for an invoice that cannot be split, what one channel can send: BR-286, plan invoice-can-send v2
    // D3); the texts are calls, refreshed on the events that change them. N is a `real` (a QML `int` is 32 bits: above
    // 21.47483647 BTC it wraps; review 1, F2)
    readonly property bool _limitShown: _editmode && _isLightning && Daemon.currentWallet !== null
        && Daemon.currentWallet.isLightning
    property real _limitSat: 0
    property string _limitText
    property string _limitFiat
    readonly property bool _limitTappable: _limitSat > 0 && !_shownInProgress && !_paid && !_amountTaken
    // Platurum (BR-389, plan invoice-retry-amount v2 D1-D3): a Lightning invoice opened here without an amount holds
    // one now — the core saved the amount of an attempt (QEWallet.pay_lightning_invoice), or Save / the on-chain
    // fallback saved it. A retry pays THAT amount (payLightningInvoice passes none once the invoice has one), so the
    // page takes no other amount from then on and the field shows it. `_invoice_amount` is refreshed in place by the
    // invoice's amount getter (update_status on every status, payment or channel event and every change of the entered
    // amount)
    readonly property bool _amountTaken: _editmode && _isLightning && !_invoice_amount.isEmpty
    // Platurum (BR-392, plan lnurl-amount v2 D1): the invoice this page was opened for — its type, and for a Lightning
    // invoice its key (the payment hash: the same after a save) — taken once, at the page's completion or its field's
    // first amount, whichever comes first. The shared parser can hold another identifier later (an LNURL-pay request,
    // the invoice its service returned): the field's amount is not this page's to give then. An on-chain page is judged
    // by the type only (an on-chain key is not set by the parser and changes when the invoice is saved), so two on-chain
    // identifiers in a row on one object are not told apart (as before this check). BR-822: PaymentFlow gives every page an
    // object of its own now, so this holds by itself; the check stays for whoever gives a page a shared one
    property bool _ownTaken: false
    property int _ownType: -1
    property string _ownKey: ''
    // while an LNURL request waits, the TYPE guards a Lightning page: clear(), setValidLNURLPayRequest keep the key
    function _isOwnInvoice() {
        if (!root._ownTaken) {
            root._ownType = invoice.invoiceType
            root._ownKey = invoice.key ? invoice.key : ''
            root._ownTaken = true
        }
        return invoice.invoiceType == root._ownType
            && (root._ownType != Invoice.LightningInvoice || (invoice.key ? invoice.key : '') === root._ownKey)
    }
    // deferred: it can turn inside the field's own text handler (the entered amount's change → update_status)
    on_AmountTakenChanged: if (_amountTaken) Qt.callLater(_showTakenAmount)
    // the field shows the amount the invoice now holds, and the amount every check reads (canPay, «Pay on-chain
    // instead?», its payment, the «Why?» sheet: the entered amount, else the invoice's) is that one
    function _showTakenAmount() {
        if (!root._amountTaken)
            return
        amountBtc.text = Config.formatMilliSats(invoice.amount, false)
        invoice.amountOverride.copyFrom(invoice.amount)
    }
    function _refreshLimit() {
        if (!root._limitShown) {
            root._limitSat = 0
            root._limitText = ''
            root._limitFiat = ''
            return
        }
        var n = invoice.lightningCanSend
        root._limitSat = n.satsInt
        root._limitText = qsTranslate('AmountLimit', 'Can send: %1').arg(m3.styledText(Config.formatSats(n.satsInt, true).replace(/ (?=\S+$)/, '\u00a0')))
        root._limitFiat = Daemon.fx.enabled && Daemon.fx.rateKnown
            ? '\u2248 ' + m3.styledText(Daemon.fx.fiatValue(n, false) + '\u00a0' + Daemon.fx.fiatCurrency) : ''
    }
    function _putLimit() {
        if (!root._limitShown || root._shownInProgress || root._paid || root._amountTaken)
            return
        var v = invoice.lightningCanSend.satsInt
        if (v > 0)
            amountBtc.text = Config.formatSatsForEditing(v)
    }
    on_LimitShownChanged: _refreshLimit()
    Connections {
        target: Config
        function onBaseUnitChanged() { root._refreshLimit() }
        function onThousandsSeparatorChanged() { root._refreshLimit() }
    }
    Connections {
        target: Daemon.fx
        function onEnabledUpdated() { root._refreshLimit() }
    }
    readonly property bool _wide: root.width >= 600
    // Platurum (BR-68): the lines an address may take above 100 %: more than any address needs (x4, 360 dp)
    readonly property int _addressMaxLines: 100
    // LN_EXPIRY_NEVER of invoices.py (100 years)
    readonly property real _lnExpiryNever: 100 * 365 * 24 * 60 * 60

    // takes only this page off the stack: at once when it is on top; under another page it leaves when it is reached again
    // (BR-822, fix round 1: its payment was sent or saved — it never offers its invoice once more, also while the server
    // has not told the wallet of the transaction yet)
    function close() {
        if (app.stack.currentItem === root)
            app.stack.pop()
        else
            root.superseded = true
    }

    // A payment started from this page may still report to it: a dialog is open over the page (confirmation,
    // "Pay on-chain instead?", authentication; `paymentWindow`: also while it is still opening), its transaction is
    // being broadcast, or a Lightning payment is in flight. PaymentFlow then does not replace this page by a link to
    // another invoice (it pushes the new page and sets `superseded`). Accepted (review B-3): a page that is only «in
    // progress», with no window open, is covered too, so the way back from the new page shows it empty for a moment.
    function paymentUnderway() {
        return (paymentWindow !== null && paymentWindow.visible)
            || app.activeDialogs.length > 0 || broadcastTxid !== '' || _inProgress
    }

    // set by PaymentFlow when the page of a later link was pushed over this one, whose payment is under way: that page
    // took its place; and by close() when the page was paid under another page. It shows nothing and leaves the stack when
    // the user comes back to it
    property bool superseded: false
    StackView.onActivated: {
        if (superseded)
            Qt.callLater(root.close)
    }
    // Platurum (BR-822, plan v2 D10): the sheet «Why?» of this page's invoice does not stay over the page that covers or
    // replaces this one (it tells to close it and tap «Pay...»)
    StackView.onDeactivating: {
        if (app._explainSheet && app._explainSheet.invoice === root.invoice)
            app._explainSheet.closeNow()
    }
    // Platurum (BR-822, fix round 1): the page left the stack — Back while its payment window is still opening (it is not in
    // app.activeDialogs yet, so main.qml's goBack takes the page), or a new root: the window goes with it as long as nothing
    // was sent: the invoice goes with the page, and the window would pay what nobody stores. The finalizer says it
    // (QETxFinalizer.sendState: '' before the sending and again after «No»; 'sending' from the question «Sign and send?» on,
    // then 'failed' or 'sent'): such a window stays and tells the outcome — also when this page leaves because the
    // transaction was sent. Not `broadcastTxid`: it is empty for a wallet whose txid is known only when signed (p2pkh)
    // and stays set after «No». «Pay on-chain instead?» has no finalizer; a wallet that does not send has no state
    StackView.onRemoved: {
        var finalizer = paymentWindow ? paymentWindow.finalizer : null
        if (paymentWindow && paymentWindow.visible && !(finalizer && finalizer.sendState))
            paymentWindow.doClose()
    }

    // Platurum (BR-193, design lnurl-success v2 §4, plan D8): when the invoice becomes paid while this page is shown, the
    // reply block is brought into view once (its bottom above the bottom of the content area), when it has its size
    property bool _replyScrollPending: false
    on_PaidChanged: {
        if (_paid) {
            _replyScrollPending = true
            _afterNextFrame()
        }
    }
    // the column places the block at its next polish: measured after the next frame is out
    function _afterNextFrame() {
        var win = root.Window.window
        if (!win) {
            Qt.callLater(_showReply)
            return
        }
        var once = function() {
            win.frameSwapped.disconnect(once)
            Qt.callLater(root._showReply)
        }
        win.frameSwapped.connect(once)
    }
    function _showReply() {
        if (!_replyScrollPending || !replyBlock.visible || replyBlock.height <= 0)
            return
        var blockBottom = replyBlock.mapToItem(flickable.contentItem, 0, replyBlock.height).y
        if (blockBottom > flickable.contentHeight)
            return  // the content's height has not caught up with the block yet: again when it has
        _replyScrollPending = false
        var bottom = Math.min(blockBottom + m3.space16, flickable.contentHeight)
        if (bottom > flickable.contentY + flickable.height)
            flickable.contentY = Math.min(bottom - flickable.height,
                                          Math.max(0, flickable.contentHeight - flickable.height))
    }

    function share(title, text) {
        var dialog = app.genericShareDialog.createObject(app, { title: title, text: text })
        dialog.open()
    }

    // InvoiceDialog.qml:475-479 and 493-497
    function _takeEnteredAmount() {
        if (invoice.amount.isEmpty) {
            // Platurum (BR-618): the text of the amount in the base unit (the sats of a text read as bitcoins)
            invoice.amountOverride = Config.unitsToSats(amountBtc.amountText)
            if (amountMax.checked)
                invoice.amountOverride.isMax = true
        }
    }

    // Platurum (BR-363, plan fiat-show v2 D1): Python's figure or '' (the line stays, empty), never «No data»; the rate
    // is read again after the figure (a quote that died between the two reads gives '')
    function setFiatValue() {
        var v = Daemon.fx.enabled && Daemon.fx.rateKnown ? Daemon.fx.fiatValue(invoice.amount, false) : ''
        fiatValue.value = Daemon.fx.rateKnown ? v : ''
    }

    // status card: colors and icon by the status, as the icon styles of InvoiceDialog.qml:57-71. Platurum (BR-450): an
    // invoice shown as expired (the status Expired, or a failed one past its expiry time: invoice.shownExpired) is 'error'
    readonly property string _statusStyle: invoice.shownExpired
        ? 'error'
        : invoice.status == Invoice.Failed || invoice.status == Invoice.Unknown
            ? 'warn'
            : _shownInProgress
                ? 'progress'
                : _paid
                    ? 'done'
                    : invoice.status == Invoice.Unpaid && invoice.expiration > 0
                        ? invoice.canPay
                            ? 'pending'
                            : invoice.userinfoStatus == Invoice.Warning
                                ? 'warn'
                                : 'error'
                        : 'info'

    ColumnLayout {
        anchors.fill: parent
        spacing: 0
        visible: !root.superseded

        Flickable {
            id: flickable
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentHeight: content.implicitHeight + 2 * m3.space16
            interactive: height < contentHeight
            boundsBehavior: Flickable.StopAtBounds
            onContentHeightChanged: if (root._replyScrollPending) root._afterNextFrame()  // BR-193

            ColumnLayout {
                id: content
                readonly property int margin: m3.screenMargin(root.width)
                x: Math.max(margin, (flickable.width - width) / 2)
                y: m3.space16
                width: Math.min(m3.maxContentWidth, flickable.width - 2 * margin)
                spacing: m3.space16

                // --- hero: kind, amount, fiat, description ---
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: m3.space8

                    Rectangle {
                        Layout.alignment: Qt.AlignHCenter
                        implicitWidth: 56
                        implicitHeight: 56
                        radius: 28
                        color: root._isLightning ? m3.tertiaryContainer : m3.primaryContainer
                        M3Icon {
                            anchors.centerIn: parent
                            iconName: root._isLightning
                                ? 'bolt'
                                : 'north_east'
                            color: root._isLightning ? m3.tertiaryContainerOn : m3.primaryContainerOn
                            // on the coloured circle: one colour
                            mono: true
                        }
                    }

                    M3Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        // with a large text size the label wraps instead of running past both edges (as ConfirmTxDialog)
                        wrapMode: Text.Wrap
                        role: 'labelLarge'
                        color: m3.surfaceVariantOn
                        text: qsTranslate('InvoiceDialog', 'Amount to send')
                    }

                    // amount as text (not editing)
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: !root._editmode
                        spacing: 0

                        M3Text {
                            Layout.fillWidth: true
                            visible: root._invoice_amount.isMax
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.Wrap
                            role: 'headlineSmall'
                            text: qsTranslate('InvoiceDialog', 'All on-chain funds')
                        }
                        M3Text {
                            Layout.fillWidth: true
                            visible: root._invoice_amount.isEmpty
                            horizontalAlignment: Text.AlignHCenter
                            role: 'headlineSmall'
                            color: m3.surfaceVariantOn
                            text: qsTranslate('InvoiceDialog', 'not specified')
                        }
                        Item {
                            Layout.fillWidth: true
                            implicitHeight: amountRow.visible ? amountRow.implicitHeight : amountLines.implicitHeight
                            visible: root._amountValid

                            Row {
                                id: amountRow
                                anchors.horizontalCenter: parent.horizontalCenter
                                visible: oneLine
                                spacing: m3.space8
                                // Platurum (BR-535, the rule of BR-138): mirrored (Arabic, Persian) the pair still
                                // reads "digits, then unit" ("20 000 sat"): the row is not mirrored, it stays centred
                                LayoutMirroring.enabled: false
                                LayoutMirroring.childrenInherit: true

                                readonly property string amountText: root._isLightning
                                    ? Config.formatMilliSats(root.invoice.amount, false)
                                    : Config.formatSats(root.invoice.amount, false)
                                readonly property int heroSize: m3.textStyle('amountHero').size
                                // the lower limit: titleLarge at 100 % (never smaller than the app at 100 % shows it)
                                readonly property int minSize: Math.min(heroSize, m3.typeScale['titleLarge'].size)
                                // above 100 % the digits keep their size at 100 % while the unit can go below or the
                                // digits can wrap between groups instead (amountLines); at 100 % the lower limit
                                readonly property int preferredSize: m3.textScale > 1
                                    ? Math.min(heroSize, m3.typeScale['amountHero'].size) : minSize
                                // beside the unit the digits are not smaller than the unit either
                                readonly property int besideSize: Math.min(heroSize,
                                    Math.max(preferredSize, m3.textStyle('titleLarge').size))
                                // the amount fits beside its unit at besideSize (else amountLines below shows it)
                                // the whole bitcoins bold, the other digits regular (BR-31): measured as the two parts
                                readonly property real amountAdvance: amountMetricsBold.advanceWidth
                                    + amountMetrics.advanceWidth
                                readonly property bool oneLine: amountAdvance * besideSize / heroSize
                                    + spacing + unitLabel.implicitWidth <= content.width

                                // long amounts get a smaller font, down to minSize, so that the row fits
                                // (TextMetrics is not an Item: it has no parent, the row is named by id)
                                TextMetrics {
                                    id: amountMetricsBold
                                    font.family: FixedFont
                                    font.weight: Font.Bold
                                    font.pixelSize: amountRow.heroSize
                                    text: m3.satsParts(amountRow.amountText, Config.baseUnit).whole
                                }
                                TextMetrics {
                                    id: amountMetrics
                                    font.family: FixedFont
                                    font.weight: Font.Normal
                                    font.pixelSize: amountRow.heroSize
                                    text: m3.satsRegular(amountRow.amountText, Config.baseUnit)
                                }

                                M3Text {
                                    anchors.baseline: unitLabel.baseline
                                    role: 'amountHero'
                                    font.family: FixedFont
                                    font.pixelSize: Math.max(amountRow.minSize,
                                        Math.min(amountRow.heroSize, Math.floor(amountRow.heroSize
                                            * (content.width - unitLabel.implicitWidth - amountRow.spacing)
                                            / Math.max(1, amountRow.amountAdvance))))
                                    // above 100 % the line of a smaller font is smaller in proportion, so that its
                                    // baseline stays on the unit's (a large text size shrinks the amount far below
                                    // its line); at 100 % the line of the design, as before the text size
                                    lineHeight: m3.textScale > 1 ? Math.round(m3.textStyle('amountHero').line
                                                                              * font.pixelSize / amountRow.heroSize)
                                                                 : m3.textStyle('amountHero').line
                                    // (a centered text in a line taller than its font is drawn lower than the baseline
                                    // the unit is anchored to — by half the difference, which grows with the digits;
                                    // above 100 % drawn from the top of its line: on that baseline. At 100 % as before)
                                    verticalAlignment: m3.textScale > 1 ? Text.AlignTop : Text.AlignVCenter
                                    font.weight: Font.Normal
                                    textFormat: Text.StyledText
                                    text: m3.satsMarkup(amountRow.amountText, Config.baseUnit)
                                }
                                M3Text {
                                    id: unitLabel
                                    role: 'titleLarge'
                                    color: m3.surfaceVariantOn
                                    text: Config.baseUnit
                                }
                            }
                            // an amount that does not fit beside its unit at besideSize (a large text size): the unit
                            // goes below, the digits fit their line or wrap between groups, centered — never cut
                            M3AmountText {
                                id: amountLines
                                sats: true  // the whole bitcoins bold, groups between which it wraps (BR-31)
                                width: parent.width
                                visible: !amountRow.oneLine
                                stacked: true
                                horizontalAlignment: Qt.AlignHCenter
                                fit: true
                                minimumPixelSize: amountRow.minSize
                                preferredPixelSize: amountRow.preferredSize
                                role: 'amountHero'
                                unitRole: 'titleLarge'
                                fontFamily: FixedFont
                                spacing: m3.space8
                                amountText: amountRow.amountText
                            }
                        }
                        M3Text {
                            id: fiatValue
                            Layout.fillWidth: true
                            visible: Daemon.fx.enabled && root._amountValid
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.Wrap
                            role: 'bodyLarge'
                            color: m3.surfaceVariantOn
                            property string value
                            text: value !== '' ? value + ' ' + Daemon.fx.fiatCurrency : ''
                        }
                    }

                    // amount editing (InvoiceDialog.qml:218-308)
                    ColumnLayout {
                        id: amountEditor
                        Layout.fillWidth: true
                        visible: root._editmode
                        // BR-389: no other amount once the invoice holds one (an attempt saved it). BR-450: shown as
                        // expired (a failed invoice past its expiry time too) — as for the status Expired
                        enabled: !(invoice.shownExpired && root._invoice_amount.isEmpty) && !root._amountTaken
                        spacing: m3.space8

                        // M3: the amount pair of the classic (BtcField + FiatField) as one control, M3AmountField
                        M3AmountField {
                            id: amountBtc
                            Layout.fillWidth: true
                            readOnly: amountMax.checked
                            msatPrecision: root._isLightning
                            onTextAsSatsChanged: {
                                // an amount another field's parse deleted comes as null (BR-822: the page of a later
                                // link parses while this one lives on): it is no 0 typed here
                                if (textAsSats && !amountMax.checked && root._isOwnInvoice())
                                    invoice.amountOverride.copyFrom(textAsSats)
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
                            Connections {
                                target: invoice.amountOverride
                                function onSatsIntChanged() {
                                    console.log('amountOverride satsIntChanged, sats=' + invoice.amountOverride.satsInt)
                                    if (amountMax.checked)  // amountOverride updated by max amount estimate
                                        amountBtc.text = Config.formatSatsForEditing(invoice.amountOverride.satsInt)
                                }
                            }
                            trailing: [
                                Switch {
                                    id: amountMax
                                    text: qsTranslate('InvoiceDialog', 'Max')
                                    visible: root._canMax
                                    checked: false
                                    // disabled with the amount editor (an invoice expired while editing): drawn as the
                                    // disabled switch of M3SwitchRow, here muted by its own opacity (no row around it);
                                    // the style's disabled colours leave it almost invisible in the dark theme
                                    indicator.visible: amountMax.enabled
                                    // Platurum (BR-69): a swipe up or down that starts on the switch scrolls, it
                                    // never toggles (as the Max switch of OpenChannelDialog.qml)
                                    property point _pressStart
                                    property bool _swiped: false
                                    checkable: !_swiped
                                    onPressed: { _pressStart = Qt.point(pressX, pressY); _swiped = false }
                                    onPressYChanged: {
                                        var dy = Math.abs(pressY - _pressStart.y)
                                        if (pressed && dy > Qt.styleHints.startDragDistance
                                                && dy > Math.abs(pressX - _pressStart.x))
                                            _swiped = true
                                    }
                                    onReleased: _swiped = false
                                    onCanceled: _swiped = false
                                    // the classic reacts to user changes only (activeFocus); onToggled is that
                                    onToggled: {
                                        if (_swiped) {  // (the knob was dragged sideways on the way: Qt toggles it anyway)
                                            checked = !checked
                                            return
                                        }
                                        invoice.amountOverride.isMax = checked
                                        if (checked) {
                                            maxAmountMessage.text = ''
                                            invoice.updateMaxAmount()
                                        }
                                    }

                                    Item {
                                        visible: !amountMax.enabled
                                        x: amountMax.indicator.x
                                        y: amountMax.indicator.y
                                        width: amountMax.indicator.width
                                        height: amountMax.indicator.height
                                        opacity: m3.disabledContentOpacity
                                        layer.enabled: visible  // the opacity applies to the switch as a whole

                                        Rectangle {
                                            anchors.fill: parent
                                            radius: height / 2
                                            color: amountMax.checked ? m3.surfaceOn : 'transparent'
                                            border.width: 2
                                            border.color: m3.surfaceOn
                                        }
                                        Rectangle {
                                            readonly property real size: amountMax.checked ? parent.height - 8 : parent.height / 2
                                            width: size
                                            height: size
                                            radius: size / 2
                                            x: amountMax.checked !== amountMax.mirrored
                                                ? parent.width - (parent.height + size) / 2 : (parent.height - size) / 2
                                            y: (parent.height - size) / 2
                                            color: amountMax.checked ? m3.surface : m3.surfaceOn
                                        }
                                    }
                                }
                            ]
                        }

                        M3Card {
                            id: maxAmountCard
                            objectName: 'invoiceMaxAmountCard'
                            Layout.fillWidth: true
                            visible: amountMax.checked && maxAmountMessage.text
                            color: m3.surfaceContainer
                            padding: m3.space12
                            M3Text {
                                id: maxAmountMessage
                                width: parent.width
                                role: 'bodyMedium'
                                color: m3.surfaceVariantOn
                                wrapMode: Text.Wrap
                                lineHeightMode: Text.ProportionalHeight
                                lineHeight: 1.0

                                Connections {
                                    target: invoice
                                    function onMaxAmountMessage(message) {
                                        maxAmountMessage.text = message
                                    }
                                }
                            }
                        }
                    }
                    // Platurum (BR-669, plan v2 D8): below the fiat amount (the owner's order: the amount in sat, the
                    // fiat, then the label), after the explanation of Max, which belongs to the amount (review 1
                    // B-N2); prefilled by the URI's BIP21 `label`. BR-673 (track label-saved plan v2 D4): directly after
                    // amountEditor (this column's spacing is the editor's, so in amount editing it stands where it stood
                    // inside the editor) and shown also on a saved invoice that brings back the label «Save» kept with it;
                    // in amount editing it is enabled as the editor is
                    M3TextField {
                        id: labelField
                        objectName: 'invoiceLabelField'
                        Layout.fillWidth: true
                        visible: !root._isLightning && (root._editmode || root._savedLabelShown)
                        enabled: !root._editmode || amountEditor.enabled
                        label: qsTranslate('InvoiceDialog', 'Label (optional)')
                        text: invoice.bip21Label || ''
                    }
                    // Platurum (BR-425): why the locked field (BR-389) does not change and how to pay another amount —
                    // only while it is locked and the invoice can still be paid (not while paying, not paid, not past its
                    // expiry time — a failed invoice keeps the status Failed past it, yet a new try is refused then; the
                    // status Expired is only ever given past that time); outside amountEditor, so the disabled editor
                    // does not mute it
                    M3Text {
                        objectName: 'amountTakenNote'
                        Layout.fillWidth: true
                        visible: root._amountTaken && !root._shownInProgress && !root._paid && !invoice.pastExpiry
                        role: 'bodyMedium'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        text: qsTranslate('InvoiceDialog', 'The amount is saved with the invoice, so it cannot be changed '
                            + 'here and a new try pays the same amount. To pay another amount, paste the invoice again.')
                    }

                    // description of the invoice
                    Rectangle {
                        Layout.alignment: Qt.AlignHCenter
                        Layout.maximumWidth: content.width
                        Layout.topMargin: m3.space4
                        visible: invoice.message
                        implicitWidth: Math.min(content.width, descriptionText.implicitWidth + 2 * m3.space12)
                        implicitHeight: descriptionText.implicitHeight + 2 * m3.space8
                        radius: m3.radiusS
                        color: m3.surfaceContainer
                        M3Text {
                            id: descriptionText
                            anchors.fill: parent
                            anchors.leftMargin: m3.space12
                            anchors.rightMargin: m3.space12
                            horizontalAlignment: Text.AlignHCenter
                            role: 'bodyLarge'
                            wrapMode: Text.Wrap
                            lineHeightMode: Text.ProportionalHeight
                            lineHeight: 1.0
                            text: invoice.message
                        }
                    }
                }

                // --- status (InvoiceDialog.qml:50-73) ---
                M3Card {
                    id: statusCard
                    Layout.fillWidth: true
                    visible: statusText.text
                    padding: m3.space12
                    color: root._statusStyle === 'done'
                        ? m3.successContainer
                        : root._statusStyle === 'error'
                            ? m3.errorContainer
                            : root._statusStyle === 'warn'
                                ? m3.tertiaryContainer
                                : m3.secondaryContainer
                    readonly property color onColor: root._statusStyle === 'done'
                        ? m3.successContainerOn
                        : root._statusStyle === 'error'
                            ? m3.errorContainerOn
                            : root._statusStyle === 'warn'
                                ? m3.tertiaryContainerOn
                                : m3.secondaryContainerOn
                    // Platurum (BR-164, design 4.2, variant 1): with the refusal «Insufficient balance» (only that one:
                    // invoice.insufficient, never a comparison of the text) the whole card opens the sheet «Not enough
                    // for this invoice»; its line «Why? ›» stands under the text. M3Card's tap handler refuses a swipe
                    // (its drag threshold), its pressed layer is in the colour of the card's text (all three colours)
                    clickable: invoice.insufficient
                    contentColor: onColor
                    onClicked: app.explainMoney('pay', false, '', invoice)

                    ColumnLayout {
                        width: parent.width
                        spacing: m3.space4
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: m3.space12
                            M3BusyIndicator {
                                Layout.preferredWidth: 24
                                Layout.preferredHeight: 24
                                Layout.alignment: Qt.AlignTop
                                visible: root._statusStyle === 'progress'
                                running: visible
                                // on the container of the status, in the colour of its text: one colour
                                mono: true
                                color: statusCard.onColor
                            }
                            M3Icon {
                                Layout.alignment: Qt.AlignTop
                                visible: root._statusStyle !== 'progress'
                                color: statusCard.onColor
                                iconName: root._statusStyle === 'done'
                                    ? 'check_circle'
                                    : root._statusStyle === 'error'
                                        ? 'error'
                                        : root._statusStyle === 'warn'
                                            ? 'warning'
                                            : 'info'
                                // on a coloured container: one colour
                                mono: true
                            }
                            M3Text {
                                id: statusText
                                Layout.fillWidth: true
                                role: 'bodyMedium'
                                color: statusCard.onColor
                                wrapMode: Text.Wrap
                                lineHeightMode: Text.ProportionalHeight
                                lineHeight: 1.0
                                text: invoice.userinfo ? invoice.userinfo : invoice.statusString
                            }
                        }
                        // a text button of M3 (no underline, no frame), at the right edge under the text; the target is the
                        // whole card (above)
                        RowLayout {
                            objectName: 'invoiceWhy'
                            visible: invoice.insufficient
                            // its own width only (a filling child would make the row fill the card and leave the
                            // word at the left: seen on the emulator), at most the card's
                            Layout.alignment: Qt.AlignRight
                            Layout.fillWidth: false
                            Layout.maximumWidth: parent.width
                            spacing: 2
                            M3Text {
                                id: whyText
                                Layout.maximumWidth: statusCard.availableWidth - 20
                                role: 'labelLarge'
                                color: statusCard.onColor
                                wrapMode: Text.Wrap
                                text: qsTranslate('InvoiceDialog', 'Why?')
                            }
                            M3Icon {
                                iconName: 'chevron_right'
                                size: 18
                                // on a coloured container: one colour
                                mono: true
                                color: statusCard.onColor
                            }
                        }
                    }
                }

                // Platurum (BR-193, design lnurl-success v2 §4-5, plan D8): the reply of the service of a paid LNURL /
                // Lightning-address invoice, AFTER the status card (never inside it: the card is the app's verdict)
                M3SuccessActionBlock {
                    id: replyBlock
                    objectName: 'invoiceReply'
                    Layout.fillWidth: true
                    reply: root._paid ? invoice.successAction : ({})
                    onHeightChanged: if (root._replyScrollPending) root._afterNextFrame()
                }

                // Platurum (BR-17): while the map of the Lightning Network is still loading, a payment may not find
                // a route: said here, without blocking the payment (QENetwork.gossipMapNotice, '' when not loading)
                M3InfoText {
                    Layout.fillWidth: true
                    visible: root._isLightning && !root._paid && Network.gossipMapNotice !== ''
                    text: Network.gossipMapNotice
                    compact: true
                }

                // --- details ---
                M3ListGroup {
                    Layout.fillWidth: true

                    M3ListItem {
                        visible: invoice.invoiceType == Invoice.OnchainInvoice
                        headline: qsTranslate('InvoiceDialog', 'Address')
                        supporting: invoice.address
                        // Platurum (BR-68): with a large text size the whole address, on as many lines as it needs
                        // (three lines cut it with "…" at x2.6); at 100 % three, as before
                        supportingMaxLines: m3.textScale > 1 ? root._addressMaxLines : 3
                        onClicked: root.share(qsTranslate('InvoiceDialog', 'Address'), invoice.address)
                        trailing: shareIcon
                    }
                    InfoItem {
                        // N-3: the absolute time of expiry, it needs no recounting; an invoice that never
                        // expires (0, or LN_EXPIRY_NEVER as the core treats it, invoices.py:91,143) has no row.
                        // Platurum (BR-352): a paid invoice has no row either (its expiry no longer means anything)
                        visible: !root._paid && invoice.expiration > 0 && invoice.expiration != root._lnExpiryNever
                            && invoice.time > 0
                        // Platurum (BR-446): a failed invoice past its expiry time (the core keeps the status Failed,
                        // yet refuses a new try as expired) reads «Expired» too — BR-450: the one rule, invoice.shownExpired
                        headline: invoice.shownExpired ? qsTr('Expired') : qsTr('Expires')
                        // Platurum (BR-353): local time written as the History tab writes an older date (ISO, the same
                        // in every language: the process locale is en_GB whatever the app's language, its short
                        // format was 02/12/2026)
                        supporting: invoice.time > 0
                            ? Qt.formatDateTime(new Date((invoice.time + invoice.expiration) * 1000), 'yyyy-MM-dd HH:mm')
                            : ''
                    }
                    InfoItem {
                        // (BR-273: hidden while the line under the amount being entered says it; BR-286: the invoice's
                        // figure, as that line)
                        visible: root._isLightning && Daemon.currentWallet.isLightning && !root._limitShown
                        headline: qsTranslate('BalanceDetails', 'Can send')
                        // the amount wraps, never ends with "…" (a large text size: the digits on two lines, the unit
                        // on a third)
                        supportingMaxLines: 4
                        // formatted as the classic FormattedAmount (BalanceDetails.qml:194-197)
                        // (an amount alone on its line: the whole bitcoins bold, it may break between groups, BR-31,
                        // BR-111)
                        supportingTextFormat: Text.StyledText
                        supporting: m3.satsMarkupLine('', invoice.lightningCanSend.msatsInt != 0
                                ? Config.formatMilliSats(invoice.lightningCanSend)
                                : Config.formatSats(invoice.lightningCanSend),
                            Config.baseUnit, '')
                    }
                    M3ListItem {
                        id: techToggle
                        property bool expanded: false
                        visible: root._isLightning
                        headline: qsTranslate('InvoiceDialog', 'Technical properties')
                        onClicked: expanded = !expanded
                        trailing: Component {
                            M3Icon {
                                iconName: techToggle.expanded ? 'expand_less' : 'expand_more'
                            }
                        }
                    }
                }

                // technical properties of a Lightning invoice (InvoiceDialog.qml:313-461)
                M3ListGroup {
                    Layout.fillWidth: true
                    visible: root._isLightning && techToggle.expanded

                    M3ListItem {
                        headline: qsTranslate('InvoiceDialog', 'Recipient Pubkey')
                        supporting: 'pubkey' in invoice.lnprops ? invoice.lnprops.pubkey : ''
                        supportingMaxLines: 4
                        enabled: supporting
                        onClicked: root.share(qsTranslate('InvoiceDialog', 'Node public key'), invoice.lnprops.pubkey)
                        trailing: shareIcon
                    }
                    M3ListItem {
                        headline: qsTranslate('InvoiceDialog', 'Payment hash')
                        supporting: 'payment_hash' in invoice.lnprops ? invoice.lnprops.payment_hash : ''
                        supportingMaxLines: 4
                        enabled: supporting
                        onClicked: root.share(qsTranslate('InvoiceDialog', 'Payment hash'), invoice.lnprops.payment_hash)
                        trailing: shareIcon
                    }
                    InfoItem {
                        visible: 'r' in invoice.lnprops && invoice.lnprops.r.length
                        headline: qsTranslate('InvoiceDialog', 'Routing hints')
                        supportingMaxLines: 12
                        supporting: 'r' in invoice.lnprops
                            ? invoice.lnprops.r.map(function(hint) { return hint.scid + '  ' + hint.node }).join('\n')
                            : ''
                    }
                    M3ListItem {
                        visible: invoice.address
                        headline: qsTranslate('InvoiceDialog', 'Fallback address')
                        supporting: invoice.address
                        supportingMaxLines: m3.textScale > 1 ? root._addressMaxLines : 3  // (BR-68, as Address)
                        onClicked: root.share(qsTranslate('InvoiceDialog', 'Address'), invoice.address)
                        trailing: shareIcon
                    }
                }
            }
        }

        // --- actions: below the content, above the keyboard (the page shrinks with the keyboard) ---
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: actions.implicitHeight + 2 * m3.space16
            color: m3.surface

            GridLayout {
                id: actions
                readonly property int margin: m3.screenMargin(root.width)
                x: Math.max(margin, (parent.width - width) / 2)
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(m3.maxContentWidth, parent.width - 2 * margin)
                columns: root._wide ? 4 : 2
                rowSpacing: m3.space8
                columnSpacing: m3.space8

                M3Button {
                    id: payButton
                    Layout.row: 0
                    Layout.column: root._wide ? 3 : 0
                    Layout.columnSpan: root._wide ? 1 : 2
                    Layout.fillWidth: !root._wide
                    variant: 'filled'
                    size: 56
                    text: root._paid ? qsTr('Done') : qsTranslate('InvoiceDialog', 'Pay...')
                    enabled: root._paid || (invoice.invoiceType != Invoice.Invalid && invoice.canPay)
                    onClicked: {
                        if (root._paid) {
                            root.close()
                            return
                        }
                        root._takeEnteredAmount()
                        root.doPay() // only signal here
                    }
                }
                M3Button {
                    Layout.row: root._wide ? 0 : 1
                    Layout.column: 0
                    Layout.fillWidth: !root._wide
                    Layout.preferredWidth: root._wide ? implicitWidth : 1
                    variant: 'text'
                    // Platurum (BR-193, design C10): a paid invoice has «Done» only
                    visible: !root._paid
                    text: qsTranslate('InvoiceDialog', 'Save')
                    enabled: !invoice.isSaved && invoice.canSave
                    onClicked: {
                        // Platurum (BR-673, track label-saved plan v2 D2): the label the shown field holds is kept with
                        // the invoice ('' when the field is not shown); taken first — its commit of the keyboard's word
                        // runs before the amount is read
                        var label = root.labelFieldShown ? root.takeLabel() : ''
                        root._takeEnteredAmount()
                        if (invoice.saveInvoiceWithLabel(label)) {
                            // the invoice list takes the place of this page (made first: when it cannot be
                            // opened, this page stays and the user is told, app.loadPage / app.makePage)
                            var invoicesPage = app.loadPage(app.routes.invoices)
                            var listPage = invoicesPage ? app.makePage(invoicesPage) : null
                            if (listPage)
                                app.stackPage(listPage, {}, root)
                        }
                    }
                }
                M3Button {
                    Layout.row: root._wide ? 0 : 1
                    Layout.column: 1
                    Layout.fillWidth: !root._wide
                    Layout.preferredWidth: root._wide ? implicitWidth : 1
                    variant: 'text'
                    visible: !root._paid  // Platurum (BR-193, design C10)
                    // a payment in progress goes on when the page is left
                    text: root._shownInProgress ? qsTr('Hide') : qsTranslate('ScanDialog', 'Cancel')
                    onClicked: root.close()
                }
                Item {
                    Layout.row: 0
                    Layout.column: 2
                    Layout.fillWidth: true
                    visible: root._wide
                }
            }
        }
    }

    Component {
        id: shareIcon
        M3Icon {
            iconName: 'content_copy'
        }
    }

    // a row without an action: no pressed or hover state, no keyboard focus (it promises no tap)
    component InfoItem: M3ListItem {
        hoverEnabled: false
        down: false
        focusPolicy: Qt.NoFocus
    }

    Component.onCompleted: {
        root._isOwnInvoice()  // BR-392: taken before any payment
        // Platurum (BR-450): an invoice shown as expired (a failed one past its expiry time too) opens without the editor
        if (invoice.amount.isEmpty && !invoice.shownExpired) {
            root._editmode = true
        } else if (invoice.amount.isMax) {
            amountMax.checked = true
        }
        setFiatValue()
        if (payImmediately) {
            if (invoice.canPay) {
                doPay()
            }
        }
    }

    Connections {
        target: Daemon.fx
        function onQuotesUpdated() {
            root.setFiatValue()
            root._refreshLimit()
        }
    }

    // Platurum (BR-164, design 4.5; BR-287): the page calls the re-check on EVERY balanceChanged, and
    // QEInvoice.recheckOnBalance decides: while it shows the refusal, for an on-chain invoice, and for a
    // Lightning invoice it can pay (the routing fee setting lowers «Can send» without a channel event); a «Payment
    // failed: ...» line stays; then the page's «Can send» is read anew. Never call it only while refused or on-chain:
    // a payable page would stay payable until «Pay».
    Connections {
        target: Daemon.currentWallet
        function onBalanceChanged() {
            root.invoice.recheckOnBalance()
            root._refreshLimit()
        }
    }
}
