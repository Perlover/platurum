import math
import threading
import time
from datetime import datetime
import weakref
from enum import IntEnum
from typing import Optional, Tuple, TYPE_CHECKING

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, pyqtEnum, QVariant

from electrum.i18n import _, ngettext
from electrum.gui import messages
from electrum.logging import get_logger
from electrum.lnutil import LOCAL, REMOTE
from electrum.lnchannel import ChanCloseOption, ChannelState, AbstractChannel, Channel, ChannelBackup
from electrum.util import format_short_id, format_time, age
from electrum.address_synchronizer import TX_HEIGHT_LOCAL

from electrum.gui.common_qt.util import QtEventListener, ignore_if_destroyed, qt_event_listener

from .auth import AuthMixin, auth_protect
from .qewallet import QEWallet
from .qetypes import QEAmount
from . import platurum_messages

if TYPE_CHECKING:
    from electrum.wallet import Abstract_Wallet


# --- BR-296 (track state-restore-ui, plan v2): «Close now» from the saved state — the texts, built here (the QML only
# shows them); no amount is written inside a sentence (the one figure is the amount row, a QEAmount) ---

# the codes whose row opens the dialog to show its reason although nothing can be closed (plan check v2 E3)
FROM_STATE_REASON_ONLY = ('stale', 'final', 'gap', 'conflict', 'broken', 'proven')
_BLOCKS_PER_DAY = 144


def _days(blocks: int) -> int:
    return max(1, math.ceil(int(blocks) / _BLOCKS_PER_DAY))


def from_state_reason_text(code: Optional[str], node: str, *, delivered: bool = False) -> str:
    """the one line of a refusal of «Close now» (report §9 codes; `no_network` / `history` split our own network);
    an unknown code is named, never hidden"""
    if code == 'reachable':
        if delivered:
            return _('{node} answered: the request to close the channel is delivered. While the node can be reached, '
                     'the wallet never closes the channel from the saved copy.', context='ChannelBackup').format(node=node)
        return _('{node} answers, so the wallet does not close the channel from the saved copy. Ask it to close the '
                 'channel: Request Force-close.', context='ChannelBackup').format(node=node)
    if code == 'unread':  # BR-260 (track cloud-place, plan v2 D6): a place is removed in Settings, not on the restore page
        return _('A backup file did not answer in time or cannot be read now: it may be out of reach or slow (a file in '
                 'a cloud). Check access to it and try again. A backup you no longer have can be removed: a file from '
                 'the list on the restore page, a place in Settings → Channel backup.', context='ChannelBackup')
    if code == 'attempt_old':  # a passing refusal (the retry takes over): today's text (plan v2 E5)
        return _('A backup file did not answer in time: it may be out of reach or slow (a file in a cloud). Check '
                 'access to it and try again.', context='ChannelBackup')
    texts = {
        # BR-340: `stale` is written during a payment AND by a channel that learned it is behind (BR-334) — the restoring
        # device cannot tell which, so the line names both
        'stale': lambda: _('This copy was saved while a payment was in progress, or when the wallet found that its '
                           'channel state was behind: it may be out of date, so the channel cannot be closed from it.',
                           context='ChannelBackup'),
        'final': lambda: _('The saved state of this channel must not be published. Only {node} can close the channel '
                           'now.', context='ChannelBackup'),
        'gap': lambda: _('A newer backup of this wallet has no saved state for this channel, so this copy cannot be '
                         'trusted.', context='ChannelBackup'),
        'conflict': lambda: _('Two devices with this wallet used this channel. Close it from the device that used it '
                              'last.', context='ChannelBackup'),
        'broken': lambda: _('The saved state does not match this channel and cannot be used.', context='ChannelBackup'),
        'closed': lambda: _('The channel is already being closed on the blockchain.', context='ChannelBackup'),
        'sync': lambda: _('The wallet has not read this channel from the blockchain yet. Try again when it has.',
                          context='ChannelBackup'),
        'proven': lambda: _('{node} showed that this copy is out of date: the channel cannot be closed from it.',
                            context='ChannelBackup'),
        'newer': lambda: _('A newer saved state of this channel was found while checking. Try again: the wallet then '
                           'uses the newest one.', context='ChannelBackup'),
        'published': lambda: _('The closing transaction from the saved copy already exists. Its progress is on the '
                               'channel page.', context='ChannelBackup'),
        'no_source': lambda: _('The wallet cannot read the backup file again just now, so it cannot check that this '
                               'copy is the newest. Pick the backup file again on the restore page.', context='ChannelBackup'),
        'map_not_loaded': lambda: _("The wallet's map of the Lightning network is still loading. Try again in a few "
                                    "minutes.", context='ChannelBackup'),
        'no_network': lambda: _('The wallet has no working connection to the network right now, so it cannot tell '
                                'whether {node} is silent. Try again when it is connected.', context='ChannelBackup'),
        'history': lambda: _('The wallet is still loading its history. Try again when it has finished.', context='ChannelBackup'),
        'attempt_error': lambda: _('The attempt to reach {node} failed. Try again later.', context='ChannelBackup'),
        'in_progress': lambda: _('The wallet is already checking a channel of {node}. Try again in a minute.',
                                 context='ChannelBackup'),
    }
    if code in texts:
        return texts[code]().format(node=node)
    # fix1 item 8: no raw code reaches the person (it is in the log of the run)
    return _('The channel could not be closed from the saved copy now. Try again later.', context='ChannelBackup')


def from_state_request_note(outcome) -> Optional[str]:
    """plan v2 D5′: what a run of «Close now» says about the close request of its channel — only a run that made its
    attempt; delivered only when the request itself reached the node (a handshake-only reach is OFFLINE, as the
    restore page notes it)"""
    from .qechannelrestore import REQUEST_SENT, REQUEST_OFFLINE, REQUEST_FAILED
    if outcome is None or not outcome.attempted:
        return None
    if outcome.delivered:
        return REQUEST_SENT
    if outcome.refusal == 'attempt_error':
        return REQUEST_FAILED
    return REQUEST_OFFLINE


