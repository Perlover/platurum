# Electrum - Lightweight Bitcoin Client
# Copyright (c) 2023-2024 Thomas Voegtlin
#
# Permission is hereby granted, free of charge, to any person
# obtaining a copy of this software and associated documentation files
# (the "Software"), to deal in the Software without restriction,
# including without limitation the rights to use, copy, modify, merge,
# publish, distribute, sublicense, and/or sell copies of the Software,
# and to permit persons to whom the Software is furnished to do so,
# subject to the following conditions:
#
# The above copyright notice and this permission notice shall be
# included in all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
# EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
# MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
# NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS
# BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN
# ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
# CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

import asyncio
import copy
import io
import os
import threading
import time
import dataclasses
import random
from enum import Enum

from typing import TYPE_CHECKING, Optional, Sequence, NamedTuple, Tuple, Union, Callable, Awaitable, Collection

import electrum_ecc as ecc

from electrum.channel_db import get_mychannel_policy
from electrum.lnrouter import PathEdge, NoChannelPolicy
from electrum.logging import get_logger, Logger
from electrum.crypto import sha256, get_ecdh
from electrum.lnonion import (get_bolt04_onion_key, OnionPacket, process_onion_packet, blinding_privkey,
                              OnionHopsDataSingle, decrypt_onionmsg_data_tlv, encrypt_onionmsg_data_tlv,
                              get_shared_secrets_along_route, new_onion_packet, encrypt_hops_recipient_data,
                              next_blinding_from_shared_secret, BlindedPayInfo, BlindedPath, BlindedPathHop,
                              BlindedPathInfo)
from electrum.lnutil import (LnFeatures, MIN_FINAL_CLTV_DELTA_ACCEPTED, MAXIMUM_REMOTE_TO_SELF_DELAY_ACCEPTED,
                             validate_features, IncompatibleOrInsaneFeatures, MIN_FINAL_CLTV_DELTA_BUFFER_INVOICE)
from electrum.util import OldTaskGroup, log_exceptions, random_shuffled_copy, wait_for2
from electrum import crandom


def now() -> float:
    return time.time()
assert type(now()) == float, "OnionMessageManager requires float timestamps"

if TYPE_CHECKING:
    from electrum.lnworker import LNWallet
    from electrum.network import Network
    from electrum.lnrouter import NodeInfo
    from electrum.lntransport import LNPeerAddr
    from electrum.lnchannel import Channel
    from electrum.lnpeer import Peer
    from asyncio import Task

logger = get_logger(__name__)


REQUEST_REPLY_PATHS_MAX = 3
PAYMENT_PATHS_MAX = 3


class NoOnionMessagePeers(Exception): pass
class NoRouteBlindingChannelPeers(Exception): pass


class NoRouteFound(Exception):
    def __init__(self, *args, peer_address: 'LNPeerAddr' = None):
        Exception.__init__(self, *args)
        self.peer_address = peer_address


class RequestFailure(Enum):
    """Platurum (BR-614): why an onion message request (a BOLT12 invoice_request) got no usable answer"""
    NO_RELAY = 'no peer relays onion messages'
    UNREACHABLE = 'no message could be sent to the recipient'
    NO_ANSWER = 'the recipient did not answer'
    INVOICE_INVALID = 'the invoice failed check'
    RECIPIENT_ERROR = 'the recipient answered with an error'
    OFFER_NOT_REQUESTABLE = 'the offer cannot be requested'


class Bolt12RequestError(Exception):
    """Platurum (BR-707): the detail of a RECIPIENT_ERROR is the payee's own text: str() and repr(), which get logged, leave
    it out; `detail` has it."""
    def __init__(self, kind: RequestFailure, detail: Optional[str] = None):
        own_words = detail and kind is not RequestFailure.RECIPIENT_ERROR
        Exception.__init__(self, f'{kind.value}: {detail}' if own_words else kind.value)
        self.kind = kind
        self.detail = detail


class Bolt12DirectConsentNeeded(Exception):
    """Platurum (BR-614): the request can go on only over a direct connection to the recipient (or the introduction
    node of its blinded path), which shows it our IP address: the person must agree first. Repeat the request with
    direct_target=node_id once they did."""
    def __init__(self, node_id: bytes, address: 'LNPeerAddr'):
        Exception.__init__(self, f'consent needed for a direct connection to {address}')
        self.node_id = node_id
        self.address = address


class ReplyWait:
    """Platurum (BR-614): the state of one request awaiting its reply: the future the first accepted answer
    resolves, and the reasons of the answers that came but failed the checks."""
    def __init__(self):
        self.future = asyncio.get_running_loop().create_future()
        self.failures = []  # type: list[str]


def create_blinded_path(
        session_key: bytes,
        path: Sequence[bytes],
        final_recipient_data: dict,
        *,
        hop_extras: Optional[Sequence[dict]] = None,
        dummy_hops: Optional[int] = 0,
        channels: Optional[Sequence['Channel']] = None,
) -> 'BlindedPath':
    # dummy hops could be inserted anywhere in the path, but for compatibility just add them at the end
    # because blinded paths are usually constructed towards ourselves, and we know we can handle dummy hops.
    if dummy_hops:
        assert dummy_hops <= OnionMessageManager.MAX_DUMMY_HOPS, f"insane dummy hop count: {dummy_hops}"
        logger.debug(f'adding {dummy_hops} dummy hops at the end')
        path += [path[-1]] * dummy_hops

    introduction_point = path[0]

    blinding = ecc.ECPrivkey(session_key).get_public_key_bytes()

    onionmsg_hops: list[BlindedPathHop] = []
    shared_secrets, blinded_node_ids = get_shared_secrets_along_route(path, session_key)
    for i, node_id in enumerate(path):
        is_non_final_node = i < len(path) - 1

        if is_non_final_node:
            # spec: alt: short_channel_id instead of next_node_id
            if channels:  # use short_channel_id for payments
                scid = channels[i].get_remote_scid_alias() or channels[i].short_channel_id
                recipient_data = {
                    # TODO: SHOULD add padding data to ensure all encrypted_data_tlv(i) have the same length
                    'short_channel_id': {'short_channel_id': scid}
                }
            else:
                recipient_data = {
                    # TODO: SHOULD add padding data to ensure all encrypted_data_tlv(i) have the same length
                    'next_node_id': {'node_id': path[i+1]}
                }

            if hop_extras and i < len(hop_extras):  # extra hop data for debugging for now
                recipient_data.update(hop_extras[i])
        else:
            # TODO: SHOULD add padding data to ensure all encrypted_data_tlv(i) have the same length
            recipient_data = final_recipient_data

        encrypted_recipient_data = encrypt_onionmsg_data_tlv(shared_secret=shared_secrets[i], **recipient_data)

        hopdata = BlindedPathHop(
            blinded_node_id=blinded_node_ids[i],
            enclen=len(encrypted_recipient_data),
            encrypted_recipient_data=encrypted_recipient_data,
        )
        onionmsg_hops.append(hopdata)

    return BlindedPath(
        first_node_id=introduction_point,
        first_path_key=blinding,
        num_hops=bytes([len(onionmsg_hops)]),
        path=onionmsg_hops,
    )


