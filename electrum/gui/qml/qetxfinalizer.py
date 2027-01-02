import copy
from enum import IntEnum
import threading
from decimal import Decimal, InvalidOperation
from typing import Optional, TYPE_CHECKING, Callable, Mapping, Sequence
from functools import partial

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, pyqtEnum, QVariant, QThread, Qt

from electrum.logging import get_logger
from electrum.i18n import _
from electrum.bitcoin import DummyAddress, address_to_script
from electrum.transaction import PartialTxOutput, PartialTransaction, Transaction, TxOutpoint, PartialTxInput
from electrum.util import (
    NotEnoughFunds, profiler, quantize_feerate, UserFacingException, NoDynamicFeeEstimates
)
from electrum.wallet import CannotBumpFee, CannotDoubleSpendTx, CannotCPFP, BumpFeeStrategy, sweep_preparations
from electrum import keystore
from electrum.plugin import run_hook
from electrum.fee_policy import FeePolicy, FeeMethod
from electrum.simple_config import short_fee_rate
from electrum.network import NetworkException

from electrum.gui import messages
from electrum.gui.common_qt.util import QtEventListener, ignore_if_destroyed, qt_event_listener

from .qewallet import QEWallet, held_text, recipient_sat
from .qetypes import QEAmount

if TYPE_CHECKING:
    from electrum.simple_config import SimpleConfig


def mempool_depth_text(config: 'SimpleConfig', depth: Optional[int]) -> str:
    """Platurum (BR-138, track rtl-mirror): FeePolicy.depth_tooltip as the phone shows it (the fee picker's mempool
    target, the "Mempool depth" row of a transaction): the depth ("0.12 vMB") one left-to-right isolate while the app is
    mirrored (SimpleConfig._isolated), so the Persian and Arabic "{} from tip", which start with the placeholder and get
    the right-to-left mark, keep the digits before the unit; the same text as depth_tooltip otherwise. (depth_tooltip's
    own translated text, the figure in it replaced by its isolate: one sentence of the catalog, asked in one place)"""
    text = FeePolicy.depth_tooltip(depth)
    if depth is None:
        return text
    figure = FeePolicy.get_depth_mb_str(depth)
    return text.replace(figure, config._isolated(figure), 1)


class FeeSlider(QObject):

    @pyqtEnum
    class FSMethod(IntEnum):
        FEERATE = 0
        ETA = 1
        MEMPOOL = 2
        MANUAL = 3

        def to_fee_method(self) -> 'FeeMethod':
            return {
                self.FEERATE: FeeMethod.FEERATE,
                self.ETA: FeeMethod.ETA,
                self.MEMPOOL: FeeMethod.MEMPOOL,
                self.MANUAL: FeeMethod.FIXED
            }[self]

        @classmethod
        def from_fee_method(cls, fm: FeeMethod) -> 'FeeSlider.FSMethod':
            return {
                FeeMethod.FEERATE: cls.FEERATE,
                FeeMethod.ETA: cls.ETA,
                FeeMethod.MEMPOOL: cls.MEMPOOL,
                FeeMethod.FIXED: cls.MANUAL
            }[fm]

    def __init__(self, parent=None):
        super().__init__(parent)

        self._wallet = None  # type: Optional[QEWallet]
        self._sliderSteps = 0
        self._sliderPos = 0
        self._fee_method = None  # type: Optional[FeeSlider.FSMethod]
        self._fee_policy = None  # type: Optional[FeePolicy]
        self._target = ''
        self._config = None  # type: Optional[SimpleConfig]

    walletChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self) -> QEWallet:
        return self._wallet

    @wallet.setter
    def wallet(self, wallet: QEWallet):
        assert wallet is None or isinstance(wallet, QEWallet)
        if self._wallet != wallet:
            self._wallet = wallet
            if wallet is not None:  # None e.g. when the current wallet is closed
                self._config = wallet.wallet.config
                self.read_config()
            self.walletChanged.emit()

    sliderStepsChanged = pyqtSignal()
    @pyqtProperty(int, notify=sliderStepsChanged)
    def sliderSteps(self):
        return self._sliderSteps

    sliderPosChanged = pyqtSignal()
    @pyqtProperty(int, notify=sliderPosChanged)
    def sliderPos(self):
        return self._sliderPos

    @sliderPos.setter
    def sliderPos(self, sliderPos):
        if self._sliderPos != sliderPos:
            self._sliderPos = sliderPos
            self.save_config()
            self.sliderPosChanged.emit()

    methodChanged = pyqtSignal()
    @pyqtProperty(int, notify=methodChanged)
    def method(self) -> int:
        fsmethod = self.FSMethod.from_fee_method(self._fee_policy.method)
        return int(fsmethod)

    @method.setter
    def method(self, method: int):
        if self._fee_method != FeeSlider.FSMethod(method):
            self._fee_method = self.FSMethod(method)
            self._fee_policy.set_method(self._fee_method.to_fee_method())
            self.update_slider()
            self.methodChanged.emit()
            self.save_config()

    targetChanged = pyqtSignal()
    @pyqtProperty(str, notify=targetChanged)
    def target(self):
        return self._target

    @target.setter
    def target(self, target):
        if self._target != target:
            self._target = target
            self.targetChanged.emit()

    def update_slider(self):
        if self._fee_method == FeeSlider.FSMethod.MANUAL:
            return
        self._sliderSteps = self._fee_policy.get_slider_max()
        self._sliderPos = self._fee_policy.get_slider_pos()
        self.sliderStepsChanged.emit()
        self.sliderPosChanged.emit()

    def update_target(self):
        if self._fee_policy.method == FeeMethod.FEERATE:
            # Platurum (BR-102): the rate in the phone's one form ("12 sat/vB"; get_target_text gives "12. sat/vbyte",
            # kept for the desktop GUI and the CLI); SimpleConfig.format_fee_rate decides by the QML process's flag
            self.target = self._config.format_fee_rate(self._fee_policy.value)
        elif self._fee_policy.method == FeeMethod.MEMPOOL:
            self.target = mempool_depth_text(self._config, self._fee_policy.value)  # BR-138: the depth an isolate
        else:
            self.target = self._fee_policy.get_target_text()

    def read_config(self):
        self._fee_policy = FeePolicy(self._config.FEE_POLICY)
        self._fee_method = self.FSMethod.from_fee_method(self._fee_policy.method)
        self.update_slider()
        self.methodChanged.emit()
        self.update()

    def save_config(self):
        if self._fee_method != FeeSlider.FSMethod.MANUAL:
            value = int(self._sliderPos)
            self._fee_policy.set_value_from_slider_pos(value)
            self._config.FEE_POLICY = self._fee_policy.get_descriptor()
        self.update()

    def update(self):
        raise NotImplementedError()


