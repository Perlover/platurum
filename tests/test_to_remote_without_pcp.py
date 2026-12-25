"""The remote force-closes with a commitment 2 or more states newer than ours, and we never got their per-commitment
point: to_remote still comes back to the wallet."""
import asyncio
import contextlib
import hashlib
import json
import logging
import os
import time
from unittest import mock

import electrum_ecc as ecc

from electrum import bitcoin, lnsweep, lnwatcher, stored_dict
from electrum.crypto import sha256
from electrum.lnchannel import Channel, ChannelBackup, ChannelState
from electrum.lnpeer import Peer
from electrum.lnsweep import SweepInfo, KeepWatchingTXO
from electrum.lnutil import LOCAL, REMOTE, UpdateAddHtlc
from electrum.storage import WalletStorage
from electrum.transaction import (
    PartialTransaction, PartialTxInput, PartialTxOutput, Transaction, TxOutpoint, tx_from_any)
from electrum.util import TxMinedInfo
from electrum.wallet import Abstract_Wallet, Wallet
from electrum.wallet_db import WalletDB

from . import ElectrumTestCase
from .lnhelpers import create_test_channels, find_free_port
from .test_lnchannel import force_state_transition
from .toyserver.testcase import ToyServerTestCase


OPEN, CLOSED, REDEEMED = ChannelState.OPEN, ChannelState.CLOSED, ChannelState.REDEEMED
DEEP = 30  # confirmations: more than the 20 that lnwatcher waits for
_real_new_way = lnsweep.sweep_their_ctx_without_pcp
PREIMAGE = b'\x51' * 32  # of the htlcs the remote offers: known to alice, and public


# recorded on d24c1c271, before to_remote was swept without the point: see TestTheKnownPathsAreAsBefore.shown
KNOWN_PATHS = {
    'ours': (True, [
        ('local_anchor', 0, 330, 4294967293, None, None, 'eae3f765d886d733'),
        ('our_ctx_to_local', 5, 499890532, 4, None, None, '62ef1cd789570837'),
        ('offered-htlc', 2, 100000, 1, 600500, 0, '8d748a3bfa9e350e'),
        ('received-htlc', 3, 200000, 1, 0, 600500, '7012768b801d8d62'),
    ]),
    'ours, 3 ahead of theirs': (True, [
        ('local_anchor', 0, 330, 4294967293, None, None, '4bc77b394f1fb022'),
        ('our_ctx_to_local', 6, 499989500, 4, None, None, '64374c96a0caf869'),
        ('received-htlc', 2, 30000, 1, 0, 600500, '2d7f2c502054671c'),
        ('received-htlc', 3, 30001, 1, 0, 600500, 'aaa2ccdd1f094c6c'),
        ('received-htlc', 4, 30002, 1, 0, 600500, '28a7f8d431c08a12'),
    ]),
    'theirs': (False, [
        ('remote_anchor', 1, 330, 4294967293, None, None, '5ba4307d172cee6a'),
        ('their_ctx_to_remote', 5, 499890532, 1, None, None, '96ade5919d4b0d48'),
        ('their_ctx_htlc_2', 2, 100000, 1, 600500, 0, '305c4dda96a77751'),
        ('their_ctx_htlc_3', 3, 200000, 1, 0, 600500, 'efd8dd5962f20458'),
    ]),
    'theirs, 4 ahead, proven': (False, [
        ('remote_anchor', 0, 330, 4294967293, None, None, 'ed5eb87adc49b5a9'),
        ('their_ctx_to_remote', 5, 499870532, 1, None, None, '33c3b7ef853ee15b'),
        ('their_ctx_htlc_2', 2, 100000, 1, 600500, 0, '2fad40f123f6ee30'),
        ('their_ctx_htlc_3', 3, 200000, 1, 0, 600500, '27a58c2bcc90a52b'),
    ]),
    'theirs, next': (False, [
        ('remote_anchor', 0, 330, 4294967293, None, None, 'a9b9b3029012b569'),
        ('their_ctx_to_remote', 6, 499839500, 1, None, None, '0406dd3c55ca5bb6'),
        ('their_ctx_htlc_2', 2, 50000, 1, 600500, 0, 'ff0e353200a1a58d'),
        ('their_ctx_htlc_3', 3, 100000, 1, 600500, 0, '05261acc461422ce'),
        ('their_ctx_htlc_4', 4, 200000, 1, 0, 600500, 'de6967e42d223334'),
    ]),
    'theirs, revoked': (False, [
        ('remote_anchor', 0, 330, 4294967293, None, None, '7c09b8c4d0bd14fe'),
        ('to_local_for_revoked_ctx', 4, 499800000, 4294967293, None, None, '01a0e84c38471bc9'),
        ('their_ctx_to_remote', 5, 499890532, 1, None, None, '4800dee81d2d3ad6'),
        ('their_ctx_htlc_2_for_revoked_ctx', 2, 100000, 4294967293, 0, 0, '63f5a8bd8c31cddd'),
        ('their_ctx_htlc_3_for_revoked_ctx', 3, 200000, 4294967293, 0, 600500, 'db9a6a9aa07b7478'),
    ]),
}


def _double_sha256(b: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(b).digest()).digest()


# --- our output, found without lnsweep: BOLT-03, "to_remote Output", option_anchors

def to_remote_script(chan: Channel) -> bytes:
    """<remotepubkey> OP_CHECKSIGVERIFY 1 OP_CHECKSEQUENCEVERIFY"""
    return b'\x21' + chan.config[LOCAL].payment_basepoint.pubkey + b'\xad\x51\xb2'


def to_remote_of(chan: Channel, ctx) -> str:
    (idx,) = [i for i, o in enumerate(ctx.outputs()) if o.scriptpubkey == b'\x00\x20' + sha256(to_remote_script(chan))]
    return f'{ctx.txid()}:{idx}'


def written_and_read(content: str, path: str) -> WalletDB:
    """a wallet file with this content: written to the disk, and read by the next start of the app"""
    WalletStorage(path).write(content)
    return WalletDB(WalletStorage(path).read(), storage=None, upgrade=False)


