"""Reviewer B probes (track restore-lightning, tip 15a473151) — NOT part of the tree; copied into tests/qml/ of a copy.

P1 (reviewer A's predicted break, plan v2 Р15 (в) + §2 + E5): T = (gone_ids ∪ the visit's tombstones) − (live ∪ the
   wallet's records) — a stale or false tombstone never takes a held record out of the button.
P2 (reviewer A's lock order): the import must not hold db.lock while it takes wallet.lock (= adb.lock), because the
   history sync takes them the other way round (address_synchronizer.add_transaction: `with self.lock` :308, then
   `self.db.get_transaction` @locked :324). Two threads, a barrier, a timeout on every wait: it never hangs.
P3 (acceptance 9, «Retry»): the channel page and its close dialog hold two QEChannelDetails of one channel
   (ChannelDetailsPage.qml:502, CloseChannelDialog.qml:182); after the dialog's request reached the node, the page's
   object must notify, or the page keeps «… did not answer» and «Retry» on screen.
P4 (acceptance 4 «the button counts only open channels where a request makes sense»): after a batch whose requests
   all reached the node, what the button still offers.
"""
import asyncio
import threading
from unittest import mock

from electrum.lnchannel import ChannelState
from electrum.lnutil import ImportedChannelBackupStorage
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml.qechannelbackup import update_store

from .qt_util import delete_qobject
from .test_qml_channel_backup_restore import _Case


class TestReviewBP1HeldTombstone(_Case):

    async def test_a_stale_gone_ids_entry(self):
        _old, chans, text = self.old_phone(channels=1, seq=7)
        lw = self.phone()
        r = self.restore(lw, self.make(lw))
        self.assertTrue(r.add(text, legacy=True))
        cid = chans[0].channel_id
        lw.channel_backups[cid]._state = ChannelState.FUNDED
        self.assertEqual(1, r.requestCount)
        update_store(lw.wallet.db, lambda st: st['gone_ids'].append(cid.hex()))  # a v40/v41 entry of the F1 kind
        self.assertEqual(([cid], 1), (r.requestable(), r.requestCount))

    async def test_a_later_package_tombstones_a_held_record(self):
        old, chans, text = self.old_phone(channels=1, seq=7)
        cid = chans[0].channel_id
        other = self.pair(old, own=True, seed=b'\x3a' * 32)
        rec_other = old.create_channel_backup(other.channel_id).to_bytes()
        text_tomb = old.export_channel_backup_records([rec_other], seq=9, node=old.node_keypair.pubkey, gone=[cid])
        lw = self.phone()
        r = self.restore(lw, self.make(lw))
        self.assertTrue(r.add(text, legacy=True))
        self.assertTrue(r.add(text_tomb, legacy=True))
        self.assertIn(cid, lw.channel_backups)  # a false tombstone erases nothing (plan v2 §2)
        lw.channel_backups[cid]._state = ChannelState.FUNDED
        self.assertIn(cid, r.requestable())  # its row and its button go by the history


