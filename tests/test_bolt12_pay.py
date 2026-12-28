"""Platurum (BR-615, BOLT12 part 3, plan v2 + edits E7, E8 of its check): paying a BOLT12 invoice along a blinded path.

- the path selection of upstream PR #10671 ("wip: path selection"), carried with its cells, the second changed to the
  owner's order (TestBlindedPathSelection);
- the real pay loop with peers in memory, the introduction node's answers scripted (TestBolt12Payment);
- the onions: ours peeled with the BOLT 4 vector's keys, a BOLT11 one as the base code builds it (TestOnionsOfThisTrack);
- an lni that is no invoice at all (TestBolt12InvoiceDecode)."""
import asyncio
import copy
import dataclasses
import os
import time
from functools import partial
from typing import Optional, Sequence, Tuple
from unittest.mock import patch

from electrum_ecc import ECPrivkey

from electrum import util, onion_message, constants
from electrum import lnworker as lnworker_module
from electrum.bolt12 import BOLT12Offer, BOLT12InvoiceRequest, BOLT12Invoice, bolt12_tlv_bytes_to_bech32
from electrum.crypto import sha256
from electrum.invoices import Invoice, PR_PAID
from electrum.lnonion import (BlindedPathInfo, BlindedPathHop, BlindedPath, BlindedPayInfo, OnionFailureCode,
                              OnionRoutingFailure, OnionParsingError, calc_hops_data_for_blinded_payment,
                              InvalidPayloadSize, process_onion_packet, blinding_privkey)
from electrum.lnrouter import RouteEdge
from electrum.lnutil import (BlindedRoutingInfo, HtlcLog, LnFeatures, ShortChannelID, PaymentFailure, SENT, LOCAL,
                             RecipientUnavailable, NoPathFound, IncompatibleLightningFeatures)
from electrum.lnworker import (PaySession, PaymentInfo, Bolt12InvoiceRefused, Bolt12NoDirectChannel)
from electrum.mpp_split import SplitConfig, SplitConfigRating
from electrum.onion_message import Bolt12RequestError, RequestFailure
from electrum.simple_config import SimpleConfig
from electrum.util import OldTaskGroup, InvoiceError, bfh, read_json_file
from electrum.wallet_db import WalletDB, FINAL_SEED_VERSION

from . import ElectrumTestCase
from . import test_lnpeer
from .lnhelpers import get_dummy_paths, low_fee_channel
from .test_lnpeer import inject_chan_into_gossipdb

# printed by TestOnionsOfThisTrack.test_p2's inputs run on fa18fde5b, the base (a snapshot of it with that cell only,
# 16.12.2026); the amount and the cltv by hand: 1 000 000 + 1000 + 1 000 000 * 100 // 10^6; 600 000 + 147 + 40
BASE_B11_ONION_SHA256 = '8980bd049b0e8f55439928fb55bdcf877a323e24ea7d7173f1f332552d84c515'
BASE_B11_AMOUNT_MSAT = 1_001_100
BASE_B11_CLTV_ABS = 600_187


def _two_hop(path_info: BlindedPathInfo) -> BlindedPathInfo:
    """the path with a second (dummy) blinded hop: the introduction node is not the recipient"""
    hop = BlindedPathHop(
        blinded_node_id=ECPrivkey.generate_random_key().get_public_key_bytes(), enclen=5,
        encrypted_recipient_data=b'67890')
    path = dataclasses.replace(path_info.path, num_hops=(2).to_bytes(1, 'big'), path=path_info.path.path + [hop])
    return path_info._replace(path=path)


def _make_blinded_paysession(paths: Sequence[BlindedPathInfo], *, uses_trampoline: bool) -> PaySession:
    routing_info = BlindedRoutingInfo(
        paths=tuple(paths),
        final_cltv_delta=144,
        invoice_features=LnFeatures(0),
    )
    return PaySession(
        routing_info=routing_info,
        payment_hash=os.urandom(32),
        payment_secret=None,
        initial_trampoline_fee_level=0,
        invoice_features=LnFeatures(0),
        r_tags=(),
        min_final_cltv_delta=144,
        amount_to_pay=1_000_000,
        invoice_pubkey=None,
        uses_trampoline=uses_trampoline,
    )


class TestBlindedPathSelection(ElectrumTestCase):
    TESTNET = True

    async def asyncSetUp(self):
        self.lnwallet_anchors = self.create_mock_lnwallet(name='mock_lnwallet_anchors')
        await super().asyncSetUp()

    def test_get_blinded_paths_to_try(self):
        def dummy_path(*, fee_base_msat: int = 1000, htlc_maximum_msat: int = 10_000_000_000,
                       features: Optional[LnFeatures] = None) -> BlindedPathInfo:
            path_info = get_dummy_paths()[0]
            payinfo = dataclasses.replace(
                path_info.payinfo,
                fee_base_msat=fee_base_msat,
                fee_proportional_millionths=0,
                htlc_maximum_msat=htlc_maximum_msat)
            if features is not None:
                payinfo = dataclasses.replace(payinfo, features=features)
            return path_info._replace(payinfo=payinfo)

        expensive = dummy_path(fee_base_msat=5000)
        cheap = dummy_path(fee_base_msat=100)
        too_small = dummy_path(htlc_maximum_msat=100_000)
        unusable = dummy_path(features=LnFeatures(1 << 100))  # unknown even feature bit
        expensive_twin = dummy_path(fee_base_msat=5000)  # same cost as expensive, but listed later
        paysession = _make_blinded_paysession(
            [expensive, cheap, too_small, unusable, expensive_twin], uses_trampoline=False)

        def paths(amount_msat=None):
            return [p for _idx, p in paysession.get_blinded_paths_to_try(amount_msat)]
        # ranked by fee/cltv cost (ties keep invoice order), filtered by htlc_maximum_msat and features
        self.assertEqual([cheap, expensive, expensive_twin], paths(1_000_000))
        # without an amount only failed and feature-incompatible paths are filtered
        self.assertEqual([cheap, too_small, expensive, expensive_twin], paths())
        # amounts below htlc_minimum_msat cannot use any path
        self.assertEqual([], paths(0))
        # failed paths are not tried again
        paysession.record_failed_blinded_path(1)  # cheap
        self.assertEqual([expensive, expensive_twin], paths(1_000_000))

    async def test_failed_htlc_discards_blinded_path(self):
        """A failure inside the blinded part of a path of two nodes discards the path; one before the introduction node
        does not; on a path of one node the introduction node is the recipient, and its answer ends the payment (plan v2
        A4; upstream's cell, changed: see the report)"""
        w = self.lnwallet_anchors
        path_a, path_b = _two_hop(get_dummy_paths()[0]), _two_hop(get_dummy_paths()[0])
        paysession = _make_blinded_paysession([path_a, path_b], uses_trampoline=False)
        node1 = ECPrivkey.generate_random_key().get_public_key_bytes()
        route = [
            RouteEdge(
                start_node=w.node_keypair.pubkey, end_node=node1, short_channel_id=ShortChannelID(bytes(8)),
                fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=10, node_features=0),
            RouteEdge(
                start_node=node1, end_node=path_a.path.first_node_id, short_channel_id=ShortChannelID(bytes(8)),
                fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=10, node_features=0),
        ]

        def htlc_log(sender_idx: Optional[int], idx: int, paths=(path_a, path_b)) -> HtlcLog:
            return HtlcLog(
                success=False, amount_msat=100_000, route=route, sender_idx=sender_idx,
                error_bytes=b'\x00' * 32 if sender_idx is None else None,
                failure_msg=OnionRoutingFailure(code=OnionFailureCode.INVALID_ONION_BLINDING, data=b''),
                blinded_path=paths[idx], blinded_path_idx=idx)

        def paths():
            return [p for _idx, p in paysession.get_blinded_paths_to_try()]
        with patch.object(w, 'uses_trampoline', return_value=False):
            # error from the introduction node: discard the path but keep the session alive
            await w._process_htlc_log(
                paysession=paysession, htlc_log=htlc_log(1, 0), is_forwarding_trampoline=False)
            self.assertEqual([path_b], paths())
            self.assertEqual(1, paysession.blinded_errors)
            # error before the introduction node concerns our route to it, the path stays usable
            with patch.object(w, 'handle_error_code_from_failed_htlc') as handle_mock:
                await w._process_htlc_log(
                    paysession=paysession, htlc_log=htlc_log(0, 1), is_forwarding_trampoline=False)
            handle_mock.assert_called_once()
            self.assertEqual([path_b], paths())
            # undecodable error from within the blinded path: discard
            await w._process_htlc_log(
                paysession=paysession, htlc_log=htlc_log(None, 1), is_forwarding_trampoline=False)
            self.assertEqual([], paths())
            self.assertEqual(2, paysession.blinded_errors)
            # a path of one node: the introduction node is the recipient, its answer ends the payment
            one = get_dummy_paths(first_node_id=path_a.path.first_node_id)[0]
            session_one = _make_blinded_paysession([one], uses_trampoline=False)
            with self.assertRaises(PaymentFailure) as c:
                await w._process_htlc_log(
                    paysession=session_one, htlc_log=htlc_log(1, 0, paths=(one,)), is_forwarding_trampoline=False)
            self.assertEqual('payment destination reported error: INVALID_ONION_BLINDING', str(c.exception))
            self.assertEqual([one], [p for _idx, p in session_one.get_blinded_paths_to_try()])
            self.assertEqual(0, session_one.blinded_errors)


# ---------------------------------------------------------------------------------------------------------------------
# Platurum (BR-615, plan v2 + edits E7, E8 of its check): a BOLT12 payment through the real pay loop of LNWallet, with
# peers and channels in memory (the harness of test_lnpeer.py). The node `ip` is the introduction node of the invoice's
# blinded paths, and its answer to each htlc is scripted: it fails it with a code, fails it with bytes nobody can read,
# holds it, or fulfills it - the htlc itself, its commitment, the decoding of the answer by alice and
# has_unresolved_sent_htlcs are the real code. The blinded hops behind `ip` are made up (a node of two hops or more
# means: the introduction node is not the recipient). The expected values are worked out by hand in each docstring.

