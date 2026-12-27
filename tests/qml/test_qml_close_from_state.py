"""Platurum, track state-restore-ui (BR-296 slice 1), plan v2 + edits E1–E8 of the plan check v2: «Close now» from the
saved state — the window's object (QEChannelDetails) and the transaction page's gate (QETxDetails), on the REAL core.

Behaviour, real objects: the new phone B of tests/test_channel_state_restore._Restore (the core's LNWallet over an
Electrum wallet, a restored backup of a real channel with a clean saved state), QEWallet over it, QEChannelDetails (the
page's and the dialog's — the same class), QETxDetails. Replaced, and only that (as in _Restore): the funding output in
B's history, the request to the node (off: ChannelBackupPeerUnreachable; on: a reach as the peer manager counts it), the
broadcast (a recorder), network.is_connected; here also the node's alias (a literal name), the network's
run_from_another_thread (the coroutine goes to the cell's own loop, as the app's network thread does) and, where a cell
says so, the core function itself (a stub returning an outcome typed by hand, or a slow one the cell releases).
Expected values: the English texts typed by hand from the plan's key list (§2), states and codes of the plan's tables
(D4, D5′, D7′), counters, the channel's own parameters (its to_self_delay), A's own force_close_tx().
The QML scenes of the dialog are in test_qml_close_from_state_scene.py.
"""
import asyncio
import dataclasses
import time
import unittest
from unittest import mock

from PyQt6.QtCore import QCoreApplication

from electrum.lnchannel import ChannelState
from electrum.lnutil import LOCAL, REMOTE
from electrum.lnworker import SavedStateOutcome, SavedStateReading, ChannelBackupSource, ChannelBackupPeerUnreachable
from electrum.util import TxMinedInfo
from electrum.address_synchronizer import TX_HEIGHT_LOCAL
from electrum.transaction import Transaction
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml.qewallet import QEWallet
from electrum.gui.qml.qechanneldetails import QEChannelDetails, from_state_reason_text
from electrum.gui.qml.qetxdetails import QETxDetails

from .. import test_channel_state_restore as _core
from ..test_channel_state_restore import _Restore
from .qt_util import create_qcoreapplication, delete_qobject

NODE = 'Kestrel'

T_REACHABLE_DELIVERED = ('Kestrel answered: the request to close the channel is delivered. While the node can be '
                         'reached, the wallet never closes the channel from the saved copy.')
T_REACHABLE = ('Kestrel answers, so the wallet does not close the channel from the saved copy. Ask it to close the '
               'channel: Request Force-close.')
# BR-340 (track backup-texts-batch): `stale` names both cases the restoring device cannot tell apart
T_STALE = ('This copy was saved while a payment was in progress, or when the wallet found that its channel state was '
           'behind: it may be out of date, so the channel cannot be closed from it.')
T_FINAL = 'The saved state of this channel must not be published. Only Kestrel can close the channel now.'
T_GAP = 'A newer backup of this wallet has no saved state for this channel, so this copy cannot be trusted.'
T_CONFLICT = 'Two devices with this wallet used this channel. Close it from the device that used it last.'
T_BROKEN = 'The saved state does not match this channel and cannot be used.'
T_CLOSED = 'The channel is already being closed on the blockchain.'
T_SYNC = 'The wallet has not read this channel from the blockchain yet. Try again when it has.'
T_PROVEN = 'Kestrel showed that this copy is out of date: the channel cannot be closed from it.'
# BR-260 (track cloud-place, plan v2 D6 / E5): `unread` names the two exits (the restore list, Settings); `attempt_old` keeps the
# text `unread` had before
T_UNREAD = ('A backup file did not answer in time or cannot be read now: it may be out of reach or slow (a file in a cloud). '
            'Check access to it and try again. A backup you no longer have can be removed: a file from the list on the '
            'restore page, a place in Settings → Channel backup.')
T_ATTEMPT_OLD = ('A backup file did not answer in time: it may be out of reach or slow (a file in a cloud). Check access to '
                 'it and try again.')
T_NEWER = ('A newer saved state of this channel was found while checking. Try again: the wallet then uses the newest '
           'one.')
T_PUBLISHED = 'The closing transaction from the saved copy already exists. Its progress is on the channel page.'
T_NO_SOURCE = ('The wallet cannot read the backup file again just now, so it cannot check that this copy is the '
               'newest. Pick the backup file again on the restore page.')
T_MAP = "The wallet's map of the Lightning network is still loading. Try again in a few minutes."
T_NO_NETWORK = ('The wallet has no working connection to the network right now, so it cannot tell whether Kestrel is '
                'silent. Try again when it is connected.')
T_HISTORY = 'The wallet is still loading its history. Try again when it has finished.'
T_ATTEMPT_ERROR = 'The attempt to reach Kestrel failed. Try again later.'
T_IN_PROGRESS = 'The wallet is already checking a channel of Kestrel. Try again in a minute.'


def T_UNKNOWN(code):
    return 'The channel could not be closed from the saved copy now. Try again later.'  # fix1 item 8: no raw code


P_SENT = 'The closing transaction from the saved copy is sent: waiting for a block.'
P_DROPPED = ('The closing transaction from the saved copy is not in the network now. The wallet sends it again by '
             'itself each time it is opened or comes back to the screen.')
P_NOT_ACCEPTED = ('The network did not accept the closing transaction: often its fee is below what the network takes '
                  'now. The wallet sends it again by itself each time it is opened or comes back to the screen; this '
                  'version cannot raise the fee.')
P_SIGNED = ('The closing transaction from the saved copy is signed but not sent yet. The wallet sends it by itself the '
            'next time it is opened or comes back to the screen.')
P_PROVEN = ('Kestrel showed that this copy is out of date: the wallet will not send its closing transaction. Sending '
            'it would give the node everything in this channel.')
P_PROVEN_SEEN = ('The closing transaction from the saved copy is in the network, but Kestrel showed that this copy is '
                 'out of date: the node can take everything in this channel.')
P_SWEPT = 'Your part of this channel is back in this wallet.'
NOTE = 'It shows in the history as not sent: the wallet sends it by itself.'
P_WITHDRAWN = 'The wallet no longer sends its closing transaction from the saved copy: '
# BR-321 (track backup-texts-batch): the line of a txid kept in the floor — no reason of the withdraw
P_KEPT = ('This closing transaction was signed from a saved copy of the channel and later withdrawn: the wallet does not '
          'send it, and it must not be sent.')
P_TAKEN = 'Kestrel took your part of this channel: the saved copy was out of date.'
TX_LINE = 'This is the closing transaction of a channel from its saved copy: the wallet sends it by itself.'


def P_MINED(n):
    return (f'Closed: the closing transaction is in a block. Your part can be taken after {n} more '
            f'{"block" if n == 1 else "blocks"}; the wallet takes it while it is open.')


class _Window(_Restore):
    """B with a restored backup holding a clean saved state, and the window's objects over it"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        crm._requests.clear()
        self.addCleanup(crm._requests.clear)

    async def until(self, cond, timeout=15.0):
        """a hang guard (the assertions are made on the state afterwards)"""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            if cond():
                return True
            await asyncio.sleep(0.02)
        QCoreApplication.processEvents()
        return cond()

    def restored(self, *, kind='clean', payments=1, state=ChannelState.FUNDED, node_ctx=False, static=None,
                 records=True):
        """`node_ctx` (BR-297): the node's commitment after `payments` is kept (`self.old_ctx`), one more payment revokes
        it, the node's latest is `self.latest_ctx`; `static`: a change of A's static backup before the import (its
        delays); `records`: False — a package without a saved state"""
        a, mine, theirs = self.old_phone(payments)
        if node_ctx:
            from electrum.transaction import Transaction
            self.old_ctx = Transaction(theirs.force_close_tx().serialize())
            self.pay(mine, theirs, payments)
            self.latest_ctx = Transaction(theirs.force_close_tx().serialize())
        clean = self.clean_record(mine)
        rec = clean if kind == 'clean' else _core.TestK2K3EvidenceOverAPublishedCommitment.of_kind(clean, kind)
        pkg = self.pkg(a, mine, rec.to_bytes(), seq=7) if records else self.pkg(a, mine, seq=7)
        if static is not None:
            import dataclasses
            from electrum.lnutil import ImportedChannelBackupStorage
            st = ImportedChannelBackupStorage.from_bytes(pkg.records[0])
            pkg = dataclasses.replace(pkg, records=(static(st).to_bytes(),))
        b, cb = self.new_phone(a, mine, pkg)
        cb._state = state
        b.lnpeermgr.get_node_alias = lambda node_id: NODE
        loop = asyncio.get_running_loop()
        b.wallet.network.run_from_another_thread = lambda coro, **kw: asyncio.run_coroutine_threadsafe(coro, loop).result()
        adb = b.wallet.adb
        real_add = adb.add_transaction
        adb.add_transaction = lambda tx, **kw: real_add(tx, allow_unrelated=True)  # B has no history in a cell
        qw = QEWallet(b.wallet)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        self.a, self.mine, self.theirs, self.b, self.cb, self.clean, self.qw = a, mine, theirs, b, cb, clean, qw
        return b, cb

    def details(self, *, cleanup=True):
        d = QEChannelDetails()
        if cleanup:
            self.addCleanup(delete_qobject, d)
            self.addCleanup(d.unregister_callbacks)
        d.wallet = self.qw
        d.channelid = self.mine.channel_id.hex()
        return d

    def press(self, d):
        """«Close from the copy» as the QML does it: the slot, then the password dialog's proceed"""
        asked = []
        d.authRequired.connect(lambda method, message: asked.append(method))
        d.closeChannel('from_state')
        QCoreApplication.processEvents()
        if asked:
            d.authProceed()
        return asked

    def outcomes(self, d):
        got = []
        d.channelCloseSuccess.connect(lambda: got.append(('ok', d.fromStateDoneText)))
        d.channelCloseFailed.connect(lambda m: got.append(('failed', m)))
        return got

    def path(self):
        return self.b.wallet.storage.path if self.b.wallet.storage else None

    def spy_core(self):
        calls = []
        real = self.b.close_channel_from_saved_state

        async def spy(cid, *, trigger='person', now=None):
            calls.append(trigger)
            return await real(cid, trigger=trigger, now=now)
        self.b.close_channel_from_saved_state = spy
        return calls

    def txid(self):
        return self.mine.force_close_tx().txid()


