"""Platurum (BR-134, track invoice-hold, plan v3 + edits E1-E5): while an unpaid Lightning request is shown, the app
keeps its peer connection when the user switches to another app — a foreground service of Android
(org.electrum.hold.PaymentHoldService) keeps the process from being frozen.

Who starts the hold: the request page, through QERequestDetails (holdWhileShown, see wants_hold), while it is shown
in front. Who ends it: PaymentHold, one per app, on the asyncio thread:
  - the request got paid: once no channel of the wallet is busy (an HTLC in a commitment, or a change not yet signed),
    at most PAID_SETTLE_MAX_S after the event;
  - the page is closed or covered (release);
  - the app has been away HOLD_AFTER_LEAVING_S, or the request expired while away: once no channel is busy, at most
    BUSY_WAIT_MAX_S later; coming back during that wait keeps the hold;
  - the app closes (end, from leave_android_screen once the daemon has stopped).
The service also ends by itself HARD_CAP_AFTER_LEAVING_S after leaving (Java), whatever happens here.

State is owned by the asyncio thread: hold, release, the app's return and end are posted to it (`post`); the tick
runs on it every TICK_S while a hold exists, as does the event 'request_status' (a plain callback: in the background
Qt's GUI thread is stopped). The wallets' channels are read, never changed: lnworker and lnpeer are not driven.
"""
import time
from enum import Enum
from typing import Callable, NamedTuple, Optional, TYPE_CHECKING

from electrum.i18n import _
from electrum.invoices import PR_PAID, PR_UNPAID
from electrum.logging import Logger
from electrum.util import register_callback

if TYPE_CHECKING:
    from electrum.wallet import Abstract_Wallet


def wants_hold(shown: bool, lightning, status: int) -> bool:
    """whether a request page asks for the hold: it is the shown page, it shows a Lightning invoice (`lightning`, as
    decided when the page's details loaded; an on-chain page holds nothing), and the request is unpaid (not paid, not
    expired, not in progress)"""
    return bool(shown) and bool(lightning) and status == PR_UNPAID


def channels_busy(wallet: 'Abstract_Wallet') -> bool:
    """whether a channel of the wallet that is open, or shutting down, has an HTLC in a commitment or a change not yet
    signed: then a payment is in flight, waits for its other parts, or is settling (plan v3 D3, edit E4)"""
    from electrum.lnchannel import ChannelState
    from electrum.lnutil import LOCAL, REMOTE
    lnworker = getattr(wallet, 'lnworker', None)
    if lnworker is None:
        return False
    for chan in lnworker.channels.values():
        if chan.get_state() not in (ChannelState.OPEN, ChannelState.SHUTDOWN):
            continue
        if chan.has_unsettled_htlcs() or chan.has_pending_changes(LOCAL) or chan.has_pending_changes(REMOTE):
            return True
    return False


class Phase(Enum):
    IDLE = 'idle'
    HOLDING = 'holding'
    ENDING = 'ending'
    SETTLING = 'settling'


class Wanted(NamedTuple):
    wallet: 'Abstract_Wallet'
    key: str
    expiry: int  # seconds since the epoch; 0: none


class AndroidHoldService:
    """the Java side, org.electrum.hold.PaymentHoldService (its static methods), for PaymentHold"""

    def __init__(self, java_class, context):
        self._java = java_class
        self._context = context

    def set_app_running(self, running: bool) -> None:
        self._java.setAppRunning(running)

    def start(self, title: str, text: str, channel_name: str) -> str:
        return str(self._java.start(self._context, title, text, channel_name))

    def stop(self, reason: str) -> str:
        return str(self._java.stop(reason))

    def is_running(self) -> bool:
        return bool(self._java.isRunning())

    def away_ms(self) -> int:
        return int(self._java.awayMillis())

    def set_closing(self, closing: bool) -> None:
        self._java.setClosing(closing)

    @classmethod
    def for_android_app(cls) -> 'AndroidHoldService':
        from jnius import autoclass
        return cls(autoclass('org.electrum.hold.PaymentHoldService'),
                   autoclass('org.kivy.android.PythonActivity').mActivity)


