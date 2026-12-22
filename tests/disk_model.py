"""Platurum, track save-edges (BR-689, BR-694): what a power cut may leave in one folder - a small model of a disk, for
the cells of test_storage_write.py and test_config_save.py. (No cell can cut the power: this is a second implementation
of the rules the code relies on, not a measurement.)

The rules, the worst case of each: a file's content is on the disk only once the file was synced; before that a cut
leaves any earlier synced content of that file, its new content, or an empty file. A name (a new file, a rename) is on
the disk for certain only once the folder was synced; before that a cut leaves the old name or the new one.
"""
import contextlib
import os
import stat
from unittest import mock


class DiskModel:

    def __init__(self, folder: str, name: str):
        self.folder = os.path.realpath(folder)
        self.name = name        # the file whose fate after a power cut is asked
        self.events = []        # what the code did, in its order: ('fsync', name) | ('fsync folder',) | ('replace', a, b)
        self.outcomes = []      # per step: the set of what `name` may hold after a cut there (None: no such file)
        self._content = {}      # inode -> its synced contents
        self._names = {}        # name -> inode, as synced
        self._held = {}         # inode -> a descriptor: the inode number is not given to another file meanwhile
        for n, ino in self._live_names().items():   # what was there before counts as synced
            self._names[n] = ino
            self._content[ino] = {self._read(n)}

    def close(self):
        for fd in self._held.values():
            os.close(fd)

    def _live_names(self) -> dict:
        names = {}
        for n in os.listdir(self.folder):
            path = os.path.join(self.folder, n)
            if not os.path.isfile(path):
                continue
            ino = os.stat(path).st_ino
            names[n] = ino
            if ino not in self._held:
                self._held[ino] = os.open(path, os.O_RDONLY)
        return names

    def _read(self, name: str) -> bytes:
        with open(os.path.join(self.folder, name), 'rb') as f:
            return f.read()

    def after_a_cut_now(self) -> set:
        live = self._live_names()
        result = set()
        for ino in {self._names.get(self.name), live.get(self.name)}:
            if ino is None:
                result.add(None)
                continue
            synced = self._content.get(ino, set())
            result |= synced
            if ino == live.get(self.name) and self._read(self.name) not in synced:
                result |= {self._read(self.name), b''}
            if not synced:
                result.add(b'')
        return result

    def _step(self):
        self.outcomes.append(self.after_a_cut_now())

    @contextlib.contextmanager
    def watch(self, *, fsync=None, replace=None):
        """records and models what the code under test does; `fsync(fd, is_folder)` / `replace(a, b)` may raise"""
        real_fsync, real_replace = os.fsync, os.replace

        def model_fsync(fd):
            self._step()
            st = os.fstat(fd)
            is_folder = stat.S_ISDIR(st.st_mode)
            if fsync is not None:
                fsync(fd, is_folder)
            real_fsync(fd)
            if is_folder:
                assert os.path.samestat(st, os.stat(self.folder)), "another folder got synced"
                self.events.append(('fsync folder',))
                self._names = self._live_names()
            else:
                name, = [n for n, ino in self._live_names().items() if ino == st.st_ino]
                self.events.append(('fsync', name))
                self._content[st.st_ino] = {self._read(name)}
            self._step()

        def model_replace(a, b, **kwargs):
            self._step()
            if replace is not None:
                replace(a, b)
            real_replace(a, b, **kwargs)
            self.events.append(('replace', os.path.basename(a), os.path.basename(b)))
            self._step()

        with mock.patch('os.fsync', model_fsync), mock.patch('os.replace', model_replace):
            yield self
            self._step()
