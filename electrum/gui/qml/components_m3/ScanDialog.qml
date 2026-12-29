import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

import org.electrum

import "controls"

// QR scan dialog of the Material 3 GUI (app.scanDialog; a full-screen dialog, the callers keep the
// classic API).
// repeats: components/ScanDialog.qml:8-63 (the API: hint, error, foundText(data), open(), close();
// the scanner stops on aboutToHide; the own doClose() (the Android back button) stops the scanner and rejects
// later (Qt.callLater(doReject)); the window is secure (no screenshots, no screen recording of the camera image)
// while the dialog is visible; the dialog destroys itself when closed (the factory does not)).
// Differences: Material 3 look: the top bar of M3FullScreenDialog with the close button (X -> doReject(), as the
// classic Cancel button at the bottom) and a title; the viewfinder is M3QRScan.
// Platurum: on a computer (m3.desktop) the content is M3ScanDesk: the picture of the computer's camera with «Paste» on it, or
// a field; on a phone it is M3QRScan. Both are loaded by their URL: M3QRScan imports QtMultimedia, and named here it would
// take the whole window down with it on a computer without that module.
// Strings keep the translation context of the classic file (qsTranslate('ScanDialog', ...)).
M3FullScreenDialog {
    id: scanDialog

    property string error
    property string hint: qsTranslate('ScanDialog', 'Scan a QR code.')

    signal foundText(data: string)

    title: qsTr('Scan QR code')

    place: 'pane'
    holdsInput: m3.desktop && qrscan.item !== null && qrscan.item.holdsInput

    function _stop() {
        if (qrscan.item)
            qrscan.item.stop()
    }

    // (on a computer, once the dialog is there to take the focus, as M3Dialog does for its safeButton)
    onVisibleChanged: {
        if (visible && m3.desktop && qrscan.item)
            qrscan.item.takeFocus()
    }

    onAboutToHide: _stop()

    function doClose() {
        _stop()
        Qt.callLater(doReject)
    }

    Loader {
        id: qrscan
        anchors.fill: parent
        focus: m3.desktop
        source: m3.desktop ? 'controls/M3ScanDesk.qml' : 'controls/M3QRScan.qml'
        onLoaded: item.hint = Qt.binding(() => scanDialog.hint)
    }

    Connections {
        target: qrscan.item
        function onFoundText(data) {
            scanDialog.foundText(data)
        }
    }

    // Keep the camera preview out of screenshots and screen recordings.
    Binding {
        target: AppController
        property: 'secureWindow'
        when: scanDialog.visible  // enables stacking multiple secureWindow dialogs
        value: true
    }

    onClosed: destroy()
}
