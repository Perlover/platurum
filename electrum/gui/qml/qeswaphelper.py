import asyncio
import bisect
from enum import IntEnum
from typing import Union, Optional, TYPE_CHECKING, Sequence

from PyQt6.QtCore import (pyqtProperty, pyqtSignal, pyqtSlot, QObject, QTimer, pyqtEnum, QAbstractListModel, Qt,
                          QModelIndex, QVariant)
from PyQt6.QtGui import QColor

from electrum.i18n import _
from electrum.bitcoin import DummyAddress
from electrum.logging import get_logger
from electrum.transaction import PartialTxOutput, PartialTransaction
from electrum.util import (NotEnoughFunds, NoDynamicFeeEstimates, profiler, get_asyncio_loop, age,
                           wait_for2, send_exception_to_crash_reporter)
from electrum.submarine_swaps import NostrTransport, SwapServerTransport, pubkey_to_rgb_color
from electrum.fee_policy import FeePolicy

from electrum.gui import messages

from electrum.gui.common_qt.util import QtEventListener, qt_event_listener

from .auth import AuthMixin, auth_protect
from .qetypes import QEAmount
from .qewallet import QEWallet

if TYPE_CHECKING:
    import concurrent.futures
    from electrum.submarine_swaps import SwapOffer


class InvalidSwapParameters(Exception): pass


class QESwapServerNPubListModel(QAbstractListModel):
    _logger = get_logger(__name__)

    # define listmodel rolemap
    _ROLE_NAMES= ('npub', 'server_pubkey', 'timestamp', 'percentage_fee', 'mining_fee',
                  'min_amount', 'max_forward_amount', 'max_reverse_amount', 'pow_bits', 'color')
    _ROLE_KEYS = range(Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + len(_ROLE_NAMES))
    _ROLE_MAP  = dict(zip(_ROLE_KEYS, [bytearray(x.encode()) for x in _ROLE_NAMES]))

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self._services = []

    def rowCount(self, index):
        return len(self._services)

    # also expose rowCount as a property
    countChanged = pyqtSignal()
    @pyqtProperty(int, notify=countChanged)
    def count(self):
        return len(self._services)

    def roleNames(self):
        return self._ROLE_MAP

    def data(self, index, role):
        service = self._services[index.row()]
        role_index = role - Qt.ItemDataRole.UserRole
        value = service[self._ROLE_NAMES[role_index]]
        if isinstance(value, (bool, list, int, str, QColor)) or value is None:
            return value
        return str(value)

    def clear(self):
        self.beginResetModel()
        self._services = []
        self.endResetModel()

    def offer_to_model(self, x: 'SwapOffer'):
        return {
            'npub': x.server_npub,
            'server_pubkey': x.server_pubkey,
            'percentage_fee': float(x.pairs.percentage),
            'mining_fee': x.pairs.mining_fee,
            'min_amount': x.pairs.min_amount,
            'max_forward_amount': x.pairs.max_forward,
            'max_reverse_amount': x.pairs.max_reverse,
            'timestamp': age(x.timestamp),
            'pow_bits': x.pow_bits,
            'color': QColor(*pubkey_to_rgb_color(x.server_pubkey)),
        }

    def updateModel(self, items: Sequence['SwapOffer']):
        offers = items.copy()

        remove = []

        for i, x in enumerate(self._services):
            if matches := list(filter(lambda offer: offer.server_npub == x['npub'], offers)):
                # update
                self._services[i] = self.offer_to_model(matches[0])
                index = self.index(i, 0)
                self.dataChanged.emit(index, index, self._ROLE_KEYS)
                offers.remove(matches[0])
            else:
                # add offer to remove items
                remove.append(i)

        # # remove offers from model
        for ri in reversed(remove):
            self.beginRemoveRows(QModelIndex(), ri, ri)
            self._services.pop(ri)
            self.endRemoveRows()

        # add new offers
        if offers:
            for offer in offers:
                # offers are sorted by pow_bits
                insertion_index = bisect.bisect_left(
                    self._services,
                    -offer.pow_bits,  # negate the values to get ascending order
                    key=lambda service: -service['pow_bits'],
                )
                self.beginInsertRows(QModelIndex(), insertion_index, insertion_index)
                self._services.insert(insertion_index, self.offer_to_model(offer))
                self.endInsertRows()

        if offers or remove:
            self.countChanged.emit()

    @pyqtSlot(str, result=int)
    def indexFor(self, npub: str):
        for i, item in enumerate(self._services):
            if npub == item['npub']:
                return i
        return -1


