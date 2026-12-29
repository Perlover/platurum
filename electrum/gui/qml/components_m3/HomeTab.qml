import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

import "controls"

// Wallet tab: balance card, Receive / Scan QR code / Send (BR-565), network state chips, the last operations ("Recent").
// repeats: components/controls/BalanceSummary.qml:17-24, :34, :131-145, :147-152, :154-187 (balances,
// what is shown while offline or synchronizing, tap -> BalanceDetails, refresh events) @ 4f36c4489;
// components/WalletMainView.qml:260-291 (Receive / Send and their long presses, as the shell placeholder) @ 4f36c4489;
// components/main.qml:214-241 (the network indicators of the classic header: testnet, gossip progress,
// connection / synchronization / lagging server / chain fork / proxy, with the conditions of
// components/controls/OnchainNetworkStatusIndicator.qml:10-14 and LightningNetworkStatusIndicator.qml:7-12)
// @ 4f36c4489; components/History.qml:94-103, :169-176 (empty note, model refresh) @ 4f36c4489.
Item {
    id: root

    property QtObject paymentFlow

    // compact layout of the balance card below 360 dp (folded Fold at a large display size)
    readonly property bool _narrow: width < 360

    // --- balances: strings computed on events, as BalanceSummary (formatSats is a call, not a binding)
    property string formattedConfirmedBalance
    property string formattedTotalBalance
    property string formattedTotalBalanceFiat
    property string formattedLightningBalance
    // Platurum (BR-273, plan amounts-tile D2): the «Can send» / «Can receive» figures of the Lightning part, from the same
    // snapshot as the windows «Can send» / «Can receive» (their totals), on the same events as the balance
    property string formattedLightningCanSend
    property string formattedLightningCanReceive
    // Platurum (BR-540, plan receive-parts-ui v1 D1-D3): the «↙» figure is M («in parts up to ≈ M»,
    // lightningCanReceiveParts) — the same figure as the windows «Lightning» and «Wallet balance» and the Channels tab;
    // m3.approxPrefix while M is above the one-payment figure X (an estimate), '' when M = X (one channel)
    property string formattedLightningCanReceiveApprox
    // Platurum (BR-295, design fiat-tiles v2 §2.1, §2.2): the fiat value of each part — Python's string (QEFX.fiatValue,
    // the call of the total's fiat value); '' while fiat is off, without a rate and for a part at 0: no fiat in that part
    property string formattedConfirmedFiat
    property string formattedLightningFiat
    // Platurum (BR-312): the fiat value of the «↗ can send» / «↙ can receive» figures of the Lightning part — the same
    // call, under the same condition as a part's ('' = none: fiat off, no rate, the figure at an exact 0)
    property string formattedLightningCanSendFiat
    property string formattedLightningCanReceiveFiat
    // Platurum (BR-560, plan home-pending v1 D1, D2): the «🕒» row of the on-chain part — the wallet's coins not confirmed
    // yet (QEWallet.unconfirmedBalance: u of the core's get_balance, the figure of the line «Not confirmed yet» of the
    // window «On-chain» the part opens); '' while there are none: no row. Its fiat value as a row's of the Lightning part
    property string formattedOnchainPending
    property string formattedOnchainPendingFiat
    // BR-295 (design v2 §3, variant 2): fiat is on and a part holds money — a fiat value is due in the parts (shown once
    // the rate is known). Only then the grid below may stack the parts for it: fiat off or both parts at 0 — as before.
    // BR-312: also when only «↗» or «↙» is not 0 (both balances at 0, an incoming channel's capacity)
    property bool partsFiatDue

    function setBalances() {
        if (!Daemon.currentWallet)
            return
        root.formattedConfirmedBalance = Config.formatSats(Daemon.currentWallet.confirmedBalance)
        root.formattedTotalBalance = Config.formatSats(Daemon.currentWallet.totalBalance)
        root.formattedLightningBalance = Config.formatSats(Daemon.currentWallet.lightningBalance)
        root.formattedLightningCanSend = Config.formatSats(Daemon.currentWallet.lightningCanSend)
        root.formattedLightningCanReceive = Config.formatSats(Daemon.currentWallet.lightningCanReceiveParts)
        // (both read as objects first: a wallet object without them leaves no «≈» and the rest of this function runs)
        var parts = Daemon.currentWallet.lightningCanReceiveParts
        var one = Daemon.currentWallet.lightningCanReceive
        root.formattedLightningCanReceiveApprox = parts && one && parts.satsInt > one.satsInt ? m3.approxPrefix : ''
        // BR-295: the parts' fiat values and the total's «≈» — on the same events and in the same moment as the total's
        // value; QML only reads the amounts' isEmpty and glues «≈» (BR-292: no arithmetic on amounts here)
        var fiatShown = Daemon.fx.enabled && Daemon.fx.rateKnown
        var onchain = Daemon.currentWallet.confirmedBalance
        var lightning = Daemon.currentWallet.lightningBalance
        root.formattedConfirmedFiat = fiatShown && !onchain.isEmpty ? Daemon.fx.fiatValue(onchain, false) : ''
        root.formattedLightningFiat = fiatShown && !lightning.isEmpty ? Daemon.fx.fiatValue(lightning, false) : ''
        var canSend = Daemon.currentWallet.lightningCanSend
        var canReceive = Daemon.currentWallet.lightningCanReceiveParts   // BR-540: the fiat value of M
        root.formattedLightningCanSendFiat = fiatShown && !canSend.isEmpty ? Daemon.fx.fiatValue(canSend, false) : ''
        root.formattedLightningCanReceiveFiat = fiatShown && !canReceive.isEmpty ? Daemon.fx.fiatValue(canReceive, false) : ''
        // BR-560 (plan home-pending v1 D2): the «🕒» row — read as an object first (as BR-540's): a wallet object
        // without it shows no row and the rest of this function runs. The total above stays the confirmed figures
        var pending = Daemon.currentWallet.unconfirmedBalance
        var pendingShown = !!pending && !pending.isEmpty
        root.formattedOnchainPending = pendingShown ? Config.formatSats(pending) : ''
        root.formattedOnchainPendingFiat = fiatShown && pendingShown ? Daemon.fx.fiatValue(pending, false) : ''
        root.partsFiatDue = Daemon.fx.enabled
            && (!onchain.isEmpty || !lightning.isEmpty || !canSend.isEmpty || !canReceive.isEmpty || pendingShown)
        if (Daemon.fx.enabled) {
            // BR-295 (design v2 §2.4): «≈» before the total's value, as the parts' — only with a rate and a total not 0
            // (an exact 0 is not «about 0»: «0.00 EUR»; without a rate «No data EUR», both as before)
            var approx = fiatShown && !Daemon.currentWallet.totalBalance.isEmpty
            root.formattedTotalBalanceFiat = (approx ? '\u2248\u00a0' : '')
                + Daemon.fx.fiatValue(Daemon.currentWallet.totalBalance, false)
        }
    }

    readonly property bool _lightning: Daemon.currentWallet !== null && Daemon.currentWallet.isLightning
    readonly property bool _synchronizing: Daemon.currentWallet !== null && Daemon.currentWallet.synchronizing
    // as BalanceSummary: the figures are hidden while offline or synchronizing
    readonly property bool _showBalance: !_synchronizing && Network.isConnected
    // what is shown instead of the figures (also the accessible name then)
    readonly property string _balanceStateText: Network.isConnected
        ? (Daemon.currentWallet ? Daemon.currentWallet.synchronizingProgress : '')
        : Network.serverStatus

    // the payment flow is busy with a recipient (a scanned string resolving: a Lightning address, LNURL — the network,
    // seconds). Send and Scan QR code (BR-565) are offered only while it is not; BR-583: Scan QR code shows the busy
    // knot meanwhile
    readonly property bool _resolving: !!paymentFlow
        && (paymentFlow.invoiceParser.busy || paymentFlow.piResolver.busy || paymentFlow.requestDetails.busy)
    readonly property bool _sendReady: !!paymentFlow && !_resolving

    // --- network state, as the classic header indicators
    readonly property bool _connected: Network.isConnected
    readonly property bool _lagging: _connected && Network.isLagging
    readonly property bool _fork: _connected && Network.chaintips > 1
    readonly property bool _proxy: _connected && Network.proxy.enabled
    // Platurum (BR-17): the core's estimate of the map's sync (QENetwork.gossipSyncProgress); -1: no number
    readonly property int _gossipProgress: Network.gossipSyncProgress

    // --- history model (shared with the History tab), lazy: see HistoryTab.qml
    readonly property QtObject backingModel: Daemon.currentWallet ? Daemon.currentWallet.historyModel : null
    property QtObject _initializedModel: null
    readonly property bool modelReady: backingModel !== null && _initializedModel === backingModel
    readonly property int recentCount: 5
    // Platurum: in a wide window the History itself rests beside this tab while no page is open there
    readonly property bool _recentShown: modelReady && backingModel.count > 0
        && !(m3.wide === true && app.shell && app.shell.resting)

    function initModel() {
        if (!backingModel)
            return
        backingModel.initModel()
        _initializedModel = backingModel
    }

    function showHistoryTab() {
        var walletRoot = app.stack.getRoot()
        if (m3.wide === true)
            app.shell.openSection(2)
        else if (walletRoot && walletRoot.m3WalletRoot)
            walletRoot.currentTab = 2
    }

    Flickable {
        id: flick
        anchors.fill: parent
        contentHeight: column.implicitHeight + 2 * m3.space16
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: column
            y: m3.space16
            width: Math.min(parent.width, m3.maxContentWidth) - 2 * m3.screenMargin(parent.width)
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: m3.space16

            // ---------------------------------------------------------------- balance card
            M3Card {
                id: balanceCard
                objectName: 'homeBalanceCard'
                Layout.fillWidth: true
                color: m3.primaryContainer
                contentColor: m3.primaryContainerOn
                radius: m3.radiusXL
                padding: root._narrow ? m3.space16 : m3.space24
                // Platurum (BR-164, design 4.1): the card's tap is the button cardTap under the content (below), not
                // M3Card's own handler — a tap on a part goes to the part's button only; the pressed layer of the card
                // is drawn here, by that button
                background: Rectangle {
                    color: m3.primaryContainer
                    radius: m3.radiusXL
                    Rectangle {
                        anchors.fill: parent
                        radius: parent.radius
                        visible: cardTap.down
                        color: Qt.rgba(m3.primaryContainerOn.r, m3.primaryContainerOn.g, m3.primaryContainerOn.b,
                                       m3.statePressed)
                    }
                }

                // Platurum (BR-164, plan explain-next D8''): the card's ONE content child (a Pane sizes to its content only
                // with one): this plain item, holding the column and the card's tap — the button cardTap under the
                // column, over the whole card with its padding. The item takes no press, so the parts' buttons (in the
                // column) get theirs first and every other press falls to cardTap. A swipe up or down that starts on
                // the card opens nothing (M3SwipeGuard, BR-72; the containment mask of M3ListItem, BR-76)
                Item {
                    width: parent.width
                    implicitHeight: cardColumn.implicitHeight

                    AbstractButton {
                        id: cardTap
                        objectName: 'homeCardTap'
                        z: -1
                        x: -balanceCard.leftPadding
                        y: -balanceCard.topPadding
                        width: balanceCard.width
                        height: balanceCard.height
                        focusPolicy: Qt.TabFocus
                        text: qsTranslate('BalanceSummary', 'Balance')
                        background: null
                        M3SwipeGuard {
                            id: cardSwipeGuard
                            button: cardTap
                        }
                        containmentMask: Item {
                            width: cardSwipeGuard.swiped && cardFinger.active ? 0 : cardTap.width
                            height: cardSwipeGuard.swiped && cardFinger.active ? 0 : cardTap.height
                        }
                        PointHandler {
                            id: cardFinger
                            onActiveChanged: cardSwipeGuard.swiped = false
                        }
                        onClicked: {
                            if (!cardSwipeGuard.swiped)
                                app.pushPage(app.routes.balanceDetails)
                        }
                    }
                    ColumnLayout {
                        id: cardColumn
                        width: parent.width
                        spacing: m3.space4

                        M3Text {
                            role: 'labelLarge'
                            color: m3.primaryContainerOn
                            text: qsTranslate('BalanceSummary', 'Balance')
                        }

                        // total, shrinking on narrow screens down to a lower limit
                        HomeFitAmount {
                            Layout.fillWidth: true
                            visible: root._showBalance
                            amountText: root.formattedTotalBalance
                            amountRole: 'amountHero'
                            unitRole: 'titleLarge'
                            // down to 24 px (the 100 % size of headlineSmall): never below the app at 100 %, as the
                            // other fitted amounts (then the unit goes below and the digits wrap)
                            minimumPixelSize: m3.typeScale['headlineSmall'].size
                            color: m3.primaryContainerOn
                            unitColor: m3.primaryContainerOn
                            spacing: m3.space8
                        }

                        // Platurum (BR-313, plan v2 D8): the total's fiat value with ▼ — its own tap target, the sheet of
                        // currencies (CurrencySheet.qml); the rest of the card still opens «Wallet balance». Its press area:
                        // the line's width (at least 48 dp) and its height with the 4 dp above it (down to the total's
                        // layout bottom, never over the total's digits) and the 12 dp below it (the parts' top margin, or
                        // the card's padding) — 40 dp at 100 %, the written deviation of plan v2 F5 from 48 dp
                        Item {
                            id: homeFiatLine
                            Layout.fillWidth: true
                            implicitHeight: homeFiatLabel.implicitHeight
                            visible: root._showBalance && Daemon.fx.enabled
                            // the value at its one-line width, at most the line less the ▼ and 4 dp (then it wraps, never
                            // cut); the ▼ right after it, on its last line (no layout: the ▼ follows the value's own width)
                            // (BR-138: in the mirrored app the line starts at the right — the value, then the ▼ to its left,
                            // its press area from the right edge)
                            M3Text {
                                id: homeFiatLabel
                                x: LayoutMirroring.enabled ? homeFiatLine.width - width : 0
                                width: Math.min(Math.ceil(implicitWidth), homeFiatLine.width - homeFiatIcon.width - m3.space4)
                                role: 'bodyLarge'
                                color: m3.primaryContainerOn
                                wrapMode: Text.Wrap
                                text: root.formattedTotalBalanceFiat + ' ' + Daemon.fx.fiatCurrency
                            }
                            M3Icon {
                                id: homeFiatIcon
                                x: LayoutMirroring.enabled ? homeFiatLabel.x - m3.space4 - width : homeFiatLabel.width + m3.space4
                                // centred on the value's last line
                                y: homeFiatLabel.height - homeFiatLabel.height / Math.max(1, homeFiatLabel.lineCount) / 2 - height / 2
                                size: 24
                                iconName: 'expand_more'
                                color: m3.primaryContainerOn
                                // on a coloured container: one colour
                                mono: true
                            }
                            AbstractButton {
                                id: homeFiatButton
                                objectName: 'homeFiatPicker'
                                x: LayoutMirroring.enabled ? homeFiatLine.width - width : 0
                                y: -m3.space4
                                width: Math.max(48, homeFiatLabel.width + m3.space4 + homeFiatIcon.width)
                                height: homeFiatLine.height + m3.space4 + m3.space12
                                focusPolicy: Qt.TabFocus
                                text: homeFiatLabel.text + ', ' + qsTranslate('SettingsTab', 'Currency')
                                background: Rectangle {
                                    radius: m3.radiusS
                                    visible: homeFiatButton.down
                                    color: Qt.rgba(m3.primaryContainerOn.r, m3.primaryContainerOn.g, m3.primaryContainerOn.b,
                                                   m3.statePressed)
                                }
                                contentItem: null
                                // a swipe up or down that starts on it opens nothing (BR-72), as the card's own tap
                                M3SwipeGuard {
                                    id: homeFiatSwipeGuard
                                    button: homeFiatButton
                                }
                                containmentMask: Item {
                                    width: homeFiatSwipeGuard.swiped && homeFiatFinger.active ? 0 : homeFiatButton.width
                                    height: homeFiatSwipeGuard.swiped && homeFiatFinger.active ? 0 : homeFiatButton.height
                                }
                                PointHandler {
                                    id: homeFiatFinger
                                    onActiveChanged: homeFiatSwipeGuard.swiped = false
                                }
                                onClicked: {
                                    if (!homeFiatSwipeGuard.swiped)
                                        root.openCurrencySheet()
                                }
                            }
                        }

                        // offline / synchronizing: the state instead of the figures, as BalanceSummary
                        RowLayout {
                            visible: !root._showBalance
                            Layout.topMargin: m3.space4
                            spacing: m3.space8
                            M3Icon {
                                iconName: Network.isConnected
                                    ? 'sync'
                                    : 'cloud_off'
                                color: m3.primaryContainerOn
                                // on a coloured container: one colour
                                mono: true
                            }
                            M3Text {
                                id: balanceStateLabel
                                Layout.fillWidth: true
                                role: 'headlineSmall'
                                color: m3.primaryContainerOn
                                wrapMode: Text.Wrap
                                text: root._balanceStateText
                                // with a large text size a word wider than the card ("Disconnected") would be broken in
                                // the middle: the size goes down until the longest word fits, not below the 100 % size
                                font.pixelSize: {
                                    var full = _style.size
                                    var widest = 0
                                    if (stateMetrics.font.pixelSize === full) {
                                        var words = text.split(/\s+/)
                                        for (var i = 0; i < words.length; i++)
                                            widest = Math.max(widest, stateMetrics.advanceWidth(words[i]))
                                    }
                                    if (widest <= width || width <= 0)
                                        return full
                                    return Math.max(Math.min(full, m3.typeScale['headlineSmall'].size),
                                                    Math.floor(full * width / widest))
                                }
                                FontMetrics {
                                    id: stateMetrics
                                    font.pixelSize: balanceStateLabel._style.size
                                    font.weight: balanceStateLabel._style.weight
                                    font.letterSpacing: balanceStateLabel._style.tracking
                                }
                            }
                        }

                        // on-chain and Lightning parts: Lightning wallets only (as BalanceSummary).
                        // BR-164 (design 4.1): one column also when «icon + title + ⓘ» of a part does not fit the half of
                        // the card on one line (a large text size): the title is never cut
                        GridLayout {
                            id: partsGrid
                            Layout.fillWidth: true
                            Layout.topMargin: m3.space12
                            visible: root._showBalance && root._lightning
                            readonly property bool partsFit: Math.max(onchainPart.needWidth, lightningPart.needWidth)
                                <= (width - columnSpacing) / 2
                            // BR-295 (design v2 §3, variant 2): with a fiat value due in the parts, side by side only
                            // where a half holds the amount's line «sats + 12 dp + fiat» at full size (a wide screen).
                            // BR-304: decided WITHOUT the rate, by the widest «≈» line each part's sats can bring
                            // (`worstNeed`): the card keeps its grid before the rate, with it, when it goes stale or a
                            // fetch fails; the real fiat keeps its own place (`fiatBeside`). Nothing due: as before
                            readonly property real _innerOne: width - 2 * m3.space12
                            readonly property real _innerHalf: (width - columnSpacing) / 2 - 2 * m3.space12
                            readonly property real _lineNeed: Math.max(onchainPart.lineNeed, lightningPart.lineNeed)
                            readonly property real _worstNeed: Math.max(onchainPart.worstNeed, lightningPart.worstNeed)
                            readonly property bool _halfHolds: !root.partsFiatDue || _worstNeed <= _innerHalf
                            columns: root._narrow || !partsFit || !_halfHolds ? 1 : 2
                            // both parts alike: the fiat beside the sats when the line fits in each part, else below.
                            // BR-312: one decision for the card over its four lines (both balances, «↗», «↙»), with 4 dp
                            // to spare (plan v3 D2, F11: a line within a fraction of a dp of the room must not land
                            // beside on one phone and below on another of another density)
                            readonly property bool fiatBeside: _lineNeed <= (columns === 2 ? _innerHalf : _innerOne) - m3.space4
                            rowSpacing: m3.space8
                            columnSpacing: m3.space8

                            HomeBalancePart {
                                id: onchainPart
                                objectName: 'homePartOnchain'
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                // BR-273 (plan amounts-tile D3c): side by side both parts take the row's height
                                Layout.fillHeight: true
                                iconName: 'link'
                                iconColor: m3.primary
                                title: qsTranslate('BalanceSummary', 'On-chain')
                                amountText: root.formattedConfirmedBalance
                                fiatText: root.formattedConfirmedFiat
                                fiatCurrency: Daemon.fx.fiatCurrency
                                fiatBeside: partsGrid.fiatBeside
                                pendingText: root.formattedOnchainPending
                                pendingFiatText: root.formattedOnchainPendingFiat
                                topic: 'onchain'
                            }
                            HomeBalancePart {
                                id: lightningPart
                                objectName: 'homePartLightning'
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                Layout.fillHeight: true
                                iconName: 'bolt'
                                iconColor: m3.tertiary
                                title: qsTranslate('BalanceSummary', 'Lightning')
                                amountText: root.formattedLightningBalance
                                fiatText: root.formattedLightningFiat
                                fiatCurrency: Daemon.fx.fiatCurrency
                                fiatBeside: partsGrid.fiatBeside
                                sendText: root.formattedLightningCanSend
                                receiveText: root.formattedLightningCanReceive
                                receiveApprox: root.formattedLightningCanReceiveApprox
                                sendFiatText: root.formattedLightningCanSendFiat
                                receiveFiatText: root.formattedLightningCanReceiveFiat
                                topic: 'lightning'
                            }
                        }
                    }
                }
            }

            // ---------------------------------------------------------------- Receive / Scan QR code / Send
            // BR-565: one row of three buttons (mirrored in a right-to-left language, as every row). All three show
            // their word beside the icon only while the word of EVERY one fits in its button (the app's language, the
            // text size); otherwise all three show the icon only: never a mix, never a cut word. Each button keeps
            // its text in both forms (the emulator harness taps «Receive» by it); whether TalkBack reads that text
            // when only the icon shows is not verified on a device.
            RowLayout {
                id: actionRow
                objectName: 'homeActions'
                Layout.fillWidth: true
                spacing: m3.space12

                readonly property bool wordsFit: receiveButton.wordFits && scanButton.wordFits && sendButton.wordFits

                HomeActionButton {
                    id: receiveButton
                    showWord: actionRow.wordsFit
                    objectName: 'homeReceive'
                    variant: 'tonal'
                    iconName: 'south_west'
                    text: qsTranslate('WalletMainView', 'Receive')
                    onClicked: root.paymentFlow.openReceiveDetailsDialog()
                    onPressAndHold: {
                        Config.userKnowsPressAndHold = true
                        Daemon.currentWallet.deleteExpiredRequests()
                        app.pushPage(app.routes.receiveRequests)
                        AppController.haptic()
                    }
                }
                // the camera of «Scan» on the Send page, its text to the same handling (PaymentFlow.scanRecipient)
                HomeActionButton {
                    id: scanButton
                    showWord: actionRow.wordsFit
                    objectName: 'homeScan'
                    variant: 'tonal'
                    iconName: 'qr_code_scanner'
                    text: qsTranslate('ScanDialog', 'Scan QR code')
                    enabled: root._sendReady
                    busy: root._resolving
                    onClicked: root.paymentFlow.scanRecipient()
                }
                HomeActionButton {
                    id: sendButton
                    showWord: actionRow.wordsFit
                    objectName: 'homeSend'
                    variant: 'filled'
                    iconName: 'north_east'
                    text: qsTranslate('WalletMainView', 'Send')
                    enabled: root._sendReady
                    onClicked: {
                        // Platurum: beside this tab, in a wide window, its page may be open already
                        var open = m3.wide === true ? app.stack.currentItem : null
                        if (open && open.m3SendPage === true)
                            open.restart()
                        else
                            root.paymentFlow.openSendDialog()
                    }
                    onPressAndHold: {
                        Config.userKnowsPressAndHold = true
                        app.pushPage(app.routes.invoices)
                        AppController.haptic()
                    }
                }
            }

            // ---------------------------------------------------------------- network state chips
            Flow {
                Layout.fillWidth: true
                spacing: m3.space8

                // connection: Disconnected / Connecting / Connected (network.py, translated), synchronizing
                M3Chip {
                    tone: root._connected ? '' : 'error'
                    iconName: !root._connected
                        ? 'cloud_off'
                        : root._synchronizing
                            ? 'sync'
                            : 'check_circle'
                    text: Network.serverStatus
                    onClicked: app.pushPageOnRoot(app.routes.networkOverview)
                }
                M3Chip {
                    visible: root._lagging
                    tone: 'error'
                    iconName: 'warning'
                    text: qsTr('Server is lagging')
                    onClicked: app.pushPageOnRoot(app.routes.networkOverview)
                }
                M3Chip {
                    visible: root._fork
                    tone: 'error'
                    iconName: 'warning'
                    text: qsTranslate('NetworkOverview', 'Chain tips:') + ' ' + Network.chaintips
                    onClicked: app.pushPageOnRoot(app.routes.networkOverview)
                }
                M3Chip {
                    visible: root._proxy
                    iconName: 'check'
                    text: qsTranslate('NetworkOverview', 'Proxy')
                    onClicked: app.pushPageOnRoot(app.routes.networkOverview)
                }
                // the test network's name; BR-212: hidden only in a test build's store-screenshot mode (QEConfig)
                M3Chip {
                    visible: Network.isTestNet && Config.screenshotMode !== true
                    tone: 'tertiary'
                    iconName: 'info'
                    text: Network.networkName
                    onClicked: app.pushPageOnRoot(app.routes.networkOverview)
                }
                // Lightning gossip: shown whenever gossip is on (as the classic header icon), with its progress
                M3Chip {
                    visible: Config.useGossip
                    // (BR-91: the chip stands on the page ground, so its icon has its two colours, as the chip's own
                    // defaults give them)
                    iconName: 'bolt'
                    text: qsTranslate('NetworkOverview', 'Gossip') + (root._gossipProgress >= 0 ? ' ' + root._gossipProgress + '%' : '')
                    onClicked: app.pushPageOnRoot(app.routes.networkOverview)
                }
            }

            // ---------------------------------------------------------------- recent operations
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                visible: root._recentShown
                M3Text {
                    Layout.fillWidth: true
                    role: 'titleMedium'
                    text: qsTr('Recent')
                }
                M3Button {
                    variant: 'text'
                    text: qsTr('All')
                    onClicked: root.showHistoryTab()
                }
            }

            M3ListGroup {
                Layout.fillWidth: true
                radius: m3.radiusLI
                visible: root._recentShown

                ListView {
                    id: recentList
                    Layout.fillWidth: true
                    // Platurum (BR-70): as high as the first rows together (a row whose state takes two lines is
                    // higher); a row not created yet counts with the one-line height until it is
                    property real _rowsHeight: Math.min(count, root.recentCount) * m3.listItemTwoLineHeight
                    function _measureRows() {
                        var h = 0
                        for (var i = 0; i < Math.min(count, root.recentCount); i++) {
                            var row = itemAtIndex(i)
                            h += row ? row.height : m3.listItemTwoLineHeight
                        }
                        _rowsHeight = h
                    }
                    onCountChanged: Qt.callLater(_measureRows)
                    Layout.preferredHeight: _rowsHeight
                    interactive: false
                    clip: true
                    cacheBuffer: 0
                    model: root.backingModel
                    delegate: M3HistoryDelegate {
                        width: ListView.view.width
                        visible: index < root.recentCount
                        onHeightChanged: Qt.callLater(recentList._measureRows)
                        Component.onCompleted: Qt.callLater(recentList._measureRows)
                    }
                }
            }

            // empty wallet: what to do first. "No transactions" only once the model is initialized and the
            // wallet is up to date (as History.qml); the hint also while offline (a wallet without a
            // server is never up to date, and the balance card says Disconnected), not while a connected
            // wallet is still synchronizing (a restored wallet would flash it).
            M3Card {
                objectName: 'homeEmptyCard'
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                visible: root.modelReady && root.backingModel.count == 0 && (!root._synchronizing || !root._connected)
                color: m3.surfaceContainerLow

                ColumnLayout {
                    width: parent.width
                    spacing: m3.space8
                    M3Icon {
                        Layout.alignment: Qt.AlignHCenter
                        iconName: 'history'
                        size: 32
                        color: m3.surfaceVariantOn
                    }
                    M3Text {
                        Layout.fillWidth: true
                        visible: !root._synchronizing
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        role: 'titleMedium'
                        text: qsTranslate('History', 'No transactions in this wallet yet')
                    }
                    // BR-583: the hint points at the Receive button by the button's own icon, never by its word (on a
                    // phone the button shows the icon only): the icon as the button draws it, on the button's
                    // container, at the start of the sentence («the button with this icon»; mirrored with the row
                    // in a right-to-left language, so it stays where the sentence starts). No spoken name of its own
                    // (the app's Qt for Android is built without accessibility): unverified what a screen reader says
                    RowLayout {
                        id: emptyHint
                        Layout.alignment: Qt.AlignHCenter
                        // the pair as wide as the icon and the sentence's widest line at the card's width (one line
                        // when it fits), so the pair is centred in the card by what it shows (not filled: a layout
                        // whose child fills would fill the column)
                        Layout.fillWidth: false
                        Layout.preferredWidth: Math.min(parent.width,
                                                        hintIcon.implicitWidth + spacing + Math.ceil(hintLines.contentWidth))
                        spacing: m3.space12
                        Rectangle {
                            id: hintIcon
                            objectName: 'homeEmptyHintIcon'
                            Layout.alignment: Qt.AlignVCenter
                            implicitWidth: 40
                            implicitHeight: 40
                            radius: m3.radiusM
                            color: m3.secondaryContainer
                            M3Icon {
                                anchors.centerIn: parent
                                iconName: 'south_west'
                                size: 18
                                mono: true
                                color: m3.secondaryContainerOn
                            }
                        }
                        M3Text {
                            id: hintText
                            objectName: 'homeEmptyHint'
                            Layout.alignment: Qt.AlignVCenter
                            Layout.fillWidth: true
                            wrapMode: Text.Wrap
                            role: 'bodyMedium'
                            color: m3.surfaceVariantOn
                            text: qsTr('To receive your first funds, tap the button with this icon above.')
                            // the sentence's widest line in all the room the card leaves beside the icon (a twin: the
                            // shown text's own widths follow the width the row gives it)
                            M3Text {
                                id: hintLines
                                visible: false
                                width: emptyHint.parent.width - hintIcon.implicitWidth - emptyHint.spacing
                                wrapMode: Text.Wrap
                                role: hintText.role
                                text: hintText.text
                            }
                        }
                    }
                }
            }
        }
    }

    // BR-565: a button of the row Receive / Scan QR code / Send. `wordFits`: its icon and its whole word fit in it, as
    // M3Button lays them out (a hidden twin of its content with the word); the row shows words only while all fit
    component HomeActionButton: M3Button {
        id: action
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        shape: 'large'
        size: 56
        // set by the row: true while the word of every button of the row fits
        property bool showWord: true
        display: showWord ? AbstractButton.TextBesideIcon : AbstractButton.IconOnly
        readonly property bool wordFits: withWord.implicitWidth + leftPadding + rightPadding <= width
        // BR-583: the busy knot in place of the button's content (the content only goes transparent: its size, the
        // word's measure above and the row keep still, nothing on the tab moves)
        property bool busy: false

        M3IconLabel {
            id: withWord
            visible: false
            iconName: action.iconName
            iconSize: action.contentItem.iconSize
            spacing: action.contentItem.spacing
            text: action.text
            font: action.font
        }

        Binding {
            target: action.contentItem
            property: 'opacity'
            value: action.busy ? 0 : 1
        }
        M3BusyIndicator {
            objectName: action.objectName + 'Busy'
            anchors.centerIn: parent
            width: 32
            height: 32
            visible: action.busy
            running: action.busy
        }
    }

    // one part of the balance (on-chain or Lightning) on the balance card.
    // Platurum (BR-164, design 4.1): its title carries the info glyph and the whole part opens the explanation window
    // of `topic` (the button of M3InfoLabel over the part, its state layer rounded as the part); `needWidth`: the width
    // «icon + title + ⓘ» takes on one line with the part's margins (the grid above goes to one column when it is more).
    // BR-273 (plan amounts-tile D3, check E1, E2): `sendText` / `receiveText` (the Lightning part) — two rows under the
    // amount, «↗ N» and «↙ M» with the icons of the Send / Receive buttons, the figure and its unit only (the words are
    // in the part's button text); no rows while empty. The part stays one tap target (the rows take no press); its
    // content stays at the top when the grid makes it taller than itself (the other part's rows)
    // BR-560 (plan home-pending v1 D2): `pendingText` (the on-chain part) — one more row of the same kind above them,
    // «🕒 N» with the icon `schedule`, while the wallet has coins not confirmed yet; its words only in the button text
    component HomeBalancePart: Rectangle {
        id: part
        property string iconName
        property color iconColor
        property string title
        property string amountText
        property string topic
        property string sendText
        property string receiveText
        // BR-540 (plan receive-parts-ui v1 D2, check E2): '' or m3.approxPrefix before the «↙» figure — in its row, its
        // measure (receiveSatsProbe) and the button text; not in the worst-case fiat line (receiveWorstProbe: the fiat
        // value's own «≈» is there already)
        property string receiveApprox
        // BR-560: '' = no «🕒» row; `pendingFiatText` its fiat value, as `sendFiatText`
        property string pendingText
        property string pendingFiatText
        readonly property real needWidth: 18 + m3.space4 + titleLabel.labelImplicitWidth + titleLabel.iconSpace
            + 2 * m3.space12
        // BR-295 (design v2 §2.3, §3 variant 2): the part's fiat value ('' = none: fiat off, no rate, the part at 0) shown
        // «≈ N CODE», the «≈» glued by a no-break space (as the fiat lines of the Receive / Send windows). BR-312: the
        // «↗ / ↙» rows carry theirs the same way (`sendFiatText` / `receiveFiatText`). `fiatBeside`: the card's decision,
        // every line of both parts alike; `lineNeed`: the width the widest line of the part takes at full size — its
        // sats and their unit (a row: its icon first), and with a fiat value 12 dp and the fiat value on one line
        property string fiatText
        property string fiatCurrency
        property bool fiatBeside: false
        property string sendFiatText
        property string receiveFiatText
        readonly property string fiatShown: '\u2248\u00a0' + fiatText
        readonly property real _satsLine: Math.ceil(satsProbe.implicitWidth) + m3.space4 + Math.ceil(unitProbe.implicitWidth)
        readonly property real _balanceNeed: fiatText === '' ? _satsLine : _satsLine + m3.space12 + fiatBelow.implicitWidth
        // BR-312: a row's line — the 16 dp icon, 4 dp, its sats (bodyMedium) at full size, 4 dp, «sat»; a row not shown
        // counts 0
        readonly property real _sendLine: sendText === '' ? 0 : 16 + m3.space4 + Math.ceil(sendSatsProbe.implicitWidth)
            + m3.space4 + Math.ceil(unitProbe.implicitWidth)
        readonly property real _receiveLine: receiveText === '' ? 0
            : 16 + m3.space4 + Math.ceil(receiveSatsProbe.implicitWidth) + m3.space4 + Math.ceil(unitProbe.implicitWidth)
        readonly property real _pendingLine: pendingText === '' ? 0
            : 16 + m3.space4 + Math.ceil(pendingSatsProbe.implicitWidth) + m3.space4 + Math.ceil(unitProbe.implicitWidth)
        readonly property real _codeWidth: Math.ceil(worstCode.implicitWidth)
        readonly property real lineNeed: Math.max(_balanceNeed,
            sendFiatText === '' ? _sendLine
                : _sendLine + m3.space12 + Math.ceil(sendFiatProbe.implicitWidth) + m3.space4 + _codeWidth,
            receiveFiatText === '' ? _receiveLine
                : _receiveLine + m3.space12 + Math.ceil(receiveFiatProbe.implicitWidth) + m3.space4 + _codeWidth,
            pendingFiatText === '' ? _pendingLine
                : _pendingLine + m3.space12 + Math.ceil(pendingFiatProbe.implicitWidth) + m3.space4 + _codeWidth)
        // BR-304, see worstAmount; BR-312: over the rows too, each by its own sats
        readonly property real worstNeed: Math.max(_satsLine + m3.space12 + worstAmount.line,
            sendText === '' ? 0 : _sendLine + m3.space12 + Math.ceil(sendWorstProbe.implicitWidth) + m3.space4 + _codeWidth,
            receiveText === '' ? 0
                : _receiveLine + m3.space12 + Math.ceil(receiveWorstProbe.implicitWidth) + m3.space4 + _codeWidth,
            pendingText === '' ? 0
                : _pendingLine + m3.space12 + Math.ceil(pendingWorstProbe.implicitWidth) + m3.space4 + _codeWidth)
        readonly property string _worstZeros: '0'.repeat(Math.max(2, Daemon.fx.fiatPrecision || 0))
        implicitHeight: partLayout.implicitHeight + 2 * m3.space12
        implicitWidth: partLayout.implicitWidth + 2 * m3.space12
        radius: m3.radiusL
        color: m3.surface

        ColumnLayout {
            id: partLayout
            anchors.fill: parent
            anchors.margins: m3.space12
            spacing: 0
            // (the title is never cut: the grid goes to one column before it would not fit, `needWidth`)
            RowLayout {
                Layout.fillWidth: true
                spacing: m3.space4
                M3Icon {
                    size: 18
                    iconName: part.iconName
                    color: part.iconColor
                    // the colour tells on-chain from Lightning: one colour
                    mono: true
                }
                M3InfoLabel {
                    id: titleLabel
                    Layout.fillWidth: true
                    role: 'labelMedium'
                    // on the neutral ground of the part, below the size of bodySmall: 18 dp, two colours (design 4.1)
                    iconSize: 18
                    color: m3.surfaceVariantOn
                    elide: Text.ElideNone
                    text: part.title
                    // BR-560: the «🕒» row's words for a screen reader (none on screen), after the title
                    accessibleName: part.title
                        + (part.pendingText === '' ? ''
                           : ', ' + qsTranslate('BalanceSummary', 'Waiting for confirmation') + ': ' + part.pendingText
                             + ' ' + Config.baseUnit)
                        + (part.sendText === '' && part.receiveText === '' ? ''
                           : ', ' + qsTranslate('BalanceDetails', 'Can send') + ': ' + part.sendText + ' '
                             + Config.baseUnit + ', ' + qsTranslate('BalanceDetails', 'Can receive') + ': '
                             + part.receiveApprox + part.receiveText + ' ' + Config.baseUnit)
                    target: part
                    onExplain: app.explainMoney(part.topic, false)
                }
                Binding {
                    target: titleLabel.button.background
                    property: 'radius'
                    value: part.radius
                }
            }
            // BR-295 (design v2 §3, variant 2): the amount's line — the sats at the left, the fiat value at the RIGHT edge of
            // the part on the baseline of the unit «sat» (`fiatBeside`: the card's decision for both parts, the line fits
            // at full size in each); else the fiat value on the next line, at the right edge (fiatBelow). HomeFitAmount
            // sizes itself by its PARENT's width: its parent is the room left of the fiat value
            Item {
                Layout.fillWidth: true
                implicitHeight: Math.max(satsBox.implicitHeight, fiatRight.visible ? fiatRight.y + fiatRight.implicitHeight : 0)
                Item {
                    id: satsBox
                    // at the start edge (BR-138: anchored, so Qt puts it at the right in the mirrored app, where the
                    // fiat value beside it, anchored to the end, is at the left)
                    anchors.left: parent.left
                    width: fiatRight.visible ? parent.width - fiatRight.width - m3.space12 : parent.width
                    implicitHeight: amountFit.implicitHeight
                    HomeFitAmount {
                        id: amountFit
                        width: parent.width
                        amountText: part.amountText
                        amountRole: 'titleMedium'
                        unitRole: 'bodySmall'
                        minimumPixelSize: m3.typeScale['labelMedium'].size  // 12 px, the 100 % floor (as the balance above)
                        color: m3.surfaceOn
                        unitColor: m3.surfaceVariantOn
                        spacing: m3.space4
                    }
                }
                M3AmountText {
                    id: fiatRight
                    objectName: 'homeFiatRight'
                    visible: part.fiatText !== '' && part.fiatBeside
                    anchors.right: parent.right
                    width: implicitWidth
                    // its first line's baseline on the baseline of the unit «sat» of the amount
                    y: amountFit.unitBaseline - amountItem.y - amountItem.baselineOffset
                    amountText: part.fiatShown
                    unitText: part.fiatCurrency
                    role: 'bodySmall'
                    fit: true
                    color: m3.surfaceVariantOn
                    unitColor: m3.surfaceVariantOn
                }
                // (not shown) the amount and its unit on one line at their full size: what the line needs beside the
                // fiat value (`lineNeed`)
                M3Text { id: satsProbe; visible: false; role: 'titleMedium'; font.weight: Font.Normal
                         textFormat: Text.StyledText; text: m3.satsMarkup(part.amountText, Config.baseUnit) }
                M3Text { id: unitProbe; visible: false; role: 'bodySmall'; text: Config.baseUnit }
                // (not shown) BR-304: the widest «≈» line this part's sats can bring, known WITHOUT the rate — a STRING
                // (no sum, BR-292): the part's own sats text, the decimal sign (BR-383: m3.decimalSign) and as many zeros
                // as the currency shows decimals (QEFX.fiatPrecision, at least 2: BHD 3, XAU 4, BTC 8...), then the code,
                // measured as M3AmountText
                // measures the fiat value (fiatBelow: its role, one line, 4 dp between) — the card's grid (`worstNeed`).
                // It bounds the real line while one unit of the currency is worth MORE than one sat: the fiat value
                // then has no more whole digits than the sats and no more decimals than the zeros. It does NOT bound
                // it for a currency whose unit is worth LESS than a sat (more whole digits than the sats: IDR, VND,
                // KRW, MMK, IRR, LBP, UZS, LAK, SLL...): there, in a band of sums, the parts stay side by side while the
                // real fiat goes below the sats once the rate is known — the card changes its height by one line, its
                // columns never (accepted 30.11 by the coordinator, BR-304 fix1 decision 2; shown by
                // test_qml_home_fiat_tiles.py TestCheapUnit, which turns red when this is cured)
                M3Text { id: worstAmount; visible: false; role: 'bodySmall'; textFormat: Text.PlainText
                         text: '\u2248\u00a0' + part.amountText + m3.decimalSign + part._worstZeros
                         readonly property real line: Math.ceil(implicitWidth) + m3.space4
                             + Math.ceil(worstCode.implicitWidth) }
                M3Text { id: worstCode; visible: false; role: 'bodySmall'; text: part.fiatCurrency }
                // (not shown) BR-312: the same measures for the \u00ab\u2197 / \u2199\u00bb rows \u2014 their sats at full size, their real fiat
                // value and their worst-case \u00ab\u2248\u00bb line (the row's own sats, the zeros of the currency), as above
                M3Text { id: sendSatsProbe; visible: false; role: 'bodyMedium'; font.weight: Font.Normal
                         textFormat: Text.StyledText; text: m3.satsMarkup(part.sendText, Config.baseUnit) }
                M3Text { id: receiveSatsProbe; visible: false; role: 'bodyMedium'; font.weight: Font.Normal
                         textFormat: Text.StyledText; text: m3.satsMarkup(part.receiveApprox + part.receiveText, Config.baseUnit) }
                M3Text { id: sendFiatProbe; visible: false; role: 'bodySmall'; textFormat: Text.PlainText
                         text: '\u2248\u00a0' + part.sendFiatText }
                M3Text { id: receiveFiatProbe; visible: false; role: 'bodySmall'; textFormat: Text.PlainText
                         text: '\u2248\u00a0' + part.receiveFiatText }
                M3Text { id: sendWorstProbe; visible: false; role: 'bodySmall'; textFormat: Text.PlainText
                         text: '\u2248\u00a0' + part.sendText + m3.decimalSign + part._worstZeros }
                M3Text { id: receiveWorstProbe; objectName: 'homeReceiveWorstProbe'; visible: false; role: 'bodySmall'
                         textFormat: Text.PlainText
                         text: '\u2248\u00a0' + part.receiveText + m3.decimalSign + part._worstZeros }
                // (not shown) BR-560: the same three measures for the «🕒» row
                M3Text { id: pendingSatsProbe; visible: false; role: 'bodyMedium'; font.weight: Font.Normal
                         textFormat: Text.StyledText; text: m3.satsMarkup(part.pendingText, Config.baseUnit) }
                M3Text { id: pendingFiatProbe; visible: false; role: 'bodySmall'; textFormat: Text.PlainText
                         text: '\u2248\u00a0' + part.pendingFiatText }
                M3Text { id: pendingWorstProbe; visible: false; role: 'bodySmall'; textFormat: Text.PlainText
                         text: '\u2248\u00a0' + part.pendingText + m3.decimalSign + part._worstZeros }
            }
            M3AmountText {
                id: fiatBelow
                objectName: 'homeFiatBelow'
                // BR-295: no room beside the sats (in this part or the other): the fiat value on its own line, at the
                // right edge; the money rule of M3AmountText (the currency code below first, then wrapped between groups)
                visible: part.fiatText !== '' && !part.fiatBeside
                Layout.alignment: Qt.AlignRight
                horizontalAlignment: Qt.AlignRight
                amountText: part.fiatShown
                unitText: part.fiatCurrency
                role: 'bodySmall'
                fit: true
                color: m3.surfaceVariantOn
                unitColor: m3.surfaceVariantOn
            }
            // BR-273 (plan amounts-tile D3, check E1): «↗ N», «↙ M» — the icon, then the figure fitted by HomeFitAmount
            // (the money rules) in an item of exactly the width left beside the icon: HomeFitAmount sizes itself by its
            // PARENT's width by design, so its parent is that item, never the row (20 dp wider)
            // BR-312 (plan v3 D1): each row's fiat value as the part's own — beside, at the right edge on the baseline of
            // the row's «sat» (the figure's item shrinks by it), or below the row at the right edge; the card's decision
            // (`fiatBeside`) for every line. objectNames homeFiatSendRight / …Below, homeFiatReceiveRight / …Below
            // BR-560 (plan home-pending v1 D2): «🕒 N» first (the on-chain part), the same row; objectNames homePartPending,
            // homeFiatPendingRight / …Below
            Repeater {
                model: (part.pendingText === '' ? []
                        : [['homePartPending', 'schedule', part.pendingText, part.pendingFiatText, 'homeFiatPending']])
                    .concat(part.sendText === '' && part.receiveText === '' ? []
                    : [['homePartSend', 'north_east', part.sendText, part.sendFiatText, 'homeFiatSend'],
                       ['homePartReceive', 'south_west', part.receiveApprox + part.receiveText, part.receiveFiatText,
                        'homeFiatReceive']])
                ColumnLayout {
                    objectName: modelData[0]
                    Layout.fillWidth: true
                    Layout.topMargin: m3.space4
                    spacing: 0
                    RowLayout {
                        id: limitRow
                        Layout.fillWidth: true
                        spacing: m3.space4
                        M3Icon {
                            Layout.alignment: Qt.AlignTop
                            Layout.topMargin: Math.max(0, Math.round((limitFit.lineHeight - size) / 2))
                            size: 16
                            iconName: modelData[1]
                            color: m3.surfaceVariantOn
                            // the icons of the Send / Receive buttons, one colour
                            mono: true
                        }
                        Item {
                            Layout.fillWidth: true
                            implicitHeight: Math.max(limitBox.implicitHeight,
                                                     rowFiatRight.visible ? rowFiatRight.y + rowFiatRight.implicitHeight : 0)
                            Item {
                                id: limitBox
                                anchors.left: parent.left   // at the start edge, as satsBox (BR-138)
                                width: rowFiatRight.visible ? parent.width - rowFiatRight.width - m3.space12 : parent.width
                                implicitHeight: limitFit.implicitHeight
                                HomeFitAmount {
                                    id: limitFit
                                    readonly property real lineHeight: _style.line
                                    width: parent.width
                                    amountText: modelData[2]
                                    // 14 px, fitted down to 12 px (the 100 % floor of the part's amount): plan D3, check N1
                                    amountRole: 'bodyMedium'
                                    unitRole: 'bodySmall'
                                    minimumPixelSize: m3.typeScale['labelMedium'].size
                                    color: m3.surfaceOn
                                    unitColor: m3.surfaceVariantOn
                                    spacing: m3.space4
                                }
                            }
                            M3AmountText {
                                id: rowFiatRight
                                objectName: modelData[4] + 'Right'
                                visible: modelData[3] !== '' && part.fiatBeside
                                anchors.right: parent.right
                                width: implicitWidth
                                y: limitFit.unitBaseline - amountItem.y - amountItem.baselineOffset
                                amountText: '≈ ' + modelData[3]
                                unitText: part.fiatCurrency
                                role: 'bodySmall'
                                fit: true
                                color: m3.surfaceVariantOn
                                unitColor: m3.surfaceVariantOn
                            }
                        }
                    }
                    M3AmountText {
                        id: rowFiatBelow
                        objectName: modelData[4] + 'Below'
                        visible: modelData[3] !== '' && !part.fiatBeside
                        Layout.alignment: Qt.AlignRight
                        horizontalAlignment: Qt.AlignRight
                        amountText: '≈ ' + modelData[3]
                        unitText: part.fiatCurrency
                        role: 'bodySmall'
                        fit: true
                        color: m3.surfaceVariantOn
                        unitColor: m3.surfaceVariantOn
                    }
                }
            }
            // (the extra height of a part beside a taller one goes here, below the content: check E2)
            Item {
                Layout.fillHeight: true
            }
        }
    }

    // an amount and its unit: the font of the amount shrinks to fit the width, down to minimumPixelSize;
    // when even that does not fit, the unit goes to the next line (and the digits wrap, never elide).
    // Above 100 % (BR-55, the rule of M3AmountText): beside the unit the digits shrink only down to their role's size at
    // 100 % and never below the unit's size; then the unit goes below (never larger than the digits) and the digits alone
    // keep at least their 100 % size, wrapping only between groups of digits; an amount of one group is fitted down to
    // minimumPixelSize and broken inside only when even that does not fit. At 100 % and below: as before.
    // The whole bitcoins bold, the other digits regular whatever the role's weight (BR-31): the amount and every measure
    // of it are the markup of m3.satsMarkup (Text.StyledText); at 100 % its width is the bold and the regular part's.
    component HomeFitAmount: Flow {
        id: fit
        property string amountText
        property string amountRole
        property string unitRole
        property int minimumPixelSize
        property color color
        property color unitColor
        // BR-295: the baseline of the unit (in this item), the line a fiat value beside the amount stands on
        readonly property real unitBaseline: unitLabel.y + unitLabel.baselineOffset

        readonly property var _style: m3.textStyle(amountRole)
        // Platurum (BR-138): mirrored (Arabic, Persian), Qt lays the Flow out from the right — the amount at the start,
        // the unit to its left. Beside each other the two swap their places (drawn, not laid out: Translate), so the
        // pair reads "381 188 sat" and still ends at the start; with the unit below nothing moves
        readonly property bool _swapped: LayoutMirroring.enabled && !_unitBelow
        readonly property var _parts: m3.satsParts(amountText, Config.baseUnit)
        readonly property string _shown: m3.satsMarkup(amountText, Config.baseUnit)
        readonly property real _advance: boldMetrics.advanceWidth + metrics.advanceWidth
        readonly property real _available: width - unitLabel.implicitWidth - spacing
        readonly property int _pixelSize: _large ? _largeSize
            : _advance > 0 && _available > 0
            ? Math.max(minimumPixelSize, Math.min(_style.size, Math.floor(_style.size * _available / _advance)))
            : _style.size

        // above 100 %: the floors of the digits (whole px; never above the full size) — minimumPixelSize, the role's
        // size at 100 %, and beside the unit also the unit's size
        readonly property bool _large: m3.textScale > 1
        // the width these rules size it for: its parent's (it fills it in both places), never its own — a hidden one
        // (offline, the card shows the network state) is out of its layout and takes its implicit width, the width of
        // what it holds, which they would size from that width again: an endless relayout (the emulator: the app hung)
        readonly property real _w: parent ? parent.width : 0
        readonly property int _min: Math.min(_style.size, minimumPixelSize)
        readonly property int _pref: Math.min(_style.size, Math.max(minimumPixelSize, m3.typeScale[amountRole].size))
        readonly property int _besideFloor: Math.min(_style.size, Math.max(_pref, m3.textStyle(unitRole).size))
        // one-line widths (whole px) of the amount at the floors and of the unit at its size (the hidden texts below)
        readonly property real _unitWidth: Math.ceil(unitProbe.implicitWidth)
        readonly property bool _unitBelow: _large && Math.ceil(besideProbe.implicitWidth) + spacing + _unitWidth > _w + 0.5
        readonly property real _amountSpace: _unitBelow ? _w : _w - spacing - _unitWidth
        readonly property bool _oneLine: !_unitBelow || Math.ceil(prefProbe.implicitWidth) <= _w + 0.5
        readonly property var _groups: m3.satsGroups(amountText)   // BR-540 (check E1): «≈» glued to the first group
        readonly property int _longestIndex: {
            var longest = 0
            for (var i = 1; i < _groups.length; i++)
                if (_groups[i].length > _groups[longest].length)
                    longest = i
            return longest
        }
        // the longest group as drawn: the whole bitcoins (the first group) bold
        readonly property string _longestShown: _longestIndex === 0 && _parts.whole !== ''
            ? m3.signMarkup(_parts.sign) + '<b>' + _parts.whole + '</b>' : m3.satsMarkup(_groups[_longestIndex], '')
        readonly property bool _wrapGroups: _groups.length > 1 && Math.ceil(groupProbe.implicitWidth) <= _w + 0.5
        readonly property bool _wraps: _large && !_oneLine && (_wrapGroups || Math.ceil(minProbe.implicitWidth) > _w + 0.5)
        // one line: the size Qt's HorizontalFit finds down to the floor (fitter); wrapped: between groups at the 100 %
        // size, an amount of one group at minimumPixelSize
        readonly property int _fitFloor: !_unitBelow ? _besideFloor : _oneLine ? _pref : _min
        readonly property int _largeSize: _wraps ? (_wrapGroups ? _pref : _min)
            : fitter.fontInfo.pixelSize > 0 ? fitter.fontInfo.pixelSize : _style.size

        TextMetrics {
            id: boldMetrics
            font.pixelSize: fit._style.size
            font.weight: Font.Bold
            font.letterSpacing: fit._style.tracking
            text: fit._parts.whole
        }
        TextMetrics {
            id: metrics
            font.pixelSize: fit._style.size
            font.weight: Font.Normal
            font.letterSpacing: fit._style.tracking
            text: m3.satsRegular(fit.amountText, Config.baseUnit)
        }

        M3Text {
            id: amountLabel
            // (the unit below: the whole line, so the unit starts the next one)
            width: fit._unitBelow ? fit._w : Math.min(implicitWidth, fit.width)
            transform: Translate { x: fit._swapped ? -(fit.spacing + unitLabel.width) : 0 }
            role: fit.amountRole
            font.weight: Font.Normal
            textFormat: Text.StyledText
            font.pixelSize: fit._pixelSize
            lineHeight: Math.round(fit._style.line * fit._pixelSize / fit._style.size)
            wrapMode: fit._large ? Text.Wrap : Text.WrapAnywhere
            color: fit.color
            text: fit._shown
        }
        M3Text {
            id: unitLabel
            height: fit._unitBelow ? implicitHeight : Math.max(implicitHeight, amountLabel.lineHeight)
            transform: Translate { x: fit._swapped ? fit.spacing + amountLabel.width : 0 }
            verticalAlignment: Text.AlignBottom
            bottomPadding: fit._unitBelow ? 0 : Math.round(amountLabel.lineHeight * 0.12)
            role: fit.unitRole
            // below the amount: never larger than the digits (its line in proportion); _largeSize, the digits' size above
            // 100 % (the unit is below only then): _pixelSize at 100 % reads this label's width, a binding loop otherwise
            font.pixelSize: fit._unitBelow ? Math.min(_style.size, fit._largeSize) : _style.size
            lineHeight: Math.round(_style.line * font.pixelSize / _style.size)
            color: fit.unitColor
            text: Config.baseUnit
        }

        // not shown (above 100 % only, else empty): the amount at the floors, its longest group at the 100 % size, the
        // unit at its size, the amount fitted to its line
        Item {
            visible: false
            M3Text { id: besideProbe; role: fit.amountRole; font.weight: Font.Normal; textFormat: Text.StyledText; font.pixelSize: fit._besideFloor; text: fit._large ? fit._shown : '' }
            M3Text { id: prefProbe; role: fit.amountRole; font.weight: Font.Normal; textFormat: Text.StyledText; font.pixelSize: fit._pref; text: fit._large ? fit._shown : '' }
            M3Text { id: minProbe; role: fit.amountRole; font.weight: Font.Normal; textFormat: Text.StyledText; font.pixelSize: fit._min; text: fit._large ? fit._shown : '' }
            M3Text { id: groupProbe; role: fit.amountRole; font.weight: Font.Normal; textFormat: Text.StyledText; font.pixelSize: fit._pref; text: fit._large && fit._groups.length > 1 ? fit._longestShown : '' }
            M3Text { id: unitProbe; role: fit.unitRole; text: fit._large ? Config.baseUnit : '' }
            M3Text {
                id: fitter
                width: fit._amountSpace
                role: fit.amountRole
                font.weight: Font.Normal
                textFormat: Text.StyledText
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: fit._fitFloor
                text: fit._large && !fit._wraps ? fit._shown : ''
            }
        }
    }

    // as BalanceSummary: refresh the balance strings on these events
    Connections {
        target: Config
        function onBaseUnitChanged() { root.setBalances() }
        function onThousandsSeparatorChanged() { root.setBalances() }
    }

    Connections {
        target: Daemon
        function onWalletLoaded() {
            root.setBalances()
            root.initModel()
            flick.contentY = 0
            if (Daemon.currentWallet)
                root._openingDue(true)
        }
    }

    Connections {
        target: Daemon.fx
        function onEnabledUpdated() { root.setBalances() }
        function onQuotesUpdated() { root.setBalances() }
    }

    // Platurum (BR-313, plan v2 F2): a new currency shows its code AND its figures in the same moment (the quote event
    // comes back later, from the asyncio thread); the return to the front (plan v2 D6, F6). A fiat object without these
    // signals (a scene's stand-in) is not an error
    Connections {
        target: Daemon.fx
        ignoreUnknownSignals: true
        function onFiatCurrencyChanged() { root.setBalances() }
        function onOpeningDue() { root._openingDue(false) }
    }

    // ---------------------------------------------------------------- the currency sheet (BR-313, plan v2 D8)
    Component {
        id: currencySheetComponent
        CurrencySheet {}
    }
    function openCurrencySheet() {
        var sheet = currencySheetComponent.createObject(app)
        sheet.open()
        return sheet
    }

    // ---------------------------------------------------------------- the opening (BR-313, plan v2 D6 + v3 D6, E1)
    // An opening of the wallet — the tab created by a wallet load, a wallet loaded (a switch), the app back to the front —
    // asks Daemon.fx.followCountry() (Python decides) once the home screen shows with nothing over it. A load may wait
    // for the windows the load itself moves (the password and loading dialogs closing, the startup warning opening: S,
    // the popups visible when the opening is armed); a return to the front waits for nothing. Cancelled when home is
    // left, the app leaves the front, or a window not in S appears. Never a retry later: the next opening decides.
    property bool _openingLoad: false     // E1 (F13): a load trigger in this turn wins over a front one
    property bool _openingArmQueued: false
    property bool _openingPending: false
    property var _openingSeen: []
    function _openingDue(load) {
        if (load)
            root._openingLoad = true
        if (!root._openingArmQueued) {
            root._openingArmQueued = true
            Qt.callLater(root._openingArm)
        }
    }
    function _popupsShown() {
        var shown = []
        var overlay = root.Overlay.overlay
        var kids = overlay ? overlay.children : []
        for (var i = 0; i < kids.length; i++)
            if (kids[i].visible && String(kids[i]).indexOf('QQuickPopupItem') === 0)
                shown.push(kids[i])
        return shown
    }
    function _homeShown() {
        if (!Daemon.currentWallet || !root.visible || Qt.application.state !== Qt.ApplicationActive)
            return false
        if (typeof app === 'undefined' || !app.stack || app.stack.depth !== 1)
            return false
        var top = app.stack.currentItem
        return !!top && top === app.stack.get(0) && top.m3WalletRoot === true
    }
    function _openingArm() {
        var load = root._openingLoad
        root._openingLoad = false
        root._openingArmQueued = false
        root._openingPending = false   // an older pending opening never fires once a newer one is armed (or refused)
        root._openingSeen = []
        if (typeof Daemon.fx.followCountry !== 'function')
            return
        var open = typeof app !== 'undefined' ? (app.activeDialogs || []) : []
        if (open.length > 0)
            return   // a window fully open (F9): this opening does not switch
        var shown = root._popupsShown()
        if (!load && shown.length > 0)
            return   // back to the front with a window up: this opening does not switch
        root._openingSeen = shown
        root._openingPending = true
        root._openingTry()
    }
    function _openingTry() {
        if (!root._openingPending)
            return
        if (!root._homeShown()) {
            root._openingPending = false
            return
        }
        var shown = root._popupsShown()
        for (var i = 0; i < shown.length; i++)
            if (root._openingSeen.indexOf(shown[i]) < 0) {
                root._openingPending = false   // a window the person opened: no switch when it closes
                return
            }
        var open = typeof app !== 'undefined' ? (app.activeDialogs || []) : []
        if (shown.length > 0 || open.length > 0)
            return   // the windows of the load are still up: wait
        root._openingPending = false
        Daemon.fx.followCountry()
    }
    Connections {
        // (the overlay of the window the tab is in: known once the tab is in a window)
        target: root.Window.window ? root.Overlay.overlay : null
        ignoreUnknownSignals: true
        function onChildrenChanged() { root._openingTry() }
        function onVisibleChildrenChanged() { root._openingTry() }
    }
    Connections {
        target: Qt.application
        function onStateChanged() { root._openingTry() }
    }

    Connections {
        target: Daemon.currentWallet
        function onBalanceChanged() { root.setBalances() }
    }

    onVisibleChanged: {
        if (visible)
            root.initModel()
        root._openingTry()   // another tab: a pending opening is cancelled
    }

    Component.onCompleted: {
        setBalances()
        initModel()
        // the tab is created by a wallet load (Wallets.qml replaceRoot): an opening
        if (Daemon.currentWallet)
            root._openingDue(true)
    }
}
