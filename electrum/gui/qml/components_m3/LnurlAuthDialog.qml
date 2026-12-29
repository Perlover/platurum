import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// Platurum (BR-567, plan lnurl-auth v2 D3-D7 + check-2 E6): the login window of a LNURL-auth link (LUD-04) —
// «Log in to <domain>?», the domain largest, two buttons. Opened by PaymentFlow.openLnurlAuth, one window per link:
// its own LnurlAuth object takes the link and the wallet once, on completion (D6), so a second link opens a second
// window and never changes this one. Nothing is signed or sent until the person taps «Log in» (LnurlAuth.login: then
// the authentication of every signing in this app, the key of this domain, ONE request). The answer is shown here:
// OK, the site's reason, or an honest error. The button works only once the window has been on top for a second
// (E6: a window that appears under the person's finger — a link from outside, an NFC tag — cannot take a tap meant
// for something else); it is off again whenever another window is over it, while the app is away from the screen,
// and from the moment the window starts closing (fix round 1: P1, F4).
// The domain is never in the window's header: the header does not scroll, and a long host wrapped there ran under the
// buttons at a large text size (P3). The question, the answer and the domain are in the scrolling content.
// BR-590: no text of the window is larger than the domain (in `failed` the dialog's «Error» title is as large),
// centred under the question (the question names it too, but the
// domain is what the person checks); the title «Error» is only for an answer that went wrong (`failed`: the site or
// the network said no) — a wallet or a link that cannot log in (`refused`) is not an error: no title, an «info» icon.
// BR-599 (plan bip39-auth v2 D6 + check-2 R1): a wallet restored from BIP39 words before 1.3.0 (`refused` with
// LnurlAuth.canEnable) gets «Enable login on sites…»: the words dialog (LnurlAuthWordsDialog.qml) over this window,
// which this window closes when it starts closing itself; the button works only while this window is armed (on top
// for armDelay, not closing — the rule of «Log in»), so a window under the finger or one that fades opens nothing.
// Once the words matched, this window is `ready` and the login goes on as for any wallet.
M3Dialog {
    id: dialog

    property var pi  // the PaymentIdentifier of the login link (type LNURLAUTH), given at creation

    // how long the window must stay on top before «Log in» works (E6)
    readonly property int armDelay: 1000

    readonly property string _state: auth.state
    readonly property bool _asking: _state === 'ready' || _state === 'authorizing' || _state === 'sending'
    readonly property bool _failed: _state === 'failed' || _state === 'refused'
    readonly property bool _refused: _state === 'refused'

    function _question(action, domain) {
        var d = m3.isolated(domain)
        if (action === 'register')
            return qsTranslate('LnurlAuthDialog', 'Create an account at %1?').arg(d)
        if (action === 'link')
            return qsTranslate('LnurlAuthDialog', 'Link this wallet to your account at %1?').arg(d)
        if (action === 'auth')
            return qsTranslate('LnurlAuthDialog', 'Confirm an action at %1?').arg(d)
        return qsTranslate('LnurlAuthDialog', 'Log in to %1?').arg(d)
    }

    function _verb(action) {
        if (action === 'register')
            return qsTranslate('LnurlAuthDialog', 'Create account')
        if (action === 'link')
            return qsTranslate('LnurlAuthDialog', 'Link')
        if (action === 'auth')
            return qsTranslate('LnurlAuthDialog', 'Confirm')
        return qsTranslate('LnurlAuthDialog', 'Log in')
    }

    function _done(action, domain) {
        var d = m3.isolated(domain)
        if (action === 'login')
            return qsTranslate('LnurlAuthDialog', 'Logged in to %1').arg(d)
        return qsTranslate('LnurlAuthDialog', "%1 accepted this wallet's key").arg(d)
    }

    // P3: a short title or none — the domain is in the content (loginQuestion, loginDomain); BR-590: «Error» only when
    // the answer went wrong, never for a wallet or a link that cannot log in
    title: _failed && !_refused ? qsTranslate('WalletMainView', 'Error') : ''
    iconName: _refused ? 'info' : _failed ? 'warning' : 'link'

    onClosed: destroy()

    LnurlAuth {
        id: auth
        Component.onCompleted: auth.load(dialog.pi, Daemon.currentWallet)
        // the authentication of every signing: the wallet's password or biometrics when «Payment authentication» is
        // on, else nothing more than the tap (main.qml handleAuthRequired, method `payment_auth`, no message)
        onAuthRequired: (method, authMessage) => {
            app.handleAuthRequired(auth, method, authMessage)
        }
    }

    // the window closes when the wallet changes under it: its object keeps the wallet it was opened with
    Connections {
        target: Daemon
        function onWalletLoaded() {
            dialog.close()
        }
    }

    // E6: «Log in» is armed once this window has been the top window for armDelay; another window over it disarms
    // it, and its coming back on top starts the delay again. On top: the app in front (F4: away from the screen — another
    // app, the lock screen, the notification shade — nothing is on top), the last of app.activeDialogs (kept by
    // M3DialogBase once a window has opened) AND nothing visible above this window's own item in the popup layer —
    // a window that is still opening (not yet in activeDialogs) already covers this one there
    function _onTop() {
        if (Qt.application.state !== Qt.ApplicationActive)
            return false
        var open = app.activeDialogs || []
        if (open.length === 0 || open[open.length - 1] !== dialog)
            return false
        var item = dialog.background ? dialog.background.parent : null   // the popup's own item
        var layer = item ? item.parent : null                              // the overlay of the window
        if (!layer)
            return false
        var kids = layer.children
        var seen = false
        for (var i = 0; i < kids.length; i++) {
            if (kids[i] === item)
                seen = true
            else if (seen && kids[i].visible)
                return false
        }
        return seen
    }
    property real _topSince: -1
    property bool _closing: false   // from aboutToHide: the close animation still shows the button (P1)
    function _checkTop() {
        if (_closing || !_onTop()) {
            _topSince = -1
            auth.setArmed(false)
            return
        }
        var now = Date.now()
        if (_topSince < 0)
            _topSince = now
        if (now - _topSince >= armDelay)
            auth.setArmed(true)
    }
    Timer {
        interval: 100
        repeat: true
        running: dialog.opened
        triggeredOnStart: true
        onTriggered: dialog._checkTop()
    }
    // a window that starts opening over this one disarms it at once, not at the next tick
    property var _layer: null
    onAboutToShow: {
        _closing = false
        _layer = background && background.parent ? background.parent.parent : null
    }
    Connections {
        target: dialog._layer
        function onChildrenChanged() {
            dialog._checkTop()
        }
    }
    // P1: every close (Cancel, Back, the wallet changed, a tap outside) disarms at its start, and nothing arms it again
    onAboutToHide: {
        _closing = true
        _checkTop()
        if (_words)
            _words.close()
    }

    // BR-599 D6, R1: the words dialog, opened at most once at a time, only from an armed refusal that can enable
    property var _words: null
    function _openWords() {
        if (_closing || _words || !(_refused && auth.canEnable && auth.armed))
            return
        var component = Qt.createComponent(Qt.resolvedUrl('LnurlAuthWordsDialog.qml'))
        var words = component.status === Component.Ready ? component.createObject(app, { auth: auth }) : null
        if (!words) {
            console.log('M3: LnurlAuthWordsDialog unavailable')
            return
        }
        _words = words
        words.closed.connect(function() {
            dialog._words = null
        })
        words.open()
    }
    // F4: leaving the screen disarms at once — not at a tick of the timer, which may not run while the app is away — so
    // the delay counts again from the return, never from the (wall) time the window was on top before
    Connections {
        target: Qt.application
        function onStateChanged() {
            dialog._checkTop()
        }
    }

    contentItem: Flickable {
        id: flick
        implicitHeight: form.implicitHeight
        contentHeight: form.implicitHeight
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: form
            width: flick.width
            spacing: m3.space12

            // the question («Log in to <domain>?», the verb by LUD-04 action), or once the site said OK its answer
            // (P3: here, where it scrolls, not in the fixed header); BR-590: a line smaller than the domain below it
            M3Text {
                objectName: 'loginQuestion'
                Layout.fillWidth: true
                visible: auth.domain !== '' && !dialog._failed
                role: 'titleMedium'
                wrapMode: Text.Wrap
                lineHeightMode: Text.ProportionalHeight
                lineHeight: 1.0
                horizontalAlignment: Text.AlignHCenter
                text: dialog._state === 'done' ? dialog._done(auth.action, auth.domain)
                                               : dialog._question(auth.action, auth.domain)
            }

            // the domain, the window's largest text, centred, as plain text (M3Text): the one domain the key is made
            // for and the request goes to; kept when the site's answer is an error (the reason does not say which site)
            M3Text {
                objectName: 'loginDomain'
                Layout.fillWidth: true
                visible: auth.domain !== ''
                role: 'headlineSmall'
                wrapMode: Text.WrapAnywhere
                horizontalAlignment: Text.AlignHCenter
                text: auth.domain
            }

            M3Text {
                objectName: 'loginNote'
                Layout.fillWidth: true
                visible: dialog._asking
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('LnurlAuthDialog', "The site will know you by a key made from this wallet's seed words for this site only. Nothing is paid.")
            }

            M3Text {
                objectName: 'loginMessage'
                Layout.fillWidth: true
                visible: dialog._failed
                role: 'bodyMedium'
                wrapMode: Text.Wrap
                text: auth.message
            }

            M3BusyIndicator {
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredWidth: 48
                Layout.preferredHeight: 48
                visible: dialog._state === 'sending'
                running: visible
            }
        }
    }

    buttons: [
        M3Button {
            objectName: 'loginButton'
            variant: 'filled'
            visible: dialog._state === 'ready' || dialog._state === 'authorizing'
            enabled: dialog._state === 'ready' && auth.armed
            text: dialog._verb(auth.action)
            onClicked: auth.login()
        },
        M3Button {
            objectName: 'loginEnable'
            variant: 'filled'
            // never wider than the row of buttons (fix round 1, review B-F1): at a large text size, or in a language
            // where the label is long, the label goes on in a second line inside the button instead of leaving the window
            width: Math.min(implicitWidth, parent ? parent.width : implicitWidth)
            visible: dialog._refused && auth.canEnable
            enabled: dialog._refused && auth.canEnable && auth.armed
            text: qsTranslate('LnurlAuthDialog', 'Enable login on sites…')
            onClicked: dialog._openWords()
        },
        M3Button {
            objectName: 'loginCancel'
            variant: 'text'
            // P4: once the one request is under way, closing the window does not stop the login: «Close», not «Cancel»
            text: dialog._state === 'ready' || dialog._state === 'authorizing' ? qsTranslate('main', 'Cancel')
                                                                                : qsTranslate('HelpDialog', 'Close')
            onClicked: dialog.close()
        }
    ]
}