class TestTheWindowRun(_Window):

    async def test_c_w1_auth_then_the_one_core_call(self):
        """V1: the password dialog of the wallet (method 'wallet', whatever the payment setting); cancelled → no core
        call; proceeded → ONE call with trigger 'person', the commitment sent, the success text"""
        self.restored()
        d = self.details()
        calls = self.spy_core()
        self.assertEqual(('live', True), (d.fromStateRow, d.fromStateLive))
        asked = []
        d.authRequired.connect(lambda method, message: asked.append((method, message)))
        d.closeChannel('from_state')
        d.authCancel()
        await self.until(lambda: False, timeout=0.3)
        self.assertEqual(([('wallet', 'Close the channel from the saved copy?')], []), (asked, calls))
        got = self.outcomes(d)
        d.closeChannel('from_state')
        d.authProceed()
        self.assertTrue(d.isClosing)  # set on the GUI thread before the run
        await self.until(lambda: got)
        delay = self.mine.config[REMOTE].to_self_delay  # B's remote_delay = the delay on A's own output
        days = -(-delay // 144)
        self.assertEqual((['person'], [('ok', f'Closing transaction sent. Your funds can be taken in about {days} '
                                              f'{"day" if days == 1 else "days"} ({delay} blocks) after it is in a block.')],
                          [self.txid()], False),
                         (calls, got, self.broadcast, d.isClosing))

    async def test_c_w2_a_stale_window_meets_the_node(self):
        """V4, V12 (the permissive side): the window says live, the node answers the core's own attempt — refused,
        the request delivered, nothing in adb, nothing broadcast; the row leaves «live» (C-W12)"""
        b, cb = self.restored()
        d = self.details()
        self.assertEqual('live', d.fromStateRow)
        self.node_on = True
        got = self.outcomes(d)
        self.press(d)
        await self.until(lambda: got)
        await self.until(lambda: d.fromStateRow == 'waiting', timeout=2)
        self.assertEqual(([('failed', T_REACHABLE_DELIVERED)], [], None, crm.REQUEST_SENT, 'waiting', T_REACHABLE),
                         (got, self.broadcast, b.wallet.adb.db.get_transaction(self.txid()),
                          crm.request_state(self.path(), self.mine.channel_id), d.fromStateRow, d.fromStateReason))

    async def test_c_w7_every_outcome_shown(self):
        """V9 (D5′): every outcome of the core → success with its text, or the refusal's own line; never a success
        for a refusal"""
        self.restored()
        d = self.details()
        delay = self.mine.config[REMOTE].to_self_delay
        days = -(-delay // 144)
        sent = (f'Closing transaction sent. Your funds can be taken in about {days} {"day" if days == 1 else "days"} '
                f'({delay} blocks) after it is in a block.')
        cases = [
            (SavedStateOutcome(published=True, txid='ab' * 32, state='sent', attempted=True), ('ok', sent)),
            (SavedStateOutcome(txid='ab' * 32, refusal='not_accepted', state='not_accepted', attempted=True),
             ('ok', P_NOT_ACCEPTED)),
            (SavedStateOutcome(txid='ab' * 32, refusal='attempt_old', state='signed', attempted=True), ('ok', P_SIGNED)),
            (SavedStateOutcome(txid='ab' * 32, refusal='reachable', state='withdrawn', attempted=True, delivered=True),
             ('failed', T_REACHABLE_DELIVERED)),
            (SavedStateOutcome(refusal='reachable', attempted=True), ('failed', T_REACHABLE)),
            (SavedStateOutcome(refusal='stale'), ('failed', T_STALE)),
            (SavedStateOutcome(refusal='unread'), ('failed', T_UNREAD)),
            (SavedStateOutcome(refusal='not_due'), ('failed', T_UNKNOWN('not_due'))),
            (None, ('failed', T_UNKNOWN('error'))),
        ]
        for outcome, expected in cases:
            with self.subTest(outcome=outcome):
                got = self.outcomes(d)

                async def stub(cid, *, trigger='person', now=None, _o=outcome):
                    if _o is None:
                        raise RuntimeError('boom')
                    return _o
                self.b.close_channel_from_saved_state = stub
                self.press(d)
                await self.until(lambda: got)
                self.assertEqual([expected], got)
                d.channelCloseSuccess.disconnect()
                d.channelCloseFailed.disconnect()

    async def test_c_w7b_our_network_after_the_run(self):
        """D4′: an `our_network` outcome is said as the history still loading when the wallet is not up to date"""
        b, cb = self.restored()
        d = self.details()

        async def stub(cid, *, trigger='person', now=None):
            b.wallet.is_up_to_date = lambda: False  # the helper's stand-in of the flag
            return SavedStateOutcome(refusal='our_network')
        b.close_channel_from_saved_state = stub
        got = self.outcomes(d)
        self.press(d)
        await self.until(lambda: got)
        self.assertEqual([('failed', T_HISTORY)], got)

    async def test_c_w8_the_page_hears_the_dialog_s_run(self):
        """V11: the page's object and the dialog's object — the dialog's run publishes; the page learns it through the
        core's 'channel' events only (dropped: no server holds it in a cell → the Broadcast note); then a server's
        history brings it (wallet_updated) → sent"""
        b, cb = self.restored()
        page, dialog = self.details(), self.details()
        heard = []
        page.fromStateChanged.connect(lambda: heard.append(1))
        got = self.outcomes(dialog)
        self.press(dialog)
        await self.until(lambda: got)
        TestThePageProgress.age(self, b)
        page._fs_mark()
        await self.until(lambda: page.fromStateProgress == 'dropped', timeout=2)
        self.assertEqual(('dropped', P_DROPPED, NOTE, True),
                         (page.fromStateProgress, page.fromStateProgressText, page.fromStateBroadcastNote, bool(heard)))
        b.wallet.adb.add_unverified_or_unconfirmed_tx(self.txid(), 0)
        from electrum import util
        util.trigger_callback('wallet_updated', b.wallet)
        await self.until(lambda: page.fromStateProgress == 'sent', timeout=2)
        self.assertEqual(('sent', P_SENT, ''), (page.fromStateProgress, page.fromStateProgressText,
                                                page.fromStateBroadcastNote))

    async def test_c_w10_the_request_note_needs_an_attempt_and_a_delivery(self):
        """V19 (the checker's predicted break): a reach recorded elsewhere, the snapshot still live → the core refuses
        before any attempt → the request state does not change; a handshake-only reach during the attempt → OFFLINE"""
        b, cb = self.restored()
        d = self.details()
        crm.note_request(self.path(), self.mine.channel_id, crm.REQUEST_OFFLINE)
        self.assertEqual('live', d.fromStateRow)
        b._ss_note_reach(bytes(cb.node_id))
        got = self.outcomes(d)
        self.press(d)
        await self.until(lambda: got)
        self.assertEqual(([('failed', T_REACHABLE)], crm.REQUEST_OFFLINE),
                         (got, crm.request_state(self.path(), self.mine.channel_id)))
        # the handshake-only reach: a fresh phone
        b2, cb2 = self.restored()
        d2 = self.details()
        crm.note_request(self.path(), self.mine.channel_id, crm.REQUEST_SENT)

        async def handshake_only(channel_id):
            self.requests.append(channel_id)
            b2._ss_note_reach(bytes(cb2.node_id))
            raise ChannelBackupPeerUnreachable(bytes(cb2.node_id), handshake=True)
        b2._request_force_close_from_backup = handshake_only
        got2 = self.outcomes(d2)
        self.press(d2)
        await self.until(lambda: got2)
        self.assertEqual(([('failed', T_REACHABLE)], crm.REQUEST_OFFLINE),
                         (got2, crm.request_state(self.path(), self.mine.channel_id)))

    async def test_c_w14_one_run_at_a_time(self):
        """V17: a second press while the run lasts asks nothing and calls nothing; isClosing stays set until the
        first run's outcome"""
        b, cb = self.restored()
        d = self.details()
        release, calls = asyncio.Event(), []

        async def slow(cid, *, trigger='person', now=None):
            calls.append(trigger)
            await release.wait()
            return SavedStateOutcome(refusal='unread', attempted=True)
        b.close_channel_from_saved_state = slow
        got = self.outcomes(d)
        self.assertEqual(['wallet'], self.press(d))
        await self.until(lambda: calls, timeout=2)
        second = self.press(d)
        await self.until(lambda: False, timeout=0.3)
        during = (second, list(calls), d.isClosing, d.fromStateLive)
        release.set()
        await self.until(lambda: got)
        self.assertEqual(([], ['person'], True, False), during)
        self.assertEqual(([('failed', T_UNREAD)], False), (got, d.isClosing))

    async def test_c_w15_the_dialog_goes_during_the_run(self):
        """V17: the dialog's object deleted while the run lasts — nothing raises; the page's object learns the
        request's outcome (the relay delivers only to a living object)"""
        b, cb = self.restored()
        page, dialog = self.details(), self.details(cleanup=False)  # the dialog is deleted by the cell itself
        release = asyncio.Event()

        async def slow(cid, *, trigger='person', now=None):
            await release.wait()
            return SavedStateOutcome(refusal='unread', attempted=True)
        b.close_channel_from_saved_state = slow
        heard = []
        page.backupRequestChanged.connect(lambda: heard.append(1))
        self.press(dialog)
        await self.until(lambda: False, timeout=0.2)
        delete_qobject(dialog)
        release.set()
        await self.until(lambda: heard, timeout=3)
        self.assertEqual((crm.REQUEST_OFFLINE, True), (page.backupRequestState, bool(heard)))


class TestTheWindowRows(_Window):

    async def test_c_w3_every_code_has_its_line(self):
        """V5: the line of every refusal code of report §9 (+ the two halves of our own network), never empty"""
        table = {'stale': T_STALE, 'final': T_FINAL, 'gap': T_GAP, 'conflict': T_CONFLICT, 'broken': T_BROKEN,
                 'closed': T_CLOSED, 'sync': T_SYNC, 'proven': T_PROVEN, 'unread': T_UNREAD, 'attempt_old': T_ATTEMPT_OLD,
                 'newer': T_NEWER, 'published': T_PUBLISHED, 'no_source': T_NO_SOURCE, 'map_not_loaded': T_MAP,
                 'no_network': T_NO_NETWORK, 'history': T_HISTORY, 'attempt_error': T_ATTEMPT_ERROR,
                 'in_progress': T_IN_PROGRESS, 'reachable': T_REACHABLE, 'none': T_UNKNOWN('none'),
                 'not_backup': T_UNKNOWN('not_backup'), 'not_due': T_UNKNOWN('not_due'),
                 'no_choice': T_UNKNOWN('no_choice'), 'earlier': T_UNKNOWN('earlier'),
                 'stopping': T_UNKNOWN('stopping'), 'not_accepted': T_UNKNOWN('not_accepted')}
        for code, text in table.items():
            with self.subTest(code=code):
                self.assertEqual(text, from_state_reason_text(code, NODE))
        self.assertEqual(T_REACHABLE_DELIVERED, from_state_reason_text('reachable', NODE, delivered=True))

    async def test_c_w4_our_network_in_the_core_s_order(self):
        """V6, D4′: disconnected and not up to date → «no connection» (the connection is checked first, as the core
        does); connected and not up to date → «history»; both fine → live; the facts stay shown while waiting"""
        b, cb = self.restored()
        d = self.details()
        b.network.is_connected = lambda: False
        b.wallet.is_up_to_date = lambda: False
        self.assertIsNotNone(b.our_network_refusal())
        d.refreshFromState()
        first = (d.fromStateRow, d.fromStateReason, d.fromStateFacts, d.fromStateLive)
        b.network.is_connected = lambda: True
        d.refreshFromState()
        second = (d.fromStateRow, d.fromStateReason)
        b.wallet.is_up_to_date = lambda: True
        d.refreshFromState()
        self.assertEqual((('waiting', T_NO_NETWORK, True, False), ('waiting', T_HISTORY), ('live', '')),
                         (first, second, (d.fromStateRow, d.fromStateReason)))

    async def test_c_w4b_paused_peers_are_no_network(self):
        """D4′ (the implementer's own mutation found it unmeasured: the window forgetting paused peers → 0 red): the
        app left the screen and the peers are paused — the core refuses `our_network`, the window says «no working
        connection»; resumed → live"""
        b, cb = self.restored()
        d = self.details()
        b.lnpeermgr.paused = True
        self.assertEqual('our_network', b.our_network_refusal())
        d.refreshFromState()
        paused = (d.fromStateRow, d.fromStateReason, d.fromStateLive)
        b.lnpeermgr.paused = False
        d.refreshFromState()
        self.assertEqual((('waiting', T_NO_NETWORK, False), ('live', True)), (paused, (d.fromStateRow, d.fromStateLive)))

    async def test_c_w5_a_reach_and_its_age(self):
        """V7, E5: the node reached → waiting with its reason; the same reach aged past the core's window (the wall-time
        fields node_reached_since reads) → live again at the next refresh (the dialog's timer)"""
        b, cb = self.restored()
        d = self.details()
        node = bytes(cb.node_id)
        b._ss_note_reach(node)
        d.refreshFromState()
        reached = (d.fromStateRow, d.fromStateReason, d.fromStateWaiting)
        old = time.time() - b.SAVED_STATE_REACH_WINDOW - 5
        b._ss_reach_wall[node] = old
        b._ss_update(self.mine.channel_id.hex(), lambda e: e.__setitem__('last_ok_ts', int(old)))
        d.refreshFromState()
        self.assertEqual((('waiting', T_REACHABLE, True), ('live', False)),
                         (reached, (d.fromStateRow, d.fromStateWaiting)))

    async def test_c_w6_a_winner_that_is_not_clean_offers_nothing(self):
        """V8: stale / final → the row shown, off, no facts, one reason line; proven (a clean copy) the same"""
        for kind, text in (('stale', T_STALE), ('final', T_FINAL), ('proven', T_PROVEN)):
            with self.subTest(kind=kind):
                b, cb = self.restored(kind='clean' if kind == 'proven' else kind)
                if kind == 'proven':
                    b.db.get_dict('imported_channel_proofs')[self.mine.channel_id.hex()] = {
                        'ts': 1, 'nrn': self.clean.ctn + 1, 'ctn': self.clean.ctn}
                d = self.details()
                self.assertEqual((True, 'refused', False, False, False, text),
                                 (d.fromStateShown, d.fromStateRow, d.fromStateLive, d.fromStateFacts,
                                  d.canCloseFromState, d.fromStateReason))

    async def test_c_w9_can_close_holds_the_saved_state(self):
        """V13: a clean saved state and no request option (not FUNDED) → canClose; a backup without a state → not"""
        b, cb = self.restored(state=ChannelState.OPEN)
        d = self.details()
        with_state = (d.canRequestForceClose, d.canCloseFromState, d.canClose, d.closeShown)
        a, mine, theirs = self.old_phone()
        b2, cb2 = self.new_phone(a, mine, self.pkg(a, mine, seq=7))  # no state record
        cb2._state = ChannelState.OPEN
        qw2 = QEWallet(b2.wallet)
        self.addCleanup(delete_qobject, qw2)
        self.addCleanup(qw2.unregister_callbacks)
        d2 = QEChannelDetails()
        self.addCleanup(delete_qobject, d2)
        self.addCleanup(d2.unregister_callbacks)
        d2.wallet = qw2
        d2.channelid = mine.channel_id.hex()
        self.assertEqual(((False, True, True, True), (False, False, False, 'hidden')),
                         (with_state, (d2.canCloseFromState, d2.canClose, d2.closeShown, d2.fromStateRow)))

    async def test_c_w11_the_history_flag_without_an_adb_event(self):
        """V12 (strict side, F6 a): the flag flips with no adb event; wallet_updated (fired after the flag is
        assigned) brings the row back to live"""
        from electrum import util
        b, cb = self.restored()
        d = self.details()
        b.wallet.is_up_to_date = lambda: False
        d.refreshFromState()
        before = d.fromStateRow
        b.wallet.is_up_to_date = lambda: True
        cached = d.fromStateRow
        util.trigger_callback('wallet_updated', b.wallet)
        await self.until(lambda: d.fromStateRow == 'live', timeout=2)
        self.assertEqual(('waiting', 'waiting', 'live'), (before, cached, d.fromStateRow))

    async def test_c_w13_a_mark_during_the_rebuild_is_kept(self):
        """V16 (F6 d): a mark set while the check is rebuilt (an event arriving meanwhile) causes one more rebuild —
        the row then shows the newer state"""
        b, cb = self.restored()
        d = self.details()
        real = b.check_close_from_saved_state
        calls = []

        def check(cid):
            calls.append(1)
            out = real(cid)
            if len(calls) == 1:  # meanwhile a proof is recorded and its event marks the snapshot
                b.db.get_dict('imported_channel_proofs')[cid.hex()] = {'ts': 1, 'nrn': self.clean.ctn + 1,
                                                                       'ctn': self.clean.ctn}
                d._fs_dirty = True
            return out
        b.check_close_from_saved_state = check
        d._fs_mark()
        first = d.fromStateRow
        second = d.fromStateRow
        self.assertEqual(('live', 'refused', 2), (first, second, len(calls)))

    async def test_c_w16_close_shown(self):
        """V20, E3: a non-clean winner with no other way → the page's «Close channel» opens the reason; closed and
        published → not shown (nothing to open)"""
        b, cb = self.restored(kind='stale', state=ChannelState.OPEN)
        d = self.details()
        stale = (d.canClose, d.closeShown)
        b2, cb2 = self.restored(state=ChannelState.CLOSED)
        d2 = self.details()
        closed = (d2.fromStateRow, d2.fromStateReason, d2.canClose, d2.closeShown)
        b3, cb3 = self.restored(state=ChannelState.OPEN)
        await b3.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
        d3 = self.details()
        published = (d3.fromStateRow, d3.canClose, d3.closeShown)
        self.assertEqual(((False, True), ('refused', T_CLOSED, False, False), ('published', False, False)),
                         (stale, closed, published))

    async def test_c_w17_the_low_fee_line(self):
        """V22, D10 + E6: the commitment's fee rate (A's own signed commitment: fee over vsize) against the network's
        estimate for the Lightning low target — below → the line; equal or above, or no estimate → none"""
        b, cb = self.restored()
        d = self.details()
        # A's own commitment UNSIGNED (the core prices it before any signature: its size with signatures at their
        # longest); the same outputs as the signed one
        ctx = self.mine.get_latest_commitment(LOCAL)
        self.assertEqual(self.mine.force_close_tx().txid(), ctx.txid())
        fee = self.mine.constraints.capacity - sum(o.value for o in ctx.outputs())
        rate = fee * 1000 // ctx.estimated_size()
        self.assertEqual(rate, b.check_close_from_saved_state(self.mine.channel_id).feerate)
        line = ('The fee of this copy is below the fees of today and cannot be raised: the transaction may wait long '
                'for a block.')
        got = []
        for estimate in (rate + 1, rate, None):
            b.network.fee_estimates.eta_target_to_fee = lambda n, _e=estimate: _e
            got.append(d.fromStateLowFee)
        self.assertEqual([line, '', ''], got)

    async def test_c_w18_the_facts(self):
        """the copy's facts in the window: the date it was saved, its number, our amount as a QEAmount (A's own
        to_local), the delay"""
        b, cb = self.restored()
        d = self.details()
        from electrum.util import format_time
        to_local = self.mine.balance(LOCAL) // 1000 - (self.mine.constraints.capacity - sum(
            o.value for o in self.mine.force_close_tx().outputs()) if self.mine.constraints.is_initiator else 0)
        delay = self.mine.config[REMOTE].to_self_delay
        days = -(-delay // 144)
        self.assertEqual((format_time(self.stamp()), str(self.clean.ctn), f'in about {days} '
                          f'{"day" if days == 1 else "days"} ({delay} blocks) after the closing transaction is in a block'),
                         (d.fromStateSaved, d.fromStateNumber, d.fromStateDelay))
        # A is the opener: its to_local = its balance less the commitment's fee and the two anchors (330 sat each)
        self.assertTrue(self.mine.constraints.is_initiator)
        self.assertEqual(to_local - 2 * 330, d.fromStateAmount.satsInt)
        self.assertIn(d.fromStateAmount.satsInt, [o.value for o in self.mine.force_close_tx().outputs()])


class TestThePageProgress(_Window):
    """V10 (D7′ + E1, E7): the progress line from the core's entry and the chain only"""

    async def published(self):
        b, cb = self.restored()
        out = await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
        self.assertEqual('sent', out.state)
        return b, cb, self.details()

    def prove(self, b):
        b.db.get_dict('imported_channel_proofs')[self.mine.channel_id.hex()] = {'ts': 1, 'nrn': self.clean.ctn + 1,
                                                                                'ctn': self.clean.ctn}

    def read(self, d):
        d._fs_mark()
        return d.fromStateProgress, d.fromStateProgressText, d.fromStateBroadcastNote

    def age(self, b):
        """fix1 D-B6: the send a minute old (a fresh one reads `sent` while the server has not reported it)"""
        b._ss_update(self.mine.channel_id.hex(), lambda e: e.__setitem__(
            'published', {**e['published'], 'last_ts': int(e['published']['last_ts']) - 61}))

    async def test_c_p1_p3_sent_dropped_local_and_absent(self):
        b, cb, d = await self.published()
        self.age(b)
        local = self.read(d)
        b.wallet.adb.add_unverified_or_unconfirmed_tx(self.txid(), 0)
        mempool = self.read(d)
        b2, cb2, d2 = await self.published()
        self.age(b2)
        b2._ss_remove_local(self.txid())
        absent = self.read(d2)
        self.assertEqual((('dropped', P_DROPPED, NOTE), ('sent', P_SENT, ''), ('dropped', P_DROPPED, '')),
                         (local, mempool, absent))

    async def test_c_p4_p5_not_accepted_and_signed(self):
        got = []
        for state, text in (('not_accepted', P_NOT_ACCEPTED), ('signed', P_SIGNED)):
            b, cb, d = await self.published()
            b._ss_remove_local(self.txid())
            b._ss_update(self.mine.channel_id.hex(),
                         lambda e: e.__setitem__('published', {**e['published'], 'state': state, 'last_ts': None}))
            got.append(self.read(d))
        self.assertEqual([('not_accepted', P_NOT_ACCEPTED, ''), ('signed', P_SIGNED, '')], got)

    async def test_c_p6_another_tx_closed_it(self):
        b, cb, d = await self.published()
        b._ss_remove_local(self.txid())
        theirs = self.theirs.force_close_tx()
        b.wallet.adb.add_transaction(theirs)
        b.wallet.adb.add_unverified_or_unconfirmed_tx(theirs.txid(), 0)
        self.assertEqual(theirs.txid(), b.wallet.adb.get_spender(self.mine.funding_outpoint.to_str()))
        self.assertEqual(('', '', ''), self.read(d))

    async def test_c_p7_mined_and_c_p12_withdrawn_but_mined(self):
        b, cb, d = await self.published()
        tip = b.wallet.adb.get_local_height()
        delay = self.mine.config[REMOTE].to_self_delay
        b.wallet.adb.add_verified_tx(self.txid(), TxMinedInfo(_height=tip - 2, timestamp=1, txpos=1,
                                                              header_hash='00' * 32))
        mined = self.read(d)  # conf = 3
        b._ss_update(self.mine.channel_id.hex(),
                     lambda e: e.__setitem__('published', {**e['published'], 'state': 'withdrawn', 'reason': 'closed'}))
        withdrawn = self.read(d)
        self.assertEqual((('mined', P_MINED(delay - 3), ''), ('mined', P_MINED(delay - 3), '')), (mined, withdrawn))

    async def test_c_p8_swept_through_the_real_redeem(self):
        """the page's object saw our commitment live; our to_local swept to this wallet; the watcher's own state update
        (keep_watching False) takes the backup to REDEEMED and removes it with its entry → swept; an object that never
        saw it live → nothing"""
        b, cb, d = await self.published()
        self.age(b)
        seen = self.read(d)
        never = QEChannelDetails()
        self.addCleanup(delete_qobject, never)
        self.addCleanup(never.unregister_callbacks)
        never.wallet = self.qw
        never.channelid = self.mine.channel_id.hex()
        never._fs_seen_txid = None
        never._fs_check = None
        tip = b.wallet.adb.get_local_height()
        # fix1 F-A2: our commitment mined and its to_local swept to THIS wallet's address (as the watcher does)
        b.wallet.adb.add_verified_tx(self.txid(), TxMinedInfo(_height=tip - 150, timestamp=1, txpos=1,
                                                              header_hash='00' * 32))
        TestFix1ThePageProgress.mine_tx(self, b, TestFix1ThePageProgress.to_local_spend(
            self, b, b.wallet.get_receiving_address()), tip)
        cb.update_onchain_state(funding_txid=self.mine.funding_outpoint.txid,
                                funding_height=TxMinedInfo(_height=tip - 200, conf=201, timestamp=1, txpos=1),
                                closing_txid=self.txid(),
                                closing_height=TxMinedInfo(_height=tip - 150, conf=151, timestamp=2, txpos=1),
                                keep_watching=False)
        self.assertEqual((ChannelState.REDEEMED, False), (cb.get_state(), self.mine.channel_id in b.channel_backups))
        never._fs_seen_txid = None  # the object built its snapshot only now: the entry is gone, nothing seen live
        self.assertEqual((('dropped', P_DROPPED, NOTE), ('swept', P_SWEPT, ''), ('', '', '')),
                         (seen, self.read(d), self.read(never)))

    async def test_c_p10_proven_local_and_proven_seen(self):
        """E1: a proof over our LOCAL commitment → the proven line (no «sends it itself»); over a seen one → the chain
        fact with the caveat, never «can be taken»"""
        b, cb, d = await self.published()
        self.prove(b)
        local = self.read(d)
        b.wallet.adb.add_unverified_or_unconfirmed_tx(self.txid(), 0)
        mempool = self.read(d)
        tip = b.wallet.adb.get_local_height()
        b.wallet.adb.add_verified_tx(self.txid(), TxMinedInfo(_height=tip, timestamp=1, txpos=1, header_hash='00' * 32))
        mined = self.read(d)
        self.assertEqual((('proven', P_PROVEN, ''), ('proven_seen', P_PROVEN_SEEN, ''),
                          ('proven_seen', P_PROVEN_SEEN, '')), (local, mempool, mined))

    async def test_c_p11_a_retry_held_by_a_conflict(self):
        """F2, E7: the last retry refused `conflict` (the commitment stays due, no local copy) → «did not send it
        again: <the conflict's line>», not «sends it itself»"""
        b, cb, d = await self.published()
        first = list(self.sources)
        later = first + [SavedStateReading('file://other', True, ChannelBackupSource(
            'records', (self.pkg(self.a, self.mine, _core.TestK2K3EvidenceOverAPublishedCommitment.of_kind(self.clean, 'stale').to_bytes(), seq=3,
                                 node=bytes([3]) + b'\x33' * 32),)), False)]
        b.set_saved_state_reread(lambda: list(later))
        time.sleep(1.1)  # the stored seconds of auto.ts must pass published.last_ts
        out = await b.close_channel_from_saved_state(self.mine.channel_id, trigger='retry')
        self.assertEqual('conflict', out.refusal)
        self.assertEqual(('held', 'At the last check the wallet did not send the closing transaction again: '
                                  + T_CONFLICT + ' It checks again each time it is opened.', ''), self.read(d))

    async def test_c_p13_withdrawn_after_a_proof(self):
        b, cb, d = await self.published()
        self.prove(b)
        await b.close_channel_from_saved_state(self.mine.channel_id, trigger='retry')
        self.assertEqual(('withdrawn', 'The wallet no longer sends its closing transaction from the saved copy: '
                          + T_PROVEN, ''), self.read(d))


class TestTheTransactionPage(_Window):
    """V1 (D9 + E2, E4): the LOCAL commitment of our closing from the saved copy on the transaction page"""

    def tx_page(self, txid):
        t = QETxDetails()
        self.addCleanup(delete_qobject, t)
        self.addCleanup(t.unregister_callbacks)
        t.wallet = self.qw
        t.txid = txid
        return t

    async def test_c_t1_no_broadcast_no_share(self):
        b, cb = self.restored()
        await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
        t = self.tx_page(self.txid())
        broadcasts = []
        with mock.patch.object(self.qw, 'broadcast', lambda tx: broadcasts.append(tx)):
            t.broadcast()
        plain = (t.canBroadcast, t.savedStateText, t.getSerializedTx(), broadcasts)
        b.db.get_dict('imported_channel_proofs')[self.mine.channel_id.hex()] = {'ts': 1, 'nrn': self.clean.ctn + 1,
                                                                                'ctn': self.clean.ctn}
        t.update()
        self.assertEqual(((False, TX_LINE, [], []), (False, P_PROVEN)), (plain, (t.canBroadcast, t.savedStateText)))

    async def test_c_t2_an_unrelated_local_tx_builds_nothing(self):
        """E2 + fix1 F-B4 (B's P3): three imported backups, our commitment published beside it (sent, LOCAL); an
        unrelated LOCAL tx's page → no commitment built, no line, Broadcast kept, its export whole"""
        b, cb = self.restored()
        await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
        self.assertEqual(TX_HEIGHT_LOCAL, b.wallet.adb.get_tx_height(self.txid()).height())
        for seed in (b'\x62', b'\x63'):
            peer = self.create_mock_lnwallet(name='peer')
            from ..lnhelpers import create_test_channels
            m, t = create_test_channels(alice_lnwallet=self.a, bob_lnwallet=peer, random_seed=seed * 32)
            self.a._add_channel(m)
            b.import_channel_backup_packages([self.pkg(self.a, m, self.clean_record(m).to_bytes(), seq=8)])
        self.assertEqual(3, len(b.channel_backups))
        other = self.theirs.force_close_tx()  # a tx of no published entry, kept LOCAL
        b.wallet.adb.add_transaction(other)
        builds = []
        real = b._ss_build
        b._ss_build = lambda *a, **kw: (builds.append(1), real(*a, **kw))[1]
        t = self.tx_page(other.txid())
        self.assertEqual(('', 0, True, 4), (t.savedStateText, len(builds), t.canBroadcast, len(t.getSerializedTx())))

    async def test_c_t3_a_withdrawn_commitment_back_in_the_history(self):
        """F-A1 (A's PA1 inverted): the core WITHDREW our commitment (a proof; a stale state at the re-read) and took its
        LOCAL copy out; a server re-teaches it and it is LOCAL again — the tx page still offers no Broadcast, no
        Share/export, the slots refuse, and its line says why"""
        cases = (('proof', P_PROVEN), ('stale', P_WITHDRAWN + T_STALE))
        for why, line in cases:
            with self.subTest(why=why):
                b, cb = self.restored()
                await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
                if why == 'proof':
                    b.db.get_dict('imported_channel_proofs')[self.mine.channel_id.hex()] = {
                        'ts': 1, 'nrn': self.clean.ctn + 1, 'ctn': self.clean.ctn}
                else:
                    stale = _core.TestK2K3EvidenceOverAPublishedCommitment.of_kind(self.clean, 'stale')
                    self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource(
                        'records', (self.pkg(self.a, self.mine, stale.to_bytes(), seq=8),)), False)]
                out = await b.close_channel_from_saved_state(self.mine.channel_id, trigger='retry')
                pub = b._ss_entry(self.mine.channel_id.hex())['published']
                self.assertEqual((why if why == 'stale' else 'proven', 'withdrawn', None, None),
                                 (out.refusal, pub['state'], pub['raw'], b.wallet.adb.db.get_transaction(self.txid())))
                b.wallet.adb.add_transaction(self.mine.force_close_tx())  # re-learned, then dropped again: LOCAL
                self.assertEqual(TX_HEIGHT_LOCAL, b.wallet.adb.get_tx_height(self.txid()).height())
                t = self.tx_page(self.txid())
                broadcasts = []
                with mock.patch.object(self.qw, 'broadcast', lambda tx: broadcasts.append(tx)):
                    t.broadcast()
                self.assertEqual((False, line, [], []),
                                 (t.canBroadcast, t.savedStateText, t.getSerializedTx(), broadcasts))


