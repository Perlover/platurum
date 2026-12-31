"""Platurum, track paid-once (BR-832): the windows that read the invoice of an on-chain payment, when it is a Lightning
invoice paid through its fallback address: such an invoice holds no list of outputs.

Behaviour: a real testnet wallet that has heard of the payment. TestBumpFee: the real QETxRbfFeeBumper, made in QML as
TxDetailsPage.qml makes it for BumpFeeDialog. TestTheClassicWindow: ElectrumWindow.show_onchain_invoice («View invoice» of
the History tab) over a stand-in window; its widgets are stand-ins, the drawn texts are recorded.
Expected values: literals.
"""
import sys
from unittest import mock

from PyQt6.QtCore import QUrl
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.fee_policy import FixedFeePolicy
from electrum.gui.qml.qetxfinalizer import QETxRbfFeeBumper
from electrum.invoices import Invoice, PR_UNCONFIRMED
from electrum.transaction import PartialTxOutput, Transaction

from ..explain_next_helpers import bolt11
from .qt_util import delete_qobject
from .test_qml_send_outcome import _SendCase

_DIALOG = b'''
import QtQml
import tests.paidonce 1.0
QtObject {
    id: dialog
    property string txid: TXID
    property QtObject rbffeebumper: TxRbfFeeBumper {
        wallet: WALLET
        txid: dialog.txid
    }
}
'''


class _Paid(_SendCase):

    async def paid(self, lightning):
        """50 000 sat to an outside address, for a stored invoice; (the wallet, its QEWallet, the transaction)"""
        w, qw, _net = await self.funded()
        outputs = [PartialTxOutput.from_address_and_value(self.outside, 50_000)]
        if lightning:
            inv = Invoice.from_bech32(bolt11(amount_msat=50_000_000, fallback=self.outside))
        else:
            inv = Invoice(amount_msat=50_000_000, message='coffee', time=1700000000, exp=0, height=0, lightning_invoice=None,
                          outputs=outputs)
        w.save_invoice(inv)
        tx = w.make_unsigned_transaction(outputs=outputs, fee_policy=FixedFeePolicy(200))   # below 2 sat/vB
        w.sign_transaction(tx, password=None)
        tx = Transaction(tx.serialize())
        w.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)
        await self.settle()
        self.assertEqual(PR_UNCONFIRMED, w.get_invoice_status(inv))
        return w, qw, tx


class TestBumpFee(_Paid):

    async def test_the_payment_can_be_sped_up(self):
        qmlRegisterType(QETxRbfFeeBumper, 'tests.paidonce', 1, 0, 'TxRbfFeeBumper')
        for lightning in (False, True):
            with self.subTest(lightning=lightning):
                _w, qw, tx = await self.paid(lightning)
                engine = QQmlEngine()
                self.addCleanup(delete_qobject, engine)
                engine.rootContext().setContextProperty('WALLET', qw)
                engine.rootContext().setContextProperty('TXID', tx.txid())
                component = QQmlComponent(engine)
                self.addCleanup(delete_qobject, component)
                component.setData(_DIALOG, QUrl())
                hooked = []   # what the app's exception hook gets
                with mock.patch.object(sys, 'excepthook', lambda *a: hooked.append(f'{a[0].__name__}: {a[1]}')):
                    dialog = component.create()
                    self.assertEqual([], [e.toString() for e in component.errors()])
                    self.addCleanup(delete_qobject, dialog)
                    await self.settle()
                bumper = dialog.property('rbffeebumper')
                self.assertEqual(([], ['PRESERVE_PAYMENT', 'DECREASE_PAYMENT'], 'PRESERVE_PAYMENT', 200, True),
                                 (hooked, [m['value'] for m in bumper.bumpMethodsAvailable], bumper.bumpMethod,
                                  bumper.oldfee.satsInt, bumper.valid))


class TestTheClassicWindow(_Paid):

    async def test_view_invoice(self):
        from electrum.gui.qt import main_window
        for lightning, message in ((False, 'coffee'), (True, 'explain-next')):
            with self.subTest(lightning=lightning):
                w, _qw, tx = await self.paid(lightning)
                shown = []
                window = mock.MagicMock()
                window.format_amount, window.base_unit = str, lambda: 'sat'
                widgets = {name: mock.MagicMock() for name in ('WindowModalDialog', 'QVBoxLayout', 'QGridLayout', 'Buttons',
                                                               'CloseButton')}
                invoice, = w.get_relevant_invoices_for_tx(tx.txid())   # (as the menu of the history takes it)
                with mock.patch.multiple(main_window, QLabel=shown.append, **widgets):
                    try:
                        main_window.ElectrumWindow.show_onchain_invoice(window, invoice)
                    except Exception as e:
                        shown.append(repr(e))
                self.assertEqual(['Amount:', '50000 sat', 'Address:', self.outside, 'Description:', message], shown[:6])
