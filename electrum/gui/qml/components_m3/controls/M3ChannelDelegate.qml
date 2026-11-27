import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

import org.electrum 1.0

// One Lightning channel in the channel list of the Material 3 Channels tab, a delegate of a view over
// Daemon.currentWallet.channelModel: reads the roles of qechannellistmodel.py through the context property
// `model`, as the classic delegate does.
// repeats: components/controls/ChannelDelegate.qml:8-133 (closed = state Closed or Redeemed and dimmed;
// the icon by kind: imported backup, on-chain backup, normal; node alias, else the node id in the
// fixed font (2 lines for an alias, 1 for an id); the state, highlighted when OPEN; the short channel id; the
// capacity with the base unit; the capacity bar for channels that are neither closed nor backups).
// Look: a 40 dp avatar with a Material 3 glyph instead of the colored classic icons: a channel `bolt` on
// tertiaryContainer (the Lightning role), an on-chain backup `link_off` and an imported backup `cloud_off` on
// surfaceContainerHighest; the line under the name is the short channel id alone, for every channel (Platurum,
// BR-192: no mark of the node's kind). The OPEN state is in m3.success.
ItemDelegate {
    id: root

    width: ListView.view ? ListView.view.width : implicitWidth
    implicitHeight: layout.implicitHeight + 2 * m3.space12

    leftPadding: m3.space16
    rightPadding: m3.space16
    topPadding: m3.space12
    bottomPadding: m3.space12

    readonly property bool _closed: model.state_code == ChannelDetails.Closed
                            || model.state_code == ChannelDetails.Redeemed
    readonly property color _mainColor: _closed ? m3.surfaceVariantOn : m3.surfaceOn

    // Platurum (BR-149): a swipe up or down that starts on the row opens nothing; the same three blocks as M3ListItem.qml
    // (BR-76; its comment says how they work). M3SwipeGuard sees the swipe; while it does and the finger is down
    // (fingerDown, a passive PointHandler) the containment mask is empty, so Qt ends the press with canceled instead of
    // clicked. The mask is whole again once the finger is lifted (or the window took the swipe), so the next press
    // always hits the row. A tap, a long press, a mouse click and a drag more sideways than up or down are as before.
    // No PointHandler of its own on the row: Qt gives a press to one PointHandler of an item only.
    M3SwipeGuard {
        id: swipeGuard
        button: root
    }
    containmentMask: Item {
        width: swipeGuard.swiped && fingerDown.active ? 0 : root.width
        height: swipeGuard.swiped && fingerDown.active ? 0 : root.height
    }
    PointHandler {
        id: fingerDown
        onActiveChanged: swipeGuard.swiped = false
    }

    background: Rectangle {
        color: root.down
            ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.statePressed)
            : root.hovered || root.visualFocus
                ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.stateHover)
                : 'transparent'
    }

    // the width of the texts beside the avatar (from the row, not from the texts' column: that one grows with what it
    // holds)
    readonly property real _textWidth: availableWidth - 40 - m3.space16

    contentItem: RowLayout {
        id: layout
        spacing: m3.space16

        Rectangle {
            Layout.alignment: Qt.AlignTop
            implicitWidth: 40
            implicitHeight: 40
            radius: 20
            opacity: root._closed ? 0.5 : 1.0
            color: model.is_backup ? m3.surfaceContainerHighest : m3.tertiaryContainer
            M3Icon {
                anchors.centerIn: parent
                size: 24
                iconName: model.is_backup
                        ? model.is_imported
                            ? 'cloud_off'
                            : 'link_off'
                        : 'bolt'
                color: model.is_backup ? m3.surfaceVariantOn : m3.tertiaryContainerOn
                // on the coloured circle: one colour
                mono: true
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: m3.space4

            // Platurum (BR-214): the state in words beside the name while it takes at most half the row; a wider word
            // (a long translation, a larger text size) goes on its own line below the name and wraps there, never cut
            // (a cut state word is a wrong state), and the name has the whole row
            GridLayout {
                id: nameRow
                Layout.fillWidth: true
                columns: stateText.implicitWidth > root._textWidth / 2 ? 1 : 2
                columnSpacing: m3.space8
                rowSpacing: 0

                M3Text {
                    Layout.fillWidth: true
                    role: model.node_alias ? 'bodyLarge' : 'bodyMedium'
                    text: model.node_alias ? model.node_alias : model.node_id
                    font.family: model.node_alias ? fontRef.font.family : FixedFont
                    elide: Text.ElideRight
                    wrapMode: model.node_alias ? Text.Wrap : Text.NoWrap
                    maximumLineCount: model.node_alias ? 2 : 1
                    color: root._mainColor
                }

                M3Text {
                    id: stateText
                    Layout.alignment: Qt.AlignTop
                    Layout.fillWidth: nameRow.columns === 1
                    role: 'labelLarge'
                    wrapMode: Text.Wrap
                    // the state in words (role state_text); the colour compares the core's value
                    text: model.state_text
                    color: root._closed
                        ? m3.surfaceVariantOn
                        : model.state == 'OPEN'
                            ? m3.success
                            : m3.surfaceOn
                }
            }

            // with a text size above 100 % a capacity wider than half the row goes below the channel id; it shrinks
            // to fit, down to its 100 % size, and is never cut (M3AmountText)
            GridLayout {
                id: cidRow
                Layout.fillWidth: true
                columns: m3.textScale > 1 && capacityText.implicitWidth > root._textWidth / 2 ? 1 : 2
                columnSpacing: m3.space8
                rowSpacing: 0

                M3Text {
                    Layout.fillWidth: true
                    role: 'bodyMedium'
                    color: m3.surfaceVariantOn
                    elide: Text.ElideRight
                    text: model.short_cid
                }

                M3AmountText {
                    id: capacityText
                    sats: true  // the whole bitcoins bold, groups between which it wraps (BR-31)
                    Layout.alignment: Qt.AlignVCenter | Qt.AlignRight
                    Layout.fillWidth: false
                    Layout.preferredWidth: Math.min(implicitWidth, root._textWidth)
                    horizontalAlignment: Qt.AlignRight
                    fit: true
                    role: 'bodyMedium'
                    fontFamily: FixedFont
                    spacing: m3.space8
                    amountText: Config.formatSats(model.capacity)
                    color: root._mainColor
                }
            }

            M3ChannelBar {
                Layout.fillWidth: true
                Layout.topMargin: m3.space4
                visible: !root._closed && !model.is_backup
                capacity: model.capacity
                localCapacity: model.local_capacity
                remoteCapacity: model.remote_capacity
                canSend: model.can_send
                canReceive: model.can_receive
                frozenForSending: model.send_frozen
                frozenForReceiving: model.receive_frozen
            }
        }
    }

    // the default family of a label, to switch back from the fixed font
    M3Text { id: fontRef; visible: false }
}
