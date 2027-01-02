"""Platurum, track explain-next (BR-164; plan v1 P1-P3, v2 + E3, E7, E9, E10, E12, v3 + E19, E23, E25): the sheet
«Not enough for this invoice» against the refusal of the invoice page.

The objects are the real ones: QEInvoiceParser fed through fromResolvedPaymentIdentifier (what the Send screen does),
QEWallet, a MockLNWallet with real channels (ChannelKit) and real on-chain coins (tests/explain_next_helpers.py), real
BOLT-11 invoices with and without a fallback address. Each set runs the REAL update_status (the page's line: canPay,
userinfo, its style, `insufficient`) and explainPay on the SAME state of the wallet, and both are compared with an
expectation from outside the code under test:
- the code of explainPay: a literal written by hand from design-v2 table 5.1 / plan v1 D3, v2 D3', v3 D3'';
- the page's line: the literal text and style of check_can_pay_amount's branch;
- figures: from the unchanged core (num_sats_can_send, get_spendable_balance_sat, get_balance, can_send_breakdown's
  total_if_online) and hand arithmetic over the coins the cell made.
- P1-L (linter: reads product source through inspect.getsource): check_can_pay_amount and the core functions the
  refusal stands on are byte-identical to the base e417c96a5 (acceptance 8).
"""
import hashlib
import inspect
import sys
import threading
import time
from decimal import Decimal
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from electrum.invoices import Invoice, PR_UNPAID, PR_PAID, PR_EXPIRED, PR_FAILED
from electrum.lnchannel import ChannelState, PeerState
from electrum.lnutil import LOCAL, LnFeatures
from electrum.lnworker import LNWallet
from electrum.payment_identifier import PaymentIdentifier
from electrum.simple_config import SimpleConfig
from electrum.util import now
from electrum.wallet import Abstract_Wallet
from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qewallet import QEWallet, explain_can_send, explain_next_limits, _can_send_shown

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from ..explain_money_helpers import ChannelKit
from ..explain_next_helpers import bolt11, receive, outside_address, address
from .explain_money_scene import CASES
from .qt_util import create_qcoreapplication, delete_qobject

M = 1000
ERR, WARN, INFO = QEInvoice.UserinfoStatus.Error, QEInvoice.UserinfoStatus.Warning, QEInvoice.UserinfoStatus.Info
REFUSED = (False, ERR, 'Insufficient balance', True)    # (canPay, style, text, insufficient) of the refusal
ANCHOR_RESERVE = 10_000                                  # LN_UTXO_RESERVE's default (simple_config.py)
SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'

# Platurum, track lnurl-success (plan v2 D10, E18): one token of check_can_pay_amount changed there — its fallback branch
# reads `self._payable_address()` instead of `self.address` (no on-chain payment of an invoice whose service sent an aes
# reply); base 48ec5b34…
# Platurum, track one-coin (BR-882, plan v2 D6, D7): re-pinned after reading it — a page that must wait for the coins of a payment
# on its way says so, where it said «Insufficient balance»; _explain_pay has the same two branches (base 25556240…)
BASE_SOURCES = {
    (QEInvoice, 'check_can_pay_amount'): '84365295cc375dcd0eeb8a92fa00530ee3f7c9259b776fdd13b11443e9f41e99',
    (Abstract_Wallet, 'get_spendable_balance_sat'): '77730a8faf6a959b3f92af5d82b27d96899cf5214a3831fc5a47484713f01b29',
    (LNWallet, 'num_sats_can_send'): '0105717753be9fe199d794bd698e84ce0daca04872fa2f143624645505fc70fc',
    # upstream-490: re-pinned after reading it — upstream #11377 leaves out the coins the tx batcher holds (base f00946a8…);
    # Platurum, track one-coin (BR-882, plan v2 D1): and those of a payment on its way, get_held_coins (base 2ec552d0…)
    (Abstract_Wallet, 'get_spendable_coins'): '12e5dfed2204459200a02c4becc40903194f7ecb09f03ea437fbb35c0432989a',
    (Abstract_Wallet, 'anchor_reserve'): '69acff9d119e308ecb0558bcdde3425f7cefc72758cf5a76c8872aa51c0754cd',
    (QEInvoice, 'count_connecting_channels'): '8c7e054ab10d2052a1863adbbd533acc702686a9f0e22f946220e25a002f79d3',
    (QEInvoice, 'get_max_spendable_onchain'): '244f27d15ee28c5f71ffef5a0e9d0365b10e4d97b7388450534e25e015f66c2c',
    # Platurum, track invoice-can-send (plan v2 D2, coordinator's F3): re-pinned — the figure the gate compares is what
    # ONE channel can send for an invoice without the MPP bit (base bfac2d75…); every other source above stays the base's
    (QEInvoice, 'get_max_spendable_lightning'): '31a95648090e356d5418cf8a4dfbbaf23e0a8a271ad603d2e73c752fc2de8678',
}


