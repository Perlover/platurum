"""Platurum, track min-funding-50k (BR-488), plan v2 + edits E11–E13 of its check: the channel-opening minimum is
50 000 sat; above it the remote node decides, and its refusal reaches the user in plain words.

Behaviour (real objects: the core's ChannelConfig, two real LNWallets of the suite — MockLNWallet over a real
Standard_Wallet — and the real Peer.channel_establishment_flow over the suite's in-memory transport; the refusing node
is a PeerInTests whose on_open_channel answers with a scripted `error` / `warning`, as LND, CLN or Eclair would). The
expected values are literals typed from the plan (the owner's 50 000, BOLT-derived floors computed by hand, the user
texts T1–T3 of plan v2 D5), never read from the code under test.
- TestTheMinimum (K1): the constant is the owner's number.
- TestValidateParams (K2, E2, E11, round 1 B1): the minimum, the reserve cap of each side, the in-flight floor (45 %
  in whole sat), both sides.
- TestRealOpening (K2b, E3, round 1 A1/A2): a real 50 000 opening between two real wallets completes, reserves
  546 / 546, the pending-id set empty on both sides; a warning with the all-zero id does not end an opening (guard).
- TestQtCoins (K4): the coins menu of the desktop UTXO list offers a channel from 50 000.
- TestRefusal (K5, E5, E6, E12): the node's error / warning during an opening ends it at once with the plain text;
  the classifier and the cleaning on long and dirty texts; the pending-id set is empty after every end; a warning
  about an incoming opening and the old error text of other callers are unchanged (guards).
- TestJit (K7, guard): the just-in-time channel request keeps the provider's 200 000.
- TestSuggestion (K8, guard): the desktop's channel proposal keeps its floor of 200 000.
"""
import asyncio
import dataclasses
import os
import types
from unittest import mock

import electrum.trampoline
from electrum import lnpeer, lnutil
from electrum.fee_policy import FeePolicy
from electrum.interface import GracefulDisconnect
from electrum.lntransport import LNPeerAddr
from electrum.lnutil import LOCAL, REMOTE, ChannelType, LnFeatures
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.bitcoin import address_to_script
from electrum.transaction import Transaction

from . import ElectrumTestCase
from .lnhelpers import PeerInTests, transport_pair

# plan v2 D5, typed from the plan; T1 with its next step since BR-493 (brief ui-batch-110a item 4)
T1 = 'The node refused to open the channel. Try another node, or try this one again later.'
T2 = ('The node refused to open the channel: it accepts only larger channels. '
      'Try a larger amount or another node.')
REPLY = 'The node\'s reply: “{}”'
LND_SMALL = 'chan size of 0.0005 BTC is below min chan size of 0.001 BTC'


def _coin(wallet, prevout_byte: str, value: int) -> None:
    """an unconfirmed incoming coin of `value` sat to the wallet's first address (one made-up input)"""
    spk = address_to_script(wallet.get_receiving_addresses()[0])
    tx = Transaction('02000000' + '01' + prevout_byte * 32 + '00000000' + '00' + 'fdffffff' + '01'
                     + value.to_bytes(8, 'little').hex() + bytes([len(spk)]).hex() + spk.hex() + '00000000')
    wallet.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)


class TestTheMinimum(ElectrumTestCase):

    def test_the_minimum_is_the_owners_number(self):  # K1
        self.assertEqual(50_000, lnutil.MIN_FUNDING_SAT)


