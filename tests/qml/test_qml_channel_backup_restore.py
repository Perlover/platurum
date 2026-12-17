"""Platurum, track restore-lightning (BR-259 slice 3), plan v2 + edits E1-E5 of its re-check: the GUI side of the step
«Get your Lightning funds back» — the mark from the wizard, the one store write after an import, the wallet's own next
write after it, the tombstones in its package, the outcome texts, the list, the button, the close request only after
the confirmation, «View» of a stopped place, the channel page's text when the node does not answer, the show of the
step after the startup warnings, and an import before the history sync (F1).

Behaviour (real objects: QEChannelBackup and QEChannelBackupRestore over the core's LNWallet in the suite's MockLNWallet,
Electrum wallets of the same words on two "phones", channels of tests/lnhelpers.create_test_channels, places as plain
files through qesaf.PlainDocuments). Waits are hang guards (`until`); every assertion reads a state the code produced
(the file's bytes, the db, a counter). The expected texts are typed from design v2 §3.1 / plan v2 §6, the numbers from
plan v2 §2/Р5. Two cells read product source as text and are labelled `linter`: test_the_old_path_is_the_dialog
(PaymentFlow.qml) and test_the_step_after_the_warnings (main.qml, cut and run in a QJSEngine).
"""
import asyncio
import hashlib
import os
import tempfile
import time
import types
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from electrum import util
from electrum.crypto import pw_encode_with_version_and_mac
from electrum.lnchannel import ChannelState, ChannelBackup
from electrum.lnutil import (channel_backup_body, decrypt_channel_backup_package_with_tail, ImportedChannelBackupStorage,
                             channel_backup_records_hash, OnchainChannelBackupStorage, ChannelStateRecord)
from electrum.lnworker import ChannelBackupPeerUnreachable
from electrum.wallet_db import WalletDB

from electrum.gui.qml import qesaf
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml.qechannelbackup import (QEChannelBackup, update_store, load_store, mark_restore_pending,
                                              WalletStopped, note_import)
from electrum.gui.qml.qechannelrestore import QEChannelBackupRestore, summary_lines

from .. import ElectrumTestCase
from .. import channel_backup_vectors as V
from ..channel_backup_helpers import wallet_from_text, ELECTRUM_WORDS
from ..lnhelpers import create_test_channels
from .qt_util import create_qcoreapplication, delete_qobject

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
A_ID = b'\x0a' * 32

# typed from design v2 §3.1 / plan v2 §6 (EN, the reference)
T_ADDED = 'Added or updated: {}'
T_LIVE = 'Already in this wallet as a working channel: {}'
T_PRESENT = 'Already loaded before: {}'
T_UNREADABLE_1 = '1 record could not be read: update the app and open this backup again.'
T_FOREIGN = 'This backup is from another wallet or from other custom words, or the file is damaged.'
T_NOTBACKUP = 'This is not a channel backup.'
T_CLOSED = 'Already closed · the funds will come by themselves'
T_OPEN = 'Open · needs a request to close'
T_CHECKING = 'Checking the wallet’s history'
T_SEED = 'Found from the seed'
T_OTHER_NODE = 'One set of words — Lightning on one device'


def sha(path) -> str:
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


class _Case(ElectrumTestCase):
    TEST_ANCHOR_CHANNELS = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.dir = tempfile.mkdtemp(prefix='restore-', dir=self.unittest_base_path)
        self.objects = []
        crm._requests.clear()  # the outcomes of the close requests are per process: every cell starts with none
        self.addCleanup(crm._requests.clear)

    async def asyncTearDown(self):
        for b in self.objects:
            b.stop(join=3)
        await super().asyncTearDown()

    def phone(self, **kw):
        """a wallet of the same words (and so of the same key K and, with Electrum words, the same node)"""
        return wallet_from_text(self, ELECTRUM_WORDS, passphrase='alice', **kw)

    def pair(self, lw, *, own: bool, seed: bytes):
        peer = self.create_mock_lnwallet(name='peer')
        peer.config.TEST_LN_OPEN_SRK_CHANNELS = lw.config.TEST_LN_OPEN_SRK_CHANNELS
        if own:
            mine, theirs = create_test_channels(alice_lnwallet=lw, bob_lnwallet=peer, random_seed=seed)
        else:
            theirs, mine = create_test_channels(alice_lnwallet=peer, bob_lnwallet=lw, random_seed=seed)
        lw._add_channel(mine)
        return mine

    def make(self, lw, *, start=False):
        b = QEChannelBackup(lw.wallet, documents=qesaf.PlainDocuments(self.dir), daemon_lookup=lambda: None, start=False)
        b.debounce = 0.05
        b.io_stall = 0.5
        b.retry_delays = (0.2, 0.2, 0.2)
        self.objects.append(b)
        self.addCleanup(delete_qobject, b)
        if start:
            b.start()
        return b

    def restore(self, lw, backup) -> QEChannelBackupRestore:
        r = QEChannelBackupRestore()
        self.addCleanup(delete_qobject, r)
        self.addCleanup(r.stop)
        r.wallet = types.SimpleNamespace(wallet=lw.wallet, channelBackup=backup)
        return r

    def file(self, name='backup.txt', content: bytes = b''):
        path = os.path.join(self.dir, name)
        with open(path, 'wb') as f:
            f.write(content)
        return path

    def add_place(self, lw, path, *, pid='f1'):
        def fn(st):
            st['places'].append(dict(cbm.PLACE_DEFAULTS, id=pid, uri=qesaf.PlainDocuments.uri_for(path),
                                     name=os.path.basename(path), provider='Files'))
        update_store(lw.wallet.db, fn)

    def store(self, lw):
        return load_store(lw.wallet.db)

    def place(self, lw, pid='f1'):
        return next(p for p in self.store(lw)['places'] if p['id'] == pid)

    async def until(self, cond, timeout=15.0):
        """a hang guard (the assertions are made on the state afterwards)"""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            if cond():
                return True
            await asyncio.sleep(0.02)
        return False

    def package_in(self, lw, path):
        try:
            with open(path, 'rb') as f:
                text = f.read().decode().strip()
            return decrypt_channel_backup_package_with_tail(channel_backup_body(text), lw._channel_backup_key())
        except Exception:
            return None

    def old_phone(self, *, channels=3, seq=7, gone=()):
        """the old phone: `channels` own channels, its package with number `seq` and the tombstones `gone`"""
        old = self.phone()
        chans = [self.pair(old, own=True, seed=bytes([0x20 + i]) * 32) for i in range(channels)]
        records = [r for _cid, r in old.wallet_channel_backup_records()]
        text = old.export_channel_backup_records(records, seq=seq, node=old.node_keypair.pubkey, gone=gone)
        return old, chans, text


