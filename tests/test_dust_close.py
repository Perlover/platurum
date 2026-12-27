"""A closed channel ends when nothing that is worth its sweep can ever be taken from it, and not before."""
import json
import logging
import types
from unittest import mock

from electrum import bitcoin, lnchannel, lnsweep
from electrum.crypto import sha256
from electrum.lnchannel import Channel, ChannelBackup
from electrum.lnsweep import KeepWatchingTXO, SweepInfo
from electrum.lnutil import LOCAL, REMOTE, OnchainChannelBackupStorage
from electrum.transaction import (
    PartialTransaction, PartialTxInput, PartialTxOutput, Transaction, TxOutpoint)

from . import test_to_remote_without_pcp as _known_paths
from .test_copy_htlcs import _Copy
from .test_lnchannel import force_state_transition
from .test_our_newer_ctx import SENT_1, SENT_2, to_local_script
from .test_to_remote_without_pcp import _TwoWallets, CLOSED, DEEP, OPEN, REDEEMED, PREIMAGE, to_remote_of


CLTV = 600_500  # of the payments
YEARS = 55_000  # blocks
SAT_1 = 1000  # sat/kvB


class _Dust(_Copy):

    # what the fee of a first-stage tx leaves of the payment: with anchors all, another input pays it.
    # else 663 and 703 weight units at 253 sat/kw
    FEE_SENT, FEE_RECEIVED = 0, 0

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.set_fees(SAT_1)

    @staticmethod
    def with_small_outputs(*chans):
        """both sides take outputs of 200 sat: create_test_channels gives one of them a limit of 1300"""
        for chan in chans:
            for side in (LOCAL, REMOTE):
                chan.config[side].dust_limit_sat = 200
        return chans

    def pair(self, seed: int, **kw):
        kw.setdefault('feerate', 6000 if self.TEST_ANCHOR_CHANNELS else 253)
        return self.with_small_outputs(*super().pair(seed, **kw))

    def left_with(self, seed: int, sat: int):
        real = _known_paths.create_test_channels
        with mock.patch.object(_known_paths, 'create_test_channels', lambda **kw: self.with_small_outputs(*real(**kw))):
            return super().left_with(seed, sat)

    def as_known(self, how: str, old: Channel, a: Channel, ctx):
        """what alice has of the channel: all of it, an older file, or only a copy"""
        self.alice._channels.clear()
        self.alice._add_channel(old if how == 'older file' else a)
        return {'known': a, 'older file': old}.get(how) or self.only_a_copy(a, ctx)

    def balance(self, seed: int, how: str, sat: int, *, theirs: bool):
        """(the channel, the commitment that closed it): `sat` is all that alice has"""
        old, b, a = self.left_with(seed, sat)
        ctx = self.ctx_of(b if theirs else a)
        self.assertIn(sat, [o.value for o in ctx.outputs()])
        return self.as_known(how, old, a, ctx), ctx

    def payment(self, seed: int, sat: int, *, sent: bool, preimage: bytes = None, cltv: int = CLTV):
        """(alice's channel, bob's, alice's in an older file): one payment in flight"""
        a, b = self.pair(seed)
        old, _old_b = self.pair(seed)
        x, y = (a, b) if sent else (b, a)
        self.offer(x, y, preimage=preimage or (SENT_1 if sent else PREIMAGE), sat=sat, cltv=cltv)
        force_state_transition(x, y)
        self.alice._channels.clear()
        self.alice._add_channel(a)
        return a, b, old

    def second_stage(self, seed: int, how: str, sat: int):
        """(the channel, our commitment, the tx that has taken a payment that we sent: `sat` is what it leaves)"""
        a, _b, old = self.payment(seed, sat + self.FEE_SENT, sent=True)
        ctx = self.ctx_of(a)
        first = self.first_stage([self.info(a, ctx, 'offered-htlc')])
        self.assertEqual([sat], [o.value for o in first.outputs()])
        return self.as_known(how, old, a, ctx), ctx, first

    def close(self, chan, ctx, *others) -> None:
        """ctx and the others are mined, and all of ours that is worth more than 2000 sat is back in the wallet"""
        self.mined(ctx)
        taken = {txin.prevout.to_str() for tx in others for txin in tx.inputs()}
        for prevout, info in chan.get_ctx_sweep_info(ctx)[1].items():
            if isinstance(info, SweepInfo) and not info.is_anchor() and info.txin.value_sats() > 2000 and prevout not in taken:
                self.mined(self.spend(info.txin))
        for tx in others:
            self.mined(tx)

    async def after(self, chan, ctx, *blocks: int) -> list:
        """the state after each of these numbers of blocks, one after the other"""
        states = []
        with self.up_to_date():
            for n in blocks:
                self.mine_blocks(n)
                states.append(await self.watch(chan, ctx))
        return states

    async def at(self, chan, ctx, *heights: int) -> list:
        states = []
        for height in heights:
            states += await self.after(chan, ctx, height - self.adb.get_local_height())
        return states

    def by_bob(self, b: Channel, ctx, name: str) -> Transaction:
        """bob takes the payment that alice has sent"""
        self.bob.save_preimage(sha256(SENT_1), SENT_1, mark_as_public=True)
        (info,) = [i for i in b.get_ctx_sweep_info(ctx)[1].values() if i.name.startswith(name)]
        outputs = [info.txout or PartialTxOutput.from_address_and_value(self.bob.wallet.get_receiving_address(), 300)]
        tx = PartialTransaction.from_io([info.txin], outputs, locktime=0, version=2, BIP69_sort=False)
        self.bob.wallet.sign_transaction(tx, password=None, ignore_warnings=True)
        return Transaction(tx.serialize())

    def gifts(self, a: Channel, ctx, *sats: int) -> Transaction:
        """as paid_with_our_anchor, with many outputs"""
        model = self.paid_with_our_anchor(a, ctx, sum(sats))
        inputs = []
        for txin, value in zip(model.inputs(), (330, sum(sats))):
            inputs.append(PartialTxInput(
                prevout=txin.prevout, nsequence=txin.nsequence, script_sig=b'', witness=txin.witness))
            inputs[-1]._trusted_value_sats = value
        outputs = [PartialTxOutput.from_address_and_value(self.script_of(a), sat) for sat in sats]
        return Transaction(PartialTransaction.from_io(inputs, outputs, version=2, BIP69_sort=False).serialize())


