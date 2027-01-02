import asyncio
import base64
import itertools
import threading
from decimal import Decimal
from typing import TYPE_CHECKING, Callable, Optional, Any, Tuple, NamedTuple
from functools import partial

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, QTimer, QThread, QCoreApplication, Qt

from electrum.i18n import _
from electrum.invoices import InvoiceError, PR_PAID, PR_BROADCASTING, PR_BROADCAST
from electrum.logging import get_logger
from electrum.lnurl import success_action_view
from electrum.network import TxBroadcastError, BestEffortRequestFailed
from electrum.transaction import PartialTransaction, Transaction
from electrum.util import (
    InvalidPassword, event_listener, AddTransactionException, get_asyncio_loop, NotEnoughFunds, NoDynamicFeeEstimates,
    UserFacingException,
)
from electrum.lnutil import MIN_JIT_CHANNEL_REQUEST_SAT, PaymentFeeBudget
from electrum.lnutil import channel_backup_body, is_keyed_channel_backup_body, CHANNEL_BACKUP_KEYED_MIN_LEN
from electrum.lnchannel import ChannelState
from electrum import offer_pay
from electrum.plugin import run_hook
from electrum.wallet import Multisig_Wallet
from electrum.crypto import pw_decode_with_version_and_mac
from electrum.fee_policy import FeePolicy, FixedFeePolicy

from electrum.gui.common_qt.util import QtEventListener, qt_event_listener

from .auth import AuthMixin, auth_protect
from .qeaddresslistmodel import QEAddressCoinListModel
from .qechannellistmodel import QEChannelListModel
from .qechannelbackup import QEChannelBackup
from .qeinvoicelistmodel import QEInvoiceListModel, QERequestListModel
from .qetransactionlistmodel import QETransactionListModel
from .qetypes import QEAmount
from .qenetwork import explain_payment_failure
from .qepaymenthold import PaymentHold
from . import qelnurlpay
from .qeconfig import QEConfig

if TYPE_CHECKING:
    from electrum.wallet import Abstract_Wallet
    from electrum.lnworker import LightningBreakdown, CanSendBreakdown
    from electrum.invoices import Invoice


def recipient_sat(tx: PartialTransaction, scriptpubkey: bytes) -> int:
    """Platurum (BR-129, track send-max): what the recipient of a Max on-chain payment gets — the outputs paying its
    script, without the LN_UTXO_RESERVE change the wallet keeps for its anchor channels (is_utxo_reserve) and without
    any other output (the 2FA billing output); tx.output_value() counts them all"""
    return sum(o.value for o in tx.outputs() if o.scriptpubkey == scriptpubkey and not o.is_utxo_reserve)


def held_text(wallet) -> str:
    """Platurum (BR-882, track one-coin plan v2 D6): why a payment has to wait, in the words and with the figure that explain
    the «On-chain» balance. No figure when it is 0: the payment on its way replaces one that took the coins and left no
    change, so the history has them as spent. (The context as lconvert writes that of ExplainMoneySheet.qml: one entry of the
    catalog for both)"""
    text, held = _('Held for a pending transaction', context='ExplainMoney|'), wallet.get_held_balance_sat()
    return text + ': ' + wallet.config.format_amount_and_units(held) if held else text


def note_request_for_payment_hold(wallet, key: str, logger) -> None:
    """Platurum (BR-157): a request just created in front, if Lightning, becomes a reason of the payment hold
    (qepaymenthold.py). Never raises."""
    try:
        hold = PaymentHold.instance()
        req = wallet.get_request(key)
        if hold is not None and req is not None and req.is_lightning():
            hold.note_created(wallet, key, req.get_time(), req.get_expiration_date())
    except Exception as e:
        logger.warning(f'payment hold: {type(e).__name__}: {e}')


# --- Platurum (BR-372): the one rule "has funds to open a channel" ----------------------------------------------------
# Read by the open-channel window (QEChannelOpener: Max, the opening, canFund / fundingNote) and by the note under the
# "Open Channel" buttons of the Channels tab and the Balance page (QEWallet.channelFundingNote), so those screens never
# say otherwise than the window. Here and not in qechannelopener.py, which imports this module.

def funding_coins(wallet) -> list:
    """Platurum (BR-372): the coins a channel is funded from — Max, the opening and the "has funds" rule of the
    button read this one list: the spendable coins by the setting "Spend unconfirmed" (WALLET_SPEND_CONFIRMED_ONLY off:
    unconfirmed coins too, as in Electrum; on: confirmed only), not those of a local (unbroadcast) transaction."""
    return wallet.get_spendable_coins(None, nonlocal_only=True)


def can_fund_channel(wallet) -> bool:
    """Platurum (BR-372, the owner's rule 02.12.2026): "Open Channel..." may be pressed while those coins hold more
    than the reserve the wallet keeps for anchor channels (LN_UTXO_RESERVE): exactly when Max can make a channel of
    them; whether the amount is enough is the opener's validate()."""
    return sum(c.value_sats() for c in funding_coins(wallet)) > wallet.config.LN_UTXO_RESERVE


def funding_note(wallet) -> str:
    """Platurum (BR-372): why "Open Channel..." waits, '' when can_fund_channel(). With "Spend unconfirmed" off
    and unconfirmed coins that would be enough: the note that they can be used once confirmed (BR-30's text); else
    BR-30's "receive some first" (no coins, or not more than the reserve even with the unconfirmed ones)."""
    if can_fund_channel(wallet):
        return ''
    with_unconfirmed = wallet.get_spendable_coins(None, nonlocal_only=True, confirmed_only=False)
    # (BR-882: the change of a payment the wallet has not heard of yet comes unconfirmed too)
    if sum(c.value_sats() for c in with_unconfirmed) + wallet.get_change_on_its_way_sat() > wallet.config.LN_UTXO_RESERVE:
        return QEWallet.funding_note_for(0, 1)
    return QEWallet.funding_note_for(0, 0)


# --- Platurum (BR-156): the explanation windows of "Lightning" and "Can send" -----------------------------------------
# One snapshot of the core's breakdowns (LNWallet.lightning_breakdown / can_send_breakdown, next to the unchanged
# get_balance / num_sats_can_send) feeds BOTH the figures on the pages (the QEWallet properties) and the "Right now"
# block of the window (explainMoney), so the window's total and the figure under it are one number. The functions
# below turn a breakdown into whole sat by the rounding rules of design-v2 5.4 (O2-O4) — the only implementation of
# those rules; the window only draws what they return. Texts are not here: the window chooses them by the codes.

class MoneySnapshot(NamedTuple):
    lightning: 'LightningBreakdown'
    can_send: 'CanSendBreakdown'
    can_receive: 'CanReceiveBreakdown'   # BR-163 (was num_sats_can_receive(): its total is that figure)
    cards: dict                          # BR-163: {channel_id: ExplainCards} (LNWallet.explain_cards)
    one_channel_msat: int = 0            # BR-286: one_channel_msat(can_send, …) — what ONE channel can send


# the made-up example of the "Can send" window (design-v2 6, mockups-v2 model.py): node A held by its limit, node B by
# its balance; the routing allowance and the total come from the core's own estimate with the user's fee setting
EXPLAIN_EXAMPLE = dict(aL=512_300, a=300_000, bL=203_400, bR=2_000, bF=1_520, b=199_880, ln=512_300 + 203_400)


def one_channel_msat(bd: 'CanSendBreakdown', fee_reserve: Callable[[Decimal], int]) -> int:
    """Platurum (BR-286, plan invoice-can-send v2 D1): what ONE channel can send, in msat — the "Can send" figure of an
    invoice that cannot be split (no MPP bit: the core sends it in one part over one channel). The same arithmetic as
    the wallet's figure (total_of of LNWallet.can_send_breakdown) applied to the largest sending channel alone: what it
    gives, minus the routing fee allowance (`fee_reserve`: LNWallet.estimate_fee_reserve_for_total_amount, whole sat,
    rounded up) of that amount, at least 0 — and never above the wallet's own figure (`bd.total`): the allowance is
    rounded up to a whole sat, so one channel net of its allowance can come out a sat above all channels net of theirs."""
    gives = [r.gives_msat for r in bd.rows if r.sending and r.gives_msat is not None]
    if not gives:
        return 0
    largest = max(gives)
    one = max(largest - 1000 * int(fee_reserve(Decimal(largest) / 1000)), 0)
    return min(one, int(bd.total * 1000))


def _sat_floor(msat: int) -> int:
    return msat // 1000


