"""The wallet was opened from an older file, and the channel was closed by our own commitment of a newer state, which
another copy of this wallet has published with payments in flight."""
import hashlib
from unittest import mock

import electrum_ecc as ecc

from electrum import bitcoin
from electrum.crypto import hash_160, sha256
from electrum.lnchannel import Channel, ChannelBackup
from electrum.lnsweep import SweepInfo
from electrum.lnutil import LOCAL, REMOTE
from electrum.transaction import PartialTransaction, PartialTxInput, PartialTxOutput, Transaction, tx_from_any

from .lnhelpers import create_test_channels
from .test_lnchannel import force_state_transition
from .test_to_remote_without_pcp import (
    _Closed, PREIMAGE, OPEN, CLOSED, REDEEMED, DEEP, TestTheKnownPathsAreAsBefore as _KnownPaths)


SENT_1, SENT_2 = b'\x41' * 32, b'\x42' * 32  # preimages of the payments alice sends
HELD = b'\x53' * 32  # of a payment alice receives: known to her, not public
LAST_WATCHED = 4061  # blocks after the ctx: 28 days (28 * 144) and 30 blocks, minus one


# --- the script of our to_local, and of what our second-stage txs pay to, made without lnutil (BOLT-03, "Key Derivation")

def _point(b: bytes) -> ecc.ECPubkey:
    return ecc.ECPubkey(b)


def _scalar(b: bytes) -> int:
    return int.from_bytes(hashlib.sha256(b).digest(), 'big')


def our_delayed_pubkey(chan: Channel, ctn: int) -> bytes:
    pcp, base = chan.keys.per_commitment_point(ctn), chan.config[LOCAL].delayed_basepoint.pubkey
    return (_point(base) + ecc.GENERATOR * _scalar(pcp + base)).get_public_key_bytes(compressed=True)


def to_local_script(chan: Channel, ctn: int, delay: int = 4) -> bytes:
    """OP_IF <revocationpubkey> OP_ELSE <to_self_delay: bob asks for 4, or for 5 if he opened> OP_CSV OP_DROP <local_delayedpubkey> OP_ENDIF
    OP_CHECKSIG"""
    pcp, base = chan.keys.per_commitment_point(ctn), chan.config[REMOTE].revocation_basepoint.pubkey
    revocation = (_point(base) * _scalar(base + pcp) + _point(pcp) * _scalar(pcp + base)).get_public_key_bytes(compressed=True)
    return b'\x63\x21' + revocation + b'\x67' + bytes([0x50 + delay]) + b'\xb2\x75\x21' + our_delayed_pubkey(chan, ctn) + b'\x68\xac'


