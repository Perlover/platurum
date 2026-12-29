"""Platurum: the program on a computer keeps its files in a directory of its own (~/.platurum; "Platurum" in the
application data of Windows), and never touches the one of an Electrum installed beside it (~/.electrum).

Behaviour. TestUserDir calls electrum.util.user_dir(). The other classes start the real `run_electrum` script in a
process of its own, with a temporary HOME and an environment made from nothing, and look at the files.

What sees an access to ~/.electrum:
- a hook of the interpreter (sys.addaudithook, put into every process started here by a sitecustomize module) writes down
  each audit event that names a path in it: files opened, listed, made, renamed or removed, databases (sqlite3.connect),
  sockets (socket.connect, socket.bind). os.stat and os.lstat raise no audit event, so they are wrapped to write the same
  line: os.path.exists of a path in it is seen too. What Qt does by itself is not seen, nor what sqlite does after the
  connect;
- inotify, on every directory of it: whatever process or library opens, reads, lists or changes a file there. It does not
  see stat;
- the names, the bytes, the modes and the times of its files, before and after.
Both instruments are shown to see an access (TestInstruments, and the neighbour in TestTwoDaemons).

The Electrum beside it is a directory with settings and wallets, and in TestTwoDaemons a daemon of this same code pointed
at ~/.electrum with -D: the genuine program is not in the image the tests run in.
Not measured here: Windows and macOS themselves (only the branches of user_dir), the AppArmor profile, and the files that
appear only with a live server (its certificate, recent_servers): there is no network where the tests run.
"""
import json
import ntpath
import os
import posixpath
import shutil
import signal
import stat
import subprocess
import time
import types
import unittest
from unittest import mock

from electrum import util

from .program_run import Inotify, ProgramRun, ROOT, picture


class TestUserDir(unittest.TestCase):
    """the rule itself; the expected values are literals"""

    def user_dir(self, name, environ, join) -> str | None:
        # The module sees an `os` with these three things only: a rule that looked whether some directory exists (a
        # guess from an old ~/.electrum) would raise AttributeError here.
        fake_os = types.SimpleNamespace(name=name, environ=environ, path=types.SimpleNamespace(join=join))
        with mock.patch('electrum.util.os', fake_os), mock.patch('electrum.platform.is_android', return_value=False):
            return util.user_dir()

    def test_linux_and_macos(self):
        self.assertEqual('/home/user/.platurum', self.user_dir('posix', {'HOME': '/home/user'}, posixpath.join))

    def test_windows(self):
        roaming, local = r'C:\Users\u\AppData\Roaming', r'C:\Users\u\AppData\Local'
        self.assertEqual(r'C:\Users\u\AppData\Roaming\Platurum',
                         self.user_dir('nt', {'APPDATA': roaming, 'LOCALAPPDATA': local}, ntpath.join))
        self.assertEqual(r'C:\Users\u\AppData\Local\Platurum',
                         self.user_dir('nt', {'LOCALAPPDATA': local}, ntpath.join))
        self.assertIsNone(self.user_dir('nt', {}, ntpath.join))

    def test_electrumdir_wins(self):
        for name, join in (('posix', posixpath.join), ('nt', ntpath.join)):
            with self.subTest(name):
                self.assertEqual('/somewhere/else', self.user_dir(
                    name, {'ELECTRUMDIR': '/somewhere/else', 'HOME': '/home/user', 'APPDATA': r'C:\R'}, join))

    def test_android_keeps_the_directory_of_its_package(self):
        # the app, and its two services in processes of their own (electrum/gossip_catch_up.py, electrum/channel_watch.py):
        # one that looked elsewhere would find no wallet and check nothing, without a word
        files_dir = types.SimpleNamespace(getPath=lambda: '/data/user/0/app.example/files')
        context = types.SimpleNamespace(getFilesDir=lambda: files_dir)
        for service in (None, 'gossip_catch_up', 'channel_watch'):
            environ = {'ANDROID_DATA': '/data', 'HOME': '/data/user/0/app.example'}
            if service:
                environ['PYTHON_SERVICE_ARGUMENT'] = service
            with self.subTest(service), mock.patch.dict(os.environ, environ, clear=True), \
                    mock.patch('electrum.util.get_android_context', return_value=context):
                self.assertEqual('/data/user/0/app.example/files/data', util.user_dir())


class TestInstruments(ProgramRun):
    """the two instruments see an access where there is one: the other cells lean on their silence"""

    def test_both_see_the_command_line_and_the_daemon(self):
        self.make_electrum()
        watch = Inotify(self.theirs)
        self.addCleanup(watch.close)
        self.assertEqual([], watch.events())
        config = os.path.join(self.theirs, 'regtest', 'config')

        self.run_electrum('--regtest', '--offline', '-D', self.theirs, 'getconfig', 'rpcuser')
        self.assertIn(f"open {config!r}", self.accesses_seen())
        self.assertIn(f"os.stat {self.theirs!r}", self.accesses_seen())
        self.assertIn('config', [name for _mask, name in watch.events()])

        daemon = self.new_accesses('daemon')
        self.start_daemon('--regtest', '--offline', '-D', self.theirs, accesses=daemon)
        sock = os.path.join(self.theirs, 'regtest', 'daemon_rpc_socket')
        # bound by the forked process, which has no standard streams any more
        self.assertIn(f"socket.bind {sock!r}", self.accesses_seen(daemon))
        self.assertIn('daemon_rpc_socket', [name for _mask, name in watch.events()])