class TestFix1ThePageProgress(_Window):
    """fix1 F-A2, D-B6, item 7: the page's progress never promises funds a foreign tx took; right after a send it says
    sent; the core's 'saved_state' event marks the snapshot; an outcome after the wallet went away is dropped"""

    published = TestThePageProgress.published
    read = TestThePageProgress.read

    def to_local_spend(self, b, address, *, before=None, branch='delayed', dust_to=None):
        """a tx spending our commitment's to_local output to `address`, SIGNED by the real signer of its branch (check
        E4): 'delayed' — the core's own `our_ctx_to_local` sweep input of B (our delayed key); 'revocation' — the node's
        own justice input: the real peer channel (`theirs`) after one more payment revokes our commitment. `before`: an
        address whose output comes FIRST (a batched sweep, fix2 A N1); `dust_to`: 330 sat to that address beside the rest
        (the review's IC)"""
        from electrum.transaction import Transaction
        txid = self.txid()
        ctx = b.wallet.adb.db.get_transaction(txid)
        if branch == 'delayed':
            info = next(v for v in self.cb.create_sweeptxs_for_our_ctx(ctx).values()
                        if v is not None and v.name == 'our_ctx_to_local')
        else:
            self.txid = lambda: txid  # our published commitment stays the one under test
            self.pay(self.mine, self.theirs, 9)
            info = next(v for v in self.theirs.create_sweeptxs_for_their_ctx(Transaction(ctx.serialize())).values()
                        if v is not None and v.name == 'to_local_for_revoked_ctx')
        return TestFix1ThePageProgress.signed_spend(info.txin, address, before=before, dust_to=dust_to)

    @staticmethod
    def signed_spend(txin, address, *, before=None, dust_to=None, other_input=None):
        """a tx spending `txin` (a sweep input with its key and make_witness) as the wallet signs one
        (Abstract_Wallet.sign_transaction: sign_txin, then make_witness); `other_input`: a signed input put FIRST"""
        from electrum.transaction import PartialTransaction, PartialTxOutput, Transaction
        rest = txin.value_sats() - 1500 - (330 if dust_to else 0)
        outputs = [PartialTxOutput.from_address_and_value(address, rest)]
        if dust_to is not None:
            outputs.append(PartialTxOutput.from_address_and_value(dust_to, 330))
        if before is not None:
            outputs.insert(0, PartialTxOutput.from_address_and_value(before, 1000))
        inputs = ([other_input] if other_input is not None else []) + [txin]
        tx = PartialTransaction.from_io(inputs, outputs, locktime=0, version=2, BIP69_sort=False)
        for i, x in enumerate(tx.inputs()):
            if hasattr(x, 'make_witness'):
                x.witness = x.make_witness(tx.sign_txin(i, x.privkey))
        return Transaction(tx.serialize_to_network(include_sigs=True))

    @staticmethod
    def foreign_address():
        from electrum import bitcoin
        return bitcoin.script_to_p2wsh(b'\x51')  # an address of nobody in this wallet

    def mine_tx(self, b, tx, height):
        b.wallet.adb.add_transaction(tx)
        b.wallet.adb.add_verified_tx(tx.txid(), TxMinedInfo(_height=height, timestamp=1, txpos=1, header_hash='00' * 32))

    def redeem(self, cb):
        tip = self.b.wallet.adb.get_local_height()
        cb.update_onchain_state(funding_txid=self.mine.funding_outpoint.txid,
                                funding_height=TxMinedInfo(_height=tip - 200, conf=201, timestamp=1, txpos=1),
                                closing_txid=self.txid(),
                                closing_height=TxMinedInfo(_height=tip - 150, conf=151, timestamp=2, txpos=1),
                                keep_watching=False)

    async def test_c_p14_to_local_taken_by_a_foreign_tx(self):
        """F-A2 (A's PA2 inverted): mined, then a foreign tx spends our to_local → no «can be taken», no «back in this
        wallet» — the node took it — also across the real redeem"""
        b, cb, d = await self.published()
        tip = b.wallet.adb.get_local_height()
        b.wallet.adb.add_verified_tx(self.txid(), TxMinedInfo(_height=tip - 2, timestamp=1, txpos=1, header_hash='00' * 32))
        delay = self.mine.config[REMOTE].to_self_delay
        mined = self.read(d)
        self.mine_tx(b, self.to_local_spend(b, self.foreign_address(), branch='revocation'), tip)
        taken = self.read(d)
        self.redeem(cb)
        self.assertEqual(ChannelState.REDEEMED, cb.get_state())
        self.assertEqual((('mined', P_MINED(delay - 3), ''), ('taken', P_TAKEN, ''), ('taken', P_TAKEN, '')),
                         (mined, taken, self.read(d)))

    async def test_c_p17_swept_in_a_batch_where_ours_is_not_first(self):
        """fix2 A N1, read by the BR-305 rule (plan v1 D2): our to_local swept through the delayed branch by a BATCHED tx
        whose first output pays someone else and the SECOND this wallet → swept «Your part…»; the outputs decide nothing
        (the witness branch does — C-P19 measures the same with no output of this wallet)"""
        b, cb, d = await self.published()
        tip = b.wallet.adb.get_local_height()
        b.wallet.adb.add_verified_tx(self.txid(), TxMinedInfo(_height=tip - 2, timestamp=1, txpos=1, header_hash='00' * 32))
        batch = self.to_local_spend(b, b.wallet.get_receiving_address(), before=self.foreign_address())
        self.assertEqual((False, True), tuple(b.wallet.is_mine(o.address) for o in batch.outputs()))
        self.mine_tx(b, batch, tip)
        self.assertEqual(('swept', P_SWEPT, ''), self.read(d))

    async def test_c_p16_withdrawn_as_revoked_then_mined_promises_nothing(self):
        """F-A2 sibling: an entry the core withdrew for stale / final / newer / proven whose commitment is then mined →
        the withdrawn line, never «can be taken»"""
        got = []
        for reason, text in (('stale', T_STALE), ('final', T_FINAL), ('newer', T_NEWER), ('proven', T_PROVEN)):
            b, cb, d = await self.published()
            b._ss_update(self.mine.channel_id.hex(), lambda e: e.__setitem__(
                'published', {**e['published'], 'state': 'withdrawn', 'reason': reason, 'raw': None}))
            tip = b.wallet.adb.get_local_height()
            b.wallet.adb.add_verified_tx(self.txid(), TxMinedInfo(_height=tip - 2, timestamp=1, txpos=1,
                                                                  header_hash='00' * 32))
            got.append(self.read(d))
        self.assertEqual([('withdrawn', P_WITHDRAWN + t, '') for t in (T_STALE, T_FINAL, T_NEWER, T_PROVEN)], got)

    async def test_c_p15_right_after_the_send_it_is_sent(self):
        """D-B6: our commitment still LOCAL (the server has not reported it) but sent less than a minute ago → sent, no
        Broadcast note; the same entry a minute later → dropped + the note"""
        b, cb, d = await self.published()
        fresh = self.read(d)
        b._ss_update(self.mine.channel_id.hex(), lambda e: e.__setitem__(
            'published', {**e['published'], 'last_ts': int(e['published']['last_ts']) - 61}))
        self.assertEqual((('sent', P_SENT, ''), ('dropped', P_DROPPED, NOTE)), (fresh, self.read(d)))

    async def test_c_w19_the_saved_state_event_and_a_gone_wallet(self):
        """item 7: the core's 'saved_state' event (a deadline / retry run) marks the snapshot; an outcome delivered after
        the object let its wallet go raises nothing and says nothing"""
        from electrum import util
        b, cb = self.restored()
        d = self.details()
        d.fromStateRow
        heard = []
        d.fromStateChanged.connect(lambda: heard.append(1))
        util.trigger_callback('saved_state', b.wallet, self.mine.channel_id, SavedStateOutcome(refusal='unread'))
        await self.until(lambda: heard, timeout=2)
        got = self.outcomes(d)
        closing = []
        d.isClosingChanged.connect(lambda: closing.append(d.isClosing))
        d._is_closing = True  # a run in flight (as do_close_from_state sets it)
        d.wallet = None
        d._from_state_done(d._fs_run, SavedStateOutcome(refusal='our_network'))
        self.assertEqual((True, [], [False]), (bool(heard), got, closing))  # fix2 item 3: QML hears isClosing cleared


