"""Platurum, track gossip-default (BR-17): own pathfinding (gossip) by default on Android, trampoline a switch.

Behaviour (the real code; fakes only where noted):
- TestDefault (C1, C2, C3): the default of `use_gossip` per platform (electrum.platform.is_android patched, not
  the environment: ANDROID_DATA would make the QML network object try jnius); an explicit `false` always wins,
  also in a config file from before config versions; the start of the gossip at daemon start and the guard of
  Network.start_gossip (stub `self` objects, the real methods); the Android background job: none for a fresh
  install, scheduled once the terms of use are accepted and a wallet exists (BR-248).
- TestPaymentFailureReason (C6c): the reason a real LNWallet.pay_invoice hands to the `payment_failed` event when
  the path finding raises NoPathFound — the exact text the QML wording of payment errors recognises — and the
  text of ChannelDBNotLoaded as a real unloaded ChannelDB raises it.
- TestNodeLists (C7, C9): the node suggestion and the search by alias (electrum/gui/qml/qepeersuggestion.py) on a
  REAL ChannelDB filled through its own add_* methods (announcements trusted, updates unverified), so the channels
  have capacity_sat None, as from gossip; only the wallet is a stand-in (features, channel peers, backups).
  Expected values are literals computed by hand from the fixture.
- TestTorProxyOf (D-D point 3): whether .onion addresses count, from a real ProxySettings and the tri-state
  Network.is_proxy_tor (stand-in network object).

Linters (they read product sources as text): TestLinters (L1, L2, L3, L4).
"""
import asyncio
import base64
import hashlib
import os
import random
import re
import types
from unittest import mock

from electrum import util
from electrum.channel_db import ChannelDB, ChannelDBNotLoaded, NodeInfo
from electrum import constants
from electrum.daemon import Daemon
from electrum.gossip_catch_up import BackgroundCatchUpManager
from electrum.lnutil import LnFeatures, NoPathFound, ShortChannelID
from electrum.network import Network, ProxySettings
from electrum.simple_config import SimpleConfig

from . import ElectrumTestCase
from . import lnhelpers

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        return f.read()


class TestDefault(ElectrumTestCase):

    def _config(self, user_config: dict = None, *, write_file: str = None) -> SimpleConfig:
        if write_file is not None:
            os.makedirs(self.electrum_path, exist_ok=True)
            with open(os.path.join(self.electrum_path, 'config'), 'w', encoding='utf-8') as f:
                f.write(write_file)
        config = SimpleConfig({'electrum_path': self.electrum_path})
        for k, v in (user_config or {}).items():
            config.set_key(k, v, save=True)
        return config

    def test_android_without_the_key_uses_gossip(self):  # C1a
        with mock.patch('electrum.platform.is_android', return_value=True):
            self.assertIs(True, self._config().LIGHTNING_USE_GOSSIP)

    def test_desktop_default_own_pathfinding(self):  # C1e, BR-40: the desktop too (was upstream's trampoline)
        with mock.patch('electrum.platform.is_android', return_value=False):
            self.assertIs(True, self._config().LIGHTNING_USE_GOSSIP)

    def test_explicit_false_wins_on_android(self):  # C1b
        with mock.patch('electrum.platform.is_android', return_value=True):
            self.assertIs(False, self._config({'use_gossip': False}).LIGHTNING_USE_GOSSIP)

    def test_explicit_false_in_an_old_config_file_wins(self):  # C1c: no config_version, upgraded on open
        with mock.patch('electrum.platform.is_android', return_value=True):
            config = self._config(write_file='{"use_gossip": false}')
            self.assertIs(False, config.LIGHTNING_USE_GOSSIP)

    def test_explicit_true_on_desktop(self):
        with mock.patch('electrum.platform.is_android', return_value=False):
            self.assertIs(True, self._config({'use_gossip': True}).LIGHTNING_USE_GOSSIP)

    def test_daemon_starts_the_gossip_of_a_fresh_install(self):  # C2a, BR-40: the desktop daemon too
        for is_android, user_config, expected_calls in (
                (True, {}, 1), (True, {'use_gossip': False}, 0), (False, {}, 1), (False, {'use_gossip': False}, 0)):
            with self.subTest(is_android=is_android, user_config=user_config):
                with mock.patch('electrum.platform.is_android', return_value=is_android):
                    stub = types.SimpleNamespace(
                        config=self._config(user_config), network=mock.Mock(), fx=mock.Mock(),
                        logger=mock.Mock())
                    Daemon.start_network(stub)
                    self.assertEqual(expected_calls, stub.network.start_gossip.call_count)
                os.remove(os.path.join(self.electrum_path, 'config')) if os.path.exists(
                    os.path.join(self.electrum_path, 'config')) else None

    def test_start_gossip_guard_keeps_an_explicit_false(self):  # C2b
        with mock.patch('electrum.platform.is_android', return_value=True):
            stub = types.SimpleNamespace(config=self._config({'use_gossip': False}), lngossip=None,
                                         channel_db=None)
            with mock.patch('electrum.channel_db.ChannelDB', side_effect=AssertionError('db created')):
                Network.start_gossip(stub)
            self.assertIsNone(stub.channel_db)
            self.assertIsNone(stub.lngossip)

    def test_background_job_scheduled_once_the_terms_are_accepted_and_a_wallet_exists(self):  # C3
        """BR-248: a fresh install has accepted nothing, so its first start schedules nothing (it cancels); once the terms
        of use (version 1) are accepted and a wallet exists, the next start schedules the job, the map being on"""
        with mock.patch('electrum.platform.is_android', return_value=True):
            job_service = mock.Mock()
            config = self._config()
            manager = BackgroundCatchUpManager(config, job_service=job_service, context=object())
            manager.LOCK_TIMEOUT = 0.3
            manager.on_app_start()
            self.addCleanup(manager.lock.release)
            self.assertEqual(0, job_service.schedule.call_count)
            self.assertEqual(1, job_service.cancel.call_count)
            config.TERMS_OF_USE_ACCEPTED = 1
            os.makedirs(os.path.join(config.path, 'wallets'))
            with open(os.path.join(config.path, 'wallets', 'default_wallet'), 'wb') as f:
                f.write(b'a wallet')
            manager.update_schedule()   # what the next start does after its lock
            self.assertEqual(1, job_service.schedule.call_count)
            self.assertEqual(1, job_service.cancel.call_count)