class TestReviewBP2LockOrder(_Case):

    async def test_the_import_against_a_history_sync(self):
        _old, chans, text = self.old_phone(channels=1, seq=7)
        lw = self.phone()
        wallet = lw.wallet
        pkgs = lw.read_channel_backup_source(text, legacy=True).packages
        blob = pkgs[0].records[0]
        from electrum.lnchannel import ChannelBackup
        probe = ChannelBackup(ImportedChannelBackupStorage.from_bytes(blob), lnworker=lw)
        addrs = list(probe.get_wallet_addresses_channel_might_want_reserved())
        facts = {'addresses': len(addrs), 'is_mine_really': [wallet.is_mine(a) for a in addrs]}
        # on a phone the to_remote of a static-remotekey channel IS a wallet address (lnchannel.py:790-798); the mock
        # wallet's channels use random keys, so is_mine is answered True for that address only
        real_is_mine = wallet.is_mine
        result = {}
        s_holds, g_in_db = threading.Event(), threading.Event()
        orig = wallet.set_reserved_addresses_for_chan

        def hooked(chan, *, reserved):
            result['import_holds_db_lock'] = wallet.db.lock._is_owned()
            g_in_db.set()
            return orig(chan, reserved=reserved)

        def sync_side():  # the order of address_synchronizer.add_transaction: wallet.lock, then db.lock
            with wallet.lock:
                s_holds.set()
                result['import_reached_reserve'] = g_in_db.wait(5)
                got = wallet.db.lock.acquire(timeout=2)
                result['sync_got_db_lock'] = got
                if got:
                    wallet.db.lock.release()

        def import_side():
            s_holds.wait(5)
            try:
                result['outcomes'] = [o for _i, _c, o in lw.import_channel_backup_packages(pkgs)]
            except Exception as e:
                result['error'] = type(e).__name__

        with mock.patch.object(wallet, 'set_reserved_addresses_for_chan', hooked), \
                mock.patch.object(wallet, 'is_mine', lambda a: True if a in addrs else real_is_mine(a)):
            ts = threading.Thread(target=sync_side, daemon=True)
            ti = threading.Thread(target=import_side, daemon=False)  # the db refuses writes from a daemon thread
            ts.start()
            ti.start()
            ts.join(15)
            ti.join(15)
        print('P2 facts', facts, 'result', result)
        self.assertFalse(ts.is_alive() or ti.is_alive(), result)
        self.assertEqual({'import_reached_reserve': True, 'import_holds_db_lock': False, 'sync_got_db_lock': True},
                         {k: result.get(k) for k in ('import_reached_reserve', 'import_holds_db_lock',
                                                     'sync_got_db_lock')}, (facts, result))


class TestReviewBP3ChannelPageRetry(_Case):

    async def test_the_page_hears_the_dialog_s_request(self):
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
        path = lw.wallet.storage.path if lw.wallet.storage else None
        crm.note_request(path, cid, crm.REQUEST_OFFLINE)  # the restore page's batch did not reach the node

        def details():
            d = QEChannelDetails()
            self.addCleanup(delete_qobject, d)
            self.addCleanup(d.unregister_callbacks)
            d.wallet = qw
            d.channelid = cid.hex()
            return d
        page, dialog = details(), details()   # ChannelDetailsPage.qml:502 and CloseChannelDialog.qml:182
        self.assertEqual('offline', page.backupRequestState)  # the page shows «… did not answer» + «Retry»
        heard = []
        page.backupRequestChanged.connect(lambda: heard.append('backupRequestChanged'))
        page.channelChanged.connect(lambda: heard.append('channelChanged'))
        ok = []
        dialog.channelCloseSuccess.connect(lambda: ok.append(1))
        with mock.patch.object(lw.wallet.network, 'run_from_another_thread', lambda coro: coro.close(), create=True):
            dialog.do_close_channel.__wrapped__(dialog, 'remote_force')   # «Retry» → the dialog → «Close channel»
            await self.until(lambda: ok)
        await self.until(lambda: heard, timeout=1.0)
        self.assertEqual(([1], 'sent'), (ok, page.backupRequestState))  # the memory says sent ...
        self.assertNotEqual([], heard)  # ... and the page's object must tell QML to read it again


class TestReviewBP4ButtonAfterSent(_Case):

    async def test_what_the_button_offers_after_every_request_reached(self):
        _old, chans, text = self.old_phone(channels=2, seq=7)
        lw = self.phone()
        r = self.restore(lw, self.make(lw))
        self.assertTrue(r.add(text, legacy=True))
        for c in chans:
            lw.channel_backups[c.channel_id]._state = ChannelState.FUNDED
        calls = []

        async def fake(cid, **kw):
            calls.append(cid)
        with mock.patch.object(lw, 'request_force_close', fake), \
                mock.patch.object(lw.wallet.network, 'run_from_another_thread',
                                  lambda coro: asyncio.new_event_loop().run_until_complete(coro), create=True):
            r.do_request_close.__wrapped__(r)
            await self.until(lambda: not r.busy)
            rows = [row['state'] for row in r.channels if row['kind'] == 'row']
            after = (r.requestCount, r.buttonText, rows)
            r.do_request_close.__wrapped__(r)
            await self.until(lambda: not r.busy)
        print('P4 after the batch:', after, 'calls', len(calls))
        self.assertEqual(0, after[0], after)