# --- track state-justice (BR-297, BR-305, BR-306): plan v1 + check E2-E5 ---

P_MINED_NOW = ('Closed: the closing transaction is in a block. Your part can be taken now; the wallet takes it while it '
               'is open.')
P_MISSED = ('Kestrel published an old state of the channel and took the funds of that state itself: the wallet did not take '
            'them in time.')  # BR-324 (track justice-tails, plan v2 §5)
P_JUSTICE = ('Kestrel published an old state of the channel. The wallet takes the funds of that state, as the protocol '
             'allows.')
P_OFTEN_6 = ('Open the wallet at least every 6 days until the channel is closed: this way it notices if Kestrel publishes '
             'an old state.')
P_OFTEN_1 = ('Open the wallet at least every 1 day until the channel is closed: this way it notices if Kestrel publishes '
             'an old state.')


class TestToLocalBranch(unittest.TestCase):
    """plan v1 D2 (F1): the branch of a to_local spend read from its witness — a hand-written matrix of encodings"""

    SCRIPT = bytes.fromhex('63' + '21' + '02' * 33 + '67' + '02d007' + 'b275' + '21' + '03' * 33 + '68ac')
    PREVOUT = 'ab' * 32 + ':1'

    def spend(self, witnesses, prevouts=None):
        """a tx whose inputs spend `prevouts` (default: PREVOUT alone) with `witnesses` (lists of elements)"""
        from electrum.transaction import PartialTransaction, PartialTxInput, PartialTxOutput, TxOutpoint, Transaction
        from electrum.bitcoin import construct_witness, script_to_p2wsh
        prevouts = prevouts or [self.PREVOUT]
        ins = []
        for p, w in zip(prevouts, witnesses):
            txin = PartialTxInput(prevout=TxOutpoint.from_str(p))
            txin._trusted_value_sats = 10_000
            txin.script_sig = b''
            txin.witness = construct_witness(w)
            ins.append(txin)
        tx = PartialTransaction.from_io(ins, [PartialTxOutput.from_address_and_value(script_to_p2wsh(b'\x51'), 5000)],
                                        locktime=0, version=2, BIP69_sort=False)
        return Transaction(tx.serialize_to_network(include_sigs=True))

    def test_j_b1_the_flag_and_the_shape(self):
        from electrum.gui.qml.qechanneldetails import to_local_branch
        sig = b'\x30' * 71
        cases = [
            ([sig, b'', self.SCRIPT], 'delayed'), ([sig, b'\x00', self.SCRIPT], 'delayed'),
            ([sig, b'\x00\x80', self.SCRIPT], 'delayed'), ([sig, b'\x80', self.SCRIPT], 'delayed'),
            ([sig, b'\x01', self.SCRIPT], 'revocation'), ([sig, b'\x02', self.SCRIPT], 'revocation'),
            ([sig, b'\x00\x01', self.SCRIPT], 'revocation'), ([sig, b'\x80\x00', self.SCRIPT], 'revocation'),
            ([b'\x00'], 'unknown'), ([sig, self.SCRIPT], 'unknown'), ([sig, b'', b'', self.SCRIPT], 'unknown'),
            ([sig, b'', b'\x51'], 'unknown'),
        ]
        got = [to_local_branch(self.spend([w]), self.PREVOUT, self.SCRIPT) for w, _ in cases]
        other = to_local_branch(self.spend([[sig, b'', self.SCRIPT]]), 'cd' * 32 + ':0', self.SCRIPT)
        self.assertEqual(([want for _, want in cases], None), (got, other))

    def test_j_b2_the_input_is_found_by_its_prevout(self):
        """a batched spend: input 0 spends another output with a revocation-shaped witness, input 1 is our to_local
        with the delayed branch → delayed"""
        from electrum.gui.qml.qechanneldetails import to_local_branch
        sig = b'\x30' * 71
        tx = self.spend([[sig, b'\x01', self.SCRIPT], [sig, b'', self.SCRIPT]], ['cd' * 32 + ':0', self.PREVOUT])
        self.assertEqual('delayed', to_local_branch(tx, self.PREVOUT, self.SCRIPT))