class TestPaymentFailureReason(ElectrumTestCase):

    async def test_pay_invoice_reports_no_path_found_as_the_core_words_it(self):  # C6c
        alice = self.create_mock_lnwallet(name='alice')
        bob = self.create_mock_lnwallet(name='bob')
        _lnaddr, invoice = lnhelpers.prepare_invoice(bob)
        reasons = []
        got = asyncio.Event()

        def on_failed(wallet, key, reason):
            reasons.append(reason)
            got.set()
        util.register_callback(on_failed, ['payment_failed'])
        self.addCleanup(util.unregister_callback, on_failed)
        with mock.patch.object(alice, 'pay_to_node', side_effect=NoPathFound('Cannot distribute payment over channels.')):
            success, _log = await alice.pay_invoice(invoice)  # nothing escapes: caught at pay_invoice
        await asyncio.wait_for(got.wait(), 5)
        self.assertFalse(success)
        self.assertEqual(['No path found'], reasons)

    async def test_channel_db_not_loaded_text(self):
        class fake_network:
            config = SimpleConfig({'electrum_path': self.electrum_path})
            asyncio_loop = util.get_asyncio_loop()
            trigger_callback = lambda *args: None
            register_callback = lambda *args: None
            interface = None
        cdb = ChannelDB(fake_network())
        try:
            with self.assertRaises(ChannelDBNotLoaded) as ctx:
                cdb.get_channels_for_node(b'\x02' * 33)
            self.assertEqual('channelDB data not loaded yet!', str(ctx.exception))
        finally:
            cdb.stop()
            await cdb.stopped_event.wait()


# ---------------------------------------------------------------- a synthetic graph on a real ChannelDB

HEIGHT = 800_000
ONION = base64.b32encode(bytes(range(35))).decode('ascii').lower() + '.onion'


def nid(i: int) -> bytes:
    return b'\x02' + hashlib.sha256(b'node %d' % i).digest()  # distinct prefixes, as real node ids


def leaf(i: int, j: int) -> bytes:
    return b'\x03' + (i * 1000 + j).to_bytes(32, 'big')


def node_features(extra: LnFeatures = None) -> bytes:
    lnf = LnFeatures(0) | LnFeatures.VAR_ONION_OPT
    if extra:
        lnf |= extra
    return lnf.to_bytes(8, 'big')


