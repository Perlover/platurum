import QtQuick
import QtQuick.Layouts

// Platurum (BR-680, track pay-slot): the place above «Pay...» of a payment page (LnurlPayPage, OfferPayPage), in the
// panel below the page's scrolled content: why «Pay...» is off (`reason`), else what will be paid (`label` above
// `amountText`, an amount in the base unit). The page's object decides both (Python); nothing is computed here.
// Its height does not follow what it shows: it is kept for the tallest of the label with one line of the amount and of
// every reason the page can show (`reserve`), measured by hidden texts at this width — so the edge of the scrolled
// content stays where it is while an amount is typed. An amount that needs more (a very large text size) makes the place
// higher; it is never cut.
Item {
    id: root

    property string reason
    property string label
    property string amountText
    property var reserve: []

    Layout.fillWidth: true

    readonly property bool _amountShown: root.reason === ''
    readonly property real _amountLine: m3.textStyle(amount.role).line
    readonly property real _kept: {
        if (root.width <= 0)   // not laid out yet: every word would take a line of its own
            return m3.textStyle(labelText.role).line + root._amountLine
        var h = labelText.implicitHeight + root._amountLine
        for (var i = 0; i < probes.count; i++) {
            var probe = probes.itemAt(i)
            if (probe)
                h = Math.max(h, probe.implicitHeight)
        }
        return h
    }

    implicitHeight: root._amountShown && root.width > 0 ? Math.max(root._kept, block.height) : root._kept

    // the texts the height is kept for. The model is their NUMBER: the array is made anew whenever the page's object
    // changes (on every key typed), and the texts would be made anew with it
    Repeater {
        id: probes
        model: root.reserve.length
        M3Text {
            required property int index
            visible: false
            width: root.width
            role: reasonText.role
            wrapMode: Text.Wrap
            text: root.reserve[index] || ''
        }
    }

    M3Text {
        id: reasonText
        objectName: 'payReason'
        visible: !root._amountShown
        width: root.width
        anchors.verticalCenter: parent.verticalCenter
        role: 'bodySmall'
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        text: root.reason
    }

    Item {
        id: block
        visible: root._amountShown
        width: root.width
        height: labelText.implicitHeight + amount.implicitHeight
        anchors.verticalCenter: parent.verticalCenter
        M3Text {
            id: labelText
            objectName: 'payAmountLabel'
            width: root.width
            role: 'bodySmall'
            wrapMode: Text.Wrap
            color: m3.surfaceVariantOn
            text: root.label
        }
        M3AmountText {
            id: amount
            objectName: 'payAmount'
            anchors.top: labelText.bottom
            width: root.width
            role: 'bodyLarge'
            fit: true
            sats: true
            amountText: root.amountText
        }
    }
}
