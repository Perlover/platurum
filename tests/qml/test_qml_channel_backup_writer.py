"""Platurum, track backup-places (BR-259 slice 1), plan v2 + edits E1-E7 of its re-check: the wallet writes ONE backup of
all its channels to the places the user ticked — the judge before every write, «written» = accepted and read back, the
threads, the retries, the states, the dot and the notification of an incoming channel, the API for slices 2 and 3.

Behaviour (real objects: the real QEChannelBackup over the core's LNWallet in the suite's MockLNWallet, Electrum and
BIP39 wallets of tests/channel_backup_helpers.py, channels by tests/lnhelpers.create_test_channels, the core's own
events through util.trigger_callback, places as plain files through qesaf.PlainDocuments — the plain-path
implementation the plan names for the cells and the stand — in a temporary directory). Waits are hang guards
(`until`), never assertions: every assertion reads a state the code produced (the file's bytes and sha256, the db key,
counters of provider calls). Expected values are literals of the plan (rows of §3.1, states of §3.2, texts of design v2
§3 / plan v2 §3.3) or come from a second implementation (the reader of BR-258).

Cells (plan v2 §7): Ц5 the judge row by row; Ц6 two devices, one file; Ц7 read back; Ц8 R7; Ц9 incoming in the
background; Ц10 R6; Ц11 a hung provider; Ц12 R11 + E12; Ц13 R12; Ц14 Д7; Ц15 Д6; Ц16 states; Ц17 the dot; Ц18 the
notification (+ E5); Ц20 the number; Ц21 rule (3); Ц22 rule (4) (+ E1); Ц23 stop (+ E3, E4); Ц24 E9; Ц25
channels_updated only; Ц-API1..4 (+ E6).
"""
import asyncio
import hashlib
import os
import tempfile
import threading
import time
import types
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from electrum import util
from electrum.lnchannel import ChannelState
from electrum.lnutil import channel_backup_body, decrypt_channel_backup_package_with_tail, ImportedChannelBackupStorage
from electrum.lnworker import ChannelBackupPlaceReading
from electrum.util import register_callback, unregister_callback

from electrum.gui.qml import qesaf
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml.qechannelbackup import (QEChannelBackup, judge, backup_state, update_store, load_store,
                                              STORE_KEY, Package, WalletStopped, mark_restore_pending,
                                              note_imported_package_seq, set_gate, clear_gate, PlaceResult)
from electrum.gui.qml.qeapp import IncomingChannelNotifier

from .. import ElectrumTestCase
from .. import channel_backup_vectors as V
from ..channel_backup_helpers import wallet_from_text, wallet_from_bip39, ELECTRUM_WORDS, CHANNEL_SEED
from ..lnhelpers import create_test_channels
from ..test_lnchannel import pay_alice_to_bob
from .qt_util import create_qcoreapplication

NODE_A = bytes([2]) + b'\x0a' * 32
NODE_B = bytes([3]) + b'\x0b' * 32
CID1, CID2, CID3 = b'\x01' * 32, b'\x02' * 32, b'\x03' * 32
H1, H2 = b'\x11' * 32, b'\x22' * 32


def sha(path) -> str:
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def reading(kind='records', ids=(), h=H1, seq=1, node=NODE_A, bad=0):
    return ChannelBackupPlaceReading(kind=kind, ids=frozenset(ids), hash=h, seq=seq, node=node, unreadable_records=bad)


class _Case(ElectrumTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.dir = tempfile.mkdtemp(prefix='places-', dir=self.unittest_base_path)
        self.objects = []

    async def asyncTearDown(self):
        for b in self.objects:
            b.stop(join=3)
        await super().asyncTearDown()

    def alice(self, **kw):
        return wallet_from_text(self, ELECTRUM_WORDS, passphrase='alice', **kw)

    def pair(self, lw, *, own: bool, seed: bytes = CHANNEL_SEED):
        peer = self.create_mock_lnwallet(name='peer')
        peer.config.TEST_LN_OPEN_SRK_CHANNELS = lw.config.TEST_LN_OPEN_SRK_CHANNELS
        if own:
            mine, theirs = create_test_channels(alice_lnwallet=lw, bob_lnwallet=peer, random_seed=seed)
        else:
            theirs, mine = create_test_channels(alice_lnwallet=peer, bob_lnwallet=lw, random_seed=seed)
        lw._add_channel(mine)
        return mine, theirs

    def make(self, lw, docs=None, *, start=True, daemon_lookup=None):
        docs = docs or qesaf.PlainDocuments(self.dir)
        b = QEChannelBackup(lw.wallet, documents=docs, daemon_lookup=daemon_lookup or (lambda: None), start=False)
        b.debounce = 0.05
        b.io_stall = 0.5
        b.retry_delays = (0.2, 0.2, 0.2)
        b.locked_poll = 0.1
        self.objects.append(b)
        if start:
            b.start()
        return b

    def file(self, name='backup.txt', content: bytes = b''):
        path = os.path.join(self.dir, name)
        with open(path, 'wb') as f:
            f.write(content)
        return path

    def add_place(self, lw, path, *, pid='f1', local=False, synced=None):
        def fn(st):
            st['places'].append(dict(cbm.PLACE_DEFAULTS, id=pid, uri=qesaf.PlainDocuments.uri_for(path),
                                     name=os.path.basename(path), provider='Files', local=local, synced=synced))
        update_store(lw.wallet.db, fn)

    def store(self, lw):
        return load_store(lw.wallet.db)

    def place(self, lw, pid='f1'):
        return next(p for p in self.store(lw)['places'] if p['id'] == pid)

    async def until(self, cond, timeout=15.0):
        """a hang guard: wait until cond() holds (the assertions are made on the state afterwards)"""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            if cond():
                return True
            await asyncio.sleep(0.02)
        return False

    def records_in(self, lw, path):
        with open(path, 'rb') as f:
            text = f.read().decode().strip()
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(text), lw._channel_backup_key())
        return pkg

    async def written(self, lw, path, pid='f1'):
        await self.until(lambda: self.place(lw, pid)['written_hash'] is not None)
        return self.place(lw, pid)