class _Newer(_Closed):

    def two(self, seed: int) -> tuple[Channel, Channel, Channel, Channel]:
        """(alice's channel in the copy that goes on, bob's, alice's in the older file, bob's as of that file)"""
        a, b = self.pair(seed)
        old, old_b = self.pair(seed)
        self.alice._channels.clear()
        self.alice._add_channel(old)
        return a, b, old, old_b

    def in_flight(self, seed: int, *, sent: bool, received: bool):
        """the older file knows the payments, but not yet a commitment of ours that has them"""
        a, b, old, old_b = self.two(seed)
        for x, y in ((a, b), (old, old_b)):
            if sent:
                self.offer(x, y, preimage=SENT_1, sat=100_000)
                y.receive_new_commitment(*x.sign_next_commitment())
                x.receive_revocation(y.revoke_current_commitment())
            if received:
                self.offer(y, x, preimage=PREIMAGE, sat=200_000)
        force_state_transition(b, a)
        self.assertEqual((0, 1), (old.get_latest_ctn(LOCAL), a.get_latest_ctn(LOCAL)))
        return old, self.ctx_of(a), a, b

    def not_known(self, seed: int):
        """the older file is from before the payments"""
        a, b, old, _old_b = self.two(seed)
        self.with_htlcs(a, b)
        self.assertEqual((0, 2), (old.get_latest_ctn(LOCAL), a.get_latest_ctn(LOCAL)))
        return old, self.ctx_of(a), a, b

    def with_little(self, seed: int) -> tuple[Channel, Channel]:
        """(alice's channel, the one in the older file): bob opened it, and all she had is in a payment"""
        kw = dict(alice_lnwallet=self.bob, bob_lnwallet=self.alice, random_seed=bytes([seed]) * 32,
                  local_msat=1_000_000_000, remote_msat=100_000_000)
        b, a = create_test_channels(**kw)
        _, old = create_test_channels(**kw)
        self.alice._channels.clear()
        self.alice._add_channel(old)
        self.offer(a, b, preimage=SENT_1, sat=99_950)
        force_state_transition(a, b)
        self.assertEqual((0, 1), (old.get_latest_ctn(LOCAL), a.get_latest_ctn(LOCAL)))
        return a, old

    def info(self, chan: Channel, ctx, name: str) -> SweepInfo:
        (info,) = [i for i in chan.get_ctx_sweep_info(ctx)[1].values() if i.name.startswith(name)]
        return info

    def first_stage(self, infos: list[SweepInfo]) -> Transaction:
        """the tx of the copy that has the signatures"""
        tx = PartialTransaction.from_io(
            [i.txin for i in infos], [i.txout for i in infos],
            locktime=max(i.our_cltv_abs for i in infos), version=2, BIP69_sort=False)
        self.alice.wallet.sign_transaction(tx, password=None, ignore_warnings=True)
        return tx_from_any(tx.serialize())

    def first_stages(self, a: Channel, ctx) -> list[Transaction]:
        return [self.first_stage([self.info(a, ctx, name)]) for name in ('offered-htlc', 'received-htlc')]

    def batched(self, tx) -> dict:
        """what the batcher has of the outputs of tx: output index -> SweepInfo"""
        batches = self.alice.wallet.txbatcher.tx_batches.values()
        return {info.txin.prevout.out_idx: info for batch in batches for info in batch.batch_inputs.values()
                if info.txin.prevout.txid.hex() == tx.txid()}

    async def handed_over(self, chan: Channel, ctx):
        """what one pass of lnwatcher gives to the batcher: names; or the exception that ended the pass"""
        self.mined(ctx)
        try:
            await self.watch(chan, ctx)
        except Exception as e:
            return repr(e)
        return sorted(info.name for info in self.batched(ctx).values())

    def assert_ours(self, a: Channel, ctn: int, info: SweepInfo, sat: int, delay: int = 4) -> None:
        """an input that waits for our delay, with the script and the key of our commitment `ctn`"""
        script = to_local_script(a, ctn, delay)
        self.assertEqual(
            (sat, delay, script, our_delayed_pubkey(a, ctn), False, None),
            (info.txin.value_sats(), info.txin.nsequence, info.txin.witness_script,
             ecc.ECPrivkey(info.txin.privkey).get_public_key_bytes(compressed=True), info.can_be_contested, info.txout))
        self.assertEqual(  # <sig> <empty: not the revocation> <script>
            b'\x03\x01\x07\x00' + bytes([len(script)]) + script,
            info.txin.make_witness(b'\x07'))


