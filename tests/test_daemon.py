import asyncio
from collections import defaultdict
import gc
import json
import os
import threading
from typing import Optional, Iterable
from unittest import mock
import weakref

from electrum.commands import Commands
from electrum.daemon import Daemon
from electrum.simple_config import SimpleConfig
from electrum.storage import WalletStorage, read_master_public_keys
from electrum.wallet import Abstract_Wallet
from electrum.lnworker import LNWallet, LNPeerManager
from electrum.lnwatcher import LNWatcher
from electrum import util
from electrum.utils.memory_leak import count_objects_in_memory
from electrum import constants

from . import ElectrumTestCase, as_testnet, restore_wallet_from_text__for_unittest


def _holder_name(holder) -> str:
    """what tells this holder from others of its type: a function's or a coroutine's name, the keys of a dict, '' when
    nothing does. Of a Qt object whose C++ side is deleted PyQt raises RuntimeError at every attribute its type has not:
    it may be the very holder looked for, so its error is its name"""
    try:
        if isinstance(holder, dict):
            return str(sorted(map(str, holder))[:4])
        return getattr(holder, '__qualname__', '')
    except Exception as e:
        return f'({e})'


def _lingering(refs) -> str:
    """Platurum (BR-466): which objects of a file run earlier in this process are still alive, and what holds each: three
    levels of referrers, for the message of a red cell ('' when nothing lingers)"""
    lines = []
    objs = [ref() for ref in refs][:5]
    for obj in objs:
        if obj is None:
            continue
        lines.append(f"{type(obj).__name__} {getattr(getattr(obj, 'storage', None), 'path', '')}")
        seen, level = {id(lines), id(objs)}, [obj]
        for depth in range(1, 4):
            found = []
            first = level[:8]
            seen.add(id(first))  # (the lists of this function hold them too)
            for held in first:
                for r in gc.get_referrers(held):
                    if id(r) in seen or r is level or r is found or type(r).__name__ in ('frame', 'list_iterator'):
                        continue
                    seen.add(id(r))
                    found.append(r)
                    lines.append(f"{'  ' * depth}{type(r).__module__}.{type(r).__name__} {_holder_name(r)}"[:160])
            level = found
    if lines:
        lines.append(f"threads: {[t.name for t in threading.enumerate()]}")
    return ''.join('\n' + line for line in lines[:120])


class TestLingering(ElectrumTestCase):

    def test_a_holder_whose_qt_object_is_deleted_is_named(self):
        class QEThing:   # what PyQt does for an attribute of a wrapper whose C++ side is deleted
            def __getattr__(self, name):
                raise RuntimeError('wrapped C/C++ object of type QEThing has been deleted')

        class Held:
            pass
        holder, held = QEThing(), Held()
        holder.held = held
        text = _lingering([weakref.ref(held)])
        self.assertIn('QEThing (wrapped C/C++ object of type QEThing has been deleted)', text)


class DaemonTestCase(ElectrumTestCase):
    config: 'SimpleConfig'

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.config.NETWORK_OFFLINE = True

        self.wallet_dir = os.path.dirname(self.config.get_wallet_path())
        assert "wallets" == os.path.basename(self.wallet_dir)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.daemon = Daemon(config=self.config, listen_jsonrpc=False)
        assert self.daemon.network is None

    async def asyncTearDown(self):
        await self.daemon.stop()
        await super().asyncTearDown()

    def _restore_wallet_from_text(self, text, *, password: Optional[str], encrypt_file: bool = None, **kwargs) -> str:
        """Returns path for created wallet."""
        basename = util.get_new_wallet_name(self.wallet_dir)
        path = os.path.join(self.wallet_dir, basename)
        wallet_dict = restore_wallet_from_text__for_unittest(
            text,
            path=path,
            password=password,
            encrypt_file=encrypt_file,
            config=self.config,
            **kwargs,
        )
        # We return the path instead of the wallet object, as extreme
        # care would be needed to use the wallet object directly:
        # Unless the daemon knows about it, daemon._load_wallet might create a conflicting wallet object
        # for the same fs path, and there would be two wallet objects contending for the same file.
        return path


