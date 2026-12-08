import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// "Open Lightning Channel" of the Material 3 GUI: the type of the app.openChannelDialog factory (a
// full-screen dialog, created by the factory without properties from the Channels tab and from BalanceDetailsPage).
// repeats: components/OpenChannelDialog.qml:10-334: the two recoverability warnings and their
// conditions (lightningHasDeterministicNodeId, seedType, Config.useRecoverableChannels); with gossip the node
// URI field (written to channelopener.connectStr while edited and when it loses the focus), Paste (the clipboard
// validated by validateConnectString, else "Invalid node-id or connect string") and Scan (app.scanDialog with its
// hint, the same validation, the scanner closed); the amount (written to channelopener.amount unless Max) with Max
// (isMax + updateMaxAmount(), the field read-only and filled from the max estimate); the warning of the opener;
// "Open Channel..." enabled when valid -> openChannel(); the ChannelOpener object and all its handlers: authRequired,
// validationError ('invalid_nodeid'), conflictingBackup (yes -> openChannel(true)), finalizerChanged -> ConfirmTxDialog
// (the Material 3 one, "Channel capacity" / "Open Channel", accepted -> signAndSend()), channelOpening /
// channelOpenError / channelOpenSuccess -> app.channelOpenProgressDialog (the history refreshed for an incomplete
// funding transaction, the channel backup handed over when it has no on-chain backup, this dialog closed).
// Differences: Material 3 look (the top bar of M3FullScreenDialog, X closes; M3TextArea with Paste and Scan as icon
// buttons; M3AmountField with the Max switch; "Open Channel..." in the bar at the bottom). Max is written on onToggled
// (user change only, as the classic onCheckedChanged + activeFocus).
// Platurum (BR-192): no choice of a trampoline node (the classic's other mode): the app always has the map.
// New Material 3 calls pass the Material 3 warning glyph (the Material 3 MessageDialog takes it as is).
// Platurum (BR-30): the dialog opens without funds (suggestion and search to look at); "Open Channel..." also needs
// funds, and the note above the bar says why. Platurum (BR-372): "funds" is the rule of Max and of the core
// (QEChannelOpener.canFund: the coins "Spend unconfirmed" allows, above LN_UTXO_RESERVE), the note is
// QEChannelOpener.fundingNote.
// Platurum (track channel-window): Connect under the node field connects without opening a channel (BR-39); node
// rows show no capacity (BR-47); the search lists names starting with the typed text first, shows the rest of the
// first one pale in the field, and Enter takes it (BR-50).
// Strings keep the translation context of the classic file (qsTranslate('OpenChannelDialog', ...)).
// Platurum (BR-259, track open-gate, design v2 §2.1): the badge "Channel backup" is the first item of the content: amber
// until a place of the backup is chosen (the one way: the badge opens the places sheet), then a calm line with the
// place; Connect and "Open Channel..." are disabled until then (QEChannelOpener refuses too), the note above the bar
// says why. Its texts come from the wallet's QEChannelGate (context ChannelBackup).
M3FullScreenDialog {
    id: root

    readonly property var _gate: Daemon.currentWallet ? Daemon.currentWallet.channelGate : null
    readonly property var _badge: root._gate ? root._gate.badge : ({ chosen: false, tone: 'none', title: '', line: '', sub: '' })
    readonly property bool _placeChosen: root._badge.chosen === true

    function _openPlacesSheet() {
        var component = Qt.createComponent(Qt.resolvedUrl('ChannelBackupSheet.qml'))
        if (component.status !== Component.Ready) {
            console.log('M3: cannot load ChannelBackupSheet.qml')
            return
        }
        var sheet = component.createObject(app, { backup: Daemon.currentWallet.channelBackup })
        if (sheet)
            sheet.open()
    }

    title: qsTranslate('OpenChannelDialog', 'Open Lightning Channel')
    iconName: 'bolt'

    // Platurum: the supporting text of a node row: id prefix, channels (BR-47: no capacity, the map of the network
    // does not carry it); the marks on a line of their own
    function _nodeDetails(node) {
        var channels = qsTranslate('OpenChannelDialog', '%1 channel', '%1 channels', node.channels).arg(node.channels)
        var line = [node.nodeIdPrefix + '…', channels].join(' · ')
        var marks = []
        if (node.channelOpen)
            marks.push(qsTranslate('OpenChannelDialog', 'channel open'))
        if (node.otherDevice)
            marks.push(qsTranslate('OpenChannelDialog', 'channel on another device'))
        return marks.length ? line + '\n' + marks.join(' · ') : line
    }

    // Platurum (BR-44): while the node search is typed into, the note and the bar pinned at the bottom step aside, so
    // that the results have the room between the search and the keyboard; they come back when the keyboard closes
    // Platurum (BR-427): it keeps its value while the keyboard zone holds a press (a press that takes the focus from the
    // search would show the bar under the finger); RestoreNone: the last value stays while held
    property bool _searching: false
    Binding {
        target: root
        property: '_searching'
        value: searchField.field.activeFocus && app.keyboardFreeZone.state === 'visible'
        when: app.keyboardFreeZone.held !== true
        restoreMode: Binding.RestoreNone
    }

    // Platurum (BR-498): the list of the search's results shows while the search is in use — while the field has the
    // focus: from a tap on the field until a result is picked (a tap, Enter: the pick takes the focus from the field),
    // a tap elsewhere or the keyboard's Back (below) takes it; the typed text and the chosen node stay. As _searching,
    // it keeps its value while the keyboard zone holds a press (BR-427): a press that takes the focus from the search
    // must not move what is under the finger
    property bool _resultsShown: false
    Binding {
        target: root
        property: '_resultsShown'
        value: searchField.field.activeFocus
        when: app.keyboardFreeZone.held !== true
        restoreMode: Binding.RestoreNone
    }
    // Platurum (BR-498): the keyboard closed by itself (its Back) while the search has the focus: the focus leaves the
    // field, as on a tap elsewhere. A field keeping it would still draw its pale completion (M3TextField asks only for
    // the focus and the cursor at the end), and the next tap on it would take that completion (BR-57): the first node
    // chosen, the list never back. Without the focus that tap takes the focus: the keyboard and the same results come
    // back. A zone held by a press changes its state only when the press ends (BR-427): nothing moves under a finger.
    // Only a change FROM 'visible' (the keyboard was open) does it: a tap on the field in the zone's closing pause is
    // held ('closing'), and the field may take the focus before the hold ends while the phone's keyboard is still
    // opening — the zone's 'closing' -> '' then is not a Back (review NF1)
    property string _zoneWas: ''
    Component.onCompleted: _zoneWas = app.keyboardFreeZone.state
    Connections {
        target: app.keyboardFreeZone
        function onStateChanged() {
            var was = root._zoneWas
            root._zoneWas = app.keyboardFreeZone.state
            if (was === 'visible' && app.keyboardFreeZone.state !== 'visible' && searchField.field.activeFocus)
                root.contentItem.forceActiveFocus(Qt.OtherFocusReason)
        }
    }

    // Platurum (BR-44, BR-50): a pick from the search, by a tap on a result or by Enter, ends the typing (a list
    // item takes no focus): the keyboard closes, the note and the button bar come back (as M3DialogBase's tap)
    // Platurum (BR-498): the focus taken from the field hides the list of the results (_resultsShown)
    function _pickSearchResult(i) {
        channelopener.chooseSearchResult(i)
        root.contentItem.forceActiveFocus(Qt.MouseFocusReason)
        Qt.inputMethod.hide()
    }

    // Platurum (BR-50, BR-57): Enter (any action key of the keyboard), the arrow in the field or a tap on the field
    // while its pale completion shows take the first result as a tap on it; inside the debounce the shown text (a word
    // the keyboard is still composing included, BR-53) is applied first; no result -> nothing
    function _acceptSearch() {
        searchTimer.stop()
        channelopener.searchText = searchField.displayText
        if (channelopener.searchResults.length > 0)
            root._pickSearchResult(0)
    }

    ColumnLayout {
        id: dialogColumn
        anchors.fill: parent
        spacing: 0

        Flickable {
            id: flickable
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentHeight: content.implicitHeight + 2 * m3.space16
            // Platurum (BR-44): + bottomMargin, the room M3KeyboardFollower gives below the content while the search
            // is at the top: the user can still drag the content back down by hand
            interactive: height < contentHeight + bottomMargin
            boundsBehavior: Flickable.StopAtBounds

            ColumnLayout {
                id: content
                readonly property int margin: m3.screenMargin(root.width)
                x: Math.max(margin, (flickable.width - width) / 2)
                y: m3.space16
                width: Math.min(m3.maxContentWidth, flickable.width - 2 * margin)
                spacing: m3.space16

                // Platurum (BR-259, track open-gate): the badge, one target -> the places sheet
                M3Card {
                    id: backupBadge
                    objectName: 'channelBackupBadge'
                    Layout.fillWidth: true
                    clickable: true
                    color: root._badge.tone === 'none' ? m3.tertiaryContainer
                        : root._badge.tone === 'noaccess' ? m3.errorContainer : m3.surfaceContainerLow
                    contentColor: root._badge.tone === 'none' ? m3.tertiaryContainerOn
                        : root._badge.tone === 'noaccess' ? m3.errorContainerOn : m3.surfaceOn
                    onClicked: root._openPlacesSheet()

                    RowLayout {
                        width: parent.width
                        spacing: m3.space12
                        M3Icon {
                            Layout.alignment: Qt.AlignTop
                            iconName: 'backup'
                            size: 20
                            color: backupBadge.contentColor
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: m3.space4
                            M3Text {
                                objectName: 'channelBackupBadgeTitle'
                                Layout.fillWidth: true
                                role: 'titleSmall'
                                color: backupBadge.contentColor
                                wrapMode: Text.Wrap
                                text: root._badge.title || ''
                            }
                            M3Text {
                                objectName: 'channelBackupBadgeLine'
                                Layout.fillWidth: true
                                role: 'bodyMedium'
                                color: backupBadge.contentColor
                                // the calm line with the place: one line, "…" at its end; the others wrap
                                wrapMode: root._badge.tone === 'calm' ? Text.NoWrap : Text.Wrap
                                elide: root._badge.tone === 'calm' ? Text.ElideRight : Text.ElideNone
                                text: root._badge.line || ''
                            }
                            M3Text {
                                objectName: 'channelBackupBadgeSub'
                                Layout.fillWidth: true
                                visible: text !== ''
                                role: 'bodyMedium'
                                color: backupBadge.contentColor
                                wrapMode: Text.Wrap
                                text: root._badge.sub || ''
                            }
                        }
                        M3Icon {
                            Layout.alignment: Qt.AlignVCenter
                            iconName: 'chevron_right'
                            size: 20
                            color: backupBadge.contentColor
                        }
                    }
                }

                M3InfoText {
                    Layout.fillWidth: true
                    visible: !Daemon.currentWallet.lightningHasDeterministicNodeId
                    iconStyle: M3InfoText.IconStyle.Warn
                    text: Daemon.currentWallet.seedType == 'segwit'
                        ? [ qsTranslate('OpenChannelDialog', 'Your channels cannot be recovered from seed, because they were created with an old version of Electrum.'), ' ',
                            qsTranslate('OpenChannelDialog', 'This means that you must save a backup of your wallet every time you create a new channel.'),
                            '\n\n',
                            qsTranslate('OpenChannelDialog', 'If you want this wallet to have recoverable channels, you must close your existing channels and restore this wallet from seed.')
                          ].join('')
                        : [ qsTranslate('OpenChannelDialog', 'Your channels cannot be recovered from seed.'), ' ',
                            qsTranslate('OpenChannelDialog', 'This means that you must save a backup of your wallet every time you create a new channel.'),
                            '\n\n',
                            qsTranslate('OpenChannelDialog', 'If you want to have recoverable channels, you must create a new wallet with an Electrum seed')
                          ].join('')
                }

                M3InfoText {
                    Layout.fillWidth: true
                    visible: Daemon.currentWallet.lightningHasDeterministicNodeId && !Config.useRecoverableChannels
                    iconStyle: M3InfoText.IconStyle.Warn
                    text: [ qsTranslate('OpenChannelDialog', 'You currently have recoverable channels setting disabled.'),
                            qsTranslate('OpenChannelDialog', 'This means your channels cannot be recovered from seed.')
                          ].join(' ')
                }

                // gossip (OpenChannelDialog.qml:72-142)
                RowLayout {
                    Layout.fillWidth: true
                    visible: Config.useGossip
                    spacing: m3.space4

                    M3TextArea {
                        id: nodeUri
                        Layout.fillWidth: true
                        // Platurum (BR-68): and tall enough for the whole hint (it wraps onto a fifth line at x2 in
                        // Russian); at 100 % the four lines, as before
                        Layout.minimumHeight: Math.max(nodeUriFontMetrics.lineSpacing * 4 + 2 * m3.space16,
                                                       nodeUri.placeholderHeight)
                        font.family: FixedFont
                        wrapMode: Text.Wrap
                        placeholderText: qsTranslate('OpenChannelDialog', 'Paste or scan node uri/pubkey')
                        inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                        onTextChanged: {
                            if (nodeUri.textArea.activeFocus)
                                channelopener.connectStr = text
                        }
                        Connections {
                            target: nodeUri.textArea
                            function onActiveFocusChanged() {
                                if (!nodeUri.textArea.activeFocus)
                                    channelopener.connectStr = nodeUri.text
                            }
                        }
                    }
                    ColumnLayout {
                        Layout.alignment: Qt.AlignTop
                        spacing: 0
                        M3IconButton {
                            tooltip: qsTr('Paste')
                            iconName: 'content_paste'
                            onClicked: {
                                var cliptext = AppController.clipboardToText()
                                if (!cliptext)
                                    return
                                if (channelopener.validateConnectString(cliptext)) {
                                    channelopener.connectStr = cliptext
                                    nodeUri.text = channelopener.connectStr
                                } else {
                                    var dialog = app.messageDialog.createObject(app, {
                                        text: qsTranslate('OpenChannelDialog', 'Invalid node-id or connect string')
                                    })
                                    dialog.open()
                                }
                            }
                        }
                        M3IconButton {
                            tooltip: qsTr('Scan QR code')
                            iconName: 'qr_code_scanner'
                            onClicked: {
                                var dialog = app.scanDialog.createObject(app, {
                                    hint: qsTranslate('OpenChannelDialog', 'Scan a node-id or a connect string')
                                })
                                dialog.onFoundText.connect(function(data) {
                                    if (channelopener.validateConnectString(data)) {
                                        channelopener.connectStr = data
                                        nodeUri.text = channelopener.connectStr
                                    } else {
                                        var errdialog = app.messageDialog.createObject(app, {
                                            text: qsTranslate('OpenChannelDialog', 'Invalid node-id or connect string')
                                        })
                                        errdialog.open()
                                    }
                                    dialog.close()
                                })
                                dialog.open()
                            }
                        }
                    }
                }

                // Platurum (BR-39): Connect to the node of the field without opening a channel (gossip mode, hidden
                // with the field). Enabled for a node id or a connect string whatever the amount, not while it
                // connects or a channel opens (QEChannelOpener: one add_peer of this window at a time); then one line:
                // connected or why not. The node name in it is chosen by the node's owner: plain text only (M3Text).
                // Platurum (BR-78): the press itself lets this node open one channel to the wallet (connectPeer); then
                // the app asks once for the permission to notify, so that a channel opened while the app is in the
                // background can be announced (after connectPeer: nothing of the request can stop the Connect)
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: Config.useGossip
                    spacing: m3.space8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: m3.space8
                        M3Button {
                            id: connectButton
                            // Platurum (BR-61): never wider than the content column (x4 in Russian: «Подключиться» is
                            // wider; a RowLayout cannot shrink the button and widened the whole column past the screen);
                            // a label too long for it ends with "…" inside the button
                            Layout.maximumWidth: content.width - (connectBusy.visible ? connectBusy.width + m3.space8 : 0)
                            variant: 'outlined'
                            text: channelopener.connecting
                                ? qsTranslate('OpenChannelDialog', 'Connecting…')
                                : qsTranslate('OpenChannelDialog', 'Connect')
                            // Platurum (BR-259, track open-gate): and only once a place of the backup is chosen
                            enabled: channelopener.connectStrValid && !channelopener.connecting && !channelopener.opening
                                && root._placeChosen
                            onClicked: {
                                channelopener.connectPeer()
                                AppController.askNotificationPermissionOnce()
                            }
                        }
                        M3BusyIndicator {
                            id: connectBusy
                            visible: channelopener.connecting
                            running: visible
                            Layout.preferredWidth: 32
                            Layout.preferredHeight: 32
                        }
                    }

                    M3Text {
                        Layout.fillWidth: true
                        visible: text !== ''
                        role: 'bodyMedium'
                        color: channelopener.connectError !== '' ? m3.error : m3.surfaceOn
                        wrapMode: Text.Wrap
                        text: channelopener.connectError !== '' ? channelopener.connectError : channelopener.connectResult
                    }
                }

                // Platurum (BR-17, plan v3 §3/§3a): gossip mode. While the map of the network is loading
                // (Network.gossipMapLoading) its notice replaces the suggestion and the search; then "Suggest a
                // node" (one of the 30 largest at random; once a node is shown the same button is "Suggest another
                // node", BR-373) and the search by alias. The
                // decisions are in Python (QENetwork, QEChannelOpener); here they are only bound.
                // Aliases are chosen by the node owners: only in plain-text controls (M3Text, M3ListItem).
                M3InfoText {
                    Layout.fillWidth: true
                    visible: Config.useGossip && Network.gossipMapLoading
                    text: Network.gossipMapNotice + ' ' + qsTranslate('OpenChannelDialog', 'Meanwhile you can paste the address of a node.')
                    compact: true
                }

                ColumnLayout {
                    id: nodeChoice
                    Layout.fillWidth: true
                    visible: Config.useGossip && !Network.gossipMapLoading
                    spacing: m3.space8

                    // a Flow, not a RowLayout: with a large text size the button and the busy indicator together are
                    // wider than the column; the Flow puts the indicator on the next line instead
                    Flow {
                        Layout.fillWidth: true
                        spacing: m3.space8
                        // Platurum (BR-373): one button: "Suggest a node" until a node is shown (a suggestion or a
                        // search result), then "Suggest another node", which never gives the node shown
                        M3Button {
                            id: suggestButton
                            readonly property bool _another: channelopener.suggestion.alias !== undefined
                            variant: 'tonal'
                            text: _another ? qsTranslate('OpenChannelDialog', 'Suggest another node')
                                           : qsTranslate('OpenChannelDialog', 'Suggest a node')
                            width: Math.min(implicitWidth, content.width)  // (BR-61: as Connect)
                            // node-address fix round 1: a label wider than the column (a large text size, a long
                            // translation) takes more lines instead of ending with "…" (as ChannelBackupRestorePage's
                            // request button); M3Button's height follows its content, and it has no icon to keep
                            contentItem: M3Text {
                                role: 'labelLarge'
                                color: suggestButton._fg
                                wrapMode: Text.Wrap
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                                text: suggestButton.text
                            }
                            enabled: !Network.gossipMapLoading && !channelopener.suggesting
                            onClicked: {
                                if (_another)
                                    channelopener.suggestAnother()
                                else
                                    channelopener.suggestPeer()
                            }
                        }
                        // centred on the buttons' height, as in the row before
                        Item {
                            visible: channelopener.suggesting
                            width: 32
                            height: 48
                            M3BusyIndicator {
                                anchors.centerIn: parent
                                running: parent.visible
                                width: 32
                                height: 32
                            }
                        }
                    }

                    M3Text {
                        Layout.fillWidth: true
                        visible: text !== ''
                        role: 'bodyMedium'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        text: channelopener.suggestionError
                    }

                    // the chosen node (from a suggestion or the search)
                    M3ListGroup {
                        Layout.fillWidth: true
                        visible: channelopener.suggestion.alias !== undefined
                        M3ListItem {
                            // shows the choice, promises no tap: no pressed or hover state, no keyboard focus
                            hoverEnabled: false
                            down: false
                            focusPolicy: Qt.NoFocus
                            headline: channelopener.suggestion.alias !== undefined ? channelopener.suggestion.alias : ''
                            supporting: channelopener.suggestion.alias !== undefined ? root._nodeDetails(channelopener.suggestion) : ''
                            supportingMaxLines: 3
                        }
                    }

                    M3TextField {
                        id: searchField
                        Layout.fillWidth: true
                        // Platurum (BR-44): typed into, it rises to the top, the results get the room above the
                        // keyboard (M3KeyboardFollower)
                        riseToTop: true
                        label: qsTranslate('OpenChannelDialog', 'Search a node by name')
                        inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                        // Platurum (BR-57): the keyboard's action key is the search magnifier, and Qt for Android hands
                        // it to the field as Return, so it picks. Without this line Qt makes the action key Next while
                        // a focusable item lies below the field (QQuickTextInput::inputMethodQuery, QTBUG-61652), and
                        // its input connection then turns the key into Tab (QtInputConnection.sendKeyEvent): the focus
                        // moves on, nothing is picked. The Search key some keyboards send (the owner's Samsung one
                        // showed a magnifier) picks too: searchKeyAccepts
                        field.EnterKey.type: Qt.EnterKeySearch
                        searchKeyAccepts: true
                        // Platurum (BR-50, BR-53): the rest of the first result's name, pale after the shown text,
                        // once the results are those of this text; the search runs on the shown text, so a word
                        // Gboard is still composing counts at once
                        completion: channelopener.searchText === searchField.displayText ? channelopener.searchCompletion : ''
                        // Platurum (BR-57): the arrow at the right edge, and a tap anywhere on the field while the
                        // completion shows, take the first result as Enter does
                        completionAcceptable: true
                        completionActionName: qsTranslate('OpenChannelDialog', 'Choose the suggested node')
                        onAccepted: root._acceptSearch()
                        onCompletionAccepted: root._acceptSearch()
                        onDisplayTextChanged: searchTimer.restart()
                        Timer {
                            id: searchTimer
                            interval: 300  // debounce: the query runs once the user pauses
                            onTriggered: channelopener.searchText = searchField.displayText
                        }
                    }

                    M3Text {
                        Layout.fillWidth: true
                        role: 'bodySmall'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        text: qsTranslate('OpenChannelDialog', 'Node names are chosen by their owners and are not verified: check the node id.')
                    }

                    M3BusyIndicator {
                        visible: channelopener.searchBusy
                        running: visible
                        Layout.alignment: Qt.AlignHCenter
                        Layout.preferredWidth: 32
                        Layout.preferredHeight: 32
                    }

                    M3Text {
                        Layout.fillWidth: true
                        visible: text !== ''
                        role: 'bodyMedium'
                        color: m3.error
                        wrapMode: Text.Wrap
                        text: channelopener.searchError
                    }

                    M3Text {
                        Layout.fillWidth: true
                        visible: channelopener.searchIndexReady && searchField.displayText.trim() !== ''
                            && channelopener.searchText === searchField.displayText && channelopener.searchResults.length === 0
                        role: 'bodyMedium'
                        color: m3.surfaceVariantOn
                        text: qsTranslate('OpenChannelDialog', 'No node found')
                    }

                    M3ListGroup {
                        objectName: 'searchResults'
                        Layout.fillWidth: true
                        // Platurum (BR-498): only while the search is in use (root._resultsShown)
                        visible: channelopener.searchResults.length > 0 && root._resultsShown
                        Repeater {
                            model: channelopener.searchResults
                            delegate: M3ListItem {
                                required property var modelData
                                required property int index
                                headline: modelData.alias
                                supporting: root._nodeDetails(modelData)
                                supportingMaxLines: 3
                                onClicked: root._pickSearchResult(index)
                            }
                        }
                    }
                }

                // amount (OpenChannelDialog.qml:165-227)
                M3AmountField {
                    id: amountBtc
                    Layout.fillWidth: true
                    readOnly: is_max.checked
                    onTextAsSatsChanged: {
                        if (!is_max.checked)
                            channelopener.amount = amountBtc.textAsSats
                    }

                    Connections {
                        target: channelopener.amount
                        function onSatsIntChanged() {
                            if (is_max.checked)  // amount updated by max amount estimate
                                amountBtc.text = Config.formatSatsForEditing(channelopener.amount.satsInt)
                        }
                    }

                    trailing: [
                        Switch {
                            id: is_max
                            // Platurum (BR-61): never wider than the content column (x4 in Russian «Максимум» is 376
                            // wide and widened the amount field and with it the whole column past the screen); a label
                            // too long for it ends with "…"
                            width: Math.min(implicitWidth, content.width)
                            text: qsTranslate('OpenChannelDialog', 'Max')
                            // Platurum (BR-69): a swipe up or down that starts on the switch scrolls, it never toggles
                            // (the window's Flickable takes such a swipe only while it can move that way; at its end,
                            // or with content that fits, Qt's Switch toggled on the release wherever the finger was)
                            property point _pressStart
                            property bool _swiped: false
                            checkable: !_swiped
                            onPressed: { _pressStart = Qt.point(pressX, pressY); _swiped = false }
                            onPressYChanged: {
                                var dy = Math.abs(pressY - _pressStart.y)
                                if (pressed && dy > Qt.styleHints.startDragDistance && dy > Math.abs(pressX - _pressStart.x))
                                    _swiped = true
                            }
                            onReleased: _swiped = false
                            onCanceled: _swiped = false
                            // the classic reacts to user changes only (activeFocus); onToggled is that
                            onToggled: {
                                if (_swiped) {  // (the knob was dragged sideways on the way: Qt toggles it anyway)
                                    checked = !checked
                                    return
                                }
                                channelopener.amount.isMax = checked
                                if (checked) {
                                    channelopener.updateMaxAmount()
                                }
                            }
                        }
                    ]
                }

                M3InfoText {
                    id: warning
                    Layout.fillWidth: true
                    iconStyle: M3InfoText.IconStyle.Warn
                    text: channelopener.warning
                    visible: text
                    compact: true
                }
            }
        }

        // Platurum (BR-30, plan v3): why "Open Channel..." waits ('' once there are confirmed funds), above the bar and
        // outside the scrolled content, so it is in view with the disabled button however long the content is; as
        // wide as the content and the button (centred, at most m3.maxContentWidth)
        // Platurum (BR-61): in a box of its own that never takes the scrolled content's room with a large text size:
        // at most as high as leaves the content half of the window (with the bar), at least one line of the note; a
        // longer note scrolls inside the box. A note that fits is shown as before.
        Flickable {
            id: fundingNoteBox
            readonly property real _margins: m3.space8 * 2
            readonly property real _minHeight: m3.textStyle('bodyMedium').line + 2 * m3.space12
            readonly property real _maxHeight: Math.max(_minHeight,
                                                        dialogColumn.height / 2 - buttonBar.height - _margins)
            Layout.fillWidth: true
            Layout.maximumWidth: m3.maxContentWidth
            Layout.alignment: Qt.AlignHCenter
            Layout.leftMargin: m3.screenMargin(root.width)
            Layout.rightMargin: m3.screenMargin(root.width)
            Layout.topMargin: m3.space8
            Layout.bottomMargin: m3.space8
            Layout.preferredHeight: Math.min(fundingNote.implicitHeight, _maxHeight)
            contentHeight: fundingNote.implicitHeight
            clip: true
            interactive: height < contentHeight
            boundsBehavior: Flickable.StopAtBounds
            visible: fundingNote.text !== '' && !root._searching

            M3InfoText {
                id: fundingNote
                width: fundingNoteBox.width
                compact: true
                textFormat: Text.PlainText
                // Platurum (BR-259, track open-gate): first why the backup's place is needed, then the funds
                // Platurum (BR-372): the funds part follows the button's own rule (channelopener.canFund)
                text: [root._gate ? root._gate.noteChoose : '',
                       channelopener.fundingNote].filter(function(t) { return t !== '' }).join('\n')
            }

            // shown all the time the note scrolls; Qt writes `active` itself when the box stops moving (false), which
            // also drops a binding: the handlers put the value back
            ScrollIndicator.vertical: ScrollIndicator {
                id: fundingNoteIndicator
                active: fundingNoteBox.interactive
                onActiveChanged: {
                    if (active !== fundingNoteBox.interactive && !fundingNoteBox.moving)
                        active = fundingNoteBox.interactive
                }
            }
            onInteractiveChanged: fundingNoteIndicator.active = interactive
        }

        TxDialogButtonBar {
            id: buttonBar
            Layout.fillWidth: true
            visible: !root._searching
            text: qsTranslate('OpenChannelDialog', 'Open Channel...')
            iconName: 'check'
            // Platurum (BR-30): the dialog opens without funds too; opening waits for funds — Platurum (BR-372): the
            // coins Max uses ("Spend unconfirmed" on: unconfirmed ones too) above the reserve (channelopener.canFund)
            // Platurum (BR-39): and not while Connect runs from this window
            // Platurum (BR-259, track open-gate): and only once a place of the backup is chosen
            enabled: channelopener.valid && channelopener.canFund && !channelopener.connecting
                && root._placeChosen
            onClicked: channelopener.openChannel()
        }
    }

    Component {
        id: confirmOpenChannelDialog
        ConfirmTxDialog {
            amountLabelText: qsTranslate('OpenChannelDialog', 'Channel capacity')
            sendButtonText: qsTranslate('OpenChannelDialog', 'Open Channel')
            finalizer: channelopener.finalizer
        }
    }

    ChannelOpener {
        id: channelopener
        wallet: Daemon.currentWallet
        // Platurum: a node chosen in Python (suggestion, search) shows in the URI field, which otherwise would
        // write its old text back when it loses the focus
        onConnectStrChanged: {
            if (Config.useGossip && nodeUri.text !== channelopener.connectStr)
                nodeUri.text = channelopener.connectStr
        }
        onAuthRequired: (method, authMessage) => {
            app.handleAuthRequired(channelopener, method, authMessage)
        }
        onValidationError: (code, message) => {
            if (code == 'invalid_nodeid') {
                var dialog = app.messageDialog.createObject(app, {
                    title: qsTranslate('OpenChannelDialog', 'Error'),
                    iconName: 'warning',
                    text: message
                })
                dialog.open()
            }
        }
        onConflictingBackup: (message) => {
            var dialog = app.messageDialog.createObject(app, {
                text: message,
                yesno: true
            })
            dialog.open()
            dialog.accepted.connect(function() {
                channelopener.openChannel(true)
            })
        }
        onFinalizerChanged: {
            var dialog = confirmOpenChannelDialog.createObject(app, {
                satoshis: channelopener.amount
            })
            dialog.accepted.connect(function() {
                dialog.finalizer.signAndSend()
            })
            dialog.open()
        }
        onChannelOpening: (peer) => {
            console.log('Channel is opening')
            app.channelOpenProgressDialog.resetDialog()
            app.channelOpenProgressDialog.gate = root._gate  // Platurum (BR-259, track open-gate): saving / failed / asked
            app.channelOpenProgressDialog.peer = peer
            app.channelOpenProgressDialog.open()
        }
        onChannelOpenError: (message) => {
            app.channelOpenProgressDialog.state = 'failed'
            app.channelOpenProgressDialog.error = message
        }
        onChannelOpenSuccess: (cid, has_onchain_backup, min_depth, tx_complete) => {
            var message = qsTranslate('OpenChannelDialog', 'Channel established.') + ' '
                    + qsTranslate('OpenChannelDialog', 'This channel will be usable after %1 confirmation',
                                  'This channel will be usable after %1 confirmations', min_depth).arg(min_depth)
            if (!tx_complete) {
                message = message + '\n\n' + qsTranslate('OpenChannelDialog', 'Please sign and broadcast the funding transaction.')
                channelopener.wallet.historyModel.initModel(true) // local tx doesn't trigger model update
            }
            // Platurum (BR-259, track open-gate, design v2 §2.4/§2.5): what happened to the backup; with "Share
            // manually" ticked the window offers "Share the backup" (the single-channel backup window is gone)
            if (tx_complete && root._gate) {
                var lines = root._gate.outcomeLines(cid)
                if (lines.length)
                    message = message + '\n\n' + lines.join('\n')
                app.channelOpenProgressDialog.shareBackup = root._gate.manualTicked
            }
            app.channelOpenProgressDialog.state = 'success'
            app.channelOpenProgressDialog.info = message
            // TODO: handle incomplete TX
            root.close()
        }
    }

    FontMetrics {
        id: nodeUriFontMetrics
        font: nodeUri.font
    }
}
