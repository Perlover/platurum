import gc
import os
import types
from unittest import mock

from electrum import SimpleConfig
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.bitcoin import address_to_script
from electrum.fee_policy import FixedFeePolicy
from electrum.gui.qml.qetxdetails import QETxDetails
from electrum.gui.qml.qewallet import QEWallet
from electrum.gui.qml import qechannelgate as gm
from electrum.transaction import PartialTxOutput, Transaction

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from .qt_util import create_qcoreapplication, delete_qobject


class TestTxDetails(ElectrumTestCase):
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # free the QObjects (and the wallets they hold) before other tests check for lingering wallets
        cls.addClassCleanup(gc.collect)
        create_qcoreapplication(cls)

    def _create_wallet_and_unsigned_tx_with_legacy_input(self, config):
        wallet = restore_wallet_from_text__for_unittest(
            'p2pkh:cN9spWsvaxA8taS7DFMxnk1yJD2gaF2PX1npuTpy3vuZFJdwavaw', path=None, config=config)['wallet']
        addr = wallet.get_addresses()[0]
        # fund the wallet: one dummy input, one output of 100000 sat to addr
        spk = address_to_script(addr)
        funding_tx = Transaction(
            '02000000' + '01' + '11' * 32 + '00000000' + '00' + 'fdffffff'
            + '01' + (100_000).to_bytes(8, 'little').hex() + bytes([len(spk)]).hex() + spk.hex()
            + '00000000')
        wallet.adb.receive_tx_callback(funding_tx, tx_height=TX_HEIGHT_UNCONFIRMED)

        tx = wallet.make_unsigned_transaction(
            outputs=[PartialTxOutput.from_address_and_value(addr, 50_000)], fee_policy=FixedFeePolicy(1000))
        self.assertIsNone(tx.txid())  # legacy input: the txid is only known once signed
        return wallet, tx

    async def test_remove_saved_tx_with_legacy_inputs(self):
        # see #9004, #8775
        config = SimpleConfig({'electrum_path': self.electrum_path})
        wallet, tx = self._create_wallet_and_unsigned_tx_with_legacy_input(config)

        qewallet = QEWallet(wallet)
        self.addCleanup(delete_qobject, qewallet)
        self.addCleanup(qewallet.unregister_callbacks)
        txdetails = QETxDetails()
        self.addCleanup(delete_qobject, txdetails)
        self.addCleanup(txdetails.unregister_callbacks)
        txdetails.wallet = qewallet
        txdetails.rawtx = tx.serialize()
        self.assertFalse(txdetails.txid)
        self.assertFalse(txdetails.canSaveAsLocal)
        txdetails.setLabel('rent')

        txdetails.sign()
        qewallet.authProceed()
        self.assertTrue(txdetails.isComplete)
        txid = txdetails._tx.txid()
        self.assertTrue(txid)
        self.assertTrue(txdetails.canSaveAsLocal)
        self.assertEqual(txid, txdetails.txid)
        self.assertEqual('rent', txdetails.label)
        self.assertEqual('rent', wallet.get_label_for_txid(txid))

        txdetails.save()
        self.assertIsNotNone(wallet.db.get_transaction(txid))
        self.assertFalse(txdetails.canSaveAsLocal)
        self.assertTrue(txdetails.canRemove)

        txdetails.removeLocalTx(confirm=True)
        self.assertIsNone(wallet.db.get_transaction(txid))