class TestBR305WhoSpentOurToLocal(_Window):
    """BR-305 (plan v1 D3, F1, F2): «came back» / «took» by the witness branch of the spend of our to_local, and only
    once that spend has a confirmation; the spends are signed by the real signers (check E4)"""

    published = TestThePageProgress.published
    read = TestThePageProgress.read
    to_local_spend = TestFix1ThePageProgress.to_local_spend
    foreign_address = staticmethod(TestFix1ThePageProgress.foreign_address)
    mine_tx = TestFix1ThePageProgress.mine_tx

    def mempool_tx(self, b, tx):
        b.wallet.adb.add_transaction(tx)
        b.wallet.adb.add_unverified_or_unconfirmed_tx(tx.txid(), 0)

    async def mined_deep(self):
        b, cb, d = await self.published()
        tip = b.wallet.adb.get_local_height()
        b.wallet.adb.add_verified_tx(self.txid(), TxMinedInfo(_height=tip - 10, timestamp=1, txpos=1, header_hash='00' * 32))
        return b, cb, d, tip

    async def test_c_p18_the_nodes_revocation_spend_paying_us_dust(self):
        """the review's IC: the node's revocation spend pays 330 sat to this wallet → in the mempool `proven_seen`, mined
        `taken` — never «came back»"""
        b, cb, d, tip = await self.mined_deep()
        ours = b.wallet.get_receiving_address()
        spend = self.to_local_spend(b, self.foreign_address(), branch='revocation', dust_to=ours)
        self.assertEqual([False, True], [b.wallet.is_mine(o.address) for o in spend.outputs()])
        self.mempool_tx(b, spend)
        seen = self.read(d)
        self.mine_tx(b, spend, tip)
        self.assertEqual((('proven_seen', P_PROVEN_SEEN, ''), ('taken', P_TAKEN, '')), (seen, self.read(d)))

    async def test_c_p19_ours_to_an_address_beyond_the_gap(self):
        """our other device sweeps our to_local (the delayed branch) to an address this wallet does not know → mined →
        `swept`"""
        b, cb, d, tip = await self.mined_deep()
        self.mine_tx(b, self.to_local_spend(b, self.foreign_address()), tip)
        self.assertEqual(('swept', P_SWEPT, ''), self.read(d))

    async def test_c_p20_c_p21_ours_unconfirmed_then_confirmed(self):
        """our delayed-branch sweep in the mempool → the existing «can be taken now» line; mined → `swept`"""
        b, cb, d, tip = await self.mined_deep()
        spend = self.to_local_spend(b, b.wallet.get_receiving_address())
        self.mempool_tx(b, spend)
        waiting = self.read(d)
        self.mine_tx(b, spend, tip)
        self.assertEqual((('mined_now', P_MINED_NOW, ''), ('swept', P_SWEPT, '')), (waiting, self.read(d)))

    async def test_c_p22_the_nodes_spend_unconfirmed_without_a_proof(self):
        """no proof recorded: the node's revocation spend in the mempool already proves it holds the secret →
        `proven_seen`, not «can be taken now»"""
        b, cb, d, tip = await self.mined_deep()
        self.mempool_tx(b, self.to_local_spend(b, self.foreign_address(), branch='revocation'))
        self.assertEqual(('proven_seen', P_PROVEN_SEEN, ''), self.read(d))

    async def test_c_p23_redeemed_and_the_spend_back_in_the_mempool(self):
        """the REDEEMED branch: our sweep reported `swept` while mined; a reorg puts it back in the mempool → no claim"""
        b, cb, d = await self.published()
        self.read(d)  # the object sees our commitment live
        tip = b.wallet.adb.get_local_height()
        b.wallet.adb.add_verified_tx(self.txid(), TxMinedInfo(_height=tip - 150, timestamp=1, txpos=1, header_hash='00' * 32))
        spend = self.to_local_spend(b, b.wallet.get_receiving_address())
        self.mine_tx(b, spend, tip)
        TestFix1ThePageProgress.redeem(self, cb)
        self.assertEqual(ChannelState.REDEEMED, cb.get_state())
        redeemed = self.read(d)
        b.wallet.adb.add_unverified_or_unconfirmed_tx(spend.txid(), 0)
        self.assertEqual((('swept', P_SWEPT, ''), ('', '', '')), (redeemed, self.read(d)))

    async def test_c_p24_redeemed_and_the_nodes_spend_back_in_the_mempool(self):
        """review B1, the mirror of C-P23: the REDEEMED branch, the node's revocation spend of our to_local reported
        `taken` while mined; a reorg puts it back in the mempool → no claim (brief item 3: «took» only once the spender
        has a confirmation; plan v1 §2: REDEEMED, the spend back in the mempool → no line)"""
        b, cb, d = await self.published()
        self.read(d)  # the object sees our commitment live
        tip = b.wallet.adb.get_local_height()
        b.wallet.adb.add_verified_tx(self.txid(), TxMinedInfo(_height=tip - 150, timestamp=1, txpos=1, header_hash='00' * 32))
        spend = self.to_local_spend(b, self.foreign_address(), branch='revocation')
        self.mine_tx(b, spend, tip)
        TestFix1ThePageProgress.redeem(self, cb)
        self.assertEqual(ChannelState.REDEEMED, cb.get_state())
        redeemed = self.read(d)
        b.wallet.adb.add_unverified_or_unconfirmed_tx(spend.txid(), 0)
        self.assertEqual((('taken', P_TAKEN, ''), ('', '', '')), (redeemed, self.read(d)))


