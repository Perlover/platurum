import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import "controls"

// Platurum (BR-375, design v2 §2.3, §5): the sheet «Where the backup is kept» — a tap on the card of a ticked backup
// place (the Channel backup page, the sheet of places). It only SHOWS: where (the app, the phone's memory, Google Drive),
// the folder where Android gives it (else why not), the file, the last write, the same failure line as the row, and how
// to stop keeping the backup there (the tick in the list). NO action buttons (design v2 §6.4: nothing here may open a
// second sheet of places or leave the page — the draft of the sheet under it stays whole); «Show in the system file
// window» opens Android's «Open» window at the file's folder and throws its answer away. It never calls beginEdit,
// cancelEdit or any slot that changes a place. Live: it finds its row in `backup.draftPlaces` by `placeId` at every
// change and closes itself when the row is gone or unticked (design v2 Р-14). Made by the page / the sheet with
// createObject(app, {backup, placeId}), never inside a delegate (a delegate is rebuilt at every apply).
M3BottomSheet {
    id: root
    objectName: 'backupPlaceSheet'

    property var backup: null
    property string placeId: ''

    readonly property var _row: {
        var rows = backup ? backup.draftPlaces : []
        for (var i = 0; i < rows.length; i++)
            if (rows[i].id === placeId)
                return rows[i]
        return null
    }
    readonly property bool _gone: _row === null || _row.ticked === false
    on_GoneChanged: if (_gone && opened) Qt.callLater(root.close)
    onOpened: if (_gone) root.close()
    onClosed: destroy()

    title: qsTranslate('ChannelBackup', 'Where the backup is kept')

    contentItem: Flickable {
        id: flick
        objectName: 'backupPlaceSheetFlick'
        implicitHeight: body.implicitHeight + m3.space16
        contentHeight: body.implicitHeight + m3.space16
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds
        ScrollIndicator.vertical: ScrollIndicator {}

        ColumnLayout {
            id: body
            width: flick.width
            spacing: m3.space8

            M3DetailRow {
                objectName: 'backupPlaceWhere'
                visible: root._row !== null && (root._row.where || '') !== ''
                label: qsTranslate('ChannelBackup', 'Where')
                text: root._row ? (root._row.where || '') : ''
            }
            M3DetailRow {
                objectName: 'backupPlaceFolder'
                visible: root._row !== null && (root._row.folder || '') !== ''
                label: qsTranslate('ChannelBackup', 'Folder')
                text: root._row ? (root._row.folder || '') : ''
            }
            // a file of another app (Nextcloud, Drive through the system window): Android gives that one document only
            M3Text {
                objectName: 'backupPlaceFolderUnknown'
                visible: root._row !== null && !root._row.cloud && (root._row.folder || '') === ''
                Layout.fillWidth: true
                Layout.leftMargin: m3.space16
                Layout.rightMargin: m3.space16
                role: 'bodySmall'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ChannelBackup', 'Android gave the wallet access to this one file only, so the wallet cannot see the name of its folder.')
            }
            M3DetailRow {
                objectName: 'backupPlaceFile'
                visible: root._row !== null
                label: qsTranslate('ChannelBackup', 'File')
                text: root._row ? (root._row.name || '') : ''
            }
            M3DetailRow {
                objectName: 'backupPlaceLastWritten'
                visible: root._row !== null
                label: qsTranslate('ChannelBackup', 'Last written')
                text: root._row && (root._row.lastWritten || '') !== '' ? root._row.lastWritten
                                                                        : qsTranslate('ChannelBackup', 'Not yet')
            }
            // the same text as the row's line (design v2 §5 item 5: one text for the row and the sheet)
            M3InfoText {
                objectName: 'backupPlaceTrouble'
                visible: root._row !== null && root._row.trouble === true
                Layout.fillWidth: true
                Layout.leftMargin: m3.space16
                Layout.rightMargin: m3.space16
                compact: true
                tone: 'warn'
                textFormat: Text.PlainText
                text: root._row ? (root._row.status || '') : ''
            }
            M3ListItem {
                objectName: 'backupPlaceShow'
                visible: root._row !== null && root._row.canShow === true
                leadingIconName: 'open_in_new'
                headline: qsTranslate('ChannelBackup', 'Show in the system file window')
                headlineMaxLines: 100   // never cut (bird's-eye v2 В-9)
                supporting: qsTranslate('ChannelBackup', 'Opens in the file’s folder if the app that keeps it allows this. Choosing a file there changes nothing.')
                supportingMaxLines: 100 // never cut at ×1.5 … ×3 (brief fix 4)
                onClicked: root.backup.showPlace(root.placeId)
            }
            M3Text {
                objectName: 'backupPlaceHint'
                Layout.fillWidth: true
                Layout.leftMargin: m3.space16
                Layout.rightMargin: m3.space16
                Layout.topMargin: m3.space8
                role: 'bodySmall'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ChannelBackup', 'To stop keeping the backup here, clear its tick in the list. The file itself is not deleted.')
            }
        }
    }
}
