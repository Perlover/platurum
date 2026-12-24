import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// Channels tab of the Material 3 GUI (the Lightning channels right in the tab, replaces the classic
// Channels page that the tab used to open full screen).
// repeats: components/Channels.qml:10-168: the summary (number of open channels, what can be sent /
// received), the channel list over Daemon.currentWallet.channelModel with the "Channel backups" section and the
// empty-list text, a tap opens the channel details (route app.routes.channelDetails with `channelid`, as the
// classic push of ChannelDetails.qml with { channelid: model.cid }), Swap (app.startSwap()) and Open Channel with
// their conditions; Open Channel with no channel yet first shows the Lightning warning and asks whether to create
// the first channel (Channels.qml:137-153; only on this path, BalanceDetailsPage opens the dialog
// directly), then opens app.openChannelDialog (the one factory of both paths).
// The model and the amounts are bound only while the wallet has Lightning (the channel model of a wallet without
// lnworker logs "lnworker should be defined", qechannellistmodel.py:128-133): a wallet without Lightning gets a
// note (as the classic wallet menu hides Channels for it), and once Lightning is enabled in Wallet details
// (isLightningChanged) the list appears without a restart.
// Layout: summary, then the two actions as tonal buttons, then the list (one scrolling view; rows in
// a column of at most m3.maxContentWidth, as M3HistoryList).
// Strings carried over keep the translation context of the classic file (qsTranslate('Channels', ...)).
Item {
    id: root

    readonly property bool _lightning: Daemon.currentWallet !== null && Daemon.currentWallet.isLightning
    readonly property bool _canEnable: Daemon.currentWallet !== null && !_lightning && Daemon.currentWallet.canHaveLightning

    // Platurum (BR-539): the tab from its beginning, wherever the person left it (WalletMainView: opened by its dot,
    // which stands for something at the top of this tab)
    readonly property bool atBeginning: listview._atBeginning
    function showBeginning() {
        listview._atBeginning = true
        if (listview.height > 0)
            listview.positionViewAtBeginning()
    }

    // Channels.qml:137-153
    function openChannel() {
        if (Daemon.currentWallet.channelModel.count == 0) {
            var txt = Daemon.currentWallet.channelModel.lightningWarningMessage() + '\n\n' +
                qsTranslate('Channels', 'Do you want to create your first channel?')
            var confirmdialog = app.messageDialog.createObject(root, {
                text: txt,
                yesno: true
            })
            confirmdialog.accepted.connect(function () {
                var dialog = app.openChannelDialog.createObject(root)
                dialog.open()
            })
            confirmdialog.open()
        } else {
            var dialog = app.openChannelDialog.createObject(root)
            dialog.open()
        }
    }

    // ------------------------------------------------ no Lightning
    Flickable {
        anchors.fill: parent
        visible: !root._lightning
        contentHeight: Math.max(height, stub.implicitHeight + 2 * m3.space16)
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: stub
            y: Math.max(m3.space16, (parent.height - implicitHeight) / 3)
            width: Math.min(parent.width, m3.maxContentWidth) - 2 * m3.screenMargin(parent.width)
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: m3.space16

            M3Icon {
                Layout.alignment: Qt.AlignHCenter
                iconName: 'hub'
                size: 48
                color: m3.surfaceVariantOn
            }
            M3Text {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                role: 'titleMedium'
                text: qsTr('This wallet has no Lightning')
            }
            // the wallet can have Lightning: Wallet details has "Enable Lightning"
            M3Text {
                Layout.fillWidth: true
                visible: root._canEnable
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                text: qsTr('Lightning can be enabled in Wallet details.')
            }
            M3Button {
                Layout.alignment: Qt.AlignHCenter
                visible: root._canEnable
                variant: 'tonal'
                text: qsTranslate('WalletMainView', 'Wallet details')
                onClicked: app.pushPageOnRoot(app.routes.walletDetails)
            }
        }
    }

    // ------------------------------------------------ Lightning
    ListView {
        id: listview
        anchors.fill: parent
        visible: root._lightning
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        bottomMargin: m3.space16
        model: root._lightning ? Daemon.currentWallet.channelModel : null

        readonly property int _margin: m3.screenMargin(width)
        readonly property int _columnWidth: Math.min(width, m3.maxContentWidth) - 2 * _margin
        readonly property bool _empty: !root._lightning || count == 0

        // Platurum (BR-539): at its beginning the list stays there when its header grows or shrinks (the card «Channel
        // checks in the background», the backup's row, texts that wrap once the tab has its width): a ListView keeps
        // contentY then, which leaves the title and the top of the card above the edge. A list the person scrolled away
        // stays where it is, until they are back at the beginning. Not while the tab has no height (never opened yet):
        // the beginning is placed wrong there
        property bool _atBeginning: true
        onMovementStarted: _atBeginning = false
        onMovementEnded: _atBeginning = atYBeginning
        onAtYBeginningChanged: if (atYBeginning) _atBeginning = true
        onOriginYChanged: if (_atBeginning && height > 0) Qt.callLater(positionViewAtBeginning)

        header: Item {
            width: ListView.view.width
            height: summary.implicitHeight + m3.space16

            ColumnLayout {
                id: summary
                y: m3.space16
                width: listview._columnWidth
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: m3.space16

                M3Text {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    role: 'titleMedium'
                    text: root._lightning
                        ? qsTranslate('Channels', 'You have %1 open channel', 'You have %1 open channels',
                                      Daemon.currentWallet.channelModel.numOpenChannels).arg(Daemon.currentWallet.channelModel.numOpenChannels)
                        : ''
                }

                // Platurum (BR-259, design v2 2.8): the state row of the wallet's channel backup (states 2-8, texts and
                // buttons from QEChannelBackup.state); the whole row opens Settings → "Channel backup", a button is its
                // own target. Seen while there is a channel or a record until REDEEMED.
                M3Card {
                    id: backupRow
                    objectName: 'channelBackupStateRow'
                    readonly property var backup: root._lightning ? Daemon.currentWallet.channelBackup : null
                    readonly property var st: backup ? backup.state : ({ number: 0 })
                    Layout.fillWidth: true
                    visible: st.number > 0
                    clickable: true
                    color: st.tone === 'error' ? m3.errorContainer : st.tone === 'warn' ? m3.tertiaryContainer : m3.surfaceContainerLow
                    contentColor: st.tone === 'error' ? m3.errorContainerOn : st.tone === 'warn' ? m3.tertiaryContainerOn : m3.surfaceOn
                    onClicked: app.pushPageOnRoot(app.routes.channelBackup)

                    function act(action, place) {
                        // BR-729: a button of the row pressed is the row pressed (the page of a tap on the row says it itself)
                        if (backup && typeof backup.dotRowPressed === 'function')
                            backup.dotRowPressed()
                        // Platurum (BR-259, track open-gate, plan v2 Р13): state 1, an own opening waits for its backup
                        if (action.indexOf('gate_') === 0) {
                            var gate = Daemon.currentWallet ? Daemon.currentWallet.channelGate : null
                            if (gate)
                                gate.act(action, place)
                            return
                        }
                        // Platurum (BR-259, track restore-lightning, plan v2 Р11): «View» of a stopped place
                        if (action === 'found') {
                            app.pushPage(app.routes.channelBackupRestore, { place: place })
                            return
                        }
                        if (action === 'share')
                            backup.share()
                        else if (action === 'retry' || action === 'savenow')
                            backup.saveNow()
                        else if (action === 'rewrite')
                            backup.writeAgain(place)
                        else if (action === 'look')
                            app.pushPageOnRoot(app.routes.channelBackup)
                        else if (action === 'protect' || action === 'choose') {
                            var component = Qt.createComponent(Qt.resolvedUrl('ChannelBackupSheet.qml'))
                            if (component.status !== Component.Ready) {
                                console.log('M3: cannot load ChannelBackupSheet.qml')
                                return
                            }
                            var sheet = component.createObject(app, { backup: backup })
                            if (sheet)
                                sheet.open()
                        }
                    }

                    ColumnLayout {
                        width: parent.width
                        spacing: m3.space8
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: m3.space8
                            M3Icon {
                                iconName: 'backup'
                                size: 20
                                color: backupRow.contentColor
                            }
                            M3Text {
                                objectName: 'channelBackupStateTitle'
                                Layout.fillWidth: true
                                role: 'titleSmall'
                                color: backupRow.contentColor
                                wrapMode: Text.Wrap
                                text: backupRow.st.title || ''

                                // BR-729: what lit the dot of the tab, until it is pressed or its cause is gone
                                M3Badge {
                                    inRow: true
                                    afterText: true
                                    visible: !!backupRow.backup && backupRow.backup.rowDot === true
                                }
                            }
                        }
                        Repeater {
                            model: backupRow.st.lines || []
                            M3Text {
                                required property string modelData
                                Layout.fillWidth: true
                                role: 'bodyMedium'
                                color: backupRow.contentColor
                                wrapMode: Text.Wrap
                                text: modelData
                            }
                        }
                        // the buttons side by side when they fit, else one above the other
                        Flow {
                            Layout.fillWidth: true
                            spacing: m3.space8
                            visible: (backupRow.st.buttons || []).length > 0
                            Repeater {
                                model: backupRow.st.buttons || []
                                M3Button {
                                    required property var modelData
                                    objectName: 'channelBackupStateButton'
                                    variant: 'tonal'
                                    text: modelData.text
                                    onClicked: backupRow.act(modelData.action, modelData.place || '')
                                }
                            }
                        }
                    }
                }

                // Platurum (BR-539): «Channel checks in the background» (UnusedAppCard.qml). Below the backup's row: that
                // row asks for an action that keeps the funds recoverable now, this one for a setting that matters only
                // after months without opening the app
                UnusedAppCard {
                    Layout.fillWidth: true
                }

                M3ListGroup {
                    Layout.fillWidth: true

                    ChannelsAmountRow {
                        title: qsTranslate('Channels', 'You can send')
                        amount: root._lightning ? Daemon.currentWallet.lightningCanSend : null
                        explainTopic: root._lightning ? 'canSend' : ''
                    }
                    ChannelsAmountRow {
                        title: qsTranslate('Channels', 'You can receive')
                        // Platurum (BR-540, plan receive-parts-ui v1 D1, D2): M, the figure of the home tile; «≈» while
                        // it is above the one-payment figure X
                        amount: root._lightning ? Daemon.currentWallet.lightningCanReceiveParts : null
                        prefix: root._lightning && Daemon.currentWallet.lightningCanReceiveParts.satsInt
                            > Daemon.currentWallet.lightningCanReceive.satsInt ? m3.approxPrefix : ''
                        explainTopic: root._lightning ? 'canReceive' : ''
                    }
                    // Platurum (BR-39): the wallet's own node id, to give to a node or a service that opens a
                    // channel to you; the share window says how other nodes can (while the core's
                    // has_recoverable_channels() holds: deterministic node id, not listening, the setting on, it
                    // accepts an incoming channel only from a node the user pressed Connect on, BR-52, BR-78)
                    M3DetailRow {
                        visible: root._lightning
                        label: qsTranslate('WalletDetails', 'Lightning Node ID')
                        text: root._lightning ? Daemon.currentWallet.lightningNodePubkey : ''
                        monospace: true
                        shareable: true
                        customShare: true
                        onShareClicked: {
                            var help = Daemon.currentWallet.lightningHasRecoverableChannels
                                ? qsTranslate('Channels', 'Other nodes can open a channel to you only after you connect to them (Open channel → Connect).')
                                : qsTranslate('Channels', 'A channel another node opens to you cannot be recovered from your seed: the wallet keeps it in the channel backup.')
                            var dialog = app.genericShareDialog.createObject(app, {
                                title: qsTranslate('WalletDetails', 'Lightning Node ID'),
                                text: Daemon.currentWallet.lightningNodePubkey,
                                text_help: help
                            })
                            dialog.open()
                        }
                    }
                }

                // side by side when both labels fit, else one above the other
                GridLayout {
                    id: actions
                    Layout.fillWidth: true
                    columns: 2 * Math.max(swapButton.implicitWidth, channelButton.implicitWidth) + columnSpacing <= width ? 2 : 1
                    rowSpacing: m3.space8
                    columnSpacing: m3.space8

                    M3Button {
                        id: swapButton
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        variant: 'tonal'
                        text: qsTranslate('Channels', 'Swap')
                        enabled: root._lightning && (Daemon.currentWallet.lightningCanSend.satsInt > 0 ||
                            (Daemon.currentWallet.lightningCanReceive.satsInt > 0 && Daemon.currentWallet.confirmedBalance.satsInt > 0))
                        iconName: 'swap_horiz'
                        onClicked: app.startSwap()
                    }

                    M3Button {
                        id: channelButton
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        variant: 'tonal'
                        // Platurum (BR-30): opens without funds too (suggestion and search to look at); the dialog's
                        // own button waits for funds, and the note below says why
                        enabled: root._lightning && Daemon.currentWallet.canHaveLightning
                        text: qsTranslate('Channels', 'Open Channel')
                        iconName: 'bolt'
                        onClicked: root.openChannel()
                    }
                }

                // Platurum (BR-30): why a channel cannot be opened yet; BR-372: by the open-channel window's own rule
                // ('' once the coins "Spend unconfirmed" allows hold more than the reserve: QEWallet.channelFundingNote)
                M3InfoText {
                    Layout.fillWidth: true
                    compact: true
                    textFormat: Text.PlainText
                    text: root._lightning && Daemon.currentWallet.canHaveLightning ? Daemon.currentWallet.channelFundingNote : ''
                    visible: text !== ''
                }

                M3SectionHeader {
                    Layout.fillWidth: true
                    Layout.bottomMargin: -m3.space16
                    visible: !listview._empty
                    text: qsTranslate('Channels', 'Lightning Channels')
                }

                // the empty list (Channels.qml:105-114)
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: m3.space32
                    visible: listview._empty
                    spacing: m3.space16

                    M3Icon {
                        Layout.alignment: Qt.AlignHCenter
                        iconName: 'hub'
                        size: 48
                        color: m3.surfaceVariantOn
                    }
                    M3Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        role: 'bodyLarge'
                        color: m3.surfaceVariantOn
                        text: qsTranslate('Channels', 'No Lightning channels yet in this wallet')
                    }
                }
            }
        }

        // Channels.qml:79-91: a label above the backups only
        section.property: 'is_backup'
        section.criteria: ViewSection.FullString
        section.delegate: Item {
            required property string section
            width: ListView.view.width
            height: section == 'true' ? backupsHeader.implicitHeight : 0
            M3SectionHeader {
                id: backupsHeader
                visible: section == 'true'
                width: listview._columnWidth
                anchors.horizontalCenter: parent.horizontalCenter
                text: qsTranslate('Channels', 'Channel backups')
            }
        }

        delegate: Item {
            width: ListView.view.width
            height: row.height
            M3ChannelDelegate {
                id: row
                width: listview._columnWidth + 2 * m3.space16
                anchors.horizontalCenter: parent.horizontalCenter
                onClicked: {
                    app.pushPage(app.routes.channelDetails, { 'channelid': model.cid })
                }
            }
        }

        ScrollIndicator.vertical: ScrollIndicator { }
    }

    // a title and an amount (with fiat, as the classic FormattedAmount) in one row; with a text size above 100 % an
    // amount wider than half the row, or one that does not fit on one line beside the whole title, goes below its title
    // (the title then has the whole row and wraps between its words), and the amount never takes more than the row
    // (M3Amount shrinks and wraps inside it: never cut, BR-55).
    // Platurum (BR-156): with an `explainTopic` the title carries the info glyph (28 dp more for the one-line rule) and
    // the whole row — up to the group's edges: the button extends over the row's margins — opens the explanation
    // window of that topic. The root is an Item with the margins of the former GridLayout root, the grid fills it:
    // the row is drawn where it was.
    component ChannelsAmountRow: Item {
        id: amountRow
        property string title
        property var amount
        property string prefix: ''   // BR-540: M3Amount.prefix ('' or m3.approxPrefix)
        property string explainTopic: ''
        // the row's width, from its parent (not from this row: that one grows with what it holds)
        readonly property real _width: parent ? parent.width - Layout.leftMargin - Layout.rightMargin : 0
        readonly property real _amountWidth: amountLoader.item ? amountLoader.item.oneLineWidth : 0
        // the title on one line (a Text's implicit width does not depend on its wrapping), with the glyph
        readonly property real _titleWidth: titleText.labelImplicitWidth + (explainTopic !== '' ? 28 : 0)

        Layout.fillWidth: true
        Layout.leftMargin: m3.space16
        Layout.rightMargin: m3.space16
        Layout.topMargin: m3.space12
        Layout.bottomMargin: m3.space12
        implicitWidth: amountGrid.implicitWidth
        implicitHeight: amountGrid.implicitHeight

        GridLayout {
            id: amountGrid
            anchors.fill: parent
            columns: m3.textScale > 1 && (amountRow._amountWidth > amountRow._width / 2
                                          || amountRow._titleWidth + columnSpacing + amountRow._amountWidth > amountRow._width)
                ? 1 : 2
            columnSpacing: m3.space16
            rowSpacing: 0

            M3InfoLabel {
                id: titleText
                Layout.fillWidth: true
                role: 'bodyLarge'
                wrapMode: Text.Wrap
                text: amountRow.title
                iconShown: amountRow.explainTopic !== ''
                target: amountRow
                insetLeft: m3.space16
                insetRight: m3.space16
                insetTop: m3.space12
                insetBottom: m3.space12
                onExplain: app.explainMoney(amountRow.explainTopic, false)
            }
            Loader {
                id: amountLoader
                Layout.alignment: Qt.AlignRight
                Layout.preferredWidth: Math.min(amountRow._amountWidth, amountRow._width)
                active: amountRow.amount !== null && amountRow.amount !== undefined
                sourceComponent: M3Amount {
                    amount: amountRow.amount
                    prefix: amountRow.prefix
                    role: 'titleMedium'
                    unitRole: 'bodyMedium'
                    fiatRole: 'bodySmall'
                }
            }
        }
    }
}
