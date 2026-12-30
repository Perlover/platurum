import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

// Material 3 navigation at the side of a wide window (a computer): a rail, the word under the icon, or `expanded`, a panel
// with the word beside it. model: as M3NavigationBar ([{ iconName, text, badge }]), and `atBottom: true` for the entries
// that stand at the lower end; bind currentIndex, handle activated(index) (sent for the current one, too).
Rectangle {
    id: root

    property var model: []
    property int currentIndex: 0
    property bool expanded: false
    signal activated(int index)

    implicitWidth: expanded ? 240 : 80
    color: m3.surfaceContainer

    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.accent: m3.primary
    Material.foreground: m3.surfaceOn

    // The words of a rail: 4 free on each side, at most two lines, all in one size: that of the role, or the largest smaller
    // one at which every word fits, down to labelMinPixelSize; a word too long for that goes on in the second line, and what
    // two lines do not hold ends with «...» and is told by the tooltip. The letters get smaller with the size, the letter spacing does not (as in M3NavigationBar)
    readonly property int labelMinPixelSize: 11
    readonly property real _labelWidth: width - 2 * m3.space4
    readonly property int labelPixelSize: {
        var full = m3.textStyle('labelMedium').size
        if (root.expanded || labelMetrics.font.pixelSize !== full)  // (read, so that a new size evaluates this again)
            return full
        for (var size = full; size > root.labelMinPixelSize; size--)
            if (root.model.every(function(entry) { return root._linesAt(entry.text, size / full) <= 2 }))
                return size
        return Math.min(full, root.labelMinPixelSize)
    }
    // the lines `text` takes when its letters are `part` of the full size; 99: a word of it is wider than a line
    function _linesAt(text, part) {
        var spacing = m3.textStyle('labelMedium').tracking
        var widthOf = function(t) {
            return (labelMetrics.advanceWidth(t) - t.length * spacing) * part + t.length * spacing + 1
        }
        var lines = 1
        var line = ''
        var words = text.split(' ')
        for (var i = 0; i < words.length; i++) {
            if (widthOf(words[i]) > root._labelWidth)
                return 99
            var longer = line === '' ? words[i] : line + ' ' + words[i]
            if (widthOf(longer) > root._labelWidth) {
                lines++
                longer = words[i]
            }
            line = longer
        }
        return lines
    }
    FontMetrics {
        id: labelMetrics
        font.pixelSize: m3.textStyle('labelMedium').size
        font.weight: Font.Bold
        font.letterSpacing: m3.textStyle('labelMedium').tracking
    }

    component Entry: AbstractButton {
        id: item
        property var entry
        property bool selected: false

        width: root.width
        height: implicitHeight
        text: entry.text
        hoverEnabled: true

        // Enter, and the frame of the focus: as M3Button
        Keys.onReturnPressed: (event) => { if (m3.keyActivates(event)) item.click() }
        Keys.onEnterPressed: (event) => { if (m3.keyActivates(event)) item.click() }
        readonly property bool _framed: activeFocus && focusReason !== Qt.MouseFocusReason

        implicitHeight: root.expanded ? Math.max(56, label.height + 2 * m3.space8)
            : Math.max(64, 32 + label.height + 3 * m3.space4)  // the pill, the word, 4 around them
        background: null
        contentItem: Item {
            Rectangle {
                id: pill
                x: root.expanded ? m3.space12 : (parent.width - width) / 2
                y: root.expanded ? 0 : m3.space4
                width: root.expanded ? parent.width - 2 * m3.space12 : 56
                height: root.expanded ? parent.height : 32
                radius: Math.min(28, height / 2)
                readonly property color _layer: item.selected ? m3.secondaryContainerOn : m3.surfaceOn
                readonly property real _alpha: item.down ? m3.statePressed : item.hovered ? m3.stateHover : 0
                color: item.selected ? m3.stateLayer(m3.secondaryContainer, _layer, _alpha)
                    : Qt.rgba(_layer.r, _layer.g, _layer.b, _alpha)
            }
            Rectangle {
                objectName: 'focusFrame'
                visible: item._framed
                anchors.fill: pill
                radius: pill.radius
                color: 'transparent'
                border.width: 2
                border.color: m3.primary
            }
            M3Icon {
                id: icon
                // (a mirrored app has the icon at the right end of the panel)
                readonly property real _start: pill.x + m3.space16
                x: !root.expanded ? (parent.width - width) / 2 : m3.rtl ? parent.width - _start - width : _start
                y: pill.y + (pill.height - height) / 2
                iconName: item.entry.iconName
                color: item.selected ? m3.secondaryContainerOn : m3.surfaceVariantOn
                mono: false  // in two colours on the pill and beside it, as in M3NavigationBar
                M3Badge {
                    visible: item.entry.badge === true
                    anchors.right: parent.right
                    anchors.rightMargin: -2
                    anchors.top: parent.top
                    anchors.topMargin: -2
                }
            }
            M3Text {
                id: label
                objectName: 'navigationLabel'
                readonly property real _start: m3.space12 + m3.space16 + 24 + m3.space12
                x: !root.expanded ? (parent.width - width) / 2
                    : m3.rtl ? parent.width - _start - width : _start
                y: root.expanded ? (parent.height - height) / 2 : pill.y + pill.height + m3.space4
                width: root.expanded ? parent.width - _start - m3.space12 - m3.space8 : root._labelWidth
                role: root.expanded ? 'labelLarge' : 'labelMedium'
                font.pixelSize: root.expanded ? _style.size : root.labelPixelSize
                font.weight: item.selected ? Font.Bold : Font.Medium
                lineHeightMode: Text.ProportionalHeight
                lineHeight: 1.0
                horizontalAlignment: root.expanded ? (LayoutMirroring.enabled ? Text.AlignLeft : undefined) : Text.AlignHCenter
                wrapMode: Text.Wrap
                maximumLineCount: 2
                elide: Text.ElideRight
                text: item.entry.text
                color: item.selected ? m3.surfaceOn : m3.surfaceVariantOn
            }
        }

        ToolTip {
            id: tip
            visible: item.hovered && label.truncated
            delay: 500
            text: item.text
            x: m3.rtl ? -width - m3.space4 : item.width + m3.space4
            y: (item.height - height) / 2
            padding: m3.space8
            contentItem: M3Text {
                role: 'bodySmall'
                color: m3.inverseSurfaceOn
                text: tip.text
            }
            background: Rectangle {
                radius: m3.radiusXS
                color: m3.inverseSurface
            }
        }
    }

    component Entries: Column {
        id: entries
        property bool atBottom: false
        width: root.width
        spacing: m3.space4
        Repeater {
            model: root.model
            delegate: Entry {
                required property var modelData
                required property int index
                visible: (modelData.atBottom === true) === entries.atBottom
                entry: modelData
                selected: index === root.currentIndex
                onClicked: root.activated(index)
            }
        }
    }

    Entries {
        y: m3.space8
    }
    Entries {
        atBottom: true
        anchors.bottom: parent.bottom
        anchors.bottomMargin: m3.space8
    }
}