class TestOwnDirectory(ProgramRun):

    def test_clean_system(self):
        self.run_electrum('--regtest', '--offline', 'create')
        self.assertEqual(['.platurum'], os.listdir(self.home))
        self.assertTrue(os.path.isfile(os.path.join(self.own, 'regtest', 'wallets', 'default_wallet')))
        self.assertEqual([], self.accesses_seen())

    def test_beside_electrum(self):
        self.make_electrum()
        with self.electrum_is_left_alone():
            # the main network, and one more
            self.run_electrum('--offline', 'setconfig', 'rpcuser', 'ours')
            self.run_electrum('--testnet', '--offline', 'setconfig', 'rpcuser', 'ours')
            self.assertEqual('ours', self.own_config('')['rpcuser'])
            self.assertEqual('ours', self.own_config('testnet')['rpcuser'])
            # Electrum's setting is not seen: "theirs" there, not set here
            self.assertNotIn('theirs', self.run_electrum('--regtest', '--offline', 'getconfig', 'rpcuser'))
            self.run_electrum('--regtest', '--offline', 'setconfig', 'use_gossip', 'true')
            self.run_electrum('--regtest', '--offline', 'create')
            # a daemon with its network (no --offline: only then are the files below made)
            self.start_daemon('--regtest')
            self.run_electrum('--regtest', 'load_wallet')
            regtest = os.path.join(self.own, 'regtest')
            of_the_network = {'blockchain_headers', 'certs', 'forks', 'gossip_db'}
            self.wait_for(f'{of_the_network} in {regtest}', lambda: of_the_network <= set(os.listdir(regtest)))
            wallets = json.loads(self.run_electrum('--regtest', 'list_wallets'))
            self.assertEqual([os.path.join(regtest, 'wallets', 'default_wallet')], [w['path'] for w in wallets])
            self.run_electrum('--regtest', 'stop')
        self.assertEqual({'.platurum', '.electrum'}, set(os.listdir(self.home)))

    def test_modes(self):
        """what comes out of two layers together: the umask of run_electrum and the modes make_dir and the log ask for.
        One of them alone gives the same, so a cell that stays green does not show that both are there."""
        self.run_electrum('--regtest', '--offline', 'setconfig', 'log_to_file', 'true')
        self.run_electrum('--regtest', '--offline', 'create')
        self.start_daemon('--regtest', '--offline')
        self.assertEqual(['.platurum'], os.listdir(self.home))
        modes = {name: mode for name, (mode, _time, _content) in picture(self.own).items()}
        directories = {name for name, mode in modes.items() if stat.S_ISDIR(mode)}
        self.assertEqual({'.', 'regtest', 'regtest/wallets', 'regtest/logs', 'regtest/cache', 'regtest/plugins'},
                         directories)
        self.assertLessEqual({'regtest/config', 'regtest/daemon', 'regtest/wallets/default_wallet'}, set(modes))
        for name, mode in modes.items():
            with self.subTest(name):
                if name in directories:
                    self.assertEqual(0o700, stat.S_IMODE(mode))
                else:
                    self.assertEqual(0, stat.S_IMODE(mode) & 0o077)


class TestTwoDaemons(ProgramRun):

    def wallets_of(self, *args, accesses=None) -> list:
        """the answer of a living daemon, asked over its socket"""
        answer = self.run_electrum('--regtest', *args, 'list_wallets', accesses=accesses)
        return [w['path'] for w in json.loads(answer)]

    def test_neither_finds_nor_stops_the_other(self):
        neighbour = self.new_accesses('neighbour')
        to_them = ('-D', self.theirs)
        os.mkdir(self.theirs, 0o700)
        for args, accesses in (((), None), (to_them, neighbour)):
            self.run_electrum('--regtest', '--offline', *args, 'create', accesses=accesses)
        ours_path = os.path.join(self.own, 'regtest', 'wallets', 'default_wallet')
        their_path = os.path.join(self.theirs, 'regtest', 'wallets', 'default_wallet')

        self.start_daemon('--regtest', '--offline', *to_them, accesses=neighbour)
        self.run_electrum('--regtest', *to_them, 'load_wallet', accesses=neighbour)
        # theirs runs, ours does not: ours is not found, and `stop` has nothing to stop
        self.assertIn('Daemon not running', self.run_electrum('--regtest', 'stop', code=1))
        self.start_daemon('--regtest', '--offline')
        self.assertEqual([], self.wallets_of())
        self.run_electrum('--regtest', 'load_wallet')
        self.assertEqual([ours_path], self.wallets_of())
        self.assertEqual([their_path], self.wallets_of(*to_them, accesses=neighbour))

        self.run_electrum('--regtest', 'stop')
        self.assertIn('Daemon not running', self.run_electrum('--regtest', 'list_wallets', code=1))
        self.assertEqual([their_path], self.wallets_of(*to_them, accesses=neighbour))

        self.start_daemon('--regtest', '--offline')
        self.run_electrum('--regtest', *to_them, 'stop', accesses=neighbour)
        self.assertIn('Daemon not running',
                      self.run_electrum('--regtest', *to_them, 'list_wallets', accesses=neighbour, code=1))
        self.assertEqual([], self.wallets_of())

        self.assertEqual([], self.accesses_seen())
        their_socket = os.path.join(self.theirs, 'regtest', 'daemon_rpc_socket')
        self.assertIn(f'socket.connect {their_socket!r}', self.accesses_seen(neighbour))


