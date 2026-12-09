import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

// One coin (UTXO) row of the Material 3 address list (AddressesPage), a delegate of a view over
// Daemon.currentWallet.addressCoinModel.filterModel: reads the roles of qeaddresslistmodel.py through the context
// property `model`, as the classic delegate does.
// repeats: components/controls/CoinDelegate.qml:7-97: `indent` (coins under their address), the state
// (frozen or not), the outpoint (fixed font, elided in the middle), the unconfirmed mark when the coin has no
// short id, the amount in the base unit when not zero, the label when there is one; `highlighted` (the row is
// selected) set by the list.
// The look is Material 3: the state is a 40 dp avatar, frozen primaryContainer with the ac_unit glyph, otherwise
// successContainer with the link glyph (on-chain coin), in place of the classic colored square; the unconfirmed
// mark is the sync glyph (as unconfirmed rows of M3HistoryDelegate). A selected row is filled with
// secondaryContainer; `tint` is the fill of a row that is not selected (the list shades coins under addresses).
ItemDelegate {
    id: delegate

    property int indent: 0
    property color tint: 'transparent'

    readonly property bool _held: model.held

    width: ListView.view ? ListView.view.width : implicitWidth
    implicitHeight: Math.max(model.label ? 72 : 56, layout.implicitHeight + 2 * m3.space8)
    // (BR-138: the indent is at the start — the right in the mirrored app; Qt does not mirror a control's padding)
    leftPadding: m3.space16 + (LayoutMirroring.enabled ? 0 : indent)
    rightPadding: m3.space16 + (LayoutMirroring.enabled ? indent : 0)
    topPadding: m3.space8
    bottomPadding: m3.space8

    // Platurum (BR-149): a swipe up or down that starts on the row opens nothing; the same three blocks as M3ListItem.qml
    // (BR-76; its comment says how they work). M3SwipeGuard sees the swipe; while it does and the finger is down
    // (fingerDown, a passive PointHandler) the containment mask is empty, so Qt ends the press with canceled instead of
    // clicked. The mask is whole again once the finger is lifted (or the window took the swipe), so the next press
    // always hits the row. A tap, a long press, a mouse click and a drag more sideways than up or down are as before.
    // No PointHandler of its own on the row: Qt gives a press to one PointHandler of an item only.
    M3SwipeGuard {
        id: swipeGuard
        button: delegate
    }
    containmentMask: Item {
        width: swipeGuard.swiped && fingerDown.active ? 0 : delegate.width
        height: swipeGuard.swiped && fingerDown.active ? 0 : delegate.height
    }
    PointHandler {
        id: fingerDown
        onActiveChanged: swipeGuard.swiped = false
    }

    background: Rectangle {
        color: delegate.highlighted
            ? (delegate.down ? m3.stateLayer(m3.secondaryContainer, m3.secondaryContainerOn, m3.statePressed)
                             : m3.secondaryContainer)
            : delegate.down
                ? m3.stateLayer(delegate.tint.a > 0 ? delegate.tint : m3.surface, m3.surfaceOn, m3.statePressed)
                : delegate.hovered || delegate.visualFocus
                    ? m3.stateLayer(delegate.tint.a > 0 ? delegate.tint : m3.surface, m3.surfaceOn, m3.stateHover)
                    : delegate.tint
    }

    // the width of the texts beside the avatar (from the row, not from the texts' column: that one grows with what it
    // holds)
    readonly property real _textWidth: availableWidth - 40 - m3.space16

    contentItem: RowLayout {
        id: layout
        spacing: m3.space16

        Rectangle {
            Layout.alignment: Qt.AlignVCenter
            implicitWidth: 40
            implicitHeight: 40
            radius: 20
            color: delegate._held ? m3.primaryContainer : m3.successContainer

            M3Icon {
                anchors.centerIn: parent
                size: 24
                iconName: delegate._held
                    ? 'ac_unit'
                    : 'link'
                color: delegate._held ? m3.primaryContainerOn : m3.successContainerOn
                // on the coloured circle: one colour
                mono: true
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: 0

            // with a text size above 100 % an amount wider than half the row goes below the outpoint; it shrinks
            // to fit, down to its 100 % size, and is never cut (M3AmountText)
            GridLayout {
                id: outpointRow
                Layout.fillWidth: true
                columns: m3.textScale > 1 && coinAmount.implicitWidth > delegate._textWidth / 2 ? 1 : 2
                columnSpacing: m3.space8
                rowSpacing: 0

                RowLayout {
                    Layout.fillWidth: true
                    spacing: m3.space8
                    M3Text {
                        Layout.fillWidth: true
                        role: 'bodyLarge'
                        font.family: FixedFont
                        elide: Text.ElideMiddle
                        text: model.outpoint
                    }
                    M3Icon {
                        Layout.alignment: Qt.AlignVCenter
                        visible: !model.short_id
                        size: 18
                        iconName: 'sync'
                        color: m3.surfaceVariantOn
                        // on the tonal fill of a selected row: one colour
                        mono: delegate.highlighted
                    }
                }
                M3AmountText {
                    id: coinAmount
                    sats: true  // the whole bitcoins bold, groups between which it wraps (BR-31)
                    Layout.alignment: Qt.AlignVCenter | Qt.AlignRight
                    Layout.fillWidth: false
                    Layout.preferredWidth: Math.min(implicitWidth, delegate._textWidth)
                    visible: model.amount.satsInt != 0
                    horizontalAlignment: Qt.AlignRight
                    fit: true
                    role: 'labelLarge'
                    color: m3.surfaceOn
                    unitText: ''
                    amountText: Config.formatSats(model.amount, false) + ' ' + Config.baseUnit
                }
            }

            M3Text {
                Layout.fillWidth: true
                visible: model.label
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                elide: Text.ElideRight
                maximumLineCount: 2
                wrapMode: Text.WordWrap
                lineHeightMode: Text.ProportionalHeight
                lineHeight: 1.0
                text: model.label
            }
        }
    }
}
