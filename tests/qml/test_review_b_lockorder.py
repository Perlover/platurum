"""Reviewer B probe P2b (standalone, runs on base 67dfb1aab and on tip 15a473151): the import of a channel backup
(the wrapper import_channel_backup, present in both) against a history sync. The sync takes wallet.lock (= adb.lock)
and then db.lock (address_synchronizer.add_transaction: `with self.lock` :308, `self.db.get_transaction` @locked :324).
An import that holds db.lock while it takes wallet.lock (set_reserved_state_of_address) deadlocks with it.
Two threads, a barrier, a timeout on every wait: never hangs."""
import threading
from unittest import mock

from electrum.lnchannel import ChannelBackup
from electrum.lnutil import ImportedChannelBackupStorage

from .. import ElectrumTestCase
from ..channel_backup_helpers import wallet_from_text, ELECTRUM_WORDS
from ..lnhelpers import create_test_channels
from .qt_util import create_qcoreapplication


class TestReviewBP2bLockOrder(ElectrumTestCase):
    TEST_ANCHOR_CHANNELS = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def test_the_import_against_a_history_sync(self):
        old = wallet_from_text(self, ELECTRUM_WORDS, passphrase='alice')
        peer = self.create_mock_lnwallet(name='peer')
        peer.config.TEST_LN_OPEN_SRK_CHANNELS = old.config.TEST_LN_OPEN_SRK_CHANNELS
        mine, _theirs = create_test_channels(alice_lnwallet=old, bob_lnwallet=peer, random_seed=b'\x44' * 32)
        old._add_channel(mine)
        records = [r for _cid, r in old.wallet_channel_backup_records()]
        text = old.export_channel_backup_records(records, seq=7, node=old.node_keypair.pubkey)
        lw = wallet_from_text(self, ELECTRUM_WORDS, passphrase='alice')
        wallet = lw.wallet
        probe = ChannelBackup(ImportedChannelBackupStorage.from_bytes(records[0]), lnworker=lw)
        addrs = list(probe.get_wallet_addresses_channel_might_want_reserved())
        facts = {'is_mine': [wallet.is_mine(a) for a in addrs]}
        result = {}
        s_holds, g_in = threading.Event(), threading.Event()
        orig = wallet.set_reserved_addresses_for_chan

        def hooked(chan, *, reserved):
            result['import_holds_db_lock'] = wallet.db.lock._is_owned()
            g_in.set()
            return orig(chan, reserved=reserved)

        def sync_side():
            with wallet.lock:
                s_holds.set()
                result['import_reached_reserve'] = g_in.wait(5)
                got = wallet.db.lock.acquire(timeout=2)
                result['sync_got_db_lock'] = got
                if got:
                    wallet.db.lock.release()

        def import_side():
            s_holds.wait(5)
            try:
                lw.import_channel_backup(text)
                result['imported'] = True
            except Exception as e:
                result['error'] = type(e).__name__

        with mock.patch.object(wallet, 'set_reserved_addresses_for_chan', hooked):
            ts = threading.Thread(target=sync_side, daemon=True)
            ti = threading.Thread(target=import_side, daemon=False)
            ts.start()
            ti.start()
            ts.join(15)
            ti.join(15)
        print('P2b facts', facts, 'result', result)
        self.assertFalse(ts.is_alive() or ti.is_alive(), result)
        self.assertEqual({'import_reached_reserve': True, 'import_holds_db_lock': False, 'sync_got_db_lock': True,
                          'imported': True},
                         {k: result.get(k) for k in ('import_reached_reserve', 'import_holds_db_lock',
                                                     'sync_got_db_lock', 'imported')}, (facts, result))