class _Closed(ElectrumTestCase):

    TESTNET = True

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.alice = self.create_mock_lnwallet(name='alice')
        self.bob = self.create_mock_lnwallet(name='bob')
        self.alice.save_preimage(sha256(PREIMAGE), PREIMAGE, mark_as_public=True)

    def pair(self, seed: int, **kw) -> tuple[Channel, Channel]:
        return create_test_channels(
            alice_lnwallet=self.alice, bob_lnwallet=self.bob, random_seed=bytes([seed]) * 32, **kw)

    @staticmethod
    def offer(src: Channel, dst: Channel, *, preimage: bytes, sat: int, cltv: int = 600_500) -> int:
        htlc = UpdateAddHtlc(payment_hash=sha256(preimage), amount_msat=sat * 1000, cltv_abs=cltv, timestamp=0)
        htlc_id = src.add_htlc(htlc).htlc_id
        dst.receive_htlc(htlc)
        return htlc_id

    def with_htlcs(self, a: Channel, b: Channel) -> None:
        """one htlc in each direction, in both commitments"""
        self.offer(a, b, preimage=b'\x41' * 32, sat=100_000)
        self.offer(b, a, preimage=PREIMAGE, sat=200_000)
        force_state_transition(a, b)
        force_state_transition(b, a)

    def pay(self, a: Channel, b: Channel, tag: int, sat: int = 10_000) -> None:
        """one payment a -> b, settled: the ctn of each side grows by 2"""
        preimage = bytes([tag]) * 32
        htlc_id = self.offer(a, b, preimage=preimage, sat=sat)
        force_state_transition(a, b)
        b.settle_htlc(preimage, htlc_id)
        a.receive_htlc_settle(preimage, htlc_id)
        force_state_transition(b, a)

    @staticmethod
    def ctx_of(chan: Channel):
        return tx_from_any(chan.force_close_tx().serialize())

    # --- the remote is ahead of the old copy of the channel, which is all that alice has

    def ahead(self, seed: int, *, htlcs: bool = False, payments: int = 2, **kw):
        """(alice's channel as in her old wallet file, bob's channel, alice's newest one)"""
        a, b = self.pair(seed, **kw)
        old, old_b = self.pair(seed, **kw)  # the same channel, from before the payments
        if htlcs:
            self.with_htlcs(a, b)
            self.with_htlcs(old, old_b)
        for i in range(payments):
            self.pay(a, b, 0x61 + i)
        self.alice._add_channel(old)
        return old, b, a

    def left_with(self, seed: int, sat: int):
        """as `ahead`, but bob funded the channel and pays its fees: `sat` is what alice has left in bob's newest ctx"""
        kw = dict(alice_lnwallet=self.bob, bob_lnwallet=self.alice, random_seed=bytes([seed]) * 32,
                  local_msat=1_000_000_000, remote_msat=100_000_000)
        b, a = create_test_channels(**kw)
        _, old = create_test_channels(**kw)
        self.pay(a, b, 0x61, sat=100_000 - sat - 1_000)
        self.pay(a, b, 0x62, sat=1_000)
        self.alice._add_channel(old)
        return old, b, a

    # --- the chain, as the wallet's address synchronizer knows it

    @property
    def adb(self):
        return self.alice.wallet.adb

    def mine_blocks(self, n: int) -> None:
        self.alice.network.blockchain()._height += n

    def in_mempool(self, tx) -> None:
        self.adb.add_transaction(tx, allow_unrelated=True)
        self.adb.add_unverified_or_unconfirmed_tx(tx.txid(), 0)

    def mined(self, tx) -> None:
        """in the block at the tip, verified"""
        self.adb.add_transaction(tx, allow_unrelated=True)
        self.adb.add_verified_tx(tx.txid(), TxMinedInfo(
            _height=self.adb.get_local_height(), timestamp=1, txpos=1, header_hash='00' * 32))

    def set_fees(self, sat_per_kvb: int) -> None:
        for target in list(self.alice.network.fee_estimates.data):
            self.alice.network.fee_estimates.set_data(target, sat_per_kvb)

    def up_to_date(self, value: bool = True):
        return mock.patch.object(self.adb, 'is_up_to_date', return_value=value)

    async def watch(self, chan, ctx) -> ChannelState:
        """one pass of lnwatcher over a closed channel. The funding tx of the test channels does not exist: its height is
        given here, the rest is what check_onchain_situation does"""
        keep_watching = await self.alice.lnwatcher.sweep_commitment_transaction(chan.funding_outpoint.to_str(), ctx)
        chan.update_onchain_state(
            funding_txid=chan.funding_outpoint.txid,
            funding_height=TxMinedInfo(_height=500_000, conf=1000, timestamp=1, txpos=1),
            closing_txid=ctx.txid(),
            closing_height=self.adb.get_tx_height(ctx.txid()),
            keep_watching=keep_watching)
        return chan.get_state()

    def in_the_wallet(self, chan: Channel) -> Channel:
        """the channel, kept in the wallet's db: those of create_test_channels have a dict of their own"""
        chan.storage['state'] = chan.get_state().name
        return self.alice.add_new_channel(chan)

    def all_restarted(self, chans: list[Channel]) -> list[Channel]:
        """the channels, as the next start of the app reads them from the wallet file"""
        (db,) = {id(chan.storage._db): chan.storage._db for chan in chans}.values()
        channels = written_and_read(db.dump(), os.path.join(self.unittest_base_path, 'wallet_file')).get_dict('channels')
        out = []
        for chan in chans:
            out.append(Channel(channels[chan.channel_id.hex()], lnworker=self.alice))
            self.alice._add_channel(out[-1])
        return out

    def restarted(self, chan: Channel) -> Channel:
        return self.all_restarted([chan])[0]

    async def broadcast_sweep(self):
        """what the wallet's batcher broadcasts now, or None"""
        queue = self.alice.network.tx_queue
        assert queue.empty()
        batch = self.alice.wallet.txbatcher.tx_batches.get('lnwatcher')
        if batch is None:
            return None
        await batch.run_iteration()
        return Transaction(queue.get_nowait().serialize_to_network()) if not queue.empty() else None

    @staticmethod
    def spend(txin: PartialTxInput) -> Transaction:
        """a tx that spends the input to nobody"""
        nobody = bitcoin.script_to_p2wsh(b'\x51')
        tx = PartialTransaction.from_io(
            [txin], [PartialTxOutput.from_address_and_value(nobody, txin.value_sats() - 300)], version=2, BIP69_sort=False)
        x = tx.inputs()[0]
        x.witness = x.make_witness(tx.sign_txin(0, x.privkey))
        return Transaction(tx.serialize())

    @staticmethod
    def names(infos) -> set[str]:
        return {info.name for info in (infos or {}).values()}

    def coop_close(self, a: Channel, b: Channel, their_script: bytes) -> Transaction:
        our_script = bitcoin.address_to_script(self.alice.wallet.get_receiving_address())
        states = a._state, b._state
        a._state = b._state = ChannelState.SHUTDOWN
        _sig, tx = a.make_closing_tx(our_script, their_script, fee_sat=1000)
        their_sig, their_tx = b.make_closing_tx(their_script, our_script, fee_sat=1000)
        a._state, b._state = states
        assert tx.txid() == their_tx.txid()
        tx.sign({a.keys.multisig_key.pubkey: a.keys.multisig_key.privkey})
        tx.add_signature_to_txin(txin_idx=0, signing_pubkey=b.keys.multisig_key.pubkey,
                                 sig=ecc.ecdsa_der_sig_from_ecdsa_sig64(their_sig) + b'\x01')
        assert tx.is_complete()
        return Transaction(tx.serialize())

    def warnings(self):
        return _Warnings()