def from_state_delay_text(blocks: int) -> str:
    n = int(blocks)
    return ngettext('in about {days} day ({n} blocks) after the closing transaction is in a block',
                    'in about {days} days ({n} blocks) after the closing transaction is in a block',
                    _days(n), context='ChannelBackup').format(days=_days(n), n=n)


def from_state_sent_text(blocks: int) -> str:
    n = int(blocks)
    return ngettext('Closing transaction sent. Your funds can be taken in about {days} day ({n} blocks) after it is '
                    'in a block.',
                    'Closing transaction sent. Your funds can be taken in about {days} days ({n} blocks) after it is '
                    'in a block.', _days(n), context='ChannelBackup').format(days=_days(n), n=n)


def from_state_progress_text(code: str, node: str, *, left: int = 0, reason: str = '') -> str:
    """the progress line of the channel page (plan v2 D7′); '' for no line"""
    if code == 'mined':
        return ngettext('Closed: the closing transaction is in a block. Your part can be taken after {n} more block; '
                        'the wallet takes it while it is open.',
                        'Closed: the closing transaction is in a block. Your part can be taken after {n} more blocks; '
                        'the wallet takes it while it is open.', int(left), context='ChannelBackup').format(n=int(left))
    texts = {
        'sent': lambda: _('The closing transaction from the saved copy is sent: waiting for a block.', context='ChannelBackup'),
        'mined_now': lambda: _('Closed: the closing transaction is in a block. Your part can be taken now; the wallet '
                               'takes it while it is open.', context='ChannelBackup'),
        'dropped': lambda: _('The closing transaction from the saved copy is not in the network now. The wallet sends '
                             'it again by itself each time it is opened or comes back to the screen.', context='ChannelBackup'),
        'not_accepted': lambda: _('The network did not accept the closing transaction: often its fee is below what the '
                                  'network takes now. The wallet sends it again by itself each time it is opened or '
                                  'comes back to the screen; this version cannot raise the fee.', context='ChannelBackup'),
        'signed': lambda: _('The closing transaction from the saved copy is signed but not sent yet. The wallet sends '
                            'it by itself the next time it is opened or comes back to the screen.', context='ChannelBackup'),
        'held': lambda: _('At the last check the wallet did not send the closing transaction again: {reason} It checks '
                          'again each time it is opened.', context='ChannelBackup'),
        'proven': lambda: _('{node} showed that this copy is out of date: the wallet will not send its closing '
                            'transaction. Sending it would give the node everything in this channel.', context='ChannelBackup'),
        'proven_seen': lambda: _('The closing transaction from the saved copy is in the network, but {node} showed that '
                                 'this copy is out of date: the node can take everything in this channel.', context='ChannelBackup'),
        'swept': lambda: _('Your part of this channel is back in this wallet.', context='ChannelBackup'),
        'taken': lambda: _('{node} took your part of this channel: the saved copy was out of date.',
                           context='ChannelBackup'),
        'withdrawn': lambda: _('The wallet no longer sends its closing transaction from the saved copy: {reason}',
                               context='ChannelBackup'),
        # BR-321: a txid kept after its entry is gone (the copy removed, a newer signature): no reason of the withdraw —
        # each one points at a step that is no longer possible; the line must stay non-empty (it keeps Broadcast and
        # Share closed: QETxDetails._refuse_saved_state)
        'withdrawn_kept': lambda: _('This closing transaction was signed from a saved copy of the channel and later '
                                    'withdrawn: the wallet does not send it, and it must not be sent.',
                                    context='ChannelBackup'),
        # BR-297 (plan v1 D4): the node's revoked commitment is confirmed — the wallet sweeps its to_local
        'justice': lambda: _('{node} published an old state of the channel. The wallet takes the funds of that state, as '
                             'the protocol allows.', context='ChannelBackup'),
        # BR-324 (track justice-tails, plan v2 D3): the node's own delayed spend of that state's to_local is confirmed —
        # no cause is claimed (closed, dust, no fee estimate, a late record, a lost fee race all leave it true)
        'justice_missed': lambda: _('{node} published an old state of the channel and took the funds of that state itself: '
                                    'the wallet did not take them in time.', context='ChannelBackup'),
    }
    if code not in texts:
        return ''
    return texts[code]().format(node=node, reason=reason)


def from_state_warning_text(saved_at: int, node: str, *, window: bool = False) -> str:
    """[close.self.warn] (design v2 §3.3/§4.3): when the copy was saved and what an out-of-date copy costs. `window`
    (BR-302 fix1, review B B4): the close window offers no wait — its text ends with how to get the choice"""
    when = time.localtime(int(saved_at))
    if window and platurum_messages.on_computer():
        return _('This copy was saved on {date} at {time}. If payments were sent or received on the old device after '
                 'that moment, or the copy had not left that device yet (for example, without the Internet), the copy is '
                 'out of date. Then, if {node} comes back before the wallet takes the funds and notices it, it takes '
                 'everything in this channel, including your part shown above. If {node} is gone for good and has no '
                 'watchtower, nobody can take them. Not sure? Choose Request Force-close instead: if {node} does not '
                 'answer, the wallet offers to wait one day or 7 days, and asks {node} again meanwhile.',
                 context='ChannelBackup').format(date=time.strftime('%Y-%m-%d', when), time=time.strftime('%H:%M', when),
                                                 node=node)
    if window:
        return _('This copy was saved on {date} at {time}. If payments were sent or received on the old phone after '
                 'that moment, or the copy had not left the phone yet (for example, without Wi-Fi), the copy is out '
                 'of date. Then, if {node} comes back before the wallet takes the funds and notices it, it takes '
                 'everything in this channel, including your part shown above. If {node} is gone for good and has no '
                 'watchtower, nobody can take them. Not sure? Choose Request Force-close instead: if {node} does not '
                 'answer, the wallet offers to wait one day or 7 days, and asks {node} again meanwhile.',
                 context='ChannelBackup').format(date=time.strftime('%Y-%m-%d', when), time=time.strftime('%H:%M', when),
                                                 node=node)
    if platurum_messages.on_computer():
        return _('This copy was saved on {date} at {time}. If payments were sent or received on the old device after '
                 'that moment, or the copy had not left that device yet (for example, without the Internet), the copy is '
                 'out of date. Then, if {node} comes back before the wallet takes the funds and notices it, it takes '
                 'everything in this channel, including your part shown above. If {node} is gone for good and has no '
                 'watchtower, nobody can take them. Not sure? Wait instead: the wallet then asks {node} again while it '
                 'is open, closes nothing while {node} answers, and closes the channel from this copy only at the deadline '
                 'you choose (one day or 7 days).', context='ChannelBackup').format(
            date=time.strftime('%Y-%m-%d', when), time=time.strftime('%H:%M', when), node=node)
    return _('This copy was saved on {date} at {time}. If payments were sent or received on the old phone after '
             'that moment, or the copy had not left the phone yet (for example, without Wi-Fi), the copy is out '
             'of date. Then, if {node} comes back before the wallet takes the funds and notices it, it takes '
             'everything in this channel, including your part shown above. If {node} is gone for good and has no '
             'watchtower, nobody can take them. Not sure? Wait instead: the wallet then asks {node} again while it '
             'is open, closes nothing while {node} answers, and closes the channel from this copy only at the deadline '
             'you choose (one day or 7 days).', context='ChannelBackup').format(
        date=time.strftime('%Y-%m-%d', when), time=time.strftime('%H:%M', when), node=node)


