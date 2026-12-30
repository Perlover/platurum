from typing import Optional

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, QVariant

from electrum.i18n import _, ngettext
from electrum.logging import get_logger
from electrum.bitcoin import DummyAddress
from electrum.util import format_time, TxMinedInfo
from electrum.transaction import tx_from_any, Transaction, PartialTransaction
from electrum.network import Network
from electrum.address_synchronizer import TX_HEIGHT_UNCONF_PARENT, TX_HEIGHT_UNCONFIRMED, TX_HEIGHT_FUTURE, TX_HEIGHT_LOCAL
from electrum.wallet import TxSighashDanger

from electrum.gui.common_qt.util import QtEventListener, qt_event_listener

from .qewallet import QEWallet
from .qetypes import QEAmount
from .qetxfinalizer import mempool_depth_text


class QETxDetails(QObject, QtEventListener):
    _logger = get_logger(__name__)

    confirmRemoveLocalTx = pyqtSignal([str], arguments=['message'])
    txRemoved = pyqtSignal()
    saveTxError = pyqtSignal([str, str], arguments=['code', 'message'])
    saveTxSuccess = pyqtSignal()

    detailsChanged = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.register_callbacks()
        self.undo_when_gone()

        self._wallet = None  # type: Optional[QEWallet]
        self._txid = ''
        self._rawtx = ''
        self._label = ''
        # Platurum (BR-654, track labels plan v2 Р5): the wallet the shown tx was loaded from — labels are written there
        # only, even when the `wallet` binding (Daemon.currentWallet) has changed before the page is left
        self._label_wallet = None
        self._error = ''

        self._tx = None  # type: Optional[Transaction]

        self._status = ''
        self._amount = QEAmount()
        self._lnamount = QEAmount()
        self._fee = QEAmount()
        self._feerate_str = ''
        self._inputs = []
        self._outputs = []

        self._is_lightning_funding_tx = False
        self._can_bump = False
        self._can_dscancel = False
        self._can_broadcast = False
        self._can_cpfp = False
        self._can_save_as_local = False
        self._can_remove = False
        self._can_sign = False
        self._saved_state_text = ''  # BR-296 (plan v2 D9): the LOCAL commitment of a channel closed from its saved copy
        self._gated = False  # Platurum (BR-259, track open-gate): the funding tx of an opening that waits
        self._is_unrelated = False
        self._is_complete = False
        self._is_signed = False
        self._is_mined = False
        self._is_rbf_enabled = False
        self._is_removed = False
        self._lock_delay = 0
        self._sighash_danger = TxSighashDanger()

        self._mempool_depth = ''
        self._in_mempool = False

        self._date = ''
        self._timestamp = 0
        self._confirmations = 0
        self._header_hash = ''
        self._short_id = ""

    def on_destroy(self):
        self.unregister_callbacks()

    @qt_event_listener
    def on_event_verified(self, wallet, txid, info):
        if wallet == self._wallet.wallet and txid == self._txid:
            self._logger.debug(f'verified event for our txid {txid}')
            self.update(from_txid=self._tx is None)

    @qt_event_listener
    def on_event_new_transaction(self, wallet, tx):
        if wallet == self._wallet.wallet and tx.txid() == self._txid:
            self._logger.debug(f'new_transaction event for our txid {self._txid}')
            self.update(from_txid=self._tx is None)

    @qt_event_listener
    def on_event_adb_added_tx(self, adb, tx_hash, tx):
        # avoid staying on 'tx not found' for txs that don't touch the wallet
        if self._tx is None and adb == self._wallet.wallet.adb and tx_hash == self._txid:
            self._logger.debug(f'adb_added_tx event for our txid {tx_hash}')
            self.update(from_txid=True)

    @qt_event_listener
    def on_event_removed_transaction(self, wallet, tx):
        if wallet == self._wallet.wallet and tx.txid() == self._txid:
            self._logger.debug(f'removed my transaction {tx.txid()}')
            self._is_removed = True
            self.update()
            self.txRemoved.emit()

    @qt_event_listener
    def on_event_fee_histogram(self, histogram):
        if not self._wallet or not self._tx:
            return
        self.update()

    walletChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self) -> QEWallet:
        return self._wallet

    @wallet.setter
    def wallet(self, wallet: QEWallet):
        assert wallet is None or isinstance(wallet, QEWallet)
        if self._wallet != wallet:
            self._wallet = wallet
            self.walletChanged.emit()

    txidChanged = pyqtSignal()
    @pyqtProperty(str, notify=txidChanged)
    def txid(self):
        return self._txid

    @txid.setter
    def txid(self, txid: str):
        if self._txid != txid:
            self._logger.debug(f'txid set -> {txid}')
            self._label_wallet = self._wallet.wallet if self._wallet else None
            self._txid = txid
            self.txidChanged.emit()
            self.update(from_txid=True)

    @pyqtProperty(str, notify=detailsChanged)
    def rawtx(self):
        return self._rawtx

    @rawtx.setter
    def rawtx(self, rawtx: str):
        if self._rawtx != rawtx:
            self._logger.debug(f'rawtx set -> {rawtx}')
            self._rawtx = rawtx
            if not rawtx:
                return
            self._label_wallet = self._wallet.wallet if self._wallet else None
            old_txid = self._txid
            try:
                self._error = ''
                self._tx = tx_from_any(rawtx, deserialize=True)
            except Exception as e:
                self._logger.error(repr(e))
                self._tx = None
                self._txid = ''
                self.txidChanged.emit()
                self._error = _('Invalid transaction')
                self.detailsChanged.emit()
            else:
                self._txid = self._tx.txid()
                self._carry_label_from(old_txid)
                self.txidChanged.emit()
                self.update()

    def _carry_label_from(self, old_txid: str) -> None:
        """Platurum (BR-654 (b), track labels plan v2 Р3): «Bump fee» / «Cancel» put the new tx on this page
        (TxDetailsPage.qml BumpFeeDialog / CancelTxDialog onAccepted) before it is signed and sent: when it replaces the tx
        shown so far (a conflict — never a CPFP child), it takes that tx's label now (the core carries it again when the
        replacement enters the history; the rule is the same, Abstract_Wallet.carry_label_to_replacement)"""
        wallet = self._label_wallet
        if wallet is None or not old_txid or not self._txid or old_txid == self._txid:
            return
        try:
            conflicts = wallet.adb.get_conflicting_transactions(self._tx)
        except Exception as e:
            self._logger.warning(f'no label carried: the conflicts of the new tx are unknown: {type(e).__name__}: {e}')
            return
        if old_txid in conflicts:
            # BR-662 (track send-outcome plan v2 D7): the new tx (not stored yet) tells which invoices it still pays
            wallet.carry_label_to_replacement(self._txid, [old_txid], new_tx=self._tx)

    labelChanged = pyqtSignal()
    @pyqtProperty(str, notify=labelChanged)
    def label(self):
        return self._label

    @pyqtSlot(str)
    def setLabel(self, label: str):
        if label != self._label:
            wallet = self._label_wallet  # BR-654 (plan v2 Р5): the tx's own wallet, not the binding's current one
            if wallet is None:
                return
            if self._txid:  # else (legacy inputs, not signed yet) kept here until the txid is known (update())
                wallet.set_label(self._txid, label)  # written to the file at once (Abstract_Wallet.set_label, BR-654)
            self._label = label
            self.labelChanged.emit()

    @pyqtProperty(str, notify=detailsChanged)
    def status(self):
        return self._status

    @pyqtProperty(str, notify=detailsChanged)
    def warning(self):
        return self._sighash_danger.get_long_message()

    @pyqtProperty(str, notify=detailsChanged)
    def error(self):
        return self._error

    @pyqtProperty(QEAmount, notify=detailsChanged)
    def amount(self):
        return self._amount

    @pyqtProperty(QEAmount, notify=detailsChanged)
    def lnAmount(self):
        return self._lnamount

    @pyqtProperty(QEAmount, notify=detailsChanged)
    def fee(self):
        return self._fee

    @pyqtProperty(str, notify=detailsChanged)
    def feeRateStr(self):
        return self._feerate_str

    @pyqtProperty('QVariantList', notify=detailsChanged)
    def inputs(self):
        return self._inputs

    @pyqtProperty('QVariantList', notify=detailsChanged)
    def outputs(self):
        return self._outputs

    @pyqtProperty(bool, notify=detailsChanged)
    def isMined(self):
        return self._is_mined

    @pyqtProperty(bool, notify=detailsChanged)
    def isRemoved(self):
        return self._is_removed

    @pyqtProperty(str, notify=detailsChanged)
    def mempoolDepth(self):
        return self._mempool_depth

    @pyqtProperty(bool, notify=detailsChanged)
    def inMempool(self):
        return self._in_mempool

    @pyqtProperty(str, notify=detailsChanged)
    def date(self):
        return self._date

    @pyqtProperty(int, notify=detailsChanged)
    def timestamp(self):
        return self._timestamp

    @pyqtProperty(int, notify=detailsChanged)
    def confirmations(self):
        return self._confirmations

    @pyqtProperty(str, notify=detailsChanged)
    def shortId(self):
        return self._short_id

    @pyqtProperty(str, notify=detailsChanged)
    def headerHash(self):
        return self._header_hash

    @pyqtProperty(bool, notify=detailsChanged)
    def isLightningFundingTx(self):
        return self._is_lightning_funding_tx

    @pyqtProperty(bool, notify=detailsChanged)
    def canBump(self):
        return self._can_bump

    @pyqtProperty(bool, notify=detailsChanged)
    def canCancel(self):
        return self._can_dscancel

    @pyqtProperty(bool, notify=detailsChanged)
    def canBroadcast(self):
        return self._can_broadcast

    @pyqtProperty(bool, notify=detailsChanged)
    def canCpfp(self):
        return self._can_cpfp

    @pyqtProperty(bool, notify=detailsChanged)
    def canSaveAsLocal(self):
        return self._can_save_as_local

    @pyqtProperty(bool, notify=detailsChanged)
    def canRemove(self):
        return self._can_remove

    def _is_gated(self) -> bool:
        if not self._is_lightning_funding_tx or not self._txid:
            return False
        try:
            from .qechannelgate import held_funding_txids
            return self._txid in held_funding_txids(self._wallet.wallet)
        except Exception:
            self._logger.exception('channel gate: the transaction page')
            return True  # unknown: withheld (the safe side)

    def _refuse_gated(self, what: str) -> bool:
        """the slots refuse too (a QML that shows an action anyway cannot bypass the gate)"""
        if self._wallet is not None and self._tx is not None and self._is_gated():
            self._logger.info(f'{what}: refused, the opening waits for its channel backup')
            return True
        return False

    @pyqtProperty(bool, notify=detailsChanged)
    def gated(self):
        return self._gated

    def _saved_state_line(self) -> str:
        """BR-296 (plan v2 D9, check v2 E2): for a LOCAL tx only — the line of a published commitment from a channel's
        saved copy (the wallet sends it itself; under a proof, sending it gives the node the channel), '' for any other
        tx. The stored entries are matched by txid first; the core's check runs only for the one match (it returns
        before building anything for a published entry). An error → withheld with the plain line (the safe side)."""
        if not self._txid or self._wallet is None or self._wallet.wallet.lnworker is None:
            return ''
        try:
            if self._wallet.wallet.adb.get_tx_height(self._txid).height() != TX_HEIGHT_LOCAL:
                return ''
            lw = self._wallet.wallet.lnworker
            for h, entry in list(lw.db.get_dict('imported_channel_states').items()):
                pub = (entry or {}).get('published') or {}
                # fix1 F-A1: ANY entry of this txid — a commitment the core WITHDREW (its raw cleared) can come back as a
                # LOCAL tx from a server's mempool; sending it is what the withdraw was for
                if pub.get('txid') != self._txid:
                    continue
                cid = bytes.fromhex(h)
                from .qechanneldetails import from_state_progress_text, from_state_reason_text
                cb = lw.channel_backups.get(cid)
                node = (lw.lnpeermgr.get_node_alias(cb.node_id) or cb.node_id.hex()[:16]) if cb else h[:16]
                if lw.check_close_from_saved_state(cid).refusal == 'proven':
                    return from_state_progress_text('proven', node)
                if pub.get('state') not in ('signed', 'sent', 'not_accepted'):
                    return from_state_progress_text('withdrawn', node,
                                                    reason=from_state_reason_text(pub.get('reason'), node))
                return _('This is the closing transaction of a channel from its saved copy: the wallet sends it by '
                         'itself.', context='ChannelBackup')
            # BR-306 (track state-justice, plan v1 D5): a txid this wallet signed from a copy whose entry no longer holds
            # it (the backup removed, at REDEEMED, a fresh import, a newer signature) — kept in the floor, closed for good;
            # the line names the node the floor kept, never the channel id
            kept = lw.saved_state_signed(self._txid)
            if kept is not None:
                from .qechanneldetails import from_state_progress_text
                node_hex = kept.get('node') or ''
                try:
                    alias = lw.lnpeermgr.get_node_alias(bytes.fromhex(node_hex)) if node_hex else None
                except Exception:
                    alias = None
                node = alias or node_hex[:16] or kept['cid'][:16]
                if kept['cid'] in lw.db.get_dict('imported_channel_proofs'):
                    return from_state_progress_text('proven', node)
                # BR-321: no reason of the withdraw here — the copy is gone, and every reason's advice (Request
                # Force-close, try again) points at a step no longer possible; the line stays non-empty
                return from_state_progress_text('withdrawn_kept', node)
        except Exception:
            self._logger.exception('saved state: the transaction page')
            return _('This is the closing transaction of a channel from its saved copy: the wallet sends it by '
                     'itself.', context='ChannelBackup')
        return ''

    def _refuse_saved_state(self, what: str) -> bool:
        """the slots refuse too: a QML that shows Broadcast or Share anyway cannot send or export the commitment"""
        if self._wallet is not None and self._tx is not None and self._saved_state_line():
            self._logger.info(f'{what}: refused, the closing transaction from a saved copy is sent by the wallet')
            return True
        return False

    @pyqtProperty(str, notify=detailsChanged)
    def savedStateText(self):
        return self._saved_state_text

    @pyqtProperty(str, notify=detailsChanged)
    def gateText(self):
        return _('Waiting for the channel backup: not sent yet.', context='ChannelBackup') if self._gated else ''

    @pyqtProperty(bool, notify=detailsChanged)
    def canSign(self):
        return self._can_sign

    @pyqtProperty(bool, notify=detailsChanged)
    def isUnrelated(self):
        return self._is_unrelated

    @pyqtProperty(bool, notify=detailsChanged)
    def isComplete(self):
        return self._is_complete

    @pyqtProperty(bool, notify=detailsChanged)
    def isSigned(self):
        """Platurum: there is a signature in it, of one input at least"""
        return self._is_signed

    @pyqtProperty(bool, notify=detailsChanged)
    def isRbfEnabled(self):
        return self._is_rbf_enabled

    @pyqtProperty(int, notify=detailsChanged)
    def lockDelay(self):
        return self._lock_delay

    @pyqtProperty(bool, notify=detailsChanged)
    def shouldConfirm(self):
        return self._sighash_danger.needs_confirm()

    def update(self, from_txid: bool = False):
        assert self._wallet

        if self._is_removed:
            self._logger.debug('tx removed, disable gui options')
            self._can_broadcast = False
            self._can_bump = False
            self._can_dscancel = False
            self._can_cpfp = False
            self._can_save_as_local = False
            self._can_remove = False
            self._can_sign = False
            self._mempool_depth = ''
            self._status = _('removed')
            self.detailsChanged.emit()
            return

        if from_txid:
            self._tx = self._wallet.wallet.db.get_transaction(self._txid)
            if self._tx is None:
                self._error = _('Transaction not found')
                self.detailsChanged.emit()
                return
        elif (txid := self._tx.txid()) != self._txid:
            # a tx with legacy inputs only gets a txid once it is fully signed
            self._txid = txid
            self.txidChanged.emit()
            if txid and self._label and self._label_wallet:  # entered while the txid was unknown, so not saved yet
                self._label_wallet.set_label(txid, self._label)

        self._error = ''

        self._logger.debug('adding info from wallet')
        self._tx.add_info_from_wallet(self._wallet.wallet)
        if not self._tx.is_complete() and self._tx.is_missing_info_from_network():
            Network.run_from_another_thread(
                self._tx.add_info_from_network(self._wallet.wallet.network, timeout=10))  # FIXME is this needed?...

        sm = self._wallet.wallet.lnworker.swap_manager if self._wallet.wallet.lnworker else None

        self._inputs = list(map(lambda x: {
            'short_id': x.prevout.short_name(),
            'prevout_txid': x.prevout.txid.hex() if self._wallet.wallet.db.get_transaction(x.prevout.txid.hex()) is not None else None,
            'value': x.value_sats(),
            'address': x.address,
            'is_mine': self._wallet.wallet.is_mine(x.address),
            'is_change': self._wallet.wallet.is_change(x.address),
            'is_swap': False if not sm else sm.is_lockup_address_for_a_swap(x.address) or x.address == DummyAddress.SWAP,
            'is_accounting': self._wallet.wallet.is_accounting_address(x.address)
        }, self._tx.inputs()))
        self._outputs = list(map(lambda x: {
            'address': x.get_ui_address_str(),
            'value': QEAmount(amount_sat=x.value),
            'short_id': '',  # TODO
            'is_mine': self._wallet.wallet.is_mine(x.get_ui_address_str()),
            'is_change': self._wallet.wallet.is_change(x.get_ui_address_str()),
            'is_billing': self._wallet.wallet.is_billing_address(x.get_ui_address_str()),
            'is_swap': False if not sm else sm.is_lockup_address_for_a_swap(x.get_ui_address_str()) or x.get_ui_address_str() == DummyAddress.SWAP,
            'is_accounting': self._wallet.wallet.is_accounting_address(x.get_ui_address_str())
        }, self._tx.outputs()))

        txinfo = self._wallet.wallet.get_tx_info(self._tx)

        self._logger.debug(repr(txinfo))

        # can be None if outputs unrelated to wallet seed,
        # e.g. to_local local_force_close commitment CSV-locked p2wsh script
        if txinfo.amount is None:
            self._amount.satsInt = 0
        else:
            self._amount.satsInt = txinfo.amount

        self._status = txinfo.status
        self._fee.satsInt = txinfo.fee

        self._feerate_str = ""
        if txinfo.fee is not None:
            size = self._tx.estimated_size()
            fee_per_kb = txinfo.fee / size * 1000
            self._feerate_str = self._wallet.wallet.config.format_fee_rate(fee_per_kb)

        self._sighash_danger = TxSighashDanger()

        self._lock_delay = 0
        self._in_mempool = False
        self._is_mined = False if not txinfo.tx_mined_status else txinfo.tx_mined_status.height() > 0
        if self._is_mined:
            self.update_mined_status(txinfo.tx_mined_status)
        else:
            if txinfo.tx_mined_status.height() in [TX_HEIGHT_UNCONFIRMED, TX_HEIGHT_UNCONF_PARENT]:
                # BR-138: the depth an isolate while the app is mirrored (the phone's form of depth_tooltip)
                self._mempool_depth = mempool_depth_text(self._wallet.wallet.config, txinfo.mempool_depth_bytes)
                self._in_mempool = True
            elif txinfo.tx_mined_status.height() == TX_HEIGHT_FUTURE:
                self._lock_delay = txinfo.tx_mined_status.wanted_height - self._wallet.wallet.adb.get_local_height()
            if isinstance(self._tx, PartialTransaction):
                self._sighash_danger = self._wallet.wallet.check_sighash(self._tx)

        if self._wallet.wallet.lnworker and self._txid:  # no txid yet for an unsigned tx with legacy inputs
            # Calling wallet.get_full_history here is inefficient.
            # We should probably pass the tx_item to the constructor.
            full_history = self._wallet.wallet.get_full_history()
            item = full_history.get('group:' + self._txid)
            self._lnamount.satsInt = int(item['ln_value'].value) if item else 0
        else:
            self._lnamount.satsInt = 0

        self._is_complete = self._tx.is_complete()
        self._is_signed = self._is_complete or any(
            txin.is_complete() or txin.sigs_ecdsa or txin.tap_key_sig for txin in self._tx.inputs())
        self._is_rbf_enabled = self._tx.is_rbf_enabled()
        self._is_unrelated = txinfo.amount is None and self._lnamount.isEmpty
        self._is_lightning_funding_tx = txinfo.is_lightning_funding_tx
        self._can_broadcast = txinfo.can_broadcast
        self._can_bump = txinfo.can_bump
        self._can_dscancel = txinfo.can_dscancel
        self._can_cpfp = txinfo.can_cpfp
        self._can_save_as_local = txinfo.can_save_as_local
        self._can_remove = txinfo.can_remove
        self._can_sign = (
            not self._is_complete
            and self._wallet.wallet.can_sign(self._tx)
            and not self._sighash_danger.needs_reject()
        )
        # Platurum (BR-259, track open-gate, plan v2 Р10, design §10 Д2): the funding tx of an own opening that waits
        # for its channel backup: Sign, Sign and broadcast, Broadcast, Share/export and Remove are all withheld
        self._gated = self._is_gated()
        if self._gated:
            self._can_sign = self._can_broadcast = self._can_remove = False
        # BR-296 (plan v2 D9, E4): the LOCAL commitment from a saved copy — no Broadcast, no Share/export
        self._saved_state_text = self._saved_state_line()
        if self._saved_state_text:
            self._can_broadcast = False

        self.detailsChanged.emit()

        if self._txid:
            label = self._wallet.wallet.get_label_for_txid(self._txid)
            if self._label != label:
                self._label = label
                self.labelChanged.emit()

    def update_mined_status(self, tx_mined_info: TxMinedInfo):
        self._mempool_depth = ''
        self._date = format_time(tx_mined_info.timestamp)
        self._timestamp = tx_mined_info.timestamp
        self._confirmations = tx_mined_info.conf
        self._header_hash = tx_mined_info.header_hash
        self._short_id = tx_mined_info.short_id() or ""

    @pyqtSlot()
    def signAndBroadcast(self):
        self._sign(broadcast=True)

    @pyqtSlot()
    def sign(self):
        self._sign(broadcast=False)

    def _sign(self, broadcast):
        if self._refuse_gated('sign'):
            return
        # TODO: connecting/disconnecting signal handlers here is hmm
        try:
            if broadcast:
                self._wallet.broadcastSucceeded.disconnect(self.onBroadcastSucceeded)
                self._wallet.broadcastFailed.disconnect(self.onBroadcastFailed)
        except Exception:
            pass

        if broadcast:
            self._wallet.broadcastSucceeded.connect(self.onBroadcastSucceeded)
            self._wallet.broadcastFailed.connect(self.onBroadcastFailed)
            self._wallet.sign_and_broadcast(self._tx, on_success=self.on_signed_tx)
        else:
            self._wallet.sign(self._tx, on_success=self.on_signed_tx)

        # side-effect: signing updates self._tx
        # we rely on this for broadcast

    def on_signed_tx(self, tx: Transaction):
        self._logger.debug('on_signed_tx')
        self.update()

    @pyqtSlot()
    def broadcast(self):
        assert self._tx.is_complete()
        if self._refuse_gated('broadcast') or self._refuse_saved_state('broadcast'):
            return

        try:
            self._wallet.broadcastFailed.disconnect(self.onBroadcastFailed)
        except Exception:
            pass
        self._wallet.broadcastFailed.connect(self.onBroadcastFailed)

        self._can_broadcast = False
        self.detailsChanged.emit()

        self._wallet.broadcast(self._tx)

    @pyqtSlot(str)
    def onBroadcastSucceeded(self, txid):
        if txid != self._txid:
            return

        self._logger.debug('onBroadcastSucceeded')
        try:
            self._wallet.broadcastSucceeded.disconnect(self.onBroadcastSucceeded)
        except Exception:
            pass

        self._can_broadcast = False
        self.detailsChanged.emit()

    @pyqtSlot(str, str, str)
    def onBroadcastFailed(self, txid, code, reason):
        if txid != self._txid:
            return

        try:
            self._wallet.broadcastFailed.disconnect(self.onBroadcastFailed)
        except Exception:
            pass

        self._can_broadcast = True
        self.detailsChanged.emit()

    @pyqtSlot()
    @pyqtSlot(bool)
    def removeLocalTx(self, confirm=False):
        if self._refuse_gated('remove'):
            return
        assert self._can_remove, 'cannot remove'
        txid = self._txid
        assert txid, 'txid unset'

        if not confirm:
            num_child_txs = len(self._wallet.wallet.adb.get_depending_transactions(txid))
            question = _("Are you sure you want to remove this transaction?")
            if num_child_txs > 0:
                question = (
                    ngettext("Are you sure you want to remove this transaction and {} child transaction?",
                             "Are you sure you want to remove this transaction and {} child transactions?",
                             num_child_txs)
                    .format(num_child_txs))
            self.confirmRemoveLocalTx.emit(question)
            return

        self._wallet.wallet.adb.remove_transaction(txid)
        self._wallet.wallet.save_db()

        # NOTE: from here, the tx/txid is unknown and all properties are invalid.
        # UI should close TxDetails and avoid interacting with this qetxdetails instance.
        self._tx = None

    @pyqtSlot()
    def save(self):
        if not self._tx:
            return

        if self._wallet.save_tx(self._tx):
            self._can_save_as_local = False
            self._can_remove = True
            self.detailsChanged.emit()

    @pyqtSlot(result='QVariantList')
    def getSerializedTx(self):
        if self._refuse_gated('export') or self._refuse_saved_state('export'):
            return []
        txqr = self._tx.to_qr_data()
        label = ""
        if txid := self._tx.txid():
            label = self._wallet.wallet.get_label_for_txid(txid)
        return [str(self._tx), txqr[0], txqr[1], label]
