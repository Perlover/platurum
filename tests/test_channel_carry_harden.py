"""Platurum, track carry-harden (BR-337, BR-338, BR-339), plan v1 + edits E1-E5 of its check: the core's side.

- TestTheUnreadableCarry (D1, BR-337 F-A4): a stored top record this build cannot read — another record version, a cut
  record, broken hex, no 'r', a record of another channel, a malformed provenance, a mixed top — makes ITS channel travel as
  its id only with no `known`; the stored entry is not touched; a readable channel beside it is carried as before.
- TestTheEvents (D3, BR-338 F13 + the import branch W2): a proof written, a re-read merge, an already-present import merge
  each fire ONE 'saved_state_carry' for this wallet, after db.lock is left; nothing changed → no event.
- TestRuleFourPrime (D5, BR-339; edits E2, E5): the P1 triple never yields `clean` (pure, and through real imports in every
  order with the close check), P1d `conflict`, a carried copy inside the WINNING clean group stays `clean`, a `stale` winner
  over an unordered clean stays `stale`.
- TestTheContrast (edit E1): the base function, frozen (text of 353fd4826, its sha256 asserted), against the product over
  every set of up to three distinct records with byte variants × provenances × gap evidence — the only change is
  clean → conflict, and on every set whose losing records carry the deciding node(s) the verdict is the base's.

Real objects: the core's LNWallet (the suite's MockLNWallet) of tests/test_channel_state_restore._Restore. The expected values
come from outside the code under test: records typed by hand (record_by_hand), verdicts and tuples typed from the plan's
decisions and the board items, the frozen base text as the second implementation of the merge rule.
"""
import hashlib
import itertools
from unittest import mock

from electrum import util
from electrum.lnutil import ChannelStateRecord, STATE_CLEAN
from electrum.lnworker import (ChannelBackupSourcePackage, ChannelBackupSource, SavedStateReading, SavedStateVerdict,
                               saved_state_verdict, saved_state_top, _plain)

from .test_channel_state_backup import record_by_hand
from .test_channel_state_restore import _Restore, rec, verdict, N1, N2
from . import ElectrumTestCase

C2, C3 = b'\xc2' * 32, b'\xc3' * 32


def r(cid, kind=1, ctn=9, **kw) -> bytes:
    """a state record typed by hand (state-write plan v2 D1): kind 1 clean, 2 stale, 3 final"""
    if kind != 1:
        kw.setdefault('buckets', ((0, b'\x51' * 32, 2 ** 48 - 1 - 3),))
    return record_by_hand(cid=cid, kind=kind, ctn=ctn, **kw)


class TestTheUnreadableCarry(_Restore):

    def put(self, b, cid, records, nostate=None):
        entry = dict(b._ss_entry(cid.hex()), records=records, nostate=nostate or {})
        with b.db.lock:
            b._ss_states()[cid.hex()] = entry

    async def test_each_unreadable_shape_the_id_only_and_no_known(self):
        b = self.wallet()
        c = b'\xc1' * 32
        k2 = r(C2)
        good = r(c)
        shapes = [
            ('another record version', [{'r': r(c, version=2).hex(), 'seen': {}}]),
            ('a cut record', [{'r': good[:-1].hex(), 'seen': {}}]),
            ('broken hex', [{'r': 'zz', 'seen': {}}]),
            ('no r', [{'seen': {}}]),
            ('a record of another channel', [{'r': r(C3).hex(), 'seen': {}}]),
            ('a malformed provenance', [{'r': good.hex(), 'seen': {N1: 'x'}}]),
            ('a mixed top', [{'r': good.hex(), 'seen': {}}, {'r': r(c, version=2).hex(), 'seen': {}}]),
        ]
        got, untouched = [], []
        for name, records in shapes:
            self.put(b, c, records)
            self.put(b, C2, [{'r': k2.hex(), 'seen': {}}])
            before = _plain(b._ss_states()[c.hex()])
            try:  # a raise is a value of this cell's assertion, not the cell's own error
                got.append((name, b.wallet_carried_state_records({c, C2})))
            except Exception as e:
                got.append((name, ('raised', type(e).__name__)))
            untouched.append((name, _plain(b._ss_states()[c.hex()]) == before))
        self.assertEqual([(name, (frozenset({c, C2}), (k2,), {C2: (k2,)})) for name, _r in shapes], got)
        self.assertEqual([(name, True) for name, _r in shapes], untouched)

    async def test_a_readable_top_beside_it(self):  # the contrast: the same channel readable → carried with its known
        b = self.wallet()
        c = b'\xc1' * 32
        self.put(b, c, [{'r': r(c).hex(), 'seen': {}}])
        self.assertEqual((frozenset({c}), (r(c),), {c: (r(c),)}), b.wallet_carried_state_records({c}))


