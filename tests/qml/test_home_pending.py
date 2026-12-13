"""Platurum, track home-pending (plan v1 + check edits E1-E11): BR-560 — the on-chain coins not confirmed yet as a row
«🕒 N» under the «On-chain» part of Home; BR-559 — the node names of the Channels list and of the restore page once the
network map is read.

Behaviour, BR-560:
- TestPendingFigure (R1-R6, the premises of the core the row stands on; they measure the core's get_balance through
  the REAL QEWallet, no network, a real seed wallet and real made-up transactions added the way the synchronizer adds
  them): an incoming coin and a channel-close-shaped one (an input not the wallet's) are unconfirmedBalance until mined,
  the total never holds them; a spend of a confirmed coin leaves 0 there, its change in confirmedBalance; a second spend
  of an unconfirmed change, a spend of mixed inputs, a future (time-locked) and a local (never sent) transaction paying
  the wallet are there (plan D1a, D1b, check E2, E4); the figure is the line «Not confirmed yet» of the window
  «On-chain» (explainMoney('onchain').unconf) — the window the row opens (check E5).
- TestRow, TestLikeSend, TestMirrored (T1-T7, the change itself): the REAL HomeTab through the scene of
  test_qml_home_fiat_tiles (the real QEConfig and QEFX, a made-up rate, a phone's device scale) over its stub wallet,
  whose unconfirmedBalance the frame sets — the row's sats, unit, icon, the plate's figure beside it, the words for a
  screen reader, a tap on the row and on the part (the window «On-chain»), the row's fiat value; no row at 0 and the
  card's height as the design measured it (check E6: the literals of test_qml_home_fiat_tiles._HEIGHTS); the card grows
  by one row only one under the other; «🕒 F» decides the grid and the fiat's place exactly as «↗ F» does (check E3, at
  344 / 360 / 690 dp x1.0 / x1.5 / x3.0, before and after the rate); Arabic and Persian: the row is the mirror image of
  the English one.
Behaviour, BR-559:
- TestListAliases: the REAL QEChannelListModel over the test suite's MockLNWallet with real channels; the name of the
  node is unknown when the model is built, then the core's event gossip_db_loaded (and ln_gossip_sync_progress) gives
  it: the row shows it, dataChanged names that row and the role node_alias only; a row whose name did not change is
  not named.
- TestRestoreAliases: the REAL QEChannelBackupRestore (the restore page's object) over a stand-in wallet; a name the
  page showed changes with the map -> `changed`; no change -> no `changed`. Fix round 1 (review A, A1): a channel the
  page showed leaves it (its record removed) — the batches of the map's sync that follow draw the page once, not once
  per batch.
- TestAliasThread (fix round 1, review B, P1, N3): the core's event loop on its own thread, as in the app, in a
  subprocess (the pattern of test_explain_next_threads.py): both events of the map, triggered on the loop thread, give
  the list's dataChanged and the restore page's `changed` on the main thread only, after the loop's call returned; the
  new name is read (the restore page too on ln_gossip_sync_progress).
Behaviour, BR-560, fix round 1:
- TestRowFiatGuard (review B, P2): no fiat value at the row — no «≈ No data» — while fiat is off and before the rate;
  with the rate the value by hand.
- TestX3NothingCut (review B, N2; brief acceptance 5): the row at x3.0, 344 / 360 / 690 dp, nothing cut, before the
  rate and with it.
Expected values: literals by hand (the sums of the cells, the made-up rate, the design's heights, the thread names),
never the code under test.
"""
import asyncio
import gc
import json
import os
import re
import subprocess
import sys
import types
import unittest
from decimal import Decimal

from PyQt6.QtCore import QCoreApplication, Qt

from electrum import SimpleConfig
from electrum import util
from electrum.transaction import Transaction, PartialTxOutput
from electrum.fee_policy import FixedFeePolicy
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.gui.qml.qewallet import QEWallet
from electrum.gui.qml.qechannellistmodel import QEChannelListModel

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from ..explain_next_helpers import receive, mine, future, outside_address, _raw
from ..lnhelpers import create_test_channels
from .qt_util import create_qcoreapplication, delete_qobject

SEED = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _known_loop(x):
    """the only Qt message a frame may log: the binding loop of the parts' HomeFitAmount at x1.5 / x3 the design found
    before any change (the rule of test_qml_home_fiat_tiles.TestFrames.test_a5_no_qml_message_but_the_known_loop)"""
    return 'HomeTab.qml' in x and 'Binding loop detected for property' in x and '"width"' in x

NBSP = ' '


def _sp(t):
    return (t or '').replace(NBSP, ' ').replace(' ', ' ')


# ---------------------------------------------------------------------------------------------------------------- R1-R6

