"""Platurum (BR-782): what is left of an incoming payment never stops Lightning. Its parts go with their channel, in whatever
state their set is, and an error in one set of parts does not stop the others."""
import asyncio
import contextlib
import dataclasses
import json
import threading
from unittest import mock

from electrum import util
from electrum.crypto import sha256
from electrum.lnchannel import ChannelState, PeerState
from electrum.lnonion import OnionFailureCode, OnionRoutingFailure
from electrum.lnpeer import Peer
from electrum.lnsweep import SweepInfo
from electrum.lnutil import (
    LnFeatures, LOCAL, REMOTE, Direction, MIN_FINAL_CLTV_DELTA_ACCEPTED, ReceivedMPPHtlc, ReceivedMPPStatus, RecvMPPResolution)
from electrum.util import OldTaskGroup, TxMinedInfo
from electrum.wallet_db import WalletDB

from . import lnhelpers, test_dust_close, test_lnpeer
from .lnhelpers import PeerInTests, low_fee_channel

WAITING, EXPIRED, COMPLETE, FAILED, SETTLING = (
    RecvMPPResolution.WAITING, RecvMPPResolution.EXPIRED, RecvMPPResolution.COMPLETE, RecvMPPResolution.FAILED,
    RecvMPPResolution.SETTLING)
SOME_CHANNEL = b'\x09' * 32  # one that this wallet does not have
LONG_AGO = 1000  # seconds: more than MPP_EXPIRY


class _Done(Exception):
    pass