class GraphBuilder:
    """Fills a real ChannelDB through its own add_* methods."""

    def __init__(self, cdb: ChannelDB):
        self.cdb = cdb
        self.scid_seq = 0

    def channel(self, a: bytes, b: bytes, *, block_height: int) -> ShortChannelID:
        self.scid_seq += 1
        scid = ShortChannelID.from_components(block_height, self.scid_seq, 0)
        n1, n2 = sorted([a, b])
        self.cdb.add_channel_announcements({
            'node_id_1': n1, 'node_id_2': n2, 'bitcoin_key_1': n1, 'bitcoin_key_2': n2,
            'short_channel_id': scid, 'chain_hash': constants.net.rev_genesis_bytes(),
            'len': 0, 'features': b''}, trusted=True)
        return scid

    def update(self, scid: ShortChannelID, start: bytes, other: bytes, *, htlc_max_msat, fee_base=1000, ppm=100):
        direction = 0 if start == min(start, other) else 1
        payload = {
            'short_channel_id': scid, 'message_flags': b'\x01', 'channel_flags': bytes([direction]),
            'cltv_expiry_delta': 40, 'htlc_minimum_msat': 1000, 'fee_base_msat': fee_base,
            'fee_proportional_millionths': ppm, 'chain_hash': constants.net.rev_genesis_bytes(),
            'timestamp': int(util.now()) - 60}
        if htlc_max_msat is not None:
            payload['htlc_maximum_msat'] = htlc_max_msat
        self.cdb.add_channel_update(payload, verify=False)

    def announce(self, node_id: bytes, alias: str, *, addresses=(('5.9.0.1', 9735),), features: bytes = None):
        field = b''.join(NodeInfo.to_addresses_field(h, p) for h, p in addresses)
        self.cdb.add_node_announcements({
            'node_id': node_id, 'alias': alias.encode('utf-8'), 'addresses': field,
            'features': features if features is not None else node_features(), 'timestamp': 1})

    def big_node(self, i: int, alias: str, *, per_channel_msat: int, n_channels: int = 15, age: int = 12_000,
                 ppm: int = 100, **announce):
        """A node with n_channels to leaves, its own direction only: rater total = capacity = n * per_channel."""
        for j in range(n_channels):
            other = leaf(i, j)
            scid = self.channel(nid(i), other, block_height=HEIGHT - age + j)
            self.update(scid, nid(i), other, htlc_max_msat=per_channel_msat, ppm=ppm)
        self.announce(nid(i), alias, **announce)


class FakeWallet:
    """the LNWallet as the node lists use it"""

    def __init__(self, *, channel_peers=(), backups=()):
        self.features = LnFeatures(0) | LnFeatures.VAR_ONION_OPT
        self._channel_peers = list(channel_peers)
        self._backups = set(backups)

    def channel_peers(self):
        return list(self._channel_peers)

    def has_conflicting_backup_with(self, node_id):
        return node_id in self._backups