class TestTheMark(_Case):
    """Ц15 / acceptance 1: the wizard's hook writes the mark into the new wallet's db before its first write"""

    def data(self, **kw):
        d = {'wallet_type': 'standard', 'keystore_type': 'haveseed', 'seed': ELECTRUM_WORDS, 'seed_type': 'segwit',
             'seed_extend': False, 'seed_extra_words': '', 'encrypt': False, 'password': None}
        d.update(kw)
        return d

    def wizard(self):
        from electrum.wizard import NewWalletWizard
        from electrum.gui.qml.qewizard import QENewWalletWizard
        calls = []

        class W(NewWalletWizard):
            def __init__(self):
                from electrum.logging import get_logger
                self._logger = get_logger('test')
                from electrum.wizard import AbstractWizard
                AbstractWizard.__init__(self)

            def prepare_new_wallet_db(self, db, data):
                calls.append(('hook', db.get('lightning_xprv') is not None))
                QENewWalletWizard.prepare_new_wallet_db(self, db, data)
        return W(), calls

    def reread(self, path) -> dict:
        from electrum.storage import WalletStorage
        db = WalletDB(WalletStorage(path).read(), storage=None, upgrade=True)
        return load_store(db) if db.get(cbm.STORE_KEY) is not None else {}

    async def test_a_wallet_restored_from_words(self):
        for name, data in (
                ('electrum', self.data()),
                ('bip39', self.data(seed='abandon ' * 11 + 'about', seed_type='bip39', script_type='p2wpkh',
                                    derivation_path="m/84'/1'/0'"))):
            with self.subTest(name):
                w, calls = self.wizard()
                path = os.path.join(self.dir, 'w-' + name)
                real_write = WalletDB.write

                def write(db, *a, **k):
                    calls.append(('write', None))
                    return real_write(db, *a, **k)
                with mock.patch.object(WalletDB, 'write', write):
                    w.create_storage(path, data)
                self.assertEqual('hook', calls[0][0])
                self.assertEqual('write', calls[-1][0])
                self.assertEqual('pending', self.reread(path).get('restore'))  # read back from the file

    async def test_no_mark(self):
        from electrum.gui.qml.qewizard import QENewWalletWizard
        for kind, wallet_type in (('createseed', 'standard'), ('masterkey', 'standard'), ('hardware', 'standard'),
                                  ('haveseed', '2fa'), (None, 'imported')):
            with self.subTest(kind=kind, wallet_type=wallet_type):
                db = WalletDB('', storage=None, upgrade=True)
                data = {'wallet_type': wallet_type}
                if kind:
                    data['keystore_type'] = kind
                QENewWalletWizard.prepare_new_wallet_db(None, db, data)
                self.assertIsNone(db.get(cbm.STORE_KEY))
        db = WalletDB('', storage=None, upgrade=True)
        QENewWalletWizard.prepare_new_wallet_db(None, db, {'wallet_type': 'standard', 'keystore_type': 'haveseed'})
        self.assertEqual('pending', load_store(db)['restore'])  # slip39 / bip39 / electrum: the same branch


class TestTheStoreWrite(_Case):
    """Ц9 / Р5, edit E4"""

    async def test_one_write_and_its_fields(self):
        lw = self.phone()
        mark_restore_pending(lw.wallet.db)
        saves = []
        with mock.patch.object(lw.wallet, 'save_db', lambda: saves.append(1)):
            note_import(lw.wallet.db, seq=7, gone=[A_ID], wallet=lw.wallet, alive=lambda: True)
        st = self.store(lw)
        self.assertEqual((1, 7, [A_ID.hex()], 'done'), (len(saves), st['package_seq'], st['gone_ids'], st['restore']))
        with mock.patch.object(lw.wallet, 'save_db', lambda: saves.append(1)):
            note_import(lw.wallet.db, seq=3, gone=[A_ID], wallet=lw.wallet, alive=lambda: True)  # never lower
        self.assertEqual((7, [A_ID.hex()]), (self.store(lw)['package_seq'], self.store(lw)['gone_ids']))

    async def test_after_the_wallet_stopped(self):
        lw = self.phone()
        mark_restore_pending(lw.wallet.db)
        with self.assertRaises(WalletStopped):
            note_import(lw.wallet.db, seq=7, gone=[A_ID], wallet=lw.wallet, alive=lambda: False)
        st = self.store(lw)
        self.assertEqual((0, [], 'pending'), (st['package_seq'], st['gone_ids'], st['restore']))

    async def test_the_cache_goes(self):  # E4
        lw = self.phone()
        b = self.make(lw)
        b._cache = (b'\x01' * 32, 3, 'channel_backup:old')
        b._pending_seq = {b'\x01' * 32: 3}
        b.note_import(seq=7, gone=[])
        self.assertEqual((None, {}), (b._cache, b._pending_seq))


