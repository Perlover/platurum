import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

import "controls"

// Root of the stack in the Material 3 GUI: the tabs Wallet / Channels / History / Settings.
// The file name matches the classic components/WalletMainView.qml on purpose: the classic
// Wallets.qml calls app.stack.replaceRoot('WalletMainView.qml') after a wallet is loaded, and
// replaceRoot in components_m3/main.qml resolves names relative to components_m3/.
// Duties towards the classic screens: openInvoice (Invoices.qml), openRequest (ReceiveRequests.qml),
// showExport (TxDetails.qml), an objectName other than 'Wallets' (Wallets.qml); the reaction to a
// deleted wallet lives in PaymentFlow (Daemon.onWalletLoaded).
M3Page {
    id: root
    noticeArea: tabHome  // BR-715: the notice stands above the bottom navigation
    listBody: tabArea    // Platurum: the tabs are the sections of a wide window; its navigation stands beside them
    objectName: 'M3WalletMainView'

    readonly property bool m3WalletRoot: true

    property int currentTab: 0

    readonly property var _tabTitles: [
        Daemon.currentWallet ? Daemon.currentWallet.name : '',
        qsTr('Channels'),
        qsTr('History'),
        qsTr('Settings')
    ]
    title: _tabTitles[currentTab]

    // header subtitle (read by the top app bar in main.qml)
    property string subtitle: currentTab == 0 && Daemon.currentWallet
        ? (Daemon.currentWallet.isLightning ? qsTr('Lightning') : qsTr('On-chain only'))
            + (Daemon.currentWallet.isWatchOnly ? ' \u00B7 ' + qsTr('watch-only') : '')
        : ''
    // no overflow menu on the Settings tab of a phone
    property bool hideOverflow: currentTab == 3 && m3.desktop !== true

    property alias paymentFlow: _paymentFlow

    // Platurum (BR-256): the red dot of the Settings tab, while something under it is new (News.lit, qenews.py) — but
    // never while the app is busy with a payment link from outside (design whats-new v2 4.3, 7): from the moment the
    // link is held (app.pendingIntent, before this page has taken it) until its invoice page stands or its error came
    // (PaymentFlow.externalLinkInProgress)
    readonly property bool _settingsBadge: typeof News !== 'undefined' && News !== null
        && News.lit.indexOf('settings') >= 0
        && !(app.pendingIntent !== '' || _paymentFlow.externalLinkInProgress)

    // Platurum (BR-259, design v2 2.8): the dot of the Channels tab — set by the channel backup when, without the
    // user's action, an incoming channel left it unprotected or a place failed; it goes when the tab is opened
    readonly property var _channelBackup: Daemon.currentWallet && Daemon.currentWallet.isLightning
        ? Daemon.currentWallet.channelBackup : null
    // Platurum (BR-539): or while the card «Channel checks in the background» asks and was never on the screen; seen
    // once the tab is open while it asks (also when it appears on the open tab); leaving the tab ends its «Done»
    readonly property bool _unusedAppDot: typeof Network !== 'undefined' && Network !== null
        && !!Daemon.currentWallet && Daemon.currentWallet.isLightning && Network.unusedAppCardDot === true
    readonly property bool _channelsBadge: (!!_channelBackup && _channelBackup.dot === true) || _unusedAppDot
    on_UnusedAppDotChanged: _markUnusedAppCardSeen()
    Connections {
        target: channelsTab
        ignoreUnknownSignals: true
        function onAtBeginningChanged() { root._markUnusedAppCardSeen() }
    }
    // the card on the open tab counts as seen when the tab stands at its beginning: above the edge of a list the person
    // scrolled away it keeps its dot (the next opening shows the beginning)
    function _markUnusedAppCardSeen() {
        // later, not inside the change: the mark changes the same property again
        if (_unusedAppDot && currentTab == 1 && channelsTab.atBeginning !== false)
            Qt.callLater(function () { Network.markUnusedAppCardSeen() })
    }
    onCurrentTabChanged: {
        // BR-539: the dot stands for something at the top of the tab (the backup's row, the card): the tab opened by it
        // shows its beginning, also when the person had scrolled it away before
        if (currentTab == 1 && _channelsBadge && typeof channelsTab.showBeginning === 'function')
            channelsTab.showBeginning()
        if (currentTab == 1 && !!_channelBackup) {
            _channelBackup.dotSeen()
            _channelBackup.verifyIfStale()
        }
        if (typeof Network !== 'undefined' && Network !== null && typeof Network.leaveUnusedAppCard === 'function') {
            if (currentTab == 1) {
                if (_unusedAppDot)
                    Network.markUnusedAppCardSeen()
            } else {
                Network.leaveUnusedAppCard()
            }
        }
    }

    // the strip under the Android navigation bar continues the navigation bar of this page
    navigationBarBackgroundColor: m3.surfaceContainer

    function openInvoice(key) {
        return _paymentFlow.openInvoice(key)
    }

    function openRequest(key) {
        return _paymentFlow.openRequest(key)
    }

    function showExport(data, helptext) {
        _paymentFlow.showExport(data, helptext)
    }

    function startSweep() {
        _paymentFlow.startSweep()
    }

    // Android back on a top level tab other than Wallet goes to the Wallet tab first
    function handleBack() {
        if (currentTab != 0) {
            currentTab = 0
            return true
        }
        return false
    }

    // Platurum: the entries of the navigation: the bar below, or the rail of a wide window (desktop/DesktopShell.qml)
    readonly property var navModel: [
        { iconName: 'account_balance_wallet', text: qsTr('Wallet') },
        { iconName: 'hub', text: qsTr('Channels'), badge: root._channelsBadge },
        { iconName: 'history', text: qsTr('History') },
        { iconName: 'settings', text: qsTr('Settings'), badge: root._settingsBadge, atBottom: true }
    ]
    function openSection(index) {
        currentTab = index
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Item {
            id: tabHome
            Layout.fillWidth: true
            Layout.fillHeight: true

            StackLayout {
                id: tabArea
                anchors.fill: parent  // (whatever its parent is at the time)
                currentIndex: root.currentTab

                HomeTab {
                    paymentFlow: _paymentFlow
                }
                ChannelsTab {
                    id: channelsTab
                }
                HistoryTab {}
                SettingsTab {}
            }
        }

        M3NavigationBar {
            Layout.fillWidth: true
            visible: m3.wide !== true
            currentIndex: root.currentTab
            onActivated: (index) => root.openSection(index)
            model: root.navModel
        }
    }

    PaymentFlow {
        id: _paymentFlow
    }

    Connections {
        target: Daemon
        function onWalletLoaded() {
            root.currentTab = 0  // a newly opened wallet starts on the Wallet tab
        }
    }
}
