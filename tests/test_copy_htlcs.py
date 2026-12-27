"""The channel was closed by our own commitment with payments in flight, and another copy of this wallet has published the
second stage of them. This wallet has only an imported copy of the channel, or an older version has already taken the
channel for finished."""
import dataclasses
import json
import types
from unittest import mock

from electrum import bitcoin, lnchannel, lnsweep
from electrum.crypto import sha256
from electrum.lnchannel import Channel, ChannelBackup
from electrum.lnpeer import Peer
from electrum.lnsweep import SweepInfo
from electrum.lnutil import LOCAL, REMOTE, SENT, OnchainChannelBackupStorage
from electrum.lnworker import LNWallet
from electrum.transaction import (
    PartialTransaction, PartialTxInput, PartialTxOutput, Transaction, TxOutpoint)

from . import test_to_remote_without_pcp as _known_paths
from .test_channel_state_restore import _Restore
from .test_lnchannel import force_state_transition
from .test_our_newer_ctx import _Newer, LAST_WATCHED, SENT_1, SENT_2, to_local_script
from .test_to_remote_without_pcp import _TwoWallets, CLOSED, REDEEMED, DEEP, PREIMAGE


class _Copy(_Newer):

    FEE_100_000, FEE_200_000 = 0, 0  # of a second-stage tx: with anchors another input pays it

    def is_there(self, backup: ChannelBackup) -> bool:
        """in the memory and in the wallet file: both, or neither"""
        cid = backup.channel_id
        there = {cid in self.alice.channel_backups, cid.hex() in self.alice.db.get_dict('imported_channel_backups')}
        self.assertEqual(1, len(there))
        return there.pop()

    def closed(self, seed: int, *, payments: bool = True):
        """(alice's channel, bob's, the commitment of alice that closed it)"""
        a, b = self.pair(seed)
        self.alice._add_channel(a)
        if payments:
            self.with_htlcs(a, b)
        else:
            self.pay(a, b, 0x61)
        return a, b, self.ctx_of(a)

    def one_payment(self, seed: int, *sats: int):
        """as `closed`, with payments that alice sends, and one second-stage tx for all of them"""
        a, b = self.pair(seed)
        self.alice._add_channel(a)
        for preimage, sat in zip((SENT_1, SENT_2), sats):
            self.offer(a, b, preimage=preimage, sat=sat)
        force_state_transition(a, b)
        ctx = self.ctx_of(a)
        infos = [i for i in a.get_ctx_sweep_info(ctx)[1].values() if i.name == 'offered-htlc']
        self.assertEqual(len(sats), len(infos))
        return a, ctx, self.first_stage(infos)

    def second(self, chan, ctx, first) -> list[PartialTxInput]:
        """the inputs that sweep a second-stage tx, by the output index"""
        infos = sorted(chan.maybe_sweep_htlcs(ctx, first).values(), key=lambda i: i.txin.prevout.out_idx)
        return [i.txin for i in infos]

    def script_of(self, a: Channel) -> str:
        return bitcoin.script_to_p2wsh(to_local_script(a, a.get_latest_ctn(LOCAL)))

    def taken_by_bob(self, b: Channel, ctx, a: Channel, gift: int) -> Transaction:
        """bob takes the payment that alice has sent, and pays `gift` sat to our script"""
        self.bob.save_preimage(sha256(SENT_1), SENT_1, mark_as_public=True)
        (txin,) = [i.txin for i in b.get_ctx_sweep_info(ctx)[1].values()
                   if i.name.startswith('their_ctx_htlc') and getattr(i, 'txin', None) and i.txin.value_sats() == 100_000]
        tx = PartialTransaction.from_io([txin], [
            PartialTxOutput.from_address_and_value(self.script_of(a), gift),
            PartialTxOutput.from_address_and_value(self.bob.wallet.get_receiving_address(), 90_000),
        ], version=2, BIP69_sort=False)
        x = tx.inputs()[0]
        x.witness = x.make_witness(tx.sign_txin(0, x.privkey))
        return Transaction(tx.serialize())

    def paid_with_our_anchor(self, a: Channel, ctx, gift: int) -> Transaction:
        """anyone can spend our anchor after 16 blocks (<empty> <script>), and add a coin of their own"""
        anchor = self.info(a, ctx, 'local_anchor').txin
        script = anchor.witness_script
        txin = PartialTxInput(
            prevout=anchor.prevout, nsequence=16, script_sig=b'', witness=b'\x02\x00' + bytes([len(script)]) + script)
        txin._trusted_value_sats = 330
        coin = PartialTxInput(prevout=TxOutpoint.from_str(ctx.txid()[::-1] + ':0'), script_sig=b'', witness=b'\x01\x01\x51')
        coin._trusted_value_sats = gift
        tx = PartialTransaction.from_io(
            [txin, coin], [PartialTxOutput.from_address_and_value(self.script_of(a), gift)], version=2, BIP69_sort=False)
        return Transaction(tx.serialize())

    def only_a_copy(self, chan: Channel, ctx) -> ChannelBackup:
        """the channel is exported, and imported into a wallet that does not have it"""
        exported = self.alice.export_channel_backup(chan.channel_id)
        self.alice._channels.clear()
        self.alice.import_channel_backup(exported)
        backup = self.alice.channel_backups[chan.channel_id]
        self.assertTrue(backup.is_imported)
        backup.get_funding_tx = lambda: ctx  # only has to be there
        return backup


