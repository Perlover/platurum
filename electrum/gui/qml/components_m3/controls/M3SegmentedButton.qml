import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

// Material 3 segmented button (single select). model: [{ text, value }]
// currentValue is the selection shown; activated(value) is emitted on user selection only.
Rectangle {
    id: root

    property var model: []
    property var currentValue
    signal activated(var value)

    // 10 above and below the 20 high label line at 100 %; the label line grows with the text size
    implicitHeight: Math.max(40, m3.textStyle('labelLarge').line + 2 * 10)
    implicitWidth: 320
    radius: height / 2
    color: 'transparent'
    border.width: 1
    border.color: m3.outline
    clip: true

    // One size for all the labels: the scaled labelLarge, or smaller when a label with the check mark is wider than its
    // segment (8 on each side) with a large text size or a long translation; never below the 100 % size; a label still
    // too wide ends with "…". As in M3NavigationBar, the size is solved for the letters alone (a smaller size keeps
    // the role's letter spacing), with 1 px to spare.
    readonly property real _labelWidth: (width - 2) / Math.max(1, model.length) - 2 * m3.space8
        - checkMetrics.advanceWidth - m3.space8
    readonly property int labelPixelSize: {
        var full = m3.textStyle('labelLarge').size
        var spacing = m3.textStyle('labelLarge').tracking
        var size = full
        if (labelMetrics.font.pixelSize === full && _labelWidth > 0) {  // (read, so that a new size re-evaluates)
            for (var i = 0; i < model.length; i++) {
                var text = model[i].text
                var w = labelMetrics.advanceWidth(text)
                if (w <= _labelWidth)
                    continue
                var letters = w - text.length * spacing
                if (letters > 0)
                    size = Math.min(size, Math.floor(full * (_labelWidth - 1 - text.length * spacing) / letters))
            }
        }
        return Math.max(Math.min(full, m3.typeScale['labelLarge'].size), size)
    }
    FontMetrics {
        id: labelMetrics
        font.pixelSize: m3.textStyle('labelLarge').size
        font.weight: m3.textStyle('labelLarge').weight
        font.letterSpacing: m3.textStyle('labelLarge').tracking
    }
    TextMetrics {
        id: checkMetrics
        font: labelMetrics.font
        text: '✓'
    }

    Row {
        anchors.fill: parent
        anchors.margins: 1

        Repeater {
            model: root.model

            delegate: AbstractButton {
                id: segment
                required property var modelData
                required property int index
                readonly property bool selected: modelData.value === root.currentValue

                width: parent.width / Math.max(1, root.model.length)
                height: parent.height
                text: modelData.text
                // Platurum (BR-72): a swipe up or down that starts on a segment scrolls the window, it never selects
                // the segment (M3SwipeGuard: not checkable, so the segment does not toggle; Qt still emits clicked
                // after such a swipe, so onClicked checks it too)
                checkable: !swipeGuard.swiped
                checked: selected
                M3SwipeGuard {
                    id: swipeGuard
                    button: segment
                }

                onClicked: {
                    checked = Qt.binding(function() { return segment.selected })
                    if (!selected && !swipeGuard.swiped)
                        root.activated(modelData.value)
                }

                background: Item {
                    // selected fill; the outer segments follow the rounded outline. The two halves of an outer
                    // segment do not overlap (the rounded one is clipped to its half), so a translucent button
                    // (disabled, opacity) is filled evenly.
                    readonly property bool _outer: root.model.length > 1
                        && (segment.index === 0 || segment.index === root.model.length - 1)
                    // the segment at the left end: the first, or the last in the mirrored app (BR-138: Qt lays the
                    // segments out from the right, the halves drawn here follow)
                    readonly property bool _leftEnd: LayoutMirroring.enabled ? segment.index === root.model.length - 1
                        : segment.index === 0
                    Item {
                        // the rounded fill: the whole segment, or the outer half of an outer segment
                        width: parent._outer ? parent.width / 2 : parent.width
                        height: parent.height
                        x: parent._outer && !parent._leftEnd ? parent.width / 2 : 0
                        clip: parent._outer
                        Rectangle {
                            width: parent.parent.width
                            height: parent.height
                            x: parent.x > 0 ? -parent.width : 0
                            color: segment.selected ? m3.secondaryContainer : 'transparent'
                            radius: segment.index === 0 || segment.index === root.model.length - 1
                                ? height / 2 : 0
                        }
                    }
                    Rectangle {
                        // the inner half of an outer segment, square
                        visible: segment.selected && parent._outer
                        width: parent.width / 2
                        height: parent.height
                        x: parent._leftEnd ? parent.width / 2 : 0
                        color: m3.secondaryContainer
                    }
                    Rectangle {
                        anchors.fill: parent
                        visible: segment.pressed
                        color: Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.statePressed)
                    }
                    Rectangle {
                        visible: segment.index > 0
                        // the line between this segment and the one before it: at its left, or its right mirrored
                        x: LayoutMirroring.enabled ? parent.width - width : 0
                        width: 1
                        height: parent.height
                        color: m3.outline
                    }
                }

                contentItem: Item {
                    Row {
                        anchors.centerIn: parent
                        spacing: 8
                        M3Text {
                            id: checkMark
                            visible: segment.selected
                            role: 'labelLarge'
                            font.pixelSize: root.labelPixelSize
                            text: '✓'
                            color: m3.secondaryContainerOn
                        }
                        M3Text {
                            // at most the width of the segment (8 on each side), in the common size of the labels: a
                            // label still too wide ends with "…" inside its segment, not drawn over the next one
                            width: Math.min(implicitWidth, segment.width - 2 * m3.space8
                                - (checkMark.visible ? checkMark.implicitWidth + parent.spacing : 0))
                            font.pixelSize: root.labelPixelSize
                            role: 'labelLarge'
                            text: segment.modelData.text
                            elide: Text.ElideRight
                            color: segment.selected ? m3.secondaryContainerOn : m3.surfaceOn
                        }
                    }
                }
            }
        }
    }
}