class TestTheGatedFundingTx(ElectrumTestCase):
    """track open-gate (plan v2 Р10, design §10 Д2; Ц12 / V12): the funding tx of an own opening that waits for its
    channel backup — Sign, Sign and broadcast, Broadcast, Share/export and Remove are all withheld, the flags and the
    slots alike (a QML page that showed one anyway cannot go round the gate). Behaviour: a real wallet, a real local
    signed transaction, a real QETxDetails; which txid is held is the gate module's answer (measured in
    tests/qml/test_qml_channel_backup_writer.py TestTheOpenGate), here set by the cell."""
    TESTNET = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.addClassCleanup(gc.collect)
        create_qcoreapplication(cls)

    def _local_signed_funding_tx(self):
        config = SimpleConfig({'electrum_path': self.electrum_path})
        wallet = restore_wallet_from_text__for_unittest(
            'p2pkh:cN9spWsvaxA8taS7DFMxnk1yJD2gaF2PX1npuTpy3vuZFJdwavaw', path=None, config=config)['wallet']
        addr = wallet.get_addresses()[0]
        spk = address_to_script(addr)
        coin_tx = Transaction(
            '02000000' + '01' + '11' * 32 + '00000000' + '00' + 'fdffffff'
            + '01' + (100_000).to_bytes(8, 'little').hex() + bytes([len(spk)]).hex() + spk.hex()
            + '00000000')
        wallet.adb.receive_tx_callback(coin_tx, tx_height=TX_HEIGHT_UNCONFIRMED)
        tx = wallet.make_unsigned_transaction(
            outputs=[PartialTxOutput.from_address_and_value(addr, 50_000)], fee_policy=FixedFeePolicy(1000))
        tx.set_rbf(False)  # a funding tx is never RBF (its txid is the channel's)
        wallet.sign_transaction(tx, None)
        self.assertTrue(tx.is_complete())
        wallet.adb.add_transaction(tx)
        wallet.is_lightning_funding_tx = lambda txid: txid == tx.txid()
        # can_broadcast needs a network (nothing is sent: the slots are replaced by recorders below)
        wallet.network = types.SimpleNamespace(is_connected=lambda: False)
        return wallet, tx

    def details(self, wallet, txid):
        qewallet = QEWallet(wallet)
        self.addCleanup(delete_qobject, qewallet)
        self.addCleanup(qewallet.unregister_callbacks)
        txdetails = QETxDetails()
        self.addCleanup(delete_qobject, txdetails)
        self.addCleanup(txdetails.unregister_callbacks)
        txdetails.wallet = qewallet
        txdetails.txid = txid
        return qewallet, txdetails

    async def test_all_five_actions_withheld(self):
        wallet, tx = self._local_signed_funding_tx()
        txid = tx.txid()
        with mock.patch.object(gm, 'held_funding_txids', lambda w: {}):
            _qw, free = self.details(wallet, txid)
            self.assertEqual((False, True, True, ''), (free.gated, free.canBroadcast, free.canRemove, free.gateText))
            self.assertEqual(4, len(free.getSerializedTx()))
        with mock.patch.object(gm, 'held_funding_txids', lambda w: {txid: b'\x01' * 32}):
            qewallet, held = self.details(wallet, txid)
            calls = []
            qewallet.broadcast = lambda t: calls.append('broadcast')
            qewallet.sign = lambda t, **kw: calls.append('sign')
            qewallet.sign_and_broadcast = lambda t, **kw: calls.append('sign_and_broadcast')
            self.assertEqual((True, False, False, False, 'Waiting for the channel backup: not sent yet.'),
                             (held.gated, held.canSign, held.canBroadcast, held.canRemove, held.gateText))
            held.sign()
            held.signAndBroadcast()
            held.broadcast()
            exported = held.getSerializedTx()
            held.removeLocalTx(True)
            self.assertEqual(([], []), (calls, exported))
            self.assertIsNotNone(wallet.db.get_transaction(txid))  # not removed

    def test_the_page_binds_the_five_to_the_flags(self):
        """linter: reads TxDetailsPage.qml as text — Sign, Broadcast, Remove follow canSign / canBroadcast / canRemove
        (false while gated, the cell above), Share follows `gated`, the line [tx.gate] is shown while gated"""
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                               'electrum', 'gui', 'qml', 'components_m3', 'TxDetailsPage.qml'), encoding='utf-8') as f:
            src = f.read()
        for needle in ("readonly property bool _showShare: !txdetails.error && !txdetails.gated",
                       "readonly property bool _showRemove: txdetails.canRemove",
                       "visible: txdetails.canSign\n", "visible: txdetails.canBroadcast\n",
                       "visible: root._showShare\n", "visible: root._showRemove\n",
                       "objectName: 'txGateLine'", "visible: txdetails.gated", "text: txdetails.gateText"):
            with self.subTest(needle=needle):
                self.assertIn(needle, src)
        # Sign and broadcast is reached only from sign() (its three call sites are in the dialogs that sign() opens)
        self.assertEqual(3, src.count('txdetails.signAndBroadcast()'))