class TestValidateParams(ElectrumTestCase):
    """K2: ChannelConfig.validate_params on a valid config of the core, with one field changed per case; the verdict is
    None (accepted) or the refusal's text"""

    async def asyncSetUp(self):
        await super().asyncSetUp()  # the suite's event loop exists from here (MockNetwork needs it)
        self.w = self.create_mock_lnwallet(name='alice')
        self.cfg, _keys = self.w.make_local_config_for_new_channel(
            funding_sat=1_000_000, push_msat=0, initiator=REMOTE,
            channel_type=ChannelType(ChannelType.OPTION_STATIC_REMOTEKEY | ChannelType.OPTION_ANCHORS),
            multisig_funding_keypair=None, peer_features=LnFeatures(0))

    def verdict(self, *, funding_sat, is_local, **changes):
        cfg = dataclasses.replace(self.cfg, **changes)
        try:
            cfg.validate_params(funding_sat=funding_sat, config=self.w.config, peer_features=LnFeatures(0),
                                is_local=is_local)
        except Exception as e:
            return str(e)
        return None

    def test_the_minimum(self):
        for is_local in (True, False):
            with self.subTest(is_local=is_local):
                self.assertEqual('funding_sat too low: 49999 sat < 50000',
                                 self.verdict(funding_sat=49_999, is_local=is_local, reserve_sat=546,
                                              max_htlc_value_in_flight_msat=49_999_000))
                self.assertIsNone(self.verdict(funding_sat=50_000, is_local=is_local, reserve_sat=546,
                                               max_htlc_value_in_flight_msat=50_000_000))

    def test_the_reserve_cap_of_our_side(self):  # D2: max(1 %, 546)
        self.assertIsNone(self.verdict(funding_sat=50_000, is_local=True, reserve_sat=546,
                                       max_htlc_value_in_flight_msat=50_000_000))
        self.assertEqual('LOCAL. reserve too high: 547, funding_sat: 50000',
                         self.verdict(funding_sat=50_000, is_local=True, reserve_sat=547,
                                      max_htlc_value_in_flight_msat=50_000_000))

    def test_the_reserve_cap_of_the_peers_side(self):  # D2 + E2: max(1 %, 1 000)
        self.assertIsNone(self.verdict(funding_sat=50_000, is_local=False, reserve_sat=1_000,
                                       max_htlc_value_in_flight_msat=50_000_000))
        self.assertEqual('REMOTE. reserve too high: 1001, funding_sat: 50000',
                         self.verdict(funding_sat=50_000, is_local=False, reserve_sat=1_001,
                                      max_htlc_value_in_flight_msat=50_000_000))

    def test_the_reserve_cap_at_1_percent_is_unchanged(self):  # guard: 200 000, both sides
        for is_local, side in ((True, 'LOCAL'), (False, 'REMOTE')):
            with self.subTest(is_local=is_local):
                self.assertIsNone(self.verdict(funding_sat=200_000, is_local=is_local, reserve_sat=2_000,
                                               max_htlc_value_in_flight_msat=200_000_000))
                self.assertEqual(f'{side}. reserve too high: 2001, funding_sat: 200000',
                                 self.verdict(funding_sat=200_000, is_local=is_local, reserve_sat=2_001,
                                              max_htlc_value_in_flight_msat=200_000_000))

    def test_the_in_flight_floor(self):  # D8 (E1): min(45 % of the channel, 90 000 000 msat)
        for is_local, side in ((True, 'LOCAL'), (False, 'REMOTE')):
            with self.subTest(is_local=is_local):
                self.assertIsNone(self.verdict(funding_sat=50_000, is_local=is_local, reserve_sat=546,
                                               max_htlc_value_in_flight_msat=22_500_000))
                self.assertEqual(f'{side}. max_htlc_value_in_flight_msat is too small: 22499999',
                                 self.verdict(funding_sat=50_000, is_local=is_local, reserve_sat=546,
                                              max_htlc_value_in_flight_msat=22_499_999))

    def test_the_in_flight_floor_in_whole_sat(self):  # round 1, B1: a 45 % peer that counts in whole sat
        # a peer that takes its 45 % in whole sat (Eclair's default, from memory) offers floor(funding · 45 / 100) sat,
        # below the exact 45 % in msat at every amount that is not a multiple of 20 sat; by hand: 50 010 · 0.45 =
        # 22 504.5 -> 22 504 sat, 109 632 · 0.45 = 49 334.4 -> 49 334, 199 999 · 0.45 = 89 999.55 -> 89 999
        for funding_sat, floor_msat in ((50_010, 22_504_000), (109_632, 49_334_000), (199_999, 89_999_000)):
            for is_local, side in ((True, 'LOCAL'), (False, 'REMOTE')):
                with self.subTest(funding_sat=funding_sat, is_local=is_local):
                    self.assertIsNone(self.verdict(funding_sat=funding_sat, is_local=is_local, reserve_sat=546,
                                                   max_htlc_value_in_flight_msat=floor_msat))
                    self.assertEqual(f'{side}. max_htlc_value_in_flight_msat is too small: {floor_msat - 1}',
                                     self.verdict(funding_sat=funding_sat, is_local=is_local, reserve_sat=546,
                                                  max_htlc_value_in_flight_msat=floor_msat - 1))

    def test_the_in_flight_floor_from_200_000_is_unchanged(self):  # guards, E11 (the 90 000 000 cap kept)
        for funding_sat, reserve in ((200_000, 2_000), (1_000_000, 10_000)):
            for is_local, side in ((True, 'LOCAL'), (False, 'REMOTE')):
                with self.subTest(funding_sat=funding_sat, is_local=is_local):
                    self.assertIsNone(self.verdict(funding_sat=funding_sat, is_local=is_local, reserve_sat=reserve,
                                                   max_htlc_value_in_flight_msat=90_000_000))
                    self.assertEqual(f'{side}. max_htlc_value_in_flight_msat is too small: 89999999',
                                     self.verdict(funding_sat=funding_sat, is_local=is_local, reserve_sat=reserve,
                                                  max_htlc_value_in_flight_msat=89_999_999))


