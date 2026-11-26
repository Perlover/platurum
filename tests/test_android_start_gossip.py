"""Platurum, track trampoline-ui (BR-192, plan D1): on Android the app always finds payment routes itself (the map of
the network), whatever the config file says; the desktop and the command line read the file as before.

Behaviour: the real `run_electrum` script is loaded as a module and its real main() runs up to read_config(), which
the cell replaces to catch the options main() built (the order: the override is in place before the config exists).
Stand-ins only for what needs a phone: electrum.platform.is_android, util.is_android_debug_apk (jnius),
util.get_android_package_name (jnius), util.setup_thread_excepthook (a process-wide hook), and on the desktop legs the
plugins' command modules (Plugins). Loading the script changes the process (os.umask, a sys flag, sys.path): the cell
puts them back.

- TestAndroidStart: the app and its two background services (gossip catch-up, channel watch) over an old config file
  {"config_version": 3, "use_gossip": false} (a test build whose user turned trampoline on): the map setting is on; the
  setting cannot be turned off (the QML setter's path and set_key both refuse); the file is not rewritten by the start
  (its bytes) and keeps the user's false (a rollback to an older build finds it); a forced save of the app's config
  (another key) keeps use_gossip false in the file (E6); the daemon starts the map; the background catch-up gets
  scheduled; the network config of the channel watch has the map setting on.
- TestDesktopUnchanged: `run_electrum gui` and `run_electrum getconfig use_gossip` on the desktop: no override among the
  options, and over the same file the setting is off, as the user left it.
Expected values are literals (True / False, the file's bytes as written by the cell, 1 call).
"""
import contextlib
import importlib.machinery
import importlib.util
import json
import os
import sys
import types
from unittest import mock

from electrum import channel_watch, gossip_catch_up
from electrum.daemon import Daemon
from electrum.gossip_catch_up import BackgroundCatchUpManager
from electrum.simple_config import SimpleConfig

from . import ElectrumTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLD_CONFIG = '{"config_version": 3, "use_gossip": false}'


class _Captured(Exception):
    def __init__(self, options):
        self.options = options


def load_run_electrum():
    """the script as a module; what its top level changes in the process is put back"""
    umask = os.umask(0o022)
    os.umask(umask)
    flag = getattr(sys, '_ELECTRUM_RUNNING_VIA_RUNELECTRUM', None)
    path = list(sys.path)
    loader = importlib.machinery.SourceFileLoader('platurum_run_electrum_under_test', os.path.join(ROOT, 'run_electrum'))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    try:
        loader.exec_module(module)
    finally:
        os.umask(umask)
        if flag is None:
            sys.__dict__.pop('_ELECTRUM_RUNNING_VIA_RUNELECTRUM', None)
        else:
            sys._ELECTRUM_RUNNING_VIA_RUNELECTRUM = flag
        sys.path[:] = path
    return module


RUN_ELECTRUM = load_run_electrum()


