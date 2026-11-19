import QtQuick
import QtQuick.Window
import QtQuick.Layouts
import QtQuick.Controls

// Platurum: the window shown when the Material 3 root (main.qml) could not be loaded (ElectrumGui._load_main_qml).
// It uses QtQuick and QtQuick.Controls only, none of the Material 3 kit of this directory, so that what broke the
// main window cannot break this one. It says what happened and closes the app; the details are in the log.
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
            color: '#191C20'
            font.pixelSize: 18
            text: qsTr('Platurum could not start its interface. Details are in the log.')
        }

        Button {
            Layout.alignment: Qt.AlignHCenter
            text: qsTr('Close')
            onClicked: Qt.quit()
        }
    }
}
