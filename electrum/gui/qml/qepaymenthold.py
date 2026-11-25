"""Platurum (BR-134, track invoice-hold; BR-157 + BR-159, track hold-on-create, plan v2 + edits E1-E3 of its check;
BR-150 + BR-166 + BR-168, track hold-outgoing, plan v2 + edits of its check v2; BR-170, track swap-wait, plan v1 + edits
E1-E9 of its check): while a payment to this wallet is awaited, a payment the user sent is in flight, or a Lightning swap
the user started is in progress, the app keeps its peer connection when the user leaves it — a foreground service
of Android (org.electrum.hold.PaymentHoldService) keeps the process from being frozen.

The hold runs while at least one REASON is live and the battery setting of the app is not «Restricted»:
  - a fresh request (BR-157): an unpaid Lightning request of a loaded wallet, for HOLD_AFTER_CREATING_S after it was
    created (or until it expires, if sooner) — noted when it is created (note_created), and when a wallet is loaded
    (note_wallet: a new process resumes the rest of the window);
  - the shown request page (BR-134, through QERequestDetails: holdWhileShown, see wants_hold): while it is shown in front,
    and HOLD_AFTER_LEAVING_S after the app left; the page closed or covered releases it;
  - an outgoing payment in flight (BR-150): noted by the entry that starts the user's Lightning payment, after its
    confirmation (note_payment; the payment's coroutine reports payment_done); live while its coroutine runs or the
    wallet has a payment in flight (payment_in_flight), in front or less than HOLD_AFTER_LEAVING_S away, for at most
    OUTGOING_BOUNDS leaves that reach that bound (an HTLC stuck for days does not hold after every leave);
  - a Lightning swap in progress (BR-170): a normal swap (on-chain to Lightning), noted by its entry after the user's
    confirmation (note_swap; its coroutine reports payment_done); the outgoing reason's life in every rule (bound,
    budget, Close, a closed wallet), except that «in flight» is read by swap_pending: the server's HTLCs awaited, or
    the swap funded and its preimage not yet revealed (LNWallet.pending_client_swaps).
One service, one notification: «Waiting for N payment(s)», «Sending a payment» and/or «Lightning swap in progress»,
joined by « · », Android's countdown to the latest end of the incoming reasons and a «Close» action (none for an
outgoing payment or a swap alone); «Finishing the payment» while the last paid request settles (BR-168).
The hold ends:
  - when no reason is live (the windows ended, the requests paid, expired or deleted, the page closed, the payment
    settled): once no wallet that had a reason is busy (an HTLC in a commitment, a change not yet signed, a payment
    being sent), at most BUSY_WAIT_MAX_S later; a reason live again during that wait keeps the hold;
  - the last request paid: once no wallet of the hold is busy, at the same deadline (BR-166); paid during that wait, at
    least SETTLE_AFTER_LATE_PAID_S after the event;
  - the user's «Close» in the notification: every incoming reason live then is dismissed for the life of the process;
    a payment in flight, or a swap in progress, keeps the hold (it is no reason the user can close); without one, the
    same wait as above (the Java side only flags the Close and keeps a backstop, which a post after the Close disarms);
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


def payment_in_flight(wallet: 'Abstract_Wallet') -> bool:
    """whether the wallet sends a payment now (BR-150): pay_invoice runs (lnworker._paying, BR-141), or an HTLC we added
    is not yet irrevocably removed on a channel that is open or shutting down (the first term of
    LNWallet.why_peers_are_needed); no lnworker: False. Read, never changed."""
    from electrum.lnchannel import ChannelState
    from electrum.lnutil import LOCAL
    lnworker = getattr(wallet, 'lnworker', None)
    if lnworker is None:
        return False
    if getattr(lnworker, '_paying', None):
        return True
    for chan in list(lnworker.channels.values()):
        if chan.get_state() not in (ChannelState.OPEN, ChannelState.SHUTDOWN):
            continue
        if chan.hm.get_all_not_irrevocably_removed_htlcs(htlc_proposer=LOCAL):
            return True
    return False


def swap_pending(wallet: 'Abstract_Wallet') -> bool:
    """whether a normal swap of the wallet is not finished (BR-170): its hold invoice registered and the server's HTLCs
    awaited before the invoice expires, or the swap funded and its preimage not yet revealed
    (LNWallet.pending_client_swaps); no lnworker: False. Read, never changed. Never raises: pending_client_swaps
    gives (0, 0) when its own read fails (E4f), so a failure is «not pending» here (review round 1, A-F2)."""
    lnworker = getattr(wallet, 'lnworker', None)
    if lnworker is None:
        return False
    waiting, funded = lnworker.pending_client_swaps()
    return bool(waiting or funded)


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


def sending_text() -> str:
    """the notification's text for a payment the user sent, in flight (BR-150)"""
    return _('Sending a payment')


