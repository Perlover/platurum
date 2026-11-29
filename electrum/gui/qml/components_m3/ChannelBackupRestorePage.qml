import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// Platurum (BR-259, track restore-lightning, plan v2 Р7-Р11; design v2 2.9 + v1 3.4): «Get your Lightning funds back»
// (route app.routes.channelBackupRestore). Opened once after the load of a wallet restored from words (main.qml,
// maybeShowRestoreStep), from Settings → «Channel backup» → [settings.restore], and from «View» of a stopped place
// (`place`: that file is read). Find: a file (the system window, any type), a pasted string, a QR code; an error of a
// whole source on this screen. Found: the outcome, the channels, how the funds come back, and the button that asks
// the nodes to close — only after the confirmation, never before. «Later» and the back gesture leave the step skipped
// (a step already done stays done); nothing is written to a place before the step is passed.
M3Page {
    id: root
    objectName: 'channelBackupRestorePage'

    property bool firstRun: false
    property string place: ''

    title: qsTranslate('ChannelBackup', 'Get your Lightning funds back')

    ChannelBackupRestore {
        id: restore
        wallet: Daemon.currentWallet
        onAuthRequired: (method, authMessage) => {
            app.handleAuthRequired(restore, method, authMessage)
        }
    }

    property bool _adding: false

    Component.onCompleted: {
        if (root.place)
            restore.openPlace(root.place)
    }
    Component.onDestruction: {
        restore.later()  // pending → skipped (back, Later); done stays done
        restore.stop()
    }

    function _scan() {
        var dialog = app.scanDialog.createObject(app, { hint: qsTranslate('ChannelBackup', 'Scan a backup QR code') })
        dialog.onFoundText.connect(function(data) {
            dialog.close()
            restore.addText(data)
            root._adding = false
        })
        dialog.open()
    }

    function _paste() {
        var text = AppController.clipboardToText()
        restore.addText(text || '')
        root._adding = false
    }

    Flickable {
        id: flickable
        anchors.fill: parent
        clip: true
        contentHeight: content.implicitHeight + 2 * m3.space16
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: content
            readonly property int margin: m3.screenMargin(root.width)
            x: Math.max(margin, (flickable.width - width) / 2)
            y: m3.space16
            width: Math.min(m3.maxContentWidth, flickable.width - 2 * margin)
            spacing: m3.space16

            // --- Found ---
            ChannelBackupRestoreResult {
                Layout.fillWidth: true
                visible: restore.phase === 'found'
                restore: restore
                onRowClicked: (cid) => app.pushPage(app.routes.channelDetails, { 'channelid': cid })
            }

            // --- Find (also «Add another backup» on Found) ---
            M3Text {
                Layout.fillWidth: true
                visible: restore.phase === 'find'
                role: 'bodyLarge'
                wrapMode: Text.Wrap
                text: qsTranslate('ChannelBackup', 'If this wallet had Lightning channels, their backup helps you get the funds back to this phone.')
            }
            M3ListItem {
                objectName: 'channelBackupRestoreAdd'
                Layout.fillWidth: true
                visible: restore.phase === 'found' && !root._adding
                leadingIconName: 'add'
                headline: qsTranslate('ChannelBackup', 'Add another backup')
                onClicked: root._adding = true
            }
            M3ListGroup {
                objectName: 'channelBackupRestoreSources'
                Layout.fillWidth: true
                visible: restore.phase === 'find' || root._adding
                enabled: !restore.busy
                M3ListItem {
                    objectName: 'channelBackupRestoreFile'
                    leadingIconName: 'open_in_new'
                    headline: qsTranslate('ChannelBackup', 'Open a backup file')
                    onClicked: {
                        root._adding = false
                        restore.pickFile()
                    }
                }
                M3ListItem {
                    objectName: 'channelBackupRestorePaste'
                    leadingIconName: 'content_paste'
                    headline: qsTranslate('ChannelBackup', 'Paste a backup string')
                    onClicked: root._paste()
                }
                M3ListItem {
                    objectName: 'channelBackupRestoreScan'
                    leadingIconName: 'qr_code_scanner'
                    headline: qsTranslate('ChannelBackup', 'Scan a backup QR code')
                    onClicked: root._scan()
                }
            }
            M3InfoText {
                Layout.fillWidth: true
                visible: restore.phase === 'find' || root._adding
                compact: true
                tone: 'info'
                textFormat: Text.PlainText
                text: qsTranslate('ChannelBackup', 'Only this wallet opens the backup: the same seed and the same custom words, if you added them. It does not replace the seed.')
            }
            M3InfoText {
                objectName: 'channelBackupRestoreError'
                Layout.fillWidth: true
                visible: restore.sourceError !== ''
                iconStyle: M3InfoText.IconStyle.Error
                textFormat: Text.PlainText
                text: restore.sourceError
            }
            M3BusyIndicator {
                Layout.alignment: Qt.AlignHCenter
                visible: restore.busy
                running: visible
            }

            // --- How the funds come back ---
            ColumnLayout {
                Layout.fillWidth: true
                visible: restore.phase === 'found'
                spacing: m3.space8
                M3Text {
                    Layout.fillWidth: true
                    role: 'titleSmall'
                    wrapMode: Text.Wrap
                    text: qsTranslate('ChannelBackup', 'How the funds come back')
                }
                Repeater {
                    model: [
                        qsTranslate('ChannelBackup', 'Channels from the old phone cannot go on: they can only be closed. The wallet asks the node to close the channel, and your part comes to the regular balance of this wallet.'),
                        qsTranslate('ChannelBackup', 'How much comes is seen after the closing: the backup holds no current amounts. The network fee is taken from the channel funds. The funds come once the node closes the channel and the network confirms it.'),
                        qsTranslate('ChannelBackup', 'Both the backup and the seed only ask the other node to close the channel. If the node is offline, the request does not reach it: try again later. The funds also come when the node closes the channel by itself.')
                    ]
                    M3Text {
                        required property string modelData
                        Layout.fillWidth: true
                        role: 'bodyMedium'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        text: modelData
                    }
                }
            }

            M3Button {
                id: requestButton
                objectName: 'channelBackupRestoreRequest'
                Layout.fillWidth: true
                visible: restore.phase === 'found' && restore.requestCount > 0
                enabled: !restore.busy
                variant: 'filled'
                text: restore.buttonText
                // a long label wraps inside the button (design v1 9: no cut text at 150 %)
                size: Math.max(48, requestLabel.implicitHeight + 2 * m3.space12)
                contentItem: M3Text {
                    id: requestLabel
                    role: 'labelLarge'
                    color: requestButton._fg
                    wrapMode: Text.Wrap
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    text: restore.buttonText
                }
                onClicked: confirmDialog.createObject(app).open()
            }
            M3Button {
                objectName: 'channelBackupRestoreLater'
                Layout.fillWidth: true
                variant: 'text'
                text: qsTranslate('ChannelBackup', 'Later')
                onClicked: app.stack.pop()
            }
            M3Text {
                Layout.fillWidth: true
                visible: restore.phase === 'find' && root.firstRun
                role: 'bodySmall'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ChannelBackup', 'You can come back to this in Settings → “Channel backup”.')
            }
        }
    }

    Component {
        id: confirmDialog
        M3Dialog {
            id: dlg
            objectName: 'channelBackupRestoreConfirm'
            iconName: 'warning'
            title: restore.confirmTitle
            buttons: [
                M3Button {
                    variant: 'text'
                    text: qsTranslate('main', 'Cancel')
                    onClicked: dlg.close()
                },
                M3Button {
                    objectName: 'channelBackupRestoreConfirmGo'
                    variant: 'text'
                    text: qsTranslate('ChannelBackup', 'Request closing')
                    onClicked: {
                        dlg.close()
                        restore.requestClose()
                    }
                }
            ]
            contentItem: ColumnLayout {
                spacing: m3.space12
                M3Text {
                    Layout.fillWidth: true
                    role: 'bodyMedium'
                    wrapMode: Text.Wrap
                    text: restore.confirmText
                }
                M3Text {
                    Layout.fillWidth: true
                    role: 'bodyMedium'
                    color: m3.surfaceVariantOn
                    wrapMode: Text.Wrap
                    text: qsTranslate('ChannelBackup', 'The network fee is taken from the channel funds. Your part comes to the balance of this wallet.')
                }
            }
            onClosed: destroy()
        }
    }
}