class TestUnifiedPassword(DaemonTestCase):

    def setUp(self):
        super().setUp()
        self.config.WALLET_SHOULD_USE_SINGLE_PASSWORD = True

    def _run_post_unif_sanity_checks(self, paths: Iterable[str], *, password: str):
        for path in paths:
            w = self.daemon.load_wallet(path, password)
            self.assertIsNotNone(w)
            w.check_password(password)
            self.assertTrue(w.has_storage_encryption())
            if w.can_have_keystore_encryption():
                self.assertTrue(w.has_keystore_encryption())
            if w.has_seed():
                self.assertIsInstance(w.get_seed(password), str)
        can_be_unified, is_unified, wallet_paths_can_unlock = self.daemon.check_password_for_directory(
            old_password=password,
            wallet_dir=self.wallet_dir,
        )
        self.assertEqual((True, True, len(paths)), (can_be_unified, is_unified, len(wallet_paths_can_unlock)))

    # "cannot unify pw" tests --->

    async def test_cannot_unify_two_std_wallets_both_have_ks_and_sto_enc(self):
        path1 = self._restore_wallet_from_text("9dk", password="123456", encrypt_file=True)
        path2 = self._restore_wallet_from_text("x8",  password="asdasd", encrypt_file=True)
        with open(path1, "rb") as f:
            raw1_before = f.read()
        with open(path2, "rb") as f:
            raw2_before = f.read()

        can_be_unified, is_unified, _ = self.daemon.check_password_for_directory(old_password="123456", wallet_dir=self.wallet_dir)
        self.assertEqual((False, False), (can_be_unified, is_unified))
        is_unified = self.daemon.update_password_for_directory(old_password="123456", new_password="123456")
        self.assertFalse(is_unified)
        # verify that files on disk haven't changed:
        with open(path1, "rb") as f:
            raw1_after = f.read()
        with open(path2, "rb") as f:
            raw2_after = f.read()
        self.assertEqual(raw1_before, raw1_after)
        self.assertEqual(raw2_before, raw2_after)

    async def test_cannot_unify_mixed_wallets(self):
        path1 = self._restore_wallet_from_text("9dk", password="123456", encrypt_file=True)
        path2 = self._restore_wallet_from_text("9dk",  password="asdasd", encrypt_file=False)
        path3 = self._restore_wallet_from_text("9dk",  password=None)
        with open(path1, "rb") as f:
            raw1_before = f.read()
        with open(path2, "rb") as f:
            raw2_before = f.read()
        with open(path3, "rb") as f:
            raw3_before = f.read()

        can_be_unified, is_unified, _ = self.daemon.check_password_for_directory(old_password="123456", wallet_dir=self.wallet_dir)
        self.assertEqual((False, False), (can_be_unified, is_unified))
        is_unified = self.daemon.update_password_for_directory(old_password="123456", new_password="123456")
        self.assertFalse(is_unified)
        # verify that files on disk haven't changed:
        with open(path1, "rb") as f:
            raw1_after = f.read()
        with open(path2, "rb") as f:
            raw2_after = f.read()
        with open(path3, "rb") as f:
            raw3_after = f.read()
        self.assertEqual(raw1_before, raw1_after)
        self.assertEqual(raw2_before, raw2_after)
        self.assertEqual(raw3_before, raw3_after)

    # "can unify pw" tests --->

    async def test_can_unify_two_std_wallets_both_have_ks_and_sto_enc(self):
        path1 = self._restore_wallet_from_text("9dk", password="123456", encrypt_file=True)
        path2 = self._restore_wallet_from_text("x8",  password="123456", encrypt_file=True)
        can_be_unified, is_unified, _ = self.daemon.check_password_for_directory(old_password="123456", wallet_dir=self.wallet_dir)
        self.assertEqual((True, True), (can_be_unified, is_unified))
        is_unified = self.daemon.update_password_for_directory(old_password="123456", new_password="123456")
        self.assertTrue(is_unified)
        self._run_post_unif_sanity_checks([path1, path2], password="123456")

    async def test_can_unify_two_std_wallets_one_has_ks_enc_other_has_both_enc(self):
        path1 = self._restore_wallet_from_text("9dk", password="123456", encrypt_file=True)
        path2 = self._restore_wallet_from_text("x8",  password="123456", encrypt_file=False)
        with open(path2, "rb") as f:
            raw2_before = f.read()

        can_be_unified, is_unified, _ = self.daemon.check_password_for_directory(old_password="123456", wallet_dir=self.wallet_dir)
        self.assertEqual((True, False), (can_be_unified, is_unified))
        is_unified = self.daemon.update_password_for_directory(old_password="123456", new_password="123456")
        self.assertTrue(is_unified)
        self._run_post_unif_sanity_checks([path1, path2], password="123456")
        # verify that file at path2 changed:
        with open(path2, "rb") as f:
            raw2_after = f.read()
        self.assertNotEqual(raw2_before, raw2_after)

    async def test_can_unify_two_std_wallets_one_without_password(self):
        path1 = self._restore_wallet_from_text("9dk", password=None)
        path2 = self._restore_wallet_from_text("x8",  password="123456", encrypt_file=True)
        can_be_unified, is_unified, _ = self.daemon.check_password_for_directory(old_password="123456", wallet_dir=self.wallet_dir)
        self.assertEqual((True, False), (can_be_unified, is_unified))
        is_unified = self.daemon.update_password_for_directory(old_password="123456", new_password="123456")
        self.assertTrue(is_unified)
        self._run_post_unif_sanity_checks([path1, path2], password="123456")

    @as_testnet
    async def test_can_unify_large_folder_yet_to_be_unified(self):
        paths = []
        # seed
        paths.append(self._restore_wallet_from_text("9dk", password="123456", encrypt_file=True))
        paths.append(self._restore_wallet_from_text("9dk", password="123456", encrypt_file=False))
        paths.append(self._restore_wallet_from_text("9dk", password=None))
        # xpub
        xpub = "vpub5UqWay427dCjkpE3gPKLnkBUqDRoBed1328uNrLDoTyKo6HFSs9agfDMy1VXbVtcuBVRiAZQsPPsPdu1Ge8m8qvNZPyzJ4ecPsf6U1ieW4x"
        paths.append(self._restore_wallet_from_text(xpub, password="123456", encrypt_file=True))
        paths.append(self._restore_wallet_from_text(xpub, password="123456", encrypt_file=False))
        paths.append(self._restore_wallet_from_text(xpub, password=None))
        # xprv
        xprv = "vprv9FrABTX8HFeSYL9aaMnLRcEkHBbJnBu9foDJaTvcF8SLvHx6uKqL8rtt7kTd66V4QPLfWPaCJMVZa3h9zuzLr7YFZd1uoEevqqyxp66oSbN"
        paths.append(self._restore_wallet_from_text(xprv, password="123456", encrypt_file=True))
        paths.append(self._restore_wallet_from_text(xprv, password="123456", encrypt_file=False))
        paths.append(self._restore_wallet_from_text(xprv, password=None))
        # WIFs
        wifs= "p2wpkh:cRyfp9nJ8soK1bBUJAcWbMrsJZxKJpe7HBSxz5uXVbwydvUxz9zT p2wpkh:cV6J6T2AG4oXAXdYHAV6dbzR41QnGumDSVvWrmj2yYpos81RtyBK"
        paths.append(self._restore_wallet_from_text(wifs, password="123456", encrypt_file=True))
        paths.append(self._restore_wallet_from_text(wifs, password="123456", encrypt_file=False))
        paths.append(self._restore_wallet_from_text(wifs, password=None))
        # addrs
        addrs = "tb1qq2tmmcngng78nllq2pvrkchcdukemtj5s6l0zu tb1qm7ckcjsed98zhvhv3dr56a22w3fehlkxyh4wgd"
        paths.append(self._restore_wallet_from_text(addrs, password="123456", encrypt_file=True))
        paths.append(self._restore_wallet_from_text(addrs, password="123456", encrypt_file=False))
        paths.append(self._restore_wallet_from_text(addrs, password=None))
        # do unification
        can_be_unified, is_unified, _ = self.daemon.check_password_for_directory(old_password="123456", wallet_dir=self.wallet_dir)
        self.assertEqual((True, False), (can_be_unified, is_unified))
        is_unified = self.daemon.update_password_for_directory(old_password="123456", new_password="123456")
        self.assertTrue(is_unified)
        self._run_post_unif_sanity_checks(paths, password="123456")

    # misc --->

    async def test_wallet_objects_are_properly_garbage_collected_after_check_pw_for_dir(self):
        orig_cb_count = util.callback_mgr.count_all_callbacks()
        # GC sanity-check:
        mclasses = [Abstract_Wallet, LNWallet, LNWatcher, LNPeerManager]
        objmap = count_objects_in_memory(mclasses)
        for mcls in mclasses:
            self.assertEqual(len(objmap[mcls]), 0,
                             msg=f"too many lingering objs of type={mcls}{_lingering(objmap[mcls])}")
        # restore some wallets
        paths = []
        paths.append(self._restore_wallet_from_text("9dk", password="123456", encrypt_file=True))
        paths.append(self._restore_wallet_from_text("9dk", password="123456", encrypt_file=False))
        paths.append(self._restore_wallet_from_text("9dk", password=None))
        paths.append(self._restore_wallet_from_text("9dk", password="123456", encrypt_file=True, passphrase="hunter2"))
        paths.append(self._restore_wallet_from_text("9dk", password="999999", encrypt_file=False, passphrase="hunter2"))
        paths.append(self._restore_wallet_from_text("9dk", password=None, passphrase="hunter2"))
        # test unification
        can_be_unified, is_unified, paths_succeeded = self.daemon.check_password_for_directory(old_password="123456", wallet_dir=self.wallet_dir)
        self.assertEqual((False, False, 5), (can_be_unified, is_unified, len(paths_succeeded)))
        # gc
        try:
            async with util.async_timeout(5):
                while True:
                    objmap = count_objects_in_memory(mclasses)
                    if sum(len(lst) for lst in objmap.values()) == 0:
                        break  # all "mclasses"-type objects have been GC-ed
                    await asyncio.sleep(0.01)
        except asyncio.TimeoutError:
            for mcls in mclasses:
                self.assertEqual(len(objmap[mcls]), 0, msg=f"too many lingering objs of type={mcls}")
        # also check callbacks have been cleaned up:
        self.assertEqual(orig_cb_count, util.callback_mgr.count_all_callbacks())


