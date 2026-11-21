import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

// The choice of the icon theme (Settings -> Appearance -> "Icon theme"): a single choice dialog whose rows show what
// they offer. A row of `model`:
//   { value, text, iconSet }     a theme: its name and, under the name, the icons of `previewIconNames` drawn from
//                                the icon set `iconSet`, in two colours, whatever the current theme is;
//   { value, text, supporting }  a choice without drawings: its name and a supporting line.
// selected(value) on the user's choice, then the dialog closes (as M3OptionsDialog); Cancel closes without a choice.
// Nothing in a row is cut: a name and a supporting line wrap, the icons go on to a next line where one line is too
// narrow for them (it is not at 360 dp), and the list scrolls when the rows are higher than the room the dialog has
// between its headline and its button on the screen.
M3Dialog {
    id: dialog

    property var model: []
    property var currentValue
    // the icons that show a theme: the four tabs of the navigation bar, Receive, Send and Lightning
    // (a property that carries icon names ends in IconName or IconNames: the scanner of the icon cells reads them)
    property var previewIconNames: ['account_balance_wallet', 'hub', 'history', 'settings', 'south_west',
                                    'north_east', 'bolt']
    signal selected(var value)

    leftPadding: 0
    rightPadding: 0
    topPadding: m3.space16
    bottomPadding: 0

    // the height the list may take: what the screen leaves beside the dialog's margins, headline and button (large
    // text makes the headline several lines high); at least a part of a row stays in view
    readonly property real _room: (parent ? parent.height : 640) - 2 * m3.space24 - topPadding - bottomPadding
        - (header ? header.implicitHeight : 0) - (footer ? footer.implicitHeight : 0)

    contentItem: Flickable {
        id: list
        clip: true
        implicitHeight: Math.max(Math.min(contentHeight, dialog._room), Math.min(contentHeight, 96))
        contentHeight: rows.implicitHeight
        boundsBehavior: Flickable.StopAtBounds
        interactive: height < contentHeight
        ScrollIndicator.vertical: ScrollIndicator {}

        Column {
            id: rows
            width: list.width

            Repeater {
                model: dialog.model

                RadioDelegate {
                    id: option
                    required property var modelData
                    readonly property string iconSet: modelData.iconSet !== undefined ? modelData.iconSet : ''
                    readonly property string supporting: modelData.supporting !== undefined ? modelData.supporting : ''

                    width: rows.width
                    implicitHeight: Math.max(56, content.implicitHeight + topPadding + bottomPadding)
                    leftPadding: m3.space24
                    rightPadding: m3.space24
                    topPadding: m3.space12
                    bottomPadding: m3.space12
                    text: modelData.text
                    checked: modelData.value === dialog.currentValue
                    font.pixelSize: m3.textStyle('bodyLarge').size
                    // Platurum (BR-72): a swipe up or down that starts on a row scrolls the list, it never chooses the
                    // row nor closes the dialog (M3SwipeGuard, as the rows of M3OptionsDialog)
                    checkable: !swipeGuard.swiped
                    M3SwipeGuard {
                        id: swipeGuard
                        button: option
                    }
                    onClicked: {
                        if (swipeGuard.swiped)
                            return
                        dialog.selected(modelData.value)
                        dialog.doAccept()
                    }

                    background: Rectangle {
                        color: option.down
                            ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.statePressed)
                            : option.hovered || option.visualFocus
                                ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.stateHover)
                                : 'transparent'
                    }

                    contentItem: RowLayout {
                        id: content
                        spacing: m3.space16

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.alignment: Qt.AlignVCenter
                            spacing: m3.space8

                            M3Text {
                                Layout.fillWidth: true
                                role: 'bodyLarge'
                                wrapMode: Text.Wrap
                                lineHeightMode: Text.ProportionalHeight
                                lineHeight: 1.0
                                text: option.modelData.text
                            }
                            // the theme in its own drawings: icons of 24 dp on the neutral ground of the dialog, so
                            // each shows its two colours; 8 apart (seven take 216 of the 220 dp a row has at 360 dp)
                            Flow {
                                visible: option.iconSet !== ''
                                Layout.fillWidth: true
                                spacing: m3.space8
                                Repeater {
                                    model: option.iconSet !== '' ? dialog.previewIconNames : []
                                    M3Icon {
                                        required property string modelData
                                        iconName: modelData
                                        iconSet: option.iconSet
                                    }
                                }
                            }
                            M3Text {
                                visible: option.supporting !== ''
                                Layout.fillWidth: true
                                role: 'bodyMedium'
                                color: m3.surfaceVariantOn
                                wrapMode: Text.Wrap
                                lineHeightMode: Text.ProportionalHeight
                                lineHeight: 1.0
                                text: option.supporting
                            }
                        }

                        // room for the indicator, which the style draws at the end of the row
                        Item {
                            Layout.preferredWidth: option.indicator ? option.indicator.width : 0
                            Layout.preferredHeight: 1
                        }
                    }
                }
            }
        }
    }

    // the dialog opens with its current choice in view (large text: the rows may be higher than the list)
    onAboutToShow: {
        var y = 0
        for (var i = 0; i < rows.children.length; i++) {
            var row = rows.children[i]
            if (row.modelData === undefined)
                continue
            if (row.modelData.value === dialog.currentValue) {
                var top = y + row.height / 2 - list.height / 2
                list.contentY = Math.max(0, Math.min(top, list.contentHeight - list.height))
                return
            }
            y += row.height
        }
    }

    buttons: [
        M3Button {
            variant: 'text'
            text: qsTranslate('M3OptionsDialog', 'Cancel')
            onClicked: dialog.doReject()
        }
    ]
}
