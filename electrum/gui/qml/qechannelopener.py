import asyncio
import random
import threading
import time
from concurrent.futures import CancelledError
from asyncio.exceptions import TimeoutError
from typing import Optional, Tuple
import electrum_ecc as ecc

from PyQt6 import sip
from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, QTimer, QVariant

from electrum.i18n import _
from electrum.gui import messages
from electrum.gui.common_qt.util import ignore_if_destroyed
from electrum.util import get_asyncio_loop, NotEnoughFunds
from electrum.lnutil import MIN_FUNDING_SAT
from electrum.lntransport import (extract_nodeid, split_host_port, ConnStringFormatError, LNPeerAddr, HandshakeFailed,
                                  LightningPeerConnectionClosed)
from electrum.interface import GracefulDisconnect
from electrum.bitcoin import DummyAddress
from electrum.lnworker import hardcoded_trampoline_nodes, ErrorAddingPeer
from electrum.lnpeer import LN_P2P_NETWORK_TIMEOUT
from electrum.logging import get_logger
from electrum.transaction import PartialTransaction

from .auth import AuthMixin, auth_protect
from .qechannelgate import ChannelOpeningCancelled, ChannelOpeningNotSent, GateStopped  # Platurum (BR-399)
from .qechannelbackup import WalletStopped  # Platurum (BR-412)
from .qetxfinalizer import QETxFinalizer
from .qetxdetails import QETxDetails
from .qetypes import QEAmount
from .qewallet import QEWallet, funding_coins, can_fund_channel, funding_note  # Platurum (BR-372)
from .qepeersuggestion import (MapNotLoaded, NodeEntry, top_candidates, pick, build_alias_index, search, tor_proxy_of,
                               completion_of, failed_nodes, record_failure, clear_failure)


def _channel_sat(tx: PartialTransaction) -> int:
    """the channel's size in a funding transaction: its channel output (not every output: the change and the
    LN_UTXO_RESERVE output stay the wallet's)"""
    return tx.output_value_for_address(DummyAddress.CHANNEL)


def _mktx_max_channel(lnworker, config, *, coins, node_id: bytes, fee_policy) -> PartialTransaction:
    """Platurum (BR-79, plan v2 + edit E14 of track max-channel): the funding transaction of Max: the lesser of
    everything (minus the fee and the LN_UTXO_RESERVE the wallet keeps) and the channel size limit, at this one
    fee_policy object, so every rebuild of the confirmation screen applies it again.
    '!' first; at most the limit -> that transaction. Above it: the limit with the coins chosen freely (the coin chooser
    prefers confirmed coins and leaves the rest alone); only when that choice cannot keep the reserve (NotEnoughFunds:
    an LN_UTXO_RESERVE-sized coin bucketed with a needed one, or coins just under the reserve left unspent while a
    sub-dust change goes to the fee) -> the limit on the inputs of '!' as forced inputs, through mktx_for_open_channel
    like the other two builds (it keeps RBF off and the deterministic locktime, the funding key's entropy). That build
    cannot fail while the fee is non-decreasing in size (a FIXED fee included) and LN_UTXO_RESERVE is a multiple of the
    change-rounding step (the default is): those inputs already paid more than the limit plus the '!' fee (edit E19).
    Falsifiers: test_the_reserve_coin_on_the_same_address and test_a_coin_just_under_the_reserve in
    tests/qml/test_qml_max_channel.py, and the property sweep of review A of track max-channel"""
    tx_all = lnworker.mktx_for_open_channel(coins=coins, funding_sat='!', node_id=node_id, fee_policy=fee_policy)
    limit = config.LIGHTNING_MAX_FUNDING_SAT
    if _channel_sat(tx_all) <= limit:
        return tx_all
    try:
        return lnworker.mktx_for_open_channel(coins=coins, funding_sat=limit, node_id=node_id, fee_policy=fee_policy)
    except NotEnoughFunds:
        return lnworker.mktx_for_open_channel(coins=[], inputs=list(tx_all.inputs()), funding_sat=limit,
                                              node_id=node_id, fee_policy=fee_policy)


