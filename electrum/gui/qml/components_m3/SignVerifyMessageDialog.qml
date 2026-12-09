import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// Sign/Verify Message of the Material 3 GUI (factory app.signVerifyMessageDialog in main.qml: from the overflow menu
// of the wallet and from the address details, with `address`). A full-screen dialog.
// repeats: components/SignVerifyMessageDialog.qml:10-253: the API (`address`, open(); the result of a
// check in the enum Check), the address check (Bitcoin.isAddress, Daemon.currentWallet.isAddressMine), address,
// message and signature with their paste buttons (AppController.clipboardToText) and the share dialogs of the
// message and the signature (app.genericShareDialog with text_qr; Platurum, BR-197: and qrEncoded, so the QR code draws
// the text exactly as typed — a line break, «%», «#» — through the exact provider), the check result reset on every
// edit, Sign (when the wallet can sign, enabled for an address of this wallet; the wallet answers with messageSigned) and Verify
// (enabled for a valid address and a signature; Daemon.verifyMessage), the error handlers of the wallet and the
// daemon, the address set on completion. Only the look differs: the check result colors the signature box
// (successContainer / errorContainer) and its label (success / error).
// Strings keep the translation context of the classic file (qsTranslate('SignVerifyMessageDialog', ...)).
M3FullScreenDialog {
    id: dialog

    enum Check {
        Unknown,
        Valid,
        Invalid
    }

    property string address

    property bool _addressValid: false
    property bool _addressMine: false
    property int _verified: SignVerifyMessageDialog.Check.Unknown

    title: qsTranslate('SignVerifyMessageDialog', 'Sign/Verify Message')
    // BR-407: the title takes more lines instead of ending with «…» (a large text size, a long translation)
    titleWraps: true

    // BR-407: the label of the two buttons below — their icon beside a text that takes more lines instead of ending
    // with «…» (M3Button's own label is one line, cut). The buttons stand one above the other first (`buttons`), so a
    // label wraps only when a word is wider than the whole button
    component WrappingButtonLabel: Item {
        id: wl
        required property M3Button button
        readonly property real _gap: 8
        readonly property real _pairWidth: icon.implicitWidth + _gap + label.width
        readonly property real _pairX: (width - _pairWidth) / 2
        implicitWidth: icon.implicitWidth + _gap + label.implicitWidth
        implicitHeight: Math.max(icon.implicitHeight, label.implicitHeight)

        M3Icon {
            id: icon
            // (as M3IconLabel: the icon on whole pixels; after the text when the button is mirrored)
            x: Math.round(wl.button.mirrored ? wl._pairX + label.width + wl._gap : wl._pairX)
            y: Math.round((wl.height - implicitHeight) / 2)
            iconName: wl.button.iconName
            size: 18
            color: wl.button._fg
            mono: wl.button.iconMono
        }
        Text {
            id: label
            x: wl.button.mirrored ? wl._pairX : wl._pairX + icon.implicitWidth + wl._gap
            y: (wl.height - height) / 2
            width: Math.min(implicitWidth, Math.max(0, wl.width - icon.implicitWidth - wl._gap))
            text: wl.button.text
            font: wl.button.font
            color: wl.button._fg
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
    }

    function validateAddress() {
        // TODO: not all types of addresses are valid (e.g. p2wsh)
        _addressValid = bitcoin.isAddress(addressField.text)
        _addressMine = Daemon.currentWallet.isAddressMine(addressField.text)
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Flickable {
            id: flickable
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentHeight: content.implicitHeight + 2 * m3.space16
            interactive: height < contentHeight
            boundsBehavior: Flickable.StopAtBounds

            ColumnLayout {
                id: content
                readonly property int margin: m3.screenMargin(dialog.width)
                x: Math.max(margin, (flickable.width - width) / 2)
                y: m3.space16
                width: Math.min(m3.maxContentWidth, flickable.width - 2 * margin)
                spacing: m3.space8

                // --- address (SignVerifyMessageDialog.qml:50-74) ---
                RowLayout {
                    Layout.fillWidth: true
                    spacing: m3.space4

                    M3TextField {
                        id: addressField
                        Layout.fillWidth: true
                        label: qsTranslate('SignVerifyMessageDialog', 'Address')
                        field.font.family: FixedFont
                        onTextChanged: {
                            validateAddress()
                            _verified = SignVerifyMessageDialog.Check.Unknown
                        }
                    }
                    M3IconButton {
                        Layout.alignment: Qt.AlignTop
                        tooltip: qsTr('Paste')
                        iconName: 'content_paste'
                        onClicked: {
                            addressField.text = AppController.clipboardToText()
                        }
                    }
                }

                // --- message (SignVerifyMessageDialog.qml:76-117) ---
                // a section header built by hand (titleSmall in primary, no paddings): as wide as its text, never wider
                // than the column; a text too long for it wraps onto the next lines, never cut (×3 on 360 dp, BR-385)
                M3Text {
                    Layout.topMargin: m3.space8
                    Layout.maximumWidth: content.width
                    role: 'titleSmall'
                    color: m3.primary
                    wrapMode: Text.Wrap
                    text: qsTranslate('SignVerifyMessageDialog', 'Message')
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: m3.space4

                    M3TextArea {
                        id: plaintext
                        Layout.fillWidth: true
                        Layout.preferredHeight: Math.max(120, fontMetrics.lineSpacing * 6 + 2 * m3.space8)
                        font.family: FixedFont
                        wrapMode: TextInput.Wrap
                        onTextChanged: _verified = SignVerifyMessageDialog.Check.Unknown
                    }
                    ColumnLayout {
                        Layout.alignment: Qt.AlignTop
                        spacing: 0
                        M3IconButton {
                            tooltip: qsTr('Paste')
                            iconName: 'content_paste'
                            onClicked: {
                                plaintext.text = AppController.clipboardToText()
                            }
                        }
                        M3IconButton {
                            tooltip: qsTr('Share')
                            iconName: 'share'
                            enabled: plaintext.text
                            opacity: enabled ? 1 : m3.disabledContentOpacity
                            onClicked: {
                                var dialog = app.genericShareDialog.createObject(app, {
                                    title: qsTranslate('SignVerifyMessageDialog', 'Message'),
                                    text_qr: plaintext.text,
                                    qrEncoded: true   // BR-197: the QR draws the message exactly (line breaks, «%»)
                                })
                                dialog.open()
                            }
                        }
                    }
                }

                // --- signature (SignVerifyMessageDialog.qml:119-179) ---
                // the header and the verdict side by side while both fit on one line; when they do not (a long word at
                // ×3 on 360 dp), the verdict goes under the header — the header never squeezed to a letter a line.
                // The layout gives the verdict its width rounded up to a whole pixel and the header the rest, so the
                // widths are compared rounded up: a fraction of a pixel short would break the header's word.
                // Both wrap, never cut (BR-385)
                GridLayout {
                    id: signatureRow
                    Layout.fillWidth: true
                    Layout.topMargin: m3.space8
                    columns: !verdictLabel.visible
                        || Math.ceil(signatureHeader.implicitWidth) + columnSpacing
                            + Math.ceil(verdictLabel.implicitWidth) <= width ? 2 : 1
                    M3Text {
                        id: signatureHeader
                        Layout.fillWidth: true
                        role: 'titleSmall'
                        color: m3.primary
                        wrapMode: Text.Wrap
                        text: qsTranslate('SignVerifyMessageDialog', 'Signature')
                    }
                    M3Text {
                        id: verdictLabel
                        Layout.alignment: Qt.AlignRight
                        Layout.maximumWidth: signatureRow.width
                        visible: _verified != SignVerifyMessageDialog.Check.Unknown
                        role: 'labelLarge'
                        wrapMode: Text.Wrap
                        text: _verified == SignVerifyMessageDialog.Check.Valid
                            ? qsTranslate('SignVerifyMessageDialog', 'Valid!')
                            : qsTranslate('SignVerifyMessageDialog', 'Invalid!')
                        color: _verified == SignVerifyMessageDialog.Check.Valid
                            ? m3.success
                            : m3.error
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: m3.space4

                    M3TextArea {
                        id: signature
                        Layout.fillWidth: true
                        Layout.maximumHeight: fontMetrics.lineSpacing * 4 + topPadding + m3.space4 + m3.space8
                        Layout.minimumHeight: fontMetrics.lineSpacing * 4 + topPadding + m3.space4 + m3.space8
                        font.family: FixedFont
                        wrapMode: TextInput.Wrap
                        inputMethodHints: Qt.ImhNoPredictiveText
                        errorText: _verified == SignVerifyMessageDialog.Check.Invalid ? ' ' : ''

                        background: Rectangle {
                            radius: m3.radiusXS
                            color: _verified == SignVerifyMessageDialog.Check.Unknown
                                ? 'transparent'
                                : _verified == SignVerifyMessageDialog.Check.Valid
                                    ? m3.successContainer
                                    : m3.errorContainer
                        }
                        onTextChanged: _verified = SignVerifyMessageDialog.Check.Unknown
                    }
                    ColumnLayout {
                        Layout.alignment: Qt.AlignTop
                        spacing: 0
                        M3IconButton {
                            tooltip: qsTr('Paste')
                            iconName: 'content_paste'
                            onClicked: {
                                signature.text = AppController.clipboardToText()
                            }
                        }
                        M3IconButton {
                            tooltip: qsTr('Share')
                            iconName: 'share'
                            enabled: signature.text
                            opacity: enabled ? 1 : m3.disabledContentOpacity
                            onClicked: {
                                var dialog = app.genericShareDialog.createObject(app, {
                                    title: qsTranslate('SignVerifyMessageDialog', 'Message signature'),
                                    text_qr: signature.text,
                                    qrEncoded: true   // BR-197: as the message
                                })
                                dialog.open()
                            }
                        }
                    }
                }
            }
        }

        // --- Sign and Verify (SignVerifyMessageDialog.qml:182-210): below the content ---
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: buttons.implicitHeight + 2 * m3.space16
            color: m3.surface

            // BR-407: side by side while both labels fit in their half; one above the other when not
            GridLayout {
                id: buttons
                readonly property int margin: m3.screenMargin(dialog.width)
                x: Math.max(margin, (parent.width - width) / 2)
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(m3.maxContentWidth, parent.width - 2 * margin)
                columnSpacing: m3.space8
                rowSpacing: m3.space8
                columns: signButton.visible
                    && Math.max(Math.ceil(signButton.implicitWidth), Math.ceil(verifyButton.implicitWidth))
                        <= (width - columnSpacing) / 2 ? 2 : 1

                M3Button {
                    id: signButton
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    variant: 'filled'
                    size: 56
                    text: qsTranslate('SignVerifyMessageDialog', 'Sign')
                    visible: Daemon.currentWallet.canSignMessage
                    enabled: _addressMine
                    iconName: 'draw'
                    contentItem: WrappingButtonLabel { button: signButton }
                    onClicked: {
                        Daemon.currentWallet.signMessage(addressField.text, plaintext.text)
                        // emits messageSigned(sig)
                    }
                }
                M3Button {
                    id: verifyButton
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    variant: Daemon.currentWallet.canSignMessage ? 'tonal' : 'filled'
                    size: 56
                    enabled: _addressValid && signature.text
                    text: qsTranslate('SignVerifyMessageDialog', 'Verify')
                    iconName: 'verified_user'
                    contentItem: WrappingButtonLabel { button: verifyButton }
                    onClicked: {
                        var result = Daemon.verifyMessage(addressField.text, plaintext.text, signature.text)
                        _verified = result
                            ? SignVerifyMessageDialog.Check.Valid
                            : SignVerifyMessageDialog.Check.Invalid
                    }
                }
            }
        }
    }

    Connections {
        target: Daemon.currentWallet
        function onMessageSigned(sig) {
            signature.text = sig
        }
        function onSignMessageError(error) {
            var dialog = app.messageDialog.createObject(app, {
                title: qsTranslate('SignVerifyMessageDialog', 'Error'),
                iconName: 'warning',
                text: error
            })
            dialog.open()
        }
    }

    Connections {
        target: Daemon
        function onVerifyMessageError(error) {
            var dialog = app.messageDialog.createObject(app, {
                title: qsTranslate('SignVerifyMessageDialog', 'Error'),
                iconName: 'warning',
                text: error
            })
            dialog.open()
        }
    }

    Component.onCompleted: {
        addressField.text = address
    }

    Bitcoin {
        id: bitcoin
    }

    FontMetrics {
        id: fontMetrics
        font: signature.font
    }
}
