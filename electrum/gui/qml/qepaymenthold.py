"""Platurum (BR-134, track invoice-hold; BR-157 + BR-159, track hold-on-create, plan v2 + edits E1-E3 of its check):
while a payment to this wallet is awaited, the app keeps its peer connection when the user leaves it — a foreground
service of Android (org.electrum.hold.PaymentHoldService) keeps the process from being frozen.

The hold runs while at least one REASON is live and the battery setting of the app is not «Restricted»:
  - a fresh request (BR-157): an unpaid Lightning request of a loaded wallet, for HOLD_AFTER_CREATING_S after it was
    created (or until it expires, if sooner) — noted when it is created (note_created), and when a wallet is loaded
    (note_wallet: a new process resumes the rest of the window);
  - the shown request page (BR-134, through QERequestDetails: holdWhileShown, see wants_hold): while it is shown in front,
    and HOLD_AFTER_LEAVING_S after the app left; the page closed or covered releases it.
One service, one notification: «Waiting for N payment(s)», Android's countdown to the latest end, and a «Close» action.
The hold ends:
  - when no reason is live (the windows ended, the requests paid, expired or deleted, the page closed): once no wallet
    that had a reason is busy (an HTLC in a commitment, or a change not yet signed), at most BUSY_WAIT_MAX_S later;
    a reason live again during that wait (a new request, the page back in front) keeps the hold;
  - the last request paid: once its wallet is free, at most PAID_SETTLE_MAX_S after the event;
  - the user's «Close» in the notification: every reason live then is dismissed for the life of the process, then the
    same wait as above (a payment in flight is never cut; the Java side only flags the Close and keeps a backstop);
  - «Restricted» (ActivityManager.isBackgroundRestricted): at once, read on every tick and before every start — Android
    demotes the service and freezes the process about ten seconds after the switch whatever the hold does, so the hold
    must not keep the peers connected into a frozen process (the pause of qeawaypeers follows at its next tick);
  - the app closes (end, from leave_android_screen once the daemon has stopped).
The service also ends by itself HARD_CAP_AFTER_LEAVING_S after leaving (Java), whatever happens here.

State is owned by the asyncio thread: every entry is posted to it (`post`); the tick runs on it every TICK_S while a hold
exists, as does the event 'request_status' (a plain callback: in the background Qt's GUI thread is stopped). A service is
started only from an entry made while the app is in front (Android 12+ refuses a start from the background); the tick
never starts one. Deadlines are kept on the boot clock (it counts a suspend, as Java's elapsedRealtime does). The wallets'
channels are read, never changed: lnworker and lnpeer are not driven.
"""
import time
from enum import Enum
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple, TYPE_CHECKING

from electrum.i18n import _, ngettext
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


def boot_clock() -> float:
    """seconds of the boot clock (CLOCK_BOOTTIME: it goes on while the device sleeps), else of the monotonic clock"""
    try:
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    except (AttributeError, OSError):
        return time.monotonic()


def waiting_text(n: int) -> str:
    """the notification's text for n (≥ 1) payments awaited"""
    n = max(1, int(n))
    return ngettext('Waiting for {} payment', 'Waiting for {} payments', n).format(n)


class Phase(Enum):
    IDLE = 'idle'
    HOLDING = 'holding'
    ENDING = 'ending'
    SETTLING = 'settling'


class Wanted(NamedTuple):
    wallet: 'Abstract_Wallet'
    key: str
    expiry: int  # seconds since the epoch; 0: none


class Fresh(NamedTuple):
    wallet: 'Abstract_Wallet'
    key: str
    deadline: float  # on the hold's clock: the end of the request's window


RequestTimes = Tuple[str, int, int]  # (key, created, expiry), seconds since the epoch; expiry 0: none


