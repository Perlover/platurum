import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

// One row of the saved invoices (InvoicesPage) or of the payment requests (RequestsPage), a delegate of a
// view over Daemon.currentWallet.invoiceModel / requestModel: reads the roles of qeinvoicelistmodel.py
// through the context property `model`, as the classic delegate does.
// repeats: components/controls/InvoiceDelegate.qml:13-17 (highlight of the current item, getKey), :38-57
// (lightning or on-chain, the on-chain fallback), :59-90 (label: message, else the address of a request;
// amount: empty, 'MAX' or the formatted amount with the base unit), :92-131 (status string and status icon by
// the status 0 / 1 / 3 / 7, fiat value), :142-156 (refresh on unit / fx changes).
// Look: a Material 3 list row (72 high): avatar with the kind (bolt / link, a small link badge for the on-chain
// fallback of a lightning invoice), the label and the amount on the first line, the status with its Material
// Symbol and the fiat value on the second; the current (pressed and held) row in m3.secondaryContainer.
ItemDelegate {
    id: root

    width: ListView.view ? ListView.view.width : implicitWidth
    implicitHeight: Math.max(72, layout.implicitHeight + 2 * m3.space8)

    highlighted: ListView.isCurrentItem

    function getKey() {
        return model.key
    }

    // Platurum (BR-363, plan fiat-show v2 D1, N4): the fiat value of the amount — Python's figure or '', never «No data»;
    // the one writer of the fiat cell's text and the one reason it is shown. A binding: read again on quotesUpdated (the
    // notify of rateKnown, also when the quote dies) and on enabledUpdated. The rate is read again after the figure: a
    // quote that died between the two reads gives '', not the placeholder
    readonly property string _fiat: _fiatOf(model.amount)
    function _fiatOf(a) {
        var v = Daemon.fx.enabled && Daemon.fx.rateKnown && !a.isEmpty && !a.isMax ? Daemon.fx.fiatValue(a, false) : ''
        return Daemon.fx.rateKnown ? v : ''
    }

    // InvoiceDelegate.qml:103-111: unpaid 0, expired 1, paid 3, unconfirmed 7 have an icon, others none
    readonly property int _status: model.status
    readonly property string _statusIconName: _status == 0
        ? 'schedule'
        : _status == 1
            ? 'error'
            : _status == 3
                ? 'check_circle'
                : _status == 7
                    ? 'sync'
                    : ''
    readonly property color _statusColor: _status == 1
        ? m3.error
        : _status == 3
            ? m3.success
            : m3.surfaceVariantOn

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
        color: root.highlighted
            ? m3.secondaryContainer
            : root.down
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

        // kind of the invoice (InvoiceDelegate.qml:38-57)
        Rectangle {
            Layout.alignment: Qt.AlignVCenter
            implicitWidth: 40
            implicitHeight: 40
            radius: 20
            color: model.is_lightning ? m3.tertiaryContainer : m3.primaryContainer
            M3Icon {
                anchors.centerIn: parent
                size: 24
                iconName: model.is_lightning
                    ? 'bolt'
                    : 'link'
                color: model.is_lightning ? m3.tertiaryContainerOn : m3.primaryContainerOn
                // on the coloured circle: one colour
                mono: true
            }
            // the on-chain fallback of a lightning invoice
            Rectangle {
                visible: model.onchain_fallback
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.rightMargin: -2
                anchors.bottomMargin: -2
                width: 20
                height: 20
                radius: 10
                color: m3.primaryContainer
                border.width: 2
                border.color: m3.surface
                M3Icon {
                    anchors.centerIn: parent
                    size: 12
                    iconName: 'link'
                    color: m3.primaryContainerOn
                    // a 12 dp badge on a coloured circle: one colour
                    mono: true
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: 2

            // with a text size above 100 % an amount wider than half the row goes below the message; it shrinks to
            // fit, down to its 100 % size, and is never cut (M3AmountText)
            GridLayout {
                id: messageRow
                Layout.fillWidth: true
                columns: m3.textScale > 1 && amount.implicitWidth > root._textWidth / 2 ? 1 : 2
                columnSpacing: m3.space8
                rowSpacing: 0

                // InvoiceDelegate.qml:61-72: up to two lines, the address (no message) in a smaller font
                M3Text {
                    Layout.fillWidth: true
                    role: model.message ? 'bodyLarge' : 'bodyMedium'
                    text: model.message
                        ? model.message
                        : model.type == 'request'
                            ? model.address
                            : ''
                    elide: Text.ElideRight
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                }

                M3AmountText {
                    id: amount
                    sats: true  // the whole bitcoins bold, groups between which it wraps (BR-31)
                    Layout.alignment: Qt.AlignVCenter | Qt.AlignRight
                    Layout.fillWidth: false
                    Layout.preferredWidth: Math.min(implicitWidth, root._textWidth)
                    horizontalAlignment: Qt.AlignRight
                    fit: true
                    role: 'titleMedium'
                    fontFamily: FixedFont
                    color: m3.surfaceOn
                    unitRole: 'bodyMedium'
                    spacing: m3.space8
                    unitText: model.amount.isEmpty || model.amount.isMax ? '' : Config.baseUnit
                    amountText: model.amount.isEmpty
                        ? ''
                        : model.amount.isMax
                            ? 'MAX'
                            : Config.formatSats(model.amount)
                }
            }

            // the fiat value as the amount above: below the status when it is wider than half the row (text size
            // above 100 %), never cut
            GridLayout {
                id: statusRow
                Layout.fillWidth: true
                columns: m3.textScale > 1 && fiatValue.visible && fiatValue.implicitWidth > root._textWidth / 2 ? 1 : 2
                columnSpacing: m3.space4
                rowSpacing: 0

                RowLayout {
                    Layout.fillWidth: true
                    spacing: m3.space4
                    M3Icon {
                        visible: root._statusIconName !== ''
                        size: 16
                        iconName: root._statusIconName
                        color: root._statusColor
                        // the colour carries the meaning: one colour
                        mono: true
                    }
                    M3Text {
                        Layout.fillWidth: true
                        role: 'bodyMedium'
                        color: root._status == 1 ? m3.error : m3.surfaceVariantOn
                        elide: Text.ElideRight
                        text: model.status_str
                    }
                }
                M3AmountText {
                    id: fiatValue
                    Layout.alignment: Qt.AlignVCenter | Qt.AlignRight
                    Layout.fillWidth: false
                    Layout.preferredWidth: Math.min(implicitWidth, root._textWidth)
                    visible: root._fiat !== ''
                    horizontalAlignment: Qt.AlignRight
                    fit: true
                    role: 'bodySmall'
                    fontFamily: FixedFont
                    color: m3.surfaceVariantOn
                    amountText: root._fiat
                    unitText: Daemon.fx.fiatCurrency
                    showUnit: true
                }
            }
        }
    }

    Connections {
        target: Config
        function onBaseUnitChanged() {
            amount.amountText = model.amount.isEmpty ? '' : Config.formatSats(model.amount)
        }
        function onThousandsSeparatorChanged() {
            amount.amountText = model.amount.isEmpty ? '' : Config.formatSats(model.amount)
        }
    }
}
