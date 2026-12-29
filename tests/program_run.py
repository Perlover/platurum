"""Platurum: the real `run_electrum` script started in a process of its own, with a temporary HOME and an environment made
from nothing. Shared by test_own_datadir.py (its docblock says what the probe and inotify see) and test_desktop_start.py.
"""
import contextlib
import ctypes
import errno
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time

from . import ElectrumTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_ELECTRUM = os.path.join(ROOT, 'run_electrum')

PROBE = r'''
import os, re, sys, threading
_out = os.environ['DATADIR_PROBE_OUT']
_theirs = re.compile(r'/\.electrum(/|$)')
_busy = threading.local()

def _strings(args):
    for arg in args:
        if isinstance(arg, (str, bytes, os.PathLike)):
            yield os.fsdecode(arg)
        elif isinstance(arg, tuple):  # the address of a socket
            yield from _strings(arg)

def _hook(event, args):
    if getattr(_busy, 'on', False):
        return
    _busy.on = True
    try:
        for text in _strings(args):
            if _theirs.search(text):
                fd = os.open(os.path.join(_out, str(os.getpid())), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                os.write(fd, f'{event} {text!r}\n'.encode())
                os.close(fd)
                break
    finally:
        _busy.on = False

sys.addaudithook(_hook)
for _name in ('stat', 'lstat'):
    def _wrapped(path, *args, _call=getattr(os, _name), _event='os.' + _name, **kwargs):
        _hook(_event, (path,))
        return _call(path, *args, **kwargs)
    setattr(os, _name, _wrapped)
with open(os.path.join(_out, 'hooked'), 'a') as f:
    f.write(f'{os.getpid()}\n')
'''


class Inotify:
    """what happens in the directories of a tree, from now on; the tree must not be looked at by the test meanwhile"""

    ALL_EVENTS = 0xfff

    def __init__(self, top: str):
        self._libc = ctypes.CDLL(None, use_errno=True)
        # the number of instances is limited per user of the machine, the containers of other test runs included
        for _ in range(120):
            self._fd = self._libc.inotify_init1(os.O_NONBLOCK)
            if self._fd >= 0 or ctypes.get_errno() != errno.EMFILE:
                break
            time.sleep(1)
        assert self._fd >= 0, f'inotify_init1: {os.strerror(ctypes.get_errno())} (fs.inotify.max_user_instances?)'
        directories = [d for d, _dirs, _files in os.walk(top)]
        for directory in directories:
            wd = self._libc.inotify_add_watch(self._fd, os.fsencode(directory), self.ALL_EVENTS)
            assert wd >= 0, os.strerror(ctypes.get_errno())
        self.events()  # (nothing of what was done to set this up)

    def events(self) -> list:
        """[(mask, name in its directory)] since the last call"""
        found = []
        while True:
            try:
                data = os.read(self._fd, 65536)
            except BlockingIOError:
                return found
            while data:
                _wd, mask, _cookie, length = struct.unpack_from('iIII', data)
                found.append((mask, data[16:16 + length].rstrip(b'\0').decode()))
                data = data[16 + length:]

    def close(self):
        os.close(self._fd)


def picture(top: str) -> dict:
    """every name under `top` with its mode, its time of change and, for a file, its bytes"""
    seen = {}
    for directory, dirs, files in os.walk(top):
        for name in ['.', *files]:
            path = os.path.normpath(os.path.join(directory, name))
            st = os.lstat(path)
            content = None
            if stat.S_ISREG(st.st_mode):
                with open(path, 'rb') as f:
                    content = f.read()
            seen[os.path.relpath(path, top)] = (st.st_mode, st.st_mtime_ns, content)
    return seen


