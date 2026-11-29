import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// Platurum (BR-259, track restore-lightning, plan v2 Р12): the old path — Send → paste or scan a `channel_backup:`
// string (PaymentFlow.dispatch, «Import Channel Backup?» → «Yes»). The string goes through the same batch import as the
// restore page; its outcome is the same list (ChannelBackupRestoreResult), never «0 of 2 channel backups were
// imported». Made by Qt.createComponent at «Yes» (a scene that loads PaymentFlow never compiles it). `data`: the
// string. Its own ChannelBackupRestore; a source that brings no package of this wallet shows its line.
M3Dialog {
    id: dialog
    objectName: 'channelBackupRestoreDialog'

    property string data

    iconName: 'backup'
    title: qsTranslate('ChannelBackup', 'Get your Lightning funds back')

    ChannelBackupRestore {
        id: restore
    }

    Component.onCompleted: {
        restore.wallet = Daemon.currentWallet  // bound once (review A N3)
        restore.addText(dialog.data)
    }
    Component.onDestruction: restore.stop()

    buttons: [
        M3Button {
            objectName: 'channelBackupRestoreDialogMore'
            variant: 'text'
            visible: restore.phase === 'found'
            text: qsTranslate('ChannelBackup', 'Get your Lightning funds back')
            onClicked: {
                var text = dialog.data
                dialog.close()
                // review B N1: the page opens with the same string added (its list and its button at once)
                app.pushPage(app.routes.channelBackupRestore, { text: text })
            }
        },
        M3Button {
            variant: 'text'
            text: qsTranslate('ChannelBackup', 'Close')
            onClicked: dialog.close()
        }
    ]

    contentItem: Flickable {
        implicitHeight: Math.min(col.implicitHeight, app.height * 0.6)
        contentHeight: col.implicitHeight
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds
        ColumnLayout {
            id: col
            width: parent.width
            spacing: m3.space12
            ChannelBackupRestoreResult {
                Layout.fillWidth: true
                visible: restore.phase === 'found'
                restore: restore
                onRowClicked: (cid) => {
                    dialog.close()
                    app.pushPage(app.routes.channelDetails, { 'channelid': cid })
                }
            }
            M3InfoText {
                objectName: 'channelBackupRestoreDialogError'
                Layout.fillWidth: true
                visible: restore.sourceError !== ''
                iconStyle: M3InfoText.IconStyle.Error
                textFormat: Text.PlainText
                text: restore.sourceError
            }
        }
    }

    onClosed: destroy()
}