class TxFeeSlider(FeeSlider):
    def __init__(self, parent=None):
        super().__init__(parent)

        self._fee = QEAmount()
        self._feeRate = ''
        self._userFee = ''
        self._userFeerate = ''
        self._is_user_feerate_last = True
        self._rbf = False
        self._tx = None  # type: Optional[PartialTransaction]
        self._inputs = []
        self._outputs = []
        self._finalized_txid = ''
        self._valid = False
        self._warning = ''

    feeChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=feeChanged)
    def fee(self) -> QEAmount:
        return self._fee

    @fee.setter
    def fee(self, fee: QEAmount):
        assert fee is None or isinstance(fee, QEAmount)
        if self._fee != fee:
            self._fee.copyFrom(fee)
            self.feeChanged.emit()

    feeRateChanged = pyqtSignal()
    @pyqtProperty(str, notify=feeRateChanged)
    def feeRate(self):
        return self._feeRate

    @feeRate.setter
    def feeRate(self, feeRate):
        if self._feeRate != feeRate:
            self._feeRate = feeRate
            self.feeRateChanged.emit()

    # Platurum (BR-102): what the screens show of the rate ("12" for "12.0"); feeRate itself stays the data the fee
    # policy is made of (save_config, the Manual echo, the old rate of a bump), never shortened
    @pyqtProperty(str, notify=feeRateChanged)
    def feeRateText(self):
        return short_fee_rate(self._feeRate)

    userFeeChanged = pyqtSignal()
    @pyqtProperty(str, notify=userFeeChanged)
    def userFee(self):
        return self._userFee

    @userFee.setter
    def userFee(self, userFee):
        if self._userFee != userFee:
            self._logger.warn('userFee')
            self._userFee = userFee
            user_fee = int(userFee) if userFee else 0
            self._fee_policy = FeePolicy(f'fixed:{user_fee}')
            self.userFeeChanged.emit()
            self.isUserFeerateLast = False
            self.update()

    userFeerateChanged = pyqtSignal()
    @pyqtProperty(str, notify=userFeerateChanged)
    def userFeerate(self):
        return self._userFeerate

    @userFeerate.setter
    def userFeerate(self, userFeerate):
        if self._userFeerate != userFeerate:
            self._logger.warn('userFeerate')
            self._userFeerate = userFeerate
            try:
                as_decimal = Decimal(userFeerate) if userFeerate else 0
            except InvalidOperation:
                as_decimal = 0
            user_feerate = int(as_decimal * 1000)
            self._fee_policy = FeePolicy(f'feerate:{user_feerate}')
            self.userFeerateChanged.emit()
            self.isUserFeerateLast = True
            self.update()

    isUserFeerateLastChanged = pyqtSignal()
    @pyqtProperty(bool, notify=isUserFeerateLastChanged)
    def isUserFeerateLast(self):
        return self._is_user_feerate_last

    @isUserFeerateLast.setter
    def isUserFeerateLast(self, isUserFeerateLast):
        if self._is_user_feerate_last != isUserFeerateLast:
            self._is_user_feerate_last = isUserFeerateLast
            self.isUserFeerateLastChanged.emit()

    rbfChanged = pyqtSignal()
    @pyqtProperty(bool, notify=rbfChanged)
    def rbf(self):
        return self._rbf

    @rbf.setter
    def rbf(self, rbf):
        if self._rbf != rbf:
            self._rbf = rbf
            self.update()
            self.rbfChanged.emit()

    inputsChanged = pyqtSignal()
    @pyqtProperty('QVariantList', notify=inputsChanged)
    def inputs(self):
        return self._inputs

    @inputs.setter
    def inputs(self, inputs):
        if self._inputs != inputs:
            self._inputs = inputs
            self.inputsChanged.emit()

    outputsChanged = pyqtSignal()
    @pyqtProperty('QVariantList', notify=outputsChanged)
    def outputs(self):
        return self._outputs

    @outputs.setter
    def outputs(self, outputs):
        if self._outputs != outputs:
            self._outputs = outputs
            self.outputsChanged.emit()

    finalizedTxidChanged = pyqtSignal()
    @pyqtProperty(str, notify=finalizedTxidChanged)
    def finalizedTxid(self):
        return self._finalized_txid

    @finalizedTxid.setter
    def finalizedTxid(self, finalized_txid):
        if self._finalized_txid != finalized_txid:
            self._finalized_txid = finalized_txid
            self.finalizedTxidChanged.emit()

    warningChanged = pyqtSignal()
    @pyqtProperty(str, notify=warningChanged)
    def warning(self):
        return self._warning

    @warning.setter
    def warning(self, warning):
        if self._warning != warning:
            self._warning = warning
            self.warningChanged.emit()

    validChanged = pyqtSignal()
    @pyqtProperty(bool, notify=validChanged)
    def valid(self):
        return self._valid

    @pyqtSlot()
    def doUpdate(self):
        self.update()

    def update_from_tx(self, tx: PartialTransaction):
        tx_size = tx.estimated_size()
        fee = tx.get_fee()
        feerate = Decimal(fee) / tx_size  # sat/byte

        self.fee = QEAmount(amount_sat=int(fee))
        self.feeRate = f'{feerate:.1f}'
        self.finalizedTxid = tx.txid()

        self.update_inputs_from_tx(tx)
        self.update_outputs_from_tx(tx)
        self.update_target()
        self.update_manual_fields()

    def update_manual_fields(self):
        if self._fee_method == FeeSlider.FSMethod.MANUAL:
            if self._fee_policy.method == FeeMethod.FIXED:
                self._userFeerate = self.feeRate
                self.userFeerateChanged.emit()
            else:
                self._userFee = self.fee.satsStr
                self.userFeeChanged.emit()

    def update_inputs_from_tx(self, tx: Transaction):
        inputs = []
        for inp in tx.inputs():
            # addr = self.wallet.adb.get_txin_address(txin)
            addr = inp.address
            address_str = '<address unknown>' if addr is None else addr

            txin_value = inp.value_sats() if inp.value_sats() else 0

            inputs.append({
                'address': address_str,
                'short_id': str(inp.short_id),
                'value': QEAmount(amount_sat=txin_value),
                'is_coinbase': inp.is_coinbase_input(),
                'is_mine': self._wallet.wallet.is_mine(addr),
                'is_change': self._wallet.wallet.is_change(addr),
                'prevout_txid': inp.prevout.txid.hex(),
                'is_swap': False
            })
        self.inputs = inputs

    def update_outputs_from_tx(self, tx: PartialTransaction):
        sm = self._wallet.wallet.lnworker.swap_manager if self._wallet.wallet.lnworker else None

        outputs = []
        for idx, o in enumerate(tx.outputs()):
            outputs.append({
                'address': o.get_ui_address_str(),
                'value': o.value,
                'short_id': str(TxOutpoint(bytes.fromhex(tx.txid()), idx).short_name()) if tx.txid() else '',
                'is_mine': self._wallet.wallet.is_mine(o.get_ui_address_str()),
                'is_change': self._wallet.wallet.is_change(o.get_ui_address_str()),
                'is_billing': self._wallet.wallet.is_billing_address(o.get_ui_address_str()),
                'is_swap': False if not sm else sm.is_lockup_address_for_a_swap(o.get_ui_address_str()) or o.get_ui_address_str() == DummyAddress.SWAP,
                'is_accounting': self._wallet.wallet.is_accounting_address(o.get_ui_address_str()),
                'is_reserve': o.is_utxo_reserve
            })
        self.outputs = outputs

    def update_fee_warning_from_tx(self, *, tx: PartialTransaction, invoice_amt: Optional[int]):
        if invoice_amt is None:
            invoice_amt = sum([txo.value for txo in tx.outputs() if not txo.is_mine])
            if invoice_amt == 0:
                invoice_amt = tx.output_value()
        fee_warning_tuple = self._wallet.wallet.get_tx_fee_warning(
            invoice_amt=invoice_amt, tx_size=tx.estimated_size(), fee=tx.get_fee(), txid=tx.txid())
        if fee_warning_tuple:
            allow_send, long_warning, short_warning = fee_warning_tuple
            self.warning = _('Warning') + ': ' + long_warning
        else:
            self.warning = ''

    def save_config(self):
        if self._fee_method == FeeSlider.FSMethod.MANUAL:
            if self.fee:
                self.userFee = self.fee.satsStr
            if self.feeRate:
                self.userFeerate = self.feeRate
        super().save_config()