class _Leftover(test_lnpeer.TestPeer):
    """bob gets the payments, from alice, carol and dave: a channel with each of them"""

    def graph(self):
        gr = self.prepare_chans_and_peers_in_graph({
            **{name: {'channels': {'bob': [low_fee_channel.copy()]}} for name in ('alice', 'carol', 'dave')}, 'bob': {}})
        bob = gr.workers['bob']
        bob.features |= LnFeatures.BASIC_MPP_OPT
        bob.MPP_EXPIRY = 120  # as in the product
        return gr, bob

    async def run_peers(self, gr, names, coro):
        """the error that ended the peers before coro was through, if any"""
        async def until_done():
            await coro
            raise _Done()
        peers = [gr.peers[pair] for name in names for pair in ((name, 'bob'), ('bob', name))]
        try:
            async with OldTaskGroup() as group:
                for peer in peers:
                    await group.spawn(peer._message_loop())
                    await group.spawn(peer.htlc_switch())
                for peer in peers:
                    await peer.initialized
                await group.spawn(until_done())
        except _Done:
            return None
        except Exception as e:
            return e

    async def send(self, gr, name, lnaddr, amount_msat):
        payer = gr.workers[name]
        route = (await payer.create_routes_from_invoice(amount_msat=amount_msat, decoded_invoice=lnaddr))[0][0].route
        gr.peers[(name, 'bob')].pay(
            route=route, chan=gr.channels[(name, 'bob')][0], amount_msat=amount_msat, total_msat=lnaddr.get_amount_msat(),
            payment_hash=lnaddr.paymenthash, min_final_cltv_delta=400, payment_secret=lnaddr.payment_secret)

    async def sets_of(self, gr, *payments):
        """bob has the parts of each payment, a dict of name -> msat, of an invoice of 10_000_000, and has decided nothing yet:
        the sets are WAITING. The payment hashes"""
        bob = gr.workers['bob']
        lnaddrs = [self.prepare_invoice(bob, amount_msat=10_000_000)[0] for _ in payments]

        async def arrive():
            for lnaddr, parts in zip(lnaddrs, payments):
                for name, msat in parts.items():
                    await self.send(gr, name, lnaddr, msat)
            num_parts = sum(len(parts) for parts in payments)
            await self.wait_until(lambda: sum(len(s.htlcs) for s in bob.received_mpp_htlcs.values()) == num_parts)
        with mock.patch.object(Peer, '_check_unfulfilled_htlc_set', lambda *args: (None, None, None)):
            self.assertIsNone(await self.run_peers(gr, sorted({name for parts in payments for name in parts}), arrive()))
        self.assertEqual([WAITING] * len(payments), [self.set_of(bob, lnaddr.paymenthash).resolution for lnaddr in lnaddrs])
        return [lnaddr.paymenthash for lnaddr in lnaddrs]

    @staticmethod
    def key(bob, payment_hash: bytes) -> str:
        return bob._get_payment_key(payment_hash).hex()

    def set_of(self, bob, payment_hash: bytes) -> ReceivedMPPStatus:
        return bob.received_mpp_htlcs[self.key(bob, payment_hash)]

    def change(self, bob, payment_hash: bytes, *, resolution=None, **htlc_changes) -> None:
        status = self.set_of(bob, payment_hash)
        htlcs = frozenset(p._replace(htlc=dataclasses.replace(p.htlc, **htlc_changes)) for p in status.htlcs)
        bob.received_mpp_htlcs[self.key(bob, payment_hash)] = status._replace(
            htlcs=htlcs, resolution=status.resolution if resolution is None else resolution)

    def make_old(self, bob, payment_hash: bytes) -> None:
        timestamp = min(p.htlc.timestamp for p in self.set_of(bob, payment_hash).htlcs)  # (two peers: maybe not the same second)
        self.change(bob, payment_hash, timestamp=timestamp - LONG_AGO)

    # --- the end of a channel

    async def closed(self, bob, chan, *, keep_watching: bool):
        """the watcher's own way: what it does once it has looked at the closing tx. The error, if any"""
        height = TxMinedInfo(_height=500_000, conf=100_000, timestamp=1, txpos=1, header_hash='00' * 32)
        try:
            await bob.lnwatcher.update_channel_state(
                funding_outpoint=chan.funding_outpoint.to_str(), funding_txid=chan.funding_outpoint.txid,
                funding_height=height, closing_txid='77' * 32, closing_height=height, keep_watching=keep_watching)
        except Exception as e:
            return e

    async def ends(self, bob, chan):
        error = await self.closed(bob, chan, keep_watching=True) or await self.closed(bob, chan, keep_watching=False)
        self.assertEqual(ChannelState.REDEEMED, chan.get_state())
        return error

    @staticmethod
    def was_ended_by_an_older_app(chan) -> None:
        """...that has left the sets as they were"""
        chan._state = ChannelState.REDEEMED
        chan.storage['state'] = 'REDEEMED'

    # --- the wallet file

    @staticmethod
    def file_of(bob) -> str:
        """(the channels of these tests are not in the db by themselves)"""
        for channel_id, chan in bob.channels.items():
            bob.db.get_dict('channels')[channel_id.hex()] = chan.storage
        return bob.db.dump()

    def opened(self, bob, file: str):
        """the Lightning wallet of a new process"""
        wallet = lnhelpers.MockStandardWallet(WalletDB(file, storage=None, upgrade=True), config=bob.config)
        wallet.is_up_to_date = lambda: True
        wallet.adb.network = wallet.network = bob.network
        again = wallet.lnworker
        self._lnworkers_created.append(again)
        again.lnpeermgr.network = bob.network
        again.features |= LnFeatures.BASIC_MPP_OPT
        again.MPP_EXPIRY = 120
        for chan in again.channels.values():
            chan.name = 'bob->' + chan.node_id.hex()[:6]
            chan.peer_state = PeerState.GOOD
        return again

    async def carol_pays(self, gr, bob, *others):
        """(is it paid, the error that ended the peers of bob)"""
        lnaddr, invoice = self.prepare_invoice(bob, amount_msat=5_000_000)
        channel_id = gr.channels[('carol', 'bob')][0].channel_id
        if bob is not gr.workers['bob']:
            gr = self.prepare_chans_and_peers_in_graph(
                {'carol': {'channels': {'bob': [low_fee_channel.copy()]}}, 'bob': {}},
                workers={'carol': gr.workers['carol'], 'bob': bob},
                channels={('carol', 'bob'): gr.channels[('carol', 'bob')], ('bob', 'carol'): [bob.channels[channel_id]]})
        paid = []

        async def pay():
            paid.append((await util.wait_for2(gr.workers['carol'].pay_invoice(invoice), timeout=10))[0])
        error = await self.run_peers(gr, ['carol', *others], pay())
        return paid == [True], error

    # --- the errors of a set, as in the product

    @contextlib.contextmanager
    def as_in_the_product(self):
        """the crash reports"""
        reports = []
        with mock.patch.object(PeerInTests, 'RAISE_HTLC_SET_ERRORS', False), \
                mock.patch.object(util, 'send_exception_to_crash_reporter', reports.append):
            yield reports

    @staticmethod
    def iterations(gr, *names) -> list:
        """what comes out of one iteration of the htlc switch of each of these peers of bob"""
        out = []
        for name in names:
            try:
                gr.peers[('bob', name)]._run_htlc_switch_iteration()
                out.append(None)
            except Exception as e:
                out.append(repr(e))
        return out

    @staticmethod
    def with_damaged_onion(status: ReceivedMPPStatus) -> ReceivedMPPStatus:
        """it can be parsed, but its HMAC is wrong"""
        (part,) = status.htlcs
        onion = bytearray.fromhex(part.unprocessed_onion)
        onion[100] ^= 1
        return status._replace(htlcs=frozenset([part._replace(unprocessed_onion=onion.hex())]))

    def answer(self, gr, name: str, payment_hash: bytes) -> str:
        """what bob's channel says of the parts of a payment"""
        hm = gr.channels[('bob', name)][0].hm
        answers = set()
        for htlc_id, htlc in hm.log[REMOTE]['adds'].items():
            if htlc.payment_hash == payment_hash:
                answers.add('settled' if hm.was_htlc_settled(htlc_id=htlc_id, htlc_proposer=REMOTE) else
                            'failed' if hm.was_htlc_failed(htlc_id=htlc_id, htlc_proposer=REMOTE) else 'none')
        (answer,) = answers
        return answer