class _Killed(BaseException):
    """the process dies here: not an Exception, so that no `except Exception` of the product goes on"""


class TestSaveLeftovers(DaemonTestCase):
    """Platurum (BR-687, track wallet-leftover): what a save leaves in the folder when the app is killed in the middle
    of it (`<wallet>.tmp.<pid>`) is neither listed nor opened as a wallet, goes with its wallet when that is deleted or
    renamed, and stays, in sight, when it may be the only copy or another wallet.

    Expected values: the names and passwords the cells give the files themselves. The numbers in the names are no pid of
    a process in the container of the tests: a save of this process writes over the leftover that has its own pid.
    """
    PW = "123456"
    SEED2 = dict(passphrase="hunter2")  # makes another wallet of the same words

    def setUp(self):
        super().setUp()
        self.config.WALLET_SHOULD_USE_SINGLE_PASSWORD = True

    # --- files

    def path(self, name: str) -> str:
        return os.path.join(self.wallet_dir, name)

    def put(self, name: str, data: bytes) -> str:
        with open(self.path(name), "wb") as f:
            f.write(data)
        return self.path(name)

    def read(self, name: str) -> bytes:
        with open(self.path(name), "rb") as f:
            return f.read()

    def files(self) -> list[str]:
        return sorted(os.listdir(self.wallet_dir))

    def wallet_bytes(self, *, text="9dk", password: Optional[str] = PW, **kwargs) -> bytes:
        """what a save of this wallet writes"""
        path = os.path.join(self.unittest_base_path, "elsewhere")
        restore_wallet_from_text__for_unittest(
            text, path=path, password=password, encrypt_file=password is not None, config=self.config, **kwargs)
        with open(path, "rb") as f:
            data = f.read()
        os.unlink(path)
        return data

    @staticmethod
    def cut(data: bytes) -> bytes:
        assert len(data) > 1024
        return data[:1024]

    def listed(self) -> list[str]:
        return sorted(os.path.basename(p) for p in self.daemon.list_wallet_files(self.wallet_dir))

    def check(self, password=PW):
        """check_password_for_directory, with the names of the files that were opened for it"""
        opened = []

        def storage(path, **kwargs):
            opened.append(os.path.basename(path))
            return WalletStorage(path, **kwargs)
        with mock.patch("electrum.daemon.WalletStorage", storage):
            can_be, is_unified, paths = self.daemon.check_password_for_directory(
                old_password=password, wallet_dir=self.wallet_dir)
        return can_be, is_unified, sorted(os.path.basename(p) for p in paths), sorted(opened)

    async def delete(self, name: str) -> bool:
        return await asyncio.to_thread(self.daemon.delete_wallet, self.path(name))

    async def rename(self, old: str, new: str) -> None:
        await asyncio.to_thread(self.daemon.rename_wallet_file, self.path(old), self.path(new))

    # --- T1: the folder looks and works as with w1 alone

    async def test_folder_with_leftovers_is_as_with_the_wallet_alone(self):
        w1 = self.wallet_bytes()
        old_pw = self.wallet_bytes(password="earlier")
        self.put("w1", w1)
        for case, leftovers in {
            "none": {},
            "whole": {"w1.tmp.13689": w1},
            "cut short": {"w1.tmp.13689": self.cut(w1)},
            "earlier password": {"w1.tmp.13689": old_pw},
            "without a password": {"w1.tmp.13689": self.wallet_bytes(password=None)},
            "empty": {"w1.tmp.13689": b""},
            "several": {"w1.tmp.70001": w1, "w1.tmp.70022": self.cut(w1), "w1.tmp.4194304": old_pw},
            "of a leftover": {"w1.tmp.70005": w1, "w1.tmp.70005.tmp.70009": self.cut(w1)},
            "of a cut leftover": {"w1.tmp.70005": self.cut(w1), "w1.tmp.70005.tmp.70009": w1},
        }.items():
            with self.subTest(case):
                for name, data in leftovers.items():
                    self.put(name, data)
                self.assertEqual(["w1"], self.listed())
                self.assertEqual((True, True, ["w1"], ["w1"]), self.check())
                self.assertEqual(leftovers, {name: self.read(name) for name in leftovers})  # none was touched
                for name in leftovers:
                    os.unlink(self.path(name))

    async def test_wallet_file_is_read_once_for_all_its_leftovers(self):
        w1 = self.wallet_bytes()
        for name in ("w1", "w1.tmp.70001", "w1.tmp.70002", "w1.tmp.70003"):
            self.put(name, w1)
        with mock.patch("electrum.daemon.is_whole_wallet_file", side_effect=lambda path: True) as is_whole:
            self.assertEqual(["w1"], self.listed())
        self.assertEqual([mock.call(self.path("w1"))], is_whole.mock_calls)

    async def test_empty_leftover_is_no_only_copy(self):
        """the first save of a new wallet, killed before its first byte: there is nothing to show"""
        self.put("w1", self.wallet_bytes())
        self.put("new.tmp.70005", b"")
        self.assertEqual(["w1"], self.listed())
        self.assertEqual((True, True, ["w1"], ["w1"]), self.check())

    # --- T2, T4: the real save

    async def test_what_a_killed_save_leaves_is_not_a_wallet(self):
        self.put("w1", self.wallet_bytes())
        wallet = self.daemon.load_wallet(self.path("w1"), self.PW)
        before = self.read("w1")
        wallet.db.put("br687", "new")
        with mock.patch("os.replace", side_effect=_Killed):
            with self.assertRaises(_Killed):
                wallet.save_db()
        leftover, = set(self.files()) - {"w1"}
        self.assertTrue(leftover.startswith("w1."), leftover)
        self.assertGreater(len(self.read(leftover)), 1024)
        self.assertEqual(before, self.read("w1"))
        self.assertEqual(["w1"], self.listed())

    async def test_a_save_that_runs_right_now(self):
        self.put("w1", self.wallet_bytes())
        self.put("w2", self.wallet_bytes(**self.SEED2))
        wallet = self.daemon.load_wallet(self.path("w1"), self.PW)
        seen = []
        real_replace = os.replace

        def replace(src, dst):
            seen.append((len(self.files()), self.listed(), self.check()))
            real_replace(src, dst)
        wallet.db.put("br687", "new")
        with mock.patch("os.replace", replace):
            wallet.save_db()
        self.assertEqual([(3, ["w1", "w2"], (True, True, ["w1", "w2"], ["w2"]))], seen)
        self.assertEqual(["w1", "w2"], self.files())
        self.assertEqual("new", self.daemon._load_wallet(self.path("w1"), self.PW, config=self.config).db.get("br687"))

    # --- T3: the password of all wallets

    async def test_a_save_that_ends_while_the_folder_is_read(self):
        """the temporary file of a save that ends between the listing of the folder and its size is not a wallet
        (review B of the track)"""
        w1 = self.wallet_bytes()
        self.put("w1", w1)
        self.put("w1.tmp.70005", w1)
        real_getsize = os.path.getsize

        def getsize(path):
            if path.endswith(".tmp.70005"):
                os.replace(path, self.path("w1"))  # the save has just finished
            return real_getsize(path)
        raised, listed = None, None
        with mock.patch("os.path.getsize", getsize):
            try:
                listed = self.listed()
            except Exception as e:
                raised = type(e).__name__
        self.assertEqual((None, ["w1"], ["w1"]), (raised, listed, self.files()))

    async def test_password_can_be_changed_for_all_wallets(self):
        w1 = self.wallet_bytes()
        leftovers = {
            "w1.tmp.70005": self.cut(w1), "w1.tmp.70006": self.wallet_bytes(password="earlier"), "w1.tmp.70007": w1}
        self.put("w1", w1)
        self.put("w2", self.wallet_bytes(**self.SEED2))
        for name, data in leftovers.items():
            self.put(name, data)
        self.assertTrue(self.daemon.update_password_for_directory(old_password=self.PW, new_password="new"))
        self.assertEqual((True, True, ["w1", "w2"], ["w1", "w2"]), self.check("new"))
        self.assertEqual(leftovers, {name: self.read(name) for name in leftovers})

    # --- T5: rename

    async def test_rename_takes_the_leftovers_along(self):
        w1 = self.wallet_bytes()
        other = self.wallet_bytes(**self.SEED2)
        self.put("w1", w1)
        self.put("w1.tmp.70005", self.cut(w1))
        self.put("w1.tmp.70005.tmp.70009", w1)
        self.put("w1.tmp.70006", w1)
        self.put("w1.tmp.70008", other)
        self.daemon.load_wallet(self.path("w1"), self.PW).unlock(self.PW)
        self.config.RECENTLY_OPEN_WALLET_FILES = [self.path("w1"), self.path("w1.tmp.70006")]
        await self.rename("w1", "x")
        # .6 was loaded as a wallet, .8 is another wallet: they are not ours to rename
        self.assertEqual(["w1.tmp.70006", "w1.tmp.70008", "x", "x.tmp.70005", "x.tmp.70005.tmp.70009"], self.files())
        self.assertEqual(["w1.tmp.70006", "w1.tmp.70008", "x"], self.listed())
        self.assertEqual((w1, other), (self.read("w1.tmp.70006"), self.read("w1.tmp.70008")))
        self.assertIsNone(self.daemon.get_wallet(self.path("w1")))

    async def test_rename_to_a_taken_name_moves_nothing(self):
        """D5: the wallet file first, then its leftovers; a rename that cannot happen moves none of them (review B)"""
        w1, x = self.wallet_bytes(), self.wallet_bytes(**self.SEED2)
        self.put("w1", w1)
        self.put("w1.tmp.70005", w1)
        self.put("x", x)
        self.daemon.load_wallet(self.path("w1"), self.PW).unlock(self.PW)
        with self.assertRaises(ValueError):
            await self.rename("w1", "x")
        self.assertEqual(["w1", "w1.tmp.70005", "x"], self.files())
        self.assertEqual((w1, x), (self.read("w1.tmp.70005"), self.read("x")))

    async def test_a_leftover_that_cannot_be_moved_stays_a_row(self):
        """D5: a leftover whose rename fails is logged and shows as its own row; the wallet's rename is done (review B)"""
        w1 = self.wallet_bytes()
        self.put("w1", w1)
        self.put("w1.tmp.70005", self.cut(w1))
        self.daemon.load_wallet(self.path("w1"), self.PW).unlock(self.PW)
        real_rename = os.rename

        def rename(src, dst, *args, **kwargs):
            if src.endswith(".tmp.70005"):
                raise PermissionError("refused by the cell")
            real_rename(src, dst, *args, **kwargs)
        raised = None
        with mock.patch("os.rename", rename):
            try:
                await self.rename("w1", "x")
            except Exception as e:
                raised = type(e).__name__
        self.assertEqual((None, ["w1.tmp.70005", "x"], ["w1.tmp.70005", "x"]), (raised, self.files(), self.listed()))

    async def test_rename_overwrites_nothing(self):
        w1 = self.wallet_bytes()
        self.put("w1", w1)
        self.put("w1.tmp.70007", self.cut(w1))
        self.put("x.tmp.70007", b"somebody's")
        self.daemon.load_wallet(self.path("w1"), self.PW)
        await self.rename("w1", "x")
        self.assertEqual(["w1.tmp.70007", "x", "x.tmp.70007"], self.files())
        self.assertEqual((self.cut(w1), b"somebody's"), (self.read("w1.tmp.70007"), self.read("x.tmp.70007")))

    # --- T6: the name for a new wallet

    async def test_new_wallet_name_forms_no_pair(self):
        self.put("wallet_1.tmp.70005", b"")
        self.assertEqual("wallet_1", util.get_new_wallet_name(self.wallet_dir))
        self.put("wallet_1.tmp.70005", b"x")
        self.assertEqual("wallet_2", util.get_new_wallet_name(self.wallet_dir))
        self.put("wallet_2.tmp.70005.tmp.70007", b"x")
        self.assertEqual("wallet_3", util.get_new_wallet_name(self.wallet_dir))

    # --- T7: a leftover that was loaded as a wallet

    async def test_leftover_loaded_as_a_wallet_stays_one(self):
        w1 = self.wallet_bytes()

        async def loaded():
            self.daemon.load_wallet(self.path("w1.tmp.70005"), self.PW)
            self.config.CURRENT_WALLET = None
            self.config.RECENTLY_OPEN_WALLET_FILES = []

        async def current():
            self.config.CURRENT_WALLET = self.path("w1.tmp.70005")
            self.config.RECENTLY_OPEN_WALLET_FILES = []

        async def recent():
            self.config.CURRENT_WALLET = self.path("w1")
            self.config.RECENTLY_OPEN_WALLET_FILES = [self.path("w1"), self.path("w1.tmp.70005")]

        async def current_by_another_path():
            # as /data/user/0 is a link to /data/data on a phone
            link = os.path.join(self.unittest_base_path, "link")
            if not os.path.islink(link):
                os.symlink(self.wallet_dir, link)
            self.config.CURRENT_WALLET = os.path.join(link, "w1.tmp.70005")
            self.config.RECENTLY_OPEN_WALLET_FILES = []

        async def remembered_by_load_wallet():
            self.daemon.load_wallet(self.path("w1.tmp.70005"), self.PW)
            await self.daemon._stop_wallet(self.path("w1.tmp.70005"))

        for state in (loaded, current, recent, current_by_another_path, remembered_by_load_wallet):
            for act in ("delete", "rename"):
                with self.subTest(state=state.__name__, act=act):
                    self.put("w1", w1)
                    self.put("w1.tmp.70005", w1)
                    self.daemon.load_wallet(self.path("w1"), self.PW)
                    await state()
                    before = self.read("w1.tmp.70005")
                    self.assertEqual(["w1", "w1.tmp.70005"], self.listed())
                    if act == "delete":
                        self.assertTrue(await self.delete("w1"))
                        self.assertEqual(["w1.tmp.70005"], self.files())
                    else:
                        await self.rename("w1", "x")
                        self.assertEqual(["w1.tmp.70005", "x"], self.files())
                    self.assertEqual(before, self.read("w1.tmp.70005"))
                await self.daemon._stop_wallet(self.path("w1.tmp.70005"))
                for name in self.files():
                    os.unlink(self.path(name))
                self.config.CURRENT_WALLET = None
                self.config.RECENTLY_OPEN_WALLET_FILES = []

    async def test_leftover_of_no_loaded_wallet_is_hidden_again(self):
        """the control of the cell above: the same files, nothing remembered"""
        w1 = self.wallet_bytes()
        self.put("w1", w1)
        self.put("w1.tmp.70005", w1)
        self.config.RECENTLY_OPEN_WALLET_FILES = [self.path("w1"), self.path("w1.tmp.70006")]
        self.assertEqual(["w1"], self.listed())

    # --- T8: names a person gives

    async def test_wallets_with_odd_names(self):
        w = self.wallet_bytes()
        for name in ("my.tmp.backup", "w.tmp.", "w.tmp.007", "w.tmp.0", "w.tmp.12a", "w.tmp12", "v.tmp.12",
                     ".tmp.70005"):
            with self.subTest(name):
                for old in self.files():
                    os.unlink(self.path(old))
                self.put("w", w)
                self.put(name, w)
                both = sorted(["w", name])
                self.assertEqual(both, self.listed())
                self.assertEqual((True, True, both, both), self.check())
                self.assertTrue(self.daemon.update_password_for_directory(old_password=self.PW, new_password="new"))
                self.assertEqual((True, True, both, both), self.check("new"))

    # --- T9: deletion

    async def test_deleting_a_wallet_leaves_no_copy_of_it(self):
        w1 = self.wallet_bytes()
        self.put("w1", w1)
        self.put("w1.tmp.70001", w1)
        self.put("w1.tmp.70002", self.cut(w1))
        self.put("w1.tmp.70003", self.wallet_bytes(password="earlier"))
        self.put("w1.tmp.70004", b"")
        self.put("w1.tmp.70001.tmp.70009", w1)
        self.put("w10", w1)
        self.put("w10.tmp.70005", w1)
        self.daemon.load_wallet(self.path("w1"), self.PW).unlock(self.PW)
        unlinked = []
        real_unlink = os.unlink

        def unlink(path, *args, **kwargs):
            unlinked.append(os.path.basename(path))
            real_unlink(path, *args, **kwargs)
        with mock.patch("os.unlink", unlink):
            self.assertTrue(await self.delete("w1"))
        self.assertEqual(["w10", "w10.tmp.70005"], self.files())
        # killed in between, the app still has the wallet: its file goes last
        self.assertEqual("w1", unlinked[-1])
        self.assertEqual(["w1.tmp.70001", "w1.tmp.70001.tmp.70009", "w1.tmp.70002", "w1.tmp.70003", "w1.tmp.70004"],
                         sorted(unlinked[:-1]))

    async def test_deletion_that_cannot_delete_a_leftover_keeps_the_wallet(self):
        w1 = self.wallet_bytes()
        real_unlink = os.unlink

        def refused(path, *args, **kwargs):
            if path.endswith(".tmp.70005"):
                raise PermissionError("refused by the cell")
            real_unlink(path, *args, **kwargs)

        def gone_meanwhile(path, *args, **kwargs):
            real_unlink(path, *args, **kwargs)
            if path.endswith(".tmp.70005"):
                raise FileNotFoundError("an own save has just finished")

        for unlink, deleted, files in ((refused, False, ["w1", "w1.tmp.70005"]), (gone_meanwhile, True, [])):
            with self.subTest(unlink.__name__):
                self.put("w1", w1)
                self.put("w1.tmp.70005", w1)
                self.daemon.load_wallet(self.path("w1"), self.PW)
                with mock.patch("os.unlink", unlink):
                    self.assertEqual(deleted, await self.delete("w1"))
                self.assertEqual(files, self.files())

    async def test_deletion_spares_another_wallet(self):
        for password in (self.PW, None):
            with self.subTest(password=password):
                other = self.wallet_bytes(password=password, **self.SEED2)
                self.put("w", self.wallet_bytes(password=password))
                self.put("w.tmp.70012", other)
                self.put("w.tmp.70013", self.wallet_bytes(password=password))
                self.daemon.load_wallet(self.path("w"), password).unlock(password)
                self.assertEqual(["w"], self.listed())
                self.assertTrue(await self.delete("w"))
                self.assertEqual(["w.tmp.70012"], self.files())
                self.assertEqual(other, self.read("w.tmp.70012"))
                self.assertEqual(["w.tmp.70012"], self.listed())
                os.unlink(self.path("w.tmp.70012"))

    KEYS = "p2wpkh:L4jkdiXszG26SUYvwwJhzGwg37H2nLhrbip7u6crmgNeJysv5FHL"

    async def test_deletion_spares_a_wallet_with_other_master_keys(self):
        """a file that can be read is a leftover only with exactly the keys of the wallet: not with none, not with some"""
        seed, keys = self.wallet_bytes(), self.wallet_bytes(text=self.KEYS)
        for case, w, other in (("imported, seed", keys, seed), ("seed, imported", seed, keys)):
            with self.subTest(case):
                self.put("w", w)
                self.put("w.tmp.70012", other)
                self.put("w.tmp.70013", w)
                self.daemon.load_wallet(self.path("w"), self.PW).unlock(self.PW)
                self.assertTrue(await self.delete("w"))
                self.assertEqual(["w.tmp.70012"], self.files())
                self.assertEqual(other, self.read("w.tmp.70012"))
                os.unlink(self.path("w.tmp.70012"))
        with self.subTest("a cosigner in common"):
            self.put("w", seed)
            self.put("w.tmp.70012", b"any")
            wallet = self.daemon.load_wallet(self.path("w"), self.PW)
            wallet.unlock(self.PW)
            with (mock.patch.object(wallet, "get_master_public_keys", lambda: ["A", "B"]),
                  mock.patch("electrum.daemon.read_master_public_keys", lambda path, password: {"A", "C"})):
                self.assertTrue(await self.delete("w"))
            self.assertEqual(["w.tmp.70012"], self.files())

    async def test_deleting_a_wallet_without_master_keys(self):
        """nothing to compare: the name decides"""
        keys = self.KEYS
        self.put("w1", self.wallet_bytes(text=keys))
        self.put("w1.tmp.70005", self.wallet_bytes(text=keys))
        self.daemon.load_wallet(self.path("w1"), self.PW).unlock(self.PW)
        self.assertTrue(await self.delete("w1"))
        self.assertEqual([], self.files())

    async def test_deleting_a_wallet_that_is_not_loaded_leaves_its_leftovers(self):
        w1 = self.wallet_bytes()
        self.put("w1", w1)
        self.put("w1.tmp.70005", w1)
        with self.assertLogs("electrum", level="INFO") as logs:
            self.assertTrue(await self.delete("w1"))
        self.assertEqual(["w1.tmp.70005"], self.files())
        self.assertEqual(["w1.tmp.70005"], self.listed())
        self.assertEqual(1, sum(f"not loaded, its 1 leftover(s) stay: {self.path('w1')}" in x for x in logs.output))

    async def test_master_public_keys_of_a_multisig_file(self):
        path = self.put("ms", json.dumps({
            "wallet_type": "2of2", "x1": {"xpub": "A", "type": "bip32"}, "x2/": {"mpk": "B"}, "x3": "?",
            "extra": {"xpub": "C"}}).encode())
        self.assertEqual({"A", "B"}, read_master_public_keys(path, None))
        self.assertEqual(set(), read_master_public_keys(self.put("i", self.wallet_bytes(text=self.KEYS)), self.PW))
        self.assertIsNone(read_master_public_keys(self.put("p", self.wallet_bytes(password="earlier")), self.PW))
        self.assertIsNone(read_master_public_keys(self.put("c", self.cut(self.wallet_bytes())), self.PW))

    # --- T10: the leftover may be the only copy

    async def test_leftover_of_a_wallet_that_is_not_whole_stays_in_sight(self):
        encrypted, plain = self.wallet_bytes(), self.wallet_bytes(password=None)

        def missing():
            os.unlink(self.path("w1"))

        def without_permission():
            os.chmod(self.path("w1"), 0)
            with self.assertRaises(PermissionError):
                self.read("w1")

        damages = {
            "missing": missing,
            "empty": lambda: self.put("w1", b""),
            "cut, encrypted": lambda: self.put("w1", self.cut(encrypted)),
            "cut in the mac": lambda: self.put("w1", encrypted[:-4]),
            "only its magic": lambda: self.put("w1", encrypted[:8]),
            "cut, plain": lambda: self.put("w1", self.cut(plain)),
            "zeros": lambda: self.put("w1", bytes(len(encrypted))),
            "without a wallet": lambda: self.put("w1", b'{"seed_version": 71}'),
            "without permission": without_permission,
        }
        for case, damage in damages.items():
            with self.subTest(case):
                self.put("w1", encrypted)
                self.put("w1.tmp.70123", encrypted)
                self.daemon.load_wallet(self.path("w1"), self.PW)
                self.assertEqual(["w1"], self.listed())
                damage()
                self.assertEqual(["w1.tmp.70123"] if case == "missing" else ["w1", "w1.tmp.70123"], self.listed())
                await self.delete("w1")
                self.assertEqual(["w1.tmp.70123"], self.files())
                self.assertEqual(encrypted, self.read("w1.tmp.70123"))

    async def test_app_makes_no_whole_wallet_of_an_empty_file(self):
        """opening an empty file writes a db without a wallet into it: the only copy must not vanish then"""
        self.put("w1", b"")
        self.put("w1.tmp.70123", self.wallet_bytes())
        self.assertEqual((False, False, ["w1.tmp.70123"], ["w1", "w1.tmp.70123"]), self.check())
        with self.assertRaises(util.WalletFileException):
            self.daemon.load_wallet(self.path("w1"), self.PW, upgrade=True)
        self.assertIn(b"seed_version", self.read("w1"))
        self.assertEqual(["w1", "w1.tmp.70123"], self.listed())

    # --- T11: the test file of test_read_write_permissions

    async def test_what_a_killed_permission_test_leaves_is_not_a_wallet(self):
        w1 = self.wallet_bytes()
        self.put("w1", w1)
        with mock.patch("os.remove", side_effect=_Killed):
            with self.assertRaises(_Killed):
                util.test_read_write_permissions(self.path("w1"))
        leftover, = set(self.files()) - {"w1"}
        self.assertEqual(b"fs r/w test", self.read(leftover))
        self.put("new name.tmptest.7", b"fs r")
        self.put("new name.tmptest.8", b"")
        self.assertEqual(["w1"], self.listed())
        self.assertEqual((True, True, ["w1"], ["w1"]), self.check())
        # by its text, too: a wallet of such a name is a wallet
        self.put("w.tmptest.9", w1)
        self.put("w.tmptest.10", b"fs r/w test!")
        self.assertEqual(["w.tmptest.10", "w.tmptest.9", "w1"], self.listed())
        # and one that is gone by the time it is read is skipped
        self.assertTrue(util.is_rw_test_file(self.path("gone.tmptest.5")))
        self.assertFalse(util.is_rw_test_file(self.path("gone")))


