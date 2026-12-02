"""Platurum, track node-address (light lane): BR-370, BR-371, BR-372, BR-373 — the open-channel window after the owner's
first channels from 1.0.1.

Behaviour (real objects; the expected values are literals from the brief or computed by hand, never read from the code
under test):
- TestLatestAnnouncement (BR-370): a REAL ChannelDB filled through its own add_* methods; node announcements are real
  BOLT-7 bytes (lnmsg.encode_msg, signatures not checked: add_node_announcements trusts them, as after the peer's
  check), decoded and handed over with their raw as lnpeer hands them. «Suggest a node» (top_candidates) and the
  search (build_alias_index + search) give the address of the node's LATEST announcement, not the first one that came;
  an address this phone connected to still wins; one announcement as before; a latest announcement with only an onion
  address: not offered without a Tor proxy, the onion with one; the map read back from its database after a restart.
  announced_addresses() reads IPv4, IPv6, onion v3 and a DNS name as the core's own full decode does.
- TestSkippedNodesStore (BR-371): the record in the app's config — a week (the clock injected), restart, size cap,
  expired records dropped, a success clears, foreign values ignored; pick() leaves recorded nodes out, gives the one
  with the oldest failure when every candidate is recorded; fix round 1 (R1): two writers at once (the open thread
  and the Qt thread) lose no record and bring no cleared one back — the worst interleaving forced, not left to chance.
- TestSkippedNodesInTheWindow (BR-371): the real QEChannelOpener (the stand-in wallet of test_qml_channel_window): a
  failed opening or connect records the node, «Suggest a node» then never gives it for a week and gives it again
  after, a successful connect clears it, and (fix round 1, R2) so does a successful opening; a pasted node and a
  search result are not affected.
- TestFundsRule (BR-372): a wallet restored from a seed, its real LNWallet, QEWallet and QEChannelOpener (the fixture
  of test_qml_max_channel); coins of made-up incoming transactions, unconfirmed unless mined. With «Spend
  unconfirmed» on, unconfirmed change opens a channel: canFund, no note, Max and the real finalizer valid; with it
  off: Max counts the confirmed coins only, canFund false and the note says why; no coins: BR-30's note; the edge at
  the on-chain reserve (its value is the cell's literal); the notification a QML binding sees. Fix round 1 (item 1):
  the note of the Channels tab and the Balance page (QEWallet.channelFundingNote) says what the window says, and
  follows the setting «Spend unconfirmed» at once.
- TestOneSuggestButton (BR-373): the window's real content column (cut out of OpenChannelDialog.qml as text: linter)
  with a stand-in opener in a real QML engine (offscreen, subprocess): one button «Suggest a node» without a node
  shown, «Suggest another node» with one, each calling its slot; and the real opener's suggestAnother never repeats
  the node shown.
- TestTheSuggestLabelIsWhole (fix round 1, N1): the same column in the translated scene of test_qml_light_batch_layouts:
  at a large text size the button's label in Russian, German and Tamil takes more lines, never ends with "…".

Linters (they read product sources as text): TestOneSuggestButton, TestTheSuggestLabelIsWhole (scenes built from the
dialog's text).
"""
import base64
import ipaddress
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

from aiorpcx import NetAddress
from PyQt6.QtCore import QCoreApplication, QUrl
from PyQt6.QtQml import QQmlComponent, QQmlEngine

from electrum import util
from electrum.channel_db import ChannelDB, NodeInfo
from electrum.lnmsg import encode_msg, decode_msg
from electrum.lntransport import LNPeerAddr
from electrum.simple_config import SimpleConfig
from electrum.gui.qml import qepeersuggestion
from electrum.gui.qml.qepeersuggestion import (NodeEntry, announced_addresses, build_alias_index, failed_nodes,
                                               pick, record_failure, clear_failure, search, top_candidates,
                                               _address_of)
from electrum.gui.qml.qetypes import QEAmount

from .. import ElectrumTestCase
from .qt_util import delete_qobject
from ..test_gossip_default import GraphBuilder, FakeWallet, nid, node_features, HEIGHT, ONION
from .test_qml_channel_window import (_OpenerCase, _FakeFinalizer, _FakeTx, FakePeerMgr, MOD as OPENER_MOD,
                                      PK, TARGET, OTHER)
from .test_qml_max_channel import _MaxCase
from . import test_qml_open_channel_width as ocw
from . import test_qml_light_batch_layouts as layouts

WEEK = 7 * 24 * 3600  # the owner's decision (BR-371): a week
T0 = 1_764_000_000  # a made-up "now" (clock injected)
NOTE_RECEIVE = 'A channel is funded from regular (on-chain) bitcoin: receive some first.'
NOTE_CONFIRM = ('A channel is funded from regular (on-chain) bitcoin. Your incoming bitcoin can be used once it is '
                'confirmed.')

OLD_IP, NEW_IP, CONNECTED_IP = '203.0.113.7', '198.51.100.9', '192.0.2.5'  # documentation addresses


