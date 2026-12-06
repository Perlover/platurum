"""Platurum (BR-458, track emu-harness): the probe of the emulator harness.

Lives in contrib/platurum/emulator/testkit/ (contrib/ is never packed: contrib/android/buildozer_qml.spec source.exclude_dirs).
Only `contrib/platurum/build-test-apk.sh x86_64 --emulator` copies it into its build clone as electrum/gui/qml/testkit/,
where electrum.gui.qml.install_build_extensions() finds it at app start (before the QGuiApplication exists).

At that moment it only appends one entry to electrum.plugin.hooks['init_qml'] (plan v1 P1, edit E2: the key may be
absent on a fresh config). run_hook('init_qml', app) calls start() once the app exists, before the main QML loads;
start() runs once per process (edit E3: qeapp.setPluginEnabled calls the hook again). It does nothing, and logs why,
unless ALL three gates hold, checked in this order (the pattern of BR-212, qeconfig._screenshot_mode):
  1. the raw config key `platurum_testkit` is exactly True (nothing else is asked when it is not);
  2. Android, and the running package is app.platurum.test.electrum (equality);
  3. util.is_android_debug_apk().
The probe never writes a text of the screen into a log (edit E6): its lines name the command and the outcome only.
"""

# Counted by the build scripts in the packed archive (edit E10): 0 in every build but the --emulator one.
TESTKIT_BUILD_MARKER = 'PLATURUM-TESTKIT-PROBE'

TEST_PACKAGE = 'app.platurum.test.electrum'
CONFIG_KEY = 'platurum_testkit'

_state = {'started': False, 'probe': None}


class _HookOwner:
    """the (plugin, function) pair run_hook expects: run_hook asks the plugin is_enabled() before calling"""

    def is_enabled(self):
        return True

    def __repr__(self):
        return 'testkit'


def install_build_extension():
    """called by electrum.gui.qml.install_build_extensions() at app start: register start() for init_qml, nothing else"""
    from electrum import plugin
    plugin.hooks.setdefault('init_qml', []).append((_HookOwner(), start))


def gate(config, logger) -> bool:
    """the three gates, in order; one log line per refusal. When the key is not exactly True no Android call is made.
    Returns whether the probe may start."""
    if config.get(CONFIG_KEY) is not True:
        logger.info(f'testkit refused: {CONFIG_KEY} is not True')
        return False
    from electrum import platform, util
    if not platform.is_android():
        logger.info('testkit refused: not Android')
        return False
    package = util.get_android_package_name()
    if package != TEST_PACKAGE:
        logger.info(f'testkit refused: package {package}')
        return False
    if not util.is_android_debug_apk():
        logger.info('testkit refused: not a debuggable build')
        return False
    return True


def start(app):
    """init_qml: once per process. Returns None (run_hook keeps a truthy result and asserts there is only one)."""
    if _state['started']:
        return None
    _state['started'] = True
    from electrum.logging import get_logger
    logger = get_logger(__name__)
    config = app.config.config
    if not gate(config, logger):
        return None
    import os
    # F12 (plan check), measured by V11: no QML disk cache in a probed run — set before the main QML loads
    os.environ['QML_DISABLE_DISK_CACHE'] = '1'
    from .probe import Probe
    _state['probe'] = Probe(app, os.path.join(config.electrum_path_root(), 'testkit'), logger)
    _state['probe'].start()
    logger.info('testkit on')
    return None