class TestCommandsWithDaemon(DaemonTestCase):
    TESTNET = True
    SEED = "bitter grass shiver impose acquire brush forget axis eager alone wine silver"

    async def test_wp_command_with_inmemory_wallet_has_password(self):
        cmds = Commands(config=self.config, daemon=self.daemon)
        wallet = restore_wallet_from_text__for_unittest(
            self.SEED,
            path=None,
            password="123456",
            config=self.config)['wallet']
        self.assertEqual(self.SEED, await cmds.getseed(wallet=wallet, password="123456"))

    async def test_wp_command_with_inmemory_wallet_no_password(self):
        cmds = Commands(config=self.config, daemon=self.daemon)
        wallet = restore_wallet_from_text__for_unittest(
            self.SEED,
            path=None,
            config=self.config)['wallet']
        self.assertEqual(self.SEED, await cmds.getseed(wallet=wallet))

    async def test_wp_command_with_diskfile_wallet_has_password(self):
        cmds = Commands(config=self.config, daemon=self.daemon)
        wpath = self._restore_wallet_from_text(self.SEED, password="123456", encrypt_file=True)
        basename = os.path.basename(wpath)
        await cmds.load_wallet(wallet_path=wpath, password="123456")
        wallet = self.daemon.get_wallet(wpath)
        self.assertIsInstance(wallet, Abstract_Wallet)
        self.assertEqual(self.SEED, await cmds.getseed(wallet_path=wpath, password="123456"))
        self.assertEqual(self.SEED, await cmds.getseed(wallet_path=basename, password='123456'))
        self.assertEqual(self.SEED, await cmds.getseed(wallet=wallet, password="123456"))

    async def test_wp_command_with_diskfile_wallet_no_password(self):
        cmds = Commands(config=self.config, daemon=self.daemon)
        wpath = self._restore_wallet_from_text(self.SEED, password=None)
        basename = os.path.basename(wpath)
        await cmds.load_wallet(wallet_path=wpath, password=None)
        wallet = self.daemon.get_wallet(wpath)
        self.assertIsInstance(wallet, Abstract_Wallet)
        self.assertEqual(self.SEED, await cmds.getseed(wallet_path=wpath))
        self.assertEqual(self.SEED, await cmds.getseed(wallet_path=basename))
        self.assertEqual(self.SEED, await cmds.getseed(wallet=wallet))


