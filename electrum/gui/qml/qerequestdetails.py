import asyncio
from enum import IntEnum
from functools import partial
from typing import Optional, Tuple
from urllib.parse import urlparse

from PyQt6 import sip
from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, QTimer, pyqtEnum, QVariant

from electrum.logging import get_logger
from electrum.invoices import (
    PR_UNPAID, PR_EXPIRED, PR_UNKNOWN, PR_PAID, PR_INFLIGHT, PR_FAILED, PR_ROUTING, PR_UNCONFIRMED, LN_EXPIRY_NEVER
)
from electrum.lnutil import MIN_JIT_CHANNEL_REQUEST_SAT, RECEIVED  # Platurum (BR-488, plan v2 D4)
from electrum.lnurl import LNURL3Data, request_lnurl_withdraw_callback, LNURLError, service_name
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierType, withdrawal_request_error
from electrum.i18n import _
from electrum.network import Network
from electrum.util import get_asyncio_loop

from electrum.gui.common_qt.util import QtEventListener, qt_event_listener

from .qewallet import QEWallet, note_request_for_payment_hold
from .qetypes import QEAmount
from .qepaymenthold import PaymentHold, wants_hold
from .util import status_update_timer_interval


def lnurl_withdraw_invoice(wallet, amount_sat: int, message: str, logger) -> Tuple[str, str]:
    """Platurum (BR-541, plan receive-parts-ui v1 D5): the request and the BOLT-11 invoice an LNURL-withdraw service is
    asked to pay — the lines of QERequestDetails.lnurlRequestWithdrawal moved here as they were, in the same order (the
    request, the payment hold, the payment info, the invoice), so that the regtest MPP stand runs this very code
    (contrib/platurum/regtest-mpp/rx.py, stand_lnurlw). The invoice is made as a request's (wallet.get_bolt11_invoice):
    lnworker.get_bolt11_invoice without `channels`, so an amount above X carries the route hints of the channels M counts
    (LNWallet._hint_channels_for_invoice, BR-290). Returns (request key, invoice)."""
    key = wallet.create_request(
        amount_sat=amount_sat,
        message=message,
        exp_delay=120,
        address=None,
    )
    req = wallet.get_request(key)
    # Platurum (BR-157): the request is paid by the service at once; it holds the wallet as any new request
    note_request_for_payment_hold(wallet, key, logger)
    info = wallet.lnworker.get_payment_info(req.payment_hash, direction=RECEIVED)
    _lnaddr, b11_invoice = wallet.lnworker.get_bolt11_invoice(
        payment_info=info,
        message=req.get_message(),
        fallback_address=None,
    )
    return key, b11_invoice