class TestTheThreshold(_Dust):
    """at 1 sat/vb, the lowest rate: what is left of the output has to be more than 546 sat, the dust limit. (84 vbytes, and
    a quarter of the witness.) The states are those after years: each number is the last one that is not waited for"""

    # of a payment, in the commitment of the node: (sent, received), and the same if it is revoked
    THEIRS, REVOKED = (684, 690), (692, 691)
    TO_REMOTE = 657
    # a payment that we sent, in our commitment. with anchors: what its second stage leaves. without them: the payment itself,
    # the witness of an HTLC-timeout tx has 283 bytes, or one less
    SENT = 667

    seed = 0x10

    def next_seed(self) -> int:
        self.seed += 1
        return self.seed

    async def _ends(self, make, sat: int) -> None:
        got = {}
        for value in (sat, sat + 1):
            chan, ctx, *others = make(value)
            self.close(chan, ctx, *others)
            got[value] = await self.after(chan, ctx, YEARS), chan.can_be_deleted()
        self.assertEqual({sat: ([REDEEMED], True), sat + 1: ([CLOSED], False)}, got)

    async def test_our_to_local(self):
        for how in ('known', 'older file', 'copy'):
            with self.subTest(how):
                await self._ends(lambda sat: self.balance(self.next_seed(), how, sat, theirs=False), 667)

    async def test_our_to_remote(self):
        if not self.TO_REMOTE:  # an address of the wallet
            chan, ctx = self.balance(self.next_seed(), 'known', 5000, theirs=True)
            self.close(chan, ctx)
            self.assertEqual([REDEEMED], await self.after(chan, ctx, 20))
            return
        for how in ('known', 'older file', 'copy'):
            with self.subTest(how):
                await self._ends(lambda sat: self.balance(self.next_seed(), how, sat, theirs=True), self.TO_REMOTE)

    async def test_our_to_remote_in_a_copy_found_by_the_seed(self):
        """such a copy can only be deleted when it is over"""
        if not self.TO_REMOTE:
            return
        got = {}
        for sat in (self.TO_REMOTE, self.TO_REMOTE + 1):
            _old, b, a = self.left_with(self.next_seed(), sat)
            ctx = self.ctx_of(b)
            self.alice._channels.clear()
            self.alice._add_channel(a)
            st = self.alice.create_channel_backup(a.channel_id)
            self.alice._channels.clear()
            storage = OnchainChannelBackupStorage(
                node_id_prefix=st.node_id[:16], funding_txid=st.funding_txid, funding_index=st.funding_index,
                funding_address=st.funding_address, is_initiator=st.is_initiator)
            copy = ChannelBackup(storage, lnworker=self.alice)
            copy.get_funding_tx = lambda: types.SimpleNamespace(locktime=0)
            self.alice._channel_backups[copy.channel_id] = copy
            self.alice.db.get_dict('onchain_channel_backups')[copy.channel_id.hex()] = storage
            # the funding key of the test channels is not made from the seed
            with mock.patch.object(lnsweep, 'derive_multisig_funding_key_if_they_opened', lambda **kw: a.keys.multisig_key):
                self.mined(ctx)
                got[sat] = await self.after(copy, ctx, YEARS), copy.channel_id in self.alice.channel_backups, copy.can_be_deleted()
        self.assertEqual({657: ([REDEEMED], False, True), 658: ([CLOSED], True, False)}, got)

    async def test_the_second_stage(self):
        for how in ('known', 'older file', 'copy'):
            with self.subTest(how):
                await self._ends(lambda sat: self.second_stage(self.next_seed(), how, sat), 667)

    async def test_a_longer_delay_makes_a_longer_script(self):
        """from 17 blocks on the delay takes one more byte: 122 vbytes"""
        def make(sat, *, stage):
            a, b = self.pair(self.next_seed())
            for config in (a.config[REMOTE], b.config[LOCAL]):
                config.to_self_delay = 144
            self.offer(b, a, preimage=PREIMAGE, sat=sat + self.FEE_RECEIVED)
            force_state_transition(b, a)
            self.alice._channels.clear()
            self.alice._add_channel(a)
            ctx = self.ctx_of(a)
            return a, ctx, *([self.first_stage([self.info(a, ctx, 'received-htlc')])] if stage == 2 else [])
        for stage in (1, 2):
            with self.subTest(stage):
                await self._ends(lambda sat: make(sat, stage=stage), 668)

    async def test_a_payment_that_we_received_and_have_not_taken(self):
        def make(sat):
            a, _b, _old = self.payment(self.next_seed(), sat + self.FEE_RECEIVED, sent=False)
            return a, self.ctx_of(a)
        await self._ends(make, 667)

    async def test_a_payment_that_we_sent_and_nobody_has_taken(self):
        def make(sat):
            a, _b, _old = self.payment(self.next_seed(), sat, sent=True)
            return a, self.ctx_of(a)
        await self._ends(make, self.SENT)

    async def test_a_payment_in_their_commitment(self):
        for sent, sat in zip((True, False), self.THEIRS):
            def make(value):
                a, b, _old = self.payment(self.next_seed(), value, sent=sent)
                return a, self.ctx_of(b)
            with self.subTest(sent=sent):
                await self._ends(make, sat)

    async def test_a_payment_in_their_revoked_commitment(self):
        for sent, sat in zip((True, False), self.REVOKED):
            def make(value):
                a, b, _old = self.payment(self.next_seed(), value, sent=sent)
                ctx = self.ctx_of(b)
                self.pay(a, b, 0x61)
                return a, ctx
            with self.subTest(sent=sent):
                await self._ends(make, sat)

    async def test_their_revoked_to_local(self):
        def make(sat):
            a, b = self.pair(self.next_seed(), local_msat=1_000_000_000, remote_msat=0)
            self.alice._channels.clear()
            self.alice._add_channel(a)
            self.pay(a, b, 0x61, sat=sat)
            ctx = self.ctx_of(b)
            self.assertIn(sat, [o.value for o in ctx.outputs()])
            self.pay(a, b, 0x62)
            return a, ctx
        await self._ends(make, 667)


