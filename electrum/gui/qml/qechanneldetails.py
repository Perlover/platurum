import threading
from enum import IntEnum
from typing import Optional, TYPE_CHECKING

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, pyqtEnum, QVariant

from electrum.i18n import _, ngettext
from electrum.gui import messages
from electrum.logging import get_logger
from electrum.lnutil import LOCAL, REMOTE
from electrum.lnchannel import ChanCloseOption, ChannelState, AbstractChannel, Channel, ChannelBackup
from electrum.util import format_short_id, event_listener

from electrum.gui.common_qt.util import QtEventListener, ignore_if_destroyed

from .auth import AuthMixin, auth_protect
from .qewallet import QEWallet
from .qetypes import QEAmount
from . import platurum_messages

if TYPE_CHECKING:
    from electrum.wallet import Abstract_Wallet


class QEChannelDetails(AuthMixin, QObject, QtEventListener):
    _logger = get_logger(__name__)

    @pyqtEnum
    class State(IntEnum):  # subset, only ones we currently need in UI
        Closed = ChannelState.CLOSED
        Redeemed = ChannelState.REDEEMED

    channelChanged = pyqtSignal()
    # Platurum (BR-163): the status and the figures the page's rows take from the wallet's money snapshot (the same as
    # their explanation windows); emitted on channelChanged AND on the wallet's balanceChanged (which follows the
    # snapshot's move on every channel event), so a row and an open window converge on the same snapshot
    walletStatusChanged = pyqtSignal()
    channelCloseSuccess = pyqtSignal()
    channelCloseFailed = pyqtSignal([str], arguments=['message'])
    isClosingChanged = pyqtSignal()
    trampolineFrozenInGossipMode = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        # fix round 1 (review B F3): the close dialog has a QEChannelDetails of its own — the page's object hears
        # every new outcome of a close request of its channel (its «… did not answer» / «Retry» go after a Retry)
        from .qechannelrestore import relay
        relay().requestNoted.connect(self._on_request_noted)

        self._wallet = None  # type: Optional[QEWallet]
        self._channelid = None  # type: Optional[str]
        self._channel = None  # type: Optional[AbstractChannel]

        self._capacity = QEAmount()
        self._local_capacity = QEAmount()
        self._remote_capacity = QEAmount()
        self._can_receive = QEAmount()
        self._can_send = QEAmount()
        self._can_send_shown = QEAmount()
        self._can_receive_shown = QEAmount()
        self._is_closing = False
        # Platurum (BR-179): set here, so the destroyed handler of a page that never had a wallet reads a Python
        # attribute, not the deleted C++ object (which raised there and left the event listeners registered)
        self._followed = None  # type: Optional[QEWallet]

        self.channelChanged.connect(self.walletStatusChanged)
        self.register_callbacks()
        self.destroyed.connect(lambda: self.on_destroy())

    @event_listener
    def on_event_channel(self, wallet: 'Abstract_Wallet', channel: 'AbstractChannel'):
        # Platurum (BR-179): a page without a wallet (not set yet, or let go) has no channel of that wallet to refresh.
        # The field is read once: this runs on the asyncio thread, the wallet setter on the GUI thread
        qw = self._wallet
        if qw is None:
            return
        if wallet == qw.wallet and self._channelid == channel.channel_id.hex():
            self.channelChanged.emit()

    def on_destroy(self):
        self._follow_wallet(None)
        self.unregister_callbacks()

    def _follow_wallet(self, wallet: Optional[QEWallet]):
        """re-emit the wallet's balanceChanged as walletStatusChanged (BR-163); the former wallet let go (it may be
        gone already: its C++ object deleted)"""
        old = getattr(self, '_followed', None)
        if old is not None:
            try:
                old.balanceChanged.disconnect(self.walletStatusChanged)
            except (TypeError, RuntimeError):
                pass
        self._followed = None
        if wallet is not None:
            try:
                wallet.balanceChanged.connect(self.walletStatusChanged)
                self._followed = wallet
            except (TypeError, RuntimeError, AttributeError):
                pass

    walletChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self) -> QEWallet:
        return self._wallet

    @wallet.setter
    def wallet(self, wallet: QEWallet):
        assert wallet is None or isinstance(wallet, QEWallet)
        if self._wallet != wallet:
            self._wallet = wallet
            self._follow_wallet(wallet)
            self.walletChanged.emit()
            self.walletStatusChanged.emit()

    channelidChanged = pyqtSignal()
    @pyqtProperty(str, notify=channelidChanged)
    def channelid(self) -> str:
        return self._channelid

    @channelid.setter
    def channelid(self, channelid: str):
        if self._channelid != channelid:
            self._channelid = channelid
            if channelid:
                self.load()
            self.channelidChanged.emit()

    def load(self):
        lnchannels = self._wallet.wallet.lnworker.get_channel_objects()
        for channel in lnchannels.values():
            if self._channelid == channel.channel_id.hex():
                self._channel = channel
                self.channelChanged.emit()

    @pyqtProperty(str, notify=channelChanged)
    def name(self) -> str:
        if not self._channel:
            return ''
        return self._wallet.wallet.lnworker.lnpeermgr.get_node_alias(self._channel.node_id) or ''

    @pyqtProperty(str, notify=channelChanged)
    def pubkey(self) -> str:
        return self._channel.node_id.hex()

    @pyqtProperty(str, notify=channelChanged)
    def shortCid(self) -> str:
        return self._channel.short_id_for_GUI()

    @pyqtProperty(str, notify=channelChanged)
    def localScidAlias(self) -> str:
        lsa = self._channel.get_local_scid_alias()
        return format_short_id(lsa) if lsa else ''

    @pyqtProperty(str, notify=channelChanged)
    def remoteScidAlias(self) -> str:
        rsa = self._channel.get_remote_scid_alias()
        return format_short_id(rsa) if rsa else ''

    @pyqtProperty(str, notify=channelChanged)
    def currentFeerate(self) -> str:
        if self._channel.is_backup():
            return ''
        assert isinstance(self._channel, Channel)
        return self._wallet.wallet.config.format_fee_rate(4 * self._channel.get_latest_feerate(LOCAL))

    @pyqtProperty(str, notify=channelChanged)
    def state(self) -> str:
        return self._channel.get_state_for_GUI()

    @pyqtProperty(str, notify=channelChanged)
    def stateText(self) -> str:
        """Platurum (BR-214): the state as the page shows it (state stays the core's value the QML compares)"""
        return platurum_messages.channel_state_text(self._channel.get_state_for_GUI())

    @pyqtProperty(int, notify=channelChanged)
    def stateCode(self) -> ChannelState:
        return self._channel.get_state()

    @pyqtProperty(str, notify=channelChanged)
    def initiator(self) -> str:
        if self._channel.is_backup():
            return ''
        assert isinstance(self._channel, Channel)
        # Platurum (BR-66): translated, in the context of the row's label (ChannelDetails 'Initiator')
        return _('Local', context='ChannelDetails') if self._channel.constraints.is_initiator \
            else _('Remote', context='ChannelDetails')

    @pyqtProperty('QVariantMap', notify=channelChanged)
    def fundingOutpoint(self) -> dict:
        outpoint = self._channel.funding_outpoint
        return {
            'txid': outpoint.txid,
            'index': outpoint.output_index
        }

    @pyqtProperty(str, notify=channelChanged)
    def closingTxid(self) -> str:
        if not self._channel.is_closed():
            return ''
        item = self._channel.get_closing_height()
        if item:
            closing_txid, closing_height, timestamp = item
            return closing_txid
        else:
            return ''

    @pyqtProperty(QEAmount, notify=channelChanged)
    def capacity(self) -> QEAmount:
        self._capacity.copyFrom(QEAmount(amount_sat=self._channel.get_capacity()))
        return self._capacity

    @pyqtProperty(QEAmount, notify=channelChanged)
    def localCapacity(self) -> QEAmount:
        if not self._channel.is_backup():
            self._local_capacity.copyFrom(QEAmount(amount_msat=self._channel.balance(LOCAL)))
        return self._local_capacity

    @pyqtProperty(QEAmount, notify=channelChanged)
    def remoteCapacity(self) -> QEAmount:
        if not self._channel.is_backup():
            self._remote_capacity.copyFrom(QEAmount(amount_msat=self._channel.balance(REMOTE)))
        return self._remote_capacity

    @pyqtProperty(QEAmount, notify=channelChanged)
    def canSend(self) -> QEAmount:
        if not self._channel.is_backup():
            self._can_send.copyFrom(QEAmount(amount_msat=self._channel.available_to_spend(LOCAL)))
        return self._can_send

    @pyqtProperty(QEAmount, notify=channelChanged)
    def canReceive(self) -> QEAmount:
        if not self._channel.is_backup():
            self._can_receive.copyFrom(QEAmount(amount_msat=self._channel.available_to_spend(REMOTE)))
        return self._can_receive

    # --- Platurum (BR-163): from the wallet's money snapshot, the same as the explanation windows of the rows ---
    @pyqtProperty('QVariantMap', notify=walletStatusChanged)
    def walletStatus(self) -> dict:
        """QEWallet.money_channel(): {local: {status, L}, send: {reason, field, gives, closingNote, card}, recv: …};
        {} when the snapshot has nothing for this channel (the rows then keep their former rule, without ⓘ)"""
        if self._wallet is None or not self._channelid:
            return {}
        return self._wallet.money_channel(self._channelid)

    def _shown(self, amount: QEAmount, side: str, fallback) -> QEAmount:
        m = self.walletStatus.get(side) if self._channel is not None else None
        msat = m.get('gives') if m else None
        if msat is None and self._channel is not None and not self._channel.is_backup():
            msat = fallback()   # no row in the snapshot (REDEEMED, an error): what the page showed before
        amount.copyFrom(QEAmount(amount_msat=msat or 0))
        return amount

    @pyqtProperty(QEAmount, notify=walletStatusChanged)
    def canSendShown(self) -> QEAmount:
        """the channel's "Can send" row: available_to_spend(LOCAL) as the wallet's snapshot holds it (its window's
        total); canSend stays the direct read (the bar, the classic page)"""
        return self._shown(self._can_send_shown, 'send', lambda: self._channel.available_to_spend(LOCAL))

    @pyqtProperty(QEAmount, notify=walletStatusChanged)
    def canReceiveShown(self) -> QEAmount:
        return self._shown(self._can_receive_shown, 'recv', lambda: self._channel.available_to_spend(REMOTE))

    @pyqtProperty(bool, notify=channelChanged)
    def frozenForSending(self) -> bool:
        return self._channel.is_frozen_for_sending()

    @pyqtProperty(bool, notify=channelChanged)
    def frozenForReceiving(self) -> bool:
        return self._channel.is_frozen_for_receiving()

    @pyqtProperty(str, notify=channelChanged)
    def channelType(self) -> str:
        # Platurum (BR-62): the type of a backup channel translated (the page's own context, ChannelDetails)
        return self._channel.storage['channel_type'].name_minimal if 'channel_type' in self._channel.storage \
            else _('Channel Backup', context='ChannelDetails')

    @pyqtProperty(bool, notify=channelChanged)
    def isOpen(self) -> bool:
        return self._channel.is_open()

    @pyqtProperty(bool, notify=channelChanged)
    def canClose(self) -> bool:
        return self.canCoopClose or self.canLocalForceClose or self.canRequestForceClose

    @pyqtProperty(bool, notify=channelChanged)
    def canCoopClose(self) -> bool:
        return ChanCloseOption.COOP_CLOSE in self._channel.get_close_options()

    @pyqtProperty(bool, notify=channelChanged)
    def canLocalForceClose(self) -> bool:
        return ChanCloseOption.LOCAL_FCLOSE in self._channel.get_close_options()

    @pyqtProperty(bool, notify=channelChanged)
    def canRequestForceClose(self) -> bool:
        return ChanCloseOption.REQUEST_REMOTE_FCLOSE in self._channel.get_close_options()

    @pyqtProperty(bool, notify=channelChanged)
    def canDelete(self) -> bool:
        return self._channel.can_be_deleted()

    @pyqtProperty(str, notify=channelChanged)
    def messageForceClose(self) -> str:
        return messages.MSG_REQUEST_FORCE_CLOSE.strip()

    @pyqtProperty(str, notify=channelChanged)
    def messageForceCloseBackup(self):
        return ' '.join([
            ngettext('If you force-close this channel, the funds you have in it will not be available for {} block.',
                     'If you force-close this channel, the funds you have in it will not be available for {} blocks.',
                     self.toSelfDelay).format(self.toSelfDelay),
            _('During that time, funds will not be recoverable from your seed, and may be lost if you lose your device.'),
            _('To prevent that, please save this channel backup.'),
            _('It may be imported in another wallet with the same seed.')
        ])

    @pyqtProperty(bool, notify=channelChanged)
    def isBackup(self):
        return self._channel.is_backup()

    # Platurum (BR-259, track restore-lightning, plan v2 Р9): the last close request of a backup in this process —
    # 'offline' shows [restore.offline] and «Retry» on the channel page
    backupRequestChanged = pyqtSignal()

    @pyqtProperty(str, notify=backupRequestChanged)
    def backupRequestState(self):
        if not self.isBackup:
            return ''
        from .qechannelrestore import request_state
        return request_state(self._wallet_path(), self._channel.channel_id)

    @pyqtProperty(str, notify=backupRequestChanged)
    def backupOfflineText(self):
        return self._offline_text()

    @pyqtSlot(str, str)
    def _on_request_noted(self, path, cid_hex):
        if self._channel is None or self._wallet is None or not self.isBackup:
            return
        if cid_hex == self._channel.channel_id.hex() and path == (self._wallet_path() or ''):
            self.backupRequestChanged.emit()

    def _wallet_path(self):
        storage = getattr(self._wallet.wallet, 'storage', None)
        return getattr(storage, 'path', None)

    def _offline_text(self) -> str:
        node_id = self._channel.node_id
        try:
            alias = self._wallet.wallet.lnworker.lnpeermgr.get_node_alias(node_id)
        except Exception:
            alias = None
        return _('{} did not answer. Try again later.', context='ChannelBackup').format(alias or node_id.hex()[:16])

    @pyqtProperty(str, notify=channelChanged)
    def backupType(self):
        if not self.isBackup:
            return ''
        assert isinstance(self._channel, ChannelBackup)
        return 'imported' if self._channel.is_imported else 'on-chain'

    @pyqtProperty(int, notify=channelChanged)
    def toSelfDelay(self):
        return self._channel.config[REMOTE].to_self_delay

    @pyqtProperty(bool, notify=isClosingChanged)
    def isClosing(self):
        # Note: isClosing only applies to a closing action started by this instance, not
        # whether the channel is closing
        return self._is_closing

    @pyqtSlot()
    def freezeForSending(self):
        assert isinstance(self._channel, Channel)
        lnworker = self._channel.lnworker
        if lnworker.channel_db or lnworker.is_trampoline_peer(self._channel.node_id):
            self._channel.set_frozen_for_sending(not self.frozenForSending)
            self.channelChanged.emit()
        else:
            self._logger.debug(messages.MSG_NON_TRAMPOLINE_CHANNEL_FROZEN_WITHOUT_GOSSIP)
            self.trampolineFrozenInGossipMode.emit()

    @pyqtSlot()
    def freezeForReceiving(self):
        assert isinstance(self._channel, Channel)
        lnworker = self._channel.lnworker
        if lnworker.channel_db or lnworker.is_trampoline_peer(self._channel.node_id):
            self._channel.set_frozen_for_receiving(not self.frozenForReceiving)
            self.channelChanged.emit()
        else:
            self._logger.debug(messages.MSG_NON_TRAMPOLINE_CHANNEL_FROZEN_WITHOUT_GOSSIP)

    @pyqtSlot(str)
    def closeChannel(self, closetype):
        self.do_close_channel(closetype)

    @auth_protect(message=_('Close Lightning channel?'))
    def do_close_channel(self, closetype: str):
        channel_id = self._channel.channel_id

        @ignore_if_destroyed(self)
        def handle_result(success: bool, msg: str = ''):
            if success:
                self.channelCloseSuccess.emit()
            else:
                self.channelCloseFailed.emit(msg)

            self._is_closing = False
            self.isClosingChanged.emit()
            self.backupRequestChanged.emit()

        from electrum.lnworker import ChannelBackupPeerUnreachable
        from .qechannelrestore import note_request, REQUEST_SENT, REQUEST_OFFLINE, REQUEST_FAILED
        is_backup = self.isBackup
        path = self._wallet_path()

        def do_close():
            try:
                self._is_closing = True
                self.isClosingChanged.emit()
                if closetype == 'remote_force':
                    self._wallet.wallet.network.run_from_another_thread(self._wallet.wallet.lnworker.request_force_close(channel_id))
                elif closetype == 'local_force':
                    self._wallet.wallet.network.run_from_another_thread(self._wallet.wallet.lnworker.force_close_channel(channel_id))
                else:
                    self._wallet.wallet.network.run_from_another_thread(self._wallet.wallet.lnworker.close_channel(channel_id))
                self._logger.debug('Channel close successful')
                if is_backup and closetype == 'remote_force':
                    note_request(path, channel_id, REQUEST_SENT)
                handle_result(True)
            except ChannelBackupPeerUnreachable:
                # Platurum (BR-259, track restore-lightning, plan v2 Р6): the node did not answer — a person's text, «Retry»
                self._logger.info('Could not close channel: the node of the backup did not answer')
                if is_backup:
                    note_request(path, channel_id, REQUEST_OFFLINE)
                handle_result(False, self._offline_text())
            except Exception as e:
                self._logger.exception("Could not close channel: " + repr(e))
                if is_backup and closetype == 'remote_force':
                    note_request(path, channel_id, REQUEST_FAILED)
                handle_result(False, _('Could not close channel: ') + str(e))  # never repr(e) to a person

        threading.Thread(target=do_close, daemon=True).start()

    @pyqtSlot()
    def deleteChannel(self):
        if self.isBackup:
            self._wallet.wallet.lnworker.remove_channel_backup(self._channel.channel_id)
        else:
            self._wallet.wallet.lnworker.remove_channel(self._channel.channel_id)

    @pyqtSlot(result=str)
    def channelBackup(self):
        return self._wallet.wallet.lnworker.export_channel_backup(self._channel.channel_id)

    @pyqtSlot(result=str)
    def channelBackupHelpText(self):
        return platurum_messages.message('MSG_LN_EXPLAIN_SCB_BACKUPS')  # Platurum wording
