import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

// Material 3 button. variant: 'filled' | 'tonal' | 'outlined' | 'text'; size: 40 or 56; shape: 'full' | 'large'.
// Own background with a state layer (Material.background on a Button is not drawn reliably in
// Qt 6.10, and the Material ripple lives in the private Material.impl module).
// A label wider than the button goes on in a second line and the button grows with it (BR-795);
// not with `wrapLabel: false`, where the place has no room for that.
// The icon is asked by name (`iconName`, 18 dp, before the text) and drawn by M3Icon in the colour of the text.
Button {
    id: root

    property string variant: 'filled'
    property int size: 40
    property string shape: 'full'
    property string iconName
    property bool wrapLabel: true
    // the mode of the icon (M3Icon.mono): one colour on the coloured container of a filled or tonal button; an
    // outlined or text button stands on neutral ground. A disabled button always shows it in one colour
    property bool iconMono: variant === 'filled' || variant === 'tonal'

    readonly property color containerColor: variant === 'filled'
        ? m3.primary
        : variant === 'tonal'
            ? m3.secondaryContainer
            : 'transparent'  // outlined, text
    // may be overridden, e.g. a text button on a colored container (M3Banner)
    property color contentColor: variant === 'filled'
        ? m3.primaryOn
        : variant === 'tonal'
            ? m3.secondaryContainerOn
            : m3.primary

    flat: variant === 'text' || variant === 'outlined'
    topInset: size === 56 ? 0 : 4
    bottomInset: size === 56 ? 0 : 4
    leftPadding: variant === 'text' ? 12 : 24
    rightPadding: variant === 'text' ? 12 : 24
    topPadding: topInset + m3.space8
    bottomPadding: bottomInset + m3.space8
    // `size` high, higher when the label grows with a large text size
    implicitHeight: Math.max(size + topInset + bottomInset, implicitContentHeight + topPadding + bottomPadding)
    font.pixelSize: m3.textStyle('labelLarge').size
    font.weight: m3.textStyle('labelLarge').weight
    font.letterSpacing: m3.textStyle('labelLarge').tracking
    font.capitalization: Font.MixedCase

    // BR-596: one short touch pulse per activation (`clicked`): a tap released on the button, the keyboard. A press
    // dragged off and released outside, a disabled button and a press-and-hold that a place handles (Qt emits no
    // clicked after it) give none. AppController.haptic() is Android's VIRTUAL_KEY, which keeps the system setting
    // for touch feedback; elsewhere it does nothing. A place's own onClicked runs as well (handlers add up).
    // The guard: scenes built without AppController, or with a stand-in that has no haptic(), stay silent.
    onClicked: {
        if (typeof AppController !== 'undefined' && AppController && typeof AppController.haptic === 'function')
            AppController.haptic()
    }

    // Platurum, on a computer: Enter presses the button in focus, as the Space key does everywhere (M3Theme.keyActivates)
    Keys.onReturnPressed: (event) => { if (m3.keyActivates(event)) root.click() }
    Keys.onEnterPressed: (event) => { if (m3.keyActivates(event)) root.click() }

    // Platurum, on a computer: the button in focus has a frame instead of the state layer. Not only for visualFocus: a focus
    // that comes back when a window closes has another reason than Tab, and Enter presses the button then, too
    readonly property bool _framed: m3.desktop && activeFocus && focusReason !== Qt.MouseFocusReason

    readonly property color _fg: enabled
        ? contentColor
        : Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.disabledContentOpacity)

    contentItem: M3IconLabel {
        spacing: 8
        mirrored: root.mirrored
        display: root.display
        iconName: root.iconName
        iconSize: 18
        mono: root.iconMono
        text: root.text
        wrapLabel: root.wrapLabel
        font: root.font
        color: root._fg
    }

    // container with the state layer of the given opacity (transparent containers: the layer only)
    function _layered(opacity) {
        if (containerColor.a === 0)
            return Qt.rgba(contentColor.r, contentColor.g, contentColor.b, opacity)
        return opacity > 0 ? m3.stateLayer(containerColor, contentColor, opacity) : containerColor
    }

    background: Rectangle {
        implicitWidth: 64
        implicitHeight: root.size
        radius: root.shape === 'large' ? m3.radiusL : height / 2
        color: !root.enabled
            ? (root.containerColor.a === 0
                ? 'transparent'
                : Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.disabledContainerOpacity))
            : root._layered(root.down ? m3.statePressed : root.hovered || (root.visualFocus && !m3.desktop) ? m3.stateHover : 0)
        border.width: root.variant === 'outlined' ? 1 : 0
        border.color: root.enabled
            ? m3.outline
            : Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.disabledContainerOpacity)

        // around the container, 2 away from it: a filled button has the colour of the frame itself
        Rectangle {
            objectName: 'focusFrame'
            visible: root._framed
            anchors.fill: parent
            anchors.margins: -4
            radius: parent.radius + 4
            color: 'transparent'
            border.width: 2
            border.color: m3.primary
        }
    }
}
