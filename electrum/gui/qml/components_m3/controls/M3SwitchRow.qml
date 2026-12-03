import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

// List row with a switch on the right. `checked` (inherited, the row is not checkable, so a tap
// does not flip it) is meant to be BOUND to a backend property; userToggled(checked) is emitted
// only on user action (tap on the switch or anywhere on the row), so the initial value writes
// nothing. The handler writes the backend; the binding updates the row.
// Platurum (BR-72): a swipe up or down that starts on the row or on its switch scrolls, it never toggles
// (M3SwipeGuard: one guard for a press on the row, one for a press on the switch).
// The row's guard is also cleared when the finger is lifted (M3ListItem's _fingerDown): a swipe the window takes ends
// with no canceled (M3ListItem lets the row go first, BR-76), and a guard left set would make the next click without a
// press (TalkBack's double tap, accessiblePressAction) toggle nothing.
// Platurum (BR-375, design v2 §3): `rowToggles: false` — only the switch toggles; a tap on the row then emits nothing of
// its own (the consumer's onClicked decides: the Channel backup page opens the place's sheet). Default true: every other
// row of the app toggles on a tap anywhere, as before.
M3ListItem {
    id: root

    signal userToggled(bool checked)
    property bool rowToggles: true

    checkable: false
    onClicked: {
        if (root.rowToggles && !rowGuard.swiped)
            root.userToggled(!root.checked)
    }

    M3SwipeGuard {
        id: rowGuard
        button: root
    }
    on_FingerDownChanged: rowGuard.swiped = false

    trailing: Component {
        Switch {
            id: sw
            checked: root.checked
            enabled: root.enabled
            checkable: !swGuard.swiped
            M3SwipeGuard {
                id: swGuard
                button: sw
            }
            // A disabled switch is drawn by disabledIndicator below instead of the style's indicator: the row already
            // shows its content at m3.disabledContentOpacity, and the style's own disabled colours (track onSurface at
            // 12 %, handle in surface) on top of that leave the switch almost invisible on a card, "on" looking like "off".
            indicator.visible: sw.enabled
            onToggled: {
                var value = sw.checked
                sw.checked = Qt.binding(function() { return root.checked })
                if (!swGuard.swiped)  // (swiped: the knob was dragged sideways on the way, Qt toggles it anyway)
                    root.userToggled(value)
            }

            // Material 3 disabled switch in full-strength roles, muted by the row's opacity: "on" is a filled track in
            // surfaceOn with a handle in surface, "off" an outline and a small handle in surfaceOn. Geometry follows the
            // style's indicator (track 52x32: handle 24 when on, 16 when off).
            Item {
                id: disabledIndicator
                visible: !sw.enabled
                x: sw.indicator.x
                y: sw.indicator.y
                width: sw.indicator.width
                height: sw.indicator.height
                // one layer, so the row's opacity applies to the switch as a whole: the handle stays solid
                // instead of letting the track show through it
                layer.enabled: visible

                Rectangle {
                    anchors.fill: parent
                    radius: height / 2
                    color: sw.checked ? m3.surfaceOn : 'transparent'
                    border.width: 2
                    border.color: m3.surfaceOn
                }
                Rectangle {
                    readonly property real size: sw.checked ? parent.height - 8 : parent.height / 2
                    width: size
                    height: size
                    radius: size / 2
                    x: sw.checked !== sw.mirrored ? parent.width - (parent.height + size) / 2 : (parent.height - size) / 2
                    y: (parent.height - size) / 2
                    color: sw.checked ? m3.surface : m3.surfaceOn
                }
            }
        }
    }
}