# --- BR-302 (track state-restore-ui-2, plan v2 D7′): the wait — the deadline line and the reasons of a deadline run ---

def deadline_reason_text(code: Optional[str], node: str, *, up_to_date: bool = True) -> str:
    """why a deadline run did not close the channel (the held line, the notification): the deadline variants of
    `newer` (F-f), `proxy` (F5), `unread` (F10), our own network split as «Close now» splits it (F11); else the reasons
    of «Close now»"""
    if code == 'newer':
        return _('A newer saved state of this channel was found in a backup file: it was used after you chose the wait. '
                 'The wallet waits: add the newest backup file or check the files on the restore page.',
                 context='ChannelBackup')
    if code == 'proxy':
        return _('A proxy is on in the network settings: it can make a working node look silent, so the wallet does not '
                 'close the channel by itself. It still asks {node} to close it. Turn the proxy off, or close the '
                 'channel yourself.', context='ChannelBackup').format(node=node)
    if code == 'unread':
        return _("A backup file — one in the list on the restore page, or this wallet's own backup place — cannot be "
                 "read now. Check access to it, or remove a backup you no longer have: a file from the list on the "
                 "restore page, a place in Settings → Channel backup; the wallet tries again each time it is opened.",
                 context='ChannelBackup')
    if code == 'our_network':
        code = 'no_network' if up_to_date else 'history'
    return from_state_reason_text(code, node)


def deadline_text(choice, auto, node: str, now: float, *, up_to_date: bool = True, proxy: bool = False) -> str:
    """the deadline line (plan v2 D7′): before the deadline / passed, not run yet / passed, the run did not close;
    '' without a choice. `proxy` (BR-318 a): a proxy is on now — the deadline run then only asks the node (lnworker
    `_ss_deadline_behind_proxy`), so the line before the deadline does not promise a closing, nor the line after it
    before the run answers (BR-437)"""
    if not choice:
        return ''
    deadline = int(choice['deadline_ts'])
    if now < deadline:
        when = age(deadline, since_date=datetime.fromtimestamp(now))
        if proxy:
            return _('A proxy is on in the network settings, so {when} ({date}) the wallet will only ask {node} to close '
                     'the channel. It closes the channel by itself only if the proxy is off by then and {node} does not '
                     'answer.', context='ChannelBackup').format(when=when, date=format_time(deadline), node=node)
        return _('We will close the channel ourselves {when} ({date}) if {node} does not answer.',
                 context='ChannelBackup').format(when=when, date=format_time(deadline), node=node)
    auto = auto or {}
    if auto.get('trigger') == 'deadline' and int(auto.get('ts') or 0) >= int(choice.get('ts') or 0) \
            and auto.get('refusal'):
        return _('The deadline has passed, but the wallet did not close the channel by itself: {reason} It tries again '
                 'each time it is opened.', context='ChannelBackup').format(
            reason=deadline_reason_text(auto['refusal'], node, up_to_date=up_to_date))
    if proxy:  # BR-437: passed, the run has not answered yet — behind a proxy it only asks the node (BR-318 a)
        return _('The deadline has passed. A proxy is on in the network settings, so at its next check the wallet will '
                 'only ask {node} to close the channel. It closes the channel by itself only if the proxy is off by then '
                 'and {node} does not answer.', context='ChannelBackup').format(node=node)
    return _('The deadline has passed: the wallet closes the channel from the saved copy at its next check, if {node} '
             'still does not answer.', context='ChannelBackup').format(node=node)


def from_state_f5_text() -> str:
    """the F5 line (BR-296, decision (b) of the coordinator): a network that blocks Lightning makes a live node silent"""
    return _('If your network blocks Lightning connections (a VPN, Tor or a firewall), a node that works looks '
             'silent to the wallet.', context='ChannelBackup')


def from_state_lowfee_text() -> str:
    return _('The fee of this copy is below the fees of today and cannot be raised: the transaction may wait '
             'long for a block.', context='ChannelBackup')


def from_state_busy_text(node: str) -> str:
    return _('Checking the copy: the wallet reads the backup files again, tries {node} once more and looks at the '
             'blockchain. This can take a few minutes.', context='ChannelBackup').format(node=node)


def from_state_broadcast_note() -> str:
    return _('It shows in the history as not sent: the wallet sends it by itself.', context='ChannelBackup')


# --- BR-297 / BR-305 (track state-justice, plan v1 D2-D4) ---

