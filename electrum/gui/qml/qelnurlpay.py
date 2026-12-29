"""Platurum (BR-676, track lnurl-pay-page, plan v2 + edits E1-E4 of its check): the object behind ONE page that pays a
Lightning address or an LNURL-pay link (LnurlPayPage.qml), in the form of the offer page (qeofferpay.py, BR-616).

The page shows whom (the typed address, the service's host), the service's description, its amount (fixed, read-only) or
the field for one, and the comment the service allows. «Pay» asks for the authentication on this object (AuthMixin), then
starts an LnurlPayment: one press, in this order (plan v2 D3) — the invoice requested from the service through the public
PaymentIdentifier.finalize of a copy of the resolved identifier (every check of today runs there: the range, the server's
error, the invoice, its amount, the reply to show after paying), the amount checked again in msat, the gate on the
invoice's state in this wallet (D11), the record of the reply and the invoice saved, then LNWallet.pay_invoice.

The payment belongs to the session, never to the page (D2): the module's registry holds it from its start until its
release, one live session per recipient (D10), and its one outcome (D4) goes to the page while the page is there, else a
failure to the wallet's general dialog (QEWallet.paymentFailed) and a success to main.qml's «Payment succeeded» snackbar of
the core's own event. While a session's payment hashes are in the registry the general dialog of ITS wallet stays silent
for them (owns_failure, read by QEWallet.on_event_payment_failed; D5).
"""
import asyncio
import copy
import threading
import weakref
from typing import Optional, Callable, Dict, List, Tuple, Any, TYPE_CHECKING

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, QVariant

from electrum import util
from electrum.bitcoin import COIN, TOTAL_COIN_SUPPLY_LIMIT_IN_BTC
from electrum.i18n import _
from electrum.invoices import PR_PAID, PR_UNPAID, PR_FAILED, PR_EXPIRED
from electrum.lnurl import make_lnurl_pay_record, success_action_view, service_name, _no_lone_surrogates
from electrum.lnutil import PaymentFailure, SENT
from electrum.logging import get_logger
from electrum.offer_pay import paid_text, general_failure_text
from electrum.payment_identifier import PaymentIdentifier
from electrum.util import InvoiceError, get_asyncio_loop

from electrum.gui.common_qt.util import UndoneWhenGone

from .auth import AuthMixin, auth_protect
from .qepaymenthold import PaymentHold
from .qetypes import QEAmount

if TYPE_CHECKING:
    from electrum.invoices import Invoice
    from electrum.wallet import Abstract_Wallet
    from .qewallet import QEWallet


_logger = get_logger(__name__)

# (fix round 1, review A6) the service's numbers are integers of any size and sign, the page's properties are 'qint64'
# and 'int' (as qeofferpay.py's EXPIRY_SHOWN_MAX): what the page shows of them is held within these
SAT_SHOWN_MAX = TOTAL_COIN_SUPPLY_LIMIT_IN_BTC * COIN   # every sat there will be: nobody sends more
COMMENT_SHOWN_MAX = 2 ** 31 - 1   # an 'int' of QML; no comment is as long


def _shown_number(value: int, most: int) -> int:
    """a number of the service as the page shows it: never below 0, never above `most`"""
    return max(0, min(int(value), most))


def invoice_refused_text() -> str:
    """the service's invoice is not the one asked for, or this wallet cannot take it (the offer's words, the same msgid)"""
    return _("The recipient's invoice did not pass the checks, so nothing was paid.")


def expired_text() -> str:
    return _("This invoice has expired")


def recipient_key(wallet: 'Abstract_Wallet', pi: PaymentIdentifier) -> Tuple[int, str]:
    """the registry's key (D10): one wallet object, the first-step URL the identifier resolved (a Lightning address: its
    well-known URL; an LNURL: its decoded URL). The same for one carrier's text; a carrier written in another letter
    case is another key (check v2 E2)."""
    return id(wallet), pi.lnurl or ''


# --- the registry (D5, D10) --------------------------------------------------------------------------------------------

_lock = threading.RLock()
_sessions = {}  # type: Dict[Tuple[int, str], LnurlPayment]   # the sessions not released yet (held strongly: D2)
# (wallet, hash) of the sessions released in the current turn of the loop (D5); a wallet is compared by identity
_releasing = []  # type: List[Tuple[Abstract_Wallet, str]]
_listeners = []  # type: List[weakref.ref]   # told when a session starts or is released (any thread)


