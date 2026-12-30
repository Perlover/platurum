# Copyright (C) 2018 The Electrum developers
# Distributed under the MIT software license, see the accompanying
# file LICENCE or http://www.opensource.org/licenses/mit-license.php

import asyncio
from typing import TYPE_CHECKING, Optional, Dict, Callable, Awaitable, Tuple

from . import util
from .util import (
    TxMinedInfo, BelowDustLimit, NoDynamicFeeEstimates, OldTaskGroup, EventListener, event_listener, log_exceptions,
    ignore_exceptions, now
)
from .transaction import Transaction, TxOutpoint
from .logging import Logger
from .address_synchronizer import TX_HEIGHT_LOCAL, AddressSynchronizer
from .lnutil import REDEEM_AFTER_DOUBLE_SPENT_DELAY, NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE
from .lnsweep import KeepWatchingTXO, WatchSpenderTXO, SweepInfo, MaybeSweepInfo, describe_ctx_without_pcp
from .lnchannel import sweep_cost_at_floor, sweep_is_dust_at_floor

if TYPE_CHECKING:
    from .network import Network
    from .lnworker import LNWallet
    from .lnchannel import AbstractChannel


class LNWatcher(Logger, EventListener):
    MAX_CALLBACK_TRIGGER_DELAY_SEC = 600
    CALLBACK_LOOP_POLL_INTERVAL_SEC = 5
    SECOND_STAGE_MINING_BLOCKS = 2016  # for a second-stage tx that is in the mempool when we would stop waiting for one

    def __init__(self, lnworker: 'LNWallet'):
        self.lnworker = lnworker
        Logger.__init__(self)
        self.adb = lnworker.wallet.adb
        self.config = lnworker.config
        self.callbacks = {}  # type: Dict[str, Callable[[], Awaitable[None]]]  # address/txo -> lambda function
        self.network = None
        self.register_callbacks()
        self._pending_force_closes = {}  # type: Dict['AbstractChannel', int]  # chan -> lowest remote htlc timeout height
        self.taskgroup = OldTaskGroup()
        self._last_callback_trigger_ts = 0

    def start_network(self, network: 'Network'):
        assert not self.network, "already started?"
        self.network = network
        asyncio.run_coroutine_threadsafe(self._main_loop(), util.get_asyncio_loop())

    async def stop(self):
        await self.taskgroup.cancel_remaining()
        self.unregister_callbacks()

    async def _main_loop(self):
        self.logger.debug("starting taskgroup")
        try:
            async with self.taskgroup as group:
                await group.spawn(self._callback_loop())  # keeps group alive
        except Exception:
            self.logger.exception("taskgroup crashed")
        finally:
            self.logger.debug("taskgroup stopped")

    async def _callback_loop(self):
        """
        Triggers the callbacks if no event has triggered them within the
        last MAX_CALLBACK_TRIGGER_DELAY_SEC (e.g. during a prolonged time without new blocks)
        """
        ts_start = now()
        while True:
            max_delay = self.MAX_CALLBACK_TRIGGER_DELAY_SEC
            if now() - ts_start < max_delay:
                max_delay /= 10  # if wallet just recently opened, be much more eager
            time_since_last_cb_trigger = now() - self._last_callback_trigger_ts
            if time_since_last_cb_trigger > max_delay:
                await self.trigger_callbacks()
            await asyncio.sleep(self.CALLBACK_LOOP_POLL_INTERVAL_SEC)

    def remove_callback(self, key: str) -> None:  # address or outpoint
        self.callbacks.pop(key, None)

    def add_address_callback(
        self,
        address: str,
        callback: Callable[[], Awaitable[None]],
        *,
        subscribe: bool = True,
    ) -> None:
        if subscribe:
            # FIXME even when called with subscribe=False, adb likely already has this address.
            #   wallet.adb==lnwatcher.adb, and adb.db==wallet.db, which is persisted to disk.
            #   A call to adb.add_address at any time will add the address to the persistent DB.
            #   So in practice adb has the channel-related and swap-related addresses we *ever*
            #   subscribed to, and will have adb.synchronizer sub to them again.
            #   (even for old redeemed channels and old swaps)
            self.adb.add_address(address)
        assert address not in self.callbacks, f"not overriding existing callback: {address=}"
        self.callbacks[address] = callback

    def add_outpoint_callback(
        self,
        outpoint: str,
        callback: Callable[[], Awaitable[None]],
        *,
        address: str,
        subscribe: bool = True,
    ) -> None:
        if subscribe:  # FIXME: see add_address_callback
            self.adb.add_address(address)
        assert outpoint not in self.callbacks, f"not overriding existing callback: {outpoint=}"
        self.callbacks[outpoint] = callback

    async def trigger_callbacks(self, *, requires_synchronizer: bool = True):
        if requires_synchronizer and not self.adb.synchronizer:
            self.logger.debug("synchronizer not set yet")
            return
        for key, callback in list(self.callbacks.items()):
            try:
                await callback()
            except Exception:
                self.logger.exception(f"LNWatcher callback failed {key=}")
        # send callback to GUI
        util.trigger_callback('wallet_updated', self.lnworker.wallet)
        self._last_callback_trigger_ts = now()

    @event_listener
    async def on_event_blockchain_updated(self, *args):
        await self.trigger_callbacks()

    @event_listener
    async def on_event_adb_added_tx(self, adb: AddressSynchronizer, tx_hash: str, tx: Transaction):
        # called for every tx added to the adb: by the synchronizer, or if we add a local tx
        if adb != self.adb:
            return
        if adb.db.is_in_verified_tx(tx_hash):
            self.lnworker.maybe_add_backup_from_tx(tx)
        await self.trigger_callbacks()

    @event_listener
    async def on_event_adb_updated_tx(self, adb: AddressSynchronizer, tx_hash: str, tx: Transaction):
        if adb != self.adb:
            return
        if adb.db.is_in_verified_tx(tx_hash):
            self.lnworker.maybe_add_backup_from_tx(tx)

    @event_listener
    async def on_event_adb_added_verified_tx(self, adb: AddressSynchronizer, tx_hash: str):
        if adb != self.adb:
            return
        if tx := adb.db.get_transaction(tx_hash):
            # if we don't have the tx yet, the backup will be added once the tx gets added
            self.lnworker.maybe_add_backup_from_tx(tx)
        await self.trigger_callbacks()

    @event_listener
    async def on_event_adb_set_up_to_date(self, adb):
        if adb != self.adb:
            return
        await self.trigger_callbacks()

    def add_channel(self, chan: 'AbstractChannel') -> None:
        outpoint = chan.funding_outpoint.to_str()
        address = chan.get_funding_address()
        callback = lambda: self.check_onchain_situation(address, outpoint)
        # keyed by outpoint, as we cannot fully enforce uniqueness of the funding address.
        # a remote peer might reuse the funding_pubkey, causing the address to conflict with a channel backup.
        self.add_outpoint_callback(outpoint, callback, address=address, subscribe=chan.need_to_subscribe())

    @ignore_exceptions
    @log_exceptions
    async def check_onchain_situation(self, address: str, funding_outpoint: str) -> None:
        # early return if address has not been added yet
        if not self.adb.is_mine(address):
            return
        # inspect_tx_candidate might have added new addresses, in which case we return early
        # note: maybe we should wait until adb.is_up_to_date... (?)
        funding_txid = funding_outpoint.split(':')[0]
        funding_height = self.adb.get_tx_height(funding_txid)
        closing_txid = self.adb.get_spender(funding_outpoint)
        closing_height = self.adb.get_tx_height(closing_txid)
        if closing_txid:
            self.adb.subscribe_to_outputs(closing_txid)
            closing_tx = self.adb.db.get_transaction(closing_txid)
            if closing_tx:
                keep_watching = await self.sweep_commitment_transaction(funding_outpoint, closing_tx)
                if not keep_watching:
                    self.remove_callback(funding_outpoint)
            else:
                self.logger.info(f"channel {funding_outpoint} closed by {closing_txid}. still waiting for tx itself...")
                keep_watching = True
        else:
            keep_watching = True
        await self.update_channel_state(
            funding_outpoint=funding_outpoint,
            funding_txid=funding_txid,
            funding_height=funding_height,
            closing_txid=closing_txid,
            closing_height=closing_height,
            keep_watching=keep_watching)

    def diagnostic_name(self):
        return f"{self.lnworker.wallet.diagnostic_name()}-LNW"

    async def update_channel_state(
            self, *, funding_outpoint: str, funding_txid: str,
            funding_height: TxMinedInfo, closing_txid: str,
            closing_height: TxMinedInfo, keep_watching: bool) -> None:
        chan = self.lnworker.channel_by_txo(funding_outpoint)
        if not chan:
            return
        chan.update_onchain_state(
            funding_txid=funding_txid,
            funding_height=funding_height,
            closing_txid=closing_txid,
            closing_height=closing_height,
            keep_watching=keep_watching)
        if closing_height.conf > 0:
            self._pending_force_closes.pop(chan, None)
        await self.lnworker.handle_onchain_state(chan)

    async def sweep_commitment_transaction(self, funding_outpoint: str, closing_tx: Transaction) -> bool:
        """This function is called when a channel was closed. In this case
        we need to check for redeemable outputs of the commitment transaction
        or spenders down the line (HTLC-timeout/success transactions).

        Returns whether we should continue to monitor.

        Side-effects:
          - sets defaults labels
          - populates wallet._accounting_addresses
        """
        assert closing_tx
        chan = self.lnworker.channel_by_txo(funding_outpoint)
        if not chan:
            return False
        self._pending_force_closes.pop(chan, None)  # recomputed below
        # detect who closed and get information about how to claim outputs
        is_local_ctx, sweep_info_dict = chan.get_ctx_sweep_info(closing_tx)
        # note: we need to keep watching *at least* until the closing tx is deeply mined,
        #       possibly longer if there are TXOs to sweep
        keep_watching = not self.adb.is_deeply_mined(closing_tx.txid())
        not_waited_for = {}  # type: Dict[str, Tuple[str, int, Optional[int]]]
        # create and broadcast transactions
        for prevout, sweep_info in sweep_info_dict.items():
            try:
                keep_watching |= self._sweep_ctx_output(
                    prevout, sweep_info, chan, closing_tx, is_local_ctx, not_waited_for)
            except Exception as e:
                # in case a single sweep crashes we keep sweeping the other outputs
                self.logger.exception(f"failed to sweep {prevout=}")
                keep_watching = True
        if not is_local_ctx or any(
                isinstance(info, WatchSpenderTXO) or (isinstance(info, SweepInfo) and info.is_our_first_stage_htlc())
                for info in sweep_info_dict.values()):
            self.lnworker.reopen_redeemed_channel(chan, closing_tx, sweep_info_dict)
        if not is_local_ctx and not chan.is_backup():
            if msg := describe_ctx_without_pcp(chan=chan, ctx=closing_tx):
                chan.logger.warning(msg, only_once=True)
        if not_waited_for and not keep_watching and not chan.is_redeemed():
            # the channel becomes REDEEMED now
            chan.logger.info(self._describe_not_waited_for(not_waited_for))
        return keep_watching

    @staticmethod
    def _describe_not_waited_for(outputs: Dict[str, Tuple[str, int, Optional[int]]]) -> str:
        shown = [
            f"{name} {prevout}: {value} sat, " + ("waited long enough" if fee is None else f"its sweep costs {fee} sat or more")
            for prevout, (name, value, fee) in list(outputs.items())[:10]]
        rest = list(outputs.values())[10:]
        if rest:
            shown.append(f"{len(rest)} more, {sum(value for _name, value, _fee in rest)} sat")
        return "not waiting any longer for what is left on the chain: " + "; ".join(shown)

    def _sweep_ctx_output(
        self,
        prevout: str,
        sweep_info: MaybeSweepInfo,
        chan: 'AbstractChannel',
        closing_tx: Transaction,
        is_local_ctx: bool,
        not_waited_for: Dict[str, Tuple[str, int, Optional[int]]],
    ) -> bool:
        """Returns whether this output, or one of the tx that spends it, keeps the channel from being redeemed.
        An unconfirmed spender does not change the answer: anyone could hold one in the mempool, and the server could lie.

        not_waited_for is filled with the outputs that are on the chain, but do not keep the channel:
        outpoint -> (name, value, fee of its sweep at the lowest rate). The fee is None if it might not be ours at all.
        """
        keep_watching = False
        local_height = self.adb.get_local_height()
        prev_txid, prev_index = prevout.split(':')
        name = sweep_info.name + ' ' + chan.get_id_for_log()
        self.lnworker.wallet.set_default_label(prevout, name)
        if isinstance(sweep_info, KeepWatchingTXO):  # haven't yet decided if we want to sweep
            # note: the remote chooses the cltv of the htlcs it offers, it can be years away
            keep_watching = sweep_info.until_height > local_height and self._should_wait_for_spender(closing_tx)
            if not keep_watching and not self._is_mined(self.adb.get_spender(prevout)):
                not_waited_for[prevout] = sweep_info.name, closing_tx.outputs()[int(prev_index)].value, None
            return keep_watching
        can_redeem = not isinstance(sweep_info, WatchSpenderTXO)
        assert not can_redeem or isinstance(sweep_info, SweepInfo), sweep_info
        if not self.adb.db.get_transaction(prev_txid):
            # do not keep watching if prevout does not exist
            self.logger.info(f'prevout does not exist for {name}: {prevout}')
            return False
        if can_redeem:
            self.maybe_redeem(sweep_info)
            should_wait = self._should_wait_for(chan, sweep_info, closing_tx)
        else:
            should_wait = self._should_wait_for_spender(closing_tx)
        spender_txid = self.adb.get_spender(prevout)  # note: LOCAL spenders don't count
        spender_tx = self.adb.db.get_transaction(spender_txid) if spender_txid else None
        is_spent = self._is_mined(spender_txid)
        if spender_tx:
            # the spender might be the remote, revoked or not
            htlc_sweepinfo = chan.maybe_sweep_htlcs(closing_tx, spender_tx)
            if htlc_sweepinfo:
                self.adb.subscribe_to_outputs(spender_txid)
            for prevout2, htlc_sweep_info in htlc_sweepinfo.items():
                self.lnworker.wallet.set_default_label(prevout2, htlc_sweep_info.name)
                if isinstance(htlc_sweep_info, KeepWatchingTXO):  # haven't yet decided if we want to sweep
                    # (this is about an output of closing_tx, not of spender_tx)
                    keep_watching |= htlc_sweep_info.until_height > local_height and self._should_wait_for_spender(closing_tx)
                    continue
                assert isinstance(htlc_sweep_info, SweepInfo), htlc_sweep_info
                self.maybe_redeem(htlc_sweep_info)
                htlc_tx_spender = self.adb.get_spender(prevout2)
                if htlc_tx_spender:
                    self.maybe_add_accounting_address(htlc_tx_spender, htlc_sweep_info)
                if self._is_mined(htlc_tx_spender):
                    keep_watching |= not self.adb.is_deeply_mined(htlc_tx_spender)
                elif not self._should_wait_for(chan, htlc_sweep_info, closing_tx):
                    if is_spent:
                        not_waited_for[prevout2] = htlc_sweep_info.name, *sweep_cost_at_floor(chan, htlc_sweep_info)
                elif is_spent:
                    keep_watching = True
                elif not can_redeem:
                    # probably the second-stage tx of another copy of our wallet
                    keep_watching |= self._should_wait_for_spender(closing_tx, extra_blocks=self.SECOND_STAGE_MINING_BLOCKS)
            self.maybe_extract_preimage(chan, spender_tx, prevout)
            if can_redeem:
                self.maybe_add_accounting_address(spender_txid, sweep_info)
        if is_spent:
            keep_watching |= not self.adb.is_deeply_mined(spender_txid)
        elif should_wait:
            keep_watching = True
        elif not can_redeem:
            not_waited_for[prevout] = sweep_info.name, closing_tx.outputs()[int(prev_index)].value, None
        elif not sweep_info.is_anchor():
            not_waited_for[prevout] = sweep_info.name, *sweep_cost_at_floor(chan, sweep_info)
        self.maybe_add_pending_forceclose(
            chan=chan,
            spender_txid=spender_txid,
            is_local_ctx=is_local_ctx,
            sweep_info=sweep_info,
        )
        return keep_watching

    def _is_mined(self, txid: Optional[str]) -> bool:
        return self.adb.get_tx_height(txid).conf > 0

    def _should_wait_for(self, chan: 'AbstractChannel', sweep_info: SweepInfo, closing_tx: Transaction) -> bool:
        """Whether to keep watching an output that we can sweep, and that has no mined spender."""
        if sweep_info.is_anchor():
            return False
        if not sweep_is_dust_at_floor(chan, sweep_info):
            return True
        if not self.adb.is_up_to_date():
            return True  # the output might be spent already
        # It will never pay for its sweep. But if it is an htlc that we sent, the remote can take it with the preimage, and once
        # the channel is redeemed, we do not learn that anymore, and the payment is not pending anymore: it could be paid twice.
        if sweep_info.their_cltv_abs != 0:  # 0: the remote has no timeout for it. None: not an htlc
            return False
        if sweep_info.txout and sweep_info.our_cltv_abs and not sweep_is_dust_at_floor(chan, sweep_info._replace(txout=None)):
            # only what the fee of our first-stage tx leaves is dust, the payment is not: the remote will want it.
            # (without our_cltv_abs, it is one that we received: the remote had set its cltv to 0)
            return True
        if not sweep_info.our_cltv_abs:
            # of a revoked ctx: we do not wait for the cltv to sweep it, and it is not given here. (or see above)
            return self._should_wait_for_spender(closing_tx)
        return sweep_info.our_cltv_abs + REDEEM_AFTER_DOUBLE_SPENT_DELAY >= self.adb.get_local_height()

    def _should_wait_for_spender(self, closing_tx: Transaction, *, extra_blocks: int = 0) -> bool:
        """Whether to keep watching an unspent htlc output of closing_tx that we cannot claim (yet): only another copy of our
        wallet could, or we do not have the preimage.
        We might not know its cltv. For the htlcs we send, it is at most NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE away;
        for the ones we receive there is no such limit, this is just when we stop.
        """
        if not self.adb.is_up_to_date():
            return True  # the output might be spent already
        ctx_height = self.adb.get_tx_height(closing_tx.txid()).height()
        until_height = ctx_height + NBLOCK_CLTV_DELTA_TOO_FAR_INTO_FUTURE + REDEEM_AFTER_DOUBLE_SPENT_DELAY
        return until_height + extra_blocks > self.adb.get_local_height()

    def get_pending_force_closes(self) -> Dict['AbstractChannel', int]:
        return dict(self._pending_force_closes)

    def maybe_redeem(self, sweep_info: 'SweepInfo') -> None:
        try:
            self.lnworker.wallet.txbatcher.add_sweep_input('lnwatcher', sweep_info)
        except BelowDustLimit:
            self.logger.debug(f"maybe_redeem: BelowDustLimit: {sweep_info.name}")
            # utxo is considered dust at *current* fee estimates.
            # but maybe the fees atm are very high? We will retry later.
            pass
        except NoDynamicFeeEstimates:
            self.logger.debug(f"maybe_redeem: NoDynamicFeeEstimates: {sweep_info.name}")
            pass  # will retry later

    def maybe_extract_preimage(self, chan: 'AbstractChannel', spender_tx: Transaction, prevout: str):
        if not spender_tx.is_complete():
            self.logger.info('spender tx is unsigned')
            return
        txin_idx = spender_tx.get_input_idx_that_spent_prevout(TxOutpoint.from_str(prevout))
        assert txin_idx is not None
        spender_txin = spender_tx.inputs()[txin_idx]
        chan.extract_preimage_from_htlc_txin(
            spender_txin,
            is_deeply_mined=self.adb.is_deeply_mined(spender_tx.txid()),
        )

    def maybe_add_accounting_address(self, spender_txid: str, sweep_info: 'SweepInfo'):
        spender_tx = self.adb.db.get_transaction(spender_txid) if spender_txid else None
        if not spender_tx:
            return
        for i, txin in enumerate(spender_tx.inputs()):
            if txin.prevout == sweep_info.txin.prevout:
                break
        else:
            return
        if sweep_info.name in ['offered-htlc', 'received-htlc']:
            # always consider ours
            pass
        else:
            witness = txin.witness_elements()
            for sig in witness:
                # fixme: verify sig is ours
                witness2 = sweep_info.txin.make_witness(sig)
                if txin.witness == witness2:
                    break
            else:
                self.logger.info(f"signature not found {sweep_info.name}, {txin.prevout.to_str()}")
                return
        self.logger.info(f'adding txin address {sweep_info.name}, {txin.prevout.to_str()}')
        prev_txid, prev_index = txin.prevout.to_str().split(':')
        prev_tx = self.adb.db.get_transaction(prev_txid)
        txout = prev_tx.outputs()[int(prev_index)]
        self.lnworker.wallet._accounting_addresses.add(txout.address)

    def maybe_add_pending_forceclose(
        self,
        *,
        chan: 'AbstractChannel',
        spender_txid: Optional[str],
        is_local_ctx: bool,
        sweep_info: 'SweepInfo',
    ) -> None:
        """Adds chan into dict of ongoing force-closures if the user should keep the wallet open, waiting for it.
        (we are waiting for ctx to be confirmed and there are received htlcs)
        """
        if is_local_ctx and sweep_info.name == 'received-htlc':
            their_cltv = sweep_info.their_cltv_abs
            assert their_cltv is not None, f"missing cltv for {sweep_info}"
            if self.adb.get_local_height() > their_cltv + REDEEM_AFTER_DOUBLE_SPENT_DELAY:
                # We had plenty of time to sweep. The remote also had time to time out the htlc.
                # Maybe its value has been ~dust at current and past fee levels (every time we checked).
                # We should not keep warning the user forever.
                return
            tx_mined_status = self.adb.get_tx_height(spender_txid)
            if tx_mined_status.height() == TX_HEIGHT_LOCAL:
                self._pending_force_closes[chan] = min(
                    their_cltv,
                    self._pending_force_closes.get(chan, their_cltv),  # collect lowest timeout (if multiple htlcs exist)
                )
