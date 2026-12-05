import QtQuick

// Platurum (BR-427): the keyboard-free zone — the part of the window above the on-screen keyboard (main.qml makes one,
// as the first child of the Overlay; the pages of the stack and the dialogs are laid out in it, see also
// M3DialogBase.resizeWithKeyboard). While the keyboard is open the zone is in the state 'visible' and as high as the part
// above the keyboard; when it closes the zone waits 200 ms and grows back to the window in 50 ms (as main.qml did).
// `keyboardTop`: the top of the keyboard in the window's units, 0 while it is closed (main.qml binds
// Qt.inputMethod.keyboardRectangle.y / Screen.devicePixelRatio); `screenHeight`: the screen's available height
// (Screen.desktopAvailableHeight). The height while the keyboard is open is main.qml's formula
// parent.height - (screenHeight - keyboardTop); a keyboard that reads closed never gives a height: the last open one is
// used instead (the formula at keyboardTop 0 is a negative number, and the order in which QML re-evaluates the bindings
// at a change is not ours).
// The HOLD: a press (a finger, or the left mouse button) anywhere in the window that begins while the zone is shorter
// than the window — the keyboard open, or its closing pause still running — freezes the zone: it keeps the state it had
// at the press ('visible'; or 'closing' when the keyboard had already gone, which every reader takes for "not visible")
// and its height, until every press it holds has ended (lifted, cancelled, taken by another grabber) or `holdLimit` ms
// after the press. The press takes the focus from the field and the keyboard closes as before, but nothing laid out in
// the zone moves under the finger, so the button still under it gets its click (one tap = the action). When the hold
// ends the zone follows the keyboard: closed -> the closing pause and growth as before. `held` is true meanwhile; a
// screen's own scroll or show/hide on a focus change waits for it (M3KeyboardFollower, OpenChannelDialog._searching,
// ReceiveRequestDialog._keepInView).
// The press is seen by two PointHandlers on an item above everything at the window's root (passive grab, the point not
// accepted: the press goes on to the button as before). It must be the first to see it: a PointHandler takes only a
// point nobody grabbed exclusively yet (Qt 6.10 qquicksinglepointhandler.cpp:94). It is not a child of the Overlay (the
// Overlay would take any press on it for a press outside every popup and close them), and it takes part in the delivery
// only while the zone is short or held: without the keyboard (the desktop) taps go exactly as before.
Item {
    id: zone

    property real keyboardTop: 0
    property real screenHeight: 0
    property int holdLimit: 3000
    readonly property bool held: _held

    property bool _held: false
    property string _heldState: ''
    property real _heldHeight: 0
    property real _lastOpen: parent ? parent.height : 0
    readonly property real _openNow: keyboardTop !== 0 && parent ? parent.height - (screenHeight - keyboardTop) : -1
    on_OpenNowChanged: {
        if (_openNow >= 0)
            _lastOpen = _openNow
    }

    width: parent ? parent.width : 0
    height: parent ? parent.height : 0

    // a press began (`active`) or ended on one of the two handlers
    function _press(active) {
        if (active && !_held && parent && height < parent.height - 0.5) {
            _heldHeight = height
            _heldState = state
            _held = true
            holdBound.restart()
        } else if (!active && _held && !firstPoint.active && !secondPoint.active) {
            _release()
        }
    }
    function _release() {
        holdBound.stop()
        _held = false
    }

    states: [
        State {
            name: 'visible'
            when: zone._held ? zone._heldState === 'visible' : zone.keyboardTop !== 0
            PropertyChanges {
                target: zone
                height: zone._held ? zone._heldHeight
                    : zone.keyboardTop !== 0 && zone.parent ? zone.parent.height - (zone.screenHeight - zone.keyboardTop)
                    : zone._lastOpen
            }
        },
        State {
            name: 'closing'
            when: zone._held && zone._heldState !== 'visible'
            PropertyChanges {
                target: zone
                height: zone._heldHeight
            }
        }
    ]

    transitions: [
        Transition {
            from: ''
            to: 'visible'
            NumberAnimation {
                properties: 'height'
                duration: 100
                easing.type: Easing.OutQuad
            }
        },
        Transition {
            from: 'visible'
            to: ''
            SequentialAnimation {
                PauseAnimation {
                    duration: 200
                }
                NumberAnimation {
                    properties: 'height'
                    duration: 50
                    easing.type: Easing.OutQuad
                }
            }
        },
        // the closing pause already ran before the press that froze it
        Transition {
            from: 'closing'
            to: ''
            NumberAnimation {
                properties: 'height'
                duration: 50
                easing.type: Easing.OutQuad
            }
        },
        // a field pressed in the closing pause opened the keyboard again
        Transition {
            from: 'closing'
            to: 'visible'
            NumberAnimation {
                properties: 'height'
                duration: 100
                easing.type: Easing.OutQuad
            }
        }
    ]

    Timer {
        id: holdBound
        interval: zone.holdLimit
        onTriggered: zone._release()
    }

    Item {
        id: pressWatch
        parent: zone.Window.contentItem
        anchors.fill: parent
        z: 1000002  // above the Overlay (1000001): the first to see a press
        enabled: zone._held || (zone.parent !== null && zone.height < zone.parent.height - 0.5)

        PointHandler {
            id: firstPoint
            onActiveChanged: zone._press(active)
        }
        // a second finger (a PointHandler follows one point; a sibling never takes the point the first one has)
        PointHandler {
            id: secondPoint
            onActiveChanged: zone._press(active)
        }
    }
}