class _Warnings:
    """the warnings that channels log meanwhile, through their real loggers"""

    def __enter__(self) -> list[str]:
        self.lines = []
        lines = self.lines
        # a logger lives as long as the process, and so does what it logs "only once": another cell may have a channel of
        # the same name, and would hide the line from this one
        for name, logger in list(logging.getLogger('electrum').manager.loggerDict.items()):
            if 'lnchannel' in name and isinstance(logger, logging.Logger):
                logger.msg_hashes_seen.clear()

        class H(logging.Handler):
            def emit(self, record):
                if record.levelno == logging.WARNING and 'lnchannel' in record.name:
                    lines.append(record.getMessage())
        self.handler = H(level=logging.WARNING)
        logging.getLogger('electrum').addHandler(self.handler)
        return lines

    def __exit__(self, *exc):
        logging.getLogger('electrum').removeHandler(self.handler)


class TestTheKnownPathsAreAsBefore(_Closed):

    @staticmethod
    def shown(ctx, infos) -> list[tuple]:
        """per input, in the order they are handed to the batcher: name, output, sat, nsequence, locktimes, and one digest
        of the rest (the prevout, the script, the witness of an empty signature, the key, the first-stage txout)"""
        out = []
        for prevout, info in infos.items():
            if not isinstance(info, SweepInfo):
                out.append((info.name, prevout.split(':')[1], info.until_height))
                continue
            txin = info.txin
            assert prevout == txin.prevout.to_str()
            rest = [prevout, txin.witness_script.hex(), txin.make_witness(b'').hex(), txin.privkey.hex(),
                    info.txout.serialize_to_network().hex() if info.txout else '', info.can_be_contested, info.dust_override]
            out.append((info.name, txin.prevout.out_idx, txin.value_sats(), txin.nsequence, info.our_cltv_abs,
                        info.their_cltv_abs, hashlib.sha256(repr(rest).encode()).hexdigest()[:16]))
        return out

    def scenes(self) -> dict:
        """name -> (alice's channel, the commitment that closed it)"""
        out = {}
        a, b = self.pair(0x21)
        self.with_htlcs(a, b)
        out['ours'] = a, self.ctx_of(a)

        a, b = self.pair(0x22)
        self.with_htlcs(a, b)
        assert b.get_latest_ctn(LOCAL) == a.get_oldest_unrevoked_ctn(REMOTE)
        out['theirs'] = a, self.ctx_of(b)

        a, b = self.pair(0x23)
        self.with_htlcs(a, b)
        self.offer(a, b, preimage=b'\x42' * 32, sat=50_000)
        b.receive_new_commitment(*a.sign_next_commitment())  # bob has not revoked the one before it
        assert b.get_latest_ctn(LOCAL) == a.get_oldest_unrevoked_ctn(REMOTE) + 1
        out['theirs, next'] = a, self.ctx_of(b)

        a, b = self.pair(0x24)
        self.with_htlcs(a, b)
        revoked = self.ctx_of(b)
        self.pay(a, b, 0x31)
        out['theirs, revoked'] = a, revoked

        a, b = self.pair(0x25)
        a0, b0 = self.pair(0x25)  # the same channel, from before the two payments
        for x, y in ((a, b), (a0, b0)):
            self.with_htlcs(x, y)
        self.pay(a, b, 0x32)
        self.pay(a, b, 0x33)
        ctn = b.get_latest_ctn(LOCAL)
        assert ctn == a0.get_oldest_unrevoked_ctn(REMOTE) + 4
        a0.set_data_loss_protect_remote_pcp(ctn, b.keys.per_commitment_point(ctn))
        out['theirs, 4 ahead, proven'] = a0, self.ctx_of(b)

        a, b = self.pair(0x26)
        for i in range(3):  # bob alone has something to commit: our ctn runs ahead of his
            self.offer(b, a, preimage=PREIMAGE, sat=30_000 + i)
            a.receive_new_commitment(*b.sign_next_commitment())
            b.receive_revocation(a.revoke_current_commitment())
        assert a.get_latest_ctn(LOCAL) == a.get_oldest_unrevoked_ctn(REMOTE) + 3
        out['ours, 3 ahead of theirs'] = a, self.ctx_of(a)
        return out

    async def test_the_inputs(self):
        got = {}
        for name, (chan, ctx) in self.scenes().items():
            is_local, infos = chan.get_ctx_sweep_info(ctx)
            got[name] = is_local, self.shown(ctx, infos)
        self.maxDiff = None
        self.assertEqual(KNOWN_PATHS, got)

    async def test_they_do_not_go_the_new_way_and_say_nothing(self):
        got = {}
        for name, (chan, ctx) in self.scenes().items():
            self.alice._add_channel(chan)
            returned = []
            with self.warnings() as lines, mock.patch.object(
                    lnsweep, 'sweep_their_ctx_without_pcp',
                    lambda **kw: returned.append(_real_new_way(**kw)) or returned[-1]):
                await self.alice.lnwatcher.sweep_commitment_transaction(chan.funding_outpoint.to_str(), ctx)
            got[name] = returned, lines
        self.assertEqual({
            'ours': ([], []),
            'theirs': ([], []),
            'theirs, next': ([], []),
            'theirs, revoked': ([], []),
            'theirs, 4 ahead, proven': ([], []),
            'ours, 3 ahead of theirs': ([None], []),  # asked, as their numbers do not reach ours: nothing found
        }, got)


