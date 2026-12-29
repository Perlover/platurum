import os
import signal
import sys
import threading
import time
from typing import TYPE_CHECKING

try:
    import PyQt6
except Exception as e:
    from electrum import GuiImportError
    raise GuiImportError(
        "Error: Could not import PyQt6. On Linux systems, "
        "you may try 'sudo apt-get install python3-pyqt6'") from e

try:
    import PyQt6.QtQml
except Exception as e:
    from electrum import GuiImportError
    raise GuiImportError(
        "Error: Could not import PyQt6.QtQml. On Linux systems, "
        "you may try 'sudo apt-get install python3-pyqt6.qtquick'") from e

from PyQt6.QtCore import (Qt, QCoreApplication, QLocale, QTimer, QT_VERSION_STR, PYQT_VERSION_STR)
from PyQt6.QtGui import QGuiApplication

from electrum import platform
from electrum.plugin import run_hook
from electrum.util import profiler
from electrum.logging import Logger, get_logger
from electrum.gui import BaseElectrumGui
from electrum.gui.common_qt.i18n import ElectrumTranslator


if TYPE_CHECKING:
    from electrum.daemon import Daemon
    from electrum.simple_config import SimpleConfig
    from electrum.plugin import Plugins

from . import qeapp
from .qeapp import ElectrumQmlApplication, Exception_Hook, LaunchSplash


# Platurum (BR-276): the plugin that sends the wallet's labels to Electrum's server (labels.electrum.org)
LABEL_SYNC_PLUGIN = 'labels'


def switch_off_label_sync_on_android(plugins: 'Plugins') -> bool:
    """Platurum (BR-276): on Android the `labels` plugin is off. A config of an earlier build where the user switched
    it on gets the write the old Settings switch made when switched off (Plugins.disable: plugins.labels.enabled =
    false, the loaded plugin closed and out of every hook). Called before any hook of the plugin can run: before
    init_qml and before a wallet is loaded (both start its first request); loading the plugin sent nothing.
    A config that never had it on is not written. The plugin's code and the desktop are untouched.
    Returns whether it switched the plugin off."""
    if not platform.is_android():
        return False
    if not (plugins.config.is_plugin_enabled(LABEL_SYNC_PLUGIN) or plugins.get(LABEL_SYNC_PLUGIN)):
        return False
    plugins.disable(LABEL_SYNC_PLUGIN)
    return True


def install_build_extensions() -> list:
    """Platurum (BR-260, cloud-play plan v2 D2): a build may carry extra packages inside this one; each that has a callable
    install_build_extension() gets it called once, at app start, on the main thread. No package is named here: a build
    without one finds nothing. A failure is logged, never raised. Returns the names of the packages whose call returned."""
    import importlib
    import pkgutil
    done = []
    for entry in pkgutil.iter_modules(__path__):
        if not entry.ispkg:
            continue
        try:
            install = getattr(importlib.import_module(f'{__name__}.{entry.name}'), 'install_build_extension', None)
            if callable(install):
                install()
                done.append(entry.name)
        except Exception as e:
            get_logger(__name__).warning(f'build extension {entry.name}: {type(e).__name__}: {e}')
    return done