class _Events(_Restore):

    def record_events(self, b):
        """every trigger_callback the core makes: (event, the wallet is B's, db.lock held at that moment)"""
        real = util.trigger_callback
        seen = []

        def recorded(event, *args):
            seen.append((event, bool(args) and args[0] is b.wallet, b.db.lock._is_owned()))
            return real(event, *args)
        p = mock.patch.object(util, 'trigger_callback', recorded)
        p.start()
        self.addCleanup(p.stop)
        return seen

    @staticmethod
    def carry(seen):
        return [e for e in seen if e[0] == 'saved_state_carry']


class TestTheEvents(_Events):
    ONE = [('saved_state_carry', True, False)]

    async def test_a_proof_written_once(self):
        a, mine, theirs = self.old_phone(payments=2)
        k = self.clean_record(mine)
        b, cb = self.new_phone(a, mine, self.pkg(a, mine, k.to_bytes(), seq=7))
        node, cid = bytes(cb.node_id), mine.channel_id
        seen = self.record_events(b)
        rows = []
        for name, nrn, secret in (('nrn 0', 0, b'\x00' * 32), ('a wrong secret', k.ctn + 1, b'\x5a' * 32),
                                  ('our real secret', k.ctn + 1, mine.keys.per_commitment_secret(k.ctn)),
                                  ('the same proof again', k.ctn + 1, mine.keys.per_commitment_secret(k.ctn))):
            del seen[:]
            b.note_backup_reestablish(node, cid, nrn, secret)
            b._ss_check_proof(node, cid)
            rows.append((name, self.carry(seen)))
        self.assertEqual([('nrn 0', []), ('a wrong secret', []), ('our real secret', self.ONE),
                          ('the same proof again', [])], rows)

    async def test_a_reread_merge(self):
        a, mine, _t = self.old_phone()
        clean_k, stale_k = r(mine.channel_id, 1, 9), r(mine.channel_id, 2, 9)
        x = self.pkg(a, mine, stale_k, seq=15)
        b, cb = self.new_phone(a, mine, x)
        z = ChannelBackupSourcePackage(records=x.records, seq=20, node=a.node_keypair.pubkey, states=(),
                                       states_field=True, carried_ids=frozenset({mine.channel_id}), carried=(clean_k,),
                                       carried_field=True)
        self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource('records', (x,)), False),
                           SavedStateReading('file://z', True, ChannelBackupSource('records', (z,)), True)]
        seen = self.record_events(b)
        await b._ss_reread(mine.channel_id)
        first = self.carry(seen)
        del seen[:]
        await b._ss_reread(mine.channel_id)  # the same files: nothing new merged
        self.assertEqual((self.ONE, []), (first, self.carry(seen)))

    async def test_an_already_present_import_merge(self):  # W2: C-ZM4's gap reaches B here
        a, mine, _t = self.old_phone()
        k = r(mine.channel_id, 1, 9)
        b = self.wallet()
        b.import_channel_backup_packages([self.pkg(a, mine, k, seq=7)])
        seen = self.record_events(b)
        gap = self.pkg(a, mine, seq=8, states_field=False)
        b.import_channel_backup_packages([gap])
        first = self.carry(seen)
        del seen[:]
        b.import_channel_backup_packages([gap])  # the same package again: nothing merged
        self.assertEqual((self.ONE, []), (first, self.carry(seen)))