class TestToRemoteComesBack(_Closed):

    async def test_from_the_close_to_redeemed(self):
        old, bob_chan, _new = self.ahead(0x31)
        ctx = self.ctx_of(bob_chan)
        self.assertEqual((4, 0), (bob_chan.get_latest_ctn(LOCAL), old.get_oldest_unrevoked_ctn(REMOTE)))
        self.assertIsNone(old.get_data_loss_protect_remote_pcp(4))
        ours = to_remote_of(old, ctx)
        # 5 BTC, minus two payments, the fee of the ctx (1124 weight units at 6000 sat/kw) and both anchors: she funded it
        self.assertEqual(500_000_000 - 2 * 10_000 - 6_744 - 2 * 330, ctx.outputs()[int(ours.split(':')[1])].value)
        states = []
        with self.up_to_date():
            self.in_mempool(ctx)
            states.append(await self.watch(old, ctx))
            self.mined(ctx)
            states.append(await self.watch(old, ctx))
            sweep = await self.broadcast_sweep()
            self.assertEqual([ours], [txin.prevout.to_str() for txin in sweep.inputs()])
            self.assertEqual({True}, {self.alice.wallet.is_mine(o.address) for o in sweep.outputs()})
            self.mine_blocks(DEEP)  # the ctx is deep, the sweep is in the mempool
            self.in_mempool(sweep)
            states.append(await self.watch(old, ctx))
            self.mined(sweep)
            states.append(await self.watch(old, ctx))
            self.mine_blocks(DEEP)
            states.append(await self.watch(old, ctx))
        self.assertEqual([OPEN, CLOSED, CLOSED, CLOSED, REDEEMED], states)

    async def test_the_sweep_is_signed_with_our_key(self):
        old, bob_chan, _new = self.ahead(0x32)
        ctx = self.ctx_of(bob_chan)
        self.mined(ctx)
        await self.watch(old, ctx)
        sweep = await self.broadcast_sweep()
        (txin,) = sweep.inputs()
        sig, script = txin.witness_elements()
        self.assertEqual(to_remote_script(old), script)
        self.assertEqual((1, 2), (txin.nsequence, sweep.version))  # CSV 1
        value = ctx.outputs()[txin.prevout.out_idx].value
        # BIP-143, by hand
        prevout = bytes.fromhex(ctx.txid())[::-1] + txin.prevout.out_idx.to_bytes(4, 'little')
        sequence = (1).to_bytes(4, 'little')
        outputs = b''.join(o.value.to_bytes(8, 'little') + bytes([len(o.scriptpubkey)]) + o.scriptpubkey
                           for o in sweep.outputs())
        digest = _double_sha256(
            (2).to_bytes(4, 'little') + _double_sha256(prevout) + _double_sha256(sequence) + prevout + bytes([len(script)]) + script
            + value.to_bytes(8, 'little') + sequence + _double_sha256(outputs) + sweep.locktime.to_bytes(4, 'little')
            + (1).to_bytes(4, 'little'))
        self.assertEqual(1, sig[-1])  # SIGHASH_ALL
        pubkey = ecc.ECPubkey(old.config[LOCAL].payment_basepoint.pubkey)
        self.assertTrue(pubkey.ecdsa_verify(ecc.ecdsa_sig64_from_der_sig(sig[:-1]), digest))

    async def test_the_outputs_are_handed_over_as_on_the_known_way(self):
        """her newest channel knows the point of this ctx: the same ctx, swept on the known way"""
        old, bob_chan, new = self.ahead(0x36)
        ctx = self.ctx_of(bob_chan)
        infos = old.get_ctx_sweep_info(ctx)[1]
        self.assertEqual({
            # our anchor is worth less than any fee: it is there to pay for the ctx
            'remote_anchor': dict(sat=330, nsequence=0xfffffffd, cltv=(None, None), contested=False, dust_override=True),
            'their_ctx_to_remote': dict(
                sat=499_972_596, nsequence=1, cltv=(None, None), contested=False, dust_override=False),
        }, {i.name: dict(sat=i.txin.value_sats(), nsequence=i.txin.nsequence, cltv=(i.our_cltv_abs, i.their_cltv_abs),
                         contested=i.can_be_contested, dust_override=i.dust_override) for i in infos.values()})
        shown = TestTheKnownPathsAreAsBefore.shown
        self.assertEqual(shown(ctx, new.get_ctx_sweep_info(ctx)[1]), shown(ctx, infos))

    async def test_it_waits_for_lower_fees_rather_than_be_swept_at_a_loss(self):
        """our part is worth less than its sweep costs now, and the wallet has a coin that could pay the difference"""
        old, bob_chan, _new = self.left_with(0x37, sat=3_000)
        ctx = self.ctx_of(bob_chan)
        ours = to_remote_of(old, ctx)
        nobodys = PartialTxInput(prevout=TxOutpoint(txid=b'\x01' * 32, out_idx=0))
        nobodys._trusted_value_sats, nobodys.script_sig, nobodys.witness = 1_001_000, b'', b'\x01\x01\x01'
        address = self.alice.wallet.get_receiving_address()
        self.mined(Transaction(PartialTransaction.from_io(
            [nobodys], [PartialTxOutput.from_address_and_value(address, 1_000_000)]).serialize()))
        self.assertEqual([1_000_000], [coin.value_sats() for coin in self.alice.wallet.get_spendable_coins()])
        self.mined(ctx)
        got = {}
        with self.up_to_date():
            for sat_per_vb in (50, 1):
                self.set_fees(1000 * sat_per_vb)
                state = await self.watch(old, ctx)
                sweep = await self.broadcast_sweep()
                got[sat_per_vb] = state, sweep and ours in [txin.prevout.to_str() for txin in sweep.inputs()]
        self.assertEqual({50: (CLOSED, None), 1: (CLOSED, True)}, got)

    async def test_they_proved_one_ctx_and_published_the_next(self):
        old, bob_chan, new = self.ahead(0x33)
        old.set_data_loss_protect_remote_pcp(4, bob_chan.keys.per_commitment_point(4))
        self.offer(new, bob_chan, preimage=b'\x43' * 32, sat=50_000)
        bob_chan.receive_new_commitment(*new.sign_next_commitment())
        self.assertEqual(5, bob_chan.get_latest_ctn(LOCAL))
        is_local, infos = old.get_ctx_sweep_info(self.ctx_of(bob_chan))
        self.assertEqual((False, {'remote_anchor', 'their_ctx_to_remote'}), (is_local, self.names(infos)))

    async def test_htlcs_are_not_claimed_and_not_hidden(self):
        old, bob_chan, _new = self.ahead(0x34, htlcs=True)
        ctx = self.ctx_of(bob_chan)
        ours = to_remote_of(old, ctx)
        bobs_own = max(o.value for i, o in enumerate(ctx.outputs()) if i != int(ours.split(':')[1]))
        self.mined(ctx)
        with self.warnings() as lines, self.up_to_date():
            await self.watch(old, ctx)
            self.assertEqual({'remote_anchor', 'their_ctx_to_remote'}, self.names(old.get_ctx_sweep_info(ctx)[1]))
            sweep = await self.broadcast_sweep()
            self.mine_blocks(1)
            self.mined(sweep)
            states = [await self.watch(old, ctx)]
            self.mine_blocks(DEEP)
            states.append(await self.watch(old, ctx))
        self.assertEqual([CLOSED, REDEEMED], states)
        others = [f'{i}: {o.value} sat' for i, o in enumerate(ctx.outputs()) if o.value in (100_000, 200_000, bobs_own)]
        self.assertEqual(3, len(others))
        self.assertEqual([
            f"closed by a commitment tx with ctn={bob_chan.get_latest_ctn(LOCAL)}, for which we do not know the "
            f"per-commitment point of the remote. our to_remote output can be swept. cannot claim any of the other "
            f"outputs, there might be HTLCs among them: {others}"], lines)  # in three passes, once

    async def test_nothing_of_ours_is_there(self):
        old, bob_chan, _new = self.left_with(0x35, sat=199)  # below bob's dust limit of 200: trimmed
        ctx = self.ctx_of(bob_chan)
        self.mined(ctx)
        self.mine_blocks(DEEP)
        with self.warnings() as lines, self.up_to_date():
            state = await self.watch(old, ctx)
        self.assertEqual((REDEEMED, {}), (state, old.get_ctx_sweep_info(ctx)[1]))
        self.assertEqual(1, len(lines))
        self.assertIn('ctn=4', lines[0])
        self.assertIn('our to_remote output not there', lines[0])