class TestBR297ThePageLines(_Window):
    """BR-297 (plan v1 D4, P3, P4 + check E3): [restore.open.often] from the Python property, [restore.justice] in the
    progress line"""

    read = TestThePageProgress.read

    def open_often(self, d):
        d._fs_mark()
        return d.fromStateOpenOften

    async def test_c_o1_open_often_days_from_our_local_delay(self):
        """d = max(1, ⌊local_delay / 144⌋ − 1) from OUR local_delay (the delay of the node's to_local), never
        remote_delay: 1008 / 144 → 6 days; 200 / 2016 → 1 day"""
        got = []
        for local, remote in ((1008, 144), (200, 2016)):
            self.restored(static=lambda st: dataclasses.replace(st, local_delay=local, remote_delay=remote))
            self.assertEqual((local, remote), (self.cb.cb.local_delay, self.cb.cb.remote_delay))
            got.append(self.open_often(self.details()))
        self.assertEqual([P_OFTEN_6, P_OFTEN_1], got)

    def test_c_o2_the_formula(self):
        from electrum.gui.qml.qechanneldetails import open_often_days
        self.assertEqual([1, 1, 1, 1, 2, 6, 13], [open_often_days(n) for n in (0, 5, 287, 431, 432, 1008, 2016)])

    async def test_c_o3_hidden_without_a_saved_state_and_once_closed(self):
        got = []
        self.restored(records=False, static=lambda st: dataclasses.replace(st, local_delay=1008))
        got.append(self.open_often(self.details()))
        self.restored(static=lambda st: dataclasses.replace(st, local_delay=1008))
        d = self.details()
        got.append(self.open_often(d))
        self.cb._state = ChannelState.CLOSED
        got.append(self.open_often(d))
        self.assertEqual(['', P_OFTEN_6, ''], got)

    def node_old(self):
        """the node's revoked commitment as the chain sees it, kept by restored(node_ctx=True)"""
        return self.old_ctx

    def confirm(self, b, tx, height):
        b.wallet.adb.add_transaction(tx)
        b.wallet.adb.add_verified_tx(tx.txid(), TxMinedInfo(_height=height, timestamp=1, txpos=1, header_hash='00' * 32))

    def close_state(self, cb, ctx, *, keep_watching):
        tip = self.b.wallet.adb.get_local_height()
        cb.update_onchain_state(funding_txid=self.mine.funding_outpoint.txid,
                                funding_height=TxMinedInfo(_height=tip - 200, conf=201, timestamp=1, txpos=1),
                                closing_txid=ctx.txid(),
                                closing_height=TxMinedInfo(_height=tip - 1, conf=2, timestamp=2, txpos=1),
                                keep_watching=keep_watching)

    async def test_c_j1_the_revoked_commitment_mempool_confirmed_closed_redeemed(self):
        """the node's revoked commitment: in the mempool → no justice line, open-often shown; confirmed → `justice`
        (info); CLOSED → open-often gone; our justice sweep mined; REDEEMED (the backup and its entry removed) → the same
        object still says `justice`"""
        b, cb = self.restored(node_ctx=True)
        d = self.details()
        old = self.node_old()
        b.wallet.adb.add_transaction(old)
        b.wallet.adb.add_unverified_or_unconfirmed_tx(old.txid(), 0)
        mempool = (self.read(d), bool(self.open_often(d)))
        tip = b.wallet.adb.get_local_height()
        self.confirm(b, old, tip - 1)
        confirmed = self.read(d)
        self.close_state(cb, old, keep_watching=True)
        closed = (cb.get_state(), self.read(d), self.open_often(d))
        prevout, info = cb.revoked_ctx_sweep(old)
        sweep = TestFix1ThePageProgress.signed_spend(info.txin, b.wallet.get_receiving_address())
        self.confirm(b, sweep, tip)
        swept = self.read(d)
        self.close_state(cb, old, keep_watching=False)
        self.assertEqual((ChannelState.REDEEMED, False), (cb.get_state(), self.mine.channel_id in b.channel_backups))
        self.assertEqual(((('', '', ''), True), ('justice', P_JUSTICE, ''), (ChannelState.CLOSED, ('justice', P_JUSTICE, ''), ''),
                          ('justice', P_JUSTICE, ''), ('justice', P_JUSTICE, '')),
                         (mempool, confirmed, closed, swept, self.read(d)))

    async def test_c_j2_the_nodes_latest_commitment_confirmed(self):
        b, cb = self.restored(node_ctx=True)
        d = self.details()
        self.confirm(b, self.latest_ctx, b.wallet.adb.get_local_height())
        self.assertEqual(('', '', ''), self.read(d))

    async def test_c_j3_the_node_took_its_old_to_local_by_the_delay(self):
        """plan v1 P4 + BR-324 (track justice-tails, plan v2 D3): the node's own delayed spend of its old to_local confirmed
        → «The wallet takes the funds» would be false; the BR-324 line says the node took them and the wallet did not in
        time (no cause claimed)"""
        b, cb = self.restored(node_ctx=True)
        d = self.details()
        old = self.node_old()
        tip = b.wallet.adb.get_local_height()
        self.confirm(b, old, tip - 1)
        before = self.read(d)
        info = next(v for v in self.theirs.create_sweeptxs_for_our_ctx(old).values()
                    if v is not None and v.name == 'our_ctx_to_local')
        self.confirm(b, TestFix1ThePageProgress.signed_spend(info.txin, self.foreign_address()), tip)
        self.assertEqual((('justice', P_JUSTICE, ''), ('justice_missed', P_MISSED, '')), (before, self.read(d)))

    foreign_address = staticmethod(TestFix1ThePageProgress.foreign_address)

    async def test_c_j4_over_our_withdrawn_commitment(self):
        """our commitment from the copy was published and withdrawn (the node answered), then the node publishes its
        revoked commitment and it is confirmed → `justice`, not today's «another tx closed it»"""
        b, cb = self.restored(node_ctx=True)
        out = await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
        self.assertEqual('sent', out.state)
        b._ss_withdraw(cb, 'reachable')
        d = self.details()
        self.confirm(b, self.node_old(), b.wallet.adb.get_local_height() - 1)
        self.assertEqual(('justice', P_JUSTICE, ''), self.read(d))

    async def test_c_j5_the_nodes_delayed_spend_in_the_mempool(self):
        """review B2, the mirror of C-J3 (plan v1 P4: no line only once the node's delayed-branch spend of its old
        to_local is CONFIRMED — the confirmation of that spend, not of the commitment): the spend in the mempool → still
        `justice`; mined → BR-324's `justice_missed` (track justice-tails, plan v2 D3)"""
        b, cb = self.restored(node_ctx=True)
        d = self.details()
        old = self.node_old()
        tip = b.wallet.adb.get_local_height()
        self.confirm(b, old, tip - 1)
        info = next(v for v in self.theirs.create_sweeptxs_for_our_ctx(old).values()
                    if v is not None and v.name == 'our_ctx_to_local')
        spend = TestFix1ThePageProgress.signed_spend(info.txin, self.foreign_address())
        b.wallet.adb.add_transaction(spend)
        b.wallet.adb.add_unverified_or_unconfirmed_tx(spend.txid(), 0)
        pending = self.read(d)
        self.confirm(b, spend, tip)
        self.assertEqual((('justice', P_JUSTICE, ''), ('justice_missed', P_MISSED, '')), (pending, self.read(d)))

    async def test_c_j6_the_nodes_delayed_spend_reorged_back(self):
        """BR-324 (track justice-tails, plan v2 §3): the node's delayed spend confirmed → `justice_missed`; a reorg puts it
        back in the mempool → `justice` again (the line needs the spend's confirmation, not its memory)"""
        b, cb = self.restored(node_ctx=True)
        d = self.details()
        old = self.node_old()
        tip = b.wallet.adb.get_local_height()
        self.confirm(b, old, tip - 1)
        info = next(v for v in self.theirs.create_sweeptxs_for_our_ctx(old).values()
                    if v is not None and v.name == 'our_ctx_to_local')
        spend = TestFix1ThePageProgress.signed_spend(info.txin, self.foreign_address())
        self.confirm(b, spend, tip)
        missed = self.read(d)
        b.wallet.adb.add_unverified_or_unconfirmed_tx(spend.txid(), 0)
        self.assertEqual((('justice_missed', P_MISSED, ''), ('justice', P_JUSTICE, '')), (missed, self.read(d)))

    async def test_c_d1_can_delete_follows_the_core_rule(self):
        """BR-322 (track justice-tails, plan v2 §3 #3): the page's `canDelete` (the overflow menu and «Delete channel») —
        the node's revoked commitment confirmed, its to_local unspent → False; our justice sweep of it confirmed → True;
        before any of it → True (today). Our to_remote is back all the while: it counts as well (BR-770)"""
        b, cb = self.restored(node_ctx=True)
        d = self.details()
        before = d.canDelete
        old = self.node_old()
        tip = b.wallet.adb.get_local_height()
        self.confirm(b, old, tip - 1)
        (to_remote,) = [v for v in cb.create_sweeptxs_for_their_ctx(old).values() if v.name == 'their_ctx_to_remote_backup']
        self.confirm(b, TestFix1ThePageProgress.signed_spend(to_remote.txin, b.wallet.get_receiving_address()), tip - 1)
        pending = d.canDelete
        sweep = TestFix1ThePageProgress.signed_spend(cb.revoked_ctx_sweep(old)[1].txin, b.wallet.get_receiving_address())
        self.confirm(b, sweep, tip)
        self.assertEqual((True, False, True), (before, pending, d.canDelete))