class TestAfterTheImport(_Case):
    """Ц10 / acceptance 7: the next slice-1 write to the very file imported passes the judge"""

    async def test_the_file_of_the_old_phone(self):
        _old, chans, text = self.old_phone(seq=7, gone=[A_ID])
        lw = self.phone()
        mark_restore_pending(lw.wallet.db)
        incoming = self.pair(lw, own=False, seed=b'\x33' * 32)  # an incoming channel keeps the mark pending (Д7)
        path = self.file(content=(text + '\n').encode())
        self.add_place(lw, path)
        b = self.make(lw)
        stale = b.share_text()  # «Share» while pending: a number is reserved and cached (plan v2 Р13, F17)
        self.assertIsNotNone(stale)
        before = sha(path)
        b.start()
        r0 = b.rounds_run
        await self.until(lambda: b.rounds_run > r0)
        await asyncio.sleep(0.2)
        self.assertEqual(before, sha(path))  # acceptance 2: nothing written before the step
        r = self.restore(lw, b)
        self.assertTrue(r.add(text, legacy=True))
        self.assertEqual('done', self.store(lw)['restore'])
        await self.until(lambda: (p := self.package_in(lw, path)) is not None and p.seq == 8)
        pkg = self.package_in(lw, path)
        ids = {ImportedChannelBackupStorage.from_bytes(x).channel_id() for x in pkg.records}
        self.assertEqual((8, {c.channel_id for c in chans} | {incoming.channel_id}, frozenset([A_ID]), None),
                         (pkg.seq, ids, pkg.gone, self.place(lw)['error']))

    async def test_a_round_in_the_middle_of_the_batch(self):  # Ц10, plan v2 §3
        _old, chans, text = self.old_phone(channels=2, seq=7)
        lw = self.phone()
        update_store(lw.wallet.db, lambda st: st.update(restore='skipped'))
        path = self.file(content=(text + '\n').encode())
        self.add_place(lw, path)
        b = self.make(lw)
        real = lw._import_channel_backup_record
        ran = []

        def record_then_round(*a, **k):
            out = real(*a, **k)
            if not ran:
                ran.append(1)
                b._round()
            return out
        r = self.restore(lw, b)
        b._compute_on_loop = b._package_facts  # the round runs here, on the loop's thread, between two records
        with mock.patch.object(lw, '_import_channel_backup_record', record_then_round):
            self.assertTrue(r.add(text, legacy=True))
        b.start()
        await self.until(lambda: (p := self.package_in(lw, path)) is not None and p.seq == 8
                         and self.place(lw)['error'] is None)
        pkg = self.package_in(lw, path)
        self.assertEqual((1, 8, None, 2), (len(ran), pkg.seq, self.place(lw)['error'], len(pkg.records)))


class TestTheTombstoneWrite(_Case):
    """Ц11, Ц12 / acceptance 6, F4"""

    async def test_a_tombstone_alone_rewrites_once(self):
        lw = self.phone()
        self.pair(lw, own=True, seed=b'\x40' * 32)
        update_store(lw.wallet.db, lambda st: st.update(restore='done'))
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw, start=True)
        await self.until(lambda: self.place(lw)['written_hash'] is not None)
        writes = []
        real = b.documents.write_truncate
        b.documents.write_truncate = lambda uri, data: (writes.append(1), real(uri, data))[1]
        first = sha(path)
        update_store(lw.wallet.db, lambda st: st['gone_ids'].append(A_ID.hex()))
        b.request_write(None)
        await self.until(lambda: sha(path) != first and (p := self.package_in(lw, path)) is not None and p.gone)
        self.assertEqual((frozenset([A_ID]), 1), (self.package_in(lw, path).gone, len(writes)))
        written = (sha(path), os.stat(path).st_mtime_ns)
        with mock.patch.object(cbm, 'VERIFY_FRESH', -1.0):
            r0 = b.rounds_run
            b.verify_if_stale()
            await self.until(lambda: b.rounds_run > r0)
            r1 = b.rounds_run
            b.request_write(None)
            await self.until(lambda: b.rounds_run > r1)
            await asyncio.sleep(0.3)
        self.assertEqual((written, 1), ((sha(path), os.stat(path).st_mtime_ns), len(writes)))

    def _slice_1_place(self, lw):
        """a place written by slice 1 or 2: the package without tombstones and without field 4, its hash the records'"""
        update_store(lw.wallet.db, lambda st: st.update(restore='done', package_seq=4))
        records = [r for _c, r in lw.wallet_channel_backup_records()]
        text = lw.export_channel_backup_records(records, seq=4, node=lw.node_keypair.pubkey)
        path = self.file(content=(text + '\n').encode())
        self.add_place(lw, path)
        update_store(lw.wallet.db, lambda st: st['places'][0].update(
            written_hash=channel_backup_records_hash(records).hex(), written_seq=4,
            written_ids=[c.hex() for c, _r in lw.wallet_channel_backup_records()]))
        return path

    async def test_a_file_of_slice_1_is_not_rewritten(self):  # empty gone_ids: the hash of slice 1
        # track state-write (plan v2 §6 expected red 3 (a), F13): a package with no state record (imported records only)
        # keeps the hash of slice 1 — measured end to end: the place is not rewritten
        old, _chans, text = self.old_phone(channels=1, seq=2)
        lw = self.phone()
        lw._import_channel_backups(text)
        self.assertEqual(([], 1), ([c for c in lw.channels], len(lw.wallet_channel_backup_records())))
        path = self._slice_1_place(lw)
        before = (sha(path), os.stat(path).st_mtime_ns)
        b = self.make(lw, start=True)
        await self.until(lambda: b.rounds_run > 0)
        await asyncio.sleep(0.4)
        self.assertEqual((before, 4), ((sha(path), os.stat(path).st_mtime_ns), self.package_in(lw, path).seq))

    async def test_a_file_of_slice_1_is_rewritten_once_with_the_states(self):  # plan v2 §6 expected red 3 (b), §4
        lw = self.phone()
        mine = self.pair(lw, own=True, seed=b'\x41' * 32)
        path = self._slice_1_place(lw)
        before = (sha(path), os.stat(path).st_mtime_ns)
        b = self.make(lw, start=True)
        await self.until(lambda: (p := self.package_in(lw, path)) is not None and p.seq == 5)
        pkg = self.package_in(lw, path)
        record = ChannelStateRecord.from_bytes(pkg.states[0])
        self.assertEqual((5, True, 1, mine.channel_id, 'clean', 0),
                         (pkg.seq, pkg.states_field, len(pkg.states), record.channel_id, record.kind, record.ctn))
        once = (sha(path), os.stat(path).st_mtime_ns)
        self.assertNotEqual(before, once)
        r0 = b.rounds_run
        b.request_write(None)
        await self.until(lambda: b.rounds_run > r0)
        await asyncio.sleep(0.4)
        self.assertEqual((once, 5), ((sha(path), os.stat(path).st_mtime_ns), self.package_in(lw, path).seq))

    async def test_share_carries_the_tombstones(self):  # Ц12
        lw = self.phone()
        self.pair(lw, own=True, seed=b'\x42' * 32)
        update_store(lw.wallet.db, lambda st: st['gone_ids'].append(A_ID.hex()))
        b = self.make(lw)
        text = b.share_text()
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(text), lw._channel_backup_key())
        records = [r for _c, r in lw.wallet_channel_backup_records()]
        self.assertEqual(frozenset([A_ID]), pkg.gone)
        # track state-write (plan v2 §6 expected red 4, D9): «Share» keeps its own cache, by the static hash
        self.assertEqual(hashlib.sha256(channel_backup_records_hash(records) + A_ID).digest(), b._share_cache[0])