class QETxFinalizer(TxFeeSlider):
    _logger = get_logger(__name__)

    finished = pyqtSignal([bool, bool, bool], arguments=['signed', 'saved', 'complete'])
    signError = pyqtSignal([str], arguments=['message'])

    def __init__(
        self,
        parent=None,
        *,
        make_tx: Callable[[int, FeePolicy], PartialTransaction] = None,
        accept: Callable[[PartialTransaction], None] = None,
        amount_of: Callable[[PartialTransaction], int] = None,
    ):
        super().__init__(parent)
        self.f_make_tx = make_tx
        self.f_accept = accept
        # Platurum (BR-79): with Max, the amount the transaction carries (shown as effectiveAmount, and the base of the fee
        # warning); None = the recipient's output when the default builder (no make_tx) makes the transaction (Send,
        # BR-129), every output (tx.output_value()) under a make_tx of its own
        self.f_amount_of = amount_of

        self._address = ''
        self._amount = QEAmount()
        self._effectiveAmount = QEAmount()
        self._extraFee = QEAmount()
        self._canRbf = False
        # Platurum (BR-657, track labels plan v2 Р4): the label typed in the payment window, set on the tx once its txid
        # is final (on_signed_tx, saveOrShow); '' = none (the tx keeps its default label: the invoice's message)
        self._label = ''
        self._invoice_key = ''  # Platurum (BR-884): the stored Lightning invoice this payment pays, '' for any other
        # Platurum (BR-665, track send-outcome plan v2 D1 + edits N2, N5, N9 of its check): the outcome of signAndSend,
        # owned here and shown by the payment window (ConfirmTxDialog.showsOutcome). '' — nothing broadcast (the tx may be
        # partly signed in place: a 2FA code cancelled, a sign error); 'sending'; 'failed' — the signed tx was broadcast
        # and refused: it is frozen, signAndSend re-broadcasts the SAME tx (no re-sign, no new authentication); 'sent'.
        # Written on the GUI thread only (QEWallet's broadcast signals reach the slots below queued). The f_accept path
        # (channel opening) never touches it.
        self._send_state = ''
        self._outcome_shown = False
        self._attempt_from = ''  # the state the current attempt started from: only one from '' may go back to ''
        self._sending_txid = ''
        self._signed_tx = None  # type: Optional[Transaction]
        self._detached = False  # the window closed while sending: the hold released, the outcome told elsewhere
        self._listening = None  # type: Optional[QEWallet]
        self._idleRequested.connect(self._back_to_idle, Qt.ConnectionType.QueuedConnection)
        # Platurum (BR-882, track one-coin plan v2 D4): the last update() found too little money; the wallet whose changes
        # this object follows
        self._lacks_funds = False
        self._followed = None  # type: Optional[QEWallet]
        self.walletChanged.connect(self._follow_wallet)

    _idleRequested = pyqtSignal()

    sendStateChanged = pyqtSignal()
    @pyqtProperty(str, notify=sendStateChanged)
    def sendState(self):
        return self._send_state

    def _set_send_state(self, state: str) -> None:
        if self._send_state != state:
            self._send_state = state
            self.sendStateChanged.emit()

    outcomeShownChanged = pyqtSignal()
    @pyqtProperty(bool, notify=outcomeShownChanged)
    def outcomeShown(self):
        return self._outcome_shown

    @outcomeShown.setter
    def outcomeShown(self, shown: bool):
        shown = bool(shown)
        if self._outcome_shown != shown:
            self._outcome_shown = shown
            self.outcomeShownChanged.emit()

    sendSucceeded = pyqtSignal([str], arguments=['txid'])
    sendFailed = pyqtSignal()

    def _listen(self) -> None:
        if self._listening is self._wallet:
            return
        if self._listening is not None:
            try:
                self._listening.broadcastSucceeded.disconnect(self._on_broadcast_succeeded)
                self._listening.broadcastFailed.disconnect(self._on_broadcast_failed)
                self._listening.broadcastNotClaimed.disconnect(self._on_broadcast_not_claimed)
            except (TypeError, RuntimeError):
                pass
        self._listening = self._wallet
        self._wallet.broadcastSucceeded.connect(self._on_broadcast_succeeded)
        self._wallet.broadcastFailed.connect(self._on_broadcast_failed)
        self._wallet.broadcastNotClaimed.connect(self._on_broadcast_not_claimed)

    # --- Platurum (BR-882, track one-coin plan v2 D3, D4, D7): the coins of a payment that is not sent yet. Another payment may
    # take them while the window is open: the window then makes its transaction anew, or waits for them ---
    @property
    def _spends_wallet_coins(self) -> bool:
        """the default builder; not a channel (a make_tx of its own), not a sweep"""
        return self.f_make_tx is None

    @pyqtSlot()
    def _follow_wallet(self) -> None:
        if self._followed is not None:
            try:
                self._followed.balanceChanged.disconnect(self._on_balance_changed)
            except (TypeError, RuntimeError):
                pass
        self._followed = self._wallet
        if self._wallet is not None:
            self._wallet.balanceChanged.connect(self._on_balance_changed)

    def _are_coins_free(self) -> bool:
        spendable = {coin.prevout for coin in self._wallet.wallet.get_spendable_coins(None)}
        return all(txin.prevout in spendable for txin in self._tx.inputs())

    @pyqtSlot()
    def _on_balance_changed(self) -> None:
        """Lacking funds it asks again, in every wallet. A transaction that is made is replaced only in a window that sends by
        itself: the others sign and hand on self._tx, also while their question is open."""
        if self._wallet is None or not self._spends_wallet_coins or self._send_state != '':
            return
        if self._lacks_funds or (self._outcome_shown and self._valid and not self._are_coins_free()):
            self.update()

    def _refusal_at_the_press(self) -> str:
        """why a transaction to be signed elsewhere, or only saved, is not handed on: a coin of it is taken; '' - it is not"""
        if not self._spends_wallet_coins:
            return ''
        wallet = self._wallet.wallet
        if {txin.prevout for txin in self._tx.inputs()} & wallet.get_held_coins():
            return held_text(wallet)
        if wallet.is_coin_spent_by_another_tx(self._tx):
            return _('It conflicts with current history.')
        return ''

    def _text_lacks_funds(self, amount) -> str:
        """`amount`: sat or '!'"""
        wallet = self._wallet.wallet
        if self._spends_wallet_coins and wallet.is_payment_on_its_way() and (
                amount == '!' or wallet.get_spendable_balance_once_heard_sat() >= amount):
            return held_text(wallet)
        return wallet.get_text_not_enough_funds_mentioning_frozen(for_amount=amount)

    @pyqtSlot(str)
    def _on_broadcast_not_claimed(self, txid: str) -> None:
        """the coin was taken during the authentication, or since a refusal: what was signed can never be sent"""
        if self._send_state != 'sending' or not txid or txid != self._sending_txid:
            return
        self._signed_tx = None
        self._sending_txid = ''
        self._attempt_from = ''
        reason = self._refusal_at_the_press()
        self._set_send_state('')
        if self._detached or not self._outcome_shown:  # no window shows that nothing was sent
            self.signError.emit(reason)
        self.update()

    @pyqtSlot(str)
    def _on_broadcast_succeeded(self, txid: str) -> None:
        if self._send_state != 'sending' or not txid or txid != self._sending_txid:
            return
        if self._detached:
            self._wallet.release_notice_of(txid)  # check-2 N2: idempotent, closes the 2FA detach-before-hold race
        elif self._outcome_shown:
            self._wallet.quiet_notice_of(txid)  # D4: the window shows the green line — TxNotifier drops the tx
        self._set_send_state('sent')
        self.sendSucceeded.emit(txid)

    @pyqtSlot(str, str, str)
    def _on_broadcast_failed(self, txid: str, code: str, message: str) -> None:
        if self._send_state != 'sending' or not txid or txid != self._sending_txid:
            return
        if self._outcome_shown:
            self._wallet.release_notice_of(txid)  # (QEWallet released it already for a holding call; idempotent)
        self._set_send_state('failed')
        self.sendFailed.emit()

    @pyqtSlot()
    def _back_to_idle(self) -> None:
        """check-2 N9: only an attempt that started from '' (a sign, an authentication) goes back to ''; a re-broadcast
        from 'failed' never does — the frozen tx and the disabled window stay"""
        if self._send_state == 'sending' and self._attempt_from == '':
            self._set_send_state('')
            self._on_balance_changed()  # BR-882: it was not asked while `sending`

    def on_send_cancelled(self) -> None:
        """the authentication or the 2FA code was declined: nothing signed for good, nothing broadcast"""
        self._logger.debug('on_send_cancelled')
        self._back_to_idle()

    @pyqtSlot()
    def releaseNotice(self):
        """the window closed while sending (detached): the snackbar is the notice of whatever comes"""
        self._detached = True
        if self._sending_txid and self._wallet is not None:
            self._wallet.release_notice_of(self._sending_txid)

    labelChanged = pyqtSignal()
    @pyqtProperty(str, notify=labelChanged)
    def label(self):
        return self._label

    @label.setter
    def label(self, label: str):
        label = label or ''
        if self._label != label:
            self._label = label
            self.labelChanged.emit()

    invoiceKeyChanged = pyqtSignal()
    @pyqtProperty(str, notify=invoiceKeyChanged)
    def invoiceKey(self):
        return self._invoice_key

    @invoiceKey.setter
    def invoiceKey(self, key: str):
        key = key or ''
        if self._invoice_key != key:
            self._invoice_key = key
            self.invoiceKeyChanged.emit()

    def _keep_what_is_paid(self, tx) -> None:
        """Platurum (BR-884, track pay-again-2): the transaction is made: its invoice is stored with what it pays, before it is
        sent, saved or shown to be signed elsewhere (not complete; with legacy inputs it has no txid and is not saved).
        Never raises: the payment goes on (the log gets no address and no amount)"""
        if not self._invoice_key:
            return
        try:
            self._wallet.wallet.keep_what_is_paid(
                self._invoice_key, address=self._address, amount_sat=recipient_sat(tx, address_to_script(self._address)))
        except Exception as e:
            self._logger.error(f'what is paid could not be kept with its invoice: {type(e).__name__}')

    def _apply_label(self, tx) -> None:
        """BR-657 (plan v2 Р4, E3): the typed label on the tx, written at once (Abstract_Wallet.set_label; on the OTP
        daemon thread of 2FA the write is deferred to the asyncio loop). Never raises: the payment's `finished` must come
        whatever happens here. A tx with legacy inputs has no txid before it is fully signed: no label then."""
        try:
            label = self._label.strip()
            txid = tx.txid() if tx is not None else None
            if label and txid:
                self._wallet.wallet.set_label(txid, label)
        except Exception as e:
            self._logger.exception(f'the typed label could not be set: {type(e).__name__}: {e}')

    addressChanged = pyqtSignal()
    @pyqtProperty(str, notify=addressChanged)
    def address(self):
        return self._address

    @address.setter
    def address(self, address):
        if self._address != address:
            self._address = address
            self.addressChanged.emit()

    amountChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=amountChanged)
    def amount(self) -> QEAmount:
        return self._amount

    @amount.setter
    def amount(self, amount: QEAmount):
        assert amount is None or isinstance(amount, QEAmount)
        if self._amount != amount:
            self._logger.debug(str(amount))
            self._amount.copyFrom(amount)
            self.amountChanged.emit()

    effectiveAmountChanged = pyqtSignal()
    @pyqtProperty(QEAmount, notify=effectiveAmountChanged)
    def effectiveAmount(self):
        return self._effectiveAmount

    extraFeeChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=extraFeeChanged)
    def extraFee(self) -> QEAmount:
        return self._extraFee

    @extraFee.setter
    def extraFee(self, extrafee: QEAmount):
        assert extrafee is None or isinstance(extrafee, QEAmount)
        if self._extraFee != extrafee:
            self._extraFee.copyFrom(extrafee)
            self.extraFeeChanged.emit()

    canRbfChanged = pyqtSignal()
    @pyqtProperty(bool, notify=canRbfChanged)
    def canRbf(self):
        return self._canRbf

    @canRbf.setter
    def canRbf(self, canRbf):
        if self._canRbf != canRbf:
            self._canRbf = canRbf
            self.canRbfChanged.emit()
        self.rbf = self._canRbf  # if we can RbF, we do RbF

    @profiler
    def make_tx(self, amount):
        self._logger.debug(f'make_tx amount={amount}')

        if self.f_make_tx:
            tx = self.f_make_tx(amount, self._fee_policy)
        else:
            # default impl
            coins = self._wallet.wallet.get_spendable_coins(None)
            outputs = [PartialTxOutput.from_address_and_value(self.address, amount)]
            tx = self._wallet.wallet.make_unsigned_transaction(
                coins=coins,
                outputs=outputs,
                fee_policy=self._fee_policy,
                rbf=self._rbf)

        self._logger.debug('fee: %d, inputs: %d, outputs: %d' % (tx.get_fee(), len(tx.inputs()), len(tx.outputs())))

        return tx

    def update(self):
        if not self._wallet:
            self._logger.debug('wallet not set, ignoring update()')
            return

        self._lacks_funds = False
        try:
            # make unsigned transaction
            amount = '!' if self._amount.isMax else self._amount.satsInt
            if amount == '!' and self._spends_wallet_coins and self._wallet.wallet.is_payment_on_its_way():
                raise NotEnoughFunds()  # BR-882: Max without the change that is coming back would not be everything
            tx = self.make_tx(amount=amount)
        except NotEnoughFunds:
            self._lacks_funds = True
            self.warning = self._text_lacks_funds(amount)
            self._valid = False
            self.validChanged.emit()
            return
        except NoDynamicFeeEstimates:
            self.warning = _('No dynamic fee estimates available')
            self._valid = False
            self.validChanged.emit()
            return
        except Exception as e:
            self._logger.error(str(e))
            self.warning = repr(e)
            self._valid = False
            self.validChanged.emit()
            return

        self._tx = tx

        if not self._amount.isMax:
            amount = self._amount.satsInt
        elif self.f_amount_of:
            amount = self.f_amount_of(tx)
        elif not self.f_make_tx:
            # Platurum (BR-129): the default builder pays '!' to self.address: the recipient's output, without the
            # LN_UTXO_RESERVE change and the 2FA billing output
            amount = recipient_sat(tx, address_to_script(self.address))
        else:
            amount = tx.output_value()

        self._effectiveAmount.satsInt = amount
        self.effectiveAmountChanged.emit()

        self.update_from_tx(tx)

        x_fee = run_hook('get_tx_extra_fee', self._wallet.wallet, tx)
        if x_fee:
            x_fee_address, x_fee_amount = x_fee
            self.extraFee = QEAmount(amount_sat=x_fee_amount)

        self.update_fee_warning_from_tx(tx=tx, invoice_amt=amount)

        # Platurum (BR-129 on Send, BR-144 in the channel dialog): the reserve note follows any other warning instead of
        # giving way to it — a high-fee warning must not hide why the amount is short of the balance
        if self._amount.isMax:
            if reserve_sats := self._wallet.wallet.tx_keeps_ln_utxo_reserve(
                tx,
                gui_spend_max=self._amount.isMax
            ):
                reserve_str = self._config.format_amount_and_units(reserve_sats)
                reserve_note = ' '.join([
                    _('Warning') + ':',
                    _('Could not spend max: a security reserve of {} was kept for your Lightning channels.')
                    .format(reserve_str)
                ])
                self.warning = self.warning + '\n' + reserve_note if self.warning else reserve_note

        self._valid = True
        self.validChanged.emit()

    @pyqtSlot()
    def saveOrShow(self):
        if not self._valid or not self._tx:
            self._logger.debug('no valid tx')
            return
        if refusal := self._refusal_at_the_press():  # BR-882
            self.signError.emit(refusal)
            return

        self._keep_what_is_paid(self._tx)
        saved = False
        if self._tx.txid():
            if self._wallet.save_tx(self._tx):
                saved = True
        self._apply_label(self._tx)  # BR-657

        self.finished.emit(False, saved, self._tx.is_complete())

    @pyqtSlot()
    def signAndSend(self):
        if not self._valid or not self._tx:
            self._logger.debug('no valid tx')
            return

        if self.f_accept:
            self.f_accept(self._tx)
            return

        # Platurum (BR-665, plan v2 D1, D3 + E3, E5 of the first check): one attempt at a time; after a refusal the SAME
        # signed tx is broadcast again
        if self._send_state in ('sending', 'sent'):
            self._logger.info(f'signAndSend ignored: {self._send_state}')
            return
        self._listen()
        if self._send_state == 'failed' and self._signed_tx is not None:
            self._attempt_from = 'failed'
            self._detached = False
            self._set_send_state('sending')
            self._keep_what_is_paid(self._signed_tx)  # BR-884: another window of the invoice may have written since
            self._wallet.broadcast(self._signed_tx, hold_notice=self._outcome_shown, claim_coins=True)
            return
        if self._spends_wallet_coins and not self._are_coins_free():
            # BR-882: taken a moment ago: the window shows the new figures, or that it waits; the person presses again
            refusal = self._refusal_at_the_press()
            self.update()
            if refusal and not self._outcome_shown:
                self.signError.emit(refusal)
            return
        self._attempt_from = ''
        self._sending_txid = ''
        self._signed_tx = None
        self._detached = False
        self._set_send_state('sending')
        try:
            self._wallet.sign_and_broadcast(self._tx, on_success=partial(self.on_signed_tx, False),
                                            on_failure=self.on_sign_failed, on_cancel=self.on_send_cancelled,
                                            hold_notice=self._outcome_shown, claim_coins=True)
        except Exception as e:  # e.g. another authenticated call still pending (auth_protect raises)
            self._logger.exception('signAndSend could not start')
            self._back_to_idle()
            self.signError.emit(str(e))

    @pyqtSlot()
    def sign(self):
        if not self._valid or not self._tx:
            self._logger.error('no valid tx')
            return
        if refusal := self._refusal_at_the_press():  # BR-882
            self.signError.emit(refusal)
            return

        self._wallet.sign(self._tx, on_success=partial(self.on_signed_tx, True), on_failure=self.on_sign_failed)

    def on_signed_tx(self, save: bool, tx: Transaction):
        self._logger.debug('on_signed_tx')
        if self._send_state == 'sending' and not save:
            # BR-665: the txid the broadcast result is matched by (legacy inputs: known only now; QEWallet calls this
            # before it schedules the broadcast). A tx that is not complete is not broadcast: the attempt is over
            self._sending_txid = (tx.txid() or '') if tx is not None else ''
            self._signed_tx = tx
            if tx is None or not tx.is_complete():
                if QThread.currentThread() is self.thread():
                    self._back_to_idle()
                else:  # 2FA: the OTP daemon thread — the state is written on the GUI thread
                    self._idleRequested.emit()
        if tx is not None:
            self._keep_what_is_paid(tx)
        self._apply_label(tx)  # BR-657: before `finished`, never blocking it
        saved = False
        if save and self._tx.txid():
            if self._wallet.save_tx(self._tx):
                saved = True
            else:
                self._logger.error('Could not save tx')
        self.finished.emit(True, saved, tx.is_complete())

    def on_sign_failed(self, msg: str | None = None):
        self._logger.debug('on_sign_failed')
        self._back_to_idle()  # BR-665
        self.signError.emit(msg)

    @pyqtSlot(result='QVariantList')
    def getSerializedTx(self):
        txqr = self._tx.to_qr_data()
        label = ""
        if txid := self._tx.txid():
            label = self._wallet.wallet.get_label_for_txid(txid)
        return [str(self._tx), txqr[0], txqr[1], label]


