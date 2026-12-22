"""Platurum, track save-edges (BR-689): a full write of a wallet file is on the disk, its name included, when it
returns: temporary file -> fsync -> rename -> fsync of the folder.

Behaviour, the real WalletStorage over a real folder:
- TestOrder (S1): what the write syncs and renames, recorded with what each descriptor is, for a first and a second save,
  plain and encrypted; no descriptor is left open.
- TestPowerCut (S2): the model of a disk of disk_model.py (its rules are a second implementation, no power is cut): after
  every step the wallet file is the whole old or the whole new one, and after the return only the new one.
- TestFolderThatCannotBeSynced (S3): the save succeeds, one warning, no descriptor left.
- TestErrors (S4): the errors of the file's own sync and of the rename still fail the save, and the folder is not synced.
Expected values: written by hand (the order of the plan, the contents the cell writes).
"""
import errno
import os
import stat
from unittest import mock

from electrum import util
from electrum.storage import WalletStorage, StorageEncryptionVersion

from . import ElectrumTestCase
from .disk_model import DiskModel


def open_descriptors() -> int:
    return len(os.listdir('/proc/self/fd'))


class _Storage(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.folder = os.path.join(self.electrum_path, 'wallets')
        os.mkdir(self.folder)
        self.path = os.path.join(self.folder, 'w1')
        self.tmp = f'w1.tmp.{os.getpid()}'

    def storage(self, *, encrypted=False) -> WalletStorage:
        storage = WalletStorage(self.path)
        if encrypted:
            storage.set_password('secret', enc_version=StorageEncryptionVersion.USER_PASSWORD)
        return storage

    def content(self) -> bytes:
        with open(self.path, 'rb') as f:
            return f.read()

    def model(self) -> DiskModel:
        model = DiskModel(self.folder, 'w1')
        self.addCleanup(model.close)
        return model


class TestOrder(_Storage):

    def test_first_and_second_save_plain_and_encrypted(self):  # S1
        for encrypted in (False, True):
            with self.subTest(encrypted=encrypted):
                if os.path.exists(self.path):
                    os.unlink(self.path)
                storage = self.storage(encrypted=encrypted)
                for data in ('{"a": 1}', '{"a": 2}'):
                    model = self.model()
                    with model.watch():
                        storage.write(data)
                    self.assertEqual([('fsync', self.tmp), ('replace', self.tmp, 'w1'), ('fsync folder',)], model.events)
                    self.assertEqual(['w1'], os.listdir(self.folder))
                    self.assertEqual(encrypted, self.content() != data.encode())

    def test_no_descriptor_is_left_open(self):  # S1, check E1
        storage = self.storage()
        storage.write('{}')
        before = open_descriptors()
        for i in range(20):
            storage.write('{"i": %d}' % i)
        self.assertEqual(before, open_descriptors())


class TestPowerCut(_Storage):

    def test_whole_old_or_whole_new_and_new_after_the_return(self):  # S2
        storage = self.storage()
        old = None
        for new in (b'{"save": "first"}', b'{"save": "second"}'):
            with self.subTest(new=new):
                model = self.model()
                with model.watch():
                    storage.write(new.decode())
                for outcome in model.outcomes[:-1]:
                    self.assertLessEqual(outcome, {old, new})
                self.assertIn({old, new}, model.outcomes)   # the step the folder's sync is for was looked at
                self.assertEqual({new}, model.outcomes[-1])
                old = new


class TestFolderThatCannotBeSynced(_Storage):

    def saved_twice(self, storage) -> list:
        """two saves; returns the warnings of the storage's logger"""
        before = open_descriptors()
        with self.assertLogs('electrum.storage.WalletStorage', level='WARNING') as logs:
            for data in ('{"a": 1}', '{"a": 2}'):
                storage.write(data)
                self.assertEqual(data.encode(), self.content())
        self.assertEqual(before, open_descriptors())
        return [r.getMessage() for r in logs.records]

    def test_fsync_refused(self):  # S3
        real = os.fsync

        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(errno.EINVAL, 'no sync of a folder here')
            real(fd)
        storage = self.storage()
        with mock.patch('os.fsync', fsync):
            warnings = self.saved_twice(storage)
        self.assertEqual([f"cannot sync the folder {self.folder}: OSError(22, 'no sync of a folder here')"], warnings)

    def test_open_refused(self):  # S3
        real = os.open

        def os_open(path, *args, **kwargs):
            if path == self.folder:
                raise PermissionError(errno.EACCES, 'no folder is opened here')
            return real(path, *args, **kwargs)
        storage = self.storage()
        with mock.patch('os.open', os_open):
            warnings = self.saved_twice(storage)
        self.assertEqual([f"cannot sync the folder {self.folder}: PermissionError(13, 'no folder is opened here')"], warnings)

    def test_the_helper_itself_raises(self):
        with self.assertRaises(FileNotFoundError):
            util.fsync_dir(os.path.join(self.folder, 'absent'))


class TestErrors(_Storage):

    def failed_save(self, **hooks) -> list:
        storage = self.storage()
        storage.write('{"a": "old"}')
        model = self.model()
        with model.watch(**hooks):
            with self.assertRaisesRegex(OSError, 'the disk says no'):
                storage.write('{"a": "new"}')
        self.assertEqual(b'{"a": "old"}', self.content())
        return model.events

    @staticmethod
    def refuse(*args):
        raise OSError(errno.EIO, 'the disk says no')

    def test_the_sync_of_the_file_fails(self):  # S4
        self.assertEqual([], self.failed_save(fsync=self.refuse))

    def test_the_rename_fails(self):  # S4
        self.assertEqual([('fsync', self.tmp)], self.failed_save(replace=self.refuse))