class TestTheOutcome(_Case):
    """Ц18-Ц20, Ц22 / acceptance 3, 4, 5, 8, 12"""

    async def test_the_same_package_twice_and_into_its_own_wallet(self):  # R10
        old, _chans, text = self.old_phone(seq=7)
        lw = self.phone()
        b = self.make(lw)
        r = self.restore(lw, b)
        self.assertTrue(r.add(text, legacy=True))
        self.assertEqual([T_ADDED.format(3)], [x['text'] for x in r.summary])
        self.assertTrue(r.add(text, legacy=True))
        self.assertEqual([T_PRESENT.format(3)], [x['text'] for x in r.summary])
        own = self.restore(old, self.make(old))
        self.assertTrue(own.add(text, legacy=True))
        self.assertEqual([T_LIVE.format(3)], [x['text'] for x in own.summary])

    async def test_only_the_lines_not_zero_in_their_order(self):  # Ц18
        res = [(0, None, 'unreadable'), (1, b'1', 'older_than_present'), (2, b'2', 'already_present'),
               (3, b'3', 'live_channel'), (4, b'4', 'replaced'), (5, b'5', 'imported'), (6, b'6', 'redeemed')]
        self.assertEqual([('warn', T_UNREADABLE_1), ('info', T_ADDED.format(2)), ('info', T_LIVE.format(1)),
                          ('info', T_PRESENT.format(1)),
                          ('info', 'This wallet already has a newer backup of 1 channel: it is kept.')],
                         [(x['tone'], x['text']) for x in summary_lines(res)])

    async def test_a_source_of_no_package(self):  # acceptance 3
        lw = self.phone()
        r = self.restore(lw, self.make(lw))
        self.assertFalse(r.add('lnbc1notabackup', legacy=True))
        self.assertEqual((T_NOTBACKUP, 'find'), (r.sourceError, r.phase))
        other = wallet_from_text(self, ELECTRUM_WORDS, passphrase='carol')
        _o, _c, text = self.old_phone(channels=1)
        r2 = self.restore(other, self.make(other))
        self.assertFalse(r2.add(text, legacy=True))
        self.assertEqual(T_FOREIGN, r2.sourceError)

    async def test_the_list_the_tombstone_and_no_request_before_the_confirmation(self):  # Ц7, Ц19, acceptance 4-5
        old, chans, text_newer = self.old_phone(channels=2, seq=7)
        # an older package of the old phone holds a third channel, finished since: the newer one tombstones it
        finished = self.pair(old, own=True, seed=b'\x2f' * 32)
        rec_finished = old.create_channel_backup(finished.channel_id).to_bytes()
        text_older = old.export_channel_backup_records([rec_finished], seq=5, node=old.node_keypair.pubkey)
        text_newer = old.export_channel_backup_records([r for c, r in old.wallet_channel_backup_records()
                                                        if c != finished.channel_id], seq=7,
                                                       node=old.node_keypair.pubkey, gone=[finished.channel_id])
        lw = self.phone()
        r = self.restore(lw, self.make(lw))
        calls = []

        async def fake_request(cid):
            calls.append(cid)
        with mock.patch.object(lw, '_request_force_close_from_backup', fake_request):
            self.assertTrue(r.add(text_newer, legacy=True))
            self.assertTrue(r.add(text_older, legacy=True))
            self.assertEqual(['redeemed'], [o for _i, _c, o in lw.import_channel_backup_packages(
                lw.read_channel_backup_source(text_older, legacy=True).packages, tombstones=r.tombstones())])
            self.assertNotIn(finished.channel_id, lw.channel_backups)
            states = {row['cid']: row['state'] for row in r.channels if row['kind'] == 'row'}
            self.assertEqual(T_CLOSED, states[finished.channel_id.hex()])
            for c in chans:  # the history has not reached them: checking, no request makes sense yet
                self.assertEqual(T_CHECKING, states[c.channel_id.hex()])
            self.assertEqual(0, r.requestCount)
            for c in chans:  # the funding seen: open, counted
                lw.channel_backups[c.channel_id]._state = ChannelState.FUNDED
            self.assertEqual((2, T_OPEN), (r.requestCount, {row['cid']: row['state'] for row in r.channels
                                                            if row['kind'] == 'row'}[chans[0].channel_id.hex()]))
            self.assertEqual([], calls)  # nothing is sent before the confirmation
            self.assertEqual('Close 2 channels and get the funds back…', r.buttonText)
            with mock.patch.object(lw.wallet.network, 'run_from_another_thread',
                                   lambda coro: asyncio.new_event_loop().run_until_complete(coro), create=True):
                r.do_request_close.__wrapped__(r)
                await self.until(lambda: not r.busy)
        self.assertEqual(sorted(c.channel_id for c in chans), sorted(calls))
        self.assertEqual({crm.REQUEST_SENT}, {crm.request_state(lw.wallet.storage.path if lw.wallet.storage else None,
                                                                c.channel_id) for c in chans})

    async def test_one_node_twice_pause_and_one_retry(self):  # amendment A1 (the stand's R1)
        """the second request to the same node is refused once (the peer still holds the first connection): a pause
        before it, one retry; a node that never answered in the batch gets no retry; another node is not delayed"""
        _old, chans, text = self.old_phone(channels=4, seq=7)
        lw = self.phone()
        r = self.restore(lw, self.make(lw))
        self.assertTrue(r.add(text, legacy=True))
        for c in chans:
            lw.channel_backups[c.channel_id]._state = ChannelState.FUNDED
        cids = r.requestable()
        self.assertEqual(4, len(cids))
        n1, n2 = b'\x02' + b'\x01' * 32, b'\x03' + b'\x02' * 32
        node = {cids[0]: n1, cids[1]: n1, cids[2]: n2, cids[3]: n2}
        r._node_of = lambda cid: node[cid]
        sleeps, calls = [], []
        r._sleep = lambda s: sleeps.append(s)
        refused_once = {cids[1]}      # n1 answered before: refused once, then reached
        never = {cids[2], cids[3]}    # n2 never answers in this batch

        async def fake_request(cid, **kw):
            calls.append(cid)
            if cid in never:
                raise ChannelBackupPeerUnreachable(node[cid])
            if cid in refused_once:
                refused_once.discard(cid)
                raise ChannelBackupPeerUnreachable(node[cid])
        with mock.patch.object(lw, 'request_force_close', fake_request), \
                mock.patch.object(lw.wallet.network, 'run_from_another_thread',
                                  lambda coro: asyncio.new_event_loop().run_until_complete(coro), create=True):
            r.do_request_close.__wrapped__(r)
            await self.until(lambda: not r.busy)
        path = lw.wallet.storage.path if lw.wallet.storage else None
        self.assertEqual(([cids[0], cids[1], cids[1], cids[2], cids[3]], [5.0, 10.0, 5.0]), (calls, sleeps))
        self.assertEqual([crm.REQUEST_SENT, crm.REQUEST_SENT, crm.REQUEST_OFFLINE, crm.REQUEST_OFFLINE],
                         [crm.request_state(path, c) for c in cids])

    async def test_a_closed_channel_and_whose_closing(self):  # acceptance 4 (v1 3.4 «Срок»), closes the hole of mutation M1
        """CLOSED by the old phone's own commitment (our part waits for the channel delay) → «…after the channel
        delay»; CLOSED by the other node's → «…by themselves». Which commitment it was is the core's sweep answer
        (create_sweeptxs_for_our_ctx), stubbed here; the row's choice is what is measured."""
        _old, chans, text = self.old_phone(channels=1, seq=2)
        lw = self.phone()
        r = self.restore(lw, self.make(lw))
        self.assertTrue(r.add(text, legacy=True))
        cid = chans[0].channel_id
        cb = lw.channel_backups[cid]
        cb._state = ChannelState.CLOSED
        cb.storage['closing_height'] = ('ee' * 32, 110, None)
        closing_tx = object()
        rows = lambda: {row['cid']: row['state'] for row in r.channels if row['kind'] == 'row'}
        with mock.patch.object(lw.wallet.adb.db, 'get_transaction', lambda txid: closing_tx if txid == 'ee' * 32 else None):
            with mock.patch.object(cb, 'create_sweeptxs_for_our_ctx', lambda tx: {'to_local': 1} if tx is closing_tx else {}):
                ours = rows()[cid.hex()]
            with mock.patch.object(cb, 'create_sweeptxs_for_our_ctx', lambda tx: {}):
                theirs = rows()[cid.hex()]
        self.assertEqual(('Already closed · the funds come after the channel delay', T_CLOSED), (ours, theirs))
        self.assertEqual(0, r.requestCount)  # a closed channel gets no request

    async def test_seed_found_channels_count(self):  # F5
        lw = self.phone()
        cb = ImportedChannelBackupStorage.from_bytes(bytes.fromhex(V.RECORD))
        onchain = OnchainChannelBackupStorage(node_id_prefix=cb.node_id[:4], funding_txid=cb.funding_txid,
                                              funding_index=cb.funding_index, funding_address=cb.funding_address,
                                              is_initiator=True)
        found = ChannelBackup(onchain, lnworker=lw)
        lw._channel_backups[found.channel_id] = found
        r = self.restore(lw, self.make(lw))
        found._state = ChannelState.FUNDED
        rows = [row for row in r.channels if row['kind'] == 'row']
        self.assertEqual(([T_SEED], 1), ([row['state'] for row in rows], r.requestCount))

    async def test_another_node(self):  # Ц20, acceptance 8
        lw = self.phone()
        old = self.phone()
        chan = self.pair(old, own=True, seed=b'\x50' * 32)
        records = [r for _c, r in old.wallet_channel_backup_records()]
        other_node = bytes([3]) + b'\x66' * 32
        text = old.export_channel_backup_records(records, seq=3, node=other_node)
        r = self.restore(lw, self.make(lw))
        self.assertTrue(r.add(text, legacy=True))
        self.assertTrue(r.otherNode)
        headers = [row for row in r.channels if row['kind'] == 'header']
        self.assertEqual([T_OTHER_NODE], [h['state'] for h in headers])
        self.assertIn(chan.channel_id, lw.channel_backups)
        self.assertEqual(0, self.store(lw)['package_seq'])  # another node's number is not this node's counter

    async def test_view_of_a_stopped_place(self):  # Ц22, acceptance 12, 11
        _old, chans, text = self.old_phone(channels=1, seq=9)
        lw = self.phone()
        path = self.file(content=(text + '\n').encode())
        self.add_place(lw, path)
        # fix round 1 (review A A2, the coordinator's decision): «View» → the restore page only for «diverged»
        update_store(lw.wallet.db, lambda st: st['places'][0].update(error='diverged'))
        b = self.make(lw)
        self.pair(lw, own=True, seed=b'\x51' * 32)
        b.refresh_package()
        st = b.state_view()
        self.assertEqual((5, [{'action': 'found', 'text': 'View', 'place': 'f1'}]), (st.number, st.buttons))
        r = self.restore(lw, b)
        r.openPlace('f1')
        await self.until(lambda: r.phase == 'found' or r.sourceError)
        self.assertEqual(('found', ''), (r.phase, r.sourceError))
        self.assertIn(chans[0].channel_id, lw.channel_backups)
        legacy_text = 'channel_backup:' + pw_encode_with_version_and_mac(bytes.fromhex(V.RECORD),
                                                                          lw.wallet.get_fingerprint())
        path2 = self.file('legacy.txt', (legacy_text + '\n').encode())
        self.add_place(lw, path2, pid='f2')
        r2 = self.restore(lw, b)
        r2.openPlace('f2')
        await self.until(lambda: r2.sourceError != '')
        self.assertEqual(T_FOREIGN, r2.sourceError)  # a place the wallet reads itself: the keyed format only
        r3 = self.restore(lw, b)
        self.assertTrue(r3.add(legacy_text, legacy=True))  # the same string the person pasted: accepted

    async def test_later_and_back(self):  # Ц17, acceptance 1-2 (the measure of 2 is also test_qml_channel_backup_writer :378-388)
        lw = self.phone()
        mark_restore_pending(lw.wallet.db)
        path = self.file(content=b'')
        self.add_place(lw, path)
        b = self.make(lw)
        before = (sha(path), os.stat(path).st_mtime_ns)
        r = self.restore(lw, b)
        r.later()
        self.assertEqual('skipped', self.store(lw)['restore'])
        writers = dict(b._writers)
        self.assertEqual(({}, before), (writers, (sha(path), os.stat(path).st_mtime_ns)))
        update_store(lw.wallet.db, lambda st: st.update(restore='done'))
        r.later()
        self.assertEqual('done', self.store(lw)['restore'])


