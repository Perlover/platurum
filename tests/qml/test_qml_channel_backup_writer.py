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
from electrum.lnutil import (channel_backup_body, decrypt_channel_backup_package_with_tail, ImportedChannelBackupStorage,
                             ChannelStateRecord)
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
from .qt_util import create_qcoreapplication, delete_qobject, receive_incoming_tx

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
        b.quiet = b.quiet_away = 0  # BR-794: the wait for calm is measured in test_qml_calm_copy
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

    def complete_package(self, lw, path):
        """the package the file holds, or None while it holds none: write_truncate empties the file before it writes,
        so a read in that moment finds no package («missing or invalid magic bytes»)"""
        try:
            return self.records_in(lw, path)
        except Exception:
            return None

    async def package_when(self, lw, path, cond=lambda pkg: True, timeout=15.0):
        """the package of ONE complete read of the file for which `cond` holds. A second read after a wait may meet the next
        write, which empties the file first (BR-653). A hang guard: the last complete read when cond never held"""
        seen = {}

        def look():
            pkg = self.complete_package(lw, path)
            if pkg is None:
                return False
            seen['pkg'] = pkg
            return cond(pkg)
        await self.until(look, timeout=timeout)
        self.assertIn('pkg', seen, 'the file never held a complete package')
        return seen['pkg']

    async def rewritten(self, lw, path, old_sha):
        """a hang guard: wait until the file holds a COMPLETE package other than old_sha (a wait for «the file differs»
        alone can end on the empty moment of the write)"""
        await self.until(lambda: sha(path) != old_sha and self.complete_package(lw, path) is not None)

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

    async def test_r7_a_payment_rewrites_a_close_does_not(self):  # Ц8
        # track state-write (plan v2 §6 expected red 2): a payment changes the channel's state record (BR-267), so it
        # rewrites the file once; a close that keeps the same (ctn, kind) pair does not
        lw = self.alice()
        mine, theirs = self.pair(lw, own=True)
        # a second channel (review B F11): a close that dropped `mine` would leave a non-empty package, which is written
        self.pair(lw, own=True, seed=b'\x08' * 32)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        before = (sha(path), os.stat(path).st_mtime_ns)
        pay_alice_to_bob(mine, theirs, b'\x01' * 32)  # its HTLC stays in flight: the channel is not calm, ctn 1
        util.trigger_callback('channel', lw.wallet, mine)
        await self.rewritten(lw, path, before[0])
        await self.until(lambda: self.place(lw)['written_hash'] == b.package().hash.hex())
        states = {ChannelStateRecord.from_bytes(r).channel_id: ChannelStateRecord.from_bytes(r)
                  for r in self.records_in(lw, path).states}
        self.assertEqual(('stale', 1), (states[mine.channel_id].kind, states[mine.channel_id].ctn))
        after = (sha(path), os.stat(path).st_mtime_ns)
        rounds = b.rounds_run
        mine._state = ChannelState.CLOSING
        util.trigger_callback('channel', lw.wallet, mine)
        await self.until(lambda: b.rounds_run > rounds)
        await asyncio.sleep(0.3)
        self.assertGreater(b.rounds_run, rounds)  # a round ran after the event
        self.assertEqual(after, (sha(path), os.stat(path).st_mtime_ns))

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
        await self.rewritten(lw, path, first)
        hosts = {ImportedChannelBackupStorage.from_bytes(r).host for r in self.records_in(lw, path).records}
        self.assertIn('10.9.8.7', hosts)
        second = sha(path)
        b_chan._state = ChannelState.REDEEMED
        util.trigger_callback('channel', lw.wallet, b_chan)
        await self.rewritten(lw, path, second)
        ids = {ImportedChannelBackupStorage.from_bytes(r).channel_id() for r in self.records_in(lw, path).records}
        self.assertEqual({a.channel_id}, ids)
        # track restore-lightning (plan v2 Р15.3, edit E2): REDEEMED that the wallet did not see finish (no closing
        # mined, no funding inputs to prove a double spend) is no tombstone ...
        self.assertNotIn(b_chan.channel_id.hex(), self.store(lw)['gone_ids'])
        self.assertEqual(frozenset(), self.records_in(lw, path).gone)
        # ... and once its closing is mined it is one: in gone_ids, and the file is written again with it (TLV 3)
        third = sha(path)
        b_chan.storage['closing_height'] = ('cc' * 32, 105, None)
        util.trigger_callback('channel', lw.wallet, b_chan)
        await self.rewritten(lw, path, third)
        self.assertIn(b_chan.channel_id.hex(), self.store(lw)['gone_ids'])  # E7: from the facts of the round
        self.assertEqual(frozenset([b_chan.channel_id]), self.records_in(lw, path).gone)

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
        await self.until(lambda: self.complete_package(lw, path) is not None)  # not in the empty moment of a write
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
            # BR-470 (track backup-honest, plan v2 D4): the file in quotes and the date of the last case, formatted here
            mark = time.strftime('%Y-%m-%d %H:%M', time.localtime(int(self.place(lw)['rollbacks'][-1])))
            line = (f'The sync app returned an older copy of “backup.txt” ({mark}). If this keeps happening, check that the '
                    'sync app finishes uploading and does not bring back old versions.')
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
        await self.rewritten(lw, path, before)
        ids = {ImportedChannelBackupStorage.from_bytes(r).channel_id() for r in self.records_in(lw, path).records}
        self.assertIn(rec_chan.channel_id, ids)
        self.assertEqual([], [e for e in events if e[0] is lw.wallet])
        # a hand removal of that record: channels_updated alone again → rewritten without it
        second = sha(path)
        lw.remove_channel_backup(rec_chan.channel_id)
        await self.rewritten(lw, path, second)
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
        # track restore-lightning (plan v2 Р11, acceptance 12): «View» of a stopped place leads to the restore page
        self.assertEqual((5, [{'action': 'found', 'text': 'View', 'place': 'f1'}]), (diverged.number, diverged.buttons))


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
        # deleted like every QEWallet a cell makes (cleanups run last-in first-out): a QEWallet left alive keeps its
        # wallet in memory until the garbage collector comes — it and its record hold each other until Qt destroys it
        # (UndoneWhenGone) — and tests/test_daemon.py's GC cell, later in the same process, counts that wallet
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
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
        b.io_stall = 60.0
        await asyncio.sleep(0.2)
        threads = b.threads()
        t0 = time.monotonic()
        # its read hangs: 3 s of waiting for what is under way (BR-794), the rest of the 5 s for the joins; as in the app, not on the
        # thread of the asyncio loop, which the round of the quit needs
        await asyncio.to_thread(QEChannelBackup.stop_all)
        self.assertEqual([], [t.name for t in threads if t.is_alive()])
        self.assertLess(time.monotonic() - t0, 10)  # a hang guard


# ------------------------------------------------------------------------------------------------- fix round 1

def _kind(exc) -> str:
    return {qesaf.DocumentGone: 'gone', qesaf.DocumentNoAccess: 'no_access',
            qesaf.DocumentIOError: 'io'}.get(type(exc), type(exc).__name__)