class TxMonMixin(QtEventListener):
    """ mixin for watching an existing TX based on its txid for verified or removed event.
        requires self._wallet to contain a QEWallet instance.
        exposes txid qt property.
        calls get_tx() once txid is set.
        calls tx_verified() and emits txMined signal once tx is verified.
        emits txRemoved signal if tx is removed (e.g. replace-by-fee)
    """
    txMined = pyqtSignal()
    txRemoved = pyqtSignal()

    def __init__(self, parent=None):
        self._logger.debug('TxMonMixin.__init__')

        self._txid = ''

        self.register_callbacks()
        self.undo_when_gone()

    def on_destroy(self):
        self.unregister_callbacks()

    @qt_event_listener
    def on_event_verified(self, wallet, txid, info):
        if self._wallet and wallet == self._wallet.wallet and txid == self._txid:
            self._logger.debug('verified event for our txid %s' % txid)
            self.tx_verified()
            self.txMined.emit()

    @qt_event_listener
    def on_event_removed_transaction(self, wallet, tx):
        if self._wallet and wallet == self._wallet.wallet and tx.txid() == self._txid:
            self._logger.debug('remove tx for our txid %s' % self._txid)
            self.tx_removed()
            self.txRemoved.emit()

    txidChanged = pyqtSignal()
    @pyqtProperty(str, notify=txidChanged)
    def txid(self):
        return self._txid

    @txid.setter
    def txid(self, txid):
        if self._txid != txid:
            self._txid = txid
            self.get_tx()
            self.txidChanged.emit()

    # override
    def get_tx(self) -> None:
        pass

    # override
    def tx_verified(self) -> None:
        pass

    # override
    def tx_removed(self) -> None:
        pass


