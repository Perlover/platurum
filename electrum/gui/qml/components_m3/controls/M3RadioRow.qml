import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

// List row with a radio button on the right (as the rows of M3OptionsDialog), for a choice of 2-6 options in
// place. A RadioDelegate, so it works with ButtonGroup and keeps the API of the classic ElRadioButton
// (components/controls/ElRadioButton.qml: a RadioButton whose text wraps): text, checked,
// toggled(), clicked(), ButtonGroup.group; own properties of a row (wallettype, scripttype, ...) can be added
// by the screen.
// Added: `headline` (= text), `supporting` (second line, bodyMedium), `leadingIconName` (24 dp, an icon by name); height 56 / 72;
// state layer as M3ListItem; disabled rows show their content at 0.38 opacity.
RadioDelegate {
    id: root

    property string headline
    property string supporting
    // Text.StyledText (BR-111): `supporting` is markup — a line with one amount, m3.satsMarkupLine (the whole bitcoins
    // bold), everything else escaped by its author. Default: the plain text as before
    property int supportingTextFormat: Text.PlainText
    property string leadingIconName

    readonly property string _headline: headline !== '' ? headline : text
    // Platurum (fiat-home fix1, review B3): the last press was a swipe (M3SwipeGuard below) — for a screen that acts on
    // clicked() (Qt emits it after a swipe too) and must tell a tap from a swipe
    readonly property bool swiped: swipeGuard.swiped

    // Platurum (BR-72): a swipe up or down that starts on the row scrolls, it never changes the row (M3SwipeGuard).
    // Qt still emits clicked() (and ButtonGroup.clicked) after such a swipe: read checked / checkedButton, not clicked().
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
                textFormat: root.supportingTextFormat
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
