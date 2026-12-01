"""Platurum, track behind-stale (BR-334), plan v1 + edits of its check: a restore from the record of a channel a backup
place proved behind never offers «close it yourself» with that (revoked) commitment.

Behaviour, real objects (the harness of tests/test_channel_state_restore.py): the old phone A holds a real channel of
tests/lnhelpers.create_test_channels; BR-328's mark is put on it as the core stores it (the key typed here); its record is
made by the code under test (Channel.state_backup_record); the new phone B, a second wallet of the same words, imports it
through import_channel_backup_packages, as the restore page does, and asks check_close_from_saved_state /
close_channel_from_saved_state. Expected values come from outside the code under test: verdicts and refusals typed from
plan v1 D1 and the merge rule of BR-270 (the largest ctn first), A's own force_close_tx() for the contrast, the broadcast
recorder of the harness.
- TestTheBehindRestore R1: the node off — refusal `stale`, nothing broadcast; the contrast without the mark: sent, the
  broadcast is A's force-close.
- R2: the behind record against an older clean record of the same channel in another place — the larger ctn decides,
  in either import order (edit E1 as the coordinator modified it: no row pins merge rule 4 at equal ctn, BR-339).
"""
from .test_channel_state_restore import _Restore

BEHIND = 'platurum_behind'  # BR-328's mark, typed here


class TestTheBehindRestore(_Restore):

    async def test_r1_a_restore_from_the_behind_record_asks_the_node(self):
        a, mine, theirs = self.old_phone()  # one payment: ctn 2
        mine.storage[BEHIND] = {'ctn': 4, 'final': False}  # a place holds ctn 4: our 2 is revoked
        r = mine.state_backup_record(self.stamp)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        check = b.check_close_from_saved_state(mine.channel_id)
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual((('stale', 'stale', 2, None), (False, 'stale'), []),
                         ((check.refusal, check.verdict, check.ctn, check.digest), (out.published, out.refusal),
                          self.broadcast))

    async def test_r1_contrast_not_behind_closes(self):
        a, mine, theirs = self.old_phone()
        r = mine.state_backup_record(self.stamp)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, r.to_bytes(), seq=7))
        out = await b.close_channel_from_saved_state(mine.channel_id, trigger='person')
        self.assertEqual(((True, 'sent', None), [mine.force_close_tx().txid()]),
                         ((out.published, out.state, out.refusal), self.broadcast))

    async def test_r2_the_larger_ctn_decides(self):
        a, mine, theirs = self.old_phone()  # ctn 2
        older = mine.state_backup_record(self.stamp)  # clean at 2, written to a place before
        self.pay(mine, theirs, 1)  # ctn 4
        mine.storage[BEHIND] = {'ctn': 6, 'final': False}
        behind = mine.state_backup_record(self.stamp)
        self.assertEqual((('clean', 2), ('stale', 4)), ((older.kind, older.ctn), (behind.kind, behind.ctn)))
        got = []
        for name, seqs in (('older first', (5, 6)), ('behind first', (6, 5))):
            p_old = self.pkg(a, mine, older.to_bytes(), seq=seqs[0])
            p_new = self.pkg(a, mine, behind.to_bytes(), seq=seqs[1])
            order = (p_old, p_new) if name == 'older first' else (p_new, p_old)
            b, _cb = self.new_phone(a, mine, *order)
            check = b.check_close_from_saved_state(mine.channel_id)
            got.append((name, check.verdict, check.ctn, check.refusal))
        self.assertEqual([('older first', 'stale', 4, 'stale'), ('behind first', 'stale', 4, 'stale')], got)
