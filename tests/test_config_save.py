"""Platurum, track save-edges (BR-694): saving the config file - a kill or a power cut at any step leaves the whole old or
the whole new file.

Behaviour, the real SimpleConfig (and the real Network) over a real folder:
- TestKill (C1): a child process is killed (SIGKILL) before every single line of save_user_config; what it leaves is read
  by this process. The cell sees to it that the temporary file was met absent, empty and whole.
- TestPowerCut (C1): the model of a disk of disk_model.py (a second implementation of the rules, no power is cut).
- TestFile (C2): the rights 0600, a symlink, a full disk, a folder that is gone, two threads, the leftovers of killed saves.
- TestReading (C5): a config file that cannot be read is an error, never "no config" and never "damaged".
- TestSetParameters (C3): the choice of the proxy and the server is one save with the folder synced; a kill before it
  leaves the old choice whole.
Expected values: written by hand.
"""
import builtins
import errno
import json
import os
import signal
import stat
import subprocess
import sys
import textwrap
import threading
from unittest import mock

import electrum.network
from electrum import simple_config
from electrum.interface import ServerAddr
from electrum.network import Network, ProxySettings
from electrum.simple_config import SimpleConfig, ConfigFileDamaged, read_user_config

from . import ElectrumTestCase
from .disk_model import DiskModel

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Config(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.electrum_path, 'config')
        self.tmp = f'config.tmp.{os.getpid()}'

    def new_config(self, **options) -> SimpleConfig:
        return SimpleConfig(dict(options, electrum_path=self.electrum_path))

    def write(self, data: bytes) -> None:
        with open(self.path, 'wb') as f:
            f.write(data)

    def bytes(self) -> bytes:
        with open(self.path, 'rb') as f:
            return f.read()

    def on_disk(self) -> dict:
        return json.loads(self.bytes())


# a child per line: forked before the save, it traces save_user_config and kills itself before the k-th line it runs
_KILLED_AT_EVERY_LINE = textwrap.dedent(r'''
    import json, os, signal, sys
    folder = sys.argv[1]
    from electrum.simple_config import SimpleConfig
    path = os.path.join(folder, 'config')
    old = json.dumps({'config_version': 3, 'big': 'o' * 40_000}).encode()
    code = SimpleConfig.save_user_config.__code__
    out = []
    for k in range(1, 200):
        for name in os.listdir(folder):
            if name.startswith('config'):
                os.unlink(os.path.join(folder, name))
        with open(path, 'wb') as f:
            f.write(old)
        pid = os.fork()
        if pid == 0:
            config = SimpleConfig({'electrum_path': folder})
            count = 0
            def on_line(frame, event, arg):
                global count
                if event == 'line':
                    count += 1
                    if count == k:
                        os.kill(os.getpid(), signal.SIGKILL)
                return on_line
            sys.settrace(lambda frame, event, arg: on_line if frame.f_code is code else None)
            config.set_key('big', 'n' * 40_000)
            sys.settrace(None)
            os._exit(0)
        status = os.waitpid(pid, 0)[1]
        with open(path, 'rb') as f:
            data = f.read()
        try:
            left = json.loads(data).get('big', '')[:1]
        except ValueError:
            left = f'NOT A CONFIG, {len(data)} bytes'
        tmp = os.path.join(folder, f'config.tmp.{pid}')
        out.append([os.WTERMSIG(status) if os.WIFSIGNALED(status) else 0, left,
                    os.path.getsize(tmp) if os.path.exists(tmp) else None])
        if not os.WIFSIGNALED(status):
            break
    print('JSON ' + json.dumps(out))
''')


class TestKill(_Config):

    def test_killed_before_every_line(self):  # C1
        proc = subprocess.run([sys.executable, '-c', _KILLED_AT_EVERY_LINE, self.electrum_path], cwd=ROOT,
                              capture_output=True, text=True, timeout=120)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        self.assertTrue(lines, proc.stderr[-2000:])
        steps = json.loads(lines[-1][5:])
        killed, (last_signal, last_left, last_tmp) = steps[:-1], steps[-1]
        self.assertEqual((0, 'n', None), (last_signal, last_left, last_tmp))   # the save that nobody killed
        self.assertEqual({signal.SIGKILL.value}, {s for s, _left, _tmp in killed})
        lefts = [left for _s, left, _tmp in killed]
        self.assertEqual({'o', 'n'}, set(lefts), steps)   # whole old or whole new, and both were seen
        self.assertEqual(sorted(lefts, reverse=True), lefts)   # old, then new: never back
        sizes = {t for _s, _left, t in killed}   # of the temporary file: absent, empty and whole were all met
        self.assertEqual({None, 0, max(t or 0 for t in sizes)}, sizes, steps)
        self.assertGreater(max(t or 0 for t in sizes), 40_000)


