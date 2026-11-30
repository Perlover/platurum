"""Platurum (BR-164, track explain-next): shared tools of the QML cells of the sheet «Not enough for this invoice»
('pay') and of the "On-chain" window ('onchain').

- record_pay / record_onchain(testcase, name): the maps RECORDED from the real objects — QEInvoiceParser.explainPay()
  and its page flags (insufficient, canPay) after the real update_status, QEWallet.explainMoney('canSend' /
  'onchain') — over real channels (ChannelKit) and real on-chain coins (tests/explain_next_helpers.py), the sample
  wallets of design-v2 §3 / §8 (made-up names and figures); never written by hand.
- run_pay_sheet(jobs, ...): the first batch's scene (explain_money_scene.run_sheet: the REAL ExplainMoneySheet.qml, the
  app's style, translator and catalogue, a 360 x 800 phone) with an invoice object for 'pay' (a QObject carrying the
  recorded explainPay map and flags, recording what the sheet calls) and the parts of the two new topics in its
  measure (`pay`). A job may carry `pay` (the invoice's map and flags) and actions `{'do': 'invoice', 'set': {...},
  'emit': [...]}` (the invoice changes its map / flags and emits the named signals, then the sheet's state is read) and
  `{'do': 'realtap', 'name': objectName}` (the sheet scrolled to that control, a real mouse click at its centre, then
  which window is open: `replaced`, the open window's `topic`, the number of open windows `n`; review B, B1).
"""
import json

from electrum.util import now

from . import explain_money_scene as base
from .explain_money_scene import CASES, M

ANCHOR_RESERVE = 10_000
H = 600_000   # MockBlockchain's height
PLAIN_H = 1010   # the stored height of the wallet without Lightning (as test_explain_next_pay's)
SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'

# the wallets of the 'pay' cells: (channels case, coins [(value, depth)] (depth 0: unconfirmed), network connected)
PAY_SETS = {
    # the falsifier's wallet (design §3): 3 channels, carol offline; on-chain 95 000 with 4 000 frozen by you
    '3': dict(case='3', coins=[(91_000, 10), (4_000, 10)], frozen=[1], invoice=('ln', 800_000 * M, False)),
    '1': dict(case='1', coins=[(91_000, 10)], invoice=('ln', 800_000 * M, False)),
    '0': dict(case='0', coins=[(91_000, 10)], invoice=('ln', 800_000 * M, False)),
    'net': dict(case='1off', coins=[(91_000, 10)], connected=False, invoice=('ln', 300_000 * M, False)),
    # «still less»: an invoice above what carol's return would bring (1 200 000, design §8)
    'low': dict(case='3', coins=[(91_000, 10)], invoice=('ln', 1_200_000 * M, False)),
    # a fallback address, S = A: «needs more than the amount to send»
    'both': dict(case='3', coins=[(800_000 + ANCHOR_RESERVE, 10)], invoice=('ln', 800_000 * M, True)),
    'chain': dict(case='3', coins=[(91_000, 10), (4_000, 10)], frozen=[1], invoice=('chain', 90_000, False)),
    # + an incoming unconfirmed coin and a small one the wallet holds back (design §8 «+ неподтверждённые и мелочь»)
    'chainUnconf': dict(case='3', coins=[(71_000, 10), (6_000, 0), (3_000, 0)], invoice=('chain', 90_000, False)),
    # no Lightning (a wallet watching one address: no lnworker, no anchor reserve), an invoice with a fallback address
    # and msat (plan v1 B «short.noln»; review A1): S equals the invoice's whole sat, the fallback needs MORE: refused
    'noln': dict(plain=True, coins=[(800_000, 10)], invoice=('ln', 800_000 * M + 500, True)),
    # the owner's live case (BR-164, 26.11): on-chain 1 117 630, anchor channels, an on-chain invoice of 1 116 000
    'owner': dict(case='3', coins=[(1_117_630, 10)], invoice=('chain', 1_116_000, False)),
    # the refusal gone: carol back, the invoice can be paid (title «Enough now»)
    'ok': dict(case='3', coins=[(91_000, 10)], invoice=('ln', 300_000 * M, False)),
    # invoice-can-send (BR-286, plan v2 D5, E1): the falsifier's wallet, an invoice WITHOUT the MPP bit — above what one
    # channel can send (refused), and within it («Enough now»)
    'one': dict(case='3', coins=[(91_000, 10)], invoice=('ln', 800_000 * M, False), mpp=False),
    'oneOk': dict(case='3', coins=[(91_000, 10)], invoice=('ln', 300_000 * M, False), mpp=False),
    # 7 channels (beyond the falsifier, design §8): an invoice above what they can send
    '7': dict(case='7', coins=[(91_000, 10), (4_000, 10)], frozen=[1], invoice=('ln', 1_000_000 * M, False)),
}
# the wallets of the "On-chain" window (design §4.4, §8): coins, frozen (indexes), channels case
ONCHAIN_SETS = {
    'home': dict(case='3', coins=[(91_000, 10), (4_000, 10)], frozen=[1]),
    'unconf': dict(case='3', coins=[(91_000, 10), (4_000, 10), (20_000, 0), (3_000, 0)], frozen=[1]),
    # only the wallet holds a coin back (BR-303): a small unconfirmed one, nothing frozen by the person
    'auto': dict(case='3', coins=[(91_000, 10), (3_000, 0)]),
    # the first day: nothing confirmed, an incoming 100 000, no channel yet (S > H)
    'first': dict(case='0', coins=[(100_000, 0)]),
    # the reserve holds all that is left: 9 500 - 1 500 frozen - 8 000 = 0
    'ate': dict(case='3', coins=[(8_000, 10), (1_500, 10)], frozen=[1]),
    # «Spend unconfirmed» off
    'off': dict(case='3', coins=[(91_000, 10), (20_000, 0)], confirmed_only=True),
    # a mined coin not mature yet
    'immature': dict(case='3', coins=[(91_000, 10)], coinbase=(25_000, 50)),
}


