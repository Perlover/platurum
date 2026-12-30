"""Platurum (BR-856, BR-857): a commitment that holds only payments, because both sides' shares are below the dust limit.

BR-856: whose commitment it is is told by its payment outputs too, each payment is claimed as from any other commitment, and
the channel is not over before that. BR-857: the side that opened the channel cannot raise the feerate, nor open a channel,
unless it can pay for the two anchors too.

Real objects: channels of create_test_channels moved by the real update flow, the real pass of LNWatcher, the real batcher,
and (TestOurOwnRaise) two wallets with a real connection. The scripts are made here, from BOLT-03 and the keys, not by the
code under test. The recorded values are those of the version before (a87afdba6)."""
import asyncio
import contextlib
import itertools
import logging
import os
from unittest import mock

import electrum_ecc as ecc

from electrum import bitcoin, lnsweep, util
from electrum.crypto import hash_160, ripemd, sha256, sha256d
from electrum.lnchannel import Channel, ChannelState
from electrum.lnpeer import Peer
from electrum.lnsweep import KeepWatchingTXO, SweepInfo
from electrum.lnutil import ChannelConfig, ChannelType, LnFeatures, LOCAL, REMOTE, extract_ctn_from_tx_and_chan
from electrum.penalty_presign import sweep_their_ctx_watchtower
from electrum.transaction import PartialTransaction, PartialTxInput, PartialTxOutput, Transaction, TxOutpoint

from . import ElectrumTestCase
from . import test_to_remote_without_pcp as _tr
from .lnhelpers import create_test_channels
from .test_copy_htlcs import _Copy
from .test_lnchannel import force_state_transition
from .test_our_newer_ctx import HELD, SENT_1, SENT_2, _point, _scalar, to_local_script
from .test_to_remote_without_pcp import CLOSED, DEEP, OPEN, PREIMAGE, REDEEMED

CLTV = 600_500  # of the payments, a little above the height of the test chain
CLTV_PUSH = b'\x03\xb4\x29\x09'
DUST = 5000  # sat, the highest dust limit we accept: what the opener has to keep for the fees is below it
CAPACITY = 1_000_100


# --- the keys and scripts of a payment output, made without lnutil (BOLT-03, "Key Derivation", "HTLC Outputs")

def _derived(base: bytes, point: bytes) -> bytes:
    return (_point(base) + ecc.GENERATOR * _scalar(point + base)).get_public_key_bytes(compressed=True)


def htlc_keys(owner: Channel, ctn: int) -> tuple[bytes, bytes, bytes]:
    """(revocationpubkey, local_htlcpubkey, remote_htlcpubkey) of the commitment `ctn` of the side that has `owner`"""
    point = owner.keys.per_commitment_point(ctn)
    base = owner.config[REMOTE].revocation_basepoint.pubkey
    revocation = (_point(base) * _scalar(base + point) + _point(point) * _scalar(point + base)).get_public_key_bytes(compressed=True)
    return (revocation, _derived(owner.config[LOCAL].htlc_basepoint.pubkey, point),
            _derived(owner.config[REMOTE].htlc_basepoint.pubkey, point))


def htlc_script(owner: Channel, ctn: int, preimage: bytes, *, offered: bool) -> bytes:
    """`offered`: by the owner of the commitment"""
    revocation, local, remote = htlc_keys(owner, ctn)
    payment = ripemd(sha256(preimage))
    multisig = b'\x7c\x21' + local + b'\x52\xae'  # OP_SWAP <local_htlcpubkey> 2 OP_CHECKMULTISIG
    script = b'\x76\xa9\x14' + hash_160(revocation) + b'\x87\x63\xac\x67\x21' + remote + b'\x7c\x82\x01\x20\x87'
    if offered:
        script += b'\x64\x75\x52' + multisig + b'\x67\xa9\x14' + payment + b'\x88\xac\x68'
    else:
        script += b'\x63\xa9\x14' + payment + b'\x88\x52' + multisig + b'\x67\x75' + CLTV_PUSH + b'\xb1\x75\xac\x68'
    return script + (b'\x51\xb2\x75' if owner.has_anchors() else b'') + b'\x68'


def pubkey_of(txin: PartialTxInput) -> bytes:
    return ecc.ECPrivkey(txin.privkey).get_public_key_bytes(compressed=True)


def elements(witness: bytes) -> list[bytes]:
    return PartialTxInput(prevout=TxOutpoint(txid=bytes(32), out_idx=0), script_sig=b'', witness=witness).witness_elements()