def is_onion_message_node(node_id: bytes, node_info: Optional['NodeInfo']) -> bool:
    if not node_info:
        return False
    return LnFeatures(node_info.features).supports(LnFeatures.OPTION_ONION_MESSAGE_OPT)


def create_onion_message_route_to(lnwallet: 'LNWallet', node_id: bytes) -> Sequence[PathEdge]:
    """
    Constructs a route for sending an onion message to node_id.
    With Gossip: Tries to find a route through the graph. If no route can be found, raise NoRouteFound.
                 If a connection address is known for node_id it is added to NoRouteFound for potential direct connection.
    With Trampoline: Construct a route: us -> random trampoline peer -> node_id.
                     We hope the trampoline peer will open a direct connection to node_id and forward the message.
                     NOTE: Eclair only does this with the relay-policy config set to relay-all!
    """
    # destination is existing peer, use direct route
    if lnwallet.lnpeermgr.get_peer_by_pubkey(node_id):
        return [PathEdge(short_channel_id=None, start_node=None, end_node=node_id)]

    if not lnwallet.uses_trampoline():
        # find route to introduction point over existing channel mesh
        # NOTE: nodes that are in channel_db but are offline are not removed from the set
        my_active_channels = [chan for chan in lnwallet.channels.values() if chan.is_active()]
        my_sending_channels = {
            chan.short_channel_id: chan for chan in my_active_channels
            if chan.short_channel_id is not None
        }

        # TODO: if this blocks the event loop too long it might needs to go on a thread
        if path := lnwallet.network.path_finder.find_path_for_onion_message(
            nodeA=lnwallet.node_keypair.pubkey,
            nodeB=node_id,
            my_sending_channels=my_sending_channels
        ):
            # first edge must be to our peer
            peer = lnwallet.lnpeermgr.get_peer_by_pubkey(path[0].end_node)
            assert peer, 'first hop not a peer'
            return path
        elif peer_addr := lnwallet.channel_db.get_last_good_address(node_id):
            # if we have an address, pass it.
            raise NoRouteFound('no path found, peer_addr available', peer_address=peer_addr)
    else:
        # if we use trampoline just assume the trampoline will open a direct connection to the next_node_id
        trampoline_peers = [p for p in lnwallet.lnpeermgr.peers.values() if lnwallet.is_trampoline_peer(p.pubkey)]
        if trampoline_peers:
            random_trampoline_peer = random.choice(trampoline_peers)
            return [
                PathEdge(short_channel_id=None, start_node=None, end_node=random_trampoline_peer.pubkey),
                PathEdge(short_channel_id=None, start_node=random_trampoline_peer.pubkey, end_node=node_id),
            ]

    raise NoRouteFound('no path found')


def _path_from_via(via: Sequence[bytes]) -> Sequence[PathEdge]:
    """Platurum (BR-614): the route the caller chose, as edges: via[0] is our peer (the relay), via[-1] the target"""
    assert via, 'empty via'
    path, prev = [], None
    for node_id in via:
        path.append(PathEdge(short_channel_id=None, start_node=prev, end_node=node_id))
        prev = node_id
    return path


def create_route_to_introduction_point(
    lnwallet: 'LNWallet',
    blinded_path: BlindedPath,
    introduction_point: bytes,
    session_key: bytes,
    *,
    via: Optional[Sequence[bytes]] = None,
):
    hops_data = []
    blinded_node_ids = []

    peer = lnwallet.lnpeermgr.get_peer_by_pubkey(introduction_point)
    # if blinded path introduction point is our direct peer, no need to route-find
    # (with via, only when the caller chose the introduction point itself as the relay)
    if peer and (via is None or list(via) == [introduction_point]):
        # start of blinded path is our peer
        path_key = blinded_path.first_path_key
        return peer, path_key, hops_data, blinded_node_ids

    if via is not None:
        path = _path_from_via(via)
    else:
        path = create_onion_message_route_to(lnwallet, introduction_point)

    # last edge is to introduction point and start of blinded path. remove from route
    assert path[-1].end_node == introduction_point, 'last hop in route must be introduction point'
    assert len(path) > 1, "if we are directly connected to the IP, why didn't we return the peer above?"

    peer = lnwallet.lnpeermgr.get_peer_by_pubkey(path[0].end_node)
    assert peer, "first hop is not a peer"

    # rm last hop (ip-1 -> ip) as it is added explicitly from the blinded path we got (final_hop_pre_ip)
    path = path[:-1]

    # we construct a route to the introduction point
    payment_path_pubkeys = [edge.end_node for edge in path]
    hop_shared_secrets, blinded_node_ids = get_shared_secrets_along_route(
        payment_path_pubkeys,
        session_key)

    # exclude first hop (us to first node on path): we don't need to a layer for ourselves
    for edge in path[1:]:
        hop = OnionHopsDataSingle(
            tlv_stream_name='onionmsg_tlv',
            blind_fields={'next_node_id': {'node_id': edge.end_node}},
        )
        hops_data.append(hop)

    # final hop pre-ip, add next_path_key_override
    final_hop_pre_ip = OnionHopsDataSingle(
        tlv_stream_name='onionmsg_tlv',
        blind_fields={
            'next_node_id': {'node_id': introduction_point},
            'next_path_key_override': {'path_key': blinded_path.first_path_key},
        },
    )
    hops_data.append(final_hop_pre_ip)

    encrypt_hops_recipient_data(hops_data=hops_data, hop_shared_secrets=hop_shared_secrets)
    path_key = ecc.ECPrivkey(session_key).get_public_key_bytes()

    return peer, path_key, hops_data, blinded_node_ids


