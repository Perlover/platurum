"""Platurum (BR-742): whose commitment it is must not depend on a key of the remote, and the two sides'
keys must differ when a channel is opened.

Behaviour (real objects: two real LNWallets of the suite, channels of create_test_channels moved by the real update
flow, the real Peer.channel_establishment_flow over the suite's in-memory transport, the real LNWatcher pass). Expected
values are typed, were recorded before the change, or come from the other side's own view of the same commitment, never
from the function under test.
- TestHonestChannelsAsBefore: all keys differ, the shapes that tests/test_to_remote_without_pcp.py does not record.
- TestWhoseCommitment: the two sides share a key.
- TestWhoseCommitmentNoAnchors: the same without anchors.
- TestTwoOfOneNumber, TestOlderOfTheOtherCopy: two copies of this wallet have different commitments of one number.
- TestOursAboveOurNumber, TestPointNotKnownYet: a commitment that this copy of the channel does not have.
- TestOurOlder: our commitment with a number below our latest one.
- TestReadAgain: a channel read again from the wallet file.
- TestRebuild: the commitment rebuilt for a number has the txid the other side holds for it.
- TestValidate, TestOpening: the two sides' keys must differ; such an opening ends before funding_created.
- TestOursWithoutToLocal: our commitment, not in this copy of the channel, with a payment and without a share of ours.
- TestTheirPaymentsWithoutOurShare: the remote's commitment with a payment that we know and without a share of ours.
- TestBackups, TestBackupsNoAnchors: imported backups; one that shares only the payment key answers as before.
"""
import asyncio
import contextlib
import dataclasses
import logging
import os
import re
from unittest import mock

from electrum import lnchannel, lnpeer, lnsweep, lnutil
from electrum.crypto import sha256
from electrum.lnchannel import Channel, ChannelBackup, ChannelState
from electrum.lnutil import LOCAL, REMOTE, UpdateAddHtlc, OnlyPubkeyKeypair, ChannelConfig, ChannelType, LnFeatures
from electrum.penalty_presign import sweep_their_ctx_watchtower
from electrum.storage import WalletStorage
from electrum.transaction import PartialTransaction, Transaction
from electrum.wallet_db import WalletDB

from . import ElectrumTestCase, restore_wallet_from_text__for_unittest
from . import test_copy_htlcs as _cp
from . import test_our_newer_ctx as _on
from . import test_to_remote_without_pcp as _tr
from .channel_backup_helpers import AnyKeystoreFactory, ELECTRUM_WORDS, _config, _finish
from .lnhelpers import create_test_channels
from .test_lnchannel import force_state_transition
from .test_min_funding_50k import _Pair

# the error of a refused opening, typed
KEYS_MUST_DIFFER = "the two sides' keys must differ"
BASEPOINTS = ('payment_basepoint', 'multisig_key', 'htlc_basepoint', 'delayed_basepoint', 'revocation_basepoint')
THEY_CLOSED = 'they (remote) force closed.'
WE_CLOSED = 'we (local) force closed'  # the lines lnchannel logs, typed
REDEEMED, CLOSED = ChannelState.REDEEMED, ChannelState.CLOSED
# the answer for a commitment without HTLCs that this copy could take, typed
OURS = (True, ['local_anchor', 'our_ctx_to_local'], [WE_CLOSED])
THEIRS = (False, ['remote_anchor', 'their_ctx_to_remote'], [THEY_CLOSED])
# BR-752: the same with one HTLC that only another copy of this wallet can take: its output is watched
OURS_WITH_AN_HTLC = (True, ['local_anchor', 'our_ctx_htlc_no_remote_sig', 'our_ctx_to_local'], [WE_CLOSED])


def _htlc(preimage: bytes, sat: int) -> UpdateAddHtlc:
    return UpdateAddHtlc(payment_hash=sha256(preimage), amount_msat=sat * 1000, cltv_abs=600_500, timestamp=0)


def same_keys(us, them, names=(), *, points=False, delay=False):
    """gives both configs the same keys `names`; with `points`, the same per-commitment points; with `delay`, the same
    to_self_delay. In both channel objects"""
    for name in names:
        pub = getattr(us.config[LOCAL], name).pubkey
        setattr(us.config[REMOTE], name, OnlyPubkeyKeypair(pub))
        setattr(them.config[LOCAL], name, OnlyPubkeyKeypair(pub))
    if delay:
        us.config[REMOTE].to_self_delay = us.config[LOCAL].to_self_delay
        them.config[LOCAL].to_self_delay = us.config[LOCAL].to_self_delay
    if points:
        them.keys.per_commitment_secret_seed = us.keys.per_commitment_secret_seed
        for conf in (us.config[REMOTE], them.config[LOCAL]):
            conf.current_per_commitment_point = us.keys.per_commitment_point(0)
            conf.next_per_commitment_point = us.keys.per_commitment_point(1)


@contextlib.contextmanager
def without_the_side_rule():
    """as if no two sides shared a key, for both modules that ask"""
    with mock.patch.object(lnsweep, 'the_two_sides_share_a_key', return_value=False), \
            mock.patch.object(lnchannel, 'the_two_sides_share_a_key', return_value=False):
        yield


def kinds(infos) -> list:
    """the names of the inputs, the output index taken out (their_ctx_htlc_3 -> their_ctx_htlc), sorted"""
    return sorted(re.sub(r'_\d+(?=_|$)', '', info.name) for info in (infos or {}).values())


class _Side(_tr._Closed):
    """alice is us"""

    def answer(self, chan, ctx):
        """(is_local_ctx, kinds of the inputs, the lines the channel logged about who closed)"""
        lines = []

        class H(logging.Handler):
            def emit(self, record):
                if 'closed' in record.getMessage() and 'lnchannel' in record.name:
                    lines.append(record.getMessage())
        handler = H(level=logging.DEBUG)
        root = logging.getLogger('electrum')
        level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        try:
            chan._who_closed = None
            is_local, infos = chan.get_ctx_sweep_info(ctx)
        finally:
            root.removeHandler(handler)
            root.setLevel(level)
        return is_local, kinds(infos), lines

    async def take_all(self, ctx) -> dict:
        """all that the batcher has, anchors apart, is swept and mined: {outpoint: sat}, for ctx and what spends it"""
        taken, queue = {}, self.alice.network.tx_queue
        for batch in list(self.alice.wallet.txbatcher.tx_batches.values()):  # what the remote can take too has its own
            if all(info.is_anchor() for info in batch.batch_inputs.values()):
                continue
            await batch.run_iteration()
            while not queue.empty():
                tx = Transaction(queue.get_nowait().serialize_to_network())
                for txin in tx.inputs():
                    prev = self.adb.db.get_transaction(txin.prevout.txid.hex())
                    if prev and (prev.txid() == ctx.txid() or ctx.txid() in {i.prevout.txid.hex() for i in prev.inputs()}):
                        taken[txin.prevout.to_str()] = prev.outputs()[txin.prevout.out_idx].value
                self.mined(tx)
        return taken

    def fundee_with(self, seed: int, sat: int, **kw):
        """bob opened the channel and pays its fees; alice has `sat` in it. (alice's channel, bob's channel)"""
        b, a = create_test_channels(alice_lnwallet=self.bob, bob_lnwallet=self.alice, random_seed=bytes([seed]) * 32,
                                    local_msat=1_000_000_000, remote_msat=sat * 1000, **kw)
        return a, b


class TestHonestChannelsAsBefore(_Side):
    """all keys differ, the shapes test_to_remote_without_pcp.KNOWN_PATHS does not record: the side and every input as
    recorded before BR-742"""

    def scenes(self) -> dict:
        out = {}
        a, b = self.fundee_with(0x41, 100)  # alice's share is below her dust limit
        out['ours, nothing of ours'] = a, a.get_latest_commitment(LOCAL)
        out['theirs, nothing of ours'] = a, b.get_latest_commitment(LOCAL)
        a, b = self.pair(0x43)
        self.offer(b, a, preimage=b'\x45' * 32, sat=200_000)  # alice does not have this preimage: a KeepWatchingTXO
        force_state_transition(b, a)
        out['ours, an HTLC to wait for'] = a, self.ctx_of(a)
        out['theirs, an HTLC to wait for'] = a, self.ctx_of(b)
        return out

    async def test_the_inputs(self):
        got = {}
        for name, (chan, ctx) in self.scenes().items():
            is_local, infos = chan.get_ctx_sweep_info(ctx)
            got[name] = is_local, _tr.TestTheKnownPathsAreAsBefore.shown(ctx, infos)
        self.maxDiff = None
        self.assertEqual(RECORDED_ANCHORS, got)


class TestHonestChannelsWithoutAnchorsAsBefore(_Side):
    """without anchors: the shapes of KNOWN_PATHS, recorded before BR-742"""
    TEST_ANCHOR_CHANNELS = False

    async def test_the_inputs(self):
        got = {}
        for name, (chan, ctx) in _tr.TestTheKnownPathsAreAsBefore.scenes(self).items():
            is_local, infos = chan.get_ctx_sweep_info(ctx)
            got[name] = is_local, _tr.TestTheKnownPathsAreAsBefore.shown(ctx, infos)
        self.maxDiff = None
        self.assertEqual(RECORDED_NO_ANCHORS, got)