class AndroidHoldService:
    """the Java side, org.electrum.hold.PaymentHoldService (its static methods), for PaymentHold"""

    def __init__(self, java_class, context):
        self._java = java_class
        self._context = context

    def set_app_running(self, running: bool) -> None:
        self._java.setAppRunning(running)

    def start(self, title: str, text: str, channel_name: str, end_ms: int, close_label: str) -> str:
        return str(self._java.start(self._context, title, text, channel_name, int(end_ms), close_label))

    def update(self, text: str, end_ms: int) -> None:
        self._java.update(text, int(end_ms))

    def stop(self, reason: str) -> str:
        return str(self._java.stop(reason))

    def is_running(self) -> bool:
        return bool(self._java.isRunning())

    def away_ms(self) -> int:
        return int(self._java.awayMillis())

    def is_background_restricted(self) -> bool:
        return bool(self._java.isBackgroundRestricted(self._context))

    def take_closed(self) -> bool:
        return bool(self._java.takeClosed())

    def set_closing(self, closing: bool) -> None:
        self._java.setClosing(closing)

    @classmethod
    def for_android_app(cls) -> 'AndroidHoldService':
        from jnius import autoclass
        return cls(autoclass('org.electrum.hold.PaymentHoldService'),
                   autoclass('org.kivy.android.PythonActivity').mActivity)


