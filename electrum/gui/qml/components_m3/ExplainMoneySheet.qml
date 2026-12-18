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
// BR-164 (design explain-money-next 4.3-4.5): two more topics. 'onchain' — what get_spendable_balance_sat() is made of
// (QEWallet.explainMoney('onchain')): the first sentence, «Where the difference comes from» with the items the wallet
// has, the block of rows adding up to «Can spend». 'pay' — the sheet «Not enough for this invoice» of the invoice page:
// its map is invoice.explainPay() (the branches of the page's own check, QEInvoice), drawn as the first sentence, the
// card «This invoice» with «Short by» and the next step right under it, «Why less» / «Where the difference comes
// from», and the block of «Can send» or the on-chain one. Before each map the invoice re-checks itself
// (invoice.recheck()); the sheet follows the page's flags and shows a refusal only while the page shows it (design 5.3).
M3BottomSheet {
    id: root

    property string topic: 'canSend'      // 'lightning' | 'canSend' | 'canReceive' | 'channel.<field>'
    property string channelid: ''         // the channel of a 'channel.*' topic
    property var wallet: Daemon.currentWallet
    property var m: ({})
    property var _order: []
    property var _openedWallet: null
    property var invoice: null            // BR-164: the invoice page's Invoice ('pay')
    property var p: ({})                  // BR-164: the map of invoice.explainPay() ('pay')
    property bool _payBusy: false
    property bool _payClosing: false

    readonly property bool _ln: topic === 'lightning'
    readonly property bool _send: topic === 'canSend'
    readonly property bool _recv: topic === 'canReceive'
    readonly property bool _chan: topic.indexOf('channel.') === 0
    readonly property bool _pay: topic === 'pay'
    readonly property bool _oc: topic === 'onchain'
    // the block «Right now in your wallet» of 'pay' is the "Can send" block or the on-chain one (by its map's kind)
    readonly property bool _bSend: _send || (_pay && m.kind === 'canSend')
    readonly property bool _bChain: _oc || (_pay && m.kind === 'onchain')
    readonly property bool _pKnown: p.code !== undefined && p.code !== 'gone'
    readonly property bool _pOk: _pKnown && p.code === 'ok'
    readonly property bool _pLn: _pKnown && p.kind === 'ln'

    readonly property string _field: _chan ? topic.slice(8) : ''   // capacity | local | canSend | canReceive
    // the wallet's figures are known (the map has its kind): without them (explainMoney's error path, plan v2 D2) the
    // window shows its texts and nothing that states a figure of the wallet — no first sentence, no "Your figures"
    // link, no block; the example and the routing allowance item only from the general part the map still carries
    readonly property bool _known: m.kind !== undefined
    readonly property var _rows: m.rows ? m.rows : []
    readonly property int _channels: m.channels ? m.channels : 0
    readonly property int _backups: m.backups ? m.backups : 0

    title: _pay ? (_pOk ? qsTranslate('ExplainMoney', 'Enough now') : qsTranslate('ExplainMoney', 'Not enough for this invoice'))
         : _oc ? qsTranslate('ExplainMoney', 'On-chain')
         : _send ? qsTranslate('ExplainMoney', 'Can send')
         : _recv ? qsTranslate('ExplainMoney', 'Can receive')
         : _ln ? qsTranslate('ExplainMoney', 'Lightning')
         : _field === 'capacity' ? qsTranslate('ExplainMoney', 'Capacity')
         : _field === 'local' ? qsTranslate('ExplainMoney', 'Local balance')
         : _field === 'canSend' ? qsTranslate('ExplainMoney', 'Can send')
         : qsTranslate('ExplainMoney', 'Can receive')

    function refresh() {
        if (root._pay) {
            root._refreshPay(true)
            return
        }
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

    // BR-164: the sheet 'pay'. `recheck`: the invoice re-checks itself first (on opening and on every balanceChanged: the
    // page's line and this map from one check); on the invoice's own signals the map is only read again. The sheet
    // believes the page (design 5.3 p.3): a refusal only while the page shows it (`insufficient`), «Enough now» only
    // while the page can pay — a disagreement keeps the previous map until the next signal settles it (at opening: no
    // figure at all until then). Anything else than ok / short.* (expired, paid, in flight, connecting…) closes it.
    function _refreshPay(recheck) {
        if (root._payBusy || root._payClosing)
            return
        root._payBusy = true
        try {
            var inv = root.invoice
            if (!inv || typeof inv.explainPay !== 'function') {
                root._closePay()
                return
            }
            if (recheck)
                inv.recheck()
            var r = inv.explainPay()
            if (!r || r.code === undefined || r.code === 'gone') {
                root._closePay()
                return
            }
            var shortCode = r.code.indexOf('short.') === 0
            if ((shortCode && !inv.insufficient) || (r.code === 'ok' && !inv.canPay))
                return
            root.p = r
            if (root.wallet && typeof root.wallet.explainMoney === 'function') {
                var b = root.wallet.explainMoney(r.kind === 'chain' ? 'onchain' : 'canSend', root._order)
                if (root._order.length === 0 && b && b.rows)
                    root._order = b.rows.map(function(x) { return x.id })
                root.m = b ? b : ({})
            }
        } finally {
            root._payBusy = false
        }
    }
    function _closePay() {
        if (root._payClosing)
            return
        root._payClosing = true
        Qt.callLater(root.closeNow)
    }
    Connections {
        target: root._pay ? root.invoice : null
        ignoreUnknownSignals: true
        function onUserinfoChanged() { root._refreshPay(false) }
        function onUserinfoStatusChanged() { root._refreshPay(false) }
        function onStatusChanged() { root._refreshPay(false) }
        function onCanPayChanged() { root._refreshPay(false) }
        function onInsufficientChanged() { root._refreshPay(false) }
        // another invoice in the same object (the page superseded, the parser cleared): this sheet is not about it
        function onInvoiceChanged() { root._closePay() }
    }
    onInvoiceChanged: {
        if (root._pay && root._openedWallet !== null && root.invoice === null)
            root._closePay()   // the invoice object went away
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
            return m3.approxIsolated(root._t(qsTranslate('ExplainMoney', 'closing, already out of Lightning · ≈ %1 will come back as regular bitcoin'))).arg(root._num(r.L))
        if (r.reason === 'closed')
            return root._t(qsTranslate('ExplainMoney', 'closed · your part is still being swept as regular bitcoin'))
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

    readonly property string _lead: _pay ? _payLead()
        : _oc ? _ocLead()
        : _send
        ? ((m.total === 0 && !m.anyOpen)
           ? _t(qsTranslate('ExplainMoney', 'Right now there is nothing to send over Lightning: there are no open channels.'))
           : _t(qsTranslate('ExplainMoney', 'At most %1 in one payment: %2 less than the Lightning balance (%3).')).arg('<b>' + m3.styledText(Config.formatSats(m.total || 0, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>').arg(m3.styledText(Config.formatSats(m.less || 0, true).replace(/ (?=\S+$)/, '\u00a0'))).arg(m3.styledText(Config.formatSats(m.lightning || 0, true).replace(/ (?=\S+$)/, '\u00a0'))))
        : _ln
        ? _t(qsTranslate('ExplainMoney', '%1 is your money in Lightning channels: your side of every channel, online or not. A closing channel does not leave this total at once: its row below says whether it is still in.')).arg('<b>' + m3.styledText(Config.formatSats(m.total || 0, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>')
        : _recv
        ? ((m.total === 0 && !m.anyOpen)
           ? _t(qsTranslate('ExplainMoney', 'Right now you cannot receive over Lightning: there are no open channels.'))
           : _t(qsTranslate('ExplainMoney', 'Right now a payment of up to %1 fits into one of your channels without splitting.')).arg('<b>' + m3.styledText(Config.formatSats(m.total || 0, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>'))
        : _chanLead()

    // --- BR-164: the sheet 'pay' (design 4.3, table 5.1) ---
    // amounts: the invoice's amount and the shortfall at the precision of «Amount to send» on the page (msat when it has
    // them: Config.formatMilliSats of the page, never rounded), the wallet's figures in whole sat; in a sentence with
    // the unit, never split from it; what can be paid bold
    function _payLead() {
        if (!root._pKnown)
            return ''
        var ln = root.p.kind === 'ln'
        switch (root.p.lead) {
        case 'ok':
            return root._t(qsTranslate('ExplainMoney', 'The invoice can be paid now: close this window and tap “Pay...”.'))
        case 'ln':
            var s = root._t(qsTranslate('ExplainMoney', 'The invoice is %1, but right now at most %2 can be sent over Lightning.')).arg(m3.styledText(Config.formatMilliSats(root._amt(root.p.A), true).replace(/ (?=\S+$)/, '\u00a0'))).arg('<b>' + m3.styledText(Config.formatSats(root.p.C, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>')
            if (root.p.lnMore === 'more')
                s += ' ' + root._t(qsTranslate('ExplainMoney', 'Your Lightning balance is larger than the invoice (%1), but less can be sent.')).arg(m3.styledText(Config.formatSats(root.p.L, true).replace(/ (?=\S+$)/, '\u00a0')))
            else if (root.p.lnMore === 'less')
                s += ' ' + root._t(qsTranslate('ExplainMoney', 'Even your whole Lightning balance (%1) is less than the invoice.')).arg(m3.styledText(Config.formatSats(root.p.L, true).replace(/ (?=\S+$)/, '\u00a0')))
            return s
        case 'ln0':
            return root._t(qsTranslate('ExplainMoney', 'The invoice is %1, but right now nothing can go over Lightning.')).arg(m3.styledText(Config.formatMilliSats(root._amt(root.p.A), true).replace(/ (?=\S+$)/, '\u00a0')))
        case 'none':
            return root._t(qsTranslate('ExplainMoney', 'The invoice is %1, but there are no open channels: nothing can be sent over Lightning.')).arg(m3.styledText(Config.formatMilliSats(root._amt(root.p.A), true).replace(/ (?=\S+$)/, '\u00a0')))
        case 'offline':
            return root._t(qsTranslate('ExplainMoney', 'The invoice is %1, but the wallet is not connected to the network: the channels are offline and nothing can go over Lightning right now.')).arg(m3.styledText(Config.formatMilliSats(root._amt(root.p.A), true).replace(/ (?=\S+$)/, '\u00a0')))
        case 'both':
            return root._t(qsTranslate('ExplainMoney', 'The invoice is %1, and right now it can be paid neither over Lightning (at most %2 can be sent) nor on-chain to its fallback address (%3 can be spent).')).arg(m3.styledText(Config.formatMilliSats(root._amt(root.p.A), true).replace(/ (?=\S+$)/, '\u00a0'))).arg('<b>' + m3.styledText(Config.formatSats(root.p.C, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>').arg('<b>' + m3.styledText(Config.formatSats(root.p.S, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>')
        case 'noln':
            return root._t(qsTranslate('ExplainMoney', 'This wallet has no Lightning, so the invoice is paid on-chain, to its fallback address, and right now %1 can be spent: too little.')).arg('<b>' + m3.styledText(Config.formatSats(root.p.S, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>')
        case 'chain':
            var c = root._t(qsTranslate('ExplainMoney', 'The invoice is %1, but right now at most %2 of your on-chain balance can be spent.')).arg(m3.styledText(Config.formatSats(root.p.Asat, true).replace(/ (?=\S+$)/, '\u00a0'))).arg('<b>' + m3.styledText(Config.formatSats(root.p.S, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>')
            if (root.p.chainMore)
                c += ' ' + root._t(qsTranslate('ExplainMoney', '“On-chain” on the home screen is larger (%1), but not all of it can be spent.')).arg(m3.styledText(Config.formatSats(root.p.H, true).replace(/ (?=\S+$)/, '\u00a0')))
            return c
        }
        return ''
    }
    // the next step under «Short by» (design 4.3): rule 1 by its own words (N at the invoice's precision), rules 2-3
    // by the lines of the "Can send" window (_nextText)
    function _payNext(n) {
        if (!n)
            return ''
        switch (n.key) {
        case 'offline':
            return root._t(qsTranslate('ExplainMoney', 'Once %1 is back online: up to %2, at least the invoice.')).arg(root._t(n.name)).arg(m3.styledText(Config.formatMilliSats(root._amt(n.N), true).replace(/ (?=\S+$)/, '\u00a0')))
        case 'offline.low':
            return root._t(qsTranslate('ExplainMoney', 'Once %1 is back online: up to %2, still less than the invoice.')).arg(root._t(n.name)).arg(m3.styledText(Config.formatMilliSats(root._amt(n.N), true).replace(/ (?=\S+$)/, '\u00a0')))
        case 'offline.n':
            return root._t(qsTranslate('ExplainMoney', 'Once the offline channel (%1) is back: up to %2, at least the invoice.', 'Once the offline channels (%1) are back: up to %2, at least the invoice.', n.n).arg(n.n)).arg(m3.styledText(Config.formatMilliSats(root._amt(n.N), true).replace(/ (?=\S+$)/, '\u00a0')))
        case 'offline.n.low':
            return root._t(qsTranslate('ExplainMoney', 'Once the offline channel (%1) is back: up to %2, still less than the invoice.', 'Once the offline channels (%1) are back: up to %2, still less than the invoice.', n.n).arg(n.n)).arg(m3.styledText(Config.formatMilliSats(root._amt(n.N), true).replace(/ (?=\S+$)/, '\u00a0')))
        case 'net':
            return root._t(qsTranslate('ExplainMoney', 'Once the wallet is connected: up to %1, at least the invoice.')).arg(m3.styledText(Config.formatMilliSats(root._amt(n.N), true).replace(/ (?=\S+$)/, '\u00a0')))
        case 'net.low':
            return root._t(qsTranslate('ExplainMoney', 'Once the wallet is connected: up to %1, still less than the invoice.')).arg(m3.styledText(Config.formatMilliSats(root._amt(n.N), true).replace(/ (?=\S+$)/, '\u00a0')))
        }
        return root._nextText(n)
    }
    // the amount to send as a card's row, at the page's precision: the page draws a Lightning invoice's amount in msat
    // (InvoicePage: Config.formatMilliSats) whatever pays it — short.noln too, whose kind is 'chain' (the fallback
    // address pays it, its block is the on-chain one) while A is still the invoice's msat (review A1)
    function _payAmount() {
        return root.p.kind === 'ln' || root.p.code === 'short.noln' ? root._aloneMsat(root.p.A) : root._alone(root.p.Asat)
    }

    // --- BR-164: the "On-chain" window (design 4.4) ---
    function _ocLead() {
        if (!root._known || root.m.kind !== 'onchain')
            return ''
        var s = root._t(qsTranslate('ExplainMoney', '%1 is your regular (on-chain) bitcoin.')).arg('<b>' + m3.styledText(Config.formatSats(root.m.home, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>')
        if (root.m.total < root.m.home)
            return s + ' ' + root._t(qsTranslate('ExplainMoney', 'Right now at most %1 can be spent.')).arg('<b>' + m3.styledText(Config.formatSats(root.m.total, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>')
        if (root.m.total > root.m.home)
            return s + ' ' + root._t(qsTranslate('ExplainMoney', 'Right now more can be spent, up to %1: incoming bitcoin can be spent before it is confirmed.')).arg('<b>' + m3.styledText(Config.formatSats(root.m.total, true).replace(/ (?=\S+$)/, '\u00a0')) + '</b>')
        return s + ' ' + root._t(qsTranslate('ExplainMoney', 'All of it can be spent.'))
    }
    // «Where the difference comes from»: only the items the wallet has, the network fee always
    readonly property var _ocItems: _oc && m.kind === 'onchain'
        ? (m.anchors ? [[qsTranslate('ExplainMoney', 'Channel protection reserve.'),
                         qsTranslate('ExplainMoney', 'While you have Lightning channels, %1 stay on the on-chain balance: without them the money of a channel closed by force could not be taken back.').arg(Config.formatSats(m.reserveRule, true).replace(/ (?=\S+$)/, '\u00a0'))]] : [])
          .concat(m.frozen > 0
                  ? [[qsTranslate('ExplainMoney', 'Frozen.'),
                      qsTranslate('ExplainMoney', 'Coins and addresses you froze are not spent; the wallet also holds back doubtful coins itself, small unconfirmed ones for instance.')]] : [])
          .concat(m.unconf > 0 || m.confirmedOnly
                  ? [[qsTranslate('ExplainMoney', 'Unconfirmed.'),
                      qsTranslate('ExplainMoney', 'Incoming bitcoin can be spent before it is confirmed while “Spend unconfirmed” is on (the default); “On-chain” counts it once confirmed.')]] : [])
          .concat([[qsTranslate('ExplainMoney', 'Network fee.'),
                    qsTranslate('ExplainMoney', 'Not part of this figure: it is added to the amount when you pay.')]])
        : []
    // the rows of the on-chain block (design 4.4 table): [objectName, name, sign, amount, sub]; each one only when it
    // holds something (the reserve whenever the wallet keeps one)
    readonly property var _ocRows: _bChain && m.kind === 'onchain'
        ? [['explainOcHome', qsTranslate('ExplainMoney', 'On-chain (as on the home screen)'), '', m.home, '']]
          .concat(m.unconf > 0 ? [['explainOcUnconf', qsTranslate('ExplainMoney', 'Not confirmed yet'), '+', m.unconf,
                                   qsTranslate('ExplainMoney', 'incoming; “On-chain” counts it once confirmed')]] : [])
          .concat(m.frozen > 0
                  ? [['explainOcFrozen', qsTranslate('ExplainMoney', 'Frozen'), '−', m.frozen,
                      m.frozenAuto === 0 ? qsTranslate('ExplainMoney', 'by you')
                      : m.frozenUser === 0 ? qsTranslate('ExplainMoney', 'by the wallet')
                      : 'MIX']] : [])
          .concat(m.immature > 0 ? [['explainOcImmature', qsTranslate('ExplainMoney', 'Not mature yet'), '−', m.immature,
                                     qsTranslate('ExplainMoney', 'mined coins can be spent after 100 blocks')]] : [])
          .concat(m.unconfOff > 0 ? [['explainOcUnconfOff', qsTranslate('ExplainMoney', 'Unconfirmed, not spent'), '−',
                                      m.unconfOff, qsTranslate('ExplainMoney', '“Spend unconfirmed” is off')]] : [])
          // upstream-490 E7: coins a transaction of the wallet's own sweeps is signing or waiting on (upstream #11377)
          .concat(m.held > 0 ? [['explainOcHeld', qsTranslate('ExplainMoney', 'Held for a pending transaction'), '−',
                                 m.held, qsTranslate('ExplainMoney', 'until that transaction is signed or confirmed')]] : [])
          .concat(m.anchors ? [['explainOcReserve', qsTranslate('ExplainMoney', 'Channel protection reserve'), '−',
                                m.reserveHeld, qsTranslate('ExplainMoney', 'while you have channels')]] : [])
        : []
    function _ocSub(row) {
        if (row[4] !== 'MIX')
            return root._t(row[4])
        return root._t(qsTranslate('ExplainMoney', 'by you %1, by the wallet %2')).arg(root._num(root.m.frozenUser)).arg(root._num(root.m.frozenAuto))
    }

    // the general items: [term, phrase]
    readonly property var _items: _recv
        ? [[qsTranslate('ExplainMoney', "The node's side."),
            qsTranslate('ExplainMoney', "A payment to you moves money from the node's side to yours: you can receive at most what the node has there; your own money does not help.")],
           [qsTranslate('ExplainMoney', 'Reserve and channel fees.'),
            qsTranslate('ExplainMoney', 'The node keeps a reserve too and, if it opened the channel, money for fees.')],
           [qsTranslate('ExplainMoney', 'Limit per payment.'),
            qsTranslate('ExplainMoney', 'Each side of a channel sets how much money can be on its way through the channel at once — an amount, not a number of payments; each payment to you can be at most the smaller of the two.')],
           [qsTranslate('ExplainMoney', 'One channel.'),
            // BR-540 (plan receive-parts-ui v1 D6 T4, check E7): «Can receive» on the pages is now «in parts up to ≈ M», and
            // LNURL-withdraw may ask up to M (BR-541) — the old advice «go by this amount» is no longer what the app does
            qsTranslate('ExplainMoney', 'Without splitting, a payment must fit entirely into one channel. Most wallets split a larger payment over several channels; a wallet or an LNURL-withdraw service that does not split can send at most what fits into one channel. Whether a payment arrives also depends on the route.')],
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
                      qsTranslate('ExplainMoney', 'Up to %1% (from %2) for the nodes along the way: a limit, usually less is spent.').arg(m.feePercent).arg(m3.isolated(m.feeCutoff + ' sat'))]]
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
            return m3.approxIsolated(root._t(qsTranslate('ExplainMoney', 'The channel is closing: this money is no longer in your Lightning balance, so the row says “n/a”; ≈ %1 will come back as regular (on-chain) bitcoin.'))).arg(m3.styledText(Config.formatSats(root.m.local.L, true).replace(/ (?=\S+$)/, ' ')))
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
            return qsTranslate('ExplainMoney', 'Counted in the wallet’s “Can send”; there the routing fee allowance is then held back from the total.')
        // BR-540 (plan receive-parts-ui v1 D6 T3, check E7): true of every channel counted here — «Can receive» is M now
        return qsTranslate('ExplainMoney', 'In the wallet’s “Can receive” one payment fits only into the largest channel; a payment split into parts can use several channels.')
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
            L = root._msatNum(card.free)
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

    // BR-164: a link that replaces this sheet by another window (as the "Lightning" window's link, explainLink)
    component PayLink: AbstractButton {
        id: plink
        Layout.fillWidth: true
        Layout.bottomMargin: m3.space12
        implicitHeight: Math.max(48, plinkText.implicitHeight + m3.space8)
        contentItem: RowLayout {
            spacing: 2
            M3Text {
                id: plinkText
                Layout.fillWidth: true
                role: 'labelLarge'
                color: m3.primary
                wrapMode: Text.Wrap
                textFormat: Text.StyledText
                text: plink.text
            }
            M3Icon {
                iconName: 'chevron_right'
                size: 18
                mono: true
                color: m3.primary
            }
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
                visible: root._chan ? root._lead !== '' : root._pay ? root._pKnown : root._known
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space4
                role: 'bodyLarge'
                wrapMode: Text.Wrap
                textFormat: Text.StyledText
                text: root._lead
            }

            // BR-164, 'pay' (design 4.3): the card «This invoice» — the rows of the branch of the refusal (table 5.1),
            // «Short by» and right under it the next step; the muted on-chain row of short.ln after them (§13 p.2: the
            // answer first, at 150 % too)
            Rectangle {
                id: payCard
                objectName: 'explainPayCard'
                visible: root._pay && root._pKnown
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                Layout.bottomMargin: m3.space8
                implicitHeight: payColumn.implicitHeight + 2 * m3.space12
                radius: m3.radiusM
                color: m3.surfaceContainerHigh
                readonly property bool ln: root.p.kind === 'ln'
                readonly property string code: root._pKnown ? root.p.code : ''

                ColumnLayout {
                    id: payColumn
                    x: m3.space12
                    y: m3.space12
                    width: parent.width - 2 * m3.space12
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: m3.space8
                        M3Icon {
                            iconName: payCard.ln ? 'bolt' : 'north_east'
                            size: 18
                            mono: false   // two colours on the neutral ground of the card
                        }
                        M3Text {
                            Layout.fillWidth: true
                            role: 'titleSmall'
                            wrapMode: Text.Wrap
                            text: qsTranslate('ExplainMoney', 'This invoice')
                        }
                    }
                    CalcRow {
                        objectName: 'explainPayAmount'
                        name: root._t(qsTranslate('InvoiceDialog', 'Amount to send'))
                        amount: root._pKnown ? root._payAmount() : ''
                    }
                    CalcRow {
                        objectName: 'explainPayCanSend'
                        visible: payCard.ln && root.p.code !== 'short.noln' && !(root._pOk && root.p.path === 'chain')
                        name: root._t(qsTranslate('ExplainMoney', 'Can send'))
                        amount: root._alone(root.p.C || 0)
                        sub: root.p.code === 'short.both'
                            ? [root._t(qsTranslate('ExplainMoney', 'over Lightning')),
                               root._t(qsTranslate('ExplainMoney', '%1 short')).arg(root._msatNum(root.p.D || 0))].join(' · ')
                            : root._t(qsTranslate('ExplainMoney', 'over Lightning'))
                    }
                    CalcRow {
                        objectName: 'explainPayCanSpend'
                        visible: root.p.code === 'short.both' || root.p.code === 'short.noln' || root.p.code === 'short.chain'
                                 || (root._pOk && root.p.path === 'chain')
                        name: root._t(qsTranslate('ExplainMoney', 'Can spend'))
                        amount: root._alone(root.p.S || 0)
                        sub: root.p.code === 'short.both' || root.p.code === 'short.noln'
                            ? [root._t(qsTranslate('ExplainMoney', 'on-chain, to the invoice’s fallback address')),
                               root._t(qsTranslate('ExplainMoney', 'needs more than the amount to send'))].join(' · ')
                            : (root._pOk && payCard.ln) ? root._t(qsTranslate('ExplainMoney', 'on-chain, to the invoice’s fallback address'))
                            : ''
                    }
                    CalcRow {
                        objectName: 'explainPayShort'
                        // never a «Short by» of 0 or less (a guard that should not fire)
                        visible: (root.p.code === 'short.ln' || root.p.code === 'short.chain') && (root.p.D || 0) > 0
                        total: true
                        name: root._t(qsTranslate('ExplainMoney', 'Short by'))
                        amount: !visible ? '' : payCard.ln ? root._aloneMsat(root.p.D, true) : root._alone(root.p.Dsat, true)
                    }
                    CalcRow {
                        objectName: 'explainPayEnough'
                        visible: root._pOk
                        total: true
                        name: root._t(qsTranslate('ExplainMoney', 'Enough'))
                        amount: ''
                    }
                    Repeater {
                        model: root._pKnown && root.p.next ? root.p.next : []
                        M3Text {
                            objectName: 'explainPayNext'
                            Layout.fillWidth: true
                            Layout.topMargin: -4
                            role: 'bodyMedium'
                            color: m3.surfaceOn
                            wrapMode: Text.Wrap
                            textFormat: Text.StyledText
                            text: root._payNext(modelData)
                        }
                    }
                    CalcRow {
                        objectName: 'explainPayChain'
                        visible: root.p.code === 'short.ln' && root.p.chainRow !== ''
                        muted: true
                        name: root._t(qsTranslate('ExplainMoney', 'On-chain: can spend'))
                        amount: root._t(qsTranslate('ExplainMoney', 'not usable'))
                        sub: root.p.chainRow === 'noaddr'
                            ? root._t(qsTranslate('ExplainMoney', '%1; the invoice has no address for an on-chain payment')).arg(root._num(root.p.S || 0))
                            : root._t(qsTranslate('ExplainMoney', '%1, less than the invoice too; Lightning and on-chain do not add up')).arg(root._num(root.p.S || 0))
                    }
                }
            }
            // 'pay', a Lightning branch: «Why less» while «Can send» is below the Lightning balance — the paragraph of the
            // "Lightning" window and its link to the full "Can send" window (it replaces this sheet)
            // (BR-286, plan invoice-can-send v2 D5: not for an invoice that cannot be split — `p.one`: its «Can send» is
            // one channel's, the window would show the wallet's)
            SectionHead {
                objectName: 'explainPayWhyHead'
                visible: root._pay && root._pLn && !root._pOk && (root.p.C || 0) < (root.p.L || 0) && !root.p.one
                Layout.topMargin: m3.space4
                Layout.bottomMargin: m3.space4
                jumpShown: root._known
                text: qsTranslate('ExplainMoney', 'Why less')
            }
            M3Text {
                objectName: 'explainPayWhy'
                visible: root._pay && root._pLn && !root._pOk && (root.p.C || 0) < (root.p.L || 0) && !root.p.one
                Layout.fillWidth: true
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ExplainMoney', 'One payment carries less: every channel keeps its reserve and channel fees, nodes limit each payment, and offline channels take no part.')
            }
            PayLink {
                objectName: 'explainPayWhyLink'
                visible: root._pay && root._pLn && !root._pOk && (root.p.C || 0) < (root.p.L || 0) && !root.p.one
                text: root._t(qsTranslate('ExplainMoney', 'Can send: %1, why less')).arg(m3.styledText(Config.formatSats(root.p.C || 0, true).replace(/ (?=\S+$)/, '\u00a0')))
                onClicked: app.explainMoney('canSend', true)
            }
            // 'pay', an on-chain branch: «Where the difference comes from» while «can spend» is below «On-chain»
            SectionHead {
                objectName: 'explainPayDiffHead'
                visible: root._pay && root._pKnown && !root._pLn && !root._pOk && (root.p.S || 0) < (root.p.H || 0)
                Layout.topMargin: m3.space4
                Layout.bottomMargin: m3.space4
                jumpShown: root._known
                text: qsTranslate('ExplainMoney', 'Where the difference comes from')
            }
            M3Text {
                objectName: 'explainPayDiff'
                visible: root._pay && root._pKnown && !root._pLn && !root._pOk && (root.p.S || 0) < (root.p.H || 0)
                Layout.fillWidth: true
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: qsTranslate('ExplainMoney', 'Not all on-chain money can be spent: the channel protection reserve, frozen coins and coins not mature yet stay. The network fee is added to the amount when you pay.')
            }
            PayLink {
                objectName: 'explainPayDiffLink'
                visible: root._pay && root._pKnown && !root._pLn && !root._pOk && (root.p.S || 0) < (root.p.H || 0)
                text: root._t(qsTranslate('ExplainMoney', 'Can spend: %1, where the difference comes from')).arg(m3.styledText(Config.formatSats(root.p.S || 0, true).replace(/ (?=\S+$)/, '\u00a0')))
                onClicked: app.explainMoney('onchain', true)
            }
            // 'onchain' (design 4.4): «Where the difference comes from» only when «can spend» differs from «On-chain»
            SectionHead {
                objectName: 'explainOcHead'
                visible: root._oc && root._known && root.m.total !== root.m.home
                Layout.topMargin: m3.space4
                Layout.bottomMargin: m3.space4
                text: qsTranslate('ExplainMoney', 'Where the difference comes from')
            }
            ColumnLayout {
                objectName: 'explainOcItems'
                Layout.fillWidth: true
                Layout.bottomMargin: m3.space12
                spacing: 6
                visible: root._oc && root._known && root.m.total !== root.m.home
                Repeater {
                    model: root._ocItems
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

            // 2. + 3. the section header with the link, the general items / paragraphs
            SectionHead {
                objectName: 'explainHead'
                visible: root._ln || root._send || root._recv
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

            // 4. the made-up example ("Can send" and "Can receive"): a dashed frame, always in sat; "Can receive"
            // draws its own constants, whatever the map holds
            Item {
                id: exampleBox
                objectName: 'explainExample'
                visible: (root._send && root.m.example !== undefined) || root._recv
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
                        sub: root._t(qsTranslate('ExplainMoney', 'with a Lightning balance of %1')).arg(m3.isolated(root._exSat(root.m.example ? root.m.example.ln : 0)))
                    }
                    // "Can receive" (design-v2 6, model.py EX_RECV): A 402 700 − 4 000, B 151 200 − 1 500; the total is
                    // the largest channel, not the sum — BR-540 (plan receive-parts-ui v1 D6 T2): named «In one payment»,
                    // what it is; the wallet's «Can receive» is «in parts up to ≈ M»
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
                        name: root._t(qsTranslate('ExplainMoney', 'In one payment'))
                        amount: '<b>' + root._exNum(398700) + '</b><font color="' + m3.surfaceVariantOn + '">&nbsp;sat</font>'
                        sub: root._t(qsTranslate('ExplainMoney', 'the largest channel, not the sum %1')).arg(m3.isolated(root._exSat(548400)))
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
                // BR-286 (plan invoice-can-send v2 D5, F1): no block for an invoice that cannot be split while one
                // channel can send less than the wallet — the block's «Can send» is the wallet's, the card's one channel's
                visible: root._known && !root._chan && !(root._pay && root.p.one)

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
                        visible: (root._bSend || root._recv) && root._channels === 0 && root._backups === 0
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
                                 : root._bSend ? root._sendSub(modelData)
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
                        visible: (root._bSend || root._recv) && root._channels > 0 && (root.m.counted || 0) === 0
                        Layout.fillWidth: true
                        role: 'bodyMedium'
                        wrapMode: Text.Wrap
                        text: qsTranslate('ExplainMoney', 'Right now no channel takes part.')
                    }
                    CalcRow {
                        objectName: 'explainFee'
                        visible: root._bSend && (root.m.counted || 0) > 0
                        name: root._t(qsTranslate('ExplainMoney', 'Routing allowance'))
                        amount: '−&nbsp;' + root._alone(root.m.fee || 0)
                    }
                    // BR-164: the on-chain block (design 4.4): rows that add up to «Can spend» exactly
                    Repeater {
                        model: root._ocRows
                        CalcRow {
                            objectName: modelData[0]
                            name: root._t(modelData[1])
                            amount: (modelData[2] === '+' ? '+&nbsp;' : modelData[2] === '−' ? '−&nbsp;' : '')
                                    + root._alone(modelData[3])
                            sub: modelData[4] !== '' ? root._ocSub(modelData) : ''
                        }
                    }
                    CalcRow {
                        objectName: 'explainTotal'
                        total: true
                        name: root._bChain ? root._t(qsTranslate('ExplainMoney', 'Can spend'))
                            : root._bSend ? root._t(qsTranslate('ExplainMoney', 'Can send'))
                            // BR-540 (plan receive-parts-ui v1 D6 T2): with the row «in parts» below, this total is X
                            // — «In one payment»; «Can receive» on the pages is M
                            : root._recv ? ((root.m.parts || 0) > (root.m.total || 0)
                                            ? root._t(qsTranslate('ExplainMoney', 'In one payment'))
                                            : root._t(qsTranslate('ExplainMoney', 'Can receive')))
                            : root._t(qsTranslate('ExplainMoney', 'Lightning'))
                        amount: root._alone(root.m.total || 0, true)
                    }
                    // Platurum (BR-290, plan receive-parts v1 D5 + check E5): «Can receive» with M («in parts up to ≈
                    // M», the map's `parts`, the same snapshot) above the one-payment total: M under it, and why «up to»
                    CalcRow {
                        objectName: 'explainParts'
                        visible: root._recv && (root.m.parts || 0) > (root.m.total || 0)
                        // BR-549: in the mirrored app «≈» goes from the end of the name to the amount, before its
                        // digits (the name's end is the amount's right side there, its left side in English)
                        name: m3.rtl ? root._t(qsTranslate('ExplainMoney', 'In parts — up to ≈')).replace(/[\s\u00a0]*(?:&nbsp;)*\u2248\s*$/, '')
                                     : root._t(qsTranslate('ExplainMoney', 'In parts — up to ≈'))
                        amount: m3.rtl ? '\u2066\u2248&nbsp;' + root._alone(root.m.parts || 0, true) + '\u2069'
                                       : root._alone(root.m.parts || 0, true)
                        sub: root._t(qsTranslate('ExplainMoney', 'The sender’s wallet must split the payment over several channels. Not every wallet does, and even one that does may fall short near this figure.'))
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
                        text: root._t(qsTranslate('ExplainMoney', '“Frozen” on the page (%1): the channels marked “frozen” above.')).arg(m3.styledText(Config.formatSats(root.m.frozen || 0, true).replace(/ (?=\S+$)/, '\u00a0')))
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
                    // BR-273 (plan amounts-tile D4): the last row of the "Lightning" window — «Can receive: %1 ›» opens the
                    // "Can receive" window as the link above opens "Can send" (replace); always, its figure from the same
                    // snapshot as this window (at 0 that window says why)
                    AbstractButton {
                        id: receiveLink
                        objectName: 'explainReceiveLink'
                        visible: root._ln && root._known
                        Layout.fillWidth: true
                        implicitHeight: Math.max(48, receiveLinkText.implicitHeight + m3.space8)
                        contentItem: RowLayout {
                            spacing: 2
                            M3Text {
                                id: receiveLinkText
                                objectName: 'explainReceiveLinkText'
                                Layout.fillWidth: true
                                role: 'labelLarge'
                                color: m3.primary
                                wrapMode: Text.Wrap
                                textFormat: Text.StyledText
                                // BR-540 (plan receive-parts-ui v1 D1, D2, D6 T1): M of the snapshot, «≈» before it
                                // while it is above X (`canReceiveOne`); the key stays «Can receive: %1» (fix round 1,
                                // reviews A 3, B N1: «≈» is a part of the amount). «≈ N sat» is one piece (its no-break
                                // spaces as '&nbsp;', m3.styledText) while it fits a line of the link: a large text never
                                // leaves «≈» at the end of a line and the figure on the next. A piece wider than the line
                                // would be cut anywhere — inside the figure (measured: «≈ 0.00 262 080 BT» / «C» at
                                // 150 % x 1.5 in BTC); then «≈» may end the line above and the figure with its unit keeps
                                // a line of its own, as it did before «≈»
                                text: root._t(qsTranslate('ExplainMoney', 'Can receive: %1')).arg(
                                    !_approx ? m3.styledText(_figure)
                                    : receiveFigureProbe.implicitWidth <= width ? m3.styledText(m3.approxFigure(_figure))
                                    : m3.styledText(m3.approxFigure(_figure, true)))
                                // (the figure of the sentence above — its amount among words, test_qml_sats_display)
                                readonly property string _figure: Config.formatSats(root.m.canReceive || 0, true)
                                    .replace(/ (?=\S+$)/, '\u00a0')
                                readonly property bool _approx: (root.m.canReceive || 0) > (root.m.canReceiveOne || 0)
                            }
                            // (not shown) «≈ N sat» on one line in the link's role: whether the piece fits a line
                            M3Text {
                                id: receiveFigureProbe
                                visible: false
                                role: 'labelLarge'
                                textFormat: Text.StyledText
                                text: m3.styledText(m3.approxFigure(receiveLinkText._figure))
                            }
                            M3Icon {
                                iconName: 'chevron_right'
                                size: 18
                                mono: true
                                color: m3.primary
                            }
                        }
                        onClicked: app.explainMoney('canReceive', true)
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
                        name: root._t(cardBox.send ? qsTranslate('ExplainMoney', 'The node lets through per payment')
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
