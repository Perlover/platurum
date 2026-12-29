// (the buttons below, and those of a file made from this one, replace the buttons of the file it is made from: without
// this they would be added to them)
pragma ListPropertyAssignBehavior: Replace

import QtQuick
import QtQuick.Controls

import "controls"

// Platurum (BR-733): the window that asks before a log is shared and then stays, saying that the log is being
// collected, until the file is ready: "Share log file" (SettingsTab.qml) and, made from it, "Share full log file"
// (FullLogConsentDialog.qml).
// The consent is the bare signal `accepted`: the button emits it and does not close the window. The backend
// (AppController, _start_log_run) then writes `collectingText` and `collecting` at once, collects the log, and closes
// the window when the file is ready or cannot be made. A window that closes earlier, in whatever way, cancels the
// work: the backend listens to `aboutToHide`. From then on, while the closing transition runs and the window is
// still on the screen, no button consents (`closing`).
//
// While the log is collected nothing moves under a finger. The window keeps its height: where the buttons need more
// room, the text above them gives it (and scrolls). The button that was pressed takes at least the place it had, and
// grows upwards and towards the start only. The button that cancels stays beside it where there is room; where there
// is none it stands above it, never where the finger is.
MessageDialog {
    id: dialog

    yesno: true
    safeButton: noButton   // (this file's own: the «No» of MessageDialog is not in the window)

    property bool collecting: false  // written by the backend
    property string collectingText   // written by the backend: its own string, "Collecting the log..."
    property string cancelText       // what the "No" button says while the log is collected
    property bool closing: false

    readonly property real buttonRoom: width - 2 * m3.space16  // the width of the row of buttons (M3Dialog)
    readonly property bool _cancelFitsBeside: shareButton.width + m3.space8 + noButton.implicitWidth <= buttonRoom

    onAboutToHide: closing = true
    // (the button that had the focus is disabled now: the window itself takes the focus, so that Escape goes on closing
    // it, and Space and Enter press nothing)
    onCollectingChanged: {
        if (collecting)
            contentItem.forceActiveFocus()
    }

    property real _restHeight: 0
    onHeightChanged: {
        if (!collecting)
            _restHeight = height
    }
    readonly property Binding _keepHeight: Binding {
        target: dialog
        property: 'height'
        value: Math.min(dialog._restHeight, dialog._freeHeight)
        when: dialog.collecting
    }
    // the text that gave room to the buttons shows whole lines only, as MessageDialog's does (BR-68): what is left of a
    // line goes under the text
    readonly property real _textRoom: height - header.height - footer.height - topPadding - m3.space8
    readonly property Binding _wholeLines: Binding {
        target: dialog
        property: 'bottomPadding'
        value: m3.space8 + (dialog._textRoom < dialog.contentItem.contentHeight && dialog._textRoom > dialog._textLine
                            ? dialog._textRoom % dialog._textLine : 0)
        when: dialog.collecting
    }

    // The button of the consent: `name`, and, while the log is collected, the busy mark and what is going on
    component ConsentButton: M3Button {
        id: button

        property string name
        property bool collecting: false
        property string collectingText
        property real room  // the widest it may be: then the label takes more lines instead of being cut with "…"

        property real _restWidth: 0
        property real _restHeight: 0
        onWidthChanged: {
            if (!collecting)
                _restWidth = width
        }
        onHeightChanged: {
            if (!collecting)
                _restHeight = height
        }

        variant: 'text'
        text: collecting ? collectingText : name
        width: Math.max(Math.min(implicitWidth, room), collecting ? _restWidth : 0)
        height: Math.max(implicitHeight, collecting ? _restHeight : 0)

        contentItem: Item {
            readonly property color color: label.color
            readonly property real markRoom: button.collecting ? mark.width + m3.space8 : 0

            implicitWidth: label.implicitWidth + markRoom
            implicitHeight: label.implicitHeight

            M3BusyIndicator {
                id: mark
                objectName: 'collectingMark'
                width: 24
                height: 24
                anchors.verticalCenter: parent.verticalCenter
                // beside the text (the pair is in the middle of the button), at its start
                readonly property real _x: (parent.width - label.contentWidth - parent.markRoom) / 2
                x: button.mirrored ? parent.width - _x - width : _x
                visible: button.collecting
                // (the buttons that a file made from this one replaced still exist, shown nowhere)
                running: button.collecting && button.parent !== null
            }
            Text {
                id: label
                x: button.mirrored ? 0 : parent.markRoom
                width: parent.width - parent.markRoom
                height: parent.height
                text: button.text
                font: button.font
                color: button._fg
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
            }
        }
    }

    buttons: [
        // (the row of buttons is filled from the end of the line: this one takes the line above the next)
        M3Button {
            objectName: 'shareLogCancelAbove'
            variant: 'text'
            text: dialog.cancelText
            visible: dialog.collecting && !dialog._cancelFitsBeside
            onClicked: dialog.doReject()
        },
        ConsentButton {
            id: shareButton
            objectName: 'shareLogYes'
            name: dialog.yesText
            collecting: dialog.collecting
            collectingText: dialog.collectingText
            room: dialog.buttonRoom
            enabled: !dialog.collecting && !dialog.closing
            onClicked: dialog.accepted()
        },
        M3Button {
            id: noButton
            objectName: 'shareLogNo'
            variant: 'text'
            text: dialog.collecting ? dialog.cancelText : dialog.noText
            visible: !dialog.collecting || dialog._cancelFitsBeside
            onClicked: dialog.doReject()
        }
    ]
}