# recorded on 90c90534a, before copies looked for a second stage: who closed (is it us), the inputs (see
# TestTheKnownPathsAreAsBefore.shown), the states of the copy, whether it is still there
OTHER_CLOSES = {
    'ours, no payments': (True, [
        ('local_anchor', 0, 330, 4294967293, None, None, '04f8ea9c46c47bad'),
        ('our_ctx_to_local', 2, 499982596, 4, None, None, 'b19f0314d30a2cfa'),
    ], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
    'theirs': (False, [
        ('remote_anchor', 1, 330, 4294967293, None, None, 'e8e2609526ef8f0e'),
        ('their_ctx_to_remote_backup', 5, 499890532, 1, None, None, '317f367112864b4a'),
    ], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
    'theirs, revoked': (False, [
        ('remote_anchor', 1, 330, 4294967293, None, None, '81da7bb534e30427'),
        ('their_ctx_to_remote_backup', 5, 499890532, 1, None, None, 'cf8c04bdde2927cd'),
    ], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
    'collaborative': (False, [], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
    'ours, found by the seed': (False, [], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
    'theirs, found by the seed': (False, [
        ('remote_anchor', 1, 330, 4294967293, None, None, '673a7c9144e15ab0'),
        ('their_ctx_to_remote_backup', 5, 499890532, 1, None, None, '5283304ebacdbcbd'),
    ], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
}
OTHER_CLOSES_NO_ANCHORS = {
    'ours, no payments': (True, [
        ('our_ctx_to_local', 0, 499985656, 4, None, None, 'e65b92a0acbb9739'),
    ], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
    'theirs': (False, [], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
    'theirs, revoked': (False, [], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
    'collaborative': (False, [], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
    'ours, a copy without the key': (False, [], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
    'ours, found by the seed': (False, [], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
    'theirs, found by the seed': (False, [], ['CLOSED', 'CLOSED', 'REDEEMED'], False),
}


class TestOtherClosesAreAsBefore(_Copy):
    """the inputs that a copy sweeps, and its states until it is gone"""

    EXPECTED = OTHER_CLOSES

    def scenes(self):
        """(name, alice's channel, the tx that closed it, what is done to the copy)"""
        def as_it_is(chan, ctx):
            return self.only_a_copy(chan, ctx)
        a, b = self.pair(0x61)
        self.pay(a, b, 0x61)
        yield 'ours, no payments', a, self.ctx_of(a), as_it_is
        a, b = self.pair(0x62)
        self.with_htlcs(a, b)
        yield 'theirs', a, self.ctx_of(b), as_it_is
        a, b = self.pair(0x63)
        self.with_htlcs(a, b)
        revoked = self.ctx_of(b)
        self.pay(a, b, 0x61)
        yield 'theirs, revoked', a, revoked, as_it_is
        a, b = self.pair(0x64)
        self.pay(a, b, 0x61)
        yield 'collaborative', a, self.coop_close(a, b, b'\x00\x20' + b'\x07' * 32), as_it_is
        if not self.TEST_ANCHOR_CHANNELS:  # there were no anchors yet when such copies were made
            a, b = self.pair(0x65)
            self.with_htlcs(a, b)
            yield 'ours, a copy without the key', a, self.ctx_of(a), self.without_the_key
        a, b = self.pair(0x66)
        self.with_htlcs(a, b)
        yield 'ours, found by the seed', a, self.ctx_of(a), self.found_by_the_seed
        a, b = self.pair(0x67)
        self.with_htlcs(a, b)
        yield 'theirs, found by the seed', a, self.ctx_of(b), self.found_by_the_seed

    def without_the_key(self, chan: Channel, ctx) -> ChannelBackup:
        """as the oldest version made them: our payment basepoint is not in it"""
        backup = self.only_a_copy(chan, ctx)
        storage = dataclasses.replace(backup.cb, backup_version=0, local_payment_basepoint=None)
        old = ChannelBackup(storage, lnworker=self.alice)
        old.get_funding_tx = backup.get_funding_tx
        self.alice._channel_backups[old.channel_id] = old
        return old

    def found_by_the_seed(self, chan: Channel, ctx) -> ChannelBackup:
        st = self.alice.create_channel_backup(chan.channel_id)
        self.alice._channels.clear()
        storage = OnchainChannelBackupStorage(
            node_id_prefix=st.node_id[:16], funding_txid=st.funding_txid, funding_index=st.funding_index,
            funding_address=st.funding_address, is_initiator=st.is_initiator)
        backup = ChannelBackup(storage, lnworker=self.alice)
        backup.get_funding_tx = lambda: types.SimpleNamespace(locktime=0)
        self.alice._channel_backups[backup.channel_id] = backup
        self.alice.db.get_dict('onchain_channel_backups')[backup.channel_id.hex()] = storage
        return backup

    async def shown(self, chan: Channel, ctx, make) -> tuple:
        self.alice._add_channel(chan)
        seconds = self.first_stages(chan, ctx) if chan.get_ctx_sweep_info(ctx)[0] and chan.included_htlcs(LOCAL, SENT) else []
        backup = make(chan, ctx)
        # the funding key of the test channels is not made from the seed
        with mock.patch.object(lnsweep, 'derive_multisig_funding_key_if_we_opened', lambda **kw: chan.keys.multisig_key):
            is_local, infos = backup.get_ctx_sweep_info(ctx)
            self.mined(ctx)
            for tx in seconds:
                self.mined(tx)
            with self.up_to_date():
                states = [(await self.watch(backup, ctx)).name]
                for info in infos.values():
                    if isinstance(info, SweepInfo) and not info.is_anchor():
                        self.mined(self.spend(info.txin))
                states.append((await self.watch(backup, ctx)).name)
                self.mine_blocks(DEEP)
                states.append((await self.watch(backup, ctx)).name)
        inputs = _known_paths.TestTheKnownPathsAreAsBefore.shown(ctx, infos)
        return is_local, inputs, states, backup.channel_id in self.alice.channel_backups

    async def test_the_inputs_and_the_states(self):
        self.maxDiff = None
        got = {name: await self.shown(chan, ctx, make) for name, chan, ctx, make in self.scenes()}
        self.assertEqual(self.EXPECTED, got)


class TestOtherClosesAreAsBeforeNoAnchors(TestOtherClosesAreAsBefore):
    TEST_ANCHOR_CHANNELS = False
    EXPECTED = OTHER_CLOSES_NO_ANCHORS


class TestKnownCommitment(_Copy):

    async def test_a_pass_does_not_make_it_again_for_each_payment(self):
        """our batcher claims all payments with one tx: each of its inputs leads to the second stage of all of them"""
        a, ctx, first = self.one_payment(0x69, 100_000, 150_000)
        # the answers of the channel are ready: what is counted is what the watcher asks by itself
        closing, second = a.get_ctx_sweep_info(ctx), a.maybe_sweep_htlcs(ctx, first)
        self.assertEqual(2, len(second))
        self.mined(ctx)
        self.mined(first)
        with self.up_to_date(), \
                mock.patch.object(a, 'get_ctx_sweep_info', return_value=closing), \
                mock.patch.object(a, 'maybe_sweep_htlcs', return_value=second), \
                mock.patch.object(a, 'has_htlc_sigs_for_ctx', wraps=a.has_htlc_sigs_for_ctx) as has_htlc_sigs:
            self.assertEqual(CLOSED, await self.watch(a, ctx))
        self.assertEqual({0, 1}, set(self.batched(first)))
        self.assertEqual(0, has_htlc_sigs.call_count)

    async def test_a_gift_with_our_anchor_keeps_it_as_before(self):
        """more than dust, and not worth its sweep now. all else is swept"""
        got = {}
        for seed, name in ((0x6a, 'no gift'), (0x6b, 'gift')):
            a, _b, ctx = self.closed(seed)
            self.set_fees(5000)
            to_local, firsts = self.info(a, ctx, 'our_ctx_to_local').txin, self.first_stages(a, ctx)
            sweeps = [self.spend(txin) for tx in firsts for txin in self.second(a, ctx, tx)]
            self.assertEqual(2, len(sweeps))
            for tx in (ctx, self.spend(to_local), *firsts, *sweeps):
                self.mined(tx)
            if name == 'gift':
                self.mined(self.paid_with_our_anchor(a, ctx, 1000))
            self.mine_blocks(DEEP)
            with self.up_to_date():
                got[name] = await self.watch(a, ctx)
        self.assertEqual({'no gift': REDEEMED, 'gift': CLOSED}, got)


class TestTheirRevokedCommitment(_Copy):
    """the rule about payments to our script is for our own commitments only"""

    async def test_their_second_stage_keeps_the_channel_until_it_is_punished(self):
        a, b = self.pair(0x68)
        self.alice._add_channel(a)
        self.with_htlcs(a, b)
        ctx = self.ctx_of(b)
        (theirs,) = [i for i in b.get_ctx_sweep_info(ctx)[1].values() if i.name == 'offered-htlc']
        first = PartialTransaction.from_io([theirs.txin], [theirs.txout], locktime=theirs.our_cltv_abs, version=2, BIP69_sort=False)
        self.bob.wallet.sign_transaction(first, password=None, ignore_warnings=True)
        first = Transaction(first.serialize())
        self.pay(a, b, 0x61)
        is_local, infos = a.get_ctx_sweep_info(ctx)
        self.assertFalse(is_local)
        self.assertIn('to_local_for_revoked_ctx', self.names(infos))
        self.mined(ctx)
        self.mined(first)
        spent = {txin.prevout.to_str() for txin in first.inputs()}
        for prevout, info in infos.items():
            if isinstance(info, SweepInfo) and not info.is_anchor() and prevout not in spent:
                self.mined(self.spend(info.txin))
        self.mine_blocks(DEEP)
        (justice,) = a.maybe_sweep_htlcs(ctx, first).values()
        with self.up_to_date():
            states = [await self.watch(a, ctx)]
            self.mined(self.spend(justice.txin))
            self.mine_blocks(DEEP)
            states.append(await self.watch(a, ctx))
        self.assertEqual([CLOSED, REDEEMED], states)


class TestTheirRevokedCommitmentNoAnchors(TestTheirRevokedCommitment):
    TEST_ANCHOR_CHANNELS = False


class TestImportedCopy(_Copy):

    async def test_until_the_second_stage_is_back(self):
        a, _b, ctx = self.closed(0x11)
        firsts = self.first_stages(a, ctx)
        to_local = self.info(a, ctx, 'our_ctx_to_local').txin.prevout.to_str()
        backup = self.only_a_copy(a, ctx)
        steps, swept = [], []

        async def step():
            steps.append((await self.watch(backup, ctx), self.is_there(backup), backup.can_be_deleted()))
        with self.up_to_date():
            self.mined(ctx)
            await step()
            self.mine_blocks(4)
            sweep = await self.broadcast_sweep()
            swept.append({txin.prevout.to_str() for txin in sweep.inputs()})
            self.mined(sweep)
            for tx in firsts:
                self.mined(tx)
            self.mine_blocks(DEEP)  # all of these are deep, and the second stage is not swept
            await step()
            for tx, sat in zip(firsts, (100_000 - self.FEE_100_000, 200_000 - self.FEE_200_000)):
                batched = self.batched(tx)
                self.assertEqual([0], list(batched))
                self.assert_ours(a, a.get_latest_ctn(LOCAL), batched[0], sat)
            sweep = await self.broadcast_sweep()
            swept.append({txin.prevout.to_str() for txin in sweep.inputs()})
            self.assertEqual({True}, {self.alice.wallet.is_mine(o.address) for o in sweep.outputs()})
            self.mined(sweep)
            await step()
            self.mine_blocks(DEEP)
            await step()
        self.assertEqual([{to_local}, {f'{tx.txid()}:0' for tx in firsts}], swept)
        self.assertEqual(
            [(CLOSED, True, False), (CLOSED, True, False), (CLOSED, True, True), (REDEEMED, False, True)], steps)

    async def test_two_payments_in_one_tx(self):
        a, ctx, first = self.one_payment(0x12, 100_000, 150_000)
        backup = self.only_a_copy(a, ctx)
        self.mined(ctx)
        self.mined(first)
        with self.up_to_date():
            await self.watch(backup, ctx)
        batched = self.batched(first)
        self.assertEqual({0, 1}, set(batched))
        self.assertEqual({100_000, 150_000}, {i.txin.value_sats() for i in batched.values()})

    async def _nobody_takes(self, seed: int, blocks: int) -> tuple[ChannelBackup, Transaction]:
        a, _b, ctx = self.closed(seed)
        to_local = self.info(a, ctx, 'our_ctx_to_local').txin
        backup = self.only_a_copy(a, ctx)
        self.mined(ctx)
        self.mined(self.spend(to_local))
        self.mine_blocks(blocks)
        return backup, ctx

    async def test_nobody_takes_the_payments(self):
        backup, ctx = await self._nobody_takes(0x13, LAST_WATCHED)
        with self.up_to_date():
            steps = [(await self.watch(backup, ctx), self.is_there(backup))]
            self.mine_blocks(1)
            steps.append((await self.watch(backup, ctx), self.is_there(backup)))
        self.assertEqual([(CLOSED, True), (REDEEMED, False)], steps)

    async def test_the_history_is_not_here_yet(self):
        """the copy is imported long after the close"""
        backup, ctx = await self._nobody_takes(0x14, LAST_WATCHED + 1000)
        with self.up_to_date(False):
            self.assertEqual((CLOSED, True), (await self.watch(backup, ctx), self.is_there(backup)))

    async def _gift_to(self, chan, ctx, to_local, gift, *, sat_per_kvb: int):
        """all else is over"""
        self.set_fees(sat_per_kvb)
        self.mined(ctx)
        self.mined(self.spend(to_local))
        self.mine_blocks(16)
        self.mined(gift)
        self.mine_blocks(LAST_WATCHED)
        with self.up_to_date():
            return await self.watch(chan, ctx)

    async def test_the_remote_pays_dust_to_our_script(self):
        a, b, ctx = self.closed(0x15)
        to_local = self.info(a, ctx, 'our_ctx_to_local').txin
        gift = self.taken_by_bob(b, ctx, a, 330)
        backup = self.only_a_copy(a, ctx)
        state = await self._gift_to(backup, ctx, to_local, gift, sat_per_kvb=1000)
        self.assertEqual((REDEEMED, False), (state, self.is_there(backup)))

    async def test_someone_pays_to_our_script_with_our_anchor(self):
        """dust, and more than dust, but not worth its sweep now: it will be, once the fees are lower.
        with payments that nobody takes, and without"""
        got = {}
        for seed, (gift, payments) in enumerate(((330, True), (330, False), (1000, True), (1000, False)), start=0x16):
            a, _b, ctx = self.closed(seed, payments=payments)
            to_local = self.info(a, ctx, 'our_ctx_to_local').txin
            tx = self.paid_with_our_anchor(a, ctx, gift)
            backup = self.only_a_copy(a, ctx)
            got[gift, payments] = await self._gift_to(backup, ctx, to_local, tx, sat_per_kvb=5000), self.is_there(backup)
        self.assertEqual({
            (330, True): (REDEEMED, False),
            (330, False): (REDEEMED, False),
            (1000, True): (CLOSED, True),
            (1000, False): (CLOSED, True),
        }, got)

    async def test_the_same_with_an_older_file(self):
        """not a copy: the channel itself, in a wallet file that is older than the close"""
        got = {}
        for seed, payments in ((0x1a, True), (0x1b, False)):
            a, b, old, _old_b = self.two(seed)
            if payments:
                self.with_htlcs(a, b)
            else:
                self.pay(a, b, 0x61)
            ctx = self.ctx_of(a)
            to_local = self.info(a, ctx, 'our_ctx_to_local').txin
            tx = self.paid_with_our_anchor(a, ctx, 1000)
            got[payments] = await self._gift_to(old, ctx, to_local, tx, sat_per_kvb=5000)
        self.assertEqual({True: CLOSED, False: CLOSED}, got)


class TestImportedCopyNoAnchors(TestImportedCopy):
    TEST_ANCHOR_CHANNELS = False
    FEE_100_000, FEE_200_000 = 3_978, 4_218  # HTLC-timeout: 663 weight units at 6000 sat/kw; HTLC-success: 703

    # without anchors the signature of the remote is for a tx with one input, and there is no anchor to spend
    test_two_payments_in_one_tx = None
    test_someone_pays_to_our_script_with_our_anchor = None
    test_the_same_with_an_older_file = None


class TestDeletionOfTheCopy(_Copy):

    async def test_only_when_nothing_of_ours_is_left(self):
        mined, in_mempool, spend = self.mined, self.in_mempool, self.spend
        got = {}

        def scene(name: str, happens, *, sat: int = 100_000) -> None:
            a, ctx, first = self.one_payment(0x21 + len(got), sat)
            to_local = self.info(a, ctx, 'our_ctx_to_local').txin
            backup = self.only_a_copy(a, ctx)
            happens(ctx, to_local, first, lambda: self.second(a, ctx, first)[0])
            got[name] = backup.can_be_deleted()

        def but_the_payment(ctx, to_local):
            mined(ctx)
            mined(spend(to_local))
        fee = self.FEE_100_000
        scene('not closed', lambda c, t, f, s: None)
        scene('closed, in the mempool', lambda c, t, f, s: in_mempool(c))
        scene('closed', lambda c, t, f, s: mined(c))
        scene('to_local swept, in the mempool', lambda c, t, f, s: (mined(c), in_mempool(spend(t))))
        scene('to_local swept, nobody takes the payment', lambda c, t, f, s: but_the_payment(c, t))
        scene('second stage, in the mempool', lambda c, t, f, s: (but_the_payment(c, t), in_mempool(f)))
        scene('second stage', lambda c, t, f, s: (but_the_payment(c, t), mined(f)))
        scene('second stage swept, in the mempool', lambda c, t, f, s: (but_the_payment(c, t), mined(f), in_mempool(spend(s()))))
        scene('second stage swept', lambda c, t, f, s: (but_the_payment(c, t), mined(f), mined(spend(s()))))
        # 121 vbytes at 1 sat/vb leave 546 sat, the dust limit, of 667
        scene('second stage of 667 sat', lambda c, t, f, s: (but_the_payment(c, t), mined(f)), sat=667 + fee)
        scene('second stage of 668 sat', lambda c, t, f, s: (but_the_payment(c, t), mined(f)), sat=668 + fee)
        with mock.patch.object(lnchannel, 'sweep_is_dust_at_floor', side_effect=ZeroDivisionError):
            scene('an error', lambda c, t, f, s: mined(c))
        self.assertEqual({
            'not closed': True,
            'closed, in the mempool': False,
            'closed': False,
            'to_local swept, in the mempool': False,
            'to_local swept, nobody takes the payment': True,
            'second stage, in the mempool': True,
            'second stage': False,
            'second stage swept, in the mempool': False,
            'second stage swept': True,
            'second stage of 667 sat': True,
            'second stage of 668 sat': False,
            'an error': True,
        }, got)

    async def test_a_gift_of_the_remote_in_the_mempool(self):
        """it can hold a cheap tx there for as long as it wants"""
        a, b, ctx = self.closed(0x31)
        to_local = self.info(a, ctx, 'our_ctx_to_local').txin
        gift = self.taken_by_bob(b, ctx, a, 5000)
        backup = self.only_a_copy(a, ctx)
        self.mined(ctx)
        self.mined(self.spend(to_local))
        self.in_mempool(gift)
        got = [backup.can_be_deleted()]
        self.mined(gift)
        got.append(backup.can_be_deleted())
        self.assertEqual([True, False], got)


    async def test_a_block_that_is_only_claimed(self):
        """the server says that the sweep of to_local is mined, and there is no proof of it"""
        a, _b, ctx = self.closed(0x32, payments=False)
        sweep = self.spend(self.info(a, ctx, 'our_ctx_to_local').txin)
        backup = self.only_a_copy(a, ctx)
        self.mined(ctx)
        self.adb.add_transaction(sweep, allow_unrelated=True)
        self.adb.add_unverified_or_unconfirmed_tx(sweep.txid(), self.adb.get_local_height())
        got = [backup.can_be_deleted()]
        self.mined(sweep)
        got.append(backup.can_be_deleted())
        self.assertEqual([False, True], got)


class TestDeletionOfTheCopyNoAnchors(TestDeletionOfTheCopy):
    TEST_ANCHOR_CHANNELS = False
    FEE_100_000 = 3_978


class TestFinishedTooEarly(_Copy):
    """REDEEMED by an older version, in a wallet file from before the payments"""

    async def _finished(self, old: Channel, a: Channel, ctx, *seconds) -> None:
        self.mined(ctx)
        self.mined(self.spend(self.info(a, ctx, 'our_ctx_to_local').txin))
        for tx in seconds:
            self.mined(tx)
        self.mine_blocks(DEEP)
        with self.up_to_date(), mock.patch.object(lnsweep, '_sweep_our_ctx_without_htlc_sigs', lambda **kw: {}):
            self.assertEqual(REDEEMED, await self.watch(old, ctx))

    async def test_closed_again_until_the_second_stage_is_back(self):
        old, ctx, a, _b = self.not_known(0x41)
        firsts = self.first_stages(a, ctx)
        await self._finished(old, a, ctx, *firsts)
        steps = [(old.get_state(), old.can_be_deleted())]
        with self.up_to_date():
            steps.append((await self.watch(old, ctx), old.can_be_deleted()))
            sweep = await self.broadcast_sweep()
            self.assertEqual({f'{tx.txid()}:0' for tx in firsts}, {txin.prevout.to_str() for txin in sweep.inputs()})
            self.mined(sweep)
            steps.append((await self.watch(old, ctx), old.can_be_deleted()))
            self.mine_blocks(DEEP)
            # the payments are over, and so is the channel: no more changes
            steps.append((await self.watch(old, ctx), old.can_be_deleted()))
            with mock.patch.object(old, 'set_state') as set_state:
                for _ in range(3):
                    await self.watch(old, ctx)
        self.assertEqual([(REDEEMED, True), (CLOSED, False), (CLOSED, False), (REDEEMED, True)], steps)
        self.assertEqual([], set_state.call_args_list)

    async def test_only_if(self):
        """each row changes one fact; all others are as in the first one"""
        mined, in_mempool, spend = self.mined, self.in_mempool, self.spend
        self.set_fees(1000)
        got = {}

        async def scene(name: str, happens, *, sat: int = 100_000, up_to_date: bool = True) -> None:
            a, b, old, _old_b = self.two(0x51 + len(got))
            self.offer(a, b, preimage=SENT_1, sat=sat)
            force_state_transition(a, b)
            ctx = self.ctx_of(a)
            first = self.first_stage([self.info(a, ctx, 'offered-htlc')])
            await self._finished(old, a, ctx)
            happens(first, lambda: self.second(old, ctx, first)[0], a, ctx)
            with self.up_to_date(up_to_date):
                got[name] = await self.watch(old, ctx)

        def reorged(ctx):
            self.adb.db.remove_verified_tx(ctx.txid())
            self.adb.add_unverified_or_unconfirmed_tx(ctx.txid(), 0)
        fee = self.FEE_100_000
        await scene('control', lambda f, s, a, c: mined(f))
        await scene('not up to date', lambda f, s, a, c: mined(f), up_to_date=False)
        await scene('the ctx is in the mempool', lambda f, s, a, c: (mined(f), reorged(c)))
        await scene('nobody takes the payment', lambda f, s, a, c: None)
        await scene('second stage, in the mempool', lambda f, s, a, c: in_mempool(f))
        await scene('swept, in the mempool', lambda f, s, a, c: (mined(f), in_mempool(spend(s()))))
        await scene('swept', lambda f, s, a, c: (mined(f), mined(spend(s()))))
        await scene('667 sat', lambda f, s, a, c: mined(f), sat=667 + fee)
        await scene('668 sat', lambda f, s, a, c: mined(f), sat=668 + fee)
        if self.TEST_ANCHOR_CHANNELS:
            await scene('a gift with our anchor', lambda f, s, a, c: mined(self.paid_with_our_anchor(a, c, 50_000)))
        expected = {
            'control': CLOSED,
            'not up to date': REDEEMED,
            'the ctx is in the mempool': REDEEMED,
            'nobody takes the payment': REDEEMED,
            'second stage, in the mempool': REDEEMED,
            'swept, in the mempool': CLOSED,
            'swept': REDEEMED,
            '667 sat': REDEEMED,
            '668 sat': CLOSED,
        }
        if self.TEST_ANCHOR_CHANNELS:
            expected['a gift with our anchor'] = CLOSED
        self.assertEqual(expected, got)

    async def test_not_for_a_revoked_commitment_of_ours(self):
        """its number is known to the file: to_local is there, and the state is as before"""
        a, b = self.pair(0x5e)
        self.alice._add_channel(a)
        self.with_htlcs(a, b)
        ctx, ctn = self.ctx_of(a), a.get_latest_ctn(LOCAL)
        self.pay(a, b, 0x61)
        self.assertLess(ctn, a.get_oldest_unrevoked_ctn(LOCAL))
        self.mined(ctx)
        self.mine_blocks(DEEP)
        a._state = REDEEMED
        self.assertEqual((True, {'local_anchor', 'our_ctx_to_local'} if self.TEST_ANCHOR_CHANNELS else {'our_ctx_to_local'}),
                         (a.get_ctx_sweep_info(ctx)[0], self.names(a.get_ctx_sweep_info(ctx)[1])))
        with self.up_to_date():
            self.assertEqual(REDEEMED, await self.watch(a, ctx))


class TestFinishedTooEarlyNoAnchors(TestFinishedTooEarly):
    TEST_ANCHOR_CHANNELS = False
    FEE_100_000 = 3_978


class TestOneOfTwoIsBack(_Copy):
    """two outputs of ours are there, and one of them is swept: the other one still counts"""

    async def _with(self, chan, a: Channel, ctx, firsts, txin: PartialTxInput):
        """(may the copy be deleted, the state of the channel that was REDEEMED)"""
        self.mined(ctx)
        self.mined(self.spend(self.info(a, ctx, 'our_ctx_to_local').txin))
        for tx in firsts:
            self.mined(tx)
        self.mined(self.spend(txin))
        self.mine_blocks(DEEP)
        chan._state = REDEEMED
        with self.up_to_date():
            state = await self.watch(chan, ctx)
        self.alice._channels.clear()
        self.alice._add_channel(a)
        return self.only_a_copy(a, ctx).can_be_deleted(), state

    async def test_of_two_second_stage_txs(self):
        got = []
        for i in (0, 1):
            old, ctx, a, _b = self.not_known(0x71 + i)
            firsts = self.first_stages(a, ctx)
            got.append(await self._with(old, a, ctx, firsts, self.second(old, ctx, firsts[i])[0]))
        self.assertEqual([(False, CLOSED)] * 2, got)

    async def test_of_two_outputs_of_one_tx(self):
        got = []
        for i in (0, 1):
            a, b, old, _old_b = self.two(0x73 + i)
            self.offer(a, b, preimage=SENT_1, sat=100_000)
            self.offer(a, b, preimage=SENT_2, sat=150_000)
            force_state_transition(a, b)
            ctx = self.ctx_of(a)
            first = self.first_stage([i for i in a.get_ctx_sweep_info(ctx)[1].values() if i.name == 'offered-htlc'])
            txins = self.second(old, ctx, first)
            self.assertEqual([0, 1], [txin.prevout.out_idx for txin in txins])
            got.append(await self._with(old, a, ctx, [first], txins[i]))
        self.assertEqual([(False, CLOSED)] * 2, got)


class TestOneOfTwoIsBackNoAnchors(TestOneOfTwoIsBack):
    TEST_ANCHOR_CHANNELS = False
    test_of_two_outputs_of_one_tx = None  # the signature of the remote is for a tx with one input


class TestTheSavedState(_Restore):

    async def test_the_channel_can_still_be_closed_from_it(self):
        """the commitment in it is not signed yet when the wallet looks for our to_local in it"""
        a, mine, _theirs = self.old_phone()
        b, _cb = self.new_phone(a, mine, self.pkg(a, mine, self.clean_record(mine).to_bytes(), seq=7))
        check = b.check_close_from_saved_state(mine.channel_id)
        address = bitcoin.script_to_p2wsh(to_local_script(mine, mine.get_latest_ctn(LOCAL)))
        (to_local,) = [o.value for o in mine.force_close_tx().outputs() if o.address == address]
        self.assertEqual((None, 'clean', to_local), (check.refusal, check.verdict, check.to_local_sat))


class _TwoPhones(_TwoWallets):
    """the real history, watcher and batcher: the first phone closes the channel with payments in flight, and is off
    after it has published the second stage of both"""

    CSV = 60

    def create_config(self, name=None):
        config = super().create_config(name)
        config.LIGHTNING_TO_SELF_DELAY_CSV = self.CSV
        return config

    async def first_phone(self):
        """(its wallet file from before the payments, the exported channel, the closing tx, the outputs that are ours)"""
        real_open = LNWallet.open_channel_with_peer

        async def with_push(lnworker, peer, sat, **kw):
            return await real_open(lnworker, peer, sat, push_sat=1_000_000, **kw)

        def commitments_only(peer):  # the payments stay in flight
            for chan in peer.channels.values():
                peer.maybe_send_commitment(chan)
        with mock.patch.object(LNWallet, 'open_channel_with_peer', with_push), \
                mock.patch.object(Peer, '_run_htlc_switch_iteration', commitments_only):
            alice, chan, bob_chan, peer, _early = await self.opened()
            for address in alice.get_receiving_addresses()[1:5]:  # coins for the fees
                await self.pay_to_address(address, 10_000_000)
            await self.mine_blocks(1)
            before = alice.db.dump()
            bobs_peer = self.bob.lnworker.lnpeermgr.get_peer_by_pubkey(alice.lnworker.node_keypair.pubkey)
            alice.lnworker.save_preimage(sha256(PREIMAGE), PREIMAGE, mark_as_public=True)
            onion = types.SimpleNamespace(to_bytes=lambda: bytes(1366))
            height = self.server.cur_height
            peer.send_htlc(
                chan=chan, payment_hash=sha256(SENT_1), amount_msat=100_000_000, cltv_abs=height + 40, onion=onion)
            bobs_peer.send_htlc(
                chan=bob_chan, payment_hash=sha256(PREIMAGE), amount_msat=200_000_000, cltv_abs=height + 200, onion=onion)
            await self.wait_until(lambda: all(
                len(c.hm.htlcs(side)) == 2 and not c.has_pending_changes(side) and not c.hm.is_revack_pending(side)
                for c in (chan, bob_chan) for side in (LOCAL, REMOTE)))
            ctx = Transaction(self.server.txs[await alice.lnworker.force_close_channel(chan.channel_id)])
            await self.mine_blocks(1)
            infos = {info.name: prevout for prevout, info in chan.get_ctx_sweep_info(ctx)[1].items()}
            ours = [infos['our_ctx_to_local']]
            for name, blocks in (('received-htlc', 41), ('offered-htlc', 1)):
                tx = await self.wait_for_spender_of(TxOutpoint.from_str(infos[name]))
                await self.mine_blocks(blocks)
                ours += list(chan.maybe_sweep_htlcs(ctx, tx))
            self.assertEqual(3, len(ours))
            exported = alice.lnworker.export_channel_backup(chan.channel_id)
            await self.closed_app(alice)
            await self.stop_wallet(self.bob)
        self.assertEqual([None] * 3, [self.spender_of(TxOutpoint.from_str(p)) for p in ours])
        return before, exported, chan.channel_id, ours

    async def swept_to(self, wallet, prevouts) -> list[bool]:
        out = []
        for prevout in prevouts:
            tx = await self.spender_of_within(TxOutpoint.from_str(prevout), timeout=5)
            out.append(tx is not None and all(wallet.is_mine(o.address) for o in tx.outputs()))
        return out


class TestTheSecondPhoneHasACopy(_TwoPhones):

    async def test_from_the_import_to_the_end(self):
        before, exported, cid, ours = await self.first_phone()
        content = json.loads(before)
        content['channels'] = {}
        alice = self.started_from(json.dumps(content))
        alice.lnworker.import_channel_backup(exported)
        backup = alice.lnworker.channel_backups[cid]
        await self.sync()
        await self.state_of(backup, CLOSED)
        steps = [(backup.get_state(), backup.can_be_deleted(), cid in alice.lnworker.channel_backups)]
        await self.mine_blocks(self.CSV + 1)
        swept = await self.swept_to(alice, ours)
        for _ in range(4):
            if not all(swept):  # what has matured last can be swept with the next block
                await self.mine_blocks(1)
                swept = await self.swept_to(alice, ours)
        self.assertEqual([True] * 3, swept)
        await self.mine_blocks(DEEP)
        await self.state_of(backup, REDEEMED)
        steps.append((backup.get_state(), backup.can_be_deleted(), cid in alice.lnworker.channel_backups))
        self.assertEqual([(CLOSED, False, True), (REDEEMED, True, False)], steps)


class TestTheSecondPhoneHasAnOlderFile(_TwoPhones):

    async def test_after_the_update_by_itself(self):
        """an older version left the channel REDEEMED in the file, and the second stage is still there"""
        before, _exported, cid, ours = await self.first_phone()
        with mock.patch.object(lnsweep, '_sweep_our_ctx_without_htlc_sigs', lambda **kw: {}):  # the older version
            alice = self.started_from(before)
            await self.sync()
            await self.mine_blocks(self.CSV + 1)
            self.assertEqual([True], await self.swept_to(alice, ours[:1]))
            await self.mine_blocks(DEEP)
            self.assertEqual(REDEEMED, await self.state_of(alice.lnworker.channels[cid], REDEEMED))
            await self.stop_wallet(alice)
        self.assertEqual([None] * 2, [self.spender_of(TxOutpoint.from_str(p)) for p in ours[1:]])
        states = []
        set_state = Channel.set_state

        def noted(chan, state, **kw):
            states.append(state)
            return set_state(chan, state, **kw)
        with mock.patch.object(Channel, 'set_state', noted):
            alice = self.started_from(alice.db.dump())
            await self.sync()
            self.assertEqual([True] * 2, await self.swept_to(alice, ours[1:]))
            await self.mine_blocks(DEEP)
            await self.state_of(alice.lnworker.channels[cid], REDEEMED)
            await self.mine_blocks(3)
        self.assertEqual([CLOSED, REDEEMED], states)