FORWARDS = {SimpleConfig.EXPERIMENTAL_LN_FORWARD_PAYMENTS: True}
#   alice -- ip
DIRECT = {'alice': {'channels': {'ip': [low_fee_channel.copy()]}}, 'ip': {}}
#   alice -- x -- ip          x charges 1000 msat + 100 ppm on x -> ip (its cltv delta: 144, Channel.forwarding_cltv_delta)
VIA_X = {
    'alice': {'channels': {'x': [low_fee_channel.copy()]}},
    'x': {'channels': {'ip': [{**low_fee_channel, 'local_base_fee_msat': 1000, 'local_fee_rate_millionths': 100}]},
          'config': FORWARDS},
    'ip': {},
}
#   alice == ip               two channels (a split over both)
DIRECT2 = {'alice': {'channels': {'ip': [low_fee_channel.copy(), low_fee_channel.copy()]}}, 'ip': {}}
#   alice -- ip, alice -- t   (with trampoline: t is another peer that could be a trampoline)
TWO_PEERS = {'alice': {'channels': {'ip': [low_fee_channel.copy()], 't': [low_fee_channel.copy()]}}, 'ip': {}, 't': {}}
ISSUER_PRIV = bytes.fromhex('11' * 32)
T_RECIPIENT_UNAVAILABLE = 'The recipient is unavailable right now or cannot receive this amount. Try again later.'


class Done(Exception): pass


def payinfo(*, base=0, ppm=0, cltv=144, htlc_min=1, htlc_max=10 ** 10) -> BlindedPayInfo:
    return BlindedPayInfo(fee_base_msat=base, fee_proportional_millionths=ppm, cltv_expiry_delta=cltv,
                          htlc_minimum_msat=htlc_min, htlc_maximum_msat=htlc_max, features=LnFeatures(0))


def blinded_path(first_node_id: bytes, info: BlindedPayInfo, *, hops: int = 2, data_len: int = 5,
                 last_data_len: int = None) -> BlindedPathInfo:
    """a path starting at first_node_id, with `hops` made-up blinded hops (2 or more: first_node_id is not the
    recipient); the last hop's encrypted data of last_data_len bytes, if given"""
    lens = [data_len] * hops
    if last_data_len is not None:
        lens[-1] = last_data_len
    return BlindedPathInfo(
        path=BlindedPath(
            first_node_id=first_node_id,
            first_path_key=ECPrivkey.generate_random_key().get_public_key_bytes(),
            num_hops=hops.to_bytes(1, 'big'),
            path=[BlindedPathHop(blinded_node_id=ECPrivkey.generate_random_key().get_public_key_bytes(),
                                 enclen=n, encrypted_recipient_data=os.urandom(n))
                  for n in lens]),
        payinfo=info)


