import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

// Platurum (BR-273, plan amounts-tile D5): the line under an amount field that says how much Lightning can carry now —
// «⚡ Can send: N sat» (Send: a tap puts N into the field), «⚡ Can receive: N sat» (Receive: a tap opens «Can receive»),
// «⚡ ≈ N CZK» under the fiat field. Its own row under the field, never beside it (the field keeps its 8 digits); a tap
// target of at least 48 dp; in the style of a field's supporting text (bodySmall, surfaceVariantOn; `warn`: the error
// colour). It formats nothing: the screen gives the text (StyledText: an amount's no-break spaces as m3.styledText).
// `onchainAny`: after it the on-chain chain icon and «∞» — on-chain takes any amount — on the same line while it fits,
// else on the next. Takes no focus: a tap never takes the focus from the field being edited.
// (No `Accessible` attached type: the app's Qt for Android has none; the button's `text` is its name.)
AbstractButton {
    id: root

    property bool warn: false
    property bool onchainAny: false

    Layout.fillWidth: true
    focusPolicy: Qt.NoFocus
    hoverEnabled: enabled
    leftPadding: m3.space16
    rightPadding: m3.space16
    implicitHeight: Math.max(48, line.implicitHeight + m3.space8)

    background: Rectangle {
        radius: m3.radiusS
        color: root.down ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.statePressed)
            : root.hovered ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.stateHover)
            : 'transparent'
    }

    contentItem: Item {
        implicitHeight: line.implicitHeight
        opacity: root.enabled ? 1 : m3.disabledContentOpacity
        Flow {
            id: line
            width: parent.width
            anchors.verticalCenter: parent.verticalCenter
            spacing: m3.space12
            Row {
                id: limitPart
                objectName: 'amountLimitPart'
                spacing: m3.space4
                M3Icon {
                    id: bolt
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: 'bolt'
                    size: 16
                    mono: true
                    color: limitText.color
                }
                M3Text {
                    id: limitText
                    objectName: 'amountLimitText'
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.min(implicitWidth, line.width - bolt.width - limitPart.spacing)
                    role: 'bodySmall'
                    color: root.warn ? m3.error : m3.surfaceVariantOn
                    wrapMode: Text.Wrap
                    textFormat: Text.StyledText
                    text: root.text
                }
            }
            Row {
                objectName: 'amountLimitOnchain'
                visible: root.onchainAny
                spacing: m3.space4
                M3Icon {
                    anchors.verticalCenter: parent.verticalCenter
                    iconName: 'link'
                    size: 16
                    mono: true
                    color: m3.surfaceVariantOn
                }
                M3Text {
                    anchors.verticalCenter: parent.verticalCenter
                    role: 'bodySmall'
                    color: m3.surfaceVariantOn
                    text: '∞'
                }
            }
        }
    }
}
