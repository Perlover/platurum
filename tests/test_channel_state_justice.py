"""Platurum BR-297 (track state-justice, plan v1 D1 + check E1): a channel restored from a saved-state backup whose node
publishes a REVOKED commitment — the backup builds the sweep of the node's to_local with the secret from the saved state.

A — the old phone with a REAL channel (`old_phone`: the peer's side is a real Channel too, `theirs`); B — a new wallet of
the same words that imports A's package. Expected values come from OUTSIDE the code under test: the peer's own channel
(`theirs`) says where its to_local is in its commitment, which key its IF branch holds, and what it is worth; the
latest commitment of the peer is the one its channel signs now."""

import dataclasses
import logging
import threading
from unittest import mock

from electrum.lnutil import LOCAL, REMOTE, RevocationStore
from electrum.transaction import Transaction

from . import test_channel_state_restore as _core
from .test_channel_state_restore import _Restore


class _Justice(_Restore):

    def setup_pair(self, payments=1):
        """A's channel after `payments` payments; the peer's commitment of that moment (`old`), one more payment (it is
        revoked now), the peer's latest; B restored from A's clean record of after the last payment"""
        a, mine, theirs = self.old_phone(payments)
        old = Transaction(theirs.force_close_tx().serialize())  # signed, as the chain sees it
        old_ctn = theirs.get_latest_ctn(LOCAL)
        self.pay(mine, theirs, payments)
        latest = Transaction(theirs.force_close_tx().serialize())
        self.a, self.mine, self.theirs, self.old, self.old_ctn, self.latest = a, mine, theirs, old, old_ctn, latest
        return a, mine, theirs

    def restore(self, rec=None, *records):
        rec = rec if rec is not None else self.clean_record(self.mine)
        b, cb = self.new_phone(self.a, self.mine, self.pkg(self.a, self.mine, rec.to_bytes(), *[r.to_bytes() for r in records],
                                                          seq=7))
        return b, cb

    def peer_to_local(self, ctx):
        """the peer's OWN view of its to_local in its commitment `ctx`: (prevout, witness script, value)"""
        infos = self.theirs.create_sweeptxs_for_our_ctx(ctx)
        prevout, info = next((k, v) for k, v in infos.items() if v is not None and v.name == 'our_ctx_to_local')
        return prevout, bytes(info.txin.witness_script), info.txin.value_sats()

    @staticmethod
    def of_kind(rec, kind):
        return _core.TestK2K3EvidenceOverAPublishedCommitment.of_kind(rec, kind)


