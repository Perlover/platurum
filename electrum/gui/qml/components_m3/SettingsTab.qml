import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

import "controls"

// Settings tab: all settings of the classic Preferences screen, grouped, plus the Material 3 theme
// (Platurum: no interface style setting, the app is Material 3 only); Network and About open full screen. Also the body of SettingsPage (the
// settings without an open wallet, route app.routes.preferences; asPage: true).
//
// repeats: components/Preferences.qml:44-492 (settings, conditions, confirmations), :497-514
// (initial values) @ 4f36c4489; the language restart dialog repeats the form of the interface style
// restart dialog of components_m3/main.qml @ 4f36c4489 (removed in Platurum).
// repeats: components/Preferences.qml:437-537 (the background updates of the network graph and the row shown
// while Android restricts the app; Platurum: no battery question by itself, BR-26), :597-632 (the log file and its sharing: the explanation first, the file only after Yes), :649-654 (initial
// values) @ 88c6ff1bd.
//
// Every control SHOWS a binding to the backend property and WRITES only on a user action
// (userToggled / selected / moved / activated), so opening the screen writes nothing, and a write
// refused by the backend (a password prompt cancelled, a confirmation declined) leaves the control
// on the backend value. Classic strings keep the classic original under the 'Preferences' context.
Item {
    id: root

    // Platurum (BR-100): bitcoin or sat only (the owner, 19.11: no mBTC); a stored mBTC or bits becomes sat (QEConfig)
    readonly property var _baseunits: ['BTC', 'sat']
    readonly property var _fees: [500, 1000, 3000, 5000, 10000, 20000, 30000, 50000]
    readonly property bool _isAndroid: AppController.isAndroid()

    // true when shown as a page of the stack (SettingsPage, no wallet open), false as a tab of WalletMainView:
    // a page opens Network and About above itself (back returns here), the tab in place of the page above the
    // root, as the tabs and the overflow menu do
    property bool asPage: false

    function _open(url) {
        if (asPage)
            app.pushPage(url)
        else
            app.pushPageOnRoot(url)
    }

    // Values without a change signal (the plugin state; Config.setMaxBrightnessOnQrDisplay, whose
    // setter emits nothing) are kept here and read again after a write and whenever the tab is
    // shown (a page over it, e.g. Wallet details, may have changed them).
    // Platurum (BR-276): no «Synchronize labels» here: the app does not send labels to Electrum's server (the
    // `labels` plugin is switched off on Android at startup, electrum/gui/qml/__init__.py)
    property bool _psbtNostrEnabled: false
    property bool _maxBrightness: false

    function _readUnsignalled() {
        _psbtNostrEnabled = AppController.isPluginEnabled('psbt_nostr')
        _maxBrightness = Config.setMaxBrightnessOnQrDisplay
    }

    // This tab lives for the whole session (as a tab of WalletMainView). Bindings to a value read
    // through a slot (whether the wallet has a password, changed in Wallet details, a page over this
    // tab) depend on this, so the value is read again whenever the tab is shown.
    property int _shownRevision: 0

    // Biometrics.enable() is also called by Wallet details, with its own enablingFailed handler; only
    // a failure of an enabling started here is shown here.
    // Set when this tab starts one, cleared by its outcome and when the tab is hidden: the system
    // biometric prompt does not hide it, every other caller is a page over it.
    property bool _enablingBiometrics: false

    function _setPlugin(name, enabled) {
        AppController.setPluginEnabled(name, enabled)
        _readUnsignalled()
    }

    function _confirm(title, text, onYes) {
        var dialog = confirmDialog.createObject(app, { title: title, text: text })
        dialog.accepted.connect(onYes)
        dialog.open()
    }

    function _message(title, text) {
        var dialog = messageDialog.createObject(app, { title: title, text: text })
        dialog.open()
    }

    Component.onCompleted: _readUnsignalled()
    onVisibleChanged: {
        if (visible) {
            _readUnsignalled()
            _shownRevision++
        } else {
            _enablingBiometrics = false
        }
    }

    // Platurum: beside the pages of a wide window the tab stays shown
    Connections {
        target: m3.wide === true ? app.shell : null
        function onViewChanged() { if (root.visible) root._shownRevision++ }
    }

    Connections {
        target: Biometrics
        function onEnablingFailed(error) {
            if (!root._enablingBiometrics)
                return // started elsewhere, which shows its own message
            root._enablingBiometrics = false
            if (error === 'CANCELLED')
                return // don't show error popup
            root._message('', qsTranslate('Preferences', 'Failed to enable biometric authentication: ') + error)
        }
        function onIsEnabledChanged() {
            // enabled: done. A failure first disables (isEnabled false), then emits enablingFailed
            if (Biometrics.isEnabled)
                root._enablingBiometrics = false
        }
    }

    Flickable {
        anchors.fill: parent
        contentHeight: column.implicitHeight + 2 * m3.space16
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollIndicator.vertical: ScrollIndicator {}

        ColumnLayout {
            id: column
            y: m3.space8
            width: Math.min(parent.width, m3.maxContentWidth) - 2 * m3.screenMargin(parent.width)
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 0

            // ---------------------------------------------------------------- Appearance
            M3SectionHeader {
                Layout.fillWidth: true
                text: qsTr('Appearance')
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3SelectRow {
                    headline: qsTr('Theme')
                    model: [
                        { text: qsTr('System'), value: 'system' },
                        { text: qsTr('Light'), value: 'light' },
                        { text: qsTr('Dark'), value: 'dark' }
                    ]
                    currentValue: Config.m3Theme == 'light' || Config.m3Theme == 'dark' ? Config.m3Theme : 'system'
                    onSelected: (value) => { Config.m3Theme = value }
                }

                // the drawings of the icons (M3Theme.iconTheme): one of the themes the app offers, or a new one every day;
                // applies at once. The choice shows every theme in its own drawings (M3IconThemeDialog).
                M3ListItem {
                    id: iconThemeRow
                    headline: qsTr('Icon theme')
                    // the themes offered, then "A new theme every day" while there are two themes to take turns
                    readonly property var choices: {
                        var out = []
                        for (var i = 0; i < m3.iconThemes.length; i++)
                            out.push({ value: m3.iconThemes[i].value, text: m3.iconThemes[i].text,
                                       iconSet: m3.iconThemes[i].value })
                        if (m3.iconThemeDailyOffered)
                            out.push({ value: m3.iconThemeDaily, text: qsTr('A new theme every day'),
                                       supporting: qsTr('Each day the icons are drawn in another of these themes.') })
                        return out
                    }
                    supporting: {
                        for (var i = 0; i < choices.length; i++)
                            if (choices[i].value === m3.iconTheme)
                                return choices[i].text
                        return ''
                    }
                    onClicked: {
                        var dialog = iconThemeDialog.createObject(app, {
                            title: iconThemeRow.headline,
                            model: iconThemeRow.choices,
                            currentValue: m3.iconTheme
                        })
                        // the one place that writes the setting: the user's choice
                        dialog.selected.connect(function(value) { Config.m3IconTheme = value })
                        dialog.open()
                    }
                }

                // the size of all text, on top of the phone's font size (M3Theme.textScale); applies at once; at most 150 %:
                // the phone's font size multiplies it further (BR-74)
                M3SelectRow {
                    headline: qsTr('Text size')
                    model: [
                        { text: qsTr('As on the phone'), value: 100 },
                        { text: qsTr('%1 %').arg(125), value: 125 },
                        { text: qsTr('%1 %').arg(150), value: 150 }
                    ]
                    currentValue: Config.m3TextScale
                    onSelected: (value) => { Config.m3TextScale = value }
                }

                M3SelectRow {
                    headline: qsTranslate('Preferences', 'Language')
                    model: Config.languagesAvailable
                    currentValue: Config.language
                    // written only by "Close Platurum" / "On next start" of the restart dialog
                    onSelected: (value) => {
                        if (value != Config.language)
                            languageDialog.createObject(app, { language: value }).open()
                    }
                }

                M3SwitchRow {
                    headline: qsTranslate('Preferences', 'Increase brightness when displaying QR codes')
                    headlineMaxLines: 2
                    enabled: root._isAndroid
                    checked: root._maxBrightness && root._isAndroid
                    onUserToggled: (checked) => {
                        Config.setMaxBrightnessOnQrDisplay = checked
                        root._readUnsignalled()
                    }
                }
            }

            // ---------------------------------------------------------------- Amounts
            M3SectionHeader {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                text: qsTr('Amounts')
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3SelectRow {
                    headline: qsTranslate('Preferences', 'Base unit')
                    model: root._baseunits
                    currentValue: Config.baseUnit
                    onSelected: (value) => { Config.baseUnit = value }
                }

                M3SwitchRow {
                    headline: qsTranslate('Preferences', 'Fiat Currency')
                    checked: Daemon.fx.enabled
                    onUserToggled: (checked) => { Daemon.fx.enabled = checked }
                }

                M3SelectRow {
                    headline: qsTr('Currency')
                    enabled: Daemon.fx.enabled
                    model: {
                        // the list depends on the historic-rates switch, but currenciesChanged is
                        // never emitted: follow historicRatesChanged, from this tab or the classic screen
                        Daemon.fx.historicRates
                        return Daemon.fx.currencies
                    }
                    currentValue: Daemon.fx.fiatCurrency
                    // Platurum (BR-313, plan v2 D7): a pick here is the person's, as on the home card's ▼ — it holds
                    // until the mobile network's country changes again
                    onSelected: (value) => { Daemon.fx.pickCurrency(value) }
                }

                M3SwitchRow {
                    headline: qsTranslate('Preferences', 'Historic rates')
                    enabled: Daemon.fx.enabled
                    checked: Daemon.fx.historicRates
                    onUserToggled: (checked) => { Daemon.fx.historicRates = checked }
                }

                M3SelectRow {
                    headline: qsTranslate('Preferences', 'Exchange rate provider')
                    headlineMaxLines: 2
                    enabled: Daemon.fx.enabled
                    // the list follows the currency and the historic-rates switch
                    model: Daemon.fx.rateSources
                    currentValue: Daemon.fx.rateSource
                    onSelected: (value) => { Daemon.fx.rateSource = value }
                }
            }

            // ---------------------------------------------------------------- Security
            M3SectionHeader {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                text: qsTranslate('Preferences', 'Security')
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3SwitchRow {
                    // read again when the tab is shown (see _shownRevision): no signal follows a
                    // password set or removed in Wallet details
                    readonly property bool noWalletPassword: {
                        root._shownRevision
                        return Daemon.currentWallet ? Daemon.currentWallet.verifyPassword('') : true
                    }
                    headline: qsTranslate('Preferences', 'Request authentication for payments')
                    headlineMaxLines: 2
                    enabled: !!Daemon.currentWallet && !noWalletPassword
                    // showing the toggle as checked even if the wallet has no password would be misleading
                    checked: Config.paymentAuthentication && !(Daemon.currentWallet && noWalletPassword)
                    // turning it off asks for the wallet password (Config.onAuthRequired);
                    // a refusal emits paymentAuthenticationChanged and the binding shows "on" again
                    onUserToggled: (checked) => { Config.paymentAuthentication = checked }
                }

                M3SwitchRow {
                    headline: qsTranslate('Preferences', 'Biometric authentication')
                    headlineMaxLines: 2
                    // isAvailable checks phone support and if a fingerprint is enrolled on the system
                    enabled: Biometrics.isAvailable && !!Daemon.currentWallet
                    checked: Biometrics.isEnabled
                    onUserToggled: (checked) => {
                        if (!checked) {
                            Biometrics.disableProtected()
                        } else if (Daemon.singlePasswordEnabled) {
                            root._enablingBiometrics = true
                            Biometrics.enable(Daemon.singlePassword)
                        } else {
                            root._message(qsTranslate('Preferences', 'Unavailable'), [
                                qsTranslate('Preferences', 'Cannot activate biometric authentication because you have wallets with different passwords.'),
                                qsTranslate('Preferences', 'To use biometric authentication you first need to change all wallet passwords to the same password.')
                            ].join('\n'))
                        }
                    }
                }

                M3SwitchRow {
                    headline: qsTranslate('Preferences', 'Protect secrets from screenshots')
                    headlineMaxLines: 2
                    enabled: root._isAndroid
                    checked: !Config.alwaysAllowScreenshots && root._isAndroid
                    onUserToggled: (checked) => { Config.alwaysAllowScreenshots = !checked }
                }
            }

            // ---------------------------------------------------------------- Wallet behavior
            M3SectionHeader {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                text: qsTranslate('Preferences', 'Wallet behavior')
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3SwitchRow {
                    headline: qsTranslate('Preferences', 'Spend unconfirmed')
                    headlineMaxLines: 2
                    checked: Config.spendUnconfirmed
                    onUserToggled: (checked) => { Config.spendUnconfirmed = checked }
                }

                M3SwitchRow {
                    headline: Config.shortDescFor('WALLET_FREEZE_REUSED_ADDRESS_UTXOS')
                    headlineMaxLines: 3
                    checked: Config.freezeReusedAddressUtxos
                    onUserToggled: (checked) => { Config.freezeReusedAddressUtxos = checked }
                }
            }

            // ---------------------------------------------------------------- Lightning
            M3SectionHeader {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                text: qsTranslate('Preferences', 'Lightning')
            }

            M3ListGroup {
                Layout.fillWidth: true

                // Platurum (BR-259, design v2 2.8): the channel backup of the current wallet; the second line is the
                // title of its state
                M3ListItem {
                    objectName: 'channelBackupSettingsItem'
                    readonly property var backup: Daemon.currentWallet && Daemon.currentWallet.isLightning
                        ? Daemon.currentWallet.channelBackup : null
                    visible: !!backup
                    leadingIconName: 'backup'
                    headline: qsTranslate('ChannelBackup', 'Channel backup')
                    supporting: backup && backup.state.number > 0 ? backup.state.title : ''
                    supportingMaxLines: 3
                    onClicked: root._open(app.routes.channelBackup)
                }

                M3SliderRow {
                    readonly property int feeIndex: root._fees.indexOf(Config.lightningPaymentFeeMaxMillionths)
                    headline: Config.shortDescFor('LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS')
                    // the classic string, without its rich-text bold (M3Text is plain text); as the
                    // supporting line, which wraps, so that a long headline is not elided
                    supporting: qsTranslate('Preferences', '<b>%1%</b> of payment')
                        .arg(Config.lightningPaymentFeeMaxMillionths / 10000)
                        .replace(/<\/?b>/g, '')
                    from: 0
                    to: root._fees.length - 1
                    stepSize: 1
                    snapMode: Slider.SnapAlways
                    value: Math.max(0, feeIndex)
                    onMoved: (value) => {
                        var fee = root._fees[Math.round(value)]
                        if (fee !== undefined && fee != Config.lightningPaymentFeeMaxMillionths)
                            Config.lightningPaymentFeeMaxMillionths = fee
                    }
                }

                // the updates of the network graph while the app is not in use (Android only); the rows that
                // depend on the switch are indented
                M3SwitchRow {
                    visible: root._isAndroid && Config.useGossip
                    headline: qsTranslate('Preferences', 'Update the network graph in the background')
                    headlineMaxLines: 2
                    checked: Config.gossipBackgroundSync
                    // Platurum (BR-26): no battery question here either; the row below has the button
                    onUserToggled: (checked) => { Config.gossipBackgroundSync = checked }
                }

                M3SelectRow {
                    visible: root._isAndroid && Config.useGossip && Config.gossipBackgroundSync
                    startPadding: m3.space16 + m3.space24
                    headline: qsTranslate('Preferences', 'Update every')
                    model: [
                        { text: qsTranslate('Preferences', '1 hour'), value: 60 },
                        { text: qsTranslate('Preferences', '2 hours'), value: 120 },
                        { text: qsTranslate('Preferences', '4 hours'), value: 240 },
                        { text: qsTranslate('Preferences', '8 hours'), value: 480 }
                    ]
                    currentValue: Config.gossipBackgroundSyncInterval
                    onSelected: (value) => {
                        if (value != Config.gossipBackgroundSyncInterval)
                            Config.gossipBackgroundSyncInterval = value
                    }
                }

                M3SwitchRow {
                    visible: root._isAndroid && Config.useGossip && Config.gossipBackgroundSync
                    startPadding: m3.space16 + m3.space24
                    headline: qsTranslate('Preferences', 'Only on unmetered networks (Wi-Fi)')
                    headlineMaxLines: 2
                    checked: Config.gossipBackgroundSyncUnmeteredOnly
                    onUserToggled: (checked) => { Config.gossipBackgroundSyncUnmeteredOnly = checked }
                }

                M3SwitchRow {
                    visible: root._isAndroid && Config.useGossip && Config.gossipBackgroundSync
                    startPadding: m3.space16 + m3.space24
                    headline: qsTranslate('Preferences', 'Only while charging')
                    headlineMaxLines: 2
                    checked: Config.gossipBackgroundSyncChargingOnly
                    onUserToggled: (checked) => { Config.gossipBackgroundSyncChargingOnly = checked }
                }

                // shown while the OS restricts the app in the background (Network.backgroundRestricted is false
                // unless the background updates are on); "Allow" asks the OS to exempt the app (its own dialog when
                // the build declares the permission, else its battery settings). Platurum (BR-26): usually not needed,
                // the text says so
                // (an Item, not margins of the layout: the divider of the group is drawn at the top of the row)
                Item {
                    visible: Network.backgroundRestricted
                    Layout.fillWidth: true
                    implicitHeight: restrictedColumn.implicitHeight + 2 * m3.space8

                    ColumnLayout {
                        id: restrictedColumn
                        // (indented under the row's text: from the right in the mirrored app, BR-138)
                        x: LayoutMirroring.enabled ? m3.space16 : m3.space16 + m3.space24
                        y: m3.space8
                        // (as wide on either side: the indent and the end margin, whichever side x is on)
                        width: parent.width - m3.space16 - m3.space24 - m3.space16
                        spacing: m3.space4

                        M3InfoText {
                            Layout.fillWidth: true
                            compact: true
                            textFormat: Text.PlainText
                            text: qsTranslate('Preferences', 'Usually not needed. If the background map updates stop arriving even on Wi-Fi, let Platurum run in the background without battery restrictions.')
                        }
                        M3Button {
                            Layout.alignment: Qt.AlignRight
                            variant: 'text'
                            text: qsTranslate('Preferences', 'Allow')
                            onClicked: Network.requestUnrestrictedBackground()
                        }
                    }
                }

                // Platurum (BR-391, track watch-reminder plan v2 D5): shown while Android (12+) may pause the app when it
                // is not opened for long, which stops the check of the channels (Network.unusedAppRestricted: channels
                // watched, «Pause app activity if unused» on); the button opens the app's system screen with that
                // setting. The same shape as the battery note above: no headline, the text and a text button; it stays
                // when the card of the Channels tab (UnusedAppCard.qml, BR-539) is hidden
                Item {
                    objectName: 'unusedAppRow'
                    visible: typeof Network !== 'undefined' && Network !== null && Network.unusedAppRestricted === true
                    Layout.fillWidth: true
                    implicitHeight: unusedAppColumn.implicitHeight + 2 * m3.space8

                    ColumnLayout {
                        id: unusedAppColumn
                        x: m3.space16
                        y: m3.space8
                        width: parent.width - x - m3.space16
                        spacing: m3.space4

                        M3InfoText {
                            Layout.fillWidth: true
                            compact: true
                            textFormat: Text.PlainText
                            text: qsTranslate('Preferences', 'Android may pause Platurum if it is not opened for a few months, and then it cannot check your channels while it is closed. Turn off pausing for Platurum in its settings.')
                        }
                        M3Button {
                            Layout.alignment: Qt.AlignRight
                            variant: 'text'
                            text: qsTranslate('Preferences', 'Open settings')
                            onClicked: Network.openUnusedAppSettings()
                        }
                    }
                }

                M3SwitchRow {
                    headline: qsTranslate('Preferences', 'Create recoverable channels')
                    headlineMaxLines: 2
                    checked: Config.useRecoverableChannels
                    onUserToggled: (checked) => {
                        if (checked) {
                            Config.useRecoverableChannels = true
                        } else {
                            root._confirm(qsTranslate('Preferences', 'Are you sure?'),
                                qsTranslate('Preferences', 'This option allows you to recover your lightning funds if you lose your device, or if you uninstall this app while lightning channels are active. Do not disable it unless you know how to recover channels from backups.'),
                                function() { Config.useRecoverableChannels = false })
                        }
                    }
                }
            }

            // ---------------------------------------------------------------- Advanced
            M3SectionHeader {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                text: qsTranslate('Preferences', 'Advanced')
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3SwitchRow {
                    headline: qsTranslate('Preferences', 'Nostr Cosigner')
                    headlineMaxLines: 2
                    checked: root._psbtNostrEnabled
                    onUserToggled: (checked) => root._setPlugin('psbt_nostr', checked)
                }

                M3SwitchRow {
                    headline: qsTranslate('Preferences', 'Enable debug logs (for developers)')
                    headlineMaxLines: 2
                    enabled: Config.canToggleDebugLogs
                    checked: Config.enableDebugLogs
                    onUserToggled: (checked) => { Config.enableDebugLogs = checked }
                }

                M3SwitchRow {
                    visible: root._isAndroid
                    headline: qsTranslate('Preferences', 'Write a log file, to send it to the developers if something goes wrong')
                    headlineMaxLines: 100   // BR-231: never cut (ru, hy, ky need more than 3 lines)
                    checked: Config.writeLogsToDisk
                    onUserToggled: (checked) => { Config.writeLogsToDisk = checked }
                }

                // first what the file contains, the file is shared only after Yes; the window stays and says so while
                // the log is collected (BR-733, ShareLogDialog)
                M3ListItem {
                    visible: root._isAndroid && Config.writeLogsToDisk
                    startPadding: m3.space16 + m3.space24
                    headline: qsTranslate('Preferences', 'Share log file')
                    leadingIconName: 'share'
                    onClicked: {
                        var dialog = shareLogDialog.createObject(app, {
                            title: qsTranslate('Preferences', 'Share log file'),
                            text: qsTranslate('Preferences', 'The file will contain the part of the log about Lightning payments and the network graph: amounts, times, fees, routes and errors. Node ids, channels, invoices, payment hashes and secrets, transactions, addresses, IP addresses and the names of your wallets are replaced by labels that cannot be turned back into them: the same value gets the same label, also in the logs you share later. On Android 10 and later, a copy is saved in Downloads. Send it only to the developers.'),
                            cancelText: qsTranslate('main', 'Cancel')
                        })
                        dialog.accepted.connect(function() {
                            AppController.shareLogFile(dialog)
                        })
                        dialog.open()
                    }
                }

                // Platurum (BR-95): the log with nothing anonymised, for a developer the user trusts. The consent
                // window is the backend's: this row can only ask for it, and the backend collects the log only
                // after that window was accepted (AppController.askToShareFullLogFile)
                M3ListItem {
                    objectName: 'shareFullLogRow'
                    visible: root._isAndroid && Config.writeLogsToDisk
                    startPadding: m3.space16 + m3.space24
                    headline: qsTranslate('Preferences', 'Share full log file')
                    // (on one line the name is cut on a narrow phone in the languages where it is long, and in
                    // some of them the word that is lost is the one that tells this row from the row above; at the
                    // largest text size two lines are still too few for some, e.g. Spanish and Greek)
                    headlineMaxLines: 3
                    leadingIconName: 'share'
                    onClicked: AppController.askToShareFullLogFile()
                }
            }

            // ---------------------------------------------------------------- More
            M3SectionHeader {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                text: qsTr('More')
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3ListItem {
                    headline: qsTr('Network')
                    supporting: Network.isConnected ? Network.server : qsTr('Disconnected')
                    leadingIconName: Network.isConnected ? 'sync' : 'cloud_off'
                    trailing: chevron
                    onClicked: root._open(app.routes.networkOverview)
                }
                M3ListItem {
                    objectName: 'settingsAboutRow'
                    headline: qsTranslate('main', 'About')
                    // BR-256: the node settings/about of the news (qenews.py)
                    badge: typeof News !== 'undefined' && News !== null && News.lit.indexOf('settings/about') >= 0
                    leadingIconName: 'info'
                    trailing: chevron
                    onClicked: root._open(app.routes.about)
                }
            }

            Flow {
                Layout.fillWidth: true
                Layout.topMargin: m3.space16
                spacing: m3.space8

                M3Chip {
                    visible: Network.isTestNet
                    tone: 'tertiary'
                    iconName: 'info'
                    text: Network.networkName
                    onClicked: root._open(app.routes.networkOverview)
                }
                M3Chip {
                    tone: Network.isConnected ? '' : 'error'
                    iconName: Network.isConnected ? 'check_circle' : 'cloud_off'
                    text: Network.isConnected ? qsTr('Connected') : qsTr('Disconnected')
                    onClicked: root._open(app.routes.networkOverview)
                }
            }
        }
    }

    Component {
        id: chevron
        M3Icon {
            iconName: 'chevron_right'
            color: m3.surfaceVariantOn
        }
    }

    Component {
        id: shareLogDialog
        ShareLogDialog {
            onClosed: destroy()
        }
    }

    // Language change: three choices; Config.language is written only by "Close Platurum" and "On next start",
    // "Cancel" changes nothing.
    Component {
        id: iconThemeDialog
        M3IconThemeDialog {
            onClosed: destroy()
        }
    }

    Component {
        id: languageDialog
        M3Dialog {
            id: dialog

            property string language

            title: qsTranslate('Preferences', 'Language')
            text: qsTranslate('Preferences', 'Please restart Platurum to activate the new GUI settings')

            // "Close Platurum" closes the app only from onClosed, once this dialog is off the screen, and the dialog
            // closes without its exit animation. When the app was closed right after accept(), the dialog was still on
            // the screen playing its exit animation as the window was destroyed, and it laid out its text again after
            // the Qt GUI application was gone (SIGABRT, measured on the Android 14 emulator with Qt 6.10, with the
            // interface style dialog this one was copied from). Without the animation `closed` comes at once (inside
            // doAccept), so no back key or page change gets in between.
            property bool _closeApp: false

            function choose(close_app) {
                Config.language = dialog.language
                if (close_app) {
                    dialog._closeApp = true
                    dialog.exit = null
                }
                dialog.doAccept()
            }

            buttons: [
                M3Button {
                    variant: 'text'
                    text: qsTranslate('main', 'Close Platurum')
                    onClicked: dialog.choose(true)
                },
                M3Button {
                    variant: 'text'
                    text: qsTranslate('main', 'On next start')
                    onClicked: dialog.choose(false)
                },
                M3Button {
                    variant: 'text'
                    text: qsTranslate('main', 'Cancel')
                    onClicked: dialog.doReject()
                }
            ]

            onClosed: {
                var closeApp = dialog._closeApp
                destroy()
                if (closeApp) {
                    // same path as the confirmation of "Close Platurum?" in goBack() (main.qml)
                    AppController.wantClose = true
                    app.close()
                }
            }
        }
    }

    // "Are you sure?" with No / Yes; accepted only by Yes (the switch stays on the backend value otherwise)
    Component {
        id: confirmDialog
        M3Dialog {
            id: dialog
            buttons: [
                M3Button {
                    variant: 'text'
                    text: qsTranslate('MessageDialog', 'Yes')
                    onClicked: dialog.doAccept()
                },
                M3Button {
                    variant: 'text'
                    text: qsTranslate('MessageDialog', 'No')
                    onClicked: dialog.doReject()
                }
            ]
            onClosed: destroy()
        }
    }

    Component {
        id: messageDialog
        M3Dialog {
            id: dialog
            buttons: [
                M3Button {
                    variant: 'text'
                    text: qsTranslate('MessageDialog', 'Ok')
                    onClicked: dialog.doAccept()
                }
            ]
            onClosed: destroy()
        }
    }
}
