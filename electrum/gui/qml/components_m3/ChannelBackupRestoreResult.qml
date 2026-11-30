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
            // not a visible child of the group: M3ListGroup draws a divider above every visible child but the first,
            // and the Repeater itself counted as the first one (a stray line above the first row, seen on E9). Its rows
            // are children of the group's column, not of the Repeater, so they stay visible.
            visible: false
            model: root.restore ? root.restore.channels : []
            Loader {
                required property var modelData
                Layout.fillWidth: true
                sourceComponent: modelData.kind === 'header' ? headerRow : channelRow
            }
        }
    }

    // the group of another node: a heading, not a control (fix round 1, review B N5)
    Component {
        id: headerRow
        ColumnLayout {
            objectName: 'channelBackupRestoreOtherNode'
            readonly property var entry: parent ? parent.modelData : ({})
            spacing: m3.space4
            M3Text {
                Layout.fillWidth: true
                Layout.topMargin: m3.space12
                Layout.leftMargin: m3.space16
                Layout.rightMargin: m3.space16
                role: 'titleSmall'
                wrapMode: Text.Wrap
                text: parent.entry.state || ''
            }
            M3Text {
                Layout.fillWidth: true
                Layout.leftMargin: m3.space16
                Layout.rightMargin: m3.space16
                Layout.bottomMargin: m3.space12
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: parent.entry.sub || ''
            }
        }
    }

    Component {
        id: channelRow
        M3ListItem {
            objectName: 'channelBackupRestoreRow'
            readonly property var entry: parent ? parent.modelData : ({})
            headlineMaxLines: 3
            supportingMaxLines: 10  // BR-302 (frames F2): the state and the deadline line, never cut
            headline: entry.name || ''
            // BR-302 (plan v2 D8): the second line about the saved state (its time, the deadline, our own closing)
            supporting: entry.saved ? (entry.state || '') + '\n' + entry.saved : (entry.state || '')
            leadingIconName: 'bolt'
            // a row opens its channel (its state, «Retry» after a request the node did not answer)
            onClicked: root.rowClicked(entry.cid)
        }
    }
}