class TestReviewBP5SeedFoundUnknownNode(_Case):
    """lens 9: the REAL ChannelDB.get_node_by_prefix (channel_db.py:1210-1215) RAISES Exception('node not found') for
    a node the map does not know (a new phone whose gossip has not synced yet); the comment at lnworker.py:6199-6200
    says every way that does not reach the node is ONE typed outcome (ChannelBackupPeerUnreachable). A channel found
    from the seed (counted by the button, plan v2 F5) takes that path."""

    async def test_the_map_does_not_know_the_node(self):
        import types as _types
        from electrum.channel_db import ChannelDB
        from electrum.lnchannel import ChannelBackup
        from electrum.lnutil import OnchainChannelBackupStorage
        from electrum.lnworker import ChannelBackupPeerUnreachable
        from .. import channel_backup_vectors as V
        lw = self.phone()
        cb = ImportedChannelBackupStorage.from_bytes(bytes.fromhex(V.RECORD))
        onchain = OnchainChannelBackupStorage(node_id_prefix=cb.node_id[:4], funding_txid=cb.funding_txid,
                                              funding_index=cb.funding_index, funding_address=cb.funding_address,
                                              is_initiator=True)
        found = ChannelBackup(onchain, lnworker=lw)
        lw._channel_backups[found.channel_id] = found
        empty_map = _types.SimpleNamespace(lock=threading.RLock(), _addresses={})

        class _Db:
            def get_node_by_prefix(self, prefix):
                return ChannelDB.get_node_by_prefix(empty_map, prefix)  # the real method, an empty map

            def get_node_addresses(self, node_id):
                return []
        raised = None
        with mock.patch.object(lw.network, 'channel_db', _Db(), create=True), \
                mock.patch.object(lw, 'uses_trampoline', lambda: False):
            try:
                await lw._request_force_close_from_backup(found.channel_id)
            except Exception as e:
                raised = e
        print('P5 raised', type(raised).__name__, raised)
        self.assertIsInstance(raised, ChannelBackupPeerUnreachable)


class TestReviewBP2cSecondCycle(_Case):
    """F2, the second cycle: the import holds db.lock and then takes the lnworker's lock (lnworker.py:6103/6108); the
    watcher's remove_channel takes the lnworker's lock and then db.lock (lnworker.py:5445-5447). The import's `alive` is
    asked right after db.lock is taken: the barrier point. Timeouts everywhere."""

    async def test_the_import_against_remove_channel(self):
        _old, chans, text = self.old_phone(channels=1, seq=7)
        lw = self.phone()
        pkgs = lw.read_channel_backup_source(text, legacy=True).packages
        result = {}
        s_holds, g_in = threading.Event(), threading.Event()

        def alive():
            result['import_holds_db_lock'] = lw.db.lock._is_owned()
            g_in.set()
            return True

        def remove_side():  # the order of remove_channel: the lnworker's lock, then db.lock
            with lw.lock:
                s_holds.set()
                result['import_in_db_section'] = g_in.wait(5)
                got = lw.db.lock.acquire(timeout=2)
                result['remove_got_db_lock'] = got
                if got:
                    lw.db.lock.release()

        def import_side():
            s_holds.wait(5)
            try:
                result['outcomes'] = [o for _i, _c, o in lw.import_channel_backup_packages(pkgs, alive=alive)]
            except Exception as e:
                result['error'] = type(e).__name__

        ts = threading.Thread(target=remove_side, daemon=True)
        ti = threading.Thread(target=import_side, daemon=False)
        ts.start()
        ti.start()
        ts.join(15)
        ti.join(15)
        print('P2c result', result)
        self.assertFalse(ts.is_alive() or ti.is_alive(), result)
        self.assertEqual({'import_in_db_section': True, 'remove_got_db_lock': True},
                         {k: result.get(k) for k in ('import_in_db_section', 'remove_got_db_lock')}, result)