class TestFirstStage(_Newer):

    OURS = ['local_anchor', 'our_ctx_to_local']
    WATCHED = ['our_ctx_htlc_2_no_remote_sig', 'our_ctx_htlc_3_no_remote_sig']  # after the anchors: the outputs are sorted by value

    # 5 BTC, minus the payment sent, the fee of the ctx (1124 weight units and 172 per payment, at 6000 sat/kw) and both anchors
    TO_LOCAL = {
        'sent': 500_000_000 - 100_000 - 7_776 - 660,
        'received': 500_000_000 - 7_776 - 660,
        'both': 500_000_000 - 100_000 - 8_808 - 660,
    }

    async def test_the_pass_does_not_fall(self):
        got, inputs = {}, []
        for seed, (name, kw) in enumerate({
            'sent': dict(sent=True, received=False),
            'received': dict(sent=False, received=True),
            'both': dict(sent=True, received=True),
        }.items(), start=0x11):
            old, ctx, a, _b = self.in_flight(seed, **kw)
            got[name] = await self.handed_over(old, ctx)
            inputs.append((a, ctx, self.TO_LOCAL[name]))
        self.assertEqual({name: self.OURS for name in ('sent', 'received', 'both')}, got)
        for a, ctx, sat in inputs:
            (to_local,) = [i for i in self.batched(ctx).values() if i.name == 'our_ctx_to_local']
            self.assert_ours(a, 1, to_local, sat)

    async def test_the_number_of_signatures_matches(self):
        """the file has two signatures, and the newer commitment the same two payments: they are of another commitment"""
        a, b, old, old_b = self.two(0x14)
        self.with_htlcs(a, b)
        self.with_htlcs(old, old_b)
        self.pay(a, b, 0x61)
        self.assertEqual((2, 4), (old.get_latest_ctn(LOCAL), a.get_latest_ctn(LOCAL)))
        self.assertEqual(2 * 64, len(old.config[LOCAL].current_htlc_signatures))
        self.assertEqual(self.OURS, await self.handed_over(old, self.ctx_of(a)))

    async def test_two_commitments_of_one_number(self):
        """each copy got another commitment 1 from the remote"""
        a, b, old, old_b = self.two(0x15)
        for x, y in ((a, b), (old, old_b)):
            self.offer(y, x, preimage=HELD, sat=200_000)
        self.offer(b, a, preimage=b'\x45' * 32, sat=300_000)
        force_state_transition(b, a)
        force_state_transition(old_b, old)
        ctx, ctx_of_the_file = self.ctx_of(a), self.ctx_of(old)
        self.assertEqual((1, 1), (old.get_latest_ctn(LOCAL), a.get_latest_ctn(LOCAL)))
        self.assertNotEqual(ctx.txid(), ctx_of_the_file.txid())
        self.assertEqual((self.OURS, False), await self.passed_with_held_preimage(old, ctx))
        # control: the commitment that the signatures are of
        self.assertEqual((self.OURS + ['received-htlc'], True), self.offered_with_held_preimage(old, ctx_of_the_file))

    async def passed_with_held_preimage(self, chan: Channel, ctx):
        """(what is handed over, whether the preimage is public after it). All parts of the payment are there"""
        if self.alice.get_preimage(sha256(HELD)) is None:
            self.alice.save_preimage(sha256(HELD), HELD)
        self.assertFalse(self.alice.is_preimage_public(sha256(HELD)))
        with mock.patch.object(self.alice, 'is_complete_mpp', return_value=True):
            names = await self.handed_over(chan, ctx)
        return names, self.alice.is_preimage_public(sha256(HELD))

    def offered_with_held_preimage(self, chan: Channel, ctx):
        """the same without a pass: ctx cannot be mined, as another one is"""
        with mock.patch.object(self.alice, 'is_complete_mpp', return_value=True):
            names = sorted(self.names(chan.get_ctx_sweep_info(ctx)[1]))
        return names, self.alice.is_preimage_public(sha256(HELD))

    async def test_the_preimage_stays_private(self):
        a, b, old, old_b = self.two(0x16)
        for x, y in ((a, b), (old, old_b)):
            self.offer(y, x, preimage=HELD, sat=200_000)
            force_state_transition(y, x)
        known = self.ctx_of(old)
        self.pay(a, b, 0x61)
        ctx = self.ctx_of(a)
        self.mined(ctx)
        self.alice.save_preimage(sha256(HELD), HELD)
        with mock.patch.object(self.alice, 'is_complete_mpp', return_value=True):
            taken = self.first_stage([self.info(a, ctx, 'received-htlc')])  # by the other copy, which has its own wallet file
        del self.alice._preimages[sha256(HELD).hex()]
        self.assertEqual((self.OURS, False), await self.passed_with_held_preimage(old, ctx))
        self.assertEqual({'second-stage-htlc:0'}, self.names(old.maybe_sweep_htlcs(ctx, taken)))
        self.assertFalse(self.alice.is_preimage_public(sha256(HELD)))
        self.assertEqual((self.OURS + ['received-htlc'], True), self.offered_with_held_preimage(old, known))  # control

    async def test_the_commitment_before_the_one_that_is_signed(self):
        """the file was written between their commitment_signed and our revoke_and_ack: it knows two commitments of ours"""
        old, old_b = self.pair(0x17)
        self.alice._add_channel(old)
        self.with_htlcs(old, old_b)
        ctx = self.ctx_of(old)
        self.offer(old_b, old, preimage=PREIMAGE, sat=300_000)
        old.receive_new_commitment(*old_b.sign_next_commitment())
        self.assertEqual((2, 3), (old.get_oldest_unrevoked_ctn(LOCAL), old.get_latest_ctn(LOCAL)))
        self.assertEqual(self.OURS, await self.handed_over(old, ctx))

    async def test_the_latest_commitment_which_is_not_revoked_yet(self):
        """the same file, and one copy: the commitment before is not revoked, and the signatures are of the latest"""
        chan, bob = self.pair(0x19)
        self.alice._add_channel(chan)
        self.with_htlcs(chan, bob)
        self.offer(bob, chan, preimage=PREIMAGE, sat=300_000)
        chan.receive_new_commitment(*bob.sign_next_commitment())
        self.assertEqual((2, 3), (chan.get_oldest_unrevoked_ctn(LOCAL), chan.get_latest_ctn(LOCAL)))
        self.assertEqual(sorted(self.OURS + ['offered-htlc', 'received-htlc', 'received-htlc']),
                         sorted(await self.handed_over(chan, self.ctx_of(chan))))

    async def test_an_imported_backup(self):
        old, ctx, a, _b = self.in_flight(0x18, sent=True, received=True)
        backup = ChannelBackup(self.alice.create_channel_backup(old.channel_id), lnworker=self.alice)
        backup.get_funding_tx = lambda: ctx  # only has to be there
        is_local, infos = backup.get_ctx_sweep_info(ctx)
        self.assertEqual((True, sorted(self.OURS + self.WATCHED)), (is_local, sorted(self.names(infos))))
        self.assertEqual({'second-stage-htlc:0'}, self.names(backup.maybe_sweep_htlcs(ctx, self.first_stages(a, ctx)[0])))