def build(testcase, spec):
    """(kit, wallet, QEWallet) of a spec of PAY_SETS / ONCHAIN_SETS (kit None for a `plain` wallet)"""
    from electrum.gui.qml.qewallet import QEWallet
    from ..explain_money_helpers import ChannelKit
    from ..explain_next_helpers import receive, address
    from .qt_util import delete_qobject
    if spec.get('plain'):
        return (None,) + _plain_wallet(testcase, spec)
    chans = CASES[spec['case']]
    kit = ChannelKit(testcase, n_peers=max(1, len(chans)))
    aliases = {}
    for i, (name, kw) in enumerate(chans):
        kw = dict(kw)
        flight = kw.pop('flight', 0)
        frozen = kw.pop('frozen', False)
        kw.pop('frozen_r', None)
        kw.pop('txid', None)
        chan = kit.chan(i, **kw)
        aliases[chan.node_id] = name
        if flight:
            kit.htlc_out(chan, flight)
        if frozen:
            chan.storage['frozen_for_sending'] = True
    kit.me.lnpeermgr.get_node_alias = lambda node_id: aliases.get(node_id)
    wallet = kit.me.wallet
    connected = spec.get('connected', True)
    wallet.network.is_connected = lambda: connected
    kit.me.instantiation_timestamp = int(now()) - 16
    if spec.get('confirmed_only'):
        wallet.config.WALLET_SPEND_CONFIRMED_ONLY = True
    for i, (value, depth) in enumerate(spec.get('coins', ())):
        receive(wallet, value, address(wallet, i), height=depth and H - depth)
    if spec.get('coinbase'):
        from ..explain_next_helpers import coinbase
        value, depth = spec['coinbase']
        coinbase(wallet, value, address(wallet, 9), height=H - depth)
    frozen = [address(wallet, i) for i in spec.get('frozen', ())]
    if frozen:
        wallet.set_frozen_state_of_addresses(frozen, True)
    qw = QEWallet(wallet)
    testcase.addCleanup(delete_qobject, qw)
    testcase.addCleanup(qw.unregister_callbacks)
    return kit, wallet, qw


def _plain_wallet(testcase, spec):
    """(wallet, QEWallet) without Lightning: a wallet watching the first receiving address of SEED (no lnworker, no
    anchor reserve), its coins [(value, depth)] to that address (as test_explain_next_pay's _plain_wallet)"""
    from electrum.simple_config import SimpleConfig
    from electrum.gui.qml.qewallet import QEWallet
    from .. import restore_wallet_from_text__for_unittest
    from ..explain_next_helpers import receive
    from .qt_util import delete_qobject
    config = SimpleConfig({'electrum_path': testcase.electrum_path})
    seeded = restore_wallet_from_text__for_unittest(SEED, path=None, config=config)['wallet']
    addr = seeded.get_receiving_addresses()[0]
    wallet = restore_wallet_from_text__for_unittest(addr, path=None, config=config)['wallet']
    assert wallet.lnworker is None
    wallet.db.put('stored_height', PLAIN_H)
    for value, depth in spec.get('coins', ()):
        receive(wallet, value, addr, height=depth and PLAIN_H - depth)
    qw = QEWallet(wallet)
    testcase.addCleanup(delete_qobject, qw)
    testcase.addCleanup(qw.unregister_callbacks)
    return wallet, qw


