import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

// List row with a checkbox on the right (the same row as M3RadioRow), for an option that is confirmed rather
// than switched (a switch is M3SwitchRow). A CheckDelegate, so it keeps the API of the classic ElCheckBox
// (components/controls/ElCheckBox.qml: a CheckBox whose text wraps): text, checked, checkState,
// tristate, toggled(), clicked(); a tap anywhere on the row toggles it, as a tap on the classic checkbox.
// Added: `headline` (= text), `supporting` (second line, bodyMedium), `leadingIconName` (24 dp, an icon by name); height 56 / 72;
// state layer as M3ListItem; disabled rows show their content at 0.38 opacity.
CheckDelegate {
    id: root

    property string headline
    property string supporting
    property string leadingIconName

    readonly property string _headline: headline !== '' ? headline : text

    // Platurum (BR-72): a swipe up or down that starts on the row scrolls, it never changes the row (M3SwipeGuard).
    // Qt still emits clicked() after such a swipe: read toggled() / checked, not clicked(). A tristate row, or one
    // with its own nextCheckState, is NOT guarded: Qt's CheckDelegate changes its checkState whatever `checkable` says.
    checkable: !swipeGuard.swiped
    M3SwipeGuard {
        id: swipeGuard
        button: root
    }

    text: headline
    Layout.fillWidth: true
    implicitHeight: Math.max(supporting === '' ? 56 : 72, layout.implicitHeight + 2 * 8)
    leftPadding: m3.space16
    rightPadding: m3.space16
    topPadding: 8
    bottomPadding: 8
    font.pixelSize: m3.textStyle('bodyLarge').size

    background: Rectangle {
        color: root.down
            ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.statePressed)
            : root.hovered || root.visualFocus
                ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.stateHover)
                : 'transparent'
    }

    contentItem: RowLayout {
        id: layout
        spacing: m3.space16
        opacity: root.enabled ? 1 : m3.disabledContentOpacity

        M3Icon {
            visible: root.leadingIconName !== ''
            Layout.alignment: Qt.AlignVCenter
            iconName: root.leadingIconName
            color: m3.surfaceVariantOn
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: 0

            M3Text {
                Layout.fillWidth: true
                role: 'bodyLarge'
                text: root._headline
                wrapMode: Text.Wrap
                lineHeightMode: Text.ProportionalHeight
                lineHeight: 1.0
            }
            M3Text {
                Layout.fillWidth: true
                visible: root.supporting !== ''
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                lineHeightMode: Text.ProportionalHeight
                lineHeight: 1.0
                text: root.supporting
            }
        }

        // room for the indicator, which the style draws at the right edge
        Item {
            Layout.preferredWidth: root.indicator ? root.indicator.width + root.spacing : 0
            Layout.preferredHeight: 1
        }
    }
}