class TestTheJudge(_Case):
    """Ц5: plan v2 §3.1 row by row (row 0, InvalidPassword, is Ц12)"""

    def j(self, r, place=None, our=(), gone=(), seq=5):
        return judge(r, place or dict(cbm.PLACE_DEFAULTS), our_ids=frozenset(our), gone_ids=frozenset(gone),
                     node=NODE_A, package_seq=seq)

    async def test_the_rows(self):
        written = dict(cbm.PLACE_DEFAULTS, written_hash=H1.hex(), written_ids=[CID3.hex()], written_seq=4)
        rows = [
            ('1 empty', self.j(reading('empty')), (True, None, 'empty')),
            ('2 unreadable, never written', self.j(reading('unreadable')), (False, 'unreadable', 'unreadable')),
            ('2 unreadable, written by us', self.j(reading('unreadable'), written), (False, 'unreadable', 'unreadable')),
            ('2 too big', self.j(None, written), (False, 'unreadable', 'unreadable')),
            ('3 newer package', self.j(reading('newer_package')), (False, 'diverged', 'diverged')),
            ('3 a record unreadable', self.j(reading(ids=[CID1], bad=1), our=[CID1]), (False, 'diverged', 'diverged')),
            ('4 other node', self.j(reading(ids=[CID1], node=NODE_B), our=[CID1]), (False, 'other_node', 'other_node')),
            ('4 no node field', self.j(reading(ids=[CID1], node=None), our=[CID1]), (True, None, 'v')),
            ('5 a bigger number', self.j(reading(ids=[CID1], seq=6), our=[CID1]), (False, 'second_device', 'second_device')),
            ('5 the same number', self.j(reading(ids=[CID1], seq=5), our=[CID1]), (True, None, 'v')),
            ('6 (a) our hash', self.j(reading(ids=[CID2], h=H1), written), (True, None, 'a')),
            ('7 (v) ids within ours', self.j(reading(ids=[CID1, CID3], h=H2), written, our=[CID1]), (True, None, 'v')),
            ('7 (v) a REDEEMED id', self.j(reading(ids=[CID1, CID2], h=H2), our=[CID1], gone=[CID2]), (True, None, 'v')),
            ('8 a foreign id', self.j(reading(ids=[CID1, CID2], h=H2), our=[CID1]), (False, 'diverged', 'diverged')),
        ]
        for name, verdict, expected in rows:
            with self.subTest(name):
                self.assertEqual(expected, (verdict.write, verdict.error, verdict.rule))

    async def test_a_hand_deleted_import_and_a_seed_only_channel_stop(self):  # E5 of the plan check v1
        # an id the wallet held only as an import the user deleted: not in our package, not gone → stop
        self.assertEqual('diverged', self.j(reading(ids=[CID1, CID2], h=H2), our=[CID1]).error)
        # a channel known only from the seed has no record in our package: a file holding its record stops too
        self.assertEqual('diverged', self.j(reading(ids=[CID2], h=H2), our=[]).error)

    async def test_a_rollback_is_only_our_own_older_copy(self):  # E1 of the re-check
        place = dict(cbm.PLACE_DEFAULTS, written_hash=H1.hex(), written_seq=4, written_ids=[CID1.hex()])
        older = reading(ids=[CID1], h=H2, seq=3)
        self.assertTrue(cbm.is_rollback(older, place, self.j(older, place, our=[CID1])))
        other_node = reading(ids=[CID1], h=H2, seq=3, node=NODE_B)
        self.assertFalse(cbm.is_rollback(other_node, place, self.j(other_node, place, our=[CID1])))
        second = reading(ids=[CID1], h=H2, seq=6)
        self.assertFalse(cbm.is_rollback(second, place, self.j(second, place, our=[CID1])))
        newer_ours = reading(ids=[CID1], h=H2, seq=5)
        self.assertFalse(cbm.is_rollback(newer_ours, place, self.j(newer_ours, place, our=[CID1])))