def _plain(obj):
    return json.loads(json.dumps(obj))


def record_pay(testcase, name):
    """the maps of the sheet 'pay' of PAY_SETS[name]: {'pay': {...the invoice's map and flags}, 'maps': {...}}"""
    from electrum.payment_identifier import PaymentIdentifier
    from electrum.gui.qml.qeinvoice import QEInvoiceParser
    from ..explain_next_helpers import bolt11, outside_address
    from .qt_util import delete_qobject
    spec = PAY_SETS[name]
    kit, wallet, qw = build(testcase, spec)
    kind, amount, fallback = spec['invoice']
    text = (bolt11(amount_msat=amount, fallback=outside_address() if fallback else None, mpp=spec.get('mpp', True))
            if kind == 'ln'
            else 'bitcoin:%s?amount=%s' % (outside_address(), '%.8f' % (amount / 1e8)))
    p = QEInvoiceParser()
    testcase.addCleanup(delete_qobject, p)
    testcase.addCleanup(p.unregister_callbacks)
    p.wallet = qw
    p.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, text))
    p.update_status()
    return _plain({'pay': dict(map=p.explainPay(), insufficient=p.insufficient, canPay=p.canPay,
                               userinfo=p.userinfo),
                   'maps': {'canSend': qw.explainMoney('canSend', []), 'onchain': qw.explainMoney('onchain', [])},
                   'figures': dict(canSend=qw.lightningCanSend.satsInt, home=qw.confirmedBalance.satsInt,
                                   spendable=wallet.get_spendable_balance_sat())})


def record_onchain(testcase, name):
    kit, wallet, qw = build(testcase, ONCHAIN_SETS[name])
    return _plain({'maps': {'onchain': qw.explainMoney('onchain', [])},
                   'figures': dict(home=qw.confirmedBalance.satsInt, spendable=wallet.get_spendable_balance_sat())})


# ---------------------------------------------------------------- the scene: the first batch's, with an invoice

_INVOICE = r'''
class FakeInvoice(QObject):
    userinfoChanged = pyqtSignal()
    userinfoStatusChanged = pyqtSignal()
    statusChanged = pyqtSignal()
    canPayChanged = pyqtSignal()
    insufficientChanged = pyqtSignal()
    invoiceChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self.payMap, self._ins, self._can, self.log = {}, False, False, []
    def set_job(self, pay):
        pay = pay or {}
        self.payMap, self._ins, self._can, self.log = pay.get('map', {}), pay.get('insufficient', False), \
            pay.get('canPay', False), []
    def apply(self, act):
        st = act.get('set', {})
        if 'map' in st: self.payMap = st['map']
        if 'insufficient' in st: self._ins = st['insufficient']
        if 'canPay' in st: self._can = st['canPay']
        for name in act.get('emit', []):
            getattr(self, name).emit()
    @pyqtProperty(bool, notify=insufficientChanged)
    def insufficient(self): return self._ins
    @pyqtProperty(bool, notify=canPayChanged)
    def canPay(self): return self._can
    @pyqtSlot()
    def recheck(self): self.log.append('recheck')
    @pyqtSlot(result='QVariantMap')
    def explainPay(self):
        self.log.append('explainPay')
        return self.payMap

fake_invoice = FakeInvoice()

class Daemon(QObject):'''

_PAY_MEASURE = r'''
    function payMeasure() {
        var s = app.sheet
        var f = s.contentItem
        function rows(names) {
            var o = {}
            for (var i = 0; i < names.length; i++) {
                var l = find(f.contentItem, names[i], [])
                o[names[i]] = l.length && l[0].visible ? rowOf(l[0]).texts : null
            }
            return o
        }
        var nexts = find(f.contentItem, 'explainPayNext', []).filter(function(t) { return t.visible })
        var lastNext = nexts.length ? nexts[nexts.length - 1] : null
        var shortRow = find(f.contentItem, 'explainPayShort', [])[0]
        return JSON.stringify({ pay: {
            title: s.title,
            card: rows(['explainPayCard', 'explainPayAmount', 'explainPayCanSend', 'explainPayCanSpend',
                        'explainPayShort', 'explainPayEnough', 'explainPayChain']),
            next: nexts.map(function(t) { return plainOf(t) }),
            // the bottom of the next step (else of «Short by») in the sheet's body, and the body's visible height
            answerBottom: lastNext ? lastNext.mapToItem(f.contentItem, 0, lastNext.height).y
                        : shortRow.visible ? shortRow.mapToItem(f.contentItem, 0, shortRow.height).y : -1,
            chainY: find(f.contentItem, 'explainPayChain', [])[0].mapToItem(f.contentItem, 0, 0).y,
            flickHeight: f.height,
            parts: rows(['explainPayWhyHead', 'explainPayWhy', 'explainPayWhyLink', 'explainPayDiffHead', 'explainPayDiff',
                         'explainPayDiffLink', 'explainOcHead', 'explainOcItems']),
            oc: rows(['explainOcHome', 'explainOcUnconf', 'explainOcFrozen', 'explainOcImmature', 'explainOcUnconfOff',
                      'explainOcReserve']),
            ocTotal: rowOf(find(f.contentItem, 'explainTotal', [])[0]).texts
        } })
    }
'''