class TestCollaborativeClose(_Closed):

    async def test_it_is_not_taken_for_a_forced_one(self):
        """also if their address in it is the address of our to_remote output: they choose it"""
        got = {}
        for name, seed in (('theirs', 0x41), ('our to_remote', 0x42)):
            a, b = self.pair(seed)
            self.alice._add_channel(a)
            script = b'\x00\x20' + (sha256(to_remote_script(a)) if name == 'our to_remote' else b'\x07' * 32)
            ctx = self.coop_close(a, b, script)
            self.assertIn(script, [o.scriptpubkey for o in ctx.outputs()])
            self.mined(ctx)
            with self.warnings() as lines, self.up_to_date():
                states = [await self.watch(a, ctx)]
                self.mine_blocks(DEEP)
                states.append(await self.watch(a, ctx))
            got[name] = a.get_ctx_sweep_info(ctx), a._who_closed, states, lines
        expected = (False, {}), 0, [CLOSED, REDEEMED], []
        self.assertEqual({'theirs': expected, 'our to_remote': expected}, got)


class TestThePointSurvivesARestart(_Closed):

    async def test_it_is_found_after_the_wallet_file_is_read_again(self):
        old, bob_chan, _new = self.ahead(0x51, htlcs=True)
        chan = self.alice.add_new_channel(old)
        ctx, ctn = self.ctx_of(bob_chan), bob_chan.get_latest_ctn(LOCAL)
        chan.set_onion_key(7, b'\x07' * 32)
        point = bob_chan.keys.per_commitment_point(ctn)
        chan.set_data_loss_protect_remote_pcp(ctn, point)
        idx_of = {o.value: i for i, o in enumerate(ctx.outputs())}
        expected = {'remote_anchor', 'their_ctx_to_remote',
                    f'their_ctx_htlc_{idx_of[100_000]}', f'their_ctx_htlc_{idx_of[200_000]}'}
        self.assertEqual(expected, self.names(chan.get_ctx_sweep_info(ctx)[1]))

        wallet_str = self.alice.db.dump()
        chan_id = chan.channel_id.hex()
        # the keys of a json object are strings: this is also what an older version wrote
        self.assertEqual({str(ctn): point.hex()},
                         json.loads(wallet_str)['channels'][chan_id]['data_loss_protect_remote_pcp'])
        db = WalletDB(wallet_str, storage=None, upgrade=False)
        chan = Channel(db.get_dict('channels')[chan_id], lnworker=self.alice)
        self.assertEqual({7: b'\x07' * 32}, chan.onion_keys)
        self.assertEqual(point, chan.get_data_loss_protect_remote_pcp(ctn))
        self.assertEqual(expected, self.names(chan.get_ctx_sweep_info(ctx)[1]))


class TestWithoutAnchors(_Closed):

    TEST_ANCHOR_CHANNELS = False

    async def test_to_remote_is_an_address_of_the_wallet(self):
        old, bob_chan, _new = self.ahead(0x61)
        ctx = self.ctx_of(bob_chan)
        address = bitcoin.pubkey_to_address('p2wpkh', old.config[LOCAL].payment_basepoint.pubkey.hex())
        self.assertEqual(1, len(ctx.get_output_idxs_from_address(address)))
        self.assertTrue(self.alice.wallet.is_mine(address))
        self.mined(ctx)
        self.mine_blocks(DEEP)
        with self.warnings() as lines, self.up_to_date():
            state = await self.watch(old, ctx)
        self.assertEqual((REDEEMED, {}, None),
                         (state, old.get_ctx_sweep_info(ctx)[1], await self.broadcast_sweep()))
        self.assertEqual(1, len(lines))
        self.assertIn('our to_remote output is an address of the wallet', lines[0])


