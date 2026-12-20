"""BR-654 (track label-loss, research of 18.12.2026; the cure: track labels, plan v2 + edits of its check) and BR-657 (the
label typed in the on-chain payment window): the owner's path through the objects of the Material 3 GUI.

  q1 — History → the tx page → ✎ → «Save» (TxDetailsPage.qml: txdetails.setLabel) → the process ends without the
       wallet's stop → the app opens the file again: the label is there (RED on the base)
  q2 — the tx page with its label → «Bump fee» → BumpFeeDialog.onAccepted sets `txdetails.rawtx` to the new tx:
       the page and the wallet have the label for the new txid (RED on the base)
  q3 — «CPFP» puts the child on the page: nothing carried to it
  q4, q5 — the address page and the Lightning payment page: their «Save» writes the file at once (one core path)
  q7 — BR-662 (track send-outcome): «Cancel» on the page carries the invoice's description (the default label) as the
       new tx's own label; a «Bump fee» of the same outputs writes nothing
  q6 — the `wallet` binding of the page changed: the label goes to the wallet the tx was loaded from
  a1t — the slot called on a thread that is neither a daemon nor the asyncio loop (the phone's Qt main thread): the
       file holds the label when the call returns
  x1q, x2q — a failed write: the payment's `finished` still comes, the label in memory; a stopped wallet whose file
       was deleted: setLabel writes nothing
  f1-f6 — BR-657: the label given to the payment's TxFinalizer is on the tx once its txid is final (sign and send,
       sign for a co-signer, save for a watch-only wallet), in the file without the wallet's stop, carried by «Bump
       fee»; nothing typed — no label; the field's prefill is the URI's BIP21 `label`, '' for an invoice saved without
       a label (BR-673: a label kept by «Save» — tests/qml/test_qml_invoice_label_saved.py)
Expected values: literals written here (the labels, the texts of the URIs, the finished signal's arguments).
"""
import asyncio
import gc
import os
import threading
from unittest import mock

from electrum import SimpleConfig, bitcoin
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.daemon import Daemon
from electrum.fee_policy import FixedFeePolicy
from electrum.gui.qml.qeaddressdetails import QEAddressDetails
from electrum.gui.qml.qeinvoice import QEInvoice, QEInvoiceParser
from electrum.gui.qml.qelnpaymentdetails import QELnPaymentDetails
from electrum.gui.qml.qetxdetails import QETxDetails
from electrum.gui.qml.qetypes import QEAmount
from electrum.gui.qml.qetxfinalizer import QETxFinalizer
from electrum.payment_identifier import PaymentIdentifier
from electrum.gui.qml.qewallet import QEWallet
from electrum.transaction import PartialTxOutput, Transaction, tx_from_any
from electrum.util import TxMinedInfo

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from .qt_util import create_qcoreapplication, delete_qobject


KEY = 'p2wpkh:cN9spWsvaxA8taS7DFMxnk1yJD2gaF2PX1npuTpy3vuZFJdwavaw'
PASSWORD = '1234'
LABEL = 'rent for December'