# recorded before BR-742
RECORDED_ANCHORS = {
    'ours, nothing of ours': (False, []),
    'theirs, nothing of ours': (False, []),
    'ours, an HTLC to wait for': (True, [
        ('local_anchor', 1, 330, 4294967293, None, None, '111fd5b387df2691'),
        ('our_ctx_to_local', 4, 499991564, 4, None, None, '3a7dc04f1d35a1e4'),
        ('our_ctx_htlc_2_preimage_not_public', '2', 600500),
    ]),
    'theirs, an HTLC to wait for': (False, [
        ('remote_anchor', 1, 330, 4294967293, None, None, '5b418ee762000ad3'),
        ('their_ctx_to_remote', 4, 499991564, 1, None, None, 'd748ee90d97ca0fd'),
        ('their_ctx_htlc_2_preimage_not_public', '2', 600500),
    ]),
}
RECORDED_NO_ANCHORS = {
    'ours': (True, [
        ('our_ctx_to_local', 3, 499893592, 4, None, None, '5412e174d8f7ec3d'),
        ('offered-htlc', 0, 100000, 0, 600500, 0, '5a09165c3da7c77f'),
        ('received-htlc', 1, 200000, 0, 0, 600500, 'e6b8f5323c1bf28c'),
    ]),
    'theirs': (False, [
        ('their_ctx_htlc_0', 0, 100000, 4294967293, 600500, 0, 'bebecb3f9cef8a41'),
        ('their_ctx_htlc_1', 1, 200000, 4294967293, 0, 600500, 'ebeba96dea99501a'),
    ]),
    'theirs, next': (False, [
        ('their_ctx_htlc_0', 0, 50000, 4294967293, 600500, 0, '741f73e2fadb2735'),
        ('their_ctx_htlc_1', 1, 100000, 4294967293, 600500, 0, '3471fb2a5f5e45c2'),
        ('their_ctx_htlc_2', 2, 200000, 4294967293, 0, 600500, '99401c3e1238377d'),
    ]),
    'theirs, revoked': (False, [
        ('to_local_for_revoked_ctx', 2, 499800000, 4294967293, None, None, 'e42235dff8112d60'),
        ('their_ctx_htlc_0_for_revoked_ctx', 0, 100000, 4294967293, 0, 0, '11c9f7329d885920'),
        ('their_ctx_htlc_1_for_revoked_ctx', 1, 200000, 4294967293, 0, 600500, 'e1bb9aed3b3c00ba'),
    ]),
    'theirs, 4 ahead, proven': (False, [
        ('their_ctx_htlc_0', 0, 100000, 4294967293, 600500, 0, '9e5317c269190554'),
        ('their_ctx_htlc_1', 1, 200000, 4294967293, 0, 600500, 'cc71c9d546693ff1'),
    ]),
    'ours, 3 ahead of theirs': (True, [
        ('our_ctx_to_local', 4, 499992560, 4, None, None, '75e6bdc149fe3faa'),
        ('received-htlc', 0, 30000, 0, 0, 600500, '3555741980b26de9'),
        ('received-htlc', 1, 30001, 0, 0, 600500, '5f83015d34fe9972'),
        ('received-htlc', 2, 30002, 0, 0, 600500, '33fd44780e8c6e6a'),
    ]),
}


