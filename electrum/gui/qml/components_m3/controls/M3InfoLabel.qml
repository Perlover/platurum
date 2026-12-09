import QtQuick
import QtQuick.Controls

// Platurum (BR-156): the label of a field with money that has an explanation: the label (an M3Text of `role`), and
// right after it, 4 dp away and centred on its first line, the app's `info` glyph (20 dp by default; dp, it does not
// grow with the text; two colours: on the neutral ground of a card, M3Icon `mono: false`). The label wraps (or
// elides) within its width minus the icon. Without `iconShown` it is the plain label.
// The whole row taps (design-v2 4.1): with a `target` (the row's item) a button covers the target — extended by the
// insets to the row's margins — under the row's content, with the Material 3 state layer (hover, pressed); a tap emits
// explain(). A swipe up or down that starts on the row explains nothing (M3SwipeGuard, BR-72; the same containment
// mask as M3ListItem, BR-76). No `Accessible` here: the app's Qt for Android has no accessibility, a file that uses the
// attached type fails to load there (tests/qml/test_qml_node_search.py, TestNoAccessibleAttachedType); the button's
// text is the label (`accessibleName`), what a reader would get if accessibility comes back.
Item {
    id: root

    property alias text: labelText.text
    property string role: 'bodyLarge'
    property alias wrapMode: labelText.wrapMode
    property alias elide: labelText.elide
    property alias color: labelText.color
    property bool iconShown: true
    property int iconSize: 20
    readonly property int iconSpace: iconShown ? 4 + iconSize : 0
    // the label's one-line width without the icon (a Text's implicit width does not depend on its wrapping)
    readonly property real labelImplicitWidth: labelText.implicitWidth

    property Item target: null
    property real insetLeft: 0
    property real insetRight: 0
    property real insetTop: 0
    property real insetBottom: 0
    property string accessibleName: labelText.text

    readonly property alias label: labelText
    readonly property alias button: tap

    signal explain()

    implicitWidth: labelText.implicitWidth + iconSpace
    implicitHeight: labelText.implicitHeight

    // Platurum (BR-138): mirrored (Arabic, Persian), the label stands at the right and the glyph 4 dp to the left of its
    // first line, which ends there (the label starts at the right: M3Text); the row's tap reaches the margins swapped
    readonly property bool _mirrored: LayoutMirroring.enabled

    M3Text {
        id: labelText
        x: root._mirrored ? root.width - width : 0
        role: root.role
        width: root.iconShown ? Math.min(implicitWidth, Math.max(0, root.width - root.iconSpace)) : root.width
        height: root.height
    }
    // the width of the label's first line as laid out (a wrapped label: the glyph stands after its first line, not at
    // the right edge of the label's width — seen on the phone at 150 %, "Можно / отправить"). Measured by a twin with
    // the label's font, width and wrapping, never shown: a lineLaidOut handler on the label itself changes how Qt lays
    // its lines out (the labels moved 16 px down on the phone).
    Text {
        id: twin
        property real firstLineWidth: implicitWidth
        visible: false
        width: labelText.width
        font: labelText.font
        wrapMode: labelText.wrapMode
        textFormat: labelText.textFormat
        text: labelText.text
        onLineLaidOut: (line) => {
            if (line.number === 0)
                twin.firstLineWidth = line.implicitWidth
        }
    }

    M3Icon {
        id: icon
        visible: root.iconShown
        iconName: 'info'
        size: root.iconSize
        mono: false
        x: root._mirrored ? labelText.x + labelText.width - Math.min(labelText.width, twin.firstLineWidth) - 4 - width
            : Math.min(labelText.width, twin.firstLineWidth) + 4
        // centred on the first line of the label (the label is centred in its height, its lines are `_style.line` high)
        y: Math.round((labelText.height - labelText.contentHeight) / 2 + (labelText._style.line - root.iconSize) / 2)
    }

    AbstractButton {
        id: tap
        parent: root.target
        visible: root.target !== null && root.iconShown
        enabled: visible
        z: -1
        x: root._mirrored ? -root.insetRight : -root.insetLeft
        y: -root.insetTop
        width: parent ? parent.width + root.insetLeft + root.insetRight : 0
        height: parent ? parent.height + root.insetTop + root.insetBottom : 0
        focusPolicy: Qt.TabFocus
        text: root.accessibleName

        M3SwipeGuard {
            id: swipeGuard
            button: tap
        }
        containmentMask: Item {
            width: swipeGuard.swiped && fingerDown.active ? 0 : tap.width
            height: swipeGuard.swiped && fingerDown.active ? 0 : tap.height
        }
        PointHandler {
            id: fingerDown
            onActiveChanged: swipeGuard.swiped = false
        }

        background: Rectangle {
            color: tap.down
                ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.statePressed)
                : tap.hovered || tap.visualFocus
                    ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.stateHover)
                    : 'transparent'
        }

        onClicked: {
            if (!swipeGuard.swiped)
                root.explain()
        }
    }
}
