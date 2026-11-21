// (the two buttons below replace the buttons of MessageDialog: without this they would be added to them, and "Ok",
// which accepts, would be shown beside them)
pragma ListPropertyAssignBehavior: Replace

import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import "controls"

// Platurum (BR-95): the consent window of "Share full log file" (Settings). A MessageDialog (the text scrolls when
// it is longer than the free height, the buttons stay visible) with its own two buttons.
// It is created and opened by the backend, never by QML: AppController.askToShareFullLogFile() makes one window per
// tap and collects the log only from this window's `accepted`. Nothing here calls the backend.
// "Cancel" is the first button: it takes the right edge, where "Yes" is in the window of "Share log file", it is the
// filled one and it has the focus, so a habitual tap or key cancels. The back button and a tap outside reject too
// (M3DialogBase). The window does not destroy itself: the backend deletes it when it has closed.
// The share button is armed only when the window has been fully open for `armingDelay`: until then it is disabled
// and looks so. The row that opens the window can lie where this button comes up, and the second tap of a double
// tap on the row (within the 300 ms of Android's double tap, and well within a second for a slow one) must not be a
// consent; nobody who has read the text taps sooner. "Cancel", the back button and a tap outside work at once.
// ... and it is armed only while the window is open: a tap outside and Escape close the window by Qt's own reject(),
// which does not go through doReject(), and while the closing transition runs the window is still on the screen
// and still gets the taps. `opened` is false from the moment the closing starts, so the button is disabled, and
// looks so, at once - also when the second of `armingDelay` ends while the window closes.
MessageDialog {
    id: dialog

    objectName: 'fullLogConsent'

    readonly property int armingDelay: 1000  // ms, counted from `opened` (the end of the opening transition)
    property bool _armed: false

    // (the value of a property, not a child of the window: with the pragma above a child declared here would
    // replace what MessageDialog puts into the window, its text)
    readonly property Timer _armingTimer: Timer {
        interval: dialog.armingDelay
        onTriggered: dialog._armed = true
    }

    title: qsTranslate('Preferences', 'Share full log file')
    iconName: 'warning'
    text: qsTranslate('Preferences', 'The file will contain the log without the replacements that "Share log file" makes. It shows your addresses, transactions and amounts, nodes and channels, invoices with their descriptions, links you opened, the names of your wallets, the servers you connect to and the model of your phone. Whoever gets the file can see your payments and balances. Share it only with a developer you trust. Platurum uploads nothing by itself: the system "Share" window opens, and you choose who gets the file. On Android 10 and later a copy also stays in Downloads until you delete it.')

    buttons: [
        M3Button {
            id: cancelButton
            objectName: 'fullLogConsentCancel'
            variant: 'filled'
            text: qsTranslate('main', 'Cancel')
            onClicked: dialog.doReject()
        },
        M3Button {
            id: shareButton
            objectName: 'fullLogConsentShare'
            variant: 'text'
            enabled: dialog._armed && dialog.opened
            text: qsTranslate('Preferences', 'Share full log file')
            // Never wider than the row of buttons: at a large text size, or in a language where this name is long,
            // the label takes a second line instead of leaving the window (the label of M3Button is one line that
            // is cut with "…": a consent button must be read whole)
            width: Math.min(implicitWidth, dialog.width - 2 * m3.space16)
            contentItem: Text {
                text: shareButton.text
                font: shareButton.font
                color: shareButton._fg
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
            }
            onClicked: dialog.doAccept()
        }
    ]

    onOpened: {
        cancelButton.forceActiveFocus()
        _armingTimer.start()
    }
}
