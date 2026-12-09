import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// Progress of a channel opening in the Material 3 GUI: the one instance app.channelOpenProgressDialog (main.qml),
// driven by the ChannelOpener handlers of the Material 3 OpenChannelDialog.
// repeats: components/ChannelOpenProgressDialog.qml:10-129: the API (writable `state` '' / 'success' /
// 'failed', `error`, `info`, `peer`, resetDialog(), open()); no closing until the outcome (allowClose false, true in
// both outcome states); the spinner while opening, the outcome text, the peer, the error (failed) or the info
// (success) in plain text.
// Look: an M3Dialog; the headline and the icon above it follow the state ("Opening Channel..."
// with a spinner below, "Success!" with check_circle, "Problem opening channel" with error); after the outcome an
// "Ok" button closes the dialog (besides the Android back button and a tap outside, as allowClose allows).
// resetDialog() is the classic one (it does not clear `info`, which is shown only after success sets it).
// Strings keep the translation context of the classic file (qsTranslate('ChannelOpenProgressDialog', ...)).
// Platurum (BR-259, track open-gate, design v2 §2.4): an own opening waits for the channel backup — while the opening
// window's `gate` (the wallet's QEChannelGate) holds it, its `live` view drives three more states: `saving`
// (spinner), `backup_failed` (Retry / Save manually / Cancel opening), `ask_sent` ("Did you send the backup?" Yes / No);
// none of them closes. The single-channel "Save Channel Backup" window after success is gone: with "Share manually"
// ticked the success state offers "Share the backup" (the wallet's one package, QEChannelBackup.share).
// Platurum (BR-524): the dialog never grows past the free zone — at a large text size, or with a long reply of the node,
// its content scrolls (as HelpDialog's text) while the headline and the buttons stay in the window. Its height has
// HelpDialog's cap: window − 2·(24 + the taller system bar), 656 dp on an 800 dp window with bars of 24 and 48. A dialog
// up to the cap is laid out as before; a taller one scrolls — also one of 656–704 dp there, which, centered, used to
// stand clear of both bars. No field in it: the keyboard's free zone (HelpDialog's other branch) does not apply.
M3Dialog {
    id: dialog

    title: qsTranslate('ChannelOpenProgressDialog', 'Opening Channel...')

    allowClose: false

    // (BR-524) centered: the same margin above and below, clear of the status bar and of the navigation bar
    height: Math.min(implicitHeight, parent
        ? parent.height - 2 * (m3.space24 + Math.max(app.statusBarHeight, app.navigationBarHeight))
        : implicitHeight)

    property alias error: errorText.text
    property alias info: infoText.text
    property alias peer: peerText.text

    // the outcome states the opener's handlers write ('' while opening, 'success', 'failed')
    property string state: ''
    // Platurum (BR-259, track open-gate)
    property var gate: null
    property bool shareBackup: false
    readonly property var _live: dialog.gate && dialog.state === '' ? dialog.gate.live : null
    readonly property string _gateState: dialog._live ? (dialog._live.state || '') : ''

    function resetDialog() {
        state = ''
        errorText.text = ''
        peerText.text = ''
        shareBackup = false
        gate = null
    }

    Item {
        id: s
        state: dialog.state !== '' ? dialog.state : dialog._gateState
        states: [
            State {
                name: 'success'
                PropertyChanges { target: dialog; allowClose: true }
                PropertyChanges { target: dialog; title: qsTranslate('ChannelOpenProgressDialog', 'Success!') }
                PropertyChanges { target: dialog; iconName: 'check_circle' }
                PropertyChanges { target: infoText; visible: true }
            },
            State {
                name: 'failed'
                PropertyChanges { target: dialog; allowClose: true }
                PropertyChanges { target: dialog; title: qsTranslate('ChannelOpenProgressDialog', 'Problem opening channel') }
                PropertyChanges { target: dialog; iconName: 'error' }
                PropertyChanges { target: errorText; visible: true }
            },
            State {
                name: 'saving'
                PropertyChanges { target: dialog; title: dialog._live ? dialog._live.title : '' }
            },
            State {
                name: 'backup_failed'
                PropertyChanges { target: dialog; title: dialog._live ? dialog._live.title : '' }
                PropertyChanges { target: dialog; iconName: 'warning' }
            },
            State {
                name: 'ask_sent'
                PropertyChanges { target: dialog; title: dialog._live ? dialog._live.title : '' }
            }
        ]
    }

    contentItem: Flickable {
        id: flick
        implicitHeight: column.implicitHeight
        contentHeight: column.implicitHeight
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: column
            width: flick.width
            spacing: m3.space16

            M3BusyIndicator {
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredWidth: 48
                Layout.preferredHeight: 48
                running: visible
                visible: s.state == '' || s.state == 'saving'
            }

            Rectangle {
                Layout.fillWidth: true
                visible: peerText.text !== ''
                implicitHeight: peerText.implicitHeight + 2 * m3.space12
                radius: m3.radiusM
                color: m3.surfaceContainer
                M3Text {
                    id: peerText
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.margins: m3.space12
                    anchors.verticalCenter: parent.verticalCenter
                    role: 'bodyMedium'
                    wrapMode: Text.WrapAnywhere
                    horizontalAlignment: Text.AlignHCenter
                }
            }

            // Platurum (BR-259, track open-gate): the lines of the state the gate shows
            Repeater {
                model: s.state === 'saving' || s.state === 'backup_failed' || s.state === 'ask_sent'
                    ? (dialog._live.lines || []) : []
                M3Text {
                    required property string modelData
                    objectName: 'channelGateLine'
                    Layout.fillWidth: true
                    role: 'bodyMedium'
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                    text: modelData
                }
            }

            M3InfoText {
                id: errorText
                Layout.fillWidth: true
                visible: false
                iconStyle: M3InfoText.IconStyle.Error
                textFormat: Text.PlainText
            }

            M3InfoText {
                id: infoText
                Layout.fillWidth: true
                visible: false
                textFormat: Text.PlainText
            }

            // the gate's buttons, one above the other (design v2 §3.5: long labels wrap inside the button)
            ColumnLayout {
                Layout.fillWidth: true
                spacing: m3.space8
                visible: gateButtons.count > 0
                Repeater {
                    id: gateButtons
                    model: s.state === 'backup_failed' || s.state === 'ask_sent' ? (dialog._live.buttons || []) : []
                    M3Button {
                        required property var modelData
                        required property int index
                        objectName: 'channelGateButton'
                        Layout.fillWidth: true
                        variant: index === 0 ? 'filled' : 'outlined'
                        text: modelData.text
                        onClicked: dialog.gate.act(modelData.action, dialog._live.cid || '')
                    }
                }
            }

            // (BR-524) a zero-size item last: before the content scrolled, the state holder `s` above was this
            // column's last item (the dialog's default property put it here) and the column's spacing below the last
            // visible item came with it — kept, so a content that fits is laid out as before
            Item { }
        }

        ScrollIndicator.vertical: ScrollIndicator { }
    }

    buttons: [
        M3Button {
            objectName: 'channelBackupShareButton'
            variant: 'text'
            visible: dialog.allowClose && s.state === 'success' && dialog.shareBackup
            text: qsTranslate('ChannelBackup', 'Share the backup')
            onClicked: {
                var b = Daemon.currentWallet ? Daemon.currentWallet.channelBackup : null
                if (b)
                    b.share()
            }
        },
        M3Button {
            variant: 'text'
            visible: dialog.allowClose
            text: qsTr('Ok')
            onClicked: dialog.close()
        }
    ]
}
