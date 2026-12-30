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
    property string text: ''   // the old path (Send → paste): the string is added at once (fix round 1, review B N1)

    title: qsTranslate('ChannelBackup', 'Get your Lightning funds back')

    stays: true  // Platurum: gone, the step counts as skipped: only the person closes it

    ChannelBackupRestore {
        id: restore
        // no binding (fix round 1, review A N3): the visit stays with the wallet it was opened for, whatever wallet
        // becomes the current one meanwhile
        onAuthRequired: (method, authMessage) => {
            // review B N3: the confirmation window of this page IS the confirmation; with payment authentication off
            // the app would ask «Request closing» a second time — only a real authentication is asked for
            if (method === 'payment_auth' && !Config.paymentAuthentication)
                restore.authProceed()
            else
                app.handleAuthRequired(restore, method, authMessage)
        }
        // BR-302 (plan v2 D5 a): after the batch, one message per silent node whose channels have a saved state, one
        // after another
        onRequestsDone: root._openChoices(restore.choiceGroups, 0)
    }

    function _openChoices(groups, i) {
        if (i >= groups.length)
            return
        var component = Qt.createComponent(Qt.resolvedUrl('SavedStateChoiceSheet.qml'))
        if (component.status !== Component.Ready) {
            console.log('M3: cannot load SavedStateChoiceSheet.qml')
            return
        }
        var sheet = component.createObject(app, { cids: groups[i].cids, since: groups[i].since })
        if (!sheet)
            return
        sheet.closed.connect(function() { root._openChoices(groups, i + 1) })
        sheet.open()
    }

    // BR-302 (plan v2 D8): a row's «in about N h» moves with time
    Timer {
        objectName: 'channelBackupRestoreWaitTimer'
        interval: 60000
        repeat: true
        running: restore.waiting
        onTriggered: restore.refresh()
    }

    property bool _adding: false

    Component.onCompleted: {
        restore.wallet = Daemon.currentWallet
        if (root.place)
            restore.openPlace(root.place)
        else if (root.text)
            restore.addText(root.text)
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
                headlineMaxLines: 6   // BR-294, as the Find rows (round 1): never cut at ×1.5 (el is about as long as «Open a backup file»)
                headline: qsTranslate('ChannelBackup', 'Add another backup')
                onClicked: root._adding = true
            }
            M3ListGroup {
                objectName: 'channelBackupRestoreSources'
                Layout.fillWidth: true
                visible: restore.phase === 'find' || root._adding
                enabled: !restore.busy
                // BR-260 (track cloud-place, plan v2 D5, Ф7): first, in the build with a cloud that works on this phone
                M3ListItem {
                    objectName: 'channelBackupRestoreCloud'
                    visible: restore.cloudShown
                    leadingIconName: 'cloud'
                    headlineMaxLines: 6   // BR-294: wraps whole at ×1.5 in every language (el, es, hu, pl, ro …), never cut
                    headline: qsTranslate('ChannelBackup', 'Find the backup in Google Drive')
                    supporting: qsTranslate('ChannelBackup', 'The same Google account as on the old phone')
                    supportingMaxLines: 3
                    onClicked: {
                        root._adding = false
                        restore.findInCloud()
                    }
                }
                // after a find that found no backup of this wallet: the consent window again, for another account
                M3ListItem {
                    objectName: 'channelBackupRestoreCloudAgain'
                    visible: restore.cloudShown && restore.cloudEmpty
                    leadingIconName: 'sync'
                    headlineMaxLines: 2
                    headline: qsTranslate('ChannelBackup', 'Try another account')
                    onClicked: {
                        root._adding = false
                        restore.findInCloudAgain()
                    }
                }
                M3ListItem {
                    objectName: 'channelBackupRestoreFile'
                    leadingIconName: 'open_in_new'
                    headlineMaxLines: 6   // BR-294: wraps whole at ×1.5 in every language (el, hu, hy …), never cut
                    headline: qsTranslate('ChannelBackup', 'Open a backup file')
                    onClicked: {
                        root._adding = false
                        restore.pickFile()
                    }
                }
                M3ListItem {
                    objectName: 'channelBackupRestorePaste'
                    leadingIconName: 'content_paste'
                    headlineMaxLines: 6   // BR-294: wraps whole at ×1.5 in every language (nb, sv, hu …), never cut
                    headline: qsTranslate('ChannelBackup', 'Paste a backup string')
                    onClicked: root._paste()
                }
                M3ListItem {
                    objectName: 'channelBackupRestoreScan'
                    leadingIconName: 'qr_code_scanner'
                    headlineMaxLines: 6   // BR-294: wraps whole at ×1.5 in every language (es, pt_PT, el …), never cut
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
                        qsTranslate('ChannelBackup', 'If the node answers, the wallet asks it to close the channel. If it does not answer and the backup holds the channel\'s saved state, the wallet offers to close the channel from that copy: at once, or after a wait you choose, asking the node again meanwhile. Without a saved state, try again later. The funds also come when the node closes the channel by itself.')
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

            // --- BR-302 (plan v2 D11′, О15): the backup files the closing is checked against ---
            ColumnLayout {
                objectName: 'channelBackupRestoreFiles'
                Layout.fillWidth: true
                // fix1 (review B B1): plan D11 — whenever a source exists or an imported backup has records, on every
                // visit (the texts send the person here days later, when the page opens in phase «find»)
                visible: restore.sourcesShown
                spacing: m3.space8
                M3Text {
                    Layout.fillWidth: true
                    role: 'titleSmall'
                    wrapMode: Text.Wrap
                    text: qsTranslate('ChannelBackup', 'Backup files the closing is checked against')
                }
                Repeater {
                    model: restore.sources
                    ColumnLayout {
                        required property var modelData
                        objectName: 'channelBackupRestoreFileRow'
                        Layout.fillWidth: true
                        spacing: m3.space4
                        M3Text {
                            Layout.fillWidth: true
                            role: 'bodyLarge'
                            wrapMode: Text.Wrap
                            text: modelData.name
                        }
                        M3Text {
                            Layout.fillWidth: true
                            role: 'bodyMedium'
                            color: m3.surfaceVariantOn
                            wrapMode: Text.Wrap
                            text: modelData.read
                        }
                        M3InfoText {
                            Layout.fillWidth: true
                            visible: modelData.depends
                            tone: 'warn'
                            compact: true
                            textFormat: Text.PlainText
                            text: modelData.dependsText
                        }
                        M3Button {
                            objectName: 'channelBackupRestoreFileRemove'
                            variant: 'text'
                            enabled: !restore.busy
                            text: qsTranslate('ChannelBackup', 'Remove from the list')
                            onClicked: {
                                if (modelData.depends)
                                    removeDialog.createObject(app, { uri: modelData.uri, body: modelData.dependsText }).open()
                                else
                                    restore.forgetSource(modelData.uri)
                            }
                        }
                    }
                }
                M3Button {
                    objectName: 'channelBackupRestoreFileAdd'
                    Layout.fillWidth: true
                    variant: 'tonal'
                    enabled: !restore.busy
                    iconName: 'add'
                    text: qsTranslate('ChannelBackup', 'Add the backup file')
                    onClicked: restore.pickFile()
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
                // review B N6: once the step is passed there is nothing «later» about it
                text: restore.stepDone ? qsTranslate('ChannelBackup', 'Close') : qsTranslate('ChannelBackup', 'Later')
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

    // BR-302 (plan v2 D11′): a file a waiting closing depends on is removed from the list only after this
    Component {
        id: removeDialog
        M3Dialog {
            id: rdlg
            objectName: 'channelBackupRestoreRemoveConfirm'
            property string uri
            property string body
            iconName: 'warning'
            title: qsTranslate('ChannelBackup', 'Remove the file from the list?')
            buttons: [
                M3Button {
                    variant: 'text'
                    text: qsTranslate('main', 'Cancel')
                    onClicked: rdlg.close()
                },
                M3Button {
                    objectName: 'channelBackupRestoreRemoveGo'
                    variant: 'text'
                    text: qsTranslate('ChannelBackup', 'Remove from the list')
                    onClicked: {
                        rdlg.close()
                        restore.forgetSource(rdlg.uri)
                    }
                }
            ]
            contentItem: M3Text {
                role: 'bodyMedium'
                wrapMode: Text.Wrap
                text: rdlg.body
            }
            onClosed: destroy()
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
