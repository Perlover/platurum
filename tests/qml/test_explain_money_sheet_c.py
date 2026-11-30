"""Platurum, track money-qml (BR-300; the owner's money rule of BR-292: sums only in Python, integers, Electrum units;
QML only shows and compares): the five figures of ExplainMoneySheet.qml that QML used to compute (M1–M3 below) are
fields of the Python maps now — integers — and the window shows them as it did, the same text, character for character.
(The on-chain «Frozen» sum, still computed in QML, is board item BR-303 — not this track.)

- M1 «Can send», the first sentence «At most %1 in one payment: %2 less than the Lightning balance (%3).»: %2 is the
     map's `less` (explain_can_send: lightning − total, sat). Maps of the REAL code: QEWallet.explainMoney over real
     channels (a difference of 0; a difference above 2^31 sat, the Lightning side with msat), and explain_can_send over
     breakdowns written as tests/test_explain_money_core writes them (model.py's three channels; the same breakdown
     with a Lightning figure below "Can send" — a negative difference; two figures above 2^31 sat).
- M2 a channel's 'below' card, «you have %1, no more than the reserve %2» (and the receive side's «the node has %1»):
     %1 is the card's `free` (_card_map: the side − what is in flight, msat), from QEWallet.explainChannel over real
     channels with a payment in flight: the side without it 0, with msat, above 2^31 sat.
- M3 the sheet «pay» of an on-chain invoice: the first sentence, «Amount to send» and «Short by» show the map's
     `Asat` / `Dsat` (_explain_pay, sat), from the REAL QEInvoiceParser after its update_status over a real wallet (its
     channels and coin): amounts above 2^31 sat, a shortfall of 1 sat, and an invoice that fits (no «Short by»).

Expected values: the English texts of the window (as test_explain_money_sheet / test_explain_next_sheet write them)
with the figures written by hand from the inputs of each cell, the arithmetic next to them, in the owner's look of
amounts (BR-31, util.format_satoshis_grouped's docblock: in sat from 1 BTC the whole bitcoins together, then eight
digits 2-3-3 — 3 000 000 123 sat reads '30 00 000 123 sat'); in BTC the drawn amounts
are parsed back by explain_money_scene.digits / msat() (the inverse of the formatter, not the formatter).
Why the old and the new paths could differ here: the old QML subtracted (and divided) JavaScript numbers; the cells pick
the values where that matters if anything does — 0, below 0, msat, above 2^31 sat. An on-chain invoice has no msat (its
A is whole sat × 1000), so M3 has no msat value; a negative M3 shortfall cannot be built (short.chain only when
S < A). A negative M1 difference cannot come from a real snapshot (every counted channel gives at most its own side,
which the Lightning total holds): M1 builds it through explain_can_send's own argument, and the window shows the
signed difference as the old path did (BR-300: QML only shows the Python figure).
linter: the scene cuts the factory app.explainMoney out of main.qml AS TEXT (explain_money_scene); the window, its
controls and the maps are the real ones.
"""
import json
import re
from decimal import Decimal

from electrum.lnchannel import PeerState
from electrum.lnutil import LOCAL, REMOTE

from .. import ElectrumTestCase
from ..test_explain_money_core import _row, _cs, _send
from .explain_money_scene import run_sheet, digits
from .explain_next_scene import build as build_pay_wallet, run_pay_sheet
from .qt_util import create_qcoreapplication, delete_qobject

M = 1000   # msat per sat
LEAD = 'At most %s in one payment: %s less than the Lightning balance (%s).'
_AMOUNT = r'-?\d[\d.  ]*\d(?:[  ](?:sat|BTC))|-?\d(?:[  ](?:sat|BTC))'


def norm(x):
    if isinstance(x, list):
        return [norm(v) for v in x]
    if isinstance(x, str):
        return x.replace(' ', ' ').replace(' ', ' ').replace(' ', ' ')
    return x


def amounts(text):
    """the amounts with their unit a text shows, in order: [(sign, sat)] (BTC parsed back by digits)"""
    return [(-1 if a.startswith('-') else 1, digits(a)) for a in re.findall(_AMOUNT, norm(text))]