class TestTheChannelPage(_Case):
    """Ц14 / acceptance 9: the node did not answer — a person's text, never repr(e)"""

    async def test_the_offline_text(self):
        from electrum.gui.qml.qewallet import QEWallet
        from electrum.gui.qml.qechanneldetails import QEChannelDetails
        lw = self.phone()
        lw.import_channel_backup_packages([lw.read_channel_backup_source(
            self.old_phone(channels=1)[2], legacy=True).packages[0]])
        cid = next(iter(lw.channel_backups))
        lw.channel_backups[cid]._state = ChannelState.FUNDED
        qw = QEWallet(lw.wallet)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        ds = QEChannelDetails()
        self.addCleanup(delete_qobject, ds)
        self.addCleanup(ds.unregister_callbacks)
        ds.wallet = qw
        ds.channelid = cid.hex()
        failed = []
        ds.channelCloseFailed.connect(lambda m: failed.append(m))
        node_id = lw.channel_backups[cid].node_id

        def unreachable(coro):
            coro.close()
            raise ChannelBackupPeerUnreachable(node_id)
        with mock.patch.object(lw.wallet.network, 'run_from_another_thread', unreachable, create=True):
            ds.do_close_channel.__wrapped__(ds, 'remote_force')
            await self.until(lambda: failed)
        self.assertEqual([f'{node_id.hex()[:16]} did not answer. Try again later.'], failed)
        self.assertEqual(('offline', failed[0]), (ds.backupRequestState, ds.backupOfflineText))