def swap_text() -> str:
    """the notification's text for a Lightning swap in progress (BR-170)"""
    return _('Lightning swap in progress')


def finishing_text() -> str:
    """the notification's text while the last paid request settles (BR-168, the coordinator's E2): the hold, not the
    payment — the payment itself is announced by qeapp.TxNotifier"""
    return _('Finishing the payment')


def hold_text(n_incoming: int, sending: bool, swapping: bool = False) -> str:
    """the notification's text for the live reasons: n_incoming payments awaited, a payment of ours in flight, a swap in
    progress (BR-170), in this order"""
    parts = []
    if n_incoming:
        parts.append(waiting_text(n_incoming))
    if sending:
        parts.append(sending_text())
    if swapping:
        parts.append(swap_text())
    return ' · '.join(parts) if parts else sending_text()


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


class Outgoing:
    """an outgoing payment in flight (BR-150), or a swap in progress (BR-170, kind 'swap'): its wallet, whether its
    coroutine ended, how many leaves that reach the bound it may still be held over, and whether the present leave
    reached it already"""
    __slots__ = ('wallet', 'ended', 'budget', 'spent_this_leave', 'kind')

    def __init__(self, wallet, *, ended: bool, budget: int, kind: str = 'payment'):
        self.wallet = wallet
        self.ended = ended
        self.budget = budget
        self.spent_this_leave = False
        self.kind = kind