def owns_failure(wallet: 'Abstract_Wallet', key: str) -> bool:
    """True while `key` (a payment hash, hex) belongs to a session OF THIS WALLET OBJECT in the registry, or to one
    released in the current turn of the loop: its payment_failed is that session's one outcome, never the general
    dialog's (D5). Another object's session hears nothing of this wallet's events (_mine): it silences nothing here
    (review A2 — a renamed wallet is a new object, a session stuck on the old one stays in the registry)"""
    with _lock:
        return any(w is wallet and k == key for w, k in _releasing) or any(
            s.wallet is wallet and key in s.hashes for s in _sessions.values())


def live_session(wallet: 'Abstract_Wallet', pi: PaymentIdentifier) -> Optional['LnurlPayment']:
    with _lock:
        session = _sessions.get(recipient_key(wallet, pi))
        if session is not None and not session.is_live():
            session = None
        return session


def add_registry_listener(callback: Callable[[], None]) -> None:
    """`callback` (a bound method, held weakly) is called on any thread when a session starts or is released"""
    with _lock:
        _listeners.append(weakref.WeakMethod(callback))


def _notify_listeners() -> None:
    with _lock:
        alive = [(r, r()) for r in _listeners]
        _listeners[:] = [r for r, cb in alive if cb is not None]
        callbacks = [cb for r, cb in alive if cb is not None]
    for cb in callbacks:
        try:
            cb()
        except Exception as e:
            _logger.info(f'lnurl payment listener: {type(e).__name__}')


def _forget(released: List[Tuple['Abstract_Wallet', str]]) -> None:
    with _lock:
        for pair in released:   # (the very tuples _maybe_release added)
            _releasing[:] = [p for p in _releasing if p is not pair]


class LnurlPaymentHooks:
    """what a session tells its page; called on the asyncio thread (on_outcome also on the thread that found the run
    never scheduled). The defaults: no page."""

    def on_phase(self, phase: str) -> None:
        """'requesting' or 'paying'"""

    def on_saved(self) -> None:
        """the invoice was saved in the wallet (the list of invoices is read again)"""

    def on_changed(self) -> None:
        """the session's htlcs moved, or it was released: «Pay» is read again"""

    def on_outcome(self, paid: bool, text: str) -> None:
        """the one outcome of the press"""

    def explain(self, reason: str) -> str:
        return reason


