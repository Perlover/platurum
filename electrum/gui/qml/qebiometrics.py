import os
from enum import Enum
from functools import partial
from typing import Any, Callable, Optional, TYPE_CHECKING

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot, pyqtProperty, QMetaObject, Qt, QTimer

from electrum import crandom, platform
from electrum.i18n import _
from electrum.logging import get_logger
from electrum.base_crash_reporter import send_exception_to_crash_reporter
from electrum.crypto import aes_encrypt_with_iv, aes_decrypt_with_iv

from .auth import auth_protect, AuthMixin

if TYPE_CHECKING:
    from electrum.simple_config import SimpleConfig


_logger = get_logger(__name__)


jBiometricHelper = None
jBiometricActivity = None
jAwayClock = None
jPythonActivity = None
jIntent = None
jString = None

if platform.is_android():
    from jnius import autoclass, JavaException
    from android import activity
    try:
        jPythonActivity = autoclass('org.kivy.android.PythonActivity').mActivity
        jIntent = autoclass('android.content.Intent')
        jString = autoclass('java.lang.String')
        jBiometricActivity = autoclass('org.electrum.biometry.BiometricActivity')
        jBiometricHelper = autoclass('org.electrum.biometry.BiometricHelper')
        jAwayClock = autoclass('org.electrum.launch.AwayClock')
    except JavaException as e:
        _logger.error(f"Could not load Biometric java classes (maybe due to old api version): {e}")


class BiometricAction(str, Enum):
    ENCRYPT = "ENCRYPT"
    DECRYPT = "DECRYPT"


