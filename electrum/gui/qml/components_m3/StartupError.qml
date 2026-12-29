import QtQuick
import QtQuick.Window
import QtQuick.Layouts
import QtQuick.Controls

// Platurum: the window shown when the Material 3 root (main.qml) could not be loaded (ElectrumGui._load_main_qml).
// It uses QtQuick and QtQuick.Controls only, none of the Material 3 kit of this directory, so that what broke the
// main window cannot break this one. It says what happened and closes the app. The details go to the log, which
// the user cannot reach from here (on Android the log is shared from the settings of the GUI that just failed),
// so the text does not send them there. It warns against uninstalling: the app keeps no backup
// (android.allow_backup = False), so an uninstall deletes the wallets on the device.
Window {
    id: root
    objectName: 'startupError'

    visible: true
    width: 480
    height: 800
    color: '#F8F9FF'
    title: 'Platurum'

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(parent.width - 48, 420)
        spacing: 24

        Label {
            objectName: 'startupErrorText'
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            color: '#191C20'
            font.pixelSize: 18
            text: qsTr('Platurum could not start its interface.') + '\n\n'
                + qsTr('Do not uninstall the app: that would delete your wallets from this device. Check for an update at platurum.app.')
        }

        Button {
            Layout.alignment: Qt.AlignHCenter
            text: qsTr('Close')
            onClicked: Qt.quit()
        }
    }
}
