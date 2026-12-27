"""Platurum (BR-616, plan v2 Р4-Р8): the object behind ONE offer payment page (OfferPayPage.qml).

The page shows what the offer says (issuer, description, the time it is valid until, its amount or the field for one, the
quantity when the offer has a maximum, a note to the recipient) and the total, computed here in msat
(electrum/offer_pay.py: total_msat). «Pay» goes to QEWallet.pay_bolt12_offer (authentication, the payment hold), which
starts an offer_pay.OfferPayment for this object. Everything the payment tells the page passes the hub (one object of the
Qt thread), which decides on the Qt thread whether the page is still there: when it is gone, a question is answered "no"
and a failure is shown by the wallet's general error dialog (QEWallet.paymentFailed), a success by the existing
«Payment succeeded» notice. The page may be left at any time; the payment goes on. While the page is on top it is the
one notice of its payment (BR-655/BR-656, track pay-notice): its outcome «Payment succeeded» in green, and the snackbar
of that payment is not shown (paysKey, read by NotificationPopup).
"""
import asyncio
import threading
import weakref
from typing import Optional, TYPE_CHECKING

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, QVariant

from electrum import offer_pay
from electrum.i18n import _
from electrum.logging import get_logger
from electrum.payment_identifier import PaymentIdentifier

from electrum.gui.common_qt.util import UndoneWhenGone

from .qetypes import QEAmount

if TYPE_CHECKING:
    from .qewallet import QEWallet


# Platurum (BR-616 fix round 1, review A4): BOLT12's tu64 fields (up to 2**64 - 1) reach QML as 'qint64'; a value past
# what the page can show is shown as its absence — the meaning the page gives 0 (no expiry; no upper bound)
EXPIRY_SHOWN_MAX = 253402300799    # 9999-12-31 23:59:59 UTC: the last time 'yyyy-MM-dd HH:mm' can write
QUANTITY_SHOWN_MAX = 999_999_999   # the quantity field takes nine digits: a larger maximum bounds nothing typed


class _Link(offer_pay.OfferPaymentHooks):
    """the session's side of one page (any thread). `view` is a weak reference to the QEOfferPay; `gone` is set on
    the Qt thread when the page leaves; the hub reads both on the Qt thread."""

    def __init__(self, view: 'QEOfferPay', qewallet: 'QEWallet'):
        self.view = weakref.ref(view)
        self.qewallet = qewallet
        self.gone = False
        self.lock = threading.Lock()
        self.question = None  # type: Optional[asyncio.Future]

    def on_phase(self, phase: str) -> None:
        _hub().phase.emit(self, phase)

    async def ask_direct(self) -> Optional[bool]:
        fut = asyncio.get_running_loop().create_future()
        with self.lock:
            if self.gone:
                return None
            self.question = fut
        _hub().ask.emit(self)
        try:
            return await fut
        except asyncio.CancelledError:
            _hub().withdraw.emit(self)  # the invoice came first: the question closes by itself
            raise
        finally:
            with self.lock:
                self.question = None

    def answer(self, value: Optional[bool]) -> None:
        with self.lock:
            fut = self.question
        if fut is not None:
            fut.get_loop().call_soon_threadsafe(lambda: fut.done() or fut.set_result(value))

    def on_changed(self) -> None:
        _hub().changed.emit()

    def on_outcome(self, outcome: offer_pay.Outcome) -> None:
        _hub().outcome.emit(self, outcome.paid, outcome.text)

    def explain(self, reason: str) -> str:
        from .qenetwork import explain_payment_failure
        try:
            return explain_payment_failure(self.qewallet.wallet.network, reason)
        except Exception:
            return reason


class _Hub(QObject):
    """lives on the Qt thread; its signals, emitted from any thread, are delivered there"""
    _logger = get_logger(__name__)

    phase = pyqtSignal(object, str)
    ask = pyqtSignal(object)
    withdraw = pyqtSignal(object)
    outcome = pyqtSignal(object, bool, str)
    changed = pyqtSignal()   # a session moved, started or ended: every page reads «Pay» again

    def __init__(self):
        super().__init__()
        self.phase.connect(self._on_phase)
        self.ask.connect(self._on_ask)
        self.withdraw.connect(self._on_withdraw)
        self.outcome.connect(self._on_outcome)
        offer_pay.add_registry_listener(self._registry_changed)

    def _registry_changed(self) -> None:
        self.changed.emit()

    @staticmethod
    def _view(link: _Link) -> Optional['QEOfferPay']:
        view = link.view()
        return None if view is None or link.gone else view

    def _on_phase(self, link, phase):
        if view := self._view(link):
            view._set_state(phase)

    def _on_ask(self, link):
        view = self._view(link)
        if view is None:
            link.answer(None)  # the page is gone: "no" (plan v2 Р8)
            return
        view._set_asking(True)

    def _on_withdraw(self, link):
        if view := self._view(link):
            view._set_asking(False)

    def _on_outcome(self, link, paid, text):
        view = self._view(link)
        if view is not None:
            try:
                view._show_outcome(paid, text)
                return
            except RuntimeError:  # the page's object was deleted before it said it left
                link.gone = True
        if paid:
            return  # the page is gone: main.qml's «Payment succeeded» snackbar tells it (BR-656: only while it is gone)
        try:
            link.qewallet.paymentFailed.emit('', text)  # the page is gone: the general error dialog
        except RuntimeError:
            self._logger.info('offer payment: the wallet is gone, its outcome is not shown')


