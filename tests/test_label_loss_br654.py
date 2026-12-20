"""BR-654 (track label-loss, research of 18.12.2026; the cure: track labels, plan v2 + edits of its check): the lost label
of an on-chain transaction.

The owner's path: sent on-chain → the transaction is in History (unconfirmed, or later confirmed) → a label on it →
leave the wallet → open it again → the label was empty, "sometimes".

Every cell walks that path on the real objects: an Abstract_Wallet in an encrypted wallet file (as on the phone), the
label set by `wallet.set_label` (what QETxDetails.setLabel calls), the wallet "left" in one of the ways the app is left,
and the file opened again from disk by the daemon's own loader (Daemon._load_wallet). The research's cells were RED on
the base for the causes (a1, a2, b1, b2) and GREEN for the controls; after the cure every cell is green.

  (a) set_label writes the file at once (plan v2 Р1): a process that ended without the wallet's stop keeps it  a1, a2
      a clean stop (Close Platurum? → Yes; the desktop window closed) writes it                              a3
      any other write in between also writes it (why "sometimes" before the cure)                            a4
      import_labels: one write at the end; write_to_disk=False: none; a daemon thread: the write is handed to
      the asyncio loop; delete_address: the label of the deleted address is gone from the file          a5-a8
      a failed write never escapes (logged, the label in memory); a stopped wallet never writes again;
      a closed loop at shutdown, or no loop at all: the label kept in memory                         x1-x4
  (b) RBF bump / cancel: the replacement takes the label of the replaced tx (plan v2 Р3)                  b1, b2
      CPFP: the parent keeps its label, nothing moves                                                     b3
      a chain of bumps, the replacement's own label, no label, the original back, the replaced label kept,
      several replaced, a replacement added off the asyncio thread, a descendant of the replaced tx, an
      incoming tx bumped by its sender, no write inside add_transaction                                 b4-b13
  BR-662 (track send-outcome): «Cancel» keeps the invoice's description (the default label) as its own label; a
      same-output bump writes nothing; typed wins; invoice deleted; bump then cancel; incoming; decrease-payment
                                                                                                   br662_b1-b8
  (c) the tx removed from History and added again (server, reorg, Remove, rebuild): label kept           c1, c2
  (d) two writers at once (labels set while the file is being written): nothing lost                     d1
Expected values: literals written here (the labels, 'x, y' for two joined labels, the counts of writes).
"""
import asyncio
import os
import threading
from unittest import mock

from electrum import SimpleConfig, bitcoin, util
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.daemon import Daemon
from electrum.fee_policy import FixedFeePolicy
from electrum.transaction import PartialTxOutput, Transaction, tx_from_any
from electrum.util import TxMinedInfo
from electrum.wallet import BumpFeeStrategy

from . import ElectrumTestCase, restore_wallet_from_text__for_unittest


KEY = 'p2wpkh:cN9spWsvaxA8taS7DFMxnk1yJD2gaF2PX1npuTpy3vuZFJdwavaw'
PASSWORD = '1234'
LABEL = 'rent for December'


def _coin_to(address: str, value: int, salt: int) -> Transaction:
    """a coin from outside (one input of an unknown prevout, one output to `address`)"""
    spk = bitcoin.address_to_script(address)
    return Transaction(
        '02000000' + '01' + (bytes([salt]) * 32).hex() + '00000000' + '00' + 'fdffffff'
        + '01' + value.to_bytes(8, 'little').hex() + bytes([len(spk)]).hex() + spk.hex()
        + '00000000')


class LabelLossBase(ElectrumTestCase):
    TESTNET = True

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.path = os.path.join(self.electrum_path, 'wallets', 'br654_wallet')
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.outside = bitcoin.hash_to_segwit_addr(b'\x42' * 20, witver=0)  # the payee, not ours

    def wallet_with_sent_tx(self, *, mined: bool):
        """an encrypted wallet file with a mined coin and an on-chain payment sent from it (in the mempool, or mined
        when `mined`), all written to disk — the state after the app synced the payment into History"""
        wallet = restore_wallet_from_text__for_unittest(
            KEY, path=self.path, config=self.config, password=PASSWORD)['wallet']
        self.assertTrue(wallet.storage.is_encrypted())
        addr = wallet.get_addresses()[0]
        coin = _coin_to(addr, 100_000, 0x11)
        wallet.adb.receive_tx_callback(coin, tx_height=TX_HEIGHT_UNCONFIRMED)
        wallet.adb.add_verified_tx(coin.txid(), TxMinedInfo(_height=100, timestamp=1700000001, txpos=1,
                                                            header_hash='01' * 32))
        sent = wallet.make_unsigned_transaction(
            outputs=[PartialTxOutput.from_address_and_value(self.outside, 50_000)], fee_policy=FixedFeePolicy(1000))
        self.assertTrue(sent.is_rbf_enabled())
        wallet.sign_transaction(sent, PASSWORD)
        self.assertTrue(sent.is_complete())
        sent = tx_from_any(sent.serialize())
        wallet.adb.receive_tx_callback(sent, tx_height=TX_HEIGHT_UNCONFIRMED)
        if mined:
            wallet.adb.add_verified_tx(sent.txid(), TxMinedInfo(_height=101, timestamp=1700000601, txpos=2,
                                                                header_hash='02' * 32))
        self.assertIsNotNone(wallet.db.get_transaction(sent.txid()))
        wallet.save_db()  # the app wrote its file after the sync (wallet.on_event_adb_set_up_to_date)
        return wallet, sent

    def open_again(self):
        """the next start of the app: the wallet file read from disk by the daemon's loader"""
        return Daemon._load_wallet(self.path, PASSWORD, config=self.config)