def real_wallet(testcase, chans):
    """(kit, QEWallet) over real channels: chans [(alias, kw)]; kw as ChannelKit.chan's, plus flight / flight_in (an
    HTLC in flight out / in) and reserve / recv_reserve (the reserve the node requires of us / we require of the node,
    set after the HTLC: a side below its reserve, as after a channel opened with little on that side)"""
    from electrum.gui.qml.qewallet import QEWallet
    from ..explain_money_helpers import ChannelKit
    kit = ChannelKit(testcase, n_peers=len(chans))
    aliases = {}
    for i, (name, kw) in enumerate(chans):
        kw = dict(kw)
        flight, flight_in = kw.pop('flight', 0), kw.pop('flight_in', 0)
        reserve, recv_reserve = kw.pop('reserve', None), kw.pop('recv_reserve', None)
        chan = kit.chan(i, **kw)
        aliases[chan.node_id] = name
        if flight:
            kit.htlc_out(chan, flight)
        if flight_in:
            kit.htlc_in(chan, flight_in)
        if reserve is not None:
            chan.config[REMOTE].reserve_sat = reserve
            chan._peer.config[LOCAL].reserve_sat = reserve
        if recv_reserve is not None:
            chan.config[LOCAL].reserve_sat = recv_reserve
            chan._peer.config[REMOTE].reserve_sat = recv_reserve
    kit.me.lnpeermgr.get_node_alias = lambda node_id: aliases.get(node_id)
    qw = QEWallet(kit.me.wallet)
    testcase.addCleanup(delete_qobject, qw)
    testcase.addCleanup(qw.unregister_callbacks)
    return kit, qw


def plain(obj):
    return json.loads(json.dumps(obj))


