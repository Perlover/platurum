import copy
import threading
from decimal import Decimal
from enum import IntEnum
from typing import Optional, Dict, Any, Tuple
from urllib.parse import urlparse

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, pyqtEnum, QTimer, QVariant

from electrum.i18n import _
from electrum.logging import get_logger
from electrum.invoices import (
    Invoice, PR_UNPAID, PR_EXPIRED, PR_UNKNOWN, PR_PAID, PR_INFLIGHT, PR_FAILED, PR_ROUTING, PR_UNCONFIRMED,
    PR_BROADCASTING, PR_BROADCAST, LN_EXPIRY_NEVER
)
from electrum.transaction import PartialTxOutput, TxOutput
from electrum.lnutil import format_short_channel_id, LnFeatures
from electrum.lnurl import LNURL6Data, make_lnurl_pay_record, success_action_view, service_name
from electrum.lnchannel import PeerState, ChannelState
from electrum.lnworker import _payment_failure_text, _FAILED_REFUSED
from electrum.bitcoin import COIN, address_to_script
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType
from electrum.util import now, InvoiceError, parse_max_spend

from electrum.gui.common_qt.util import QtEventListener, qt_event_listener

from .qetypes import QEAmount
from .qenetwork import explain_payment_failure
from .qewallet import QEWallet, held_text, recipient_sat, _can_send_shown, explain_next_limits
from .util import status_update_timer_interval


def userinfo_for_invoice_status(status: int) -> str:
    # note: keep this a function, so _() is evaluated at call time, not at import time
    return {
        PR_EXPIRED: _('This invoice has expired'),
        PR_PAID: _('This invoice was already paid'),
        PR_INFLIGHT: _('Payment in progress...'),
        PR_ROUTING: _('Payment in progress...'),
        PR_BROADCASTING: _('Payment in progress...') + ' (' + _('broadcasting') + ')',
        PR_BROADCAST:  _('Payment in progress...') + ' (' + _('broadcast successfully') + ')',
        PR_UNCONFIRMED: _('Payment in progress...') + ' (' + _('waiting for confirmation') + ')',
        PR_UNKNOWN: _('Invoice has unknown status'),
    }[status]


