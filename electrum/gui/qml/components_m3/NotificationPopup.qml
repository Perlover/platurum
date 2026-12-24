import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// Notification of the Material 3 GUI: a snackbar, the instance `notificationPopup` in main.qml,
// shown by AppController.onUserNotify and by a payment that succeeded or failed.
// repeats: components/NotificationPopup.qml:7-115 (the API: show(wallet_name, message), message,
// wallet_name; shown for 5 s, a new show() replaces the text; the wallet name only when it is not the current
// wallet; clicks on it do not reach the page below; an Item of the window, not a Popup, so it is not in
// app.activeDialogs and the back button does not close it).
// Differences: at the bottom of the window, on m3.inverseSurface, above the system navigation bar
// (app.navigationBarHeight, while the keyboard is hidden) and above what the page on top keeps at its bottom
// (M3Page.bottomRowsHeight, BR-715: a row of buttons, the bottom navigation of the wallet root), plus m3.space8, so
// that a page's buttons take their first tap while it is shown; with the on-screen keyboard open it never covers the
// field being typed into (_place); the text is `message`, the wallet name a labelSmall
// line above it; it slides up and fades in instead of the classic drop-down from the top.
// A new show() restarts the 5 s (closetimer.restart()): the classic calls start(), which does nothing on a running
// Timer, so there a second notification is hidden 5 s after the FIRST one. A tap on the snackbar hides it at once
// (the classic only swallows the tap; here the snackbar lies over the content of a page).
// Platurum (BR-656, track pay-notice): showPaymentSucceeded() shows nothing while the payment's own page is on top — the
// page of that invoice (its green «Paid!» status, and a service's reply in its own block) or the offer page that paid it
// (its green «Payment succeeded»): that page is the one notice, and its bottom buttons stay free at once. Left, the
// payment is told by the snackbar below, once.
// Platurum (BR-193, design lnurl-success v2 §10 + §15 p.1, plan D9'): showPaymentSucceeded() — a payment whose service
// sent a reply, while the page of that invoice is not on top: a second line «Message / Link / Code from <domain>» and
// «Show»; then a tap anywhere on it opens the payment page, a sideways swipe (past 30 % of its width) only hides it, a
// shorter drag returns it; 5 s as every snackbar. Only such a snackbar can be swiped: a plain one hides on a tap, as
// before. The swipe moves an offset (`_dx`), reset by the next show (not during the fade-out). «Show» belongs to the
// wallet it was shown for: another wallet opened meanwhile, a tap only hides it.
Item {
    id: root

    property string message
    property string wallet_name
    property string line           // the second line of a snackbar with an action
    property var _onShow: null     // its action (a function), null for a plain snackbar
    property real _dx: 0           // the sideways offset of a swipe
    readonly property bool _hasAction: _onShow !== null
    property bool _hide: true

    // the bottom of the free content area: the window content without the top app bar and the keyboard
    readonly property real _bottom: Math.min(parent ? parent.height : 0,
        app.keyboardFreeZone.height - (app.header ? app.header.height : 0))
    // what the page on top keeps at its bottom: its buttons, the bottom navigation of the wallet root
    readonly property real _pageRows: app.stack.currentItem && app.stack.currentItem.bottomRowsHeight
        ? app.stack.currentItem.bottomRowsHeight : 0
    readonly property bool _keyboardOpen: app.keyboardFreeZone.state === 'visible'
    readonly property real _bottomOffset: (_keyboardOpen ? 0 : app.navigationBarHeight)
        + _pageRows
        + m3.space8

    readonly property bool _showWallet: root.wallet_name !== ''
        && !(Daemon.currentWallet && root.wallet_name == Daemon.currentWallet.name)

    height: snackbar.height
    // the bottom edge: it moves animated while the notice is shown, at once while it is not (a new height moves the top)
    property real _edge: _place(height)
    property real _slide: _hide ? m3.space16 : 0
    y: _edge - height + _slide
    z: 100
    visible: opacity > 0
    opacity: _hide ? 0 : 1

    Behavior on opacity { NumberAnimation { duration: 200; easing.type: Easing.OutQuad } }
    Behavior on _slide { NumberAnimation { duration: 200; easing.type: Easing.OutQuad } }
    Behavior on _edge {
        enabled: root.visible && !root._hide
        NumberAnimation { duration: 200; easing.type: Easing.OutQuad }
    }

    // With the on-screen keyboard open: the field being typed into (the part in view, with what it keeps in view under
    // it: M3AmountField's badge) and the page's main button, top and bottom in the parent's coordinates; empty at -1.
    property real _fieldTop: -1
    property real _fieldBottom: -1
    property real _mainTop: -1
    property real _mainBottom: -1

    // Platurum (BR-715, review F1): the bottom edge of a notice as high as `h`. Above the page's rows; when it would
    // cover the field there: above the field; when that does not fit under the top bar: at the bottom, over the page's
    // last buttons, unless that covers the field or the main button; then between the two, when it fits there; then above
    // the field with smaller gaps; else at the very bottom, or lower when the field reaches down there — over the main
    // button, never over the field.
    // (Never above the free content area: where the rows and a long message do not both fit, it covers the rows.)
    function _place(h) {
        var aboveRows = Math.max(m3.space8, _bottom - _bottomOffset - h) + h
        if (!_keyboardOpen || _fieldBottom <= _fieldTop || aboveRows - h >= _fieldBottom || aboveRows <= _fieldTop - m3.space8)
            return aboveRows
        if (_fieldTop - m3.space8 - h >= m3.space8)
            return _fieldTop - m3.space8
        var low = _bottom - m3.space8
        var overMain = _mainBottom > _mainTop && low > _mainTop && low - h < _mainBottom
        if (low - h >= _fieldBottom && !overMain)
            return low
        if (_mainBottom > _mainTop && _mainTop - _fieldBottom >= h)
            return _mainTop - Math.min(m3.space8, (_mainTop - _fieldBottom - h) / 2)
        if (_fieldTop >= h)
            return _fieldTop - Math.min(m3.space8, (_fieldTop - h) / 2)
        return Math.max(_bottom, _fieldBottom + h)
    }

    // the field and the main button as they are now. Not while a press is held (M3KeyboardZone.held): the press takes
    // the focus from the field, and nothing moves under the finger. A notice that is about to come (`coming`) looks all the
    // same: it is not there yet to move, and the last look may be of another field, or of none
    function _look(coming) {
        if (app.keyboardFreeZone.held === true && !coming)
            return
        var page = app.stack.currentItem
        var field = _keyboardOpen && page ? _typedInto(app.activeFocusItem, page) : null
        _fieldTop = field ? field.top : -1
        _fieldBottom = field ? field.bottom : -1
        var main = field && page.mainButton && page.mainButton.visible ? page.mainButton : null
        _mainTop = main ? main.mapToItem(root.parent, 0, 0).y : -1
        _mainBottom = main ? main.mapToItem(root.parent, 0, main.height).y : -1
    }

    // the part in view of the editable `item` of `page`; null when there is none
    function _typedInto(item, page) {
        if (!item || item.cursorRectangle === undefined || item.inputMethodHints === undefined || item.readOnly === true)
            return null
        var top = item.mapToItem(root.parent, 0, 0).y
        var bottom = item.mapToItem(root.parent, 0, item.height).y
        for (var p = item.parent; p && p !== page; p = p.parent) {
            var kept = p.keptInViewBelow
            if (kept && kept.visible === true)
                bottom = Math.max(bottom, kept.mapToItem(root.parent, 0, kept.height).y)
            if (p.contentY !== undefined && p.flicking !== undefined) {  // cut by the Flickable it is in
                top = Math.max(top, p.mapToItem(root.parent, 0, 0).y)
                bottom = Math.min(bottom, p.mapToItem(root.parent, 0, p.height).y)
            }
        }
        return p === page && bottom > top ? { top: top, bottom: bottom } : null
    }

    // the keyboard, the focus, a scroll, the page's rows: whatever moves them is followed at the next frame
    FrameAnimation {
        running: root._keyboardOpen && !root._hide
        onTriggered: root._look(false)
    }
    on_KeyboardOpenChanged: _look(false)

    function show(wallet_name, message) {
        root.line = ''
        root._onShow = null
        _show(wallet_name, message)
    }

    function _show(wallet_name, message) {
        root.wallet_name = wallet_name
        root.message = message
        root._dx = 0
        _look(root._hide)
        root._hide = false
        closetimer.restart()
    }

    // Platurum (BR-193, plan D9'): `header` = QEWallet.successActionHeader(key) ({} or {kind, domain}); `message` is the
    // caller's «Payment succeeded» (main.qml, its translation context). Plain when there is no reply.
    // BR-656: nothing while the payment's own page is on top (paymentPageOnTop)
    function showPaymentSucceeded(wallet_name, key, header, message) {
        if (paymentPageOnTop(key))
            return
        var kind = header && header.kind ? header.kind : ''
        if (kind === '') {
            show(wallet_name, message)
            return
        }
        var domain = header.domain ? header.domain : ''
        root.line = kind === 'message'
            ? qsTranslate('SuccessAction', 'Message from %1').arg(domain)
            : kind === 'url'
                ? qsTranslate('SuccessAction', 'Link from %1').arg(domain)
                : qsTranslate('SuccessAction', 'Code from %1').arg(domain)
        root._onShow = function() {
            // the payment page reads the CURRENT wallet's history: «Show» belongs to the wallet the snackbar was shown
            // for, and after a switch to another one the tap only hides it (review B-7)
            if (!Daemon.currentWallet || Daemon.currentWallet.name !== wallet_name)
                return
            app.pushPage(app.routes.lightningPaymentDetails, { 'key': key })
        }
        _show(wallet_name, message)
    }

    // BR-656: is the page of the payment `key` on top of the stack — the page of that invoice (not one an edit replaced:
    // `superseded`), or the offer page whose press paid it (OfferPayPage.paysKey), or (BR-676) the LNURL-pay page whose
    // press paid it (LnurlPayPage.paysKey)? It shows the outcome itself, in green
    function paymentPageOnTop(key) {
        var top = app.stack.currentItem
        if (!top)
            return false
        if (top.m3InvoicePage === true)
            return top.superseded !== true && !!top.invoice && top.invoice.key === key
        if (top.m3OfferPayPage === true || top.m3LnurlPayPage === true)
            return top.paysKey(key) === true
        return false
    }

    Rectangle {
        id: snackbar
        readonly property int margin: m3.space16
        width: Math.min(600, root.width - 2 * margin)
        x: (root.width - width) / 2 + root._dx
        height: layout.implicitHeight + 2 * m3.space12
        radius: m3.radiusXS
        color: m3.inverseSurface

        // capture all clicks; a tap hides the snackbar; with an action the tap is the action, and a sideways swipe hides
        // it without the action
        MouseArea {
            id: touch
            objectName: 'snackbarTouch'
            anchors.fill: parent
            enabled: !root._hide
            preventStealing: root._hasAction
            property real _pressX: 0
            property bool _dragging: false
            onPressed: (mouse) => {
                _pressX = mapToItem(root, mouse.x, 0).x
                _dragging = false
            }
            onPositionChanged: (mouse) => {
                if (!root._hasAction)
                    return
                var d = mapToItem(root, mouse.x, 0).x - _pressX
                if (!_dragging && Math.abs(d) > Qt.styleHints.startDragDistance)
                    _dragging = true
                if (_dragging)
                    root._dx = d
            }
            onReleased: {
                if (!_dragging)
                    return
                if (Math.abs(root._dx) > 0.3 * snackbar.width) {
                    closetimer.stop()
                    root._hide = true
                } else {
                    root._dx = 0
                }
            }
            onClicked: {
                if (_dragging)
                    return
                closetimer.stop()
                var action = root._onShow
                root._hide = true
                if (action)
                    action()
            }
        }

        RowLayout {
            id: layout
            x: m3.space16
            y: m3.space12
            width: parent.width - 2 * m3.space16
            spacing: m3.space12

            ColumnLayout {
                Layout.fillWidth: true
                spacing: m3.space4

                M3Text {
                    Layout.fillWidth: true
                    visible: root._showWallet
                    role: 'labelSmall'
                    color: m3.inversePrimary
                    elide: Text.ElideRight
                    text: root.wallet_name
                }

                M3Text {
                    Layout.fillWidth: true
                    role: 'bodyMedium'
                    color: m3.inverseSurfaceOn
                    wrapMode: Text.Wrap
                    lineHeightMode: Text.ProportionalHeight
                    lineHeight: 1.0
                    text: root.message
                }

                M3Text {
                    objectName: 'snackbarLine'
                    Layout.fillWidth: true
                    visible: root._hasAction && root.line !== ''
                    role: 'bodyMedium'
                    color: m3.inverseSurfaceOn
                    wrapMode: Text.Wrap
                    lineHeightMode: Text.ProportionalHeight
                    lineHeight: 1.0
                    text: root.line
                }
            }

            M3Text {
                objectName: 'snackbarShow'
                Layout.alignment: Qt.AlignVCenter
                visible: root._hasAction
                role: 'labelLarge'
                color: m3.inversePrimary
                text: qsTranslate('SuccessAction', 'Show')
            }
        }
    }

    Timer {
        id: closetimer
        interval: 5000
        repeat: false
        onTriggered: _hide = true
    }
}
