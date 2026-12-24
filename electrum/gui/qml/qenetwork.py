import asyncio
import os
import threading
import time
import weakref
from typing import TYPE_CHECKING, Optional, NamedTuple, Callable

from PyQt6.QtCore import pyqtProperty, pyqtSignal, QObject, pyqtSlot, Qt, QTimer

from electrum.i18n import _
from electrum.logging import get_logger
from electrum import constants
from electrum.lnutil import NoPathFound
from electrum.network import ProxySettings
from electrum.interface import ServerAddr
from electrum.fee_policy import FEERATE_DEFAULT_RELAY
from electrum.util import event_listener, age
from electrum.gossip_catch_up import BackgroundCatchUpManager
from electrum import channel_watch
from electrum.channel_watch import ChannelWatchManager

from electrum.gui.common_qt.util import QtEventListener

from .qeconfig import QEConfig
from .qeserverlistmodel import QEServerListModel

if TYPE_CHECKING:
    from electrum.network import Network


# Platurum (BR-17, plan v3 §2): whether the map of the Lightning Network (the gossip graph) is still being
# loaded, told from the core's own figures. The rule is "in doubt, today's behaviour": the app says "loading"
# only when the map is known to be incomplete, never on a stale or missing estimate.

class GossipMapPhase:
    NONE = 'none'          # not loading (or no gossip at all)
    DISK = 'disk'          # the stored map is being read from the device
    DOWNLOAD = 'download'  # the map is being fetched from the network


class GossipMapReading(NamedTuple):
    loading: bool
    percent: Optional[int]  # the core's estimate (LNGossip.get_sync_progress_estimate), None when it has none
    phase: str              # GossipMapPhase
    displayed: int          # what Home and the Network page show: the estimate, 0, or -1 (no number shown)


class GossipMapState:
    """Rules R0-R6 of plan v3 §2 (with edits E1, E2 of its check), applied to a Network.
    Only the loading flag latches, per map (a db object), never the percentage shown."""

    LATCH_READINGS = 3   # consecutive readings of 100 %...
    LATCH_SECONDS = 30   # ...spanning at least this long (the estimate "often jumps back", LNGossip.wait_for_sync)
    ESTIMATE_FLOOR_CHANNELS = 200  # below it the core's estimate is 0 by construction (get_sync_progress_estimate)

    def __init__(self, *, clock: Callable[[], float] = time.monotonic):
        self._lock = threading.Lock()
        self._clock = clock
        self._latched_db = None  # type: Optional[weakref.ref]
        self._run_db = None  # type: Optional[weakref.ref]  # the db the current run of full readings is about
        self._run_times = []  # times of the current run of consecutive readings of 100 %

    def update(self, network) -> GossipMapReading:
        with self._lock:
            return self._update(network)

    def _reset_run(self) -> None:
        self._run_db = None
        self._run_times = []

    @staticmethod
    def _displayed(percent: Optional[int], num_usable_channels: int) -> int:
        if percent is not None:
            return percent
        return 0 if not num_usable_channels else -1

    def _update(self, network) -> GossipMapReading:
        db = getattr(network, 'channel_db', None) if network else None
        lngossip = getattr(network, 'lngossip', None) if network else None
        # R0: trampoline, or the gossip not started: today's behaviour
        if db is None or lngossip is None:
            self._reset_run()
            return GossipMapReading(False, None, GossipMapPhase.NONE, 0)
        num_usable = db.num_usable_channels
        latched = self._latched_db is not None and self._latched_db() is db
        # R2: the stored map is still being read (a payment would fail with ChannelDBNotLoaded)
        if not latched and not db.data_loaded.is_set():
            self._reset_run()
            return GossipMapReading(True, None, GossipMapPhase.DISK, self._displayed(None, num_usable))
        current, _total, percent = lngossip.get_sync_progress_estimate()
        displayed = self._displayed(percent, num_usable)
        # R1: this map was complete earlier in the session
        if latched:
            return GossipMapReading(False, percent, GossipMapPhase.NONE, displayed)
        # R2b: an empty map on mainnet is not complete, whatever the estimate says
        if constants.net.NET_NAME == 'mainnet' and num_usable == 0:
            self._reset_run()
            return GossipMapReading(True, None, GossipMapPhase.DOWNLOAD, displayed)
        # R3: no estimate (no gossip peers: app start, paused in the background, blocked port)
        if percent is None:
            self._reset_run()
            return GossipMapReading(False, None, GossipMapPhase.NONE, displayed)
        # R4/R5: a small graph, where the estimate is 0 by construction
        if current is not None and current < self.ESTIMATE_FLOOR_CHANNELS:
            self._reset_run()
            if len(lngossip.unknown_ids):
                return GossipMapReading(True, 0, GossipMapPhase.DOWNLOAD, displayed)
            return GossipMapReading(False, 0, GossipMapPhase.NONE, displayed)
        # R6
        if percent >= 100:
            now = self._clock()
            if self._run_db is None or self._run_db() is not db:
                self._run_db = weakref.ref(db)
                self._run_times = []
            self._run_times.append(now)
            if (len(self._run_times) >= self.LATCH_READINGS
                    and self._run_times[-1] - self._run_times[0] >= self.LATCH_SECONDS):
                self._latched_db = weakref.ref(db)
                self._reset_run()
            return GossipMapReading(False, percent, GossipMapPhase.NONE, displayed)
        self._reset_run()
        return GossipMapReading(True, percent, GossipMapPhase.DOWNLOAD, displayed)


