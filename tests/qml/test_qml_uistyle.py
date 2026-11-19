"""Platurum: the QML GUI always starts in Material 3, and the screen shown when Material 3 fails to start.

Covers QEConfig.uiStyle / QEConfig.m3Theme (read, write to memory and to disk, change signal; the uiStyle setting is
kept for upstream, nothing in the Material 3 GUI reads it), the defaults of a new config (qml_ui_style,
qml_m3_theme), the paths of the Material 3 main.qml and of the startup error screen, and ElectrumGui._load_main_qml,
called on a fake GUI object with the real paths of the class (no window, no QGuiApplication). Whatever the stored
style ('classic', 'material3-failed', anything), only Material 3 is loaded and the stored value is left as it is;
when the Material 3 root fails, the startup error screen is loaded and nothing is persisted; the classic main.qml is
never loaded. "On disk" is what a new SimpleConfig over the same directory reads, as the next start of the app
does. The expected values are literals of the documented behaviour (plan v2 of track app-face, D1/D2), never read
back from the code under test.
"""
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from electrum import SimpleConfig
from electrum.logging import get_logger
from electrum.gui.qml import ElectrumGui
from electrum.gui.qml.qeapp import ElectrumQmlApplication
from electrum.gui.qml.qeconfig import QEConfig

from .qt_util import QETestCase, QEventReceiver, qt_test


MATERIAL3 = 'electrum/gui/qml/components_m3/main.qml'
STARTUP_ERROR = 'electrum/gui/qml/components_m3/StartupError.qml'