class ElectrumGui(BaseElectrumGui, Logger):
    @profiler
    def __init__(self, config: 'SimpleConfig', daemon: 'Daemon', plugins: 'Plugins'):
        BaseElectrumGui.__init__(self, config=config, daemon=daemon, plugins=plugins)
        Logger.__init__(self)

        if switch_off_label_sync_on_android(plugins):
            self.logger.info('label sync (the labels plugin) switched off: the app does not use it on Android')

        # uncomment to debug plugin and import tracing
        # os.environ['QML_IMPORT_TRACE'] = '1'
        # os.environ['QT_DEBUG_PLUGINS'] = '1'

        os.environ['QT_ANDROID_DISABLE_ACCESSIBILITY'] = '1'

        # set default locale to en_GB. This is for l10n (e.g. number formatting, number input etc),
        # but not for i18n, which is handled by the Translator
        # this can be removed once the backend wallet is fully l10n aware
        QLocale.setDefault(QLocale('en_GB'))

        self.logger.info(f"Qml GUI starting up... Qt={QT_VERSION_STR}, PyQt={PYQT_VERSION_STR}")
        self.logger.info("CWD=%s" % os.getcwd())
        # Uncomment this call to verify objects are being properly
        # GC-ed when windows are closed
        #plugins.add_jobs([DebugMem([Abstract_Wallet, SPV, Synchronizer,
        #                            ElectrumWindow], interval=5)])

        if hasattr(Qt, "AA_ShareOpenGLContexts"):
            QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
        if hasattr(QGuiApplication, 'setDesktopFileName'):
            QGuiApplication.setDesktopFileName('electrum')

        if "QT_QUICK_CONTROLS_STYLE" not in os.environ:
            os.environ["QT_QUICK_CONTROLS_STYLE"] = "Material"

        self.gui_thread = threading.current_thread()
        install_build_extensions()  # Platurum (BR-260): before any QML or wallet load, on the main thread
        self.app = ElectrumQmlApplication(sys.argv, config=config, daemon=daemon, plugins=plugins)
        self.translator = ElectrumTranslator()
        self.app.installTranslator(self.translator)

        # timer
        self.timer = QTimer(self.app)
        self.timer.setSingleShot(False)
        self.timer.setInterval(500)  # msec
        self.timer.timeout.connect(lambda: None)  # periodically enter python scope

        # hook for crash reporter
        Exception_Hook.maybe_setup(slot=self.app.appController.crash)

        # Initialize any QML plugins
        run_hook('init_qml', self.app)
        self._load_main_qml()
        self._watch_launch_splash()

    # Platurum: the mobile app is Material 3 only. The classic GUI (components/) stays in the tree for merges from
    # upstream, but is never loaded (and not packaged into the APK, see contrib/android/buildozer_qml.spec).
    M3_MAIN_QML = 'electrum/gui/qml/components_m3/main.qml'
    STARTUP_ERROR_QML = 'electrum/gui/qml/components_m3/StartupError.qml'

    def _load_main_qml(self):
        # The style setting (GUI_QML_UI_STYLE, 'qml_ui_style') is neither read nor written here: whatever an old
        # config says ('classic', 'material3-failed', ...), the app starts in Material 3, and the stored value is
        # left as it is (a desktop run can be pointed with -D at the directory of an upstream Electrum, and that program
        # still reads it).
        self.app.engine.load(self.M3_MAIN_QML)
        if self.app.engine.rootObjects():
            return
        # The Material 3 root failed to load (e.g. a QML error): show a plain screen that says so, with the
        # details in the log. Nothing is persisted. If that screen fails too, _valid stays False and the app quits.
        self.logger.error('failed to load Material 3 GUI, showing the startup error screen')
        self.app._valid = True
        # ElectrumQmlApplication.objectCreated disconnects itself after the first call
        try:
            self.app.engine.objectCreated.disconnect(self.app.objectCreated)
        except TypeError:
            pass
        self.app.engine.objectCreated.connect(self.app.objectCreated)
        self.app.engine.load(self.STARTUP_ERROR_QML)

    def _watch_launch_splash(self):
        # Platurum, Android: Qt's launch splash is sticky (contrib/android/p4a_hook.py); it goes away after the first
        # frame of the root just loaded (Material 3, or the startup error screen), see qeapp.LaunchSplash. The
        # watcher's Qt parent is the app, which keeps it alive; the attribute is a handle. Off Android: nothing.
        hide = qeapp.android_hide_splash
        if hide is None:
            return
        self._launch_splash = LaunchSplash(hide, parent=self.app)
        roots = self.app.engine.rootObjects()
        self._launch_splash.watch(roots[-1] if roots else None)

    def close(self):
        self.app.quit()

    def main(self):
        if not self.app._valid:
            return

        self.timer.start()
        signal.signal(signal.SIGINT, lambda *args: self._handle_sigint())

        self.logger.info('Entering main loop')
        self.app.exec()
        self.main_loop_ended = time.monotonic()  # leave_android_screen says how long the daemon took to stop after it

    def _handle_sigint(self):
        self.app.appController.wantClose = True
        self.stop()

    def stop(self):
        self.logger.info('closing GUI')
        self.app.quit()


# Platurum, Android (BR-106, BR-110): how long the app waits for the daemon's stop before it leaves the screen, and
# for the activity to stop after it left (onStop came 1.2 s after HOME on the emulator, pre-plan run p4 of track
# close-exit on 883f0351f)
STOP_WAIT_S = 15
GONE_BOUND_MS = 2500