class TestWriting(_Case):

    async def test_the_package_is_written_and_read_back(self):  # Ц9 base + Р-Д
        lw = self.alice()
        own, _t = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        self.make(lw)
        place = await self.written(lw, path)
        pkg = self.records_in(lw, path)
        self.assertEqual(([lw.create_channel_backup(own.channel_id).to_bytes()], 1, lw.node_keypair.pubkey),
                         (pkg.records, pkg.seq, pkg.node))
        self.assertEqual((1, [own.channel_id.hex()], None), (place['written_seq'], place['written_ids'], place['error']))
        with open(path, 'rb') as f:
            self.assertTrue(f.read().endswith(b'\n'))

    async def test_a_read_back_that_differs_is_not_written(self):  # Ц7
        class Lying(qesaf.PlainDocuments):
            def read(self, uri, max_bytes):
                data = super().read(uri, max_bytes)
                return data + b'x' if data else data
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        self.make(lw, Lying(self.dir))
        await self.until(lambda: self.place(lw)['error'] == 'io')
        self.assertEqual((None, 'io'), (self.place(lw)['written_hash'], self.place(lw)['error']))

    async def test_r7_payments_and_closes_do_not_rewrite(self):  # Ц8
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        before = (sha(path), os.stat(path).st_mtime_ns)
        rounds = b.rounds_run
        pay_alice_to_bob(mine, theirs, b'\x01' * 32)
        util.trigger_callback('channel', lw.wallet, mine)
        mine._state = ChannelState.CLOSING
        util.trigger_callback('channel', lw.wallet, mine)
        await self.until(lambda: b.rounds_run > rounds)
        await asyncio.sleep(0.3)
        self.assertGreater(b.rounds_run, rounds)  # a round ran after the events
        self.assertEqual(before, (sha(path), os.stat(path).st_mtime_ns))

    async def test_r7_redeemed_and_an_address_rewrite(self):  # Ц8 (+ E10: the address through the real path)
        lw = self.alice()
        a, _ta = self.pair(lw, own=True, seed=b'\x07' * 32)
        b_chan, _tb = self.pair(lw, own=True, seed=b'\x08' * 32)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        first = sha(path)
        # the address: on_peer_successfully_established stores it, the next 'channel' event brings the round
        from electrum.lntransport import LNTransport, LNPeerAddr
        transport = LNTransport.__new__(LNTransport)
        transport.peer_addr = LNPeerAddr(host='10.9.8.7', port=9735, pubkey=a.node_id)
        peer = types.SimpleNamespace(transport=transport, channels={a.channel_id: a})
        with mock.patch.object(lw.lnpeermgr, '_on_connection_successfully_established', lambda addr: None):
            lw.lnpeermgr.on_peer_successfully_established(peer)
        util.trigger_callback('channel', lw.wallet, a)
        await self.until(lambda: sha(path) != first)
        hosts = {ImportedChannelBackupStorage.from_bytes(r).host for r in self.records_in(lw, path).records}
        self.assertIn('10.9.8.7', hosts)
        second = sha(path)
        b_chan._state = ChannelState.REDEEMED
        util.trigger_callback('channel', lw.wallet, b_chan)
        await self.until(lambda: sha(path) != second)
        ids = {ImportedChannelBackupStorage.from_bytes(r).channel_id() for r in self.records_in(lw, path).records}
        self.assertEqual({a.channel_id}, ids)
        self.assertIn(b_chan.channel_id.hex(), self.store(lw)['gone_ids'])  # E7: from the facts of the round

    async def test_an_incoming_channel_is_written_in_the_background(self):  # Ц9
        lw = self.alice()
        own, _t = self.pair(lw, own=True, seed=b'\x07' * 32)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        inc, _p = self.pair(lw, own=False, seed=b'\x08' * 32)
        util.trigger_callback('channel', lw.wallet, inc)
        # no Qt event is processed here: the round and the write run on the coordinator and the writer threads
        end = time.monotonic() + 10
        while time.monotonic() < end and inc.channel_id.hex() not in self.place(lw)['written_ids']:
            await asyncio.sleep(0.02)
        ids = {ImportedChannelBackupStorage.from_bytes(r).channel_id() for r in self.records_in(lw, path).records}
        self.assertEqual({own.channel_id, inc.channel_id}, ids)

    async def test_r6_a_place_that_comes_back_is_written_by_itself(self):  # Ц10
        class Flaky(qesaf.PlainDocuments):
            down = True
            def read(self, uri, max_bytes):
                if self.down:
                    raise qesaf.DocumentIOError('the provider does not answer')
                return super().read(uri, max_bytes)
        docs = Flaky(self.dir)
        lw = self.alice()
        inc, _p = self.pair(lw, own=False)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw, docs)
        await self.until(lambda: self.place(lw)['error'] == 'io')
        self.assertEqual(2, b.state_view().number)  # the incoming channel is not protected
        docs.down = False  # the place is back: no slot is called
        await self.written(lw, path)
        self.assertEqual([inc.channel_id.hex()], self.place(lw)['written_ids'])

    async def test_a_hung_provider_blocks_nothing(self):  # Ц11 (Д8)
        calls_on = []

        class Hanging(qesaf.PlainDocuments):
            gate = threading.Event()
            def read(self, uri, max_bytes):
                calls_on.append(threading.current_thread())
                self.gate.wait(20)
                return super().read(uri, max_bytes)
        docs = Hanging(self.dir)
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw, docs)
        await self.until(lambda: self.place(lw)['error'] == 'timeout')
        b.request_write(None)
        b.request_write(None)
        await asyncio.sleep(0.5)
        writer = b._writers['f1']
        loop_thread = threading.current_thread()  # the asyncio loop of the cell runs on this thread
        self.assertEqual(('timeout', 1, False), (self.place(lw)['error'], writer.io_calls, writer.thread.daemon))
        # the provider's call ran in a daemon thread of its own, neither on the loop nor on the writer
        self.assertEqual([(False, True, False)], [(t is loop_thread, t.daemon, t is writer.thread) for t in calls_on])
        docs.gate.set()
        place = await self.written(lw, path)
        self.assertIsNone(place['error'])

    async def test_r11_a_locked_wallet_writes_nothing_then_keyed(self):  # Ц12 (+ E12 of the plan check v1)
        lw = self.alice(password='pw')
        self.pair(lw, own=True)
        lw.wallet.lock_wallet()
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.until(lambda: self.place(lw)['error'] == 'locked')
        self.assertEqual(b'', open(path, 'rb').read())
        self.assertEqual(5, b.state_view().number)
        lw.wallet.unlock('pw')
        await self.written(lw, path)
        body = channel_backup_body(open(path, 'rb').read().decode().strip())
        self.assertEqual(0x81, body[0])
        self.assertEqual(0x81, channel_backup_body(b.share_text())[0])  # what "Share" would send

    async def test_r12_no_private_key_no_write(self):  # Ц13
        zpub = wallet_from_text(self, ELECTRUM_WORDS, passphrase='alice').wallet.keystore.get_master_public_key()
        lw = wallet_from_text(self, zpub)
        self.pair(lw, own=False)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.until(lambda: b.rounds_run >= 1)
        await asyncio.sleep(0.2)
        self.assertEqual((b'', 7), (open(path, 'rb').read(), b.state_view().number))

    async def test_d7_the_restore_mark(self):  # Ц14 through request_write
        lw = self.alice()
        inc, _p = self.pair(lw, own=False, seed=b'\x07' * 32)
        path = self.file()
        self.add_place(lw, path)
        mark_restore_pending(lw.wallet.db)
        b = self.make(lw)
        r = b.request_write(None)
        res = await asyncio.wrap_future(r.done)
        self.assertEqual({'f1': PlaceResult(False, 'restore_pending')}, res)
        self.assertEqual((b'', 'pending'), (open(path, 'rb').read(), self.store(lw)['restore']))
        self.pair(lw, own=True, seed=b'\x08' * 32)  # an own opening: the mark never locks it
        r = b.request_write(None)
        res = await asyncio.wrap_future(r.done)
        self.assertTrue(res['f1'].ok)
        self.assertEqual('skipped', self.store(lw)['restore'])

    async def test_r9_two_devices_one_file(self):  # Ц6
        # Electrum words: the same node on both devices → the number decides (second_device)
        a = self.alice()
        self.pair(a, own=True, seed=b'\x07' * 32)
        path = self.file()
        self.add_place(a, path)
        self.make(a)
        await self.written(a, path)
        a2 = self.alice()
        self.assertEqual(a.node_keypair.pubkey, a2.node_keypair.pubkey)
        self.pair(a2, own=True, seed=b'\x08' * 32)
        before = sha(path)
        self.add_place(a2, path)
        self.make(a2)
        await self.until(lambda: self.place(a2)['error'] is not None)
        self.assertEqual(('second_device', before), (self.place(a2)['error'], sha(path)))
        # BIP39 words: a random node per device → other_node
        bdir = tempfile.mkdtemp(dir=self.dir)
        b1 = wallet_from_bip39(self)
        self.pair(b1, own=True, seed=b'\x09' * 32)
        bpath = os.path.join(bdir, 'b.txt')
        open(bpath, 'wb').close()
        self.add_place(b1, bpath)
        self.make(b1)
        await self.written(b1, bpath)
        b2 = wallet_from_bip39(self)
        self.assertNotEqual(b1.node_keypair.pubkey, b2.node_keypair.pubkey)
        self.pair(b2, own=True, seed=b'\x0a' * 32)
        bbefore = sha(bpath)
        self.add_place(b2, bpath)
        self.make(b2)
        await self.until(lambda: self.place(b2)['error'] is not None)
        self.assertEqual(('other_node', bbefore), (self.place(b2)['error'], sha(bpath)))

    async def test_the_number_is_saved_before_the_write(self):  # Ц20
        seen = []

        class Recording(qesaf.PlainDocuments):
            lw = None
            def write_truncate(self, uri, data):
                seen.append(load_store(self.lw.wallet.db)['package_seq'])
                return super().write_truncate(uri, data)
        lw = self.alice()
        a, _t = self.pair(lw, own=True, seed=b'\x07' * 32)
        docs = Recording(self.dir)
        docs.lw = lw
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw, docs)
        await self.written(lw, path)
        self.pair(lw, own=True, seed=b'\x08' * 32)
        util.trigger_callback('channels_updated', lw.wallet)
        await self.until(lambda: self.place(lw)['written_seq'] == 2)
        self.assertEqual([1, 2], seen)
        self.assertEqual(2, self.records_in(lw, path).seq)
        # the same content after a restart: the file is not rewritten
        b.stop(join=3)
        mtime = os.stat(path).st_mtime_ns
        b2 = self.make(lw, docs)
        await self.until(lambda: b2.rounds_run >= 1)
        await asyncio.sleep(0.3)
        self.assertEqual((mtime, [1, 2]), (os.stat(path).st_mtime_ns, seen))
        # slice 3's counter
        note_imported_package_seq(lw.wallet.db, 7)
        self.assertEqual(7, self.store(lw)['package_seq'])
        note_imported_package_seq(lw.wallet.db, 3)
        self.assertEqual(7, self.store(lw)['package_seq'])

    async def test_rule_3_a_torn_own_file_waits_for_the_user(self):  # Ц21
        lw = self.alice()
        a, _t = self.pair(lw, own=True, seed=b'\x07' * 32)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        data = open(path, 'rb').read()
        with open(path, 'wb') as f:
            f.write(data[:len(data) // 2])  # a write cut in the middle
        torn = sha(path)
        self.pair(lw, own=True, seed=b'\x08' * 32)
        util.trigger_callback('channels_updated', lw.wallet)
        await self.until(lambda: self.place(lw)['error'] == 'unreadable')
        self.assertEqual(('unreadable', torn), (self.place(lw)['error'], sha(path)))
        self.assertEqual(3, b.state_view().number)
        res = await asyncio.wrap_future(b.write_again('f1').done)
        self.assertTrue(res['f1'].ok)
        self.assertEqual(2, len(self.records_in(lw, path).records))

    async def test_write_again_over_a_file_that_opens_is_judged(self):  # Ц21
        a = self.alice()
        self.pair(a, own=True, seed=b'\x07' * 32)
        path = self.file()
        self.add_place(a, path)
        b = self.make(a)
        await self.written(a, path)
        a2 = self.alice()  # a second device with a bigger number writes the file meanwhile
        self.pair(a2, own=True, seed=b'\x08' * 32)
        note_imported_package_seq(a2.wallet.db, 10)
        text = a2.export_wallet_channel_backups(seq=11, node=a2.node_keypair.pubkey) + '\n'
        with open(path, 'w') as f:
            f.write(text)
        before = sha(path)
        res = await asyncio.wrap_future(b.write_again('f1').done)
        self.assertEqual((PlaceResult(False, 'second_device'), before), (res['f1'], sha(path)))

    async def test_rule_4_a_rollback_is_rewritten_and_told_twice(self):  # Ц22 (+ E1)
        lw = self.alice()
        self.pair(lw, own=True, seed=b'\x07' * 32)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        copy_1 = open(path, 'rb').read()
        self.pair(lw, own=True, seed=b'\x08' * 32)
        util.trigger_callback('channels_updated', lw.wallet)
        await self.until(lambda: self.place(lw)['written_seq'] == 2)
        latest = sha(path)
        for n in (1, 2):
            with open(path, 'wb') as f:
                f.write(copy_1)  # the sync program brings the older copy back
            b.stop(join=3)
            b = self.make(lw)  # the next start verifies
            await self.until(lambda: sha(path) == latest or len(self.place(lw)['rollbacks']) >= n and
                             self.place(lw)['error'] is None and sha(path) != hashlib.sha256(copy_1).hexdigest())
            await self.until(lambda: 'f1' in b._verified)
            self.assertEqual(n, len(self.place(lw)['rollbacks']))
            line = 'The sync app brought back an old copy: check its settings.'
            self.assertEqual(n >= 2, line in b.state_view().lines)
        # contrast: no rollback — the verification reads, the file is not touched
        b.stop(join=3)
        before = (sha(path), os.stat(path).st_mtime_ns)
        b = self.make(lw)
        await self.until(lambda: 'f1' in b._verified)
        self.assertEqual(before, (sha(path), os.stat(path).st_mtime_ns))
        self.assertEqual(2, len(self.place(lw)['rollbacks']))

    async def test_e1_other_device_files_are_not_rollbacks_and_an_empty_file_is_written(self):  # Ц22 (E1)
        lw = self.alice()
        self.pair(lw, own=True, seed=b'\x07' * 32)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        other = wallet_from_bip39(self)  # another node: its own K too — opens with a different key: unreadable
        dev2 = self.alice()  # the same node, a bigger number: second_device
        self.pair(dev2, own=True, seed=b'\x08' * 32)
        note_imported_package_seq(dev2.wallet.db, 20)
        for _ in range(2):
            with open(path, 'w') as f:
                f.write(dev2.export_wallet_channel_backups(seq=21, node=dev2.node_keypair.pubkey) + '\n')
            b.stop(join=3)
            b = self.make(lw)
            await self.until(lambda: self.place(lw)['error'] == 'second_device')
        self.assertEqual([], self.place(lw)['rollbacks'])
        # an empty file at the verification is written, not 'unreadable'
        def clear(st):
            st['places'][0]['error'] = None
        update_store(lw.wallet.db, clear)
        open(path, 'wb').close()
        b.stop(join=3)
        b = self.make(lw)
        await self.until(lambda: os.path.getsize(path) > 0)
        self.assertIsNone(self.place(lw)['error'])
        self.assertEqual(1, len(self.records_in(lw, path).records))

    async def test_e5_channels_updated_alone_rewrites(self):  # Ц25
        events = []
        def on_channel(*args):
            events.append(args)
        register_callback(on_channel, ['channel'])
        self.addCleanup(unregister_callback, on_channel)
        lw = self.alice()
        self.pair(lw, own=True, seed=b'\x07' * 32)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        events.clear()
        before = sha(path)
        rec = self.alice()
        rec_chan, _t = self.pair(rec, own=True, seed=b'\x09' * 32)
        s = rec.export_channel_backups([rec_chan.channel_id])
        lw.import_channel_backups(s)  # an imported record: only 'channels_updated'
        await self.until(lambda: sha(path) != before)
        ids = {ImportedChannelBackupStorage.from_bytes(r).channel_id() for r in self.records_in(lw, path).records}
        self.assertIn(rec_chan.channel_id, ids)
        self.assertEqual([], [e for e in events if e[0] is lw.wallet])
        # a hand removal of that record: channels_updated alone again → rewritten without it
        second = sha(path)
        lw.remove_channel_backup(rec_chan.channel_id)
        await self.until(lambda: sha(path) != second)
        ids = {ImportedChannelBackupStorage.from_bytes(r).channel_id() for r in self.records_in(lw, path).records}
        self.assertNotIn(rec_chan.channel_id, ids)


class TestStates(_Case):
    """Ц16: plan v2 §3.2 (texts typed from design v2 §3 / plan v2 §3.3)"""

    def view(self, places, *, package=None, manual=False, shared=(), nokeys=False, verified=None, locked=False):
        store = cbm.default_store()
        store['places'] = [dict(cbm.PLACE_DEFAULTS, **p) for p in places]
        store['manual'] = manual
        store['shared_ids'] = [c.hex() for c in shared]
        pkg = package or Package(H1, frozenset([CID1]), frozenset(), frozenset([CID1]), 1)
        ver = {p['id'] for p in store['places']} if verified is None else verified
        return backup_state(store, pkg, nokeys=nokeys, verified=ver, locked=locked, node_alias=lambda c: 'Node A')

    async def test_every_state(self):
        ok = dict(id='f1', name='a.txt', written_hash=H1.hex(), written_ts=1, written_ids=[CID1.hex()])
        inc_pkg = Package(H1, frozenset([CID1]), frozenset([CID1]), frozenset(), 1)
        cases = [
            ('7', self.view([ok], nokeys=True), 7, 'This wallet does not back up its channels by itself'),
            ('2', self.view([dict(id='f1', name='a.txt', error='io')], package=inc_pkg), 2,
             'The channel from Node A is not protected yet'),
            ('5, not 2: a locked wallet waits (Д12)',
             self.view([dict(id='f1', name='a.txt', error='locked')], package=inc_pkg), 5, 'Changes waiting to be saved'),
            ('3', self.view([dict(id='f1', name='a.txt', error='gone')]), 3, 'No access to the backup place'),
            ('3 unreadable', self.view([dict(id='f1', name='a.txt', error='unreadable')]), 3,
             'The backup file is damaged or not this wallet’s'),
            ('4', self.view([ok, dict(id='f2', name='b.txt', error='no_access')]), 4, 'One of the places is not reachable'),
            ('5', self.view([dict(id='f1', name='a.txt')]), 5, 'Changes waiting to be saved'),
            ('6 nothing', self.view([]), 6, 'Backup only on this phone'),
            ('6 local No', self.view([dict(ok, local=True, synced=False)]), 6, 'Backup only on this phone'),
            ('8', self.view([ok]), 8, 'Channel backup written'),
            ('8 local Yes', self.view([dict(ok, local=True, synced=True)]), 8, 'Channel backup written'),
            ('8 before its verification (E2)', self.view([ok], verified=set()), 8, 'Checking the file…'),
            ('none', self.view([], package=Package(None, frozenset(), frozenset(), frozenset(), 0)), 0, ''),
        ]
        for name, v, number, title in cases:
            with self.subTest(name):
                self.assertEqual((number, title), (v.number, v.title))

    async def test_d11_only_the_phone_written_and_a_failure_is_3(self):
        v = self.view([dict(id='f1', name='a.txt', written_hash=H1.hex(), local=True, synced=False),
                       dict(id='f2', name='b.txt', error='gone')])
        self.assertEqual(3, v.number)

    async def test_the_lines_of_5_and_6(self):
        new = self.view([dict(id='f1', name='a.txt', written_ids=[])])
        self.assertIn('A new channel is not in the backup yet. The wallet will retry by itself.', new.lines)
        changed = self.view([dict(id='f1', name='a.txt', written_ids=[CID1.hex()], written_hash=H2.hex())])
        self.assertIn('The backup has changed and is not written yet. The wallet will retry by itself.', changed.lines)
        notsent = self.view([], manual=True)
        self.assertIn('The new channel has not been sent yet.', notsent.lines)
        self.assertEqual('share', notsent.buttons[0]['action'])
        sent = self.view([], manual=True, shared=[CID1])
        self.assertNotIn('The new channel has not been sent yet.', sent.lines)
        self.assertEqual('protect', sent.buttons[0]['action'])
        diverged = self.view([dict(id='f1', name='a.txt', error='diverged')])
        self.assertEqual((5, []), (diverged.number, diverged.buttons))  # Н2: no "View" in slice 1


class TestDotAndNotification(_Case):

    async def test_the_dot_and_the_event(self):  # Ц17, Ц18 (+ E5)
        events = []
        def on_incoming(wallet, cid, saved):
            events.append((cid, saved))
        register_callback(on_incoming, ['channel_backup_incoming'])
        self.addCleanup(unregister_callback, on_incoming)
        lw = self.alice()
        old_inc, _p = self.pair(lw, own=False, seed=b'\x07' * 32)  # incoming before the load: the baseline
        b = self.make(lw)
        await self.until(lambda: b.rounds_run >= 1)
        await asyncio.sleep(0.3)
        self.assertEqual(([], False), (events, self.store(lw)['dot']))
        new_inc, _p2 = self.pair(lw, own=False, seed=b'\x08' * 32)
        util.trigger_callback('channel', lw.wallet, new_inc)
        await self.until(lambda: events)
        self.assertEqual([(new_inc.channel_id, False)], events)  # no place: not saved
        self.assertTrue(self.store(lw)['dot'])
        b.dotSeen()
        self.assertFalse(self.store(lw)['dot'])
        # with a written place: saved
        path = self.file()
        self.add_place(lw, path)
        b.request_write(None)
        await self.written(lw, path)
        third, _p3 = self.pair(lw, own=False, seed=b'\x09' * 32)
        util.trigger_callback('channel', lw.wallet, third)
        await self.until(lambda: len(events) == 2)
        self.assertEqual((third.channel_id, True), events[1])
        self.assertFalse(self.store(lw)['dot'])

    async def test_the_texts_of_the_notification(self):  # Ц18 (design v1 §7 notif.*)
        w = types.SimpleNamespace(basename=lambda: 'wallet_1')
        self.assertEqual('Another node opened a channel to your wallet “wallet_1”. The channel backup is updated.',
                         IncomingChannelNotifier.text_for(w, True))
        self.assertEqual('Another node opened a channel to your wallet “wallet_1”. Its backup is not saved yet: open the '
                         'wallet.', IncomingChannelNotifier.text_for(w, False))

    async def test_unticking_the_last_place_raises_no_dot(self):  # Ц17
        lw = self.alice()
        self.pair(lw, own=False)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.setDraftManual(True)
        self.assertTrue(b.commitEdit())
        await self.until(lambda: b.rounds_run >= 2)
        await asyncio.sleep(0.3)
        self.assertEqual((6, False), (b.state_view().number, self.store(lw)['dot']))


class TestTheSheet(_Case):
    """Ц15 (Д6): a chosen file is read and classified at once; «Done» is blocked by a foreign one"""

    async def classify(self, b, path):
        b.beginEdit()
        b.documents.next_create = lambda name: qesaf.PlainDocuments.uri_for(path)
        b.addFile()
        await self.until(lambda: b._draft and not b._draft['places'][-1].get('checking'))
        return b._draft['places'][-1]

    async def test_the_kinds(self):
        lw = self.alice()
        self.pair(lw, own=True, seed=b'\x07' * 32)
        b = self.make(lw)
        empty = self.file('e.txt')
        p = await self.classify(b, empty)
        self.assertEqual((None, True), (p['error'], b.draftValid))
        b.cancelEdit()
        bob = wallet_from_text(self, ELECTRUM_WORDS, passphrase='bob')
        self.pair(bob, own=True, seed=b'\x08' * 32)
        foreign = self.file('f.txt', (bob.export_wallet_channel_backups(seq=1, node=bob.node_keypair.pubkey) + '\n').encode())
        before = sha(foreign)
        p = await self.classify(b, foreign)
        self.assertEqual(('unreadable', False, False), (p['error'], b.draftValid, b.commitEdit()))
        self.assertEqual(before, sha(foreign))
        b.cancelEdit()
        dev2 = self.alice()
        self.pair(dev2, own=True, seed=b'\x09' * 32)
        stranger = self.file('s.txt', (dev2.export_wallet_channel_backups(seq=1, node=dev2.node_keypair.pubkey) + '\n').encode())
        p = await self.classify(b, stranger)
        self.assertEqual(('diverged', True), (p['error'], b.draftValid))  # allowed: the writing stays stopped
        b.cancelEdit()
        b.beginEdit()
        b.documents.next_create = lambda name: None  # the system window cancelled
        b.addFile()
        self.assertEqual([], b._draft['places'])

    async def test_the_syncthing_question(self):
        lw = self.alice()
        self.pair(lw, own=True)
        docs = qesaf.PlainDocuments(self.dir, local=True)
        b = self.make(lw, docs)
        p = await self.classify(b, self.file('l.txt'))
        self.assertEqual((None, False), (p['synced'], b.draftValid))
        b.answerLocal(p['id'], True)
        self.assertTrue(b.draftValid)
        self.assertTrue(b.commitEdit())
        self.assertEqual((True, True), (self.place(lw, p['id'])['local'], self.place(lw, p['id'])['synced']))


class TestTheWalletHandsItToQml(_Case):
    """the emulator found it (run 1 of the device session): QEWallet.channelBackup declared with a type Qt does not know
    reached QML as `undefined` — no state row, no Settings item. The REAL QEWallet over a real mock wallet with an own
    channel, its property read by a real QQmlEngine binding: an object, its state 6 and its title"""

    async def test_the_property_in_qml(self):
        from PyQt6.QtQml import QQmlComponent, QQmlEngine
        from PyQt6.QtCore import QUrl
        from electrum.gui.qml.qewallet import QEWallet
        lw = self.alice()
        self.pair(lw, own=True)
        qw = QEWallet(lw.wallet)
        self.addCleanup(lambda: qw.channelBackup.stop() if qw.channelBackup else None)
        engine = QQmlEngine()
        engine.rootContext().setContextProperty('w', qw)
        c = QQmlComponent(engine)
        c.setData(b'import QtQuick\nQtObject {\n'
                  b'  property bool isObject: w.channelBackup !== undefined && w.channelBackup !== null\n'
                  b'  property int number: w.channelBackup ? w.channelBackup.stateNumber : -1\n'
                  b'  property string title: w.channelBackup ? w.channelBackup.state.title : ""\n'
                  b'  property bool chosen: w.channelBackup ? w.channelBackup.placeChosen : true\n}\n',
                  QUrl('scene.qml'))
        o = c.create()
        self.assertIsNotNone(o, c.errorString())
        QCoreApplication.processEvents()
        self.assertEqual((True, 6, 'Backup only on this phone', False),
                         (o.property('isObject'), o.property('number'), o.property('title'), o.property('chosen')))


class TestTheApi(_Case):

    async def test_place_chosen(self):  # Ц-API1
        lw = self.alice()
        b = self.make(lw, start=False)
        self.assertFalse(b.place_chosen())
        update_store(lw.wallet.db, lambda st: st.update(manual=True))
        self.assertTrue(b.place_chosen())
        update_store(lw.wallet.db, lambda st: st.update(manual=False))
        self.add_place(lw, self.file())
        self.assertTrue(b.place_chosen())

    async def test_request_write_per_place(self):  # Ц-API2
        lw = self.alice()
        own, _t = self.pair(lw, own=True)
        ok = self.file('ok.txt')
        self.add_place(lw, ok, pid='f1')
        self.add_place(lw, os.path.join(self.dir, 'missing.txt'), pid='f2')
        b = self.make(lw)
        r = b.request_write(None)
        res = await asyncio.wrap_future(r.done)
        self.assertEqual((True, PlaceResult(False, 'gone')), (res['f1'].ok, res['f2']))
        self.assertEqual(frozenset([own.channel_id]), r.package_ids)

    async def test_request_write_from_the_asyncio_thread_returns_at_once(self):  # Ц-API2 (E7 of the plan check v1)
        lw = self.alice()
        self.pair(lw, own=True)
        self.add_place(lw, self.file())
        b = self.make(lw)
        r = b.request_write(None)  # called on the loop's own thread
        self.assertFalse(r.done.done())  # it returned before the round ran
        await asyncio.wrap_future(r.done)

    async def test_the_documents(self):  # Ц-API3
        docs = qesaf.PlainDocuments(self.dir)
        got = []
        docs.create('x.txt', 'text/plain', got.append)
        docs.create('x.txt', 'text/plain', got.append)
        self.assertEqual(['x.txt', 'x (1).txt'], [docs.describe(u).name for u in got])
        docs.write_truncate(got[0], b'abc')
        self.assertEqual(b'abc', docs.read(got[0], 10))
        os.remove(qesaf.PlainDocuments.path_of(got[0]))
        with self.assertRaises(qesaf.DocumentGone):
            docs.write_truncate(got[0], b'abc')
        self.assertFalse(os.path.exists(qesaf.PlainDocuments.path_of(got[0])))  # never re-created
        opened = []
        docs.next_open = lambda: got[1]
        docs.open(['*/*'], opened.append)
        self.assertEqual([got[1]], opened)

    async def test_the_android_bridge_asks_the_system_windows(self):  # Ц-API3 (stand-ins of the Android classes)
        calls = []

        class Intent:
            ACTION_CREATE_DOCUMENT, ACTION_OPEN_DOCUMENT, CATEGORY_OPENABLE, EXTRA_TITLE = 'C', 'O', 'cat', 'title'
            FLAG_GRANT_READ_URI_PERMISSION, FLAG_GRANT_WRITE_URI_PERMISSION, FLAG_GRANT_PERSISTABLE_URI_PERMISSION = 1, 2, 64
            def __init__(self, action):
                self.action, self.extras, self.flags = action, {}, 0
            def addCategory(self, c): pass
            def setType(self, t): self.type = t
            def putExtra(self, k, v): self.extras[k] = v
            def addFlags(self, f): self.flags |= f

        class Resolver:
            def takePersistableUriPermission(self, uri, flags): calls.append(('take', uri, flags))
            def releasePersistableUriPermission(self, uri, flags): calls.append(('release', uri, flags))

        activity = types.SimpleNamespace(
            startActivityForResult=lambda intent, code: calls.append(('start', intent.action, intent.flags, code)),
            getContentResolver=lambda: Resolver())
        docs = qesaf.AndroidDocuments.__new__(qesaf.AndroidDocuments)
        docs._activity, docs._Intent, docs._String = activity, Intent, str
        docs._Uri = types.SimpleNamespace(parse=lambda s: s)
        docs._bridge, docs._pending, docs._bound, docs._lock = None, {}, True, threading.Lock()
        docs.create('n.txt', 'text/plain', lambda uri: None)
        docs.open(['*/*'], lambda uri: None, writable=False)
        docs.persist('content://x/1')
        docs.release('content://x/1')
        self.assertEqual([('start', 'C', 1 | 64 | 2, qesaf.AndroidDocuments.REQUEST_CODE_CREATE),
                          ('start', 'O', 1 | 64, qesaf.AndroidDocuments.REQUEST_CODE_OPEN),
                          ('take', 'content://x/1', 3), ('release', 'content://x/1', 3)], calls)

    async def test_the_db_key(self):  # Ц-API4
        lw = self.alice()
        self.assertIsNone(lw.wallet.db.get(STORE_KEY))
        self.assertEqual(cbm.default_store(), load_store(lw.wallet.db))  # a db without the key
        mark_restore_pending(lw.wallet.db)
        set_gate(lw.wallet.db, CID1, 1764337920)
        note_imported_package_seq(lw.wallet.db, 4)
        clear_gate(lw.wallet.db, CID2)
        self.assertEqual({'version': 1, 'places': [], 'manual': False, 'shared_ids': [], 'shared_ts': None,
                          'gone_ids': [], 'package_seq': 4, 'gate': {CID1.hex(): {'since': 1764337920}},
                          'restore': 'pending', 'dot': False}, dict(lw.wallet.db.get(STORE_KEY)))

    async def test_two_writers_of_the_key_both_land(self):  # Ц-API4 (E6 of the re-check)
        lw = self.alice()
        db = lw.wallet.db
        inside, t2_returned = threading.Event(), threading.Event()

        def slow(st):
            st['gate'][CID1.hex()] = {'since': 1}
            inside.set()
            t2_returned.wait(1.0)  # a hang guard: with the db lock held, thread 2 cannot return meanwhile

        def second():
            inside.wait(5)
            set_gate(db, CID2, 2)
            t2_returned.set()
        t1 = threading.Thread(target=lambda: update_store(db, slow))
        t2 = threading.Thread(target=second)
        t1.start(); t2.start(); t1.join(10); t2.join(10)
        self.assertEqual({CID1.hex(), CID2.hex()}, set(load_store(db)['gate']))

    async def test_no_write_after_the_wallet_stopped(self):  # Ц23 (E3 of the re-check)
        lw = self.alice()
        db = lw.wallet.db
        b = self.make(lw, start=False)
        held = {'wallet': lw.wallet}
        b._daemon_lookup = lambda: types.SimpleNamespace(get_wallet=lambda path: held['wallet'])
        b._path = '/x/wallet_1'
        b._update(lambda st: st.update(dot=True))
        held['wallet'] = None  # the daemon popped it (a delete or a rename), its Lightning still stopping
        saves = []
        with mock.patch.object(lw.wallet, 'save_db', lambda: saves.append(1)):
            with self.assertRaises(WalletStopped):
                b._update(lambda st: st.update(dot=False))
        self.assertEqual(([], True), (saves, load_store(db)['dot']))

    async def test_a_deleted_wallet_file_does_not_come_back(self):  # Ц23 (E3): a held Lightning stop
        from .. import restore_wallet_from_text__for_unittest
        from ..channel_backup_helpers import AnyKeystoreFactory, _config, _finish
        config = _config(self, self.TEST_ANCHOR_CHANNELS)
        wpath = os.path.join(self.dir, 'wallet_file')
        wallet = restore_wallet_from_text__for_unittest(ELECTRUM_WORDS, path=wpath, passphrase='alice', config=config,
                                                       wallet_factory=AnyKeystoreFactory)['wallet']
        lw = _finish(self, wallet, config, None)
        self.pair(lw, own=True)
        place = self.file()
        self.add_place(lw, place)
        held = {'wallet': wallet}
        b = self.make(lw, start=False, daemon_lookup=lambda: types.SimpleNamespace(get_wallet=lambda p: held['wallet']))
        b._path = wallet.storage.path
        held['wallet'] = None  # delete: popped from the daemon, lnworker not None yet (its stop held > 5 s)
        os.remove(wallet.storage.path)
        b.start()
        await asyncio.sleep(1.5)
        self.assertFalse(os.path.exists(wpath))
        self.assertEqual(b'', open(place, 'rb').read())

    async def test_stop_all_ends_every_thread_within_one_deadline(self):  # Ц23 (E4)
        class Hanging(qesaf.PlainDocuments):
            def read(self, uri, max_bytes):
                threading.Event().wait(30)
        lw = self.alice()
        self.pair(lw, own=True)
        self.add_place(lw, self.file())
        b = self.make(lw, Hanging(self.dir))
        await self.until(lambda: 'f1' in b._writers)
        await asyncio.sleep(0.2)
        threads = b.threads()
        t0 = time.monotonic()
        QEChannelBackup.stop_all(deadline=3.0)
        self.assertEqual([], [t.name for t in threads if t.is_alive()])
        self.assertLess(time.monotonic() - t0, 10)  # a hang guard