class _Pair(ElectrumTestCase):
    """alice (a real LNWallet with one coin) and a node at the other end of the suite's in-memory transport; the node is
    a trampoline for alice (a wallet without gossip opens channels to trampolines only)"""

    def make_pair(self, bob_peer_class=PeerInTests, *, coin=1_000_000):
        self.alice = self.create_mock_lnwallet(name='alice')
        self.bob = self.create_mock_lnwallet(name='bob')
        self.bob.config.LIGHTNING_USE_RECOVERABLE_CHANNELS = False  # a listening node: no allowance rule (BR-52)
        electrum.trampoline._TRAMPOLINE_NODES_UNITTESTS['bob'] = LNPeerAddr(
            host='127.0.0.1', port=9735, pubkey=self.bob.node_keypair.pubkey)
        self.addCleanup(electrum.trampoline._TRAMPOLINE_NODES_UNITTESTS.clear)
        _coin(self.alice.wallet, 'a1', coin)
        t_ab, t_ba = transport_pair(self.alice.node_keypair, self.bob.node_keypair, 'alice->bob', 'bob->alice')
        self.p_ab = PeerInTests(self.alice, self.bob.node_keypair.pubkey, t_ab)
        self.p_ba = bob_peer_class(self.bob, self.alice.node_keypair.pubkey, t_ba)
        self.alice.lnpeermgr._peers[self.p_ab.pubkey] = self.p_ab
        self.bob.lnpeermgr._peers[self.p_ba.pubkey] = self.p_ba
        self.loops = [asyncio.get_running_loop().create_task(p._message_loop()) for p in (self.p_ab, self.p_ba)]

        async def stop_loops():
            for t in self.loops:
                t.cancel()
            await asyncio.gather(*self.loops, return_exceptions=True)
        self.addAsyncCleanup(stop_loops)

    async def open(self, funding_sat):
        """the opening through the real flow; ('opened', chan) or ('refused', the exception)"""
        funding_tx = self.alice.mktx_for_open_channel(
            coins=self.alice.wallet.get_spendable_coins(None), funding_sat=funding_sat,
            node_id=self.bob.node_keypair.pubkey, fee_policy=FeePolicy('feerate:1000'))
        try:
            chan, _tx = await self.p_ab.channel_establishment_flow(
                funding_tx=funding_tx, funding_sat=funding_sat, push_msat=0, public=False,
                temp_channel_id=os.urandom(32))
        except BaseException as e:  # a TimeoutError of the opening is a verdict too
            if isinstance(e, asyncio.CancelledError):
                raise
            return 'refused', e
        return 'opened', chan


