import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import QtQml

import "controls"

// Crash dialog of the Material 3 GUI (crashDialog in main.qml, opened on AppController.onShowException;
// a full-screen dialog).
// repeats: components/ExceptionDialog.qml:10-168 (the API: crashData; z: 1000, above every other
// dialog, and z: 1001 for the dialogs it opens; "Show report contents" logs the traceback and opens the report
// (crashData.reportstring, rich text) in a full-screen dialog that destroys itself when closed).
// Platurum: crash reports are never sent (upstream Electrum's crash server is not ours, and Platurum has none), so
// the dialog says so: no description field, no send button, no confirmation; one "Close" button. The report stays
// on the device. AppController.sendReport refuses as well (qeapp.py).
// Differences: Material 3 look: the top bar of M3FullScreenDialog (X closes, as "Close"), the content scrolls, the
// button stays in a bar at the bottom; the report has its own top bar with the title.
// Strings keep the translation context of the classic file (qsTranslate('ExceptionDialog', ...)).
M3FullScreenDialog
{
    id: root

    property var crashData

    z: 1000  // assure topmost of all other dialogs. note: child popups need even higher!

    title: ''

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Flickable {
            id: flickable
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentHeight: content.implicitHeight + 2 * m3.space16
            interactive: height < contentHeight
            boundsBehavior: Flickable.StopAtBounds

            ColumnLayout {
                id: content
                readonly property int margin: m3.screenMargin(root.width)
                x: Math.max(margin, (flickable.width - width) / 2)
                y: m3.space16
                width: Math.min(m3.maxContentWidth, flickable.width - 2 * margin)
                spacing: m3.space16

                M3Icon {
                    Layout.alignment: Qt.AlignHCenter
                    size: 48
                    iconName: 'bug_report'
                    color: m3.error
                    // the colour carries the meaning: one colour
                    mono: true
                }
                M3Text {
                    Layout.fillWidth: true
                    role: 'headlineSmall'
                    horizontalAlignment: Text.AlignHCenter
                    text: qsTranslate('ExceptionDialog', 'Sorry!')
                }

                M3Text {
                    Layout.fillWidth: true
                    role: 'bodyLarge'
                    wrapMode: Text.Wrap
                    lineHeightMode: Text.ProportionalHeight
                    lineHeight: 1.0
                    text: qsTranslate('ExceptionDialog', 'Something went wrong while executing Platurum.')
                }
                M3Text {
                    Layout.fillWidth: true
                    role: 'bodyMedium'
                    color: m3.surfaceVariantOn
                    wrapMode: Text.Wrap
                    lineHeightMode: Text.ProportionalHeight
                    lineHeight: 1.0
                    text: qsTranslate('ExceptionDialog', 'Sending crash reports is turned off in this build: nothing leaves your device.')
                }
                M3Button {
                    Layout.alignment: Qt.AlignHCenter
                    variant: 'outlined'
                    text: qsTranslate('ExceptionDialog', 'Show report contents')
                    onClicked: {
                        if (crashData.traceback)
                            console.log('traceback: ' + crashData.traceback.stack)
                        var dialog = report.createObject(app, {
                            reportText: crashData.reportstring
                        })
                        dialog.open()
                    }
                }
            }

            ScrollIndicator.vertical: ScrollIndicator { }
        }

        // the button in a bar at the bottom, always visible (as the Material 3 ShareDialog and SweepDialog)
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: bar.implicitHeight + 2 * m3.space16
            color: m3.surface

            RowLayout {
                id: bar
                readonly property int margin: m3.screenMargin(root.width)
                x: Math.max(margin, (parent.width - width) / 2)
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(m3.maxContentWidth, parent.width - 2 * margin)

                M3Button {
                    Layout.fillWidth: true
                    variant: 'filled'
                    size: 56
                    text: qsTranslate('ExceptionDialog', 'Close')
                    onClicked: close()
                }
            }
        }
    }

    Component {
        id: report
        M3FullScreenDialog {
            property string reportText

            z: 1001  // above root
            title: qsTranslate('ExceptionDialog', 'Show report contents')

            Flickable {
                id: reportFlick
                anchors.fill: parent
                clip: true
                contentHeight: reportLabel.implicitHeight + 2 * m3.space16
                interactive: height < contentHeight
                boundsBehavior: Flickable.StopAtBounds

                M3Text {
                    id: reportLabel
                    x: m3.screenMargin(reportFlick.width)
                    y: m3.space16
                    width: reportFlick.width - 2 * x
                    role: 'bodySmall'
                    wrapMode: Text.Wrap
                    lineHeightMode: Text.ProportionalHeight
                    lineHeight: 1.0
                    textFormat: Text.RichText
                    text: reportText
                }

                ScrollIndicator.vertical: ScrollIndicator { }
            }
            onClosed: destroy()
        }
    }
}
