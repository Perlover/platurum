import random
import threading
from decimal import Decimal, ROUND_HALF_UP
from concurrent.futures import CancelledError
from asyncio.exceptions import TimeoutError
from typing import Optional
import electrum_ecc as ecc

from PyQt6 import sip
from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, QVariant

from electrum.i18n import _
from electrum.gui import messages
from electrum.gui.common_qt.util import ignore_if_destroyed
from electrum.util import bfh, DECIMAL_POINT
from electrum.lnutil import MIN_FUNDING_SAT
from electrum.lntransport import extract_nodeid, ConnStringFormatError
from electrum.bitcoin import DummyAddress
from electrum.lnworker import hardcoded_trampoline_nodes
from electrum.logging import get_logger
from electrum.transaction import PartialTransaction

from .auth import AuthMixin, auth_protect
from .qetxfinalizer import QETxFinalizer
from .qetxdetails import QETxDetails
from .qetypes import QEAmount
from .qewallet import QEWallet
from .qepeersuggestion import MapNotLoaded, NodeEntry, top_candidates, pick, build_alias_index, search, tor_proxy_of


def approx_btc(sat: int) -> str:
    """Platurum (BR-32): an approximate node capacity in BTC, whatever the wallet's unit: whole BTC from 10 BTC up,
    two significant digits below, rounded half up, no trailing zeros, never exponent notation.
    E.g. 42 131 234 sat -> '≈ 0.42 BTC', 3000 sat -> '≈ 0.00003 BTC', 904 000 000 sat -> '≈ 9 BTC'."""
    btc = Decimal(int(sat)) / Decimal(100_000_000)
    if btc >= 10:
        rounded = btc.quantize(Decimal(1), rounding=ROUND_HALF_UP)
    else:
        rounded = btc.quantize(Decimal(1).scaleb(btc.adjusted() - 1), rounding=ROUND_HALF_UP)
    text = format(rounded, 'f')
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return '≈ ' + text.replace('.', DECIMAL_POINT) + ' BTC'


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

        self._updating_max = False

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
        nodeIdPrefix, capacity, channels, channelOpen, otherDevice; empty when none"""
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

    def _entry_to_map(self, entry: NodeEntry) -> dict:
        # Platurum (BR-32): the capacity in BTC whatever the wallet's unit; none shown when unknown (0 sat)
        sat = entry.capacity_msat // 1000
        return {
            'alias': entry.alias,
            'nodeIdPrefix': entry.node_id.hex()[:16],
            'capacity': approx_btc(sat) if sat > 0 else '',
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
            self._choose(pick(self._candidates, self._rng))
            return
        self._start_work('suggest')

    @pyqtSlot()
    def suggestAnother(self):
        if not self._candidates:
            self.suggestPeer()
            return
        current = None
        if self._suggestion_connect_str:
            current = bytes.fromhex(self._suggestion_connect_str.split('@', 1)[0])
        self._choose(pick(self._candidates, self._rng, exclude=current))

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
                self._choose(pick(result, self._rng))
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
                try:
                    self._node_pubkey, _rest = extract_nodeid(self._connect_str)
                except ConnStringFormatError:
                    pass
                else:
                    self._connect_str_resolved = self._connect_str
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

    # FIXME "max" button in amount_dialog should enforce LIGHTNING_MAX_FUNDING_SAT
    @pyqtSlot()
    @pyqtSlot(bool)
    def openChannel(self, confirm_backup_conflict=False):
        if not self.valid:
            return

        self._logger.debug(f'Connect String: {self._connect_str!r}')

        lnworker = self._wallet.wallet.lnworker
        if lnworker.has_conflicting_backup_with(self._node_pubkey) and not confirm_backup_conflict:
            self.conflictingBackup.emit(messages.MSG_CONFLICTING_BACKUP_INSTANCE)
            return

        amount = '!' if self._amount.isMax else self._amount.satsInt
        self._logger.debug('amount = %s' % str(amount))

        coins = self._wallet.wallet.get_spendable_coins(None, nonlocal_only=True)

        mktx = lambda amt, fee_policy: lnworker.mktx_for_open_channel(
            coins=coins,
            funding_sat=amt,
            node_id=self._node_pubkey,
            fee_policy=fee_policy)

        acpt = lambda tx: self.do_open_channel(tx, self._connect_str_resolved, self._wallet.password)

        self._finalizer = QETxFinalizer(self, make_tx=mktx, accept=acpt)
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
        # read funding_sat from tx; converts '!' to int value
        funding_sat = funding_tx.output_value_for_address(DummyAddress.CHANNEL)
        lnworker = self._wallet.wallet.lnworker

        @ignore_if_destroyed(self)
        def open_thread():
            error = None
            try:
                chan, _funding_tx = lnworker.open_channel(
                    connect_str=conn_str,
                    funding_tx=funding_tx,
                    funding_sat=funding_sat,
                    push_amt_sat=0,
                    password=password)
                self._logger.debug('opening channel succeeded')
                self.channelOpenSuccess.emit(chan.channel_id.hex(), chan.has_onchain_backup(),
                                             chan.constraints.funding_txn_minimum_depth, funding_tx.is_complete())

                # TODO: handle incomplete TX
                # if not funding_tx.is_complete():
                #     self._txdetails = QETxDetails(self)
                #     self._txdetails.rawTx = funding_tx
                #     self._txdetails.wallet = self._wallet
                #     self.txDetailsChanged.emit()

            except (CancelledError, TimeoutError):
                error = _('Could not connect to channel peer')
            except Exception as e:
                if isinstance(e, RuntimeError) and sip.isdeleted(self):
                    return  # qt object already deleted
                error = str(e)
                if not error:
                    error = repr(e)
            finally:
                if error:
                    self._logger.exception("Problem opening channel: %s", error)
                    self.channelOpenError.emit(error)

        self._logger.debug('starting open thread')
        self.channelOpening.emit(conn_str)
        threading.Thread(target=open_thread, daemon=True).start()

    @pyqtSlot(str, result=str)
    def channelBackup(self, cid):
        return self._wallet.wallet.lnworker.export_channel_backup(bfh(cid))

    @pyqtSlot()
    def updateMaxAmount(self):
        if self._updating_max:
            return

        self._updating_max = True

        def calc_max():
            try:
                coins = self._wallet.wallet.get_spendable_coins(None, nonlocal_only=True)
                dummy_nodeid = ecc.GENERATOR.get_public_key_bytes(compressed=True)
                make_tx = lambda fee_policy: self._wallet.wallet.lnworker.mktx_for_open_channel(
                    coins=coins,
                    funding_sat='!',
                    node_id=dummy_nodeid,
                    fee_policy=fee_policy)

                amount, self._determine_max_message = self._wallet.determine_max(mktx=make_tx)
                self._amount.satsInt = amount if amount else 0
            finally:
                self._updating_max = False
                with ignore_if_destroyed(self):
                    self.validate()

        threading.Thread(target=calc_max, daemon=True).start()
