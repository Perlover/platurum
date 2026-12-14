"""Platurum (BR-567, plan lnurl-auth v2 + check-2 E6, E7): the object behind ONE login window (LnurlAuthDialog.qml).

Its request and its wallet are fixed by load(), once (D6/E3): a second login link opens a second window with its own
object, and nothing can make this one sign for another site. The order (D4): the person's tap -> authentication (the
rule of every signing here, `payment_auth`) -> derive -> sign -> ONE request. «Log in» works only while the window has
been on top for a while (`armed`, set by the window: E6), and only in the state `ready`.
"""
import asyncio

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject

from electrum.lnurl_auth import (parse_login, can_log_in, sign_login, signed_url, request_login, LoginLinkError,
                                 LoginRefused, LoginAnswer, no_answer_text, unreadable_text, cannot_log_in_text,
                                 bad_link_text, nothing_sent_text, seed_mismatch_text)
from electrum.logging import get_logger
from electrum.util import get_asyncio_loop

from .auth import auth_protect, AuthMixin


class QELnurlAuth(AuthMixin, QObject):
    _logger = get_logger(__name__)

    # the states (the property `state`)
    NEW = 'new'                  # before load()
    READY = 'ready'              # the window asks; «Log in» works when armed
    AUTHORIZING = 'authorizing'  # tapped: authentication asked (the button is off from the tap: E2)
    SENDING = 'sending'          # signed, the one request under way
    DONE = 'done'                # the site said OK
    FAILED = 'failed'            # an answer other than OK, no answer, or nothing sent: `message` says which
    REFUSED = 'refused'          # this wallet or this link cannot log in: `message` says why (no password, no request)

    stateChanged = pyqtSignal()
    armedChanged = pyqtSignal()
    _answered = pyqtSignal(str, str)  # from the network thread: (LoginAnswer.*, text)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = self.NEW
        self._armed = False
        self._request = None
        self._wallet = None
        self._domain = ''
        self._action = 'login'
        self._message = ''
        self._answered.connect(self._on_answered)

    def _set_state(self, state: str, message: str = '') -> None:
        self._state = state
        self._message = message
        self.stateChanged.emit()

    @pyqtProperty(str, notify=stateChanged)
    def state(self) -> str:
        return self._state

    @pyqtProperty(str, notify=stateChanged)
    def domain(self) -> str:
        return self._domain

    @pyqtProperty(str, notify=stateChanged)
    def action(self) -> str:
        return self._action

    @pyqtProperty(str, notify=stateChanged)
    def message(self) -> str:
        return self._message

    @pyqtProperty(bool, notify=armedChanged)
    def armed(self) -> bool:
        return self._armed

    @pyqtSlot(bool)
    def setArmed(self, armed: bool) -> None:
        """the window: True once it has been on top for a while, False while it is not on top (E6)"""
        if armed != self._armed:
            self._armed = armed
            self.armedChanged.emit()

    @pyqtSlot(object, 'QVariant')
    def load(self, pi, wallet) -> None:
        """the login link (`pi`, a PaymentIdentifier of type LNURLAUTH) and the wallet (a QEWallet), once; later calls
        are ignored. A link or a wallet that cannot log in ends here, before any password or request."""
        if self._state != self.NEW:
            return
        self._wallet = wallet
        try:
            self._request = parse_login(getattr(pi, 'lnurl', None))
        except LoginLinkError as e:
            self._logger.info(f'login link refused: {e}')  # the reason only, never the link
            self._set_state(self.REFUSED, bad_link_text())
            return
        self._domain = self._request.domain
        self._action = self._request.action
        if wallet is None or not can_log_in(wallet.wallet):
            self._set_state(self.REFUSED, cannot_log_in_text())
            return
        self._set_state(self.READY)

    @pyqtSlot()
    def login(self) -> None:
        """the button's tap: nothing unless the window is ready and armed; then authentication, then _login_authed"""
        if self._state != self.READY or not self._armed:
            return
        self._set_state(self.AUTHORIZING)
        self._login_authed()

    @auth_protect(method='payment_auth', message='', reject='_auth_rejected')
    def _login_authed(self) -> None:
        # check-2 N14: FAILED with «nothing was sent» only from this `try`, which ends before the request is scheduled
        try:
            ks = self._wallet.wallet.keystore
            sig, key = sign_login(ks, self._wallet.password, self._request)
            url = signed_url(self._request, sig, key)
            del sig, key
        except LoginRefused:
            self._logger.info('login: the seed words do not match the keys')
            self._set_state(self.FAILED, seed_mismatch_text())
            return
        except Exception as e:
            self._logger.info(f'login: not sent ({type(e).__name__})')
            self._set_state(self.FAILED, nothing_sent_text(self._domain))
            return
        self._set_state(self.SENDING)
        try:
            future = asyncio.run_coroutine_threadsafe(request_login(url), get_asyncio_loop())
        except Exception as e:
            self._logger.info(f'login: not sent ({type(e).__name__})')
            self._set_state(self.FAILED, nothing_sent_text(self._domain))
            return
        future.add_done_callback(self._on_done)

    def _on_done(self, future) -> None:
        # the network thread; anything unexpected after the scheduling is «no answer» (N14)
        try:
            kind, text = future.result()
        except BaseException as e:
            self._logger.info(f'login: no answer ({type(e).__name__})')
            kind, text = LoginAnswer.NO_ANSWER, None
        try:
            self._answered.emit(kind, text or '')
        except RuntimeError:
            # the window (and this object) was closed while the request was under way: the answer has nowhere to go
            return

    @pyqtSlot(str, str)
    def _on_answered(self, kind: str, text: str) -> None:
        if kind == LoginAnswer.OK:
            self._set_state(self.DONE)
        elif kind == LoginAnswer.ERROR:
            self._set_state(self.FAILED, text)
        elif kind == LoginAnswer.UNREADABLE:
            self._set_state(self.FAILED, unreadable_text(self._domain))
        else:
            self._set_state(self.FAILED, no_answer_text(self._domain))

    def _auth_rejected(self) -> None:
        """authentication cancelled: nothing derived, nothing sent; the window asks again"""
        if self._state == self.AUTHORIZING:
            self._set_state(self.READY)