class _WarnsFirst(PeerInTests):
    """a node that sends a general warning (the all-zero id, e.g. about gossip) and then accepts the opening as usual"""

    async def on_open_channel(self, payload):
        data = b'gossip: a channel_update we could not use'
        self.send_message('warning', channel_id=bytes(32), data=data, len=len(data))
        return await super().on_open_channel(payload)


class TestRealOpening(_Pair):

    async def test_a_50_000_channel_opens(self):  # K2b (E3)
        self.make_pair()
        kind, got = await asyncio.wait_for(self.open(50_000), 30)
        outcome = (kind, got.get_capacity(), got.config[REMOTE].reserve_sat, got.config[LOCAL].reserve_sat) \
            if kind == 'opened' else (kind, str(got))
        self.assertEqual(('opened', 50_000, 546, 546), outcome)
        self.assertEqual(set(), getattr(self.p_ab, '_openings_awaiting_accept', None))  # E5, success
        # round 1, A2: the node's side — an incoming opening never enters the set (plan v2 D5), so nothing stays there
        self.assertEqual(set(), getattr(self.p_ba, '_openings_awaiting_accept', None))

    async def test_an_all_zero_warning_does_not_end_the_opening(self):  # guard, round 1 A1: plan v2 D5
        # a warning with the all-zero id stays log-only: the opening that follows it completes
        self.make_pair(_WarnsFirst)
        kind, got = await asyncio.wait_for(self.open(200_000), 30)
        self.assertEqual(('opened', 200_000), (kind, got.get_capacity()) if kind == 'opened' else (kind, str(got)))
        self.assertEqual(set(), getattr(self.p_ab, '_openings_awaiting_accept', None))


class _Refuser(PeerInTests):
    """a node that answers open_channel with one scripted message (as LND, CLN, Eclair do on a refusal)"""
    answer = None  # (message type, 'temp' or 'zero', bytes)

    async def on_open_channel(self, payload):
        if self.answer is None:
            return  # silent
        kind, which, data = self.answer
        cid = payload['temporary_channel_id'] if which == 'temp' else bytes(32)
        self.send_message(kind, channel_id=cid, data=data, len=len(data))