class TestPartsGoWithTheirChannel(_Leftover):

    async def test_a_waiting_set_goes_when_its_channel_ends(self):
        gr, bob = self.graph()
        chan = gr.channels[('bob', 'alice')][0]
        await self.sets_of(gr, {'alice': 4_000_000}, {'alice': 3_000_000})
        saved = []
        with mock.patch.object(bob.wallet, 'save_db', lambda: saved.append(self.file_of(bob))):
            error = await self.ends(bob, chan)
        self.assertEqual((None, {}), (error, dict(bob.received_mpp_htlcs)))
        self.assertTrue(chan.can_be_deleted())
        with self.subTest('killed at once: the last file saved is older than the cleanup'):
            sets = json.loads(saved[-1])['received_mpp_htlcs']
            self.assertEqual((2, 'REDEEMED'), (len(sets), json.loads(saved[-1])['channels'][chan.channel_id.hex()]['state']))
            self.assertEqual({}, dict(self.opened(bob, saved[-1]).received_mpp_htlcs))
        with self.subTest('saved later'):
            self.assertEqual({}, json.loads(self.file_of(bob))['received_mpp_htlcs'])

    async def test_the_others_are_paid_after_a_restart(self):
        """no peer of bob is there while the channel ends, and the channel is deleted then"""
        gr, bob = self.graph()
        chan = gr.channels[('bob', 'alice')][0]
        (payment,) = await self.sets_of(gr, {'alice': 4_000_000})
        self.make_old(bob, payment)
        await self.ends(bob, chan)
        self.file_of(bob)
        bob.remove_channel(chan.channel_id)
        self.assertEqual((True, None), await self.carol_pays(gr, self.opened(bob, self.file_of(bob))))

    async def test_a_file_of_today(self):
        """an older app has left a set whose channel has ended, and maybe is no longer in the file"""
        for deleted in (False, True):
            with self.subTest(deleted=deleted):
                gr, bob = self.graph()
                chan = gr.channels[('bob', 'alice')][0]
                (payment,) = await self.sets_of(gr, {'alice': 4_000_000})
                self.make_old(bob, payment)
                self.was_ended_by_an_older_app(chan)
                file = json.loads(self.file_of(bob))
                if deleted:
                    del file['channels'][chan.channel_id.hex()]
                self.assertEqual(1, len(file['received_mpp_htlcs']))
                again = self.opened(bob, json.dumps(file))
                left = dict(again.received_mpp_htlcs)
                self.assertEqual((True, None), await self.carol_pays(gr, again))
                self.assertEqual({}, left)

    # which parts of a set stay, by its state and by whether its preimage is public. It has one part in a channel that
    # lives, one in a channel that is being closed, one in a REDEEMED channel, and one in a channel that is not there
    STAY = {
        (WAITING, False): 'living closing',
        (WAITING, True): 'living closing',
        (EXPIRED, False): 'living closing',
        (EXPIRED, True): 'living closing',
        (FAILED, False): 'living closing',
        (FAILED, True): 'living closing',
        (COMPLETE, False): 'living closing redeemed',
        (COMPLETE, True): 'living closing',
        (SETTLING, False): 'living closing redeemed',
        (SETTLING, True): 'living closing',
    }

    async def test_which_parts_stay(self):
        for way in ('opening', 'end', 'removal'):
            gr, bob = self.graph()
            (payment,) = await self.sets_of(gr, {'alice': 4_000_000})
            (part,) = bob.received_mpp_htlcs.pop(self.key(bob, payment)).htlcs
            ended, closing, living = (gr.channels[('bob', name)][0] for name in ('alice', 'dave', 'carol'))
            self.assertIsNone(await self.closed(bob, closing, keep_watching=True))
            self.assertEqual((ChannelState.CLOSED, ChannelState.OPEN), (closing.get_state(), living.get_state()))
            names = {living.channel_id: 'living', closing.channel_id: 'closing', ended.channel_id: 'redeemed',
                     SOME_CHANNEL: 'not there'}
            keys = {}
            for i, (resolution, public) in enumerate(self.STAY):
                preimage = bytes([i + 1]) * 32
                bob.save_preimage(sha256(preimage), preimage, mark_as_public=public)
                keys[resolution, public] = f'{i:0128x}'
                bob.received_mpp_htlcs[keys[resolution, public]] = ReceivedMPPStatus(resolution, frozenset(
                    part._replace(channel_id=channel_id, htlc=dataclasses.replace(part.htlc, payment_hash=sha256(preimage)))
                    for channel_id in names))
            before = json.loads(self.file_of(bob))
            if way == 'end':
                self.assertIsNone(await self.ends(bob, ended))
            else:
                self.was_ended_by_an_older_app(ended)
            if way == 'opening':
                bob = self.opened(bob, self.file_of(bob))
            elif way == 'removal':
                self.file_of(bob)
                bob.remove_channel(ended.channel_id)
            after = json.loads(self.file_of(bob))
            for (resolution, public), stay in self.STAY.items():
                with self.subTest(way=way, resolution=resolution.name, public=public):
                    if way == 'removal':
                        stay = 'living closing'
                    key = keys[resolution, public]
                    status = bob.received_mpp_htlcs[key]
                    self.assertEqual((resolution, sorted(stay.split())),
                                     (status.resolution, sorted(names[p.channel_id] for p in status.htlcs)))
                    # in the file: what stays is as it was. an older app reads it
                    old, new = before['received_mpp_htlcs'][key], after['received_mpp_htlcs'][key]
                    self.assertEqual((old[0], old[2]), (new[0], new[2]))
                    self.assertEqual(len(stay.split()), sum(htlc in old[1] for htlc in new[1]))
            self.assertEqual(before['seed_version'], after['seed_version'])

    async def test_every_state_before_the_end(self):
        """a channel that is being closed, in whatever way, keeps its parts: also when the app is opened again meanwhile"""
        for state in (ChannelState.SHUTDOWN, ChannelState.CLOSING, ChannelState.FORCE_CLOSING, ChannelState.REQUESTED_FCLOSE,
                      ChannelState.WE_ARE_TOXIC, ChannelState.CLOSED):
            for way in ('opening', 'end', 'removal'):  # (of another channel)
                with self.subTest(state=state.name, way=way):
                    gr, bob = self.graph()
                    (payment,) = await self.sets_of(gr, {'alice': 4_000_000})
                    (part,) = bob.received_mpp_htlcs.pop(self.key(bob, payment)).htlcs
                    ended, closing = (gr.channels[('bob', name)][0] for name in ('alice', 'dave'))
                    closing._state = state
                    closing.storage['state'] = state.name
                    keys = {}
                    for i, resolution in enumerate((WAITING, EXPIRED, COMPLETE, FAILED, SETTLING)):
                        preimage = bytes([i + 1]) * 32
                        bob.save_preimage(sha256(preimage), preimage)
                        keys[resolution] = f'{i:0128x}'
                        bob.received_mpp_htlcs[keys[resolution]] = ReceivedMPPStatus(resolution, frozenset([part._replace(
                            channel_id=closing.channel_id, htlc=dataclasses.replace(part.htlc, payment_hash=sha256(preimage)))]))
                    if way == 'end':
                        self.assertIsNone(await self.ends(bob, ended))
                    else:
                        self.was_ended_by_an_older_app(ended)
                    if way == 'opening':
                        bob = self.opened(bob, self.file_of(bob))
                    elif way == 'removal':
                        self.file_of(bob)
                        bob.remove_channel(ended.channel_id)
                    self.assertEqual({key: (resolution, 1) for resolution, key in keys.items()},
                                     {key: (s.resolution, len(s.htlcs)) for key, s in bob.received_mpp_htlcs.items()})

    async def test_a_channel_that_is_removed_before_its_end(self):
        """nobody has ever seen its funding tx: it does not get REDEEMED"""
        gr, bob = self.graph()
        chan = gr.channels[('bob', 'alice')][0]
        await self.sets_of(gr, {'alice': 4_000_000})
        self.file_of(bob)
        chan.storage['init_timestamp'] = 0
        with mock.patch.object(chan, 'is_zeroconf', lambda: True), mock.patch.object(chan, 'has_funding_timed_out', lambda: True):
            chan.update_unfunded_state()
        self.assertNotIn(chan.channel_id, bob.channels)
        self.assertEqual({}, dict(bob.received_mpp_htlcs))

    async def test_the_records_of_a_forwarding_go_with_the_set(self):
        for way in ('opening', 'end', 'removal'):
            for empty in (False, True):  # empty: its parts have left it before
                with self.subTest(way=way, empty=empty):
                    gr, bob = self.graph()
                    chan = gr.channels[('bob', 'alice')][0]
                    gone, stays = (self.key(bob, p) for p in await self.sets_of(gr, {'alice': 4_000_000}, {'carol': 3_000_000}))
                    if empty:
                        bob.received_mpp_htlcs[gone] = ReceivedMPPStatus(COMPLETE, frozenset())
                    for key in (gone, stays):
                        bob.active_forwardings[key] = ['1x1x1:0']
                        bob.save_forwarding_failure(key, error_bytes=b'\x01')
                    if way == 'end':
                        await self.ends(bob, chan)
                    else:
                        self.was_ended_by_an_older_app(chan)
                    file = self.file_of(bob)
                    if way == 'opening':
                        file = self.file_of(self.opened(bob, file))
                    elif way == 'removal':
                        bob.remove_channel(chan.channel_id)
                        file = self.file_of(bob)
                    for name in ('received_mpp_htlcs', 'active_forwardings', 'forwarding_failures'):
                        self.assertEqual([stays], list(json.loads(file)[name]), msg=name)

    async def test_a_damaged_set_does_not_stop_the_cleanup(self):
        """nor the opening of the wallet. Damaged: two payment hashes"""
        for way in ('opening', 'end'):
            for first in (True, False):
                with self.subTest(way=way, first=first):
                    gr, bob = self.graph()
                    chan = gr.channels[('bob', 'alice')][0]
                    hashes = await self.sets_of(gr, {'alice': 4_000_000}, {'alice': 3_000_000})
                    damaged, waiting = (self.key(bob, p) for p in hashes)
                    (part,) = bob.received_mpp_htlcs[damaged].htlcs
                    other = part._replace(htlc=dataclasses.replace(part.htlc, payment_hash=b'\x01' * 32))
                    status = ReceivedMPPStatus(COMPLETE, frozenset([part, other]))
                    sets = {damaged: status, waiting: bob.received_mpp_htlcs[waiting]}
                    for key in (damaged, waiting) if first else (waiting, damaged):
                        bob.received_mpp_htlcs.pop(key)
                        bob.received_mpp_htlcs[key] = sets[key]
                    error = None
                    with self.assertLogs(level='ERROR') as logs:
                        if way == 'end':
                            error = await self.ends(bob, chan)
                        else:
                            self.was_ended_by_an_older_app(chan)
                            bob = self.opened(bob, self.file_of(bob))
                    self.assertEqual((None, {damaged: status}), (error, dict(bob.received_mpp_htlcs)))
                    self.assertEqual(1, sum('mpp set with inconsistent payment hashes' in line for line in logs.output))

    async def test_a_set_without_its_channel_in_the_memory(self):
        """the channel is removed by another thread, during an iteration"""
        for old in (True, False):
            with self.subTest(old=old):
                gr, bob = self.graph()
                (payment,) = await self.sets_of(gr, {'alice': 4_000_000})
                if old:
                    self.make_old(bob, payment)
                key = self.key(bob, payment)
                (part,) = bob.received_mpp_htlcs[key].htlcs
                bob.received_mpp_htlcs[key] = ReceivedMPPStatus(
                    WAITING, frozenset([part._replace(channel_id=SOME_CHANNEL)]))
                self.assertEqual([None, None], self.iterations(gr, 'carol', 'alice'))
                self.assertEqual(EXPIRED if old else WAITING, bob.received_mpp_htlcs[key].resolution)