class TestTheThresholdNoAnchors(TestTheThreshold):
    TEST_ANCHOR_CHANNELS = False
    FEE_SENT, FEE_RECEIVED = 167, 177
    THEIRS, REVOKED = (683, 690), (691, 690)
    TO_REMOTE = None
    SENT = 700


class TestWhenItEnds(_Dust):

    LEAVES_600 = 600  # a payment that we received: what our first-stage tx leaves of it is 600 sat

    async def test_as_soon_as_the_close_is_deep(self):
        got = {}
        for i, (how, theirs) in enumerate((h, t) for h in ('known', 'older file', 'copy') for t in (False, True)):
            if theirs and not self.TEST_ANCHOR_CHANNELS:
                continue
            chan, ctx = self.balance(0x31 + i, how, 600, theirs=theirs)
            self.in_mempool(ctx)
            states = [await self.watch(chan, ctx)]
            self.mined(ctx)
            got[how, theirs] = states + await self.after(chan, ctx, 0, 19, 1)  # 1, 20 and 21 confirmations
            if how == 'copy':
                self.assertFalse(self.is_there(chan))  # it removes itself
            else:
                self.assertTrue(chan.can_be_deleted())
        expected = {'known': OPEN, 'older file': OPEN, 'copy': lnchannel.ChannelState.OPENING}
        self.assertEqual({key: [expected[key[0]], CLOSED, CLOSED, REDEEMED] for key in got}, got)
        self.assertEqual(6 if self.TEST_ANCHOR_CHANNELS else 3, len(got))

    async def test_a_payment_that_we_sent_is_pending_until_its_cltv(self):
        """and 30 blocks: until then we can still learn that the node took it"""
        got = {}
        for i, theirs in enumerate((False, True)):
            a, b, _old = self.payment(0x41 + i, 600, sent=True)
            ctx = self.ctx_of(b if theirs else a)
            self.close(a, ctx)
            steps = []
            for height in (CLTV - 100, CLTV + 30, CLTV + 31):
                steps += [(state, self.alice.has_unresolved_sent_htlcs(sha256(SENT_1))) for state in await self.at(a, ctx, height)]
            got[theirs] = steps
            self.alice.network.blockchain()._height -= 1000
        self.assertEqual(dict.fromkeys((False, True), [(CLOSED, True), (CLOSED, True), (REDEEMED, False)]), got)

    async def test_the_same_in_their_revoked_commitment(self):
        """there the cltv does not matter to us, and is not known to the watcher"""
        a, b, _old = self.payment(0x43, 600, sent=True)
        ctx = self.ctx_of(b)
        self.pay(a, b, 0x61)
        self.close(a, ctx)
        self.assertEqual([CLOSED, CLOSED, REDEEMED], await self.after(a, ctx, 30, 4061 - 30, 1))

    async def test_a_received_payment_without_its_preimage(self):
        """the node chooses the cltv, and pays what it wants"""
        got = {}
        for i, (theirs, sat, cltv) in enumerate((t, s, c) for t in (False, True) for s in (900, 100_000) for c in (CLTV, 499_999_999)):
            a, b, _old = self.payment(0x44 + i, sat, sent=False, preimage=b'\x77' * 32, cltv=cltv)
            ctx = self.ctx_of(b if theirs else a)
            self.assertEqual([cltv], [i.until_height for i in a.get_ctx_sweep_info(ctx)[1].values() if isinstance(i, KeepWatchingTXO)])
            self.close(a, ctx)
            height = self.adb.get_local_height()
            self.assertGreater(height + 4061, CLTV)
            last = CLTV - 1 if cltv == CLTV else height + 4061
            got[theirs, sat, cltv] = await self.at(a, ctx, last, last + 1)
            self.alice.network.blockchain()._height = height
        self.assertEqual(8, len(got))
        self.assertEqual(dict.fromkeys(got, [CLOSED, REDEEMED]), got)

    async def test_a_received_payment_with_a_cltv_of_0(self):
        """the node sets it: it looks like a payment that we sent"""
        a, _b, _old = self.payment(0x4c, self.LEAVES_600, sent=False, cltv=0)
        ctx = self.ctx_of(a)
        info = self.info(a, ctx, 'received-htlc')
        self.assertEqual((600, 0), (info.txout.value, info.their_cltv_abs))
        self.mined(ctx)
        self.mined(self.spend(self.info(a, ctx, 'our_ctx_to_local').txin))
        self.assertEqual([CLOSED, REDEEMED], await self.after(a, ctx, 4061, 1))