class TestPendingFigure(ElectrumTestCase):
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.addClassCleanup(gc.collect)
        create_qcoreapplication(cls)

    def _qewallet(self):
        config = SimpleConfig({'electrum_path': self.electrum_path})
        wallet = restore_wallet_from_text__for_unittest(SEED, path=None, config=config)['wallet']
        wallet.db.put('stored_height', 1010)
        qewallet = QEWallet(wallet)
        self.addCleanup(delete_qobject, qewallet)
        self.addCleanup(qewallet.unregister_callbacks)
        return wallet, qewallet

    def _figures(self, qewallet):
        return (qewallet.confirmedBalance.satsInt, qewallet.unconfirmedBalance.satsInt, qewallet.totalBalance.satsInt)

    @staticmethod
    def _pay(wallet, inputs, out_value, fee):
        """an unconfirmed spend, signed by the wallet, of the wallet's coins `inputs` [(txid, index)]: `out_value` to
        outside, the rest less `fee` as change to the wallet (its output 1: no BIP69 sort)"""
        coins = [c for c in wallet.get_utxos() if (c.prevout.txid.hex(), c.prevout.out_idx) in set(inputs)]
        assert len(coins) == len(inputs), coins
        tx = wallet.make_unsigned_transaction(coins=coins, outputs=[PartialTxOutput.from_address_and_value(
            outside_address(), out_value)], fee_policy=FixedFeePolicy(fee), BIP69_sort=False)
        wallet.sign_transaction(tx, password=None)
        assert tx.is_complete()
        tx = Transaction(tx.serialize())
        wallet.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)
        return tx

    async def test_r1_incoming_until_mined_never_in_the_total(self):
        # brief acceptance 1-2: 10 000 confirmed + a channel's closing output in the mempool, 141 989 (its input is the
        # channel's funding output: not the wallet's) -> (10 000, 141 989), the total 10 000; mined -> (151 989, 0)
        wallet, qw = self._qewallet()
        a = wallet.get_receiving_addresses()[0]
        receive(wallet, 10_000, a, height=1000)
        close = receive(wallet, 141_989, wallet.get_receiving_addresses()[1])
        with self.subTest('r1.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual((10_000, 141_989, 10_000), self._figures(qw))
        mine(wallet, close.txid(), 1005)
        with self.subTest('r1.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual((151_989, 0, 151_989), self._figures(qw))

    async def test_r2_a_spend_of_a_confirmed_coin_gives_no_row(self):
        # brief acceptance 3: 100 000 confirmed, a spend: 30 000 out, 69 000 change (fee 1 000) -> change confirmed
        wallet, qw = self._qewallet()
        coin = receive(wallet, 100_000, wallet.get_receiving_addresses()[0], height=1000)
        self._pay(wallet, [(coin.txid(), 0)], 30_000, 1_000)
        with self.subTest('r2.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual((69_000, 0, 69_000), self._figures(qw))

    async def test_r3_a_spend_of_an_unconfirmed_change_is_in_the_row(self):
        # plan D1a (approved, check E9): the change of the second spend (48 000) leaves the plate and is in the row
        wallet, qw = self._qewallet()
        coin = receive(wallet, 100_000, wallet.get_receiving_addresses()[0], height=1000)
        first = self._pay(wallet, [(coin.txid(), 0)], 30_000, 1_000)
        with self.subTest('r3.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual(69_000, first.outputs()[1].value)
        self._pay(wallet, [(first.txid(), 1)], 20_000, 1_000)
        with self.subTest('r3.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual((0, 48_000, 0), self._figures(qw))

    async def test_r3b_mixed_inputs_part_of_the_change(self):
        # check E4: 10 000 confirmed + 50 000 unconfirmed spent together, 20 000 out, 39 000 change (fee 1 000): the
        # core counts the change confirmed up to the confirmed input (10 000), the rest (29 000) unconfirmed
        wallet, qw = self._qewallet()
        old = receive(wallet, 10_000, wallet.get_receiving_addresses()[0], height=1000)
        new = receive(wallet, 50_000, wallet.get_receiving_addresses()[1])
        self._pay(wallet, [(old.txid(), 0), (new.txid(), 0)], 20_000, 1_000)
        with self.subTest('r3b.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual((10_000, 29_000, 10_000), self._figures(qw))

    async def test_r4_a_future_transaction_is_in_the_row(self):
        # plan D1b: a time-locked sweep paying the wallet (as after a force close), 50 000
        wallet, qw = self._qewallet()
        future(wallet, 50_000, wallet.get_receiving_addresses()[0], wanted_height=1200)
        with self.subTest('r4.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual((0, 50_000, 0), self._figures(qw))

    async def test_r6_a_local_transaction_is_in_the_row(self):
        # check E2 (the coordinator: LOCAL stays, as in the window): a transaction paying the wallet, never sent, 25 000
        wallet, qw = self._qewallet()
        tx = Transaction(_raw([('5a' * 32, 0)], [(25_000, wallet.get_receiving_addresses()[0])]))
        with self.subTest('r6.a1'):   # (rule 1: each assertion red on its own)
            self.assertTrue(wallet.adb.add_transaction(tx, allow_unrelated=True))
        with self.subTest('r6.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual((0, 25_000, 0), self._figures(qw))

    async def test_r5_the_row_is_the_line_of_the_window(self):
        # check E5: the window «On-chain» the row opens says the same figure in «Not confirmed yet»
        wallet, qw = self._qewallet()
        receive(wallet, 10_000, wallet.get_receiving_addresses()[0], height=1000)
        receive(wallet, 141_989, wallet.get_receiving_addresses()[1])
        m = qw.explainMoney('onchain', [])
        with self.subTest('r5.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual((141_989, 141_989), (qw.unconfirmedBalance.satsInt, m['unconf']))


# ------------------------------------------------------------------------------------------------------------ T1-T7

# the made-up rate of test_qml_home_fiat_tiles (1 BTC = 87 654.32 EUR); by hand:
#   141 989 sat = 0.00141989 BTC x 87 654.32 = 124.4594... -> «124.46»;  10 000 sat = 0.0001 x 87 654.32 = 8.765 -> «8.77»
FIAT_PENDING, FIAT_PLATE = '124.46', '8.77'
OWNER = (10_000, 0, 10_000, 0, 0)   # the owner's card: on-chain 10 000, Lightning 0, the total 10 000


def _f(name, *, sums=OWNER, pending=0, width=360, scale='x1.0', fx='off', ccy='EUR', theme='light', **kw):
    from .test_qml_home_fiat_tiles import SCALES
    return dict(name=name, sum=name, ccy=ccy, width=width, scale=scale, theme=theme, fx=fx, sums=sums,
                pending=pending, setting=SCALES[scale][0], system=SCALES[scale][1], **kw)


class TestRow(unittest.TestCase):
    """T1-T6, check E6, E10"""

    @classmethod
    def setUpClass(cls):
        from .test_qml_home_fiat_tiles import _run, SUMS
        frames = [_f('row', pending=141_989, tap='homePartPending'),
                  _f('rowPart', pending=141_989, tap='homePartOnchain'),
                  _f('none', pending=0),
                  _f('fiat', pending=141_989, fx='on'),
                  # check E6: no row -> the design's heights (test_qml_home_fiat_tiles._HEIGHTS, the sums of
                  # its frames, fiat off); with the row: side by side the same, one under the other one row more
                  _f('off360', sums=SUMS['2btc']), _f('off360p', sums=SUMS['2btc'], pending=141_989),
                  _f('off344', sums=SUMS['2btc'], width=344), _f('off344p', sums=SUMS['2btc'], width=344, pending=141_989),
                  _f('off360x15', sums=SUMS['2btc'], scale='x1.5'),
                  _f('off360x15p', sums=SUMS['2btc'], scale='x1.5', pending=141_989),
                  # T3: the row goes when the coins are confirmed (the same frame again, 0: balanceChanged)
                  _f('gone', pending=0)]
        cls.m = {m['name']: m for m in _run(frames)}

    def test_t1_the_row(self):
        on = self.m['row']['tiles']['on']
        with self.subTest('t1.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual('10 000', _sp(on['sats']['text']))             # the plate: the confirmed figure
        row = on['rows']['pending']
        with self.subTest('t1.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual(('141 989', 'sat'), (_sp(row['sats']['text']), row['satUnit']['text']))
        with self.subTest('t1.a3'):   # (rule 1: each assertion red on its own)
            self.assertEqual(('schedule', True, 16), (row['iconName'], row['iconMono'], row['icon']['width']))
        with self.subTest('t1.a4'):   # (rule 1: each assertion red on its own)
            self.assertEqual(['pending'], sorted(on['rows']))
        with self.subTest('t1.a5'):   # (rule 1: each assertion red on its own)
            self.assertNotIn('pending', self.m['row']['tiles']['ln']['rows'])

    def test_t2_no_row_without_pending(self):
        for name in ('none', 'gone'):
            with self.subTest(frame=name):
                on = self.m[name]['tiles']['on']
                with self.subTest('t2.a1'):   # (rule 1: each assertion red on its own)
                    self.assertEqual(({}, 'On-chain'), (on['rows'], on['button']))

    def test_t2_e6_heights_without_the_row_as_the_design_measured(self):
        # test_qml_home_fiat_tiles._HEIGHTS, fiat off (literals of the design's table): 360 x1.0 292, 344 x1.0 313,
        # 360 x1.5 395
        for name, want in (('off360', 292), ('off344', 313), ('off360x15', 395)):
            with self.subTest(frame=name):
                with self.subTest('e6.a1'):   # (rule 1: each assertion red on its own)
                    self.assertAlmostEqual(want, self.m[name]['card']['height'], delta=1)

    def test_e10_the_card_grows_by_one_row_only_one_under_the_other(self):
        # side by side (360 x1.0): the Lightning part is the taller (two rows), the card keeps 292
        with self.subTest('e10.a1'):   # (rule 1: each assertion red on its own)
            self.assertTrue(self.m['off360p']['sideBySide'])
        with self.subTest('e10.a2'):   # (rule 1: each assertion red on its own)
            self.assertAlmostEqual(292, self.m['off360p']['card']['height'], delta=1)
        # one under the other: + the row (as tall as the «↗» row of the same frame) + its 4 dp above it
        for name, base in (('off344p', 313), ('off360x15p', 395)):
            with self.subTest(frame=name):
                m = self.m[name]
                with self.subTest('e10.a3'):   # (rule 1: each assertion red on its own)
                    self.assertFalse(m['sideBySide'])
                send = m['tiles']['ln']['rows']['send']['rect']['height']
                with self.subTest('e10.a4'):   # (rule 1: each assertion red on its own)
                    self.assertAlmostEqual(base + send + 4, m['card']['height'], delta=1)

    def test_t5_the_words_for_a_screen_reader(self):
        with self.subTest('t5.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual('On-chain, Waiting for confirmation: 141 989 sat',
                             _sp(self.m['row']['tiles']['on']['button']))
        # the Lightning part's name unchanged (the stub's figures: 0 and 0)
        with self.subTest('t5.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual('Lightning, Can send: 0 sat, Can receive: 0 sat', _sp(self.m['row']['tiles']['ln']['button']))

    def test_t6_a_tap_on_the_row_or_the_part_opens_on_chain(self):
        for name in ('row', 'rowPart'):
            with self.subTest(frame=name):
                with self.subTest('t6.a1'):   # (rule 1: each assertion red on its own)
                    self.assertEqual([['explainMoney', 'onchain', False]], self.m[name]['tap'])

    def test_t4_the_row_fiat_value(self):
        on = self.m['fiat']['tiles']['on']
        row = on['rows']['pending']
        with self.subTest('t4.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual(('≈ ' + FIAT_PENDING, 'EUR'), (_sp(row['fiatAmount']['text']), row['fiatUnit']['text']))
        with self.subTest('t4.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual('≈ ' + FIAT_PLATE, _sp(on['fiatAmount']['text']))
        with self.subTest('t4.a3'):   # (rule 1: each assertion red on its own)
            self.assertEqual(on['fiatWhere'], row['fiatWhere'])   # one decision for every line of the card

    def test_nothing_cut_no_qml_message(self):
        for name, m in self.m.items():
            with self.subTest(frame=name):
                with self.subTest('cut.a1'):   # (rule 1: each assertion red on its own)
                    self.assertEqual([], m['problems'])
                with self.subTest('cut.a2'):   # (rule 1: each assertion red on its own)
                    # fix round 1 (review B, N1): only the known loop of HomeTab's "width", not any binding loop
                    self.assertEqual([], [x for x in m['messages'] if not _known_loop(x)])


class TestLikeSend(unittest.TestCase):
    """T7 (check E3): one card twice — F in «🕒» (all else 0), F in «↗» (all else 0); the grid, the place of the fiat
    and the size of the figure the same; before the rate and with it the columns do not move (BR-304)"""

    F = (2_100_000_000, 141_989)
    WIDTHS = (344, 360, 690)
    SCALES_ = ('x1.0', 'x1.5', 'x3.0')

    @classmethod
    def setUpClass(cls):
        from .test_qml_home_fiat_tiles import _run
        frames = []
        for F in cls.F:
            for w in cls.WIDTHS:
                for sc in cls.SCALES_:
                    frames.append(_f('p-%d-%d-%s' % (F, w, sc), sums=(0, 0, 0, 0, 0), pending=F, width=w, scale=sc,
                                     fx='norate', seq=['on']))
                    frames.append(_f('s-%d-%d-%s' % (F, w, sc), sums=(0, 0, 0, F, 0), width=w, scale=sc,
                                     fx='norate', seq=['on']))
        cls.m = {m['name']: m for m in _run(frames)}

    def test_t7_the_same_grid_fiat_place_and_size(self):
        n = 0
        for F in self.F:
            for w in self.WIDTHS:
                for sc in self.SCALES_:
                    key = '%d-%d-%s' % (F, w, sc)
                    p, s = self.m['p-' + key]['steps'], self.m['s-' + key]['steps']
                    with self.subTest(frame=key):
                        # the columns: the same, before the rate and with it, and they do not move with the rate
                        with self.subTest('t7.a1'):   # (rule 1: each assertion red on its own)
                            self.assertEqual([s[0]['sideBySide'], s[1]['sideBySide']],
                                             [p[0]['sideBySide'], p[1]['sideBySide']])
                        with self.subTest('t7.a2'):   # (rule 1: each assertion red on its own)
                            self.assertEqual(p[0]['sideBySide'], p[1]['sideBySide'])
                        pr = p[1]['tiles']['on']['rows']['pending']
                        sr = s[1]['tiles']['ln']['rows']['send']
                        # the fiat beside or below, and the figure drawn at the same size
                        with self.subTest('t7.a3'):   # (rule 1: each assertion red on its own)
                            self.assertEqual((sr['fiatWhere'], sr['sats']['px']), (pr['fiatWhere'], pr['sats']['px']))
                        n += 1
        with self.subTest('t7.a4'):   # (rule 1: each assertion red on its own)
            self.assertEqual(18, n)


class TestMirrored(unittest.TestCase):
    """ar, fa (brief acceptance 5): the row is the mirror image of the English one — the sats and «sat» (digits, then
    unit) at the start edge, the fiat value at the end, the icon (not mirrored itself) at its mirror place"""

    @classmethod
    def setUpClass(cls):
        from .test_qml_home_fiat_tiles import _run, SUMS
        frames = [_f('mirror', sums=SUMS['2btc'], pending=141_989, fx='on')]
        cls.en = _run(frames)[0]
        cls.rtl = {lang: _run(frames, language=lang, mirrored=True)[0] for lang in ('ar_SA', 'fa_IR')}

    def test_the_row_is_the_mirror_image(self):
        from .test_qml_rtl_scenes import _span, W, TOL
        e = self.en['tiles']['on']['rows']['pending']
        for lang, m in self.rtl.items():
            a = m['tiles']['on']['rows']['pending']
            with self.subTest(lang=lang):
                with self.subTest('mirror.a1'):   # (rule 1: each assertion red on its own)
                    self.assertEqual(['beside', 'beside'], [e['fiatWhere'], a['fiatWhere']])
                with self.subTest('mirror.a2'):   # (rule 1: each assertion red on its own)
                    self.assertLessEqual(_span(a['sats'])[1], _span(a['satUnit'])[0] + TOL, f'{a}')   # digits, then unit
                e_pair = [min(_span(e['sats'])[0], _span(e['satUnit'])[0]), max(_span(e['sats'])[1], _span(e['satUnit'])[1])]
                a_pair = [min(_span(a['sats'])[0], _span(a['satUnit'])[0]), max(_span(a['sats'])[1], _span(a['satUnit'])[1])]
                with self.subTest('mirror.a3'):   # (rule 1: each assertion red on its own)
                    self.assertAlmostEqual(W - e_pair[1], a_pair[0], delta=TOL)
                with self.subTest('mirror.a4'):   # (rule 1: each assertion red on its own)
                    self.assertAlmostEqual(W - e_pair[0], a_pair[1], delta=TOL)
                e_fiat = [e['fiatBox']['x'], e['fiatBox']['x'] + e['fiatBox']['width']]
                a_fiat = [a['fiatBox']['x'], a['fiatBox']['x'] + a['fiatBox']['width']]
                with self.subTest('mirror.a5'):   # (rule 1: each assertion red on its own)
                    self.assertAlmostEqual(W - e_fiat[1], a_fiat[0], delta=TOL)
                with self.subTest('mirror.a6'):   # (rule 1: each assertion red on its own)
                    self.assertLessEqual(a_fiat[1], a_pair[0])
                # «schedule» is not drawn mirrored: its left edge goes to the mirror of the English right edge
                with self.subTest('mirror.a7'):   # (rule 1: each assertion red on its own)
                    self.assertAlmostEqual(W - e['icon']['x'] - 16, a['icon']['x'], delta=TOL)
                with self.subTest('mirror.a8'):   # (rule 1: each assertion red on its own)
                    self.assertEqual([], m['problems'])


class TestRowFiatGuard(unittest.TestCase):
    """fix round 1, review B, P2 (brief acceptance 1: the row's fiat value «when fiat is on»; BR-295 / BR-304: none
    while fiat is off and without a rate): the row draws no fiat value — no «≈ No data» — while fiat is off (side by
    side, one under the other, x1.5) and before the rate comes; with the rate, the value by hand"""

    @classmethod
    def setUpClass(cls):
        from .test_qml_home_fiat_tiles import _run, SUMS
        frames = [_f('off', pending=141_989),
                  _f('offStack', sums=SUMS['2btc'], width=344, pending=141_989),
                  _f('offX15', sums=SUMS['2btc'], scale='x1.5', pending=141_989),
                  _f('norate', sums=(0, 0, 0, 0, 0), pending=141_989, fx='norate', seq=['on'])]
        cls.m = {m['name']: m for m in _run(frames)}

    @staticmethod
    def _fiat(tiles):
        row = tiles['on']['rows']['pending']
        return row['fiatAmount'] and _sp(row['fiatAmount']['text']), row['fiatsShown']

    def test_no_row_fiat_while_fiat_is_off(self):
        for name in ('off', 'offStack', 'offX15'):
            with self.subTest(frame=name):
                with self.subTest('guard.a1'):   # (rule 1: each assertion red on its own)
                    self.assertEqual((None, 0), self._fiat(self.m[name]['tiles']))

    def test_no_row_fiat_before_the_rate_then_its_value(self):
        steps = self.m['norate']['steps']
        with self.subTest('guard.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual((None, 0), self._fiat(steps[0]['tiles']))
        with self.subTest('guard.a3'):   # (rule 1: each assertion red on its own)
            self.assertEqual(('≈ ' + FIAT_PENDING, 1), self._fiat(steps[1]['tiles']))

    def test_no_qml_message_but_the_known_loop(self):
        for name, m in self.m.items():
            with self.subTest(frame=name):
                with self.subTest('guard.a4'):   # (rule 1: each assertion red on its own)
                    self.assertEqual([], [x for x in m['messages'] if not _known_loop(x)])


class TestX3NothingCut(unittest.TestCase):
    """fix round 1, review B, N2 (brief acceptance 5: x3, the narrow screen): the row at x3.0 on 344 / 360 / 690 dp, a
    long figure and the owner's — the card all 0 but the row, before the rate and with it (the frames of T7), and the
    owner's card with the rate: the row's figure whole, nothing cut, no Qt message but the known loop"""

    F = (2_100_000_000, 141_989)
    WIDTHS = (344, 360, 690)

    @classmethod
    def setUpClass(cls):
        from .test_qml_home_fiat_tiles import _run
        frames = []
        for F in cls.F:
            for w in cls.WIDTHS:
                frames.append(_f('p-%d-%d' % (F, w), sums=(0, 0, 0, 0, 0), pending=F, width=w, scale='x3.0',
                                 fx='norate', seq=['on']))
                frames.append(_f('o-%d-%d' % (F, w), pending=F, width=w, scale='x3.0', fx='on'))
        cls.m = {m['name']: m for m in _run(frames)}

    def test_x3_nothing_cut(self):
        n = 0
        for F in self.F:
            for w in self.WIDTHS:
                for kind in ('p', 'o'):
                    name = '%s-%d-%d' % (kind, F, w)
                    m = self.m[name]
                    for i, s in enumerate(m['steps'] if kind == 'p' else [m]):
                        with self.subTest(frame=name, step=i):
                            with self.subTest('x3.a1'):   # (rule 1: each assertion red on its own)
                                self.assertEqual(str(F), re.sub(r'\D', '', s['tiles']['on']['rows']['pending']['sats']
                                                                ['text']))
                            with self.subTest('x3.a2'):   # (rule 1: each assertion red on its own)
                                self.assertEqual([], s['problems'])
                        n += 1
                    with self.subTest(frame=name):
                        with self.subTest('x3.a3'):   # (rule 1: each assertion red on its own)
                            self.assertEqual([], [x for x in m['messages'] if not _known_loop(x)])
        with self.subTest('x3.a4'):   # (rule 1: each assertion red on its own)
            self.assertEqual(18, n)   # by hand: 2 figures x 3 widths x (2 steps of «p» + 1 of «o»)


# ------------------------------------------------------------------------------------------------------------- BR-559

class TestListAliases(ElectrumTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.alice_lw = self.create_mock_lnwallet(name='alice')
        self.bob_lw = self.create_mock_lnwallet(name='bob')
        self.carol_lw = self.create_mock_lnwallet(name='carol')
        self.wallet = self.bob_lw.wallet
        self.names = {}
        self.bob_lw.lnpeermgr.get_node_alias = lambda node_id: self.names.get(bytes(node_id))

    async def _event(self, name):
        util.trigger_callback(name)
        for _ in range(5):
            await asyncio.sleep(0)
        QCoreApplication.processEvents()

    async def test_the_name_comes_with_the_map(self):
        to_alice, _a = create_test_channels(alice_lnwallet=self.bob_lw, bob_lnwallet=self.alice_lw)
        self.bob_lw._add_channel(to_alice)
        to_carol, _c = create_test_channels(alice_lnwallet=self.bob_lw, bob_lnwallet=self.carol_lw)
        self.bob_lw._add_channel(to_carol)
        self.names[bytes(to_carol.node_id)] = 'Carol'   # known before the map: its row must not be named again
        model = QEChannelListModel(self.wallet)
        self.addCleanup(delete_qobject, model)
        alias = Qt.ItemDataRole.UserRole + QEChannelListModel._ROLE_NAMES.index('node_alias')
        nid = Qt.ItemDataRole.UserRole + QEChannelListModel._ROLE_NAMES.index('node_id')
        rows = {model.data(model.index(i, 0), nid): i for i in range(model.rowCount(None))}
        alice_row, carol_row = rows[to_alice.node_id.hex()], rows[to_carol.node_id.hex()]
        with self.subTest('list.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual(('', 'Carol'), (model.data(model.index(alice_row, 0), alias),
                                             model.data(model.index(carol_row, 0), alias)))
        seen = []
        model.dataChanged.connect(lambda tl, br, roles: seen.append((tl.row(), br.row(), list(roles))))
        await self._event('gossip_db_loaded')
        with self.subTest('list.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual([], seen)   # the map knows no new name: nothing changes
        self.names[bytes(to_alice.node_id)] = 'Alice'
        await self._event('gossip_db_loaded')
        with self.subTest('list.a3'):   # (rule 1: each assertion red on its own)
            self.assertEqual('Alice', model.data(model.index(alice_row, 0), alias))
        with self.subTest('list.a4'):   # (rule 1: each assertion red on its own)
            self.assertEqual([(alice_row, alice_row, [alias])], seen)
        # a node announcement while the map syncs renames it again
        self.names[bytes(to_alice.node_id)] = 'Alice 2'
        await self._event('ln_gossip_sync_progress')
        with self.subTest('list.a5'):   # (rule 1: each assertion red on its own)
            self.assertEqual('Alice 2', model.data(model.index(alice_row, 0), alias))
        with self.subTest('list.a6'):   # (rule 1: each assertion red on its own)
            self.assertEqual([(alice_row, alice_row, [alias])] * 2, seen)


class TestRestoreAliases(ElectrumTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def test_changed_only_when_a_shown_name_changes(self):
        from electrum.gui.qml.qechannelrestore import QEChannelBackupRestore
        node, cid = bytes.fromhex('02' + '11' * 32), bytes.fromhex('33' * 32)
        names = {}
        lw = types.SimpleNamespace(
            channel_backups={}, get_channel_by_id=lambda c: types.SimpleNamespace(node_id=node) if c == cid else None,
            lnpeermgr=types.SimpleNamespace(get_node_alias=lambda n: names.get(bytes(n))))
        restore = QEChannelBackupRestore()
        restore._wallet = types.SimpleNamespace(wallet=types.SimpleNamespace(lnworker=lw))
        self.addCleanup(delete_qobject, restore)
        self.addCleanup(restore.stop)   # (cleanups run last-in first-out: stop, then delete)
        with self.subTest('restore.a1'):   # (rule 1: each assertion red on its own)
            self.assertEqual(node.hex()[:16], restore._name_of(cid))   # what a row shows before the map: the key
        changed = []
        restore.changed.connect(lambda: changed.append(1))

        async def event(name):
            util.trigger_callback(name)
            for _ in range(5):
                await asyncio.sleep(0)
            for _ in range(3):
                QCoreApplication.processEvents()
        await event('gossip_db_loaded')
        with self.subTest('restore.a2'):   # (rule 1: each assertion red on its own)
            self.assertEqual([], changed)   # no new name
        names[node] = 'Dave'
        await event('gossip_db_loaded')
        with self.subTest('restore.a3'):   # (rule 1: each assertion red on its own)
            self.assertEqual([1], changed)
        with self.subTest('restore.a4'):   # (rule 1: each assertion red on its own)
            self.assertEqual('Dave', restore._name_of(cid))
        await event('ln_gossip_sync_progress')
        with self.subTest('restore.a5'):   # (rule 1: each assertion red on its own)
            self.assertEqual([1], changed)   # the name shown is the map's: nothing to draw again


    async def test_a_channel_off_the_page_draws_it_once(self):
        # fix round 1 (review A, A1): a channel found from the seed is on the page (its record names the node), then
        # the record goes (REDEEMED: lnchannel.py removes it) — the page reads its name no more; the next three batches
        # of the map's sync draw the page once (the name it would get changed: the channel's id), not once per batch
        from electrum.gui.qml.qechannelrestore import QEChannelBackupRestore
        node, cid = bytes.fromhex('02' + '22' * 32), bytes.fromhex('55' * 32)
        names = {node: 'Erin'}
        lw = types.SimpleNamespace(
            channel_backups={cid: types.SimpleNamespace(node_id=node)}, get_channel_by_id=lambda c: None,
            lnpeermgr=types.SimpleNamespace(get_node_alias=lambda n: names.get(bytes(n))))
        restore = QEChannelBackupRestore()
        restore._wallet = types.SimpleNamespace(wallet=types.SimpleNamespace(lnworker=lw))
        self.addCleanup(delete_qobject, restore)
        self.addCleanup(restore.stop)   # (cleanups run last-in first-out: stop, then delete)
        with self.subTest('restore.a6'):   # (rule 1: each assertion red on its own)
            self.assertEqual('Erin', restore._name_of(cid))   # the row's name, read by the page
        changed = []
        restore.changed.connect(lambda: changed.append(1))
        lw.channel_backups.pop(cid)
        for _ in range(3):
            util.trigger_callback('ln_gossip_sync_progress')
            for _ in range(5):
                await asyncio.sleep(0)
            for _ in range(3):
                QCoreApplication.processEvents()
        with self.subTest('restore.a7'):   # (rule 1: each assertion red on its own)
            self.assertEqual([1], changed)


# --------------------------------------------------------------------------------------------- BR-559, the thread

_ALIAS_DRIVER = r'''
import asyncio, json, sys, threading, types
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QCoreApplication, Qt
app = QCoreApplication([])
from electrum import constants, util
constants.BitcoinTestnet.set_as_network()
from electrum.lnchannel import ChannelState
from electrum.gui.qml.qechannellistmodel import QEChannelListModel
from electrum.gui.qml.qechannelrestore import QEChannelBackupRestore

out = {}
loop, stop_loop, loop_thread = util.create_and_start_event_loop()


def who():
    return 'main' if threading.current_thread() is threading.main_thread() else 'loop'


def on_loop(fn):
    async def run():
        return fn()
    return asyncio.run_coroutine_threadsafe(run(), loop).result(timeout=60)


def settle():
    for _ in range(3):
        app.processEvents()


try:
    node = bytes.fromhex('02' + '11' * 32)

    # the list: one open channel, its node unnamed when the model is built
    names = {}

    class Chan:   # what QEChannelListModel reads of a channel
        channel_id = bytes.fromhex('33' * 32)
        node_id = node
        def short_id_for_GUI(self): return '1x1x1'
        def get_state_for_GUI(self): return 'OPEN'
        def get_state(self): return ChannelState.OPEN
        def is_backup(self): return False
        def is_initiator(self): return True
        def get_capacity(self): return 100000
        def available_to_spend(self, who): return 0
        def balance(self, who): return 0
        def is_frozen_for_sending(self): return False
        def is_frozen_for_receiving(self): return False

    ch = Chan()
    lw = types.SimpleNamespace(get_channel_objects=lambda: {ch.channel_id: ch}, is_trampoline_peer=lambda n: False,
                               channels={ch.channel_id: ch},
                               lnpeermgr=types.SimpleNamespace(get_node_alias=lambda n: names.get(bytes(n))))
    model = QEChannelListModel(types.SimpleNamespace(lnworker=lw))
    role = Qt.ItemDataRole.UserRole + QEChannelListModel._ROLE_NAMES.index('node_alias')
    seen = []
    model.dataChanged.connect(lambda a, b, r: seen.append(who()), type=Qt.ConnectionType.DirectConnection)
    out['list'] = {}
    for ev, name in (('gossip_db_loaded', 'Name 0'), ('ln_gossip_sync_progress', 'Name 1')):
        names[node] = name
        seen.clear()
        on_loop(lambda: util.trigger_callback(ev))
        r = dict(on_loop=list(seen))   # what ran before the loop's call returned
        settle()
        r['after'] = list(seen)
        r['alias'] = model.data(model.index(0, 0), role)
        out['list'][ev] = r

    # the restore page: a row shows the node's key, then the map names it, then a batch of the sync renames it
    cid = bytes.fromhex('44' * 32)
    rnames = {}
    rlw = types.SimpleNamespace(
        channel_backups={}, get_channel_by_id=lambda c: types.SimpleNamespace(node_id=node) if c == cid else None,
        lnpeermgr=types.SimpleNamespace(get_node_alias=lambda n: rnames.get(bytes(n))))
    restore = QEChannelBackupRestore()
    restore._wallet = types.SimpleNamespace(wallet=types.SimpleNamespace(lnworker=rlw))
    restore._name_of(cid)
    rseen = []
    restore.changed.connect(lambda: rseen.append(who()), type=Qt.ConnectionType.DirectConnection)
    out['restore'] = {}
    for ev, name in (('gossip_db_loaded', 'Dave'), ('ln_gossip_sync_progress', 'Dave 2')):
        rnames[node] = name
        rseen.clear()
        on_loop(lambda: util.trigger_callback(ev))
        r = dict(on_loop=list(rseen))
        settle()
        r['after'] = list(rseen)
        r['shown'] = restore._name_of(cid)   # the page's read after `changed`
        out['restore'][ev] = r
    restore.stop()
finally:
    loop.call_soon_threadsafe(stop_loop.set_result, 1)
    loop_thread.join(timeout=20)
print('JSON ' + json.dumps(out))
sys.stdout.flush()
'''


class TestAliasThread(unittest.TestCase):
    """fix round 1, review B, P1 (the contract «Qt only from the GUI thread», test_explain_next_threads.py) and N3 (the
    restore page's positive case of ln_gossip_sync_progress): each event of the map triggered on the loop thread runs
    nothing of Qt there — a value read when the loop's call has returned — and after processEvents() on the main thread
    the list's dataChanged and the restore page's `changed` have come there, once, with the new name"""

    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        proc = subprocess.run([sys.executable, '-c', _ALIAS_DRIVER, ROOT], capture_output=True, text=True, env=env,
                              timeout=300, cwd=ROOT)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        cls.out = json.loads(lines[-1][5:])
        print('THREAD', cls.out)

    def test_the_list_names_the_row_on_the_main_thread(self):
        for ev, want in (('gossip_db_loaded', 'Name 0'), ('ln_gossip_sync_progress', 'Name 1')):
            r = self.out['list'][ev]
            with self.subTest(event=ev):
                with self.subTest('thread.a1'):   # (rule 1: each assertion red on its own)
                    self.assertEqual(([], ['main']), (r['on_loop'], r['after']))
                with self.subTest('thread.a2'):   # (rule 1: each assertion red on its own)
                    self.assertEqual(want, r['alias'])

    def test_the_restore_page_is_drawn_on_the_main_thread(self):
        for ev, want in (('gossip_db_loaded', 'Dave'), ('ln_gossip_sync_progress', 'Dave 2')):
            r = self.out['restore'][ev]
            with self.subTest(event=ev):
                with self.subTest('thread.a3'):   # (rule 1: each assertion red on its own)
                    self.assertEqual(([], ['main']), (r['on_loop'], r['after']))
                with self.subTest('thread.a4'):   # (rule 1: each assertion red on its own)
                    self.assertEqual(want, r['shown'])