class TestOneSetDoesNotStopTheOthers(_Leftover):

    BAD = {
        'a failure to forward that cannot be said': 'ValueError',
        'an onion that cannot be processed, still waiting': 'OnionRoutingFailure',
        'an onion that cannot be processed, to be failed': 'OnionRoutingFailure',
    }

    def make_bad(self, bob, payment_hash: bytes, kind: str) -> None:
        key = self.key(bob, payment_hash)
        if 'forward' in kind:  # as in BR-787: FAILED cannot become EXPIRED
            self.change(bob, payment_hash, resolution=SETTLING)
            bob.save_forwarding_failure(key, failure_message=OnionRoutingFailure(code=OnionFailureCode.MPP_TIMEOUT, data=b''))
        else:
            bob.received_mpp_htlcs[key] = self.with_damaged_onion(bob.received_mpp_htlcs[key])._replace(
                resolution=EXPIRED if 'to be failed' in kind else WAITING)

    async def test_the_others_are_decided(self):
        for kind, error_name in self.BAD.items():
            for place in range(4):
                with self.subTest(kind=kind, place=place):
                    gr, bob = self.graph()
                    bad, whole, late, waiting = await self.sets_of(
                        gr, {'alice': 4_000_000}, {'alice': 10_000_000}, {'alice': 3_000_000}, {'alice': 2_000_000})
                    self.make_old(bob, late)
                    self.make_bad(bob, bad, kind)
                    order = [whole, late, waiting]
                    order.insert(place, bad)
                    for payment in order:
                        status = bob.received_mpp_htlcs.pop(self.key(bob, payment))
                        bob.received_mpp_htlcs[self.key(bob, payment)] = status
                    with self.as_in_the_product() as reports:
                        out = self.iterations(gr, *['carol', 'alice'] * 3)
                    self.assertEqual([None] * 6, out)
                    self.assertEqual(
                        ['settled', 'failed', 'none', 'none'],
                        [self.answer(gr, 'alice', payment) for payment in (whole, late, waiting, bad)])
                    self.assertEqual({self.key(bob, waiting), self.key(bob, bad)}, set(bob.received_mpp_htlcs))
                    self.assertEqual(WAITING, self.set_of(bob, waiting).resolution)
                    self.assertFalse(bob.is_preimage_public(bad))
                    # it is reported once, with nothing of the payment
                    (report,) = reports
                    self.assertIn(error_name, repr(report))
                    self.assertIn('redacted', str(report))
                    self.assertNotIn(bad.hex(), str(report))

    async def test_new_payments_come_in(self):
        """the bad set is there at each iteration of both peers"""
        for kind in self.BAD:
            with self.subTest(kind=kind):
                gr, bob = self.graph()
                (bad,) = await self.sets_of(gr, {'alice': 4_000_000})
                self.make_bad(bob, bad, kind)
                with self.as_in_the_product() as reports:
                    self.assertEqual((True, None), await self.carol_pays(gr, bob, 'alice'))
                self.assertEqual(1, len(reports))
                self.assertEqual([self.key(bob, bad)], list(bob.received_mpp_htlcs))

    async def _error_after_the_channel_has_changed(self, message: str, resolution: RecvMPPResolution):
        gr, bob = self.graph()
        (payment,) = await self.sets_of(gr, {'alice': 10_000_000})
        self.change(bob, payment, resolution=resolution)
        peer = gr.peers[('bob', 'alice')]
        send_message = peer.send_message
        lost = []

        def send(name, **kwargs):
            if name == message and not lost:
                lost.append(name)
                raise RuntimeError('not sent')
            send_message(name, **kwargs)
        with self.as_in_the_product() as reports, mock.patch.object(peer, 'send_message', send):
            self.assertEqual(["RuntimeError('not sent')", None, None], self.iterations(gr, 'alice', 'alice', 'alice'))
        self.assertEqual([message], lost)
        self.assertEqual([], reports)  # (htlc_switch does it, for all that come out of an iteration)
        self.assertEqual({}, dict(bob.received_mpp_htlcs))

    async def test_a_fulfillment_that_is_not_sent_ends_the_connection(self):
        await self._error_after_the_channel_has_changed('update_fulfill_htlc', SETTLING)

    async def test_a_failure_that_is_not_sent_ends_the_connection(self):
        await self._error_after_the_channel_has_changed('update_fail_htlc', EXPIRED)

    async def test_an_error_after_an_answer_is_seen_next_to_an_older_answer(self):
        """a part that was answered before is still in the set, e.g. after a crash. The error of the other part must end the
        connection all the same: the peer does not know its answer"""
        for message, resolution in (('update_fulfill_htlc', SETTLING), ('update_fail_htlc', EXPIRED)):
            with self.subTest(message):
                gr, bob = self.graph()
                peer, chan = gr.peers[('bob', 'alice')], gr.channels[('bob', 'alice')][0]
                lnaddr, _ = self.prepare_invoice(bob, amount_msat=10_000_000)

                async def arrive():
                    for n in (1, 2):
                        await self.send(gr, 'alice', lnaddr, 5_000_000)
                        await self.wait_until(lambda: sum(len(s.htlcs) for s in bob.received_mpp_htlcs.values()) == n)
                with mock.patch.object(Peer, '_check_unfulfilled_htlc_set', lambda *args: (None, None, None)):
                    self.assertIsNone(await self.run_peers(gr, ['alice'], arrive()))
                self.change(bob, lnaddr.paymenthash, resolution=resolution)
                if resolution == SETTLING:
                    chan.settle_htlc(bob.get_preimage(lnaddr.paymenthash), 0)
                else:
                    chan.fail_htlc(0)
                send_message, lost = peer.send_message, []

                def send(name, **kwargs):
                    if name == message:
                        lost.append(name)
                        raise RuntimeError('not sent')
                    send_message(name, **kwargs)
                with self.as_in_the_product(), mock.patch.object(peer, 'send_message', send):
                    self.assertEqual(["RuntimeError('not sent')"], self.iterations(gr, 'alice'))
                self.assertEqual([message], lost)

    async def test_an_error_is_reported_when_the_switch_ends_by_it(self):
        """also if its type cannot be made of a text"""
        gr, bob = self.graph()
        await self.sets_of(gr, {'alice': 1_000_000})
        peer = gr.peers[('bob', 'alice')]
        for error, expected in ((AssertionError('secret'), "AssertionError('redacted')"),
                                (OnionRoutingFailure(code=OnionFailureCode.INVALID_ONION_HMAC, data=b'secret'),
                                 "Exception('OnionRoutingFailure: redacted')")):
            with self.subTest(expected), self.as_in_the_product() as reports:
                with mock.patch.object(peer, '_run_htlc_switch_iteration', mock.Mock(side_effect=error)):
                    with self.assertRaises(Exception) as ctx:
                        await util.wait_for2(peer.htlc_switch(), timeout=5)
                self.assertEqual([expected], [repr(r) for r in reports])
                self.assertIs(error, ctx.exception)

    async def test_each_error_is_told_once(self):
        gr, bob = self.graph()
        payment, other = await self.sets_of(gr, {'alice': 4_000_000}, {'alice': 3_000_000})
        key = self.key(bob, payment)
        good = bob.received_mpp_htlcs[key]
        told = []
        with self.as_in_the_product() as reports, self.assertLogs(level='ERROR') as logs:
            def go_on():
                self.assertEqual([None] * 6, self.iterations(gr, *['carol', 'alice', 'dave'] * 2))
                told.append((len(reports), sum(f'error in the set of htlcs payment_key={key!r}' in line for line in logs.output)))
            self.make_bad(bob, payment, 'an onion that cannot be processed')
            go_on()
            go_on()
            # another error of the same set
            self.make_bad(bob, payment, 'a failure to forward')
            go_on()
            # the set has gone, and one with the same key has come
            bob.received_mpp_htlcs[key] = ReceivedMPPStatus(FAILED, frozenset())
            go_on()
            self.assertNotIn(key, bob.received_mpp_htlcs)
            bob.received_mpp_htlcs[key] = good
            self.make_bad(bob, payment, 'an onion that cannot be processed')
            go_on()
        self.assertEqual([(1, 1), (1, 1), (2, 2), (2, 2), (3, 3)], told)
        self.assertIn('INVALID_ONION_HMAC', '\n'.join(logs.output))
        self.assertEqual(WAITING, self.set_of(bob, other).resolution)