def send_onion_message_to(
        lnwallet: 'LNWallet',
        node_id_or_blinded_path: bytes | BlindedPath,
        destination_payload: dict,
        session_key: bytes | None = None,
        *,
        via: Optional[Sequence[bytes]] = None,
) -> None:
    """via (Platurum, BR-614): the route to the destination (or to the introduction node of the blinded path), from
    our peer that relays the message to the destination itself, both included. None: the route is found here."""
    if session_key is None:
        session_key = crandom.get_rand_bytes(32)

    if isinstance(node_id_or_blinded_path, BlindedPath):
        blinded_path = node_id_or_blinded_path
        introduction_point = blinded_path.first_node_id
        if len(introduction_point) != 33:
            raise Exception('first_node_id not a nodeid but a sciddir, which is not supported')
            # Note: blinded_path specifies type sciddir_or_nodeid for first_node_id
            # but only nodeid is supported in onion_message context;
            # https://github.com/lightning/bolts/blob/master/04-onion-routing.md
            # "MUST set first_node_id to N0"

        if lnwallet.node_keypair.pubkey == introduction_point:
            hops_data = []
            blinded_node_ids = []

            # blinded path introduction point is me
            our_blinding = blinded_path.first_path_key
            our_payload = blinded_path.path[0]
            remaining_blinded_path = blinded_path.path[1:]
            assert len(remaining_blinded_path) > 0, 'sending to myself?'

            # decrypt
            shared_secret = get_ecdh(lnwallet.node_keypair.privkey, our_blinding)
            recipient_data = decrypt_onionmsg_data_tlv(
                shared_secret=shared_secret,
                encrypted_recipient_data=our_payload.encrypted_recipient_data,
            )

            peer = lnwallet.lnpeermgr.get_peer_by_pubkey(recipient_data['next_node_id']['node_id'])
            assert peer, 'next_node_id not a peer'

            # blinding override?
            next_path_key_override = recipient_data.get('next_path_key_override')
            if next_path_key_override:
                next_path_key = next_path_key_override.get('path_key')
            else:
                next_path_key = next_blinding_from_shared_secret(our_blinding, shared_secret)
            path_key = next_path_key
        else:
            # we need a route to introduction point
            r = create_route_to_introduction_point(lnwallet, blinded_path, introduction_point, session_key, via=via)
            peer, path_key, hops_data, blinded_node_ids = r
            remaining_blinded_path = blinded_path.path

        # append (remaining) blinded path and payload
        blinded_path_blinded_ids = []
        for i, onionmsg_hop in enumerate(remaining_blinded_path):
            blinded_path_blinded_ids.append(onionmsg_hop.blinded_node_id)
            payload = {
                'encrypted_recipient_data': {'encrypted_recipient_data': onionmsg_hop.encrypted_recipient_data}
            }
            if i == len(remaining_blinded_path) - 1:  # final hop
                payload.update(destination_payload)
            hop = OnionHopsDataSingle(tlv_stream_name='onionmsg_tlv', payload=payload)
            hops_data.append(hop)

            payment_path_pubkeys = blinded_node_ids + blinded_path_blinded_ids
            packet = new_onion_packet(payment_path_pubkeys, session_key, hops_data, onion_message=True)
            packet_b = packet.to_bytes()

    else:  # node pubkey
        assert isinstance(node_id_or_blinded_path, bytes) and len(node_id_or_blinded_path) == 33
        pubkey = node_id_or_blinded_path

        if lnwallet.node_keypair.pubkey == pubkey:
            raise Exception('cannot send to myself')

        hops_data = []
        peer = lnwallet.lnpeermgr.get_peer_by_pubkey(pubkey)

        if peer and (via is None or list(via) == [pubkey]):
            # destination is our direct peer, no need to route-find
            path = [PathEdge(short_channel_id=None, start_node=None, end_node=pubkey)]
        else:
            if via is not None:
                assert via[-1] == pubkey, 'via must end at the destination'
                path = _path_from_via(via)
            else:
                path = create_onion_message_route_to(lnwallet, pubkey)

            # first edge must be to our peer
            peer = lnwallet.lnpeermgr.get_peer_by_pubkey(path[0].end_node)
            assert peer, 'first hop not a peer'

            hops_data = [
                OnionHopsDataSingle(
                    tlv_stream_name='onionmsg_tlv',
                    blind_fields={'next_node_id': {'node_id': x.end_node}},
                ) for x in path[1:]
            ]

        final_hop = OnionHopsDataSingle(
            tlv_stream_name='onionmsg_tlv',
            payload=destination_payload,
        )

        hops_data.append(final_hop)

        payment_path_pubkeys = [edge.end_node for edge in path]

        hop_shared_secrets, blinded_node_ids = get_shared_secrets_along_route(payment_path_pubkeys, session_key)
        encrypt_hops_recipient_data(hops_data, hop_shared_secrets)
        packet = new_onion_packet(blinded_node_ids, session_key, hops_data, onion_message=True)
        packet_b = packet.to_bytes()

        path_key = ecc.ECPrivkey(session_key).get_public_key_bytes()

    peer.send_message(
        "onion_message",
        path_key=path_key,
        len=len(packet_b),
        onion_message_packet=packet_b
    )


def get_blinded_reply_paths(
        lnwallet: 'LNWallet',
        path_id: bytes,
        *,
        max_paths: int = REQUEST_REPLY_PATHS_MAX,
) -> Sequence[BlindedPathInfo]:
    """construct a list of blinded reply-paths for onion message.
    """
    mydata = {'path_id': {'data': path_id}}  # same path_id used in every reply path
    paths = get_blinded_paths_to_me(lnwallet, mydata, max_paths=max_paths, onion_message=True)
    return paths


def get_blinded_paths_to_me(
        lnwallet: 'LNWallet',
        final_recipient_data: dict,
        *,
        max_paths: int = PAYMENT_PATHS_MAX,
        my_channels: Optional[Sequence['Channel']] = None,
        onion_message: bool = False
) -> Sequence[BlindedPathInfo]:
    """construct a list of blinded paths.
       current logic:
       - uses active channel peers if my_channels not provided
       - if onion_message, filters channels for onion_message feature
       - if not onion_message, filters channels for route_blinding feature
       - if onion_message and no suitable channel peers, tries onion_message capable peers
       - raises if no blinded path could be generated
       - reply_path introduction points are direct peers only (TODO: longer paths)
    """
    # TODO: build longer paths and/or add dummy hops to increase privacy
    if not my_channels:
        my_channels = [chan for chan in lnwallet.channels.values() if chan.is_active()]

    required_features = LnFeatures.OPTION_ONION_MESSAGE_OPT if onion_message else LnFeatures.OPTION_ROUTE_BLINDING_OPT
    my_channels = [chan for chan in my_channels if lnwallet.lnpeermgr.get_peer_by_pubkey(chan.node_id) and
                   lnwallet.lnpeermgr.get_peer_by_pubkey(chan.node_id).their_features.supports(required_features)]

    result = []
    mynodeid = lnwallet.node_keypair.pubkey
    if my_channels:
        rchans = random_shuffled_copy(my_channels)
        for chan in rchans[:max_paths]:
            payinfo, hop_extras = None, None
            if not onion_message:  # add hop_extras and payinfo, assumption: len(blinded_path) == 2 (us and peer)
                try:
                    payinfo, hop_extras = _get_payinfo_for_blinded_path(chan, lnwallet)
                except NoChannelPolicy:
                    logger.warning(f"missing remote channel_update for {chan.short_channel_id}")
                    continue
            blinded_path = create_blinded_path(
                session_key=crandom.get_rand_bytes(32),
                path=[chan.node_id, mynodeid],
                final_recipient_data=final_recipient_data,
                hop_extras=hop_extras,
                channels=[chan] if not onion_message else None,
            )
            result.append(BlindedPathInfo(
                path=blinded_path,
                payinfo=payinfo,
            ))

    if not result:
        if not onion_message:
            raise NoRouteBlindingChannelPeers('no OPTION_ROUTE_BLINDING capable channel peers')
        else:
            # fall back to peers without channels for onion messages
            my_onionmsg_peers = [peer for peer in lnwallet.lnpeermgr.peers.values() if
                                 peer.their_features.supports(LnFeatures.OPTION_ONION_MESSAGE_OPT)]
            if not my_onionmsg_peers:
                raise NoOnionMessagePeers('no ONION_MESSAGE capable peers')
            rpeers = random_shuffled_copy(my_onionmsg_peers)
            for peer in rpeers[:max_paths]:
                blinded_path = create_blinded_path(crandom.get_rand_bytes(32), [peer.pubkey, mynodeid], final_recipient_data)
                result.append(BlindedPathInfo(
                    path=blinded_path,
                    payinfo=None,
                ))

    assert result
    return result


