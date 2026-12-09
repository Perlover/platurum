import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

// Platurum (BR-193, design lnurl-success v2 §5, plan D8/D8'): the reply a service sent with a Lightning-address / LNURL
// payment, shown after the payment — on the invoice page under its status card and on the payment page under the
// amount. `reply` is the map of lnurl.success_action_view (QEInvoice.successAction, QELnPaymentDetails.successAction):
// kind 'message' | 'url' | 'aes' ('' or missing: the block is hidden), domain, description, text, qr, openable, url,
// foreignHost, failed, preimage.
// A header «Message / Link / Code from <domain>» (our words; the domain is the one the user typed), then the service's
// words as plain text, each content with ONE icon at the right edge: the QR code in the share dialog (title = the
// header, the QR draws exactly the text shown: qrEncoded), or, for a text over the QR limit, a copy icon that copies at
// once. A link is shown whole in the fixed font; «Open» only by its button and only for a link the app opens (else a
// line says so); a link to a host that is not the service's gets a warning ABOVE it. An aes text that could not be
// decrypted: a line saying so and the proof of payment (the preimage) with its QR. Strings: context 'SuccessAction'.
Item {
    id: root

    property var reply: ({})

    readonly property string kind: reply && reply.kind ? reply.kind : ''
    readonly property string domain: reply && reply.domain ? reply.domain : ''
    readonly property string header: kind === 'message'
        ? qsTranslate('SuccessAction', 'Message from %1').arg(domain)
        : kind === 'url'
            ? qsTranslate('SuccessAction', 'Link from %1').arg(domain)
            : kind === 'aes'
                ? qsTranslate('SuccessAction', 'Code from %1').arg(domain)
                : ''
    readonly property string _text: reply && reply.text ? reply.text : ''
    readonly property string _description: reply && reply.description ? reply.description : ''
    readonly property bool _failed: kind === 'aes' && reply.failed === true

    visible: kind !== ''
    Layout.fillWidth: true
    implicitWidth: column.implicitWidth
    implicitHeight: visible ? column.implicitHeight : 0

    // the link on the screen only: a break may come after / ? & = (zero-width spaces, never in the QR or the clipboard)
    function _breakable(link) {
        return link.replace(/([\/?&=])/g, '$1​')
    }

    function openQr(content) {
        var dialog = app.genericShareDialog.createObject(app, { title: root.header, text: content, qrEncoded: true })
        dialog.open()
        return dialog
    }

    function copyNow(item, content) {
        AppController.textToClipboard(content)
        toaster.show(item, qsTranslate('GenericShareDialog', 'Copied!'))
    }

    // the one icon of a content: its QR code, or (over the QR limit) copy at once
    component ContentButton: M3IconButton {
        property string content
        property bool fits: true
        Layout.alignment: Qt.AlignVCenter
        iconName: fits ? 'qr_code' : 'content_copy'
        tooltip: fits ? qsTranslate('SuccessAction', 'QR code') : qsTranslate('GenericShareDialog', 'Copy')
        onClicked: fits ? root.openQr(content) : root.copyNow(this, content)
    }

    ColumnLayout {
        id: column
        width: parent.width
        spacing: m3.space8

        M3SectionHeader {
            objectName: 'replyHeader'
            Layout.fillWidth: true
            Layout.bottomMargin: -m3.space8
            flushStart: true
            elide: Text.ElideNone
            wrapMode: Text.Wrap
            text: root.header
        }

        // a link to another host: said before the link and its button are seen
        M3InfoText {
            objectName: 'replyWarning'
            Layout.fillWidth: true
            visible: root.kind === 'url' && !!root.reply.foreignHost
            iconStyle: M3InfoText.IconStyle.Warn
            compact: true
            textFormat: Text.PlainText
            text: visible ? qsTranslate('SuccessAction', 'The link leads to %1, not to %2.')
                                .arg(root.reply.foreignHost).arg(root.domain) : ''
        }

        M3ListGroup {
            Layout.fillWidth: true

            // --- the content: the message, the link, the decrypted code ---
            Item {
                objectName: 'replyContent'
                Layout.fillWidth: true
                visible: !root._failed
                implicitHeight: Math.max(56, contentRow.implicitHeight + 2 * m3.space8)

                RowLayout {
                    id: contentRow
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.leftMargin: m3.space16
                    anchors.rightMargin: m3.space4
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: m3.space8

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2

                        M3Text {
                            objectName: 'replyDescription'
                            Layout.fillWidth: true
                            visible: root._description !== ''
                            role: 'bodySmall'
                            color: m3.surfaceVariantOn
                            wrapMode: Text.Wrap
                            lineHeightMode: Text.ProportionalHeight
                            lineHeight: 1.0
                            text: root._description
                        }
                        M3Text {
                            objectName: 'replyText'
                            Layout.fillWidth: true
                            role: 'bodyLarge'
                            font.family: root.kind === 'message' ? caption.font.family : FixedFont
                            wrapMode: root.kind === 'message' ? Text.Wrap : Text.WrapAtWordBoundaryOrAnywhere
                            lineHeightMode: Text.ProportionalHeight
                            lineHeight: 1.0
                            text: root.kind === 'url' ? root._breakable(root._text) : root._text
                        }
                        // the link's own row under it (the link has the whole width): «Open» (only for a link the app
                        // opens) or the line why not, and the QR icon at the right edge, where the other kinds have it
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.topMargin: m3.space4
                            visible: root.kind === 'url'
                            spacing: m3.space8
                            M3Text {
                                objectName: 'replyNoOpen'
                                Layout.fillWidth: true
                                visible: root.reply.openable !== true
                                role: 'bodyMedium'
                                color: m3.surfaceVariantOn
                                wrapMode: Text.Wrap
                                text: qsTranslate('SuccessAction', 'The app does not open such links.')
                            }
                            Item {
                                Layout.fillWidth: true
                                visible: root.reply.openable === true
                            }
                            M3Button {
                                objectName: 'replyOpen'
                                visible: root.reply.openable === true
                                variant: 'tonal'
                                iconName: 'open_in_new'
                                text: qsTranslate('SuccessAction', 'Open')
                                onClicked: Qt.openUrlExternally(root.reply.url)
                            }
                            ContentButton {
                                objectName: 'replyLinkQr'
                                content: root._text
                                fits: root.reply.qr !== false
                            }
                        }
                    }

                    ContentButton {
                        objectName: 'replyQr'
                        visible: root.kind !== 'url'
                        content: root._text
                        fits: root.reply.qr !== false
                    }
                }
            }

            // --- an aes text that could not be decrypted ---
            Item {
                objectName: 'replyFailed'
                Layout.fillWidth: true
                visible: root._failed
                implicitHeight: Math.max(56, failedColumn.implicitHeight + 2 * m3.space8)

                ColumnLayout {
                    id: failedColumn
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.leftMargin: m3.space16
                    anchors.rightMargin: m3.space16
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 2

                    M3Text {
                        Layout.fillWidth: true
                        visible: root._description !== ''
                        role: 'bodySmall'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        text: root._description
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: m3.space8
                        M3Icon {
                            Layout.alignment: Qt.AlignTop
                            iconName: 'warning'
                            size: 20
                        }
                        M3Text {
                            objectName: 'replyFailedText'
                            Layout.fillWidth: true
                            role: 'bodyLarge'
                            wrapMode: Text.Wrap
                            text: qsTranslate('SuccessAction', 'Could not decrypt what the service sent.')
                        }
                    }
                }
            }
            Item {
                objectName: 'replyProof'
                Layout.fillWidth: true
                visible: root._failed && !!root.reply.preimage
                implicitHeight: Math.max(56, proofRow.implicitHeight + 2 * m3.space8)

                RowLayout {
                    id: proofRow
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.leftMargin: m3.space16
                    anchors.rightMargin: m3.space4
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: m3.space8

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        M3Text {
                            Layout.fillWidth: true
                            role: 'bodySmall'
                            color: m3.surfaceVariantOn
                            wrapMode: Text.Wrap
                            text: qsTranslate('SuccessAction', 'Proof of payment')
                        }
                        M3Text {
                            objectName: 'replyProofText'
                            Layout.fillWidth: true
                            role: 'bodyLarge'
                            font.family: FixedFont
                            wrapMode: Text.WrapAnywhere
                            text: root.reply && root.reply.preimage ? root.reply.preimage : ''
                        }
                    }
                    ContentButton {
                        objectName: 'replyProofQr'
                        content: root.reply && root.reply.preimage ? root.reply.preimage : ''
                    }
                }
            }
        }
    }

    // the default family of a label, to switch back from the fixed font
    M3Text { id: caption; visible: false }

    M3Toaster {
        id: toaster
    }
}
