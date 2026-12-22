"""Platurum (BR-616, plan v2 Р4-Р8): paying a BOLT12 offer from the phone's offer window — the part without Qt.

The window (gui/qml/qeofferpay.py) and the regtest stand (contrib/platurum/regtest-bolt12) drive the same OfferPayment:
the amount to request (`total_msat`), one call of LNWallet.pay_bolt12_offer per press, the question about a direct
connection (asked once per press), and ONE outcome. This module imports nothing from Qt.

The outcome is decided on the asyncio thread under the registry lock (plan check E1): "paid" on `payment_succeeded` of any
payment hash of the call; else, once the call has returned, when the LAST hash it attempted has no unresolved htlc — read
at the return, on that hash's `payment_failed`, and after any `htlc_*` of it (a `loop.call_soon` re-read, which runs
after the core's whole synchronous handling of that htlc: `htlc_failed`/`htlc_fulfilled` call their callback first and
set the status after it, in the same call). This closure rests on every caller of LNWallet.htlc_failed/htlc_fulfilled
being on the asyncio thread (plan check-2 N8); falsified by a call of them from another thread.
"""
import asyncio
import dataclasses
import threading
import weakref
from typing import Optional, Callable, Dict, Tuple, List, Any, TYPE_CHECKING

from . import util
from .bolt12 import BOLT12Offer, forbidden_bolt1_char
from .crypto import sha256
from .i18n import _
from .invoices import PR_PAID
from .lnutil import RecipientUnavailable, SENT
from .logging import get_logger
from .onion_message import Bolt12RequestError, RequestFailure

if TYPE_CHECKING:
    from .wallet import Abstract_Wallet
    from .invoices import Invoice


_logger = get_logger(__name__)

PAYER_NOTE_MAX = 64  # characters (plan v1 F4: an onion message has a size limit; shown with its counter)


# --- the amount (plan v2 Р4) -------------------------------------------------------------------------------------------

def quantity_allowed(offer: BOLT12Offer, quantity: int) -> bool:
    """1 without `offer_quantity_max`; else 1..max, 0 meaning no upper bound (BOLT12)"""
    if offer.offer_quantity_max is None:
        return quantity == 1
    return quantity >= 1 and (offer.offer_quantity_max == 0 or quantity <= offer.offer_quantity_max)


def total_msat(offer: BOLT12Offer, *, entered_msat: Optional[int], quantity: int) -> Optional[int]:
    """what is requested and paid, in msat: the price of one item (`offer_amount`, or the entered amount of an offer
    without one) times the quantity. None when it cannot be told (no amount entered, a quantity not allowed)."""
    if not quantity_allowed(offer, quantity):
        return None
    unit = offer.offer_amount if offer.offer_amount is not None else entered_msat
    if unit is None or unit <= 0:
        return None
    return unit * quantity


def payer_note_allowed(note: str) -> bool:
    """at most PAYER_NOTE_MAX characters, none that a reader must reject (Bolt #1, forbidden_bolt1_char)"""
    return len(note) <= PAYER_NOTE_MAX and forbidden_bolt1_char(note) is None


def offer_key(wallet: 'Abstract_Wallet', offer: BOLT12Offer) -> Tuple[int, bytes]:
    """the registry's key: one wallet object, one offer (its TLV, unknown records included)"""
    return id(wallet), sha256(offer.encode(as_bech32=False))


# --- the outcome (plan v2 Г) -------------------------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Outcome:
    paid: bool
    text: str


_REQUEST_FAILURE_TEXTS = {
    RequestFailure.NO_RELAY: lambda: _('None of your channel partners or connected nodes could pass the request on to '
                                       'the recipient.'),
    RequestFailure.UNREACHABLE: lambda: _('The request for an invoice could not be sent to the recipient.'),
    RequestFailure.NO_ANSWER: lambda: _('The recipient did not answer the request for an invoice. Try again later.'),
    RequestFailure.INVOICE_INVALID: lambda: _("The recipient's invoice did not pass the checks, so nothing was paid."),
    RequestFailure.RECIPIENT_ERROR: lambda: _('The recipient refused to issue an invoice.'),
    RequestFailure.OFFER_NOT_REQUESTABLE: lambda: _('This offer has expired.'),
}


def general_failure_text() -> str:
    return _('The payment could not be made.')


def declined_text() -> str:
    return _('You did not allow a direct connection to the recipient.')


def paid_text() -> str:
    """Platurum (BR-655, track pay-notice): the outcome of a paid offer, in the words the wallet uses for every paid
    Lightning payment — main.qml's «Payment succeeded» notice, under its translation key (an existing catalog entry): in
    Lightning paid means delivered (the preimage came back), never merely «sent»"""
    return _('Payment succeeded', context='main|')