def address_field(addresses) -> bytes:
    """BOLT 7 address descriptors written by hand (a second encoder): 1 IPv4, 2 IPv6, 4 onion v3, 5 DNS name, each
    with a 2-byte port. The core's NodeInfo.to_addresses_field refuses the documentation ranges the cells must use."""
    out = b''
    for host, port in addresses:
        tail = port.to_bytes(2, 'big')
        if host.endswith('.onion'):
            out += b'\x04' + base64.b32decode(host[:-6].upper()) + tail
        else:
            try:
                ip = ipaddress.ip_address(host)
            except ValueError:
                out += b'\x05' + bytes([len(host)]) + host.encode('ascii') + tail
                continue
            out += (b'\x01' if ip.version == 4 else b'\x02') + ip.packed + tail
    return out


def raw_announcement(node_id: bytes, alias: str, addresses, timestamp: int) -> bytes:
    """a BOLT-7 node_announcement as a peer sends it (signature zero: the db does not check it)"""
    field = address_field(addresses)
    features = node_features()
    return encode_msg('node_announcement', signature=bytes(64), flen=len(features), features=features,
                      timestamp=timestamp, node_id=node_id, rgb_color=bytes(3),
                      alias=alias.encode('utf-8').ljust(32, b'\x00'), addrlen=len(field), addresses=field)


def announce(cdb: ChannelDB, node_id: bytes, alias: str, addresses, timestamp: int):
    """what lnpeer hands the db: the decoded payload with its raw bytes"""
    raw = raw_announcement(node_id, alias, addresses, timestamp)
    payload = decode_msg(raw)[1]
    payload['raw'] = raw
    cdb.add_node_announcements(payload)


class _GraphCase(ElectrumTestCase):
    """a real ChannelDB (as TestNodeLists of test_gossip_default)"""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})

        class fake_network:
            asyncio_loop = util.get_asyncio_loop()
            trigger_callback = lambda *args: None
            register_callback = lambda *args: None
            interface = None
            proxy = None
            is_proxy_tor = None
        fake_network.config = self.config
        self.network = fake_network()
        self.network.get_local_height = lambda: HEIGHT
        self.cdb = ChannelDB(self.network)
        self.cdb.data_loaded.set()
        self.network.channel_db = self.cdb
        self.g = GraphBuilder(self.cdb)

    async def asyncTearDown(self):
        self.cdb.stop()
        await self.cdb.stopped_event.wait()
        await super().asyncTearDown()

    def moved_node(self, i=1, alias='Moved', *, old=((OLD_IP, 9735),), new=((NEW_IP, 9735),)):
        """a node that passes the suggestion's filters (GraphBuilder.big_node; announced first without an address and
        without raw), then its OLDER announcement arrives (time 2), then the newer one (time 3)"""
        self.g.big_node(i, alias, per_channel_msat=2_000_000_000, addresses=())
        announce(self.cdb, nid(i), alias, old, 2)
        if new is not None:
            announce(self.cdb, nid(i), alias, new, 3)
        return FakeWallet()

    def suggested(self, wallet, tor_proxy=False):
        return [c.connect_str for c in top_candidates(wallet, self.network, tor_proxy=tor_proxy)]

    def found(self, wallet, text, tor_proxy=False):
        index = build_alias_index(wallet, self.network, tor_proxy=tor_proxy)
        return [e.connect_str for e in search(index, text)]