# the state of the app: shared by QENetwork and the wording of payment errors
GOSSIP_MAP_STATE = GossipMapState()

# While the map is said to be loading, QENetwork reads its state again this often: no event of the core tells
# that the gossip peers went away (LNPeerManager.peer_closed fires none), and without peers the estimate is gone
# (R3, not loading), so the notice would otherwise keep a stale "still downloading (N%)".
GOSSIP_MAP_RECHECK_MS = 10_000

# the text of ChannelDBNotLoaded as the core raises it (channel_db.py), pinned by a cell
_CHANNEL_DB_NOT_LOADED_TEXT = "channelDB data not loaded yet!"


def gossip_map_notice(reading: GossipMapReading) -> str:
    """The line the app shows while the map is loading, '' otherwise."""
    if not reading.loading:
        return ''
    if reading.phase == GossipMapPhase.DISK:
        return _('The map of the Lightning Network is loading.')
    if reading.percent is not None:
        return _('The map of the Lightning Network is still downloading ({}%). Until it is complete, payments may '
                 'not find a route. The first download takes tens of megabytes; Wi-Fi is recommended.').format(
            reading.percent)
    return _('The map of the Lightning Network is still downloading. Until it is complete, payments may not find '
             'a route. The first download takes tens of megabytes; Wi-Fi is recommended.')


def explain_payment_failure(network, reason: str, *, state: GossipMapState = None) -> str:
    """The reason of a failed payment as the user is told it: a bare "No path found" (or the core's
    "not loaded" error) while the map is still loading says so; any other reason, and any reason
    once the map is complete or in trampoline mode, is returned unchanged."""
    if reason not in (str(NoPathFound()), _CHANNEL_DB_NOT_LOADED_TEXT):
        return reason
    try:
        reading = (state or GOSSIP_MAP_STATE).update(network)
    except Exception:
        get_logger(__name__).exception('could not tell the state of the network map')
        return reason
    if not reading.loading:
        return reason
    if reading.phase == GossipMapPhase.DISK:
        return _('No route found: the map of the Lightning Network is still loading. Try again in a moment.')
    if reading.percent is not None:
        return _('No route found: the map of the Lightning Network is still downloading ({}%). '
                 'Try again in a few minutes.').format(reading.percent)
    return _('No route found: the map of the Lightning Network is still downloading. Try again in a few minutes.')


def _note_channel_watch_state(config, state, now=None) -> bool:
    """Platurum (BR-391, track watch-reminder plan v2 D1′, N4): the app's window came to the front - a human use, which
    the reminder to open the app counts from (electrum/channel_watch.py note_in_front). Any other state - inactive,
    suspended (a job that woke the app up), hidden - is not. Returns whether it got recorded; never raises."""
    if state != Qt.ApplicationState.ApplicationActive:
        return False
    channel_watch.note_in_front(config, now)
    return True


