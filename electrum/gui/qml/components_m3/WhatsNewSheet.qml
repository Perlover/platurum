import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import "controls"

// Platurum (BR-256): the sheet "What's new" (design whats-new v2 6), opened only by a tap on the version row of
// AboutPage. The versions of `notes` (News.notes(): [{version, items}], newest first), each under the heading
// "Version X" (titleSmall, primary), its items as a list with "•" markers (bodyMedium; marker surfaceVariantOn, a
// hanging indent of 20, 8 between items, 16 between versions; 16 to the sides, 24 after the last version). One scroll
// with a scroll indicator; it opens at the top, on the newest version. No dates, no "Got it" button: the sheet closes
// as every bottom sheet (back, the scrim, the close button, a drag down on its header).
M3BottomSheet {
    id: root
    objectName: 'whatsNewSheet'

    property var notes: []

    title: qsTranslate('WhatsNew', "What's new")

    // a payment link from outside has come (app.pendingIntent: set by the link, emptied by the payment flow as it
    // takes it, in the same event): the sheet closes at once, without its slide out, so that the payment never opens
    // under it (design whats-new v2 7). Closing writes nothing: the notes counted as seen when the sheet opened.
    Connections {
        target: app
        ignoreUnknownSignals: true
        function onPendingIntentChanged() {
            root.closeNow()
        }
    }

    contentItem: Flickable {
        id: flick
        objectName: 'whatsNewFlick'
        implicitHeight: body.implicitHeight + m3.space24
        contentHeight: body.implicitHeight + m3.space24
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds
        ScrollIndicator.vertical: ScrollIndicator {}

        ColumnLayout {
            id: body
            x: m3.space16
            width: flick.width - 2 * m3.space16
            spacing: m3.space16

            Repeater {
                model: root.notes

                delegate: ColumnLayout {
                    id: group
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: m3.space8

                    M3Text {
                        objectName: 'whatsNewVersion'
                        Layout.fillWidth: true
                        role: 'titleSmall'
                        color: m3.primary
                        wrapMode: Text.Wrap
                        text: qsTranslate('WhatsNew', 'Version %1').arg(group.modelData.version)
                    }

                    Repeater {
                        model: group.modelData.items

                        // the "•" stands where the item's text starts: on the left, or on the right of a text
                        // that is laid out from the right (Arabic, Persian), the hanging indent mirrored with it
                        delegate: Item {
                            id: entry
                            required property string modelData
                            readonly property bool _rtl: itemText.effectiveHorizontalAlignment === Text.AlignRight
                            Layout.fillWidth: true
                            implicitHeight: itemText.implicitHeight

                            M3Text {
                                x: entry._rtl ? entry.width - width : 0
                                anchors.top: parent.top
                                role: 'bodyMedium'
                                color: m3.surfaceVariantOn
                                text: '•'
                            }
                            M3Text {
                                id: itemText
                                objectName: 'whatsNewItem'
                                x: entry._rtl ? 0 : 20
                                width: entry.width - 20
                                role: 'bodyMedium'
                                wrapMode: Text.Wrap
                                text: entry.modelData
                            }
                        }
                    }
                }
            }
        }
    }
}