class TestWhoseCommitment(_Side):
    """the two sides' keys do not all differ: whose commitment it is, and what is swept from it"""

    def pair_with(self, seed: int, names=('payment_basepoint',), **kw):
        a, b = self.pair(seed)
        same_keys(a, b, names, **kw)
        return a, b

    # --- their commitments

    async def test_their_latest(self):
        a, b = self.pair_with(0x51)
        self.with_htlcs(a, b)
        self.assertEqual((False, ['remote_anchor', 'their_ctx_htlc', 'their_ctx_htlc', 'their_ctx_to_remote'],
                          [THEY_CLOSED]), self.answer(a, self.ctx_of(b)))

    async def test_their_next(self):
        a, b = self.pair_with(0x52)
        self.with_htlcs(a, b)
        self.offer(a, b, preimage=b'\x42' * 32, sat=50_000)
        b.receive_new_commitment(*a.sign_next_commitment())
        self.assertEqual(b.get_latest_ctn(LOCAL), a.get_oldest_unrevoked_ctn(REMOTE) + 1)
        self.assertEqual((False, ['remote_anchor', 'their_ctx_htlc', 'their_ctx_htlc', 'their_ctx_htlc',
                                  'their_ctx_to_remote'], [THEY_CLOSED]), self.answer(a, self.ctx_of(b)))

    async def test_their_revoked(self):
        a, b = self.pair_with(0x53)
        self.with_htlcs(a, b)
        revoked = self.ctx_of(b)
        ctn = b.get_latest_ctn(LOCAL)
        self.pay(a, b, 0x31)
        self.assertEqual((False, ['remote_anchor', 'their_ctx_htlc_for_revoked_ctx', 'their_ctx_htlc_for_revoked_ctx',
                                  'their_ctx_to_remote', 'to_local_for_revoked_ctx'], [THEY_CLOSED]),
                         self.answer(a, revoked))
        # the penalty inputs are those of the background check's presigned penalties (penalty_presign.py)
        _is_local, infos = a.get_ctx_sweep_info(revoked)
        taken = {p for p, info in infos.items() if info.name.endswith('_for_revoked_ctx')}
        presigned = {txin.prevout.to_str()
                     for txin in sweep_their_ctx_watchtower(a, revoked, a.revocation_store.get_secret(ctn))}
        self.assertEqual((3, presigned), (len(taken), taken))

    # --- our commitments

    async def test_ours(self):
        a, b = self.pair_with(0x54)
        self.with_htlcs(a, b)
        self.assertEqual((True, ['local_anchor', 'offered-htlc', 'our_ctx_to_local', 'received-htlc'], [WE_CLOSED]),
                         self.answer(a, self.ctx_of(a)))

    async def test_ours_with_nothing_of_ours(self):
        """our commitment with nothing of ours in it"""
        a, b = self.fundee_with(0x55, 100)
        same_keys(a, b, ('payment_basepoint',))
        ctx = a.get_latest_commitment(LOCAL)
        self.assertEqual(2, len(ctx.outputs()))  # its share and its anchor
        self.assertEqual((True, [], [WE_CLOSED]), self.answer(a, ctx))

    async def test_ours_with_htlcs_only(self):
        """both shares below the dust limit, one HTLC of the remote to us"""
        a, b = self.fundee_with(0x56, 100, feerate=253)
        same_keys(a, b, ('payment_basepoint',))
        sat = b.available_to_spend(LOCAL) // 1000
        self.offer(b, a, preimage=_tr.PREIMAGE, sat=sat)
        force_state_transition(b, a)
        ctx = self.ctx_of(a)
        self.assertEqual(3, len(ctx.outputs()))  # the HTLC and the two anchors
        self.assertEqual((True, ['local_anchor', 'received-htlc'], [WE_CLOSED]), self.answer(a, ctx))

    async def test_ours_second_stage(self):
        """our HTLC-timeout tx of our commitment is on chain: its output is ours to sweep"""
        a, b = self.pair_with(0x57)
        self.with_htlcs(a, b)
        ctx = self.ctx_of(a)
        _is_local, infos = a.get_ctx_sweep_info(ctx)
        (info,) = [i for i in infos.values() if i.name == 'offered-htlc']
        htlc_tx = PartialTransaction.from_io([info.txin], [info.txout], locktime=info.our_cltv_abs, version=2)
        self.assertEqual(['second-stage-htlc:0'], kinds(a.maybe_sweep_htlcs(ctx, htlc_tx)))

    # --- neither

    async def test_a_collaborative_close_paying_to_our_to_remote_script(self):
        a, b = self.pair_with(0x58)
        self.pay(a, b, 0x34)
        their_script = b'\x00\x20' + sha256(_tr.to_remote_script(a))
        self.assertEqual((False, [], ['not sure who closed. maybe co-op close?']),
                         self.answer(a, self.coop_close(a, b, their_script)))

    # --- another set of keys

    OTHER_KEYS = ('revocation_basepoint', 'delayed_basepoint')

    async def test_other_keys_their_latest(self):
        a, b = self.pair_with(0x59, self.OTHER_KEYS, points=True, delay=True)
        self.pay(a, b, 0x35)
        self.assertEqual((False, ['remote_anchor', 'their_ctx_to_remote'], [THEY_CLOSED]),
                         self.answer(a, self.ctx_of(b)))

    async def test_other_keys_their_next_with_our_htlc_only(self):
        """we offer an HTLC of all but 150 sat of our share: what is left of our share is below their dust limit (200);
        the remote's commitment with it has the number one above our latest"""
        a, b = self.fundee_with(0x5a, 300_000)
        same_keys(a, b, self.OTHER_KEYS, points=True, delay=True)
        self.offer(a, b, preimage=b'\x43' * 32, sat=300_000 - 150)
        b.receive_new_commitment(*a.sign_next_commitment())
        ctx = b.get_latest_commitment(LOCAL)
        self.assertEqual((1, 0), (b.get_latest_ctn(LOCAL), a.get_latest_ctn(LOCAL)))
        self.assertEqual(4, len(ctx.outputs()))  # its to_local, our HTLC, the two anchors
        self.assertEqual((False, ['remote_anchor', 'their_ctx_htlc'], [THEY_CLOSED]), self.answer(a, ctx))

    async def test_other_keys_their_number_unknown(self):
        a, b = self.pair_with(0x5b, self.OTHER_KEYS, points=True, delay=True)
        old, old_b = self.pair_with(0x5b, self.OTHER_KEYS, points=True, delay=True)  # the same channel, from before
        self.pay(a, b, 0x36)
        self.pay(a, b, 0x37)
        self.alice._add_channel(old)
        self.assertEqual((False, ['remote_anchor', 'their_ctx_to_remote'], [THEY_CLOSED]),
                         self.answer(old, self.ctx_of(b)))

    async def test_other_keys_their_next_not_known_whole(self):
        """this copy of the channel is one commitment behind: it has the remote's next point, but not the HTLC that is
        in the remote's next commitment"""
        a, b = self.pair_with(0x5e, self.OTHER_KEYS, points=True, delay=True)
        old, old_b = self.pair_with(0x5e, self.OTHER_KEYS, points=True, delay=True)
        self.offer(a, b, preimage=b'\x46' * 32, sat=50_000)
        b.receive_new_commitment(*a.sign_next_commitment())
        self.assertEqual((1, 0, 0), (b.get_latest_ctn(LOCAL), old.get_latest_ctn(LOCAL), old.get_latest_ctn(REMOTE)))
        self.alice._add_channel(old)
        self.assertEqual(THEIRS, self.answer(old, self.ctx_of(b)))

    # --- their number unknown, and what older versions left

    async def test_their_number_unknown(self):
        a, b = self.pair_with(0x5c)
        old, old_b = self.pair_with(0x5c)
        self.pay(a, b, 0x38)
        self.pay(a, b, 0x39)
        self.alice._add_channel(old)
        self.assertEqual((False, ['remote_anchor', 'their_ctx_to_remote'], [THEY_CLOSED]),
                         self.answer(old, self.ctx_of(b)))

    async def test_a_redeemed_channel_is_closed_again_by_the_watcher(self):
        """a REDEEMED channel with an output of ours still there, as 1.4.10 and older left it (their pass had neither the
        side rule nor BR-752): the watcher has a callback for it, and the next pass gives CLOSED and hands our output to
        the batcher"""
        a, b = self.pair_with(0x5d)
        old, old_b = self.pair_with(0x5d)
        self.pay(a, b, 0x3a)
        self.pay(a, b, 0x3b)
        self.alice._add_channel(old)
        ctx = self.ctx_of(b)
        ours = _tr.to_remote_of(old, ctx)
        states = []
        with self.up_to_date():
            self.mined(ctx)
            self.mine_blocks(_tr.DEEP)
            with without_the_side_rule(), \
                    mock.patch.object(lnsweep, '_sweep_our_ctx_without_htlc_sigs', return_value={}):
                states.append(await self.watch(old, ctx))
            self.alice.lnwatcher.callbacks.pop(old.funding_outpoint.to_str(), None)
            self.alice.subscribe_to_channels()
            registered = old.funding_outpoint.to_str() in self.alice.lnwatcher.callbacks
            states.append(await self.watch(old, ctx))
            sweep = await self.broadcast_sweep()
        self.assertEqual(([REDEEMED, CLOSED], True, False, [ours]),
                         (states, registered, old.can_be_deleted(),
                          [i.prevout.to_str() for i in sweep.inputs()] if sweep else None))

    async def test_a_redeemed_channel_of_the_versions_before_is_closed_again(self):
        """the same as 1.4.11 to 1.4.13 left it (with BR-752, without the side rule), after a revoked commitment of the
        remote: all that the penalty takes, and our share, are swept"""
        a, b = self.pair_with(0x5f)
        self.with_htlcs(a, b)
        ctx, ctn = self.ctx_of(b), b.get_latest_ctn(LOCAL)
        self.pay(a, b, 0x3c)
        self.alice._add_channel(a)
        expected = {txin.prevout.to_str() for txin in sweep_their_ctx_watchtower(a, ctx, a.revocation_store.get_secret(ctn))}
        self.assertEqual(3, len(expected))  # to_local and the two HTLCs
        expected.add(_tr.to_remote_of(a, ctx))
        states, swept = [], set()
        with self.up_to_date():
            self.mined(ctx)
            self.mine_blocks(_tr.DEEP)
            with without_the_side_rule():
                states.append(await self.watch(a, ctx))
            states.append(await self.watch(a, ctx))
            queue = self.alice.network.tx_queue
            for batch in list(self.alice.wallet.txbatcher.tx_batches.values()):  # what the remote can take too has its own
                if all(info.is_anchor() for info in batch.batch_inputs.values()):
                    continue
                await batch.run_iteration()
                while not queue.empty():
                    swept |= {i.prevout.to_str() for i in queue.get_nowait().inputs()}
        self.assertEqual(([REDEEMED, CLOSED], expected), (states, swept))


class TestWhoseCommitmentNoAnchors(_Side):
    """the same without anchors, where to_remote is an address of the wallet. With one shared key each scene is asked with
    the side rule and without it: the answer is the same (see BR-752 in sweep_our_ctx)"""
    TEST_ANCHOR_CHANNELS = False
    NOT_SURE = 'not sure who closed. maybe co-op close?'

    def answers(self, chan, ctx) -> list:
        with_the_rule = self.answer(chan, ctx)
        with without_the_side_rule():
            return [with_the_rule, self.answer(chan, ctx)]

    def pair_with(self, seed: int, names=('payment_basepoint',), **kw):
        a, b = self.pair(seed)
        same_keys(a, b, names, **kw)
        return a, b

    async def test_their_latest(self):
        a, b = self.pair_with(0x99)
        self.with_htlcs(a, b)
        self.assertEqual([(False, ['their_ctx_htlc', 'their_ctx_htlc'], [THEY_CLOSED])] * 2,
                         self.answers(a, self.ctx_of(b)))

    async def test_their_next(self):
        a, b = self.pair_with(0x9a)
        self.with_htlcs(a, b)
        self.offer(a, b, preimage=b'\x42' * 32, sat=50_000)
        b.receive_new_commitment(*a.sign_next_commitment())
        self.assertEqual(b.get_latest_ctn(LOCAL), a.get_oldest_unrevoked_ctn(REMOTE) + 1)
        self.assertEqual([(False, ['their_ctx_htlc', 'their_ctx_htlc', 'their_ctx_htlc'], [THEY_CLOSED])] * 2,
                         self.answers(a, self.ctx_of(b)))

    async def test_their_revoked(self):
        a, b = self.pair_with(0x9b)
        self.with_htlcs(a, b)
        revoked = self.ctx_of(b)
        self.pay(a, b, 0x31)
        self.assertEqual([(False, ['their_ctx_htlc_for_revoked_ctx', 'their_ctx_htlc_for_revoked_ctx',
                                   'to_local_for_revoked_ctx'], [THEY_CLOSED])] * 2, self.answers(a, revoked))

    async def test_their_number_unknown(self):
        a, b = self.pair_with(0x9c)
        old, old_b = self.pair_with(0x9c)
        self.pay(a, b, 0x38)
        self.pay(a, b, 0x39)
        self.alice._add_channel(old)
        self.assertEqual([(False, [], [self.NOT_SURE])] * 2, self.answers(old, self.ctx_of(b)))

    async def test_other_keys_their_number_unknown(self):
        a, b = self.pair_with(0xa8, TestWhoseCommitment.OTHER_KEYS, points=True, delay=True)
        old, old_b = self.pair_with(0xa8, TestWhoseCommitment.OTHER_KEYS, points=True, delay=True)
        self.pay(a, b, 0x38)
        self.pay(a, b, 0x39)
        self.alice._add_channel(old)
        self.assertEqual((False, [], [self.NOT_SURE]), self.answer(old, self.ctx_of(b)))

    async def test_ours_without_to_local(self):
        """who closed is known; as in a channel that shares no key, nothing is taken"""
        a, _b, old = TestOursWithoutToLocal.older_file(self, 0x9e, ('delayed_basepoint',))
        self.assertEqual((True, [], [WE_CLOSED]), self.answer(old, self.ctx_of(a)))

    async def test_ours(self):
        a, b = self.pair_with(0x9d)
        self.with_htlcs(a, b)
        self.assertEqual([(True, ['offered-htlc', 'our_ctx_to_local', 'received-htlc'], [WE_CLOSED])] * 2,
                         self.answers(a, self.ctx_of(a)))