class QETxRbfFeeBumper(TxFeeSlider, TxMonMixin):
    _logger = get_logger(__name__)

    def __init__(self, parent=None):
        super().__init__(parent)

        self._oldfee = QEAmount()
        self._oldfee_rate = '0'
        self._orig_tx = None
        self._rbf = True
        self._bump_method = BumpFeeStrategy.PRESERVE_PAYMENT.name
        self._bump_methods_available = []

    oldfeeChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=oldfeeChanged)
    def oldfee(self) -> QEAmount:
        return self._oldfee

    @oldfee.setter
    def oldfee(self, oldfee: QEAmount):
        assert oldfee is None or isinstance(oldfee, QEAmount)
        if self._oldfee != oldfee:
            self._oldfee.copyFrom(oldfee)
            self.oldfeeChanged.emit()

    oldfeeRateChanged = pyqtSignal()
    @pyqtProperty(str, notify=oldfeeRateChanged)
    def oldfeeRate(self):
        return self._oldfee_rate

    @oldfeeRate.setter
    def oldfeeRate(self, oldfeerate):
        if self._oldfee_rate != oldfeerate:
            self._oldfee_rate = oldfeerate
            self.oldfeeRateChanged.emit()

    @pyqtProperty(str, notify=oldfeeRateChanged)
    def oldfeeRateText(self):  # Platurum (BR-102): shown; oldfeeRate is compared with the new rate
        return short_fee_rate(self._oldfee_rate)

    bumpMethodChanged = pyqtSignal()
    @pyqtProperty(str, notify=bumpMethodChanged)
    def bumpMethod(self):
        return self._bump_method

    @bumpMethod.setter
    def bumpMethod(self, bumpmethod: str) -> None:
        if self._bump_method != bumpmethod:
            self._bump_method = bumpmethod
            self.bumpMethodChanged.emit()
            self.update()

    bumpMethodsAvailableChanged = pyqtSignal()
    @pyqtProperty('QVariantList', notify=bumpMethodsAvailableChanged)
    def bumpMethodsAvailable(self):
        return self._bump_methods_available

    def get_tx(self):
        assert self._txid
        self._orig_tx = self._wallet.wallet.db.get_transaction(self._txid)
        assert self._orig_tx

        strategies, def_strat_idx = self._wallet.wallet.get_bumpfee_strategies_for_tx(tx=self._orig_tx)
        self._bump_methods_available = [{'value': strat.name, 'text': strat.text()} for strat in strategies]
        self.bumpMethodsAvailableChanged.emit()
        self.bumpMethod = strategies[def_strat_idx].name

        if not isinstance(self._orig_tx, PartialTransaction):
            self._orig_tx = PartialTransaction.from_tx(self._orig_tx)

        if not self._orig_tx.add_info_from_wallet_and_network(wallet=self._wallet.wallet, show_error=self._logger.error):
            return

        self.update_from_tx(self._orig_tx)

        self.oldfee = self.fee
        self.oldfeeRate = self.feeRate
        self.update()

    def tx_verified(self):
        self._valid = False
        self.validChanged.emit()
        self.warning = _('Base transaction has been mined')

    def tx_removed(self):
        self._valid = False
        self.validChanged.emit()
        self.warning = _('Base transaction disappeared')

    def update(self):
        if not self._txid or not self._orig_tx:
            # not initialized yet
            return

        if self._fee_policy.method == FeeMethod.FIXED:
            fee = self._fee_policy.value
            fee_per_kb = 1000 * fee / self._orig_tx.estimated_size()
        else:
            fee_per_kb = self._fee_policy.fee_per_kb(self._wallet.wallet.network)
            if fee_per_kb is None:
                # dynamic method and no network
                self._logger.debug('no fee_per_kb')
                self.warning = _('Cannot determine dynamic fees, not connected')
                return

        new_fee_rate = fee_per_kb / 1000
        if new_fee_rate <= float(self._oldfee_rate):
            self._valid = False
            self.validChanged.emit()
            self.warning = _("The new fee rate needs to be higher than the old fee rate.")
            return

        if not self._orig_tx.add_info_from_wallet_and_network(wallet=self._wallet.wallet, show_error=self._logger.error):
            self._valid = False
            self.validChanged.emit()
            self.warning = _("Transaction is missing info from network")
            return

        try:
            self._tx = self._wallet.wallet.bump_fee(
                tx=self._orig_tx,
                new_fee_rate=new_fee_rate,
                strategy=BumpFeeStrategy[self._bump_method],
            )
        except CannotBumpFee as e:
            self._valid = False
            self.validChanged.emit()
            self._logger.error(str(e))
            self.warning = str(e)
            return
        else:
            self.warning = ''

        self._tx.set_rbf(self.rbf)

        self.update_from_tx(self._tx)
        self.update_fee_warning_from_tx(tx=self._tx, invoice_amt=None)

        self._valid = True
        self.validChanged.emit()

    @pyqtSlot(result=str)
    def getNewTx(self):
        return str(self._tx)