class LnurlPayment:
    """one press of «Pay» on one LNURL-pay page"""

    def __init__(self, wallet: 'Abstract_Wallet', pi: PaymentIdentifier, *, amount_sat: int, comment: Optional[str],
                 hooks: LnurlPaymentHooks = None):
        self.wallet = wallet
        self.lnworker = wallet.lnworker
        self.pi = pi
        self.key = recipient_key(wallet, pi)
        self.amount_sat = amount_sat
        self.comment = comment or None
        self.hooks = hooks or LnurlPaymentHooks()
        self.on_returned = None  # type: Optional[Callable[[], None]]   # the payment hold's end
        self.hashes = []  # type: List[str]   # the invoice's payment hash, once it passed the gate (one per press)
        self.reasons = {}  # type: Dict[str, str]   # payment hash -> the reason of its payment_failed
        self.result = None  # type: Optional[Tuple[str, Any]]
        self.returned = False
        self.outcome = None  # type: Optional[Tuple[bool, str]]
        self.released = False
        self._loop = None  # type: Optional[asyncio.AbstractEventLoop]
        # the core's events; the names keep the callbacks alive while the registry holds the session (util holds them
        # weakly: N3)
        self._cb_succeeded = self._on_payment_succeeded
        self._cb_failed = self._on_payment_failed
        self._cb_htlc = self._on_htlc

    # -- start, one per press --
    def try_start(self) -> bool:
        """put this session in the registry unless a live one holds this recipient (atomic): True when it may run"""
        with _lock:
            old = _sessions.get(self.key)
            if old is not None and old is not self and old.is_live():
                return False
            _sessions[self.key] = self
            util.register_callback(self._cb_succeeded, ['payment_succeeded'])
            util.register_callback(self._cb_failed, ['payment_failed'])
            util.register_callback(self._cb_htlc, ['htlc_fulfilled', 'htlc_failed'])
        _notify_listeners()
        return True

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        result = None
        try:
            self.hooks.on_phase('requesting')
            invoice, refusal = await self._request()
            if refusal is not None:
                result = ('refused', refusal)
            else:
                # Platurum (BR-696, track pay-label plan v2 Р2, Р5): the comment sent is the payment's label; the
                # service's description, which the page shows, is kept for the payment's own page
                success, log = await self.lnworker.pay_invoice(
                    invoice, message=self.comment,
                    service_text=_no_lone_surrogates(self.pi.lnurl_data.metadata_plaintext or ''))
                result = ('ok', bool(success))
        except BaseException as e:
            result = ('exc', e)
            if not isinstance(e, Exception):
                raise  # a cancellation (the wallet stops) goes on; the press still ends below
            if not isinstance(e, (PaymentFailure, InvoiceError)):
                _logger.info(f'lnurl payment: the press ended with {type(e).__name__}')
        finally:
            self._finish(result if result is not None else ('exc', None))

    async def _request(self) -> Tuple[Optional['Invoice'], Optional[str]]:
        """steps 3 to 6 of D3: (the invoice to pay, None) or (None, the sentence of the refusal)"""
        loop = self._loop
        answered = loop.create_future()

        def on_finished(pi):
            # (N11) on the loop thread; a session cancelled meanwhile finds its future done
            loop.call_soon_threadsafe(lambda: answered.done() or answered.set_result(pi))
        pi = copy.copy(self.pi)  # this press's copy: the resolved identifier stays to be finalized again (D7)
        pi.finalize(amount_sat=self.amount_sat, comment=self.comment, on_finished=on_finished,
                    can_show_success_action=True)
        pi = await answered
        if pi.is_error():
            return None, pi.get_error() or general_failure_text()
        invoice = pi.bolt11
        # the amount in msat, the rule of QEInvoiceParser.on_lnurl_invoice
        if invoice is None or self.amount_sat * 1000 != invoice.amount_msat:
            return None, invoice_refused_text()
        # D11, with no await from here to the hash noted below
        refusal = self._gate(invoice)
        if refusal is not None:
            return None, refusal
        key = invoice.get_id()
        record = make_lnurl_pay_record(address=pi.emaillike, lnurl_url=pi.lnurl,
                                       callback_url=pi.lnurl_data.callback_url, action=pi.lnurl_success_action)
        self.wallet.set_lnurl_pending(key, record)
        self.wallet.save_invoice(invoice)
        with _lock:
            self.hashes.append(key)
        try:
            self.hooks.on_saved()
        except Exception as e:
            _logger.info(f'lnurl payment: on_saved: {type(e).__name__}')
        self.hooks.on_phase('paying')
        return invoice, None

    def _gate(self, invoice: 'Invoice') -> Optional[str]:
        """D11: the invoice is one this wallet may pay now — unpaid or failed before, no htlc of it unresolved, its hash
        in no session of the registry"""
        key = invoice.get_id()
        status = self.wallet.get_invoice_status(invoice)
        if status == PR_EXPIRED:
            return expired_text()
        if status not in (PR_UNPAID, PR_FAILED):
            return invoice_refused_text()
        if self.lnworker.has_unresolved_sent_htlcs(bytes.fromhex(key)):
            return invoice_refused_text()
        with _lock:
            if any(key in s.hashes for s in _sessions.values()):
                return invoice_refused_text()
        return None

    def never_scheduled(self, e: BaseException) -> None:
        """the coroutine could not be scheduled: the press ends as a general failure, the registry is freed"""
        self._finish(('exc', e))

    def _finish(self, result: Tuple[str, Any]) -> None:
        with _lock:
            self.result = result
            self.returned = True
        try:
            if self.on_returned is not None:
                self.on_returned()
        except Exception as e:
            _logger.info(f'lnurl payment: on_returned: {type(e).__name__}')
        self._recheck()

    # -- the core's callbacks (on the loop thread) --
    def _mine(self, wallet, key: str) -> bool:
        with _lock:
            return wallet is self.wallet and key in self.hashes

    def _on_payment_succeeded(self, wallet, key: str) -> None:
        if self._mine(wallet, key):
            self._decide(True, paid_text())

    def _on_payment_failed(self, wallet, key: str, reason: str) -> None:
        if not self._mine(wallet, key):
            return
        with _lock:
            self.reasons[key] = reason
        self._recheck()

    def _on_htlc(self, payment_hash: bytes, *args) -> None:
        key = payment_hash.hex()
        with _lock:
            if key not in self.hashes:
                return
        try:
            self.hooks.on_changed()
        except Exception as e:
            _logger.info(f'lnurl payment: on_changed: {type(e).__name__}')
        # read again after the core's whole synchronous handling of this htlc (its status is set after the callback)
        asyncio.get_running_loop().call_soon(self._recheck)

    # -- the outcome (D4) --
    def _unresolved(self, key: str) -> bool:
        return self.lnworker.has_unresolved_sent_htlcs(bytes.fromhex(key))

    def is_live(self) -> bool:
        """the press has not returned, or an htlc of its invoice is unresolved"""
        with _lock:
            if not self.returned:
                return True
            hashes = list(self.hashes)
        return any(self._unresolved(k) for k in hashes)

    def _failure_text(self, result: Tuple[str, Any], reason: Optional[str]) -> str:
        kind, value = result
        if kind == 'refused':
            return value
        if kind == 'ok':
            return self.hooks.explain(reason) if reason else general_failure_text()
        if isinstance(value, PaymentFailure) and str(value):
            return self.hooks.explain(str(value))
        if isinstance(value, InvoiceError) and str(value):
            return str(value)
        return general_failure_text()

    def _recheck(self) -> None:
        with _lock:
            if not self.returned:
                return
            hashes = list(self.hashes)
            last = hashes[-1] if hashes else None
            result = self.result
            reason = self.reasons.get(last) if last else None
        # (a hash is noted only after the gate of D11: PR_PAID here is this press's payment)
        if any(self.lnworker.get_payment_status(bytes.fromhex(k), direction=SENT) == PR_PAID for k in hashes):
            self._decide(True, paid_text())
        elif last is None or not self._unresolved(last):
            if result == ('ok', True):
                self._decide(True, paid_text())
            else:
                self._decide(False, self._failure_text(result, reason))
        self._maybe_release()

    def _decide(self, paid: bool, text: str) -> None:
        with _lock:
            if self.outcome is not None:
                return
            self.outcome = (paid, text)
        try:
            self.hooks.on_outcome(paid, text)
        except Exception as e:
            _logger.info(f'lnurl payment: on_outcome: {type(e).__name__}')
        self._maybe_release()

    def _maybe_release(self) -> None:
        with _lock:
            if self.released or self.outcome is None or self.is_live():
                return
            self.released = True
            if _sessions.get(self.key) is self:
                del _sessions[self.key]
            released = [(self.wallet, key) for key in self.hashes]
            # D5: a payment_failed handled in this same turn (its other listeners run inline after this one) is still
            # this session's
            _releasing.extend(released)
            for cb in (self._cb_succeeded, self._cb_failed, self._cb_htlc):
                util.unregister_callback(cb)
        if released:
            # (check v2 E3) a release with hashes runs on the loop thread (run's end, an event, the htlc re-read); the
            # release of a run never scheduled has none and takes no loop
            self._loop.call_soon(_forget, released)
        try:
            self.hooks.on_changed()
        except Exception as e:
            _logger.info(f'lnurl payment: on_changed: {type(e).__name__}')
        _notify_listeners()