class TestOursAboveOurNumber(_Side):
    """our commitment with a number above our latest one (another copy of this wallet has a newer state)
    is ours, whether this copy knows the remote's commitment of that number or not"""
    OTHER_KEYS = TestWhoseCommitment.OTHER_KEYS

    def two_copies(self, seed: int, names, **kw):
        """(alice's newer channel, bob's channel, alice's old copy of hers)"""
        a, b = self.pair(seed)
        same_keys(a, b, names, **kw)
        old, old_b = self.pair(seed)
        same_keys(old, old_b, names, **kw)
        self.alice._add_channel(old)
        return a, b, old

    def number_1(self, a, b):
        self.offer(a, b, preimage=b'\x44' * 32, sat=50_000)
        force_state_transition(a, b)
        self.assertEqual(1, a.get_latest_ctn(LOCAL))

    def number_4(self, a, b):
        self.pay(a, b, 0x44)
        self.pay(a, b, 0x45)
        self.assertEqual(4, a.get_latest_ctn(LOCAL))

    async def test_their_number_known(self):
        a, b, old = self.two_copies(0x91, ('payment_basepoint',))
        self.number_1(a, b)
        self.assertEqual(OURS_WITH_AN_HTLC, self.answer(old, self.ctx_of(a)))

    async def test_their_number_unknown(self):
        a, b, old = self.two_copies(0x92, ('payment_basepoint',))
        self.number_4(a, b)
        self.assertEqual(OURS, self.answer(old, self.ctx_of(a)))

    async def test_other_keys_their_number_known(self):
        a, b, old = self.two_copies(0x93, self.OTHER_KEYS, points=True, delay=True)
        self.number_1(a, b)
        self.assertEqual(OURS_WITH_AN_HTLC, self.answer(old, self.ctx_of(a)))

    async def test_other_keys_their_number_unknown(self):
        a, b, old = self.two_copies(0x94, self.OTHER_KEYS, points=True, delay=True)
        self.number_4(a, b)
        self.assertEqual(OURS, self.answer(old, self.ctx_of(a)))

    async def test_payment_and_one_more(self):
        for seed, other in ((0x9e, 'revocation_basepoint'), (0x9f, 'delayed_basepoint')):
            with self.subTest(other=other):
                a, b, old = self.two_copies(seed, ('payment_basepoint', other), points=True, delay=True)
                self.number_4(a, b)
                self.assertEqual(OURS, self.answer(old, self.ctx_of(a)))


class TestTwoOfOneNumber(_Side, _on._Newer):
    """each copy of this wallet got another commitment number 1 from the remote: the one of the other copy is ours, and the
    remote's commitment of that number is the remote's, whether this copy has it or not"""
    OTHER_KEYS = TestWhoseCommitment.OTHER_KEYS
    THEIRS_1 = (False, ['remote_anchor', 'their_ctx_htlc_preimage_not_public', 'their_ctx_to_remote'], [THEY_CLOSED])

    def scene(self, seed: int, names, **kw):
        """(alice's channel in the other copy, bob's, alice's in this copy, bob's as this copy knows it)"""
        a, b, old, old_b = self.two(seed)
        for x, y in ((a, b), (old, old_b)):
            same_keys(x, y, names, **kw)
            self.offer(y, x, preimage=_on.HELD, sat=200_000)
        self.offer(b, a, preimage=_tr.PREIMAGE, sat=300_000)
        force_state_transition(b, a)
        force_state_transition(old_b, old)
        self.assertEqual([1] * 4, [chan.get_latest_ctn(LOCAL) for chan in (a, b, old, old_b)])
        self.assertNotEqual(self.ctx_of(a).txid(), self.ctx_of(old).txid())
        self.assertNotEqual(self.ctx_of(b).txid(), self.ctx_of(old_b).txid())
        return a, b, old, old_b

    async def _answers(self, seed: int, names, **kw):
        a, b, old, old_b = self.scene(seed, names, **kw)
        ours = (True, ['local_anchor', 'our_ctx_htlc_no_remote_sig', 'our_ctx_htlc_no_remote_sig', 'our_ctx_to_local'],
                [WE_CLOSED])
        self.assertEqual(
            {'ours': ours, 'theirs': self.THEIRS_1, 'theirs, known here': self.THEIRS_1},
            {'ours': self.answer(old, self.ctx_of(a)), 'theirs': self.answer(old, self.ctx_of(b)),
             'theirs, known here': self.answer(old, self.ctx_of(old_b))})

    async def test_the_answer(self):
        await self._answers(0xa1, ('payment_basepoint',))

    async def test_other_keys_the_answer(self):
        await self._answers(0xa2, self.OTHER_KEYS, points=True, delay=True)

    async def _until_the_end(self, seed: int, names, **kw):
        """the passes of lnwatcher: our to_local comes back, then what the other copy takes of a payment; the channel is not
        redeemed before the time of the payment that nobody takes is over"""
        a, _b, old, _old_b = self.scene(seed, names, **kw)
        ctx = self.ctx_of(a)
        first = self.first_stage([self.info(a, ctx, 'received-htlc')])
        to_local = self.info(a, ctx, 'our_ctx_to_local').txin.prevout.to_str()
        states, swept = [], []

        async def sweep():
            tx = await self.broadcast_sweep()
            swept.append({txin.prevout.to_str() for txin in tx.inputs()} if tx else None)
            if tx:
                self.mined(tx)
        with self.up_to_date():
            self.mined(ctx)
            states.append(await self.watch(old, ctx))
            self.mine_blocks(5)  # our delay
            await sweep()
            self.mined(first)
            self.mine_blocks(_tr.DEEP)
            states.append(await self.watch(old, ctx))
            await sweep()
            self.mine_blocks(_on.LAST_WATCHED - 5 - _tr.DEEP)
            states.append(await self.watch(old, ctx))
            self.mine_blocks(1)
            states.append(await self.watch(old, ctx))
        self.assertEqual(([{to_local}, {f'{first.txid()}:0'}], [CLOSED, CLOSED, CLOSED, REDEEMED]), (swept, states))

    async def test_until_the_end(self):
        await self._until_the_end(0xa3, ('payment_basepoint',))

    async def test_other_keys_until_the_end(self):
        await self._until_the_end(0xa4, self.OTHER_KEYS, points=True, delay=True)


class TestOlderOfTheOtherCopy(TestTwoOfOneNumber):
    """the same, and this copy went on: the commitment of the other copy has a number below our latest one"""
    test_the_answer = test_other_keys_the_answer = test_until_the_end = test_other_keys_until_the_end = None  # not again

    async def _older(self, seed: int, names, **kw):
        a, b, old, old_b = self.scene(seed, names, **kw)
        self.pay(old, old_b, 0x62)
        self.assertEqual((3, 1), (old.get_latest_ctn(LOCAL), a.get_latest_ctn(LOCAL)))
        self.assertEqual(
            {'ours': OURS, 'theirs': (False, ['remote_anchor', 'their_ctx_htlc_for_revoked_ctx', 'their_ctx_to_remote',
                                              'to_local_for_revoked_ctx'], [THEY_CLOSED])},
            {'ours': self.answer(old, self.ctx_of(a)), 'theirs': self.answer(old, self.ctx_of(b))})

    async def test_older(self):
        await self._older(0xa5, ('payment_basepoint',))

    async def test_other_keys_older(self):
        await self._older(0xa6, self.OTHER_KEYS, points=True, delay=True)


class TestOurOlder(_Side):
    """our commitment with a number below our latest one is ours"""

    async def test_our_revoked(self):
        for seed, names in ((0x95, ()), (0x96, ('payment_basepoint',))):  # the first is the control: honest keys
            with self.subTest(names=names):
                a, b = self.pair(seed)
                same_keys(a, b, names)
                self.pay(a, b, 0x46)
                revoked = self.ctx_of(a)
                self.pay(a, b, 0x47)
                self.assertEqual((2, 4), (lnutil.extract_ctn_from_tx_and_chan(revoked, a), a.get_latest_ctn(LOCAL)))
                self.assertEqual(OURS, self.answer(a, revoked))

    async def test_our_revoked_more_keys(self):
        """the same with more keys shared"""
        a, b = self.pair(0xa7)
        same_keys(a, b, ('payment_basepoint',) + TestWhoseCommitment.OTHER_KEYS, points=True, delay=True)
        self.pay(a, b, 0x46)
        revoked = self.ctx_of(a)
        self.pay(a, b, 0x47)
        self.assertEqual((2, 4), (lnutil.extract_ctn_from_tx_and_chan(revoked, a), a.get_latest_ctn(LOCAL)))
        self.assertEqual(OURS, self.answer(a, revoked))