class TestWhenItEndsNoAnchors(TestWhenItEnds):
    TEST_ANCHOR_CHANNELS = False
    LEAVES_600 = 777  # HTLC-success: 703 weight units at 253 sat/kw

    async def test_a_payment_whose_first_stage_leaves_dust(self):
        """HTLC-timeout pays 663 weight units at 6000 sat/kw: 622 sat are left of 4600. The payment itself is not dust, the
        node will want it: we could pay it twice if it did not count as pending"""
        a, b = self.pair(0x51, feerate=6000)
        self.alice._add_channel(a)
        self.offer(a, b, preimage=SENT_1, sat=4600)
        force_state_transition(a, b)
        ctx = self.ctx_of(a)
        info = self.info(a, ctx, 'offered-htlc')
        self.assertEqual((4600, 622), (info.txin.value_sats(), info.txout.value))
        self.mined(ctx)
        self.mined(self.spend(self.info(a, ctx, 'our_ctx_to_local').txin))
        self.assertEqual([CLOSED, CLOSED], await self.at(a, ctx, CLTV + 31, CLTV + YEARS))
        self.assertTrue(self.alice.has_unresolved_sent_htlcs(sha256(SENT_1)))
        self.mined(self.first_stage([info]))
        self.assertEqual([REDEEMED], await self.after(a, ctx, 20))


class TestTheFeesOfToday(_Dust):

    POLICIES = ('feerate:100000', 'fixed:5000', 'eta:2')  # the estimates are at 100 sat/vb meanwhile

    async def test_what_would_pay_is_waited_for(self):
        got = {}
        for i, (how, policy) in enumerate((h, p) for h in ('known', 'older file', 'copy') for p in self.POLICIES):
            for theirs in (False, True) if self.TEST_ANCHOR_CHANNELS else (False,):
                if theirs:
                    chan, ctx = self.balance(0x11 + i, how, 5000, theirs=True)
                    tx, idx = ctx, int(to_remote_of(chan, ctx).split(':')[1]) if how != 'copy' else None
                    self.mined(ctx)
                else:
                    chan, ctx, tx = self.second_stage(0x31 + i, how, 5000)
                    idx = 0
                    self.close(chan, ctx, tx)
                self.alice.config.FEE_POLICY_LIGHTNING = policy
                self.set_fees(100 * SAT_1)
                steps = await self.after(chan, ctx, YEARS) + [chan.can_be_deleted(), self.values(tx)]
                self.alice.config.FEE_POLICY_LIGHTNING = 'eta:2'
                self.set_fees(SAT_1)
                steps += await self.after(chan, ctx, 0) + [self.values(tx)]
                self.assertEqual([5000], self.values(tx))
                (info,) = [i for i in self.batched(tx).values() if i.txin.value_sats() == 5000]
                self.assertIn(idx, (None, info.txin.prevout.out_idx))
                self.mined(self.spend(info.txin))
                got[how, policy, theirs] = steps + await self.after(chan, ctx, 19, 1) + [chan.can_be_deleted()]
        self.assertEqual(18 if self.TEST_ANCHOR_CHANNELS else 9, len(got))
        self.assertEqual(dict.fromkeys(got, [CLOSED, False, [], CLOSED, [5000], CLOSED, REDEEMED, True]), got)

    def values(self, tx) -> list[int]:
        return [i.txin.value_sats() for i in self.batched(tx).values() if not i.is_anchor()]

    async def test_what_would_not_pay_is_not(self):
        got = {}
        for i, policy in enumerate(self.POLICIES + ('feerate:100',)):
            chan, ctx = self.balance(0x51 + i, 'known', 667, theirs=False)
            self.close(chan, ctx)
            self.alice.config.FEE_POLICY_LIGHTNING = policy
            got[policy] = await self.after(chan, ctx, YEARS)
        self.assertEqual(dict.fromkeys(self.POLICIES + ('feerate:100',), [REDEEMED]), got)


class TestTheFeesOfTodayNoAnchors(TestTheFeesOfToday):
    TEST_ANCHOR_CHANNELS = False
    FEE_SENT, FEE_RECEIVED = 167, 177


class TestTheirSecondStage(_Dust):
    """their revoked commitment: what their first-stage tx leaves of a payment is ours, as a penalty"""

    async def test_the_threshold(self):
        got = {}
        for i, (sat, seen) in enumerate(((667, None), (668, None), (667, self.in_mempool))):
            a, b, _old = self.payment(0x71 + i, sat + self.FEE_SENT, sent=False)
            ctx = self.ctx_of(b)
            (info,) = [x for x in b.get_ctx_sweep_info(ctx)[1].values() if x.name == 'offered-htlc']
            tx = PartialTransaction.from_io([info.txin], [info.txout], locktime=info.our_cltv_abs, version=2, BIP69_sort=False)
            self.bob.wallet.sign_transaction(tx, password=None, ignore_warnings=True)
            first = Transaction(tx.serialize())
            self.assertEqual([sat], [o.value for o in first.outputs()])
            (theirs,) = [x.txin for x in b.maybe_sweep_htlcs(ctx, first).values()]
            self.pay(a, b, 0x61)
            self.close(a, ctx, first)
            if seen:  # they take it back after their delay, with a tx that is never mined
                seen(self.spend(theirs))
            got[sat, bool(seen)] = await self.after(a, ctx, YEARS)
        self.assertEqual({(667, False): [REDEEMED], (668, False): [CLOSED], (667, True): [REDEEMED]}, got)


class TestTheirSecondStageNoAnchors(TestTheirSecondStage):
    TEST_ANCHOR_CHANNELS = False
    FEE_SENT, FEE_RECEIVED = 167, 177