class TestTheListener(_Case):
    """Ц24, GUI part (F1): an import before the history sync gives no tombstone; a mined closing does"""

    async def test_no_tombstone_before_the_history(self):
        _old, chans, text = self.old_phone(channels=1, seq=2)
        lw = self.phone()
        b = self.make(lw)
        r = self.restore(lw, b)
        self.assertTrue(r.add(text, legacy=True))
        cid = chans[0].channel_id
        cb = lw.channel_backups[cid]
        await lw.lnwatcher.check_onchain_situation(cb.get_funding_address(), cb.funding_outpoint.to_str())
        b._compute_package_here()
        records = dict(lw.wallet_channel_backup_records())
        self.assertEqual((ChannelState.OPENING, [], True), (cb.get_state(), self.store(lw)['gone_ids'], cid in records))
        st = {row['cid']: row['state'] for row in r.channels if row['kind'] == 'row'}
        self.assertEqual(T_CHECKING, st[cid.hex()])
        # an onchain (seed-found) backup goes REDEEMED as upstream (E1) — no closing seen: no tombstone either
        onchain = OnchainChannelBackupStorage(node_id_prefix=b'\x02\x03', funding_txid='ab' * 32, funding_index=0,
                                              funding_address=cb.get_funding_address(), is_initiator=True)
        found = ChannelBackup(onchain, lnworker=lw)
        found.update_unfunded_state()
        self.assertEqual(ChannelState.REDEEMED, found.get_state())
        b._on_channel_event(lw.wallet, found)
        self.assertEqual([], self.store(lw)['gone_ids'])
        # an old gone_ids entry of a channel the wallet holds a record of: never a tombstone of its package (F1 (в))
        update_store(lw.wallet.db, lambda st: st['gone_ids'].append(cid.hex()))
        text = b.share_text()
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(text), lw._channel_backup_key())
        self.assertEqual(frozenset(), pkg.gone)