class _Start(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        os.makedirs(self.electrum_path, exist_ok=True)
        self.config_path = os.path.join(self.electrum_path, 'config')
        with open(self.config_path, 'w', encoding='utf-8') as f:
            f.write(OLD_CONFIG)

    def file_bytes(self):
        with open(self.config_path, 'rb') as f:
            return f.read()

    def config_from(self, options):
        return SimpleConfig(dict(options, electrum_path=self.electrum_path))

    @contextlib.contextmanager
    def common(self, argv):
        with mock.patch.object(sys, 'argv', list(argv)), \
                mock.patch('electrum.util.setup_thread_excepthook'):
            yield


class TestAndroidStart(_Start):

    def options_of(self, service_argument):
        env = {} if service_argument is None else {'PYTHON_SERVICE_ARGUMENT': service_argument}
        with self.common(['run_electrum']), mock.patch.dict(os.environ, env), \
                mock.patch('electrum.platform.is_android', return_value=True), \
                mock.patch('electrum.util.is_android_debug_apk', return_value=False), \
                mock.patch('electrum.util.get_android_package_name', return_value='app.platurum.test.electrum'), \
                mock.patch.object(RUN_ELECTRUM, 'read_config', side_effect=lambda o: (_ for _ in ()).throw(_Captured(o))):
            if service_argument is None:
                os.environ.pop('PYTHON_SERVICE_ARGUMENT', None)
            with self.assertRaises(_Captured) as cm:
                RUN_ELECTRUM.main()
        return dict(cm.exception.options)

    def test_every_android_process_uses_the_map(self):
        for process, argument, cmd in (('app', None, 'gui'),
                                       ('gossip catch-up', gossip_catch_up.ANDROID_SERVICE_ARGUMENT,
                                        gossip_catch_up.CMD_NAME),
                                       ('channel watch', channel_watch.ANDROID_SERVICE_ARGUMENT, channel_watch.CMD_NAME)):
            with self.subTest(process=process):
                before = self.file_bytes()
                options = self.options_of(argument)
                self.assertEqual(cmd, options['cmd'])   # the leg ran the branch of that process
                self.assertIs(True, options.get('use_gossip'))
                with mock.patch('electrum.platform.is_android', return_value=True):
                    config = self.config_from(options)
                    self.assertIs(True, config.LIGHTNING_USE_GOSSIP)
                    self.assertIs(False, config.user_config['use_gossip'])   # the user's value, still read
                    # it cannot be turned off: the QML setter's path, and set_key
                    config.LIGHTNING_USE_GOSSIP = False
                    config.set_key('use_gossip', False, save=True)
                    self.assertIs(True, config.LIGHTNING_USE_GOSSIP)
                    self.assertEqual(before, self.file_bytes())   # the start did not rewrite the file
                    # what reads the setting
                    stub = types.SimpleNamespace(config=config, network=mock.Mock(), fx=mock.Mock(), logger=mock.Mock())
                    Daemon.start_network(stub)
                    self.assertEqual(1, stub.network.start_gossip.call_count)
                    self.assertIs(True, channel_watch.make_network_config(config).LIGHTNING_USE_GOSSIP)
                    job_service = mock.Mock()
                    manager = BackgroundCatchUpManager(config, job_service=job_service, context=object())
                    manager.LOCK_TIMEOUT = 0.3
                    manager.on_app_start()
                    manager.lock.release()
                    self.assertEqual(1, job_service.schedule.call_count)
                    job_service.cancel.assert_not_called()
                    if process == 'app':
                        # E6: a real save of the app's config keeps the user's false in the file
                        config.set_key('platurum_test_marker', 1, save=True)
                        with open(self.config_path, encoding='utf-8') as f:
                            saved = json.load(f)
                        self.assertEqual(1, saved['platurum_test_marker'])
                        self.assertIs(False, saved['use_gossip'])
                        with open(self.config_path, 'w', encoding='utf-8') as f:
                            f.write(OLD_CONFIG)


class TestDesktopUnchanged(_Start):

    def options_of(self, argv):
        calls = []

        def read_config(options):
            calls.append(dict(options))
            if len(calls) == 1:   # the first parse, to load the plugins' commands
                return self.config_from(options)
            raise _Captured(options)
        with self.common(argv), mock.patch('electrum.platform.is_android', return_value=False), \
                mock.patch.object(RUN_ELECTRUM, 'Plugins'), \
                mock.patch.object(RUN_ELECTRUM, 'read_config', side_effect=read_config):
            with self.assertRaises(_Captured) as cm:
                RUN_ELECTRUM.main()
        self.assertEqual(2, len(calls))
        return dict(cm.exception.options)

    def test_desktop_and_command_line_read_the_file(self):
        for argv, cmd in ((['run_electrum', 'gui'], 'gui'), (['run_electrum', 'getconfig', 'use_gossip'], 'getconfig')):
            with self.subTest(argv=argv):
                options = self.options_of(argv)
                self.assertEqual(cmd, options['cmd'])
                self.assertNotIn('use_gossip', options)
                with mock.patch('electrum.platform.is_android', return_value=False):
                    self.assertIs(False, self.config_from(options).LIGHTNING_USE_GOSSIP)