class TestTheSignedFloor(_Window):
    """BR-306 (plan v1 D5): a txid this wallet signed from a copy stays closed on the transaction page after its entry
    is gone — the backup removed (twice, around a re-import), REDEEMED, a newer signature"""

    tx_page = TestTheTransactionPage.tx_page

    def gated(self, txid):
        """(canBroadcast, line, export, broadcasts) of the transaction page of `txid`"""
        t = self.tx_page(txid)
        broadcasts = []
        with mock.patch.object(self.qw, 'broadcast', lambda tx: broadcasts.append(tx)):
            t.broadcast()
        return t.canBroadcast, t.savedStateText, t.getSerializedTx(), broadcasts

    def floor_signed(self, b):
        return _core._plain_db(b.db.get_dict('imported_channel_floor')).get(self.mine.channel_id.hex(), {}).get('signed')

    async def test_c_t4_removed_reimported_removed_again(self):
        """the brief's sequence: withdraw → remove the backup → the server reports the revoked commitment again, it drops
        to LOCAL → the line names the NODE, Broadcast impossible, export empty; the same after a re-import and a second
        removal; the floor keeps the txid once"""
        for why, line in (('proof', P_PROVEN), ('stale', P_KEPT)):  # BR-321: the floor line names no reason
            with self.subTest(why=why):
                b, cb = self.restored()
                node = bytes(cb.node_id)
                b.lnpeermgr.get_node_alias = lambda node_id: NODE if bytes(node_id) == node else None
                await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
                txid = self.txid()
                if why == 'proof':
                    b.db.get_dict('imported_channel_proofs')[self.mine.channel_id.hex()] = {
                        'ts': 1, 'nrn': self.clean.ctn + 1, 'ctn': self.clean.ctn}
                else:
                    stale = _core.TestK2K3EvidenceOverAPublishedCommitment.of_kind(self.clean, 'stale')
                    self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource(
                        'records', (self.pkg(self.a, self.mine, stale.to_bytes(), seq=8),)), False)]
                await b.close_channel_from_saved_state(self.mine.channel_id, trigger='retry')
                b.remove_channel_backup(self.mine.channel_id)
                reason = 'proven' if why == 'proof' else 'stale'
                kept = [{'txid': txid, 'reason': reason, 'node': node.hex()}]
                after_first = self.floor_signed(b)
                b.wallet.adb.add_transaction(self.mine.force_close_tx())  # re-learned, then dropped: LOCAL
                first = self.gated(txid)
                b.import_channel_backup_packages([self.pkg(self.a, self.mine, self.clean.to_bytes(), seq=7)])
                self.assertIsNone(b._ss_entry(self.mine.channel_id.hex())['published'])
                reimported = self.gated(txid)
                b.remove_channel_backup(self.mine.channel_id)
                second = self.gated(txid)
                want = (False, line, [], [])
                self.assertEqual((kept, want, want, want, kept),
                                 (after_first, first, reimported, second, self.floor_signed(b)))

    async def test_c_t5_the_redeemed_removal_keeps_the_txid(self):
        """the REDEEMED auto-removal pops a LIVE entry: its txid is kept with the reason `closed`"""
        b, cb = self.restored()
        await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
        txid = self.txid()
        TestFix1ThePageProgress.redeem(self, cb)
        self.assertEqual((False, [{'txid': txid, 'reason': 'closed', 'node': bytes(cb.node_id).hex()}]),
                         (self.mine.channel_id in b.channel_backups, self.floor_signed(b)))

    async def test_br321_a_reachable_withdraw_then_the_copy_removed(self):
        """BR-321 (track backup-texts-batch): the node answered (withdrawn `reachable`), the person removed the copy, a
        server reports the commitment again (LOCAL) — the line names no «Request Force-close» (the copy is gone) and stays
        non-empty: Broadcast and Share stay closed, the slot refuses"""
        b, cb = self.restored()
        await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
        txid = self.txid()
        raw = Transaction(b._ss_entry(self.mine.channel_id.hex())['published']['raw'])
        b._ss_withdraw(cb, 'reachable')
        b.remove_channel_backup(self.mine.channel_id)
        b.wallet.adb.add_transaction(raw)  # the server reports it again; LOCAL
        self.assertEqual((TX_HEIGHT_LOCAL, [{'txid': txid, 'reason': 'reachable', 'node': bytes(cb.node_id).hex()}],
                          (False, P_KEPT, [], [])),
                         (b.wallet.adb.get_tx_height(txid).height(), self.floor_signed(b), self.gated(txid)))

    async def test_c_t7_a_newer_signature_over_a_withdrawn_one(self):
        """plan v1 P2 (W3): our commitment withdrawn as `newer`, a newer clean state imported and closed again — a new
        txid; the old one is kept in the floor and its page stays closed"""
        b, cb = self.restored()
        await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
        old_txid = self.txid()
        old = Transaction(b._ss_entry(self.mine.channel_id.hex())['published']['raw'])
        b._ss_withdraw(cb, 'newer')
        self.pay(self.mine, self.theirs, 7)
        newer = self.clean_record(self.mine)
        self.sources[:] = [SavedStateReading('file://a', True, ChannelBackupSource(
            'records', (self.pkg(self.a, self.mine, newer.to_bytes(), seq=8),)), False)]
        b.import_channel_backup_packages([self.pkg(self.a, self.mine, newer.to_bytes(), seq=8)])
        out = await b.close_channel_from_saved_state(self.mine.channel_id, trigger='person')
        self.assertEqual(('sent', self.mine.force_close_tx().txid()), (out.state, out.txid))
        self.assertNotEqual(old_txid, out.txid)
        node = bytes(cb.node_id).hex()
        self.assertEqual([{'txid': old_txid, 'reason': 'newer', 'node': node}], self.floor_signed(b))
        b.wallet.adb.add_transaction(old)  # the server reports the old one again; LOCAL
        self.assertEqual((False, P_KEPT, [], []), self.gated(old_txid))  # BR-321: no «try again» for a kept txid
