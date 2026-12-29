import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

import "controls"

// "Open Wallet" of the Material 3 GUI: the password of a wallet that requires one (app.openWalletDialog, created by
// main.qml showOpenWalletDialog with name, path, isStartup).
// repeats: components/OpenWalletDialog.qml:10-143 (the properties name, path, isStartup,
// _invalidPassword, _unlockClicked; the two texts of the notice; the password field: a change of the text enables
// Unlock and clears the error, Enter unlocks; "Invalid Password" after a failed unlock; unlock() disables Unlock and
// loads the wallet with the password; maybeUnlockAnyOtherWallet() and the conditions of the fallback; on
// Daemon.walletRequiresPassword: the fallback, else the error and the focus back in the field; on Daemon.walletLoaded:
// close; the focus in the field at start).
// Look: an M3Dialog without icon; the notice as text (the classic info box), the
// password as M3PasswordField with "Invalid Password" as its error text, text buttons "Cancel" (doReject(): the same
// as the Android back button and the tap outside, closePolicy of the base) and
// "Unlock". It lives in app.keyboardFreeZone (the base), so it stays above the keyboard.
// Platurum (BR-778): while biometrics are on, a button under the field starts the fingerprint prompt again; what was typed
// stays, also after a cancel.
// Strings carried over keep the translation context of OpenWalletDialog.qml.
M3Dialog {
    id: openwalletdialog

    property string name
    property string path
    property bool isStartup

    property bool _invalidPassword: false
    property bool _unlockClicked: false

    title: qsTranslate('OpenWalletDialog', 'Open Wallet')

    focus: true

    // Platurum (BR-778): the password stored under the biometrics did not open this wallet: no button for it any more
    property bool storedRefused: false
    property bool _storedTried: false  // the load that runs is with that password, not with the typed one
    property alias passwordField: password

    // never past the free zone (keyboard included): the content scrolls instead, as in PasswordDialog.qml
    height: Math.min(implicitHeight, parent
        ? parent.height - 2 * (app.keyboardFreeZone.state != 'visible'
            ? m3.space24 + Math.max(app.statusBarHeight, app.navigationBarHeight)
            : m3.space8 + app.statusBarHeight)
        : implicitHeight)

    contentItem: Flickable {
        id: flick
        implicitHeight: rootLayout.implicitHeight
        contentHeight: rootLayout.implicitHeight
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds
        // its own rule (_showField), not M3KeyboardFollower's: that one keeps a room under the field and pushed the notice, the
        // name of the wallet in it, out of a window that has place for all
        readonly property bool scrollsToFocusItself: true
        onHeightChanged: openwalletdialog._showField()
        onContentHeightChanged: openwalletdialog._showField()
        ScrollIndicator.vertical: ScrollIndicator { }

        ColumnLayout {
            id: rootLayout
            width: flick.width
            spacing: m3.space16

            M3Text {
                id: notice
                objectName: 'openWalletNotice'
                Layout.fillWidth: true
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: (Daemon.singlePasswordEnabled || isStartup) && !openwalletdialog.storedRefused
                    ? qsTranslate('OpenWalletDialog', 'Please enter password')
                    // the name is a file's name, anyone's words: escaped, only the sentence's own <b> is markup
                    : qsTranslate('OpenWalletDialog', 'Wallet <b>%1</b> requires password to unlock').arg(m3.styledText(name))
                textFormat: Text.RichText
            }

            M3PasswordField {
                id: password
                Layout.fillWidth: true
                label: qsTranslate('OpenWalletDialog', 'Password')
                onHeightChanged: openwalletdialog._showField()   // the error line, laid out after the content has grown
                errorText: _invalidPassword && _unlockClicked ? qsTranslate('OpenWalletDialog', 'Invalid Password') : ''

                onTextChanged: {
                    unlockButton.enabled = true
                    _unlockClicked = false
                    _invalidPassword = false
                }
                onAccepted: {
                    unlock()
                }
            }

            // Platurum (BR-778): the way back to the fingerprint. A long label wraps, the button grows (as in UnusedAppCard.qml)
            M3Button {
                id: fingerButton
                objectName: 'openWalletBiometrics'
                Layout.fillWidth: true
                variant: 'tonal'
                visible: Biometrics.isAvailable && Biometrics.isEnabled && !openwalletdialog.storedRefused
                enabled: app._pendingBiometricAuth === null && !Daemon.loading
                text: qsTranslate('Preferences', 'Biometric authentication')
                size: Math.max(40, fingerLabel.implicitHeight + 2 * m3.space8)
                contentItem: M3Text {
                    id: fingerLabel
                    objectName: 'openWalletBiometricsLabel'
                    role: 'labelLarge'
                    color: fingerButton._fg
                    wrapMode: Text.Wrap
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    text: fingerButton.text
                }
                onClicked: app.unlockDialogWithBiometrics(openwalletdialog)
            }
        }
    }

    buttons: [
        M3Button {
            id: unlockButton
            variant: 'text'
            text: qsTranslate('OpenWalletDialog', 'Unlock')
            onClicked: {
                unlock()
            }
        },
        M3Button {
            variant: 'text'
            text: qsTranslate('Wizard', 'Cancel')
            onClicked: openwalletdialog.doReject()
        }
    ]

    function unlock() {
        unlockButton.enabled = false
        _unlockClicked = true
        _storedTried = false
        Daemon.loadWallet(openwalletdialog.path, password.text)
    }

    // Platurum (BR-778): scrolls only as far as the field with the focus is seen whole, with the error line under it when both
    // fit (as _showFocusedField of PasswordDialog.qml)
    function _showField() {
        if (!password.field.activeFocus || flick.height <= 0)
            return
        var top = password.field.mapToItem(rootLayout, 0, 0).y
        var bottom = top + (password.height <= flick.height ? password.height : password.field.height)
        if (top < flick.contentY)
            flick.contentY = Math.max(0, Math.min(top, Math.max(top - m3.space12, bottom - flick.height)))
        else if (bottom > flick.contentY + flick.height)
            flick.contentY = Math.min(bottom - flick.height, Math.max(0, flick.contentHeight - flick.height))
    }

    Connections {
        target: password.field
        function onActiveFocusChanged() { openwalletdialog._showField() }
    }

    // Platurum (BR-778): main.qml loads the wallet with the stored password now (the finger was accepted)
    function storedPasswordTried() {
        _storedTried = true
    }

    function maybeUnlockAnyOtherWallet() {
        // try to open any other wallet with the password the user entered, hack to improve ux for
        // users with non-unified wallet password.
        // we should only fall back to opening a random wallet if:
        // - the user did not select a specific wallet, otherwise this is confusing
        // - there can be more than one password, otherwise this scan would be pointless
        if (Daemon.availableWallets.rowCount() <= 1 || password.text === '') {
            return false
        }
        if (Config.walletDidUseSinglePassword) {
            // the last time the wallet was unlocked all wallets used the same password.
            // trying to decrypt all of them now is most probably useless.
            return false
        }
        if (!openwalletdialog.isStartup) {
            return false  // this dialog got opened because the user clicked on a specific wallet
        }
        let wallet_paths = Daemon.getWalletsUnlockableWithPassword(password.text)
        if (wallet_paths && wallet_paths.length > 0) {
            console.log('could not unlock recent wallet, falling back to: ' + wallet_paths[0])
            Daemon.loadWallet(wallet_paths[0], password.text)
            return true
        }
        return false
    }

    Connections {
        target: Daemon
        function onWalletRequiresPassword() {
            if (_storedTried) {
                // the typed text was not tried: neither «Invalid Password» nor other wallets with it
                _storedTried = false
                storedRefused = true
                password.field.forceActiveFocus()
                return
            }
            if (maybeUnlockAnyOtherWallet()) {
                password.text = ''  // reset pw so we cannot end up in a loop
                return
            }
            console.log('invalid password')
            _invalidPassword = true
            password.field.forceActiveFocus()
        }
        function onWalletLoaded() {
            openwalletdialog.close()
        }
    }

    Component.onCompleted: {
        password.field.forceActiveFocus()
    }
}
