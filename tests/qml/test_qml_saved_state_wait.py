"""Platurum, track state-restore-ui-2 (BR-302 = slice 2 of «close it yourself from the saved state»: the WAIT), plan v2 +
edits E1–E5 of its check v2: the offer of the three choices, the sheet's object (SavedStateChoice), the deadline line of
the channel page, the restore rows and the list of backup files (О15), the notifier and the «while open» timer — on the
REAL core.

Behaviour, real objects: the new phone B of tests/test_channel_state_restore._Restore (LNWallet over an Electrum wallet,
a restored backup of a real channel with a clean saved state), QEWallet, QEChannelDetails, QEChannelBackupRestore,
QESavedStateChoice, SavedStateNotifier, SavedStateWake. Replaced, and only that (as in _Restore and
test_qml_close_from_state._Window): the funding output, the request to the node (off / on), the broadcast (a recorder),
network.is_connected, the node's alias, run_from_another_thread (to the cell's own loop); here also the notifier's
posts (recorders; a stand-in shade where the cell says so) and the timer's clock and post.
Expected values: the English texts typed by hand from the plan's key list (§3), the owner's deadlines (86400, 604800
s), the plan's code tables (D4, D9′, D10′), counters, channel ids, A's own force_close_tx(). Dates are written with
time.strftime by hand (the shape of util.format_time: «YYYY-MM-DD HH:MM», local time).
The QML scenes of the sheet are in test_qml_saved_state_wait_scene.py.
"""
import asyncio
import time
import weakref

from PyQt6.QtCore import QCoreApplication, QThread

from electrum import util
from electrum.lnchannel import ChannelState
from electrum.util import TxMinedInfo
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.lnutil import REMOTE
from electrum.lnworker import SavedStateOutcome, ChannelBackupPeerUnreachable, SavedStateReading
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml import qeapp
from electrum.gui.qml.qechanneldetails import QEChannelDetails

from .. import test_channel_state_restore as _core
from .test_qml_close_from_state import (_Window, NODE, T_NO_NETWORK, T_HISTORY, T_REACHABLE, T_STALE, T_NO_SOURCE,
                                        P_SENT, T_UNKNOWN, T_NEWER)
from .qt_util import delete_qobject

T_PROXY = ('A proxy is on in the network settings: it can make a working node look silent, so the wallet does not close '
           'the channel by itself. It still asks Kestrel to close it. Turn the proxy off, or close the channel yourself.')
T_NEWER_DEADLINE = ('A newer saved state of this channel was found in a backup file: it was used after you chose the '
                    'wait. The wallet waits: add the newest backup file or check the files on the restore page.')
# BR-260 (track cloud-place, plan v2 D6): a place is removed in Settings, not on the restore page
T_UNREAD_DEADLINE = ("A backup file — one in the list on the restore page, or this wallet's own backup place — cannot be "
                     "read now. Check access to it, or remove a backup you no longer have: a file from the list on the "
                     "restore page, a place in Settings → Channel backup; the wallet tries again each time it is opened.")
T_EARLIER = 'A later deadline is already set: the wallet keeps it.'
T_USUAL = 'Comes back the usual way: the wallet asks the node to close the channel'
T_DEP_ONLY = ('This is the only backup file the wallet checks before it closes the channel by itself: without it the '
              'wallet does not close the channel by itself until you add a backup file again.')
T_DEP_UNREADABLE_STUCK = ('This file cannot be read now: while it is in the list, the wallet does not close the channel by '
                          'itself, and removing it does not let the wallet close the channel by itself either. Add a '
                          'backup file that can be read, or give the wallet access to this one.')
# BR-314 (track backup-texts-batch): another listed file cannot be read either — the order of the steps, and the risk
T_DEP_UNREADABLE_OTHERS = ('This file and another file in the list cannot be read now: while either is in the list, the '
                           'wallet does not close the channel by itself, and removing only this one does not change '
                           'that. Give the wallet access to these files, or first add a backup file that can be read and '
                           'then remove the ones that cannot be read. Without them, the wallet closes the channel at the '
                           'deadline without checking them — if one of them holds a newer copy of the channel, the node '
                           'can take everything in it.')
T_DEP_UNREADABLE = ('This file cannot be read now: while it is in the list, the wallet does not close the channel by '
                    'itself. Without it, the wallet closes the channel at the deadline without checking this file — if '
                    'the file holds a newer copy of the channel, the node can take everything in it.')
T_NOT_READ = 'Not read yet'
AUTH_WAIT = 'Let the wallet close the channel by itself at the deadline?'
AUTH_NOW = 'Close the channel from the saved copy?'


def hm(ts):
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(int(ts)))


def T_BEFORE(when, deadline):
    return f'We will close the channel ourselves {when} ({hm(deadline)}) if Kestrel does not answer.'


def T_BEFORE_PROXY(when, deadline):  # BR-318 (a) (track backup-texts-batch)
    return (f'A proxy is on in the network settings, so {when} ({hm(deadline)}) the wallet will only ask Kestrel to close '
            f'the channel. It closes the channel by itself only if the proxy is off by then and Kestrel does not answer.')


T_PASSED = ('The deadline has passed: the wallet closes the channel from the saved copy at its next check, if Kestrel '
            'still does not answer.')
# BR-437 (track texts-batch-3): passed, the run has not answered yet, a proxy on — the run only asks the node
T_PASSED_PROXY = ('The deadline has passed. A proxy is on in the network settings, so at its next check the wallet will '
                  'only ask Kestrel to close the channel. It closes the channel by itself only if the proxy is off by then '
                  'and Kestrel does not answer.')


def T_HELD(reason):
    return f'The deadline has passed, but the wallet did not close the channel by itself: {reason} It tries again each time it is opened.'


def T_SAVED(ts):
    return f'State saved {hm(ts)}'