class TestRedeemedChannels(_Closed):
    """channels that older versions marked REDEEMED while our output was still there"""

    @contextlib.contextmanager
    def older_version(self):
        """without the point it sweeps nothing, and once it has read its file, the keys of the stored points are strings"""
        keys = dict(stored_dict.registered_keys['channels']['*'])
        keys.pop('data_loss_protect_remote_pcp', None)
        with mock.patch.object(lnsweep, 'sweep_their_ctx_without_pcp', lambda **kw: None), \
                mock.patch.dict(stored_dict.registered_keys['channels'], {'*': keys}):
            yield

    async def redeemed(self, chan, ctx, *, proof: tuple[int, bytes] = None) -> Channel:
        """the state an older version leaves: it reads its wallet file, watches the closed channel, and is then updated.
        proof: the ctn and the point that the remote had sent to it"""
        chan = self.in_the_wallet(chan)
        if proof:
            chan.set_data_loss_protect_remote_pcp(*proof)
        self.mined(ctx)
        with self.older_version(), self.up_to_date():
            chan = self.restarted(chan)
            if proof:
                self.assertIsNone(chan.get_data_loss_protect_remote_pcp(proof[0]))
            first = await self.watch(chan, ctx)
            self.mine_blocks(DEEP)
            self.assertEqual((CLOSED, REDEEMED), (first, await self.watch(chan, ctx)))
        return self.restarted(chan)

    async def test_the_channel_is_reopened_until_its_money_is_back(self):
        old, bob_chan, _new = self.ahead(0x71)
        ctx = self.ctx_of(bob_chan)
        chan = await self.redeemed(old, ctx)
        self.assertEqual((REDEEMED, True), (chan.get_state(), chan.can_be_deleted()))
        with self.up_to_date():
            self.assertEqual((CLOSED, False), (await self.watch(chan, ctx), chan.can_be_deleted()))
            sweep = await self.broadcast_sweep()
            self.assertEqual([to_remote_of(old, ctx)], [txin.prevout.to_str() for txin in sweep.inputs()])
            chan = self.restarted(chan)
            self.assertEqual(CLOSED, chan.get_state())  # stored
            self.mined(sweep)
            self.mine_blocks(DEEP)
            self.assertEqual((REDEEMED, True), (await self.watch(chan, ctx), chan.can_be_deleted()))
            chan = self.restarted(chan)
            with mock.patch.object(chan, 'set_state') as set_state:
                self.assertEqual(REDEEMED, await self.watch(chan, ctx))
            set_state.assert_not_called()

    async def _state_after(self, seed: int, *, sat: int = None, up_to_date=True, before=lambda chan, ctx: None):
        """an old REDEEMED channel, one change of the facts, one pass"""
        old, bob_chan, _new = self.ahead(seed) if sat is None else self.left_with(seed, sat)
        ctx = self.ctx_of(bob_chan)
        chan = await self.redeemed(old, ctx)
        before(chan, ctx)
        with self.up_to_date(up_to_date):
            return await self.watch(chan, ctx)

    def _spent(self, how):
        def before(chan, ctx):
            info = next(i for i in chan.get_ctx_sweep_info(ctx)[1].values() if i.name == 'their_ctx_to_remote')
            how(self.spend(info.txin))
        return before

    async def test_only_if(self):
        """each row changes one fact; all others are as in the first one"""
        def reorged(chan, ctx):
            self.adb.db.remove_verified_tx(ctx.txid())
            self.adb.add_unverified_or_unconfirmed_tx(ctx.txid(), 0)
        self.set_fees(1000)
        got = {
            'control': await self._state_after(0x81),
            'not up to date': await self._state_after(0x82, up_to_date=False),
            'the ctx is in the mempool': await self._state_after(0x83, before=reorged),
            'spent, in the mempool': await self._state_after(0x84, before=self._spent(self.in_mempool)),
            'spent, mined': await self._state_after(0x85, before=self._spent(self.mined)),
            # 111 vbytes at 1 sat/vb leave 546 sat, the dust limit, of 657
            '657 sat': await self._state_after(0x86, sat=657),
            '658 sat': await self._state_after(0x87, sat=658),
        }
        self.assertEqual({
            'control': CLOSED,
            'not up to date': REDEEMED,
            'the ctx is in the mempool': REDEEMED,
            'spent, in the mempool': CLOSED,
            'spent, mined': REDEEMED,
            '657 sat': REDEEMED,
            '658 sat': CLOSED,
        }, got)

    async def _proven(self, seed: int):
        """an old REDEEMED channel with htlcs, whose point was stored by the older version"""
        old, bob_chan, _new = self.ahead(seed, htlcs=True)
        ctx, ctn = self.ctx_of(bob_chan), bob_chan.get_latest_ctn(LOCAL)
        point = bob_chan.keys.per_commitment_point(ctn)
        chan = await self.redeemed(old, ctx, proof=(ctn, point))
        self.assertEqual(point, chan.get_data_loss_protect_remote_pcp(ctn))
        return chan, ctx

    async def test_a_point_that_an_older_version_stored(self):
        """the htlcs come back too"""
        chan, ctx = await self._proven(0x72)
        idx_of = {o.value: i for i, o in enumerate(ctx.outputs())}
        with self.warnings() as lines, self.up_to_date():
            state = await self.watch(chan, ctx)
        batches = self.alice.wallet.txbatcher.tx_batches.values()
        handed_over = {info.name for batch in batches for info in batch.batch_inputs.values()}
        self.assertEqual((CLOSED, {
            'remote_anchor', 'their_ctx_to_remote',
            f'their_ctx_htlc_{idx_of[100_000]}', f'their_ctx_htlc_{idx_of[200_000]}',
        }, []), (state, handed_over, lines))

    async def test_an_htlc_counts_as_well(self):
        """which of our outputs are spent (and mined) -> the state after one pass"""
        got = {}
        for seed, spent in enumerate((('to_remote',), ('to_remote', 100_000), ('to_remote', 200_000),
                                      ('to_remote', 100_000, 200_000)), start=0x73):
            chan, ctx = await self._proven(seed)
            for info in chan.get_ctx_sweep_info(ctx)[1].values():
                if ('to_remote' if info.name == 'their_ctx_to_remote' else info.txin.value_sats()) in spent:
                    self.mined(self.spend(info.txin))
            with self.up_to_date():
                got[spent] = await self.watch(chan, ctx)
        self.assertEqual({
            ('to_remote',): CLOSED,
            ('to_remote', 100_000): CLOSED,
            ('to_remote', 200_000): CLOSED,
            ('to_remote', 100_000, 200_000): REDEEMED,
        }, got)

    async def _swept_although(self, seed: int, failure) -> None:
        old, bob_chan, _new = self.ahead(seed)
        ctx = self.ctx_of(bob_chan)
        chan = await self.redeemed(old, ctx)
        with self.up_to_date(), failure, self.assertRaises(OSError):
            await self.alice.lnwatcher.sweep_commitment_transaction(chan.funding_outpoint.to_str(), ctx)
        sweep = await self.broadcast_sweep()
        self.assertEqual([to_remote_of(old, ctx)], [txin.prevout.to_str() for txin in sweep.inputs()] if sweep else [])

    async def test_it_is_swept_even_if_the_state_cannot_be_saved(self):
        await self._swept_although(
            0x78, mock.patch.object(self.alice.wallet, 'save_db', side_effect=OSError('disk full')))

    async def test_it_is_swept_even_if_the_log_line_fails(self):
        await self._swept_although(
            0x79, mock.patch.object(lnwatcher, 'describe_ctx_without_pcp', side_effect=OSError('any')))

    async def test_not_for_an_anchor_or_an_htlc_that_we_only_watch(self):
        """our balance is trimmed, and bob's htlc is not ours without its preimage"""
        kw = dict(alice_lnwallet=self.bob, bob_lnwallet=self.alice, random_seed=b'\x88' * 32,
                  local_msat=1_000_000_000, remote_msat=100_000)
        b, a = create_test_channels(**kw)
        self.offer(b, a, preimage=b'\x44' * 32, sat=50_000)
        force_state_transition(b, a)
        self.alice._add_channel(a)
        ctx = self.ctx_of(b)
        infos = a.get_ctx_sweep_info(ctx)[1]
        self.assertEqual([('remote_anchor', SweepInfo), ('_preimage_not_public', KeepWatchingTXO)],
                         [(i.name if isinstance(i, SweepInfo) else i.name[-20:], type(i)) for i in infos.values()])
        self.mined(ctx)
        self.mine_blocks(600)  # past the cltv of the htlc
        a._state = CLOSED
        with self.up_to_date():
            self.assertEqual([REDEEMED, REDEEMED], [await self.watch(a, ctx), await self.watch(a, ctx)])

    async def test_not_for_our_own_ctx(self):
        a, _b = self.pair(0x89)
        self.alice._add_channel(a)
        ctx = self.ctx_of(a)
        self.mined(ctx)
        self.mine_blocks(DEEP)
        a._state = REDEEMED
        is_local, infos = a.get_ctx_sweep_info(ctx)
        self.assertEqual((True, {'local_anchor', 'our_ctx_to_local'}), (is_local, self.names(infos)))
        self.assertGreater(next(i for i in infos.values() if not i.is_anchor()).txin.value_sats(), 658)
        with self.up_to_date():
            self.assertEqual(REDEEMED, await self.watch(a, ctx))

    async def test_not_for_a_backup(self):
        old, bob_chan, _new = self.ahead(0x8a)
        ctx = self.ctx_of(bob_chan)
        backup = ChannelBackup(self.alice.create_channel_backup(old.channel_id), lnworker=self.alice)
        self.alice._channels.clear()
        self.alice._channel_backups[backup.channel_id] = backup
        backup.get_funding_tx = lambda: ctx  # only has to be there
        backup._state = REDEEMED
        self.mined(ctx)
        self.mine_blocks(DEEP)
        is_local, infos = backup.get_ctx_sweep_info(ctx)
        self.assertEqual((False, {'remote_anchor', 'their_ctx_to_remote_backup'}), (is_local, self.names(infos)))
        with self.warnings() as lines, self.up_to_date():
            await self.alice.lnwatcher.sweep_commitment_transaction(backup.funding_outpoint.to_str(), ctx)
        self.assertEqual((REDEEMED, []), (backup.get_state(), lines))

    async def _ordinary_closes(self, n: int):
        """n channels of each kind, REDEEMED by the passes of the watcher: [(kind, channel, closing tx)]"""
        out = []
        seed = 0
        for kind in ('collaborative', 'ours', 'theirs', 'theirs, revoked'):
            for _ in range(n):
                seed += 1
                a, b = create_test_channels(alice_lnwallet=self.alice, bob_lnwallet=self.bob,
                                            random_seed=b'\x90' * 30 + seed.to_bytes(2, 'big'))
                self.alice._add_channel(a)
                if kind == 'collaborative':
                    ctx = self.coop_close(a, b, b'\x00\x20' + b'\x07' * 32)
                elif kind == 'ours':
                    ctx = self.ctx_of(a)
                else:
                    ctx = self.ctx_of(b)
                if kind == 'theirs, revoked':
                    bobs = next(i for i in b.create_sweeptxs_for_our_ctx(ctx).values() if i.name == 'our_ctx_to_local')
                    self.pay(a, b, 0x62)
                self.mined(ctx)
                for info in a.get_ctx_sweep_info(ctx)[1].values():
                    if info.is_anchor():
                        continue  # nobody spends it
                    txin = bobs.txin if info.name == 'to_local_for_revoked_ctx' else info.txin  # bob was faster
                    self.mined(self.spend(txin))
                out.append((kind, self.in_the_wallet(a), ctx))
        self.mine_blocks(DEEP)
        with self.up_to_date():
            for _kind, chan, ctx in out:
                self.assertEqual((OPEN, REDEEMED), (chan.get_state(), await self.watch(chan, ctx)))
        again = self.all_restarted([chan for _kind, chan, _ctx in out])
        return [(kind, chan, ctx) for (kind, _chan, ctx), chan in zip(out, again)]

    async def test_many_ordinary_ones_are_left_alone(self):
        n = 75
        closed = await self._ordinary_closes(n)
        self.assertEqual(4 * n, len(closed))
        saved, keys = [], {}
        real_key = Channel.get_payment_basepoint_privkey
        kind = None
        def counted(chan):
            keys[kind] = keys.get(kind, 0) + 1
            return real_key(chan)
        t0 = time.perf_counter()
        with mock.patch.object(self.alice, 'save_channel', saved.append), \
                mock.patch.object(Channel, 'get_payment_basepoint_privkey', counted), self.up_to_date():
            for kind, chan, ctx in closed:
                await self.watch(chan, ctx)
        print(f'MEASURED: a pass over {4 * n} redeemed channels: {1000 * (time.perf_counter() - t0):.0f} ms')
        self.assertEqual({REDEEMED}, {chan.get_state() for _kind, chan, _ctx in closed})
        self.assertEqual([], saved)
        self.assertNotIn('collaborative', keys)
        self.assertEqual(n, keys['theirs'])  # the counter counts: the known path needs the key too