class TestFirstStageNoAnchors(TestFirstStage):
    TEST_ANCHOR_CHANNELS = False
    OURS = ['our_ctx_to_local']
    WATCHED = ['our_ctx_htlc_0_no_remote_sig', 'our_ctx_htlc_1_no_remote_sig']
    # the fee is for 724 weight units and 172 per payment
    TO_LOCAL = {
        'sent': 500_000_000 - 100_000 - 5_376,
        'received': 500_000_000 - 5_376,
        'both': 500_000_000 - 100_000 - 6_408,
    }

    async def handed_over(self, chan, ctx):
        """the first stage goes past the batches"""
        legacy = self.alice.wallet.txbatcher._legacy_htlcs
        legacy.clear()
        got = await super().handed_over(chan, ctx)
        return got + sorted(i.name for i in legacy.values()) if isinstance(got, list) else got


class TestSecondStage(_Newer):

    OF_100_000, OF_150_000, OF_200_000 = 100_000, 150_000, 200_000  # with anchors its fee is paid by another input

    async def _taken_apart(self, scene) -> None:
        old, ctx, a, _b = scene
        ctn = a.get_latest_ctn(LOCAL)
        txs = self.first_stages(a, ctx)
        self.mined(ctx)
        self.mine_blocks(3)
        for tx in txs:
            self.mined(tx)
        await self.watch(old, ctx)
        for tx, sat in zip(txs, (self.OF_100_000, self.OF_200_000)):
            batched = self.batched(tx)
            self.assertEqual({0: 'second-stage-htlc:0'}, {idx: info.name for idx, info in batched.items()})
            self.assert_ours(a, ctn, batched[0], sat)

    async def test_of_payments_the_file_knows(self):
        await self._taken_apart(self.in_flight(0x21, sent=True, received=True))

    async def test_of_payments_the_file_does_not_know(self):
        await self._taken_apart(self.not_known(0x22))

    async def test_two_payments_in_one_tx(self):
        a, b, old, _old_b = self.two(0x23)
        self.offer(a, b, preimage=SENT_1, sat=100_000)
        self.offer(a, b, preimage=SENT_2, sat=150_000)
        force_state_transition(a, b)
        ctx = self.ctx_of(a)
        infos = sorted((i for i in a.get_ctx_sweep_info(ctx)[1].values() if i.name == 'offered-htlc'),
                       key=lambda i: i.txin.value_sats())
        self.assertEqual([100_000, 150_000], [i.txin.value_sats() for i in infos])
        tx = self.first_stage(infos)
        self.mined(ctx)
        self.mined(tx)
        await self.watch(old, ctx)
        batched = self.batched(tx)
        self.assertEqual({0, 1}, set(batched))
        self.assert_ours(a, 1, batched[0], self.OF_100_000)
        self.assert_ours(a, 1, batched[1], self.OF_150_000)

    async def test_all_we_had_is_in_a_payment(self):
        """the newer commitment has no to_local of ours"""
        a, old = self.with_little(0x24)
        ctx = self.ctx_of(a)
        self.assertNotIn(b'\x00\x20' + sha256(to_local_script(a, 1, 5)), [o.scriptpubkey for o in ctx.outputs()])
        tx = self.first_stage([self.info(a, ctx, 'offered-htlc')])
        self.mined(ctx)
        self.mined(tx)
        with mock.patch.object(self.adb, 'subscribe_to_outputs') as subscribe:
            await self.watch(old, ctx)
        batched = self.batched(tx)
        self.assertEqual({0}, set(batched))
        self.assert_ours(a, 1, batched[0], 99_950, delay=5)
        self.assertEqual([mock.call(tx.txid())], subscribe.call_args_list)  # else nobody would tell us when it is swept