def _sat_ceil(msat: int) -> int:
    return -((-msat) // 1000)


def explain_apportion(msats: list, target: int) -> list:
    """O2: whole sat that add up to `target` exactly: every value down to the sat, then the sat still missing go one
    each to the values with the largest remainders (ties: the earlier value). Each result is less than 1 sat from its
    exact value as long as `target` - sum(floors) does not exceed the number of values with a remainder (true for
    target = floor(sum / 1000) and for the two pools of the Lightning window)."""
    floors = [_sat_floor(m) for m in msats]
    left = target - sum(floors)
    order = sorted(range(len(msats)), key=lambda i: -(msats[i] % 1000))
    for i in order[:max(left, 0)]:
        floors[i] += 1
    return floors


def _explain_order(items: list, order: list) -> list:
    """design-v2 4.5: the rows keep the places they had when the window opened (`order`: their ids then); a new row is
    appended in the default order, a vanished one is dropped. `items` are (id, row) in the default order."""
    if not order:
        return [row for _id, row in items]
    place = {cid: i for i, cid in enumerate(order)}
    known = sorted((it for it in items if it[0] in place), key=lambda it: place[it[0]])
    new = [it for it in items if it[0] not in place]
    return [row for _id, row in known + new]


def _send_terms(r, row_sat: int, raised: bool) -> dict:
    """O4: the sub-line of a counted row. Its printed terms are whole sat and add up to the row exactly: the last
    term (the channel fees F) is the difference. A row raised by the deficit of O3 shows all its terms rounded up
    (plan v2, finding 9), which keeps P >= 0 and F >= 0."""
    up = _sat_ceil if raised else _sat_floor
    L = up(r.committed_msat)
    terms = dict(L=L, P=0, R=0, F=0, N=0)
    if r.hold == 'peer':
        terms['N'] = row_sat
    elif r.hold == 'below':
        # "you have L − in flight P, no more than the reserve R": the reserve holds the side WITHOUT its outgoing
        # HTLCs (free <= reserve), so L − P <= R; L alone would read as more than the reserve while a payment is in
        # flight (review A, F2). P >= 0 since committed >= free.
        terms.update(P=L - up(r.free_msat), R=r.reserve_sat)
    elif r.hold == 'bal':
        P = L - up(r.free_msat)
        F = L - P - r.reserve_sat - row_sat
        if P >= 0 and F >= 0:
            terms.update(P=P, R=r.reserve_sat, F=F)
        else:   # never expected (see the proof in plan v2 D6): say only "you have L", claim no sum
            terms['hold'] = 'have'
    return terms


def _can_send_shown(bd):
    """The counted rows of a can_send_breakdown() by what they give (largest first) and their whole sat as the "Can send"
    window shows them: each down to the sat, then (O3) the sat still missing to the total go one each to the largest
    remainders, so the routing allowance (their sum minus the total) is never below 0. Returns (counted, shown, raised):
    raised[i] — row i got such a sat. Shared by the window and the invoice's sheet (BR-164, plan explain-next D3'(a)):
    one rounding of the rows for both."""
    total = int(bd.total)
    counted = sorted((r for r in bd.rows if r.counted), key=lambda r: -r.gives_msat)
    shown = [_sat_floor(r.gives_msat) for r in counted]
    raised = [False] * len(counted)
    fee = sum(shown) - total if counted else 0
    if fee < 0:   # O3: the allowance is never below 0; the missing sat go to the largest remainders
        for i in sorted(range(len(counted)), key=lambda i: -(counted[i].gives_msat % 1000))[:-fee]:
            shown[i] += 1
            raised[i] = True
    return counted, shown, raised


def explain_can_send(bd, *, lightning_sat: int, names: dict, order: list, channel_db: bool,
                     fee_millionths: int, fee_cutoff_msat: int, example_fee_sat: int) -> dict:
    """The map of the "Can send" window from one can_send_breakdown() (no deltas). `names`: channel id -> name."""
    total = int(bd.total)
    counted, shown, raised = _can_send_shown(bd)
    out = sorted((r for r in bd.rows if not r.counted), key=lambda r: -r.local_msat)
    fee = max(0, sum(shown) - total) if counted else 0   # (O3: 0 after a raise, as before the shared helper)
    items = []
    for r, row_sat, up in zip(counted, shown, raised):
        d = dict(id=r.channel_id.hex(), name=names.get(r.channel_id, ''), amount=row_sat, right='',
                 reason=r.reason, hold=r.hold, closingNote=r.closing_note, frozenMark='')
        d.update(_send_terms(r, row_sat, up))
        items.append((d['id'], d))
    for r in out:
        if r.reason == 'tramp_other':
            right, amount = 'not_added', _sat_floor(r.gives_msat)
        elif r.reason in ('closing_out', 'closed'):
            right, amount = 'not_in', None
        else:
            right, amount = 'not_counted', None
        d = dict(id=r.channel_id.hex(), name=names.get(r.channel_id, ''), amount=amount, right=right,
                 reason=r.reason, hold='', closingNote=False, frozenMark='',
                 L=_sat_floor(r.local_msat), P=0, R=0, F=0,
                 N=None if r.gives_msat is None else _sat_floor(r.gives_msat))
        items.append((d['id'], d))
    rows = _explain_order(items, order)
    m = dict(kind='canSend', total=total, lightning=lightning_sat, fee=fee, rows=rows, backups=bd.backups,
             less=lightning_sat - total, channels=len(bd.rows), counted=len(counted),   # less: BR-300, sat
             anyOpen=any(r.state == ChannelState.OPEN for r in bd.rows),
             next=explain_next_step(bd, total=total, lightning_sat=lightning_sat, rows=counted, shown=shown,
                                    names=names, channel_db=channel_db))
    m.update(explain_send_general(trampoline=bd.uses_trampoline, fee_millionths=fee_millionths,
                                  fee_cutoff_msat=fee_cutoff_msat, example_fee_sat=example_fee_sat))
    return m


def explain_send_general(*, trampoline: bool, fee_millionths: int, fee_cutoff_msat: int, example_fee_sat: int) -> dict:
    """The parts of the "Can send" window that are not the wallet's figures: whether the core routes by trampoline
    (the mirror of the core; the window no longer shows anything for it, BR-192), the routing allowance item (the
    user's setting, clamped as the core clamps it) and the made-up example (its allowance by the core's own
    estimate). The window shows them also when the "Right now" block could not be built (a map without `kind`: no
    figure of the wallet is shown then; review A F1, plan v2 D2)."""
    millionths = min(max(0, fee_millionths), PaymentFeeBudget.PAYMENT_FEE_MILLIONTHS_CLAMP)
    cutoff = min(max(0, fee_cutoff_msat), PaymentFeeBudget.PAYMENT_FEE_CUTOFF_CLAMP)
    example = dict(EXPLAIN_EXAMPLE, fee=example_fee_sat,
                   total=EXPLAIN_EXAMPLE['a'] + EXPLAIN_EXAMPLE['b'] - example_fee_sat)
    return dict(trampoline=trampoline, feePercent=_plain_decimal(Decimal(millionths) / 10_000),
                feeCutoff=_plain_decimal(Decimal(cutoff) / 1000), example=example)


def _plain_decimal(d: Decimal) -> str:
    s = format(d, 'f')
    return s.rstrip('0').rstrip('.') if '.' in s else s


def explain_next_step(bd, *, total: int, lightning_sat: int, rows: list, shown: list, names: dict, channel_db: bool):
    """design-v2 4.4 (plan v2 D7): the line under the total, first match; None = no line."""
    if not bd.rows or total >= lightning_sat:
        return None
    offline = [r for r in bd.rows if r.reason in ('offline', 'connecting') and not r.frozen
               and (r.gives_msat or 0) > 0 and r.channel_id in bd.online_only]   # None: its amount failed (F4)
    if_online = int(bd.total_if_online)
    if offline and if_online > total:
        if len(offline) == 1:
            return dict(key='offline', name=names.get(offline[0].channel_id, ''), n=1, N=if_online)
        return dict(key='offline.n', name='', n=len(offline), N=if_online)
    return explain_next_limits(rows, shown)


def explain_next_limits(rows: list, shown: list):
    """Rules 2-3 of the next step (design-v2 4.4; BR-164 design 4.3), shared by the "Can send" window and the invoice's
    sheet: every counted row that gives something is held by its node's limit -> 'peer' / 'peer.n'; every counted row
    is held by its balance -> 'bal'; else None. `rows`, `shown`: _can_send_shown()'s counted rows and their sat."""
    giving = [r for r, s in zip(rows, shown) if s > 0]
    if giving and all(r.hold == 'peer' for r in giving):
        return dict(key='peer' if len(giving) == 1 else 'peer.n', name='', n=len(giving), N=0)
    if rows and all(r.hold in ('bal', 'below') for r in rows):
        return dict(key='bal', name='', n=0, N=0)
    return None


def explain_lightning(bd, *, can_send_sat: int, names: dict, order: list, can_receive_sat: int = 0,
                      can_receive_one_sat: Optional[int] = None) -> dict:
    """The map of the "Lightning" window from one lightning_breakdown(). O2 in two pools: the frozen rows add up to
    the page's "Frozen" figure, the others to the rest of the page's "Lightning" figure (plan v2, finding 4).
    BR-273 (plan amounts-tile D4): `canReceive`, the "Can receive" figure of the same snapshot, for the window's link.
    BR-540 (plan receive-parts-ui v1 D1): that figure is M («in parts up to ≈ M», lightningCanReceiveParts) and
    `canReceiveOne` is X (one payment, lightningCanReceive) of the same snapshot — only for the «≈» before M (M > X);
    not given = M (no «≈»)."""
    total, frozen = int(bd.total), int(bd.frozen_total)
    rows = sorted(bd.rows, key=lambda r: (not r.sending, -r.local_msat))
    frz = [r for r in rows if r.frozen]
    rest = [r for r in rows if not r.frozen]
    shown = dict(zip([r.channel_id for r in frz], explain_apportion([r.local_msat for r in frz], frozen)))
    shown.update(zip([r.channel_id for r in rest], explain_apportion([r.local_msat for r in rest], total - frozen)))
    items = []
    for r in rows:
        d = dict(id=r.channel_id.hex(), name=names.get(r.channel_id, ''), amount=shown[r.channel_id], right='',
                 reason='ok' if r.sending else r.reason, hold='', closingNote=r.closing_note,
                 frozenMark=r.frozen_mark if r.frozen and r.reason not in ('frozen', 'tramp') else '',
                 L=0, P=0, R=0, F=0, N=0)
        items.append((d['id'], d))
    for r in sorted(bd.out_rows, key=lambda r: -r.local_msat):
        d = dict(id=r.channel_id.hex(), name=names.get(r.channel_id, ''), amount=None, right='not_in',
                 reason=r.reason, hold='', closingNote=False, frozenMark='',
                 L=_sat_floor(r.local_msat), P=0, R=0, F=0, N=0)
        items.append((d['id'], d))
    return dict(kind='lightning', total=total, frozen=frozen, canSend=can_send_sat, canReceive=can_receive_sat,
                canReceiveOne=can_receive_sat if can_receive_one_sat is None else can_receive_one_sat,
                rows=_explain_order(items, order),
                backups=bd.backups, channels=len(bd.rows) + len(bd.out_rows))


# --- Platurum (BR-163): the "Can receive" window and the windows of a channel's fields -------------------------------

def _floor_or_none(msat):
    return None if msat is None else _sat_floor(msat)


def _recv_terms(r, row_sat: int) -> dict:
    """O4 for a receive row: "the node has R − in flight P − reserve r − fees f", whole sat that add up to the row
    exactly (f, the last term, is the difference; f >= 0 since gives <= free − reserve, as for sending)."""
    R = _sat_floor(r.committed_msat)
    terms = dict(R=R, P=0, r=0, f=0, N=0, hold=r.hold)
    if r.hold == 'peer':
        terms['N'] = row_sat
    elif r.hold == 'below':
        terms.update(P=R - _sat_floor(r.free_msat), r=r.reserve_sat)
    elif r.hold == 'bal':
        P = R - _sat_floor(r.free_msat)
        f = R - P - r.reserve_sat - row_sat
        if P >= 0 and f >= 0:
            terms.update(P=P, r=r.reserve_sat, f=f)
        else:   # never expected: say only "the node has R", claim no sum
            terms['hold'] = 'have'
    return terms


def explain_can_receive(bd, *, names: dict, order: list) -> dict:
    """The map of the "Can receive" window from one can_receive_breakdown() (no deltas): the counted channels (the
    candidates, by what they can take), then those out of the calculation (by the node's side); each row down to the
    sat, the total = the page's figure = the largest row (design-v2 5.4, O3), that row marked."""
    total = int(bd.total)
    counted = sorted((r for r in bd.rows if r.counted and r.gives_msat is not None), key=lambda r: -r.gives_msat)
    out = sorted((r for r in bd.rows if not (r.counted and r.gives_msat is not None)),
                 key=lambda r: -(r.remote_msat or 0))
    items = []
    for r in counted:
        row_sat = _sat_floor(r.gives_msat)
        d = dict(id=r.channel_id.hex(), name=names.get(r.channel_id, ''), amount=row_sat, right='', reason=r.reason,
                 closingNote=r.closing_note, largest=bool(r.largest and total > 0), L=0)
        d.update(_recv_terms(r, row_sat))
        items.append((d['id'], d))
    for r in out:
        d = dict(id=r.channel_id.hex(), name=names.get(r.channel_id, ''), amount=None,
                 right='not_in' if r.reason in ('closing_out', 'closed') else 'not_counted', reason=r.reason,
                 closingNote=False, largest=False, hold='', R=_floor_or_none(r.remote_msat),
                 L=_floor_or_none(r.local_msat), P=0, r=0, f=0, N=None if r.gives_msat is None else _sat_floor(r.gives_msat))
        items.append((d['id'], d))
    # BR-290 (plan receive-parts v1 D5): `parts` = M of the same snapshot; the window shows its line when M > total
    return dict(kind='canReceive', total=total, parts=int(bd.parts_sat), rows=_explain_order(items, order),
                backups=bd.backups,
                channels=len(bd.rows), counted=len(counted),
                anyOpen=any(r.state == ChannelState.OPEN for r in bd.rows))


# --- Platurum (BR-164): the "On-chain" window ------------------------------------------------------------------------

def explain_onchain(bd: Optional[dict]) -> dict:
    """The map of the "On-chain" window (and of the on-chain block of the invoice's sheet) from one
    Abstract_Wallet.onchain_breakdown(): the rows of design 4.4 as amounts in sat (the window draws those above 0, the
    reserve row whenever the wallet keeps one) and the flags of its items. {} without a breakdown (no figure shown)."""
    if not bd:
        return {}
    return dict(kind='onchain', home=bd['home'], unconf=bd['u'], frozenUser=bd['frozen_user'],
                frozenAuto=bd['frozen_auto'], frozen=bd['frozen_user'] + bd['frozen_auto'], immature=bd['immature'],
                unconfOff=bd['unconf_off'], held=bd['held'], reserveRule=bd['reserve_rule'], reserveHeld=bd['reserve_held'],
                total=bd['total'], anchors=bd['reserve_rule'] > 0, confirmedOnly=bd['confirmed_only'])


def channel_field_code(side: str, reason: str) -> str:
    """What the channel page's row shows for the status of its window (BR-163 acceptance 4, design finding 9): '' =
    the amount; else the word of its n/a ('offline', 'connecting', 'frozen', 'trampoline', 'closing', 'notopen')."""
    if reason in (('ok', 'frozen_recv', 'tramp_other', 'other') if side == 'send' else ('ok', 'other')):
        return ''
    return {'offline': 'offline', 'connecting': 'connecting', 'frozen': 'frozen', 'frozen_r': 'frozen',
            'tramp': 'trampoline', 'closing_in': 'closing'}.get(reason, 'notopen')


def _card_map(card) -> Optional[dict]:
    if card is None:
        return None
    return dict(hold=card.hold, initiator=card.initiator, gives=card.gives_msat, L=card.committed_msat,
                P=card.in_flight_msat, R=card.reserve_msat, N=card.limit_msat, B=card.by_balance_msat, F=card.fees_msat,
                arith=card.by_balance_msat is not None, free=card.committed_msat - card.in_flight_msat)  # BR-300


def explain_channel(snap: 'MoneySnapshot', channel_id: bytes) -> dict:
    """The map of a channel's windows (and of its page's fields: QEChannelDetails.walletStatus) from one snapshot: the
    status of "Local balance" (from where the amount pass put the channel and its state — never from a word a label
    error could change: plan v2 E11 + re-check R1), and per side the reason of the wallet's window (the SAME rows),
    the field code, the amount (msat, exact: the field shows it) and the card. {} for a channel the snapshot does not
    hold (REDEEMED, unknown)."""
    local = None
    for r in snap.lightning.rows:
        if r.channel_id == channel_id:
            if r.state == ChannelState.SHUTDOWN or r.closing_note or r.reason == 'closing_in':
                status = 'closing_in'
            elif r.state in (ChannelState.PREOPENING, ChannelState.OPENING, ChannelState.FUNDED):
                status = 'opening'
            else:
                status = 'open'
            local = dict(status=status, L=_sat_floor(r.local_msat))
    for r in snap.lightning.out_rows:
        if r.channel_id == channel_id:
            local = dict(status='closed' if r.state == ChannelState.CLOSED else 'closing_out', L=_sat_floor(r.local_msat))
    if local is None:
        return {}
    cards = snap.cards.get(channel_id)
    out = dict(kind='channel', id=channel_id.hex(), local=local, send=None, recv=None)
    for side, rows, card in (('send', snap.can_send.rows, cards.send if cards else None),
                             ('recv', snap.can_receive.rows, cards.recv if cards else None)):
        for r in rows:
            if r.channel_id == channel_id:
                out[side] = dict(reason=r.reason, field=channel_field_code(side, r.reason), gives=r.gives_msat,
                                 closingNote=r.closing_note, card=_card_map(card))
    return out


class QEWallet(AuthMixin, QObject, QtEventListener):
    # There is one QEWallet for each electrum.wallet that is open in the GUI.
    # QEDaemon creates it, everything else (e.g. plugins) only looks it up.
    __instances: dict['Abstract_Wallet', 'QEWallet'] = {}

    @classmethod
    def getInstanceFor(cls, wallet: 'Abstract_Wallet') -> Optional['QEWallet']:
        return cls.__instances.get(wallet)

    @classmethod
    def getOrCreateInstanceFor(cls, wallet: 'Abstract_Wallet') -> 'QEWallet':
        assert QThread.currentThread() is QCoreApplication.instance().thread()
        i = cls.__instances.get(wallet)
        if i is None:
            i = cls.__instances[wallet] = QEWallet(wallet)
        return i

    _logger = get_logger(__name__)

    # shared signal for many static wallet properties
    dataChanged = pyqtSignal()

    balanceChanged = pyqtSignal()
    requestStatusChanged = pyqtSignal([str, int], arguments=['key', 'status'])
    requestCreateSuccess = pyqtSignal([str], arguments=['key'])
    requestCreateError = pyqtSignal([str], arguments=['error'])
    invoiceStatusChanged = pyqtSignal([str, int], arguments=['key', 'status'])
    invoiceCreateSuccess = pyqtSignal()
    invoiceCreateError = pyqtSignal([str, str], arguments=['code', 'error'])
    paymentAuthRejected = pyqtSignal()
    paymentSucceeded = pyqtSignal([str], arguments=['key'])
    paymentFailed = pyqtSignal([str, str], arguments=['key', 'reason'])
    requestNewPassword = pyqtSignal()
    broadcastSucceeded = pyqtSignal([str], arguments=['txid'])
    broadcastFailed = pyqtSignal([str, str, str], arguments=['txid', 'code', 'reason'])
    saveTxSuccess = pyqtSignal([str], arguments=['txid'])
    saveTxError = pyqtSignal([str, str, str], arguments=['txid', 'code', 'message'])
    importChannelBackupFailed = pyqtSignal([str], arguments=['message'])
    otpRequested = pyqtSignal()
    otpSuccess = pyqtSignal()
    otpFailed = pyqtSignal([str, str], arguments=['code', 'message'])
    peersUpdated = pyqtSignal()
    seedRetrieved = pyqtSignal()
    messageSigned = pyqtSignal([str], arguments=['signature'])
    signMessageError = pyqtSignal([str], arguments=['error'])

    _network_signal = pyqtSignal(str, object)

    def __init__(self, wallet: 'Abstract_Wallet', parent=None):
        super().__init__(parent)
        self.wallet = wallet

        self._logger = get_logger(f'{__name__}.[{wallet}]')

        self._synchronizing = False
        self._synchronizing_progress = ''

        self._historyModel = None
        self._addressCoinModel = None
        self._requestModel = None
        self._invoiceModel = None
        self._channelModel = None

        self._lightningbalance = QEAmount()
        self._confirmedbalance = QEAmount()
        self._unconfirmedbalance = QEAmount()
        self._frozenbalance = QEAmount()
        self._totalbalance = QEAmount()
        self._lightningcanreceive = QEAmount()
        self._lightningcanreceiveparts = QEAmount()   # BR-290: M («in parts up to ≈ M»)
        # Platurum (BR-488, plan v2 D4): read only by the Receive dialogs' just-in-time branch — the provider's minimum
        self._minchannelfunding = QEAmount(amount_sat=int(MIN_JIT_CHANNEL_REQUEST_SAT))
        self._lightningcansend = QEAmount()
        self._lightningbalancefrozen = QEAmount()
        # Platurum (BR-156): the snapshot behind the four Lightning figures and the explanation windows
        self._money_counter = itertools.count(1)
        self._money_gen = 0
        self._money = None  # (key, MoneySnapshot)
        self._money_computes = 0
        self._explain_amount = None   # BR-163: explainAmount()'s object
        self._money_config = QEConfig.instance
        if self._money_config is not None:
            try:
                # queued: after the setting's own handlers (QENetwork starts / stops the gossip synchronously)
                self._money_config.useGossipChanged.connect(self._balance_changed, Qt.ConnectionType.QueuedConnection)
                self._money_config.lightningPaymentFeeMaxMillionthsChanged.connect(
                    self._balance_changed, Qt.ConnectionType.QueuedConnection)
                # Platurum (BR-372, node-address fix round 1): "Spend unconfirmed" decides which coins are funds
                # (channelFundingNote, the window's canFund): the Channels tab stays alive beside Settings
                self._money_config.spendUnconfirmedChanged.connect(
                    self._balance_changed, Qt.ConnectionType.QueuedConnection)
            except RuntimeError:  # an instance whose C++ object is gone (a test that deleted its QEConfig)
                self._money_config = None

        self._seed = ''
        self._seed_passphrase = ''

        self._otp_on_submit = None  # type: Callable[[str], None]
        self._otp_on_cancel = None  # type: Optional[Callable[[], None]]

        # Platurum (BR-665, track send-outcome plan v2 D4): the txids whose «New transaction» notice the payment window
        # that broadcast them may own — 'pending' from right before broadcast() until the window shows the outcome
        # ('quiet': TxNotifier drops it) or the hold is released (failure, a window closed while sending: TxNotifier
        # announces it). Written from the GUI, OTP and asyncio threads, read by TxNotifier on the asyncio thread; the lock
        # never calls out.
        self._notice_lock = threading.Lock()
        self._notice_holds = {}  # type: dict[str, str]

        # Platurum, a computer: one token per transaction on its way to the server (broadcast), read at the quit
        # (qedesktop). Tokens, not a counter: they are added on the GUI and OTP threads and taken away on the asyncio thread
        self._broadcasts = set()

        self.sync_progress_timer = QTimer(self)
        self.sync_progress_timer.setSingleShot(False)
        self.sync_progress_timer.setInterval(2000)
        self.sync_progress_timer.timeout.connect(self.update_sync_progress)

        # post-construction init in GUI thread
        # QMetaObject.invokeMethod(self, 'qt_init', Qt.QueuedConnection)

        # To avoid leaking references to "self" that prevent the
        # window from being GC-ed when closed, callbacks should be
        # methods of this class only, and specifically not be
        # partials, lambdas or methods of subobjects.  Hence...

        self.register_callbacks()
        self.undo_when_gone()
        self.synchronizing = not wallet.is_up_to_date()

        # Platurum (BR-259, plan v2 Р-П): the wallet's channel backup, made at once (not lazily) so that a channel opened
        # to a loaded wallet that is not the current one is written too
        self._channelBackup = None
        self._channelGate = None
        self._make_channel_backup()

    def _make_channel_backup(self):
        if self._channelBackup is None and self.wallet.lnworker is not None:
            try:
                self._channelBackup = QEChannelBackup(self.wallet, parent=self)
                # Platurum (BR-259, track open-gate): an own opening waits for the backup (made with it, stopped with it)
                from .qechannelgate import QEChannelGate
                self._channelGate = QEChannelGate(self.wallet, self._channelBackup, parent=self)
            except Exception:
                self._logger.exception('could not start the channel backup')
            self.channelBackupChanged.emit()

    channelBackupChanged = pyqtSignal()
    @pyqtProperty(QObject, notify=channelBackupChanged)  # QObject: a class Qt does not know reaches QML as undefined
    def channelBackup(self):
        return self._channelBackup

    @pyqtProperty(QObject, notify=channelBackupChanged)
    def channelGate(self):
        return self._channelGate

    synchronizingChanged = pyqtSignal()
    @pyqtProperty(bool, notify=synchronizingChanged)
    def synchronizing(self):
        return self._synchronizing

    @synchronizing.setter
    def synchronizing(self, synchronizing):
        if self._synchronizing != synchronizing:
            self._logger.debug(f'SYNC {self._synchronizing} -> {synchronizing}')
            self._synchronizing = synchronizing
            self.synchronizingChanged.emit()
            if synchronizing:
                if not self.sync_progress_timer.isActive():
                    self.update_sync_progress()
                    self.sync_progress_timer.start()
            else:
                self.sync_progress_timer.stop()

    synchronizingProgressChanged = pyqtSignal()
    @pyqtProperty(str, notify=synchronizingProgressChanged)
    def synchronizingProgress(self):
        return self._synchronizing_progress

    @synchronizingProgress.setter
    def synchronizingProgress(self, progress):
        if self._synchronizing_progress != progress:
            self._synchronizing_progress = progress
            self._logger.info(progress)
            self.synchronizingProgressChanged.emit()

    multipleChangeChanged = pyqtSignal()
    @pyqtProperty(bool, notify=multipleChangeChanged)
    def multipleChange(self):
        return self.wallet.multiple_change

    @multipleChange.setter
    def multipleChange(self, multiple_change):
        if self.wallet.multiple_change != multiple_change:
            self.wallet.multiple_change = multiple_change
            self.wallet.db.put('multiple_change', self.wallet.multiple_change)
            self.multipleChangeChanged.emit()

    @qt_event_listener
    def on_event_request_status(self, wallet, key, status):
        if wallet == self.wallet:
            self._logger.debug('request status %d for key %s' % (status, key))
            self.requestStatusChanged.emit(key, status)

    @event_listener
    def on_event_invoice_status(self, wallet, key, status):
        if wallet == self.wallet:
            self._logger.debug(f'invoice status update for key {key} to {status}')
            self.invoiceStatusChanged.emit(key, status)

    @qt_event_listener
    def on_event_new_transaction(self, wallet: 'Abstract_Wallet', tx: Transaction):
        if wallet == self.wallet:
            # (its notification: qeapp.TxNotifier, on the asyncio thread — BR-108)
            self._logger.debug(f'new transaction {tx.txid()}')
            if self.wallet.is_up_to_date():
                # don't update during sync as this recomputes the balance on each new tx, blocking the UI thread.
                # on_event_wallet_updated emits balanceChanged once we are up-to-date.
                self._balance_changed()

    @qt_event_listener
    def on_event_txs_on_their_way(self, wallet):
        # Platurum (BR-882): coins are held for a payment that is sent, or come back: pages and windows that wait ask again
        if wallet == self.wallet:
            self._balance_changed()

    @qt_event_listener
    def on_event_removed_transaction(self, wallet, tx):
        # NOTE: this event only triggers once, only for the first deleted tx, when for imported wallets an address
        # is deleted along with multiple associated txs
        if wallet == self.wallet:
            self._logger.info(f'removed transaction {tx.txid()}')
            self._balance_changed()

    @qt_event_listener
    def on_event_wallet_updated(self, wallet):
        if wallet == self.wallet:
            self._logger.debug('wallet_updated')
            self._balance_changed()
            self.synchronizing = not wallet.is_up_to_date()

    @event_listener
    def on_event_channel(self, wallet, channel):
        if wallet == self.wallet:
            self._balance_changed()
            self.peersUpdated.emit()

    @event_listener
    def on_event_channels_updated(self, wallet):
        if wallet == self.wallet:
            self._balance_changed()
            self.peersUpdated.emit()

    @qt_event_listener
    def on_event_payment_succeeded(self, wallet, key):
        if wallet == self.wallet:
            self.paymentSucceeded.emit(key)

    @event_listener
    def on_event_payment_failed(self, wallet, key, reason):
        if wallet == self.wallet:
            # Platurum (BR-616, plan v2 Р7): a payment hash of an offer payment ends in that payment's ONE outcome
            # (electrum/offer_pay.py), shown by its page or, the page gone, by this signal — never here: the first
            # invoice's failure comes while the payment goes on to a second invoice
            if offer_pay.owns_failure(self.wallet, key):
                self._logger.debug('payment_failed of an offer payment: told by its outcome')
                return
            # Platurum (BR-676, track lnurl-pay-page plan v2 D5): the same for a payment of an LNURL-pay page
            if qelnurlpay.owns_failure(self.wallet, key):
                self._logger.debug('payment_failed of an LNURL-pay page: told by its outcome')
                return
            # Platurum (BR-17): "No path found" while the network map is still loading says so
            self.paymentFailed.emit(key, explain_payment_failure(self.wallet.network, reason))

    def on_destroy(self):
        if QEWallet.__instances.get(self.wallet) is not self:
            return
        del QEWallet.__instances[self.wallet]
        if self._channelGate is not None:
            self._channelGate.stop()  # track open-gate: no send after this wallet is gone
        if self._channelBackup is not None:
            self._channelBackup.stop()  # no write after this wallet is gone (edit E3: the object's own guard too)
        if self._money_config is not None:
            try:
                for sig in (self._money_config.useGossipChanged,
                            self._money_config.lightningPaymentFeeMaxMillionthsChanged,
                            self._money_config.spendUnconfirmedChanged):
                    sig.disconnect(self._balance_changed)
            except (TypeError, RuntimeError):  # not connected, or the QEConfig is gone already
                pass
        self.unregister_callbacks()

    def update_sync_progress(self):
        if self.wallet.network and self.wallet.network.is_connected():
            num_sent, num_answered = self.wallet.adb.get_history_sync_state_details()
            self.synchronizingProgress = \
                ("{} ({}/{})".format(_("Synchronizing..."), num_answered, num_sent))

    historyModelChanged = pyqtSignal()
    @pyqtProperty(QETransactionListModel, notify=historyModelChanged)
    def historyModel(self):
        if self._historyModel is None:
            self._historyModel = QETransactionListModel(self.wallet, parent=self)
        return self._historyModel

    addressCoinModelChanged = pyqtSignal()
    @pyqtProperty(QEAddressCoinListModel, notify=addressCoinModelChanged)
    def addressCoinModel(self):
        if self._addressCoinModel is None:
            self._addressCoinModel = QEAddressCoinListModel(self.wallet, parent=self)
        return self._addressCoinModel

    requestModelChanged = pyqtSignal()
    @pyqtProperty(QERequestListModel, notify=requestModelChanged)
    def requestModel(self):
        if self._requestModel is None:
            self._requestModel = QERequestListModel(self.wallet, parent=self)
        return self._requestModel

    invoiceModelChanged = pyqtSignal()
    @pyqtProperty(QEInvoiceListModel, notify=invoiceModelChanged)
    def invoiceModel(self):
        if self._invoiceModel is None:
            self._invoiceModel = QEInvoiceListModel(self.wallet, parent=self)
        return self._invoiceModel

    channelModelChanged = pyqtSignal()
    @pyqtProperty(QEChannelListModel, notify=channelModelChanged)
    def channelModel(self):
        if self._channelModel is None:
            self._channelModel = QEChannelListModel(self.wallet, parent=self)
        return self._channelModel

    nameChanged = pyqtSignal()
    @pyqtProperty(str, notify=nameChanged)
    def name(self):
        return self.wallet.basename()

    isLightningChanged = pyqtSignal()
    @pyqtProperty(bool, notify=isLightningChanged)
    def isLightning(self):
        return bool(self.wallet.lnworker)

    billingInfoChanged = pyqtSignal()
    @pyqtProperty('QVariantMap', notify=billingInfoChanged)
    def billingInfo(self):
        if self.wallet.wallet_type != '2fa':
            return {}
        return self.wallet.billing_info if self.wallet.billing_info is not None else {}

    @pyqtProperty(bool, notify=dataChanged)
    def canHaveLightning(self):
        return self.wallet.can_have_lightning()

    @pyqtProperty(str, notify=dataChanged)
    def walletType(self):
        return self.wallet.wallet_type

    @pyqtProperty(bool, notify=dataChanged)
    def isMultisig(self):
        return isinstance(self.wallet, Multisig_Wallet)

    @pyqtProperty(bool, notify=dataChanged)
    def hasSeed(self):
        return self.wallet.has_seed()

    @pyqtProperty(str, notify=dataChanged)
    def seed(self):
        return self._seed

    @pyqtProperty(str, notify=dataChanged)
    def seedPassphrase(self):
        return self._seed_passphrase

    @pyqtProperty(str, notify=dataChanged)
    def txinType(self):
        if self.wallet.wallet_type == 'imported':
            return self.wallet.txin_type
        return self.wallet.get_txin_type(self.wallet.dummy_address())

    @pyqtProperty(str, notify=dataChanged)
    def seedType(self):
        return self.wallet.get_seed_type()

    @pyqtProperty(bool, notify=dataChanged)
    def isWatchOnly(self):
        return self.wallet.is_watching_only()

    @pyqtProperty(bool, notify=dataChanged)
    def isDeterministic(self):
        return self.wallet.is_deterministic()

    @pyqtProperty(bool, notify=dataChanged)
    def isEncrypted(self):
        return self.wallet.storage.is_encrypted()

    @pyqtProperty(bool, notify=dataChanged)
    def isHardware(self):
        return self.wallet.storage.is_encrypted_with_hw_device()

    @pyqtProperty('QVariantList', notify=dataChanged)
    def keystores(self):
        result = []
        for k in self.wallet.get_keystores():
            result.append({
                'keystore_type': k.type,
                'watch_only': k.is_watching_only(),
                'derivation_prefix': (k.get_derivation_prefix() if k.is_deterministic() else '') or '',
                'master_pubkey': (k.get_master_public_key() if k.is_deterministic() else '') or '',
                'fingerprint': (k.get_root_fingerprint() if k.is_deterministic() else '') or '',
                'num_imported': len(k.keypairs) if k.can_import() else 0,
            })
        return result

    @pyqtProperty(str, notify=dataChanged)
    def lightningNodePubkey(self):
        return self.wallet.lnworker.node_keypair.pubkey.hex() if self.wallet.lnworker else ''

    @pyqtProperty(bool, notify=dataChanged)
    def lightningHasDeterministicNodeId(self):
        return self.wallet.lnworker.has_deterministic_node_id() if self.wallet.lnworker else False

    @pyqtProperty(bool, notify=dataChanged)
    def lightningHasRecoverableChannels(self):
        """Platurum (BR-52): the core's own condition for refusing an incoming channel unless the node was allowed
        (Peer.on_open_channel): deterministic node id, not listening, "Create recoverable channels" on"""
        return self.wallet.lnworker.has_recoverable_channels() if self.wallet.lnworker else False

    @pyqtProperty(str, notify=dataChanged)
    def derivationPrefix(self):
        keystores = self.wallet.get_keystores()
        if len(keystores) > 1:
            self._logger.debug('multiple keystores not supported yet')
        if len(keystores) == 0:
            self._logger.debug('no keystore')
            return ''
        if not self.isDeterministic:
            return ''
        return keystores[0].get_derivation_prefix()

    @pyqtProperty(str, notify=dataChanged)
    def masterPubkey(self):
        return self.wallet.get_master_public_key()

    @pyqtProperty(bool, notify=dataChanged)
    def canSignWithoutServer(self):
        return self.wallet.can_sign_without_server() if self.wallet.wallet_type == '2fa' else True

    @pyqtProperty(bool, notify=dataChanged)
    def canSignWithoutCosigner(self):
        if isinstance(self.wallet, Multisig_Wallet):
            if self.wallet.wallet_type == '2fa':  # 2fa is multisig, but it handles cosigning itself
                return True
            return self.wallet.m == 1
        return True

    @pyqtProperty(bool, notify=dataChanged)
    def canSignMessage(self):
        return not isinstance(self.wallet, Multisig_Wallet) and not self.wallet.is_watching_only()

    canGetZeroconfChannelChanged = pyqtSignal()
    @pyqtProperty(bool, notify=canGetZeroconfChannelChanged)
    def canGetZeroconfChannel(self) -> bool:
        return self.wallet.lnworker and self.wallet.lnworker.can_get_zeroconf_channel()

    @pyqtProperty(QEAmount, notify=balanceChanged)
    def frozenBalance(self):
        c, u, x = self.wallet.get_frozen_balance()
        self._frozenbalance.satsInt = c+x
        return self._frozenbalance

    @pyqtProperty(QEAmount, notify=balanceChanged)
    def unconfirmedBalance(self):
        self._unconfirmedbalance.satsInt = self.wallet.get_balance()[1]
        return self._unconfirmedbalance

    @pyqtProperty(QEAmount, notify=balanceChanged)
    def confirmedBalance(self):
        c, u, x = self.wallet.get_balance()
        self._confirmedbalance.satsInt = c+x
        return self._confirmedbalance

    @staticmethod
    def funding_note_for(confirmed_sat: int, unconfirmed_sat: int) -> str:
        """Platurum (BR-30): the texts of the note: '' with usable funds (confirmed_sat > 0), "once it is confirmed"
        with only unconfirmed ones (unconfirmed_sat > 0), else "receive some first". Which coins are usable is not
        decided here: funding_note() (BR-372) passes its verdict in."""
        if confirmed_sat > 0:
            return ''
        if unconfirmed_sat > 0:
            return _('A channel is funded from regular (on-chain) bitcoin. Your incoming bitcoin can be used once it is confirmed.')
        return _('A channel is funded from regular (on-chain) bitcoin: receive some first.')

    @pyqtProperty(str, notify=balanceChanged)
    def channelFundingNote(self):
        """Platurum (BR-30, BR-372): the note under the "Open Channel" buttons of the Channels tab and the Balance page:
        the open-channel window's own (funding_note: the coins of Max by "Spend unconfirmed", above the reserve).
        balanceChanged also follows that setting (QEConfig.spendUnconfirmedChanged, connected in __init__)."""
        return funding_note(self.wallet)

    # --- Platurum (BR-156): one snapshot for the four Lightning figures and the explanation windows ---
    @pyqtSlot()
    def _balance_changed(self):
        """Every balanceChanged of this object goes through here: the snapshot's generation moves BEFORE the emit
        (in the emitting thread), so a binding the emit re-evaluates at once already misses the old snapshot."""
        self._money_gen = next(self._money_counter)
        self.balanceChanged.emit()

    def _money_key(self):
        lnworker = self.wallet.lnworker
        config = self.wallet.config
        # every input of the figures that changes without a channel event (plan v2 §4): the gossip (grouping, and
        # which peers can send with trampoline) and the two settings of the routing fee allowance
        return (self._money_gen, lnworker.uses_trampoline(), config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS,
                config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT)

    def _money_snapshot(self) -> Optional[MoneySnapshot]:
        """The snapshot of the current key: the cached one, or a new one computed under one lnworker.lock. A new
        snapshot is stored FIRST, then written into the amount objects the pages draw (all of them, whoever asked),
        outside the lock; every write reads the CURRENT snapshot, so a newer one stored by a binding re-entered during
        the writes is never overwritten by this older call (plan v2 D2, re-check E1, E2)."""
        lnworker = self.wallet.lnworker
        if not lnworker:
            return None
        key = self._money_key()
        cached = self._money
        if cached is not None and cached[0] == key:
            return cached[1]
        with lnworker.lock:
            lightning = lnworker.lightning_breakdown()
            can_send = lnworker.can_send_breakdown()
            can_receive = lnworker.can_receive_breakdown()
            try:   # the cards are for the channel windows only: an error there never fails the figures
                cards = lnworker.explain_cards(can_send, can_receive)
            except Exception as e:
                self._logger.exception(f'explain_cards: {type(e).__name__}')
                cards = {}
            snap = MoneySnapshot(lightning=lightning, can_send=can_send, can_receive=can_receive, cards=cards,
                                 one_channel_msat=one_channel_msat(can_send,
                                                                   lnworker.estimate_fee_reserve_for_total_amount))
        self._money_computes += 1
        self._money = (key, snap)
        self._write_money_objects()
        # the CURRENT snapshot: a binding re-entered during the writes may have stored a newer one, which the page's
        # objects now hold; the window's map must come from that one too (review A, N3)
        return self._money[1]

    def _write_money_objects(self):
        for amount, figure in ((self._lightningbalance, lambda m: m.lightning.total),
                               (self._lightningbalancefrozen, lambda m: m.lightning.frozen_total),
                               (self._lightningcansend, lambda m: m.can_send.total),
                               (self._lightningcanreceive, lambda m: m.can_receive.total),
                               (self._lightningcanreceiveparts, lambda m: m.can_receive.parts_sat)):
            amount.satsInt = int(figure(self._money[1]))
        self._totalbalance.satsInt = self.confirmedBalance.satsInt + int(self._money[1].lightning.total)

    def _money_figure(self, amount: QEAmount, figure) -> QEAmount:
        if self.isLightning:
            self._money_snapshot()
            amount.satsInt = int(figure(self._money[1]))  # a hit writes the getter's own object too (E1)
        return amount

    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningBalance(self):
        return self._money_figure(self._lightningbalance, lambda m: m.lightning.total)

    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningBalanceFrozen(self):
        return self._money_figure(self._lightningbalancefrozen, lambda m: m.lightning.frozen_total)

    @pyqtProperty(QEAmount, notify=balanceChanged)
    def totalBalance(self):
        total = self.confirmedBalance.satsInt + self.lightningBalance.satsInt
        self._totalbalance.satsInt = total
        return self._totalbalance

    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanSend(self):
        return self._money_figure(self._lightningcansend, lambda m: m.can_send.total)

    def lightning_can_send_msat(self) -> int:
        """Platurum (BR-616, plan check E3): the wallet's «Can send» in msat — what lightningCanSend shows before it is
        floored to the sat (the same snapshot); 0 without Lightning. The offer page and the choice of a BIP21 offer."""
        snap = self._money_snapshot() if self.isLightning else None
        return int(snap.can_send.total * 1000) if snap else 0

    def lightning_can_send_one_channel_msat(self) -> Optional[int]:
        """Platurum (BR-286, plan invoice-can-send v2 D1, D3): what ONE channel can send (msat), from the same snapshot as
        lightningCanSend; None without Lightning"""
        if not self.isLightning:
            return None
        snap = self._money_snapshot()
        return None if snap is None else snap.one_channel_msat

    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanReceive(self):
        return self._money_figure(self._lightningcanreceive, lambda m: m.can_receive.total)

    @pyqtProperty(QEAmount, notify=balanceChanged)
    def lightningCanReceiveParts(self):
        """Platurum (BR-290, plan receive-parts v1 D1): M — what a Lightning request may ask when the payer's wallet splits
        the payment (= lightningCanReceive with one channel), from the same snapshot as lightningCanReceive"""
        return self._money_figure(self._lightningcanreceiveparts, lambda m: m.can_receive.parts_sat)

    @pyqtSlot(str, 'QVariantList', result='QVariantMap')
    def explainMoney(self, kind, order):
        """Platurum (BR-156, BR-163): the "Right now" block of the explanation window `kind` ('lightning', 'canSend',
        'canReceive') from
        the SAME snapshot as the figures on the page (a miss here updates those figures too). `order`: the row ids the
        window got when it opened (their places are kept). {} without Lightning or for another kind. On an error the
        map has no `kind` and no figure of the wallet: for "Can send" only its general part (explain_send_general,
        computed apart), else {}; the window then shows its texts without the wallet's figures (plan v2 D2). The
        figures never depend on this code."""
        if kind == 'onchain':   # BR-164 (plan explain-next D2'): before the Lightning snapshot, works without Lightning
            try:
                m = explain_onchain(self.wallet.onchain_breakdown())
                if m:
                    m['gen'] = self._money_gen
                return m
            except Exception as e:
                self._logger.exception(f'explainMoney({kind}): {type(e).__name__}')
                return {}
        try:
            snap = self._money_snapshot()
            if snap is None or kind not in ('lightning', 'canSend', 'canReceive'):
                return {}
            lnworker = self.wallet.lnworker
            order = [str(x) for x in (order or [])]
            names = {}
            chans = lnworker.channels
            for r in snap.lightning.rows + snap.lightning.out_rows + snap.can_send.rows + snap.can_receive.rows:
                if r.channel_id not in names:
                    chan = chans.get(r.channel_id)
                    alias = lnworker.lnpeermgr.get_node_alias(r.node_id)
                    names[r.channel_id] = alias or (chan.short_id_for_GUI() if chan else r.channel_id.hex()[:16])
            lightning_sat = int(snap.lightning.total)
            can_send_sat = int(snap.can_send.total)
            if kind == 'lightning':
                # BR-540 (plan receive-parts-ui v1 D1): the window's «Can receive» link shows M, the figure of the pages
                m = explain_lightning(snap.lightning, can_send_sat=can_send_sat, names=names, order=order,
                                      can_receive_sat=int(snap.can_receive.parts_sat),
                                      can_receive_one_sat=int(snap.can_receive.total))
            elif kind == 'canReceive':
                m = explain_can_receive(snap.can_receive, names=names, order=order)
            else:
                config = self.wallet.config
                ex_sum = EXPLAIN_EXAMPLE['a'] + EXPLAIN_EXAMPLE['b']
                m = explain_can_send(snap.can_send, lightning_sat=lightning_sat, names=names, order=order,
                                     channel_db=bool(lnworker.channel_db),
                                     fee_millionths=config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS,
                                     fee_cutoff_msat=config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT,
                                     example_fee_sat=lnworker.estimate_fee_reserve_for_total_amount(ex_sum))
            m['gen'] = self._money_gen
            return m
        except Exception as e:
            self._logger.exception(f'explainMoney({kind}): {type(e).__name__}')
        if kind != 'canSend':
            return {}
        try:
            lnworker, config = self.wallet.lnworker, self.wallet.config
            ex_sum = EXPLAIN_EXAMPLE['a'] + EXPLAIN_EXAMPLE['b']
            return explain_send_general(trampoline=lnworker.uses_trampoline(),
                                        fee_millionths=config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS,
                                        fee_cutoff_msat=config.LIGHTNING_PAYMENT_FEE_CUTOFF_MSAT,
                                        example_fee_sat=lnworker.estimate_fee_reserve_for_total_amount(ex_sum))
        except Exception as e:
            self._logger.exception(f'explainMoney({kind}), the general part: {type(e).__name__}')
            return {}

    def money_channel(self, channelid: str) -> dict:
        """Platurum (BR-163): the map of a channel's windows and of its page's fields (explain_channel) from the SAME
        snapshot as the wallet's figures; {} without Lightning, for an unknown or REDEEMED channel, or on an error (the
        page then keeps its former rule and shows no ⓘ there). A channel backup: only the status of "Local balance"."""
        try:
            lnworker = self.wallet.lnworker
            if not lnworker or not channelid:
                return {}
            cid = bytes.fromhex(channelid)
            if cid in lnworker.channel_backups:
                return dict(kind='channel', id=channelid, local=dict(status='backup', L=0), send=None, recv=None)
            snap = self._money_snapshot()
            if snap is None:
                return {}
            m = explain_channel(snap, cid)
            if m:
                m['gen'] = self._money_gen
            return m
        except Exception as e:
            self._logger.exception(f'money_channel: {type(e).__name__}')
            return {}

    @pyqtSlot('qint64', result=QEAmount)
    def explainAmount(self, msat):
        """Platurum (BR-163): one amount object of the channel windows, for Config.formatMilliSats (the formatter of the
        page's M3Amount): the same object every call, set to `msat` (read it at once)"""
        if self._explain_amount is None:
            self._explain_amount = QEAmount(parent=self)
        self._explain_amount.satsInt = int(msat) // 1000
        self._explain_amount.msatsInt = int(msat)
        return self._explain_amount

    @pyqtSlot(str, result='QVariantMap')
    def explainChannel(self, channelid):
        """Platurum (BR-163): the windows of a channel's fields ("Capacity", "Local balance", "Can send", "Can
        receive"): money_channel(channelid)."""
        return self.money_channel(channelid)

    @pyqtProperty(bool, notify=balanceChanged)
    def isLowReserve(self):
        return self.wallet.is_low_reserve()

    @pyqtProperty(QEAmount, notify=dataChanged)
    def minChannelFunding(self):
        return self._minchannelfunding

    @pyqtProperty(int, notify=peersUpdated)
    def lightningNumPeers(self):
        if self.isLightning:
            return self.wallet.lnworker.lnpeermgr.num_peers()
        return 0

    @pyqtProperty('QVariantList', notify=dataChanged)
    def startupWarnings(self):
        return [{
            'key': warning.key,
            'title': warning.title,
            'message': warning.message,
        } for warning in self.wallet.get_startup_warnings()]

    @pyqtSlot(str)
    def acknowledgeWarning(self, key: str):
        self.wallet.acknowledge_warning(key)

    @pyqtSlot()
    def enableLightning(self):
        self.wallet.init_lightning(password=self.password)
        self._make_channel_backup()
        self.isLightningChanged.emit()
        self.dataChanged.emit()

    @auth_protect(message=_('Sign and send on-chain transaction?'), reject='_sign_and_broadcast_cancelled')
    def sign_and_broadcast(self, tx, *,
                           on_success: Callable[[Transaction], None] = None,
                           on_failure: Callable[[Optional[Any]], None] = None,
                           on_cancel: Callable[[], None] = None,
                           hold_notice: bool = False,
                           claim_coins: bool = False) -> None:
        # Platurum (BR-665, plan v2 D1, D4): on_cancel — the authentication (or the 2FA code) was declined, nothing was
        # signed; hold_notice — the caller's window shows the outcome (hold_notice_of right before the broadcast);
        # claim_coins — see broadcast
        self.do_sign(tx, True, on_success, on_failure, on_cancel=on_cancel, hold_notice=hold_notice, claim_coins=claim_coins)

    def _sign_and_broadcast_cancelled(self):
        """BR-665 (plan v2 D1): auth_protect's reject of sign_and_broadcast, called by authCancel while the pending call
        is still stored: its on_cancel, if the caller gave one (others — qetxdetails._sign — give none: nothing happens)"""
        _func, _args, kwargs, _reject = getattr(self, '__auth_fcall')
        on_cancel = kwargs.get('on_cancel')
        if on_cancel:
            on_cancel()

    @auth_protect(message=_('Sign on-chain transaction?'))
    def sign(self, tx, *,
             on_success: Callable[[Transaction], None] = None,
             on_failure: Callable[[Optional[Any]], None] = None) -> None:
        self.do_sign(tx, False, on_success, on_failure)

    def do_sign(self, tx, broadcast, on_success: Callable[[Transaction], None] = None, on_failure: Callable[[Optional[Any]], None] = None,
                *, on_cancel: Callable[[], None] = None, hold_notice: bool = False, claim_coins: bool = False):
        # tc_sign_wrapper is only used by 2fa. don't pass on_failure handler, it is handled via otpFailed signal
        sign_hook = run_hook('tc_sign_wrapper', self.wallet, tx,
                             partial(self.on_sign_complete, broadcast, on_success, hold_notice=hold_notice,
                                     claim_coins=claim_coins),
                             partial(self.on_sign_failed, None))
        try:
            # ignore_warnings=True, because UI checks and asks user confirmation itself
            tx = self.wallet.sign_transaction(tx, self.password, ignore_warnings=True)
        except BaseException as e:
            self._logger.error(f'{e!r}')
            if on_failure:
                on_failure(str(e))
            return

        if tx is None:
            self._logger.info('did not sign')
            if on_failure:
                on_failure()
            return

        if sign_hook:
            self._logger.debug('plugin needs to sign tx too')
            self._otp_on_cancel = on_cancel  # BR-665 (plan v2 D1): cancelOtp() calls it
            sign_hook(tx)
            return

        txid = tx.txid()
        self._logger.debug(f'do_sign(), txid={txid}')

        if not tx.is_complete():
            self._logger.debug('tx not complete')
            broadcast = False

        if not broadcast:
            # not broadcasted, so refresh history here
            self.historyModel.initModel(True)

        # Platurum (BR-665, plan v2 D3 + N3 of its check): the caller learns the signed tx (its txid, the label written)
        # BEFORE the broadcast is scheduled, as on_sign_complete (2FA) does; the broadcast happens even if on_success raises
        try:
            if on_success:
                on_success(tx)
        finally:
            if broadcast:
                self.broadcast(tx, hold_notice=hold_notice, claim_coins=claim_coins)

    # this assumes a 2fa wallet, but there are no other tc_sign_wrapper hooks, so that's ok
    def on_sign_complete(self, broadcast, cb: Callable[[Transaction], None] = None, tx: Transaction = None, *,
                         hold_notice: bool = False, claim_coins: bool = False):
        self._otp_on_cancel = None
        self.otpSuccess.emit()
        if cb:
            cb(tx)
        if broadcast:
            self.broadcast(tx, hold_notice=hold_notice, claim_coins=claim_coins)

    # this assumes a 2fa wallet, but there are no other tc_sign_wrapper hooks, so that's ok
    def on_sign_failed(self, cb: Callable[[], None] | None = None, error: str | None = None):
        self.otpFailed.emit('error', error)
        if cb:
            cb()

    def request_otp(self, on_submit: Callable[[str], None]):
        self._otp_on_submit = on_submit
        self.otpRequested.emit()

    @pyqtSlot()
    def cancelOtp(self):
        """BR-665 (plan v2 D1): the 2FA code window closed before a code was sent — the signing that asked for it is
        over: the caller's on_cancel (none for callers that gave none)"""
        on_cancel, self._otp_on_cancel = self._otp_on_cancel, None
        if on_cancel:
            on_cancel()

    @pyqtSlot(str)
    def submitOtp(self, otp):
        def submit_otp_task():
            self._otp_on_submit(otp)
        threading.Thread(target=submit_otp_task, daemon=True).start()

    # Platurum (BR-665, track send-outcome plan v2 D4): the holds of the notices of new transactions (see __init__)
    def hold_notice_of(self, txid: str) -> None:
        if txid:
            with self._notice_lock:
                self._notice_holds[txid] = 'pending'

    def quiet_notice_of(self, txid: str) -> None:
        """the window showed the outcome: TxNotifier drops the tx (only a hold still pending: a released one stays free)"""
        with self._notice_lock:
            if self._notice_holds.get(txid) == 'pending':
                self._notice_holds[txid] = 'quiet'

    def release_notice_of(self, txid: str) -> None:
        """idempotent: the tx is announced as any other (a waiting one at TxNotifier's next tick)"""
        with self._notice_lock:
            self._notice_holds.pop(txid, None)

    def notice_state_of(self, txid: str) -> Optional[str]:
        """None, 'pending' or 'quiet' — read by TxNotifier on the asyncio thread"""
        with self._notice_lock:
            return self._notice_holds.get(txid)

    # Platurum (BR-882): `txid` was not sent, another transaction takes its coin
    broadcastNotClaimed = pyqtSignal([str], arguments=['txid'])

    def broadcast(self, tx, *, hold_notice: bool = False, claim_coins: bool = False):
        """Platurum (BR-882, track one-coin plan v2 D2, D3): the coins are held from this call on, not from the coroutine's first
        step. `claim_coins` (a payment): it is not sent, and broadcastNotClaimed tells it, when another transaction takes one
        of them; the other callers may replace a transaction on purpose."""
        assert tx.is_complete()
        txid = tx.txid()
        # Platurum (BR-665, plan v2 D4, D6 + E5, N4 of its checks): `hold_notice` — this call's window owns the notice:
        # the hold is placed before anything is scheduled, released before a failure is told; a failure that told nothing
        # until now (any other exception, a loop that cannot take the coroutine) is told by broadcastFailed only to such a
        # call — every other caller (sweep, TxDetails) stays as it was
        if hold_notice:
            self.hold_notice_of(txid)

        def failed(code: str, message: str, *, always: bool = True) -> None:
            if hold_notice:
                self.release_notice_of(txid)
            if always or hold_notice:
                self.broadcastFailed.emit(txid, code, message)

        token = object()

        async def broadcast_coro():
            try:
                await send_coro()
            finally:
                self._broadcasts.discard(token)

        async def send_coro():
            outcome = None
            try:
                self._logger.info('broadcasting tx in coroutine')
                await self.wallet.network.broadcast_transaction(tx)
                # Platurum (BR-831): the wallet keeps it as accepted until it hears of it (before any signal can fail)
                outcome = PR_BROADCAST
            except TxBroadcastError as e:
                self._logger.error(repr(e))
                failed('', e.get_message_for_gui())
            except BestEffortRequestFailed as e:
                self._logger.error(repr(e))
                failed('', repr(e))
            except Exception as e:
                self._logger.exception("failed to broadcast tx")
                failed('', repr(e), always=False)
            else:
                self._logger.info('broadcast success')
                self.broadcastSucceeded.emit(txid)
                self.historyModel.requestRefresh.emit()  # via qt thread
            finally:
                self.wallet.set_broadcasting(tx, broadcasting_status=outcome)

        coro = broadcast_coro()
        self._broadcasts.add(token)
        try:
            if not claim_coins:
                self.wallet.set_broadcasting(tx, broadcasting_status=PR_BROADCASTING)
            elif not self.wallet.start_broadcasting(tx):
                self._broadcasts.discard(token)
                coro.close()
                self._logger.info('not sent: another transaction takes its coin')
                if hold_notice:
                    self.release_notice_of(txid)
                self.broadcastNotClaimed.emit(txid)
                return
            asyncio.run_coroutine_threadsafe(coro, get_asyncio_loop())
        except Exception as e:
            try:
                self.wallet.set_broadcasting(tx, broadcasting_status=None)
            except Exception as e2:
                self._logger.error(f'the mark could not be taken back: {type(e2).__name__}')
            self._broadcasts.discard(token)
            coro.close()
            self._logger.exception("could not schedule the broadcast")
            failed('', repr(e), always=False)

        # TODO: properly catch server side errors, e.g. bad-txns-inputs-missingorspent

    def save_tx(self, tx: 'PartialTransaction') -> bool:
        assert tx

        try:
            if not self.wallet.adb.add_transaction(tx):
                self.saveTxError.emit(tx.txid(), 'conflict',
                            _("Transaction could not be saved.") + "\n" + _("It conflicts with current history."))
                return False
            self.wallet.save_db()
            self.saveTxSuccess.emit(tx.txid())
            self.historyModel.initModel(True)
            return True
        except AddTransactionException as e:
            self.saveTxError.emit(tx.txid(), 'error', str(e))
            return False

    def ln_auth_rejected(self):
        self.paymentAuthRejected.emit()

    # --- Platurum (BR-616, plan v2 Р5 + check E2, E4): «Pay» of an offer page ---
    def request_offer_payment(self, offerpay) -> bool:
        """the press of «Pay» on an offer page (QEOfferPay.pay): the authentication of every payment here, then
        pay_bolt12_offer. False when it cannot be asked now (another authentication is pending on this wallet)."""
        self._offer_auth_pending = offerpay
        try:
            self.pay_bolt12_offer(offerpay)
        except Exception as e:
            self._offer_auth_pending = None
            self._logger.info(f'offer payment: authentication not asked: {type(e).__name__}')
            return False
        return True

    def offer_auth_rejected(self):
        """the authentication of an offer payment was cancelled: nothing starts, its page goes back to editing"""
        offerpay, self._offer_auth_pending = getattr(self, '_offer_auth_pending', None), None
        if offerpay is not None:
            try:
                offerpay.auth_rejected()
            except RuntimeError:
                pass  # the page is gone

    @auth_protect(message=_('Pay lightning invoice?'), reject='offer_auth_rejected')
    def pay_bolt12_offer(self, offerpay):
        """after the authentication: one OfferPayment for this press, unless a live one holds the offer (then nothing
        starts and no payment hold is noted); under the payment hold until its call returns"""
        self._offer_auth_pending = None
        try:
            session = offerpay.make_session()
        except RuntimeError:
            return  # the page is gone: nothing starts
        if session is None:
            return
        if not session.try_start():
            offerpay.refused_live()
            return
        hold, token = None, None
        try:
            hold = PaymentHold.instance()
            if hold is not None:
                token = hold.note_payment(self.wallet)
        except Exception as e:
            self._logger.warning(f'payment hold: {type(e).__name__}: {e}')

        def payment_done():
            try:
                if token is not None:
                    hold.payment_done(token)
            except Exception as e:
                self._logger.warning(f'payment hold: {type(e).__name__}: {e}')
        session.on_returned = payment_done
        try:
            asyncio.run_coroutine_threadsafe(session.run(), get_asyncio_loop())
        except BaseException as e:
            session.never_scheduled(e)  # the press ends, the registry and the hold are freed
            raise

    @auth_protect(message=_('Pay lightning invoice?'), reject='ln_auth_rejected')
    def pay_lightning_invoice(self, invoice: 'Invoice', amount_msat: int | None = None):
        # at this point, the user confirmed the payment, potentially with an override amount.
        # we save the invoice with the override amount if there was no amount defined in the invoice.
        # (this is similar to what the desktop client does)
        #
        # Note: amount_msat can be greater than the invoice-specified amount. This is validated and handled
        # in lnworker.pay_invoice()
        if amount_msat is not None:
            assert type(amount_msat) is int
            if invoice.get_amount_msat() is None:
                invoice.set_amount_msat(amount_msat)
        else:
            amount_msat = invoice.get_amount_msat()

        self.wallet.save_invoice(invoice)
        if self._invoiceModel:
            self._invoiceModel.initModel()

        # Platurum (BR-150, track hold-outgoing): the payment, confirmed in front, is a reason of the payment hold until
        # its coroutine ends and nothing is in flight (qepaymenthold.py); a failing hold never stops the payment
        hold, token = None, None
        try:
            hold = PaymentHold.instance()
            if hold is not None:
                token = hold.note_payment(self.wallet)
        except Exception as e:
            self._logger.warning(f'payment hold: {type(e).__name__}: {e}')

        def payment_done():
            try:
                if token is not None:
                    hold.payment_done(token)
            except Exception as e:
                self._logger.warning(f'payment hold: {type(e).__name__}: {e}')

        async def pay_coro():
            try:
                await self.wallet.lnworker.pay_invoice(invoice, amount_msat=amount_msat)
            except Exception as e:
                self._logger.error(f'pay_invoice failed! {e!r}')
                self.paymentFailed.emit(invoice.get_id(), str(e))
            finally:
                payment_done()

        try:
            asyncio.run_coroutine_threadsafe(pay_coro(), get_asyncio_loop())
        except BaseException:
            payment_done()  # never scheduled (check of v1, 13d)
            raise

    @pyqtSlot()
    def deleteExpiredRequests(self):
        keys = self.wallet.delete_expired_requests()
        for key in keys:
            self.requestModel.delete_invoice(key)

    @pyqtSlot(QEAmount, str, int)
    @pyqtSlot(QEAmount, str, int, bool)
    @pyqtSlot(QEAmount, str, int, bool, bool)
    @pyqtSlot(QEAmount, str, int, bool, bool, bool)
    def createRequest(self, amount: QEAmount, message: str, expiration: int, lightning: bool = False, reuse_address: bool = False):
        self.deleteExpiredRequests()
        try:
            amount = amount.satsInt
            if not lightning:
                addr = self.wallet.get_unused_address()
                if addr is None:
                    if reuse_address:
                        addr = self.wallet.get_receiving_address()
                    else:
                        msg = [
                            _('No address available.'),
                            _('All your addresses are used in pending requests.'),
                            _('To see the list, press and hold the Receive button.'),
                        ]
                        self.requestCreateError.emit(' '.join(msg))
                        return
            else:
                addr = None

            key = self.wallet.create_request(amount, message, expiration, addr)
        except InvoiceError as e:
            self.requestCreateError.emit(_('Error creating payment request') + ':\n' + str(e))
            return

        assert key is not None
        self._logger.debug(f'created request with key {key} addr {addr}')
        self.addressCoinModel.setDirty()
        self.requestModel.add_invoice(self.wallet.get_request(key))
        # Platurum (BR-157): a Lightning request holds the wallet for 10 minutes from now, wherever the user goes; noted
        # before the page opens (its post comes before the page's hold), and never in the way of the request
        note_request_for_payment_hold(self.wallet, key, self._logger)
        self.requestCreateSuccess.emit(key)

    @pyqtSlot(str)
    def deleteRequest(self, key: str):
        self._logger.debug('delete req %s' % key)
        self.wallet.delete_request(key)
        self.requestModel.delete_invoice(key)

    # Platurum (BR-193, plan lnurl-success D9', agreed zone): the snackbar «Payment succeeded» asks whether the payment
    # has a reply of its service to show — by the block's own rule (lnurl.success_action_view): {} or {kind, domain}
    @pyqtSlot(str, result='QVariantMap')
    def successActionHeader(self, key: str):
        try:
            record = self.wallet.get_lnurl_record(key)
            if not record:
                return {}
            lnworker = self.wallet.lnworker
            preimage = lnworker.get_preimage(bytes.fromhex(key)) if lnworker else None
            view = success_action_view(record, preimage)
            return {'kind': view['kind'], 'domain': view['domain']} if view else {}
        except Exception as e:
            self._logger.error(f'successActionHeader: {type(e).__name__}')
            return {}

    @pyqtSlot(str)
    def deleteInvoice(self, key: str):
        self._logger.debug('delete inv %s' % key)
        self.wallet.delete_invoice(key)
        self.invoiceModel.delete_invoice(key)

    @pyqtSlot(str, result=bool)
    def verifyPassword(self, password):
        if not self.wallet.has_password():
            return not bool(password)
        try:
            self.wallet.check_password(password)
            return True
        except InvalidPassword as e:
            return False

    @pyqtSlot(str, result=bool)
    def setPassword(self, password):
        if password == '':
            password = None

        storage = self.wallet.storage

        # HW wallet not supported yet
        if storage.is_encrypted_with_hw_device():
            return False

        current_password = self.password if self.password != '' else None

        try:
            self._logger.info('setting new password')
            self.wallet.update_password(current_password, password, encrypt_storage=True)
            # restore the invariant that all loaded wallets in qml must be unlocked:
            self.wallet.unlock(password)
            return True
        except InvalidPassword as e:
            self._logger.exception(repr(e))
            return False

    @property
    def password(self):
        return self.wallet.get_unlocked_password()

    @pyqtSlot(str)
    def importAddresses(self, addresslist):
        self.wallet.import_addresses(addresslist.split())
        if self._addressCoinModel:
            self._addressCoinModel.setDirty()
        self.dataChanged.emit()

    @pyqtSlot(str)
    def importPrivateKeys(self, keyslist):
        self.wallet.import_private_keys(keyslist.split(), self.password)
        if self._addressCoinModel:
            self._addressCoinModel.setDirty()
        self.dataChanged.emit()

    @pyqtSlot(str)
    def importChannelBackup(self, backup_str):
        try:
            self.wallet.lnworker.import_channel_backup(backup_str)
        except UserFacingException as e:
            self.importChannelBackupFailed.emit(str(e))
        except Exception as e:
            self._logger.debug(f'could not import channel backup: {repr(e)}')
            self.importChannelBackupFailed.emit(f'Failed to import backup:\n\n{str(e)}')

    @pyqtSlot(str, result=bool)
    def isValidChannelBackup(self, backup_str):
        try:
            # Platurum (BR-258): a keyed backup is checked by its shape only, so that importing it reaches the
            # refusal of a wallet that cannot open it (other words, passphrase or path; watching-only)
            body = channel_backup_body(backup_str)
            if is_keyed_channel_backup_body(body):
                return len(body) >= CHANNEL_BACKUP_KEYED_MIN_LEN
        except Exception:
            return False
        try:
            assert backup_str.startswith('channel_backup:')
            encrypted = backup_str[15:]
            xpub = self.wallet.get_fingerprint()
            decrypted = pw_decode_with_version_and_mac(encrypted, xpub)
            return True
        except Exception:
            return False

    @pyqtSlot()
    def requestShowSeed(self):
        self.retrieve_seed()

    @auth_protect(method='wallet')
    def retrieve_seed(self):
        try:
            self._seed = self.wallet.get_seed(self.password)
            self._seed_passphrase = self.wallet.keystore.get_passphrase(self.password)
            self.seedRetrieved.emit()
        except Exception:
            self._seed = ''
            self._seed_passphrase = ''

        self.dataChanged.emit()

    @pyqtSlot(str, result='QVariantList')
    def getSerializedTx(self, txid):
        tx = self.wallet.db.get_transaction(txid)
        txqr = tx.to_qr_data()
        return [str(tx), txqr[0], txqr[1]]

    @pyqtSlot(result='QVariantMap')
    def getBalancesForPiechart(self):
        p_bal = self.wallet.get_balances_for_piechart()
        return {
            'confirmed': p_bal.confirmed,
            'unconfirmed': p_bal.unconfirmed,
            'unmatured': p_bal.unmatured,
            'frozen': p_bal.frozen,
            'lightning': int(p_bal.lightning),
            'f_lightning': int(p_bal.lightning_frozen),
            'total': int(p_bal.total())
        }

    @pyqtSlot(str, result=bool)
    def isAddressMine(self, addr):
        return self.wallet.is_mine(addr)

    @pyqtSlot(str, str)
    @auth_protect(message=_("Sign message?"))
    def signMessage(self, address, message):
        try:
            sig = self.wallet.sign_message(address=address, message=message, password=self.password)
        except UserFacingException as e:
            self.signMessageError.emit(str(e))
            return
        result = base64.b64encode(sig).decode('ascii')
        self.messageSigned.emit(result)

    def determine_max(
            self, *,
            mktx: Callable[[FeePolicy], PartialTransaction],
            amount_of: Callable[[PartialTransaction], int] = None,
    ) -> Tuple[Optional[int], Optional[str]]:
        # TODO: merge with SendTab.spend_max() and move to backend wallet
        # Platurum (BR-129): amount_of = the amount the transaction carries (Send: the recipient's output, on both the
        # estimated fee and the zero-fee fallback); None = every output (tx.output_value()), as the channel dialog
        # reads it
        amount = message = None
        try:
            try:
                fee_policy = FeePolicy(self.wallet.config.FEE_POLICY)
                tx = mktx(fee_policy)
            except (NotEnoughFunds, NoDynamicFeeEstimates) as e:
                # Check if we had enough funds excluding fees,
                # if so, still provide opportunity to set lower fees.
                fee_policy = FixedFeePolicy(0)
                tx = mktx(fee_policy)
            amount = amount_of(tx) if amount_of else tx.output_value()
        except NotEnoughFunds as e:
            self._logger.debug(str(e))
            message = self.wallet.get_text_not_enough_funds_mentioning_frozen(for_amount='!')

        return amount, message