class TestTxPageLabel(ElectrumTestCase):
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.addClassCleanup(gc.collect)
        create_qcoreapplication(cls)

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.path = os.path.join(self.electrum_path, 'wallets', 'br654_wallet')
        os.makedirs(os.path.dirname(self.path), exist_ok=True)

    def wallet_with_sent_tx(self, *, path, password, mined, before_payment=None):
        wallet = restore_wallet_from_text__for_unittest(
            KEY, path=path, config=self.config, password=password)['wallet']
        if before_payment:  # (q7: an invoice saved before its payment, as the app saves it)
            before_payment(wallet)
        addr = wallet.get_addresses()[0]
        spk = bitcoin.address_to_script(addr)
        coin = Transaction(
            '02000000' + '01' + '11' * 32 + '00000000' + '00' + 'fdffffff'
            + '01' + (100_000).to_bytes(8, 'little').hex() + bytes([len(spk)]).hex() + spk.hex() + '00000000')
        wallet.adb.receive_tx_callback(coin, tx_height=TX_HEIGHT_UNCONFIRMED)
        wallet.adb.add_verified_tx(coin.txid(), TxMinedInfo(_height=100, timestamp=1700000001, txpos=1,
                                                            header_hash='01' * 32))
        outside = bitcoin.hash_to_segwit_addr(b'\x42' * 20, witver=0)
        sent = wallet.make_unsigned_transaction(
            outputs=[PartialTxOutput.from_address_and_value(outside, 50_000)], fee_policy=FixedFeePolicy(1000))
        wallet.sign_transaction(sent, password)
        sent = tx_from_any(sent.serialize())
        wallet.adb.receive_tx_callback(sent, tx_height=TX_HEIGHT_UNCONFIRMED)
        if mined:
            wallet.adb.add_verified_tx(sent.txid(), TxMinedInfo(_height=101, timestamp=1700000601, txpos=2,
                                                                header_hash='02' * 32))
        wallet.save_db()
        return wallet, sent

    def page(self, wallet, txid):
        qewallet = QEWallet(wallet)
        self.addCleanup(delete_qobject, qewallet)
        self.addCleanup(qewallet.unregister_callbacks)
        txdetails = QETxDetails()
        self.addCleanup(delete_qobject, txdetails)
        self.addCleanup(txdetails.unregister_callbacks)
        txdetails.wallet = qewallet
        txdetails.txid = txid  # TxDetailsPage opened from History (Component.onCompleted: txdetails.txid = root.txid)
        return txdetails

    async def test_q1_label_saved_on_the_tx_page_then_the_process_ends(self):
        for mined in (False, True):
            with self.subTest(mined=mined):
                path = self.path + ('_mined' if mined else '_mempool')
                wallet, sent = self.wallet_with_sent_tx(path=path, password=PASSWORD, mined=mined)
                txid = sent.txid()
                txdetails = self.page(wallet, txid)
                self.assertEqual('', txdetails.label)
                txdetails.setLabel(LABEL)  # ✎ → the label → «Save» (TxDetailsPage.qml labelEditRow)
                self.assertEqual(LABEL, txdetails.label)
                self.assertEqual(LABEL, wallet.get_label_for_txid(txid))  # the History row shows it as well
                # the user leaves: the task removed from Recents / the app updated / the system's kill — no wallet.stop()
                again = Daemon._load_wallet(path, PASSWORD, config=self.config)
                self.assertEqual(
                    LABEL, again.get_label_for_txid(txid),
                    'BR-654 (a): the label saved on the transaction page (%s tx) is not in the wallet file once the '
                    'process ended without the wallet\'s stop' % ('mined' if mined else 'unconfirmed'))

    async def test_q2_bump_fee_on_the_tx_page_drops_the_label(self):
        wallet, sent = self.wallet_with_sent_tx(path=None, password=None, mined=False)
        old_txid = sent.txid()
        txdetails = self.page(wallet, old_txid)
        txdetails.setLabel(LABEL)
        # «Bump fee» → BumpFeeDialog accepted: txdetails.rawtx = rbffeebumper.getNewTx() (= str(wallet.bump_fee(...)))
        new_tx = wallet.bump_fee(tx=tx_from_any(sent.serialize()), new_fee_rate=20)
        txdetails.rawtx = str(new_tx)
        new_txid = txdetails.txid
        self.assertTrue(new_txid)
        self.assertNotEqual(old_txid, new_txid)
        self.assertEqual(
            LABEL, txdetails.label,
            'BR-654 (b): right after «Bump fee» the transaction page shows no label: the page now reads the label of '
            'the new txid, and nothing moved it there')
        self.assertEqual(
            LABEL, wallet.get_label_for_txid(new_txid),
            'BR-654 (b): the wallet has no label for the bumped transaction (it stays on %s)' % old_txid[:8])


    async def test_q7_cancel_on_the_tx_page_keeps_the_invoice_description(self):
        """BR-662 (track send-outcome plan v2 D7): a payment of an invoice with a description and no typed label →
        «Cancel» (CancelTxDialog.onAccepted: txdetails.rawtx = the cancelling tx) → the page and the wallet have the
        description as the new tx's own label; a «Bump fee» of the same outputs gets nothing written (q2's contrast)"""
        # the app's order: the invoice saved, then its payment signed and back from the server (the payment of
        # wallet_with_sent_tx: the outside address, 50 000 sat)
        outside = bitcoin.hash_to_segwit_addr(b'\x42' * 20, witver=0)
        wallet, sent = self.wallet_with_sent_tx(path=None, password=None, mined=False, before_payment=lambda w: (
            w.save_invoice(w.create_invoice(outputs=[PartialTxOutput.from_address_and_value(outside, 50_000)],
                                            message='Order 42', URI=None))))
        txdetails = self.page(wallet, sent.txid())
        self.assertEqual('Order 42', txdetails.label)  # the default label
        bump = wallet.bump_fee(tx=tx_from_any(sent.serialize()), new_fee_rate=20)
        txdetails.rawtx = str(bump)
        self.assertNotIn(txdetails.txid, wallet.get_all_labels())
        txdetails2 = self.page(wallet, sent.txid())
        cancel = wallet.dscancel(tx=tx_from_any(sent.serialize()), new_fee_rate=20)
        txdetails2.rawtx = str(cancel)
        self.assertEqual(('Order 42', 'Order 42'), (txdetails2.label, wallet.get_all_labels().get(txdetails2.txid)))

    def qewallet_of(self, wallet):
        qewallet = QEWallet(wallet)
        self.addCleanup(delete_qobject, qewallet)
        self.addCleanup(qewallet.unregister_callbacks)
        return qewallet

    async def test_q3_cpfp_on_the_tx_page_carries_nothing(self):
        wallet, sent = self.wallet_with_sent_tx(path=None, password=None, mined=False)
        txdetails = self.page(wallet, sent.txid())
        txdetails.setLabel(LABEL)
        child = wallet.cpfp(sent, 2000)  # CpfpDialog.onAccepted: txdetails.rawtx = cpfpfeebumper.getNewTx()
        txdetails.rawtx = str(child)
        self.assertEqual(child.txid(), txdetails.txid)
        self.assertEqual('', txdetails.label)
        self.assertNotIn(child.txid(), wallet.get_all_labels())

    async def test_q4_the_address_page_writes_at_once(self):
        wallet, sent = self.wallet_with_sent_tx(path=self.path, password=PASSWORD, mined=True)
        addr = wallet.get_addresses()[0]
        details = QEAddressDetails()
        self.addCleanup(delete_qobject, details)
        details.wallet = self.qewallet_of(wallet)
        details.address = addr
        details.setLabel('savings')
        self.assertEqual('savings', Daemon._load_wallet(self.path, PASSWORD, config=self.config).get_label_for_address(addr))

    async def test_q5_the_lightning_payment_page_writes_at_once(self):
        wallet, sent = self.wallet_with_sent_tx(path=self.path, password=PASSWORD, mined=True)
        key = '77' * 32  # a payment hash
        details = QELnPaymentDetails()
        self.addCleanup(delete_qobject, details)
        details.wallet = self.qewallet_of(wallet)
        with mock.patch.object(QELnPaymentDetails, 'update'):  # (no Lightning history in this wallet to read)
            details.key = key
        details.setLabel('coffee')
        self.assertEqual('coffee', Daemon._load_wallet(self.path, PASSWORD, config=self.config).get_all_labels().get(key))

    async def test_q6_the_label_goes_to_the_wallet_the_tx_came_from(self):
        wallet, sent = self.wallet_with_sent_tx(path=self.path, password=PASSWORD, mined=True)
        other_path = self.path + '_other'
        other = restore_wallet_from_text__for_unittest(
            'p2wpkh:cQUdWZehnGDwGn7CSc911cJBcWTAcnyzpLoJYTsFNYW1w6iaq7Nw', path=other_path, config=self.config,
            password=PASSWORD)['wallet']
        txdetails = self.page(wallet, sent.txid())
        txdetails.wallet = self.qewallet_of(other)  # Daemon.currentWallet changed before the page was left
        txdetails.setLabel(LABEL)
        self.assertEqual(LABEL, Daemon._load_wallet(self.path, PASSWORD, config=self.config).get_label_for_txid(sent.txid()))
        self.assertNotIn(sent.txid(), Daemon._load_wallet(other_path, PASSWORD, config=self.config).get_all_labels())

    async def test_a1t_the_slot_on_the_qt_main_thread_writes_before_it_returns(self):
        wallet, sent = self.wallet_with_sent_tx(path=self.path, password=PASSWORD, mined=True)
        txdetails = self.page(wallet, sent.txid())
        errors = []

        def gui_thread():
            try:
                txdetails.setLabel(LABEL)
            except Exception as e:  # pragma: no cover
                errors.append(repr(e))

        t = threading.Thread(target=gui_thread, daemon=False)
        t.start()
        t.join()  # the loop did not run since the call: the file is read right after it
        self.assertEqual([], errors)
        self.assertEqual(LABEL, Daemon._load_wallet(self.path, PASSWORD, config=self.config).get_label_for_txid(sent.txid()))

    async def test_x2q_a_stopped_wallet_whose_file_was_deleted_gets_no_write(self):
        wallet, sent = self.wallet_with_sent_tx(path=self.path, password=PASSWORD, mined=True)
        txdetails = self.page(wallet, sent.txid())
        await wallet.stop()
        os.remove(self.path)
        txdetails.setLabel(LABEL)
        self.assertEqual(LABEL, txdetails.label)
        self.assertFalse(os.path.exists(self.path))


