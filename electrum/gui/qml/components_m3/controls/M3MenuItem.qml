import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

// An item of M3Menu with an icon asked by name (`iconName`). The Material MenuItem shows its icon through Qt's own
// label; here the content is M3IconLabel (M3Icon + text, laid out the same way: 24 dp icon, text at the start).
// The icon stands on the neutral ground of the menu: two colours where it has a two-colour drawing; a disabled
// item shows it in one colour, the hint colour of its text, as before. As in the Material MenuItem, the label keeps
// room for the check mark of a checkable item (at its start) and for the arrow of a sub-menu (at its end).
MenuItem {
    id: root

    property string iconName

    contentItem: M3IconLabel {
        readonly property real arrowPadding: root.subMenu && root.arrow ? root.arrow.width + root.spacing : 0
        readonly property real indicatorPadding: root.checkable && root.indicator ? root.indicator.width + root.spacing : 0
        leftPadding: !root.mirrored ? indicatorPadding : arrowPadding
        rightPadding: root.mirrored ? indicatorPadding : arrowPadding

        spacing: root.spacing
        mirrored: root.mirrored
        display: root.display
        alignLeft: true
        iconName: root.iconName
        iconSize: 24
        text: root.text
        font: root.font
        color: root.enabled ? root.Material.foreground : root.Material.hintTextColor
    }
}