class TestLatestAnnouncement(_GraphCase):

    async def test_the_latest_announcement_wins(self):  # acceptance 1
        wallet = self.moved_node()
        # the premise: the map keeps both addresses, both with time 0 (channel_db.py, upstream)
        self.assertEqual({(OLD_IP, 9735, 0), (NEW_IP, 9735, 0)}, set(self.cdb.get_node_addresses(nid(1))))
        self.assertEqual([nid(1).hex() + '@198.51.100.9:9735'], self.suggested(wallet))
        self.assertEqual([nid(1).hex() + '@198.51.100.9:9735'], self.found(wallet, 'mov'))

    async def test_a_connected_address_still_wins(self):  # acceptance 2
        wallet = self.moved_node()
        self.cdb.add_recent_peer(LNPeerAddr(CONNECTED_IP, 9736, nid(1)))
        self.assertEqual([nid(1).hex() + '@192.0.2.5:9736'], self.suggested(wallet))
        self.assertEqual([nid(1).hex() + '@192.0.2.5:9736'], self.found(wallet, 'mov'))

    async def test_one_announcement_as_before(self):  # acceptance 3
        wallet = self.moved_node(new=None)
        self.assertEqual([nid(1).hex() + '@203.0.113.7:9735'], self.suggested(wallet))
        self.assertEqual([nid(1).hex() + '@203.0.113.7:9735'], self.found(wallet, 'mov'))

    async def test_an_announcement_without_raw_reads_the_map_as_before(self):  # no raw (a payload without it)
        self.g.big_node(1, 'Plain', per_channel_msat=2_000_000_000, addresses=())
        self.cdb.add_node_announcements({
            'node_id': nid(1), 'alias': b'Plain', 'addresses': address_field([(OLD_IP, 9735)]),
            'features': node_features(), 'timestamp': 2})
        self.assertIsNone(self.cdb.get_node_info_for_node_id(nid(1)).raw)
        self.assertEqual([nid(1).hex() + '@203.0.113.7:9735'], self.suggested(FakeWallet()))

    async def test_the_latest_with_a_name_before_an_older_ip(self):  # acceptance 3: the rules on the latest first
        wallet = self.moved_node(new=(('node.example.org', 9739),))
        self.assertEqual([nid(1).hex() + '@node.example.org:9739'], self.suggested(wallet))

    async def test_latest_onion_only(self):  # acceptance 3: the choice reported (no older address)
        wallet = self.moved_node(new=((ONION, 9735),))
        self.assertEqual([], self.suggested(wallet))
        self.assertEqual([], self.found(wallet, 'mov'))
        self.assertEqual([nid(1).hex() + '@' + ONION + ':9735'], self.suggested(wallet, tor_proxy=True))
        self.assertEqual([nid(1).hex() + '@' + ONION + ':9735'], self.found(wallet, 'mov', tor_proxy=True))

    async def test_the_map_from_the_database(self):  # acceptance 4: after a restart
        self.moved_node()
        await self.cdb.load_data()  # returns at once (loaded); the writes queued before it are done then
        self.cdb.stop()
        await self.cdb.stopped_event.wait()
        self.cdb = ChannelDB(self.network)
        await self.cdb.load_data()
        self.assertEqual({(OLD_IP, 9735, 0), (NEW_IP, 9735, 0)}, set(self.cdb.get_node_addresses(nid(1))))
        self.assertEqual(('198.51.100.9', 9735), _address_of(self.cdb, nid(1), False))

    def test_announced_addresses_of_every_type(self):
        given = [('203.0.113.7', 9735), ('2001:db8::1', 9736), (ONION, 9737), ('node.example.org', 9738)]
        raw = raw_announcement(nid(1), 'Every', given, 5)
        info = types.SimpleNamespace(raw=raw)
        self.assertEqual(given, announced_addresses(info))
        # a second implementation: the core's full decode of the same bytes
        _info, peer_addrs = NodeInfo.from_raw_msg(raw)
        self.assertEqual([(str(NetAddress(a.host, a.port).host), a.port) for a in peer_addrs],
                         announced_addresses(info))
        self.assertEqual([], announced_addresses(types.SimpleNamespace(raw=raw_announcement(nid(1), 'None', [], 5))))
        self.assertIsNone(announced_addresses(None))
        self.assertIsNone(announced_addresses(types.SimpleNamespace(raw=None)))
        self.assertIsNone(announced_addresses(types.SimpleNamespace(raw=raw[:150])))  # cut short


def entry(node_id: bytes, alias: str, host: str, port: int) -> NodeEntry:
    return NodeEntry(node_id, alias, 0, 15, host, port)


X = entry(PK, 'Xnode', '5.9.0.1', 9735)  # X.connect_str == TARGET
Y = entry(bytes.fromhex(OTHER.split('@')[0]), 'Ynode', '5.9.0.2', 9736)  # Y.connect_str == OTHER
Z = entry(bytes.fromhex('03' + '33' * 32), 'Znode', '5.9.0.3', 9737)


