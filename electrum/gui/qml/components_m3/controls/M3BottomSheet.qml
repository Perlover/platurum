import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

// Platurum (BR-156): a modal Material 3 bottom sheet (design-v2 4.2). Built on M3DialogBase, so it is in
// app.activeDialogs (the Android back button closes it), has the scrim and the theme of every M3 window.
// - At the bottom of the window, min(640, window width) wide and centred (an unfolded Fold); its height follows its
//   content, at most the window minus the status bar minus 56 (the top of the page with its title stays visible);
//   top corners 28, surfaceContainerLow; the bottom padding is the Android navigation bar.
// - Header: a handle 32x4, the title (titleLarge, wraps, never cut) and a close button 48x48 on the right.
// - The content is the contentItem (scroll it yourself, one Flickable: no list in a list).
// - Closing: back, a tap on the scrim, the close button, a drag down on the handle or the header past a quarter of
//   the sheet's height (a drag on the content scrolls it: the two never compete). While the sheet slides in (250 ms)
//   a tap on the scrim does not close it (the second tap of a double tap). closeNow() closes without the slide out.
M3DialogBase {
    id: sheet

    // 0 hidden .. 1 shown (the slide), and the drag down of the header (>= 0)
    property real _shown: 0
    property real _drag: 0
    property bool _instant: false
    // from open() until the slide-in has ended (Popup.opened comes after the enter transition)
    property bool _opening: false
    readonly property bool entering: _opening

    function closeNow() {
        sheet._instant = true
        sheet.doClose()
    }

    resizeWithKeyboard: false
    needsSystemBarPadding: false
    modal: true
    closePolicy: !allowClose ? Popup.NoAutoClose
        : entering ? Popup.CloseOnEscape : Popup.CloseOnEscape | Popup.CloseOnPressOutside

    width: parent ? Math.min(640, parent.width) : 360
    x: parent ? Math.round((parent.width - width) / 2) : 0
    height: parent ? Math.min(implicitHeight, parent.height - app.statusBarHeight - 56) : implicitHeight
    y: parent ? parent.height - height * _shown + _drag : 0

    padding: 0
    topPadding: 0
    leftPadding: 0
    rightPadding: 0
    bottomPadding: app.navigationBarHeight

    enter: Transition {
        NumberAnimation {
            target: sheet
            property: '_shown'
            from: 0
            to: 1
            duration: 250
            easing.type: Easing.OutCubic
        }
    }
    exit: Transition {
        NumberAnimation {
            target: sheet
            property: '_shown'
            to: 0
            duration: sheet._instant ? 0 : 200
            easing.type: Easing.InCubic
        }
    }
    onAboutToShow: {
        _drag = 0
        _instant = false
        _opening = true
    }
    onOpened: _opening = false
    onAboutToHide: _opening = false

    background: Rectangle {
        color: m3.surfaceContainerLow
        radius: m3.radiusXL
        // square bottom corners: the sheet stands on the bottom edge
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: m3.radiusXL
            color: parent.color
        }
    }

    header: Item {
        id: head
        implicitHeight: headColumn.implicitHeight

        ColumnLayout {
            id: headColumn
            width: parent.width
            spacing: 0

            Rectangle {
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: m3.space16
                Layout.bottomMargin: m3.space8
                implicitWidth: 32
                implicitHeight: 4
                radius: 2
                color: m3.surfaceVariantOn
                opacity: 0.4
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: m3.space16
                Layout.rightMargin: 4
                Layout.minimumHeight: 48
                spacing: m3.space8

                M3Text {
                    id: titleText
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignVCenter
                    role: 'titleLarge'
                    wrapMode: Text.Wrap
                    text: sheet.title
                }
                M3IconButton {
                    Layout.alignment: Qt.AlignTop
                    visible: sheet.allowClose
                    tooltip: qsTr('Close')
                    iconName: 'close'
                    onClicked: sheet.doClose()
                }
            }
        }

        // a line under the header once the content is scrolled under it (the Material 3 sheet's divider on scroll)
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: 1
            color: m3.outlineVariant
            visible: sheet.contentItem && sheet.contentItem.contentY !== undefined && sheet.contentItem.contentY > 0
        }

        DragHandler {
            id: dragDown
            target: null
            xAxis.enabled: false
            enabled: sheet.allowClose
            onTranslationChanged: sheet._drag = Math.max(0, translation.y)
            onActiveChanged: {
                if (active)
                    return
                if (sheet._drag > sheet.height / 4)
                    sheet.doClose()
                else
                    sheet._drag = 0
            }
        }
    }
}
