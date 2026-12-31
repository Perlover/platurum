# Copyright (C) 2018 The Electrum developers
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.
import dataclasses
import enum
from collections import defaultdict
from enum import IntEnum, Enum
from typing import (
    Optional, Dict, List, Tuple, NamedTuple,
    Iterable, Sequence, TYPE_CHECKING, Iterator, Union, Mapping, Callable)
from abc import ABC, abstractmethod
import itertools
import threading

from aiorpcx import NetAddress

import electrum_ecc as ecc
from electrum_ecc import ECPubkey

from . import constants, util
from .util import bfh, chunks, TxMinedInfo, error_text_bytes_to_safe_str, now
from .bitcoin import redeem_script_to_address, COINBASE_MATURITY
from .crypto import sha256, sha256d
from .transaction import Transaction, PartialTransaction, TxInput, Sighash
from .logging import Logger
from .lntransport import LNPeerAddr
from .lnonion import OnionRoutingFailure
from . import lnutil
from .lnutil import (Outpoint, ChannelConfig, ChannelKeys, OnlyPubkeyKeypair, ChannelConstraints,
                     secret_to_pubkey, derive_privkey, make_closing_tx,
                     sign_and_get_sig_string, RevocationStore, derive_blinded_pubkey, Direction, derive_pubkey,
                     make_htlc_tx_with_open_channel, make_commitment, UpdateAddHtlc,
                     funding_output_script, SENT, RECEIVED, LOCAL, REMOTE, HTLCOwner, make_commitment_outputs,
                     ScriptHtlc, PaymentFailure, calc_fees_for_commitment_tx, RemoteMisbehaving, make_htlc_output_witness_script,
                     ShortChannelID, map_htlcs_to_ctx_output_idxs, derive_payment_basepoint,
                     fee_for_htlc_output, offered_htlc_trim_threshold_sat,
                     received_htlc_trim_threshold_sat, make_commitment_output_to_remote_address, FIXED_ANCHOR_SAT,
                     ChannelType, LNProtocolWarning, ZEROCONF_TIMEOUT)
from .lnsweep import sweep_our_ctx, sweep_their_ctx
from .lnsweep import sweep_their_htlctx_justice, sweep_our_htlctx, SweepInfo, MaybeSweepInfo, WatchSpenderTXO
from .lnsweep import sweep_their_ctx_to_remote_backup, sweep_their_ctx_justice
from .lnsweep import the_two_sides_share_a_key, is_our_ctx, with_outputs_of_their_ctx, sweep_output_with_our_to_local_script
from .lnhtlc import HTLCManager
from .lnmsg import encode_msg, decode_msg
from .address_synchronizer import TX_HEIGHT_LOCAL, TX_HEIGHT_UNCONFIRMED
from .lnutil import CHANNEL_OPENING_TIMEOUT_BLOCKS, CHANNEL_OPENING_TIMEOUT_SEC
from .lnutil import ChannelBackupStorage, ImportedChannelBackupStorage, OnchainChannelBackupStorage
from .lnutil import format_short_channel_id
from .lnutil import ChannelStateRecord, STATE_CLEAN, STATE_STALE, STATE_FINAL
from .fee_policy import FEERATE_PER_KW_MIN_RELAY_LIGHTNING
from .fee_policy import FeePolicy, FEERATE_DEFAULT_RELAY
from .bitcoin import dust_threshold, construct_witness

if TYPE_CHECKING:
    from .lnworker import LNWallet
    from .json_db import StoredDict


# channel flags
CF_ANNOUNCE_CHANNEL = 0x01

# lightning channel states
# Note: these states are persisted by name (for a given channel) in the wallet file,
#       so consider doing a wallet db upgrade when changing them.
class ChannelState(IntEnum):
    PREOPENING      = 0  # Initial negotiation. Channel will not be reestablished
    OPENING         = 1  # Channel will be reestablished. (per BOLT2)
                         #  - Funding node: has received funding_signed (can broadcast the funding tx)
                         #  - Non-funding node: has sent the funding_signed message.
    FUNDED          = 2  # Funding tx was mined (requires min_depth and tx verification)
    OPEN            = 3  # both parties have sent funding_locked
    SHUTDOWN        = 4  # shutdown has been sent.
    CLOSING         = 5  # closing negotiation done. we have a fully signed tx.
    FORCE_CLOSING   = 6  # *we* force-closed, and closing tx is unconfirmed. Note that if the
                         # remote force-closes then we remain OPEN until it gets mined -
                         # the server could be lying to us with a fake tx.
    REQUESTED_FCLOSE = 7   # Chan is open, but we have tried to request the *remote* to force-close
    WE_ARE_TOXIC     = 8   # Chan is open, but we have lost state and the remote proved this.
                           # The remote must force-close, it is *not* safe for us to do so.
    CLOSED           = 9   # closing tx has been mined
    REDEEMED         = 10  # we can stop watching


class PeerState(IntEnum):
    DISCONNECTED   = 0
    REESTABLISHING = 1
    GOOD           = 2
    BAD            = 3


cs = ChannelState
state_transitions = [
    (cs.PREOPENING, cs.OPENING),
    (cs.OPENING, cs.FUNDED),
    (cs.FUNDED, cs.OPEN),
    (cs.OPENING, cs.SHUTDOWN),
    (cs.FUNDED, cs.SHUTDOWN),
    (cs.OPEN, cs.SHUTDOWN),
    (cs.SHUTDOWN, cs.SHUTDOWN),  # if we reestablish
    (cs.SHUTDOWN, cs.CLOSING),
    (cs.CLOSING, cs.CLOSING),
    # we can force close almost any time
    (cs.OPENING,  cs.FORCE_CLOSING),
    (cs.FUNDED,   cs.FORCE_CLOSING),
    (cs.OPEN,     cs.FORCE_CLOSING),
    (cs.SHUTDOWN, cs.FORCE_CLOSING),
    (cs.CLOSING,  cs.FORCE_CLOSING),
    (cs.REQUESTED_FCLOSE, cs.FORCE_CLOSING),
    # we can request a force-close almost any time
    (cs.OPENING,  cs.REQUESTED_FCLOSE),
    (cs.FUNDED,   cs.REQUESTED_FCLOSE),
    (cs.OPEN,     cs.REQUESTED_FCLOSE),
    (cs.SHUTDOWN, cs.REQUESTED_FCLOSE),
    (cs.CLOSING,  cs.REQUESTED_FCLOSE),
    (cs.REQUESTED_FCLOSE,  cs.REQUESTED_FCLOSE),
    # we can get force closed almost any time
    (cs.OPENING,  cs.CLOSED),
    (cs.FUNDED,   cs.CLOSED),
    (cs.OPEN,     cs.CLOSED),
    (cs.SHUTDOWN, cs.CLOSED),
    (cs.CLOSING,  cs.CLOSED),
    (cs.REQUESTED_FCLOSE, cs.CLOSED),
    (cs.WE_ARE_TOXIC,          cs.CLOSED),
    # during channel_reestablish, we might realise we have lost state
    (cs.OPENING,  cs.WE_ARE_TOXIC),
    (cs.FUNDED,   cs.WE_ARE_TOXIC),
    (cs.OPEN,     cs.WE_ARE_TOXIC),
    (cs.SHUTDOWN, cs.WE_ARE_TOXIC),
    (cs.REQUESTED_FCLOSE, cs.WE_ARE_TOXIC),
    (cs.WE_ARE_TOXIC, cs.WE_ARE_TOXIC),
    #
    (cs.FORCE_CLOSING, cs.FORCE_CLOSING),  # allow multiple attempts
    (cs.FORCE_CLOSING, cs.CLOSED),
    (cs.FORCE_CLOSING, cs.REDEEMED),
    (cs.CLOSED, cs.REDEEMED),
    (cs.REDEEMED, cs.CLOSED),  # Platurum (BR-329): see LNWallet.reopen_redeemed_channel
    (cs.OPENING, cs.REDEEMED),  # channel never funded (dropped from mempool)
    (cs.PREOPENING, cs.REDEEMED),  # channel never funded
]
del cs  # delete as name is ambiguous without context


class ChanCloseOption(Enum):
    COOP_CLOSE = enum.auto()
    LOCAL_FCLOSE = enum.auto()
    REQUEST_REMOTE_FCLOSE = enum.auto()


class RevokeAndAck(NamedTuple):
    per_commitment_secret: bytes
    next_per_commitment_point: bytes


class RemoteCtnTooFarInFuture(Exception): pass


def htlcsum(htlcs: Iterable[UpdateAddHtlc]):
    return sum([x.amount_msat for x in htlcs])


class HTLCWithStatus(NamedTuple):
    channel_id: bytes
    htlc: UpdateAddHtlc
    direction: Direction
    status: str