class TestTheReviewsRound1(_Case):
    """the fix round 1 of the cold reviews (A and B): each case was red on the reviewed tip 3201d9342 (or under the
    break the review named) by its assertion"""

    async def test_a_failed_read_never_becomes_a_write(self):  # item 4 (B F4, its p3): the judge before EVERY write
        class ReadFails(qesaf.PlainDocuments):
            def read(self, uri, max_bytes):
                raise qesaf.DocumentIOError('the provider does not answer the read')
        lw = self.alice()
        self.pair(lw, own=True, seed=b'\x07' * 32)
        dev2 = self.alice()
        self.pair(dev2, own=True, seed=b'\x08' * 32)
        note_imported_package_seq(dev2.wallet.db, 20)
        path = self.file('shared.txt', (dev2.export_wallet_channel_backups(seq=21, node=dev2.node_keypair.pubkey)
                                        + '\n').encode())
        before = sha(path)
        self.add_place(lw, path)
        self.make(lw, ReadFails(self.dir))
        await self.until(lambda: self.place(lw)['error'] is not None)
        await asyncio.sleep(0.5)
        self.assertEqual(('io', before), (self.place(lw)['error'], sha(path)))

    async def test_an_imported_record_stays_until_redeemed(self):  # item 5 (A N2 = B F5, its p7)
        lw = self.alice()
        self.pair(lw, own=True, seed=b'\x07' * 32)
        old_phone = self.alice()
        old_chan, _t = self.pair(old_phone, own=True, seed=b'\x09' * 32)
        cid = old_chan.channel_id
        lw.import_channel_backups(old_phone.export_channel_backups([cid]))
        cb = lw.channel_backups[cid]
        seen = {}
        for state in (ChannelState.OPEN, ChannelState.CLOSING, ChannelState.FORCE_CLOSING, ChannelState.CLOSED):
            cb._state = state
            seen[state.name] = cid in dict(lw.wallet_channel_backup_records())
        cb._state = ChannelState.REDEEMED
        seen['REDEEMED'] = cid in dict(lw.wallet_channel_backup_records())
        self.assertEqual({'OPEN': True, 'CLOSING': True, 'FORCE_CLOSING': True, 'CLOSED': True, 'REDEEMED': False}, seen)
        # through the writer: a force-closed, not yet swept, import keeps the file; REDEEMED rewrites it without it
        cb._state = ChannelState.FORCE_CLOSING
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)

        def ids_in_file():
            return {ImportedChannelBackupStorage.from_bytes(r).channel_id() for r in self.records_in(lw, path).records}
        in_first = cid in ids_in_file()
        before = sha(path)
        rounds = b.rounds_run
        cb._state = ChannelState.CLOSED
        util.trigger_callback('channel', lw.wallet, cb)
        await self.until(lambda: b.rounds_run > rounds)
        await asyncio.sleep(0.3)
        closed_kept = sha(path) == before
        cb._state = ChannelState.REDEEMED
        util.trigger_callback('channel', lw.wallet, cb)
        # one read per look, a complete package only (not the empty moment of a write)
        await self.until(lambda: (pkg := self.complete_package(lw, path)) is not None and
                         cid not in {ImportedChannelBackupStorage.from_bytes(r).channel_id() for r in pkg.records})
        # track restore-lightning (plan v2 Р15.2, edit E2): set REDEEMED by hand, with no closing seen mined — no tombstone
        self.assertEqual((True, True, False, False),
                         (in_first, closed_kept, cid in ids_in_file(), cid.hex() in self.store(lw)['gone_ids']))
        # its closing mined: the listener's tombstone, and the file carries it
        without = sha(path)
        cb.storage['closing_height'] = ('dd' * 32, 120, None)
        util.trigger_callback('channel', lw.wallet, cb)
        await self.rewritten(lw, path, without)
        self.assertEqual((True, frozenset([cid])),
                         (cid.hex() in self.store(lw)['gone_ids'], self.records_in(lw, path).gone))

    async def test_in_state_3_the_dot_does_not_come_back_by_itself(self):  # item 6 (B F6 = A N3, its p5)
        lw = self.alice()
        mine, _theirs = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        os.remove(path)
        self.pair(lw, own=True, seed=b'\x08' * 32)
        util.trigger_callback('channels_updated', lw.wallet)
        await self.until(lambda: self.place(lw)['error'] == 'gone')
        await self.until(lambda: self.store(lw)['dot'])
        first = (b.state_view().number, self.store(lw)['dot'])
        b.dotSeen()
        rounds = b.rounds_run
        util.trigger_callback('channel', lw.wallet, mine)   # a payment: nothing new for the backup
        await self.until(lambda: b.rounds_run > rounds)
        await asyncio.sleep(0.4)
        self.assertEqual(((3, True), False), (first, self.store(lw)['dot']))

    async def test_in_state_4_the_dot_is_raised_once(self):  # item 7 (design v2 §4, §6 E5; the coordinator's decision)
        lw = self.alice()
        mine, _theirs = self.pair(lw, own=True)
        p1, p2 = self.file('one.txt'), self.file('two.txt')
        self.add_place(lw, p1, pid='f1')
        self.add_place(lw, p2, pid='f2')
        b = self.make(lw)
        await self.written(lw, p1, 'f1')
        await self.written(lw, p2, 'f2')
        os.remove(p1)
        self.pair(lw, own=True, seed=b'\x08' * 32)  # the package changes: both places are written again
        util.trigger_callback('channels_updated', lw.wallet)
        await self.until(lambda: self.place(lw, 'f1')['error'] == 'gone')
        await self.until(lambda: self.store(lw)['dot'], timeout=3)
        first = (b.state_view().number, self.store(lw)['dot'])
        b.dotSeen()
        rounds = b.rounds_run
        util.trigger_callback('channel', lw.wallet, mine)
        await self.until(lambda: b.rounds_run > rounds)
        await asyncio.sleep(0.4)
        self.assertEqual(((4, True), False), (first, self.store(lw)['dot']))

    async def test_the_coordinator_outlives_a_failure_outside_a_round(self):  # item 8 (A N6)
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw, start=False)
        real, calls = b._next_wake, []

        def flaky():
            calls.append(1)
            if len(calls) == 1:  # what a writer thread resizing the retry dict mid-iteration raises
                raise RuntimeError('dictionary changed size during iteration')
            return real()
        b._next_wake = flaky
        b.start()
        await self.until(lambda: self.place(lw)['written_hash'] is not None, timeout=5)
        self.assertEqual((True, True), (b._coordinator.is_alive(), self.place(lw)['written_hash'] is not None))

    async def test_the_module_writers_keep_the_stop_guard(self):  # item 9 (A N7; E3 of the re-check)
        lw = self.alice()
        db = lw.wallet.db
        saves = []
        stopped = []
        held = {'wallet': lw.wallet}
        daemon = types.SimpleNamespace(get_wallet=lambda path: held['wallet'])
        writers = [lambda: set_gate(db, CID1, 5, wallet=lw.wallet), lambda: clear_gate(db, CID2, wallet=lw.wallet),
                   lambda: mark_restore_pending(db, wallet=lw.wallet),
                   lambda: note_imported_package_seq(db, 9, wallet=lw.wallet)]
        with mock.patch.object(cbm, '_default_daemon', lambda: daemon, create=True), \
                mock.patch.object(lw.wallet, 'storage', types.SimpleNamespace(path='/x/wallet_1'), create=True), \
                mock.patch.object(lw.wallet, 'save_db', lambda: saves.append(1)):
            set_gate(db, CID2, 4, wallet=lw.wallet)  # the daemon holds it: written and saved
            held['wallet'] = None  # a delete or a rename popped it from the daemon, its Lightning still stopping
            for w in writers:
                try:
                    w()
                    stopped.append(False)
                except WalletStopped:
                    stopped.append(True)
        st = load_store(db)
        self.assertEqual(([True] * 4, [1], {CID2.hex()}, None, 0),
                         (stopped, saves, set(st['gate']), st['restore'], st['package_seq']))

    async def test_the_channel_page_row_before_the_check(self):  # item 10 (B F7, its p6; edit E2)
        lw = self.alice()
        own, _t = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        after_write = b.detailsFor(own.channel_id.hex())
        b.stop(join=3)
        b2 = self.make(lw, start=False)  # a new process over the same db: no verification yet
        self.assertTrue(after_write.startswith('In the channel backup · backup.txt'), after_write)
        self.assertEqual('Checking the file…', b2.detailsFor(own.channel_id.hex()))

    async def test_the_same_document_twice_is_one_place(self):  # A N9 (the coordinator: only if one line)
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        b.beginEdit()
        b.documents.next_create = lambda name: qesaf.PlainDocuments.uri_for(path)
        b.addFile()
        await asyncio.sleep(0.3)
        self.assertEqual(['f1'], [p['id'] for p in b._draft['places']])

    async def test_state_2_names_what_happens_to_the_place(self):  # item 13 (B F8, its p4)
        cid = b'\x01' * 32
        pkg = Package(b'\x11' * 32, frozenset([cid]), frozenset([cid]), frozenset(), 1)
        got = {}
        for err in ('io', 'timeout', 'gone', 'no_access', 'unreadable', 'other_node', 'diverged', 'second_device'):
            store = cbm.default_store()
            store['places'] = [dict(cbm.PLACE_DEFAULTS, id='f1', name='a.txt', error=err)]
            v = backup_state(store, pkg, nokeys=False, verified=set(), locked=False, node_alias=lambda c: 'N')
            got[err] = (v.number, v.lines[1], [x['action'] for x in v.buttons])
        retry = 'a.txt: no access · the wallet will retry'
        gone = 'a.txt: the file was not found or is no longer allowed. New changes are only on this phone.'
        self.assertEqual({
            'io': (2, retry, ['retry', 'share']),
            'timeout': (2, retry, ['retry', 'share']),
            'gone': (2, gone, ['choose', 'share']),
            'no_access': (2, gone, ['choose', 'share']),
            'unreadable': (2, 'a.txt: this wallet cannot open the file, so it does not overwrite it by itself.',
                           ['rewrite', 'share']),
            'other_node': (2, 'a.txt is written by the Lightning node of another device with the same seed. The wallet '
                              'does not overwrite it: choose another file.', ['choose', 'share']),
            'diverged': (2, 'The backup place holds channels this wallet does not have. Writing is stopped so as not '
                            'to erase them.', ['share']),
            'second_device': (2, 'Another device with this wallet writes to a.txt. Nothing is overwritten. Its channels '
                                 'can be added with “Get your Lightning funds back”.', ['share']),
        }, got)


    # --- fix round 2 (review B2): the Settings draft's carry-over of held places, the sheet's «Done» rule ---

    async def test_a_file_still_being_read_survives_another_change_on_the_page(self):  # F-B2-2 (B2's p9)
        """Settings → «Add another file» → a provider that answers the read slowly; meanwhile «Share manually»
        (commitIfValid commits it and begins the draft again). The file read afterwards still becomes a place, nothing
        is released"""
        gate = threading.Event()

        class SlowRead(qesaf.PlainDocuments):
            slow_uri = None

            def read(self, uri, max_bytes):
                if uri == self.slow_uri:
                    gate.wait(10)
                return super().read(uri, max_bytes)
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        docs = SlowRead(self.dir)
        b = self.make(lw, docs)
        await self.written(lw, path)
        b.beginEdit()
        good = self.file('cloud.txt')
        docs.slow_uri = qesaf.PlainDocuments.uri_for(good)
        docs.next_create = lambda name: docs.slow_uri
        b.addFile()
        rows_reading = [(r['id'], r['checking']) for r in b.draftPlaces]
        b.setDraftManual(True)                              # «Share manually»: onToggled
        b.commitIfValid()
        rows_mid = [r['id'] for r in b.draftPlaces]
        gate.set()
        await self.until(lambda: all(not p.get('checking') for p in b._draft['places']))
        for _i in range(25):
            QCoreApplication.processEvents()
            await asyncio.sleep(0.02)
        b.commitIfValid()                                   # onClassified
        st = self.store(lw)
        got = (rows_reading, rows_mid, [p['id'] for p in st['places']], st['manual'],
               [os.path.basename(u) for u in docs.released])
        self.assertEqual(([('f1', False), ('f2', True)], ['f1', 'f2'], ['f1', 'f2'], True, []), got)

    async def test_a_refused_file_keeps_its_row_and_is_released_on_leaving(self):  # F-B2-2 (B2's p9b)
        """Settings → «Add another file» → another wallet's file: its row says why; «Share manually» (a commit, a new
        draft) keeps that row with its reason; leaving the page releases its permission"""
        lw = self.alice()
        self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        docs = qesaf.PlainDocuments(self.dir)
        b = self.make(lw, docs)
        await self.written(lw, path)
        b.beginEdit()
        foreign = self.file('foreign.txt', b'not a channel backup\n')
        docs.next_create = lambda name: qesaf.PlainDocuments.uri_for(foreign)
        b.addFile()
        await self.until(lambda: not b._draft['places'][-1].get('checking'))
        b.commitIfValid()                                   # onClassified (nothing to apply)
        b.setDraftManual(True)
        b.commitIfValid()                                   # «Share manually»
        rows = [(r['id'], r['status'][:44]) for r in b.draftPlaces]
        b.cancelEdit()
        st = self.store(lw)
        got = (rows, [p['id'] for p in st['places']], st['manual'], [os.path.basename(u) for u in docs.released],
               sorted(os.path.basename(u) for u in docs.persisted))
        self.assertEqual(([rows[0], ('f2', 'This file holds the backup of another wallet')],
                          ['f1'], True, ['foreign.txt'], []), got)

    async def test_the_sheet_s_done_is_held_only_by_a_new_foreign_file(self):  # N-B2-3 (fix round 1, item 2)
        """the sheet: an EXISTING place another wallet wrote does not hold «Done» back; a NEW file of another wallet
        does"""
        lw = self.alice()
        self.pair(lw, own=True)
        bad = self.file('bad.txt', b'not a backup\n')
        self.add_place(lw, bad)
        docs = qesaf.PlainDocuments(self.dir)
        b = self.make(lw, docs)
        await self.until(lambda: self.place(lw)['error'] == 'unreadable')
        b.beginEdit()                                       # ChannelBackupSheet Component.onCompleted
        good = self.file('good.txt')
        docs.next_create = lambda name: qesaf.PlainDocuments.uri_for(good)
        b.addFile()
        await self.until(lambda: not b._draft['places'][-1].get('checking'))
        with_existing_bad = b.draftValid
        foreign = self.file('foreign.txt', b'not a channel backup either\n')
        docs.next_create = lambda name: qesaf.PlainDocuments.uri_for(foreign)
        b.addFile()
        await self.until(lambda: not b._draft['places'][-1].get('checking'))
        with_new_foreign = b.draftValid
        b.removeDraftPlace(b._draft['places'][-1]['id'])   # the user unticks the refused file
        done = b.commitEdit()                               # «Done»
        self.assertEqual((True, False, True, ['bad.txt', 'good.txt']),
                         (with_existing_bad, with_new_foreign, done, [p['name'] for p in self.store(lw)['places']]))