class TestBolt12Payment(test_lnpeer.TestPeer):

    # -- the harness --

    def _setup(self, graph_definition):
        self.graph = self.prepare_chans_and_peers_in_graph(copy.deepcopy(graph_definition))
        self.alice = self.graph.workers['alice']
        self.ip = self.graph.workers['ip'].node_keypair.pubkey
        for (a, b), chans in self.graph.channels.items():
            if a < b and 'alice' not in (a, b):
                for chan_ab, chan_ba in zip(chans, self.graph.channels[(b, a)]):
                    inject_chan_into_gossipdb(channel_db=self.alice.channel_db, chanAB=chan_ab, chanBA=chan_ba)
        self.preimages = {}  # payment hash -> preimage, of the invoices made here
        self.sent = []  # (payment hash, index of the blinded path, amount to the recipient, route) of alice's htlcs
        self.at_ip = []  # every htlc ip got: dict(peer, chan, htlc, payload, onion_hex)
        self.ip_script = lambda entry: ('fulfill',)
        self.htlc_at_ip = asyncio.Event()
        self.requests = 0
        self.invoices = []  # what the fake request returns, in order (an exception is raised)
        self.reasons = []
        self.cltv_sent = []

        def on_failed(*args):
            wallet, key, reason = args[-3:]
            if wallet is self.alice.wallet:
                self.reasons.append((key, reason))
        self._on_failed = on_failed  # (callbacks are held weakly)
        util.register_callback(on_failed, ['payment_failed'])
        self.addCleanup(util.unregister_callback, on_failed)

        orig_pay_to_route = self.alice.pay_to_route

        async def pay_to_route(*, paysession, sent_htlc_info, **kwargs):
            shi = sent_htlc_info
            self.sent.append((paysession.payment_hash, shi.blinded_path_idx, shi.amount_receiver_msat, shi.route))
            return await orig_pay_to_route(paysession=paysession, sent_htlc_info=sent_htlc_info, **kwargs)
        self.alice.pay_to_route = pay_to_route
        self._script_ip()

    def _script_ip(self):
        node = self.graph.workers['ip']
        orig_update = node.update_or_create_mpp_with_received_htlc

        def update_or_create_mpp_with_received_htlc(*, payment_key, **kwargs):
            if payment_key == 'scripted':
                return  # held by the script: no htlc set
            return orig_update(payment_key=payment_key, **kwargs)
        node.update_or_create_mpp_with_received_htlc = update_or_create_mpp_with_received_htlc
        for (a, b), peer in self.graph.peers.items():
            if a != 'ip':
                continue

            def check(*, chan, htlc, processed_onion, outer_onion_payment_secret=None, peer=peer):
                entry = dict(peer=peer, chan=chan, htlc=htlc, payload=processed_onion.hop_data.payload,
                             onion_hex=chan.unfulfilled_htlcs[htlc.htlc_id])
                self.at_ip.append(entry)
                self.htlc_at_ip.set()
                action = self.ip_script(entry)
                if action[0] == 'fail':
                    raise OnionRoutingFailure(code=action[1], data=b'')
                if action[0] == 'fail_raw':
                    asyncio.get_running_loop().call_soon(self.fail_raw, entry)
                elif action[0] == 'malformed':
                    asyncio.get_running_loop().call_soon(lambda: peer.fail_malformed_htlc(
                        chan=chan, htlc_id=htlc.htlc_id, reason=OnionParsingError(data=os.urandom(32))))
                elif action[0] == 'fulfill':
                    asyncio.get_running_loop().call_soon(self.fulfill, entry)
                else:
                    assert action[0] == 'hold', action
                return 'scripted'
            peer._check_unfulfilled_htlc = check

    def fail_at_ip(self, entry, code):
        peer = entry['peer']
        error_bytes = OnionRoutingFailure(code=code, data=b'').to_wire_msg(
            peer._parse_onion_packet(entry['onion_hex']), peer.privkey, peer.network.get_local_height())
        peer.fail_htlc(chan=entry['chan'], htlc_id=entry['htlc'].htlc_id, error_bytes=error_bytes)

    def fail_raw(self, entry):
        """an answer encrypted for nobody on alice's route: what a node behind the introduction node would send"""
        entry['peer'].fail_htlc(chan=entry['chan'], htlc_id=entry['htlc'].htlc_id, error_bytes=os.urandom(292))

    def fulfill(self, entry):
        entry['peer']._fulfill_htlc(entry['chan'], entry['htlc'].htlc_id, self.preimages[entry['htlc'].payment_hash])

    def _fake_requests(self):
        """alice's request_bolt12_invoice returns self.invoices one by one (the request is part 2's, measured there)"""
        async def request_bolt12_invoice(offer, *, amount_msat, **kwargs):
            self.requests += 1
            item = self.invoices.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        self.alice.request_bolt12_invoice = request_bolt12_invoice

    def _given_splits(self, splits: dict):
        """{i: [amounts]}: the i-th call (from 0) of alice's suggest_payment_splits returns those parts on her first
        channel; every other call returns the wallet's own"""
        orig = self.alice.suggest_payment_splits
        calls = []

        def suggest_payment_splits(*, amount_msat, **kwargs):
            i = len(calls)
            calls.append(amount_msat)
            if i in splits:
                chan = list(self.alice.channels.values())[0]
                config = SplitConfig({(chan.channel_id, chan.node_id): list(splits[i])})
                return [SplitConfigRating(config=config, rating=0)]
            return orig(amount_msat=amount_msat, **kwargs)
        self.alice.suggest_payment_splits = suggest_payment_splits

    def invoice(self, paths: Sequence[BlindedPathInfo], *, amount_msat: int = 1_000_000, mpp: bool = False,
                created_at: int = None, relative_expiry: int = 7200) -> Tuple[BOLT12Invoice, bytes]:
        """an invoice for an invoice request of alice's, as a recipient makes it (signed by the issuer)"""
        issuer = ECPrivkey(ISSUER_PRIV).get_public_key_bytes()
        offer = BOLT12Offer(offer_description='coffee', offer_chains=[constants.net.rev_genesis_bytes()], offer_issuer_id=issuer)
        invreq, _key = self.alice.create_bolt12_invoice_request(offer, amount_msat=amount_msat)
        repeated = {f.name: getattr(invreq, f.name) for f in dataclasses.fields(BOLT12InvoiceRequest)
                    if not f.name.startswith('_')}
        preimage = os.urandom(32)
        self.preimages[sha256(preimage)] = preimage
        b12 = BOLT12Invoice(
            **repeated,
            _unknown_records={},
            invoice_paths=tuple(p.path for p in paths),
            invoice_blindedpay=tuple(p.payinfo for p in paths),
            invoice_created_at=created_at if created_at is not None else int(time.time()),
            invoice_relative_expiry=relative_expiry,
            invoice_payment_hash=sha256(preimage),
            invoice_amount=amount_msat,
            invoice_node_id=issuer,
            invoice_features=LnFeatures.BASIC_MPP_OPT if mpp else None,
        )
        tlv = b12.encode(signing_key=ISSUER_PRIV)
        return BOLT12Invoice.decode(tlv), tlv

    @staticmethod
    def as_invoice(item) -> Invoice:
        return Invoice.from_bech32(bolt12_tlv_bytes_to_bech32(item[1], BOLT12Invoice))

    async def _run(self, scenario):
        async def f():
            async with OldTaskGroup() as group:
                for peer in self.graph.peers.values():
                    await group.spawn(peer._message_loop())
                    await group.spawn(peer.htlc_switch())
                for peer in self.graph.peers.values():
                    await peer.initialized
                await group.spawn(scenario())
        with self.assertRaises(Done):
            await f()

    def unresolved(self, payment_hash) -> int:
        """alice's htlcs of payment_hash not irrevocably removed yet"""
        return sum(1 for chan in self.alice.channels.values()
                   for htlc in chan.hm.get_all_not_irrevocably_removed_htlcs(htlc_proposer=LOCAL)
                   if htlc.payment_hash == payment_hash)

    def sent_paths(self, payment_hash=None) -> list:
        return [idx for h, idx, _a, _r in self.sent if payment_hash is None or h == payment_hash]

    async def offer_pay(self, amount_msat: int = 1_000_000, **kwargs):
        offer = BOLT12Offer(offer_description='coffee', offer_chains=[constants.net.rev_genesis_bytes()], offer_issuer_id=ECPrivkey(ISSUER_PRIV).get_public_key_bytes())
        return await self.alice.pay_bolt12_offer(offer, amount_msat=amount_msat, **kwargs)

    async def _pay(self, coro_fn):
        """runs coro_fn() as the scenario; self.result: what it returned, or the exception it raised"""
        async def scenario():
            try:
                self.result = await coro_fn()
            except Exception as e:
                self.result = e
            raise Done()
        await self._run(scenario)
        return self.result

    def _answers(self, *actions):
        it = iter(actions)
        self.ip_script = lambda entry: next(it)

    # -- the owner's order (plan v2 A4) --

    async def test_r1_invalid_onion_blinding_at_the_introduction_node_takes_the_next_path(self):
        """A4 arrow 1: paths A (fee 0) and B (fee 10 msat), both of two hops from ip. ip answers A's htlc with
        invalid_onion_blinding: A is discarded, B is tried (ip fulfills it). Expected: paid, htlcs over A then B, one
        request."""
        self._setup(DIRECT)
        self._fake_requests()
        a, b = blinded_path(self.ip, payinfo()), blinded_path(self.ip, payinfo(base=10))
        self.invoices = [self.invoice([a, b])]
        self._answers(('fail', OnionFailureCode.INVALID_ONION_BLINDING), ('fulfill',))
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([0, 1], self.sent_paths())
        self.assertEqual(1, self.requests)

    async def test_r2_an_answer_nobody_can_read_takes_the_next_path(self):
        """A4 arrow 2: ip passes on an answer encrypted for nobody on alice's route (what a blinded hop behind it would
        send): A is discarded, B is tried. Expected: paid over A then B, one request."""
        self._setup(DIRECT)
        self._fake_requests()
        a, b = blinded_path(self.ip, payinfo()), blinded_path(self.ip, payinfo(base=10))
        self.invoices = [self.invoice([a, b])]
        self._answers(('fail_raw',), ('fulfill',))
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([0, 1], self.sent_paths())
        self.assertEqual(1, self.requests)

    async def test_r2b_a_malformed_answer_of_our_peer_the_introduction_node_takes_the_next_path(self):
        """A4 arrow 2 (the third trigger): ip, alice's peer, answers update_fail_malformed_htlc: A is discarded, B is
        tried. Expected: paid over A then B, one request."""
        self._setup(DIRECT)
        self._fake_requests()
        a, b = blinded_path(self.ip, payinfo()), blinded_path(self.ip, payinfo(base=10))
        self.invoices = [self.invoice([a, b])]
        self._answers(('malformed',), ('fulfill',))
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([0, 1], self.sent_paths())
        self.assertEqual(1, self.requests)

    async def _one_hop_answer(self, code, reason):
        self._setup(DIRECT)
        self._fake_requests()
        a, b = blinded_path(self.ip, payinfo(), hops=1), blinded_path(self.ip, payinfo(base=10), hops=1)
        item = self.invoice([a, b])
        self.invoices = [item]
        self._answers(('fail', code))
        result = await self._pay(self.offer_pay)
        self.assertEqual(False, result[0])
        self.assertEqual([0], self.sent_paths())
        self.assertEqual(1, self.requests)
        self.assertEqual([(item[0].invoice_payment_hash.hex(), reason)], self.reasons)

    async def test_r3_on_a_path_of_one_node_the_recipients_answer_ends_the_payment(self):
        """A4 arrow 3: paths A and B of ONE hop (ip is the recipient). ip answers
        incorrect_or_unknown_payment_details: the payment ends with ip's answer as the reason; B is never tried, no new
        request."""
        await self._one_hop_answer(
            OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS,
            'The recipient did not accept the payment: this invoice may already be paid, cancelled or expired. The money '
            'returns to your wallet.')

    async def test_r3b_on_a_path_of_one_node_even_invalid_onion_blinding_ends_the_payment(self):
        """A4 arrow 3: as r3, ip answering invalid_onion_blinding: still the recipient's answer"""
        await self._one_hop_answer(
            OnionFailureCode.INVALID_ONION_BLINDING, 'payment destination reported error: INVALID_ONION_BLINDING')

    async def test_r4_a_failure_before_the_introduction_node_keeps_the_path(self):
        """A4 arrow 4: alice -- x -- ip and alice -- y -- ip; one path A (two hops from ip). x answers
        temporary_node_failure: that concerns the route, not the path; the next htlc goes over y, along A again (ip
        fulfills). Expected: paid, both htlcs along path 0, one request."""
        graph = copy.deepcopy(VIA_X)
        graph['alice']['channels']['y'] = [low_fee_channel.copy()]
        graph['y'] = {'channels': {'ip': [{**low_fee_channel, 'local_base_fee_msat': 5000}]}, 'config': FORWARDS}
        self._setup(graph)
        self._fake_requests()
        x = self.graph.workers['x']
        orig = x._maybe_forward_htlc
        refused = []

        async def fwd(*, incoming_chan, htlc, processed_onion):
            if not refused:
                refused.append(htlc)
                raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_NODE_FAILURE, data=b'')
            return await orig(incoming_chan=incoming_chan, htlc=htlc, processed_onion=processed_onion)
        x._maybe_forward_htlc = fwd
        self.invoices = [self.invoice([blinded_path(self.ip, payinfo())])]
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([0, 0], self.sent_paths())
        names = {w.node_keypair.pubkey: n for n, w in self.graph.workers.items()}
        self.assertEqual(['x', 'y'], [names[r[0].end_node] for _h, _i, _a, r in self.sent])
        self.assertEqual(1, self.requests)

    async def test_r5_paths_used_up_one_new_invoice_paid(self):
        """A4 arrow 5: the invoice's one path fails inside the blinded part: no path left; the htlc has resolved, so
        ONE new invoice is requested and paid. Expected: paid; two requests; one htlc of each invoice."""
        self._setup(DIRECT)
        self._fake_requests()
        first, second = self.invoice([blinded_path(self.ip, payinfo())]), self.invoice([blinded_path(self.ip, payinfo())])
        self.invoices = [first, second]
        self._answers(('fail', OnionFailureCode.INVALID_ONION_BLINDING), ('fulfill',))
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual(2, self.requests)
        self.assertEqual([0], self.sent_paths(first[0].invoice_payment_hash))
        self.assertEqual([0], self.sent_paths(second[0].invoice_payment_hash))

    def _record_succeeded(self) -> list:
        """the keys of alice's wallet's `payment_succeeded` events, in order"""
        keys = []

        def on_succeeded(wallet, key):
            if wallet is self.alice.wallet:
                keys.append(key)
        self._on_succeeded = on_succeeded  # (callbacks are held weakly)
        util.register_callback(on_succeeded, ['payment_succeeded'])
        self.addCleanup(util.unregister_callback, on_succeeded)
        return keys

    async def test_n1_a_paid_offer_tells_payment_succeeded_once(self):
        """BR-655 (track pay-notice): the wallet's success notice (main.qml's onPaymentSucceeded) is the core's event
        `payment_succeeded`; an offer paid through the real LNWallet.pay_bolt12_offer emits it exactly once, with the
        paid invoice's payment hash as its key — so the notice can tell the offer's page from any other"""
        self._setup(DIRECT)
        self._fake_requests()
        keys = self._record_succeeded()
        self.invoices = [self.invoice([blinded_path(self.ip, payinfo())])]
        paid = self.invoices[0][0].invoice_payment_hash.hex()
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([paid], keys)

    async def test_n2_a_second_invoice_paid_tells_payment_succeeded_once_with_its_key(self):
        """BR-655: as n1 when the first invoice's path is used up and a second invoice is paid (r5): one event, the
        second invoice's key (the first invoice failed; its key never succeeds)"""
        self._setup(DIRECT)
        self._fake_requests()
        keys = self._record_succeeded()
        first, second = self.invoice([blinded_path(self.ip, payinfo())]), self.invoice([blinded_path(self.ip, payinfo())])
        self.invoices = [first, second]
        self._answers(('fail', OnionFailureCode.INVALID_ONION_BLINDING), ('fulfill',))
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([second[0].invoice_payment_hash.hex()], keys)

    async def test_r6_the_new_invoice_used_up_too_recipient_unavailable(self):
        """A4 arrow 6: both invoices' paths fail inside the blinded part. Expected: RecipientUnavailable, exactly two
        requests (never a third), one htlc of each invoice."""
        self._setup(DIRECT)
        self._fake_requests()
        first, second = self.invoice([blinded_path(self.ip, payinfo())]), self.invoice([blinded_path(self.ip, payinfo())])
        self.invoices = [first, second, self.invoice([blinded_path(self.ip, payinfo())])]
        self.ip_script = lambda entry: ('fail', OnionFailureCode.INVALID_ONION_BLINDING)
        result = await self._pay(self.offer_pay)
        self.assertIsInstance(result, RecipientUnavailable)
        self.assertEqual(2, self.requests)
        self.assertEqual([0], self.sent_paths(first[0].invoice_payment_hash))
        self.assertEqual([0], self.sent_paths(second[0].invoice_payment_hash))
        self.assertEqual(T_RECIPIENT_UNAVAILABLE, str(result))

    async def test_r7_the_new_request_fails_recipient_unavailable(self):
        """A4 arrow 7: the first invoice is used up, the new request gets no answer. Expected: RecipientUnavailable,
        two requests, one htlc."""
        self._setup(DIRECT)
        self._fake_requests()
        self.invoices = [self.invoice([blinded_path(self.ip, payinfo())]),
                         Bolt12RequestError(RequestFailure.NO_ANSWER, None)]
        self.ip_script = lambda entry: ('fail', OnionFailureCode.INVALID_ONION_BLINDING)
        result = await self._pay(self.offer_pay)
        self.assertIsInstance(result, RecipientUnavailable)
        self.assertEqual(2, self.requests)
        self.assertEqual(1, len(self.sent))

    async def test_r8_mixed_a_blinded_failure_and_a_path_we_cannot_use_one_new_invoice(self):
        """E5 (the coordinator's rule): path A fails inside the blinded part; path B takes htlcs of at most 500 000
        msat and the invoice (1 000 000 msat) has no MPP: no configuration is left. Expected: ONE new invoice,
        paid; two requests."""
        self._setup(DIRECT)
        self._fake_requests()
        a, b = blinded_path(self.ip, payinfo()), blinded_path(self.ip, payinfo(htlc_max=500_000))
        self.invoices = [self.invoice([a, b]), self.invoice([blinded_path(self.ip, payinfo())])]
        self._answers(('fail', OnionFailureCode.INVALID_ONION_BLINDING), ('fulfill',))
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual(2, self.requests)

    async def test_r9_no_blinded_failure_no_new_invoice(self):
        """E5: the invoice's one path takes htlcs of at most 500 000 msat, the invoice is for 1 000 000 msat without
        MPP, and nothing failed in a blinded part. Expected: the payment ends as today (not paid), one request, no
        htlc."""
        self._setup(DIRECT)
        self._fake_requests()
        self.invoices = [self.invoice([blinded_path(self.ip, payinfo(htlc_max=500_000))])]
        result = await self._pay(self.offer_pay)
        self.assertEqual(False, result[0])
        self.assertEqual(1, self.requests)
        self.assertEqual([], self.sent)

    async def test_r10_per_part_limits_split_without_a_new_invoice(self):
        """E7: two paths, each taking htlcs of at most 60 000 000 msat (60 %); the invoice is for 100 000 000 msat with
        MPP (suggest_splits makes parts of 10 000 000 msat or more only); nothing failed; alice has two channels to ip.
        ip fulfills once the parts sum to the amount. Expected: paid in two parts or more, each at most 60 000 000
        msat, one request."""
        self._setup(DIRECT2)
        self._fake_requests()
        self.invoices = [self.invoice([blinded_path(self.ip, payinfo(htlc_max=60_000_000)),
                                       blinded_path(self.ip, payinfo(htlc_max=60_000_000))],
                                      amount_msat=100_000_000, mpp=True)]

        def script(entry):
            held = [e for e in self.at_ip if e['htlc'].payment_hash == entry['htlc'].payment_hash]
            if sum(e['htlc'].amount_msat for e in held) >= 100_000_000:
                for e in held:
                    asyncio.get_running_loop().call_soon(self.fulfill, e)
            return ('hold',)
        self.ip_script = script
        result = await self._pay(partial(self.offer_pay, amount_msat=100_000_000))
        self.assertEqual(True, result[0])
        self.assertGreaterEqual(len(self.sent), 2)
        self.assertTrue(all(a <= 60_000_000 for _h, _i, a, _r in self.sent), self.sent)
        self.assertEqual(1, self.requests)

    async def test_r11_a_path_listed_twice_is_discarded_twice(self):
        """N5: the invoice lists the same path twice. Each copy fails inside the blinded part: both are discarded (by
        index), then one new invoice is paid. Expected: htlcs of the first invoice along paths 0 and 1, two
        requests."""
        self._setup(DIRECT)
        self._fake_requests()
        a = blinded_path(self.ip, payinfo())
        first = self.invoice([a, a])
        self.invoices = [first, self.invoice([blinded_path(self.ip, payinfo())])]
        self._answers(('fail', OnionFailureCode.INVALID_ONION_BLINDING), ('fail', OnionFailureCode.INVALID_ONION_BLINDING),
                      ('fulfill',))
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([0, 1], self.sent_paths(first[0].invoice_payment_hash))
        self.assertEqual(2, self.requests)

    async def test_r12_the_new_invoice_refused_before_any_htlc_recipient_unavailable(self):
        """A4 arrow 7 (fix round 1, A-F5): the first invoice is used up; the new one has expired (made 7300 s ago, its
        expiry 7200 s), so pay_invoice refuses it before any htlc of it. Expected: RecipientUnavailable with its text
        (not the refusal itself), two requests, the one htlc of the first invoice only, no PaymentInfo of the second."""
        self._setup(DIRECT)
        self._fake_requests()
        first = self.invoice([blinded_path(self.ip, payinfo())])
        second = self.invoice([blinded_path(self.ip, payinfo())], created_at=int(time.time()) - 7300,
                              relative_expiry=7200)
        self.invoices = [first, second]
        self.ip_script = lambda entry: ('fail', OnionFailureCode.INVALID_ONION_BLINDING)
        result = await self._pay(self.offer_pay)
        self.assertIsInstance(result, RecipientUnavailable)
        self.assertEqual(T_RECIPIENT_UNAVAILABLE, str(result))
        self.assertEqual(2, self.requests)
        self.assertEqual([first[0].invoice_payment_hash], [h for h, _i, _a, _r in self.sent])
        self.assertIsNone(self.alice.get_payment_info(second[0].invoice_payment_hash, direction=SENT))

    async def test_r13_after_a_blinded_failure_the_rest_is_split_over_the_paths_left(self):
        """E7, the half r10 does not reach (fix round 1, A-F3): alice == ip as in r10, an invoice of 100 000 000 msat
        (MPP) with path A (fee 0, no htlc limit) and paths B and C taking htlcs of at most 60 000 000 msat. The first
        split is given: one part of 100 000 000, which only A takes; ip answers it invalid_onion_blinding, so A is
        discarded. B and C cannot take the whole amount left in one htlc, but parts of it can: the paths left are
        judged per part, not by the outstanding amount. Expected: paid, with one request; after the htlc along A,
        htlcs along B and C only, each at most 60 000 000 msat, together 100 000 000."""
        self._setup(DIRECT2)
        self._fake_requests()
        self._given_splits({0: [100_000_000]})
        first = self.invoice([blinded_path(self.ip, payinfo()),
                              blinded_path(self.ip, payinfo(htlc_max=60_000_000)),
                              blinded_path(self.ip, payinfo(htlc_max=60_000_000))],
                             amount_msat=100_000_000, mpp=True)
        self.invoices = [first, self.invoice([blinded_path(self.ip, payinfo())], amount_msat=100_000_000, mpp=True)]

        def script(entry):
            if len(self.at_ip) == 1:
                return ('fail', OnionFailureCode.INVALID_ONION_BLINDING)
            held = [e for e in self.at_ip[1:] if e['htlc'].payment_hash == entry['htlc'].payment_hash]
            if sum(e['htlc'].amount_msat for e in held) >= 100_000_000:
                for e in held:
                    asyncio.get_running_loop().call_soon(self.fulfill, e)
            return ('hold',)
        self.ip_script = script
        result = await self._pay(partial(self.offer_pay, amount_msat=100_000_000))
        self.assertEqual((True, 1), (result if isinstance(result, Exception) else result[0], self.requests))
        h1 = first[0].invoice_payment_hash
        self.assertEqual(0, self.sent_paths(h1)[0])
        self.assertEqual([], [i for i in self.sent_paths(h1)[1:] if i not in (1, 2)])
        after_a = [a for h, _i, a, _r in self.sent if h == h1][1:]
        self.assertEqual([], [a for a in after_a if a > 60_000_000])
        self.assertEqual(100_000_000, sum(after_a))

    # -- the gate: one call never pays two invoices (plan v2 table В; E1) --

    def _waits(self):
        """self.waiting is set once pay_bolt12_offer waits for the htlcs of a used up invoice"""
        self.waiting = asyncio.Event()
        orig = self.alice._wait_for_sent_htlcs_to_resolve

        async def wait(payment_hash, *, timeout):
            self.waiting.set()
            return await orig(payment_hash, timeout=timeout)
        self.alice._wait_for_sent_htlcs_to_resolve = wait

    async def _reached(self, event: asyncio.Event, *, seconds: float = 10):
        """event is set within `seconds` (else the cell fails: not a hang)"""
        try:
            await asyncio.wait_for(event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            self.assertTrue(event.is_set(), 'pay_bolt12_offer never waited for the htlcs of the used up invoice')

    async def _until(self, predicate, *, seconds: float = 5):
        """the event loop runs until predicate() (at most `seconds`)"""
        deadline = time.monotonic() + seconds
        while not predicate():
            self.assertLess(time.monotonic(), deadline, 'not reached in time')
            await asyncio.sleep(0.01)

    async def _gate(self, last: str):
        """a one-path invoice of 900 000 msat (MPP) paid in three parts of 300 000 msat: part 1 fails inside the
        blinded part (the path is used up), part 2 is held and fails while alice waits, part 3 is held; then `last`
        happens to part 3 (fail / fulfill / nothing). self.requests_while_held: the requests counted while part 3 was
        still held after part 2 failed."""
        self._setup(DIRECT)
        self._fake_requests()
        self._waits()
        self._given_splits({0: [300_000, 300_000, 300_000]})
        self.alice.PAYMENT_TIMEOUT = 3
        first = self.invoice([blinded_path(self.ip, payinfo())], amount_msat=900_000, mpp=True)
        self.invoices = [first, self.invoice([blinded_path(self.ip, payinfo())], amount_msat=900_000)]
        h1 = first[0].invoice_payment_hash
        self._answers(('fail', OnionFailureCode.INVALID_ONION_BLINDING), ('hold',), ('hold',), ('fulfill',))

        async def go():
            offer = BOLT12Offer(offer_description='coffee', offer_chains=[constants.net.rev_genesis_bytes()], offer_issuer_id=ECPrivkey(ISSUER_PRIV).get_public_key_bytes())
            task = asyncio.ensure_future(self.alice.pay_bolt12_offer(offer, amount_msat=900_000))
            await self._reached(self.waiting)
            self.assertEqual(3, len(self.at_ip))
            self.fail_at_ip(self.at_ip[1], OnionFailureCode.TEMPORARY_NODE_FAILURE)
            await self._until(lambda: self.unresolved(h1) == 1)
            await asyncio.sleep(0.2)
            self.requests_while_held = self.requests
            if last == 'fail':
                self.fail_at_ip(self.at_ip[2], OnionFailureCode.TEMPORARY_NODE_FAILURE)
            elif last == 'fulfill':
                self.fulfill(self.at_ip[2])
            try:
                return await task
            finally:
                if last == 'nothing':
                    self.fail_at_ip(self.at_ip[2], OnionFailureCode.TEMPORARY_NODE_FAILURE)
                    await self._until(lambda: not self.alice.has_unresolved_sent_htlcs(h1))
        return await self._pay(go)

    async def test_g1_gate_two_old_parts_one_resolves_the_other_fails_later_one_new_invoice(self):
        """E1 (R-gate-MPP, variant A): while part 3 of the used up invoice is held, after part 2 failed during the
        wait: no new request (1). Once part 3 fails: exactly one new invoice, paid (2 requests)."""
        result = await self._gate('fail')
        self.assertEqual(1, self.requests_while_held)
        self.assertEqual(True, result[0])
        self.assertEqual(2, self.requests)

    async def test_g2_gate_the_held_old_part_is_fulfilled_success_without_a_new_invoice(self):
        """E1 (R-gate-MPP, variant B; R-late-win): part 3 of the used up invoice is fulfilled during the wait: the
        payment succeeded; no new request (1 in all)."""
        result = await self._gate('fulfill')
        self.assertEqual(1, self.requests_while_held)
        self.assertEqual(True, result[0])
        self.assertEqual(1, self.requests)

    async def test_g3_gate_an_old_part_still_held_at_the_deadline_recipient_unavailable(self):
        """R-gate: part 3 of the used up invoice is still held when the wait's deadline (PAYMENT_TIMEOUT, 3 s here)
        passes: RecipientUnavailable without a new request (1)."""
        result = await self._gate('nothing')
        self.assertIsInstance(result, RecipientUnavailable)
        self.assertEqual(1, self.requests)

    async def test_g4_cancelled_while_waiting_no_new_invoice(self):
        """table В: pay_bolt12_offer cancelled while it waits for an old part: no new request; its callback is
        unregistered."""
        self._setup(DIRECT)
        self._fake_requests()
        self._waits()
        self._given_splits({0: [450_000, 450_000]})
        first = self.invoice([blinded_path(self.ip, payinfo())], amount_msat=900_000, mpp=True)
        self.invoices = [first, self.invoice([blinded_path(self.ip, payinfo())], amount_msat=900_000)]
        self._answers(('fail', OnionFailureCode.INVALID_ONION_BLINDING), ('hold',))

        async def go():
            offer = BOLT12Offer(offer_description='coffee', offer_chains=[constants.net.rev_genesis_bytes()], offer_issuer_id=ECPrivkey(ISSUER_PRIV).get_public_key_bytes())
            before = util.callback_mgr.count_all_callbacks()
            task = asyncio.ensure_future(self.alice.pay_bolt12_offer(offer, amount_msat=900_000))
            await self._reached(self.waiting)
            await asyncio.sleep(0.1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.fail_at_ip(self.at_ip[1], OnionFailureCode.TEMPORARY_NODE_FAILURE)
            await self._until(lambda: not self.alice.has_unresolved_sent_htlcs(first[0].invoice_payment_hash))
            await asyncio.sleep(0.1)
            return before, util.callback_mgr.count_all_callbacks()
        before, after = await self._pay(go)
        self.assertEqual(1, self.requests)
        self.assertEqual(before, after)

    # -- the budget (plan v2 A3) --

    async def test_b1_the_blinded_fee_counts_in_flight_and_comes_back(self):
        """A3 + N1, the worked example of the plan: alice -- x -- ip, 1 000 000 msat, budget max(10 000, 1 %) = 10 000 msat.
        Path A: 1000 msat + 1000 ppm, cltv 221 -> F_b = 1000 + 1 000 000 * 1000 // 10^6 = 2000; ip gets 1 002 000;
        x (1000 + 100 ppm) takes 1000 + 1 002 000 * 100 // 10^6 = 1100: in flight 3100. ip fails it inside the blinded
        part: 0 in flight. Path B: 8000 msat, ppm 0: F_b = 8000, so path finding to ip may spend 10 000 - 8000 =
        2000 (with 3100 still counted it could not: 6900 < 8000); x takes 1000 + 1 008 000 * 100 // 10^6 = 1100 <=
        2000: paid."""
        self._setup(VIA_X)
        self._fake_requests()
        self.invoices = [self.invoice([blinded_path(self.ip, payinfo(base=1000, ppm=1000, cltv=221)),
                                       blinded_path(self.ip, payinfo(base=8000, cltv=221))])]
        seen = {}
        orig_route = self.alice.create_route_for_single_htlc

        def create_route_for_single_htlc(**kwargs):
            session = next(iter(self.alice._paysessions.values()))
            seen.setdefault('route_calls', []).append((kwargs['amount_msat'], kwargs['max_fee_msat'],
                                                       session.fee_msat_inflight))
            return orig_route(**kwargs)
        self.alice.create_route_for_single_htlc = create_route_for_single_htlc

        def script(entry):
            if len(self.at_ip) == 1:
                seen['inflight'] = next(iter(self.alice._paysessions.values())).fee_msat_inflight
                seen['at_ip'] = entry['htlc'].amount_msat
                return ('fail', OnionFailureCode.INVALID_ONION_BLINDING)
            seen['at_ip_2'] = entry['htlc'].amount_msat
            return ('fulfill',)
        self.ip_script = script
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual(3100, seen['inflight'])
        self.assertEqual(1_002_000, seen['at_ip'])
        self.assertEqual(1_008_000, seen['at_ip_2'])
        self.assertEqual([(1_002_000, 8000, 0), (1_008_000, 2000, 0)], seen['route_calls'])
        self.assertEqual([0, 1], self.sent_paths())

    async def test_b2_a_path_whose_fee_exceeds_the_budget_is_not_used(self):
        """A3: the one path costs 9000 + 1 000 000 * 2000 // 10^6 = 11 000 msat > the budget of 10 000: not used.
        Expected: no htlc, fee budget exceeded, one request."""
        self._setup(DIRECT)
        self._fake_requests()
        item = self.invoice([blinded_path(self.ip, payinfo(base=9000, ppm=2000))])
        self.invoices = [item]
        result = await self._pay(self.offer_pay)
        self.assertEqual(False, result[0])
        self.assertEqual([], self.sent)
        self.assertEqual([(item[0].invoice_payment_hash.hex(), 'Fee budget exceeded')], self.reasons)

    async def test_b3_a_path_whose_htlc_limits_do_not_fit_is_not_used(self):
        """A3: path 0 is the cheapest (fee 0) but takes htlcs of at most 999 999 msat; path 1 (fee 5000) takes the
        1 000 000. Expected: paid along path 1 only."""
        self._setup(DIRECT)
        self._fake_requests()
        self.invoices = [self.invoice([blinded_path(self.ip, payinfo(htlc_max=999_999)),
                                       blinded_path(self.ip, payinfo(base=5000))])]
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([1], self.sent_paths())

    async def test_b4_the_cltv_sent_is_the_offset_the_stored_one_zero(self):
        """E8: the final offset pinned to 100; alice -- x -- ip, x's cltv delta 144, a path of ONE hop (ip is the
        recipient), its cltv delta 221. At height h: alice's htlc expires at h + 100 + 221 + 144 = h + 465, ip's at
        h + 100 + 221 = h + 321, the recipient's payload says outgoing_cltv_value h + 100; the PaymentInfo stores 0."""
        self._setup(VIA_X)
        self._fake_requests()
        item = self.invoice([blinded_path(self.ip, payinfo(cltv=221), hops=1)])
        self.invoices = [item]
        sent_cltv = []
        peer = self.graph.peers[('alice', 'x')]
        orig_send = peer.send_htlc

        def send_htlc(**kwargs):
            sent_cltv.append(kwargs['cltv_abs'])
            return orig_send(**kwargs)
        peer.send_htlc = send_htlc
        h = self.alice.network.get_local_height()
        with patch('electrum.invoices.get_final_cltv_offset', return_value=100):
            result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([h + 465], sent_cltv)
        self.assertEqual(h + 321, self.at_ip[0]['htlc'].cltv_abs)
        self.assertEqual(h + 100, self.at_ip[0]['payload']['outgoing_cltv_value']['outgoing_cltv_value'])
        info = self.alice.get_payment_info(item[0].invoice_payment_hash, direction=SENT)
        self.assertEqual(0, info.min_final_cltv_delta)

    async def test_b5_an_onion_one_byte_too_large_takes_the_next_path(self):
        """E3 / F10: path A's blinded data is sized so that the payloads of its onion over alice -- ip come to exactly
        1301 bytes (BOLT 4's 1300 + 1), path B's to exactly 1300; A is cheaper. Expected: A is not used (no htlc), B is
        (paid); and the same 1300-byte payloads build a real onion while 1301 do not (InvalidPayloadSize)."""
        self._setup(DIRECT)
        self._fake_requests()
        chan = list(self.alice.channels.values())[0]
        route = self.alice.create_direct_route(amount_msat=1_000_000, channel=chan)

        def size(path):
            hops, _ids, _a, _c = calc_hops_data_for_blinded_payment(
                route_to_introduction_point=route, recipient_amount_msat=1_000_000,
                final_cltv_abs=self.alice.network.get_local_height() + 144, total_msat=1_000_000,
                invoice_blinded_path_info=path)
            return sum(len(h.to_bytes()) for h in hops)

        def sized(target, info):
            for data_len in range(100, 1300):
                p = blinded_path(self.ip, info, hops=2, data_len=500, last_data_len=data_len)
                if size(p) == target:
                    return p
            raise AssertionError(target)
        a, b = sized(1301, payinfo()), sized(1300, payinfo(base=10))
        for p, fits in ((b, True), (a, False)):
            build = partial(self.alice.create_onion_for_route, route=route, amount_msat=1_000_000,
                            total_msat=1_000_000, payment_hash=os.urandom(32), min_final_cltv_delta=144,
                            payment_secret=None, blinded_path_info=p)
            if fits:
                build()
            else:
                with self.assertRaises(InvalidPayloadSize):
                    build()
        self.invoices = [self.invoice([a, b])]
        with patch('electrum.invoices.get_final_cltv_offset', return_value=144):
            result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([1], self.sent_paths())

    async def test_b6_a_later_part_gets_its_share_of_what_the_blinded_fee_of_the_first_left(self):
        """A3, the share by amount of a split (fix round 1, A-F1/B-F2): 1 000 000 msat (MPP), the parts given as
        600 000 and 400 000 over alice -- ip; one path, 3000 msat + 5000 ppm; budget 10 000. The larger part is routed
        first, with 10 000 * 600 000 // 1 000 000 = 6000, and its blinded fee is 3000 + 3000 = 6000: 4000 is left for
        the other, whose blinded fee is 3000 + 2000 = 5000 - refused; equal shares of 5000 do not cover the 6000 of the
        larger. Expected: no htlc, not paid, the reason 'Fee budget exceeded'."""
        self._setup(DIRECT)
        self._fake_requests()
        self._given_splits({0: [600_000, 400_000]})
        item = self.invoice([blinded_path(self.ip, payinfo(base=3000, ppm=5000))], mpp=True)
        self.invoices = [item]
        result = await self._pay(self.offer_pay)
        self.assertEqual([], [e['htlc'].amount_msat for e in self.at_ip])
        self.assertEqual(False, result[0])
        self.assertEqual([(item[0].invoice_payment_hash.hex(), 'Fee budget exceeded')], self.reasons)

    async def test_b7_the_split_reserve_of_a_channel_to_the_introduction_node(self):
        """A3, acceptance 3 "also with a direct channel to the introduction node" (fix round 1, A-F2/B-F3): alice -- ip,
        1 000 000 msat (MPP) along a path from ip, budget 10 000. The split within the fee reserve gets for the channel
        to ip what it can send less its share of the budget, funds - funds * 10 000 // (1 000 000 + 10 000): not all of
        it, as a channel to the recipient of a BOLT11 payment (no route fee there) - the introduction node is not the
        recipient. Expected: paid; the first split asked for 1 000 000 with that amount for the channel."""
        self._setup(DIRECT)
        self._fake_requests()
        chan = list(self.alice.channels.values())[0]
        funds = int(chan.available_to_spend(LOCAL))
        calls, orig = [], lnworker_module.suggest_splits

        def recording(amount_msat, channels_with_funds, **kwargs):
            calls.append((amount_msat, dict(channels_with_funds)))
            return orig(amount_msat, channels_with_funds, **kwargs)
        self.invoices = [self.invoice([blinded_path(self.ip, payinfo(base=10))], mpp=True)]
        with patch.object(lnworker_module, 'suggest_splits', recording):
            result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual(1_000_000, calls[0][0])
        self.assertEqual(funds - funds * 10_000 // 1_010_000, calls[0][1][(chan.channel_id, chan.node_id)][0])

    # -- the introduction node (F8), trampoline (F9, E2) --

    async def test_f1_a_sciddir_introduction_node_is_read_from_the_map(self):
        """F8: the path names its introduction node by the channel x -- ip and the direction of ip in it (sciddir);
        alice's map has that channel. Expected: paid along that path, through x."""
        self._setup(VIA_X)
        self._fake_requests()
        chan = self.graph.channels[('x', 'ip')][0]
        x = self.graph.workers['x'].node_keypair.pubkey
        direction = 0 if self.ip < x else 1  # node_id_1 of a channel is the lesser id (BOLT 7)
        p = blinded_path(self.ip, payinfo())
        p = p._replace(path=dataclasses.replace(p.path, first_node_id=bytes([direction]) + bytes(chan.short_channel_id)))
        self.invoices = [self.invoice([p])]
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual([0], self.sent_paths())

    async def test_f2_unknown_and_own_introduction_nodes_are_left_out(self):
        """F8: one path by a channel alice's map does not know, one starting at alice herself: none is left. Expected:
        NoPathFound before anything is stored or sent."""
        self._setup(VIA_X)
        p1 = blinded_path(self.ip, payinfo())
        p1 = p1._replace(path=dataclasses.replace(p1.path, first_node_id=bytes([0]) + bytes(8)))
        p2 = blinded_path(self.alice.node_keypair.pubkey, payinfo())
        item = self.invoice([p1, p2])

        async def go():
            return await self.alice.pay_invoice(self.as_invoice(item))
        result = await self._pay(go)
        self.assertIsInstance(result, NoPathFound)
        self.assertEqual([], self.sent)
        self.assertIsNone(self.alice.get_payment_info(item[0].invoice_payment_hash, direction=SENT))

    async def test_f3_trampoline_only_over_a_channel_to_the_introduction_node(self):
        """F9 + E2: alice uses trampoline, with channels to ip and to t. The first split offered goes over t, the second
        over ip. Expected: paid over ip; the trampoline route is never built (0 calls)."""
        self._setup(TWO_PEERS)
        self._fake_requests()
        built = []
        orig = lnworker_module.create_trampoline_route_and_onion

        def counting(*args, **kwargs):
            built.append(1)
            return orig(*args, **kwargs)
        chan_t, chan_ip = self.graph.channels[('alice', 't')][0], self.graph.channels[('alice', 'ip')][0]
        orig_split = self.alice.suggest_payment_splits

        def suggest_payment_splits(*, amount_msat, **kwargs):
            return [SplitConfigRating(config=SplitConfig({(chan_t.channel_id, chan_t.node_id): [amount_msat]}), rating=0),
                    SplitConfigRating(config=SplitConfig({(chan_ip.channel_id, chan_ip.node_id): [amount_msat]}), rating=1)]
        self.alice.suggest_payment_splits = suggest_payment_splits
        self.invoices = [self.invoice([blinded_path(self.ip, payinfo())])]

        async def go():
            await self._activate_trampoline(self.alice)
            self.assertTrue(self.alice.uses_trampoline())
            with patch.object(lnworker_module, 'create_trampoline_route_and_onion', counting):
                return await self.offer_pay()
        result = await self._pay(go)
        self.assertEqual(True, result[0])
        self.assertEqual([], built)
        names = {w.node_keypair.pubkey: n for n, w in self.graph.workers.items()}
        self.assertEqual(['ip'], [names[r[0].end_node] for _h, _i, _a, r in self.sent])

    async def test_f4_trampoline_without_a_channel_to_an_introduction_node_refused(self):
        """F9: alice uses trampoline, her only channel goes to t; the path starts at ip. Expected:
        Bolt12NoDirectChannel before anything is stored or sent."""
        self._setup({'alice': {'channels': {'t': [low_fee_channel.copy()]}}, 't': {'channels': {'ip': [low_fee_channel.copy()]}}, 'ip': {}})
        item = self.invoice([blinded_path(self.ip, payinfo())])

        async def go():
            await self._activate_trampoline(self.alice)
            return await self.alice.pay_invoice(self.as_invoice(item))
        result = await self._pay(go)
        self.assertIsInstance(result, Bolt12NoDirectChannel)
        self.assertEqual([], self.sent)
        self.assertIsNone(self.alice.get_payment_info(item[0].invoice_payment_hash, direction=SENT))

    async def test_f5_with_trampoline_the_owners_order_holds_too(self):
        """A4 + F9 (fix round 1, B-F1): alice uses trampoline; the invoice's one path, from ip (her peer), fails inside
        the blinded part. Expected as without trampoline: one new invoice, paid (two requests, one htlc of each), and
        the first invoice's reason is RecipientUnavailable's text."""
        self._setup(DIRECT)
        self._fake_requests()
        first = self.invoice([blinded_path(self.ip, payinfo())])
        second = self.invoice([blinded_path(self.ip, payinfo())])
        self.invoices = [first, second]
        self._answers(('fail', OnionFailureCode.INVALID_ONION_BLINDING), ('fulfill',))
        trampoline = []

        async def go():
            await self._activate_trampoline(self.alice)
            trampoline.append(self.alice.uses_trampoline())
            return await self.offer_pay()
        result = await self._pay(go)
        self.assertEqual([True], trampoline)
        self.assertEqual((2, True), (self.requests, result if isinstance(result, Exception) else result[0]))
        self.assertEqual([(first[0].invoice_payment_hash.hex(), T_RECIPIENT_UNAVAILABLE)], self.reasons)
        self.assertEqual([0], self.sent_paths(first[0].invoice_payment_hash))
        self.assertEqual([0], self.sent_paths(second[0].invoice_payment_hash))

    # -- the invoice checked before any htlc (A5, E6), the fiat offer --

    async def test_v1_another_amount_refused_before_anything(self):
        """A5/E6: pay_invoice asked to pay 1 000 001 msat for an invoice of 1 000 000. Expected: Bolt12InvoiceRefused
        (an InvoiceError), no htlc, no PaymentInfo."""
        self._setup(DIRECT)
        item = self.invoice([blinded_path(self.ip, payinfo())])

        async def go():
            return await self.alice.pay_invoice(self.as_invoice(item), amount_msat=1_000_001)
        result = await self._pay(go)
        self.assertIsInstance(result, Bolt12InvoiceRefused)
        self.assertIsInstance(result, InvoiceError)
        self.assertEqual([], self.sent)
        self.assertIsNone(self.alice.get_payment_info(item[0].invoice_payment_hash, direction=SENT))

    async def test_v2_an_expired_invoice_refused_before_anything(self):
        """A5/E6, by the clock: an invoice made 7300 s ago with an expiry of 7200 s. Expected: InvoiceError 'This
        invoice has expired', no htlc, no PaymentInfo."""
        self._setup(DIRECT)
        item = self.invoice([blinded_path(self.ip, payinfo())], created_at=int(time.time()) - 7300, relative_expiry=7200)

        async def go():
            return await self.alice.pay_invoice(self.as_invoice(item))
        result = await self._pay(go)
        self.assertIsInstance(result, InvoiceError)
        self.assertEqual('This invoice has expired', str(result))
        self.assertEqual([], self.sent)
        self.assertIsNone(self.alice.get_payment_info(item[0].invoice_payment_hash, direction=SENT))

    async def test_v3_injected_a_required_feature_we_do_not_have_refused_before_anything(self):
        """A5/E6 — injected state: alice's own features are made to lack MPP (the real ones have it, so no real invoice
        reaches this check: decode and part 2 refuse first, cells v4); the invoice requires MPP (bit 16). Expected:
        IncompatibleLightningFeatures, no htlc, no PaymentInfo."""
        self._setup(DIRECT)
        b12, _tlv = self.invoice([blinded_path(self.ip, payinfo())])
        b12 = dataclasses.replace(b12, invoice_features=LnFeatures.BASIC_MPP_REQ, invoice_signature=None)
        item = (b12, b12.encode(signing_key=ISSUER_PRIV))
        self.alice.features = self.alice.features & ~(LnFeatures.BASIC_MPP_OPT | LnFeatures.BASIC_MPP_REQ)

        async def go():
            return await self.alice.pay_invoice(self.as_invoice(item))
        result = await self._pay(go)
        self.assertIsInstance(result, IncompatibleLightningFeatures)
        self.assertEqual([], self.sent)
        self.assertIsNone(self.alice.get_payment_info(b12.invoice_payment_hash, direction=SENT))

    async def test_v5_a_fiat_offer_no_message_no_htlc(self):
        """part 1's obligation, through the combined entry: an offer priced in USD. Expected: Bolt12RequestError
        (OFFER_NOT_REQUESTABLE), 0 onion messages handed to a peer, 0 htlcs."""
        self._setup(DIRECT)
        handed = []
        orig = onion_message.send_onion_message_to

        def counting(*args, **kwargs):
            handed.append(1)
            return orig(*args, **kwargs)
        offer = BOLT12Offer(offer_description='coffee', offer_chains=[constants.net.rev_genesis_bytes()], offer_amount=100, offer_currency='USD',
                            offer_issuer_id=ECPrivkey(ISSUER_PRIV).get_public_key_bytes())

        async def go():
            with patch.object(onion_message, 'send_onion_message_to', counting):
                return await self.alice.pay_bolt12_offer(offer, amount_msat=1_000_000)
        result = await self._pay(go)
        self.assertIsInstance(result, Bolt12RequestError)
        self.assertEqual(RequestFailure.OFFER_NOT_REQUESTABLE, result.kind)
        self.assertEqual([], handed)
        self.assertEqual([], self.sent)

    # -- BOLT11 as before (acceptance 6, table Б) --

    async def test_k1_a_bolt11_payment_stores_and_sends_as_before(self):
        """acceptance 6: a BOLT11 invoice with min_final_cltv_delta 144 paid alice -> bob: the PaymentInfo stores 144,
        the htlc expires at h + 144 + 3 (MIN_FINAL_CLTV_DELTA_BUFFER_PAYMENT), bob's own invoice"""
        self.graph = self.prepare_chans_and_peers_in_graph(
            {'alice': {'channels': {'bob': [low_fee_channel.copy()]}}, 'bob': {}})
        alice, bob = self.graph.workers['alice'], self.graph.workers['bob']
        peer = self.graph.peers[('alice', 'bob')]
        sent_cltv = []
        orig_send = peer.send_htlc

        def send_htlc(**kwargs):
            sent_cltv.append(kwargs['cltv_abs'])
            return orig_send(**kwargs)
        peer.send_htlc = send_htlc
        lnaddr, invoice = self.prepare_invoice(bob, amount_msat=1_000_000, min_final_cltv_delta=144)
        h = alice.network.get_local_height()

        async def go():
            return await alice.pay_invoice(invoice)
        result = await self._pay(go)
        self.assertEqual(True, result[0])
        self.assertEqual([h + 147], sent_cltv)
        self.assertEqual(144, alice.get_payment_info(lnaddr.paymenthash, direction=SENT).min_final_cltv_delta)

    # -- stored data (acceptance 7) --

    async def test_d1_the_wallet_file_after_a_bolt12_payment(self):
        """acceptance 7: after a paid BOLT12 invoice the wallet file is opened again by WalletDB (no migration:
        FINAL_SEED_VERSION is 75 since upstream 4.9.0); its PaymentInfo is an int-valued tuple that PaymentInfo.validate (the base code's
        class, unchanged) accepts, with min_final_cltv_delta 0; no invoice of it is stored."""
        self._setup(DIRECT)
        self._fake_requests()
        item = self.invoice([blinded_path(self.ip, payinfo())])
        self.invoices = [item]
        result = await self._pay(self.offer_pay)
        self.assertEqual(True, result[0])
        self.assertEqual(75, FINAL_SEED_VERSION)  # upstream-490: 4.9.0's upgrade 74 -> 75 (#11372)
        db = WalletDB(self.alice.wallet.db.dump(), storage=None, upgrade=True)
        h = item[0].invoice_payment_hash
        stored = db.get_dict('lightning_payments')[f'{h.hex()}:{int(SENT)}']
        info = PaymentInfo(payment_hash=h, amount_msat=stored[0], direction=SENT, status=stored[1],
                           min_final_cltv_delta=stored[2], expiry_delay=stored[3], creation_ts=stored[4],
                           invoice_features=LnFeatures(stored[5]))
        self.assertEqual((1_000_000, PR_PAID, 0), (info.amount_msat, info.status, info.min_final_cltv_delta))
        self.assertEqual([], [k for k, v in db.get_dict('invoices').items()
                              if str(getattr(v, 'lightning_invoice', None) or '').startswith('lni')])
        self.assertNotIn(h.hex(), db.get_dict('invoices'))


    # -- Platurum, track bolt12-offer (BR-616, plan v2 Р6, Р9а): the hook of the offer window, the question's race --

    async def test_r1_1_the_first_invoice_refused_through_the_call(self):
        """R1-1 (left by part 3): the FIRST invoice is refused by pay_invoice before any htlc (expired: made 7300 s ago,
        expiry 7200 s). Expected: the call raises that refusal as it is (InvoiceError 'This invoice has expired'), one
        request, no htlc."""
        self._setup(DIRECT)
        self._fake_requests()
        self.invoices = [self.invoice([blinded_path(self.ip, payinfo())], created_at=int(time.time()) - 7300,
                                      relative_expiry=7200)]
        result = await self._pay(self.offer_pay)
        self.assertIsInstance(result, InvoiceError)
        self.assertEqual('This invoice has expired', str(result))
        self.assertEqual((1, []), (self.requests, self.sent))

    async def test_h1_on_invoice_comes_before_anything_is_sent_for_each_invoice(self):
        """Р6: the first invoice used up, a second one paid (as r5). Expected order: the hook with the first hash, then
        its pay_invoice, then the hook with the second hash, then its pay_invoice."""
        self._setup(DIRECT)
        self._fake_requests()
        first, second = self.invoice([blinded_path(self.ip, payinfo())]), self.invoice([blinded_path(self.ip, payinfo())])
        self.invoices = [first, second]
        self._answers(('fail', OnionFailureCode.INVALID_ONION_BLINDING), ('fulfill',))
        order = []
        orig_pay_invoice = self.alice.pay_invoice

        async def pay_invoice(invoice, **kwargs):
            order.append(('pay', invoice.payment_hash))
            return await orig_pay_invoice(invoice, **kwargs)
        self.alice.pay_invoice = pay_invoice
        result = await self._pay(partial(self.offer_pay, on_invoice=lambda inv: order.append(('hook', inv.payment_hash))))
        self.assertEqual(True, result[0])
        h1, h2 = first[0].invoice_payment_hash, second[0].invoice_payment_hash
        self.assertEqual([('hook', h1), ('pay', h1), ('hook', h2), ('pay', h2)], order)

    async def test_h2_a_hook_that_raises_ends_the_call_before_any_htlc(self):
        self._setup(DIRECT)
        self._fake_requests()
        self.invoices = [self.invoice([blinded_path(self.ip, payinfo())])]

        def hook(inv):
            raise RuntimeError('the hook')
        result = await self._pay(partial(self.offer_pay, on_invoice=hook))
        self.assertEqual((RuntimeError, 'the hook', []), (type(result), str(result), self.sent))

    async def _consent_race(self, *, answer_first: bool):
        """the request's own wait resolved while the question is open (answer_first False), or the question answered
        "Connect" first (True); request_with_reply replaced by one that asks the question, then lets the invoice in"""
        self._setup(DIRECT)
        asked, cancelled, granted = [], [], []

        async def ask(node_id, address):
            asked.append(node_id)
            try:
                if answer_first:
                    return True
                await asyncio.sleep(60)
                return True
            except asyncio.CancelledError:
                cancelled.append(node_id)
                raise

        async def request_with_reply(*, wait, direct_consent, **kwargs):
            task = asyncio.ensure_future(direct_consent(b'\x02' * 33, None))
            await asyncio.sleep(0)   # the question is open
            if not answer_first:
                wait.future.set_result(('INVOICE', b'TLV'))
            granted.append(await task)
            if not wait.future.done():
                wait.future.set_result(('INVOICE', b'TLV'))
        self.alice.onion_message_manager.request_with_reply = request_with_reply
        offer = BOLT12Offer(offer_description='coffee', offer_chains=[constants.net.rev_genesis_bytes()],
                            offer_issuer_id=ECPrivkey(ISSUER_PRIV).get_public_key_bytes())
        got = await self.alice.request_bolt12_invoice(offer, amount_msat=1000, direct_consent=ask)
        return got, asked, cancelled, granted

    async def test_c1_the_invoice_first_withdraws_the_question(self):
        """Р9а: the invoice arrives while the person is asked. Expected: the question's coroutine is cancelled, the core
        gets "no" (False), the invoice is returned."""
        got, asked, cancelled, granted = await self._consent_race(answer_first=False)
        self.assertEqual((('INVOICE', b'TLV'), [b'\x02' * 33], [b'\x02' * 33], [False]),
                         (got, asked, cancelled, granted))

    async def test_c2_an_answer_first_is_the_answer(self):
        got, asked, cancelled, granted = await self._consent_race(answer_first=True)
        self.assertEqual((('INVOICE', b'TLV'), [b'\x02' * 33], [], [True]), (got, asked, cancelled, granted))


class TestBolt12InvoiceDecode(ElectrumTestCase):
    """E6: the real guards in front of _check_bolt12_invoice — an lni whose amount is not the one requested, or which
    requires an unknown feature, is no Invoice at all"""
    TESTNET = True

    def _lni(self, wallet, **changes) -> str:
        issuer = ECPrivkey(ISSUER_PRIV).get_public_key_bytes()
        offer = BOLT12Offer(offer_description='coffee', offer_chains=[constants.net.rev_genesis_bytes()], offer_issuer_id=issuer)
        invreq, _key = wallet.create_bolt12_invoice_request(offer, amount_msat=1_000_000)
        repeated = {f.name: getattr(invreq, f.name) for f in dataclasses.fields(BOLT12InvoiceRequest)
                    if not f.name.startswith('_')}
        b12 = BOLT12Invoice(
            **repeated, _unknown_records={}, invoice_paths=(blinded_path(issuer, payinfo()).path,),
            invoice_blindedpay=(payinfo(),), invoice_created_at=int(time.time()), invoice_payment_hash=os.urandom(32),
            invoice_amount=1_000_000, invoice_node_id=issuer)
        for name, value in changes.items():
            object.__setattr__(b12, name, value)  # past __post_init__: what a malicious recipient can sign
        return bolt12_tlv_bytes_to_bech32(b12.encode(signing_key=ISSUER_PRIV), BOLT12Invoice)

    async def test_v4_amount_other_than_requested_is_no_invoice(self):
        """invoice_amount 1 000 001 for an invoice request of 1 000 000: InvoiceError when read"""
        with self.assertRaises(InvoiceError):
            Invoice.from_bech32(self._lni(self.create_mock_lnwallet(name='payer'), invoice_amount=1_000_001))
        self.assertEqual(1_000_000, Invoice.from_bech32(self._lni(self.create_mock_lnwallet(name='payer2'))).get_amount_msat())

    async def test_v4b_unknown_required_feature_is_no_invoice(self):
        """an invoice requiring feature bit 100 (even, unknown): InvoiceError when read"""
        with self.assertRaises(InvoiceError):
            Invoice.from_bech32(self._lni(self.create_mock_lnwallet(name='payer'), invoice_features=LnFeatures(1 << 100)))


class TestOnionsOfThisTrack(ElectrumTestCase):
    """acceptance 2 and 6: the blinded onion we build, peeled with the BOLT 4 vector's keys; a BOLT11 onion built as by
    the base code"""
    TESTNET = True

    async def test_p1_our_onion_peeled_layer_by_layer_with_the_vectors_keys(self):
        """create_onion_for_route builds, with a session key of its own, the onion for the vector's route (us -> Alice
        -> Bob, the introduction node -> Carol, Dave, Eve blinded) for 100 000 msat at final cltv 749 000; each node peels
        its layer with the vector's key (a blinded node with its key blinded by the path key the vector gives it) and
        reads the vector's payload. Alice is to forward 110 125 msat (100 000 + 10 100 + 100 000 * 251 // 10^6 = 25,
        rounded down) at cltv 749 150."""
        vector = read_json_file(os.path.join(os.path.dirname(__file__), 'blinded-payment-onion-test.json'))
        gen, decrypt = vector['generate'], vector['decrypt']['hops']
        hops = gen['full_route']['hops']
        w = self.create_mock_lnwallet(name='payer')
        alice, bob = bfh(hops[0]['pubkey']), bfh(gen['blinded_route']['first_node_id'])
        route = [
            RouteEdge(start_node=w.node_keypair.pubkey, end_node=alice, short_channel_id=ShortChannelID(bytes(8)),
                      fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=0, node_features=0),
            RouteEdge(start_node=alice, end_node=bob,
                      short_channel_id=ShortChannelID.from_str(hops[0]['tlvs']['outgoing_channel_id']),
                      fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=0, node_features=0),
        ]
        blinded = gen['blinded_route']['hops']
        path = BlindedPathInfo(
            path=BlindedPath(first_node_id=bob, first_path_key=bfh(gen['blinded_route']['first_path_key']),
                             num_hops=bytes([len(blinded)]),
                             path=[BlindedPathHop(blinded_node_id=bfh(h['blinded_node_id']),
                                                  encrypted_recipient_data=bfh(h['encrypted_data']),
                                                  enclen=len(bfh(h['encrypted_data']))) for h in blinded]),
            payinfo=BlindedPayInfo(fee_base_msat=10100, fee_proportional_millionths=251, cltv_expiry_delta=150,
                                   htlc_minimum_msat=0, htlc_maximum_msat=10 ** 12, features=LnFeatures(0)))
        associated_data = bfh(gen['associated_data'])
        with patch.object(w.network, 'get_local_height', return_value=749_000 - 100):
            onion, amount_msat, cltv_abs, _session_key = w.create_onion_for_route(
                route=route, amount_msat=100_000, total_msat=150_000, payment_hash=associated_data,
                min_final_cltv_delta=100, payment_secret=None, blinded_path_info=path)
        self.assertEqual((110_125, 749_150), (amount_msat, cltv_abs))
        keys = [bfh(decrypt[0]['node_privkey']), bfh(decrypt[1]['node_privkey'])]  # Alice; Bob, the introduction node
        for i in (2, 3, 4):  # Carol, Dave, Eve: blinded by the path key the node before them passes on
            keys.append(blinding_privkey(bfh(decrypt[i]['node_privkey']), bfh(decrypt[i - 1]['next_path_key'])))
        packet = onion
        for i, key in enumerate(keys):
            processed = process_onion_packet(packet, key, associated_data=associated_data)
            self.assertEqual(hops[i]['payload'], processed.hop_data.to_bytes().hex()[:-64], hops[i]['alias'])
            packet = processed.next_packet
        self.assertTrue(processed.are_we_final)

    async def test_p2_a_bolt11_onion_is_built_as_by_the_base_code(self):
        """acceptance 6: a BOLT11 onion (us -> n1 -> n2, 1 000 000 msat, final delta 147, height 600 000, a fixed
        session key and payment secret) is byte for byte the one the base code builds: its sha256, the amount and the
        cltv were printed by this same cell run on fa18fde5b (a snapshot of the base with this cell only)"""
        w = self.create_mock_lnwallet(name='payer')
        n1 = ECPrivkey(bytes([1]) * 32).get_public_key_bytes()
        n2 = ECPrivkey(bytes([2]) * 32).get_public_key_bytes()
        route = [
            RouteEdge(start_node=w.node_keypair.pubkey, end_node=n1, short_channel_id=ShortChannelID.from_str('1x1x1'),
                      fee_base_msat=0, fee_proportional_millionths=0, cltv_delta=0, node_features=0),
            RouteEdge(start_node=n1, end_node=n2, short_channel_id=ShortChannelID.from_str('2x2x2'),
                      fee_base_msat=1000, fee_proportional_millionths=100, cltv_delta=40, node_features=0),
        ]
        with patch('electrum.crandom.get_rand_bytes', return_value=bytes(range(32))), \
                patch.object(w.network, 'get_local_height', return_value=600_000):
            onion, amount_msat, cltv_abs, _session_key = w.create_onion_for_route(
                route=route, amount_msat=1_000_000, total_msat=1_000_000, payment_hash=bytes([9]) * 32,
                min_final_cltv_delta=147, payment_secret=bytes([7]) * 32)
        print('B11-onion:', sha256(onion.to_bytes()).hex(), amount_msat, cltv_abs)
        self.assertEqual((BASE_B11_ONION_SHA256, BASE_B11_AMOUNT_MSAT, BASE_B11_CLTV_ABS),
                         (sha256(onion.to_bytes()).hex(), amount_msat, cltv_abs))

    async def test_p3_invalid_onion_blinding_has_its_name(self):
        """BOLT 4: invalid_onion_blinding is BADONION | PERM | 24 = 0x8000 + 0x4000 + 24 = 49176"""
        code = OnionFailureCode.from_int(49176)  # as an answer's code is read (get_failure_msg_from_onion_error)
        self.assertEqual('INVALID_ONION_BLINDING', OnionRoutingFailure(code=code, data=b'').code_name())

    async def test_l1_only_the_entry_requests_an_invoice(self):
        """linter (reads product files as text): in electrum/, request_bolt12_invoice is called only by
        LNWallet.pay_bolt12_offer — no other path can request a second invoice for one payment"""
        root = os.path.join(os.path.dirname(__file__), '..', 'electrum')
        calls = []
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                if name.endswith('.py'):
                    rel = os.path.relpath(os.path.join(dirpath, name), os.path.join(root, '..'))
                    with open(os.path.join(dirpath, name), encoding='utf-8') as f:
                        for line in f:
                            if 'request_bolt12_invoice(' in line and 'def request_bolt12_invoice(' not in line:
                                calls.append((rel, line.strip()))
        self.assertEqual([('electrum/lnworker.py', 'invoice_, invoice_tlv_ = await self.request_bolt12_invoice(')], calls)