class TestNotMined(_Dust):
    """the node and the server can show us any tx that spends an output, and it never gets into a block"""

    def in_a_claimed_block(self, tx) -> None:
        self.adb.add_transaction(tx, allow_unrelated=True)
        self.adb.add_unverified_or_unconfirmed_tx(tx.txid(), self.adb.get_local_height())

    async def test_our_anchor(self):
        """with and without a gift for us in the same tx"""
        got = {}
        for i, (theirs, how, gift, seen) in enumerate(
                (t, h, g, s) for t in (False, True) for h in ('known', 'older file', 'copy') for g in (0, 10_000)
                for s in (self.in_mempool, self.in_a_claimed_block)):
            if theirs and gift:
                continue  # our script is in our commitment only
            a, b, old = self.payment(0x11 + i, 100_000, sent=True)
            ctx = self.ctx_of(b if theirs else a)
            (anchor,) = [i for i in a.get_ctx_sweep_info(ctx)[1].values() if i.is_anchor()]
            tx = self.paid_with_our_anchor(a, ctx, gift) if gift else self.spend(anchor.txin)
            infos = a.get_ctx_sweep_info(ctx)[1]
            chan = self.as_known(how, old, a, ctx)
            self.mined(ctx)
            for info in infos.values():
                if not info.is_anchor() and (how == 'known' or 'htlc' not in info.name):
                    self.mined(self.spend(info.txin))
            self.mine_blocks(5000)
            seen(tx)
            got[theirs, how, gift, seen.__name__] = await self.after(chan, ctx, YEARS)
        self.assertEqual(18, len(got))
        self.assertEqual(dict.fromkeys(got, [REDEEMED]), got)

    async def test_what_pays_is_waited_for(self):
        chan, ctx = self.balance(0x31, 'known', 5000, theirs=True)
        self.mined(ctx)
        sweep = self.spend(self.info(chan, ctx, 'their_ctx_to_remote').txin)
        got = []
        for seen in (self.in_mempool, self.in_a_claimed_block, self.mined):
            seen(sweep)
            got += await self.after(chan, ctx, YEARS)
        self.assertEqual([CLOSED, CLOSED, REDEEMED], got)

    async def test_the_node_takes_a_small_payment(self):
        """the channel ends although the tx is not mined, and we still learn the preimage from it"""
        got = {}
        for i, theirs in enumerate((False, True)):
            a, b, _old = self.payment(0x32 + i, 600, sent=True)
            ctx = self.ctx_of(b if theirs else a)
            taken = self.by_bob(b, ctx, 'received-htlc' if theirs else 'their_ctx_htlc')
            self.close(a, ctx)
            self.in_mempool(taken)
            self.assertIsNone(self.alice.get_preimage(sha256(SENT_1)))
            with mock.patch.object(self.alice, 'htlc_fulfilled') as fulfilled:
                states = await self.at(a, ctx, CLTV + 30, CLTV + 31)
            got[theirs] = states, self.alice.get_preimage(sha256(SENT_1)), fulfilled.call_args
            self.alice._preimages.pop(sha256(SENT_1).hex(), None)
            self.alice.network.blockchain()._height -= 1000
            self.assertEqual(mock.call(a, sha256(SENT_1), 0), fulfilled.call_args)
        self.assertEqual({t: ([CLOSED, REDEEMED], SENT_1) for t in (False, True)}, {t: g[:2] for t, g in got.items()})

    async def test_the_second_stage_of_another_copy(self):
        """it is handed over at once, and when we would stop waiting for one, it has 2016 blocks to get into a block"""
        for i, how in enumerate(('older file', 'copy')):
            with self.subTest(how):
                chan, ctx, first = self.second_stage(0x34 + i, how, 100_000)
                self.close(chan, ctx)
                self.assertEqual([CLOSED], await self.after(chan, ctx, 4000))
                self.in_mempool(first)
                self.assertEqual([CLOSED], await self.after(chan, ctx, 0))
                self.assertEqual([0], list(self.batched(first)))
                self.assertIn(self.adb.db.get_transaction(first.txid()).outputs()[0].address, self.adb.get_addresses())
                self.assertEqual([CLOSED, CLOSED, REDEEMED], await self.after(chan, ctx, 62, 6077 - 4062, 1))

    async def test_the_same_when_it_is_mined(self):
        chan, ctx, first = self.second_stage(0x36, 'copy', 100_000)
        self.close(chan, ctx)
        self.mine_blocks(4000)
        self.in_mempool(first)
        self.assertEqual([CLOSED], await self.after(chan, ctx, 100))
        self.mined(first)
        self.assertEqual([CLOSED], await self.after(chan, ctx, YEARS))
        self.mined(self.spend(self.batched(first)[0].txin))
        self.assertEqual([CLOSED, REDEEMED], await self.after(chan, ctx, 19, 1))

    async def test_a_reorg(self):
        chan, ctx = self.balance(0x37, 'known', 600, theirs=True)
        self.mined(ctx)
        self.mine_blocks(DEEP)
        self.adb.db.remove_verified_tx(ctx.txid())
        self.adb.add_unverified_or_unconfirmed_tx(ctx.txid(), 0)
        states = await self.after(chan, ctx, YEARS)
        self.mined(ctx)
        self.assertEqual([OPEN, CLOSED, REDEEMED], states + await self.after(chan, ctx, 19, 1))

    async def test_the_history_is_not_here_yet(self):
        """the output might be spent already, by a tx that we do not know of"""
        chan, ctx = self.balance(0x38, 'known', 600, theirs=True)
        self.mined(ctx)
        self.mine_blocks(YEARS)
        with self.up_to_date(False):
            states = [await self.watch(chan, ctx)]
        self.assertEqual([CLOSED, REDEEMED], states + await self.after(chan, ctx, 0))