def N_SENT(wallet, delay):
    days = -(-delay // 144)
    return (f'Wallet “{wallet}”: the channel with Kestrel is being closed from the saved copy. Closing transaction sent. '
            f'Your funds can be taken in about {days} {"day" if days == 1 else "days"} ({delay} blocks) after it is in a '
            f'block. The wallet takes your part while it is open: open it then.')


def N_NOT_ACCEPTED(wallet):
    return (f'Wallet “{wallet}”: the closing transaction of the channel with Kestrel from the saved copy is signed, but '
            f'the network has not accepted it yet. The wallet sends it again each time it is opened.')


def N_REFUSED(wallet, reason):
    return f'Wallet “{wallet}”: the channel with Kestrel was not closed from the saved copy: {reason}'


class _Wait(_Window):

    two_channels = _core.TestBR302TheWait.two_channels

    def restored_two(self):
        """B with TWO restored channels of one node (the F-a group), each with a clean saved state"""
        a, pairs, b, cb = self.two_channels()
        for m in pairs:
            b.channel_backups[m.channel_id]._state = ChannelState.FUNDED
        b.lnpeermgr.get_node_alias = lambda node_id: NODE
        loop = asyncio.get_running_loop()
        b.wallet.network.run_from_another_thread = lambda coro, **kw: asyncio.run_coroutine_threadsafe(coro, loop).result()
        adb = b.wallet.adb
        real_add = adb.add_transaction
        adb.add_transaction = lambda tx, **kw: real_add(tx, allow_unrelated=True)
        from electrum.gui.qml.qewallet import QEWallet
        qw = QEWallet(b.wallet)
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        self.a, self.pairs, self.b, self.cb, self.qw = a, pairs, b, cb, qw
        self.mine = pairs[0]
        return b, cb

    def details_of(self, cid):
        d = QEChannelDetails()
        self.addCleanup(delete_qobject, d)
        self.addCleanup(d.unregister_callbacks)
        d.wallet = self.qw
        d.channelid = cid.hex()
        return d

    def sheet(self, cids, since):
        s = crm.QESavedStateChoice()
        self.addCleanup(delete_qobject, s)
        s.setup(self.qw, [c.hex() for c in cids], since)
        return s

    def asked(self, obj):
        got = []
        obj.authRequired.connect(lambda method, message: got.append((method, message)))
        return got

    def restore(self):
        r = crm.QEChannelBackupRestore()
        self.addCleanup(delete_qobject, r)
        self.addCleanup(r.stop)
        r.wallet = self.qw
        return r


class TestTheOffer(_Wait):
    """C-O1 (plan v2 D4, V5): what the one message offers — by value, every branch of the rule"""

    async def test_c_o1_every_branch(self):
        b, cb = self.restored()
        cid, since = self.mine.channel_id, time.time() - 1
        o = crm.saved_state_offer(b, [cid], since)
        self.assertEqual(('choose', '', [True], ['1d', '7d'], NODE), (o['mode'], o['line'], [r['takes'] for r in o['rows']],
                                                                    o['waits'], o['name']))
        with self.subTest('no network'):
            b.network.is_connected = lambda: False
            o = crm.saved_state_offer(b, [cid], since)
            self.assertEqual(('none', T_NO_NETWORK, 1), (o['mode'], o['line'], len(o['rows'])))
            b.network.is_connected = lambda: True
        with self.subTest('history'):
            real = b.wallet.is_up_to_date
            b.wallet.is_up_to_date = lambda: False
            o = crm.saved_state_offer(b, [cid], since)
            self.assertEqual(('none', T_HISTORY), (o['mode'], o['line']))
            b.wallet.is_up_to_date = real
        with self.subTest('no saved state: no message'):
            h = cid.hex()
            records = b._ss_entry(h)['records']
            b._ss_update(h, lambda e: e.__setitem__('records', []))
            o = crm.saved_state_offer(b, [cid], since)
            self.assertEqual([], o['rows'])
            b._ss_update(h, lambda e: e.__setitem__('records', records))
        with self.subTest('the node answered since the request'):
            b._ss_note_reach(bytes(cb.node_id))
            o = crm.saved_state_offer(b, [cid], since)
            self.assertEqual(('none', T_REACHABLE), (o['mode'], o['line']))

    async def test_c_o1_a_stale_winner_offers_nothing(self):
        self.restored(kind='stale')
        s = self.sheet([self.mine.channel_id], time.time() - 1)
        self.assertEqual(('none', False, [T_STALE], ''), (s.mode, s.canChoose, [r['reason'] for r in s.rows], s.line))


class TestTheSurfaces(_Wait):
    """C-O2 (D5 a), C-O3 / C-O3b (D5 b, V11, V14): where the message opens"""

    async def test_c_o2_the_restore_batch_groups_by_the_remote_node(self):
        b, cb = self.restored_two()
        r = self.restore()
        c0, c1 = [m.channel_id for m in self.pairs]
        seen = []
        r.requestsDone.connect(lambda: seen.append(r.choiceGroups))
        r._batch_ts = time.time() - 1
        r._on_request_done(c0.hex(), crm.REQUEST_OFFLINE)
        r._on_request_done(c1.hex(), crm.REQUEST_OFFLINE)
        self.assertEqual([], seen)  # nothing before the batch ends
        r._on_request_done('', '')
        self.assertEqual([[{'cids': [c0.hex(), c1.hex()], 'since': r._batch_ts}]], seen)
        with self.subTest('a delivered request and a channel without a saved state are not offered'):
            b._ss_update(c1.hex(), lambda e: e.__setitem__('records', []))
            r._batch_offline = []
            r._on_request_done(c0.hex(), crm.REQUEST_SENT)
            r._on_request_done(c1.hex(), crm.REQUEST_OFFLINE)
            r._on_request_done('', '')
            self.assertEqual([], seen[-1])

    async def test_c_o3_the_dialog_offers_on_the_gui_thread(self):
        b, cb = self.restored()
        d = self.details()
        offered, failed = [], []
        app_thread = QCoreApplication.instance().thread()
        d.savedStateOffered.connect(lambda cid, since: offered.append((cid, since, QThread.currentThread() == app_thread)))
        d.channelCloseFailed.connect(lambda m: failed.append(m))
        node_id = cb.node_id

        def unreachable(coro, **kw):
            coro.close()
            raise ChannelBackupPeerUnreachable(node_id)
        b.wallet.network.run_from_another_thread = unreachable
        t0 = time.time()
        d.do_close_channel.__wrapped__(d, 'remote_force')
        await self.until(lambda: offered)
        self.assertEqual(([self.mine.channel_id.hex()], True, True,
                          [f'{NODE} did not answer. Try again later.'], False),
                         ([o[0] for o in offered], t0 <= offered[0][1] <= time.time(), offered[0][2], failed,
                          d.isClosing))
        with self.subTest('no saved state: the text, no offer'):
            b._ss_update(self.mine.channel_id.hex(), lambda e: e.__setitem__('records', []))
            d._fs_mark()
            offered.clear()
            failed.clear()
            d.do_close_channel.__wrapped__(d, 'remote_force')
            await self.until(lambda: failed)
            await self.until(lambda: False, timeout=0.3)
            self.assertEqual(([], [f'{NODE} did not answer. Try again later.']), (offered, failed))

    async def test_c_o3b_the_object_gone_before_the_delivery(self):
        b, cb = self.restored()
        d = self.details(cleanup=False)
        offered = []
        d.savedStateOffered.connect(lambda cid, since: offered.append(cid))
        crm.relay().deliver.emit(weakref.ref(d), '_offline_done', (time.time(),))
        d.unregister_callbacks()
        delete_qobject(d)
        await self.until(lambda: False, timeout=0.3)  # the relay drops it: no emit, no exception
        self.assertEqual([], offered)


class TestTheOfflineNote(_Wait):
    """frames R2-F4: once the wallet asks the node by itself (the timer, the return, the load), a reach after the page's
    «did not answer» note makes the note untrue — the page drops it; a reach before the note does not"""

    async def test_c_o4_a_later_reach_outdates_offline(self):
        b, cb = self.restored()
        cid, node = self.mine.channel_id, bytes(cb.node_id)
        d = self.details()
        b._ss_note_reach(node)  # a reach BEFORE the note
        await self.until(lambda: False, timeout=0.05)
        crm.note_request(self.path(), cid, crm.REQUEST_OFFLINE)
        self.assertEqual('offline', d.backupRequestState)
        b._ss_note_reach(node)  # the node answered AFTER the note
        self.assertEqual('', d.backupRequestState)


class TestTheSheet(_Wait):
    """C-A1…A3 (D6′, V2, V6): the order ack → auth → re-check → core call → event; later-only waits"""

    async def test_c_a1_a_wait_needs_the_authentication(self):
        b, cb = self.restored()
        cid = self.mine.channel_id
        other = self.details()  # the page's object: it hears the core's event
        s = self.sheet([cid], time.time() - 1)
        asked = self.asked(s)
        s.wait('1d')
        s.authCancel()
        await self.until(lambda: False, timeout=0.2)
        self.assertEqual(([('wallet', AUTH_WAIT)], None), (asked, b._ss_entry(cid.hex())['choice']))
        s.wait('1d')
        s.authProceed()
        choice = b._ss_entry(cid.hex())['choice']
        self.assertEqual(('1d', 86400), (choice['kind'], choice['deadline_ts'] - choice['ts']))
        expected = T_BEFORE('in about 1 day', choice['deadline_ts'])
        await self.until(lambda: other.fromStateDeadline == expected)
        self.assertEqual(([expected], True, expected), (s.results, s.done, other.fromStateDeadline))

    async def test_c_a1_the_node_answers_during_the_authentication(self):
        """check-v1 F6: the reach between the offer and the proceed writes nothing"""
        b, cb = self.restored()
        cid = self.mine.channel_id
        s = self.sheet([cid], time.time() - 1)
        self.assertEqual('choose', s.mode)
        s.wait('7d')
        b._ss_note_reach(bytes(cb.node_id))
        s.authProceed()
        self.assertEqual((None, [], 'none', T_REACHABLE), (b._ss_entry(cid.hex())['choice'], s.results, s.mode, s.line))

    async def test_c_a2_close_now_runs_the_person_s_path_per_channel(self):
        b, cb = self.restored_two()
        calls = []
        real = b.close_channel_from_saved_state

        async def spy(cid, *, trigger='person', now=None):
            calls.append((cid, trigger))
            return await real(cid, trigger=trigger, now=now)
        b.close_channel_from_saved_state = spy
        c0, c1 = [m.channel_id for m in self.pairs]
        s = self.sheet([c0, c1], time.time() - 1)
        asked = self.asked(s)
        s.closeNow()
        s.authProceed()
        await self.until(lambda: s.done, timeout=30)
        self.assertEqual(([('wallet', AUTH_NOW)], [(c0, 'person'), (c1, 'person')],
                          sorted(m.force_close_tx().txid() for m in self.pairs), 2),
                         (asked, calls, sorted(self.broadcast), len(s.results)))

    async def test_c_a4_the_amount_of_one_channel(self):
        """frames F1: the single-channel warning speaks of «your part shown above» — the sheet shows it (a QEAmount, the
        core's own to_local of the check); a group shows no figure"""
        b, cb = self.restored_two()
        c0, c1 = [m.channel_id for m in self.pairs]
        one = self.sheet([c0], time.time() - 1)
        want = b.check_close_from_saved_state(c0).to_local_sat
        self.assertEqual((True, want, True), (one.amountShown, one.amount.satsInt, want > 0))
        both = self.sheet([c0, c1], time.time() - 1)
        self.assertEqual((False, 0), (both.amountShown, both.amount.satsInt))

    async def test_c_a3_only_a_later_wait(self):
        b, cb = self.restored()
        cid = self.mine.channel_id
        now = time.time()
        b.set_saved_state_choice(cid, '7d', now=now - 10)
        s = self.sheet([cid], 0)
        asked = self.asked(s)
        self.assertEqual(('wait', False, True), (s.mode, s.canWait1d, s.canWait7d))
        s.wait('1d')  # not offered: nothing asked, nothing written
        self.assertEqual(([], int(now - 10) + 604800), (asked, b._ss_entry(cid.hex())['choice']['deadline_ts']))
        b.cancel_saved_state_choice(cid)
        b.set_saved_state_choice(cid, '1d', now=now - 10)
        s = self.sheet([cid], 0)
        self.assertEqual(('wait', True, True), (s.mode, s.canWait1d, s.canWait7d))
        self.assertEqual(T_EARLIER, crm.wait_result_text('earlier', None, NODE, now))


class TestTheDeadlineLine(_Wait):
    """C-D1…D3 (D7′, V8, V9, V10)"""

    async def test_c_d1_the_texts(self):
        b, cb = self.restored()
        cid, t0 = self.mine.channel_id, 1_800_000_000
        d = self.details()
        b.set_saved_state_choice(cid, '1d', now=t0)
        d._fs_mark()
        d._now = lambda: t0
        self.assertEqual(T_BEFORE('in about 1 day', t0 + 86400), d.fromStateDeadline)
        d._now = lambda: t0 + 3600
        self.assertEqual(T_BEFORE('in about 23 hours', t0 + 86400), d.fromStateDeadline)
        d._now = lambda: t0 + 86400
        self.assertEqual(T_PASSED, d.fromStateDeadline)
        cases = [('newer', True, T_NEWER_DEADLINE), ('proxy', True, T_PROXY), ('unread', True, T_UNREAD_DEADLINE),
                 ('our_network', True, T_NO_NETWORK), ('our_network', False, T_HISTORY), ('no_source', True, T_NO_SOURCE),
                 ('a_code_of_tomorrow', True, T_UNKNOWN('a_code_of_tomorrow'))]
        real = b.wallet.is_up_to_date
        for code, up, reason in cases:
            with self.subTest(code=code, up=up):
                note = {'ts': t0 + 86400, 'trigger': 'deadline', 'refusal': code, 'state': None}
                b._ss_update(cid.hex(), lambda e: e.__setitem__('auto', note))
                b.wallet.is_up_to_date = lambda: up
                d._fs_mark()
                self.assertEqual(T_HELD(reason), d.fromStateDeadline)
        b.wallet.is_up_to_date = real

    async def test_br318a_before_the_deadline_behind_a_proxy(self):
        """BR-318 (a) (track backup-texts-batch): with a proxy on, the deadline run only asks the node
        (lnworker._ss_deadline_behind_proxy), so the line before the deadline does not promise a closing; with the proxy
        off again, the usual line"""
        b, cb = self.restored()
        cid, t0 = self.mine.channel_id, 1_800_000_000
        d = self.details()
        b.set_saved_state_choice(cid, '1d', now=t0)
        d._now = lambda: t0 + 3600
        b.network.proxy.enabled = True
        d._fs_mark()
        behind = d.fromStateDeadline
        b.network.proxy.enabled = False
        d._fs_mark()
        plain = d.fromStateDeadline
        self.assertEqual((T_BEFORE_PROXY('in about 23 hours', t0 + 86400), T_BEFORE('in about 23 hours', t0 + 86400)),
                         (behind, plain))

    async def test_br437_after_the_deadline_behind_a_proxy(self):
        """BR-437 (track texts-batch-3; was BR-318 a's «…_unchanged» cell): once the deadline has passed and the run has
        not answered yet, with a proxy on, the channel page's line says the wallet will only ask the node (the run behind
        a proxy only asks it); with the proxy off, the usual «passed» line; after the run held with the refusal `proxy`
        it is the held line with the proxy reason"""
        b, cb = self.restored()
        cid, t0 = self.mine.channel_id, 1_800_000_000
        d = self.details()
        b.set_saved_state_choice(cid, '1d', now=t0)
        b.network.proxy.enabled = True
        d._now = lambda: t0 + 86400
        d._fs_mark()
        passed = d.fromStateDeadline
        b.network.proxy.enabled = False
        d._fs_mark()
        plain = d.fromStateDeadline
        b.network.proxy.enabled = True
        note = {'ts': t0 + 86400, 'trigger': 'deadline', 'refusal': 'proxy', 'state': None}
        b._ss_update(cid.hex(), lambda e: e.__setitem__('auto', note))
        d._fs_mark()
        held = d.fromStateDeadline
        b.network.proxy.enabled = False
        self.assertEqual((T_PASSED_PROXY, T_PASSED, T_HELD(T_PROXY)), (passed, plain, held))

    async def test_br437_b_the_restore_row_after_the_deadline_behind_a_proxy(self):
        """BR-437 (track texts-batch-3): the restore page's row line (QEChannelBackupRestore.saved_text) after the
        deadline, the run not answered yet — with a proxy on, the wallet will only ask the node; with the proxy off, the
        usual «passed» line"""
        b, cb = self.restored()
        cid, t0 = self.mine.channel_id, 1_800_000_000
        r = self.restore()
        b.set_saved_state_choice(cid, '1d', now=t0)
        r._now = lambda: t0 + 86400 + 60
        b.network.proxy.enabled = True
        behind = r.saved_text(cid)
        b.network.proxy.enabled = False
        plain = r.saved_text(cid)
        self.assertEqual((T_PASSED_PROXY, T_PASSED), (behind, plain))

    async def test_br437_c_the_sheet_s_rows_after_the_deadline_behind_a_proxy(self):
        """BR-437 (track texts-batch-3): the rows of the sheet «{node} does not answer» (QESavedStateChoice.rows) of a
        channel whose deadline has passed, the run not answered yet — with a proxy on, the row says the wallet will only
        ask the node; with the proxy off, the usual «passed» line"""
        b, cb = self.restored()
        cid, t0 = self.mine.channel_id, 1_800_000_000
        b.set_saved_state_choice(cid, '1d', now=t0)
        s = self.sheet([cid], 0)
        s._now = lambda: t0 + 86400 + 60
        b.network.proxy.enabled = True
        behind = [row['reason'] for row in s.rows]
        b.network.proxy.enabled = False
        plain = [row['reason'] for row in s.rows]
        self.assertEqual(([T_PASSED_PROXY], [T_PASSED]), (behind, plain))

    async def test_br433_a_the_restore_row_behind_a_proxy(self):
        """BR-433 (track texts-batch-2): the restore page's row line (QEChannelBackupRestore.saved_text) before the
        deadline — with a proxy on, the wallet will only ask the node (as the channel page's line, BR-318 a); with the
        proxy off again, the usual line"""
        b, cb = self.restored()
        cid, t0 = self.mine.channel_id, 1_800_000_000
        r = self.restore()
        b.set_saved_state_choice(cid, '1d', now=t0)
        r._now = lambda: t0 + 3600
        b.network.proxy.enabled = True
        behind = r.saved_text(cid)
        b.network.proxy.enabled = False
        plain = r.saved_text(cid)
        self.assertEqual((T_BEFORE_PROXY('in about 23 hours', t0 + 86400), T_BEFORE('in about 23 hours', t0 + 86400)),
                         (behind, plain))

    async def test_br433_b_the_sheet_s_rows_behind_a_proxy(self):
        """BR-433 (track texts-batch-2): the rows of the sheet «{node} does not answer» (QESavedStateChoice.rows) of a
        channel that already waits — with a proxy on, the row's deadline line says the wallet will only ask; with the
        proxy off again, the usual line"""
        b, cb = self.restored()
        cid, t0 = self.mine.channel_id, 1_800_000_000
        b.set_saved_state_choice(cid, '1d', now=t0)
        s = self.sheet([cid], 0)
        s._now = lambda: t0 + 3600
        b.network.proxy.enabled = True
        behind = [row['reason'] for row in s.rows]
        b.network.proxy.enabled = False
        plain = [row['reason'] for row in s.rows]
        self.assertEqual(('wait', [T_BEFORE_PROXY('in about 23 hours', t0 + 86400)],
                          [T_BEFORE('in about 23 hours', t0 + 86400)]), (s.mode, behind, plain))

    async def test_br433_c_the_line_after_the_wait_behind_a_proxy(self):
        """BR-433 (track texts-batch-2): the sheet's result line after a wait was chosen (wait_result_text via
        QESavedStateChoice.do_wait) — with a proxy on, it says the wallet will only ask the node; the same choice made
        with the proxy off says the usual line"""
        b, cb = self.restored()
        cid = self.mine.channel_id
        b.network.proxy.enabled = True
        s = self.sheet([cid], time.time() - 1)
        s.wait('1d')
        s.authProceed()
        deadline = b._ss_entry(cid.hex())['choice']['deadline_ts']
        behind = (list(s.results), s.done)
        b.cancel_saved_state_choice(cid)
        b.network.proxy.enabled = False
        s2 = self.sheet([cid], time.time() - 1)
        s2.wait('1d')
        s2.authProceed()
        deadline2 = b._ss_entry(cid.hex())['choice']['deadline_ts']
        self.assertEqual((([T_BEFORE_PROXY('in about 1 day', deadline)], True),
                          ([T_BEFORE('in about 1 day', deadline2)], True)),
                         (behind, (list(s2.results), s2.done)))

    async def test_c_d2_do_not_close_by_itself(self):
        b, cb = self.restored()
        cid = self.mine.channel_id
        d = self.details()
        b.set_saved_state_choice(cid, '7d', now=time.time())
        d._fs_mark()
        self.assertNotEqual('', d.fromStateDeadline)
        d.cancelSavedStateChoice()
        self.assertEqual((None, ''), (b._ss_entry(cid.hex())['choice'], d.fromStateDeadline))

    async def test_c_d3_a_reach_clears_both_lines_by_itself(self):
        """acceptance 3 and the check's predicted break: one reach, two waiting channels, both lines go without a reopen"""
        b, cb = self.restored_two()
        ds = [self.details_of(m.channel_id) for m in self.pairs]
        for m in self.pairs:
            b.set_saved_state_choice(m.channel_id, '1d', now=time.time())
        await self.until(lambda: all(d.fromStateDeadline for d in ds))
        b._ss_note_reach(bytes(cb.node_id))
        await self.until(lambda: not any(d.fromStateDeadline for d in ds), timeout=3)
        self.assertEqual(['', ''], [d.fromStateDeadline for d in ds])


class TestTheRestoreRows(_Wait):
    """C-R1, C-R2 (D8, V9, V10)"""

    async def test_c_r1_the_second_line(self):
        b, cb = self.restored()
        cid, t0 = self.mine.channel_id, 1_800_000_000
        r = self.restore()
        r._now = lambda: t0
        state_before = r.state_text(cid)
        self.assertEqual((T_SAVED(1_700_000_123), 'Open · needs a request to close'), (r.saved_text(cid), state_before))
        b.set_saved_state_choice(cid, '1d', now=t0)
        self.assertEqual((T_BEFORE('in about 1 day', t0 + 86400), state_before), (r.saved_text(cid), r.state_text(cid)))
        b.cancel_saved_state_choice(cid)
        out = await b.close_channel_from_saved_state(cid, trigger='person')
        self.assertEqual(('sent', P_SENT), (out.state, r.saved_text(cid)))
        b._ss_update(cid.hex(), lambda e: (e.__setitem__('published', None), e.__setitem__('records', [])))
        self.assertEqual(T_USUAL, r.saved_text(cid))

    async def test_c_r2_the_list_hears_a_deadline_run(self):
        b, cb = self.restored()
        r = self.restore()
        changed = []
        r.changed.connect(lambda: changed.append(1))
        util.trigger_callback('saved_state', b.wallet, self.mine.channel_id, SavedStateOutcome(refusal='proxy'))
        await self.until(lambda: changed)
        self.assertEqual(1, len(changed))


class TestTheSourceList(_Wait):
    """C-S15, C-S16 (D11′, V12): the list of backup files, «depends», the one deletion"""

    async def test_c_s15_rows_and_depends(self):
        b, cb = self.restored()
        cid, h = self.mine.channel_id, self.mine.channel_id.hex()
        r = self.restore()
        row = lambda: r.sources[0]
        self.assertEqual(('a.txt', T_NOT_READ, False, ''), (row()['name'], row()['read'], row()['depends'],
                                                             row()['dependsText']))
        b.set_saved_state_choice(cid, '7d', now=time.time())
        # fix1 decision 1 (A1 = B2): never read → it may be the only file that carries the channel
        self.assertEqual((True, T_DEP_ONLY), (row()['depends'], row()['dependsText']))
        t, rd, fail = 1_800_000_000, f'Read {hm(1_800_000_000)}', f'Could not be read {hm(1_800_000_000)}'
        shapes = [(t, True, [h], T_DEP_ONLY, rd),               # read, carries it, no other file: the only check
                  (t, False, [], T_DEP_UNREADABLE_STUCK, fail),   # the only file, unreadable: removal unblocks nothing
                  (t, False, ['00' * 32], T_DEP_UNREADABLE_STUCK, fail),  # (fix2 B-N1: then `no_source`)
                  (t, True, ['00' * 32], '', rd),                  # read, carries another channel: nothing changes
                  (t, True, [], '', rd)]                           # read, carries nothing
        for read_ts, ok, ids, text, read in shapes:
            with self.subTest(ok=ok, ids=ids):
                with b.db.lock:
                    src = b.db.get_dict('imported_channel_sources')
                    src['file://a'] = {'name': 'a.txt', 'added_ts': 1, 'read_ts': read_ts, 'ok': ok, 'ids': ids}
                self.assertEqual((text != '', text, read), (row()['depends'], row()['dependsText'], row()['read']))
        with self.subTest('a second readable file carries it too: nothing changes for either'):
            with b.db.lock:
                src = b.db.get_dict('imported_channel_sources')
                src['file://a'] = {'name': 'a.txt', 'added_ts': 1, 'read_ts': t, 'ok': True, 'ids': [h]}
                src['file://b'] = {'name': 'b.txt', 'added_ts': 2, 'read_ts': t, 'ok': True, 'ids': [h]}
            self.assertEqual([('a.txt', ''), ('b.txt', '')], [(x['name'], x['dependsText']) for x in r.sources])
            with b.db.lock:
                b.db.get_dict('imported_channel_sources').pop('file://b')
        changed = []
        r.changed.connect(lambda: changed.append(1))
        entry_before = b._ss_entry(h)
        r.forgetSource('file://a')
        self.assertEqual(({}, [1], entry_before), (b.saved_state_sources(), changed, b._ss_entry(h)))

    async def test_c_s16_without_its_file_the_deadline_says_why(self):
        """the removed file is not read again (the provider reads the listed sources, as saved_state_provider does):
        the deadline refuses no_source, the line holds it"""
        b, cb = self.restored()
        cid, t0 = self.mine.channel_id, int(time.time()) - 86400 - 5  # due by the wall clock (the run's own note)
        readings = list(self.sources)
        b.set_saved_state_reread(lambda: [x for x in readings if x.key in b.saved_state_sources()])
        b.set_saved_state_choice(cid, '1d', now=t0)
        r = self.restore()
        r.forgetSource('file://a')
        out = await b.close_channel_from_saved_state(cid, trigger='deadline')
        d = self.details()
        self.assertEqual(('no_source', [], T_HELD(T_NO_SOURCE)), (out.refusal, self.broadcast, d.fromStateDeadline))


class _Notify(_Wait):

    def notifier(self, *, in_front=False, android=True, posted=True, now=time.time):
        self.posts, self.fronts = [], []
        n = qeapp.SavedStateNotifier(
            to_front=lambda wallet, message: self.fronts.append(message),
            post_background=lambda message: self.posts.append(message) or posted,
            is_android=lambda: android, now=now)
        n.in_front = in_front
        return n


class TestTheNotifier(_Notify):
    """C-N1, C-N2, C-N4, E5 (D9′, V7, V8, V13, V17)"""

    async def test_c_n1_published_once_and_its_routes(self):
        b, cb = self.restored()
        w, cid = b.wallet, self.mine.channel_id
        sent = SavedStateOutcome(published=True, txid='ab' * 32, state='sent')
        n = self.notifier()
        n.on_saved_state(w, cid, sent)
        n.on_saved_state(w, cid, sent)  # the same txid: once
        await self.until(lambda: False, timeout=0.2)
        self.assertEqual(([N_SENT(w.basename(), self.mine.config[REMOTE].to_self_delay)], []), (self.posts, self.fronts))
        with self.subTest('in front'):
            n = self.notifier(in_front=True)
            n.on_saved_state(w, cid, sent)
            self.assertEqual(([], [N_SENT(w.basename(), self.mine.config[REMOTE].to_self_delay)]), (self.posts, self.fronts))
        with self.subTest('notifications off'):
            n = self.notifier(posted=False)
            n.on_saved_state(w, cid, sent)
            await self.until(lambda: self.fronts)
            self.assertEqual(([N_SENT(w.basename(), self.mine.config[REMOTE].to_self_delay)], [N_SENT(w.basename(), self.mine.config[REMOTE].to_self_delay)]), (self.posts, self.fronts))

    async def test_c_n2_which_codes_wake(self):
        b, cb = self.restored()
        w, cid = b.wallet, self.mine.channel_id
        n = self.notifier(in_front=True)
        transient = ['our_network', 'map_not_loaded', 'attempt_old', 'attempt_error', 'in_progress', 'stopping',
                     'not_due', 'no_choice', 'reachable', 'sync', 'published', 'not_backup', 'none']
        for code in transient:
            n.on_saved_state(w, cid, SavedStateOutcome(refusal=code))
        self.assertEqual([], self.fronts)
        waking = {'no_source': T_NO_SOURCE, 'unread': T_UNREAD_DEADLINE, 'newer': T_NEWER_DEADLINE, 'proxy': T_PROXY,
                  'stale': T_STALE, 'a_code_of_tomorrow': T_UNKNOWN('a_code_of_tomorrow')}
        for code in list(waking) + ['gap', 'conflict', 'broken', 'proven', 'closed', 'final']:
            n.on_saved_state(w, cid, SavedStateOutcome(refusal=code))
            n.on_saved_state(w, cid, SavedStateOutcome(refusal=code))  # the same code again: nothing
        self.assertEqual(12, len(self.fronts))
        self.assertEqual([N_REFUSED(w.basename(), reason) for reason in waking.values()], self.fronts[:6])
        na = SavedStateOutcome(txid='cd' * 32, refusal='not_accepted', state='not_accepted')
        n.on_saved_state(w, cid, na)
        n.on_saved_state(w, cid, na)
        n.on_saved_state(w, cid, SavedStateOutcome(txid='ef' * 32, refusal='not_accepted', state='not_accepted'))
        self.assertEqual([N_NOT_ACCEPTED(w.basename())] * 2, self.fronts[12:])

    async def test_c_n4_two_background_posts_two_ids(self):
        """check-v2 E3: two refusals of one tick, milliseconds apart; the stand-in shade shows a post only 0.5 s after
        it — the spacing of the circle makes the second post see the first, so it takes another id"""
        b, cb = self.restored()
        w, cid = b.wallet, self.mine.channel_id

        class Entry:
            def __init__(self, nid, t):
                self.nid, self.t = nid, t
            def getId(self): return self.nid
            def getPostTime(self): return int(self.t * 1000)

        class Shade:
            def __init__(self):
                self.entries = []
            def getActiveNotifications(self):
                return [e for e in self.entries if e.t + 0.5 <= time.time()]
        shade, ids = Shade(), []

        def post(message):
            nid = qeapp._free_notification_id(shade, qeapp.SAVED_STATE_NOTIFICATION_IDS)
            ids.append(nid)
            shade.entries.append(Entry(nid, time.time()))
            return True
        n = qeapp.SavedStateNotifier(to_front=lambda wallet, m: None, post_background=post, is_android=lambda: True)
        n.in_front = False
        n.on_saved_state(w, cid, SavedStateOutcome(refusal='proxy'))
        n.on_saved_state(w, cid, SavedStateOutcome(refusal='no_source'))
        await self.until(lambda: len(ids) == 2, timeout=5)
        self.assertEqual([4, 5], ids)

    async def test_e5_a_withdraw_after_a_closed_notice_is_silent(self):
        """check-v2 E5 (a surface line with its recorded cell): after «closed from the saved copy», a retry that the
        node's answer withdraws tells nothing more — the page's `withdrawn` line is the only word. Recorded: 0 posts"""
        b, cb = self.restored()
        w, cid = b.wallet, self.mine.channel_id
        n = self.notifier(in_front=True)
        n.on_saved_state(w, cid, SavedStateOutcome(published=True, txid='ab' * 32, state='sent'))
        n.on_saved_state(w, cid, SavedStateOutcome(txid='ab' * 32, refusal='reachable', state='withdrawn'))
        n.on_saved_state(w, cid, SavedStateOutcome(refusal='reachable'))
        self.assertEqual([N_SENT(w.basename(), self.mine.config[REMOTE].to_self_delay)], self.fronts)


class TestTheRealChain(_Notify):
    """C-N3 (V7): the core's deadline run behind a proxy → 'saved_state' → the registered notifier → ONE post"""

    async def test_c_n3_the_proxy_wakes_once(self):
        b, cb = self.restored()
        cid, t0 = self.mine.channel_id, 1_800_000_000
        self.posts = []
        n = qeapp.start_saved_state_notifier(to_front=lambda wallet, m: None,
                                             post_background=lambda m: self.posts.append(m) or True,
                                             is_android=lambda: True)
        n.in_front = False
        self.addCleanup(util.unregister_callback, n.on_saved_state)
        b.network.proxy.enabled = True
        b.set_saved_state_choice(cid, '1d', now=t0)
        for k in range(2):
            out = await b.close_channel_from_saved_state(cid, trigger='deadline', now=t0 + 86400 + k)
            self.assertEqual('proxy', out.refusal)
        await self.until(lambda: self.posts)
        await self.until(lambda: False, timeout=0.3)
        self.assertEqual(([N_REFUSED(b.wallet.basename(), T_PROXY)], []), (self.posts, self.broadcast))


class _FakeLW:
    _ss_provider = object()  # the backup-file reader installed (fix1 A5: the timer skips a wallet without it)

    def __init__(self, values):
        self.values = values

    def saved_state_wake(self):
        return self.values[0]


class _FakeWallet:
    def __init__(self, lw):
        self.lnworker = lw


class TestTheTimer(_Wait):
    """C-T1, C-T1c, C-T2 (D10′, V3; check-v1 F1, check-v2 E1)"""

    def wake(self, wallets, clock):
        posts = []
        t = qeapp.SavedStateWake(wallets=lambda: wallets, post=lambda lw: posts.append(clock[0]), now=lambda: clock[0])
        return t, posts

    def run_ticks(self, t, clock, until, step=60):
        while clock[0] <= until:
            t.tick()
            clock[0] += step

    def test_c_t1_the_posts(self):
        clock = [1000.0]
        with self.subTest('nothing to do'):
            lw = _FakeLW([(None, False)])
            t, posts = self.wake([_FakeWallet(lw)], clock)
            self.run_ticks(t, clock, 1000 + 3600)
            self.assertEqual([], posts)
        with self.subTest('due: once; refused: the 900-s cadence'):
            clock[0] = 1000.0
            lw = _FakeLW([(1000, True)])
            t, posts = self.wake([_FakeWallet(lw)], clock)
            self.run_ticks(t, clock, 1000 + 1800)
            self.assertEqual([1000.0, 1900.0, 2800.0], posts)
        with self.subTest('waiting, not due: every 900 s from the first sight'):
            clock[0] = 1000.0
            lw = _FakeLW([(99_999, True)])
            t, posts = self.wake([_FakeWallet(lw)], clock)
            self.run_ticks(t, clock, 1000 + 1800)
            self.assertEqual([1900.0, 2800.0], posts)
        with self.subTest('stuck first (E1): a later deadline behind a refused earlier one gets no single post'):
            clock[0] = 1000.0
            w = _FakeWallet(_FakeLW([(1000, True)]))  # the earliest stays due (refused): the getter keeps returning it
            t, posts = self.wake([w], clock)
            self.run_ticks(t, clock, 1000 + 600)  # the later deadline (1300) passes meanwhile: no post of its own
            self.assertEqual([1000.0], posts)
        with self.subTest('a new earliest value gets its own post'):
            clock[0] = 1000.0
            lw = _FakeLW([(1000, True)])
            w = _FakeWallet(lw)
            t, posts = self.wake([w], clock)
            t.tick()
            clock[0] = 1300.0
            lw.values[0] = (1300, True)  # the first choice was consumed; the next is due
            t.tick()
            self.assertEqual([1000.0, 1300.0], posts)

    async def _composition(self, *, stamp_age, ticks, provider=True):
        """the REAL LNWallet under the real timer class; the timer's clock and the core's per-channel stamp move
        together by the tick's 60 s (the core's gap reads time.monotonic)"""
        b, cb = self.restored()
        if not provider:
            b.set_saved_state_reread(lambda: [])  # a reader that finds no listed file carrying the channel: no_source
        cid = self.mine.channel_id
        start = time.time()
        b.set_saved_state_choice(cid, '1d', now=start - 86400 - 5)  # due 5 s ago
        clock = [start]  # the timer's clock: wall time, moved by the cell
        runs = []
        real = b.close_channel_from_saved_state

        async def spy(c, *, trigger='person', now=None):
            if trigger == 'deadline':
                runs.append(clock[0] - start)  # seconds since the first tick
            return await real(c, trigger=trigger, now=now)
        b.close_channel_from_saved_state = spy
        if stamp_age is not None:
            b._ss_last_tick[cid] = time.monotonic() - stamp_age
        pending = []
        t = qeapp.SavedStateWake(wallets=lambda: [b.wallet],
                                 post=lambda lw: pending.append(asyncio.ensure_future(lw.restore_tick(reason='timer'))),
                                 now=lambda: clock[0])
        for _ in range(ticks):
            t.tick()
            while pending:
                await pending.pop(0)
            clock[0] += 60
            if cid in b._ss_last_tick:
                b._ss_last_tick[cid] -= 60
        return runs

    async def test_c_t2_no_source_runs_once_in_ten_minutes(self):
        """check-v1 F1: no provider → the deadline refuses no_source before any attempt and the core puts its gap stamp
        back; v1's rule (a post at every due tick) ran it at every tick"""
        runs = await self._composition(stamp_age=None, ticks=10, provider=False)
        self.assertEqual([0.0], runs)

    async def test_c_t1c_a_stamp_just_before_the_deadline(self):
        """check-v2 E1 (the minimum): the cadence's request stamped the channel shortly before the deadline (the cell's
        input `stamp_age`) — the single post is absorbed by the core's gap; the deadline run comes with the next post of
        the cadence (the asserted offset), inside the bound REPEAT + one tick"""
        runs = await self._composition(stamp_age=100, ticks=17)
        self.assertEqual([900.0], runs)


# --- fix round 1 (fix1.md; reviews A and B): every cell below is red on 0707a0798 by its assertion (fix1.report §3) ---

T_WINDOW_TAIL = ('Not sure? Choose Request Force-close instead: if Kestrel does not answer, the wallet offers to wait one '
                 'day or 7 days, and asks Kestrel again meanwhile.')
T_SHEET_TAIL = ('Not sure? Wait instead: the wallet then asks Kestrel again while it is open, closes nothing while Kestrel '
                'answers, and closes the channel from this copy only at the deadline you choose (one day or 7 days).')
T_NEWER_PERSON = T_NEWER  # the person's «newer» (slice 1), not the deadline's «after you chose the wait»
T_ROW_OFFLINE = 'Kestrel did not answer. Try again later.'


class TestFix1TheRemoval(_Wait):
    """decision 1 (A1 = B2), review A's probe P1 shape: two listed files carry the channel, one turns unreadable — the
    deadline refuses `unread`; the unreadable file's row says what removing it does (the wallet closes at the deadline
    without checking it, with the risk); removed, the next deadline run publishes — as the row said"""

    async def test_fix1_a1_the_row_tells_what_the_removal_does(self):
        b, cb = self.restored()
        cid = self.mine.channel_id
        good = self.sources[0]  # 'file://a', carries the channel
        b.note_saved_state_source('file://z', 'z.txt')
        dead = SavedStateReading('file://z', False)
        b.set_saved_state_reread(lambda: [x for x in (good, dead) if x.key in b.saved_state_sources()])
        b.set_saved_state_choice(cid, '1d', now=int(time.time()) - 86400 - 5)
        out1 = await b.close_channel_from_saved_state(cid, trigger='deadline')
        r = self.restore()
        rows = {x['name']: x for x in r.sources}
        # a.txt is the only READABLE file carrying the channel: its own row says the closing loses its check without it
        self.assertEqual(('unread', [], T_DEP_UNREADABLE, T_DEP_ONLY),
                         (out1.refusal, self.broadcast, rows['z.txt']['dependsText'], rows['a.txt']['dependsText']))
        r.forgetSource('file://z')
        out2 = await b.close_channel_from_saved_state(cid, trigger='deadline')
        self.assertEqual((True, [self.mine.force_close_tx().txid()]), (out2.published, self.broadcast))


class TestFix1TheReachBeforeTheWrite(_Wait):
    """decision 2 (A2), review A's probe P2 shape: a reach injected after the core's check, before its write — nothing is
    written; the sheet shows the «answered» line"""

    async def test_fix1_a2_the_sheet_writes_nothing(self):
        b, cb = self.restored()
        cid = self.mine.channel_id
        s = self.sheet([cid], time.time() - 1)
        real = b.check_close_from_saved_state

        def check_then_reach(c):
            out = real(c)
            b._ss_note_reach(bytes(cb.node_id))  # the node answers inside the window
            return out
        b.check_close_from_saved_state = check_then_reach
        s.wait('1d')
        s.authProceed()
        self.assertEqual((None, 'none', T_REACHABLE, 'Kestrel answers', []),
                         (b._ss_entry(cid.hex())['choice'], s.mode, s.line, s.title, s.results))


class TestFix1TheNotices(_Notify):
    """decisions 3 (A3), 4 (A4), 8 (B3)"""

    async def test_fix1_a3_two_channels_the_same_code_two_notices(self):
        b, cb = self.restored_two()
        w = b.wallet
        n = self.notifier(in_front=True)
        for m in self.pairs:
            n.on_saved_state(w, m.channel_id, SavedStateOutcome(refusal='proxy'))
        self.assertEqual([N_REFUSED(w.basename(), T_PROXY)] * 2, self.fronts)

    async def test_fix1_a4_a_new_choice_is_told_again(self):
        b, cb = self.restored()
        w, cid = b.wallet, self.mine.channel_id
        n = self.notifier(in_front=True)
        b.set_saved_state_choice(cid, '1d', now=1_800_000_000)
        n.on_saved_state(w, cid, SavedStateOutcome(refusal='newer'))
        n.on_saved_state(w, cid, SavedStateOutcome(refusal='newer'))  # the same choice: once
        b.cancel_saved_state_choice(cid)
        b.set_saved_state_choice(cid, '7d', now=1_800_000_000)  # the person chose again: a new deadline
        n.on_saved_state(w, cid, SavedStateOutcome(refusal='newer'))
        self.assertEqual([N_REFUSED(w.basename(), T_NEWER_DEADLINE)] * 2, self.fronts)

    async def test_fix1_b3_a_retry_is_told_with_the_person_s_texts(self):
        b, cb = self.restored()
        w, cid = b.wallet, self.mine.channel_id
        n = self.notifier(in_front=True)
        note = {'ts': int(time.time()), 'trigger': 'retry', 'refusal': 'newer', 'state': None}
        b._ss_update(cid.hex(), lambda e: e.__setitem__('auto', note))  # the core notes the run right before the event
        n.on_saved_state(w, cid, SavedStateOutcome(refusal='newer'))
        self.assertEqual([N_REFUSED(w.basename(), T_NEWER_PERSON)], self.fronts)


class TestFix1TheTimerWaitsForTheReader(_Wait):
    """decision 5 (A5): no post while the backup-file reader is not installed (the load tick's own gate, E6)"""

    def test_fix1_a5(self):
        clock = [1000.0]
        lw = _FakeLW([(1000, True)])
        lw._ss_provider = None
        t, posts = TestTheTimer.wake(self, [_FakeWallet(lw)], clock)
        t.tick()
        lw._ss_provider = object()
        clock[0] = 1060.0
        t.tick()
        self.assertEqual([1060.0], posts)


class TestFix1TheTexts(_Wait):
    """decisions 9 (B4), 10 (B5), 12 (B7), 13 (B9), 14 (B10)"""

    async def test_fix1_b4_the_window_offers_no_wait_the_sheet_does(self):
        b, cb = self.restored()
        d = self.details()
        s = self.sheet([self.mine.channel_id], time.time() - 1)
        self.assertEqual((True, True, False),
                         (d.fromStateWarning.endswith(T_WINDOW_TAIL), s.warning.endswith(T_SHEET_TAIL),
                          'deadline you choose' in d.fromStateWarning))

    async def test_fix1_b7_no_deadline_line_on_a_closing_channel(self):
        b, cb = self.restored()
        d = self.details()
        b.set_saved_state_choice(self.mine.channel_id, '1d', now=time.time())
        d._fs_mark()
        before = d.fromStateDeadline
        # fix2 (A-N5): the real shape — the node's own close seen unconfirmed, through the product's method lnwatcher calls
        # (FUNDED stays, `unconfirmed_closing_txid` set → the check refuses `closed`)
        cb.update_closed_state(funding_txid=cb.funding_outpoint.txid,
                               funding_height=TxMinedInfo(_height=100, conf=6, timestamp=1, txpos=1),
                               closing_txid=self.theirs.force_close_tx().txid(),
                               closing_height=TxMinedInfo(_height=TX_HEIGHT_UNCONFIRMED, conf=0),
                               keep_watching=True)
        d._fs_mark()
        self.assertEqual((True, ''), (before != '', d.fromStateDeadline))
        self.assertEqual((ChannelState.FUNDED, 'closed'), (cb.get_state(), b.check_close_from_saved_state(
            self.mine.channel_id).refusal))  # the state is the real one: open, its close unconfirmed

    async def test_fix1_b9_the_row_drops_did_not_answer_after_a_reach(self):
        b, cb = self.restored()
        cid = self.mine.channel_id
        r = self.restore()
        crm.note_request(self.path(), cid, crm.REQUEST_OFFLINE)
        before = r.state_text(cid)
        b._ss_note_reach(bytes(cb.node_id))
        self.assertEqual((T_ROW_OFFLINE, 'Open · needs a request to close'), (before, r.state_text(cid)))

    async def test_fix1_b10_the_choices_come_back_with_the_network(self):
        b, cb = self.restored()
        s = self.sheet([self.mine.channel_id], time.time() - 1)
        b.network.is_connected = lambda: False
        s.refresh()
        off = (s.mode, s.canChoose, s.title)
        b.network.is_connected = lambda: True
        s.refresh()
        self.assertEqual((('none', False, 'The wallet cannot tell whether Kestrel answers'), 'choose', True),
                         (off, s.mode, s.canChoose))


# --- fix round 2 (fix2.md; re-reviews A-1, B-1) ---

class TestFix2TheRemovalTexts(_Wait):
    """decision 1 (B-N1 = A-N1) and 2 (B-N2): the row of a listed file says what removing it really does — the core's O15
    rule, measured on the real core in the probe below"""

    def put(self, b, rows):
        with b.db.lock:
            src = b.db.get_dict('imported_channel_sources')
            for k in list(src.keys()):
                src.pop(k)
            for uri, (read_ts, ok, ids) in rows.items():
                src[uri] = {'name': uri[7:], 'added_ts': len(src), 'read_ts': read_ts, 'ok': ok, 'ids': ids}

    async def test_fix2_b_n1_the_only_file_unreadable_removal_publishes_nothing(self):
        """the probe on the real core: the only listed file cannot be read — its row says removal does not unblock; removed,
        the deadline run refuses `no_source` and nothing is broadcast"""
        b, cb = self.restored()
        cid = self.mine.channel_id
        dead = SavedStateReading('file://a', False)
        b.set_saved_state_reread(lambda: [x for x in (dead,) if x.key in b.saved_state_sources()])
        b.set_saved_state_choice(cid, '1d', now=int(time.time()) - 86400 - 5)
        out1 = await b.close_channel_from_saved_state(cid, trigger='deadline')
        r = self.restore()
        text = r.sources[0]['dependsText']
        r.forgetSource('file://a')
        out2 = await b.close_channel_from_saved_state(cid, trigger='deadline')
        self.assertEqual(('unread', T_DEP_UNREADABLE_STUCK, 'no_source', False, []),
                         (out1.refusal, text, out2.refusal, out2.published, self.broadcast))

    async def test_fix2_b_n1_the_other_file_unreadable_too(self):
        """two listed files read and failed: removing one leaves the other blocking (`unread`) — neither row promises a
        closing"""
        b, cb = self.restored()
        h, t = self.mine.channel_id.hex(), 1_800_000_000
        b.set_saved_state_choice(self.mine.channel_id, '7d', now=time.time())
        self.put(b, {'file://a': (t, False, [h]), 'file://z': (t, False, [])})
        r = self.restore()
        self.assertEqual([('a', T_DEP_UNREADABLE_OTHERS), ('z', T_DEP_UNREADABLE_OTHERS)],  # BR-314
                         [(x['name'], x['dependsText']) for x in r.sources])

    async def test_fix2_b_n1_contrast_another_readable_carrier(self):
        """the contrast (true on the base too): another listed file read well carries the channel — removing the failed
        one lets the wallet close without checking it: the risk text"""
        b, cb = self.restored()
        h, t = self.mine.channel_id.hex(), 1_800_000_000
        b.set_saved_state_choice(self.mine.channel_id, '7d', now=time.time())
        self.put(b, {'file://a': (t, True, [h]), 'file://z': (t, False, [])})
        r = self.restore()
        # a.txt is then the only file that can carry it: its own row says so (decision 1's «only» rule)
        self.assertEqual([('a', T_DEP_ONLY), ('z', T_DEP_UNREADABLE)], [(x['name'], x['dependsText']) for x in r.sources])

    async def test_fix2_b_n2_two_files_not_read_yet(self):
        """two listed files not read yet (added in one visit): neither is «the only backup file»"""
        b, cb = self.restored()
        b.set_saved_state_choice(self.mine.channel_id, '7d', now=time.time())
        self.put(b, {'file://a': (None, None, []), 'file://b': (None, None, [])})
        r = self.restore()
        self.assertEqual([('a', ''), ('b', '')], [(x['name'], x['dependsText']) for x in r.sources])


class TestFix2TheCoreSaysAnswered(_Wait):
    """decision 3 (A-N2): a reach in the same whole second BEFORE the request — the core refuses `reachable` (whole
    seconds), the sheet's own re-check (precise time) says «silent»: the sheet takes the core's verdict"""

    async def test_fix2_a_n2_the_sheet_shows_answers(self):
        b, cb = self.restored()
        cid = self.mine.channel_id
        since = int(time.time()) - 1 + 0.5
        b._ss_update(cid.hex(), lambda e: e.__setitem__('last_ok_ts', int(since)))  # 0.5 s before `since`, same second
        s = self.sheet([cid], since)
        before = s.mode
        s.wait('1d')
        s.authProceed()
        s.refresh()  # the 5-s timer keeps the verdict
        self.assertEqual(('choose', None, 'none', T_REACHABLE, 'Kestrel answers', False),
                         (before, b._ss_entry(cid.hex())['choice'], s.mode, s.line, s.title, s.canChoose))


# --- fix round 3 (re-review B-2 M1: a cell for the `other_failed` clause of depends_kind) ---

class TestFix3AReadableCarrierAndTwoUnreadableFiles(_Wait):
    """re-review B-2 M1, its probe F shape on the real core: a.txt reads and carries the channel, y.txt and z.txt do not
    read. A readable carrier is left after removing either failed file, but the OTHER failed file still blocks (`unread`):
    neither failed row may promise a closing at the deadline (BR-314: the text of the steps in order), and the removal of z.txt indeed leaves
    the deadline run refused `unread`, nothing broadcast"""

    async def test_fix3_m1_the_other_failed_file_still_blocks(self):
        b, cb = self.restored()
        cid = self.mine.channel_id
        good = self.sources[0]  # 'file://a', carries the channel
        b.note_saved_state_source('file://y', 'y.txt')
        b.note_saved_state_source('file://z', 'z.txt')
        dead = [SavedStateReading('file://y', False), SavedStateReading('file://z', False)]
        b.set_saved_state_reread(lambda: [x for x in [good, *dead] if x.key in b.saved_state_sources()])
        b.set_saved_state_choice(cid, '1d', now=int(time.time()) - 86400 - 5)
        out1 = await b.close_channel_from_saved_state(cid, trigger='deadline')
        r = self.restore()
        rows = sorted((x['name'], x['dependsText']) for x in r.sources)
        r.forgetSource('file://z')
        out2 = await b.close_channel_from_saved_state(cid, trigger='deadline')
        self.assertEqual(('unread',
                          [('a.txt', T_DEP_ONLY), ('y.txt', T_DEP_UNREADABLE_OTHERS), ('z.txt', T_DEP_UNREADABLE_OTHERS)],
                          'unread', False, []),
                         (out1.refusal, rows, out2.refusal, out2.published, self.broadcast))
