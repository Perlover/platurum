import QtQuick

// Platurum (BR-256): the small Material 3 badge, a dot that marks something new (design whats-new v2 4.8): a circle in
// the role m3.badge; 6 dp on an icon (icons do not grow with the text size); in a list row (after the headline) 6 dp at
// the text size 100 % and 8 dp when the text is larger (inRow). It says nothing to TalkBack: the Android build of Qt
// has no accessibility (controls/M3TextField.qml).
Rectangle {
    id: badge
    property bool inRow: false
    // Platurum (BR-729): the badge stands by itself after the last letter of its parent, an M3Text, where M3ListItem puts
    // its own (4 dp after the last line, its top at the top of the capitals, mirrored for a text laid out from the right).
    // The text keeps its width, so neither its lines nor its height change when the dot comes or goes: past a full last
    // line the dot needs 12 dp free beside the text (a card's padding, the gap before a row's trailing item)
    property bool afterText: false
    readonly property int size: inRow && m3.textScale > 1 ? 8 : 6
    objectName: 'm3Badge'
    width: size
    height: size
    radius: size / 2
    color: m3.badge

    Loader {
        active: badge.afterText && badge.visible
        sourceComponent: Item {
            readonly property Text label: badge.parent
            // (as M3ListItem: the effective alignment read alone may still hold its value from before the mirroring)
            readonly property bool rtl: label.LayoutMirroring.enabled || label.effectiveHorizontalAlignment === Text.AlignRight
            readonly property real lastLineWidth: Math.min(label.lineCount > 1 ? probe.lastLineWidth : label.contentWidth,
                                                           label.width)

            Binding {
                target: badge
                property: 'x'
                value: rtl ? label.width - lastLineWidth - 4 - badge.width : lastLineWidth + 4
            }
            Binding {
                target: badge
                property: 'y'
                value: label.baselineOffset + (label.lineHeight - metrics.height) / 2
                       + Math.max(0, label.lineCount - 1) * label.lineHeight + metrics.tightBoundingRect('H').y
            }
            FontMetrics {
                id: metrics
                font: label.font
            }
            // the label laid out once more for the width of its last line (a Text whose lineLaidOut is connected is not
            // elided by Qt, so never the label itself)
            Text {
                id: probe
                visible: false
                width: label.width
                font: label.font
                wrapMode: label.wrapMode
                textFormat: Text.PlainText
                text: label.text
                property real lastLineWidth: 0
                onLineLaidOut: (line) => {
                    if (line.isLast)
                        lastLineWidth = line.implicitWidth
                }
            }
        }
    }
}