class TestSecondStageNoAnchors(TestSecondStage):
    TEST_ANCHOR_CHANNELS = False
    # HTLC-timeout: 663 weight units at 6000 sat/kw; HTLC-success: 703
    OF_100_000, OF_150_000, OF_200_000 = 100_000 - 3_978, 150_000 - 3_978, 200_000 - 4_218

    # without anchors the signature of the remote is for a tx with one input
    test_two_payments_in_one_tx = None
    test_all_we_had_is_in_a_payment = None  # see TestNotForOtherClosesNoAnchors


# recorded on 01a14d68b, before our commitments without signatures were told apart: see _KnownPaths.shown
KNOWN_SECOND_STAGE = [
    [('second-stage-htlc:0', 0, 100000, 4, 0, None, 'b71c40650d4a3c28')],
    [('second-stage-htlc:0', 0, 200000, 4, 0, None, 'bcbc02f4d301a734')],
]
KNOWN_SECOND_STAGE_NO_ANCHORS = [
    [('second-stage-htlc:0', 0, 96022, 4, 0, None, 'f5607eddf930eb69')],
    [('second-stage-htlc:0', 0, 195782, 4, 0, None, 'f85960329573e46a')],
]


class TestTheKnownSecondStageIsAsBefore(_Newer):

    EXPECTED = KNOWN_SECOND_STAGE

    async def test_the_inputs(self):
        a, b = self.pair(0x31)
        self.alice._add_channel(a)
        self.with_htlcs(a, b)
        ctx = self.ctx_of(a)
        self.maxDiff = None
        self.assertEqual(self.EXPECTED, [_KnownPaths.shown(tx, a.maybe_sweep_htlcs(ctx, tx)) for tx in self.first_stages(a, ctx)])

    async def test_after_a_restart(self):
        """the commitment that the signatures are of is made again from the wallet file"""
        a, b = self.pair(0x31)
        self.with_htlcs(a, b)
        ctx = self.ctx_of(a)
        firsts = self.first_stages(a, ctx)
        before = _KnownPaths.shown(ctx, a.get_ctx_sweep_info(ctx)[1])
        self.assertEqual(1, sum('offered-htlc' in str(x) for x in before))
        self.assertEqual(1, sum('received-htlc' in str(x) for x in before))
        chan = self.restarted(self.in_the_wallet(a))
        self.maxDiff = None
        self.assertEqual(before, _KnownPaths.shown(ctx, chan.get_ctx_sweep_info(ctx)[1]))
        self.assertEqual(self.EXPECTED, [_KnownPaths.shown(tx, chan.maybe_sweep_htlcs(ctx, tx)) for tx in firsts])