class TestSkippedNodesStore(unittest.TestCase):

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='electrum-unittest-node-address-')
        self.addCleanup(__import__('shutil').rmtree, self.base)
        self.config = SimpleConfig({'electrum_path': os.path.join(self.base, 'electrum')})

    def test_a_week(self):
        record_failure(self.config, PK, now=T0)
        self.assertEqual({PK: T0}, failed_nodes(self.config, now=T0))
        self.assertEqual({PK: T0}, failed_nodes(self.config, now=T0 + WEEK - 1))
        self.assertEqual({}, failed_nodes(self.config, now=T0 + WEEK))

    def test_the_record_survives_a_restart(self):  # the app's config file
        record_failure(self.config, PK, now=T0)
        again = SimpleConfig({'electrum_path': os.path.join(self.base, 'electrum')})
        self.assertEqual({PK: T0}, failed_nodes(again, now=T0 + 60))
        self.assertEqual({PK.hex(): T0}, again.get('platurum_suggest_failed_nodes'))  # the key named in the report

    def test_a_success_clears(self):
        record_failure(self.config, PK, now=T0)
        record_failure(self.config, Y.node_id, now=T0)
        clear_failure(self.config, PK, now=T0 + 5)
        self.assertEqual({Y.node_id: T0}, failed_nodes(self.config, now=T0 + 5))

    def test_expired_records_are_dropped_and_the_size_is_capped(self):
        record_failure(self.config, PK, now=T0)
        record_failure(self.config, Y.node_id, now=T0 + WEEK)  # PK's record is a week old now: not written back
        self.assertEqual({Y.node_id.hex(): T0 + WEEK}, self.config.get('platurum_suggest_failed_nodes'))
        ids = [bytes([2]) + i.to_bytes(32, 'big') for i in range(101)]
        for k, node_id in enumerate(ids):
            record_failure(self.config, node_id, now=T0 + WEEK + 1 + k)
        stored = self.config.get('platurum_suggest_failed_nodes')
        self.assertEqual(100, len(stored))
        self.assertEqual({n.hex() for n in ids[1:]}, set(stored))  # the newest 100: Y and ids[0] went

    def test_foreign_values_are_ignored(self):
        self.config.set_key('platurum_suggest_failed_nodes', {'zz': 1, PK.hex(): 'x', '02ab': T0, Y.node_id.hex(): T0})
        self.assertEqual({Y.node_id: T0}, failed_nodes(self.config, now=T0))
        self.config.set_key('platurum_suggest_failed_nodes', [1, 2])
        self.assertEqual({}, failed_nodes(self.config, now=T0))

    def test_pick_leaves_recorded_nodes_out(self):
        rng = random.Random(7)
        self.assertEqual({Y.node_id}, {pick([X, Y], rng, failed={X.node_id: T0}).node_id for _ in range(50)})
        # with the shown node excluded too
        self.assertEqual({Z.node_id}, {pick([X, Y, Z], rng, exclude=Y.node_id, failed={X.node_id: T0}).node_id
                                       for _ in range(50)})

    def test_every_candidate_recorded_gives_the_oldest_failure(self):  # decision 5
        rng = random.Random(7)
        failed = {X.node_id: T0 + 100, Y.node_id: T0, Z.node_id: T0 + 50}
        self.assertEqual({Y.node_id}, {pick([X, Y, Z], rng, failed=failed).node_id for _ in range(20)})
        # the shown node stays out while another one is there
        self.assertEqual(Z.node_id, pick([X, Y, Z], rng, exclude=Y.node_id, failed=failed).node_id)

    def race(self, first, second):
        """Two writers of the record (the open thread and the Qt thread do it), the worst interleaving forced, no
        chance involved: `first` stops right after it has read the records and goes on only once `second` has ended
        or waits for the module's lock (the lock is the module's own, only told to say when a writer waits for it).
        Returns the records the config holds after both and those its file holds."""
        real_read = qepeersuggestion.failed_nodes
        lock = qepeersuggestion._failed_lock
        first_read, go = threading.Event(), threading.Event()
        threads, errors = [], []

        class SaysWhenWaitedFor:
            def __enter__(self):
                if not lock.acquire(blocking=False):
                    go.set()  # the second writer waits for the first one's write
                    lock.acquire()

            def __exit__(self, *exc):
                lock.release()

        def read(config, *, now=None):
            records = real_read(config, now=now)
            if threading.current_thread() is threads[0] and not first_read.is_set():
                first_read.set()
                if not go.wait(20):
                    errors.append('hang guard: the second writer neither ended nor waited')
            return records

        def run(fn, then=None):
            try:
                fn()
            except BaseException as e:
                errors.append(e)
            finally:
                if then is not None:
                    then()

        with mock.patch.object(qepeersuggestion, 'failed_nodes', read), \
                mock.patch.object(qepeersuggestion, '_failed_lock', SaysWhenWaitedFor()):
            threads.append(threading.Thread(target=run, args=(first,)))
            threads[0].start()
            if not first_read.wait(20):
                raise AssertionError('hang guard: the first writer never read')
            threads.append(threading.Thread(target=run, args=(second, go.set)))
            threads[1].start()
            for t in threads:
                t.join(20)
        self.assertEqual([], errors)
        self.assertEqual([False, False], [t.is_alive() for t in threads])  # hang guard
        again = SimpleConfig({'electrum_path': os.path.join(self.base, 'electrum')})
        return real_read(self.config, now=T0), real_read(again, now=T0)

    def test_two_writers_one_at_a_time(self):  # fix round 1, R1: the module lock of BR-371
        # each without the lock: the first writer writes back what it read before the second one's write
        with self.subTest('two failures'):  # else the second record is lost
            got = self.race(lambda: record_failure(self.config, PK, now=T0),
                            lambda: record_failure(self.config, Y.node_id, now=T0))
            self.assertEqual(({PK: T0, Y.node_id: T0}, {PK: T0, Y.node_id: T0}), got)
        self.config.set_key('platurum_suggest_failed_nodes', None)
        with self.subTest('a failure while a success clears'):  # else the cleared record comes back
            record_failure(self.config, Z.node_id, now=T0 - 10)
            got = self.race(lambda: record_failure(self.config, PK, now=T0),
                            lambda: clear_failure(self.config, Z.node_id, now=T0))
            self.assertEqual(({PK: T0}, {PK: T0}), got)
        self.config.set_key('platurum_suggest_failed_nodes', None)
        with self.subTest('a success clears while a failure records'):  # else the new record is lost
            record_failure(self.config, Z.node_id, now=T0 - 10)
            got = self.race(lambda: clear_failure(self.config, Z.node_id, now=T0),
                            lambda: record_failure(self.config, PK, now=T0))
            self.assertEqual(({PK: T0}, {PK: T0}), got)


