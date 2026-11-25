import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Shapes

import org.electrum 1.0

import "controls"

// Platurum (BR-156): the explanation window of a field with money — "Lightning" and "Can send" (design-v2 4.3-4.5,
// variant 1: a bottom sheet). Created by the factory app.explainMoney(topic) (main.qml) from a tap on the field's row.
// Five parts, always in this order: the first sentence with the live figure; the section header with the link to the
// user's own figures; the general items; the made-up example ("Can send" only, always in sat); the block "Right now in
// your wallet" with the wallet's own figures.
// The block comes from wallet.explainMoney(topic, order): the SAME snapshot as the figures on the page under the
// window (its total is that figure), already rounded so that the rows add up to it (QEWallet, O2-O4); this file
// only chooses the texts by the codes of the map and draws it. It is asked again on every balanceChanged; the rows
// keep the order they had when the window opened (4.5). The window closes when the wallet changes (A5).
// Own figures in the user's unit (Config.formatSats); sub-lines without the unit; the example in sat.
M3BottomSheet {
    id: root

    property string topic: 'canSend'      // 'lightning' | 'canSend'
    property var wallet: Daemon.currentWallet
    property var m: ({})
    property var _order: []
    property var _openedWallet: null

    readonly property bool _send: topic === 'canSend'
    // the wallet's figures are known (the map has its kind): without them (explainMoney's error path, plan v2 D2) the
    // window shows its texts and nothing that states a figure of the wallet — no first sentence, no "Your figures"
    // link, no block; the example and the routing allowance item only from the general part the map still carries
    readonly property bool _known: m.kind !== undefined
    readonly property var _rows: m.rows ? m.rows : []
    readonly property int _channels: m.channels ? m.channels : 0
    readonly property int _backups: m.backups ? m.backups : 0

    title: _send ? qsTranslate('ExplainMoney', 'Can send') : qsTranslate('ExplainMoney', 'Lightning')

    function refresh() {
        if (!root.wallet || typeof root.wallet.explainMoney !== 'function')
            return
        var r = root.wallet.explainMoney(root.topic, root._order)
        if (root._order.length === 0 && r && r.rows)
            root._order = r.rows.map(function(x) { return x.id })
        root.m = r ? r : ({})
    }

    Component.onCompleted: {
        root._openedWallet = root.wallet
        refresh()
    }
    onWalletChanged: {
        if (root._openedWallet !== null && root.wallet !== root._openedWallet)
            root.closeNow()
    }
    Connections {
        target: root.wallet
        ignoreUnknownSignals: true
        function onBalanceChanged() {
            if (root.visible)   // a closed window waiting for its destruction asks nothing
                root.refresh()
        }
    }

    // --- amounts ---
    // an amount alone in its place (a row's right side): the user's unit, the whole bitcoins bold, groups breakable;
    // the unit in the secondary colour and never bold (the mockups); `strong`: the digits bold (a total)
    function _alone(sats, strong) {
        var unit = Config.baseUnit
        var s = m3.satsMarkupLine('', Config.formatSats(sats), unit, '')
        var tail = m3.styledText(unit)
        if (s.slice(-tail.length) === tail) {
            var digits = s.slice(0, -tail.length)
            s = (strong ? '<b>' + digits + '</b>' : digits) + '<font color="' + m3.surfaceVariantOn + '">' + tail + '</font>'
        } else if (strong) {
            s = '<b>' + s + '</b>'
        }
        return s
    }
    // a number inside a sub-line: no unit (the row's amount carries it), never split between lines (the groups are
    // joined by non-breaking spaces: seen on the phone, Tamil in BTC «0.00 / 004 000» read as two numbers)
    function _num(sats) {
        return m3.styledText(m3.satsSpaces(Config.formatSats(sats)).replace(/ /g, '\u00a0'))
    }
    // the made-up example: always in sat, whatever the user's unit (design-v2 1, the BTC rule)
    function _exGroups(n) {
        var s = String(n)
        var out = ''
        while (s.length > 3) {
            out = ' ' + s.slice(-3) + out
            s = s.slice(0, -3)
        }
        return s + out
    }
    function _exSat(n) {
        return m3.styledText(root._exGroups(n) + ' sat')
    }
    function _exNum(n) {
        return m3.styledText(root._exGroups(n))
    }
    function _t(s) {
        return m3.styledText(s)
    }

    // --- the words of a row, by its codes (design-v2 5.2, 5.3) ---
    function _why(reason) {
        switch (reason) {
        case 'offline': return qsTranslate('ExplainMoney', 'offline')
        case 'connecting': return qsTranslate('ExplainMoney', 'connecting')
        case 'opening': return qsTranslate('ExplainMoney', 'opening, waiting for confirmations')
        case 'closing_in': return qsTranslate('ExplainMoney', 'closing, still in Lightning for now')
        case 'frozen': return qsTranslate('ExplainMoney', 'frozen by you for sending')
        case 'tramp': return qsTranslate('ExplainMoney', "can't send in trampoline mode")
        }
        return ''
    }
    function _mark(r) {
        var parts = []
        if (r.closingNote)
            parts.push(root._t(root._why('closing_in')))
        if (r.frozenMark === 'frozen')
            parts.push(root._t(root._why('frozen')))
        else if (r.frozenMark === 'tramp')
            parts.push(root._t(root._why('tramp')))
        return parts
    }
    function _right(r) {
        switch (r.right) {
        case 'not_counted': return qsTranslate('ExplainMoney', 'not counted')
        case 'not_in': return qsTranslate('ExplainMoney', 'not included')
        case 'not_added': return qsTranslate('ExplainMoney', 'does not add up')
        }
        return ''
    }
    function _youHave(L) {
        return root._t(qsTranslate('ExplainMoney', 'you have %1')).arg(root._num(L))
    }
    function _outSub(r) {
        if (r.reason === 'closing_out')
            return root._t(qsTranslate('ExplainMoney', 'closing, already out of Lightning · ≈ %1 will come back as regular bitcoin')).arg(root._num(r.L))
        if (r.reason === 'closed')
            return root._t(qsTranslate('ExplainMoney', 'closed · your part is still being swept as regular bitcoin'))
        if (r.reason === 'tramp_other')
            return root._t(qsTranslate('ExplainMoney', 'gives %1, but through another trampoline node')).arg(root._num(r.N))
        var why = root._why(r.reason)
        return (why !== '' ? root._t(why) + ' · ' : '') + root._youHave(r.L)
    }
    function _sendSub(r) {
        var s
        switch (r.hold) {
        case 'peer':
            s = root._t(qsTranslate('ExplainMoney', "you have %1 · node's limit %2")).arg(root._num(r.L)).arg(root._num(r.N))
            break
        case 'short':
            s = root._t(qsTranslate('ExplainMoney', 'you have %1; the node lacks the channel fee, only small payments pass')).arg(root._num(r.L))
            break
        case 'slots':
            s = root._t(qsTranslate('ExplainMoney', 'you have %1; every slot for payments in flight is taken')).arg(root._num(r.L))
            break
        case 'below':
            // "you have L − in flight P, no more than the reserve R": the reserve holds the side without what is in
            // flight (review A, F2); the terms are the 'bal' line's own
            var have = root._num(r.L)
            if (r.P > 0)
                have += ' − ' + root._t(qsTranslate('ExplainMoney', 'in flight %1')).arg(root._num(r.P))
            s = root._t(qsTranslate('ExplainMoney', 'you have %1, no more than the reserve %2')).arg(have).arg(root._num(r.R))
            break
        case 'bal':
            var terms = [root._youHave(r.L)]
            if (r.P > 0)
                terms.push(root._t(qsTranslate('ExplainMoney', 'in flight %1')).arg(root._num(r.P)))
            if (r.R > 0)
                terms.push(root._t(qsTranslate('ExplainMoney', 'reserve %1')).arg(root._num(r.R)))
            if (r.F > 0)
                terms.push(root._t(qsTranslate('ExplainMoney', 'fees %1')).arg(root._num(r.F)))
            s = terms.join(' − ')
            break
        default:
            s = root._youHave(r.L)
        }
        return [s].concat(root._mark(r)).join(' · ')
    }
    function _lnSub(r) {
        var parts = []
        if (r.reason !== 'ok' && root._why(r.reason) !== '')
            parts.push(root._t(root._why(r.reason)))
        return parts.concat(root._mark(r)).join(' · ')
    }

    // --- the line under the total (design-v2 4.4) ---
    function _nextText(n) {
        if (!n)
            return ''
        switch (n.key) {
        case 'offline':
            return root._t(qsTranslate('ExplainMoney', 'Once %1 is back online: up to %2.')).arg(root._t(n.name)).arg(m3.styledText(Config.formatSats(n.N, true).replace(/ (?=\S+$)/, '\u00a0')))
        case 'offline.n':
            return root._t(qsTranslate('ExplainMoney', 'Once the offline channel (%1) is back: up to %2.', 'Once the offline channels (%1) are back: up to %2.', n.n).arg(n.n)).arg(m3.styledText(Config.formatSats(n.N, true).replace(/ (?=\S+$)/, '\u00a0')))
        case 'peer':
            return root._t(qsTranslate('ExplainMoney', 'The node lets no more through in one payment: a swap will not help here, only another channel will.'))
        case 'peer.n':
            return root._t(qsTranslate('ExplainMoney', 'The nodes let no more through in one payment: a swap will not help here, only another channel will.'))
        case 'bal':
            return root._t(qsTranslate('ExplainMoney', 'A larger invoice needs another channel or a swap.'))
        }
        return ''
    }

    readonly property string _lead: _send
        ? ((m.total === 0 && !m.anyOpen)
           ? _t(qsTranslate('ExplainMoney', 'Right now there is nothing to send over Lightning: there are no open channels.'))
           : _t(qsTranslate('ExplainMoney', 'At most %1 in one payment: %2 less than the Lightning balance (%3).')).arg('<b>' + m3.styledText(Config.formatSats(m.total || 0, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>').arg(m3.styledText(Config.formatSats((m.lightning || 0) - (m.total || 0), true).replace(/ (?=\S+$)/, '\u00a0'))).arg(m3.styledText(Config.formatSats(m.lightning || 0, true).replace(/ (?=\S+$)/, '\u00a0'))))
        : _t(qsTranslate('ExplainMoney', '%1 is your money in Lightning channels: your side of every channel, online or not. A closing channel does not leave this total at once: its row below says whether it is still in.')).arg('<b>' + m3.styledText(Config.formatSats(m.total || 0, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>')

    // the general items: [term, phrase]
    readonly property var _items: _send
        ? [[qsTranslate('ExplainMoney', 'Reserve and channel fees.'),
            qsTranslate('ExplainMoney', 'Part of every channel stays with you: the reserve (usually about 1%) and, if you opened the channel, money for fees.')],
           [qsTranslate('ExplainMoney', "Node's limit."),
            qsTranslate('ExplainMoney', 'The node decides how much it lets through in one payment, sometimes less than half the channel.')],
           [qsTranslate('ExplainMoney', 'Channels left out.'),
            qsTranslate('ExplainMoney', 'Offline, opening, closing, frozen.')]]
          // %1: the percent of the user's setting (Settings, routing fee), %2: the floor, always in sat; a map without
          // the setting (an empty map) shows no such item rather than a guessed one
          .concat(m.feePercent !== undefined
                  ? [[qsTranslate('ExplainMoney', 'Routing allowance.'),
                      qsTranslate('ExplainMoney', 'Up to %1% (from %2) for the nodes along the way: a limit, usually less is spent.').arg(m.feePercent).arg(m.feeCutoff + ' sat')]]
                  : [])
          .concat(m.trampoline
                  ? [[qsTranslate('ExplainMoney', 'Trampoline.'),
                      qsTranslate('ExplainMoney', 'A payment goes through one trampoline node, so only the channels with that node add up.')]]
                  : [])
        : []

    // one row of a calculation (the example and the block): the name, the amount on the right (below the name, at the
    // right edge, when both do not fit side by side: never cut, BR-55), the sub-line under them; `muted` for a row
    // out of the calculation, `total` for the total (a line above it, the amount bold)
    component CalcRow: ColumnLayout {
        id: calc
        property string name
        property string amount     // StyledText
        property string sub        // StyledText
        property bool muted: false
        property bool total: false
        Layout.fillWidth: true
        spacing: 2

        Rectangle {
            visible: calc.total
            Layout.fillWidth: true
            Layout.topMargin: m3.space4
            Layout.bottomMargin: 8
            implicitHeight: 1
            color: m3.outline
        }
        GridLayout {
            id: calcGrid
            Layout.fillWidth: true
            columns: amountText.implicitWidth + nameText.implicitWidth + m3.space8 <= width ? 2 : 1
            columnSpacing: m3.space8
            rowSpacing: 0
            M3Text {
                id: nameText
                Layout.fillWidth: true
                role: 'bodyMedium'
                wrapMode: Text.Wrap
                textFormat: Text.StyledText
                color: calc.muted ? m3.surfaceVariantOn : m3.surfaceOn
                font.weight: calc.total ? Font.Medium : m3.textStyle('bodyMedium').weight
                text: calc.name
            }
            M3Text {
                id: amountText
                Layout.alignment: Qt.AlignRight | Qt.AlignTop
                Layout.maximumWidth: calcGrid.width
                // the word of a row out of the calculation ("not counted") is small and secondary (the mockups)
                role: calc.muted ? 'bodySmall' : 'bodyMedium'
                wrapMode: Text.Wrap
                horizontalAlignment: Text.AlignRight
                textFormat: Text.StyledText
                color: calc.muted ? m3.surfaceVariantOn : m3.surfaceOn
                text: calc.amount
            }
        }
        M3Text {
            Layout.fillWidth: true
            visible: calc.sub !== ''
            role: 'bodySmall'
            color: m3.surfaceVariantOn
            wrapMode: Text.Wrap
            textFormat: Text.StyledText
            lineHeightMode: Text.ProportionalHeight
            lineHeight: 1.0
            text: calc.sub
        }
    }

    // the section header and, on its right (or under it when both do not fit), the link to the block
    component SectionHead: GridLayout {
        id: sh
        property string text
        property bool jumpShown: true
        Layout.fillWidth: true
        columns: headText.implicitWidth + jumpRow.implicitWidth + m3.space8 <= width ? 2 : 1
        columnSpacing: m3.space8
        rowSpacing: 0
        M3Text {
            id: headText
            Layout.fillWidth: true
            role: 'titleSmall'
            color: m3.primary
            wrapMode: Text.Wrap
            text: sh.text
        }
        AbstractButton {
            id: jump
            objectName: 'explainJump'
            visible: sh.jumpShown
            Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
            // a 48 dp target that does not make the header row taller than its text: it reaches over the margins
            Layout.topMargin: -Math.max(0, (48 - Math.max(40, headText.implicitHeight)) / 2)
            Layout.bottomMargin: -Math.max(0, (48 - Math.max(40, headText.implicitHeight)) / 2)
            implicitWidth: jumpRow.implicitWidth + m3.space8
            implicitHeight: 48
            contentItem: Item {
                Row {
                    id: jumpRow
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 2
                    M3Text {
                        id: jumpText
                        anchors.verticalCenter: parent.verticalCenter
                        role: 'labelLarge'
                        color: m3.primary
                        text: qsTranslate('ExplainMoney', 'Your figures')
                    }
                    M3Icon {
                        anchors.verticalCenter: parent.verticalCenter
                        iconName: 'expand_more'
                        size: 18
                        mono: true
                        color: m3.primary
                    }
                }
            }
            onClicked: root.scrollToNow()
        }
    }

    function scrollToNow() {
        flick.contentY = Math.max(0, Math.min(nowBlock.y, flick.contentHeight - flick.height))
    }

    contentItem: Flickable {
        id: flick
        objectName: 'explainFlick'
        implicitHeight: body.implicitHeight + m3.space24
        contentHeight: body.implicitHeight + m3.space24
        // (16 to the sides, 24 after the last part: the spacing of the mockups, design-v2 10)
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: body
            x: m3.space16
            width: flick.width - 2 * m3.space16
            spacing: 0

            // 1. the first sentence
            M3Text {
                objectName: 'explainLead'
                visible: root._known
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space4
                role: 'bodyLarge'
                wrapMode: Text.Wrap
                textFormat: Text.StyledText
                text: root._lead
            }

            // 2. + 3. the section header with the link, the general items / paragraphs
            SectionHead {
                Layout.topMargin: m3.space4
                Layout.bottomMargin: m3.space4
                jumpShown: root._known   // the link leads to the block
                text: root._send ? qsTranslate('ExplainMoney', 'Why less')
                                 : qsTranslate('ExplainMoney', 'Not the same as “Can send”')
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space12
                spacing: 6
                visible: root._send
                Repeater {
                    model: root._items
                    M3Text {
                        Layout.fillWidth: true
                        role: 'bodyMedium'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        textFormat: Text.StyledText
                        text: '<font color="' + m3.surfaceOn + '"><b>' + m3.styledText(modelData[0]) + '</b></font> '
                              + m3.styledText(modelData[1])
                    }
                }
            }
            M3Text {
                visible: !root._send
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space16
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ExplainMoney', 'One payment carries less: every channel keeps its reserve and channel fees, nodes limit each payment, and offline channels take no part.')
            }
            M3Text {
                visible: !root._send
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space8
                role: 'titleSmall'
                color: m3.primary
                wrapMode: Text.Wrap
                text: qsTranslate('ExplainMoney', 'This money is yours')
            }
            M3Text {
                visible: !root._send
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space16
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ExplainMoney', 'When a channel closes, your side comes back as regular (on-chain) bitcoin. The network fee for closing is usually paid by whoever opened the channel.')
            }

            // 4. the made-up example ("Can send" only): a dashed frame, always in sat
            Item {
                id: exampleBox
                visible: root._send && root.m.example !== undefined
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space16
                implicitHeight: exampleColumn.implicitHeight + 2 * m3.space12
                Shape {
                    anchors.fill: parent
                    ShapePath {
                        strokeColor: m3.outline
                        strokeWidth: 1
                        strokeStyle: ShapePath.DashLine
                        dashPattern: [4, 3]
                        fillColor: 'transparent'
                        PathRectangle {
                            x: 0.5
                            y: 0.5
                            width: exampleBox.width - 1
                            height: exampleBox.height - 1
                            radius: m3.radiusM
                        }
                    }
                }
                ColumnLayout {
                    id: exampleColumn
                    x: m3.space12
                    y: m3.space12
                    width: parent.width - 2 * m3.space12
                    spacing: 10
                    Flow {
                        Layout.fillWidth: true
                        spacing: m3.space8
                        M3Text {
                            width: Math.min(implicitWidth, parent.width)
                            role: 'titleSmall'
                            color: m3.surfaceVariantOn
                            wrapMode: Text.Wrap
                            text: qsTranslate('ExplainMoney', 'Example')
                        }
                        Rectangle {
                            implicitWidth: tagText.implicitWidth + 12
                            implicitHeight: tagText.implicitHeight
                            radius: m3.radiusS
                            color: 'transparent'
                            border.width: 1
                            border.color: m3.outline
                            M3Text {
                                id: tagText
                                anchors.centerIn: parent
                                role: 'labelSmall'
                                color: m3.surfaceVariantOn
                                text: qsTranslate('ExplainMoney', 'made-up figures')
                            }
                        }
                    }
                    CalcRow {
                        name: root._t(qsTranslate('ExplainMoney', 'Channel with node %1').arg('A'))
                        amount: root._exSat(root.m.example ? root.m.example.a : 0)
                        sub: root._t(qsTranslate('ExplainMoney', "you have %1 · node's limit %2")).arg(root._exNum(root.m.example ? root.m.example.aL : 0)).arg(root._exNum(root.m.example ? root.m.example.a : 0))
                    }
                    CalcRow {
                        name: root._t(qsTranslate('ExplainMoney', 'Channel with node %1').arg('B'))
                        amount: root._exSat(root.m.example ? root.m.example.b : 0)
                        sub: [root._t(qsTranslate('ExplainMoney', 'you have %1')).arg(root._exNum(root.m.example ? root.m.example.bL : 0)),
                              root._t(qsTranslate('ExplainMoney', 'reserve %1')).arg(root._exNum(root.m.example ? root.m.example.bR : 0)),
                              root._t(qsTranslate('ExplainMoney', 'fees %1')).arg(root._exNum(root.m.example ? root.m.example.bF : 0))].join(' − ')
                    }
                    CalcRow {
                        name: root._t(qsTranslate('ExplainMoney', 'Routing allowance'))
                        amount: '−&nbsp;' + root._exSat(root.m.example ? root.m.example.fee : 0)
                    }
                    CalcRow {
                        total: true
                        name: root._t(qsTranslate('ExplainMoney', 'Total'))
                        amount: '<b>' + root._exNum(root.m.example ? root.m.example.total : 0) + '</b><font color="'
                                + m3.surfaceVariantOn + '">&nbsp;sat</font>'
                        sub: root._t(qsTranslate('ExplainMoney', 'with a Lightning balance of %1')).arg(root._exSat(root.m.example ? root.m.example.ln : 0))
                    }
                }
            }

            // 5. "Right now in your wallet": the wallet's own figures
            Rectangle {
                id: nowBlock
                objectName: 'explainNow'
                Layout.fillWidth: true
                implicitHeight: nowColumn.implicitHeight + 2 * m3.space12
                radius: m3.radiusM
                color: m3.surfaceContainerHigh
                visible: root._known

                ColumnLayout {
                    id: nowColumn
                    x: m3.space12
                    y: m3.space12
                    width: parent.width - 2 * m3.space12
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: m3.space8
                        M3Icon {
                            iconName: 'account_balance_wallet'
                            size: 18
                            mono: false   // two colours on the neutral ground of the block
                        }
                        M3Text {
                            Layout.fillWidth: true
                            role: 'titleSmall'
                            wrapMode: Text.Wrap
                            text: qsTranslate('ExplainMoney', 'Right now in your wallet')
                        }
                    }
                    M3Text {
                        objectName: 'explainNone'
                        visible: root._send && root._channels === 0 && root._backups === 0
                        Layout.fillWidth: true
                        role: 'bodyMedium'
                        wrapMode: Text.Wrap
                        text: qsTranslate('ExplainMoney', 'No channels. A channel is opened with “Open Channel”.')
                    }
                    Repeater {
                        model: root._rows
                        CalcRow {
                            objectName: 'explainRow'
                            property var row: modelData
                            name: root._t(modelData.name)
                            muted: modelData.right !== ''
                            amount: modelData.right !== '' ? root._t(root._right(modelData)) : root._alone(modelData.amount)
                            sub: modelData.right !== '' ? root._outSub(modelData)
                                 : root._send ? root._sendSub(modelData) : root._lnSub(modelData)
                        }
                    }
                    CalcRow {
                        objectName: 'explainBackups'
                        visible: root._backups > 0
                        muted: true
                        name: root._t(qsTranslate('ExplainMoney', 'Channel backup: %1', 'Channel backups: %1', root._backups).arg(root._backups))
                        amount: '—'
                        sub: root._t(qsTranslate('ExplainMoney', 'amounts unknown: the money comes back as regular bitcoin when the channel closes'))
                    }
                    M3Text {
                        objectName: 'explainAllOut'
                        visible: root._send && root._channels > 0 && (root.m.counted || 0) === 0
                        Layout.fillWidth: true
                        role: 'bodyMedium'
                        wrapMode: Text.Wrap
                        text: qsTranslate('ExplainMoney', 'Right now no channel takes part.')
                    }
                    CalcRow {
                        objectName: 'explainFee'
                        visible: root._send && (root.m.counted || 0) > 0
                        name: root._t(qsTranslate('ExplainMoney', 'Routing allowance'))
                        amount: '−&nbsp;' + root._alone(root.m.fee || 0)
                    }
                    CalcRow {
                        objectName: 'explainTotal'
                        total: true
                        name: root._send ? root._t(qsTranslate('ExplainMoney', 'Can send')) : root._t(qsTranslate('ExplainMoney', 'Lightning'))
                        amount: root._alone(root.m.total || 0, true)
                    }
                    M3Text {
                        objectName: 'explainNext'
                        visible: text !== ''
                        Layout.fillWidth: true
                        Layout.topMargin: -2
                        role: 'bodySmall'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        textFormat: Text.StyledText
                        text: root._send ? root._nextText(root.m.next) : ''
                    }
                    M3Text {
                        objectName: 'explainFrozenFoot'
                        visible: !root._send && (root.m.frozen || 0) > 0
                        Layout.fillWidth: true
                        role: 'bodySmall'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        textFormat: Text.StyledText
                        text: root._t(qsTranslate('ExplainMoney', '“Frozen” on the page (%1): the channels marked “frozen” or “trampoline” above.')).arg(m3.styledText(Config.formatSats(root.m.frozen || 0, true).replace(/ (?=\S+$)/, '\u00a0')))
                    }
                    AbstractButton {
                        id: link
                        objectName: 'explainLink'
                        visible: !root._send && (root.m.canSend || 0) < (root.m.total || 0)
                        Layout.fillWidth: true
                        implicitHeight: Math.max(48, linkText.implicitHeight + m3.space8)
                        contentItem: RowLayout {
                            spacing: 2
                            M3Text {
                                id: linkText
                                Layout.fillWidth: true
                                role: 'labelLarge'
                                color: m3.primary
                                wrapMode: Text.Wrap
                                textFormat: Text.StyledText
                                text: root._t(qsTranslate('ExplainMoney', 'Can send: %1, why less')).arg(m3.styledText(Config.formatSats(root.m.canSend || 0, true).replace(/ (?=\S+$)/, '\u00a0')))
                            }
                            M3Icon {
                                iconName: 'chevron_right'
                                size: 18
                                mono: true
                                color: m3.primary
                            }
                        }
                        onClicked: app.explainMoney('canSend', true)
                    }
                }
            }
        }

        ScrollIndicator.vertical: ScrollIndicator { }
    }
}