class TestFixRound1(_Case):
    """fix round 1 of the track (reviews A and B): the items with no cell of the reviewers"""

    async def test_a_second_device_place_offers_no_import(self):  # A A2 (the owner's rule §10 (1))
        _old, chans, text = self.old_phone(channels=1, seq=9)
        lw = self.phone()
        path = self.file(content=(text + '\n').encode())
        self.add_place(lw, path)
        update_store(lw.wallet.db, lambda st: st['places'][0].update(error='second_device'))
        b = self.make(lw)
        self.pair(lw, own=True, seed=b'\x52' * 32)
        b.refresh_package()
        st = b.state_view()
        self.assertEqual((5, []), (st.number, st.buttons))
        self.assertIn('Its channels can be added with “Get your Lightning funds back”.', ' '.join(st.lines))

    async def test_one_source_older_and_newer_tombstone(self):  # A N1
        old, chans, text_x = self.old_phone(channels=1, seq=5)
        x = chans[0].channel_id
        other = self.pair(old, own=True, seed=b'\x53' * 32)
        rec_other = old.create_channel_backup(other.channel_id).to_bytes()
        text_newer = old.export_channel_backup_records([rec_other], seq=7, node=old.node_keypair.pubkey, gone=[x])
        lw = self.phone()
        r = self.restore(lw, self.make(lw))
        self.assertTrue(r.add(text_x + '\n' + text_newer, legacy=True))  # ONE source carrying both packages
        rows = {row['cid']: row['state'] for row in r.channels if row['kind'] == 'row'}
        self.assertEqual((False, True, T_CLOSED, [T_ADDED.format(1)]),
                         (x in lw.channel_backups, other.channel_id in lw.channel_backups, rows[x.hex()],
                          [line['text'] for line in r.summary]))

    async def test_a_seed_found_and_an_imported_record_of_one_node(self):  # A N2 (the A1 amendment)
        _old, chans, text = self.old_phone(channels=1, seq=7)
        lw = self.phone()
        r = self.restore(lw, self.make(lw))
        self.assertTrue(r.add(text, legacy=True))
        imported = chans[0].channel_id
        cb = lw.channel_backups[imported]
        cb._state = ChannelState.FUNDED
        rec = ImportedChannelBackupStorage.from_bytes(bytes.fromhex(V.RECORD))
        onchain = OnchainChannelBackupStorage(node_id_prefix=bytes(cb.node_id)[:4], funding_txid=rec.funding_txid,
                                              funding_index=rec.funding_index, funding_address=rec.funding_address,
                                              is_initiator=True)
        found = ChannelBackup(onchain, lnworker=lw)
        lw._channel_backups[found.channel_id] = found
        found._state = ChannelState.FUNDED
        cids = r.requestable()
        self.assertEqual([imported, found.channel_id], cids)
        sleeps, calls, refused = [], [], {found.channel_id}
        r._sleep = lambda sec: sleeps.append(sec)

        async def fake_request(cid, **kw):
            calls.append(cid)
            if cid in refused:
                refused.discard(cid)
                raise ChannelBackupPeerUnreachable(None)
        with mock.patch.object(lw, 'request_force_close', fake_request), \
                mock.patch.object(lw.wallet.network, 'run_from_another_thread',
                                  lambda coro: asyncio.new_event_loop().run_until_complete(coro), create=True):
            r.do_request_close.__wrapped__(r)
            await self.until(lambda: not r.busy)
        # the same node by its prefix: the pause before the second, and its one retry
        self.assertEqual(([imported, found.channel_id, found.channel_id], [5.0, 10.0]), (calls, sleeps))

    async def test_nothing_usable_leaves_the_step_pending(self):  # A N7
        lw = self.phone()
        mark_restore_pending(lw.wallet.db)
        from electrum.lnutil import encrypt_channel_backup_package
        text = encrypt_channel_backup_package([b'\x09\x00' + b'\x00' * 40], lw._channel_backup_key(), seq=3,
                                              node=lw.node_keypair.pubkey)
        r = self.restore(lw, self.make(lw))
        self.assertTrue(r.add(text, legacy=True))
        self.assertEqual(('pending', [T_UNREADABLE_1], 3),
                         (self.store(lw)['restore'], [line['text'] for line in r.summary], self.store(lw)['package_seq']))

    async def test_a_stopped_import_says_so_and_counts_nothing(self):  # B N2
        _old, chans, text = self.old_phone(channels=2, seq=7)
        lw = self.phone()
        b = self.make(lw)
        r = self.restore(lw, b)
        with mock.patch.object(b, 'alive', lambda: False):
            self.assertFalse(r.add(text, legacy=True))
        self.assertEqual(('The wallet stopped before the backup was loaded. Open the wallet and add the backup again.',
                          '0 channels in the backup', 0, 'find'),
                         (r.sourceError, r.foundTitle, r.requestCount, r.phase))

    async def test_the_page_and_the_dialog(self):
        """linter: reads ChannelBackupRestorePage.qml, ChannelBackupRestoreDialog.qml and ChannelBackupRestoreResult.qml
        as text. Falsifier: the visit bound to the CURRENT wallet (A N3), the old path's page opened without its string
        (B N1), «Later» kept after the step is done (B N6), the header of another node made of a pressable list item
        (B N5)"""
        def read(name):
            with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', name), encoding='utf-8') as f:
                return f.read()
        page, dialog, result = (read('ChannelBackupRestorePage.qml'), read('ChannelBackupRestoreDialog.qml'),
                                read('ChannelBackupRestoreResult.qml'))
        self.assertEqual((0, 0), (page.count('wallet: Daemon.currentWallet'), dialog.count('wallet: Daemon.currentWallet')))
        self.assertEqual((1, 1), (page.count('restore.wallet = Daemon.currentWallet'),
                                  dialog.count('restore.wallet = Daemon.currentWallet')))
        self.assertIn('app.pushPage(app.routes.channelBackupRestore, { text: text })', dialog)
        self.assertIn('restore.addText(root.text)', page)
        self.assertIn("restore.stepDone ? qsTranslate('ChannelBackup', 'Close') : qsTranslate('ChannelBackup', 'Later')",
                      page)
        header = result[result.index('id: headerRow'):result.index('id: channelRow')]
        self.assertEqual((0, True), (header.count('M3ListItem'), 'ColumnLayout' in header))


