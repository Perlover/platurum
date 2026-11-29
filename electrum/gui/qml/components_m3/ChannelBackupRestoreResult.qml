import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import "controls"

// Platurum (BR-259, track restore-lightning, plan v2 Р10, Р12): what one visit found — the title, «Nothing was sent»,
// the outcome lines (only those not zero, in the order of acceptance 4; the warnings first and never hidden) and the
// channels, grouped by the node whose package brought them. Shared by the restore page and the dialog of the old
// path (Send → paste a `channel_backup:` string). The texts come from the backend (QEChannelBackupRestore).
ColumnLayout {
    id: root
    required property var restore
    signal rowClicked(string cid)

    spacing: m3.space12

    M3Text {
        objectName: 'channelBackupRestoreFound'
        Layout.fillWidth: true
        role: 'titleMedium'
        wrapMode: Text.Wrap
        text: root.restore ? root.restore.foundTitle : ''
    }
    M3Text {
        Layout.fillWidth: true
        role: 'bodyMedium'
        color: m3.surfaceVariantOn
        wrapMode: Text.Wrap
        text: qsTranslate('ChannelBackup', 'The backup is loaded. Nothing was sent.')
    }
    Repeater {
        objectName: 'channelBackupRestoreSummary'
        model: root.restore ? root.restore.summary : []
        M3InfoText {
            required property var modelData
            Layout.fillWidth: true
            compact: true
            tone: modelData.tone === 'warn' ? 'warn' : 'info'
            textFormat: Text.PlainText
            text: modelData.text
        }
    }
    M3ListGroup {
        Layout.fillWidth: true
        visible: root.restore ? root.restore.channels.length > 0 : false
        Repeater {
            model: root.restore ? root.restore.channels : []
            M3ListItem {
                required property var modelData
                objectName: modelData.kind === 'header' ? 'channelBackupRestoreOtherNode' : 'channelBackupRestoreRow'
                headlineMaxLines: 3
                supportingMaxLines: 4
                headline: modelData.kind === 'header' ? modelData.state : modelData.name
                supporting: modelData.kind === 'header' ? modelData.sub : modelData.state
                leadingIconName: modelData.kind === 'header' ? 'info' : 'bolt'
                // a row opens its channel (its state, «Retry» after a request the node did not answer)
                onClicked: {
                    if (modelData.kind === 'row')
                        root.rowClicked(modelData.cid)
                }
            }
        }
    }
}