class TestNoMoneyIsLost(_Leftover):

    async def test_the_part_of_the_living_channel_stays(self):
        gr, bob = self.graph()
        (payment,) = await self.sets_of(gr, {'alice': 4_000_000, 'carol': 3_000_000})
        self.make_old(bob, payment)
        self.assertIsNone(await self.ends(bob, gr.channels[('bob', 'alice')][0]))
        (part,) = self.set_of(bob, payment).htlcs
        self.assertEqual((gr.channels[('bob', 'carol')][0].channel_id, 3_000_000), (part.channel_id, part.htlc.amount_msat))
        self.assertEqual([None], self.iterations(gr, 'carol'))
        self.assertEqual(('failed', 'none'), (self.answer(gr, 'carol', payment), self.answer(gr, 'alice', payment)))
        self.assertFalse(bob.is_preimage_public(payment))
        self.assertEqual({}, dict(bob.received_mpp_htlcs))

    async def test_a_complete_set_is_settled_in_the_living_channel(self):
        gr, bob = self.graph()
        (payment,) = await self.sets_of(gr, {'alice': 6_000_000, 'carol': 4_000_000})
        self.change(bob, payment, resolution=COMPLETE)
        self.assertIsNone(await self.ends(bob, gr.channels[('bob', 'alice')][0]))
        self.assertEqual([None] * 3, self.iterations(gr, 'dave', 'alice', 'carol'))
        self.assertEqual(('settled', 'none'), (self.answer(gr, 'carol', payment), self.answer(gr, 'alice', payment)))
        self.assertTrue(bob.is_preimage_public(payment))
        self.assertEqual({}, dict(self.opened(bob, self.file_of(bob)).received_mpp_htlcs))

    async def test_a_complete_set_of_an_ended_channel_disturbs_nobody(self):
        """two payments that are held for as long as it takes, without a preimage: their sets stay until the channel is deleted"""
        gr, bob = self.graph()
        chan = gr.channels[('bob', 'alice')][0]
        held = await self.sets_of(gr, {'alice': 10_000_000}, {'alice': 10_000_000})
        preimages = [bytes.fromhex(bob._preimages.pop(payment.hex())[0]) for payment in held]
        for payment, resolution in zip(held, (COMPLETE, SETTLING)):
            self.change(bob, payment, resolution=resolution)
            bob.dont_expire_htlcs[payment.hex()] = None
        self.assertIsNone(await self.ends(bob, chan))
        with self.as_in_the_product() as reports:
            for known in (False, True):
                with self.subTest(known=known):
                    if known:
                        for payment, preimage in zip(held, preimages):
                            bob.save_preimage(payment, preimage)
                    out = self.iterations(gr, 'carol', 'alice', 'dave')
                    num_changes = len(bob.db.pending_changes)
                    out += self.iterations(gr, *['carol', 'alice', 'dave'] * 10)
                    self.assertEqual([None] * 33, out)
                    self.assertEqual(num_changes, len(bob.db.pending_changes))  # the wallet file does not grow
                    self.assertEqual([True, True], [bob.is_complete_mpp(payment) for payment in held])
                    self.assertEqual(['none', 'none'], [self.answer(gr, 'alice', payment) for payment in held])
                    self.assertEqual([False, False], [bob.is_preimage_public(payment) for payment in held])
                    self.assertEqual((True, None), await self.carol_pays(gr, bob, 'alice'))
        self.assertEqual([], reports)
        self.assertEqual(set(), gr.peers[('bob', 'alice')].received_htlcs_pending_removal)  # it does not hold up the exit
        self.file_of(bob)
        bob.remove_channel(chan.channel_id)
        self.assertEqual([False, False], [bob.is_complete_mpp(payment) for payment in held])
        self.assertEqual({}, dict(bob.received_mpp_htlcs))

    async def test_a_payment_that_is_held_to_its_term(self):
        """the same with the term that the app gives to a held payment. It is over when such a channel has ended: the next
        iteration, of any peer, fails the COMPLETE set, and the next cleanup takes it. The SETTLING one stays"""
        gr, bob = self.graph()
        held = await self.sets_of(gr, {'alice': 10_000_000}, {'alice': 10_000_000})
        for payment, resolution in zip(held, (COMPLETE, SETTLING)):
            bob._preimages.pop(payment.hex())
            self.change(bob, payment, resolution=resolution)
            bob.dont_expire_htlcs[payment.hex()] = MIN_FINAL_CLTV_DELTA_ACCEPTED
        after_the_term = max(self.set_of(bob, payment).get_closest_cltv_abs() for payment in held) + 10
        self.assertIsNone(await self.ends(bob, gr.channels[('bob', 'alice')][0]))
        self.assertEqual([COMPLETE, SETTLING], [self.set_of(bob, payment).resolution for payment in held])
        with self.as_in_the_product() as reports, \
                mock.patch.object(type(bob.network.blockchain()), 'height', lambda *args: after_the_term):
            self.assertEqual([None], self.iterations(gr, 'carol'))
            self.assertEqual([FAILED, SETTLING], [self.set_of(bob, payment).resolution for payment in held])
            num_changes = len(bob.db.pending_changes)
            self.assertEqual([None] * 15, self.iterations(gr, *['carol', 'alice', 'dave'] * 5))
            self.assertEqual(num_changes, len(bob.db.pending_changes))
        self.assertEqual([], reports)
        self.assertEqual(['none', 'none'], [self.answer(gr, 'alice', payment) for payment in held])
        left = self.opened(bob, self.file_of(bob)).received_mpp_htlcs
        self.assertEqual({self.key(bob, held[1]): SETTLING}, {key: status.resolution for key, status in left.items()})

    async def test_a_channel_deleted_by_the_window_does_not_undo_a_decision(self):
        """the asyncio thread fails the set while the thread of the window removes the channel"""
        gr, bob = self.graph()
        chan = gr.channels[('bob', 'alice')][0]
        (payment,) = await self.sets_of(gr, {'alice': 4_000_000, 'carol': 3_000_000})
        self.was_ended_by_an_older_app(chan)
        self.file_of(bob)
        ours, reading, go_on = threading.current_thread(), threading.Event(), threading.Event()
        still_needed = bob._is_mpp_htlc_still_needed

        def needed(status, part):
            if threading.current_thread() is not ours:
                reading.set()
                go_on.wait(5)
            return still_needed(status, part)
        with mock.patch.object(bob, '_is_mpp_htlc_still_needed', needed):
            window = threading.Thread(target=bob.remove_channel, args=(chan.channel_id,))
            window.start()
            reading.wait(1)
            bob.set_mpp_resolution(self.key(bob, payment), EXPIRED)
            go_on.set()
            window.join(5)
            await self.wait_until(lambda: len(self.set_of(bob, payment).htlcs) == 1, timeout=5)
        self.assertEqual(EXPIRED, self.set_of(bob, payment).resolution)


