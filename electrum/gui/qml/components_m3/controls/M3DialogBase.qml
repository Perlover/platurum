import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

// Base of every Material 3 dialog (M3Dialog, M3FullScreenDialog), without the classic controls.
// repeats: components/controls/ElDialog.qml:1-77 (allowClose, the icon — here `iconName`, a name of the icon set,
// where the classic file has `iconSource`, a path —, resizeWithKeyboard,
// needsSystemBarPadding, doClose/doAccept/doReject, parent keyboardFreeZone, modal, closePolicy, the tap on
// the background that hides the keyboard, app.activeDialogs). The dialog puts itself into the same
// app.activeDialogs as the classic dialogs, so the Android back button (main.qml goBack) closes the top
// dialog first, Material 3 or classic.
// Differences: the theme is set on the popup itself (a popup takes its style from the window, which stays dark
// for the classic screens), the scrim is m3.scrimColor, and the default header is a Material 3 headline with
// the optional icon (ElDialog.qml:78-122 draws the classic header with `constants`), and the tap on the
// background takes the press for itself (see the TapHandler).
Dialog {
    id: abstractdialog

    property bool allowClose: true
    property string iconName
    property bool resizeWithKeyboard: true
    // inheriting classes can set needsSystemBarPadding this false to disable padding
    property bool needsSystemBarPadding: true

    property bool _result: false
    // workaround: remember opened state, to inhibit closed -> closed event
    property bool _wasOpened: false

    // Add bottom padding for Android navigation bar if needed
    bottomPadding: needsSystemBarPadding && app.keyboardFreeZone.state != 'visible' ? app.navigationBarHeight : 0

    // Platurum on a computer: something was typed or chosen here that is kept nowhere else (as M3Page.holdsInput; what was
    // sent already does not count). The dialog with fields binds it; false: it closes without a question
    property bool holdsInput: false

    // Platurum: the person asks to close the window — the one way for its X and the Esc key, which are to call it. By
    // default as the X ever did: the dialog is rejected at once, whatever it holds
    function askClose() {
        doReject()
    }

    // called to finally close dialog after checks by goBack() in main.qml
    function doClose() {
        doReject()
    }

    // avoid potential multiple signals, only emit once
    function doAccept() {
        if (_result)
            return
        _result = true
        accept()
    }

    // avoid potential multiple signals, only emit once
    function doReject() {
        if (_result)
            return
        _result = true
        reject()
    }

    parent: resizeWithKeyboard ? app.keyboardFreeZone : Overlay.overlay
    modal: true
    Overlay.modal: Rectangle {
        color: m3.scrimColor
    }

    closePolicy: allowClose
        ? Popup.CloseOnEscape | Popup.CloseOnPressOutside
        : Popup.NoAutoClose

    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.accent: m3.primary
    Material.primary: m3.primary
    Material.background: m3.surfaceContainerHigh
    Material.foreground: m3.surfaceOn
    Material.roundedScale: Material.ExtraLargeScale

    TapHandler {  // close keyboard when tapping on the empty background
        parent: abstractdialog.background
        // An exclusive grab on press: with the default policy (DragThreshold) the handler only grabs passively
        // and leaves the press unaccepted, so a mouse click on the empty background went on to the pointer
        // handlers of the page under the modal dialog (a clickable M3Card opened its page behind the dialog).
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: (eventPoint, button) => {
            // This policy keeps the point after it moved: a drag released farther than the drag distance from
            // where it was pressed is not a tap (the default policy also cancels a drag that moved that far and
            // came back; here such a drag still taps).
            if (Math.abs(eventPoint.scenePosition.x - eventPoint.scenePressPosition.x) > Qt.styleHints.startDragDistance
                    || Math.abs(eventPoint.scenePosition.y - eventPoint.scenePressPosition.y) > Qt.styleHints.startDragDistance)
                return
            // Release input focus so tapping the same field opens the keyboard again.
            abstractdialog.contentItem.forceActiveFocus(Qt.MouseFocusReason)
            Qt.inputMethod.hide()
        }
    }

    // Platurum: on a computer the window under it takes no second click of a double one (desktop/DesktopShell.qml)
    onAboutToHide: if (app.shell) app.shell.viewChanged()

    onOpenedChanged: {
        if (opened) {
            app.activeDialogs.push(abstractdialog)
            _wasOpened = true
            _result = false
        } else {
            if (!_wasOpened)
                return
            if (app.activeDialogs.indexOf(abstractdialog) < 0) {
                console.log('dialog should exist in activeDialogs!')
                app.activeDialogs.pop()
                return
            }
            app.activeDialogs.splice(app.activeDialogs.indexOf(abstractdialog),1)
        }
    }

    background: Rectangle {
        color: m3.surfaceContainerHigh
        radius: m3.radiusXL
    }

    // M3 basic dialog header: optional icon (24; on the neutral ground of the dialog: two colours where the icon has
    // a two-colour drawing, else `secondary`) centered above the headline, then the headline
    // (headlineSmall; centered when there is an icon, as the Material 3 dialog with a hero icon)
    header: ColumnLayout {
        spacing: m3.space16

        // Add top padding for status bar on Android when using edge-to-edge
        Item {
            visible: needsSystemBarPadding && app.statusBarHeight > 0
            Layout.fillWidth: true
            Layout.preferredHeight: app.statusBarHeight
        }

        M3Icon {
            visible: abstractdialog.iconName !== ''
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: m3.space24
            iconName: abstractdialog.iconName
            color: m3.secondary
        }

        M3Text {
            visible: abstractdialog.title !== ''
            Layout.fillWidth: true
            leftPadding: m3.space24
            rightPadding: m3.space24
            topPadding: abstractdialog.iconName !== '' ? 0 : m3.space24
            role: 'headlineSmall'
            wrapMode: Text.Wrap
            lineHeightMode: Text.ProportionalHeight
            lineHeight: 1.0
            horizontalAlignment: abstractdialog.iconName !== '' ? Text.AlignHCenter : Text.AlignLeft
            text: abstractdialog.title
        }
    }
}
