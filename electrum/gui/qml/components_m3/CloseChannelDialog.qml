import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// "Close Channel" of the Material 3 GUI, opened by ChannelDetailsPage (a full-screen dialog, as
// the classic one).
// repeats: components/CloseChannelDialog.qml:10-242: the contract (`channelid`), its own ChannelDetails
// object with onAuthRequired -> app.handleAuthRequired; channel name, short channel ID, remote node ID, the force
// close message; the three closing methods with their conditions (cooperative, request force-close, local
// force-close; none while closing) and the default choice on channelChanged (cooperative if possible, else request
// force-close, else local force-close; not while closing or when the channel cannot be closed); the error and
// "Closing..." with a spinner; Close channel (disabled while closing): a local force-close first shows the
// channel backup with the force-close backup message as a warning and closes the channel when that dialog closes,
// the other methods close directly; on success the message of the method, then the dialog closes; on failure the
// error.
// Look: the details as M3DetailRow rows, the methods as M3RadioRow rows in a group, the main button in the bar at
// the bottom (TxDialogButtonBar).
// Strings keep the translation context of the classic file (qsTranslate('CloseChannelDialog', ...)).
M3FullScreenDialog {
    id: dialog

    property string channelid

    title: qsTranslate('CloseChannelDialog', 'Close Channel')
    iconName: 'link_off'
    // BR-296 (plan v2 D6′): not closed while a closing runs (a «Close now» can take minutes; its outcome is shown here)
    allowClose: !channeldetails.isClosing

    property string _closing_method
    // fix1 F-B2: the person tapped a way (the chosen one too) — from then on a channel event never moves the choice; a
    // swipe that starts on a row leaves the row not checkable while it lasts, so it is no choice
    property bool _personChose: false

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

            ColumnLayout {
                id: content
                readonly property int margin: m3.screenMargin(dialog.width)
                x: Math.max(margin, (flickable.width - width) / 2)
                y: m3.space16
                width: Math.min(m3.maxContentWidth, flickable.width - 2 * margin)
                spacing: m3.space16

                M3ListGroup {
                    Layout.fillWidth: true

                    M3DetailRow {
                        visible: channeldetails.name
                        label: qsTranslate('CloseChannelDialog', 'Channel name')
                        text: channeldetails.name
                    }

                    M3DetailRow {
                        label: qsTranslate('CloseChannelDialog', 'Short channel ID')
                        text: channeldetails.shortCid
                    }

                    M3DetailRow {
                        label: qsTranslate('CloseChannelDialog', 'Remote node ID')
                        text: channeldetails.pubkey
                        monospace: true
                    }
                }

                M3InfoText {
                    Layout.fillWidth: true
                    // BR-296 (design v2 §3.3, K14): hidden while «Close now» is chosen — shorter on a folded phone
                    visible: !closetypeFromState.checked
                    text: channeldetails.messageForceClose
                }

                M3SectionHeader {
                    Layout.fillWidth: true
                    Layout.bottomMargin: -m3.space8
                    flushStart: true
                    text: qsTranslate('CloseChannelDialog', 'Choose closing method')
                }

                ButtonGroup {
                    id: closetypegroup
                }

                M3ListGroup {
                    Layout.fillWidth: true

                    M3RadioRow {
                        id: closetypeCoop
                        ButtonGroup.group: closetypegroup
                        property string closetype: 'cooperative'
                        onClicked: if (checkable) dialog._personChose = true  // a tap, not a swipe (M3SwipeGuard)
                        enabled: !channeldetails.isClosing && channeldetails.canCoopClose
                        text: qsTranslate('CloseChannelDialog', 'Cooperative close')
                    }
                    M3RadioRow {
                        id: closetypeRemoteForce
                        ButtonGroup.group: closetypegroup
                        property string closetype: 'remote_force'
                        onClicked: if (checkable) dialog._personChose = true  // a tap, not a swipe (M3SwipeGuard)
                        enabled: !channeldetails.isClosing && channeldetails.canRequestForceClose
                        text: qsTranslate('CloseChannelDialog', 'Request Force-close')
                    }
                    M3RadioRow {
                        id: closetypeLocalForce
                        ButtonGroup.group: closetypegroup
                        property string closetype: 'local_force'
                        onClicked: if (checkable) dialog._personChose = true  // a tap, not a swipe (M3SwipeGuard)
                        enabled: !channeldetails.isClosing && channeldetails.canLocalForceClose && !channeldetails.isBackup
                        text: qsTranslate('CloseChannelDialog', 'Local Force-close')
                    }
                    // BR-296 (plan v1 D4, v2 D4′): the 4th way — a restored channel with a saved state; live only when
                    // the core's local guards pass, our network works and the node has not answered (never a default)
                    M3RadioRow {
                        id: closetypeFromState
                        objectName: 'closeFromStateRow'
                        ButtonGroup.group: closetypegroup
                        property string closetype: 'from_state'
                        onClicked: if (checkable) dialog._personChose = true  // a tap, not a swipe (M3SwipeGuard)
                        visible: channeldetails.fromStateShown
                        enabled: channeldetails.fromStateLive
                        text: qsTranslate('CloseChannelDialog', 'Close now from the saved state')
                    }
                }

                // the reason the row is off (one line; a winner that is not clean offers nothing else)
                M3InfoText {
                    objectName: 'closeFromStateReason'
                    Layout.fillWidth: true
                    visible: channeldetails.fromStateShown && channeldetails.fromStateReason !== ''
                    textFormat: Text.PlainText
                    iconStyle: M3InfoText.IconStyle.Info
                    text: channeldetails.fromStateReason
                }

                // the copy's facts, the honest warning and the F5 line: only while «Close now» is chosen
                ColumnLayout {
                    objectName: 'closeFromStateFacts'
                    Layout.fillWidth: true
                    visible: closetypeFromState.checked && channeldetails.fromStateFacts
                    spacing: m3.space16

                    M3ListGroup {
                        Layout.fillWidth: true

                        M3DetailRow {
                            label: qsTranslate('CloseChannelDialog', 'State saved')
                            text: channeldetails.fromStateSaved
                        }
                        M3DetailRow {
                            label: qsTranslate('CloseChannelDialog', 'State number')
                            text: channeldetails.fromStateNumber
                        }
                        M3DetailRow {
                            label: qsTranslate('CloseChannelDialog', 'At that moment')
                            text: qsTranslate('CloseChannelDialog', 'no payments in progress')
                        }
                        Item {
                            Layout.fillWidth: true
                            implicitHeight: amountColumn.implicitHeight + 2 * m3.space8
                            ColumnLayout {
                                id: amountColumn
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.leftMargin: m3.space16
                                anchors.rightMargin: m3.space16
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 2
                                M3Text {
                                    Layout.fillWidth: true
                                    role: 'bodySmall'
                                    color: m3.surfaceVariantOn
                                    wrapMode: Text.Wrap
                                    text: qsTranslate('CloseChannelDialog', 'Comes back to this wallet, less the network fee')
                                }
                                M3Amount {
                                    objectName: 'closeFromStateAmount'
                                    Layout.fillWidth: true
                                    amount: channeldetails.fromStateAmount
                                }
                                M3Text {
                                    Layout.fillWidth: true
                                    role: 'bodyMedium'
                                    wrapMode: Text.Wrap
                                    text: channeldetails.fromStateDelay
                                }
                            }
                        }
                    }

                    M3InfoText {
                        Layout.fillWidth: true
                        visible: channeldetails.fromStateLowFee !== ''
                        textFormat: Text.PlainText
                        iconStyle: M3InfoText.IconStyle.Warn
                        text: channeldetails.fromStateLowFee
                    }
                    M3InfoText {
                        objectName: 'closeFromStateWarning'
                        Layout.fillWidth: true
                        textFormat: Text.PlainText
                        iconStyle: M3InfoText.IconStyle.Error
                        text: channeldetails.fromStateWarning
                    }
                    M3InfoText {
                        Layout.fillWidth: true
                        textFormat: Text.PlainText
                        iconStyle: M3InfoText.IconStyle.Info
                        text: channeldetails.fromStateF5
                    }
                }

                M3InfoText {
                    id: errorText
                    Layout.fillWidth: true
                    visible: !channeldetails.isClosing && errorText.text
                    iconStyle: M3InfoText.IconStyle.Error
                }

                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    // BR-296: the busy line of «Close now» says what is checked (it can take minutes)
                    Layout.fillWidth: dialog._closing_method === 'from_state'
                    visible: channeldetails.isClosing
                    spacing: m3.space12

                    M3BusyIndicator {
                        Layout.preferredWidth: 32
                        Layout.preferredHeight: 32
                        running: channeldetails.isClosing
                    }
                    M3Text {
                        objectName: 'closeBusyText'
                        Layout.fillWidth: dialog._closing_method === 'from_state'
                        role: dialog._closing_method === 'from_state' ? 'bodyMedium' : 'bodyLarge'
                        wrapMode: Text.Wrap
                        text: dialog._closing_method === 'from_state' ? channeldetails.fromStateBusyText
                                                                       : qsTranslate('CloseChannelDialog', 'Closing...')
                    }
                }

                // BR-296 (design v2 §3.3): the acknowledgement — the last line above the button
                M3CheckRow {
                    id: fromStateAck
                    objectName: 'closeFromStateAck'
                    Layout.fillWidth: true
                    visible: closetypeFromState.checked && channeldetails.fromStateFacts
                    enabled: !channeldetails.isClosing
                    text: qsTranslate('CloseChannelDialog', 'I understand: if the copy is out of date, I can lose everything in this channel')
                }
            }
        }

        TxDialogButtonBar {
            objectName: 'closeChannelBar'
            Layout.fillWidth: true
            text: closetypeFromState.checked ? qsTranslate('CloseChannelDialog', 'Close from the copy')
                                             : qsTranslate('CloseChannelDialog', 'Close channel')
            iconName: 'link_off'
            // BR-296 (plan v2 D6′, E8): a checked way that is still enabled; «Close now» only with the ack ticked
            enabled: !channeldetails.isClosing && closetypegroup.checkedButton !== null
                     && closetypegroup.checkedButton.enabled
                     && (closetypegroup.checkedButton.closetype !== 'from_state'
                         || (fromStateAck.checked && channeldetails.fromStateLive))
            onClicked: {
                if (closetypegroup.checkedButton.closetype == 'local_force') {
                    showBackupThenClose()
                } else {
                    doCloseChannel()
                }
            }
        }
    }

    // BR-296 (plan v1 D6): the ack is ticked for the way it was given to — another way chosen clears it
    Connections {
        target: closetypegroup
        function onCheckedButtonChanged() {
            fromStateAck.checked = false
        }
    }

    // BR-296 (plan v2 D3′, F6 b): while the row waits (our network, the history, the node's reach) it is looked at
    // again every few seconds — a reach that ages out or a pause fires no event
    Timer {
        objectName: 'closeFromStateTimer'
        interval: 5000
        repeat: true
        running: dialog.visible && channeldetails.fromStateWaiting
        onTriggered: channeldetails.refreshFromState()
    }

    function showBackupThenClose() {
        var sharedialog = app.genericShareDialog.createObject(app, {
            title: qsTranslate('CloseChannelDialog', 'Save channel backup and force close'),
            text_qr: channeldetails.channelBackup(),
            text_help: channeldetails.messageForceCloseBackup,
            helpTextIconStyle: M3InfoText.IconStyle.Warn
        })
        sharedialog.closed.connect(function() {
            doCloseChannel()
        })
        sharedialog.open()
    }

    function doCloseChannel() {
        _closing_method = closetypegroup.checkedButton.closetype
        channeldetails.closeChannel(_closing_method)
    }

    function openSavedStateChoice(cids, since) {
        var component = Qt.createComponent(Qt.resolvedUrl('SavedStateChoiceSheet.qml'))
        if (component.status !== Component.Ready) {
            console.log('M3: cannot load SavedStateChoiceSheet.qml')
            return
        }
        var sheet = component.createObject(app, { cids: cids, since: since })
        if (sheet)
            sheet.open()
    }

    function showCloseMessage(text) {
        var msgdialog = app.messageDialog.createObject(app, {
            text: text
        })
        msgdialog.open()
    }

    ChannelDetails {
        id: channeldetails
        wallet: Daemon.currentWallet
        channelid: dialog.channelid

        onAuthRequired: (method, authMessage) => {
            app.handleAuthRequired(channeldetails, method, authMessage)
        }

        onChannelChanged: {
            // BR-296 (plan v2 D6′, F3; fix1 F-B2): the default follows the channel until the PERSON chose a way (a peer
            // that becomes good offers cooperative then); never «Close now», never the local force-close of a backup
            if (dialog._personChose || channeldetails.isClosing)
                return

            // init default choice
            if (channeldetails.canCoopClose)
                closetypeCoop.checked = true
            else if (channeldetails.canRequestForceClose)
                closetypeRemoteForce.checked = true
            else if (channeldetails.canLocalForceClose && !channeldetails.isBackup)
                closetypeLocalForce.checked = true
        }

        // BR-296 (plan v1 D6): the ack goes once «Close now» stops being possible (not during its own run)
        onFromStateChanged: {
            if (!channeldetails.fromStateLive && !channeldetails.isClosing)
                fromStateAck.checked = false
        }

        onChannelCloseSuccess: {
            if (_closing_method == 'from_state') {
                showCloseMessage(channeldetails.fromStateDoneText)
            } else if (_closing_method == 'local_force') {
                showCloseMessage(qsTranslate('CloseChannelDialog', 'Channel closed. You may need to wait at least %1 block, because of CSV delays', 'Channel closed. You may need to wait at least %1 blocks, because of CSV delays', channeldetails.toSelfDelay).arg(channeldetails.toSelfDelay))
            } else if (_closing_method == 'remote_force') {
                showCloseMessage(qsTranslate('CloseChannelDialog', 'Request sent'))
            } else if (_closing_method == 'cooperative') {
                showCloseMessage(qsTranslate('CloseChannelDialog', 'Channel closed'))
            }
            dialog.close()
        }

        onChannelCloseFailed: (message) => {
            errorText.text = message
        }

        // BR-302 (plan v2 D5 b): the request was not answered and the channel has a saved state — the three choices
        onSavedStateOffered: (cid, since) => dialog.openSavedStateChoice([cid], since)
    }
}
