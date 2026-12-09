import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import "controls"

// Help dialog of the Material 3 GUI (app.helpDialog, opened by M3HelpButton and the classic HelpButton; an M3Dialog).
// repeats: components/controls/HelpDialog.qml:5-75 (the API: heading, text; z: 1 so it also covers
// dialogs using the overlay as parent; the text in rich format; it closes by the back button or a tap outside).
// Differences: Material 3 look: the heading is the headline of the dialog (the classic draws it underlined and
// italic next to the info icon), the text scrolls when it is longer than the free height, and a Close text button
// (doClose(), as the back button; shown only when allowClose).
// Platurum (BR-528, the rule of BR-526): when the dialog scrolls and its headline fixed above the text would leave the
// text less than half of the dialog's height — at a large text size a long heading alone took most of the window and
// the text a slot of a line or two — the headline leaves the header and scrolls at the top of the text, where it stood;
// the Close button below stays fixed. A dialog that fits, or whose text keeps at least half of it, is laid out as
// before. Each opening is a new instance (main.qml, M3HelpButton); the text is shown from its top, the headline with
// it, when the headline moves into or out of the text (the keyboard's zone changing the height while it is open).
M3Dialog {
    id: dialog

    property string heading

    title: dialog.heading

    z: 1 // raise z so it also covers dialogs using overlay as parent

    // the dialog never grows past the free zone: the text scrolls instead
    // (centered: the same margin above and below, clear of the status bar and of the navigation bar; while the
    // keyboard is open the navigation bar is under it and the margin is smaller, the height is short then)
    readonly property real _cap: parent
        ? parent.height - 2 * (app.keyboardFreeZone.state != 'visible'
            ? m3.space24 + Math.max(app.statusBarHeight, app.navigationBarHeight)
            : m3.space8 + app.statusBarHeight)
        : Infinity
    height: Math.min(implicitHeight, _cap)

    // (BR-528) the height of the dialog with the headline fixed above the text (M3Dialog's layout: the paddings, the
    // header, the text, the footer) and the part of it the text would get: both from the fixed headline's own height
    // (fixedHead, measured in either mode) and the text's, so moving the headline does not change them
    readonly property real _headHeight: dialog.title !== '' ? fixedHead.implicitHeight : 0
    readonly property real _fixedHeight: topPadding + bottomPadding + _headHeight + message.implicitHeight
        + implicitFooterHeight
    readonly property real _fixedTextRoom: _cap - (topPadding + bottomPadding + _headHeight + implicitFooterHeight)
    readonly property bool headScrolls: _headHeight > 0 && _fixedHeight > _cap && _fixedTextRoom < _cap / 2

    // (BR-528) the text from its top, the headline with it; a running flick is stopped first, or it would move on
    onHeadScrollsChanged: {
        flick.cancelFlick()
        flick.contentY = 0
    }

    // (BR-528) the headline as M3DialogBase's header draws it without an icon (its status bar spacer left out: M3Dialog
    // never shows it); one in the header, one at the top of the text. `sideSpace` is its side padding, `topSpace` the
    // space above it
    // repeats: controls/M3DialogBase.qml, its `header:` (the headline) — a change there is one here too
    component Headline: M3Text {
        property real sideSpace
        property real topSpace
        leftPadding: sideSpace
        rightPadding: sideSpace
        topPadding: topSpace
        role: 'headlineSmall'
        wrapMode: Text.Wrap
        lineHeightMode: Text.ProportionalHeight
        lineHeight: 1.0
        horizontalAlignment: Text.AlignLeft
        text: dialog.title
    }

    // (BR-528) the fixed headline; while the headline scrolls with the text the header has no height and this one is
    // hidden (its implicit height, which headScrolls reads, does not depend on that)
    header: Item {
        implicitHeight: dialog.headScrolls ? 0 : dialog._headHeight
        Headline {
            id: fixedHead
            objectName: 'helpFixedHeadline'
            width: parent.width
            visible: !dialog.headScrolls && dialog.title !== ''
            sideSpace: m3.space24
            topSpace: m3.space24
        }
    }

    contentItem: Flickable {
        id: flick
        implicitHeight: column.implicitHeight
        contentHeight: column.implicitHeight
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: column
            width: flick.width
            spacing: m3.space16

            // (BR-528) the headline at the top of the text: the text starts topPadding (16) below the place of the
            // header, so the space above it is 24 − 16 and it stands where the fixed one stood; the column's spacing
            // below it is the topPadding that separated the header from the text. No side padding: the text's width is
            // the headline's width in the header, the lines wrap the same way
            Headline {
                objectName: 'helpScrollingHeadline'
                Layout.fillWidth: true
                visible: dialog.headScrolls
                sideSpace: 0
                topSpace: m3.space24 - m3.space16
            }

            M3Text {
                id: message
                Layout.fillWidth: true
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                lineHeightMode: Text.ProportionalHeight
                lineHeight: 1.0
                textFormat: Text.RichText
                text: dialog.text
            }
        }

        ScrollIndicator.vertical: ScrollIndicator { }
    }

    buttons: [
        M3Button {
            variant: 'text'
            text: qsTr('Close')
            visible: dialog.allowClose
            onClicked: dialog.doClose()
        }
    ]
}