class _JavaError(Exception):
    """what jnius raises for a Java exception: its class name in `classname`"""
    def __init__(self, classname, msg=''):
        super().__init__(msg)
        self.classname = classname


class TestTheAndroidDocuments(_Case):
    """AndroidDocuments over a stand-in of the Android objects it calls (the resolver, the descriptor): items 3 and 11 of
    the fix round 1. What Android itself does with them is measured on the emulator (the report of the round)."""

    def docs(self, resolver):
        docs = qesaf.AndroidDocuments.__new__(qesaf.AndroidDocuments)
        docs._activity = types.SimpleNamespace(getContentResolver=lambda: resolver)
        docs._Uri = types.SimpleNamespace(parse=lambda s: s)
        docs._String = str
        docs._autoclass = lambda name: types.SimpleNamespace(DISPLAY_NAME='_display_name')
        return docs

    async def test_the_descriptor_is_closed_not_detached(self):  # item 3 (A N1 = B F3)
        path = self.file('doc.txt', b'old bytes that are longer')
        calls = []

        class Pfd:
            def __init__(self, fd, close_error=None):
                self.fd, self.close_error = fd, close_error
            def getFd(self):
                return self.fd
            def detachFd(self):
                calls.append('detach')
                return self.fd
            def close(self):
                calls.append('close')
                os.close(self.fd)
                if self.close_error:
                    raise _JavaError('java.io.IOException', self.close_error)
            def closeWithError(self, msg):
                calls.append('closeWithError')
                os.close(self.fd)

        class Resolver:
            close_error = None
            def openFileDescriptor(self, uri, mode):
                calls.append(mode)
                flags = os.O_RDONLY if mode == 'r' else os.O_WRONLY | os.O_TRUNC
                return Pfd(os.open(path, flags), self.close_error)

        resolver = Resolver()
        docs = self.docs(resolver)
        docs.write_truncate('content://p/doc', b'new')
        written = (list(calls), open(path, 'rb').read())
        calls.clear()
        data = docs.read('content://p/doc', 100)
        read = (list(calls), data)
        calls.clear()
        resolver.close_error = 'the provider refused the upload'
        try:
            docs.write_truncate('content://p/doc', b'again')
            refused = 'written'
        except qesaf.DocumentError as e:
            refused = _kind(e)
        self.assertEqual(((['wt', 'close'], b'new'), (['r', 'close'], b'new'), (['wt', 'close'], 'io')),
                         (written, read, (calls, refused)))

    async def test_the_provider_s_label_reaches_the_place(self):  # BR-429 (track backup-texts-batch)
        """pyjnius turns the CharSequence that PackageItemInfo.loadLabel returns into a Python str: describe() names
        that label as the provider of the chosen document (the place's second line and its «Where»); a label still
        handed over as a Java object is asked for its string"""
        class Cursor:
            def moveToFirst(self): return True
            def getString(self, i): return 'backup.txt'
            def close(self): pass

        class Resolver:
            def query(self, uri, projection, a, b, c): return Cursor()

        class JavaLabel:
            def toString(self): return 'Drive'

        asked = []
        got = []
        for label in ('Nextcloud', JavaLabel()):
            info = types.SimpleNamespace(loadLabel=lambda pm, label=label: label)
            pm = types.SimpleNamespace(resolveContentProvider=lambda authority, flags: asked.append(authority) or info)
            docs = self.docs(Resolver())
            docs._activity.getPackageManager = lambda: pm
            d = docs.describe('content://org.nextcloud.documents/document/backup.txt')
            got.append((d.name, d.provider, d.local))
        self.assertEqual((['org.nextcloud.documents'] * 2, [('backup.txt', 'Nextcloud', False), ('backup.txt', 'Drive', False)]),
                         (asked, got))

    async def test_a_document_not_found_is_decided_by_the_evidence(self):  # item 11 (B F9)
        class Perm:
            def __init__(self, uri): self.uri = uri
            def getUri(self): return types.SimpleNamespace(equals=lambda other: other == self.uri)
            def isWritePermission(self): return True
            def isReadPermission(self): return True

        class Cursor:
            def __init__(self, rows): self.rows = rows
            def moveToFirst(self): return self.rows > 0
            def close(self): pass

        class Resolver:
            def __init__(self, held, listed): self.held, self.listed = held, listed
            def openFileDescriptor(self, uri, mode):
                raise _JavaError('java.io.FileNotFoundException', 'the provider could not open it')
            def getPersistedUriPermissions(self):
                return types.SimpleNamespace(toArray=lambda: [Perm('content://p/doc')] if self.held else [])
            def query(self, uri, projection, a, b, c):
                if self.listed == 'raises':
                    raise _JavaError('java.lang.IllegalStateException', 'the provider is not running')
                return Cursor(1) if self.listed else None

        got, marks = {}, {}
        for name, held, listed in (('a passing failure', True, True), ('the document is gone', True, False),
                                   ('the permission is gone', False, True), ('the provider is down', True, 'raises')):
            docs = self.docs(Resolver(held, listed))
            for op, call in (('write', lambda: docs.write_truncate('content://p/doc', b'x')),
                             ('read', lambda: docs.read('content://p/doc', 10))):
                try:
                    call()
                    got[(name, op)] = 'ok'
                except qesaf.DocumentError as e:
                    got[(name, op)] = _kind(e)
                    marks[name] = (getattr(e, 'unconfirmed', False), getattr(e, 'unanswered', False))
        self.assertEqual({('a passing failure', 'write'): 'io', ('a passing failure', 'read'): 'io',
                          ('the document is gone', 'write'): 'gone', ('the document is gone', 'read'): 'gone',
                          ('the permission is gone', 'write'): 'no_access', ('the permission is gone', 'read'): 'no_access',
                          ('the provider is down', 'write'): 'io', ('the provider is down', 'read'): 'io'}, got)
        # BR-725 (track copy-heals, plan v2 D2): (gone, but not confirmed yet; the provider said nothing) — the writer decides when
        self.assertEqual({'a passing failure': (False, False), 'the document is gone': (True, False),
                          'the permission is gone': (False, False), 'the provider is down': (False, True)}, marks)