class TestSkippedNodesInTheWindow(_OpenerCase):

    def setUp(self):
        super().setUp()
        self.now = T0
        p = mock.patch.object(qepeersuggestion, '_now', lambda: self.now)
        p.start()
        self.addCleanup(p.stop)
        self.opener._rng = random.Random(11)

    def fail_an_opening_with(self, conn_str):
        self.opener.do_open_channel(_FakeTx(), conn_str, 'pw')
        self.opener.authProceed()
        self.settle(lambda: len(self.open_calls) == 1, 'open_channel to be called')
        self.open_release.set()
        self.settle(lambda: not self.opener.opening, 'the opening to end')

    def presses(self, n=40):
        """n presses of «Suggest a node» with no node shown: the connect strings it put into the field"""
        got = set()
        for _ in range(n):
            self.opener.connectStr = ''
            self.opener.suggestPeer()
            got.add(self.opener.connectStr)
        return got

    def test_a_failed_opening_skips_the_node_for_a_week(self):  # acceptance 5
        self.opener._candidates = [X, Y]
        self.assertEqual({TARGET, OTHER}, self.presses())  # before: both come
        self.fail_an_opening_with(TARGET)
        self.assertEqual({PK: T0}, failed_nodes(self.config, now=T0))
        self.assertEqual({OTHER}, self.presses())
        self.now = T0 + WEEK - 1
        self.assertEqual({OTHER}, self.presses())
        self.now = T0 + WEEK
        self.assertEqual({TARGET, OTHER}, self.presses())

    def test_suggest_another_skips_it_too(self):
        self.opener._candidates = [X, Y, Z]
        self.fail_an_opening_with(TARGET)
        self.opener._choose(Y)
        for _ in range(30):
            self.opener.suggestAnother()  # never the shown one, never the failed one
            self.assertEqual(Z.connect_str, self.opener.connectStr)
            self.opener._choose(Y)

    def test_a_successful_opening_clears(self):  # acceptance 5 (fix round 1, R2; the reviewer's probe adapted)
        record_failure(self.config, PK, now=T0 - 100)
        record_failure(self.config, Y.node_id, now=T0 - 50)  # another node's record stays
        chan = types.SimpleNamespace(channel_id=b'\x01' * 32, has_onchain_backup=lambda: True,
                                     constraints=types.SimpleNamespace(funding_txn_minimum_depth=3))

        def opened(**kw):
            self.open_calls.append(kw)
            return chan, None
        self.lnworker.open_channel = opened
        successes = []
        self.opener.channelOpenSuccess.connect(lambda *args: successes.append(args))
        self.opener.do_open_channel(_FakeTx(), TARGET, 'pw')
        self.opener.authProceed()
        self.settle(lambda: not self.opener.opening and successes, 'the opening to end')
        self.assertEqual([TARGET], [kw['connect_str'] for kw in self.open_calls])
        self.assertEqual([('01' * 32, True, 3)], [args[:3] for args in successes])  # it did open
        self.assertEqual({Y.node_id: T0 - 50}, failed_nodes(self.config, now=T0))

    def test_a_failed_connect_records_and_a_successful_one_clears(self):
        self.connect_and_finish(FakePeerMgr(exc=OSError('unreachable')))
        self.assertEqual({PK: T0}, failed_nodes(self.config, now=T0))
        self.now = T0 + 10
        self.connect_and_finish(FakePeerMgr(peer=self.peer(init=True)))
        self.assertEqual({}, failed_nodes(self.config, now=T0 + 10))

    def test_every_candidate_recorded_still_gives_one(self):  # decision 5: the button never runs out
        self.opener._candidates = [X, Y]
        record_failure(self.config, Y.node_id, now=T0 - 100)
        self.fail_an_opening_with(TARGET)
        self.assertEqual({OTHER}, self.presses())  # Y's failure is the older one

    def test_a_pasted_node_and_a_search_result_are_not_affected(self):  # decision 3
        self.fail_an_opening_with(TARGET)
        self.assertEqual({PK: T0}, failed_nodes(self.config, now=T0))
        self.opener.connectStr = TARGET
        self.opener.amount = QEAmount(amount_sat=300_000)
        self.assertIs(True, self.opener.valid)
        made = []
        self.opener.finalizerChanged.connect(lambda: made.append(1))
        with mock.patch(OPENER_MOD + '.QETxFinalizer', _FakeFinalizer):
            self.opener.openChannel()
        self.assertEqual([1], made)
        self.opener.connectStr = ''
        self.opener._search_entries = [X]
        self.opener.chooseSearchResult(0)
        self.assertEqual(TARGET, self.opener.connectStr)
        self.assertEqual('Xnode', self.opener.suggestion['alias'])