class TestLoadWallet(DaemonTestCase):

    async def test_simple_load(self):
        path1 = self._restore_wallet_from_text("9dk", password=None)
        wallet1 = self.daemon.load_wallet(path1, password=None)
        await self.daemon._stop_wallet(path1)

    async def test_password_checks_for_no_password(self):
        real_password = None
        path1 = self._restore_wallet_from_text("9dk", password=real_password)
        # load_wallet will not validate the password arg unless needed for storage.decrypt():
        wallet1 = self.daemon.load_wallet(path1, password="garbage")
        await self.daemon._stop_wallet(path1)
        # unless force_check_password is set:
        with self.assertRaises(util.InvalidPassword):
            wallet1 = self.daemon.load_wallet(path1, password="garbage", force_check_password=True)

        wallet1 = self.daemon.load_wallet(path1, password=real_password)
        await self.daemon._stop_wallet(path1)

        wallet1 = self.daemon.load_wallet(path1, password=real_password, force_check_password=True)
        await self.daemon._stop_wallet(path1)

        # load_wallet will not validate the password arg if wallet is already loaded, unless force_check_password
        wallet1 = self.daemon.load_wallet(path1, password=real_password)
        wallet1 = self.daemon.load_wallet(path1, password="garbage")
        with self.assertRaises(util.InvalidPassword):
            wallet1 = self.daemon.load_wallet(path1, password="garbage", force_check_password=True)


    async def test_password_checks_for_ks_enc(self):
        real_password = "1234"
        path1 = self._restore_wallet_from_text("9dk", password=real_password, encrypt_file=False)
        # load_wallet will not validate the password arg unless needed for storage.decrypt():
        wallet1 = self.daemon.load_wallet(path1, password="garbage")
        await self.daemon._stop_wallet(path1)
        # unless force_check_password is set:
        with self.assertRaises(util.InvalidPassword):
            wallet1 = self.daemon.load_wallet(path1, password="garbage", force_check_password=True)

        wallet1 = self.daemon.load_wallet(path1, password=real_password)
        await self.daemon._stop_wallet(path1)

        wallet1 = self.daemon.load_wallet(path1, password=real_password, force_check_password=True)
        await self.daemon._stop_wallet(path1)

        # load_wallet will not validate the password arg if wallet is already loaded, unless force_check_password
        wallet1 = self.daemon.load_wallet(path1, password=real_password)
        wallet1 = self.daemon.load_wallet(path1, password="garbage")
        with self.assertRaises(util.InvalidPassword):
            wallet1 = self.daemon.load_wallet(path1, password="garbage", force_check_password=True)


    async def test_password_checks_for_sto_enc(self):
        real_password = "1234"
        path1 = self._restore_wallet_from_text("9dk", password=real_password, encrypt_file=True)

        with self.assertRaises(util.InvalidPassword):
            wallet1 = self.daemon.load_wallet(path1, password="garbage")

        with self.assertRaises(util.InvalidPassword):
            wallet1 = self.daemon.load_wallet(path1, password="garbage", force_check_password=True)

        wallet1 = self.daemon.load_wallet(path1, password=real_password)
        await self.daemon._stop_wallet(path1)

        wallet1 = self.daemon.load_wallet(path1, password=real_password, force_check_password=True)
        await self.daemon._stop_wallet(path1)

        # load_wallet will not validate the password arg if wallet is already loaded, unless force_check_password
        wallet1 = self.daemon.load_wallet(path1, password=real_password)
        wallet1 = self.daemon.load_wallet(path1, password="garbage")
        with self.assertRaises(util.InvalidPassword):
            wallet1 = self.daemon.load_wallet(path1, password="garbage", force_check_password=True)

    async def test_mainnet_testnet_mixup(self):
        """version bytes in addresses, xpubs, etc. differ between mainnet and testnet.
        If the user tries to open a wallet for a different chain, try to show a reasonable error message.
        """
        # we are on mainnet, and will try to open testnet wallets:
        assert constants.net.TESTNET is False

        # case 1: fresh wallet created on wrong network
        with mock.patch("electrum.constants.net", constants.BitcoinTestnet):
            path = self._restore_wallet_from_text("9dk", password=None)
        with self.assertRaises(util.WalletFileException):
            wallet = self.daemon.load_wallet(path, password=None, upgrade=True)

        # case 2: existing older wallet (db v57) that gets populated with 'genesis_blockhash' in convert_version_71
        path = self.get_wallet_file_path("client_4_5_2_9dk_with_ln")
        with self.assertRaises(util.WalletFileException):
            wallet = self.daemon.load_wallet(path, password=None, upgrade=True)

        # case 3: existing older wallet (db v18) that gets populated with 'genesis_blockhash' in convert_version_71
        # // this test does not work:  convert_version_20 raises InvalidMasterKeyVersionBytes
        # path = self.get_wallet_file_path("client_3_3_8_xpub_with_realistic_history")
        # with self.assertRaises(util.WalletFileException):
        #     wallet = self.daemon.load_wallet(path, password=None, upgrade=True)
