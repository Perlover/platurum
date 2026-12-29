"""Platurum, track trampoline-ui (BR-192, plan D1): on Android the app always finds payment routes itself (the map of
the network), whatever the config file says; so does the same app on a computer; its other guis and the command line read
the file as before.

Behaviour: the real `run_electrum` script is loaded as a module and its real main() runs. On Android it runs with its
real read_config() over the cell's data directory (ELECTRUMDIR, as a phone's data directory) and is stopped at its
first step past the config that changes the whole process: set_language (the app) or the chain made the network (the
services; SimpleConfig.get_selected_chain, replaced only once the config is read - SimpleConfig calls it too, to find
its directory). So whatever main() does with the config up to there is measured; what the rest of the start does with
the file (handle_cmd: the daemon, the GUI) is NOT measured here - only on the device (the config's sha before and after
a start). On the desktop legs read_config() is replaced to catch the options main() built.
Stand-ins only for what needs a phone: electrum.platform.is_android, util.is_android_debug_apk (jnius),
util.get_android_package_name (jnius), util.setup_thread_excepthook (a process-wide hook), and on the desktop legs the
plugins' command modules (Plugins). Loading the script changes the process (os.umask, a sys flag, sys.path): the cell
puts them back.

- TestAndroidStart: the app and its two background services (gossip catch-up, channel watch) over an old config file
  {"config_version": 3, "use_gossip": false} (a test build whose user turned trampoline on): the leg ran the branch of
  that process and came to that process's stop; the config main() read has the map setting on and the user's false
  still read; the file is not rewritten by the start (its bytes); the setting cannot be turned off
  (the QML setter's path and set_key both refuse) and the file keeps the user's false (a rollback to an older build
  finds it); a forced save of the app's config (another key) keeps use_gossip false in the file (E6); the daemon starts
  the map; the background catch-up gets scheduled; the network config of the channel watch has the map setting on.
- TestDesktop: over the same file, `run_electrum gui` has the override, too (Material 3 is the default there, and a gui
  saved in the file wins over the default); `gui -g text` and `getconfig use_gossip` have none, and the setting is off, as
  the user left it.
Expected values are literals (True / False, the file's bytes as written by the cell, 1 call, the stops' names).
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
# BR-248: the old install accepted the terms of use (version 1) and has a wallet (_Start.setUp), as one that ran catch-ups
OLD_CONFIG = '{"config_version": 3, "use_gossip": false, "platurum_terms_of_use_accepted": 1}'


class _Captured(Exception):
    def __init__(self, options):
        self.options = options


class _Stopped(Exception):
    """main() came to the cell's stop; its argument says which"""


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
        self.write_old_config()
        os.makedirs(os.path.join(self.electrum_path, 'wallets'))
        with open(os.path.join(self.electrum_path, 'wallets', 'default_wallet'), 'wb') as f:
            f.write(b'a wallet')

    def write_old_config(self):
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

    def start(self, service_argument):
        """main() of that process with its real read_config(), stopped at its first step past the config that changes
        the whole process (the docblock); returns the options main() built, the config it read and where it stopped"""
        env = {'ELECTRUMDIR': self.electrum_path}
        if service_argument is not None:
            env['PYTHON_SERVICE_ARGUMENT'] = service_argument
        read, seen = RUN_ELECTRUM.read_config, {}
        with contextlib.ExitStack() as stack:
            def read_config(options):
                seen['options'] = dict(options)
                seen['config'] = read(options)
                stack.enter_context(mock.patch.object(SimpleConfig, 'get_selected_chain',
                                                      side_effect=_Stopped('chain')))
                return seen['config']
            for patch in (self.common(['run_electrum']), mock.patch.dict(os.environ, env),
                          mock.patch('electrum.platform.is_android', return_value=True),
                          mock.patch('electrum.util.is_android_debug_apk', return_value=False),
                          mock.patch('electrum.util.get_android_package_name', return_value='app.platurum.test.electrum'),
                          mock.patch.object(RUN_ELECTRUM, 'read_config', side_effect=read_config),
                          mock.patch.object(RUN_ELECTRUM, 'set_language', side_effect=_Stopped('language'))):
                stack.enter_context(patch)
            if service_argument is None:
                os.environ.pop('PYTHON_SERVICE_ARGUMENT', None)
            with self.assertRaises(_Stopped) as cm:
                RUN_ELECTRUM.main()
        return seen['options'], seen['config'], cm.exception.args[0]

    def test_every_android_process_uses_the_map(self):
        for process, argument, cmd, stop in (('app', None, 'gui', 'language'),
                                             ('gossip catch-up', gossip_catch_up.ANDROID_SERVICE_ARGUMENT,
                                              gossip_catch_up.CMD_NAME, 'chain'),
                                             ('channel watch', channel_watch.ANDROID_SERVICE_ARGUMENT,
                                              channel_watch.CMD_NAME, 'chain')):
            with self.subTest(process=process):
                self.write_old_config()   # each leg starts from the old file, whatever the leg before it did
                before = self.file_bytes()
                options, config, stopped = self.start(argument)
                self.assertEqual((cmd, stop), (options['cmd'], stopped))   # the leg ran that process's branch
                self.assertEqual(before, self.file_bytes())   # main() up to there did not rewrite the file
                self.assertIs(True, options.get('use_gossip'))
                with mock.patch('electrum.platform.is_android', return_value=True):
                    self.assertIs(True, config.LIGHTNING_USE_GOSSIP)
                    self.assertIs(False, config.user_config['use_gossip'])   # the user's value, still read
                    # it cannot be turned off: the QML setter's path, and set_key
                    config.LIGHTNING_USE_GOSSIP = False
                    config.set_key('use_gossip', False, save=True)
                    self.assertIs(True, config.LIGHTNING_USE_GOSSIP)
                    self.assertEqual(before, self.file_bytes())   # the refused writes did not write it either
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


class TestDesktop(_Start):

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

    def test_the_app_uses_the_map_and_the_others_read_the_file(self):
        saved_text = OLD_CONFIG.replace('{', '{"gui": "text", ', 1)
        for argv, cmd, content, forced in ((['gui'], 'gui', OLD_CONFIG, True),
                                           ([], 'gui', OLD_CONFIG, True),
                                           (['gui', '-g', 'qml'], 'gui', saved_text, True),
                                           (['gui'], 'gui', saved_text, False),
                                           (['gui', '-g', 'text'], 'gui', OLD_CONFIG, False),
                                           (['getconfig', 'use_gossip'], 'getconfig', OLD_CONFIG, False),
                                           (['daemon'], 'daemon', OLD_CONFIG, False)):
            with self.subTest(argv=argv, content=content):
                with open(self.config_path, 'w', encoding='utf-8') as f:
                    f.write(content)
                options = self.options_of(['run_electrum', *argv])
                self.assertEqual(cmd, options['cmd'])
                self.assertEqual({'use_gossip': True} if forced else {},
                                 {k: v for k, v in options.items() if k == 'use_gossip'})
                with mock.patch('electrum.platform.is_android', return_value=False):
                    config = self.config_from(options)
                    self.assertIs(forced, config.LIGHTNING_USE_GOSSIP)
                    self.assertIs(False, config.user_config['use_gossip'])
                self.assertEqual(content.encode(), self.file_bytes())