def unbind_android_activity_listeners(android_activity=None) -> None:
    """Android, the app closing (BR-110, plan v2 edit E18): takes away every listener this process bound with p4a's
    android.activity (on_new_intent: qeapp.QEAppController.bindIntent; on_activity_result: qebiometrics, while a
    biometric prompt runs), so that an intent reaching the closing process - the user opening the app again while it
    ends - calls no Python: Python may be finalizing then, and a call into it from Java aborts the process. Each
    unbind in its own try; one log line says what was unbound. `android_activity` stands for p4a's module (tests)."""
    logger = get_logger(__name__)
    try:
        if android_activity is None:
            from android import activity as android_activity
        bound = [(event, listener) for event in ('on_new_intent', 'on_activity_result')
                 for listener in list(android_activity._callbacks.get(event, []))]
    except Exception as e:
        logger.warning(f'closing: the activity listeners could not be read: {type(e).__name__}: {e}')
        return
    unbound, failed = [], []
    for event, listener in bound:
        try:
            android_activity.unbind(**{event: listener.callback})
            unbound.append(event)
        except Exception as e:
            failed.append(f'{event} ({type(e).__name__}: {e})')
    logger.info(f'closing: activity listeners unbound: {", ".join(unbound) or "none"}'
                + (f'; not unbound: {", ".join(failed)}' if failed else ''))


def leave_android_screen(daemon: 'Daemon', *, close_exit=None, android_activity=None) -> None:
    """Android, after the GUI's main loop ended and daemon.stop() returned: once the daemon has stopped (its wallets
    are saved), takes the activity listeners away (unbind_android_activity_listeners), moves the app's task to the
    back, so the system animates the window away to the launcher, and waits until the activity has stopped. Then the
    caller ends the process as before (sys_exit): it ends unseen, and no black frame of a dying window shows (BR-106).
    When the daemon does not stop in time, only the listeners are taken away. On every way out, the last step is
    quiet_android_screen (the moving mark stops before the process ends, BR-103), its result in the last line. Once the
    stop is over (or given up on), the hold of a payment request ends (BR-134, qepaymenthold.end_payment_hold). Logs;
    never raises. `close_exit` stands for the Java class org.electrum.launch.CloseExit, `android_activity` for p4a's
    module (tests)."""
    logger = get_logger(__name__)
    try:
        stopped = daemon._stopped_event.wait(STOP_WAIT_S)
        # BR-134: the hold of a payment request ends once the daemon stopped (while it stops, the hold keeps the
        # process from being frozen); only posted, silent without a hold, never raises
        try:
            from .qepaymenthold import end_payment_hold
            end_payment_hold('the app closes')
        except Exception:
            pass
        unbind_android_activity_listeners(android_activity)
        if not stopped:
            logger.warning(f'closing: the daemon did not stop within {STOP_WAIT_S} s, the window stays; '
                           f'the mark: {quiet_android_screen(close_exit)}')
            return
        ended = getattr(getattr(daemon, 'gui_object', None), 'main_loop_ended', None)
        stop_ms = f'{round((time.monotonic() - ended) * 1000)} ms' if ended is not None else 'an unknown time'
        if close_exit is None:
            from jnius import autoclass
            close_exit = autoclass('org.electrum.launch.CloseExit')
        left = close_exit.leave()
        gone = close_exit.awaitGone(GONE_BOUND_MS) if left == 'left' else None
        logger.info(f'closing: the daemon stopped {stop_ms} after the main loop ended, the window: {left}'
                    + (f', {gone}' if gone is not None else '') + f'; the mark: {quiet_android_screen(close_exit)}')
    except Exception as e:
        logger.warning(f'closing: the window could not leave the screen: {type(e).__name__}: {e}')
        logger.info(f'closing: the mark: {quiet_android_screen(close_exit)}')


# Platurum, Android (BR-103, track exit-anim plan v2 D2b): how long Python waits for the moving mark to stop before
# the process ends
QUIET_BOUND_MS = 500


def quiet_android_screen(close_exit=None) -> str:
    """Android, the last step before the process ends: org.electrum.launch.CloseExit.quiet - no band of the moving
    mark starts any more, the running one stops and the still mark is put (anything drawing when the process ends can
    crash it). Returns its answer ("quiet", "bound <n> ms", "failed: ..."), or "failed: <error>" when it cannot be
    called; never raises. `close_exit` stands for the Java class (tests)."""
    try:
        if close_exit is None:
            from jnius import autoclass
            close_exit = autoclass('org.electrum.launch.CloseExit')
        return str(close_exit.quiet(QUIET_BOUND_MS))
    except Exception as e:
        return f'failed: {type(e).__name__}: {e}'