class TestJustice(_Justice):

    async def test_j1_a_revoked_commitment_of_the_node_is_swept(self):
        """J1: the node's revoked commitment → the sweep of its to_local: the peer's own prevout, the private key of the
        IF-branch key in the peer's own script, the value the peer's channel holds there; no CSV on the input (the
        revocation branch has none)"""
        self.setup_pair()
        b, cb = self.restore()
        found = cb.revoked_ctx_sweep(self.old)
        prevout, script, value = self.peer_to_local(self.old)
        from electrum_ecc import ECPrivkey
        txin = found[1].txin
        self.assertEqual((prevout, 'to_local_for_revoked_ctx', False, script, script[2:35], value),
                         (found[0], found[1].name, found[1].can_be_batched, bytes(txin.witness_script),
                          ECPrivkey(txin.privkey).get_public_key_bytes(compressed=True), txin.value_sats()))
        self.assertEqual(0xffffffff - 2, txin.nsequence)

    async def test_j2_every_kind_of_record(self):
        """J2: clean, stale and final records all carry the secrets — the same sweep from each"""
        self.setup_pair()
        prevout, _script, _value = self.peer_to_local(self.old)
        got = []
        for kind in ('clean', 'stale', 'final'):
            rec = self.clean_record(self.mine)
            b, cb = self.restore(rec if kind == 'clean' else self.of_kind(rec, kind))
            found = cb.revoked_ctx_sweep(self.old)
            got.append(found[0] if found else None)
        self.assertEqual([prevout] * 3, got)

    async def test_j3_the_latest_commitment_of_the_node_is_not_swept(self):
        """J3 (S6c in cells): the node's latest (unrevoked) commitment → nothing; today's to_remote sweep stays"""
        self.setup_pair()
        b, cb = self.restore()
        cb.get_funding_tx = lambda: self.old  # a seam: the anchor to_remote path only reads its locktime
        sweeps = cb.create_sweeptxs_for_their_ctx(self.latest)
        self.assertEqual((None, ['remote_anchor', 'their_ctx_to_remote_backup']),
                         (cb.revoked_ctx_sweep(self.latest), sorted(v.name for v in sweeps.values())))

    async def test_j4_wrong_or_missing_secrets_build_nothing_and_today_stays(self):
        """J4 + check E1: a flipped secret, a wrong delayed basepoint, an off-curve basepoint, no buckets, no entry → no
        justice sweep, no exception — and today's to_remote sweeps of that commitment come back whatever justice did"""
        self.setup_pair()
        rec = self.clean_record(self.mine)
        flipped = tuple((bk, bytes([s[0] ^ 1]) + s[1:], i) for bk, s, i in rec.revocation_buckets)
        other_point = self.theirs.config[LOCAL].payment_basepoint.pubkey  # a valid point, not the delayed basepoint
        cases = {
            'flipped secret': dataclasses.replace(rec, revocation_buckets=flipped),
            'wrong basepoint': dataclasses.replace(rec, remote_delayed_basepoint=other_point),
            'off-curve basepoint': dataclasses.replace(rec, remote_delayed_basepoint=b'\x05' + b'\x11' * 32),
            'no buckets': dataclasses.replace(rec, revocation_buckets=(), revocation_index=RevocationStore.START_INDEX),
        }
        got = {}
        for name, r in cases.items():
            b, cb = self.restore(r)
            cb.get_funding_tx = lambda: self.old
            sweeps = cb.create_sweeptxs_for_their_ctx(self.old)
            got[name] = sorted(v.name for v in sweeps.values())
        b, cb = self.restore()
        with b.db.lock:
            b.db.get_dict('imported_channel_states').pop(self.mine.channel_id.hex())
        cb.get_funding_tx = lambda: self.old
        got['no entry'] = sorted(v.name for v in cb.create_sweeptxs_for_their_ctx(self.old).values())
        self.assertEqual({k: ['remote_anchor', 'their_ctx_to_remote_backup'] for k in list(cases) + ['no entry']}, got)

    async def test_j5_the_record_with_the_most_secrets_is_used(self):
        """J5: two records of the channel in the entry — the one with the smaller revocation_index is read: a record with
        no secrets (index at the start) first, the full stale record after it"""
        self.setup_pair(payments=2)
        rec = self.clean_record(self.mine)
        stale = self.of_kind(rec, 'stale')
        empty = dataclasses.replace(rec, revocation_buckets=(), revocation_index=RevocationStore.START_INDEX)
        b, cb = self.restore(empty)
        self.assertIsNone(cb.revoked_ctx_sweep(self.old))  # the empty record alone cannot
        with b.db.lock:
            entry = dict(b.db.get_dict('imported_channel_states')[self.mine.channel_id.hex()])
            entry['records'] = list(entry['records']) + [{'r': stale.to_bytes().hex(), 'seen': {}}]
            b.db.get_dict('imported_channel_states')[self.mine.channel_id.hex()] = entry
        self.assertEqual((rec.revocation_index, self.peer_to_local(self.old)[0]),
                         (b.saved_state_justice_record(self.mine.channel_id).revocation_index,
                          cb.revoked_ctx_sweep(self.old)[0]))

    async def test_j6_no_secret_reaches_the_log(self):
        """J6: every logger at DEBUG through J1/J3/J4's paths — no bucket secret and no derived secret in hex"""
        self.setup_pair()
        rec = self.clean_record(self.mine)
        secret = None
        store = RevocationStore({'index': rec.revocation_index, 'buckets': {}})
        from electrum.lnutil import ShachainElement
        for bk, s, i in rec.revocation_buckets:
            store.buckets[bk] = ShachainElement(s, i)
        secret = store.retrieve_secret(RevocationStore.START_INDEX - self.old_ctn)
        lines = []

        class H(logging.Handler):
            def emit(self, record):
                lines.append(record.getMessage())
        h = H(level=logging.DEBUG)
        root = logging.getLogger()
        old_level = root.level
        root.addHandler(h)
        root.setLevel(logging.DEBUG)
        try:
            for r in (rec, dataclasses.replace(rec, remote_delayed_basepoint=b'\x05' + b'\x11' * 32)):
                b, cb = self.restore(r)
                cb.get_funding_tx = lambda: self.old
                for ctx in (self.old, self.latest):
                    cb.create_sweeptxs_for_their_ctx(ctx)
                    cb.get_ctx_sweep_info(ctx)
        finally:
            root.removeHandler(h)
            root.setLevel(old_level)
        text = '\n'.join(lines)
        secrets = [s.hex() for _b, s, _i in rec.revocation_buckets] + [secret.hex()]
        self.assertEqual((True, []), (len(lines) > 0, [s for s in secrets if s in text]))

    async def test_j7_the_shared_config_is_not_written(self):
        """J7 (plan v1 P1): the record's delayed basepoint goes into a copy — the backup's own remote config keeps its
        stub after a sweep was built"""
        self.setup_pair()
        b, cb = self.restore()
        self.assertIsNotNone(cb.revoked_ctx_sweep(self.old))
        self.assertIsNone(cb.config[REMOTE].delayed_basepoint.pubkey)

    async def test_j8_a_backup_without_payment_basepoint_builds_nothing(self):
        """J8: a v0-shaped backup (no payment_basepoint: no ctn can be read) → nothing, no exception"""
        self.setup_pair()
        b, cb = self.restore()
        from electrum.lnutil import OnlyPubkeyKeypair
        cb.config[LOCAL] = dataclasses.replace(cb.config[LOCAL], payment_basepoint=OnlyPubkeyKeypair(None))
        self.assertIsNone(cb.revoked_ctx_sweep(self.old))

    async def test_j9_the_watcher_hands_the_sweep_to_the_batcher(self):
        """J9: LNWatcher.sweep_commitment_transaction over the node's revoked commitment hands the justice input to the
        batcher (the path a backup's own to_local takes); over its latest it hands none"""
        got = {}
        for name in ('old', 'latest'):
            self.setup_pair()
            b, cb = self.restore()
            ctx = self.old if name == 'old' else self.latest
            cb.get_funding_tx = lambda: self.old
            b.wallet.adb.add_transaction(ctx, allow_unrelated=True)
            handed = []
            with mock.patch.object(b.wallet.txbatcher, 'add_sweep_input', lambda key, info: handed.append(info.name)):
                await b.lnwatcher.sweep_commitment_transaction(cb.funding_outpoint.to_str(), ctx)
            got[name] = 'to_local_for_revoked_ctx' in handed
        self.assertEqual({'old': True, 'latest': False}, got)

    async def test_j10_nothing_else_is_locked_under_db_lock(self):
        """J10 (R8, plan v1 D6): the snapshot under db.lock takes neither wallet.lock nor lnworker.lock while it holds it"""
        self.setup_pair()
        b, cb = self.restore()
        held = {'db': 0}
        inside = []

        class Rec:
            def __init__(self, inner, name):
                self.inner, self.name = inner, name

            def __enter__(self):
                self.inner.acquire()
                if self.name == 'db':
                    held['db'] += 1
                elif held['db']:
                    inside.append(self.name)
                return self

            def __exit__(self, *exc):
                if self.name == 'db':
                    held['db'] -= 1
                self.inner.release()

            def acquire(self, *a, **kw):
                return self.__enter__() and True

            def release(self):
                self.__exit__()
        b.db.lock = Rec(threading.RLock(), 'db')
        b.wallet.lock = Rec(threading.RLock(), 'wallet')
        b.lock = Rec(threading.RLock(), 'lnworker')
        self.assertIsNotNone(cb.revoked_ctx_sweep(self.old))
        self.assertEqual([], inside)

    async def test_j11_a_failure_logs_its_type_once_not_revoked_logs_nothing(self):
        """J11 (review A4): every logger at DEBUG through one call each — a record whose delayed basepoint is off the curve
        (electrum_ecc refuses the point: InvalidECPointException) over the node's revoked commitment → nothing built and
        ONE line naming the exception's type only; the node's latest commitment (not revoked: the record cannot derive
        its secret — the normal case of every watcher pass) → nothing built, no line"""
        self.setup_pair()
        lines = []

        class H(logging.Handler):
            def emit(self, record):
                lines.append(record.getMessage())
        cases = {
            'off-curve basepoint, revoked ctx': (
                dataclasses.replace(self.clean_record(self.mine), remote_delayed_basepoint=b'\x05' + b'\x11' * 32), self.old),
            'not revoked ctx': (self.clean_record(self.mine), self.latest),
        }
        got = {}
        h = H(level=logging.DEBUG)
        root = logging.getLogger()
        old_level = root.level
        root.addHandler(h)
        root.setLevel(logging.DEBUG)
        try:
            for name, (rec, ctx) in cases.items():
                b, cb = self.restore(rec)
                del lines[:]
                found = cb.revoked_ctx_sweep(ctx)
                got[name] = (found, list(lines))
        finally:
            root.removeHandler(h)
            root.setLevel(old_level)
        self.assertEqual({'off-curve basepoint, revoked ctx': (None, ['saved state: no justice sweep: InvalidECPointException']),
                          'not revoked ctx': (None, [])}, got)