# --- the page's side ---------------------------------------------------------------------------------------------------

class _Link(LnurlPaymentHooks):
    """the session's side of one page (any thread). `view` is a weak reference to the QELnurlPay; `gone` is set on the
    Qt thread when the page leaves; the hub reads both on the Qt thread."""

    def __init__(self, view: 'QELnurlPay', qewallet: 'QEWallet'):
        self.view = weakref.ref(view)
        self.qewallet = qewallet
        self.gone = False

    def on_phase(self, phase: str) -> None:
        _hub().phase.emit(self, phase)

    def on_saved(self) -> None:
        _hub().saved.emit(self)

    def on_changed(self) -> None:
        _hub().changed.emit()

    def on_outcome(self, paid: bool, text: str) -> None:
        _hub().outcome.emit(self, paid, text)

    def explain(self, reason: str) -> str:
        from .qenetwork import explain_payment_failure
        try:
            return explain_payment_failure(self.qewallet.wallet.network, reason)
        except Exception:
            return reason


class _Hub(QObject):
    """lives on the Qt thread, a module global without a parent (it outlives every page); its signals, emitted from any
    thread, are delivered there"""
    _logger = get_logger(__name__)

    phase = pyqtSignal(object, str)
    saved = pyqtSignal(object)
    outcome = pyqtSignal(object, bool, str)
    changed = pyqtSignal()   # a session moved, started or was released: every page reads «Pay» again

    def __init__(self):
        super().__init__()
        self.phase.connect(self._on_phase)
        self.saved.connect(self._on_saved)
        self.outcome.connect(self._on_outcome)
        add_registry_listener(self._registry_changed)

    def _registry_changed(self) -> None:
        self.changed.emit()

    @staticmethod
    def _view(link: _Link) -> Optional['QELnurlPay']:
        view = link.view()
        return None if view is None or link.gone else view

    def _on_phase(self, link, phase):
        if view := self._view(link):
            try:
                view._set_state(phase)
            except RuntimeError:
                link.gone = True

    def _on_saved(self, link):
        try:
            link.qewallet.invoiceModel.initModel()   # as QEWallet.pay_lightning_invoice
        except RuntimeError:
            self._logger.info('lnurl payment: the wallet is gone, its invoice list is not read again')

    def _on_outcome(self, link, paid, text):
        view = self._view(link)
        if view is not None:
            try:
                view._show_outcome(paid, text)
                return
            except RuntimeError:  # the page's object was deleted before it said it left
                link.gone = True
        if paid:
            return  # the page is gone: main.qml's «Payment succeeded» snackbar of the core's event tells it
        try:
            link.qewallet.paymentFailed.emit('', text)  # the page is gone: the general error dialog
        except RuntimeError:
            self._logger.info('lnurl payment: the wallet is gone, its outcome is not shown')