class _TwoWallets(ToyServerTestCase):
    """alice and bob: two wallets, a real opening over a real transport, a toy server with a chain"""

    FUNDING_SAT = 5_000_000

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.alice_instance = await self.create_instance('alice')
        bob_instance = await self.create_instance('bob')
        bob_instance.config.LIGHTNING_LISTEN = f'127.0.0.1:{find_free_port()}'
        self.bob = self.create_wallet('bob', instance=bob_instance, gap_limit=10, gap_limit_for_change=10)
        await self.wait_until(lambda: self.bob.lnworker.lnpeermgr.listen_server is not None)

    def create_config(self, name=None):
        config = super().create_config(name)
        config.LIGHTNING_USE_RECOVERABLE_CHANNELS = False
        return config

    async def connected(self, alice: Abstract_Wallet) -> Peer:
        bob_id = self.bob.lnworker.node_keypair.pubkey
        peer = await alice.lnworker.lnpeermgr.add_peer(f'{bob_id.hex()}@{self.bob.config.LIGHTNING_LISTEN}')
        await peer.initialized
        return peer

    async def opened(self):
        """(alice, her channel, bob's, her connection, her wallet file as it was while the channel was opening).
        The channel is open, and both sides are at ctn 1: alice's wallet updated the fee by itself, nobody paid"""
        alice = self.create_wallet('alice', instance=self.alice_instance, gap_limit=10, gap_limit_for_change=10)
        await self.pay_to_address(alice.get_receiving_address(), bitcoin.COIN)
        await self.mine_blocks(1)
        peer = await self.connected(alice)
        chan, _funding_tx = await alice.lnworker.open_channel_with_peer(peer, self.FUNDING_SAT, password=None)
        early = alice.db.dump()
        await self.mine_blocks(chan.funding_txn_minimum_depth() + 1)
        bob_chan = self.bob.lnworker.get_channel_by_id(chan.channel_id)
        await self.wait_until(lambda: chan.is_open() and bob_chan.is_open())
        peer.maybe_update_fee(chan)  # does nothing if it was done when the channel became open
        await self.both_at(chan, bob_chan, 1)
        return alice, chan, bob_chan, peer, early

    async def both_at(self, chan: Channel, bob_chan: Channel, ctn: int) -> None:
        await self.wait_until(lambda: {ctn} == {
            c.get_latest_ctn(side) for c in (chan, bob_chan) for side in (LOCAL, REMOTE)} | {
            c.get_oldest_unrevoked_ctn(side) for c in (chan, bob_chan) for side in (LOCAL, REMOTE)})

    async def closed_app(self, alice: Abstract_Wallet) -> None:
        """alice's app is closed, and bob knows that she is away"""
        alice_id = alice.lnworker.node_keypair.pubkey
        await self.stop_wallet(alice)
        await self.wait_until(lambda: self.bob.lnworker.lnpeermgr.get_peer_by_pubkey(alice_id) is None)

    def started_from(self, content: str) -> Abstract_Wallet:
        """alice's app, started with this wallet file"""
        db = written_and_read(content, os.path.join(self.unittest_base_path, 'alice_wallet_file'))
        with mock.patch.object(Abstract_Wallet, 'basename', lambda wallet: 'alice'):
            alice = Wallet(db, config=self.alice_instance.config)
            alice.start_network(self.alice_instance.network)
        alice.basename = lambda: 'alice'
        alice.txbatcher.SLEEP_INTERVAL *= self.TIME_STEP
        self.alice_instance.wallets.append(alice)
        return alice

    async def bob_proves_his_ctx(self, alice: Abstract_Wallet, bob_chan: Channel, point: bytes) -> None:
        """alice connects, and bob's channel_reestablish is the first. Electrum sends a dummy point in it: here the real
        one, as other implementations do"""
        alice_id = alice.lnworker.node_keypair.pubkey
        bobs_peers = self.bob.lnworker.lnpeermgr
        send = Peer.send_message

        def send_message(peer, name, **kw):
            if peer.lnworker is self.bob.lnworker and name == 'channel_reestablish':
                kw['my_current_per_commitment_point'] = point
            send(peer, name, **kw)
        with mock.patch.object(Peer, 'send_message', send_message):  # before they meet: bob's own loop can be the first to send it
            await self.connected(alice)
            await self.wait_until(lambda: (p := bobs_peers.get_peer_by_pubkey(alice_id)) is not None and p.is_initialized())
            bobs_peers.get_peer_by_pubkey(alice_id)._send_channel_reestablish(bob_chan)

    async def ctx_of_bob(self, chan: Channel) -> Transaction:
        """bob force-closes, and his ctx is mined"""
        txid = await self.bob.lnworker.force_close_channel(chan.channel_id)
        await self.mine_blocks(1)
        return Transaction(self.server.txs[txid])

    async def state_of(self, chan: Channel, expected: ChannelState) -> ChannelState:
        """the state, once it is the expected one or some seconds have passed: to assert it, not to time out"""
        with contextlib.suppress(asyncio.TimeoutError, TimeoutError):
            await self.wait_until(lambda: chan.get_state() == expected, timeout=5)
        return chan.get_state()

    async def spent_with(self, prevout: str) -> list[str]:
        """what the tx that spends it (if one comes) spends"""
        tx = await self.spender_of_within(TxOutpoint.from_str(prevout), timeout=5)
        return [txin.prevout.to_str() for txin in tx.inputs()] if tx else []

    async def from_closed_to_redeemed(self, alice: Abstract_Wallet, chan: Channel, ctx: Transaction) -> None:
        """nobody calls the watcher: it is alice's running wallet that sees the chain"""
        ours = to_remote_of(chan, ctx)
        self.assertIn(ours, await self.spent_with(ours))
        chan = alice.lnworker.channels[chan.channel_id]
        self.assertEqual(CLOSED, await self.state_of(chan, CLOSED))
        await self.mine_blocks(DEEP)
        self.assertEqual(REDEEMED, await self.state_of(chan, REDEEMED))
        sweep = Transaction(self.server.txs[self.spender_of(TxOutpoint.from_str(ours))])
        self.assertEqual({True}, {alice.is_mine(o.address) for o in sweep.outputs()})