class AbstractChannel(Logger, ABC):
    storage: Union['StoredDict', dict]
    config: Dict[HTLCOwner, ChannelConfig]
    keys: Optional[ChannelKeys] = None  # None for on-chain channel backups
    lnworker: 'LNWallet'
    channel_id: bytes
    short_channel_id: Optional[ShortChannelID] = None
    funding_outpoint: Outpoint
    node_id: bytes  # note that it might not be the full 33 bytes; for OCB it is only the prefix
    should_request_force_close: bool = False
    _state: ChannelState
    _who_closed: Optional[int] = None  # HTLCOwner (1 or -1).  0 means "unknown"

    def set_short_channel_id(self, short_id: ShortChannelID) -> None:
        self.short_channel_id = short_id
        self.storage["short_channel_id"] = short_id

    def get_id_for_log(self) -> str:
        scid = self.short_channel_id
        if scid:
            return str(scid)
        return self.channel_id.hex()

    def short_id_for_GUI(self) -> str:
        return format_short_channel_id(self.short_channel_id)

    def diagnostic_name(self):
        return self.get_id_for_log()

    def set_state(self, state: ChannelState, *, force: bool = False) -> None:
        """Set on-chain state.
        `force` can be set while debugging from the console to allow illegal transitions.
        """
        old_state = self._state
        if not force and (old_state, state) not in state_transitions:
            raise Exception(f"Transition not allowed: {old_state.name} -> {state.name}")
        self.logger.debug(f'Setting channel state: {old_state.name} -> {state.name}')
        self._state = state
        self.storage['state'] = self._state.name
        self.lnworker.channel_state_changed(self)

    def get_state(self) -> ChannelState:
        return self._state

    def is_funded(self) -> bool:
        # NOTE: also true for unfunded zeroconf channels (OPEN > FUNDED)
        #     - also true for unfunded channel in ChannnelState.FORCE_CLOSING
        return self.get_state() >= ChannelState.FUNDED

    def is_open(self) -> bool:
        return self.get_state() == ChannelState.OPEN

    def is_closed(self) -> bool:
        # the closing txid has been saved
        return self.get_state() >= ChannelState.CLOSING

    def is_closed_or_closing(self):
        # related: self.get_state_for_GUI
        return self.is_closed() or self.unconfirmed_closing_txid is not None

    def is_redeemed(self) -> bool:
        return self.get_state() == ChannelState.REDEEMED

    def need_to_subscribe(self) -> bool:
        """Whether lnwatcher/synchronizer need to be watching this channel."""
        if not self.is_redeemed():
            return True
        # Chan already deeply closed. Still, if some txs are missing, we should sub.
        # check we have funding tx
        # note: tx might not be directly related to the wallet, e.g. chan opened by remote
        if (funding_item := self.get_funding_height()) is None:
            return True
        funding_txid, funding_height, funding_timestamp = funding_item
        if self.lnworker.wallet.db.get_transaction(funding_txid) is None:
            return True
        # check we have closing tx
        # note: tx might not be directly related to the wallet, e.g. local-fclose
        if (closing_item := self.get_closing_height()) is None:
            return True
        closing_txid, closing_height, closing_timestamp = closing_item
        if self.lnworker.wallet.db.get_transaction(closing_txid) is None:
            return True
        return False

    @abstractmethod
    def get_close_options(self) -> Sequence[ChanCloseOption]:
        pass

    def _maybe_save_tx_height(self, *, name, txid: str, info: TxMinedInfo) -> None:
        height = info.height()
        h = self.storage.get(name)
        prev_height = h[1] if h else TX_HEIGHT_LOCAL
        if prev_height > 0 and height <= 0:
            # do not revert from confirmed to unconfirmed
            return
        if prev_height <= 0 and height == TX_HEIGHT_LOCAL:
            # clear unconfirmed transaction evicted from mempool
            self.storage.pop(name, None)
            return
        self.storage[name] = txid, height, info.timestamp

    def get_funding_height(self) -> Optional[Tuple[str, int, Optional[int]]]:
        return self.storage.get('funding_height')

    def get_closing_height(self) -> Optional[Tuple[str, int, Optional[int]]]:
        return self.storage.get('closing_height')

    def create_sweeptxs_for_our_ctx(self, ctx: Transaction) -> Dict[str, MaybeSweepInfo]:
        return sweep_our_ctx(chan=self, ctx=ctx)

    def create_sweeptxs_for_their_ctx(self, ctx: Transaction) -> Dict[str, MaybeSweepInfo]:
        return sweep_their_ctx(chan=self, ctx=ctx)

    def is_backup(self) -> bool:
        return False

    def get_local_scid_alias(self, *, create_new_if_needed: bool = False) -> Optional[bytes]:
        return None

    def get_remote_scid_alias(self) -> Optional[bytes]:
        return None

    def get_remote_peer_sent_error(self) -> Optional[str]:
        return None

    def get_ctx_sweep_info(self, ctx: Transaction) -> Tuple[bool, Dict[str, MaybeSweepInfo]]:
        our_sweep_info = self.create_sweeptxs_for_our_ctx(ctx)
        their_sweep_info = self.create_sweeptxs_for_their_ctx(ctx)
        # Platurum (BR-742): where the two sides share a key, our commitment is ours even with nothing of ours to sweep
        share_a_key = the_two_sides_share_a_key(self)
        if our_sweep_info or (share_a_key and is_our_ctx(chan=self, ctx=ctx)):
            sweep_info = our_sweep_info
            if share_a_key:
                sweep_info = with_outputs_of_their_ctx(
                    chan=self, our_sweep_info=our_sweep_info, their_sweep_info=their_sweep_info)
            who_closed = LOCAL
        elif their_sweep_info:
            sweep_info = their_sweep_info
            who_closed = REMOTE
        else:
            sweep_info = {}
            who_closed = 0
        if self._who_closed != who_closed:  # mostly here to limit log spam
            self._who_closed = who_closed
            if who_closed == LOCAL:
                self.logger.info(f'we (local) force closed')
            elif who_closed == REMOTE:
                self.logger.info(f'they (remote) force closed.')
            else:
                self.logger.info(f'not sure who closed. maybe co-op close?')
        is_local_ctx = who_closed == LOCAL
        return is_local_ctx, sweep_info

    def maybe_sweep_htlcs(self, ctx: Transaction, htlc_tx: Transaction) -> Dict[str, MaybeSweepInfo]:
        return {}

    def has_htlc_sigs_for_ctx(self, ctx: Transaction) -> bool:
        """Whether we have the htlc signatures of the remote for ctx, a commitment tx of ours."""
        return False

    def outputs_still_to_sweep(self, ctx: Transaction, sweep_infos: Mapping[str, MaybeSweepInfo]) -> Iterator[SweepInfo]:
        """Platurum (BR-763, BR-766): what is ours, on the chain, and not spent by a mined tx, after ctx has closed the
        channel: outputs of ctx (sweep_infos: see get_ctx_sweep_info), those of the second-stage txs that another copy
        of our wallet has published, and what a tx that spends our anchor (anyone can), or that takes our to_local as a
        penalty, pays to our script. Anchors do not count, nor what is not worth its sweep at the lowest fee.
        The outputs of another tx count once it is mined: before that, anyone could hold a cheap one in the mempool.
        note: lnwatcher keeps watching the channel for each of these (see LNWatcher._sweep_ctx_output)"""
        adb = self.lnworker.wallet.adb

        def mined_spender(prevout: str) -> Optional[str]:
            txid = adb.get_spender(prevout)
            return txid if txid and adb.db.is_in_verified_tx(txid) else None

        seen = set()  # one tx can spend many of the outputs, and each look at it makes ctx again
        for prevout, sweep_info in sweep_infos.items():
            spender_txid = mined_spender(prevout)
            if not spender_txid:
                candidates = [sweep_info]
            elif spender_txid in seen or not (isinstance(sweep_info, WatchSpenderTXO) or (
                    isinstance(sweep_info, SweepInfo) and not sweep_info.can_be_contested)):
                # note: the spenders of contested outputs are not looked at. There can be one for each payment, and a copy of a
                #       channel would find nothing there: it knows only the script that a ctx of ours pays to
                continue
            else:
                seen.add(spender_txid)
                spender_tx = adb.db.get_transaction(spender_txid)
                infos = self.maybe_sweep_htlcs(ctx, spender_tx) if spender_tx else {}
                candidates = [info for prevout2, info in infos.items() if not mined_spender(prevout2)]
            for info in candidates:
                if isinstance(info, SweepInfo) and not info.is_anchor() and not sweep_is_dust_at_floor(self, info):
                    yield info

    def extract_preimage_from_htlc_txin(self, txin: TxInput, *, is_deeply_mined: bool) -> None:
        return

    def update_onchain_state(self, *, funding_txid: str, funding_height: TxMinedInfo,
                             closing_txid: str, closing_height: TxMinedInfo, keep_watching: bool) -> None:

        # first save funding and closing height
        self._maybe_save_tx_height(name='funding_height', txid=funding_txid, info=funding_height)
        self._maybe_save_tx_height(name='closing_height', txid=closing_txid, info=closing_height)

        # update state. funding/closing tx may be unconfirmed
        if funding_height.height() == TX_HEIGHT_LOCAL:
            self.update_unfunded_state()
        elif closing_height.height() == TX_HEIGHT_LOCAL:
            self.update_funded_state(
                funding_txid=funding_txid,
                funding_height=funding_height)
        else:
            self.update_closed_state(
                funding_txid=funding_txid,
                funding_height=funding_height,
                closing_txid=closing_txid,
                closing_height=closing_height,
                keep_watching=keep_watching)

    def update_unfunded_state(self) -> None:
        state = self.get_state()
        if state in [ChannelState.PREOPENING, ChannelState.OPENING, ChannelState.FORCE_CLOSING]:
            if self.is_initiator():
                # set channel state to REDEEMED so that it can be removed manually
                # to protect ourselves against a server lying by omission,
                # we check that funding_inputs have been double spent and deeply mined
                inputs = self.storage.get('funding_inputs', [])
                if not inputs and self.is_backup() and getattr(self, 'is_imported', False):
                    # Platurum (BR-259, track restore-lightning, plan v2 Р15.1 + edit E1): an IMPORTED backup has no
                    # funding inputs to prove a double spend with, and its funding tx may only be missing from the
                    # history yet (an import before the sync): it stays as it is, and reaches FUNDED once the tx comes.
                    # One whose funding never comes stays OPENING and can be deleted by the person (can_be_deleted).
                    return
                if not inputs:
                    self.logger.info(f'channel funding inputs are not provided')
                    self.set_state(ChannelState.REDEEMED)
                for i in inputs:
                    spender_txid = self.lnworker.wallet.db.get_spent_outpoint(*i)
                    if spender_txid is None:
                        continue
                    if spender_txid != self.funding_outpoint.txid:
                        tx_mined_height = self.lnworker.wallet.adb.get_tx_height(spender_txid)
                        if tx_mined_height.conf > lnutil.REDEEM_AFTER_DOUBLE_SPENT_DELAY:
                            self.logger.info(f'channel is double spent {inputs}')
                            self.set_state(ChannelState.REDEEMED)
                            break
            elif self.has_funding_timed_out():
                self.logger.warning(f"dropping incoming channel, funding tx taking too long to reach req num conf")
                self.lnworker.remove_channel(self.channel_id)
        elif self.is_zeroconf() and state in [ChannelState.OPEN, ChannelState.CLOSING, ChannelState.FORCE_CLOSING]:
            # handling zeroconf channels with no funding tx, can happen if broadcasting fails on LSP side
            # or if the LSP did double spent the funding tx/never published it intentionally.
            if not self.lnworker.wallet.is_up_to_date() or not self.lnworker.network \
                    or self.lnworker.network.blockchain().is_tip_stale():
                # ensure we are up to date to prevent accidentally dropping a channel that is funded
                return
            chan_age = now() - self.storage['init_timestamp']
            if chan_age > ZEROCONF_TIMEOUT:
                # freeze the channel to avoid receiving even more into this unfunded channel.
                # NOTE: we don't reject htlcs arriving on frozen channels, this only really
                # stops us from including the channel in invoice routing hints.
                if isinstance(self, Channel):
                    self.set_frozen_for_receiving(True)

                # un-trust the LSP so the user doesn't accept another channel from the same provider
                # compare the node id's as the user might already have changed to another one
                if self.node_id == self.lnworker.trusted_zeroconf_node_id:
                    self.lnworker.config.ZEROCONF_TRUSTED_NODE = ''

            if self.has_funding_timed_out():
                self.lnworker.remove_channel(self.channel_id)
                # remove remaining local transactions from the wallet, this will also remove child transactions (closing tx)
                # self.lnworker.lnwatcher.adb.remove_transaction(self.funding_outpoint.txid)
                if (local_balance_sat := int(self.balance(LOCAL) // 1000)) > 0:
                    self.logger.warning(
                        f"we may have been scammed out of {local_balance_sat} sat by our "
                        f"JIT provider: {self.lnworker.config.ZEROCONF_TRUSTED_NODE} or he didn't use our preimage")

    def update_funded_state(self, *, funding_txid: str, funding_height: TxMinedInfo) -> None:
        if funding_height.conf>0:
            self.set_short_channel_id(ShortChannelID.from_components(
                funding_height.height(), funding_height.txpos, self.funding_outpoint.output_index))
        elif self.has_funding_timed_out():
            self.logger.warning("dropping incoming channel, funding tx took too long to confirm")
            self.lnworker.remove_channel(self.channel_id)
            return
        if self.get_state() == ChannelState.OPENING:
            if self.is_funding_tx_mined(funding_height):
                self.set_state(ChannelState.FUNDED)
        elif self.is_zeroconf() and funding_height.conf >= 3 and not self.should_request_force_close:
            if not self.is_funding_tx_mined(funding_height):
                # funding tx is invalid (invalid amount or address) we need to get rid of the channel again
                self.should_request_force_close = True
                if peer := self.lnworker.lnpeermgr.get_peer_by_pubkey(self.node_id):
                    # reconnect to trigger force close request
                    peer.close_and_cleanup()
            else:
                # remove zeroconf flag as we are now confirmed, this is to prevent an electrum server causing
                # us to remove a channel later in update_unfunded_state by omitting its funding tx
                self.remove_zeroconf_flag()
                # unfreeze in case it was frozen in update_unfunded_state
                if isinstance(self, Channel):
                    self.set_frozen_for_receiving(False)

    def update_closed_state(self, *, funding_txid: str, funding_height: TxMinedInfo,
                            closing_txid: str, closing_height: TxMinedInfo, keep_watching: bool) -> None:
        if funding_height.conf>0:
            self.set_short_channel_id(ShortChannelID.from_components(
                funding_height.height(), funding_height.txpos, self.funding_outpoint.output_index))
        if self.get_state() < ChannelState.CLOSED:
            conf = closing_height.conf
            if conf > 0:
                self.set_state(ChannelState.CLOSED)
                self.lnworker.wallet.txbatcher.set_password_future(None)
            else:
                # we must not trust the server with unconfirmed transactions,
                # because the state transition is irreversible. if the remote
                # force closed, we remain OPEN until the closing tx is confirmed
                self.unconfirmed_closing_txid = closing_txid
                util.trigger_callback('channel', self.lnworker.wallet, self)

        if self.get_state() == ChannelState.CLOSED and not keep_watching:
            self.set_state(ChannelState.REDEEMED)
            if self.is_backup():
                # auto-remove redeemed backups
                self.lnworker.remove_channel_backup(self.channel_id)

    @abstractmethod
    def is_initiator(self) -> bool:
        pass

    @abstractmethod
    def is_public(self) -> bool:
        pass

    @abstractmethod
    def is_zeroconf(self) -> bool:
        pass

    @abstractmethod
    def remove_zeroconf_flag(self) -> None:
        pass

    @abstractmethod
    def is_funding_tx_mined(self, funding_height: TxMinedInfo) -> bool:
        pass

    @abstractmethod
    def get_funding_address(self) -> str:
        pass

    def get_funding_tx(self) -> Optional[Transaction]:
        funding_txid = self.funding_outpoint.txid
        return self.lnworker.wallet.db.get_transaction(funding_txid)

    @abstractmethod
    def get_sweep_address(self) -> str:
        """Returns a wallet address we can use to sweep coins to.
        It could be something static to the channel (fixed for its lifecycle),
        or it might just ask the wallet now for an unused address.
        """
        pass

    def get_state_for_GUI(self) -> str:
        cs = self.get_state()
        if cs <= ChannelState.OPEN and self.unconfirmed_closing_txid:
            return 'FORCE-CLOSING'
        return cs.name

    @abstractmethod
    def get_oldest_unrevoked_ctn(self, subject: HTLCOwner) -> int:
        pass

    @abstractmethod
    def included_htlcs(self, subject: HTLCOwner, direction: Direction, ctn: int | None = None) -> Sequence[UpdateAddHtlc]:
        pass

    @abstractmethod
    def funding_txn_minimum_depth(self) -> int:
        pass

    @abstractmethod
    def balance(self, whose: HTLCOwner, *, ctx_owner=HTLCOwner.LOCAL, ctn: int | None = None) -> int:
        """This balance (in msat) only considers HTLCs that have been settled by ctn.
        It disregards reserve, fees, and pending HTLCs (in both directions).
        """
        pass

    @abstractmethod
    def balance_minus_outgoing_htlcs(self, whose: HTLCOwner, *,
                                     ctx_owner: HTLCOwner = HTLCOwner.LOCAL,
                                     ctn: int | None = None) -> int:
        """This balance (in msat), which includes the value of
        pending outgoing HTLCs, is used in the UI.
        """
        pass

    @abstractmethod
    def is_frozen_for_sending(self) -> bool:
        """Whether the user has marked this channel as frozen for sending.
        Frozen channels are not supposed to be used for new outgoing payments.
        (note that payment-forwarding ignores this option)
        """
        pass

    @abstractmethod
    def is_frozen_for_receiving(self) -> bool:
        """Whether the user has marked this channel as frozen for receiving.
        Frozen channels are not supposed to be used for new incoming payments.
        (note that payment-forwarding ignores this option)
        """
        pass

    @abstractmethod
    def get_local_pubkey(self) -> bytes:
        """Returns our node ID."""
        pass

    @abstractmethod
    def get_capacity(self) -> Optional[int]:
        """Returns channel capacity in satoshis, or None if unknown."""
        pass

    @abstractmethod
    def can_be_deleted(self) -> bool:
        pass

    @abstractmethod
    def has_funding_timed_out(self) -> bool:
        pass

    @abstractmethod
    def get_wallet_addresses_channel_might_want_reserved(self) -> Sequence[str]:
        """Returns a list of addrs that the wallet should not use, to avoid address-reuse.
        Typically, these addresses are wallet.is_mine, but that is not guaranteed,
        in which case the wallet can just ignore those.
        """
        pass

    def has_anchors(self) -> bool:
        pass


def sweep_cost_at_floor(chan: AbstractChannel, info: SweepInfo) -> Tuple[int, int]:
    """(what is there to take, the fee of taking it at FEERATE_DEFAULT_RELAY), in sat, for one input swept alone.

    A first-stage tx of ours has its own output (txout). TxBatch.is_dust never refuses it, but what it brings has to be
    swept once more, by the script of to_local: that output is what counts."""
    if info.txout is None:
        value = info.txin.value_sats()
        witness = info.txin.make_witness(71 * b'\x00')
    else:
        value = info.txout.value
        script = lnutil.make_commitment_output_to_local_witness_script(  # only its size matters
            bytes(33), chan.config[REMOTE].to_self_delay, bytes(33))
        witness = construct_witness([71 * b'\x00', 0, script])
    size = 84 + len(witness) // 4  # as TxBatch.is_dust: no batching, to p2wpkh
    return value, FeePolicy(f'feerate:{FEERATE_DEFAULT_RELAY}').estimate_fee(size)


def sweep_is_dust_at_floor(chan: AbstractChannel, info: SweepInfo) -> bool:
    """Platurum (BR-322, BR-764): whether the output is not worth its sweep even at the lowest rate, so that there is
    nothing to wait for. The inequality of TxBatch.is_dust, at FEERATE_DEFAULT_RELAY: dynamic fee policies do not go lower.
    Neither the fee setting of the person nor the relay fee that the server names matters: both can change, and the server
    can lie."""
    value, fee = sweep_cost_at_floor(chan, info)
    return value - fee <= dust_threshold()


@dataclasses.dataclass(frozen=True)
class _JusticeView:
    """Platurum (BR-297, plan v1 P1): what sweep_their_ctx_justice reads of a channel — the two configs and the keys —
    with the node's delayed basepoint from the saved state in a copy of the remote config"""
    config: dict
    keys: ChannelKeys


class ChannelBackup(AbstractChannel):
    """
    * v0: added in first LN release, 4.0
      - can be either for a pre-SRK (legacy) channel or an SRK channel
    * v1: added in 4.4.6 (#8536), to fix sweeping local fclose
      - implies SRK channel
    * v2: added together with anchor chans, in 4.6
      - can be either for an SRK or an anchors chan
    * v3: added in 4.8.2 (#10852), to fix anchor chan to_remote sweep
      - can be either for an SRK or an anchor chan

    Channel types:
    * legacy (pre-SRK):
      - pre-SRK channels could only be opened strictly before first LN release
      - pre-SRK support was removed in 4.3.1
      - payment_basepoint was derived from backup (removed in #10852)
    * static_remotekey:
      - to_remote sweep not necessary due to wallet address
    * anchors:
      - sweep to_remote with local_payment_basepoint if it is a private key,
        otherwise by deriving the key from the funding pubkeys (requires deterministic lightning)

    current capabilities:
      - detect force close
      - request force close
      - sweep my ctx to_local, and the second-stage htlc txs that another copy of the wallet has published for it
      - sweep their ctx to_remote (anchor channels, with srk it is a wallet address)
    """

    def __init__(self, cb: ChannelBackupStorage, *, lnworker: 'LNWallet'):
        self.name = None
        self.cb = cb
        self.is_imported = isinstance(self.cb, ImportedChannelBackupStorage)
        self.storage = {} # dummy storage
        self._state = ChannelState.OPENING
        self.node_id = cb.node_id if self.is_imported else cb.node_id_prefix
        self.channel_id = cb.channel_id()
        self.funding_outpoint = cb.funding_outpoint()
        self.lnworker = lnworker
        self.short_channel_id = None
        Logger.__init__(self)
        self.config = {}
        if self.is_imported:
            assert isinstance(cb, ImportedChannelBackupStorage)
            self.init_config(cb)
        self.unconfirmed_closing_txid = None # not a state, only for GUI

    def init_config(self, cb: ImportedChannelBackupStorage):
        payment_basepoint = cb.local_payment_basepoint
        payment_basepoint_privkey = None
        if payment_basepoint and len(payment_basepoint) == 32:
            # v3+ backups of anchor channels carry the privkey, so that non-deterministic
            # LNWallets can recover their to_remote outputs
            assert cb.channel_type & ChannelType.OPTION_ANCHORS
            payment_basepoint, payment_basepoint_privkey = None, payment_basepoint
        self.keys = ChannelKeys.from_seed(
            cb.channel_seed,
            multisig_privkey=cb.multisig_funding_privkey,
            payment_basepoint_privkey=payment_basepoint_privkey,
        )
        self.config[LOCAL] = ChannelConfig.for_us(
            keys=self.keys,
            to_self_delay=cb.local_delay,
            channel_type=cb.channel_type,
            payment_basepoint=payment_basepoint,
            # dummy values
            dust_limit_sat=None,
            max_htlc_value_in_flight_msat=None,
            max_accepted_htlcs=None,
            initial_msat=None,
            reserve_sat=None,
            htlc_minimum_msat=1,
            upfront_shutdown_script='',
            announcement_node_sig=b'',
            announcement_bitcoin_sig=b'',
        )
        self.config[REMOTE] = ChannelConfig(
            # payment_basepoint needed to deobfuscate ctn in our_ctx
            payment_basepoint=OnlyPubkeyKeypair(cb.remote_payment_pubkey),
            # revocation_basepoint is used to claim to_local in our ctx
            revocation_basepoint=OnlyPubkeyKeypair(cb.remote_revocation_pubkey),
            to_self_delay=cb.remote_delay,
            # dummy values
            multisig_key=OnlyPubkeyKeypair(None),
            htlc_basepoint=OnlyPubkeyKeypair(None),
            delayed_basepoint=OnlyPubkeyKeypair(None),
            dust_limit_sat=None,
            max_htlc_value_in_flight_msat=None,
            max_accepted_htlcs=None,
            initial_msat = None,
            reserve_sat = None,
            htlc_minimum_msat=None,
            current_commitment_signature=None,
            current_htlc_signatures=b'',
            current_per_commitment_point=None,
            next_per_commitment_point=None,
            upfront_shutdown_script='',
            announcement_node_sig=b'',
            announcement_bitcoin_sig=b'',
        )

    def can_sweep_their_ctx_to_remote(self) -> bool:
        cb = self.cb
        if not isinstance(cb, ImportedChannelBackupStorage):
            return True  # on-chain backups only exist for deterministic wallets
        v = cb.backup_version
        if v >= 3:
            return True  # v3+ backups contain the payment_basepoint secret needed for the to_remote sweep
        elif v == 2:
            # pre-v3: only sweepable if we still have the LN keys that created this backup
            return (not self.has_anchors()) or cb.privkey == self.lnworker.node_keypair.privkey
        # srk backups can sweep to_remote (but to_local was broken in v0), legacy channels are not considered
        assert not self.has_anchors()
        return True

    def can_be_deleted(self):
        # Platurum (BR-270, track state-restore, plan v4 D2 = M7): not while our commitment from the saved state is
        # published and the channel is not REDEEMED — deleting the backup would drop its watcher and lock our to_local.
        # BR-322, BR-763, BR-770: nor while something of ours is left on the chain, whoever has closed the channel.
        # REDEEMED is asked first: the auto-removal of a redeemed backup never meets the refusal
        if self.is_imported and not self.is_redeemed() and (
                self._saved_state_published() or self._is_something_left_to_sweep()):
            return False
        return self.is_imported or self.is_redeemed()

    def _is_something_left_to_sweep(self) -> bool:
        """Platurum (BR-770): the funding is spent (mempool or block), and an output of ours that is worth its sweep has no
        mined spender: see outputs_still_to_sweep. Reads the wallet's own history only: if the close is not in it, there is
        nothing to wait for (the funding of a copy might never come).
        An error allows the deletion, else a broken copy could never be deleted; but not if the funding tx is missing: then
        the history is not complete yet. A server can cause one: the txid does not cover the witness, and a closing tx that it
        has sent without the witness cannot be parsed. (it could as well hide the closing tx)"""
        try:
            adb = self.lnworker.wallet.adb
            ctx_txid = adb.get_spender(self.funding_outpoint.to_str())
            ctx = adb.db.get_transaction(ctx_txid) if ctx_txid else None
            if ctx is None:
                return False
            # to_remote last: an error there must not hide the others
            for make_infos in (self.create_sweeptxs_for_our_ctx, self._justice_sweeptxs, self.create_sweeptxs_for_their_ctx):
                if any(True for _info in self.outputs_still_to_sweep(ctx, make_infos(ctx) or {})):
                    return True
            return False
        except Exception as e:
            self.logger.info(f'no check of what is left after the close: {type(e).__name__}')
            return self.get_funding_tx() is None

    def _justice_sweeptxs(self, ctx: Transaction) -> Dict[str, MaybeSweepInfo]:
        found = self.revoked_ctx_sweep(ctx)
        return dict([found]) if found else {}

    def _saved_state_published(self) -> bool:
        try:
            entry = self.lnworker.db.get_dict('imported_channel_states').get(self.channel_id.hex()) or {}
            return (entry.get('published') or {}).get('state') in ('signed', 'sent', 'not_accepted')
        except Exception:
            return False

    def can_close_from_saved_state(self) -> bool:
        """Platurum (BR-270, plan v4 D3): the local guards pass (no network, no re-read): the window's facts"""
        return self.lnworker.check_close_from_saved_state(self.channel_id).refusal is None

    def has_funding_timed_out(self):
        return False

    def get_capacity(self):
        lnwatcher = self.lnworker.lnwatcher
        if lnwatcher:
            # fixme: we should probably not call that method here
            return lnwatcher.adb.get_tx_delta(self.funding_outpoint.txid, self.cb.funding_address)
        return None

    def is_backup(self):
        return True

    def create_sweeptxs_for_their_ctx(self, ctx):
        funding_tx = self.get_funding_tx()
        assert funding_tx or self.is_imported  # an imported backup has the keys that others derive from the funding tx
        txs = sweep_their_ctx_to_remote_backup(chan=self, ctx=ctx, funding_tx=funding_tx)
        if self._has_keys_for_our_ctx() and the_two_sides_share_a_key(self):
            # Platurum: an output with the script of our own to_local, whosever commitment it is. (justice goes over it)
            txs = {**sweep_output_with_our_to_local_script(chan=self, ctx=ctx), **(txs or {})}
        # Platurum (BR-297, track state-justice, plan v1 D1 + check E1): today's result first and whatever justice does;
        # a revoked commitment of the node adds the sweep of its to_local with the secret from the saved state
        justice = self.revoked_ctx_sweep(ctx)
        if justice is not None:
            txs = dict(txs or {})
            txs[justice[0]] = justice[1]
        return txs

    def revoked_ctx_sweep(self, ctx: Transaction) -> Optional[Tuple[str, SweepInfo]]:
        """Platurum (BR-297, plan v1 D1): (prevout, SweepInfo 'to_local_for_revoked_ctx') when `ctx` is a commitment of the
        node that the channel's saved state shows revoked, else None. The record with the smallest revocation_index (any
        kind, the verdict ignored) gives the secret of the ctx's number; sweep_their_ctx_justice (unchanged) builds the
        input only when the to_local address made from our revocation key, that secret and the record's delayed basepoint
        is an output of `ctx` — so nothing is ever built for a wrong secret, a forged basepoint, the node's latest ctx or
        any other tx. Builds, never signs or broadcasts. Never raises (check E1); never logs a record or a secret — an
        unexpected exception logs its type name only, the normal «not revoked» (UnableToDeriveSecret) nothing.
        The shared config is not written: the record's delayed basepoint goes into a copy (plan v1 P1)."""
        if not self.is_imported or self.config[LOCAL].payment_basepoint.pubkey is None:
            return None  # v0 backups miss payment_basepoint: no ctn (see create_sweeptxs_for_our_ctx)
        try:
            rec = self.lnworker.saved_state_justice_record(self.channel_id)
            if rec is None:
                return None
            ctn = lnutil.extract_ctn_from_tx_and_chan(ctx, self)
            store = RevocationStore({'index': rec.revocation_index,
                                     'buckets': {int(b): lnutil.ShachainElement(bytes(secret), int(index))
                                                 for b, secret, index in rec.revocation_buckets}})
            secret = store.get_secret(ctn)  # upstream #11334: by ctn (was retrieve_secret(START_INDEX - ctn))
            remote = dataclasses.replace(self.config[REMOTE],
                                         delayed_basepoint=OnlyPubkeyKeypair(rec.remote_delayed_basepoint))
            view = _JusticeView(config={LOCAL: self.config[LOCAL], REMOTE: remote}, keys=self.keys)
            txin = sweep_their_ctx_justice(view, ctx, secret)
        except lnutil.UnableToDeriveSecret:
            return None  # the ctn is not revoked by the record (the node's latest, our own ctx, a co-op close): every pass
        except Exception as e:
            # a broken record or a bug of the path: the type only — never a value, a key, a secret or a txid (review A4)
            self.logger.info(f'saved state: no justice sweep: {type(e).__name__}')
            return None
        if txin is None:
            return None
        return txin.prevout.to_str(), SweepInfo(
            name='to_local_for_revoked_ctx',
            our_cltv_abs=None,
            txin=txin,
            txout=None,
            # upstream #11163 (SweepInfo.can_be_batched -> can_be_contested, meaning inverted): the node can spend this
            # output too (its to_local after the delay), as lnsweep's own to_local_for_revoked_ctx says
            can_be_contested=True,
            dust_override=False,
        )

    def _has_keys_for_our_ctx(self) -> bool:
        return self.is_imported and self.config[LOCAL].payment_basepoint.pubkey is not None

    def create_sweeptxs_for_our_ctx(self, ctx):
        if self._has_keys_for_our_ctx():
            return sweep_our_ctx(chan=self, ctx=ctx)  # v0 backups miss payment_basepoint (see #8536/1a46460)
        else:
            return {}

    def maybe_sweep_htlcs(self, ctx: Transaction, htlc_tx: Transaction) -> Dict[str, MaybeSweepInfo]:
        """Platurum (BR-763): the second stage that another copy of our wallet has published for our ctx"""
        if not self._has_keys_for_our_ctx():
            return {}
        return sweep_our_htlctx(self, ctx, htlc_tx)

    def extract_preimage_from_htlc_txin(self, txin: TxInput, *, is_deeply_mined: bool) -> None:
        return None

    def get_funding_address(self):
        return self.cb.funding_address

    def is_initiator(self):
        return self.cb.is_initiator

    def is_public(self):
        return False

    def get_oldest_unrevoked_ctn(self, who):
        return -1

    def included_htlcs(self, subject, direction, ctn=None):
        return []

    def funding_txn_minimum_depth(self):
        return 1

    def is_funding_tx_mined(self, funding_height):
        return funding_height.conf > 1

    def balance_minus_outgoing_htlcs(self, whose: HTLCOwner, *, ctx_owner: HTLCOwner = HTLCOwner.LOCAL, ctn: int | None = None):
        return 0

    def balance(self, whose: HTLCOwner, *, ctx_owner=HTLCOwner.LOCAL, ctn: int | None = None) -> int:
        return 0

    def is_frozen_for_sending(self) -> bool:
        return False

    def is_frozen_for_receiving(self) -> bool:
        return False

    def get_sweep_address(self) -> str:
        return self.lnworker.wallet.get_new_sweep_address()

    def has_anchors(self) -> Optional[bool]:
        if isinstance(self.cb, ImportedChannelBackupStorage):
            return bool(self.cb.channel_type & ChannelType.OPTION_ANCHORS)
        return None

    def is_zeroconf(self) -> bool:
        return False

    def remove_zeroconf_flag(self) -> None:
        pass

    def get_local_pubkey(self) -> bytes:
        cb = self.cb
        assert isinstance(cb, ChannelBackupStorage)
        if isinstance(cb, ImportedChannelBackupStorage):
            return ecc.ECPrivkey(cb.privkey).get_public_key_bytes(compressed=True)
        if isinstance(cb, OnchainChannelBackupStorage):
            return self.lnworker.node_keypair.pubkey
        raise NotImplementedError(f"unexpected cb type: {type(cb)}")

    def get_close_options(self) -> Sequence[ChanCloseOption]:
        ret = []
        if self.get_state() == ChannelState.FUNDED and self.can_sweep_their_ctx_to_remote():
            ret.append(ChanCloseOption.REQUEST_REMOTE_FCLOSE)
        return ret

    def get_wallet_addresses_channel_might_want_reserved(self) -> Sequence[str]:
        if self.is_imported:
            # For v1+ imported cbs, we have the local_payment_basepoint, which is
            # directly used as p2wpkh() of static_remotekey channels.
            # (for v0 imported cbs, it is missing, so we have no address to reserve)
            our_payment_pubkey = self.config[LOCAL].payment_basepoint.pubkey
            if our_payment_pubkey is None:
                return []
            to_remote_address = make_commitment_output_to_remote_address(our_payment_pubkey, has_anchors=self.has_anchors())
            return [to_remote_address]
        else:  # on-chain backup
            return []


class Channel(AbstractChannel):
    # note: try to avoid naming ctns/ctxs/etc as "current" and "pending".
    #       they are ambiguous. Use "oldest_unrevoked" or "latest" or "next".
    #       TODO enforce this ^

    # our forwarding parameters for forwarding HTLCs through this channel
    forwarding_cltv_delta = 144
    forwarding_fee_base_msat = 1000
    forwarding_fee_proportional_millionths = 1

    def __repr__(self):
        return "Channel(%s)"%self.get_id_for_log()

    def __init__(
        self,
        state: 'StoredDict | dict', *,
        name=None,
        lnworker: 'LNWallet',
        initial_feerate=None,
        jit_opening_fee: Optional[int] = None,
    ):
        self.jit_opening_fee = jit_opening_fee
        self.name = name
        self.channel_id = bfh(state["channel_id"])
        self.short_channel_id = ShortChannelID.normalize(state["short_channel_id"])
        Logger.__init__(self)  # should be after short_channel_id is set
        self.lnworker = lnworker
        self.storage = state
        self.db_lock = threading.RLock() if type(self.storage) is dict else self.storage.lock
        assert self.db_lock
        self.config = {}
        self.config[LOCAL] = state["local_config"]
        self.config[REMOTE] = state["remote_config"]
        self.keys = ChannelKeys.from_seed(
            bfh(state["channel_seed"]), multisig_privkey=bfh(state["multisig_privkey"]))
        self.keys.check_against_config(self.config[LOCAL])
        self.constraints = state["constraints"]  # type: ChannelConstraints
        self.funding_outpoint = state["funding_outpoint"]
        self.node_id = bfh(state["node_id"])
        self.onion_keys = state['onion_keys']  # type: Dict[int, bytes]
        self.data_loss_protect_remote_pcp = state['data_loss_protect_remote_pcp']
        self.hm = HTLCManager(log=state['log'], initiator = LOCAL if self.constraints.is_initiator else REMOTE, initial_feerate=initial_feerate, lock=self.db_lock)
        self.unfulfilled_htlcs = state["unfulfilled_htlcs"]  # type: Dict[int, Optional[str]]
        # ^ htlc_id -> onion_packet_hex
        self._state = ChannelState[state['state']]
        self.peer_state = PeerState.DISCONNECTED
        self._outgoing_channel_update = None  # type: Optional[bytes]
        self.revocation_store = RevocationStore(state["revocation_store"])
        self._can_send_ctx_updates = True  # type: bool
        self._receive_fail_reasons = {}  # type: Dict[int, tuple[bytes | None, OnionRoutingFailure | None]]
        self.unconfirmed_closing_txid = None # not a state, only for GUI
        self.sent_channel_ready = False # no need to persist this, because channel_ready is re-sent in channel_reestablish
        # closing fee negotiation: (number of attempts that got as far as closing_signed,
        # unix timestamp of the end of the last one). not persisted.
        self.closing_negotiation_attempts = (0, 0.)  # type: Tuple[int, float]
        self.sent_announcement_signatures = False

    @property
    def funding_locked_received(self) -> bool:
        """Whether the peer has told us that the funding tx is locked."""
        return self.storage['funding_locked_received']

    @funding_locked_received.setter
    def funding_locked_received(self, b: bool) -> None:
        self.storage['funding_locked_received'] = b

    def get_payment_basepoint_privkey(self) -> bytes:
        """The privkey of our payment_basepoint. (only for anchor channels)

        It is not stored: it is derived from a static wallet secret and from the funding
        pubkey, which is a public nonce. (see derive_payment_basepoint)
        """
        assert self.has_anchors()
        keypair = derive_payment_basepoint(
            static_payment_secret=self.lnworker.static_payment_key.privkey,
            funding_pubkey=self.config[LOCAL].multisig_key.pubkey,
        )
        assert keypair.pubkey == self.config[LOCAL].payment_basepoint.pubkey
        return keypair.privkey

    def get_local_scid_alias(self, *, create_new_if_needed: bool = False) -> Optional[bytes]:
        """Get scid_alias to be used for *outgoing* HTLCs.
        (called local as we choose the value)
        """
        if alias := self.storage.get('local_scid_alias'):
            return bytes.fromhex(alias)
        elif create_new_if_needed:
            # deterministic, same secrecy level as wallet master pubkey
            wallet_fingerprint = bytes(self.lnworker.wallet.get_fingerprint(), "utf8")
            alias = sha256(wallet_fingerprint + self.channel_id)[0:8]
            self.storage['local_scid_alias'] = alias.hex()
            return alias
        return None

    def save_remote_scid_alias(self, alias: bytes):
        self.storage['alias'] = alias.hex()

    def get_remote_scid_alias(self) -> Optional[bytes]:
        """Get scid_alias to be used for *incoming* HTLCs.
        (called remote as the remote chooses the value)
        """
        alias = self.storage.get('alias')
        return bytes.fromhex(alias) if alias else None

    def get_scid_or_local_alias(self):
        return self.short_channel_id or self.get_local_scid_alias()

    def has_onchain_backup(self):
        return self.storage.get('has_onchain_backup', False)

    def can_be_deleted(self) -> bool:
        if self.has_funding_timed_out():
            return True
        return self.is_redeemed()

    def has_funding_timed_out(self):
        if self.is_initiator():
            return False
        # remote is the initiator/funder.
        if self.is_funded() and not self.is_zeroconf():
            return False
        if self.lnworker.network.blockchain().is_tip_stale() or not self.lnworker.wallet.is_up_to_date():
            return False
        init_height = self.storage.get('init_height', 0)
        init_timestamp = self.storage.get('init_timestamp', 0)
        age_blocks = self.lnworker.network.get_local_height() - init_height
        age_sec = now() - init_timestamp
        # some channels might not have init_height set so we check both time and block based timeouts
        return age_blocks > CHANNEL_OPENING_TIMEOUT_BLOCKS and age_sec > CHANNEL_OPENING_TIMEOUT_SEC

    def get_capacity(self):
        return self.constraints.capacity

    def is_public(self):
        return bool(self.constraints.flags & CF_ANNOUNCE_CHANNEL)

    def is_initiator(self):
        return self.constraints.is_initiator

    def is_active(self):
        return self.get_state() == ChannelState.OPEN and self.peer_state == PeerState.GOOD

    def funding_txn_minimum_depth(self):
        return self.constraints.funding_txn_minimum_depth

    def diagnostic_name(self):
        if self.name:
            return str(self.name)
        return super().diagnostic_name()

    def set_onion_key(self, key: int, value: bytes):
        self.onion_keys[key] = value

    def pop_onion_key(self, key: int) -> bytes:
        return self.onion_keys.pop(key)

    def set_data_loss_protect_remote_pcp(self, key, value):
        self.data_loss_protect_remote_pcp[key] = value

    def get_data_loss_protect_remote_pcp(self, key):
        return self.data_loss_protect_remote_pcp.get(key)

    def get_local_pubkey(self) -> bytes:
        return self.lnworker.node_keypair.pubkey

    def set_remote_update(self, payload: dict) -> None:
        """Save the ChannelUpdate message for the incoming direction of this channel.
        This message contains info we need to populate private route hints when
        creating invoices.
        """
        assert payload['short_channel_id'] in [self.short_channel_id, self.get_local_scid_alias()]
        from .channel_db import ChannelDB
        ChannelDB.verify_channel_update(payload, start_node=self.node_id)
        raw = payload['raw']
        self.storage['remote_update'] = raw.hex()

    def get_remote_update(self) -> Optional[bytes]:
        return bfh(self.storage.get('remote_update')) if self.storage.get('remote_update') else None

    def add_or_update_peer_addr(self, peer: LNPeerAddr) -> None:
        if 'peer_network_addresses' not in self.storage:
            self.storage['peer_network_addresses'] = {}
        self.storage['peer_network_addresses'][peer.net_addr_str()] = now()

    def get_peer_addresses(self) -> Iterator[LNPeerAddr]:
        # sort by timestamp: most recent first
        addrs = sorted(self.storage.get('peer_network_addresses', {}).items(),
                       key=lambda x: x[1], reverse=True)
        for net_addr_str, ts in addrs:
            net_addr = NetAddress.from_string(net_addr_str)
            yield LNPeerAddr(host=str(net_addr.host), port=net_addr.port, pubkey=self.node_id)

    def save_remote_peer_sent_error(self, original_error: bytes):
        # We save the original arbitrary text(/bytes) error, as received.
        # The length is only implicitly limited by the BOLT-08 max msg size.
        # Receiving an error usually results in the channel getting closed, so
        # there is likely no need to store multiple errors. We only store one, and overwrite.
        self.storage['remote_peer_sent_error'] = original_error.hex()

    def get_remote_peer_sent_error(self) -> Optional[str]:
        original_error = self.storage.get('remote_peer_sent_error')
        if not original_error:
            return None
        err_bytes = bytes.fromhex(original_error)
        safe_str = error_text_bytes_to_safe_str(err_bytes)   # note: truncates
        return safe_str

    def get_outgoing_gossip_channel_update(self, *, scid: ShortChannelID = None) -> bytes:
        """
        scid: to be put into the channel_update message instead of the real scid, as this might be an scid alias
        """
        if self._outgoing_channel_update is not None and scid is None:
            return self._outgoing_channel_update
        if scid is None:
            scid = self.short_channel_id
        sorted_node_ids = list(sorted([self.node_id, self.get_local_pubkey()]))
        channel_flags = b'\x00' if sorted_node_ids[0] == self.get_local_pubkey() else b'\x01'
        htlc_maximum_msat = min(self.config[REMOTE].max_htlc_value_in_flight_msat, 1000 * self.constraints.capacity)

        chan_upd = encode_msg(
            "channel_update",
            short_channel_id=scid,
            channel_flags=channel_flags,
            message_flags=b'\x01',
            cltv_expiry_delta=self.forwarding_cltv_delta,
            htlc_minimum_msat=self.config[REMOTE].htlc_minimum_msat,
            htlc_maximum_msat=htlc_maximum_msat,
            fee_base_msat=self.forwarding_fee_base_msat,
            fee_proportional_millionths=self.forwarding_fee_proportional_millionths,
            chain_hash=constants.net.rev_genesis_bytes(),
            timestamp=now(),
        )
        sighash = sha256d(chan_upd[2 + 64:])
        sig = ecc.ECPrivkey(self.lnworker.node_keypair.privkey).ecdsa_sign(sighash, sigencode=ecc.ecdsa_sig64_from_r_and_s)
        message_type, payload = decode_msg(chan_upd)
        payload['signature'] = sig
        chan_upd = encode_msg(message_type, **payload)

        self._outgoing_channel_update = chan_upd
        return chan_upd

    def construct_channel_announcement_without_sigs(self) -> Tuple[bytes, bool]:
        bitcoin_keys = [
            self.config[REMOTE].multisig_key.pubkey,
            self.config[LOCAL].multisig_key.pubkey]
        node_ids = [self.node_id, self.get_local_pubkey()]
        is_reverse = node_ids[0] > node_ids[1]
        if is_reverse:
            node_ids.reverse()
            bitcoin_keys.reverse()
        chan_ann = encode_msg(
            "channel_announcement",
            len=0,
            features=b'',
            chain_hash=constants.net.rev_genesis_bytes(),
            short_channel_id=self.short_channel_id,
            node_id_1=node_ids[0],
            node_id_2=node_ids[1],
            bitcoin_key_1=bitcoin_keys[0],
            bitcoin_key_2=bitcoin_keys[1],
        )
        return chan_ann, is_reverse

    def get_channel_announcement_hash(self):
        chan_ann, _ = self.construct_channel_announcement_without_sigs()
        return sha256d(chan_ann[256+2:])

    def is_static_remotekey_enabled(self) -> bool:
        channel_type = ChannelType(self.storage.get('channel_type'))
        return bool(channel_type & ChannelType.OPTION_STATIC_REMOTEKEY)

    def is_zeroconf(self) -> bool:
        channel_type = ChannelType(self.storage.get('channel_type'))
        return bool(channel_type & ChannelType.OPTION_ZEROCONF)

    def remove_zeroconf_flag(self) -> None:
        if not self.is_zeroconf():
            return
        channel_type = ChannelType(self.storage.get('channel_type'))
        self.storage['channel_type'] = channel_type & ~ChannelType.OPTION_ZEROCONF

    def get_sweep_address(self) -> str:
        # TODO: in case of unilateral close with pending HTLCs, this address will be reused
        if self.has_anchors():
            addr = self.lnworker.wallet.get_new_sweep_address()
        elif self.is_static_remotekey_enabled():
            our_payment_pubkey = self.config[LOCAL].payment_basepoint.pubkey
            addr = make_commitment_output_to_remote_address(our_payment_pubkey, has_anchors=self.has_anchors())
        assert self.lnworker.wallet.is_mine(addr)
        return addr

    def has_anchors(self) -> bool:
        channel_type = ChannelType(self.storage.get('channel_type'))
        return bool(channel_type & ChannelType.OPTION_ANCHORS)

    def get_wallet_addresses_channel_might_want_reserved(self) -> Sequence[str]:
        assert self.is_static_remotekey_enabled()
        our_payment_pubkey = self.config[LOCAL].payment_basepoint.pubkey
        to_remote_address = make_commitment_output_to_remote_address(our_payment_pubkey, has_anchors=self.has_anchors())
        return [to_remote_address]

    def get_feerate(self, subject: HTLCOwner, *, ctn: int) -> int:
        # returns feerate in sat/kw
        return self.hm.get_feerate(subject, ctn)

    def get_oldest_unrevoked_feerate(self, subject: HTLCOwner) -> int:
        return self.hm.get_feerate_in_oldest_unrevoked_ctx(subject)

    def get_latest_feerate(self, subject: HTLCOwner) -> int:
        return self.hm.get_feerate_in_latest_ctx(subject)

    def get_next_feerate(self, subject: HTLCOwner) -> int:
        return self.hm.get_feerate_in_next_ctx(subject)

    def get_payments(
        self, *,
        status: Optional[str] = None,
        direction: Optional[lnutil.Direction] = None,
    ) -> Mapping[bytes, List[HTLCWithStatus]]:
        out = defaultdict(list)
        for htlc_direction, htlc in self.hm.all_htlcs_ever():
            if direction is not None and htlc_direction != direction:
                continue
            htlc_proposer = LOCAL if htlc_direction is SENT else REMOTE
            # TODO maybe we should consider hm.is_htlc_irrevocably_removed_yet(),
            #      before we set status to failed/settled. Maybe not needed for settled,
            #      but definitely would be useful for "failed":
            #      after sending update_fail_htlc offchain, the htlc could still
            #      be claimed onchain using the preimage until it is also irrevocably removed.
            if self.hm.was_htlc_failed(htlc_id=htlc.htlc_id, htlc_proposer=htlc_proposer):
                _status = 'failed'
            elif self.hm.was_htlc_settled(htlc_id=htlc.htlc_id, htlc_proposer=htlc_proposer):
                _status = 'settled'
            else:
                _status = 'inflight'
            if status and status != _status:
                continue
            htlc_with_status = HTLCWithStatus(
                channel_id=self.channel_id, htlc=htlc, direction=htlc_direction, status=_status)
            out[htlc.payment_hash].append(htlc_with_status)
        return out

    def open_with_first_pcp(self, remote_pcp: bytes, remote_sig: bytes) -> None:
        with self.db_lock:
            self.config[REMOTE].current_per_commitment_point = remote_pcp
            self.config[REMOTE].next_per_commitment_point = None
            self.config[LOCAL].current_commitment_signature = remote_sig
            self.hm.channel_open_finished()
            self.peer_state = PeerState.GOOD

    def get_state_for_GUI(self):
        cs_name = super().get_state_for_GUI()
        if self.is_closed() or self.unconfirmed_closing_txid:
            return cs_name
        ps = self.peer_state
        if ps != PeerState.GOOD:
            return ps.name
        return cs_name

    def set_can_send_ctx_updates(self, b: bool) -> None:
        self._can_send_ctx_updates = b

    def can_progress_ctx(self) -> bool:
        """Whether chan is in a state that generally allows signing new commitments or revoking them."""
        if self.get_state() not in (ChannelState.OPEN, ChannelState.SHUTDOWN):
            return False
        if self.peer_state != PeerState.GOOD:
            return False
        return True

    def can_send_ctx_updates(self) -> bool:
        """Whether *we* can send update_* messages."""
        return self.can_progress_ctx() and self._can_send_ctx_updates

    def can_send_update_add_htlc(self) -> bool:
        """Whether *we* can send update_add_htlc."""
        return self.can_send_ctx_updates() and self.is_open()

    # Platurum (BR-328, track state-behind, plan v2 D2): a backup place read with this wallet's key K holds a NEWER state
    # of this channel than ours (a larger ctn, or a `final` at our ctn), so our latest commitment is known to be revoked.
    # The mark keeps the place's ctn; it is never deleted, it goes inert once our latest local ctn passes it (that needs
    # the node to accept our state, and an honest node accepts only an unrevoked one).
    BEHIND_KEY = 'platurum_behind'

    def is_behind(self) -> bool:
        mark = self.storage.get(self.BEHIND_KEY)
        if not mark:
            return False
        ctn = self.get_latest_ctn(LOCAL)
        return ctn < int(mark['ctn']) or (bool(mark['final']) and ctn <= int(mark['ctn']))

    def note_behind(self, ctn: int, final: bool) -> bool:
        """BR-328 (plan v2 D2): store the mark unless the stored one is at least as strong (never lowered); True when it
        changed. Called on the asyncio loop only (LNWallet.note_channels_behind)."""
        ctn, final = int(ctn), bool(final)
        old = self.storage.get(self.BEHIND_KEY)
        if old:
            o_ctn, o_final = int(old['ctn']), bool(old['final'])
            if o_ctn > ctn or (o_ctn == ctn and (o_final or not final)):
                return False
        self.storage[self.BEHIND_KEY] = {'ctn': ctn, 'final': final}
        return True

    def is_frozen_for_sending(self) -> bool:
        if self.lnworker.uses_trampoline() and not self.lnworker.is_trampoline_peer(self.node_id):
            return True
        return self.storage.get('frozen_for_sending', False)

    def set_frozen_for_sending(self, b: bool) -> None:
        self.storage['frozen_for_sending'] = bool(b)
        util.trigger_callback('channel', self.lnworker.wallet, self)

    def is_frozen_for_receiving(self) -> bool:
        return self.storage.get('frozen_for_receiving', False)

    def set_frozen_for_receiving(self, b: bool) -> None:
        self.storage['frozen_for_receiving'] = bool(b)
        util.trigger_callback('channel', self.lnworker.wallet, self)

    def _assert_can_add_htlc(self, *, htlc_proposer: HTLCOwner, amount_msat: int,
                             ignore_min_htlc_value: bool = False) -> None:
        """Raises PaymentFailure if the htlc_proposer cannot add this new HTLC.
        (this is relevant both for forwarding and endpoint)
        """
        htlc_receiver = htlc_proposer.inverted()
        # note: all these tests are about the *receiver's* *next* commitment transaction,
        #       and the constraints are the ones imposed by their config
        ctn = self.get_next_ctn(htlc_receiver)
        chan_config = self.config[htlc_receiver]
        if self.get_state() != ChannelState.OPEN:
            raise PaymentFailure(f"Channel not open. {self.get_state()!r}")
        if not self.can_progress_ctx():
            raise PaymentFailure(f"cannot update channel. {self.get_state()!r} {self.peer_state!r}")
        if htlc_proposer == LOCAL:
            if not self.can_send_update_add_htlc():
                raise PaymentFailure('Channel cannot add htlc')

        # check htlc raw value
        if not ignore_min_htlc_value:
            if amount_msat <= 0:
                raise PaymentFailure("HTLC value must be positive")
            if amount_msat < chan_config.htlc_minimum_msat:
                # todo: for incoming htlcs this could be handled more gracefully with `amount_below_minimum`
                raise PaymentFailure(f'HTLC value too small: {amount_msat} msat')

        if self.htlc_slots_left(htlc_proposer) == 0:
            raise PaymentFailure('Too many HTLCs already in channel')

        if amount_msat > self.remaining_max_inflight(htlc_receiver, strict=False):
            raise PaymentFailure(
                f'HTLC value sum (sum of pending htlcs plus new htlc) '
                f'would exceed max allowed: {chan_config.max_htlc_value_in_flight_msat/1000} sat')

        # check proposer can afford htlc
        max_can_send_msat = self.available_to_spend(htlc_proposer)
        if max_can_send_msat < amount_msat:
            raise PaymentFailure(f'Not enough balance. can send: {max_can_send_msat}, tried: {amount_msat}')

    def htlc_slots_left(self, htlc_proposer: HTLCOwner) -> int:
        # check "max_accepted_htlcs"
        htlc_receiver = htlc_proposer.inverted()
        ctn = self.get_next_ctn(htlc_receiver)
        chan_config = self.config[htlc_receiver]
        # If proposer is LOCAL we apply stricter checks as that is behaviour we can control.
        # This should lead to fewer disagreements (i.e. channels failing).
        strict = (htlc_proposer == LOCAL)
        if not strict:
            # this is the loose check BOLT-02 specifies:
            slots = chan_config.max_accepted_htlcs - len(self.hm.htlcs_by_direction(htlc_receiver, direction=RECEIVED, ctn=ctn))
        else:
            # however, c-lightning is a lot stricter, so extra checks:
            # https://github.com/ElementsProject/lightning/blob/4dcd4ca1556b13b6964a10040ba1d5ef82de4788/channeld/full_channel.c#L581
            max_concurrent_htlcs = min(
                self.config[htlc_proposer].max_accepted_htlcs,
                self.config[htlc_receiver].max_accepted_htlcs)
            slots = max_concurrent_htlcs - len(self.hm.htlcs(htlc_receiver, ctn=ctn))
        return max(slots, 0)

    def remaining_max_inflight(self, htlc_receiver: HTLCOwner, *, strict: bool) -> int:
        """
        Checks max_htlc_value_in_flight_msat
        strict = False -> how much we can accept according to BOLT2
        strict = True -> how much the remote will accept to send to us (Eclair has stricter rules)
        """
        ctn = self.get_next_ctn(htlc_receiver)
        current_htlc_sum = htlcsum(self.hm.htlcs_by_direction(htlc_receiver, direction=RECEIVED, ctn=ctn).values())
        max_inflight = self.config[htlc_receiver].max_htlc_value_in_flight_msat
        if strict and htlc_receiver == LOCAL:
            # in order to send, eclair applies both local and remote max values
            # https://github.com/ACINQ/eclair/blob/9b0c00a2a28d3ba6c7f3d01fbd2d8704ebbdc75d/eclair-core/src/main/scala/fr/acinq/eclair/channel/Commitments.scala#L503
            max_inflight = min(
                self.config[LOCAL].max_htlc_value_in_flight_msat,
                self.config[REMOTE].max_htlc_value_in_flight_msat
            )
        return max_inflight - current_htlc_sum

    def can_pay(self, amount_msat: int, *, check_frozen=False) -> bool:
        """Returns whether we can add an HTLC of given value."""
        if check_frozen and self.is_frozen_for_sending():
            return False
        try:
            self._assert_can_add_htlc(htlc_proposer=LOCAL, amount_msat=amount_msat)
        except PaymentFailure:
            return False
        return True

    def can_receive(self, amount_msat: int, *, check_frozen=False,
                    ignore_min_htlc_value: bool = False) -> bool:
        """Returns whether the remote can add an HTLC of given value."""
        if check_frozen and self.is_frozen_for_receiving():
            return False
        try:
            self._assert_can_add_htlc(
                htlc_proposer=REMOTE,
                amount_msat=amount_msat,
                ignore_min_htlc_value=ignore_min_htlc_value)
        except PaymentFailure:
            return False
        return True

    def should_try_to_reestablish_peer(self) -> bool:
        if self.peer_state != PeerState.DISCONNECTED:
            return False
        if self.should_request_force_close:
            return True
        return ChannelState.PREOPENING < self._state < ChannelState.CLOSING

    def get_funding_address(self):
        script = funding_output_script(self.config[LOCAL], self.config[REMOTE])
        return redeem_script_to_address('p2wsh', script)

    def add_htlc(self, htlc: UpdateAddHtlc) -> UpdateAddHtlc:
        """Adds a new LOCAL HTLC to the channel.
        Action must be initiated by LOCAL.
        """
        assert isinstance(htlc, UpdateAddHtlc)
        self._assert_can_add_htlc(htlc_proposer=LOCAL, amount_msat=htlc.amount_msat)
        if htlc.htlc_id is None:
            htlc = dataclasses.replace(htlc, htlc_id=self.hm.get_next_htlc_id(LOCAL))
        with self.db_lock:
            self.hm.send_htlc(htlc)
        self.logger.info("add_htlc")
        return htlc

    def receive_htlc(self, htlc: UpdateAddHtlc, onion_packet: bytes | None = None) -> UpdateAddHtlc:
        """Adds a new REMOTE HTLC to the channel.
        Action must be initiated by REMOTE.
        """
        assert isinstance(htlc, UpdateAddHtlc)
        try:
            self._assert_can_add_htlc(htlc_proposer=REMOTE, amount_msat=htlc.amount_msat)
        except PaymentFailure as e:
            raise RemoteMisbehaving(e) from e
        if htlc.htlc_id is None:  # used in unit tests
            htlc = dataclasses.replace(htlc, htlc_id=self.hm.get_next_htlc_id(REMOTE))
        with self.db_lock:
            self.hm.recv_htlc(htlc)
            if onion_packet:
                self.unfulfilled_htlcs[htlc.htlc_id] = onion_packet.hex()

        self.logger.info("receive_htlc")
        return htlc

    def sign_next_commitment(self) -> Tuple[bytes, Sequence[bytes]]:
        """Returns signatures for our next remote commitment tx.
        Action must be initiated by LOCAL.
        Finally, the next remote ctx becomes the latest remote ctx.
        """
        # TODO: when more channel types are supported, this method should depend on channel type
        next_remote_ctn = self.get_next_ctn(REMOTE)
        self.logger.info(f"sign_next_commitment. ctn={next_remote_ctn}")
        assert not self.is_closed(), self.get_state()

        pending_remote_commitment = self.get_next_commitment(REMOTE)
        sig_64 = sign_and_get_sig_string(pending_remote_commitment, self.keys.multisig_key)
        self.logger.debug(f"sign_next_commitment. {pending_remote_commitment.serialize()=}. {sig_64.hex()=}")

        their_remote_htlc_privkey_number = derive_privkey(
            int.from_bytes(self.keys.htlc_basepoint.privkey, 'big'),
            self.config[REMOTE].next_per_commitment_point)
        their_remote_htlc_privkey = their_remote_htlc_privkey_number.to_bytes(32, 'big')

        htlcsigs = []
        htlc_to_ctx_output_idx_map = map_htlcs_to_ctx_output_idxs(chan=self,
                                                                  ctx=pending_remote_commitment,
                                                                  pcp=self.config[REMOTE].next_per_commitment_point,
                                                                  subject=REMOTE,
                                                                  ctn=next_remote_ctn)
        for (direction, htlc), (ctx_output_idx, htlc_relative_idx) in htlc_to_ctx_output_idx_map.items():
            _script, htlc_tx = make_htlc_tx_with_open_channel(chan=self,
                                                              pcp=self.config[REMOTE].next_per_commitment_point,
                                                              subject=REMOTE,
                                                              ctn=next_remote_ctn,
                                                              htlc_direction=direction,
                                                              commit=pending_remote_commitment,
                                                              ctx_output_idx=ctx_output_idx,
                                                              htlc=htlc)
            if self.has_anchors():
                # we send a signature with the following sighash flags
                # for the peer to be able to replace inputs and outputs
                htlc_tx.inputs()[0].sighash = Sighash.ANYONECANPAY | Sighash.SINGLE
            sig = htlc_tx.sign_txin(0, their_remote_htlc_privkey)
            htlc_sig = ecc.ecdsa_sig64_from_der_sig(sig[:-1])
            htlcsigs.append((ctx_output_idx, htlc_sig))
        htlcsigs.sort()
        htlcsigs = [x[1] for x in htlcsigs]
        with self.db_lock:
            self.hm.send_ctx()
            self.config[REMOTE].current_commitment_signature = sig_64
            self.config[REMOTE].current_htlc_signatures = b''.join(htlcsigs)
        return sig_64, htlcsigs

    def receive_new_commitment(self, sig: bytes, htlc_sigs: Sequence[bytes]) -> None:
        """Processes signatures for our next local commitment tx, sent by the REMOTE.
        Action must be initiated by REMOTE.
        If all checks pass, the next local ctx becomes the latest local ctx.
        """
        # TODO in many failure cases below, we should "fail" the channel (force-close)
        # TODO: when more channel types are supported, this method should depend on channel type
        next_local_ctn = self.get_next_ctn(LOCAL)
        self.logger.info(f"receive_new_commitment. ctn={next_local_ctn}, len(htlc_sigs)={len(htlc_sigs)}")
        assert not self.is_closed(), self.get_state()

        assert len(htlc_sigs) == 0 or type(htlc_sigs[0]) is bytes

        pending_local_commitment = self.get_next_commitment(LOCAL)
        pre_hash = pending_local_commitment.serialize_preimage(0)
        msg_hash = sha256d(pre_hash)
        if not ECPubkey(self.config[REMOTE].multisig_key.pubkey).ecdsa_verify(sig, msg_hash):
            raise LNProtocolWarning(
                f'failed verifying signature for our updated commitment transaction. '
                f'sig={sig.hex()}. '
                f'msg_hash={msg_hash.hex()}. '
                f'pubkey={self.config[REMOTE].multisig_key.pubkey}. '
                f'ctx={pending_local_commitment.serialize()} '
            )

        htlc_sigs_string = b''.join(htlc_sigs)

        _secret, pcp = self.get_secret_and_point(subject=LOCAL, ctn=next_local_ctn)

        htlc_to_ctx_output_idx_map = map_htlcs_to_ctx_output_idxs(chan=self,
                                                                  ctx=pending_local_commitment,
                                                                  pcp=pcp,
                                                                  subject=LOCAL,
                                                                  ctn=next_local_ctn)
        if len(htlc_to_ctx_output_idx_map) != len(htlc_sigs):
            raise LNProtocolWarning(f'htlc sigs failure. recv {len(htlc_sigs)} sigs, expected {len(htlc_to_ctx_output_idx_map)}')
        for (direction, htlc), (ctx_output_idx, htlc_relative_idx) in htlc_to_ctx_output_idx_map.items():
            htlc_sig = htlc_sigs[htlc_relative_idx]
            self._verify_htlc_sig(htlc=htlc,
                                  htlc_sig=htlc_sig,
                                  htlc_direction=direction,
                                  pcp=pcp,
                                  ctx=pending_local_commitment,
                                  ctx_output_idx=ctx_output_idx,
                                  ctn=next_local_ctn)
        with self.db_lock:
            self.hm.recv_ctx()
            self.config[LOCAL].current_commitment_signature=sig
            self.config[LOCAL].current_htlc_signatures=htlc_sigs_string

    def _verify_htlc_sig(self, *, htlc: UpdateAddHtlc, htlc_sig: bytes, htlc_direction: Direction,
                         pcp: bytes, ctx: Transaction, ctx_output_idx: int, ctn: int) -> None:
        _script, htlc_tx = make_htlc_tx_with_open_channel(chan=self,
                                                          pcp=pcp,
                                                          subject=LOCAL,
                                                          ctn=ctn,
                                                          htlc_direction=htlc_direction,
                                                          commit=ctx,
                                                          ctx_output_idx=ctx_output_idx,
                                                          htlc=htlc)
        if self.has_anchors():
            # peer sent us a signature for our ctx using anchor sighash flags
            htlc_tx.inputs()[0].sighash = Sighash.ANYONECANPAY | Sighash.SINGLE
        pre_hash = htlc_tx.serialize_preimage(0)
        msg_hash = sha256d(pre_hash)
        remote_htlc_pubkey = derive_pubkey(self.config[REMOTE].htlc_basepoint.pubkey, pcp)
        if not ECPubkey(remote_htlc_pubkey).ecdsa_verify(htlc_sig, msg_hash):
            raise LNProtocolWarning(
                f'failed verifying HTLC signatures: {htlc=}, {htlc_direction=}. '
                f'htlc_tx={htlc_tx.serialize()}. '
                f'htlc_sig={htlc_sig.hex()}. '
                f'remote_htlc_pubkey={remote_htlc_pubkey.hex()}. '
                f'msg_hash={msg_hash.hex()}. '
                f'ctx={ctx.serialize()}. '
                f'ctx_output_idx={ctx_output_idx}. '
                f'ctn={ctn}. '
            )

    def has_htlc_sigs_for_ctx(self, ctx: Transaction) -> bool:
        """Whether the htlc signatures of the remote that we have are for ctx, a commitment tx of ours.
        note: they are for our latest ctx (see receive_new_commitment). ctx can be another one, even with the same ctn,
              if another copy of our wallet has published it.
        """
        if lnutil.extract_ctn_from_tx_and_chan(ctx, self) != self.get_latest_ctn(LOCAL):
            return False
        return ctx.txid() == self.get_latest_commitment(LOCAL).txid()

    def get_remote_htlc_sig_for_htlc(self, *, htlc_relative_idx: int) -> bytes:
        data = self.config[LOCAL].current_htlc_signatures
        htlc_sigs = list(chunks(data, 64))
        htlc_sig = htlc_sigs[htlc_relative_idx]
        remote_sighash = Sighash.ALL if not self.has_anchors() else Sighash.ANYONECANPAY | Sighash.SINGLE
        remote_htlc_sig = ecc.ecdsa_der_sig_from_ecdsa_sig64(htlc_sig) + Sighash.to_sigbytes(remote_sighash)
        return remote_htlc_sig

    def revoke_current_commitment(self):
        self.logger.info("revoke_current_commitment")
        assert not self.is_closed(), self.get_state()
        new_ctn = self.get_latest_ctn(LOCAL)
        new_ctx = self.get_latest_commitment(LOCAL)
        if not self.signature_fits(new_ctx):
            # this should never fail; as receive_new_commitment already did this test
            raise Exception("refusing to revoke as remote sig does not fit")
        last_secret, last_point = self.get_secret_and_point(LOCAL, new_ctn - 1)
        _cur_secret, cur_point = self.get_secret_and_point(LOCAL, new_ctn)
        next_secret, next_point = self.get_secret_and_point(LOCAL, new_ctn + 1)
        with self.db_lock:
            self.hm.send_rev()
            # new_ctn is now our oldest unrevoked ctn
            self.config[LOCAL].current_per_commitment_point = cur_point
            self.config[LOCAL].next_per_commitment_point = next_point
        return RevokeAndAck(last_secret, next_point)  # only used in unittests

    def receive_revocation(self, revocation: RevokeAndAck):
        self.logger.info("receive_revocation")
        assert not self.is_closed(), self.get_state()
        assert self.hm.is_revack_pending(REMOTE)
        assert self.revocation_store.last_ctn() == self.get_oldest_unrevoked_ctn(REMOTE) - 1
        new_ctn = self.get_latest_ctn(REMOTE)
        cur_point = self.config[REMOTE].current_per_commitment_point
        derived_point = ecc.ECPrivkey(revocation.per_commitment_secret).get_public_key_bytes(compressed=True)
        if cur_point != derived_point:
            raise Exception('revoked secret not for current point')
        with self.db_lock:
            self.revocation_store.add_next_entry(revocation.per_commitment_secret)
            ##### start applying fee/htlc changes
            self.hm.recv_rev()
            self.config[REMOTE].current_per_commitment_point=self.config[REMOTE].next_per_commitment_point
            self.config[REMOTE].next_per_commitment_point=revocation.next_per_commitment_point
        assert new_ctn == self.get_oldest_unrevoked_ctn(REMOTE)
        # lnworker callbacks
        # order matters, report fulfilled htlcs before failed ones so invoices get set PR_PAID before failures are handled
        sent = self.hm.sent_in_ctn(new_ctn)
        for htlc in sent:
            self.lnworker.htlc_fulfilled(self, htlc.payment_hash, htlc.htlc_id)
        failed = self.hm.failed_in_ctn(new_ctn)
        for htlc in failed:
            try:
                error_bytes, failure_message = self._receive_fail_reasons.pop(htlc.htlc_id)
            except KeyError:
                error_bytes, failure_message = None, None
            self.lnworker.htlc_failed(self, htlc.payment_hash, htlc.htlc_id, error_bytes, failure_message)

    def extract_preimage_from_htlc_txin(self, txin: TxInput, *, is_deeply_mined: bool) -> None:
        from . import lnutil
        from .crypto import ripemd
        from .transaction import match_script_against_template, script_GetOp
        from .lnonion import OnionRoutingFailure, OnionFailureCode
        witness = txin.witness_elements()
        witness_script = witness[-1]
        htlc_type = None  # type: Optional[Direction]  # dir compared to ctx
        script_ops = [x for x in script_GetOp(witness_script)]
        if match_script_against_template(witness_script, lnutil.WITNESS_TEMPLATE_OFFERED_HTLC, debug=False) \
           or match_script_against_template(witness_script, lnutil.WITNESS_TEMPLATE_OFFERED_HTLC_ANCHORS, debug=False):
            ripemd_payment_hash = script_ops[21][1]
            htlc_type = SENT
        elif match_script_against_template(witness_script, lnutil.WITNESS_TEMPLATE_RECEIVED_HTLC, debug=False) \
           or match_script_against_template(witness_script, lnutil.WITNESS_TEMPLATE_RECEIVED_HTLC_ANCHORS, debug=False):
            ripemd_payment_hash = script_ops[14][1]
            htlc_type = RECEIVED
        else:
            return
        assert htlc_type is not None
        # note: linear search of all active htlcs ultimately becomes quadratic as we get called for each htlc.
        #       This is okay as we set max_accepted_htlcs=30, which is low. (e.g.) LND sets 483 => this would be slow.
        found = {}
        for direction, htlc in itertools.chain(
                self.hm.get_htlcs_in_oldest_unrevoked_ctx(REMOTE),
                self.hm.get_htlcs_in_latest_ctx(REMOTE)):
            if ripemd(htlc.payment_hash) == ripemd_payment_hash:
                is_sent = direction == RECEIVED
                found[htlc.htlc_id] = (htlc, is_sent)
        for direction, htlc in itertools.chain(
                self.hm.get_htlcs_in_oldest_unrevoked_ctx(LOCAL),
                self.hm.get_htlcs_in_latest_ctx(LOCAL)):
            if ripemd(htlc.payment_hash) == ripemd_payment_hash:
                is_sent = direction == SENT
                found[htlc.htlc_id] = (htlc, is_sent)
        if not found:
            return
        # local "success": presigned-2nd-stage: "HTLC-Success" tx
        #     // received-htlc
        #     0 <remotehtlcsig> <localhtlcsig> <payment_preimage> <witness_script>
        # remote "success":
        #     // offered-htlc
        #     <remotehtlcsig> <payment_preimage> <witness_script>
        # local can "timeout": presigned-2nd-stage: "HTLC-Timeout" tx
        #     // offered-htlc
        #     0 <remotehtlcsig> <localhtlcsig> <> <witness_script>
        # remote can "timeout":
        #     // received-htlc
        #     <remotehtlcsig> <> <witness_script>
        # local/remote "revocation":
        #     // either offered-htlc OR received-htlc
        #     <revocation_sig> <revocationpubkey> <witness_script>
        preimage = None
        if htlc_type == RECEIVED and len(witness) == 5:
            # guess: received-htlc, local "success", presigned-2nd-stage
            if (maybe_preimage := witness[3]) and len(maybe_preimage) == 32 and (ripemd(sha256(maybe_preimage)) == ripemd_payment_hash):
                preimage = maybe_preimage
        elif htlc_type == SENT and len(witness) == 3:
            # guess: offered-htlc, remote "success"  (BUT could still be "revocation" at this point)
            if (maybe_preimage := witness[1]) and len(maybe_preimage) == 32 and (ripemd(sha256(maybe_preimage)) == ripemd_payment_hash):
                preimage = maybe_preimage

        # Mark the htlc as fulfilled or failed.
        # If we forwarded this, this ensures that the success/failure is propagated back on the incoming channel.
        # FIXME we only look at outgoing htlcs that have a corresponding output in the commitment tx,
        #       however we should also look at those that do not. E.g. a small value htlc might not create an output
        #       but we should still propagate back success or failure on the incoming link. And it is not just about
        #       small value htlcs: even a large htlc might not appear in the outgoing channel's ctx, e.g. maybe it was
        #       not committed yet - we should still make sure it gets removed on the incoming channel. (see #9631)
        if preimage:
            # preimage now extracted if there was one.  In case of htlc "timeout" or "revocation", preimage==None.
            assert ripemd(sha256(preimage)) == ripemd_payment_hash
            payment_hash = sha256(preimage)
            if self.lnworker.get_preimage(payment_hash) is None:
                self.logger.info(f"found preimage in witness of length {len(witness)}, for {payment_hash.hex()}")
                self.lnworker.save_preimage(payment_hash, preimage, mark_as_public=True)
            for htlc, is_sent in found.values():
                if is_sent:
                    self.lnworker.htlc_fulfilled(self, payment_hash, htlc.htlc_id)
        else:
            # htlc timeout or revocation tx
            if not is_deeply_mined:
                return
            is_revocation = len(witness) == 3 and ecc.ECPubkey.is_pubkey_bytes(witness[1])
            failure = OnionRoutingFailure(code=OnionFailureCode.PERMANENT_CHANNEL_FAILURE, data=b'')
            for htlc, is_sent in found.values():
                if is_sent:
                    self.logger.info(f'htlc {"revocation" if is_revocation else "timeout"} tx: failing htlc')
                    self.lnworker.htlc_failed(
                        self,
                        payment_hash=htlc.payment_hash,
                        htlc_id=htlc.htlc_id,
                        error_bytes=None,
                        failure_message=failure)

    def balance(self, whose: HTLCOwner, *, ctx_owner=HTLCOwner.LOCAL, ctn: int | None = None) -> int:
        assert type(whose) is HTLCOwner
        initial = self.config[whose].initial_msat
        return self.hm.get_balance_msat(whose=whose,
                                        ctx_owner=ctx_owner,
                                        ctn=ctn,
                                        initial_balance_msat=initial)

    def balance_minus_outgoing_htlcs(self, whose: HTLCOwner, *, ctx_owner: HTLCOwner = HTLCOwner.LOCAL,
                                     ctn: int | None = None) -> int:
        assert type(whose) is HTLCOwner
        if ctn is None:
            ctn = self.get_next_ctn(ctx_owner)
        committed_balance = self.balance(whose, ctx_owner=ctx_owner, ctn=ctn)
        direction = RECEIVED if whose != ctx_owner else SENT
        balance_in_htlcs = self.balance_tied_up_in_htlcs_by_direction(ctx_owner, ctn=ctn, direction=direction)
        return committed_balance - balance_in_htlcs

    def balance_tied_up_in_htlcs_by_direction(self, ctx_owner: HTLCOwner = LOCAL, *, ctn: int | None = None,
                                              direction: Direction):
        # in msat
        if ctn is None:
            ctn = self.get_next_ctn(ctx_owner)
        return htlcsum(self.hm.htlcs_by_direction(ctx_owner, direction, ctn).values())

    def has_unsettled_htlcs(self) -> bool:
        """Whether there is any HTLC, offered by either party, that is not irrevocably removed yet."""
        return any(self.hm.get_all_not_irrevocably_removed_htlcs(htlc_proposer=proposer) for proposer in (LOCAL, REMOTE))

    def available_to_spend(self, subject: HTLCOwner) -> int:
        """The usable balance of 'subject' in msat, after taking reserve and fees (and anchors) into
        consideration. Note that fees (and hence the result) fluctuate even without user interaction.
        """
        assert type(subject) is HTLCOwner
        sender = subject
        receiver = subject.inverted()
        initiator = LOCAL if self.constraints.is_initiator else REMOTE  # the initiator/funder pays on-chain fees

        def consider_ctx(*, ctx_owner: HTLCOwner, is_htlc_dust: bool) -> int:
            ctn = self.get_next_ctn(ctx_owner)
            sender_balance_msat = self.balance_minus_outgoing_htlcs(whose=sender, ctx_owner=ctx_owner, ctn=ctn)
            receiver_balance_msat = self.balance_minus_outgoing_htlcs(whose=receiver, ctx_owner=ctx_owner, ctn=ctn)
            sender_reserve_msat = self.config[receiver].reserve_sat * 1000
            receiver_reserve_msat = self.config[sender].reserve_sat * 1000
            num_htlcs_in_ctx = len(self.included_htlcs(ctx_owner, SENT, ctn=ctn) + self.included_htlcs(ctx_owner, RECEIVED, ctn=ctn))
            feerate = self.get_feerate(ctx_owner, ctn=ctn)
            ctx_fees_msat = calc_fees_for_commitment_tx(
                num_htlcs=num_htlcs_in_ctx,
                feerate=feerate,
                is_local_initiator=self.constraints.is_initiator,
                round_to_sat=False,
                has_anchors=self.has_anchors()
            )
            htlc_fee_msat = fee_for_htlc_output(feerate=feerate)
            htlc_trim_func = received_htlc_trim_threshold_sat if ctx_owner == receiver else offered_htlc_trim_threshold_sat
            htlc_trim_threshold_msat = htlc_trim_func(dust_limit_sat=self.config[ctx_owner].dust_limit_sat, feerate=feerate, has_anchors=self.has_anchors()) * 1000

            # the sender cannot spend below its reserve
            max_send_msat = sender_balance_msat - sender_reserve_msat

            # reserve a fee spike buffer
            # see https://github.com/lightningnetwork/lightning-rfc/pull/740
            if sender == initiator == LOCAL:
                fee_spike_buffer = calc_fees_for_commitment_tx(
                    num_htlcs=num_htlcs_in_ctx + int(not is_htlc_dust) + 1,
                    feerate=2 * feerate,
                    is_local_initiator=self.constraints.is_initiator,
                    round_to_sat=False,
                    has_anchors=self.has_anchors())[sender]
                max_send_msat -= fee_spike_buffer
            # we can't enforce the fee spike buffer on the remote party
            elif sender == initiator == REMOTE:
                max_send_msat -= ctx_fees_msat[sender]

            # initiator pays for anchor outputs
            if sender == initiator and self.has_anchors():
                max_send_msat -= 2 * FIXED_ANCHOR_SAT * 1000

            # handle the transaction fees for the HTLC transaction
            if is_htlc_dust:
                # nobody pays additional HTLC transaction fees
                return min(max_send_msat, htlc_trim_threshold_msat - 1)
            else:
                # somebody has to pay for the additional HTLC transaction fees
                if sender == initiator:
                    return max_send_msat - htlc_fee_msat
                else:
                    # check if the receiver can afford to pay for the HTLC transaction fees
                    new_receiver_balance = receiver_balance_msat - receiver_reserve_msat - ctx_fees_msat[receiver] - htlc_fee_msat
                    if self.has_anchors():
                        new_receiver_balance -= 2 * FIXED_ANCHOR_SAT * 1000
                    if new_receiver_balance < 0:
                        return 0
                    return max_send_msat

        max_send_msat = min(
            max(
                consider_ctx(ctx_owner=receiver, is_htlc_dust=True),
                consider_ctx(ctx_owner=receiver, is_htlc_dust=False),
            ),
            max(
                consider_ctx(ctx_owner=sender, is_htlc_dust=True),
                consider_ctx(ctx_owner=sender, is_htlc_dust=False),
            ),
        )

        max_send_msat = min(max_send_msat, self.remaining_max_inflight(receiver, strict=True))
        if self.htlc_slots_left(sender) == 0:
            max_send_msat = 0

        max_send_msat = max(max_send_msat, 0)
        return max_send_msat


    def included_htlcs(self, subject: HTLCOwner, direction: Direction, ctn: int | None = None, *,
                       feerate: int | None = None) -> List[UpdateAddHtlc]:
        """Returns list of non-dust HTLCs for subject's commitment tx at ctn,
        filtered by direction (of HTLCs).
        """
        assert type(subject) is HTLCOwner
        assert type(direction) is Direction
        if ctn is None:
            ctn = self.get_oldest_unrevoked_ctn(subject)
        if feerate is None:
            feerate = self.get_feerate(subject, ctn=ctn)
        conf = self.config[subject]
        if direction == RECEIVED:
            threshold_sat = received_htlc_trim_threshold_sat(dust_limit_sat=conf.dust_limit_sat, feerate=feerate, has_anchors=self.has_anchors())
        else:
            threshold_sat = offered_htlc_trim_threshold_sat(dust_limit_sat=conf.dust_limit_sat, feerate=feerate, has_anchors=self.has_anchors())
        htlcs = self.hm.htlcs_by_direction(subject, direction, ctn=ctn).values()
        return list(filter(lambda htlc: htlc.amount_msat // 1000 >= threshold_sat, htlcs))

    def get_secret_and_point(self, subject: HTLCOwner, ctn: int) -> Tuple[Optional[bytes], bytes]:
        assert type(subject) is HTLCOwner
        assert ctn >= 0, ctn
        offset = ctn - self.get_oldest_unrevoked_ctn(subject)
        if subject == REMOTE:
            if offset > 1:
                raise RemoteCtnTooFarInFuture(f"offset: {offset}")
            conf = self.config[REMOTE]
            if offset == 1:
                secret = None
                point = conf.next_per_commitment_point
            elif offset == 0:
                secret = None
                point = conf.current_per_commitment_point
            else:
                secret = self.revocation_store.get_secret(ctn)
                point = secret_to_pubkey(int.from_bytes(secret, 'big'))
        else:
            secret = self.keys.per_commitment_secret(ctn)
            point = secret_to_pubkey(int.from_bytes(secret, 'big'))
        return secret, point

    def get_commitment(self, subject: HTLCOwner, *, ctn: int) -> PartialTransaction:
        _secret, point = self.get_secret_and_point(subject, ctn)
        return self.make_commitment(subject, point, ctn)

    def get_next_commitment(self, subject: HTLCOwner) -> PartialTransaction:
        ctn = self.get_next_ctn(subject)
        return self.get_commitment(subject, ctn=ctn)

    def get_latest_commitment(self, subject: HTLCOwner) -> PartialTransaction:
        ctn = self.get_latest_ctn(subject)
        return self.get_commitment(subject, ctn=ctn)

    def get_oldest_unrevoked_commitment(self, subject: HTLCOwner) -> PartialTransaction:
        ctn = self.get_oldest_unrevoked_ctn(subject)
        return self.get_commitment(subject, ctn=ctn)

    def create_penalty_txs(
            self, ctn: int, feerates: Sequence[int], *, sweep_address: str,
    ) -> Tuple[str, List[Tuple[str, Dict[int, bytes]]]]:
        """Platurum (BR-135): the penalty transactions for the REVOKED commitment `ctn` of the remote, signed for
        each of `feerates` (sat/vbyte), for a background check that has no keys (electrum/channel_watch.py).

        Returns the txid of that commitment, and per output of it we can take (and per output of a second-stage
        HTLC transaction of it, if those are known in advance: not with anchors) its kind — 'to_local', 'htlc' or
        'htlc_2nd' — and the raw transaction per feerate. A feerate whose fee would leave less than dust is left out.
        The fee is the feerate times the size with a signature of 73 bytes, so the real feerate is never lower.
        """
        # upstream 4.9.0 (#11317) removed the watchtower and these two helpers with it: the sweep function lives on in
        # penalty_presign.py, the commitment is made as the removed get_secret_and_commitment made it
        from .penalty_presign import sweep_their_ctx_watchtower
        from .transaction import PartialTxOutput, PartialTransaction, check_scriptpubkey_template_and_dust
        from .bitcoin import opcodes
        if ctn >= self.get_oldest_unrevoked_ctn(REMOTE):
            raise Exception(f"ctn {ctn} of the remote is not revoked")
        secret, point = self.get_secret_and_point(REMOTE, ctn)
        ctx = self.make_commitment(REMOTE, point, ctn)
        ctx_txid = ctx.txid()
        outputs = []
        for txin in sweep_their_ctx_watchtower(self, ctx, secret):
            if txin.prevout.txid.hex() != ctx_txid:
                kind = 'htlc_2nd'
            elif txin.witness_script[0] == opcodes.OP_IF:
                kind = 'to_local'  # BOLT 3: the to_local script starts with OP_IF, those of HTLCs with OP_DUP
            else:
                kind = 'htlc'
            value = txin.value_sats()
            # the size does not depend on the amount: measure it once, with a signature of the largest size
            tx = PartialTransaction.from_io(
                [txin], [PartialTxOutput.from_address_and_value(sweep_address, value)], version=2)
            txin.witness = txin.make_witness(bytes(73))
            full = bytes.fromhex(tx.serialize_to_network())
            stripped = bytes.fromhex(tx.serialize_to_network(include_sigs=False, force_legacy=True))
            vsize = Transaction.virtual_size_from_weight(3 * len(stripped) + len(full))
            levels = {}  # type: Dict[int, bytes]
            for feerate in feerates:
                out_value = value - feerate * vsize
                output = PartialTxOutput.from_address_and_value(sweep_address, max(out_value, 0))
                try:
                    check_scriptpubkey_template_and_dust(output.scriptpubkey, out_value)
                except Exception:
                    continue
                tx = PartialTransaction.from_io([txin], [output], version=2)
                sig = tx.sign_txin(0, txin.privkey)
                txin.witness = txin.make_witness(sig)
                levels[feerate] = bytes.fromhex(tx.serialize_to_network())
            if levels:
                outputs.append((kind, levels))
        return ctx_txid, outputs

    def get_oldest_unrevoked_ctn(self, subject: HTLCOwner) -> int:
        return self.hm.ctn_oldest_unrevoked(subject)

    def get_latest_ctn(self, subject: HTLCOwner) -> int:
        return self.hm.ctn_latest(subject)

    def get_next_ctn(self, subject: HTLCOwner) -> int:
        return self.hm.ctn_latest(subject) + 1

    def total_msat(self, direction: Direction) -> int:
        """Return the cumulative total msat amount received/sent so far."""
        assert type(direction) is Direction
        return htlcsum(self.hm.all_settled_htlcs_ever_by_direction(LOCAL, direction))

    def settle_htlc(self, preimage: bytes, htlc_id: int) -> None:
        """Settle/fulfill a pending received HTLC.
        Action must be initiated by LOCAL.
        """
        self.logger.info("settle_htlc")
        assert self.can_send_ctx_updates(), f"cannot update channel. {self.get_state()!r} {self.peer_state!r}"
        htlc = self.hm.get_htlc_by_id(REMOTE, htlc_id)
        if htlc.payment_hash != sha256(preimage):
            raise Exception("incorrect preimage for HTLC")
        assert htlc_id not in self.hm.log[REMOTE]['settles']
        self.hm.send_settle(htlc_id)
        self.lnworker.save_preimage(htlc.payment_hash, preimage, mark_as_public=True)

    def get_payment_hash(self, htlc_id: int) -> bytes:
        htlc = self.hm.get_htlc_by_id(LOCAL, htlc_id)
        return htlc.payment_hash

    def receive_htlc_settle(self, preimage: bytes, htlc_id: int) -> None:
        """Settle/fulfill a pending offered HTLC.
        Action must be initiated by REMOTE.
        """
        self.logger.info("receive_htlc_settle")
        assert self.can_progress_ctx(), f"cannot update channel. {self.get_state()!r} {self.peer_state!r}"
        htlc = self.hm.get_htlc_by_id(LOCAL, htlc_id)
        if htlc.payment_hash != sha256(preimage):
            raise RemoteMisbehaving("received incorrect preimage for HTLC")
        assert htlc_id not in self.hm.log[LOCAL]['settles']
        with self.db_lock:
            self.hm.recv_settle(htlc_id)
        self.lnworker.save_preimage(htlc.payment_hash, preimage, mark_as_public=True)

    def fail_htlc(self, htlc_id: int) -> None:
        """Fail a pending received HTLC.
        Action must be initiated by LOCAL.
        """
        self.logger.info("fail_htlc")
        assert self.can_send_ctx_updates(), f"cannot update channel. {self.get_state()!r} {self.peer_state!r}"
        with self.db_lock:
            self.hm.send_fail(htlc_id)

    def receive_fail_htlc(self, htlc_id: int, *,
                          error_bytes: Optional[bytes],
                          reason: Optional[OnionRoutingFailure] = None) -> None:
        """Fail a pending offered HTLC.
        Action must be initiated by REMOTE.
        """
        self.logger.info("receive_fail_htlc")
        assert self.can_progress_ctx(), f"cannot update channel. {self.get_state()!r} {self.peer_state!r}"
        with self.db_lock:
            self.hm.recv_fail(htlc_id)
        self._receive_fail_reasons[htlc_id] = (error_bytes, reason)

    def get_next_fee(self, subject: HTLCOwner) -> int:
        return self.constraints.capacity - sum(x.value for x in self.get_next_commitment(subject).outputs())

    def get_latest_fee(self, subject: HTLCOwner) -> int:
        return self.constraints.capacity - sum(x.value for x in self.get_latest_commitment(subject).outputs())

    def _left_after_update_fee(self, feerate: int, *, sender: HTLCOwner) -> int:
        """What sender, who pays the fees, has above its reserve in the next ctx of the other side at that feerate, in msat.
        Negative if it cannot afford it."""
        ctx_owner = -sender
        ctn = self.get_next_ctn(ctx_owner)
        sender_balance_msat = self.balance_minus_outgoing_htlcs(whose=sender, ctx_owner=ctx_owner, ctn=ctn)
        sender_reserve_msat = self.config[-sender].reserve_sat * 1000
        num_htlcs_in_ctx = len(self.included_htlcs(ctx_owner, SENT, ctn=ctn, feerate=feerate) +
                               self.included_htlcs(ctx_owner, RECEIVED, ctn=ctn, feerate=feerate))
        ctx_fees_msat = calc_fees_for_commitment_tx(
            num_htlcs=num_htlcs_in_ctx,
            feerate=feerate,
            is_local_initiator=self.constraints.is_initiator,
            has_anchors=self.has_anchors()
        )
        remainder = sender_balance_msat - sender_reserve_msat - ctx_fees_msat[sender]
        # Platurum (BR-857): the initiator also pays for the two anchors.
        # note: only a raise is held to that. The versions before let the feerate go up without counting them, and a channel
        #       that is below the limit because of it must be able to lower its feerate again
        if self.has_anchors() and feerate > self.get_next_feerate(ctx_owner):
            remainder -= 2 * FIXED_ANCHOR_SAT * 1000
        return remainder

    def can_afford_feerate(self, feerate: int) -> bool:
        """Whether we, who pay the fees, can propose this feerate: if not, update_fee raises."""
        return self._left_after_update_fee(feerate, sender=LOCAL) >= 0

    def update_fee(self, feerate: int, from_us: bool) -> None:
        # feerate uses sat/kw
        if self.constraints.is_initiator != from_us:
            raise Exception(f"Cannot update_fee: wrong initiator. us: {from_us}")
        if feerate < FEERATE_PER_KW_MIN_RELAY_LIGHTNING:
            raise Exception(f"Cannot update_fee: feerate lower than min relay fee. {feerate} sat/kw. us: {from_us}")
        sender = LOCAL if from_us else REMOTE
        remainder = self._left_after_update_fee(feerate, sender=sender)
        if remainder < 0:
            raise Exception(f"Cannot update_fee. {sender} tried to update fee but they cannot afford it. "
                            f"Their balance would go below reserve: {remainder} msat missing.")
        assert self.can_progress_ctx(), f"cannot update channel. {self.get_state()!r} {self.peer_state!r}. {from_us=}"
        if from_us:
            assert self.can_send_ctx_updates(), f"cannot update channel. {self.get_state()!r} {self.peer_state!r}. {from_us=}"
        with self.db_lock:
            if from_us:
                self.hm.send_update_fee(feerate)
            else:
                self.hm.recv_update_fee(feerate)

    def make_commitment(self, subject: HTLCOwner, this_point: bytes, ctn: int) -> PartialTransaction:
        assert type(subject) is HTLCOwner
        feerate = self.get_feerate(subject, ctn=ctn)
        other = subject.inverted()
        local_msat = self.balance(subject, ctx_owner=subject, ctn=ctn)
        remote_msat = self.balance(other, ctx_owner=subject, ctn=ctn)
        received_htlcs = self.hm.htlcs_by_direction(subject, RECEIVED, ctn).values()
        sent_htlcs = self.hm.htlcs_by_direction(subject, SENT, ctn).values()
        remote_msat -= htlcsum(received_htlcs)
        local_msat -= htlcsum(sent_htlcs)
        assert remote_msat >= 0
        assert local_msat >= 0
        # same htlcs as before, but now without dust.
        received_htlcs = self.included_htlcs(subject, RECEIVED, ctn)
        sent_htlcs = self.included_htlcs(subject, SENT, ctn)

        this_config = self.config[subject]
        other_config = self.config[-subject]
        other_htlc_pubkey = derive_pubkey(other_config.htlc_basepoint.pubkey, this_point)
        this_htlc_pubkey = derive_pubkey(this_config.htlc_basepoint.pubkey, this_point)
        other_revocation_pubkey = derive_blinded_pubkey(other_config.revocation_basepoint.pubkey, this_point)
        htlcs = []  # type: List[ScriptHtlc]
        for is_received_htlc, htlc_list in zip((True, False), (received_htlcs, sent_htlcs)):
            for htlc in htlc_list:
                htlcs.append(ScriptHtlc(make_htlc_output_witness_script(
                    is_received_htlc=is_received_htlc,
                    remote_revocation_pubkey=other_revocation_pubkey,
                    remote_htlc_pubkey=other_htlc_pubkey,
                    local_htlc_pubkey=this_htlc_pubkey,
                    payment_hash=htlc.payment_hash,
                    cltv_abs=htlc.cltv_abs,
                    has_anchors=self.has_anchors()), htlc))
        # note: maybe flip initiator here for fee purposes, we want LOCAL and REMOTE
        #       in the resulting dict to correspond to the to_local and to_remote *outputs* of the ctx
        onchain_fees = calc_fees_for_commitment_tx(
            num_htlcs=len(htlcs),
            feerate=feerate,
            is_local_initiator=self.constraints.is_initiator == (subject == LOCAL),
            has_anchors=self.has_anchors(),
        )
        assert self.is_static_remotekey_enabled()
        payment_pubkey = other_config.payment_basepoint.pubkey
        return make_commitment(
            ctn=ctn,
            local_funding_pubkey=this_config.multisig_key.pubkey,
            remote_funding_pubkey=other_config.multisig_key.pubkey,
            remote_payment_pubkey=payment_pubkey,
            funder_payment_basepoint=self.config[LOCAL if     self.constraints.is_initiator else REMOTE].payment_basepoint.pubkey,
            fundee_payment_basepoint=self.config[LOCAL if not self.constraints.is_initiator else REMOTE].payment_basepoint.pubkey,
            revocation_pubkey=other_revocation_pubkey,
            delayed_pubkey=derive_pubkey(this_config.delayed_basepoint.pubkey, this_point),
            to_self_delay=other_config.to_self_delay,
            funding_txid=self.funding_outpoint.txid,
            funding_pos=self.funding_outpoint.output_index,
            funding_sat=self.constraints.capacity,
            local_amount=local_msat,
            remote_amount=remote_msat,
            dust_limit_sat=this_config.dust_limit_sat,
            fees_per_participant=onchain_fees,
            htlcs=htlcs,
            has_anchors=self.has_anchors()
        )

    def make_closing_tx(self, local_script: bytes, remote_script: bytes,
                        fee_sat: int, *, drop_remote = False) -> Tuple[bytes, PartialTransaction]:
        """ cooperative close """
        assert self.get_state() == ChannelState.SHUTDOWN, f"cannot sign closing tx. {self.get_state()!r}"
        assert not self.has_unsettled_htlcs(), "cannot sign closing tx while there are unsettled htlcs"
        outputs = make_commitment_outputs(
            fees_per_participant={
                LOCAL: fee_sat * 1000 if self.constraints.is_initiator else 0,
                REMOTE: fee_sat * 1000 if not self.constraints.is_initiator else 0,
            },
            local_amount_msat=self.balance(LOCAL),
            remote_amount_msat=self.balance(REMOTE) if not drop_remote else 0,
            local_script=local_script,
            remote_script=remote_script,
            htlcs=[],
            dust_limit_sat=self.config[LOCAL].dust_limit_sat,
            has_anchors=self.has_anchors(),
            local_anchor_script=None,
            remote_anchor_script=None,
        )

        closing_tx = make_closing_tx(self.config[LOCAL].multisig_key.pubkey,
                                     self.config[REMOTE].multisig_key.pubkey,
                                     funding_txid=self.funding_outpoint.txid,
                                     funding_pos=self.funding_outpoint.output_index,
                                     funding_sat=self.constraints.capacity,
                                     outputs=outputs)

        der_sig = closing_tx.sign_txin(0, self.keys.multisig_key.privkey)
        sig = ecc.ecdsa_sig64_from_der_sig(der_sig[:-1])
        return sig, closing_tx

    def signature_fits(self, tx: PartialTransaction) -> bool:
        remote_sig = self.config[LOCAL].current_commitment_signature
        pre_hash = tx.serialize_preimage(0)
        msg_hash = sha256d(pre_hash)
        assert remote_sig
        res = ECPubkey(self.config[REMOTE].multisig_key.pubkey).ecdsa_verify(remote_sig, msg_hash)
        return res

    def force_close_tx(self) -> PartialTransaction:
        tx = self.get_latest_commitment(LOCAL)
        assert self.signature_fits(tx)
        tx.sign({self.keys.multisig_key.pubkey: self.keys.multisig_key.privkey})
        remote_sig = self.config[LOCAL].current_commitment_signature
        remote_sig = ecc.ecdsa_der_sig_from_ecdsa_sig64(remote_sig) + Sighash.to_sigbytes(Sighash.ALL)
        tx.add_signature_to_txin(txin_idx=0,
                                 signing_pubkey=self.config[REMOTE].multisig_key.pubkey,
                                 sig=remote_sig)
        assert tx.is_complete()
        return tx

    # --- Platurum (BR-267, track state-write, plan v2 D2): the channel's state for the backup — READ ONLY: nothing here
    # changes the channel, the db or the events (the core changes them on the asyncio thread, where this is called)

    CALM_STATES = (ChannelState.FUNDED, ChannelState.OPEN, ChannelState.SHUTDOWN, ChannelState.CLOSING,
                   ChannelState.FORCE_CLOSING, ChannelState.REQUESTED_FCLOSE)
    FINAL_STATES = (ChannelState.WE_ARE_TOXIC, ChannelState.CLOSED)

    def is_calm(self, *, signature: bool = True) -> bool:
        """design v2 §2.1 calm(chan): our latest commitment is our only unrevoked one, without HTLC outputs, and it
        carries the other node's signature. `signature=False` leaves out only the check of the signature (the cheap look
        of a listener). Any exception: not calm."""
        try:
            if self.get_state() not in self.CALM_STATES or not self.is_static_remotekey_enabled():
                return False
            if self.hm.is_revack_pending(LOCAL) or self.hm.is_revack_pending(REMOTE):
                return False
            if self.has_pending_changes(LOCAL) or self.has_pending_changes(REMOTE):
                return False
            if self.has_unsettled_htlcs():
                return False
            if not self.config[LOCAL].current_commitment_signature:
                return False
            if signature and not self.signature_fits(self.get_latest_commitment(LOCAL)):
                return False
            return True
        except Exception:
            return False

    def state_backup_record(self, saved_at_for: Callable[[bytes, int, str], int]) -> Optional[ChannelStateRecord]:
        """the state record of this channel (plan v2 D2): clean when calm, stale when not (or when its clean part could
        not be built), final for WE_ARE_TOXIC / CLOSED, None before FUNDED and for REDEEMED. `saved_at_for(channel id,
        ctn, kind)` gives the time of the pair (Б2). A stale / final record that cannot be built raises.
        BR-334 (track behind-stale, plan v1 D1): a channel a backup place proved behind (is_behind: our latest commitment
        is known to be revoked) is stale, never clean, however calm — a restore from it asks the node, it never offers to
        close the channel with that commitment; a mark that cannot be read counts as behind."""
        state = self.get_state()
        if state in self.FINAL_STATES:
            kind = STATE_FINAL
        elif state in self.CALM_STATES:
            try:
                behind = self.is_behind()
            except Exception:
                behind = True
            kind = STATE_CLEAN if not behind and self.is_calm() else STATE_STALE
        else:
            return None
        ctn = self.get_latest_ctn(LOCAL)
        index, buckets = ChannelStateRecord.revocation_store_items(self.revocation_store.storage)
        commitment = remote_sig = None
        if kind == STATE_CLEAN:
            try:
                tx = self.get_latest_commitment(LOCAL)
                commitment = bytes.fromhex(tx.serialize_to_network(include_sigs=False))
                remote_sig = bytes(self.config[LOCAL].current_commitment_signature)
                if len(remote_sig) != 64:
                    raise ValueError('the signature is not 64 bytes')
            except Exception:
                kind, commitment, remote_sig = STATE_STALE, None, None
        return ChannelStateRecord(
            channel_id=self.channel_id, kind=kind, ctn=ctn, saved_at=int(saved_at_for(self.channel_id, ctn, kind)),
            remote_multisig=self.config[REMOTE].multisig_key.pubkey,
            remote_delayed_basepoint=self.config[REMOTE].delayed_basepoint.pubkey,
            revocation_index=index, revocation_buckets=buckets, commitment=commitment, remote_sig=remote_sig)

    def get_close_options(self) -> Sequence[ChanCloseOption]:
        # This method is used both in the GUI, and in lnpeer.schedule_force_closing
        # in the latter case, the result does not depend on peer_state
        ret = []
        if not self.is_closed() and self.peer_state == PeerState.GOOD:
            # If there are unsettled HTLCs, although is possible to cooperatively close,
            # we choose not to expose that option in the GUI, because it is very likely
            # that HTLCs will take a long time to settle (submarine swap, or stuck payment),
            # and the close dialog would be taking a very long time to finish
            if not self.has_unsettled_htlcs():
                ret.append(ChanCloseOption.COOP_CLOSE)
                ret.append(ChanCloseOption.REQUEST_REMOTE_FCLOSE)
        if self.get_state() == ChannelState.WE_ARE_TOXIC:
            ret.append(ChanCloseOption.REQUEST_REMOTE_FCLOSE)
        open_enough = not self.is_closed() or self.get_state() == ChannelState.REQUESTED_FCLOSE
        # Platurum (BR-328, plan v2 D4): our latest commitment is known to be revoked — no own force-close; ask the node
        # instead, also without a link (Р5 (a): LNWallet.request_force_close lets the node prove it first)
        behind = self.is_behind()
        if behind and open_enough and ChanCloseOption.REQUEST_REMOTE_FCLOSE not in ret:
            ret.append(ChanCloseOption.REQUEST_REMOTE_FCLOSE)
        if open_enough and not behind:
            ret.append(ChanCloseOption.LOCAL_FCLOSE)
        assert not (self.get_state() == ChannelState.WE_ARE_TOXIC and ChanCloseOption.LOCAL_FCLOSE in ret), "local force-close unsafe if we are toxic"
        return ret

    def maybe_sweep_htlcs(self, ctx: Transaction, htlc_tx: Transaction) -> Dict[str, MaybeSweepInfo]:
        # look at the output address, check if it matches
        d = sweep_their_htlctx_justice(self, ctx, htlc_tx)
        d2 = sweep_our_htlctx(self, ctx, htlc_tx)
        d.update(d2)
        return d

    def has_pending_changes(self, subject: HTLCOwner) -> bool:
        next_htlcs = self.hm.get_htlcs_in_next_ctx(subject)
        latest_htlcs = self.hm.get_htlcs_in_latest_ctx(subject)
        return not (next_htlcs == latest_htlcs and self.get_next_feerate(subject) == self.get_latest_feerate(subject))

    def should_be_closed_due_to_expiring_htlcs(self, local_height: int) -> bool:
        time_since_startup = now() - self.lnworker.instantiation_timestamp
        htlcs_we_could_reclaim = {}  # type: Dict[Tuple[Direction, int], UpdateAddHtlc]
        # If there is a received HTLC for which we already released the preimage
        # but the remote did not revoke yet, and the CLTV of this HTLC is dangerously close
        # to the present, then unilaterally close channel
        # BOLT-02: "fulfillment deadline"
        recv_htlc_deadline_delta = lnutil.NBLOCK_DEADLINE_DELTA_BEFORE_EXPIRY_FOR_RECEIVED_HTLCS
        for sub, dir, ctn in ((LOCAL, RECEIVED, self.get_latest_ctn(LOCAL)),
                              (REMOTE, SENT, self.get_oldest_unrevoked_ctn(REMOTE)),
                              (REMOTE, SENT, self.get_latest_ctn(REMOTE)),):
            for htlc_id, htlc in self.hm.htlcs_by_direction(subject=sub, direction=dir, ctn=ctn).items():
                if not self.lnworker.is_preimage_public(htlc.payment_hash):
                    # If we haven't released this specific preimage for ANY htlc_id on ANY channel,
                    # (via any means: ln/onchain/etc...), then it's still safe.
                    continue
                if htlc.cltv_abs - recv_htlc_deadline_delta > local_height:
                    continue
                if time_since_startup < lnutil.GRACE_TIME_FOR_REMOVING_HTLCS_OFFCHAIN_ON_RESTART:
                    # Give us some time to send update_fulfill_htlc to peer, send commitsig,
                    # and then receive revack.
                    continue
                htlcs_we_could_reclaim[(RECEIVED, htlc_id)] = htlc
        # If there is an offered HTLC which has already expired (+ some grace period after), we
        # will unilaterally close the channel and time out the HTLC
        offered_htlc_deadline_delta = lnutil.NBLOCK_DEADLINE_DELTA_AFTER_EXPIRY_FOR_OFFERED_HTLCS
        for sub, dir, ctn in ((LOCAL, SENT, self.get_latest_ctn(LOCAL)),
                              (REMOTE, RECEIVED, self.get_oldest_unrevoked_ctn(REMOTE)),
                              (REMOTE, RECEIVED, self.get_latest_ctn(REMOTE)),):
            for htlc_id, htlc in self.hm.htlcs_by_direction(subject=sub, direction=dir, ctn=ctn).items():
                if htlc.cltv_abs + offered_htlc_deadline_delta > local_height:
                    continue
                if time_since_startup < lnutil.GRACE_TIME_FOR_REMOVING_HTLCS_OFFCHAIN_ON_RESTART:
                    continue  # give the peer some time to fail the htlc offchain
                htlcs_we_could_reclaim[(SENT, htlc_id)] = htlc
        # Note: previously we used a threshold concept, "min_value_worth_closing_channel_over_sat", and
        #       only force-closed the channel if the total value of these expiring htlcs was large enough.
        #       However, if we are forwarding, and an outgoing htlc expires, we should always close
        #       the outgoing channel (regardless of htlc value), so that we can propagate back the
        #       removal of the htlc in the incoming channel.
        return len(htlcs_we_could_reclaim) > 0

    def is_funding_tx_mined(self, funding_height):
        funding_txid = self.funding_outpoint.txid
        funding_idx = self.funding_outpoint.output_index
        conf = funding_height.conf
        if conf < self.funding_txn_minimum_depth():
            #self.logger.info(f"funding tx is still not at sufficient depth. actual depth: {conf}")
            return False
        assert conf > 0 or self.is_zeroconf()
        # check funding_tx amount and script
        funding_tx = self.lnworker.wallet.db.get_transaction(funding_txid)
        if not funding_tx:
            self.logger.info(f"no funding_tx {funding_txid}")
            return False
        if funding_tx.is_coinbase_tx():
            if conf < COINBASE_MATURITY:
                # FIXME what about zeroconf? In the zeroconf case, is_funding_tx_mined is used as a late-check
                #  after the funding tx is already mined, to validate the funding output addr and value.
                #  If we return False here, we will force-close the channel.
                #  (though it's unlikely an LSP would open a zero-conf channel in a coinbase tx!)
                #  The proper way to fix this would be to have already validated the funding tx in the zeroconf case
                #  *before* we progress it to the OPEN chan state (just like we do it for non-zeroconf chans).
                return False
        outp = funding_tx.outputs()[funding_idx]
        redeem_script = funding_output_script(self.config[REMOTE], self.config[LOCAL])
        funding_address = redeem_script_to_address('p2wsh', redeem_script)
        funding_sat = self.constraints.capacity
        if not (outp.address == funding_address and outp.value == funding_sat):
            self.logger.info('funding outpoint mismatch')
            return False
        return True
