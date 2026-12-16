import dataclasses
import os
from typing import Optional, Sequence
from unittest.mock import patch

from electrum_ecc import ECPrivkey

from electrum.lnonion import BlindedPathInfo, BlindedPathHop, OnionFailureCode, OnionRoutingFailure
from electrum.lnrouter import RouteEdge
from electrum.lnutil import BlindedRoutingInfo, HtlcLog, LnFeatures, ShortChannelID, PaymentFailure
from electrum.lnworker import PaySession

from . import ElectrumTestCase
from .lnhelpers import get_dummy_paths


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
