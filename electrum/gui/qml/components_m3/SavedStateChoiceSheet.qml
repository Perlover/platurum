import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// Platurum (BR-302, track state-restore-ui-2, plan v2 D6′): «{node} does not answer» — the one message about a silent node
// whose channels have a saved state: «Close now» · «Wait one day» · «Wait 7 days» (while a deadline waits: «Close now»
// and only a LATER wait). Opened by a component (no route) from the restore page after its batch, from the close window
// after a failed request, and from the channel page's deadline line. `cids` (hex), `since` (the wall time the failed
// request started; 0 = the dialog's reach window). The texts come from SavedStateChoice (Python); the QML only shows
// them. Every choice needs the ack and then the wallet's authentication; none is a default; «Later» does nothing.
M3BottomSheet {
    id: root
    objectName: 'savedStateChoiceSheet'

    property var cids: []
    property real since: 0

    title: choice.title
    // not closed while «Close now» runs (its outcome is shown here)
    allowClose: !choice.busy

    SavedStateChoice {
        id: choice
        onAuthRequired: (method, authMessage) => {
            app.handleAuthRequired(choice, method, authMessage)
        }
    }

    Component.onCompleted: choice.setup(Daemon.currentWallet, root.cids, root.since)
    onClosed: destroy()

    // our network and the node's silence, looked at again while the sheet is open (a node that answers meanwhile)
    Timer {
        objectName: 'savedStateChoiceTimer'
        interval: 5000
        repeat: true
        // fix1 (review B B10): also while the sheet offers nothing for now (no network for a moment) — the choices come
        // back when our network does; not while «Close now» runs or once a choice is made
        running: root.visible && choice.shown && !choice.busy && !choice.done
        onTriggered: choice.refresh()
    }

    contentItem: Flickable {
        id: flick
        objectName: 'savedStateChoiceFlick'
        implicitHeight: body.implicitHeight + m3.space16
        contentHeight: body.implicitHeight + m3.space16
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds
        ScrollIndicator.vertical: ScrollIndicator {}

        ColumnLayout {
            id: body
            x: m3.space16
            width: flick.width - 2 * m3.space16
            spacing: m3.space12

            M3Text {
                objectName: 'savedStateChoiceLead'
                Layout.fillWidth: true
                visible: choice.canChoose
                role: 'bodyMedium'
                wrapMode: Text.Wrap
                text: choice.lead
            }

            // the channels of the node: the copy's time, or why this one cannot be closed from its copy
            Repeater {
                model: choice.rows
                ColumnLayout {
                    required property var modelData
                    objectName: 'savedStateChoiceRow'
                    Layout.fillWidth: true
                    spacing: m3.space4
                    M3Text {
                        Layout.fillWidth: true
                        role: 'titleSmall'
                        wrapMode: Text.Wrap
                        text: modelData.name
                    }
                    M3Text {
                        Layout.fillWidth: true
                        visible: modelData.saved !== ''
                        role: 'bodyMedium'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        text: modelData.saved
                    }
                    M3Text {
                        Layout.fillWidth: true
                        visible: modelData.reason !== ''
                        role: 'bodyMedium'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        text: modelData.reason
                    }
                }
            }

            // one channel: what comes back to this wallet (the warning below speaks of «your part shown above»)
            ColumnLayout {
                objectName: 'savedStateChoiceAmount'
                Layout.fillWidth: true
                visible: choice.canChoose && choice.amountShown
                spacing: 2
                M3Text {
                    Layout.fillWidth: true
                    role: 'bodySmall'
                    color: m3.surfaceVariantOn
                    wrapMode: Text.Wrap
                    text: qsTranslate('CloseChannelDialog', 'Comes back to this wallet, less the network fee')
                }
                M3Amount {
                    Layout.fillWidth: true
                    amount: choice.amount
                }
                M3Text {
                    Layout.fillWidth: true
                    role: 'bodyMedium'
                    wrapMode: Text.Wrap
                    text: choice.delay
                }
            }

            // no choice: our network, the history, or the node answered (one line)
            M3InfoText {
                objectName: 'savedStateChoiceLine'
                Layout.fillWidth: true
                visible: choice.line !== '' && !choice.done
                textFormat: Text.PlainText
                text: choice.line
            }

            M3InfoText {
                objectName: 'savedStateChoiceWarning'
                Layout.fillWidth: true
                visible: choice.canChoose && choice.warning !== ''
                iconStyle: M3InfoText.IconStyle.Warn
                textFormat: Text.PlainText
                text: choice.warning
            }
            M3InfoText {
                objectName: 'savedStateChoiceF5'
                Layout.fillWidth: true
                visible: choice.canChoose
                compact: true
                textFormat: Text.PlainText
                text: choice.f5
            }
            M3InfoText {
                objectName: 'savedStateChoiceProxy'
                Layout.fillWidth: true
                visible: choice.canChoose && choice.proxyLine !== ''
                tone: 'warn'
                compact: true
                textFormat: Text.PlainText
                text: choice.proxyLine
            }
            M3Text {
                objectName: 'savedStateChoiceWaitText'
                Layout.fillWidth: true
                visible: choice.canChoose
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: choice.waitText
            }

            // the busy line of «Close now», then the outcome per channel
            M3InfoText {
                objectName: 'savedStateChoiceBusy'
                Layout.fillWidth: true
                visible: choice.busy
                iconStyle: M3InfoText.IconStyle.Spinner
                textFormat: Text.PlainText
                text: choice.busyText
            }
            Repeater {
                model: choice.results
                M3InfoText {
                    required property string modelData
                    objectName: 'savedStateChoiceResult'
                    Layout.fillWidth: true
                    textFormat: Text.PlainText
                    text: modelData
                }
            }

            // the acknowledgement, the last line above the choices
            M3CheckRow {
                id: ack
                objectName: 'savedStateChoiceAck'
                Layout.fillWidth: true
                visible: choice.canChoose
                text: qsTranslate('CloseChannelDialog', 'I understand: if the copy is out of date, I can lose everything in this channel')
            }

            M3Button {
                objectName: 'savedStateChoiceWait1d'
                Layout.fillWidth: true
                visible: choice.canChoose && choice.canWait1d
                enabled: ack.checked
                variant: 'tonal'
                text: qsTranslate('ChannelBackup', 'Wait one day')
                onClicked: choice.wait('1d')
            }
            M3Button {
                objectName: 'savedStateChoiceWait7d'
                Layout.fillWidth: true
                visible: choice.canChoose && choice.canWait7d
                enabled: ack.checked
                variant: 'tonal'
                text: qsTranslate('ChannelBackup', 'Wait 7 days')
                onClicked: choice.wait('7d')
            }
            M3Button {
                objectName: 'savedStateChoiceNow'
                Layout.fillWidth: true
                visible: choice.canChoose
                enabled: ack.checked
                variant: 'outlined'
                text: qsTranslate('ChannelBackup', 'Close now')
                onClicked: choice.closeNow()
            }
            M3Button {
                objectName: 'savedStateChoiceLater'
                Layout.fillWidth: true
                visible: !choice.busy
                variant: 'text'
                text: choice.canChoose ? qsTranslate('ChannelBackup', 'Later') : qsTranslate('ChannelBackup', 'Close')
                onClicked: root.close()
            }
        }
    }
}