class TestGifts(_Dust):
    """anyone can spend our anchor after 16 blocks, and pay to our script"""

    async def _with(self, seed: int, how: str, *sats: int):
        a, _b, old = self.payment(seed, 100_000, sent=True)
        ctx = self.ctx_of(a)
        tx, to_local = self.gifts(a, ctx, *sats), self.info(a, ctx, 'our_ctx_to_local').txin
        payment = self.info(a, ctx, 'offered-htlc').txin
        chan = self.as_known(how, old, a, ctx)
        for x in (ctx, self.spend(to_local), tx):
            self.mined(x)
        if how == 'known':
            self.mined(self.spend(payment))
        return chan, ctx, tx

    async def test_one_that_pays_is_ours(self):
        """not at the fees of today, though"""
        got = {}
        for i, how in enumerate(('known', 'older file', 'copy')):
            self.set_fees(5 * SAT_1)
            chan, ctx, tx = await self._with(0x11 + i, how, 1000)
            steps = await self.after(chan, ctx, YEARS) + [chan.can_be_deleted(), list(self.batched(tx))]
            self.set_fees(SAT_1)
            steps += await self.after(chan, ctx, 0) + [list(self.batched(tx))]
            self.assertEqual([0], list(self.batched(tx)))
            self.mined(self.spend(self.batched(tx)[0].txin))
            got[how] = steps + await self.after(chan, ctx, 20) + [chan.can_be_deleted()]
        self.assertEqual(dict.fromkeys(got, [CLOSED, False, [], CLOSED, [0], REDEEMED, True]), got)
        self.assertEqual(3, len(got))

    async def test_many_that_do_not_pay(self):
        got = {}
        for i, how in enumerate(('known', 'older file', 'copy')):
            chan, ctx, _tx = await self._with(0x14 + i, how, *[667] * 40)
            got[how] = chan.can_be_deleted(), await self.after(chan, ctx, YEARS)
        self.assertEqual({'known': (False, [REDEEMED]), 'older file': (False, [REDEEMED]), 'copy': (True, [REDEEMED])}, got)

    async def test_one_among_many(self):
        for i in (0, 39):
            with self.subTest(i):
                sats = [330] * 40
                sats[i] = 668
                chan, ctx, _tx = await self._with(0x17 + (i > 0), 'copy', *sats)
                self.assertEqual((False, [CLOSED]), (chan.can_be_deleted(), await self.after(chan, ctx, YEARS)))

    async def test_after_the_channel_has_ended(self):
        """seen at the next start of the app"""
        got = {}
        for i, gift in enumerate((667, 668)):
            a, _b, old = self.payment(0x19 + i, 100_000, sent=True)
            ctx = self.ctx_of(a)
            tx, to_local = self.gifts(a, ctx, gift), self.info(a, ctx, 'our_ctx_to_local').txin
            chan = self.as_known('older file', old, a, ctx)
            self.mined(ctx)
            self.mined(self.spend(to_local))
            states = await self.after(chan, ctx, YEARS)
            self.mined(tx)
            got[gift] = states + await self.after(chan, ctx, 30, 0)
            if gift == 668:
                self.assertEqual([0], list(self.batched(tx)))
                self.mined(self.spend(self.batched(tx)[0].txin))
                got[gift] += await self.after(chan, ctx, 20, 0)
        self.assertEqual({667: [REDEEMED] * 3, 668: [REDEEMED, CLOSED, CLOSED, REDEEMED, REDEEMED]}, got)