class TestTheKnownSecondStageIsAsBeforeNoAnchors(TestTheKnownSecondStageIsAsBefore):
    TEST_ANCHOR_CHANNELS = False
    EXPECTED = KNOWN_SECOND_STAGE_NO_ANCHORS


class TestTheEnd(_Newer):

    async def test_from_the_close_to_redeemed(self):
        old, ctx, a, _b = self.not_known(0x41)
        firsts = self.first_stages(a, ctx)
        to_local = self.info(a, ctx, 'our_ctx_to_local').txin.prevout.to_str()
        states, swept = [], []
        with self.up_to_date():
            self.in_mempool(ctx)
            states.append(await self.watch(old, ctx))
            self.mined(ctx)
            states.append(await self.watch(old, ctx))
            self.mine_blocks(4)
            sweep = await self.broadcast_sweep()
            swept.append({txin.prevout.to_str() for txin in sweep.inputs()})
            self.mined(sweep)
            for tx in firsts:
                self.mined(tx)
            self.mine_blocks(DEEP)  # all of these are deep, and the second stage is not swept
            states.append(await self.watch(old, ctx))
            sweep = await self.broadcast_sweep()
            swept.append({txin.prevout.to_str() for txin in sweep.inputs()})
            self.assertEqual({True}, {self.alice.wallet.is_mine(o.address) for o in sweep.outputs()})
            self.mined(sweep)
            states.append(await self.watch(old, ctx))
            self.mine_blocks(DEEP)
            states.append(await self.watch(old, ctx))
        self.assertEqual([{to_local}, {f'{tx.txid()}:0' for tx in firsts}], swept)
        self.assertEqual([OPEN, CLOSED, CLOSED, CLOSED, REDEEMED], states)

    def closed_long_ago(self, scene, blocks: int):
        """to_local is back in the wallet, and nobody has taken the payments"""
        old, ctx, a, _b = scene
        self.mined(ctx)
        self.mined(self.spend(self.info(a, ctx, 'our_ctx_to_local').txin))
        self.mine_blocks(blocks)
        return old, ctx, a

    async def test_nobody_takes_the_payments(self):
        old, ctx, _a = self.closed_long_ago(self.in_flight(0x42, sent=True, received=True), LAST_WATCHED)
        with self.up_to_date():
            states = [await self.watch(old, ctx)]
            self.mine_blocks(1)
            states.append(await self.watch(old, ctx))
        self.assertEqual([CLOSED, REDEEMED], states)

    async def test_the_history_is_not_here_yet(self):
        """the file is opened long after the close"""
        old, ctx, a = self.closed_long_ago(self.not_known(0x43), LAST_WATCHED + 1000)
        firsts = self.first_stages(a, ctx)
        with self.up_to_date(False):
            self.assertEqual(CLOSED, await self.watch(old, ctx))
        for tx in firsts:
            self.mined(tx)
        with self.up_to_date():
            self.assertEqual(CLOSED, await self.watch(old, ctx))
        self.assertEqual([[0], [0]], [list(self.batched(tx)) for tx in firsts])

    async def test_the_remote_takes_a_payment(self):
        """what it pays with is the preimage of a payment that the file knows"""
        old, ctx, _a, b = self.in_flight(0x44, sent=True, received=False)
        self.bob.save_preimage(sha256(SENT_1), SENT_1, mark_as_public=True)
        taken = self.spend(self.info(b, ctx, 'their_ctx_htlc').txin)
        self.closed_long_ago((old, ctx, _a, b), 5)
        self.assertIsNone(self.alice.get_preimage(sha256(SENT_1)))
        self.mined(taken)
        with self.up_to_date(), mock.patch.object(self.alice, 'htlc_fulfilled') as fulfilled:
            states = [await self.watch(old, ctx)]
            self.mine_blocks(DEEP)
            states.append(await self.watch(old, ctx))
        self.assertEqual(([CLOSED, REDEEMED], SENT_1), (states, self.alice.get_preimage(sha256(SENT_1))))
        self.assertEqual(mock.call(old, sha256(SENT_1), 0), fulfilled.call_args)

    async def test_the_remote_takes_a_payment_slowly(self):
        """all else is deep. until its tx is deep too, another copy of the wallet could still get the payment"""
        old, ctx, a, b = self.in_flight(0x47, sent=True, received=False)
        self.bob.save_preimage(sha256(SENT_1), SENT_1, mark_as_public=True)
        taken = self.spend(self.info(b, ctx, 'their_ctx_htlc').txin)
        self.closed_long_ago((old, ctx, a, b), DEEP)
        states = []
        with self.up_to_date():
            self.in_mempool(taken)
            states.append(await self.watch(old, ctx))
            self.mined(taken)
            states.append(await self.watch(old, ctx))
            self.mine_blocks(DEEP)
            states.append(await self.watch(old, ctx))
        self.assertEqual([CLOSED, CLOSED, REDEEMED], states)

    async def _with_dust(self, old, ctx, second, a) -> None:
        self.set_fees(1000)
        self.closed_long_ago((old, ctx, a, None), 16)
        self.mined(second)
        self.mine_blocks(DEEP)
        with self.up_to_date():
            self.assertEqual({'second-stage-htlc:0'}, self.names(old.maybe_sweep_htlcs(ctx, second)))
            self.assertEqual(REDEEMED, await self.watch(old, ctx))

    async def test_the_remote_pays_dust_to_our_script(self):
        old, ctx, a, b = self.in_flight(0x45, sent=True, received=False)
        self.bob.save_preimage(sha256(SENT_1), SENT_1, mark_as_public=True)
        txin = self.info(b, ctx, 'their_ctx_htlc').txin
        tx = PartialTransaction.from_io([txin], [
            PartialTxOutput.from_address_and_value(bitcoin.script_to_p2wsh(to_local_script(a, 1)), 330),
            PartialTxOutput.from_address_and_value(self.bob.wallet.get_receiving_address(), 99_000),
        ], version=2, BIP69_sort=False)
        x = tx.inputs()[0]
        x.witness = x.make_witness(tx.sign_txin(0, x.privkey))
        await self._with_dust(old, ctx, Transaction(tx.serialize()), a)

    async def test_a_payment_smaller_than_its_sweep(self):
        a, b, old, _old_b = self.two(0x46)
        self.offer(a, b, preimage=SENT_1, sat=600)
        force_state_transition(a, b)
        ctx = self.ctx_of(a)
        await self._with_dust(old, ctx, self.first_stage([self.info(a, ctx, 'offered-htlc')]), a)

    async def test_a_known_commitment_waits_for_dust_as_before(self):
        a, b = self.pair(0x4a)
        self.alice._add_channel(a)
        self.offer(a, b, preimage=SENT_1, sat=600)
        force_state_transition(a, b)
        ctx = self.ctx_of(a)
        second = self.first_stage([self.info(a, ctx, 'offered-htlc')])
        self.set_fees(1000)
        self.closed_long_ago((a, ctx, a, b), 16)
        self.mined(second)
        self.mine_blocks(DEEP)
        with self.up_to_date():
            self.assertEqual(CLOSED, await self.watch(a, ctx))

    def dust_from_our_anchor(self, a: Channel, ctx) -> Transaction:
        """anyone can spend our anchor after 16 blocks: <empty> <script>"""
        anchor = self.info(a, ctx, 'local_anchor').txin
        script = anchor.witness_script
        txin = PartialTxInput(prevout=anchor.prevout, nsequence=16, script_sig=b'', witness=b'\x02\x00' + bytes([len(script)]) + script)
        txin._trusted_value_sats = 330
        tx = PartialTransaction.from_io([txin], [
            PartialTxOutput.from_address_and_value(bitcoin.script_to_p2wsh(to_local_script(a, a.get_latest_ctn(LOCAL))), 330),
        ], version=2, BIP69_sort=False)
        return Transaction(tx.serialize())

    async def test_the_remote_pays_dust_with_our_anchor(self):
        a, b, old, _old_b = self.two(0x48)
        self.pay(a, b, 0x61)
        ctx = self.ctx_of(a)
        await self._with_dust(old, ctx, self.dust_from_our_anchor(a, ctx), a)

    async def test_the_remote_pays_dust_with_our_anchor_and_nobody_takes_the_payments(self):
        old, ctx, a, _b = self.not_known(0x49)
        self.set_fees(1000)
        self.closed_long_ago((old, ctx, a, None), 16)
        self.mined(self.dust_from_our_anchor(a, ctx))
        self.mine_blocks(LAST_WATCHED)
        with self.up_to_date():
            self.assertEqual(REDEEMED, await self.watch(old, ctx))