class _Lone(_Copy):
    """alice is us, bob is the node"""

    @staticmethod
    def _limits(*chans):
        for chan in chans:
            for side in (LOCAL, REMOTE):
                chan.config[side].dust_limit_sat = DUST
        return chans

    def new_pair(self, seed: int, *, sent: bool, **kw):
        """(alice's channel, bob's). The side that pays has opened the channel, the other one has 100 sat"""
        kw = dict(random_seed=bytes([seed]) * 32, feerate=253, local_msat=(CAPACITY - 100) * 1000, remote_msat=100_000, **kw)
        if sent:
            return self._limits(*create_test_channels(alice_lnwallet=self.alice, bob_lnwallet=self.bob, **kw))
        b, a = create_test_channels(alice_lnwallet=self.bob, bob_lnwallet=self.alice, **kw)
        return self._limits(a, b)

    def offer_all(self, src: Channel, dst: Channel, preimages) -> list[int]:
        """payments of 400 000 sat, and in the last one all that is left"""
        sats = [400_000] * (len(preimages) - 1)
        for preimage, sat in zip(preimages, sats + [None]):
            sats[-1:] = sats[-1:] if sat else []
            self.offer(src, dst, preimage=preimage, sat=sat or src.available_to_spend(LOCAL) // 1000)
        return [htlc.amount_msat // 1000 for htlc in dst.hm.log[REMOTE]['adds'].values()]

    def commit(self, src: Channel, dst: Channel, whose: Channel, stage: str):
        """what src has proposed gets into the commitment of `whose`, which is returned. 'next': it is signed, and the one
        before it is not revoked"""
        if stage == 'next':
            dst.receive_new_commitment(*src.sign_next_commitment())
            if whose is src:
                src.receive_revocation(dst.revoke_current_commitment())
                src.receive_new_commitment(*dst.sign_next_commitment())
            self.assertEqual(whose.get_oldest_unrevoked_ctn(LOCAL) + 1, whose.get_latest_ctn(LOCAL))
            return self.ctx_of(whose)
        force_state_transition(src, dst)
        ctx = self.ctx_of(whose)
        if stage == 'revoked':
            for n in (300, 301):
                src.update_fee(n, True)
                dst.update_fee(n, False)
                force_state_transition(src, dst)
        return ctx

    def lone(self, seed: int, *, sent: bool, whose: str, stage: str = 'latest', preimages=None):
        """(alice's channel, bob's, the commitment, its number, the payments in sat): only payments are in the commitment"""
        a, b = self.new_pair(seed, sent=sent)
        src, dst = (a, b) if sent else (b, a)
        sats = self.offer_all(src, dst, preimages or [SENT_1 if sent else PREIMAGE])
        owner = a if whose == 'ours' else b
        ctx = self.commit(src, dst, owner, stage)
        ctn = extract_ctn_from_tx_and_chan(ctx, owner)
        self.assertEqual(sorted(sats + ([330, 330] if a.has_anchors() else [])), [o.value for o in ctx.outputs()])
        self.alice._channels.clear()
        self.alice._add_channel(a)
        return a, b, ctx, ctn, sats

    def taken(self, ctx, info: SweepInfo) -> tuple:
        """what an input that takes a payment from the commitment of the node is made of"""
        txin = info.txin
        _sig, proof, script = elements(txin.make_witness(b'\x30' * 71))
        self.assertEqual(ctx.txid(), txin.prevout.txid.hex())
        self.assertEqual(b'\x00\x20' + sha256(script), ctx.outputs()[txin.prevout.out_idx].scriptpubkey)
        self.assertEqual(ctx.outputs()[txin.prevout.out_idx].value, txin.value_sats())
        self.assertEqual(script, txin.witness_script)
        return txin.value_sats(), txin.nsequence, info.our_cltv_abs, script, proof, pubkey_of(txin)

    def payments_of(self, chan: Channel, ctx) -> list[SweepInfo]:
        return [i for i in chan.get_ctx_sweep_info(ctx)[1].values() if 'htlc' in i.name]

    def payment_of(self, chan: Channel, ctx) -> SweepInfo:
        infos = self.payments_of(chan, ctx)
        self.assertEqual(1, len(infos))
        return infos[0]

    def handed(self, tx) -> list[str]:
        """the names of the inputs that spend tx and that the batcher has. (one that the node can take too is in two batches once
        its deadline is over)"""
        batcher = self.alice.wallet.txbatcher
        infos = [i for batch in batcher.tx_batches.values() for i in batch.batch_inputs.values()] + list(batcher._legacy_htlcs.values())
        return sorted({i.name for i in infos if i.txin.prevout.txid.hex() == tx.txid()})

    def second_stage_of_bob(self, b: Channel, ctx, ctn: int, preimage: bytes, *, offered: bool) -> Transaction:
        """bob's HTLC-timeout tx (of a payment that he offered) or HTLC-success tx, in his commitment"""
        script = htlc_script(b, ctn, preimage, offered=offered)
        idx = [o.scriptpubkey for o in ctx.outputs()].index(b'\x00\x20' + sha256(script))
        txin = PartialTxInput(
            prevout=TxOutpoint(txid=bytes.fromhex(ctx.txid()), out_idx=idx), nsequence=1 if b.has_anchors() else 0, script_sig=b'',
            witness=bitcoin.construct_witness([b'', b'\x30' * 71, b'\x30' * 71, b'' if offered else preimage, script]))
        sat = ctx.outputs()[idx].value
        txin._trusted_value_sats = sat
        out = PartialTxOutput.from_address_and_value(bitcoin.script_to_p2wsh(self.to_local_of_bob(b, ctn)), sat - 1000)
        return Transaction(PartialTransaction.from_io(
            [txin], [out], version=2, locktime=CLTV if offered else 0, BIP69_sort=False).serialize())

    @staticmethod
    def to_local_of_bob(b: Channel, ctn: int) -> bytes:
        """alice asks for a delay of 4 blocks if bob has opened the channel, else for 5"""
        return to_local_script(b, ctn, 4 if b.constraints.is_initiator else 5)

    @contextlib.contextmanager
    def version_before(self):
        with mock.patch.object(lnsweep, '_has_htlc_outputs', return_value=False, create=True):
            yield


class TestTheCommitmentOfTheNode(_Lone):

    async def test_not_revoked(self):
        """a payment to us is taken with the preimage, our own one after its deadline: from the latest commitment, and from
        the next one"""
        seed = 0x10
        for stage in ('latest', 'next'):
            for sent in (False, True):
                seed += 1
                with self.subTest(stage=stage, sent=sent):
                    a, b, ctx, ctn, (sat,) = self.lone(seed, sent=sent, whose='theirs', stage=stage)
                    is_local, infos = a.get_ctx_sweep_info(ctx)
                    anchors = ['remote_anchor'] if a.has_anchors() else []
                    self.assertEqual((False, len(anchors) + 1), (is_local, len(infos)))
                    self.assertEqual(anchors, [i.name for i in infos.values() if i.is_anchor()])
                    info = self.payment_of(a, ctx)
                    csv = 1 if a.has_anchors() else 0xfffffffd
                    self.assertEqual(
                        (sat, csv, CLTV if sent else 0, htlc_script(b, ctn, SENT_1 if sent else PREIMAGE, offered=not sent),
                         b'' if sent else PREIMAGE, htlc_keys(b, ctn)[2]), self.taken(ctx, info))

    async def test_revoked(self):
        """each payment is taken with the revocation key, with no deadline: also two that have the same script"""
        seed = 0x20
        for sent, preimages in ((False, [PREIMAGE] * 3), (True, [SENT_1, SENT_1, SENT_2]), (False, [HELD])):
            seed += 1
            with self.subTest(sent=sent, n=len(preimages)):
                a, b, ctx, ctn, sats = self.lone(seed, sent=sent, whose='theirs', stage='revoked', preimages=preimages)
                self.assertLess(ctn, a.get_oldest_unrevoked_ctn(REMOTE))
                revocation = htlc_keys(b, ctn)[0]
                infos = self.payments_of(a, ctx)
                self.assertEqual(
                    sorted((sat, 0xfffffffd, 0, htlc_script(b, ctn, preimage, offered=not sent), revocation, revocation)
                           for sat, preimage in zip(sats, preimages)),
                    sorted(self.taken(ctx, info) for info in infos))
                # the background check takes the same outputs
                presigned = {i.prevout.to_str() for i in sweep_their_ctx_watchtower(a, ctx, a.revocation_store.get_secret(ctn))}
                ours = {i.txin.prevout.to_str() for i in infos}
                self.assertEqual((len(sats), ours), (len(ours), {p for p in presigned if p.startswith(ctx.txid())}))

    async def test_revoked_and_its_payments_are_over(self):
        """the payments were settled or failed after that commitment, and no later one has them: each is taken with the revocation
        key all the same, also by a wallet file that is read again, and the channel is not over"""
        for n, (sent, end, again) in enumerate(itertools.product((False, True), ('settled', 'failed'), (False, True))):
            with self.subTest(sent=sent, end=end, again=again), self.up_to_date():
                preimages = [SENT_1, SENT_2] if sent else [PREIMAGE, HELD]
                a, b, ctx, ctn, sats = self.lone(0x90 + n, sent=sent, whose='theirs', preimages=preimages)
                src, dst = (a, b) if sent else (b, a)
                for htlc_id, preimage in enumerate(preimages):
                    if end == 'settled':
                        dst.settle_htlc(preimage, htlc_id)
                        src.receive_htlc_settle(preimage, htlc_id)
                    else:
                        dst.fail_htlc(htlc_id)
                        src.receive_fail_htlc(htlc_id, error_bytes=None)
                force_state_transition(dst, src)
                self.assertEqual((ctn + 1, []), (a.get_oldest_unrevoked_ctn(REMOTE), a.hm.htlcs(REMOTE)))
                self.alice._channels.clear()
                chan = self.in_the_wallet(a) or self.alice.channels[a.channel_id]
                if again:
                    chan = self.restarted(chan)
                self.mined(ctx)
                self.mine_blocks(DEEP)
                revocation, first = htlc_keys(b, ctn)[0], 2 if a.has_anchors() else 0
                self.assertEqual(
                    (CLOSED, [f'their_ctx_htlc_{first + i}_for_revoked_ctx' for i in range(2)], sorted(
                        (sat, 0xfffffffd, 0, htlc_script(b, ctn, preimage, offered=not sent), revocation, revocation)
                        for sat, preimage in zip(sats, preimages))),
                    (await self.watch(chan, ctx), [name for name in self.handed(ctx) if name != 'remote_anchor'],
                     sorted(self.taken(ctx, info) for info in self.payments_of(chan, ctx))))

    async def test_revoked_second_stage(self):
        """the node was faster, and has taken the payment from its revoked commitment: what its tx pays is taken"""
        for seed, sent in ((0x28, False), (0x29, True)):
            with self.subTest(sent=sent):
                a, b, ctx, ctn, (sat,) = self.lone(seed, sent=sent, whose='theirs', stage='revoked')
                second = self.second_stage_of_bob(b, ctx, ctn, SENT_1 if sent else PREIMAGE, offered=not sent)
                with self.up_to_date():
                    self.mined(ctx)
                    self.mined(second)
                    self.assertEqual(CLOSED, await self.watch(a, ctx))
                    self.assertEqual({0: 'second-stage-htlc:0'}, {i: x.name for i, x in self.batched(second).items()})
                    self.mine_blocks(DEEP)
                    self.assertEqual(CLOSED, await self.watch(a, ctx))
                    txin = self.batched(second)[0].txin
                    self.assertEqual(
                        (sat - 1000, self.to_local_of_bob(b, ctn), htlc_keys(b, ctn)[0], [b'\x01', self.to_local_of_bob(b, ctn)]),
                        (txin.value_sats(), txin.witness_script, pubkey_of(txin), elements(txin.make_witness(b'\x30' * 71))[1:]))
                    self.mined(self.spend(txin))
                    self.mine_blocks(DEEP)
                    self.assertEqual(REDEEMED, await self.watch(a, ctx))

    async def test_the_node_has_proven_its_point(self):
        """our state is old, and the node has told its per-commitment point: the payment that we know is taken"""
        for seed, sent in ((0x2a, False), (0x2b, True)):
            with self.subTest(sent=sent):
                pairs = [self.new_pair(seed, sent=sent) for _ in range(2)]
                for a, b in pairs:
                    self.offer_all(*((a, b) if sent else (b, a)), [SENT_1 if sent else PREIMAGE])
                    force_state_transition(*((a, b) if sent else (b, a)))
                (a, b), (old, _old_b) = pairs
                for rate in (300, 301, 302):
                    src, dst = (a, b) if sent else (b, a)
                    src.update_fee(rate, True)
                    dst.update_fee(rate, False)
                    force_state_transition(src, dst)
                self.alice._channels.clear()
                self.alice._add_channel(old)
                ctx, ctn = self.ctx_of(b), b.get_latest_ctn(LOCAL)
                self.assertEqual(old.get_oldest_unrevoked_ctn(REMOTE) + 3, ctn)
                self.assertEqual((False, {}), old.get_ctx_sweep_info(ctx))
                old.set_data_loss_protect_remote_pcp(ctn, b.keys.per_commitment_point(ctn))
                info = self.payment_of(old, ctx)
                _sat, _nsequence, cltv, script, proof, pubkey = self.taken(ctx, info)
                self.assertEqual(
                    (CLTV if sent else 0, htlc_script(b, ctn, SENT_1 if sent else PREIMAGE, offered=not sent),
                     b'' if sent else PREIMAGE, htlc_keys(b, ctn)[2]), (cltv, script, proof, pubkey))


class TestOurCommitment(_Lone):

    async def test_first_and_second_stage(self):
        """our latest commitment, whether we have revoked the one before it or not: the first-stage txs have the signatures
        of the node for them, and what they pay is ours after the delay"""
        seed = 0x30
        for stage in ('latest', 'next'):
            for sent in (False, True):
                seed += 1
                with self.subTest(stage=stage, sent=sent):
                    preimages = [SENT_1, SENT_2] if sent else [PREIMAGE, PREIMAGE]
                    a, b, ctx, ctn, sats = self.lone(seed, sent=sent, whose='ours', stage=stage, preimages=preimages)
                    is_local, infos = a.get_ctx_sweep_info(ctx)
                    name = 'offered-htlc' if sent else 'received-htlc'
                    self.assertEqual((True, sorted([name] * 2 + (['local_anchor'] if a.has_anchors() else []))),
                                     (is_local, sorted(i.name for i in infos.values())))
                    revocation, local, remote = htlc_keys(a, ctn)
                    got = []
                    for info in self.payments_of(a, ctx):
                        first = self.first_stage([info])
                        empty, their_sig, our_sig, proof, script = first.inputs()[0].witness_elements()
                        self.assertEqual((b'', b'\x83' if a.has_anchors() else b'\x01'), (empty, their_sig[-1:]))
                        for sig, pubkey in ((their_sig, remote), (our_sig, local)):
                            tx = PartialTransaction.from_io(
                                [info.txin], [info.txout], locktime=info.our_cltv_abs, version=2, BIP69_sort=False)
                            tx.inputs()[0].sighash = sig[-1]
                            self.assertTrue(ecc.ECPubkey(pubkey).ecdsa_verify(
                                ecc.ecdsa_sig64_from_der_sig(sig[:-1]), sha256d(tx.serialize_preimage(0))))
                        got.append((info.txin.value_sats(), info.our_cltv_abs, proof, script))
                        (second,) = a.maybe_sweep_htlcs(ctx, first).values()
                        # bob asks for a delay of 4 blocks if alice has opened the channel, else for 5
                        self.assert_ours(a, ctn, second, first.outputs()[0].value, 4 if sent else 5)
                    self.assertEqual(sorted(
                        (sat, CLTV if sent else 0, b'' if sent else preimage, htlc_script(a, ctn, preimage, offered=sent))
                        for sat, preimage in zip(sats, preimages)), sorted(got))

    async def taken_by_another_copy(self, chan: Channel, ctx, ctn: int, first: Transaction, *, sent: bool):
        """this wallet does not have the signatures of the node for ctx, the copy that has published it does. With anchors the
        channel waits for the first-stage tx of that copy, and what it pays is ours after the delay"""
        is_local, infos = chan.get_ctx_sweep_info(ctx)
        if not chan.has_anchors():  # as before: see `the answer is as before` in sweep_our_ctx
            self.assertEqual((False, {}), (is_local, infos))
            return
        self.assertEqual((True, ['local_anchor', 'our_ctx_htlc_2_no_remote_sig']), (is_local, sorted(self.names(infos))))
        with self.up_to_date():
            states = []
            for tx in (ctx, first):
                self.mined(tx)
                self.mine_blocks(DEEP)
                states.append(await self.watch(chan, ctx))
            self.assertEqual([0], list(self.batched(first)))
            second = self.batched(first)[0]
            # bob asks for a delay of 4 blocks if alice has opened the channel, else for 5
            self.assert_ours(chan, ctn, second, first.outputs()[0].value, 4 if sent else 5)
            self.mined(self.spend(second.txin))
            self.mine_blocks(DEEP)
            states.append(await self.watch(chan, ctx))
        self.assertEqual([CLOSED, CLOSED, REDEEMED], states)

    async def test_newer_than_the_file(self):
        """another copy of this wallet has published it. This one knows the payment from the commitment before it"""
        for seed, sent in ((0x3a, False), (0x3b, True)):
            with self.subTest(sent=sent):
                pairs = [self.new_pair(seed, sent=sent) for _ in range(2)]
                for a, b in pairs:
                    self.offer_all(*((a, b) if sent else (b, a)), [SENT_1 if sent else PREIMAGE])
                    force_state_transition(*((a, b) if sent else (b, a)))
                (a, b), (old, _old_b) = pairs
                src, dst = (a, b) if sent else (b, a)
                src.update_fee(300, True)
                dst.update_fee(300, False)
                force_state_transition(src, dst)
                ctx, ctn = self.ctx_of(a), a.get_latest_ctn(LOCAL)
                self.assertEqual(old.get_latest_ctn(LOCAL) + 1, ctn)
                first = self.first_stage([self.payment_of(a, ctx)])
                self.alice._channels.clear()
                self.alice._add_channel(old)
                await self.taken_by_another_copy(old, ctx, ctn, first, sent=sent)

    async def test_the_one_before_the_latest(self):
        """the node has signed our next commitment, and this one is not revoked yet: we keep the signatures of the next one only"""
        for seed, sent in ((0x3c, False), (0x3d, True)):
            with self.subTest(sent=sent):
                a, b, ctx, ctn, _sats = self.lone(seed, sent=sent, whose='ours')
                first = self.first_stage([self.payment_of(a, ctx)])
                src, dst = (a, b) if sent else (b, a)
                src.update_fee(300, True)
                dst.update_fee(300, False)
                self.commit(src, dst, a, 'next')
                self.assertEqual((ctn, ctn + 1), (a.get_oldest_unrevoked_ctn(LOCAL), a.get_latest_ctn(LOCAL)))
                await self.taken_by_another_copy(a, ctx, ctn, first, sent=sent)

    async def test_revoked_is_not_helped(self):
        """there is nothing to take from a commitment that we have revoked: the answer is as before, and our anchor does not
        pay for it to be mined"""
        for seed, sent in ((0x38, False), (0x39, True)):
            with self.subTest(sent=sent), self.up_to_date():
                a, _b, ctx, ctn, _sats = self.lone(seed, sent=sent, whose='ours', stage='revoked')
                self.assertLess(ctn, a.get_oldest_unrevoked_ctn(LOCAL))
                self.in_mempool(ctx)
                await self.watch(a, ctx)
                self.assertEqual(((False, {}), []), (a.get_ctx_sweep_info(ctx), self.handed(ctx)))


class TestTheWatcher(_Lone):

    async def test_until_the_payment_is_taken(self):
        """the channel is not over while the payment is there, and it is once the tx that takes it is deep in the chain"""
        for seed, sent, whose in ((0x41, False, 'theirs'), (0x42, True, 'theirs'), (0x43, False, 'ours'), (0x44, True, 'ours')):
            with self.subTest(sent=sent, whose=whose), self.up_to_date():
                a, _b, ctx, _ctn, _sats = self.lone(seed, sent=sent, whose=whose)
                info = self.payment_of(a, ctx)
                self.mined(ctx)
                states = [await self.watch(a, ctx)]
                for blocks in (DEEP, 600, 1000):
                    self.mine_blocks(blocks)
                    states.append(await self.watch(a, ctx))
                self.assertEqual([CLOSED] * 4, states)
                self.assertEqual(sorted([info.name] + ([f'{"local" if whose == "ours" else "remote"}_anchor'] if a.has_anchors() else [])),
                                 self.handed(ctx))
                self.mined(self.spend(info.txin))
                states = [await self.watch(a, ctx)]
                self.mine_blocks(DEEP)
                states.append(await self.watch(a, ctx))
                self.assertEqual([CLOSED, REDEEMED], states)

    async def test_without_the_preimage(self):
        """a payment to us whose preimage must not be told (yet): the channel waits for it until its deadline"""
        for seed, whose in ((0x46, 'theirs'), (0x47, 'ours')):
            with self.subTest(whose=whose), self.up_to_date():
                self.mine_blocks(600_000 - self.adb.get_local_height())
                a, _b, ctx, _ctn, _sats = self.lone(seed, sent=False, whose=whose, preimages=[HELD])
                info = self.payment_of(a, ctx)
                self.assertEqual((KeepWatchingTXO, CLTV), (type(info), info.until_height))
                self.mined(ctx)
                states = []
                for height in (CLTV - 1, CLTV):
                    self.mine_blocks(height - self.adb.get_local_height())
                    states.append(await self.watch(a, ctx))
                self.assertEqual([CLOSED, REDEEMED], states)

    async def test_a_payment_that_is_not_worth_its_sweep(self):
        """600 sat in a commitment of ours whose other outputs are taken: the channel is over once, and the next passes do not bring
        it back"""
        for seed, sent in ((0x4a, False), (0x4b, True)):
            with self.subTest(sent=sent), self.up_to_date():
                a, b = self.pair(seed, feerate=253)
                for chan, side in itertools.product((a, b), (LOCAL, REMOTE)):
                    chan.config[side].dust_limit_sat = 354
                src, dst = (a, b) if sent else (b, a)
                self.offer(src, dst, preimage=SENT_1 if sent else PREIMAGE, sat=600)
                force_state_transition(src, dst)
                self.alice._channels.clear()
                self.alice._add_channel(a)
                ctx = self.ctx_of(a)
                info = self.payment_of(a, ctx)
                self.assertEqual(('offered-htlc' if sent else 'received-htlc', 600), (info.name, info.txin.value_sats()))
                self.mined(ctx)
                self.mined(self.spend(self.info(a, ctx, 'our_ctx_to_local').txin))
                self.mine_blocks(3000)
                with mock.patch.object(Channel, 'set_state', autospec=True, side_effect=Channel.set_state) as set_state:
                    for _ in range(10):
                        await self.watch(a, ctx)
                self.assertEqual([CLOSED, REDEEMED], [call.args[1] for call in set_state.mock_calls])

    async def test_the_node_takes_our_payment(self):
        """with the preimage: we learn it, and the payment is paid. (else it could be paid twice)"""
        a, b, ctx, ctn, _sats = self.lone(0x48, sent=True, whose='theirs')
        second = self.second_stage_of_bob(b, ctx, ctn, SENT_1, offered=False)
        self.assertIsNone(self.alice.get_preimage(sha256(SENT_1)))
        with self.up_to_date(), mock.patch.object(self.alice, 'htlc_fulfilled') as fulfilled, \
                mock.patch.object(self.alice, 'htlc_failed') as failed:
            self.mined(ctx)
            self.mined(second)
            await self.watch(a, ctx)
            self.assertEqual([mock.call(a, sha256(SENT_1), 0)], fulfilled.mock_calls)
        self.assertEqual((SENT_1, []), (self.alice.get_preimage(sha256(SENT_1)), failed.mock_calls))

    COMES_BACK = {  # (whose, stage): the state after one pass of this version
        ('theirs', 'latest'): CLOSED, ('theirs', 'next'): CLOSED, ('theirs', 'revoked'): CLOSED,
        ('ours', 'latest'): CLOSED, ('ours', 'next'): CLOSED, ('ours', 'revoked'): REDEEMED,
    }

    async def test_a_channel_that_the_version_before_has_ended(self):
        """it is REDEEMED, the wallet file is read again, and the payment is still there: the next pass gives CLOSED, it
        cannot be deleted, and the batcher has the payment. When that is over it is REDEEMED for good"""
        seed, got = 0x50, {}
        for (whose, stage), expected in self.COMES_BACK.items():
            for sent in (False, True):
                seed += 1
                with self.subTest(whose=whose, stage=stage, sent=sent), self.up_to_date():
                    a, _b, ctx, _ctn, _sats = self.lone(seed, sent=sent, whose=whose, stage=stage)
                    self.alice._channels.clear()
                    chan = self.in_the_wallet(a) or self.alice.channels[a.channel_id]
                    self.mined(ctx)
                    self.mine_blocks(DEEP)
                    with self.version_before():
                        self.assertEqual((REDEEMED, []), (await self.watch(chan, ctx), self.handed(ctx)))
                    chan = self.restarted(chan)
                    self.assertEqual((REDEEMED, True), (chan.get_state(), chan.can_be_deleted()))
                    self.assertEqual((expected, expected == REDEEMED), (await self.watch(chan, ctx), chan.can_be_deleted()))
                    infos = self.payments_of(chan, ctx)
                    self.assertEqual([1] if expected == CLOSED else [0], [len(infos)])
                    for info in infos:
                        self.assertIn(info.name, self.handed(ctx))
                        self.mined(self.spend(info.txin))
                    self.mine_blocks(DEEP)
                    self.assertEqual(REDEEMED, await self.watch(chan, ctx))
                    with mock.patch.object(chan, 'set_state') as set_state:
                        for _ in range(3):
                            await self.watch(chan, ctx)
                    self.assertEqual([], set_state.mock_calls)


class TestWhatIsNotOne(_Lone):

    def close_to(self, a: Channel, script: bytes, sat: int, *, nsequence: int = 0xfffffffd, locktime: int = 0) -> Transaction:
        """a collaborative close, as far as locktime and nsequence go, that pays to this script"""
        prevout = TxOutpoint(txid=bytes.fromhex(a.funding_outpoint.txid), out_idx=a.funding_outpoint.output_index)
        txin = PartialTxInput(prevout=prevout, nsequence=nsequence, script_sig=b'', witness=b'\x01\x01\x51')
        txin._trusted_value_sats = a.constraints.capacity
        return Transaction(PartialTransaction.from_io(
            [txin], [PartialTxOutput(scriptpubkey=b'\x00\x20' + sha256(script), value=sat)], version=2, locktime=locktime).serialize())

    async def test_a_collaborative_close_that_pays_to_a_payment_script(self):
        """the script is that of the number that the close happens to decode to, and the payment is in flight"""
        a, b = self.new_pair(0x61, sent=False)
        (sat,) = self.offer_all(b, a, [PREIMAGE])
        force_state_transition(b, a)
        ctn = extract_ctn_from_tx_and_chan(self.close_to(a, b'\x51', sat), a)
        self.assertGreater(ctn, 1000)
        close = self.close_to(a, htlc_script(a, ctn, PREIMAGE, offered=False), sat)
        self.assertEqual((False, {}), a.get_ctx_sweep_info(close))

    async def test_the_upper_bytes_of_locktime_and_nsequence(self):
        """a tx whose lower bytes give the number of the node's commitment, and which pays to a payment script of it, but has not
        the upper bytes of a commitment: 0x20 in the locktime, 0x80 in the nsequence. (we do not sign such a tx)"""
        for seed, sent in ((0x67, False), (0x68, True)):
            with self.subTest(sent=sent):
                a, b, _ctx, ctn, (sat,) = self.lone(seed, sent=sent, whose='theirs')
                script = htlc_script(b, ctn, SENT_1 if sent else PREIMAGE, offered=not sent)
                lower = ctn ^ extract_ctn_from_tx_and_chan(self.close_to(a, script, sat, nsequence=0xff000000), a)
                got = []
                for upper in ((0xff, 0), (0xff, 0x20), (0x80, 0), (0x80, 0x20)):
                    tx = self.close_to(
                        a, script, sat, nsequence=(upper[0] << 24) + (lower >> 24), locktime=(upper[1] << 24) + (lower & 0xffffff))
                    self.assertEqual(ctn, extract_ctn_from_tx_and_chan(tx, a))
                    got.append([i.name for i in a.get_ctx_sweep_info(tx)[1].values()])
                self.assertEqual([[], [], [], ['their_ctx_htlc_0']], got)

    async def test_a_copy_of_the_channel(self):
        """it knows no payments: nothing changes"""
        for seed, whose in ((0x62, 'ours'), (0x63, 'theirs')):
            with self.subTest(whose=whose):
                a, _b, ctx, _ctn, _sats = self.lone(seed, sent=False, whose=whose)
                self.assertEqual((False, {}), self.only_a_copy(a, ctx).get_ctx_sweep_info(ctx))

    async def test_an_older_file(self):
        """our commitment, published by another copy of this wallet, with a payment that this one has never seen: as before"""
        a, _b, ctx, _ctn, _sats = self.lone(0x64, sent=False, whose='ours')
        old, _old_b = self.new_pair(0x64, sent=False)
        self.alice._channels.clear()
        self.alice._add_channel(old)
        self.assertEqual((False, {}), old.get_ctx_sweep_info(ctx))

    async def test_the_money_and_the_bytes(self):
        """what each side can spend (msat), and the txids of both commitments, at two feerates, as recorded"""
        got = []
        for seed, sent in ((0x65, False), (0x66, True)):
            a, b = self.new_pair(seed, sent=sent)
            src, dst = (a, b) if sent else (b, a)
            for rate in (1000, 2500):
                src.update_fee(rate, True)
                dst.update_fee(rate, False)
                force_state_transition(src, dst)
                self.offer(src, dst, preimage=bytes([rate % 251]) * 32, sat=300_000)
                force_state_transition(src, dst)
                got.append((a.available_to_spend(LOCAL), a.available_to_spend(REMOTE),
                            self.ctx_of(a).txid()[:16], self.ctx_of(b).txid()[:16]))
        self.assertEqual(self.RECORDED, got)

    RECORDED = [
        (100000, 697872000, '0891cf51b27cd131', 'b5b2d4477053f954'), (100000, 395240000, 'd77b1366433a0e20', '2d54632442a23319'),
        (695888000, 100000, '543bd22ebc90774c', '860bcc51f77d1d53'), (389850000, 100000, 'ae375b3e19a1ce5a', '9eddf38dbb7e0942')]


class TestTheFeerate(_Lone):
    """the opener pays, of each commitment: 1124 weight units with anchors, 724 without, and 172 for a payment"""

    RESERVE = 10_000
    NEEDED = 10_000 + 1124 + 660  # sat, at 1000 sat/kw

    def opener_with(self, seed: int, sat: int, *, us: bool):
        """(the opener's channel, the other side's): what the opener has, and a reserve that it must keep"""
        x, y = (self.alice, self.bob) if us else (self.bob, self.alice)
        chans = create_test_channels(alice_lnwallet=x, bob_lnwallet=y, random_seed=bytes([seed]) * 32, feerate=253,
                                     local_msat=sat * 1000, remote_msat=1_000_000_000)
        chans[0].config[REMOTE].reserve_sat = chans[1].config[LOCAL].reserve_sat = self.RESERVE
        return chans

    def raised(self, opener: Channel, other: Channel, rate: int) -> str:
        """the answers of both sides to a new feerate"""
        out = []
        for chan, from_us in ((opener, True), (other, False)):
            try:
                chan.update_fee(rate, from_us)
                out.append('taken')
            except Exception as e:
                self.assertIn('they cannot afford it', str(e))
                out.append('refused')
        self.assertEqual(1, len(set(out)))
        return out[0]

    async def test_the_last_sat(self):
        seed = 0x70
        for us in (True, False):
            for payment in (0, 50_000):
                needed = self.NEEDED + (172 if payment else 0)
                for missing, expected in ((1, 'refused'), (0, 'taken')):
                    seed += 1
                    with self.subTest(us=us, payment=payment, missing=missing):
                        opener, other = self.opener_with(seed, needed + payment - missing, us=us)
                        if payment:
                            with mock.patch.object(Channel, 'available_to_spend', return_value=payment * 1000):
                                self.offer(opener, other, preimage=SENT_1, sat=payment)
                            force_state_transition(opener, other)
                        self.assertEqual(expected, self.raised(opener, other, 1000))
                        self.assertEqual(expected == 'taken', opener.can_afford_feerate(1000))
                        if expected == 'taken':
                            force_state_transition(opener, other)
                            self.assertEqual([self.RESERVE] * 2, [
                                min(o.value for o in chan.get_latest_commitment(LOCAL).outputs() if o.value not in (330, payment))
                                for chan in (opener, other)])

    def already_below(self, seed: int, *, us: bool):
        """the version before has let the feerate go up to 1000 sat/kw without counting the anchors: 1 sat is missing. (without
        anchors: nothing is missing)"""
        opener, other = self.opener_with(seed, self.NEEDED - 1 if self.TEST_ANCHOR_CHANNELS else self.NEEDED, us=us)
        with mock.patch.object(Channel, '_left_after_update_fee', return_value=0, create=True):
            self.raised(opener, other, 1000)
        force_state_transition(opener, other)
        return opener, other

    ANSWERS = ['taken', 'refused', 'taken', 'refused']

    async def test_a_channel_that_is_already_below(self):
        """the same feerate and lower ones are taken, only a raise is refused, and one that goes back up too"""
        for seed, us in ((0x7a, True), (0x7b, False)):
            with self.subTest(us=us):
                opener, other = self.already_below(seed, us=us)
                self.assertEqual(self.ANSWERS, [self.raised(opener, other, rate) for rate in (1000, 1010, 900, 1000)])
                force_state_transition(opener, other)
                self.assertEqual([OPEN, OPEN], [opener.get_state(), other.get_state()])

    async def test_its_payments_are_as_before(self):
        """what each side can spend (msat, as each side sees it), at this feerate and at a lower one, as recorded. And a payment"""
        for seed, us in ((0x7d, True), (0x7e, False)):
            with self.subTest(us=us):
                opener, other = self.already_below(seed, us=us)
                got = []
                for rate in (1000, 900):
                    self.assertEqual('taken', self.raised(opener, other, rate))
                    force_state_transition(opener, other)
                    got.append([chan.available_to_spend(side) for chan in (opener, other) for side in (LOCAL, REMOTE)])
                self.assertEqual(self.SPENDABLE, got)
                sat = other.available_to_spend(LOCAL) // 1000
                before = opener.balance(LOCAL)
                htlc_id = self.offer(other, opener, preimage=SENT_1, sat=sat)
                force_state_transition(other, opener)
                opener.settle_htlc(SENT_1, htlc_id)
                other.receive_htlc_settle(SENT_1, htlc_id)
                force_state_transition(opener, other)
                self.assertEqual((sat * 1000, OPEN, OPEN), (opener.balance(LOCAL) - before, opener.get_state(), other.get_state()))

    SPENDABLE = [[0, 199999, 199999, 0], [0, 199999, 199999, 111400]]

    async def test_the_opening(self):
        """the first commitment has no payments: the opener pays 1124 sat at 1000 sat/kw, and the two anchors"""
        a, _b = self.pair(0x7c)
        refusal = "the funder's amount for the initial commitment transaction is not sufficient for full fee payment"
        needed = 1124 + 660 if a.has_anchors() else 724
        funding_sat = a.constraints.capacity

        def verdict(sat, *, us):
            confs = {}
            for side in (LOCAL, REMOTE):
                conf = a.config[side]
                conf = confs[side] = ChannelConfig(**{f: getattr(conf, f) for f in conf.__dataclass_fields__})
                conf.reserve_sat, conf.dust_limit_sat = 1000, 546
                conf.initial_msat = (sat if us == (side == LOCAL) else funding_sat - sat) * 1000
            try:
                ChannelConfig.cross_validate_params(
                    local_config=confs[LOCAL], remote_config=confs[REMOTE], funding_sat=funding_sat, is_local_initiator=us,
                    initial_feerate_per_kw=1000, config=self.alice.config,
                    peer_features=LnFeatures.OPTION_SUPPORT_LARGE_CHANNEL_OPT, channel_type=ChannelType(a.storage['channel_type']))
            except Exception as e:
                return str(e)
        for us in (True, False):
            with self.subTest(us=us):
                self.assertEqual([refusal, None], [verdict(sat, us=us) for sat in (needed - 1, needed)])


class TestRealLimits(_Lone):
    """a channel that could be opened. (without anchors, what the opener has to keep is above both dust limits)"""

    async def test_100_000_sat(self):
        """we have opened it, all that we can spend is in one payment, and the version before has raised the feerate from 1250 to
        3507 sat/kw, the most that it allowed: 100 000 - 1000 (the reserve) - 94 455 (the payment) = 4545 sat is the fee of 1296
        weight units. Without the 660 sat of the anchors 340 are left to us, less than both dust limits (546 and 354)"""
        for seed, whose in ((0xb0, 'ours'), (0xb1, 'theirs')):
            with self.subTest(whose=whose), self.up_to_date():
                a, b = create_test_channels(alice_lnwallet=self.alice, bob_lnwallet=self.bob, random_seed=bytes([seed]) * 32,
                                            feerate=1250, local_msat=100_000_000, remote_msat=0)
                for chan, us in ((a, LOCAL), (b, REMOTE)):
                    chan.config[us].dust_limit_sat, chan.config[-us].dust_limit_sat = 546, 354
                    chan.config[us].reserve_sat = chan.config[-us].reserve_sat = 1000
                ChannelConfig.cross_validate_params(
                    local_config=a.config[LOCAL], remote_config=a.config[REMOTE], funding_sat=100_000, is_local_initiator=True,
                    initial_feerate_per_kw=1250, config=self.alice.config, peer_features=LnFeatures(0),
                    channel_type=ChannelType(a.storage['channel_type']))
                self.assertEqual([94_455], self.offer_all(a, b, [SENT_1]))
                force_state_transition(a, b)
                # this version: 99 000 - 94 455 - 660 = 3885 sat
                self.assertEqual([True, False, False], [a.can_afford_feerate(rate) for rate in (2998, 2999, 3507)])
                with mock.patch.object(Channel, '_left_after_update_fee', return_value=0):
                    a.update_fee(3507, True)
                    b.update_fee(3507, False)
                force_state_transition(a, b)
                owner = a if whose == 'ours' else b
                ctx, ctn = self.ctx_of(owner), owner.get_latest_ctn(LOCAL)
                self.assertEqual([330, 330, 94_455], [o.value for o in ctx.outputs()])
                self.alice._channels.clear()
                self.alice._add_channel(a)
                names = ['local_anchor', 'offered-htlc'] if whose == 'ours' else ['remote_anchor', 'their_ctx_htlc_2']
                self.mined(ctx)
                self.mine_blocks(DEEP)
                self.assertEqual((CLOSED, names), (await self.watch(a, ctx), self.handed(ctx)))
                info = self.payment_of(a, ctx)
                self.assertEqual((94_455, CLTV, htlc_script(owner, ctn, SENT_1, offered=whose == 'ours')),
                                 (info.txin.value_sats(), info.our_cltv_abs, info.txin.witness_script))


class TestTheCommitmentOfTheNodeNoAnchors(TestTheCommitmentOfTheNode):
    TEST_ANCHOR_CHANNELS = False


class TestOurCommitmentNoAnchors(TestOurCommitment):
    TEST_ANCHOR_CHANNELS = False


class TestTheWatcherNoAnchors(TestTheWatcher):
    TEST_ANCHOR_CHANNELS = False


class TestWhatIsNotOneNoAnchors(TestWhatIsNotOne):
    TEST_ANCHOR_CHANNELS = False
    RECORDED = [
        (100000, 698932000, '66b15c87ba47b4b8', '1fdf3a937db6953b'), (100000, 396900000, '3b8febf7bbae2782', 'a2f445b6803e093e'),
        (697348000, 100000, '331088ff9712ef6d', '204d809e8fccee68'), (392510000, 100000, 'eb751cb0a1a6ee9f', 'a2ccc275ae7666bf')]


class TestTheFeerateNoAnchors(TestTheFeerate):
    TEST_ANCHOR_CHANNELS = False
    NEEDED = 10_000 + 724
    ANSWERS = ['taken', 'refused', 'taken', 'taken']
    SPENDABLE = [[0, 902999, 902999, 0], [0, 831999, 831999, 72400]]


class TestOurOwnRaise(_tr._TwoWallets):
    """we have opened the channel, and the fees of the chain go up: two wallets, a real connection"""

    FUNDING_SAT = 50_000  # the reserve is 546, so at most (50 000 - 546 - 660) / 1.124 = 43 411 sat/kw

    async def _after_fees(self, peer: Peer, sent: list, sat_per_kvb: int) -> list:
        """the feerates that we have sent, once the fees of the chain have changed"""
        sent.clear()
        estimates = self.alice_instance.network.fee_estimates
        for target in list(estimates.data):
            estimates.set_data(target, sat_per_kvb)
        util.trigger_callback('fee', estimates)
        for _ in range(20):
            await asyncio.sleep(0.05)
        return list(sent)

    async def test_a_feerate_that_we_cannot_afford(self):
        """nothing is sent, the connection stays, and the channel keeps its feerate; again at the next change. A feerate that
        we can afford is sent, once, and so is a lower one after it"""
        alice, chan, bob_chan, peer, _early = await self.opened()
        before = chan.get_latest_feerate(REMOTE)
        sent, send = [], Peer.send_message

        def send_message(p, name, **kw):
            if name == 'update_fee':
                sent.append((p.lnworker is alice.lnworker, kw['feerate_per_kw']))
            send(p, name, **kw)
        got = []
        with mock.patch.object(Peer, 'send_message', send_message):
            # the target is a quarter of the fee, and we add half of it: 60 000; 43 500 without the anchors it could pay
            for sat_per_kvb in (160_000, 116_000, 120_000):
                got.append((await self._after_fees(peer, sent, sat_per_kvb), peer.got_disconnected.is_set(), chan.get_next_feerate(REMOTE)))
            self.assertEqual([([], False, before)] * 3, got)
            self.assertIs(peer, alice.lnworker.lnpeermgr.get_peer_by_pubkey(peer.pubkey))
            for sat_per_kvb, rate in ((40_000, 15_000), (20_000, 7_500)):
                self.assertEqual([(True, rate)], await self._after_fees(peer, sent, sat_per_kvb))
                await self.wait_until(lambda: bob_chan.get_latest_feerate(LOCAL) == rate)
        self.assertEqual([OPEN, OPEN], [chan.get_state(), bob_chan.get_state()])