class TestRuleFourPrime(_Restore):
    """BR-339 / addendum 1 acceptance 6; N1 = the node of the packages, {} = a carried record's empty provenance"""

    async def test_p1_never_clean_in_any_order(self):
        clean5, carried, stale4 = (rec(7), {N1: 5}), (rec(7, 'stale'), {}), (rec(7, 'stale', saved_at=1_700_000_001), {N1: 4})
        got = [verdict(*order) for order in itertools.permutations((clean5, carried, stale4))]
        self.assertEqual(['conflict'] * 6, got)

    async def test_the_rows(self):
        clean5, carried_stale = (rec(7), {N1: 5}), (rec(7, 'stale'), {})
        rows = [
            ('P1a + clean@7 {N1:4}', verdict(clean5, carried_stale, (rec(7), {N1: 4})), 'conflict'),
            ('P1c without the written stale', verdict(clean5, carried_stale), 'conflict'),
            # E5: two node ids, no carried record — the one deliberate departure from acceptance 6's literal contrast
            ('P1d stale of another node only', verdict(clean5, (rec(7, 'stale'), {N2: 3}),
                                                       (rec(7, 'stale', saved_at=1_700_000_001), {N1: 4})), 'conflict'),
            # E2: a carried copy INSIDE the winning clean group — D5 is narrow, the base's verdict stays
            ('a carried copy of the winner', verdict(clean5, (rec(7, saved_at=1_700_000_002), {}), (rec(7, 'stale'), {N1: 4})),
             'clean'),
            # M-REVERSE: a stale winner over an unordered clean
            ('a stale winner over an unordered clean', verdict((rec(7, 'stale'), {N1: 6}), (rec(7), {N1: 5}),
                                                                (rec(7, saved_at=1_700_000_002), {})), 'stale'),
            # my own mutation's hole (rule 4′ with «ANY deciding node» instead of «EVERY», 0 red of 190): two deciding nodes,
            # each losing record ordered by only one of them
            ('two deciding nodes, each loser ordered by one', verdict((rec(7), {N1: 5, N2: 9}), (rec(7, 'stale'), {N1: 4}),
                                                                       (rec(7, 'stale', saved_at=1_700_000_001), {N2: 3})),
             'conflict'),
            # the coordinator's decision of 01.12 15:26: rule 4′ after rule 6 — a gap stays a gap
            ('rule-6 gap + a carried stale at the same ctn', verdict(clean5, carried_stale,
                                                                     (rec(7, 'stale', saved_at=1_700_000_001), {N1: 4}),
                                                                     nostate={N1: 6}), 'gap'),
            ('one node, mixed kinds (m5)', verdict((rec(7), {N1: 7}), (rec(7, 'stale'), {N1: 6})), 'clean'),
        ]
        self.assertEqual([(n, e) for n, _g, e in rows], [(n, g) for n, g, _e in rows])

    async def test_p1_through_real_imports_in_every_order(self):
        """A's packages (field 4) at numbers 5 (clean) and 4 (stale), B's carrier package (field 5, the stale A never put
        in a package B read) — imported one package per call, in each order; the close check refuses `conflict`"""
        a, mine, _t = self.old_phone()
        c = mine.channel_id
        x5 = self.pkg(a, mine, r(c, 1, 9), seq=5)
        x4 = self.pkg(a, mine, r(c, 2, 9, saved_at=1_700_000_001), seq=4)
        z = ChannelBackupSourcePackage(records=x5.records, seq=20, node=a.node_keypair.pubkey, states=(),
                                       states_field=True, carried_ids=frozenset({c}), carried=(r(c, 2, 9),),
                                       carried_field=True)
        got = []
        for order in itertools.permutations((('x5', x5), ('x4', x4), ('z', z))):
            b = self.wallet()
            for _name, p in order:
                b.import_channel_backup_packages([p])
            e = b._ss_entry(c.hex())
            got.append((tuple(n for n, _p in order), saved_state_verdict(e['records'], e['nostate']).verdict,
                        b.check_close_from_saved_state(c).refusal))
        self.assertEqual([(tuple(n for n, _p in order), 'conflict', 'conflict')
                          for order in itertools.permutations((('x5', x5), ('x4', x4), ('z', z)))], got)


