import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Shapes

import org.electrum 1.0

import "controls"

// Platurum (BR-156, BR-163): the explanation window of a field with money — "Lightning", "Can send", "Can receive" of
// the wallet and the four fields of a channel's page ("Capacity", "Local balance", "Can send", "Can receive"; design-v2
// 4.3-4.5, variant 1: a bottom sheet). Created by the factory app.explainMoney(topic, replace, channelid) (main.qml)
// from a tap on the field's row. Every part below switches on the topic's kind explicitly (lightning / canSend /
// canReceive / channel): a part of one kind never shows in another (plan v2 D8).
// The wallet's windows:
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

    property string topic: 'canSend'      // 'lightning' | 'canSend' | 'canReceive' | 'channel.<field>'
    property string channelid: ''         // the channel of a 'channel.*' topic
    property var wallet: Daemon.currentWallet
    property var m: ({})
    property var _order: []
    property var _openedWallet: null

    readonly property bool _ln: topic === 'lightning'
    readonly property bool _send: topic === 'canSend'
    readonly property bool _recv: topic === 'canReceive'
    readonly property bool _chan: topic.indexOf('channel.') === 0
    readonly property string _field: _chan ? topic.slice(8) : ''   // capacity | local | canSend | canReceive
    // the wallet's figures are known (the map has its kind): without them (explainMoney's error path, plan v2 D2) the
    // window shows its texts and nothing that states a figure of the wallet — no first sentence, no "Your figures"
    // link, no block; the example and the routing allowance item only from the general part the map still carries
    readonly property bool _known: m.kind !== undefined
    readonly property var _rows: m.rows ? m.rows : []
    readonly property int _channels: m.channels ? m.channels : 0
    readonly property int _backups: m.backups ? m.backups : 0

    title: _send ? qsTranslate('ExplainMoney', 'Can send')
         : _recv ? qsTranslate('ExplainMoney', 'Can receive')
         : _ln ? qsTranslate('ExplainMoney', 'Lightning')
         : _field === 'capacity' ? qsTranslate('ExplainMoney', 'Capacity')
         : _field === 'local' ? qsTranslate('ExplainMoney', 'Local balance')
         : _field === 'canSend' ? qsTranslate('ExplainMoney', 'Can send')
         : qsTranslate('ExplainMoney', 'Can receive')

    function refresh() {
        if (root._chan) {   // a channel's windows: its map, no rows (BR-163)
            if (root.wallet && typeof root.wallet.explainChannel === 'function') {
                var c = root.wallet.explainChannel(root.channelid)
                root.m = c ? c : ({})
            }
            return
        }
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
        case 'frozen_r': return qsTranslate('ExplainMoney', 'frozen by you for receiving')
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
        // receiving: the node's side is what could come in (BR-163); sending: the user's side
        var side = root._recv ? (r.R === null || r.R === undefined ? '' : root._nodeHas(r.R)) : root._youHave(r.L)
        return (why !== '' ? root._t(why) + (side !== '' ? ' · ' : '') : '') + side
    }
    function _nodeHas(R) {
        return root._t(qsTranslate('ExplainMoney', 'the node has %1')).arg(root._num(R))
    }
    // a counted row of "Can receive" (design-v2 5.3 mirrored): what holds what the node can bring in one payment
    function _recvSub(r) {
        var s
        switch (r.hold) {
        case 'peer':
            s = root._t(qsTranslate('ExplainMoney', 'the node has %1 · limit per payment %2')).arg(root._num(r.R)).arg(root._num(r.N))
            break
        case 'short':
            s = root._t(qsTranslate('ExplainMoney', 'the node has %1; you lack the channel fee, only small payments come in')).arg(root._num(r.R))
            break
        case 'slots':
            s = root._t(qsTranslate('ExplainMoney', 'the node has %1; every slot for payments in flight is taken')).arg(root._num(r.R))
            break
        case 'below':
            var has = root._num(r.R)
            if (r.P > 0)
                has += ' − ' + root._t(qsTranslate('ExplainMoney', 'in flight %1')).arg(root._num(r.P))
            s = root._t(qsTranslate('ExplainMoney', 'the node has %1, no more than the reserve %2')).arg(has).arg(root._num(r.r))
            break
        case 'bal':
            var terms = [root._nodeHas(r.R)]
            if (r.P > 0)
                terms.push(root._t(qsTranslate('ExplainMoney', 'in flight %1')).arg(root._num(r.P)))
            if (r.r > 0)
                terms.push(root._t(qsTranslate('ExplainMoney', 'reserve %1')).arg(root._num(r.r)))
            if (r.f > 0)
                terms.push(root._t(qsTranslate('ExplainMoney', 'fees %1')).arg(root._num(r.f)))
            s = terms.join(' − ')
            break
        default:
            s = root._nodeHas(r.R)
        }
        return [s].concat(r.closingNote ? [root._t(root._why('closing_in'))] : []).join(' · ')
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
        : _ln
        ? _t(qsTranslate('ExplainMoney', '%1 is your money in Lightning channels: your side of every channel, online or not. A closing channel does not leave this total at once: its row below says whether it is still in.')).arg('<b>' + m3.styledText(Config.formatSats(m.total || 0, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>')
        : _recv
        ? _t(qsTranslate('ExplainMoney', 'Right now your channels can take at most %1 in one incoming payment.')).arg('<b>' + m3.styledText(Config.formatSats(m.total || 0, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>')
        : _chanLead()

    // the general items: [term, phrase]
    readonly property var _items: _recv
        ? [[qsTranslate('ExplainMoney', "The node's side."),
            qsTranslate('ExplainMoney', "A payment to you moves money from the node's side to yours: you can receive at most what the node has there; your own money does not help.")],
           [qsTranslate('ExplainMoney', 'Reserve and channel fees.'),
            qsTranslate('ExplainMoney', 'The node keeps a reserve too and, if it opened the channel, money for fees.')],
           [qsTranslate('ExplainMoney', 'Limit per payment.'),
            qsTranslate('ExplainMoney', 'Each side of a channel sets how much money can be on its way through the channel at once — an amount, not a number of payments; each payment to you can be at most the smaller of the two.')],
           [qsTranslate('ExplainMoney', 'One channel.'),
            qsTranslate('ExplainMoney', 'The wallet does not count on the sender splitting a payment, so the largest channel counts, not the sum.')],
           [qsTranslate('ExplainMoney', 'Channels left out.'),
            qsTranslate('ExplainMoney', 'Offline, opening, closing, frozen for receiving.')]]
        : _send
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

    // --- the windows of a channel's fields (BR-163, design-v2 4.4) ---
    // a channel's amounts exactly as its page's row shows them (M3Amount: Config.formatMilliSats of the amount; O1).
    // The amount object is the wallet's (an Amount cannot be created in QML: QEAmount's constructor takes no parent)
    function _amt(msat) {
        return root.wallet.explainAmount(msat)
    }
    // an amount alone in a card row (the user's unit, the unit grey; `strong`: a total)
    function _aloneMsat(msat, strong) {
        if (msat === 0)
            return root._alone(0, strong)
        var unit = Config.baseUnit
        var s = m3.satsMarkupLine('', Config.formatMilliSats(root._amt(msat)), unit, '')
        var tail = m3.styledText(unit)
        if (s.slice(-tail.length) === tail) {
            var head = s.slice(0, -tail.length)
            s = (strong ? '<b>' + head + '</b>' : head) + '<font color="' + m3.surfaceVariantOn + '">' + tail + '</font>'
        } else if (strong) {
            s = '<b>' + s + '</b>'
        }
        return s
    }
    // a channel's amount inside a sub-line: no unit, never split
    function _msatNum(msat) {
        return m3.styledText(m3.satsSpaces(Config.formatMilliSats(root._amt(msat))).replace(/ /g, ' '))
    }
    readonly property var _side: _field === 'canSend' ? m.send : _field === 'canReceive' ? m.recv : null
    readonly property string _localStatus: m.local ? m.local.status : ''
    // the sentence of "Local balance" by its status (design-v2 4.4 table), with the tail where it says
    function _localText(withTail) {
        var first = ''
        switch (root._localStatus) {
        case 'open':
            first = qsTranslate('ExplainMoney', 'Your side of the channel: your money, part of your Lightning balance.')
            break
        case 'opening':
            first = qsTranslate('ExplainMoney', 'While the channel is opening this row says “n/a”, but this money is already in your Lightning balance.')
            break
        case 'closing_in':
            first = qsTranslate('ExplainMoney', 'The channel is closing, but this money is still in your Lightning balance for now.')
            break
        case 'closing_out':
            return root._t(qsTranslate('ExplainMoney', 'The channel is closing: this money is no longer in your Lightning balance, so the row says “n/a”; ≈ %1 will come back as regular (on-chain) bitcoin.')).arg(m3.styledText(Config.formatSats(root.m.local.L, true).replace(/ (?=\S+$)/, ' ')))
        case 'closed':
            return root._t(qsTranslate('ExplainMoney', 'The channel is closed: this money is no longer in Lightning; your part is being swept as regular (on-chain) bitcoin.'))
        case 'backup':
            return root._t(qsTranslate('ExplainMoney', 'This is a channel backup: the amounts are unknown; the money comes back as regular bitcoin when the channel closes.'))
        default:
            return ''
        }
        if (withTail)
            first += ' ' + qsTranslate('ExplainMoney', 'When the channel closes it comes back as regular (on-chain) bitcoin; the network fee is usually paid by whoever opened the channel.')
        return root._t(first)
    }
    // the kind of a side's window, by the reason of the wallet's window (the same rows of the same snapshot): 'in' (it
    // counts, or it can carry a payment anyway), 'out' (not now: the reason, by its last state), 'closing' (the
    // sentence of "Local balance" only: such a channel carries no payment any more)
    function _sideKind(side) {
        if (!side)
            return ''
        if (['closing_in', 'closing_out', 'closed'].indexOf(side.reason) >= 0)
            return 'closing'
        if (['ok', 'frozen_recv', 'tramp_other', 'other'].indexOf(side.reason) >= 0)
            return 'in'
        return 'out'
    }
    readonly property string _kind: _sideKind(_side)
    function _chanLead() {
        if (root._field === 'capacity')
            return root._t(qsTranslate('ExplainMoney', "All the money in the channel: your side and the node's side together. While the channel is open it stays the same: payments only move money from one side to the other."))
        if (root._field === 'local')
            return root._localText(['open', 'opening', 'closing_in'].indexOf(root._localStatus) >= 0)
        var sd = root._side
        if (!sd)
            return ''
        if (root._kind === 'closing')
            return root._localText(false)
        if (root._field === 'canSend') {
            if (root._kind === 'in')
                return root._t(qsTranslate('ExplainMoney', 'Right now one payment through this channel can carry at most %1.')).arg('<b>' + m3.styledText(Config.formatMilliSats(root._amt(sd.gives), true).replace(/ (?=\S+$)/, ' ')) + '</b>')
            return root._t(qsTranslate('ExplainMoney', 'Right now nothing can be sent through this channel: %1. It is not counted in the wallet’s “Can send”; by its last state, at most %2.')).arg(root._t(root._why(sd.reason))).arg(m3.styledText(Config.formatMilliSats(root._amt(sd.gives), true).replace(/ (?=\S+$)/, ' ')))
        }
        if (root._kind === 'in')
            return root._t(qsTranslate('ExplainMoney', 'Right now one payment can bring at most %1 through this channel.')).arg('<b>' + m3.styledText(Config.formatMilliSats(root._amt(sd.gives), true).replace(/ (?=\S+$)/, ' ')) + '</b>')
        return root._t(qsTranslate('ExplainMoney', 'Right now nothing can come in through this channel: %1. It is not counted in the wallet’s “Can receive”; by its last state, at most %2.')).arg(root._t(root._why(sd.reason))).arg(m3.styledText(Config.formatMilliSats(root._amt(sd.gives), true).replace(/ (?=\S+$)/, ' ')))
    }
    // the line under the card: how the channel goes into the wallet's figure ('' = none)
    function _chanIn() {
        var sd = root._side
        if (!sd || root._kind !== 'in' || sd.reason === 'other')
            return ''
        if (root._field === 'canSend')
            return sd.reason === 'tramp_other'
                ? qsTranslate('ExplainMoney', 'It does not add up to the wallet’s “Can send”: that counts the channels of one trampoline node, and this one goes through another.')
                : qsTranslate('ExplainMoney', 'Counted in the wallet’s “Can send”; there the routing fee allowance is then held back from the total.')
        return qsTranslate('ExplainMoney', 'Counted in the wallet’s “Can receive”; there only the largest channel counts, not the sum.')
    }
    // the sentence of a card without arithmetic (holds slots / below / short; '' for a card whose reads were torn)
    function _cardHold(card) {
        var send = root._field === 'canSend'
        var L = root._msatNum(card.L)
        switch (card.hold) {
        case 'short':
            return send ? root._t(qsTranslate('ExplainMoney', 'you have %1; the node lacks the channel fee, only small payments pass')).arg(L)
                        : root._t(qsTranslate('ExplainMoney', 'the node has %1; you lack the channel fee, only small payments come in')).arg(L)
        case 'slots':
            return send ? root._t(qsTranslate('ExplainMoney', 'you have %1; every slot for payments in flight is taken')).arg(L)
                        : root._t(qsTranslate('ExplainMoney', 'the node has %1; every slot for payments in flight is taken')).arg(L)
        case 'below':   // the side without what is in flight is what the reserve holds (review A of part A, F2)
            L = root._msatNum(card.L - card.P)
            return send ? root._t(qsTranslate('ExplainMoney', 'you have %1, no more than the reserve %2')).arg(L).arg(root._msatNum(card.R))
                        : root._t(qsTranslate('ExplainMoney', 'the node has %1, no more than the reserve %2')).arg(L).arg(root._msatNum(card.R))
        }
        return ''
    }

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
        property string chip: ''   // BR-163: a mark under the row's name ("largest"); no item drawn without it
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
        Rectangle {
            objectName: 'explainChip'
            visible: calc.chip !== ''
            Layout.maximumWidth: calc.width
            implicitWidth: chipText.implicitWidth + 12
            implicitHeight: chipText.implicitHeight + 2
            radius: m3.radiusS
            color: m3.tertiaryContainer
            M3Text {
                id: chipText
                anchors.centerIn: parent
                width: Math.min(implicitWidth, calc.width - 12)
                role: 'labelSmall'
                color: m3.tertiaryContainerOn
                elide: Text.ElideRight
                text: calc.chip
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
                visible: root._chan ? root._lead !== '' : root._known
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space4
                role: 'bodyLarge'
                wrapMode: Text.Wrap
                textFormat: Text.StyledText
                text: root._lead
            }

            // 2. + 3. the section header with the link, the general items / paragraphs
            SectionHead {
                objectName: 'explainHead'
                visible: !root._chan
                Layout.topMargin: m3.space4
                Layout.bottomMargin: m3.space4
                jumpShown: root._known   // the link leads to the block
                text: root._send ? qsTranslate('ExplainMoney', 'Why less')
                    : root._recv ? qsTranslate('ExplainMoney', 'Where this number comes from')
                    : qsTranslate('ExplainMoney', 'Not the same as “Can send”')
            }
            ColumnLayout {
                objectName: 'explainItems'
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space12
                spacing: 6
                visible: root._send || root._recv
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
                objectName: 'explainLnP1'
                visible: root._ln
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space16
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ExplainMoney', 'One payment carries less: every channel keeps its reserve and channel fees, nodes limit each payment, and offline channels take no part.')
            }
            M3Text {
                objectName: 'explainLnH2'
                visible: root._ln
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space8
                role: 'titleSmall'
                color: m3.primary
                wrapMode: Text.Wrap
                text: qsTranslate('ExplainMoney', 'This money is yours')
            }
            M3Text {
                objectName: 'explainLnP2'
                visible: root._ln
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space16
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ExplainMoney', 'When a channel closes, your side comes back as regular (on-chain) bitcoin. The network fee for closing is usually paid by whoever opened the channel.')
            }

            // 4. the made-up example ("Can send" and "Can receive"): a dashed frame, always in sat. "Can send" in
            // trampoline mode has none: two nodes adding up is what the item "Trampoline." says does not happen
            // (BR-171, the coordinator's decision (a)); "Can receive" draws its own constants, whatever the map holds
            Item {
                id: exampleBox
                objectName: 'explainExample'
                visible: (root._send && root.m.example !== undefined && !root.m.trampoline) || root._recv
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
                        visible: root._send
                        name: root._t(qsTranslate('ExplainMoney', 'Channel with node %1').arg('A'))
                        amount: root._exSat(root.m.example ? root.m.example.a : 0)
                        sub: root._t(qsTranslate('ExplainMoney', "you have %1 · node's limit %2")).arg(root._exNum(root.m.example ? root.m.example.aL : 0)).arg(root._exNum(root.m.example ? root.m.example.a : 0))
                    }
                    CalcRow {
                        visible: root._send
                        name: root._t(qsTranslate('ExplainMoney', 'Channel with node %1').arg('B'))
                        amount: root._exSat(root.m.example ? root.m.example.b : 0)
                        sub: [root._t(qsTranslate('ExplainMoney', 'you have %1')).arg(root._exNum(root.m.example ? root.m.example.bL : 0)),
                              root._t(qsTranslate('ExplainMoney', 'reserve %1')).arg(root._exNum(root.m.example ? root.m.example.bR : 0)),
                              root._t(qsTranslate('ExplainMoney', 'fees %1')).arg(root._exNum(root.m.example ? root.m.example.bF : 0))].join(' − ')
                    }
                    CalcRow {
                        visible: root._send
                        name: root._t(qsTranslate('ExplainMoney', 'Routing allowance'))
                        amount: '−&nbsp;' + root._exSat(root.m.example ? root.m.example.fee : 0)
                    }
                    CalcRow {
                        visible: root._send
                        total: true
                        name: root._t(qsTranslate('ExplainMoney', 'Total'))
                        amount: '<b>' + root._exNum(root.m.example ? root.m.example.total : 0) + '</b><font color="'
                                + m3.surfaceVariantOn + '">&nbsp;sat</font>'
                        sub: root._t(qsTranslate('ExplainMoney', 'with a Lightning balance of %1')).arg(root._exSat(root.m.example ? root.m.example.ln : 0))
                    }
                    // "Can receive" (design-v2 6, model.py EX_RECV): A 402 700 − 4 000, B 151 200 − 1 500; the total is
                    // the largest channel, not the sum
                    CalcRow {
                        visible: root._recv
                        name: root._t(qsTranslate('ExplainMoney', 'Channel with node %1').arg('A'))
                        amount: root._exSat(398700)
                        sub: [root._t(qsTranslate('ExplainMoney', 'the node has %1')).arg(root._exNum(402700)),
                              root._t(qsTranslate('ExplainMoney', 'reserve %1')).arg(root._exNum(4000))].join(' − ')
                    }
                    CalcRow {
                        visible: root._recv
                        name: root._t(qsTranslate('ExplainMoney', 'Channel with node %1').arg('B'))
                        amount: root._exSat(149700)
                        sub: [root._t(qsTranslate('ExplainMoney', 'the node has %1')).arg(root._exNum(151200)),
                              root._t(qsTranslate('ExplainMoney', 'reserve %1')).arg(root._exNum(1500))].join(' − ')
                    }
                    CalcRow {
                        visible: root._recv
                        total: true
                        name: root._t(qsTranslate('ExplainMoney', 'Total'))
                        amount: '<b>' + root._exNum(398700) + '</b><font color="' + m3.surfaceVariantOn + '">&nbsp;sat</font>'
                        sub: root._t(qsTranslate('ExplainMoney', 'the largest channel, not the sum %1')).arg(root._exSat(548400))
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
                visible: root._known && !root._chan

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
                        visible: (root._send || root._recv) && root._channels === 0 && root._backups === 0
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
                            chip: modelData.largest ? qsTranslate('ExplainMoney', 'largest') : ''
                            sub: modelData.right !== '' ? root._outSub(modelData)
                                 : root._send ? root._sendSub(modelData)
                                 : root._recv ? root._recvSub(modelData) : root._lnSub(modelData)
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
                        visible: (root._send || root._recv) && root._channels > 0 && (root.m.counted || 0) === 0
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
                        name: root._send ? root._t(qsTranslate('ExplainMoney', 'Can send'))
                            : root._recv ? root._t(qsTranslate('ExplainMoney', 'Can receive'))
                            : root._t(qsTranslate('ExplainMoney', 'Lightning'))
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
                        visible: root._ln && (root.m.frozen || 0) > 0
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
                        visible: root._ln && (root.m.canSend || 0) < (root.m.total || 0)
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

            // the windows of a channel's "Can send" / "Can receive" (BR-163, design-v2 4.4): under the first sentence,
            // the closing note of a channel that still counts, then the card «This channel right now» (or «By its last
            // state» when it does not count now) — what available_to_spend of that side is made of, in the exact
            // amounts of the page's row — and the line saying how the channel goes into the wallet's figure
            M3Text {
                objectName: 'explainChanNote'
                visible: root._chan && root._kind === 'in' && !!root._side && !!root._side.closingNote
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space4
                role: 'bodySmall'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: root._why('closing_in')
            }
            Rectangle {
                id: cardBox
                objectName: 'explainCard'
                readonly property var card: root._side && root._side.card ? root._side.card : null
                readonly property bool arith: card !== null && card.arith === true
                readonly property bool send: root._field === 'canSend'
                visible: root._chan && (root._kind === 'in' || root._kind === 'out') && card !== null
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                implicitHeight: cardColumn.implicitHeight + 2 * m3.space12
                radius: m3.radiusM
                color: m3.surfaceContainerHigh

                ColumnLayout {
                    id: cardColumn
                    x: m3.space12
                    y: m3.space12
                    width: parent.width - 2 * m3.space12
                    spacing: 10

                    M3Text {
                        objectName: 'explainCardHead'
                        Layout.fillWidth: true
                        role: 'titleSmall'
                        wrapMode: Text.Wrap
                        text: root._kind === 'in' ? qsTranslate('ExplainMoney', 'This channel right now')
                                                  : qsTranslate('ExplainMoney', 'By its last state')
                    }
                    CalcRow {
                        objectName: 'explainCardSide'
                        name: root._t(cardBox.send ? qsTranslate('ExplainMoney', 'Your side')
                                                   : qsTranslate('ExplainMoney', "The node's side"))
                        amount: cardBox.card ? root._aloneMsat(cardBox.card.L) : ''
                        sub: cardBox.card && !cardBox.arith ? root._cardHold(cardBox.card) : ''
                    }
                    CalcRow {
                        objectName: 'explainCardFlight'
                        visible: cardBox.arith && cardBox.card.P > 0
                        name: root._t(qsTranslate('ExplainMoney', '− in flight'))
                        amount: cardBox.arith ? root._aloneMsat(cardBox.card.P) : ''
                    }
                    CalcRow {
                        objectName: 'explainCardReserve'
                        visible: cardBox.arith && cardBox.card.R > 0
                        name: root._t(qsTranslate('ExplainMoney', '− reserve'))
                        amount: cardBox.arith ? root._aloneMsat(cardBox.card.R) : ''
                    }
                    CalcRow {
                        objectName: 'explainCardFees'
                        visible: cardBox.arith && cardBox.card.F > 0
                        name: root._t(qsTranslate('ExplainMoney', '− channel fees'))
                        amount: cardBox.arith ? root._aloneMsat(cardBox.card.F) : ''
                    }
                    CalcRow {
                        objectName: 'explainCardByBalance'
                        visible: cardBox.arith
                        total: true
                        name: root._t(qsTranslate('ExplainMoney', 'By balance'))
                        amount: cardBox.arith ? root._aloneMsat(cardBox.card.B) : ''
                    }
                    CalcRow {
                        objectName: 'explainCardLimit'
                        visible: cardBox.arith
                        name: root._t(cardBox.send ? qsTranslate('ExplainMoney', 'The node lets through at once')
                                                   : qsTranslate('ExplainMoney', 'Limit per payment'))
                        amount: cardBox.arith ? root._aloneMsat(cardBox.card.N) : ''
                    }
                    CalcRow {
                        objectName: 'explainCardTotal'
                        total: true
                        name: root._t(cardBox.send ? qsTranslate('ExplainMoney', 'Can send')
                                                   : qsTranslate('ExplainMoney', 'Can receive'))
                        amount: cardBox.card ? root._aloneMsat(cardBox.card.gives, true) : ''
                        sub: cardBox.arith ? root._t(qsTranslate('ExplainMoney', 'the smaller of the two')) : ''
                    }
                }
            }
            M3Text {
                objectName: 'explainChanIn'
                visible: root._chan && text !== ''
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                role: 'bodySmall'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: root._chan ? root._chanIn() : ''
            }
        }

        ScrollIndicator.vertical: ScrollIndicator { }
    }
}