class QETxCanceller(TxFeeSlider, TxMonMixin):
    _logger = get_logger(__name__)

    def __init__(self, parent=None):
        super().__init__(parent)

        self._oldfee = QEAmount()
        self._oldfee_rate = '0'
        self._orig_tx = None
        self._txid = ''
        self._rbf = True

    oldfeeChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=oldfeeChanged)
    def oldfee(self) -> QEAmount:
        return self._oldfee

    @oldfee.setter
    def oldfee(self, oldfee: QEAmount):
        assert oldfee is None or isinstance(oldfee, QEAmount)
        if self._oldfee != oldfee:
            self._oldfee.copyFrom(oldfee)
            self.oldfeeChanged.emit()

    oldfeeRateChanged = pyqtSignal()
    @pyqtProperty(str, notify=oldfeeRateChanged)
    def oldfeeRate(self):
        return self._oldfee_rate

    @oldfeeRate.setter
    def oldfeeRate(self, oldfeerate):
        if self._oldfee_rate != oldfeerate:
            self._oldfee_rate = oldfeerate
            self.oldfeeRateChanged.emit()

    @pyqtProperty(str, notify=oldfeeRateChanged)
    def oldfeeRateText(self):  # Platurum (BR-102): shown; oldfeeRate is compared with the new rate
        return short_fee_rate(self._oldfee_rate)

    def get_tx(self):
        assert self._txid
        self._orig_tx = self._wallet.wallet.db.get_transaction(self._txid)
        assert self._orig_tx

        if not isinstance(self._orig_tx, PartialTransaction):
            self._orig_tx = PartialTransaction.from_tx(self._orig_tx)

        if not self._orig_tx.add_info_from_wallet_and_network(wallet=self._wallet.wallet, show_error=self._logger.error):
            return

        self.update_from_tx(self._orig_tx)

        self.oldfee = self.fee
        self.oldfeeRate = self.feeRate
        self.update()

    def tx_verified(self):
        self._valid = False
        self.validChanged.emit()
        self.warning = _('Base transaction has been mined')

    def tx_removed(self):
        self._valid = False
        self.validChanged.emit()
        self.warning = _('Base transaction disappeared')

    def update(self):
        if not self._txid or not self._orig_tx:
            # not initialized yet
            return

        if self._fee_policy.method == FeeMethod.FIXED:
            fee = self._fee_policy.value
            fee_per_kb = 1000 * fee / self._orig_tx.estimated_size()
        else:
            fee_per_kb = self._fee_policy.fee_per_kb(self._wallet.wallet.network)
            if fee_per_kb is None:
                # dynamic method and no network
                self._logger.debug('no fee_per_kb')
                self.warning = _('Cannot determine dynamic fees, not connected')
                return

        new_fee_rate = fee_per_kb / 1000
        if new_fee_rate <= float(self._oldfee_rate):
            self._valid = False
            self.validChanged.emit()
            self.warning = _("The new fee rate needs to be higher than the old fee rate.")
            return

        if fee_per_kb < self._wallet.wallet.relayfee():
            self._valid = False
            self.validChanged.emit()
            self._logger.warning('feerate too low for relay')
            self.warning = messages.MSG_RELAYFEE
            return

        if not self._orig_tx.add_info_from_wallet_and_network(wallet=self._wallet.wallet, show_error=self._logger.error):
            self._valid = False
            self.validChanged.emit()
            self.warning = _("Transaction is missing info from network")
            return

        try:
            self._tx = self._wallet.wallet.dscancel(
                tx=self._orig_tx,
                new_fee_rate=new_fee_rate,
            )
        except CannotDoubleSpendTx as e:
            self._valid = False
            self.validChanged.emit()
            self._logger.error(str(e))
            self.warning = str(e)
            return
        else:
            self.warning = ''

        self._tx.set_rbf(self.rbf)

        self.update_from_tx(self._tx)
        self.update_fee_warning_from_tx(tx=self._tx, invoice_amt=None)

        self._valid = True
        self.validChanged.emit()

    @pyqtSlot(result=str)
    def getNewTx(self):
        return str(self._tx)