class TestRefusal(_Pair):
    FUNDING = 200_000  # above the minimum before and after this track: the refusal path alone is measured

    async def refused_with(self, kind, which, data: bytes):
        _Refuser.answer = (kind, which, data)
        self.addCleanup(setattr, _Refuser, 'answer', None)
        self.make_pair(_Refuser)
        with mock.patch.object(lnpeer, 'LN_P2P_NETWORK_TIMEOUT', 2):  # a hang ends as a timeout (the base's warning)
            verdict, e = await asyncio.wait_for(self.open(self.FUNDING), 30)
        self.assertEqual('refused', verdict)
        self.pending = getattr(self.p_ab, '_openings_awaiting_accept', None)  # asserted after the text (E5)
        return str(e)

    def tearDown(self):
        try:
            if hasattr(self, 'pending'):  # E5: the pending-id set is empty after every end of an opening
                self.assertEqual(set(), self.pending)
        finally:
            super().tearDown()  # always: it releases the suite's test lock

    async def test_lnd_error(self):  # K5: error with the temp id, a text that says the channel is too small
        self.assertEqual(T2 + '\n\n' + REPLY.format(LND_SMALL),
                         await self.refused_with('error', 'temp', LND_SMALL.encode()))

    async def test_lnd_warning(self):  # K5: a warning with the temp id ends the opening the same way
        self.assertEqual(T2 + '\n\n' + REPLY.format(LND_SMALL),
                         await self.refused_with('warning', 'temp', LND_SMALL.encode()))

    async def test_error_with_the_all_zero_id(self):  # K5: BOLT 1 «fail all channels» reaches a pending opening
        self.assertEqual(T2 + '\n\n' + REPLY.format(LND_SMALL),
                         await self.refused_with('error', 'zero', LND_SMALL.encode()))

    async def test_an_unknown_reason(self):  # K5: T1 and the node's own words
        self.assertEqual(T1 + '\n\n' + REPLY.format('internal error 42'),
                         await self.refused_with('error', 'temp', b'internal error 42'))

    async def test_no_text(self):  # K5: T1 alone
        self.assertEqual(T1, await self.refused_with('error', 'temp', b''))

    async def test_dirty_bytes_are_cleaned(self):  # K5, E6 order: tab/newline/CR -> space, keep 0x20-0x7E, collapse
        raw = b'chan size\x08\x08\tof 50000 sat\r\n is below\x00 min chan size \xff\xfe of 100000 sat'
        self.assertEqual(T2 + '\n\n' + REPLY.format('chan size of 50000 sat is below min chan size of 100000 sat'),
                         await self.refused_with('warning', 'temp', raw))

    async def test_a_fee_reason_is_not_a_size_reason(self):  # K5: mentions funding, below, min — and fee
        text = 'funding rejected: feerate 253 is below the min feerate 1000'
        self.assertEqual(T1 + '\n\n' + REPLY.format(text), await self.refused_with('error', 'temp', text.encode()))

    async def test_eclair_below_its_minimum(self):  # K5
        text = 'invalid funding_amount=200000 sat (min=300000 sat max=16777215 sat)'
        self.assertEqual(T2 + '\n\n' + REPLY.format(text), await self.refused_with('error', 'temp', text.encode()))

    async def test_eclair_above_its_maximum(self):  # K5: the same shape, the amount over its max: not «larger»
        text = 'invalid funding_amount=200000 sat (min=20000 sat max=100000 sat)'
        self.assertEqual(T1 + '\n\n' + REPLY.format(text), await self.refused_with('error', 'temp', text.encode()))

    async def test_a_long_cln_text(self):  # K5, E6 + E12: classified on the whole text; BR-493: shown whole, reason too
        text = ('You gave bad parameters: channel capacity with funding 200000sat, reserves 2000sat/2000sat, '
                'max_htlc_value_in_flight_msat is 200000000msat, htlc_minimum_msat is 0msat, max_accepted_htlcs '
                'is 30, to_self_delay is 1008/144, channel capacity is 195000sat, which is below 250000sat')
        self.assertGreater(text.index('which is below'), 200)  # the fixture: the deciding words after character 200
        self.assertEqual(T2 + '\n\n' + REPLY.format(text),
                         await self.refused_with('error', 'temp', text.encode()))

    def test_the_first_200_characters_alone_do_not_classify(self):  # E12 (a cell of the new function)
        text = ('You gave bad parameters: channel capacity with funding 200000sat, reserves 2000sat/2000sat, '
                'max_htlc_value_in_flight_msat is 200000000msat, htlc_minimum_msat is 0msat, max_accepted_htlcs '
                'is 30, to_self_delay is 1008/144, channel capacity is 195000sat, which is below 250000sat')
        self.assertIs(False, lnpeer.peer_wants_larger_channel(text[:200], 200_000))
        self.assertIs(True, lnpeer.peer_wants_larger_channel(text, 200_000))

    async def test_a_silent_node_times_out_and_leaves_no_pending_id(self):  # E5: the timeout end
        _Refuser.answer = None
        self.make_pair(_Refuser)
        with mock.patch.object(lnpeer, 'LN_P2P_NETWORK_TIMEOUT', 1):
            verdict, e = await asyncio.wait_for(self.open(self.FUNDING), 30)
        self.assertEqual(('refused', 'TimeoutError'), (verdict, type(e).__name__))
        self.assertEqual(set(), getattr(self.p_ab, '_openings_awaiting_accept', None))

    async def test_a_warning_about_an_incoming_opening_does_not_end_it(self):  # guard
        self.make_pair()
        temp = os.urandom(32)
        self.p_ab.temp_id_to_id[temp] = None  # as Peer._on_open_channel stores an incoming opening
        self.p_ab.on_warning({'channel_id': temp, 'data': b'whatever'})
        self.assertEqual(0, self.p_ab.ordered_message_queues[temp].qsize())

    async def test_the_error_text_of_other_waits_is_unchanged(self):  # guard: logs and other callers
        self.make_pair()
        cid = os.urandom(32)
        self.p_ab.ordered_message_queues[cid].put_nowait((None, {'error': b'boom'}))
        with self.assertRaises(GracefulDisconnect) as cm:
            await self.p_ab.wait_for_message('funding_signed', cid)
        self.assertEqual("remote peer sent error [DO NOT TRUST THIS MESSAGE]: 'boom'", str(cm.exception))


