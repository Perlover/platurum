import QtQuick
import QtQuick.Controls

// Platurum (BR-72): tells a tap from a vertical swipe on a button inside a scrollable window. A window's Flickable
// (StopAtBounds) takes a swipe away from the button under the finger only while it can move that way; at its top a
// swipe down, at its bottom a swipe up, and any swipe while the content fits, stay with the button, and Qt then treats
// the release as a click: a switch toggles wherever the finger is released, a row (check, radio, the row of a switch)
// when the finger is released still inside it — on a tall row (large text) that is an ordinary swipe.
// `swiped` becomes true once the finger has moved farther up or down than Qt.styleHints.startDragDistance and more than
// sideways since the press; it stays true after the release (Qt emits clicked after released) and is cleared by the
// next press or a cancel. A tap (also one whose finger moves less than startDragDistance), a mouse click and a drag
// more sideways than up or down are not affected. What each control does while `swiped`:
// - M3SwitchRow: the row's onClicked emits no userToggled; its Switch is not checkable, and a toggle Qt makes anyway
//   (the knob dragged sideways on the way) is undone without userToggled.
// - M3CheckRow, M3RadioRow: not checkable, so Qt's release changes neither `checked` nor `checkState` (no toggled, no
//   new ButtonGroup.checkedButton). Qt STILL emits clicked (and ButtonGroup.clicked): read the value from toggled /
//   checked / checkedButton, never from clicked. A tristate M3CheckRow or one with its own nextCheckState is NOT
//   guarded (Qt's CheckDelegate changes checkState there whatever `checkable` says).
// - M3OptionsDialog's rows: not checkable, and their onClicked does nothing (no selected(), the dialog stays open).
// - M3SegmentedButton's segments: not checkable, and their onClicked emits no activated(); it still re-binds the
//   segment's `checked` to `selected` (unseen: a segment is drawn by `selected`, which the swipe does not change).
// - M3ListItem (every row built on it, BR-76) and the rows of NostrSwapServersDialog: the row's containment mask
//   shrinks to nothing while the finger stays down, so Qt ends that press with canceled instead of clicked (a swipe
//   the window takes: with neither); a row that moves under a still finger is a tap (see M3ListItem.qml).
// (The same rule as the two «Максимум» switches of BR-69, OpenChannelDialog.qml and InvoicePage.qml. A slider has its
// own guard, M3SliderSwipeGuard.qml, BR-80: it is not an AbstractButton.)
QtObject {
    id: guard

    property Item button  // the button: an AbstractButton (Item: a style may register its own AbstractButton type)
    property bool swiped: false
    property point _start

    readonly property Connections _connections: Connections {
        target: guard.button
        function onPressed() {
            guard._start = Qt.point(guard.button.pressX, guard.button.pressY)
            guard.swiped = false
        }
        function onPressYChanged() {
            var b = guard.button
            var dy = Math.abs(b.pressY - guard._start.y)
            if (b.pressed && dy > Qt.styleHints.startDragDistance && dy > Math.abs(b.pressX - guard._start.x))
                guard.swiped = true
        }
        function onCanceled() {
            guard.swiped = false
        }
    }
}