class TestTheLinters(_Case):

    async def test_the_old_path_is_the_dialog(self):
        """linter: reads PaymentFlow.qml as text. Falsifier: «Yes» of «Import Channel Backup?» calling the wrapper
        importChannelBackup again (its «0 of 2») instead of the dialog of the batch import"""
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'PaymentFlow.qml'), encoding='utf-8') as f:
            src = f.read()
        self.assertNotIn('importChannelBackup(', src)
        self.assertIn("Qt.resolvedUrl('ChannelBackupRestoreDialog.qml')", src)
        self.assertIn('{ data: data }', src)

    async def test_the_step_after_the_warnings(self):
        """linter: cuts showStartupWarnings and maybeShowRestoreStep out of main.qml and runs them in a QJSEngine over
        stand-ins. Falsifier: the step pushed before the last warning is closed, twice, for a wallet without Lightning,
        or at once inside the walletLoaded handlers (E9 on the emulator: the Wallets page then stays under the step —
        the push must come later, after every handler of that signal ran: Qt.callLater)"""
        from PyQt6.QtQml import QJSEngine
        with open(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'main.qml'), encoding='utf-8') as f:
            src = f.read()

        def cut(head):
            start = src.index(head)
            return src[start:src.index('\n    }\n', start) + len('\n    }\n')]
        code = (cut('    function showStartupWarnings() {') + cut('    function startupWarningsDone() {')
                + cut('    function maybeShowRestoreStep() {'))
        stands = r'''
var calls = [];
var closedHandlers = [];
var later = [];
var Qt = { callLater: function (f) { calls.push('callLater'); later.push(f) } };
var wallet = { name: 'w1', isLightning: LN, channelBackup: { restorePending: PENDING, walletPath: '/wallets/w1' },
               startupWarnings: [{title: 'w1', message: 'm', key: 'k'}], acknowledgeWarning: function () {} };
var Daemon = { currentWallet: wallet };
var app = {
    _restoreStepShown: {},
    routes: { channelBackupRestore: 'restore' },
    pushPage: function (url, props) { calls.push('push:' + url + ':' + props.firstRun) },
    messageDialog: { createObject: function (parent, props) {
        calls.push('dialog:' + props.title);
        return { accepted: { connect: function () {} }, closed: { connect: function (f) { closedHandlers.push(f) } },
                 open: function () {} };
    } },
    startupWarningsDone: function () { startupWarningsDone() }
};
'''
        # fix round 1 (review B N4): «once per process» is keyed by the wallet's FILE (plan v2 Р8), not its name
        for ln, pending, expected in (('true', 'true',
                                       'dialog:w1,callLater,handlers-done,push:restore:true,again:false,key:/wallets/w1'),
                                      ('false', 'true', 'dialog:w1,callLater,handlers-done,again:false,key:'),
                                      ('true', 'false', 'dialog:w1,callLater,handlers-done,again:false,key:')):
            with self.subTest(lightning=ln, pending=pending):
                engine = QJSEngine()
                result = engine.evaluate(
                    '(function () {\n' + stands.replace('LN', ln).replace('PENDING', pending) + code
                    + '\nshowStartupWarnings();\nwhile (closedHandlers.length) closedHandlers.shift()();\n'
                    + "calls.push('handlers-done');\nwhile (later.length) later.shift()();\n"
                    + "calls.push('again:' + maybeShowRestoreStep());\n"
                    + "calls.push('key:' + Object.keys(app._restoreStepShown).join('|'));\nreturn calls.join(',');\n})()")
                self.assertFalse(result.isError(), result.toString())
                self.assertEqual(expected, result.toString())