class TestQtCoins(ElectrumTestCase):

    def test_the_coins_menu_offers_a_channel_from_50_000(self):  # K4
        from electrum.gui.qt.utxo_list import UTXOList
        me = types.SimpleNamespace(
            wallet=types.SimpleNamespace(lnworker=object(), can_have_lightning=lambda: True),
            config=types.SimpleNamespace(LIGHTNING_MAX_FUNDING_SAT=16_777_215))
        coins = lambda total: [types.SimpleNamespace(value_sats=lambda: total)]  # noqa: E731
        self.assertEqual((False, True),
                         (UTXOList.can_open_channel(me, coins(49_999)), UTXOList.can_open_channel(me, coins(50_000))))


class TestJit(ElectrumTestCase):
    """K7 (guard): the just-in-time channel request keeps the PROVIDER's minimum of 200 000 (plan v2 D4)"""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.w = self.create_mock_lnwallet(name='alice')
        lw = self.w
        for name, value in (('can_get_zeroconf_channel', True), ('suggest_rebalance_to_receive', None),
                            ('suggest_swap_to_receive', None), ('num_sats_can_receive', 0),
                            ('receive_requires_jit_channel', True)):
            patcher = mock.patch.object(lw, name, lambda *a, _v=value, **k: _v)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(lw.lnpeermgr, 'num_peers', lambda: 1)
        patcher.start()
        self.addCleanup(patcher.stop)

    def help_for(self, amount_sat):
        key = self.w.wallet.create_request(amount_sat, 'jit', 3600, None)
        return self.w.wallet.get_help_texts_for_receive_request(self.w.wallet.get_request(key))

    def test_the_receive_help(self):
        h = self.help_for(150_000)
        self.assertEqual((True, 'Cannot receive this payment. Request at least 200000 sat to purchase a Lightning '
                                'channel from your service provider.'), (h.ln_is_error, h.ln_help))
        self.assertIs(True, self.help_for(200_000).ln_zeroconf_suggestion)

    def test_the_qml_request_and_the_dialogs_threshold(self):
        from electrum.gui.qml.qerequestdetails import QERequestDetails
        from electrum.gui.qml.qewallet import QEWallet
        qw = QEWallet(self.w.wallet)
        self.addCleanup(qw.unregister_callbacks)
        self.assertEqual(200_000, qw.minChannelFunding.satsInt)
        req = types.SimpleNamespace(get_amount_sat=lambda: 150_000)
        me = types.SimpleNamespace(_wallet=types.SimpleNamespace(wallet=self.w.wallet), _req=req)
        self.assertEqual('', QERequestDetails.bolt11.fget(me))


class TestSuggestion(ElectrumTestCase):
    """K8 (guard): the desktop's «Open a new channel» proposal keeps its floor of 200 000 (plan v2 D6)"""

    async def test_a_45_000_payment(self):  # (async: a wallet of the suite needs the running loop)
        w = self.create_mock_lnwallet(name='alice')
        _coin(w.wallet, 'b2', 1_000_000)
        got = w.suggest_funding_amount(45_000, coins=w.wallet.get_spendable_coins(None))
        self.assertEqual(200_000, got[1])
