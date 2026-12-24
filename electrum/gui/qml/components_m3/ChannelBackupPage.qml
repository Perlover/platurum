import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import "controls"

// Platurum (BR-259, design v2 2.8, plan v2 Р-И / Р-М / Р-Н): Settings → "Channel backup" of the current wallet (route
// app.routes.channelBackup; also the tap on the state row of the Channels tab and the channel page's Backup button).
// Top to bottom: the state row (no tap), what the backup holds, "Where to keep it" — the list of the sheet, but every
// valid change applies at once (a file in the phone's memory: the Syncthing switch; a new file of another wallet is
// held back, its row says why; the last tick can be removed), the state's Protect / Choose a place open the system
// window "Create document" from the page itself (never the sheet over it), the limit line under the files
// that count as outside the phone, "Share the backup" (a window with the QR code when it fits, Copy, Share).
// The texts of the state come from the backend (QEChannelBackup.state, qechannelbackup.backup_state).
M3Page {
    id: root
    objectName: 'channelBackupPage'

    readonly property var backup: Daemon.currentWallet ? Daemon.currentWallet.channelBackup : null
    readonly property var _state: backup ? backup.state : ({ number: 0 })
    readonly property var _rows: backup ? backup.draftPlaces : []
    // BR-260 (track cloud-place, plan v2 D3, E3): the first-file row and «Add another file» count only the file rows; the
    // column of the place rows counts EVERY row (a lone Drive place stays in the list, so it can be unticked)
    readonly property int _fileRows: _rows.filter(function (r) { return !r.cloud }).length
    readonly property bool _hasCloud: _rows.some(function (r) { return r.cloud })

    title: qsTranslate('ChannelBackup', 'Channel backup')

    Component.onCompleted: {
        if (backup) {
            backup.beginEdit()
            backup.verifyIfStale()
            // BR-729: this page opened by any way counts as pressing the backup's row on the Channels tab
            if (typeof backup.dotRowPressed === 'function')
                backup.dotRowPressed()
        }
    }
    Component.onDestruction: {
        if (backup)
            backup.cancelEdit()
    }
    Connections {
        target: root.backup
        function onClassified() { root.backup.commitIfValid() }
    }

    // BR-729: the places that lit the dot of the Channels tab; the row of a place pressed anywhere puts its dot out
    readonly property var _dotPlaces: backup && backup.dotPlaces ? backup.dotPlaces : []
    function _placePressed(placeId) {
        if (backup && typeof backup.dotPlacePressed === 'function')
            backup.dotPlacePressed(placeId)
    }

    function _toneColor(tone) {
        return tone === 'error' ? m3.errorContainer
            : tone === 'warn' ? m3.tertiaryContainer
            : m3.surfaceContainerLow
    }
    function _toneOn(tone) {
        return tone === 'error' ? m3.errorContainerOn
            : tone === 'warn' ? m3.tertiaryContainerOn
            : m3.surfaceOn
    }

    // BR-375 (design v2 §3): «Where the backup is kept» of a place, made from the page (never inside a delegate: the
    // delegate is rebuilt at every apply)
    function openPlace(placeId) {
        if (!backup)
            return
        _placePressed(placeId)
        var component = Qt.createComponent(Qt.resolvedUrl('BackupPlaceSheet.qml'))
        if (component.status !== Component.Ready) {
            console.log('M3: cannot load BackupPlaceSheet.qml')
            return
        }
        var sheet = component.createObject(app, { backup: backup, placeId: placeId })
        if (sheet)
            sheet.open()
    }

    function doAction(action, place) {
        if (!backup)
            return
        // Platurum (BR-259, track open-gate, plan v2 Р13): state 1, an own opening waits for its backup
        if (action.indexOf('gate_') === 0) {
            var gate = Daemon.currentWallet ? Daemon.currentWallet.channelGate : null
            if (gate)
                gate.act(action, place)
            return
        }
        // Platurum (BR-259, track restore-lightning, plan v2 Р11): «View» of a stopped place — the restore page reads it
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
        else if (action === 'protect' || action === 'choose')
            // this page IS the list of the sheet: the system window from here (a sheet over the page would take the
            // page's draft — review B F1)
            backup.addFile()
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

            M3Card {
                objectName: 'channelBackupPageState'
                Layout.fillWidth: true
                visible: root._state.number > 0
                color: root._toneColor(root._state.tone)
                contentColor: root._toneOn(root._state.tone)

                ColumnLayout {
                    width: parent.width
                    spacing: m3.space8
                    M3Text {
                        Layout.fillWidth: true
                        role: 'titleSmall'
                        color: root._toneOn(root._state.tone)
                        wrapMode: Text.Wrap
                        text: root._state.title || ''
                    }
                    Repeater {
                        model: root._state.lines || []
                        M3Text {
                            required property string modelData
                            Layout.fillWidth: true
                            role: 'bodyMedium'
                            color: root._toneOn(root._state.tone)
                            wrapMode: Text.Wrap
                            text: modelData
                        }
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: m3.space8
                        visible: (root._state.buttons || []).length > 0
                        Repeater {
                            // "View" leads to this page itself: not offered here
                            model: (root._state.buttons || []).filter(function(b) { return b.action !== 'look' })
                            M3Button {
                                required property var modelData
                                variant: 'tonal'
                                text: modelData.text
                                onClicked: root.doAction(modelData.action, modelData.place || '')
                            }
                        }
                    }
                }
            }

            M3Text {
                Layout.fillWidth: true
                visible: root.backup && root.backup.hasPackage
                role: 'bodyMedium'
                wrapMode: Text.Wrap
                text: root.backup ? root.backup.insideText : ''
            }

            // BR-267 (design v2 §2.4, [settings.state]): the backup keeps the channels' state too
            M3Text {
                objectName: 'channelBackupPageStateNote'
                Layout.fillWidth: true
                visible: root.backup && root.backup.hasPackage && !root.backup.noKeys
                role: 'bodySmall'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ChannelBackup', 'With the channels, the backup keeps their state between payments. If the other node does not answer, you can close a channel yourself from its saved state: at once, or after a wait you choose. If the phone is lost during a payment, only the node can close the channel.')
            }

            M3SectionHeader {
                Layout.fillWidth: true
                text: qsTranslate('ChannelBackup', 'Where to keep it')
            }

            M3ListGroup {
                objectName: 'channelBackupPageWhereGroup'
                Layout.fillWidth: true

                // BR-260 (plan v2 D3, Ф2): «Google Drive» first, as in the sheet; applied at once like a file (onClassified)
                M3CheckRow {
                    objectName: 'channelBackupPageCloudRow'
                    visible: root.backup !== null && root.backup.cloudPresent === true && !root._hasCloud
                    enabled: root.backup !== null && !root.backup.noKeys && root.backup.cloudAvailable === true && root.backup.cloudBusy !== true
                    leadingIconName: 'cloud'
                    headline: qsTranslate('ChannelBackup', 'Google Drive')
                    supporting: root.backup && root.backup.noKeys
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

                // BR-285: the file rows live in ONE column of their own, a fixed child of the group. M3ListGroup draws a
                // divider above every visible child but the first, matching dividers to its children by position; a
                // Repeater among those children (first counted as a visible child itself, then — on the device even with
                // `visible: false` — its rows inserted in the middle of the list) left a stray line on the group's top
                // edge (the emulator, E3). The line between two file rows is the row's own (channelBackupPageRowDivider).
                ColumnLayout {
                    objectName: 'channelBackupPageFileRows'
                    Layout.fillWidth: true
                    visible: root._rows.length > 0
                    spacing: 0

                    Repeater {
                        model: root._rows

                        // BR-375 (design v2 §4.2): the block of a place (its row, the Syncthing question or switch, the
                        // notes) and, over it, the amber frame of a failed place — outside the layout, so that the
                        // block's height and the rows around it never move when the frame comes or goes
                        delegate: Item {
                            id: placeBlock
                            required property var modelData
                            required property int index
                            Layout.fillWidth: true
                            implicitHeight: placeRow.implicitHeight

                        ColumnLayout {
                            id: placeRow
                            readonly property var modelData: placeBlock.modelData
                            readonly property int index: placeBlock.index
                            // a row without the field (a stand-in of the cells) reads as ticked
                            readonly property bool ticked: placeBlock.modelData.ticked !== false
                            width: parent.width
                            spacing: 0

                            Rectangle {
                                objectName: 'channelBackupPageRowDivider'
                                visible: placeRow.index > 0
                                Layout.fillWidth: true
                                Layout.leftMargin: m3.space16
                                Layout.rightMargin: m3.space16
                                Layout.preferredHeight: 1
                                color: m3.surfaceContainerHighest
                            }
                            // BR-375 (design v2 §3): only the box unticks; a tap on the card of a ticked place shows where
                            // the backup lives; a tap on an unticked row (or its box) brings the same place back
                            M3CheckOpenRow {
                                objectName: 'channelBackupPagePlace'
                                Layout.fillWidth: true
                                iconName: placeRow.modelData.cloud ? 'cloud' : 'save'
                                trouble: placeRow.modelData.trouble === true
                                dot: trouble && root._dotPlaces.indexOf(placeRow.modelData.id) >= 0
                                // BR-260 (plan v2 D2): the file in the cloud without quotes, its second line says where
                                headline: placeRow.modelData.cloud ? placeRow.modelData.name
                                                                   : qsTranslate('ChannelBackup', '“%1”').arg(placeRow.modelData.name)
                                supporting: (placeRow.modelData.second ? placeRow.modelData.second + ' · ' : '') + placeRow.modelData.status
                                checked: placeRow.ticked
                                onUserToggled: (checked) => {
                                    // the call rebuilds this delegate: everything it needs is taken first
                                    var backup = root.backup, id = placeRow.modelData.id
                                    root._placePressed(id)
                                    if (checked)
                                        backup.restoreDraftPlace(id)
                                    else
                                        backup.removeDraftPlace(id)
                                    backup.commitIfValid()
                                }
                                onOpened: root.openPlace(placeRow.modelData.id)
                            }
                            // the Syncthing question of a new file in the phone's memory (design v2 2.3), as in the sheet;
                            // once it is answered, the switch below holds the answer (review B2 F-B2-1)
                            ColumnLayout {
                                objectName: 'channelBackupPageLocalQuestion'
                                visible: placeRow.ticked && placeRow.modelData.local && !placeRow.modelData.answered && !placeRow.modelData.checking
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
                                Flow {
                                    Layout.fillWidth: true
                                    spacing: m3.space8
                                    M3Button {
                                        objectName: 'channelBackupPageLocalYes'
                                        variant: 'tonal'
                                        text: qsTranslate('ChannelBackup', 'Yes, it is copied')
                                        onClicked: {
                                            // the call rebuilds this delegate: everything it needs is taken first
                                            var backup = root.backup, id = placeRow.modelData.id
                                            backup.answerLocal(id, true)
                                            backup.commitIfValid()
                                        }
                                    }
                                    M3Button {
                                        objectName: 'channelBackupPageLocalNo'
                                        variant: 'outlined'
                                        text: qsTranslate('ChannelBackup', 'No')
                                        onClicked: {
                                            var backup = root.backup, id = placeRow.modelData.id
                                            backup.answerLocal(id, false)
                                            backup.commitIfValid()
                                        }
                                    }
                                }
                            }
                            M3SwitchRow {
                                objectName: 'channelBackupPageSynced'
                                visible: placeRow.ticked && placeRow.modelData.local && placeRow.modelData.answered && !placeRow.modelData.checking
                                headline: qsTranslate('ChannelBackup', 'Syncthing or another app copies this folder')
                                headlineMaxLines: 8   // BR-294: whole beside the switch at ×1.5 in every language, never cut
                                checked: placeRow.modelData.synced === true
                                // BR-375 (design v2 §3, Р-10): only the switch changes the answer; a tap on the row shows
                                // where this file lives
                                rowToggles: false
                                onClicked: root.openPlace(placeRow.modelData.id)
                                onUserToggled: (checked) => {
                                    // the call rebuilds this delegate: everything it needs is taken first
                                    var backup = root.backup, id = placeRow.modelData.id
                                    root._placePressed(id)
                                    backup.answerLocal(id, checked)
                                    backup.commitIfValid()
                                }
                            }
                            M3Text {
                                objectName: 'channelBackupPageRollback'
                                visible: placeRow.ticked && placeRow.modelData.rollback
                                Layout.fillWidth: true
                                Layout.leftMargin: m3.space16
                                Layout.rightMargin: m3.space16
                                role: 'bodySmall'
                                color: m3.error
                                wrapMode: Text.Wrap
                                // BR-470 (track backup-honest, plan v2 D4): the file and when, computed with the row
                                text: placeRow.modelData.rollbackText || ''
                            }
                            // BR-267 ([settings.state.local], design v2 §2.4, Д21): a file in the phone's memory that a sync
                            // app copies — the wallet sees only that the file is written, not that it left the phone
                            M3Text {
                                objectName: 'channelBackupPageStateLocalNote'
                                visible: placeRow.ticked && placeRow.modelData.local && placeRow.modelData.synced && !placeRow.modelData.checking
                                Layout.fillWidth: true
                                Layout.leftMargin: m3.space16
                                Layout.rightMargin: m3.space16
                                Layout.bottomMargin: m3.space8
                                role: 'bodySmall'
                                color: m3.surfaceVariantOn
                                wrapMode: Text.Wrap
                                text: qsTranslate('ChannelBackup', 'The wallet cannot see whether this file has left the phone. If the phone is lost before the sync app copies it, the saved state may miss the last payments.')
                            }
                        }

                            // 2 dp of m3.tertiary, 4 dp inside the block, below the divider (design v2 §4.2, Р-4)
                            Rectangle {
                                objectName: 'channelBackupPagePlaceFrame'
                                visible: placeRow.ticked && placeBlock.modelData.trouble === true
                                x: 4
                                y: (placeBlock.index > 0 ? 1 : 0) + 4
                                width: placeBlock.width - 8
                                height: placeBlock.height - y - 4
                                radius: m3.radiusM
                                color: 'transparent'
                                border.width: 2
                                border.color: m3.tertiary
                            }
                        }
                    }
                }

                // shown while there is no FILE row (a Drive place may stand in the rows above it — BR-260, plan v2 E3);
                // it comes after the rows
                M3CheckRow {
                    objectName: 'channelBackupPageFileRow'
                    visible: root._fileRows === 0
                    enabled: root.backup && !root.backup.noKeys
                    leadingIconName: 'save'
                    headline: qsTranslate('ChannelBackup', 'A file you choose')
                    supporting: root.backup && root.backup.noKeys
                        ? qsTranslate('ChannelBackup', 'This wallet has no private keys: it does not write the backup by itself. Only “Share manually” is possible.')
                        : qsTranslate('ChannelBackup', 'For example in a Nextcloud folder, or in a folder Syncthing copies to another device. Downloads and other folders that exist only on this phone do not protect against losing it.')
                    checked: false
                    onToggled: {
                        checked = false
                        root.backup.addFile()
                    }
                }

                M3ListItem {
                    objectName: 'channelBackupPageAddFile'
                    visible: root._fileRows > 0 && root.backup && !root.backup.noKeys
                    leadingIconName: 'add'
                    headline: qsTranslate('ChannelBackup', 'Add another file')
                    headlineMaxLines: 3   // BR-294: wraps at a large text size (de, el ×1.5), never cut
                    onClicked: root.backup.addFile()
                }

                // BR-375 (design v2 §3, Р-9): the same row as the places — only the box unticks; a tap on the card of a
                // ticked row opens «Share the backup» (when there is a backup to share)
                M3CheckOpenRow {
                    objectName: 'channelBackupPageManual'
                    iconName: 'share'
                    headline: qsTranslate('ChannelBackup', 'Share manually')
                    supporting: qsTranslate('ChannelBackup', 'After each new channel you send the backup yourself: by email, to Telegram, Nextcloud or any app. Opening a channel does not wait for it.')
                    checked: root.backup ? root.backup.draftManual : false
                    onUserToggled: (checked) => {
                        root.backup.setDraftManual(checked)
                        root.backup.commitIfValid()
                    }
                    onOpened: {
                        if (root.backup && root.backup.hasPackage)
                            shareDialog.createObject(app).open()
                    }
                }
            }

            // BR-260 (plan v2 Ф8): the build without a cloud does not find the backup in Google Drive — only in the build
            // with a cloud, only with a Drive place
            M3InfoText {
                objectName: 'channelBackupPageSwitch'
                Layout.fillWidth: true
                visible: root.backup !== null && root.backup.switchShown === true
                compact: true
                tone: 'info'
                textFormat: Text.PlainText
                text: qsTranslate('ChannelBackup', 'Moving to the F-Droid version? Save the backup file first: that version does not find the backup in Google Drive.')
            }

            // the limit of a written file (design v1 4.2, kept by v2): under the files that count as outside the phone
            M3InfoText {
                Layout.fillWidth: true
                // BR-375 (design v2 §6.2): only the ticked rows count
                visible: root._rows.some(function(r) { return r.ticked !== false && (!r.local || r.synced === true) })
                compact: true
                tone: 'info'
                textFormat: Text.PlainText
                text: qsTranslate('ChannelBackup', 'The file is written to the chosen place. If the backup has not left this phone yet, the funds in your channels can be lost with it; recovery from the words alone is not guaranteed.')
            }

            M3ListGroup {
                Layout.fillWidth: true
                M3ListItem {
                    objectName: 'channelBackupPageShare'
                    enabled: root.backup && root.backup.hasPackage
                    leadingIconName: 'share'
                    headline: qsTranslate('ChannelBackup', 'Share the backup')
                    headlineMaxLines: 100   // BR-294, BR-380: never cut (ta, hy, el, bg, hu take more than 3 lines at ×3)
                    supporting: root.backup && root.backup.hasPackage
                        ? qsTranslate('ChannelBackup', 'A file, a string or a QR code, to any app. Does not count as saved.')
                        : qsTranslate('ChannelBackup', 'No channels yet: there is nothing to back up.')
                    supportingMaxLines: 100   // BR-294, BR-380: never cut (more than 6 lines at ×3 in most languages)
                    onClicked: shareDialog.createObject(app).open()
                }
            }

            // Platurum (BR-259, track restore-lightning, plan v2 Р7): the way back to the step
            M3ListGroup {
                Layout.fillWidth: true
                M3ListItem {
                    objectName: 'channelBackupPageRestore'
                    leadingIconName: 'history'
                    headline: qsTranslate('ChannelBackup', 'Get funds back from a backup')
                    headlineMaxLines: 6   // BR-294: wraps whole in every language at ×1.5 (el, hy), never cut
                    supporting: root.backup && root.backup.cloudPresent === true && root.backup.cloudAvailable === true && !root.backup.noKeys
                        ? qsTranslate('ChannelBackup', 'A file, a string, a QR code or Google Drive')
                        : qsTranslate('ChannelBackup', 'A file, a string or a QR code')
                    supportingMaxLines: 6   // BR-294: wraps whole at ×1.5 in every language (nl, pt …), never cut
                    onClicked: app.pushPage(app.routes.channelBackupRestore)
                }
            }
        }
    }

    Component {
        id: shareDialog
        M3Dialog {
            id: dlg
            iconName: 'backup'
            title: qsTranslate('ChannelBackup', 'Share the backup')
            readonly property string _data: root.backup ? root.backup.shareString : ''
            readonly property bool _fits: root.backup ? root.backup.shareQrFits : false
            buttons: [
                M3Button {
                    variant: 'text'
                    text: qsTranslate('GenericShareDialog', 'Copy')
                    onClicked: AppController.textToClipboard(dlg._data)
                },
                M3Button {
                    variant: 'text'
                    text: qsTranslate('GenericShareDialog', 'Share')
                    onClicked: {
                        dlg.close()
                        root.backup.share()
                    }
                }
            ]
            contentItem: ColumnLayout {
                spacing: m3.space16
                M3QRImage {
                    objectName: 'channelBackupQr'
                    visible: dlg._fits
                    Layout.alignment: Qt.AlignHCenter
                    qrdata: dlg._fits ? dlg._data : ''
                }
                M3Text {
                    visible: !dlg._fits
                    Layout.fillWidth: true
                    role: 'bodyMedium'
                    wrapMode: Text.Wrap
                    text: qsTranslate('ChannelBackup', 'Too many channels for one QR code: share it as a file or a string.')
                }
            }
            onClosed: destroy()
        }
    }
}