class TestPowerCut(_Config):

    def saved(self, *, first: bool, **kwargs):
        if not first:
            self.write(b'{"config_version": 3, "a": "old"}')
        config = self.new_config()
        config.set_key('a', 'new', save=False)
        model = DiskModel(self.electrum_path, 'config')
        self.addCleanup(model.close)
        with model.watch():
            config.save_user_config(**kwargs)
        return model

    def test_whole_old_or_whole_new(self):  # C1
        for first, old in ((True, None), (False, b'{"config_version": 3, "a": "old"}')):
            with self.subTest(first=first):
                model = self.saved(first=first)
                self.assertEqual([('fsync', self.tmp), ('replace', self.tmp, 'config')], model.events)
                new = self.bytes()
                self.assertEqual({'config_version': 3, 'a': 'new'}, json.loads(new))
                for outcome in model.outcomes:
                    self.assertLessEqual(outcome, {old, new})
                self.assertEqual({old, new}, model.outcomes[-1])   # known: without the folder's sync the old may return

    def test_with_the_folder_synced_the_new_one_stays(self):  # C1, C3
        model = self.saved(first=False, sync_folder=True)
        self.assertEqual([('fsync', self.tmp), ('replace', self.tmp, 'config'), ('fsync folder',)], model.events)
        self.assertEqual({self.bytes()}, model.outcomes[-1])


class TestFile(_Config):

    def rights(self, path) -> int:
        return stat.S_IMODE(os.stat(path).st_mode)

    def test_rights_whatever_the_umask_and_the_old_file(self):  # C2
        umask = os.umask(0)
        self.addCleanup(os.umask, umask)
        for old_rights in (None, 0o644):
            with self.subTest(old_rights=old_rights):
                if old_rights is not None:
                    os.chmod(self.path, old_rights)
                seen = []
                real = os.fsync
                with mock.patch('os.fsync', lambda fd: (seen.append(stat.S_IMODE(os.fstat(fd).st_mode)), real(fd))):
                    self.new_config().set_key('a', 1)
                self.assertEqual([0o600], seen)   # the temporary file too
                self.assertEqual(0o600, self.rights(self.path))

    def test_a_symlink_stays_one(self):  # C2
        elsewhere = os.path.join(self.unittest_base_path, 'elsewhere')
        os.mkdir(elsewhere)
        target = os.path.join(elsewhere, 'my_config')
        with open(target, 'w') as f:
            f.write('{"config_version": 3, "a": 1}')
        os.symlink(target, self.path)
        self.new_config().set_key('a', 2)
        self.assertEqual(target, os.readlink(self.path))
        with open(target) as f:
            self.assertEqual({'config_version': 3, 'a': 2}, json.load(f))
        self.assertEqual(['my_config'], os.listdir(elsewhere))

    def test_a_full_disk_keeps_the_old_config(self):  # C2
        self.write(b'{"config_version": 3, "a": "old"}')
        config = self.new_config()
        with mock.patch('os.fsync', side_effect=OSError(errno.ENOSPC, 'No space left on device')):
            with self.assertRaisesRegex(OSError, 'No space left on device'):
                config.set_key('a', 'new')
        self.assertEqual(b'{"config_version": 3, "a": "old"}', self.bytes())
        self.assertEqual([], [n for n in os.listdir(self.electrum_path) if '.tmp.' in n])

    def test_a_data_folder_that_is_gone_is_no_error(self):  # C2: as before
        config = self.new_config()
        os.rmdir(self.electrum_path)
        config.set_key('a', 1)
        self.assertFalse(os.path.exists(self.electrum_path))
        os.mkdir(self.electrum_path)   # (for the tear down)

    def test_a_folder_that_cannot_be_synced_is_one_warning(self):
        config = self.new_config()
        with mock.patch.object(simple_config, 'fsync_dir', side_effect=OSError(errno.EINVAL, 'not here')), \
                self.assertLogs('electrum.simple_config.SimpleConfig', level='WARNING') as logs:
            for i in (1, 2):
                config.set_key('a', i, save=False)
                config.save_user_config(sync_folder=True)
                self.assertEqual(i, self.on_disk()['a'])
        self.assertEqual([f"cannot sync the folder {os.path.realpath(self.electrum_path)}: OSError(22, 'not here')"],
                         [r.getMessage() for r in logs.records])

    def test_two_threads(self):  # C2
        config = self.new_config()
        errors, torn = [], []
        done = threading.Event()

        def save(name):
            try:
                for i in range(50):
                    config.set_key(f'{name}{i}', i)
            except Exception as e:
                errors.append(repr(e))

        def read():
            while not done.is_set():
                try:
                    read_user_config(self.electrum_path)
                except ValueError as e:
                    torn.append(repr(e))
        config.set_key('first', 1)
        reader = threading.Thread(target=read)
        reader.start()
        threads = [threading.Thread(target=save, args=(name,)) for name in ('x', 'y')]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        done.set()
        reader.join()
        self.assertEqual(([], []), (errors, torn))
        expected = {'config_version': 3, 'first': 1}
        expected.update({f'{name}{i}': i for name in ('x', 'y') for i in range(50)})
        self.assertEqual(expected, self.on_disk())

    def test_leftovers_of_killed_saves_are_removed(self):  # C2
        config = self.new_config()
        config.set_key('a', 1)
        other = [f'config.tmp.{os.getpid() + 1}', 'config.tmp.7']
        kept = [self.tmp, 'config.tmp.x', 'config.tmp.', 'config.damaged.1', 'my_config.tmp.7']
        for name in other + kept:
            with open(os.path.join(self.electrum_path, name), 'w') as f:
                f.write('{')
        config.remove_leftovers_of_killed_saves()
        self.assertEqual(sorted(kept + ['config']), sorted(os.listdir(self.electrum_path)))

    def test_a_process_that_forgets_its_changes_writes_nothing(self):
        config = self.new_config(forget_config=True)
        self.assertTrue(config.CONFIG_FORGET_CHANGES)
        config.save_user_config(sync_folder=True)
        self.assertEqual([], os.listdir(self.electrum_path))


