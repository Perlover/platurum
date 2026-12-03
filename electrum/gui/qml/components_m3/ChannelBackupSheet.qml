import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import "controls"

// Platurum (BR-259, design v2 2.2, plan v2 Р-И): the sheet "Where to keep the channel backup", opened only by a tap
// (the state row's Protect / Choose a place on the Channels tab). Ticks, several places: files chosen in the
// system window "Create document" (each file is read and classified at once: empty / this wallet's / another wallet's
// / another device's / with foreign channels) and "Share manually". A file in the phone's memory asks the Syncthing
// question in its row. «Done» (pinned under the scroll) is enabled when a place is ticked, every question is answered,
// no file is being read and no NEW file is another wallet's or node's. Closing the sheet without «Done» changes nothing (the empty documents
// the system window made stay with their provider). `backup` is the wallet's QEChannelBackup (its draft).
M3BottomSheet {
    id: root
    objectName: 'channelBackupSheet'

    property var backup: null
    property bool _done: false

    title: qsTranslate('ChannelBackup', 'Where to keep the channel backup')

    Component.onCompleted: {
        if (backup)
            backup.beginEdit()
    }
    onClosed: {
        if (backup && !_done)
            backup.cancelEdit()
        destroy()
    }

    readonly property var _rows: backup ? backup.draftPlaces : []

    // BR-375 (design v2 §2.2): «Where the backup is kept» over this sheet (the stack of windows: back closes it alone);
    // it changes nothing of this sheet's draft
    function openPlace(placeId) {
        if (!backup)
            return
        var component = Qt.createComponent(Qt.resolvedUrl('BackupPlaceSheet.qml'))
        if (component.status !== Component.Ready) {
            console.log('M3: cannot load BackupPlaceSheet.qml')
            return
        }
        var sheet = component.createObject(app, { backup: backup, placeId: placeId })
        if (sheet)
            sheet.open()
    }
    readonly property bool _noKeys: backup ? backup.noKeys : false
    // BR-260 (track cloud-place, plan v2 D3): the file rows (the first-file row and «Add another file» count only them)
    // and whether the draft holds the place in the cloud (then its own row stands among the places, not the Drive row)
    readonly property int _fileRows: _rows.filter(function (r) { return !r.cloud }).length
    readonly property bool _hasCloud: _rows.some(function (r) { return r.cloud })

    contentItem: Flickable {
        id: flick
        objectName: 'channelBackupSheetFlick'
        implicitHeight: body.implicitHeight + m3.space16
        contentHeight: body.implicitHeight + m3.space16
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds
        ScrollIndicator.vertical: ScrollIndicator {}

        ColumnLayout {
            id: body
            width: flick.width
            spacing: 0

            M3Text {
                Layout.fillWidth: true
                Layout.leftMargin: m3.space16
                Layout.rightMargin: m3.space16
                Layout.bottomMargin: m3.space8
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ChannelBackup', 'The wallet writes one backup of all your channels to the places you tick and updates it by itself when a channel is added. With it and your seed you can get your Lightning funds back on a new phone.')
            }

            // BR-260 (plan v2 D3, Ф1): «Google Drive» first, in the build that has a cloud; the tap opens the cloud's own
            // consent window, the sheet itself is the explanation. Without Google services: shown, inactive (Ф3)
            M3CheckRow {
                objectName: 'channelBackupCloudRow'
                visible: root.backup !== null && root.backup.cloudPresent === true && !root._hasCloud
                enabled: !root._noKeys && root.backup !== null && root.backup.cloudAvailable === true && root.backup.cloudBusy !== true
                leadingIconName: 'cloud'
                headline: qsTranslate('ChannelBackup', 'Google Drive')
                supporting: root._noKeys
                    ? qsTranslate('ChannelBackup', 'This wallet has no private keys: it does not write the backup by itself. Only “Share manually” is possible.')
                    : !root.backup || root.backup.cloudAvailable !== true
                    ? qsTranslate('ChannelBackup', 'No Google services on this phone: choose a file.')
                    : root.backup.cloudBusy === true
                    ? qsTranslate('ChannelBackup', 'Connecting Google Drive…')
                    : (root.backup.cloudErrorText || '') !== ''
                    ? root.backup.cloudErrorText
                    // BR-368 (track drive-account, plan v2 D5): after the untick, until the visit ends or Drive is ticked again
                    : (root.backup.cloudLeftText || '') !== ''
                    ? root.backup.cloudLeftText
                    : qsTranslate('ChannelBackup', 'Encrypted with a key from your seed words (and custom words, if you added them): Google cannot read it. Kept in a hidden app folder of your account and updated by itself when a channel is added and after payments.')
                checked: false
                onToggled: {
                    checked = false
                    root.backup.addCloud()
                }
            }

            // no file yet: the row opens the system window at once
            M3CheckRow {
                objectName: 'channelBackupFileRow'
                visible: root._fileRows === 0
                enabled: !root._noKeys
                leadingIconName: 'save'
                headline: qsTranslate('ChannelBackup', 'A file you choose')
                supporting: root._noKeys
                    ? qsTranslate('ChannelBackup', 'This wallet has no private keys: it does not write the backup by itself. Only “Share manually” is possible.')
                    : qsTranslate('ChannelBackup', 'For example in a Nextcloud folder, or in a folder Syncthing copies to another device. Downloads and other folders that exist only on this phone do not protect against losing it.')
                checked: false
                onToggled: {
                    checked = false
                    root.backup.addFile()
                }
            }

            Repeater {
                model: root._rows

                // BR-375 (design v2 §2.2, §4.2): the block of a place and, over it, the amber frame of a failed place
                // (outside the layout: the block's height never changes with it)
                delegate: Item {
                    id: fileBlock
                    required property var modelData
                    Layout.fillWidth: true
                    implicitHeight: fileRow.implicitHeight

                ColumnLayout {
                    id: fileRow
                    readonly property var modelData: fileBlock.modelData
                    // a row without the field (a stand-in of the cells) reads as ticked
                    readonly property bool ticked: fileBlock.modelData.ticked !== false
                    width: parent.width
                    spacing: 0

                    // BR-375 (design v2 §3): only the box unticks (held until the sheet closes; «Done» applies it); a
                    // tap on the card of a ticked place shows where the backup lives, over this sheet; a tap on an
                    // unticked row brings the same place back
                    M3CheckOpenRow {
                        objectName: 'channelBackupPlaceRow'
                        Layout.fillWidth: true
                        iconName: fileRow.modelData.cloud ? 'cloud' : 'save'
                        trouble: fileRow.modelData.trouble === true
                        // BR-260 (plan v2 D2): the file in the cloud is named without quotes, its second line says where
                        headline: fileRow.modelData.cloud ? fileRow.modelData.name
                                                          : qsTranslate('ChannelBackup', '“%1”').arg(fileRow.modelData.name)
                        supporting: (fileRow.modelData.second ? fileRow.modelData.second + ' · ' : '') + fileRow.modelData.status
                        checked: fileRow.ticked
                        onUserToggled: (checked) => {
                            var backup = root.backup, id = fileRow.modelData.id
                            if (checked)
                                backup.restoreDraftPlace(id)
                            else
                                backup.removeDraftPlace(id)
                        }
                        onOpened: root.openPlace(fileRow.modelData.id)
                    }

                    // the Syncthing question (design v2 2.3), right in the row
                    ColumnLayout {
                        objectName: 'channelBackupLocalQuestion'
                        visible: fileRow.ticked && fileRow.modelData.local && !fileRow.modelData.answered && !fileRow.modelData.checking
                        Layout.fillWidth: true
                        Layout.leftMargin: m3.space16 + m3.space24 + m3.space16
                        Layout.rightMargin: m3.space16
                        Layout.bottomMargin: m3.space8
                        spacing: m3.space8

                        M3Text {
                            Layout.fillWidth: true
                            role: 'bodyMedium'
                            wrapMode: Text.Wrap
                            text: qsTranslate('ChannelBackup', 'This file is in the phone’s memory. Does Syncthing or another app copy its folder to another device?')
                        }
                        // the buttons side by side when both fit, else one above the other
                        Flow {
                            Layout.fillWidth: true
                            spacing: m3.space8
                            M3Button {
                                objectName: 'channelBackupLocalYes'
                                variant: 'tonal'
                                text: qsTranslate('ChannelBackup', 'Yes, it is copied')
                                onClicked: root.backup.answerLocal(fileRow.modelData.id, true)
                            }
                            M3Button {
                                objectName: 'channelBackupLocalNo'
                                variant: 'outlined'
                                text: qsTranslate('ChannelBackup', 'No')
                                onClicked: root.backup.answerLocal(fileRow.modelData.id, false)
                            }
                        }
                    }
                }

                    // 2 dp of m3.tertiary, 4 dp inside the block (design v2 §4.2, Р-4)
                    Rectangle {
                        objectName: 'channelBackupPlaceFrame'
                        visible: fileRow.ticked && fileBlock.modelData.trouble === true
                        x: 4
                        y: 4
                        width: fileBlock.width - 8
                        height: fileBlock.height - 8
                        radius: m3.radiusM
                        color: 'transparent'
                        border.width: 2
                        border.color: m3.tertiary
                    }
                }
            }

            M3ListItem {
                objectName: 'channelBackupAddFile'
                visible: root._fileRows > 0 && !root._noKeys
                leadingIconName: 'add'
                headline: qsTranslate('ChannelBackup', 'Add another file')
                headlineMaxLines: 3   // BR-294: wraps at a large text size (el ×1.5), never cut
                onClicked: root.backup.addFile()
            }

            // BR-375 (design v2 §3, Р-9): the same row as the places — only the box unticks; a tap on the card of the ticked
            // row does nothing here (no «Share» window in the sheet)
            M3CheckOpenRow {
                objectName: 'channelBackupManualRow'
                iconName: 'share'
                headline: qsTranslate('ChannelBackup', 'Share manually')
                supporting: qsTranslate('ChannelBackup', 'After each new channel you send the backup yourself: by email, to Telegram, Nextcloud or any app. Opening a channel does not wait for it.')
                checked: root.backup ? root.backup.draftManual : false
                onUserToggled: (checked) => root.backup.setDraftManual(checked)
            }

            M3Text {
                Layout.fillWidth: true
                Layout.leftMargin: m3.space16
                Layout.rightMargin: m3.space16
                Layout.topMargin: m3.space8
                role: 'bodySmall'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ChannelBackup', 'You can tick several places.') + ' '
                    + qsTranslate('ChannelBackup', 'You can change this later in Settings.')
            }
        }
    }

    // pinned under the scroll: at 150 % the sheet is longer than the screen (design v1 9). A Dialog's footer stands at
    // the sheet's bottom edge, under its bottom padding: the Android navigation bar's height is the footer's own
    // bottom margin here (and the sheet's padding is 0), so that «Done» is never under the navigation bar
    bottomPadding: 0
    footer: Item {
        implicitHeight: doneButton.implicitHeight + 2 * m3.space16 + app.navigationBarHeight
        M3Button {
            id: doneButton
            objectName: 'channelBackupDone'
            anchors.right: parent.right
            anchors.rightMargin: m3.space16
            anchors.top: parent.top
            anchors.topMargin: m3.space16
            width: Math.min(implicitWidth, parent.width - 2 * m3.space16)
            text: qsTranslate('ChannelBackup', 'Done')
            enabled: root.backup ? root.backup.draftValid : false
            onClicked: {
                if (root.backup.commitEdit()) {
                    root._done = true
                    root.close()
                }
            }
        }
    }
}
