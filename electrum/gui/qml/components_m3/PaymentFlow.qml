import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Controls.Material
import QtQml

import org.electrum 1.0

// Payment flow of the Material 3 GUI: the non-visual part of the classic WalletMainView,
// carried over verbatim from components/WalletMainView.qml @ 4f36c4489, lines 17-134 and 295-705
// (the wallet menu, history list and Send/Receive buttons, lines 136-293, are not carried over).
// It holds the payment identifier resolver, the invoice parser and the dialog factories; the root id stays
// `mainView`, as in the classic file. Differences from the original are marked with `// M3:`.
// M3: the strings keep the translation context of the classic file, qsTranslate('WalletMainView', ...)
// instead of qsTr (which takes the context from the file name).
// M3: the adaptation points open the Material 3 SendPage / InvoicePage instead of the classic SendDialog /
// InvoiceDialog: openInvoice, openSendDialog, closeSendDialog, restartSendDialog, onValidationSuccess, plus
// dispatch() (repeats: components/SendDialog.qml:40-85 @ 4f36c4489) and doPay() (the onDoPay handler of the
// classic InvoiceDialog factory, WalletMainView.qml:508-536 @ 4f36c4489, one function for both invoice screens).
// M3: SendPage.qml and InvoicePage.qml are loaded by URL when they are opened, not as types of this file: a defect
// in one of them must not break this file and with it the root of the wallet; when a page or a dialog cannot be
// opened, the error goes to the log and app.showScreenError() offers the classic interface (no classic screen is
// opened in its place).
Item {
    id: mainView

    // M3: read by the Material 3 pages (busy state, input)
    property alias piResolver: piResolver
    property alias invoiceParser: invoiceParser
    property alias requestDetails: requestDetails

    // Platurum (BR-256, design whats-new v2 4.3): "a payment link from outside is in progress" — the navigation bar
    // draws no red dot meanwhile (WalletMainView). Set when this flow takes app.pendingIntent (a link, a QR or an
    // intent from outside the app); cleared when the link's invoice page stands (pushed, and the stack's transition
    // over: the view under it is no longer drawn) — the page of an LNURL-pay request (BR-676) and of an offer too —, or
    // when its resolution or validation fails (the error is shown). The link also ends where it stops with neither a
    // page nor an error: a page that is not shown (it cannot be loaded or made, or the stack does not take it — also when
    // the stack is asked again after the event). A paste or a scan inside the app never sets it.
    property bool externalLinkInProgress: false
    property var _linkPageAsked: null      // the invoice page asked of the stack, until the stack gives it or did not
    property bool _linkPageMoving: false   // the link's invoice page is on the stack, its transition not over
    // BR-595 (review round 1, A-F1): the withdrawal window opened for the link in progress — only its close ends the
    // link; a window opened before (also one a new withdraw link closes, check-2 E1′) ends nothing
    property var _linkWithdrawDialog: null
    function _takeExternalLink() {
        _linkPageAsked = null
        _linkPageMoving = false
        _linkWithdrawDialog = null
        externalLinkInProgress = true
        piResolver.recipient = app.pendingIntent
        app.pendingIntent = ""
    }
    function _endExternalLink() {
        externalLinkInProgress = false
        _linkPageAsked = null
        _linkPageMoving = false
    }

    // M3: the Receive button of the classic WalletMainView (line 265-268) as a function
    // M3: the Material 3 ReceiveRequestDialog (component receiveDetailsDialog below, loaded by URL); the
    // handlers of the classic factory (onAccepted: the request parameters, then createRequest) are connected here
    function openReceiveDetailsDialog() {
        var dialog = receiveDetailsDialog ? receiveDetailsDialog.createObject(mainView) : null
        if (!dialog) {
            console.log('M3: ReceiveRequestDialog unavailable')
            app.showScreenError()
            return
        }
        dialog.accepted.connect(function() {
            console.log('accepted')
            _request_amount = dialog.amount
            _request_description = dialog.description
            _request_expiry = dialog.expiry
            createRequest(dialog.isLightning, false)
        })
        dialog.rejected.connect(function() {
            console.log('rejected')
        })
        dialog.open()
    }

    property var _sendDialog

    property string _request_amount
    property string _request_description
    property string _request_expiry

    // M3: the Material 3 InvoicePage (same contract as InvoiceDialog: invoiceAmountChanged, close()); returns the page,
    // or null when it is not shown (yet): see _showPage
    function openInvoice(key) {
        var own = savedInvoice.createObject(mainView)
        own.key = key
        var page = _showInvoice(own, null)
        return page && page.m3InvoicePage === true ? page : null
    }

    // Platurum (BR-822, track second-link plan v2 D1, D3): every invoice page has an invoice object of its own, made for
    // it (linkInvoice, savedInvoice below) and never given another invoice: a link that comes while the page, its payment
    // window or its payment is there changes nothing of them. `own` becomes a child of the page (`data` of an Item takes
    // any object) and goes inside the page's own destruction; when no page stands — not made, or the stack did not take
    // it, also when asked again after the event (app.stackPage, asked before the check below) — it is destroyed here.
    // A slot of the object cannot do this: it would move the Python half only, QML's half would stay with the flow.
    function _showInvoice(own, done) {
        var placed = false
        var page = _showPage(Qt.resolvedUrl('InvoicePage.qml'), { flow: mainView, invoice: own }, function(page) {
            placed = true
            page.data.push(own)
            if (done)
                done(page)
        })
        Qt.callLater(function() {
            if (!placed)
                own.destroy()
        })
        return page
    }

    // M3: the Material 3 ReceivePage on the stack instead of the classic ReceiveDialog; the
    // handler of the classic factory (onRequestPaid: close, then the details of the payment) is connected here:
    // the details take the place of the page when it is on top, else they are pushed (the classic pushes them
    // after closing its dialog). The page signals requestPaid only for a payment made while it is open, not for a
    // request that was already paid when it was opened (ReceivePage._paid). Returns the page, or null when it is not
    // shown (yet): see _showPage.
    function openRequest(key) {
        var page = _showPage(Qt.resolvedUrl('ReceivePage.qml'), { key: key }, function(page) {
            if (page.m3ReceivePage !== true)
                return
            // once: the request reports Unconfirmed and then Paid (the classic dialog is gone after the first)
            var handled = false
            page.requestPaid.connect(function() {
                if (handled)
                    return
                handled = true
                var url = page.isLightning ? app.routes.lightningPaymentDetails : app.routes.txDetails
                // BR-597: the on-chain details opened by this payment put «Close» first (TxDetailsPage.openedByPayment)
                var props = page.isLightning ? {'key': page.key} : {'txid': page.getPaidTxid(), 'openedByPayment': true}
                if (app.stack.currentItem !== page) {
                    app.pushPage(url, props)  // M3: a route (app.routes)
                    return
                }
                var component = app.loadPage(url)
                if (component)
                    app.stackPage(component, props, page)
            })
        })
        return page && page.m3ReceivePage === true ? page : null
    }

    // M3: loads a Material 3 dialog of this flow when this file is created; null (and the error in the log) when it
    // cannot be loaded; the user is told when the dialog is to be opened. Pages are loaded by app.loadPage and put on
    // the stack by app.stackPage (only ready components: a push or replace of a page that fails to load leaves
    // StackView in a broken state).
    function _loadPage(url) {
        var component = Qt.createComponent(url)
        if (component.status !== Component.Ready) {
            console.log('M3: cannot load ' + url + ': ' + component.errorString())
            return null
        }
        return component
    }

    // M3: the Material 3 SendPage on the stack instead of the classic SendDialog (nothing is opened when it cannot be:
    // app.loadPage / app.stackPage tell the user)
    function openSendDialog() {
        var component = app.loadPage(Qt.resolvedUrl('SendPage.qml'))
        if (!component)
            return
        app.stackPage(component, { flow: mainView }, null, function(page) {
            if (page.m3SendPage === true)
                _sendDialog = page
        })
    }

    // M3: takes SendPage off the stack, only when it is on top (the page clears _sendDialog itself
    // when it leaves the stack otherwise, e.g. by the back button while a recipient is resolved)
    function closeSendDialog() {
        if (_sendDialog) {
            if (app.stack.currentItem === _sendDialog)
                app.stack.pop()
            else
                console.log('M3: closeSendDialog: SendPage is not on top, left on the stack')
            _sendDialog = null
        }
    }

    function restartSendDialog() {
        if (_sendDialog) {
            _sendDialog.restart()
        }
    }

    // M3: shows a page that follows the recipient input (InvoicePage, TxDetails): it replaces SendPage
    // when SendPage is on top, otherwise it is pushed, so that a scan or a link never takes away the page
    // the user is on. An InvoicePage on top that was opened by the same door (a link or an input: `fromLink`; the list
    // of invoices) is replaced as well: the new invoice takes its place. While a payment of that page is under way
    // (InvoicePage.paymentUnderway(): a payment window of it is open or opening, too) it is not replaced, so that the
    // payment still reports to it: the new page is pushed, and the old one is marked superseded (it shows nothing and
    // leaves the stack when the user comes back to it).
    // A page that takes the place of the page on top is made before the replacement (app.makePage): when it cannot be
    // created, the page on top stays as it is (SendPage with the input).
    // Returns the new page and calls `done(page)` when given; null when the page could not be opened (the user is told,
    // app.loadPage / app.makePage / app.stackPage) or when the stack was busy: then the page is shown after the current
    // event and only `done` gets it (app.stackPage).
    function _showPage(url, properties, done) {
        var component = app.loadPage(url)
        if (!component)
            return null
        var top = app.stack.currentItem
        var sameDoor = top && top.m3InvoicePage === true && top.invoice && properties.invoice
            && top.invoice.fromLink === properties.invoice.fromLink
        var replace = top && (top === _sendDialog || (sameDoor && !top.paymentUnderway()))
        var content = replace ? app.makePage(component, properties) : component
        if (!content)
            return null
        return app.stackPage(content, properties, replace ? top : null, function(page) {
            if (top === _sendDialog)
                _sendDialog = null
            else if (sameDoor && !replace)
                top.superseded = true
            if (done)
                done(page)
        })
    }

    // M3: opens the invoice screen for a validated invoice (onValidationSuccess)
    // (when InvoicePage cannot be loaded or created, SendPage stays with the input, and the user is told: _showPage)
    // BR-256: the link is over when its page stands — once the stack's transition is over (app.stack.busy false), so
    // the dot never comes back on the view the page slides over; a page the stack does not give (null, and no `done`
    // after the event either — the stack's repeat, app.stackPage, is asked before the check below and runs before it)
    // ends the link as well
    // Platurum (BR-822): the page's object takes the invoice from the parser, which keeps nothing of it
    function _openParsedInvoice() {
        var asked = {}
        _linkPageAsked = asked
        var own = linkInvoice.createObject(mainView)
        own.takeFrom(invoiceParser)
        _showInvoice(own, function(page) {
            if (_linkPageAsked !== asked)
                return
            _linkPageAsked = null
            if (app.stack.busy)
                _linkPageMoving = true
            else
                _endExternalLink()
        })
        Qt.callLater(function() {
            if (_linkPageAsked === asked)
                _endExternalLink()
        })
    }

    // Platurum (BR-616, plan v2 Р2): the page of an offer the wallet can pay (invoiceParser.onOfferResolved); it takes the
    // place of SendPage as the invoice page does (_showPage). BR-256: the link is over when the page stands (as
    // _openParsedInvoice). Each offer gets its own page and its own OfferPay object: an offer opened again while its
    // payment runs shows that payment is still in progress (qeofferpay.py busyElsewhere).
    function openOfferPage(pi) {
        var asked = {}
        _linkPageAsked = asked
        _showPage(Qt.resolvedUrl('OfferPayPage.qml'), { flow: mainView, pi: pi }, function(page) {
            if (_linkPageAsked !== asked)
                return
            _linkPageAsked = null
            if (app.stack.busy)
                _linkPageMoving = true
            else
                _endExternalLink()
        })
        Qt.callLater(function() {
            if (_linkPageAsked === asked)
                _endExternalLink()
        })
    }

    // Platurum (BR-676, track lnurl-pay-page plan v2 D8): the page that pays a Lightning address or an LNURL-pay link
    // (invoiceParser.onLnurlPayResolved), opened as the offer's page (BR-256: the link is over when the page stands).
    // An InvoicePage under it stays as it is (BR-822, plan v2 D9: it holds its own invoice)
    function openLnurlPayPage(pi) {
        var asked = {}
        _linkPageAsked = asked
        _showPage(Qt.resolvedUrl('LnurlPayPage.qml'), { flow: mainView, pi: pi }, function(page) {
            if (_linkPageAsked !== asked)
                return
            _linkPageAsked = null
            if (app.stack.busy)
                _linkPageMoving = true
            else
                _endExternalLink()
        })
        Qt.callLater(function() {
            if (_linkPageAsked === asked)
                _endExternalLink()
        })
    }

    Connections {
        target: app.stack
        function onBusyChanged() {
            if (_linkPageMoving && !app.stack.busy)
                _endExternalLink()  // BR-256: the link's invoice page stands
        }
    }

    // M3: repeats components/SendDialog.qml:76-85 (dispatch) with its handlers onTxFound (:40-43) and
    // onChannelBackupFound (:45-66) @ 4f36c4489. Called by SendPage and by a scan outside SendPage.
    function dispatch(data) {
        data = data.trim()
        if (bitcoin.isRawTx(data)) {
            _showPage(app.routes.txDetails, { rawtx: data })
        } else if (Daemon.currentWallet.isValidChannelBackup(data)) {
            if (!Daemon.currentWallet.isLightning) {
                var errdialog = app.messageDialog.createObject(app, {
                    title: qsTranslate('SendDialog', 'Cannot import Channel Backup, Lightning not enabled.')
                })
                errdialog.open()
                return
            }
            var dialog = app.messageDialog.createObject(app, {
                title: qsTranslate('SendDialog', 'Import Channel Backup?'),
                yesno: true
            })
            dialog.accepted.connect(function() {
                closeSendDialog()
                // Platurum (BR-259, track restore-lightning, plan v2 Р12): the batch import, its outcome in a dialog
                var component = Qt.createComponent(Qt.resolvedUrl('ChannelBackupRestoreDialog.qml'))
                if (component.status !== Component.Ready) {
                    console.log('M3: cannot load ChannelBackupRestoreDialog.qml')
                    return
                }
                var result = component.createObject(app, { data: data })
                if (result)
                    result.open()
            })
            dialog.rejected.connect(function() {
                closeSendDialog()
            })
            dialog.open()
        } else {
            piResolver.recipient = data
        }
    }

    // Platurum (BR-566, plan pay-parse v1 D5): THE entry point of a login link (LNURL-auth, LUD-04), whatever brought it
    // (the Send field, Paste, the camera, a link from outside). BR-567 (plan lnurl-auth v2 D6): a NEW login window per
    // link, given the parsed link `pi` once; the window owns its request, so a second link opens a second window over
    // this one and never changes it. As the withdrawal window: the Send page closes, the window is the link's page.
    // `message` (the desktop's sentence) is not shown. No key, no signature, no request here.
    function openLnurlAuth(pi, message) {
        var dialog = lnurlAuthDialog ? lnurlAuthDialog.createObject(app, { pi: pi }) : null
        if (!dialog) {
            _endExternalLink()  // BR-256
            console.log('M3: LnurlAuthDialog unavailable')
            app.showScreenError()
            return
        }
        dialog.closed.connect(_endExternalLink)  // BR-256: closed (logged in or not), the link is done
        closeSendDialog()
        dialog.open()
    }

    // M3: the hint of the classic scanner (SendDialog.qml:103-105)
    function scanHint() {
        // Platurum (BR-616, F12): a Lightning wallet also pays offers
        return Daemon.currentWallet.isLightning
            ? qsTranslate('SendDialog', 'Scan an Invoice, an Offer, an Address, an LNURL, a PSBT or a Channel Backup')
            : qsTranslate('SendDialog', 'Scan an Invoice, an Address, an LNURL or a PSBT')
    }

    // M3: the classic camera (ScanDialog) for a recipient; the found text goes to onFound (if given, e.g. the
    // field of SendPage) and to dispatch(). For SendPage and for a scan action outside it.
    // onFound may belong to a page that left the stack while the camera was open (a link replaced it):
    // its failure must not lose the scanned text.
    function scanRecipient(onFound) {
        var dialog = app.scanDialog.createObject(app, { hint: scanHint() })
        dialog.onFoundText.connect(function(data) {
            dialog.close()
            if (onFound) {
                try {
                    onFound(data)
                } catch (e) {
                    console.log('M3: scanRecipient: the page of the scan is gone: ' + e)
                }
            }
            dispatch(data)
        })
        dialog.open()
        return dialog
    }

    // M3: the onDoPay handler of the classic InvoiceDialog factory (WalletMainView.qml:508-536 @ 4f36c4489),
    // moved into one function for both invoice screens; `invoicedialog` is the InvoicePage or InvoiceDialog
    // (payOnchain stores the txid in its broadcastTxid).
    function doPay(invoicedialog, invoice) {
        var lninvoiceButPayOnchain = false
        // Platurum (BR-193, plan lnurl-success D10): the address this app may pay to — none for an invoice whose service
        // sent an aes reply (QEInvoice.payableAddress), so «Pay on-chain instead?» is never offered for it
        if (invoice.invoiceType == Invoice.LightningInvoice && invoice.payableAddress) {
            // ln invoice with fallback
            // Platurum (BR-286, plan invoice-can-send v2 D3): the invoice's «Can send» (one channel's for an invoice
            // that cannot be split); BR-310 (plan pay-msat v1 D1): the amount and that figure compared in msat, by Python
            if (invoice.aboveLightningCanSend()) {
                lninvoiceButPayOnchain = true
            }
        }
        if (invoice.invoiceType == Invoice.OnchainInvoice) {
            payOnchain(invoicedialog, invoice)
        } else if (invoice.invoiceType == Invoice.LightningInvoice) {
            if (lninvoiceButPayOnchain) {
                var dialog = app.messageDialog.createObject(mainView, {
                    title: qsTranslate('WalletMainView', 'Insufficient balance to pay over Lightning. Pay on-chain instead?'),
                    yesno: true
                })
                dialog.accepted.connect(function() {
                    payOnchain(invoicedialog, invoice)
                })
                if (invoicedialog)
                    invoicedialog.paymentWindow = dialog  // BR-822 (plan v2 D6): as in payOnchain
                dialog.open()
            } else {
                console.log('About to pay lightning invoice')
                invoice.payLightningInvoice()
            }
        }
    }

    function showExport(data, helptext) {
        var dialog = exportTxDialog.createObject(app, {
            text: data[0],
            text_qr: data[1],
            text_help: helptext,
            text_warn: data[2]
                ? ''
                : [qsTranslate('WalletMainView', 'Warning: Some data (prev txs / "full utxos") was left out of the QR code as it would not fit.'),
                   qsTranslate('WalletMainView', 'This might cause issues if signing offline.'),
                   qsTranslate('WalletMainView', 'As a workaround, copy to clipboard or use the Share option instead.')].join(' '),
            tx_label: data[3]
        })
        dialog.open()
    }

    // Platurum (BR-847): `page` starts to send its payment to `address` (each press of «Pay...» in its window), `finalizer`
    // tells what becomes of it: another page with an amount typed for that address follows it (InvoicePage)
    signal paymentStarted(var page, string address, var finalizer)

    // Platurum (BR-887, track one-coin plan v2 D10): the payment windows that were opened, each with its invoice and its key
    property var _paymentWindows: []

    function payOnchain(invoicedialog, invoice) {
        // Platurum (BR-887): one payment window of an invoice at a time. Only a visible one counts: a closed window of a wallet
        // that does not send by itself is never destroyed, and a window closed while sending lives on until its outcome
        _paymentWindows = _paymentWindows.filter(function(w) { return !!w.window })
        if (_paymentWindows.some(function(w) {
                return w.window.visible && (w.invoice === invoice || (!!invoice.key && w.key === invoice.key)) })) {
            console.log('M3: payOnchain: a payment window of this invoice is open')
            return
        }
        // Platurum (BR-665, track send-outcome plan v2 D5 + check v1 N12): a wallet that signs and broadcasts by itself
        // (2FA included) gets the window that shows the outcome; known before the window is made
        var canComplete = !Daemon.currentWallet.isWatchOnly && Daemon.currentWallet.canSignWithoutCosigner
        // Platurum (BR-669, plan v2 D8): the label typed on the amount screen (InvoicePage's field, shown there for an
        // on-chain amount being entered) goes on into the window's field; else the URI's BIP21 `label` as before
        var pageLabel = invoicedialog && invoicedialog.m3InvoicePage === true && invoicedialog.labelFieldShown === true
        var dialog = confirmPaymentDialog.createObject(mainView, {
                address: invoice.address,
                // Platurum (BR-889): what a Lightning invoice asks on-chain: whole sat, never less than its amount
                satoshis: invoice.invoiceType === Invoice.LightningInvoice
                    ? invoice.onchainAmount
                    : invoice.amountOverride.isEmpty
                        ? invoice.amount
                        : invoice.amountOverride,
                message: invoice.message,
                // Platurum (BR-657, track labels plan v2 Р4 + Q1): the label field, prefilled by the amount screen's label
                // (BR-669) or the URI's BIP21 `label`
                labelShown: true,
                labelPrefill: pageLabel ? invoicedialog.takeLabel() : invoice.bip21Label,
                labelDefault: invoice.message,
                showsOutcome: canComplete
        })
        // Platurum (BR-822, track second-link plan v2 D6): the window keeps the page it pays for (and with it the invoice)
        // from before it opens: app.activeDialogs has it only when its opening animation is over, and a link in between
        // would take the page away
        if (invoicedialog)
            invoicedialog.paymentWindow = dialog
        _paymentWindows = _paymentWindows.concat([{ window: dialog, invoice: invoice, key: invoice.key }])
        // Platurum (BR-887): this window is off while its invoice is being paid from elsewhere, and stays off once it was paid
        dialog.invoicePaidElsewhere = Qt.binding(function() { return invoice.beingPaid === true })
        // Platurum (BR-884): the stored Lightning invoice takes the payment when its transaction is made (QETxFinalizer)
        var keepsInvoice = function() {
            if (invoice.invoiceType === Invoice.LightningInvoice)
                dialog.finalizer.invoiceKey = invoice.key
        }
        // a wallet that cannot complete the tx alone (watch-only, a co-signer): the window closes, as before
        dialog.accepted.connect(function() {
            // the window that shows the outcome sends by sendRequested only: an accept there never signs a tx it would
            // not broadcast (review 1 A-F5)
            if (canComplete)
                return
            dialog.finalizer.label = dialog.takeLabel()  // BR-657: set on the tx once its txid is final
            if (invoice.canSave)
                if (!invoice.saveInvoice())
                    return
            keepsInvoice()
            if (Daemon.currentWallet.isWatchOnly) {
                dialog.finalizer.saveOrShow()
            } else {
                dialog.finalizer.sign()
            }
        })
        // BR-665 (plan v2 D3, D5): «Pay...» of the window that stays; also the retry of the same signed tx after a refusal
        // (the finalizer decides: QETxFinalizer.signAndSend). An invoice that cannot be saved leaves the window as it was.
        dialog.sendRequested.connect(function() {
            if (dialog.turnedOff)  // BR-887
                return
            dialog.finalizer.label = dialog.takeLabel()  // BR-657: set on the tx once its txid is final
            if (invoice.canSave)
                if (!invoice.saveInvoice())
                    return
            keepsInvoice()
            // store txid in invoicedialog: its paymentUnderway() while the payment is under way (no more than that: empty
            // when the txid is known only after signing, still set after «No» — what was sent is the finalizer's sendState)
            invoicedialog.broadcastTxid = dialog.finalizer.finalizedTxid
            paymentStarted(invoicedialog, invoice.address, dialog.finalizer)
            dialog.finalizer.signAndSend()
        })
        // BR-665 (D5, check v1 N3, check-2 N6): the payment's page leaves when the tx was broadcast (under the window,
        // so «Close» lands where «Ok» of the old «Payment sent.» did) — a page still there; under another page it leaves
        // when it is reached (InvoicePage.close)
        dialog.finalizer.sendSucceeded.connect(function(txid) {
            try {
                if (invoicedialog && invoicedialog.m3InvoicePage === true)
                    invoicedialog.close()
            } catch (e) {
                console.log('M3: payOnchain: the payment page is gone')
            }
        })
        // BR-665 (D2, D5, check v1 E1, N4): the window is destroyed once it is closed and nothing runs any more; a window
        // closed while sending (detached) when its outcome arrives
        var gone = false
        var destroyLater = function() {
            if (gone)
                return
            gone = true
            Qt.callLater(function() { dialog.destroy() })
        }
        if (canComplete) {
            dialog.closed.connect(function() {
                if (dialog.finalizer.sendState !== 'sending')
                    destroyLater()
            })
            dialog.finalizer.sendStateChanged.connect(function() {
                if (!dialog.opened && dialog.finalizer.sendState !== 'sending')
                    destroyLater()
            })
        }
        dialog.open()
    }

    function createRequest(lightning, reuse_address) {
        var qamt = Config.unitsToSats(_request_amount)
        Daemon.currentWallet.createRequest(qamt, _request_description, _request_expiry, lightning, reuse_address)
    }

    function startSweep() {
        var dialog = sweepDialog.createObject(app)
        dialog.accepted.connect(function() {
            var finalizerDialog = confirmSweepDialog.createObject(mainView, {
                privateKeys: dialog.privateKeys,
                message: qsTranslate('WalletMainView', 'Sweep transaction'),
                showOptions: false,
                amountLabelText: qsTranslate('WalletMainView', 'Total sweep amount'),
                sendButtonText: Daemon.currentWallet.isWatchOnly
                    ? qsTranslate('WalletMainView', 'Sweep...')
                    : qsTranslate('WalletMainView', 'Sweep')
            })
            finalizerDialog.accepted.connect(function() {
                if (Daemon.currentWallet.isWatchOnly) {
                    var confirmdialog = app.messageDialog.createObject(mainView, {
                        title: qsTranslate('WalletMainView', 'Confirm Sweep'),
                        text: qsTranslate('WalletMainView', 'Current wallet is watch-only. You might not be able to spend from these addresses.\n\nAre you sure?'),
                        yesno: true
                    })
                    confirmdialog.accepted.connect(function() {
                        finalizerDialog.finalizer.send()
                        close()
                    })
                    confirmdialog.open()
                    return
                }
                console.log("Sending sweep transaction")
                finalizerDialog.finalizer.send()
            })
            finalizerDialog.open()
        })
        dialog.open()
    }

    PIResolver {
        id: piResolver
        wallet: Daemon.currentWallet

        onResolveError: (code, message) => {
            _endExternalLink()  // BR-256
            var dialog = app.messageDialog.createObject(app, {
                title: qsTranslate('WalletMainView', 'Error'),
                iconName: 'warning',
                text: message
            })
            dialog.closed.connect(function() {
                restartSendDialog()
            })
            dialog.open()
        }

        onInvoiceResolved: (pi) => {
            invoiceParser.fromResolvedPaymentIdentifier(pi)
        }

        onRequestResolved: (pi) => {
            requestDetails.fromResolvedPaymentIdentifier(pi)
        }

        // Platurum (BR-566, plan pay-parse v1 D5): a login link (LNURL-auth)
        onAuthRequested: (pi, message) => {
            openLnurlAuth(pi, message)
        }
    }

    RequestDetails {
        id: requestDetails
        wallet: Daemon.currentWallet
        onNeedsLNURLUserInput: {
            // M3: the dialog is loaded by URL and may be missing: SendPage is closed only once the dialog exists
            var dialog = lnurlWithdrawDialog ? lnurlWithdrawDialog.createObject(app, {
                requestDetails: requestDetails
            }) : null
            if (!dialog) {
                _endExternalLink()  // BR-256
                console.log('M3: LnurlWithdrawDialog unavailable')
                app.showScreenError()
                return
            }
            // BR-256: the withdrawal dialog is the link's page; closed (asked or cancelled), the link is done — while it
            // is still the link's window (BR-595, review round 1, A-F1)
            _linkWithdrawDialog = dialog
            dialog.closed.connect(function() {
                if (_linkWithdrawDialog === dialog) {
                    _linkWithdrawDialog = null
                    _endExternalLink()
                }
            })
            closeSendDialog()
            dialog.open()
        }
        onLnurlError: (code, message) => {
            // BR-595 (plan withdraw-wait v2 D10): a withdrawal's error that arrives after its window closed
            // ('lnurl_late') belongs to a link that window already ended — it never ends the link in progress now
            if (code !== 'lnurl_late')
                _endExternalLink()  // BR-256
            var dialog = app.messageDialog.createObject(app, {
                title: qsTranslate('WalletMainView', 'Error'),
                iconName: 'warning',
                text: message
            })
            dialog.open()
        }
    }

    // Platurum (BR-822, track second-link plan v2 D1, D7, D8): the invoice object of ONE invoice page (_showInvoice), by the
    // door the page was opened by: from the list of invoices (openInvoice), or a link / an input (_openParsedInvoice)
    Component {
        id: savedInvoice
        Invoice {
            readonly property bool fromLink: false
            wallet: Daemon.currentWallet
        }
    }
    Component {
        id: linkInvoice
        InvoiceParser {
            readonly property bool fromLink: true
            wallet: Daemon.currentWallet
            // (no end of the link in progress: the link of this page was over when the page stood)
            onInvoiceCreateError: (code, message) => {
                var msg = qsTranslate('WalletMainView', 'Cannot save invoice') + ': ' + message
                var dialog = app.messageDialog.createObject(app, {
                    text: msg
                })
                dialog.open()
            }
        }
    }

    // parses every link and input; a valid invoice goes on into the object of its page at once (BR-822)
    InvoiceParser {
        id: invoiceParser
        wallet: Daemon.currentWallet
        onValidationError: (code, message) => {
            _endExternalLink()  // BR-256
            var dialog = app.messageDialog.createObject(app, {
                title: qsTranslate('WalletMainView', 'Error'),
                iconName: 'warning',
                text: message
            })
            dialog.closed.connect(function() {
                restartSendDialog()
            })
            dialog.open()
        }
        onValidationWarning: (code, message) => {
            if (code == 'no_channels') {
                // BR-256: no end of the link here: the parser goes on with validationSuccess (qeinvoice.py), whose
                // page ends it when it stands
                var dialog = app.messageDialog.createObject(app, {
                    text: message
                })
                dialog.closed.connect(function() {
                    restartSendDialog()
                })
                dialog.open()
                // TODO: ask user to open a channel, if funds allow
                // and maybe store invoice if expiry allows
            }
        }
        onValidationSuccess: {
            // M3: InvoicePage
            _openParsedInvoice()
        }
        onLnurlError: (code, message) => {
            _endExternalLink()  // BR-256
            var dialog = app.messageDialog.createObject(app, {
                title: qsTranslate('WalletMainView', 'Error'),
                iconName: 'warning',
                text: message
            })
            dialog.open()
        }
    }

    // Platurum (BR-616): a BOLT12 offer the wallet can pay; BR-676 (track lnurl-pay-page plan v2 D8): an LNURL-pay
    // request (a Lightning address, an LNURL). A Connections, not a handler on InvoiceParser: the stand-in parsers of the
    // scenes that load this file have no such signals (ignoreUnknownSignals)
    Connections {
        target: invoiceParser
        ignoreUnknownSignals: true
        function onOfferResolved(pi) {
            openOfferPage(pi)
        }
        function onLnurlPayResolved(pi) {
            openLnurlPayPage(pi)
        }
    }

    Bitcoin {
        id: bitcoin
    }

    Connections {
        target: Daemon
        function onWalletLoaded() {
            if (!Daemon.currentWallet) {  // wallet got deleted
                app.stack.replaceRoot('Wallets.qml')
                return
            }
            infobanner.hide() // start hidden when switching wallets
        }
    }

    Connections {
        target: app
        function onPendingIntentChanged() {
            if (app.pendingIntent) {
                _takeExternalLink()
            }
        }
    }

    Connections {
        target: Daemon.currentWallet
        function onRequestCreateSuccess(key) {
            openRequest(key)
        }
        function onRequestCreateError(error) {
            console.log(error)
            var dialog = app.messageDialog.createObject(app, {
                title: qsTranslate('WalletMainView', 'Error'),
                iconName: 'warning',
                text: error
            })
            dialog.open()
        }
        function onOtpRequested() {
            console.log('OTP requested')
            var dialog = otpDialog.createObject(mainView)
            // BR-665 (plan v2 D1): closed before a code was sent — the signing that asked for it is over (the payment
            // window back to «Pay...»); no-op for a signing that gave no way back
            dialog.rejected.connect(function() {
                Daemon.currentWallet.cancelOtp()
            })
            dialog.open()
        }
        function onBroadcastFailed(txid, code, message) {
            var dialog = app.messageDialog.createObject(app, {
                title: qsTranslate('WalletMainView', 'Error'),
                iconName: 'warning',
                text: message
            })
            dialog.open()
        }
        // Platurum (BR-503): a failed payment is told ONCE, by this error dialog, wherever the user is (main.qml no
        // longer shows its snackbar as well): the dialog opens above any open dialog (Swap's, which stays open when
        // its payment fails, included), where the snackbar, an item of the window, would lie under it unseen
        function onPaymentFailed(invoice_id, message) {
            var dialog = app.messageDialog.createObject(app, {
                title: qsTranslate('WalletMainView', 'Error'),
                iconName: 'warning',
                text: message ? message : qsTranslate('WalletMainView', 'Payment failed')
            })
            dialog.open()
        }
        function onBalanceChanged() {
            // ln low reserve warning
            if (Daemon.currentWallet.isLowReserve) {
                var message = [
                    qsTranslate('WalletMainView', 'You do not have enough on-chain funds to protect your Lightning channels.'),
                    qsTranslate('WalletMainView', 'You should have at least %1 on-chain in order to be able to sweep channel outputs.').arg(m3.isolated(Config.formatSats(Config.lnUtxoReserve) + ' ' + Config.baseUnit))
                ].join(' ')
                infobanner.show(message, function() {
                    var dialog = app.messageDialog.createObject(app, {
                        text: message + '\n\n' + qsTranslate('WalletMainView', 'Do you want to perform a swap?'),
                        yesno: true
                    })
                    dialog.accepted.connect(function() {
                        app.startSwap()
                    })
                    dialog.open()
                })
            } else {
                infobanner.hide()
            }
        }
    }

    // M3: the Material 3 dialogs of receiving, loaded by URL (null and the error in the log when a file
    // cannot be loaded: a defect in one of them must not break this file); each dialog sizes itself and
    // destroys itself on close. The receive page is ReceivePage.qml, loaded by openRequest().
    readonly property Component receiveDetailsDialog: _loadPage(Qt.resolvedUrl('ReceiveRequestDialog.qml'))

    // M3: the Material 3 ConfirmTxDialog (same API as the classic one)
    Component {
        id: confirmPaymentDialog
        ConfirmTxDialog {
            id: _confirmPaymentDialog
            title: qsTranslate('WalletMainView', 'Confirm Payment')
            finalizer: TxFinalizer {
                wallet: Daemon.currentWallet
                canRbf: true
                onFinished: (signed, saved, complete) => {
                    if (!complete) {
                        var msg
                        if (wallet.isWatchOnly) {
                            // tx created in watchonly wallet. Show QR for signer(s)
                            if (wallet.isMultisig) {
                                msg = qsTranslate('WalletMainView', 'Transaction created. Present this QR code to one of the co-cigners or signing devices')
                            } else {
                                msg = qsTranslate('WalletMainView', 'Transaction created. Present this QR code to the signing device')
                            }
                        } else {
                            if (signed) {
                                msg = qsTranslate('WalletMainView', 'Transaction created and partially signed by this wallet. Present this QR code to the next co-signer')
                            } else {
                                msg = qsTranslate('WalletMainView', 'Transaction created but not signed by this wallet yet. Sign the transaction and present this QR code to the next co-signer')
                            }
                        }
                        showExport(getSerializedTx(), msg)
                        _confirmPaymentDialog.destroy()
                    } else if (!_confirmPaymentDialog.showsOutcome) {
                        _confirmPaymentDialog.destroy()
                    }
                    // BR-665 (plan v2 D2, check v1 E1): the window that shows the outcome stays — payOnchain destroys it
                }
                onSignError: (message) => {
                    var dialog = app.messageDialog.createObject(mainView, {
                        title: qsTranslate('WalletMainView', 'Error'),
                        text: [qsTranslate('WalletMainView', 'Could not sign tx'), message].join('\n\n'),
                        iconName: 'warning'  // M3: resolved here, not in the dialog
                    })
                    dialog.open()
                }
            }

            // TODO: lingering confirmPaymentDialogs can raise exceptions in
            // the child finalizer when currentWallet disappears, but we need
            // it long enough for the finalizer to finish..
            // onClosed: destroy()
        }
    }

    // M3: the Material 3 ConfirmTxDialog (same API as the classic one)
    Component {
        id: confirmSweepDialog
        ConfirmTxDialog {
            id: _confirmSweepDialog

            property string privateKeys
            title: qsTranslate('WalletMainView', 'Confirm Sweep')
            satoshis: MAX
            finalizer: SweepFinalizer {
                wallet: Daemon.currentWallet
                canRbf: true
                privateKeys: _confirmSweepDialog.privateKeys
            }
        }
    }

    readonly property Component lnurlWithdrawDialog: _loadPage(Qt.resolvedUrl('LnurlWithdrawDialog.qml'))

    // Platurum (BR-567): the login window of a LNURL-auth link (openLnurlAuth)
    readonly property Component lnurlAuthDialog: _loadPage(Qt.resolvedUrl('LnurlAuthDialog.qml'))

    Component {
        id: otpDialog
        OtpDialog {
            onClosed: destroy()
        }
    }

    // M3: the Material 3 ExportTxDialog (same API as the classic one)
    Component {
        id: exportTxDialog
        ExportTxDialog {
            onClosed: destroy()
        }
    }

    Component {
        id: sweepDialog
        SweepDialog {
            onClosed: destroy()
        }
    }

    // M3: a link that started the app is taken once the root is on the stack: an invoice opens as a page,
    // and StackView refuses a push while it is still completing the push of the root that holds this flow
    function _takeStartupIntent() {
        if (app.pendingIntent) {
            _takeExternalLink()
        }
    }

    Component.onCompleted: {
        console.log("WalletMainView completed: ", Daemon.currentWallet.name)
        Qt.callLater(_takeStartupIntent)
    }
}