class TestPointNotKnownYet(_Side):
    """this copy of the channel was saved before the remote's channel_ready: the remote's next point is None.
    An error of the pass is a part of the compared value"""

    def closed_with_number_1(self, seed: int, names, **kw):
        a, b = self.pair(seed)
        same_keys(a, b, names, **kw)
        old, old_b = self.pair(seed)
        same_keys(old, old_b, names, **kw)
        old.config[REMOTE].next_per_commitment_point = None
        self.alice._add_channel(old)
        self.offer(a, b, preimage=b'\x48' * 32, sat=50_000)
        force_state_transition(a, b)
        self.assertEqual((1, 1, 0), (a.get_latest_ctn(LOCAL), b.get_latest_ctn(LOCAL), old.get_latest_ctn(LOCAL)))
        return a, b, old

    def answer_or_error(self, chan, ctx):
        try:
            return self.answer(chan, ctx)
        except Exception as e:
            return repr(e)

    async def test_ours(self):
        a, b, old = self.closed_with_number_1(0x97, ('payment_basepoint',))
        self.assertEqual(OURS_WITH_AN_HTLC, self.answer_or_error(old, self.ctx_of(a)))

    async def test_other_keys_theirs(self):
        a, b, old = self.closed_with_number_1(0x98, TestWhoseCommitment.OTHER_KEYS, points=True, delay=True)
        self.assertEqual(THEIRS, self.answer_or_error(old, self.ctx_of(b)))


class TestReadAgain(ElectrumTestCase):
    """whose commitment it is, for a channel read again from the wallet file: the remote's revoked commitment is the
    remote's"""
    TESTNET = True
    offer = staticmethod(_tr._Closed.offer)

    async def test_their_revoked(self):
        path = os.path.join(self.electrum_path, 'alice-file')
        config = _config(self, self.TEST_ANCHOR_CHANNELS)
        alice = _finish(self, restore_wallet_from_text__for_unittest(
            ELECTRUM_WORDS, path=path, passphrase='alice', password=None, config=config,
            wallet_factory=AnyKeystoreFactory, encrypt_file=False)['wallet'], config, None)
        bob = self.create_mock_lnwallet(name='bob')
        temp, b = create_test_channels(alice_lnwallet=alice, bob_lnwallet=bob, random_seed=bytes([0x61]) * 32)
        same_keys(temp, b, ('payment_basepoint',))
        a = alice.add_new_channel(temp)
        a._state = ChannelState.OPEN  # as create_test_channels does for its channels
        _tr._Closed.pay(self, a, b, 0x41, sat=100_000)
        revoked = b.get_latest_commitment(LOCAL)
        _tr._Closed.pay(self, a, b, 0x42, sat=100_000)
        alice.wallet.save_db()
        db = WalletDB(WalletStorage(path).read(), storage=None, upgrade=True)
        again = Channel(db.get_dict('channels')[a.channel_id.hex()], lnworker=alice)
        self.assertEqual(again.config[LOCAL].payment_basepoint.pubkey, again.config[REMOTE].payment_basepoint.pubkey)
        is_local, infos = again.get_ctx_sweep_info(revoked)
        self.assertEqual((False, ['remote_anchor', 'their_ctx_to_remote', 'to_local_for_revoked_ctx']),
                         (is_local, kinds(infos)))


class TestRebuild(ElectrumTestCase):
    """the premise of the side rule: get_commitment(<side>, ctn=n) rebuilds the commitment of every
    number n of both sides: with fee updates, HTLCs in flight both ways at once, an HTLC below one side's dust limit,
    the two sides' numbers apart; for the opener and for the other side; before and after the file is read again"""
    TESTNET = True

    async def test_every_number(self):
        path = os.path.join(self.electrum_path, 'alice-file')
        config = _config(self, self.TEST_ANCHOR_CHANNELS)
        alice = _finish(self, restore_wallet_from_text__for_unittest(
            ELECTRUM_WORDS, path=path, passphrase='alice', password=None, config=config,
            wallet_factory=AnyKeystoreFactory, encrypt_file=False)['wallet'], config, None)
        bob = self.create_mock_lnwallet(name='bob')
        temp, b = create_test_channels(alice_lnwallet=alice, bob_lnwallet=bob, random_seed=bytes([0x62]) * 32,
                                       max_accepted_htlcs=10)
        a = alice.add_new_channel(temp)
        a._state = ChannelState.OPEN  # as create_test_channels does for its channels
        # each side's own commitments, as the OTHER side holds them at the time
        alice_ctx, bob_ctx = {}, {}

        def note():
            alice_ctx[b.get_latest_ctn(REMOTE)] = b.get_latest_commitment(REMOTE).txid()
            bob_ctx[a.get_latest_ctn(REMOTE)] = a.get_latest_commitment(REMOTE).txid()

        def step(x, y):
            y.receive_new_commitment(*x.sign_next_commitment()); note()
            rev = y.revoke_current_commitment()
            sig, htlc_sigs = y.sign_next_commitment()
            x.receive_revocation(rev); note()
            x.receive_new_commitment(sig, htlc_sigs); note()
            y.receive_revocation(x.revoke_current_commitment()); note()

        def offer(x, y, preimage, sat):
            i = x.add_htlc(_htlc(preimage, sat)).htlc_id
            y.receive_htlc(_htlc(preimage, sat))
            return i

        note()
        for n in range(1, 9):
            x, y = (a, b) if n % 2 else (b, a)
            pre = bytes([n]) * 32
            i = offer(x, y, pre, 700_000 * n)
            step(x, y)
            if n % 3 == 0:  # the opener (alice) changes the fee
                a.update_fee(6000 + 100 * n, True)
                b.update_fee(6000 + 100 * n, False)
                step(a, b)
                step(b, a)
            if n % 4 == 0:
                y.fail_htlc(i)
                x.receive_fail_htlc(i, error_bytes=None, reason=None)
            else:
                y.settle_htlc(pre, i)
                x.receive_htlc_settle(pre, i)
            step(y, x)
            step(x, y)
        # in flight both ways at once, and one below bob's dust limit (1300) but above alice's (200)
        offer(a, b, b'\x71' * 32, 400_000)
        offer(b, a, b'\x72' * 32, 300_000)
        offer(a, b, b'\x73' * 32, 500)
        step(a, b)
        step(b, a)
        # bob alone commits: alice's numbers run ahead of bob's
        for k in range(3):
            offer(b, a, bytes([0x74 + k]) * 32, 30_000 + k)
            a.receive_new_commitment(*b.sign_next_commitment()); note()
            b.receive_revocation(a.revoke_current_commitment()); note()
        self.assertGreater(a.get_latest_ctn(LOCAL), b.get_latest_ctn(LOCAL))
        alice.wallet.save_db()
        db = WalletDB(WalletStorage(path).read(), storage=None, upgrade=True)
        again = Channel(db.get_dict('channels')[a.channel_id.hex()], lnworker=alice)
        got = {}
        for tag, chan, mine, other in (('alice', a, alice_ctx, bob_ctx), ('alice, read again', again, alice_ctx, bob_ctx),
                                      ('bob', b, bob_ctx, alice_ctx)):
            got[tag] = ({n: chan.get_commitment(LOCAL, ctn=n).txid() for n in mine},
                        {n: chan.get_commitment(REMOTE, ctn=n).txid() for n in other})
        self.assertEqual((set(range(len(alice_ctx))), set(range(len(bob_ctx)))), (set(alice_ctx), set(bob_ctx)))
        self.assertEqual({'alice': (alice_ctx, bob_ctx), 'alice, read again': (alice_ctx, bob_ctx),
                          'bob': (bob_ctx, alice_ctx)}, got)


class TestRebuildWithoutAnchors(TestRebuild):
    TEST_ANCHOR_CHANNELS = False


class TestValidate(ElectrumTestCase):
    """ChannelConfig.cross_validate_params, the two sides' keys must differ — every key of the remote against every
    key of ours, for both openers; the configs without a repeated key pass"""
    TESTNET = True

    async def test_every_pair(self):
        w = {"alice_lnwallet": self.create_mock_lnwallet(name="alice"), "bob_lnwallet": self.create_mock_lnwallet(name="bob")}
        a, _b = create_test_channels(random_seed=bytes([0x63]) * 32, **w)
        ours = {name: getattr(a.config[LOCAL], name).pubkey for name in BASEPOINTS}
        ours['first point'] = a.config[LOCAL].current_per_commitment_point
        ours['second point'] = a.config[LOCAL].next_per_commitment_point
        theirs = list(BASEPOINTS) + ['first point']

        def copy(conf):
            return ChannelConfig(**{f: getattr(conf, f) for f in conf.__dataclass_fields__})

        def verdict(remote_name=None, our_name=None, *, initiator):
            local, remote = copy(a.config[LOCAL]), copy(a.config[REMOTE])
            for conf in (local, remote):  # the limits of an opening, not those of the test channels
                conf.reserve_sat, conf.dust_limit_sat = 1_000, 546
            remote.current_per_commitment_point = None  # as at an opening: the remote's first point is its next one
            remote.next_per_commitment_point = a.config[REMOTE].current_per_commitment_point
            if remote_name == 'first point':
                remote.next_per_commitment_point = ours[our_name]
            elif remote_name:
                setattr(remote, remote_name, OnlyPubkeyKeypair(ours[our_name]))
            try:
                ChannelConfig.cross_validate_params(
                    local_config=local, remote_config=remote, funding_sat=a.constraints.capacity,
                    is_local_initiator=initiator, initial_feerate_per_kw=a.get_latest_feerate(LOCAL),
                    config=a.lnworker.config, peer_features=LnFeatures.OPTION_SUPPORT_LARGE_CHANNEL_OPT,
                    channel_type=ChannelType(a.storage['channel_type']))
            except Exception as e:
                return str(e)
            return None
        for initiator in (True, False):
            with self.subTest(initiator=initiator):
                self.assertIsNone(verdict(initiator=initiator))
                got = {(r, o): verdict(r, o, initiator=initiator) for r in theirs for o in ours}
                self.assertEqual({(r, o): KEYS_MUST_DIFFER for r in theirs for o in ours}, got)


