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
// BR-263 (design 6.3): at the bottom, the text button "Earlier versions ⌄" while News has notes of a version older than
// the lowest one shown; a tap appends the next 5 older versions with notes below (newest first), and the button goes
// when nothing older is left. Read only: the record of the news and the dots stay as they are.
M3BottomSheet {
    id: root
    objectName: 'whatsNewSheet'

    property var notes: []

    readonly property bool _news: typeof News !== 'undefined' && News !== null
    // the lowest (oldest) version the sheet shows: the last of `notes`
    readonly property string _lowest: notes.length > 0 ? notes[notes.length - 1].version : ''
    readonly property bool _hasEarlier: _news && _lowest !== '' && News.hasEarlier(_lowest)

    function showEarlier() {
        if (!root._news || root._lowest === '')
            return
        var more = News.earlier(root._lowest, 5)
        if (more.length > 0)
            root.notes = root.notes.concat(more)
    }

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

            // "Earlier versions ⌄" (a text button: its label in line with the text above, the ⌄ right after the
            // label, on its last line); the label wraps rather than being cut (a long language, ×3). A label laid out
            // from the right (Arabic, Persian) mirrors the button, as the "•" of the items: at the right edge, the ⌄
            // on the left of the label's last line, where that line ends
            Item {
                id: earlierRow
                Layout.fillWidth: true
                implicitHeight: earlierButton.implicitHeight
                visible: root._hasEarlier

                M3Button {
                    id: earlierButton
                    objectName: 'whatsNewEarlier'
                    readonly property bool _rtl: earlierLabel.effectiveHorizontalAlignment === Text.AlignRight
                    variant: 'text'
                    x: _rtl ? earlierRow.width + rightPadding - width : -leftPadding
                    width: Math.min(implicitWidth, earlierRow.width + (_rtl ? rightPadding : leftPadding))
                    text: qsTranslate('WhatsNew', 'Earlier versions')
                    onClicked: root.showEarlier()

                    contentItem: Item {
                        implicitWidth: Math.ceil(earlierLabel.implicitWidth) + m3.space4 + earlierIcon.size
                        implicitHeight: Math.max(earlierLabel.implicitHeight, earlierIcon.size)

                        M3Text {
                            id: earlierLabel
                            objectName: 'whatsNewEarlierLabel'
                            // the width of the label's last line: the ⌄ follows it, not the box of a wrapped label
                            property real lastLineWidth: 0
                            // the ⌄'s room where the last line ends: on the right, or on the left of a label laid
                            // out from the right
                            x: earlierButton._rtl ? parent.width - width : 0
                            width: Math.min(Math.ceil(implicitWidth), parent.width - m3.space4 - earlierIcon.size)
                            anchors.verticalCenter: parent.verticalCenter
                            role: 'labelLarge'
                            color: earlierButton._fg
                            wrapMode: Text.Wrap
                            text: earlierButton.text
                            onLineLaidOut: function(line) {
                                if (line.isLast)
                                    lastLineWidth = Math.min(line.implicitWidth, width)
                            }
                        }
                        // (an icon keeps its size at any text size, as every icon of the app)
                        M3Icon {
                            id: earlierIcon
                            // 4 dp after the end of the last line: on its right, or on the left of a line laid out
                            // from the right (the line starts at the label's right edge)
                            x: earlierButton._rtl
                               ? earlierLabel.x + earlierLabel.width - Math.ceil(earlierLabel.lastLineWidth)
                                 - m3.space4 - size
                               : earlierLabel.x + Math.ceil(earlierLabel.lastLineWidth) + m3.space4
                            // centred on the label's last line
                            y: earlierLabel.y + earlierLabel.height
                               - earlierLabel.height / Math.max(1, earlierLabel.lineCount) / 2 - height / 2
                            size: 18
                            iconName: 'expand_more'
                            color: earlierButton._fg
                        }
                    }
                }
            }
        }
    }
}
