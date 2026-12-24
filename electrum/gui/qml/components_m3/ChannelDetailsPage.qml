import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// Lightning channel details of the Material 3 GUI (route app.routes.channelDetails, opened from the channel list of
// the Channels tab; replaces the classic ChannelDetails).
// repeats: components/ChannelDetails.qml:10-482: the page contract (the only property `channelid`, not
// required, as in the classic page), the
// ChannelDetails object; node name, state (highlighted when OPEN);
// capacity and ratio: the capacity bar (not for redeemed / closed channels and backups), capacity, local balance,
// can send and can receive (n/a while the channel is not open, n/a (frozen) while frozen) with Freeze / Unfreeze
// (freezeForSending() / freezeForReceiving()); the technical properties and their conditions (short channel ID,
// local and remote SCID alias, initiator, channel type, current feerate, backup type, remote node ID, funding
// outpoint, closing transaction) with sharing; the funding and the closing transaction open the transaction details
// (the classic pushes TxDetails.qml, here the route app.routes.txDetails with the same `txid`); Backup (Platurum,
// BR-259: the page of the one backup of all the channels, app.routes.channelBackup), Close channel
// (CloseChannelDialog with `channelid`) and Delete channel ("Are you sure?", then deleteChannel(), back to the list,
// the history and the channel list updated) with their conditions.
// Layout: the details are M3DetailRow rows in groups; Backup and Close channel are buttons below
// the content; Delete channel, rare and destructive, is in the overflow menu of the top app bar (`m3Actions`).
// The close dialog is not destroyed when it closes, as in the classic (ChannelDetails.qml:478-481): it lives until
// the page goes, so the result of a close still running when the dialog was closed with X or back (its
// channelCloseSuccess message) still reaches the user.
// Strings keep the translation context of the classic file (qsTranslate('ChannelDetails', ...)).
M3Page {
    id: root
    noticeArea: flickable  // BR-715: the notice stands above the rows below it

    property string channelid

    // Platurum (BR-163): the status and the figures of the rows with an explanation window, from the wallet's money
    // snapshot (the same as those windows): {} when it has nothing for this channel — the rows then keep their former
    // rule and carry no ⓘ (Capacity always has one: its window is a general text)
    readonly property var _ws: channeldetails.walletStatus
    function _naText(field) {
        switch (field) {
        case 'offline': return qsTranslate('ChannelDetails', 'n/a (offline)')
        case 'connecting': return qsTranslate('ChannelDetails', 'n/a (connecting)')
        // (BR-192: 'trampoline' is the core's code of a channel it freezes for sending while it has no map of the
        // network. The app has the map before any wallet opens (main.qml starts the network first, TestStartOrder);
        // it loses it only at exit, in daemon.stop(), which ends the GUI's main loop before it stops the wallets and
        // then the network — unfalsifiable by a cell, because the claim is that no frame is drawn once that loop is
        // over. Kept for safety: the channel is frozen, and the page says so)
        case 'frozen':
        case 'trampoline': return qsTranslate('ChannelDetails', 'n/a (frozen)')
        case 'closing': return qsTranslate('ChannelDetails', 'n/a (closing)')
        }
        return qsTranslate('ChannelDetails', 'n/a (channel not open)')
    }

    title: !channeldetails.isBackup
        ? qsTranslate('ChannelDetails', 'Lightning Channel')
        : qsTranslate('ChannelDetails', 'Channel Backup')

    // ChannelDetails.qml:439-459 (Delete channel): the overflow menu, shown when the channel can be deleted
    property list<Item> m3Actions: [
        M3IconButton {
            visible: channeldetails.canDelete
            tooltip: qsTr('More options')
            iconName: 'more_vert'
            onClicked: overflowMenu.open()
        }
    ]

    // ChannelDetails.qml:433-436
    function closeChannel() {
        var dialog = closechannel.createObject(root, { channelid: channelid })
        dialog.open()
    }

    // ChannelDetails.qml:445-458
    function deleteChannel() {
        var dialog = app.messageDialog.createObject(root, {
            title: qsTranslate('ChannelDetails', 'Are you sure?'),
            text: channeldetails.isBackup ? '' : qsTranslate('ChannelDetails', 'This will purge associated transactions from your wallet history.'),
            yesno: true
        })
        dialog.accepted.connect(function() {
            // BR-333: refused (the rule turned since the menu offered it): nothing deleted, the page and the list's row
            // stay; the slot re-read the page — the menu item is gone, the progress line says why
            if (!channeldetails.deleteChannel())
                return
            app.stack.pop()
            Daemon.currentWallet.historyModel.initModel(true) // needed here?
            Daemon.currentWallet.channelModel.removeChannel(channelid)
        })
        dialog.open()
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
            // Platurum (BR-482): the scroll indicator, as the other scrolled screens have it
            ScrollIndicator.vertical: ScrollIndicator { objectName: 'channelDetailsScrollIndicator' }

            ColumnLayout {
                id: content
                readonly property int margin: m3.screenMargin(root.width)
                x: Math.max(margin, (flickable.width - width) / 2)
                y: m3.space16
                width: Math.min(m3.maxContentWidth, flickable.width - 2 * margin)
                spacing: m3.space16

                M3ListGroup {
                    Layout.fillWidth: true

                    M3DetailRow {
                        visible: channeldetails.name
                        label: qsTranslate('ChannelDetails', 'Node name')
                        text: channeldetails.name
                    }

                    M3DetailRow {
                        label: qsTranslate('ChannelDetails', 'State')
                        // Platurum (BR-214): the state in words (stateText); the colour compares the core's value
                        text: channeldetails.stateText
                        valueColor: channeldetails.state == 'OPEN' ? m3.success : m3.surfaceOn
                    }
                }

                // --- capacity and ratio (ChannelDetails.qml:70-193) ---
                M3SectionHeader {
                    Layout.fillWidth: true
                    Layout.bottomMargin: -m3.space8
                    flushStart: true
                    text: qsTranslate('ChannelDetails', 'Capacity and ratio')
                }

                M3ListGroup {
                    Layout.fillWidth: true

                    Item {
                        Layout.fillWidth: true
                        visible: channeldetails.stateCode != ChannelDetails.Redeemed
                            && channeldetails.stateCode != ChannelDetails.Closed
                            && !channeldetails.isBackup
                        implicitHeight: bar.implicitHeight + 2 * m3.space16

                        M3ChannelBar {
                            id: bar
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.leftMargin: m3.space16
                            anchors.rightMargin: m3.space16
                            anchors.verticalCenter: parent.verticalCenter
                            capacity: channeldetails.capacity
                            localCapacity: channeldetails.localCapacity
                            remoteCapacity: channeldetails.remoteCapacity
                            canSend: channeldetails.canSend
                            canReceive: channeldetails.canReceive
                            frozenForSending: channeldetails.frozenForSending
                            frozenForReceiving: channeldetails.frozenForReceiving
                        }
                    }

                    ChannelAmountRow {
                        label: qsTranslate('ChannelDetails', 'Capacity')
                        amount: channeldetails.capacity
                        explainShown: true
                        onExplainClicked: app.explainMoney('channel.capacity', false, root.channelid)
                    }

                    ChannelAmountRow {
                        label: qsTranslate('ChannelDetails', 'Local balance')
                        amount: channeldetails.localCapacity
                        showAmount: channeldetails.isOpen
                        naText: qsTranslate('ChannelDetails', 'n/a (channel not open)')
                        explainShown: !!root._ws.local
                        onExplainClicked: app.explainMoney('channel.local', false, root.channelid)
                    }

                    // Platurum (BR-163): the amount, or the n/a with the word of its window's status (the same reason
                    // of the same snapshot: a channel offline says «n/a (offline)», not a sum it cannot send now)
                    ChannelAmountRow {
                        label: qsTranslate('ChannelDetails', 'Can send')
                        amount: root._ws.send ? channeldetails.canSendShown : channeldetails.canSend
                        showAmount: root._ws.send ? root._ws.send.field === ''
                                                  : channeldetails.isOpen && !channeldetails.frozenForSending
                        naText: root._ws.send ? root._naText(root._ws.send.field)
                            : !channeldetails.isOpen
                            ? qsTranslate('ChannelDetails', 'n/a (channel not open)')
                            : qsTranslate('ChannelDetails', 'n/a (frozen)')
                        showFreeze: channeldetails.isOpen
                        frozen: channeldetails.frozenForSending
                        onFreezeClicked: channeldetails.freezeForSending()
                        explainShown: !!root._ws.send
                        onExplainClicked: app.explainMoney('channel.canSend', false, root.channelid)
                    }

                    ChannelAmountRow {
                        label: qsTranslate('ChannelDetails', 'Can receive')
                        amount: root._ws.recv ? channeldetails.canReceiveShown : channeldetails.canReceive
                        showAmount: root._ws.recv ? root._ws.recv.field === ''
                                                  : channeldetails.isOpen && !channeldetails.frozenForReceiving
                        naText: root._ws.recv ? root._naText(root._ws.recv.field)
                            : !channeldetails.isOpen
                            ? qsTranslate('ChannelDetails', 'n/a (channel not open)')
                            : qsTranslate('ChannelDetails', 'n/a (frozen)')
                        showFreeze: channeldetails.isOpen
                        frozen: channeldetails.frozenForReceiving
                        onFreezeClicked: channeldetails.freezeForReceiving()
                        explainShown: !!root._ws.recv
                        onExplainClicked: app.explainMoney('channel.canReceive', false, root.channelid)
                    }
                }

                // --- technical properties (ChannelDetails.qml:195-401) ---
                M3SectionHeader {
                    Layout.fillWidth: true
                    Layout.bottomMargin: -m3.space8
                    flushStart: true
                    text: qsTranslate('ChannelDetails', 'Technical properties')
                }

                M3ListGroup {
                    Layout.fillWidth: true

                    M3DetailRow {
                        label: qsTranslate('ChannelDetails', 'Short channel ID')
                        text: channeldetails.shortCid
                    }

                    M3DetailRow {
                        visible: channeldetails.localScidAlias
                        label: qsTranslate('ChannelDetails', 'Local SCID alias')
                        text: channeldetails.localScidAlias
                    }

                    M3DetailRow {
                        visible: channeldetails.remoteScidAlias
                        label: qsTranslate('ChannelDetails', 'Remote SCID alias')
                        text: channeldetails.remoteScidAlias
                    }

                    M3DetailRow {
                        visible: !channeldetails.isBackup
                        label: qsTranslate('ChannelDetails', 'Initiator')
                        text: channeldetails.initiator
                    }

                    M3DetailRow {
                        label: qsTranslate('ChannelDetails', 'Channel type')
                        text: channeldetails.channelType
                    }

                    M3DetailRow {
                        visible: channeldetails.currentFeerate
                        label: qsTranslate('ChannelDetails', 'Current feerate')
                        text: channeldetails.currentFeerate
                    }

                    M3DetailRow {
                        visible: channeldetails.isBackup
                        label: qsTranslate('ChannelDetails', 'Backup type')
                        text: channeldetails.backupType == 'imported'
                                  ? qsTranslate('ChannelDetails', 'imported')
                                  : channeldetails.backupType == 'on-chain'
                                      ? qsTranslate('ChannelDetails', 'on-chain')
                                      : '?'
                    }

                    // Platurum (BR-259, design v1 3.3 kept by v2; zone З1): where this channel's record stands
                    M3DetailRow {
                        objectName: 'channelBackupDetailsRow'
                        readonly property var backup: Daemon.currentWallet && Daemon.currentWallet.isLightning
                            ? Daemon.currentWallet.channelBackup : null
                        visible: !channeldetails.isBackup && !!backup
                        label: qsTranslate('ChannelBackup', 'Backup')
                        text: backup ? (backup.state, backup.detailsFor(channeldetails.channelid || '')) : ''
                    }

                    M3DetailRow {
                        label: qsTranslate('ChannelDetails', 'Remote node ID')
                        text: channeldetails.pubkey
                        monospace: true
                        shareable: true
                        shareTitle: qsTranslate('ChannelDetails', 'Channel node ID')
                    }

                    M3DetailRow {
                        id: fundingRow
                        label: qsTranslate('ChannelDetails', 'Funding Outpoint')
                        text: channeldetails.fundingOutpoint.txid + ':' +  channeldetails.fundingOutpoint.index
                        monospace: true
                        shareable: true
                        shareTitle: qsTranslate('ChannelDetails', 'Funding Outpoint')
                        actions: [
                            M3IconButton {
                                tooltip: qsTranslate('TxDetails', 'On-chain Transaction')
                                iconName: 'open_in_new'
                                onClicked: app.pushPage(app.routes.txDetails, {
                                    txid: channeldetails.fundingOutpoint.txid
                                })
                            }
                        ]
                    }

                    M3DetailRow {
                        visible: channeldetails.closingTxid
                        label: qsTranslate('ChannelDetails', 'Closing transaction')
                        text: channeldetails.closingTxid
                        monospace: true
                        shareable: true
                        shareTitle: qsTranslate('ChannelDetails', 'Channel close transaction')
                        actions: [
                            M3IconButton {
                                tooltip: qsTranslate('TxDetails', 'On-chain Transaction')
                                iconName: 'open_in_new'
                                onClicked: app.pushPage(app.routes.txDetails, {
                                    txid: channeldetails.closingTxid
                                })
                            }
                        ]
                    }
                }
            }
        }

        // Platurum (BR-259, track restore-lightning, plan v2 Р9): a close request of a backup the node did not answer
        ColumnLayout {
            objectName: 'channelDetailsOffline'
            Layout.fillWidth: true
            Layout.leftMargin: m3.screenMargin(root.width)
            Layout.rightMargin: m3.screenMargin(root.width)
            // BR-296 (plan v1 V14): not beside the progress of our own closing from the saved state; BR-302 (plan v2
            // D7′): nor beside the deadline line
            visible: channeldetails.isBackup && channeldetails.backupRequestState === 'offline'
                     && channeldetails.fromStateProgress === '' && channeldetails.fromStateDeadline === ''
            spacing: m3.space8
            M3InfoText {
                Layout.fillWidth: true
                tone: 'warn'
                textFormat: Text.PlainText
                text: channeldetails.backupOfflineText
            }
            M3Button {
                objectName: 'channelDetailsRetry'
                variant: 'tonal'
                visible: channeldetails.canRequestForceClose
                text: qsTranslate('ChannelBackup', 'Retry')
                onClicked: root.closeChannel()
            }
        }

        // BR-302 (plan v2 D7′): the wait the person chose — «We will close the channel ourselves in about N h …», «Close
        // now» (the sheet: the ack and the authentication) and «Do not close by itself»
        ColumnLayout {
            objectName: 'channelDetailsDeadline'
            Layout.fillWidth: true
            Layout.leftMargin: m3.screenMargin(root.width)
            Layout.rightMargin: m3.screenMargin(root.width)
            visible: channeldetails.isBackup && channeldetails.fromStateDeadline !== ''
            spacing: m3.space8
            M3InfoText {
                objectName: 'channelDetailsDeadlineLine'
                Layout.fillWidth: true
                textFormat: Text.PlainText
                text: channeldetails.fromStateDeadline
            }
            Flow {
                Layout.fillWidth: true
                spacing: m3.space8
                M3Button {
                    objectName: 'channelDetailsDeadlineNow'
                    variant: 'tonal'
                    text: qsTranslate('ChannelBackup', 'Close now')
                    onClicked: root.openSavedStateChoice()
                }
                M3Button {
                    objectName: 'channelDetailsDeadlineCancel'
                    variant: 'text'
                    text: qsTranslate('ChannelBackup', 'Do not close by itself')
                    onClicked: channeldetails.cancelSavedStateChoice()
                }
            }
            // the «in about N h» moves with time: looked at every minute while the line shows
            Timer {
                objectName: 'channelDetailsDeadlineTimer'
                interval: 60000
                repeat: true
                running: channeldetails.fromStateDeadline !== ''
                onTriggered: channeldetails.refreshDeadline()
            }
        }

        // BR-296 (plan v2 D7′): the progress of our own closing from the saved state — the core's state and the chain
        ColumnLayout {
            objectName: 'channelDetailsFromState'
            Layout.fillWidth: true
            Layout.leftMargin: m3.screenMargin(root.width)
            Layout.rightMargin: m3.screenMargin(root.width)
            // not against the navigation bar once «Close channel» is gone (frames D); BR-297 (check E5): the margin goes
            // to the last visible block — the open-often card below takes it when it shows
            Layout.bottomMargin: openOften.visible ? 0 : m3.space8
            visible: channeldetails.isBackup && channeldetails.fromStateProgressText !== ''
            spacing: m3.space8
            M3InfoText {
                objectName: 'channelDetailsFromStateLine'
                Layout.fillWidth: true
                // fix2 (review B N-1): a loss or a withdraw is a warning too, not a neutral card
                // BR-324 (track justice-tails, plan v2 D3): the node took the old state's funds — a loss, as `taken`
                tone: ['proven', 'proven_seen', 'not_accepted', 'taken', 'withdrawn', 'justice_missed'].indexOf(channeldetails.fromStateProgress) >= 0
                      ? 'warn' : 'info'
                textFormat: Text.PlainText
                text: channeldetails.fromStateProgressText
            }
            M3InfoText {
                objectName: 'channelDetailsBroadcastNote'
                Layout.fillWidth: true
                visible: channeldetails.fromStateBroadcastNote !== ''
                tone: 'warn'
                textFormat: Text.PlainText
                text: channeldetails.fromStateBroadcastNote
            }
        }

        // BR-297 [restore.open.often] (track state-justice, plan v1 D4): a channel with a saved state, not closed yet —
        // the wallet notices an old state of the node only while it is open
        M3InfoText {
            id: openOften
            objectName: 'channelDetailsOpenOften'
            Layout.fillWidth: true
            Layout.leftMargin: m3.screenMargin(root.width)
            Layout.rightMargin: m3.screenMargin(root.width)
            Layout.bottomMargin: m3.space8
            visible: channeldetails.isBackup && channeldetails.fromStateOpenOften !== ''
            tone: 'info'
            textFormat: Text.PlainText
            text: channeldetails.fromStateOpenOften
        }

        // --- main actions (ChannelDetails.qml:407-437): below the content ---
        Rectangle {
            Layout.fillWidth: true
            // the conditions of the buttons, not their `visible` (that of a child of a hidden item is false);
            // BR-296 (plan v2 D3′, E3): a backup's «Close channel» also opens the reason of a saved state
            visible: !channeldetails.isBackup || channeldetails.closeShown
            implicitHeight: actions.implicitHeight + 2 * m3.space16
            color: m3.surface

            GridLayout {
                id: actions
                readonly property int margin: m3.screenMargin(root.width)
                x: Math.max(margin, (parent.width - width) / 2)
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(m3.maxContentWidth, parent.width - 2 * margin)
                columns: 2 * Math.max(backupButton.implicitWidth, closeButton.implicitWidth) + columnSpacing <= width ? 2 : 1
                rowSpacing: m3.space8
                columnSpacing: m3.space8

                M3Button {
                    id: backupButton
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.columnSpan: channeldetails.closeShown ? 1 : actions.columns
                    variant: 'tonal'
                    size: 56
                    visible: !channeldetails.isBackup
                    text: qsTranslate('ChannelDetails', 'Backup')
                    iconName: 'backup'
                    // Platurum (BR-259, design v1 3.3 kept by v2): one backup of all the channels — its page
                    onClicked: app.pushPage(app.routes.channelBackup)
                }

                M3Button {
                    id: closeButton
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.columnSpan: !channeldetails.isBackup ? 1 : actions.columns
                    variant: 'outlined'
                    size: 56
                    visible: channeldetails.closeShown
                    text: qsTranslate('ChannelDetails', 'Close channel')
                    iconName: 'link_off'
                    onClicked: root.closeChannel()
                }
            }
        }
    }

    // --- rare actions: the overflow menu of the top app bar ---
    M3Menu {
        id: overflowMenu
        // at the end of the top app bar: the right, or the left in the mirrored app (BR-138: a popup's x is its own)
        x: m3.rtl ? m3.space8 : app.width - overflowMenu.width - m3.space8
        y: app.header ? app.header.height - m3.space8 : 0

        M3MenuItem {
            text: qsTranslate('ChannelDetails', 'Delete channel')
            iconName: 'delete'
            visible: channeldetails.canDelete
            height: visible ? implicitHeight : 0
            onTriggered: root.deleteChannel()
        }
    }

    // a label above an amount (or the n/a text), with the optional Freeze / Unfreeze button on the right
    // (ChannelDetails.qml:104-191).
    // Platurum (BR-163): with `explainShown` the label carries the info glyph (18 dp, design-v2 3) and the row — up to
    // the Freeze button, which keeps its own target — opens the field's explanation window (explainClicked)
    component ChannelAmountRow: Item {
        id: amountRow
        property string label
        property var amount
        property bool showAmount: true
        property string naText
        property bool showFreeze: false
        property bool frozen: false
        property bool explainShown: false
        readonly property bool wide: amountRow.width >= 560
        signal freezeClicked()
        signal explainClicked()

        Layout.fillWidth: true
        implicitHeight: Math.max(56, amountLayout.implicitHeight + 2 * m3.space8)

        RowLayout {
            id: amountLayout
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: m3.space16
            anchors.rightMargin: m3.space8
            anchors.verticalCenter: parent.verticalCenter
            spacing: m3.space8

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2

                M3InfoLabel {
                    Layout.fillWidth: true
                    role: 'bodySmall'
                    color: m3.surfaceVariantOn
                    wrapMode: Text.Wrap
                    text: amountRow.label
                    iconShown: amountRow.explainShown
                    iconSize: 18
                    target: amountRow
                    // the tap target ends before the Freeze button and the spacing in front of it
                    insetRight: freezeButton.visible ? -(freezeButton.width + 2 * m3.space8) : 0
                    onExplain: amountRow.explainClicked()
                }
                Loader {
                    Layout.fillWidth: true
                    active: amountRow.showAmount && amountRow.amount !== undefined && amountRow.amount !== null
                    visible: active
                    sourceComponent: M3Amount {
                        amount: amountRow.amount
                        fiatBelow: !amountRow.wide
                        fiatRole: 'bodyMedium'
                    }
                }
                M3Text {
                    Layout.fillWidth: true
                    visible: !amountRow.showAmount
                    role: 'bodyLarge'
                    wrapMode: Text.Wrap
                    text: amountRow.naText
                }
            }

            M3Button {
                id: freezeButton
                Layout.alignment: Qt.AlignVCenter
                visible: amountRow.showFreeze
                variant: 'text'
                iconName: 'ac_unit'
                text: amountRow.frozen
                    ? qsTranslate('ChannelDetails', 'Unfreeze')
                    : qsTranslate('ChannelDetails', 'Freeze')
                onClicked: amountRow.freezeClicked()
            }
        }
    }

    ChannelDetails {
        id: channeldetails
        wallet: Daemon.currentWallet
        channelid: root.channelid
    }

    function openSavedStateChoice() {
        var component = Qt.createComponent(Qt.resolvedUrl('SavedStateChoiceSheet.qml'))
        if (component.status !== Component.Ready) {
            console.log('M3: cannot load SavedStateChoiceSheet.qml')
            return
        }
        var sheet = component.createObject(app, { cids: [root.channelid], since: 0 })
        if (sheet)
            sheet.open()
    }

    // ChannelDetails.qml:478-481: not destroyed on close (see the header)
    Component {
        id: closechannel
        CloseChannelDialog {}
    }
}
