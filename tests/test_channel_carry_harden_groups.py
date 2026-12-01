"""Track carry-harden round 1 (written by review B) (BR-339, plan v1 D5 «every record of EVERY losing group»): reviewer A's row, written by review B
as the killing cell of A's predicted breaks M-TWO-GROUPS (rule 4′ only when exactly two groups) and M-FIRST-GROUP (only the first
losing group checked). Three groups at the top ctn, the unordered (carried, `{}`) record in the SECOND losing group: the track's
hand rows have at most two groups, and its contrast sweep stops at three records (a third group plus a two-member loser needs four).

Added to tests/ by the coordinator in round 1 of carry-harden (cause: proof). Expected values typed by hand: the base gives `clean` (the laundering shape),
the product must give `conflict`, in every input order (also bypassing saved_state_top's sort, straight into the verdict).
"""
import itertools

from electrum.lnworker import saved_state_verdict, saved_state_top

from . import ElectrumTestCase
from . import test_channel_carry_harden as ch
from .test_channel_state_restore import rec, verdict, N1


class TestReviewBRuleFourPrimeThreeGroups(ElectrumTestCase):

    def test_three_groups_the_unordered_record_in_the_second_loser(self):
        cands = ((rec(7), {N1: 6}), (rec(7, 'stale'), {N1: 4}), (rec(7, 'final'), {N1: 5}),
                 (rec(7, 'final', saved_at=1_700_000_001), {}))
        orders = list(itertools.permutations(cands))
        base = ch.base_verdict_fn()
        got_base = [base(saved_state_top(o), {}).verdict for o in orders]
        got_merged = [verdict(*o) for o in orders]
        got_raw = [saved_state_verdict([{'r': raw.hex(), 'seen': dict(seen)} for raw, seen in o], {}).verdict for o in orders]
        self.assertEqual((['clean'] * 24, ['conflict'] * 24, ['conflict'] * 24), (got_base, got_merged, got_raw))