def outcome_text(result: Tuple[str, Any], *, reason: Optional[str], declined: bool,
                 explain: Callable[[str], str]) -> str:
    """the failure sentence of a call that ended with `result` — ('ok', False) or ('exc', exception). `reason`: the
    reason of the last attempted invoice's `payment_failed`, if it came; `declined`: the person pressed Cancel on the
    question; `explain`: the GUI's explain_payment_failure (identity without a GUI)"""
    kind, value = result
    if kind == 'ok':
        return explain(reason) if reason else general_failure_text()
    if isinstance(value, RecipientUnavailable):
        return str(value)
    if isinstance(value, Bolt12RequestError):
        text = _REQUEST_FAILURE_TEXTS.get(value.kind, general_failure_text)()
        return text + ' ' + declined_text() if declined else text
    return general_failure_text()


# --- the registry ------------------------------------------------------------------------------------------------------

_lock = threading.RLock()
_sessions = {}  # type: Dict[Tuple[int, bytes], OfferPayment]   # the live sessions, by offer_key
# every payment hash an offer payment of this process attempted -> the wallet objects that attempted it (never cleared)
_offer_hashes = {}  # type: Dict[str, List[weakref.ref[Abstract_Wallet]]]
_listeners = []  # type: List[weakref.ref]   # told when a session starts or ends (any thread)


def owns_failure(wallet: 'Abstract_Wallet', key: str) -> bool:
    """True for the payment hash (hex) of an invoice an offer payment OF THIS WALLET OBJECT attempted: its
    `payment_failed` belongs to that payment's one outcome, never to the general failure dialog
    (QEWallet.on_event_payment_failed, plan v2 Р7), also after that outcome was told. Another object's payment hears
    nothing of this wallet's events (OfferPayment._mine): it silences nothing here (BR-684 — a renamed wallet is a new
    object, a session stuck on the old one stays in the registry)"""
    with _lock:
        return any(ref() is wallet for ref in _offer_hashes.get(key, ()))


def live_session(wallet: 'Abstract_Wallet', offer: BOLT12Offer) -> Optional['OfferPayment']:
    with _lock:
        session = _sessions.get(offer_key(wallet, offer))
        if session is not None and not session.is_live():
            session = None
        return session


def add_registry_listener(callback: Callable[[], None]) -> None:
    """`callback` (a bound method, held weakly) is called on any thread when a session starts or ends"""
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
            _logger.info(f'offer payment listener: {type(e).__name__}')


class OfferPaymentHooks:
    """what a session tells its window; called on the asyncio thread (on_outcome also on the thread that found the call
    never scheduled). The defaults: no window."""

    def on_phase(self, phase: str) -> None:
        """'requesting' or 'paying'"""

    async def ask_direct(self) -> Optional[bool]:
        """the question «Connect to the recipient directly?»: True (Connect), False (Cancel), None (no window to ask,
        or it went away). Cancelled when the invoice arrives first (LNWallet.request_bolt12_invoice)."""
        return None

    def on_changed(self) -> None:
        """the session's htlcs moved, or it was released: «Pay» is read again"""

    def on_outcome(self, outcome: Outcome) -> None:
        """the one outcome of the press"""

    def explain(self, reason: str) -> str:
        return reason