_the_hub = None  # type: Optional[_Hub]


def _hub() -> _Hub:
    assert _the_hub is not None
    return _the_hub


class QELnurlPay(AuthMixin, QObject, UndoneWhenGone):
    _logger = get_logger(__name__)

    # the states (the property `state`)
    EDIT = 'edit'              # the person fills the page; «Pay» when canPay
    AUTH = 'auth'              # «Pay» tapped: the authentication is asked
    REQUESTING = 'requesting'  # the invoice is requested from the service
    PAYING = 'paying'          # the invoice is being paid (also while its parts settle)
    DONE = 'done'              # the outcome is shown (`paid`, `outcomeText`)

    changed = pyqtSignal()
    stateChanged = pyqtSignal()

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
        self._data = None
        self._entered = QEAmount()
        self._no_amount = False
        self._comment = ''
        self._state = self.EDIT
        self._paid = False
        self._outcome = ''
        self._link = None  # type: Optional[_Link]
        self._session = None  # type: Optional[LnurlPayment]   # the last press's (paysKey, successAction)
        self._left = False  # the page left the stack (leave): nothing starts on it any more
        self._fixed = QEAmount()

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
        self._data = pi.lnurl_data if pi is not None else None
        if self._data is not None:
            shown = _shown_number(self._data.min_sendable_sat, SAT_SHOWN_MAX)
            self._fixed = QEAmount(amount_sat=shown, amount_msat=shown * 1000)
        self.piChanged.emit()
        self._refresh()

    # QVariant, as QEOfferPay.amount: a QEAmount-typed property refuses the QEAmount Python made (Config.unitsToSats)
    @pyqtProperty(QVariant, notify=changed)
    def amount(self):
        return self._entered

    @amount.setter
    def amount(self, amount):
        """the entered amount (M3AmountField.textAsSats; the page skips a null one, BR-392/BR-592)"""
        assert amount is None or isinstance(amount, QEAmount), f'unexpected type for amount: {type(amount)}'
        self._entered.copyFrom(amount if amount is not None else QEAmount())  # the same object (QML holds it)
        self._refresh()

    @pyqtProperty(bool, notify=changed)
    def amountIsNoAmount(self):
        return self._no_amount

    @amountIsNoAmount.setter
    def amountIsNoAmount(self, value):
        """the field's text is no amount («00015», BR-618/626): whatever amount it handed before, none now"""
        self._no_amount = bool(value)
        self._refresh()

    @pyqtProperty(str, notify=changed)
    def comment(self):
        return self._comment

    @comment.setter
    def comment(self, text):
        self._comment = text or ''
        self._refresh()

    # --- what the service says ---
    @pyqtProperty(bool, notify=piChanged)
    def valid(self):
        return self._data is not None

    @pyqtProperty(str, notify=piChanged)
    def recipient(self):
        """the typed Lightning address; '' for an LNURL"""
        return (self._pi.emaillike or '') if self._pi is not None and self._data is not None else ''

    @pyqtProperty(str, notify=piChanged)
    def provider(self):
        """the callback's host in ASCII, without userinfo or port (BR-585, as QEInvoiceParser's 'service_host'); BR-797: when
        it is no host name, the link's own"""
        return service_name(self._data.callback_url, self._pi.lnurl) if self._data is not None else ''

    @pyqtProperty(str, notify=piChanged)
    def description(self):
        return (self._data.metadata_plaintext or '') if self._data is not None else ''

    @pyqtProperty('qint64', notify=piChanged)
    def minSat(self):
        return _shown_number(self._data.min_sendable_sat, SAT_SHOWN_MAX) if self._data is not None else 0

    @pyqtProperty('qint64', notify=piChanged)
    def maxSat(self):
        return _shown_number(self._data.max_sendable_sat, SAT_SHOWN_MAX) if self._data is not None else 0

    @pyqtProperty(bool, notify=piChanged)
    def hasFixedAmount(self):
        return self._data is not None and self._data.min_sendable_sat == self._data.max_sendable_sat

    @pyqtProperty(QEAmount, notify=piChanged)
    def fixedAmount(self):
        return self._fixed

    @pyqtProperty(int, notify=piChanged)
    def commentAllowed(self):
        """the characters of a comment the service takes, 0 when it takes none (a negative limit: none)"""
        return _shown_number(self._data.comment_allowed or 0, COMMENT_SHOWN_MAX) if self._data is not None else 0

    # --- computed in Python ---
    def _asked_sat(self) -> Optional[int]:
        """the amount the press asks for, in whole sat (the service is asked in sat, as lnurlGetInvoice): the service's
        fixed amount, else the entered one; None when there is none"""
        if self._data is None:
            return None
        if self.hasFixedAmount:
            return self._data.min_sendable_sat
        if self._no_amount or self._entered.isEmpty or self._entered.isMax:
            return None
        return self._entered.satsInt

    def _amount_ok(self) -> bool:
        """BR-626: never 0 sat — the lower bound is at least 1 sat (lnurl.py floors minSendable to whole sats)"""
        asked = self._asked_sat()
        return (asked is not None and asked >= max(1, self._data.min_sendable_sat)
                and asked <= self._data.max_sendable_sat)

    def _sent_comment(self) -> str:
        """D13: the comment as the press sends it — and as it is counted and checked"""
        return self._comment.strip()

    def _can_send_msat(self) -> int:
        return self._wallet.lightning_can_send_msat() if self._wallet is not None else 0

    def _lightning(self) -> bool:
        return self._wallet is not None and self._wallet.isLightning

    @pyqtProperty(bool, notify=changed)
    def amountValid(self):
        return self._data is not None and self._amount_ok()

    @pyqtProperty(int, notify=changed)
    def commentLength(self):
        return len(self._sent_comment())

    @pyqtProperty(bool, notify=changed)
    def commentValid(self):
        return len(self._sent_comment()) <= self.commentAllowed

    @pyqtProperty(bool, notify=changed)
    def overCanSend(self):
        asked = self._asked_sat()
        return self._lightning() and asked is not None and asked * 1000 > self._can_send_msat()

    @pyqtProperty(str, notify=changed)
    def noLightningText(self):
        """N6: the line of a wallet without Lightning ('' with it)"""
        return '' if self._wallet is None or self._lightning() else _('Lightning is not available for this wallet.')

    @pyqtProperty(bool, notify=changed)
    def busyElsewhere(self):
        """a payment to this recipient started elsewhere (another page) is still going on (D10)"""
        if self._data is None or self._wallet is None:
            return False
        session = live_session(self._wallet.wallet, self._pi)
        return session is not None and (self._link is None or session.hooks is not self._link)

    @pyqtProperty(bool, notify=changed)
    def canPay(self):
        if self._data is None or not self._lightning():
            return False
        if self._state not in (self.EDIT, self.DONE) or self._paid:
            return False
        if not self._amount_ok() or not self.commentValid:
            return False
        if self._asked_sat() * 1000 > self._can_send_msat():
            return False
        return live_session(self._wallet.wallet, self._pi) is None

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

    @pyqtProperty('QVariantMap', notify=stateChanged)
    def successAction(self):
        """the service's reply to show after paying (lnurl.success_action_view, the rule of QEInvoice.successAction):
        {} unless this page's press paid"""
        try:
            session = self._session
            if not self._paid or session is None or not session.hashes or self._wallet is None:
                return {}
            key = session.hashes[-1]
            record = self._wallet.wallet.get_lnurl_record(key)
            if not record:
                return {}
            lnworker = self._wallet.wallet.lnworker
            preimage = lnworker.get_preimage(bytes.fromhex(key)) if lnworker else None
            return success_action_view(record, preimage)
        except Exception as e:
            self._logger.error(f'successAction: {type(e).__name__}')
            return {}

    def _set_state(self, state: str) -> None:
        if self._state != state:
            self._state = state
            self.stateChanged.emit()
        self.changed.emit()

    def _show_outcome(self, paid: bool, text: str) -> None:
        self._paid = paid
        self._outcome = text
        self._set_state(self.DONE)
        self.stateChanged.emit()   # (paid and outcomeText changed with it)

    def _refresh(self) -> None:
        self.changed.emit()

    @pyqtSlot()
    def pay(self):
        """«Pay»: the authentication, then the press (_pay_authed)"""
        if self._left or not self.canPay:
            return
        self._outcome = ''
        self._set_state(self.AUTH)
        try:
            self._pay_authed()
        except Exception as e:
            self._logger.info(f'lnurl payment: authentication not asked: {type(e).__name__}')
            self._set_state(self.EDIT)

    def _auth_rejected(self) -> None:
        if self._state == self.AUTH:
            self._set_state(self.EDIT)

    @auth_protect(method='payment_auth', message=_('Pay lightning invoice?'), reject='_auth_rejected')
    def _pay_authed(self) -> None:
        """after the authentication: one LnurlPayment for this press, unless a live one holds the recipient (then nothing
        starts and no payment hold is noted); under the payment hold until the press returns"""
        if self._state != self.AUTH:
            return
        if self._left:
            # (BR-682) the page left meanwhile, its exit animation still running: as one that is gone, nothing starts
            self._set_state(self.EDIT)
            return
        if not self._can_press():
            # (review A1) what «Pay» required is gone — «Can send» fell while the authentication was open (a peer went
            # offline): nothing starts, the page says why and offers «Pay» again when it can
            self._set_state(self.EDIT)
            return
        link = _Link(self, self._wallet)
        session = LnurlPayment(self._wallet.wallet, self._pi, amount_sat=self._asked_sat(),
                               comment=self._sent_comment() or None, hooks=link)
        if not session.try_start():
            self._set_state(self.EDIT)  # another page started a payment to this recipient meanwhile
            return
        self._link = link
        self._session = session
        self._links.append(link)
        hold, token = None, None
        try:
            hold = PaymentHold.instance()
            if hold is not None:
                token = hold.note_payment(self._wallet.wallet)
        except Exception as e:
            self._logger.warning(f'payment hold: {type(e).__name__}: {e}')

        def payment_done():
            try:
                if token is not None:
                    hold.payment_done(token)
            except Exception as e:
                self._logger.warning(f'payment hold: {type(e).__name__}: {e}')
        session.on_returned = payment_done
        self._set_state(self.REQUESTING)
        try:
            asyncio.run_coroutine_threadsafe(session.run(), get_asyncio_loop())
        except BaseException as e:
            self._logger.info(f'lnurl payment: not scheduled: {type(e).__name__}')
            session.never_scheduled(e)  # the press ends with its outcome; the registry and the hold are freed

    def _can_press(self) -> bool:
        """what «Pay» required, read again after the authentication (the state is AUTH then)"""
        if self._data is None or not self._lightning() or not self._amount_ok() or not self.commentValid:
            return False
        return self._asked_sat() * 1000 <= self._can_send_msat()

    @pyqtSlot(str, result=bool)
    def paysKey(self, key: str) -> bool:
        """is `key` (a payment hash, hex) the invoice of this page's last press? (BR-656: the snackbar of that payment is
        not shown while this page is on top)"""
        session = self._session
        return session is not None and key in tuple(session.hashes)

    @pyqtSlot()
    def leave(self):
        """the page leaves: its payment goes on, its outcome goes to the general dialog. Called when the page's way out
        begins and again when it ends (LnurlPayPage): the later calls change nothing"""
        self._left = True
        link = self._link
        if link is not None:
            link.gone = True