_the_hub = None  # type: Optional[_Hub]


def _hub() -> _Hub:
    assert _the_hub is not None
    return _the_hub


class QEOfferPay(QObject, UndoneWhenGone):
    _logger = get_logger(__name__)

    # the states (the property `state`)
    EDIT = 'edit'              # the person fills the page; «Pay» when canPay
    AUTH = 'auth'              # «Pay» tapped: the authentication is asked
    REQUESTING = 'requesting'  # the invoice is requested from the recipient
    PAYING = 'paying'          # an invoice is being paid (also while its parts settle)
    DONE = 'done'              # the outcome is shown (`paid`, `outcomeText`)

    changed = pyqtSignal()
    stateChanged = pyqtSignal()
    askingChanged = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._links = []  # type: list[_Link]  # of every press; marked when this object goes
        self.undo_when_gone()
        global _the_hub
        if _the_hub is None:
            _the_hub = _Hub()
        _the_hub.changed.connect(self._refresh)
        self._wallet = None  # type: Optional[QEWallet]
        self._pi = None  # type: Optional[PaymentIdentifier]
        self._offer = None
        self._entered = QEAmount()
        self._no_amount = False
        self._quantity_text = '1'
        self._note = ''
        self._state = self.EDIT
        self._asking = False
        self._paid = False
        self._outcome = ''
        self._link = None  # type: Optional[_Link]
        self._session = None  # type: Optional[offer_pay.OfferPayment]   # the last press's (BR-656: paysKey)
        self._left = False  # the page left the stack (leave): nothing starts on it any more
        self._fixed = QEAmount()
        self._total = QEAmount()

    def on_destroy(self):
        for link in self._links:
            link.gone = True

    # --- input ---
    walletChanged = pyqtSignal()
    @pyqtProperty(QObject, notify=walletChanged)
    def wallet(self):
        return self._wallet

    @wallet.setter
    def wallet(self, wallet):
        if self._wallet is wallet:
            return
        if self._wallet is not None:
            try:
                self._wallet.balanceChanged.disconnect(self._refresh)
            except (TypeError, RuntimeError):
                pass
        self._wallet = wallet
        if wallet is not None:
            wallet.balanceChanged.connect(self._refresh)
        self.walletChanged.emit()
        self._refresh()

    piChanged = pyqtSignal()
    @pyqtProperty(object, notify=piChanged)
    def pi(self):
        return self._pi

    @pi.setter
    def pi(self, pi):
        self._pi = pi
        self._offer = pi.bolt12_offer if pi is not None else None
        if self._offer is not None and self._offer.offer_amount is not None:
            self._fixed = QEAmount(amount_msat=self._offer.offer_amount,
                                   amount_sat=self._offer.offer_amount // 1000)
        self.piChanged.emit()
        self._refresh()

    # QVariant, as every amount QML writes into the app's objects (QEInvoice.amountOverride, QEChannelOpener.amount):
    # a QEAmount-typed property refuses the QEAmount Python made (Config.unitsToSats) — "Cannot assign QObject* to
    # QPyQmlObject…*" (fix round 1: the amount typed for an offer without one never reached this object)
    @pyqtProperty(QVariant, notify=changed)
    def amount(self):
        return self._entered

    @amount.setter
    def amount(self, amount):
        """the entered amount of an offer without one (M3AmountField.textAsSats, read in msat)"""
        assert amount is None or isinstance(amount, QEAmount), f'unexpected type for amount: {type(amount)}'
        self._entered.copyFrom(amount if amount is not None else QEAmount())  # the same object (QML holds it)
        self._refresh()

    @pyqtProperty(bool, notify=changed)
    def amountIsNoAmount(self):
        return self._no_amount

    @amountIsNoAmount.setter
    def amountIsNoAmount(self, value):
        self._no_amount = bool(value)
        self._refresh()

    @pyqtProperty(str, notify=changed)
    def quantityText(self):
        return self._quantity_text

    @quantityText.setter
    def quantityText(self, text):
        self._quantity_text = text or ''
        self._refresh()

    @pyqtProperty(str, notify=changed)
    def note(self):
        return self._note

    @note.setter
    def note(self, text):
        self._note = text or ''
        self._refresh()

    # --- what the offer says ---
    @pyqtProperty(bool, notify=piChanged)
    def valid(self):
        return self._offer is not None

    @pyqtProperty(str, notify=piChanged)
    def issuer(self):
        return (self._offer.offer_issuer or '') if self._offer else ''

    @pyqtProperty(str, notify=piChanged)
    def description(self):
        return (self._offer.offer_description or '') if self._offer else ''

    @pyqtProperty('qint64', notify=piChanged)
    def expiry(self):
        """the time the offer is valid until (seconds since the epoch), 0 when it has none or one past
        EXPIRY_SHOWN_MAX (review A4)"""
        expiry = (self._offer.offer_absolute_expiry or 0) if self._offer else 0
        return expiry if expiry <= EXPIRY_SHOWN_MAX else 0

    @pyqtProperty(bool, notify=piChanged)
    def hasFixedAmount(self):
        return self._offer is not None and self._offer.offer_amount is not None

    @pyqtProperty(QEAmount, notify=piChanged)
    def fixedAmount(self):
        return self._fixed

    @pyqtProperty('qint64', notify=piChanged)
    def uriAmountSat(self):
        """the amount of the BIP21 URI that carried an offer without one (it fills the field), 0 when none"""
        if self._pi is None or self.hasFixedAmount or not self._pi.bip21:
            return 0
        return int(self._pi.bip21.get('amount') or 0)

    @pyqtProperty(bool, notify=piChanged)
    def quantityShown(self):
        return self._offer is not None and self._offer.offer_quantity_max is not None

    @pyqtProperty('qint64', notify=piChanged)
    def quantityMax(self):
        """the offer's maximum quantity as the page shows it; 0: no upper bound — also for a maximum past
        QUANTITY_SHOWN_MAX (review A4; the offer's own maximum still rules the quantity: _quantity)"""
        most = (self._offer.offer_quantity_max or 0) if self.quantityShown else 0
        return most if most <= QUANTITY_SHOWN_MAX else 0

    @pyqtProperty(int, constant=True)
    def noteMax(self):
        return offer_pay.PAYER_NOTE_MAX

    # --- computed in Python (plan v2 Р4) ---
    def _quantity(self) -> Optional[int]:
        text = self._quantity_text.strip()
        if not self.quantityShown:
            return 1
        if not text.isdigit() or not text.isascii():
            return None
        q = int(text)
        return q if offer_pay.quantity_allowed(self._offer, q) else None

    def _entered_msat(self) -> Optional[int]:
        if self._no_amount or self._entered.isEmpty or self._entered.isMax:
            return None
        return self._entered.msatsInt

    def _total_msat(self) -> Optional[int]:
        if self._offer is None or (q := self._quantity()) is None:
            return None
        return offer_pay.total_msat(self._offer, entered_msat=self._entered_msat(), quantity=q)

    def _sent_note(self) -> str:
        """the note as the press sends it — and as it is checked (review A5: one rule for both)"""
        return self._note.strip()

    def _can_send_msat(self) -> int:
        """«Can send» in msat from the wallet's snapshot, as QEInvoice._lightning_can_send_msat (plan check E3)"""
        return self._wallet.lightning_can_send_msat() if self._wallet is not None else 0

    @pyqtProperty(bool, notify=changed)
    def quantityValid(self):
        return self._quantity() is not None

    @pyqtProperty(bool, notify=changed)
    def noteValid(self):
        return offer_pay.payer_note_allowed(self._sent_note())

    @pyqtProperty(int, notify=changed)
    def noteLength(self):
        """the characters of the note that is sent (its counter on the page)"""
        return len(self._sent_note())

    @pyqtProperty(bool, notify=changed)
    def totalKnown(self):
        return self._total_msat() is not None

    @pyqtProperty(str, constant=True)
    def enterAmountText(self):
        """BR-680: why «Pay» is off while no amount is typed for an offer without one (the msgid is QEInvoice's)"""
        return _('Enter the amount you want to send')

    @pyqtProperty(str, notify=changed)
    def noLightningText(self):
        """BR-680 (review round 1, A-F2): why «Pay» is off for a wallet without Lightning — another wallet loaded under the
        page ('' with Lightning or without a wallet); the msgid and the rule are QELnurlPay.noLightningText's"""
        return '' if self._wallet is None or self._wallet.isLightning else _('Lightning is not available for this wallet.')

    @pyqtProperty(QEAmount, notify=changed)
    def total(self):
        total = self._total_msat() or 0
        # the same object every time (QML holds it); its value follows
        self._total.msatsInt = total
        self._total.satsInt = total // 1000
        return self._total

    @pyqtProperty(bool, notify=changed)
    def overCanSend(self):
        total = self._total_msat()
        return total is not None and total > self._can_send_msat()

    @pyqtProperty(bool, notify=changed)
    def busyElsewhere(self):
        """a payment of this offer started elsewhere (another page) is still going on"""
        if self._offer is None or self._wallet is None:
            return False
        session = offer_pay.live_session(self._wallet.wallet, self._offer)
        return session is not None and (self._link is None or session.hooks is not self._link)

    @pyqtProperty(bool, notify=changed)
    def canPay(self):
        if self._offer is None or self._wallet is None or not self._wallet.isLightning:
            return False
        if self._state not in (self.EDIT, self.DONE) or self._paid:
            return False
        total = self._total_msat()
        if total is None or total > self._can_send_msat() or not offer_pay.payer_note_allowed(self._sent_note()):
            return False
        return offer_pay.live_session(self._wallet.wallet, self._offer) is None

    # --- the payment ---
    @pyqtProperty(str, notify=stateChanged)
    def state(self):
        return self._state

    @pyqtProperty(bool, notify=stateChanged)
    def paid(self):
        return self._paid

    @pyqtProperty(str, notify=stateChanged)
    def outcomeText(self):
        return self._outcome

    @pyqtProperty(bool, notify=askingChanged)
    def asking(self):
        """the question about a direct connection is open"""
        return self._asking

    def _set_state(self, state: str) -> None:
        if self._state != state:
            self._state = state
            self.stateChanged.emit()
        self.changed.emit()

    def _set_asking(self, value: bool) -> None:
        if self._asking != value:
            self._asking = value
            self.askingChanged.emit()

    def _show_outcome(self, paid: bool, text: str) -> None:
        self._set_asking(False)
        self._paid = paid
        self._outcome = text
        self._set_state(self.DONE)

    def _refresh(self) -> None:
        self.changed.emit()

    @pyqtSlot()
    def pay(self):
        """«Pay»: the wallet asks for authentication, then starts the payment (QEWallet.pay_bolt12_offer)"""
        if self._left or not self.canPay:
            return
        self._outcome = ''
        self._set_state(self.AUTH)
        if not self._wallet.request_offer_payment(self):
            self._set_state(self.EDIT)

    @pyqtSlot(str, result=bool)
    def paysKey(self, key: str) -> bool:
        """Platurum (BR-656, track pay-notice): is `key` (a payment hash, hex) an invoice of this page's last press? The
        session lists the hashes it attempted (OfferPayment.hashes, appended before an invoice is paid)"""
        session = self._session
        return session is not None and key in tuple(session.hashes)

    def make_session(self) -> Optional[offer_pay.OfferPayment]:
        """after the authentication (QEWallet): the session of this press, or None when the page no longer allows it
        (BR-682: a page that left meanwhile, its exit animation still running, is as one that is gone: nothing starts)"""
        if self._state != self.AUTH:
            return None
        if self._left:
            self._set_state(self.EDIT)
            return None
        total = self._total_msat()
        if total is None:
            self._set_state(self.EDIT)
            return None
        self._link = link = _Link(self, self._wallet)
        self._links.append(link)
        self._session = offer_pay.OfferPayment(
            self._wallet.wallet, self._offer, amount_msat=total,
            quantity=self._quantity() if self.quantityShown else None,
            payer_note=self._sent_note() or None, hooks=self._link)
        self._set_state(self.REQUESTING)  # the press is on its way: AUTH means that nothing has started («Cancel»)
        return self._session

    def auth_rejected(self) -> None:
        self._set_state(self.EDIT)

    def refused_live(self) -> None:
        """another page started a payment of this offer during the authentication"""
        self._link = None
        self._session = None
        self._set_state(self.EDIT)

    @pyqtSlot(bool)
    def answerConsent(self, connect: bool):
        """the person's answer to «Connect to the recipient directly?»: True Connect, False Cancel"""
        self._set_asking(False)
        if self._link is not None:
            self._link.answer(bool(connect))

    @pyqtSlot()
    def leave(self):
        """the page leaves: a question is closed and answered "no", the outcome goes to the general dialog.
        Called when the page's way out begins and again when it ends (OfferPayPage): the later calls change nothing"""
        self._left = True
        self._set_asking(False)  # review A3: the page closes its question (a dialog of the app, not of the page)
        link = self._link
        if link is None:
            return
        with link.lock:
            link.gone = True
        link.answer(None)
