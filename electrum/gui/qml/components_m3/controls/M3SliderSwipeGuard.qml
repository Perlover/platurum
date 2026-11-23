import QtQuick

// Platurum (BR-80): tells a drag along a slider's track from a vertical swipe that starts on it. Declared inside the
// Slider (its parent); it only watches the finger (a passive grab), the slider and the window behave as without it.
// A window's Flickable (StopAtBounds) takes a swipe away from the slider under the finger only while it can move that
// way; at its top a swipe down, at its bottom a swipe up, and any swipe while the content fits, stay with the slider,
// and Qt then sets the slider to the point where the finger is released (and emits moved).
// The first axis on which the finger passes Qt.styleHints.startDragDistance from the press wins (the same distance and
// the same decision as Qt's: the slider takes the finger on the sideways one, the window on the vertical one); on the
// same move the farther one. `swiped` is true when that was the vertical axis; it stays true through the release
// (this handler lets the finger go first, then Qt sets the slider's value and emits moved) and is cleared right after
// the release has been handled (a deferred call), so a later keyboard step moves the slider as before; the next press
// clears it too. A tap on the track (also one whose finger moves less than startDragDistance) and a drag that goes
// along the track first are not affected, also when they go up or down later. The slider's owner reads `swiped` where
// it passes the value on (the moved signal, or a valueChanged of a user move) and, while it is true, passes nothing on
// and puts the value it had back.
// A mouse press on a desktop Slider moves it at once (before any move): mouse drags are as without this guard.
PointHandler {
    id: guard

    property bool swiped: false
    property bool _decided: false
    property point _start

    target: null

    onActiveChanged: {
        if (active) {
            guard._start = guard.point.pressPosition
            guard.swiped = false
            guard._decided = false
        } else {
            Qt.callLater(guard._released)
        }
    }
    // (after the event that lifted the finger; a new press that came first keeps its own decision)
    function _released() {
        if (!guard.active)
            guard.swiped = false
    }
    onPointChanged: {
        if (!guard.active || guard._decided)
            return
        var d = Qt.styleHints.startDragDistance
        var dx = Math.abs(guard.point.position.x - guard._start.x)
        var dy = Math.abs(guard.point.position.y - guard._start.y)
        if (dy > d && (dx <= d || dy > dx)) {
            guard.swiped = true
            guard._decided = true
        } else if (dx > d) {
            guard._decided = true
        }
    }
}