class TestFundsRule(_MaxCase):
    """«Spend unconfirmed» is WALLET_SPEND_CONFIRMED_ONLY off (the default); fee rate 2 sat/vB (the fixture)"""

    def spend_unconfirmed(self, on: bool):
        self.config.WALLET_SPEND_CONFIRMED_ONLY = not on

    async def test_unconfirmed_change_opens_a_channel_with_the_setting_on(self):  # acceptance 6
        self.spend_unconfirmed(True)
        self.make([(5_000_000, 0)])
        self.assertEqual(0, self.qewallet.confirmedBalance.satsInt)  # the case of the owner: nothing confirmed
        self.assertIs(True, self.opener.canFund)
        self.assertEqual('', self.opener.fundingNote)
        # 5 000 000 - the reserve 10 000 - the fee 306 (1 input, the channel and the reserve outputs at 2 sat/vB:
        # the shape of test_qml_max_channel К2)
        self.assertEqual(4_989_694, self.max_on())
        self.assertIs(True, self.opener.valid)
        fin = self.confirm()
        self.assertIs(True, fin.valid)
        self.assertEqual(4_989_694, self.channel(fin._tx))
        self.assertEqual([5_000_000], self.input_values(fin._tx))

    async def test_the_setting_off_counts_the_confirmed_coins_only(self):  # acceptance 6
        self.spend_unconfirmed(False)
        self.make([(300_000, 1000), (5_000_000, 0)])
        self.assertIs(True, self.opener.canFund)
        self.assertEqual('', self.opener.fundingNote)
        # the confirmed coin only, no reserve output (the unconfirmed coin stays in the wallet and is the reserve):
        # 300 000 - the fee 244 (1 P2WPKH input, the P2WSH channel output: 10.5 + 68 + 43 = 122 vB at 2 sat/vB)
        self.assertEqual(299_756, self.max_on())
        fin = self.confirm()
        self.assertEqual([300_000], self.input_values(fin._tx))

    async def test_the_setting_off_and_only_unconfirmed_coins(self):  # acceptance 6: the reason line
        self.spend_unconfirmed(False)
        self.make([(5_000_000, 0)])
        self.assertIs(False, self.opener.canFund)
        self.assertEqual(NOTE_CONFIRM, self.opener.fundingNote)
        self.assertEqual(0, self.max_on())
        self.assertIs(False, self.opener.valid)

    async def test_no_coins(self):  # acceptance 6: as today (BR-30)
        for on in (True, False):
            with self.subTest(spend_unconfirmed=on):
                self.spend_unconfirmed(on)
                self.make([])
                self.assertIs(False, self.opener.canFund)
                self.assertEqual(NOTE_RECEIVE, self.opener.fundingNote)

    async def test_the_edge_at_the_reserve(self):  # the owner's rule: above 10 000 sat
        cases = (
            (True, [(10_000, 0)], False, NOTE_RECEIVE),
            (True, [(10_001, 0)], True, ''),
            (False, [(10_001, 0)], False, NOTE_CONFIRM),
            (False, [(10_000, 0)], False, NOTE_RECEIVE),
            (False, [(10_001, 1000)], True, ''),
        )
        for on, coins, can, note in cases:
            with self.subTest(spend_unconfirmed=on, coins=coins):
                self.spend_unconfirmed(on)
                self.make(coins)
                self.assertIs(can, self.opener.canFund)
                self.assertEqual(note, self.opener.fundingNote)

    async def test_a_binding_follows_the_wallet(self):
        self.spend_unconfirmed(True)
        self.make([])
        engine = QQmlEngine()
        self.addCleanup(engine.deleteLater)
        engine.rootContext().setContextProperty('o', self.opener)
        component = QQmlComponent(engine)
        component.setData(b'import QtQml\nQtObject { property bool f: o.canFund; property string n: o.fundingNote }',
                          QUrl())
        obj = component.create()
        self.assertIsNotNone(obj, component.errorString())
        self.addCleanup(obj.deleteLater)
        self.assertEqual((False, NOTE_RECEIVE), (obj.property('f'), obj.property('n')))
        from .qt_util import receive_incoming_tx
        receive_incoming_tx(self.wallet, 'ee', [(self.wallet.get_receiving_addresses()[0], 100_000)])
        self.qewallet.balanceChanged.emit()  # what the wallet's 'wallet_updated' event ends in (no network here)
        QCoreApplication.processEvents()
        self.assertEqual((True, ''), (obj.property('f'), obj.property('n')))

    async def test_the_tab_says_what_the_window_says(self):  # fix round 1, item 1
        """ChannelsTab and BalanceDetailsPage show QEWallet.channelFundingNote under their "Open Channel": the same
        line as the window's own (QEChannelOpener.fundingNote), each compared with the literal of the state"""
        cases = (
            ('no coins', True, [], NOTE_RECEIVE),
            ('only unconfirmed, the setting on', True, [(5_000_000, 0)], ''),
            ('only unconfirmed, the setting off', False, [(5_000_000, 0)], NOTE_CONFIRM),
            ('enough confirmed', False, [(300_000, 1000)], ''),
        )
        for name, on, coins, note in cases:
            with self.subTest(name):
                self.spend_unconfirmed(on)
                self.make(coins)
                self.assertEqual((note, note), (self.qewallet.channelFundingNote, self.opener.fundingNote))

    async def test_the_tab_follows_the_setting(self):  # fix round 1, item 1
        """the Channels tab stays alive beside Settings (WalletMainView's StackLayout): the switch «Spend unconfirmed»
        (SettingsTab: Config.spendUnconfirmed = checked) changes the note of a binding at once, with no balance event"""
        from electrum.gui.qml.qeconfig import QEConfig
        saved = QEConfig.instance
        QEConfig.instance = None
        qeconfig = QEConfig(self.config)
        self.addCleanup(setattr, QEConfig, 'instance', saved)
        self.addCleanup(delete_qobject, qeconfig)
        qeconfig.spendUnconfirmed = False
        self.make([(5_000_000, 0)])
        engine = QQmlEngine()
        self.addCleanup(engine.deleteLater)
        engine.rootContext().setContextProperty('w', self.qewallet)
        engine.rootContext().setContextProperty('o', self.opener)
        component = QQmlComponent(engine)
        component.setData(b'import QtQml\nQtObject { property string t: w.channelFundingNote; '
                          b'property string n: o.fundingNote }', QUrl())
        obj = component.create()
        self.assertIsNotNone(obj, component.errorString())
        self.addCleanup(obj.deleteLater)
        self.assertEqual((NOTE_CONFIRM, NOTE_CONFIRM), (obj.property('t'), obj.property('n')))
        for on, note in ((True, ''), (False, NOTE_CONFIRM)):
            qeconfig.spendUnconfirmed = on
            for _ in range(5):  # the connection is queued (after the setting's own handlers)
                QCoreApplication.processEvents()
            self.assertEqual((note, note), (obj.property('t'), obj.property('n')))


