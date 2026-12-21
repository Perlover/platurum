"""Platurum (BR-687, track wallet-leftover): the app's list of wallets, its single password and its names of wallets
next to what an interrupted save left in the folder (`<wallet>.tmp.<pid>`). The rule itself: tests/test_daemon.py,
TestSaveLeftovers.

The REAL Daemon, QEDaemon, QEWalletListModel and QEWallet over files in a temporary data dir, offline. The test's thread
is Qt's GUI thread and the asyncio thread at once (its events run while a cell waits); what must not run on the asyncio
thread (stopping a wallet) runs on a thread of its own.
Expected values: the names and passwords the cells give the files themselves (for the numbers see TestSaveLeftovers).
"""
import asyncio
import os
import shutil

from PyQt6.QtCore import QCoreApplication, QModelIndex

from electrum import SimpleConfig
from electrum.daemon import Daemon
from electrum.gui.qml.qedaemon import QEDaemon

from .. import ElectrumTestCase, restore_wallet_from_text__for_unittest
from .qt_util import create_qcoreapplication, delete_qobject

PASSWORD = '123456'


class TestWalletLeftovers(ElectrumTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.config.NETWORK_OFFLINE = True
        self.config.WALLET_SHOULD_USE_SINGLE_PASSWORD = True
        self.config.WALLET_ANDROID_USE_BIOMETRIC_AUTHENTICATION = True
        self.folder = self.config.get_datadir_wallet_path()
        self.daemon = Daemon(config=self.config, listen_jsonrpc=False)
        self.assertIsNone(QEDaemon.instance)
        self.qedaemon = QEDaemon(self.daemon, plugins=None)
        self.errors = []
        self.qedaemon.walletOpenError.connect(self.errors.append)
        self.qedaemon.walletRequiresPassword.connect(lambda name, path: self.errors.append('password'))

    async def asyncTearDown(self):
        QEDaemon.instance = None
        delete_qobject(self.qedaemon)
        await self.daemon.stop()
        await super().asyncTearDown()

    def path(self, name):
        return os.path.join(self.folder, name)

    def make(self, name, password=PASSWORD, **kwargs):
        restore_wallet_from_text__for_unittest(
            '9dk', path=self.path(name), password=password, config=self.config, **kwargs)
        return self.path(name)

    def cut_copy(self, src, dst):
        with open(self.path(src), 'rb') as f:
            data = f.read()
        self.assertGreater(len(data), 1024)
        with open(self.path(dst), 'wb') as f:
            f.write(data[:1024])

    def files(self):
        return sorted(os.listdir(self.folder))

    def rows(self):
        model = self.qedaemon.availableWallets
        model.reload()
        return self.rows_as_they_are()

    def rows_as_they_are(self):
        model = self.qedaemon.availableWallets
        role = next(k for k, v in model.roleNames().items() if v == b'name')
        return [model.data(model.index(i), role) for i in range(model.rowCount(QModelIndex()))]

    async def load(self, name):
        self.qedaemon.loadWallet(self.path(name), PASSWORD)

        def loaded():
            QCoreApplication.processEvents()
            return not self.qedaemon.loading
        await self.wait_until(loaded)
        self.assertEqual([], self.errors)
        self.assertEqual(name, self.qedaemon.currentWallet.name)

    async def test_q1_list_single_password_and_biometrics(self):
        self.make('w1')
        self.cut_copy('w1', 'w1.tmp.13689')
        self.make('w1.tmp.77', password='earlier')
        self.assertEqual(['w1'], self.rows())
        self.assertEqual('', self.qedaemon.availableWallets.pathForName('w1.tmp.77'))
        self.assertEqual(1, self.qedaemon.numWalletsWithPassword(PASSWORD))
        self.assertEqual(0, self.qedaemon.numWalletsWithPassword('earlier'))
        await self.load('w1')
        self.assertTrue(self.qedaemon.singlePasswordEnabled)
        self.assertTrue(self.config.WALLET_ANDROID_USE_BIOMETRIC_AUTHENTICATION)

    async def test_q1_control_another_password_turns_them_off(self):
        """the same with a real second wallet: what the cell above would see if a leftover counted as one"""
        self.make('w1')
        self.make('w2', password='earlier')
        self.assertEqual(['w1', 'w2'], self.rows())
        await self.load('w1')
        self.assertFalse(self.qedaemon.singlePasswordEnabled)
        self.assertFalse(self.config.WALLET_ANDROID_USE_BIOMETRIC_AUTHENTICATION)

    async def test_q2_a_name_that_would_make_a_pair_is_refused(self):
        self.make('w1')
        self.make('v.tmp.5')
        self.make('u.tmp.5.tmp.6')
        with open(self.path('empty.tmp.5'), 'wb'):
            pass
        for name, valid in {
            'w1': False, 'w1.tmp.12': False, 'w1.tmp.12.tmp.3': False,  # the leftover of a wallet there is
            'v': False, 'u': False, 'u.tmp.5': False,                   # the wallet of a file there is
            'empty': True, 'w1.tmp.x': True, 'w1.tmp.012': True, 'x.tmp.12': True, 'w2': True, '.tmp.5': True,
            'a\0b': False, 'a\0b.tmp.5': False, '\ud800.tmp.5': False,  # no name for a file: refused, nothing raised
        }.items():
            with self.subTest(name):
                self.assertEqual(valid, self.qedaemon.isValidWalletName(name))

    async def test_q2_the_suggested_name(self):
        self.assertEqual('wallet_1', self.qedaemon.suggestWalletName())
        self.make('wallet_1.tmp.5')
        self.make('wallet_2')
        self.assertEqual(['wallet_1.tmp.5', 'wallet_2'], self.rows())
        self.assertEqual('wallet_3', self.qedaemon.suggestWalletName())
        self.assertTrue(self.qedaemon.isValidWalletName('wallet_3'))

    async def test_q3_deleting_and_what_the_list_shows_then(self):
        self.make('w')
        self.cut_copy('w', 'w.tmp.70005')
        self.make('w.tmp.70012', passphrase='hunter2')  # another wallet: kept, and in the list at once
        await self.load('w')
        self.assertEqual(['w'], self.rows())
        errors = []
        self.qedaemon.walletDeleteError.connect(lambda code, message: errors.append(code))
        self.qedaemon.delete_wallet(self.qedaemon.currentWallet)  # asks for the password first
        await asyncio.to_thread(self.qedaemon.authProceed)
        self.assertEqual([], errors)
        self.assertEqual(['w.tmp.70012'], self.files())
        self.assertEqual(['w.tmp.70012'], self.rows_as_they_are())

    async def test_q3_renaming_takes_the_leftover_along(self):
        self.make('w1')
        self.cut_copy('w1', 'w1.tmp.70005')
        shutil.copy(self.path('w1'), self.path('w1.tmp.70006'))
        await self.load('w1')
        errors = []
        self.qedaemon.walletRenameError.connect(errors.append)
        await asyncio.to_thread(self.qedaemon.renameWallet, 'x')
        self.assertEqual([], errors)
        self.assertEqual(['x', 'x.tmp.70005', 'x.tmp.70006'], self.files())
        self.assertEqual(['x'], self.rows())