class TestAPaymentThatIsHeld(test_dust_close._Dust):
    """the preimage comes after the end of the channel, and the output is still there. The set is what lets the preimage out,
    which nobody knows yet"""

    async def _can_be_taken(self, *, closed_by_us: bool, state_after: ChannelState):
        preimage, payment_hash = b'\x77' * 32, sha256(b'\x77' * 32)
        a, b, _old = self.payment(0x60, 100_000, sent=False, preimage=preimage)
        (htlc,) = a.hm.htlcs_by_direction(LOCAL, Direction.RECEIVED).values()
        key = self.alice._get_payment_key(payment_hash).hex()
        self.alice.received_mpp_htlcs[key] = ReceivedMPPStatus(SETTLING, frozenset(
            [ReceivedMPPHtlc(channel_id=a.channel_id, htlc=htlc, unprocessed_onion='00')]))
        ctx = self.ctx_of(a if closed_by_us else b)
        self.close(a, ctx)

        def taken():
            return [info.txin.value_sats() for info in a.get_ctx_sweep_info(ctx)[1].values()
                    if isinstance(info, SweepInfo) and 'htlc' in info.name]
        states, needed = [], []
        for height in (test_dust_close.CLTV - 1, test_dust_close.CLTV):
            states += await self.at(a, ctx, height)
            needed.append(self.alice.is_complete_mpp(payment_hash))
        self.assertEqual(([ChannelState.CLOSED, ChannelState.REDEEMED], [True, True]), (states, needed))
        self.assertEqual([], taken())
        self.alice.save_preimage(payment_hash, preimage)
        self.assertEqual([state_after], await self.after(a, ctx, 1))
        self.assertEqual([100_000], taken())

    async def test_from_the_commitment_of_the_peer(self):
        await self._can_be_taken(closed_by_us=False, state_after=ChannelState.CLOSED)

    async def test_from_our_commitment(self):  # REDEEMED before BR-856: the channel could be deleted while the payment is swept
        await self._can_be_taken(closed_by_us=True, state_after=ChannelState.CLOSED)