def _get_payinfo_for_blinded_path(chan: 'Channel', lnwallet: 'LNWallet') -> tuple[BlindedPayInfo, list[dict]]:
    cp = get_mychannel_policy(chan.short_channel_id, chan.node_id, {chan.short_channel_id: chan})
    if not cp:
        raise NoChannelPolicy(chan.short_channel_id)
    sum_cltv_expiry_delta = cp.cltv_delta
    sum_fee_base_msat = cp.fee_base_msat
    sum_fee_proportional_millionths = cp.fee_proportional_millionths
    # path htlc limits
    blinded_path_min_htlc_msat = cp.htlc_minimum_msat
    blinded_path_max_htlc_msat = cp.htlc_maximum_msat

    # TODO: for longer paths (>2), reverse traverse and calculate max_cltv_expiry at each intermediate hop
    # and determine the cltv delta sums and fee sums of the hops for the payinfo struct.
    # current assumption is len(blinded_path) == 2 (us and peer)
    local_height = lnwallet.network.get_local_height()
    dest_max_cltv_expiry = local_height + MAXIMUM_REMOTE_TO_SELF_DELAY_ACCEPTED
    hop_extras = [{
        # spec: MUST include encrypted_data_tlv.payment_relay for each non-final node.
        'payment_relay': {
            'cltv_expiry_delta': cp.cltv_delta,
            'fee_base_msat': cp.fee_base_msat,
            'fee_proportional_millionths': cp.fee_proportional_millionths,
        },
        # spec: MUST set encrypted_data_tlv.payment_constraints for each non-final node and MAY set it for the final node:
        #
        #     max_cltv_expiry to the largest block height at which the route is allowed to be used, starting
        #     from the final node's chosen max_cltv_expiry height at which the route should expire, adding
        #     the final node's min_final_cltv_expiry_delta and then adding
        #     encrypted_data_tlv.payment_relay.cltv_expiry_delta at each hop.
        #
        #     htlc_minimum_msat to the largest minimum HTLC value the nodes will allow.
        'payment_constraints': {
            'max_cltv_expiry': dest_max_cltv_expiry + cp.cltv_delta,
            'htlc_minimum_msat': blinded_path_min_htlc_msat
        }
    }]
    payinfo = BlindedPayInfo(
        fee_base_msat=sum_fee_base_msat,
        fee_proportional_millionths=sum_fee_proportional_millionths,
        cltv_expiry_delta=sum_cltv_expiry_delta + MIN_FINAL_CLTV_DELTA_ACCEPTED + MIN_FINAL_CLTV_DELTA_BUFFER_INVOICE,
        htlc_minimum_msat=blinded_path_min_htlc_msat,
        htlc_maximum_msat=blinded_path_max_htlc_msat,
        features=LnFeatures(0),
    )
    return payinfo, hop_extras


class Timeout(Exception): pass