class TestAFileFromBeforeChannelReady(_TwoWallets):
    """the wallet file was copied while the channel was opening: the second point of the remote comes with channel_ready,
    so the file lacks the point of the very next ctx"""

    async def story(self, *, proven: bool) -> list[str]:
        alice, chan, bob_chan, _peer, early = await self.opened()
        saved = json.loads(early)['channels'][chan.channel_id.hex()]
        self.assertEqual(('OPENING', False, None), (
            saved['state'], saved['funding_locked_received'], saved['remote_config']['next_per_commitment_point']))
        self.assertEqual(1, bob_chan.get_latest_ctn(LOCAL))
        point = bob_chan.keys.per_commitment_point(1)
        await self.closed_app(alice)
        with _Warnings() as lines:
            if proven:
                alice = self.started_from(early)
                await self.bob_proves_his_ctx(alice, bob_chan, point)
                old = alice.lnworker.channels[chan.channel_id]
                self.assertEqual(ChannelState.WE_ARE_TOXIC, await self.state_of(old, ChannelState.WE_ARE_TOXIC))
                self.assertEqual(point, old.get_data_loss_protect_remote_pcp(1))
                ctx = await self.ctx_of_bob(chan)
            else:
                ctx = await self.ctx_of_bob(chan)
                alice = self.started_from(early)
                await self.sync()
                self.assertIsNone(alice.lnworker.channels[chan.channel_id].get_data_loss_protect_remote_pcp(1))
            await self.from_closed_to_redeemed(alice, chan, ctx)
        return [line for line in lines if 'per-commitment point' in line]

    async def test_no_proof(self):
        lines = await self.story(proven=False)
        self.assertEqual(1, len(lines))
        self.assertIn('ctn=1,', lines[0])

    async def test_the_point_they_proved_is_used(self):
        self.assertEqual([], await self.story(proven=True))


class TestTheWatcherFindsAnOldRedeemedChannel(_TwoWallets):

    async def test_after_the_update_by_itself(self):
        """an older version left the channel REDEEMED in its wallet file, our output is still there"""
        alice, chan, bob_chan, peer, _early = await self.opened()
        content = alice.db.dump()
        for ctn, feerate in ((2, 4_000), (3, 4_500)):
            chan.update_fee(feerate, True)
            peer.send_message('update_fee', channel_id=chan.channel_id, feerate_per_kw=feerate)
            peer.maybe_send_commitment(chan)
            await self.both_at(chan, bob_chan, ctn)
        await self.closed_app(alice)
        ctx = await self.ctx_of_bob(chan)
        with mock.patch.object(lnsweep, 'sweep_their_ctx_without_pcp', lambda **kw: None):  # the older version
            alice = self.started_from(content)
            await self.sync()
            await self.mine_blocks(DEEP)
            old = alice.lnworker.channels[chan.channel_id]
            self.assertEqual(REDEEMED, await self.state_of(old, REDEEMED))
            await self.closed_app(alice)
        content = alice.db.dump()
        self.assertEqual('REDEEMED', json.loads(content)['channels'][chan.channel_id.hex()]['state'])
        self.assertIsNone(self.spender_of(TxOutpoint.from_str(to_remote_of(chan, ctx))))
        alice = self.started_from(content)
        await self.from_closed_to_redeemed(alice, chan, ctx)