class ProgramRun(ElectrumTestCase):
    """a temporary HOME, and the program run in it"""

    PROBE = PROBE  # what every process started here runs first

    def setUp(self):
        super().setUp()
        self.top = tempfile.mkdtemp(prefix='own-datadir-')
        self.addCleanup(shutil.rmtree, self.top, ignore_errors=True)
        self.home = os.path.join(self.top, 'home')
        self.elsewhere = os.path.join(self.top, 'elsewhere')
        self.probe = os.path.join(self.top, 'probe')
        for path in (self.home, self.elsewhere, self.probe):
            os.mkdir(path, 0o755)
        with open(os.path.join(self.probe, 'sitecustomize.py'), 'w') as f:
            f.write(self.PROBE)
        self.own = os.path.join(self.home, '.platurum')
        self.theirs = os.path.join(self.home, '.electrum')
        self.accesses = self.new_accesses('own')

    def new_accesses(self, name) -> str:
        path = os.path.join(self.top, f'accesses-{name}')
        os.mkdir(path)
        return path

    def env(self, accesses=None, **more) -> dict:
        return {
            'HOME': self.home, 'PATH': os.environ['PATH'], 'LANG': 'C.UTF-8', 'QT_QPA_PLATFORM': 'offscreen',
            'PYTHONPATH': self.probe, 'PYTHONDONTWRITEBYTECODE': '1', 'DATADIR_PROBE_OUT': accesses or self.accesses,
            **more}

    def run_electrum(self, *args, **kwargs) -> str:
        """what it wrote to stdout"""
        return self.run_to_the_end(*args, **kwargs).stdout

    def run_to_the_end(self, *args, accesses=None, env=None, code=0, script=RUN_ELECTRUM,
                       cwd=ROOT) -> subprocess.CompletedProcess:
        done = subprocess.run(
            [sys.executable, script, *args], cwd=cwd, env=self.env(accesses, **(env or {})), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=120, umask=0o022)
        self.assertEqual(code, done.returncode, f'{args}\n{done.stdout}\n{done.stderr}')
        return done

    def start_daemon(self, *args, accesses=None):
        """a detached daemon; it is stopped at the end of the cell, whatever happens in it"""
        self.addCleanup(self.stop_daemon_if_any, *args, accesses=accesses)
        self.run_electrum(*args, 'daemon', '-d', accesses=accesses)

    def stop_daemon_if_any(self, *args, accesses=None):
        args = [a for a in args if a != '--offline']
        subprocess.run([sys.executable, RUN_ELECTRUM, *args, 'stop'], cwd=ROOT, env=self.env(accesses), timeout=120,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def accesses_seen(self, accesses=None) -> list:
        """the lines the hook wrote; it must have been in the processes"""
        accesses = accesses or self.accesses
        names = os.listdir(accesses)
        self.assertIn('hooked', names)
        lines = []
        for name in names:
            if name != 'hooked':
                with open(os.path.join(accesses, name)) as f:
                    lines += f.read().splitlines()
        return lines

    def make_electrum(self):
        """a directory of Electrum with settings and wallets, for three networks"""
        for net in ('', 'testnet', 'regtest'):
            os.makedirs(os.path.join(self.theirs, net, 'wallets'), mode=0o700)
            for name, content in (('config', {'config_version': 3, 'rpcuser': 'theirs', 'use_gossip': False}),
                                  ('wallets/default_wallet', {'seed_version': 1, 'note': 'a wallet of Electrum'})):
                with open(os.path.join(self.theirs, net, name), 'w') as f:
                    json.dump(content, f)

    @contextlib.contextmanager
    def electrum_is_left_alone(self):
        """what is done inside neither reads nor changes ~/.electrum"""
        before = picture(self.theirs)
        watch = Inotify(self.theirs)
        try:
            yield
            self.assertEqual([], watch.events())
        finally:
            watch.close()
        self.assertEqual([], self.accesses_seen())
        self.assertEqual(before, picture(self.theirs))

    def wait_for(self, what: str, predicate, *, timeout=60):
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() > deadline:
                self.fail(f'no {what} within {timeout} s')
            time.sleep(0.1)

    def own_config(self, net='regtest') -> dict:
        with open(os.path.join(self.own, net, 'config')) as f:
            return json.load(f)

    def start_gui(self, *args) -> tuple[subprocess.Popen, str]:
        said = os.path.join(self.top, 'gui.log')
        with open(said, 'wb') as f:
            process = subprocess.Popen(
                [sys.executable, RUN_ELECTRUM, *args], cwd=ROOT, env=self.env(), stdin=subprocess.DEVNULL, stdout=f,
                stderr=subprocess.STDOUT, umask=0o022)

        def end():
            if process.poll() is None:
                process.kill()
            process.wait()
        self.addCleanup(end)
        return process, said

    def wait_for_gui(self, process, said, what, predicate):
        def ready():
            if process.poll() is not None:
                with open(said, errors='replace') as f:
                    self.fail(f'the GUI ended with {process.returncode} before {what}:\n{f.read()[-4000:]}')
            return predicate()
        self.wait_for(what, ready, timeout=120)
