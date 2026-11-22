import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

// Input of a transaction (a row of a list, e.g. inside M3ListGroup): "#index", the outpoint (short id), the
// value with its unit; below the address in the fixed font with "(mine)" / "(swap)" / "(accounting)".
// repeats: components/controls/TxInput.qml:8-105 (model, allowClick, idx, the suffix, the value or
// "<unknown amount>", the address or "<address unknown>", its color by kind, the taps: the outpoint opens the
// previous transaction, an address of this wallet opens its details).
// Differences: Material 3 look; the taps open the routes app.routes.txDetails / app.routes.addressDetails
// instead of the classic file URLs; colors of the address kinds are Material 3 roles
// (mine: success, change: tertiary, swap: primary, accounting: secondary) instead of the classic constants.
// Strings keep the translation context of the classic file (qsTranslate('TxInput', ...)).
Item {
    id: root

    property variant model
    property bool allowClick: true
    property int idx: -1

    property string _suffix: model.is_mine || model.is_change
            ? qsTranslate('TxInput', 'mine')
            : model.is_swap
                ? qsTranslate('TxInput', 'swap')
                : model.is_accounting
                    ? qsTranslate('TxInput', 'accounting')
                    : ""

    readonly property color _addressColor: model.is_mine
        ? model.is_change
            ? m3.tertiary
            : m3.success
        : model.is_swap
            ? m3.primary
            : model.is_accounting
                ? m3.secondary
                : m3.surfaceOn

    Layout.fillWidth: true
    implicitHeight: layout.implicitHeight + 2 * m3.space12

    ColumnLayout {
        id: layout
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: m3.space16
        anchors.rightMargin: m3.space16
        anchors.verticalCenter: parent.verticalCenter
        spacing: m3.space4

        // with a text size above 100 % an amount wider than half the row goes below the outpoint; it shrinks to fit,
        // down to its 100 % size, and is never cut (M3AmountText)
        GridLayout {
            id: outpointRow
            Layout.fillWidth: true
            columns: m3.textScale > 1 && valueText.implicitWidth > layout.width / 2 ? 1 : 2
            columnSpacing: m3.space8
            rowSpacing: 0

            RowLayout {
                Layout.fillWidth: true
                spacing: m3.space8
                M3Text {
                    role: 'labelLarge'
                    font.family: FixedFont
                    color: m3.surfaceVariantOn
                    text: '#' + root.idx
                }
                M3Text {
                    Layout.fillWidth: true
                    role: 'bodyMedium'
                    font.family: FixedFont
                    elide: Text.ElideMiddle
                    color: outpointTap.enabled ? m3.primary : m3.surfaceVariantOn
                    text: root.model.short_id
                    TapHandler {
                        id: outpointTap
                        enabled: root.allowClick && Boolean(root.model.prevout_txid) // only set if we have tx
                        onTapped: {
                            app.pushPage(app.routes.txDetails, {
                                txid: root.model.prevout_txid
                            })
                        }
                    }
                }
            }
            M3AmountText {
                id: valueText
                sats: true  // the whole bitcoins bold, groups between which it wraps (BR-31)
                Layout.alignment: Qt.AlignVCenter | Qt.AlignRight
                Layout.fillWidth: false
                Layout.preferredWidth: Math.min(implicitWidth, layout.width)
                horizontalAlignment: Qt.AlignRight
                fit: true
                role: 'bodyMedium'
                fontFamily: FixedFont
                spacing: m3.space8
                amountText: root.model.value != undefined
                    ? Config.formatSats(root.model.value)
                    : '<' + qsTranslate('TxInput', 'unknown amount') + '>'
                unitText: root.model.value != undefined ? Config.baseUnit : ''
            }
        }

        M3Text {
            Layout.fillWidth: true
            role: 'bodyMedium'
            font.family: FixedFont
            wrapMode: Text.WrapAnywhere
            lineHeightMode: Text.ProportionalHeight
            lineHeight: 1.0
            color: root.model.address ? root._addressColor : m3.surfaceVariantOn
            text: root.model.address
                ? root.model.address + (root._suffix ? ' (' + root._suffix + ')' : '')
                : '<' + qsTranslate('TxInput', 'address unknown') + '>'
            TapHandler {
                enabled: root.allowClick && root.model.is_mine
                onTapped: {
                    app.pushPage(app.routes.addressDetails, {
                        address: root.model.address
                    })
                }
            }
        }
    }
}
