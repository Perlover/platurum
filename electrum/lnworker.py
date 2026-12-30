# Copyright (C) 2018 The Electrum developers
# Distributed under the MIT software license, see the accompanying
# file LICENCE or http://www.opensource.org/licenses/mit-license.php

import asyncio
import copy
import json
import logging
import os
import io
import sys
from decimal import Decimal
import random
import time
import hmac
from enum import IntEnum
from typing import (
    Optional, Sequence, Tuple, List, Set, Dict, TYPE_CHECKING, NamedTuple, Mapping, Any, Iterable, AsyncGenerator,
    Callable, Awaitable, Union, FrozenSet, Collection,
)
from types import MappingProxyType
import threading
import weakref
import socket
import functools
from functools import partial
import inspect
from contextlib import contextmanager
from collections import Counter, defaultdict, deque
import concurrent
from concurrent import futures
import itertools
import dataclasses
from math import ceil

import dns.asyncresolver
import dns.exception
from electrum_ecc import ECPrivkey, ECPubkey
from aiorpcx import run_in_thread, NetAddress, ignore_after

from .bolt12 import (BOLT12Offer, BOLT12Invoice, BOLT12InvoiceRequest, Bolt12InvoiceError, extract_shared_fields,
                     bolt12_tlv_bytes_to_bech32)
from .logging import Logger
from .i18n import _
from .channel_db import UpdateStatus, ChannelDBNotLoaded, get_mychannel_info, get_mychannel_policy

from . import constants, util, lnutil
from . import bitcoin
from . import crandom
from .keystore import BIP32_KeyStore
from .util import (
    profiler, OldTaskGroup, ESocksProxy, NetworkRetryManager, NotEnoughFunds, EventListener,
    event_listener, bfh, InvoiceError, resolve_dns_srv, is_ip_address, log_exceptions, ignore_exceptions,
    random_shuffled_copy,
    UnrelatedTransactionException, UnverifiedTxSignature, LightningHistoryItem, get_asyncio_loop,
)
from .fee_policy import (
    FeePolicy, FEERATE_FALLBACK_STATIC_FEE, FEE_LN_ETA_TARGET, FEE_LN_LOW_ETA_TARGET,
    FEERATE_PER_KW_MIN_RELAY_LIGHTNING, FEE_LN_MINIMUM_ETA_TARGET
)
from .invoices import (Invoice, Request, PR_UNPAID, PR_PAID, PR_INFLIGHT, PR_FAILED, LN_EXPIRY_NEVER,
                       BaseInvoice)
from .bitcoin import COIN, opcodes, make_op_return, address_to_scripthash, DummyAddress
from .bip32 import BIP32Node
from .address_synchronizer import TX_HEIGHT_LOCAL
from .transaction import (
    Transaction, get_script_type_from_output_script, PartialTxOutput, PartialTransaction, PartialTxInput
)
from .crypto import (
    sha256, chacha20_encrypt, chacha20_decrypt, pw_encode_with_version_and_mac, pw_decode_with_version_and_mac,
    hmac_oneshot
)

from .onion_message import (
    OnionMessageManager, Bolt12RequestError, Bolt12DirectConsentNeeded, RequestFailure, ReplyWait,
)
from .lntransport import (
    LNTransport, LNResponderTransport, LNTransportBase, LNPeerAddr, split_host_port, extract_nodeid,
    ConnStringFormatError
)
from .lnpeer import Peer, LN_P2P_NETWORK_TIMEOUT
from .bolt11 import encode_bolt11_invoice, BOLT11Addr, decode_bolt11_invoice
from .lnchannel import Channel, AbstractChannel, ChannelState, PeerState, HTLCWithStatus, ChannelBackup
from .lnsweep import MaybeSweepInfo
from .lnrater import LNRater
from .lnutil import (
    get_compressed_pubkey_from_bech32, serialize_htlc_key, deserialize_htlc_key, PaymentFailure, generate_keypair,
    LnKeyFamily, LOCAL, REMOTE, MIN_FINAL_CLTV_DELTA_ACCEPTED, SENT, RECEIVED, HTLCOwner, UpdateAddHtlc, LnFeatures,
    ShortChannelID, HtlcLog, NoPathFound, InvalidGossipMsg, FeeBudgetExceeded, ImportedChannelBackupStorage,
    RecipientUnavailable, fee_for_htlc_output,
    channel_backup_body, is_keyed_channel_backup_body, channel_backup_key_from_xprv,
    encrypt_channel_backup_package, decrypt_channel_backup_package,
    decrypt_channel_backup_package_with_tail, channel_backup_records_hash, ChannelBackupNotForThisWallet,
    ChannelBackupPackageError, channel_backup_package_hash, channel_backup_tombstones, ChannelStateRecord,
    OnchainChannelBackupStorage, ln_compare_features, IncompatibleLightningFeatures, PaymentFeeBudget,
    NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE, GossipForwardingMessage, MIN_SUGGESTED_FUNDING_SAT,
    MIN_FINAL_CLTV_DELTA_BUFFER_INVOICE, MIN_FINAL_CLTV_DELTA_BUFFER_PAYMENT, RecvMPPResolution, ReceivedMPPStatus,
    ReceivedMPPHtlc,
    PaymentSuccess, ChannelType, ChannelConfig, ChannelKeys, Keypair, ZEROCONF_TIMEOUT,
    BlindedRoutingInfo,
)
from .lnonion import (
    decode_onion_error, OnionFailureCode, OnionRoutingFailure, OnionPacket,
    ProcessedOnionPacket, calc_hops_data_for_payment, new_onion_packet, InvalidPayloadSize, BlindedPath,
    calc_hops_data_for_blinded_payment, BlindedPathInfo, HOPS_DATA_SIZE,
)
from .lnmsg import decode_msg, OnionWireSerializer
from .lnrouter import (
    RouteEdge, LNPaymentRoute, LNPaymentPath, is_route_within_budget, NoChannelPolicy,
    LNPathInconsistent, fee_for_edge_msat, local_scid_for_route_hint, LNPathFinder, LiquidityHintMgr, DryDirections,
    RefusedWaysIn,
)
from .lnwatcher import LNWatcher
from .submarine_swaps import SwapManager
from .mpp_split import suggest_splits, SplitConfigRating, config_content, MIN_PART_SIZE_MSAT
from .trampoline import (
    create_trampoline_route_and_onion, is_legacy_relay, trampolines_by_id, hardcoded_trampoline_nodes,
    is_hardcoded_trampoline, decode_routing_info, encode_next_trampolines, decode_next_trampolines
)
from .stored_dict import StoredDict
# Platurum (BR-270, track state-restore): close a channel by itself from the saved state
from .lnutil import (STATE_CLEAN, ChannelStateRecordUnknown, funding_output_script_from_keys, make_funding_input,
                     extract_ctn_from_tx_and_chan)
from .bitcoin import redeem_script_to_address
from .transaction import Sighash
from .crypto import sha256d
import electrum_ecc as ecc

if TYPE_CHECKING:
    from .network import Network
    from .wallet import Abstract_Wallet, WalletWarning
    from .channel_db import ChannelDB
    from .simple_config import SimpleConfig


SAVED_PR_STATUS = [PR_PAID, PR_UNPAID]  # status that are persisted

NUM_PEERS_TARGET = 4

# onchain channel backup data
CB_VERSION = 0
CB_MAGIC_BYTES = bytes([0, 0, 0, CB_VERSION])
NODE_ID_PREFIX_LEN = 16


class PaymentDirection(IntEnum):
    SENT = 0
    RECEIVED = 1
    SELF_PAYMENT = 2
    FORWARDING = 3


@dataclasses.dataclass(frozen=True, kw_only=True)
class PaymentInfo:
    """Information required to handle incoming htlcs for a payment request.

    - Historically, we used to store "bolt11, direction, status", but deserializing bolt11 was too slow.
      (even deserializing just once - all bolt11 during wallet-open - was slow)
      - note: the deserialization code in bolt11.py has been significantly sped up since
    - For incoming payments, for unpaid requests, ~every time the user displays the unpaid bolt11,
      we get a chance to display a new bolt11, with same payment_hash/amount, but with updated
      routing_hints (channels might get closed/opened, or just liquidity changed drastically).
    """
    payment_hash: bytes
    amount_msat: Optional[int]
    direction: lnutil.Direction
    status: int
    min_final_cltv_delta: int
    expiry_delay: int
    creation_ts: int = dataclasses.field(default_factory=lambda: int(time.time()))
    invoice_features: LnFeatures

    @property
    def expiration_ts(self):
        return self.creation_ts + self.expiry_delay

    def validate(self):
        assert isinstance(self.payment_hash, bytes) and len(self.payment_hash) == 32
        assert isinstance(self.direction, int)
        assert self.amount_msat is None or isinstance(self.amount_msat, int)
        if self.direction == RECEIVED:
            assert self.amount_msat != 0  # use amount_msat=None instead!
        assert isinstance(self.status, int)
        assert isinstance(self.min_final_cltv_delta, int)
        assert isinstance(self.expiry_delay, int) and self.expiry_delay > 0, repr(self.expiry_delay)
        assert isinstance(self.creation_ts, int)
        assert isinstance(self.invoice_features, LnFeatures)

    def __post_init__(self):
        self.validate()

    @property
    def db_key(self) -> str:
        return self.calc_db_key(payment_hash_hex=self.payment_hash.hex(), direction=self.direction)

    @classmethod
    def calc_db_key(cls, *, payment_hash_hex: str, direction: lnutil.Direction) -> str:
        return f"{payment_hash_hex}:{int(direction)}"


SentHtlcKey = Tuple[bytes, ShortChannelID, int]  # RHASH, scid, htlc_id


class SentHtlcInfo(NamedTuple):
    route: LNPaymentRoute
    payment_secret_orig: bytes
    payment_secret_bucket: bytes
    amount_msat: int
    bucket_msat: int
    amount_receiver_msat: int
    trampoline_fee_level: Optional[int]
    trampoline_route: Optional[LNPaymentRoute]
    # the invoice's blinded path the htlc was sent along (BOLT12); its payment_secret_orig is then the id of the
    # routing info (the key of the pay session), and payment_secret_bucket None: no payment secret in the onion
    blinded_path: Optional[BlindedPathInfo] = None
    blinded_path_idx: Optional[int] = None  # its index in the invoice's paths


class ErrorAddingPeer(Exception): pass


# set some feature flags as baseline for both LNWallet and LNGossip
# note that e.g. DATA_LOSS_PROTECT and OPTION_CHANNEL_TYPE_OPT are needed for LNGossip as many peers require it
BASE_FEATURES = (
    LnFeatures(0)
    | LnFeatures.OPTION_DATA_LOSS_PROTECT_OPT
    | LnFeatures.OPTION_STATIC_REMOTEKEY_OPT
    | LnFeatures.VAR_ONION_OPT
    | LnFeatures.PAYMENT_SECRET_OPT
    | LnFeatures.OPTION_ANCHORS_OPT
    | LnFeatures.OPTION_UPFRONT_SHUTDOWN_SCRIPT_OPT
    | LnFeatures.OPTION_CHANNEL_TYPE_OPT
)

# we do not want to receive unrequested gossip (see lnpeer.maybe_save_remote_update)
# NOTE: Also update lnutil.LN_FEATURES_IMPLEMENTED when adding a new feature
LNWALLET_FEATURES = (
    BASE_FEATURES
    | LnFeatures.OPTION_DATA_LOSS_PROTECT_REQ
    | LnFeatures.OPTION_STATIC_REMOTEKEY_REQ
    | LnFeatures.OPTION_ANCHORS_REQ
    | LnFeatures.VAR_ONION_REQ
    | LnFeatures.PAYMENT_SECRET_REQ
    | LnFeatures.BASIC_MPP_OPT
    | LnFeatures.OPTION_TRAMPOLINE_ROUTING_OPT_ELECTRUM
    | LnFeatures.OPTION_SHUTDOWN_ANYSEGWIT_OPT
    | LnFeatures.OPTION_SCID_ALIAS_OPT
    | LnFeatures.OPTION_SUPPORT_LARGE_CHANNEL_OPT
    | LnFeatures.OPTION_CHANNEL_TYPE_REQ
    # Platurum (BR-630): onion messages, optional, in init to every peer, so that a peer which relays only for nodes that
    # announced it (LND) carries our invoice requests and their answers. We still forward none unless the wallet forwards
    # payments (lnpeer.Peer.on_onion_message). Not in lnutil.LN_FEATURES_IMPLEMENTED: only even bits are read there, and
    # 38 (required) stays unknown to us (upstream PR #10671 commit 05 adds 38/39 there: BR-606).
    | LnFeatures.OPTION_ONION_MESSAGE_OPT
)


def node_announcement_carries_onion_messages(config: 'SimpleConfig') -> bool:
    """Platurum (BR-630): whether our node_announcement carries feature 39 — exactly when it did before BR-630, when the
    wallet set 39 only if it forwarded (payments or trampoline). init carries 39 always (LNWALLET_FEATURES); a node that
    does not forward keeps it out of the gossip, where strangers pick their relays. The config is read live, at each
    announcement (before BR-630 the feature set fixed it at startup); the expression is the removed one, token for token."""
    return bool(config.EXPERIMENTAL_LN_FORWARD_PAYMENTS or config.EXPERIMENTAL_LN_FORWARD_TRAMPOLINE_PAYMENTS)


LNGOSSIP_FEATURES = (
    BASE_FEATURES
    # LNGossip doesn't serve gossip but weirdly have to signal so
    # that peers satisfy our queries
    | LnFeatures.GOSSIP_QUERIES_REQ
    | LnFeatures.GOSSIP_QUERIES_OPT
)


class LNPeerManager(Logger, EventListener, NetworkRetryManager[LNPeerAddr]):

    def __init__(
        self, node_keypair,
        *,
        lnwallet_or_lngossip: 'LNWallet | LNGossip',
        features: LnFeatures,
        config: 'SimpleConfig',
    ):
        NetworkRetryManager.__init__(
            self,
            max_retry_delay_normal=3600,
            init_retry_delay_normal=600,
            max_retry_delay_urgent=300,
            init_retry_delay_urgent=4,
        )
        self.lock = threading.RLock()
        self.node_keypair = node_keypair
        self._lnwallet_or_lngossip = lnwallet_or_lngossip
        Logger.__init__(self)
        self._peers = {}  # type: Dict[bytes, Peer]  # pubkey -> Peer  # needs self.lock
        self._channelless_incoming_peers = set()  # type: Set[bytes]  # node_ids  # needs self.lock
        # Platurum (BR-734): when the peers of our channels were away, see time_away. pubkey -> [from, to]; to is None in the
        # last one until the next connection that was ready is lost
        self._away = {}  # type: Dict[bytes, deque]  # needs self.lock
        self.taskgroup = OldTaskGroup()
        self.listen_server = None  # type: Optional[asyncio.AbstractServer]
        self.features = features
        self.network = None  # type: Optional[Network]
        self.config = config
        self.stopping_soon = False  # whether we are being shut down
        self.paused = False  # whether to refrain from connecting to peers, see LNGossip.pause()
        self.register_callbacks()

    def diagnostic_name(self):
        lnw = self._lnwallet_or_lngossip
        return lnw.diagnostic_name() or lnw.__class__.__name__

    @property
    def channel_db(self) -> 'ChannelDB':
        return self.network.channel_db if self.network else None

    def uses_trampoline(self) -> bool:
        return not bool(self.channel_db)

    @property
    def peers(self) -> Mapping[bytes, Peer]:
        """Returns a read-only copy of peers."""
        with self.lock:
            return self._peers.copy()

    def channels_for_peer(self, node_id: bytes) -> Dict[bytes, Channel]:
        return self._lnwallet_or_lngossip.channels_for_peer(node_id)

    def get_peer_by_pubkey(self, pubkey: bytes) -> Optional[Peer]:
        return self._peers.get(pubkey)

    def _note_lost_connection(self, peer: Peer) -> None:
        """the caller holds self.lock"""
        if peer.initialized_at is None:
            return  # it was never ready: the peer is away as before
        periods = self._away.setdefault(peer.pubkey, deque(maxlen=64))
        if periods and periods[-1][1] is None:
            periods[-1][1] = peer.initialized_at
        # (its last message: a connection can be dead for long before that is noticed)
        periods.append([max(peer.initialized_at, peer.last_message_time), None])

    def time_away(self, pubkey: bytes, since: float) -> float:
        """Platurum (BR-734): for how many seconds since `since` (time.time()) this peer, with which we have a channel, was not
        there: from the last message of a connection that was lost until the next one was ready. 0 when nothing is known"""
        with self.lock:
            periods = [tuple(p) for p in self._away.get(pubkey, ())]
            peer = self._peers.get(pubkey)
        ready_at = peer.initialized_at if peer else None
        until = time.time() if ready_at is None else ready_at
        return sum(max(0.0, (until if to is None else to) - max(start, since)) for start, to in periods)

    def get_node_alias(self, node_id: bytes) -> Optional[str]:
        """Returns the alias of the node, or None if unknown."""
        node_alias = None
        if not self.uses_trampoline():
            node_info = self.channel_db.get_node_info_for_node_id(node_id)
            if node_info:
                node_alias = node_info.alias
        else:
            for k, v in hardcoded_trampoline_nodes().items():
                if v.pubkey.startswith(node_id):
                    node_alias = k
                    break
        return node_alias

    async def maybe_listen(self):
        # FIXME: only one LNPeerManager can listen at a time (single port)
        listen_addr = self.config.LIGHTNING_LISTEN
        if listen_addr:
            self.logger.info(f'lightning_listen enabled. will try to bind: {listen_addr!r}')
            try:
                netaddr = NetAddress.from_string(listen_addr)
            except Exception as e:
                self.logger.error(f"failed to parse config key '{self.config.cv.LIGHTNING_LISTEN.key()}'. got: {e!r}")
                return
            addr = str(netaddr.host)

            async def cb(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
                transport = LNResponderTransport(self.node_keypair.privkey, reader, writer)
                try:
                    node_id = await transport.handshake()
                except Exception as e:
                    self.logger.info(f'handshake failure from incoming connection: {e!r}')
                    return
                peername = writer.get_extra_info('peername')
                self.logger.debug(f"handshake done for incoming peer: {peername=}, node_id={node_id.hex()}")
                await self._add_peer_from_transport(node_id=node_id, transport=transport)
            try:
                self.listen_server = await asyncio.start_server(cb, addr, netaddr.port)
            except OSError as e:
                self.logger.error(f"cannot listen for lightning p2p. error: {e!r}")

    async def main_loop(self):
        self.logger.info("starting taskgroup.")
        try:
            async with self.taskgroup as group:
                await group.spawn(asyncio.Event().wait)  # run forever (until cancel)
        except Exception as e:
            self.logger.exception("taskgroup died.")
        finally:
            self.logger.info("taskgroup stopped.")

    async def _maintain_connectivity(self):
        while True:
            await asyncio.sleep(1)
            if self.stopping_soon:
                return
            if self.paused:
                continue
            now = time.time()
            if len(self._peers) >= NUM_PEERS_TARGET:
                continue
            peers = await self._get_next_peers_to_try()
            for peer in peers:
                if self._can_retry_addr(peer, now=now):
                    try:
                        await self._add_peer(peer.host, peer.port, peer.pubkey)
                    except ErrorAddingPeer as e:
                        self.logger.info(f"failed to add peer: {peer}. exc: {e!r}")

    async def _add_peer(self, host: str, port: int, node_id: bytes) -> Peer:
        if node_id in self._peers:
            return self._peers[node_id]
        port = int(port)
        peer_addr = LNPeerAddr(host, port, node_id)
        self._trying_addr_now(peer_addr)
        self.logger.info(f"adding peer {peer_addr}")
        if node_id == self.node_keypair.pubkey or self.is_our_lnwallet(node_id):
            raise ErrorAddingPeer("cannot connect to self")
        transport = LNTransport(self.node_keypair.privkey, peer_addr,
                                e_proxy=ESocksProxy.from_network_settings(self.network))
        peer = await self._add_peer_from_transport(node_id=node_id, transport=transport)
        assert peer
        return peer

    async def _add_peer_from_transport(self, *, node_id: bytes, transport: LNTransportBase) -> Optional[Peer]:
        with self.lock:
            existing_peer = self._peers.get(node_id)
            if existing_peer:
                # Two instances of the same wallet are attempting to connect simultaneously.
                # If we let the new connection replace the existing one, the two instances might
                # both keep trying to reconnect, resulting in neither being usable.
                if existing_peer.is_initialized():
                    # give priority to the existing connection
                    transport.close()
                    return None
                else:
                    # Use the new connection. (e.g. old peer might be an outgoing connection
                    # for an outdated host/port that will never connect)
                    existing_peer.close_and_cleanup()
            # limit max number of incoming channel-less peers.
            # what to do if limit is reached?
            # - chosen strategy: we don't allow new connections.
            #   - drawback: attacker can use up all our slots
            # - alternative: kick oldest channel-less peer
            #   - drawback: if many legit peers want to connect to us, we will keep kicking them
            #               in round-robin, and they will keep reconnecting. no stable state -> we self-DOS
            # TODO make slots IP-based?
            if isinstance(transport, LNResponderTransport):
                assert node_id not in self._channelless_incoming_peers
                chans = [chan for chan in self.channels_for_peer(node_id).values() if chan.is_funded()]
                if not chans:
                    if len(self._channelless_incoming_peers) > 100:
                        transport.close()
                        return None
                    self._channelless_incoming_peers.add(node_id)
            # checks done: we are adding this peer.
            peer = Peer(self._lnwallet_or_lngossip, node_id, transport)
            assert node_id not in self._peers
            self._peers[node_id] = peer
        await self.taskgroup.spawn(peer.main_loop())
        return peer

    def peer_closed(self, peer: Peer) -> None:
        chans = {}
        if isinstance(self._lnwallet_or_lngossip, LNWallet):
            chans = self.channels_for_peer(peer.pubkey)
            for chan in chans.values():
                chan.peer_state = PeerState.DISCONNECTED
                util.trigger_callback('channel', self._lnwallet_or_lngossip.wallet, chan)
        with self.lock:
            peer2 = self._peers.get(peer.pubkey)
            if peer2 is peer:
                self._peers.pop(peer.pubkey)
                if chans:
                    self._note_lost_connection(peer)
            self._channelless_incoming_peers.discard(peer.pubkey)

    def num_peers(self) -> int:
        return sum([p.is_initialized() for p in self.peers.values()])

    def is_our_lnwallet(self, node_id: bytes) -> bool:
        """Check if node_id is one of our own wallets"""
        daemon = self.network.daemon
        wallets = daemon.get_wallets() if daemon else {}  # there is no daemon when only catching up on gossip
        for wallet in wallets.values():
            if wallet.lnworker and wallet.lnworker.node_keypair.pubkey == node_id:
                return True
        return False

    def start_network(
        self, network: 'Network', *,
        listen: bool = False,
        maintain_random_peers: bool = False,
    ) -> None:
        assert network
        assert self.network is None, "already started"
        self.network = network
        assert network.config is self.config
        self._add_peers_from_config()
        asyncio.run_coroutine_threadsafe(self.main_loop(), get_asyncio_loop())
        if listen:
            tg_coro = self.taskgroup.spawn(self.maybe_listen())
            asyncio.run_coroutine_threadsafe(tg_coro, get_asyncio_loop())
        if maintain_random_peers:
            tg_coro = self.taskgroup.spawn(self._maintain_connectivity())
            asyncio.run_coroutine_threadsafe(tg_coro, get_asyncio_loop())

    async def stop(self):
        self.stopping_soon = True
        if self.listen_server:
            self.listen_server.close()
        self.unregister_callbacks()
        await self.taskgroup.cancel_remaining()

    def _add_peers_from_config(self):
        peer_list = self.config.LIGHTNING_PEERS or []
        for host, port, pubkey in peer_list:
            asyncio.run_coroutine_threadsafe(
                self._add_peer(host, int(port), bfh(pubkey)),
                get_asyncio_loop())

    def is_good_peer(self, peer: LNPeerAddr) -> bool:
        # the purpose of this method is to filter peers that advertise the desired feature bits
        # it is disabled for now, because feature bits published in node announcements seem to be unreliable
        return True
        node_id = peer.pubkey
        node = self.channel_db._nodes.get(node_id)
        if not node:
            return False
        try:
            ln_compare_features(self.features, node.features)
        except IncompatibleLightningFeatures:
            return False
        #self.logger.info(f'is_good {peer.host}')
        return True

    def on_peer_successfully_established(self, peer: Peer) -> None:
        # Platurum (BR-270, track state-restore, plan v4 D6, S6): `init` from this node on ANY peer — ours or responder,
        # a backup's, a live one, a gossip one — is a reach: no wallet publishes its saved state while the node answers.
        # Counted before the branch below, keyed by the peer's pubkey; every LNWallet keeps its own counter.
        for lnwallet in list(_saved_state_wallets):  # not through the callback manager: it keeps dead weak refs counted
            try:
                lnwallet._on_ln_node_reached(bytes(peer.pubkey))
            except Exception:
                self.logger.exception('saved state: a reach not noted')
        if isinstance(peer.transport, LNTransport):
            peer_addr = peer.transport.peer_addr
            # reset connection attempt count
            self._on_connection_successfully_established(peer_addr)
            if not self.uses_trampoline():
                # add into channel db
                self.channel_db.add_recent_peer(peer_addr)
            # save network address into channels we might have with peer
            for chan in peer.channels.values():
                chan.add_or_update_peer_addr(peer_addr)

    async def _get_next_peers_to_try(self) -> Sequence[LNPeerAddr]:
        now = time.time()
        await self.channel_db.data_loaded.wait()
        # first try from recent peers
        recent_peers = self.channel_db.get_recent_peers()
        for peer in recent_peers:
            if not peer:
                continue
            if peer.pubkey in self._peers:
                continue
            if not self._can_retry_addr(peer, now=now):
                continue
            if not self.is_good_peer(peer):
                continue
            if peer.is_onion() and not self.network.is_proxy_tor:
                continue
            return [peer]
        # try random peer from graph
        unconnected_nodes = self.channel_db.get_200_randomly_sorted_nodes_not_in(self.peers.keys())
        if unconnected_nodes:
            for node_id in unconnected_nodes:
                addrs = self.channel_db.get_node_addresses(node_id)
                if not addrs:
                    continue
                address = self.choose_preferred_address(list(addrs))
                if not address:
                    continue
                host, port, timestamp = address
                try:
                    peer = LNPeerAddr(host, port, node_id)
                except ValueError:
                    continue
                if not self._can_retry_addr(peer, now=now):
                    continue
                if not self.is_good_peer(peer):
                    continue
                #self.logger.info('taking random ln peer from our channel db')
                return [peer]

        # getting desperate... let's try hardcoded fallback list of peers
        fallback_list = constants.net.FALLBACK_LN_NODES
        fallback_list = [peer for peer in fallback_list if self._can_retry_addr(peer, now=now)
                         and not self.channel_db.is_avoided_peer(peer.pubkey)]
        if fallback_list:
            return [random.choice(fallback_list)]

        # last resort: try dns seeds (BOLT-10)
        return [peer for peer in await self._get_peers_from_dns_seeds()
                if not self.channel_db.is_avoided_peer(peer.pubkey)]

    async def _get_peers_from_dns_seeds(self) -> Sequence[LNPeerAddr]:
        # Return several peers to reduce the number of dns queries.
        if not constants.net.LN_DNS_SEEDS:
            return []
        dns_seed = random.choice(constants.net.LN_DNS_SEEDS)
        self.logger.info('asking dns seed "{}" for ln peers'.format(dns_seed))
        try:
            # note: this might block for several seconds
            # this will include bech32-encoded-pubkeys and ports
            srv_answers = await resolve_dns_srv('r{}.{}'.format(
                constants.net.LN_REALM_BYTE, dns_seed))
        except dns.exception.DNSException as e:
            self.logger.info(f'failed querying (1) dns seed "{dns_seed}" for ln peers: {repr(e)}')
            return []
        random.shuffle(srv_answers)
        num_peers = 2 * NUM_PEERS_TARGET
        srv_answers = srv_answers[:num_peers]
        # we now have pubkeys and ports but host is still needed
        peers = []
        for srv_ans in srv_answers:
            try:
                # note: this might take several seconds
                answers = await dns.asyncresolver.resolve(srv_ans['host'])
            except dns.exception.DNSException as e:
                self.logger.info(f'failed querying (2) dns seed "{dns_seed}" for ln peers: {repr(e)}')
                continue
            try:
                ln_host = str(answers[0])
                port = int(srv_ans['port'])
                bech32_pubkey = srv_ans['host'].split('.')[0]
                pubkey = get_compressed_pubkey_from_bech32(bech32_pubkey)
                peers.append(LNPeerAddr(ln_host, port, pubkey))
            except Exception as e:
                self.logger.info(f'error with parsing peer from dns seed: {repr(e)}')
                continue
        self.logger.info(f'got {len(peers)} ln peers from dns seed')
        return peers

    def choose_preferred_address(self, addr_list: Sequence[Tuple[str, int, int]]) -> Optional[Tuple[str, int, int]]:
        assert len(addr_list) >= 1
        # choose the most recent one that is an IP
        for host, port, timestamp in sorted(addr_list, key=lambda a: -a[2]):
            if is_ip_address(host):
                return host, port, timestamp
        if not self.network.is_proxy_tor:
            addr_list = [(h, p, ts) for h, p, ts in addr_list if not h.endswith('.onion')]
        if not addr_list:
            return None
        # otherwise choose one at random
        choice = random.choice(addr_list)
        return choice

    @event_listener
    def on_event_proxy_set(self, *args):
        for peer in self.peers.values():
            peer.close_and_cleanup()
        self._clear_addr_retry_times()

    @log_exceptions
    async def add_peer(self, connect_str: str) -> Peer:
        node_id, rest = extract_nodeid(connect_str)
        peer = self._peers.get(node_id)
        if not peer:
            if rest is not None:
                host, port = split_host_port(rest)
            else:
                if self.uses_trampoline():
                    addr = trampolines_by_id().get(node_id)
                    if not addr:
                        raise ConnStringFormatError(_('Address unknown for node:') + ' ' + node_id.hex())
                    host, port = addr.host, addr.port
                else:
                    addrs = self.channel_db.get_node_addresses(node_id)
                    if not addrs or not (address := self.choose_preferred_address(list(addrs))):
                        raise ConnStringFormatError(_('Don\'t know any addresses for node:') + ' ' + node_id.hex())
                    host, port, timestamp = address
            port = int(port)

            if not self.network.proxy or not self.network.proxy.enabled:
                # Try DNS-resolving the host (if needed). This is simply so that
                # the caller gets a nice exception if it cannot be resolved.
                # (we don't do the DNS lookup if a proxy is set, to avoid a DNS-leak)
                if host.endswith('.onion'):
                    raise ConnStringFormatError(_('.onion address, but no proxy configured'))
                try:
                    await asyncio.get_running_loop().getaddrinfo(host, port)
                except socket.gaierror:
                    raise ConnStringFormatError(_('Hostname does not resolve (getaddrinfo failed)'))

            # add peer
            peer = await self._add_peer(host, port, node_id)
        return peer

    async def reestablish_peer_for_given_channel(self, chan: Channel) -> None:
        await self.taskgroup.spawn(self._reestablish_peer_for_given_channel(chan))

    @ignore_exceptions
    @log_exceptions
    async def _reestablish_peer_for_given_channel(self, chan: Channel) -> None:
        if self.paused:  # Platurum (BR-141): an attempt spawned before the wallet's peers were paused
            return
        now = time.time()
        peer_addresses = []
        if self.uses_trampoline():
            addr = trampolines_by_id().get(chan.node_id)
            if addr:
                peer_addresses.append(addr)
        else:
            # will try last good address first, from gossip
            last_good_addr = self.channel_db.get_last_good_address(chan.node_id)
            if last_good_addr:
                peer_addresses.append(last_good_addr)
            # will try addresses for node_id from gossip
            addrs_from_gossip = self.channel_db.get_node_addresses(chan.node_id) or []
            for host, port, ts in addrs_from_gossip:
                peer_addresses.append(LNPeerAddr(host, port, chan.node_id))
        # will try addresses stored in channel storage
        peer_addresses += list(chan.get_peer_addresses())
        # Done gathering addresses.
        # Now select first one that has not failed recently.
        for peer in peer_addresses:
            if self._can_retry_addr(peer, urgent=True, now=now):
                await self._add_peer(peer.host, peer.port, peer.pubkey)
                return

    async def reestablish_peer_for_zero_conf_trusted_node(self) -> None:
        if self.paused:  # Platurum (BR-141)
            return
        if self.config.ZEROCONF_TRUSTED_NODE:
            peer = LNPeerAddr.from_str(self.config.ZEROCONF_TRUSTED_NODE)
            if self._can_retry_addr(peer, urgent=True):
                await self._add_peer(peer.host, peer.port, peer.pubkey)

    def last_tried_addr(self, node_id: bytes) -> Optional[LNPeerAddr]:
        """Platurum (BR-141): the address of node_id that _add_peer tried last, if any"""
        tried = [(ts, addr) for addr, (ts, _n) in list(self._last_tried_addr.items()) if addr.pubkey == node_id]
        return max(tried, key=lambda x: x[0])[1] if tried else None

    async def reconnect_allowed_peer(self, addr: LNPeerAddr) -> None:
        await self.taskgroup.spawn(self._reconnect_allowed_peer(addr))

    @ignore_exceptions
    @log_exceptions
    async def _reconnect_allowed_peer(self, addr: LNPeerAddr) -> None:
        """Platurum (BR-141, plan v3 D7'): the node the user allowed to open a channel (Connect), dialled again; an
        error (e.g. another wallet of ours: ErrorAddingPeer) stays here, never in the taskgroup"""
        if self.paused:
            return
        await self._add_peer(addr.host, addr.port, addr.pubkey)


class LNGossip(Logger):
    """The LNGossip class is a separate, unannounced Lightning node with random id that is just querying
    gossip from other nodes. The LNGossip node does not satisfy gossip queries, this is done by the
    LNWallet class(es). LNWallets are the advertised nodes used for actual payments and only satisfy
    peer queries without fetching gossip themselves. This separation is done so that gossip can be queried
    independently of the active LNWallets. LNGossip keeps a curated batch of gossip in _forwarding_gossip
    that is fetched by the LNWallets for regular forwarding."""
    max_age = 14*24*3600
    # After downtime we ask some of our peers to resend the gossip we missed (the backlog).
    # If we recorded until when we had received all the gossip, the backlog starts shortly before
    # that, as updates take a while to reach our peers. A db without that record only tells us
    # its newest update, and a session that got interrupted early has fresh updates but not the
    # older ones, so there the margin is larger.
    GOSSIP_SYNCED_MARGIN = 20 * 60  # seconds
    GOSSIP_BACKLOG_MARGIN = 2 * 3600  # seconds
    # peers mostly resend the same updates, so limit how many of them we ask, to save traffic
    GOSSIP_BACKLOG_NUM_PEERS = 2
    # A peer takes minutes to resend the gossip of a day or more (lnd sends about 200 messages
    # per second), and a mobile OS only lets us run for a few minutes in the background. So we ask
    # for a long backlog in parts, oldest first, and record how far we got after each: if we get
    # interrupted, we go on from there the next time. A part is the older half of what is left,
    # as most channels get updated at least daily, so most of the backlog is recent.
    GOSSIP_BACKLOG_LAST_PART_MAX_DURATION = 6 * 3600  # seconds
    # There is no message that marks the end of the backlog. We consider it received from a peer
    # once that peer sends as little as the peers that only relay new gossip, and has answered a
    # ping that we sent when it started to send little: a connection that stalled is quiet as well.
    GOSSIP_SYNC_TICK = 10  # seconds
    GOSSIP_CATCH_UP_QUIET_TICKS = 3
    GOSSIP_CATCH_UP_QUIET_RATE = 20  # messages per second, from a single peer
    GOSSIP_BACKLOG_PONG_TIMEOUT = LN_P2P_NETWORK_TIMEOUT  # seconds
    # Not every peer resends old gossip (LDK does not if we ask for less than six hours). A peer
    # that got quiet without having sent this many old updates does not count, and we ask another.
    # (the number that applies is lower if few updates are to be expected, see _min_gossip_backlog_updates)
    GOSSIP_BACKLOG_MIN_UPDATES = 100
    # Peers that do resend old gossip start within seconds, at hundreds of messages per second.
    # A peer that by then sent less than a tenth of the minimum, but other messages, will not:
    # no need to wait for it to get quiet.
    GOSSIP_BACKLOG_START_TIMEOUT = 15  # seconds
    # Once a peer has sent the backlog, another one that is still sending is likely sending much
    # more than we asked for, at a low rate. We do not wait for it longer than this, and disconnect,
    # to save traffic. After this time we also do not ask further peers.
    GOSSIP_BACKLOG_GRACE_TIME = 60  # seconds
    # A peer that ignores the time span we ask for sends its whole graph (LDK does, if we ask for
    # more than the last six hours), which takes it a quarter of an hour. lnd also sends updates
    # we did not ask for, the other direction of the channels that got updated, but not this many.
    GOSSIP_BACKLOG_MIN_UPDATES_NOT_ASKED_FOR = 2000
    # A peer that announces this many channels we pruned, without a policy that is not expired, gets dropped.
    GOSSIP_MAX_PRUNED_CHANS_ANNOUNCED = 300
    GOSSIP_BACKLOG_MAX_RATIO_NOT_ASKED_FOR = 4
    # a tick that is this late means that the process or the device was suspended
    GOSSIP_SUSPEND_THRESHOLD = 60  # seconds
    # On a network with many channels there is always new gossip. If none arrives for this long,
    # our peers do not relay it, and we look for others.
    GOSSIP_MAX_SILENCE = 5 * 60  # seconds
    GOSSIP_SYNCED_UNTIL_SAVE_INTERVAL = 60  # seconds
    # Peers disagree a lot about which channels exist, and channels only leave our db once their
    # policies are old. We consider a channel gone if fewer than a majority of peers still list it.
    CHANNEL_RANGE_NUM_PEERS = NUM_PEERS_TARGET
    CHANNEL_RANGE_MIN_PEER_COVERAGE = 0.9  # peers that do not know this share of our channels do not vote
    CHANNEL_RANGE_MIN_CHANNEL_AGE = 144  # blocks. a new channel might not have reached all peers yet
    # A channel that got updated shortly before our newest policy is likely alive. Only a few hours, as
    # channels often get updated shortly before they are closed, and peers forget them after 12 blocks.
    CHANNEL_RANGE_RECENT_POLICY_AGE = 3 * 3600
    # if our newest policy is older than this, we were offline for long, and we do not remove anything
    CHANNEL_RANGE_FRESH_DB_AGE = 24 * 3600
    CHANNEL_RANGE_MAX_REMOVED_FRACTION = 0.1  # sanity check, against peers with a broken view
    # A channel that only one peer lists is mostly one that this peer has not forgotten yet: closed long
    # ago, or with policies older than max_age, which we would download just to prune it. Peers differ
    # by thousands here (one listed 55k channels, the others 26k to 36k). So we ask for an unknown
    # channel of a channel range once this many peers list it...
    CHANNEL_QUERY_MIN_PEERS = 2
    # ...unless our db has hardly any channels yet (the first sync), when we take what peers list.
    CHANNEL_QUERY_FIRST_SYNC_CHANNELS = 1000

    def __init__(self, config: 'SimpleConfig'):
        self.config = config
        seed = crandom.get_rand_bytes(32)
        node = BIP32Node.from_rootseed(seed, xtype='standard')
        xprv = node.to_xprv()
        node_keypair = generate_keypair(BIP32Node.from_xkey(xprv), LnKeyFamily.NODE_KEY)
        Logger.__init__(self)
        self.lnpeermgr = LNPeerManager(node_keypair, features=LNGOSSIP_FEATURES, config=self.config, lnwallet_or_lngossip=self)
        self.taskgroup = OldTaskGroup()
        self.unknown_ids = set()
        # unknown channels of channel ranges, waiting for more peers to list them -> those peers
        self._unknown_ids_listed_by = {}  # type: Dict[bytes, Set[bytes]]
        self._forwarding_gossip = []  # type: List[GossipForwardingMessage]
        self._last_gossip_batch_ts = 0  # type: int
        # until when we have received all the gossip. None if not known (yet)
        self._gossip_synced_until = None  # type: Optional[int]
        self._gossip_sync_is_set_up = False  # type: bool
        self._gossip_catching_up = True  # type: bool
        self._gossip_catch_up_start = 0.  # type: float
        # The part of the backlog we are asking peers for: the gossip since _start and before _end.
        # No _start: there is none to ask for. No _end: it is the last part, followed by the new gossip.
        self._gossip_backlog_start = None  # type: Optional[int]
        self._gossip_backlog_end = None  # type: Optional[int]
        # the peers we asked for this part of the backlog, and when
        self._gossip_backlog_asked = {}  # type: Dict[Peer, float]
        # of those, the ones that send little, and when we pinged them for that
        self._gossip_backlog_pinged = {}  # type: Dict[Peer, float]
        self._gossip_backlog_done = set()  # type: Set[Peer]  # those that sent it
        self._gossip_backlog_first_done_time = None  # type: Optional[float]
        # The nodes that did not send what we asked for, or take too long, since we started
        # to catch up. We do not ask them again, also not if they reconnect.
        self._gossip_backlog_useless = set()  # type: Set[bytes]
        # peer -> (time, number of gossip messages received so far), for the last few ticks
        self._gossip_rx_samples = {}  # type: Dict[Peer, List[Tuple[float, int]]]
        self._gossip_last_tick = None  # type: Optional[float]
        self._gossip_paused = False  # see pause()
        # when this session started to ask its peers for new gossip, if it had no idea until when it had it
        self._gossip_news_since = None  # type: Optional[int]
        self._gossip_last_rx_time = 0.  # type: float  # when we last noticed that gossip arrived
        self._gossip_num_msgs_received = 0  # type: int
        self._gossip_synced_until_saved = 0.  # type: float
        self._num_gossip_msgs_in_processing = 0  # type: int
        self._channel_range_counts = None  # type: Optional[Dict[ShortChannelID, int]]
        self._channel_range_max_height = 0  # type: int
        self._channel_range_db_is_fresh = False  # type: bool
        self._channel_range_recent_ts = 0  # type: int
        self._channel_range_peers = set()  # type: Set[bytes]
        self._channel_range_done = False  # type: bool
        self._forwarding_gossip_lock = asyncio.Lock()
        self.gossip_request_semaphore = asyncio.Semaphore(5)
        # statistics
        self._num_chan_ann = 0
        self._num_node_ann = 0
        self._num_chan_upd = 0
        self._num_chan_upd_good = 0
        self._num_peers_resending_pruned_chans = 0

    @property
    def features(self) -> 'LnFeatures':
        return self.lnpeermgr.features

    @property
    def network(self) -> Optional['Network']:
        return self.lnpeermgr.network

    @property
    def channel_db(self) -> 'ChannelDB':
        return self.network.channel_db if self.network else None

    def uses_trampoline(self) -> bool:
        return not bool(self.channel_db)

    async def main_loop(self):
        self.logger.info("starting taskgroup.")
        try:
            async with self.taskgroup as group:
                await group.spawn(asyncio.Event().wait)  # run forever (until cancel)
        except Exception as e:
            self.logger.exception("taskgroup died.")
        finally:
            self.logger.info("taskgroup stopped.")

    def start_network(self, network: 'Network'):
        asyncio.run_coroutine_threadsafe(self.main_loop(), get_asyncio_loop())
        self.lnpeermgr.start_network(network, maintain_random_peers=True)
        for coro in [
                self.maintain_db(),
                self._maintain_forwarding_gossip(),
                self._maintain_gossip_sync(),
        ]:
            tg_coro = self.taskgroup.spawn(coro)
            asyncio.run_coroutine_threadsafe(tg_coro, get_asyncio_loop())

    async def stop(self):
        await self.lnpeermgr.stop()
        await self.taskgroup.cancel_remaining()
        if self.channel_db and self._gossip_sync_is_set_up:
            if saved := self._save_gossip_synced_until(force=True):
                # the db drops the writes that are still queued when it gets stopped
                async with ignore_after(5):
                    await saved

    async def maintain_db(self):
        await self.channel_db.data_loaded.wait()
        while True:
            if len(self.unknown_ids) == 0:
                def _maintain():
                    self.channel_db.prune_old_policies(self.max_age)
                    self.channel_db.prune_orphaned_channels()
                await asyncio.to_thread(_maintain)
            await asyncio.sleep(120)

    async def _maintain_forwarding_gossip(self):
        await self.channel_db.data_loaded.wait()
        await self.wait_for_sync()
        while True:
            async with self._forwarding_gossip_lock:
                self._forwarding_gossip = self.channel_db.get_forwarding_gossip_batch()
                self._last_gossip_batch_ts = int(time.time())
            self.logger.debug(f"{len(self._forwarding_gossip)} gossip messages available to forward")
            await asyncio.sleep(60)

    async def get_forwarding_gossip(self) -> tuple[List[GossipForwardingMessage], int]:
        async with self._forwarding_gossip_lock:
            return self._forwarding_gossip, self._last_gossip_batch_ts

    def _set_up_gossip_sync(self) -> None:
        """Decides what to catch up on, once the db is loaded."""
        if self._gossip_sync_is_set_up:
            return
        self._gossip_sync_is_set_up = True
        synced_until = self.channel_db.synced_until_at_load
        if synced_until is not None:
            synced_until = min(synced_until, int(time.time()))
        self._gossip_synced_until = synced_until
        self._start_gossip_catch_up()

    def _start_gossip_catch_up(self) -> None:
        now = int(time.time())
        if self._gossip_synced_until is not None:
            start = self._gossip_synced_until - self.GOSSIP_SYNCED_MARGIN
        elif (latest_ts := self.channel_db.latest_policy_ts_at_load) is not None:
            start = latest_ts - self.GOSSIP_BACKLOG_MARGIN
        elif self._gossip_news_since is not None:
            # The db had no policies, and the first catch-up got interrupted (a suspend, a pause):
            # the channels we fetched since then are known now, so their updates have to be asked for.
            start = self._gossip_news_since - self.GOSSIP_SYNCED_MARGIN
        else:
            # no policies: the channels get queried in full, as they are not known
            start = None
            self._gossip_news_since = now
        if start is not None:
            start = min(max(start, now - self.max_age), now)
        self._gossip_backlog_useless = set()
        self._set_gossip_backlog_part(start)
        self._gossip_catching_up = True
        self._gossip_catch_up_start = time.time()

    def _set_gossip_backlog_part(self, start: Optional[int]) -> None:
        """Sets the part of the backlog to ask peers for next, which begins at `start`."""
        end = None
        if start is not None:
            duration = int(time.time()) - start
            if duration > self.GOSSIP_BACKLOG_LAST_PART_MAX_DURATION:
                end = start + duration // 2
        self._gossip_backlog_start = start
        self._gossip_backlog_end = end
        self._gossip_backlog_asked = {}
        self._gossip_backlog_pinged = {}
        self._gossip_backlog_done = set()
        self._gossip_backlog_first_done_time = None

    def _ask_for_gossip_backlog(self, peer: 'Peer', now: float) -> Tuple[int, int]:
        """Notes that we ask the peer for the current part of the backlog.
        Returns the first_timestamp and timestamp_range for its gossip_timestamp_filter."""
        self._gossip_backlog_asked[peer] = now
        self._gossip_backlog_pinged.pop(peer, None)
        self._gossip_rx_samples.pop(peer, None)  # what it sent before says nothing about the backlog
        start, end = self._gossip_backlog_start, self._gossip_backlog_end
        return start, (end - start if end is not None else 0xFFFFFFFF)

    def _gossip_peers(self) -> List['Peer']:
        """Returns the peers that send us gossip."""
        return [peer for peer in self.lnpeermgr.peers.values() if peer.our_gossip_timestamp_filter is not None]

    def _should_ask_for_gossip_backlog(self, peer: 'Peer', peers: Iterable['Peer'], now: float) -> bool:
        """Whether to ask the peer for the backlog, `peers` being the ones that send us gossip."""
        if not self._gossip_catching_up or self._gossip_backlog_start is None:
            return False
        if peer in self._gossip_backlog_asked or peer.pubkey in self._gossip_backlog_useless:
            return False
        first_done_time = self._gossip_backlog_first_done_time
        if first_done_time is not None and now - first_done_time >= self.GOSSIP_BACKLOG_GRACE_TIME:
            return False  # we have the backlog from one peer, and waited long enough for a second one
        # the peers that are sending the backlog or have sent it
        sources = [p for p in peers if p in self._gossip_backlog_asked and p.pubkey not in self._gossip_backlog_useless]
        return len(sources) < self.GOSSIP_BACKLOG_NUM_PEERS  # more peers would mostly resend the same

    def get_gossip_timestamp_filter(self, peer: 'Peer') -> Tuple[int, int]:
        """Returns the first_timestamp and timestamp_range of the gossip_timestamp_filter for a new peer.

        `get_ids_to_query` only requests channels we do not know about yet, so without asking
        for the backlog the policies of known channels stay stale after being offline, until
        they happen to change again.
        """
        self._set_up_gossip_sync()
        now = time.time()
        if not self._should_ask_for_gossip_backlog(peer, self._gossip_peers(), now):
            return int(now), 0xFFFFFFFF
        return self._ask_for_gossip_backlog(peer, now)

    def pause(self) -> None:
        """Disconnects from the peers, and stays without gossip until resume(). The db and the path finder
        go on as they are.

        For a mobile app in the background: some systems suspend it, others let it run for hours, and then
        the gossip would go on arriving for as long, also on a metered network.
        To be called from the event loop."""
        if self._gossip_paused:
            return
        self._gossip_paused = True
        self.lnpeermgr.paused = True
        self.logger.info("pausing gossip")
        if self._gossip_sync_is_set_up:
            if not self._gossip_catching_up:
                self._advance_gossip_synced_until()
            self._save_gossip_synced_until(force=True)
        self._close_peers_while_paused()

    def resume(self) -> None:
        """Connects to peers again, and catches up on the gossip missed since pause().
        To be called from the event loop."""
        if not self._gossip_paused:
            return
        self._gossip_paused = False
        self.lnpeermgr.paused = False
        self.logger.info("resuming gossip")
        if self._gossip_sync_is_set_up:
            self._gossip_rx_samples = {}
            self._start_gossip_catch_up()

    def is_paused(self) -> bool:
        return self._gossip_paused

    def _close_peers_while_paused(self) -> None:
        for peer in list(self.lnpeermgr.peers.values()):
            peer.close_and_cleanup()

    def is_caught_up(self) -> bool:
        """Whether we received the gossip we missed while offline, and are now getting the new one."""
        if not self._gossip_sync_is_set_up or self._gossip_catching_up or self._gossip_paused:
            return False
        # if the tick is overdue then we were suspended, which the tick will notice in a moment
        last_tick = self._gossip_last_tick
        return last_tick is not None and time.time() - last_tick <= self.GOSSIP_SYNC_TICK + self.GOSSIP_SUSPEND_THRESHOLD

    def get_gossip_synced_until(self) -> Optional[int]:
        """Returns until when we have received all the gossip, if we know."""
        return self._gossip_synced_until

    async def _maintain_gossip_sync(self):
        await self.channel_db.data_loaded.wait()
        self._set_up_gossip_sync()
        while True:
            await asyncio.sleep(self.GOSSIP_SYNC_TICK)
            try:
                self._gossip_sync_tick()
            except Exception:
                # we share the taskgroup with the maintenance of the db
                self.logger.exception("gossip sync tick failed")

    def _gossip_sync_tick(self) -> None:
        now = time.time()
        last_tick, self._gossip_last_tick = self._gossip_last_tick, now
        if self._gossip_paused:
            # a connection that was being made when we got paused might have been established since
            self._close_peers_while_paused()
            return
        peers = self._gossip_peers()
        num_samples = self.GOSSIP_CATCH_UP_QUIET_TICKS + 1
        self._gossip_rx_samples = {
            peer: (self._gossip_rx_samples.get(peer, []) + [(now, peer.num_gossip_msgs_received)])[-num_samples:]
            for peer in peers}
        num_msgs_received = self._num_chan_ann + self._num_node_ann + self._num_chan_upd
        if num_msgs_received != self._gossip_num_msgs_received:
            self._gossip_num_msgs_received = num_msgs_received
            self._gossip_last_rx_time = now
        if last_tick is not None and now - last_tick > self.GOSSIP_SYNC_TICK + self.GOSSIP_SUSPEND_THRESHOLD:
            # While we slept the peers likely disconnected, and what they sent meanwhile is lost.
            self.logger.info(f"woke up after {now - last_tick:.0f} seconds. catching up on gossip")
            self._gossip_rx_samples = {}
            self._start_gossip_catch_up()
        elif not self._gossip_catching_up:
            if not peers:
                self.logger.info("lost all gossip peers. will catch up on gossip")
            elif (now - self._gossip_last_rx_time > self.GOSSIP_MAX_SILENCE
                    and self.channel_db.num_policies >= 100 * self.GOSSIP_BACKLOG_MIN_UPDATES):
                self.logger.info("no gossip from our peers for a while. will catch up on gossip")
            elif (self._gossip_synced_until is not None and min(
                    peer.our_gossip_timestamp_filter.first_timestamp for peer in peers)
                    > max(self._gossip_synced_until, int(self._gossip_last_rx_time)) + 2 * self.GOSSIP_SYNC_TICK):
                # E.g. the connections died without closing, and each got replaced by a peer that relays
                # only new gossip, but not before the next one connected: no tick saw that we had none.
                self.logger.info("our gossip peers all connected after we last had gossip. will catch up on gossip")
            else:
                # (not "now": the peers might have stopped relaying gossip)
                self._advance_gossip_synced_until()
                self._save_gossip_synced_until()
                return
            self._start_gossip_catch_up()
        self._update_gossip_backlog_peers(now, peers)
        if not self._is_gossip_backlog_received():
            return
        if self._gossip_backlog_end is not None:
            # that was a part of it. the peers that sent it get to send the next part
            self._gossip_synced_until = self._gossip_backlog_end
            self._save_gossip_synced_until(force=True)
            sources = [peer for peer in peers if peer in self._gossip_backlog_done]
            self._set_gossip_backlog_part(self._gossip_backlog_end)
            for peer in sources:
                self._request_gossip_backlog(peer, now)
            return
        self._gossip_catching_up = False
        # (not "now": other things than the backlog can have held us up, with no gossip arriving)
        self._advance_gossip_synced_until()
        self._save_gossip_synced_until(force=True)
        self.logger.info(f"caught up on gossip in {now - self._gossip_catch_up_start:.0f} seconds")

    def _advance_gossip_synced_until(self) -> None:
        """We have the gossip up to the time it last arrived."""
        last_rx_time = int(self._gossip_last_rx_time)
        if last_rx_time > (self._gossip_synced_until or 0):
            self._gossip_synced_until = last_rx_time

    def _gossip_rx_rate(self, peer: 'Peer', *, num_ticks: int = None) -> Optional[float]:
        """Returns the number of gossip messages per second the peer sent over the last few ticks."""
        if num_ticks is None:
            num_ticks = self.GOSSIP_CATCH_UP_QUIET_TICKS
        samples = self._gossip_rx_samples.get(peer, [])
        if len(samples) <= num_ticks:
            return None
        (t0, n0), (t1, n1) = samples[-num_ticks - 1], samples[-1]
        return (n1 - n0) / max(t1 - t0, 1)

    def _min_gossip_backlog_updates(self, now: float) -> int:
        """Returns how many old updates a peer has to send for the current part of the backlog,
        for us to believe that it does resend old gossip."""
        start, end = self._gossip_backlog_start, self._gossip_backlog_end
        if start is None:
            return 0
        # the updates that are too old to be news, see Peer.GOSSIP_NEWS_MAX_AGE
        end = min(end if end is not None else now, now - Peer.GOSSIP_NEWS_MAX_AGE)
        # Peers resend the updates that are the newest of their channel. Most nodes refresh the
        # updates of their channels daily (lnd does), so most of those are from the last day:
        # on mainnet three quarters of the policies. We reckon with half.
        last_day_start = now - 24 * 3600
        num_expected = self.channel_db.num_policies / 2 * max(end - max(start, last_day_start), 0) / (24 * 3600)
        # The rest is older, up to max_age, after which we drop a policy. On mainnet a time span of
        # some days ago had a fifth of what an even spread of all policies over max_age would give.
        num_expected += self.channel_db.num_policies / 5 * max(min(end, last_day_start) - start, 0) / self.max_age
        # a tenth of that is not too much to ask for
        return min(self.GOSSIP_BACKLOG_MIN_UPDATES, int(num_expected / 10))

    def _update_gossip_backlog_peers(self, now: float, peers: Sequence['Peer']) -> None:
        """Checks how the peers we asked for the backlog are doing, and asks others if needed."""
        min_updates = self._min_gossip_backlog_updates(now)
        first_done_time = self._gossip_backlog_first_done_time
        for peer in peers:
            if not self._is_sending_gossip_backlog(peer):
                continue
            rate = self._gossip_rx_rate(peer)
            asked_time = self._gossip_backlog_asked[peer]
            num_updates = peer.num_gossip_backlog_updates_received
            num_not_asked_for = peer.num_gossip_updates_not_asked_for
            is_quiet = rate is not None and rate <= self.GOSSIP_CATCH_UP_QUIET_RATE
            # Once it is quiet: has it sent everything, or did the connection stall? A pong will tell.
            # We ping as soon as it sends little, to have the pong by the time we call it quiet.
            last_rate = self._gossip_rx_rate(peer, num_ticks=1)
            if last_rate is None or last_rate > self.GOSSIP_CATCH_UP_QUIET_RATE:
                self._gossip_backlog_pinged.pop(peer, None)
            elif peer not in self._gossip_backlog_pinged:
                self._gossip_backlog_pinged[peer] = now
                try:
                    peer.send_ping()
                except Exception as e:
                    self.logger.info(f"could not ping {peer.pubkey.hex()[:10]}: {e!r}")
            reason = None
            if peer.is_querying_short_channel_ids:
                pass  # its updates are not counted meanwhile, as replies to queries contain old ones
            elif (10 * num_updates < min_updates and now - asked_time >= self.GOSSIP_BACKLOG_START_TIMEOUT
                    and peer.last_message_time > asked_time):
                # (not just zero: the odd update that arrives as news is old enough to be counted)
                reason = "does not send the gossip backlog we asked for"
            elif (num_not_asked_for >= self.GOSSIP_BACKLOG_MIN_UPDATES_NOT_ASKED_FOR
                    and num_not_asked_for > self.GOSSIP_BACKLOG_MAX_RATIO_NOT_ASKED_FOR * num_updates):
                reason = "sends gossip we did not ask for, instead of the backlog. disconnecting"
            elif not is_quiet:  # still sending
                waiting_since = max(first_done_time or now, asked_time)
                if now - waiting_since >= self.GOSSIP_BACKLOG_GRACE_TIME:
                    reason = "takes too long to send the gossip backlog. disconnecting"
            elif peer not in self._gossip_backlog_pinged:
                pass  # it sent little over the last ticks, but not in the last one. not quiet after all
            elif peer.last_pong_time < self._gossip_backlog_pinged[peer]:
                if now - self._gossip_backlog_pinged[peer] >= self.GOSSIP_BACKLOG_PONG_TIMEOUT:
                    # the connection is dead, which says nothing about what the node would send
                    self.logger.info(f"{peer.pubkey.hex()[:10]} does not respond. disconnecting")
                    del self._gossip_backlog_asked[peer]  # so that another peer gets asked right away
                    peer.close_and_cleanup()
            elif num_updates >= min_updates:
                self._gossip_backlog_done.add(peer)
                if self._gossip_backlog_first_done_time is None:
                    self._gossip_backlog_first_done_time = now
            else:
                reason = "did not send the gossip backlog we asked for"
            if reason:
                self.logger.info(f"{peer.pubkey.hex()[:10]} {reason}")
                self._gossip_backlog_useless.add(peer.pubkey)
                if reason.endswith("disconnecting"):
                    peer.close_and_cleanup()
                elif self._gossip_backlog_end is not None:
                    # we asked it for a time span in the past. let it send the new gossip
                    self._request_gossip(peer, int(now))
        # Ask the peers that are already connected, as they will not get replaced by new ones.
        # (also after a suspend: if a connection is dead, the peer is gone by one of the next ticks)
        peers = [peer for peer in peers if peer in self.lnpeermgr.peers.values()]  # not those dropped above
        for peer in peers:
            # (not during a query for channels: the reply consists of old gossip as well)
            if not peer.is_querying_short_channel_ids and self._should_ask_for_gossip_backlog(peer, peers, now):
                self._request_gossip_backlog(peer, now)
        if (peers and self._gossip_catching_up and self._gossip_backlog_start is not None
                and not self._gossip_backlog_done and len(self.lnpeermgr.peers) >= NUM_PEERS_TARGET
                and all(peer.pubkey in self._gossip_backlog_useless for peer in peers)):
            # None of our peers resends old gossip, and we do not connect to more peers while we
            # have enough of them. Make room for one. (peers that connect are asked right away)
            self.logger.info("no peer sent the gossip backlog. disconnecting from one of them")
            peers[0].close_and_cleanup()
        if self.logger.isEnabledFor(logging.DEBUG) and self._gossip_catching_up:
            def state(peer):
                if peer in self._gossip_backlog_done:
                    return ' done'
                if peer.pubkey in self._gossip_backlog_useless:
                    return ' useless'
                return ' asked' if peer in self._gossip_backlog_asked else ''
            self.logger.debug("catching up on gossip. peers (msgs/s, old updates): " + ', '.join(
                f"{peer.pubkey.hex()[:6]} {'?' if (rate := self._gossip_rx_rate(peer)) is None else round(rate)} "
                f"{peer.num_gossip_backlog_updates_received}{state(peer)}"
                for peer in peers) + f". unknown_ids={len(self.unknown_ids)}")

    def on_channel_announced(self, peer: 'Peer', short_channel_id: bytes) -> bool:
        """Returns whether to disconnect from the peer.

        Some nodes answer a gossip_timestamp_filter with the announcements of all the channels they
        have no recent policy for: thousands of them, megabytes, and again every time we ask. Those are
        the channels we pruned (see ChannelDB.prune_orphaned_channels), and we drop them again as they
        arrive (see process_gossip). The nodes we saw sending a channel with its policies (lnd) send
        them right after the announcement, so the channels that wait for one do not add up for them.
        (A node that sent hundreds of announcements first, of channels that came back to life, and
        their policies only after, would be taken for the former.)
        """
        if not self.channel_db.is_recently_orphaned(short_channel_id):
            return False
        peer.pruned_chans_announced.add(short_channel_id)
        if len(peer.pruned_chans_announced) < self.GOSSIP_MAX_PRUNED_CHANS_ANNOUNCED:
            return False
        self.logger.info(f"{peer.pubkey.hex()[:10]} resends the channels without a recent policy that we pruned. "
                         f"disconnecting")
        self._num_peers_resending_pruned_chans += 1
        self._gossip_backlog_useless.add(peer.pubkey)  # not to be asked for the backlog if it connects again
        self.channel_db.avoid_peer(peer.pubkey)  # it would do the same the next time
        return True

    def on_channel_update_of_announced(self, peer: 'Peer', payload: dict) -> None:
        """A policy that is not expired, for a channel we pruned that the peer announced: the channel is alive."""
        if time.time() - payload['timestamp'] <= self.max_age:
            peer.pruned_chans_announced.discard(payload['short_channel_id'])

    def _is_sending_gossip_backlog(self, peer: 'Peer') -> bool:
        """Whether we asked the peer for this part of the backlog and still wait for it."""
        return (peer in self._gossip_backlog_asked and peer not in self._gossip_backlog_done
                and peer.pubkey not in self._gossip_backlog_useless)

    def _request_gossip(self, peer: 'Peer', first_timestamp: int, timestamp_range: int = 0xFFFFFFFF) -> None:
        """Sends a new gossip_timestamp_filter to a peer that is connected already."""
        try:
            peer.request_gossip(first_timestamp, timestamp_range)
        except Exception as e:
            self.logger.info(f"could not send a gossip_timestamp_filter to {peer.pubkey.hex()[:10]}: {e!r}")

    def _request_gossip_backlog(self, peer: 'Peer', now: float) -> None:
        """Asks a peer that is connected already for the current part of the backlog."""
        self._request_gossip(peer, *self._ask_for_gossip_backlog(peer, now))

    def _is_gossip_backlog_received(self) -> bool:
        peers = self._gossip_peers()
        # (Without peers this can hold as well, if one of them had sent the backlog. The next tick
        # then finds that we have no peers, and we catch up from the time gossip last arrived.)
        if any(peer.is_querying_short_channel_ids for peer in peers):
            return False  # fetching channels we did not know of
        if self.unknown_ids and any(peer.answers_channel_queries for peer in peers):
            return False
        # (not zero: there are always some new messages waiting for the next batch)
        num_msgs_to_process = self._num_gossip_msgs_in_processing + sum(peer.recv_gossip_queue.qsize() for peer in peers)
        if num_msgs_to_process > self.GOSSIP_CATCH_UP_QUIET_RATE * self.GOSSIP_SYNC_TICK:
            return False
        if self._gossip_backlog_start is not None:
            # a peer has sent it, and no other peer is still sending it
            return bool(self._gossip_backlog_done) and not any(self._is_sending_gossip_backlog(peer) for peer in peers)
        # Nothing to ask for: the db is new, and we fetch all the channels by their ids.
        # A peer that just connected needs a moment to tell us which channels exist.
        return any(self._gossip_rx_rate(peer) is not None for peer in peers)

    def _save_gossip_synced_until(self, *, force: bool = False) -> Optional[asyncio.Future]:
        if self._gossip_synced_until is None:
            return None
        now = time.time()
        if not force and now - self._gossip_synced_until_saved < self.GOSSIP_SYNCED_UNTIL_SAVE_INTERVAL:
            return None
        self._gossip_synced_until_saved = now
        return self.channel_db.save_synced_until(self._gossip_synced_until)

    async def on_channel_range_reply(self, peer_node_id: bytes, ids: Iterable[bytes]) -> None:
        """Removes the channels listed by fewer than a majority of the first few peers of this session.

        The decision is taken only once per session, so that further peers do not move the bar.
        Only channels we already know of when the first reply arrives are considered. Channels updated
        shortly before our newest policy are kept, and nothing gets removed if we were offline for long.
        """
        if self._channel_range_done or peer_node_id in self._channel_range_peers:
            return
        if self._channel_range_counts is None:
            self._channel_range_counts = {scid: 0 for scid in self.channel_db.get_channel_ids()}
            self._channel_range_max_height = self.network.get_local_height() - self.CHANNEL_RANGE_MIN_CHANNEL_AGE
            latest_ts = self.channel_db.latest_policy_ts_at_load
            self._channel_range_db_is_fresh = (
                latest_ts is not None and latest_ts > int(time.time()) - self.CHANNEL_RANGE_FRESH_DB_AGE)
            # relative to our newest policy when the db was loaded, before gossip or failed payments
            # of this session could add newer ones
            self._channel_range_recent_ts = (latest_ts or 0) - self.CHANNEL_RANGE_RECENT_POLICY_AGE
        counts = self._channel_range_counts
        ids = set(ids)
        listed = [short_channel_id for short_channel_id in counts if short_channel_id in ids]
        if len(listed) < self.CHANNEL_RANGE_MIN_PEER_COVERAGE * len(counts):
            self.logger.info(f"peer lists only {len(listed)} of our {len(counts)} channels. ignoring its channel range")
            return
        self._channel_range_peers.add(peer_node_id)
        for short_channel_id in listed:
            counts[short_channel_id] += 1
        if len(self._channel_range_peers) < self.CHANNEL_RANGE_NUM_PEERS:
            return
        self._channel_range_done = True
        self._channel_range_counts = None
        if not self._channel_range_db_is_fresh:
            return
        majority = self.CHANNEL_RANGE_NUM_PEERS // 2 + 1
        recent_ts = self._channel_range_recent_ts
        absent = {
            short_channel_id for short_channel_id, count in counts.items()
            if count < majority
            and short_channel_id.block_height <= self._channel_range_max_height
            and not self.channel_db.has_policy_newer_than(short_channel_id, recent_ts)
        }
        if len(absent) > self.CHANNEL_RANGE_MAX_REMOVED_FRACTION * len(counts):
            self.logger.warning(f"not removing {len(absent)} of {len(counts)} channels absent from peers: too many")
            return
        if absent:
            await run_in_thread(partial(self.channel_db.remove_channels_absent_from_peers, absent))

    async def add_new_ids(
            self, ids: Iterable[bytes], *, skip_recently_orphaned: bool = False,
            listed_by: Optional[bytes] = None,
    ):
        """Adds the channels we do not know to the ones to query. listed_by: the peer whose channel range
        lists them; these are queried once CHANNEL_QUERY_MIN_PEERS peers list them."""
        known = self.channel_db.get_channel_ids()
        new = set(ids) - set(known)
        if skip_recently_orphaned:
            new -= self.channel_db.get_recently_orphaned_channel_ids()
        if listed_by is not None and self.channel_db.num_usable_channels >= self.CHANNEL_QUERY_FIRST_SYNC_CHANNELS:
            listed = self._unknown_ids_listed_by
            for short_channel_id in [scid for scid in listed if scid in known]:
                del listed[short_channel_id]  # we learned of it otherwise
            confirmed = set()
            for short_channel_id in new:
                peers = listed.setdefault(short_channel_id, set())
                peers.add(listed_by)
                if len(peers) >= self.CHANNEL_QUERY_MIN_PEERS:
                    confirmed.add(short_channel_id)
            for short_channel_id in confirmed:
                del listed[short_channel_id]
            new = confirmed
        self.unknown_ids.update(new)
        util.trigger_callback('unknown_channels', len(self.unknown_ids))
        util.trigger_callback('gossip_peers', self.lnpeermgr.num_peers())
        util.trigger_callback('ln_gossip_sync_progress')

    def get_ids_to_query(self, peer: 'Peer') -> Sequence[bytes]:
        """Returns some channels we do not know yet, for the peer to be queried for."""
        if self._gossip_catching_up:
            if self._is_sending_gossip_backlog(peer):
                # we tell that a peer resends old gossip from what it sends, so we do not ask it for more of it
                return []
            if peer.pubkey in self._gossip_backlog_useless and any(
                    other.answers_channel_queries and other.pubkey not in self._gossip_backlog_useless
                    for other in self._gossip_peers()):
                # The peers that do not resend old gossip mostly do not answer these queries either,
                # which holds the channels back until the query times out. Leave them to the others.
                return []
        N = 500
        l = list(self.unknown_ids)
        self.unknown_ids = set(l[N:])
        util.trigger_callback('unknown_channels', len(self.unknown_ids))
        util.trigger_callback('ln_gossip_sync_progress')
        return l[0:N]

    def get_sync_progress_estimate(self) -> Tuple[Optional[int], Optional[int], Optional[int]]:
        """Estimates the gossip synchronization process and returns the number
        of synchronized channels, the total channels in the network and a
        rescaled percentage of the synchronization process."""
        if self.lnpeermgr.num_peers() == 0:
            return None, None, None
        nchans_with_0p, nchans_with_1p, nchans_with_2p = self.channel_db.get_num_channels_partitioned_by_policy_count()
        num_db_channels = nchans_with_0p + nchans_with_1p + nchans_with_2p
        num_nodes = self.channel_db.num_nodes
        num_nodes_associated_to_chans = max(len(self.channel_db._channels_for_node.keys()), 1)
        # some channels will never have two policies (only one is in gossip?...)
        # so if we have at least 1 policy for a channel, we consider that channel "complete" here
        current_est = num_db_channels - nchans_with_0p
        total_est = len(self.unknown_ids) + num_db_channels

        progress_chans = current_est / total_est if total_est and current_est else 0
        # consider that we got at least 10% of the node anns of node ids we know about
        progress_nodes = min((num_nodes / num_nodes_associated_to_chans) * 10, 1)
        progress = (progress_chans * 3 + progress_nodes) / 4  # weigh the channel progress higher
        # self.logger.debug(f"Sync process chans: {progress_chans} | Progress nodes: {progress_nodes} | "
        #                   f"Total progress: {progress} | NUM_NODES: {num_nodes} / {num_nodes_associated_to_chans}")
        progress_percent = (1.0 / 0.95 * progress) * 100
        progress_percent = min(progress_percent, 100)
        progress_percent = round(progress_percent)
        # take a minimal number of synchronized channels to get a more accurate
        # percentage estimate
        if current_est < 200:
            progress_percent = 0
        return current_est, total_est, progress_percent

    @ignore_exceptions
    @log_exceptions
    async def process_gossip(self, chan_anns, node_anns, chan_upds):
        # note: we run in the originating peer's TaskGroup, so we can safely raise here
        #       and disconnect only from that peer
        num_msgs = len(chan_anns) + len(node_anns) + len(chan_upds)
        self._num_gossip_msgs_in_processing += num_msgs
        try:
            await self._process_gossip(chan_anns, node_anns, chan_upds)
        finally:
            self._num_gossip_msgs_in_processing -= num_msgs

    async def _process_gossip(self, chan_anns, node_anns, chan_upds):
        await self.channel_db.data_loaded.wait()

        # channel announcements
        def process_chan_anns():
            # Peers resend the announcement of every channel that has a new update. Checking the
            # four signatures of each is most of the work when catching up after being offline.
            known = self.channel_db.get_channel_ids()
            new_chan_anns = [payload for payload in chan_anns if payload['short_channel_id'] not in known]
            # Peers also send the announcements of channels we pruned recently, with the same old policies
            # (prune_orphaned_channels): we would add them only to prune them again. A channel that got a
            # fresh policy is alive, and is taken.
            if new_chan_anns and (recently_orphaned := self.channel_db.get_recently_orphaned_among(
                    [payload['short_channel_id'] for payload in new_chan_anns])):
                now = int(time.time())
                fresh = {
                    payload['short_channel_id'] for payload in chan_upds
                    if now - payload['timestamp'] <= self.max_age}
                new_chan_anns = [
                    payload for payload in new_chan_anns
                    if payload['short_channel_id'] not in recently_orphaned or payload['short_channel_id'] in fresh]
            for payload in new_chan_anns:
                self.channel_db.verify_channel_announcement(payload)
            self.channel_db.add_channel_announcements(new_chan_anns)
        await run_in_thread(process_chan_anns)

        # node announcements
        def process_node_anns():
            valid_node_anns = []
            for payload in node_anns:
                try:
                    self.channel_db.verify_node_announcement(payload)
                except InvalidGossipMsg:
                    # Not raising: we would lose the channel updates of this batch as well.
                    # (peers do relay such announcements, e.g. in replies to queries for channels)
                    continue
                valid_node_anns.append(payload)
            self.channel_db.add_node_announcements(valid_node_anns)
            return len(node_anns) - len(valid_node_anns)
        num_invalid_node_anns = await run_in_thread(process_node_anns)
        if num_invalid_node_anns:
            self.logger.info(f"ignoring {num_invalid_node_anns} node announcements with an invalid signature")
        # channel updates
        categorized_chan_upds = await run_in_thread(partial(
            self.channel_db.add_channel_updates,
            chan_upds,
            max_age=self.max_age))
        orphaned = categorized_chan_upds.orphaned
        if orphaned:
            self.logger.info(f'adding {len(orphaned)} unknown channel ids')
            orphaned_ids = [c['short_channel_id'] for c in orphaned]
            # (these updates are not expired: the channels are alive, also those we pruned recently)
            await run_in_thread(partial(self.channel_db.forget_orphaned_channels, orphaned_ids))
            await self.add_new_ids(orphaned_ids)

        self._num_chan_ann += len(chan_anns)
        self._num_node_ann += len(node_anns)
        self._num_chan_upd += len(chan_upds)
        self._num_chan_upd_good += len(categorized_chan_upds.good)

    def is_synced(self) -> bool:
        _, _, percentage_synced = self.get_sync_progress_estimate()
        if percentage_synced is not None and percentage_synced >= 100:
            return True
        return False

    async def wait_for_sync(self, times_to_check: int = 3):
        """Check if we have 100% sync progress `times_to_check` times in a row (because the
        estimate often jumps back after some seconds when doing initial sync)."""
        while True:
            if self.is_synced():
                times_to_check -= 1
                if times_to_check <= 0:
                    return
            await asyncio.sleep(10)
            # flush the gossip queue so we don't forward old gossip after sync is complete
            self.channel_db.get_forwarding_gossip_batch()

    def channels_for_peer(self, node_id: bytes) -> Dict[bytes, Channel]:
        return {}


def _age_for_log(timestamp: Optional[int], *, now: Optional[int] = None) -> str:
    if not timestamp:
        return 'n/a'
    seconds = max(0, (now or int(time.time())) - timestamp)
    if seconds < 120:
        return f'{seconds}s'
    if seconds < 2 * 3600:
        return f'{seconds // 60}m'
    if seconds < 2 * 86400:
        return f'{seconds // 3600}h'
    return f'{seconds // 86400}d'


def _scid_for_log(edge: 'RouteEdge') -> 'ShortChannelID':
    """the scid the network knows (a route hint may have a local one, see local_scid_for_route_hint)"""
    return edge.onion_short_channel_id or edge.short_channel_id


def _route_fee_msat(route: 'LNPaymentRoute', amount_msat: int) -> int:
    """fee for the route, not counting the first channel (ours), as in the onion we create"""
    amt = amount_msat
    for i in range(len(route) - 1, 0, -1):
        amt += route[i].fee_of_start_node(amt, way_in=route[i - 1])
    return amt - amount_msat


def _blinded_fee_msat(blinded_path: Optional['BlindedPathInfo'], amount_msat: int) -> int:
    """Platurum (BR-615, plan A3): the fee of a blinded path for an htlc of amount_msat to the recipient, as BOLT 4
    counts it (rounded down); 0 without a path"""
    if blinded_path is None:
        return 0
    payinfo = blinded_path.payinfo
    return fee_for_edge_msat(
        forwarded_amount_msat=amount_msat,
        fee_base_msat=payinfo.fee_base_msat,
        fee_proportional_millionths=payinfo.fee_proportional_millionths)


def _htlc_fee_msat(route: 'LNPaymentRoute', amount_msat: int, blinded_path: Optional['BlindedPathInfo']) -> int:
    """Platurum (BR-615, plan A3): the fees of an htlc of amount_msat to the recipient: of the route, and of the blinded
    path at its end (the route then ends at the path's introduction node, which gets amount_msat plus the path's fee)"""
    blinded_fee_msat = _blinded_fee_msat(blinded_path, amount_msat)
    return blinded_fee_msat + _route_fee_msat(route, amount_msat + blinded_fee_msat)


# Platurum (BR-476/BR-442, track pay-honest-end, plan v2 D2): why part of a payment's amount was not sent
_UNSENT_OWN = 'own'  # our own channels refused a part
_UNSENT_NO_ROUTE_PART = 'no_route_part'  # no route for the rest while parts were really unresolved
_UNSENT_NO_ROUTE_WHOLE = 'no_route_whole'  # no route, nothing unresolved
_UNSENT_FEE_BUDGET = 'fee_budget'
# the classes of an end that is not decided by an unsent amount
_FAILED_RELEASED = 'released'  # the recipient's MPP timeout
_FAILED_ON_THE_WAY = 'on_the_way'  # the attempts or the time used up, or a failure whose sender is unknown
_FAILED_WEAK_CONNECTION = 'weak_connection'  # (BR-734) our connection to the partner was down for the time of the search
_FAILED_REFUSED = 'refused'  # (BR-786) one of _RECIPIENT_REFUSES
_FAILED_UNKNOWN = 'unknown'  # nothing kept: the session that chose a reason did not run in this process


# (BR-786) the recipient does not take the payment. It does not say why: the invoice is paid, cancelled or expired, the amount is
# wrong, or its chain tip is not ours. The last two: older nodes, for what the first one covers since
_RECIPIENT_REFUSES = (
    OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS,
    OnionFailureCode._LEGACY_INCORRECT_PAYMENT_AMOUNT,
    OnionFailureCode.FINAL_EXPIRY_TOO_SOON,
)


def _payment_failure_text(cls: str) -> str:
    """the words a payment failure of class `cls` is told in (translated now, not at import: plan v2 E10)"""
    if cls == _UNSENT_OWN:
        return _('Your channels cannot send this amount right now: not enough room in them for it with the fees, '
                 'or a channel is not ready.')
    if cls == _UNSENT_NO_ROUTE_PART:
        return _('No route was found for part of the amount.')
    if cls == _UNSENT_NO_ROUTE_WHOLE:
        return str(NoPathFound())
    if cls == _UNSENT_FEE_BUDGET:
        return str(FeeBudgetExceeded())
    if cls == _FAILED_RELEASED:
        return _('The recipient did not receive the whole amount in time and returned the parts.')
    if cls == _FAILED_ON_THE_WAY:
        return _('Nodes on the way could not pass the payment on (a temporary failure). Try again later.')
    if cls == _FAILED_WEAK_CONNECTION:
        return _('The connection was weak, so the payment did not go through in time. Try again when the connection is '
                 'better.')
    if cls == _FAILED_REFUSED:  # («returns»: other parts may still be on the way)
        return _('The recipient did not accept the payment: this invoice may already be paid, cancelled or expired. The '
                 'money returns to your wallet.')
    if cls == _FAILED_UNKNOWN:
        return _('The reason is unknown: the app was closed while the payment was on the way.')
    raise ValueError(cls)


class BlindedPathsExhausted(NoPathFound):
    """Platurum (BR-615, plan v2 A4, the owner's order BR-605): a BOLT12 payment found no way on after a path of the
    invoice failed inside its blinded part: no path of the invoice is left, or none gave a route for what is left to
    send. LNWallet.pay_bolt12_offer requests a new invoice once then."""


class Bolt12InvoiceRefused(InvoiceError):
    """Platurum (BR-615, plan v2 A5): a BOLT12 invoice not paid, as it is not the one asked for (its amount)"""


class Bolt12NoDirectChannel(NoPathFound):
    """Platurum (BR-615, F9): with trampoline (no map of the network) a BOLT12 invoice is paid only over a channel of
    ours to the introduction node of one of its blinded paths, and there is none"""


class PaymentGaveUp(PaymentFailure):
    """Platurum (BR-479's addendum, track pay-ceiling plan v1 D4): the normal end of a payment whose attempts or time
    are used up. The session tells it at INFO where it is raised; _log_exceptions_but_giving_up does not log it again."""


def _log_exceptions_but_normal_ends(normal_end: Callable[[BaseException], Optional[str]]):
    """Platurum (track pay-ceiling D4; BR-479, batch-111a item 3): util.log_exceptions (logs with the traceback, and
    re-raises) — except for a NORMAL end of the call, which is not an error: normal_end(e) gives its one INFO line
    (no traceback), or None for an error, logged as before. PaymentGaveUp is told at INFO where it is raised: not
    logged again. Every exception is re-raised unchanged."""
    def decorator(func):
        assert inspect.iscoroutinefunction(func), 'func needs to be a coroutine'

        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            try:
                return await func(*args, **kwargs)
            except (asyncio.CancelledError, PaymentGaveUp):
                raise
            except BaseException as e:
                try:
                    line = normal_end(e)
                    if line is not None:
                        args[0].logger.info(f"{func.__name__}: {line}")
                    else:
                        args[0].logger.exception(f"Exception in {func.__name__}: {repr(e)}")
                except BaseException as e2:
                    print(f"logging exception raised: {repr(e2)}... orig exc: {repr(e)} in {func.__name__}")
                raise
        return wrapper
    return decorator


def _payment_normal_end(e: BaseException) -> Optional[str]:
    """BR-479: a PaymentFailure is how a payment ends that could not be made (no path, the fee budget, our own refusal,
    the recipient's MPP timeout, ...): the reason a user is shown, not a bug"""
    if isinstance(e, PaymentFailure):
        return f"the payment ended: {e!r}: {e}"  # the class and its detail as before, then the reason told
    return None


def _opening_normal_end(e: BaseException) -> Optional[str]:
    """BR-479: «Cancel opening» of the Android opening window — the gate (gui/qml/qechannelgate.py) raises
    ChannelOpeningCancelled. The core does not import the GUI: the class is looked up in the module only if that
    module is loaded (if it is not, no exception of it can exist)"""
    gate_module = sys.modules.get('electrum.gui.qml.qechannelgate')
    cancelled = getattr(gate_module, 'ChannelOpeningCancelled', None)
    if cancelled is not None and isinstance(e, cancelled):
        return f"opening cancelled by the user: {e}"
    return None


_log_exceptions_but_giving_up = _log_exceptions_but_normal_ends(_payment_normal_end)


class PaySession(Logger):

    # how long we wait for another htlc to resolve after receiving a failure for one sent htlc.
    TIMEOUT_WAIT_FOR_NEXT_RESOLVED_HTLC = 0.5
    FAILED_HTLCS_PER_PENALTY_WEIGHT = 10  # the weight grows by 1 every this many failed htlcs
    MAX_PENALTY_WEIGHT = 10
    # Platurum (BR-501, track pay-ceiling D1): after temporary channel failures on this many different channels of a
    # node into the same next node, that direction of the node counts as dry for the rest of the payment
    DRY_DIRECTION_MIN_CHANNELS = 2
    # Platurum (BR-699, track inbound-fee D5): after refusals over this many different ways into a node, no other node
    # forwards to it for the rest of the payment: its outgoing price may be the false one, whatever the way in
    REFUSED_WAYS_IN_PER_NODE = 2
    # Platurum (BR-721, track dry-partner): see price_climb
    PRICE_CLIMB_AFTER_FAILURES = 10
    PRICE_CLIMB_PER_FAILURE = 0.2
    MAX_PRICE_CLIMB = 5  # weaker than what a failure of the node pair or of the next node weighs, see PAIR_FAILURE_PENALTY_FACTOR
    # Platurum (BR-700, track big-rest): see refused_pieces_last
    PIECE_REFUSED_AFTER = 5  # refusals of our partner
    SPLITTING_GIVEN_UP_AFTER = 6  # refusals of pieces of about half the size

    def __init__(
            self,
            *,
            payment_hash: bytes,
            payment_secret: bytes,
            initial_trampoline_fee_level: int,
            invoice_features: int,
            r_tags,
            min_final_cltv_delta: int,  # delta for last node (typically from invoice)
            amount_to_pay: int,  # total payment amount final receiver will get
            invoice_pubkey: bytes,
            uses_trampoline: bool,  # whether sender uses trampoline or gossip
            routing_info: Optional['BlindedRoutingInfo'] = None,  # a blinded (BOLT12) payment: its paths
    ):
        assert payment_hash
        assert payment_secret or routing_info is not None
        self.payment_hash = payment_hash
        self.payment_secret = payment_secret
        self.routing_info = routing_info
        self.payment_key = payment_hash + (routing_info.id if routing_info is not None else payment_secret)
        Logger.__init__(self)

        self.invoice_features = LnFeatures(invoice_features)
        self.r_tags = r_tags
        self.min_final_cltv_delta = min_final_cltv_delta
        self.amount_to_pay = amount_to_pay
        self.invoice_pubkey = invoice_pubkey

        self.sent_htlcs_q = asyncio.Queue()  # type: asyncio.Queue[HtlcLog]
        self.start_time = time.time()

        self.uses_trampoline = uses_trampoline
        self.trampoline_fee_level = initial_trampoline_fee_level
        self.failed_trampoline_routes = []
        self.next_trampolines = dict() # node_id -> next_trampoline -> tuple
        self._sent_buckets = dict()  # psecret_bucket -> (amount_sent, amount_failed)
        self._failed_blinded_path_ids = set()  # type: set[int]  # indices into routing_info.paths
        # Platurum (BR-615, A4): how many htlcs failed inside a blinded part (each discarded its path)
        self.blinded_errors = 0

        self._amount_inflight = 0  # what we sent in htlcs (that receiver gets, without fees)
        self._nhtlcs_inflight = 0
        self.num_failed_htlcs = 0
        self.is_active = True  # is still trying to send new htlcs?
        # Platurum (BR-476/BR-442, track pay-honest-end): why part of the amount is not sent (one of _UNSENT_*), set when
        # a round leaves part of it unsent, None again once a round leaves nothing to send; our own refusal is not
        # replaced by a no-route within that streak
        self.unsent_cause = None  # type: Optional[str]
        self.waiting_for_parts = False  # the session waits for parts in flight with part of the amount unsent (D4)
        # Platurum (BR-483, track pay-ceiling D3): the routing fees of the htlcs added and not resolved yet (as if they
        # all arrived), in msat; kept without trampoline (with it, a resolved htlc does not tell its fee)
        self.fee_msat_inflight = 0
        # Platurum (BR-501, track pay-ceiling D1): (node, the node after its failed channel) ->
        # {the failed channel: the smallest part amount, in msat, it failed for}. For this payment only.
        self._failed_directions = {}  # type: Dict[Tuple[bytes, bytes], Dict[ShortChannelID, int]]
        # Platurum (BR-721, track dry-partner): how many htlcs of the payment a node on the way had no liquidity to pass on
        # (temporary channel failure). Without those of a payment we forward.
        self.num_failed_for_liquidity = 0
        # Platurum (BR-700, track big-rest): partner of ours -> the amounts, in msat, of the htlcs he had no liquidity to pass
        # on, and of those he passed on but a node further on had none for. For this payment only.
        self._refused_by_partner = defaultdict(list)  # type: Dict[bytes, List[int]]
        self._passed_by_partner = defaultdict(list)  # type: Dict[bytes, List[int]]
        self.num_rounds_with_refused_piece = 0  # see refused_pieces_last
        # Platurum (BR-699, track inbound-fee D5): (node, the channel an htlc arrived over, what we took for the node's
        # inbound fee there: base in msat, millionths) it refused as paid too little. For this payment only.
        self._refused_ways_in = set()  # type: Set[Tuple[bytes, ShortChannelID, int, int]]
        self.path_is_given = False  # the caller chose the path: nothing is searched, so nothing can be avoided
        # Platurum (BR-780, track pay-persist D1): the parts the recipient gave back by its own time (MPP_TIMEOUT) since
        # the last round of sending; the next round takes them all
        self.returned_parts = []  # type: List[HtlcLog]

    def diagnostic_name(self):
        pkey = sha256(self.payment_key)
        return f"{self.payment_hash[:4].hex()}-{pkey[:2].hex()}"

    @property
    def number_htlcs_inflight(self) -> int:
        return self._nhtlcs_inflight

    def penalty_weight(self) -> float:
        """Weight of the path finding costs other than fees, i.e. mostly the penalties for unknown liquidity.
        When cheap paths keep failing, prefer paths with fewer channels of unknown liquidity, even if they
        cost more: the weight grows by 1 every FAILED_HTLCS_PER_PENALTY_WEIGHT failed htlcs of the payment
        (each part of a multi-part payment counts). The fee budget still applies.
        """
        return min(1 + self.num_failed_htlcs / self.FAILED_HTLCS_PER_PENALTY_WEIGHT, self.MAX_PENALTY_WEIGHT)

    def count_failure_for_liquidity(self) -> None:
        """Platurum (BR-721, track dry-partner): a node on the way had no liquidity to pass an htlc of the payment on"""
        self.num_failed_for_liquidity += 1

    def price_climb(self) -> float:
        """Platurum (BR-721, track dry-partner): how much less the next search trusts the channels the cheaper they are, see
        lnrouter.PRICE_CLIMB_UP_TO_MILLIONTHS. A partner of ours with one low price for all its channels, most of them without
        liquidity, is the cheapest way to anywhere: its channels are tried one by one, each into another node, until the time
        is up. So from the 11th failure for liquidity on, the search after every other one looks for a dearer path, the more
        the more have failed. The searches in between go on as before: the liquidity may be in a cheap channel after all.
        (Failures are counted, not searches: with several parts of a payment in flight, whose failures may come in pairs, it can
        be that no search looks for a dearer path, or that every one does.)"""
        n = self.num_failed_for_liquidity - self.PRICE_CLIMB_AFTER_FAILURES
        if n <= 0 or n % 2 == 0:
            return 0
        return min(self.MAX_PRICE_CLIMB, self.PRICE_CLIMB_PER_FAILURE * n)

    def record_failure_at_or_after_partner(self, *, route: LNPaymentRoute, sender_idx: int, amount_msat: int) -> None:
        """Platurum (BR-700, track big-rest): the node at sender_idx had no liquidity to pass amount_msat on (a temporary
        channel failure): our partner himself, or a node after him, and then he did pass it on"""
        amounts = self._refused_by_partner if sender_idx == 0 else self._passed_by_partner
        amounts[route[0].end_node].append(amount_msat)

    def _is_piece_refused(self, partner: bytes, amount_msat: int) -> Tuple[bool, bool]:
        """Platurum (BR-700): (our partner refused PIECE_REFUSED_AFTER htlcs that were at most a third larger than amount_msat;
        and splitting is given up for it: he refused SPLITTING_GIVEN_UP_AFTER of 0.3 to 0.67 of amount_msat as well, and
        passed on none from 0.3 of it: his channels are empty, not too small). Neither while other nodes had no liquidity for
        this payment more often than he, all of them together: splitting is no cure for that, and takes time"""
        refused, passed = self._refused_by_partner.get(partner, ()), self._passed_by_partner.get(partner, ())
        if 2 * len(refused) < self.num_failed_for_liquidity:
            return False, False
        if sum(3 * a <= 4 * amount_msat for a in refused) < self.PIECE_REFUSED_AFTER:
            return False, False
        num_halves_refused = sum(30 * amount_msat <= 100 * a <= 67 * amount_msat for a in refused)
        return True, (num_halves_refused >= self.SPLITTING_GIVEN_UP_AFTER
                      and not any(10 * a >= 3 * amount_msat for a in passed))

    def refused_pieces_last(
            self, configs: List['SplitConfigRating'], *, sendable_msat: Mapping[bytes, int],
    ) -> List['SplitConfigRating']:
        """Platurum (BR-700, track big-rest): the split configurations of a round of an own payment, in the order to try them.
        sendable_msat: what each channel of ours the round may use (by channel id) can send now.

        A payment of nearly all we can send has a large part that fits one channel of ours only. If that partner's channels
        hold less than the part, he refuses it over one channel after another, until the recipient gives the other parts
        back. So when the configuration to be tried first has such a refused piece (_is_piece_refused, and no other channel
        of the round could send it), the ones without any go before those with one, in every other such round. In the rounds
        between, the order stays: a channel may hold the whole piece after all. With one channel of ours, every payment is
        such a piece, however small: the rule is for any payment in parts then, after those refusals.
        The pieces of a split piece may be refused in turn, and are split then, as far as the split goes (it aims at up to 4
        parts of what a round sends, now and then makes some more, and none below MIN_PART_SIZE_MSAT). A piece whose
        splitting is given up does not count as refused here: a configuration with one may be among those that go first.
        Configurations are only put in another order: none is added, changed or removed (whether our channels can carry one
        that goes first now is for the caller to see). Counts the round: to be called once per round (see
        _create_routes_returned_parts_first)."""
        def refused_piece(sc: 'SplitConfigRating', *, given_up: bool = False) -> Optional[Tuple[bytes, int]]:
            for (chan_id, partner), amounts_msat in sc.config.items():
                for amount_msat in amounts_msat:
                    if (self._is_piece_refused(partner, amount_msat) == (True, given_up)
                            and not any(msat >= amount_msat for cid, msat in sendable_msat.items() if cid != chan_id)):
                        return partner, amount_msat
            return None

        if not configs:
            return configs
        if piece := refused_piece(configs[0]):
            self.num_rounds_with_refused_piece += 1
            is_split = self.num_rounds_with_refused_piece % 2 == 1
            what = 'looking for a split of it first' if is_split else 'trying it once more in this round'
        elif piece := refused_piece(configs[0], given_up=True):
            is_split, what = False, 'its halves were refused too: no longer split for that'
        else:
            return configs
        partner, amount_msat = piece
        self.logger.info(f"{len(self._refused_by_partner[partner])} htlcs refused by our partner {partner.hex()}, "
                         f"a piece of {amount_msat} msat fits this channel only: {what}")
        return sorted(configs, key=lambda sc: refused_piece(sc) is not None) if is_split else configs

    def maybe_raise_trampoline_fee(self, htlc_log: HtlcLog):
        if htlc_log.trampoline_fee_level == self.trampoline_fee_level:
            self.trampoline_fee_level += 1
            self.failed_trampoline_routes = []
            self.logger.info(f'raising trampoline fee level {self.trampoline_fee_level}')
        else:
            self.logger.info(f'NOT raising trampoline fee level, already at {self.trampoline_fee_level}')

    def handle_failed_trampoline_htlc(self, *, node_id, htlc_log: HtlcLog, failure_msg: OnionRoutingFailure):
        # FIXME The trampoline nodes in the path are chosen randomly.
        #       Some of the errors might depend on how we have chosen them.
        #       Having more attempts is currently useful in part because of the randomness,
        #       instead we should give feedback to create_routes_for_payment.
        # Sometimes the trampoline node fails to send a payment and returns
        # TEMPORARY_CHANNEL_FAILURE, while it succeeds with a higher trampoline fee.
        if failure_msg.code in (
                OnionFailureCode.TRAMPOLINE_FEE_INSUFFICIENT,
                OnionFailureCode.TRAMPOLINE_EXPIRY_TOO_SOON,
                OnionFailureCode.TEMPORARY_CHANNEL_FAILURE):
            # TODO: parse the node policy here (not returned by eclair yet)
            # TODO: erring node is always the first trampoline even if second
            #  trampoline demands more fees, we can't influence this
            self.maybe_raise_trampoline_fee(htlc_log)
        elif failure_msg.code in (
                OnionFailureCode.UNKNOWN_NEXT_PEER,
                OnionFailureCode.TEMPORARY_NODE_FAILURE):
            trampoline_route = htlc_log.route
            r = []
            for hop in trampoline_route:
                r.append(hop.end_node.hex())
                if hop.end_node == node_id:
                    # we break at the node sending the error, so that
                    # _choose_next_trampoline can discard the last item
                    break
            self.logger.info(f'failed trampoline route: {r}')
            if r not in self.failed_trampoline_routes:
                self.failed_trampoline_routes.append(r)
            else:
                pass  # maybe the route was reused between different MPP parts
            if failure_msg.code == OnionFailureCode.UNKNOWN_NEXT_PEER:
                self.next_trampolines[node_id] = decode_next_trampolines(failure_msg.data)
                self.logger.info(f'received {self.next_trampolines[node_id]=}')
        else:
            raise PaymentFailure(failure_msg.code_name())

    async def wait_for_one_htlc_to_resolve(self) -> HtlcLog:
        self.logger.info(f"waiting... amount_inflight={self._amount_inflight}. nhtlcs_inflight={self._nhtlcs_inflight}")
        htlc_log = await self.sent_htlcs_q.get()
        self._count_resolved(htlc_log)
        return htlc_log

    def take_resolved_htlc_nowait(self) -> Optional[HtlcLog]:
        """Platurum (BR-461): an htlc of the session that has already resolved, without waiting; None if none has"""
        try:
            htlc_log = self.sent_htlcs_q.get_nowait()
        except asyncio.QueueEmpty:
            return None
        self._count_resolved(htlc_log)
        return htlc_log

    def _count_resolved(self, htlc_log: HtlcLog) -> None:
        self._amount_inflight -= htlc_log.amount_msat
        self._nhtlcs_inflight -= 1
        # (pay-ceiling D3) its fee is back in the budget: the same route and amount as when it was added (the logs of
        # htlc_failed / htlc_fulfilled); a log without a route was not made from a sent htlc
        if not self.uses_trampoline and htlc_log.route is not None:
            self.fee_msat_inflight -= _htlc_fee_msat(htlc_log.route, htlc_log.amount_msat, htlc_log.blinded_path)
        if not htlc_log.success:
            self.num_failed_htlcs += 1
        if self._amount_inflight < 0 or self._nhtlcs_inflight < 0:
            raise Exception(f"amount_inflight={self._amount_inflight}, nhtlcs_inflight={self._nhtlcs_inflight}. both should be >= 0 !")

    def add_new_htlc(self, sent_htlc_info: SentHtlcInfo):
        self._nhtlcs_inflight += 1
        self._amount_inflight += sent_htlc_info.amount_receiver_msat
        if not self.uses_trampoline:  # (pay-ceiling D3; without trampoline, amount_msat is amount_receiver_msat)
            self.fee_msat_inflight += _htlc_fee_msat(
                sent_htlc_info.route, sent_htlc_info.amount_receiver_msat, sent_htlc_info.blinded_path)
        if self._amount_inflight > self.amount_to_pay:  # safety belts
            raise Exception(f"amount_inflight={self._amount_inflight} > amount_to_pay={self.amount_to_pay}")
        shi = sent_htlc_info
        bkey = shi.payment_secret_bucket
        # if we sent MPP to a trampoline, add item to sent_buckets
        if self.uses_trampoline and shi.amount_msat != shi.bucket_msat:
            if bkey not in self._sent_buckets:
                self._sent_buckets[bkey] = (0, 0)
            amount_sent, amount_failed = self._sent_buckets[bkey]
            amount_sent += shi.amount_receiver_msat
            self._sent_buckets[bkey] = amount_sent, amount_failed

    def on_htlc_fail_get_fail_amt_to_propagate(self, sent_htlc_info: SentHtlcInfo) -> Optional[int]:
        shi = sent_htlc_info
        # check sent_buckets if we use trampoline
        bkey = shi.payment_secret_bucket
        if self.uses_trampoline and bkey in self._sent_buckets:
            amount_sent, amount_failed = self._sent_buckets[bkey]
            amount_failed += shi.amount_receiver_msat
            self._sent_buckets[bkey] = amount_sent, amount_failed
            if amount_sent != amount_failed:
                self.logger.info('bucket still active...')
                return None
            self.logger.info('bucket failed')
            return amount_sent
        # not using trampoline buckets
        return shi.amount_receiver_msat

    def get_outstanding_amount_to_send(self) -> int:
        return self.amount_to_pay - self._amount_inflight

    def get_blinded_paths_to_try(self, amount_msat: Optional[int] = None) -> Sequence[Tuple[int, BlindedPathInfo]]:
        """Returns the invoice's blinded paths usable for an htlc of amount_msat
        (all not-yet-failed, feature-compatible paths if amount_msat is None), best first, with their index.
        https://github.com/lightning/bolts/blob/34455ffe28b308dd7ac7552234d565890af8605b/12-offer-encoding.md?plain=1#L776-L788
        """
        assert self.routing_info is not None, self
        candidates = []
        for idx, path_info in enumerate(self.routing_info.paths):
            payinfo = path_info.payinfo
            if idx in self._failed_blinded_path_ids:
                continue
            if payinfo.requires_unknown_mandatory_features:
                continue
            if amount_msat is not None \
                    and not payinfo.htlc_minimum_msat <= amount_msat <= payinfo.htlc_maximum_msat:
                continue
            amt = amount_msat if amount_msat is not None else self.amount_to_pay
            fee_msat = fee_for_edge_msat(
                forwarded_amount_msat=amt,
                fee_base_msat=payinfo.fee_base_msat,
                fee_proportional_millionths=payinfo.fee_proportional_millionths)
            # fee/cltv weighting as in LNPathFinder._edge_cost, on cost ties we keep the
            # invoice order as the recipient lists the paths most-preferred first
            cost = fee_msat + payinfo.cltv_expiry_delta * amt * 15 / 1_000_000_000
            candidates.append((cost, idx, path_info))
        candidates.sort(key=lambda candidate: (candidate[0], candidate[1]))
        return [(idx, path_info) for _cost, idx, path_info in candidates]

    def record_failed_blinded_path(self, idx: int) -> None:
        """Stops get_blinded_paths_to_try from returning this path for the rest of the session."""
        assert self.routing_info is not None, self
        path_info = self.routing_info.paths[idx]
        self._failed_blinded_path_ids.add(idx)
        self.logger.info(f'discarding blinded path {idx} (IP={path_info.path.first_node_id.hex()})')

    def record_failed_direction(self, *, route: LNPaymentRoute, sender_idx: int, amount_msat: int) -> None:
        """Platurum (BR-501, track pay-ceiling D1): the node at sender_idx could not forward amount_msat (a temporary
        channel failure) over its channel route[sender_idx + 1], toward the node after that channel's far end. Nothing
        is recorded when the failed channel ends at the destination."""
        if sender_idx + 2 >= len(route):
            return
        node, after = route[sender_idx].end_node, route[sender_idx + 2].end_node
        scid = route[sender_idx + 1].short_channel_id
        failures = self._failed_directions.setdefault((node, after), {})
        failures[scid] = min(failures.get(scid, amount_msat), amount_msat)

    def dry_directions(self) -> DryDirections:
        """Platurum (BR-501, track pay-ceiling D1): {node: {the node after: the smallest part amount, in msat, from which
        that direction counts as dry}}, for the directions in which DRY_DIRECTION_MIN_CHANNELS different channels of the
        node failed: from the amount the last of those needed failed for. A new dict, for path finding in a thread."""
        k = self.DRY_DIRECTION_MIN_CHANNELS
        dry = {}
        for (node, after), failures in self._failed_directions.items():
            if len(failures) >= k:
                dry.setdefault(node, {})[after] = sorted(failures.values())[k - 1]
        return dry

    def record_refused_way_in(self, *, route: LNPaymentRoute, sender_idx: int) -> None:
        """Platurum (BR-699, track inbound-fee D5): the node at sender_idx refused the fee for an htlc that arrived over
        route[sender_idx], although we paid at least its announced price for the channel out."""
        edge = route[sender_idx]
        self._refused_ways_in.add(
            (edge.end_node, edge.short_channel_id, edge.inbound_fee_base_msat, edge.inbound_fee_proportional_millionths))
        self.logger.info(f"avoiding {_scid_for_log(edge)} as the way into {edge.end_node.hex()} in this payment, "
                         f"as long as its inbound fee is {edge.inbound_fee_base_msat}+{edge.inbound_fee_proportional_millionths}ppm")

    def refused_ways_in(self, channel_db: 'ChannelDB') -> RefusedWaysIn:
        """Platurum (BR-699, track inbound-fee D5): what path finding leaves out now. A refusal counts as long as the price
        it was about is what the graph says: with a new record of the node the way is open again."""
        channels = set()
        for node, scid, *refused_price in self._refused_ways_in:
            policy = channel_db.get_policy_for_node(scid, node)
            price = [policy.inbound_fee_base_msat, policy.inbound_fee_proportional_millionths] if policy else [0, 0]
            if price == refused_price:
                channels.add((scid, node))
        ways_per_node = Counter(node for _scid, node in channels)
        return RefusedWaysIn(
            channels=frozenset(channels),
            nodes=frozenset(node for node, n in ways_per_node.items() if n >= self.REFUSED_WAYS_IN_PER_NODE))

    def can_be_deleted(self) -> bool:
        """Returns True iff finished sending htlcs AND all pending htlcs have resolved."""
        if self.is_active:
            return False
        # note: no one is consuming from sent_htlcs_q anymore
        nhtlcs_resolved = self.sent_htlcs_q.qsize()
        assert nhtlcs_resolved <= self._nhtlcs_inflight
        return nhtlcs_resolved == self._nhtlcs_inflight


class _IncomingChannelAllowance:
    """One allowance: free, or taken by an acceptance in progress. `created`: when the user gave it (wall time, so that
    a device asleep meanwhile does not stretch its age; Platurum BR-141)."""
    __slots__ = ('taken', 'created')

    def __init__(self):
        self.taken = False
        self.created = time.time()


class IncomingChannelAllowances:
    """Platurum (BR-52, BR-78): the nodes the user allowed to open ONE channel to this wallet, while the wallet's own
    channels are recoverable (the core refuses every other incoming channel then: Peer.on_open_channel). The only
    writer is the Connect button (QEChannelOpener.connectPeer: each press allows one more channel; no way to take it
    back but closing the wallet). Kept in memory for the wallet's session only. set() is called from the GUI thread,
    take() and finish() from the asyncio thread: one lock.

    An allowance is taken when an open_channel passes the rule (so two at once from one node cannot both pass), spent
    when that channel is stored (finish(accepted=True)), and free again when that acceptance fails
    (finish(accepted=False)). An entry replaced meanwhile (set() again: allowed anew or revoked) is not touched by the
    finish() of the old one.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._allowed = {}  # type: Dict[bytes, _IncomingChannelAllowance]

    def set(self, node_id: bytes, allowed: bool) -> None:
        assert isinstance(node_id, bytes), type(node_id)
        with self._lock:
            if allowed:
                self._allowed[node_id] = _IncomingChannelAllowance()
            else:
                self._allowed.pop(node_id, None)

    def take(self, node_id: bytes) -> Optional[_IncomingChannelAllowance]:
        with self._lock:
            entry = self._allowed.get(node_id)
            if entry is None or entry.taken:
                return None
            entry.taken = True
            return entry

    def finish(self, node_id: bytes, entry: _IncomingChannelAllowance, *, accepted: bool) -> None:
        with self._lock:
            if self._allowed.get(node_id) is not entry:
                return
            if accepted:
                del self._allowed[node_id]
            else:
                entry.taken = False

    def is_allowed(self, node_id: bytes) -> bool:
        """a free allowance for this node exists"""
        with self._lock:
            entry = self._allowed.get(node_id)
            return entry is not None and not entry.taken

    # Platurum (BR-141, track away-peers plan v3 D7'): for this long after Connect, the allowed node's connection is
    # kept while the app is away, and redialled while it is not
    KEEPS_PEERS_S = 600

    def fresh(self, now: Optional[float] = None) -> Set[bytes]:
        """the nodes whose allowance is not spent (free, or taken by an open in negotiation) and younger than
        KEEPS_PEERS_S"""
        if now is None:
            now = time.time()
        with self._lock:
            return {node_id for node_id, entry in self._allowed.items()
                    if now - entry.created < self.KEEPS_PEERS_S}


# Platurum (BR-156): what the "Lightning" and "Can send" figures are made of, for the explanation windows of the mobile
# GUI. Read-only snapshots built NEXT TO get_balance() / num_sats_can_send(), which stay as they are: the same loop and the
# same arithmetic, plus a label per channel (why it is in or out, what holds it). All amounts as the core keeps them (msat;
# the totals as the Decimal the core functions return). Labels are words: a wrong label can never change an amount.

@dataclasses.dataclass(frozen=True)
class ExplainChannelRow:
    channel_id: bytes
    node_id: bytes
    state: 'ChannelState'
    local_msat: int                  # balance(LOCAL): the user's side
    gives_msat: Optional[int] = 0    # available_to_spend(LOCAL) (+ the delta of num_sats_can_send(deltas)), by the last state;
                                     # None: a channel out of the calculation whose amount could not be computed
    counted: bool = False            # in get_channels_for_sending() (and, with trampoline, in the group taken)
    sending: bool = False            # in get_channels_for_sending()
    frozen: bool = False             # is_frozen_for_sending() (what get_balance(frozen=True) counts)
    group: Any = None                # the grouping key of num_sats_can_send (0, or the node id with trampoline)
    reason: str = 'other'            # design-v2 table 5.2 (see LNWallet._explain_reason)
    closing_note: bool = False       # counted although its peer is force-closing it (OPEN + unconfirmed closing tx)
    frozen_mark: str = ''            # 'frozen' (by the user) / 'tramp' (trampoline mode, peer not trampoline) / ''
    hold: str = ''                   # design-v2 5.3 for a sending row: slots / below / peer / short / bal
    committed_msat: int = 0          # balance(LOCAL) in the next commitment where free_msat is the smaller (ours/peer's)
    free_msat: int = 0               # balance_minus_outgoing_htlcs(LOCAL) there: what available_to_spend starts from
    reserve_sat: int = 0             # config[REMOTE].reserve_sat: the reserve the peer requires from us
    limit_msat: int = 0              # remaining_max_inflight(REMOTE, strict=True): the peer's limit per payment
    initiator: bool = True


@dataclasses.dataclass(frozen=True)
class CanSendBreakdown:
    rows: Tuple[ExplainChannelRow, ...]
    uses_trampoline: bool
    taken_group: Any                 # the group num_sats_can_send takes (None without sending channels)
    sum_msat: int                    # what the group taken can send
    fee_reserve_sat: int             # estimate_fee_reserve_for_total_amount(sum)
    total: Decimal                   # == num_sats_can_send(deltas)
    total_if_online: Decimal         # the same over the counted channels and those out only for the connection
    online_only: frozenset           # the ids of the channels out only for the connection (in total_if_online)
    backups: int                     # channel backups (not REDEEMED)


@dataclasses.dataclass(frozen=True)
class LightningBreakdown:
    rows: Tuple[ExplainChannelRow, ...]       # the channels in get_balance(): not is_closed()
    out_rows: Tuple[ExplainChannelRow, ...]   # closing (CLOSING and later) and CLOSED, not REDEEMED
    total: Decimal                            # == get_balance()
    frozen_total: Decimal                     # == get_balance(frozen=True)
    backups: int


# Platurum (BR-163): "Can receive" channel by channel (next to num_sats_can_receive(), which stays as it is), and the
# card of a channel's own window ("Can send" / "Can receive" of that channel): what available_to_spend is made of.

@dataclasses.dataclass(frozen=True)
class ExplainRecvRow:
    channel_id: bytes
    node_id: bytes
    state: 'ChannelState'
    gives_msat: Optional[int] = 0    # available_to_spend(REMOTE) (+ the delta of num_sats_can_receive(deltas)), by the
                                     # last state; None: a channel the figure does not use whose amount failed
    local_msat: Optional[int] = 0    # balance(LOCAL) (the closing rows' words); None on an error
    remote_msat: Optional[int] = 0   # balance(REMOTE): the node's side; None on an error
    counted: bool = False            # a candidate of get_channels_for_receiving(): open, active, not frozen for receiving
    selected: bool = False           # in get_channels_for_receiving() (what num_sats_can_receive takes the max over)
    largest: bool = False            # the first selected channel whose amount is the max (the figure)
    reason: str = 'other'            # design-v2 table 5.2, receive column (see LNWallet._explain_recv_reason)
    closing_note: bool = False       # counted although its peer is force-closing it (OPEN + unconfirmed closing tx)
    hold: str = ''                   # design-v2 5.3 mirrored for receiving: slots / below / peer / short / bal
    committed_msat: int = 0          # balance(REMOTE) in the next commitment where free_msat is the smaller
    free_msat: int = 0               # balance_minus_outgoing_htlcs(REMOTE) there
    reserve_sat: int = 0             # config[LOCAL].reserve_sat: the reserve we require from the node
    limit_msat: int = 0              # remaining_max_inflight(LOCAL, strict=True): the limit per payment (both sides)
    initiator: bool = False          # the sender (the node) opened the channel


@dataclasses.dataclass(frozen=True)
class CanReceiveBreakdown:
    rows: Tuple[ExplainRecvRow, ...]
    total: Decimal                   # == num_sats_can_receive(deltas)
    largest: Optional[bytes]         # the channel id of the figure (None without a selected channel)
    backups: int
    parts_sat: int = 0               # BR-290: M, «in parts up to ≈ M» (can_receive_in_parts of the same read)


def can_receive_in_parts(one_payment_sat: int, part_sats: Sequence[int]) -> int:
    """Platurum (BR-290, plan receive-parts v1 D1; the owner's rule of 08.12 ~11:25/11:40, the share 78/100 his word of
    09.12 ~18:55, plan max-078 v1 D1): M, the most a request may ask over Lightning when the payer's wallet splits the
    payment — max(X, 78/100 of the sum of what the channels of LNWallet._receive_parts_channels() take), whole sat,
    rounded down. `one_payment_sat`: X («Can receive», the largest channel, whole sat); `part_sats`: what each of those
    channels takes, whole sat (each >= MIN_PART_SIZE_MSAT // 1000). One channel: M = X exactly (the owner: one channel —
    all of it) — the sum is X, or 0 when that channel takes less than MIN_PART_SIZE_MSAT, and the max() gives X either
    way; with several, the max() keeps X when 78/100 of the sum is below it."""
    return max(int(one_payment_sat), 78 * sum(int(r) for r in part_sats) // 100)


@dataclasses.dataclass(frozen=True)
class ExplainCard:
    """The card of a channel's "Can send" / "Can receive" window, in msat: the side, minus what is in flight, minus the
    reserve, minus the channel fees = by balance; the limit per payment; what can go = the smaller of the two (== gives).
    by_balance / fees None: no arithmetic is shown (holds slots / below / short, or the check of a torn read failed)."""
    gives_msat: int                  # available_to_spend of the side: the breakdown row's own value (read once)
    hold: str
    committed_msat: int              # L: the side
    in_flight_msat: int              # P
    reserve_msat: int                # R
    limit_msat: int                  # N
    by_balance_msat: Optional[int]   # B
    fees_msat: Optional[int]         # F = L - P - R - B (the difference)
    initiator: bool                  # the sender of this side opened the channel


@dataclasses.dataclass(frozen=True)
class ExplainCards:
    send: Optional[ExplainCard]
    recv: Optional[ExplainCard]


class ChannelBackupPackageIncomplete(Exception):
    """Platurum (BR-259): the record of a live channel could not be built; no package is made this time"""
    def __init__(self, channel_id: bytes):
        Exception.__init__(self, f'the backup record of channel {channel_id.hex()} could not be made')
        self.channel_id = channel_id


@dataclasses.dataclass(frozen=True)
class ChannelBackupPlaceReading:
    """Platurum (BR-259): what read_channel_backup_place found. kind: 'empty' | 'unreadable' (this wallet's key does
    not open it: not a backup, the legacy format, another wallet, a changed or cut byte) | 'newer_package' (authentic,
    but a package version or a tail this version cannot parse) | 'records'"""
    kind: str
    ids: FrozenSet[bytes] = frozenset()
    hash: Optional[bytes] = None      # channel_backup_package_hash: the records and the tombstones (restore-lightning Р4)
    seq: int = 0
    node: Optional[bytes] = None
    unreadable_records: int = 0
    records: Tuple[bytes, ...] = ()
    gone: FrozenSet[bytes] = frozenset()
    # BR-267 (track state-write, plan v2 D11): the state records of field 4 as the judge compares them, and a field
    # this version cannot read (the judge: 'diverged', §11 М8); `hash` includes the state records (plan v2 D3)
    states: Mapping[bytes, 'ChannelStateSummary'] = dataclasses.field(default_factory=dict)
    states_unknown: bool = False
    # BR-299 (track state-carry, plan v2 D1): field 4's record bytes per channel (the judge's byte comparison, D5.3), and
    # field 5 — the carried records per channel ({cid: tuple of bytes}; an id without a record: ()), the carried ids, a
    # field this version cannot read (the judge: 'diverged') and the writer's LOCK_AWARE flag (parsed, not acted on)
    state_bytes: Mapping[bytes, bytes] = dataclasses.field(default_factory=dict)
    carried: Mapping[bytes, Tuple[bytes, ...]] = dataclasses.field(default_factory=dict)
    carried_ids: FrozenSet[bytes] = frozenset()
    carried_unknown: bool = False
    carried_lock_aware: bool = False


class ChannelBehind(util.UserFacingException):
    """Platurum (BR-328, track state-behind, plan v2 D4): a backup place read with this wallet's key holds a newer state of
    the channel, so our latest commitment is known to be revoked: publishing it would give the node the whole channel.
    An English message for a command (no catalogue string); the window never offers the action."""
    def __init__(self, channel_id: bytes):
        util.UserFacingException.__init__(
            self, f'Refusing to force-close channel {channel_id.hex()}: a backup of this wallet holds a newer state of it, '
                  f'so the latest state this wallet has is revoked and publishing it would lose the funds. '
                  f'Ask the node to close the channel (request_force_close).')
        self.channel_id = channel_id


class ChannelBackupPeerUnreachable(Exception):
    """Platurum (BR-259, track restore-lightning, plan v2 Р6): a close request from a channel backup did not reach the
    other node (none of its addresses answered, or none is known). BR-270 (state-restore, plan v4 D3, S7): `handshake`
    — a Noise handshake with the node finished during the request (on any address of either pass), then `init` failed:
    the node is online, and the core counts it as reached"""
    def __init__(self, node_id: Optional[bytes], *, handshake: bool = False):
        Exception.__init__(self, f'the node {node_id.hex() if node_id else "?"} could not be reached')
        self.node_id = node_id
        self.handshake = bool(handshake)


class ChannelBackupImportStopped(Exception):
    """Platurum (BR-259, track restore-lightning, plan v2 §3): the wallet stopped (or the daemon no longer holds it)
    before a record was written; the records written before stay, each with its number"""


@dataclasses.dataclass(frozen=True)
class ChannelBackupSourcePackage:
    """one package (or one legacy record) a source holds, opened by this wallet"""
    records: Tuple[bytes, ...]
    seq: int = 0
    node: Optional[bytes] = None
    gone: FrozenSet[bytes] = frozenset()
    legacy: bool = False
    extra: Mapping[int, bytes] = dataclasses.field(default_factory=dict)  # tail types this version does not know
    # BR-270 (track state-restore, plan v4 D14): field 4 as the parser handed it — the records, whether the field is there
    # (a gap needs «no field» told from «empty field»), flag bit 0 («Share»), a field this version cannot read
    states: Tuple[bytes, ...] = ()
    states_field: bool = False
    states_omitted: bool = False
    states_unknown: bool = False
    # BR-299 (track state-carry, plan v2 D1, D7): field 5 as the parser handed it — the carried ids and records, whether
    # the field is there, its LOCK_AWARE flag (parsed, not acted on), a field this version cannot read (then all empty)
    carried_ids: FrozenSet[bytes] = frozenset()
    carried: Tuple[bytes, ...] = ()
    carried_field: bool = False
    carried_lock_aware: bool = False
    carried_unknown: bool = False


def _cb_provenance(pkg: 'ChannelBackupSourcePackage') -> Dict[str, int]:
    """BR-270 (plan v4 D1, rule 6 / S2): {node hex: seq} of a package that can be ordered — a node and a number; a
    legacy string or a package without the tail fields gives no order at all"""
    if pkg.node and int(pkg.seq or 0) > 0:
        return {bytes(pkg.node).hex(): int(pkg.seq)}
    return {}


def _ss_carried_records(pkg) -> Tuple[bytes, ...]:
    """BR-299 (track state-carry, plan v2 D7): the carried records (field 5) a package hands to the merge — none from a
    field this version cannot read, none from a «Share» package; each enters with an EMPTY provenance (rule 4 never orders
    it by the number of the package that carries it), and an id without a record is no gap evidence (rule 6)"""
    if getattr(pkg, 'states_omitted', False) or getattr(pkg, 'carried_unknown', False):
        return ()
    out = []
    for raw in getattr(pkg, 'carried', ()) or ():
        try:
            ChannelStateRecord.from_bytes(raw)
        except ChannelStateRecordUnknown:
            continue
        out.append(bytes(raw))
    return tuple(out)


def saved_state_top(entries: Iterable[Tuple[bytes, Mapping[str, int]]]) -> List[dict]:
    """BR-270 (plan v4 D1 rules 1-2): the distinct state records of ONE channel at its largest ctn, each
    {'r': hex, 'seen': {node hex: max seq}} — the provenance of equal bytes merged; a record this version cannot read is
    left out. Sorted by the bytes, so equal inputs give equal outputs."""
    by_bytes = {}  # type: Dict[bytes, Tuple[ChannelStateRecord, Dict[str, int]]]
    for raw, seen in entries:
        raw = bytes(raw)
        try:
            rec = ChannelStateRecord.from_bytes(raw)
        except ChannelStateRecordUnknown:
            continue
        _rec, merged = by_bytes.setdefault(raw, (rec, {}))
        for node, seq in dict(seen or {}).items():
            merged[str(node)] = max(int(seq), merged.get(str(node), 0))
    if not by_bytes:
        return []
    top = max(rec.ctn for rec, _s in by_bytes.values())
    return [{'r': raw.hex(), 'seen': dict(sorted(seen.items()))}
            for raw, (rec, seen) in sorted(by_bytes.items()) if rec.ctn == top]


@dataclasses.dataclass(frozen=True)
class SavedStateVerdict:
    """BR-270 (plan v4 D1 rule 7): 'clean' | 'stale' | 'final' | 'gap' | 'conflict' | 'none'. `record`: the winner (a clean
    identity: its earliest saved_at; stale / final: the smallest revocation index); `ctn`: the largest ctn seen"""
    verdict: str
    record: Optional[ChannelStateRecord] = None
    seen: Mapping[str, int] = dataclasses.field(default_factory=dict)
    ctn: Optional[int] = None


def saved_state_verdict(records: Sequence[Mapping], nostate: Mapping[str, int]) -> SavedStateVerdict:
    """BR-270 (plan v4 D1, the merge rule; design §3.1.1 corrected by probe §B.2/§C.15 and the plan checks): the verdict
    of one channel from its candidates at the largest ctn M (saved_state_top) and its gap evidence `nostate`.
    Identity = (ctn, kind, digest of the commitment — clean only); never saved_at, never the secrets."""
    parsed = []
    for e in records:
        try:
            parsed.append((ChannelStateRecord.from_bytes(bytes.fromhex(e['r'])), dict(e.get('seen') or {})))
        except Exception:
            continue
    if not parsed:
        return SavedStateVerdict('none')
    m = max(rec.ctn for rec, _s in parsed)
    groups = {}  # (kind, digest or None) -> [(record, seen)]
    for rec, seen in parsed:
        if rec.ctn == m:
            key = (rec.kind, rec.commitment_digest() if rec.kind == STATE_CLEAN else None)
            groups.setdefault(key, []).append((rec, seen))
    if sum(1 for kind, _d in groups if kind == STATE_CLEAN) > 1:
        return SavedStateVerdict('conflict', ctn=m)   # rule 3: two clean commitments at one ctn — two devices (О8)
    reps = {}
    for key, members in groups.items():
        seen = {}
        for _rec, s in members:
            for node, seq in s.items():
                seen[node] = max(int(seq), seen.get(node, 0))
        if key[0] == STATE_CLEAN:
            rep = min((rec for rec, _s in members), key=lambda r: (r.saved_at, r.to_bytes()))
        else:  # rule 5: the smallest index carries the most secrets (the index counts down from START_INDEX)
            by_index = {}
            for rec, _s in members:
                prev = by_index.get(rec.revocation_index)
                if prev is not None and prev.revocation_buckets != rec.revocation_buckets:
                    return SavedStateVerdict('conflict', ctn=m)
                by_index.setdefault(rec.revocation_index, rec)
            rep = by_index[min(by_index)]
        reps[key] = (rep, seen)
    if len(reps) == 1:
        winner_key = next(iter(reps))
    else:  # rule 4: the kinds differ — ordered only by the seq of a node common to all, never another node's (M13)
        common = set.intersection(*(set(seen) for _rep, seen in reps.values()))
        if not common:
            return SavedStateVerdict('conflict', ctn=m)
        winner_key = None
        for node in sorted(common):
            ranked = sorted(reps, key=lambda k: reps[k][1][node], reverse=True)
            if reps[ranked[0]][1][node] == reps[ranked[1]][1][node]:
                return SavedStateVerdict('conflict', ctn=m)
            if winner_key is None:
                winner_key = ranked[0]
            elif winner_key != ranked[0]:
                return SavedStateVerdict('conflict', ctn=m)
    rep, seen = reps[winner_key]
    for node, seq in dict(nostate or {}).items():  # rule 6: a newer package of that node without a readable field 4
        if node not in seen or int(seq) > seen[node]:
            return SavedStateVerdict('gap', rep, seen, m)
    # rule 4′ (track carry-harden plan v1 D5, BR-339; after rule 6 — the coordinator's decision of 01.12): a CLEAN winner of
    # rule 4 needs every record of every losing group ordered against it by ITS OWN provenance — a group's union lets a
    # record with an empty one (a carried record, a package with no order) or of another node only hide behind its
    # neighbour's number
    if len(reps) > 1 and winner_key[0] == STATE_CLEAN:
        for key, members in groups.items():
            if key != winner_key and any(not common <= set(s) for _rec, s in members):
                return SavedStateVerdict('conflict', ctn=m)
    return SavedStateVerdict(rep.kind, rep, seen, m)


@dataclasses.dataclass(frozen=True)
class SavedStateReading:
    """BR-270 (plan v4 D8): one file the re-read provider read — `key`: its uri; `ok`: it was read; `source`: what
    read_channel_backup_source made of it; `is_place`: a place of this wallet (never a restore source for О15)"""
    key: str
    ok: bool
    source: Optional['ChannelBackupSource'] = None
    is_place: bool = False


@dataclasses.dataclass(frozen=True)
class SavedStateOutcome:
    """BR-270 (plan v4 D3): what close_channel_from_saved_state did. `published`: the server accepted our commitment;
    `state`: published.state after the run ('signed' | 'sent' | 'not_accepted' | 'withdrawn') or None; `refusal`: the
    reason code when nothing was broadcast; `attempted` (fix round 2, review A G1): the run made its fresh attempt to
    the node (a refusal before it, e.g. the first re-read's `no_source`, made no connection); `delivered` (BR-296, plan v2
    D5′): the run's own close request reached the node (request_force_close returned) — a handshake-only reach is not"""
    published: bool = False
    txid: Optional[str] = None
    refusal: Optional[str] = None
    state: Optional[str] = None
    attempted: bool = False
    delivered: bool = False


@dataclasses.dataclass(frozen=True)
class SavedStateCheck:
    """BR-270 (plan v4 D3): the local guards only (no network, no re-read), for display. Amounts in sat (int).
    BR-296 (plan v2 D10): `auto` — the stored note of the last deadline/retry run; `feerate` — sat/kvB of the built
    commitment (funding value less its outputs, over its vsize), None when it was not built"""
    refusal: Optional[str]
    verdict: str = 'none'
    ctn: Optional[int] = None
    saved_at: Optional[int] = None
    digest: Optional[str] = None
    to_local_sat: Optional[int] = None
    remote_delay: Optional[int] = None
    choice: Optional[Mapping] = None
    published: Optional[Mapping] = None
    auto: Optional[Mapping] = None
    feerate: Optional[int] = None


class _SavedStateRefused(Exception):
    def __init__(self, refusal: str):
        Exception.__init__(self, refusal)
        self.refusal = refusal


# Platurum (BR-270, plan v4 D6): the loaded wallets that count the reaches of a node (LNPeerManager tells each, any manager)
_saved_state_wallets = weakref.WeakSet()  # type: weakref.WeakSet


def _plain(x):
    """a plain dict / list copy of a stored value (the db's StoredDict / StoredList journal only whole assignments)"""
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    return x


@dataclasses.dataclass(frozen=True)
class ChannelBackupSource:
    """Platurum (BR-259, track restore-lightning, plan v2 Р2): what a source the person chose (a file, a pasted string,
    a QR code) holds. kind: 'records' (at least one package of this wallet; 'legacy' when they are all legacy strings) |
    'locked' | 'nokeys' | 'newer' | 'foreign' | 'notbackup'. The vocabulary leaves room for a later 'state' kind."""
    kind: str
    packages: Tuple[ChannelBackupSourcePackage, ...] = ()
    message: str = ''  # 'nokeys': the wallet's own refusal text
    # BR-270 (state-restore, fix round 1, review A F2): next to the packages that opened, a token of this wallet's key
    # this version cannot read ('newer') — it may hold a newer state of a channel, so the re-read counts the file unread
    newer: bool = False


_BASE64_CHARS = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=')


def _is_base64_word(word: str) -> bool:
    return bool(word) and all(c in _BASE64_CHARS for c in word)


class LNWallet(Logger):
    # Platurum (BR-135): keeps the store of the check in the background up to date, if enabled (channel_watch.py)
    channel_watch_filler = None  # type: Optional[channel_watch.StoreFiller]

    lnwatcher: Optional['LNWatcher']
    MPP_EXPIRY = 120
    TIMEOUT_SHUTDOWN_FAIL_PENDING_HTLCS = 3  # seconds
    PAYMENT_TIMEOUT = 120
    # Platurum (BR-502, track pay-ceiling D2): an own payment with parts still in flight (the recipient may be holding
    # them for the rest) is not given up after PAYMENT_TIMEOUT, but only after this, counted from its start
    PAYMENT_TIMEOUT_PARTS_IN_FLIGHT = 300
    # Platurum (BR-780, track pay-persist D1): after the recipient gave a part back by its own time (MPP_TIMEOUT), an own
    # payment waits this long for the other parts before it sends anything. A recipient gives back either each part by its
    # own time (LND) or the whole set at once (Core Lightning, Electrum), and the first part back does not tell which
    PARTS_BACK_WAIT = 10  # seconds
    MPP_SPLIT_PART_FRACTION = 0.2
    MPP_SPLIT_PART_MINAMT_MSAT = 5_000_000

    def __init__(self, wallet: 'Abstract_Wallet', xprv, *, features: LnFeatures = None):
        self.wallet = wallet
        self.config = wallet.config
        self.db = wallet.db
        self._path_finder_with_our_hints = None  # type: Optional[weakref.ref[LNPathFinder]]  # see _path_finder()
        # What we learned from the results of our htlcs, and saved: the wallets that are loaded share the path
        # finder, so each keeps what it learned itself, to save that only. Loaded from the db when first used.
        self._our_liquidity_hints = None  # type: Optional[LiquidityHintMgr]
        self.instantiation_timestamp = int(time.time())
        self.node_keypair = generate_keypair(BIP32Node.from_xkey(xprv), LnKeyFamily.NODE_KEY)
        self.backup_key = generate_keypair(BIP32Node.from_xkey(xprv), LnKeyFamily.BACKUP_CIPHER).privkey
        self.static_payment_key = generate_keypair(BIP32Node.from_xkey(xprv), LnKeyFamily.PAYMENT_BASE)
        self.payment_secret_key = generate_keypair(BIP32Node.from_xkey(xprv), LnKeyFamily.PAYMENT_SECRET_KEY).privkey
        self.bolt12_secret_key = generate_keypair(BIP32Node.from_xkey(xprv), LnKeyFamily.BOLT12_SECRET_KEY).privkey
        self.funding_root_keypair = generate_keypair(BIP32Node.from_xkey(xprv), LnKeyFamily.FUNDING_ROOT_KEY)
        Logger.__init__(self)
        if features is None:
            features = LNWALLET_FEATURES
            if self.config.OPEN_ZEROCONF_CHANNELS:
                features |= LnFeatures.OPTION_ZEROCONF_OPT
            if self.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS and self.config.LIGHTNING_USE_GOSSIP:
                features |= LnFeatures.GOSSIP_QUERIES_OPT  # signal we have gossip to fetch
        self.lock = threading.RLock()
        # Platurum (BR-52): who may open a channel to us while our channels are recoverable (not persisted)
        self.incoming_channel_allowances = IncomingChannelAllowances()
        self.lnpeermgr = LNPeerManager(self.node_keypair, features=features, config=self.config, lnwallet_or_lngossip=self)
        self.taskgroup = OldTaskGroup()
        self.lnwatcher = LNWatcher(self)
        self.lnrater: LNRater = None
        # "RHASH:direction" -> amount_msat, status, min_final_cltv_delta, expiry_delay, creation_ts, invoice_features
        self.payment_info = self.db.get_dict('lightning_payments')  # type: dict[str, Tuple[Optional[int], int, int, int, int, int]]
        self._preimages = self.db.get_dict('lightning_preimages')   # RHASH -> (preimage, is_public)
        self._bolt11_cache = {}
        # note: this sweep_address is only used as fallback; as it might result in address-reuse
        self.logs = defaultdict(list)  # type: Dict[str, List[HtlcLog]]  # key is RHASH  # (not persisted)
        # used in tests
        self.enable_htlc_settle = True
        self.enable_htlc_forwarding = True

        # note: accessing channels (besides simple lookup) needs self.lock!
        self._channels = {}  # type: Dict[bytes, Channel]
        channels = self.db.get_dict("channels")
        for channel_id, c in random_shuffled_copy(channels.items()):
            self._channels[bfh(channel_id)] = chan = Channel(c, lnworker=self)
            self.wallet.set_reserved_addresses_for_chan(chan, reserved=True)

        self._channel_backups = {}  # type: Dict[bytes, ChannelBackup]
        # order is important: imported should overwrite onchain
        for name in ["onchain_channel_backups", "imported_channel_backups"]:
            channel_backups = self.db.get_dict(name)
            for channel_id, storage in channel_backups.items():
                if isinstance(storage, str):
                    storage = ImportedChannelBackupStorage.from_bytes(bytes.fromhex(storage))
                assert isinstance(storage, (OnchainChannelBackupStorage, ImportedChannelBackupStorage))
                self._channel_backups[bfh(channel_id)] = cb = ChannelBackup(storage, lnworker=self)
                self.wallet.set_reserved_addresses_for_chan(cb, reserved=True)

        self._paysessions = dict()                      # type: Dict[bytes, PaySession]
        # Platurum (BR-141): our channel opens in progress, from their add_peer to their end (opener thread, loop)
        self._opens = 0
        self._opens_lock = threading.Lock()
        # Platurum (BR-141, review round 1 A1): the payment hashes pay_invoice is paying now, from before its wait for the
        # chain tip to its end (its pay session comes only after that wait). Not inflight_payments: a mark there can
        # outlive every payment (a hash marked at load whose status is PR_PAID already, or of a forwarded HTLC).
        self._paying = set()  # type: Set[bytes]
        # Platurum (BR-394, plan hint-fail-394 D4; BR-442, track pay-honest-end D2): the reason a payment of ours ended
        # with, chosen when its session ended, kept while parts of it are still in flight until _set_sent_payment_failed
        # tells it, once the last part failed (or dropped when one is fulfilled after all)
        self._payment_failure_reasons = {}  # type: Dict[bytes, str]
        # Platurum (BR-615, A4): the BOLT12 payments whose session ended with BlindedPathsExhausted (pay_bolt12_offer takes
        # them)
        self._bolt12_exhausted = set()  # type: Set[bytes]
        # (pay-honest-end D4, check E12) the payment hashes whose session waits for parts in flight with part of the
        # amount unsent: read by the GUI from its own thread
        self._waiting_for_parts = set()  # type: Set[bytes]
        self.sent_htlcs_info = dict()                   # type: Dict[SentHtlcKey, SentHtlcInfo]
        self.received_mpp_htlcs = self.db.get_dict('received_mpp_htlcs')   # type: Dict[str, ReceivedMPPStatus]  # payment_key -> ReceivedMPPStatus
        self._channel_sending_capacity_lock = asyncio.Lock()
        self._ss_init()  # Platurum (BR-270): close it yourself from the saved state

        # detect inflight payments
        self.inflight_payments = set()  # type: set[str]  # (not persisted) keys of invoices that are in PR_INFLIGHT state
        for payment_hash in self.get_payments_with_unresolved_sent_htlcs():
            self.set_invoice_status(payment_hash.hex(), PR_INFLIGHT)

        # payment forwarding
        self.active_forwardings = self.db.get_dict('active_forwardings')    # type: Dict[str, List[str]]        # Dict: payment_key -> list of htlc_keys
        self.forwarding_failures = self.db.get_dict('forwarding_failures')  # type: Dict[str, Tuple[str, str]]  # Dict: payment_key -> (error_bytes, error_message)
        self.downstream_to_upstream_htlc = {}                               # type: Dict[str, str]              # Dict: htlc_key -> htlc_key (not persisted)
        # Platurum (BR-782): the errors of a set of received htlcs that were reported already, see Peer._on_htlc_set_error
        self.reported_htlc_set_errors = {}  # type: Dict[str, Set[Tuple[type, str, int]]]  # payment_key -> (type, file, line)
        self.cleanup_mpp()  # what an older version, or one that was killed, has left in the wallet file

        # k: payment_hashes of htlcs that we should not expire even if we don't know the preimage
        # v: If `None` the htlcs won't get expired and potentially get timed out in a force close.
        #    Note: it might not be safe to release the preimage shortly before expiry as this would allow the
        #          remote node to ignore our fulfill_htlc, wait until expiry and try to time out the htlc onchain
        #          in a fee race against us and then use our released preimage to fulfill upstream.
        # v: If `int`: Overwrites `MIN_FINAL_CLTV_DELTA_ACCEPTED` in htlc switch and allows to set custom
        #              expiration delta. The htlcs will get expired if their blocks left to expiry are
        #              below the specified expiration delta.
        # htlcs will get settled as soon as the preimage becomes available
        self.dont_expire_htlcs = self.db.get_dict('dont_expire_htlcs')      # type: Dict[str, Optional[int]]

        # k: payment_hash of payments for which we don't want to release the preimage, no matter
        # how close to expiry. Doesn't prevent htlcs from getting expired or failed if there is no
        # preimage available. Might be used in combination with dont_expire_htlcs.
        self.dont_settle_htlcs = self.db.get_dict('dont_settle_htlcs')  # type: Dict[str, None]

        # invoice requests awaiting bolt 12 invoice response. path_id -> the request's state (its future resolves to
        # (BOLT12Invoice, invoice_tlv))
        self._pending_bolt12_invoice_requests = {}  # type: dict[bytes, PendingBolt12InvoiceRequest]

        # payment_hash -> callback:
        self.hold_invoice_callbacks = {}                # type: Dict[bytes, Callable[[bytes], Awaitable[None]]]
        self._payment_bundles_pkey_to_canon = {}       # type: Dict[bytes, bytes]            # TODO: persist
        self._payment_bundles_canon_to_pkeylist = {}   # type: Dict[bytes, Sequence[bytes]]  # TODO: persist

        self.nostr_keypair = generate_keypair(BIP32Node.from_xkey(xprv), LnKeyFamily.NOSTR_KEY)
        self.swap_manager = SwapManager(wallet=self.wallet, lnworker=self)
        self.onion_message_manager = OnionMessageManager(self)
        self.subscribe_to_channels()

    def subscribe_to_channels(self):
        for chan in self.channels.values():
            self.lnwatcher.add_channel(chan)
        for cb in self.channel_backups.values():
            self.lnwatcher.add_channel(cb)

    def has_deterministic_node_id(self) -> bool:
        return bool(self.db.get('lightning_xprv'))

    def can_have_recoverable_channels(self) -> bool:
        return (self.has_deterministic_node_id()
                and not self.config.LIGHTNING_LISTEN)

    def has_recoverable_channels(self) -> bool:
        """Whether *future* channels opened by this wallet would be recoverable
        from seed (via putting OP_RETURN outputs into funding txs).
        """
        return (self.can_have_recoverable_channels()
                and self.config.LIGHTNING_USE_RECOVERABLE_CHANNELS)

    def is_truly_recoverable(self, chan: Channel) -> bool:
        """Platurum (BR-259, track open-gate, plan v2 Р6): whether a NEW phone with only the seed finds this channel and
        its node without a channel backup: the channel was opened with the data for the seed (has_onchain_backup: the
        setting, an Electrum seed and not listening, at the time of the opening) AND the node announced at least one
        address that is not onion in the map of the network. Not get_node_addresses: it also holds the addresses this
        phone connected to itself (ChannelDB.add_recent_peer), which a new phone does not have. No map, no
        announcement, or one that does not parse: False (the opening waits for the backup)."""
        if not chan.has_onchain_backup():
            return False
        channel_db = self.channel_db
        if channel_db is None:
            return False
        try:
            from .channel_db import NodeInfo
            info = channel_db.get_node_info_for_node_id(chan.node_id)
            if info is None or not info.raw:
                return False
            _info, addrs = NodeInfo.from_raw_msg(info.raw)
            return any(not addr.is_onion() for addr in addrs)
        except Exception:
            return False

    def has_anchor_channels(self) -> bool:
        """Returns True if any active channel is an anchor channel."""
        return any(chan.has_anchors() and not chan.is_closed()
                   for chan in self.channels.values())

    def get_lightning_startup_warnings(self) -> Sequence['WalletWarning']:
        from .wallet import WalletWarning
        warnings = []
        if any(isinstance(cb.cb, ImportedChannelBackupStorage) and cb.cb.backup_version == 0 for cb in self.channel_backups.values()):
            warnings.append(WalletWarning(
                key='ln_chan_backup_pre_v1_gh-8536',
                title=_('Outdated channel backups') + ' [gh-8536]',
                show_once=False,  # show on every startup
                message=''.join([
                    _("This wallet contains old (v0) channel backups that can only be used to recover channel funds "
                      "in some scenarios. They were exported with an older version of Electrum."), ' ',
                    _("Please import new backups, exported by the wallet these channels belong to."),
                ])))
        if not self.has_deterministic_node_id() and self.has_anchor_channels():
            # backups exported before we started storing the payment_basepoint privkey
            # (backup v3) cannot sweep the to_remote output of an anchor channel
            warnings.append(WalletWarning(
                key='ln_chan_backups_pre_v3_gh-10852-1',
                title=_('Outdated channel backups') + ' [gh-10852-1]',
                show_once=True,
                message=''.join([
                    _("The Lightning channels of this wallet cannot be recovered from seed."), ' ',
                    _("Channel backups that were exported with an older version of Electrum "
                      "cannot be used to request a force close of these channels."), '\n\n',
                    _("Please export new channel backups and store them in a safe place."),
                ])))
        if any(not cb.can_sweep_their_ctx_to_remote() for cb in self.channel_backups.values()):
            warnings.append(WalletWarning(
                key='ln_chan_backups_pre_v3_gh-10852-2',
                title=_('Unusable channel backups') + ' [gh-10852-2]',
                show_once=False,  # show on every startup
                message=''.join([
                    _("This wallet contains old (v2) channel backups that cannot be used to request a force close, "
                      "because they were exported with an older version of Electrum."), ' ',
                    _("Please import new backups, exported by the wallet these channels belong to."), '\n\n',
                    _("If you have lost access to that wallet, please open an issue on GitHub."),
                ])))
        return warnings

    @property
    def features(self) -> 'LnFeatures':
        return self.lnpeermgr.features

    @property
    def network(self) -> Optional['Network']:
        return self.lnpeermgr.network

    @property
    def channel_db(self) -> 'ChannelDB':
        return self.network.channel_db if self.network else None

    def uses_trampoline(self) -> bool:
        return not bool(self.channel_db)

    @property
    def channels(self) -> Mapping[bytes, Channel]:
        """Returns a read-only copy of channels."""
        with self.lock:
            return self._channels.copy()

    @property
    def channel_backups(self) -> Mapping[bytes, ChannelBackup]:
        """Returns a read-only copy of channels."""
        with self.lock:
            return self._channel_backups.copy()

    def get_channel_objects(self) -> Mapping[bytes, AbstractChannel]:
        r = self.channel_backups
        r.update(self.channels)
        return r

    def get_channel_by_id(self, channel_id: bytes) -> Optional[Channel]:
        return self._channels.get(channel_id, None)

    def diagnostic_name(self):
        return self.wallet.diagnostic_name()

    async def main_loop(self):
        self.logger.info("starting taskgroup.")
        try:
            async with self.taskgroup as group:
                await group.spawn(asyncio.Event().wait)  # run forever (until cancel)
        except Exception as e:
            self.logger.exception("taskgroup died.")
        finally:
            self.logger.info("taskgroup stopped.")

    def start_network(self, network: 'Network'):
        assert network.config is self.config
        asyncio.run_coroutine_threadsafe(self.main_loop(), get_asyncio_loop())
        self.lnpeermgr.start_network(network, listen=True)
        self.lnwatcher.start_network(network)
        self.swap_manager.start_network(network)
        self.lnrater = LNRater(self, network)
        self.onion_message_manager.start_network(network=network)

        coros = [
            self.reestablish_peers_and_channels(),
            self._ss_load_tick(),  # Platurum (BR-270, plan v4 D7): a deadline that passed while the app was closed
        ]
        # Platurum (BR-135): the penalties of our channels, for the check in the background (channel_watch.py)
        from . import channel_watch
        if channel_watch.is_store_enabled(self.config):
            try:
                self.channel_watch_filler = channel_watch.StoreFiller(
                    self, channel_watch.ChannelWatchStore.for_config(self.config))
            except Exception as e:
                # e.g. the directory cannot be written: Lightning starts, without the store
                self.logger.warning(f"the store of the background check cannot be used: {e!r}")
            else:
                coros.append(self.channel_watch_filler.run())
        for coro in coros:
            tg_coro = self.taskgroup.spawn(coro)
            asyncio.run_coroutine_threadsafe(tg_coro, get_asyncio_loop())

    async def stop(self):
        self._ss_stopping = True  # Platurum (BR-270, plan v4 D2): no state write after this
        _saved_state_wallets.discard(self)
        for task in list(self._ss_tasks):  # fix round 1 (review A F3): the reach ticks and the resume runs end here
            task.cancel()
        self.lnpeermgr.stopping_soon = True
        if self.lnpeermgr.listen_server:  # stop accepting new peers
            self.lnpeermgr.listen_server.close()
        async with ignore_after(self.TIMEOUT_SHUTDOWN_FAIL_PENDING_HTLCS):
            await self.wait_for_received_pending_htlcs_to_get_removed()
        await self.lnpeermgr.stop()
        if self.lnwatcher:
            await self.lnwatcher.stop()
            self.lnwatcher = None
        if self.swap_manager and self.swap_manager.network:  # may not be present in tests
            await self.swap_manager.stop()
        if self.onion_message_manager:
            await self.onion_message_manager.stop()
        await self.taskgroup.cancel_remaining()

    async def wait_for_received_pending_htlcs_to_get_removed(self):
        assert self.lnpeermgr.stopping_soon is True
        # We try to fail pending MPP HTLCs, and wait a bit for them to get removed.
        # Note: even without MPP, if we just failed/fulfilled an HTLC, it is good
        #       to wait a bit for it to become irrevocably removed.
        # Note: we don't wait for *all htlcs* to get removed, only for those
        #       that we can already fail/fulfill. e.g. forwarded htlcs cannot be removed
        async with OldTaskGroup() as group:
            for peer in self.lnpeermgr.peers.values():
                if peer.is_initialized():
                    await group.spawn(peer.wait_one_htlc_switch_iteration())
        while True:
            if all(not peer.received_htlcs_pending_removal for peer in self.lnpeermgr.peers.values()):
                break
            async with OldTaskGroup(wait=any) as group:
                for peer in self.lnpeermgr.peers.values():
                    await group.spawn(peer.received_htlc_removed_event.wait())

    def get_payments(
        self, *,
        status: Optional[str] = None,
        direction: Optional[lnutil.Direction] = None,
    ) -> Mapping[bytes, List[HTLCWithStatus]]:
        out = defaultdict(list)
        for chan in self.channels.values():
            d = chan.get_payments(status=status, direction=direction)
            for payment_hash, plist in d.items():
                out[payment_hash] += plist
        return out

    def has_unresolved_sent_htlcs(self, payment_hash: bytes) -> bool:
        """Returns whether there are htlcs we sent for this payment that have neither
        been failed nor fulfilled yet, i.e. the receiver might still take the money.
        """
        return payment_hash in self.get_payments_with_unresolved_sent_htlcs()

    def get_payments_with_unresolved_sent_htlcs(self) -> Set[bytes]:
        # set of payment hashes
        out = set()
        for chan in list(self.channels.values()):  # (a copy: the GUI reads this too — pay-honest-end D3, check E12)
            if chan.is_redeemed():
                continue  # skip channel
            for htlc in chan.hm.get_all_not_irrevocably_removed_htlcs(htlc_proposer=LOCAL):
                out.add(htlc.payment_hash)
        return out

    def get_payment_value(
            self, sent_info: Optional['PaymentInfo'],
            plist: List[HTLCWithStatus]
    ) -> Tuple[PaymentDirection, int, Optional[int], int]:
        """ fee_msat is included in amount_msat"""
        assert plist
        amount_msat = sum(int(x.direction) * x.htlc.amount_msat for x in plist)
        if all(x.direction == SENT for x in plist):
            direction = PaymentDirection.SENT
            fee_msat = (- sent_info.amount_msat - amount_msat) if sent_info else None
        elif all(x.direction == RECEIVED for x in plist):
            direction = PaymentDirection.RECEIVED
            fee_msat = None
        elif amount_msat < 0:
            direction = PaymentDirection.SELF_PAYMENT
            fee_msat = - amount_msat
        else:
            direction = PaymentDirection.FORWARDING
            fee_msat = - amount_msat
        timestamp = min([htlc_with_status.htlc.timestamp for htlc_with_status in plist])
        return direction, amount_msat, fee_msat, timestamp

    def get_lightning_history(self) -> Dict[str, LightningHistoryItem]:
        """
        side effect: sets defaults labels
        note that the result is not ordered
        """
        out = {}
        for payment_hash, plist in self.get_payments(status='settled').items():
            if len(plist) == 0:
                continue
            key = payment_hash.hex()
            sent_info = self.get_payment_info(payment_hash, direction=SENT)
            # note: just after successfully paying an invoice using MPP, amount and fee values might be shifted
            #       temporarily: the amount only considers 'settled' htlcs (see plist above), but we might also
            #       have some inflight htlcs still. Until all relevant htlcs settle, the amount will be lower than
            #       expected and the fee higher (the inflight htlcs will be effectively counted as fees).
            direction, amount_msat, fee_msat, timestamp = self.get_payment_value(sent_info, plist)
            label = self.wallet.get_label_for_rhash(key)
            if not label and direction == PaymentDirection.FORWARDING:
                label = _('Forwarding')
            preimage = self.get_preimage(payment_hash).hex()
            group_id = self.swap_manager.get_group_id_for_payment_hash(payment_hash)
            item = LightningHistoryItem(
                type='payment',
                payment_hash=payment_hash.hex(),
                preimage=preimage,
                amount_msat=amount_msat,
                fee_msat=fee_msat,
                group_id=group_id,
                timestamp=timestamp or 0,
                label=label,
                direction=direction,
            )
            out[payment_hash.hex()] = item
        now = int(time.time())
        for chan in itertools.chain(self.channels.values(), self.channel_backups.values()):  # type: AbstractChannel
            item = chan.get_funding_height()
            if item is None:
                continue
            funding_txid, funding_height, funding_timestamp = item
            label = _('Open channel') + ' ' + chan.get_id_for_log()
            self.wallet.set_default_label(funding_txid, label)
            self.wallet.set_group_label(funding_txid, label)
            item = LightningHistoryItem(
                type='channel_opening',
                label=label,
                group_id=funding_txid,
                timestamp=funding_timestamp or now,
                amount_msat=chan.balance(LOCAL, ctn=0),
                fee_msat=None,
                payment_hash=None,
                preimage=None,
                direction=None,
            )
            out[funding_txid] = item
            item = chan.get_closing_height()
            if item is None:
                continue
            closing_txid, closing_height, closing_timestamp = item
            label = _('Close channel') + ' ' + chan.get_id_for_log()
            self.wallet.set_default_label(closing_txid, label)
            self.wallet.set_group_label(closing_txid, label)
            item = LightningHistoryItem(
                type='channel_closing',
                label=label,
                group_id=closing_txid,
                timestamp=closing_timestamp or now,
                amount_msat=-chan.balance(LOCAL),
                fee_msat=None,
                payment_hash=None,
                preimage=None,
                direction=None,
            )
            out[closing_txid] = item

        # sanity check
        balance_msat = sum([x.amount_msat for x in out.values()])
        lb = sum(chan.balance(LOCAL) if not chan.is_closed_or_closing() else 0
                 for chan in self.channels.values())
        if balance_msat != lb:
            # this typically happens when a channel is recently force closed
            self.logger.info(f'get_lightning_history: balance mismatch {balance_msat - lb}')
        return out

    def get_groups_for_onchain_history(self) -> Dict[str, str]:
        """
        returns dict: txid -> group_id
        side effect: sets default labels
        """
        groups = {}
        # add funding events
        for chan in itertools.chain(self.channels.values(), self.channel_backups.values()):  # type: AbstractChannel
            item = chan.get_funding_height()
            if item is None:
                continue
            funding_txid, funding_height, funding_timestamp = item
            groups[funding_txid] = funding_txid
            item = chan.get_closing_height()
            if item is None:
                continue
            closing_txid, closing_height, closing_timestamp = item
            groups[closing_txid] = closing_txid

        d = self.swap_manager.get_groups_for_onchain_history()
        for txid, v in d.items():
            group_id = v['group_id']
            label = v.get('label')
            group_label = v.get('group_label') or label
            groups[txid] = group_id
            if label:
                self.wallet.set_default_label(txid, label)
            if group_label:
                self.wallet.set_group_label(group_id, group_label)

        return groups

    def channel_peers(self) -> List[bytes]:
        node_ids = [chan.node_id for chan in self.channels.values() if not chan.is_closed()]
        return node_ids

    def channels_for_peer(self, node_id: bytes) -> Dict[bytes, Channel]:
        assert type(node_id) is bytes
        return {chan_id: chan for (chan_id, chan) in self.channels.items()
                if chan.node_id == node_id}

    def channel_state_changed(self, chan: Channel):
        self._behind_request_hook(chan)  # BR-328 (plan v2 D6 + edit E1): FIRST — save_channel below can raise
        if type(chan) is Channel:
            self.save_channel(chan)
        self.clear_invoices_cache()
        if chan._state == ChannelState.REDEEMED:
            self.cleanup_mpp()
        util.trigger_callback('channel', self.wallet, chan)

    def save_channel(self, chan: Channel):
        assert type(chan) is Channel
        if chan.config[REMOTE].next_per_commitment_point == chan.config[REMOTE].current_per_commitment_point:
            raise Exception("Tried to save channel with next_point == current_point, this should not happen")
        self.wallet.save_db()
        util.trigger_callback('channel', self.wallet, chan)

    def channel_by_txo(self, txo: str) -> Optional[AbstractChannel]:
        for chan in self.channels.values():
            if chan.funding_outpoint.to_str() == txo:
                return chan
        for chan in self.channel_backups.values():
            if chan.funding_outpoint.to_str() == txo:
                return chan
        return None

    async def handle_onchain_state(self, chan: Channel):
        if self.network is None:
            # network not started yet
            return

        if type(chan) is ChannelBackup:
            util.trigger_callback('channel', self.wallet, chan)
            return

        if (chan.get_state() in (ChannelState.OPEN, ChannelState.SHUTDOWN)
                and chan.should_be_closed_due_to_expiring_htlcs(self.wallet.adb.get_local_height())):
            self.logger.info(f"force-closing due to expiring htlcs")
            await self.schedule_force_closing(chan.channel_id)

        elif chan.get_state() == ChannelState.FUNDED:
            peer = self.lnpeermgr.get_peer_by_pubkey(chan.node_id)
            if peer and peer.is_initialized() and chan.peer_state == PeerState.GOOD:
                peer.send_channel_ready(chan)

        elif chan.get_state() == ChannelState.OPEN:
            peer = self.lnpeermgr.get_peer_by_pubkey(chan.node_id)
            if peer and peer.is_initialized() and chan.peer_state == PeerState.GOOD:
                peer.maybe_update_fee(chan)
                peer.maybe_send_announcement_signatures(chan)

        elif chan.get_state() == ChannelState.FORCE_CLOSING:
            if chan.is_behind():  # Platurum (BR-328, plan v2 D4): never publish a commitment known to be revoked
                self.logger.warning(f'not rebroadcasting the closing tx of {chan.get_id_for_log()}: a backup place holds '
                                    f'a newer state of the channel')
                return
            force_close_tx = chan.force_close_tx()
            txid = force_close_tx.txid()
            height = self.lnwatcher.adb.get_tx_height(txid).height()
            if height == TX_HEIGHT_LOCAL:
                self.logger.info('REBROADCASTING CLOSING TX')
                await self.network.try_broadcasting(force_close_tx, 'force-close')

    def get_peer_by_static_jit_scid_alias(self, scid_alias: bytes) -> Optional[Peer]:
        for nodeid, peer in self.lnpeermgr.peers.items():
            if scid_alias == self._scid_alias_of_node(nodeid):
                return peer
        return None

    def _scid_alias_of_node(self, nodeid: bytes) -> bytes:
        # scid alias for just-in-time channels
        return sha256(b'Electrum' + nodeid)[0:8]

    def get_static_jit_scid_alias(self) -> bytes:
        return self._scid_alias_of_node(self.node_keypair.pubkey)

    @log_exceptions
    async def open_channel_just_in_time(
        self,
        *,
        next_peer: Peer,
        next_amount_msat_htlc: int,
        next_cltv_abs: int,
        payment_hash: bytes,
        next_onion: OnionPacket,
    ) -> str:
        assert self.config.OPEN_ZEROCONF_CHANNELS
        # if an exception is raised during negotiation, we raise an OnionRoutingFailure.
        # this will cancel the incoming HTLC

        next_chan: Optional[Channel] = None
        # prevent settling the htlc until the channel opening was successful so we can fail it if needed
        self.dont_settle_htlcs[payment_hash.hex()] = None
        try:
            assert self.config.ZEROCONF_CHANNEL_SIZE_PERCENT >= 120, "ZEROCONF_CHANNEL_SIZE_PERCENT below min of 120%"
            assert self.config.ZEROCONF_OPENING_FEE_PPM >= 0, f"invalid {self.config.ZEROCONF_OPENING_FEE_PPM=}"
            funding_sat = (self.config.ZEROCONF_CHANNEL_SIZE_PERCENT * (next_amount_msat_htlc // 1000)) // 100
            password = self.wallet.get_unlocked_password() if self.wallet.has_password() else None
            channel_opening_base_fee_msat = (next_amount_msat_htlc * self.config.ZEROCONF_OPENING_FEE_PPM) // 1_000_000
            if channel_opening_base_fee_msat // 1000 < self.config.ZEROCONF_MIN_OPENING_FEE:
                self.logger.info(
                    f'rejecting JIT channel: {(channel_opening_base_fee_msat // 1000)=} < {self.config.ZEROCONF_MIN_OPENING_FEE=}'
                )
                raise OnionRoutingFailure(code=OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS, data=b'payment too low')
            next_chan, funding_tx = await self.open_channel_with_peer(
                next_peer, funding_sat,
                push_sat=0,
                zeroconf=True,
                public=False,
                opening_base_fee_msat=channel_opening_base_fee_msat,
                password=password,
            )
            async def wait_for_channel():
                while not next_chan.is_open():
                    await asyncio.sleep(1)
            await util.wait_for2(wait_for_channel(), LN_P2P_NETWORK_TIMEOUT)
            self.logger.info(f'JIT channel is open (will forward htlc and await preimage now)')
            self.logger.info(f'channel opening fee (sats): {channel_opening_base_fee_msat//1000} + {funding_tx.get_fee()} mining fee')
            next_amount_msat_htlc -= channel_opening_base_fee_msat + funding_tx.get_fee() * 1000
            if next_amount_msat_htlc < 1_000:
                self.logger.info(f'rejecting JIT channel: payment too low after deducting mining fees')
                raise OnionRoutingFailure(code=OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS, data=b'payment too low after deducting mining fees')
            # fixme: some checks are missing
            htlc = next_peer.send_htlc(
                chan=next_chan,
                payment_hash=payment_hash,
                amount_msat=next_amount_msat_htlc,
                cltv_abs=next_cltv_abs,
                onion=next_onion)
            async def wait_for_preimage():
                while self.get_preimage(payment_hash) is None:
                    await asyncio.sleep(1)
            await util.wait_for2(wait_for_preimage(), LN_P2P_NETWORK_TIMEOUT)

            # We have been paid and can broadcast.
            # Channel providers should run their own, trusted Electrum server as
            # we could lose funds here if the server broadcasts the tx but omits it from us
            first_broadcast_ts = time.time()
            while time.time() - first_broadcast_ts < ZEROCONF_TIMEOUT * 0.75:
                if await self.network.try_broadcasting(funding_tx, "jit channel funding"):
                    break
                await asyncio.sleep(30)
                # we cannot rely on success of try_broadcasting to determine broadcasting success
                # as broadcasting might fail with some harmless error like 'transaction already in mempool'
                tx_mined_info = self.wallet.adb.get_tx_height(funding_tx.txid())
                if tx_mined_info.height() > TX_HEIGHT_LOCAL:
                    self.logger.debug(f"found our jit channel funding tx: {tx_mined_info.height()=}")
                    break
            else:
                raise OnionRoutingFailure(
                    code=OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS,
                    data=b'failed to broadcast funding transaction',
                )
        except Exception as e:
            self.logger.warning(f"failed to open just in time channel: {repr(e)}")
            if next_chan:
                await self._cleanup_failed_jit_channel(next_chan)
            self._preimages.pop(payment_hash.hex(), None)
            if isinstance(e, OnionRoutingFailure):
                raise
            raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_NODE_FAILURE, data=b'')
        finally:
            del self.dont_settle_htlcs[payment_hash.hex()]

        htlc_key = serialize_htlc_key(next_chan.get_scid_or_local_alias(), htlc.htlc_id)
        return htlc_key

    async def _cleanup_failed_jit_channel(self, chan: Channel):
        """
        Removes a just in time channel where we didn't broadcast the funding
        transaction, e.g. when the client didn't release the preimage.
        """
        funding_height = chan.get_funding_height()
        if funding_height is not None and funding_height[1] > TX_HEIGHT_LOCAL:
            raise Exception("must not delete the channel if it has been broadcast")
        # try to be nice and send shutdown to signal peer that this channel is dead
        try:
            await util.wait_for2(self.close_channel(chan.channel_id), LN_P2P_NETWORK_TIMEOUT)
        except Exception:
            self.logger.debug(f"sending chan shutdown to failed zeroconf peer failed ", exc_info=True)
        chan.set_state(ChannelState.REDEEMED, force=True)
        self.lnwatcher.adb.remove_transaction(chan.funding_outpoint.txid)
        self.remove_channel(chan.channel_id)

    async def finish_held_opening(self, chan: Channel, *, send: bool,
                                  mark_sent: Optional[Callable[[], None]] = None) -> bool:
        """Platurum (BR-259, track open-gate, plan v2 Р9 + edits F2, F3, E3): the ONE way a held opening ends, for the
        live gate and after a restart alike.
        send=True: the checks first; refused -> False and nothing written; else mark_sent() (the
        caller's persisted mark "a send was attempted"; an exception there sends nothing), then the broadcast.
        send=False (the caller has checked that no send was ever attempted): the channel and the local funding tx are
        removed and the db saved BEFORE anything is said to the node; then a best-effort `error` for the channel
        (send_error would raise GracefulDisconnect before the removal). The gate's mark is cleared by the caller."""
        txid = chan.funding_outpoint.txid
        if send:
            # still ours and OPENING; the wallet holds the COMPLETE tx with the channel's txid; no other tx spends one
            # of its inputs
            if self._channels.get(chan.channel_id) is not chan or chan.get_state() != ChannelState.OPENING:
                return False
            tx = self.wallet.db.get_transaction(txid)
            if tx is None or not tx.is_complete() or tx.txid() != txid:
                return False
            for txin in tx.inputs():
                spender = self.wallet.db.get_spent_outpoint(txin.prevout.txid.hex(), txin.prevout.out_idx)
                if spender is not None and spender != txid:
                    return False
            if mark_sent is not None:
                mark_sent()
            await self.network.try_broadcasting(tx, 'open_channel')
            return True
        if self.wallet.adb.get_tx_height(txid).height() != TX_HEIGHT_LOCAL:
            raise Exception("must not delete the channel if its funding transaction has been seen")
        chan.set_state(ChannelState.REDEEMED, force=True)
        self.wallet.adb.remove_transaction(txid)
        self.remove_channel(chan.channel_id)
        self.wallet.save_db()
        peer = self.lnpeermgr.get_peer_by_pubkey(chan.node_id) if self.lnpeermgr else None
        if peer is not None:
            try:
                data = b'opening cancelled'
                peer.send_message('error', channel_id=chan.channel_id, data=data, len=len(data))
            except Exception:
                self.logger.info('could not tell the node that the opening was cancelled', exc_info=True)
        return True

    @log_exceptions
    async def open_channel_with_peer(
            self, peer, funding_sat, *,
            push_sat: int = 0,
            public: bool = False,
            zeroconf: bool = False,
            opening_base_fee_msat: Optional[int] = None,
            password=None):
        with self._counting_open():  # Platurum (BR-141)
            return await self._open_channel_with_peer(
                peer, funding_sat, push_sat=push_sat, public=public, zeroconf=zeroconf,
                opening_base_fee_msat=opening_base_fee_msat, password=password)

    async def _open_channel_with_peer(
            self, peer, funding_sat, *,
            push_sat: int,
            public: bool,
            zeroconf: bool,
            opening_base_fee_msat: Optional[int],
            password):
        self.wallet.unlock(password)
        coins = self.wallet.get_spendable_coins(None)
        node_id = peer.pubkey
        fee_policy = FeePolicy(self.config.FEE_POLICY)
        funding_tx = self.mktx_for_open_channel(
            coins=coins,
            funding_sat=funding_sat,
            node_id=node_id,
            fee_policy=fee_policy)
        if opening_base_fee_msat:
            # add funding tx fee on top of the opening fee to avoid opening channels at a loss
            opening_base_fee_msat += funding_tx.get_fee() * 1000
        chan, funding_tx = await self._open_channel_coroutine(
            peer=peer,
            funding_tx=funding_tx,
            funding_sat=funding_sat,
            push_sat=push_sat,
            public=public,
            zeroconf=zeroconf,
            opening_fee=opening_base_fee_msat,
            password=password)
        return chan, funding_tx

    @_log_exceptions_but_normal_ends(_opening_normal_end)  # Platurum (BR-479)
    async def _open_channel_coroutine(
            self, *,
            peer: Peer,
            funding_tx: PartialTransaction,
            funding_sat: int,
            push_sat: int,
            public: bool,
            zeroconf=False,
            opening_fee=None,
            password: Optional[str],
            gate=None,
    ) -> Tuple[Channel, PartialTransaction]:
        """gate: Platurum (BR-259, track open-gate, plan v2 Р1/Р2): passed ONLY by the Android opening window (an object
        of gui/qml/qechannelgate.py); CLI, JIT, desktop pass None and the opening goes as upstream's"""

        if funding_sat > self.config.LIGHTNING_MAX_FUNDING_SAT:
            raise Exception(
                _("Requested channel capacity is over maximum.")
                + f"\n{funding_sat} sat > {self.config.LIGHTNING_MAX_FUNDING_SAT} sat"
            )
        coro = peer.channel_establishment_flow(
            funding_tx=funding_tx,
            funding_sat=funding_sat,
            push_msat=push_sat * 1000,
            public=public,
            zeroconf=zeroconf,
            opening_fee=opening_fee,
            temp_channel_id=crandom.get_rand_bytes(32))
        chan, funding_tx = await util.wait_for2(coro, LN_P2P_NETWORK_TIMEOUT)
        if gate is not None and not zeroconf:
            # Platurum (BR-259, track open-gate, plan v2 Р2 + edits E1, E2): the gate's mark is saved BEFORE the funding
            # tx enters the wallet (an exception of begin() ends here: the tx never enters it); the unsigned tx, the
            # signature, the SIGNED tx in its place; a truly recoverable channel is sent at once (its backup is written
            # in the background), any other waits in gate.hold(), which ends through finish_held_opening. Whatever
            # happens after begin(), gate.end() releases the opening (one still held then shows on the Channels tab).
            gate.begin(chan)
            try:
                util.trigger_callback('channels_updated', self.wallet)
                self.wallet.adb.add_transaction(funding_tx)  # save tx as local into the wallet
                self.wallet.sign_transaction(funding_tx, password)
                if not funding_tx.is_complete():
                    gate.abandon(chan)  # no keys to sign: nothing to hold, as upstream ("sign and broadcast")
                    return chan, funding_tx
                try:
                    self.wallet.adb.add_transaction(funding_tx)  # the signed tx replaces the unsigned copy in the db
                except UnverifiedTxSignature as e:
                    # upstream-490 E10: upstream 4.9.0 checks the inputs that spend our coins with a script interpreter
                    # (#11115); a signed funding tx it refuses is never sent. The unsigned copy added above would stay
                    # as a local tx holding our coins: it goes, and so does the gate's mark
                    self.logger.warning(f'open_channel: the signed funding tx failed the script check: {type(e).__name__}')
                    self.wallet.adb.remove_transaction(funding_tx.txid())
                    gate.unverified(chan)  # raises ChannelOpeningNotSent
                # amendment A1 of plan v2 (brief item 2, design §10 Д1): the SIGNED tx is saved before anything waits or
                # is sent — the regtest stand (R5) killed in `saving` found the mark on disk but no funding tx, since
                # no other save followed (slice 1 had reserved the package's number before the tx was added)
                self.wallet.save_db()
                if self.is_truly_recoverable(chan):
                    if not await self.finish_held_opening(chan, send=True, mark_sent=lambda: gate.mark_sent(chan)):
                        gate.refused(chan)  # raises
                else:
                    await gate.hold(chan, funding_tx)
                return chan, funding_tx
            finally:
                gate.end(chan)
        util.trigger_callback('channels_updated', self.wallet)
        self.wallet.adb.add_transaction(funding_tx)  # save tx as local into the wallet
        self.wallet.sign_transaction(funding_tx, password)
        if funding_tx.is_complete() and not zeroconf:
            await self.network.try_broadcasting(funding_tx, 'open_channel')
        return chan, funding_tx

    def add_channel(self, chan: Channel):
        with self.lock:
            self._channels[chan.channel_id] = chan
        self.lnwatcher.add_channel(chan)

    def add_new_channel(self, temp_chan: Channel) -> Channel:
        """Add a new channel into the persisted DB.
        Deletes the given temporary channel object, because it uses a simple dict.
        """
        assert type(temp_chan.storage) is dict
        channel_id = temp_chan.channel_id.hex()
        channels_db = self.db.get_dict('channels')
        assert channel_id not in channels_db
        channels_db[channel_id] = temp_chan.storage
        jit_opening_fee = temp_chan.jit_opening_fee
        peer_state = temp_chan.peer_state
        del temp_chan
        storage = channels_db[channel_id] # StoredDict
        chan = Channel(
            storage,
            lnworker=self,
            jit_opening_fee=jit_opening_fee,
        )
        assert type(chan.storage) is StoredDict, type(chan.storage)
        chan.peer_state = peer_state
        self.add_channel(chan)
        self.wallet.set_reserved_addresses_for_chan(chan, reserved=True)
        try:
            self.save_channel(chan)
        except Exception:
            chan.set_state(ChannelState.REDEEMED)
            self.remove_channel(chan.channel_id)
            raise
        # return new channel object
        return chan

    def make_local_config_for_new_channel(
        self,
        *,
        funding_sat: int,
        push_msat: int,
        initiator: HTLCOwner,
        channel_type: ChannelType,
        multisig_funding_keypair: Optional[Keypair],  # if None, will get derived from channel_seed
        peer_features: LnFeatures,
        channel_seed: bytes | None = None,
    ) -> Tuple[ChannelConfig, ChannelKeys]:
        if channel_seed is None:
            channel_seed = crandom.get_rand_bytes(32)
        initial_msat = funding_sat * 1000 - push_msat if initiator == LOCAL else push_msat

        # sending empty bytes as the upfront_shutdown_script will give us the
        # flexibility to decide an address at closing time
        upfront_shutdown_script = b''

        assert channel_type is not None
        channel_type.check_combinations()  # test if raises
        if channel_type & ChannelType.OPTION_ANCHORS:  # anchors
            static_payment_key = self.static_payment_key
            payment_basepoint = None
        else:  # static_remotekey
            assert channel_type & channel_type.OPTION_STATIC_REMOTEKEY
            assert self.config.TEST_LN_OPEN_SRK_CHANNELS
            wallet = self.wallet
            assert wallet.txin_type == 'p2wpkh'
            addr = wallet.get_new_sweep_address()
            static_payment_key = None
            payment_basepoint = bytes.fromhex(wallet.get_public_key(addr))

        if multisig_funding_keypair:
            for chan in self.channels.values():  # check against all chans of lnworker, for sanity
                if multisig_funding_keypair.pubkey == chan.config[LOCAL].multisig_key.pubkey:
                    raise Exception(
                        "Refusing to reuse multisig_funding_keypair for new channel. "
                        "Wait one block before opening another channel with this peer."
                    )

        dust_limit_sat = bitcoin.DUST_LIMIT_P2PKH
        reserve_sat = max(funding_sat // 100, dust_limit_sat)
        # for comparison of defaults, see
        # https://github.com/ACINQ/eclair/blob/afa378fbb73c265da44856b4ad0f2128a88ae6c6/eclair-core/src/main/resources/reference.conf#L66
        # https://github.com/ElementsProject/lightning/blob/0056dd75572a8857cff36fcbdb1a2295a1ac9253/lightningd/options.c#L657
        # https://github.com/lightningnetwork/lnd/blob/56b61078c5b2be007d318673a5f3b40c6346883a/config.go#L81
        max_htlc_value_in_flight_msat = self.network.config.LIGHTNING_MAX_HTLC_VALUE_IN_FLIGHT_MSAT or funding_sat * 1000
        keys = ChannelKeys.from_seed(
            channel_seed,
            multisig_privkey=multisig_funding_keypair.privkey if multisig_funding_keypair else None)
        local_config = ChannelConfig.for_us(
            keys=keys,
            channel_type=channel_type,
            payment_basepoint=payment_basepoint,
            static_payment_key=static_payment_key,
            upfront_shutdown_script=upfront_shutdown_script,
            to_self_delay=self.network.config.LIGHTNING_TO_SELF_DELAY_CSV,
            dust_limit_sat=dust_limit_sat,
            max_htlc_value_in_flight_msat=max_htlc_value_in_flight_msat,
            max_accepted_htlcs=30,
            initial_msat=initial_msat,
            reserve_sat=reserve_sat,
            htlc_minimum_msat=1,
            announcement_node_sig=b'',
            announcement_bitcoin_sig=b'',
        )
        local_config.validate_params(
            funding_sat=funding_sat, config=self.network.config,
            peer_features=peer_features, is_local=True)
        return local_config, keys

    def cb_data(self, node_id: bytes) -> bytes:
        return CB_MAGIC_BYTES + node_id[0:NODE_ID_PREFIX_LEN]

    def decrypt_cb_data(self, encrypted_data: bytes, funding_address: str) -> bytes:
        funding_scripthash = bytes.fromhex(address_to_scripthash(funding_address))
        nonce = funding_scripthash[0:12]
        return chacha20_decrypt(key=self.backup_key, data=encrypted_data, nonce=nonce)

    def encrypt_cb_data(self, data: bytes, funding_address: str) -> bytes:
        funding_scripthash = bytes.fromhex(address_to_scripthash(funding_address))
        nonce = funding_scripthash[0:12]
        # note: would have been nice, if besides the funding_script, we also committed to
        #       the funding_amount (sats), and maybe all the inputs of the funding_tx. Without that,
        #       the OP_RETURN can be replayed.
        # note: we are only using chacha20 instead of chacha20+poly1305 to save onchain space
        #       (not have the 16 byte MAC). Otherwise, the latter would be preferable.
        return chacha20_encrypt(key=self.backup_key, data=data, nonce=nonce)

    def mktx_for_open_channel(
            self, *,
            coins: Sequence[PartialTxInput],
            funding_sat: int,
            node_id: bytes,
            fee_policy: FeePolicy,
            inputs: Optional[List[PartialTxInput]] = None,
    ) -> PartialTransaction:
        """inputs: Platurum (BR-79) inputs the transaction must spend, handed on to make_unsigned_transaction as they are;
        None (every caller but the Max of the QML Open Channel window) keeps the coin choice as it was"""
        from .wallet import get_locktime_for_new_transaction

        outputs = [PartialTxOutput.from_address_and_value(DummyAddress.CHANNEL, funding_sat)]
        if self.has_recoverable_channels():
            dummy_scriptpubkey = make_op_return(self.cb_data(node_id))
            outputs.append(PartialTxOutput(scriptpubkey=dummy_scriptpubkey, value=0))
        tx = self.wallet.make_unsigned_transaction(
            coins=coins,
            inputs=inputs,
            outputs=outputs,
            fee_policy=fee_policy,
            is_anchor_channel_opening=not self.config.TEST_LN_OPEN_SRK_CHANNELS,
        )
        tx.set_rbf(False)
        # rm randomness from locktime, as we use the locktime as entropy for deriving the funding_privkey
        # (and it would be confusing to get a collision as a consequence of the randomness)
        tx.locktime = get_locktime_for_new_transaction(self.network, include_random_component=False)
        return tx

    def suggest_funding_amount(self, amount_to_pay: int, coins: Sequence[PartialTxInput]) -> Tuple[int, int] | None:
        """ whether we can pay amount_sat after opening a new channel"""
        num_sats_can_send = int(self.num_sats_can_send())
        lightning_needed = amount_to_pay - num_sats_can_send
        assert lightning_needed > 0
        min_funding_sat = lightning_needed + (lightning_needed // 20) + 1000  # safety margin
        # Platurum (BR-488, plan v2 D6): the proposal keeps its own floor of 200 000, not the opening minimum
        min_funding_sat = max(min_funding_sat, MIN_SUGGESTED_FUNDING_SAT)
        if min_funding_sat > self.config.LIGHTNING_MAX_FUNDING_SAT:
            return
        fee_policy = FeePolicy(f'feerate:{FEERATE_FALLBACK_STATIC_FEE}')
        try:
            self.mktx_for_open_channel(
                coins=coins, funding_sat=min_funding_sat, node_id=bytes(32), fee_policy=fee_policy)
            funding_sat = min_funding_sat
        except NotEnoughFunds:
            return
        # if available, suggest twice that amount:
        if 2 * min_funding_sat <= self.config.LIGHTNING_MAX_FUNDING_SAT:
            try:
                self.mktx_for_open_channel(
                    coins=coins, funding_sat=2*min_funding_sat, node_id=bytes(32), fee_policy=fee_policy)
                funding_sat = 2 * min_funding_sat
            except NotEnoughFunds:
                pass
        return funding_sat, min_funding_sat

    def open_channel(
            self, *,
            connect_str: str,
            funding_tx: PartialTransaction,
            funding_sat: int,
            push_amt_sat: int,
            public: bool = False,
            password: str | None = None,
            gate=None,
    ) -> Tuple[Channel, PartialTransaction]:
        with self._counting_open():  # Platurum (BR-141): from its add_peer on
            return self._open_channel(
                connect_str=connect_str, funding_tx=funding_tx, funding_sat=funding_sat, push_amt_sat=push_amt_sat,
                public=public, password=password, gate=gate)

    def _open_channel(
            self, *,
            connect_str: str,
            funding_tx: PartialTransaction,
            funding_sat: int,
            push_amt_sat: int,
            public: bool,
            password: str | None,
            gate=None,  # Platurum (BR-259, track open-gate): only the Android opening window passes one
    ) -> Tuple[Channel, PartialTransaction]:
        fut = asyncio.run_coroutine_threadsafe(self.lnpeermgr.add_peer(connect_str), get_asyncio_loop())
        try:
            peer = fut.result()
        except concurrent.futures.TimeoutError:
            raise Exception(_("add peer timed out"))
        coro = self._open_channel_coroutine(
            peer=peer,
            funding_tx=funding_tx,
            funding_sat=funding_sat,
            push_sat=push_amt_sat,
            public=public,
            password=password,
            gate=gate)
        fut = asyncio.run_coroutine_threadsafe(coro, get_asyncio_loop())
        try:
            chan, funding_tx = fut.result()
        except concurrent.futures.TimeoutError:
            raise Exception(_("open_channel timed out"))
        return chan, funding_tx

    def get_channel_by_short_id(self, short_channel_id: bytes) -> Optional[Channel]:
        assert short_channel_id and isinstance(short_channel_id, bytes), repr(short_channel_id)
        # First check against *real* SCIDs.
        # This e.g. protects against maliciously chosen SCID aliases, and accidental collisions.
        for chan in self.channels.values():
            if chan.short_channel_id == short_channel_id:
                return chan
        # Now we also consider aliases.
        # TODO we should split this as this search currently ignores the "direction"
        #      of the aliases. We should only look at either the remote OR the local alias,
        #      depending on context.
        for chan in self.channels.values():
            if chan.get_remote_scid_alias() == short_channel_id:
                return chan
            if chan.get_local_scid_alias() == short_channel_id:
                return chan
        return None

    def can_pay_invoice(self, invoice: Invoice) -> bool:
        assert invoice.is_lightning()
        return (invoice.get_amount_sat() or 0) <= self.num_sats_can_send()

    @log_exceptions
    async def pay_invoice(
            self, invoice: Invoice, *,
            amount_msat: int | None = None,  # to overwrite amt in invoice
            attempts: int | None = None,  # used only in unit tests
            full_path: LNPaymentPath = None,
            channels: Optional[Sequence[Channel]] = None,  # my own direct channels
            budget: Optional[PaymentFeeBudget] = None,  # to limit max fee
            message: Optional[str] = None,  # Platurum (BR-696): the text the person sent to the recipient; the label
            service_text: Optional[str] = None,  # Platurum (BR-696): the text of the LNURL service's metadata
    ) -> Tuple[bool, List[HtlcLog]]:
        """Attempt to pay a Lightning invoice (find routes, do MPP, send HTLCs).

        Note: this does NOT directly send money, it sends HTLC(s), which is a conditional contract.
              The intended recipient (or any node) can only claim the HTLCs by revealing the correct preimage.
              When paying a hold-invoice, or during a submarine swap, it is often the case that the recipient
              does not YET know the preimage, and hence they cannot take the money until later.
        """
        routing_info = None  # type: Optional[BlindedRoutingInfo]
        if bolt12_invoice := invoice.bolt12_invoice:
            self._check_bolt12_invoice(bolt12_invoice, amount_msat=amount_msat)
            routing_info = self._usable_blinded_routing_info(invoice.get_routing_info())
            # Platurum (BR-615, plan check E8): two values. Sent: the recipient gets routing_info.final_cltv_delta, a
            # random offset, without the buffer of BOLT11. Stored in the PaymentInfo: 0, as a BOLT12 invoice tells no
            # final cltv delta of the recipient (only the aggregate of a path); an int, as older code requires (F3).
            min_final_cltv_delta = routing_info.final_cltv_delta
            info_min_final_cltv_delta = 0
            payment_hash = bolt12_invoice.invoice_payment_hash
            key = payment_hash.hex()
            payment_secret = None
            invoice_pubkey = None
            invoice_features = invoice.features
            r_tags = ()
            amount_to_pay = bolt12_invoice.invoice_amount
            description = invoice.get_message()
        else:
            bolt11 = invoice.lightning_invoice
            lnaddr = self._check_bolt11_invoice(bolt11, amount_msat=amount_msat)
            min_final_cltv_delta = lnaddr.get_min_final_cltv_delta()
            payment_hash = lnaddr.paymenthash
            key = payment_hash.hex()
            payment_secret = lnaddr.payment_secret
            invoice_pubkey = lnaddr.pubkey.serialize()
            invoice_features = lnaddr.get_features()
            r_tags = lnaddr.get_routing_info()
            amount_to_pay = lnaddr.get_amount_msat()
            description = lnaddr.get_description()
            info_min_final_cltv_delta = min_final_cltv_delta
        status = self.get_invoice_status(invoice)
        if status == PR_PAID:
            raise PaymentFailure(_("This invoice has been paid already"))
        if status == PR_INFLIGHT:
            raise PaymentFailure(_("A payment was already initiated for this invoice"))
        if self.has_unresolved_sent_htlcs(payment_hash):
            raise PaymentFailure(_("A previous attempt to pay this invoice did not clear"))
        # (not before the refusals above: parts of an earlier attempt still in flight need the reason they keep)
        self._payment_failure_reasons.pop(payment_hash, None)
        info = PaymentInfo(
            payment_hash=payment_hash,
            amount_msat=amount_to_pay,
            direction=SENT,
            status=PR_UNPAID,
            min_final_cltv_delta=info_min_final_cltv_delta,
            expiry_delay=LN_EXPIRY_NEVER,
            invoice_features=invoice_features,
        )
        # Platurum (BR-654, track labels plan v2 E7, review A 1): the payment info first, in memory — it refuses a hash
        # already in use, and a refused payment leaves the hash's label as it was —, then the label, in memory; one write
        # carries both before the HTLC goes out. BR-696 (track pay-label plan v2 Р2): the description goes into the
        # payment's record, the label takes only the person's message
        self.save_payment_info(info, write_to_disk=False)
        self.wallet.note_outgoing_payment(key, description=description, message=message, service_text=service_text)
        self.wallet.save_db()
        self.set_invoice_status(key, PR_INFLIGHT)
        if budget is None:
            budget = PaymentFeeBudget.from_invoice_amount(invoice_amount_msat=amount_to_pay, config=self.config)
        if attempts is None and self.uses_trampoline():
            # we don't expect lots of failed htlcs with trampoline, so we can fail sooner
            attempts = 30
        # (not beyond the limit of a route, which the invoice may use up already)
        final_cltv_buffer = max(0, min(
            MIN_FINAL_CLTV_DELTA_BUFFER_PAYMENT, NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE - min_final_cltv_delta))
        if routing_info is not None:
            final_cltv_buffer = 0  # (E8) a blinded payment: the random offset only
        success, reason = False, _("unknown")
        self._paying.add(payment_hash)  # Platurum (BR-141)
        try:
            await self._wait_for_chain_tip()
            await self.pay_to_node(
                node_pubkey=invoice_pubkey,
                payment_hash=payment_hash,
                payment_secret=payment_secret,
                amount_to_pay=amount_to_pay,
                min_final_cltv_delta=min_final_cltv_delta + final_cltv_buffer,
                r_tags=r_tags,
                invoice_features=invoice_features,
                attempts=attempts,
                full_path=full_path,
                channels=channels,
                budget=budget,
                routing_info=routing_info,
            )
            success = True
        except (PaymentFailure, ChannelDBNotLoaded) as e:
            self.logger.info(f'payment failure: {e!r}')
            reason = str(e)
            # Platurum (BR-394; pay-honest-end D2/E4): told when the last part in flight failed, if some still are. The
            # reason pay_to_node chose for a session of ours is kept already and wins; this is the fallback
            self._payment_failure_reasons.setdefault(payment_hash, reason)
        except Exception:
            # (pay-honest-end E14) on a failure only, never on a cancellation (BaseException): today's text, kept
            self._payment_failure_reasons.setdefault(payment_hash, reason)
            raise
        finally:
            self._paying.discard(payment_hash)  # Platurum (BR-141)
            self.logger.info(f"pay_invoice ending session for RHASH={payment_hash.hex()}. {success=}")
            if not success:
                # stays PR_INFLIGHT until the htlcs resolve, else PR_UNPAID (allows retries)
                # note: the success case is handled in htlc_fulfilled
                self._set_sent_payment_failed(payment_hash, reason=reason)
        log = self.logs[key]
        return success, log

    # What the path finder learned about the liquidity of channels from our payments, as liquidity_hints_to_save()
    # returns it. It tells when we paid, and how much, so it is kept in the wallet file, which can be encrypted.
    LIQUIDITY_HINTS_DB_KEY = 'lightning_liquidity_hints'

    def _path_finder(self) -> Optional[LNPathFinder]:
        """The path finder of the network, with the liquidity hints we saved taken over: the first time we
        use it, which is before it is used for our payments, also after a restart of the gossip."""
        path_finder = self.network.path_finder if self.network else None
        # (a weak reference: the path finder holds the graph, which is dropped when the gossip stops)
        old = self._path_finder_with_our_hints() if self._path_finder_with_our_hints else None
        if path_finder is not None and path_finder is not old:
            self._path_finder_with_our_hints = weakref.ref(path_finder)
            path_finder.import_saved_liquidity_hints(
                json.dumps(self._get_our_liquidity_hints().export_state(), separators=(',', ':')))
        return path_finder

    def _get_our_liquidity_hints(self) -> LiquidityHintMgr:
        if self._our_liquidity_hints is None:
            self._our_liquidity_hints = LiquidityHintMgr()
            if data := self.db.get(self.LIQUIDITY_HINTS_DB_KEY):
                try:
                    self._our_liquidity_hints.import_state(json.loads(data))
                except Exception as e:  # then what we learn from now on replaces them
                    self.logger.warning(f"could not load the saved liquidity hints: {e!r}")
        return self._our_liquidity_hints

    def _update_liquidity_hints(
            self, path_finder: LNPathFinder, route: LNPaymentRoute, amount_msat: int, *,
            failing_channel: Optional[ShortChannelID] = None,
    ) -> None:
        """Tells the path finder what the result of our htlc over route tells about the liquidity of its
        channels, and saves it with what we learned before from our htlcs."""
        path_finder.update_liquidity_hints(route, amount_msat, failing_channel=failing_channel)
        try:
            our_hints = self._get_our_liquidity_hints()
            our_hints.update_from_route(route, amount_msat, failing_channel=failing_channel)
            data = json.dumps(our_hints.export_state(), separators=(',', ':'))
        except Exception:  # the result of the htlc must still be handled
            self.logger.exception("could not save the liquidity hints")
            return
        # written to disk with the state of the channel, the next time it changes
        self.db.put(self.LIQUIDITY_HINTS_DB_KEY, data)

    def forget_saved_liquidity_hints(self) -> None:
        self._our_liquidity_hints = LiquidityHintMgr()
        self.db.put(self.LIQUIDITY_HINTS_DB_KEY, None)
        self.wallet.save_db()

    WAIT_FOR_CHAIN_TIP_TIMEOUT = 15  # seconds

    async def _wait_for_chain_tip(self) -> None:
        """The cltv_expiry of our htlcs is counted from our chain tip. Right after the wallet got opened,
        the headers of the blocks mined meanwhile might still be on their way, and a destination that
        has seen those blocks would reject the htlcs as expiring too soon. So we wait for them a bit,
        and while we are not connected to a server, which would tell us about them, for that too."""
        network = self.network
        deadline = time.monotonic() + self.WAIT_FOR_CHAIN_TIP_TIMEOUT
        waited = False
        while True:
            server_height = network.get_server_height()
            local_height = network.get_local_height()
            if server_height and local_height >= server_height:
                if waited:
                    self.logger.info(f"waited for the chain tip: {local_height}")
                return
            if time.monotonic() >= deadline:
                self.logger.info(
                    f"paying, although our chain tip might be behind: {local_height=}, {server_height=}")
                return
            waited = True
            await asyncio.sleep(0.5)

    @_log_exceptions_but_giving_up
    async def pay_to_node(
            self, *,
            node_pubkey: bytes,
            payment_hash: bytes,
            payment_secret: bytes,
            amount_to_pay: int,  # in msat
            min_final_cltv_delta: int,
            r_tags,
            invoice_features: int,
            attempts: int | None = None,
            full_path: LNPaymentPath = None,
            fwd_trampoline_onion: OnionPacket = None,
            budget: PaymentFeeBudget,
            channels: Optional[Sequence[Channel]] = None,
            fw_payment_key: str | None = None,  # for forwarding
            routing_info: Optional['BlindedRoutingInfo'] = None,  # a blinded (BOLT12) payment
    ) -> None:
        """
        Can raise PaymentFailure, ChannelDBNotLoaded,
        or OnionRoutingFailure (if forwarding trampoline).
        """

        assert budget
        assert budget.fee_msat >= 0, budget
        assert budget.cltv >= 0, budget

        payment_key = payment_hash + (routing_info.id if routing_info is not None else payment_secret)
        assert payment_key not in self._paysessions
        self._paysessions[payment_key] = paysession = PaySession(
            payment_hash=payment_hash,
            payment_secret=payment_secret,
            initial_trampoline_fee_level=self.config.INITIAL_TRAMPOLINE_FEE_LEVEL,
            invoice_features=invoice_features,
            r_tags=r_tags,
            min_final_cltv_delta=min_final_cltv_delta,
            amount_to_pay=amount_to_pay,
            invoice_pubkey=node_pubkey,
            uses_trampoline=self.uses_trampoline(),
            routing_info=routing_info,
        )
        self.logs[payment_hash.hex()] = log = []  # TODO incl payment_secret in key (re trampoline forwarding)

        paysession.logger.info(
            f"pay_to_node starting session for RHASH={payment_hash.hex()}. "
            f"using_trampoline={self.uses_trampoline()}. "
            f"invoice_features={paysession.invoice_features.get_names()}. "
            f"r_tags={BOLT11Addr.format_bolt11_routing_info_as_human_readable(r_tags)}. "
            f"{'blinded paths=' + str(len(routing_info.paths)) + '. ' if routing_info is not None else ''}"
            f"{amount_to_pay=} msat. {budget=}")
        if not self.uses_trampoline():
            self.logger.info(self._gossip_status_for_log())

        # Platurum (BR-440, BR-272; track own-refusal-440, plan v2): in a payment of our own, a part that we ourselves
        # refuse to add to our channel (Channel._assert_can_add_htlc and the checks before it: not enough balance, the
        # in-flight value limit, the slot count, a channel that cannot add right now, ...) is a failed PART, not the end of
        # the payment: the other parts of the split still go, and what was refused is split again. Not when forwarding
        # (fw_payment_key) nor with trampoline: those keep ending at the refusal.
        own_refusals_are_parts = fw_payment_key is None and not paysession.uses_trampoline
        refused_before = False  # a part of this session was refused by us
        extra_split_spent = False  # the one more split after a round whose every part was refused, nothing in flight
        inflight_split_spent = False  # the same, with parts in flight (BR-447)
        # Platurum (BR-476/BR-442, track pay-honest-end, plan v2 D2 + check E5): a session of our own payment (not
        # forwarding, not trampoline) keeps the reason it ends with, in words, for the user
        own_payment = fw_payment_key is None and fwd_trampoline_onion is None and not paysession.uses_trampoline
        ending_htlc = None  # type: Optional[HtlcLog]  # the htlc whose handling ended the payment
        gave_up = False  # the attempts or the time of the payment used up
        told_going_on = False  # (pay-ceiling D2) the search past PAYMENT_TIMEOUT with parts in flight was logged
        # Platurum (BR-780 + BR-734, track pay-persist): an own payment, whose attempts and path the caller did not choose,
        # goes on after the recipient gave a part back, while other parts are in flight (D1, D2), stops sending once a part
        # brought the preimage (D3), and does not count a wait over a broken connection as search (D4)
        persists = own_payment and attempts is None and full_path is None
        last_return = 0.0  # when the last such part came back (time.monotonic)
        broken_connection_s = 0.0  # of the payment's age, what went to waits during which our partner's connection changed
        broken_partner = None  # type: Optional[bytes]  # the last such partner
        partner_away_s = 0.0  # of broken_connection_s, how long the partner was really away. For the words only
        preimage_public_before = False  # set whenever a round starts with nothing in flight

        def age() -> float:
            return time.time() - paysession.start_time

        def preimage_learnt() -> bool:
            """(pay-persist D3) a part in flight brought the preimage, maybe not irrevocably yet (our partner may withhold
            its commitment): nothing more is sent, the answers are collected. Not when the preimage was public already
            when the round started with nothing in flight: before the session, or from a part that was failed after all
            (after a reconnection): nothing was paid for it then, and no answer that ends the payment has to come."""
            return (persists and not preimage_public_before and paysession.number_htlcs_inflight >= 1
                    and self.is_preimage_public(payment_hash))

        def is_connection_to_blame() -> bool:
            """(BR-734) asked when the payment has failed. It gave up at its last bound, and with our partner away it had not had
            more than PAYMENT_TIMEOUT to search in; or the rest had no way to go, as the partner is away, which it was most of the
            time"""
            if broken_partner is None or paysession.unsent_cause == _UNSENT_FEE_BUDGET:
                return False
            if gave_up:
                return age() - partner_away_s <= self.PAYMENT_TIMEOUT
            return (paysession.unsent_cause is not None and partner_away_s * 2 > age()
                    and self.lnpeermgr.get_peer_by_pubkey(broken_partner) is None)

        async def collect(htlc_log: HtlcLog) -> None:
            """a resolved htlc of the session: into the log, then handled (may end the payment: raises)"""
            nonlocal ending_htlc, last_return
            log.append(htlc_log)
            n_returned = len(paysession.returned_parts)
            try:
                await self._process_htlc_log(
                    paysession=paysession, htlc_log=htlc_log, is_forwarding_trampoline=bool(fwd_trampoline_onion),
                    is_forwarding=fw_payment_key is not None, keep_returned_parts=persists)
            except PaymentFailure:
                ending_htlc = htlc_log
                raise
            if len(paysession.returned_parts) > n_returned:
                last_return = time.monotonic()

        async def wait_for_the_other_parts() -> None:
            """(pay-persist D1) after every collection: if the recipient gave a part back, wait for the others, at most
            PARTS_BACK_WAIT after the last one it gave back and not past the last bound of the payment. Nothing in flight
            then, or that bound reached: the payment ends, as at the recipient's MPP timeout before (raises). Else what
            came back is to be sent again: the next round."""
            nonlocal ending_htlc
            if not paysession.returned_parts:
                return
            self._set_waiting_for_parts(paysession, True)
            while paysession.number_htlcs_inflight >= 1:
                # (what is back already first: the loop is left only with nothing uncollected)
                htlc_log = paysession.take_resolved_htlc_nowait()
                if htlc_log is None:
                    left = min(last_return + self.PARTS_BACK_WAIT - time.monotonic(),
                               self.PAYMENT_TIMEOUT_PARTS_IN_FLIGHT - age())
                    if left <= 0:
                        break
                    try:
                        htlc_log = await util.wait_for2(paysession.wait_for_one_htlc_to_resolve(), timeout=left)
                    except asyncio.TimeoutError:
                        continue
                await collect(htlc_log)
            self._set_waiting_for_parts(paysession, False)
            if paysession.number_htlcs_inflight < 1 or age() >= self.PAYMENT_TIMEOUT_PARTS_IN_FLIGHT:
                ending_htlc = paysession.returned_parts[-1]
                raise PaymentFailure(ending_htlc.failure_msg.code_name())
            paysession.logger.info(
                f"pay_to_node: the recipient gave back {len(paysession.returned_parts)} part(s), "
                f"{paysession.number_htlcs_inflight} still in flight: going on")

        # when encountering trampoline forwarding difficulties in the legacy case, we
        # sometimes need to fall back to a single trampoline forwarder, at the expense
        # of privacy
        try:
            while True:
                added = 0  # parts of this round added to a channel
                last_refusal = None  # type: Optional[PaymentFailure]  # what we refused last in this round
                drained_to_empty = False  # this round's collection without waiting (BR-461) took the last part in flight
                if paysession.number_htlcs_inflight < 1:
                    preimage_public_before = self.is_preimage_public(payment_hash)
                if (amount_to_send := paysession.get_outstanding_amount_to_send()) > 0 and not preimage_learnt():
                    returned_parts, paysession.returned_parts = paysession.returned_parts, []
                    if own_payment:
                        # Platurum (BR-483, track pay-ceiling D3): the budget less the fees of the parts in flight,
                        # as if they all arrive; a part that came back gave its fee back
                        remaining_fee_budget_msat = max(0, budget.fee_msat - paysession.fee_msat_inflight)
                    else:
                        remaining_fee_budget_msat = (budget.fee_msat * amount_to_send) // amount_to_pay
                    # splitting the amount of the payment between our channels requires the correct
                    # available channel balance. to prevent concurrent splitting attempts from
                    # using stale channel balances for the split calculation a lock needs to be
                    # taken until the htlcs are added to the channel so the next splitting attempt
                    # acts on a correct channel balance.
                    async with self._channel_sending_capacity_lock:
                        # 1. create a set of routes for remaining amount.
                        # note: path-finding runs in a separate thread so that we don't block the asyncio loop
                        # graph updates might occur during the computation
                        # (pay-persist D2) what the recipient gave back goes first, by the way that carried it
                        create_routes = (
                            partial(self._create_routes_returned_parts_first, returned_parts=returned_parts)
                            if returned_parts else self.create_routes_for_payment)
                        routes = create_routes(
                            paysession=paysession,
                            amount_msat=amount_to_send,
                            full_path=full_path,
                            fwd_trampoline_onion=fwd_trampoline_onion,
                            channels=channels,
                            budget=budget._replace(fee_msat=remaining_fee_budget_msat),
                            we_are_forwarding=fw_payment_key is not None,
                        )
                        # 2. send htlcs
                        try:
                            async for sent_htlc_info, cltv_delta, trampoline_onion in routes:
                                if preimage_learnt():
                                    paysession.logger.info("pay_to_node: the preimage is known: nothing more is sent")
                                    break
                                if own_payment and (sent_htlc_info.amount_receiver_msat
                                                    > paysession.get_outstanding_amount_to_send()):
                                    # (pay-persist, the invariant) checked before the part leaves, not only after
                                    raise Exception(f"a part of {sent_htlc_info.amount_receiver_msat} msat is more than "
                                                    f"what is left to send")
                                chan = self.get_channel_by_short_id(sent_htlc_info.route[0].short_channel_id)
                                next_htlc_id = chan.hm.get_next_htlc_id(LOCAL) if chan else None
                                try:
                                    await self.pay_to_route(
                                        paysession=paysession,
                                        sent_htlc_info=sent_htlc_info,
                                        min_final_cltv_delta=cltv_delta,
                                        trampoline_onion=trampoline_onion,
                                        fw_payment_key=fw_payment_key,
                                    )
                                except PaymentFailure as e:
                                    # a refusal adds nothing; if an htlc was added after all, it is in the channel
                                    # without being counted by the session: splitting its amount again could pay it twice
                                    if (not own_refusals_are_parts or chan is None
                                            or chan.hm.get_next_htlc_id(LOCAL) != next_htlc_id):
                                        raise
                                    paysession.logger.info(
                                        f"pay_to_node: part over {chan.get_id_for_log()} not added: {e!r}")
                                    last_refusal = e
                                    refused_before = True
                                    continue
                                added += 1
                        except (NoPathFound, FeeBudgetExceeded) as e:
                            # (pay-honest-end D2) why the rest is not sent; our own refusal in this round, or before
                            # in the same streak, stays the cause. Parts really unresolved: a failure already back but
                            # not collected yet is not in flight (plan v2, the PART/WHOLE note)
                            unresolved = paysession.number_htlcs_inflight - paysession.sent_htlcs_q.qsize()
                            if last_refusal is not None:
                                paysession.unsent_cause = _UNSENT_OWN
                            elif paysession.unsent_cause != _UNSENT_OWN:
                                paysession.unsent_cause = (
                                    _UNSENT_FEE_BUDGET if isinstance(e, FeeBudgetExceeded)
                                    else _UNSENT_NO_ROUTE_PART if unresolved >= 1 else _UNSENT_NO_ROUTE_WHOLE)
                            # what we refused may fit once a part in flight comes back: we wait for it below (not
                            # here, holding the lock); without a refusal before, or with nothing in flight, as before
                            if not (own_refusals_are_parts and refused_before and paysession.number_htlcs_inflight >= 1):
                                if unresolved >= 1:
                                    # (BR-476, plan v2 D1) the end at once: the parts in flight resolve on their own,
                                    # the invoice stays in flight until they have, and the reason is kept meanwhile
                                    paysession.logger.info(
                                        f"pay_to_node: {e!r} for the rest: ending, {unresolved} part(s) in flight "
                                        f"resolve on their own")
                                raise
                            paysession.logger.info(f"pay_to_node: {e!r} after a refused part: waiting for the parts in flight")
                    # invoice_status is triggered in self.set_invoice_status when it actually changes.
                    # It is also triggered here to update progress for a lightning payment in the GUI
                    # (e.g. attempt counter)
                    util.trigger_callback('invoice_status', self.wallet, payment_hash.hex(), PR_INFLIGHT)
                    # (pay-honest-end D2) a round that left part of the amount unsent after our own refusal: that is the
                    # cause; a round that left nothing to send ends the streak
                    if paysession.get_outstanding_amount_to_send() <= 0:
                        paysession.unsent_cause = None
                    elif last_refusal is not None:
                        paysession.unsent_cause = _UNSENT_OWN
                if last_refusal is not None:
                    if added:
                        continue  # the added parts changed what our channels can send: split the rest again at once
                    if paysession.number_htlcs_inflight < 1:
                        if extra_split_spent:
                            raise last_refusal
                        extra_split_spent = True
                        # once per payment, one more split. It leaves out a channel whose peer is not connected
                        # (is_active), and its path finding one that cannot add now (can_pay); a direct route has no
                        # can_pay, and a refusal of the route's shape (too long, expiry too far) does not depend on the
                        # channel: those can be met again, and a second round refused whole then ends at the raise above
                        continue
                    # Platurum (BR-447, track own-refusal-447): with parts in flight, once per payment as well, one more
                    # split of the rest at once: the receiver holds those parts only until its MPP timeout, and another
                    # channel may carry the rest. Path finding leaves out what cannot add now, as above; a second round
                    # refused whole with parts in flight waits for them (below)
                    if not inflight_split_spent:
                        # (BR-461, track drain-before-resplit-461) but first what has already come back is collected,
                        # without waiting: the receiver's MPP timeout, with nothing else of ours in flight, ends the
                        # payment here, before a part goes to it (with something in flight: pay-persist D1), and the split
                        # knows what the other failures taught. If parts are still in flight then, the split is made; if
                        # none is, the payment goes on as after the collection below
                        while (htlc_log := paysession.take_resolved_htlc_nowait()) is not None:
                            await collect(htlc_log)
                        await wait_for_the_other_parts()
                        if paysession.number_htlcs_inflight >= 1:
                            inflight_split_spent = True
                            continue
                        drained_to_empty = True
                # 3. await a queue, collect resolved htlcs. Not in a round whose collection above took the last part in
                # flight: nothing would come (the attempts check below follows, as after this collection)
                if not drained_to_empty:
                    # (pay-honest-end D4, check E15) a wait with part of the amount unsent — after no route following
                    # our refusal (R3), or after a second round refused whole with parts in flight — is told to the
                    # GUI while it lasts; a wait with everything sent is the ordinary one
                    waits_with_unsent = own_refusals_are_parts and paysession.get_outstanding_amount_to_send() > 0
                    if waits_with_unsent:
                        self._set_waiting_for_parts(paysession, True)
                    peers_before = {node_id: weakref.ref(peer) for node_id, peer in self.lnpeermgr.peers.items()}
                    age_before = age()
                    htlc_log = await paysession.wait_for_one_htlc_to_resolve()
                    if persists and htlc_log.route:
                        # Platurum (BR-734, track pay-persist D4): the connection to the partner that carried this part
                        # was replaced meanwhile (or missing): its answer could not come, and the whole wait, with the
                        # silence before the break was noticed, is no time of search
                        partner = htlc_log.route[0].end_node
                        peer_before = peers_before[partner]() if partner in peers_before else None
                        if peer_before is None or peer_before is not self.lnpeermgr.get_peer_by_pubkey(partner):
                            broken_connection_s += age() - age_before
                            broken_partner = partner
                            partner_away_s += self.lnpeermgr.time_away(partner, paysession.start_time + age_before)
                            paysession.logger.info(
                                f"pay_to_node: the connection to our partner broke during the wait: "
                                f"{broken_connection_s:.0f} s so far do not count as search, "
                                f"it was away for {partner_away_s:.0f} s")
                    if waits_with_unsent:
                        self._set_waiting_for_parts(paysession, False)
                    while True:
                        await collect(htlc_log)
                        if paysession.number_htlcs_inflight < 1:
                            break
                        # wait a bit, more failures might come
                        try:
                            htlc_log = await util.wait_for2(
                                paysession.wait_for_one_htlc_to_resolve(),
                                timeout=paysession.TIMEOUT_WAIT_FOR_NEXT_RESOLVED_HTLC)
                        except asyncio.TimeoutError:
                            break
                    await wait_for_the_other_parts()

                # max attempts or timeout
                if attempts is not None:
                    out_of_time = len(log) >= attempts
                else:
                    elapsed = age()
                    # (pay-persist D4: the time of search; the last bound counts all of it)
                    out_of_time = (elapsed - broken_connection_s > self.PAYMENT_TIMEOUT
                                   or persists and elapsed > self.PAYMENT_TIMEOUT_PARTS_IN_FLIGHT)
                    # Platurum (BR-502, track pay-ceiling D2): an own payment with parts really unresolved goes on,
                    # up to PAYMENT_TIMEOUT_PARTS_IN_FLIGHT: the recipient may hold them for the rest
                    unresolved = paysession.number_htlcs_inflight - paysession.sent_htlcs_q.qsize()
                    if (out_of_time and own_payment and unresolved >= 1
                            and elapsed <= self.PAYMENT_TIMEOUT_PARTS_IN_FLIGHT):
                        out_of_time = False
                        if not told_going_on:
                            told_going_on = True
                            paysession.logger.info(
                                f"pay_to_node: past {self.PAYMENT_TIMEOUT} s with {unresolved} part(s) in flight: "
                                f"going on, at most until {self.PAYMENT_TIMEOUT_PARTS_IN_FLIGHT} s")
                if out_of_time:
                    gave_up = True
                    # (pay-ceiling D4) the normal end of a failed payment: told here, at INFO, without a traceback
                    paysession.logger.info(f"pay_to_node: Giving up after {len(log)} attempts")
                    raise PaymentGaveUp('Giving up after %d attempts' % len(log))
        except PaymentSuccess:
            pass
        except PaymentFailure as e:
            if isinstance(e, BlindedPathsExhausted) and fw_payment_key is None and fwd_trampoline_onion is None:
                # Platurum (BR-615, A4; plan check N10): told to pay_bolt12_offer, which takes it after pay_invoice. A
                # payment of ours, with trampoline too (F9 lets a BOLT12 payment use it; fix round 1, B-F1)
                self._bolt12_exhausted.add(payment_hash)
                if paysession.uses_trampoline:
                    # no reason is chosen below with trampoline: the one the owner's order ends with, as without it
                    self._payment_failure_reasons[payment_hash] = str(RecipientUnavailable())
            if own_payment:
                # (pay-honest-end D2) chosen once, here; the parts still in flight do not change it
                reason = self._payment_end_reason(
                    paysession, e, ending_htlc=ending_htlc, gave_up=gave_up, weak_connection=is_connection_to_blame())
                self._payment_failure_reasons[payment_hash] = reason
                paysession.logger.info(f"pay_to_node: the payment failed: {reason}")
            raise
        finally:
            if paysession.waiting_for_parts:
                self._set_waiting_for_parts(paysession, False)
            paysession.is_active = False
            if paysession.can_be_deleted():
                self._paysessions.pop(payment_key)
            paysession.logger.info(f"pay_to_node ending session for RHASH={payment_hash.hex()}")

    async def _process_htlc_log(
        self,
        *,
        paysession: PaySession,
        htlc_log: HtlcLog,
        is_forwarding_trampoline: bool,
        is_forwarding: bool = False,  # this pay session forwards a payment (also legacy trampoline: no onion then)
        keep_returned_parts: bool = False,  # the recipient's MPP timeout for a part does not raise (pay-persist D1)
    ) -> None:
        """Handle a single just-resolved HTLC, as part of a payment-session.

        Can raise PaymentFailure, PaymentSuccess,
        or OnionRoutingFailure (if forwarding trampoline).
        """
        if htlc_log.success:
            if htlc_log.route:
                self.logger.info(f"htlc succeeded. route: {self._route_to_str_for_log(htlc_log.route, with_source=False)}")
            raise PaymentSuccess()
        # htlc failed
        # if we get a tmp channel failure, it might work to split the amount and try more routes
        # if we get a channel update, we might retry the same route and amount
        route = htlc_log.route
        sender_idx = htlc_log.sender_idx
        failure_msg = htlc_log.failure_msg
        if htlc_log.blinded_path is not None and len(htlc_log.blinded_path.path.path) >= 2:
            # Platurum (BR-615, F5, the owner's order BR-605): a failure inside the blinded part of a path of two nodes
            # or more makes us stop using this path, and the payment goes on (another path, then a new invoice): the
            # introduction node answers it with invalid_onion_blinding; the nodes behind it cannot be read (sender_idx
            # None); a malformed answer from our peer counts when our peer is the introduction node. On a path of one
            # node the introduction node is the recipient: its answer ends the payment, below. Failures before the
            # introduction node concern our route to it, below.
            in_blinded_part = (
                (sender_idx == len(route) - 1 and failure_msg.code == OnionFailureCode.INVALID_ONION_BLINDING)
                or (sender_idx is None and htlc_log.error_bytes is not None)
                or (sender_idx is None and htlc_log.error_bytes is None and len(route) == 1))
            if in_blinded_part:
                paysession.record_failed_blinded_path(htlc_log.blinded_path_idx)
                paysession.blinded_errors += 1
                return
        if sender_idx is None:
            raise PaymentFailure(failure_msg.code_name())
        erring_node_id = route[sender_idx].node_id
        code, data = failure_msg.code, failure_msg.data
        self.logger.info(f"UPDATE_FAIL_HTLC. code={repr(code)}. "
                         f"decoded_data={failure_msg.decode_data()}. data={data.hex()!r}")
        self.logger.info(f"error reported by {erring_node_id.hex()}")
        if not self.uses_trampoline():  # note: with trampoline, sender_idx is about the trampoline route
            failing_edge = sender_idx + 1
            where = (f"at edge {failing_edge + 1} of {len(route)} (channel {_scid_for_log(route[failing_edge])})"
                     if failing_edge < len(route) else "at the destination")
            self.logger.info(f"htlc failed {where}. route: {self._route_to_str_for_log(route, with_source=False)}")
        if code == OnionFailureCode.MPP_TIMEOUT:
            # Platurum (BR-780, track pay-persist D1): the recipient held this part for the rest of the amount and gave it
            # back by its own time: pay_to_node decides, when it knows about the other parts. Only the recipient itself:
            # the last node of our route, which on a blinded path of two nodes or more is the introduction node
            is_from_recipient = sender_idx == len(route) - 1 and (
                htlc_log.blinded_path is None or len(htlc_log.blinded_path.path.path) == 1)
            if keep_returned_parts and is_from_recipient:
                paysession.returned_parts.append(htlc_log)
                return
            raise PaymentFailure(failure_msg.code_name())
        # errors returned by the next trampoline.
        if is_forwarding_trampoline and code in [
                OnionFailureCode.TRAMPOLINE_FEE_INSUFFICIENT,
                OnionFailureCode.TRAMPOLINE_EXPIRY_TOO_SOON]:
            raise failure_msg
        # trampoline
        if self.uses_trampoline():
            paysession.handle_failed_trampoline_htlc(
                node_id=erring_node_id,
                htlc_log=htlc_log,
                failure_msg=failure_msg)
        else:
            if not is_forwarding and self._failed_at_only_way_in(paysession=paysession, htlc_log=htlc_log):
                # Platurum (BR-394): parts would all go through the same channel, and nothing of this failure is
                # remembered (neither liquidity hint, nor blacklist, nor channel update): the next payment tries again
                self.logger.info("htlc failed at the recipient's only way in: the payment ends, nothing is recorded")
                raise RecipientUnavailable()
            if not is_forwarding and code == OnionFailureCode.TEMPORARY_CHANNEL_FAILURE:
                # (dry-partner) counted here: record_failed_direction leaves out the channels into the destination
                paysession.count_failure_for_liquidity()
                # (pay-ceiling D1) the direction the erring node could not forward to, for the rest of this payment
                paysession.record_failed_direction(
                    route=route, sender_idx=sender_idx,
                    amount_msat=htlc_log.amount_msat + _blinded_fee_msat(htlc_log.blinded_path, htlc_log.amount_msat))
                paysession.record_failure_at_or_after_partner(
                    route=route, sender_idx=sender_idx, amount_msat=htlc_log.amount_msat)
            self.handle_error_code_from_failed_htlc(
                route=route, sender_idx=sender_idx, failure_msg=failure_msg,
                amount_msat=htlc_log.amount_msat + _blinded_fee_msat(htlc_log.blinded_path, htlc_log.amount_msat),
                paysession=None if is_forwarding or paysession.path_is_given else paysession)

    # the answers of the last node before the recipient when it cannot forward to it: offline, the channel disabled
    # (eclair), the channel or the peer unknown to it now
    _ONLY_WAY_IN_FAILURE_CODES = (
        OnionFailureCode.TEMPORARY_CHANNEL_FAILURE,
        OnionFailureCode.CHANNEL_DISABLED,
        OnionFailureCode.UNKNOWN_NEXT_PEER,
    )

    def _failed_at_only_way_in(self, *, paysession: PaySession, htlc_log: HtlcLog) -> bool:
        """Platurum (BR-394, plan hint-fail-394 D1): whether the htlc failed on the recipient's only way in: the private
        channel of the one route hint of the invoice, the recipient having no channel in our map of the network and none
        with us. Splitting the payment into parts does not help then, as all of them would have to pass that channel.
        Not when the failure says that the channel takes less per htlc (then parts do help), nor while the map loads."""
        route, sender_idx, failure_msg = htlc_log.route, htlc_log.sender_idx, htlc_log.failure_msg
        if failure_msg.code not in self._ONLY_WAY_IN_FAILURE_CODES:
            return False
        if sender_idx + 1 >= len(route):
            return False  # the recipient's own answer
        edge = route[sender_idx + 1]  # the channel that failed
        if edge.end_node != paysession.invoice_pubkey:
            return False
        last_edges = {(bytes(path[-1][0]), bytes(path[-1][1])) for path in paysession.r_tags if path}
        if last_edges != {(edge.start_node, bytes(edge.onion_short_channel_id or edge.short_channel_id))}:
            return False
        if any(chan.node_id == paysession.invoice_pubkey and not chan.is_closed() for chan in self.channels.values()):
            return False
        if failure_msg.code == OnionFailureCode.TEMPORARY_CHANNEL_FAILURE:
            data = failure_msg.data
            update_len = int.from_bytes(data[0:2], byteorder="big")
            payload = self._decode_channel_update_msg(data[2:2 + update_len]) if update_len else None
            htlc_maximum_msat = payload.get('htlc_maximum_msat') if payload else None
            if htlc_maximum_msat is not None and htlc_maximum_msat < htlc_log.amount_msat:
                return False
        try:
            if self.channel_db.get_channels_for_node(paysession.invoice_pubkey):
                return False  # the recipient is in our map: it has other ways in
        except ChannelDBNotLoaded:
            return False
        return True

    async def pay_to_route(
            self, *,
            paysession: PaySession,
            sent_htlc_info: SentHtlcInfo,
            min_final_cltv_delta: int,
            trampoline_onion: Optional[OnionPacket] = None,
            fw_payment_key: str | None = None,
    ) -> None:
        """Sends a single HTLC."""
        shi = sent_htlc_info
        del sent_htlc_info  # just renamed
        short_channel_id = shi.route[0].short_channel_id
        chan = self.get_channel_by_short_id(short_channel_id)
        assert chan, ShortChannelID(short_channel_id)
        peer = self.lnpeermgr.get_peer_by_pubkey(shi.route[0].node_id)
        if not peer:
            raise PaymentFailure('Dropped peer')
        await peer.initialized
        htlc = peer.pay(
            route=shi.route,
            chan=chan,
            amount_msat=shi.amount_msat,
            total_msat=shi.bucket_msat,
            payment_hash=paysession.payment_hash,
            min_final_cltv_delta=min_final_cltv_delta,
            payment_secret=shi.payment_secret_bucket,
            blinded_path_info=shi.blinded_path,
            trampoline_onion=trampoline_onion)

        key = (paysession.payment_hash, short_channel_id, htlc.htlc_id)
        self.sent_htlcs_info[key] = shi
        paysession.add_new_htlc(shi)
        if fw_payment_key:
            htlc_key = serialize_htlc_key(short_channel_id, htlc.htlc_id)
            self.logger.info(f'adding active forwarding {fw_payment_key}')
            self.active_forwardings[fw_payment_key].append(htlc_key)
        if self.network.path_finder:
            # add inflight htlcs to liquidity hints; removed again in htlc_fulfilled/htlc_failed
            self.network.path_finder.update_num_inflight_htlcs(shi.route, add_htlcs=True)
        try:
            # note: with trampoline, the fees of the trampolines are included in the amount
            fee_msat = shi.amount_msat - shi.amount_receiver_msat + _htlc_fee_msat(
                shi.route, shi.amount_msat, shi.blinded_path)
            self.logger.info(
                f"sent htlc {htlc.htlc_id} over {chan.get_id_for_log()}: amount={shi.amount_receiver_msat} msat, "
                f"fee={fee_msat} msat. route: {self._route_to_str_for_log(shi.route)}")
        except Exception:  # logging must not break the payment
            self.logger.exception('failed to log the route')
        util.trigger_callback('htlc_added', chan, htlc, SENT)

    def _gossip_status_for_log(self) -> str:
        db = self.channel_db
        # note: the db is being written without lock while it loads, so we must not iterate it then
        newest_policy_age = _age_for_log(db.get_latest_policy_timestamp()) if db.data_loaded.is_set() else 'loading'
        return (
            f"gossip_db status. sync progress: {self.network.lngossip.get_sync_progress_estimate()}. "
            f"num_nodes={db.num_nodes}, num_channels={db.num_channels}, num_policies={db.num_policies}, "
            f"newest_policy_age={newest_policy_age}.")

    def _route_to_str_for_log(self, route: LNPaymentRoute, *, with_source: bool = True) -> str:
        """Describes a route in one line: for every channel the fee and cltv delta we used, and where
        they came from (the age of the channel_update in our gossip db, or the route hint).
        The source is only meaningful when the route was just created: the db might have changed since.
        """
        now = int(time.time())
        parts = []
        for edge in route:
            if not with_source:
                source = ''
            elif edge.start_node == self.node_keypair.pubkey:
                source = 'own channel'
            elif self.channel_db is None:
                source = ''
            else:
                policy = self.channel_db.get_policy_for_node(_scid_for_log(edge), edge.start_node)
                if policy is None or not policy.timestamp:
                    source = 'route hint'
                elif (policy.fee_base_msat, policy.fee_proportional_millionths, policy.cltv_delta) \
                        != (edge.fee_base_msat, edge.fee_proportional_millionths, edge.cltv_delta):
                    source = f'route used an older update, db has one {_age_for_log(policy.timestamp, now=now)} old'
                else:
                    source = f'update {_age_for_log(policy.timestamp, now=now)} old'
            parts.append(
                f"{edge.start_node.hex()[:10]} -[{_scid_for_log(edge)} "
                f"{edge.fee_base_msat}+{edge.fee_proportional_millionths}ppm cltv {edge.cltv_delta}"
                + (f", way in {edge.inbound_fee_base_msat}+{edge.inbound_fee_proportional_millionths}ppm"
                   if edge.inbound_fee_base_msat or edge.inbound_fee_proportional_millionths else "")
                + (f", {source}" if source else "") + "]->")
        parts.append(route[-1].end_node.hex()[:10] if route else '')
        return ' '.join(parts)

    def handle_error_code_from_failed_htlc(
            self,
            *,
            route: LNPaymentRoute,
            sender_idx: int,
            failure_msg: OnionRoutingFailure,
            amount_msat: int,
            paysession: Optional[PaySession] = None,  # of our own payment: remembers a refused way in (BR-699)
    ) -> None:

        assert self.channel_db  # cannot be in trampoline mode
        path_finder = self._path_finder()
        assert path_finder

        code, data = failure_msg.code, failure_msg.data
        # TODO can we use lnmsg.OnionWireSerializer here?
        # TODO update onion_wire.csv
        # handle some specific error codes
        failure_codes = {
            OnionFailureCode.TEMPORARY_CHANNEL_FAILURE: 0,
            OnionFailureCode.AMOUNT_BELOW_MINIMUM: 8,
            OnionFailureCode.FEE_INSUFFICIENT: 8,
            OnionFailureCode.INCORRECT_CLTV_EXPIRY: 4,
            OnionFailureCode.EXPIRY_TOO_SOON: 0,
            OnionFailureCode.CHANNEL_DISABLED: 2,
        }
        try:
            failing_channel = route[sender_idx + 1].short_channel_id
            # the channel_update names the scid of the onion
            update_scid = route[sender_idx + 1].onion_short_channel_id or failing_channel
        except IndexError:
            raise PaymentFailure(f'payment destination reported error: {failure_msg.code_name()}') from None
        # the nodes up to the one that returned the error are online
        path_finder.report_nodes_online([edge.start_node for edge in route[1:sender_idx + 2]])

        way_in_refused = False
        # Platurum (BR-699, fix round 1): the fee found insufficient had the node's discount for the way in taken off
        discount_taken = (
            code == OnionFailureCode.FEE_INSUFFICIENT
            and self._was_discount_taken(route=route, sender_idx=sender_idx, amount_msat=amount_msat))
        # handle failure codes that may include a channel update
        if code in failure_codes:
            offset = failure_codes[code]
            channel_update_len = int.from_bytes(data[offset:offset+2], byteorder="big")
            channel_update_as_received = data[offset+2: offset+2+channel_update_len]
            if channel_update_len == 0:
                # the channel_update became optional
                # https://github.com/lightning/bolts/blob/93b7ee031b50acd59967a105f1326176a37628f9/04-onion-routing.md?plain=1#L1384-L1389
                # without an update we cannot correct our local policy for the channel, so we avoid (blacklist) it,
                # except for liquidity failures, where the liquidity hint suffices to retry
                blacklist = code != OnionFailureCode.TEMPORARY_CHANNEL_FAILURE
                way_in_refused = discount_taken  # (no new price is stated: the one we know, in full, may do)
                if discount_taken:
                    self._disbelieve_discount(route[sender_idx])
            elif (payload := self._decode_channel_update_msg(channel_update_as_received)) is None:
                self.logger.info(f'could not decode channel_update for failed htlc: '
                                 f'{channel_update_as_received.hex()}')
                blacklist = True
            elif payload.get('short_channel_id') != update_scid:
                self.logger.info(f'short_channel_id in channel_update does not match our route')
                blacklist = True
            else:
                # (before the update is applied: that changes the payload, and may be what makes the prices equal)
                # Without a discount to blame, only for a way in between two other nodes, in a payment of ours: our own
                # channels are never given up for this, there the channel out is avoided.
                way_in_refused = (
                    code == OnionFailureCode.FEE_INSUFFICIENT
                    and (discount_taken or (paysession is not None and sender_idx >= 1))
                    and self._is_way_in_refused(payload, route=route, sender_idx=sender_idx))
                if way_in_refused and discount_taken:
                    # (before that as well: it may end all the discounts we have of the node, but not one it states only now)
                    self._disbelieve_discount(route[sender_idx])
                # apply the channel update or get blacklisted
                blacklist, handled = self._handle_chanupd_from_failed_htlc(
                    payload, route=route, sender_idx=sender_idx, failure_msg=failure_msg)
                assert blacklist or handled, "some action has to be taken on a failure with channel update"
            if way_in_refused:
                # Platurum (BR-699): the channel out was paid its price, less a discount if any: it is not to blame
                blacklist = False
                if not discount_taken:
                    paysession.record_refused_way_in(route=route, sender_idx=sender_idx)
            # we interpret a temporary channel failure as a liquidity issue
            # in the channel and update our liquidity hints accordingly
            if code == OnionFailureCode.TEMPORARY_CHANNEL_FAILURE:
                self._update_liquidity_hints(
                    path_finder,
                    route,
                    amount_msat,
                    failing_channel=ShortChannelID(failing_channel))
            # the node likely changed the fee or cltv delta of its parallel channels to the same node too
            if code in (OnionFailureCode.FEE_INSUFFICIENT, OnionFailureCode.INCORRECT_CLTV_EXPIRY) \
                    and not blacklist and not way_in_refused:
                edge = route[sender_idx + 1]
                path_finder.liquidity_hints.update_outdated_policy(
                    edge.start_node, edge.end_node,
                    policy=(edge.fee_base_msat, edge.fee_proportional_millionths, edge.cltv_delta))
        # for errors that never include a channel update
        else:
            blacklist = True
            next_node = route[sender_idx + 1].end_node
            if (code == OnionFailureCode.UNKNOWN_NEXT_PEER and next_node != self.node_keypair.pubkey
                    and self.lnpeermgr.get_peer_by_pubkey(next_node) is None):
                # if several nodes cannot forward to the next node, it is likely offline
                # (but not if it is us, or we are connected to it)
                path_finder.report_unknown_next_peer(route[sender_idx + 1].start_node, next_node)
        if blacklist:
            path_finder.add_edge_to_blacklist(short_channel_id=failing_channel)

    def _is_way_in_refused(self, payload: dict, *, route: LNPaymentRoute, sender_idx: int) -> bool:
        """Platurum (BR-699, track inbound-fee D5): whether a node that finds the fee insufficient must mean what it takes for
        the way in: the price for the channel out that it states with the refusal (its channel_update, for that channel) is
        not above the one we paid."""
        edge = route[sender_idx + 1]
        if (payload['fee_base_msat'] > edge.fee_base_msat
                or payload['fee_proportional_millionths'] > edge.fee_proportional_millionths):
            return False  # the price has risen: with the new one the same way may do
        try:
            # (add_channel_update does not check an update we already have, and takes the signer from the direction the
            # update itself states: one of the other end of the channel would pass)
            self.channel_db.verify_channel_update(payload, start_node=edge.start_node)
        except InvalidGossipMsg:
            return False
        return True

    @staticmethod
    def _was_discount_taken(*, route: LNPaymentRoute, sender_idx: int, amount_msat: int) -> bool:
        """Platurum (BR-699, fix round 1): whether the node at sender_idx was to get less than its outgoing fee, because of its
        record for the way in. Told by the amounts: the same record can be a discount for one and a surcharge for another."""
        forwarded_msat = amount_msat + _route_fee_msat(route[sender_idx + 1:], amount_msat)
        way_out = route[sender_idx + 1]
        return (way_out.fee_of_start_node(forwarded_msat, way_in=route[sender_idx])
                < way_out.fee_for_edge(forwarded_msat))

    def _disbelieve_discount(self, way_in: RouteEdge) -> None:
        """Platurum (BR-699, fix round 1): the node that way_in leads to does not give the discount of its record any more: from
        now on it gets its outgoing fee in full, in any payment. The way itself stays open. (At the second one that a node
        refuses, the rest of its discounts go too, see disbelieve_inbound_discount.)"""
        base, millionths = way_in.inbound_fee_base_msat, way_in.inbound_fee_proportional_millionths
        if self.channel_db.disbelieve_inbound_discount(
                way_in.onion_short_channel_id or way_in.short_channel_id, way_in.end_node, refused=(base, millionths),
                my_channels={chan.short_channel_id: chan for chan in self.channels.values()}):
            self.logger.info(f"{way_in.end_node.hex()} refused the fee less its discount for the way in over "
                             f"{_scid_for_log(way_in)}: {base}+{millionths}ppm is not believed until its next channel_update")

    def _handle_chanupd_from_failed_htlc(
        self, payload, *,
        route: LNPaymentRoute,
        sender_idx: int,
        failure_msg: OnionRoutingFailure,
    ) -> Tuple[bool, bool]:
        blacklist = False
        handled = False
        try:
            r = self.channel_db.add_channel_update(payload, verify=True)
        except InvalidGossipMsg:
            return True, False  # blacklist
        short_channel_id = ShortChannelID(payload['short_channel_id'])
        if r == UpdateStatus.GOOD:
            self.logger.info(f"applied channel update to {short_channel_id}")
            # TODO: add test for this
            # FIXME: this does not work for our own unannounced channels.
            for chan in self.channels.values():
                if chan.short_channel_id == short_channel_id:
                    chan.set_remote_update(payload)
            handled = True
        elif r == UpdateStatus.ORPHANED:
            # maybe it is a private channel (and data in invoice was outdated)
            self.logger.info(f"Could not find {short_channel_id}. maybe update is for private channel?")
            start_node_id = route[sender_idx].node_id
            cache_ttl = None
            if failure_msg.code == OnionFailureCode.CHANNEL_DISABLED:
                # eclair sends CHANNEL_DISABLED if its peer is offline. E.g. we might be trying to pay
                # a mobile phone with the app closed. So we cache this with a short TTL.
                cache_ttl = self.channel_db.PRIVATE_CHAN_UPD_CACHE_TTL_SHORT
            handled = self.channel_db.add_channel_update_for_private_channel(payload, start_node_id, cache_ttl=cache_ttl)
            if not handled and self._failed_route_used_outdated_policy(payload, route=route, sender_idx=sender_idx):
                handled = True
            blacklist = not handled
        elif r == UpdateStatus.EXPIRED:
            blacklist = True
        elif r in (UpdateStatus.DEPRECATED, UpdateStatus.UNCHANGED):
            # note: DEPRECATED is what we get for the common case of the error carrying
            #       the very same channel_update we already have in our db.
            self.logger.info(f'channel update is not more recent or did not change anything.')
            if failure_msg.code == OnionFailureCode.TEMPORARY_CHANNEL_FAILURE:
                # the sent htlc might have exceeded the channel's liquidity, no need to blacklist,
                # we record liquidity hints and can attempt again with a smaller htlc
                handled = True
            elif (r == UpdateStatus.DEPRECATED
                    and self._failed_route_used_outdated_policy(payload, route=route, sender_idx=sender_idx)):
                # we already know this update, e.g. from another part of the same payment
                handled = True
            else:
                blacklist = True
        else:
            raise Exception(f"unexpected chan upd UpdateStatus: {r}")
        return blacklist, handled

    def _failed_route_used_outdated_policy(
        self, payload: dict, *,
        route: LNPaymentRoute,
        sender_idx: int,
    ) -> bool:
        """Returns whether the channel_update of a failure is what we believe to be the current
        policy of the channel, but the route was created with different parameters.
        (if so, the next route will work with the policy we have now, no need to avoid the channel)
        """
        edge = route[sender_idx + 1]
        policy = self.channel_db.get_policy_for_node(
            edge.onion_short_channel_id or edge.short_channel_id, route[sender_idx].node_id)
        if policy is None:
            return False
        update_params = payload['fee_base_msat'], payload['fee_proportional_millionths'], payload['cltv_expiry_delta']
        policy_params = policy.fee_base_msat, policy.fee_proportional_millionths, policy.cltv_delta
        route_params = edge.fee_base_msat, edge.fee_proportional_millionths, edge.cltv_delta
        return update_params == policy_params and route_params != policy_params

    @classmethod
    def _decode_channel_update_msg(cls, chan_upd_msg: bytes) -> Optional[Dict[str, Any]]:
        channel_update_as_received = chan_upd_msg
        channel_update_typed = (258).to_bytes(length=2, byteorder="big") + channel_update_as_received
        # note: some nodes put channel updates in error msgs with the leading msg_type already there.
        #       we try decoding both ways here.
        try:
            message_type, payload = decode_msg(channel_update_typed)
            if payload['chain_hash'] != constants.net.rev_genesis_bytes(): raise Exception()
            payload['raw'] = channel_update_typed
            return payload
        except Exception:  # FIXME: too broad
            try:
                message_type, payload = decode_msg(channel_update_as_received)
                if payload['chain_hash'] != constants.net.rev_genesis_bytes(): raise Exception()
                payload['raw'] = channel_update_as_received
                return payload
            except Exception:
                return None

    def _check_bolt11_invoice(self, bolt11_invoice: str, *, amount_msat: int | None = None, max_min_final_cltv_delta=NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE) -> BOLT11Addr:
        """Parses and validates a bolt11 invoice str into a BOLT11Addr.
        Includes pre-payment checks external to the parser.
        """
        addr = decode_bolt11_invoice(bolt11_invoice)
        if addr.is_expired():
            raise InvoiceError(_("This invoice has expired"))
        # check amount
        if amount_msat:  # replace amt in invoice. main usecase is paying zero amt invoices
            existing_amt_msat = addr.get_amount_msat()
            if existing_amt_msat and amount_msat < existing_amt_msat:
                raise Exception("cannot pay lower amt than what is originally in LN invoice")
            addr.amount = Decimal(amount_msat) / COIN / 1000
        if addr.amount is None:
            raise InvoiceError(_("Missing amount"))
        # check cltv
        if addr.get_min_final_cltv_delta() > max_min_final_cltv_delta:
            raise InvoiceError("{}\n{}".format(
                _("Invoice wants us to risk locking funds for unreasonably long."),
                f"min_final_cltv_delta: {addr.get_min_final_cltv_delta()}"))
        # check features
        addr.validate_and_compare_features(self.features)
        return addr

    async def pay_bolt12_offer(
            self,
            bolt12_offer: BOLT12Offer,
            *,
            amount_msat: int,
            payer_note: Optional[str] = None,
            quantity: Optional[int] = None,
            direct_consent: Optional[Callable[[bytes, LNPeerAddr], Awaitable[bool]]] = None,
            direct_target: Optional[bytes] = None,
            budget: Optional[PaymentFeeBudget] = None,
            on_invoice: Optional[Callable[['Invoice'], None]] = None,
    ) -> Tuple[bool, List[HtlcLog]]:
        """Platurum (BR-615, plan v2 A4, the owner's order BR-605): pay a BOLT12 offer: request an invoice
        (request_bolt12_invoice, whose errors are raised as they are) and pay it (pay_invoice: one blinded path after
        another). When the invoice's paths are used up after a failure inside a blinded part: once every htlc of that
        invoice has resolved (paid: the payment succeeded), ONE new invoice is requested and paid; if that one cannot be
        requested, is refused by pay_invoice or is used up too, or the htlcs of the first do not resolve within
        PAYMENT_TIMEOUT, RecipientUnavailable. Otherwise as pay_invoice: (success, log). Never pays two invoices: the
        second is requested only when the first can no longer be paid. The invoices are not saved.
        payer_note is also the label of the payment (Platurum, BR-696), whichever invoice is paid.
        on_invoice (Platurum, BR-616, plan v2 Р6): called with each invoice, on this thread, after it arrived and BEFORE
        anything is sent for it, so a caller knows the payment hashes of this call before any event about them;
        an exception it raises ends the call before that invoice is paid."""
        async def request() -> BOLT12Invoice:
            invoice_, invoice_tlv_ = await self.request_bolt12_invoice(
                bolt12_offer, amount_msat=amount_msat, payer_note=payer_note, quantity=quantity,
                direct_consent=direct_consent, direct_target=direct_target)
            return Invoice.from_bech32(bolt12_tlv_bytes_to_bech32(invoice_tlv_, BOLT12Invoice))
        invoice = await request()
        for attempt in (1, 2):
            payment_hash = invoice.payment_hash
            if on_invoice is not None:
                on_invoice(invoice)
            try:
                success, log = await self.pay_invoice(
                    invoice, amount_msat=amount_msat, budget=budget, message=payer_note)
            except (InvoiceError, IncompatibleLightningFeatures, PaymentFailure) as e:
                if attempt == 1:
                    raise
                # (fix round 1, A-F5) the new invoice refused before any htlc of it (expired, another amount, features
                # we lack, no path we can use, its status): it cannot be paid, as one that cannot be requested or read
                self.logger.info(f'pay_bolt12_offer: the new invoice is refused: {e!r}')
                raise RecipientUnavailable() from e
            exhausted = payment_hash in self._bolt12_exhausted
            self._bolt12_exhausted.discard(payment_hash)
            if success or not exhausted:
                return success, log
            if attempt == 2:
                self.logger.info('pay_bolt12_offer: the new invoice is used up too')
                raise RecipientUnavailable()
            if not await self._wait_for_sent_htlcs_to_resolve(payment_hash, timeout=self.PAYMENT_TIMEOUT):
                self.logger.info('pay_bolt12_offer: htlcs of the used up invoice still unresolved, no new invoice')
                raise RecipientUnavailable()
            if self.get_payment_status(payment_hash, direction=SENT) == PR_PAID:
                return True, log
            self.logger.info('pay_bolt12_offer: the invoice is used up, requesting a new one')
            try:
                invoice = await request()
            except (Bolt12RequestError, Bolt12DirectConsentNeeded, InvoiceError) as e:
                self.logger.info(f'pay_bolt12_offer: the new request failed: {e!r}')
                raise RecipientUnavailable() from e
        raise AssertionError('unreachable')

    async def _wait_for_sent_htlcs_to_resolve(self, payment_hash: bytes, *, timeout: float) -> bool:
        """Platurum (BR-615, A4; plan checks E1, N11): wait until no htlc we sent for payment_hash is unresolved, or the
        payment is paid: True; False after timeout seconds. Read again after every htlc of it that resolves (one
        resolving while another is held is not the end)."""
        resolved = asyncio.Event()

        def on_htlc_resolved(payment_hash_: bytes, *args) -> None:
            if payment_hash_ == payment_hash:
                resolved.set()
        # registered before the first read; the name keeps the callback alive (the registry holds a weak reference)
        util.register_callback(on_htlc_resolved, ['htlc_failed', 'htlc_fulfilled'])
        try:
            deadline = time.monotonic() + timeout
            while True:
                resolved.clear()
                if (self.get_payment_status(payment_hash, direction=SENT) == PR_PAID
                        or not self.has_unresolved_sent_htlcs(payment_hash)):
                    return True
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                try:
                    await util.wait_for2(resolved.wait(), timeout=left)
                except asyncio.TimeoutError:
                    pass
        finally:
            util.unregister_callback(on_htlc_resolved)

    def _usable_blinded_routing_info(self, routing_info: 'BlindedRoutingInfo') -> 'BlindedRoutingInfo':
        """Platurum (BR-615, F8, F9): the invoice's blinded paths we can use, whatever the amount: a sciddir introduction
        node read from the map (direction 0 is node_id_1 of the channel, 1 node_id_2, BOLT 1); a path whose introduction
        node is unknown, or is our own node, is left out. NoPathFound if none is left; with trampoline,
        Bolt12NoDirectChannel if no open channel of ours leads to an introduction node."""
        paths = []
        for path_info in routing_info.paths:
            first = path_info.path.first_node_id
            if len(first) == 9 and first[0] in (0, 1) and self.channel_db is not None:
                info = self.channel_db.get_channel_info(ShortChannelID(first[1:]))
                if info is None:
                    self.logger.info('pay: a blinded path whose sciddir introduction node is not in the map, skipped')
                    continue
                first = info.node1_id if first[0] == 0 else info.node2_id
                path_info = path_info._replace(path=dataclasses.replace(path_info.path, first_node_id=first))
            if len(first) != 33:
                self.logger.info('pay: a blinded path whose introduction node cannot be resolved, skipped')
                continue
            if first == self.node_keypair.pubkey:
                self.logger.info('pay: a blinded path that starts at our own node, skipped')
                continue
            paths.append(path_info)
        if not paths:
            raise NoPathFound()
        if self.uses_trampoline():
            intro_nodes = {p.path.first_node_id for p in paths}
            if not any(chan.is_open() and chan.node_id in intro_nodes for chan in self.channels.values()):
                raise Bolt12NoDirectChannel()
        return dataclasses.replace(routing_info, paths=tuple(paths))

    def _check_bolt12_invoice(self, b12i: 'BOLT12Invoice', *, amount_msat: int = None) -> None:
        """pre-payment checks for bolt12 invoice external to the parser/__post_init__."""
        # most variables are checked in BlindedPayInfo.__post_init__
        if b12i.is_expired:
            raise InvoiceError(_("This invoice has expired"))
        # check amount
        if amount_msat is not None and amount_msat != b12i.invoice_amount:
            raise Bolt12InvoiceRefused(f"the invoice is for {b12i.invoice_amount} msat, not {amount_msat}")
        if b12i.invoice_features is not None:
            lnutil.ln_compare_features(self.features.for_bolt12_invoice(), b12i.invoice_features)

    def is_trampoline_peer(self, node_id: bytes) -> bool:
        # until trampoline is advertised in lnfeatures, check against hardcoded list
        if is_hardcoded_trampoline(node_id):
            return True
        peer = self.lnpeermgr.get_peer_by_pubkey(node_id)
        if not peer:
            return False
        return (peer.their_features.supports(LnFeatures.OPTION_TRAMPOLINE_ROUTING_OPT_ECLAIR)
                or peer.their_features.supports(LnFeatures.OPTION_TRAMPOLINE_ROUTING_OPT_ELECTRUM))

    def suggest_peer(self) -> Optional[bytes]:
        if not self.uses_trampoline():
            return self.lnrater.suggest_peer()
        else:
            return random.choice(list(hardcoded_trampoline_nodes().values())).pubkey

    def suggest_payment_splits(
        self,
        *,
        amount_msat: int,
        final_total_msat: int,
        my_active_channels: Sequence[Channel],
        invoice_features: LnFeatures,
        r_tags: Sequence[Sequence[Sequence[Any]]],
        receiver_pubkey: bytes,
        fee_budget_msat: Optional[int] = None,
        intro_node_ids: Collection[bytes] = frozenset(),  # a blinded payment: the introduction nodes of its paths
        taken: Optional[Mapping[bytes, Tuple[int, int]]] = None,  # see create_routes_for_payment
    ) -> List['SplitConfigRating']:
        """Platurum (BR-441, track pay-splits-441, plan v3 D1, D2, D3''): with fee_budget_msat (the fee budget of this
        split, for amount_msat: an own payment to an MPP invoice, see create_routes_for_payment), the configurations a
        channel can carry come first — split over what each channel can send minus its share of the fee budget (none on
        a channel to the receiver: no route fee there), each extra part on a channel costing the commitment fee of one
        more htlc — and after them every configuration of today's split that is not already among them: the reserve
        orders the configurations, it never removes one. Without fee_budget_msat: today's split."""
        channels_with_funds = {
            (chan.channel_id, chan.node_id): ( int(chan.available_to_spend(HTLCOwner.LOCAL)), chan.htlc_slots_left(HTLCOwner.LOCAL))
            for chan in my_active_channels
        }
        if taken:
            for (chan_id, node_id), (funds, slots) in channels_with_funds.items():
                taken_msat, taken_slots = taken.get(chan_id, (0, 0))
                channels_with_funds[(chan_id, node_id)] = (max(0, funds - taken_msat), max(0, slots - taken_slots))
        # if we have a direct channel it's preferable to send a single part directly through this
        # channel, so this bool will disable excluding single part payments
        have_direct_channel = any(chan.node_id == receiver_pubkey or chan.node_id in intro_node_ids
                                  for chan in my_active_channels)
        self.logger.info(f"channels_with_funds: {channels_with_funds}, {have_direct_channel=}")
        exclude_single_part_payments = False
        if self.uses_trampoline():
            # in the case of a legacy payment, we don't allow splitting via different
            # trampoline nodes, because of https://github.com/ACINQ/eclair/issues/2127
            is_legacy, _ = is_legacy_relay(invoice_features, r_tags)
            exclude_multinode_payments = is_legacy
            # we don't split within a channel when sending to a trampoline node,
            # the trampoline node will split for us
            exclude_single_channel_splits = not self.config.TEST_FORCE_MPP
        else:
            exclude_multinode_payments = False
            exclude_single_channel_splits = False
            if invoice_features.supports(LnFeatures.BASIC_MPP_OPT) and not self.config.TEST_FORCE_DISABLE_MPP:
                # if amt is still large compared to total_msat, split it:
                if (amount_msat / final_total_msat > self.MPP_SPLIT_PART_FRACTION
                        and amount_msat > self.MPP_SPLIT_PART_MINAMT_MSAT
                        and not have_direct_channel):
                    exclude_single_part_payments = True

        reserved = []
        if fee_budget_msat is not None:
            reserved_funds, part_costs = {}, {}
            for chan in my_active_channels:
                key = (chan.channel_id, chan.node_id)
                funds, slots = channels_with_funds[key]
                reserve = 0 if chan.node_id == receiver_pubkey else funds * fee_budget_msat // (amount_msat + fee_budget_msat)
                reserved_funds[key] = (funds - reserve, slots)
                part_costs[key] = self._extra_htlc_cost_msat(chan)
            try:
                reserved = suggest_splits(
                    amount_msat,
                    reserved_funds,
                    exclude_single_part_payments=exclude_single_part_payments,
                    exclude_multinode_payments=exclude_multinode_payments,
                    exclude_single_channel_splits=exclude_single_channel_splits,
                    extra_part_cost_msat=part_costs,
                )
            except NoPathFound:
                reserved = []
            self.logger.info(f'suggest_split {amount_msat}: {len(reserved)} configurations within the fee reserve '
                             f'(fee budget {fee_budget_msat} msat)')

        # today's split. (When the reserved split returned configurations, the funds handed it sum to at least
        # amount_msat; then so do these, and the one-part fill-up reaches amount_msat: this does not raise.)
        split_configurations = suggest_splits(
            amount_msat,
            channels_with_funds,
            exclude_single_part_payments=exclude_single_part_payments,
            exclude_multinode_payments=exclude_multinode_payments,
            exclude_single_channel_splits=exclude_single_channel_splits
        )
        if reserved:
            taken = {config_content(sc.config) for sc in reserved}
            split_configurations = reserved + [
                sc for sc in split_configurations if config_content(sc.config) not in taken]

        self.logger.info(f'suggest_split {amount_msat} returned {len(split_configurations)} configurations')
        return split_configurations

    @staticmethod
    def _extra_htlc_cost_msat(chan: Channel) -> int:
        """Platurum (BR-441, plan v3 D2): what one more htlc beyond the first costs our balance on chan, on top of its
        amount: available_to_spend counts the first (its output fee and the fee spike buffer with it); each further
        non-dust htlc adds an output of HTLC_OUTPUT_WEIGHT to the spike buffer, at twice the feerate. Only the funder
        pays it. Taken at the higher of the two next feerates (available_to_spend takes the lower of the two results)."""
        if not chan.constraints.is_initiator:
            return 0
        feerate = max(chan.get_next_feerate(LOCAL), chan.get_next_feerate(REMOTE))
        return 2 * fee_for_htlc_output(feerate=feerate)

    async def _create_routes_returned_parts_first(
            self, *,
            returned_parts: Sequence[HtlcLog],
            paysession: PaySession,
            amount_msat: int,  # all that is to be sent now, the returned parts included
            channels: Optional[Sequence[Channel]],
            budget: PaymentFeeBudget,  # of this round
            **kwargs,
    ) -> AsyncGenerator[Tuple[SentHtlcInfo, int, Optional[OnionPacket]], None]:
        """Platurum (BR-780, track pay-persist D2): as create_routes_for_payment, after the recipient gave parts back: each
        goes again by the way that has just carried it, if that is still lawful and no dearer, and the rest is split over
        what they leave of the channels and of the budget. All or nothing: if the rest has no route beside them, the
        whole amount is split as usual (and if that has no route either, nothing is sent: a part sent for nothing would
        keep the invoice locked for the time the recipient holds it)."""
        again = []  # type: List[SentHtlcInfo]
        taken = {}  # type: Dict[bytes, Tuple[int, int]]
        rest_msat, fee_left_msat = amount_msat, budget.fee_msat
        num_rounds_before = paysession.num_rounds_with_refused_piece
        for htlc_log in returned_parts:
            shi = await self._route_returned_part_again(
                paysession=paysession, htlc_log=htlc_log, channels=channels, taken=taken,
                budget=budget._replace(fee_msat=fee_left_msat))
            if shi is None or shi.amount_receiver_msat > rest_msat:
                continue
            chan = self.get_channel_by_short_id(shi.route[0].short_channel_id)
            fee_msat = _htlc_fee_msat(shi.route, shi.amount_receiver_msat, None)
            taken_msat, taken_slots = taken.get(chan.channel_id, (0, 0))
            taken[chan.channel_id] = (
                taken_msat + shi.amount_receiver_msat + fee_msat + self._extra_htlc_cost_msat(chan), taken_slots + 1)
            fee_left_msat -= fee_msat
            rest_msat -= shi.amount_receiver_msat
            again.append(shi)
        if again:
            path_finder = self._path_finder()
            # as in create_routes_for_payment: for path finding they are in flight already, or the rest takes the same
            # path (the real accounting happens in pay_to_route)
            counted_inflight_routes = [shi.route for shi in again if len(shi.route) > 1] if path_finder else []
            rest = []
            try:
                for route in counted_inflight_routes:
                    path_finder.update_num_inflight_htlcs(route, add_htlcs=True)
                if rest_msat > 0:
                    rest = [r async for r in self.create_routes_for_payment(
                        paysession=paysession, amount_msat=rest_msat, channels=channels,
                        budget=budget._replace(fee_msat=fee_left_msat), taken=taken, **kwargs)]
            except (NoPathFound, FeeBudgetExceeded) as e:
                self.logger.info(f"{e!r} for {rest_msat} msat beside {len(again)} returned part(s): "
                                 f"splitting all of {amount_msat} msat")
                again = []
            finally:
                for route in counted_inflight_routes:
                    path_finder.update_num_inflight_htlcs(route, add_htlcs=False)
            if again:
                for shi in again:
                    yield shi, paysession.min_final_cltv_delta, None
                for r in rest:
                    yield r
                return
            # (big-rest) the split of the rest came to nothing: the one below is still the same round
            paysession.num_rounds_with_refused_piece = num_rounds_before
        async for r in self.create_routes_for_payment(
                paysession=paysession, amount_msat=amount_msat, channels=channels, budget=budget, **kwargs):
            yield r

    async def _route_returned_part_again(
            self, *,
            paysession: PaySession,
            htlc_log: HtlcLog,
            channels: Optional[Sequence[Channel]],
            taken: Mapping[bytes, Tuple[int, int]],
            budget: PaymentFeeBudget,  # what is left of the round's
    ) -> Optional[SentHtlcInfo]:
        """Platurum (BR-780, track pay-persist D2): a part the recipient gave back, by the way that carried it, at the
        prices we know now; None if that way is not lawful any more, or dearer than it was. A BOLT12 part: None (it is
        routed as any other)."""
        route, amount_msat = htlc_log.route, htlc_log.amount_msat
        if htlc_log.blinded_path is not None:
            return None
        chan = self.get_channel_by_short_id(route[0].short_channel_id)
        if (chan is None or not chan.is_active() or chan.is_frozen_for_sending()
                or channels and chan not in channels):
            return None
        now = int(time.time())
        path_finder = self._path_finder()
        # (path finding does not look at this when the path is given)
        if path_finder and any(path_finder._is_edge_blacklisted(e.short_channel_id, now=now) for e in route[1:]):
            return None
        if len(route) == 1:
            route = self.create_direct_route(amount_msat=amount_msat, channel=chan)
        else:
            try:
                route = await run_in_thread(partial(
                    self.create_route_for_single_htlc,
                    amount_msat=amount_msat,
                    invoice_pubkey=paysession.invoice_pubkey,
                    r_tags=paysession.r_tags,
                    invoice_features=paysession.invoice_features,
                    my_sending_channels=[chan],
                    full_path=route,
                ))
            except (NoPathFound, LNPathInconsistent):
                return None
        if not is_route_within_budget(
                route, budget=budget, amount_msat_for_dest=amount_msat,
                cltv_delta_for_dest=paysession.min_final_cltv_delta, we_are_forwarding=False):
            return None
        if _htlc_fee_msat(route, amount_msat, None) > _htlc_fee_msat(htlc_log.route, amount_msat, None):
            # dearer than when it carried the part (a node on it saw the part come back, and may ask for all that is left
            # of the fee budget): routed as any other, beside the other ways
            return None
        # what path finding asks of a channel, and does not when the path is given
        amount_over_edge = amount_msat
        for way_in, edge in reversed(list(zip(route, route[1:]))):
            policy = self.channel_db.get_policy_for_node(
                edge.short_channel_id, edge.start_node, private_route_edges={edge.short_channel_id: edge})
            if (policy is None or policy.is_disabled() or amount_over_edge < policy.htlc_minimum_msat
                    or policy.htlc_maximum_msat is not None and amount_over_edge > policy.htlc_maximum_msat
                    or policy.cltv_delta > 14 * 144):  # as in lnrouter: our money would be locked for that long
                return None
            amount_over_edge += edge.fee_of_start_node(amount_over_edge, way_in=way_in)
        taken_msat, taken_slots = taken.get(chan.channel_id, (0, 0))
        if (chan.htlc_slots_left(LOCAL) <= taken_slots
                or not chan.can_pay(taken_msat + amount_msat + _htlc_fee_msat(route, amount_msat, None))):
            return None
        return SentHtlcInfo(
            route=route,
            payment_secret_orig=paysession.payment_secret,
            payment_secret_bucket=paysession.payment_secret,
            amount_msat=amount_msat,
            bucket_msat=paysession.amount_to_pay,
            amount_receiver_msat=amount_msat,
            trampoline_fee_level=None,
            trampoline_route=None,
        )

    async def create_routes_for_payment(
            self, *,
            paysession: PaySession,
            amount_msat: int,        # part of payment amount we want routes for now
            fwd_trampoline_onion: OnionPacket = None,
            full_path: LNPaymentPath = None,
            channels: Optional[Sequence[Channel]] = None,
            budget: PaymentFeeBudget,
            we_are_forwarding: bool,
            # Platurum (track pay-persist D2): {channel id: (msat, htlc slots)} of our channels that parts routed already, but
            # not added yet, will take. A split of one part is then routed over its channel only, not over all of them
            taken: Optional[Mapping[bytes, Tuple[int, int]]] = None,
    ) -> AsyncGenerator[Tuple[SentHtlcInfo, int, Optional[OnionPacket]], None]:

        """Creates multiple routes for splitting a payment over the available
        private channels.

        We first try to conduct the payment over a single channel. If that fails
        and mpp is supported by the receiver, we will split the payment."""
        trampoline_features = LnFeatures.VAR_ONION_OPT
        local_height = self.wallet.adb.get_local_height()
        fee_related_error = None  # type: Optional[FeeBudgetExceeded]
        if not paysession.uses_trampoline and paysession.penalty_weight() != 1:
            self.logger.info(
                f"path finding with the penalties weighted {paysession.penalty_weight()}, "
                f"after {paysession.num_failed_htlcs} failed htlcs; price climb {paysession.price_climb():.1f}, "
                f"after {paysession.num_failed_for_liquidity} failures for liquidity")
        if channels:
            my_active_channels = channels
        else:
            # if we are forwarding, we cannot pay directly: use only public channels
            my_active_channels = [
                chan for chan in self.channels.values() if
                chan.is_active() and not chan.is_frozen_for_sending()
                and (chan.is_public() or not we_are_forwarding)
            ]
        # try random order
        random.shuffle(my_active_channels)
        # Platurum (BR-441, plan v3 D4'): the fee reserve of the split only for an own payment to an MPP invoice (not
        # when forwarding, not with trampoline; without MPP the one part is routed over all channels, path finding
        # checking that part exactly). budget is this round's: for an own payment, the payment's budget less the fees of
        # its parts in flight (pay_to_node, track pay-ceiling D3); when forwarding, scaled with amount_msat.
        own_mpp = (not we_are_forwarding and not self.uses_trampoline()
                   and paysession.invoice_features.supports(LnFeatures.BASIC_MPP_OPT)
                   and not self.config.TEST_FORCE_DISABLE_MPP)
        split_configurations = self.suggest_payment_splits(
            amount_msat=amount_msat,
            final_total_msat=paysession.amount_to_pay,
            my_active_channels=my_active_channels,
            invoice_features=paysession.invoice_features,
            r_tags=paysession.r_tags,
            receiver_pubkey=paysession.invoice_pubkey,
            fee_budget_msat=budget.fee_msat if own_mpp else None,
            intro_node_ids=({p.path.first_node_id for p in paysession.routing_info.paths}
                            if paysession.routing_info is not None else frozenset()),
            **({'taken': taken} if taken else {}),
        )
        sendable_msat = {}  # type: Dict[bytes, int]
        num_raised = 0  # how many configurations have been put first by the refusals of our partner
        if own_mpp and full_path is None:
            # Platurum (BR-700, track big-rest): a piece our partner keeps refusing is split, in every other round
            for chan in my_active_channels:
                taken_msat, taken_slots = (taken or {}).get(chan.channel_id, (0, 0))
                has_slot = chan.htlc_slots_left(HTLCOwner.LOCAL) > taken_slots
                sendable_msat[chan.channel_id] = (
                    int(chan.available_to_spend(HTLCOwner.LOCAL)) - taken_msat if has_slot else 0)
            first = split_configurations[0] if split_configurations else None
            split_configurations = paysession.refused_pieces_last(split_configurations, sendable_msat=sendable_msat)
            num_raised = next((i for i, sc in enumerate(split_configurations) if sc is first), 0)
        # Platurum (BR-615, A4 (a), plan check E7): after a failure inside a blinded part, no path of the invoice left
        # (whatever the amount: the limits of each htlc are judged per part below)
        if (paysession.routing_info is not None and paysession.blinded_errors
                and not paysession.get_blinded_paths_to_try()):
            raise BlindedPathsExhausted()

        # Platurum (BR-700, track big-rest, round 1): each further part costs our channel a commitment fee, and its route's
        # fees: near all it can send, it carries the whole piece, but not the parts of it. The split puts what a channel can
        # carry first (BR-441); a configuration that went before that by the refusals is only taken if our channels can carry
        # it with the fees of the routes found. Else it is put off, to be tried after all others.
        put_off = []  # type: List[SplitConfigRating]
        num_unsearched = 0  # how many of them were put off without a search for routes
        too_much = []  # type: List[Tuple[bytes, int, int]]  # (channel id, number of parts, their sum) it cannot carry

        def channel_that_cannot_carry(parts: Iterable[Tuple[bytes, int]]) -> Optional[bytes]:
            """parts: (channel id, what the part takes from our balance there, in msat)"""
            needed_msat = {}  # type: Dict[bytes, int]
            for chan_id, msat in parts:
                if chan_id in needed_msat:
                    msat += needed_msat[chan_id] + self._extra_htlc_cost_msat(self._channels[chan_id])
                needed_msat[chan_id] = msat
            return next((chan_id for chan_id, msat in needed_msat.items() if msat > sendable_msat[chan_id]), None)

        # (what is put off meanwhile comes at the end, where nothing is put off any more)
        for position, sc in enumerate(itertools.chain(split_configurations, put_off)):
            is_raised = position < num_raised
            if is_raised and (
                    channel_that_cannot_carry((c, msat) for (c, _n), amounts in sc.config.items() for msat in amounts)
                    # no fewer parts and no less than what the channel could not carry with the fees: hardly worth a search
                    or any(len(amounts) >= n and sum(amounts) >= msat
                           for (c, _n), amounts in sc.config.items() for chan_id, n, msat in too_much if chan_id == c)):
                put_off.append(sc)
                num_unsearched += 1
                continue
            is_mpp = sc.config.number_parts() > 1
            if is_mpp and not paysession.invoice_features.supports(LnFeatures.BASIC_MPP_OPT):
                continue
            if not is_mpp and self.config.TEST_FORCE_MPP:
                continue
            if is_mpp and self.config.TEST_FORCE_DISABLE_MPP:
                continue
            self.logger.info(f"trying split configuration: {sc.config.values()} rating: {sc.rating}")
            routes = []
            try:
                # FIXME: determine is_direct_path per sc key
                if paysession.routing_info is not None:
                    # note: paths that cannot fit the individual htlc amounts get filtered later
                    usable_intro_nodes = {p.path.first_node_id for _i, p in paysession.get_blinded_paths_to_try()}
                    is_direct_path = all(node_id in usable_intro_nodes for (chan_id, node_id) in sc.config.keys())
                else:
                    is_direct_path = all(node_id == paysession.invoice_pubkey for (chan_id, node_id) in sc.config.keys())
                if paysession.routing_info is not None and self.uses_trampoline() and not is_direct_path:
                    # Platurum (BR-615, F9 + plan check E2): a blinded payment goes only over a channel to an introduction
                    # node with trampoline (no blinded trampoline payments here): the next configuration
                    raise NoPathFound()
                if self.uses_trampoline() and not is_direct_path:
                    if we_are_forwarding:
                        raise NoPathFound()
                    per_trampoline_channel_amounts = defaultdict(list)
                    # categorize by trampoline nodes for trampoline mpp construction
                    for (chan_id, _), part_amounts_msat in sc.config.items():
                        chan = self._channels[chan_id]
                        for part_amount_msat in part_amounts_msat:
                            per_trampoline_channel_amounts[chan.node_id].append((chan_id, part_amount_msat))
                    # for each trampoline forwarder, construct mpp trampoline
                    for trampoline_node_id, trampoline_parts in per_trampoline_channel_amounts.items():
                        per_trampoline_amount = sum([x[1] for x in trampoline_parts])
                        trampoline_route, trampoline_onion, per_trampoline_amount_with_fees, per_trampoline_cltv_delta = create_trampoline_route_and_onion(
                            amount_msat=per_trampoline_amount,
                            total_msat=paysession.amount_to_pay,
                            min_final_cltv_delta=paysession.min_final_cltv_delta,
                            my_pubkey=self.node_keypair.pubkey,
                            invoice_pubkey=paysession.invoice_pubkey,
                            invoice_features=paysession.invoice_features,
                            node_id=trampoline_node_id,
                            r_tags=paysession.r_tags,
                            payment_hash=paysession.payment_hash,
                            payment_secret=paysession.payment_secret,
                            local_height=local_height,
                            trampoline_fee_level=paysession.trampoline_fee_level,
                            next_trampolines=paysession.next_trampolines.get(trampoline_node_id, {}),
                            failed_routes=paysession.failed_trampoline_routes,
                            budget=budget._replace(fee_msat=budget.fee_msat // len(per_trampoline_channel_amounts)),
                        )
                        # node_features is only used to determine is_tlv
                        per_trampoline_secret = crandom.get_rand_bytes(32)
                        per_trampoline_fees = per_trampoline_amount_with_fees - per_trampoline_amount
                        self.logger.info(f'created route with trampoline fee level={paysession.trampoline_fee_level}')
                        self.logger.info(f'trampoline hops: {[hop.end_node.hex() for hop in trampoline_route]}')
                        self.logger.info(f'per trampoline fees: {per_trampoline_fees}')
                        for chan_id, part_amount_msat in trampoline_parts:
                            chan = self._channels[chan_id]
                            margin = chan.available_to_spend(LOCAL) - part_amount_msat
                            delta_fee = min(per_trampoline_fees, margin)
                            # TODO: distribute trampoline fee over several channels?
                            part_amount_msat_with_fees = part_amount_msat + delta_fee
                            per_trampoline_fees -= delta_fee
                            route = [
                                RouteEdge(
                                    start_node=self.node_keypair.pubkey,
                                    end_node=trampoline_node_id,
                                    short_channel_id=chan.short_channel_id,
                                    fee_base_msat=0,
                                    fee_proportional_millionths=0,
                                    cltv_delta=0,
                                    node_features=trampoline_features)
                            ]
                            self.logger.info(f'adding route {part_amount_msat} {delta_fee} {margin}')
                            shi = SentHtlcInfo(
                                route=route,
                                payment_secret_orig=paysession.payment_secret,
                                payment_secret_bucket=per_trampoline_secret,
                                amount_msat=part_amount_msat_with_fees,
                                bucket_msat=per_trampoline_amount_with_fees,
                                amount_receiver_msat=part_amount_msat,
                                trampoline_fee_level=paysession.trampoline_fee_level,
                                trampoline_route=trampoline_route,
                            )
                            routes.append((shi, per_trampoline_cltv_delta, trampoline_onion))
                        if per_trampoline_fees != 0:
                            e = 'not enough margin to pay trampoline fee'
                            self.logger.info(e)
                            raise FeeBudgetExceeded(e)
                else:
                    # We atomically loop through a split configuration. If there was
                    # a failure to find a path for a single part, we try the next configuration
                    # None of the htlcs are sent yet, so for path-finding count the routes we
                    # already selected as inflight, or all parts would take the same path.
                    # (the real accounting happens in pay_to_route, so this is undone below)
                    path_finder = self._path_finder()
                    parts = [(chan_id, part_amount_msat) for (chan_id, _), part_amounts_msat in sc.config.items()
                             for part_amount_msat in part_amounts_msat]
                    # Platurum (BR-483, track pay-ceiling D3): in an own payment, the parts are routed from the largest
                    # (equal ones in the configuration's order), each with its share by amount of what the parts routed
                    # before it left of the budget; they are sent in the configuration's order. When forwarding, as
                    # before: each part an equal share.
                    # (pay-ceiling round 1, review A F3) A wider share can take a pricier path and leave a later part
                    # of the configuration short; then the configuration is routed once more with equal shares, as
                    # before D3 (each part within budget // number of parts: together within the budget). Nothing of
                    # the first pass was sent: the routes are yielded only once every part of a configuration has one.
                    by_amount = not we_are_forwarding and fwd_trampoline_onion is None
                    dry_directions = paysession.dry_directions()
                    price_climb = paysession.price_climb()
                    paysession.path_is_given = full_path is not None
                    refused_ways_in = paysession.refused_ways_in(self.channel_db) if self.channel_db else None
                    for shares_by_amount in ((True, False) if by_amount else (False,)):
                        order = (sorted(range(len(parts)), key=lambda i: -parts[i][1]) if shares_by_amount
                                 else list(range(len(parts))))
                        budget_left_msat, amount_left_msat = budget.fee_msat, sum(a for _c, a in parts)
                        routed = {}  # index in parts -> what is yielded for it
                        counted_inflight_routes = []
                        try:
                            for i in order:
                                chan_id, part_amount_msat = parts[i]
                                if shares_by_amount:
                                    part_budget = budget._replace(
                                        fee_msat=budget_left_msat * part_amount_msat // amount_left_msat)
                                else:
                                    part_budget = budget._replace(fee_msat=budget.fee_msat // len(parts))
                                channel = self._channels[chan_id]
                                blinded_path_idx, blinded_path = None, None
                                if paysession.routing_info is not None:
                                    blinded_path_idx, blinded_path, route = await self.create_route_via_blinded_path(
                                        paysession=paysession,
                                        amount_msat=part_amount_msat,
                                        channel=channel,
                                        use_single_channel=is_mpp or bool(taken),
                                        my_active_channels=my_active_channels,
                                        full_path=full_path,
                                        part_budget=part_budget,
                                        dry_directions=dry_directions,
                                        refused_ways_in=refused_ways_in,
                                        price_climb=price_climb,
                                    )
                                    dest_amount_msat, dest_budget, dest_cltv_delta = self._blinded_route_target(
                                        paysession, blinded_path, part_amount_msat, part_budget)
                                else:
                                    dest_amount_msat, dest_budget = part_amount_msat, part_budget
                                    dest_cltv_delta = paysession.min_final_cltv_delta
                                    if is_direct_path:
                                        route = self.create_direct_route(
                                            amount_msat=part_amount_msat,
                                            channel=channel,
                                        )
                                    else:
                                        assert not self.uses_trampoline()
                                        route = await run_in_thread(partial(
                                            self.create_route_for_single_htlc,
                                            amount_msat=part_amount_msat,
                                            invoice_pubkey=paysession.invoice_pubkey,
                                            r_tags=paysession.r_tags,
                                            invoice_features=paysession.invoice_features,
                                            my_sending_channels=[channel] if is_mpp or taken else my_active_channels,
                                            full_path=full_path,
                                            max_fee_msat=part_budget.fee_msat,
                                            penalty_weight=paysession.penalty_weight(),
                                            dry_directions=dry_directions,
                                            refused_ways_in=refused_ways_in,
                                            price_climb=price_climb,
                                        ))
                                if not is_route_within_budget(
                                        route, budget=dest_budget,
                                        amount_msat_for_dest=dest_amount_msat,
                                        cltv_delta_for_dest=dest_cltv_delta,
                                        we_are_forwarding=we_are_forwarding):
                                    self.logger.info(f"rejecting route (exceeds budget): {route=}. {budget=}")
                                    raise FeeBudgetExceeded()
                                shi = SentHtlcInfo(
                                    route=route,
                                    payment_secret_orig=(paysession.payment_secret if blinded_path is None
                                                         else paysession.routing_info.id),
                                    payment_secret_bucket=paysession.payment_secret,
                                    amount_msat=part_amount_msat,
                                    bucket_msat=paysession.amount_to_pay,
                                    amount_receiver_msat=part_amount_msat,
                                    trampoline_fee_level=None,
                                    trampoline_route=None,
                                    blinded_path=blinded_path,
                                    blinded_path_idx=blinded_path_idx,
                                )
                                routed[i] = (shi, paysession.min_final_cltv_delta, fwd_trampoline_onion)
                                if shares_by_amount:
                                    budget_left_msat -= _htlc_fee_msat(route, part_amount_msat, blinded_path)
                                    amount_left_msat -= part_amount_msat
                                if not is_direct_path and path_finder:
                                    path_finder.update_num_inflight_htlcs(route, add_htlcs=True)
                                    counted_inflight_routes.append(route)
                        except FeeBudgetExceeded:
                            # the first part routed had a share by amount no smaller than an equal one: only a later
                            # part's failure may be the wider share's doing
                            if shares_by_amount and routed:
                                self.logger.info(
                                    f"trying split configuration again with equal shares: a part of {part_amount_msat} "
                                    f"msat is over its share by amount of the fee budget")
                                continue
                            raise
                        finally:
                            for route in counted_inflight_routes:
                                path_finder.update_num_inflight_htlcs(route, add_htlcs=False)
                        routes.extend(routed[i] for i in range(len(parts)))
                        break
            except NoPathFound:
                continue
            except FeeBudgetExceeded as e:
                fee_related_error = e
                continue
            if is_raised and (chan_id := channel_that_cannot_carry(
                    (c, shi.amount_msat + _htlc_fee_msat(shi.route, shi.amount_msat, shi.blinded_path))
                    for (c, _part_msat), (shi, _cltv, _onion) in zip(parts, routes))):
                amounts = [msat for c, msat in parts if c == chan_id]
                too_much.append((chan_id, len(amounts), sum(amounts)))
                put_off.append(sc)
                self.logger.info(f"split configuration put off: our channel {self._channels[chan_id].get_id_for_log()} "
                                 f"cannot carry its {len(amounts)} parts with their fees")
                continue
            if num_unsearched:
                self.logger.info(f"{num_unsearched} split configurations put off: our channels cannot carry their parts")
            for route in routes:
                yield route
            return
        # (A4 (b)) after a failure inside a blinded part, no configuration of the paths left gave routes
        if paysession.routing_info is not None and paysession.blinded_errors:
            raise BlindedPathsExhausted()
        if fee_related_error is not None:
            raise fee_related_error
        raise NoPathFound()

    def create_direct_route(
            self, *,
            amount_msat: int,  # that final receiver gets
            channel: Channel,
    ) -> LNPaymentRoute:
        self.logger.info(f'create_direct_route {channel.node_id.hex()}')
        my_sending_channels = {channel.short_channel_id: channel}
        channel_policy = get_mychannel_policy(
            short_channel_id=channel.short_channel_id,
            node_id=self.node_keypair.pubkey,
            my_channels=my_sending_channels)
        fee_base_msat = channel_policy.fee_base_msat
        fee_proportional_millionths = channel_policy.fee_proportional_millionths
        cltv_delta = channel_policy.cltv_delta
        route_edge = RouteEdge(
            start_node=self.node_keypair.pubkey,
            end_node=channel.node_id,
            short_channel_id=channel.short_channel_id,
            fee_base_msat=fee_base_msat,
            fee_proportional_millionths=fee_proportional_millionths,
            cltv_delta=cltv_delta,
            node_features=0)
        route = [route_edge]
        return route

    def _blinded_route_target(
            self, paysession: PaySession, blinded_path: BlindedPathInfo, amount_msat: int, budget: PaymentFeeBudget,
    ) -> Tuple[int, PaymentFeeBudget, int]:
        """A route to the introduction node of blinded_path, for a part of amount_msat: what the introduction node
        gets (the part plus the fee of the blinded path), the budget left for the route, and the cltv delta of the
        rest (the path's plus our final offset)"""
        # Platurum (BR-615, plan A3): the path's fee and cltv come off the budget first (FeeBudgetExceeded if they
        # do not fit), the route gets the rest
        payinfo = blinded_path.payinfo
        return (amount_msat + _blinded_fee_msat(blinded_path, amount_msat),
                budget.subtract_blinded_path_fees(payinfo, amount_msat),
                payinfo.cltv_expiry_delta + paysession.min_final_cltv_delta)

    async def create_route_via_blinded_path(
            self, *,
            paysession: PaySession,
            amount_msat: int,  # that final receiver gets
            channel: Channel,
            use_single_channel: bool,
            my_active_channels: Sequence[Channel],
            full_path: Optional[LNPaymentPath],
            part_budget: PaymentFeeBudget,
            dry_directions: Optional[DryDirections] = None,
            refused_ways_in: Optional[RefusedWaysIn] = None,
            price_climb: float = 0,
    ) -> Tuple[int, BlindedPathInfo, LNPaymentRoute]:
        """Selects the invoice blinded path to use for a single htlc and creates a route to
        its introduction node. Prefers a direct channel to an introduction node, otherwise
        tries to find a route to the introduction nodes of the usable paths, best path first."""
        candidates = paysession.get_blinded_paths_to_try(amount_msat)
        if not candidates:
            raise NoPathFound(f'no usable blinded path for htlc of {amount_msat} msat')
        # a direct channel to an introduction node first; with trampoline only those
        direct = [c for c in candidates if c[1].path.first_node_id == channel.node_id]
        if self.uses_trampoline():
            candidates = direct
        else:
            candidates = direct + [c for c in candidates if c[1].path.first_node_id != channel.node_id]
        # Platurum (BR-615, plan A3): a path is taken for this part only if its fee fits the part's budget, the route to
        # its introduction node fits the rest, and the onion fits its size (else the next path); FeeBudgetExceeded when
        # a fee was what stopped every path
        fee_stopped = None  # type: Optional[FeeBudgetExceeded]
        for idx, blinded_path in candidates:
            try:
                dest_amount_msat, dest_budget, dest_cltv_delta = self._blinded_route_target(
                    paysession, blinded_path, amount_msat, part_budget)
            except FeeBudgetExceeded as e:
                fee_stopped = e
                continue
            if blinded_path.path.first_node_id == channel.node_id:
                route = self.create_direct_route(amount_msat=amount_msat, channel=channel)
            else:
                try:
                    route = await run_in_thread(partial(
                        self.create_route_for_single_htlc,
                        amount_msat=dest_amount_msat,
                        invoice_pubkey=blinded_path.path.first_node_id,
                        r_tags=(),
                        invoice_features=blinded_path.payinfo.features,
                        my_sending_channels=[channel] if use_single_channel else my_active_channels,
                        full_path=full_path,
                        max_fee_msat=dest_budget.fee_msat,
                        penalty_weight=paysession.penalty_weight(),
                        dry_directions=dry_directions,
                        refused_ways_in=refused_ways_in,
                        price_climb=price_climb,
                    ))
                except NoPathFound:
                    continue
                except LNPathInconsistent:
                    continue  # a given full_path can only match one introduction node
            if not is_route_within_budget(
                    route, budget=dest_budget, amount_msat_for_dest=dest_amount_msat,
                    cltv_delta_for_dest=dest_cltv_delta, we_are_forwarding=False):
                fee_stopped = FeeBudgetExceeded()
                continue
            if not self._blinded_onion_fits(
                    route, blinded_path, amount_msat=amount_msat, total_msat=paysession.amount_to_pay,
                    final_cltv_delta=paysession.min_final_cltv_delta):
                self.logger.info(f'blinded path {idx}: the onion would be too large over this route')
                continue
            return idx, blinded_path, route
        if fee_stopped is not None:
            raise fee_stopped
        raise NoPathFound('found no route to any blinded path introduction node')

    def _blinded_onion_fits(
            self, route: LNPaymentRoute, blinded_path: BlindedPathInfo, *,
            amount_msat: int, total_msat: int, final_cltv_delta: int,
    ) -> bool:
        """Platurum (BR-615, F10 + plan check E3): whether the payloads of the onion for an htlc of amount_msat over route
        and blinded_path fit the onion, counted as new_onion_packet counts them (create_onion_for_route builds the same
        payloads, at the same height)"""
        hops_data, _ids, _amt, _cltv = calc_hops_data_for_blinded_payment(
            route_to_introduction_point=route,
            recipient_amount_msat=amount_msat,
            final_cltv_abs=self.network.get_local_height() + final_cltv_delta,
            total_msat=total_msat,
            invoice_blinded_path_info=blinded_path,
        )
        return sum(len(h.to_bytes()) for h in hops_data) <= HOPS_DATA_SIZE

    @profiler
    def create_route_for_single_htlc(
            self, *,
            amount_msat: int,  # that final receiver gets
            invoice_pubkey: bytes,
            r_tags,
            invoice_features: int,
            my_sending_channels: List[Channel],
            full_path: Optional[LNPaymentPath],
            max_fee_msat: Optional[int] = None,  # fee budget of the route
            penalty_weight: float = 1,  # of the costs other than fees, see PaySession.penalty_weight
            dry_directions: Optional[DryDirections] = None,  # see PaySession.dry_directions (pay-ceiling D1)
            refused_ways_in: Optional[RefusedWaysIn] = None,  # see PaySession.refused_ways_in (inbound-fee D5)
            price_climb: float = 0,  # see PaySession.price_climb (dry-partner)
    ) -> LNPaymentRoute:

        my_sending_aliases = set(chan.get_local_scid_alias() for chan in my_sending_channels)
        my_sending_channels = {chan.short_channel_id: chan for chan in my_sending_channels
            if chan.short_channel_id is not None}
        # Collect all private edges from route hints.
        # Note: if some route hints are multiple edges long, and these paths cross each other,
        #       we allow our path finding to cross the paths; i.e. the route hints are not isolated.
        private_route_edges = {}  # type: Dict[ShortChannelID, RouteEdge]
        hint_edges = []  # type: List[RouteEdge]
        for private_path in r_tags:
            # we need to shift the node pubkey by one towards the destination:
            private_path_nodes = [edge[0] for edge in private_path][1:] + [invoice_pubkey]
            private_path_rest = [edge[1:] for edge in private_path]
            start_node = private_path[0][0]
            # remove aliases from direct routes
            if len(private_path) == 1 and private_path[0][1] in my_sending_aliases:
                self.logger.info(f'create_route: skipping alias {ShortChannelID(private_path[0][1])}')
                continue
            for end_node, edge_rest in zip(private_path_nodes, private_path_rest):
                short_channel_id, fee_base_msat, fee_proportional_millionths, cltv_delta = edge_rest
                short_channel_id = ShortChannelID(short_channel_id)
                our_chan = self.get_channel_by_short_id(short_channel_id)
                if our_chan is not None and start_node == self.node_keypair.pubkey:
                    # check if the channel is one of our channels and frozen for sending
                    if our_chan.is_frozen_for_sending():
                        continue
                # if we have a routing policy for this edge in the db, that takes precedence,
                # as it is likely from a previous failure
                channel_policy = self.channel_db.get_policy_for_node(
                    short_channel_id=short_channel_id,
                    node_id=start_node,
                    my_channels=my_sending_channels)
                if channel_policy:
                    fee_base_msat = channel_policy.fee_base_msat
                    fee_proportional_millionths = channel_policy.fee_proportional_millionths
                    cltv_delta = channel_policy.cltv_delta
                node_info = self.channel_db.get_node_info_for_node_id(node_id=end_node)
                route_edge = RouteEdge(
                        start_node=start_node,
                        end_node=end_node,
                        short_channel_id=short_channel_id,
                        fee_base_msat=fee_base_msat,
                        fee_proportional_millionths=fee_proportional_millionths,
                        cltv_delta=cltv_delta,
                        node_features=node_info.features if node_info else 0)
                hint_edges.append(route_edge)
                start_node = end_node
        # Hints from different nodes may use the same scid alias. Those are different channels: give each
        # of them a local short_channel_id, which only depends on the alias and the nodes, so that their
        # blacklist entries and liquidity hints stay with them, whatever the (shuffled) order of the hints.
        pairs_for_scid = defaultdict(set)
        for route_edge in hint_edges:
            pairs_for_scid[route_edge.short_channel_id].add((route_edge.start_node, route_edge.end_node))
        taken = set(pairs_for_scid)
        local_scids = {}
        for route_edge in hint_edges:
            scid = route_edge.short_channel_id
            # an edge from us keeps its scid: the first channel of a route has to be one of ours
            if len(pairs_for_scid[scid]) > 1 and route_edge.start_node != self.node_keypair.pubkey:
                key = (scid, route_edge.start_node, route_edge.end_node)
                if key not in local_scids:
                    local_scids[key] = local_scid_for_route_hint(
                        scid, route_edge.start_node, route_edge.end_node, taken=taken)
                    taken.add(local_scids[key])
                route_edge = dataclasses.replace(
                    route_edge, short_channel_id=local_scids[key], onion_short_channel_id=scid)
            private_route_edges[route_edge.short_channel_id] = route_edge
        # now find a route, end to end: between us and the recipient
        find_route = partial(
            self.network.path_finder.find_route,
            nodeA=self.node_keypair.pubkey,
            nodeB=invoice_pubkey,
            invoice_amount_msat=amount_msat,
            path=full_path,
            my_sending_channels=my_sending_channels,
            private_route_edges=private_route_edges,
            dry_directions=dry_directions,
            refused_ways_in=refused_ways_in,
            price_climb=price_climb)
        search_info = {}
        try:
            route = find_route(max_fee_msat=max_fee_msat, penalty_weight=penalty_weight, search_info=search_info)
            if not route and search_info.get('budget_pruned'):
                # (if no path was left out for its fees, there is none at all)
                # Path finding keeps one path per node, so it can miss a path within the budget
                # that costs more in penalties. The path with the lowest fees (the penalties only
                # breaking ties) tells whether there is one: if it exceeds the budget, so does any
                # other that path finding can find, and the caller can tell that the budget is the problem.
                # (Platurum BR-709: with discounts for a way in, it may rarely miss a cheaper one: LNPathFinder says why)
                self.logger.info(
                    f"no path found within the fee budget of {max_fee_msat} msat. "
                    f"looking for the path with the lowest fees, without the budget")
                route = find_route(penalty_weight=0)
                if route and _route_fee_msat(route, amount_msat) <= max_fee_msat:
                    # there is one: prefer a path that still takes the penalties into account
                    lower_weight = 0.25 * penalty_weight
                    self.logger.info(f"it is within the budget. looking again with the penalties weighted {lower_weight}")
                    route = find_route(max_fee_msat=max_fee_msat, penalty_weight=lower_weight) or route
        except NoChannelPolicy as e:
            raise NoPathFound() from e
        if not route:
            raise NoPathFound()
        assert len(route) > 0
        if route[-1].end_node != invoice_pubkey:
            raise LNPathInconsistent("last node_id != invoice pubkey")
        # add features from invoice
        route[-1].node_features |= invoice_features
        return route

    def _prepare_invoice_features(self, base_features: LnFeatures, *, amount_msat: Optional[int]) -> LnFeatures:
        if not all((not c.is_open() or c.is_frozen_for_receiving()) or self.is_trampoline_peer(c.node_id) \
                        for c in self.channels.values()):
            base_features &= ~ LnFeatures.OPTION_TRAMPOLINE_ROUTING_OPT_ELECTRUM
        needs_jit: bool = self.receive_requires_jit_channel(amount_msat)
        if needs_jit:
            # jit only works with single htlcs, mpp will cause LSP to open channels for each htlc
            base_features &= ~ LnFeatures.BASIC_MPP_OPT & ~ LnFeatures.BASIC_MPP_REQ
        return base_features

    def clear_invoices_cache(self):
        self._bolt11_cache.clear()

    def get_bolt11_invoice(
            self, *,
            payment_info: PaymentInfo,
            message: str,
            fallback_address: Optional[str],
            channels: Optional[Sequence[Channel]] = None,
    ) -> Tuple[BOLT11Addr, str]:
        amount_msat = payment_info.amount_msat
        pair = self._bolt11_cache.get(payment_info.payment_hash)
        if pair:
            lnaddr, invoice = pair
            assert lnaddr.get_amount_msat() == amount_msat
            return pair

        assert amount_msat is None or amount_msat > 0
        timestamp = int(time.time())
        routing_hints = self.calc_routing_hints_for_invoice(
            amount_msat,
            channels=channels,
            # if the invoice_features signal trampoline support all included r_tags should support trampoline forwarding
            # TODO: make invoice_features dynamic depending on available trampoline channels
            only_trampoline=payment_info.invoice_features.supports(LnFeatures.OPTION_TRAMPOLINE_ROUTING_OPT_ELECTRUM),
        )
        formatted_r_hints = BOLT11Addr.format_bolt11_routing_info_as_human_readable(routing_hints, has_explicit_r_tagtype=True)
        self.logger.info(f"creating bolt11 invoice with routing_hints: {formatted_r_hints}, sat: {(amount_msat or 0) // 1000}")
        payment_secret = self.get_payment_secret(payment_info.payment_hash)
        amount_btc = amount_msat/Decimal(COIN*1000) if amount_msat else None
        min_final_cltv_delta = payment_info.min_final_cltv_delta + MIN_FINAL_CLTV_DELTA_BUFFER_INVOICE
        lnaddr = BOLT11Addr(
            paymenthash=payment_info.payment_hash,
            amount=amount_btc,
            tags=[
                ('d', message),
                ('c', min_final_cltv_delta),
                ('x', payment_info.expiry_delay),
                ('9', payment_info.invoice_features),
                ('f', fallback_address),
            ] + routing_hints,
            date=timestamp,
            payment_secret=payment_secret)
        invoice = encode_bolt11_invoice(lnaddr, self.node_keypair.privkey)
        pair = lnaddr, invoice
        self._bolt11_cache[payment_info.payment_hash] = pair
        return pair

    def get_payment_secret(self, payment_hash):
        return sha256(sha256(self.payment_secret_key) + payment_hash)

    def _get_payment_key(self, payment_hash: bytes) -> bytes:
        """Return payment bucket key.
        We bucket htlcs based on payment_hash+payment_secret. payment_secret is included
        as it changes over a trampoline path (in the outer onion), and these paths can overlap.
        """
        payment_secret = self.get_payment_secret(payment_hash)
        return payment_hash + payment_secret

    def create_payment_info(
        self, *,
        amount_msat: Optional[int],
        min_final_cltv_delta: Optional[int] = None,
        exp_delay: int = LN_EXPIRY_NEVER,
        write_to_disk=True
    ) -> bytes:
        if amount_msat == 0:
            raise ValueError("amount_msat must not be 0. Use None instead.")
        payment_preimage = crandom.get_rand_bytes(32)
        payment_hash = sha256(payment_preimage)
        min_final_cltv_delta = min_final_cltv_delta or MIN_FINAL_CLTV_DELTA_ACCEPTED
        invoice_features = self._prepare_invoice_features(self.features.for_bolt11_invoice(), amount_msat=amount_msat)
        info = PaymentInfo(
            payment_hash=payment_hash,
            amount_msat=amount_msat,
            direction=RECEIVED,
            status=PR_UNPAID,
            min_final_cltv_delta=min_final_cltv_delta,
            expiry_delay=exp_delay or LN_EXPIRY_NEVER,
            invoice_features=invoice_features,
        )
        self.save_preimage(payment_hash, payment_preimage, write_to_disk=False)
        self.save_payment_info(info, write_to_disk=False)
        if write_to_disk:
            self.wallet.save_db()
        return payment_hash

    def bundle_payments(self, hash_list: Sequence[bytes]) -> None:
        """Bundle together a list of payment_hashes, for atomicity, so that either
        - all gets fulfilled, or
        - none of them gets fulfilled.
        (we are the recipient of this payment)
        note: payment bundles are kept only in-memory. if the process restarts the bundle is dissolved and the
              payments with known preimage will get settled immediately independent of the other parts status.
              For swaps specifically this is fine as only swapservers receive a (bundled) trusted prepayment. Swapservers
              are long-running daemon and the risk of them restarting mid-swap and claiming a prepayment for an
              otherwise failing swap is negligible.
        """
        payment_keys = [self._get_payment_key(x) for x in hash_list]
        with self.lock:
            # We maintain two maps.
            #   map1: payment_key -> bundle_key=canon_pkey (canonically smallest among pkeys)
            #   map2: bundle_key -> list of pkeys in bundle
            # assumption: bundles are immutable, so no adding extra pkeys after-the-fact
            canon_pkey = min(payment_keys)
            for pkey in payment_keys:
                assert pkey not in self._payment_bundles_pkey_to_canon
            for pkey in payment_keys:
                self._payment_bundles_pkey_to_canon[pkey] = canon_pkey
            self._payment_bundles_canon_to_pkeylist[canon_pkey] = tuple(payment_keys)

    def has_payment_bundle(self, payment_hash: bytes) -> bool:
        return bool(self.get_payment_bundle(self._get_payment_key(payment_hash)))

    def get_payment_bundle(self, payment_key: Union[bytes, str]) -> Sequence[bytes]:
        with self.lock:
            if isinstance(payment_key, str):
                try:
                    payment_key = bytes.fromhex(payment_key)
                except ValueError:
                    # might be a forwarding payment_key which is not hex and will never have a bundle
                    return []
            canon_pkey =  self._payment_bundles_pkey_to_canon.get(payment_key)
            if canon_pkey is None:
                return []
            return self._payment_bundles_canon_to_pkeylist[canon_pkey]

    def is_payment_bundle_complete(self, any_payment_key: str) -> bool:
        """
        complete means a htlc set is available for each payment key of the payment bundle and
        all htlc sets have a resolution >= COMPLETE (we got the whole payment bundle amount)
        """
        # get all payment keys covered by this bundle
        bundle_payment_keys = self.get_payment_bundle(any_payment_key)
        if not bundle_payment_keys:  # there is no payment bundle
            return True
        for payment_key in bundle_payment_keys:
            mpp_set = self.received_mpp_htlcs.get(payment_key.hex())
            if mpp_set is None:
                # payment bundle is missing htlc set for payment request
                # it might have already been failed and deleted
                return False
            elif mpp_set.resolution not in (RecvMPPResolution.COMPLETE, RecvMPPResolution.SETTLING):
                return False
        return True

    def delete_payment_bundle(
        self, *,
        payment_hash: Optional[bytes] = None,
        payment_key: Optional[bytes] = None,
    ) -> None:
        assert (payment_hash is not None) ^ (payment_key is not None), \
                    "must provide exactly one of (payment_hash, payment_key)"
        if not payment_key:
            payment_key = self._get_payment_key(payment_hash)
        with self.lock:
            canon_pkey = self._payment_bundles_pkey_to_canon.get(payment_key)
            if canon_pkey is None:  # is it ok for bundle to be missing??
                return
            pkey_list = self._payment_bundles_canon_to_pkeylist[canon_pkey]
            for pkey in pkey_list:
                del self._payment_bundles_pkey_to_canon[pkey]
            del self._payment_bundles_canon_to_pkeylist[canon_pkey]

    def save_preimage(
        self,
        payment_hash: bytes,
        preimage: bytes,
        *,
        write_to_disk: bool = True,
        mark_as_public: bool = False,  # see is_preimage_public
    ):
        assert isinstance(payment_hash, bytes), f"expected bytes, but got {type(payment_hash)}"
        assert isinstance(preimage, bytes), f"expected bytes, but got {type(preimage)}"
        if sha256(preimage) != payment_hash:
            raise Exception("tried to save incorrect preimage for payment_hash")
        old_tuple = _, old_is_public = self._preimages.get(payment_hash.hex(), (None, False))
        mark_as_public |= old_is_public  # disallow True->False transition
        # sanity checks and conversions done.
        new_tuple = preimage.hex(), mark_as_public
        if old_tuple == new_tuple:  # no change
            return
        self.logger.debug(f"saving preimage for {payment_hash.hex()} (public={mark_as_public})")
        self._preimages[payment_hash.hex()] = new_tuple
        if write_to_disk:
            self.wallet.save_db()
        if mark_as_public and payment_hash in self._payment_failure_reasons and self.has_unresolved_sent_htlcs(payment_hash):
            # Platurum (BR-786): held_payment_failure tells the reason no more: an open invoice page reads it again
            util.trigger_callback('invoice_status', self.wallet, payment_hash.hex(), PR_INFLIGHT)

    def get_preimage(self, payment_hash: bytes) -> Optional[bytes]:
        assert isinstance(payment_hash, bytes), f"expected bytes, but got {type(payment_hash)}"
        preimage_hex, _ = self._preimages.get(payment_hash.hex(), (None, None))
        if preimage_hex is None:
            return None
        preimage_bytes = bytes.fromhex(preimage_hex)
        if sha256(preimage_bytes) != payment_hash:
            raise Exception("found incorrect preimage for payment_hash")
        return preimage_bytes

    def get_preimage_hex(self, payment_hash: str) -> Optional[str]:
        preimage_bytes = self.get_preimage(bytes.fromhex(payment_hash)) or b""
        return preimage_bytes.hex() or None

    def is_preimage_public(self, payment_hash: bytes) -> bool:
        """If another LN node knows a preimage besides us, we consider it public.
        If a preimage is public, it is safe to reveal it in an arbitrary context.

        For example, if there is a pending incoming partial MPP for an invoice we created,
        we must not reveal the preimage, otherwise we will get paid less than invoice amount.
        What if there is a force-close around that time? When is it safe to reveal the preimage on-chain?
        e.g. if we already revealed the preimage either offchain or onchain, it is fine to reveal it again.
        """
        assert isinstance(payment_hash, bytes), f"expected bytes, but got {type(payment_hash)}"
        preimage_hex, is_public = self._preimages.get(payment_hash.hex(), (None, None))
        return bool(is_public)

    def get_payment_info(self, payment_hash: bytes, *, direction: lnutil.Direction) -> Optional[PaymentInfo]:
        """returns None if payment_hash is a payment we are forwarding"""
        key = PaymentInfo.calc_db_key(payment_hash_hex=payment_hash.hex(), direction=direction)
        with self.lock:
            if key in self.payment_info:
                stored_tuple = self.payment_info[key]
                amount_msat, status, min_final_cltv_delta, expiry_delay, creation_ts, invoice_features = stored_tuple
                return PaymentInfo(
                    payment_hash=payment_hash,
                    amount_msat=amount_msat,
                    direction=direction,
                    status=status,
                    min_final_cltv_delta=min_final_cltv_delta,
                    expiry_delay=expiry_delay,
                    creation_ts=creation_ts,
                    invoice_features=LnFeatures(invoice_features),
                )
            return None

    def add_payment_info_for_hold_invoice(
        self,
        payment_hash: bytes, *,
        lightning_amount_sat: Optional[int],
        min_final_cltv_delta: int,
        exp_delay: int,
    ):
        amount_msat = lightning_amount_sat * 1000 if lightning_amount_sat else None
        info = PaymentInfo(
            payment_hash=payment_hash,
            amount_msat=amount_msat,
            direction=RECEIVED,
            status=PR_UNPAID,
            min_final_cltv_delta=min_final_cltv_delta,
            expiry_delay=exp_delay,
            invoice_features=self._prepare_invoice_features(self.features.for_bolt11_invoice(), amount_msat=amount_msat),
        )
        self.save_payment_info(info, write_to_disk=False)

    def register_hold_invoice(self, payment_hash: bytes, cb: Callable[[bytes], Awaitable[None]]):
        assert self.get_preimage(payment_hash) is None, "hold invoice cb won't get called if preimage is already set"
        self.hold_invoice_callbacks[payment_hash] = cb

    def unregister_hold_invoice(self, payment_hash: bytes):
        self.hold_invoice_callbacks.pop(payment_hash, None)
        payment_key = self._get_payment_key(payment_hash).hex()
        if payment_key in self.received_mpp_htlcs:
            if self.get_preimage(payment_hash) is None:
                # the pending mpp set can be failed as we don't have the preimage to settle it
                self.set_mpp_resolution(payment_key, RecvMPPResolution.FAILED)

    def save_payment_info(self, info: PaymentInfo, *, write_to_disk: bool = True) -> None:
        assert info.status in SAVED_PR_STATUS
        with self.lock:
            if old_info := self.get_payment_info(payment_hash=info.payment_hash, direction=info.direction):
                if info == old_info:
                    return  # already saved
                if info.direction == SENT and old_info.status in (PR_UNPAID, PR_FAILED):
                    # allow saving of newer PaymentInfo if it is a sending attempt and the previous
                    # payment failed or was not yet attempted
                    old_info = dataclasses.replace(
                        old_info,
                        creation_ts=info.creation_ts,
                        status=info.status,
                        amount_msat=info.amount_msat,  # might retrying to pay 0 amount invoice
                    )
                if info != dataclasses.replace(old_info, status=info.status):
                    # differs more than in status. let's fail
                    raise Exception(f"payment_hash already in use: {info=} != {old_info=}")
            v = info.amount_msat, info.status, info.min_final_cltv_delta, info.expiry_delay, info.creation_ts, int(info.invoice_features)
            self.payment_info[info.db_key] = v
        if write_to_disk:
            self.wallet.save_db()

    def update_or_create_mpp_with_received_htlc(
        self,
        *,
        payment_key: str,
        channel_id: bytes,
        htlc: UpdateAddHtlc,
        unprocessed_onion_packet: str,
    ):
        # Payment key creation:
        #   * for regular forwarded htlcs -> "scid.hex() + ':%d' % htlc_id" [htlc key]
        #   * for trampoline forwarding -> "payment hash + payment secret from outer onion"
        #   * for final non-trampoline htlcs (we are receiver) -> "payment hash + payment secret from onion"
        #   * for final trampoline htlcs (we are receiver) -> 2. step grouping:
        #           1. grouping of htlcs by "payments hash + outer onion payment secret", a 'multi-trampoline mpp part'.
        #           2. once the set of step 1. is COMPLETE (amount_fwd outer onion >= total_amt outer onion)
        #              the htlcs get moved to the parent mpp set (created once first part is complete) grouped by:
        #              "payment_hash + inner onion payment secret (the one in the invoice)"
        #              After moving the htlcs the first set gets deleted.
        #
        # Add the validated htlc to the htlc set associated with the payment key.
        # If no set exists, a new set in WAITING state is created.
        mpp_status = self.received_mpp_htlcs.get(payment_key)
        if mpp_status is None:
            self.logger.debug(f"creating new mpp set for {payment_key=}")
            mpp_status = ReceivedMPPStatus(
                resolution=RecvMPPResolution.WAITING,
                htlcs=frozenset(),
            )

        if mpp_status.resolution > RecvMPPResolution.WAITING:
            # we are getting a htlc for a set that is not in WAITING state, it cannot be safely added
            self.logger.info(f"htlc set cannot accept htlc, failing htlc: {channel_id=} {htlc.htlc_id=}")
            if mpp_status.resolution == RecvMPPResolution.EXPIRED:
                raise OnionRoutingFailure(code=OnionFailureCode.MPP_TIMEOUT, data=b'')
            raise OnionRoutingFailure(
                code=OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS,
                data=htlc.amount_msat.to_bytes(8, byteorder="big"),
            )

        new_htlc = ReceivedMPPHtlc(
            channel_id=channel_id,
            htlc=htlc,
            unprocessed_onion=unprocessed_onion_packet,
        )
        assert new_htlc not in mpp_status.htlcs, "each htlc should make it here only once?"
        assert isinstance(unprocessed_onion_packet, str)
        new_htlcs = set(mpp_status.htlcs)
        new_htlcs.add(new_htlc)
        self.received_mpp_htlcs[payment_key] = mpp_status._replace(htlcs=frozenset(new_htlcs))

    def set_mpp_resolution(self, payment_key: str, new_resolution: RecvMPPResolution) -> ReceivedMPPStatus:
        mpp_status = self.received_mpp_htlcs[payment_key]
        if mpp_status.resolution == new_resolution:
            return mpp_status
        if not (mpp_status.resolution, new_resolution) in lnutil.allowed_mpp_set_transitions:
            raise ValueError(f'forbidden mpp set transition: {mpp_status.resolution} -> {new_resolution}')
        self.logger.info(f'set_mpp_resolution {new_resolution.name} {len(mpp_status.htlcs)=}: {payment_key=}')
        self.received_mpp_htlcs[payment_key] = mpp_status._replace(resolution=new_resolution)
        self.wallet.save_db()
        return self.received_mpp_htlcs[payment_key]

    def set_htlc_set_error(
        self,
        payment_key: str,
        error: Union[bytes, OnionFailureCode, OnionRoutingFailure],
    ) -> Optional[Tuple[Optional[bytes], Optional[OnionFailureCode | int], Optional[bytes]]]:
        """
        handles different types of errors and sets the htlc set to failed, then returns a more
        structured tuple of error types which can then be used to fail the htlc set
        """
        htlc_set = self.received_mpp_htlcs[payment_key]
        assert htlc_set.resolution != RecvMPPResolution.SETTLING
        raw_error, error_code, error_data = None, None, None
        if isinstance(error, bytes):
            raw_error = error
        elif isinstance(error, OnionFailureCode):
            error_code = error
        elif isinstance(error, OnionRoutingFailure):
            error_code, error_data = OnionFailureCode.from_int(error.code), error.data
        else:
            raise ValueError(f"invalid error type: {repr(error)}")

        if error_code == OnionFailureCode.MPP_TIMEOUT:
            self.set_mpp_resolution(payment_key=payment_key, new_resolution=RecvMPPResolution.EXPIRED)
        else:
            self.set_mpp_resolution(payment_key=payment_key, new_resolution=RecvMPPResolution.FAILED)

        return raw_error, error_code, error_data

    def get_mpp_resolution(self, payment_hash: bytes) -> Optional[RecvMPPResolution]:
        payment_key = self._get_payment_key(payment_hash)
        status = self.received_mpp_htlcs.get(payment_key.hex())
        return status.resolution if status else None

    def is_complete_mpp(self, payment_hash: bytes) -> bool:
        resolution = self.get_mpp_resolution(payment_hash)
        if resolution is not None:
            return resolution in (RecvMPPResolution.COMPLETE, RecvMPPResolution.SETTLING)
        return False

    def get_payment_mpp_amount_msat(self, payment_hash: bytes) -> Optional[int]:
        """Returns the received mpp amount for given payment hash."""
        payment_key = self._get_payment_key(payment_hash)
        total_msat = self.get_mpp_amounts(payment_key)
        if not total_msat:
            return None
        return total_msat

    def get_mpp_amounts(self, payment_key: bytes) -> Optional[int]:
        """Returns total received amount or None."""
        mpp_status = self.received_mpp_htlcs.get(payment_key.hex())
        if not mpp_status:
            return None
        total = sum([mpp_htlc.htlc.amount_msat for mpp_htlc in mpp_status.htlcs])
        return total

    def cleanup_mpp(self) -> None:
        """
        Remove the htlcs of ended channels from the sets of received htlcs, and the sets that have none left.
        Usually they get removed in htlc_switch after all htlcs of the set are resolved,
        however if there is a force close with pending htlcs they need to be removed after the channel
        is closed.
        Platurum (BR-782): in whatever state the set is. No peer might have connected between the arrival of the htlcs
        and the end of their channel, and then the set is still WAITING.
        Called when a channel gets REDEEMED or is removed, and when the wallet is opened.
        """
        for payment_key_hex, mpp_status in list(self.received_mpp_htlcs.items()):
            try:
                kept = frozenset(
                    mpp_htlc for mpp_htlc in mpp_status.htlcs if self._is_mpp_htlc_still_needed(mpp_status, mpp_htlc))
                if len(kept) == len(mpp_status.htlcs) > 0:
                    continue
                self.logger.info(f'cleanup_mpp: {mpp_status.resolution.name} MPP {payment_key_hex}: '
                                 f'keeping {len(kept)} of {len(mpp_status.htlcs)} htlcs')
                if kept:
                    self.received_mpp_htlcs[payment_key_hex] = mpp_status._replace(htlcs=kept)
                else:
                    del self.received_mpp_htlcs[payment_key_hex]
                    self.maybe_cleanup_forwarding(payment_key_hex)
            except Exception:
                # one damaged set must not keep the wallet from opening, nor the other sets from being cleaned
                self.logger.exception(f'cleanup_mpp: cannot clean MPP {payment_key_hex}')

    def _is_mpp_htlc_still_needed(self, mpp_status: ReceivedMPPStatus, mpp_htlc: ReceivedMPPHtlc) -> bool:
        chan = self._channels.get(mpp_htlc.channel_id)
        if chan is None:
            return False
        if not chan.is_redeemed():
            return True  # to be settled or failed, or lnsweep needs the set
        # A REDEEMED channel can be CLOSED again (see reopen_redeemed_channel). lnsweep then reveals the preimage of a set
        # that is complete, or one that is public already: that one it does not need the set for.
        return (mpp_status.resolution in (RecvMPPResolution.COMPLETE, RecvMPPResolution.SETTLING)
                and not self.is_preimage_public(mpp_status.get_payment_hash()))

    def maybe_cleanup_forwarding(self, payment_key_hex: str) -> None:
        self.reported_htlc_set_errors.pop(payment_key_hex, None)
        self.active_forwardings.pop(payment_key_hex, None)
        self.forwarding_failures.pop(payment_key_hex, None)

    def get_payment_status(self, payment_hash: bytes, *, direction: lnutil.Direction) -> int:
        info = self.get_payment_info(payment_hash, direction=direction)
        return info.status if info else PR_UNPAID

    def get_invoice_status(self, invoice: BaseInvoice) -> int:
        invoice_id = invoice.rhash
        assert isinstance(invoice, (Request, Invoice)), type(invoice)
        direction = RECEIVED if isinstance(invoice, Request) else SENT
        status = self.get_payment_status(bfh(invoice_id), direction=direction)
        if status == PR_UNPAID and invoice_id in self.inflight_payments:
            return PR_INFLIGHT
        # status may be PR_FAILED
        if status == PR_UNPAID and invoice_id in self.logs:
            status = PR_FAILED
        return status

    def set_invoice_status(self, key: str, status: int) -> None:
        if status == PR_INFLIGHT:
            self.inflight_payments.add(key)
        elif key in self.inflight_payments:
            self.inflight_payments.remove(key)
        if status in SAVED_PR_STATUS:
            self.set_payment_status(bfh(key), status, direction=SENT)
        util.trigger_callback('invoice_status', self.wallet, key, status)
        self.logger.info(f"set_invoice_status {key}: {status}")
        # liquidity changed
        self.clear_invoices_cache()

    def set_request_status(self, payment_hash: bytes, status: int) -> None:
        if self.get_payment_status(payment_hash, direction=RECEIVED) == status:
            return
        self.set_payment_status(payment_hash, status, direction=RECEIVED)
        request_id = payment_hash.hex()
        req = self.wallet.get_request(request_id)
        if req is None:
            return
        util.trigger_callback('request_status', self.wallet, request_id, status)

    def set_payment_status(self, payment_hash: bytes, status: int, *, direction: lnutil.Direction) -> None:
        info = self.get_payment_info(payment_hash, direction=direction)
        if info is None:
            # if we are forwarding
            return
        info = dataclasses.replace(info, status=status)
        self.save_payment_info(info)

    def is_forwarded_htlc(self, htlc_key) -> Optional[str]:
        """Returns whether this was a forwarded HTLC."""
        for payment_key, htlcs in self.active_forwardings.items():
            if htlc_key in htlcs:
                return payment_key
        return None

    def notify_upstream_peer(self, htlc_key: str) -> None:
        """Called when an HTLC we offered on chan gets irrevocably fulfilled or failed.
        If we find this was a forwarded HTLC, the upstream peer is notified.
        """
        upstream_key = self.downstream_to_upstream_htlc.pop(htlc_key, None)
        if not upstream_key:
            return
        upstream_chan_scid, _ = deserialize_htlc_key(upstream_key)
        upstream_chan = self.get_channel_by_short_id(upstream_chan_scid)
        upstream_peer = self.lnpeermgr.get_peer_by_pubkey(upstream_chan.node_id) if upstream_chan else None
        if upstream_peer:
            upstream_peer.downstream_htlc_resolved_event.set()
            upstream_peer.downstream_htlc_resolved_event.clear()

    def _set_sent_payment_succeeded(self, payment_hash: bytes) -> None:
        key = payment_hash.hex()
        # (pay-honest-end D2) a part held after the session failed may still be fulfilled: the payment is not failed
        self._payment_failure_reasons.pop(payment_hash, None)
        info = self.get_payment_info(payment_hash, direction=SENT)
        if info is not None and info.status != PR_PAID:
            self.set_invoice_status(key, PR_PAID)
            util.trigger_callback('payment_succeeded', self.wallet, key)

    def _set_sent_payment_failed(self, payment_hash: bytes, *, reason: str = '') -> None:
        key = payment_hash.hex()
        if self.has_unresolved_sent_htlcs(payment_hash):
            self.logger.debug(f"not setting payment {payment_hash.hex()} failed yet, still has pending htlcs")
            # Platurum (BR-476, track pay-honest-end D3): the invoice page reads the kept reason again (it stays in
            # flight until the parts resolve)
            if key in self.inflight_payments:
                util.trigger_callback('invoice_status', self.wallet, key, PR_INFLIGHT)
            return
        info = self.get_payment_info(payment_hash, direction=SENT)
        # note: if a htlc got fulfilled, htlc_fulfilled has set the status to PR_PAID already
        if info is not None and (info.status == PR_UNPAID and key in self.inflight_payments):
            # invoice status is PR_INFLIGHT, set it to PR_UNPAID
            self.set_invoice_status(key, PR_UNPAID)
            # Platurum (BR-394; BR-442, track pay-honest-end D2 + check E4): the reason chosen when the session ended
            # wins over the caller's; with none at all the session did not run in this process (an app restart)
            kept_reason = self._payment_failure_reasons.pop(payment_hash, '')
            util.trigger_callback('payment_failed', self.wallet, key,
                                  kept_reason or reason or _payment_failure_text(_FAILED_UNKNOWN))

    def _payment_end_reason(
            self, paysession: PaySession, e: PaymentFailure, *, ending_htlc: Optional[HtlcLog], gave_up: bool,
            weak_connection: bool = False,
    ) -> str:
        """Platurum (BR-476/BR-442, track pay-honest-end, plan v2 D2 + E1): the reason, in the user's words, that a
        session of our own payment ended with e. First a final answer: the recipient's only way in (BR-394) or the
        recipient's own answer (other than its MPP timeout); then our connection (BR-734); then why part of the amount was
        never sent; then how the payment ended."""
        if isinstance(e, RecipientUnavailable):
            return str(e)
        if isinstance(e, BlindedPathsExhausted):
            # Platurum (BR-615, A4): the end of the owner's order, unless pay_bolt12_offer goes on with a new invoice
            return str(RecipientUnavailable())
        if ending_htlc is not None:
            failure_msg, route, sender_idx = ending_htlc.failure_msg, ending_htlc.route, ending_htlc.sender_idx
            code = failure_msg.code if failure_msg is not None else None
            if (code != OnionFailureCode.MPP_TIMEOUT and sender_idx is not None and route
                    and sender_idx + 1 >= len(route)):
                return _payment_failure_text(_FAILED_REFUSED) if code in _RECIPIENT_REFUSES else str(e)
        if weak_connection:
            return _payment_failure_text(_FAILED_WEAK_CONNECTION)
        if paysession.unsent_cause is not None:
            return _payment_failure_text(paysession.unsent_cause)
        if ending_htlc is not None:
            if ending_htlc.failure_msg is not None and ending_htlc.failure_msg.code == OnionFailureCode.MPP_TIMEOUT:
                return _payment_failure_text(_FAILED_RELEASED)
            if ending_htlc.sender_idx is None:
                return _payment_failure_text(_FAILED_ON_THE_WAY)
        if gave_up:
            return _payment_failure_text(_FAILED_ON_THE_WAY)
        return str(e) or _payment_failure_text(_FAILED_ON_THE_WAY)

    def _set_waiting_for_parts(self, paysession: PaySession, waiting: bool) -> None:
        """Platurum (pay-honest-end D4): the session waits for parts in flight with part of the amount unsent, or no
        longer; the invoice page is told to read it again"""
        paysession.waiting_for_parts = waiting
        if waiting:
            self._waiting_for_parts.add(paysession.payment_hash)
        else:
            self._waiting_for_parts.discard(paysession.payment_hash)
        util.trigger_callback('invoice_status', self.wallet, paysession.payment_hash.hex(), PR_INFLIGHT)

    def held_payment_failure(self, payment_hash: bytes) -> Optional[str]:
        """Platurum (BR-476, track pay-honest-end D3 + check E3): the reason our payment failed with, while parts of
        it are still in flight after its session ended; None while it is being paid, when nothing is unresolved, or
        when no reason is kept (after a restart its outcome is not known). BR-786: nor while the preimage is public. Mostly a part
        in flight brought it, and the invoice will be paid when our partner signs; if it was public before the payment, the
        reason is told when the last part comes back. Read from the GUI's thread."""
        if payment_hash in self._paying or self.is_preimage_public(payment_hash):
            return None
        reason = self._payment_failure_reasons.get(payment_hash)
        if not reason:
            return None
        return reason if self.has_unresolved_sent_htlcs(payment_hash) else None

    def payment_wait_note(self, payment_hash: bytes) -> Optional[str]:
        """Platurum (pay-honest-end D4 + check E12): what the invoice page says while the session of our payment
        waits for parts in flight with part of the amount unsent; None otherwise. Read from the GUI's thread."""
        if payment_hash not in self._waiting_for_parts:
            return None
        return (_('Payment in progress...') + ' '
                + _('The rest of the amount cannot be sent yet; waiting for the parts on the way to come back.'))

    def htlc_fulfilled(self, chan: Channel, payment_hash: bytes, htlc_id: int):
        """Called when an HTLC *WE proposed* becomes irrevocably fulfilled."""
        # note: this may be called several times for the same htlc

        util.trigger_callback('htlc_fulfilled', payment_hash, chan, htlc_id)
        htlc_key = serialize_htlc_key(chan.get_scid_or_local_alias(), htlc_id)
        fw_key = self.is_forwarded_htlc(htlc_key)
        if fw_key:
            fw_htlcs = self.active_forwardings[fw_key]
            fw_htlcs.remove(htlc_key)

        shi = self.sent_htlcs_info.get((payment_hash, chan.short_channel_id, htlc_id))
        if shi and htlc_id in chan.onion_keys:
            chan.pop_onion_key(htlc_id)
            if path_finder := self._path_finder():
                self._update_liquidity_hints(
                    path_finder, shi.route,
                    shi.amount_receiver_msat + _blinded_fee_msat(shi.blinded_path, shi.amount_receiver_msat))
                path_finder.update_num_inflight_htlcs(shi.route, add_htlcs=False)
            payment_key = payment_hash + shi.payment_secret_orig
            paysession = self._paysessions[payment_key]
            q = paysession.sent_htlcs_q
            htlc_log = HtlcLog(
                success=True,
                route=shi.route,
                amount_msat=shi.amount_receiver_msat,
                trampoline_fee_level=shi.trampoline_fee_level,
                blinded_path=shi.blinded_path,
                blinded_path_idx=shi.blinded_path_idx)
            q.put_nowait(htlc_log)
            if paysession.can_be_deleted():
                self._paysessions.pop(payment_key)
                paysession_active = False
            else:
                paysession_active = True
            if not fw_key:
                self._set_sent_payment_succeeded(payment_hash)
        else:
            if fw_key:
                paysession_active = False
            else:
                self._set_sent_payment_succeeded(payment_hash)

        if fw_key:
            fw_htlcs = self.active_forwardings[fw_key]
            if len(fw_htlcs) == 0 and not paysession_active:
                self.notify_upstream_peer(htlc_key)

    def htlc_failed(
            self,
            chan: Channel,
            payment_hash: bytes,
            htlc_id: int,
            error_bytes: Optional[bytes],
            failure_message: Optional['OnionRoutingFailure'],
    ):
        """Called when an HTLC *WE proposed* becomes irrevocably failed."""
        # note: this may be called several times for the same htlc

        util.trigger_callback('htlc_failed', payment_hash, chan, htlc_id)
        htlc_key = serialize_htlc_key(chan.get_scid_or_local_alias(), htlc_id)
        fw_key = self.is_forwarded_htlc(htlc_key)
        if fw_key:
            fw_htlcs = self.active_forwardings[fw_key]
            fw_htlcs.remove(htlc_key)

        shi = self.sent_htlcs_info.get((payment_hash, chan.short_channel_id, htlc_id))
        if shi and htlc_id in chan.onion_keys:
            onion_key = chan.pop_onion_key(htlc_id)
            if self.network.path_finder:
                self.network.path_finder.update_num_inflight_htlcs(shi.route, add_htlcs=False)
            payment_okey = payment_hash + shi.payment_secret_orig
            paysession = self._paysessions[payment_okey]
            q = paysession.sent_htlcs_q
            # detect if it is part of a bucket
            # if yes, wait until the bucket completely failed
            route = shi.route
            if error_bytes or failure_message is None:
                # (Platurum, BR-789: also a reason of 0 bytes, or none kept: as any other that cannot be decoded)
                # TODO "decode_onion_error" might raise, catch and maybe blacklist/penalise someone?
                try:
                    failure_message, sender_idx = decode_onion_error(
                        error_bytes or b'',
                        [x.node_id for x in route],
                        onion_key)
                except Exception as e:
                    self.logger.warning(f"failed to decode onion error for htlc {htlc_id}", exc_info=True)
                    sender_idx = None
                    failure_message = OnionRoutingFailure(OnionFailureCode.INVALID_ONION_PAYLOAD, str(e).encode())
            else:
                # probably got "update_fail_malformed_htlc". well... who to penalise now?
                sender_idx = None
            self.logger.info(f"htlc_failed {failure_message}")
            amount_receiver_msat = paysession.on_htlc_fail_get_fail_amt_to_propagate(shi)
            if amount_receiver_msat is None:
                return
            if shi.trampoline_route:
                route = shi.trampoline_route
            htlc_log = HtlcLog(
                success=False,
                route=route,
                amount_msat=amount_receiver_msat,
                error_bytes=error_bytes,
                failure_msg=failure_message,
                sender_idx=sender_idx,
                trampoline_fee_level=shi.trampoline_fee_level,
                blinded_path=shi.blinded_path,
                blinded_path_idx=shi.blinded_path_idx)
            q.put_nowait(htlc_log)
            if paysession.can_be_deleted():
                self._paysessions.pop(payment_okey)
                paysession_active = False
            else:
                paysession_active = True
            if not fw_key and not paysession.is_active:
                self._set_sent_payment_failed(payment_hash)
        else:
            if fw_key:
                paysession_active = False
            else:
                self.logger.info(f"received unknown htlc_failed, probably from previous session (phash={payment_hash.hex()})")
                self._set_sent_payment_failed(payment_hash)

        if fw_key:
            fw_htlcs = self.active_forwardings[fw_key]
            can_forward_failure = (len(fw_htlcs) == 0) and not paysession_active
            if can_forward_failure:
                self.logger.info(f'htlc_failed: save_forwarding_failure (phash={payment_hash.hex()})')
                self.save_forwarding_failure(fw_key, error_bytes=error_bytes, failure_message=failure_message)
                self.notify_upstream_peer(htlc_key)
            else:
                self.logger.info(f'htlc_failed: waiting for other htlcs to fail (phash={payment_hash.hex()})')

    def _hint_channels_for_invoice(self, amount_msat: Optional[int]) -> List[Channel]:
        """Platurum (BR-275, plan can-receive v3 D1; BR-290, plan receive-parts v1 D2): the channels an invoice names in
        its route hints, at most 10 in all — first the ACTIVE picks, then today's picks not named yet
        (get_channels_for_receiving with include_disconnected=True, in its order).
        The active picks: for an invoice without amount, or an amount some active channel takes in one part (up to X,
        «Can receive»), the active channels as get_channels_for_receiving() selects them for "Can receive" (its 0.2
        cut-off and cap over the active channels only); for an amount no active channel takes in one part (above X),
        M's set, all of it (_receive_parts_channels(): every candidate taking at least MIN_PART_SIZE_MSAT, the 10
        largest), instead of the cut-off, which can leave out a channel M counts.
        Today's picks after them are the channels that are not active and — above X only — an active channel M does
        not count that the 0.2 walk keeps (one taking less than MIN_PART_SIZE_MSAT; up to X an active channel of
        today's list is always among the active picks); a channel whose peer came back between the reads (lnpeer
        writes peer_state outside this lock) stays in: there is no is_active() filter. Without the active-first order
        ten offline channels larger than the largest active one filled the cap, and an invoice for the figure the
        wallet shows carried only offline hints. Up to X (and without amount) with every channel active, or none, the
        set is the same as before BR-275."""
        with self.lock:
            # Platurum (BR-290, plan receive-parts v1 D2 + check E1): an amount no active channel takes in one part is
            # named by every channel M counts, all of them first (M's set), instead of the 0.2 cut-off (today's list
            # names every active channel that takes the amount in one part: none does exactly when the amount is above
            # X); today's picks follow
            active = list(self.get_channels_for_receiving(amount_msat=amount_msat))
            if amount_msat and not any(chan.available_to_spend(REMOTE) >= amount_msat for chan in active):
                active = list(self._receive_parts_channels())
            taken = set(id(chan) for chan in active)
            rest = [chan for chan in self.get_channels_for_receiving(amount_msat=amount_msat, include_disconnected=True)
                    if id(chan) not in taken]
        return (active + rest)[:10]

    def calc_routing_hints_for_invoice(self, amount_msat: Optional[int], *, channels=None, only_trampoline: bool = False):
        """calculate routing hints (BOLT-11 'r' field)"""
        routing_hints = []
        if self.receive_requires_jit_channel(amount_msat):
            self.logger.debug(f"will request just-in-time channel")
            node_id, rest = extract_nodeid(self.config.ZEROCONF_TRUSTED_NODE)
            alias_or_scid = self.get_static_jit_scid_alias()
            routing_hints.append(('r', [(node_id, alias_or_scid, 0, 0, 144)]))
            # no need for more because we cannot receive enough through the others and mpp is disabled for jit
            channels = []
        else:
            if channels is None:
                channels = self._hint_channels_for_invoice(amount_msat)
                random.shuffle(channels)  # let's not leak channel order
            scid_to_my_channels = {
                chan.short_channel_id: chan for chan in channels
                if chan.short_channel_id is not None
            }
        for chan in channels:
            if only_trampoline and not self.is_trampoline_peer(chan.node_id):
                continue
            alias_or_scid = chan.get_remote_scid_alias() or chan.short_channel_id
            assert isinstance(alias_or_scid, bytes), alias_or_scid
            channel_info = get_mychannel_info(chan.short_channel_id, scid_to_my_channels)
            # note: as a fallback, if we don't have a channel update for the
            # incoming direction of our private channel, we fill the invoice with garbage.
            # the sender should still be able to pay us, but will incur an extra round trip
            # (they will get the channel update from the onion error)
            # at least, that's the theory. https://github.com/lightningnetwork/lnd/issues/2066
            fee_base_msat = fee_proportional_millionths = 0
            cltv_delta = 1  # lnd won't even try with zero
            missing_info = True
            if channel_info:
                policy = get_mychannel_policy(channel_info.short_channel_id, chan.node_id, scid_to_my_channels)
                if policy:
                    fee_base_msat = policy.fee_base_msat
                    fee_proportional_millionths = policy.fee_proportional_millionths
                    cltv_delta = policy.cltv_delta
                    missing_info = False
            if missing_info:
                self.logger.info(
                    f"Warning. Missing channel update for our channel {chan.short_channel_id}; "
                    f"filling invoice with incorrect data.")
            routing_hints.append(('r', [(
                chan.node_id,
                alias_or_scid,
                fee_base_msat,
                fee_proportional_millionths,
                cltv_delta)]))
        return routing_hints

    def delete_payment_info(self, payment_hash_hex: str, *, direction: lnutil.Direction):
        # This method is called when an invoice or request is deleted by the user.
        # The GUI only lets the user delete invoices or requests that have not been paid.
        # Once an invoice/request has been paid, it is part of the history,
        # and get_lightning_history assumes that payment_info is there.
        assert self.get_payment_status(bytes.fromhex(payment_hash_hex), direction=direction) != PR_PAID
        with self.lock:
            key = PaymentInfo.calc_db_key(payment_hash_hex=payment_hash_hex, direction=direction)
            self.payment_info.pop(key, None)

    def get_balance(self, *, frozen=False) -> Decimal:
        with self.lock:
            return Decimal(sum(
                chan.balance(LOCAL) if not chan.is_closed() and (chan.is_frozen_for_sending() if frozen else True) else 0
                for chan in self.channels.values())) / 1000

    def lightning_breakdown(self) -> 'LightningBreakdown':
        """Platurum (BR-156): get_balance() channel by channel. Each channel's balance(LOCAL) and frozen flag are read
        ONCE; `total` and `frozen_total` are the sums of exactly those values (the formula of get_balance), so the rows
        and the totals never disagree. Out rows: the channels get_balance leaves out (is_closed()) except REDEEMED."""
        rows, out_rows = [], []
        with self.lock:
            uses_tramp = self.uses_trampoline()
            sending = {c.channel_id for c in self.get_channels_for_sending()}
            for chan in self.channels.values():
                if chan.get_state() == ChannelState.REDEEMED:
                    continue
                local = chan.balance(LOCAL)
                if chan.is_closed():
                    out_rows.append(self._explain_label(ExplainChannelRow(
                        channel_id=chan.channel_id, node_id=chan.node_id, state=chan.get_state(), local_msat=local),
                        chan, sending=sending, taken=None, uses_tramp=uses_tramp))
                    continue
                frozen = chan.is_frozen_for_sending()
                rows.append(self._explain_label(ExplainChannelRow(
                    channel_id=chan.channel_id, node_id=chan.node_id, state=chan.get_state(), local_msat=local,
                    sending=chan.channel_id in sending, counted=chan.channel_id in sending, frozen=frozen),
                    chan, sending=sending, taken=None, uses_tramp=uses_tramp))
            backups = self._explain_backups()
        return LightningBreakdown(
            rows=tuple(rows), out_rows=tuple(out_rows),
            total=Decimal(sum(r.local_msat for r in rows)) / 1000,
            frozen_total=Decimal(sum(r.local_msat for r in rows if r.frozen)) / 1000,
            backups=backups)

    def get_channels_for_sending(self):
        for c in self.channels.values():
            if c.is_active() and not c.is_frozen_for_sending():
                if self.channel_db or self.is_trampoline_peer(c.node_id):
                    yield c

    def estimate_fee_reserve_for_total_amount(self, amount_sat: int | Decimal) -> int:
        """
        Estimate how much of the given amount needs to be reserved for
        ln payment fees to reliably pay the remaining amount.
        """
        amount_msat = ceil(amount_sat * 1000)  # round up to the next sat
        fee_msat = PaymentFeeBudget.reverse_from_total_amount(
            total_amount_msat=amount_msat,
            config=self.config,
        )
        return ceil(Decimal(fee_msat) / 1000)

    def num_sats_can_send(self, deltas=None) -> Decimal:
        """
        without trampoline, sum of all channel capacity
        with trampoline, MPP must use a single trampoline
        """
        if deltas is None:
            deltas = {}

        def send_capacity(chan):
            if chan in deltas:
                delta_msat = deltas[chan] * 1000
                if delta_msat > chan.available_to_spend(REMOTE):
                    delta_msat = 0
            else:
                delta_msat = 0
            return chan.available_to_spend(LOCAL) + delta_msat
        can_send_dict = defaultdict(int)
        with self.lock:
            for c in self.get_channels_for_sending():
                if not self.uses_trampoline():
                    can_send_dict[0] += send_capacity(c)
                else:
                    can_send_dict[c.node_id] += send_capacity(c)
        can_send = max(can_send_dict.values()) if can_send_dict else 0
        can_send_sat = Decimal(can_send)/1000
        can_send_sat -= self.estimate_fee_reserve_for_total_amount(can_send_sat)
        return max(can_send_sat, 0)

    def can_send_breakdown(self, deltas=None) -> 'CanSendBreakdown':
        """Platurum (BR-156): num_sats_can_send(deltas) channel by channel — the same loop (send_capacity with the
        deltas and their zeroing, the grouping by 0 / node id, the largest group, the routing fee allowance, max(…, 0)),
        so `total` == num_sats_can_send(deltas) (a cell holds the two copies together). Rows: every channel except
        REDEEMED, with what it gives by its last state (also when it is out of the calculation). The group taken is the
        first group, in iteration order, whose sum is the largest (the total does not depend on which one)."""
        if deltas is None:
            deltas = {}

        def send_capacity(chan):
            if chan in deltas:
                delta_msat = deltas[chan] * 1000
                if delta_msat > chan.available_to_spend(REMOTE):
                    delta_msat = 0
            else:
                delta_msat = 0
            return chan.available_to_spend(LOCAL) + delta_msat

        def total_of(groups) -> Decimal:
            can_send = max(groups.values()) if groups else 0
            can_send_sat = Decimal(can_send) / 1000
            can_send_sat -= self.estimate_fee_reserve_for_total_amount(can_send_sat)
            return max(can_send_sat, 0)

        with self.lock:
            uses_tramp = self.uses_trampoline()
            sending_chans = list(self.get_channels_for_sending())
            sending = {c.channel_id for c in sending_chans}
            groups = defaultdict(int)
            gives = {}
            for c in sending_chans:
                gives[c.channel_id] = send_capacity(c)
                groups[c.node_id if uses_tramp else 0] += gives[c.channel_id]
            can_send = max(groups.values()) if groups else 0
            taken = next((k for k, v in groups.items() if v == can_send), None)
            total = total_of(groups)
            rows = []
            for chan in self.channels.values():
                if chan.get_state() == ChannelState.REDEEMED:
                    continue
                cid = chan.channel_id
                group = chan.node_id if uses_tramp else 0
                # what a channel out of the calculation would give is computed for the window only: an error there
                # must never fail the figures (review A, F4), so it is None then
                row = ExplainChannelRow(
                    channel_id=cid, node_id=chan.node_id, state=chan.get_state(), local_msat=chan.balance(LOCAL),
                    gives_msat=gives[cid] if cid in gives else self._explain_amount(chan, send_capacity),
                    sending=cid in sending, counted=cid in sending and group == taken,
                    frozen=chan.is_frozen_for_sending(), group=group)
                rows.append(self._explain_label(row, chan, sending=sending, taken=taken, uses_tramp=uses_tramp,
                                                with_hold=True))
            # "once back online" (design-v2 4.4): the counted channels and those out ONLY for the connection
            # (reason offline / connecting, not frozen for sending, a peer num_sats_can_send would take)
            wider = defaultdict(int)
            wider.update(groups)
            online_only = set()
            for r in rows:
                if r.gives_msat is not None and r.reason in ('offline', 'connecting') and not r.frozen \
                        and (self.channel_db or self.is_trampoline_peer(r.node_id)):
                    wider[r.node_id if uses_tramp else 0] += r.gives_msat
                    online_only.add(r.channel_id)
            total_if_online = total_of(wider)
            backups = self._explain_backups()
        return CanSendBreakdown(
            rows=tuple(rows), uses_trampoline=uses_tramp, taken_group=taken, sum_msat=can_send,
            fee_reserve_sat=self.estimate_fee_reserve_for_total_amount(Decimal(can_send) / 1000),
            total=total, total_if_online=total_if_online, online_only=frozenset(online_only), backups=backups)

    def _explain_amount(self, chan: Channel, fn) -> Optional[int]:
        """fn(chan): an amount the figures do not use (a channel out of the calculation); None on an error, logged"""
        try:
            return fn(chan)
        except Exception as e:
            self.logger.warning(f'explain: no amount for channel {chan.channel_id.hex()[:16]}: {type(e).__name__}')
            return None

    def _explain_backups(self) -> int:
        return sum(1 for cb in self.channel_backups.values() if cb.get_state() != ChannelState.REDEEMED)

    def _explain_label(self, row: 'ExplainChannelRow', chan: Channel, *, sending, taken, uses_tramp,
                       with_hold: bool = False) -> 'ExplainChannelRow':
        """The words of a row (reason, mark, what holds it), never its amounts. An error here leaves the row with
        reason 'other' and no hold: the figures do not depend on it (BR-156 plan v2, finding 5)."""
        try:
            fields = dict(reason=self._explain_reason(chan, sending=sending, taken=taken, uses_tramp=uses_tramp))
            fields['closing_note'] = (chan.channel_id in sending and chan.get_state() == ChannelState.OPEN
                                      and chan.unconfirmed_closing_txid is not None)
            if row.frozen:
                fields['frozen_mark'] = 'frozen' if chan.storage.get('frozen_for_sending', False) else 'tramp'
            if with_hold and chan.channel_id in sending:
                fields.update(self._explain_hold(chan, row.gives_msat))
            return dataclasses.replace(row, **fields)
        except Exception as e:
            self.logger.warning(f'explain: no label for channel {chan.channel_id.hex()[:16]}: {type(e).__name__}')
            return row

    def _explain_reason(self, chan: Channel, *, sending, taken, uses_tramp) -> str:
        """design-v2 table 5.2, first match. A channel in get_channels_for_sending() is counted whatever its state
        (the block repeats the code): 'tramp_other' (trampoline, another group than the one taken), 'frozen_recv'
        (frozen for receiving) or 'ok'. Otherwise: 'closed', 'closing_out' (out of Lightning), 'closing_in' (closing,
        still in Lightning), 'opening', 'connecting', 'offline', 'frozen' (by the user, for sending), 'tramp'
        (trampoline mode, the peer is not a trampoline node), 'other' (none of these)."""
        cs = chan.get_state()
        if cs == ChannelState.CLOSED:
            return 'closed'
        if chan.is_closed():
            return 'closing_out'
        if chan.channel_id in sending:
            if uses_tramp and taken is not None and chan.node_id != taken:
                return 'tramp_other'
            if chan.storage.get('frozen_for_receiving', False):
                return 'frozen_recv'
            return 'ok'
        if cs == ChannelState.SHUTDOWN or (cs == ChannelState.OPEN and chan.unconfirmed_closing_txid is not None):
            return 'closing_in'
        if cs in (ChannelState.PREOPENING, ChannelState.OPENING, ChannelState.FUNDED):
            return 'opening'
        if cs == ChannelState.OPEN and chan.peer_state == PeerState.REESTABLISHING:
            return 'connecting'
        if cs == ChannelState.OPEN and chan.peer_state in (PeerState.DISCONNECTED, PeerState.BAD):
            return 'offline'
        if chan.storage.get('frozen_for_sending', False):
            return 'frozen'
        if uses_tramp and not self.is_trampoline_peer(chan.node_id):
            return 'tramp'
        return 'other'

    @staticmethod
    def _explain_hold(chan: Channel, gives_msat: int) -> dict:
        """design-v2 5.3 for a sending channel, from the channel's own functions: what available_to_spend(LOCAL) is
        held by (the explanation windows pass no deltas, so gives_msat is available_to_spend itself).
        available_to_spend takes the smaller of the two next commitments (ours and the peer's: an HTLC we just offered is
        in the peer's first), so "your side" and "without what is in flight" are read from the commitment where the
        user's side without its outgoing HTLCs is the smaller: then gives <= free - reserve holds (lnchannel.py:1668)."""
        ctxs = []
        for owner in (LOCAL, REMOTE):
            ctn = chan.get_next_ctn(owner)
            ctxs.append((chan.balance_minus_outgoing_htlcs(LOCAL, ctx_owner=owner, ctn=ctn),
                         chan.balance(LOCAL, ctx_owner=owner, ctn=ctn)))
        free, committed = min(ctxs)
        reserve_sat = chan.config[REMOTE].reserve_sat
        limit = chan.remaining_max_inflight(REMOTE, strict=True)
        if chan.htlc_slots_left(LOCAL) == 0:
            hold = 'slots'
        elif free <= reserve_sat * 1000:
            hold = 'below'
        elif gives_msat == limit:
            hold = 'peer'
        elif not chan.is_initiator() and gives_msat < free - reserve_sat * 1000:
            hold = 'short'
        else:
            hold = 'bal'
        return dict(hold=hold, committed_msat=committed, free_msat=free, reserve_sat=reserve_sat, limit_msat=limit,
                    initiator=bool(chan.is_initiator()))

    def get_channels_for_receiving(
        self, *, amount_msat: Optional[int] = None, include_disconnected: bool = False,
    ) -> Sequence[Channel]:
        if not amount_msat:  # assume we want to recv a large amt, e.g. finding max.
            amount_msat = float('inf')
        with self.lock:
            channels = list(self.channels.values())
            channels = [chan for chan in channels
                        if chan.is_open() and not chan.is_frozen_for_receiving()]

            if not include_disconnected:
                channels = [chan for chan in channels if chan.is_active()]

            # Filter out nodes that have low receive capacity compared to invoice amt.
            # Even with MPP, below a certain threshold, including these channels probably
            # hurts more than help, as they lead to many failed attempts for the sender.
            channels = sorted(channels, key=lambda chan: -chan.available_to_spend(REMOTE))
            selected_channels = []
            running_sum = 0
            cutoff_factor = 0.2  # heuristic
            for chan in channels:
                recv_capacity = chan.available_to_spend(REMOTE)
                chan_can_handle_payment_as_single_part = recv_capacity >= amount_msat
                chan_small_compared_to_running_sum = recv_capacity < cutoff_factor * running_sum
                if not chan_can_handle_payment_as_single_part and chan_small_compared_to_running_sum:
                    break
                running_sum += recv_capacity
                selected_channels.append(chan)
            channels = selected_channels
            del selected_channels
            # cap max channels to include to keep QR code reasonably scannable
            channels = channels[:10]
            return channels

    def num_sats_can_receive(self, deltas=None) -> Decimal:
        """
        We no longer assume the sender to send MPP on different channels,
        because channel liquidities are hard to guess
        """
        if deltas is None:
            deltas = {}

        def recv_capacity(chan):
            if chan in deltas:
                delta_msat = deltas[chan] * 1000
                if delta_msat > chan.available_to_spend(LOCAL):
                    delta_msat = 0
            else:
                delta_msat = 0
            return chan.available_to_spend(REMOTE) + delta_msat
        with self.lock:
            recv_channels = self.get_channels_for_receiving()
            recv_chan_msats = [recv_capacity(chan) for chan in recv_channels]
        if not recv_chan_msats:
            return Decimal(0)
        can_receive_msat = max(recv_chan_msats)
        return Decimal(can_receive_msat) / 1000

    def _receive_parts_channels(self) -> Sequence[Channel]:
        """Platurum (BR-290, plan receive-parts v1 D1, D2 + check E1): the channels a payment above X is split over — the
        candidates of get_channels_for_receiving() by its own test (open, active, not frozen for receiving), asked for
        1 msat so that its cut-off names every one (largest first, at most 10: the hints' cap), each taking at least
        MIN_PART_SIZE_MSAT (smaller parts are never sent). ONE source for M and for the hints of such an invoice."""
        with self.lock:
            return [chan for chan in self.get_channels_for_receiving(amount_msat=1)
                    if chan.available_to_spend(REMOTE) >= MIN_PART_SIZE_MSAT]

    def can_receive_in_parts_sat(self) -> int:
        """Platurum (BR-290, plan receive-parts v1 D1): M now, whole sat (can_receive_in_parts of X and the channels of
        _receive_parts_channels()); the same figure as can_receive_breakdown().parts_sat without deltas"""
        with self.lock:
            one = int(self.num_sats_can_receive())
            parts = [chan.available_to_spend(REMOTE) // 1000 for chan in self._receive_parts_channels()]
        return can_receive_in_parts(one, parts)

    def can_receive_breakdown(self, deltas=None) -> 'CanReceiveBreakdown':
        """Platurum (BR-163): num_sats_can_receive(deltas) channel by channel — the same loop (recv_capacity with the
        deltas and their zeroing, over the unchanged get_channels_for_receiving(), the max), so `total` ==
        num_sats_can_receive(deltas) (a cell holds the two copies together). Rows: every channel except REDEEMED; a
        candidate (open, active, not frozen for receiving) is `counted` (design-v2 5.2, receive column) also when the
        heuristic of get_channels_for_receiving() leaves it out (without deltas the max is the same: the largest
        candidate is always selected). Amounts the figure does not use and the words are computed for the window
        only: an error there never fails the figure (None / reason 'other')."""
        if deltas is None:
            deltas = {}

        def recv_capacity(chan):
            if chan in deltas:
                delta_msat = deltas[chan] * 1000
                if delta_msat > chan.available_to_spend(LOCAL):
                    delta_msat = 0
            else:
                delta_msat = 0
            return chan.available_to_spend(REMOTE) + delta_msat

        with self.lock:
            recv_channels = self.get_channels_for_receiving()
            gives = {}
            for chan in recv_channels:
                gives[chan.channel_id] = recv_capacity(chan)
            best = max(gives.values()) if gives else None
            total = Decimal(best) / 1000 if gives else Decimal(0)
            largest = next((c.channel_id for c in recv_channels if gives[c.channel_id] == best), None)
            rows = []
            for chan in self.channels.values():
                if chan.get_state() == ChannelState.REDEEMED:
                    continue
                cid = chan.channel_id
                row = ExplainRecvRow(
                    channel_id=cid, node_id=chan.node_id, state=chan.get_state(),
                    gives_msat=gives[cid] if cid in gives else self._explain_amount(chan, recv_capacity),
                    local_msat=self._explain_amount(chan, lambda c: c.balance(LOCAL)),
                    remote_msat=self._explain_amount(chan, lambda c: c.balance(REMOTE)),
                    counted=chan.is_open() and not chan.is_frozen_for_receiving() and chan.is_active(),
                    selected=cid in gives, largest=cid == largest)
                rows.append(self._explain_recv_label(row, chan))
            backups = self._explain_backups()
            # BR-290 (plan receive-parts v1 D1): M of the same read. With deltas (no product caller passes them) the
            # channels are chosen without them (_receive_parts_channels: the MIN_PART_SIZE_MSAT test and the 10 largest
            # by available_to_spend) and summed with them (recv_capacity); without deltas == can_receive_in_parts_sat()
            parts_sat = can_receive_in_parts(int(total), [recv_capacity(c) // 1000 for c in self._receive_parts_channels()])
        return CanReceiveBreakdown(rows=tuple(rows), total=total, largest=largest, backups=backups, parts_sat=parts_sat)

    def _explain_recv_label(self, row: 'ExplainRecvRow', chan: Channel) -> 'ExplainRecvRow':
        """The words of a receive row (reason, closing note) and what holds it, never its amounts; each part in its own
        try (an error: reason 'other' / no hold, logged)."""
        fields = {}
        try:
            fields['reason'] = self._explain_recv_reason(chan, candidate=row.counted)
            fields['closing_note'] = (row.counted and chan.get_state() == ChannelState.OPEN
                                      and chan.unconfirmed_closing_txid is not None)
        except Exception as e:
            self.logger.warning(f'explain: no receive label for channel {chan.channel_id.hex()[:16]}: {type(e).__name__}')
        try:
            if row.gives_msat is not None:
                fields.update(self._explain_recv_hold(chan, row.gives_msat))
        except Exception as e:
            self.logger.warning(f'explain: no receive hold for channel {chan.channel_id.hex()[:16]}: {type(e).__name__}')
        return dataclasses.replace(row, **fields)

    @staticmethod
    def _explain_recv_reason(chan: Channel, *, candidate: bool) -> str:
        """design-v2 table 5.2, receive column, first match: 'closed', 'closing_out' (out of Lightning), a candidate
        'ok', 'closing_in' (closing, still in Lightning), 'opening', 'connecting', 'offline', 'frozen_r' (frozen by the
        user for receiving), 'other'. Frozen for sending and trampoline do not matter for receiving (rows 8-10)."""
        cs = chan.get_state()
        if cs == ChannelState.CLOSED:
            return 'closed'
        if chan.is_closed():
            return 'closing_out'
        if candidate:
            return 'ok'
        if cs == ChannelState.SHUTDOWN or (cs == ChannelState.OPEN and chan.unconfirmed_closing_txid is not None):
            return 'closing_in'
        if cs in (ChannelState.PREOPENING, ChannelState.OPENING, ChannelState.FUNDED):
            return 'opening'
        if cs == ChannelState.OPEN and chan.peer_state == PeerState.REESTABLISHING:
            return 'connecting'
        if cs == ChannelState.OPEN and chan.peer_state in (PeerState.DISCONNECTED, PeerState.BAD):
            return 'offline'
        if chan.storage.get('frozen_for_receiving', False):
            return 'frozen_r'
        return 'other'

    @staticmethod
    def _explain_recv_hold(chan: Channel, gives_msat: int) -> dict:
        """design-v2 5.3 mirrored for receiving (the node is the sender): what available_to_spend(REMOTE) is held by,
        from the channel's own functions; the node's side read from the next commitment where its side without its
        outgoing HTLCs is the smaller (as _explain_hold does for ours): then gives <= free - reserve holds."""
        ctxs = []
        for owner in (LOCAL, REMOTE):
            ctn = chan.get_next_ctn(owner)
            ctxs.append((chan.balance_minus_outgoing_htlcs(REMOTE, ctx_owner=owner, ctn=ctn),
                         chan.balance(REMOTE, ctx_owner=owner, ctn=ctn)))
        free, committed = min(ctxs)
        reserve_sat = chan.config[LOCAL].reserve_sat
        limit = chan.remaining_max_inflight(LOCAL, strict=True)
        if chan.htlc_slots_left(REMOTE) == 0:
            hold = 'slots'
        elif free <= reserve_sat * 1000:
            hold = 'below'
        elif gives_msat == limit:
            hold = 'peer'
        elif chan.is_initiator() and gives_msat < free - reserve_sat * 1000:
            hold = 'short'   # we opened the channel and lack the fee of an HTLC output: only small payments come in
        else:
            hold = 'bal'
        return dict(hold=hold, committed_msat=committed, free_msat=free, reserve_sat=reserve_sat, limit_msat=limit,
                    initiator=not chan.is_initiator())

    @staticmethod
    def _explain_by_balance(chan: Channel, subject: HTLCOwner) -> int:
        """What available_to_spend(subject) would be without the limit per payment and the HTLC slots: the channel's
        own formula (no second copy of its fee arithmetic) run on a shallow copy whose remaining_max_inflight and
        htlc_slots_left are lifted on the copy's instance; the channel itself is not touched."""
        view = copy.copy(chan)
        view.remaining_max_inflight = lambda htlc_receiver, *, strict: 1 << 62
        view.htlc_slots_left = lambda htlc_proposer: 1
        return type(chan).available_to_spend(view, subject)

    def _explain_card(self, chan: Channel, subject: HTLCOwner, gives_msat: int, parts: dict) -> Optional['ExplainCard']:
        hold = parts.get('hold', '')
        if not hold:
            return None
        L, free, N = parts['committed_msat'], parts['free_msat'], parts['limit_msat']
        P, R = L - free, parts['reserve_sat'] * 1000
        B = F = None
        if hold == 'bal':
            B = gives_msat
        elif hold == 'peer':
            B = self._explain_by_balance(chan, subject)
        if B is not None:
            F = L - P - R - B
            # the reads of one card are not one moment (the channel's writers hold its own db_lock): a part read after
            # a write the amount did not see must never show a negative term or a wrong "smaller of the two" (plan v2
            # D11); such a card shows no arithmetic. (A write that RAISES the free side between the reads is not
            # caught: the accepted residual of plan v2 V24, healed by the channel event of that write.)
            if P < 0 or F < 0 or min(B, N) != gives_msat:
                if not getattr(self, '_explain_torn_logged', False):
                    self._explain_torn_logged = True
                    self.logger.info('explain: a card read across a channel update, no arithmetic shown')
                B = F = None
        return ExplainCard(gives_msat=gives_msat, hold=hold, committed_msat=L, in_flight_msat=P, reserve_msat=R,
                           limit_msat=N, by_balance_msat=B, fees_msat=F, initiator=bool(parts.get('initiator')))

    def explain_cards(self, can_send: 'CanSendBreakdown', can_receive: 'CanReceiveBreakdown') -> dict:
        """Platurum (BR-163): {channel_id: ExplainCards} for every channel except REDEEMED, from the rows of the two
        breakdowns of the same snapshot: the amount is the row's (what the wallet's window and the channel page show);
        what holds it is the row's own (_explain_hold for a sending channel, part A; _explain_recv_hold for every receive
        row), and _explain_hold with the row's amount for a channel that does not send — one function per side. Each
        channel in its own try: None on an error (the window then shows no card)."""
        send_rows = {r.channel_id: r for r in can_send.rows}
        recv_rows = {r.channel_id: r for r in can_receive.rows}
        out = {}
        with self.lock:
            for chan in self.channels.values():
                if chan.get_state() == ChannelState.REDEEMED:
                    continue
                cid = chan.channel_id
                send = recv = None
                try:
                    s = send_rows.get(cid)
                    if s is not None and s.gives_msat is not None:
                        if s.sending:
                            parts = dict(hold=s.hold, committed_msat=s.committed_msat, free_msat=s.free_msat,
                                         reserve_sat=s.reserve_sat, limit_msat=s.limit_msat, initiator=s.initiator)
                        else:
                            parts = self._explain_hold(chan, s.gives_msat)
                        send = self._explain_card(chan, LOCAL, s.gives_msat, parts)
                except Exception as e:
                    self.logger.warning(f'explain: no send card for channel {cid.hex()[:16]}: {type(e).__name__}')
                try:
                    r = recv_rows.get(cid)
                    if r is not None and r.gives_msat is not None:
                        parts = dict(hold=r.hold, committed_msat=r.committed_msat, free_msat=r.free_msat,
                                     reserve_sat=r.reserve_sat, limit_msat=r.limit_msat, initiator=r.initiator)
                        recv = self._explain_card(chan, REMOTE, r.gives_msat, parts)
                except Exception as e:
                    self.logger.warning(f'explain: no receive card for channel {cid.hex()[:16]}: {type(e).__name__}')
                out[cid] = ExplainCards(send=send, recv=recv)
        return out

    def receive_requires_jit_channel(self, amount_msat: Optional[int]) -> bool:
        """Returns true if we cannot receive the amount and have set up a trusted LSP node.
        Cannot work reliably with 0 amount invoices as we don't know if we are able to receive it.
        """
        # zeroconf provider is configured and connected
        if (self.can_get_zeroconf_channel()
                # we cannot receive the amount specified
                # Platurum (BR-290, plan receive-parts v1 D3): an amount the channels take in parts (<= M) is a parts invoice
                and ((amount_msat and self.can_receive_in_parts_sat() < (amount_msat // 1000))
                        # or we cannot receive anything, and it's a 0 amount invoice
                        or (not amount_msat and self.num_sats_can_receive() < 1))):
            return True
        return False

    def can_get_zeroconf_channel(self) -> bool:
        if not self.config.OPEN_ZEROCONF_CHANNELS:
            return False
        if self.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS:
            return False
        node_id = self.trusted_zeroconf_node_id
        if not node_id:
            return False
        # only return True if we are connected to the zeroconf provider
        return self.lnpeermgr.get_peer_by_pubkey(node_id) is not None

    @property
    def trusted_zeroconf_node_id(self) -> Optional[bytes]:
        if not self.config.ZEROCONF_TRUSTED_NODE:
            return None
        try:
            return extract_nodeid(self.config.ZEROCONF_TRUSTED_NODE)[0]
        except ConnStringFormatError:
            self.logger.warning(f"invalid zeroconf node connection string configured")
        return None

    def _suggest_channels_for_rebalance(self, direction, amount_sat) -> Sequence[Tuple[Channel, int]]:
        """
        Suggest a channel and amount to send/receive with that channel, so that we will be able to receive/send amount_sat
        This is used when suggesting a swap or rebalance in order to receive a payment
        """
        with self.lock:
            func = self.num_sats_can_send if direction == SENT else self.num_sats_can_receive
            suggestions = []
            channels = self.get_channels_for_sending() if direction == SENT else self.get_channels_for_receiving()
            for chan in channels:
                available_sat = chan.available_to_spend(LOCAL if direction == SENT else REMOTE) // 1000
                delta = amount_sat - available_sat
                delta += self.estimate_fee_reserve_for_total_amount(amount_sat)
                # add safety margin
                delta += delta // 100 + 1
                if func(deltas={chan:delta}) >= amount_sat:
                    suggestions.append((chan, int(delta)))
                elif direction == RECEIVED and func(deltas={chan:2*delta}) >= amount_sat:
                    # MPP heuristics has a 0.5 slope
                    suggestions.append((chan, int(2*delta)))
        if not suggestions:
            raise NotEnoughFunds
        return suggestions

    def _suggest_rebalance(self, direction, amount_sat):
        """
        Suggest a rebalance in order to be able to send or receive amount_sat.
        Returns (from_channel, to_channel, amount to shuffle)
        """
        try:
            suggestions = self._suggest_channels_for_rebalance(direction, amount_sat)
        except NotEnoughFunds:
            return False
        for chan2, delta in suggestions:
            # margin for fee caused by rebalancing
            delta += self.estimate_fee_reserve_for_total_amount(amount_sat)
            # find other channel or trampoline that can send delta
            for chan1 in self.channels.values():
                if chan1.is_frozen_for_sending() or not chan1.is_active():
                    continue
                if chan1 == chan2:
                    continue
                if self.uses_trampoline() and chan1.node_id == chan2.node_id:
                    continue
                if direction == SENT:
                    if chan1.can_pay(delta*1000):
                        return chan1, chan2, delta
                else:
                    if chan1.can_receive(delta*1000):
                        return chan2, chan1, delta
            else:
                continue
        else:
            return False

    def num_sats_can_rebalance(self, chan1: Channel, chan2: Channel) -> int:
        # TODO: we should be able to spend 'max', with variable fee
        if chan1.is_frozen_for_sending() or chan2.is_frozen_for_receiving():
            return 0
        n1 = chan1.available_to_spend(LOCAL)
        n1 -= self.estimate_fee_reserve_for_total_amount(n1)
        n2 = chan2.available_to_spend(REMOTE)
        amount_sat = min(n1, n2) // 1000
        return amount_sat

    def suggest_rebalance_to_send(self, amount_sat):
        return self._suggest_rebalance(SENT, amount_sat)

    def suggest_rebalance_to_receive(self, amount_sat):
        return self._suggest_rebalance(RECEIVED, amount_sat)

    def suggest_swap_to_send(self, amount_sat, coins):
        # fixme: if swap_amount_sat is lower than the minimum swap amount, we need to propose a higher value
        assert amount_sat > self.num_sats_can_send()
        try:
            suggestions = self._suggest_channels_for_rebalance(SENT, amount_sat)
        except NotEnoughFunds:
            return None
        for chan, swap_recv_amount in suggestions:
            # check that we can send onchain
            swap_server_mining_fee = 10000 # guessing, because we have not called get_pairs yet
            swap_funding_sat = swap_recv_amount + swap_server_mining_fee
            swap_output = PartialTxOutput.from_address_and_value(DummyAddress.SWAP, int(swap_funding_sat))
            try:
                # check if we have enough onchain funds
                self.wallet.make_unsigned_transaction(
                    coins=coins,
                    outputs=[swap_output],
                    fee_policy=FeePolicy(self.config.FEE_POLICY_SWAPS),
                )
            except NotEnoughFunds:
                continue
            return chan, swap_recv_amount
        return None

    def suggest_swap_to_receive(self, amount_sat: int):
        assert amount_sat > self.num_sats_can_receive(), f"{amount_sat=} | {self.num_sats_can_receive()=}"
        try:
            suggestions = self._suggest_channels_for_rebalance(RECEIVED, amount_sat)
        except NotEnoughFunds:
            return
        for chan, swap_recv_amount in suggestions:
            return chan, swap_recv_amount

    async def rebalance_channels(self, chan1: Channel, chan2: Channel, *, amount_msat: int):
        if chan1 == chan2:
            raise Exception('Rebalance requires two different channels')
        if self.uses_trampoline() and chan1.node_id == chan2.node_id:
            raise Exception('Rebalance requires channels from different trampolines')
        if chan1.is_frozen_for_sending() or chan2.is_frozen_for_receiving():  # the gui should not allow this
            raise Exception('Cannot rebalance through frozen channels')
        payment_hash = self.create_payment_info(
            amount_msat=amount_msat,
            exp_delay=3600,
        )
        info = self.get_payment_info(payment_hash, direction=RECEIVED)
        lnaddr, invoice = self.get_bolt11_invoice(
            payment_info=info,
            message='rebalance',
            fallback_address=None,
            channels=[chan2],
        )
        invoice_obj = Invoice.from_bech32(invoice)
        return await self.pay_invoice(invoice_obj, channels=[chan1])

    def can_receive_invoice(self, invoice: BaseInvoice) -> bool:
        assert invoice.is_lightning()
        return (invoice.get_amount_sat() or 0) <= self.num_sats_can_receive()

    def note_channels_behind(self, marks: Mapping[bytes, Tuple[int, bool, Optional[bytes]]]) -> List[bytes]:
        """Platurum (BR-328, plan v2 D3): {channel id: (the place's ctn, its record is final, the node its static record
        names)} from a backup place read with this wallet's key → the mark on each LIVE channel whose peer that record
        names (F7: a record of another node's counters is never a mark), never lowered. On the asyncio loop only (its
        StoredDict write takes db.lock innermost; no lnworker.lock held). Returns the channels whose mark changed."""
        changed = []
        for cid in sorted(bytes(x) for x in marks):
            ctn, final, node = marks[cid]
            chan = self._channels.get(cid)
            if chan is None:
                continue
            if node is None or bytes(node) != bytes(chan.node_id):
                self.logger.info(f'behind: {chan.get_id_for_log()}: the place\'s record names another node, no mark')
                continue
            if chan.note_behind(int(ctn), bool(final)):
                self.logger.warning(f'behind: {chan.get_id_for_log()}: a backup place holds ctn {int(ctn)}'
                                    f'{" final" if final else ""}, ours is {chan.get_latest_ctn(LOCAL)}')
                changed.append(cid)
        if changed:
            self.wallet.save_db()
            for cid in changed:
                util.trigger_callback('channel', self.wallet, self._channels[cid])
        return changed

    def _behind_request_hook(self, chan) -> None:
        """Platurum (BR-328, plan v2 D6 + edit E1): runs FIRST inside set_state (lnpeer sets WE_ARE_TOXIC right after the
        node's point is stored); never raises. A Request pressed on a behind channel before the proof becomes the
        upstream flag at the proof; at CLOSED / REDEEMED the flag and the press are dropped (the flag branch cannot serve
        those states: REQUESTED_FCLOSE is no transition from them)."""
        try:
            state = chan.get_state()
            if state == ChannelState.WE_ARE_TOXIC and getattr(chan, 'request_after_proof', False):
                chan.request_after_proof = False
                chan.should_request_force_close = True
            elif state in (ChannelState.CLOSED, ChannelState.REDEEMED):
                chan.request_after_proof = False
                chan.should_request_force_close = False
        except Exception:
            pass

    def reopen_redeemed_channel(
            self, chan: AbstractChannel, closing_tx: Transaction, sweep_info_dict: Mapping[str, MaybeSweepInfo]) -> bool:
        """Platurum (BR-329): a channel the remote closed was REDEEMED while an output of ours was still there: older
        versions did not see it. Back to CLOSED until its sweep is mined: meanwhile the channel cannot be deleted, and
        the backup of the channels carries it. Called by lnwatcher, with what can be swept from a closing_tx that is not
        our ctx, or is one of ours with payments that we can take (BR-856), or that only another copy of our wallet could
        (BR-766): then it is the second stage of a payment that counts. Nothing is remembered: once the spender is
        verified, the condition is false for good. An output that is not worth its sweep at the lowest fee does not count:
        the channel would stay CLOSED forever."""
        if chan.is_backup() or not chan.is_redeemed():
            return False
        adb = self.wallet.adb
        if not adb.is_up_to_date() or not adb.db.is_in_verified_tx(closing_tx.txid()):
            return False
        for sweep_info in chan.outputs_still_to_sweep(closing_tx, sweep_info_dict):
            self.logger.info(f'reopening redeemed channel {chan.get_id_for_log()}: {sweep_info.name} is not swept yet')
            chan.set_state(ChannelState.CLOSED)
            return True
        return False

    async def close_channel(self, chan_id):
        chan = self._channels[chan_id]
        peer = self.lnpeermgr.get_peer_by_pubkey(chan.node_id)
        if peer is None:
            raise KeyError
        return await peer.close_channel(chan_id)

    def _force_close_channel(self, chan_id: bytes) -> Transaction:
        chan = self._channels[chan_id]
        if chan.is_behind():  # Platurum (BR-328, plan v2 D4): before the tx, the state and the local copy
            raise ChannelBehind(chan_id)
        tx = chan.force_close_tx()
        # We set the channel state to make sure we won't sign new commitment txs.
        # We expect the caller to try to broadcast this tx, after which it is
        # not safe to keep using the channel even if the broadcast errors (server could be lying).
        # Until the tx is seen in the mempool, there will be automatic rebroadcasts.
        chan.set_state(ChannelState.FORCE_CLOSING)
        # Add local tx to wallet to also allow manual rebroadcasts.
        try:
            self.wallet.adb.add_transaction(tx)
        except UnrelatedTransactionException:
            pass  # this can happen if (~all the balance goes to REMOTE)
        return tx

    async def force_close_channel(self, chan_id: bytes) -> str:
        """Force-close the channel. Network-related exceptions are propagated to the caller.
        (automatic rebroadcasts will be scheduled)
        """
        # note: as we are async, it can take a few event loop iterations between the caller
        #       "calling us" and us getting to run, and we only set the channel state now:
        tx = self._force_close_channel(chan_id)
        await self.network.broadcast_transaction(tx)
        return tx.txid()

    def schedule_force_closing(self, chan_id: bytes) -> 'asyncio.Task[bool]':
        """Schedules a task to force-close the channel and returns it.
        Network-related exceptions are suppressed.
        (automatic rebroadcasts will be scheduled)
        Note: this method is intentionally not async so that callers have a guarantee
              that the channel state is set immediately.
        """
        chan = self._channels.get(chan_id)
        if chan is not None and chan.is_behind():
            # Platurum (BR-328, plan v2 D4): silent — the caller (the expiring-HTLC path awaits it) gets a FINISHED
            # future with False («not broadcast»); nothing is signed, set or published
            self.logger.warning(f'not force-closing {chan.get_id_for_log()}: a backup place holds a newer state of the '
                                f'channel')
            done = get_asyncio_loop().create_future()
            done.set_result(False)
            return done
        tx = self._force_close_channel(chan_id)
        return asyncio.create_task(self.network.try_broadcasting(tx, 'force-close'))

    def remove_channel(self, chan_id):
        chan = self._channels[chan_id]
        assert chan.can_be_deleted()
        with self.lock:
            self._channels.pop(chan_id)
            self.db.get('channels').pop(chan_id.hex())
        # (the sets of received htlcs belong to the asyncio thread, and the GUI can call this from its own)
        util.run_sync_function_on_asyncio_thread(self.cleanup_mpp, block=False)
        self.lnwatcher.remove_callback(chan.funding_outpoint.to_str())
        self.wallet.set_reserved_addresses_for_chan(chan, reserved=False)
        if self.channel_watch_filler is not None:  # Platurum (BR-135)
            asyncio.run_coroutine_threadsafe(
                self.channel_watch_filler.forget_channel(chan.funding_outpoint.to_str()), get_asyncio_loop())

        util.trigger_callback('channels_updated', self.wallet)
        util.trigger_callback('wallet_updated', self.wallet)

    # --- Platurum (BR-141, track away-peers, plans v2-v4): while the app is away, the peers are paused ---

    @contextmanager
    def _counting_open(self):
        with self._opens_lock:
            self._opens += 1
        try:
            yield
        finally:
            with self._opens_lock:
                self._opens -= 1

    @staticmethod
    def _can_settle_offchain(chan: Channel) -> bool:
        return chan.get_state() in (ChannelState.OPEN, ChannelState.SHUTDOWN)

    @staticmethod
    def _chan_is_busy(chan: Channel) -> bool:
        """an HTLC in a commitment, a change not yet signed, or an HTLC we added that is not yet irrevocably removed
        (this one covers our add signed and not yet revoked by the peer)"""
        return (chan.has_unsettled_htlcs()
                or chan.has_pending_changes(LOCAL) or chan.has_pending_changes(REMOTE)
                or bool(chan.hm.get_all_not_irrevocably_removed_htlcs(htlc_proposer=LOCAL)))

    def _peer_is_busy(self, node_id: bytes) -> bool:
        """whether a channel with node_id that can still settle off-chain (OPEN, SHUTDOWN) is busy"""
        return any(self._can_settle_offchain(chan) and self._chan_is_busy(chan)
                   for chan in list(self.channels_for_peer(node_id).values()))

    def why_peers_are_needed(self) -> Optional[str]:
        """a reason not to pause the peers of this wallet now, or None. Only channels that can still settle off-chain
        count: a channel that is force-closing waits for the chain, not for a peer."""
        unresolved_offchain = set()
        for chan in list(self.channels.values()):
            if self._can_settle_offchain(chan):
                for htlc in chan.hm.get_all_not_irrevocably_removed_htlcs(htlc_proposer=LOCAL):
                    unresolved_offchain.add(htlc.payment_hash)
        if unresolved_offchain:
            return 'a sent HTLC is unresolved'
        if self._paying or self._paysessions:
            unresolved_anywhere = self.get_payments_with_unresolved_sent_htlcs()
            # a payment that waits only for HTLCs on channels which left OPEN/SHUTDOWN waits for the chain; one that
            # pay_invoice runs counts before its pay session exists too (review round 1, A1)
            for payment_hash in list(self._paying):
                if payment_hash not in unresolved_anywhere:
                    return 'a payment is being sent'
            for paysession in list(self._paysessions.values()):
                if paysession.payment_hash not in unresolved_anywhere:
                    return 'a payment is being sent'
        with self._opens_lock:
            if self._opens:
                return 'a channel is being opened'
        # Platurum (BR-170, track swap-wait): a normal swap registered its hold invoice and waits for the server's
        # HTLCs; once one is in a commitment, the busy channel keeps the peer (pause_peers, AwayPeers' channels_busy)
        if self.pending_client_swaps()[0]:
            return 'a swap waits for its HTLCs'
        # Platurum (BR-614): the answer comes back through the relay the request went through
        if self._pending_bolt12_invoice_requests:
            return 'an invoice is being requested'
        return None

    def pending_client_swaps(self) -> Tuple[int, int]:
        """Platurum (BR-170, track swap-wait): (waiting, funded) — the normal swaps of this wallet whose hold invoice is
        registered (submarine_swaps: at the wallet's load, or by wait_for_htlcs_and_broadcast) and whose preimage the
        server has not yet revealed: `funded` once the funding is under way (SwapData.is_funded), `waiting` before, until
        the hold invoice expires (no payment info: not waiting). A swap server, or no swap manager: (0, 0). Read, never
        changed; takes no lock but get_payment_info's own (_fail_swap takes swaps_lock, then this lock); never raises."""
        try:
            sm = getattr(self, 'swap_manager', None)
            if sm is None or sm.is_server:
                return 0, 0
            waiting = funded = 0
            now = int(time.time())
            for payment_hash in list(self.hold_invoice_callbacks):
                swap = sm.get_swap(payment_hash)
                # is_reverse, _is_cancelled: defensive only (a client registers no reverse swap; a cancel unregisters)
                if swap is None or swap.is_reverse or swap._is_cancelled or swap.preimage is not None:
                    continue
                if swap.is_funded():
                    funded += 1
                    continue
                info = self.get_payment_info(payment_hash, direction=RECEIVED)
                if info is not None and not now > info.expiration_ts:  # lnpeer's own comparison of the expiry
                    waiting += 1
            self._pending_swaps_failed = False
            return waiting, funded
        except Exception as e:
            if not getattr(self, '_pending_swaps_failed', False):  # one warning per streak
                self._pending_swaps_failed = True
                self.logger.warning(f'pending client swaps: {type(e).__name__}: {e}')
            return 0, 0

    def pause_peers(self) -> int:
        """The app is away: no peer connection is kept nor made until resume_peers(). Sets the pause first, then
        closes every peer, except the node of a fresh Connect allowance, a peer with a busy channel, and a connection
        still connecting. Called again while paused, it closes what appeared, came up or became idle since. On the event
        loop. Returns how many it closed."""
        mgr = self.lnpeermgr
        if not mgr.paused:
            mgr.paused = True
            self.logger.info('away peers: paused')
        kept = self.incoming_channel_allowances.fresh()
        closed = 0
        for node_id, peer in list(mgr.peers.items()):
            # still connecting (review round 1, A2): before its TCP connect returns there is no socket to close, and
            # the handshake would finish with the connection alive and out of _peers. Left here, it is closed by the
            # next repeat once it is up, or ends by itself when its handshake times out; the paused loop never
            # reestablishes its channels.
            if not peer.is_initialized():
                continue
            if node_id in kept or self._peer_is_busy(node_id):
                continue
            peer.close_and_cleanup()
            closed += 1
        return closed

    def resume_peers(self) -> None:
        """The app is back: the reconnect loop connects again on its next round. On the event loop."""
        if self.lnpeermgr.paused:
            self.lnpeermgr.paused = False
            self.logger.info('away peers: resumed')

    async def _redial_allowed_peers(self, fresh: Iterable[bytes], now: float) -> None:
        """a node with a fresh Connect allowance (`fresh`) that is not connected is dialled again, on the urgent
        backoff"""
        mgr = self.lnpeermgr
        for node_id in fresh:
            if mgr.paused:
                return
            if mgr.get_peer_by_pubkey(node_id):
                continue
            addr = mgr.last_tried_addr(node_id)
            if addr is not None and mgr._can_retry_addr(addr, urgent=True, now=now):
                await mgr.reconnect_allowed_peer(addr)

    async def reestablish_peers_and_channels(self):
        while True:
            await asyncio.sleep(1)
            if self.lnpeermgr.stopping_soon:
                return
            if self.lnpeermgr.paused:  # Platurum (BR-141): the app is away
                continue
            await self.lnpeermgr.reestablish_peer_for_zero_conf_trusted_node()
            for chan in self.channels.values():
                if self.lnpeermgr.paused:  # Platurum (BR-141): paused while this round waited
                    break
                # reestablish
                # note: we delegate filtering out uninteresting chans to this:
                if not chan.should_try_to_reestablish_peer():
                    continue
                peer = self.lnpeermgr.get_peer_by_pubkey(chan.node_id)
                if peer:
                    # FIXME maybe this should be the responsibility of the peer itself, done in peer.main_loop:
                    await peer.taskgroup.spawn(peer.reestablish_channel(chan))
                else:
                    await self.lnpeermgr.reestablish_peer_for_given_channel(chan)
            if not self.lnpeermgr.paused:  # Platurum (BR-141)
                now = time.time()
                await self._redial_allowed_peers(self.incoming_channel_allowances.fresh(now), now)

    def current_target_feerate_per_kw(self, *, has_anchors: bool) -> Optional[int]:
        target: int = FEE_LN_MINIMUM_ETA_TARGET if has_anchors else FEE_LN_ETA_TARGET
        feerate_per_kvbyte = self.network.fee_estimates.eta_target_to_fee(target)
        if feerate_per_kvbyte is None:
            return None
        if has_anchors:
            # set a floor of 5 sat/vb to have some safety margin in case the mempool
            # grows quickly
            feerate_per_kvbyte = max(feerate_per_kvbyte, 5000)
        return max(FEERATE_PER_KW_MIN_RELAY_LIGHTNING, feerate_per_kvbyte // 4)

    def current_low_feerate_per_kw_srk_channel(self) -> Optional[int]:
        """Gets low feerate for static remote key channels."""
        if constants.net is constants.BitcoinRegtest:
            feerate_per_kvbyte = 0
        else:
            feerate_per_kvbyte = self.network.fee_estimates.eta_target_to_fee(FEE_LN_LOW_ETA_TARGET)
            if feerate_per_kvbyte is None:
                return None
        low_feerate_per_kw = max(FEERATE_PER_KW_MIN_RELAY_LIGHTNING, feerate_per_kvbyte // 4)
        # make sure this is never higher than the target feerate:
        current_target_feerate = self.current_target_feerate_per_kw(has_anchors=False)
        if not current_target_feerate:
            return None
        low_feerate_per_kw = min(low_feerate_per_kw, current_target_feerate)
        return low_feerate_per_kw

    def create_channel_backup(self, channel_id: bytes):
        chan = self._channels[channel_id]
        # do not backup old-style channels
        assert chan.is_static_remotekey_enabled()
        peer_addresses = list(chan.get_peer_addresses())
        peer_addr = peer_addresses[0] if peer_addresses else None
        if chan.has_anchors():
            local_payment_basepoint = chan.get_payment_basepoint_privkey()
        else:
            local_payment_basepoint = chan.config[LOCAL].payment_basepoint.pubkey
        return ImportedChannelBackupStorage(
            node_id=chan.node_id,
            privkey=self.node_keypair.privkey,
            funding_txid=chan.funding_outpoint.txid,
            funding_index=chan.funding_outpoint.output_index,
            funding_address=chan.get_funding_address(),
            host=peer_addr.host if peer_addr else '',
            port=peer_addr.port if peer_addr else 0,
            is_initiator=chan.constraints.is_initiator,
            channel_seed=chan.keys.channel_seed,
            channel_type=int(chan.storage['channel_type']),
            local_delay=chan.config[LOCAL].to_self_delay,
            remote_delay=chan.config[REMOTE].to_self_delay,
            remote_revocation_pubkey=chan.config[REMOTE].revocation_basepoint.pubkey,
            remote_payment_pubkey=chan.config[REMOTE].payment_basepoint.pubkey,
            local_payment_basepoint=local_payment_basepoint,
            multisig_funding_privkey=chan.keys.multisig_key.privkey,
        )

    def export_channel_backup(self, channel_id, *, password=None) -> str:
        """Historically, we allowed watching-only wallets and hardware wallets
        to have lightning channels.  Since these wallets do not have
        private keys, we use their master public key to encrypt
        channel backups. This allows users to import channel backups
        in these wallets.

        The creation of lightning channels in watching-only wallets
        has been disabled for anchor channels.

        Note that these are static backups: they
        only allow requesting a force close (and, in some scenarios,
        sweeping funds after a channel has been force closed).
        The LN node privkey is also contained (needed to establish a BOLT-08 transport with
        the counterparty and request the force-close).

        This makes the xpub somewhat sensitive: having *both* the wallet xpub
        and an encrypted-channel-backup allows the above actions.

        Platurum (BR-258): a wallet with a master private key encrypts and authenticates its backups with a key
        derived from that private key (see lnutil.channel_backup_key_from_xprv), so the xpub opens nothing; only a
        wallet without private keys still writes the legacy, xpub-encrypted format.
        """
        if self.channel_backups_are_private():
            return self.export_channel_backups([channel_id], password=password)
        self.logger.warning('this wallet has no private keys: its channel backup is encrypted with its xpub')
        xpub = self.wallet.get_fingerprint()
        backup_bytes = self.create_channel_backup(channel_id).to_bytes()
        assert backup_bytes == ImportedChannelBackupStorage.from_bytes(backup_bytes).to_bytes(), "roundtrip failed"
        encrypted = pw_encode_with_version_and_mac(backup_bytes, xpub)
        assert backup_bytes == pw_decode_with_version_and_mac(encrypted, xpub), "encrypt failed"
        return 'channel_backup:' + encrypted

    def channel_backups_are_private(self) -> bool:
        """Platurum (BR-258): whether this wallet's channel backups are keyed by its secret (else: legacy, xpub)"""
        ks = getattr(self.wallet, 'keystore', None)
        return isinstance(ks, BIP32_KeyStore) and not ks.is_watching_only()

    def _channel_backup_key(self, password=None) -> bytes:
        """Platurum (BR-258): the key of this wallet's keyed channel backups. Not stored: derived each time, with the
        password given, else the one in memory (a wallet loaded by the QML GUI is always unlocked). A locked wallet
        raises InvalidPassword, and never falls back to the legacy format."""
        if not self.channel_backups_are_private():
            raise util.UserFacingException(_("This is a watching-only wallet."))
        if not self.wallet.has_keystore_encryption():
            password = None  # the keystore is plaintext (a password, if any, encrypts the file only)
        else:
            if password is None:
                password = self.wallet.get_unlocked_password()
            self.wallet.keystore.check_password(password)  # a locked wallet: InvalidPassword
        return channel_backup_key_from_xprv(self.wallet.keystore.get_master_private_key(password))

    def export_channel_backups(self, channel_ids: Sequence[bytes], *, password=None) -> str:
        """Platurum (BR-258): ONE keyed backup string carrying the records of all the given channels"""
        key = self._channel_backup_key(password)
        records = []
        for channel_id in channel_ids:
            backup_bytes = self.create_channel_backup(channel_id).to_bytes()
            assert backup_bytes == ImportedChannelBackupStorage.from_bytes(backup_bytes).to_bytes(), "roundtrip failed"
            records.append(backup_bytes)
        encrypted = encrypt_channel_backup_package(records, key)
        assert records == decrypt_channel_backup_package(channel_backup_body(encrypted), key), "encrypt failed"
        return encrypted

    def decrypt_channel_backups(self, data: str, *, password=None) -> List[bytes]:
        """Platurum (BR-258): the records of a channel backup string, keyed (any number) or legacy (one):
        the one decoder of every import"""
        body = channel_backup_body(data)
        if is_keyed_channel_backup_body(body):
            return decrypt_channel_backup_package(body, self._channel_backup_key(password))
        xpub = self.wallet.get_fingerprint()
        return [ImportedChannelBackupStorage.decrypt_encrypted_str(data, password=xpub)]

    # --- Platurum (BR-259, track backup-places, plan v2 Р-Б/Р-В/Р-С): the wallet's ONE package and reading a place ---

    def wallet_channel_backup_records(self) -> List[Tuple[bytes, bytes]]:
        """(channel id, record) of every channel this wallet backs up in its one package: the live channels except
        REDEEMED and except old ones without static_remotekey (create_channel_backup does not make those), and every
        imported record except REDEEMED, as its stored bytes (never re-serialized: to_bytes() refuses a record of an
        older version). Channels found from the seed have no record. A live channel whose record cannot be built raises
        ChannelBackupPackageIncomplete: a package silently without it would erase it from every place."""
        records = []
        live = self.channels
        for channel_id, chan in live.items():
            if chan.get_state() == ChannelState.REDEEMED:
                continue
            if not chan.is_static_remotekey_enabled():
                self.logger.info(f'channel backup package: {channel_id.hex()} has no static_remotekey, not in it')
                continue
            try:
                records.append((channel_id, self.create_channel_backup(channel_id).to_bytes()))
            except Exception as e:
                raise ChannelBackupPackageIncomplete(channel_id) from e
        backups = self.channel_backups
        for cid_hex, blob in list(self.db.get_dict("imported_channel_backups").items()):
            channel_id = bytes.fromhex(cid_hex)
            if channel_id in live:
                continue
            cb = backups.get(channel_id)
            if cb is not None and cb.get_state() == ChannelState.REDEEMED:
                continue
            if not isinstance(blob, str):
                raise ChannelBackupPackageIncomplete(channel_id)
            records.append((channel_id, bytes.fromhex(blob)))
        return records

    def wallet_channel_state_records(self, record_ids, saved_at_for) -> List[Tuple[bytes, ChannelStateRecord]]:
        """Platurum (BR-267, track state-write, plan v2 D2): (channel id, state record) of every live channel whose static
        record the package carries and that has a state (FUNDED and later, not REDEEMED). Called where the core changes
        the channels (the asyncio loop). A record that cannot be built raises ChannelBackupPackageIncomplete: a package
        silently without it would let a place lose that channel's state."""
        out = []
        for channel_id in sorted(bytes(x) for x in record_ids):
            chan = self._channels.get(channel_id)
            if chan is None:
                continue  # an imported record: no state of this wallet
            try:
                record = chan.state_backup_record(saved_at_for)
                if record is not None:
                    ChannelStateRecord.from_bytes(record.to_bytes())  # what a reader of this version reads back
            except Exception as e:
                raise ChannelBackupPackageIncomplete(channel_id) from e
            if record is not None:
                out.append((channel_id, record))
        return out

    def channels_closed_on_chain(self, record_ids) -> FrozenSet[bytes]:
        """Platurum (BR-773, track closed-judge, plan v1 D2): those of `record_ids` (live channels and imported backups) that are
        CLOSED and whose funding output has, now, a spender with an SPV proof. The state alone is not enough: it does not go back
        when a reorganisation takes the closing tx out. A tx in the mempool, or in a block by the server's word only, is no
        closing. Called where the core changes the channels (the asyncio loop)."""
        adb = self.wallet.adb
        live, backups = self.channels, self.channel_backups
        out = set()
        for channel_id in record_ids:
            chan = live.get(channel_id) or backups.get(channel_id)
            if chan is None or chan.get_state() != ChannelState.CLOSED:
                continue
            closing_txid = adb.get_spender(chan.funding_outpoint.to_str())
            if closing_txid and adb.get_tx_height(closing_txid).conf > 0:
                out.add(bytes(channel_id))
        return frozenset(out)

    def wallet_carried_state_records(self, record_ids) -> Tuple[FrozenSet[bytes], Tuple[bytes, ...],
                                                                Dict[bytes, Tuple[bytes, ...]]]:
        """Platurum (BR-299, track state-carry, plan v2 D4): (ids, records, known) of field 5 — ids: every channel of
        `record_ids` this wallet does not hold itself (an imported record the package carries); records: the stored bytes
        of each one's merge top (imported_channel_states, never re-serialized), except a channel the node proved revoked
        (imported_channel_proofs), one whose merge verdict is 'gap', and one without an entry — those travel as their id
        only; known: for every channel that HAS merge records, those bytes — a judge input only, never written (D5.3c).
        Track carry-harden (plan v1 D1, BR-337 F-A4): a channel with any stored top record this build cannot read (another
        record version, a broken byte, a record of another channel, a malformed entry) travels as its id only and has no
        `known` — its stored bytes are never touched; D2 (R-CARRY-DOWNGRADE, remedy E3 of state-carry's review A): `known`
        covers every channel with readable merge records, whatever qechannelbackup.CARRY_STATES says (the writer asks for it
        in every round; the constant gates only what is written). Called where the core changes the channels (the asyncio
        loop). Under db.lock only the copies of the two dicts: nothing else is taken under it (never lnworker.lock /
        wallet.lock); the bytes are parsed after it."""
        live = self._channels
        ids = frozenset(bytes(x) for x in record_ids if bytes(x) not in live)
        with self.db.lock:
            stored = self._ss_states()
            proofs = self.db.get_dict('imported_channel_proofs')
            entries = {cid: _plain(stored[cid.hex()]) for cid in ids if cid.hex() in stored}
            proven = frozenset(cid for cid in ids if cid.hex() in proofs)
        records, known = [], {}
        for cid in sorted(entries):
            entry = entries[cid]
            try:  # D1: one unreadable record of the top → the whole channel as its id only (never a subset of the top)
                raw = tuple(bytes.fromhex(e['r']) for e in (entry.get('records') or []))
                if any(ChannelStateRecord.from_bytes(r).channel_id != cid for r in raw):
                    continue
                to_known = cid in proven or saved_state_verdict(entry.get('records') or [],
                                                                entry.get('nostate') or {}).verdict == 'gap'
            except Exception:
                continue
            if not raw:
                continue
            known[cid] = tuple(sorted(raw))
            if not to_known:
                records.extend(raw)
        return ids, tuple(sorted(records)), known

    def export_channel_backup_records(self, records: Sequence[bytes], *, seq: int, node: bytes, gone=(),
                                      states: Optional[Sequence[bytes]] = None, states_omitted: bool = False,
                                      carried_ids: Optional[Iterable[bytes]] = None, carried: Sequence[bytes] = (),
                                      carried_flags: int = 0, password=None) -> str:
        """the keyed package of the given records with its number, node and tombstones (never the legacy format). A
        tombstone of a channel whose record the package carries is never written (restore-lightning, plan v2 Р4).
        BR-267 (plan v2 D11): `states` (a list, also empty) writes field 4; `states_omitted` writes it with flag bit 0
        («Share»); None and False — no field (the package of before).
        BR-299 (track state-carry, plan v2 D3): `carried_ids` (None — no field 5) writes field 5 with `carried` and
        `carried_flags`; the wallet's writer passes it only while qechannelbackup.CARRY_STATES is on."""
        key = self._channel_backup_key(password)
        tombstones = channel_backup_tombstones(records, gone)
        carried_ids = None if carried_ids is None else frozenset(bytes(x) for x in carried_ids)
        encrypted = encrypt_channel_backup_package(list(records), key, seq=seq, node=node, gone=tombstones,
                                                   states=states, states_omitted=states_omitted,
                                                   carried_ids=carried_ids, carried=list(carried),
                                                   carried_flags=carried_flags)
        pkg = decrypt_channel_backup_package_with_tail(channel_backup_body(encrypted), key)
        assert list(records) == pkg.records and pkg.seq == seq and pkg.node == node and pkg.gone == tombstones, \
            "encrypt failed"
        written = states is not None or states_omitted
        assert (pkg.states_field == written and not pkg.states_unknown and pkg.states_omitted == bool(states_omitted)
                and sorted(pkg.states) == sorted(bytes(r) for r in (states or ()))), "encrypt failed"
        assert (pkg.carried_field == (carried_ids is not None) and not pkg.carried_unknown
                and pkg.carried_ids == (carried_ids or frozenset())
                and sorted(pkg.carried) == sorted(bytes(r) for r in carried)), "encrypt failed"
        return encrypted

    def export_wallet_channel_backups(self, *, seq: int, node: bytes, gone=(), password=None) -> Optional[str]:
        """the wallet's one package (wallet_channel_backup_records); None when there is no record (a package of
        none is not allowed)"""
        records = [record for _cid, record in self.wallet_channel_backup_records()]
        if not records:
            return None
        return self.export_channel_backup_records(records, seq=seq, node=node, gone=gone, password=password)

    def read_channel_backup_place(self, data, *, password=None) -> 'ChannelBackupPlaceReading':
        """what a place holds, read with this wallet's key and nothing imported. Only the keyed format: a legacy body
        is 'unreadable' as anything else this key does not open (legacy=False, BR-258 R9). InvalidPassword (a locked
        wallet) is raised."""
        if isinstance(data, (bytes, bytearray)):
            try:
                data = bytes(data).decode('utf-8')
            except UnicodeDecodeError:
                return ChannelBackupPlaceReading(kind='unreadable')
        text = data.strip()
        if not text:
            return ChannelBackupPlaceReading(kind='empty')
        try:
            body = channel_backup_body(text)
        except Exception:
            return ChannelBackupPlaceReading(kind='unreadable')
        if not is_keyed_channel_backup_body(body):
            return ChannelBackupPlaceReading(kind='unreadable')
        key = self._channel_backup_key(password)
        try:
            pkg = decrypt_channel_backup_package_with_tail(body, key)
        except ChannelBackupNotForThisWallet:
            return ChannelBackupPlaceReading(kind='unreadable')
        except ChannelBackupPackageError:
            return ChannelBackupPlaceReading(kind='newer_package')
        ids = []
        unreadable_records = 0
        for record in pkg.records:
            try:
                ids.append(ImportedChannelBackupStorage.from_bytes(record).channel_id())
            except Exception:
                unreadable_records += 1
        states, state_bytes = {}, {}
        for record in pkg.states:  # the parser handed over only records it read (a field it cannot read: none)
            r = ChannelStateRecord.from_bytes(record)
            states[r.channel_id] = r.summary()
            state_bytes[r.channel_id] = bytes(record)
        carried = {cid: () for cid in pkg.carried_ids}  # BR-299 (plan v2 D1): field 5 per channel
        for record in pkg.carried:
            cid = ChannelStateRecord.from_bytes(record).channel_id
            carried[cid] = carried[cid] + (bytes(record),)
        return ChannelBackupPlaceReading(
            kind='records', ids=frozenset(ids),
            hash=channel_backup_package_hash(pkg.records, pkg.gone, pkg.states, pkg.carried_ids, pkg.carried),
            seq=pkg.seq, node=pkg.node, unreadable_records=unreadable_records, records=tuple(pkg.records), gone=pkg.gone,
            states=states, states_unknown=pkg.states_unknown, state_bytes=state_bytes, carried=carried,
            carried_ids=pkg.carried_ids, carried_unknown=pkg.carried_unknown, carried_lock_aware=pkg.carried_lock_aware)

    # --- Platurum (BR-259, track restore-lightning, plan v2 Р2): a source the person chose ---

    CHANNEL_BACKUP_SOURCE_MAX = 1024 * 1024  # bytes: a bigger file is not a channel backup
    _CB_TOKEN_JOIN_MAX = 64                  # words a token wrapped by a mail or a messenger may be split into

    def read_channel_backup_source(self, data, *, legacy: bool, password=None) -> ChannelBackupSource:
        """every `channel_backup:` token of a file, a pasted text or a QR code, opened with this wallet's key (and, with
        `legacy`, the xpub of the legacy format). A token is taken up to its first whitespace; only if that does not
        open is it extended across the whitespace, word by word, and the first join that opens wins (the
        authentication decides, edit E3 of the plan re-check): a wrapped token is read, words after a token are not
        glued onto it. InvalidPassword (a locked wallet) is the kind 'locked', not an exception."""
        if isinstance(data, (bytes, bytearray)):
            if len(data) > self.CHANNEL_BACKUP_SOURCE_MAX:
                return ChannelBackupSource(kind='notbackup')
            try:
                data = bytes(data).decode('utf-8')
            except UnicodeDecodeError:
                return ChannelBackupSource(kind='notbackup')
        if not isinstance(data, str) or len(data) > self.CHANNEL_BACKUP_SOURCE_MAX:
            return ChannelBackupSource(kind='notbackup')
        magic = 'channel_backup:'
        packages, kinds, message, key_box = [], set(), '', {}
        newer_seen = False

        def key():
            if 'key' not in key_box:
                key_box['key'] = self._channel_backup_key(password)
            return key_box['key']

        for chunk in data.split(magic)[1:]:
            words = chunk.split()
            first = None   # the kind the token itself (no join) gets
            opened = False
            for k in range(1, min(len(words), self._CB_TOKEN_JOIN_MAX) + 1):
                if not _is_base64_word(words[k - 1]):
                    break
                try:
                    result = self._open_channel_backup_token(magic + ''.join(words[:k]), key, legacy=legacy)
                except util.InvalidPassword:
                    return ChannelBackupSource(kind='locked')
                except util.UserFacingException as e:  # no private key: it cannot open a keyed backup
                    first, message = 'nokeys', str(e)
                    break
                if isinstance(result, ChannelBackupSourcePackage):
                    packages.append(result)
                    opened = True
                    break
                if first is None:
                    first = result
                if result == 'newer':
                    newer_seen = True  # BR-270 (fix round 1, review A F2)
                    break  # authentic: a longer join cannot open
            if not opened:
                kinds.add(first or 'notbackup')
        if packages:
            return ChannelBackupSource(kind='legacy' if all(p.legacy for p in packages) else 'records',
                                       packages=tuple(packages), newer=newer_seen)
        for kind in ('nokeys', 'newer', 'foreign'):
            if kind in kinds:
                return ChannelBackupSource(kind=kind, message=message if kind == 'nokeys' else '')
        return ChannelBackupSource(kind='notbackup')

    def _open_channel_backup_token(self, token: str, key, *, legacy: bool):
        """a ChannelBackupSourcePackage, or the kind of the failure: 'notbackup' | 'foreign' | 'newer'"""
        try:
            body = channel_backup_body(token)
        except Exception:
            return 'notbackup'
        if not body:
            return 'notbackup'
        if is_keyed_channel_backup_body(body):
            try:
                pkg = decrypt_channel_backup_package_with_tail(body, key())
            except ChannelBackupNotForThisWallet:
                return 'foreign'
            except ChannelBackupPackageError:
                return 'newer'
            return ChannelBackupSourcePackage(records=tuple(pkg.records), seq=pkg.seq, node=pkg.node, gone=pkg.gone,
                                              extra=dict(pkg.extra), states=tuple(pkg.states),
                                              states_field=pkg.states_field, states_omitted=pkg.states_omitted,
                                              states_unknown=pkg.states_unknown, carried_ids=pkg.carried_ids,
                                              carried=tuple(pkg.carried), carried_field=pkg.carried_field,
                                              carried_lock_aware=pkg.carried_lock_aware,
                                              carried_unknown=pkg.carried_unknown)
        if not legacy:
            return 'foreign'  # a place the wallet reads itself: the keyed format only (BR-258 R9)
        try:
            blob = ImportedChannelBackupStorage.decrypt_encrypted_str(token, password=self.wallet.get_fingerprint())
        except Exception:
            return 'foreign'
        return ChannelBackupSourcePackage(records=(blob,), legacy=True)

    async def request_force_close(self, channel_id: bytes, *, connect_str=None) -> None:
        # Platurum (BR-270, track state-restore, plan v4 D12 = Б5): ANY request of an imported backup stamps
        # requested_ts / last_try_ts BEFORE branching — the CLI's connect_str branch skips the backup function below
        imported = self._ss_is_imported(channel_id)
        if imported:
            self._ss_stamp_request(channel_id)
        if chan := self.get_channel_by_id(channel_id):
            peer = self.lnpeermgr.get_peer_by_pubkey(chan.node_id)
            if (chan.is_behind() and chan.get_state() not in (ChannelState.WE_ARE_TOXIC, ChannelState.REQUESTED_FCLOSE)
                    and chan.peer_state != PeerState.GOOD):
                # Platurum (BR-328, plan v2 D4/D6): the ordinary reestablish first, so that the node proves we are
                # behind (WE_ARE_TOXIC, its point stored → our to_remote can be swept); the request follows the proof
                # (_behind_request_hook). The upstream flag here would send the zeroed request INSTEAD of our
                # channel_reestablish, and the node's would be dropped (lnpeer on_channel_reestablish).
                chan.request_after_proof = True
            else:
                chan.should_request_force_close = True
            if peer:
                peer.close_and_cleanup()  # to force a reconnect
        elif connect_str:
            peer = await self.lnpeermgr.add_peer(connect_str)
            await peer.request_force_close(channel_id)
            if imported:
                self._ss_request_delivered(channel_id)
        elif channel_id in self.channel_backups:
            network_ok = imported and self.our_network_refusal() is None
            try:
                await self._request_force_close_from_backup(channel_id)
            except ChannelBackupPeerUnreachable as e:
                if network_ok and not e.handshake and self.our_network_refusal() is None:
                    self._ss_note_failure(channel_id)  # a failure that counts: our own network held (D6)
                raise
            if imported:
                self._ss_request_delivered(channel_id)
        else:
            raise Exception(f'Unknown channel {channel_id.hex()}')

    # Platurum (BR-258): the outcome of importing one record (import_channel_backups)
    CB_IMPORTED = 'imported'
    CB_REPLACED = 'replaced'  # an imported record of the same channel, not newer, was there: replaced, as before
    CB_IMPORTED_CANNOT_SWEEP = 'imported_cannot_sweep'
    CB_LIVE_CHANNEL = 'live_channel'  # this wallet has the channel itself: nothing to do
    CB_ALREADY_PRESENT = 'already_present'  # the same record is imported already: nothing touched
    CB_OLDER_THAN_PRESENT = 'older_than_present'
    CB_UNREADABLE = 'unreadable'  # a record of an authentic package this version cannot parse
    CB_REDEEMED = 'redeemed'  # a package of this wallet marks the channel finished: not imported (restore-lightning)
    CB_WRITTEN = (CB_IMPORTED, CB_REPLACED, CB_IMPORTED_CANNOT_SWEEP)
    CB_FAILED_BY_WEIGHT = (CB_UNREADABLE, CB_IMPORTED_CANNOT_SWEEP, CB_OLDER_THAN_PRESENT)  # the heaviest first

    def import_channel_backup(self, data, *, password=None) -> None:
        """One backup string, as the GUIs and the CLI paste it. A failed record raises: one record as before this
        version; several after every readable record is written, with the heaviest failure and how many were
        written. A channel this wallet has, or the same record again, is a quiet no-op, except that a one-record
        string whose record cannot be used to request a force close warns again, as at every import before."""
        results, errors = self._import_channel_backups(data, password=password)
        failed = [outcome for outcome in self.CB_FAILED_BY_WEIGHT if any(r[2] == outcome for r in results)]
        if (len(results) == 1 and results[0][2] == self.CB_ALREADY_PRESENT
                and not self._channel_backups[results[0][1]].can_sweep_their_ctx_to_remote()):
            failed = [self.CB_IMPORTED_CANNOT_SWEEP]  # nothing touched; the record kept is still unusable
        if not failed:
            return
        worst = failed[0]
        if worst == self.CB_UNREADABLE:
            error = errors[next(r[0] for r in results if r[2] == worst)]
            if len(results) == 1:
                raise error
            message = str(error)
        elif worst == self.CB_OLDER_THAN_PRESENT:
            message = _("You already have a newer version of this backup in your wallet.")
        else:
            # the user has lost their channel state and cannot locally force close. If they'd request a remote fclose
            # they wouldn't be able to claim their to_remote output. However, they could collaborate with the channel
            # counterparty (likely one of the hardcoded trampolines) and manually construct a transaction to spend
            # the channel funding UTXO as they do have the multisig key in their backup ("manual collaborative close").
            message = _("The channel backup you imported cannot be used to request a force close. Please generate a new backup. "
                        "If you lost your wallet data, please open an issue on GitHub.")
        if len(results) > 1:
            written = sum(1 for r in results if r[2] in self.CB_WRITTEN)
            message += '\n\n' + _("{} of {} channel backups were imported.").format(written, len(results))
        raise util.UserFacingException(message)

    def import_channel_backups(self, data, *, password=None) -> List[Tuple[int, Optional[bytes], str]]:
        """Platurum (BR-258): every record of a backup string -> (its index, its channel id or None, its outcome);
        raises only when the string itself cannot be read (format, authentication, password)"""
        return self._import_channel_backups(data, password=password)[0]

    def _import_channel_backups(self, data, *, password=None):
        """the wrappers (the desktop, the CLI, the classic QML window): one string, the exceptions of before; the
        package's number counts (restore-lightning, plan v2 Р3), its tombstones do not (F14: T = ∅)"""
        return self._import_packages([self._decrypt_channel_backup_package(data, password=password)],
                                     tombstones=frozenset())

    def _decrypt_channel_backup_package(self, data: str, *, password=None) -> 'ChannelBackupSourcePackage':
        """one backup string, keyed (with its tail) or legacy; raises as decrypt_channel_backups did (the tail adds
        ChannelBackupPackageError for a malformed field)"""
        body = channel_backup_body(data)
        if is_keyed_channel_backup_body(body):
            pkg = decrypt_channel_backup_package_with_tail(body, self._channel_backup_key(password))
            return ChannelBackupSourcePackage(records=tuple(pkg.records), seq=pkg.seq, node=pkg.node, gone=pkg.gone)
        xpub = self.wallet.get_fingerprint()
        return ChannelBackupSourcePackage(
            records=(ImportedChannelBackupStorage.decrypt_encrypted_str(data, password=xpub),), legacy=True)

    def import_channel_backup_packages(self, packages: Sequence['ChannelBackupSourcePackage'], *,
                                       tombstones: FrozenSet[bytes] = frozenset(),
                                       alive: Optional[Callable[[], bool]] = None) -> List[Tuple[int, Optional[bytes], str]]:
        """Platurum (BR-259, track restore-lightning, plan v2 §2): the merge by channel of the packages of one source.
        Every record is parsed before the first one is written; per channel ONE winner (the record version first, then
        the package of the node that owns the channel against another node's, then the bigger number within one node,
        then the later read); a channel in `tombstones` that this wallet holds no record of is not imported
        ('redeemed'). Returns (the index of the winning record over all the packages, its channel id or None, its
        outcome) — once per channel, once per unreadable record. `alive` is asked under the db's lock before each
        write: False raises ChannelBackupImportStopped (the records written before stay)."""
        return self._import_packages(packages, tombstones=tombstones, alive=alive)[0]

    @staticmethod
    def _cb_owner(cb_storage: ImportedChannelBackupStorage) -> Optional[bytes]:
        """the node that owns the channel: the pubkey of the record's node private key"""
        try:
            import electrum_ecc as ecc
            return ecc.ECPrivkey(cb_storage.privkey).get_public_key_bytes(compressed=True)
        except Exception:
            return None

    @staticmethod
    def _cb_rank(new: Tuple[int, Optional[bytes], int], old: Tuple[int, Optional[bytes], int],
                 owner: Optional[bytes]) -> int:
        """> 0: `new` (backup_version, node of its package, its number) wins over `old`; 0: they cannot be told apart
        (the later read wins, as BR-258 did at an equal version); < 0: `old` stays (plan v2 §2 step 2, F2)"""
        (new_v, new_node, new_seq), (old_v, old_node, old_seq) = new, old
        if new_v != old_v:
            return 1 if new_v > old_v else -1
        if new_node is not None and old_node is not None and new_node != old_node:
            new_owner, old_owner = new_node == owner, old_node == owner
            if new_owner != old_owner:
                return 1 if new_owner else -1
            return 0  # two other nodes' counters: not comparable
        return (new_seq > old_seq) - (new_seq < old_seq)

    def _import_packages(self, packages, *, tombstones, alive=None):
        parsed, errors, index = [], {}, 0
        for pkg in packages:  # every record is parsed before the first one is written
            for blob in pkg.records:
                try:
                    parsed.append((index, blob, ImportedChannelBackupStorage.from_bytes(blob), pkg))
                except Exception as e:
                    errors[index] = e
                    parsed.append((index, blob, None, pkg))
                index += 1
        results, winners, order = [], {}, []
        for index, blob, cb_storage, pkg in parsed:
            if cb_storage is None:
                results.append((index, None, self.CB_UNREADABLE))
                continue
            cid = cb_storage.channel_id()
            best = winners.get(cid)
            if best is None:
                order.append(cid)
                winners[cid] = (index, blob, cb_storage, pkg)
                continue
            rank = self._cb_rank((cb_storage.backup_version, pkg.node, pkg.seq),
                                 (best[2].backup_version, best[3].node, best[3].seq), self._cb_owner(cb_storage))
            if rank >= 0:
                winners[cid] = (index, blob, cb_storage, pkg)
        evidence = self._ss_import_evidence(parsed)  # BR-270 (plan v4 D14): the state records of every package of the call
        for cid in order:
            index, blob, cb_storage, pkg = winners[cid]
            outcome = self._import_channel_backup_record(blob, cb_storage, seq=pkg.seq, node=pkg.node,
                                                         tombstones=tombstones, alive=alive,
                                                         states=evidence.get(cid, ((), {})))
            results.append((index, cid, outcome))
        results.sort(key=lambda r: r[0])
        return results, errors

    def _cb_meta(self) -> dict:
        """Platurum (BR-259, track restore-lightning, plan v2 Р3): per imported record, the package it came from —
        {'imported_seq': its number, 'imported_node': its node (hex) or None}"""
        return self.db.get_dict("imported_channel_backup_meta")

    def _import_channel_backup_record(self, cb_blob: bytes, cb_storage: ImportedChannelBackupStorage, *,
                                      seq: int = 0, node: Optional[bytes] = None,
                                      tombstones: FrozenSet[bytes] = frozenset(),
                                      alive: Optional[Callable[[], bool]] = None, states=((), {})) -> str:
        channel_id = cb_storage.channel_id()
        if channel_id in self._channels or channel_id.hex() in self.db.get_dict("channels"):
            return self.CB_LIVE_CHANNEL
        d = self.db.get_dict("imported_channel_backups")
        meta = self._cb_meta()
        new_meta = {'imported_seq': int(seq or 0), 'imported_node': node.hex() if node else None}
        replaced = False
        state_cands, state_nostate = states
        existing_backup = self._channel_backups.get(channel_id)
        if existing_backup is not None and existing_backup.is_imported:
            stored = meta.get(channel_id.hex()) or {}
            stored_node = bytes.fromhex(stored['imported_node']) if stored.get('imported_node') else None
            rank = self._cb_rank((cb_storage.backup_version, node, int(seq or 0)),
                                 (existing_backup.cb.backup_version, stored_node, int(stored.get('imported_seq') or 0)),
                                 self._cb_owner(cb_storage))
            if d.get(channel_id.hex()) == cb_blob.hex() or rank < 0:
                # BR-270 (plan v4 D14): «already loaded» and «a newer one kept» still merge the state records, in the
                # meta's section when there is one, else in a section of their own; both ask alive()
                with self.db.lock:
                    merged = self._ss_merged_entry_locked(channel_id.hex(), state_cands, state_nostate)
                    # the same record seen in a newer package: its number goes up (plan v2 §2, V8)
                    meta_up = rank > 0 and d.get(channel_id.hex()) == cb_blob.hex()
                    if merged is not None or meta_up:
                        if alive is not None and not alive():
                            raise ChannelBackupImportStopped()
                        if merged is not None:
                            self._ss_states()[channel_id.hex()] = merged
                        if meta_up:
                            meta[channel_id.hex()] = new_meta
                        self.wallet.save_db()
                if merged is not None:  # track carry-harden (plan v1 D3): the carry changed, after the save, outside db.lock
                    util.trigger_callback('saved_state_carry', self.wallet)
                return self.CB_ALREADY_PRESENT if d.get(channel_id.hex()) == cb_blob.hex() else self.CB_OLDER_THAN_PRESENT
            replaced = True
        elif channel_id in tombstones:
            return self.CB_REDEEMED  # finished for good: never imported as open (N6)
        self.logger.info(f'importing channel backup: {channel_id.hex()}')
        cb = ChannelBackup(cb_storage, lnworker=self)
        # fix round 1 (review A A1 / B F2): under db.lock ONLY the alive-check, the record + its number and the save —
        # never the wallet's lock (set_reserved_state_of_address) nor this lnworker's lock under it: the history sync
        # takes wallet.lock → db.lock and remove_channel lnworker.lock → db.lock; the rest after, in the base's order
        with self.db.lock:
            if alive is not None and not alive():
                raise ChannelBackupImportStopped()
            d[channel_id.hex()] = cb_blob.hex()
            meta[channel_id.hex()] = new_meta
            if not replaced:  # fix round 1 (review A N4): a fresh import never revives a choice / a publish left behind
                self._ss_drop_leftover_locked(channel_id.hex(), bytes(cb.node_id))  # (an older build's removal keeps the state entry)
            self._ss_merge_locked(channel_id.hex(), state_cands, state_nostate)  # BR-270: in the record's section
            self.wallet.save_db()
        with self.lock:
            self._channel_backups[channel_id] = cb
        self.wallet.set_reserved_addresses_for_chan(cb, reserved=True)
        util.trigger_callback('channels_updated', self.wallet)
        self.lnwatcher.remove_callback(cb.funding_outpoint.to_str())
        self.lnwatcher.add_channel(cb)
        if not cb.can_sweep_their_ctx_to_remote():
            return self.CB_IMPORTED_CANNOT_SWEEP
        return self.CB_REPLACED if replaced else self.CB_IMPORTED

    def has_conflicting_backup_with(self, remote_node_id: bytes):
        """ Returns whether we have an active channel with this node on another device, using same local node id. """
        channel_backup_peers = [
            cb.node_id for cb in self.channel_backups.values()
            if (not cb.is_closed() and cb.get_local_pubkey() == self.node_keypair.pubkey)]
        return any(remote_node_id.startswith(cb_peer_nodeid) for cb_peer_nodeid in channel_backup_peers)

    def remove_channel_backup(self, channel_id):
        chan = self.channel_backups[channel_id]
        assert chan.can_be_deleted()
        found = False
        onchain_backups = self.db.get_dict("onchain_channel_backups")
        imported_backups = self.db.get_dict("imported_channel_backups")
        if channel_id.hex() in onchain_backups:
            onchain_backups.pop(channel_id.hex())
            found = True
        if channel_id.hex() in imported_backups:
            # BR-270 (state-restore, coord-edits-v4-final E4′): in the same db.lock section that pops the channel's state
            # entry — and never under lnworker.lock (taken below) — what the merge had seen goes into the floor, which no
            # removal pops: a later import of the channel starts from it, as if those packages were read again
            with self.db.lock:
                imported_backups.pop(channel_id.hex())
                self._cb_meta().pop(channel_id.hex(), None)  # its number goes with it (restore-lightning, plan v2 Р3)
                self._ss_floor_and_pop_locked(channel_id.hex(), bytes(chan.node_id), redeemed=chan.is_redeemed())
            found = True
        if not found:
            raise Exception('Channel not found')
        with self.lock:
            self._channel_backups.pop(channel_id)
        self.lnwatcher.remove_callback(chan.funding_outpoint.to_str())
        self.wallet.set_reserved_addresses_for_chan(chan, reserved=False)
        if self.channel_watch_filler is not None:  # Platurum (BR-135)
            asyncio.run_coroutine_threadsafe(
                self.channel_watch_filler.forget_channel(chan.funding_outpoint.to_str()), get_asyncio_loop())
        self.wallet.save_db()
        util.trigger_callback('channels_updated', self.wallet)

    async def _request_force_close_from_backup(self, channel_id: bytes):
        """Platurum (track emu-restore, coord82's decision of 13.12): a node that did not answer
        (ChannelBackupPeerUnreachable) is an outcome both callers handle (request_force_close, close_channel_from_saved_state):
        ONE info line, raised on as before; any other exception is logged by log_exceptions exactly as before (ERROR,
        traceback, `Exception in _request_force_close_from_backup`) and raised on. Why this form: log_exceptions logs every
        exception that leaves the function it wraps, so the narrow catch stands INSIDE it and hands the silence out as a
        value"""
        @log_exceptions
        async def _request_force_close_from_backup(self):   # the name log_exceptions writes, as before
            try:
                await self._request_force_close_from_backup_body(channel_id)
            except ChannelBackupPeerUnreachable as e:
                return e
            return None
        unreachable = await _request_force_close_from_backup(self)
        if unreachable is not None:
            self.logger.info(f'requesting channel force close: {unreachable}')
            raise unreachable

    async def _request_force_close_from_backup_body(self, channel_id: bytes):
        cb = self.channel_backups.get(channel_id)
        if not cb:
            raise Exception(f'channel backup not found {self.channel_backups}')
        cb = cb.cb # storage
        self.logger.info(f'requesting channel force close: {channel_id.hex()}')
        if isinstance(cb, ImportedChannelBackupStorage):
            node_id = cb.node_id
            privkey = cb.privkey
            addresses = [(cb.host, cb.port, 0)]
        else:
            assert isinstance(cb, OnchainChannelBackupStorage)
            privkey = self.node_keypair.privkey
            for pubkey, peer_addr in trampolines_by_id().items():
                if pubkey.startswith(cb.node_id_prefix):
                    node_id = pubkey
                    addresses = [(peer_addr.host, peer_addr.port, 0)]
                    break
            else:
                # we will try with gossip (see below)
                addresses = []

        # Platurum (BR-270, track state-restore, plan v4 D6, D11, S7, S9): one handshake flag across both passes; each
        # address attempt bounded; the wait for the node's channel_reestablish INSIDE the group (its message loop keeps
        # running), only for a channel with a stored state record
        handshake = {'seen': False}
        imported_cb = isinstance(cb, ImportedChannelBackupStorage)
        want_proof = imported_cb and bool(self._ss_entry(channel_id.hex())['records'])
        # fix round 1 (review B minor): one event per request, so that two requests of one channel never pop each other's
        reest_event = asyncio.Event() if want_proof else None
        if want_proof:
            self._ss_reest_events.setdefault((bytes(cb.node_id), bytes(channel_id)), set()).add(reest_event)

        async def _request_fclose(addresses):
            for host, port, timestamp in addresses:
                peer = None
                # fix round 1 (review A F1 = B F-B1): the request counts as delivered once Peer.request_force_close
                # returned while this connection's message loop still ran (both messages written to a live connection).
                # Whatever ends the connection after that — the node closing it as it force-closes, the proof wait's
                # bound — does not turn a delivered request into «could not be reached»
                sent = {'delivered': False, 'loop': None}
                try:
                    if not host:  # a record made while the channel had no address (create_channel_backup): the map
                        continue
                    peer_addr = LNPeerAddr(host, port, node_id)
                    transport = LNTransport(privkey, peer_addr, e_proxy=ESocksProxy.from_network_settings(self.network))
                    peer = Peer(self, node_id, transport, is_channel_backup=True)

                    async def request_then_wait(peer=peer, sent=sent):
                        await peer.request_force_close(channel_id)
                        loop_task = sent['loop']
                        if loop_task is not None and not loop_task.done():
                            sent['delivered'] = True
                        if want_proof and sent['delivered']:  # the wait only while the connection stays up
                            try:
                                await util.wait_for2(reest_event.wait(), self.SAVED_STATE_REESTABLISH_WAIT)
                            except asyncio.TimeoutError:
                                pass
                    async with util.async_timeout(self._ss_attempt_bound()):
                        async with OldTaskGroup(wait=any) as group:
                            sent['loop'] = await group.spawn(peer._message_loop())
                            await group.spawn(request_then_wait())
                    async with util.async_timeout(1):
                        peer.transport.close()
                        await peer.transport.writer.wait_closed()  # flush write-buffer
                    return True
                except Exception as e:
                    if sent['delivered']:  # the request reached the node; the connection ended after it
                        self.logger.info(f'the request reached {host}; then the connection ended: {e!r}')
                        try:
                            peer.transport.close()
                        except Exception:
                            pass
                        return True
                    self.logger.info(f'failed to connect {host} {e!r}')
                    if peer is not None and peer._sent_init:  # the handshake finished: the node is online (F2)
                        handshake['seen'] = True
                        if imported_cb:
                            self._ss_note_reach(node_id)
                    continue
            else:
                return False

        try:
            # try first without gossip db
            success = await _request_fclose(addresses)
            if success:
                return
            # try with gossip db. Platurum (BR-259, track restore-lightning, plan v2 Р6): an imported record knows the
            # whole node id (it has no prefix); every way that does not reach the node is ONE typed outcome
            imported = isinstance(cb, ImportedChannelBackupStorage)
            channel_db = None if self.uses_trampoline() else self.network.channel_db
            if channel_db is None:
                raise ChannelBackupPeerUnreachable(cb.node_id if imported else None, handshake=handshake['seen'])
            try:
                node_id = cb.node_id if imported else channel_db.get_node_by_prefix(cb.node_id_prefix)
            except Exception:  # fix round 1 (review B F6): the map does not know the node (it raises 'node not found')
                raise ChannelBackupPeerUnreachable(None, handshake=handshake['seen'])
            addresses_from_gossip = channel_db.get_node_addresses(node_id) if node_id else []
            if not addresses_from_gossip:
                raise ChannelBackupPeerUnreachable(node_id, handshake=handshake['seen'])
            success = await _request_fclose(addresses_from_gossip)
            if not success:
                raise ChannelBackupPeerUnreachable(node_id, handshake=handshake['seen'])
        finally:
            if want_proof:
                key = (bytes(cb.node_id), bytes(channel_id))
                events = self._ss_reest_events.get(key)
                if events is not None:
                    events.discard(reest_event)
                    if not events:
                        self._ss_reest_events.pop(key, None)
                self._ss_check_proof(cb.node_id, channel_id)

    # --- Platurum (BR-270, track state-restore, plan v4 + coord-edits-v4-final): close a channel by itself from its
    # saved state. ONE function signs and broadcasts a record's commitment (close_channel_from_saved_state), for the
    # person («Close now»), for a deadline the person chose, and for every retry of the broadcast; every guard runs in it.
    # Stored in the core (wallet DB, lazy keys): imported_channel_states, imported_channel_proofs (never removed),
    # imported_channel_floor (never removed), imported_channel_sources. Writes: copy → modify → assign the whole entry,
    # under db.lock only (never wallet.lock / lnworker.lock under it). Records and secrets are never logged.

    SAVED_STATE_DELAYS = {'1d': 86400, '7d': 7 * 86400}
    SAVED_STATE_ATTEMPT_FRESH = 30      # s: the fresh attempt ended at most this long before signing and broadcasting
    SAVED_STATE_REESTABLISH_WAIT = 5    # s: the wait for the node's channel_reestablish after init (the proof)
    SAVED_STATE_TICK_GAP = 240          # s: a channel is handled by a tick at most this often (except at load)
    SAVED_STATE_RETRY_GAP = 600         # s: a broadcast that was not seen is retried at most this often
    SAVED_STATE_MAP_WAIT = 120          # s: the wait for the gossip map before an attempt (F4)
    SAVED_STATE_RESUME_WAIT = 30        # s: the wait for the peers' resume after a return to the screen (F7)
    SAVED_STATE_REACH_WINDOW = 600      # s: a reach this recent refuses (R7)
    SAVED_STATE_REREAD_WAIT = 60        # s: the re-read provider's time
    SAVED_STATE_LOAD_POLL = 5           # s: the load tick's poll for our own network
    SAVED_STATE_PROVIDER_WAIT = 30      # s: the load tick's wait for the GUI's re-read provider (edit E6)
    SAVED_STATE_PENDING_TRIES = 3       # (d) requests of a channel before the ordinary gap applies (S5)
    SAVED_STATE_SAME_NODE_GAP = 5.0     # s: two requests to one node (slice-3 amendment A1)
    SAVED_STATE_RETRY_AFTER = 10.0      # s: the one retry of a request to a node that answered in this batch (A1)
    _ss_sleep = staticmethod(asyncio.sleep)

    _SS_DEFAULT = {
        'records': [], 'nostate': {}, 'requested_ts': None, 'last_try_ts': None, 'last_ok_ts': None,
        'last_fail_ts': None, 'request_pending': False, 'choice': None, 'published': None, 'auto': None,
    }
    _SS_LIVE = ('signed', 'sent', 'not_accepted')  # a published state the person cannot delete the backup in (M7)
    # fix round 2 (review A G2), BR-296 K2 (plan v1 D2): refusals that are POSITIVE evidence of a state newer than a
    # published commitment — a retry withdraws on them; the evidence is `stale`/`final` of the merged verdict (step 3 and
    # step 7), `newer` (the digest moved during the attempt: step 7 only) and `proven` (step 1, step 7, the broadcast).
    # `conflict` is ambiguity, not proof: it refuses and keeps the commitment due (M7 holds), like every other refusal
    # (unread, gap, no_source, our_network, …)
    _SS_REVOKED_VERDICT = ('stale', 'final')
    _SS_REVOKED_AFTER = _SS_REVOKED_VERDICT + ('newer',)

    def _ss_init(self):
        self._ss_stopping = False
        self._ss_reach = {}        # node id -> (count, monotonic time of the last reach): in-process only
        self._ss_reach_wall = {}   # node id -> wall time of the last reach
        self._ss_reest = {}        # (node id, channel id) -> (next_revocation_number, secret) from channel_reestablish
        self._ss_reest_events = {}  # (node id, channel id) -> {asyncio.Event}: one per request waiting for the answer
        self._ss_node_locks = {}   # node id -> asyncio.Lock, owned by close_channel_from_saved_state (R4)
        self._ss_tick_lock = None  # asyncio.Lock, made on the loop
        self._ss_tick_again = False
        self._ss_last_tick = {}    # channel id -> monotonic time it was last handled by a tick
        self._ss_pending_tries = {}  # channel id -> (d) requests while the node only handshakes (S5)
        self._ss_provider = None   # the re-read provider (D8)
        self._ss_tasks = set()
        _saved_state_wallets.add(self)

    # -- storage --

    def _ss_states(self):
        return self.db.get_dict('imported_channel_states')

    def _ss_entry(self, cid_hex: str) -> dict:
        """a plain copy of the channel's entry, with every field"""
        entry = dict(copy.deepcopy(self._SS_DEFAULT))
        stored = self._ss_states().get(cid_hex)
        if stored is not None:
            entry.update(_plain(stored))
        return entry

    def _ss_put(self, cid_hex: str, entry: dict) -> None:
        """the whole entry, under db.lock, saved"""
        with self.db.lock:
            if self._ss_stopping:
                return
            self._ss_states()[cid_hex] = entry
            self.wallet.save_db()

    def _ss_update(self, cid_hex: str, fn: Callable[[dict], None]) -> dict:
        """read → change → write the whole entry in ONE db.lock section (F13); returns the entry written"""
        with self.db.lock:
            entry = self._ss_entry(cid_hex)
            fn(entry)
            if not self._ss_stopping:
                self._ss_states()[cid_hex] = entry
                self.wallet.save_db()
            return entry

    def _ss_merged_entry_locked(self, cid_hex: str, cands, nostate) -> Optional[dict]:
        """(under db.lock) the entry with `cands` [(record bytes, {node: seq})] and `nostate` merged in, starting from the
        floor (E4′); None when nothing changes, or when there is nothing to keep"""
        states = self._ss_states()
        old = _plain(states[cid_hex]) if cid_hex in states else None
        floor = _plain(self.db.get_dict('imported_channel_floor').get(cid_hex)) or {}
        if old is None and not cands and not nostate and not floor:
            return None
        entry = dict(copy.deepcopy(self._SS_DEFAULT))
        if old:
            entry.update(old)
        pool = [(bytes.fromhex(e['r']), e.get('seen') or {}) for e in list(entry['records']) + list(floor.get('records') or [])]
        pool += [(bytes(raw), dict(seen)) for raw, seen in cands]
        entry['records'] = saved_state_top(pool)
        ns = dict(entry['nostate'] or {})
        for src in (floor.get('nostate') or {}, nostate or {}):
            for node, seq in src.items():
                ns[str(node)] = max(int(seq), int(ns.get(str(node), 0)))
        entry['nostate'] = dict(sorted(ns.items()))
        if old is not None and entry == {**dict(copy.deepcopy(self._SS_DEFAULT)), **old}:
            return None
        if old is None and not entry['records'] and not entry['nostate']:
            return None
        return entry

    def _ss_merge_locked(self, cid_hex: str, cands, nostate) -> bool:
        entry = self._ss_merged_entry_locked(cid_hex, cands, nostate)
        if entry is None:
            return False
        self._ss_states()[cid_hex] = entry
        return True

    def _ss_drop_leftover_locked(self, cid_hex: str, node_id: Optional[bytes] = None) -> None:
        """(under db.lock; fix round 1, review A N4) the channel is imported afresh, yet its state entry is there: an older
        build removed the backup and left the entry. Its records, nostate and contact marks stay (evidence the merge had
        seen, as the floor keeps); a choice or a published commitment of that earlier life never comes back.
        BR-306 (plan v1 D5, W2): the txid of that commitment goes into the floor's signed list first"""
        states = self._ss_states()
        if cid_hex not in states:
            return
        entry = _plain(states[cid_hex])
        if entry.get('choice') is None and entry.get('published') is None:
            return
        self._ss_note_signed_locked(cid_hex, entry.get('published'), node_id)
        entry['choice'] = None
        entry['published'] = None
        states[cid_hex] = entry

    @classmethod
    def _ss_signed_item(cls, pub, node_id: Optional[bytes], *, redeemed: bool = False) -> Optional[dict]:
        """BR-306 (plan v1 D5): the floor's item of a published commitment, or None: no txid. `reason`: the withdraw
        reason; a live one popped at REDEEMED → 'closed' (M7 allows a live pop nowhere else); otherwise None"""
        if not isinstance(pub, dict) or not isinstance(pub.get('txid'), str) or not pub.get('txid'):
            return None
        reason = pub.get('reason') if pub.get('state') == 'withdrawn' else None
        if reason is None and redeemed and pub.get('state') in cls._SS_LIVE:
            reason = 'closed'
        return {'txid': str(pub['txid']), 'reason': None if reason is None else str(reason),
                'node': bytes(node_id).hex() if node_id else None}

    @staticmethod
    def _ss_signed_merged(signed, item: Optional[dict]) -> list:
        """the floor's signed list with `item` merged in by txid: nothing is ever removed; a reason replaces None, a node
        replaces None; sorted by txid"""
        by_txid = {}
        for x in list(signed or []) if isinstance(signed, list) else []:
            if isinstance(x, dict) and isinstance(x.get('txid'), str):
                by_txid[x['txid']] = {'txid': x['txid'], 'reason': x.get('reason'), 'node': x.get('node')}
        if item is not None:
            old = by_txid.get(item['txid'])
            if old is None:
                by_txid[item['txid']] = dict(item)
            else:
                old['reason'] = item['reason'] if item['reason'] is not None else old['reason']
                old['node'] = item['node'] if item['node'] is not None else old['node']
        return [by_txid[t] for t in sorted(by_txid)]

    def _ss_note_signed_locked(self, cid_hex: str, pub, node_id: Optional[bytes], *, redeemed: bool = False) -> None:
        """(under db.lock) BR-306 (plan v1 D5): a commitment this wallet signed from a copy leaves its entry — its txid is
        kept in the never-removed floor, so the transaction page keeps Broadcast and Share closed for it"""
        item = self._ss_signed_item(pub, node_id, redeemed=redeemed)
        if item is None:
            return
        floors = self.db.get_dict('imported_channel_floor')
        floor = _plain(floors.get(cid_hex)) or {}
        if not isinstance(floor, dict):
            floor = {}
        signed = self._ss_signed_merged(floor.get('signed'), item)
        if signed != floor.get('signed'):
            floors[cid_hex] = {**floor, 'signed': signed}

    def saved_state_signed(self, txid: str) -> Optional[dict]:
        """BR-306 (plan v1 D5): {cid, reason, node} of a txid this wallet signed from a copy, kept in the floor, or None —
        a snapshot of the floor under db.lock (nothing else is taken under it); malformed items are skipped"""
        with self.db.lock:
            floors = _plain(self.db.get_dict('imported_channel_floor'))
        for cid_hex, floor in (floors or {}).items():
            if not isinstance(floor, dict) or not isinstance(floor.get('signed'), list):
                continue
            for x in floor['signed']:
                if isinstance(x, dict) and x.get('txid') == txid:
                    return {'cid': cid_hex, 'reason': x.get('reason'), 'node': x.get('node')}
        return None

    def saved_state_justice_record(self, channel_id: bytes) -> Optional[ChannelStateRecord]:
        """BR-297 (plan v1 D1 step 2): the channel's state record with the most revocation secrets (the smallest
        revocation_index), of any kind, the verdict ignored — a snapshot of the entry under db.lock (nothing else is
        taken under it), parsed outside. None: no entry, no usable record. Records and secrets are never logged"""
        with self.db.lock:
            stored = _plain(self._ss_states().get(channel_id.hex()))
        if not isinstance(stored, dict):
            return None
        best = None
        for e in stored.get('records') or []:
            try:
                rec = ChannelStateRecord.from_bytes(bytes.fromhex(e['r']))
            except Exception:
                continue
            if rec.channel_id != channel_id:
                continue
            if best is None or rec.revocation_index < best.revocation_index:
                best = rec
        return best

    def _ss_floor_and_pop_locked(self, cid_hex: str, node_id: Optional[bytes] = None, *, redeemed: bool = False) -> None:
        """(under db.lock, E4′) the entry's records (with their provenance) and nostate join the never-removed floor; the
        entry goes. BR-306 (plan v1 D5, W1): the txid of its published commitment joins the floor's signed list; every
        other key of the floor (the list of earlier removals included) is carried over"""
        states = self._ss_states()
        if cid_hex not in states:
            return
        entry = _plain(states[cid_hex])
        floors = self.db.get_dict('imported_channel_floor')
        floor = _plain(floors.get(cid_hex)) or {}
        pool = [(bytes.fromhex(e['r']), e.get('seen') or {})
                for e in list(floor.get('records') or []) + list(entry.get('records') or [])]
        ns = dict(floor.get('nostate') or {})
        for node, seq in (entry.get('nostate') or {}).items():
            ns[str(node)] = max(int(seq), int(ns.get(str(node), 0)))
        signed = self._ss_signed_merged(floor.get('signed'),
                                        self._ss_signed_item(entry.get('published'), node_id, redeemed=redeemed))
        new_floor = {**floor, 'records': saved_state_top(pool), 'nostate': dict(sorted(ns.items())), 'signed': signed}
        if new_floor != floor and (new_floor['records'] or new_floor['nostate'] or new_floor['signed']):
            floors[cid_hex] = new_floor
        states.pop(cid_hex, None)

    def _ss_is_imported(self, channel_id: bytes) -> bool:
        cb = self.channel_backups.get(channel_id)
        return cb is not None and cb.is_imported and channel_id not in self._channels

    def _ss_proven(self, cid_hex: str) -> bool:
        return cid_hex in self.db.get_dict('imported_channel_proofs')

    def _ss_node_channels(self, node_id: bytes) -> List[bytes]:
        """the imported backups of one node — read BEFORE any db.lock (channel_backups takes lnworker.lock, R8)"""
        return sorted(cid for cid, cb in self.channel_backups.items()
                      if cb.is_imported and bytes(cb.node_id) == bytes(node_id) and cid not in self._channels)

    @staticmethod
    def _ss_static_ids(pkg) -> FrozenSet[bytes]:
        out = set()
        for blob in pkg.records:
            try:
                out.add(ImportedChannelBackupStorage.from_bytes(blob).channel_id())
            except Exception:
                pass
        return frozenset(out)

    def _ss_import_evidence(self, parsed) -> Dict[bytes, Tuple[list, dict]]:
        """(plan v4 D1 rules 1, 6; D14) per channel: the candidates [(record, provenance)] of every package of an import,
        and its gap evidence {node: seq}. «Share» packages give neither; a package that cannot be ordered gives no
        order and no gap (S2)."""
        pkgs, ids = [], {}
        for _index, _blob, cb_storage, pkg in parsed:
            if all(p is not pkg for p in pkgs):
                pkgs.append(pkg)
            if cb_storage is not None:
                ids.setdefault(id(pkg), set()).add(cb_storage.channel_id())
        out = {}  # type: Dict[bytes, Tuple[list, dict]]
        for pkg in pkgs:
            if pkg.states_omitted:
                continue
            seen = _cb_provenance(pkg)
            for raw in pkg.states:
                try:
                    rec = ChannelStateRecord.from_bytes(raw)
                except ChannelStateRecordUnknown:
                    continue
                out.setdefault(rec.channel_id, ([], {}))[0].append((bytes(raw), dict(seen)))
            for raw in _ss_carried_records(pkg):  # BR-299 (plan v2 D7): carried — never ordered by this package's number
                rec = ChannelStateRecord.from_bytes(raw)
                out.setdefault(rec.channel_id, ([], {}))[0].append((bytes(raw), {}))
            if seen and (not pkg.states_field or pkg.states_unknown):
                (node, seq), = seen.items()
                for cid in ids.get(id(pkg), ()):
                    ns = out.setdefault(cid, ([], {}))[1]
                    ns[node] = max(seq, ns.get(node, 0))
        return out

    # -- contact, reach (plan v4 D6, D12) --

    def _ss_stamp_request(self, channel_id: bytes) -> None:
        now = int(time.time())

        def fn(e):
            e['requested_ts'] = e['requested_ts'] or now
            e['last_try_ts'] = now
        self._ss_update(channel_id.hex(), fn)

    def _ss_note_failure(self, channel_id: bytes) -> None:
        self._ss_update(channel_id.hex(), lambda e: e.__setitem__('last_fail_ts', int(time.time())))

    def _ss_request_delivered(self, channel_id: bytes) -> None:
        self._ss_pending_tries.pop(channel_id, None)
        entry = self._ss_entry(channel_id.hex())
        if entry['request_pending']:
            self._ss_update(channel_id.hex(), lambda e: e.__setitem__('request_pending', False))

    def _on_ln_node_reached(self, node_id: bytes) -> None:
        self._ss_note_reach(bytes(node_id))

    def _ss_note_reach(self, node_id: bytes) -> None:
        """a reach of the node (init on any peer, or a finished handshake of a backup attempt): the in-process counter
        moves; every imported channel of the node gets last_ok_ts and loses its choice; a channel whose choice this
        cleared gets request_pending, and a tick follows for it (R2, S5)"""
        if getattr(self, '_ss_reach', None) is None:
            return
        count, _t = self._ss_reach.get(node_id, (0, 0.0))
        self._ss_reach[node_id] = (count + 1, time.monotonic())
        self._ss_reach_wall[node_id] = time.time()
        cids = self._ss_node_channels(node_id)  # before db.lock (R8)
        if not cids:
            return
        now = int(time.time())
        cleared = []
        with self.db.lock:
            if self._ss_stopping:
                return
            states = self._ss_states()
            for cid in cids:
                h = cid.hex()
                if h not in states:
                    continue
                e = self._ss_entry(h)
                e['last_ok_ts'] = now
                if e['choice']:
                    e['choice'] = None
                    e['request_pending'] = True
                    cleared.append(cid)
                states[h] = e
            self.wallet.save_db()
        if cleared:
            self.logger.info(f'saved state: the node {node_id.hex()[:16]} answered; its waiting choices are cleared')
            # BR-302 (plan v2 D1): every channel whose choice this reach cleared is announced — its deadline line goes
            for cid in cleared:
                cb = self.channel_backups.get(cid)
                if cb is not None:
                    util.trigger_callback('channel', self.wallet, cb)
            self._ss_spawn(self.restore_tick(reason='reach', bypass=True))

    def _ss_reach_count(self, node_id: bytes) -> int:
        return self._ss_reach.get(node_id, (0, 0.0))[0]

    def _ss_reached_recently(self, node_id: bytes) -> bool:
        """R7, S4: a reach within SAVED_STATE_REACH_WINDOW — in-process monotonic time, or the stored last_ok_ts (a
        stored value later than now is clamped to now and written back)"""
        _count, t = self._ss_reach.get(node_id, (0, 0.0))
        if t and time.monotonic() - t < self.SAVED_STATE_REACH_WINDOW:
            return True
        now = int(time.time())
        recent = False
        for cid in self._ss_node_channels(node_id):
            ok = self._ss_entry(cid.hex())['last_ok_ts']
            if ok is None:
                continue
            if ok > now:
                self._ss_update(cid.hex(), lambda e: e.__setitem__('last_ok_ts', now))
                ok = now
            if now - ok < self.SAVED_STATE_REACH_WINDOW:
                recent = True
        return recent

    def node_reached_since(self, node_id: bytes, ts: float) -> bool:
        """(plan v4 D3, S7) the node answered — init, or a finished handshake — at or after the WALL-clock time `ts`"""
        node_id = bytes(node_id)
        if self._ss_reach_wall.get(node_id, 0) >= ts:
            return True
        return any((self._ss_entry(cid.hex())['last_ok_ts'] or 0) >= ts for cid in self._ss_node_channels(node_id))

    def _ss_live_peer_reached(self, node_id: bytes) -> bool:
        peer = self.lnpeermgr.get_peer_by_pubkey(node_id)
        return peer is not None and peer.is_initialized()

    def _ss_attempt_bound(self) -> float:
        return LN_P2P_NETWORK_TIMEOUT + self.SAVED_STATE_REESTABLISH_WAIT + 5

    def our_network_refusal(self) -> Optional[str]:
        """(plan v4 D6, probe §C.1) None when the failure of an attempt would be the node's silence and not ours: the
        server connected, the chain tip fresh, the history up to date, the peers not paused (the app is in front)"""
        network = self.network
        try:
            if network is None or not network.is_connected():
                return 'our_network'
            if network.blockchain().is_tip_stale():
                return 'our_network'
            if not self.wallet.is_up_to_date():
                return 'our_network'
            if self.lnpeermgr.paused:
                return 'our_network'
        except Exception:
            return 'our_network'
        return None

    async def _ss_map_ready(self) -> Optional[str]:
        """F4: in gossip mode the attempt's second pass reads the map's addresses — empty before the map is loaded"""
        if self.network is None or self.uses_trampoline():
            return None
        channel_db = self.network.channel_db
        if channel_db is None or channel_db.data_loaded.is_set():
            return None
        try:
            await util.wait_for2(channel_db.data_loaded.wait(), self.SAVED_STATE_MAP_WAIT)
        except asyncio.TimeoutError:
            return 'map_not_loaded'
        return None

    # -- the proof (plan v4 D11) --

    def note_backup_reestablish(self, node_id: bytes, channel_id: bytes, next_revocation_number: int,
                                secret: bytes) -> None:
        """called by a backup-mode peer for the node's channel_reestablish (lnpeer): only recorded, nothing done"""
        key = (bytes(node_id), bytes(channel_id))
        self._ss_reest[key] = (int(next_revocation_number), bytes(secret))
        for event in list(self._ss_reest_events.get(key) or ()):  # every request of the channel waiting for it
            event.set()

    def _ss_check_proof(self, node_id: bytes, channel_id: bytes) -> None:
        """the node's answer proves our copy revoked: its next_revocation_number − 1 ≥ the largest ctn we hold, and the
        secret it sends is ours for that number (only the holder of the channel seed knows it). It never approves."""
        got = self._ss_reest.pop((bytes(node_id), bytes(channel_id)), None)
        if got is None:
            return
        nrn, secret = got
        if nrn < 1:
            return
        h = channel_id.hex()
        verdict = saved_state_verdict(self._ss_entry(h)['records'], {})
        cb = self.channel_backups.get(channel_id)
        if verdict.ctn is None or cb is None or not cb.is_imported or nrn - 1 < verdict.ctn:
            return
        try:
            ours = cb.keys.per_commitment_secret(nrn - 1)
        except Exception:
            return
        if bytes(secret) != ours:
            return
        written = False
        with self.db.lock:
            proofs = self.db.get_dict('imported_channel_proofs')
            if h not in proofs:
                proofs[h] = {'ts': int(time.time()), 'nrn': int(nrn), 'ctn': int(verdict.ctn)}
                self.wallet.save_db()
                written = True
        if written:  # track carry-harden (plan v1 D3, BR-338 F13): the carry changed — the channel backup writer's round
            util.trigger_callback('saved_state_carry', self.wallet)
        self.logger.info(f'saved state: the node proved the saved state of {h[:16]} revoked (next number {nrn})')

    # -- the re-read (plan v4 D8) --

    def set_saved_state_reread(self, provider: Optional[Callable[[], Sequence[SavedStateReading]]]) -> None:
        """the provider reads every restore source and every file place of this wallet (blocking; called on a thread of
        its own) and returns SavedStateReading per file"""
        self._ss_provider = provider

    def saved_state_sources(self) -> Dict[str, dict]:
        return _plain(self.db.get_dict('imported_channel_sources'))

    def note_saved_state_source(self, uri: str, name: str = '', *, account: str = '') -> None:
        """Б4: a file the person picked, readable later (its read permission persisted), kept as a restore source. BR-368 (track
        drive-account, plan v2 D3): `account` — the Google account a file of the cloud was found in (kept when not given; stored only
        when not empty)"""
        with self.db.lock:
            sources = self.db.get_dict('imported_channel_sources')
            entry = _plain(sources.get(uri)) or {'name': name, 'added_ts': int(time.time()), 'read_ts': None,
                                                 'ok': None, 'ids': []}
            entry['name'] = name or entry.get('name') or ''
            if account:
                entry['account'] = account
            sources[uri] = entry
            self.wallet.save_db()

    def note_saved_state_account(self, uri: str, account: str) -> bool:
        """BR-368 (plan v2 D4′ + check M6, B3): the account learned for a source of 1.0.1 — written only into an EXISTING entry that has
        no account yet: a source removed meanwhile is never made again, and an account once stored is never replaced (the provider
        learns only after a good answer, so the first one is right; a later «fix» must not open overwriting). True when written"""
        if not account:
            return False
        with self.db.lock:
            sources = self.db.get_dict('imported_channel_sources')
            if uri not in sources:
                return False
            entry = _plain(sources[uri])
            if entry.get('account'):
                return False
            entry['account'] = account
            sources[uri] = entry
            self.wallet.save_db()
            return True

    def forget_saved_state_source(self, uri: str) -> None:
        with self.db.lock:
            sources = self.db.get_dict('imported_channel_sources')
            if uri in sources:
                sources.pop(uri)
                self.wallet.save_db()

    async def _ss_run_provider(self, wait: Optional[float] = None):
        """the provider's readings, or 'unread' (it raised, or ran out of time), or None (no provider)"""
        provider = self._ss_provider
        if provider is None:
            return None
        loop = asyncio.get_running_loop()
        fut = loop.create_future()

        def deliver(result):
            if not fut.done():
                fut.set_result(result)

        def task():
            try:
                result = list(provider())
            except Exception as e:
                self.logger.info(f'saved state: the re-read failed: {type(e).__name__}')
                result = 'unread'
            loop.call_soon_threadsafe(deliver, result)
        threading.Thread(target=task, name='saved-state-reread', daemon=True).start()
        try:
            return await util.wait_for2(fut, self.SAVED_STATE_REREAD_WAIT if wait is None else wait)
        except asyncio.TimeoutError:
            return 'unread'

    async def _ss_reread(self, channel_id: bytes, *, wait: Optional[float] = None) -> Optional[str]:
        """read every source again, merge what they hold into the channel's entry (one db.lock section); a refusal code
        or None. `wait`: the provider's time (SAVED_STATE_REREAD_WAIT unless given)"""
        readings = await self._ss_run_provider(wait)
        if readings is None:
            return 'no_source'
        if readings == 'unread':
            return 'unread'
        cands, carried, unread = [], False, False
        # fix round 1 (review A F2; places too by the coordinator's answer to Q2): {node: seq} of the packages — of a
        # restore source or of a place of this wallet (a newer build of A may write a shared file) — that carry C's static
        # record and no field 4 this version can read (absent, or states_unknown): a newer package may hold a newer state.
        # Not stored (plan v4 D8 keeps the re-read out of `nostate`); it refuses this run as rule 6 would (`gap`)
        gap_seen = {}
        source_updates = {}
        now = int(time.time())
        for reading in readings:
            source = reading.source
            good = bool(reading.ok) and source is not None and source.kind in ('records', 'legacy')
            if good and source.newer:  # fix round 1 (review A F2): a token of this wallet that this version cannot read
                good = False
            ids = set()
            if good:
                for pkg in source.packages:
                    pids = self._ss_static_ids(pkg)
                    ids |= pids
                    if not pkg.states_omitted:
                        seen = _cb_provenance(pkg)
                        for raw in pkg.states:
                            try:
                                rec = ChannelStateRecord.from_bytes(raw)
                            except ChannelStateRecordUnknown:
                                continue
                            if rec.channel_id == channel_id:
                                cands.append((bytes(raw), dict(seen)))
                        for raw in _ss_carried_records(pkg):  # BR-299 (plan v2 D7): an empty provenance
                            if ChannelStateRecord.from_bytes(raw).channel_id == channel_id:
                                cands.append((bytes(raw), {}))
                        if seen and channel_id in pids and (not pkg.states_field or pkg.states_unknown):
                            (node, seq), = seen.items()
                            gap_seen[node] = max(seq, gap_seen.get(node, 0))
            else:
                unread = True
            if not reading.is_place:
                if good and channel_id in ids:
                    carried = True
                source_updates[reading.key] = (good, sorted(x.hex() for x in ids))
        h = channel_id.hex()
        gap = False
        with self.db.lock:
            if self._ss_stopping:
                return 'stopping'
            sources = self.db.get_dict('imported_channel_sources')
            for key, (good, ids) in source_updates.items():
                if key in sources:
                    entry = _plain(sources[key])
                    entry.update({'read_ts': now, 'ok': good})
                    if good:
                        entry['ids'] = ids
                    sources[key] = entry
            merged = self._ss_merge_locked(h, cands, {})  # the stored entry gets no gap evidence from a re-read (D8)
            self.wallet.save_db()
            if gap_seen:
                entry = self._ss_entry(h)
                ns = dict(entry['nostate'])
                for node, seq in gap_seen.items():
                    ns[node] = max(int(seq), int(ns.get(node, 0)))
                gap = (saved_state_verdict(entry['records'], entry['nostate']).verdict == STATE_CLEAN
                       and saved_state_verdict(entry['records'], ns).verdict == 'gap')
        if merged:  # track carry-harden (plan v1 D3, BR-338 F13): after the save, outside db.lock
            util.trigger_callback('saved_state_carry', self.wallet)
        if unread:
            return 'unread'
        if not carried:
            return 'no_source'  # О15, per channel (F10)
        if gap:
            return 'gap'
        return None

    # -- the commitment from the record (plan v4 D4) --

    def _ss_funding(self, cb: ChannelBackup) -> Optional[Tuple[int, Optional[str], int]]:
        """(value sat, address, confirmations) of the funding output, or None when the funding tx is not in this wallet"""
        adb = self.wallet.adb
        txid = cb.funding_outpoint.txid
        tx = adb.db.get_transaction(txid)
        if tx is None:
            return None
        outputs = tx.outputs()
        index = cb.funding_outpoint.output_index
        if index >= len(outputs):
            return None
        return outputs[index].value, outputs[index].address, adb.get_tx_height(txid).conf

    def _ss_chain_refusal(self, cb: ChannelBackup, ours: Optional[str] = None) -> Optional[str]:
        """О10 (F10): the funding tx is known and mined; nothing but our own published tx spends it"""
        funding = self._ss_funding(cb)
        if funding is None or funding[2] <= 0:
            return 'sync'
        spender = self.wallet.adb.get_spender(cb.funding_outpoint.to_str())
        if spender and spender != ours:
            return 'closed'
        if cb.unconfirmed_closing_txid and cb.unconfirmed_closing_txid != ours:
            return 'closed'
        if cb.get_state() >= ChannelState.CLOSED and ours is None:
            return 'closed'
        return None

    def _ss_is_closed(self, cb: ChannelBackup) -> bool:
        """Platurum (BR-773): the channel is closed or being closed on the chain. Asked before the verdict of a saved state that
        is not clean becomes the reason: the wallet's own place holds a closed channel as `final`, and that reason would show
        «Close channel» for a channel that is closed already"""
        return cb.get_state() >= ChannelState.CLOSED or self._ss_chain_refusal(cb) == 'closed'

    def _ss_build(self, cb: ChannelBackup, rec: ChannelStateRecord) -> Tuple[PartialTransaction, int]:
        """the unsigned commitment of a clean record, and our to_local in sat — every integrity check (О9) first; raises
        _SavedStateRefused('broken' | 'sync')"""
        def broken(why):
            self.logger.info(f'saved state: the record of {cb.channel_id.hex()[:16]} is not usable: {why}')
            return _SavedStateRefused('broken')
        storage = cb.cb
        if not isinstance(storage, ImportedChannelBackupStorage) or rec.kind != STATE_CLEAN:
            raise broken('not a clean record of an imported backup')
        if rec.channel_id != cb.channel_id:
            raise broken('another channel')
        funding = self._ss_funding(cb)
        if funding is None:
            raise _SavedStateRefused('sync')
        value, address, _conf = funding
        try:
            our_pub = cb.keys.multisig_key.pubkey
            unsigned = Transaction(rec.commitment.hex())
            unsigned.deserialize()
            inputs = unsigned.inputs()
        except Exception:
            raise broken('the commitment does not parse')
        op = cb.funding_outpoint
        if len(inputs) != 1 or inputs[0].prevout.txid.hex() != op.txid or inputs[0].prevout.out_idx != op.output_index:
            raise broken('the input is not the funding outpoint')
        multisig_address = redeem_script_to_address('p2wsh', funding_output_script_from_keys(our_pub, rec.remote_multisig))
        if multisig_address != storage.funding_address or multisig_address != address:
            raise broken('the 2-of-2 address is not the funding address')
        txin = make_funding_input(our_pub, rec.remote_multisig, op.output_index, op.txid, value)
        txin.nsequence = inputs[0].nsequence
        tx = PartialTransaction.from_io([txin], [PartialTxOutput.from_txout(o) for o in unsigned.outputs()],
                                        locktime=unsigned.locktime, version=unsigned.version, BIP69_sort=False)
        if tx.txid() != unsigned.txid():
            raise broken('the rebuilt commitment differs')
        try:
            if extract_ctn_from_tx_and_chan(tx, cb) != rec.ctn:
                raise broken('the ctn inside the commitment differs')
        except _SavedStateRefused:
            raise
        except Exception:
            raise broken('no ctn')
        try:
            sig_ok = ecc.ECPubkey(rec.remote_multisig).ecdsa_verify(rec.remote_sig, sha256d(tx.serialize_preimage(0)))
        except Exception:
            sig_ok = False
        if not sig_ok:
            raise broken('the signature does not fit')
        if len(tx.outputs()) > 4:
            raise broken('more outputs than a calm commitment has')
        try:
            sweeps = cb.create_sweeptxs_for_our_ctx(tx)
        except Exception:
            sweeps = {}
        to_local = [prevout for prevout, info in sweeps.items() if getattr(info, 'name', None) == 'our_ctx_to_local']
        if not to_local:
            raise broken('no to_local of ours to sweep')
        to_local_sat = tx.outputs()[int(to_local[0].split(':')[1])].value
        return tx, int(to_local_sat)

    def _ss_sign(self, cb: ChannelBackup, rec: ChannelStateRecord, tx: PartialTransaction) -> Transaction:
        keypair = cb.keys.multisig_key
        tx.sign({keypair.pubkey: keypair.privkey})
        remote_sig = ecc.ecdsa_der_sig_from_ecdsa_sig64(rec.remote_sig) + Sighash.to_sigbytes(Sighash.ALL)
        tx.add_signature_to_txin(txin_idx=0, signing_pubkey=rec.remote_multisig, sig=remote_sig)
        if not tx.is_complete():
            raise _SavedStateRefused('broken')
        return tx

    # -- the API for the window (BR-296) --

    def check_close_from_saved_state(self, channel_id: bytes) -> SavedStateCheck:
        """the local guards only (no network, no re-read): what the window shows"""
        cb = self.channel_backups.get(channel_id)
        if cb is None or not self._ss_is_imported(channel_id):
            return SavedStateCheck('not_backup')
        h = channel_id.hex()
        entry = self._ss_entry(h)
        verdict = saved_state_verdict(entry['records'], entry['nostate'])
        rec = verdict.record

        def out(refusal, to_local=None, feerate=None):
            return SavedStateCheck(refusal, verdict.verdict, rec.ctn if rec else verdict.ctn, rec.saved_at if rec else None,
                                   rec.commitment_digest().hex() if rec is not None and rec.kind == STATE_CLEAN else None,
                                   to_local, int(cb.cb.remote_delay), entry['choice'], entry['published'], entry['auto'],
                                   feerate)
        if self._ss_proven(h):
            return out('proven')
        if entry['published'] and entry['published'].get('state') in self._SS_LIVE:
            return out('published')
        if verdict.verdict != STATE_CLEAN:
            return out('closed' if self._ss_is_closed(cb) else verdict.verdict)
        refusal = self._ss_chain_refusal(cb)
        if refusal:
            return out(refusal)
        try:
            tx, to_local = self._ss_build(cb, rec)
        except _SavedStateRefused as e:
            return out(e.refusal)
        feerate = None
        funding = self._ss_funding(cb)
        try:
            fee = int(funding[0]) - sum(int(o.value) for o in tx.outputs())
            vsize = tx.estimated_size()
            feerate = fee * 1000 // vsize if fee >= 0 and vsize > 0 else None
        except Exception:
            feerate = None
        return out(None, to_local, feerate)

    def set_saved_state_choice(self, channel_id: bytes, kind: str, *, now: Optional[float] = None,
                               since: Optional[float] = None) -> Optional[str]:
        """«wait 1 day» / «wait 7 days»: the wallet closes by itself at the deadline, after every guard. A deadline is
        only ever moved later. Returns a refusal code, or None.
        `since` (BR-302 fix1, review A A2): the wall time of the failed request the choice answers — a reach of the node
        recorded at or after it (`last_ok_ts`, written by `_ss_note_reach` under the same db.lock) refuses `reachable`
        inside the write, so a reach is either before the write (refused) or after it (it clears the choice)."""
        if kind not in self.SAVED_STATE_DELAYS:
            raise ValueError(kind)
        now = time.time() if now is None else now
        check = self.check_close_from_saved_state(channel_id)
        # fix round 1 (review B minor): no choice while any local guard refuses — the verdict, a proof, a publish, and
        # the chain or the record too (`closed`, `sync`, `broken`)
        if check.refusal is not None or check.verdict != STATE_CLEAN:
            return check.refusal or check.verdict
        deadline = int(now) + int(self.SAVED_STATE_DELAYS[kind])
        result = {}

        def fn(e):
            if since is not None and e['last_ok_ts'] is not None and int(e['last_ok_ts']) >= int(since):
                result['refusal'] = 'reachable'
                return
            old = e['choice']
            if old and int(old['deadline_ts']) > deadline:
                result['refusal'] = 'earlier'
                return
            e['choice'] = {'kind': kind, 'ts': int(now), 'deadline_ts': deadline, 'winner_digest': check.digest,
                           'winner_ctn': check.ctn, 'winner_saved_at': check.saved_at}
            e['request_pending'] = False
        self._ss_update(channel_id.hex(), fn)
        if result.get('refusal') is None:
            # BR-302 (plan v2 D1): a written choice is announced — the deadline line of every surface of the channel
            self._ss_announce(channel_id)
        return result.get('refusal')

    @staticmethod
    def _ss_choice_takes(rec: ChannelStateRecord, digest: str, choice: Mapping) -> bool:
        """D5: the deadline publishes the winner the person chose on, or a clean one with a bigger ctn that existed
        before the choice (saved_at ≤ choice.ts). Fix round 1 (review A N2): a stored winner_ctn of 0 stays 0"""
        if choice.get('winner_digest') == digest:
            return True
        winner_ctn = choice.get('winner_ctn')
        return rec.ctn > (-1 if winner_ctn is None else int(winner_ctn)) and rec.saved_at <= int(choice['ts'])

    def cancel_saved_state_choice(self, channel_id: bytes) -> None:
        """«do not close by itself»: back to the request only"""
        if self._ss_entry(channel_id.hex())['choice']:
            self._ss_update(channel_id.hex(), lambda e: e.__setitem__('choice', None))
            self._ss_announce(channel_id)  # BR-302 (plan v2 D1)

    def _ss_announce(self, channel_id: bytes) -> None:
        cb = self.channel_backups.get(channel_id)
        if cb is not None:
            util.trigger_callback('channel', self.wallet, cb)

    # -- the one function (plan v4 §2) --

    async def close_channel_from_saved_state(self, channel_id: bytes, *, trigger: str = 'person',
                                             now: Optional[float] = None) -> SavedStateOutcome:
        """sign and broadcast the commitment of the channel's newest clean saved state — only when the node does not
        answer, our own network works, every place and source read again just now holds nothing newer, and the chain
        holds no close. `trigger`: 'person' («Close now»), 'deadline' (a choice of the person), 'retry' (a broadcast that
        was not seen). Never raises for a refusal: SavedStateOutcome.refusal says why.
        `now` (fix round 1, review A N3) is a TEST SEAM for the deadline's wall clock (cells, the stand's driver): the
        window (BR-296) and the driver of this file never pass it — `restore_tick` passes only the `now` it was given."""
        if trigger not in ('person', 'deadline', 'retry'):
            raise ValueError(trigger)
        if self._ss_stopping:  # fix round 1 (review A F3 = B F-B3): the wallet is closing — no new run
            return SavedStateOutcome(refusal='stopping')
        cb = self.channel_backups.get(channel_id)
        if cb is None or not self._ss_is_imported(channel_id):
            return SavedStateOutcome(refusal='not_backup')
        node_id = bytes(cb.node_id)
        lock = self._ss_node_locks.get(node_id)
        if lock is None:
            lock = self._ss_node_locks[node_id] = asyncio.Lock()
        if lock.locked():
            return SavedStateOutcome(refusal='in_progress')
        run = {'attempted': False, 'delivered': False}
        async with lock:
            try:
                outcome = await self._ss_close(cb, trigger, time.time() if now is None else now, run)
            except _SavedStateRefused as e:
                outcome = SavedStateOutcome(refusal=e.refusal)
            outcome = dataclasses.replace(outcome, attempted=run['attempted'], delivered=run['delivered'])
        if trigger != 'person':
            note = {'ts': int(time.time()), 'trigger': trigger, 'refusal': outcome.refusal, 'state': outcome.state}
            self._ss_update(channel_id.hex(), lambda e: e.__setitem__('auto', note))
            util.trigger_callback('saved_state', self.wallet, channel_id, outcome)
        self.logger.info(f'saved state: {trigger} for {channel_id.hex()[:16]}: '
                         f'{outcome.state or "-"} {outcome.refusal or ""} {outcome.txid or ""}')
        return outcome

    async def _ss_close(self, cb: ChannelBackup, trigger: str, now: float, run: dict) -> SavedStateOutcome:
        cid, h, node_id = cb.channel_id, cb.channel_id.hex(), bytes(cb.node_id)
        refuse = _SavedStateRefused
        # 1
        entry = self._ss_entry(h)
        pub = entry['published']
        live_pub = pub is not None and pub.get('state') in self._SS_LIVE
        if self._ss_proven(h):
            # BR-296 K1 (re-review A-2, plan v2 D1′): a proof met while our commitment is published and UNSEEN (dropped
            # from the mempool: LOCAL, or never accepted) withdraws it — the revoked commitment leaves the history, the
            # retries stop, M7 lifts. A commitment the network has seen stays (our to_local is still due: BR-297).
            # fix1 F-A3: «seen» is OUR txid as the funding's spender — the node's own close spending it withdraws ours
            if live_pub and self.wallet.adb.get_spender(cb.funding_outpoint.to_str()) != pub['txid']:
                self._ss_withdraw(cb, 'proven')
            raise refuse('proven')
        if trigger == 'retry':
            if not live_pub:
                raise refuse('no_choice')
            # fix round 2 (review A G2): a broadcast the mempool dropped stays in the history as a LOCAL tx with
            # «Broadcast»; every retry takes it out first (it goes back in right before its own broadcast, step 11), so
            # between tries no local commitment is left, whatever this retry refuses (F15)
            self._ss_remove_local(pub['txid'])
        elif live_pub:
            raise refuse('published')
        choice = entry['choice']
        if trigger == 'deadline':
            if not choice:
                raise refuse('no_choice')
            if now < choice['ts'] or now < choice['deadline_ts']:
                raise refuse('not_due')  # a clock earlier than the choice is not «passed» (probe §C.6)
        # 2
        for r in (self.our_network_refusal(), await self._ss_map_ready()):
            if r:
                raise refuse(r)
        if trigger == 'deadline' and self._ss_proxy_on():
            # BR-302 (plan v2 D2′ + check-v2 E4, F5 of BR-296): behind a proxy a working node can look silent — the wallet
            # does not publish by itself; it still asks the node the ordinary way (owner's point 4), nothing else is done
            await self._ss_deadline_behind_proxy(cb, run)
        # 3 the re-read, the merge, the verdict
        r = await self._ss_reread(cid)
        if r:
            raise refuse(r)
        entry = self._ss_entry(h)
        verdict = saved_state_verdict(entry['records'], entry['nostate'])
        if verdict.verdict != STATE_CLEAN:
            if live_pub and verdict.verdict in self._SS_REVOKED_VERDICT:
                self._ss_withdraw(cb, verdict.verdict)  # fix round 2 (review A G2): positive evidence of a newer state
            raise refuse('closed' if not live_pub and self._ss_is_closed(cb) else verdict.verdict)
        rec = verdict.record
        digest = rec.commitment_digest().hex()
        if trigger == 'deadline' and choice['winner_digest'] != digest:
            if not self._ss_choice_takes(rec, digest, choice):
                raise refuse('newer')  # О13: something wrote after the person chose — the choice stays due
            self.logger.info(f'saved state: {h[:16]}: a newer clean state from before the choice is taken')
        # 4 the chain (a)
        r = self._ss_chain_refusal(cb, pub['txid'] if live_pub else None)
        if r:
            if live_pub and r == 'closed':
                self._ss_withdraw(cb, 'closed')
            raise refuse(r)
        # 5 the commitment, nothing signed
        tx, _to_local = self._ss_build(cb, rec)
        if live_pub and tx.txid() != pub['txid']:
            self._ss_withdraw(cb, 'newer')
            raise refuse('newer')
        # 6 the fresh attempt
        if self._ss_live_peer_reached(node_id) or self._ss_reached_recently(node_id):
            if live_pub:
                self._ss_withdraw(cb, 'reachable')
            raise refuse('reachable')
        if live_pub and self.node_reached_since(node_id, pub['ts']):
            # fix round 1 (review A F4 = Б1): the node answered at any time since our commitment was signed — by any
            # path, before a restart too — so the retries stop for good, however long ago that was
            self._ss_withdraw(cb, 'reachable')
            raise refuse('reachable')
        count0 = self._ss_reach_count(node_id)
        attempt_error = False
        run['attempted'] = True  # fix round 2 (review A G1): from here on the run has contacted (or tried) the node
        try:
            await self.request_force_close(cid)
            reached = True
            run['delivered'] = True  # BR-296 (plan v2 D5′): the request itself reached the node
        except ChannelBackupPeerUnreachable:
            reached = False
        except Exception as e:
            self.logger.info(f'saved state: the attempt failed: {type(e).__name__}')
            reached, attempt_error = False, True
        attempt_end = time.monotonic()
        if reached or self._ss_reach_count(node_id) != count0:
            if live_pub:
                self._ss_withdraw(cb, 'reachable')
            raise refuse('reachable')
        if attempt_error:
            raise refuse('attempt_error')
        # 6b fix round 1 (review A N5): the files are read again right after the attempt (a file rewritten while it
        # lasted is seen), bounded by the attempt's freshness — the age check below still holds
        r = await self._ss_reread(cid, wait=self.SAVED_STATE_ATTEMPT_FRESH)
        if r:
            raise refuse(r)
        # 7 after the attempt
        if self._ss_proven(h):
            if live_pub:
                self._ss_withdraw(cb, 'proven')
            raise refuse('proven')
        r = self.our_network_refusal()
        if r:
            raise refuse(r)
        if self._ss_live_peer_reached(node_id):
            if live_pub:
                self._ss_withdraw(cb, 'reachable')
            raise refuse('reachable')
        r = self._ss_chain_refusal(cb, pub['txid'] if live_pub else None)
        if r:
            if live_pub and r == 'closed':
                self._ss_withdraw(cb, 'closed')
            raise refuse(r)
        entry = self._ss_entry(h)
        again = saved_state_verdict(entry['records'], entry['nostate'])
        if again.verdict != STATE_CLEAN or again.record.commitment_digest().hex() != digest:
            r = again.verdict if again.verdict != STATE_CLEAN else 'newer'
            if live_pub and r in self._SS_REVOKED_AFTER:
                self._ss_withdraw(cb, r)  # fix round 2 (review A G2): positive evidence of a newer state
            raise refuse(r)
        if trigger == 'deadline':
            # fix round 1 (review B F-B2): the choice as it is NOW — cancelled, moved later or made again while the run
            # lasted — is the one that must be due, and the winner must still be the one it takes (D5)
            fresh = entry['choice']
            if not fresh:
                raise refuse('no_choice')
            if now < fresh['ts'] or now < fresh['deadline_ts']:
                raise refuse('not_due')
            if not self._ss_choice_takes(again.record, digest, fresh):
                raise refuse('newer')
        if time.monotonic() - attempt_end > self.SAVED_STATE_ATTEMPT_FRESH:
            raise refuse('attempt_old')
        if self._ss_stopping:  # fix round 1 (review A F3 = B F-B3): nothing is signed that could not be recorded
            raise refuse('stopping')
        # 8 sign; 9 published, the choice consumed
        if live_pub:
            signed = Transaction(pub['raw'])
            if signed.txid() != pub['txid']:
                self._ss_withdraw(cb, 'broken')
                raise refuse('broken')
        else:
            signed = self._ss_sign(cb, rec, tx)
            published = {'txid': signed.txid(), 'raw': signed.serialize(), 'ts': int(time.time()), 'trigger': trigger,
                         'state': 'signed', 'reason': None, 'tries': 0, 'last_ts': None}

            def fn(e):
                old = e['published']
                if old and old.get('txid') != published['txid']:
                    # BR-306 (plan v1 P2, W3): a withdrawn commitment replaced by a new signature keeps its txid in the floor
                    self._ss_note_signed_locked(h, old, node_id)
                e['published'] = published
                e['choice'] = None
                e['request_pending'] = False
            self._ss_update(h, fn)
            util.trigger_callback('channel', self.wallet, cb)
            pub = published
        return await self._ss_broadcast(cb, signed, count0, attempt_end)

    def _ss_proxy_on(self) -> bool:
        proxy = getattr(self.network, 'proxy', None) if self.network is not None else None
        return bool(proxy is not None and proxy.enabled)

    async def _ss_deadline_behind_proxy(self, cb: ChannelBackup, run: dict) -> None:
        """BR-302 (plan v2 D2′, E4): a due deadline while a proxy is on — the ordinary request only; always raises:
        `reachable` (the node answers: a reach clears the choice) or `proxy` (the choice stays)"""
        node_id = bytes(cb.node_id)
        if self._ss_live_peer_reached(node_id) or self._ss_reached_recently(node_id):
            raise _SavedStateRefused('reachable')
        count0 = self._ss_reach_count(node_id)
        run['attempted'] = True
        try:
            await self.request_force_close(cb.channel_id)
            run['delivered'] = True
        except Exception as e:
            self.logger.info(f'saved state: the request behind a proxy did not reach the node: {type(e).__name__}')
        if run['delivered'] or self._ss_reach_count(node_id) != count0:
            raise _SavedStateRefused('reachable')
        raise _SavedStateRefused('proxy')

    async def _ss_broadcast(self, cb: ChannelBackup, tx: Transaction, count0: int, attempt_end: float) -> SavedStateOutcome:
        """steps 10-12: the last checks right before broadcasting (F10 (c), F6), add, broadcast"""
        h, node_id, txid = cb.channel_id.hex(), bytes(cb.node_id), tx.txid()
        if self._ss_reach_count(node_id) != count0 or self._ss_live_peer_reached(node_id):
            self._ss_withdraw(cb, 'reachable')
            return SavedStateOutcome(txid=txid, refusal='reachable', state='withdrawn')
        if self._ss_proven(h):
            self._ss_withdraw(cb, 'proven')
            return SavedStateOutcome(txid=txid, refusal='proven', state='withdrawn')
        r = self._ss_chain_refusal(cb, txid)
        if r == 'closed':
            self._ss_withdraw(cb, 'closed')
            return SavedStateOutcome(txid=txid, refusal='closed', state='withdrawn')
        if r:
            return SavedStateOutcome(txid=txid, refusal=r, state='signed')
        if time.monotonic() - attempt_end > self.SAVED_STATE_ATTEMPT_FRESH:
            return SavedStateOutcome(txid=txid, refusal='attempt_old', state='signed')  # F6: the retry takes over
        r = self.our_network_refusal()
        if r:
            return SavedStateOutcome(txid=txid, refusal=r, state='signed')
        if self._ss_stopping:  # fix round 1 (review A F3 = B F-B3): what could not be recorded is not broadcast
            return SavedStateOutcome(txid=txid, refusal='stopping', state='signed')
        # 11
        try:
            added = self.wallet.adb.add_transaction(tx)
        except UnrelatedTransactionException:
            added = None  # not a conflict: broadcast without a local copy (as _force_close_channel)
        except UnverifiedTxSignature as e:
            # upstream-490 D5: the script interpreter (upstream #11115) could not verify, or refused, the spend of the
            # funding output; as for an unrelated tx, no local copy: the network judges the broadcast
            self.logger.info(f'saved state: no local copy of the commitment: {type(e).__name__}')
            added = None
        if added is False and self.wallet.adb.db.get_transaction(txid) is None:
            self._ss_withdraw(cb, 'closed')  # F12: a conflicting tx in the mempool or the chain
            return SavedStateOutcome(txid=txid, refusal='closed', state='withdrawn')
        # 12
        state, reason = 'sent', None
        try:
            await self.network.broadcast_transaction(tx)
        except Exception as e:
            state, reason = 'not_accepted', type(e).__name__
            self._ss_remove_local(txid)  # F15: no local commitment with «Broadcast» between tries

        def fn(e):
            p = dict(e['published'] or {})
            p.update({'state': state, 'reason': reason, 'tries': int(p.get('tries') or 0) + 1, 'last_ts': int(time.time())})
            e['published'] = p
        self._ss_update(h, fn)
        util.trigger_callback('channel', self.wallet, cb)
        return SavedStateOutcome(published=state == 'sent', txid=txid, refusal=None if state == 'sent' else 'not_accepted',
                                 state=state)

    def _ss_remove_local(self, txid: str) -> None:
        adb = self.wallet.adb
        if adb.db.get_transaction(txid) is not None and adb.get_tx_height(txid).height() == TX_HEIGHT_LOCAL:
            adb.remove_transaction(txid)

    def _ss_withdraw(self, cb: ChannelBackup, reason: str) -> None:
        """Б1: the retries stop for good; the local tx goes"""
        entry = self._ss_entry(cb.channel_id.hex())
        pub = entry['published']
        if not pub or pub.get('state') not in self._SS_LIVE:
            return
        self._ss_remove_local(pub['txid'])

        def fn(e):
            p = dict(e['published'] or {})
            # fix round 1 (review A N1): the signed commitment goes — it turns revoked once A moves on
            p.update({'state': 'withdrawn', 'reason': reason, 'last_ts': int(time.time()), 'raw': None})
            e['published'] = p
        self._ss_update(cb.channel_id.hex(), fn)
        util.trigger_callback('channel', self.wallet, cb)

    # -- the deadline driver (plan v4 D7) --

    def _ss_spawn(self, coro) -> None:
        try:
            task = asyncio.ensure_future(coro)
        except RuntimeError:  # no running loop (a cell calling from outside it)
            coro.close()
            return
        self._ss_tasks.add(task)
        task.add_done_callback(self._ss_tasks.discard)

    def saved_state_wake(self) -> Tuple[Optional[int], bool]:
        """BR-302 (plan v2 D3′, F-h): (the earliest deadline_ts of a choice, or None; whether a tick has anything to do) —
        read only, under db.lock (nothing else is taken under it)"""
        with self.db.lock:
            states = _plain(self._ss_states())
        deadlines = [int(e['choice']['deadline_ts']) for e in states.values() if e.get('choice')]
        wants = False
        for e in states.values():
            pub = e.get('published') or {}
            if e.get('choice') or e.get('request_pending') or pub.get('state') in self._SS_LIVE:
                wants = True
        return (min(deadlines) if deadlines else None), wants

    def saved_state_summary(self, channel_id: bytes) -> Optional[dict]:
        """BR-302 (plan v2 D3′, F-g): the light facts of a channel's saved state for a list row — no commitment is built,
        nothing is read again or written. None: no entry. {saved_at, clean, choice, published, auto}"""
        with self.db.lock:
            stored = self._ss_states().get(channel_id.hex())
            if stored is None:
                return None
            entry = self._ss_entry(channel_id.hex())
        verdict = saved_state_verdict(entry['records'], entry['nostate'])
        rec = verdict.record
        return {'saved_at': rec.saved_at if rec is not None else None, 'clean': verdict.verdict == STATE_CLEAN,
                'records': bool(entry['records']), 'choice': entry['choice'], 'published': entry['published'],
                'auto': entry['auto']}

    def _ss_wants_tick(self) -> bool:
        for e in _plain(self._ss_states()).values():
            pub = e.get('published') or {}
            if e.get('choice') or e.get('request_pending') or pub.get('state') in self._SS_LIVE:
                return True
        return False

    async def _ss_load_tick(self) -> None:
        """at wallet load: once our own network works, one tick (bypassing the gap); nothing to do → nothing at all.
        It runs in the LN taskgroup: anything it raises is logged here and never ends the group (fix round 1, review B)"""
        try:
            if not self._ss_wants_tick():
                return
            while self.our_network_refusal() is not None:
                await asyncio.sleep(self.SAVED_STATE_LOAD_POLL)
            # edit E6 (coord44): the GUI installs the re-read provider after load_wallet returns — wait for it, bounded;
            # then tick anyway (no provider → `no_source`, nothing published)
            waited = 0.0
            while self._ss_provider is None and waited < self.SAVED_STATE_PROVIDER_WAIT:
                await asyncio.sleep(0.5)
                waited += 0.5
            await self.restore_tick(reason='load')
        except Exception:
            self.logger.exception('saved state: the load tick')

    async def restore_resume(self) -> None:
        """the app came back to the screen (the GUI posts this): wait for the peers' resume, then tick (F7, R5). The run
        is one of the wallet's own tasks, so stop() ends it (fix round 1, review A F3)"""
        task = asyncio.current_task()
        if task is not None:
            self._ss_tasks.add(task)
        try:
            if not self._ss_wants_tick() or self._ss_stopping:
                return
            waited = 0.0
            while self.lnpeermgr.paused and waited < self.SAVED_STATE_RESUME_WAIT:
                await asyncio.sleep(0.5)
                waited += 0.5
            await self.restore_tick(reason='resume')
        finally:
            if task is not None:
                self._ss_tasks.discard(task)

    async def restore_tick(self, now: Optional[float] = None, *, reason: str = 'timer', bypass: bool = False) -> None:
        """per imported channel with a choice, an unseen broadcast or a queued request — at most one action, at most once
        per SAVED_STATE_TICK_GAP (not at load; one bypass after a reach that cleared a choice). One tick at a time; a
        call while one runs makes it run once more. A channel with none of the three is never touched."""
        if self._ss_tick_lock is None:
            self._ss_tick_lock = asyncio.Lock()
        if self._ss_tick_lock.locked():
            # fix round 1 (review B minor): a load tick that meets a running tick keeps its bypass of the gap
            self._ss_tick_again = 'load' if reason == 'load' or self._ss_tick_again == 'load' else 'reach'
            return
        async with self._ss_tick_lock:
            await self._ss_tick_once(now, reason=reason, bypass=bypass)
            while self._ss_tick_again:
                again, self._ss_tick_again = self._ss_tick_again, False
                await self._ss_tick_once(None, reason=again, bypass=True)

    async def _ss_tick_once(self, now: Optional[float], *, reason: str, bypass: bool) -> None:
        states = _plain(self._ss_states())
        by_node = {}  # node -> [channel id]
        for h in sorted(states):
            cid = bytes.fromhex(h)
            cb = self.channel_backups.get(cid)
            if cb is None or not self._ss_is_imported(cid):
                continue
            by_node.setdefault(bytes(cb.node_id), []).append(cid)
        for node_id, cids in by_node.items():
            asked = answered = False
            for cid in cids:
                e = self._ss_entry(cid.hex())
                cb = self.channel_backups.get(cid)
                if cb is None:
                    continue
                pub = e['published'] or {}
                unseen = pub.get('state') in self._SS_LIVE and not self.wallet.adb.get_spender(cb.funding_outpoint.to_str())
                if not (e['choice'] or unseen or e['request_pending']):
                    continue
                last = self._ss_last_tick.get(cid)
                pending_only = e['request_pending'] and not e['choice'] and not unseen
                gap_ok = last is None or time.monotonic() - last >= self.SAVED_STATE_TICK_GAP
                if not (reason == 'load' or gap_ok or (bypass and pending_only)):
                    continue
                if pending_only and not gap_ok and self._ss_pending_tries.get(cid, 0) >= self.SAVED_STATE_PENDING_TRIES:
                    continue  # S5: a node that only handshakes is not asked in a loop
                previous_tick = self._ss_last_tick.get(cid)
                self._ss_last_tick[cid] = time.monotonic()
                if asked:
                    await self._ss_sleep(self.SAVED_STATE_SAME_NODE_GAP)
                asked = True
                t = time.time() if now is None else now
                if unseen:
                    last_try = int(pub.get('last_ts') or 0)
                    if reason == 'load' or time.time() - last_try >= self.SAVED_STATE_RETRY_GAP:
                        outcome = await self.close_channel_from_saved_state(cid, trigger='retry', now=t)
                        self._ss_unstamp_if_no_source(cid, outcome, previous_tick)
                elif e['choice'] and t >= e['choice']['deadline_ts'] and t >= e['choice']['ts']:
                    outcome = await self.close_channel_from_saved_state(cid, trigger='deadline', now=t)
                    self._ss_unstamp_if_no_source(cid, outcome, previous_tick)
                else:
                    if pending_only:
                        self._ss_pending_tries[cid] = self._ss_pending_tries.get(cid, 0) + 1
                    ok = await self._ss_request(cid)
                    if not ok and answered:
                        await self._ss_sleep(self.SAVED_STATE_RETRY_AFTER)
                        ok = await self._ss_request(cid)
                    answered = answered or ok

    def _ss_unstamp_if_no_source(self, cid: bytes, outcome: SavedStateOutcome, previous_tick: Optional[float]) -> None:
        """edit E6: a run refused `no_source` BEFORE any connection attempt to the node does not stamp the gap — skipping
        the gap then adds no traffic to the node. Fix round 2 (review A G1): the second re-read (step 6b) can refuse
        `no_source` AFTER the attempt; such a run (`outcome.attempted`) keeps its stamp, as E6 says"""
        if outcome.refusal != 'no_source' or outcome.attempted:
            return
        if previous_tick is None:
            self._ss_last_tick.pop(cid, None)
        else:
            self._ss_last_tick[cid] = previous_tick

    async def _ss_request(self, cid: bytes) -> bool:
        try:
            await self.request_force_close(cid)
            return True
        except Exception as e:
            self.logger.info(f'saved state: a request did not reach the node: {type(e).__name__}')
            return False

    def maybe_add_backup_from_tx(self, tx: Transaction):
        """note: currently no support for batched channel opens"""
        assert self.wallet.adb.db.is_in_verified_tx(tx.txid())
        if not any(self.wallet.is_mine(self.wallet.adb.get_txin_address(txin)) for txin in tx.inputs()):
            # only allow funding tx with inputs of our wallet to prevent replay of the channel backup.
            # note: is_mine can be false during initial wallet synchronization: we might learn
            #       of more-and-more inputs of being is_mine, as we roll the gap_limit forward.
            #       Hence maybe_add_backup_from_tx also needs to be called on adb_updated_tx.
            # note: if the channel was funded with wallet-external UTXOs we won't detect the backup (we don't do this).
            return
        funding_txid = tx.txid()
        if any(funding_txid == c.funding_outpoint.txid for c in self.get_channel_objects().values()):
            # Check we don't override imported backups or full channels.
            return
        funding_address = None
        node_id_prefix = None
        # note: loop is quadratic but that's ok as we require at least 1 tx input to be is_mine
        for i, o in enumerate(tx.outputs()):
            script_type = get_script_type_from_output_script(o.scriptpubkey)
            if script_type == 'p2wsh':
                for o2 in tx.outputs():
                    if o2.scriptpubkey.startswith(bytes([opcodes.OP_RETURN])):
                        encrypted_data = o2.scriptpubkey[2:]
                        data = self.decrypt_cb_data(encrypted_data, o.address)
                        if data.startswith(CB_MAGIC_BYTES):
                            funding_index = i
                            funding_address = o.address
                            node_id_prefix = data[len(CB_MAGIC_BYTES):]
        if node_id_prefix is None:
            return
        cb_storage = OnchainChannelBackupStorage(
            node_id_prefix=node_id_prefix,
            funding_txid=funding_txid,
            funding_index=funding_index,
            funding_address=funding_address,
            is_initiator=True)
        self.logger.info(f"adding backup from tx")
        d = self.db.get_dict("onchain_channel_backups")
        channel_id: str = cb_storage.channel_id().hex()
        d[channel_id] = cb_storage
        cb = ChannelBackup(cb_storage, lnworker=self)
        self.wallet.set_reserved_addresses_for_chan(cb, reserved=True)
        self.wallet.save_db()
        with self.lock:
            self._channel_backups[bfh(channel_id)] = cb
        util.trigger_callback('channels_updated', self.wallet)
        self.lnwatcher.add_channel(cb)

    async def maybe_forward_htlc_set(
        self,
        payment_key: str, *,
        processed_htlc_set: dict[ReceivedMPPHtlc, Tuple[ProcessedOnionPacket, Optional[ProcessedOnionPacket]]],
    ) -> None:
        assert self.enable_htlc_forwarding
        assert payment_key not in self.active_forwardings, "cannot forward set twice"
        self.active_forwardings[payment_key] = []
        self.logger.debug(f"adding active_forwarding: {payment_key=}")

        any_mpp_htlc, (any_outer_onion, any_trampoline_onion) = next(iter(processed_htlc_set.items()))
        try:
            if any_trampoline_onion is None:
                assert not any_outer_onion.are_we_final
                assert len(processed_htlc_set) == 1, processed_htlc_set
                forward_htlc = any_mpp_htlc.htlc
                incoming_chan = self._channels[any_mpp_htlc.channel_id]
                next_htlc = await self._maybe_forward_htlc(
                    incoming_chan=incoming_chan,
                    htlc=forward_htlc,
                    processed_onion=any_outer_onion,
                )
                htlc_key = serialize_htlc_key(incoming_chan.get_scid_or_local_alias(), forward_htlc.htlc_id)
                self.active_forwardings[payment_key].append(next_htlc)
                self.downstream_to_upstream_htlc[next_htlc] = htlc_key
            else:
                assert not any_trampoline_onion.are_we_final and any_outer_onion.are_we_final
                # trampoline forwarding
                min_inc_cltv_abs = min(
                    mpp_htlc.htlc.cltv_abs
                    for mpp_htlc in processed_htlc_set.keys())  # take "min" to assume worst-case
                total_msat = any_outer_onion.total_msat
                sum_inc_amt_msat = sum(mpp_htlc.htlc.amount_msat for mpp_htlc in processed_htlc_set)
                assert total_msat <= sum_inc_amt_msat, f"{total_msat=} should be <= {sum_inc_amt_msat=}"
                await self._maybe_forward_trampoline(
                    payment_hash=any_mpp_htlc.htlc.payment_hash,
                    closest_inc_cltv_abs=min_inc_cltv_abs,
                    total_msat=total_msat,
                    any_trampoline_onion=any_trampoline_onion,
                    fw_payment_key=payment_key,
                )
        except OnionRoutingFailure as e:
            self.logger.debug(f"forwarding failed: {e=}")
            if len(self.active_forwardings[payment_key]) == 0:
                self.save_forwarding_failure(payment_key, failure_message=e)
        # TODO what about other errors?
        #      Could we "catch-all Exception" and fail back the htlcs with e.g. TEMPORARY_NODE_FAILURE?
        #        - we don't want to fail the inc-HTLC for a syntax error that happens in the callback
        #      If we don't call save_forwarding_failure(), the inc-HTLC gets stuck until expiry
        #      and then the inc-channel will get force-closed.
        #      => forwarding_callback() could have an API with two exceptions types:
        #        - type1, such as OnionRoutingFailure, that signals we need to fail back the inc-HTLC
        #        - type2, such as NoPathFound, that signals we want to retry forwarding

    async def _maybe_forward_htlc(
            self, *,
            incoming_chan: Channel,
            htlc: UpdateAddHtlc,
            processed_onion: ProcessedOnionPacket,
    ) -> str:

        # Forward HTLC
        # FIXME: there are critical safety checks MISSING here
        #        - for example; atm we forward first and then persist "forwarding_info",
        #          so if we segfault in-between and restart, we might forward an HTLC twice...
        #          (same for trampoline forwarding)
        #        - we should check for the exposure to dust HTLCs ("max_dust_htlc_exposure_msat"), see:
        #          https://github.com/ACINQ/eclair/pull/1985
        #          https://github.com/lightning/bolts/blob/35e79db504560b9d3494a0ed07bf1e8379c3663a/02-peer-protocol.md#bounding-exposure-to-trimmed-in-flight-htlcs-max_dust_htlc_exposure_msat

        def log_fail_reason(reason: str):
            self.logger.debug(
                f"_maybe_forward_htlc. will FAIL HTLC: inc_chan={incoming_chan.get_id_for_log()}. "
                f"{reason}. inc_htlc={str(htlc)}. onion_payload={processed_onion.hop_data.payload}")

        forwarding_enabled = self.network.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS
        if not forwarding_enabled:
            log_fail_reason("forwarding is disabled")
            raise OnionRoutingFailure(code=OnionFailureCode.PERMANENT_CHANNEL_FAILURE, data=b'')
        chain = self.network.blockchain()
        if chain.is_tip_stale():
            raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_NODE_FAILURE, data=b'')
        if (next_chan_scid := processed_onion.next_chan_scid) is None:
            raise OnionRoutingFailure(code=OnionFailureCode.INVALID_ONION_PAYLOAD, data=b'\x00\x00\x00')
        if (next_amount_msat_htlc := processed_onion.amt_to_forward) is None:
            raise OnionRoutingFailure(code=OnionFailureCode.INVALID_ONION_PAYLOAD, data=b'\x00\x00\x00')
        if (next_cltv_abs := processed_onion.outgoing_cltv_value) is None:
            raise OnionRoutingFailure(code=OnionFailureCode.INVALID_ONION_PAYLOAD, data=b'\x00\x00\x00')

        next_chan = self.get_channel_by_short_id(next_chan_scid)

        if self.features.supports(LnFeatures.OPTION_ZEROCONF_OPT):
            next_peer = self.get_peer_by_static_jit_scid_alias(next_chan_scid)
        else:
            next_peer = None

        open_jit_channel = False
        if not next_chan and next_peer and next_peer.accepts_zeroconf():
            # check if an already existing channel can be used.
            # todo: split the payment
            for next_chan in next_peer.channels.values():
                if next_chan.can_pay(next_amount_msat_htlc):
                    break
            else:
                open_jit_channel = True

        local_height = chain.height()
        if open_jit_channel:
            # The channel does not exist yet, so there is no channel_update to put in errors.
            # Fee and cltv delta are those of the route hint in the invoice of the client,
            # see calc_routing_hints_for_invoice. The opening fee is deducted from the forwarded amount.
            outgoing_chan_upd_message = (0).to_bytes(2, byteorder="big")
            forwarding_cltv_delta = 144
            forwarding_fees = 0
        else:
            if next_chan is None:
                log_fail_reason(f"cannot find next_chan {next_chan_scid}")
                raise OnionRoutingFailure(code=OnionFailureCode.UNKNOWN_NEXT_PEER, data=b'')
            outgoing_chan_upd = next_chan.get_outgoing_gossip_channel_update(scid=next_chan_scid)[2:]
            outgoing_chan_upd_len = len(outgoing_chan_upd).to_bytes(2, byteorder="big")
            outgoing_chan_upd_message = outgoing_chan_upd_len + outgoing_chan_upd
            if not next_chan.can_send_update_add_htlc():
                log_fail_reason(
                    f"next_chan {next_chan.get_id_for_log()} cannot send ctx updates. "
                    f"chan state {next_chan.get_state()!r}, peer state: {next_chan.peer_state!r}")
                raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=outgoing_chan_upd_message)
            if not next_chan.can_pay(next_amount_msat_htlc):
                log_fail_reason(f"transient error (likely due to insufficient funds): not next_chan.can_pay(amt)")
                raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=outgoing_chan_upd_message)
            forwarding_cltv_delta = next_chan.forwarding_cltv_delta
            forwarding_fees = fee_for_edge_msat(
                forwarded_amount_msat=next_amount_msat_htlc,
                fee_base_msat=next_chan.forwarding_fee_base_msat,
                fee_proportional_millionths=next_chan.forwarding_fee_proportional_millionths)
        if htlc.cltv_abs - next_cltv_abs < forwarding_cltv_delta:
            log_fail_reason(
                f"INCORRECT_CLTV_EXPIRY. "
                f"{htlc.cltv_abs=} - {next_cltv_abs=} < {forwarding_cltv_delta=}")
            data = htlc.cltv_abs.to_bytes(4, byteorder="big") + outgoing_chan_upd_message
            raise OnionRoutingFailure(code=OnionFailureCode.INCORRECT_CLTV_EXPIRY, data=data)
        if htlc.cltv_abs - lnutil.MIN_FINAL_CLTV_DELTA_ACCEPTED <= local_height \
                or next_cltv_abs <= local_height:
            raise OnionRoutingFailure(code=OnionFailureCode.EXPIRY_TOO_SOON, data=outgoing_chan_upd_message)
        if max(htlc.cltv_abs, next_cltv_abs) > local_height + lnutil.NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE:
            raise OnionRoutingFailure(code=OnionFailureCode.EXPIRY_TOO_FAR, data=b'')
        if htlc.amount_msat - next_amount_msat_htlc < forwarding_fees:
            data = next_amount_msat_htlc.to_bytes(8, byteorder="big") + outgoing_chan_upd_message
            raise OnionRoutingFailure(code=OnionFailureCode.FEE_INSUFFICIENT, data=data)
        if open_jit_channel:
            return await self.open_channel_just_in_time(
                next_peer=next_peer,
                next_amount_msat_htlc=next_amount_msat_htlc,
                next_cltv_abs=next_cltv_abs,
                payment_hash=htlc.payment_hash,
                next_onion=processed_onion.next_packet)
        self.logger.info(
            f"maybe_forward_htlc. will forward HTLC: inc_chan={incoming_chan.short_channel_id}. inc_htlc={str(htlc)}. "
            f"next_chan={next_chan.get_id_for_log()}.")

        next_peer = self.lnpeermgr.get_peer_by_pubkey(next_chan.node_id)
        if next_peer is None:
            log_fail_reason(f"next_peer offline ({next_chan.node_id.hex()})")
            raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=outgoing_chan_upd_message)
        try:
            next_htlc = next_peer.send_htlc(
                chan=next_chan,
                payment_hash=htlc.payment_hash,
                amount_msat=next_amount_msat_htlc,
                cltv_abs=next_cltv_abs,
                onion=processed_onion.next_packet,
            )
        except BaseException as e:
            log_fail_reason(f"error sending message to next_peer={next_chan.node_id.hex()}")
            raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_CHANNEL_FAILURE, data=outgoing_chan_upd_message)

        htlc_key = serialize_htlc_key(next_chan.get_scid_or_local_alias(), next_htlc.htlc_id)
        return htlc_key

    @log_exceptions
    async def _maybe_forward_trampoline(
            self, *,
            payment_hash: bytes,
            closest_inc_cltv_abs: int,
            total_msat: int,  # total_msat of the outer onion. this is <= sum_inc_amt_msat
            any_trampoline_onion: ProcessedOnionPacket,  # any trampoline onion of the incoming htlc set, they should be similar
            fw_payment_key: str,
    ) -> None:

        if not self.config.EXPERIMENTAL_LN_FORWARD_TRAMPOLINE_PAYMENTS:
            self.logger.info(f"trampoline forwarding is disabled. failing htlc.")
            raise OnionRoutingFailure(code=OnionFailureCode.PERMANENT_CHANNEL_FAILURE, data=b'')
        payload = any_trampoline_onion.hop_data.payload
        payment_data = payload.get('payment_data')
        try:
            payment_secret = payment_data['payment_secret'] if payment_data else crandom.get_rand_bytes(32)
            outgoing_node_id = payload["outgoing_node_id"]["outgoing_node_id"]
            amt_to_forward = payload["amt_to_forward"]["amt_to_forward"]
            out_cltv_abs = payload["outgoing_cltv_value"]["outgoing_cltv_value"]
            if "invoice_features" in payload:
                self.logger.info('forward_trampoline: legacy')
                next_trampoline_onion = None
                invoice_features = payload["invoice_features"]["invoice_features"]
                invoice_routing_info = payload["invoice_routing_info"]["invoice_routing_info"]
                r_tags = decode_routing_info(invoice_routing_info)
                self.logger.info(f'r_tags {BOLT11Addr.format_bolt11_routing_info_as_human_readable(r_tags)}')
                # TODO legacy mpp payment, use total_msat from trampoline onion
            else:
                self.logger.info('forward_trampoline: end-to-end')
                invoice_features = LnFeatures.BASIC_MPP_OPT
                next_trampoline_onion = any_trampoline_onion.next_packet
                r_tags = []
        except Exception as e:
            self.logger.exception('')
            raise OnionRoutingFailure(code=OnionFailureCode.INVALID_ONION_PAYLOAD, data=b'\x00\x00\x00')

        assert total_msat >= amt_to_forward  # sanity check: money_in >= money_out
        # these are the fee/cltv paid by the sender
        # pay_to_node will raise if they are not sufficient
        budget = PaymentFeeBudget(
            fee_msat=total_msat - amt_to_forward,
            cltv=closest_inc_cltv_abs - out_cltv_abs,
        )
        self.logger.info(f'trampoline forwarding. budget={budget}')
        self.logger.info(f'trampoline forwarding. {closest_inc_cltv_abs=}, {out_cltv_abs=}')
        # To convert abs vs rel cltvs, we need to guess blockheight used by original sender as "current blockheight".
        # Blocks might have been mined since.
        # - if we skew towards the past, we decrease our own cltv_budget accordingly (which is ok)
        # - if we skew towards the future, we decrease the cltv_budget for the subsequent nodes in the path,
        #   which can result in them failing the payment.
        # So we skew towards the past and guess that there has been 1 new block mined since the payment began:
        local_height_of_onion_creator = self.network.get_local_height() - 1
        cltv_budget_for_rest_of_route = out_cltv_abs - local_height_of_onion_creator

        # do we have a connection to the node?
        direct_channels = None
        next_peer = self.lnpeermgr.get_peer_by_pubkey(outgoing_node_id)
        if next_peer:
            for next_chan in next_peer.channels.values():
                if next_chan.can_pay(amt_to_forward):
                    direct_channels = [next_chan]
                    break
            # open JIT channel
            if not direct_channels and next_peer.accepts_zeroconf() and self.features.supports(LnFeatures.OPTION_ZEROCONF_OPT):
                # The outgoing cltv is local_height + cltv_budget_for_rest_of_route, chosen by the sender.
                # Check it here, as an exception other than OnionRoutingFailure would not fail the incoming htlcs.
                if cltv_budget_for_rest_of_route < lnutil.MIN_FINAL_CLTV_DELTA_ACCEPTED:
                    raise OnionRoutingFailure(code=OnionFailureCode.TRAMPOLINE_EXPIRY_TOO_SOON, data=b'')
                if cltv_budget_for_rest_of_route > lnutil.NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE:
                    raise OnionRoutingFailure(code=OnionFailureCode.EXPIRY_TOO_FAR, data=b'')
                try:
                    scid_alias = self._scid_alias_of_node(next_peer.pubkey)
                    route = [RouteEdge(
                        start_node=next_peer.pubkey,
                        end_node=outgoing_node_id,
                        short_channel_id=scid_alias,
                        fee_base_msat=0,
                        fee_proportional_millionths=0,
                        cltv_delta=144,
                        node_features=0
                    )]
                    next_onion, amount_msat, cltv_abs, session_key = self.create_onion_for_route(
                        route=route,
                        amount_msat=amt_to_forward,
                        total_msat=amt_to_forward,
                        payment_hash=payment_hash,
                        min_final_cltv_delta=cltv_budget_for_rest_of_route,
                        payment_secret=payment_secret,
                        trampoline_onion=next_trampoline_onion,
                    )
                except InvalidPayloadSize as e:
                    raise OnionRoutingFailure(code=OnionFailureCode.INVALID_ONION_PAYLOAD, data=b'\x00\x00\x00')
                except BaseException:
                    self.logger.exception('failed to create onion for JIT channel')
                    raise OnionRoutingFailure(code=OnionFailureCode.TEMPORARY_NODE_FAILURE, data=b'')
                # same cltv delta as the JIT route hint, see calc_routing_hints_for_invoice
                if closest_inc_cltv_abs - cltv_abs < 144:
                    raise OnionRoutingFailure(code=OnionFailureCode.TRAMPOLINE_EXPIRY_TOO_SOON, data=b'')
                await self.open_channel_just_in_time(
                    next_peer=next_peer,
                    next_amount_msat_htlc=amt_to_forward,
                    next_cltv_abs=cltv_abs,
                    payment_hash=payment_hash,
                    next_onion=next_onion)
                return
            # split over direct channels. not before JIT, because JIT invoices disable mpp
            next_chans = [chan for chan in next_peer.channels.values() if chan.is_active()]
            if (not direct_channels
                    and LnFeatures(invoice_features).supports(LnFeatures.BASIC_MPP_OPT)
                    and sum(chan.available_to_spend(LOCAL) for chan in next_chans) >= amt_to_forward):
                direct_channels = next_chans

        # Here we only check that there is some budget, before calling pay_to_node,
        # which is expensive (calls create_route_for_single_htlc in another thread)
        # The real check (comparing our budget to the actual route) will be in pay_to_node
        if budget.fee_msat < (1000 if not direct_channels else 0):
            raise OnionRoutingFailure(code=OnionFailureCode.TRAMPOLINE_FEE_INSUFFICIENT, data=b'')
        if budget.cltv < (576 if not direct_channels else 0):
            raise OnionRoutingFailure(code=OnionFailureCode.TRAMPOLINE_EXPIRY_TOO_SOON, data=b'')

        try:
            await self.pay_to_node(
                node_pubkey=outgoing_node_id,
                payment_hash=payment_hash,
                payment_secret=payment_secret,
                amount_to_pay=amt_to_forward,
                min_final_cltv_delta=cltv_budget_for_rest_of_route,
                r_tags=r_tags,
                invoice_features=invoice_features,
                fwd_trampoline_onion=next_trampoline_onion,
                budget=budget,
                attempts=100,
                fw_payment_key=fw_payment_key,
                channels=direct_channels,
            )
        except OnionRoutingFailure as e:
            raise
        except FeeBudgetExceeded:
            raise OnionRoutingFailure(code=OnionFailureCode.TRAMPOLINE_FEE_INSUFFICIENT, data=b'')
        except PaymentFailure as e:
            self.logger.debug(
                f"maybe_forward_trampoline. PaymentFailure for {payment_hash.hex()=}, {payment_secret.hex()=}: {e!r}")
            if self.uses_trampoline():
                # todo: use max fee & cltv if I have more than 1 channel to the same node
                trampoline_channels = set(
                    [chan for chan in self.channels.values()
                     if chan.is_public() and chan.is_active()
                     and self.is_trampoline_peer(chan.node_id)
                     and chan.can_pay(amt_to_forward)
                ])
                data = encode_next_trampolines(trampoline_channels)
            else:
                data = b''
            raise OnionRoutingFailure(code=OnionFailureCode.UNKNOWN_NEXT_PEER, data=data)

    def maybe_refuse_to_forward_htlc_that_corresponds_to_payreq_we_created(self, payment_hash: bytes) -> bool:
        """Returns True if the HTLC should be failed.
        We must not forward HTLCs with a matching payment_hash to a payment request we created.
        Example attack:
        - Bob creates payment request with HASH1, for 1 BTC; and gives the payreq to Alice
        - Alice sends htlc A->B->C, for 1 sat, with HASH1
        - Bob must not release the preimage of HASH1
        """
        payment_info = self.get_payment_info(payment_hash, direction=RECEIVED)
        # note: If we don't have the preimage for a payment request, then it must be a hold invoice.
        #       Hold invoices are created by other parties (e.g. a counterparty initiating a submarine swap),
        #       and it is the other party choosing the payment_hash. If we failed HTLCs with payment_hashes colliding
        #       with hold invoices, then a party that can make us save a hold invoice for an arbitrary hash could
        #       also make us fail arbitrary HTLCs.
        return bool(payment_info and self.get_preimage(payment_hash))

    def create_onion_for_route(
        self, *,
        route: 'LNPaymentRoute',
        amount_msat: int,
        total_msat: int,
        payment_hash: bytes,
        min_final_cltv_delta: int,
        payment_secret: Optional[bytes],
        trampoline_onion: Optional[OnionPacket] = None,
        blinded_path_info: Optional['BlindedPathInfo'] = None,
    ):
        if blinded_path_info is not None:
            assert not trampoline_onion and not payment_secret, "a blinded payment has no payment secret, no trampoline"
        # add features learned during "init" for direct neighbour:
        route[0].node_features |= self.features
        local_height = self.network.get_local_height()
        final_cltv_abs = local_height + min_final_cltv_delta
        blinded_node_ids = []
        if blinded_path_info is None:
            hops_data, amount_msat, cltv_abs = calc_hops_data_for_payment(
                route,
                amount_msat,
                final_cltv_abs=final_cltv_abs,
                total_msat=total_msat,
                payment_secret=payment_secret)
        else:
            assert blinded_path_info.path and blinded_path_info.payinfo, blinded_path_info
            hops_data, blinded_node_ids, amount_msat, cltv_abs = calc_hops_data_for_blinded_payment(
                route_to_introduction_point=route,
                recipient_amount_msat=amount_msat,
                final_cltv_abs=final_cltv_abs,
                total_msat=total_msat,
                invoice_blinded_path_info=blinded_path_info,
            )
        self.logger.info(f"pay len(route)={len(route)}. for payment_hash={payment_hash.hex()}")
        for i in range(len(route)):
            self.logger.info(f"  {i}: edge={route[i].onion_short_channel_id or route[i].short_channel_id} hop_data={hops_data[i]!r}")
        assert final_cltv_abs <= cltv_abs, (final_cltv_abs, cltv_abs)
        session_key = crandom.get_rand_bytes(32)  # session_key
        # if we are forwarding a trampoline payment, add trampoline onion
        if trampoline_onion:
            self.logger.info(f'adding trampoline onion to final payload')
            trampoline_payload = dict(hops_data[-1].payload)
            trampoline_payload["trampoline_onion_packet"] = {
                "trampoline_onion_packet": trampoline_onion.to_bytes()
            }
            hops_data[-1] = dataclasses.replace(hops_data[-1], payload=trampoline_payload)
            if t_hops_data := trampoline_onion._debug_hops_data:  # None if trampoline-forwarding
                t_route = trampoline_onion._debug_route
                assert t_route is not None
                self.logger.info(f"lnpeer.pay len(t_route)={len(t_route)}")
                for i in range(len(t_route)):
                    self.logger.info(f"  {i}: t_node={t_route[i].end_node.hex()} hop_data={t_hops_data[i]!r}")
        # create onion packet
        payment_path_pubkeys = [x.node_id for x in route] + blinded_node_ids
        onion = new_onion_packet(payment_path_pubkeys, session_key, hops_data, associated_data=payment_hash) # must use another sessionkey
        self.logger.info(f"starting payment. len(route)={len(hops_data)}.")
        # create htlc
        if cltv_abs > local_height + lnutil.NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE:
            raise PaymentFailure(f"htlc expiry too far into future. (in {cltv_abs-local_height} blocks)")
        return onion, amount_msat, cltv_abs, session_key

    def save_forwarding_failure(
            self,
            payment_key: str,
            *,
            error_bytes: Optional[bytes] = None,
            failure_message: Optional['OnionRoutingFailure'] = None
    ) -> None:
        error_hex = error_bytes.hex() if error_bytes else None
        failure_hex = failure_message.to_bytes().hex() if failure_message else None
        self.forwarding_failures[payment_key] = (error_hex, failure_hex)

    def get_forwarding_failure(self, payment_key: str) -> Tuple[Optional[bytes], Optional['OnionRoutingFailure']]:
        error_hex, failure_hex = self.forwarding_failures.get(payment_key, (None, None))
        error_bytes = bytes.fromhex(error_hex) if error_hex else None
        failure_message = OnionRoutingFailure.from_bytes(bytes.fromhex(failure_hex)) if failure_hex else None
        return error_bytes, failure_message

    async def request_bolt12_invoice(
        self,
        bolt12_offer: BOLT12Offer,
        *,
        amount_msat: int,
        payer_note: Optional[str] = None,
        quantity: Optional[int] = None,
        direct_consent: Optional[Callable[[bytes, LNPeerAddr], Awaitable[bool]]] = None,
        direct_target: Optional[bytes] = None,
    ) -> tuple[BOLT12Invoice, bytes]:
        """
        Creates an invoice_request, sends it to payee, returns the Invoice response once it arrived.
        Platurum (BR-614): the request goes through a relay, and the reply path back through the same relay, in the
        owner's order of attempts (OnionMessageManager.request_with_reply); the first invoice that passes the checks is
        returned. Raises Bolt12RequestError (its kind says why there is no invoice) or Bolt12DirectConsentNeeded.
        direct_consent: asked before a direct connection to the recipient (it shows them our IP address);
        direct_target: the node the person already agreed to connect to directly: the request starts with that step.
        """
        # A reader of an offer: if the current time is after offer_absolute_expiry: MUST NOT respond to the offer.
        if bolt12_offer.is_expired:
            raise Bolt12RequestError(RequestFailure.OFFER_NOT_REQUESTABLE, 'the offer has expired')
        if bolt12_offer.offer_currency is not None and bolt12_offer.offer_currency.upper() != 'BTC':
            raise Bolt12RequestError(
                RequestFailure.OFFER_NOT_REQUESTABLE, f'the offer is priced in {bolt12_offer.offer_currency}')
        unsigned_invreq, invreq_signing_key = self.create_bolt12_invoice_request(
            offer=bolt12_offer,
            amount_msat=amount_msat,
            payer_note=payer_note,
            quantity=quantity,
        )

        node_id_or_blinded_paths = bolt12_offer.offer_paths or [bolt12_offer.offer_issuer_id]
        assert node_id_or_blinded_paths
        invreq_tlv = unsigned_invreq.encode(signing_key=invreq_signing_key.get_secret_bytes(), as_bech32=False)
        path_id = invreq_signing_key.get_secret_bytes()

        def make_payload(reply_path: BlindedPath) -> dict:
            return {
                'invoice_request': {'invoice_request': invreq_tlv},
                'reply_path': {'path': dataclasses.asdict(reply_path)},
            }

        request = PendingBolt12InvoiceRequest(payer_id=invreq_signing_key.get_public_key_bytes())
        self._pending_bolt12_invoice_requests[path_id] = request

        consent = direct_consent
        if direct_consent is not None:
            async def consent(node_id: bytes, address: LNPeerAddr) -> bool:
                # Platurum (BR-616, plan v2 Р9а): the question races the invoice; when the invoice arrives first the
                # question is withdrawn (its coroutine cancelled) and the answer is "no" — no direct connection is
                # needed any more, and the request does not wait for a person who may never answer
                ask = asyncio.ensure_future(direct_consent(node_id, address))
                try:
                    await asyncio.wait([ask, request.future], return_when=asyncio.FIRST_COMPLETED)
                    return ask.result() if ask.done() else False
                finally:
                    if not ask.done():
                        ask.cancel()
                        await asyncio.wait([ask])  # its window closes the question before the request goes on
        self.logger.debug(f"sending bolt 12 invoice request")
        try:
            await self.onion_message_manager.request_with_reply(
                make_payload=make_payload,
                destinations=node_id_or_blinded_paths,
                path_id=path_id,
                on_reply=self.on_bolt12_invoice,
                wait=request,
                direct_consent=consent,
                direct_target=direct_target,
                avoid=[bolt12_offer.offer_issuer_id] if bolt12_offer.offer_issuer_id else [],
            )
            return request.future.result()
        finally:
            del self._pending_bolt12_invoice_requests[path_id]

    def create_bolt12_invoice_request(
        self,
        offer: BOLT12Offer,
        *,
        amount_msat: int,
        payer_note: Optional[str] = None,
        quantity: Optional[int] = None,
    ) -> tuple[BOLT12InvoiceRequest, ECPrivkey]:
        """
        Creates an unsigned invoice_request, as response to an offer (payment request).
        """
        invreq_chain = None if constants.net == constants.BitcoinMainnet else constants.net.rev_genesis_bytes()
        payer_note = payer_note[:10_000] if payer_note else None  # keep the size somewhat sane

        # we could also put the signing key into the path_id, saving some bytes in the invreq, however this is simpler
        invreq_key_derivation_entropy = os.urandom(16)
        invreq_signing_key = ECPrivkey(hmac_oneshot(
            key=self.bolt12_secret_key,
            msg=b'invreq_key' + invreq_key_derivation_entropy,
            digest='sha-256',
        ))

        if offer.offer_amount is not None:
            assert amount_msat >= offer.offer_amount, (amount_msat, offer.offer_amount)

        invreq = BOLT12InvoiceRequest(
            **offer.__dict__,
            invreq_amount=amount_msat,
            invreq_metadata=invreq_key_derivation_entropy,
            invreq_payer_id=invreq_signing_key.get_public_key_bytes(),
            invreq_payer_note=payer_note,
            invreq_features=None,
            invreq_chain=invreq_chain,
            invreq_quantity=quantity,
        )

        signed_invreq = invreq.encode(signing_key=invreq_signing_key.get_secret_bytes(), as_bech32=False)
        # this allows us to verify the authenticity of invreq & offer fields contained in an invoice we receive.
        # we can re-assemble & sign the invreq without the signed_invreq hash and compare the hashes
        new_metadata = invreq.invreq_metadata + sha256(signed_invreq)
        unsigned_invreq = dataclasses.replace(invreq, invreq_metadata=new_metadata)

        return unsigned_invreq, invreq_signing_key

    def on_bolt12_invoice(self, recipient_data: Mapping, payload: Mapping):
        """the answer on the reply path of a pending invoice request (OnionMessageManager hands only those here).
        Platurum (BR-614): the first invoice that passes the checks resolves the request; one that fails them is noted
        and the request waits on (another may come); an invoice_error ends it.
        Platurum (BR-707): nothing here logs, or puts into request.failures (logged by pay_bolt12_offer), the invoice, its
        texts (the offer's issuer and description, our note to the payee) or an exception that may hold them: the log a
        person shares has no rule that would replace free text (logging._LogRedactor)."""
        path_id: Optional[bytes] = recipient_data.get('path_id', {}).get('data')
        # we embedded our random signing key as path_id, so the sender can't guess any valid path id
        request = self._pending_bolt12_invoice_requests.get(path_id or b'')
        if request is None or request.future.done():
            return

        if 'invoice_error' in payload:
            self.logger.debug("received bolt 12 invoice error")
            msg = None
            try:
                with io.BytesIO(payload['invoice_error']['invoice_error']) as fd:
                    invoice_error = OnionWireSerializer.read_tlv_stream(fd=fd, tlv_stream_name='invoice_error')
                msg = invoice_error.get('error', {}).get('msg')
            except Exception as e:
                # (the exception's text can hold the payee's, in hex)
                self.logger.info(f"unreadable invoice_error: {type(e).__name__}")
            request.future.set_exception(Bolt12RequestError(RequestFailure.RECIPIENT_ERROR, msg))
            return

        try:
            invoice_tlv = payload['invoice']['invoice']
            invoice = BOLT12Invoice.decode(invoice_tlv)  # __post_init__ does spec validation
        except Exception as e:
            # a plain ValueError is a sentence of bolt12.py about a rule the invoice breaks (a new one there must not quote
            # a text of the invoice); the others may quote its bytes
            request.failures.append(f"invalid invoice: {e if type(e) is ValueError else type(e).__name__}")
            return

        # the usage of our reply path for offer based invreqs is already indirectly verified through the
        # pending_invoice_request lookup above (if sender uses incorrect path we simply don't handle the invoice)
        if invoice.invreq_payer_id != request.payer_id:
            request.failures.append("the invoice does not answer this invoice request")
            return
        try:
            requested_by_us = self._verify_bolt12_invoice_requested_by_us(invoice)
        except Exception as e:  # a check that breaks on this invoice fails it: it must not pass for silence
            request.failures.append(f"the invoice could not be checked: {type(e).__name__}")
            return
        if not requested_by_us:
            request.failures.append("the invoice does not repeat our invoice request")
            return
        if invoice.is_expired:
            request.failures.append("the invoice has expired")
            return
        if invoice.invoice_features is not None:
            try:
                ln_compare_features(self.features.for_bolt12_invoice(), invoice.invoice_features)
            except lnutil.IncompatibleLightningFeatures:
                request.failures.append(f"incompatible features: {invoice.invoice_features.get_names()}")
                return
        features = invoice.invoice_features.get_names() if invoice.invoice_features is not None else []
        self.logger.debug(
            f"received bolt 12 invoice: payment_hash={invoice.invoice_payment_hash.hex()}, "
            f"amount_msat={invoice.invoice_amount}, created_at={invoice.invoice_created_at}, "
            f"relative_expiry={invoice.invoice_relative_expiry}, paths={len(invoice.invoice_paths)}, {features=}")
        request.future.set_result((invoice, invoice_tlv))

    def _verify_bolt12_invoice_requested_by_us(self, invoice: BOLT12Invoice) -> bool:
        if not invoice.invreq_metadata or not len(invoice.invreq_metadata) == 48:
            return False
        invreq_from_invoice: BOLT12InvoiceRequest = extract_shared_fields(invoice, BOLT12InvoiceRequest)
        invreq_sig_digest, remaining_metadata = invoice.invreq_metadata[-32:], invoice.invreq_metadata[:-32]
        assert len(invreq_sig_digest) == 32 and len(remaining_metadata) == 16
        signing_key = hmac_oneshot(
            key=self.bolt12_secret_key,
            msg=b'invreq_key' + remaining_metadata,
            digest='sha-256',
        )
        signed_invreq = dataclasses.replace(invreq_from_invoice, invreq_metadata=remaining_metadata)
        our_sig = signed_invreq.encode(signing_key=signing_key, as_bech32=False)
        if not util.constant_time_compare(sha256(our_sig), invreq_sig_digest):
            return False
        return True


class PendingBolt12InvoiceRequest(ReplyWait):
    """Platurum (BR-614): an invoice request awaiting its invoice: the payer key of this request, which the invoice
    must repeat"""
    def __init__(self, *, payer_id: bytes):
        ReplyWait.__init__(self)
        self.payer_id = payer_id