class TestUiStyleConfig(QETestCase):
    """QEConfig.uiStyle and QEConfig.m3Theme over a real SimpleConfig."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._base = tempfile.mkdtemp(prefix="electrum-unittest-base-")
        cls._config = SimpleConfig({'electrum_path': os.path.join(cls._base, "electrum")})
        # QEConfig is a singleton (QEConfig.__init__ refuses a second one): the one another test module may have
        # made is put aside and given back afterwards
        cls._saved_instance = QEConfig.instance

    @classmethod
    def tearDownClass(cls) -> None:
        QEConfig.instance = cls._saved_instance
        shutil.rmtree(cls._base)
        super().tearDownClass()

    def tearDown(self):
        self.q = None
        QEConfig.instance = None
        super().tearDown()

    def _make_q(self) -> QEConfig:
        # made in the Qt thread of this test (each test runs its own QCoreApplication)
        QEConfig.instance = None
        self.q = QEConfig(self._config)
        return self.q

    @qt_test
    def test_ui_style_reads_the_config(self):
        self._make_q()
        self.q.config.GUI_QML_UI_STYLE = 'classic'
        self.assertEqual(self.q.uiStyle, 'classic')
        self.q.config.GUI_QML_UI_STYLE = 'material3-failed'
        self.assertEqual(self.q.uiStyle, 'material3-failed')

    @qt_test
    def test_ui_style_write_changes_the_config_and_signals_once(self):
        self._make_q()
        self.q.config.GUI_QML_UI_STYLE = 'material3'
        receiver = QEventReceiver(self.q.uiStyleChanged)
        self.q.uiStyle = 'classic'
        self.assertEqual(self.q.config.GUI_QML_UI_STYLE, 'classic')
        self.assertEqual(len(receiver.receivedForSignal(self.q.uiStyleChanged)), 1)

    @qt_test
    def test_ui_style_write_is_saved_to_disk(self):
        self._make_q()
        self.q.config.GUI_QML_UI_STYLE = 'material3'
        self.q.uiStyle = 'classic'
        again = SimpleConfig({'electrum_path': os.path.join(self._base, "electrum")})
        self.assertEqual(again.get('qml_ui_style'), 'classic')

    @qt_test
    def test_ui_style_same_value_does_not_signal(self):
        self._make_q()
        self.q.config.GUI_QML_UI_STYLE = 'classic'
        receiver = QEventReceiver(self.q.uiStyleChanged)
        self.q.uiStyle = 'classic'
        self.assertEqual(self.q.config.GUI_QML_UI_STYLE, 'classic')
        self.assertEqual(len(receiver.receivedForSignal(self.q.uiStyleChanged)), 0)

    @qt_test
    def test_m3_theme_reads_the_config(self):
        self._make_q()
        self.q.config.GUI_QML_M3_THEME = 'dark'
        self.assertEqual(self.q.m3Theme, 'dark')
        self.q.config.GUI_QML_M3_THEME = 'light'
        self.assertEqual(self.q.m3Theme, 'light')

    @qt_test
    def test_m3_theme_write_changes_the_config_and_signals_once(self):
        self._make_q()
        self.q.config.GUI_QML_M3_THEME = 'system'
        receiver = QEventReceiver(self.q.m3ThemeChanged)
        self.q.m3Theme = 'dark'
        self.assertEqual(self.q.config.GUI_QML_M3_THEME, 'dark')
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3ThemeChanged)), 1)

    @qt_test
    def test_m3_theme_write_is_saved_to_disk(self):
        self._make_q()
        self.q.config.GUI_QML_M3_THEME = 'system'
        self.q.m3Theme = 'dark'
        again = SimpleConfig({'electrum_path': os.path.join(self._base, "electrum")})
        self.assertEqual(again.get('qml_m3_theme'), 'dark')

    @qt_test
    def test_m3_theme_same_value_does_not_signal(self):
        self._make_q()
        self.q.config.GUI_QML_M3_THEME = 'light'
        receiver = QEventReceiver(self.q.m3ThemeChanged)
        self.q.m3Theme = 'light'
        self.assertEqual(self.q.config.GUI_QML_M3_THEME, 'light')
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3ThemeChanged)), 0)


class TestUiStyleDefaults(unittest.TestCase):
    """A new config (no key written): Material 3 with the theme of the system."""

    def setUp(self):
        super().setUp()
        self._base = tempfile.mkdtemp(prefix="electrum-unittest-base-")
        self.addCleanup(shutil.rmtree, self._base)

    def test_new_config_defaults(self):
        config = SimpleConfig({'electrum_path': os.path.join(self._base, "electrum")})
        self.assertEqual(config.GUI_QML_UI_STYLE, 'material3')
        self.assertEqual(config.GUI_QML_M3_THEME, 'system')
        # nothing was written: the values are the defaults, not stored keys
        self.assertIsNone(config.get('qml_ui_style'))
        self.assertIsNone(config.get('qml_m3_theme'))


class _FakeSignal:
    """engine.objectCreated: connect/disconnect as PyQt6 (disconnecting a slot that is not connected raises
    TypeError)."""

    def __init__(self, connected=()):
        self.slots = list(connected)
        self.disconnects = 0

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.disconnects += 1
        if slot not in self.slots:
            raise TypeError('disconnect() failed between objectCreated and objectCreated')
        self.slots.remove(slot)

    def emit(self, obj, url):
        # over a copy: ElectrumQmlApplication.objectCreated disconnects itself while it runs
        for slot in list(self.slots):
            slot(obj, url)


class _FakeEngine:
    """Records each load() with the state seen at that moment; rootObjects() is empty after a load of the paths
    in `fail`. With emit_object_created, each load() also calls the connected objectCreated slots, as
    QQmlApplicationEngine does: with None for a path in `fail`, with an object otherwise (off by default, so the
    cells that do not need it keep the plain recording semantics)."""

    def __init__(self, app, config, fail=(), emit_object_created=False):
        self._app = app
        self._config = config
        self._fail = set(fail)
        self._emit = emit_object_created
        self._roots = []
        self.loads = []
        self.objectCreated = None  # set by _FakeApp

    def load(self, path):
        self.loads.append({
            'path': path,
            'ui_style': self._config.GUI_QML_UI_STYLE,
            'valid': self._app._valid,
            'slots': list(self.objectCreated.slots),
        })
        self._roots = [] if path in self._fail else [object()]
        if self._emit:
            self.objectCreated.emit(self._roots[0] if self._roots else None, path)

    def rootObjects(self):
        return list(self._roots)


class _FakeApp:
    def __init__(self, config, fail=(), slot_connected=True):
        self._valid = False
        self.engine = _FakeEngine(self, config, fail)
        self.engine.objectCreated = _FakeSignal([self.objectCreated] if slot_connected else [])

    def objectCreated(self, obj, url):  # stands for ElectrumQmlApplication.objectCreated
        pass


class _RecordingAppController:
    def __init__(self):
        self.calls = []

    def resetSystemBarColors(self):
        self.calls.append('resetSystemBarColors')

    def startup_finished(self):
        self.calls.append('startup_finished')


class _FakeAppWithRealSlot(_FakeApp):
    """The app with the REAL ElectrumQmlApplication.objectCreated (the only producer of `_valid = False`), whose
    AppController only records; the engine calls it on every load."""
    objectCreated = ElectrumQmlApplication.objectCreated

    def __init__(self, config, fail=()):
        self._valid = True  # as ElectrumQmlApplication._valid
        self.appController = _RecordingAppController()
        self.engine = _FakeEngine(self, config, fail, emit_object_created=True)
        self.engine.objectCreated = _FakeSignal([self.objectCreated])


class TestLoadMainQml(unittest.TestCase):
    """ElectrumGui._load_main_qml on a fake GUI object: only the Material 3 main.qml is loaded, and the startup error
    screen when it fails. The fake object carries the paths of the class (ElectrumGui.M3_MAIN_QML /
    STARTUP_ERROR_QML); the cells compare the loads with the literals MATERIAL3 / STARTUP_ERROR."""

    def setUp(self):
        super().setUp()
        self._base = tempfile.mkdtemp(prefix="electrum-unittest-base-")
        self.addCleanup(shutil.rmtree, self._base)
        self.config = SimpleConfig({'electrum_path': os.path.join(self._base, "electrum")})

    def _gui(self, ui_style, fail=(), slot_connected=True, real_slot=False):
        if ui_style is not None:
            self.config.GUI_QML_UI_STYLE = ui_style
        if real_slot:
            app = _FakeAppWithRealSlot(self.config, fail=fail)
        else:
            app = _FakeApp(self.config, fail=fail, slot_connected=slot_connected)
        gui = SimpleNamespace(
            config=self.config,
            logger=get_logger('test_qml_uistyle'),
            app=app,
            M3_MAIN_QML=ElectrumGui.M3_MAIN_QML,
            STARTUP_ERROR_QML=ElectrumGui.STARTUP_ERROR_QML,
        )
        return gui, app

    def _stored(self):
        return SimpleConfig({'electrum_path': os.path.join(self._base, "electrum")}).get('qml_ui_style')

    def test_main_qml_paths(self):
        # Material 3 and its startup error screen; the classic main.qml has no path in the class any more
        self.assertFalse(hasattr(ElectrumGui, 'CLASSIC_MAIN_QML'))
        self.assertEqual(ElectrumGui.M3_MAIN_QML, MATERIAL3)
        self.assertEqual(ElectrumGui.STARTUP_ERROR_QML, STARTUP_ERROR)

    def test_classic_config_loads_material3_and_keeps_the_config(self):
        gui, app = self._gui('classic')
        ElectrumGui._load_main_qml(gui)
        self.assertEqual([x['path'] for x in app.engine.loads], [MATERIAL3])
        self.assertEqual(self.config.GUI_QML_UI_STYLE, 'classic')
        self.assertEqual(self._stored(), 'classic')
        self.assertFalse(app._valid)

    def test_other_values_load_material3_and_keep_the_config(self):
        for value in ('material3-failed', 'foo'):
            with self.subTest(value=value):
                gui, app = self._gui(value)
                ElectrumGui._load_main_qml(gui)
                self.assertEqual([x['path'] for x in app.engine.loads], [MATERIAL3])
                self.assertEqual(self.config.GUI_QML_UI_STYLE, value)
                self.assertEqual(self._stored(), value)
                self.assertFalse(app._valid)

    def test_material3_loads_only_material3(self):
        gui, app = self._gui('material3')
        ElectrumGui._load_main_qml(gui)
        self.assertEqual([x['path'] for x in app.engine.loads], [MATERIAL3])
        self.assertEqual(self.config.GUI_QML_UI_STYLE, 'material3')
        self.assertFalse(app._valid)
        self.assertEqual(app.engine.objectCreated.disconnects, 0)

    def test_default_config_loads_material3(self):
        gui, app = self._gui(None)
        ElectrumGui._load_main_qml(gui)
        self.assertEqual([x['path'] for x in app.engine.loads], [MATERIAL3])

    def test_default_config_writes_no_style(self):
        gui, app = self._gui(None)
        ElectrumGui._load_main_qml(gui)
        self.assertIsNone(self.config.get('qml_ui_style'))
        self.assertIsNone(self._stored())

    def test_material3_failure_shows_the_startup_error(self):
        gui, app = self._gui('material3', fail=(MATERIAL3,))
        ElectrumGui._load_main_qml(gui)
        loads = app.engine.loads
        self.assertEqual([x['path'] for x in loads], [MATERIAL3, STARTUP_ERROR])
        self.assertEqual(self.config.GUI_QML_UI_STYLE, 'material3')
        self.assertTrue(app._valid)
        # before the second load: nothing persisted, the app is valid again, and objectCreated is connected
        # exactly once to the app's handler
        self.assertEqual(loads[1]['ui_style'], 'material3')
        self.assertTrue(loads[1]['valid'])
        self.assertEqual(loads[1]['slots'], [app.objectCreated])
        self.assertEqual(app.engine.objectCreated.disconnects, 1)

    def test_material3_failure_is_not_saved_to_disk(self):
        gui, app = self._gui('material3', fail=(MATERIAL3,))
        ElectrumGui._load_main_qml(gui)
        self.assertEqual(self._stored(), 'material3')

    def test_material3_failure_with_the_handler_already_disconnected(self):
        # ElectrumQmlApplication.objectCreated disconnects itself after its first call: the TypeError of the
        # disconnect is swallowed and the handler is connected once
        gui, app = self._gui('material3', fail=(MATERIAL3,), slot_connected=False)
        ElectrumGui._load_main_qml(gui)
        loads = app.engine.loads
        self.assertEqual([x['path'] for x in loads], [MATERIAL3, STARTUP_ERROR])
        self.assertEqual(self.config.GUI_QML_UI_STYLE, 'material3')
        self.assertTrue(app._valid)
        self.assertEqual(loads[1]['slots'], [app.objectCreated])
        self.assertEqual(app.engine.objectCreated.disconnects, 1)

    def test_material3_failure_with_the_real_handler_shows_the_startup_error(self):
        # the engine calls the real ElectrumQmlApplication.objectCreated: None for Material 3 (app invalid, bars
        # reset), then the startup error screen loads (app valid again, startup finished)
        gui, app = self._gui('classic', fail=(MATERIAL3,), real_slot=True)
        ElectrumGui._load_main_qml(gui)
        self.assertEqual([x['path'] for x in app.engine.loads], [MATERIAL3, STARTUP_ERROR])
        self.assertTrue(app._valid)
        self.assertEqual(app.appController.calls, ['resetSystemBarColors', 'startup_finished'])
        self.assertEqual(app.engine.objectCreated.slots, [])
        self.assertEqual(self._stored(), 'classic')

    def test_both_roots_fail_and_the_app_quits(self):
        # the startup error screen fails too: the app stays invalid (ElectrumGui.main returns at once), and the
        # classic GUI is not tried
        gui, app = self._gui('material3', fail=(MATERIAL3, STARTUP_ERROR), real_slot=True)
        ElectrumGui._load_main_qml(gui)
        self.assertEqual([x['path'] for x in app.engine.loads], [MATERIAL3, STARTUP_ERROR])
        self.assertFalse(app._valid)
        self.assertEqual(app.appController.calls, ['resetSystemBarColors', 'resetSystemBarColors'])
        self.assertEqual(self._stored(), 'material3')