class TestNotForOtherCloses(_Newer):

    async def test_a_collaborative_close(self):
        a, b = self.pair(0x51)
        self.alice._add_channel(a)
        self.pay(a, b, 0x61)
        payment_pubkey = a.config[REMOTE].payment_basepoint.pubkey
        if self.TEST_ANCHOR_CHANNELS:
            script = b'\x00\x20' + sha256(b'\x21' + payment_pubkey + b'\xad\x51\xb2')
        else:
            script = b'\x00\x14' + hash_160(payment_pubkey)
        self.assertIn(script, [o.scriptpubkey for o in self.ctx_of(a).outputs()])
        tx = self.coop_close(a, b, script)
        self.mined(tx)
        with self.up_to_date():
            states = [await self.watch(a, tx)]
            self.mine_blocks(DEEP)
            states.append(await self.watch(a, tx))
        self.assertEqual(([CLOSED, REDEEMED], (False, {}), 0), (states, a.get_ctx_sweep_info(tx), a._who_closed))


class TestNotForOtherClosesNoAnchors(TestNotForOtherCloses):
    TEST_ANCHOR_CHANNELS = False

    async def test_all_we_had_is_in_a_payment(self):
        """our commitment has neither our anchor nor our to_local: the answer is as before"""
        a, old = self.with_little(0x52)
        ctx = self.ctx_of(a)
        self.assertNotIn(b'\x00\x20' + sha256(to_local_script(a, 1, 5)), [o.scriptpubkey for o in ctx.outputs()])
        self.assertEqual((False, {}), old.get_ctx_sweep_info(ctx))