class OfferPayment:
    """one press of «Pay» on one offer"""

    def __init__(self, wallet: 'Abstract_Wallet', offer: BOLT12Offer, *, amount_msat: int, quantity: Optional[int],
                 payer_note: Optional[str], hooks: OfferPaymentHooks = None):
        self.wallet = wallet
        self.lnworker = wallet.lnworker
        self.offer = offer
        self.key = offer_key(wallet, offer)
        self.amount_msat = amount_msat
        self.quantity = quantity
        self.payer_note = payer_note or None
        self.hooks = hooks or OfferPaymentHooks()
        self.on_returned = None  # type: Optional[Callable[[], None]]   # the payment hold's end (QEWallet)
        self.hashes = []  # type: List[str]   # the invoices' payment hashes, in the order they were attempted
        self.reasons = {}  # type: Dict[str, str]   # payment hash -> the reason of its last payment_failed (N9)
        self.result = None  # type: Optional[Tuple[str, Any]]
        self.returned = False
        self.outcome = None  # type: Optional[Outcome]
        self.released = False
        self._consent = None  # type: Optional[bool]
        self._declined = False
        self._consent_lock = None  # type: Optional[asyncio.Lock]
        self._loop = None  # type: Optional[asyncio.AbstractEventLoop]
        # the core's events; the names keep the callbacks alive (the registry of util holds them weakly)
        self._cb_succeeded = self._on_payment_succeeded
        self._cb_failed = self._on_payment_failed
        self._cb_htlc = self._on_htlc

    # -- start, one per press --
    def try_start(self) -> bool:
        """put this session in the registry unless a live one holds this offer (atomic: two presses, two windows):
        True when it may run. The caller then schedules run() or calls never_scheduled()."""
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
        self._consent_lock = asyncio.Lock()
        result = None
        try:
            self.hooks.on_phase('requesting')
            success, log = await self.lnworker.pay_bolt12_offer(
                self.offer, amount_msat=self.amount_msat, payer_note=self.payer_note, quantity=self.quantity,
                direct_consent=self._direct_consent, on_invoice=self._on_invoice)
            result = ('ok', bool(success))
        except BaseException as e:
            result = ('exc', e)
            if not isinstance(e, Exception):
                raise  # a cancellation (the wallet stops) goes on; the press still ends below
            if not isinstance(e, (RecipientUnavailable, Bolt12RequestError)):
                _logger.info(f'offer payment: the call ended with {type(e).__name__}')
        finally:
            self._finish(result if result is not None else ('exc', None))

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
            _logger.info(f'offer payment: on_returned: {type(e).__name__}')
        self._recheck()

    # -- the core's callbacks --
    def _on_invoice(self, invoice: 'Invoice') -> None:
        key = invoice.payment_hash.hex()
        with _lock:
            self.hashes.append(key)
            if not owns_failure(self.wallet, key):
                _offer_hashes.setdefault(key, []).append(weakref.ref(self.wallet))
        self.hooks.on_phase('paying')

    async def _direct_consent(self, node_id: bytes, address) -> bool:
        """asked once per press; the answer holds for every target and for the second request (plan v2 Р8)"""
        async with self._consent_lock:
            if self._consent is not None:
                return self._consent
            try:
                answer = await self.hooks.ask_direct()
            except asyncio.CancelledError:
                self._consent = False  # withdrawn: the invoice came first — "no", but nobody declined (N2)
                raise
            self._consent = bool(answer)
            self._declined = answer is False
            return self._consent

    def _mine(self, wallet, key: str) -> bool:
        with _lock:
            return wallet is self.wallet and key in self.hashes

    def _on_payment_succeeded(self, wallet, key: str) -> None:
        if self._mine(wallet, key):
            self._decide(Outcome(paid=True, text=paid_text()))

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
            _logger.info(f'offer payment: on_changed: {type(e).__name__}')
        # read again after the core's whole synchronous handling of this htlc (its status is set after the callback)
        asyncio.get_running_loop().call_soon(self._recheck)

    # -- the outcome --
    def _unresolved(self, key: str) -> bool:
        return self.lnworker.has_unresolved_sent_htlcs(bytes.fromhex(key))

    def is_live(self) -> bool:
        """the call has not returned, or an htlc of any hash of it is unresolved (brief item 6, plan check-2 N10)"""
        with _lock:
            if not self.returned:
                return True
            hashes = list(self.hashes)
        return any(self._unresolved(k) for k in hashes)

    def _recheck(self) -> None:
        with _lock:
            if not self.returned:
                return
            hashes = list(self.hashes)
            last = hashes[-1] if hashes else None
            result = self.result
            reason = self.reasons.get(last) if last else None
        if any(self.lnworker.get_payment_status(bytes.fromhex(k), direction=SENT) == PR_PAID for k in hashes):
            self._decide(Outcome(paid=True, text=paid_text()))
        elif last is None or not self._unresolved(last):
            if result == ('ok', True):
                self._decide(Outcome(paid=True, text=paid_text()))
            else:
                self._decide(Outcome(paid=False, text=outcome_text(
                    result, reason=reason, declined=self._declined, explain=self.hooks.explain)))
        self._maybe_release()

    def _decide(self, outcome: Outcome) -> None:
        with _lock:
            if self.outcome is not None:
                return
            self.outcome = outcome
        try:
            self.hooks.on_outcome(outcome)
        except Exception as e:
            _logger.info(f'offer payment: on_outcome: {type(e).__name__}')
        self._maybe_release()

    def _maybe_release(self) -> None:
        with _lock:
            if self.released or self.outcome is None or self.is_live():
                return
            self.released = True
            if _sessions.get(self.key) is self:
                del _sessions[self.key]
            for cb in (self._cb_succeeded, self._cb_failed, self._cb_htlc):
                util.unregister_callback(cb)
            hashes = list(self.hashes)
        # Platurum (BR-696, track pay-label plan v2 Р4): the note sent with an invoice that was not paid (the first of two
        # as well) does not stay as a label
        try:
            self.wallet.drop_unmade_payment_notes_and_save(hashes)
        except Exception as e:
            _logger.info(f'offer payment: payment notes: {type(e).__name__}')
        try:
            self.hooks.on_changed()
        except Exception as e:
            _logger.info(f'offer payment: on_changed: {type(e).__name__}')
        _notify_listeners()