# the merge rule of 353fd4826 (electrum/lnworker.py, the function saved_state_verdict), byte for byte — the second
# implementation the contrast compares with; its sha256 is asserted below
BASE_VERDICT = '''def saved_state_verdict(records: Sequence[Mapping], nostate: Mapping[str, int]) -> SavedStateVerdict:
    """BR-270 (plan v4 D1, the merge rule; design §3.1.1 corrected by probe §B.2/§C.15 and the plan checks): the verdict
    of one channel from its candidates at the largest ctn M (saved_state_top) and its gap evidence `nostate`.
    Identity = (ctn, kind, digest of the commitment — clean only); never saved_at, never the secrets."""
    parsed = []
    for e in records:
        try:
            parsed.append((ChannelStateRecord.from_bytes(bytes.fromhex(e['r'])), dict(e.get('seen') or {})))
        except Exception:
            continue
    if not parsed:
        return SavedStateVerdict('none')
    m = max(rec.ctn for rec, _s in parsed)
    groups = {}  # (kind, digest or None) -> [(record, seen)]
    for rec, seen in parsed:
        if rec.ctn == m:
            key = (rec.kind, rec.commitment_digest() if rec.kind == STATE_CLEAN else None)
            groups.setdefault(key, []).append((rec, seen))
    if sum(1 for kind, _d in groups if kind == STATE_CLEAN) > 1:
        return SavedStateVerdict('conflict', ctn=m)   # rule 3: two clean commitments at one ctn — two devices (О8)
    reps = {}
    for key, members in groups.items():
        seen = {}
        for _rec, s in members:
            for node, seq in s.items():
                seen[node] = max(int(seq), seen.get(node, 0))
        if key[0] == STATE_CLEAN:
            rep = min((rec for rec, _s in members), key=lambda r: (r.saved_at, r.to_bytes()))
        else:  # rule 5: the smallest index carries the most secrets (the index counts down from START_INDEX)
            by_index = {}
            for rec, _s in members:
                prev = by_index.get(rec.revocation_index)
                if prev is not None and prev.revocation_buckets != rec.revocation_buckets:
                    return SavedStateVerdict('conflict', ctn=m)
                by_index.setdefault(rec.revocation_index, rec)
            rep = by_index[min(by_index)]
        reps[key] = (rep, seen)
    if len(reps) == 1:
        winner_key = next(iter(reps))
    else:  # rule 4: the kinds differ — ordered only by the seq of a node common to all, never another node's (M13)
        common = set.intersection(*(set(seen) for _rep, seen in reps.values()))
        if not common:
            return SavedStateVerdict('conflict', ctn=m)
        winner_key = None
        for node in sorted(common):
            ranked = sorted(reps, key=lambda k: reps[k][1][node], reverse=True)
            if reps[ranked[0]][1][node] == reps[ranked[1]][1][node]:
                return SavedStateVerdict('conflict', ctn=m)
            if winner_key is None:
                winner_key = ranked[0]
            elif winner_key != ranked[0]:
                return SavedStateVerdict('conflict', ctn=m)
    rep, seen = reps[winner_key]
    for node, seq in dict(nostate or {}).items():  # rule 6: a newer package of that node without a readable field 4
        if node not in seen or int(seq) > seen[node]:
            return SavedStateVerdict('gap', rep, seen, m)
    return SavedStateVerdict(rep.kind, rep, seen, m)
'''
BASE_VERDICT_SHA256 = 'eeecbf95836d1a12916e0da858f5406e9ecfb62139507143bfb1a2136e71c3df'