class TestNodeLists(ElectrumTestCase):
    """C7 / C9: the owner's rules for "Suggest a node" and the search, on a real ChannelDB."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        config = SimpleConfig({'electrum_path': self.electrum_path})

        class fake_network:
            asyncio_loop = util.get_asyncio_loop()
            trigger_callback = lambda *args: None
            register_callback = lambda *args: None
            interface = None
            proxy = None
            is_proxy_tor = None
        fake_network.config = config
        self.network = fake_network()
        self.network.get_local_height = lambda: HEIGHT
        self.cdb = ChannelDB(self.network)
        self.cdb.data_loaded.set()
        self.network.channel_db = self.cdb
        self.g = GraphBuilder(self.cdb)

    async def asyncTearDown(self):
        self.cdb.stop()  # N3: its sql thread must not outlive the test
        await self.cdb.stopped_event.wait()
        await super().asyncTearDown()

    def _suggestion_graph(self):
        """40 nodes pass (ids 1..40, per-channel 2_000_000_000 + i msat: capacity grows with i), one fails each
        condition (ids 101..109). Capacity of node i = 15 * (2_000_000_000 + i)."""
        for i in range(1, 41):
            self.g.big_node(i, f'pass-{i:02d}', per_channel_msat=2_000_000_000 + i)
        big = 9_000_000_000  # larger than all passing ones: each would be on top if it were not excluded
        self.g.big_node(101, 'few-channels', per_channel_msat=big, n_channels=14)
        self.g.big_node(102, 'small-channels', per_channel_msat=999_999_999)  # mean capacity below 1e9 msat
        self.g.big_node(103, 'young', per_channel_msat=big, age=8_000)  # node age below two months of blocks
        self.g.big_node(104, 'expensive', per_channel_msat=big, ppm=2_000)  # mean fee rate above 0.0015
        self.g.big_node(105, 'incompatible', per_channel_msat=big,
                        features=node_features(LnFeatures.OPTION_STATIC_REMOTEKEY_REQ))
        self.g.big_node(106, 'channel-peer', per_channel_msat=big)
        self.g.big_node(107, 'backup-elsewhere', per_channel_msat=big)
        self.g.big_node(108, 'no-address', per_channel_msat=big, addresses=())
        self.g.big_node(109, 'onion-only', per_channel_msat=big, addresses=((ONION, 9735),))
        return FakeWallet(channel_peers=[nid(106)], backups=[nid(107)])

    async def test_fixture_has_no_on_chain_capacity(self):
        self._suggestion_graph()
        infos = [self.cdb.get_channel_info(scid) for scid in self.cdb.get_channel_ids()]
        self.assertEqual(15 * 49 - 1, len(infos))
        self.assertEqual({None}, {info.capacity_sat for info in infos})

    async def test_capacity_is_the_larger_direction_summed(self):
        from electrum.gui.qml.qepeersuggestion import node_capacity
        a, b, c = nid(1), nid(2), nid(3)
        s1 = self.g.channel(a, b, block_height=HEIGHT - 10_000)
        self.g.update(s1, a, b, htlc_max_msat=5_000)
        self.g.update(s1, b, a, htlc_max_msat=7_000)
        s2 = self.g.channel(a, c, block_height=HEIGHT - 10_000)
        self.g.update(s2, a, c, htlc_max_msat=3_000)  # one direction only
        self.g.channel(b, c, block_height=HEIGHT - 10_000)  # no update: adds nothing
        s4 = self.g.channel(b, c, block_height=HEIGHT - 9_000)
        self.g.update(s4, c, b, htlc_max_msat=None)  # an update without a maximum adds nothing
        capacity, channels = node_capacity(self.cdb)
        self.assertEqual({a: 10_000, b: 7_000, c: 3_000}, capacity)
        self.assertEqual({a: 2, b: 1, c: 1}, channels)

    async def test_top_candidates_are_the_30_largest_that_pass(self):  # C7
        from electrum.gui.qml.qepeersuggestion import top_candidates
        wallet = self._suggestion_graph()
        got = top_candidates(wallet, self.network, tor_proxy=False)
        self.assertEqual([nid(i) for i in range(40, 10, -1)], [c.node_id for c in got])
        self.assertEqual(15 * (2_000_000_000 + 40), got[0].capacity_msat)
        self.assertEqual(15, got[0].num_channels)
        self.assertEqual('pass-40', got[0].alias)
        self.assertEqual(nid(40).hex() + '@5.9.0.1:9735', got[0].connect_str)

    async def test_onion_only_counts_with_a_tor_proxy(self):  # C7
        from electrum.gui.qml.qepeersuggestion import top_candidates
        wallet = self._suggestion_graph()
        got = top_candidates(wallet, self.network, tor_proxy=True)
        self.assertEqual([nid(109)] + [nid(i) for i in range(40, 11, -1)], [c.node_id for c in got])
        self.assertEqual(f'{nid(109).hex()}@{ONION}:9735', got[0].connect_str)

    async def test_pick_takes_one_of_them_and_honours_exclude(self):  # C7
        from electrum.gui.qml.qepeersuggestion import pick, top_candidates
        wallet = self._suggestion_graph()
        got = top_candidates(wallet, self.network, tor_proxy=False)
        rng = random.Random(7)
        picks = {pick(got, rng).node_id for _ in range(200)}
        self.assertEqual(30, len(picks))  # spread over all 30, never another node
        self.assertTrue(picks <= {nid(i) for i in range(11, 41)})
        one = got[:1]
        self.assertEqual(nid(40), pick(one, rng, exclude=nid(40)).node_id)  # the only one stays
        two = got[:2]
        for _ in range(20):
            self.assertEqual(nid(39), pick(two, rng, exclude=nid(40)).node_id)
        self.assertIsNone(pick([], rng))

    async def test_not_loaded_db_is_refused(self):  # C7/C9: the worker checks data_loaded first
        from electrum.gui.qml.qepeersuggestion import top_candidates, build_alias_index, MapNotLoaded
        self.cdb.data_loaded.clear()
        with self.assertRaises(MapNotLoaded):
            top_candidates(FakeWallet(), self.network, tor_proxy=False)
        with self.assertRaises(MapNotLoaded):
            build_alias_index(FakeWallet(), self.network, tor_proxy=False)
        self.network.channel_db = None  # trampoline: no db at all
        with self.assertRaises(MapNotLoaded):
            build_alias_index(FakeWallet(), self.network, tor_proxy=False)

    # --- search (C9)

    def _search_graph(self):
        g = self.g
        g.big_node(1, 'ACINQ', per_channel_msat=60_000_000_000)            # capacity 900_000_000_000
        g.big_node(2, 'acinq-fake', per_channel_msat=1_000_000, n_channels=5, addresses=((ONION, 9735),))
        g.big_node(3, 'ACINQ', per_channel_msat=1_000_000, n_channels=3)     # same alias, another node
        g.big_node(4, 'Kraken', per_channel_msat=50_000_000_000)           # 750_000_000_000
        g.big_node(5, 'acinq-old', per_channel_msat=2_000_000_000, n_channels=2,
                   features=node_features(LnFeatures.OPTION_STATIC_REMOTEKEY_REQ))
        g.big_node(6, 'AcInQ shop', per_channel_msat=2_000_000_000, n_channels=2, addresses=())
        g.big_node(7, 'acinq peer', per_channel_msat=1_000_000, n_channels=2)
        g.big_node(8, 'acinq elsewhere', per_channel_msat=1_000_000, n_channels=1)
        for k in range(15):  # 'node-acq-NN': node 20+k, 1 channel each, capacity (k + 1) * 1_000_000
            g.big_node(20 + k, f'node-acq-{k:02d}', per_channel_msat=(k + 1) * 1_000_000, n_channels=1)
        g.big_node(40, '<b>x</b>', per_channel_msat=1_000_000, n_channels=1)
        return FakeWallet(channel_peers=[nid(7)], backups=[nid(8)])

    async def test_search_by_alias(self):
        from electrum.gui.qml.qepeersuggestion import build_alias_index, search
        wallet = self._search_graph()
        index = build_alias_index(wallet, self.network, tor_proxy=False)
        got = search(index, 'acinq')
        self.assertEqual([nid(1), nid(3), nid(7), nid(8)], [e.node_id for e in got])
        self.assertEqual(['ACINQ', 'ACINQ'], [e.alias for e in got[:2]])
        self.assertEqual(15 * 60_000_000_000, got[0].capacity_msat)
        self.assertEqual(3 * 1_000_000, got[1].capacity_msat)
        self.assertNotEqual(got[0].node_id.hex()[:16], got[1].node_id.hex()[:16])
        # a channel peer and a node with a channel on another device: shown, marked (the core allows both)
        self.assertEqual((True, False), (got[2].channel_open, got[2].other_device))
        self.assertEqual((False, True), (got[3].channel_open, got[3].other_device))
        self.assertEqual((False, False), (got[0].channel_open, got[0].other_device))
        self.assertEqual([e.node_id for e in got], [e.node_id for e in search(index, 'ACI')])
        self.assertEqual([e.node_id for e in got], [e.node_id for e in search(index, '  aCi ')])
        self.assertEqual([nid(4)], [e.node_id for e in search(index, 'kra')])
        self.assertEqual([], search(index, ''))
        self.assertEqual([], search(index, '   '))

    async def test_search_with_tor_proxy_finds_the_onion_node(self):
        from electrum.gui.qml.qepeersuggestion import build_alias_index, search
        wallet = self._search_graph()
        index = build_alias_index(wallet, self.network, tor_proxy=True)
        # acinq-fake: 5 * 1_000_000 lies between ACINQ (900e9) and the other ACINQ (3e6)
        self.assertEqual([nid(1), nid(2), nid(3), nid(7), nid(8)], [e.node_id for e in search(index, 'acinq')])

    async def test_search_limit_and_order(self):
        from electrum.gui.qml.qepeersuggestion import build_alias_index, search
        wallet = self._search_graph()
        index = build_alias_index(wallet, self.network, tor_proxy=False)
        got = search(index, 'node-acq')
        self.assertEqual([nid(20 + k) for k in range(14, 4, -1)], [e.node_id for e in got])
        self.assertEqual(10, len(got))

    async def test_search_ignores_the_rater_filters(self):
        from electrum.gui.qml.qepeersuggestion import build_alias_index, search, top_candidates
        wallet = self._search_graph()
        index = build_alias_index(wallet, self.network, tor_proxy=False)
        self.assertEqual([nid(4)], [e.node_id for e in search(index, 'kraken')])
        # Kraken (15 channels, 12000 blocks old) passes the rater; the 1-channel nodes do not, and are still found
        self.assertEqual([nid(25)], [e.node_id for e in search(index, 'node-acq-05')])
        suggested = {c.node_id for c in top_candidates(wallet, self.network, tor_proxy=False)}
        self.assertEqual({nid(1), nid(4)}, suggested)

    async def test_alias_arrives_verbatim(self):  # F5: shown as plain text by the dialog
        from electrum.gui.qml.qepeersuggestion import build_alias_index, search
        wallet = self._search_graph()
        index = build_alias_index(wallet, self.network, tor_proxy=False)
        self.assertEqual(['<b>x</b>'], [e.alias for e in search(index, '<b>')])

    async def test_a_node_whose_addresses_cannot_be_read_is_skipped(self):  # F4
        from electrum.gui.qml.qepeersuggestion import build_alias_index, search
        wallet = self._search_graph()
        real = self.cdb.get_node_addresses

        def flaky(node_id):
            if node_id == nid(4):
                raise RuntimeError('dictionary changed size during iteration')
            return real(node_id)
        with mock.patch.object(self.cdb, 'get_node_addresses', side_effect=flaky):
            index = build_alias_index(wallet, self.network, tor_proxy=False)
        self.assertEqual([], search(index, 'kraken'))
        self.assertEqual([nid(1), nid(3), nid(7), nid(8)], [e.node_id for e in search(index, 'acinq')])


class TestTorProxyOf(ElectrumTestCase):
    """D-D point 3: a .onion address counts only when a Tor proxy is configured in the app's settings, told from
    the app's REAL proxy settings object (Network.proxy, a ProxySettings) and Network.is_proxy_tor (tri-state:
    None while the proxy has not been probed yet). Not probed yet counts as no Tor: the core itself refuses onion
    peers unless is_proxy_tor is true (LNWorker / LNGossip), so an onion node offered then could not be reached;
    and in doubt, today's behaviour (D-B). (From the review of round 1.)"""

    @staticmethod
    def _network(enabled, is_proxy_tor):
        proxy = ProxySettings()
        proxy.enabled = enabled
        return types.SimpleNamespace(proxy=proxy, is_proxy_tor=is_proxy_tor)

    def test_onion_only_with_a_tor_proxy(self):
        from electrum.gui.qml.qepeersuggestion import tor_proxy_of
        self.assertIs(False, tor_proxy_of(self._network(False, None)), 'no proxy')
        self.assertIs(False, tor_proxy_of(self._network(False, True)), 'Tor detected, but the proxy is off')
        self.assertIs(False, tor_proxy_of(self._network(True, False)), 'a proxy that is not Tor')
        self.assertIs(False, tor_proxy_of(self._network(True, None)), 'a proxy not probed yet')
        self.assertIs(True, tor_proxy_of(self._network(True, True)), 'a Tor proxy')
        self.assertIs(False, tor_proxy_of(types.SimpleNamespace(proxy=None, is_proxy_tor=True)), 'no proxy object')