class PaymentHold(Logger):
    HOLD_AFTER_LEAVING_S = 600  # the coordinator's decision from the owner's «5-10 minutes»
    HOLD_AFTER_CREATING_S = 600  # the owner's «10 minutes» (BR-157); not above HOLD_AFTER_LEAVING_S (the Java cap)
    BUSY_WAIT_MAX_S = 150  # MPP_EXPIRY (lnworker: an incomplete multi-part set waits 120 s) + 30
    PAID_SETTLE_MAX_S = 30
    TICK_S = 1
    UPDATE_MIN_MOVE_MS = 2000  # the notification is posted again when its end moves at least this much
    PAGE_END_MARGIN_S = 60  # in front, the page's end is set HOLD_AFTER_LEAVING_S ahead again when this close (A-F2)

    _instance = None  # type: Optional[PaymentHold]

    def __init__(self, java, *, post: Callable[[Callable[[], None]], None], start_ticking: Callable[[], None],
                 clock: Callable[[], float] = boot_clock, wall: Callable[[], float] = time.time,
                 busy: Callable[['Abstract_Wallet'], bool] = channels_busy,
                 get_wallets: Optional[Callable[[], Iterable['Abstract_Wallet']]] = None):
        Logger.__init__(self)
        self._java = java
        self._post = post  # runs a function on the asyncio thread
        self._start_ticking = start_ticking  # makes tick() run every TICK_S while the phase is not IDLE
        self._clock = clock
        self._wall = wall
        self._busy = busy
        self._get_wallets = get_wallets  # the loaded wallets; None: not checked
        self._wanted = None  # type: Optional[Wanted]  # the shown page's request (BR-134)
        self._page_end = 0.0  # the page reason's display end (wall), fixed when it became live in front, and near it
        self._page_end_from_leave = False  # whether _page_end was recomputed from the leave
        self._fresh = {}  # type: Dict[Tuple[int, str], Fresh]
        self._dismissed = set()  # (id(wallet), key) closed by the user, for the life of the process
        self._hold_wallets = {}  # type: Dict[int, Abstract_Wallet]  # every wallet of a reason since the last stop
        self._after_close = False  # a Close was read: the next reason goes through a Java start (check v2, E1)
        self._ending_closed = False  # this ENDING comes from a Close
        self._posted = (0, 0)  # (N, end ms) of the notification as last posted
        self._phase = Phase.IDLE
        self._since = 0.0  # when ENDING or SETTLING began (clock)
        self._settling_wallet = None  # type: Optional[Abstract_Wallet]
        self._restricted_failed = False
        self._java.set_app_running(True)

    # --- the app's single instance ---

    @classmethod
    def instance(cls) -> Optional['PaymentHold']:
        return cls._instance

    def is_active(self) -> bool:
        """whether a hold runs (holding, ending or settling); read on the asyncio thread (BR-141, qeawaypeers)"""
        return self._phase != Phase.IDLE

    @classmethod
    def start_for_android_app(cls, loop, *, get_wallets=None) -> 'PaymentHold':
        """the hold of the running app: the Java side, the asyncio loop, the event 'request_status'. The caller keeps
        the returned object (the registry of events holds it weakly)."""
        ticking = []

        def start_ticking():
            if ticking and not ticking[0].done():
                return
            ticking[:] = [loop.create_task(hold._tick_loop())]

        hold = cls(AndroidHoldService.for_android_app(), post=loop.call_soon_threadsafe, start_ticking=start_ticking,
                   get_wallets=get_wallets)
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

    def note_created(self, wallet: 'Abstract_Wallet', key: str, created: int, expiry: int) -> None:
        """a Lightning request was created (in front)"""
        item = (str(key), int(created or 0), int(expiry or 0))
        self._post(lambda: self._note(wallet, [item], in_front=True, why='a request was created'))

    def note_wallet(self, wallet: 'Abstract_Wallet', requests: Sequence[RequestTimes], in_front: bool) -> None:
        """a wallet was loaded; `requests`: its unpaid Lightning requests made less than HOLD_AFTER_CREATING_S ago"""
        items = [(str(k), int(c or 0), int(e or 0)) for k, c, e in requests]
        in_front = bool(in_front)
        self._post(lambda: self._note(wallet, items, in_front=in_front, why='a wallet with a fresh request is loaded'))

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

    # --- on the asyncio thread: the reasons ---

    def _remember(self, wallet) -> None:
        self._hold_wallets[id(wallet)] = wallet

    def _remember_the_reasons(self) -> None:
        """the wallet of every reason kept (review round 1, A-F1): a hold started again after a stop or the end of the
        service that kept its reasons (Restricted; the hold's end with the page kept; the service gone) waits at its end
        for their wallets too"""
        for fresh in self._fresh.values():
            self._remember(fresh.wallet)
        if self._wanted is not None:
            self._remember(self._wanted.wallet)

    def _read_close(self) -> None:
        """step 1 of every tick and of every entry that can start or post the notification: the user's «Close», read
        once"""
        try:
            closed = self._java.take_closed()
        except Exception as e:
            self.logger.warning(f'payment hold: could not read the close: {type(e).__name__}: {e}')
            return
        if not closed:
            return
        for k in self._fresh:
            self._dismissed.add(k)
        if self._wanted is not None:
            self._dismissed.add((id(self._wanted.wallet), self._wanted.key))
        self._fresh = {}
        self._wanted = None
        self._after_close = True
        self.logger.info('payment hold: closed by the user')
        if self._phase != Phase.IDLE:
            self._phase = Phase.ENDING
            self._since = self._clock()
            self._ending_closed = True
            self._settling_wallet = None
            self._posted = (self._posted[0], 0)  # the Java side posted it without the countdown

    def _restricted(self) -> bool:
        """step 2: whether the battery setting of the app is «Restricted»; a failing read is «not restricted»"""
        try:
            restricted = self._java.is_background_restricted()
        except Exception as e:
            if not self._restricted_failed:
                self._restricted_failed = True
                self.logger.warning(f'payment hold: could not read the battery setting: {type(e).__name__}: {e}')
            return False
        self._restricted_failed = False
        return bool(restricted)

    def _loaded(self, wallet) -> bool:
        if self._get_wallets is None:
            return True
        try:
            return any(w is wallet for w in self._get_wallets())
        except Exception:
            return True  # not known: kept (its window still ends it)

    def _revalidate(self, now: float) -> None:
        """step 3: every fresh reason still a reason — loaded, existing, Lightning, unpaid, inside its window"""
        for k, fresh in list(self._fresh.items()):
            why = None
            if now >= fresh.deadline:
                why = 'its window ended'
            elif not self._loaded(fresh.wallet):
                why = 'its wallet is closed'
            else:
                try:
                    req = fresh.wallet.get_request(fresh.key)
                    if req is None:
                        why = 'deleted'
                    elif not req.is_lightning():
                        why = 'not Lightning'
                    else:
                        status = fresh.wallet.get_invoice_status(req)
                        if status == PR_PAID:
                            self._fresh.pop(k, None)
                            self._paid(fresh.wallet, fresh.key)
                            continue
                        if status != PR_UNPAID:
                            why = 'no longer unpaid'
                except Exception as e:
                    self.logger.warning(f'payment hold: could not read a request: {type(e).__name__}: {e}')
            if why is not None:
                self._fresh.pop(k, None)
                self.logger.info(f'payment hold: a request is no reason any more ({why})')

    def _page_live(self, away_ms: int) -> bool:
        wanted = self._wanted
        if wanted is None:
            return False
        if away_ms <= 0:
            return True  # in front (or not known yet): the page holds, its expiry is left to the page
        if away_ms >= self.HOLD_AFTER_LEAVING_S * 1000:
            return False
        return not (wanted.expiry and self._wall() >= wanted.expiry)

    def _follow_the_leave(self, away_ms: int) -> None:
        """the page reason's display end: fixed when it became live in front, fixed again in front when it comes within
        PAGE_END_MARGIN_S of the wall clock (review round 1, A-F2: Android's countdown never goes below zero, one post
        each time), recomputed once from the leave"""
        if self._wanted is None:
            return
        if away_ms > 0 and not self._page_end_from_leave:
            self._page_end = self._wall() - away_ms / 1000 + self.HOLD_AFTER_LEAVING_S
            self._page_end_from_leave = True
        elif away_ms == 0 and (self._page_end_from_leave or self._page_end - self._wall() < self.PAGE_END_MARGIN_S):
            self._page_end_in_front()

    def _page_end_in_front(self) -> None:
        self._page_end = self._wall() + self.HOLD_AFTER_LEAVING_S
        self._page_end_from_leave = False

    def _live(self, now: float, away_ms: int) -> Dict[Tuple[int, str], float]:
        """the live reasons: (id(wallet), key) → the display end (wall)"""
        wall = self._wall()
        live = {k: wall + (fresh.deadline - now) for k, fresh in self._fresh.items() if fresh.deadline > now}
        if self._page_live(away_ms):
            k = (id(self._wanted.wallet), self._wanted.key)
            live[k] = max(live.get(k, 0.0), self._page_end)
        return live

    def _away_ms(self) -> int:
        try:
            return int(self._java.away_ms())
        except Exception:
            return -1

    @staticmethod
    def _end_ms(live: Dict[Tuple[int, str], float]) -> int:
        return int(round(max(live.values()) * 1000)) if live else 0

    def _post_notification(self, live) -> None:
        n, end_ms = len(live), self._end_ms(live)
        if n == 0:
            return
        last_n, last_end = self._posted
        if n == last_n and abs(end_ms - last_end) < self.UPDATE_MIN_MOVE_MS:
            return
        try:
            self._java.update(waiting_text(n), end_ms)
        except Exception as e:
            self.logger.warning(f'payment hold: could not update the notification: {type(e).__name__}: {e}')
        self._posted = (n, end_ms)

    # --- on the asyncio thread: the phases ---

    def _evaluate(self, why: str, *, in_front: bool) -> None:
        """an entry: steps 2-3 of the tick (check v2, E2), then start (in front), hold again, or nothing"""
        if self._restricted():
            if self._phase != Phase.IDLE:
                self._stop('the battery is restricted')
            else:
                self.logger.info(f'payment hold: no hold, the battery is restricted ({why})')
            return
        now = self._clock()
        self._revalidate(now)
        away_ms = self._away_ms()
        live = self._live(now, away_ms)
        if not live:
            return
        self._remember_the_reasons()  # before the start, or the hold again
        running = self._java.is_running()
        if self._after_close or not running:
            if in_front:
                self._start(why, live)
        else:
            if self._phase != Phase.HOLDING:
                self.logger.info(f'payment hold: holding again (was {self._phase.name.lower()})')
            self._phase = Phase.HOLDING
            self._ending_closed = False
            self._settling_wallet = None
            self._post_notification(live)
        if self._phase != Phase.IDLE:
            self._start_ticking()

    def _start(self, why: str, live) -> None:
        n, end_ms = len(live), self._end_ms(live)
        result = self._java.start('Platurum', waiting_text(n), _('Payment requests'), end_ms, _('Close'))
        self.logger.info(f'payment hold: start ({why}): {result}')
        self._posted = (n, end_ms)
        self._after_close = False
        self._ending_closed = False
        self._settling_wallet = None
        self._phase = Phase.HOLDING if self._java.is_running() else Phase.IDLE

    def _stop(self, why: str) -> None:
        result = self._java.stop(why)
        self.logger.info(f'payment hold: stop ({why}): {result}')
        self._phase = Phase.IDLE
        self._settling_wallet = None
        self._hold_wallets = {}
        self._ending_closed = False
        self._after_close = False
        self._posted = (0, 0)

    def _hold(self, wanted: Wanted) -> None:
        self._read_close()
        if (id(wanted.wallet), wanted.key) in self._dismissed:  # check v2, E3
            self.logger.info('payment hold: the request page asks for a request closed by the user: no hold')
            return
        self._wanted = wanted
        self._page_end_in_front()
        self._remember(wanted.wallet)
        self._settling_wallet = None  # a settling of another request ends nothing now (F3)
        self._evaluate('a request page is shown', in_front=True)

    def _note(self, wallet, items: List[RequestTimes], *, in_front: bool, why: str) -> None:
        self._read_close()
        now, wall = self._clock(), self._wall()
        for key, created, expiry in items:
            k = (id(wallet), key)
            if k in self._dismissed or k in self._fresh:
                continue  # closed by the user; or known: its deadline stays
            end = created + self.HOLD_AFTER_CREATING_S
            if expiry:
                end = min(end, expiry)
            rest = min(float(self.HOLD_AFTER_CREATING_S), end - wall)
            if rest <= 0:
                continue
            self._fresh[k] = Fresh(wallet, key, now + rest)
            self._remember(wallet)
        self._evaluate(why, in_front=in_front)

    def _release(self, key: str) -> None:
        self._read_close()  # first (review round 1, A-F3): a post below never brings the countdown back over a Close
        wanted = self._wanted
        if wanted is None or wanted.key != key:
            return  # another page's hold, or a paid request settling
        self._wanted = None
        if self._phase != Phase.IDLE:
            self._revalidate(self._clock())
            live = self._live(self._clock(), self._away_ms())
            if live:
                self._post_notification(live)
                return  # a fresh request still holds (BR-157: request → page → Back → History → Home)
        self._stop('the request page is closed')  # in any phase, idle included (edit E2): the stop is idempotent

    def _on_app_active(self) -> None:
        self._read_close()
        wanted = self._wanted
        if wanted is not None:
            if not self._java.is_running() and wanted.expiry and self._wall() >= wanted.expiry:  # edit E4
                self._wanted = None
                self.logger.info('payment hold: the request expired while the app was away')
            else:
                self._page_end_in_front()  # a return: the page holds from now
        why = 'the app is back with the request page' if self._wanted is not None else 'the app is back'
        self._evaluate(why, in_front=True)

    def _end(self, reason: str) -> None:
        if self._wanted is None and not self._fresh and self._phase == Phase.IDLE:
            return  # silent (edit E4: TestLeaveTheScreen and any process without a hold)
        self._wanted = None
        self._fresh = {}
        self._stop(reason)

    def _paid(self, wallet, key) -> None:
        """a request of a reason got paid (the event, or read at the tick); its reason is gone already"""
        if self._phase == Phase.IDLE:  # edit E4: paid while the hold had ended
            self.logger.info('payment hold: the request got paid while no hold ran')
            return
        now = self._clock()
        live = self._live(now, self._away_ms())
        if live and self._phase == Phase.HOLDING:
            self.logger.info('payment hold: a request got paid, others wait')
            self._post_notification(live)
            return
        self.logger.info('payment hold: the request got paid, settling')
        self._phase = Phase.SETTLING
        self._since = now
        self._settling_wallet = wallet
        self._ending_closed = False

    def on_request_status(self, wallet, key, status) -> None:
        """the event 'request_status', on the asyncio thread"""
        if status != PR_PAID:
            return
        self._read_close()  # first (review round 1, A-F3): _paid's post never brings the countdown back over a Close
        k = (id(wallet), key)
        ours = False
        if k in self._fresh:
            del self._fresh[k]
            ours = True
        wanted = self._wanted
        if wanted is not None and wanted.wallet is wallet and wanted.key == key:
            self._wanted = None
            ours = True
        if ours:
            self._paid(wallet, key)

    def tick(self) -> None:
        if self._phase == Phase.IDLE:
            return
        now = self._clock()
        self._read_close()
        if self._restricted():
            self._stop('the battery is restricted')
            return
        if not self._java.is_running():
            self.logger.info(f'payment hold: the service is gone (was {self._phase.name.lower()})')
            self._phase = Phase.IDLE
            self._settling_wallet = None
            # _hold_wallets kept (plan v2 §2 (4): cleared only at a stop; review round 1, A-F1): the end of the service
            # is no stop of the hold, a return in front resumes it, and a wallet whose reason ended before may still
            # carry the payment that was in flight then
            self._ending_closed = False
            self._posted = (0, 0)
            return
        away_ms = self._away_ms()
        self._revalidate(now)
        self._follow_the_leave(away_ms)
        live = self._live(now, away_ms)
        if self._phase == Phase.HOLDING:
            if live:
                self._post_notification(live)
            else:
                self._begin_ending(self._why_ending(away_ms), now)
        elif self._phase == Phase.ENDING:
            if live and not self._after_close:
                self.logger.info('payment hold: the app is back, holding again' if away_ms == 0 and self._wanted
                                 else 'payment hold: a request holds again')
                self._phase = Phase.HOLDING
                self._post_notification(live)
            elif not any(self._busy(w) for w in list(self._hold_wallets.values())):
                self._stop('closed by the user' if self._ending_closed else 'the hold ends')
            elif now - self._since >= self.BUSY_WAIT_MAX_S:
                self._stop('closed by the user' if self._ending_closed
                           else 'the hold ends after waiting for a payment in flight')
        elif self._phase == Phase.SETTLING:
            wallet = self._settling_wallet
            if wallet is None or not self._busy(wallet):
                self._stop('the payment has settled')
            elif now - self._since >= self.PAID_SETTLE_MAX_S:
                self._stop('the payment settles too long')

    def _why_ending(self, away_ms: int) -> str:
        wanted = self._wanted
        if wanted is not None and away_ms >= self.HOLD_AFTER_LEAVING_S * 1000:
            return 'away for 10 minutes'
        if wanted is not None and wanted.expiry and self._wall() >= wanted.expiry:
            return 'the request expired'
        return 'no request waits any more'

    def _begin_ending(self, why: str, now: float) -> None:
        self.logger.info(f'payment hold: {why}')
        self._phase = Phase.ENDING
        self._since = now
        n, end_ms = self._posted
        if n and end_ms:
            try:
                self._java.update(waiting_text(n), 0)  # the countdown and the Close action go (check, P3)
            except Exception as e:
                self.logger.warning(f'payment hold: could not update the notification: {type(e).__name__}: {e}')
            self._posted = (n, 0)


def end_payment_hold(reason: str) -> None:
    """for the app's close (leave_android_screen): never raises, silent without a hold"""
    try:
        hold = PaymentHold.instance()
        if hold is not None:
            hold.end(reason)
    except Exception:
        pass
