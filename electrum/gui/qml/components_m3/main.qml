import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Basic
import QtQuick.Controls.Material
import QtQuick.Window

import QtQml

import org.electrum 1.0

import "controls"

// Window of the Material 3 GUI, the only root the mobile app loads (Platurum: ElectrumGui._load_main_qml reads no
// style setting; the classic components/main.qml stays in the tree for merges and is never loaded).
// Everything non-visual is carried over verbatim from components/main.qml @ 4f36c4489: the `app`
// contract the classic screens rely on (stack, keyboardFreeZone, infobanner, dialog factories,
// activeDialogs, ...), the handlers of Daemon / Biometrics / AppController / Config, authentication,
// startup and onClosing. Differences from the original are marked with `// M3:`.
// The window keeps the classic dark theme (as components/main.qml); Material 3 pages and popups set their
// own (light or dark) theme from `m3` (M3Theme.qml).
ApplicationWindow
{
    id: app

    visible: false // initial value

    readonly property int statusBarHeight: AppController ? AppController.getStatusBarHeight() : 0
    readonly property int navigationBarHeight: AppController ? AppController.getNavigationBarHeight() : 0

    // dimensions ignored on android
    width: 480
    height: 800

    // Platurum (BR-138): Arabic and Persian read right to left — the whole interface is the mirror image of the English
    // one (anchors, rows, layouts, alignments, every page and popup below the window), decided at the start of the
    // process from the app's language (Config.layoutRightToLeft); what Qt does not mirror by itself is mirrored where it
    // is drawn, by the item's own LayoutMirroring.enabled
    LayoutMirroring.enabled: Config.layoutRightToLeft
    LayoutMirroring.childrenInherit: true

    Material.theme: Material.Dark
    Material.primary: Material.Indigo
    Material.accent: Material.LightBlue
    font.pixelSize: m3theme.scaled(15)  // M3: repeats components/Constants.qml fontSizeMedium; follows the text scale

    // M3: Material 3 theme (color roles, type scale, shapes)
    property QtObject m3: m3theme
    // Platurum: the only place that writes these two (M3Theme says what they mean); without AppController.desktop, false both
    M3Theme {
        id: m3theme
        desktop: AppController ? AppController.desktop === true : false
        wide: desktop && app.width >= 840 * textScale
    }

    // M3: routes, one URL per page that Material 3 code opens (M3Routes.qml); open them with pushPage/loadPage
    property QtObject routes: m3routes
    M3Routes { id: m3routes }

    // M3: the message when a Material 3 screen could not be opened (its file does not load, or its page could not be
    // created; the details are in the log). There is no classic screen to fall back to (Platurum: the classic
    // interface is gone), so the message only says so. One message at a time.
    property var _screenErrorDialog: null
    function showScreenError() {
        if (_screenErrorDialog)
            return _screenErrorDialog
        var dialog = app.messageDialog.createObject(app, {
            title: qsTr('Screen unavailable'),
            iconName: 'warning',
            text: qsTr('This screen could not be opened (details in the log).')
        })
        _screenErrorDialog = dialog
        dialog.closed.connect(function() {
            app._screenErrorDialog = null
        })
        dialog.open()
        return dialog
    }

    // M3: the ready component of the page at `url`; when it cannot be loaded, null, the error in the log and the
    // message of showScreenError. The stack only gets ready components (stackPage).
    function loadPage(url) {
        var component = Qt.createComponent(url)
        if (component.status === Component.Ready)
            return component
        console.log('M3: cannot load ' + url + ': ' + component.errorString())
        showScreenError()
        return null
    }

    // M3: puts the page of the ready `component` with `properties` on the stack: pushed, or in place of `target`
    // (StackView.replace: `target` and the pages above it); `component` may also be a page made by makePage (its
    // properties are set already). Returns the page, and calls `done(page)` when given;
    // returns null when there is no page yet (`failed()` is called when given, if the page could not be created):
    // - the page could not be created: StackView then leaves an empty element on top and keeps drawing the
    //   half-made page and a replaced one (measured on Qt 6.10): the empty elements are taken off, those leftovers
    //   hidden, the error logged and showScreenError shown;
    // - the stack refused it: StackView refuses an operation asked while it completes a push (e.g. from
    //   Component.onCompleted of the page it is pushing), returns nothing and stays as it was. That is no broken
    //   screen: no message; the operation is asked once more after the current event (Qt.callLater), and `done`
    //   gets the page then.
    // In a wide window (Platurum) the page of `target` may stay and another make room: DesktopShell.targetFor
    function stackPage(component, properties, target, done, failed, _retry) {
        if (app.shell)
            target = app.shell.targetFor(component, target ? target : null)
        var made = _madeEntry(component)
        var name = made ? String(component) : component.url
        var props = made ? {} : (properties ? properties : {})
        var before = []
        for (var i = 0; i < mainStackView.depth; i++)
            before.push(mainStackView.get(i))
        if (target && before.indexOf(target) < 0) {
            console.log('M3: ' + name + ' not shown: the page it was to replace is gone')
            _dropMadePage(component)
            return null
        }
        var children = []
        for (var c = 0; c < mainStackView.children.length; c++)
            children.push(mainStackView.children[c])

        // (in the right pane of a wide window a page does not slide in)
        var page = m3.wide
            ? target
                ? mainStackView.replace(target, component, props, StackView.Immediate)
                : mainStackView.push(component, props, StackView.Immediate)
            : target
                ? mainStackView.replace(target, component, props)
                : mainStackView.push(component, props)

        var depth = mainStackView.depth
        if (made || (depth > 0 && mainStackView.get(depth - 1) !== null)) {
            if (page) {
                if (made)
                    made.placed = true
                if (done)
                    done(page)
                return page
            }
            if (_retry) {
                console.log('M3: the stack refused ' + name + ' again, not shown')
                _dropMadePage(component)
            } else {
                console.log('M3: the stack is busy, ' + name + ' is asked again after this event')
                Qt.callLater(function() {
                    app.stackPage(component, properties, target, done, failed, true)
                })
            }
            return null
        }

        console.log('M3: cannot create the page of ' + component.url + ' (see the error above)')
        while (mainStackView.depth > 1 && mainStackView.get(mainStackView.depth - 1) === null)
            mainStackView.pop(StackView.Immediate)
        if (mainStackView.depth === 1 && mainStackView.get(0) === null)
            mainStackView.clear(StackView.Immediate)
        var kept = []
        for (var k = 0; k < mainStackView.depth; k++)
            kept.push(mainStackView.get(k))
        for (var h = 0; h < mainStackView.children.length; h++) {
            var child = mainStackView.children[h]
            if (kept.indexOf(child) < 0 && (children.indexOf(child) < 0 || before.indexOf(child) >= 0))
                child.visible = false
        }
        showScreenError()
        if (failed)
            failed()
        return null
    }

    // M3: the page of the ready `component` made with `properties` before it goes on the stack, for a page that
    // takes the place of another one (stackPage with `target`): StackView.replace takes the target off the stack
    // before it creates the new page, so a page that cannot be created would take the page on top with it (e.g.
    // SendPage with the input). Returns the page (hidden until stackPage shows it), or null when it cannot be created
    // (the error in the log, showScreenError; nothing on the stack changed).
    // StackView destroys only the pages it made itself: a made page is destroyed here when it has been on the stack
    // and has left it (after the transition), or when stackPage does not show it.
    property var _madePages: []
    function makePage(component, properties) {
        var page = component.createObject(mainStackView, Object.assign({}, properties ? properties : {}, { visible: false }))
        if (!page) {
            console.log('M3: cannot create the page of ' + component.url + ' (see the error above)')
            showScreenError()
            return null
        }
        _madePages.push({ page: page, placed: false })
        return page
    }
    function _madeEntry(item) {
        for (var i = 0; i < _madePages.length; i++)
            if (_madePages[i].page === item)
                return _madePages[i]
        return null
    }
    function _dropMadePage(item) {
        var entry = _madeEntry(item)
        if (!entry)
            return
        _madePages.splice(_madePages.indexOf(entry), 1)
        item.destroy()
    }
    function _dropMadePages() {
        if (mainStackView.busy)
            return
        var onStack = []
        for (var i = 0; i < mainStackView.depth; i++)
            onStack.push(mainStackView.get(i))
        _madePages = _madePages.filter(function(entry) {
            if (!entry.page)
                return false  // destroyed already (with the window)
            if (!entry.placed || onStack.indexOf(entry.page) >= 0)
                return true
            entry.page.destroy()
            return false
        })
    }

    // M3: pushes the page at `url` (a route) with `properties`; returns the page, or null when no page
    // was shown (stackPage; the stack is then unchanged)
    function pushPage(url, properties) {
        var component = loadPage(url)
        if (!component)
            return null
        return stackPage(component, properties)
    }

    // M3: as pushPage, in place of the page above the root (pages opened from the overflow menu, the tabs and the
    // chips replace each other instead of piling up)
    function pushPageOnRoot(url) {
        var component = loadPage(url)
        if (!component)
            return null
        if (m3.wide) {  // all its callers are beside the pages: the section, its menu
            app.shell.source = 'list'
            return stackPage(component, {})
        }
        return stackPage(component, {}, mainStackView.depth > 1 ? mainStackView.get(1) : null)
    }

    // the page on top closes, asked by the person: the arrow of the top bar, «back»; on a computer also Esc
    function closePage() {
        if (app.shell)
            app.shell.closePage()
        else
            mainStackView.pop()
    }

    property alias stack: mainStackView
    property alias keyboardFreeZone: _keyboardFreeZone
    // Platurum: where the right pane is, in the window's coordinates: for what stands over it or beside it (a dialog, a
    // sheet). While the window has one pane, all of the window
    readonly property rect pane: m3.wide && app.shell ? app.shell.pane : Qt.rect(0, 0, app.width, app.height)
    // Platurum: the panes of a wide window and what else only a computer has (desktop/DesktopShell.qml); null on a phone
    readonly property var shell: _shellLoader.item
    property alias infobanner: _infobanner
    property color _navigationBarBackgroundColor: 'transparent'

    property string pendingIntent: ""
    // intent-replay: the payment flow has consumed the link (it empties pendingIntent): the app's inbox of links
    // keeps it no longer (a link taken but never consumed comes back after the process dies)
    onPendingIntentChanged: {
        if (!pendingIntent)
            AppController.linkShown()
    }

    property variant activeDialogs: []

    property var _exceptionDialog

    property var pluginobjects: ({})

    // M3: the classic appMenu and wallet menu are replaced by one overflow menu (the overflow button of the top
    // app bar); nothing outside main.qml calls appMenu/openAppMenu.
    readonly property bool _m3WalletRoot: mainStackView.depth > 0 && mainStackView.get(0)
        && mainStackView.get(0).m3WalletRoot === true
        && Daemon.currentWallet != null

    // M3: items taken from the classic menus keep the translation context of their classic file
    // (qsTr takes it from the file name).
    M3Menu {
        id: m3Menu

        // bindings: the menu sets its width from its items when it opens
        // (BR-138: at the left in the mirrored app, where the bar's end is)
        // (in a wide window at the end of the section's bar, whose button opens it)
        x: (m3.wide ? app.shell.listX : 0)
            + (m3.rtl ? m3.space8 : (m3.wide ? app.shell.listWidth : app.width) - m3Menu.width - m3.space8)
        y: (m3.wide ? app.shell.listBarHeight : toolbar.height) - m3.space8

        // on a computer two more: the backup of the channels after the lists of the wallet, «Quit» at the end
        Component.onCompleted: {
            if (!m3.desktop)
                return
            m3Menu.insertItem(5, _backupItem.createObject(m3Menu.contentItem))
            m3Menu.addItem(_menuLine.createObject(m3Menu.contentItem))
            m3Menu.addItem(_quitItem.createObject(m3Menu.contentItem))
            for (var i = 0; i < m3Menu.count; i++)
                if (m3Menu.itemAt(i).text)
                    m3Menu.itemAt(i).height = Qt.binding(function() { return m3Menu._entryHeight })
        }
        // there: a low window has them all under the button, lower than a finger needs, down to the line of their text
        readonly property real _entryHeight: {
            var entries = 0
            var room = app.height - y - m3.space8 - topPadding - bottomPadding
            for (var i = 0; i < count; i++) {
                if (itemAt(i).text)
                    entries++
                else
                    room -= itemAt(i).height
            }
            return Math.max(m3.textStyle('bodyLarge').line + m3.space4, Math.min(48, Math.floor(room / entries)))
        }

        function openPage(url) {
            app.pushPageOnRoot(url)  // M3: a route (app.routes)
        }

        MenuItem {
            text: qsTranslate('Wallets', 'Wallets')
            // as "Other wallets" in the classic wallet menu: not on the Wallets page itself
            enabled: !(mainStackView.currentItem && mainStackView.currentItem.objectName === 'Wallets')
            onTriggered: m3Menu.openPage(app.routes.wallets)
        }
        MenuItem {
            text: qsTranslate('WalletMainView', 'Wallet details')
            enabled: app._m3WalletRoot
            onTriggered: m3Menu.openPage(app.routes.walletDetails)
        }
        MenuItem {
            text: qsTranslate('WalletMainView', 'Addresses/Coins')
            enabled: app._m3WalletRoot
            onTriggered: m3Menu.openPage(app.routes.addresses)
        }
        MenuItem {
            text: qsTr('Invoices')
            enabled: app._m3WalletRoot
            onTriggered: m3Menu.openPage(app.routes.invoices)
        }
        MenuItem {
            text: qsTr('Requests')
            enabled: app._m3WalletRoot
            onTriggered: {
                Daemon.currentWallet.deleteExpiredRequests()
                m3Menu.openPage(app.routes.receiveRequests)
            }
        }
        MenuItem {
            text: app._m3WalletRoot && !Daemon.currentWallet.canSignMessage
                ? qsTranslate('WalletMainView', 'Verify Message')
                : qsTranslate('WalletMainView', 'Sign/Verify Message')
            enabled: app._m3WalletRoot
            onTriggered: {
                var dialog = app.signVerifyMessageDialog.createObject(app)
                dialog.open()
            }
        }
        MenuItem {
            text: qsTranslate('WalletMainView', 'Sweep key(s)')
            enabled: app._m3WalletRoot
            onTriggered: mainStackView.get(0).startSweep()
        }
        MenuSeparator {}
        MenuItem {
            text: qsTr('Network')
            onTriggered: m3Menu.openPage(app.routes.networkOverview)
        }
        MenuItem {
            // M3: the Material 3 settings: the Settings tab on the root of a wallet, else the settings page
            text: qsTranslate('WalletMainView', 'Settings')
            onTriggered: {
                if (app._m3WalletRoot && m3.wide)
                    app.shell.openSection(3)
                else if (app._m3WalletRoot)
                    mainStackView.get(0).currentTab = 3
                else
                    m3Menu.openPage(app.routes.preferences)
            }
        }
        MenuItem {
            text: qsTr('About')
            onTriggered: m3Menu.openPage(app.routes.about)
        }
    }
    Component {
        id: _backupItem
        MenuItem {
            objectName: 'menuChannelBackup'
            text: qsTranslate('ChannelBackup', 'Channel backup')
            enabled: app._m3WalletRoot && Daemon.currentWallet.isLightning
            onTriggered: m3Menu.openPage(app.routes.channelBackup)
        }
    }
    Component {
        id: _menuLine
        MenuSeparator {}
    }
    Component {
        id: _quitItem
        MenuItem {
            objectName: 'menuQuit'
            text: qsTr('Quit')
            onTriggered: app.askToQuit()
        }
    }

    function openM3Menu() {
        m3Menu.open()
    }

    // M3: Material 3 top app bar for every page: back arrow on pushed
    // pages, title of the current page (or the wallet name, as the classic header), overflow menu
    // on the root of the stack.
    header: M3TopAppBar {
        id: toolbar

        // Platurum: in a wide window this is the bar of the right pane (the section has its own, with the overflow
        // menu); while nothing is open there, it names what rests in the pane
        readonly property bool _resting: m3.wide && app.shell !== null && app.shell.resting
        readonly property var page: _resting ? null : mainStackView.currentItem
        x: app.pane.x
        width: app.pane.width

        showBack: mainStackView.depth > 1
        title: _resting ? app.shell.restTitle : page && page.title
            ? page.title
            : Daemon.currentWallet ? Daemon.currentWallet.name : ''
        subtitle: page && 'subtitle' in page && page.subtitle ? page.subtitle : ''
        // M3: actions of the current page: icon buttons the page lists in its `m3Actions`
        actions: page && page.m3Actions ? page.m3Actions : []
        showOverflow: !m3.wide && mainStackView.depth <= 1 && !(page && page.hideOverflow === true)

        onBackClicked: app.closePage()
        onOverflowClicked: app.openM3Menu()
    }

    Loader {
        id: _shellLoader
        active: m3.desktop
        source: 'desktop/DesktopShell.qml'
    }

    ColumnLayout {
        // (app.pane is in the coordinates of the window; the parent leaves out what the system keeps at its sides)
        x: m3.wide ? app.pane.x - parent.x : 0
        width: m3.wide ? app.pane.width : parent.width
        height: _keyboardFreeZone.height - header.height
        spacing: 0

        // M3: Material 3 banner with the API of the classic InfoBanner
        M3Banner {
            id: _infobanner
            Layout.fillWidth: true
        }

        StackView {
            id: mainStackView
            Layout.fillHeight: true
            Layout.fillWidth: true
            clip: m3.wide  // a page that slides out of the pane is not seen over the section

            initialItem: Component {
                Wallets {}
            }

            function getRoot() {
                return mainStackView.get(0)
            }
            function pushOnRoot(item) {
                if (mainStackView.depth > 1) {
                    mainStackView.replace(mainStackView.get(1), item)
                } else {
                    mainStackView.push(item)
                }
            }
            // M3: screens pass bare file names (Wallets.qml: 'WalletMainView.qml', PaymentFlow after
            // a wallet was deleted: 'Wallets.qml'); they resolve relative to components_m3/. A root that cannot be
            // loaded leaves the stack as it is (app.loadPage shows the message); a root whose page cannot be created
            // leaves the Wallets page as the root (app.stackPage shows the message).
            function replaceRoot(item_url, _retry) {
                var component = app.loadPage(Qt.resolvedUrl(item_url))
                if (!component)
                    return
                mainStackView.clear()
                if (mainStackView.depth > 0) {
                    // the stack refused the clear (as in stackPage: asked while it completes a push): the whole
                    // replacement once more after this event (a repeat of the push alone would pile the root up)
                    if (_retry) {
                        console.log('M3: the stack refused ' + item_url + ' again, not shown')
                    } else {
                        console.log('M3: the stack is busy, ' + item_url + ' is asked again after this event')
                        Qt.callLater(function() { mainStackView.replaceRoot(item_url, true) })
                    }
                    return
                }
                app.stackPage(component, {}, null, null, function() {
                    if (item_url !== 'Wallets.qml' && mainStackView.depth === 0)
                        replaceRoot('Wallets.qml')
                })
            }
            // M3: the strip below (one owner of navigationBarHeight; Material 3 pages do not pad for
            // it themselves) takes the color of the page on top, as a live binding (theme switch).
            // A classic page draws its own dark color while the Material 3 theme is dark; in the
            // light theme the system navigation bar icons are dark (styleHints.colorScheme, see
            // M3Theme), so the strip is light too, or the back/home buttons would vanish.
            function updateStylingFromItem(item) {
                _navigationBarBackgroundColor = Qt.binding(function() {
                    if (item && item.m3Page === true)
                        return item.navigationBarBackgroundColor
                    if (!m3.dark)
                        return m3.surfaceContainer
                    return item && 'navigationBarBackgroundColor' in item
                        ? item.navigationBarBackgroundColor
                        : 'transparent'
                })
            }
            onCurrentItemChanged: {
                updateStylingFromItem(currentItem)
                Qt.callLater(app._dropMadePages)
            }
            // M3: the pages made by app.makePage that left the stack are destroyed when the transition is over
            onBusyChanged: {
                if (!busy)
                    app._dropMadePages()
            }
        }

        // Add bottom padding for navigation bar on Android when UI is edge-to-edge
        Item {
            visible: app.navigationBarHeight > 0 && _keyboardFreeZone.state != 'visible'
            Layout.fillWidth: true
            Layout.preferredHeight: app.navigationBarHeight

            Rectangle { anchors.fill: parent; color: _navigationBarBackgroundColor }
        }
    }

    Timer {
        id: coverTimer
        interval: 10
        onTriggered: {
            app.visible = true
            cover.opacity = 0
        }
    }

    Rectangle {
        id: cover
        parent: Overlay.overlay
        anchors.fill: parent

        z: 1000
        // Platurum: the brand blue of the launch screen (contrib/android/p4a_hook.py), so the start goes
        // blue splash -> blue cover -> fade into the app (upstream: 'black'). The splash stays over the window until
        // its first frame (qeapp.LaunchSplash), so the window's surface is not seen before Qt has drawn it. When the
        // watcher removes the splash without a frame (its bound ran out, or the watch failed), the surface can show
        // black until Qt's first frame.
        color: '#36618E'

        Behavior on opacity {
            enabled: AppController ? AppController.isAndroid() : false
            NumberAnimation {
                duration: 1000
                easing.type: Easing.OutQuad;
            }
        }
    }

    // Item as first child in Overlay that adjusts its size to the available screen space minus the virtual keyboard
    // (e.g. to center dialogs in); see also ElDialog.resizeWithKeyboard property.
    // Platurum (BR-427): controls/M3KeyboardZone.qml — the same states and timing, and it holds still while a press
    // that began with the keyboard open is down (one tap on a button = its action)
    M3KeyboardZone {
        id: _keyboardFreeZone
        parent: Overlay.overlay
        keyboardTop: Qt.inputMethod.keyboardRectangle.y / Screen.devicePixelRatio
        screenHeight: Screen.desktopAvailableHeight
    }

    // Platurum (BR-44): the text input being typed into is scrolled into the zone above the on-screen keyboard, on
    // every page and in every dialog (controls/M3KeyboardFollower.qml); nothing happens without that keyboard
    M3KeyboardFollower {
        keyboardVisible: _keyboardFreeZone.state === 'visible'
        zone: _keyboardFreeZone
        focusItem: app.activeFocusItem
        marginAbove: m3.space16
        marginBelow: m3.space32
    }

    property alias newWalletWizard: _newWalletWizard
    Component {
        id: _newWalletWizard
        // M3: the Material 3 wizard (components_m3/NewWalletWizard.qml)
        NewWalletWizard {
            onClosed: destroy()
        }
    }

    property alias termsOfUseWizard: _termsOfUseWizard
    Component {
        id: _termsOfUseWizard
        // M3: the Material 3 wizard (components_m3/TermsOfUseWizard.qml)
        TermsOfUseWizard {
            onClosed: destroy()
        }
    }

    property alias serverConnectWizard: _serverConnectWizard
    Component {
        id: _serverConnectWizard
        // M3: the Material 3 wizard (components_m3/ServerConnectWizard.qml)
        ServerConnectWizard {
            onClosed: destroy()
        }
    }

    property alias messageDialog: _messageDialog
    Component {
        id: _messageDialog
        MessageDialog {
            onClosed: destroy()
        }
    }

    property alias helpDialog: _helpDialog
    Component {
        id: _helpDialog
        HelpDialog {
            onClosed: destroy()
        }
    }

    // Platurum (BR-156, BR-163): the explanation window of a field with money (ExplainMoneySheet: 'lightning',
    // 'canSend', 'canReceive', and a channel's 'channel.capacity' / '.local' / '.canSend' / '.canReceive' with its
    // `channelid`). One window at a time: a tap on a field's row while a window is open (or sliding in) does nothing;
    // the window's own link to another topic replaces it (replace: true; the window closes at once, no stack).
    // BR-164: 'onchain', and 'pay' with its `invoice` (the invoice page's Invoice object), the 4th argument.
    property var _explainSheet: null
    Component {
        id: _explainMoneySheet
        ExplainMoneySheet {
            onClosed: destroy()
        }
    }
    function explainMoney(topic, replace, channelid, invoice) {
        if (app._explainSheet) {
            if (!replace)
                return
            var old = app._explainSheet
            app._explainSheet = null
            old.closeNow()
        }
        var sheet = _explainMoneySheet.createObject(app, { topic: topic, channelid: channelid ? channelid : '',
                                                           invoice: invoice ? invoice : null })
        app._explainSheet = sheet
        sheet.closed.connect(function() {
            if (app._explainSheet === sheet)
                app._explainSheet = null
        })
        sheet.open()
    }

    property alias passwordDialog: _passwordDialog
    Component {
        id: _passwordDialog
        PasswordDialog {
            onClosed: destroy()
        }
    }

    property alias genericShareDialog: _genericShareDialog
    Component {
        id: _genericShareDialog
        ShareDialog {
            onClosed: destroy()
        }
    }

    property alias openWalletDialog: _openWalletDialog
    Component {
        id: _openWalletDialog
        OpenWalletDialog {
            onClosed: destroy()
        }
    }

    property alias loadingWalletDialog: _loadingWalletDialog
    Component {
        id: _loadingWalletDialog
        LoadingWalletDialog {
            onClosed: destroy()
        }
    }

    property alias scanDialog: _scanDialog
    Component {
        id: _scanDialog
        ScanDialog {}
    }

    Component {
        id: crashDialog
        ExceptionDialog {
            onClosed: destroy()
        }
    }

    property alias channelOpenProgressDialog: _channelOpenProgressDialog
    ChannelOpenProgressDialog {
        id: _channelOpenProgressDialog
    }

    // M3: one factory for "Open channel" (the Channels tab and BalanceDetails), the Material 3 dialog
    property alias openChannelDialog: _openChannelDialog
    Component {
        id: _openChannelDialog
        OpenChannelDialog {
            onClosed: destroy()
        }
    }

    property alias signVerifyMessageDialog: _signVerifyMessageDialog
    Component {
        id: _signVerifyMessageDialog
        SignVerifyMessageDialog {
            onClosed: destroy()
        }
    }

    property alias nostrSwapServersDialog: _nostrSwapServersDialog
    Component {
        id: _nostrSwapServersDialog
        NostrSwapServersDialog {
            onClosed: destroy()
        }
    }

    Component {
        id: swapDialog
        SwapDialog {
            id: _swapdialog
            onClosed: destroy()
            swaphelper: SwapHelper {
                id: _swaphelper
                wallet: Daemon.currentWallet
                onAuthRequired: (method, authMessage) => {
                    app.handleAuthRequired(_swaphelper, method, authMessage)
                }
                onError: (message) => {
                    var dialog = app.messageDialog.createObject(app, {
                        title: qsTr('Error'),
                        iconName: 'warning',
                        text: message
                    })
                    dialog.open()
                }
                onUndefinedNPub: {
                    var dialog = app.nostrSwapServersDialog.createObject(app, {
                        swaphelper: _swaphelper,
                        selectedPubkey: Config.swapServerNPub
                    })
                    dialog.accepted.connect(function() {
                        Config.swapServerNPub = dialog.selectedPubkey
                        _swaphelper.setReadyState()
                    })
                    dialog.rejected.connect(function() {
                        _swaphelper.npubSelectionCancelled()
                    })
                    dialog.open()
                }
            }
        }
    }

    NotificationPopup {
        id: notificationPopup
        x: m3.wide ? app.pane.x - parent.x : 0
        width: m3.wide ? app.pane.width : parent.width
    }

    Component.onCompleted: {
        coverTimer.start()

        function continueWithServerConnection() {
            if (!Network.autoConnectDefined) {
                var dialog = serverConnectWizard.createObject(app)
                // without completed serverConnectWizard we can't start
                dialog.rejected.connect(function() {
                    app.quitApp()
                })
                dialog.accepted.connect(function() {
                    Daemon.startNetwork()
                    // Platurum (BR-694): the settings were reset, the wallets are there: their list is on the screen
                    if (Daemon.availableWallets.rowCount() > 0)
                        return
                    var newww = app.newWalletWizard.createObject(app)
                    newww.walletCreated.connect(function() {
                        Daemon.availableWallets.reload()
                        // and load the new wallet
                        Daemon.loadWallet(newww.path, newww.wizard_data['password'])
                    })
                    newww.open()
                })
                dialog.open()
            } else {
                Daemon.startNetwork()
                if (Daemon.availableWallets.rowCount() > 0) {
                    Daemon.loadWallet()
                } else {
                    var newww = app.newWalletWizard.createObject(app)
                    newww.walletCreated.connect(function() {
                        Daemon.availableWallets.reload()
                        // and load the new wallet
                        Daemon.loadWallet(newww.path, newww.wizard_data['password'])
                    })
                    newww.open()
                }
            }
        }

        function continueWithTermsOfUse() {
            if (Config.termsOfUseAccepted) {
                continueWithServerConnection()
                return
            }
            var dialog = termsOfUseWizard.createObject(app)

            dialog.rejected.connect(function() {
                app.quitApp()
            })
            dialog.accepted.connect(function() {
                Config.termsOfUseAccepted = true
                continueWithServerConnection()
            })
            dialog.open()
        }

        if (Config.settingsWereReset) {
            // Platurum (BR-694): the config file was damaged (run_electrum, read_config). Told again at every start until
            // the terms of use are accepted, and never after: a stray tap outside or the back button does not close it
            var note = app.messageDialog.createObject(app, {
                title: qsTranslate('WalletMainView', 'Settings'),
                iconName: 'warning',
                allowClose: false,
                text: qsTr('The settings file was damaged, so all settings are back to their defaults. Your wallets are not affected. Check “Proxy settings”, “Request authentication for payments” and your other settings.')
            })
            note.closed.connect(continueWithTermsOfUse)
            note.open()
        } else {
            continueWithTermsOfUse()
        }
    }

    onClosing: (close) => {
        if (AppController.wantClose) {
            // destroy most GUI components so that we don't dump so many null reference warnings on exit
            app.header.visible = false
            mainStackView.clear()
            return
        }
        close.accepted = false
        app.goBack()
    }

    // One step back, as Android's back button takes it (on a phone it comes as the close request of the window, onClosing):
    // the password dialog after a closed biometric prompt; the window on top, if it lets itself be closed; the page on
    // top; what the root page does with it (another tab -> the Wallet tab); at last the question about closing the app.
    function goBack() {
        if (app._biometricLooking && app._pendingBiometricAuth && !app._pendingBiometricAuth.left) {
            // Platurum (BR-778): the person who closed the prompt is here: the password dialog at once
            app._biometricClosedByPerson()
            return
        }
        if (activeDialogs.length > 0) {
            var activeDialog = activeDialogs[activeDialogs.length - 1]
            if (activeDialog.allowClose) {
                console.log('main: dialog.doClose')
                activeDialog.doClose()
            } else {
                console.log('dialog disallowed close')
            }
            return
        }
        if (stack.depth > 1) {
            app.closePage()
        } else if (stack.currentItem && stack.currentItem.handleBack && stack.currentItem.handleBack()) {
            // M3: the root page may take the back button (another tab -> Wallet tab)
        } else {
            app.askToQuit()
        }
    }

    function askToQuit() {
        var dialog = app.messageDialog.createObject(app, {
            title: qsTr('Close Platurum?'),
            yesno: true
        })
        dialog.accepted.connect(function() {
            AppController.wantClose = true
            app.close()
        })
        dialog.open()
    }

    function quitApp() {
        // quit the app immediately
        app.visible = false
        AppController.wantClose = true
        Qt.callLater(Qt.quit)
    }

    // Platurum (BR-670): the one request the biometric prompt on the screen is for. Every request ends in one answer: it
    // is taken from here BEFORE it is answered (the object of a page that is gone throws, and must not block the next
    // request); one that comes while another waits is answered at once, never by the other's prompt
    property var _pendingBiometricAuth: null
    property var _loadingWalletContext: null

    function _takePendingBiometricAuth() {
        var request = app._pendingBiometricAuth
        app._pendingBiometricAuth = null
        return request
    }

    // Platurum (BR-778): who closed the biometric prompt of a wallet load. Android ends the prompt with the same error when
    // the person cancels it and when the app is left (Home, Recents, the screen going off), so the error is not read. The
    // request keeps its slot and is looked at every 100 ms while the app is active (away from the screen nothing runs):
    // - left: the app was off the screen since the prompt started, or Android closed our activity with no answer at all
    //   (both: leftSincePrompt), or the device goes to sleep, or 15 looks in a row found
    //   the window without the focus (Recents, the launcher while the app is still «resumed» under it). The prompt is
    //   started once more, only when the person sees the app again; its second end is the password dialog;
    // - the person: the window has the focus, not before the sixth look: the password dialog.
    // Looks and not the clock: after a stall of the GUI the first look would find the time run out without the focus.
    property bool _appActive: Qt.application.state === Qt.ApplicationActive
    property bool _biometricLooking: false
    Timer {
        objectName: 'biometricLook'
        interval: 100
        repeat: true
        triggeredOnStart: true
        running: app._appActive && app._biometricLooking
        onTriggered: app._lookAtBiometricAuth()
    }
    function _lookAtBiometricAuth() {
        var r = app._pendingBiometricAuth
        if (!r || !r.repeated) {
            app._biometricLooking = false
            return
        }
        var on = Biometrics.isOnScreen()
        r.looks++
        r.blind = on ? 0 : r.blind + 1
        if (!r.left) {
            if (Biometrics.leftSincePrompt() || !Biometrics.isAwake() || r.blind >= 15) {
                r.left = true
            } else if (on && r.looks >= 6) {
                app._biometricClosedByPerson()
                return
            }
        }
        if (r.left && on) {
            app._biometricLooking = false
            if (!Biometrics.isAvailable || !Biometrics.isEnabled || !Biometrics.unlock())
                app._openWalletWithoutBiometrics(app._takePendingBiometricAuth())
        }
    }
    function _biometricClosedByPerson() {
        app._biometricLooking = false
        app._openWalletWithoutBiometrics(app._takePendingBiometricAuth())
    }

    // Platurum (BR-778): the button of the password dialog. The dialog stays as it is unless the wallet is loaded: no look,
    // no second prompt by itself
    function unlockDialogWithBiometrics(dialog) {
        if (app._pendingBiometricAuth)
            return
        app._pendingBiometricAuth = { action: 'load_wallet', name: dialog.name, path: dialog.path, dialog: dialog }
        if (!Biometrics.unlock())
            app._pendingBiometricAuth = null
    }

    // the password dialog of a wallet instead of its biometric prompt. The context disables the biometric auth until the
    // OpenWalletDialog is closed
    function _openWalletWithoutBiometrics(request) {
        app._loadingWalletContext = request
        showOpenWalletDialog(request.name, request.path)
    }

    Connections {
        target: Biometrics
        function onUnlockSuccess(password) {
            let request = app._takePendingBiometricAuth()
            if (!request)
                return
            if (request.action === 'load_wallet') {
                if (request.dialog !== undefined) {
                    if (typeof request.dialog.storedPasswordTried !== 'function')
                        return  // the dialog is gone: nobody waits for the wallet
                    if (Daemon.loading)
                        return  // the typed password is being tried: a second load would be dropped without a word
                    request.dialog.storedPasswordTried()
                }
                request.tried = true
                app._loadingWalletContext = request
                Daemon.loadWallet(request.path, password)
                return
            }

            if (!Daemon.currentWallet) {
                request.qtobject.authCancel()
            } else if (Daemon.currentWallet.verifyPassword(password)) {
                request.qtobject.authProceed()
            } else {
                console.warn("Biometric password invalid falling back to manual input")
                // this shouldn't really happen so we better disable biometric auth
                Biometrics.disable()
                handleManualAuth(request.qtobject, request.method, request.authMessage,
                    qsTranslate('WalletDetails', 'Biometric authentication disabled. You can enable it again in the settings.'))
            }
        }

        function onUnlockError(error) {
            console.log("Biometric auth failed: " + error)
            // we end up here if QEBiometrics fails to give us the decrypted password. The user might
            // have cancelled the biometric auth popup or the key got invalidated because a new fingerprint got registered.
            var closed = app._pendingBiometricAuth
            if (closed && closed.action === 'load_wallet' && closed.dialog === undefined && !closed.repeated && error !== 'INVALIDATED') {
                closed.repeated = true  // one more prompt at most, whoever closes that one
                closed.left = false
                closed.looks = 0
                closed.blind = 0
                app._biometricLooking = true
                return
            }
            let request = app._takePendingBiometricAuth()
            if (!request)
                return
            // Platurum (BR-685): the stored password cannot be opened any more and biometrics were switched off: the person
            // is told, and asked for the password at once. Told by the error, not by Biometrics.isEnabled: a cancel stays
            // a cancel also when a wallet load has switched biometrics off meanwhile
            var disabledText = error === 'INVALIDATED'
                ? qsTranslate('WalletDetails', 'Biometric authentication disabled. You can enable it again in the settings.')
                : ''
            if (request.action === 'load_wallet') {
                if (request.dialog === undefined)
                    app._openWalletWithoutBiometrics(request)
                if (disabledText) {
                    var dialog = app.messageDialog.createObject(app, {
                        title: qsTranslate('WalletDetails', 'Biometric Authentication'),
                        iconName: 'warning',
                        text: disabledText
                    })
                    dialog.open()
                }
            } else if (disabledText && request.wallet === Daemon.currentWallet) {
                // (another wallet by now, or none: cancelled below, its password must not confirm this request)
                if (typeof request.qtobject.authProceed !== 'function') {
                    console.log('auth dropped: the page that asked is gone')
                    return
                }
                handleManualAuth(request.qtobject, request.method, request.authMessage, disabledText)
            } else {
                console.log('biometric auth failed, not falling back to passwordDialog')
                request.qtobject.authCancel()  // no fallback to password dialog
            }
        }

        function onAuthRequired(method, authMessage) {
            handleAuthRequired(Biometrics, method, authMessage)
        }
    }

    property var _opendialog: null
    property var _opendialog_startup: true

    function showOpenWalletDialog(name, path) {
        if (!_opendialog) {
            _opendialog = openWalletDialog.createObject(app, {
                name: name,
                path: path,
                isStartup: _opendialog_startup,
                storedRefused: !!(app._loadingWalletContext && app._loadingWalletContext.tried
                    && app._loadingWalletContext.path === path),
            })
            _opendialog.closed.connect(function() {
                _opendialog = null
                app._loadingWalletContext = null  // dialog closed, we can allow trying biometric auth again
                _opendialog_startup = false
            })
            _opendialog.open()
        }
    }

    // Platurum (BR-26): the app never asks by itself to be exempted from the battery optimizations of the OS (the
    // background updates of the map arrive without it); the button in Settings stays for when they do not.
    // (upstream asks once after the startup warnings of the wallet: components/main.qml:530-552, :726-727 @ 88c6ff1bd)

    Connections {
        target: Qt.application
        function onStateChanged() {
            // the user might have changed it in the settings of the OS
            if (Qt.application.state == Qt.ApplicationActive) {
                Network.refreshBackgroundRestricted()
                Network.refreshUnusedAppRestricted()  // BR-391: «Pause app activity if unused» too
            }
        }
    }

    function showStartupWarnings() {
        if (!Daemon.currentWallet)
            return
        let warnings = Daemon.currentWallet.startupWarnings
        // show the warnings one after another, as the dialogs are not modal
        function showWarning(i) {
            if (i >= warnings.length) {
                // Platurum (BR-259, track restore-lightning, plan v2 Р8): what waits for the end of the warnings
                if (typeof app.startupWarningsDone === 'function')
                    app.startupWarningsDone()
                return
            }
            let dialog = app.messageDialog.createObject(app, {
                title: warnings[i].title,
                iconName: 'warning',
                text: warnings[i].message
            })
            dialog.accepted.connect(function() {
                Daemon.currentWallet.acknowledgeWarning(warnings[i].key)
            })
            dialog.closed.connect(function() {
                showWarning(i + 1)
            })
            dialog.open()
        }
        showWarning(0)
    }

    // Platurum (BR-259, track restore-lightning, plan v2 Р8): the step «Get your Lightning funds back» of a wallet
    // restored from words — once per process and wallet, after the chain of the startup warnings, or when its Lightning
    // is switched on (a BIP39 wallet); never for a wallet without Lightning
    property var _restoreStepShown: ({})
    function startupWarningsDone() {
        // later, not now: the Wallets page answers the same walletLoaded after this handler and pops itself only while
        // it is on top (E9: a page pushed now left the Wallets list under it)
        // Platurum (BR-539): nothing else at the start — the ask about pausing the app (BR-391's window of 1.1.0) is
        // the card of the Channels tab now (UnusedAppCard.qml)
        Qt.callLater(function () {
            maybeShowRestoreStep()
        })
    }

    function maybeShowRestoreStep() {
        var w = Daemon.currentWallet
        if (!w || !w.isLightning || !w.channelBackup || !w.channelBackup.restorePending)
            return false
        var key = w.channelBackup.walletPath || w.name || ''  // once per process and wallet file (plan v2 Р8; review B N4)
        if (app._restoreStepShown[key])
            return false
        app._restoreStepShown[key] = true
        app.pushPage(app.routes.channelBackupRestore, { firstRun: true })
        return true
    }
    Connections {
        target: Daemon.currentWallet
        ignoreUnknownSignals: true
        function onIsLightningChanged() {
            app.maybeShowRestoreStep()
        }
    }

    Connections {
        target: Daemon
        function onWalletRequiresPassword(name, path) {
            console.log('wallet requires password')
            if (Biometrics.isAvailable && Biometrics.isEnabled && !app._loadingWalletContext) {
                var request = {
                    action: 'load_wallet',
                    name: name,
                    path: path
                }
                var pending = app._pendingBiometricAuth
                if (!pending) {
                    app._pendingBiometricAuth = request
                    if (!Biometrics.unlock())
                        app._openWalletWithoutBiometrics(app._takePendingBiometricAuth())
                } else if (pending.action !== 'load_wallet' || pending.path !== path || pending.dialog !== undefined) {
                    // (BR-778: also a request of a password dialog that was closed: its prompt opens nothing)
                    app._openWalletWithoutBiometrics(request)
                }
                // else: the same wallet tapped again; the prompt it waits for loads it or opens its password dialog
            } else {
                showOpenWalletDialog(name, path)
            }
        }
        function onWalletOpenError(error) {
            console.log('wallet open error')
            // Platurum (BR-778): the load has ended; an open password dialog keeps the context until it is closed
            if (!app._opendialog)
                app._loadingWalletContext = null
            var dialog = app.messageDialog.createObject(app, {
                title: qsTr('Error'),
                iconName: 'warning',
                text: error
            })
            dialog.open()
        }
        function onAuthRequired(method, authMessage) {
            handleAuthRequired(Daemon, method, authMessage)
        }
        function onLoadingChanged() {
            if (!Daemon.loading)
                return
            console.log('wallet loading')
            var dialog = loadingWalletDialog.createObject(app, { allowClose: false } )
            dialog.open()
        }
        function onWalletLoaded() {
            app._loadingWalletContext = null  // either biometric auth or manual auth was successful
            showStartupWarnings()
        }
    }

    Connections {
        target: AppController
        function onUserNotify(wallet_name, message) {
            notificationPopup.show(wallet_name, message)
        }
        function onShowException(crash_data) {
            if (app._exceptionDialog)
                return
            app._exceptionDialog = crashDialog.createObject(app, {
                crashData: crash_data
            })
            app._exceptionDialog.onClosed.connect(function() {
                app._exceptionDialog = null
            })
            app._exceptionDialog.open()
        }
        function onPluginLoaded(name) {
            console.log('plugin ' + name + ' loaded')
            var plugin = AppController.plugin(name)
            if (!plugin)  // M3: a plugin without a QML object (AppController.plugin() returns None)
                return
            var loader = plugin.loader
            if (loader == undefined)
                return
            // M3: the Material 3 QML of the plugin (plugins/<name>/qml_m3/); a plugin without it has no
            // QML in Material 3 (its classic QML is not loaded)
            var base = '../../../plugins/' + name
            var comp = Qt.createComponent(Qt.resolvedUrl(base + '/qml_m3/' + loader))
            if (comp.status == Component.Error) {
                console.log('M3: no Material 3 QML (qml_m3/' + loader + ') for plugin ' + name + ', its QML is not loaded')
                console.log('Could not find/parse PluginLoader for plugin ' + name)
                console.log(comp.errorString())
                return
            }
            var obj = comp.createObject(app)
            if (obj != null)
                app.pluginobjects[name] = obj
        }
        function onUriReceived(uri) {
            console.log('uri received (main)')  // upstream #11384: the link may carry an LNURL-withdraw voucher
            app.pendingIntent = uri
        }
    }

    function pluginsComponentsByName(comp_name) {
        // return named QML components from plugins
        var plugins = AppController.plugins
        var result = []
        for (var i=0; i < plugins.length; i++) {
            if (!plugins[i].enabled)
                continue
            var pluginobject = app.pluginobjects[plugins[i].name]
            if (!pluginobject)
                continue
            if (!(comp_name in pluginobject))
                continue
            var comp = pluginobject[comp_name]
            if (!comp)
                continue

            result.push(comp)
        }
        return result
    }

    Connections {
        target: Daemon.currentWallet
        function onAuthRequired(method, authMessage) {
            handleAuthRequired(Daemon.currentWallet, method, authMessage)
        }
        // TODO: add to notification queue instead of barging through
        function onPaymentSucceeded(key) {
            // Platurum (BR-193, plan lnurl-success D9'): with the reply of its service, «Show» opens the payment page.
            // BR-656 (track pay-notice): nothing while the payment's own page is on top — it shows the outcome in green
            notificationPopup.showPaymentSucceeded(Daemon.currentWallet.name, key,
                Daemon.currentWallet.successActionHeader(key), qsTr('Payment succeeded'))
        }
        // Platurum (BR-503): a failed payment is told once, by PaymentFlow.onPaymentFailed (its error dialog)
    }

    Connections {
        target: Config
        function onAuthRequired(method, authMessage) {
            handleAuthRequired(Config, method, authMessage)
        }
    }

    function handleAuthRequired(qtobject, method, authMessage) {
        console.log('auth using method ' + method)

        if (method === 'payment_auth') {
            if (Config.paymentAuthentication) {
                // treat like a wallet auth request
                method = 'wallet'
            } else {
                handleAuthConfirmationOnly(qtobject, authMessage)
                return
            }
        }

        if (!Daemon.currentWallet) {
            qtobject.authCancel()
            return
        }

        if (Daemon.currentWallet.verifyPassword('')) {
            // wallet has no password
            qtobject.authProceed()
            return
        }

        if (method !== 'wallet_password_only') {
            if (Biometrics.isAvailable && Biometrics.isEnabled) {
                if (app._pendingBiometricAuth) {
                    // Platurum (BR-670): only a request that needs the prompt is refused, and nothing is shown: the
                    // prompt of the other request is coming up, the person presses again after it
                    console.log('auth refused: another biometric request is waiting')
                    qtobject.authCancel()
                    return
                }
                app._pendingBiometricAuth = {
                    qtobject: qtobject,
                    method: method,
                    authMessage: authMessage,
                    wallet: Daemon.currentWallet
                }
                if (Biometrics.unlock(authMessage))
                    return
                app._pendingBiometricAuth = null  // the prompt did not start: the password dialog instead
            }
        }

        handleManualAuth(qtobject, method, authMessage)
    }

    // infotext (optional): shown in the password dialog over the field
    function handleManualAuth(qtobject, method, authMessage, infotext) {
        // 'payment_auth' should have been converted to 'wallet' at this point
        if (method === 'wallet' || method === 'wallet_password_only') {
            var properties = {}
            if (authMessage)
                properties.title = authMessage
            if (infotext)
                properties.infotext = infotext
            var wallet = Daemon.currentWallet
            var dialog = app.passwordDialog.createObject(app, properties)
            dialog.passwordEntered.connect(function(password) {
                if (Daemon.currentWallet !== wallet) {
                    // Platurum (BR-685): another wallet, or none, is open by now: its password must not confirm this
                    console.log('auth cancelled: the wallet has changed under the password dialog')
                    dialog.close()
                    qtobject.authCancel()
                } else if (wallet.verifyPassword(password)) {
                    dialog.close()
                    qtobject.authProceed()
                } else {
                    dialog.clearPassword()
                    dialog.errorMessage = qsTr("Invalid Password")
                }
            })
            dialog.rejected.connect(function() {
                qtobject.authCancel()
            })
            dialog.open()
        } else {
            console.log('unknown auth method ' + method)
            qtobject.authCancel()
        }
    }

    function handleAuthConfirmationOnly(qtobject, authMessage) {
        if (!authMessage) {
            qtobject.authProceed()
            return
        }
        var dialog = app.messageDialog.createObject(app, {
            title: authMessage,
            yesno: true
        })
        dialog.accepted.connect(function() {
            qtobject.authProceed()
        })
        dialog.rejected.connect(function() {
            qtobject.authCancel()
        })
        dialog.open()
    }

    function startSwap() {
        var swapdialog = swapDialog.createObject(app)
        swapdialog.open()
    }


    // We want all Text/Label/etc components to use PlainText by default.
    // Qt normally defaults to AutoText, which allows rich text.
    // For our Android builds, we patch Qt at compile-time to change this.
    // (see "qt-6-10-rich-text-should-be-opt-in.patch")
    // FIXME other platforms? (e.g. running QML on desktop Linux / dev environment)
    // This runtime check here aims to prevent regressions by hard-failing.
    Label {
        id: richtext_sanity_label
        Component.onCompleted: {
            if (richtext_sanity_label.textFormat !== 0 && AppController.isAndroid()) {
                console.log(
                    "richtext_sanity_label failed check: expected PlainText, "
                    + "got " + richtext_sanity_label.textFormat + ". Exiting...")
                app.quitApp()
            }
        }
    }
}
