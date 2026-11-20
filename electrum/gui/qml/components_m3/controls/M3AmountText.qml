import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

// An amount and its unit that are never cut (Platurum, BR-55: the text size goes up to 200 % times the phone's font
// size). On one line when the two fit the width given to it — the amount, `spacing`, the unit, centered on the line as
// in a RowLayout of the two texts (the same geometry as that row); when they do not, the unit goes below the amount, and
// an amount wider than the whole width wraps anywhere: its digits are never elided and never drawn outside the width.
// `fit`: before the unit goes below, the amount's font shrinks to fit the line, down to minimumPixelSize (by default
// the role's size at 100 %, so never smaller than the app at 100 % shows it).
// The implicit width is the one-line width at the full size (whole px per text, as a layout sizes them). A parent gives
// it at most that (it fills a layout cell up to that width); with less, it takes the lines it needs.
Item {
    id: root

    property string amountText
    property string unitText: Config.baseUnit
    property bool showUnit: unitText !== ''  // (an empty unit shown still takes `spacing`, as an empty label in a row)
    property string role: 'bodyLarge'
    property string unitRole: role
    property string fontFamily: ''          // '' = the family of M3Text
    property int fontWeight: m3.textStyle(role).weight
    property color color: m3.surfaceOn
    property color unitColor: m3.surfaceVariantOn
    property real spacing: m3.space4
    property int horizontalAlignment: Qt.AlignLeft
    property bool fit: false
    property int minimumPixelSize: Math.min(m3.textStyle(role).size, role in m3.typeScale
        ? m3.typeScale[role].size : m3.textStyle(role).size)

    // the unit is below the amount; the amount's digits wrap (they do not fit the width even at minimumPixelSize)
    readonly property bool unitBelow: _hasUnit && Math.ceil(_amountMin) + spacing + _unitWidth > width + 0.5
    readonly property bool wraps: Math.ceil(_amountMin) > _amountSpace + 0.5
    readonly property alias amountItem: amountLabel
    readonly property alias unitItem: unitLabel

    readonly property bool _hasUnit: showUnit
    readonly property real _unitWidth: Math.ceil(unitLabel.implicitWidth)
    readonly property real _amountFull: fullAmount.implicitWidth
    readonly property real _amountMin: fit ? Math.min(_amountFull, minAmount.implicitWidth) : _amountFull
    // the width the amount may take on its line
    readonly property real _amountSpace: _hasUnit && !unitBelow ? width - spacing - _unitWidth : width
    readonly property bool _fitting: fit && !wraps && Math.ceil(_amountFull) > _amountSpace + 0.5

    implicitWidth: Math.ceil(_amountFull) + (_hasUnit ? spacing + _unitWidth : 0)
    implicitHeight: grid.implicitHeight
    Layout.fillWidth: true
    Layout.maximumWidth: implicitWidth

    GridLayout {
        id: grid
        readonly property int _hAlign: root.horizontalAlignment === Qt.AlignRight ? Qt.AlignRight
            : root.horizontalAlignment === Qt.AlignHCenter ? Qt.AlignHCenter : Qt.AlignLeft
        width: Math.min(root.width, implicitWidth)
        x: _hAlign === Qt.AlignRight ? root.width - width : _hAlign === Qt.AlignHCenter ? (root.width - width) / 2 : 0
        columns: root.unitBelow ? 1 : 2
        columnSpacing: root.spacing
        rowSpacing: 0

        M3Text {
            id: amountLabel
            readonly property var _full: m3.textStyle(root.role)
            Layout.alignment: grid._hAlign | Qt.AlignVCenter
            // on one line at the full size: its implicit width, as in a row; fitted or wrapped: the room it has
            Layout.preferredWidth: root._fitting || root.wraps ? root._amountSpace : -1
            role: root.role
            font.weight: root.fontWeight
            font.pixelSize: root.wraps && root.fit ? root.minimumPixelSize : _full.size
            fontSizeMode: root._fitting ? Text.HorizontalFit : Text.FixedSize
            minimumPixelSize: root.minimumPixelSize
            wrapMode: root.wraps ? Text.WrapAnywhere : Text.NoWrap
            lineHeight: root.wraps ? Math.round(_full.line * font.pixelSize / _full.size) : _full.line
            // (on one line at the full size the label is as wide as its text: aligned as a label in a row)
            horizontalAlignment: !root._fitting && !root.wraps ? Text.AlignLeft
                : grid._hAlign === Qt.AlignRight ? Text.AlignRight
                : grid._hAlign === Qt.AlignHCenter ? Text.AlignHCenter : Text.AlignLeft
            color: root.color
            text: root.amountText
        }
        M3Text {
            id: unitLabel
            visible: root._hasUnit
            Layout.alignment: grid._hAlign | Qt.AlignVCenter
            role: root.unitRole
            color: root.unitColor
            text: root.unitText
        }
    }

    // the amount's width on one line at the full size and at minimumPixelSize (not shown)
    M3Text {
        id: fullAmount
        visible: false
        role: root.role
        font.weight: root.fontWeight
        text: root.amountText
    }
    M3Text {
        id: minAmount
        visible: false
        role: root.role
        font.weight: root.fontWeight
        font.pixelSize: root.minimumPixelSize
        text: root.amountText
    }
    // fontFamily, when given, for the amount and the two measures (else they keep the family of M3Text)
    Binding { target: amountLabel; property: 'font.family'; value: root.fontFamily; when: root.fontFamily !== '' }
    Binding { target: fullAmount; property: 'font.family'; value: root.fontFamily; when: root.fontFamily !== '' }
    Binding { target: minAmount; property: 'font.family'; value: root.fontFamily; when: root.fontFamily !== '' }
}
