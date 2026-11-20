import QtQuick
import QtQuick.Controls

// Platurum (BR-72): tells a tap from a vertical swipe on a button inside a scrollable window. A window's Flickable
// (StopAtBounds) takes a swipe away from the button under the finger only while it can move that way; at its top a
// swipe down, at its bottom a swipe up, and any swipe while the content fits, stay with the button, and Qt then treats
// the release as a click: a switch toggles wherever the finger is released, a row (check, radio, the row of a switch)
// when the finger is released still inside it — on a tall row (large text) that is an ordinary swipe.
// `swiped` becomes true once the finger has moved farther up or down than Qt.styleHints.startDragDistance and more than
// sideways since the press; it stays true after the release (Qt emits clicked after released) and is cleared by the
// next press or a cancel. The control makes itself not checkable while `swiped` (Qt's release then does not toggle it)
// and ignores a click that comes with it. A tap, a mouse click and a sideways drag are not affected. (The same rule as
// the two «Максимум» switches of BR-69, OpenChannelDialog.qml and InvoicePage.qml.)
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