class TestSheetFigures(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def test_m1_less_than_the_lightning_balance(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); M1: the first sentence of
        «Can send» over real maps, sat and BTC, each figure written by hand"""
        maps = {}
        # a real wallet, one open channel whose side is 0 (the node opened it): Lightning 0, "Can send" 0 -> 0 less
        _kit, qw = real_wallet(self, [('regtest-zoe', dict(local_msat=0, remote_msat=500_000 * M, initiator=False))])
        maps['zero'] = qw.explainMoney('canSend', [])
        # + an offline channel of 3 000 000 123.456 sat: "Can send" still 0 (zoe gives nothing, the offline channel is
        # not counted); Lightning = its side, 3 000 000 123 sat (> 2^31 = 2 147 483 648): 3 000 000 123 less
        _kit, qw = real_wallet(self, [('regtest-zoe', dict(local_msat=0, remote_msat=500_000 * M, initiator=False)),
                                      ('regtest-carol', dict(local_msat=3_000_000_123_456, remote_msat=100_000 * M,
                                                             peer_state=PeerState.DISCONNECTED))])
        maps['big'] = qw.explainMoney('canSend', [])
        # model.py W3 (as test_explain_money_core.test_model_three_channels): "Can send" 673 287, Lightning 1 188 500
        alice = _row(1, 450_000_000, committed=640_000_000, reserve=10_000, hold='peer')
        bob = _row(2, 234_020_480 - 4_000_000, committed=236_500_480, reserve=4_000)
        carol = _row(3, 304_070_000, committed=312_000_000, counted=False, sending=False, reason='offline')
        w3 = _cs([bob, carol, alice], Decimal('673287.48'), if_online=Decimal('974346.2'), online={carol.channel_id})
        maps['w3'] = _send(w3, 1_188_500)
        # the same breakdown with a Lightning figure of 673 000, below "Can send": 673 000 − 673 287 = −287
        maps['neg'] = _send(w3, 673_000)
        # one channel giving 2 200 000 000 sat, "Can send" 2 147 483 649, Lightning 5 000 000 000 (both > 2^31):
        # 5 000 000 000 − 2 147 483 649 = 2 852 516 351
        huge = _row(4, 2_200_000_000 * M, committed=3_000_000_000 * M, reserve=10_000, hold='peer')
        maps['huge'] = _send(_cs([huge], Decimal('2147483649')), 5_000_000_000)
        maps = plain(maps)
        # the map carries the difference (sat)
        self.assertEqual(dict(zero=0, big=3_000_000_123, w3=515_213, neg=-287, huge=2_852_516_351),
                         {k: m['less'] for k, m in maps.items()})
        # the owner's rule (BR-292): an integer, never a float that happens to look whole
        self.assertEqual({k: int for k in maps}, {k: type(m['less']) for k, m in maps.items()})
        want = {
            'zero': LEAD % ('0 sat', '0 sat', '0 sat'),
            'big': LEAD % ('0 sat', '30 00 000 123 sat', '30 00 000 123 sat'),
            'w3': LEAD % ('673 287 sat', '515 213 sat', '1 188 500 sat'),
            'neg': LEAD % ('673 287 sat', '-287 sat', '673 000 sat'),
            'huge': LEAD % ('21 47 483 649 sat', '28 52 516 351 sat', '50 00 000 000 sat'),
        }
        figures = {'zero': [(1, 0), (1, 0), (1, 0)], 'big': [(1, 0), (1, 3_000_000_123), (1, 3_000_000_123)],
                   'w3': [(1, 673_287), (1, 515_213), (1, 1_188_500)], 'neg': [(1, 673_287), (-1, 287), (1, 673_000)],
                   'huge': [(1, 2_147_483_649), (1, 2_852_516_351), (1, 5_000_000_000)]}
        jobs = [dict(name=k, topic='canSend', maps={'canSend': m}) for k, m in maps.items()]
        runs = run_sheet(jobs, units=('sat', 'BTC'))['runs']
        self.assertEqual(2 * len(want), len(runs))
        for r in runs:
            with self.subTest(job=r['job'], unit=r['unit']):
                lead = norm(r['lead']['text'])
                if r['unit'] == 'sat':
                    self.assertEqual(want[r['job']], lead)
                else:
                    self.assertEqual(figures[r['job']], amounts(lead))

    async def test_m2_the_below_card(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); M2: the 'below' card's
        sentence over real channels with a payment in flight, the figures written by hand"""
        kit, qw = real_wallet(self, [
            # the side 100 000 sat, all of it in flight: without it 0; the node requires 1 000
            ('regtest-una', dict(local_msat=100_000 * M, remote_msat=100_000 * M, initiator=False,
                                 flight=100_000 * M, reserve=1_000)),
            # 101 000.5 − 100 000 = 1 000.5 sat, the reserve 2 000
            ('regtest-ugo', dict(local_msat=101_000_500, remote_msat=100_000 * M, initiator=False,
                                 flight=100_000 * M, reserve=2_000)),
            # 4 000 000 000.123 − 1 600 000 000 = 2 400 000 000.123 sat (> 2^31), the reserve 2 500 000 000
            ('regtest-uma', dict(local_msat=4_000_000_000_123, remote_msat=100_000 * M, initiator=False,
                                 flight=1_600_000_000 * M, reserve=2_500_000_000)),
            # receiving: the node's side 101 000.5, its payment to us of 100 000 in flight: the node has 1 000.5, we
            # require 2 000
            ('regtest-vic', dict(local_msat=100_000 * M, remote_msat=101_000_500, flight_in=100_000 * M,
                                 recv_reserve=2_000)),
        ])
        chans = {kit.me.lnpeermgr.get_node_alias(c.node_id): c for c in kit.me.channels.values()}
        want = {
            ('regtest-una', 'canSend'): ('send', 0, 'you have 0, no more than the reserve 1 000'),
            ('regtest-ugo', 'canSend'): ('send', 1_000_500, 'you have 1 000.5, no more than the reserve 2 000'),
            ('regtest-uma', 'canSend'): ('send', 2_400_000_000_123,
                                         'you have 24 00 000 000.123, no more than the reserve 25 00 000 000'),
            ('regtest-vic', 'canReceive'): ('recv', 1_000_500,
                                            'the node has 1 000.5, no more than the reserve 2 000'),
        }
        jobs = []
        for (name, field), (side, free, _text) in want.items():
            cid = chans[name].channel_id.hex()
            ch = plain(qw.explainChannel(cid))
            card = ch[side]['card']
            self.assertEqual(('below', free), (card['hold'], card['free']), name)
            self.assertIs(int, type(card['free']), name)   # BR-292: an integer (msat)
            jobs.append(dict(name=name, topic='channel.' + field, maps={'channel': ch}, channelid=cid))
        runs = run_sheet(jobs, units=('sat', 'BTC'))['runs']
        self.assertEqual(2 * len(want), len(runs))
        for r in runs:
            field = r['topic'][len('channel.'):]
            side, free, text = want[(r['job'], field)]
            with self.subTest(job=r['job'], unit=r['unit']):
                sub = norm(r['cardRows'][0][2])
                if r['unit'] == 'sat':
                    self.assertEqual(text, sub)
                else:
                    head = 'you have ' if side == 'send' else 'the node has '
                    self.assertTrue(sub.startswith(head), sub)
                    have = sub[len(head):sub.index(', no more than')]
                    # BTC: 11 decimals (msat); parsed back to msat
                    whole, _, frac = have.replace(' ', '').partition('.')
                    self.assertEqual(free, int(whole) * 100_000_000_000 + int((frac + '0' * 11)[:11]), sub)

    def record_chain(self, coin_sat, invoice_sat):
        """the sheet 'pay' of an on-chain invoice of `invoice_sat` from a real wallet (the three channels of
        explain_next_scene's sets, so the channel protection reserve is held; one confirmed coin)"""
        from electrum.payment_identifier import PaymentIdentifier
        from electrum.gui.qml.qeinvoice import QEInvoiceParser
        from ..explain_next_helpers import outside_address
        _kit, wallet, qw = build_pay_wallet(self, dict(case='3', coins=[(coin_sat, 10)]))
        p = QEInvoiceParser()
        self.addCleanup(delete_qobject, p)
        self.addCleanup(p.unregister_callbacks)
        p.wallet = qw
        p.fromResolvedPaymentIdentifier(PaymentIdentifier(
            wallet, 'bitcoin:%s?amount=%d.%08d' % ((outside_address(),) + divmod(invoice_sat, 100_000_000))))
        p.update_status()
        return plain({'pay': dict(map=p.explainPay(), insufficient=p.insufficient, canPay=p.canPay,
                                  userinfo=p.userinfo),
                      'maps': {'canSend': qw.explainMoney('canSend', []), 'onchain': qw.explainMoney('onchain', [])}})

    async def test_m3_on_chain_invoice_in_sat(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); M3: the sheet 'pay' of an
        on-chain invoice over the real invoice's maps, the figures written by hand"""
        # one coin of 2 500 000 000 sat (> 2^31) − the reserve 10 000 = 2 499 990 000 can be spent
        rec = {'big': self.record_chain(2_500_000_000, 2_600_000_123),   # short by 2 600 000 123 − 2 499 990 000
               'one': self.record_chain(2_500_000_000, 2_499_990_001),   # short by 1
               'fits': self.record_chain(2_500_000_000, 2_499_990_000)}  # S >= A: «Enough now»
        self.assertEqual(dict(big=('short.chain', 2_600_000_123, 100_010_123, 2_499_990_000),
                              one=('short.chain', 2_499_990_001, 1, 2_499_990_000),
                              fits=('ok', 2_499_990_000, 0, 2_499_990_000)),
                         {k: (v['pay']['map']['code'], v['pay']['map']['Asat'], v['pay']['map']['Dsat'],
                              v['pay']['map']['S']) for k, v in rec.items()})
        # BR-292: integers (sat), never floats that happen to look whole
        self.assertEqual({k: (int, int) for k in rec},
                         {k: (type(v['pay']['map']['Asat']), type(v['pay']['map']['Dsat'])) for k, v in rec.items()})
        lead = 'The invoice is %s, but right now at most %s of your on-chain balance can be spent.'
        want = {
            'big': dict(title='Not enough for this invoice', lead=lead % ('26 00 000 123 sat', '24 99 990 000 sat'),
                        amount=['Amount to send', '26 00 000 123 sat'], short=['Short by', '1 00 010 123 sat']),
            # «On-chain» 2 500 000 000 > the invoice 2 499 990 001: the sentence of chainMore follows (H > A)
            'one': dict(title='Not enough for this invoice', lead=lead % ('24 99 990 001 sat', '24 99 990 000 sat')
                        + ' “On-chain” on the home screen is larger (25 00 000 000 sat), but not all of it can be'
                          ' spent.',
                        amount=['Amount to send', '24 99 990 001 sat'], short=['Short by', '1 sat']),
            'fits': dict(title='Enough now',
                         lead='The invoice can be paid now: close this window and tap “Pay...”.',
                         amount=['Amount to send', '24 99 990 000 sat'], short=None),
        }
        btc = {'big': (2_600_000_123, 100_010_123), 'one': (2_499_990_001, 1), 'fits': (2_499_990_000, None)}
        lead_btc = {'big': [(1, 2_600_000_123), (1, 2_499_990_000)],
                    'one': [(1, 2_499_990_001), (1, 2_499_990_000), (1, 2_500_000_000)]}
        jobs = [dict(name=k, topic='pay', maps=v['maps'], pay=v['pay']) for k, v in rec.items()]
        runs = run_pay_sheet(jobs, units=('sat', 'BTC'))['runs']
        self.assertEqual(2 * len(want), len(runs))
        for r in runs:
            w = want[r['job']]
            card = r['pay']['card']
            with self.subTest(job=r['job'], unit=r['unit']):
                self.assertEqual(w['title'], r['title'])
                if r['unit'] == 'sat':
                    self.assertEqual(w['lead'], norm(r['lead']['text']))
                    self.assertEqual(w['amount'], norm(card['explainPayAmount']))
                    self.assertEqual(w['short'], norm(card['explainPayShort']))
                else:
                    a, d = btc[r['job']]
                    if r['job'] != 'fits':
                        self.assertEqual(lead_btc[r['job']], amounts(r['lead']['text']))
                    self.assertEqual(a, digits(card['explainPayAmount'][1]))
                    self.assertEqual(d, None if card['explainPayShort'] is None
                                     else digits(card['explainPayShort'][1]))
