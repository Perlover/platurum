"""Platurum (BR-260, track cloud-play, plan v2 D8 + edits E1, E2, V2-E1, V2-E2, V2-N4): the Python half of the Java glue
org.electrum.cloud.DriveAuth (java/ next to this file).

The two Java classes are resolved ONCE, on the main thread, by install_build_extension() (this build's jnius finds the app's own classes
only from there, electrum/channel_watch.py preload_java_classes) and handed in; nothing here looks a class up. The glue's methods take and
return only framework and java.lang types, so pyjnius never looks up a class for a returned object on a worker either.

thread_done() detaches a thread from the JVM only if that thread made a call here that attaches it — availability(), silent_token(),
clear_token() on a thread other than the main one — and only once per such call series; the main (Qt GUI) thread and Android's UI thread
(start_consent(), token_from_intent()) are never detached.

BR-368 (track drive-account, plan v2 D1/D2′ + edit E2): choose_account() opens Android's account chooser on the GUI thread (as
start_consent() does); account_from_intent() reads its answer on Android's UI thread, as token_from_intent() reads the consent window's.
silent_token() names the chosen account ('' — none: the 1.0.1 path). An account's address is never logged here.
"""
import threading

TOKEN_WAIT_MS = 20000  # Tasks.await of the silent request


class AndroidGlue:

    def __init__(self, drive_auth, python_activity):
        self._auth = drive_auth            # the class org.electrum.cloud.DriveAuth
        self._python_activity = python_activity  # the class org.kivy.android.PythonActivity
        self._local = threading.local()
        self._bound = False
        self._bind_lock = threading.Lock()

    def _activity(self):
        return self._python_activity.mActivity  # read at each call: an activity made again is the one used (V2-N4)

    def _mark(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            self._local.attached = True

    def availability(self) -> int:
        self._mark()
        return int(self._auth.availability(self._activity()))

    def silent_token(self, keep_intent: bool, account: str = '') -> list:
        self._mark()
        return list(self._auth.silentToken(self._activity(), TOKEN_WAIT_MS, bool(keep_intent), str(account or '')))

    def clear_token(self, token: str) -> None:
        self._mark()
        self._auth.clearToken(self._activity(), token)

    def choose_account(self, request_code: int) -> bool:
        return bool(self._auth.chooseAccount(self._activity(), int(request_code)))

    def account_from_intent(self, result_code: int, intent) -> list:
        return list(self._auth.accountFromIntent(int(result_code), intent))

    def start_consent(self, request_code: int, intent_id: str) -> bool:
        return bool(self._auth.startConsent(self._activity(), int(request_code), str(intent_id)))

    def token_from_intent(self, result_code: int, intent) -> list:
        return list(self._auth.tokenFromIntent(self._activity(), int(result_code), intent))

    def bind_activity_result(self, callback) -> None:
        """bound once, at the first consent window (never at install); the app's close unbinds every activity listener
        (electrum/gui/qml/__init__.py unbind_android_activity_listeners)"""
        with self._bind_lock:
            if self._bound:
                return
            from android import activity
            activity.bind(on_activity_result=callback)
            self._bound = True

    def thread_done(self) -> None:
        if not getattr(self._local, 'attached', False):
            return
        self._local.attached = False
        if threading.current_thread() is threading.main_thread():
            return
        import jnius
        jnius.detach()