class QETxCpfpFeeBumper(TxFeeSlider, TxMonMixin):
    _logger = get_logger(__name__)

    def __init__(self, parent=None):
        super().__init__(parent)

        self._input_amount = QEAmount()
        self._output_amount = QEAmount()
        self._total_fee = QEAmount()
        self._total_fee_rate = 0
        self._total_size = 0

        self._parent_tx = None
        self._new_tx = None
        self._parent_tx_size = 0
        self._parent_fee = 0  # type: int | None
        self._max_fee = 0
        self._txid = ''
        self._rbf = True

    totalFeeChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=totalFeeChanged)
    def totalFee(self) -> QEAmount:
        return self._total_fee

    @totalFee.setter
    def totalFee(self, totalfee: QEAmount):
        assert totalfee is None or isinstance(totalfee, QEAmount)
        if self._total_fee != totalfee:
            self._total_fee.copyFrom(totalfee)
            self.totalFeeChanged.emit()

    totalFeeRateChanged = pyqtSignal()
    @pyqtProperty(str, notify=totalFeeRateChanged)
    def totalFeeRate(self):
        return self._total_fee_rate

    @totalFeeRate.setter
    def totalFeeRate(self, totalfeerate):
        if self._total_fee_rate != totalfeerate:
            self._total_fee_rate = totalfeerate
            self.totalFeeRateChanged.emit()

    @pyqtProperty(str, notify=totalFeeRateChanged)
    def totalFeeRateText(self):  # Platurum (BR-102): shown; totalFeeRate is the Manual echo of the fee policy
        return short_fee_rate(self._total_fee_rate)

    inputAmountChanged = pyqtSignal()
    @pyqtProperty(QEAmount, notify=inputAmountChanged)
    def inputAmount(self):
        return self._input_amount

    outputAmountChanged = pyqtSignal()
    @pyqtProperty(QEAmount, notify=outputAmountChanged)
    def outputAmount(self):
        return self._output_amount

    totalSizeChanged = pyqtSignal()
    @pyqtProperty(int, notify=totalSizeChanged)
    def totalSize(self):
        return self._total_size

    def get_tx(self):
        assert self._txid
        self._parent_tx = self._wallet.wallet.db.get_transaction(self._txid)
        assert self._parent_tx

        if isinstance(self._parent_tx, PartialTransaction):
            self._logger.error('unexpected PartialTransaction')
            return

        self._parent_tx_size = self._parent_tx.estimated_size()
        self._parent_fee = self._wallet.wallet.get_tx_info(self._parent_tx).fee

        if self._parent_fee is None:
            self._logger.error(_("Can't CPFP: unknown fee for parent transaction."))
            self.warning = _("Can't CPFP: unknown fee for parent transaction.")
            return

        self._new_tx = self._wallet.wallet.cpfp(self._parent_tx, 0)
        self._total_size = self._parent_tx_size + self._new_tx.estimated_size()
        self.totalSizeChanged.emit()
        self._max_fee = self._new_tx.output_value()
        self._input_amount.satsInt = self._max_fee

        self.update()

    def get_child_fee_from_total_feerate(self, fee_per_kb: Optional[int]) -> Optional[int]:
        if fee_per_kb is None:
            return None
        package_fee = FeePolicy.estimate_fee_for_feerate(fee_per_kb=fee_per_kb, size=self._total_size)
        return self.get_child_fee_from_total_fee(package_fee)

    def get_child_fee_from_total_fee(self, fee: int) -> int:
        child_fee = fee - self._parent_fee
        child_fee = min(self._max_fee, child_fee)
        return child_fee

    def tx_verified(self):
        self._valid = False
        self.validChanged.emit()
        self.warning = _('Base transaction has been mined')

    def tx_removed(self):
        self._valid = False
        self.validChanged.emit()
        self.warning = _('Base transaction disappeared')

    def update(self):
        if not self._txid:  # not initialized yet
            return

        assert self._parent_tx

        self._valid = False
        self.validChanged.emit()
        self.warning = ''

        if self._parent_fee is None:
            self._logger.error(_("Can't CPFP: unknown fee for parent transaction."))
            self.warning = _("Can't CPFP: unknown fee for parent transaction.")
            return

        if self._fee_policy.method == FeeMethod.FIXED:
            fee = self.get_child_fee_from_total_fee(self._fee_policy.value)
        else:
            fee_per_kb = self._fee_policy.fee_per_kb(self._wallet.wallet.network)
            if fee_per_kb is None:
                # dynamic method and no network
                self._logger.debug('no fee_per_kb')
                self.warning = _('Cannot determine dynamic fees, not connected')
                return
            fee = self.get_child_fee_from_total_feerate(fee_per_kb=fee_per_kb)

        if fee is None:
            self._logger.warning('no fee')
            self.warning = _('No fee')
            return
        if fee > self._max_fee:
            self._logger.warning('max fee exceeded')
            self.warning = _('Max fee exceeded')
            return
        min_child_fee = FeePolicy.estimate_fee_for_feerate(fee_per_kb=self._wallet.wallet.relayfee(), size=self._total_size)
        if fee < min_child_fee:
            self._logger.warning('feerate too low for relay')
            self.warning = messages.MSG_RELAYFEE
            return

        comb_fee = fee + self._parent_fee
        comb_feerate = comb_fee / self._total_size

        if comb_feerate < (self._parent_fee / self._parent_tx_size):
            self._logger.debug('combined feerate below parent tx feerate')
            self.warning = _('Combined feerate should be greater than the parent tx feerate')
            return

        self._fee.satsInt = fee
        self._output_amount.satsInt = self._max_fee - fee
        self.outputAmountChanged.emit()

        self._total_fee.satsInt = fee + self._parent_fee
        self._total_fee_rate = str(quantize_feerate(comb_feerate))

        try:
            self._new_tx = self._wallet.wallet.cpfp(self._parent_tx, fee)
        except CannotCPFP as e:
            self._logger.error(str(e))
            self.warning = str(e)
            return

        child_feerate = fee / self._new_tx.estimated_size()
        self.feeRate = str(quantize_feerate(child_feerate))

        self.update_inputs_from_tx(self._new_tx)
        self.update_outputs_from_tx(self._new_tx)
        self.update_target()
        self.update_manual_fields()

        self._valid = True
        self.validChanged.emit()

    def update_manual_fields(self):
        if self._fee_method == FeeSlider.FSMethod.MANUAL:
            if self._fee_policy.method == FeeMethod.FIXED:
                self._userFeerate = self._total_fee_rate
                self.userFeerateChanged.emit()
            else:
                self._userFee = self._total_fee.satsStr
                self.userFeeChanged.emit()

    @pyqtSlot(result=str)
    def getNewTx(self):
        return str(self._new_tx)