class TestOpening(_Pair):
    """the two sides' keys must differ: an opening through the real flow ends before funding_created, with
    KEYS_MUST_DIFFER on our side; an honest opening completes"""
    FUNDING = 200_000

    def spy(self, peer, names: list, sent: dict):
        real = peer.send_message

        def send(name, **kw):
            names.append(name)
            sent.setdefault(name, kw)
            return real(name, **kw)
        peer.send_message = send

    @staticmethod
    def remote_accepts_its_own_config(remote: list):
        """the remote node does not run our check on its own config (the configs it made are in `remote`)"""
        real = ChannelConfig.cross_validate_params.__func__

        def cross_validate_params(cls, *, local_config, **kw):
            if any(local_config is cfg for cfg in remote):
                return None
            return real(cls, local_config=local_config, **kw)
        return mock.patch.object(ChannelConfig, 'cross_validate_params', classmethod(cross_validate_params))

    async def test_control_honest_keys(self):
        self.make_pair()
        kind, got = await asyncio.wait_for(self.open(self.FUNDING), 30)
        self.assertEqual(('opened', 1, 1), (kind, len(self.alice.channels), len(self.bob.channels)))

    async def test_we_open(self):
        self.make_pair()
        names, sent = [], {}
        self.spy(self.p_ab, names, sent)
        real = self.bob.make_local_config_for_new_channel
        remote = []

        def remote_config(**kw):
            cfg, keys = real(**kw)
            cfg.payment_basepoint = OnlyPubkeyKeypair(sent['open_channel']['payment_basepoint'])
            remote.append(cfg)
            return cfg, keys
        with mock.patch.object(self.bob, 'make_local_config_for_new_channel', remote_config), \
                self.remote_accepts_its_own_config(remote):
            kind, got = await asyncio.wait_for(self.open(self.FUNDING), 30)
        await asyncio.sleep(0.1)
        outcome = (kind, str(got) if kind == 'refused' else 'channel', 'funding_created' in names,
                   len(self.alice.channels), len(self.bob.channels))
        self.assertEqual(('refused', KEYS_MUST_DIFFER, False, 0, 0), outcome)

    async def test_they_open(self):
        """bob is us"""
        self.make_pair()
        us = self.bob
        real = self.alice.make_local_config_for_new_channel
        remote = []

        def remote_config(**kw):
            cfg, keys = real(**kw)
            remote.append(cfg)
            funding = lnutil.derive_multisig_funding_key_if_they_opened(
                funding_root_secret=us.funding_root_keypair.privkey,
                remote_node_id_or_prefix=self.alice.node_keypair.pubkey,
                remote_funding_pubkey=cfg.multisig_key.pubkey)
            cfg.payment_basepoint = OnlyPubkeyKeypair(lnutil.derive_payment_basepoint(
                static_payment_secret=us.static_payment_key.privkey, funding_pubkey=funding.pubkey).pubkey)
            return cfg, keys
        errors = []
        real_accept = self.p_ba._on_open_channel

        async def _on_open_channel(payload, taken):
            try:
                return await real_accept(payload, taken)
            except Exception as e:
                errors.append(str(e))
                raise
        self.p_ba._on_open_channel = _on_open_channel
        names, sent = [], {}
        self.spy(self.p_ab, names, sent)
        with mock.patch.object(self.alice, 'make_local_config_for_new_channel', remote_config), \
                self.remote_accepts_its_own_config(remote), mock.patch.object(lnpeer, 'LN_P2P_NETWORK_TIMEOUT', 2):
            kind, got = await asyncio.wait_for(self.open(self.FUNDING), 30)
        await asyncio.sleep(0.1)
        equal = [c.config[LOCAL].payment_basepoint.pubkey == c.config[REMOTE].payment_basepoint.pubkey
                 for c in us.channels.values()]
        outcome = (kind, errors, 'funding_created' in names, len(us.channels), equal)
        self.assertEqual(('refused', [KEYS_MUST_DIFFER], False, 0, []), outcome)


TO_LOCAL_KEYS = TestWhoseCommitment.OTHER_KEYS
MIRROR = dict(points=True, delay=True)
NOT_SURE = 'not sure who closed. maybe co-op close?'


class TestOursWithoutToLocal(_Side, _on._Newer):
    """our commitment that another copy of this wallet has published: all we had is in payments, or below the dust limit.
    The two sides share a key"""
    # without the payment key
    KEY_SETS = ((('delayed_basepoint',), {}), (('revocation_basepoint',), {}), (TO_LOCAL_KEYS, MIRROR))

    def older_file(self, seed: int, names, **kw):
        """(alice's channel in the copy that went on, bob's, alice's in the older file): all alice had is in a payment"""
        a, b = self.fundee_with(seed, 100_000)
        old, old_b = self.fundee_with(seed, 100_000)
        for x, y in ((a, b), (old, old_b)):
            same_keys(x, y, names, **kw)
        self.alice._channels.clear()
        self.alice._add_channel(old)
        self.offer(a, b, preimage=b'\x41' * 32, sat=99_950)
        force_state_transition(a, b)
        self.assertEqual((0, 1), (old.get_latest_ctn(LOCAL), a.get_latest_ctn(LOCAL)))
        return a, b, old

    def of_one_number(self, seed: int, names, **kw):
        """each copy has another commitment 1; in that of the other copy there are two payments to alice, and no share of
        hers. (alice's channel in the other copy, bob's, alice's in this copy, bob's as this copy knows it)"""
        a, b = self.fundee_with(seed, 100)
        old, old_b = self.fundee_with(seed, 100)
        for x, y in ((a, b), (old, old_b)):
            same_keys(x, y, names, **kw)
            self.offer(y, x, preimage=_tr.PREIMAGE, sat=200_000)
        self.alice._channels.clear()
        self.alice._add_channel(old)
        self.offer(b, a, preimage=_on.HELD, sat=300_000)
        force_state_transition(b, a)
        force_state_transition(old_b, old)
        self.assertEqual((1, 1), (old.get_latest_ctn(LOCAL), a.get_latest_ctn(LOCAL)))
        self.assertNotEqual(self.ctx_of(a).txid(), self.ctx_of(old).txid())
        return a, b, old, old_b

    async def test_the_second_stage_is_swept(self):
        for i, (names, kw) in enumerate(self.KEY_SETS):
            with self.subTest(names=names):
                a, _b, old = self.older_file(0xb1 + i, names, **kw)
                ctx = self.ctx_of(a)
                first = self.first_stage([self.info(a, ctx, 'offered-htlc')])
                states = []
                with self.up_to_date():
                    self.mined(ctx)
                    self.mine_blocks(_tr.DEEP)
                    states.append(await self.watch(old, ctx))
                    self.mined(first)
                    states.append(await self.watch(old, ctx))
                    self.mine_blocks(5)  # our delay
                    taken = await self.take_all(ctx)
                    self.mine_blocks(_tr.DEEP)
                    states.append(await self.watch(old, ctx))
                self.assertEqual(([CLOSED, CLOSED, REDEEMED], {f'{first.txid()}:0': 99_950}), (states, taken))

    async def test_of_one_number(self):
        for i, (names, kw) in enumerate(self.KEY_SETS):
            with self.subTest(names=names):
                a, _b, old, _old_b = self.of_one_number(0xb5 + i, names, **kw)
                self.assertEqual((True, ['local_anchor'] + ['our_ctx_htlc_no_remote_sig'] * 2, [WE_CLOSED]),
                                 self.answer(old, self.ctx_of(a)))

    async def test_revoked_by_us(self):
        """there is nothing to claim in it: as before, our anchor is not spent"""
        for i, (names, kw) in enumerate(self.KEY_SETS):
            with self.subTest(names=names):
                a, _b, old, old_b = self.of_one_number(0xb9 + i, names, **kw)
                self.pay(old_b, old, 0x62)
                self.assertEqual(3, old.get_oldest_unrevoked_ctn(LOCAL))
                self.assertEqual((False, [], [NOT_SURE]), self.answer(old, self.ctx_of(a)))

    async def test_the_number_is_not_compared_with_the_remotes(self):
        """the remote's number can be one more than ours, or one less"""
        def numbers(chan):
            return chan.get_oldest_unrevoked_ctn(LOCAL), chan.get_oldest_unrevoked_ctn(REMOTE)
        for i, (names, kw) in enumerate(self.KEY_SETS):
            with self.subTest(names=names, remote='one more'):
                a, _b, old, old_b = self.of_one_number(0xca + i, names, **kw)
                old.settle_htlc(_tr.PREIMAGE, 0)
                old_b.receive_htlc_settle(_tr.PREIMAGE, 0)
                old_b.receive_new_commitment(*old.sign_next_commitment())
                old.receive_revocation(old_b.revoke_current_commitment())
                self.assertEqual((1, 2), numbers(old))
                self.assertEqual((True, ['local_anchor'] + ['our_ctx_htlc_no_remote_sig'] * 2, [WE_CLOSED]),
                                 self.answer(old, self.ctx_of(a)))
            with self.subTest(names=names, remote='one less'):  # we have revoked the commitment
                a, _b, old, old_b = self.of_one_number(0xcd + i, names, **kw)
                self.offer(old_b, old, preimage=b'\x63' * 32, sat=50_000)
                old.receive_new_commitment(*old_b.sign_next_commitment())
                old.revoke_current_commitment()
                self.assertEqual((2, 1), numbers(old))
                self.assertEqual((False, [], [NOT_SURE]), self.answer(old, self.ctx_of(a)))

    async def test_a_collaborative_close_paying_to_their_to_remote_script(self):
        for i, (names, kw) in enumerate(self.KEY_SETS):
            with self.subTest(names=names):
                a, b = self.pair(0xc1 + i)
                same_keys(a, b, names, **kw)
                self.pay(a, b, 0x34)
                their_script = b'\x00\x20' + sha256(_tr.to_remote_script(b))
                self.assertEqual((False, [], [NOT_SURE]), self.answer(a, self.coop_close(a, b, their_script)))