class QERequestDetails(QObject, QtEventListener):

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

    _logger = get_logger(__name__)

    detailsChanged = pyqtSignal()  # generic request properties changed signal
    statusChanged = pyqtSignal()
    needsLNURLUserInput = pyqtSignal()
    lnurlError = pyqtSignal(str, str)  # code, message
    busyChanged = pyqtSignal()
    # Platurum (BR-595, plan withdraw-wait v2 D5′, D8, D4′; check-2 E1′): the state of the withdrawal window attached by
    # its tap, and the window's own closing (the signals carry the window: PaymentFlow may have two windows open)
    withdrawChanged = pyqtSignal()
    withdrawPaid = pyqtSignal(QObject)  # the attached window's attempt was paid: that window closes itself
    withdrawDetached = pyqtSignal(QObject)  # an open window lost its attempt to a new link or window: it closes itself

    def __init__(self, parent=None):
        super().__init__(parent)

        self._wallet = None  # type: Optional[QEWallet]
        self._key = None
        self._req = None
        self._timer = None
        self._amount = None

        self._lnurlData = None  # type: Optional[LNURL3Data]
        self._lnurl_link = None  # type: Optional[str]  # the URL of the link that gave _lnurlData
        self._busy = False
        # Platurum (BR-595, plan withdraw-wait v2 D5′): the window attached by the last tap (None: none, or the classic
        # dialog, which names no window) and its attempt — one shared object for every window of PaymentFlow, so the
        # state is written only by the outcome of the attached window's attempt and reset when that window goes
        self._withdraw_window = None  # type: Optional[QObject]
        self._withdraw_wallet = None
        self._withdraw_key = None  # type: Optional[str]
        self._withdraw_state = ''  # '' | 'waiting' | 'error' | 'expired'
        self._withdraw_text = ''

        # Platurum (BR-134): the request page sets holdWhileShown while it is the shown page; the hold is asked while
        # the page shows an unpaid Lightning invoice (wants_hold), see qepaymenthold.py
        self._hold_while_shown = False
        self._holding_key = None  # the key this object asked the hold for, until it releases it
        # whether the page shows a Lightning invoice: decided when the details load (initRequest), as the page reads
        # bolt11 only then; never on a status update (review round 1, A1: what the channels can receive drops while a
        # payment's own parts are held, or while the peer is not connected, and bolt11 then reads empty)
        self._shows_lightning = False

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.updateStatusString)

        self.register_callbacks()
        self.undo_when_gone()

    def on_destroy(self):
        self.unregister_callbacks()
        self._release_hold()

    @qt_event_listener
    def on_event_request_status(self, wallet, key, status):
        if self._wallet and wallet == self._wallet.wallet and key == self._key:
            self._logger.debug('request status %d for key %s' % (status, key))
            self.statusChanged.emit()
            self._update_hold()
        # Platurum (BR-595, plan v2 D4′): the attached window's attempt paid closes that window, whatever it shows (an
        # error of the service before the payment included); the LNURL path never sets `_key`, hence outside the filter.
        # Review round 1 (B-F1): the window hears it while its attempt is still attached — it keeps what it shows through
        # its exit transition, «Receive» disabled — and only then the state is reset
        if (status == PR_PAID and self._withdraw_key is not None and key == self._withdraw_key
                and wallet is self._withdraw_wallet):
            window = self._withdraw_window
            if _window_open(window):
                self.withdrawPaid.emit(window)
            self._withdraw_detach(close_open=False)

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
            self.initRequest()

    keyChanged = pyqtSignal()
    @pyqtProperty(str, notify=keyChanged)
    def key(self):
        return self._key

    @key.setter
    def key(self, key):
        if self._key != key:
            self._key = key
            self._logger.debug(f'key={key}')
            self.keyChanged.emit()
            self.initRequest()

    holdWhileShownChanged = pyqtSignal()
    @pyqtProperty(bool, notify=holdWhileShownChanged)
    def holdWhileShown(self) -> bool:
        return self._hold_while_shown

    @holdWhileShown.setter
    def holdWhileShown(self, shown: bool):
        if self._hold_while_shown != bool(shown):
            self._hold_while_shown = bool(shown)
            self.holdWhileShownChanged.emit()
            self._update_hold()

    def _update_hold(self) -> None:
        """asks the hold, or releases it, as wants_hold says for this request now"""
        try:
            wants = (self._req is not None and self._wallet is not None
                     and wants_hold(self._hold_while_shown, self._shows_lightning, self.status))
            if wants and self._holding_key != self._key:
                self._release_hold()
                hold = PaymentHold.instance()
                if hold is not None:
                    hold.hold(self._wallet.wallet, self._key, self._req.get_expiration_date())
                    self._holding_key = self._key
            elif not wants:
                self._release_hold()
        except Exception as e:
            self._logger.warning(f'payment hold: {type(e).__name__}: {e}')

    def _release_hold(self) -> None:
        key, self._holding_key = self._holding_key, None
        hold = PaymentHold.instance()
        if key is not None and hold is not None:
            hold.release(key)

    def _reads_lightning(self) -> bool:
        """whether bolt11 reads a Lightning invoice now (what the page shows after detailsChanged)"""
        try:
            return bool(self.bolt11)
        except Exception as e:
            self._logger.warning(f'payment hold: {type(e).__name__}: {e}')
            return False

    @pyqtProperty(int, notify=statusChanged)
    def status(self):
        return self._wallet.wallet.get_invoice_status(self._req)

    @pyqtProperty(str, notify=statusChanged)
    def status_str(self):
        return self._req.get_status_str(self.status) if self._req else ''

    @pyqtProperty(bool, notify=detailsChanged)
    def isLightning(self):
        return self._req.is_lightning() if self._req else False

    @pyqtProperty(str, notify=detailsChanged)
    def address(self):
        addr = self._req.get_address() if self._req else ''
        return addr if addr else ''

    @pyqtProperty(str, notify=detailsChanged)
    def message(self):
        return self._req.get_message() if self._req else ''

    @pyqtProperty(QEAmount, notify=detailsChanged)
    def amount(self):
        return self._amount

    @pyqtProperty(int, notify=detailsChanged)
    def timestamp(self):
        return self._req.get_time()

    @pyqtProperty(int, notify=detailsChanged)
    def expiration(self):
        return self._req.get_expiration_date()

    @pyqtProperty(str, notify=statusChanged)
    def paidTxid(self):
        """only used when Request status is PR_PAID"""
        if not self._req:
            return ''
        is_paid, conf_needed, txids = self._wallet.wallet._is_onchain_invoice_paid(self._req)
        if len(txids) > 0:
            return txids[0]
        return ''

    @pyqtProperty(str, notify=detailsChanged)
    def bolt11(self):
        wallet = self._wallet.wallet
        if not wallet.lnworker:
            return ''
        amount_sat = self._req.get_amount_sat() or 0 if self._req else 0
        # Platurum (BR-290, plan receive-parts v1 D4): the channels take an amount up to M (in parts above X), as the
        # dialog's Lightning button promised
        can_receive = wallet.lnworker.can_receive_in_parts_sat()
        will_req_zeroconf = wallet.lnworker.receive_requires_jit_channel(amount_msat=amount_sat*1000)
        if self._req and ((can_receive > 0 and amount_sat <= can_receive)
                          or (will_req_zeroconf and amount_sat >= MIN_JIT_CHANNEL_REQUEST_SAT)):
            bolt11 = wallet.get_bolt11_invoice(self._req)
        else:
            return ''
        # encode lightning invoices as uppercase so QR encoding can use
        # alphanumeric mode; resulting in smaller QR codes
        bolt11 = bolt11.upper()
        return bolt11

    @pyqtProperty(str, notify=detailsChanged)
    def bip21(self):
        return self._req.get_bip21_URI() if self._req else ''

    @pyqtProperty('QVariantMap', notify=detailsChanged)
    def lnurlData(self) -> dict:
        if not self._lnurlData:
            return {}
        return {
            'domain': urlparse(self._lnurlData.callback_url).netloc,
            # Platurum (BR-566, plan pay-parse v1 D6 + N1): the host the withdrawal window's title names — of the
            # callback (the service that pays), without userinfo or port, in ASCII (BR-797: when it is no host name, the
            # link's own). Upstream #11384: neither the
            # callback URL nor k1 is in this map (QML never needed them; the callback below reads the object)
            'service_host': service_name(self._lnurlData.callback_url, self._lnurl_link),
            'min_withdrawable_sat': self._lnurlData.min_withdrawable_sat,
            'max_withdrawable_sat': self._lnurlData.max_withdrawable_sat,
            'default_description': self._lnurlData.default_description,
        }

    @pyqtProperty(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @pyqtProperty(QObject, notify=withdrawChanged)
    def withdrawWindow(self):
        return self._withdraw_window

    @pyqtProperty(str, notify=withdrawChanged)
    def withdrawState(self):
        return self._withdraw_state

    @pyqtProperty(str, notify=withdrawChanged)
    def withdrawText(self):
        return self._withdraw_text

    def initRequest(self):
        if self._wallet is None or self._key is None:
            return

        self._req = self._wallet.wallet.get_request(self._key)
        self._shows_lightning = False

        if self._req is None:
            self._logger.error(f'payment request key {self._key} unknown in wallet {self._wallet.name}')
            return

        self._amount = QEAmount(from_invoice=self._req)

        # BR-134 (A1): read with the details the page reads, just before it reads them
        self._shows_lightning = self._reads_lightning()
        self.detailsChanged.emit()
        self.statusChanged.emit()
        self.set_status_timer()
        self._update_hold()

    def set_status_timer(self):
        if self.status == PR_UNPAID:
            if self.expiration > 0 and self.expiration != LN_EXPIRY_NEVER:
                self._logger.debug(f'set_status_timer, expiration={self.expiration}')
                interval = status_update_timer_interval(self.expiration)
                if interval > 0:
                    self._logger.debug(f'setting status update timer to {interval}')
                    self._timer.setInterval(interval)  # msec
                    self._timer.start()

    @pyqtSlot()
    def updateStatusString(self):
        self.statusChanged.emit()
        self.set_status_timer()
        self._update_hold()

    @pyqtSlot(object)
    def fromResolvedPaymentIdentifier(self, resolved_pi: PaymentIdentifier) -> None:
        """
        Called when a payment identifier is resolved to a request (currently only LNURLW, but
        could also be used for other "voucher" type input like redeeming ecash tokens or
        some bolt12 thing).
        """
        if not self._wallet:
            return
        if resolved_pi.type == PaymentIdentifierType.LNURLW:
            # Platurum (BR-595, plan v2 D5′(b), check-2 E1′): a new link — the window still attached (its attempt in
            # flight) closes itself; its attempt goes on by the closed-window route
            self._withdraw_detach(close_open=True)
            lnurldata = resolved_pi.lnurl_data
            assert isinstance(lnurldata, LNURL3Data), "Expected LNURL3Data type"
            self._lnurlData = lnurldata
            self._lnurl_link = resolved_pi.lnurl
            self.needsLNURLUserInput.emit()
        else:
            raise NotImplementedError("Cannot request withdrawal for this payment identifier type")

    @pyqtSlot('qint64')   # Platurum (BR-289): not `int` (32 bits: 30 BTC arrived as -1 294 967 296)
    @pyqtSlot('qint64', QObject)
    def lnurlRequestWithdrawal(self, amount_sat: int, window: Optional[QObject] = None) -> None:
        """Platurum (BR-595, plan withdraw-wait v2 D1, D2, D5′, D6): the tap of «Receive». The order: the invoice
        (lnurl_withdraw_invoice, unchanged), the record of the attempt (qeapp.LnurlWithdrawals), the window's state
        (busy before this slot returns: the same frame), the request to the service scheduled on the asyncio loop —
        this slot never waits for it. `window`: the M3 dialog that shows the attempt; none (the classic dialog): every
        outcome goes the closed-window way, as before."""
        assert self._lnurlData
        if self._busy:
            return  # a second tap while the attached window's attempt waits does nothing
        if window is not None and sip.isdeleted(window):
            window = None
        # review round 1 (B-F1), round 2 (A-R1 = B-F6): a closing window — its attempt ended (paid, or a new link or
        # window took the attempts), or the person closed it («Close», back, a tap outside) — starts nothing in its exit
        # transition (its «Receive» is disabled then); this holds a call that does not go through the button too
        # (`opened` cannot tell: it is false in the enter transition as well; withdrawClosing is set from the close only)
        if window is not None and window.property('withdrawClosing') is True:
            return
        # upstream #11384: LNURL3Data's repr names neither the callback's path nor k1
        self._logger.debug(f'requesting lnurlw: {self._lnurlData!r}')

        try:
            key, b11_invoice = lnurl_withdraw_invoice(self._wallet.wallet, amount_sat,
                                                      self._lnurlData.default_description or '', self._logger)
        except Exception as e:
            self._logger.exception('')
            text = _("Failed to create payment request for withdrawal: {}").format(str(e))
            if _window_open(window):  # D6: nothing started; the window shows why
                self._withdraw_attach(window, None, None)
                self._withdraw_set('error', text, busy=False)
            else:
                self.lnurlError.emit('lnurl', text)
            return

        from .qeapp import LnurlWithdrawals  # (qeapp imports this module)
        record = LnurlWithdrawals.instance()
        service = service_name(self._lnurlData.callback_url, self._lnurl_link)
        error_text = partial(withdrawal_request_error, callback_url=self._lnurlData.callback_url, service=service)
        record.start(self._wallet.wallet, key, service, amount_sat, self)
        if window is not None:
            self._withdraw_attach(window, self._wallet.wallet, key)
            self._withdraw_set('waiting', '', busy=True)

        coro = request_lnurl_withdraw_callback(
            callback_url=self._lnurlData.callback_url,
            k1=self._lnurlData.k1,
            bolt_11=b11_invoice,
        )
        try:
            future = asyncio.run_coroutine_threadsafe(coro, get_asyncio_loop())
        except Exception as e:
            self._logger.warning(f'lnurlw: the request could not be scheduled: {type(e).__name__}: {e}')
            if asyncio.iscoroutine(coro):
                coro.close()
            record.fail_now(key, error_text(e))
            return
        record.watch(key, future, error_text)

    def withdrawOutcome(self, wallet, key: str, kind: str, text: str, late: bool, message: str = '') -> bool:
        """Platurum (BR-595, plan v2 D4): an outcome of the record (qeapp.LnurlWithdrawals) for an attempt this object
        started; True when it reached the person here. The attached window showing `key`: its line ('error': the text,
        the button free again; 'expired': «Expired», the amount held, no reset). Otherwise an error is said by
        lnurlError — 'lnurl_late' when it arrives after the tap (PaymentFlow then ends no link: D10), with `message`, the
        record's sentence naming the attempt's site (review round 1, B-F4: it may come long after, over another link)."""
        if (key == self._withdraw_key and wallet is self._withdraw_wallet
                and _window_open(self._withdraw_window)):
            if kind == 'error':
                self._withdraw_set('error', text, busy=False)
                return True
            if kind == 'expired':
                self._withdraw_set('expired', _('Expired'), busy=False)
                return True
        if kind == 'error':
            if late:
                self.lnurlError.emit('lnurl_late', message or text)
            else:
                self.lnurlError.emit('lnurl', text)
            return True
        return False

    def _withdraw_set(self, state: str, text: str, *, busy: bool) -> None:
        self._withdraw_state, self._withdraw_text = state, text
        self.withdrawChanged.emit()
        if self._busy != busy:
            self._busy = busy
            self.busyChanged.emit()

    def _withdraw_attach(self, window: QObject, wallet, key: Optional[str]) -> None:
        if window is not self._withdraw_window:
            self._withdraw_detach(close_open=True)  # D5′(c): another window takes the attempts from now on
            self._withdraw_window = window
            window.destroyed.connect(self._on_withdraw_window_destroyed)
        self._withdraw_wallet = wallet
        self._withdraw_key = key

    def _on_withdraw_window_destroyed(self) -> None:
        # check-2 N2: only the window attached now resets the state (_withdraw_detach disconnects the others). This object
        # may be gone before the window (the window's parent is the app). Platurum (BR-755): hence a method: PyQt holds its
        # object weakly and does not call it once the object is gone. A function that held the two would be garbage with
        # them: emptied by the collector, and called by the window all the same (qeapp._LogRun.on_window_gone)
        self._withdraw_detach(close_open=False)

    def _withdraw_detach(self, *, close_open: bool) -> None:
        window = self._withdraw_window
        if window is None:
            return
        # review round 1 (B-F1): an open window hears that it loses its attempt while the attempt is still attached — it
        # keeps what it shows through its exit transition, «Receive» disabled — and only then the state is reset
        if close_open and _window_open(window):
            self.withdrawDetached.emit(window)
            if self._withdraw_window is not window:
                return  # (detached meanwhile by a handler of the signal)
        self._withdraw_window = None
        self._withdraw_wallet = self._withdraw_key = None
        if not sip.isdeleted(window):
            try:
                window.destroyed.disconnect(self._on_withdraw_window_destroyed)
            except (TypeError, RuntimeError):
                pass
        self._withdraw_set('', '', busy=False)


def _window_open(window) -> bool:
    """Platurum (BR-595, plan v2 D2): the window shows its attempt — not deleted and `opened` (false from its close())"""
    if window is None:
        return False
    try:
        return not sip.isdeleted(window) and window.property('opened') is True
    except RuntimeError:
        return False