# a real tap on a control of the sheet (review B, B1: its probe test_review_b_probe.py): the sheet scrolled so the control
# is in view, a mouse click at its centre, then which window is open
_ACT = r'''
        if (a.do === 'pointOf') {
            var pl = find(s.contentItem, a.name, [])[0]
            var pf = s.contentItem
            pf.contentY = Math.max(0, Math.min(pl.mapToItem(pf.contentItem, 0, 0).y - 100, pf.contentHeight - pf.height))
            var pp = pl.mapToItem(null, pl.width / 2, pl.height / 2)
            return JSON.stringify({ x: pp.x, y: pp.y, visible: pl.visible })
        }
        if (a.do === 'linkState') {
            return JSON.stringify({ replaced: app._explainSheet !== app.sheet,
                                    topic: app._explainSheet ? app._explainSheet.topic : '',
                                    n: app.activeDialogs.length })
        }
'''
_REALTAP = (
    "                if act['do'] == 'realtap':\n"
    "                    from PyQt6.QtCore import QPoint\n"
    "                    pt = json.loads(w.act(json.dumps({'do': 'pointOf', 'name': act['name']})))\n"
    "                    settle(0.3)\n"
    "                    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,\n"
    "                                     QPoint(round(pt['x']), round(pt['y'])))\n"
    "                    settle(act.get('settle', 0.8))\n"
    "                    st = json.loads(w.act(json.dumps({'do': 'linkState'})))\n"
    "                    st['point'] = pt\n"
    "                    r.setdefault('after', []).append(st)\n"
    "                    continue\n")


def _script():
    s = base._SCRIPT
    s = s.replace('\nclass Daemon(QObject):', _INVOICE, 1)
    s = s.replace("ctx.setContextProperty('Daemon', daemon)",
                  "ctx.setContextProperty('Daemon', daemon)\nctx.setContextProperty('PayInvoice', fake_invoice)", 1)
    s = s.replace("            daemon._w.maps = job['maps']\n",
                  "            daemon._w.maps = job['maps']\n            fake_invoice.set_job(job.get('pay'))\n", 1)
    s = s.replace("            r = json.loads(w.measure())\n",
                  "            r = json.loads(w.measure())\n            r.update(json.loads(w.payMeasure()))\n", 1)
    s = s.replace("            for act in job.get('actions', []):\n",
                  "            for act in job.get('actions', []):\n"
                  "                if act['do'] == 'invoice':\n"
                  "                    fake_invoice.apply(act)\n"
                  "                    settle(act.get('settle', 0.3))\n"
                  "                    st = json.loads(w.act(json.dumps({'do': 'state'})))\n"
                  "                    if st.get('alive'):\n"
                  "                        st.update(json.loads(w.payMeasure()))\n"
                  "                    st['log'] = list(fake_invoice.log)\n"
                  "                    r.setdefault('after', []).append(st)\n"
                  "                    continue\n" + _REALTAP, 1)
    for marker in ('fake_invoice.set_job', 'w.payMeasure()', "act['do'] == 'invoice'", 'PayInvoice', "'realtap'"):
        assert marker in s, marker
    return s


def _scene():
    s = base._SCENE
    s = s.replace("        app.explainMoney(topic, false, channelid)\n",
                  "        app.explainMoney(topic, false, channelid, topic === 'pay' ? PayInvoice : null)\n", 1)
    s = s.replace("    function measure() {", _PAY_MEASURE + "    function measure() {", 1)
    s = s.replace("        if (a.do === 'jump') {", _ACT + "        if (a.do === 'jump') {", 1)
    assert 'PayInvoice' in s and 'payMeasure' in s and "a.do === 'linkState'" in s
    return s


def run_pay_sheet(jobs, **kw):
    """explain_money_scene.run_sheet with the invoice of 'pay' and the measure of the new parts"""
    saved = base._SCRIPT, base._SCENE
    try:
        base._SCRIPT, base._SCENE = _script(), _scene()
        return base.run_sheet(jobs, **kw)
    finally:
        base._SCRIPT, base._SCENE = saved
