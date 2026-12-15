import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// Platurum (BR-599, plan bip39-auth v2 D6 + check-2 R2): «Enable login on sites» — the one-time entry of the BIP39 seed
// words (and the BIP39 passphrase, if any) of a wallet restored from them before 1.3.0, so that it can log in to sites
// (LNURL-auth, LUD-05). Opened by the login window (LnurlAuthDialog.qml) from its refusal, given that window's LnurlAuth
// object (`auth`); it never outlives that window: the login window closes it when it starts closing itself.
// Two steps: «words» — the seed field typed with the app's seed keyboard (as the restore's WCHaveSeed; the restore's
// own messages under it — the words are accepted whatever they say, the account key decides), «Next»; «passphrase» —
// one optional field on the system keyboard (the hints and the label of the restore's WCEnterExt, where the person
// typed it as custom words), «Back», «Enable login».
// «Enable login» calls auth.enable(words, passphrase): the words and the passphrase are checked against the wallet's
// account key; only a match stores the wallet's login key, and the window of the login becomes ready. The outcome is
// read from the object's state (`ready`), never from an empty answer alone (R2): no match -> «Nothing was saved», the
// fields kept for a fix; any failure -> «Nothing was changed».
// The window is secure (no screenshot, no picture in the recent apps) while it is shown; its fields are cleared when
// it starts closing, and from then on no tap does anything (E6); it closes when the wallet changes.
M3FullScreenDialog {
    id: root

    property QtObject auth  // the login window's LnurlAuth, given at creation

    property string step: 'words'   // 'words' | 'passphrase'
    property string message: ''     // the sentence of the last «Enable login» that did not enable
    property string _wordsMessage: ''
    property bool _closing: false

    title: qsTranslate('LnurlAuthWordsDialog', 'Enable login on sites')

    function next() {
        if (_closing || step !== 'words' || seedtext.text.trim() === '')
            return
        message = ''
        step = 'passphrase'
    }

    function back() {
        if (_closing || step !== 'passphrase')
            return
        message = ''
        step = 'words'
    }

    function enableLogin() {
        if (_closing || step !== 'passphrase' || !auth)
            return
        var answer = auth.enable(seedtext.text, passphraseField.text)
        if (answer === '' && auth.state === 'ready') {
            _clear()
            close()
        } else {
            message = answer
        }
    }

    function _clear() {
        seedtext.text = ''
        passphraseField.text = ''
        _wordsMessage = ''
        message = ''
    }

    onAboutToShow: _closing = false
    onAboutToHide: {
        _closing = true
        _clear()
    }
    onClosed: destroy()

    Binding {
        target: AppController
        property: 'secureWindow'
        when: root.visible  // as ImportAddressesKeysDialog: several secure windows may stack
        value: true
    }

    Connections {
        target: Daemon
        function onWalletLoaded() {
            root.close()
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Flickable {
            id: flick
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentHeight: content.implicitHeight + 2 * m3.space16
            interactive: height < contentHeight
            boundsBehavior: Flickable.StopAtBounds

            ColumnLayout {
                id: content
                readonly property int margin: m3.screenMargin(root.width)
                x: Math.max(margin, (flick.width - width) / 2)
                y: m3.space16
                width: Math.min(m3.maxContentWidth, flick.width - 2 * margin)
                spacing: m3.space16

                M3Text {
                    objectName: 'wordsIntro'
                    Layout.fillWidth: true
                    role: 'bodyLarge'
                    wrapMode: Text.Wrap
                    text: root.step === 'words'
                          ? qsTranslate('LnurlAuthWordsDialog', 'Enter the BIP39 seed words this wallet was restored from.')
                          : qsTranslate('LnurlAuthWordsDialog', 'If the wallet was restored with a BIP39 passphrase, enter it. Otherwise leave the field empty.')
                }

                M3SeedField {
                    id: seedtext
                    objectName: 'wordsField'
                    Layout.fillWidth: true
                    visible: root.step === 'words'
                    placeholderText: qsTranslate('WCHaveSeed', 'Enter your seed')
                    indicatorValid: false
                    indicatorText: root._wordsMessage
                    onTextChanged: {
                        root._wordsMessage = ''
                        wordsTimer.restart()
                    }
                }

                M3TextField {
                    id: passphraseField
                    objectName: 'passphraseField'
                    Layout.fillWidth: true
                    visible: root.step === 'passphrase'
                    // named as the restore named this field (WCEnterExt: the seed's custom words), fix round 1, B-N4
                    label: qsTranslate('WCEnterExt', 'Enter your custom word(s)')
                    inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                    onTextChanged: root.message = ''
                }

                M3Text {
                    objectName: 'wordsOutcome'
                    Layout.fillWidth: true
                    visible: root.step === 'passphrase' && root.message !== ''
                    role: 'bodyMedium'
                    color: m3.error
                    wrapMode: Text.Wrap
                    text: root.message
                }

                M3Text {
                    objectName: 'wordsNote'
                    Layout.fillWidth: true
                    role: 'bodyMedium'
                    color: m3.surfaceVariantOn
                    wrapMode: Text.Wrap
                    text: qsTranslate('LnurlAuthWordsDialog', "The words and the passphrase are checked against this wallet's keys and are not kept. The wallet keeps only a key for logging in to sites.")
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: buttonRow.implicitHeight + 2 * m3.space16
            color: m3.surface

            RowLayout {
                id: buttonRow
                readonly property int margin: m3.screenMargin(root.width)
                x: Math.max(margin, (parent.width - width) / 2)
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(m3.maxContentWidth, parent.width - 2 * margin)
                spacing: m3.space8

                M3Button {
                    objectName: 'wordsBack'
                    visible: root.step === 'passphrase'
                    variant: 'text'
                    enabled: !root._closing
                    text: qsTranslate('Wizard', 'Back')
                    onClicked: root.back()
                }
                Item {
                    Layout.fillWidth: true
                }
                // «Next» and «Enable login» never wider than what the row leaves them (fix round 1, review B-F1): at a
                // large text size, or in a language where the label is long, it ends with «…» inside the button
                // instead of leaving the screen; otherwise as wide as the label asks, at the row's end. The cap is
                // rounded up to a whole pixel (review 2, R-1): the row puts the button at a whole pixel, so a cap with
                // a fraction would be cut back by up to 1 px and a label that fits would lose letters
                M3Button {
                    objectName: 'wordsNext'
                    Layout.fillWidth: true
                    Layout.maximumWidth: Math.ceil(implicitWidth)
                    visible: root.step === 'words'
                    variant: 'filled'
                    enabled: !root._closing && seedtext.text.trim() !== ''
                    text: qsTranslate('Wizard', 'Next')
                    onClicked: root.next()
                }
                M3Button {
                    objectName: 'wordsEnable'
                    Layout.fillWidth: true
                    Layout.maximumWidth: Math.ceil(implicitWidth)
                    visible: root.step === 'passphrase'
                    variant: 'filled'
                    enabled: !root._closing
                    text: qsTranslate('LnurlAuthWordsDialog', 'Enable login')
                    onClicked: root.enableLogin()
                }
            }
        }

        M3SeedKeyboard {
            Layout.fillWidth: true
            visible: root.step === 'words'
            target: seedtext
            keyHeight: root.height < 640 ? 40 : 48
        }
    }

    Timer {
        id: wordsTimer
        interval: 500
        repeat: false
        onTriggered: root._wordsMessage = root.auth ? root.auth.wordsMessage(seedtext.text) : ''
    }
}
