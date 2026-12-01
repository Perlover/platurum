"""Track carry-harden round 1 (written by review B) (BR-339, plan v1 D5 «every record of every losing group»): the killing cells of the reviewer's
mutation M-B1 — rule 4′ narrowed to losing groups of kind `stale` (a `final` loser — WE_ARE_TOXIC / CLOSED, lnchannel.py
state_backup_record — left out). Every hand row of rule 4′ in the track's cells has a `stale` loser, and the contrast sweep
asserts only «no change outside the predicate», so a narrowing of the rule is measured by nothing there.

Added to tests/ by the coordinator in round 1 of carry-harden (cause: proof). Expected values typed by hand from BR-339 / plan v1 D5: the base gives
`clean` (the laundering shape), the product must give `conflict`.
"""
import itertools

from electrum.lnworker import saved_state_verdict, saved_state_top

from . import ElectrumTestCase
from . import test_channel_carry_harden as ch
from .test_channel_state_restore import rec, verdict, N1


class TestReviewBRuleFourPrimeFinal(ElectrumTestCase):

    def test_p1_final_never_clean_in_any_order(self):
        """P1 with the toxic/closed kind: clean@7 {N1:5} + a carried final@7 {} + a written final@7 {N1:4} (other saved_at)"""
        clean5 = (rec(7), {N1: 5})
        carried_final = (rec(7, 'final'), {})
        final4 = (rec(7, 'final', saved_at=1_700_000_001), {N1: 4})
        orders = list(itertools.permutations((clean5, carried_final, final4)))
        base = ch.base_verdict_fn()
        got_base = [base(saved_state_top(o), {}).verdict for o in orders]
        got = [verdict(*o) for o in orders]
        self.assertEqual((['clean'] * 6, ['conflict'] * 6), (got_base, got))

    def test_the_sweep_the_other_way(self):
        """the half the track's sweep does not assert: wherever the base gives `clean` and a record of a losing group lacks a
        deciding node in its own provenance (the track's own typed predicate `losing_ordered`), the product gives `conflict`;
        the kinds of the losing groups met there are both `stale` and `final`"""
        base = ch.base_verdict_fn()
        alphabet, seen_set, nostates = ch.TestTheContrast.ALPHABET, ch.TestTheContrast.SEEN, ch.TestTheContrast.NOSTATE
        losing_ordered = ch.TestTheContrast.losing_ordered
        missed, kinds = [], set()
        for k in (1, 2, 3):
            for combo in itertools.combinations(sorted(alphabet), k):
                for seens in itertools.product(range(len(seen_set)), repeat=k):
                    cands = [(alphabet[n], dict(seen_set[i])) for n, i in zip(combo, seens)]
                    top = saved_state_top(cands)
                    for nostate in nostates:
                        old = base(top, nostate)
                        if old.verdict != 'clean' or losing_ordered(cands, old):
                            continue
                        kinds |= {n[0] for n in combo if n[0] != 'C'}
                        new = saved_state_verdict(top, nostate).verdict
                        if new != 'conflict':
                            missed.append((combo, seens, nostate, new))
        self.assertEqual(([], ['F', 'S']), (missed[:5], sorted(kinds)))