class TestReading(_Config):

    def assert_an_error_but_no_damage(self):
        with self.assertRaises(ValueError) as cm:
            self.new_config()
        self.assertNotIsInstance(cm.exception, ConfigFileDamaged)

    def test_no_file_is_no_config(self):
        self.assertEqual({}, read_user_config(self.electrum_path))
        self.assertEqual({}, read_user_config(os.path.join(self.electrum_path, 'absent')))
        self.assertEqual({}, read_user_config(None))

    def test_no_permission(self):  # C5
        if os.geteuid() == 0:
            self.skipTest("root reads everything")
        self.write(b'{"config_version": 3}')
        for path in (self.path, self.electrum_path):
            with self.subTest(path=path):
                rights = self.rights(path)
                os.chmod(path, 0)
                try:
                    self.assert_an_error_but_no_damage()
                finally:
                    os.chmod(path, rights)
                self.assertEqual(['config'], os.listdir(self.electrum_path))

    rights = TestFile.rights

    def test_errors_that_say_nothing_of_the_content(self):  # C5, check V8
        self.write(b'{"config_version": 3}')
        real = builtins.open

        def eio(path, *args, **kwargs):
            if path == self.path:
                raise OSError(errno.EIO, 'Input/output error')
            return real(path, *args, **kwargs)
        for name, patch in (('EIO', mock.patch('builtins.open', eio)),
                            ('no memory', mock.patch.object(simple_config.json, 'loads', side_effect=MemoryError()))):
            with self.subTest(name), patch:
                self.assert_an_error_but_no_damage()

    def test_damaged(self):  # C4
        for name, data in DAMAGED.items():
            with self.subTest(name):
                self.write(data)
                with self.assertRaises(ConfigFileDamaged) as cm:
                    self.new_config()
                self.assertEqual(self.electrum_path, cm.exception.folder)


DAMAGED = {
    'empty': b'',
    'cut': b'{\n    "auto_connect": true,\n    "proxy": "socks5:loc',
    'zeros': bytes(300),
    'not UTF-8': b'{"a": "\xff\xfe"}',
    'a list': b'[1, 2]',
}


class TestSetParameters(_Config):

    PROXY = {'enabled': True, 'mode': 'socks5', 'host': 'localhost', 'port': '9050',
             'user': 'alice', 'password': 'secret'}

    def network(self, config) -> Network:
        network = Network(config)
        self.addCleanup(setattr, electrum.network, '_INSTANCE', None)
        return network

    async def test_one_save_with_the_folder_synced(self):  # C3
        config = self.new_config()
        network = self.network(config)   # (saves the chain it follows: a config file is there)
        before = self.on_disk()
        old = self.bytes()
        self.assertNotIn('auto_connect', before)
        model = DiskModel(self.electrum_path, 'config')
        self.addCleanup(model.close)
        with model.watch():
            await network.set_parameters(network.get_parameters()._replace(
                proxy=ProxySettings.from_dict(self.PROXY), auto_connect=False, oneserver=True,
                server=ServerAddr.from_str('example.org:50002:s')))
        self.assertEqual([('fsync', self.tmp), ('replace', self.tmp, 'config'), ('fsync folder',)], model.events)
        self.assertEqual(dict(before, **{
            'auto_connect': False, 'oneserver': True, 'enable_proxy': True, 'proxy': 'socks5:localhost:9050',
            'proxy_user': 'alice', 'proxy_password': 'secret', 'server': 'example.org:50002:s',
        }), self.on_disk())
        self.assertEqual({old, self.bytes()}, set().union(*model.outcomes))   # never a half of it
        self.assertEqual({self.bytes()}, model.outcomes[-1])
        self.assertTrue(network.proxy.enabled)

    async def test_killed_before_the_save(self):  # C3
        class Killed(BaseException):
            pass
        self.write(b'{"config_version": 3, "auto_connect": true, "enable_proxy": true, "proxy": "socks5:old:1"}')
        config = self.new_config()
        network = self.network(config)
        before = self.bytes()
        self.assertEqual((True, True, 'socks5:old:1'),
                         tuple(self.on_disk()[k] for k in ('auto_connect', 'enable_proxy', 'proxy')))
        with mock.patch('os.replace', side_effect=Killed()):
            with self.assertRaises(Killed):
                await network.set_parameters(network.get_parameters()._replace(proxy=ProxySettings()))
        self.assertEqual(before, self.bytes())