# (incoming reason -> display end (wall), live outgoing reasons of both kinds, how many of them are swaps)
Live = Tuple[Dict[Tuple[int, str], float], int, int]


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
    SETTLE_AFTER_LATE_PAID_S = 30  # a request paid during the wait settles at least this long (check of v1, finding 12)
    OUTGOING_BOUNDS = 2  # leaves that reach HOLD_AFTER_LEAVING_S an outgoing payment is held over (check of v1, 7)
    TICK_S = 1
    UPDATE_MIN_MOVE_MS = 2000  # the notification is posted again when its end moves at least this much
    PAGE_END_MARGIN_S = 60  # in front, the page's end is set HOLD_AFTER_LEAVING_S ahead again when this close (A-F2)

    _instance = None  # type: Optional[PaymentHold]

    def __init__(self, java, *, post: Callable[[Callable[[], None]], None], start_ticking: Callable[[], None],
                 clock: Callable[[], float] = boot_clock, wall: Callable[[], float] = time.time,
                 busy: Callable[['Abstract_Wallet'], bool] = channels_busy,
                 get_wallets: Optional[Callable[[], Iterable['Abstract_Wallet']]] = None,
                 in_flight: Callable[['Abstract_Wallet'], bool] = payment_in_flight,
                 swap_pending: Callable[['Abstract_Wallet'], bool] = swap_pending):
        Logger.__init__(self)
        self._java = java
        self._post = post  # runs a function on the asyncio thread
        self._start_ticking = start_ticking  # makes tick() run every TICK_S while the phase is not IDLE
        self._clock = clock
        self._wall = wall
        self._busy = busy
        self._in_flight = in_flight
        self._swap_pending = swap_pending
        self._get_wallets = get_wallets  # the loaded wallets; None: not checked
        self._wanted = None  # type: Optional[Wanted]  # the shown page's request (BR-134)
        self._page_end = 0.0  # the page reason's display end (wall), fixed when it became live in front, and near it
        self._page_end_from_leave = False  # whether _page_end was recomputed from the leave
        self._fresh = {}  # type: Dict[Tuple[int, str], Fresh]
        self._outgoing = {}  # type: Dict[object, Outgoing]  # token -> an outgoing payment (BR-150)
        self._shown = None  # type: Optional[Tuple[int, str]]  # (id(wallet), key) of the request page shown (BR-167)
        self._dismissed = set()  # (id(wallet), key) closed by the user, for the life of the process
        self._hold_wallets = {}  # type: Dict[int, Abstract_Wallet]  # every wallet of a reason since the last stop
        self._after_close = False  # a Close was read: the next reason goes through a Java start (check v2, E1)
        self._ending_closed = False  # this ENDING comes from a Close
        self._posted = ('', 0)  # (text, end ms) of the notification as last posted
        self._phase = Phase.IDLE
        self._deadline = 0.0  # the end of the wait of ENDING and SETTLING (clock), one for both (BR-166)
        self._restricted_failed = False
        self._in_flight_failed = False
        self._swap_failed = False  # its own streak (check of v1, E3)
        self._callback_failed = False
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
        """a wallet was loaded; `requests`: its unpaid Lightning requests made less than HOLD_AFTER_CREATING_S ago; a
        payment of the wallet still in flight is a reason too (F3 of track hold-outgoing)"""
        items = [(str(k), int(c or 0), int(e or 0)) for k, c, e in requests]
        in_front = bool(in_front)
        self._post(lambda: self._note(wallet, items, in_front=in_front, why='a wallet with a fresh request is loaded',
                                      outgoing=True))

    def on_app_active(self) -> None:
        self._post(self._on_app_active)

    def note_payment(self, wallet: 'Abstract_Wallet') -> object:
        """a Lightning payment of the wallet was confirmed by the user (in front) and is about to be scheduled; returns
        the token its coroutine gives to payment_done"""
        token = object()
        self._post(lambda: self._note_payment(token, wallet))
        return token

    def note_swap(self, wallet: 'Abstract_Wallet') -> object:
        """a normal swap of the wallet was confirmed by the user (in front) and is about to be scheduled (BR-170);
        returns the token its coroutine gives to payment_done"""
        token = object()
        self._post(lambda: self._note_payment(token, wallet, kind='swap'))
        return token

    def payment_done(self, token: object) -> None:
        """the coroutine of a noted payment or swap ended (success, failure, exception, cancel), or was never scheduled"""
        self._post(lambda: self._payment_done(token))

    def shows(self, wallet, key) -> bool:
        """whether the request page of (wallet, key) is the one shown (BR-167, qeapp.TxNotifier); on the asyncio thread"""
        return self._shown == (id(wallet), key)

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
        for outgoing in self._outgoing.values():  # check of v1, finding 4
            self._remember(outgoing.wallet)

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
        self.logger.info('payment hold: closed by the user')
        if self._phase != Phase.IDLE and self._outgoing_live(self._away_ms()):
            # a payment in flight is no reason the user can close (check of v1, finding 1, rule (a)): the hold goes on;
            # the post tells the Java side so (it disarms its backstop of the Close)
            if self._phase != Phase.HOLDING:
                self.logger.info(f'payment hold: holding again (was {self._phase.name.lower()})')
            self._phase = Phase.HOLDING
            self._after_close = False
            self._ending_closed = False
            self._post_text(self._outgoing_text(self._away_ms()), 0, force=True)
            return
        self._after_close = True
        if self._phase != Phase.IDLE:
            if self._phase == Phase.HOLDING:
                self._deadline = self._clock() + self.BUSY_WAIT_MAX_S
            # in ENDING or SETTLING the wait goes on to its deadline, never restarted (check of v1, finding 2)
            self._phase = Phase.ENDING
            self._ending_closed = True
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

    def _flight(self, wallet) -> Optional[bool]:
        """whether the wallet has a payment in flight; None: the read failed (one warning per streak)"""
        try:
            flight = bool(self._in_flight(wallet))
        except Exception as e:
            if not self._in_flight_failed:
                self._in_flight_failed = True
                self.logger.warning(f'payment hold: could not read a payment in flight: {type(e).__name__}: {e}')
            return None
        self._in_flight_failed = False
        return flight

    def _swap_read(self, wallet) -> Optional[bool]:
        """whether a swap of the wallet is pending; None: the read failed (one warning per streak, its own flag)"""
        try:
            pending = bool(self._swap_pending(wallet))
        except Exception as e:
            if not self._swap_failed:
                self._swap_failed = True
                self.logger.warning(f'payment hold: could not read a swap in progress: {type(e).__name__}: {e}')
            return None
        self._swap_failed = False
        return pending

    def _pending(self, outgoing: Outgoing) -> Optional[bool]:
        """the «in flight» of an outgoing reason: a payment of its wallet, or a swap of its wallet (BR-170)"""
        if outgoing.kind == 'swap':
            return self._swap_read(outgoing.wallet)
        return self._flight(outgoing.wallet)

    def _away_bound_reached(self, away_ms: int) -> bool:
        return away_ms > 0 and away_ms >= self.HOLD_AFTER_LEAVING_S * 1000

    def _revalidate_outgoing(self, away_ms: int) -> None:
        """the outgoing reasons: dropped when the wallet is closed (check of v1, finding 3) or when the coroutine ended
        and nothing is in flight; a leave that reaches the bound spends one of the reason's OUTGOING_BOUNDS (check v2,
        V1: whatever keeps it live); back in front, the next leave may spend another"""
        for token, outgoing in list(self._outgoing.items()):
            if not self._loaded(outgoing.wallet):
                self._outgoing.pop(token, None)
                self.logger.info(f'payment hold: a {outgoing.kind} is no reason any more (its wallet is closed)')
                continue
            if outgoing.ended and self._pending(outgoing) is False:
                self._outgoing.pop(token, None)
                self.logger.info(f'payment hold: a {outgoing.kind} is no reason any more (it is settled)')
                continue
            if away_ms == 0:
                outgoing.spent_this_leave = False
            elif self._away_bound_reached(away_ms) and not outgoing.spent_this_leave and outgoing.budget > 0:
                outgoing.budget -= 1
                outgoing.spent_this_leave = True
                self.logger.info(f'payment hold: a payment in flight reached the bound ({outgoing.budget} left)')

    def _outgoing_reason_live(self, outgoing: Outgoing, away_ms: int) -> bool:
        if outgoing.budget <= 0 or self._away_bound_reached(away_ms):
            return False
        if not outgoing.ended:
            return True
        flight = self._pending(outgoing)
        if flight is None:
            return away_ms > 0  # a failing read holds only within the present leave (check of v1, 13a)
        return flight

    def _outgoing_live(self, away_ms: int) -> int:
        return sum(1 for outgoing in list(self._outgoing.values()) if self._outgoing_reason_live(outgoing, away_ms))

    def _swaps_live(self, away_ms: int) -> int:
        return sum(1 for outgoing in list(self._outgoing.values())
                   if outgoing.kind == 'swap' and self._outgoing_reason_live(outgoing, away_ms))

    def _outgoing_text(self, away_ms: int) -> str:
        """the text of the live outgoing reasons alone (after a Close): «Sending a payment» and/or «Lightning swap in
        progress» (check of v1, E7: live ones only)"""
        n, swaps = self._outgoing_live(away_ms), self._swaps_live(away_ms)
        return hold_text(0, n > swaps, swaps > 0)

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

    def _live(self, now: float, away_ms: int) -> Live:
        """the live reasons: the incoming ones, (id(wallet), key) → the display end (wall); how many outgoing (payments
        and swaps); how many of them are swaps"""
        wall = self._wall()
        live = {k: wall + (fresh.deadline - now) for k, fresh in self._fresh.items() if fresh.deadline > now}
        if self._page_live(away_ms):
            k = (id(self._wanted.wallet), self._wanted.key)
            live[k] = max(live.get(k, 0.0), self._page_end)
        return live, self._outgoing_live(away_ms), self._swaps_live(away_ms)

    def _away_ms(self) -> int:
        try:
            return int(self._java.away_ms())
        except Exception:
            return -1

    @staticmethod
    def _end_ms(incoming: Dict[Tuple[int, str], float]) -> int:
        return int(round(max(incoming.values()) * 1000)) if incoming else 0

    @classmethod
    def _display(cls, live: Live) -> Tuple[str, int]:
        """the notification's text and end (ms; 0: no countdown and no Close) for the live reasons"""
        incoming, outgoing, swaps = live
        return hold_text(len(incoming), outgoing > swaps, swaps > 0), cls._end_ms(incoming)

    def _post_notification(self, live: Live) -> None:
        if not live[0] and not live[1]:
            return
        text, end_ms = self._display(live)
        last_text, last_end = self._posted
        if text == last_text and abs(end_ms - last_end) < self.UPDATE_MIN_MOVE_MS:
            return
        self._post_text(text, end_ms, force=True)

    def _post_text(self, text: str, end_ms: int, *, force: bool = False) -> None:
        if not force and (text, end_ms) == self._posted:
            return
        try:
            self._java.update(text, end_ms)
        except Exception as e:
            self.logger.warning(f'payment hold: could not update the notification: {type(e).__name__}: {e}')
        self._posted = (text, end_ms)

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
        self._revalidate_outgoing(away_ms)
        live = self._live(now, away_ms)
        if not live[0] and not live[1]:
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
            self._post_notification(live)
        if self._phase != Phase.IDLE:
            self._start_ticking()

    def _start(self, why: str, live: Live) -> None:
        text, end_ms = self._display(live)
        result = self._java.start('Platurum', text, _('Payment requests'), end_ms, _('Close'))
        self.logger.info(f'payment hold: start ({why}): {result}')
        self._posted = (text, end_ms)
        self._after_close = False
        self._ending_closed = False
        self._phase = Phase.HOLDING if self._java.is_running() else Phase.IDLE

    def _stop(self, why: str) -> None:
        result = self._java.stop(why)
        self.logger.info(f'payment hold: stop ({why}): {result}')
        self._phase = Phase.IDLE
        self._hold_wallets = {}
        self._ending_closed = False
        self._after_close = False
        self._posted = ('', 0)

    def _hold(self, wanted: Wanted) -> None:
        self._read_close()
        self._shown = (id(wanted.wallet), wanted.key)  # shown, whatever the hold does with it (BR-167)
        if (id(wanted.wallet), wanted.key) in self._dismissed:  # check v2, E3
            self.logger.info('payment hold: the request page asks for a request closed by the user: no hold')
            return
        self._wanted = wanted
        self._page_end_in_front()
        self._remember(wanted.wallet)
        self._evaluate('a request page is shown', in_front=True)

    def _note(self, wallet, items: List[RequestTimes], *, in_front: bool, why: str, outgoing: bool = False) -> None:
        self._read_close()
        if outgoing:
            self._note_loaded_payment(wallet)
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

    def _note_loaded_payment(self, wallet) -> None:
        """F3 (check of v1, finding 6; check v2, V2): a wallet loaded with a payment in flight — read positively — is held
        for it, unless this process holds an outgoing reason of that wallet already (live, kept or spent)"""
        if any(outgoing.wallet is wallet for outgoing in self._outgoing.values()):
            return
        if self._flight(wallet) is not True:
            return
        self._outgoing[object()] = Outgoing(wallet, ended=True, budget=self.OUTGOING_BOUNDS)
        self._remember(wallet)
        self.logger.info('payment hold: a wallet with a payment in flight is loaded')

    def _note_payment(self, token, wallet, *, kind: str = 'payment') -> None:
        self._read_close()  # first (check of v1, finding 9): a Close not yet read never drops the new payment or swap
        self._outgoing[token] = Outgoing(wallet, ended=False, budget=self.OUTGOING_BOUNDS, kind=kind)
        self._remember(wallet)
        self._evaluate('a swap is started' if kind == 'swap' else 'a payment is sent', in_front=True)

    def _payment_done(self, token) -> None:
        outgoing = self._outgoing.get(token)
        if outgoing is not None:
            outgoing.ended = True  # dropped at the next revalidation once nothing is in flight

    def _release(self, key: str) -> None:
        self._read_close()  # first (review round 1, A-F3): a post below never brings the countdown back over a Close
        if self._shown is not None and self._shown[1] == key:
            self._shown = None
        wanted = self._wanted
        if wanted is None or wanted.key != key:
            return  # another page's hold, or a paid request settling
        self._wanted = None
        if self._phase != Phase.IDLE:
            self._revalidate(self._clock())
            away_ms = self._away_ms()
            self._revalidate_outgoing(away_ms)
            live = self._live(self._clock(), away_ms)
            if live[0] or live[1]:
                self._post_notification(live)
                return  # a fresh request, or a payment in flight, still holds (BR-157: request → page → Back → Home)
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
        if self._wanted is None and not self._fresh and not self._outgoing and self._phase == Phase.IDLE:
            return  # silent (edit E4: TestLeaveTheScreen and any process without a hold)
        self._wanted = None
        self._fresh = {}
        self._outgoing = {}
        self._shown = None
        self._stop(reason)

    def _paid(self, wallet, key) -> None:
        """a request of a reason got paid (the event, or read at the tick); its reason is gone already"""
        if self._phase == Phase.IDLE:  # edit E4: paid while the hold had ended
            self.logger.info('payment hold: the request got paid while no hold ran')
            return
        now = self._clock()
        live = self._live(now, self._away_ms())
        if (live[0] or live[1]) and not self._after_close:
            self.logger.info('payment hold: a request got paid, others wait')
            if self._phase != Phase.HOLDING:
                self.logger.info(f'payment hold: holding again (was {self._phase.name.lower()})')
            self._phase = Phase.HOLDING
            self._post_notification(live)
            return
        self.logger.info('payment hold: the request got paid, settling')
        # one deadline for the wait (BR-166): from HOLDING the full wait; during the wait, at least
        # SETTLE_AFTER_LATE_PAID_S for the paid one (check of v1, finding 12); settling again keeps it
        if self._phase == Phase.HOLDING:
            self._deadline = now + self.BUSY_WAIT_MAX_S
        elif self._phase == Phase.ENDING:
            self._deadline = max(self._deadline, now + self.SETTLE_AFTER_LATE_PAID_S)
        self._phase = Phase.SETTLING
        self._ending_closed = False
        self._post_text(finishing_text(), 0)  # BR-168: no «Waiting for …», no countdown, no Close (finding 2)

    def on_request_status(self, wallet, key, status) -> None:
        """the event 'request_status', on the asyncio thread, inline in the HTLC switch before the fulfil: nothing escapes
        into it (check v2, E9)"""
        try:
            self._on_request_status(wallet, key, status)
            self._callback_failed = False
        except Exception as e:
            if not self._callback_failed:
                self._callback_failed = True
                self.logger.warning(f'payment hold: the paid event failed: {type(e).__name__}: {e}')

    def _on_request_status(self, wallet, key, status) -> None:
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
            # _hold_wallets kept (plan v2 §2 (4): cleared only at a stop; review round 1, A-F1): the end of the service
            # is no stop of the hold, a return in front resumes it, and a wallet whose reason ended before may still
            # carry the payment that was in flight then
            self._ending_closed = False
            self._posted = ('', 0)
            return
        away_ms = self._away_ms()
        self._revalidate(now)
        self._revalidate_outgoing(away_ms)
        self._follow_the_leave(away_ms)
        live = self._live(now, away_ms)
        any_live = bool(live[0] or live[1])
        if self._phase == Phase.HOLDING:
            if any_live:
                self._post_notification(live)
            else:
                self._begin_ending(self._why_ending(away_ms), now)
        elif self._phase == Phase.ENDING:
            if any_live and not self._after_close:
                self.logger.info('payment hold: the app is back, holding again' if away_ms == 0 and self._wanted
                                 else 'payment hold: a reason holds again')
                self._phase = Phase.HOLDING
                self._post_notification(live)
            elif not self._waiting():
                self._stop('closed by the user' if self._ending_closed else 'the hold ends')
            elif now >= self._deadline:
                self._stop('closed by the user' if self._ending_closed
                           else 'the hold ends after waiting for a payment in flight')
        elif self._phase == Phase.SETTLING:
            # every wallet of the hold, not only the paid one (BR-166)
            if not self._waiting():
                self._stop('the payment has settled')
            elif now >= self._deadline:
                self._stop('the payment settles too long')

    def _waiting(self) -> bool:
        """whether a wallet of the hold is busy, or sends a payment (check of v1, finding 11: between the attempts of a
        payment no HTLC is in a commitment)"""
        return any(self._busy(w) or self._flight(w) is True for w in list(self._hold_wallets.values()))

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
        self._deadline = now + self.BUSY_WAIT_MAX_S
        text, end_ms = self._posted
        if text and end_ms:
            self._post_text(text, 0)  # the countdown and the Close action go (check, P3)


def end_payment_hold(reason: str) -> None:
    """for the app's close (leave_android_screen): never raises, silent without a hold"""
    try:
        hold = PaymentHold.instance()
        if hold is not None:
            hold.end(reason)
    except Exception:
        pass