_BUTTONS_TAIL = r'''
        }
    }

    function buttons() {
        var out = []
        function walk(item) {
            for (var i = 0; i < item.children.length; i++) {
                var c = item.children[i]
                if (!c.visible)
                    continue
                if (('' + c).indexOf('M3Button') === 0)
                    out.push({ text: '' + c.text, enabled: c.enabled })
                walk(c)
            }
        }
        walk(nodeChoice)
        return out
    }

    function measure() {
        var r = { contentWidth: content.width }
        r.shown = buttons()
        suggestButton.clicked()
        r.callsShown = channelopener.calls
        channelopener.calls = ''
        channelopener.suggestion = ({})
        r.none = buttons()
        suggestButton.clicked()
        r.callsNone = channelopener.calls
        return JSON.stringify(r)
    }
}
'''


def _buttons_scene() -> str:
    """linter: the window's content column cut out of OpenChannelDialog.qml as text, in the scene of
    test_qml_open_channel_width (a node shown), its stand-in opener recording the slots called"""
    head = ocw._HEAD.replace('%NODE_DETAILS%', ocw._node_details())
    stub = '        function suggestPeer() {}\n        function suggestAnother() {}\n'
    assert stub in head
    head = head.replace(stub, "        property string calls: ''\n"
                              "        function suggestPeer() { calls += 'suggestPeer;' }\n"
                              "        function suggestAnother() { calls += 'suggestAnother;' }\n")
    return head + ocw._content_column() + _BUTTONS_TAIL


