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
// Platurum (BR-526): when the dialog scrolls and its headline (with the icon) fixed above the content would leave the
// content less than half of the dialog's height — at a large text size the headline alone took most of the window and
// the content a slot of a line or two — the headline and the icon leave the header and scroll at the top of the
// content, where they stood; the buttons below stay fixed. A dialog that fits, or whose content keeps at least half of
// it, is laid out as before. The content is shown from its top, the headline with it, whenever what it shows changes:
// a new state, the next opening of the one instance, the headline moving into or out of the content.
M3Dialog {
    id: dialog

    title: qsTranslate('ChannelOpenProgressDialog', 'Opening Channel...')

    allowClose: false

    // (BR-524) centered: the same margin above and below, clear of the status bar and of the navigation bar
    readonly property real _cap: parent
        ? parent.height - 2 * (m3.space24 + Math.max(app.statusBarHeight, app.navigationBarHeight))
        : Infinity
    height: Math.min(implicitHeight, _cap)

    // (BR-526) the height of the dialog with the headline fixed above the content (M3Dialog's layout: the paddings, the
    // header, the content, the footer) and the part of it the content would get: both come from the fixed headline's
    // own height (fixedHead, measured in either mode) and the content without the headline (body), so moving the
    // headline does not change them
    readonly property real _fixedHeight: topPadding + bottomPadding + fixedHead.implicitHeight + body.implicitHeight
        + implicitFooterHeight
    readonly property real _fixedContentRoom: _cap - (topPadding + bottomPadding + fixedHead.implicitHeight
        + implicitFooterHeight)
    readonly property bool headScrolls: _fixedHeight > _cap && _fixedContentRoom < _cap / 2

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
        _toTop()
    }

    // (BR-526) the content from its top, the headline with it: the app keeps ONE instance (main.qml) and changes its
    // state while it is open, so a scroll left from the state before, or from the opening before, would show the new
    // state without its headline; a running flick is stopped first, or it would move the content on
    function _toTop() {
        flick.cancelFlick()
        flick.contentY = 0
    }
    onHeadScrollsChanged: _toTop()

    Item {
        id: s
        state: dialog.state !== '' ? dialog.state : dialog._gateState
        onStateChanged: dialog._toTop()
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

    // (BR-526) the headline with the icon above it, as M3DialogBase's header draws it (its status bar spacer left out:
    // M3Dialog never shows it); one in the header, one at the top of the content. `sideSpace` is the headline's side
    // padding, `topSpace` the space above the first of the two
    // repeats: controls/M3DialogBase.qml, its `header:` (the icon, the headline) — a change there is one here too
    component Headline: ColumnLayout {
        id: headline
        property real sideSpace
        property real topSpace
        spacing: m3.space16

        M3Icon {
            visible: dialog.iconName !== ''
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: headline.topSpace
            iconName: dialog.iconName
            color: m3.secondary
        }

        M3Text {
            visible: dialog.title !== ''
            Layout.fillWidth: true
            leftPadding: headline.sideSpace
            rightPadding: headline.sideSpace
            topPadding: dialog.iconName !== '' ? 0 : headline.topSpace
            role: 'headlineSmall'
            wrapMode: Text.Wrap
            lineHeightMode: Text.ProportionalHeight
            lineHeight: 1.0
            horizontalAlignment: dialog.iconName !== '' ? Text.AlignHCenter : Text.AlignLeft
            text: dialog.title
        }
    }

    // (BR-526) the fixed headline; while the headline scrolls with the content the header has no height and this one
    // is hidden (its implicit height, which headScrolls reads, does not depend on that)
    header: Item {
        implicitHeight: dialog.headScrolls ? 0 : fixedHead.implicitHeight
        Headline {
            id: fixedHead
            objectName: 'channelOpenFixedHeadline'
            width: parent.width
            visible: !dialog.headScrolls
            sideSpace: m3.space24
            topSpace: m3.space24
        }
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

            // (BR-526) the headline at the top of the content: the content starts topPadding (16) below the place of the
            // header, so the space above it is 24 − 16 and it stands where the fixed one stood; the column's spacing
            // below it is the topPadding that separated the header from the content. Its side padding is the
            // dialog's (the content's width is the headline's width in the header): the lines wrap the same way
            Headline {
                objectName: 'channelOpenScrollingHeadline'
                Layout.fillWidth: true
                visible: dialog.headScrolls
                sideSpace: 0
                topSpace: m3.space24 - m3.space16
            }

            ColumnLayout {
                id: body
                Layout.fillWidth: true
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
                // column's last item (the dialog's default property put it here) and the column's spacing below the
                // last visible item came with it — kept, so a content that fits is laid out as before
                Item { }
            }
        }

        ScrollIndicator.vertical: ScrollIndicator { }
    }

    buttons: [
        M3Button {
            objectName: 'channelBackupShareButton'
            variant: 'text'
            width: Math.min(implicitWidth, parent ? parent.width : implicitWidth)  // (BR-795) a long label wraps in the button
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