# ---------------------------------------------------------------- linters

M3 = 'electrum/gui/qml/components_m3/'


class TestLinters(ElectrumTestCase):
    """Linters: they read product sources as text (L1, L2, L3, L4)."""

    def test_no_raw_reader_of_use_gossip(self):  # L1 (linter)
        hits = []
        for base, _dirs, files in os.walk(os.path.join(ROOT, 'electrum')):
            for f in files:
                if not f.endswith(('.py', '.qml')):
                    continue
                path = os.path.join(base, f)
                rel = os.path.relpath(path, ROOT)
                if rel.startswith(('electrum/gui/qt/', 'electrum/gui/qml/components/')):
                    continue  # desktop and the classic QML (not packaged)
                if "'use_gossip'" in open(path, encoding='utf-8').read():
                    hits.append(rel)
        self.assertEqual(['electrum/simple_config.py'], hits)

    def test_no_more_not_recommended_on_mobile(self):  # L2 (linter)
        self.assertNotIn('not recommended on mobile', _read(M3 + 'SettingsTab.qml'))

    def test_bindings(self):  # L3 (linter): the QML only binds what the Python decides
        home = _read(M3 + 'HomeTab.qml')
        self.assertIn('readonly property int _gossipProgress: Network.gossipSyncProgress', home)
        self.assertIn("(root._gossipProgress >= 0 ? ' ' + root._gossipProgress + '%' : '')", home)
        net = _read(M3 + 'NetworkPage.qml')
        self.assertIn("(Network.gossipSyncProgress >= 0\n", net)
        self.assertIn("'network map %1%').arg(Network.gossipSyncProgress)", net)
        dlg = _read(M3 + 'OpenChannelDialog.qml')
        self.assertIn('visible: Config.useGossip && Network.gossipMapLoading', dlg)
        self.assertIn('text: Network.gossipMapNotice + ', dlg)
        self.assertIn('visible: Config.useGossip && !Network.gossipMapLoading', dlg)  # suggestion + search
        # track node-address (BR-373): one suggestion button
        self.assertEqual(1, dlg.count('enabled: !Network.gossipMapLoading && !channelopener.suggesting'))
        # track node-search (BR-53): the search runs on the shown text, a word the keyboard still composes included
        self.assertIn('onTriggered: channelopener.searchText = searchField.displayText', dlg)
        self.assertIn('interval: 300', dlg)
        self.assertIn('onConnectStrChanged: {\n            if (Config.useGossip && nodeUri.text !== channelopener.connectStr)\n'
                      '                nodeUri.text = channelopener.connectStr', dlg)
        inv = _read(M3 + 'InvoicePage.qml')
        self.assertIn("visible: root._isLightning && !root._paid && Network.gossipMapNotice !== ''", inv)
        self.assertIn('text: Network.gossipMapNotice', inv)

    def test_aliases_only_in_plain_text_controls(self):  # L3 (linter), N1
        """Rule (N1): in OpenChannelDialog.qml every DISPLAYING binding (`text:`, `headline:`, `supporting:`) whose
        expression reads a node's alias (`.alias` of channelopener.suggestion or of a search result `modelData`) or
        the helper _nodeDetails() sits directly in an M3Text or an M3ListItem (whose headline/supporting are M3Text,
        PlainText) — the enclosing element found by walking back to the first unmatched `{`; and no M3InfoText (rich
        text) reads anything of channelopener's suggestion or search, or a search result. Track channel-window (edit
        E6): the line under Connect names the node too, so no M3InfoText reads channelopener.connect*, and the one
        displaying binding of channelopener.connectResult / connectError sits directly in an M3Text. Track sats-rows
        (fix round 1): M3ListItem's styled supporting text is switched by supportingTextFormat alone, and the channel
        list row (M3ChannelDelegate) shows the node alias in an M3Text with no textFormat, no styled or rich text."""
        dlg = _read(M3 + 'OpenChannelDialog.qml')
        self.assertIn('textFormat: Text.PlainText', _read(M3 + 'controls/M3Text.qml'))
        item = _read(M3 + 'controls/M3ListItem.qml')
        # track light-batch (BR-60): the textFormats of the file are the invisible measuring probes', plain text (the
        # headline's; track max-and-history, fix round 1: the supporting text's); the shown texts (M3Text, PlainText)
        # set none; track sats-rows (BR-111): besides them only the shown supporting text's, bound to
        # supportingTextFormat whose default is Text.PlainText — a row that sets nothing (as every row of this dialog,
        # checked below) shows plain text
        rest = item
        for probe_id in ('headlineProbe', 'supportingProbe'):
            probe = re.search(r'\n    Text \{\n        id: ' + probe_id + r'\n.*?\n    \}\n', item, re.S)
            self.assertIsNotNone(probe)
            self.assertIn('visible: false', probe.group(0))
            self.assertIn('textFormat: Text.PlainText', probe.group(0))
            rest = rest.replace(probe.group(0), '\n')
        self.assertEqual(3, item.count('textFormat'))
        self.assertEqual(['textFormat: root._supportingStyled ? Text.StyledText : Text.PlainText'],
                         re.findall(r'textFormat:[^\n]*', rest))
        self.assertIn('property int supportingTextFormat: Text.PlainText', item)
        # sats-rows fix round 1 (review B, I-4): the styled switch follows supportingTextFormat alone — never guessed
        # from the text (a row whose supporting text holds '<' stays plain); the whole binding, continuation lines too
        styled = re.search(r'\n    readonly property bool _supportingStyled:(.*?)\n(?=    \S)', item, re.S)
        self.assertIsNotNone(styled)
        self.assertEqual('supportingTextFormat === Text.StyledText', styled.group(1).strip())
        self.assertNotIn('supportingTextFormat', dlg)
        self.assertNotIn('StyledText', dlg)
        self.assertEqual(2, item.count('M3Text {'))
        lines = dlg.split('\n')
        shown = [n for n, line in enumerate(lines)
                 if re.match(r'\s*(text|headline|supporting):', line) and re.search(r'\.alias\b|_nodeDetails\(', line)]
        # the chosen node (headline, supporting) and a search result (headline, supporting)
        self.assertEqual(4, len(shown))
        for n in shown:
            balance, element = 0, None
            for m in range(n - 1, -1, -1):
                balance += lines[m].count('}') - lines[m].count('{')
                if balance < 0:
                    element = re.match(r'\s*(?:delegate:\s*)?(\w+)', lines[m]).group(1)
                    break
            with self.subTest(line=lines[n].strip()):
                self.assertIn(element, ('M3Text', 'M3ListItem'))
        # sats-rows fix round 1 (review B, 5b): the channel list row names the node too — its alias sits directly in
        # an M3Text (PlainText, asserted above) that sets no textFormat, and the file has no styled or rich text
        chan = _read(M3 + 'controls/M3ChannelDelegate.qml')
        self.assertNotIn('StyledText', chan)
        self.assertNotIn('RichText', chan)
        chan_lines = chan.split('\n')
        alias = [n for n, line in enumerate(chan_lines)
                 if re.match(r'\s*(text|headline|supporting):', line) and re.search(r'\bnode_alias\b', line)]
        self.assertEqual(1, len(alias))
        balance, opening = 0, None
        for m in range(alias[0] - 1, -1, -1):
            balance += chan_lines[m].count('}') - chan_lines[m].count('{')
            if balance < 0:
                opening = m
                break
        self.assertIsNotNone(opening)
        self.assertEqual('M3Text', re.match(r'\s*(\w+)', chan_lines[opening]).group(1))
        indent = re.match(r'\s*', chan_lines[opening]).group(0)
        close = next(m for m in range(opening + 1, len(chan_lines)) if chan_lines[m] == indent + '}')
        self.assertNotIn('textFormat', '\n'.join(chan_lines[opening:close + 1]))
        # a block ends at the closing brace with the indentation of its opening line (phone-fixes plan v3 §3: the
        # funding note sits at the outer level of the dialog, not inside the scrolled content)
        blocks = [m.group(0) for m in re.finditer(r'^( *)M3InfoText \{.*?\n\1\}', dlg, re.M | re.S)]
        # two recoverability warnings, the map notice, the opener's warning, + the funding note above the bar
        self.assertEqual(5, len(blocks))
        # track node-address (BR-372): the dialog's note is the opener's, by the rule of its button
        self.assertEqual(1, sum('channelopener.fundingNote' in block for block in blocks))
        for block in blocks:
            # one whole element per block (phone-fixes plan v3, check edit E1)
            self.assertEqual(block.count('{'), block.count('}'), block)
            self.assertEqual(1, len(re.findall(r'^\s*[A-Z]\w* \{', block, re.M)), block)
            self.assertNotIn('channelopener.suggestion', block)
            self.assertNotIn('channelopener.search', block)
            self.assertNotIn('modelData', block)
            # track channel-window (edit E6, brief item 2): the Connect line names the node (its alias)
            self.assertNotIn('channelopener.connect', block)
        # the Connect line (BR-39): every displaying binding reading it sits directly in an M3Text
        connect = [n for n, line in enumerate(lines)
                   if re.match(r'\s*(text|headline|supporting):', line)
                   and re.search(r'channelopener\.connect(Result|Error)\b', line)]
        self.assertEqual(1, len(connect))
        for n in connect:
            balance, element = 0, None
            for m in range(n - 1, -1, -1):
                balance += lines[m].count('}') - lines[m].count('{')
                if balance < 0:
                    element = re.match(r'\s*(\w+)', lines[m]).group(1)
                    break
            self.assertEqual('M3Text', element, lines[n].strip())

    def test_chosen_node_row_promises_no_tap(self):  # L4 (linter), review of round 1
        """The row that shows the chosen node is an M3ListItem (an ItemDelegate) with no action: like InvoicePage's
        InfoItem it has no pressed or hover state and takes no keyboard focus, and keeps its look (not disabled)."""
        dlg = _read(M3 + 'OpenChannelDialog.qml')
        start = dlg.index('// the chosen node (from a suggestion or the search)')
        row = dlg[dlg.index('M3ListItem {', start):dlg.index('M3TextField {', start)]
        self.assertIn('headline: channelopener.suggestion.alias', row)
        for prop in ('hoverEnabled: false', 'down: false', 'focusPolicy: Qt.NoFocus'):
            self.assertIn(prop, row)
        self.assertIsNone(re.search(r'^\s*enabled:', row, re.M))  # not dimmed