def _run_scene(scene_text: str, setting: int, phone: float) -> dict:
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(scene_text)
        scene.close()
        proc = subprocess.run([sys.executable, '-c', ocw._RUN, ocw.M3, scene.name, str(setting), str(phone)],
                              capture_output=True, text=True, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'),
                              timeout=180)
    finally:
        os.unlink(scene.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


class TestOneSuggestButton(unittest.TestCase):
    """linter (the scene is built from OpenChannelDialog.qml's text) + the real opener's suggestAnother"""

    def test_one_button_and_its_two_names(self):  # acceptance 7
        for name, (setting, phone) in (('x1', (100, 1.0)), ('x3', (200, 1.5))):
            with self.subTest(scale=name):
                out = _run_scene(_buttons_scene(), setting, phone)
                self.assertEqual(['Suggest another node'], [b['text'] for b in out['shown']])
                self.assertEqual('suggestAnother;', out['callsShown'])
                self.assertEqual(['Suggest a node'], [b['text'] for b in out['none']])
                self.assertEqual('suggestPeer;', out['callsNone'])
                for b in out['shown'] + out['none']:
                    self.assertIs(True, b['enabled'])


# the scene of test_qml_light_batch_layouts (a translator, the app window's font) with this measure: the suggestion
# button's shown label(s) — every visible text item inside the button — and the box of its container, in its two names
_LABEL_MEASURE = r'''
    function _labels() {
        var out = []
        var bg = suggestButton.background
        function walk(item) {
            for (var i = 0; i < item.children.length; i++) {
                var c = item.children[i]
                if (!c.visible)
                    continue
                if (c.truncated !== undefined && ('' + c.text) !== '') {
                    var p = c.mapToItem(suggestButton, 0, 0)
                    var top = p.y + (c.height - c.contentHeight) / 2  // (both labels centre their text vertically)
                    out.push({ text: '' + c.text, truncated: c.truncated, width: c.width, contentWidth: c.contentWidth,
                               top: top, bottom: top + c.contentHeight, bgTop: bg.y, bgBottom: bg.y + bg.height })
                }
                walk(c)
            }
        }
        walk(suggestButton)
        return { text: '' + suggestButton.text, width: suggestButton.width,
                 implicitWidth: suggestButton.implicitWidth, labels: out }
    }

    function measure() {
        var r = { contentWidth: content.width, shown: _labels() }
        channelopener.suggestion = ({})
        r.none = _labels()
        return JSON.stringify(r)
    }
}
'''

# the button's two names as the catalog has them (po/ru_RU, de_DE, ta_IN): (Suggest another node, Suggest a node)
_NAMES = {
    'ru': ('Предложить другой узел', 'Предложить узел'),
    'de': ('Anderen Knoten vorschlagen', 'Knoten vorschlagen'),
    'ta': ('மற்றொரு நோடைப் பரிந்துரை', 'ஒரு நோடைப் பரிந்துரை'),
}


class TestTheSuggestLabelIsWhole(unittest.TestCase):
    """linter (the scene is built from OpenChannelDialog.qml's text, test_qml_light_batch_layouts._content_scene):
    fix round 1, N1 — at x2 and x3 on a 360 dp phone the label of the one suggestion button («Suggest another node»
    with a node shown, «Suggest a node» without) in Russian, German and Tamil is wider than the column; it takes more
    lines inside the button instead of ending with "…": not truncated, no line wider than the label, every line inside
    the button's container"""

    def test_the_label_is_whole_at_a_large_text_size(self):
        scene = layouts._content_scene().replace('%MEASURE%' + layouts._CONTENT_MEASURE, '%MEASURE%' + _LABEL_MEASURE)
        self.assertIn(_LABEL_MEASURE, scene)
        for lang, (another, a_node) in _NAMES.items():
            names = {('OpenChannelDialog', 'Suggest another node'): another,
                     ('OpenChannelDialog', 'Suggest a node'): a_node}
            for scale, (setting, phone) in (('x2', (200, 1.0)), ('x3', (200, 1.5))):
                with self.subTest(lang=lang, scale=scale), mock.patch.dict(layouts.RU, names):
                    out = layouts.run(scene, setting, phone)
                    self.assertEqual(328, out['contentWidth'])  # 360 - 2 * 16
                    self.assertEqual(another, out['shown']['text'])
                    # the state that used to end with "…": the label alone is wider than the column
                    self.assertGreater(out['shown']['implicitWidth'], out['contentWidth'], out['shown'])
                    self.assertEqual(a_node, out['none']['text'])
                    for state in (out['shown'], out['none']):
                        self.assertEqual([state['text']], [lab['text'] for lab in state['labels']], state)
                        lab = state['labels'][0]
                        self.assertIs(False, lab['truncated'], lab)
                        self.assertLessEqual(lab['contentWidth'], lab['width'] + 0.5, lab)
                        self.assertGreaterEqual(lab['top'], lab['bgTop'] - 0.5, lab)
                        self.assertLessEqual(lab['bottom'], lab['bgBottom'] + 0.5, lab)


class TestSuggestAnotherNeverRepeats(_OpenerCase):

    def test_another_than_the_node_shown(self):  # acceptance 7: with >= 2 candidates
        self.opener._candidates = [X, Y]
        self.opener._rng = random.Random(3)
        self.opener._choose(X)
        for _ in range(30):
            shown = self.opener.connectStr
            self.opener.suggestAnother()
            self.assertNotEqual(shown, self.opener.connectStr)
            self.assertIn(self.opener.connectStr, (TARGET, OTHER))

    def test_after_a_search_result_the_first_analysis_gives_another(self):  # acceptance 7, before any analysis
        self.opener._rng = random.Random(5)
        with mock.patch(OPENER_MOD + '.top_candidates', lambda *a, **kw: [X, Y]):
            for _ in range(20):
                self.opener._candidates = None
                self.opener._search_entries = [X]
                self.opener.chooseSearchResult(0)  # the button now reads «Suggest another node»
                self.assertEqual(TARGET, self.opener.connectStr)
                self.opener.suggestAnother()  # no candidates yet: the analysis runs on a worker
                self.settle(lambda: not self.opener.suggesting, 'the analysis to end')
                self.assertEqual(OTHER, self.opener.connectStr)


if __name__ == '__main__':
    unittest.main()
