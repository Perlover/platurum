import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

// One address row of the Material 3 address list (AddressesPage), a delegate of a view over
// Daemon.currentWallet.addressCoinModel.filterModel: reads the roles of qeaddresslistmodel.py through the context
// property `model`, as the classic delegate does.
// repeats: components/controls/AddressDelegate.qml:7-95: the index '#NN' (two digits below 10), the
// address (fixed font, elided in the middle), the state of the address (frozen; used with or without balance;
// change or receive, unused), the label or '<no label>', the balance in the base unit and the number of
// transactions, each only when not zero; `highlighted` (the row is selected) set by the list.
// The look is Material 3: the state is a 40 dp avatar with the index (a frozen address also has a badge with the
// ac_unit glyph on the avatar), filled with a role per state in place of the classic colored square: frozen
// primaryContainer, used with balance successContainer, used and empty surfaceContainerHighest, unused change
// tertiaryContainer, unused receive secondaryContainer. A selected row is filled with secondaryContainer.
ItemDelegate {
    id: delegate

    readonly property bool _held: model.held
    readonly property bool _used: model.numtx > 0
    readonly property bool _hasBalance: model.balance.satsInt != 0
    readonly property bool _change: model.type == 'change'

    readonly property color _avatarColor: _held
        ? m3.primaryContainer
        : _used
            ? (_hasBalance ? m3.successContainer : m3.surfaceContainerHighest)
            : (_change ? m3.tertiaryContainer : m3.secondaryContainer)
    readonly property color _avatarContent: _held
        ? m3.primaryContainerOn
        : _used
            ? (_hasBalance ? m3.successContainerOn : m3.surfaceVariantOn)
            : (_change ? m3.tertiaryContainerOn : m3.secondaryContainerOn)

    width: ListView.view ? ListView.view.width : implicitWidth
    // the width of the texts beside the avatar (taken from the row, not from the texts' column: that one grows with
    // what it holds)
    readonly property real _textWidth: availableWidth - avatar.width - m3.space16
    implicitHeight: Math.max(72, layout.implicitHeight + 2 * m3.space8)
    leftPadding: m3.space16
    rightPadding: m3.space16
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
        id: rowBackground
        color: delegate.highlighted
            ? (delegate.down ? m3.stateLayer(m3.secondaryContainer, m3.secondaryContainerOn, m3.statePressed)
                             : m3.secondaryContainer)
            : delegate.down
                ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.statePressed)
                : delegate.hovered || delegate.visualFocus
                    ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.stateHover)
                    : 'transparent'
    }

    contentItem: RowLayout {
        id: layout
        spacing: m3.space16

        Rectangle {
            id: avatar
            Layout.alignment: Qt.AlignVCenter
            // 40; with a text size above 100 % larger when the index needs it (4 on each side) — at 100 % it stays 40
            // for any index, as before the text size
            implicitWidth: m3.textScale > 1 ? Math.max(40, indexText.implicitWidth + 2 * m3.space4) : 40
            implicitHeight: implicitWidth
            radius: width / 2
            color: delegate._avatarColor

            M3Text {
                id: indexText
                anchors.centerIn: parent
                role: 'labelMedium'
                color: delegate._avatarContent
                text: model.addridx < 10
                    ? '#' + ('0'+model.addridx).slice(-2)
                    : '#' + model.addridx
            }
            // frozen: a badge with the ac_unit glyph on the lower right of the avatar (the index stays visible);
            // the ring has the color the row shows (its background, selected or hovered or pressed, over the
            // m3.surface of the page), so the badge stands apart from the avatar
            Rectangle {
                visible: delegate._held
                width: 20
                height: 20
                radius: 10
                // at the icon's bottom end corner: the right, or the left in the mirrored app (BR-138)
                x: LayoutMirroring.enabled ? -4 : parent.width - width + 4
                y: parent.height - height + 4
                color: m3.primary
                border.width: 2
                border.color: Qt.tint(m3.surface, rowBackground.color)

                M3Icon {
                    anchors.centerIn: parent
                    size: 14
                    iconName: 'ac_unit'
                    color: m3.primaryOn
                    // a 14 dp badge on a coloured circle: one colour
                    mono: true
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: 0

            M3Text {
                Layout.fillWidth: true
                role: 'bodyLarge'
                font.family: FixedFont
                elide: Text.ElideMiddle
                text: model.address
            }

            // the label, then the balance and the count on its right; with a text size above 100 % they go below the
            // label when they would take more than half the width (the label would be squeezed to a few letters), and
            // the count goes below the balance when the two do not fit one line
            GridLayout {
                id: labelGrid
                Layout.fillWidth: true
                readonly property real _amountsOneLine: balanceText.implicitWidth + m3.space8 + txText.implicitWidth
                columns: m3.textScale > 1 && _amountsOneLine > delegate._textWidth / 2 ? 1 : 2
                columnSpacing: m3.space8
                rowSpacing: 0

                M3Text {
                    Layout.fillWidth: true
                    role: 'bodyMedium'
                    color: m3.surfaceVariantOn
                    font.italic: model.label == ''
                    elide: Text.ElideRight
                    maximumLineCount: 2
                    wrapMode: Text.WordWrap
                    lineHeightMode: Text.ProportionalHeight
                    lineHeight: 1.0
                    text: model.label != '' ? model.label : qsTranslate('AddressDelegate', '<no label>')
                }
                GridLayout {
                    Layout.alignment: Qt.AlignTop | Qt.AlignRight
                    visible: delegate._hasBalance || delegate._used
                    columns: labelGrid.columns === 1 && labelGrid._amountsOneLine > delegate._textWidth ? 1 : 2
                    columnSpacing: m3.space8
                    rowSpacing: 0
                    // never cut: it shrinks to fit the row, down to its 100 % size, then wraps (M3AmountText)
                    M3AmountText {
                        id: balanceText
                        sats: true  // the whole bitcoins bold, groups between which it wraps (BR-31)
                        Layout.alignment: Qt.AlignTop | Qt.AlignRight
                        Layout.fillWidth: false
                        Layout.preferredWidth: Math.min(implicitWidth, delegate._textWidth)
                        visible: delegate._hasBalance
                        horizontalAlignment: Qt.AlignRight
                        fit: true
                        role: 'labelLarge'
                        color: m3.surfaceOn
                        unitText: ''
                        amountText: Config.formatSats(model.balance, false) + ' ' + Config.baseUnit
                    }
                    M3Text {
                        id: txText
                        Layout.alignment: Qt.AlignTop | Qt.AlignRight
                        visible: delegate._used
                        role: 'bodySmall'
                        color: m3.surfaceVariantOn
                        // Platurum (BR-23): the word takes the form of the count (ru 1 транзакция / 2 транзакции /
                        // 5 транзакций); the old text 'tx' stays both forms' English, so Electrum's one-form translations
                        // of it are still found (the legacy step of electrum/i18n.py ngettext)
                        text: model.numtx + ' ' + qsTranslate('AddressDelegate', 'tx', 'tx', model.numtx)
                    }
                }
            }
        }
    }
}
