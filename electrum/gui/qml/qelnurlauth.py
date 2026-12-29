"""Platurum (BR-567, plan lnurl-auth v2 + check-2 E6, E7): the object behind ONE login window (LnurlAuthDialog.qml).

Its request and its wallet are fixed by load(), once (D6/E3): a second login link opens a second window with its own
object, and nothing can make this one sign for another site. The order (D4): the person's tap -> authentication (the
rule of every signing here, `payment_auth`) -> derive -> sign -> ONE request. «Log in» works only while the window has
been on top for a while (`armed`, set by the window: E6), and only in the state `ready`.
BR-599 (plan bip39-auth v2 D6): a wallet restored from BIP39 words before 1.3.0 (no login node) is `refused` with
`canEnable`; enable(words, passphrase) — the words dialog's tap — checks the words against the account key, stores the
node and makes the window `ready`; the login then goes as above (the password at the tap of «Log in», not here).
"""
import asyncio

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject

from electrum.lnurl_auth import (parse_login, can_log_in, sign_login, signed_url, request_login, LoginLinkError,
                                 LoginRefused, LoginAnswer, no_answer_text, unreadable_text, cannot_log_in_text,
                                 bad_link_text, nothing_sent_text, seed_mismatch_text, can_enable_login, enable_login,
                                 LoginWordsMismatch, words_message, no_login_key_text, words_mismatch_text,
                                 not_saved_text)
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
        self._can_enable = False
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

    @pyqtProperty(bool, notify=stateChanged)
    def canEnable(self) -> bool:
        """BR-599 D6: refused only because the wallet keeps no login node yet: the BIP39 words can turn logging in on"""
        return self._can_enable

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
        if wallet is not None and not can_log_in(wallet.wallet) and can_enable_login(wallet.wallet):
            self._can_enable = True
            self._set_state(self.REFUSED, no_login_key_text())
            return
        if wallet is None or not can_log_in(wallet.wallet):
            self._set_state(self.REFUSED, cannot_log_in_text())
            return
        self._set_state(self.READY)

    @pyqtSlot(str, result=str)
    def wordsMessage(self, words: str) -> str:
        """BR-599 D6: the restore's message for these BIP39 words ('' when none); the words are accepted whatever it is"""
        try:
            return words_message(words)
        except Exception:
            return ''

    @pyqtSlot(str, str, result=str)
    def enable(self, words: str, passphrase: str) -> str:
        """BR-599 (plan v2 D2b, D6; check-2 R2, N-R3): '' only after this call stored the node — the window is then
        `ready`; else the sentence to show: the words do not match (nothing saved), or nothing was changed (a failure,
        or a call this window cannot make: not `refused` with canEnable, or another window enabled the wallet first).
        No exception leaves it; the words and the passphrase are not kept"""
        if self._state != self.REFUSED or not self._can_enable:
            return not_saved_text()
        try:
            enable_login(self._wallet.wallet, words, passphrase, self._wallet.password)
        except LoginWordsMismatch:
            return words_mismatch_text()
        except Exception as e:  # N12: the type only; enable_login raises nothing after its write succeeded (N-R3)
            self._logger.info(f'login: not enabled ({type(e).__name__})')
            return not_saved_text()
        self._can_enable = False
        self._set_state(self.READY)
        return ''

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
        elif kind == LoginAnswer.NOT_SENT:
            self._set_state(self.FAILED, nothing_sent_text(self._domain))
        else:
            self._set_state(self.FAILED, no_answer_text(self._domain))

    def _auth_rejected(self) -> None:
        """authentication cancelled: nothing derived, nothing sent; the window asks again"""
        if self._state == self.AUTHORIZING:
            self._set_state(self.READY)
