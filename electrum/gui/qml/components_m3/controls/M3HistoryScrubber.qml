import QtQuick
import QtQuick.Controls

// Platurum (BR-556): the scrubber of a long history list — a handle at the end edge of the list (the right; the left in
// the mirrored app, Arabic and Persian) that a finger drags up and down to travel the whole list at once, with a bubble
// beside it naming the month and year the list has reached («Октябрь 2025»: the label of the sticky month header,
// BR-555, so the two always agree). Used by controls/M3HistoryList over its ListView; it fills the view.
//
// When: it shows while the list is scrolled and hides after `hideDelay` ms at rest, and only on a list longer than
// `minScreens` screens (a short list is as before). Hidden, it takes no touch at all.
// Where the list goes: by the row's NUMBER, not by its height (the rows' heights differ): the handle's place on its
// track is the fraction row / (count - 1); a drag puts that row at the top of the view, just under the sticky header.
// The list follows the finger at once (each move), not after the release.
// Touch: only the handle takes it (its own 32 dp × handle + 16 dp area at the edge, which lies in the screen margin and
// the empty end padding of the rows on a phone): a tap anywhere else on a row opens the row as before; scrolling with a
// finger or the wheel and the sticky header are as before.
// Android's Back gesture from the side edges (gesture navigation): while the handle is shown its touch area is excluded
// from the system gesture (AppController.setGestureExclusion -> View.setSystemGestureExclusionRects, API 29+), so a drag
// of the handle is not taken as Back; hidden, nothing is excluded. Three-button navigation: nothing changes.
// Accessibility: no focus, no name — it repeats what the list's own scrolling does, and a handle that only a dragged
// finger moves has nothing a reader's actions could set; its items (a MouseArea, rectangles, a text shown only while
// held) declare no accessible role. (No `Accessible` here: the app's Qt for Android is built without it, and a file
// using that type does not load there — test_qml_node_search.TestNoAccessibleAttachedType.)
Item {
    id: root

    required property ListView view
    // the bubble's text for a section of the view (the sticky header's label)
    property var sectionLabel: function (section) { return section }
    // the height of the sticky header drawn for a section (a jump puts the row just under it)
    property var headerHeight: function (section) { return 0 }
    property int minScreens: 4
    property int hideDelay: 2000

    readonly property bool isLong: view.count > 1 && view.contentHeight > minScreens * view.height
    readonly property bool dragging: touch.pressed
    // shown: scrolled a moment ago, or held
    property bool shown: false
    readonly property alias handle: handle
    readonly property alias bubble: bubble
    readonly property alias touchArea: touch
    readonly property string bubbleText: sectionLabel(view.currentSection)

    // the handle's place: 0 at the top of its track, 1 at the bottom
    property real fraction: 0
    property int _lastRow: -1
    property real _pressHandleY: 0
    property real _pressY: 0

    readonly property real _trackTop: m3.space8
    readonly property real _trackHeight: Math.max(0, height - handle.height - 2 * m3.space8)


    function _topRow() {
        // the first row whose top part is in view (a section header in the flow may lie at the very top)
        for (var y = view.contentY + 1; y < view.contentY + view.height; y += m3.space8) {
            var i = view.indexAt(view.width / 2, y)
            if (i >= 0)
                return i
        }
        return -1
    }
    function _follow() {  // the handle follows the list (not while the finger holds it)
        if (dragging || !isLong)
            return
        if (view.atYBeginning)
            fraction = 0
        else if (view.atYEnd)
            fraction = 1
        else {
            var i = _topRow()
            if (i >= 0)
                fraction = i / (view.count - 1)
        }
    }
    function jumpTo(row) {
        // the row at the top of the view, just under the sticky header of its section
        row = Math.max(0, Math.min(view.count - 1, row))
        _lastRow = row
        if (row === 0) {
            view.positionViewAtBeginning()
            return
        }
        view.positionViewAtIndex(row, ListView.Beginning)
        var it = view.itemAtIndex(row)
        if (!it)
            return
        var y = Math.min(it.y - headerHeight(view.currentSection), view.contentY)
        view.contentY = Math.max(y, view.originY - view.topMargin)
    }
    function _show() {
        if (!isLong)
            return
        shown = true
        hideTimer.restart()
    }

    // the handle is put at the list's place first and shown after: the area first kept from the edge gestures (at the
    // show) is already the handle's
    Connections {
        target: root.view
        function onContentYChanged() {
            if (root.shown || root.view.moving)
                root._follow()
            if (root.view.moving)
                root._show()
        }
        function onMovementStarted() {
            root._follow()
            root._show()
        }
    }
    // a list that stops being long hides the handle, but not from under the finger that holds it (the release hides it
    // after hideDelay, as any release)
    onIsLongChanged: if (!isLong && !dragging) shown = false

    Timer {
        id: hideTimer
        interval: root.hideDelay
        onTriggered: if (!root.dragging) root.shown = false
    }

    // the touch area of the handle, at the end edge (mirrored with the layout)
    MouseArea {
        id: touch
        anchors.right: parent.right
        width: 32
        height: handle.height + m3.space16
        y: handle.y - m3.space8
        enabled: root.shown
        preventStealing: true
        onPressed: function (mouse) {
            root._pressHandleY = handle.y
            root._pressY = mapToItem(root, mouse.x, mouse.y).y
            root._lastRow = -1
            hideTimer.stop()
        }
        onPositionChanged: function (mouse) {
            var y = root._pressHandleY + mapToItem(root, mouse.x, mouse.y).y - root._pressY
            var f = root._trackHeight > 0 ? (y - root._trackTop) / root._trackHeight : 0
            root.fraction = Math.max(0, Math.min(1, f))
            var row = Math.round(root.fraction * (root.view.count - 1))
            if (row !== root._lastRow)
                root.jumpTo(row)
        }
        onReleased: hideTimer.restart()
        onCanceled: hideTimer.restart()
    }

    Rectangle {
        id: handle
        anchors.right: parent.right
        anchors.rightMargin: m3.space4
        width: root.dragging ? 12 : 8
        height: 48
        radius: width / 2
        y: root._trackTop + root.fraction * root._trackHeight
        color: root.dragging ? m3.primary : m3.surfaceVariantOn
        opacity: root.shown ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: 150 } }
    }

    // the month and year of the place reached, beside the handle while it is held
    Rectangle {
        id: bubble
        anchors.right: handle.left
        anchors.rightMargin: m3.space8  // close to the handle: it covers the end of the amount beside it whole
        visible: root.dragging
        // as wide as its text, at most what the list leaves beside the handle (a large text size: the text wraps)
        readonly property real _room: root.width - handle.width - handle.anchors.rightMargin - anchors.rightMargin
            - m3.space8
        width: Math.min(bubbleLabel.implicitWidth + 2 * m3.space16, _room)
        height: Math.max(48, bubbleLabel.height + 2 * m3.space8)
        radius: Math.min(m3.radiusXL, height / 2)
        y: Math.max(0, Math.min(root.height - height, handle.y + handle.height / 2 - height / 2))
        color: m3.inverseSurface
        M3Text {
            id: bubbleLabel
            anchors.centerIn: parent
            width: parent.width - 2 * m3.space16
            role: 'titleMedium'
            color: m3.inverseSurfaceOn
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            text: root.bubbleText
        }
    }

    // Android: no Back gesture from the edge over the shown handle's touch area (see the head of the file)
    readonly property string _exclusionKey: 'history-scrubber-' + (root + '')
    readonly property bool _excluding: shown && visible && isLong
    function _pushExclusion() {
        if (_excluding) {
            // in the window's coordinates (the scene's), neither the list's nor the screen's: the Java side sets the
            // area on the content view, where Qt's window is drawn from its top left corner, and Android adds that
            // view's place on the screen (BR-561, GestureExclusion; that part only the emulator scenario S90 checks)
            var p = touch.mapToItem(null, 0, 0)
            AppController.setGestureExclusion(_exclusionKey, p.x, p.y, touch.width, touch.height)
        } else {
            AppController.setGestureExclusion(_exclusionKey, 0, 0, 0, 0)
        }
    }
    // at most one update per 100 ms while the handle moves with the list; none while the finger holds it (the system
    // decided at the press)
    Timer {
        id: exclusionTimer
        interval: 100
        onTriggered: root._pushExclusion()
    }
    on_ExcludingChanged: _pushExclusion()
    onFractionChanged: if (_excluding && !dragging && !exclusionTimer.running) exclusionTimer.start()
    onDraggingChanged: if (!dragging && _excluding) _pushExclusion()
    Component.onDestruction: if (_excluding) AppController.setGestureExclusion(_exclusionKey, 0, 0, 0, 0)
}
