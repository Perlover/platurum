import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

// Material 3 navigation bar. model: [{ iconName: a name of the icon set, text: string, badge: bool (optional, BR-256: a
// red dot on the icon) }]; bind currentIndex, handle activated(index)
// The Android navigation bar strip below is drawn by main.qml (navigationBarBackgroundColor of the page).
Rectangle {
    id: root

    property var model: []
    property int currentIndex: 0
    signal activated(int index)

    implicitHeight: m3.navigationBarHeight
    color: m3.surfaceContainer

    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.accent: m3.primary
    Material.foreground: m3.surfaceOn

    // One size for all the labels: the scaled labelMedium, or smaller when a label (in bold, as when selected) is wider
    // than its item (4 on each side) with a large text size or a long translation; never below the 100 % size; a label
    // still too wide gets its own size (BR-496, below). A smaller size makes the letters smaller, not the letter spacing
    // (the label keeps the role's spacing), so the size is solved for the letters alone, with 1 px to spare.
    // Platurum (BR-496): a label still too wide at that common size (a long word of a language: Armenian at 360 dp)
    // gets a smaller size of its own, solved the same way, down to labelMinPixelSize; the other labels keep the common
    // size. Only below that floor does a label end with "…".
    readonly property int labelMinPixelSize: 7
    readonly property real _labelWidth: width / Math.max(1, model.length) - 2 * m3.space4
    // { common: the size of every label that fits at it, sizes: the size of each label of the model }
    readonly property var _labelSizes: {
        var full = m3.textStyle('labelMedium').size
        var spacing = m3.textStyle('labelMedium').tracking
        var size = full
        var needed = []  // per label: the largest whole size at which it fits (full when it fits at full)
        var measured = labelMetrics.font.pixelSize === full && _labelWidth > 0  // (read, so that a new size re-evaluates)
        for (var i = 0; i < model.length; i++) {
            var text = model[i].text
            var w = measured ? labelMetrics.advanceWidth(text) : 0
            var letters = w - text.length * spacing
            if (w <= _labelWidth || letters <= 0) {
                needed.push({ fit: full, letters: letters, spacing: text.length * spacing })
                continue
            }
            var fit = Math.floor(full * (_labelWidth - 1 - text.length * spacing) / letters)
            needed.push({ fit: fit, letters: letters, spacing: text.length * spacing })
            size = Math.min(size, fit)
        }
        var common = Math.max(Math.min(full, m3.typeScale['labelMedium'].size), size)
        var sizes = []
        for (var j = 0; j < needed.length; j++) {
            var n = needed[j]
            // fits at the common size (its letters scale with the size, the letter spacing does not)
            if (n.fit >= common || n.letters * common / full + n.spacing <= _labelWidth)
                sizes.push(common)
            else
                sizes.push(Math.max(root.labelMinPixelSize, n.fit))
        }
        return { common: common, sizes: sizes }
    }
    readonly property int labelPixelSize: _labelSizes.common
    FontMetrics {
        id: labelMetrics
        font.pixelSize: m3.textStyle('labelMedium').size
        font.weight: Font.Bold
        font.letterSpacing: m3.textStyle('labelMedium').tracking
    }

    Row {
        anchors.fill: parent

        Repeater {
            model: root.model

            delegate: AbstractButton {
                id: item
                required property var modelData
                required property int index
                readonly property bool selected: index === root.currentIndex

                width: root.width / Math.max(1, root.model.length)
                height: root.height
                text: modelData.text

                // currentIndex is owned by the page (bound there); only report the choice
                onClicked: root.activated(index)

                contentItem: Item {
                    Column {
                        anchors.centerIn: parent
                        spacing: 4

                        Rectangle {
                            id: pill
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: 64
                            height: 32
                            radius: 16
                            color: item.selected
                                ? (item.pressed
                                    ? m3.stateLayer(m3.secondaryContainer, m3.secondaryContainerOn, m3.statePressed)
                                    : m3.secondaryContainer)
                                : (item.pressed
                                    ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.statePressed)
                                    : 'transparent')

                            M3Icon {
                                id: icon
                                anchors.centerIn: parent
                                // all four items in two colours, selected or not (where the icon has a two-colour
                                // drawing): the selected one is told by the pill and the bold label. `color` is
                                // the one colour of an old drawing. The other decision, an unselected item in one
                                // grey colour, is this one line: mono: !item.selected
                                iconName: item.modelData.iconName
                                color: item.selected ? m3.secondaryContainerOn : m3.surfaceVariantOn
                            }

                            // Platurum (BR-256): the item's badge (model field `badge`, true: a dot), 6 dp at the
                            // top right of the 24 dp icon: its right edge 2 dp right of the icon, its top 2 dp above
                            M3Badge {
                                visible: item.modelData.badge === true
                                anchors.right: icon.right
                                anchors.rightMargin: -2
                                anchors.top: icon.top
                                anchors.topMargin: -2
                            }
                        }

                        M3Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            // as wide as its text (centered as before the text size), at most the item's width (4 on
                            // each side), in the common size of the labels (BR-496: or its own smaller one)
                            objectName: 'navigationLabel'
                            width: Math.min(implicitWidth, item.width - 2 * m3.space4)
                            font.pixelSize: root._labelSizes.sizes[item.index] !== undefined
                                ? root._labelSizes.sizes[item.index] : root.labelPixelSize
                            elide: Text.ElideRight
                            horizontalAlignment: Text.AlignHCenter
                            role: 'labelMedium'
                            text: item.modelData.text
                            font.weight: item.selected ? Font.Bold : Font.Medium
                            color: item.selected ? m3.surfaceOn : m3.surfaceVariantOn
                        }
                    }
                }
                background: Item {}
            }
        }
    }
}
