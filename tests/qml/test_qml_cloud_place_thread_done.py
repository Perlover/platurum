"""Platurum, BR-260 slice 2a (track cloud-place, fix round 1: review A P-1 = review B F2 — adopted from reviewer B's cells
`.apk-build/evidence/cloud-place/review-B/cells/test_review_b_thread_done.py`): plan v2 E1 — both new cloud workers end
with the ROUTER's thread_done() in `finally`, on their FAILURE paths too (the frozen contract of qecloud: a thread that
called the cloud calls thread_done() before it ends; on the phone a worker that touched Java and does not detach aborts
the app). P5 / P9 measure it on success only; P4 / P9b drive the failures but assert the text and the store.

Behaviour, over the REAL QEChannelBackup / QEChannelBackupRestore, PlainCloud behind the real router and slice 1's spy base
(it records the thread of every thread_done the router hands it):
- addCloud whose ensure_file raises (no_access, io): the worker `channel-backup-cloud` reached the base's AND the cloud's
  thread_done once per tap, and the row says `refused`;
- a find whose newest file raises on read (io, no_access): the worker `channel-restore-cloud` reached both once per tap,
  and the page stays on «find».
The expected counts are typed (one per tap), never read from the code.
Red under a break (review B, `.apk-build/evidence/cloud-place/review-B/out/`): thread_done moved out of `finally` into the
success path — of the addCloud worker → mut-ma_backup_td_success_only.log, of the find's worker →
mut-ma_restore_td_success_only.log (each cell red by its assertion, every product cell green).
"""
from . import test_qml_cloud_place as cp


class TestEnsureFileFailingEndsWithTheRouter(cp._Cloud, cp._WriterCase):

    async def test_p4_failures_reach_thread_done(self):
        lw = self.alice()
        cloud = self.new_cloud()
        b = self.make(lw, self.seam(cloud), start=False)
        got = {}
        for mode in ('no_access', 'io'):
            cloud.fail = mode
            n_base = self.base.done.count('channel-backup-cloud')
            n_cloud = cloud.done_threads.count('channel-backup-cloud')
            b.beginEdit()
            await self.tick(b)
            got[mode] = (b.cloudError, self.base.done.count('channel-backup-cloud') - n_base,
                         cloud.done_threads.count('channel-backup-cloud') - n_cloud)
            b.cancelEdit()
        self.assertEqual({'no_access': ('refused', 1, 1), 'io': ('refused', 1, 1)}, got)


class TestFindFailingEndsWithTheRouter(cp._Cloud, cp._RestoreCase):

    backup_over = cp.TestTheFind.backup_over
    folder = cp.TestTheFind.folder

    async def test_p9b_failures_reach_thread_done(self):
        chans, cloud, uris = self.folder()
        lw = self.phone()
        r = self.restore(lw, self.backup_over(lw, cloud))
        got = {}
        for mode in ('io', 'no_access'):
            cloud.fail_uris[uris['newest']] = mode
            n_base = self.base.done.count('channel-restore-cloud')
            n_cloud = cloud.done_threads.count('channel-restore-cloud')
            r.findInCloud()
            self.assertTrue(await self.until(lambda: not r.busy and r.sourceError != ''))
            got[mode] = (r.phase, self.base.done.count('channel-restore-cloud') - n_base,
                         cloud.done_threads.count('channel-restore-cloud') - n_cloud)
        self.assertEqual({'io': ('find', 1, 1), 'no_access': ('find', 1, 1)}, got)