class QEBiometrics(AuthMixin, QObject):
    REQUEST_CODE_BIOMETRIC_ACTIVITY = 24553  # random 16 bit int
    RESULT_CODE_SETUP_FAILED = 101  # codes duplicated from BiometricActivity.java
    RESULT_CODE_POPUP_CANCELLED = 102
    RESULT_CODE_DECRYPT_FAILED = 103  # Platurum (BR-685): the finger was accepted, the keystore key does not fit the data

    enablingFailed = pyqtSignal(str, arguments=['error'])
    unlockSuccess = pyqtSignal(str, arguments=['password'])
    unlockError = pyqtSignal(str, arguments=['error'])

    def __init__(self, *, config: 'SimpleConfig', parent=None):
        super().__init__(parent)
        self.config = config
        self._current_action: Optional[BiometricAction] = None
        self._leaves_at_start = None  # type: Optional[int]  # AwayClock.leaves() when the last DECRYPT prompt started
        self._closed_by_android = False  # the last result is that of an activity Android removed: nobody answered the prompt

    @pyqtProperty(bool, constant=True)
    def isAvailable(self) -> bool:
        if not platform.is_android() or jBiometricHelper is None:
            return False
        try:
            return jBiometricHelper.isAvailable(jPythonActivity)
        except Exception as e:
            send_exception_to_crash_reporter(e)
            return False

    isEnabledChanged = pyqtSignal()
    @pyqtProperty(bool, notify=isEnabledChanged)
    def isEnabled(self) -> bool:
        return self.config.WALLET_ANDROID_USE_BIOMETRIC_AUTHENTICATION

    @pyqtSlot(str)
    def enable(self, unified_wallet_password: str):
        """
        We encrypt (`wrap`) the wallet password with a random key 'wrap_key' and encrypt the random key
        with the AndroidKeyStore.
        Both the encrypted wrap_key and the encrypted wallet password are stored in the config.
        The encryption key for the wrap_key is stored in the AndroidKeyStore.
        This way the wallet password doesn't have to leave the process.
        """
        wrap_key, iv = crandom.get_rand_bytes(32), crandom.get_rand_bytes(16)
        wrapped_wallet_password = aes_encrypt_with_iv(
            key=wrap_key,
            iv=iv,
            data=unified_wallet_password.encode('utf-8'),
        )
        encrypted_password_bundle = f"{iv.hex()}:{wrapped_wallet_password.hex()}"
        assert self._current_action is None, "not overriding biometric auth pw during pending activity result"
        self.config.WALLET_ANDROID_BIOMETRIC_AUTH_WRAPPED_WALLET_PASSWORD = encrypted_password_bundle
        self._start_activity(BiometricAction.ENCRYPT, data=wrap_key.hex())

    @pyqtSlot()
    def disable(self):
        self.config.WALLET_ANDROID_USE_BIOMETRIC_AUTHENTICATION = False
        self.config.WALLET_ANDROID_BIOMETRIC_AUTH_WRAPPED_WALLET_PASSWORD = ''
        self.config.WALLET_ANDROID_BIOMETRIC_AUTH_ENCRYPTED_WRAP_KEY = ''
        self.isEnabledChanged.emit()
        _logger.info("Android biometric authentication disabled")

    @pyqtSlot()
    @auth_protect(method='wallet_password_only', reject='_disable_protected_failed')
    def disableProtected(self):
        """
        Exists to ensure the user knows the wallet password when manually disabling
        biometric authentication. If they don't remember the password they can still do a seed
        backup or transactions if biometrics stay enabled. However, note it is still possible for
        biometrics to get disabled automatically on invalidation or error, so this cannot
        fully protect the user from forgetting their wallet password either.
        """
        self.disable()

    def _disable_protected_failed(self):
        self.isEnabledChanged.emit()

    @pyqtSlot(result=bool)
    @pyqtSlot(str, result=bool)
    def unlock(self, auth_message: str | None = None) -> bool:
        """
        Called when the user needs to authenticate.
        Makes the AndroidKeyStore decrypt our encrypted wrap key, we then use the decrypted wrap key
        to decrypt the encrypted wallet password.
        auth_message is shown in the system auth popup and defaults to 'Confirm your identity'.

        Platurum (BR-670): True: the prompt was started, unlockSuccess or unlockError follows. False: it was not, no
        signal follows and the caller answers its request itself. Never raises.
        """
        if self._current_action is not None:  # e.g. the prompt of enable() after a password change
            _logger.info('biometric prompt not started: another one is running')
            return False
        try:
            encrypted_wrap_key = self.config.WALLET_ANDROID_BIOMETRIC_AUTH_ENCRYPTED_WRAP_KEY
            assert encrypted_wrap_key, "shouldn't unlock if biometric auth is disabled"
            self._start_activity(BiometricAction.DECRYPT, data=encrypted_wrap_key, auth_message=auth_message)
        except Exception as e:
            _logger.error(f'biometric prompt not started: {type(e).__name__}')
            # from the event loop: the crash window, opened now, would be under the caller's password dialog in
            # app.activeDialogs but over it on the screen
            QTimer.singleShot(0, partial(send_exception_to_crash_reporter, e))
            return False
        return True

    def _start_activity(self, action: BiometricAction, data: str, auth_message: str | None = None):
        assert self._current_action is None, f"don't run concurrent activities: {self._current_action=} {action=}"
        self._current_action = action
        try:
            self._launch_activity(action, data, auth_message)
        except Exception:
            # Platurum (BR-670): no result will come. Without this every later prompt would fail the assert above, and
            # a listener left bound would get the next result twice (_on_activity_result without an action: disable())
            self._current_action = None
            try:
                self._unbind()
            except Exception as e:
                _logger.error(f'biometric listener not unbound: {type(e).__name__}')
            raise

    def _launch_activity(self, action: BiometricAction, data: str, auth_message: str | None):
        _logger.debug(f"_start_activity: {action.value}, {len(data)=}")
        intent = jIntent(jPythonActivity, jBiometricActivity)
        intent.putExtra(jString("action"), jString(action.value))
        intent.putExtra(jString("auth_message"), jString(auth_message or _("Confirm your identity")))
        if action == BiometricAction.ENCRYPT:
            intent.putExtra(jString("data"), jString(data))  # wrap_key
        elif action == BiometricAction.DECRYPT:
            assert ':' in data, f"malformed encrypted_bundle: {data=}"
            iv, encrypted_wrap_key = data.split(':')
            intent.putExtra(jString("iv"), jString(iv))
            intent.putExtra(jString("data"), jString(encrypted_wrap_key))
        else:
            raise ValueError(f"unsupported {action=}")

        if action == BiometricAction.DECRYPT:
            self._leaves_at_start = self._ask_java('leaves', lambda: jAwayClock.leaves(), None)
        activity.bind(on_activity_result=self._on_activity_result)
        jPythonActivity.startActivityForResult(intent, self.REQUEST_CODE_BIOMETRIC_ACTIVITY)

    def _ask_java(self, what: str, call: Callable[[], Any], default):
        """Platurum (BR-778): what the log or main.qml asks of Android after a prompt. A call that fails is not worth a crash
        report: the defaults say «the person closed it», the password dialog
        """
        try:
            return call()
        except Exception as e:
            _logger.error(f'biometrics: {what} not known: {type(e).__name__}')
            return default

    @pyqtSlot(result=bool)
    def leftSincePrompt(self) -> bool:
        """the app has been off the screen since the last unlock() started its prompt, or Android closed our activity over it
        without any answer (e.g. for the launcher's icon); False if not known"""
        if self._closed_by_android:
            return True
        now = self._ask_java('leaves', lambda: jAwayClock.leaves(), None)
        return now is not None and self._leaves_at_start is not None and now != self._leaves_at_start

    @pyqtSlot(result=bool)
    def isAwake(self) -> bool:
        return bool(self._ask_java('awake', lambda: jBiometricHelper.isAwake(jPythonActivity), True))

    @pyqtSlot(result=bool)
    def isOnScreen(self) -> bool:
        return bool(self._ask_java('on screen', lambda: jBiometricHelper.isOnScreen(jPythonActivity), True))

    def unbind(self):
        # unbind later from event loop
        QMetaObject.invokeMethod(self, '_unbind', Qt.ConnectionType.QueuedConnection)

    @pyqtSlot()
    def _unbind(self):
        activity.unbind(on_activity_result=self._on_activity_result)

    def _on_activity_result(self, requestCode: int, resultCode: int, intent):
        if requestCode != self.REQUEST_CODE_BIOMETRIC_ACTIVITY:
            return

        action = self._current_action
        self._current_action = None
        password = None  # type: Optional[str]
        # Platurum (BR-685): the stored data could not be opened, though nobody cancelled: mostly every later prompt would
        # end the same way. A passing fault of the keystore gives these codes, too, and costs switching biometrics on
        # again; a guess the other way would be an endless refusal. A cancel, a lockout or an unavailable sensor is not here
        invalidated = (action == BiometricAction.DECRYPT
                       and resultCode in (self.RESULT_CODE_SETUP_FAILED, self.RESULT_CODE_DECRYPT_FAILED))

        try:
            self.unbind()
            if resultCode != -1:
                # by Java, which knows a null: a result without an intent comes as an object that is not None, and a call on
                # it ends the process (measured, Android 15: the launcher's icon closed our activity)
                error_code = self._ask_java('error', lambda: jBiometricHelper.errorOf(intent), None)
                _logger.info(f'biometric prompt ended, error {error_code}')  # BiometricPrompt.BIOMETRIC_ERROR_*, 0: none
                # a cancel and every trouble of the sensor carry their error; one that could not be read is not taken for none
                self._closed_by_android = resultCode == 0 and error_code == 0
            assert action is not None, f"received activity {resultCode=} for {requestCode=} without pending action"
            if resultCode == -1: # RESULT_OK
                if action == BiometricAction.ENCRYPT:
                    data = intent.getStringExtra(jString("data"))
                    iv = intent.getStringExtra(jString("iv"))
                    encrypted_bundle = f"{iv}:{data}"
                    self._on_wrap_key_encrypted(encrypted_bundle=encrypted_bundle)
                    return
                try:
                    password = self._decrypt_password(wrap_key=intent.getStringExtra(jString("data")))
                except Exception as e:
                    # expected after a password change that was interrupted: no crash report. Only the type: the text
                    # of a decoding error holds decrypted bytes
                    _logger.error(f'stored wallet password not decrypted: {type(e).__name__}')
                    invalidated = True
        except Exception as e:  # prevent exc from getting lost
            send_exception_to_crash_reporter(e)

        if password is not None:
            self.unlockSuccess.emit(password)
            return

        disable_failed = None  # type: Optional[Exception]
        # on qml side we act on specific errors, so these error strings shouldn't be changed
        if invalidated:
            # we need to delete the biometry data, it cannot be decrypted anymore
            _logger.debug(f"biometric decryption failed, probably invalidated key")
            error = 'INVALIDATED'
            try:
                self.disable()  # reset
            except Exception as e:  # Platurum (BR-670): e.g. the config not written; the request below is still answered
                disable_failed = e
        elif resultCode == self.RESULT_CODE_POPUP_CANCELLED:  # user clicked cancel on auth popup
            _logger.debug(f"biometric auth cancelled by user")
            error = 'CANCELLED'
        else:  # some other error
            _logger.error(f"biometric auth failed: {action=}, {resultCode=}")
            error = f"{resultCode=}"

        if action == BiometricAction.DECRYPT:
            self.unlockError.emit(error)
            if disable_failed is not None:
                # after the answer: the crash window has to be over the password dialog, also in app.activeDialogs. (Not
                # by a QTimer as in unlock(): this is Android's UI thread, without an event loop of Qt)
                send_exception_to_crash_reporter(disable_failed)
        else:
            self.disable()  # reset
            self.enablingFailed.emit(error)

    def _decrypt_password(self, *, wrap_key: str) -> str:
        encrypted_password_bundle = self.config.WALLET_ANDROID_BIOMETRIC_AUTH_WRAPPED_WALLET_PASSWORD
        assert encrypted_password_bundle and ':' in encrypted_password_bundle
        iv, encrypted_password = encrypted_password_bundle.split(':')
        decrypted_password = aes_decrypt_with_iv(
            key=bytes.fromhex(wrap_key),
            iv=bytes.fromhex(iv),
            data=bytes.fromhex(encrypted_password),
        )
        return decrypted_password.decode('utf-8')

    def _on_wrap_key_encrypted(self, *, encrypted_bundle: str):
        self.config.WALLET_ANDROID_BIOMETRIC_AUTH_ENCRYPTED_WRAP_KEY = encrypted_bundle
        self.config.WALLET_ANDROID_USE_BIOMETRIC_AUTHENTICATION = True
        self.isEnabledChanged.emit()
