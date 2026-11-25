"""Platurum (BR-141, track away-peers, plans v2-v4 in its .track/): when the user leaves the app, a payment sent to it
fails at once instead of hanging until the user comes back. Android freezes a cached process about ten seconds after it
leaves the screen; a peer that still believes us connected sends its HTLC into the frozen process, and the payer waits.
So, once the app has been away for GRACE_MS, the Lightning peers of every loaded wallet are paused (LNWallet.pause_peers:
connections closed, the reconnect loop held), and they are resumed when the user comes back.

«Away» is told by org.electrum.launch.AwayClock: no activity of the app is started (any class: the system's biometric
prompt before a payment runs over our own BiometricActivity), and not «asleep on top» (the screen turned off with the app
in front does not freeze it). A wallet is not paused while it needs its peers: a payment of ours in flight, a channel
being opened, a swap that waits for its HTLCs (BR-170), a busy channel (LNWallet.why_peers_are_needed, channels_busy);
no wallet is paused while the payment hold runs, whatever its reason — a payment awaited, one of ours in flight, a swap
in progress (BR-134, qepaymenthold). A pause that landed before such a need arose is not lifted by it (a paused wallet
only repeats its pause until the user comes back). The pause is never stored: a new process starts unpaused.

Runs on the asyncio thread: entries from the GUI thread are posted; the tick runs every TICK_S while the app is not in
front (Qt's GUI thread is stopped in the background).
"""
import asyncio
from typing import Callable, Iterable, Optional, TYPE_CHECKING

from electrum.logging import Logger

from .qepaymenthold import PaymentHold, channels_busy

if TYPE_CHECKING:
    from electrum.wallet import Abstract_Wallet


class AndroidAwayClock:
    """the Java side, org.electrum.launch.AwayClock (its static awayMillis)"""

    def __init__(self, java_class):
        self._java = java_class

    def away_ms(self) -> int:
        return int(self._java.awayMillis())

    @classmethod
    def for_android_app(cls) -> 'AndroidAwayClock':
        """to be called on the GUI thread: jnius finds the app's own classes only from there"""
        from jnius import autoclass
        return cls(autoclass('org.electrum.launch.AwayClock'))


class AwayPeers(Logger):
    GRACE_MS = 2000  # well under the ~10 s from a leave to the freeze (plan v1 D3)
    TICK_S = 1

    _instance = None  # type: Optional[AwayPeers]

    def __init__(self, clock, *, get_wallets: Callable[[], Iterable['Abstract_Wallet']],
                 post: Callable[[Callable[[], None]], None], start_ticking: Callable[[], None], in_front: bool,
                 busy: Callable[['Abstract_Wallet'], bool] = channels_busy,
                 hold: Callable[[], Optional[PaymentHold]] = PaymentHold.instance):
        Logger.__init__(self)
        self._clock = clock
        self._get_wallets = get_wallets
        self._post = post  # runs a function on the asyncio thread
        self._start_ticking = start_ticking  # makes tick() run every TICK_S while wants_ticking()
        self._busy = busy
        self._hold = hold
        self._in_front = bool(in_front)
        self._closing = False
        self._waiting = {}  # wallet id -> the reason last logged
        self._clock_failed = False

    @classmethod
    def instance(cls) -> Optional['AwayPeers']:
        return cls._instance

    @classmethod
    def start_for_android_app(cls, loop, *, get_wallets, in_front: bool) -> 'AwayPeers':
        """on the GUI thread (the Java class is looked up here). The caller connects the application state and the
        quit to on_app_state and on_closing."""
        ticking = []

        def start_ticking():
            if ticking and not ticking[0].done():
                return
            ticking[:] = [loop.create_task(peers._tick_loop())]

        peers = cls(AndroidAwayClock.for_android_app(), get_wallets=get_wallets, post=loop.call_soon_threadsafe,
                    start_ticking=start_ticking, in_front=in_front)
        if not in_front:
            loop.call_soon_threadsafe(start_ticking)
        cls._instance = peers
        return peers

    def wants_ticking(self) -> bool:
        return not self._in_front and not self._closing

    async def _tick_loop(self):
        while self.wants_ticking():
            await asyncio.sleep(self.TICK_S)
            try:
                self.tick()
            except Exception as e:
                self.logger.warning(f'away peers: the tick failed: {type(e).__name__}: {e}')

    # --- entries from the GUI thread ---

    def on_app_state(self, active: bool) -> None:
        active = bool(active)
        self._post(lambda: self._on_app_state(active))

    def on_closing(self) -> None:
        """Qt is about to quit: from now on no tick runs, so no wallet is paused any more; one already paused is not
        resumed here (the daemon then stops the wallets: a stopping wallet's reconnect loop ends on stopping_soon)"""
        self._closing = True

    # --- on the asyncio thread ---

    def _on_app_state(self, active: bool) -> None:
        self._in_front = active
        if active:
            self._resume_all('the app is in front')
        elif not self._closing:
            self._start_ticking()

    def _wallets(self) -> list:
        try:
            return list(self._get_wallets())
        except Exception as e:
            self.logger.warning(f'away peers: no wallets: {type(e).__name__}: {e}')
            return []

    def _away_ms(self) -> int:
        try:
            away = int(self._clock.away_ms())
        except Exception as e:
            if not self._clock_failed:
                self._clock_failed = True
                self.logger.warning(f'away peers: the away clock failed: {type(e).__name__}: {e}')
            return -1
        self._clock_failed = False
        return away

    def _resume_all(self, why: str) -> None:
        self._waiting = {}
        for wallet in self._wallets():
            lnworker = getattr(wallet, 'lnworker', None)
            if lnworker is None:
                continue
            try:
                was_paused = lnworker.lnpeermgr.paused
                lnworker.resume_peers()
                if was_paused:
                    self.logger.info(f'away peers: resumed ({why})')
            except Exception as e:
                self.logger.warning(f'away peers: could not resume a wallet: {type(e).__name__}: {e}')

    def _note_waiting(self, key, reason: Optional[str]) -> None:
        if self._waiting.get(key) != reason:
            self._waiting[key] = reason
            if reason is not None:
                self.logger.info(f'away peers: not paused: {reason}')

    def tick(self) -> None:
        if self._closing or self._in_front:  # a tick already under way when the app came back pauses nothing
            return
        away_ms = self._away_ms()
        if away_ms == 0:
            self._resume_all('an activity of the app is started')
            return
        if away_ms < self.GRACE_MS:  # also -1: unknown, nothing is paused
            return
        hold = self._hold()
        if hold is not None and hold.is_active():
            self._note_waiting('hold', 'a payment request is held')
            return
        self._note_waiting('hold', None)
        for wallet in self._wallets():
            lnworker = getattr(wallet, 'lnworker', None)
            if lnworker is None:
                continue
            try:
                self._tick_wallet(wallet, lnworker, away_ms)
            except Exception as e:
                self.logger.warning(f'away peers: a wallet failed: {type(e).__name__}: {e}')

    def _tick_wallet(self, wallet, lnworker, away_ms: int) -> None:
        mgr = lnworker.lnpeermgr
        if mgr.stopping_soon:  # it stops: it needs its peers to fail its pending HTLCs
            return
        if mgr.paused:
            lnworker.pause_peers()  # what appeared, or became idle, since
            return
        reason = lnworker.why_peers_are_needed()
        if reason is None and self._busy(wallet):
            reason = 'a channel is busy'
        self._note_waiting(id(wallet), reason)
        if reason is not None:
            return
        closed = lnworker.pause_peers()
        self.logger.info(f'away peers: paused after {away_ms} ms away, {closed} connection(s) closed')
