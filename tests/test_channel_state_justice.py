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
        self.assertEqual((prevout, 'to_local_for_revoked_ctx', True, script, script[2:35], value),
                         (found[0], found[1].name, found[1].can_be_contested, bytes(txin.witness_script),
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
        secret = store.get_secret(self.old_ctn)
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


class TestBR322TheDeleteRule(_Justice):
    """BR-322 (track justice-tails, plan v2 D1 + check E1–E3): while the node's revoked to_local, known to the wallet's
    history, may still be taken by this wallet, the imported backup that watches it is not deleted —
    by any path (`can_be_deleted`, the CLI, `remove_channel_backup`); once a spender of it is confirmed, or it is dust at
    the lowest rate (BR-764: whatever the sweep policy of the person is), today's rule. BR-770: the same for our to_remote.
    Facts are produced through the wallet's real adb: mempool (height 0), LOCAL (no height), «in a block» without SPV
    (unverified), verified, back in the mempool (reorg). Expected values: by hand."""

    def tip(self, b):
        return b.wallet.adb.get_local_height()

    @staticmethod
    def mempool(b, tx):
        b.wallet.adb.add_transaction(tx, allow_unrelated=True)
        b.wallet.adb.add_unverified_or_unconfirmed_tx(tx.txid(), 0)

    @staticmethod
    def verified(b, tx, height):
        from electrum.util import TxMinedInfo
        b.wallet.adb.add_transaction(tx, allow_unrelated=True)
        b.wallet.adb.add_verified_tx(tx.txid(), TxMinedInfo(_height=height, timestamp=1, txpos=1, header_hash='00' * 32))

    @staticmethod
    def spend(txin, address):
        """a tx spending the sweep input `txin` as the wallet signs one (sign_txin, then make_witness)"""
        from electrum.transaction import PartialTransaction, PartialTxOutput
        tx = PartialTransaction.from_io([txin], [PartialTxOutput.from_address_and_value(address, txin.value_sats() - 1500)],
                                        locktime=0, version=2, BIP69_sort=False)
        x = tx.inputs()[0]
        x.witness = x.make_witness(tx.sign_txin(0, x.privkey))
        return Transaction(tx.serialize())

    @staticmethod
    def nobody():
        from electrum import bitcoin
        return bitcoin.script_to_p2wsh(b'\x51')

    def node_delayed_spend(self, ctx):
        info = next(v for v in self.theirs.create_sweeptxs_for_our_ctx(ctx).values()
                    if v is not None and v.name == 'our_ctx_to_local')
        return self.spend(info.txin, self.nobody())

    def our_part_is_back(self, b, cb, ctx, height):
        """our to_remote of the node's commitment, swept and verified: since BR-770 it counts as well, and most cells here
        are about the node's to_local"""
        (info,) = [v for v in cb.create_sweeptxs_for_their_ctx(ctx).values() if v.name == 'their_ctx_to_remote_backup']
        self.verified(b, self.spend(info.txin, b.wallet.get_receiving_address()), height)

    async def cli_delete(self, b, cb):
        from electrum.commands import Commands
        return await Commands(config=b.config).delete_channel_backup(cb.funding_outpoint.to_str(), wallet=b.wallet)

    async def refusals(self, b, cb):
        """every remover asked once while the rule refuses: (CLI error words, the remover's exception, still there:
        the backup, its state entry, its stored record, its watcher callback)"""
        from electrum.util import UserFacingException
        cid = cb.channel_id
        try:
            await self.cli_delete(b, cb)
            cli = 'deleted'
        except UserFacingException as e:
            cli = str(e).split(' ')[:4]
        try:
            b.remove_channel_backup(cid)
            remover = 'deleted'
        except AssertionError:
            remover = 'AssertionError'
        there = (cid in b.channel_backups, cid.hex() in b.db.get_dict('imported_channel_states'),
                 cid.hex() in b.db.get_dict('imported_channel_backups'),
                 cb.funding_outpoint.to_str() in b.lnwatcher.callbacks)
        return cli, remover, there

    async def test_d1_our_justice_sweep_through_every_state(self):
        """D-1 (a–g): the rule through the node's revoked commitment and OUR justice sweep of its to_local — no spender →
        allowed; the commitment in the mempool → refused; confirmed → refused (and every remover refuses, nothing goes);
        our sweep LOCAL, in the mempool, «in a block» by the server without SPV → refused; verified → allowed; back in the
        mempool (reorg) → refused; verified again → the CLI deletes it"""
        self.setup_pair()
        b, cb = self.restore()
        tip = self.tip(b)
        got = [cb.can_be_deleted()]
        self.mempool(b, self.old)
        self.our_part_is_back(b, cb, self.old, tip - 1)  # before its parent is mined: only the to_local is left to refuse
        got.append(cb.can_be_deleted())
        self.verified(b, self.old, tip - 1)
        got.append(cb.can_be_deleted())
        refused = await self.refusals(b, cb)
        sweep = self.spend(cb.revoked_ctx_sweep(self.old)[1].txin, b.wallet.get_receiving_address())
        b.wallet.adb.add_transaction(sweep)
        got.append(cb.can_be_deleted())  # LOCAL
        b.wallet.adb.add_unverified_or_unconfirmed_tx(sweep.txid(), 0)
        got.append(cb.can_be_deleted())  # mempool
        b.wallet.adb.add_unverified_or_unconfirmed_tx(sweep.txid(), tip)
        got.append(cb.can_be_deleted())  # a block the server claims, no SPV
        self.verified(b, sweep, tip)
        got.append(cb.can_be_deleted())
        b.wallet.adb.add_unverified_or_unconfirmed_tx(sweep.txid(), 0)
        got.append(cb.can_be_deleted())  # reorg
        self.verified(b, sweep, tip)
        got.append(cb.can_be_deleted())
        await self.cli_delete(b, cb)
        self.assertEqual([True, False, False, False, False, False, True, False, True], got)
        self.assertEqual((['Cannot', 'delete', 'channel', 'backup'], 'AssertionError', (True, True, True, True)), refused)
        self.assertEqual((False, False), (cb.channel_id in b.channel_backups,
                                          cb.channel_id.hex() in b.db.get_dict('imported_channel_backups')))

    async def test_d1b_over_our_withdrawn_commitment(self):
        """D-1b (plan v2 I1 #7 «M7 ∨ pending», C-J4's fixture; fix1, review B N3 / A F-A4): our commitment from the copy
        published (`sent`: M7 refuses); withdrawn (the node answered: M7 lets go, the funding unspent → allowed); then
        the node's revoked commitment confirmed → refused by the pending justice ALONE, the publish record still
        `withdrawn`; our justice sweep of its to_local verified → allowed"""
        self.setup_pair()
        b, cb = self.restore()
        tip = self.tip(b)
        out = await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
        sent = (out.state, cb.can_be_deleted())
        b._ss_withdraw(cb, 'reachable')
        withdrawn = cb.can_be_deleted()
        self.verified(b, self.old, tip - 1)
        self.our_part_is_back(b, cb, self.old, tip - 1)
        pending = (b._ss_entry(self.mine.channel_id.hex())['published']['state'], cb.can_be_deleted())
        sweep = self.spend(cb.revoked_ctx_sweep(self.old)[1].txin, b.wallet.get_receiving_address())
        self.verified(b, sweep, tip)
        self.assertEqual((('sent', False), True, ('withdrawn', False), True),
                         (sent, withdrawn, pending, cb.can_be_deleted()))

    async def test_d2_the_nodes_delayed_spend(self):
        """D-2: the node's own delayed-branch spend of its old to_local in the mempool → refused; confirmed → allowed
        (nothing is left to take)"""
        self.setup_pair()
        b, cb = self.restore()
        tip = self.tip(b)
        self.verified(b, self.old, tip - 1)
        self.our_part_is_back(b, cb, self.old, tip - 1)
        theirs = self.node_delayed_spend(self.old)
        self.mempool(b, theirs)
        pending = cb.can_be_deleted()
        self.verified(b, theirs, tip)
        self.assertEqual((False, True), (pending, cb.can_be_deleted()))

    async def test_d3_no_pending_justice_keeps_todays_rule(self):
        """D-3 (a–e, a-bis): today's rule (allowed) — the funding unspent; a spender the server reports with a height but
        whose tx the wallet does not have — `get_spender` itself answers None for it (fix1, review A F-A3: asserted, not
        only the outcome); the node's LATEST commitment confirmed; the old commitment confirmed but no saved-state entry; the old
        commitment confirmed with a record whose delayed basepoint is off the curve (the watcher builds nothing either).
        Refused since BR-763: our own commitment (signed by the old phone) confirmed, its to_local is still to be swept.
        Since BR-770 the three with a commitment of the node are allowed only once our to_remote is back: (before, after)"""
        got = {}

        def before_and_after(b, cb, ctx):
            before = cb.can_be_deleted()
            self.our_part_is_back(b, cb, ctx, self.tip(b) - 1)
            return before, cb.can_be_deleted()
        self.setup_pair()
        b, cb = self.restore()
        got['unspent'] = cb.can_be_deleted()
        ftxid, fidx = cb.funding_outpoint.to_str().split(':')
        b.wallet.adb.db.set_spent_outpoint(ftxid, int(fidx), 'ab' * 32)
        b.wallet.adb.add_unverified_or_unconfirmed_tx('ab' * 32, self.tip(b))
        got['spender without its tx'] = (b.wallet.adb.get_spender(cb.funding_outpoint.to_str()), cb.can_be_deleted())
        for name, ctx in (('latest', self.latest), ('our own', Transaction(self.mine.force_close_tx().serialize()))):
            b, cb = self.restore()
            self.verified(b, ctx, self.tip(b) - 1)
            got[name] = before_and_after(b, cb, ctx) if name == 'latest' else cb.can_be_deleted()
        b, cb = self.restore()
        with b.db.lock:
            b.db.get_dict('imported_channel_states').pop(self.mine.channel_id.hex())
        self.verified(b, self.old, self.tip(b) - 1)
        got['no entry'] = before_and_after(b, cb, self.old)
        b, cb = self.restore(dataclasses.replace(self.clean_record(self.mine),
                                                 remote_delayed_basepoint=b'\x05' + b'\x11' * 32))
        self.verified(b, self.old, self.tip(b) - 1)
        got['broken record'] = before_and_after(b, cb, self.old)
        self.assertEqual({'unspent': True, 'spender without its tx': (None, True), 'latest': (False, True), 'our own': False,
                          'no entry': (False, True), 'broken record': (False, True)}, got)

    def coop_close(self, mine_script, their_script, fee_sat):
        """a co-operative close of the channel as both parties sign one (each side's own make_closing_tx: the same tx,
        the funding's 2-of-2 signatures of both), serialized as the chain sees it"""
        from electrum_ecc import ecdsa_der_sig_from_ecdsa_sig64
        from electrum.transaction import Sighash
        from unittest import mock
        from electrum.lnchannel import ChannelState
        # upstream #11371: a closing tx is signed in SHUTDOWN only (as the negotiation does)
        with mock.patch.object(self.mine, 'get_state', return_value=ChannelState.SHUTDOWN), \
                mock.patch.object(self.theirs, 'get_state', return_value=ChannelState.SHUTDOWN):
            our_sig, tx = self.mine.make_closing_tx(mine_script, their_script, fee_sat=fee_sat)
            their_sig, their_tx = self.theirs.make_closing_tx(their_script, mine_script, fee_sat=fee_sat)
        self.assertEqual(tx.txid(), their_tx.txid())
        for side, sig in ((LOCAL, our_sig), (REMOTE, their_sig)):
            tx.add_signature_to_txin(txin_idx=0, signing_pubkey=self.mine.config[side].multisig_key.pubkey,
                                     sig=ecdsa_der_sig_from_ecdsa_sig64(sig) + Sighash.to_sigbytes(Sighash.ALL))
        self.assertTrue(tx.is_complete())
        return Transaction(tx.serialize())

    async def test_d3c_a_coop_close_keeps_todays_rule(self):
        """D-3c (plan v2 I2 (c) «a non-commitment spender»; fix1, review B N3 / A F-A4): the funding spent by a
        co-operative close (no to_local of the node in it), verified → the wallet's spender of the funding is that
        close, no justice is built from it, today's rule (allowed); the contrast on the same pair: the node's revoked
        commitment verified instead → refused"""
        from electrum import bitcoin
        self.setup_pair()
        b, cb = self.restore()
        coop = self.coop_close(bitcoin.address_to_script(b.wallet.get_receiving_address()),
                               bitcoin.address_to_script(self.nobody()), 1000)
        self.verified(b, coop, self.tip(b) - 1)
        got = (b.wallet.adb.get_spender(cb.funding_outpoint.to_str()), cb.revoked_ctx_sweep(coop), cb.can_be_deleted())
        b2, cb2 = self.restore()
        self.verified(b2, self.old, self.tip(b2) - 1)
        self.our_part_is_back(b2, cb2, self.old, self.tip(b2) - 1)
        self.assertEqual(((coop.txid(), None, True), False), (got, cb2.can_be_deleted()))

    async def test_d3x_an_unexpected_error_allows_deletion_and_logs_its_type(self):
        """D-3x (plan v2 D1 #6; fix1, review B N4 / A F-A2): an error in `_is_something_left_to_sweep`, FORCED here — the
        floor's fee estimate raises an exception of a type the code does not know — over a pending justice (the node's
        revoked commitment verified, its to_local unspent: refused before the error) → False: deletion ALLOWED (the plan's
        choice, today's rule), and one log line per call naming the type only (never its message). Since BR-770 a server can
        cause an error as well, with a closing tx sent without its witness. The funding tx is in the history: without it an
        error refuses (tests/test_dust_close.py)"""
        self.setup_pair()
        b, cb = self.restore()
        self.verified(b, self.old, self.tip(b) - 1)
        self.our_part_is_back(b, cb, self.old, self.tip(b) - 1)
        cb.get_funding_tx = lambda: self.old  # only has to be there
        before = (cb._is_something_left_to_sweep(), cb.can_be_deleted())

        class Unforeseen(Exception):
            pass
        lines = []

        class H(logging.Handler):
            def emit(self, record):
                if 'lnchannel' in record.name:
                    lines.append(record.getMessage())
        h = H(level=logging.DEBUG)
        root = logging.getLogger()
        old_level = root.level
        root.addHandler(h)
        root.setLevel(logging.DEBUG)
        try:
            with mock.patch('electrum.fee_policy.FeePolicy.estimate_fee', side_effect=Unforeseen('a value: never logged')):
                during = (cb._is_something_left_to_sweep(), cb.can_be_deleted())
        finally:
            root.removeHandler(h)
            root.setLevel(old_level)
        self.assertEqual(((True, False), (False, True), ['no check of what is left after the close: Unforeseen'] * 2),
                         (before, during, lines))

    def with_to_local_value(self, value):
        """a copy of the node's revoked commitment with ONLY its to_local amount replaced (address, ctn kept): the chain
        cannot produce it (the signature), nothing under test reads the signature (plan v2 §4)"""
        prevout, _script, _value = self.peer_to_local(self.old)
        spk = bytes(self.old.outputs()[int(prevout.split(':')[1])].scriptpubkey)
        raw = bytearray(bytes.fromhex(self.old.serialize()))
        pos = raw.find(bytes([len(spk)]) + spk)
        self.assertEqual(-1, raw.find(bytes([len(spk)]) + spk, pos + 1))
        raw[pos - 8:pos] = int(value).to_bytes(8, 'little')
        return Transaction(bytes(raw).hex())

    @staticmethod
    def floor_estimates(b, per_kb):
        from electrum.fee_policy import FEE_ETA_TARGETS
        for target in FEE_ETA_TARGETS[:-1]:
            b.wallet.network.fee_estimates.set_data(target, per_kb)

    @staticmethod
    def batcher(b, info):
        """the REAL batcher of the watcher's sweeps: 'accepted' (the input is in its batch) or the exception's name"""
        from electrum.fee_policy import NoDynamicFeeEstimates
        from electrum.txbatcher import BelowDustLimit
        try:
            b.wallet.txbatcher.add_sweep_input('lnwatcher', info)
        except (BelowDustLimit, NoDynamicFeeEstimates) as e:
            return type(e).__name__
        batch = b.wallet.txbatcher.tx_batches[info.txin.prevout.to_str()]
        return 'accepted' if info.txin.prevout in batch.batch_inputs else 'not in the batch'

    async def test_d3f_dust_at_the_lowest_rate(self):
        """D-3f (plan v2 D1 4′ + check E1): the justice input's size by hand — the to_local script with the fixture's
        to_self_delay (`lnhelpers.create_test_channels`, one opcode OP_n): IF, 33-byte key, ELSE, OP_n, CSV, DROP, 33-byte
        key, ENDIF, CHECKSIG = 1+34+1+1+1+1+34+1+1 = 75 bytes; witness 1 + (1+71) + (1+1) + (1+75) = 151 bytes;
        84 + 151 // 4 = 121 vB; dust threshold 546. Per policy of `fee_policy.lnwatcher`, the batcher's boundary value (dust:
        value − floor fee ≤ 546) and boundary + 1: `eta:2` (floor 1 sat/vB → 121 → 667 / 668), `feerate:500`
        (⌈60.5⌉ = 61 → 607 / 608), `fixed:300` (300 → 846 / 847). At each: `can_be_deleted` and the REAL batcher with the
        network's estimates at the floor rate. The deletion has one boundary since BR-764, that of 1 sat/vB, 667 / 668: with
        `eta:2` it is the batcher's own"""
        self.setup_pair()
        cases = {'eta:2': (667, 668), 'feerate:500': (607, 608), 'fixed:300': (846, 847)}
        got = {}
        sizes = set()
        for policy, values in cases.items():
            for value in values:
                b, cb = self.restore()
                b.config.FEE_POLICY_LIGHTNING = policy
                self.floor_estimates(b, 1000)
                ctx = self.with_to_local_value(value)
                self.verified(b, ctx, self.tip(b) - 1)
                self.our_part_is_back(b, cb, ctx, self.tip(b) - 1)
                info = cb.revoked_ctx_sweep(ctx)[1]
                sizes.add(84 + len(info.txin.make_witness(71 * b'\x00')) // 4)
                got[(policy, value)] = (info.txin.value_sats(), cb.can_be_deleted(), self.batcher(b, info))
        print(f'D-3f: sizes {sorted(sizes)} vB')
        self.assertEqual({121}, sizes)
        self.assertEqual({('eta:2', 667): (667, True, 'BelowDustLimit'), ('eta:2', 668): (668, False, 'accepted'),
                          ('feerate:500', 607): (607, True, 'BelowDustLimit'), ('feerate:500', 608): (608, True, 'accepted'),
                          ('fixed:300', 846): (846, False, 'BelowDustLimit'), ('fixed:300', 847): (847, False, 'accepted')},
                         got)

    async def test_d3f_no_fee_setting_moves_the_floor(self):
        """D-3f (check E1; turned over by BR-764): neither `fee_policy.default` nor `fee_policy.lnwatcher`, changed between two
        calls on ONE object: 669 is refused and 667 is allowed with each of them"""
        got = {}
        for value in (667, 669):
            self.setup_pair()
            b, cb = self.restore()
            b.config.FEE_POLICY = 'feerate:5000'
            ctx = self.with_to_local_value(value)
            self.verified(b, ctx, self.tip(b) - 1)
            self.our_part_is_back(b, cb, ctx, self.tip(b) - 1)
            for policy in ('eta:2', 'fixed:300', 'fixed:1', 'feerate:100000', 'feerate:100', 'eta:2'):
                b.config.FEE_POLICY_LIGHTNING = policy
                got.setdefault(value, []).append(cb.can_be_deleted())
        self.assertEqual({667: [True] * 6, 669: [False] * 6}, got)

    async def test_d3f_a_mempool_sweep_policy_has_the_eta_floor(self):
        """D-3f, the `mempool:` row (plan v2 D1 4′ «`eta:*` / `mempool:*` → FEERATE_DEFAULT_RELAY»; fix1, review B N1 / A
        F-A1, B's cell rb1 moved here): `fee_policy.lnwatcher = mempool:1000000`, the network's histogram empty (the
        batcher's estimate clamped up to the floor) — the boundary is eta's of D-3f (the same size, asserted): the boundary
        value is dust → deletable and the REAL batcher refuses it; boundary + 1 → refused for deletion and the batcher
        takes it"""
        from electrum.fee_policy import FeeHistogram
        self.setup_pair()
        got = {}
        sizes = set()
        for value in (667, 668):
            b, cb = self.restore()
            b.config.FEE_POLICY_LIGHTNING = 'mempool:1000000'
            b.wallet.network.mempool_fees = FeeHistogram()
            b.wallet.network.mempool_fees.set_data([])
            ctx = self.with_to_local_value(value)
            self.verified(b, ctx, self.tip(b) - 1)
            self.our_part_is_back(b, cb, ctx, self.tip(b) - 1)
            info = cb.revoked_ctx_sweep(ctx)[1]
            sizes.add(84 + len(info.txin.make_witness(71 * b'\x00')) // 4)
            got[value] = (cb.can_be_deleted(), self.batcher(b, info))
        self.assertEqual(({121}, {667: (True, 'BelowDustLimit'), 668: (False, 'accepted')}), (sizes, got))

    async def test_d3f_dust_at_todays_rate_above_the_floor_is_refused(self):
        """D-3f, the reverse side of 4′ (plan v2 D1: «dust at today's rates but above the floor stays refused — it may be
        taken when rates fall»; fix1, review B N5 — until now caught only through MockNetwork's own estimates): eta:2,
        the network's estimates set HERE to 25 sat/vB at every target, the to_local at D-3f's eta boundary + 1 (the same
        size, asserted) → the REAL batcher refuses it today (BelowDustLimit) and the rule refuses deletion; the estimates
        fall to the floor → the batcher takes it, the rule still refuses (until that sweep is confirmed)"""
        self.setup_pair()
        b, cb = self.restore()
        b.config.FEE_POLICY_LIGHTNING = 'eta:2'
        self.floor_estimates(b, 25000)
        ctx = self.with_to_local_value(668)
        self.verified(b, ctx, self.tip(b) - 1)
        self.our_part_is_back(b, cb, ctx, self.tip(b) - 1)
        info = cb.revoked_ctx_sweep(ctx)[1]
        size = 84 + len(info.txin.make_witness(71 * b'\x00')) // 4
        today = (cb.can_be_deleted(), self.batcher(b, info))
        self.floor_estimates(b, 1000)
        self.assertEqual((121, (False, 'BelowDustLimit'), (False, 'accepted')),
                         (size, today, (cb.can_be_deleted(), self.batcher(b, info))))

    async def test_d3g_an_onchain_backup_keeps_todays_rule(self):
        """D-3g: a backup of the same channel restored from the chain (not imported), the node's revoked commitment
        confirmed and its to_local unspent, the saved-state entry present → today's `is_redeemed()`: CLOSED refused,
        REDEEMED allowed"""
        from electrum.lnchannel import ChannelBackup, ChannelState
        from electrum.lnutil import OnchainChannelBackupStorage
        self.setup_pair()
        b, cb = self.restore()
        st = cb.cb
        onchain = ChannelBackup(OnchainChannelBackupStorage(node_id_prefix=bytes(st.node_id)[:4], funding_txid=st.funding_txid,
                                                            funding_index=st.funding_index, funding_address=st.funding_address,
                                                            is_initiator=st.is_initiator), lnworker=b)
        self.verified(b, self.old, self.tip(b) - 1)
        onchain._state = ChannelState.CLOSED
        closed = onchain.can_be_deleted()
        onchain._state = ChannelState.REDEEMED
        self.assertEqual((False, False, True), (onchain.is_imported, closed, onchain.can_be_deleted()))

    async def test_d3h_no_fee_estimates_do_not_change_the_answer(self):
        """D-3h: no estimates at all — the batcher cannot decide (NoDynamicFeeEstimates, retried every pass) and the rule,
        which reads no estimate, still refuses (669 at eta:2); estimates back at the floor → the batcher takes the input"""
        from electrum.fee_policy import FeeTimeEstimates
        self.setup_pair()
        b, cb = self.restore()
        b.config.FEE_POLICY_LIGHTNING = 'eta:2'
        ctx = self.with_to_local_value(669)
        self.verified(b, ctx, self.tip(b) - 1)
        self.our_part_is_back(b, cb, ctx, self.tip(b) - 1)
        info = cb.revoked_ctx_sweep(ctx)[1]
        b.wallet.network.fee_estimates = FeeTimeEstimates()
        without = (cb.can_be_deleted(), self.batcher(b, info))
        self.floor_estimates(b, 1000)
        self.assertEqual(((False, 'NoDynamicFeeEstimates'), (False, 'accepted')),
                         (without, (cb.can_be_deleted(), self.batcher(b, info))))

    async def test_d4_redeemed_first(self):
        """D-4: the channel set REDEEMED while the rule would refuse (the node's revoked commitment confirmed, its to_local
        unspent) → the auto-removal goes through, no AssertionError: REDEEMED is asked before the rule"""
        from electrum.lnchannel import ChannelState
        from electrum.util import TxMinedInfo
        self.setup_pair()
        b, cb = self.restore()
        tip = self.tip(b)
        self.verified(b, self.old, tip - 1)
        self.our_part_is_back(b, cb, self.old, tip - 1)
        before = cb.can_be_deleted()
        cb.update_onchain_state(funding_txid=cb.funding_outpoint.txid,
                                funding_height=TxMinedInfo(_height=tip - 200, conf=201, timestamp=1, txpos=1),
                                closing_txid=self.old.txid(),
                                closing_height=TxMinedInfo(_height=tip - 1, conf=2, timestamp=2, txpos=1),
                                keep_watching=False)
        self.assertEqual((False, ChannelState.REDEEMED, False),
                         (before, cb.get_state(), cb.channel_id in b.channel_backups))

    async def test_d5_the_watcher_keeps_watching_an_unspent_to_local(self):
        """D-5 (check F2 + E2): the real watcher pass over the node's revoked commitment deep in the chain (more than 20
        confirmations), its to_local unspent → the justice input is handed to the batcher (recorded) and the pass keeps
        watching; every output it follows spent more than 20 blocks deep → it stops watching. Here every output is unspent
        in the first pass, so «keeps watching» also holds through our unspent to_remote: the justice input ALONE keeping
        the watch (the channel is never REDEEMED while it may be taken) is D-5b's (fix1, review B N2)"""
        self.setup_pair()
        b, cb = self.restore()
        cb.get_funding_tx = lambda: self.old  # J9's seam: the anchor to_remote path only reads its locktime
        tip = self.tip(b)
        self.verified(b, self.old, tip - 30)
        handed = []
        point = cb.funding_outpoint.to_str()
        with mock.patch.object(b.wallet.txbatcher, 'add_sweep_input', lambda key, info: handed.append(info.name)):
            first = await b.lnwatcher.sweep_commitment_transaction(point, self.old)
            infos = cb.create_sweeptxs_for_their_ctx(self.old)
            for info in infos.values():
                if info is not None and not info.is_anchor():
                    self.verified(b, self.spend(info.txin, b.wallet.get_receiving_address()), tip - 25)
            second = await b.lnwatcher.sweep_commitment_transaction(point, self.old)
        self.assertEqual((True, True, False), ('to_local_for_revoked_ctx' in handed, first, second))

    async def test_d5b_the_unspent_justice_input_alone_keeps_the_watch(self):
        """D-5b (plan v2 I1 #5b, check F2: the REDEEMED-first short-circuit is safe only because the watcher never stops
        while the justice input may be taken; fix1, review B N2, B's cell rb2 moved here): the real watcher pass, the
        node's revoked commitment deep, EVERY other output it follows spent deep (our to_remote), the justice input alone
        unspent → keeps watching; the justice input spent deep too → stops"""
        self.setup_pair()
        b, cb = self.restore()
        cb.get_funding_tx = lambda: self.old  # J9's / D-5's seam: the anchor to_remote path only reads its locktime
        tip = self.tip(b)
        self.verified(b, self.old, tip - 30)
        point = cb.funding_outpoint.to_str()
        infos = cb.create_sweeptxs_for_their_ctx(self.old)
        by_name = {v.name: v for v in infos.values() if v is not None}
        handed = []
        with mock.patch.object(b.wallet.txbatcher, 'add_sweep_input', lambda key, info: handed.append(info.name)):
            self.verified(b, self.spend(by_name['their_ctx_to_remote_backup'].txin, b.wallet.get_receiving_address()),
                          tip - 25)
            alone = await b.lnwatcher.sweep_commitment_transaction(point, self.old)
            self.verified(b, self.spend(by_name['to_local_for_revoked_ctx'].txin, b.wallet.get_receiving_address()),
                          tip - 25)
            after = await b.lnwatcher.sweep_commitment_transaction(point, self.old)
        self.assertEqual((['remote_anchor', 'their_ctx_to_remote_backup', 'to_local_for_revoked_ctx'], True, False),
                         (sorted(by_name), alone, after))

    async def test_d6_the_rule_takes_no_lock_under_db_lock(self):
        """D-6 (check F3): J10's recorder on db.lock, adb.lock (= wallet.lock) and lnworker.lock — the rule asked while it
        refuses takes both db.lock and adb.lock, and nothing under db.lock"""
        self.setup_pair()
        b, cb = self.restore()
        self.verified(b, self.old, self.tip(b) - 1)
        self.our_part_is_back(b, cb, self.old, self.tip(b) - 1)
        held = {'db': 0}
        inside = []
        taken = set()

        class Rec:
            def __init__(self, inner, name):
                self.inner, self.name = inner, name

            def __enter__(self):
                self.inner.acquire()
                taken.add(self.name)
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
        b.wallet.adb.lock = b.wallet.lock = Rec(threading.RLock(), 'adb')
        b.lock = Rec(threading.RLock(), 'lnworker')
        refused = cb.can_be_deleted()
        self.assertEqual((False, [], {'db', 'adb'}), (refused, inside, taken & {'db', 'adb'}))

    async def test_d7_a_newer_record_merged_keeps_the_refusal(self):
        """D-7 (check F5): a package with a NEWER valid record of the channel imported over a pending justice — the merge
        keeps the secrets of the old commitment (the newer record has two more: one payment revokes two commitments, the
        htlc's and its settlement's), the rule still refuses"""
        self.setup_pair()
        b, cb = self.restore()
        self.verified(b, self.old, self.tip(b) - 1)
        self.our_part_is_back(b, cb, self.old, self.tip(b) - 1)
        before = (cb.can_be_deleted(), b.saved_state_justice_record(self.mine.channel_id).revocation_index)
        self.pay(self.mine, self.theirs, 9)
        newer = self.clean_record(self.mine)
        b.import_channel_backup_packages([self.pkg(self.a, self.mine, newer.to_bytes(), seq=8)])
        after = (cb.can_be_deleted(), b.saved_state_justice_record(self.mine.channel_id).revocation_index)
        self.assertEqual(((False, before[1]), (False, before[1] - 2)), (before, after))

    async def test_d8_the_nodes_to_local_and_our_to_remote(self):
        """BR-770: two outputs of the node's revoked commitment are ours, one of them is back: the other one still counts"""
        got = {}
        self.setup_pair()
        for first in ('their_ctx_to_remote_backup', 'to_local_for_revoked_ctx'):
            b, cb = self.restore()
            self.verified(b, self.old, self.tip(b) - 1)
            infos = {v.name: v for v in cb.create_sweeptxs_for_their_ctx(self.old).values()}
            answers = [cb.can_be_deleted()]
            for name in sorted(infos, key=lambda name: name != first):
                if name != 'remote_anchor':
                    self.verified(b, self.spend(infos[name].txin, b.wallet.get_receiving_address()), self.tip(b))
                    answers.append(cb.can_be_deleted())
            got[first] = answers
        self.assertEqual({'their_ctx_to_remote_backup': [False, False, True], 'to_local_for_revoked_ctx': [False, False, True]}, got)

    async def test_d8b_an_error_about_one_does_not_hide_the_other(self):
        """BR-770: our to_remote cannot be told (the forced error), the node's to_local is still refused; and allowed once it
        is swept"""
        self.setup_pair()
        b, cb = self.restore()
        cb.get_funding_tx = lambda: self.old  # only has to be there
        self.verified(b, self.old, self.tip(b) - 1)
        with mock.patch.object(cb, 'create_sweeptxs_for_their_ctx', side_effect=ZeroDivisionError):
            before = cb.can_be_deleted()
            self.verified(b, self.spend(cb.revoked_ctx_sweep(self.old)[1].txin, b.wallet.get_receiving_address()), self.tip(b))
            self.assertEqual((False, True), (before, cb.can_be_deleted()))
