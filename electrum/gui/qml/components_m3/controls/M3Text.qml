import QtQuick
import QtQuick.Controls

// Label with a role of the Material 3 type scale (see M3Theme.typeScale)
Label {
    id: root

    property string role: 'bodyMedium'
    readonly property var _style: m3.textStyle(role)

    color: m3.surfaceOn
    font.pixelSize: _style.size
    font.weight: _style.weight
    font.letterSpacing: _style.tracking
    lineHeightMode: Text.FixedHeight
    lineHeight: _style.line
    verticalAlignment: Text.AlignVCenter
    textFormat: Text.PlainText
    // Platurum (BR-138): in the mirrored app (Arabic, Persian) a text starts at the layout's start, the right, whatever
    // its own direction (a Latin word, an amount): an explicit AlignLeft, which Qt mirrors; otherwise the implicit
    // alignment as before (undefined resets it: the side of the text's own direction)
    horizontalAlignment: LayoutMirroring.enabled ? Text.AlignLeft : undefined
}