class TestChosenDirectory(ProgramRun):
    """-D, ELECTRUMDIR and -P work as before; nothing appears in the home directory"""

    SET = ('--regtest', '--offline', 'setconfig', 'rpcuser', 'chosen')

    def assert_only_in(self, datadir):
        with open(os.path.join(datadir, 'regtest', 'config')) as f:
            self.assertEqual('chosen', json.load(f)['rpcuser'])
        self.assertEqual([], os.listdir(self.home))

    def test_option_and_variable(self):
        by_option, by_variable = os.path.join(self.top, 'by-option'), os.path.join(self.top, 'by-variable')
        self.run_electrum('-D', by_option, *self.SET, env={'ELECTRUMDIR': by_variable})
        self.assert_only_in(by_option)
        self.assertFalse(os.path.exists(by_variable))
        self.run_electrum(*self.SET, env={'ELECTRUMDIR': by_variable})
        self.assert_only_in(by_variable)

    def portable(self, *files) -> str:
        """`run_electrum -P` of a copy of the script with these files beside it, started from another directory"""
        folder = os.path.join(self.top, 'program')
        os.mkdir(folder)
        for name in ('run_electrum', *files):
            shutil.copy(os.path.join(ROOT, name), folder)
        self.run_electrum('-P', *self.SET, script=os.path.join(folder, 'run_electrum'), cwd=self.elsewhere,
                          env={'PYTHONPATH': os.pathsep.join([self.probe, ROOT])})
        return folder

    def test_portable_from_the_sources(self):
        folder = self.portable('electrum.desktop')
        self.assert_only_in(os.path.join(folder, 'platurum_data'))
        self.assertEqual([], os.listdir(self.elsewhere))

    def test_portable_from_a_package(self):
        folder = self.portable()
        self.assert_only_in(os.path.join(self.elsewhere, 'platurum_data'))
        self.assertEqual(['run_electrum'], os.listdir(folder))


class TestGui(ProgramRun):

    def test_qml(self):
        self.make_electrum()
        with self.electrum_is_left_alone():
            self.run_electrum('--regtest', '--offline', 'setconfig', 'log_to_file', 'true')
            process, said = self.start_gui('-v', '--regtest', 'gui', '-g', 'qml')

            def in_main_loop():
                with open(said, errors='replace') as f:
                    return 'Entering main loop' in f.read()
            self.wait_for_gui(process, said, 'its main loop', in_main_loop)
            regtest = os.path.join(self.own, 'regtest')
            self.assertLessEqual({'config', 'daemon', 'daemon_rpc_socket', 'logs', 'blockchain_headers', 'certs', 'forks'},
                                 set(os.listdir(regtest)))
            self.assertEqual(1, len(os.listdir(os.path.join(regtest, 'logs'))))
            process.send_signal(signal.SIGINT)
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        # Qt keeps the compiled QML in the cache of the user, under the name of the program: nothing of the person's
        self.assertEqual({'.platurum', '.electrum', '.cache'}, set(os.listdir(self.home)))
        self.assertEqual(['Platurum'], os.listdir(os.path.join(self.home, '.cache')))
        self.assertEqual(['qmlcache'], os.listdir(os.path.join(self.home, '.cache', 'Platurum')))

    def test_default(self):
        """no -g: the GUI a computer starts by itself"""
        self.make_electrum()
        with self.electrum_is_left_alone():
            process, said = self.start_gui('--regtest', 'gui')
            sock = os.path.join(self.own, 'regtest', 'daemon_rpc_socket')
            self.wait_for_gui(process, said, sock, lambda: os.path.exists(sock))
            time.sleep(3)  # past the socket the GUI still starts; what it opens then is looked at too
            self.assertIsNone(process.poll())
            process.kill()
            process.wait()
        self.assertEqual({'.platurum', '.electrum', '.cache'}, set(os.listdir(self.home)))