def open_often_days(local_delay: int) -> int:
    """[restore.open.often] (design v2 §3.6, plan v1 P3): d = ⌊local_delay / 144⌋ − 1 days, at least 1 — the node can
    sweep its old to_local after local_delay blocks, so the wallet must look before that"""
    return max(1, int(local_delay) // _BLOCKS_PER_DAY - 1)


def from_state_open_often_text(local_delay: int, node: str) -> str:
    n = open_often_days(local_delay)
    return ngettext('Open the wallet at least every {n} day until the channel is closed: this way it notices if {node} '
                    'publishes an old state.',
                    'Open the wallet at least every {n} days until the channel is closed: this way it notices if {node} '
                    'publishes an old state.', n, context='ChannelBackup').format(n=n, node=node)


def _cast_to_bool(b: bytes) -> bool:
    """Bitcoin's CastToBool: false for empty, all zero bytes, or zero bytes ending in 0x80 (negative zero)"""
    b = bytes(b)
    for i, x in enumerate(b):
        if x != 0:
            return not (i == len(b) - 1 and x == 0x80)
    return False


def to_local_branch(spend_tx, prevout: str, witness_script: bytes) -> Optional[str]:
    """plan v1 D2 (F1, F7): which branch of a to_local script spent `prevout` in `spend_tx` — 'revocation' (the IF branch:
    the revocation key), 'delayed' (the ELSE branch: the owner's delayed key), 'unknown' (any other witness: no valid
    spend has it, CLEANSTACK of witness v0), or None (`spend_tx` does not spend `prevout`). The input is found by its
    prevout, not by its position"""
    from electrum.transaction import TxOutpoint
    try:
        idx = spend_tx.get_input_idx_that_spent_prevout(TxOutpoint.from_str(prevout))
    except Exception:
        return None
    if idx is None:
        return None
    try:
        elements = list(spend_tx.inputs()[idx].witness_elements())
    except Exception:
        return 'unknown'
    if len(elements) != 3 or bytes(elements[2]) != bytes(witness_script):
        return 'unknown'
    return 'revocation' if _cast_to_bool(elements[1]) else 'delayed'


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
    # BR-296 (plan v2 D3′): «Close now» from the saved state — its row, facts, reason and the progress on the page;
    # emitted on every channelChanged too
    fromStateChanged = pyqtSignal()
    # BR-302 (plan v2 D5 b): a close request the node did not answer, and the channel has a saved state — the dialog opens
    # the sheet of the three choices (channel id hex, the wall time the request started)
    savedStateOffered = pyqtSignal(str, float, arguments=['cid', 'since'])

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
        # the wallet whose balanceChanged this object re-emits (_follow_wallet)
        self._followed = None  # type: Optional[QEWallet]

        # BR-296 (plan v2 D3′): the core's check (it builds the commitment) is rebuilt only after a dirty mark; the live
        # part (our network, the history, the reach) is cheap and recomputed after a mark or by refreshFromState()
        self._fs_dirty = True
        self._fs_check = None
        self._fs_live_dirty = True
        self._fs_live = None  # type: Optional[str]
        self._fs_amount = QEAmount()
        self._fs_run = 0
        self._fs_seen_txid = None  # type: Optional[str]
        self._fs_done_text = ''
        self._fs_to_local_prevout = {}  # our commitment's txid -> (its to_local prevout, witness script); ('', b''): none
        self._fs_justice = None  # BR-297 (plan v1 D4): (ctx txid, prevout, witness script) of the node's revoked ctx
        self._fs_justice_seen = {}  # ctx txid -> (prevout, witness script): a positive answer, kept past the REDEEMED removal

        self.channelChanged.connect(self.walletStatusChanged)
        self.channelChanged.connect(self.backupRequestChanged)  # BR-302: a reach (its 'channel' event) outdates «offline»
        self.channelChanged.connect(self._fs_mark)
        self._fsPoke.connect(self._fs_mark)
        self.register_callbacks()
        self.undo_when_gone()

    @qt_event_listener
    def on_event_channel(self, wallet: 'Abstract_Wallet', channel: 'AbstractChannel'):
        # Platurum (BR-179): a page without a wallet (not set yet, or let go) has no channel of that wallet to refresh.
        # (the event may come after the wallet was let go: it is delivered on the GUI thread, qt_event_listener)
        qw = self._wallet
        if qw is None:
            return
        if wallet == qw.wallet and self._channelid == channel.channel_id.hex():
            self.channelChanged.emit()

    # BR-296 (plan v2 D3′, F6 a): the history flag the core reads (wallet._up_to_date) is assigned after the adb's
    # event, before wallet_updated — both mark the snapshot; the mark itself is delivered on the GUI thread (_fsPoke)
    _fsPoke = pyqtSignal()

    @qt_event_listener
    def on_event_adb_set_up_to_date(self, adb):
        qw = self._wallet
        if qw is None or self._channelid is None:
            return
        if adb is getattr(qw.wallet, 'adb', None):
            self._fsPoke.emit()

    @qt_event_listener
    def on_event_wallet_updated(self, wallet):
        qw = self._wallet
        if qw is None or self._channelid is None:
            return
        if wallet == qw.wallet:
            self._fsPoke.emit()

    @qt_event_listener
    def on_event_saved_state(self, wallet, channel_id, outcome):
        """fix1 item 7 (review A nit): a deadline / retry run of the core changed the entry"""
        qw = self._wallet
        if qw is None or self._channelid is None:
            return
        if wallet == qw.wallet and bytes(channel_id).hex() == self._channelid:
            self._fsPoke.emit()

    @pyqtSlot()
    def _fs_mark(self):
        """a dirty mark (GUI thread): the check is rebuilt and the live part recomputed at the next read"""
        self._fs_dirty = True
        self._fs_live_dirty = True
        self.fromStateChanged.emit()

    def on_destroy(self):
        self.unregister_callbacks()  # (the signals of the followed wallet: Qt drops them with this object)

    def _follow_wallet(self, wallet: Optional[QEWallet]):
        """re-emit the wallet's balanceChanged as walletStatusChanged (BR-163); the former wallet let go (it may be
        gone already: its C++ object deleted)"""
        old = getattr(self, '_followed', None)
        if old is not None:
            try:
                old.balanceChanged.disconnect(self.walletStatusChanged)
            except (TypeError, RuntimeError):
                pass
            try:
                old.balanceChanged.disconnect(self._fs_mark)
            except (TypeError, RuntimeError):
                pass
        self._followed = None
        if wallet is not None:
            try:
                wallet.balanceChanged.connect(self.walletStatusChanged)
                wallet.balanceChanged.connect(self._fs_mark)  # BR-296 (plan v2 D3′): a mark for the snapshot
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

    @pyqtProperty(bool, notify=fromStateChanged)
    def canClose(self) -> bool:
        # BR-296 (brief acceptance 2): «Close now» from the saved state is a way to close too
        return self.canCoopClose or self.canLocalForceClose or self.canRequestForceClose or self.canCloseFromState

    # --- BR-296 (plan v2 D3′–D7′): «Close now» from the saved state ---

    def _fs_read_check(self):
        """the core's local guards (GUI thread; the core builds the unsigned commitment here) or None: not an imported
        backup of this wallet"""
        ch, qw = self._channel, self._wallet
        if ch is None or qw is None or not ch.is_backup() or not getattr(ch, 'is_imported', False):
            return None
        try:
            return qw.wallet.lnworker.check_close_from_saved_state(ch.channel_id)
        except Exception as e:
            self._logger.info(f'saved state: the check failed: {type(e).__name__}')
            return None

    def _fs_check_now(self):
        if self._fs_dirty or self._fs_check is None:
            self._fs_dirty = False  # cleared BEFORE the rebuild: a mark set meanwhile rebuilds once more (F6 d)
            self._fs_check = self._fs_read_check()
            check = self._fs_check
            to_local = check.to_local_sat if check is not None and check.to_local_sat is not None else 0
            self._fs_amount.copyFrom(QEAmount(amount_sat=int(to_local)))
            pub = check.published if check is not None else None
            if pub and pub.get('state') in ('signed', 'sent', 'not_accepted'):
                self._fs_seen_txid = pub.get('txid')  # the entry is popped with the backup at REDEEMED (swept)
            self._fs_justice = self._fs_read_justice(pub.get('txid') if pub else None)
        return self._fs_check

    def _fs_read_justice(self, ours: Optional[str]):
        """BR-297 (plan v1 D4 + check E2): (txid, prevout, witness script) when the funding's spender — not our published
        commitment — is a commitment of the node that the saved state shows revoked; else None. Only the core's
        ChannelBackup.revoked_ctx_sweep (it builds, never signs), wrapped: an error means no line. A positive answer is
        remembered per txid (the entry goes with the backup at REDEEMED)"""
        ch, qw = self._channel, self._wallet
        if ch is None or qw is None or not ch.is_backup() or not getattr(ch, 'is_imported', False):
            return None
        try:
            adb = qw.wallet.adb
            spender = adb.get_spender(ch.funding_outpoint.to_str())
            if not spender or spender == ours:
                return None
            if spender in self._fs_justice_seen:
                return (spender,) + self._fs_justice_seen[spender]
            ctx = adb.db.get_transaction(spender)
            if ctx is None:
                return None
            found = ch.revoked_ctx_sweep(ctx)
        except Exception as e:
            self._logger.info(f'saved state: no justice info: {type(e).__name__}')
            return None
        if found is None:
            return None
        prevout, info = found
        self._fs_justice_seen[spender] = (prevout, bytes(info.txin.witness_script))
        return (spender,) + self._fs_justice_seen[spender]

    def _fs_read_live(self) -> Optional[str]:
        """our own network in the core's order (our_network_refusal: connection and tip, history, paused peers), then the
        reach of the node: 'no_network' | 'history' | 'reachable' | None"""
        lw = self._wallet.wallet.lnworker
        try:
            network = lw.network
            if network is None or not network.is_connected() or network.blockchain().is_tip_stale():
                return 'no_network'
            if not self._wallet.wallet.is_up_to_date():
                return 'history'
            if lw.lnpeermgr.paused or lw.our_network_refusal() is not None:
                return 'no_network'
            node = bytes(self._channel.node_id)
            peer = lw.lnpeermgr.get_peer_by_pubkey(node)
            if (peer is not None and peer.is_initialized()) or \
                    lw.node_reached_since(node, time.time() - lw.SAVED_STATE_REACH_WINDOW):
                return 'reachable'
        except Exception as e:
            self._logger.info(f'saved state: the live check failed: {type(e).__name__}')
            return 'no_network'
        return None

    def _fs_live_now(self) -> Optional[str]:
        if self._fs_live_dirty:
            self._fs_live_dirty = False
            self._fs_live = self._fs_read_live()
        return self._fs_live

    def _fs_row(self) -> Tuple[str, Optional[str]]:
        """(row, reason code): hidden | published | refused | waiting | live (plan v1 D4 + v2 D4′)"""
        check = self._fs_check_now()
        if check is None or check.refusal in ('not_backup', 'none'):
            return 'hidden', None
        if check.refusal == 'published':
            return 'published', 'published'
        if check.refusal is not None:
            return 'refused', check.refusal
        live = self._fs_live_now()
        if live is not None:
            return 'waiting', live
        return 'live', None

    def _node_name(self) -> str:
        node_id = self._channel.node_id
        try:
            alias = self._wallet.wallet.lnworker.lnpeermgr.get_node_alias(node_id)
        except Exception:
            alias = None
        return alias or node_id.hex()[:16]

    @pyqtSlot()
    def refreshFromState(self):
        """the dialog's timer while the row waits (R3–R5): the live part again; a change is announced"""
        if self._channel is None or self._wallet is None:
            return
        before = self._fs_live
        self._fs_live_dirty = True
        if self._fs_live_now() != before:
            self.fromStateChanged.emit()

    @pyqtProperty(bool, notify=fromStateChanged)
    def fromStateShown(self) -> bool:
        return self._fs_row()[0] != 'hidden'

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateRow(self) -> str:
        return self._fs_row()[0]

    @pyqtProperty(bool, notify=fromStateChanged)
    def canCloseFromState(self) -> bool:
        """the core's local guards pass (= ChannelBackup.can_close_from_saved_state())"""
        check = self._fs_check_now()
        return check is not None and check.refusal is None

    @pyqtProperty(bool, notify=fromStateChanged)
    def closeShown(self) -> bool:
        """the page's «Close channel»: a way to close, or a saved state whose reason the dialog shows (E3)"""
        if self.canClose:
            return True
        row, code = self._fs_row()
        return row == 'refused' and code in FROM_STATE_REASON_ONLY

    @pyqtProperty(bool, notify=fromStateChanged)
    def fromStateLive(self) -> bool:
        return self._fs_row()[0] == 'live' and not self._is_closing

    @pyqtProperty(bool, notify=fromStateChanged)
    def fromStateWaiting(self) -> bool:
        return self._fs_row()[0] == 'waiting'

    @pyqtProperty(bool, notify=fromStateChanged)
    def fromStateFacts(self) -> bool:
        """the copy's facts, the warning and the ack: only for a clean winner the core would take (R3–R6)"""
        return self._fs_row()[0] in ('waiting', 'live')

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateReason(self) -> str:
        row, code = self._fs_row()
        if row in ('hidden', 'live'):
            return ''
        return from_state_reason_text(code, self._node_name())

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateSaved(self) -> str:
        check = self._fs_check_now()
        return format_time(check.saved_at) if check is not None and check.saved_at else ''

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateNumber(self) -> str:
        check = self._fs_check_now()
        return str(check.ctn) if check is not None and check.ctn is not None else ''

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateDelay(self) -> str:
        check = self._fs_check_now()
        return from_state_delay_text(check.remote_delay) if check is not None and check.remote_delay else ''

    @pyqtProperty(QEAmount, notify=fromStateChanged)
    def fromStateAmount(self) -> QEAmount:
        self._fs_check_now()
        return self._fs_amount

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateLowFee(self) -> str:
        """[close.self.lowfee] (plan v2 D10, E6): the commitment's fee rate below the network's estimate for the
        Lightning low target — independent of the person's own fee setting; no estimate → no line"""
        check = self._fs_check_now()
        if check is None or check.feerate is None or not self.fromStateFacts:
            return ''
        try:
            from electrum.fee_policy import FEE_LN_LOW_ETA_TARGET
            network = self._wallet.wallet.network
            estimate = network.fee_estimates.eta_target_to_fee(FEE_LN_LOW_ETA_TARGET) if network else None
        except Exception:
            estimate = None
        if estimate is None or int(check.feerate) >= int(estimate):
            return ''
        return from_state_lowfee_text()

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateWarning(self) -> str:
        check = self._fs_check_now()
        if check is None or not check.saved_at:
            return ''
        return from_state_warning_text(check.saved_at, self._node_name(), window=True)  # the close window (fix1 B4)

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateF5(self) -> str:
        return from_state_f5_text()

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateBusyText(self) -> str:
        if self._channel is None:
            return ''
        return from_state_busy_text(self._node_name())

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateDoneText(self) -> str:
        return self._fs_done_text

    # --- BR-302 (plan v2 D7′): the deadline line of the page ---
    _now = staticmethod(time.time)  # a seam for the cells (the line's «in about N h»)

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateDeadline(self) -> str:
        check = self._fs_check_now()
        if check is None or not check.choice or self._wallet is None:
            return ''
        # fix1 (review B B7): a channel already closing on chain (the node's own close) waits for nothing — as the
        # restore row, only an open (FUNDED) backup shows the line
        if check.refusal == 'closed' or self._channel.get_state() != ChannelState.FUNDED:
            return ''
        try:
            up_to_date = self._wallet.wallet.is_up_to_date()
        except Exception:
            up_to_date = False
        try:  # BR-318 (a): behind a proxy the deadline run only asks the node
            proxy = bool(self._wallet.wallet.lnworker._ss_proxy_on())
        except Exception:
            proxy = False
        return deadline_text(check.choice, check.auto, self._node_name(), self._now(), up_to_date=up_to_date,
                             proxy=proxy)

    @pyqtSlot()
    def refreshDeadline(self):
        """the page's 60 s timer while the line shows: the time moves, nothing is rebuilt"""
        self.fromStateChanged.emit()

    @pyqtSlot()
    def cancelSavedStateChoice(self):
        """«Do not close by itself» (plan v2 D7′): no authentication — it removes an automatic publish, moves no money,
        and is undone by choosing again; the core's 'channel' event refreshes every surface"""
        if self._channel is None or self._wallet is None:
            return
        self._wallet.wallet.lnworker.cancel_saved_state_choice(self._channel.channel_id)
        self._fs_mark()

    _FS_REVOKED = ('stale', 'final', 'newer', 'proven')  # withdraw reasons that say our commitment is revoked
    _FS_FRESH_SEND = 60  # s: a send this recent is `sent` while the server has not reported it (fix1 D-B6)

    def _fs_to_local(self, txid: str) -> Tuple[Optional[str], bool]:
        """fix1 F-A2 + BR-305 (plan v1 D2, D3): who spent our commitment's to_local, and whether that spend is confirmed —
        (None, False): unspent or not known; 'ours': the delayed branch (our delayed key: only our seed has it, whatever
        address it pays); 'foreign': the revocation branch (the node's key, after we revealed the secret) or a witness of
        no known shape. The prevout and its script come from the core's own sweep info of the commitment (cached)"""
        adb = self._wallet.wallet.adb
        cached = self._fs_to_local_prevout.get(txid)
        if cached is None:
            ctx = adb.db.get_transaction(txid)
            if ctx is None:
                return None, False
            try:
                infos = self._channel.create_sweeptxs_for_our_ctx(ctx) or {}
            except Exception as e:
                self._logger.info(f'saved state: no sweep info of our commitment: {type(e).__name__}')
                infos = {}
            found = next(((k, v) for k, v in infos.items() if v is not None and v.name == 'our_ctx_to_local'), None)
            cached = (found[0], bytes(found[1].txin.witness_script)) if found else ('', b'')
            self._fs_to_local_prevout[txid] = cached
        prevout, script = cached
        if not prevout:
            return None, False
        spender = adb.get_spender(prevout)
        tx = adb.db.get_transaction(spender) if spender else None
        if tx is None:
            return None, False
        branch = to_local_branch(tx, prevout, script)
        if branch is None:
            return None, False
        return ('ours' if branch == 'delayed' else 'foreign'), adb.get_tx_height(spender).conf > 0

    def _fs_justice_code(self) -> Optional[str]:
        """BR-297 (plan v1 D4, P4): 'justice' once the node's revoked ctx is confirmed; BR-324 (plan v2 D3): 'justice_missed'
        when the node's own delayed spend of its old to_local is confirmed («takes» would be false); None: no revoked ctx of
        the node"""
        j = self._fs_justice
        if j is None:
            return None
        adb = self._wallet.wallet.adb
        txid, prevout, script = j
        if adb.get_tx_height(txid).conf <= 0:
            return None
        spender = adb.get_spender(prevout)
        tx = adb.db.get_transaction(spender) if spender else None
        if tx is not None and to_local_branch(tx, prevout, script) == 'delayed' and adb.get_tx_height(spender).conf > 0:
            return 'justice_missed'
        return 'justice'

    def _fs_progress(self) -> Tuple[str, int, str, bool]:
        """(code, blocks left, reason text, Broadcast note) of the page's progress line (plan v2 D7′ + E1, E7)"""
        check = self._fs_check_now()
        ch = self._channel
        if ch is None or self._wallet is None:
            return '', 0, '', False
        pub = check.published if check is not None else None
        justice = self._fs_justice_code()
        if justice is not None:
            return justice, 0, '', False  # BR-297: the node's revoked commitment closed the channel
        if not pub:
            closing = ch.get_closing_height() if ch.is_backup() else None
            if self._fs_seen_txid and ch.get_state() == ChannelState.REDEEMED and closing \
                    and closing[0] == self._fs_seen_txid:
                # fix1 F-A2: REDEEMED only means «nothing left to watch» — who spent our to_local says where it went;
                # BR-305 (plan v1 D3): only a confirmed spend is reported
                who, confirmed = self._fs_to_local(self._fs_seen_txid)
                if who == 'ours' and confirmed:
                    return 'swept', 0, '', False
                if who == 'foreign' and confirmed:
                    return 'taken', 0, '', False
            return '', 0, '', False
        adb = self._wallet.wallet.adb
        txid, state = pub.get('txid'), pub.get('state')
        proven = check.refusal == 'proven'
        spender = adb.get_spender(ch.funding_outpoint.to_str())
        if spender is not None and spender == txid:
            # fix1 F-A2: no promise of funds a foreign tx took, nor of a commitment the core withdrew as revoked;
            # BR-305 (plan v1 D3): «came back» / «took» only once the spender is confirmed; before it, the node's
            # revocation spend proves it holds the secret (proven_seen), ours falls through to the lines below
            who, confirmed = self._fs_to_local(txid)
            if who == 'foreign':
                return ('taken' if confirmed else 'proven_seen'), 0, '', False
            if who == 'ours' and confirmed:
                return 'swept', 0, '', False
            if proven:
                return 'proven_seen', 0, '', False
            if state == 'withdrawn' and pub.get('reason') in self._FS_REVOKED:
                return 'withdrawn', 0, from_state_reason_text(pub.get('reason'), self._node_name()), False
            conf = adb.get_tx_height(txid).conf
            if conf > 0:
                left = max(0, int(check.remote_delay or 0) - int(conf))
                return ('mined' if left else 'mined_now'), left, '', False
            return 'sent', 0, '', False
        if spender is not None:
            return '', 0, '', False  # another tx closed the channel: not ours to report
        local = adb.db.get_transaction(txid) is not None and adb.get_tx_height(txid).height() == TX_HEIGHT_LOCAL
        if state in ('signed', 'sent', 'not_accepted'):
            if proven:
                return 'proven', 0, '', False
            auto = check.auto or {}
            if auto.get('refusal') and auto['refusal'] != 'not_accepted' \
                    and int(auto.get('ts') or 0) > int(pub.get('last_ts') or 0):
                return 'held', 0, from_state_reason_text(auto['refusal'], self._node_name()), local
            if state == 'sent' and time.time() - int(pub.get('last_ts') or 0) < self._FS_FRESH_SEND:
                return 'sent', 0, '', False  # fix1 D-B6: just sent, the server has not reported it yet
            return ('dropped' if state == 'sent' else state), 0, '', local
        if state == 'withdrawn':
            return 'withdrawn', 0, from_state_reason_text(pub.get('reason'), self._node_name()), False
        return '', 0, '', False

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateProgress(self) -> str:
        return self._fs_progress()[0]

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateProgressText(self) -> str:
        code, left, reason, _note = self._fs_progress()
        return from_state_progress_text(code, self._node_name(), left=left, reason=reason) if code else ''

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateBroadcastNote(self) -> str:
        return from_state_broadcast_note() if self._fs_progress()[3] else ''

    @pyqtProperty(str, notify=fromStateChanged)
    def fromStateOpenOften(self) -> str:
        """BR-297 [restore.open.often] (plan v1 D4, P3): an imported backup whose entry holds a saved state, not closed
        yet — the wallet notices an old state of the node only while it is open; d from OUR local_delay (the delay of
        the node's to_local), never remote_delay"""
        ch, qw = self._channel, self._wallet
        if ch is None or qw is None or not ch.is_backup() or not getattr(ch, 'is_imported', False):
            return ''
        if ch.get_state() >= ChannelState.CLOSED:
            return ''
        try:
            summary = qw.wallet.lnworker.saved_state_summary(ch.channel_id)
        except Exception as e:
            self._logger.info(f'saved state: no summary: {type(e).__name__}')
            return ''
        if not summary or not summary.get('records'):
            return ''
        return from_state_open_often_text(int(ch.cb.local_delay), self._node_name())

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
        # BR-302 (frames R2-F4; fix1 B9: one rule with the restore rows): «offline» only while the node has not answered
        from .qechannelrestore import request_state_now
        lw = getattr(self._wallet.wallet, 'lnworker', None) if self._wallet is not None else None
        return request_state_now(lw, self._wallet_path(), self._channel.channel_id, self._channel.node_id)

    @pyqtProperty(str, notify=backupRequestChanged)
    def backupOfflineText(self):
        return self._offline_text()

    @pyqtSlot(str, str)
    def _on_request_noted(self, path, cid_hex):
        if self._channel is None or self._wallet is None or not self.isBackup:
            return
        if cid_hex == self._channel.channel_id.hex() and path == (self._wallet_path() or ''):
            self.backupRequestChanged.emit()
            # BR-296 (plan check v2 E8): a request of another surface may have recorded a proof (no core event)
            self._fs_mark()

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
        if closetype == 'from_state':
            if self._is_closing:  # one run at a time: a second press while it lasts does nothing (plan v2 D6′)
                return
            self.do_close_from_state()
            return
        self.do_close_channel(closetype)

    @auth_protect(method='wallet', message=_('Close the channel from the saved copy?', context='ChannelBackup'))
    def do_close_from_state(self):
        """BR-296 (plan v2 D6′): «Close now» — the ONE core function with trigger 'person'. isClosing and the run's
        number are set here, on the GUI thread; the thread notes the request (D5′) and hands the outcome back through
        the relay, which delivers it only to an object that still lives"""
        if self._is_closing or self._channel is None or self._wallet is None:
            return
        from .qechannelrestore import note_request, relay
        cid = self._channel.channel_id
        lw = self._wallet.wallet.lnworker
        network = self._wallet.wallet.network
        path = self._wallet_path()
        self._is_closing = True
        self._fs_run += 1
        run = self._fs_run
        self.isClosingChanged.emit()
        self.fromStateChanged.emit()
        ref = weakref.ref(self)
        logger = self._logger

        def work():
            try:
                outcome = network.run_from_another_thread(lw.close_channel_from_saved_state(cid, trigger='person'))
            except Exception as e:
                logger.info(f'saved state: «Close now» failed: {type(e).__name__}')
                outcome = None
            note = from_state_request_note(outcome)
            if note:
                note_request(path, cid, note)
            relay().deliver.emit(ref, '_from_state_done', (run, outcome))

        threading.Thread(target=work, name='close-from-state', daemon=True).start()

    def _from_state_done(self, run: int, outcome) -> None:
        """GUI thread (the relay): the outcome of the run that set isClosing; an older run's outcome is ignored"""
        if run != self._fs_run:
            return
        if self._wallet is None or self._channel is None:  # fix1 item 7 (review B nit): let go meanwhile
            self._is_closing = False
            self.isClosingChanged.emit()  # fix2 (review B nit): QML bound to isClosing hears it
            return
        self._is_closing = False
        self._fs_dirty = True
        self._fs_live_dirty = True
        self.isClosingChanged.emit()
        self.fromStateChanged.emit()
        self.backupRequestChanged.emit()
        node = self._node_name() if self._channel is not None else ''
        if outcome is None:
            self.channelCloseFailed.emit(from_state_reason_text('error', node))
            return
        if outcome.published:
            check = self._fs_check_now()
            self._fs_done_text = from_state_sent_text(check.remote_delay if check is not None and check.remote_delay
                                                      else self.toSelfDelay)
            self.fromStateChanged.emit()
            self.channelCloseSuccess.emit()
            return
        if outcome.state in ('signed', 'not_accepted'):
            self._fs_done_text = from_state_progress_text(outcome.state, node)
            self.fromStateChanged.emit()
            self.channelCloseSuccess.emit()
            return
        code = outcome.refusal
        if code == 'our_network':
            code = 'history' if not self._wallet.wallet.is_up_to_date() else 'no_network'
        self.channelCloseFailed.emit(from_state_reason_text(code, node, delivered=outcome.delivered))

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
        from .qechannelrestore import note_request, relay, REQUEST_SENT, REQUEST_OFFLINE, REQUEST_FAILED
        is_backup = self.isBackup
        path = self._wallet_path()
        ref = weakref.ref(self)

        def do_close():
            since = time.time()  # BR-302 (plan v2 D5 b): the node must not have answered since the request started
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
                # BR-302 (plan v2 D5 b): the rest on the GUI thread, only to an object that still lives
                relay().deliver.emit(ref, '_offline_done', (since,))
            except Exception as e:
                self._logger.exception("Could not close channel: " + repr(e))
                if is_backup and closetype == 'remote_force':
                    note_request(path, channel_id, REQUEST_FAILED)
                handle_result(False, _('Could not close channel: ') + str(e))  # never repr(e) to a person

        threading.Thread(target=do_close, daemon=True).start()

    def _offline_done(self, since: float) -> None:
        """BR-302 (plan v2 D5 b), GUI thread: the request was not answered — the failure, and the three choices when the
        channel has a saved state (the offer decides what the sheet shows)"""
        self._is_closing = False
        self.isClosingChanged.emit()
        self.backupRequestChanged.emit()
        if self._channel is None or self._wallet is None:
            return
        self.channelCloseFailed.emit(self._offline_text())
        if not self.isBackup:
            return
        from .qechannelrestore import saved_state_offer
        try:
            offer = saved_state_offer(self._wallet.wallet.lnworker, [self._channel.channel_id], since)
        except Exception as e:
            self._logger.info(f'saved state: the offer failed: {type(e).__name__}')
            return
        if offer['rows']:
            self.savedStateOffered.emit(self._channel.channel_id.hex(), float(since))

    @pyqtSlot(result=bool)
    def deleteChannel(self) -> bool:
        """True: deleted. BR-333: the rule may have turned since the menu offered «Delete channel» (the chain moved: our
        commitment from the saved state published, the node's revoked one leaving a to_local to take — BR-270, BR-322),
        and both removers assert it: it is asked again here, and a refusal deletes nothing, raises nothing and returns
        False; channelChanged re-reads the page (canDelete hides the menu item, the progress line says why)"""
        if self._channel is None or self._wallet is None:
            return False
        if not self._channel.can_be_deleted():
            self._logger.info('delete refused: the channel can no longer be deleted')
            self.channelChanged.emit()
            return False
        if self.isBackup:
            self._wallet.wallet.lnworker.remove_channel_backup(self._channel.channel_id)
        else:
            self._wallet.wallet.lnworker.remove_channel(self._channel.channel_id)
        return True

    @pyqtSlot(result=str)
    def channelBackup(self):
        return self._wallet.wallet.lnworker.export_channel_backup(self._channel.channel_id)