class _PayKit(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def wallet_of(self, case, *, coins=(), connected=True, uptime=16, trampoline=False, qeconfig=False):
        """the wallet of explain_money_scene.CASES[case] (real channels, the aliases the gossip would give), with on-chain
        coins [(value, depth)] (mined `depth` blocks below the tip, 0: unconfirmed) to its receiving addresses; `uptime`: seconds since the
        LNWallet started (the 15 s of «Connecting…»)"""
        spec = CASES[case]
        kit = ChannelKit(self, n_peers=max(1, len(spec)))
        aliases = {}
        for i, (name, kw) in enumerate(spec):
            kw = dict(kw)
            for k in ('flight', 'frozen', 'frozen_r', 'txid'):
                kw.pop(k, None)
            chan = kit.chan(i, **kw)
            aliases[chan.node_id] = name
        if trampoline:
            kit.trampoline(trampoline_peers=())
        kit.me.lnpeermgr.get_node_alias = lambda node_id: aliases.get(node_id)
        for i, (value, depth) in enumerate(coins):
            receive(kit.me.wallet, value, address(kit.me.wallet, i), height=depth and 600_000 - depth)
        return self.adopt(kit, connected=connected, uptime=uptime, qeconfig=qeconfig)

    def adopt(self, kit, *, connected=True, uptime=16, qeconfig=False):
        """the QEWallet of the kit's wallet; `qeconfig`: a real QEConfig of its config made first (invoice-can-send,
        BR-287: the wallet then hears the routing fee setting, as in the app)"""
        wallet = kit.me.wallet
        wallet.network.is_connected = lambda: connected
        kit.me.instantiation_timestamp = int(now()) - uptime
        if qeconfig:
            saved = QEConfig.instance
            QEConfig.instance = None
            self.qeconfig = QEConfig(kit.me.config)
            self.addCleanup(setattr, QEConfig, 'instance', saved)
            self.addCleanup(delete_qobject, self.qeconfig)
        qw = QEWallet(wallet)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        self.kit, self.me, self.wallet, self.qw = kit, kit.me, wallet, qw
        return qw

    def parser(self, text, *, override=None):
        p = QEInvoiceParser()
        self.addCleanup(delete_qobject, p)
        self.addCleanup(p.unregister_callbacks)
        p.wallet = self.qw
        p.fromResolvedPaymentIdentifier(PaymentIdentifier(self.wallet, text))
        if override is not None:
            p.amountOverride = override
        return p

    @staticmethod
    def page(p):
        """what the page shows: (canPay, the style, the text, insufficient)"""
        return (p.canPay, p.userinfoStatus, p.userinfo, p.insufficient)

    def both(self, p):
        p.update_status()
        return self.page(p), p.explainPay()

    def c_core(self):
        return int(self.me.num_sats_can_send())


class TestConvergence(_PayKit):
    """P1: on every branch of design-v2 table 5.1 and at its boundaries, the code of explainPay is the outcome of the
    real check: a refusal <=> short.*, «can pay» <=> ok, the warning / other refusals <=> gone."""

    async def test_lightning_without_address(self):
        self.wallet_of('3', coins=[(50_000, 10)])
        p = self.parser(bolt11(amount_msat=800_000 * M))
        page, m = self.both(p)
        C = self.c_core()
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', 'ln', 800_000 * M, False, C), (m['code'], m['lead'], m['A'], m['aMsat'], m['C']))
        self.assertEqual(800_000 * M - C * M, m['D'])
        self.assertGreater(m['D'], 0)
        # 50 000 confirmed - the anchor reserve of the three channels = 40 000 < A: «also less»
        self.assertEqual((40_000, 50_000, 'alsoless'), (m['S'], m['H'], m['chainRow']))
        # the Lightning balance 1 188 500 (the first batch's figure, test_explain_money.py) is larger than 800 000
        self.assertEqual((1_188_500, 'more'), (m['L'], m['lnMore']))
        self.assertEqual(C, self.qw.lightningCanSend.satsInt)   # the page's «Can send»: one figure

    async def test_fallback_address_boundary(self):
        # S = A: the fallback address needs MORE than the amount (strict >): refused, short.both
        self.wallet_of('3', coins=[(800_000 + ANCHOR_RESERVE, 10)])
        p = self.parser(bolt11(amount_msat=800_000 * M, fallback=outside_address()))
        page, m = self.both(p)
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.both', 'both', 800_000, True), (m['code'], m['lead'], m['S'], m['hasAddress']))
        self.assertEqual(800_000 * M - self.c_core() * M, m['D'])

    async def test_fallback_address_one_above(self):
        self.wallet_of('3', coins=[(800_001 + ANCHOR_RESERVE, 10)])
        p = self.parser(bolt11(amount_msat=800_000 * M, fallback=outside_address()))
        page, m = self.both(p)
        self.assertEqual((True, INFO, '', False), page)
        self.assertEqual(('ok', 'chain'), (m['code'], m['path']))

    async def test_without_address_more_on_chain(self):
        # S > A, but the invoice has no address: «no address for an on-chain payment»
        self.wallet_of('3', coins=[(900_000 + ANCHOR_RESERVE, 10)])
        page, m = self.both(self.parser(bolt11(amount_msat=800_000 * M)))
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', 900_000, 'noaddr'), (m['code'], m['S'], m['chainRow']))

    async def test_without_address_on_chain_equal(self):
        # S = A without an address (plan v1 D3: «also less» would be false at equality)
        self.wallet_of('3', coins=[(800_000 + ANCHOR_RESERVE, 10)])
        page, m = self.both(self.parser(bolt11(amount_msat=800_000 * M)))
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', 800_000, 'noaddr'), (m['code'], m['S'], m['chainRow']))

    async def test_nothing_on_chain(self):
        self.wallet_of('3')
        page, m = self.both(self.parser(bolt11(amount_msat=800_000 * M)))
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', 0, 0, ''), (m['code'], m['S'], m['H'], m['chainRow']))

    async def test_msat_boundaries(self):
        self.wallet_of('3')
        exact = self.me.num_sats_can_send() * 1000    # Decimal msat
        self.assertEqual(exact, int(exact), 'premise: the core figure is whole msat here')
        # A = the exact figure: >= of check_can_pay_amount — can pay
        page, m = self.both(self.parser(bolt11(amount_msat=int(exact))))
        self.assertEqual((True, INFO, ''), page[:3])
        self.assertEqual(('ok', 'ln'), (m['code'], m['path']))
        # one msat more: refused, the shortfall > 0 at msat precision
        page, m = self.both(self.parser(bolt11(amount_msat=int(exact) + 1)))
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', int(exact) + 1 - self.c_core() * M), (m['code'], m['D']))
        self.assertEqual((int(exact) + 1) % 1000 != 0, m['aMsat'])
        self.assertGreater(m['D'], 0)

    async def test_lightning_balance_equal_to_the_amount(self):
        self.wallet_of('3')
        page, m = self.both(self.parser(bolt11(amount_msat=1_188_500 * M)))
        self.assertEqual(REFUSED, page)
        self.assertEqual((1_188_500, ''), (m['L'], m['lnMore']))
        page, m = self.both(self.parser(bolt11(amount_msat=1_188_501 * M)))
        self.assertEqual('less', m['lnMore'])

    async def test_override_equal_and_below(self):
        self.wallet_of('3')
        text = bolt11(amount_msat=500_000 * M)
        page, m = self.both(self.parser(text, override=QEAmount(amount_sat=500_000, amount_msat=500_000 * M)))
        self.assertEqual((True, INFO, '', False), page)
        self.assertEqual('ok', m['code'])
        page, m = self.both(self.parser(text, override=QEAmount(amount_sat=499_999, amount_msat=499_999 * M)))
        self.assertEqual((False, ERR, 'Cannot pay less than the amount specified in the invoice', False), page)
        self.assertEqual(('gone', 'less'), (m['code'], m['why']))

    async def test_connecting(self):
        self.wallet_of('3', uptime=0)
        page, m = self.both(self.parser(bolt11(amount_msat=800_000 * M)))
        self.assertEqual((False, WARN, 'Connecting to Lightning peer...', False), page)
        self.assertEqual(('gone', 'connecting'), (m['code'], m['why']))

    async def test_no_channel_and_only_a_closing_one(self):
        self.wallet_of('0')
        page, m = self.both(self.parser(bolt11(amount_msat=100_000 * M)))
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', 'none', 0, []), (m['code'], m['lead'], m['C'], m['next']))
        self.wallet_of('1')
        next(iter(self.me.channels.values()))._state = ChannelState.CLOSING
        page, m = self.both(self.parser(bolt11(amount_msat=100_000 * M)))
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', 'none'), (m['code'], m['lead']))

    async def test_no_network(self):
        self.wallet_of('1off', connected=False)
        page, m = self.both(self.parser(bolt11(amount_msat=100_000 * M)))
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', 'offline', 0), (m['code'], m['lead'], m['C']))
        self.assertEqual(['net'], [n['key'] for n in m['next']])
        # with the network but carol still offline: nothing goes over Lightning
        self.wallet_of('1off', connected=True)
        page, m = self.both(self.parser(bolt11(amount_msat=100_000 * M)))
        self.assertEqual(('ln0', ['offline']), (m['lead'], [n['key'] for n in m['next']]))

    async def test_no_network_trampoline(self):
        # E19: in trampoline mode the offline peer is no trampoline peer (no rule-1 figure), the lead still says
        # «no connection»
        self.wallet_of('1off', connected=False, trampoline=True)
        page, m = self.both(self.parser(bolt11(amount_msat=100_000 * M)))
        self.assertEqual(REFUSED, page)
        self.assertEqual(('offline', []), (m['lead'], m['next']))

    async def test_wallet_without_lightning(self):
        qw = self._plain_wallet(coins=[(300_000, 10)])
        p = self.parser(bolt11(amount_msat=300_000 * M, fallback=outside_address()))
        page, m = self.both(p)
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.noln', 'noln', 'chain', 300_000), (m['code'], m['lead'], m['kind'], m['S']))
        self._plain_wallet(coins=[(300_001, 10)])
        page, m = self.both(self.parser(bolt11(amount_msat=300_000 * M, fallback=outside_address())))
        self.assertEqual(('ok', 'chain'), (m['code'], m['path']))

    def _plain_wallet(self, *, coins):
        """a wallet without Lightning: watching one address (no lnworker, no anchor reserve)"""
        config = SimpleConfig({'electrum_path': self.electrum_path})
        seeded = restore_wallet_from_text__for_unittest(SEED, path=None, config=config)['wallet']
        addr = seeded.get_receiving_addresses()[0]
        wallet = restore_wallet_from_text__for_unittest(addr, path=None, config=config)['wallet']
        self.assertIsNone(wallet.lnworker)
        wallet.db.put('stored_height', 1010)
        for value, height in coins:
            receive(wallet, value, addr, height=height and 1010 - height)
        qw = QEWallet(wallet)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        self.wallet, self.qw, self.me = wallet, qw, None
        return qw

    async def test_onchain_invoice(self):
        self.wallet_of('3', coins=[(95_000, 10)])
        uri = f'bitcoin:{outside_address()}?amount=0.0009'
        page, m = self.both(self.parser(uri))
        self.assertEqual(REFUSED, page)
        # 95 000 - 10 000 = 85 000 < 90 000: short by exactly 5 000; the home figure 95 000 is larger than the invoice
        self.assertEqual(('short.chain', 'chain', 85_000, 95_000, 5_000 * M, True),
                         (m['code'], m['lead'], m['S'], m['H'], m['D'], m['chainMore']))
        self.assertEqual(90_000 * M, m['A'])
        self.wallet_of('3', coins=[(100_000, 10)])
        page, m = self.both(self.parser(uri))   # S = A: >= — can pay
        self.assertEqual(((True, INFO, '', False), 'ok'), (page, m['code']))

    async def test_onchain_invoice_home_equal(self):
        # H = A: «"On-chain" is larger» would be false (plan v1 D3: strict)
        self.wallet_of('3', coins=[(90_000, 10)])
        page, m = self.both(self.parser(f'bitcoin:{outside_address()}?amount=0.0009'))
        self.assertEqual(('short.chain', 90_000, False), (m['code'], m['H'], m['chainMore']))

    async def test_max_with_nothing(self):
        self.wallet_of('3')
        # «Max» switched on over an amount typed before: S = 0 < 1 000 — the check refuses while the maximum is
        # computed, but this transient refusal has no «Why?» and the sheet would close
        p = self.parser(outside_address())
        p.amountOverride = QEAmount(amount_sat=1_000, amount_msat=1_000_000, is_max=True)
        page, m = self.both(p)
        self.assertEqual((False, ERR, 'Insufficient balance', False), page)
        self.assertEqual(('gone', 'max'), (m['code'], m['why']))
        p.updateMaxAmount()
        deadline = time.monotonic() + 20
        while p._updating_max:   # hang guard, not an assertion
            QCoreApplication.processEvents()
            if time.monotonic() > deadline:
                raise AssertionError('hang guard: the Max thread')
            time.sleep(0.002)
        QCoreApplication.processEvents()
        # the estimate found nothing: «Max» is off again, the typed amount stays — an ordinary refusal now
        self.assertFalse(p.amountOverride.isMax)
        self.assertEqual(REFUSED, self.page(p))
        self.assertEqual('short.chain', p.explainPay()['code'])
        # «Max» over 0 sat: S >= 0 holds, the check lets it through (no refusal at all) — and so does explainPay
        q = self.parser(outside_address())
        q.amountOverride = QEAmount(is_max=True)
        page, m = self.both(q)
        self.assertEqual(((True, INFO, '', False), 'ok'), (page, m['code']))

    async def test_status_and_empty(self):
        self.wallet_of('3')
        expired = self.parser(bolt11(amount_msat=800_000 * M, date=int(time.time()) - 7200, expiry=60))
        self.assertEqual(PR_EXPIRED, expired.status)
        page, m = self.both(expired)
        self.assertEqual((False, False), (page[0], page[3]))
        self.assertEqual(('gone', 'status'), (m['code'], m['why']))
        empty = self.parser(bolt11(amount_msat=None))
        page, m = self.both(empty)
        self.assertEqual((False, INFO, 'Enter the amount you want to send', False), page)
        self.assertEqual(('gone', 'empty'), (m['code'], m['why']))
        paid = self.parser(bolt11(amount_msat=800_000 * M))
        with mock.patch.object(type(self.wallet), 'get_invoice_status', return_value=PR_PAID):
            page, m = self.both(paid)
        self.assertEqual((False, False), (page[0], page[3]))
        self.assertEqual(('gone', 'status'), (m['code'], m['why']))

    async def test_failed_status(self):
        # review A, A3: a payment of the invoice failed (PR_FAILED), then a channel event re-checks the page and the
        # refusal stands — the check runs for UNPAID and FAILED alike (check_can_pay_amount's assert, design 5.1), so
        # the sheet says short.*, never «gone»
        self.wallet_of('3')
        p = self.parser(bolt11(amount_msat=800_000 * M))
        with mock.patch.object(type(self.wallet), 'get_invoice_status', return_value=PR_FAILED):
            self.assertEqual(PR_FAILED, p.status)
            page, m = self.both(p)
        C = self.c_core()
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', 'ln', 800_000 * M - C * M), (m['code'], m.get('lead'), m.get('D')))

    def test_sources_unchanged(self):
        """linter (P1-L, acceptance 8)"""
        now_ = {(o, n): hashlib.sha256(inspect.getsource(getattr(o, n)).encode()).hexdigest() for o, n in BASE_SOURCES}
        print('P1-L', {n: h for (o, n), h in now_.items()})
        self.assertEqual(BASE_SOURCES, now_)


class TestNextStep(_PayKit):
    """P1/P2 (design 4.3): the lines under «Short by»."""

    async def test_node_limit(self):
        self.wallet_of('1')
        page, m = self.both(self.parser(bolt11(amount_msat=800_000 * M)))
        self.assertEqual(REFUSED, page)
        self.assertEqual([('peer', 1)], [(n['key'], n['n']) for n in m['next']])

    def tio(self):
        return self.me.can_send_breakdown().total_if_online

    async def test_carol_would_cover(self):
        self.wallet_of('3')
        tio = self.tio()
        A = int(tio) * M   # whole sat, not above the figure with carol back
        page, m = self.both(self.parser(bolt11(amount_msat=A)))
        self.assertEqual(REFUSED, page)
        self.assertEqual([dict(key='offline', name='regtest-carol', n=1, N=int(tio) * M)], m['next'])

    async def test_carol_would_not_cover(self):
        self.wallet_of('3')
        tio = self.tio()
        page, m = self.both(self.parser(bolt11(amount_msat=(int(tio) + 1) * M)))
        self.assertEqual(REFUSED, page)
        # alice is held by its node, bob by its balance: a mix — no second line
        self.assertEqual([('offline.low', int(tio) * M)], [(n['key'], n['N']) for n in m['next']])

    async def test_carol_would_not_cover_then_the_node(self):
        spec = [CASES['1'][0], CASES['3'][2]]   # alice (held by its node) + carol offline
        CASES['_alice_carol'] = spec
        self.addCleanup(CASES.pop, '_alice_carol')
        self.wallet_of('_alice_carol')
        tio = self.tio()
        page, m = self.both(self.parser(bolt11(amount_msat=(int(tio) + 1) * M)))
        self.assertEqual(['offline.low', 'peer'], [n['key'] for n in m['next']])

    async def test_two_offline(self):
        CASES['_two_off'] = [CASES['1'][0], CASES['3'][2],
                             ('regtest-dave', dict(local_msat=171_000 * M, remote_msat=129_000 * M, reserve_sat=4_000,
                                                   peer_state=PeerState.DISCONNECTED))]
        self.addCleanup(CASES.pop, '_two_off')
        self.wallet_of('_two_off')
        tio = self.tio()
        page, m = self.both(self.parser(bolt11(amount_msat=int(tio) * M)))
        self.assertEqual([dict(key='offline.n', name='', n=2, N=int(tio) * M)], m['next'])

    async def test_printed_figure_does_not_grow(self):
        # E9: carol would add less than 1 sat — «up to N» would print C again: no rule-1 line
        CASES['_tiny'] = [CASES['1'][0], ('regtest-carol', dict(local_msat=600, remote_msat=500_000 * M,
                                                                 initiator=False, peer_state=PeerState.DISCONNECTED))]
        self.addCleanup(CASES.pop, '_tiny')
        self.wallet_of('_tiny')
        bd = self.me.can_send_breakdown()
        C = int(bd.total)
        self.assertTrue(C < bd.total_if_online < C + 1, (bd.total, bd.total_if_online))   # premise
        page, m = self.both(self.parser(bolt11(amount_msat=800_000 * M)))
        self.assertEqual(['peer'], [n['key'] for n in m['next']])

    async def test_msat_precision_of_the_figure(self):
        # P2: A with msat between the floored figure and the exact one: «still less», the printed N below A
        self.wallet_of('3')
        tio_msat = int(self.tio() * 1000)
        A = tio_msat + 1 if (tio_msat + 1) % 1000 else tio_msat + 2
        page, m = self.both(self.parser(bolt11(amount_msat=A)))
        self.assertEqual(REFUSED, page)
        self.assertEqual(('offline.low', tio_msat), (m['next'][0]['key'], m['next'][0]['N']))
        self.assertLess(m['next'][0]['N'], A)
        self.assertTrue(m['aMsat'])


class TestNextLimitsPrecondition(_PayKit):
    """Q1 (narrowed, plan v3): the «Can send» window's precondition total >= Lightning -> no line, WITH rows present
    (measured by nothing before this track); the sheet's rules 2-3 do not have it."""

    async def test_precondition(self):
        self.wallet_of('1')
        bd = self.me.can_send_breakdown()
        args = dict(names={}, order=[], channel_db=True, fee_millionths=10_000, fee_cutoff_msat=10_000,
                    example_fee_sat=4950)
        self.assertEqual('peer', explain_can_send(bd, lightning_sat=int(bd.total) + 1, **args)['next']['key'])
        self.assertIsNone(explain_can_send(bd, lightning_sat=int(bd.total), **args)['next'])
        counted, shown, raised = _can_send_shown(bd)
        self.assertEqual('peer', explain_next_limits(counted, shown)['key'])


class TestInsufficientWriters(_PayKit):
    """P3: every writer of `insufficient`, and the page's re-check on the wallet's balanceChanged."""

    async def test_writers(self):
        self.wallet_of('3')
        p = self.parser(bolt11(amount_msat=800_000 * M))
        self.assertEqual(REFUSED, self.page(p))
        # a payment that failed overrides the text: no refusal shown, and the page's re-check keeps the text (С13)
        p.on_event_payment_failed(self.wallet, p.key, 'no path')
        self.assertEqual((False, ERR, 'Payment failed: no path', False), self.page(p))
        p.recheckOnBalance()
        self.assertEqual('Payment failed: no path', p.userinfo)
        # the sheet's re-check runs update_status
        p.recheck()
        self.assertEqual(REFUSED, self.page(p))
        # the amount emptied (an invoice without an amount): no refusal
        q = self.parser(bolt11(amount_msat=None), override=QEAmount(amount_sat=900_000, amount_msat=900_000 * M))
        self.assertEqual(REFUSED, self.page(q))
        q.amountOverride = QEAmount()
        self.assertEqual((False, INFO, 'Enter the amount you want to send', False), self.page(q))
        # clear() and a later channel event (E12): Invalid falls through to the refusal's text, never `insufficient`
        p.clear()
        self.assertFalse(p.insufficient)
        p.on_event_channel(self.wallet, next(iter(self.me.channels.values())))
        self.assertFalse(p.insufficient)

    def wired(self, p):
        """the page's wiring (InvoicePage.qml: Daemon.currentWallet.onBalanceChanged -> invoice.recheckOnBalance())"""
        self.qw.balanceChanged.connect(p.recheckOnBalance)
        self.addCleanup(self.qw.balanceChanged.disconnect, p.recheckOnBalance)

    async def test_onchain_refusal_goes_with_a_new_transaction(self):
        self.wallet_of('3', coins=[(50_000, 10)])
        p = self.parser(f'bitcoin:{outside_address()}?amount=0.0009')
        self.wired(p)
        self.assertEqual(REFUSED, self.page(p))
        receive(self.wallet, 60_000, address(self.wallet, 5))   # incoming, unconfirmed: spendable
        self.assertEqual((True, INFO, '', False), self.page(p))

    async def test_onchain_payable_then_its_funds_go(self):
        # E7 (and the checker's predicted mutation): payable first, `insufficient` false — only the on-chain clause
        # of recheckOnBalance brings the refusal when the incoming transaction is removed
        self.wallet_of('3', coins=[(50_000, 10)])
        tx = receive(self.wallet, 60_000, address(self.wallet, 5))
        p = self.parser(f'bitcoin:{outside_address()}?amount=0.0009')
        self.wired(p)
        self.assertEqual((True, INFO, '', False), self.page(p))
        self.wallet.adb.remove_transaction(tx.txid())
        self.assertEqual(REFUSED, self.page(p))

    async def test_payment_event_after_the_wallet_went(self):
        # E23: the event reaches the body after the page's wallet went (queued): nothing raises
        self.wallet_of('3')
        p = self.parser(bolt11(amount_msat=800_000 * M))
        key = p.key
        p.wallet = None
        hooked = []
        saved = sys.excepthook
        sys.excepthook = lambda kind, value, tb: hooked.append(repr(value))
        try:
            p.on_event_payment_failed(self.wallet, key, 'no path')
            p.on_event_payment_succeeded(self.wallet, key)
            QCoreApplication.processEvents()
        finally:
            sys.excepthook = saved
        self.assertEqual([], hooked)


    # --- invoice-can-send (BR-287; plan v2 D4, F6): the routing fee setting lowers «Can send» without a channel event ---
    # Alice's channel gives its peer's limit, 450 000 000 msat. The allowance of an amount x (lnutil.PaymentFeeBudget.
    # reverse_from_total_amount, rounded up to a sat): at the default 1 % 450 000 000 - 450 000 000 * 10^6 // 1 010 000
    # = 4 455 446 msat -> 4 456 sat, so one channel (and case '1' as a whole) can send 445 544 sat; at 25 % (the
    # setting's clamp) 450 000 000 - 450 000 000 * 10^6 // 1 250 000 = 90 000 000 msat -> 90 000 sat, so 360 000 sat.
    BEFORE, FALLEN, A_SAT = 445_544, 360_000, 400_000

    def fall(self):
        """the setting the person moves (Settings: the routing fee limit) to its clamp, and the queued signal delivered"""
        self.qeconfig.lightningPaymentFeeMaxMillionths = 250_000
        QCoreApplication.processEvents()

    async def test_r1_a_payable_page_refuses_at_once(self):
        # an MPP invoice on the one channel of case '1'
        self.wallet_of('1', qeconfig=True)
        p = self.parser(bolt11(amount_msat=self.A_SAT * M))
        self.wired(p)
        self.assertEqual((True, INFO, '', False), self.page(p))
        self.fall()
        self.assertEqual(REFUSED, self.page(p))
        self.assertEqual(self.FALLEN, p.lightningCanSend.satsInt)

    async def test_r1_a_payable_page_refuses_at_once_one_part(self):
        # an invoice without the MPP bit on the two sending channels of case '3': one channel's figure
        self.wallet_of('3', qeconfig=True)
        p = self.parser(bolt11(amount_msat=self.A_SAT * M, mpp=False))
        self.wired(p)
        self.assertEqual((True, INFO, '', False, self.BEFORE), self.page(p) + (p.lightningCanSend.satsInt,))
        self.fall()
        self.assertEqual(REFUSED, self.page(p))
        self.assertEqual(self.FALLEN, p.lightningCanSend.satsInt)

    async def test_r2_r3_a_failed_page_keeps_its_line(self):
        # the declared exception (K, С13): a failed payment's page is not re-checked — its line stays and «Pay» stays
        # enabled after the fall; the page's figure follows the fall all the same (R3: the re-check's clause is false
        # here, the figure is read anew once per balanceChanged)
        self.wallet_of('3', qeconfig=True)
        p = self.parser(bolt11(amount_msat=self.A_SAT * M, mpp=False))
        self.wired(p)
        seen = []
        p.lightningCanSendChanged.connect(lambda: seen.append(p.lightningCanSend.satsInt))
        with mock.patch.object(type(self.wallet), 'get_invoice_status', return_value=PR_FAILED):
            p.on_event_payment_failed(self.wallet, p.key, 'no path')
            self.assertEqual((True, ERR, 'Payment failed: no path', False), self.page(p))
            self.fall()
            self.assertEqual((True, ERR, 'Payment failed: no path', False), self.page(p))
        self.assertEqual([self.FALLEN], seen)

    async def test_r3_a_connecting_page_reads_the_fallen_figure(self):
        # «Connecting…» (Carol re-establishing within the first 15 s): canPay false, so the re-check's clause is false;
        # the figure is read anew all the same
        self.wallet_of('3', qeconfig=True, uptime=0)
        p = self.parser(bolt11(amount_msat=500_000 * M, mpp=False))
        self.wired(p)
        seen = []
        p.lightningCanSendChanged.connect(lambda: seen.append(p.lightningCanSend.satsInt))
        self.assertEqual((False, WARN, 'Connecting to Lightning peer...', False), self.page(p))
        self.fall()
        self.assertEqual((False, WARN, 'Connecting to Lightning peer...', False), self.page(p))
        self.assertEqual([self.FALLEN], seen)


class TestMaxThread(_PayKit):
    """E25: the «Max» estimate's thread writes the amount; update_status still runs on the main thread only (the
    write reaches the slot of the Qt-thread object queued)."""

    async def test_update_status_threads(self):
        self.wallet_of('3', coins=[(95_000, 10)])
        p = self.parser(outside_address())
        threads = []
        original = QEInvoice.update_status

        def recorder(inv):
            threads.append(threading.current_thread() is threading.main_thread())
            return original(inv)
        with mock.patch.object(QEInvoice, 'update_status', recorder):
            p.amountOverride = QEAmount(is_max=True)
            p.updateMaxAmount()
            deadline = time.monotonic() + 20
            while p._updating_max:   # hang guard, not an assertion
                QCoreApplication.processEvents()
                if time.monotonic() > deadline:
                    raise AssertionError('hang guard: the Max thread')
                time.sleep(0.002)
            QCoreApplication.processEvents()
        self.assertTrue(p.amountOverride.isMax)
        self.assertGreater(p.amountOverride.satsInt, 0)   # the thread wrote the estimate
        self.assertGreaterEqual(len(threads), 2)          # the switch and the estimate both re-checked
        self.assertEqual([True] * len(threads), threads)


class TestOneChannel(_PayKit):
    """invoice-can-send (BR-286; plan v2 D1-D5 + E1, E3): an invoice WITHOUT the MPP bit is sent in one part over one
    channel (LNWallet.create_routes_for_payment), so the page's «Can send», the gate and the sheet take what ONE channel
    can send: the largest sending channel net of the routing allowance of its own amount, never above the wallet's
    figure. An MPP invoice (by either bit) and a wallet with one sending channel: nothing changes. Expected values:
    literals by hand (the arithmetic in the comments of TestInsufficientWriters and of test_p8), the core's per-channel
    amounts as premises."""

    ONE = TestInsufficientWriters.BEFORE   # Alice's channel net of its allowance, sat

    def premise_alice(self):
        # case '3': Alice and Bob send (Carol is offline), Alice's channel gives its peer's limit and is the larger
        gives = sorted(c.available_to_spend(LOCAL) for c in self.me.get_channels_for_sending())
        self.assertEqual(2, len(gives))
        self.assertEqual(450_000_000, gives[-1])

    async def test_p1_the_figure_of_an_invoice_that_cannot_be_split(self):
        self.wallet_of('3')
        self.premise_alice()
        p = self.parser(bolt11(amount_msat=None, mpp=False))
        self.assertEqual(self.ONE, p.lightningCanSend.satsInt)
        self.assertGreater(self.qw.lightningCanSend.satsInt, self.ONE)
        for mpp in (True, 'req'):
            with self.subTest(mpp=mpp):
                q = self.parser(bolt11(amount_msat=None, mpp=mpp))
                self.assertEqual(self.c_core(), q.lightningCanSend.satsInt)

    async def test_p2_the_gate_and_the_sheet(self):
        self.wallet_of('3')
        A = self.ONE * M
        page, m = self.both(self.parser(bolt11(amount_msat=A, mpp=False)))
        self.assertEqual((True, INFO, ''), page[:3])
        self.assertEqual(('ok', 'ln', True), (m['code'], m['path'], m['one']))   # E1: «Enough now» knows it too
        page, m = self.both(self.parser(bolt11(amount_msat=A + 1, mpp=False)))
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', 'ln', self.ONE, 1, True), (m['code'], m['lead'], m['C'], m['D'], m['one']))
        for mpp in (True, 'req'):
            with self.subTest(mpp=mpp):
                page, m = self.both(self.parser(bolt11(amount_msat=A + 1, mpp=mpp)))
                self.assertEqual((True, INFO, ''), page[:3])
                self.assertEqual(('ok', 'ln', False, self.c_core()), (m['code'], m['path'], m['one'], m['C']))

    async def test_p3_premise_the_core_sends_it_in_one_part(self):
        """premise cell (not coverage of the figure): for an invoice without the MPP bit the core's split suggestion
        has a one-part configuration for one channel's figure and none above the largest channel"""
        self.wallet_of('3')
        chans = list(self.me.get_channels_for_sending())
        features = LnFeatures.VAR_ONION_REQ | LnFeatures.PAYMENT_SECRET_REQ

        def one_part(amount_msat):
            configs = self.me.suggest_payment_splits(
                amount_msat=amount_msat, final_total_msat=amount_msat, my_active_channels=chans,
                invoice_features=features, r_tags=[], receiver_pubkey=bytes(33))
            return [sc for sc in configs if sc.config.number_parts() == 1]
        self.assertNotEqual([], one_part(self.ONE * M))
        self.assertEqual([], one_part(450_000_000 + 1))

    async def test_p4_one_sending_channel_nothing_changes(self):
        self.wallet_of('1')
        for mpp in (False, True):
            with self.subTest(mpp=mpp):
                p = self.parser(bolt11(amount_msat=None, mpp=mpp))
                self.assertEqual(self.ONE, p.lightningCanSend.satsInt)
                page, m = self.both(self.parser(bolt11(amount_msat=self.ONE * M + 1, mpp=mpp)))
                self.assertEqual(REFUSED, page)
                self.assertEqual(('short.ln', self.ONE, False), (m['code'], m['C'], m['one']))

    async def test_p5_the_fallback_address_pays_on_chain(self):
        # 500 000 sat: above one channel, below the wallet's figure; the fallback address and 900 000 on-chain
        self.wallet_of('3', coins=[(900_000 + ANCHOR_RESERVE, 10)])
        self.assertGreater(self.c_core(), 500_000)
        page, m = self.both(self.parser(bolt11(amount_msat=500_000 * M, fallback=outside_address(), mpp=False)))
        self.assertEqual((True, INFO, ''), page[:3])
        self.assertEqual(('ok', 'chain', True), (m['code'], m['path'], m['one']))   # E1
        page, m = self.both(self.parser(bolt11(amount_msat=500_000 * M, fallback=outside_address())))
        self.assertEqual(('ok', 'ln', False), (m['code'], m['path'], m['one']))

    async def test_p6_a_saved_invoice_opened_by_its_key(self):
        self.wallet_of('3')
        inv = Invoice.from_bech32(bolt11(amount_msat=None, mpp=False))
        self.wallet.save_invoice(inv)
        q = QEInvoice()
        self.addCleanup(delete_qobject, q)
        self.addCleanup(q.unregister_callbacks)
        q.wallet = self.qw
        q.key = inv.get_id()
        self.assertEqual(self.ONE, q.lightningCanSend.satsInt)

    async def test_p6b_the_other_writers_and_no_wallet(self):
        self.wallet_of('3')
        p = self.parser(bolt11(amount_msat=None, mpp=False))
        seen = []
        p.lightningCanSendChanged.connect(lambda: seen.append(p.lightningCanSend.satsInt))
        p.setValidLNURLPayRequest()   # no invoice yet: the wallet's figure
        p.clear()
        self.assertEqual([self.c_core(), self.c_core()], seen)
        p.wallet = None
        self.assertEqual(0, p.lightningCanSend.satsInt)
        p.recheckOnBalance()
        self.assertEqual(2, len(seen))

    async def test_p7_no_once_online_line(self):
        # rule 1 («once back online up to N») adds the offline Carol to a SUM: not for an invoice that cannot be split
        self.wallet_of('3')
        rule1 = ('net', 'offline', 'offline.n', 'net.low', 'offline.low', 'offline.n.low')
        _page, m = self.both(self.parser(bolt11(amount_msat=800_000 * M)))
        self.assertIn(m['next'][0]['key'], rule1)
        _page, m = self.both(self.parser(bolt11(amount_msat=800_000 * M, mpp=False)))
        self.assertEqual([], [n['key'] for n in m['next'] if n['key'] in rule1])

    async def test_p8_never_above_the_wallet(self):
        # E3: two channels giving exactly 60 095 000 and 500 msat (their peers' limits). By hand: one channel
        # 60 095 000 - 1000 * ceil(595 000 / 1000) = 59 500 000 msat (59 500 sat); both 60 095 500 - 1000 * 596 =
        # 59 499 500 msat (59 499 sat, the wallet's figure): the allowance is rounded up to a sat, so the one channel
        # comes out a sat above — the page shows the wallet's 59 499
        kit = ChannelKit(self, n_peers=2)
        kit.chan(0, local_msat=100_000_000, remote_msat=100_000_000, peer_limit_msat=60_095_000)
        kit.chan(1, local_msat=100_000_000, remote_msat=100_000_000, peer_limit_msat=500)
        self.adopt(kit)
        self.assertEqual([500, 60_095_000],
                         sorted(c.available_to_spend(LOCAL) for c in self.me.get_channels_for_sending()))
        p = self.parser(bolt11(amount_msat=None, mpp=False))
        self.assertEqual((59_499, 59_499), (p.lightningCanSend.satsInt, self.qw.lightningCanSend.satsInt))
        page, _m = self.both(self.parser(bolt11(amount_msat=59_499 * M, mpp=False)))
        self.assertEqual((True, INFO, ''), page[:3])

    async def test_p9_a_stale_snapshot_never_lifts_the_gate(self):
        # the snapshot of the page's figure is cached until the next balanceChanged; the gate never exceeds the core's
        # live figure (D2): here the live figure is made lower than the cached one
        self.wallet_of('3')
        p = self.parser(bolt11(amount_msat=self.ONE * M, mpp=False))
        self.assertEqual((True, INFO, ''), self.page(p)[:3])
        with mock.patch.object(self.me, 'num_sats_can_send', return_value=Decimal(400_000)):
            p.update_status()
            self.assertEqual(REFUSED, self.page(p))

    def largest_out_of_sending(self, **largest):
        """review A, A1 (D1's `sending` filter): two sending channels of 30 000 sat each and a LARGER one of 50 000 sat
        the core cannot send over (`largest`: its peer offline, or the channel frozen for sending) — the one-channel
        figure counts the sending ones only. By hand (defaults 10 000 ppm, cutoff 10 000 msat): one sending channel
        30 000 000 - 30 000 000 * 10^6 // 1 010 000 = 297 030 msat -> 298 sat -> 29 702 000 msat (29 702 sat); the
        larger one would give 50 000 000 - 1000 * ceil(495 050 / 1000) = 49 504 000 msat (49 504 sat); the two sending
        together 60 000 000 - 1000 * ceil(594 060 / 1000) = 59 405 000 msat (59 405 sat, the wallet's figure)"""
        kit = ChannelKit(self, n_peers=3)
        kit.chan(0, local_msat=100_000_000, remote_msat=100_000_000, peer_limit_msat=30_000_000)
        kit.chan(1, local_msat=100_000_000, remote_msat=100_000_000, peer_limit_msat=30_000_000)
        out = kit.chan(2, local_msat=100_000_000, remote_msat=100_000_000, peer_limit_msat=50_000_000,
                       peer_state=largest.get('peer_state', PeerState.GOOD))
        if largest.get('frozen'):
            out.set_frozen_for_sending(True)
        self.adopt(kit)
        # premises from the core: the larger channel would give 50 000 sat, and it is not among the sending ones
        self.assertEqual(50_000_000, out.available_to_spend(LOCAL))
        self.assertEqual([30_000_000, 30_000_000],
                         sorted(c.available_to_spend(LOCAL) for c in self.me.get_channels_for_sending()))
        p = self.parser(bolt11(amount_msat=None, mpp=False))
        self.assertEqual((29_702, 59_405), (p.lightningCanSend.satsInt, self.qw.lightningCanSend.satsInt))
        page, m = self.both(self.parser(bolt11(amount_msat=29_703 * M, mpp=False)))
        self.assertEqual(REFUSED, page)
        self.assertEqual(('short.ln', 29_702, True), (m['code'], m['C'], m['one']))

    async def test_p10_an_offline_largest_channel_is_not_the_figure(self):
        # the phone right after start, while the peers reconnect one by one (review A, A1)
        self.largest_out_of_sending(peer_state=PeerState.DISCONNECTED)

    async def test_p10_a_frozen_largest_channel_is_not_the_figure(self):
        self.largest_out_of_sending(frozen=True)
