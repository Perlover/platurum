import QtQuick
import QtQuick.Controls

// An icon (asked by name, M3Icon) beside a text: the content of M3Button and M3MenuItem.
// Qt's own label of a button (IconLabel) shows one picture in one colour and scales a PNG down to the size of the
// icon in dp when it loads it; M3Icon does neither, so those controls cannot use IconLabel. This item lays the
// icon and the text out with the arithmetic of IconLabel (icon, `spacing`, text; the pair centred in the item, or at
// its start with `alignLeft`; sizes capped by the item; the icon placed on whole pixels, the text where the
// arithmetic puts it), so a button looks as it did with IconLabel. `leftPadding` and `rightPadding` are IconLabel's:
// room kept free beside the pair (a menu item keeps it for its check mark and for the arrow of a sub-menu).
// `wrapLabel` (BR-795; M3Button): a text wider than its room goes on in a second line, then elides; the implicit width stays
// the one of the text in one line. A text that fits, or has a word wider than the room, is laid out as without it.
// The text is plain, never markup: Qt's label guesses (Text.AutoText), and one with an <img> crashes the app (Qt 6.10.2).
// Not implemented, and used by no place: `display: AbstractButton.TextUnderIcon` (the text stays beside the icon)
// and the underline of a mnemonic (`&x`: the '&' is taken out of the text, the letter is not underlined).
Item {
    id: root

    property string iconName
    property int iconSize: 24
    property color iconColor: color
    property bool mono: false
    property string text
    property font font
    property color color
    property real spacing: 0
    property bool mirrored: false
    property int display: AbstractButton.TextBesideIcon
    property bool alignLeft: false
    property bool wrapLabel: false
    property real leftPadding: 0
    property real rightPadding: 0

    readonly property bool _hasIcon: icon.form !== '' && display !== AbstractButton.TextOnly
    readonly property bool _hasText: text !== '' && display !== AbstractButton.IconOnly
    // the width of the text, read always (BR-565): a Text hidden from the start whose implicit width nobody reads keeps
    // it 0, so a label shown later (a switch from IconOnly) would get no room
    readonly property real _labelWidth: label.implicitWidth
    readonly property real _room: width - leftPadding - rightPadding
    readonly property real _iconWidth: _hasIcon ? Math.min(icon.implicitWidth, _room) : 0
    readonly property real _iconHeight: _hasIcon ? Math.min(icon.implicitHeight, height) : 0
    readonly property real _gap: _hasIcon && _hasText ? spacing : 0
    readonly property real _textWidth: _hasText ? Math.min(_labelWidth, _room - _iconWidth - _gap) : 0
    readonly property bool _tooWide: wrapLabel && _textWidth > 0 && _textWidth < _labelWidth
    readonly property bool _wraps: _tooWide && words.item !== null && words.item.contentWidth <= _textWidth
    readonly property real _textHeight: _hasText ? Math.min(label.implicitHeight, height) : 0
    readonly property real _pairWidth: _iconWidth + _gap + _textWidth
    readonly property real _pairHeight: Math.max(_iconHeight, _textHeight)
    readonly property real _pairX: leftPadding
        + (alignLeft ? (mirrored ? _room - _pairWidth : 0) : _room / 2 - _pairWidth / 2)
    readonly property real _pairY: height / 2 - _pairHeight / 2

    implicitWidth: (_hasIcon ? icon.implicitWidth : 0) + (_hasText ? _labelWidth : 0) + _gap
        + leftPadding + rightPadding
    implicitHeight: Math.max(_hasIcon ? icon.implicitHeight : 0, _hasText ? label.implicitHeight : 0)

    M3Icon {
        id: icon
        visible: root._hasIcon
        // (IconLabel rounds the place of its icon, and only of its icon)
        x: Math.round(root._pairX + (root.mirrored ? root._pairWidth - root._iconWidth : 0))
        y: Math.round(root._pairY + root._pairHeight / 2 - root._iconHeight / 2)
        iconName: root.iconName
        size: root.iconSize
        color: root.iconColor
        mono: root.mono
    }

    // the same text broken between its words only: wider than its room when one word is
    Loader {
        id: words
        active: root._tooWide
        visible: false
        sourceComponent: Text {
            width: root._textWidth
            text: label.text
            font: root.font
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText  // as `label`, which it measures
        }
    }

    Text {
        id: label
        visible: root._hasText
        x: root._pairX + (root.mirrored ? 0 : root._pairWidth - root._textWidth)
        y: root._pairY + root._pairHeight / 2 - root._textHeight / 2
        width: root._textWidth
        // (while it wraps: its own height — the height of an eliding text decides how many lines it has: a binding loop)
        height: root._wraps ? undefined : root._textHeight
        // as IconLabel: a single '&' marks a mnemonic and is not shown, '&&' is an ampersand
        text: root.text.replace(/&(&?)/g, '$1')
        textFormat: Text.PlainText
        font: root.font
        color: root.color
        elide: Text.ElideRight
        wrapMode: root._wraps ? Text.WordWrap : Text.NoWrap
        maximumLineCount: root._wraps ? 2 : undefined
        verticalAlignment: Text.AlignVCenter
        horizontalAlignment: root.alignLeft ? Text.AlignLeft : Text.AlignHCenter
    }
}
