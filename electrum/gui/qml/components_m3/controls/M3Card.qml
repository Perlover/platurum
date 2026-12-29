import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

// Material 3 card: a tonal container (no shadow, elevation by tone). Children go inside, with padding.
// clickable: true adds a state layer and emits clicked() on a tap anywhere on the card, padding included.
// On a computer a clickable card is a stop of the Tab key, too: Enter and the Space key are a tap, a frame shows the focus.
Pane {
    id: root

    property color color: m3.surfaceContainerLow
    property color contentColor: m3.surfaceOn
    property int radius: m3.radiusL
    property bool clickable: false
    signal clicked()

    padding: m3.space16
    Material.elevation: 0

    // The handler belongs to the Pane itself (its `data`): a handler declared in the body would go to the
    // content item (the default property contentData), which excludes the padding, and one inside
    // `background` never sees the press (the background lies under the Pane, which accepts all buttons).
    // longPressThreshold 0: a long hold still taps, as the MouseArea of the classic BalanceSummary.
    data: [
        TapHandler {
            id: tap
            enabled: root.clickable
            longPressThreshold: 0
            onTapped: root.clicked()
        },
        // Platurum, on a computer: the frame of the focus is what has the focus. Not the Pane: it is a focus scope, which
        // hands its focus on to the button or the field inside of it that had it last - Shift+Tab would never get out -,
        // and gets the keys they leave. A child of the Pane, before its content: Tab comes to the card first
        Rectangle {
            objectName: 'focusFrame'
            anchors.fill: parent
            radius: root.radius
            visible: m3.desktop && root.clickable
            activeFocusOnTab: true
            color: 'transparent'
            border.width: activeFocus ? 2 : 0
            border.color: m3.primary
            Keys.onReturnPressed: (event) => { if (m3.keyActivates(event)) root.clicked() }
            Keys.onEnterPressed: (event) => { if (m3.keyActivates(event)) root.clicked() }
            Keys.onSpacePressed: (event) => { if (m3.keyActivates(event)) root.clicked() }
        }
    ]

    // No accessibility attached properties: Electrum's Android Qt lacks them, and all of M3 would fail to load.

    background: Rectangle {
        color: root.color
        radius: root.radius

        Rectangle {
            anchors.fill: parent
            radius: parent.radius
            visible: root.clickable && tap.pressed
            color: Qt.rgba(root.contentColor.r, root.contentColor.g, root.contentColor.b, m3.statePressed)
        }
    }
}
