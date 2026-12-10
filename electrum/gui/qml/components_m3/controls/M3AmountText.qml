import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

// An amount and its unit that are never cut (Platurum, BR-55: the text size goes up to 200 % times the phone's font
// size). On one line when the two fit the width given to it — the amount, `spacing`, the unit, centered on the line as
// in a RowLayout of the two texts (the same geometry as that row). When they do not:
// - `fit`: the amount's font shrinks to fit the line beside the unit, but not below the unit's size (the digits are
//   never drawn smaller than their unit) nor below preferredPixelSize;
// - then the unit goes below the amount, never larger than the digits, and the amount alone fits its line down to
//   preferredPixelSize;
// - then the digits wrap, only at a space: between two groups of digits (the point and the fraction stay with the last
//   group before them) or before the unit. An amount of one group (no separators) is fitted on one line down to
//   minimumPixelSize instead, and broken inside only when even that does not fit: never elided, never drawn outside.
// minimumPixelSize: by default the role's size at 100 % (never smaller than the app at 100 % shows it).
// preferredPixelSize (at least minimumPixelSize, by default the same): the size the digits keep while the unit can go
// below or the digits can wrap between groups instead (a page's main amount: its size at 100 %).
// stacked: the unit always below the amount (the fallback of a page's main line, whose one-line form is the page's own).
// The implicit width is the one-line width at the full size (whole px per text, as a layout sizes them). A parent gives
// it at most that (it fills a layout cell up to that width); with less, it takes the lines it needs.
// sats (Platurum, BR-31): an amount in the base unit (Config.formatSats / formatMilliSats): the whole bitcoins bold, the
// other digits regular (400 whatever the role's or fontWeight's weight), its non-breaking spaces as spaces (it wraps
// between groups); the text and every measure below are that markup (Text.StyledText). Off: the text as given (a fiat
// value, a fee rate), as before.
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
    property int preferredPixelSize: minimumPixelSize
    property bool stacked: false
    property bool sats: false

    // the unit is below the amount; the amount's digits wrap (they do not fit the width on one line)
    readonly property bool unitBelow: _hasUnit && (stacked || _wBeside + spacing + _unitWidth > width + 0.5)
    readonly property bool wraps: !_oneLine && (_wrapGroups || _wMin > _amountSpace + 0.5)
    readonly property alias amountItem: amountLabel
    readonly property alias unitItem: unitLabel

    readonly property bool _hasUnit: showUnit
    // what the amount's texts show and measure: the markup of an amount in sat / BTC, or the text as given
    readonly property var _parts: sats ? m3.satsParts(amountText, Config.baseUnit) : null
    readonly property string _shown: sats ? m3.satsMarkup(amountText, Config.baseUnit) : amountText
    readonly property int _format: sats ? Text.StyledText : Text.PlainText
    readonly property int _weight: sats ? Font.Normal : fontWeight
    readonly property int _fullSize: m3.textStyle(role).size
    // the floors of the digits (not fitted: the full size)
    readonly property int _min: fit ? Math.min(_fullSize, minimumPixelSize) : _fullSize
    readonly property int _pref: fit ? Math.min(_fullSize, Math.max(_min, preferredPixelSize)) : _fullSize
    readonly property int _besideFloor: Math.min(_fullSize, Math.max(_pref, m3.textStyle(unitRole).size))
    // one-line widths (whole px): the amount at the full size and at the floors, the unit at its size
    readonly property real _wFull: Math.ceil(fullAmount.implicitWidth)
    readonly property real _wBeside: _besideFloor === _fullSize ? _wFull : Math.ceil(besideAmount.implicitWidth)
    readonly property real _wPref: _pref === _besideFloor ? _wBeside : Math.ceil(prefAmount.implicitWidth)
    readonly property real _wMin: _min === _pref ? _wPref : Math.ceil(minAmount.implicitWidth)
    readonly property real _unitWidth: Math.ceil(fullUnit.implicitWidth)
    // the width the amount may take on its line
    readonly property real _amountSpace: _hasUnit && !unitBelow ? width - spacing - _unitWidth : width
    // on one line at a floor: beside the unit (it fits there by unitBelow), or alone at _pref
    readonly property bool _oneLine: _hasUnit && !unitBelow || _wPref <= _amountSpace + 0.5
    // its groups of digits (separated by spaces) and the longest of them: wrapped between groups at _pref when each
    // group fits the line there
    // (BR-540, check E1: an amount's «≈» glued to its first group — m3.satsGroups)
    readonly property var _groups: sats ? m3.satsGroups(amountText) : amountText.trim().split(/\s+/)
    readonly property int _longestIndex: {
        var longest = 0
        for (var i = 1; i < _groups.length; i++)
            if (_groups[i].length > _groups[longest].length)
                longest = i
        return longest
    }
    readonly property string _longestGroup: _groups[_longestIndex]
    // the longest group as drawn: the whole bitcoins (the first group) bold
    readonly property string _longestShown: !sats ? _longestGroup
        : _longestIndex === 0 && _parts.whole !== '' ? m3.signMarkup(_parts.sign) + '<b>' + _parts.whole + '</b>'
        : m3.satsMarkup(_longestGroup, '')
    readonly property bool _wrapGroups: _groups.length > 1 && Math.ceil(groupProbe.implicitWidth) <= _amountSpace + 0.5
    readonly property int _wrapSize: _wrapGroups ? _pref : _min
    readonly property bool _fitting: !wraps && _wFull > _amountSpace + 0.5
    readonly property int _fitFloor: !_oneLine ? _min : _hasUnit && !unitBelow ? _besideFloor : _pref
    readonly property int _fittedSize: _fitting && fitter.fontInfo.pixelSize > 0 ? fitter.fontInfo.pixelSize : _fullSize

    implicitWidth: _wFull + (_hasUnit ? spacing + _unitWidth : 0)
    implicitHeight: grid.implicitHeight
    Layout.fillWidth: true
    Layout.maximumWidth: implicitWidth

    GridLayout {
        id: grid
        readonly property int _hAlign: root.horizontalAlignment === Qt.AlignRight ? Qt.AlignRight
            : root.horizontalAlignment === Qt.AlignHCenter ? Qt.AlignHCenter : Qt.AlignLeft
        // Platurum (BR-138): mirrored (Arabic, Persian), Qt mirrors the grid, Layout.alignment and the label's explicit
        // alignment, but not this hand-placed x: its side swaps here
        readonly property bool _mirrored: LayoutMirroring.enabled
        readonly property int _xAlign: !_mirrored || _hAlign === Qt.AlignHCenter ? _hAlign
            : _hAlign === Qt.AlignRight ? Qt.AlignLeft : Qt.AlignRight
        // the unit beside the amount stays after the digits ("381 188 sat", BR-138): in the mirrored grid (its first
        // column on the right) the unit takes the first column and the amount the second; below, one column
        readonly property bool _swapped: _mirrored && !root.unitBelow
        width: Math.min(root.width, implicitWidth)
        x: _xAlign === Qt.AlignRight ? root.width - width : _xAlign === Qt.AlignHCenter ? (root.width - width) / 2 : 0
        columns: root.unitBelow ? 1 : 2
        columnSpacing: root.spacing
        rowSpacing: 0

        M3Text {
            id: amountLabel
            readonly property var _full: m3.textStyle(root.role)
            Layout.row: 0
            Layout.column: grid._swapped ? 1 : 0
            Layout.alignment: grid._hAlign | Qt.AlignVCenter
            // on one line at the full size: its implicit width, as in a row; fitted or wrapped: the room it has
            Layout.preferredWidth: root._fitting || root.wraps ? root._amountSpace : -1
            role: root.role
            font.weight: root._weight
            textFormat: root._format
            // fitted: the size Qt's HorizontalFit finds (fitter below), set as a fixed size — a text with fontSizeMode
            // keeps the height of its full size, an empty band between the digits and a unit below them
            font.pixelSize: root.wraps ? root._wrapSize : root._fitting ? root._fittedSize : _full.size
            // at a space: between groups of digits; inside a group only when the group alone is wider than the line
            wrapMode: root.wraps ? Text.Wrap : Text.NoWrap
            // wrapped, or fitted alone with the unit below: its line in proportion to its size (no gap above the unit)
            lineHeight: root.wraps || root._fitting && root.unitBelow ? Math.round(_full.line * font.pixelSize / _full.size)
                : _full.line
            // (on one line at the full size the label is as wide as its text: aligned as a label in a row)
            horizontalAlignment: !root._fitting && !root.wraps ? Text.AlignLeft
                : grid._hAlign === Qt.AlignRight ? Text.AlignRight
                : grid._hAlign === Qt.AlignHCenter ? Text.AlignHCenter : Text.AlignLeft
            color: root.color
            text: root._shown
        }
        M3Text {
            id: unitLabel
            visible: root._hasUnit
            Layout.row: root.unitBelow ? 1 : 0
            Layout.column: root.unitBelow || grid._swapped ? 0 : 1
            Layout.alignment: grid._hAlign | Qt.AlignVCenter
            role: root.unitRole
            // below the amount: never larger than the digits (its line in proportion)
            font.pixelSize: root.unitBelow ? Math.min(_style.size, amountLabel.fontInfo.pixelSize) : _style.size
            lineHeight: Math.round(_style.line * font.pixelSize / _style.size)
            color: root.unitColor
            text: root.unitText
        }
    }

    // not shown: the amount on one line at the full size and at the floors, its longest group at _pref, the amount
    // fitted to its line, the unit at its size (a measure is left empty when its size is one measured already)
    M3Text {
        id: fullAmount
        visible: false
        role: root.role
        font.weight: root._weight
        textFormat: root._format
        text: root._shown
    }
    M3Text {
        id: besideAmount
        visible: false
        role: root.role
        font.weight: root._weight
        textFormat: root._format
        font.pixelSize: root._besideFloor
        text: root._besideFloor !== root._fullSize ? root._shown : ''
    }
    M3Text {
        id: prefAmount
        visible: false
        role: root.role
        font.weight: root._weight
        textFormat: root._format
        font.pixelSize: root._pref
        text: root._pref !== root._besideFloor ? root._shown : ''
    }
    M3Text {
        id: minAmount
        visible: false
        role: root.role
        font.weight: root._weight
        textFormat: root._format
        font.pixelSize: root._min
        text: root._min !== root._pref ? root._shown : ''
    }
    M3Text {
        id: groupProbe
        visible: false
        role: root.role
        font.weight: root._weight
        textFormat: root._format
        font.pixelSize: root._pref
        text: root._groups.length > 1 ? root._longestShown : ''
    }
    M3Text {
        id: fitter
        visible: false
        width: root._amountSpace
        role: root.role
        font.weight: root._weight
        textFormat: root._format
        fontSizeMode: Text.HorizontalFit
        minimumPixelSize: root._fitFloor
        text: root._fitting ? root._shown : ''
    }
    M3Text {
        id: fullUnit
        visible: false
        role: root.unitRole
        text: root.unitText
    }
    // fontFamily, when given, for the amount and its measures (else they keep the family of M3Text)
    Binding { target: amountLabel; property: 'font.family'; value: root.fontFamily; when: root.fontFamily !== '' }
    Binding { target: fullAmount; property: 'font.family'; value: root.fontFamily; when: root.fontFamily !== '' }
    Binding { target: besideAmount; property: 'font.family'; value: root.fontFamily; when: root.fontFamily !== '' }
    Binding { target: prefAmount; property: 'font.family'; value: root.fontFamily; when: root.fontFamily !== '' }
    Binding { target: minAmount; property: 'font.family'; value: root.fontFamily; when: root.fontFamily !== '' }
    Binding { target: groupProbe; property: 'font.family'; value: root.fontFamily; when: root.fontFamily !== '' }
    Binding { target: fitter; property: 'font.family'; value: root.fontFamily; when: root.fontFamily !== '' }
}
