import os
import signal
import sys
import threading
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

from electrum.plugin import run_hook
from electrum.util import profiler
from electrum.logging import Logger
from electrum.gui import BaseElectrumGui
from electrum.gui.common_qt.i18n import ElectrumTranslator


if TYPE_CHECKING:
    from electrum.daemon import Daemon
    from electrum.simple_config import SimpleConfig
    from electrum.plugin import Plugins

from . import qeapp
from .qeapp import ElectrumQmlApplication, Exception_Hook, LaunchSplash


class ElectrumGui(BaseElectrumGui, Logger):
    @profiler
    def __init__(self, config: 'SimpleConfig', daemon: 'Daemon', plugins: 'Plugins'):
        BaseElectrumGui.__init__(self, config=config, daemon=daemon, plugins=plugins)
        Logger.__init__(self)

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
        # left as it is (a desktop run shares the config with an upstream Electrum, which still reads it).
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

    def _handle_sigint(self):
        self.app.appController.wantClose = True
        self.stop()

    def stop(self):
        self.logger.info('closing GUI')
        self.app.quit()