class TestLabelWrittenOnlyLater(LabelLossBase):
    """(a): `set_label` changes the StoredDict in memory and adds a pending patch; the file gets it only from the next
    `save_db()` of some other cause, or from `Abstract_Wallet.stop()`"""

    async def test_a1_label_on_a_mined_tx_then_the_process_ends(self):
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        txid = sent.txid()
        self.assertTrue(wallet.set_label(txid, LABEL))
        self.assertEqual(LABEL, wallet.get_label_for_txid(txid))  # History and the tx page show it now
        self.assertFalse(wallet.db.modified())  # track labels (BR-654 (а), plan v2 Р1): the file was written at once
        # the process ends here without wallet.stop(): the task removed from Recents, the app updated, the system's kill
        again = self.open_again()
        self.assertEqual(
            LABEL, again.get_label_for_txid(txid),
            'BR-654 (a): the label set on a MINED transaction is not in the wallet file once the process ended without '
            'the wallet\'s stop — set_label never writes the file, only a later save_db() of another cause or stop() does')

    async def test_a2_label_on_an_unconfirmed_sent_tx_then_the_process_ends(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        txid = sent.txid()
        self.assertTrue(wallet.set_label(txid, LABEL))
        again = self.open_again()
        self.assertEqual(
            LABEL, again.get_label_for_txid(txid),
            'BR-654 (a): the label set on an UNCONFIRMED sent transaction is not in the wallet file once the process '
            'ended without the wallet\'s stop')

    async def test_a3_control_clean_stop_writes_the_label(self):
        """Close Platurum? → Yes (main.qml onClosing → daemon.stop → wallet.stop) or the desktop window closed"""
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        txid = sent.txid()
        wallet.set_label(txid, LABEL)
        await wallet.stop()
        self.assertEqual(LABEL, self.open_again().get_label_for_txid(txid))

    async def test_a4_control_any_other_write_in_between_takes_the_label_along(self):
        """why "sometimes": any later save_db() writes the whole DB, the label too — here the one after a sync
        (wallet.py on_event_adb_set_up_to_date), as after a new block of our tx or a reconnection to the server"""
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        txid = sent.txid()
        wallet.set_label(txid, LABEL)
        wallet.adb.is_up_to_date = lambda: True  # no network in the cell: the sync is said to be over
        await wallet.on_event_adb_set_up_to_date(wallet.adb)
        self.assertFalse(wallet.db.modified())  # the file was written
        # then the process ends without the wallet's stop, as in a1/a2 — and the label is there
        self.assertEqual(LABEL, self.open_again().get_label_for_txid(txid))


class TestLabelAndANewTxid(LabelLossBase):
    """(b): RBF bump and cancel make a new transaction with a new txid; labels are keyed by txid, nothing moves them"""

    async def test_b1_rbf_bump_leaves_the_label_on_the_replaced_txid(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        old_txid = sent.txid()
        wallet.set_label(old_txid, LABEL)
        # TxDetailsPage «Bump fee» → BumpFeeDialog: QETxRbfFeeBumper.update() calls wallet.bump_fee (qetxfinalizer.py)
        new_tx = wallet.bump_fee(tx=tx_from_any(sent.serialize()), new_fee_rate=20)
        wallet.sign_transaction(new_tx, PASSWORD)
        new_tx = tx_from_any(new_tx.serialize())
        new_txid = new_tx.txid()
        self.assertNotEqual(old_txid, new_txid)
        wallet.adb.receive_tx_callback(new_tx, tx_height=TX_HEIGHT_UNCONFIRMED)  # the replacement reached the mempool
        self.assertIsNone(wallet.db.get_transaction(old_txid))  # the replaced tx left History
        await wallet.stop()  # even a clean close
        again = self.open_again()
        self.assertIsNotNone(again.db.get_transaction(new_txid))
        self.assertEqual(
            LABEL, again.get_label_for_txid(new_txid),
            'BR-654 (b): after «Bump fee» (RBF) the payment in History is the new transaction, and its label is empty: '
            'the label stayed on the replaced txid (%s in the labels: %r)' % (old_txid[:8], again.get_all_labels().get(old_txid)))

    async def test_b2_cancel_leaves_the_label_on_the_replaced_txid(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        old_txid = sent.txid()
        wallet.set_label(old_txid, LABEL)
        new_tx = wallet.dscancel(tx=tx_from_any(sent.serialize()), new_fee_rate=20)  # «Cancel» (QETxCanceller)
        wallet.sign_transaction(new_tx, PASSWORD)
        new_tx = tx_from_any(new_tx.serialize())
        new_txid = new_tx.txid()
        wallet.adb.receive_tx_callback(new_tx, tx_height=TX_HEIGHT_UNCONFIRMED)
        self.assertIsNone(wallet.db.get_transaction(old_txid))
        await wallet.stop()
        self.assertEqual(
            LABEL, self.open_again().get_label_for_txid(new_txid),
            'BR-654 (b): after «Cancel» (double-spend to self) the label stayed on the replaced txid')

    async def test_b3_control_cpfp_keeps_the_parent_label(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        txid = sent.txid()
        wallet.set_label(txid, LABEL)
        child = wallet.cpfp(sent, 2000)
        wallet.sign_transaction(child, PASSWORD)
        child = tx_from_any(child.serialize())
        wallet.adb.receive_tx_callback(child, tx_height=TX_HEIGHT_UNCONFIRMED)
        await wallet.stop()
        again = self.open_again()
        self.assertIsNotNone(again.db.get_transaction(txid))
        self.assertEqual(LABEL, again.get_label_for_txid(txid))


class TestLabelAndHistoryChurn(LabelLossBase):
    """(c): the transaction leaves History and comes back; labels are a separate dict, never pruned with the tx"""

    async def test_c1_control_removed_and_added_again(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        txid = sent.txid()
        wallet.set_label(txid, LABEL)
        wallet.adb.remove_transaction(txid)  # the server dropped it / Remove / a reorg's undo
        self.assertIsNone(wallet.db.get_transaction(txid))
        wallet.adb.receive_tx_callback(sent, tx_height=TX_HEIGHT_UNCONFIRMED)  # and it is back
        await wallet.stop()
        self.assertEqual(LABEL, self.open_again().get_label_for_txid(txid))

    async def test_c2_control_history_cleared_and_synced_again(self):
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        txid = sent.txid()
        wallet.set_label(txid, LABEL)
        await wallet.stop()
        again = self.open_again()
        again.clear_history()  # the history rebuilt from the server (writes the file)
        self.assertIsNone(again.db.get_transaction(txid))
        again2 = self.open_again()
        self.assertEqual(LABEL, again2.get_label_for_txid(txid))  # before the sync brings the tx back
        again2.adb.receive_tx_callback(sent, tx_height=TX_HEIGHT_UNCONFIRMED)
        self.assertEqual(LABEL, again2.get_label_for_txid(txid))


class TestLabelWritersAtOnce(LabelLossBase):
    """(d): labels set on one thread while another writes the file (the asyncio thread's save_db after a sync, as the
    GUI thread sets a label) — StoredDict and JsonDB.write share db.lock, nothing is lost"""

    async def test_d1_control_labels_set_while_the_file_is_written(self):
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        keys = ['%064x' % i for i in range(1, 61)]
        stop = threading.Event()
        errors = []

        def writer():
            try:
                while not stop.is_set():
                    wallet.save_db()
            except Exception as e:  # pragma: no cover
                errors.append(e)

        t = threading.Thread(target=writer, name='writer')
        t.start()
        try:
            for i, key in enumerate(keys):
                wallet.set_label(key, 'label %d' % i)
        finally:
            stop.set()
            t.join()
        self.assertEqual([], errors)
        wallet.save_db()  # the last write of some cause after the last label
        again = self.open_again()
        self.assertEqual({k: 'label %d' % i for i, k in enumerate(keys)},
                         {k: v for k, v in again.get_all_labels().items() if k in keys})



LABEL2 = 'deposit for the flat'


async def _loop_turns(n=5):
    for _ in range(n):
        await asyncio.sleep(0)


class TestLabelWrites(LabelLossBase):
    """(a), the ways a label reaches the file (plan v2 Р1)"""

    async def test_a5_import_labels_writes_once_at_the_end(self):
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        path = os.path.join(self.electrum_path, 'labels.json')
        keys = [sent.txid(), '%064x' % 7, wallet.get_addresses()[0]]
        util.write_json_file(path, {keys[0]: 'one', keys[1]: 'two', keys[2]: 'three'})
        writes = []
        real = wallet.save_db
        wallet.save_db = lambda: writes.append(1) or real()
        wallet.import_labels(path)
        self.assertEqual(1, len(writes))
        again = self.open_again()
        self.assertEqual(['one', 'two', 'three'], [again.get_all_labels().get(k) for k in keys])

    async def test_a6_write_to_disk_false_leaves_the_file(self):
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        self.assertTrue(wallet.set_label(sent.txid(), LABEL, write_to_disk=False))
        self.assertTrue(wallet.db.modified())
        self.assertEqual('', self.open_again().get_label_for_txid(sent.txid()))

    async def test_a7_a_daemon_thread_hands_the_write_to_the_loop(self):
        """the OTP thread of 2FA signing is a daemon thread: JsonDB refuses its writes"""
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        errors = []

        def on_daemon_thread():
            try:
                wallet.set_label(sent.txid(), LABEL)
            except Exception as e:  # pragma: no cover
                errors.append(repr(e))

        t = threading.Thread(target=on_daemon_thread, daemon=True)
        t.start()
        t.join()  # the loop has not run since: the deferred write is still waiting
        self.assertEqual([], errors)
        self.assertEqual(LABEL, wallet.get_label_for_txid(sent.txid()))
        self.assertEqual('', self.open_again().get_label_for_txid(sent.txid()))
        await _loop_turns()
        self.assertEqual(LABEL, self.open_again().get_label_for_txid(sent.txid()))

    async def test_a8_delete_address_removes_its_label_from_the_file(self):
        a1 = bitcoin.hash_to_segwit_addr(b'\x11' * 20, witver=0)
        a2 = bitcoin.hash_to_segwit_addr(b'\x12' * 20, witver=0)
        path = os.path.join(self.electrum_path, 'wallets', 'br654_imported')
        wallet = restore_wallet_from_text__for_unittest(a1 + ' ' + a2, path=path, config=self.config)['wallet']
        self.assertTrue(wallet.set_label(a1, 'shop'))
        self.assertEqual('shop', Daemon._load_wallet(path, None, config=self.config).get_label_for_address(a1))
        wallet.delete_address(a1)
        self.assertEqual({}, {k: v for k, v in Daemon._load_wallet(path, None, config=self.config).get_all_labels().items()
                              if k == a1})


class TestLabelWriteFailures(LabelLossBase):
    """(a), plan v2 E3 + E6: a failed write never escapes; nothing is written once the wallet is stopped"""

    async def test_x1_a_failed_write_is_logged_and_the_label_stays_in_memory(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        old_txid = sent.txid()
        new_tx = wallet.bump_fee(tx=tx_from_any(sent.serialize()), new_fee_rate=20)
        wallet.sign_transaction(new_tx, PASSWORD)
        new_tx = tx_from_any(new_tx.serialize())
        new_txs = []

        def on_new_transaction(w, tx):
            new_txs.append(tx.txid())
        util.register_callback(on_new_transaction, ['new_transaction'])  # (held weakly: the name keeps it)
        with mock.patch.object(wallet, 'save_db', side_effect=OSError('disk full')):
            with self.assertLogs('electrum', level='ERROR') as logs:
                self.assertTrue(wallet.set_label(old_txid, LABEL))  # no exception
                wallet.adb.receive_tx_callback(new_tx, tx_height=TX_HEIGHT_UNCONFIRMED)  # the replacement
                await _loop_turns()
        self.assertTrue(any('disk full' in line for line in logs.output), logs.output)
        self.assertIsNotNone(wallet.db.get_transaction(new_tx.txid()))  # the replacement is in the history
        self.assertIn(new_tx.txid(), new_txs)  # and the wallet told about it
        self.assertEqual(LABEL, wallet.get_label_for_txid(old_txid))
        self.assertEqual(LABEL, wallet.get_label_for_txid(new_tx.txid()))  # carried, in memory

    async def test_x2_no_write_after_the_wallet_stopped_and_its_file_deleted(self):
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        await wallet.stop()
        os.remove(self.path)
        wallet.set_label(sent.txid(), 'immediate')  # the loop thread: the immediate path

        t = threading.Thread(target=lambda: wallet.set_label(sent.txid(), 'deferred'), daemon=True)
        t.start()
        t.join()
        await _loop_turns()
        self.assertEqual('deferred', wallet.get_label_for_txid(sent.txid()))  # memory only
        self.assertFalse(os.path.exists(self.path))


    async def test_x3_a_closed_loop_keeps_the_label_in_memory(self):
        """at shutdown the asyncio loop may refuse the deferred write: call_soon_threadsafe of a closed loop raises
        RuntimeError — caught, logged, the label in memory (plan v2 Р1, the coordinator's decision on check-2). The stand-in
        loop says it runs (trigger_callback asserts that before any listener) and refuses call_soon_threadsafe exactly as
        a closed asyncio loop does"""
        wallet, sent = self.wallet_with_sent_tx(mined=True)

        class Closing:
            def is_running(self):
                return True

            def call_soon_threadsafe(self, *a, **kw):
                raise RuntimeError('Event loop is closed')
        closed = Closing()
        errors = []

        def on_daemon_thread():
            try:
                wallet.set_label(sent.txid(), LABEL)
            except Exception as e:  # pragma: no cover
                errors.append(repr(e))

        with mock.patch.object(util, 'get_asyncio_loop', return_value=closed):
            with self.assertLogs('electrum', level='WARNING') as logs:
                t = threading.Thread(target=on_daemon_thread, daemon=True)
                t.start()
                t.join()
        self.assertEqual([], errors)
        self.assertTrue(any('cannot take its write' in line for line in logs.output), logs.output)
        self.assertEqual(LABEL, wallet.get_label_for_txid(sent.txid()))

    async def test_x4_no_loop_at_all_keeps_the_label_in_memory(self):
        """review A 5 of fix round 1: with no asyncio loop (the global one dropped at shutdown, after the label's callback
        and before its write's hand-off) util.get_asyncio_loop() raises a bare Exception, not RuntimeError — the hand-off
        catches it too: logged, never raised, the label in memory. The state is the real one: the global loop unset while
        the hand-off is called on a daemon thread, as set_label calls it there (a thread with no running loop of its own)"""
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        self.assertTrue(wallet.set_label(sent.txid(), LABEL, write_to_disk=False))
        raised = []

        def on_daemon_thread():
            try:
                wallet._save_db_later()
            except Exception as e:
                raised.append(str(e))

        with self.assertLogs('electrum', level='WARNING') as logs:
            loop, util._asyncio_event_loop = util._asyncio_event_loop, None
            try:
                t = threading.Thread(target=on_daemon_thread, daemon=True)
                t.start()
                t.join()
            finally:
                util._asyncio_event_loop = loop
            self.assertEqual([], raised)
        self.assertTrue(any('cannot take its write' in line for line in logs.output), logs.output)
        self.assertEqual(LABEL, wallet.get_label_for_txid(sent.txid()))


class TestLabelCarried(LabelLossBase):
    """(b), plan v2 Р3: the transaction that replaced ours takes its label"""

    def bump(self, wallet, tx, rate):
        new_tx = wallet.bump_fee(tx=tx_from_any(tx.serialize()), new_fee_rate=rate)
        wallet.sign_transaction(new_tx, PASSWORD)
        return tx_from_any(new_tx.serialize())

    def coins_and_sends(self, wallet, n):
        """n more coins, and one signed payment per coin, made before any of them is in the history"""
        addr = wallet.get_addresses()[0]
        txids = []
        for i in range(n):
            coin = _coin_to(addr, 100_000, 0x21 + i)
            wallet.adb.receive_tx_callback(coin, tx_height=TX_HEIGHT_UNCONFIRMED)
            wallet.adb.add_verified_tx(coin.txid(), TxMinedInfo(_height=100, timestamp=1700000001, txpos=3 + i,
                                                                header_hash='01' * 32))
            txids.append(coin.txid())
        return txids

    def pay(self, wallet, coin_txids, value=50_000):
        by_txid = {c.prevout.txid.hex(): c for c in wallet.get_spendable_coins(None)}  # fresh inputs: signing marks them
        coins = [by_txid[t] for t in coin_txids]
        tx = wallet.make_unsigned_transaction(
            coins=coins, outputs=[PartialTxOutput.from_address_and_value(self.outside, value)],
            fee_policy=FixedFeePolicy(1000))
        tx.set_rbf(True)
        wallet.sign_transaction(tx, PASSWORD)
        return tx_from_any(tx.serialize())

    async def test_b4_a_chain_of_two_bumps(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        wallet.set_label(sent.txid(), LABEL)
        tx2 = self.bump(wallet, sent, 20)
        wallet.adb.receive_tx_callback(tx2, tx_height=TX_HEIGHT_UNCONFIRMED)
        tx3 = self.bump(wallet, tx2, 40)
        wallet.adb.receive_tx_callback(tx3, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        self.assertEqual(LABEL, self.open_again().get_label_for_txid(tx3.txid()))

    async def test_b5_the_replacement_keeps_its_own_label(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        wallet.set_label(sent.txid(), LABEL)
        tx2 = self.bump(wallet, sent, 20)
        wallet.set_label(tx2.txid(), LABEL2)
        wallet.adb.receive_tx_callback(tx2, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        self.assertEqual(LABEL2, self.open_again().get_label_for_txid(tx2.txid()))

    async def test_b6_no_label_nothing_carried(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        before = dict(wallet.get_all_labels())
        tx2 = self.bump(wallet, sent, 20)
        wallet.adb.receive_tx_callback(tx2, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        self.assertEqual(before, wallet.get_all_labels())
        self.assertNotIn(tx2.txid(), self.open_again().get_all_labels())

    async def test_b7_the_original_back_keeps_its_label_and_the_bump_its_own(self):
        """the bump got the label, then its own; the ORIGINAL is mined instead and replaces the bump"""
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        wallet.set_label(sent.txid(), LABEL)
        tx2 = self.bump(wallet, sent, 20)
        wallet.adb.receive_tx_callback(tx2, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        wallet.set_label(tx2.txid(), LABEL2)
        wallet.adb.receive_tx_callback(sent, tx_height=101)  # the original in a block: it replaces the bump
        self.assertIsNone(wallet.db.get_transaction(tx2.txid()))
        await _loop_turns()
        again = self.open_again()
        self.assertEqual((LABEL, LABEL2), (again.get_label_for_txid(sent.txid()), again.get_all_labels().get(tx2.txid())))

    async def test_b8_the_replaced_tx_keeps_its_label(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        wallet.set_label(sent.txid(), LABEL)
        tx2 = self.bump(wallet, sent, 20)
        wallet.adb.receive_tx_callback(tx2, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        self.assertEqual(LABEL, self.open_again().get_all_labels().get(sent.txid()))

    async def test_b9_several_replaced_labels_joined(self):
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        coins = self.coins_and_sends(wallet, 2)
        tx_x = self.pay(wallet, [coins[0]])
        tx_y = self.pay(wallet, [coins[1]])
        both = self.pay(wallet, coins, value=120_000)
        txids = sorted([tx_x.txid(), tx_y.txid()])
        labels = {txids[0]: 'x', txids[1]: 'y'}
        for tx in (tx_x, tx_y):
            wallet.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)
            wallet.set_label(tx.txid(), labels[tx.txid()])
        wallet.adb.receive_tx_callback(both, tx_height=TX_HEIGHT_UNCONFIRMED)
        self.assertIsNone(wallet.db.get_transaction(tx_x.txid()))
        self.assertIsNone(wallet.db.get_transaction(tx_y.txid()))
        await _loop_turns()
        self.assertEqual('x, y', self.open_again().get_label_for_txid(both.txid()))

    async def test_b10_a_replacement_added_off_the_loop_thread(self):
        """a tx added off the asyncio thread (QEWallet.save_tx on the GUI thread): the event goes to the loop, the
        label follows there"""
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        wallet.set_label(sent.txid(), LABEL)
        tx2 = self.bump(wallet, sent, 20)
        t = threading.Thread(target=lambda: wallet.adb.receive_tx_callback(tx2, tx_height=TX_HEIGHT_UNCONFIRMED),
                             daemon=False)
        t.start()
        t.join()
        self.assertIsNotNone(wallet.db.get_transaction(tx2.txid()))
        self.assertEqual('', wallet._labels.get(tx2.txid(), ''))  # the loop has not run yet
        await _loop_turns(10)
        self.assertEqual(LABEL, wallet.get_label_for_txid(tx2.txid()))
        self.assertEqual(LABEL, self.open_again().get_label_for_txid(tx2.txid()))

    async def test_b11_a_descendant_of_the_replaced_tx_gives_nothing(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        wallet.set_label(sent.txid(), 'a')
        child = wallet.cpfp(sent, 2000)
        wallet.sign_transaction(child, PASSWORD)
        child = tx_from_any(child.serialize())
        wallet.adb.receive_tx_callback(child, tx_height=TX_HEIGHT_UNCONFIRMED)
        wallet.set_label(child.txid(), 'c')
        tx2 = self.bump(wallet, sent, 20)
        wallet.adb.receive_tx_callback(tx2, tx_height=TX_HEIGHT_UNCONFIRMED)
        self.assertIsNone(wallet.db.get_transaction(child.txid()))  # removed with the replaced tx
        await _loop_turns()
        again = self.open_again()
        self.assertEqual(('a', 'c'), (again.get_label_for_txid(tx2.txid()), again.get_all_labels().get(child.txid())))

    async def test_b12_an_incoming_tx_bumped_by_its_sender(self):
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        addr = wallet.get_addresses()[0]
        incoming = _coin_to(addr, 70_000, 0x55)
        bumped = _coin_to(addr, 69_000, 0x55)  # the same input, a higher fee
        wallet.adb.receive_tx_callback(incoming, tx_height=TX_HEIGHT_UNCONFIRMED)
        wallet.set_label(incoming.txid(), 'salary')
        wallet.adb.receive_tx_callback(bumped, tx_height=TX_HEIGHT_UNCONFIRMED)
        self.assertIsNone(wallet.db.get_transaction(incoming.txid()))
        await _loop_turns()
        self.assertEqual('salary', self.open_again().get_label_for_txid(bumped.txid()))

    async def test_b13_no_write_inside_add_transaction(self):
        """plan v2 E4: the label moves in memory inside add_transaction (under adb.lock), its write follows later"""
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        wallet.set_label(sent.txid(), LABEL)
        tx2 = self.bump(wallet, sent, 20)
        inside = [False]
        writes = []
        real_add, real_save = wallet.adb.add_transaction, wallet.save_db

        def add_transaction(*a, **kw):
            inside[0] = True
            try:
                return real_add(*a, **kw)
            finally:
                inside[0] = False

        wallet.adb.add_transaction = add_transaction
        wallet.save_db = lambda: writes.append(inside[0]) or real_save()
        wallet.adb.receive_tx_callback(tx2, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        self.assertEqual([False], writes)
        self.assertEqual(LABEL, self.open_again().get_label_for_txid(tx2.txid()))


class TestCancelKeepsTheDescription(LabelLossBase):
    """BR-662 (track send-outcome plan v2 D7): an invoice paid with no typed label shows its description as the
    payment's label (the default label); «Cancel» (pays back to the wallet) would lose it — it is carried as the
    cancelling tx's own label; a replacement that still pays the invoice («Bump fee» with the same outputs) is left
    to its default label. Expected values: the literals MESSAGE, LABEL written here."""

    MESSAGE = 'Order 42'

    def bump(self, wallet, tx, rate):
        new_tx = wallet.bump_fee(tx=tx_from_any(tx.serialize()), new_fee_rate=rate)
        wallet.sign_transaction(new_tx, PASSWORD)
        return tx_from_any(new_tx.serialize())

    def wallet_with_sent_tx(self, *, mined: bool):
        """as LabelLossBase's, in the app's order: the invoice (the payee, 50 000 sat, MESSAGE) saved BEFORE its payment is
        signed and comes back from the server (PaymentFlow.payOnchain: saveInvoice, then signAndSend)"""
        wallet = restore_wallet_from_text__for_unittest(
            KEY, path=self.path, config=self.config, password=PASSWORD)['wallet']
        addr = wallet.get_addresses()[0]
        coin = _coin_to(addr, 100_000, 0x11)
        wallet.adb.receive_tx_callback(coin, tx_height=TX_HEIGHT_UNCONFIRMED)
        wallet.adb.add_verified_tx(coin.txid(), TxMinedInfo(_height=100, timestamp=1700000001, txpos=1,
                                                            header_hash='01' * 32))
        self.invoice = wallet.create_invoice(outputs=[PartialTxOutput.from_address_and_value(self.outside, 50_000)],
                                             message=self.MESSAGE, URI=None)
        wallet.save_invoice(self.invoice)
        sent = wallet.make_unsigned_transaction(
            outputs=[PartialTxOutput.from_address_and_value(self.outside, 50_000)], fee_policy=FixedFeePolicy(1000))
        wallet.sign_transaction(sent, PASSWORD)
        sent = tx_from_any(sent.serialize())
        wallet.adb.receive_tx_callback(sent, tx_height=TX_HEIGHT_UNCONFIRMED)
        if mined:
            wallet.adb.add_verified_tx(sent.txid(), TxMinedInfo(_height=101, timestamp=1700000601, txpos=2,
                                                                header_hash='02' * 32))
        wallet.save_db()
        return wallet, sent

    def invoice_for_sent(self, wallet):
        """the invoice the payment paid (saved before it by wallet_with_sent_tx)"""
        return self.invoice

    def cancel(self, wallet, tx, rate=20):
        new_tx = wallet.dscancel(tx=tx_from_any(tx.serialize()), new_fee_rate=rate)
        wallet.sign_transaction(new_tx, PASSWORD)
        return tx_from_any(new_tx.serialize())

    def bump_less(self, wallet, tx, rate):
        new_tx = wallet.bump_fee(tx=tx_from_any(tx.serialize()), new_fee_rate=rate,
                                 strategy=BumpFeeStrategy.DECREASE_PAYMENT)
        wallet.sign_transaction(new_tx, PASSWORD)
        return tx_from_any(new_tx.serialize())

    async def test_br662_b1_the_page_carries_the_description_before_the_cancel_is_sent(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        self.invoice_for_sent(wallet)
        self.assertEqual(self.MESSAGE, wallet.get_label_for_txid(sent.txid()))  # the default label, nothing typed
        self.assertNotIn(sent.txid(), wallet.get_all_labels())
        cancel = self.cancel(wallet, sent)
        # QETxDetails._carry_label_from: the replaced tx still in History, the cancel not yet stored
        self.assertTrue(wallet.carry_label_to_replacement(cancel.txid(), [sent.txid()], new_tx=cancel))
        self.assertEqual(self.MESSAGE, wallet.get_all_labels().get(cancel.txid()))
        self.assertEqual(self.MESSAGE, self.open_again().get_all_labels().get(cancel.txid()))  # written at once

    async def test_br662_b2_the_core_carries_it_when_the_cancel_comes_from_the_server(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        self.invoice_for_sent(wallet)
        cancel = self.cancel(wallet, sent)
        wallet.adb.receive_tx_callback(cancel, tx_height=TX_HEIGHT_UNCONFIRMED)
        self.assertIsNone(wallet.db.get_transaction(sent.txid()))
        await _loop_turns()
        self.assertEqual(self.MESSAGE, wallet.get_all_labels().get(cancel.txid()))
        self.assertEqual(self.MESSAGE, self.open_again().get_all_labels().get(cancel.txid()))

    async def test_br662_b3_a_bump_with_the_same_outputs_writes_nothing(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        self.invoice_for_sent(wallet)
        before = dict(wallet.get_all_labels())
        tx2 = self.bump(wallet, sent, 20)
        self.assertFalse(wallet.carry_label_to_replacement(tx2.txid(), [sent.txid()], new_tx=tx2))  # the page path
        wallet.adb.receive_tx_callback(tx2, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        self.assertEqual(before, wallet.get_all_labels())
        self.assertEqual(self.MESSAGE, wallet.get_label_for_txid(tx2.txid()))  # its default label, as before

    async def test_br662_b4_a_typed_label_is_carried_as_before(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        self.invoice_for_sent(wallet)
        wallet.set_label(sent.txid(), LABEL)
        cancel = self.cancel(wallet, sent)
        wallet.adb.receive_tx_callback(cancel, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        self.assertEqual(LABEL, self.open_again().get_all_labels().get(cancel.txid()))

    async def test_br662_b5_the_cancel_keeps_it_when_the_invoice_is_deleted(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        invoice = self.invoice_for_sent(wallet)
        cancel = self.cancel(wallet, sent)
        wallet.adb.receive_tx_callback(cancel, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        wallet.delete_invoice(invoice.get_id())
        self.assertEqual(self.MESSAGE, self.open_again().get_label_for_txid(cancel.txid()))

    async def test_br662_b6_a_cancel_of_a_bump(self):
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        self.invoice_for_sent(wallet)
        tx2 = self.bump(wallet, sent, 20)
        wallet.adb.receive_tx_callback(tx2, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        self.assertNotIn(tx2.txid(), wallet.get_all_labels())
        cancel = self.cancel(wallet, tx2, rate=40)
        wallet.adb.receive_tx_callback(cancel, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        self.assertEqual(self.MESSAGE, self.open_again().get_all_labels().get(cancel.txid()))

    async def test_br662_b7_an_incoming_tx_bumped_by_its_sender_takes_no_description(self):
        wallet, sent = self.wallet_with_sent_tx(mined=True)
        self.invoice_for_sent(wallet)
        addr = wallet.get_addresses()[0]
        incoming = _coin_to(addr, 70_000, 0x56)
        bumped = _coin_to(addr, 69_000, 0x56)
        wallet.adb.receive_tx_callback(incoming, tx_height=TX_HEIGHT_UNCONFIRMED)
        before = dict(wallet.get_all_labels())
        wallet.adb.receive_tx_callback(bumped, tx_height=TX_HEIGHT_UNCONFIRMED)
        self.assertIsNone(wallet.db.get_transaction(incoming.txid()))
        await _loop_turns()
        self.assertEqual(before, wallet.get_all_labels())

    async def test_br662_b8_a_bump_that_decreases_the_payment_keeps_the_description(self):
        """the bump pays the payee less than the invoice asks: no longer its payment — the description is carried"""
        wallet, sent = self.wallet_with_sent_tx(mined=False)
        self.invoice_for_sent(wallet)
        tx2 = self.bump_less(wallet, sent, 20)
        self.assertLess(sum(o.value for o in tx2.outputs() if o.address == self.outside), 50_000)
        wallet.adb.receive_tx_callback(tx2, tx_height=TX_HEIGHT_UNCONFIRMED)
        await _loop_turns()
        self.assertEqual(self.MESSAGE, self.open_again().get_all_labels().get(tx2.txid()))
