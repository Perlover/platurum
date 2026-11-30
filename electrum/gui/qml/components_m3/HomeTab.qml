import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

import "controls"

// Wallet tab: balance card, Receive / Send, network state chips, the last operations ("Recent").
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
    // Platurum (BR-295, design fiat-tiles v2 §2.1, §2.2): the fiat value of each part — Python's string (QEFX.fiatValue,
    // the call of the total's fiat value); '' while fiat is off, without a rate and for a part at 0: no fiat in that part
    property string formattedConfirmedFiat
    property string formattedLightningFiat
    // BR-295 (design v2 §3, variant 2): fiat is on and a part holds money — a fiat value is due in the parts (shown once
    // the rate is known). Only then the grid below may stack the parts for it: fiat off or both parts at 0 — as before
    property bool partsFiatDue

    function setBalances() {
        if (!Daemon.currentWallet)
            return
        root.formattedConfirmedBalance = Config.formatSats(Daemon.currentWallet.confirmedBalance)
        root.formattedTotalBalance = Config.formatSats(Daemon.currentWallet.totalBalance)
        root.formattedLightningBalance = Config.formatSats(Daemon.currentWallet.lightningBalance)
        root.formattedLightningCanSend = Config.formatSats(Daemon.currentWallet.lightningCanSend)
        root.formattedLightningCanReceive = Config.formatSats(Daemon.currentWallet.lightningCanReceive)
        // BR-295: the parts' fiat values and the total's «≈» — on the same events and in the same moment as the total's
        // value; QML only reads the amounts' isEmpty and glues «≈» (BR-292: no arithmetic on amounts here)
        var fiatShown = Daemon.fx.enabled && Daemon.fx.rateKnown
        var onchain = Daemon.currentWallet.confirmedBalance
        var lightning = Daemon.currentWallet.lightningBalance
        root.formattedConfirmedFiat = fiatShown && !onchain.isEmpty ? Daemon.fx.fiatValue(onchain, false) : ''
        root.formattedLightningFiat = fiatShown && !lightning.isEmpty ? Daemon.fx.fiatValue(lightning, false) : ''
        root.partsFiatDue = Daemon.fx.enabled && (!onchain.isEmpty || !lightning.isEmpty)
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

    function initModel() {
        if (!backingModel)
            return
        backingModel.initModel()
        _initializedModel = backingModel
    }

    function showHistoryTab() {
        var walletRoot = app.stack.getRoot()
        if (walletRoot && walletRoot.m3WalletRoot)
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

                        M3Text {
                            // a fiat value wider than the card wraps (never cut)
                            Layout.fillWidth: true
                            Layout.maximumWidth: implicitWidth
                            visible: root._showBalance && Daemon.fx.enabled
                            role: 'bodyLarge'
                            color: m3.primaryContainerOn
                            wrapMode: Text.Wrap
                            text: root.formattedTotalBalanceFiat + ' ' + Daemon.fx.fiatCurrency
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
                            // both parts alike: the fiat beside the sats when the line fits in each part, else below
                            readonly property bool fiatBeside: _lineNeed <= (columns === 2 ? _innerHalf : _innerOne)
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
                                topic: 'lightning'
                            }
                        }
                    }
                }
            }

            // ---------------------------------------------------------------- Receive / Send
            RowLayout {
                Layout.fillWidth: true
                spacing: m3.space12

                M3Button {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    variant: 'tonal'
                    shape: 'large'
                    size: 56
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
                M3Button {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    variant: 'filled'
                    shape: 'large'
                    size: 56
                    iconName: 'north_east'
                    text: qsTranslate('WalletMainView', 'Send')
                    enabled: root.paymentFlow
                        && !root.paymentFlow.invoiceParser.busy
                        && !root.paymentFlow.piResolver.busy
                        && !root.paymentFlow.requestDetails.busy
                    onClicked: root.paymentFlow.openSendDialog()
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
                M3Chip {
                    visible: Network.isTestNet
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
                visible: root.modelReady && root.backingModel.count > 0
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
                visible: root.modelReady && root.backingModel.count > 0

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
                    M3Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        role: 'bodyMedium'
                        color: m3.surfaceVariantOn
                        text: qsTr('Receive your first funds: tap Receive.')
                    }
                }
            }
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
    component HomeBalancePart: Rectangle {
        id: part
        property string iconName
        property color iconColor
        property string title
        property string amountText
        property string topic
        property string sendText
        property string receiveText
        readonly property real needWidth: 18 + m3.space4 + titleLabel.labelImplicitWidth + titleLabel.iconSpace
            + 2 * m3.space12
        // BR-295 (design v2 §2.3, §3 variant 2): the part's fiat value ('' = none: fiat off, no rate, the part at 0) shown
        // «≈ N CODE», the «≈» glued by a no-break space (as the fiat lines of the Receive / Send windows); never under
        // «↗ / ↙». `fiatBeside`: the card's decision, both parts alike; `lineNeed`: the width the amount's line takes at
        // full size — the sats and their unit, and with a fiat value 12 dp and the fiat value on one line
        property string fiatText
        property string fiatCurrency
        property bool fiatBeside: false
        readonly property string fiatShown: '\u2248\u00a0' + fiatText
        readonly property real _satsLine: Math.ceil(satsProbe.implicitWidth) + m3.space4 + Math.ceil(unitProbe.implicitWidth)
        readonly property real lineNeed: fiatText === '' ? _satsLine : _satsLine + m3.space12 + fiatBelow.implicitWidth
        readonly property real worstNeed: _satsLine + m3.space12 + worstAmount.line   // BR-304, see worstAmount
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
                    accessibleName: part.sendText === '' && part.receiveText === '' ? part.title
                        : part.title + ', ' + qsTranslate('BalanceDetails', 'Can send') + ': ' + part.sendText + ' '
                          + Config.baseUnit + ', ' + qsTranslate('BalanceDetails', 'Can receive') + ': '
                          + part.receiveText + ' ' + Config.baseUnit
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
                // (no sum, BR-292): the part's own sats text, a point and as many zeros as the currency shows decimals
                // (QEFX.fiatPrecision, at least 2: BHD 3, XAU 4, BTC 8...), then the code, measured as M3AmountText
                // measures the fiat value (fiatBelow: its role, one line, 4 dp between) — the card's grid (`worstNeed`).
                // It bounds the real line while one unit of the currency is worth MORE than one sat: the fiat value
                // then has no more whole digits than the sats and no more decimals than the zeros. It does NOT bound
                // it for a currency whose unit is worth LESS than a sat (more whole digits than the sats: IDR, VND,
                // KRW, MMK, IRR, LBP, UZS, LAK, SLL...): there, in a band of sums, the parts stay side by side while the
                // real fiat goes below the sats once the rate is known — the card changes its height by one line, its
                // columns never (accepted 30.11 by the coordinator, BR-304 fix1 decision 2; shown by
                // test_qml_home_fiat_tiles.py TestCheapUnit, which turns red when this is cured)
                M3Text { id: worstAmount; visible: false; role: 'bodySmall'; textFormat: Text.PlainText
                         text: '\u2248\u00a0' + part.amountText + '.'
                               + '0'.repeat(Math.max(2, Daemon.fx.fiatPrecision || 0))
                         readonly property real line: Math.ceil(implicitWidth) + m3.space4
                             + Math.ceil(worstCode.implicitWidth) }
                M3Text { id: worstCode; visible: false; role: 'bodySmall'; text: part.fiatCurrency }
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
            Repeater {
                model: part.sendText === '' && part.receiveText === '' ? []
                    : [['homePartSend', 'north_east', part.sendText], ['homePartReceive', 'south_west', part.receiveText]]
                RowLayout {
                    id: limitRow
                    objectName: modelData[0]
                    Layout.fillWidth: true
                    Layout.topMargin: m3.space4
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
        readonly property var _groups: m3.satsSpaces(amountText).trim().split(/\s+/)
        readonly property int _longestIndex: {
            var longest = 0
            for (var i = 1; i < _groups.length; i++)
                if (_groups[i].length > _groups[longest].length)
                    longest = i
            return longest
        }
        // the longest group as drawn: the whole bitcoins (the first group) bold
        readonly property string _longestShown: _longestIndex === 0 && _parts.whole !== ''
            ? _parts.sign + '<b>' + _parts.whole + '</b>' : m3.satsMarkup(_groups[_longestIndex], '')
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
        }
    }

    Connections {
        target: Daemon.fx
        function onEnabledUpdated() { root.setBalances() }
        function onQuotesUpdated() { root.setBalances() }
    }

    Connections {
        target: Daemon.currentWallet
        function onBalanceChanged() { root.setBalances() }
    }

    onVisibleChanged: {
        if (visible)
            root.initModel()
    }

    Component.onCompleted: {
        setBalances()
        initModel()
    }
}