class QEInvoice(QObject, QtEventListener):
    TIMEOUT_WAIT_FOR_CHANNEL_REESTABLISHMENT = 15  # duration we show the "connecting to lightning peers..." message

    @pyqtEnum
    class Type(IntEnum):
        Invalid = -1
        OnchainInvoice = 0
        LightningInvoice = 1
        LNURLPayRequest = 2

    @pyqtEnum
    class Status(IntEnum):
        Unpaid = PR_UNPAID
        Expired = PR_EXPIRED
        Unknown = PR_UNKNOWN
        Paid = PR_PAID
        Inflight = PR_INFLIGHT
        Failed = PR_FAILED
        Routing = PR_ROUTING
        Unconfirmed = PR_UNCONFIRMED
        Broadcasting = PR_BROADCASTING
        Broadcast = PR_BROADCAST

    @pyqtEnum
    class UserinfoStatus(IntEnum):
        Info = 0
        Warning = 1
        Error = 2

    _logger = get_logger(__name__)

    invoiceChanged = pyqtSignal()
    invoiceSaved = pyqtSignal([str], arguments=['key'])
    amountOverrideChanged = pyqtSignal()
    maxAmountMessage = pyqtSignal([str], arguments=['message'])

    def __init__(self, parent=None):
        super().__init__(parent)

        self._wallet = None  # type: Optional[QEWallet]
        self._isSaved = False
        self._canSave = False
        self._canPay = False
        self._key = None
        self._invoiceType = QEInvoice.Type.Invalid
        self._effectiveInvoice = None  # type: Optional[Invoice]
        self._userinfo = ''
        self._userinfoStatus = QEInvoice.UserinfoStatus.Info
        self._insufficient = False
        self._paid_in_this_session = False
        self._lnprops = {}
        self._amount = QEAmount()
        self._amountOverride = QEAmount()
        self._onchainAmount = QEAmount()
        self._lightningCanSend = QEAmount()   # BR-286: the page's «Can send» for THIS invoice

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.updateStatusString)

        self._amountOverride.valueChanged.connect(self._on_amountoverride_value_changed)

        # Platurum (BR-416): the invoice the running Max estimate is made for (None: none runs)
        self._max_for = None  # type: Optional[Invoice]

        self._sending_elsewhere = False   # BR-847

        # Platurum (BR-882, BR-885, BR-887: track one-coin plan v2): the page waits for coins held for a payment on its way; the
        # status last told (what colour and icon show); this invoice is being paid (beingPaid); the wallet's money changed
        # while an estimate of Max ran
        self._waits_for_coins = False
        self._told_status = None  # type: Optional[int]
        self._being_paid = False
        self._max_again = False
        self.statusChanged.connect(self._on_status_told)

        self.register_callbacks()
        self.undo_when_gone()

    def on_destroy(self):
        self.unregister_callbacks()

    # Platurum (BR-164, plan explain-next v3 D4''): the four handlers run on the Qt thread (qt_event_listener), queued
    # after the core's event, never inline on the asyncio thread under a lock the core holds (add_transaction fires
    # invoice_status inside adb.lock): every update_status of this object then runs on one thread, so the page's text
    # and `insufficient` always come from one run. The two payment handlers got the wallet guard of the other two
    # (re-check v3, E23): the event may now arrive after the page's wallet went away.
    @qt_event_listener
    def on_event_payment_succeeded(self, wallet, key):
        if self._wallet and wallet == self._wallet.wallet and key == self.key:
            self.statusChanged.emit()
            self.update_status()

    @qt_event_listener
    def on_event_payment_failed(self, wallet, key, reason):
        if self._wallet and wallet == self._wallet.wallet and key == self.key:
            self.statusChanged.emit()
            self.update_status()
            # deliberately override the userinfo computed by update_status()
            # Platurum (BR-17): "No path found" while the network map is still loading says so
            reason = explain_payment_failure(wallet.network, reason)
            self.set_userinfo(_('Payment failed: ') + reason, QEInvoice.UserinfoStatus.Error)
            self._set_insufficient(False)   # BR-164: the page no longer shows the refusal

    @qt_event_listener
    def on_event_invoice_status(self, wallet, key, status):
        if self._wallet and wallet == self._wallet.wallet and (
                key == self.key or self._pays_the_same(wallet.get_invoice(key))):
            self._note_being_paid(status)  # (the one the event carries: a later one may have replaced it in the wallet)
            self.update_status()
            self.statusChanged.emit()

    @qt_event_listener
    def on_event_channel(self, wallet, channel):
        if self._wallet and wallet == self._wallet.wallet:
            self.update_status()

    walletChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self) -> QEWallet:
        return self._wallet

    @wallet.setter
    def wallet(self, wallet: QEWallet):
        assert wallet is None or isinstance(wallet, QEWallet)
        if self._wallet != wallet:
            self._wallet = wallet
            self.walletChanged.emit()

    @pyqtProperty(int, notify=invoiceChanged)
    def invoiceType(self):
        return self._invoiceType

    # not a qt setter, don't let outside set state
    def setInvoiceType(self, invoiceType: Type):
        self._invoiceType = invoiceType

    @pyqtProperty(str, notify=invoiceChanged)
    def message(self):
        return self._effectiveInvoice.message if self._effectiveInvoice else ''

    # Platurum (BR-657, track labels plan v2 Р4 + Q1, check-2 E3): the label this invoice brings to the label fields (the
    # amount screen's, BR-669, and the payment window's) — for the parser the BIP21 `label` of the URI it validated
    # (QEInvoiceParser._uri_label); BR-673 (track label-saved plan v2 D4): for a saved on-chain invoice opened by its key
    # the label kept with it by «Save» (wallet.get_saved_invoice_label), '' when none was kept
    @pyqtProperty(str, notify=invoiceChanged)
    def bip21Label(self):
        return self._bip21_label()

    def _bip21_label(self) -> str:
        try:
            if not self._wallet or not self._key or not self._effectiveInvoice \
                    or self.invoiceType != QEInvoice.Type.OnchainInvoice:
                return ''
            return self._wallet.wallet.get_saved_invoice_label(self._key)
        except Exception as e:
            self._logger.error(f'bip21Label: {type(e).__name__}')
            return ''

    @pyqtProperty('quint64', notify=invoiceChanged)
    def time(self):
        return self._effectiveInvoice.time if self._effectiveInvoice else 0

    @pyqtProperty('quint64', notify=invoiceChanged)
    def expiration(self):
        return self._effectiveInvoice.exp if self._effectiveInvoice else 0

    @pyqtProperty(str, notify=invoiceChanged)
    def address(self):
        return self._effectiveInvoice.get_address() if self._effectiveInvoice else ''

    # --- Platurum (BR-193, plan lnurl-success D10, D7) ---
    def _lnurl_record(self) -> Optional[dict]:
        if not self._wallet or not self._key:
            return None
        return self._wallet.wallet.get_lnurl_record(self._key)

    def _payable_address(self) -> str:
        """the address this app may pay the invoice to: its fallback address, except for a Lightning invoice whose
        service sent an aes reply (its code exists only with the preimage of a Lightning payment, D10)"""
        address = self.address
        if address and self.invoiceType == QEInvoice.Type.LightningInvoice:
            record = self._lnurl_record()
            action = record.get('action') if record else None
            if isinstance(action, dict) and action.get('tag') == 'aes':
                return ''
        return address

    @pyqtProperty(str, notify=invoiceChanged)
    def payableAddress(self):
        return self._payable_address()

    @pyqtProperty(QEAmount, notify=invoiceChanged)
    def amount(self):
        if not self._effectiveInvoice:
            self._amount.clear()
            return self._amount
        self._amount.copyFrom(QEAmount(from_invoice=self._effectiveInvoice))
        return self._amount

    # Platurum (BR-889, track pay-again-2): a property, as `amount`: an object returned by a slot would be QML's to delete
    @pyqtProperty(QEAmount, notify=amountOverrideChanged)
    def onchainAmount(self):
        """what the payment window of a Lightning invoice pays on-chain, in whole sat: what the invoice asks
        (Invoice.get_outputs), or, when it has no amount, the entered one"""
        sats = 0
        if self._effectiveInvoice and self.invoiceType == QEInvoice.Type.LightningInvoice:
            if not self._effectiveInvoice.get_amount_msat():
                sats = self._amountOverride.satsInt
            elif outputs := self._effectiveInvoice.get_outputs():
                sats = outputs[0].value
        self._onchainAmount.copyFrom(QEAmount(amount_sat=sats, amount_msat=sats * 1000))
        return self._onchainAmount

    @pyqtProperty(QVariant, notify=amountOverrideChanged)
    def amountOverride(self) -> QEAmount:
        return self._amountOverride

    @amountOverride.setter
    def amountOverride(self, new_amount: QEAmount):
        assert new_amount is None or isinstance(new_amount, QEAmount)
        self._logger.debug(f'set new override amount {repr(new_amount)}')
        self._amountOverride.copyFrom(new_amount)
        self.amountOverrideChanged.emit()

    @pyqtSlot()
    def _on_amountoverride_value_changed(self):
        self.update_status()

    # --- Platurum (BR-286, plan invoice-can-send v2 D2, D3): «Can send» for THIS invoice ---
    def _one_part_only(self) -> bool:
        """a Lightning invoice that cannot be split: without the MPP bit the core sends it in ONE part over one channel
        (LNWallet.create_routes_for_payment skips every split configuration; the same predicate as there)"""
        if self.invoiceType != QEInvoice.Type.LightningInvoice or not self._effectiveInvoice:
            return False
        return not self._effectiveInvoice._lnaddr.get_features().supports(LnFeatures.BASIC_MPP_OPT)

    def _one_channel_msat(self) -> Optional[int]:
        """what one channel can send (msat, the wallet's money snapshot) when THIS invoice cannot be split; else None"""
        if not self._wallet or not self._one_part_only():
            return None
        return self._wallet.lightning_can_send_one_channel_msat()

    lightningCanSendChanged = pyqtSignal()
    @pyqtProperty(QEAmount, notify=lightningCanSendChanged)
    def lightningCanSend(self):
        """the page's «Can send» (the line under the amount, its tap, the row): the wallet's figure, or for an invoice
        that cannot be split what one channel can send (whole sat, as the wallet's figure); 0 without a wallet.
        PaymentFlow's «Pay on-chain instead?» does not read this floored figure: aboveLightningCanSend() decides it in
        msat (BR-310)"""
        if not self._wallet:
            self._lightningCanSend.satsInt = 0
            return self._lightningCanSend
        one = self._one_channel_msat()
        self._lightningCanSend.satsInt = one // 1000 if one is not None else self._wallet.lightningCanSend.satsInt
        return self._lightningCanSend

    # --- Platurum (BR-310, plan pay-msat v1 D1, D2): «Pay on-chain instead?» decided in msat ---
    def _lightning_can_send_msat(self) -> int:
        """the invoice's «Can send» in msat — what lightningCanSend shows before it is floored to the sat (the same
        snapshot): what one channel can send for an invoice that cannot be split, else the wallet's figure; 0 without
        a wallet or without Lightning"""
        if not self._wallet or not self._wallet.isLightning:
            return 0
        one = self._one_channel_msat()
        if one is not None:
            return one
        snap = self._wallet._money_snapshot()
        return int(snap.can_send.total * 1000) if snap else 0

    @pyqtSlot(result=bool)
    def aboveLightningCanSend(self) -> bool:
        """PaymentFlow.doPay's «Pay on-chain instead?»: the amount to pay (the entered one, else the invoice's) is above
        the invoice's «Can send», both in msat; False for an invoice that is not Lightning, and for an amount below one
        sat (paid on-chain it would be 0 sat, so doPay keeps the Lightning path for it — review A1)"""
        if self.invoiceType != QEInvoice.Type.LightningInvoice:
            return False
        amount = self.amountOverride if not self.amountOverride.isEmpty else self.amount
        if amount.msatsInt < 1000:
            return False
        return amount.msatsInt > self._lightning_can_send_msat()

    # --- Platurum (BR-822, track second-link plan v2 D4): one link tapped twice makes two on-chain invoices with two ids
    # (get_id hashes the outputs and the time the link was read): a page follows the PAYMENT, any stored invoice with the
    # same outputs, not only its own key — so no page offers to pay again what is being paid from another one ---
    def _pays_the_same(self, other: Optional[Invoice]) -> bool:
        """on-chain, the same scripts and amounts in the same order (Lightning: the payment hash is the key)"""
        mine = self._effectiveInvoice
        if mine is None or other is None or mine.is_lightning() or other.is_lightning():
            return False
        return ([(o.scriptpubkey, o.value) for o in mine.get_outputs()]
                == [(o.scriptpubkey, o.value) for o in other.get_outputs()])

    def _wallet_status(self) -> int:
        """the wallet's status of this invoice. BR-831: what is being sent, or was accepted and not heard of yet, counts for
        every invoice it pays, stored or not (wallet.set_broadcasting)"""
        return self._wallet.wallet.get_invoice_status(self._effectiveInvoice)

    # --- Platurum (BR-847): a page whose amount is TYPED (a bare address, a Lightning invoice without an amount paid to its
    # fallback address: the invoice itself asks for nothing) cannot be told by its outputs that another page pays the same
    # recipient. InvoicePage follows that very payment instead; what the wallet knows of the address (older invoices, older
    # or mined transactions) never decides here ---
    @pyqtSlot(str, result=bool)
    def typedFor(self, address: str) -> bool:
        """does this page hold an amount typed for `address`? (a Lightning invoice paid already keeps its page)"""
        return bool(address) and self.address == address and not self.amountOverride.isEmpty and self.status != PR_PAID

    @pyqtSlot(bool)
    def setSendingElsewhere(self, sending: bool) -> None:
        """a payment to this recipient is being sent from another page: «Pay...» is off meanwhile, the amount stays"""
        if self._sending_elsewhere != sending:
            self._sending_elsewhere = sending
            self.update_status()
            self.statusChanged.emit()

    @pyqtSlot(str, result=bool)
    def paidBy(self, txid: str) -> bool:
        """Platurum (BR-822, plan v2 D5, edit E1): does the wallet's transaction `txid` pay this invoice — each of its
        scripts exactly what it asks («!»: anything)? False for an invoice without an amount or without an address.
        BR-847: with an amount typed on the page — does it pay the address of the page, whatever the amount."""
        if not self._wallet or not self._effectiveInvoice or not txid:
            return False
        tx = self._wallet.wallet.db.get_transaction(txid)
        if tx is None:
            return False
        asked = {}  # type: Dict[bytes, Optional[int]]  # None: whatever is left («!»)
        for o in self._effectiveInvoice.get_outputs():
            before = asked.get(o.scriptpubkey, 0)
            asked[o.scriptpubkey] = None if before is None or parse_max_spend(o.value) else before + o.value
        if self.typedFor(self.address):
            asked = {address_to_script(self.address): None}
        paid = {}  # type: Dict[bytes, int]
        for o in tx.outputs():
            paid[o.scriptpubkey] = paid.get(o.scriptpubkey, 0) + o.value
        return bool(asked) and all(
            paid.get(spk, 0) > 0 if value is None else 0 < value == paid.get(spk, 0) for spk, value in asked.items())

    # --- Platurum (BR-887, track one-coin plan v2 D10 + E14): this invoice is being paid, or was paid since: its payment window
    # that has sent nothing does not pay it once more (PaymentFlow.payOnchain). Only a status that says so turns it on: «paid» and
    # «waiting for confirmation» alone may be told of another payment to a reused address (BR-891) ---
    beingPaidChanged = pyqtSignal()
    @pyqtProperty(bool, notify=beingPaidChanged)
    def beingPaid(self):
        return self._being_paid

    def _note_being_paid(self, status: int) -> None:
        if status in (PR_BROADCASTING, PR_BROADCAST, PR_INFLIGHT, PR_ROUTING):
            being_paid = True
        elif status in (PR_UNPAID, PR_FAILED, PR_EXPIRED):
            being_paid = False
        else:
            return
        if self._being_paid != being_paid:
            self._being_paid = being_paid
            self.beingPaidChanged.emit()

    @pyqtSlot()
    def _on_status_told(self) -> None:
        if self._effectiveInvoice is None or self._wallet is None:
            return
        self._told_status = self.status
        self._note_being_paid(self._told_status)

    statusChanged = pyqtSignal()
    @pyqtProperty(int, notify=statusChanged)
    def status(self):
        if not self._effectiveInvoice:
            return PR_UNKNOWN
        if self._sending_elsewhere:  # BR-847
            return PR_BROADCASTING
        if self.invoiceType == QEInvoice.Type.OnchainInvoice and self._effectiveInvoice.get_amount_sat() == 0:
            # no amount set, not a final invoice, get_invoice_status would be wrong
            return PR_UNPAID
        return self._wallet_status()

    @pyqtProperty(str, notify=statusChanged)
    def statusString(self):
        if not self._effectiveInvoice:
            return ''
        return self._effectiveInvoice.get_status_str(self._wallet_status())

    # Platurum (BR-425): past its expiry time, whatever the status — the core turns only an unpaid invoice into
    # PR_EXPIRED (wallet.check_expired_status), a failed one stays PR_FAILED past its expiry. Re-read with the status
    # (the expiry timer emits statusChanged)
    @pyqtProperty(bool, notify=statusChanged)
    def pastExpiry(self):
        return bool(self._effectiveInvoice) and self._effectiveInvoice.has_expired()

    # Platurum (BR-450): the ONE rule «shown as expired» — the status Expired, or a failed invoice past its expiry time
    # (BR-446, _failed_past_expiry); every consumer reads this: the page's status card, amount editor, edit mode and
    # expiry row, the expiry timer, update_status, the «Why?» sheet's explainPay. Re-read with the status
    @pyqtProperty(bool, notify=statusChanged)
    def shownExpired(self):
        return self.status == PR_EXPIRED or self._failed_past_expiry()

    # Platurum (BR-193, plan lnurl-success D7): re-read with the status (payment_succeeded emits statusChanged)
    @pyqtProperty('QVariantMap', notify=statusChanged)
    def successAction(self):
        """the service's reply to show after paying (lnurl.success_action_view): {} unless the invoice is paid"""
        try:
            if (not self._effectiveInvoice or self.invoiceType != QEInvoice.Type.LightningInvoice
                    or self.status != PR_PAID):
                return {}
            record = self._lnurl_record()
            if not record:
                return {}
            lnworker = self._wallet.wallet.lnworker
            preimage = lnworker.get_preimage(bytes.fromhex(self._key)) if lnworker else None
            return success_action_view(record, preimage)
        except Exception as e:
            self._logger.error(f'successAction: {type(e).__name__}')
            return {}

    isSavedChanged = pyqtSignal()
    @pyqtProperty(bool, notify=isSavedChanged)
    def isSaved(self):
        return self._isSaved

    canSaveChanged = pyqtSignal()
    @pyqtProperty(bool, notify=canSaveChanged)
    def canSave(self):
        return self._canSave

    @canSave.setter
    def canSave(self, canSave):
        if self._canSave != canSave:
            self._canSave = canSave
            self.canSaveChanged.emit()

    canPayChanged = pyqtSignal()
    @pyqtProperty(bool, notify=canPayChanged)
    def canPay(self):
        return self._canPay

    @canPay.setter
    def canPay(self, canPay):
        if self._canPay != canPay:
            self._canPay = canPay
            self.canPayChanged.emit()

    keyChanged = pyqtSignal()
    @pyqtProperty(str, notify=keyChanged)
    def key(self):
        return self._key

    @key.setter
    def key(self, key):
        self._key = key
        invoice = copy.copy(self._wallet.wallet.get_invoice(key))  # copy, so any mutations stay out of wallet invoice list
        self._logger.debug(f'invoice from key {key}: {repr(invoice)}')
        self.set_effective_invoice(invoice)
        self.keyChanged.emit()

    userinfoChanged = pyqtSignal()
    @pyqtProperty(str, notify=userinfoChanged)
    def userinfo(self):
        return self._userinfo

    userinfoStatusChanged = pyqtSignal()
    @pyqtProperty(int, notify=userinfoStatusChanged)
    def userinfoStatus(self):
        return self._userinfoStatus

    def set_userinfo(self, userinfo: str, status: 'QEInvoice.UserinfoStatus' = UserinfoStatus.Info):
        if self._userinfoStatus != status:
            self._userinfoStatus = status
            self.userinfoStatusChanged.emit()
        if self._userinfo != userinfo:
            self._userinfo = userinfo
            self.userinfoChanged.emit()

    # Platurum (BR-164): the page shows the refusal «Insufficient balance» (and its «Why?») — written by update_status
    # with the text, by on_event_payment_failed and by clear()
    insufficientChanged = pyqtSignal()
    @pyqtProperty(bool, notify=insufficientChanged)
    def insufficient(self):
        return self._insufficient

    def _set_insufficient(self, insufficient: bool):
        if self._insufficient != insufficient:
            self._insufficient = insufficient
            self.insufficientChanged.emit()

    @pyqtProperty('QVariantMap', notify=invoiceChanged)
    def lnprops(self):
        return self._lnprops

    def set_lnprops(self):
        self._lnprops = {}
        if not self.invoiceType == QEInvoice.Type.LightningInvoice:
            return

        lnaddr = self._effectiveInvoice._lnaddr
        ln_routing_info = lnaddr.get_routing_info()
        self._logger.debug(str(ln_routing_info))

        self._lnprops = {
            'pubkey': lnaddr.pubkey.serialize().hex(),
            'payment_hash': lnaddr.paymenthash.hex(),
            'r': [{
                'node': self.name_for_node_id(x[-1][0]),
                'scid': format_short_channel_id(x[-1][1])
                } for x in ln_routing_info] if ln_routing_info else []
        }

    def name_for_node_id(self, node_id):
        lnworker = self._wallet.wallet.lnworker
        return (lnworker.lnpeermgr.get_node_alias(node_id) if lnworker else None) or node_id.hex()

    def set_effective_invoice(self, invoice: Invoice):
        self._paid_in_this_session = False
        self._effectiveInvoice = invoice

        if invoice is None:
            self.setInvoiceType(QEInvoice.Type.Invalid)
        else:
            if invoice.is_lightning():
                self.setInvoiceType(QEInvoice.Type.LightningInvoice)
            else:
                self.setInvoiceType(QEInvoice.Type.OnchainInvoice)
            self._isSaved = self._wallet.wallet.get_invoice(invoice.get_id()) is not None

        self.set_lnprops()

        self.update_status()

        self.invoiceChanged.emit()
        self.statusChanged.emit()
        self.isSavedChanged.emit()
        self.lightningCanSendChanged.emit()   # BR-286 (plan v2 D3)

        self.set_status_timer()

    def set_status_timer(self):
        # Platurum (BR-446): a failed invoice past its expiry time is shown as expired — the timer that reaches the
        # expiry re-runs update_status, as for the status Expired (the stored status stays PR_FAILED)
        if not self.shownExpired:
            if self.expiration > 0 and self.expiration != LN_EXPIRY_NEVER:
                interval = status_update_timer_interval(self.time + self.expiration)
                if interval > 0:
                    self._timer.setInterval(interval)  # msec
                    self._timer.start()
        else:
            self.update_status()  # status went to PR_EXPIRED (BR-446: or a failed invoice went past its expiry time)

    def _failed_past_expiry(self) -> bool:
        """Platurum (BR-446): a failed invoice past its expiry time — the core keeps it PR_FAILED (only an unpaid one
        becomes PR_EXPIRED, wallet.check_expired_status), yet refuses a new try of it as expired; the page shows it as
        expired: «Pay...» off, the line and the expiry row as for the status Expired"""
        return self.status == PR_FAILED and self.pastExpiry

    @pyqtSlot()
    def updateStatusString(self):
        self.statusChanged.emit()
        self.set_status_timer()

    def update_status(self):
        """Update GUI:
        - sets canPay flag
        - sets canSave flag
        - updates user info text
        """
        self.canPay = False
        self.canSave = False
        self._waits_for_coins = False

        amount = self.amountOverride if not self.amountOverride.isEmpty else self.amount

        # Invalid and LNURLPayRequest have no _effectiveInvoice, so payability cannot be determined.
        is_directly_payable = self.invoiceType in [
            QEInvoice.Type.LightningInvoice, QEInvoice.Type.OnchainInvoice]

        if is_directly_payable:
            self.canSave = not bool(self._wallet.wallet.get_invoice(self._effectiveInvoice.get_id()))

        userinfo = ''
        userinfo_status = QEInvoice.UserinfoStatus.Info
        insufficient = False   # Platurum (BR-164, plan explain-next D4'/D4''): written with the text, in `finally`
        try:
            if self.amount.isEmpty:
                userinfo = _('Enter the amount you want to send')

            status = self.status

            # Platurum (BR-446): a failed invoice past its expiry time cannot be paid (the core refuses it as expired):
            # «Pay...» stays off and the line says so, whatever the amount (before the empty-amount return, so the
            # same invoice pasted again does not ask for an amount). BR-450: by the one rule shownExpired — for the status
            # Expired this is the line its own branch below gave (userinfo_for_invoice_status)
            if self.shownExpired:
                userinfo = userinfo_for_invoice_status(PR_EXPIRED)
                return

            # unspecified amount. Platurum (BR-409): FAILED too — the same invoice pasted again after a failed attempt is
            # a new page in status Failed with an empty field: it asks for the amount, «Pay...» stays off
            if amount.isEmpty and status in [PR_UNPAID, PR_FAILED]:
                return

            if status in [PR_UNPAID, PR_FAILED]:
                can_pay, userinfo = self.check_can_pay_amount(amount)
                self.canPay = is_directly_payable and can_pay is True
                insufficient = (can_pay is False and is_directly_payable and not amount.isMax
                                and userinfo == _('Insufficient balance'))
                if can_pay is None:
                    userinfo_status = QEInvoice.UserinfoStatus.Warning
                elif can_pay is False:
                    userinfo_status = QEInvoice.UserinfoStatus.Error
                else:
                    userinfo_status = QEInvoice.UserinfoStatus.Info
            elif status == PR_PAID and self._paid_in_this_session:
                userinfo = _('Paid!')
            else:
                userinfo = userinfo_for_invoice_status(status)
                if status == PR_INFLIGHT:
                    userinfo = self._inflight_note() or userinfo
        finally:
            self.set_userinfo(userinfo if userinfo is not None else '', userinfo_status)
            self._set_insufficient(insufficient)

    def _inflight_note(self) -> Optional[str]:
        """Platurum (BR-476/BR-442, track pay-honest-end D3/D4 + check E7): the line of a Lightning invoice in flight
        that says more than «Payment in progress...»: the payment failed and parts of it are still on the way (with the
        reason), or the payment waits for parts on the way before it can send the rest; None otherwise"""
        if self.invoiceType != QEInvoice.Type.LightningInvoice or self._effectiveInvoice is None:
            return None
        wallet = self._wallet.wallet
        lnworker = wallet.lnworker
        if lnworker is None:
            return None
        payment_hash = bytes.fromhex(self._effectiveInvoice.rhash)
        reason = lnworker.held_payment_failure(payment_hash)
        if reason:
            # (review A F4) the sentence about the part on the way on a line of its own: a reason need not end with a
            # full stop (the core's 'Fee budget exceeded', a recipient's error), and no stop is guessed per language
            if reason == _payment_failure_text(_FAILED_REFUSED):  # (BR-802) this invoice takes no payment any more
                part = _('Part of the amount is still on the way.')
            else:
                part = _('Part of the amount is still on the way; this invoice can be paid again once it is released.')
            return _('Payment failed: ') + explain_payment_failure(wallet.network, reason) + '\n' + part
        return lnworker.payment_wait_note(payment_hash)

    def _must_wait_for_coins(self, amount: QEAmount) -> bool:
        """Platurum (BR-882, track one-coin plan v2 D5-D7): too little is free now, and it will be enough once the wallet has heard
        of its payment on its way; Max waits whatever is free: without the change coming back it would not be everything.
        (A Lightning invoice paid on-chain takes less than all there is, as check_can_pay_amount asks.)"""
        wallet = self._wallet.wallet
        if not wallet.is_payment_on_its_way():
            return False
        if amount.isMax:
            return True
        least = amount.satsInt + (1 if self.invoiceType == QEInvoice.Type.LightningInvoice else 0)
        return wallet.get_spendable_balance_sat() < least <= wallet.get_spendable_balance_once_heard_sat()

    def check_can_pay_amount(self, amount: QEAmount) -> Tuple[Optional[bool], Optional[str]]:
        # can_pay bool: None is warning, False is Error
        assert self.status in [PR_UNPAID, PR_FAILED]
        if self.invoiceType == QEInvoice.Type.LightningInvoice:
            if self.get_max_spendable_lightning() * 1000 >= amount.msatsInt:
                lnaddr = self._effectiveInvoice._lnaddr
                if lnaddr.amount and amount.msatsInt < lnaddr.amount * COIN * 1000:
                    return False, _('Cannot pay less than the amount specified in the invoice')
                else:
                    return True, None
            if count := self.count_connecting_channels():
                userinfo = _('Connecting to Lightning peers...') if count > 1 else _('Connecting to Lightning peer...')
                return None, userinfo
            elif self._payable_address() and self.get_max_spendable_onchain() > amount.satsInt:
                return True, None
            elif self._payable_address() and self._must_wait_for_coins(amount):
                self._waits_for_coins = True
                return None, held_text(self._wallet.wallet)
        elif self.invoiceType == QEInvoice.Type.OnchainInvoice:
            if self._must_wait_for_coins(amount):
                self._waits_for_coins = True
                return None, held_text(self._wallet.wallet)
            if (amount.isMax and self.get_max_spendable_onchain() > 0) or (self.get_max_spendable_onchain() >= amount.satsInt):
                return True, None

        return False, _('Insufficient balance')

    # --- Platurum (BR-164): the sheet «Not enough for this invoice» (plan explain-next v1 D3/D5, v2 D3', v3 D3'') ---
    @pyqtSlot()
    def recheck(self):
        """the sheet's re-check before each of its maps: the page's line and the sheet from one check"""
        self.update_status()

    @pyqtSlot()
    def recheckOnBalance(self):
        """the page's re-check on the wallet's balanceChanged: while it shows the refusal, for an on-chain invoice (no
        event of its own re-checks it on a new transaction), and — BR-287 (plan invoice-can-send v2 D4) — for a
        Lightning invoice it can pay (the routing fee setting lowers «Can send» without a channel event); a «Payment
        failed: ...» line stays (a failed invoice is not re-checked). Then the page's «Can send» is read anew.
        BR-822 (fix round 1): whatever its status is now, not only while unpaid: the invoice may just have been paid
        on-chain by another page of it, and no event of its own tells that — «Pay...» would stay on.
        BR-882, BR-885 (track one-coin plan v2, section 3): and while it waits for held coins, and when its status is not the
        one last told (a Lightning invoice whose address is paid from another page)."""
        if not self._wallet:
            return
        status = self.status
        new_status = self._effectiveInvoice is not None and status != self._told_status
        if self._amountOverride.isMax and self.invoiceType == QEInvoice.Type.OnchainInvoice:
            if self._max_for is not None and self._max_for is self._effectiveInvoice:
                self._max_again = True
            elif self._waits_for_coins:
                self.updateMaxAmount()
        if (self._insufficient or self._waits_for_coins or new_status
                or self.invoiceType == QEInvoice.Type.OnchainInvoice
                or (self.invoiceType == QEInvoice.Type.LightningInvoice and self.canPay
                    and status != PR_FAILED)):
            self.update_status()
        if new_status:
            self.statusChanged.emit()
        self.lightningCanSendChanged.emit()

    @pyqtSlot(result='QVariantMap')
    def explainPay(self):
        """What the sheet shows, decided by the SAME branches, in the same order and with the same comparisons as
        check_can_pay_amount (which it never calls nor changes): `code` 'ok' | 'short.ln' | 'short.both' | 'short.noln'
        | 'short.chain' | 'gone' (anything else: the sheet closes; `why` says which), with the figures it is drawn from.
        Amounts: A and D in msat (D = A - C for Lightning, at A's precision; A - S for on-chain), C (the snapshot's "Can
        send", the page's figure), L, S, H in sat; on-chain also Asat, Dsat (A, D in sat). `next`: under «Short by»."""
        try:
            return self._explain_pay()
        except Exception as e:
            self._logger.exception(f'explainPay: {type(e).__name__}')
            return dict(code='gone', why='error')

    def _explain_pay(self) -> dict:
        def gone(why):
            return dict(code='gone', why=why)
        if not self._effectiveInvoice or self.invoiceType not in (
                QEInvoice.Type.LightningInvoice, QEInvoice.Type.OnchainInvoice):
            return gone('type')
        amount = self.amountOverride if not self.amountOverride.isEmpty else self.amount
        status = self.status
        if amount.isEmpty and status == PR_UNPAID:
            return gone('empty')
        # Platurum (BR-450): a failed invoice past its expiry time is shown as expired — the sheet closes, as for the
        # status Expired (it never keeps the «short by» figures of an invoice that can no longer be paid)
        if status not in (PR_UNPAID, PR_FAILED) or self.shownExpired:
            return gone('status')
        wallet = self._wallet.wallet
        S = self.get_max_spendable_onchain()
        c, u, x = wallet.get_balance()
        H = c + x
        if self.invoiceType == QEInvoice.Type.OnchainInvoice:
            A_sat = amount.satsInt
            base = dict(kind='chain', A=A_sat * 1000, Asat=A_sat, aMsat=False, C=0, L=0, S=S, H=H, hasAddress=True,
                        connected=True, chainRow='', chainMore=False, lnMore='', next=[], why='')
            if self._must_wait_for_coins(amount):  # BR-882
                return gone('held')
            if (amount.isMax and S > 0) or S >= A_sat:
                return dict(base, code='ok', path='chain', lead='ok', D=0, Dsat=0)
            if amount.isMax:
                return gone('max')
            return dict(base, code='short.chain', path='', lead='chain', D=(A_sat - S) * 1000, Dsat=A_sat - S,
                        chainMore=H > A_sat)
        A_msat = amount.msatsInt
        A_sat = amount.satsInt
        a_msat = A_msat % 1000 != 0
        lnworker = wallet.lnworker
        network = wallet.network
        is_connected = getattr(network, 'is_connected', None)
        connected = bool(callable(is_connected) and is_connected())
        snap = self._wallet._money_snapshot() if lnworker else None
        C = int(snap.can_send.total) if snap else 0
        # BR-286 (plan invoice-can-send v2 D5, E1): an invoice that cannot be split — C is what ONE channel can send;
        # `one`: that figure is below the wallet's (the sheet then shows no figure of the wallet)
        one_part = self._one_part_only()
        if snap and one_part:
            C = snap.one_channel_msat // 1000
        one = bool(snap) and one_part and snap.one_channel_msat < int(snap.can_send.total * 1000)
        L = int(snap.lightning.total) if snap else 0
        # Platurum (BR-193, plan lnurl-success D10): the fallback address the page would pay to — none for an aes reply
        address = self._payable_address()
        withheld = bool(self.address) and not address
        base = dict(kind='ln', A=A_msat, aMsat=a_msat, C=C, L=L, S=S, H=H, hasAddress=bool(address),
                    connected=connected, chainRow='', chainMore=False, lnMore='', next=[], D=0, why='', path='',
                    one=one)
        if self.get_max_spendable_lightning() * 1000 >= A_msat:
            lnaddr = self._effectiveInvoice._lnaddr
            if lnaddr.amount and A_msat < lnaddr.amount * COIN * 1000:
                return gone('less')
            return dict(base, code='ok', path='ln', lead='ok')
        if self.count_connecting_channels():
            return gone('connecting')
        if address and S > A_sat:
            return dict(base, code='ok', path='chain', lead='ok')
        if address and self._must_wait_for_coins(amount):  # BR-882
            return gone('held')
        if not lnworker:
            if address:
                return dict(base, code='short.noln', kind='chain', lead='noln')
            return dict(base, code='short.ln', lead='none', D=A_msat)
        cs = snap.can_send
        m = dict(base, D=A_msat - C * 1000)
        if address:
            m.update(code='short.both', lead='both')
        else:
            # a withheld address (D10) is not «the invoice has no address»: that row is left out, «also less» stays
            m.update(code='short.ln',
                     chainRow='' if S == 0 and H == 0 else ('alsoless' if S * 1000 < A_msat
                                                            else '' if withheld else 'noaddr'))
            if not any(r.state == ChannelState.OPEN for r in cs.rows):
                lead = 'none'
            elif not connected and C == 0 and any(
                    r.state == ChannelState.OPEN and r.reason in ('offline', 'connecting') for r in cs.rows):
                lead = 'offline'
            elif C == 0:
                lead = 'ln0'
            else:
                lead = 'ln'
            m['lead'] = lead
            m['lnMore'] = 'more' if L * 1000 > A_msat else 'less' if L * 1000 < A_msat else ''
        m['next'] = self._pay_next(cs, A_msat=A_msat, a_msat=a_msat, C=C, connected=connected, one_part=one_part)
        return m

    def _pay_next(self, cs, *, A_msat: int, a_msat: bool, C: int, connected: bool, one_part: bool = False) -> list:
        """design 4.3, first match: rule 1 — the channels out only for the connection (as explain_next_step filters
        them) would raise the printed figure: «… up to N: at least the invoice» (N at A's precision, floored, so the
        words agree with the digits), or «… still less than the invoice» and then rule 2 or 3; rules 2-3 — the shared
        explain_next_limits, without the "Can send" window's precondition (design §13 p.3)"""
        out = []
        # BR-286 (plan v2 D5): rule 1's figure is a SUM over the channels (total_if_online) — not for an invoice that
        # cannot be split; rules 2-3 describe every counted row and stay
        offline = [r for r in cs.rows if r.reason in ('offline', 'connecting') and not r.frozen
                   and (r.gives_msat or 0) > 0 and r.channel_id in cs.online_only] if not one_part else []
        if offline:
            tio_msat = int(cs.total_if_online * 1000)
            N = tio_msat if a_msat else (tio_msat // 1000) * 1000
            if N > C * 1000:
                low = not (cs.total_if_online * 1000 >= A_msat)
                key = 'net' if not connected else 'offline' if len(offline) == 1 else 'offline.n'
                name = ''
                if key == 'offline':
                    lnworker = self._wallet.wallet.lnworker
                    chan = lnworker.channels.get(offline[0].channel_id)
                    name = (lnworker.lnpeermgr.get_node_alias(offline[0].node_id)
                            or (chan.short_id_for_GUI() if chan else offline[0].channel_id.hex()[:16]))
                out.append(dict(key=key + ('.low' if low else ''), name=name, n=len(offline), N=N))
                if not low:
                    return out
        counted, shown, _raised = _can_send_shown(cs)
        limits = explain_next_limits(counted, shown)
        if limits:
            out.append(limits)
        return out

    @pyqtSlot()
    def payLightningInvoice(self):
        if not self.canPay:
            raise Exception('can not pay invoice, canPay is false')

        if self.invoiceType != QEInvoice.Type.LightningInvoice:
            raise Exception('payLightningInvoice can only pay lightning invoices')

        amount_msat = None
        if self.amount.isEmpty:
            if self.amountOverride.isEmpty:
                raise Exception('can not pay 0 amount')
            amount_msat = self.amountOverride.msatsInt

        self._paid_in_this_session = True
        self._wallet.pay_lightning_invoice(self._effectiveInvoice, amount_msat)

    def get_max_spendable_onchain(self):
        return self._wallet.wallet.get_spendable_balance_sat()

    def get_max_spendable_lightning(self):
        # Platurum (BR-286, plan invoice-can-send v2 D2): an invoice that cannot be split is sent over ONE channel —
        # what one channel can send (the money snapshot), never above the wallet's live figure
        if not self._wallet.wallet.lnworker:
            return 0
        can_send = self._wallet.wallet.lnworker.num_sats_can_send()
        one = self._one_channel_msat()
        return can_send if one is None else min(can_send, Decimal(one) / 1000)

    def count_connecting_channels(self) -> int:
        """Return count of channels that would become usable as soon as they are reestablished until a timeout"""
        if not (lnworker := self._wallet.wallet.lnworker):
            return 0
        uptime = now() - lnworker.instantiation_timestamp
        if uptime > self.TIMEOUT_WAIT_FOR_CHANNEL_REESTABLISHMENT:
            return 0
        reestablishing_chans = [chan for chan in lnworker.channels.values()
                                    if chan.get_state() == ChannelState.OPEN
                                    and chan.peer_state <= PeerState.REESTABLISHING]
        return len(reestablishing_chans)

    @property
    def _updating_max(self) -> bool:
        """a Max estimate runs whose end is not taken yet"""
        return self._max_for is not None

    @pyqtSlot()
    def updateMaxAmount(self):
        # Platurum (BR-416): one estimate at a time for the invoice this object holds; one still running for an invoice
        # it no longer holds does not block it (that one's end is dropped, _on_max_estimated)
        if self._max_for is not None and self._max_for is self._effectiveInvoice:
            return

        assert self.invoiceType == QEInvoice.Type.OnchainInvoice

        # only single address invoice supported
        invoice = self._effectiveInvoice
        invoice_address = invoice.get_address()

        self._max_for = invoice

        # Platurum (BR-822, plan v2 D11): this object goes with its page, also while its estimate runs: the thread holds
        # the wallet and not this object, and its end goes through the relay of the events (BR-760), which drops it when
        # the object is gone — a signal of the object itself, emitted while Qt deletes it, would crash
        qewallet, delivery = self._wallet, self._delivery

        def calc_max(address):
            result = None
            # Platurum (BR-882, track one-coin plan v2 D7): no estimate on what is left while a payment is on its way
            waits = qewallet.wallet.is_payment_on_its_way()
            try:
                if waits:
                    return
                spk = address_to_script(address)
                outputs = [PartialTxOutput(scriptpubkey=spk, value='!')]
                make_tx = lambda fee_policy, *, confirmed_only=False: qewallet.wallet.make_unsigned_transaction(
                    coins=qewallet.wallet.get_spendable_coins(None),
                    outputs=outputs,
                    fee_policy=fee_policy,
                    is_sweep=False)
                # Platurum (BR-129): the field shows the recipient's output, not every output (the LN_UTXO_RESERVE
                # change and the 2FA billing output stay out of it)
                result = qewallet.determine_max(mktx=make_tx, amount_of=lambda tx: recipient_sat(tx, spk))
                waits = qewallet.wallet.is_payment_on_its_way()
            finally:
                # Platurum (BR-416): nothing of this object is written on this thread — the end goes to the Qt thread: the
                # invoice it was made for and its result: (sat or None, message), or None when the estimate raised
                if delivery is not None:
                    delivery.relay.deliver.emit(delivery, QEInvoice._on_max_estimated, (invoice, result, waits))

        threading.Thread(target=calc_max, args=(invoice_address,), daemon=True).start()

    def _on_max_estimated(self, invoice, result, waits=False):
        """Platurum (BR-416): the end of a Max estimate, on the Qt thread, where every other writer of the entered
        amount runs (the pages, the LNURL window, the parser's resets). It lands only on the invoice it was made for,
        and only while Max is still on: an identifier the parser took meanwhile (an LNURL request, its answer, another
        address, another saved invoice) replaced the invoice — the request's amount must stay the window's; one it
        refused leaves the old invoice in place but its reset (fromResolvedPaymentIdentifier) turned «max» off, as the
        LNURL window and on_lnurl_invoice do; and a switch turned off asks for no estimate.
        BR-882 (track one-coin plan v2 D7 + E15): `waits` — a payment was on its way: the switch stays, the page says why, and
        the estimate is made again when that payment has ended; also when the wallet's money changed while it ran, whatever
        became of it"""
        again = False
        if invoice is self._max_for:
            self._max_for = None
            again, self._max_again = self._max_again, False
        if invoice is not self._effectiveInvoice:
            self._logger.debug('Max estimate for a replaced invoice dropped')
            return
        if self._wallet is None:  # closed while the estimate ran: there is nothing to pay from, and nothing to ask
            return
        if (again or waits) and self._amountOverride.isMax:
            if waits and self._wallet.wallet.is_payment_on_its_way():
                self.update_status()
            else:
                self.updateMaxAmount()
            return
        if result is None or not self._amountOverride.isMax:
            return
        amount, message = result
        if amount is None:
            self._amountOverride.isMax = False
        else:
            self._amountOverride.satsInt = amount
        if message:
            self.maxAmountMessage.emit(message)


class QEInvoiceParser(QEInvoice):
    _logger = get_logger(__name__)

    validationSuccess = pyqtSignal()
    validationWarning = pyqtSignal([str, str], arguments=['code', 'message'])
    validationError = pyqtSignal([str, str], arguments=['code', 'message'])

    invoiceCreateError = pyqtSignal([str, str], arguments=['code', 'message'])

    lnurlRetrieved = pyqtSignal()
    lnurlError = pyqtSignal([str, str], arguments=['code', 'message'])
    # Platurum (BR-616, plan v2 Р2): an offer this wallet can pay — PaymentFlow opens its page (OfferPayPage)
    offerResolved = pyqtSignal([object], arguments=['pi'])
    # Platurum (BR-676, track lnurl-pay-page plan v2 D8): a resolved LNURL-pay request (a Lightning address, an LNURL) —
    # the Material 3 PaymentFlow opens its page (LnurlPayPage); emitted after lnurlRetrieved, which the classic GUI reads
    lnurlPayResolved = pyqtSignal([object], arguments=['pi'])

    busyChanged = pyqtSignal()
    # Platurum (BR-164, plan explain-next v3 E21): the end of an LNURL-pay finalize, sent from the asyncio thread to
    # this object's (Qt) thread — the whole PaymentIdentifier; Platurum (BR-392, plan lnurl-amount v2 D3): and the
    # amount (sat, a Python int) its request asked for, which the returned invoice is checked against
    _lnurlFinished = pyqtSignal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)

        self._pi = None  # type: Optional[PaymentIdentifier]
        self._lnurlData = None
        self._uri_label = ''  # BR-657 (check-2 E3): the BIP21 `label` of the recipient validated last
        self._busy = False
        self._lnurlFinished.connect(self._on_lnurl_finished)

        self.clear()

    @pyqtSlot(QObject)
    def takeFrom(self, parser: 'QEInvoiceParser') -> None:
        """Platurum (BR-822, track second-link plan v2 D1, D2): this object, made for one invoice page, takes the invoice the
        flow's shared parser has just validated; the parser keeps neither the invoice nor its key, so the next link changes
        nothing of this page. The key goes along for Lightning only (the payment hash): an on-chain invoice gets its key
        when it is saved — the one the parser may still hold is of an earlier Lightning invoice."""
        invoice = parser._effectiveInvoice
        self._key = parser._key if invoice is not None and invoice.is_lightning() else None
        self._uri_label = parser._uri_label
        parser._timer.stop()
        parser._effectiveInvoice = None
        parser._key = None
        parser.clear()
        self.set_effective_invoice(invoice)

    @pyqtSlot(object)
    def fromResolvedPaymentIdentifier(self, resolved_pi: PaymentIdentifier) -> None:
        self.clear()
        self.amountOverride = QEAmount()
        if resolved_pi:
            assert not resolved_pi.need_resolve()
            self.validateRecipient(resolved_pi)

    @pyqtProperty('QVariantMap', notify=lnurlRetrieved)
    def lnurlData(self):
        return self._lnurlData

    @pyqtProperty(bool, notify=lnurlRetrieved)
    def isLnurlPay(self):
        return self._lnurlData is not None

    @pyqtProperty(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    def _bip21_label(self) -> str:
        return self._uri_label

    @pyqtSlot()
    def clear(self):
        self.setInvoiceType(QEInvoice.Type.Invalid)
        self._lnurlData = None
        self._uri_label = ''  # BR-657 (check-2 E3)
        self.canSave = False
        self.canPay = False
        self.set_userinfo('')
        self._set_insufficient(False)   # BR-164
        self.invoiceChanged.emit()
        self.lightningCanSendChanged.emit()   # BR-286 (plan v2 D3, F7)

    def setValidOnchainInvoice(self, invoice: Invoice):
        self._logger.debug('setValidOnchainInvoice')
        if invoice.is_lightning():
            raise Exception('unexpected LN invoice')
        self.set_effective_invoice(invoice)

    def setValidLightningInvoice(self, invoice: Invoice):
        self._logger.debug('setValidLightningInvoice')
        if not invoice.is_lightning():
            raise Exception('unexpected Onchain invoice')
        self._key = invoice.get_id()
        self.set_effective_invoice(invoice)

    def setValidLNURLPayRequest(self):
        self._logger.debug('setValidLNURLPayRequest')
        self.setInvoiceType(QEInvoice.Type.LNURLPayRequest)
        self._effectiveInvoice = None
        self.invoiceChanged.emit()
        self.lightningCanSendChanged.emit()   # BR-286 (plan v2 D3, F7)

    def create_onchain_invoice(self, *, outputs, message, uri):
        return self._wallet.wallet.create_invoice(
            outputs=outputs,
            message=message,
            URI=uri,
        )

    def validateRecipient(self, pi: PaymentIdentifier):
        self._uri_label = ''  # BR-657 (check-2 E3): a new recipient — the label of the old URI is not its
        if not pi:
            self.setInvoiceType(QEInvoice.Type.Invalid)
            return

        self._pi = pi
        # Platurum (BR-616, plan v2 Р2): an offer the wallet cannot pay is refused with its sentence (read_bolt12_offer)
        if self._pi.type == PaymentIdentifierType.BOLT12_OFFER and not self._pi.is_valid() and self._pi.get_error():
            self.validationError.emit('offer', self._pi.get_error())
            return
        if not self._pi.is_valid() or self._pi.type not in [
            PaymentIdentifierType.BOLT12_OFFER,
            PaymentIdentifierType.SPK, PaymentIdentifierType.BIP21,
            PaymentIdentifierType.BOLT11,
            PaymentIdentifierType.LNADDR, PaymentIdentifierType.LNURLP,
            PaymentIdentifierType.EMAILLIKE, PaymentIdentifierType.DOMAINLIKE,
            PaymentIdentifierType.OPENALIAS,
        ]:
            self.validationError.emit('unknown', _('Unknown invoice'))
            return

        if self._pi.type == PaymentIdentifierType.SPK:
            txo = TxOutput(scriptpubkey=self._pi.spk, value=0)
            if not txo.address:
                self.validationError.emit('unknown', _('Unknown invoice'))
                return

        self._update_from_payment_identifier()

    def _update_from_payment_identifier(self):
        assert not self._pi.need_resolve(), "Should have been resolved by QEPIResolver"

        if self._pi.type in [
            PaymentIdentifierType.LNURLP,
            PaymentIdentifierType.LNADDR,
        ]:
            self.on_lnurl_pay(self._pi.lnurl_data)
            return

        if self._pi.type == PaymentIdentifierType.BOLT12_OFFER:
            self._resolve_offer()
            return

        if self._pi.is_available():
            if self._pi.type in [PaymentIdentifierType.SPK, PaymentIdentifierType.OPENALIAS]:
                outputs = [PartialTxOutput(scriptpubkey=self._pi.spk, value=0)]
                invoice = self.create_onchain_invoice(outputs=outputs, message=None, uri=None)
                self._logger.debug(repr(invoice))
                self.setValidOnchainInvoice(invoice)
                self.validationSuccess.emit()
                return
            elif self._pi.type == PaymentIdentifierType.BOLT11:
                lninvoice = self._pi.bolt11
                if not self._wallet.wallet.has_lightning() and not lninvoice.get_address():
                    self.validationError.emit('no_lightning',
                        _('Detected valid Lightning invoice, but Lightning not enabled for wallet and no fallback address found.'))
                    return
                if self._wallet.wallet.lnworker and not self._wallet.wallet.lnworker.channels and not lninvoice.get_address():
                    self.validationWarning.emit('no_channels',
                        _('Detected valid Lightning invoice, but there are no open channels'))
                self.setValidLightningInvoice(lninvoice)
                self.validationSuccess.emit()
            elif self._pi.type == PaymentIdentifierType.BIP21:
                if self._wallet.wallet.has_lightning() and self._wallet.wallet.lnworker.channels and self._pi.bolt11:
                    lninvoice = self._pi.bolt11
                    self.setValidLightningInvoice(lninvoice)
                    self.validationSuccess.emit()
                elif self._pi.bolt12_offer is not None and self._bip21_takes_offer():
                    self.offerResolved.emit(self._pi)
                else:
                    self._validateRecipient_bip21_onchain(self._pi.bip21)

    def _has_open_channel(self) -> bool:
        lnworker = self._wallet.wallet.lnworker
        return bool(lnworker) and any(chan.is_open() for chan in list(lnworker.channels.values()))

    def _resolve_offer(self) -> None:
        """Platurum (BR-616, plan v2 Р2 + check N6): an offer opens its page only in a wallet with Lightning and an OPEN
        channel; otherwise the refusal, before any message is sent (no offer to open a channel: BR-605)"""
        if not self._wallet.wallet.has_lightning():
            self.validationError.emit('no_lightning', _('This is a Lightning offer, but Lightning is not enabled in this '
                                                        'wallet.'))
            return
        if not self._has_open_channel():
            self.validationError.emit('no_channels', _('This is a Lightning offer, but this wallet has no open '
                                                       'Lightning channel.'))
            return
        self.offerResolved.emit(self._pi)

    def _bip21_takes_offer(self) -> bool:
        """Platurum (BR-616, plan v2 Р3 + check-2 E8): a BIP21 URI with an address and an offer pays the offer only with
        Lightning, an OPEN channel, and an amount that is unknown or within «Can send» (msat, the wallet's snapshot) —
        the known amount being the offer's (one item) or, for an offer without one, the URI's; else it pays on-chain
        (the offer's page has no on-chain way)"""
        if not self._wallet.wallet.has_lightning() or not self._has_open_channel():
            return False
        offer = self._pi.bolt12_offer
        uri_sat = self._pi.bip21.get('amount')
        known = offer.offer_amount if offer.offer_amount is not None else (uri_sat * 1000 if uri_sat else None)
        if known is None:
            return True
        return known <= self._wallet.lightning_can_send_msat()

    def _validateRecipient_bip21_onchain(self, bip21: Dict[str, Any]) -> None:
        if 'address' not in bip21:
            self._logger.debug('Neither LN invoice nor address in bip21 uri')
            self.validationError.emit('unknown', _('Unknown invoice'))
            return

        amount = bip21.get('amount', 0)
        outputs = [PartialTxOutput.from_address_and_value(bip21['address'], amount)]
        self._logger.debug(outputs)
        message = bip21.get('message', '')
        label = bip21.get('label')
        self._uri_label = label if isinstance(label, str) else ''  # BR-657: prefills the payment window's label field
        invoice = self.create_onchain_invoice(outputs=outputs, message=message, uri=bip21)
        self._logger.debug(repr(invoice))
        self.setValidOnchainInvoice(invoice)
        self.validationSuccess.emit()

    def on_lnurl_pay(self, lnurldata: LNURL6Data):
        assert isinstance(lnurldata, LNURL6Data)
        self._logger.debug('on_lnurl')
        self._logger.debug(f'{repr(lnurldata)}')

        self._lnurlData = {
            'domain': urlparse(lnurldata.callback_url).netloc,
            # Platurum (BR-585, plan lnurl-safety v2 D4): the host the «Provider» row shows — the callback's, without
            # userinfo or port, in ASCII (as QERequestDetails' for the withdrawal window); BR-797: when it is no host name,
            # the link's own
            'service_host': service_name(lnurldata.callback_url, self._pi.lnurl if self._pi is not None else None),
            'callback_url': lnurldata.callback_url,
            'min_sendable_sat': lnurldata.min_sendable_sat,
            'max_sendable_sat': lnurldata.max_sendable_sat,
            'metadata_plaintext': lnurldata.metadata_plaintext,
            'comment_allowed': lnurldata.comment_allowed,
        }
        self.setValidLNURLPayRequest()
        self.lnurlRetrieved.emit()
        self.lnurlPayResolved.emit(self._pi)

    @pyqtSlot()
    @pyqtSlot(str)
    def lnurlGetInvoice(self, comment=None):
        assert self._lnurlData
        assert self._pi.need_finalize()
        assert self.invoiceType == QEInvoice.Type.LNURLPayRequest
        self._logger.debug(f'{repr(self._lnurlData)}')

        amount = self.amountOverride.satsInt

        if self._lnurlData['comment_allowed'] == 0:
            comment = None

        def on_finished(pi):
            # called on the asyncio thread (PaymentIdentifier.finalize): the work goes to the Qt thread (E21), with the
            # amount THIS request asked for (BR-392 D3: the entered amount may be written again before the answer)
            self._lnurlFinished.emit(pi, amount)

        self._busy = True
        self.busyChanged.emit()

        # Platurum (BR-193): this GUI shows the service's successAction after paying (plan lnurl-success D2)
        self._pi.finalize(amount_sat=amount, comment=comment, on_finished=on_finished, can_show_success_action=True)

    @pyqtSlot(object, object)
    def _on_lnurl_finished(self, pi, asked_sat):
        """the former on_finished of lnurlGetInvoice, on the Qt thread (E21), same actions in the same order. An
        exception is logged and goes no further, as it did on the asyncio thread (re-check v3, E24): it never reaches
        sys.excepthook (the crash reporter). Platurum (BR-392, plan lnurl-amount v2 D3): the returned invoice is checked
        against `asked_sat`, the amount its request asked for — never against the entered amount read again here"""
        try:
            self._busy = False
            self.busyChanged.emit()

            if pi.is_error():
                if pi.state == PaymentIdentifierState.INVALID_AMOUNT:
                    self.lnurlError.emit('amount', pi.get_error())
                else:
                    self.lnurlError.emit('lnurl', pi.get_error())
            else:
                # Platurum (BR-193 + BR-194, plan lnurl-success D4/D4'): the record of this payment (typed address,
                # domains, the service's reply) is taken from THIS pi before on_lnurl_invoice replaces it by a new one,
                # and waits in the wallet until the invoice is saved by either door. No guard of its own: a failure here
                # ends the flow at the catch below, before any page or payment
                record = make_lnurl_pay_record(address=pi.emaillike, lnurl_url=pi.lnurl,
                                               callback_url=pi.lnurl_data.callback_url,
                                               action=pi.lnurl_success_action)
                self._wallet.wallet.set_lnurl_pending(pi.bolt11.get_id(), record)
                self.on_lnurl_invoice(asked_sat, pi.bolt11)
        except Exception as e:
            self._logger.exception(f'lnurl finished: {type(e).__name__}')

    def on_lnurl_invoice(self, orig_amount, invoice):
        self._logger.debug('on_lnurl_invoice')
        self._logger.debug(f'{repr(invoice)}')

        # assure no shenanigans with the bolt11 invoice we get back
        if orig_amount * 1000 != invoice.amount_msat:  # TODO msat precision can cause trouble here
            raise Exception('Unexpected amount in invoice, differs from lnurl-pay specified amount')

        self.amountOverride = QEAmount()
        self.validateRecipient(
            PaymentIdentifier(self._wallet.wallet, invoice.lightning_invoice)
        )

    @pyqtSlot(result=bool)
    def saveInvoice(self) -> bool:
        return self._save_invoice(None)

    @pyqtSlot(str, result=bool)
    def saveInvoiceWithLabel(self, label: str) -> bool:
        """Platurum (BR-673, track label-saved plan v2 D2): «Save» of the M3 InvoicePage — the invoice and the label its
        amount screen's field holds (kept for an on-chain invoice, wallet.save_invoice)"""
        return self._save_invoice(label if isinstance(label, str) else '')

    def _save_invoice(self, label: Optional[str]) -> bool:
        if not self._effectiveInvoice:
            return False
        if self.isSaved:
            return False

        try:
            if not self._effectiveInvoice.amount_msat and not self.amountOverride.isEmpty:
                if self.invoiceType == QEInvoice.Type.OnchainInvoice and self.amountOverride.isMax:
                    self._effectiveInvoice.set_amount_msat('!')
                else:
                    self._effectiveInvoice.set_amount_msat(self.amountOverride.satsInt * 1000)
        except InvoiceError as e:
            self.invoiceCreateError.emit('validation', str(e))
            return False

        self.canSave = False

        self._wallet.wallet.save_invoice(self._effectiveInvoice, label=label)
        self._key = self._effectiveInvoice.get_id()
        self._wallet.invoiceModel.addInvoice(self._key)
        self.invoiceSaved.emit(self._key)

        return True