def base_verdict_fn():
    from typing import Mapping, Sequence
    from electrum.lnutil import STATE_CLEAN as _CLEAN
    ns = {'Sequence': Sequence, 'Mapping': Mapping, 'SavedStateVerdict': SavedStateVerdict,
          'ChannelStateRecord': ChannelStateRecord, 'STATE_CLEAN': _CLEAN}
    exec(compile(BASE_VERDICT, 'base-353fd4826-saved_state_verdict', 'exec'), ns)
    return ns['saved_state_verdict']


class TestTheContrast(ElectrumTestCase):
    """edit E1: records with byte variants (the same identity at two saved_at), so a group can hold several records"""
    ALPHABET = {
        'C': rec(7), 'C2': rec(7, saved_at=1_700_000_002), 'CB': rec(7, commitment=b'\xab' * 125),
        'S': rec(7, 'stale'), 'S2': rec(7, 'stale', saved_at=1_700_000_002),
        'F': rec(7, 'final'), 'F2': rec(7, 'final', saved_at=1_700_000_002),
    }
    SEEN = ({N1: 4}, {N1: 5}, {N1: 6}, {N1: 5, N2: 9}, {N2: 3}, {})
    NOSTATE = ({}, {N1: 5}, {N1: 7})  # {N1: 7}: newer than every number of the alphabet — rule 6 gives `gap`

    @staticmethod
    def losing_ordered(cands, v) -> bool:
        """the plan's condition (D5, E1 (ii)), typed here: a rule-4 winner exists, and every record outside the winner's
        group carries in its own provenance every node common to the groups"""
        if v.record is None or v.verdict in ('conflict', 'none'):
            return True
        groups = {}
        for raw, seen in cands:
            x = ChannelStateRecord.from_bytes(raw)
            groups.setdefault((x.kind, x.commitment_digest() if x.kind == STATE_CLEAN else None), []).append(seen)
        if len(groups) == 1:
            return True
        common = set.intersection(*(set().union(*(set(s) for s in members)) for members in groups.values()))
        w = v.record
        win = (w.kind, w.commitment_digest() if w.kind == STATE_CLEAN else None)
        return all(common <= set(s) for key, members in groups.items() if key != win for s in members)

    def test_the_frozen_text_is_the_base(self):
        self.assertEqual(BASE_VERDICT_SHA256, hashlib.sha256(BASE_VERDICT.encode()).hexdigest())

    def test_the_sweep(self):
        base = base_verdict_fn()
        names = sorted(self.ALPHABET)
        sets = diffs = 0
        pairs, unexplained = set(), []
        for k in (1, 2, 3):
            for combo in itertools.combinations(names, k):
                for seens in itertools.product(range(len(self.SEEN)), repeat=k):
                    cands = [(self.ALPHABET[n], dict(self.SEEN[i])) for n, i in zip(combo, seens)]
                    top = saved_state_top(cands)
                    for nostate in self.NOSTATE:
                        sets += 1
                        old = base(top, nostate)
                        new = saved_state_verdict(top, nostate).verdict
                        if old.verdict != new:
                            diffs += 1
                            pairs.add((old.verdict, new))
                        if self.losing_ordered(cands, old) and old.verdict != new:
                            unexplained.append((combo, seens, nostate, old.verdict, new))
        print(f'carry-harden contrast: {sets} sets, {diffs} differ')
        self.assertEqual(({('clean', 'conflict')}, []), (pairs, unexplained))