class QENetwork(QObject, QtEventListener):
    _logger = get_logger(__name__)

    networkUpdated = pyqtSignal()
    blockchainUpdated = pyqtSignal()
    heightChanged = pyqtSignal([int], arguments=['height'])  # local blockchain height
    serverHeightChanged = pyqtSignal([int], arguments=['height'])
    proxySet = pyqtSignal()
    proxyChanged = pyqtSignal()
    torProbeFinished = pyqtSignal([str, int], arguments=['host', 'port'])
    statusChanged = pyqtSignal()
    feeHistogramUpdated = pyqtSignal()
    chaintipsChanged = pyqtSignal()
    isLaggingChanged = pyqtSignal()
    gossipUpdated = pyqtSignal()
    backgroundRestrictedChanged = pyqtSignal()
    unusedAppRestrictedChanged = pyqtSignal()
    unusedAppCardTitleDotChanged = pyqtSignal()  # BR-729: with every unusedAppRestrictedChanged, and a press alone
    gossipMapChanged = pyqtSignal()  # the state of the network map (GossipMapState), on any change of it

    # shared signal for static properties
    dataChanged = pyqtSignal()

    _height = 0
    _server = ""
    _is_connected = False
    _server_status = ""
    _network_status = ""
    _chaintips = 1
    _islagging = False
    _fee_histogram = []
    _gossipPeers = 0
    _gossipUnknownChannels = 0
    _gossipDbNodes = 0
    _gossipDbChannels = 0
    _gossipDbPolicies = 0

    def __init__(self, network: 'Network', parent=None):
        super().__init__(parent)
        assert network, "--offline is not yet implemented for this GUI"  # TODO
        self.network = network
        self._serverListModel = None
        self._height = network.get_local_height()  # init here, update event can take a while
        self._server_height = network.get_server_height()  # init here, update event can take a while
        self._gossip_map_lock = threading.Lock()
        self._gossip_map = GossipMapReading(False, None, GossipMapPhase.NONE, 0)
        self._gossip_map_timer = QTimer(self)
        self._gossip_map_timer.setInterval(GOSSIP_MAP_RECHECK_MS)
        self._gossip_map_timer.timeout.connect(self._recompute_gossip_map)
        # the state changes on the event loop's thread too: the timer is started and stopped on the Qt thread
        self.gossipMapChanged.connect(self._follow_gossip_map)
        self.register_callbacks()
        self.destroyed.connect(lambda: self.on_destroy())

        QEConfig.instance.useGossipChanged.connect(self.on_gossip_setting_changed)
        self._recompute_gossip_map()

        self._background_catch_up = None  # type: Optional[BackgroundCatchUpManager]
        self._channel_watch = None  # type: Optional[ChannelWatchManager]  # (Android: _init_channel_watch)
        self._unused_app_card_opened = False  # BR-539: «Open settings» of the card pressed, the tab not left since
        # BR-729: the dot at the card's title, memory of the running app only. None: as the tab's own dot; True: the tab put
        # its dot out, the card was not pressed since; False: «Open settings» or «Hide» pressed
        self._unused_app_card_lit = None  # type: Optional[bool]
        self.unusedAppRestrictedChanged.connect(self.unusedAppCardTitleDotChanged)
        if 'ANDROID_DATA' in os.environ:
            try:
                self._init_background_catch_up()
            except Exception:
                self._logger.exception("could not set up the catch-ups on gossip in the background")
            try:
                self._init_channel_watch()
            except Exception:
                self._logger.exception("could not set up the channel checks in the background")

    def _init_background_catch_up(self):
        """Lets android update the gossip db from time to time while the app is not in use."""
        manager = BackgroundCatchUpManager.for_android_app(self.network.config)
        self._background_catch_up = manager
        asyncio.run_coroutine_threadsafe(manager.poll_loop(self.network), self.network.asyncio_loop)
        QEConfig.instance.useGossipChanged.connect(manager.update_schedule)
        QEConfig.instance.gossipBackgroundSyncChanged.connect(manager.update_schedule)
        QEConfig.instance.useGossipChanged.connect(self.backgroundRestrictedChanged)
        QEConfig.instance.gossipBackgroundSyncChanged.connect(self.backgroundRestrictedChanged)
        if not manager.is_started:  # normally done already, before the daemon got created
            manager.on_app_start()
        from .qeapp import follow_application_state  # (here: qeapp imports this module)
        follow_application_state(self._on_application_state_changed)  # BR-160: the state Qt holds, not the argument

    def _init_channel_watch(self):
        """Platurum (BR-135): when the OS wakes the app up to check the channels, the check runs on this network,
        and the loaded wallets get time to catch up (see electrum/channel_watch.py)."""
        # Platurum (BR-391, plan v2 D1′, E13): first and on its own - a failure of the manager below must not cost the
        # record of the person's use
        try:
            from .qeapp import follow_application_state  # (here: qeapp imports this module)
            from PyQt6.QtGui import QGuiApplication
            config = self.network.config
            follow_application_state(lambda state: _note_channel_watch_state(config, state))
            app = QGuiApplication.instance()
            if isinstance(app, QGuiApplication):
                _note_channel_watch_state(config, app.applicationState())
        except Exception:
            self._logger.exception("could not follow the use of the app for the reminder")
        manager = ChannelWatchManager.for_android_app(self.network.config)
        self._channel_watch = manager

        def loaded_wallets():
            from .qedaemon import QEDaemon
            daemon = QEDaemon.instance.daemon if QEDaemon.instance else None
            return list(daemon.get_wallets().values()) if daemon else []
        manager.get_wallets = loaded_wallets
        # Platurum (BR-712): after a reset of the settings update_schedule leaves the job as it is until the terms of use
        # are accepted; a job the OS had dropped by then ("Force stop") comes back here, not at the app's next start. A
        # job that is scheduled already keeps its period (ChannelWatchJobService.schedule)
        QEConfig.instance.termsOfUseChanged.connect(manager.update_schedule)
        if not manager.is_started:  # normally done already, before the daemon got created
            manager.on_app_start()
        asyncio.run_coroutine_threadsafe(manager.poll_loop(self.network), self.network.asyncio_loop)

    def _on_application_state_changed(self, state):
        """the user left the app, or came back to it"""
        try:
            manager = self._background_catch_up
            manager.set_app_in_background(state != Qt.ApplicationState.ApplicationActive)
            # not to wait for its next poll, e.g. to resume the gossip right when the user comes back
            self.network.asyncio_loop.call_soon_threadsafe(manager.poll_safely, self.network)
        except Exception:
            self._logger.exception("could not handle the change of the application state")

    def on_destroy(self):
        self.unregister_callbacks()

    @event_listener
    def on_event_network_updated(self, *args):
        self.networkUpdated.emit()
        self._update_status()
        self._recompute_gossip_map()

    @event_listener
    def on_event_blockchain_updated(self):
        if self._height != self.network.get_local_height():
            self._height = self.network.get_local_height()
            self._logger.debug('new height: %d' % self._height)
            self.heightChanged.emit(self._height)
        self.blockchainUpdated.emit()

    @event_listener
    def on_event_default_server_changed(self, *args):
        self._update_status()

    @event_listener
    def on_event_proxy_set(self, *args):
        self._logger.debug('proxy set')
        self.proxySet.emit()
        self.proxyTorChanged.emit()

    @event_listener
    def on_event_tor_probed(self, *args):
        self.proxyTorChanged.emit()

    def _update_status(self):
        server = str(self.network.get_parameters().server)
        if self._server != server:
            self._server = server
            self.statusChanged.emit()
        network_status = self.network.get_status()
        if self._network_status != network_status:
            self._logger.debug('network_status updated: %s' % network_status)
            self._network_status = network_status
            self.statusChanged.emit()
        is_connected = self.network.is_connected()
        if self._is_connected != is_connected:
            self._is_connected = is_connected
            self.statusChanged.emit()
        server_status = self.network.get_connection_status_for_GUI()
        if self._server_status != server_status:
            self._logger.debug('server_status updated: %s' % server_status)
            self._server_status = server_status
            self.statusChanged.emit()
        server_height = self.network.get_server_height()
        if self._server_height != server_height:
            self._logger.debug(f'server_height updated: {server_height}')
            self._server_height = server_height
            self.serverHeightChanged.emit(server_height)
        chains = len(self.network.get_blockchains())
        if chains != self._chaintips:
            self._logger.debug('chain tips # changed: %d', chains)
            self._chaintips = chains
            self.chaintipsChanged.emit()
        server_lag = self.network.get_local_height() - self.network.get_server_height()
        if self._islagging ^ (server_lag > 1):
            self._logger.debug('lagging changed: %s', str(server_lag > 1))
            self._islagging = server_lag > 1
            self.isLaggingChanged.emit()

    @event_listener
    def on_event_status(self, *args):
        self._update_status()

    @event_listener
    def on_event_fee_histogram(self, histogram):
        self._logger.debug(f'fee histogram updated')
        self.update_histogram(histogram)

    def update_histogram(self, histogram):
        capped_histogram, bytes_current = histogram.get_capped_data()
        # add clamping attributes for the GUI
        self._fee_histogram = {
            'histogram': capped_histogram,
            'total': bytes_current,
            'min_fee': capped_histogram[-1][0] if capped_histogram else FEERATE_DEFAULT_RELAY/1000,
            'max_fee': capped_histogram[0][0] if capped_histogram else FEERATE_DEFAULT_RELAY/1000
        }
        self.feeHistogramUpdated.emit()

    @event_listener
    def on_event_channel_db(self, num_nodes, num_channels, num_policies, num_usable_channels):
        num_channels = num_usable_channels  # (the others get pruned shortly, see ChannelDB.update_counts)
        changed = False
        if self._gossipDbNodes != num_nodes:
            self._gossipDbNodes = num_nodes
            changed = True
        if self._gossipDbChannels != num_channels:
            self._gossipDbChannels = num_channels
            changed = True
        if self._gossipDbPolicies != num_policies:
            self._gossipDbPolicies = num_policies
            changed = True
        if changed:
            self._logger.debug(f'channel_db: {num_nodes} nodes, {num_channels} channels, {num_policies} policies')
        self.gossipUpdated.emit()

    @event_listener
    def on_event_gossip_peers(self, num_peers):
        self._recompute_gossip_map()
        self._logger.debug(f'gossip peers {num_peers}')
        self._gossipPeers = num_peers
        self.gossipUpdated.emit()

    @event_listener
    def on_event_unknown_channels(self, unknown):
        self._recompute_gossip_map()
        if unknown == 0 and self._gossipUnknownChannels == 0:  # TODO: backend sends a lot of unknown=0 events
            return
        self._logger.debug(f'unknown channels {unknown}')
        self._gossipUnknownChannels = unknown
        self.gossipUpdated.emit()

    def on_gossip_setting_changed(self):
        if not self.network:
            return
        if QEConfig.instance.useGossip:
            self.network.start_gossip()
        else:
            self.network.run_from_another_thread(self.network.stop_gossip())
        self._recompute_gossip_map()

    # --- Platurum: the state of the network map (plan v3 §2)

    @event_listener
    def on_event_ln_gossip_sync_progress(self, *args):
        self._recompute_gossip_map()

    @event_listener
    def on_event_gossip_db_loaded(self, *args):
        self._recompute_gossip_map()

    def _recompute_gossip_map(self) -> None:
        """Reads the state of the map again; QML hears of every change of it, also of the flag alone.
        Called from the event loop's thread and from the Qt thread: one lock for reading and storing,
        so that an older state never overwrites a newer one."""
        try:
            with self._gossip_map_lock:
                reading = GOSSIP_MAP_STATE.update(self.network)
                if reading == self._gossip_map:
                    return
                self._gossip_map = reading
        except Exception:
            self._logger.exception('could not tell the state of the network map')
            return
        self.gossipMapChanged.emit()

    @pyqtSlot()
    def _follow_gossip_map(self) -> None:
        """Rechecks the map every GOSSIP_MAP_RECHECK_MS while it is said to be loading, and only then (not with
        trampoline: no map, never loading)."""
        if self._gossip_map.loading:
            if not self._gossip_map_timer.isActive():
                self._gossip_map_timer.start()
        else:
            self._gossip_map_timer.stop()

    @pyqtProperty(bool, notify=gossipMapChanged)
    def gossipMapLoading(self):
        return self._gossip_map.loading

    @pyqtProperty(int, notify=gossipMapChanged)
    def gossipSyncProgress(self):
        """the core's estimate in percent; -1 when it has none for a map that is not empty (no number shown)"""
        return self._gossip_map.displayed

    @pyqtProperty(str, notify=gossipMapChanged)
    def gossipMapNotice(self):
        return gossip_map_notice(self._gossip_map)

    @pyqtProperty(int, notify=heightChanged)
    def height(self):  # local blockchain height
        return self._height

    @pyqtProperty(int, notify=serverHeightChanged)
    def serverHeight(self):
        return self._server_height

    autoConnectChanged = pyqtSignal()
    @pyqtProperty(bool, notify=autoConnectChanged)
    def autoConnect(self):
        return self.network.config.NETWORK_AUTO_CONNECT

    # auto_connect is actually a tri-state, expose the undefined case
    @pyqtProperty(bool, notify=autoConnectChanged)
    def autoConnectDefined(self):
        return self.network.config.cv.NETWORK_AUTO_CONNECT.is_set()

    @pyqtProperty(str, notify=statusChanged)
    def server(self):
        return self._server

    @pyqtSlot(str, result=bool)
    def isValidServerAddress(self, server: str) -> bool:
        return ServerAddr.from_str_with_inference(server) is not None

    @pyqtSlot(str, bool, bool)
    def setServerParameters(self, server_str: str, auto_connect: bool, one_server: bool):
        net_params = self.network.get_parameters()
        server = ServerAddr.from_str_with_inference(server_str)
        if server == net_params.server and auto_connect == net_params.auto_connect and one_server == net_params.oneserver:
            return
        if server != net_params.server:
            if server is None:
                if not auto_connect:
                    return
                server = net_params.server
            self.statusChanged.emit()
        if auto_connect != net_params.auto_connect:
            # (saved below, together with the server: Network.set_parameters)
            self.network.config.cv.NETWORK_AUTO_CONNECT.set(auto_connect, save=False)
            self.autoConnectChanged.emit()
        net_params = net_params._replace(server=server, auto_connect=auto_connect, oneserver=one_server)
        self.network.run_from_another_thread(self.network.set_parameters(net_params))

    @pyqtProperty(str, notify=statusChanged)
    def serverWithStatus(self):
        server = self._server
        if not self.network.is_connected():  # connecting or disconnected
            # Platurum (BR-62): one translatable phrase with the server as its placeholder
            return _('{} (connecting…)').format(server)
        return server

    @pyqtProperty(str, notify=statusChanged)
    def status(self):
        return self._network_status

    @pyqtProperty(str, notify=statusChanged)
    def serverStatus(self):
        return self.network.get_connection_status_for_GUI()

    @pyqtProperty(bool, notify=statusChanged)
    def isConnected(self):
        return self._is_connected

    @pyqtProperty(int, notify=chaintipsChanged)
    def chaintips(self):
        return self._chaintips

    @pyqtProperty(bool, notify=isLaggingChanged)
    def isLagging(self):
        return self._islagging

    @pyqtProperty(bool, notify=dataChanged)
    def isTestNet(self):
        return constants.net.TESTNET

    @pyqtProperty(str, notify=dataChanged)
    def networkName(self):
        return constants.net.__name__.replace('Bitcoin', '')

    @pyqtProperty('QVariantMap', notify=proxyChanged)
    def proxy(self):
        net_params = self.network.get_parameters()
        proxy = net_params.proxy
        return proxy.to_dict()

    @proxy.setter
    def proxy(self, proxy_dict):
        net_params = self.network.get_parameters()
        proxy = ProxySettings.from_dict(proxy_dict)
        net_params = net_params._replace(proxy=proxy)
        self.network.run_from_another_thread(self.network.set_parameters(net_params))
        self.proxyChanged.emit()

    proxyTorChanged = pyqtSignal()
    @pyqtProperty(bool, notify=proxyTorChanged)
    def isProxyTor(self):
        return bool(self.network.is_proxy_tor)

    @pyqtProperty(bool, notify=statusChanged)
    def oneServer(self):
        return self.network.oneserver

    @pyqtProperty('QVariant', notify=feeHistogramUpdated)
    def feeHistogram(self):
        return self._fee_histogram

    @pyqtProperty(bool, notify=backgroundRestrictedChanged)
    def backgroundRestricted(self):
        """whether android optimizes our battery use, which delays the updates of the gossip in the background"""
        manager = self._background_catch_up
        try:
            return bool(manager and manager.is_restricted_by_the_os())
        except Exception:
            self._logger.exception("could not tell whether the OS restricts us in the background")
            return False

    @pyqtSlot()
    def refreshBackgroundRestricted(self):
        """to be called when the user comes back to the app: they might have changed it in the settings of the OS"""
        self.backgroundRestrictedChanged.emit()

    @pyqtProperty(bool, notify=unusedAppRestrictedChanged)
    def unusedAppRestricted(self):
        """Platurum (BR-391, plan v2 D5): whether Android (12+) may pause the app if unused while channels are watched:
        the Settings row is shown then"""
        manager = getattr(self, '_channel_watch', None)
        try:
            return bool(manager and manager.is_paused_if_unused())
        except Exception:
            self._logger.exception("could not tell whether the OS may pause the app")
            return False

    def _unused_app_card(self) -> str:
        manager = getattr(self, '_channel_watch', None)
        if not manager or manager.is_unused_app_card_hidden():
            return ''
        opened = getattr(self, '_unused_app_card_opened', False)
        if manager.is_paused_if_unused():
            return 'still' if opened else 'ask'
        # «Done» only on the switch itself: no channel left, or a store that cannot be read now, says nothing of it
        return 'done' if opened and manager.is_unused_app_switch_off() else ''

    @pyqtProperty(str, notify=unusedAppRestrictedChanged)
    def unusedAppCard(self):
        """Platurum (BR-539, 1.1.1): the card «Channel checks in the background» of the Channels tab, instead of the
        window of 1.1.0 at the start. '' — not shown (Android cannot pause the app, or the person hid the card);
        'ask' — Android may pause it (as unusedAppRestricted); 'still' — the person came back from the settings the
        card opened and the switch is still on; 'done' — came back with it off and channels are still watched (until
        the tab is left: leaveUnusedAppCard)"""
        try:
            return self._unused_app_card()
        except Exception:
            self._logger.exception("could not tell the state of the card about pausing the app")
            return ''

    @pyqtProperty(bool, notify=unusedAppRestrictedChanged)
    def unusedAppCardDot(self):
        """the red dot of the Channels tab: the card asks and was never on the screen (markUnusedAppCardSeen)"""
        manager = getattr(self, '_channel_watch', None)
        try:
            return self._unused_app_card() == 'ask' and not manager.is_unused_app_card_seen()
        except Exception:
            self._logger.exception("could not tell whether the card about pausing the app was seen")
            return False

    @pyqtProperty(bool, notify=unusedAppCardTitleDotChanged)
    def unusedAppCardTitleDot(self):
        """BR-729: the dot at the title of the card that lit the tab's dot, until the card is pressed"""
        lit = getattr(self, '_unused_app_card_lit', None)
        if lit is None:
            return self.unusedAppCardDot
        return lit and self.unusedAppCard == 'ask'

    @pyqtSlot()
    def unusedAppCardPressed(self):
        """BR-729: a button of the card: the dot of its title goes out, nothing else of the card changes under the finger"""
        self._unused_app_card_lit = False
        self.unusedAppCardTitleDotChanged.emit()

    @pyqtProperty(str, notify=unusedAppRestrictedChanged)
    def unusedAppSwitchKind(self):
        """how this phone's settings name the switch: 'samsung' («Remove permissions if app is unused»), 'manage'
        (Android 15+: «Manage app if unused»), 'pause' (Android 12-14: «Pause app activity if unused»)"""
        manager = getattr(self, '_channel_watch', None)
        try:
            return manager.unused_app_switch_kind() if manager else 'pause'
        except Exception:
            self._logger.exception("could not tell how the phone names the switch")
            return 'pause'

    @pyqtSlot()
    def markUnusedAppCardSeen(self):
        """the Channels tab is open while the card asks: its dot goes out for good"""
        manager = getattr(self, '_channel_watch', None)
        try:
            if manager and self._unused_app_card() == 'ask' and not manager.is_unused_app_card_seen():
                manager.mark_unused_app_card_seen()
                if getattr(self, '_unused_app_card_lit', None) is None:
                    self._unused_app_card_lit = True  # BR-729: the card keeps the dot
                self.unusedAppRestrictedChanged.emit()
        except Exception:
            self._logger.exception("could not record that the card about pausing the app was seen")

    @pyqtSlot()
    def hideUnusedAppCard(self):
        """«Hide»: the card never comes back (the Settings row stays)"""
        manager = getattr(self, '_channel_watch', None)
        try:
            if manager:
                manager.hide_unused_app_card()
        except Exception:
            self._logger.exception("could not hide the card about pausing the app")
        self._unused_app_card_opened = False
        self.unusedAppRestrictedChanged.emit()

    @pyqtSlot()
    def openUnusedAppSettingsFromCard(self):
        """«Open settings» of the card: on the way back the card says «Done» or «The switch is still on»
        (refreshUnusedAppRestricted, main.qml): the card does not change under the finger before the person left. If
        the screen did not open, nobody was in the settings: the card keeps asking"""
        if self.openUnusedAppSettings():
            self._unused_app_card_opened = True

    @pyqtSlot()
    def leaveUnusedAppCard(self):
        """the Channels tab was left: «Done» goes away, «still on» is the ask again"""
        if getattr(self, '_unused_app_card_opened', False):
            self._unused_app_card_opened = False
            self.unusedAppRestrictedChanged.emit()

    @pyqtSlot(result=bool)
    def openUnusedAppSettings(self) -> bool:
        """returns whether the screen of the OS got shown"""
        manager = getattr(self, '_channel_watch', None)
        try:
            return bool(manager and manager.open_unused_app_settings())
        except Exception:
            self._logger.exception("could not open the settings of the app")
            return False

    @pyqtSlot()
    def refreshUnusedAppRestricted(self):
        """to be called when the user comes back to the app: they might have changed it in the settings of the OS"""
        try:
            if self._unused_app_card() not in ('ask', 'still'):
                self._unused_app_card_lit = None  # BR-729: the cause is gone, and the dot of the title with it
        except Exception:
            self._logger.exception("could not tell whether the card about pausing the app is still due")
        self.unusedAppRestrictedChanged.emit()

    @pyqtSlot()
    def requestUnrestrictedBackground(self):
        manager = self._background_catch_up
        try:
            if manager:
                manager.request_to_lift_restriction()
        except Exception:
            self._logger.exception("could not open the battery settings of the OS")

    def _last_background_catch_up_text(self) -> str:
        """when the gossip was last updated while the app was not in use. empty if never, or not this session"""
        entry = self._background_catch_up.last_catch_up if self._background_catch_up else None
        if not entry or not entry.get('caught_up') or not isinstance(entry.get('finished'), int):
            return ''
        return age(entry['finished'])

    @pyqtProperty('QVariantMap', notify=gossipUpdated)
    def gossipInfo(self):
        return {
            'peers': self._gossipPeers,
            'unknown_channels': self._gossipUnknownChannels,
            'db_nodes': self._gossipDbNodes,
            'db_channels': self._gossipDbChannels,
            'db_policies': self._gossipDbPolicies,
            'last_background_catch_up': self._last_background_catch_up_text(),
        }

    serverListModelChanged = pyqtSignal()
    @pyqtProperty(QEServerListModel, notify=serverListModelChanged)
    def serverListModel(self):
        if self._serverListModel is None:
            self._serverListModel = QEServerListModel(self.network)
        return self._serverListModel

    @pyqtSlot()
    def probeTor(self):
        ProxySettings.probe_tor(self.torProbeFinished.emit)  # via signal