class TestDeletionOfACopy(_Dust):

    async def test_our_part_of_their_commitment(self):
        got = {}

        def scene(name: str, happens=lambda copy, txin: None, *, sat: int = 50_000, mined=True) -> None:
            copy, ctx = self.balance(0x11 + len(got), 'copy', sat, theirs=True)
            if mined:
                self.mined(ctx)
            txin = self.info(copy, ctx, 'their_ctx_to_remote').txin
            happens(copy, txin)
            got[name] = copy.can_be_deleted()

        def no_funding_tx(copy, txin=None):
            copy.get_funding_tx = lambda: None

        def error(copy, txin=None):
            copy.create_sweeptxs_for_their_ctx = mock.Mock(side_effect=ZeroDivisionError)
        scene('not closed', mined=False)
        scene('closed')
        scene('swept, in the mempool', lambda copy, txin: self.in_mempool(self.spend(txin)))
        scene('swept', lambda copy, txin: self.mined(self.spend(txin)))
        scene('657 sat', sat=657)
        scene('658 sat', sat=658)
        scene('no funding tx', no_funding_tx)
        scene('no funding tx, swept', lambda copy, txin: (no_funding_tx(copy), self.mined(self.spend(txin))))
        scene('an error', error)
        scene('an error, no funding tx', lambda copy, txin: (no_funding_tx(copy), error(copy)))
        scene('an error, no funding tx, not closed', lambda copy, txin: (no_funding_tx(copy), error(copy)), mined=False)
        self.assertEqual({
            'not closed': True,
            'closed': False,
            'swept, in the mempool': False,
            'swept': True,
            '657 sat': True,
            '658 sat': False,
            'no funding tx': False,
            'no funding tx, swept': True,
            'an error': True,
            'an error, no funding tx': False,
            'an error, no funding tx, not closed': True,
        }, got)

    async def test_a_gift(self):
        got = {}
        for i, (gift, seen) in enumerate((g, s) for g in (667, 668) for s in (self.in_mempool, self.mined)):
            a, _b, ctx = self.closed(0x21 + i, payments=False)
            tx, to_local = self.gifts(a, ctx, gift), self.info(a, ctx, 'our_ctx_to_local').txin
            copy = self.as_known('copy', a, a, ctx)
            self.mined(ctx)
            self.mined(self.spend(to_local))
            seen(tx)
            got[gift, seen.__name__] = copy.can_be_deleted()
        self.assertEqual({(667, 'in_mempool'): True, (667, 'mined'): True, (668, 'in_mempool'): True, (668, 'mined'): False}, got)

    async def test_what_a_penalty_pays_to_us(self):
        """our revoked commitment is published. the node takes our to_local, and pays to our script with the same tx"""
        got = {}
        for i, sat in enumerate((667, 668)):
            a, b = self.pair(0x27 + i)
            self.alice._channels.clear()
            self.alice._add_channel(a)
            self.pay(a, b, 0x61)
            ctx, ctn = self.ctx_of(a), a.get_latest_ctn(LOCAL)
            self.pay(a, b, 0x62)
            script = bitcoin.script_to_p2wsh(to_local_script(a, ctn))
            penalty = PartialTransaction.from_io([self.info(b, ctx, 'to_local_for_revoked_ctx').txin], [
                PartialTxOutput.from_address_and_value(script, sat),
                PartialTxOutput.from_address_and_value(self.bob.wallet.get_receiving_address(), 1_000_000),
            ], version=2, BIP69_sort=False)
            x = penalty.inputs()[0]
            x.witness = x.make_witness(penalty.sign_txin(0, x.privkey))
            penalty = Transaction(penalty.serialize())
            copy = self.as_known('copy', a, a, ctx)
            self.mined(ctx)
            self.mined(penalty)
            before = copy.can_be_deleted()
            (gift,) = copy.maybe_sweep_htlcs(ctx, penalty).values()
            self.mined(self.spend(gift.txin))
            got[sat] = before, copy.can_be_deleted()
        self.assertEqual({667: (True, True), 668: (False, True)}, got)

    async def test_a_payment_that_nobody_takes_does_not_hide_the_second_stage_of_another(self):
        got = {}
        for i, taken in enumerate((100_000, 150_000)):
            a, b = self.pair(0x29 + i)
            self.alice._channels.clear()
            self.alice._add_channel(a)
            for preimage, sat in ((SENT_1, 100_000), (SENT_2, 150_000)):
                self.offer(a, b, preimage=preimage, sat=sat)
            force_state_transition(a, b)
            ctx = self.ctx_of(a)
            (info,) = [x for x in a.get_ctx_sweep_info(ctx)[1].values() if x.name == 'offered-htlc' and x.txin.value_sats() == taken]
            first, to_local = self.first_stage([info]), self.info(a, ctx, 'our_ctx_to_local').txin
            sweep = self.spend(self.second(a, ctx, first)[0])
            copy = self.as_known('copy', a, a, ctx)
            for tx in (ctx, self.spend(to_local), first):
                self.mined(tx)
            before = copy.can_be_deleted()
            self.mined(sweep)
            got[taken] = before, copy.can_be_deleted()
        self.assertEqual({100_000: (False, True), 150_000: (False, True)}, got)

    async def test_a_tx_that_took_two_payments_does_not_hide_the_one_that_took_another(self):
        """one of the two is swept: the other one still counts, wherever its outputs are in the commitment"""
        got = {}
        for i, sats in enumerate(((100_000, 110_000, 150_000), (150_000, 160_000, 100_000))):
            a, b = self.pair(0x2b + i)
            self.alice._channels.clear()
            self.alice._add_channel(a)
            for preimage, sat in zip((SENT_1, SENT_2, b'\x43' * 32), sats):
                self.offer(a, b, preimage=preimage, sat=sat)
            force_state_transition(a, b)
            ctx = self.ctx_of(a)
            infos = {x.txin.value_sats(): x for x in a.get_ctx_sweep_info(ctx)[1].values() if x.name == 'offered-htlc'}
            both, other = self.first_stage([infos[sat] for sat in sats[:2]]), self.first_stage([infos[sats[2]]])
            to_local = self.info(a, ctx, 'our_ctx_to_local').txin
            sweeps = {tx.txid(): [self.spend(txin) for txin in self.second(a, ctx, tx)] for tx in (both, other)}
            self.assertEqual([2, 1], [len(txs) for txs in sweeps.values()])
            copy = self.as_known('copy', a, a, ctx)
            for tx in (ctx, self.spend(to_local), both, other):
                self.mined(tx)
            answers = [copy.can_be_deleted()]
            for tx in (both, other):
                for sweep in sweeps[tx.txid()]:
                    self.mined(sweep)
                    answers.append(copy.can_be_deleted())
            got[sats] = answers
        self.assertEqual(dict.fromkeys(got, [False, False, False, True]), got)
        self.assertEqual(2, len(got))

    async def test_the_pass_without_the_funding_tx(self):
        """the server has not sent it yet: our part is handed over all the same"""
        for i, theirs in enumerate((False, True)):
            with self.subTest(theirs=theirs):
                copy, ctx = self.balance(0x25 + i, 'copy', 50_000, theirs=theirs)
                copy.get_funding_tx = lambda: None
                self.mined(ctx)
                self.assertEqual([CLOSED], await self.after(copy, ctx, 0))
                self.assertEqual([50_000], [i.txin.value_sats() for i in self.batched(ctx).values() if not i.is_anchor()])