class QEChannelOpener(QObject, AuthMixin):
    _logger = get_logger(__name__)

    validationError = pyqtSignal([str, str], arguments=['code', 'message'])
    conflictingBackup = pyqtSignal([str], arguments=['message'])
    channelOpening = pyqtSignal([str], arguments=['peer'])
    channelOpenError = pyqtSignal([str], arguments=['message'])
    channelOpenSuccess = pyqtSignal([str, bool, int, bool],
                                    arguments=['cid', 'has_onchain_backup', 'min_depth', 'tx_complete'])

    dataChanged = pyqtSignal()  # generic notify signal

    # Platurum (BR-17): node suggestion and search in gossip mode (plan v3 §3/§3a)
    suggestingChanged = pyqtSignal()
    suggestionChanged = pyqtSignal()
    searchChanged = pyqtSignal()
    _workDone = pyqtSignal(str, object, str)  # kind, result, error: from a worker thread to the Qt thread

    # Platurum (BR-39, plan v1 of track channel-window): "Connect" to a node without opening a channel
    connectingChanged = pyqtSignal()
    connectResultChanged = pyqtSignal()
    openingChanged = pyqtSignal()
    _connectDone = pyqtSignal(str, bool, str)  # target, ok, text: from the asyncio thread to the Qt thread
    _openDone = pyqtSignal()  # the open thread ended: from it to the Qt thread
    _maxEstimated = pyqtSignal(object)  # Platurum (BR-421): a Max estimate ended: from its thread to the Qt thread

    # Platurum (BR-489, track min-funding-50k, plan v2 D7): the window's wait after money arrives (a fixed window from
    # the first balanceChanged of a burst: a burst of four within 0.1 s was measured on regtest)
    FUNDS_REFRESH_MS = 250

    def __init__(self, parent=None):
        super().__init__(parent)

        self._wallet = None  # type: Optional[QEWallet]
        self._connect_str = None
        self._amount = QEAmount()
        self._valid = False
        self._opentx = None
        self._txdetails = None
        self._warning = ''
        self._determine_max_message = None

        self._finalizer = None
        self._node_pubkey = None
        self._connect_str_resolved = None

        self._updating_max = False  # a Max estimate runs; written only in the Qt thread (BR-421)
        self._maxEstimated.connect(self._on_max_estimated)
        # Platurum (BR-489, plan v2 D7 + edits E7, E13): money that arrives while the window is open. balanceChanged
        # (emitted on the Qt thread, or on the asyncio thread by QEWallet's @event_listener handlers) reaches
        # _on_balance_changed as a queued slot; it starts this single-shot timer unless it already runs (a fixed window,
        # so a stream of events cannot postpone the refresh); at its end Max is estimated again — one more estimate after
        # a running one (_max_again), never two at once — or, with Max off, validate() only (a typed amount is never
        # written). Written only in the Qt thread.
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(self.FUNDS_REFRESH_MS)
        self._refresh_timer.timeout.connect(self._refresh_after_funds)
        self._max_again = False

        # node suggestion and search: written only in the Qt thread (_on_work_done and the slots)
        self._rng = random.Random()
        self._suggesting = False
        self._candidates = None  # type: Optional[list]
        self._suggestion = {}
        self._suggestion_connect_str = None
        self._suggestion_error = ''
        self._search_text = ''
        self._search_index = None  # type: Optional[list]
        self._indexing = False
        self._search_entries = []  # type: list[NodeEntry]
        self._search_error = ''
        self._workDone.connect(self._on_work_done)

        # connect without a channel and the channel opening: written only in the Qt thread; at most one add_peer of
        # this window runs at a time (a connect, or the open thread)
        self._connecting = False
        self._opening = False
        self._connect_result = ''
        self._connect_error = ''
        self._connect_future = None  # the asyncio future of the running connect, kept for the cells
        self._connect_attempt = None  # Platurum (BR-412): _attempt_start of the running connect
        self._connectDone.connect(self._on_connect_done)
        self._openDone.connect(self._on_open_done)

    walletChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self) -> QEWallet:
        return self._wallet

    @wallet.setter
    def wallet(self, wallet: QEWallet):
        assert wallet is None or isinstance(wallet, QEWallet)
        if self._wallet != wallet:
            if self._wallet is not None:
                for slot in (self.fundsChanged, self._on_balance_changed):
                    try:
                        self._wallet.balanceChanged.disconnect(slot)
                    except (TypeError, RuntimeError):
                        pass
            self._refresh_timer.stop()  # Platurum (BR-489): a refresh of the old wallet never runs on the new one
            self._max_again = False
            self._wallet = wallet
            if wallet is not None:
                wallet.balanceChanged.connect(self.fundsChanged)
                wallet.balanceChanged.connect(self._on_balance_changed)  # Platurum (BR-489, plan v2 D7)
            self.walletChanged.emit()
            self.fundsChanged.emit()

    # Platurum (BR-372): the rule of "Open Channel..." and its note, the same coins as Max (funding_coins)
    fundsChanged = pyqtSignal()

    @pyqtProperty(bool, notify=fundsChanged)
    def canFund(self):
        if not self._wallet:
            return False
        return can_fund_channel(self._wallet.wallet)

    @pyqtProperty(str, notify=fundsChanged)
    def fundingNote(self):
        if not self._wallet:
            return ''
        return funding_note(self._wallet.wallet)

    connectStrChanged = pyqtSignal()
    @pyqtProperty(str, notify=connectStrChanged)
    def connectStr(self):
        return self._connect_str

    @connectStr.setter
    def connectStr(self, connect_str: str):
        if self._connect_str != connect_str:
            self._logger.debug('connectStr set -> %s' % connect_str)
            self._connect_str = connect_str
            if self._suggestion and connect_str != self._suggestion_connect_str:
                # the user typed or pasted another node: the line about the chosen one goes
                self._suggestion = {}
                self._suggestion_connect_str = None
                self.suggestionChanged.emit()
            if self._connect_result or self._connect_error:
                # the line under Connect was about the text before: it goes (a running connect keeps running)
                self._connect_result = ''
                self._connect_error = ''
                self.connectResultChanged.emit()
            self.connectStrChanged.emit()
            self.validate()

    amountChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=amountChanged)
    def amount(self) -> QEAmount:
        return self._amount

    @amount.setter
    def amount(self, amount: QEAmount):
        assert amount is None or isinstance(amount, QEAmount)
        if self._amount != amount:
            self._amount.copyFrom(amount)
            self.amountChanged.emit()
            self.validate()

    validChanged = pyqtSignal()
    @pyqtProperty(bool, notify=validChanged)
    def valid(self):
        return self._valid

    def setValid(self, is_valid):
        if self._valid != is_valid:
            self._valid = is_valid
            self.validChanged.emit()

    warningChanged = pyqtSignal()
    @pyqtProperty(str, notify=warningChanged)
    def warning(self):
        return self._warning

    def setWarning(self, warning):
        if self._warning != warning:
            self._warning = warning
            self.warningChanged.emit()

    finalizerChanged = pyqtSignal()
    @pyqtProperty(QETxFinalizer, notify=finalizerChanged)
    def finalizer(self):
        return self._finalizer

    txDetailsChanged = pyqtSignal()
    @pyqtProperty(QETxDetails, notify=txDetailsChanged)
    def txDetails(self):
        return self._txdetails

    # --- Platurum: node suggestion and search (gossip mode)

    @staticmethod
    def _msg_no_suitable_node() -> str:
        return _('No node in the network map meets the conditions yet. You can paste the address of a node.')

    @staticmethod
    def _msg_map_not_loaded() -> str:
        return _('The map of the Lightning Network is still loading.')

    @pyqtProperty(bool, notify=suggestingChanged)
    def suggesting(self):
        return self._suggesting

    @pyqtProperty('QVariantMap', notify=suggestionChanged)
    def suggestion(self):
        """the node chosen by a suggestion or from the search: alias (plain text: chosen by its owner),
        nodeIdPrefix, channels, channelOpen, otherDevice; empty when none"""
        return self._suggestion

    @pyqtProperty(str, notify=suggestionChanged)
    def suggestionError(self):
        return self._suggestion_error

    @pyqtProperty(str, notify=searchChanged)
    def searchText(self):
        return self._search_text

    @searchText.setter
    def searchText(self, text: str):
        text = text or ''
        if text == self._search_text:
            return
        self._search_text = text
        if self._search_index is None and text.strip() and not self._indexing:
            self._start_work('index')
        self._run_search()

    @pyqtProperty(list, notify=searchChanged)
    def searchResults(self):
        return [self._entry_to_map(e) for e in self._search_entries]

    @pyqtProperty(bool, notify=searchChanged)
    def searchIndexReady(self):
        return self._search_index is not None

    @pyqtProperty(bool, notify=searchChanged)
    def searchBusy(self):
        return self._indexing

    @pyqtProperty(str, notify=searchChanged)
    def searchError(self):
        return self._search_error

    @pyqtProperty(str, notify=searchChanged)
    def searchCompletion(self):
        """Platurum (BR-50): the rest of the first result's alias after the typed text when that alias starts with it
        (drawn pale in the search field after the typed text); '' otherwise. Computed here, not in JS: the case
        mapping of Unicode differs between the two (completion_of)."""
        if not self._search_entries:
            return ''
        return completion_of(self._search_entries[0].alias, self._search_text)

    def _entry_to_map(self, entry: NodeEntry) -> dict:
        # Platurum (BR-47): no capacity: the map of the network does not carry it (the owner's decision 19.11)
        return {
            'alias': entry.alias,
            'nodeIdPrefix': entry.node_id.hex()[:16],
            'channels': entry.num_channels,
            'channelOpen': entry.channel_open,
            'otherDevice': entry.other_device,
        }

    def _run_search(self):
        entries = search(self._search_index, self._search_text) if self._search_index is not None else []
        self._search_entries = entries
        self.searchChanged.emit()

    def _choose(self, entry: Optional[NodeEntry]):
        if entry is None:
            return
        self._suggestion = self._entry_to_map(entry)
        self._suggestion_connect_str = entry.connect_str
        self._suggestion_error = ''
        self.suggestionChanged.emit()
        self.connectStr = entry.connect_str

    @pyqtSlot()
    def suggestPeer(self):
        """Picks a node at random among the 30 largest that meet the conditions (analysing the map the first time,
        on a worker thread). Gossip mode only."""
        if self._suggesting or not self._wallet:
            return
        lnworker = self._wallet.wallet.lnworker
        if not lnworker or lnworker.uses_trampoline():
            self._suggestion_error = self._msg_no_suitable_node()
            self.suggestionChanged.emit()
            return
        if self._candidates:
            self._choose(pick(self._candidates, self._rng, exclude=self._current_node_id(), failed=self._failed()))
            return
        self._start_work('suggest')

    @pyqtSlot()
    def suggestAnother(self):
        """Platurum (BR-373): the one button once a node is shown ("Suggest another node"): never the node shown
        (with another candidate); before the first analysis it runs it, and its pick leaves the shown node out too."""
        if not self._candidates:
            self.suggestPeer()
            return
        self._choose(pick(self._candidates, self._rng, exclude=self._current_node_id(), failed=self._failed()))

    def _current_node_id(self) -> Optional[bytes]:
        """the node shown (from a suggestion or the search), None when none is"""
        if self._suggestion and self._suggestion_connect_str:
            return bytes.fromhex(self._suggestion_connect_str.split('@', 1)[0])
        return None

    def _failed(self) -> dict:
        """Platurum (BR-371): the nodes the suggestion skips now (read at each pick: a failure in this window counts)"""
        try:
            return failed_nodes(self._wallet.wallet.config)
        except Exception:
            self._logger.exception('could not read the failed nodes')
            return {}

    def _note_result(self, node_text: str, ok: bool):
        """Platurum (BR-371): a connect or a channel opening with the node of node_text ended: a failure is recorded
        with its time, a success clears the record. Any node (pasted, scanned, found): only the suggestion reads it."""
        try:
            node_id, _rest = extract_nodeid(node_text)
            config = self._wallet.wallet.config
            if ok:
                clear_failure(config, node_id)
            else:
                record_failure(config, node_id)
        except Exception:
            self._logger.exception('could not record the result of the node')

    @pyqtSlot(int)
    def chooseSearchResult(self, i: int):
        if 0 <= i < len(self._search_entries):
            self._choose(self._search_entries[i])

    def _start_work(self, kind: str):
        """Runs the analysis ('suggest') or the index build ('index') on a worker thread; the result comes back
        through _workDone to the Qt thread, which alone writes the state."""
        wallet = self._wallet.wallet
        lnworker = wallet.lnworker
        network = wallet.network
        tor_proxy = tor_proxy_of(network)
        if kind == 'suggest':
            self._suggesting = True
            self.suggestingChanged.emit()
            job = lambda: top_candidates(lnworker, network, tor_proxy=tor_proxy)
        else:
            self._indexing = True
            self.searchChanged.emit()
            job = lambda: build_alias_index(lnworker, network, tor_proxy=tor_proxy)

        def work():
            result, error = None, ''
            try:
                result = job()
            except MapNotLoaded:
                error = self._msg_map_not_loaded()
            except Exception:
                self._logger.exception(f'could not read the network map ({kind})')
                error = _('Could not read the map of the Lightning Network. Try again.')
            with ignore_if_destroyed(self):
                self._workDone.emit(kind, result, error)

        threading.Thread(target=work, daemon=True).start()

    def _on_work_done(self, kind: str, result, error: str):
        if kind == 'suggest':
            self._suggesting = False
            self.suggestingChanged.emit()
            if error:
                self._suggestion_error = error
                self.suggestionChanged.emit()
            elif not result:
                self._suggestion_error = self._msg_no_suitable_node()
                self.suggestionChanged.emit()
            else:
                self._candidates = result
                self._choose(pick(result, self._rng, exclude=self._current_node_id(), failed=self._failed()))
        else:
            self._indexing = False
            if error:
                self._search_error = error  # the next change of the text tries again
            else:
                self._search_index = result
                self._search_error = ''
            self._run_search()

    @pyqtProperty(list, notify=dataChanged)
    def trampolineNodeNames(self):
        return list(hardcoded_trampoline_nodes().keys())

    # FIXME have requested funding amount
    def validate(self):
        """side-effects: sets self._node_pubkey, self._connect_str_resolved"""
        connect_str_valid = False
        if self._connect_str:
            self._logger.debug(f'checking if {self._connect_str=!r} is valid')
            if not self._wallet.wallet.config.LIGHTNING_USE_GOSSIP:
                # using trampoline: connect_str is the name of a trampoline node
                peer_addr = hardcoded_trampoline_nodes()[self._connect_str]
                self._node_pubkey = peer_addr.pubkey
                self._connect_str_resolved = str(peer_addr)
                connect_str_valid = True
            else:
                # using gossip: connect_str is anything extract_nodeid() can parse
                node_text = self._node_text()
                try:
                    self._node_pubkey, _rest = extract_nodeid(node_text)
                except ConnStringFormatError:
                    pass
                else:
                    self._connect_str_resolved = node_text
                    connect_str_valid = True

        self.setWarning('')

        if not connect_str_valid:
            self.setValid(False)
            return

        self._logger.debug(f'amount={self._amount}')
        if not self._amount or not (self._amount.satsInt > 0 or self._amount.isMax):
            self.setValid(False)
            return

        # for MAX, estimate is assumed to be calculated and set in self._amount.satsInt
        if self._amount.satsInt < MIN_FUNDING_SAT:
            message = _('Minimum required amount: {}').format(
                self._wallet.wallet.config.format_amount_and_units(MIN_FUNDING_SAT)
            )
            if self._amount.isMax and self._determine_max_message:
                message += '\n' + self._determine_max_message
            self.setWarning(message)
            self.setValid(False)
            return

        if self._amount.satsInt > self._wallet.wallet.config.LIGHTNING_MAX_FUNDING_SAT:
            self.setWarning(_('Amount is above maximum channel size: {}').format(
                self._wallet.wallet.config.format_amount_and_units(self._wallet.wallet.config.LIGHTNING_MAX_FUNDING_SAT)
            ))
            self.setValid(False)
            return

        self.setValid(True)

    @pyqtSlot(str, result=bool)
    def validateConnectString(self, connect_str):
        try:
            extract_nodeid(connect_str)
        except ConnStringFormatError as e:
            self._logger.debug(f'invalid connect_str. {e!r}')
            return False
        return True

    # --- Platurum (BR-39, plan v1 + edits E1-E6 of track channel-window): Connect without opening a channel.
    # One add_peer of this window at a time: Connect waits while it connects or a channel opens, opening waits while
    # it connects. Nothing in the core is cancelled: the coroutine runs to its end even when the window closes, and
    # its result is dropped then (ignore_if_destroyed, and Qt drops a queued signal of a deleted receiver).

    def _node_text(self) -> str:
        """gossip mode: the node field's text without the spaces around it (a paste from the web often brings one),
        the one text the gate, Connect and the opening read; the field itself keeps what was typed (round 1, P4)"""
        return (self._connect_str or '').strip()

    @pyqtProperty(bool, notify=connectStrChanged)
    def connectStrValid(self):
        """gossip mode and the current text is a node id or a connect string (as Paste and Scan check it), whatever
        the amount; False without exception for no wallet, no text or trampoline mode"""
        if not self._wallet or not self._node_text():
            return False
        if not self._wallet.wallet.config.LIGHTNING_USE_GOSSIP:
            return False
        try:
            extract_nodeid(self._node_text())
        except ConnStringFormatError:
            return False
        return True

    @pyqtProperty(bool, notify=connectingChanged)
    def connecting(self):
        return self._connecting

    @pyqtProperty(bool, notify=openingChanged)
    def opening(self):
        return self._opening

    @pyqtProperty(str, notify=connectResultChanged)
    def connectResult(self):
        """'Connected to <name>. No channel was opened.' (or, with the allowance, '... It can now open a channel to
        you.') after a connect of the current text; '' otherwise"""
        return self._connect_result

    @pyqtProperty(str, notify=connectResultChanged)
    def connectError(self):
        """why the last connect of the current text failed; '' otherwise"""
        return self._connect_error

    @staticmethod
    def _msg_no_answer() -> str:
        return _('The node did not answer.')

    @staticmethod
    def _msg_own_node() -> str:
        return _('This is your own node.')

    @staticmethod
    def _msg_could_not_connect(e: BaseException) -> str:
        return _('Could not connect: {}').format(str(e) or repr(e))

    def _set_connecting(self, connecting: bool):
        if self._connecting != connecting:
            self._connecting = connecting
            self.connectingChanged.emit()

    def _set_connect_line(self, result: str, error: str):
        if (self._connect_result, self._connect_error) != (result, error):
            self._connect_result, self._connect_error = result, error
            self.connectResultChanged.emit()

    @staticmethod
    def _node_name(lnworker, node_id: bytes) -> str:
        """the alias the map of the network knows (plain text: chosen by the node's owner), else the start of the id"""
        try:
            info = lnworker.channel_db.get_node_info_for_node_id(node_id)
        except Exception:
            info = None
        if info is not None and info.alias:
            return info.alias
        return node_id.hex()[:16]  # no '…': it would end the sentence with '….' (round 1, P2)

    @pyqtSlot()
    def connectPeer(self):
        """Platurum (BR-78): Connect is the user's permission: the node may open ONE channel to the wallet while the core
        refuses every other incoming channel (lnworker.has_recoverable_channels(), BR-52); each press gives one more"""
        # (1) refused without any effect
        if self._connecting or self._opening or not self.connectStrValid:
            return
        if not self._place_chosen():  # Platurum (BR-259, track open-gate): first the place of the channel backup
            return
        lnworker = self._wallet.wallet.lnworker
        if not lnworker:
            return
        target = self._node_text()
        # (2) the format errors the core does not translate: the dialog's own line, the core is not called. A host or
        # port split_host_port takes but the core's LNPeerAddr does not (port 0 or above 65535, a space in the host)
        # would come back as its untranslated ValueError (round 1, P1)
        try:
            node_id, rest = extract_nodeid(target)
            if rest is not None:
                host, port = split_host_port(rest)
                LNPeerAddr(host, int(port), node_id)
        except (ConnStringFormatError, ValueError):
            self._set_connect_line('', _('Invalid node-id or connect string', context='OpenChannelDialog'))
            return
        # amendment A1: the wallet's own node id; without a host the core would first fail on its address
        # (lnpeermgr.add_peer) and never reach its own check (ErrorAddingPeer, kept below for another wallet of ours)
        if node_id == lnworker.node_keypair.pubkey:
            self._set_connect_line('', self._msg_own_node())
            return
        # Platurum (BR-52, plan v2 R3; BR-78): before the coroutine is scheduled, so that an open_channel coming right
        # after the handshake already finds it (read on the asyncio thread under the allowances' own lock). Kept when
        # the connection fails (BR-78 plan v1 R3: the wallet does not listen while the rule holds, so only our own next
        # connection to this same node can use it)
        lnworker.incoming_channel_allowances.set(node_id, True)
        # the result line says what the allowance means: only while the core's rule holds (else any node may open one)
        rule = bool(lnworker.has_recoverable_channels())
        # Platurum (BR-412): the attempt starts here, before add_peer (whether the node is reached during it)
        self._connect_attempt = self._attempt_start(target)
        # (3) busy before the coroutine is scheduled: a future done already calls its callback right here
        self._set_connect_line('', '')
        self._set_connecting(True)
        # (4)
        try:
            fut = asyncio.run_coroutine_threadsafe(self._connect(lnworker, target, rule), get_asyncio_loop())
        except Exception as e:
            self._logger.exception('could not start connecting')
            self._on_connect_done(target, False, self._msg_could_not_connect(e))
            return
        self._connect_future = fut

        def done(f):
            # total (edit E1): whatever ended the coroutine, the busy state ends
            if f.cancelled():
                ok, text = False, self._msg_no_answer()
            elif f.exception() is not None:
                ok, text = False, self._msg_could_not_connect(f.exception())
            else:
                ok, text = f.result()
            with ignore_if_destroyed(self):
                self._connectDone.emit(target, ok, text)
        fut.add_done_callback(done)

    async def _connect(self, lnworker, target: str, rule: bool = False):
        """(ok, text). Runs on the asyncio thread and reads no state of this QObject. rule: the core accepts an incoming
        channel only from a node allowed by Connect (read on the GUI thread when Connect was pressed)"""
        try:
            peer = await lnworker.lnpeermgr.add_peer(target)
        except ConnStringFormatError as e:
            return False, str(e)  # after the check in connectPeer only the core's translated ones are left
        except ErrorAddingPeer:
            return False, self._msg_own_node()
        except Exception as e:
            return False, self._msg_could_not_connect(e)
        if not peer.is_initialized():
            disconnected = asyncio.ensure_future(peer.got_disconnected.wait())
            try:
                # asyncio.wait cancels nothing it waits for: the core's shared future stays untouched
                await asyncio.wait({peer.initialized, disconnected}, timeout=LN_P2P_NETWORK_TIMEOUT,
                                   return_when=asyncio.FIRST_COMPLETED)
            finally:
                disconnected.cancel()
            init = peer.initialized
            if init.cancelled() or not init.done():
                return False, self._msg_no_answer()  # cancelled by the core, disconnected first, or our timeout
            if init.exception() is not None:
                e = init.exception()
                # upstream-490 D6: since upstream 4.9.0 (#11316) the core puts every failure of the handshake and of
                # the init exchange into this future (before, it was cancelled: "no answer"). The failures of the
                # connection itself keep that text — never the str of an OSError, which names the node's IP and port
                if isinstance(e, (OSError, TimeoutError, HandshakeFailed, LightningPeerConnectionClosed,
                                  GracefulDisconnect)):
                    return False, self._msg_no_answer()
                return False, self._msg_could_not_connect(e)
            if init.result() is not True:
                # unreachable from today's core (Peer.initialize sets only True); kept as the core's own
                # Peer.is_initialized checks the same
                return False, self._msg_no_answer()
        name = self._node_name(lnworker, peer.pubkey)
        if rule:
            return True, _('Connected to {}. It can now open a channel to you.').format(name)
        return True, _('Connected to {}. No channel was opened.').format(name)

    def _on_connect_done(self, target: str, ok: bool, text: str):
        self._connect_future = None
        attempt, self._connect_attempt = self._connect_attempt, None
        self._set_connecting(False)
        # Platurum (BR-371): the node Connect was pressed for (target: the field's text at that moment), recorded or
        # cleared even when the field holds another node now; BR-412: a failure with no network on the phone, the node
        # not reached during this attempt, is not the node's
        if ok or not self._offline_before_the_node(target, attempt):
            self._note_result(target, ok)
        if target != self._node_text():
            return  # the node was changed meanwhile: the result is not about the current text
        self._set_connect_line(text if ok else '', '' if ok else text)

    def _on_open_done(self):
        if self._opening:
            self._opening = False
            self.openingChanged.emit()

    # Platurum (BR-79): Max is held to LIGHTNING_MAX_FUNDING_SAT by _mktx_max_channel (Electrum's FIXME stood here)
    @pyqtSlot()
    @pyqtSlot(bool)
    def openChannel(self, confirm_backup_conflict=False):
        if not self.valid:
            return
        if self._connecting:
            return  # Platurum (BR-39): not while Connect runs from this window
        if not self._place_chosen():
            return  # Platurum (BR-259, track open-gate): first the place of the channel backup (the badge)

        self._logger.debug(f'Connect String: {self._connect_str!r}')

        lnworker = self._wallet.wallet.lnworker
        if lnworker.has_conflicting_backup_with(self._node_pubkey) and not confirm_backup_conflict:
            self.conflictingBackup.emit(messages.MSG_CONFLICTING_BACKUP_INSTANCE)
            return

        amount = '!' if self._amount.isMax else self._amount.satsInt
        self._logger.debug('amount = %s' % str(amount))

        coins = funding_coins(self._wallet.wallet)  # Platurum (BR-372): the coins of Max and of the button's rule

        config = self._wallet.wallet.config

        def mktx(amt, fee_policy):
            if amt == '!':  # Platurum (BR-79): Max, at every rebuild of the confirmation screen
                return _mktx_max_channel(lnworker, config, coins=coins, node_id=self._node_pubkey,
                                         fee_policy=fee_policy)
            return lnworker.mktx_for_open_channel(
                coins=coins,
                funding_sat=amt,
                node_id=self._node_pubkey,
                fee_policy=fee_policy)

        acpt = lambda tx: self.do_open_channel(tx, self._connect_str_resolved, self._wallet.password)

        # Platurum (BR-79): "Channel capacity" is the channel output, not the change and the reserve with it
        self._finalizer = QETxFinalizer(self, make_tx=mktx, accept=acpt, amount_of=_channel_sat)
        self._finalizer.canRbf = False
        self._finalizer.amount = self._amount
        self._finalizer.wallet = self._wallet
        self.finalizerChanged.emit()

    @auth_protect(message=_('Open Lightning channel?'))
    def do_open_channel(self, funding_tx: PartialTransaction, conn_str, password):
        """
        conn_str: a connection string that extract_nodeid can parse, i.e. cannot be a trampoline name
        """
        self._logger.debug('opening channel')
        if self._connecting:
            # Platurum (BR-39): Connect started after "Open Channel..." (the confirmation and the authentication are
            # modal, so it should not happen): the open thread's add_peer does not run beside it
            self.channelOpening.emit(conn_str)
            self.channelOpenError.emit(_('Could not connect to channel peer'))
            return
        if not self._place_chosen():
            # Platurum (BR-259, track open-gate): the place was removed after "Open Channel...": nothing is opened
            self.channelOpening.emit(conn_str)
            self.channelOpenError.emit(_('First choose where to keep the channel backup: the “Channel backup” line '
                                         'at the top.', context='ChannelBackup'))
            return
        # read funding_sat from tx; converts '!' to int value
        funding_sat = funding_tx.output_value_for_address(DummyAddress.CHANNEL)
        lnworker = self._wallet.wallet.lnworker
        gate = getattr(self._wallet, 'channelGate', None)  # Platurum (BR-259, track open-gate, plan v2 Р1)

        @ignore_if_destroyed(self)
        def open_thread():
            error = None
            cancelled_by_user = False  # Platurum (BR-479): the error is the person's «Cancel opening»
            opened = False
            node_fault = True  # Platurum (BR-399): whether an error is the node's, see _not_the_nodes_fault
            attempt = self._attempt_start(conn_str)  # Platurum (BR-412): before the core's add_peer
            try:
                chan, _funding_tx = lnworker.open_channel(
                    connect_str=conn_str,
                    funding_tx=funding_tx,
                    funding_sat=funding_sat,
                    push_amt_sat=0,
                    password=password,
                    gate=gate)
                self._logger.debug('opening channel succeeded')
                opened = True
                self.channelOpenSuccess.emit(chan.channel_id.hex(), chan.has_onchain_backup(),
                                             chan.constraints.funding_txn_minimum_depth, funding_tx.is_complete())

                # TODO: handle incomplete TX
                # if not funding_tx.is_complete():
                #     self._txdetails = QETxDetails(self)
                #     self._txdetails.rawTx = funding_tx
                #     self._txdetails.wallet = self._wallet
                #     self.txDetailsChanged.emit()

            except CancelledError:
                # Platurum (BR-412, fix round 2): the core cancels an opening in two ways. The wallet stopping:
                # LNWallet.stop sets lnpeermgr.stopping_soon before its first await, then the peers' tasks and at the
                # end the loop (util.py:1939) are cancelled — the phone's. A node that never completes the handshake:
                # Peer.main_loop's wait on the SHARED peer.initialized times out and cancels it (lnpeer.py:643), and
                # the opening's own wait on it (lnpeer.py:1134) gets CancelledError — judged as a timeout
                error = _('Could not connect to channel peer')
                node_fault = not (self._wallet_stopping()
                                  or self._not_the_nodes_fault(None, funding_sat, conn_str, attempt))
            except TimeoutError:
                # (unreachable on Python 3.11 and later: lnworker._open_channel turns the timeouts of its futures into
                # Exception('add peer timed out') / Exception('open_channel timed out'), judged below)
                error = _('Could not connect to channel peer')
                node_fault = not self._not_the_nodes_fault(None, funding_sat, conn_str, attempt)
            except Exception as e:
                if isinstance(e, RuntimeError) and sip.isdeleted(self):
                    return  # qt object already deleted
                error = str(e)
                if not error:
                    error = repr(e)
                cancelled_by_user = isinstance(e, ChannelOpeningCancelled)  # logged at INFO below (BR-479)
                node_fault = not self._not_the_nodes_fault(e, funding_sat, conn_str, attempt)
            finally:
                if error:
                    if cancelled_by_user:  # the person's choice, not a problem: one line, no traceback
                        self._logger.info("opening cancelled by the user: %s", error)
                    else:
                        self._logger.exception("Problem opening channel: %s", error)
                    self.channelOpenError.emit(error)
                # Platurum (BR-371): neither when the window was gone before a result; BR-399: nor for a reason of this
                # phone (a failure of the node only)
                if opened or (error and node_fault):
                    self._note_result(conn_str, opened)
                self._openDone.emit()  # Platurum (BR-39): Connect may run again

        self._logger.debug('starting open thread')
        self._opening = True  # Platurum (BR-39): from here the open thread's add_peer may run
        self.openingChanged.emit()
        self.channelOpening.emit(conn_str)
        threading.Thread(target=open_thread, daemon=True).start()

    def _wallet_stopping(self) -> bool:
        """Platurum (BR-412, fix round 2): the wallet's Lightning is being stopped (LNWallet.stop sets the peer
        manager's own flag before it cancels anything). Not known: not stopping"""
        try:
            return self._wallet.wallet.lnworker.lnpeermgr.stopping_soon is True
        except Exception:
            return False

    def _not_the_nodes_fault(self, e: Optional[BaseException], funding_sat: int, node_text: str,
                             attempt: Optional[Tuple[float, object]]) -> bool:
        """Platurum (BR-399, audit A-11): an opening ended for a reason of this phone, not of the node — no failure of
        the node is recorded (the record keeps it out of «Suggest node» for a week). By where the error arises:
        - before the node is reached: the wallet's own node (ErrorAddingPeer); no network on the phone (no server
          either) while the node was not reached during this attempt — whatever the error then, the node cannot be
          blamed (BR-412: a node reached during the attempt that refused or fell silent stays the node's while only
          the server is down, see _offline_before_the_node);
        - before the node is asked: a capacity over the maximum (the core checks it after the connect, before the
          channel's first message; the same numbers here, not the error's text);
        - after the node answered and signed: the wallet closed (GateStopped; BR-412: WalletStopped, the same close met
          at the send mark), «Cancel opening» in the backup-wait window (ChannelOpeningCancelled), the funding not sent
          (ChannelOpeningNotSent).
        Everything else — the node refused, did not answer, its address does not resolve — stays the node's."""
        if isinstance(e, (ChannelOpeningCancelled, ChannelOpeningNotSent, GateStopped, WalletStopped, ErrorAddingPeer)):
            return True
        try:
            wallet = self._wallet.wallet
            if funding_sat > wallet.config.LIGHTNING_MAX_FUNDING_SAT:
                return True
        except Exception:
            self._logger.exception('could not judge the end of the opening')
            return False
        return self._offline_before_the_node(node_text, attempt)

    def _attempt_start(self, node_text: str) -> Tuple[float, object]:
        """Platurum (BR-412): taken when a connect or an opening starts, before the core's add_peer: (the wall-clock
        time, the core's initialized peer of the node right now, else None — an opening over a live connection makes
        no new handshake). Not known: (now, None)"""
        now = time.time()
        try:
            node_id, _rest = extract_nodeid(node_text)
            peer = self._wallet.wallet.lnworker.lnpeermgr.get_peer_by_pubkey(node_id)
            return now, (peer if peer is not None and peer.is_initialized() else None)
        except Exception:
            return now, None

    def _offline_before_the_node(self, node_text: str, attempt: Optional[Tuple[float, object]]) -> bool:
        """Platurum (BR-412, audit A-11): a connect or an opening failed with no network on the phone, judged by the
        Electrum server link (network.is_connected()), and the node was not reached during this attempt (`attempt`:
        _attempt_start). Reached: the live peer the attempt started over received a message from the node since the
        start (fix round 2: the same peer object, Peer.last_message_time — written only for a message received,
        lnpeer.py:285, an `error` included), or the node answered `init` since the start — the core notes it on every
        wallet's lnworker (LNPeerManager.on_peer_successfully_established → LNWallet.node_reached_since, wall-clock).
        Judged from the attempt, never from the peer table at the end: a refusal makes the core drop the peer
        (Peer.on_error → GracefulDisconnect → peer_closed). A node that answered during the attempt and refused or
        fell silent is the node's even while only the server is down; a live connection on which the node said
        nothing during the attempt, and a reach of an earlier attempt, do not count. Could not judge (no attempt
        either): the node's"""
        try:
            network = self._wallet.wallet.network
            if network is None:
                return True  # no network at all (an offline wallet), as BR-399
            if network.is_connected():
                return False
            if attempt is None:
                return False  # (never: connectPeer and the open thread always take one)
            start, live = attempt
            if live is not None and live.last_message_time >= start:
                return False
            node_id, _rest = extract_nodeid(node_text)
            return not self._wallet.wallet.lnworker.node_reached_since(node_id, start)
        except Exception:
            self._logger.exception('could not judge the end of the attempt')
            return False

    def _place_chosen(self) -> bool:
        """Platurum (BR-259, track open-gate, design v2 §2.1): Connect and Open Channel... wait until a place of the
        channel backup is chosen (a wallet without private keys: "Share manually"); no backup object, or no gate object
        (fix round 1, A N1: an opening without the gate would go the upstream way): refused too"""
        backup = getattr(self._wallet, 'channelBackup', None) if self._wallet is not None else None
        if backup is None or getattr(self._wallet, 'channelGate', None) is None:
            return False
        try:
            return bool(backup.place_chosen())
        except Exception:
            return False

    @pyqtSlot()
    def updateMaxAmount(self):
        if self._updating_max:
            return

        self._updating_max = True

        def calc_max():
            result = None
            try:
                coins = funding_coins(self._wallet.wallet)  # Platurum (BR-372)
                dummy_nodeid = ecc.GENERATOR.get_public_key_bytes(compressed=True)
                lnworker = self._wallet.wallet.lnworker
                config = self._wallet.wallet.config
                # Platurum (BR-79): the transaction determine_max read, local to this run (plan v2, edit E15): its
                # amount is every output, the estimate is the channel output
                built = {'tx': None}

                def make_tx(fee_policy):
                    built['tx'] = None
                    tx = _mktx_max_channel(lnworker, config, coins=coins, node_id=dummy_nodeid, fee_policy=fee_policy)
                    built['tx'] = tx
                    return tx

                amount, message = self._wallet.determine_max(mktx=make_tx)
                result = (_channel_sat(built['tx']) if amount is not None and built['tx'] is not None else 0, message)
            finally:
                # Platurum (BR-421): nothing of this object is written on this thread — the end goes to the Qt thread
                with ignore_if_destroyed(self):
                    self._maxEstimated.emit(result)

        threading.Thread(target=calc_max, daemon=True).start()

    @pyqtSlot()
    def _on_balance_changed(self):
        """Platurum (BR-489, plan v2 D7): the wallet's funds changed — the refresh runs at the end of the window"""
        if self._wallet is None:
            return
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    @pyqtSlot()
    def _refresh_after_funds(self):
        """Platurum (BR-489, plan v2 D7): Max on — estimated again on the coins of now (after the running estimate, if
        one runs: it may have read the coins before they arrived); Max off — validate() only"""
        if self._wallet is None:
            return
        if self._amount.isMax:
            if self._updating_max:
                self._max_again = True
            else:
                self.updateMaxAmount()
        else:
            self.validate()

    @pyqtSlot(object)
    def _on_max_estimated(self, result):
        """Platurum (BR-421): the end of a Max estimate — (the channel, the note) or None when it raised — on the Qt
        thread, where the window's other writers of the amount run (the Max switch, the typed amount). It lands only
        while Max is still on: a switch turned off since (and an amount typed, or nothing) does not want it, and the
        confirmation must be built on what the field shows. One estimate at a time: the next «on» may start one"""
        self._updating_max = False
        again, self._max_again = self._max_again, False  # Platurum (BR-489, plan v2 D7 + E7): cleared at every landing
        if result is not None and self._amount.isMax:
            self._determine_max_message = result[1]
            self._amount.satsInt = result[0]
        self.validate()
        if again and self._amount.isMax and self._wallet is not None:
            self.updateMaxAmount()  # money arrived while that estimate ran
