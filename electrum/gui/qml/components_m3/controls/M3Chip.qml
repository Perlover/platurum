import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

// Material 3 chip (assist/filter): height 32 (higher with a large text size), radius 8, 1 px outlineVariant border, leading icon 18.
// checkable chips fill with secondaryContainer when checked. tone: '' | 'error' | 'tertiary' fills
// the container of that role without a border (status chips such as "Disconnected", "Testnet").
// The leading icon is asked by name (`iconName`). On a coloured container - of a toned chip, and of a checked chip
// (secondaryContainer) - it is drawn in one colour (`iconColor`); a chip without a tone that is not checked stands
// on neutral ground (two colours where the icon has them).
AbstractButton {
    id: root

    property string tone: ''
    property string iconName
    property color iconColor: tone === 'error' ? m3.errorContainerOn
        : tone === 'tertiary' ? m3.tertiaryContainerOn
        : m3.primary
    property bool iconMono: tone !== '' || checked

    readonly property color _container: tone === 'error' ? m3.errorContainer
        : tone === 'tertiary' ? m3.tertiaryContainer
        : checked ? m3.secondaryContainer
        : 'transparent'
    readonly property color _content: tone === 'error' ? m3.errorContainerOn
        : tone === 'tertiary' ? m3.tertiaryContainerOn
        : checked ? m3.secondaryContainerOn
        : m3.surfaceVariantOn

    // 6 above and below the 20 high label line at 100 %; the label line grows with the text size
    implicitHeight: Math.max(32, row.implicitHeight + 2 * 6)
    implicitWidth: row.implicitWidth + leftPadding + rightPadding
    // (BR-138: the icon's side is the start — the right in the mirrored app; Qt does not mirror a control's padding)
    leftPadding: LayoutMirroring.enabled ? 16 : iconName !== '' ? 8 : 16
    rightPadding: LayoutMirroring.enabled && iconName !== '' ? 8 : 16
    opacity: enabled ? 1 : m3.disabledContentOpacity

    // Platurum (BR-149): a swipe up or down that starts on the chip (a chip of Home or Settings, in a scrollable window)
    // opens nothing; the same three blocks as M3ListItem.qml (BR-76; its comment says how they work). M3SwipeGuard sees
    // the swipe; while it does and the finger is down (fingerDown, a passive PointHandler) the containment mask is
    // empty, so Qt ends the press with canceled instead of clicked. The mask is whole again once the finger is lifted
    // (or the window took the swipe), so the next press always hits the chip. A tap, a mouse click and a drag more
    // sideways than up or down are as before. A CHECKABLE chip is not guarded by this: Qt sets its check state on the
    // release (toggled) when the point is inside it, and the PointHandler has given the mask back by then.
    // swipeGuarded: false leaves the chip exactly as it was before the guard (its guard has no button, no mask, its
    // PointHandler is disabled): the seed keyboard's suggestions, where a tap whose finger slides up or down picks
    // the word, as on a key. No PointHandler of its own on a chip: Qt gives a press to one PointHandler of an item only.
    property bool swipeGuarded: true
    M3SwipeGuard {
        id: swipeGuard
        button: root.swipeGuarded ? root : null
    }
    readonly property Item _swipeMask: Item {
        width: swipeGuard.swiped && fingerDown.active ? 0 : root.width
        height: swipeGuard.swiped && fingerDown.active ? 0 : root.height
    }
    containmentMask: swipeGuarded ? _swipeMask : null
    PointHandler {
        id: fingerDown
        enabled: root.swipeGuarded
        onActiveChanged: swipeGuard.swiped = false
    }

    background: Rectangle {
        radius: m3.radiusS
        color: root.pressed
            ? m3.stateLayer(root._container.a > 0 ? root._container : m3.surface, root._content, m3.statePressed)
            : root._container
        border.width: root.tone === '' && !root.checked ? 1 : 0
        border.color: m3.outlineVariant
    }

    contentItem: Item {
        implicitWidth: row.implicitWidth
        implicitHeight: row.implicitHeight
        Row {
            id: row
            anchors.verticalCenter: parent.verticalCenter
            spacing: 8
            M3Icon {
                anchors.verticalCenter: parent.verticalCenter
                visible: root.iconName !== ''
                iconName: root.iconName
                size: 18
                color: root.iconColor
                mono: root.iconMono
            }
            M3Text {
                anchors.verticalCenter: parent.verticalCenter
                role: 'labelLarge'
                text: root.text
                color: root._content
            }
        }
    }
}