class TestTheLog(_Dust):

    @staticmethod
    def lines():
        return _Infos()

    async def test_once_per_channel(self):
        """in all the passes until it ends, and after a restart"""
        _old, b, a = self.left_with(0x11, 600)
        ctx = self.ctx_of(b)
        chan = self.in_the_wallet(a)
        self.mined(ctx)
        with self.lines() as lines:
            states = await self.after(chan, ctx, 0, 19, 1, 1)
            chan = self.restarted(chan)
            states += await self.after(chan, ctx, 0)
        self.assertEqual([CLOSED, CLOSED, REDEEMED, REDEEMED, REDEEMED], states)
        self.assertEqual([
            f"not waiting any longer for what is left on the chain: their_ctx_to_remote {to_remote_of(chan, ctx)}: 600 sat, "
            f"its sweep costs 111 sat or more"], lines)

    async def test_nothing_is_left(self):
        chan, ctx = self.balance(0x12, 'known', 50_000, theirs=True)
        self.mined(ctx)
        self.mined(self.spend(self.info(chan, ctx, 'their_ctx_to_remote').txin))
        with self.lines() as lines:
            self.assertEqual([CLOSED, REDEEMED], await self.after(chan, ctx, 0, 20))
        self.assertEqual([], lines)

    async def test_a_payment_that_nobody_took_and_many_gifts(self):
        a, _b, old = self.payment(0x13, 100_000, sent=True)
        ctx = self.ctx_of(a)
        tx, to_local = self.gifts(a, ctx, *range(400, 412)), self.info(a, ctx, 'our_ctx_to_local').txin
        chan = self.as_known('older file', old, a, ctx)
        for x in (ctx, self.spend(to_local), tx):
            self.mined(x)
        with self.lines() as lines:
            self.assertEqual([CLOSED, REDEEMED], await self.after(chan, ctx, 4061, 1))
        shown = [f"second-stage-htlc:{i} {tx.txid()}:{i}: {400 + i} sat, its sweep costs 121 sat or more" for i in range(10)]
        self.assertEqual(1, len(lines))
        head, *got = lines[0].split('; ')
        prefix = 'not waiting any longer for what is left on the chain: '
        self.assertTrue(head.startswith(prefix))
        self.assertEqual((shown, [f"3 more, {100_000 + 410 + 411} sat"]), ([head[len(prefix):], *got[:-1]], got[-1:]))


class _Infos(logging.Handler):
    """what channels log about what is left, at any level"""

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines = []

    def emit(self, record):
        if 'lnchannel' in record.name and 'left on the chain' in record.getMessage():
            self.lines.append(record.getMessage())

    def __enter__(self) -> list[str]:
        self.logger = logging.getLogger('electrum')
        self.level = self.logger.level
        self.logger.addHandler(self)
        self.logger.setLevel(logging.DEBUG)
        return self.lines

    def __exit__(self, *exc):
        self.logger.setLevel(self.level)
        self.logger.removeHandler(self)


class TestWithARealChain(_TwoWallets):
    """nobody calls the watcher: the running wallet sees the chain of a server. bob opens the channel, 600 sat of it are
    alice's, and he closes it"""

    async def opened_by_bob(self):
        alice = self.create_wallet('alice', instance=self.alice_instance, gap_limit=10, gap_limit_for_change=10)
        await self.pay_to_address(self.bob.get_receiving_address(), bitcoin.COIN)
        await self.mine_blocks(1)
        await self.connected(alice)
        peers, alice_id = self.bob.lnworker.lnpeermgr, alice.lnworker.node_keypair.pubkey
        await self.wait_until(lambda: (p := peers.get_peer_by_pubkey(alice_id)) is not None and p.is_initialized())
        bob_chan, _tx = await self.bob.lnworker.open_channel_with_peer(
            peers.get_peer_by_pubkey(alice_id), self.FUNDING_SAT, push_sat=600, password=None)
        await self.mine_blocks(bob_chan.funding_txn_minimum_depth() + 1)
        chan = alice.lnworker.get_channel_by_id(bob_chan.channel_id)
        await self.wait_until(lambda: chan.is_open() and bob_chan.is_open() and 1 == len({
            f(side) for c in (chan, bob_chan) for side in (LOCAL, REMOTE) for f in (c.get_latest_ctn, c.get_oldest_unrevoked_ctn)}))
        return alice, chan

    async def test_the_channel_and_then_the_wallet_can_be_deleted(self):
        from electrum.gui.qml.qedaemon import QEDaemon  # the app deletes a wallet there
        alice, chan = await self.opened_by_bob()
        answers = []
        app = types.SimpleNamespace(walletDeleteError=types.SimpleNamespace(emit=lambda code, _text: answers.append(code)),
                                    delete_wallet=lambda _wallet: answers.append('deleted'))
        ctx = await self.ctx_of_bob(chan)
        states = []
        for blocks, state in ((19, CLOSED), (1, REDEEMED)):
            await self.mine_blocks(blocks)
            states.append((await self.state_of(chan, state), chan.can_be_deleted()))
            QEDaemon.checkThenDeleteWallet(app, types.SimpleNamespace(wallet=alice), True, True)
        self.assertEqual([(CLOSED, False), (REDEEMED, True)], states)
        self.assertEqual(['unclosed_channels', 'deleted'], answers)
        self.assertIsNone(self.spender_of(TxOutpoint.from_str(to_remote_of(chan, ctx))))
        alice.lnworker.remove_channel(chan.channel_id)
        self.assertEqual(({}, {}), (alice.lnworker.channels, dict(alice.db.get_dict('channels'))))

    async def test_a_copy_removes_itself(self):
        alice, chan = await self.opened_by_bob()
        exported, content = alice.lnworker.export_channel_backup(chan.channel_id), json.loads(alice.db.dump())
        content['channels'] = {}
        await self.closed_app(alice)
        alice = self.started_from(json.dumps(content))
        alice.lnworker.import_channel_backup(exported)
        copy = alice.lnworker.channel_backups[chan.channel_id]
        await self.ctx_of_bob(chan)
        got = []
        for blocks, state in ((19, CLOSED), (1, REDEEMED)):
            await self.mine_blocks(blocks)
            got.append((await self.state_of(copy, state), chan.channel_id in alice.lnworker.channel_backups))
        self.assertEqual([(CLOSED, True), (REDEEMED, False)], got)