class PaymentHold(Logger):
    HOLD_AFTER_LEAVING_S = 600  # the coordinator's decision from the owner's «5-10 minutes»
    BUSY_WAIT_MAX_S = 150  # MPP_EXPIRY (lnworker: an incomplete multi-part set waits 120 s) + 30
    PAID_SETTLE_MAX_S = 30
    TICK_S = 1

    _instance = None  # type: Optional[PaymentHold]

    def __init__(self, java, *, post: Callable[[Callable[[], None]], None], start_ticking: Callable[[], None],
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time,
                 busy: Callable[['Abstract_Wallet'], bool] = channels_busy):
        Logger.__init__(self)
        self._java = java
        self._post = post  # runs a function on the asyncio thread
        self._start_ticking = start_ticking  # makes tick() run every TICK_S while the phase is not IDLE
        self._clock = clock
        self._wall = wall
        self._busy = busy
        self._wanted = None  # type: Optional[Wanted]
        self._phase = Phase.IDLE
        self._since = 0.0  # when ENDING or SETTLING began (clock)
        self._settling_wallet = None  # type: Optional[Abstract_Wallet]
        self._java.set_app_running(True)

    # --- the app's single instance ---

    @classmethod
    def instance(cls) -> Optional['PaymentHold']:
        return cls._instance

    def is_active(self) -> bool:
        """whether a hold runs (holding, ending or settling); read on the asyncio thread (BR-141, qeawaypeers)"""
        return self._phase != Phase.IDLE

    @classmethod
    def start_for_android_app(cls, loop) -> 'PaymentHold':
        """the hold of the running app: the Java side, the asyncio loop, the event 'request_status'. The caller keeps
        the returned object (the registry of events holds it weakly)."""
        ticking = []

        def start_ticking():
            if ticking and not ticking[0].done():
                return
            ticking[:] = [loop.create_task(hold._tick_loop())]

        hold = cls(AndroidHoldService.for_android_app(), post=loop.call_soon_threadsafe, start_ticking=start_ticking)
        register_callback(hold.on_request_status, ['request_status'])
        cls._instance = hold
        return hold

    async def _tick_loop(self):
        import asyncio
        while self._phase != Phase.IDLE:
            await asyncio.sleep(self.TICK_S)
            try:
                self.tick()
            except Exception as e:
                self.logger.warning(f'payment hold: the tick failed: {type(e).__name__}: {e}')

    # --- entries from the GUI thread (posted to the asyncio thread) ---

    def hold(self, wallet: 'Abstract_Wallet', key: str, expiry: int) -> None:
        self._post(lambda: self._hold(Wanted(wallet, key, int(expiry or 0))))

    def release(self, key: str) -> None:
        self._post(lambda: self._release(key))

    def on_app_active(self) -> None:
        self._post(self._on_app_active)

    def on_closing(self) -> None:
        """Qt is about to quit (QCoreApplication.aboutToQuit, on the GUI thread, before the daemon's stop): the Java
        side then does not end the process when the activity finishes (plan check E7, W2). Never raises."""
        try:
            self._java.set_closing(True)
        except Exception as e:
            self.logger.warning(f'payment hold: could not tell the close: {type(e).__name__}: {e}')

    def end(self, reason: str) -> None:
        """the app closes: never raises, silent without a hold"""
        try:
            self._post(lambda: self._end(reason))
        except Exception:
            pass  # the loop is gone: the process ends, and the service with it

    # --- on the asyncio thread ---

    def _hold(self, wanted: Wanted) -> None:
        self._wanted = wanted
        self._settling_wallet = None  # a settling of another request ends nothing now (F3)
        if self._java.is_running():
            if self._phase != Phase.HOLDING:
                self.logger.info(f'payment hold: holding again (was {self._phase.name.lower()})')
            self._phase = Phase.HOLDING
        else:
            self._start('a request page is shown')
        if self._phase != Phase.IDLE:
            self._start_ticking()

    def _start(self, why: str) -> None:
        result = self._java.start('Platurum', _('Waiting for payment…'), _('Payment requests'))
        self.logger.info(f'payment hold: start ({why}): {result}')
        self._phase = Phase.HOLDING if self._java.is_running() else Phase.IDLE

    def _stop(self, why: str) -> None:
        result = self._java.stop(why)
        self.logger.info(f'payment hold: stop ({why}): {result}')
        self._phase = Phase.IDLE
        self._settling_wallet = None

    def _release(self, key: str) -> None:
        wanted = self._wanted
        if wanted is None or wanted.key != key:
            return  # another page's hold, or a paid request settling
        self._wanted = None
        self._stop('the request page is closed')  # in any phase, idle included (edit E2): the stop is idempotent

    def _on_app_active(self) -> None:
        wanted = self._wanted
        if wanted is None or self._java.is_running():
            return
        if wanted.expiry and self._wall() >= wanted.expiry:  # edit E4
            self._wanted = None
            self.logger.info('payment hold: the request expired while the app was away')
            return
        self._start('the app is back with the request page')
        if self._phase != Phase.IDLE:
            self._start_ticking()

    def _end(self, reason: str) -> None:
        if self._wanted is None and self._phase == Phase.IDLE:
            return  # silent (edit E4: TestLeaveTheScreen and any process without a hold)
        self._wanted = None
        self._stop(reason)

    def on_request_status(self, wallet, key, status) -> None:
        """the event 'request_status', on the asyncio thread"""
        if status != PR_PAID:
            return
        wanted = self._wanted
        if wanted is None or wanted.wallet is not wallet or wanted.key != key:
            return
        self._wanted = None
        if self._phase == Phase.IDLE:  # edit E4: paid while the hold had ended
            self.logger.info('payment hold: the request got paid while no hold ran')
            return
        self.logger.info('payment hold: the request got paid, settling')
        self._phase = Phase.SETTLING
        self._since = self._clock()
        self._settling_wallet = wallet

    def tick(self) -> None:
        if self._phase == Phase.IDLE:
            return
        if not self._java.is_running():
            self.logger.info(f'payment hold: the service is gone (was {self._phase.name.lower()})')
            self._phase = Phase.IDLE
            self._settling_wallet = None
            return
        now = self._clock()
        away_ms = self._java.away_ms()
        away = away_ms > 0
        if self._phase == Phase.HOLDING:
            wanted = self._wanted
            if not away or wanted is None:
                return
            if away_ms >= self.HOLD_AFTER_LEAVING_S * 1000:
                self._begin_ending('away for 10 minutes', now)
            elif wanted.expiry and self._wall() >= wanted.expiry:
                self._begin_ending('the request expired', now)
        elif self._phase == Phase.ENDING:
            if not away:
                self.logger.info('payment hold: the app is back, holding again')
                self._phase = Phase.HOLDING
            elif self._wanted is None or not self._busy(self._wanted.wallet):
                self._stop('the hold ends')
            elif now - self._since >= self.BUSY_WAIT_MAX_S:
                self._stop('the hold ends after waiting for a payment in flight')
        elif self._phase == Phase.SETTLING:
            wallet = self._settling_wallet
            if wallet is None or not self._busy(wallet):
                self._stop('the payment has settled')
            elif now - self._since >= self.PAID_SETTLE_MAX_S:
                self._stop('the payment settles too long')

    def _begin_ending(self, why: str, now: float) -> None:
        self.logger.info(f'payment hold: {why}')
        self._phase = Phase.ENDING
        self._since = now


def end_payment_hold(reason: str) -> None:
    """for the app's close (leave_android_screen): never raises, silent without a hold"""
    try:
        hold = PaymentHold.instance()
        if hold is not None:
            hold.end(reason)
    except Exception:
        pass
