import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

import ".."
import "../controls"

// The window of a computer (m3.desktop; main.qml loads this file only there, as app.shell). A wide window (m3.wide) has the
// navigation, the section and the right pane side by side; a narrower one is laid out as on a phone.
// The right pane is the ONE StackView of the app (app.stack, placed by main.qml at `pane`), with the pages a phone opens
// over the section. The section is the body of the root page (M3Page.listBody), which moves here by its `parent` and back:
// nothing is made anew when the window crosses the threshold. While nothing is open, the right pane shows the page that
// rests there (restPane).
// Also here, of any window of a computer: Esc, the question before what was typed is lost, the second click of a double one.
Item {
    id: shell

    readonly property var stack: app.stack
    // the whole window: its bar (app.header, whose z is 1) and what is under the bar are the children of this item
    readonly property Item _window: app.header.parent
    // what is on the screen is no longer what it was: another page is on top, or a window or a menu closes (M3DialogBase,
    // M3Menu tell)
    signal viewChanged()

    // ---------------------------------------------------------------- sizes
    readonly property bool expanded: m3.wide && app.width >= 1440 * m3.textScale
    readonly property real navWidth: !m3.wide ? 0 : expanded ? 240 : 80
    // the part of the window that the system keeps nothing of at the sides (all of it, as a rule)
    readonly property real _left: app.contentItem.x
    readonly property real _width: app.contentItem.width
    readonly property real _room: _width - navWidth
    readonly property real paneWidth: !m3.wide ? app.width : Math.round(Math.min(880, _room - 360,
        Math.max(0.56 * _room, Math.min(640, _room - 440))))
    readonly property real listWidth: m3.wide ? _room - paneWidth : 0
    // the right pane, in the coordinates of the window (app.pane): at the end, the left in the mirrored app
    readonly property rect pane: Qt.rect(!m3.wide ? 0 : m3.rtl ? _left : _left + _width - paneWidth, 0, paneWidth, app.height)
    // the section with its bar, in the same coordinates
    readonly property real listX: _left + (m3.rtl ? paneWidth : navWidth)
    readonly property real listBarHeight: listBar.height

    // ---------------------------------------------------------------- the section
    // the root of the stack while its body stands here: null in a narrow window
    property var root: null
    property Item _home: null
    readonly property bool _walletRoot: root !== null && root.m3WalletRoot === true
    function _place() {
        var page = m3.wide && stack.depth > 0 ? stack.get(0) : null
        if (page && !page.listBody)
            page = null
        if (page === root)
            return
        var focused = app.activeFocusItem
        var body = root ? root.listBody : null
        if (body && _home)
            body.parent = _home
        root = page
        _home = page ? page.listBody.parent : null
        if (page) {
            body = page.listBody
            body.parent = listHost
        }
        // a field that was being typed into goes on (the panes are scopes of the focus)
        if (body && focused && app.activeFocusItem !== focused && _isIn(focused, body))
            focused.forceActiveFocus(Qt.OtherFocusReason)
        _takeRest()
    }
    function _isIn(item, ancestor) {
        for (; item; item = item.parent)
            if (item === ancestor)
                return true
        return false
    }
    Connections {
        target: m3
        function onWideChanged() { shell._place() }
    }
    Connections {
        target: shell.stack
        function onDepthChanged() { shell._place() }
        function onCurrentItemChanged() {
            shell._place()
            shell._watch(shell.stack.currentItem)
            shell._supersede()
            shell.viewChanged()
        }
    }
    Component.onCompleted: _place()

    // the person chose a section: what was only looked at goes, what was started stays
    function openSection(index) {
        _closeViews()
        root.openSection(index)
    }

    M3NavigationRail {
        id: navigation
        objectName: 'shellNavigation'
        parent: shell._window
        z: 1
        visible: m3.wide
        x: shell._left + (m3.rtl ? shell._width - width : 0)
        width: shell.navWidth
        height: app.height
        expanded: shell.expanded
        model: shell.root ? shell.root.navModel : []
        currentIndex: shell.root ? shell.root.currentTab : -1
        onActivated: (index) => {
            shell.source = 'list'
            shell.openSection(index)
        }
    }

    M3Page {
        id: listPane
        objectName: 'shellList'
        parent: shell._window
        z: 1
        visible: m3.wide
        x: shell.listX
        width: shell.listWidth
        height: app.height
        header: M3TopAppBar {
            id: listBar
            objectName: 'shellListBar'
            title: shell.root && shell.root.title ? shell.root.title
                : Daemon.currentWallet ? Daemon.currentWallet.name : ''
            subtitle: shell.root && shell.root.subtitle ? shell.root.subtitle : ''
            onOverflowClicked: app.openM3Menu()
        }
        Item {
            id: listHost
            anchors.fill: parent
            clip: true
        }
    }

    Rectangle {
        parent: shell._window
        z: 2
        visible: m3.wide
        x: shell.listX + (m3.rtl ? -width : shell.listWidth)
        width: 1
        height: app.height
        color: m3.outlineVariant
    }

    // ---------------------------------------------------------------- what rests in the right pane
    readonly property bool resting: m3.wide && stack.depth <= 1
    readonly property bool _wallet: _walletRoot && Daemon.currentWallet !== null
    readonly property string _rest: root === null ? '' : !_wallet ? 'about'
        : root.currentTab === 2 || Daemon.currentWallet.historyModel.count === 0 ? 'balance' : 'history'
    // it follows after the event: the first operation of a wallet comes with the history half read, and the page that
    // gets in view here reads it, too
    property string rest: ''
    on_RestChanged: Qt.callLater(_takeRest)
    function _takeRest() {
        rest = _rest
    }
    readonly property string restTitle: rest === 'history' ? qsTranslate('WalletMainView', 'History')
        : rest === 'balance' ? qsTranslate('BalanceDetails', 'Wallet balance')
        : aboutLoader.item ? aboutLoader.item.title : ''
    // made when first shown, then kept with their scroll position: also under an open page and in a narrow window
    property bool _historyMade: false
    property bool _balanceMade: false
    onRestingChanged: _makeRest()
    onRestChanged: _makeRest()
    function _makeRest() {
        if (!resting)
            return
        if (rest === 'history')
            _historyMade = true
        else if (rest === 'balance')
            _balanceMade = true
    }
    M3Page {
        id: restPane
        objectName: 'shellRest'
        // over the empty root of the stack, under the notice of the window
        parent: app.contentItem
        visible: shell.resting
        z: 1
        x: shell.pane.x - shell._left
        y: shell.stack.y
        width: shell.paneWidth
        height: shell.stack.height
        Loader {
            anchors.fill: parent
            active: shell._historyMade && Daemon.currentWallet !== null
            visible: shell.rest === 'history'
            sourceComponent: Component { HistoryTab {} }
        }
        Loader {
            id: balanceLoader
            property bool renewed: false   // another wallet: made again
            anchors.fill: parent
            active: shell._balanceMade && Daemon.currentWallet !== null && !renewed
            visible: shell.rest === 'balance'
            sourceComponent: Component { BalanceDetailsPage { atRest: true } }
        }
        Loader {
            id: aboutLoader
            anchors.fill: parent
            active: shell.resting && shell.rest === 'about'
            sourceComponent: Component { AboutPage { atRest: true } }
        }
    }

    // ---------------------------------------------------------------- the place of a new page
    // where the person acts: in 'list' (the section, the navigation) or in 'pane'. The last press or the last move of the
    // focus tells; a window over them changes nothing, nor does the focus that comes back when it closes
    property string source: 'list'
    property bool _overlaid: false      // the focus was in a window over the panes
    readonly property Item _focusItem: app.activeFocusItem
    on_FocusItemChanged: {
        if (!_focusItem)
            return
        if (_isIn(_focusItem, Overlay.overlay)) {
            _overlaid = true
            return
        }
        var pane = _isIn(_focusItem, listPane) || _isIn(_focusItem, navigation) ? 'list'
            : _isIn(_focusItem, stack) || _isIn(_focusItem, app.header) || _isIn(_focusItem, restPane) ? 'pane' : ''
        if (pane && !_overlaid)
            source = pane
        if (pane)
            _overlaid = false
    }
    Item {
        parent: shell._window
        anchors.fill: parent
        z: 4
        PointHandler {
            onActiveChanged: {
                if (!active)
                    return
                var x = point.scenePosition.x
                shell.source = x >= shell.pane.x && x < shell.pane.x + shell.pane.width ? 'pane' : 'list'
                shell._overlaid = false
            }
        }
    }

    // The page that shows an invoice, an offer or a request to pay, until it is paid, sent or expired
    function _isUnfinishedPayment(page) {
        if (page.m3InvoicePage === true) {
            var invoice = page.invoice
            if (_lost(page) || !invoice || invoice.status == Invoice.Paid || invoice.status == Invoice.Unconfirmed)
                return false
            return invoice.shownExpired !== true || page.paymentUnderway()
        }
        return (page.m3OfferPayPage === true || page.m3LnurlPayPage === true) && page.finished !== true
    }
    // what the person started and has not ended: no action from elsewhere takes the page away
    function isStarted(page) {
        return !!page && (page.stays === true || page.holdsInput === true || _isUnfinishedPayment(page))
    }
    // the uppermost started page of the stack: its index, 0 when there is none
    function _lastStarted() {
        for (var i = stack.depth - 1; i > 0; i--)
            if (isStarted(stack.get(i)))
                return i
        return 0
    }
    function _indexOf(page) {
        for (var i = stack.depth - 1; i >= 0; i--)
            if (stack.get(i) === page)
                return i
        return -1
    }
    // the pages above the one at `index` go
    function _uncover(index) {
        if (index + 1 < stack.depth)
            stack.pop(stack.get(index), StackView.Immediate)
    }
    function _closeViews() {
        _uncover(_lastStarted())
    }

    // «Send» of the section: one payment is made at a time, so the page of one that was started is shown instead of another
    // one: what was only looked at over it goes. Something else that was started over it stays, and that is shown
    function openSend(flow) {
        var started = _lastStarted()
        for (var i = stack.depth - 1; i > 0; i--) {
            var page = stack.get(i)
            if (_isUnfinishedPayment(page) || (page.m3SendPage === true && (page.holdsInput || i > started))) {
                _uncover(Math.max(i, started))
                if (stack.currentItem.m3SendPage === true)
                    stack.currentItem.restart()   // the cursor in its field
                return
            }
        }
        flow.openSendDialog()
    }

    // PaymentFlow has one object for the invoice of a link, a text or a scan, and one for those of «Invoices». It says so
    // when it takes another invoice, an offer or an LNURL request (invoiceChanged; to save the invoice is no such change).
    // From then on the pages it had are not of the invoice they were opened for: they would show the recipient of the new
    // one with the amount typed for the old one, and their field would write that amount into the new one, whenever its
    // text is laid out again: the focus leaves it, the window is resized. So, wherever they are - on top, under other
    // pages, on their way out -, they write nothing more (InvoicePage._isOwnInvoice), show nothing once another page is on
    // top, and close when they are reached (InvoicePage.superseded).
    // Needed as long as the pages share the object: once each page of an invoice has its own, this goes, with _lost()
    property QtObject _parsed: null
    property QtObject _saved: null
    function _watch(page) {
        if (!page || page.m3InvoicePage !== true)
            return
        if (page.flow && page.invoice === page.flow.invoiceParser)
            _parsed = page.invoice
        else
            _saved = page.invoice
    }
    Connections {
        target: shell._parsed
        function onInvoiceChanged() { shell._disown(shell._parsed) }
    }
    Connections {
        target: shell._saved
        function onInvoiceChanged() { shell._disown(shell._saved) }
    }
    function _disown(invoice) {
        for (var i = 0; i < stack.children.length; i++) {
            var page = stack.children[i]
            if (page.m3InvoicePage === true && page.invoice === invoice) {
                page._ownTaken = true
                page._ownType = -2   // no type of an invoice
            }
        }
        _supersede()
    }
    function _lost(page) {
        return page.m3InvoicePage === true && page._ownType === -2
    }
    function _supersede() {
        for (var i = 0; i < stack.children.length; i++) {
            var page = stack.children[i]
            if (_lost(page) && page !== stack.currentItem)
                page.superseded = true
        }
    }

    // The page whose place the page of `component` takes, with all above it (app.stackPage): null: it goes on top.
    // `component` may also be a page made already (app.makePage); `asked`: the page its caller names, or null.
    function targetFor(component, asked) {
        if (!m3.wide)
            return asked
        var is = function(mark, file) {
            return component[mark] === true || (!!component.url && String(component.url).endsWith('/' + file))
        }
        // the pages of a payment: PaymentFlow knows
        if (is('m3SendPage', 'SendPage.qml') || is('m3InvoicePage', 'InvoicePage.qml')
                || is('m3OfferPayPage', 'OfferPayPage.qml') || is('m3LnurlPayPage', 'LnurlPayPage.qml'))
            return asked
        var started = _lastStarted()
        if (is('m3ReceivePage', 'ReceivePage.qml')) {
            // one page of a request at a time
            for (var i = stack.depth - 1; i > started; i--)
                if (stack.get(i).m3ReceivePage === true)
                    return stack.get(i)
        } else if (asked && (source === 'pane' || _indexOf(asked) > started)) {
            return asked
        }
        if (source === 'pane')
            return null
        return started + 1 < stack.depth ? stack.get(started + 1) : null
    }

    // ---------------------------------------------------------------- closing
    // the page on top closes: Esc, the arrow of its bar and «back» do the same (app.closePage)
    function closePage() {
        if (stack.depth <= 1)
            return
        var page = stack.currentItem
        if (page.handleBack && page.handleBack())
            return
        var close = function() {
            if (shell.stack.depth > 1 && shell.stack.currentItem === page)
                shell.stack.pop(m3.wide ? StackView.Immediate : StackView.PopTransition)
        }
        if (page.holdsInput === true)
            _ask(qsTr('Close? Changes will not be saved.'), close)
        else
            close()
    }
    function _ask(question, then) {
        var dialog = app.messageDialog.createObject(app, { title: question, yesno: true })
        dialog.accepted.connect(then)
        dialog.open()
    }
    Shortcut {
        enabled: shell.stack.depth > 1
        sequences: ['Escape', 'Alt+Left']
        autoRepeat: false
        onActivated: {
            if (app.activeDialogs.length === 0)
                shell.closePage()
        }
    }

    // The second click of a double one: what is under it may be something else already, in the pane or in the section. For
    // as long as it can come, a click on them does nothing
    Timer {
        id: freshView
        interval: Application.styleHints.mouseDoubleClickInterval
    }
    onViewChanged: freshView.restart()
    MouseArea {
        objectName: 'shellGuard'
        parent: shell._window
        z: 3
        anchors.fill: parent
        visible: freshView.running
        acceptedButtons: Qt.AllButtons
    }

    // ---------------------------------------------------------------- another wallet
    // `then` loads it; the pages of this one close when it is there. Or `then` gives this one another name, typed on the page
    // `naming`: that closes it, too, and the name is not lost
    function leaveWallet(then, naming) {
        for (var i = 1; i < stack.depth; i++) {
            var page = stack.get(i)
            if (page.holdsInput === true && page !== naming) {
                _ask(naming ? qsTr('Rename the wallet? What you typed on other pages will be lost.')
                    : qsTr('Open another wallet? What you typed will be lost.'), then)
                return
            }
        }
        then()
    }
    Connections {
        target: Daemon
        function onWalletLoaded() {
            balanceLoader.renewed = true
            balanceLoader.renewed = false
            if (!Daemon.currentWallet || shell.stack.depth === 0)
                return
            shell.stack.pop(null, StackView.Immediate)
            // the list of wallets as the root makes room only while it is on top, and it may have been asked before
            if (shell.stack.currentItem.objectName === 'Wallets')
                shell.stack.replaceRoot('WalletMainView.qml')
        }
    }
}