class QESwapHelper(AuthMixin, QObject, QtEventListener):
    _logger = get_logger(__name__)

    MESSAGE_SWAP_HOWTO = ' '.join([
            _('Move the slider to set the amount and direction of the swap.'),
            _('Swapping lightning funds for onchain funds will increase your capacity to receive lightning payments.'),
        ])

    @pyqtEnum
    class State(IntEnum):
        Initializing = 0
        Initialized = 1
        NoService = 2
        ServiceReady = 3
        Started = 4
        Failed = 5
        Success = 6
        Cancelled = 7

    confirm = pyqtSignal([str], arguments=['message'])
    error = pyqtSignal([str], arguments=['message'])
    undefinedNPub = pyqtSignal()
    offersUpdated = pyqtSignal()
    requestTxUpdate = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)

        self._wallet = None  # type: Optional[QEWallet]
        self._sliderPos = 0
        self._rangeMin = -1
        self._rangeMax = 1
        self._tx = None
        self._valid = False
        self._state = QESwapHelper.State.Initialized
        self._userinfo = QESwapHelper.MESSAGE_SWAP_HOWTO
        self._tosend = QEAmount()
        self._toreceive = QEAmount()
        self._serverfeeperc = ''
        self._server_miningfee = QEAmount()
        self._miningfee = QEAmount()
        self._isReverse = False
        self._canCancel = False
        self._swap = None
        self._fut_htlc_wait = None
        self._resending = False
        self._window_gone = False
        self._asked = False

        self._service_available = False
        self._send_amount = 0
        self._receive_amount = 0

        self._leftVoid = 0
        self._rightVoid = 0

        self._available_swapservers = None

        self.register_callbacks()

        self._fwd_swap_updatetx_timer = QTimer(self)
        self._fwd_swap_updatetx_timer.setSingleShot(True)
        self._fwd_swap_updatetx_timer.timeout.connect(self.fwd_swap_updatetx)
        self.requestTxUpdate.connect(self.tx_update_pushback_timer)
        self.stateChanged.connect(self.on_state_changed)

        self.offersUpdated.connect(self.on_offers_updated)
        self.transport_task: Optional[asyncio.Task] = None
        self.undo_when_gone()
        self.swap_transport: Optional[SwapServerTransport] = None
        self.recent_offers = []

    def on_destroy(self):
        self.unregister_callbacks()
        transport_task = self.transport_task  # read once: the asyncio thread clears it when the transport ends
        if transport_task is not None:
            transport_task.cancel()
        self._window_gone = True  # Platurum (BR-836): resend_funding reads it before each send

    walletChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self) -> QEWallet:
        return self._wallet

    @wallet.setter
    def wallet(self, wallet: QEWallet):
        assert wallet is None or isinstance(wallet, QEWallet)
        if self._wallet != wallet:
            self._wallet = wallet
            self.run_swap_manager()
            self.walletChanged.emit()

    sliderPosChanged = pyqtSignal()
    @pyqtProperty(float, notify=sliderPosChanged)
    def sliderPos(self):
        return self._sliderPos

    @sliderPos.setter
    def sliderPos(self, sliderPos):
        if self._sliderPos != sliderPos:
            self._sliderPos = sliderPos
            self.swap_slider_moved()
            self.sliderPosChanged.emit()

    rangeMinChanged = pyqtSignal()
    @pyqtProperty(float, notify=rangeMinChanged)
    def rangeMin(self):
        return self._rangeMin

    @rangeMin.setter
    def rangeMin(self, rangeMin):
        if self._rangeMin != rangeMin:
            self._rangeMin = rangeMin
            self.rangeMinChanged.emit()

    rangeMaxChanged = pyqtSignal()
    @pyqtProperty(float, notify=rangeMaxChanged)
    def rangeMax(self):
        return self._rangeMax

    @rangeMax.setter
    def rangeMax(self, rangeMax):
        if self._rangeMax != rangeMax:
            self._rangeMax = rangeMax
            self.rangeMaxChanged.emit()

    leftVoidChanged = pyqtSignal()
    @pyqtProperty(float, notify=leftVoidChanged)
    def leftVoid(self):
        return self._leftVoid

    rightVoidChanged = pyqtSignal()
    @pyqtProperty(float, notify=rightVoidChanged)
    def rightVoid(self):
        return self._rightVoid

    validChanged = pyqtSignal()
    @pyqtProperty(bool, notify=validChanged)
    def valid(self):
        return self._valid

    @valid.setter
    def valid(self, valid):
        if self._valid != valid:
            self._valid = valid
            self.validChanged.emit()

    stateChanged = pyqtSignal()
    @pyqtProperty(int, notify=stateChanged)
    def state(self):
        return self._state

    @state.setter
    def state(self, state):
        if self._state != state:
            if state in [QESwapHelper.State.ServiceReady, QESwapHelper.State.Failed]:
                self.valid = False  # Platurum (BR-869): Ok waits for new rows, these may be of the last swap
            self._state = state
            self.stateChanged.emit()

    userinfoChanged = pyqtSignal()
    @pyqtProperty(str, notify=userinfoChanged)
    def userinfo(self):
        return self._userinfo

    @userinfo.setter
    def userinfo(self, userinfo):
        if self._userinfo != userinfo:
            self._userinfo = userinfo
            self.userinfoChanged.emit()

    tosendChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=tosendChanged)
    def tosend(self) -> QEAmount:
        return self._tosend

    @tosend.setter
    def tosend(self, tosend: QEAmount):
        assert tosend is None or isinstance(tosend, QEAmount)
        if self._tosend != tosend:
            self._tosend = tosend
            self.tosendChanged.emit()

    toreceiveChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=toreceiveChanged)
    def toreceive(self) -> QEAmount:
        return self._toreceive

    @toreceive.setter
    def toreceive(self, toreceive: QEAmount):
        assert toreceive is None or isinstance(toreceive, QEAmount)
        if self._toreceive != toreceive:
            self._toreceive = toreceive
            self.toreceiveChanged.emit()

    serverMiningfeeChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=serverMiningfeeChanged)
    def serverMiningfee(self) -> QEAmount:
        return self._server_miningfee

    @serverMiningfee.setter
    def serverMiningfee(self, server_miningfee: QEAmount):
        assert server_miningfee is None or isinstance(server_miningfee, QEAmount)
        if self._server_miningfee != server_miningfee:
            self._server_miningfee = server_miningfee
            self.serverMiningfeeChanged.emit()

    serverfeepercChanged = pyqtSignal()
    @pyqtProperty(str, notify=serverfeepercChanged)
    def serverfeeperc(self):
        return self._serverfeeperc

    @serverfeeperc.setter
    def serverfeeperc(self, serverfeeperc):
        if self._serverfeeperc != serverfeeperc:
            self._serverfeeperc = serverfeeperc
            self.serverfeepercChanged.emit()

    miningfeeChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=miningfeeChanged)
    def miningfee(self) -> QEAmount:
        return self._miningfee

    @miningfee.setter
    def miningfee(self, miningfee: QEAmount):
        assert miningfee is None or isinstance(miningfee, QEAmount)
        if self._miningfee != miningfee:
            self._miningfee = miningfee
            self.miningfeeChanged.emit()

    isReverseChanged = pyqtSignal()
    @pyqtProperty(bool, notify=isReverseChanged)
    def isReverse(self):
        return self._isReverse

    @isReverse.setter
    def isReverse(self, isReverse):
        if self._isReverse != isReverse:
            self._isReverse = isReverse
            self.isReverseChanged.emit()

    canCancelChanged = pyqtSignal()
    @pyqtProperty(bool, notify=canCancelChanged)
    def canCancel(self):
        return self._canCancel

    @canCancel.setter
    def canCancel(self, canCancel):
        if self._canCancel != canCancel:
            self._canCancel = canCancel
            self.canCancelChanged.emit()

    resendingChanged = pyqtSignal()
    @pyqtProperty(bool, notify=resendingChanged)
    def resending(self):
        """Platurum (BR-836): the network has not accepted the funding tx yet: the window is left through Cancel only,
        so that the person sees how the swap ended"""
        return self._resending

    @resending.setter
    def resending(self, resending):
        if self._resending != resending:
            self._resending = resending
            self.resendingChanged.emit()

    askedChanged = pyqtSignal()
    @pyqtProperty(bool, notify=askedChanged)
    def asked(self):
        """Platurum (BR-873): Ok was pressed, and the question, which might not be there yet, is not answered"""
        return self._asked

    @asked.setter
    def asked(self, asked):
        if self._asked != asked:
            self._asked = asked
            self.askedChanged.emit()

    availableSwapServersChanged = pyqtSignal()
    @pyqtProperty(QESwapServerNPubListModel, notify=availableSwapServersChanged)
    def availableSwapServers(self):
        if not self._available_swapservers:
            self._available_swapservers = QESwapServerNPubListModel(self._wallet.wallet.config)

        return self._available_swapservers

    def on_offers_updated(self):
        self.availableSwapServers.updateModel(self.recent_offers)

    @pyqtSlot(result=bool)
    def isNostr(self):
        return True  # TODO

    def run_swap_manager(self):
        self._logger.debug('run_swap_manager')
        self.valid = False  # Platurum (BR-873): the rows are of the wallet before
        if (lnworker := self._wallet.wallet.lnworker) is None:
            return
        swap_manager = lnworker.swap_manager

        assert not swap_manager.is_server, 'running as swap server not supported'

        # if not self._wallet.wallet.config.SWAPSERVER_URL and not self._wallet.wallet.config.SWAPSERVER_NPUB:  # TODO enable nostr
        #     self._logger.debug('nostr is preferred but swapserver npub still undefined')

        # FIXME: clearing is_initialized, we might be called because the npub was changed
        swap_manager.is_initialized.clear()
        self.state = QESwapHelper.State.Initialized if swap_manager.is_initialized.is_set() else QESwapHelper.State.Initializing

        swap_transport = swap_manager.create_transport()

        async def swap_transport_task(transport: SwapServerTransport):
            async with transport:
                self.swap_transport = transport
                if not swap_manager.is_initialized.is_set():
                    self.userinfo = _('Initializing...')
                    try:
                        # is_initialized is set if we receive the event of our configured SWAPSERVER_NPUB
                        # This will timeout if no server is configured, or our server didn't publish recently.
                        timeout = transport.connect_timeout + 1
                        await wait_for2(swap_manager.is_initialized.wait(), timeout=timeout)
                        self._logger.debug('swapmanager initialized')
                        self.state = QESwapHelper.State.Initialized
                    except asyncio.TimeoutError:
                        # only fail if we didn't get any offers or couldn't connect at all
                        # otherwise the timeout just means that no offer of the selected npub has
                        # been found (or that there is no npub selected at all), so the prompt should open
                        if isinstance(transport, NostrTransport) and not transport.is_connected.is_set():
                            self.userinfo = _('Error') + ': ' + '\n'.join([
                                _('Could not connect to a Nostr relay.'),
                                _('Please check your relays and network connection')
                            ])
                            self.state = QESwapHelper.State.NoService
                            return
                        elif not isinstance(transport, NostrTransport) or not transport.get_recent_offers():
                            self._logger.debug('Could not find a swap provider.')
                            self.userinfo = _('Could not find a swap provider.')
                            self.state = QESwapHelper.State.NoService
                            return
                    except Exception as e:
                        try:  # swaphelper might be destroyed at this point
                            self.userinfo = _('Error') + ': ' + str(e)
                            self.state = QESwapHelper.State.NoService
                            self._logger.error(str(e))
                        except RuntimeError:
                            pass
                        return

                if isinstance(transport, NostrTransport) and not swap_manager.is_initialized.is_set():
                    # not is_initialized.is_set() = configured provider was not found (or no provider configured)
                    # prompt user to select a swapserver
                    self.recent_offers = transport.get_recent_offers()
                    self.offersUpdated.emit()
                    self.undefinedNPub.emit()
                elif swap_manager.is_initialized.is_set():
                    self.setReadyState()

                while True:
                    # keep fetching new incoming offer events
                    # the slider range will not get updated continuously as it would irritate the user
                    if isinstance(transport, NostrTransport):
                        if (recent_offers := transport.get_recent_offers()) != self.recent_offers:
                            self._logger.debug(f"received new swap offer")
                            self.recent_offers = recent_offers
                            self.offersUpdated.emit()
                    await asyncio.sleep(1)

        def transport_closed_cb(fut: 'concurrent.futures.Future'):
            self.transport_task = None
            if fut.cancelled():
                return
            exc = fut.exception()
            if exc:
                send_exception_to_crash_reporter(exc)

        self.transport_task = asyncio.run_coroutine_threadsafe(
            swap_transport_task(swap_transport),
            get_asyncio_loop()
        )
        self.transport_task.add_done_callback(transport_closed_cb)

    @pyqtSlot()
    def npubSelectionCancelled(self):
        if (self._wallet.wallet.config.SWAPSERVER_NPUB
                not in [offer.server_npub for offer in self.recent_offers]):
            self._logger.debug('nostr is preferred but swapserver npub still undefined')
            if not self._wallet.wallet.config.SWAPSERVER_NPUB:
                self.userinfo = _('No swap provider selected.')
            else:
                self.userinfo = _('Select one of the available swap providers.')
            self.state = QESwapHelper.State.NoService

    @pyqtSlot()
    def setReadyState(self):
        if self._wallet.wallet.config.SWAPSERVER_NPUB \
                or not isinstance(self.swap_transport, NostrTransport):
            self.valid = False  # Platurum (BR-873): the rows are of the provider before, also if the state is the same
            self.state = QESwapHelper.State.ServiceReady
            self.userinfo = QESwapHelper.MESSAGE_SWAP_HOWTO
            self.initSwapSliderRange()

    def update_swap_manager_pair(self):
        """Updates the swap manager pairs to the recent pairs of the selected server"""
        assert self.swap_transport is not None, "No swap transport"
        if isinstance(self.swap_transport, NostrTransport):
            swap_manager = self._wallet.wallet.lnworker.swap_manager
            pair = self.swap_transport.get_offer(self._wallet.wallet.config.SWAPSERVER_NPUB)
            swap_manager.update_pairs(pair.pairs)

    @pyqtSlot()
    def initSwapSliderRange(self):
        lnworker = self._wallet.wallet.lnworker
        swap_manager = lnworker.swap_manager
        # update the swap_manager pair so the newest available data is used below
        self.update_swap_manager_pair()

        """Sets the minimal and maximal amount that can be swapped for the swap
        slider."""
        # tx is updated again afterwards with send_amount in case of normal swap
        # this is just to estimate the maximal spendable onchain amount for HTLC
        self.update_tx('!')
        try:
            max_onchain_spend = self._tx.output_value_for_address(DummyAddress.SWAP)
        except AttributeError:  # happens if there are no utxos
            max_onchain_spend = 0
        reverse = int(min(lnworker.num_sats_can_send(),
                          swap_manager.get_provider_max_forward_amount()))
        max_recv_amt_ln = min(swap_manager.get_provider_max_reverse_amount(), int(lnworker.num_sats_can_receive()))
        max_recv_amt_oc = swap_manager.get_send_amount(max_recv_amt_ln, is_reverse=False) or 0
        forward = int(min(max_recv_amt_oc,
                          # maximally supported swap amount by provider
                          swap_manager.get_provider_max_reverse_amount(),
                          max_onchain_spend))
        # we expect range to adjust the value of the swap slider to be in the
        # correct range, i.e., to correct an overflow when reducing the limits
        self._logger.debug(f'Slider range {-reverse} - {forward}. Pos {self._sliderPos}')
        self.rangeMin = -reverse
        self.rangeMax = forward
        # percentage of void, right or left
        if reverse < forward:
            self._leftVoid = 0.5 * (forward - reverse) / forward
            self._rightVoid = 0
        elif reverse > forward:
            self._leftVoid = 0
            self._rightVoid = - 0.5 * (forward - reverse) / reverse
        else:
            self._leftVoid = 0
            self._rightVoid = 0
        self.leftVoidChanged.emit()
        self.rightVoidChanged.emit()

        if not self.rangeMin <= self._sliderPos <= self.rangeMax:
            # clamp the slider pos into the given limits
            if abs(self._sliderPos - self.rangeMin) < abs(self._sliderPos - self.rangeMax):
                self._sliderPos = self.rangeMin
            else:
                self._sliderPos = self.rangeMax
        self.swap_slider_moved()

    @profiler
    def update_tx(self, onchain_amount: Union[int, str]):
        """Updates the transaction associated with a forward swap."""
        if onchain_amount is None:
            self._tx = None
            self.valid = False
            return
        outputs = [PartialTxOutput.from_address_and_value(DummyAddress.SWAP, onchain_amount)]
        coins = self._wallet.wallet.get_spendable_coins(None)
        fee_policy = FeePolicy('eta:2')
        try:
            self._tx = self._wallet.wallet.make_unsigned_transaction(
                coins=coins,
                outputs=outputs,
                fee_policy=fee_policy)
        except (NotEnoughFunds, NoDynamicFeeEstimates):
            self._tx = None
            self.valid = False

    @qt_event_listener
    def on_event_fee_histogram(self, *args):
        self.swap_slider_moved()

    @qt_event_listener
    def on_event_fee(self, *args):
        self.swap_slider_moved()

    def on_state_changed(self):
        # Platurum (BR-869): the next swap gets its rows (a slot, on the GUI thread: a swap fails on the asyncio thread)
        if self._state == QESwapHelper.State.Failed:
            self.swap_slider_moved()

    def swap_slider_moved(self):
        # Platurum (BR-869, BR-873): from Ok on the rows stay as they are; the next swap starts in these states
        if self._asked or self._state not in [QESwapHelper.State.ServiceReady, QESwapHelper.State.Failed]:
            return
        if (lnworker := self._wallet.wallet.lnworker) is None:
            return

        position = int(self._sliderPos)

        swap_manager = lnworker.swap_manager

        # pay_amount and receive_amounts are always with fees already included
        # so they reflect the net balance change after the swap
        self.isReverse = (position < 0)
        self._send_amount = abs(position)
        self.tosend = QEAmount(amount_sat=self._send_amount)
        self._receive_amount = swap_manager.get_recv_amount(send_amount=self._send_amount, is_reverse=self.isReverse)
        self.toreceive = QEAmount(amount_sat=self._receive_amount)
        # fee breakdown
        self.serverfeeperc = f'{swap_manager.percentage:0.2f}%'
        server_miningfee = swap_manager.mining_fee
        self.serverMiningfee = QEAmount(amount_sat=server_miningfee)
        if self.isReverse:
            self.miningfee = QEAmount(amount_sat=swap_manager.get_fee_for_txbatcher())
            self.check_valid(self._send_amount, self._receive_amount)
        else:
            # update tx only if slider isn't moved for a while
            self.valid = False
            # trigger tx_update_pushback_timer through signal, as this might be called from other thread
            self.requestTxUpdate.emit()

    def tx_update_pushback_timer(self):
        self._fwd_swap_updatetx_timer.start(250)

    def check_valid(self, send_amount, receive_amount):
        if send_amount and receive_amount:
            self.valid = True
        else:
            # add more nuanced error reporting?
            self.valid = False

    def fwd_swap_updatetx(self):
        # if slider is on reverse swap side when timer hits, ignore
        if self.isReverse or self._asked:
            return
        # Platurum (BR-836): once the swap started, _tx is its own tx, whose fee does not change with the estimates
        if self._state not in [QESwapHelper.State.Started, QESwapHelper.State.Success, QESwapHelper.State.Cancelled]:
            self.update_tx(self._send_amount)
        # add lockup fees, but the swap amount is position
        pay_amount = self._send_amount + self._tx.get_fee() if self._tx else 0
        self.miningfee = QEAmount(amount_sat=self._tx.get_fee()) if self._tx else QEAmount()
        self.check_valid(pay_amount, self._receive_amount)

    def do_normal_swap(self, lightning_amount, onchain_amount):
        assert self._tx
        if lightning_amount is None or onchain_amount is None:
            return
        # Platurum (BR-873): what can raise comes before Started, and is read once: the window's wallet might change
        swap_manager = self._wallet.wallet.lnworker.swap_manager
        transport = self.swap_transport
        assert transport is not None, "Swap transport not available"

        # Platurum (BR-170, track swap-wait): the swap, confirmed in front, is a reason of the payment hold until its
        # coroutine ends and it is not pending (the server's HTLCs awaited, or funded with the preimage not yet seen;
        # qepaymenthold.py); never stops the swap
        logger = self._logger
        hold, token = None, None
        try:
            from .qepaymenthold import PaymentHold
            hold = PaymentHold.instance()
            if hold is not None:
                token = hold.note_swap(self._wallet.wallet)
        except Exception as e:
            logger.warning(f'payment hold: {type(e).__name__}: {e}')

        def payment_done():
            try:
                if token is not None:
                    hold.payment_done(token)
            except Exception as e:
                logger.warning(f'payment hold: {type(e).__name__}: {e}')

        async def swap_task():
            try:
                await swap_body()
            finally:
                payment_done()  # outside the guards of a destroyed helper (as do_reverse_swap's)

        async def swap_body():
            try:
                dummy_tx = self._tx = self._create_tx(onchain_amount)
                self.miningfee = QEAmount(amount_sat=dummy_tx.get_fee())
                self.userinfo = _('Performing swap...')
                self._swap, invoice = await swap_manager.request_normal_swap(
                    transport=transport,
                    lightning_amount_sat=lightning_amount,
                    expected_onchain_amount_sat=onchain_amount,
                )

                tx = swap_manager.create_funding_tx(self._swap, dummy_tx, password=self._wallet.password)
                coro2 = swap_manager.wait_for_htlcs_and_broadcast(
                    transport=transport, swap=self._swap, invoice=invoice, tx=tx, check_each_send=True)
                self._fut_htlc_wait = fut = asyncio.create_task(coro2)

                self.canCancel = True
                txid = await fut
                if txid and not swap_manager.is_funding_accepted(self._swap):
                    # Platurum (BR-836): raises if swaphelper is destroyed at this point: then nothing is sent again
                    self.resending = True
                    self._fut_htlc_wait = fut = asyncio.create_task(swap_manager.resend_funding(
                        self._swap, tx, on_not_accepted=self._on_funding_not_accepted,
                        is_wanted=lambda: not self._window_gone))
                    self.canCancel = True  # also if Cancel was pressed just before: it must stop this task
                    if not await fut:
                        self._set_funding_unknown()
                        return
                try:  # swaphelper might be destroyed at this point
                    if txid:
                        self.userinfo = _('Success!')
                        self.state = QESwapHelper.State.Success
                    else:
                        self.userinfo = _('Swap failed!')
                        self.state = QESwapHelper.State.Failed
                except RuntimeError:
                    pass
            except asyncio.CancelledError:
                if self._swap is None or swap_manager.cancel_normal_swap(self._swap):  # None: no swap yet
                    self.userinfo = _('Swap cancelled')
                    self.state = QESwapHelper.State.Cancelled
                else:
                    try:  # swaphelper might be destroyed at this point
                        self.resending = True
                        await swap_manager.funding_send_ended(self._swap, timeout=10)
                        if swap_manager.is_funding_accepted(self._swap):
                            self.userinfo = _('Swap was already funded, refusing to cancel')
                            self.state = QESwapHelper.State.Success
                        else:
                            self._set_funding_unknown()
                    except RuntimeError:
                        pass
            except Exception as e:
                try:  # swaphelper might be destroyed at this point
                    self.state = QESwapHelper.State.Failed
                    self.userinfo = _('Error') + ': ' + str(e)
                    self._logger.error(str(e))
                except RuntimeError:
                    pass
            finally:
                try:  # swaphelper might be destroyed at this point
                    self.canCancel = False
                    self.resending = False
                    self._swap = None
                    self._fut_htlc_wait = None
                except RuntimeError:
                    pass

        try:
            self.state = QESwapHelper.State.Started  # Platurum (BR-873): here, on the GUI thread: a second Ok finds it
            asyncio.run_coroutine_threadsafe(swap_task(), get_asyncio_loop())
        except BaseException:
            payment_done()  # never scheduled
            self.state = QESwapHelper.State.Failed
            raise

    def _on_funding_not_accepted(self):
        self.userinfo = _('Performing swap...') + '\n\n' + _(
            "The network has not accepted the transaction yet. The wallet keeps trying while this window is open. "
            "Do not keep the app closed for more than a day: if the swap goes through meanwhile, "
            "you could lose the swap amount.")

    def _set_funding_unknown(self):
        self.userinfo = _(
            "The network has not accepted the transaction. Most likely the swap did not take place, and your coins "
            "are still in the wallet. If the transaction does get through, the swap goes on as usual. "
            "Open the app again in a day or two and leave it open for a few minutes: until then your channel may "
            "receive less. Otherwise the server may close your channel, and you would lose the amount of a swap "
            "that did get through.")
        # not Failed: that would offer Ok again, with the amounts computed before this swap
        self.state = QESwapHelper.State.Cancelled

    def _create_tx(self, onchain_amount: int) -> PartialTransaction:
        """Platurum (BR-873): the transaction of the rows itself: its coins and its fee are the ones confirmed"""
        assert not self.isReverse
        if [txout.value for txout in self._tx.outputs() if txout.address == DummyAddress.SWAP] != [onchain_amount]:
            raise InvalidSwapParameters("fswap check failed: the transaction is not the one of the amount")
        spendable = {coin.prevout for coin in self._wallet.wallet.get_spendable_coins()}
        if not all(txin.prevout in spendable for txin in self._tx.inputs()):
            raise InvalidSwapParameters("fswap check failed: a coin of the transaction cannot be spent any more")
        return self._tx

    def do_reverse_swap(self, lightning_amount, onchain_amount):
        if lightning_amount is None or onchain_amount is None:
            return
        # Platurum (BR-873): as in do_normal_swap
        swap_manager = self._wallet.wallet.lnworker.swap_manager
        transport = self.swap_transport
        assert transport is not None, "Swap transport not available"
        # Platurum (BR-873): of the rows, as the amounts are: the server is asked for what was confirmed
        expected_onchain_amount = onchain_amount + self.miningfee.satsInt
        prepayment = 2 * self.serverMiningfee.satsInt

        # Platurum (BR-150, track hold-outgoing, F2): the swap's Lightning payment, confirmed in front, is a reason of
        # the payment hold until its coroutine ends and nothing is in flight (qepaymenthold.py); never stops the swap
        logger = self._logger
        hold, token = None, None
        try:
            from .qepaymenthold import PaymentHold
            hold = PaymentHold.instance()
            if hold is not None:
                token = hold.note_payment(self._wallet.wallet)
        except Exception as e:
            logger.warning(f'payment hold: {type(e).__name__}: {e}')

        def payment_done():
            try:
                if token is not None:
                    hold.payment_done(token)
            except Exception as e:
                logger.warning(f'payment hold: {type(e).__name__}: {e}')

        async def swap_task():
            try:
                await swap_body()
            finally:
                payment_done()  # outside the guards of a destroyed helper (check of v1, 13c)

        async def swap_body():
            try:
                self.userinfo = _('Performing swap...')
                await swap_manager.is_initialized.wait()
                txid = await swap_manager.reverse_swap(
                    transport=transport,
                    lightning_amount_sat=lightning_amount,
                    expected_onchain_amount_sat=expected_onchain_amount,
                    prepayment_sat=prepayment,
                )
                try:  # swaphelper might be destroyed at this point
                    if txid:
                        self.userinfo = _('Success!')
                        self.state = QESwapHelper.State.Success
                    else:
                        self.userinfo = _('Swap failed!')
                        self.state = QESwapHelper.State.Failed
                except RuntimeError:
                    pass
            except Exception as e:
                try:  # swaphelper might be destroyed at this point
                    self.state = QESwapHelper.State.Failed
                    msg = _('Timeout') if isinstance(e, TimeoutError) else str(e)
                    self.userinfo = _('Error') + ': ' + msg
                    self._logger.error(str(e))
                except RuntimeError:
                    pass

        try:
            self.state = QESwapHelper.State.Started  # Platurum (BR-873): here, on the GUI thread: a second Ok finds it
            asyncio.run_coroutine_threadsafe(swap_task(), get_asyncio_loop())
        except BaseException:
            payment_done()  # never scheduled
            self.state = QESwapHelper.State.Failed
            raise

    @pyqtSlot()
    def executeSwap(self):
        if self._asked or not self._may_start():
            return
        if not self._wallet.wallet.network:
            self.error.emit(_("You are offline."))
            return
        self.asked = True
        self._do_execute_swap()

    def _may_start(self) -> bool:
        return self._valid and self._state in [QESwapHelper.State.ServiceReady, QESwapHelper.State.Failed]

    def _not_confirmed(self):
        self.asked = False
        self.swap_slider_moved()  # what the rows did not follow under the question

    @auth_protect(message=_('Confirm Lightning swap?'), reject='_not_confirmed')
    def _do_execute_swap(self):
        if not self._may_start():  # Platurum (BR-873): another provider or wallet under the question
            self._not_confirmed()
            return
        self.asked = False
        if self.isReverse:
            lightning_amount = self._send_amount
            onchain_amount = self._receive_amount
            self.do_reverse_swap(lightning_amount, onchain_amount)
        else:
            lightning_amount = self._receive_amount
            onchain_amount = self._send_amount
            self.do_normal_swap(lightning_amount, onchain_amount)

    @pyqtSlot()
    def cancelNormalSwap(self):
        assert self._swap
        self.canCancel = False
        self._fut_htlc_wait.cancel()
