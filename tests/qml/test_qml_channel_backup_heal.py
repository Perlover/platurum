"""Platurum (BR-426, track crash-v56-426, plan v3 D2 and §5 K3; plan check v2 N5): what the channel backup does with a
place that a broken write left behind — no forced rewrite after the cure is needed only if these hold.

Before the cure, pyjnius could run one place's Java call on another place's object (two IO threads at once): a place's
file truncated by its own 'wt' open could stay EMPTY while its bytes went into another place's file; a death between the
truncate and the write leaves the same empty file (the incomplete round of the reproduced crash); a write cut in the
middle leaves a CUT file. Behaviour, the real QEChannelBackup over the harness of tests/qml/test_qml_channel_backup_writer.py
(PlainDocuments, the core's events): (a) a place written, its file emptied, the next load of the wallet (a new object:
its first round reads every place) → written again, the file holds the package, `written and read back`; (b) the same
through verify_if_stale (the app back in front) with VERIFY_FRESH patched short → written again; (c) a cut file at the
next load → the place's error `unreadable` and the file left as it was (its bytes compared). Waits are hang guards;
the assertions read the file's bytes and the store.
"""
import hashlib
import os
from unittest import mock

from electrum.gui.qml import qechannelbackup as cbm

from .test_qml_channel_backup_writer import _Case, sha


class TestAPlaceLeftBehindByABrokenWrite(_Case):

    async def _written_place(self):
        lw = self.alice()
        own, _t = self.pair(lw, own=True, seed=b'\x07' * 32)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.written(lw, path)
        return lw, own, path, b

    async def test_a_an_emptied_place_is_written_again_at_the_next_load(self):
        lw, own, path, b = await self._written_place()
        seq = self.place(lw)['written_seq']
        open(path, 'wb').close()  # emptied: the 'wt' open of a write whose bytes went elsewhere
        b.stop(join=3)
        with self.assertLogs('electrum.gui.qml.qechannelbackup', level='INFO') as logs:
            b = self.make(lw)  # the next load: its first round reads every place
            await self.until(lambda: os.path.getsize(path) > 0 and 'f1' in b._verified)
        # a new object numbers its package anew (plan v2 Р-С of backup-places: the next number, saved before the write)
        self.assertEqual((None, seq + 1), (self.place(lw)['error'], self.place(lw)['written_seq']))
        pkg = self.records_in(lw, path)
        self.assertEqual(([lw.create_channel_backup(own.channel_id).to_bytes()], seq + 1), (pkg.records, pkg.seq))
        self.assertEqual(1, sum('channel backup: place f1 written and read back' in line for line in logs.output))

    async def test_b_an_emptied_place_is_written_again_when_the_app_comes_back(self):
        lw, own, path, b = await self._written_place()
        package = open(path, 'rb').read()
        open(path, 'wb').close()
        with mock.patch.object(cbm, 'VERIFY_FRESH', -1.0):
            r0 = b.rounds_run
            b.verify_if_stale()  # the app back in front (WalletMainView), every written place stale
            await self.until(lambda: b.rounds_run > r0 and os.path.getsize(path) > 0)
        self.assertEqual((hashlib.sha256(package).hexdigest(), None), (sha(path), self.place(lw)['error']))
        self.assertEqual([lw.create_channel_backup(own.channel_id).to_bytes()], self.records_in(lw, path).records)

    async def test_c_a_cut_place_is_shown_and_left_as_it_is_at_the_next_load(self):
        lw, own, path, b = await self._written_place()
        data = open(path, 'rb').read()
        with open(path, 'wb') as f:
            f.write(data[:len(data) // 2])  # a write cut in the middle
        cut = (sha(path), os.path.getsize(path))
        b.stop(join=3)
        b = self.make(lw)
        await self.until(lambda: self.place(lw)['error'] == 'unreadable')
        self.assertEqual(('unreadable', cut), (self.place(lw)['error'], (sha(path), os.path.getsize(path))))