class TestTheirPaymentsWithoutOurShare(_Side, _on._Newer):
    """the remote's commitment, where our share is below the dust limit: the payments that this copy knows are taken"""

    def we_opened(self, seed: int, *, behind: bool, preimages=(_tr.PREIMAGE, _on.HELD)):
        """(bob's channel, alice's in this copy). Alice pays the fees, and has 1100 sat. Two copies of one channel: with
        `behind`, this one does not have the last payment. Alice may reveal the first of `preimages` by default"""
        out = []
        for payments in (2 if behind else 1, 1):
            a, b = create_test_channels(alice_lnwallet=self.alice, bob_lnwallet=self.bob, random_seed=bytes([seed]) * 32,
                                        local_msat=1_100_000, remote_msat=1_000_000_000, feerate=253)
            same_keys(a, b, TO_LOCAL_KEYS, **MIRROR)
            for preimage, sat in list(zip(preimages, (200_000, 300_000)))[:payments]:
                self.offer(b, a, preimage=preimage, sat=sat)
                force_state_transition(b, a)
            out.append((a, b))
        (_a, b), (old, _old_b) = out
        self.alice._channels.clear()
        self.alice._add_channel(old)
        return b, old

    async def taken_from(self, chan, ctx) -> list:
        with self.up_to_date():
            self.mined(ctx)
            self.mine_blocks(5)  # our delay
            await self.watch(chan, ctx)
            return sorted((await self.take_all(ctx)).values())

    async def test_the_file_is_not_behind(self):
        b, chan = self.we_opened(0xc5, behind=False)
        self.assertEqual([200_000], await self.taken_from(chan, self.ctx_of(b)))

    async def test_the_file_is_one_behind(self):
        """what it took before is still taken"""
        b, chan = self.we_opened(0xc6, behind=True)
        ctx = self.ctx_of(b)
        self.assertEqual([330, 330, 200_000, 300_000, 500_000], [o.value for o in ctx.outputs()])
        self.assertEqual([200_000, 500_000], await self.taken_from(chan, ctx))

    async def test_the_file_is_one_behind_and_we_cannot_take_the_payment(self):
        """its preimage is not public: the output is watched as before, not only until the payment expires"""
        b, chan = self.we_opened(0xc9, behind=True, preimages=(_on.HELD, _tr.PREIMAGE))
        self.assertEqual(
            (True, ['local_anchor', 'our_ctx_htlc_no_remote_sig', 'our_ctx_htlc_no_remote_sig', 'our_ctx_to_local'], [WE_CLOSED]),
            self.answer(chan, self.ctx_of(b)))

    async def test_revoked(self):
        _a, b, old, old_b = TestOursWithoutToLocal.of_one_number(self, 0xc7, TO_LOCAL_KEYS, **MIRROR)
        self.pay(old_b, old, 0x62)
        self.assertEqual(3, old.get_oldest_unrevoked_ctn(REMOTE))
        ctx = self.ctx_of(b)
        self.assertEqual((True, ['local_anchor', 'our_ctx_to_local', 'their_ctx_htlc_for_revoked_ctx'], [WE_CLOSED]),
                         self.answer(old, ctx))
        # the payment that this copy knows, and what bob has left of 1 000 000 (see TestBackups.CALM for the fee)
        self.assertEqual([200_000, 1_000_000 - 500_000 - 8_808 - 660], await self.taken_from(old, ctx))

    async def test_the_htlc_key_too(self):
        """no commitment of ours can have a payment then, that could be taken for one of the remote's"""
        for sent in (True, False):
            with self.subTest(sent=sent):
                a, b = self.pair(0xc8)
                same_keys(a, b, TO_LOCAL_KEYS + ('htlc_basepoint',), **MIRROR)
                src, dst = (a, b) if sent else (b, a)
                self.offer(src, dst, preimage=_tr.PREIMAGE, sat=100_000)
                with self.assertRaisesRegex(lnutil.LNProtocolWarning, 'failed verifying HTLC signatures'):
                    force_state_transition(src, dst)


class _Backups(_Side, _cp._Copy):

    def imported(self, a, ctx, *, version: int = 3) -> ChannelBackup:
        """the copy of alice's channel, as this version of the app or an older one made it, in a wallet without the channel"""
        self.alice._channels.clear()
        self.alice._add_channel(a)
        backup = self.only_a_copy(a, ctx)
        if version == 3:
            return backup
        ours = a.config[LOCAL].payment_basepoint.pubkey if version else None
        storage = dataclasses.replace(backup.cb, backup_version=version, local_payment_basepoint=ours)
        old = ChannelBackup(storage, lnworker=self.alice)
        old.get_funding_tx = backup.get_funding_tx
        self.alice._channel_backups[old.channel_id] = old
        return old

    @staticmethod
    def amounts(ctx, infos) -> dict:
        """{name: sat}, without the anchors"""
        return {info.name: ctx.outputs()[int(prevout.split(':')[1])].value
                for prevout, info in infos.items() if not info.name.endswith('_anchor')}

    def closed_by(self, seed: int, names, **kw):
        """name -> (alice's channel, the commitment that closed it)"""
        a, b = self.pair(seed)
        same_keys(a, b, names, **kw)
        self.pay(a, b, 0x51)
        yield 'ours', a, self.ctx_of(a)
        yield 'theirs', a, self.ctx_of(b)
        a, b = self.pair(seed + 1)
        same_keys(a, b, names, **kw)
        self.with_htlcs(a, b)
        yield 'theirs, with payments', a, self.ctx_of(b)
        a, b = self.fundee_with(seed + 2, 300_000)
        same_keys(a, b, names, **kw)
        self.pay(b, a, 0x52, sat=1_000)
        revoked = self.ctx_of(b)
        self.pay(b, a, 0x53, sat=400_000)
        yield 'theirs, revoked', a, revoked

    async def until_redeemed(self, backup, ctx):
        """(all that is taken, the states, can it be deleted, is it still there)"""
        states, deletable, there = [], [], []

        async def step():
            states.append(await self.watch(backup, ctx))
            deletable.append(backup.can_be_deleted())
            there.append(self.is_there(backup))
        with self.up_to_date():
            self.mined(ctx)
            self.mine_blocks(5)  # our delay
            await step()
            taken = await self.take_all(ctx)
            self.mine_blocks(_tr.DEEP)
            await step()
        return sorted(taken.values()), states, deletable, there