class QETxSweepFinalizer(QETxFinalizer):
    _logger = get_logger(__name__)
    _spends_wallet_coins = False  # BR-882: those of the foreign keys

    txinsRetrieved = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)

        self._private_keys = ''
        self._txins_and_keys = None  # type: tuple[Sequence[PartialTxInput], Mapping[bytes, bytes]] | None
        self._amount = QEAmount(is_max=True)

        self.txinsRetrieved.connect(self.update)

    privateKeysChanged = pyqtSignal()
    @pyqtProperty(str, notify=privateKeysChanged)
    def privateKeys(self):
        return self._private_keys

    @privateKeys.setter
    def privateKeys(self, private_keys):
        if self._private_keys != private_keys:
            self._private_keys = private_keys
            self.update_privkeys()
            self.privateKeysChanged.emit()

    def make_sweep_tx(self):
        address = self._wallet.wallet.get_receiving_address()
        assert self._wallet.wallet.is_mine(address)
        assert self._txins_and_keys is not None

        coins, keypairs = copy.deepcopy(self._txins_and_keys)
        outputs = [PartialTxOutput.from_address_and_value(address, value='!')]

        tx = self._wallet.wallet.make_unsigned_transaction(
            coins=coins, outputs=outputs, fee_policy=self._fee_policy, rbf=self._rbf, is_sweep=True)
        self._logger.debug('fee: %d, inputs: %d, outputs: %d' % (tx.get_fee(), len(tx.inputs()), len(tx.outputs())))

        tx.sign(keypairs)
        return tx

    def update_privkeys(self):
        privkeys = keystore.get_private_keys(self._private_keys)

        @ignore_if_destroyed(self)
        def fetch_privkeys_info():
            try:
                coins, keypairs = self._wallet.wallet.network.run_from_another_thread(sweep_preparations(privkeys, self._wallet.wallet.network))
                self._txins_and_keys = coins, keypairs
                # Platurum (BR-95): the number of inputs only, never the keypairs (upstream #11178 says the same)
                self._logger.debug(f'sweep: {len(coins)} inputs found')
            except NetworkException as e:
                self.warning = _('Network error') + ': ' + str(e)
                return
            except UserFacingException as e:
                self.warning = str(e)
                return
            self.txinsRetrieved.emit()

        threading.Thread(target=fetch_privkeys_info, daemon=True).start()

    def update(self):
        if not self._wallet:
            self._logger.debug('wallet not set, ignoring update()')
            return
        if not self._private_keys:
            self._logger.debug('private keys not set, ignoring update()')
            return
        if self._txins_and_keys is None:
            self._logger.debug('txins not set, ignoring update()')
            return

        try:
            # make unsigned transaction
            tx = self.make_sweep_tx()
        except NoDynamicFeeEstimates:
            self.warning = _('No dynamic fee estimates available')
            self._valid = False
            self.validChanged.emit()
            return
        except NotEnoughFunds:
            self.warning = _('Not enough funds')
            self._valid = False
            self.validChanged.emit()
            return

        self._tx = tx

        amount = tx.output_value()

        self._effectiveAmount.satsInt = amount
        self.effectiveAmountChanged.emit()

        self.update_from_tx(tx)
        self.update_fee_warning_from_tx(tx=self._tx, invoice_amt=amount)

        self._valid = True
        self.validChanged.emit()

        self.on_signed_tx(False, tx)

    @pyqtSlot()
    def send(self):
        self._wallet.broadcast(self._tx)
        self._wallet.wallet.set_label(self._tx.txid(), _('Sweep transaction'))
