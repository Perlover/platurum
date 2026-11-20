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
// hint, the same validation, the scanner closed); without gossip the choice of a trampoline node, a random one
// preselected; the amount (written to channelopener.amount unless Max) with Max (isMax + updateMaxAmount(), the
// field read-only and filled from the max estimate); the warning of the opener; "Open Channel..." enabled when
// valid -> openChannel(); the ChannelOpener object and all its handlers: authRequired, validationError
// ('invalid_nodeid'), conflictingBackup (yes -> openChannel(true)), finalizerChanged -> ConfirmTxDialog (the
// Material 3 one, "Channel capacity" / "Open Channel", accepted -> signAndSend()), channelOpening /
// channelOpenError / channelOpenSuccess -> app.channelOpenProgressDialog (the history refreshed for an incomplete
// funding transaction, the channel backup handed over when it has no on-chain backup, this dialog closed).
// Differences: Material 3 look (the top bar of M3FullScreenDialog, X closes; M3TextArea with Paste and Scan as icon
// buttons; the trampoline node as an M3SelectRow; M3AmountField with the Max switch; "Open Channel..." in the bar at
// the bottom). Max is written on onToggled (user change only, as the classic onCheckedChanged + activeFocus); the
// trampoline node is written on the user's choice (the classic onCurrentValueChanged + activeFocus) and at start.
// New Material 3 calls pass the Material 3 warning glyph (the Material 3 MessageDialog takes it as is).
// Platurum (BR-30): the dialog opens without funds (suggestion and search to look at); "Open Channel..." also needs a
// confirmed balance, and the note above the bar (QEWallet.channelFundingNote) says why.
// Platurum (track channel-window): Connect under the node field connects without opening a channel (BR-39); node
// rows show no capacity (BR-47); the search lists names starting with the typed text first, shows the rest of the
// first one pale in the field, and Enter takes it (BR-50).
// Strings keep the translation context of the classic file (qsTranslate('OpenChannelDialog', ...)).
M3FullScreenDialog {
    id: root

    title: qsTranslate('OpenChannelDialog', 'Open Lightning Channel')
    iconSource: Qt.resolvedUrl('../../icons/m3/bolt.png')

    // the trampoline node shown by the select row (OpenChannelDialog.qml:145-161)
    property string _trampolineNode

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
    readonly property bool _searching: searchField.field.activeFocus && app.keyboardFreeZone.state === 'visible'

    // Platurum (BR-44, BR-50): a pick from the search, by a tap on a result or by Enter, ends the typing (a list
    // item takes no focus): the keyboard closes, the note and the button bar come back (as M3DialogBase's tap)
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
                            icon.source: Qt.resolvedUrl('../../icons/m3/content_paste.png')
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
                            icon.source: Qt.resolvedUrl('../../icons/m3/qr_code_scanner.png')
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
                            enabled: channelopener.connectStrValid && !channelopener.connecting && !channelopener.opening
                            onClicked: channelopener.connectPeer(allowIncoming.visible && allowIncoming.checked)
                        }
                        BusyIndicator {
                            id: connectBusy
                            visible: channelopener.connecting
                            running: visible
                            Layout.preferredWidth: 32
                            Layout.preferredHeight: 32
                        }
                    }

                    // Platurum (BR-52): while the core refuses incoming channels (its own condition,
                    // lnworker.has_recoverable_channels(), as the Channels tab's node id row; read when the dialog is
                    // made, the factory makes it per open), a node connected with this checked may open one channel to
                    // the wallet; Connect with it unchecked takes such an allowance back
                    M3CheckRow {
                        id: allowIncoming
                        visible: Daemon.currentWallet.lightningHasRecoverableChannels
                        text: qsTranslate('OpenChannelDialog', 'Allow this node to open a channel to me')
                        checked: false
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
                // node" (one of the 30 largest at random, "Another node" again) and the search by alias. The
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

                    // a Flow, not a RowLayout: with a large text size the two buttons together are wider than the
                    // column (x2 on a 360 dp phone); a RowLayout cannot shrink them and widened the whole column (search
                    // field, results) past the screen; the Flow puts "Another node" on the next line instead
                    Flow {
                        Layout.fillWidth: true
                        spacing: m3.space8
                        M3Button {
                            variant: 'tonal'
                            text: qsTranslate('OpenChannelDialog', 'Suggest a node')
                            width: Math.min(implicitWidth, content.width)  // (BR-61: as Connect)
                            enabled: !Network.gossipMapLoading && !channelopener.suggesting
                            onClicked: channelopener.suggestPeer()
                        }
                        M3Button {
                            variant: 'text'
                            visible: channelopener.suggestion.alias !== undefined
                            text: qsTranslate('OpenChannelDialog', 'Another node')
                            width: Math.min(implicitWidth, content.width)  // (BR-61: as Connect)
                            enabled: !Network.gossipMapLoading && !channelopener.suggesting
                            onClicked: channelopener.suggestAnother()
                        }
                        // centred on the buttons' height, as in the row before
                        Item {
                            visible: channelopener.suggesting
                            width: 32
                            height: 48
                            BusyIndicator {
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

                    BusyIndicator {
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
                        Layout.fillWidth: true
                        visible: channelopener.searchResults.length > 0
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

                // trampoline (OpenChannelDialog.qml:144-161)
                M3ListGroup {
                    Layout.fillWidth: true
                    visible: !Config.useGossip

                    M3SelectRow {
                        headline: qsTr('Trampoline node')
                        model: channelopener.trampolineNodeNames
                        currentValue: root._trampolineNode
                        onSelected: (value) => {
                            root._trampolineNode = value
                            channelopener.connectStr = value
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
                text: Daemon.currentWallet ? Daemon.currentWallet.channelFundingNote : ''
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
            icon.source: Qt.resolvedUrl('../../icons/m3/check.png')
            // Platurum (BR-30): the dialog opens without funds too; opening waits for confirmed funds
            // Platurum (BR-39): and not while Connect runs from this window
            enabled: channelopener.valid && Daemon.currentWallet.confirmedBalance.satsInt > 0 && !channelopener.connecting
            onClicked: channelopener.openChannel()
        }
    }

    // preselect a random node (OpenChannelDialog.qml:154-160)
    Component.onCompleted: {
        if (!Config.useGossip && channelopener.trampolineNodeNames.length > 0) {
            var names = channelopener.trampolineNodeNames
            root._trampolineNode = names[Math.floor(Math.random() * names.length)]
            channelopener.connectStr = root._trampolineNode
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
                    iconSource: Qt.resolvedUrl('../../icons/m3/warning.png'),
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
            app.channelOpenProgressDialog.state = 'success'
            app.channelOpenProgressDialog.info = message
            if (!has_onchain_backup) {
                app.channelOpenProgressDialog.channelBackup = channelopener.channelBackup(cid)
            }
            // TODO: handle incomplete TX
            root.close()
        }
    }

    FontMetrics {
        id: nodeUriFontMetrics
        font: nodeUri.font
    }
}
