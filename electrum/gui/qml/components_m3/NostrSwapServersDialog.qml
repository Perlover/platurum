import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// "Select Swap Provider" of the Material 3 GUI: the type of the app.nostrSwapServersDialog factory (main.qml
// onUndefinedNPub of the SwapHelper, and "Choose swap provider" of SwapDialog). A long list -> a
// full-screen dialog.
// repeats: components/NostrSwapServersDialog.qml:10-187: the API (`swaphelper`, not required;
// writable `selectedPubkey`; accepted / rejected: closing without a choice (X, Android back) rejects, so the swap
// does not wait for a provider forever); the list over swaphelper.availableSwapServers with the roles color,
// server_pubkey (its first 32 characters), percentage_fee, mining_fee, timestamp, max_forward_amount,
// max_reverse_amount; a tap sets selectedPubkey and accepts; the current row follows selectedPubkey at start and
// on offersUpdated; "No swap providers found" for an empty list.
// Look: Material 3 rows (the color strip of the server, the details as label / value pairs), the server of
// selectedPubkey marked with a tint and a check (no row while selectedPubkey is empty); the empty state centered.
// Strings keep the translation context of the classic file (qsTranslate('NostrSwapServersDialog', ...)).
M3FullScreenDialog {
    id: dialog
    title: qsTranslate('NostrSwapServersDialog', 'Select Swap Provider')

    property QtObject swaphelper

    property string selectedPubkey

    ListView {
        id: listview
        anchors.fill: parent
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        topMargin: m3.space8
        bottomMargin: m3.space16
        model: swaphelper.availableSwapServers

        readonly property int _columnWidth: Math.min(width, m3.maxContentWidth) - 2 * m3.screenMargin(width)

        Connections {
            target: swaphelper
            function onOffersUpdated() {
                if (dialog.selectedPubkey) {
                    listview.currentIndex = swaphelper.availableSwapServers.indexFor(dialog.selectedPubkey)
                }
                console.log("swapserver list refreshed")
            }
        }

        delegate: Item {
            id: wrap
            width: ListView.view.width
            height: row.height

            ItemDelegate {
                id: row
                width: listview._columnWidth + 2 * m3.space16
                anchors.horizontalCenter: parent.horizontalCenter
                implicitHeight: rowLayout.implicitHeight + 2 * m3.space12
                leftPadding: m3.space16
                rightPadding: m3.space16
                topPadding: m3.space12
                bottomPadding: m3.space12

                // the selected server is the row of selectedPubkey, not the current row of the list: with nothing
                // selected the list still makes row 0 current, and it must not look chosen
                readonly property bool _current: dialog.selectedPubkey !== '' && model.npub === dialog.selectedPubkey

                onClicked: {
                    dialog.selectedPubkey = model.npub
                    dialog.doAccept()
                }

                // Platurum (BR-76): a swipe up or down that starts on a row chooses no provider (the list stands still
                // at its top, at its bottom and when it fits): once M3SwipeGuard sees the swipe the row's mask shrinks
                // to nothing while the finger stays down, and Qt ends the press with canceled instead of clicked. The
                // mask is whole again once the finger is lifted, whatever `swiped` is then, and every press and lift
                // clears `swiped`; a row that moves under a finger that stays still is a tap (as M3ListItem)
                M3SwipeGuard {
                    id: swipeGuard
                    button: row
                }
                containmentMask: Item {
                    width: swipeGuard.swiped && fingerDown.active ? 0 : row.width
                    height: swipeGuard.swiped && fingerDown.active ? 0 : row.height
                }
                PointHandler {
                    id: fingerDown
                    onActiveChanged: swipeGuard.swiped = false
                }

                background: Rectangle {
                    color: row.down
                        ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.statePressed)
                        : row.hovered || row.visualFocus
                            ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.stateHover)
                            : row._current ? m3.secondaryContainer : 'transparent'
                    radius: m3.radiusM
                }

                contentItem: RowLayout {
                    id: rowLayout
                    spacing: m3.space16

                    Rectangle {
                        Layout.fillHeight: true
                        Layout.preferredWidth: 8
                        radius: 4
                        color: model.color
                    }

                    GridLayout {
                        id: serverGrid
                        Layout.fillWidth: true
                        // with large text the label above its value (BR-115): two columns leave the values a column
                        // too narrow for one group of an amount; at the default size two columns, as before
                        readonly property real _labelsWidth: Math.max(labelPubkey.implicitWidth, labelFee.implicitWidth,
                            labelSeen.implicitWidth, labelForward.implicitWidth, labelReverse.implicitWidth)
                        readonly property real _amountsWidth: Math.max(valueFee.implicitWidth, valueForward.implicitWidth,
                            valueReverse.implicitWidth)
                        columns: m3.textScale > 1 && (_amountsWidth > width / 2
                            || _labelsWidth + columnSpacing + _amountsWidth > width) ? 1 : 2
                        rowSpacing: 2
                        columnSpacing: m3.space12

                        ServerLabel { id: labelPubkey; text: qsTranslate('NostrSwapServersDialog', 'Pubkey') }
                        M3Text {
                            Layout.fillWidth: true
                            role: 'bodyMedium'
                            font.family: FixedFont
                            // only show the prefix of the pubkey for readability, but
                            // keep it long enough so that collisions are hard to brute-force:
                            text: model.server_pubkey.substring(0,32)
                            wrapMode: Text.WrapAnywhere
                        }
                        ServerLabel { id: labelFee; text: qsTranslate('NostrSwapServersDialog', 'Fee') }
                        M3Text {
                            id: valueFee
                            Layout.fillWidth: true
                            role: 'bodyMedium'
                            wrapMode: Text.Wrap
                            textFormat: Text.StyledText  // (the amount's whole bitcoins bold, BR-31, BR-111)
                            text: m3.satsMarkupLine(model.percentage_fee + '% + ', Config.formatSats(model.mining_fee), Config.baseUnit, '')
                        }
                        ServerLabel { id: labelSeen; text: qsTranslate('NostrSwapServersDialog', 'Last seen') }
                        M3Text {
                            Layout.fillWidth: true
                            role: 'bodyMedium'
                            text: model.timestamp
                            wrapMode: Text.Wrap
                        }
                        ServerLabel { id: labelForward; text: qsTranslate('NostrSwapServersDialog', 'Max Forward') }
                        M3Text {
                            id: valueForward
                            Layout.fillWidth: true
                            role: 'bodyMedium'
                            wrapMode: Text.Wrap
                            textFormat: Text.StyledText  // (bold whole bitcoins, breaks between groups: BR-31, BR-111)
                            text: m3.satsMarkupLine('', Config.formatSats(model.max_forward_amount), Config.baseUnit, '')
                        }
                        ServerLabel { id: labelReverse; text: qsTranslate('NostrSwapServersDialog', 'Max Reverse') }
                        M3Text {
                            id: valueReverse
                            Layout.fillWidth: true
                            role: 'bodyMedium'
                            wrapMode: Text.Wrap
                            textFormat: Text.StyledText  // (bold whole bitcoins, breaks between groups: BR-31, BR-111)
                            text: m3.satsMarkupLine('', Config.formatSats(model.max_reverse_amount), Config.baseUnit, '')
                        }
                    }

                    M3Icon {
                        Layout.alignment: Qt.AlignVCenter
                        visible: row._current
                        iconName: 'check'
                        color: m3.primary
                    }
                }
            }
        }

        ScrollIndicator.vertical: ScrollIndicator { }
    }

    // the empty list: centered in the dialog, outside the list content
    ColumnLayout {
        visible: swaphelper.availableSwapServers.count == 0
        anchors.centerIn: parent
        width: listview._columnWidth
        spacing: m3.space16

        M3Icon {
            Layout.alignment: Qt.AlignHCenter
            size: 48
            iconName: 'dns'
            color: m3.surfaceVariantOn
        }
        M3Text {
            Layout.fillWidth: true
            role: 'bodyLarge'
            color: m3.surfaceVariantOn
            text: qsTranslate('NostrSwapServersDialog', 'No swap providers found')
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
        }
    }

    Component.onCompleted: {
        if (dialog.selectedPubkey) {
            listview.currentIndex = swaphelper.availableSwapServers.indexFor(dialog.selectedPubkey)
        }
    }

    component ServerLabel: M3Text {
        role: 'bodySmall'
        color: m3.surfaceVariantOn
    }
}