class OnionMessageManager(Logger):
    """handle state around onion message sends and receives.
    - one instance per (ln)wallet
    - association between onion message and their replies
    - manage re-send attempts while iterating over possible routes. Onion messages are unreliable
      and fail silently if they don't reach their destination (or the reply gets dropped along the route back),
      so the BOLT-4 spec suggests to send multiple messages, each with a different route to the introduction point).
    - forwards are best-effort. They should not need retrying, but a queue is used to limit the pacing of forwarding,
      and limiting the number of outstanding forwards. Any onion message forwards arriving when the forward queue
      is full will be dropped.
    """

    SLEEP_DELAY = 1
    REQUEST_REPLY_TIMEOUT = 30
    REQUEST_REPLY_RETRY_DELAY = 5
    FORWARD_RETRY_TIMEOUT = 4
    FORWARD_RETRY_DELAY = 2
    FORWARD_MAX_QUEUE = 3
    MAX_DUMMY_HOPS = 10

    # Platurum (BR-614): the request of an answer (a BOLT12 invoice) through relays, request_with_reply
    REQUEST_DEADLINE = 60  # seconds of network waits (connecting, init, reply windows) over steps 1 and 3
    RELAY_WAIT = 10  # how long one relay gets for the answer before the next one is tried
    SEND_GAP = 0.25  # between the messages handed to one relay (the pacing of upstream's Peer queue)
    MAX_DESTINATIONS = 3  # blinded paths of an offer a request is sent to
    MAX_RANDOM_RELAYS = 3  # step 3: new connections to relays from the gossip map

    class Request:
        def __init__(self, *, payload: dict, node_id_or_blinded_paths: Union[bytes, Sequence[BlindedPath]]):
            self.future = asyncio.Future()
            self.payload = payload
            self.node_id_or_blinded_paths = node_id_or_blinded_paths
            self.current_index: int = 0

            # ensure node_id_or_blinded_paths is list
            if isinstance(self.node_id_or_blinded_paths, bytes):
                self.node_id_or_blinded_paths = [self.node_id_or_blinded_paths]

        def get_next_destination(self) -> bytes:
            """get next path (round-robin)"""
            dests = self.node_id_or_blinded_paths
            dest = dests[self.current_index]
            self.current_index = (self.current_index + 1) % len(dests)
            return dest

    def __init__(self, lnwallet: 'LNWallet'):
        Logger.__init__(self)
        self.network = None  # type: Optional[Network]
        self.taskgroup = None  # type: OldTaskGroup
        self.lnwallet = lnwallet
        self.pending = {}  # type: dict[bytes, OnionMessageManager.Request]
        self.pending_lock = threading.Lock()
        self.send_queue = asyncio.PriorityQueue()
        self.forward_queue = asyncio.PriorityQueue()
        # Platurum (BR-614): path_id of a reply path we gave out -> the handler of its answer. Only these answers are
        # accepted while we do not forward onion messages. Asyncio thread only.
        self._reply_handlers = {}  # type: dict[bytes, Callable[[dict, dict], None]]
        # node_id -> number of requests using that connection, which a request opened and closes when it ends
        self._temporary_peers = {}  # type: dict[bytes, int]

    def start_network(self, *, network: 'Network') -> None:
        assert network
        assert self.network is None, "already started"
        self.network = network
        self.taskgroup = OldTaskGroup()
        asyncio.run_coroutine_threadsafe(self.main_loop(), self.network.asyncio_loop)

    @log_exceptions
    async def main_loop(self) -> None:
        self.logger.info("starting taskgroup.")
        async with self.taskgroup as group:
            await group.spawn(self.process_send_queue())
            await group.spawn(self.process_forward_queue())
        self.logger.info("taskgroup stopped.")

    async def stop(self) -> None:
        if self.taskgroup:
            await self.taskgroup.cancel_remaining()

    async def process_forward_queue(self) -> None:
        while True:
            scheduled, expires, onion_packet, blinding, node_id = await self.forward_queue.get()
            if expires <= now():
                self.logger.debug(f'forward expired {node_id=}')
                continue
            if scheduled > now():
                # return to queue
                self.forward_queue.put_nowait((scheduled, expires, onion_packet, blinding, node_id))
                await asyncio.sleep(self.SLEEP_DELAY)  # sleep here, as the first queue item wasn't due yet
                continue

            try:
                onion_packet_b = onion_packet.to_bytes()
                next_peer = self.lnwallet.lnpeermgr.get_peer_by_pubkey(node_id)

                if not next_peer.their_features.supports(LnFeatures.OPTION_ONION_MESSAGE_OPT):
                    self.logger.debug('forward dropped, next peer is not ONION_MESSAGE capable')
                    continue

                next_peer.send_message(
                    "onion_message",
                    path_key=blinding,
                    len=len(onion_packet_b),
                    onion_message_packet=onion_packet_b
                )
            except BaseException as e:
                self.logger.debug(f'error while sending {node_id=} e={e!r}')
                # TODO: it is debatable whether we want to retry a forward.
                self.forward_queue.put_nowait((now() + self.FORWARD_RETRY_DELAY, expires, onion_packet, blinding, node_id))

    def submit_forward(
            self, *,
            onion_packet: OnionPacket,
            blinding: bytes,
            node_id: bytes) -> None:
        if self.forward_queue.qsize() >= self.FORWARD_MAX_QUEUE:
            self.logger.debug('forward queue full, dropping packet')
            return
        expires = now() + self.FORWARD_RETRY_TIMEOUT
        queueitem = (now(), expires, onion_packet, blinding, node_id)
        self.forward_queue.put_nowait(queueitem)

    async def process_send_queue(self) -> None:
        while True:
            scheduled, expires, key = await self.send_queue.get()
            req = self.pending.get(key)
            if req is None:
                self.logger.debug(f'no data for key {key=}')
                continue
            if req.future.done():
                self.logger.debug(f'has result! {key=}')
                continue
            if expires <= now():
                self.logger.debug(f'expired {key=}')
                req.future.set_exception(Timeout())
                continue
            if scheduled > now():
                # return to queue
                self.logger.debug(f'return to queue {key=}, {scheduled - now()}')
                self.send_queue.put_nowait((scheduled, expires, key))
                await asyncio.sleep(self.SLEEP_DELAY)  # sleep here, as the first queue item wasn't due yet
                continue
            try:
                self._send_pending_message(key)
            except BaseException as e:
                self.logger.debug(f'error while sending {key=}: ', exc_info=True)
                req.future.set_exception(copy.copy(e))
                # NOTE: above, when passing the caught exception instance e directly it leads to GeneratorExit() in
                # Platurum (BR-614): no direct connection to the destination here: that shows it our IP address, and
                # is made only with the person's consent (request_with_reply, step 4)
            else:
                self.logger.debug(f'resubmit {key=}')
                self.send_queue.put_nowait((now() + self.REQUEST_REPLY_RETRY_DELAY, expires, key))

    def _remove_pending_message(self, key: bytes) -> None:
        with self.pending_lock:
            if key in self.pending:
                del self.pending[key]

    def submit_send(
            self, *,
            payload: dict,
            node_id_or_blinded_paths: Union[bytes, Sequence[BlindedPath]],
            key: Optional[bytes] = None) -> 'Task':
        """Add onion message to queue for sending. Queued onion message payloads
           are supplied with a path_id and a reply_path to determine which request
           corresponds with arriving replies.

           If caller has provided 'reply_path' in payload, caller should also provide associating key.

           :return: returns awaitable task"""
        if not key:
            key = crandom.get_rand_bytes(8)
        assert type(key) is bytes and len(key) >= 8

        self.logger.debug(f'submit_send {key=} {payload=} {node_id_or_blinded_paths=}')

        req = OnionMessageManager.Request(payload=payload, node_id_or_blinded_paths=node_id_or_blinded_paths)
        with self.pending_lock:
            if key in self.pending:
                raise Exception(f'{key=} already exists!')
            self.pending[key] = req

        # tuple = (when to process, when it expires, key)
        expires = now() + self.REQUEST_REPLY_TIMEOUT
        queueitem = (now(), expires, key)
        self.send_queue.put_nowait(queueitem)
        task = asyncio.create_task(self._wait_task(key, req.future))
        return task

    async def _wait_task(self, key: bytes, future: asyncio.Future):
        try:
            return await future
        finally:
            self._remove_pending_message(key)

    def _send_pending_message(self, key: bytes) -> None:
        """adds reply_path to payload"""
        req = self.pending[key]
        payload = req.payload
        dest = req.get_next_destination()

        self.logger.debug(f'send_pending_message {key=} {payload=} {dest=}')

        final_payload = copy.deepcopy(payload)

        if 'reply_path' not in final_payload:
            # unless explicitly set in payload, generate reply_path here
            path_id = self._path_id_from_payload_and_key(payload, key)
            reply_paths = get_blinded_reply_paths(self.lnwallet, path_id, max_paths=1)
            final_payload['reply_path'] = {'path': [dataclasses.asdict(x.path) for x in reply_paths]}

        # NOTE: we could also try alternate paths to introduction point (the non-blinded part of the route)
        # when retrying, this is currently not done.
        # (send_onion_message_to decides path, without knowledge of prev attempts)
        send_onion_message_to(self.lnwallet, dest, final_payload)

    def _path_id_from_payload_and_key(self, payload: dict, key: bytes) -> bytes:
        # TODO: use payload to determine prefix?
        return b'electrum' + key

    def _get_request_for_path_id(self, recipient_data: dict) -> Optional[Request]:
        path_id = recipient_data.get('path_id', {}).get('data')
        if not path_id:
            return None
        if not path_id[:8] == b'electrum':
            self.logger.warning('not a reply to our request (unknown path_id prefix)')
            return None
        key = path_id[8:]
        req = self.pending.get(key)
        if req is None:
            self.logger.warning('not a reply to our request (unknown request)')
        return req

    def on_onion_message_received(self, recipient_data: dict, payload: dict) -> None:
        # we are destination, sanity checks
        # - if `encrypted_data_tlv` contains `allowed_features`:
        #   - MUST ignore the message if:
        #     - `encrypted_data_tlv.allowed_features.features` contains an unknown feature bit (even if it is odd).
        #     - the message uses a feature not included in `encrypted_data_tlv.allowed_features.features`.
        if 'allowed_features' in recipient_data:
            # Note: These checks will be usecase specific (e.g. BOLT12) and probably should be checked
            # by consumers of the message.
            self.logger.debug(f'allowed_features={recipient_data["allowed_features"].get("features", b"").hex()}')

        # - if `path_id` is set and corresponds to a path the reader has previously published in a `reply_path`:
        #   - if the onion message is not a reply to that previous onion:
        #     - MUST ignore the onion message
        if recipient_data.get('path_id', {}).get('data') in self._reply_handlers:
            # Platurum (BR-614): a reply path of ours: its answer is handled, anything else on it ignored
            if handler := self._get_reply_handler(recipient_data, payload):
                handler(recipient_data, payload)
            return
        req = self._get_request_for_path_id(recipient_data)
        if req is None:
            # unsolicited onion_message
            self.on_onion_message_received_unsolicited(recipient_data, payload)
        else:
            self.on_onion_message_received_reply(req, recipient_data, payload)

    def on_onion_message_received_reply(self, request: Request, recipient_data: dict, payload: dict) -> None:
        assert request is not None, 'Request is mandatory'
        request.future.set_result((recipient_data, payload))

    def on_onion_message_received_unsolicited(self, recipient_data: dict, payload: dict) -> None:
        self.logger.debug('unsolicited onion_message received')
        self.logger.debug(f'payload: {payload!r}')

        # This func currently only accepts simple text 'message' payload, a.k.a 'unknown_tag_1'
        # in the bolt-4 test vectors.
        #
        # TODO: for BOLT-12, handle invoice_request here, which should correspond with a previously generated Offer.
        # as this is not strictly part of BOLT-4, we should probably create a registration mechanism
        # for various types of payloads, so we can let external code plug into onion messages
        # e.g. via a decorator, something like
        # @onion_message_request_handler(payload_key='invoice_request') for BOLT12 invoice requests.

        # Platurum (BR-614): an invoice is accepted only as the answer on a reply path we gave out
        # (_get_reply_handler); here, outside one, it is not ours to handle
        if 'message' not in payload:
            self.logger.error('Unsupported onion message payload')
            return

        if 'text' not in payload['message'] or not isinstance(payload['message']['text'], bytes):
            self.logger.error('Malformed \'message\' payload')
            return

        try:
            text = payload['message']['text'].decode('utf-8')
        except Exception as e:
            self.logger.error(f'Malformed \'message\' payload: {e!r}')
            return

        self.logger.info(f'onion message with text received: {text}')

    def on_onion_message_forward(
            self,
            recipient_data: dict,
            onion_packet: OnionPacket,
            blinding: bytes,
            shared_secret: bytes,
            *,
            num_dummy_hops: int = 0,
    ) -> None:
        if recipient_data.get('path_id'):
            self.logger.error('cannot forward onion_message, path_id in encrypted_data_tlv')
            return

        next_node_id = recipient_data.get('next_node_id')
        if not next_node_id:
            self.logger.error('cannot forward onion_message, next_node_id missing in encrypted_data_tlv')
            return
        next_node_id = next_node_id['node_id']

        is_dummy_hop = False
        if next_node_id == self.lnwallet.node_keypair.pubkey:
            self.logger.debug('dummy hop')
            is_dummy_hop = True
        else:
            # not a dummy hop, check if we are configured to forward
            if not self.network.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS:
                self.logger.info(
                    'onion_message dropped (not forwarding due to lightning_forward_payments config option disabled')
                return
            # is next_node one of our peers?
            next_peer = self.lnwallet.lnpeermgr.get_peer_by_pubkey(next_node_id)
            if not next_peer:
                self.logger.info(f'next node {next_node_id.hex()} not a peer, dropping message')
                return

        # blinding override?
        next_path_key_override = recipient_data.get('next_path_key_override')
        if next_path_key_override:
            next_path_key = next_path_key_override.get('path_key')
        else:
            # E_i+1=SHA256(E_i||ss_i) * E_i
            blinding_factor = sha256(blinding + shared_secret)
            blinding_factor_int = int.from_bytes(blinding_factor, byteorder="big")
            next_public_key_int = ecc.ECPubkey(blinding) * blinding_factor_int
            next_path_key = next_public_key_int.get_public_key_bytes()

        if is_dummy_hop:
            if num_dummy_hops >= self.MAX_DUMMY_HOPS:
                self.logger.info('onion_message dropped (too many dummy hops)')
                return
            self.process_onion_message_packet(next_path_key, onion_packet, num_dummy_hops=num_dummy_hops + 1)
            return

        self.submit_forward(onion_packet=onion_packet, blinding=next_path_key, node_id=next_node_id)

    def expects_reply(self) -> bool:
        """Platurum (BR-614): whether a reply path we gave out awaits its answer"""
        return bool(self._reply_handlers)

    def register_reply_path_id(self, path_id: bytes, handler: Callable[[dict, dict], None]) -> None:
        assert path_id not in self._reply_handlers, 'path_id already registered'
        self._reply_handlers[path_id] = handler

    def unregister_reply_path_id(self, path_id: bytes) -> None:
        self._reply_handlers.pop(path_id, None)

    def _get_reply_handler(self, recipient_data: dict, payload: dict) -> Optional[Callable[[dict, dict], None]]:
        """the handler of an answer on a reply path we gave out; only invoice / invoice_error are answers
        (BOLT4: a message on such a path that is not a reply to that onion MUST be ignored)"""
        path_id = recipient_data.get('path_id', {}).get('data')
        if not path_id:
            return None
        handler = self._reply_handlers.get(path_id)
        if handler is None:
            return None
        if 'invoice' not in payload and 'invoice_error' not in payload:
            self.logger.info('dropping a message on our reply path that is not an invoice answer')
            return None
        return handler

    def on_onion_message(self, payload: dict, *, reply_only: bool = False) -> None:
        """handle arriving onion_message.
        reply_only (Platurum, BR-614): we do not forward onion messages; accept only an answer that reaches us as the
        final recipient on a reply path we gave out, drop anything else."""
        self.logger.debug('handling onion message')
        # The onion was constructed by a remote sender, not by the peer relaying it to us.
        # Any parsing/decryption failure must only drop the message, never propagate up
        # to Peer, where it would disconnect the (honest) relaying peer.
        try:
            onion_packet = OnionPacket.from_bytes(payload['onion_message_packet'])
            self.process_onion_message_packet(payload['path_key'], onion_packet, reply_only=reply_only)
        except Exception as e:
            self.logger.info(f'dropping invalid onion message: {e!r}')

    def process_onion_message_packet(
        self, blinding: bytes, onion_packet: OnionPacket, *, num_dummy_hops: int = 0, reply_only: bool = False,
    ) -> None:
        our_privkey = blinding_privkey(self.lnwallet.node_keypair.privkey, blinding)
        processed_onion_packet = process_onion_packet(onion_packet, our_privkey, tlv_stream_name='onionmsg_tlv')
        payload = processed_onion_packet.hop_data.payload

        # Platurum (BR-707): names only: an invoice in it repeats the offer's texts and the note to the payee
        self.logger.debug(f'onion peeled: are_we_final={processed_onion_packet.are_we_final}, fields {sorted(payload)}')

        if reply_only and not processed_onion_packet.are_we_final:
            # a forward or a dummy hop: our reply paths have neither, and we do not forward
            self.logger.debug('dropping onion message: not the final recipient, and we do not forward')
            return

        if not processed_onion_packet.are_we_final:
            if any([x not in ['encrypted_recipient_data'] for x in payload.keys()]):
                self.logger.error('unexpected data in payload')  # non-final nodes only encrypted_recipient_data
                return

        # decrypt
        shared_secret = get_ecdh(self.lnwallet.node_keypair.privkey, blinding)
        recipient_data = decrypt_onionmsg_data_tlv(
            shared_secret=shared_secret,
            encrypted_recipient_data=payload['encrypted_recipient_data']['encrypted_recipient_data']
        )

        # the values may hold a path_id, which is a secret (the key of an invoice_request): names only
        self.logger.debug(f'parsed recipient_data: fields {sorted(recipient_data)}')

        if processed_onion_packet.are_we_final:
            if reply_only:
                handler = self._get_reply_handler(recipient_data, payload)
                if handler is None:
                    self.logger.debug('dropping onion message: not an answer on a reply path of ours')
                    return
                handler(recipient_data, payload)
                return
            self.on_onion_message_received(recipient_data, payload)
        else:
            self.on_onion_message_forward(
                recipient_data, processed_onion_packet.next_packet, blinding, shared_secret,
                num_dummy_hops=num_dummy_hops)

    # --- Platurum (BR-614): a request answered over a reply path through the same relay ---------------------------

    def _resolve_destinations(self, destinations: Sequence[bytes | BlindedPath]) -> list[tuple[bytes | BlindedPath, bytes]]:
        """(what to send to, the node the message is addressed to: the destination or the introduction node of the
        blinded path). A sciddir introduction node is read from the gossip map: direction 0 is node_id_1 of the channel,
        1 node_id_2 (BOLT1); without the map, or with a channel the map does not know, that destination drops out.
        Every destination, in order: the request sends to the first MAX_DESTINATIONS of them."""
        from electrum.lnutil import ShortChannelID
        resolved = []
        for dest in destinations:
            if isinstance(dest, bytes):
                resolved.append((dest, dest))
                continue
            first = dest.first_node_id
            if len(first) == 33:
                resolved.append((dest, first))
                continue
            channel_db = self.lnwallet.channel_db
            if len(first) != 9 or first[0] not in (0, 1) or channel_db is None:
                self.logger.info('request: a blinded path whose introduction node cannot be resolved, skipped')
                continue
            info = channel_db.get_channel_info(ShortChannelID(first[1:]))
            if info is None:
                self.logger.info('request: the channel of a sciddir introduction node is not in the map, skipped')
                continue
            node_id = info.node1_id if first[0] == 0 else info.node2_id
            resolved.append((dataclasses.replace(dest, first_node_id=node_id), node_id))
        return resolved

    def _relays_step1(self) -> list['Peer']:
        """our peers that relay onion messages (39 in their init): channel peers first, then our own outgoing
        connections without a channel; never an incoming connection without a channel, nor a connection another
        request opened for itself (it closes it when it ends)"""
        from electrum.lntransport import LNResponderTransport
        with_channel, without_channel = [], []
        for peer in self.lnwallet.lnpeermgr.peers.values():
            if not peer.is_initialized() or not peer.their_features.supports(LnFeatures.OPTION_ONION_MESSAGE_OPT):
                continue
            if any(chan.is_open() for chan in self.lnwallet.channels_for_peer(peer.pubkey).values()):
                with_channel.append(peer)
            elif not isinstance(getattr(peer, 'transport', None), LNResponderTransport) \
                    and peer.pubkey not in self._temporary_peers:
                without_channel.append(peer)
        return random_shuffled_copy(with_channel) + random_shuffled_copy(without_channel)

    def _node_relays_onion_messages(self, node_id: bytes) -> bool:
        """from the node's announcement: relays onion messages (39), and not only for its channel peers (66/67)"""
        node_info = self.lnwallet.channel_db.get_node_info_for_node_id(node_id)
        if not is_onion_message_node(node_id, node_info):
            return False
        return not LnFeatures(node_info.features).supports(LnFeatures.OPTION_ONION_MESSAGE_ONLY_CHANNELS_OPT)

    def _node_address(self, node_id: bytes) -> Optional['LNPeerAddr']:
        from electrum.lntransport import LNPeerAddr
        addrs = self.lnwallet.channel_db.get_node_addresses(node_id)
        if not addrs:
            return None
        address = self.lnwallet.lnpeermgr.choose_preferred_address(list(addrs))
        if not address:
            return None
        host, port, _timestamp = address
        try:
            return LNPeerAddr(host, port, node_id)
        except ValueError:
            return None

    def _relays_step3(self, exclude: set[bytes]) -> list['LNPeerAddr']:
        """random nodes of the gossip map that relay onion messages to anyone (39, not 66/67), with an address, that are
        not our peers and not a node the request is addressed to (that is step 4, with consent)"""
        channel_db = self.lnwallet.channel_db
        if channel_db is None:
            return []
        candidates = []
        for node_id in channel_db.get_200_randomly_sorted_nodes_not_in(self.lnwallet.lnpeermgr.peers.keys()):
            if node_id in exclude or node_id == self.lnwallet.node_keypair.pubkey:
                continue
            if not self._node_relays_onion_messages(node_id):
                continue
            if address := self._node_address(node_id):
                candidates.append(address)
            if len(candidates) >= self.MAX_RANDOM_RELAYS:
                break
        return candidates

    def _route_via(self, relay: bytes, target: bytes) -> list[bytes]:
        """the route from the relay (our peer) to the target: the relay itself, a path of the gossip map from the relay,
        or, without one, straight from the relay (which may be connected to the target)"""
        if relay == target:
            return [relay]
        path_finder = None if self.lnwallet.uses_trampoline() else getattr(self.lnwallet.network, 'path_finder', None)
        if path_finder is not None:
            try:
                path = path_finder.find_path_for_onion_message(nodeA=relay, nodeB=target)
            except Exception as e:
                self.logger.info(f'request: no path from the relay: {e!r}')
                path = None
            if path:
                return [relay] + [edge.end_node for edge in path]
        return [relay, target]

    async def _wait_for_reply(self, future: asyncio.Future, timeout: float) -> None:
        """the reply window of one relay (a method: cells count the windows)"""
        if timeout > 0:
            await asyncio.wait({future}, timeout=timeout)

    async def _send_gap(self) -> None:
        await asyncio.sleep(self.SEND_GAP)

    async def _connect_temporary(self, address: 'LNPeerAddr', timeout: float, opened: list[bytes]) -> Optional['Peer']:
        """a new connection with our node key, for one request; None if it did not come up with 39 in its init.
        Counted in _temporary_peers and in `opened` from the attempt on, so _close_temporary closes it. A connection
        that came up meanwhile and is not a request's (an incoming one, one the person made) is used as it is: not
        counted, so not closed."""
        node_id = address.pubkey
        lnpeermgr = self.lnwallet.lnpeermgr
        try:
            if (peer := lnpeermgr.get_peer_by_pubkey(node_id)) is not None and node_id not in self._temporary_peers:
                self.logger.info(f'request: {address} is already connected, not by a request: that connection is used')
            else:
                opened.append(node_id)
                self._temporary_peers[node_id] = self._temporary_peers.get(node_id, 0) + 1
                self.logger.info(f'request: connecting to {address} to relay an onion message')
                peer = await wait_for2(lnpeermgr._add_peer(address.host, address.port, node_id), timeout)
            await wait_for2(peer.initialized, timeout)
        except Exception as e:
            self.logger.info(f'request: no connection to {address}: {e!r}')
            return None
        if not peer.their_features.supports(LnFeatures.OPTION_ONION_MESSAGE_OPT):
            self.logger.info(f'request: {address} does not relay onion messages')
            return None
        return peer

    def _close_temporary(self, node_id: bytes) -> None:
        count = self._temporary_peers.get(node_id, 0) - 1
        if count > 0:
            self._temporary_peers[node_id] = count
            return
        self._temporary_peers.pop(node_id, None)
        if any(not chan.is_closed() for chan in self.lnwallet.channels_for_peer(node_id).values()):
            return
        if peer := self.lnwallet.lnpeermgr.get_peer_by_pubkey(node_id):
            peer.close_and_cleanup()

    async def request_with_reply(
            self, *,
            make_payload: Callable[[BlindedPath], dict],
            destinations: Sequence[bytes | BlindedPath],
            path_id: bytes,
            on_reply: Callable[[dict, dict], None],
            wait: ReplyWait,
            direct_consent: Optional[Callable[[bytes, 'LNPeerAddr'], Awaitable[bool]]] = None,
            direct_target: Optional[bytes] = None,
            avoid: Collection[bytes] = (),
    ) -> None:
        """Send a request to the destinations through one relay at a time, the reply path going back through that same
        relay, until wait.future is resolved (by on_reply). The order (the owner's, BR-605):
          1. our peers that relay onion messages (channel peers first);
          3. new connections to random relays of the gossip map, one at a time (never a node of the recipient: none
             `avoid` names, as the offer's issuer, nor the introduction node of any destination, past MAX_DESTINATIONS
             too);
          4. a direct connection to the recipient / introduction node: with the person's consent (direct_consent, or
             direct_target given after it), without asking under a proxy;
          5. else Bolt12RequestError, or Bolt12DirectConsentNeeded when only step 4 is left and nobody can be asked.
        The network budget REQUEST_DEADLINE bounds steps 1 and 3; the wait for consent does not count, and step 4 has
        its own window. While the peers are paused (the app is away) no connection is made: steps 3 and 4 are skipped.
        On the asyncio thread."""
        from electrum.lnpeer import LN_P2P_NETWORK_TIMEOUT
        loop = asyncio.get_running_loop()
        lnw = self.lnwallet
        resolved = self._resolve_destinations(destinations)
        if not resolved:
            raise Bolt12RequestError(RequestFailure.UNREACHABLE, 'no destination of the offer can be resolved')
        targets = resolved[:self.MAX_DESTINATIONS]
        target_nodes = {node_id for _dest, node_id in targets}
        # the recipient's nodes: a connection to one of them shows it our IP address, so it is step 4's, with consent
        recipient_nodes = {node_id for _dest, node_id in resolved} | set(avoid)
        if direct_target is not None and direct_target not in target_nodes:
            raise ValueError('direct_target is not a node this request is addressed to')
        spent = 0.0  # seconds of network waits in steps 1 and 3
        relays_found = 0
        messages_sent = 0
        opened = []  # node ids of the connections this request opened

        async def network_wait(coro, timeout: float):
            nonlocal spent
            start = loop.time()
            try:
                return await coro(timeout)
            finally:
                spent += loop.time() - start

        async def try_relay(peer: 'Peer', window: Optional[float]) -> None:
            """hand the request to every destination through this relay; wait its window. window None: from the
            budget. Raises the outcome when this relay's window ends with an answer that failed the checks."""
            nonlocal relays_found, messages_sent
            relays_found += 1
            reply_path = create_blinded_path(
                crandom.get_rand_bytes(32), [peer.pubkey, lnw.node_keypair.pubkey], {'path_id': {'data': path_id}})
            payload = make_payload(reply_path)
            sent = 0
            for i, (dest, target) in enumerate(targets):
                if i > 0:
                    await self._send_gap()
                    if wait.future.done():
                        return
                try:
                    send_onion_message_to(lnw, dest, payload, via=self._route_via(peer.pubkey, target))
                except Exception as e:
                    self.logger.info(f'request: sending through {peer.pubkey.hex()[:16]} failed: {e!r}')
                    continue
                sent += 1
            messages_sent += sent
            if not sent or wait.future.done():
                return
            if window is None:
                await network_wait(lambda t: self._wait_for_reply(wait.future, t),
                                   min(self.RELAY_WAIT, self.REQUEST_DEADLINE - spent))
            else:
                await self._wait_for_reply(wait.future, window)
            if not wait.future.done() and wait.failures:
                raise Bolt12RequestError(RequestFailure.INVOICE_INVALID, wait.failures[0])

        self.register_reply_path_id(path_id, on_reply)
        try:
            if direct_target is None:
                # step 1
                for peer in self._relays_step1():
                    if wait.future.done() or spent >= self.REQUEST_DEADLINE:
                        break
                    await try_relay(peer, None)
                # step 3
                if not wait.future.done() and not lnw.lnpeermgr.paused:
                    exclude = recipient_nodes | set(lnw.lnpeermgr.peers.keys())
                    for address in self._relays_step3(exclude):
                        if wait.future.done() or spent >= self.REQUEST_DEADLINE:
                            break
                        peer = await network_wait(
                            lambda t, a=address: self._connect_temporary(a, t, opened),
                            min(LN_P2P_NETWORK_TIMEOUT, self.REQUEST_DEADLINE - spent))
                        if peer is not None and spent < self.REQUEST_DEADLINE:
                            await try_relay(peer, None)
            # step 4
            if not wait.future.done() and not lnw.lnpeermgr.paused and lnw.channel_db is not None:
                connected = set(lnw.lnpeermgr.peers.keys())
                for node_id in sorted(target_nodes):
                    if wait.future.done():
                        break
                    if direct_target is not None and node_id != direct_target:
                        continue
                    if node_id in connected:
                        continue  # a connected node was step 1's to try
                    node_info = lnw.channel_db.get_node_info_for_node_id(node_id)
                    if node_info and LnFeatures(node_info.features).supports(
                            LnFeatures.OPTION_ONION_MESSAGE_ONLY_CHANNELS_OPT):
                        continue  # relays only for its channel peers: a direct connection would not be answered
                    address = self._node_address(node_id)
                    if address is None:
                        continue
                    proxy = getattr(lnw.network, 'proxy', None)
                    if direct_target is None and not (proxy is not None and proxy.enabled):
                        if direct_consent is None:
                            raise Bolt12DirectConsentNeeded(node_id, address)
                        granted = await direct_consent(node_id, address)  # not counted in the budget
                        if wait.future.done():
                            break  # an answer came while the person was asked: no connection needed
                        if not granted:
                            continue
                    peer = await self._connect_temporary(address, LN_P2P_NETWORK_TIMEOUT, opened)
                    if peer is not None:
                        await try_relay(peer, self.RELAY_WAIT)
            if wait.future.done():
                return
            if wait.failures:
                raise Bolt12RequestError(RequestFailure.INVOICE_INVALID, wait.failures[0])
            if messages_sent:
                raise Bolt12RequestError(RequestFailure.NO_ANSWER)
            if relays_found:
                raise Bolt12RequestError(RequestFailure.UNREACHABLE, 'no relay could send the request')
            raise Bolt12RequestError(RequestFailure.NO_RELAY)
        finally:
            self.unregister_reply_path_id(path_id)
            for node_id in opened:
                self._close_temporary(node_id)