class TestPaymentLabel(ElectrumTestCase):
    """BR-657 (plan v2 Р4): the label typed in the payment window — PaymentFlow.payOnchain sets finalizer.label"""
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.addClassCleanup(gc.collect)
        create_qcoreapplication(cls)

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.config.FEE_POLICY = 'feerate:2000'  # a fixed rate: no network in the cell
        self.path = os.path.join(self.electrum_path, 'wallets', 'br657_wallet')
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.outside = bitcoin.hash_to_segwit_addr(b'\x42' * 20, witver=0)

    def wallet(self, text=KEY):
        """a wallet file (not encrypted: the encrypted write is the a-cells'), one mined coin"""
        wallet = restore_wallet_from_text__for_unittest(text, path=self.path, config=self.config)['wallet']
        addr = wallet.get_addresses()[0]
        spk = bitcoin.address_to_script(addr)
        coin = Transaction(
            '02000000' + '01' + '33' * 32 + '00000000' + '00' + 'fdffffff'
            + '01' + (100_000).to_bytes(8, 'little').hex() + bytes([len(spk)]).hex() + spk.hex() + '00000000')
        wallet.adb.receive_tx_callback(coin, tx_height=TX_HEIGHT_UNCONFIRMED)
        wallet.adb.add_verified_tx(coin.txid(), TxMinedInfo(_height=100, timestamp=1700000001, txpos=1,
                                                            header_hash='01' * 32))
        wallet.save_db()
        qewallet = QEWallet(wallet)
        self.addCleanup(delete_qobject, qewallet)
        self.addCleanup(qewallet.unregister_callbacks)
        return wallet, qewallet

    def finalizer(self, qewallet, label):
        """the confirmation dialog's TxFinalizer (PaymentFlow.qml confirmPaymentDialog: canRbf true), the address and the
        amount copied by ConfirmTxDialog, then «Pay...»: payOnchain sets the typed label"""
        fin = QETxFinalizer()
        self.addCleanup(delete_qobject, fin)
        fin.canRbf = True
        fin.address = self.outside
        fin.amount = QEAmount(amount_sat=50_000)
        fin.wallet = qewallet
        self.assertTrue(fin.valid)
        fin.label = label
        finished = []
        fin.finished.connect(lambda signed, saved, complete: finished.append([signed, saved, complete]))
        return fin, finished

    def again(self):
        return Daemon._load_wallet(self.path, None, config=self.config)

    async def test_f1_sign_and_send_labels_the_tx_in_the_file(self):
        wallet, qewallet = self.wallet()
        fin, finished = self.finalizer(qewallet, '  rent for December ')
        fin.signAndSend()
        qewallet.authProceed()
        self.assertEqual([[True, False, True]], finished)
        txid = fin._tx.txid()
        self.assertEqual(LABEL, wallet.get_label_for_txid(txid))
        self.assertEqual(LABEL, self.again().get_label_for_txid(txid))  # no wallet.stop(): the process may end now

    async def test_f2_the_label_survives_bump_fee(self):
        wallet, qewallet = self.wallet()
        fin, finished = self.finalizer(qewallet, LABEL)
        fin.signAndSend()
        qewallet.authProceed()
        sent = tx_from_any(fin._tx.serialize())
        wallet.adb.receive_tx_callback(sent, tx_height=TX_HEIGHT_UNCONFIRMED)  # the payment came back from the server
        new_tx = wallet.bump_fee(tx=tx_from_any(sent.serialize()), new_fee_rate=20)
        wallet.sign_transaction(new_tx, None)
        new_tx = tx_from_any(new_tx.serialize())
        wallet.adb.receive_tx_callback(new_tx, tx_height=TX_HEIGHT_UNCONFIRMED)
        for _ in range(5):
            await asyncio.sleep(0)
        self.assertEqual(LABEL, self.again().get_label_for_txid(new_tx.txid()))

    async def test_f3_nothing_typed_no_label(self):
        wallet, qewallet = self.wallet()
        before = dict(wallet.get_all_labels())
        fin, finished = self.finalizer(qewallet, '')
        fin.signAndSend()
        qewallet.authProceed()
        self.assertEqual([[True, False, True]], finished)
        self.assertEqual(before, wallet.get_all_labels())

    async def test_f4_a_watch_only_wallet_saves_the_tx_with_its_label(self):
        # a watch-only wallet of the key's address (the address of KEY's wallet, imported as an address)
        key_wallet = restore_wallet_from_text__for_unittest(KEY, path=None, config=self.config)['wallet']
        wallet, qewallet = self.wallet(text=key_wallet.get_addresses()[0])
        self.assertTrue(wallet.is_watching_only())
        fin, finished = self.finalizer(qewallet, LABEL)
        fin.saveOrShow()  # PaymentFlow.payOnchain: «Finalize...» of a watch-only wallet
        self.assertEqual([[False, True, False]], finished)
        txid = fin._tx.txid()
        self.assertEqual(LABEL, self.again().get_label_for_txid(txid))

    async def test_f6_sign_for_a_co_signer_labels_the_tx(self):
        wallet, qewallet = self.wallet()
        fin, finished = self.finalizer(qewallet, LABEL)
        fin.sign()  # PaymentFlow.payOnchain: a wallet that cannot sign alone
        qewallet.authProceed()
        self.assertEqual([[True, True, True]], finished)
        self.assertEqual(LABEL, self.again().get_label_for_txid(fin._tx.txid()))

    async def test_x1q_a_failed_write_never_blocks_finished(self):
        wallet, qewallet = self.wallet()
        fin, finished = self.finalizer(qewallet, LABEL)
        with mock.patch.object(wallet, 'save_db', side_effect=OSError('disk full')):
            fin.signAndSend()
            qewallet.authProceed()
        self.assertEqual([[True, False, True]], finished)
        self.assertEqual(LABEL, wallet.get_label_for_txid(fin._tx.txid()))  # in memory

    async def test_f5_the_prefill_is_the_uris_bip21_label(self):
        wallet, qewallet = self.wallet()
        parser = QEInvoiceParser()
        self.addCleanup(delete_qobject, parser)
        parser.wallet = qewallet
        got = []
        for text in ('bitcoin:%s?amount=0.0005&label=Luke&message=Order%%2042' % self.outside,
                     'bitcoin:%s?amount=0.0005&message=Order%%2042' % self.outside,
                     self.outside):
            parser.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, text))
            got.append(parser.bip21Label)
        self.assertEqual(['Luke', '', ''], got)
        # a saved invoice opened from the Invoices list (PaymentFlow.openInvoice: Invoice { key }) has no URI; saved by
        # saveInvoice() it has no kept label either (BR-673 keeps one only through saveInvoiceWithLabel): ''
        parser.fromResolvedPaymentIdentifier(PaymentIdentifier(wallet, 'bitcoin:%s?amount=0.0005&label=Luke' % self.outside))
        self.assertTrue(parser.saveInvoice())
        saved = QEInvoice()
        self.addCleanup(delete_qobject, saved)
        saved.wallet = qewallet
        with self.assertNoLogs('electrum', level='ERROR'):
            saved.key = parser.key
            self.assertEqual('', saved.bip21Label)