class TestBackups(_Backups):
    """imported backups; the answers for one that shares only the payment key are as before"""

    async def test_imported(self):
        a, b = self.pair(0x71)
        same_keys(a, b, ('payment_basepoint',))
        self.pay(a, b, 0x51)
        self.alice._add_channel(a)
        cb = ChannelBackup(self.alice.create_channel_backup(a.channel_id), lnworker=self.alice)
        got = {}
        for name, ctx in (('theirs', self.ctx_of(b)), ('ours', self.ctx_of(a))):
            cb.get_funding_tx = lambda: ctx
            is_local, infos = cb.get_ctx_sweep_info(ctx)
            got[name] = is_local, kinds(infos)
        self.assertEqual(RECORDED_IMPORTED, got)

    # the shares, in sat: 5 BTC each and a payment of 10 000; or two payments; or the remote had 1 000 000 and we 300 000,
    # and it paid 1 000. The opener pays 1124 weight units and 172 for each payment, at 6000 sat/kw, and both anchors
    CALM = (500_000_000 - 10_000 - 6_744 - 660, 500_000_000 + 10_000)
    WITH_PAYMENTS = (500_000_000 - 100_000 - 8_808 - 660, 500_000_000 - 200_000)
    REVOKED = (300_000 + 1_000, 1_000_000 - 1_000 - 6_744 - 660)

    async def test_other_keys(self):
        """the remote's commitments are the remote's, whatever version made the copy. Our share comes back, and so does the
        output that has the script of our to_local"""
        def theirs(ours, other):
            return False, {'their_ctx_to_remote_backup': ours, 'our_ctx_to_local': other}
        for version in (3, 2):
            with self.subTest(version=version):
                got = {}
                for name, a, ctx in self.closed_by(0xd1, TO_LOCAL_KEYS, **MIRROR):
                    is_local, infos = self.imported(a, ctx, version=version).get_ctx_sweep_info(ctx)
                    got[name] = is_local, self.amounts(ctx, infos)
                self.assertEqual({
                    'ours': (True, {'our_ctx_to_local': self.CALM[0]}),
                    'theirs': theirs(*self.CALM),
                    'theirs, with payments': theirs(*self.WITH_PAYMENTS),
                    'theirs, revoked': theirs(*self.REVOKED)}, got)

    async def test_payment_key_too(self):
        """the outputs do not tell the two sides apart: both shares are taken, whosever commitment it is"""
        for version in (3, 2):
            with self.subTest(version=version):
                got = {}
                for name, a, ctx in self.closed_by(0xd5, ('payment_basepoint',) + TO_LOCAL_KEYS, **MIRROR):
                    is_local, infos = self.imported(a, ctx, version=version).get_ctx_sweep_info(ctx)
                    got[name] = is_local, kinds(infos), sorted(
                        sat for info_name, sat in self.amounts(ctx, infos).items() if not info_name.endswith('_no_remote_sig'))
                both = ['local_anchor', 'our_ctx_to_local', 'their_ctx_to_remote_backup']
                self.assertEqual({
                    'ours': (True, both, sorted(self.CALM)),
                    'theirs': (True, both, sorted(self.CALM)),
                    'theirs, with payments': (True, sorted(both + ['our_ctx_htlc_no_remote_sig'] * 2),
                                              sorted(self.WITH_PAYMENTS)),
                    'theirs, revoked': (True, both, sorted(self.REVOKED))}, got)

    async def _until_redeemed(self, seed: int, names, scenes: dict):
        for name, a, ctx in list(self.closed_by(seed, names, **MIRROR)):
            if name in scenes:
                with self.subTest(name=name):
                    backup = self.imported(a, ctx)
                    self.assertEqual((sorted(scenes[name]), [CLOSED, REDEEMED], [False, True], [True, False]),
                                     await self.until_redeemed(backup, ctx))

    async def test_other_keys_until_redeemed(self):
        """nothing in the remote's commitment is waited for as a payment that another copy could take"""
        await self._until_redeemed(0xd9, TO_LOCAL_KEYS, {
            'theirs': self.CALM, 'theirs, with payments': self.WITH_PAYMENTS, 'theirs, revoked': self.REVOKED})

    async def test_payment_key_too_until_redeemed(self):
        await self._until_redeemed(0xdd, ('payment_basepoint',) + TO_LOCAL_KEYS, {
            'theirs': self.CALM, 'theirs, revoked': self.REVOKED})
        await self._until_redeemed(0xf1, ('payment_basepoint',) + TO_LOCAL_KEYS, {'ours': self.CALM})

    async def test_the_second_stage_of_another_copy(self):
        """our commitment with payments in flight: what another copy of the wallet has claimed in it is swept too"""
        for i, names in enumerate((TO_LOCAL_KEYS, ('payment_basepoint',) + TO_LOCAL_KEYS)):
            for version in (3, 2):
                with self.subTest(names=names, version=version):
                    a, b = self.pair(0xf6 + 2 * i + (3 - version))  # one wallet: each scene needs a commitment of its own
                    same_keys(a, b, names, **MIRROR)
                    self.with_htlcs(a, b)
                    ctx = self.ctx_of(a)
                    firsts = self.first_stages(a, ctx)
                    backup = self.imported(a, ctx, version=version)
                    with self.up_to_date():
                        for tx in (ctx, *firsts):
                            self.mined(tx)
                        self.mine_blocks(5)  # our delay
                        await self.watch(backup, ctx)
                        taken = await self.take_all(ctx)
                    shares = self.WITH_PAYMENTS if 'payment_basepoint' in names else self.WITH_PAYMENTS[:1]
                    self.assertEqual(sorted((100_000, 200_000) + shares), sorted(taken.values()))

    async def test_other_keys_in_a_wallet_with_other_lightning_keys(self):
        """a copy of version 2 does not have the key of to_remote, and this wallet cannot derive it: the rest is taken"""
        (a, ctx), = [(a, ctx) for name, a, ctx in self.closed_by(0xe1, TO_LOCAL_KEYS, **MIRROR) if name == 'theirs']
        backup = self.imported(a, ctx, version=2)
        backup.lnworker = self.bob
        is_local, infos = backup.get_ctx_sweep_info(ctx)
        self.assertEqual((False, {'our_ctx_to_local': self.CALM[1]}), (is_local, self.amounts(ctx, infos)))

    async def test_other_keys_with_the_saved_state(self):
        """the saved state shows that the commitment is revoked: the penalty takes that output, without a delay"""
        (a, ctx), = [(a, ctx) for name, a, ctx in self.closed_by(0xe5, TO_LOCAL_KEYS, **MIRROR) if name == 'theirs, revoked']
        record = a.state_backup_record(lambda *_a: 1_700_000_123)
        backup = self.imported(a, ctx)
        with mock.patch.object(self.alice, 'saved_state_justice_record', return_value=record):
            is_local, infos = backup.get_ctx_sweep_info(ctx)
        self.assertEqual((False, {'their_ctx_to_remote_backup': self.REVOKED[0], 'to_local_for_revoked_ctx': self.REVOKED[1]}),
                         (is_local, self.amounts(ctx, infos)))

    async def test_onchain_backup_has_no_configs(self):
        a, b = self.pair(0x72)
        self.alice._add_channel(a)
        st = self.alice.create_channel_backup(a.channel_id)
        onchain = ChannelBackup(lnutil.OnchainChannelBackupStorage(
            node_id_prefix=bytes(st.node_id)[:4], funding_txid=st.funding_txid, funding_index=st.funding_index,
            funding_address=st.funding_address, is_initiator=st.is_initiator), lnworker=self.alice)
        self.assertEqual({}, onchain.config)
        self.assertIs(False, lnsweep.the_two_sides_share_a_key(onchain))


class TestBackupsNoAnchors(_Backups):
    """to_remote is an address of the wallet"""
    TEST_ANCHOR_CHANNELS = False

    async def test_other_keys(self):
        got = {}
        for name, a, ctx in self.closed_by(0xe9, TO_LOCAL_KEYS, **MIRROR):
            is_local, infos = self.imported(a, ctx).get_ctx_sweep_info(ctx)
            got[name] = is_local, self.amounts(ctx, infos)
        self.assertEqual({
            'ours': (True, {'our_ctx_to_local': 500_000_000 - 10_000 - 4_344}),  # 724 weight units
            'theirs': (False, {'our_ctx_to_local': 500_000_000 + 10_000}),
            'theirs, with payments': (False, {'our_ctx_to_local': 500_000_000 - 200_000}),
            'theirs, revoked': (False, {'our_ctx_to_local': 1_000_000 - 1_000 - 4_344})}, got)

    async def test_a_copy_without_our_payment_key(self):
        """as the oldest version made them: nothing can be told, and nothing fails"""
        got = {}
        for i, (names, kw) in enumerate(((('revocation_basepoint',), {}), (TO_LOCAL_KEYS, MIRROR))):
            for name, a, ctx in self.closed_by(0xed + 4 * i, names, **kw):
                backup = self.imported(a, ctx, version=0)
                got[names, name] = backup.get_ctx_sweep_info(ctx), backup.can_be_deleted()
        self.assertEqual(8, len(got))
        self.assertEqual([((False, {}), True)] * 8, list(got.values()))
        a, _b = self.pair(0xf5)  # the control: no key is shared
        self.assertIs(False, lnsweep.the_two_sides_share_a_key(self.imported(a, self.ctx_of(a), version=0)))


# recorded before BR-742
RECORDED_IMPORTED = {'theirs': (False, ['remote_anchor', 'their_ctx_to_remote_backup']),
                     'ours': (True, ['local_anchor', 'our_ctx_to_local'])}