# ------------------------------------------------------------------------------------------------- track open-gate

from electrum.gui.qml import qechannelgate as gm
from electrum.gui.qml.qechannelgate import QEChannelGate, ChannelOpeningCancelled, GateStopped


class _Docs(qesaf.PlainDocuments):
    """plain documents with switches: a write that hangs until released, a write that fails, and a log of writes"""

    def __init__(self, root, log=None):
        super().__init__(root)
        self.log = log if log is not None else []
        self.hang = threading.Event()
        self.hang.set()
        self.fail = set()  # file names whose write raises DocumentNoAccess

    def write_truncate(self, uri, data):
        name = os.path.basename(self.path_of(uri))
        self.hang.wait(30)
        if name in self.fail:
            raise qesaf.DocumentNoAccess('gone')
        super().write_truncate(uri, data)
        self.log.append('write:' + name)


class TestTheOpenGate(_Case):
    """track open-gate (plan v2 + edits E1-E3): an own opening of the Android window waits for the backup of its channel.
    The real QEChannelGate over the real QEChannelBackup (plain files); the core's ONE end of a held opening
    (lnworker.finish_held_opening, measured on the toy server in tests/test_lnwallet.py) is replaced by a recorder:
    'broadcast' / 'cancel' / 'refused' are the calls the gate made. Waits are hang guards; every assertion reads the
    recorder, the store or the gate's view."""

    def recorder(self, lw, log, *, ok=True):
        async def finish(c, *, send, mark_sent=None):
            if send:
                if not ok:
                    log.append('refused')
                    return False
                if mark_sent is not None:
                    mark_sent()
                log.append('broadcast')
                return True
            log.append('cancel')
            return True
        lw.finish_held_opening = finish

    def gate(self, lw, b, wait):
        g = QEChannelGate(lw.wallet, b)
        g.gate_wait = wait
        self.addCleanup(g.stop)
        return g

    async def opening(self, lw, *, places=('backup.txt',), manual=False, wait=0.4, ok=True):
        """the wallet is loaded (its backup's first round ran), then the channel of a new own opening arrives (OPENING,
        as the core leaves it after funding_signed)"""
        log = []
        for i, name in enumerate(places):
            self.add_place(lw, self.file(name), pid=f'f{i + 1}')
        if manual:
            update_store(lw.wallet.db, lambda st: st.update(manual=True))
        docs = _Docs(self.dir, log)
        b = self.make(lw, docs)
        await self.until(lambda: b.rounds_run >= 1 and b._first_round_done)
        g = self.gate(lw, b, wait)
        chan, _t = self.pair(lw, own=True)
        chan.set_state(ChannelState.OPENING, force=True)
        real_save = lw.wallet.save_db

        def save_db():
            mark = load_store(lw.wallet.db)['gate'].get(chan.channel_id.hex())
            log.append('save_db(sent)' if mark and mark.get('sent') else 'save_db(gate)' if mark else 'save_db')
            real_save()
        lw.wallet.save_db = save_db
        self.recorder(lw, log, ok=ok)
        return chan, b, g, docs, log

    def ends(self, log):
        return [x for x in log if x in ('broadcast', 'cancel', 'refused')]

    async def live(self, g, chan):
        """the core's calls of a live opening: begin, then hold as a task, end() as the core's `finally`"""
        g.begin(chan)

        async def run():
            try:
                await g.hold(chan, None)
            finally:
                g.end(chan)
        return asyncio.ensure_future(run())

    async def test_the_order_mark_write_sent_broadcast(self):  # Ц4 (V4), the gate's part
        lw = self.alice()
        chan, b, g, docs, log = await self.opening(lw)
        task = await self.live(g, chan)
        await asyncio.wait_for(task, 10)
        seq = [x for x in log if x in ('save_db(gate)', 'write:backup.txt', 'save_db(sent)', 'broadcast')]
        firsts = [x for i, x in enumerate(seq) if x not in seq[:i]]
        self.assertEqual(['save_db(gate)', 'write:backup.txt', 'save_db(sent)', 'broadcast'], firsts)
        self.assertEqual(1, log.count('broadcast'))
        self.assertIsInstance(self.store(lw)['gate'][chan.channel_id.hex()].get('sent'), int)
        self.assertEqual([chan.channel_id.hex()], self.place(lw)['written_ids'])

    async def test_two_files_one_fails_nothing_is_sent(self):  # Ц5 (V5, R14)
        lw = self.alice()
        chan, b, g, docs, log = await self.opening(lw, places=('a.txt', 'b.txt'))
        docs.fail.add('b.txt')
        task = await self.live(g, chan)
        await self.until(lambda: g.live_view()['state'] == 'backup_failed')
        view = g.live_view()
        self.assertEqual([], self.ends(log))
        alias = b._node_alias(chan.channel_id)
        self.assertEqual([f'The channel with {alias} is ready, but its backup could not be written to b.txt.',
                          'No access to the file.',
                          'The opening transaction has not been sent yet: your funds have not moved.'], view['lines'])
        self.assertEqual(['retry', 'manual', 'cancel'], [x['action'] for x in view['buttons']])
        g.act('cancel', '')
        with self.assertRaises(ChannelOpeningCancelled):
            await asyncio.wait_for(task, 10)
        self.assertEqual(['cancel'], self.ends(log))
        self.assertNotIn(chan.channel_id.hex(), self.store(lw)['gate'])

    async def test_retry_writes_only_the_failed_place(self):  # Р4 [own.retry]
        lw = self.alice()
        chan, b, g, docs, log = await self.opening(lw, places=('a.txt', 'b.txt'))
        docs.fail.add('b.txt')
        task = await self.live(g, chan)
        await self.until(lambda: g.live_view()['state'] == 'backup_failed')
        calls_a = b._writers['f1'].io_calls
        docs.fail.clear()
        g.act('retry', '')
        await asyncio.wait_for(task, 10)
        self.assertEqual((['broadcast'], calls_a), (self.ends(log), b._writers['f1'].io_calls))

    async def test_15_seconds_are_the_gates_own_then_a_late_success_sends(self):  # Ц8 (V8, R3)
        lw = self.alice()
        chan, b, g, docs, log = await self.opening(lw, wait=0.3)
        docs.hang.clear()
        task = await self.live(g, chan)
        await self.until(lambda: g.live_view()['state'] == 'backup_failed')
        self.assertEqual('Writing takes too long.', g.live_view()['lines'][1])
        self.assertEqual([], self.ends(log))
        docs.hang.set()  # the write ends later: the opening goes by itself
        await asyncio.wait_for(task, 10)
        self.assertEqual(['broadcast'], self.ends(log))

    async def test_resolved_once(self):  # Ц7 (V7): the racing pairs
        cases = {}
        lw = self.alice()  # late success × «Cancel»: cancelled first, the late write sends nothing
        chan, b, g, docs, log = await self.opening(lw, wait=0.2, places=('c.txt',))
        docs.hang.clear()
        task = await self.live(g, chan)
        await self.until(lambda: g.live_view()['state'] == 'backup_failed')
        g.act('cancel', '')
        await asyncio.gather(task, return_exceptions=True)
        docs.hang.set()
        await self.until(lambda: self.place(lw, 'f1')['written_ids'] == [chan.channel_id.hex()])
        await asyncio.sleep(0.2)
        cases['late success after cancel'] = self.ends(log)
        for name, fname, late_fails in (('yes then late success', 'y1.txt', False),
                                        ('yes then late failure', 'y2.txt', True)):
            lw2 = wallet_from_text(self, ELECTRUM_WORDS, passphrase='g-' + name)
            chan2, b2, g2, docs2, log2 = await self.opening(lw2, wait=0.2, places=(fname,))
            docs2.hang.clear()
            task2 = await self.live(g2, chan2)
            await self.until(lambda: g2.live_view()['state'] == 'backup_failed')
            g2.act('manual', '')  # off Android the return from "Share" is at once
            await self.until(lambda: g2.live_view()['state'] == 'ask_sent')
            g2.act('yes', '')
            await asyncio.wait_for(task2, 10)
            if late_fails:
                docs2.fail.add(fname)
            docs2.hang.set()
            await asyncio.sleep(0.4)
            cases[name] = self.ends(log2)
        lw3 = wallet_from_text(self, ELECTRUM_WORDS, passphrase='g-sent')  # «Cancel» after the send started: refused
        chan3, b3, g3, docs3, log3 = await self.opening(lw3, places=('s.txt',))
        task3 = await self.live(g3, chan3)
        await asyncio.wait_for(task3, 10)
        g3.act('cancel', chan3.channel_id.hex())
        await asyncio.sleep(0.2)
        cases['cancel after the send'] = self.ends(log3)
        self.assertEqual({'late success after cancel': ['cancel'], 'yes then late success': ['broadcast'],
                          'yes then late failure': ['broadcast'], 'cancel after the send': ['broadcast']}, cases)

    async def test_yes_only_after_the_return_from_share(self):  # Ц9 (V9)
        lw = self.alice()
        chan, b, g, docs, log = await self.opening(lw)
        docs.fail.add('backup.txt')
        task = await self.live(g, chan)
        await self.until(lambda: g.live_view()['state'] == 'backup_failed')
        g.act('yes', '')  # no "Share" yet: «Yes» does nothing
        await asyncio.sleep(0.1)
        self.assertEqual(('backup_failed', []), (g.live_view()['state'], self.ends(log)))
        g.act('manual', '')
        await self.until(lambda: g.live_view()['state'] == 'ask_sent')
        self.assertNotIn(chan.channel_id.hex(), self.store(lw)['shared_ids'])
        g.act('no', '')
        await self.until(lambda: g.live_view()['state'] == 'backup_failed')
        self.assertEqual([], self.ends(log))
        g.act('manual', '')
        await self.until(lambda: g.live_view()['state'] == 'ask_sent')
        g.act('yes', '')
        await asyncio.wait_for(task, 10)
        self.assertEqual(['broadcast'], self.ends(log))
        self.assertIn(chan.channel_id.hex(), self.store(lw)['shared_ids'])

    async def test_only_share_manually_has_no_saving(self):  # design v2 §2.4, plan v2 Р3
        lw = self.alice()
        chan, b, g, docs, log = await self.opening(lw, places=(), manual=True)
        states = []
        g.liveChanged.connect(lambda: states.append(g.live_view()['state']))
        task = await self.live(g, chan)
        await asyncio.wait_for(task, 10)
        QCoreApplication.processEvents()
        self.assertEqual(['broadcast'], self.ends(log))
        self.assertNotIn('saving', states)
        self.assertEqual(['Send the channel backup: it now holds the new channel.'],
                         g.outcomeLines(chan.channel_id.hex()))

    async def test_a_refused_send_shows_the_row_at_once(self):  # Ц10 (V10) + edit E2
        lw = self.alice()
        chan, b, g, docs, log = await self.opening(lw, ok=False)
        task = await self.live(g, chan)
        with self.assertRaises(gm.ChannelOpeningNotSent):
            await asyncio.wait_for(task, 10)
        self.assertEqual(['refused'], self.ends(log))
        self.assertNotIn('sent', self.store(lw)['gate'][chan.channel_id.hex()])
        await self.until(lambda: b.state_view().number == 1)  # no restart: the row of this very process
        view = b.state_view()
        self.assertEqual((1, ['gate_cancel']), (view.number, [x['action'] for x in view.buttons]))
        self.assertTrue(gm.held(lw.wallet, chan, self.store(lw)))

    async def test_upstream490_e10_the_interpreter_refuses_the_signed_opening(self):  # upstream-490 E10 (A2)
        """upstream-490 E10, the person's half (fix round 1 of the track, cold review A's A2): the core's opening
        (lnworker._open_channel_coroutine, the real one; the peer's part returns the channel and the funding tx) with
        the real gate. The wallet's script check of upstream 4.9.0 (#11115) refuses the SIGNED funding tx: the
        interpreter is mocked to refuse, as in E10's cell of tests/test_lnwallet.py. Expected by hand (E10 of the plan
        check): the gate's mark was saved when the check ran and is gone after it; the person reads «The opening
        transaction did not pass its signature check and was not sent. Your funds have not moved.»; the funding tx is
        gone from the wallet; nothing is sent"""
        from electrum.bitcoin import script_to_p2wsh
        from electrum.fee_policy import FeePolicy
        from electrum.script_interpreter import ScriptError, ScriptVerificationError
        from electrum.transaction import PartialTxOutput
        lw = self.alice()
        chan, b, g, docs, log = await self.opening(lw)
        cid = chan.channel_id.hex()
        receive_incoming_tx(lw.wallet, 'e1', [(lw.wallet.get_receiving_address(), 200_000)])
        funding_tx = lw.wallet.make_unsigned_transaction(
            coins=lw.wallet.get_spendable_coins(None),
            outputs=[PartialTxOutput.from_address_and_value(script_to_p2wsh(b'\x51'), 100_000)],
            fee_policy=FeePolicy('feerate:2000'))
        txid = funding_tx.txid()
        marked = []

        def refuse(*args, **kwargs):
            marked.append(cid in self.store(lw)['gate'])  # the mark as the check runs
            raise ScriptVerificationError(ScriptError.EVAL_FALSE, 0)

        async def flow(**kw):  # the peer's part of the opening: funding_signed received
            return chan, funding_tx
        peer = types.SimpleNamespace(channel_establishment_flow=flow)
        err = None
        with mock.patch('electrum.address_synchronizer.verify_input', refuse):
            try:
                await asyncio.wait_for(lw._open_channel_coroutine(
                    peer=peer, funding_tx=funding_tx, funding_sat=100_000, push_sat=0, public=False, password=None,
                    gate=g), 10)
            except Exception as e:
                err = e
        self.assertEqual(
            (gm.ChannelOpeningNotSent,
             'The opening transaction did not pass its signature check and was not sent. Your funds have not moved.',
             [True], False, None, []),
            (type(err), str(err), marked, cid in self.store(lw)['gate'], lw.wallet.db.get_transaction(txid),
             self.ends(log)))

    async def test_a_stopped_wallet_never_sends(self):  # Ц15 (V15)
        lw = self.alice()
        chan, b, g, docs, log = await self.opening(lw)
        with mock.patch.object(b, 'alive', lambda: False):
            with self.assertRaises(GateStopped):
                g.begin(chan)
        self.assertNotIn(chan.channel_id.hex(), self.store(lw)['gate'])
        docs.hang.clear()
        task = await self.live(g, chan)
        await asyncio.sleep(0.05)
        g.stop()  # the wallet goes while the opening waits
        with self.assertRaises(GateStopped):
            await asyncio.wait_for(task, 10)
        docs.hang.set()
        self.assertEqual([], self.ends(log))
        with mock.patch.object(b, 'alive', lambda: False):  # `sent` is written under alive(): a stopped wallet raises
            with self.assertRaises(WalletStopped):
                g.mark_sent(chan)
        self.assertNotIn('sent', self.store(lw)['gate'][chan.channel_id.hex()])

    async def restart(self, lw, *, since_ago, places=('backup.txt',), state=ChannelState.OPENING, mark=True,
                      sent=False, blocks=10, complete=True, unspent=True):
        """a wallet loaded again with an own opening that waited: the mark as it was saved, the places writable"""
        chan, _t = self.pair(lw, own=True)
        chan.set_state(state, force=True)
        chan.storage['init_height'] = 1000
        cid = chan.channel_id.hex()
        for i, name in enumerate(places):
            self.add_place(lw, self.file(f'{cid[:8]}-{name}'), pid=f'f{i + 1}')
        if mark:
            m = {'since': int(time.time() - since_ago)}
            if sent:
                m['sent'] = int(time.time() - since_ago)
            update_store(lw.wallet.db, lambda st: st['gate'].__setitem__(cid, m))
        log = []
        self.recorder(lw, log)
        patches = [mock.patch.object(gm, '_complete_tx', lambda w, c: object() if complete else None),
                   mock.patch.object(gm, '_inputs_unspent', lambda w, tx: unspent),
                   mock.patch.object(lw.wallet.adb, 'get_local_height', lambda: 1000 + blocks)]
        for p in patches:
            p.start()
        b = self.make(lw, _Docs(self.dir, log))
        g = self.gate(lw, b, 0.5)
        return chan, b, g, log, patches

    async def test_r8_after_a_restart(self):  # Ц11 (V11) — the cases of plan v2 Р8 (case 8 is F12's)
        self.maxDiff = None
        H = 3600
        cases = [  # name, the state saved, the sends, the row, its buttons, held afterwards
            ('1 marked 1 h, written', dict(since_ago=H), ['broadcast'], 0, None, False),
            ('2 marked 25 h, written', dict(since_ago=25 * H), [], 1, ['gate_retry', 'gate_cancel'], True),
            ('3 older than 1000 blocks', dict(since_ago=H, blocks=1001), [], 1, ['gate_cancel'], True),
            ('4 no complete tx', dict(since_ago=H, complete=False), [], 1, ['gate_cancel'], True),
            ('5 an input spent elsewhere', dict(since_ago=H, unspent=False), [], 1, ['gate_cancel'], True),
            ('6 no longer OPENING', dict(since_ago=H, state=ChannelState.SHUTDOWN), [], 1, ['gate_cancel'], True),
            ('7 no mark (an older build)', dict(since_ago=H, mark=False), [], 0, None, False),
            ('8 sent, still LOCAL, 1 h', dict(since_ago=H, sent=True), ['broadcast'], 0, None, False),
            ('9 sent, 25 h', dict(since_ago=25 * H, sent=True), [], 0, None, False),
        ]
        got, expected = {}, {}
        for i, (name, kw, ends, row, buttons, still_held) in enumerate(cases):
            lw = wallet_from_text(self, ELECTRUM_WORDS, passphrase=f'r8-{i}')
            chan, b, g, log, patches = await self.restart(lw, **kw)
            try:
                await asyncio.sleep(1.2)
                QCoreApplication.processEvents()
                view = b.state_view()
                got[name] = (self.ends(log), 1 if view.number == 1 else 0,
                             [x['action'] for x in view.buttons] if view.number == 1 else None,
                             gm.held(lw.wallet, chan, self.store(lw)))
            finally:
                for p in reversed(patches):
                    p.stop()
            expected[name] = (ends, row, buttons, still_held)
        self.assertEqual(expected, got)

    async def test_a_restart_trusts_no_old_write(self):  # Ц6 (V6): П needs a round of the gate in this process
        lw = self.alice()
        chan, b, g, log, patches = await self.restart(lw, since_ago=3600, places=())
        try:
            path = self.file('gone.txt')
            self.add_place(lw, path)
            cid = chan.channel_id.hex()

            def written_before(st):  # the store says the last process wrote the channel; the file is gone since
                st['places'][0].update(written_ids=[cid], written_hash='00' * 32, written_ts=1, error=None)
            update_store(lw.wallet.db, written_before)
            os.unlink(path)
            g2 = self.gate(lw, b, 0.5)
            g2._scan()
            await self.until(lambda: self.place(lw)['error'] == 'gone')
            await asyncio.sleep(0.5)
            self.assertEqual([], self.ends(log))
        finally:
            for p in reversed(patches):
                p.stop()

    async def test_the_restart_looks_once_the_wallet_says_it_is_synced(self):  # Р8: the event the wallet fires last
        # the regtest stand (R5) found it: the wallet sets its own "up to date" in its handler of adb_set_up_to_date and
        # fires wallet_updated after; a gate that listened to adb_set_up_to_date alone never looked
        lw = self.alice()
        synced = {'v': False}
        lw.wallet.is_up_to_date = lambda: synced['v']
        chan, b, g, log, patches = await self.restart(lw, since_ago=25 * 3600)
        try:
            util.trigger_callback('adb_set_up_to_date', lw.wallet.adb)  # the wallet still says no
            await asyncio.sleep(0.8)
            before = b.state_view().number
            synced['v'] = True
            util.trigger_callback('wallet_updated', lw.wallet)
            await self.until(lambda: b.state_view().number == 1)
            self.assertEqual((False, 1), (before == 1, b.state_view().number))  # no row of state 1 before
        finally:
            for p in reversed(patches):
                p.stop()

    async def test_a_restart_row_resolves_once(self):  # fix round 1 P2 (review B's cell, adopted)
        """a tap on «Cancel opening» that arrives after «Retry» made every place hold the package (the send started,
        the row has not redrawn yet) must not end the opening a second time"""
        lw = self.alice()
        chan, b, g, log, patches = await self.restart(lw, since_ago=25 * 3600)
        try:
            await self.until(lambda: b.state_view().number == 1)
            release = asyncio.Event()

            async def finish(c, *, send, mark_sent=None):
                if send:
                    if mark_sent is not None:
                        mark_sent()
                    await release.wait()  # the broadcast is on its way
                    log.append('broadcast')
                    return True
                log.append('cancel')
                return True
            lw.finish_held_opening = finish
            cid = chan.channel_id.hex()
            g.act('gate_retry', cid)
            await self.until(lambda: g._gate(chan.channel_id) is not None
                             and g._gate(chan.channel_id).resolution == 'written')
            g.act('gate_cancel', cid)  # the late tap
            await asyncio.sleep(0.3)
            release.set()
            await self.until(lambda: 'broadcast' in log)
            await asyncio.sleep(0.3)
            self.assertEqual(['broadcast'], self.ends(log))
        finally:
            for p in reversed(patches):
                p.stop()

    async def test_a_stop_between_begin_and_hold_never_waits(self):  # fix round 1 (A N2)
        lw = self.alice()
        chan, b, g, docs, log = await self.opening(lw)
        docs.hang.clear()
        g.begin(chan)
        g.stop()  # the wallet goes before hold() made its future
        task = asyncio.ensure_future(g.hold(chan, None))
        await asyncio.sleep(0.5)
        docs.hang.set()
        error = type(task.exception()).__name__ if task.done() else None
        self.assertEqual((True, 'GateStopped', []), (task.done(), error, self.ends(log)))

    async def test_a_yes_past_the_age_limit_sends_nothing(self):  # fix round 1 (A N3): «Yes» after the Share sheet
        lw = self.alice()
        chan, b, g, log, patches = await self.restart(lw, since_ago=25 * 3600)
        try:
            await self.until(lambda: b.state_view().number == 1)
            returns = []
            b.share = lambda on_return=None: returns.append(on_return)  # the person is in the system Share sheet
            g.act('gate_manual', chan.channel_id.hex())
            with mock.patch.object(lw.wallet.adb, 'get_local_height', lambda: 1000 + 1001):
                g._scan()  # meanwhile the opening became older than the ~1000 blocks
                await self.until(lambda: [x['action'] for x in b.state_view().buttons] == ['gate_cancel'])
                returns[0]()  # back from Share
                await asyncio.sleep(0.2)
                # the row stays «Cancel opening» only: no «Did you send the backup?» over it
                self.assertEqual(['gate_cancel'], [x['action'] for x in b.state_view().buttons])
                g.act('gate_yes', chan.channel_id.hex())
                await asyncio.sleep(0.4)
                self.assertEqual(([], ['gate_cancel']), (self.ends(log), [x['action'] for x in b.state_view().buttons]))
        finally:
            for p in reversed(patches):
                p.stop()

    async def test_a_retry_past_the_age_limit_sends_nothing(self):  # fix round 1 (A N3): the check at the send
        lw = self.alice()
        chan, b, g, log, patches = await self.restart(lw, since_ago=25 * 3600)
        try:
            await self.until(lambda: b.state_view().number == 1)
            with mock.patch.object(lw.wallet.adb, 'get_local_height', lambda: 1000 + 1001):
                g.act('gate_retry', chan.channel_id.hex())  # no scan in between: the row still offers Retry
                await self.until(lambda: [x['action'] for x in b.state_view().buttons] == ['gate_cancel'])
                await asyncio.sleep(0.3)
                self.assertEqual(([], ['gate_cancel']), (self.ends(log), [x['action'] for x in b.state_view().buttons]))
        finally:
            for p in reversed(patches):
                p.stop()

    async def test_a_stopped_wallet_does_not_send_again(self):  # fix round 1 (A N4), the case 8 of Ц11 stopped
        lw = self.alice()
        chan, b, g, log, patches = await self.restart(lw, since_ago=3600, sent=True)
        try:
            with mock.patch.object(b, 'alive', lambda: False):  # before the gate's first look (it is posted)
                await asyncio.sleep(1.0)
                self.assertEqual([], self.ends(log))
        finally:
            for p in reversed(patches):
                p.stop()

    def count_scans(self, g):
        calls = []
        real = g._scan

        def scan(*a, **kw):
            calls.append(a)
            return real(*a, **kw)
        g._scan = scan
        return calls

    async def test_another_wallets_events_cost_nothing(self):  # fix round 2: the callbacks are process-wide
        lw = self.alice()
        other = wallet_from_text(self, ELECTRUM_WORDS, passphrase='another wallet')
        b = self.make(lw)
        g = self.gate(lw, b, 0.5)
        await asyncio.sleep(0.3)  # the gate's own first look
        scans = self.count_scans(g)
        util.trigger_callback('wallet_updated', other.wallet)
        util.trigger_callback('adb_set_up_to_date', other.wallet.adb)
        util.trigger_callback('channels_updated', other.wallet)
        await asyncio.sleep(0.3)
        foreign = len(scans)
        util.trigger_callback('wallet_updated', lw.wallet)
        await asyncio.sleep(0.3)
        self.assertEqual((0, 1), (foreign, len(scans)))

    async def test_a_gate_of_a_stopped_wallet_stops_itself(self):  # fix round 2: a stale gate does not act
        lw = self.alice()
        b = self.make(lw)
        g = self.gate(lw, b, 0.5)
        await asyncio.sleep(0.3)
        scans = self.count_scans(g)
        with mock.patch.object(b, 'alive', lambda: False):  # its wallet stopped; nobody called stop() on the gate
            util.trigger_callback('wallet_updated', lw.wallet)
            await asyncio.sleep(0.3)
        util.trigger_callback('wallet_updated', lw.wallet)  # no further callback reaches it
        await asyncio.sleep(0.3)
        self.assertEqual((True, 0), (g._stopping, len(scans)))

    async def test_the_dot_once_per_process(self):  # Ц20 (V19)
        lw = self.alice()
        chan, b, g, log, patches = await self.restart(lw, since_ago=25 * 3600)
        try:
            await self.until(lambda: b.state_view().number == 1)
            self.assertTrue(self.store(lw)['dot'])
            b.dotSeen()
            g._scan()
            await asyncio.sleep(0.3)
            self.assertFalse(self.store(lw)['dot'])
        finally:
            for p in reversed(patches):
                p.stop()

    async def test_the_rows_of_state_1(self):  # Р13: the three forms
        lw = self.alice()
        chan, b, g, log, patches = await self.restart(lw, since_ago=25 * 3600)
        try:
            await self.until(lambda: b.state_view().number == 1)
            v = b.state_view()
            alias = b._node_alias(chan.channel_id)
            # (written, but older than a day: BR-726)
            self.assertEqual((f'Channel backup written · {alias}', 'warn'), (v.title, v.tone))
            self.assertEqual([chan.channel_id.hex()] * 2, [x['place'] for x in v.buttons])
            g.act('gate_manual', chan.channel_id.hex())
            await self.until(lambda: [x['action'] for x in b.state_view().buttons] == ['gate_yes', 'gate_no'])
            self.assertEqual(['Did you send the backup?',
                              'The opening transaction goes to the network only after your “Yes”.'], b.state_view().lines)
            g.act('gate_yes', chan.channel_id.hex())
            await self.until(lambda: self.ends(log) == ['broadcast'])
            self.assertEqual(['broadcast'], self.ends(log))
        finally:
            for p in reversed(patches):
                p.stop()

    async def test_restart_never_takes_a_live_opening(self):  # Ц19 (V18) + edit E1
        lw = self.alice()
        chan, b, g, docs, log = await self.opening(lw, wait=5)
        docs.hang.clear()
        task = await self.live(g, chan)
        other = self.gate(lw, b, 5)  # a second object of the same wallet (a QEWallet made again)
        other._scan()
        await asyncio.sleep(0.2)
        self.assertIsNone(other._gate(chan.channel_id))
        g.stop()  # the first one goes: its release wakes the other one's evaluation
        await asyncio.gather(task, return_exceptions=True)
        await self.until(lambda: other._gate(chan.channel_id) is not None)
        self.assertFalse(other._gate(chan.channel_id).live)
        docs.hang.set()

    async def test_a_channel_closed_while_it_waited_keeps_its_tx_withheld(self):  # Ц13 (V13)
        lw = self.alice()
        chan, b, g, log, patches = await self.restart(lw, since_ago=3600, state=ChannelState.SHUTDOWN)
        try:
            self.assertTrue(gm.held(lw.wallet, chan, self.store(lw)))
            self.assertEqual({chan.funding_outpoint.txid: chan.channel_id}, gm.held_funding_txids(lw.wallet))
        finally:
            for p in reversed(patches):
                p.stop()

    async def test_the_badge(self):  # design v2 §2.1, every row of its table
        st = cbm.default_store()
        one = dict(st, places=[dict(cbm.PLACE_DEFAULTS, id='f1', name='a.txt')])
        rows = {
            'none': gm.badge_view(st, nokeys=False),
            'manual': gm.badge_view(dict(st, manual=True), nokeys=False),
            'one': gm.badge_view(one, nokeys=False),
            'three': gm.badge_view(dict(st, places=[dict(cbm.PLACE_DEFAULTS, id=f'f{i}', name=f'{i}.txt')
                                                    for i in range(3)]), nokeys=False),
            'mixed': gm.badge_view(dict(one, manual=True), nokeys=False),
            'noaccess': gm.badge_view(dict(st, places=[dict(cbm.PLACE_DEFAULTS, id='f1', name='a.txt', error='gone')]),
                                      nokeys=False),
            'nokeys, a file ticked once': gm.badge_view(one, nokeys=True),
            'nokeys, manual': gm.badge_view(dict(one, manual=True), nokeys=True),
        }
        none_line = 'First choose where to keep it. Until then you cannot connect or open a channel.'
        self.assertEqual({
            'none': (False, 'none', none_line, ''),
            'manual': (True, 'calm', 'Share manually · you send it after opening', ''),
            'one': (True, 'calm', 'a.txt · updates by itself', ''),
            'three': (True, 'calm', '0.txt and 2 more · updates by itself', ''),
            'mixed': (True, 'calm', 'a.txt · updates by itself · and manually', ''),
            'noaccess': (True, 'noaccess', 'No access to a.txt',
                         'Opening will wait until the backup is written. Check the place or choose another.'),
            'nokeys, a file ticked once': (False, 'none', none_line, ''),
            'nokeys, manual': (True, 'calm', 'Share manually · you send it after opening', ''),
        }, {k: (v['chosen'], v['tone'], v['line'], v['sub']) for k, v in rows.items()})
