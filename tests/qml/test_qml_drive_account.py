"""Platurum, BR-368 + BR-379 (track drive-account, plan v2 + edits E1–E4, B1–B3 of its check): the Google account of a place
in the cloud and of a restore source, and two ends of a round.

The invariant measured: a place's (a source's) reads and writes go to ITS account, never to the account Play services remember.
The stand-in qecloud.PlainCloud keeps one folder per account; `remembered` is the folder a document never bound is served by, so
a read or a write that forgot its account lands in the wrong folder (DocumentGone there, or the wrong file written) and is
listed in `unbound`. PlayCloud's own half is measured on the Java stand-ins of test_qml_cloud_play.py (FakeGlue, FakeDrive).

Cells (the names carry the plan's numbers):
- N13 PlayCloud: a bound read asks every token (also the 401 retry's) for its account; an unbound read learns the account its
  token named only after a 2xx; a token of another account is refused with no request (E1: only when an account was asked
  for); ensure_file / list_backups without an account are refused with no Java call; a window's answer outside its own phase
  is dropped; a connect in a window phase answers the earlier waiter 'io' and opens a new chooser.
- N8 the address never reaches the log or an exception's text (N13's flows and the place flows below); N8b — linter: the Java
  glue returns no exception message.
- N2 the tick: the account chosen is stored (only then: the key set of a stored place + `account`), the file is made in that
  account's folder, the second line and «Where» name it; N2b a choice answered after the sheet was closed gives no place;
  N2c the shortened address (literals computed by hand).
- N3 a place of 1.0.1: written as before; the account the provider learned after a good answer is recorded once.
- N4 two wallets, two accounts, the remembered one a third: each place written in its own folder, also after a fresh load
  (the provider's map empty); N4b the opening gate over a place of another account.
- N5 keepers: an untick of another place, a source noted again without an account.
- N6 restore: «Find» in one account, «Try another account» in another; the found source remembers its account.
- N7 the re-read before «close it yourself»: places and sources in their accounts; a source of 1.0.1 learns its account;
  N15 a source removed during the re-read is never made again.
- N14 «View» of a stopped place (openPlace) reads it in its account.
- N9 the line after the untick of a Drive place: on the sheet and on the page, gone with the visit or a new tick; N9c (review
  round 1 B-F1, reviewer B's cell) untick, then tick «Google Drive» again: the chooser is asked again and the other account
  chosen there gets the new place (acceptance 2).
- N10′ (BR-379 (a)) a round's job waiting behind a hung write of a Drive place: the page's untick answers it `gone`.
- N11′ (BR-379 (b)) a request whose round runs after its place left the store is answered `gone` (explicit ids and None).
- N16 the opening gate: a removed place's `gone` never shows «backup failed» (A6, B1); N16b the gate whose LAST place left
  while it waited (E3, review round 1 B-F2): «Share manually» off — never sent as «written», the person decides; on — sent
  (the wallet then asks to share), live and after a restart; N16c (review round 1 A-F2) the last place left before the gate
  waits (after «Open Channel…» passed), «Share manually» off — never sent as «written», the person decides; N16d (BR-382,
  track backup-honest) the same two paths with a 60 s gate_wait: «Backup not saved» at once, no timeout fired, no
  «…written to .» right after the untick.
Expected texts and addresses are typed here (invented addresses at example.com), never read from the code.
One cell reads product source as text: N8b, labelled linter.
"""
import asyncio
import logging
import os
import re
import threading
import time
import types
import unittest
from unittest import mock

from electrum.lnchannel import ChannelState

from electrum.gui.qml import qesaf
from electrum.gui.qml import qecloud
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qechannelrestore as crm
from electrum.gui.qml import qechannelgate as gm
from electrum.gui.qml.qechannelbackup import PlaceResult, load_store, update_store
from electrum.gui.qml.qechannelgate import QEChannelGate

from ..channel_backup_helpers import wallet_from_bip39
from .qt_util import delete_qobject
from .test_qml_channel_backup_writer import _Case as _WriterCase
from .test_qml_channel_backup_restore import _Case as _RestoreCase
from .test_qml_cloud_place import _Cloud, name_of, PLACE_FIELDS
from .test_qml_cloud_play import _LoopThread, run_in_thread, REQUEST_CODE, REQUEST_CODE_ACCOUNT

A = 'alice@example.com'
B = 'bob@example.com'
R = 'remembered@example.com'   # what Play services remember (a third account)
PLAY_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        'electrum', 'gui', 'qml', 'play')


class _Log(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:
            self.lines.append(str(record.msg))


def capture_logs(case):
    """every log line of the process while the cell runs (the root logger at DEBUG, restored after)"""
    h = _Log()
    root = logging.getLogger()
    old = root.level
    root.addHandler(h)
    root.setLevel(logging.DEBUG)
    case.addCleanup(root.setLevel, old)
    case.addCleanup(root.removeHandler, h)
    return h


def run_text(fn, name='worker'):
    """fn() on a worker: ('ok', value) or ('err', class name, the exception's text)"""
    box = {}

    def target():
        try:
            box['r'] = ('ok', fn())
        except Exception as e:
            box['r'] = ('err', type(e).__name__, str(e))
    t = threading.Thread(target=target, name=name, daemon=True)
    t.start()
    t.join(30)
    assert not t.is_alive(), 'hang guard'
    return box['r']


# --- N13, N8 PlayCloud ----------------------------------------------------------------------------------------------

class TestThePlayProvider(_LoopThread, unittest.TestCase):
    maxDiff = None

    def silent_calls(self):
        return [x[1:-1] for x in self.glue.log if x[0] == 'silent_token']

    def test_n13a_a_bound_read_asks_every_token_for_its_account(self):
        f = self.drive.put('x.txt', b'data')
        c = self.cloud()
        c.bind('drive:' + f, B)
        seen = []
        self.drive.inject = lambda req: (401, b'{}') if not seen and not seen.append(1) else None
        self.assertEqual(('ok', b'data'), run_in_thread(lambda: c.read('drive:' + f, 100)))
        self.assertEqual([(False, B), (False, B)], self.silent_calls())  # the first token and the 401's fresh one
        self.assertEqual(['tok-1'], [x[1] for x in self.glue.log if x[0] == 'clear_token'])
        # a write too; and bind('', …) never clears a binding
        self.glue.log.clear()
        c.bind('drive:' + f, '')
        self.assertEqual(('ok', None), run_in_thread(lambda: c.write_truncate('drive:' + f, b'new')))
        self.assertEqual(([(False, B)], B), (self.silent_calls(), c.account_of('drive:' + f)))
        # ensure_file and list_backups ask for theirs and bind what they return
        self.glue.log.clear()
        self.assertEqual(('ok', [('drive:' + f, 'x.txt')]), run_in_thread(lambda: c.list_backups(A)))
        self.assertEqual(('ok', 'drive:f2'), run_in_thread(lambda: c.ensure_file('y.txt', A)))
        self.assertEqual(([(False, A), (False, A)], A, A),
                         (self.silent_calls(), c.account_of('drive:' + f), c.account_of('drive:f2')))

    def test_n13b_an_unbound_read_learns_only_after_a_2xx(self):
        c = self.cloud()
        good = self.drive.put('x.txt', b'data')
        rows = {}
        for label, inject, uri in (
                ('200', None, 'drive:' + good),
                ('404', None, 'drive:nothing'),
                ('403', lambda req: (403, b'{"error": {"code": 403, "errors": [{"reason": "insufficientPermissions"}]}}'),
                 'drive:' + good),
                ('401 twice', lambda req: (401, b'{}'), 'drive:' + good)):
            c = self.cloud()
            self.drive.inject = inject
            self.glue.silent = [['token', 'tok-1', A], ['token', 'tok-2', A]]
            got = run_in_thread(lambda: c.read(uri, 100))
            rows[label] = (got[0], c.account_of(uri))
            self.glue.silent = []
        self.assertEqual({'200': ('ok', A), '404': ('err', ''), '403': ('err', ''), '401 twice': ('err', '')}, rows)
        # a token that names no account teaches nothing
        c = self.cloud()
        self.drive.inject = None
        self.assertEqual((('ok', b'data'), ''), (run_in_thread(lambda: c.read('drive:' + good, 100)),
                                                c.account_of('drive:' + good)))

    def test_n13c_a_token_of_another_account_is_refused_before_any_request(self):
        f = self.drive.put('x.txt', b'data')
        c = self.cloud()
        c.bind('drive:' + f, B)
        self.glue.silent = [['token', 'tok-1', A]]
        self.assertEqual(('err', 'DocumentNoAccess'), run_in_thread(lambda: c.read('drive:' + f, 100)))
        self.assertEqual([], self.drive.requests())
        # the same address in other letters is the same account (casefold); E1: an unbound read asks for none — no refusal
        self.glue.silent = [['token', 'tok-1', 'BOB@Example.COM']]
        self.assertEqual(('ok', b'data'), run_in_thread(lambda: c.read('drive:' + f, 100)))
        c2 = self.cloud()
        self.glue.silent = [['token', 'tok-1', A]]
        self.assertEqual(('ok', b'data'), run_in_thread(lambda: c2.read('drive:' + f, 100)))
        # connect: the silent answer for the account chosen names another → refused
        res = []
        c3 = self.cloud()
        self.glue.silent = [['token', 'tok-1', A]]
        c3.connect(lambda code, account='': res.append((code, account)))
        self.from_ui((REQUEST_CODE_ACCOUNT, -1, 'intent'))
        self.pump(lambda: res)
        self.assertEqual([('refused', '')], res)

    def test_n13d_no_folder_without_an_account(self):
        c = self.cloud()
        self.assertEqual((('err', 'DocumentNoAccess'), ('err', 'DocumentNoAccess'), [], []),
                         (run_in_thread(lambda: c.ensure_file('n.txt')), run_in_thread(c.list_backups),
                          self.glue.java_calls(), self.drive.requests()))

    def from_ui(self, *answers):
        ui = threading.Thread(target=lambda: [self.glue.callback(*a) for a in answers], name='android-ui')
        ui.start()
        ui.join(10)

    def pump(self, cond, timeout=10.0):
        from PyQt6.QtCore import QCoreApplication
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        QCoreApplication.processEvents()
        return False

    def test_n13e_an_answer_outside_its_phase_is_dropped(self):
        c = self.cloud()
        res = []
        c.connect(lambda code, account='': res.append((code, account)))
        # in the chooser's phase: a consent answer is not the chooser's
        self.from_ui((REQUEST_CODE, -1, 'intent'))
        self.pump(lambda: False, 0.3)
        self.assertEqual(([], []), (res, self.silent_calls()))
        # the chooser's answer; the silent request asks for a window: the consent phase
        self.glue.silent = [['resolution', '5']]
        self.from_ui((REQUEST_CODE_ACCOUNT, -1, 'intent'))
        self.assertTrue(self.pump(lambda: any(x[0] == 'start_consent' for x in self.glue.log)))
        # a chooser's answer in the consent phase: dropped (no second silent request, nobody answered)
        self.from_ui((REQUEST_CODE_ACCOUNT, -1, 'intent'))
        self.pump(lambda: False, 0.3)
        self.assertEqual(([], [(True, B)]), (res, self.silent_calls()))
        self.from_ui((REQUEST_CODE, -1, 'intent'))
        self.pump(lambda: res)
        self.assertEqual([('ok', B)], res)
        # idle: a late answer of either window answers nobody and asks nothing
        self.glue.log.clear()
        self.from_ui((REQUEST_CODE, -1, 'intent'), (REQUEST_CODE_ACCOUNT, -1, 'intent'))
        self.pump(lambda: False, 0.3)
        self.assertEqual(([('ok', B)], [], []), (res, self.silent_calls(),
                                                 [x for x in self.glue.log if x[0] in ('choose_account', 'start_consent')]))

    def test_n13f_a_tap_over_a_lost_window_opens_a_new_chooser(self):
        c = self.cloud()
        first, second = [], []
        c.connect(lambda code, account='': first.append((code, account)))
        c.connect(lambda code, account='': second.append((code, account)))  # the chooser's answer was lost
        self.from_ui((REQUEST_CODE_ACCOUNT, -1, 'intent'))
        self.pump(lambda: second)
        self.assertEqual(([('io', '')], [('ok', B)], 2), (first, second,
                                                          len([x for x in self.glue.log if x[0] == 'choose_account'])))

    def test_n8_no_address_in_a_log_line_or_an_exception_text(self):
        logs = capture_logs(self)
        f = self.drive.put('x.txt', b'data')
        texts = []
        c = self.cloud()
        c.bind('drive:' + f, B)
        self.glue.silent = [['token', 'tok-1', A]]  # mismatch
        texts.append(run_text(lambda: c.read('drive:' + f, 100)))
        self.drive.inject = lambda req: (403, b'{"error": {"code": 403, "errors": [{"reason": "insufficientPermissions"}]}}')
        texts.append(run_text(lambda: c.write_truncate('drive:' + f, b'z')))
        self.drive.inject = lambda req: (404, b'{}')
        texts.append(run_text(lambda: c.list_backups(B)))
        texts.append(run_text(lambda: c.ensure_file('n.txt', A)))
        self.drive.inject = None
        self.glue.silent = [['status', '5']]
        texts.append(run_text(lambda: c.read('drive:' + f, 100)))
        texts.append(run_text(lambda: c.ensure_file('n.txt')))
        res = []
        self.glue.chooser_answer = ['account', A]
        self.glue.silent = [['token', 'tok-1', B]]
        c.connect(lambda code, account='': res.append(code))
        self.from_ui((REQUEST_CODE_ACCOUNT, -1, 'intent'))
        self.pump(lambda: res)
        self.glue.silent = [['resolution', '9']]
        self.glue.intent_answer = ['token', 'tok-w', B]
        c.connect(lambda code, account='': res.append(code))
        self.from_ui((REQUEST_CODE_ACCOUNT, -1, 'intent'))
        self.pump(lambda: any(x[0] == 'start_consent' for x in self.glue.log))
        self.from_ui((REQUEST_CODE, -1, 'intent'))
        self.pump(lambda: len(res) == 2)
        # the flows ran (never an empty pass), and said what happened with codes only
        self.assertEqual((['refused', 'refused'], 6), (res, len(texts)))
        self.assertIn('cloud: no token: mismatch', logs.lines)
        self.assertIn('cloud: connect: window answer mismatch', logs.lines)
        leaks = [t for t in logs.lines + [x[2] for x in texts if x[0] == 'err'] if re.search(r'alice|bob|example\.com', t)]
        self.assertEqual([], leaks)


class TestTheGlueLinter(unittest.TestCase):

    def test_n8b_the_java_glue_returns_no_exception_message(self):
        """linter: DriveAuth.java names an exception by its class only (getMessage / toString / a log call would carry the
        text of Play services' exception, which may name the account)"""
        with open(os.path.join(PLAY_DIR, 'java', 'org', 'electrum', 'cloud', 'DriveAuth.java'), encoding='utf-8') as f:
            src = f.read()
        self.assertEqual((True, []), ('getClass().getName()' in src,
                                      re.findall(r'getMessage\(|getLocalizedMessage\(|toString\(\)|\bLog\.\w\(|printStackTrace', src)))


# --- the places (PlainCloud behind the real router) -------------------------------------------------------------------

class _Accounts(_Cloud):

    def accounts_cloud(self, cls=qecloud.PlainCloud):
        cloud = self.new_cloud(cls)
        cloud.remembered = R
        return cloud

    async def chosen_place(self, lw, cloud, account, *, docs=None):
        """the person ticks Google Drive and picks `account`; «Done»; the place written"""
        cloud.choose = account
        b = self.make(lw, docs or self.seam(cloud))
        b.beginEdit()
        await self.tick(b)
        self.assertTrue(b.commitEdit())
        [p] = [x for x in self.raw_places(lw) if x['uri'].startswith('drive:')]
        await self.until(lambda: self.place(lw, p['id'])['written_hash'] is not None)
        return b, p

    @staticmethod
    def file_bytes(cloud, uri, account):
        try:
            with open(cloud.path_of(uri, account), 'rb') as f:
                return f.read()
        except FileNotFoundError:
            return None


class TestTheTickNamesTheAccount(_Accounts, _WriterCase):
    maxDiff = None

    async def test_n2_the_account_chosen_is_stored_and_shown(self):
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.accounts_cloud()
        b, p = await self.chosen_place(lw, cloud, B)
        self.assertEqual((sorted(PLACE_FIELDS + ['account']), B), (sorted(p), p.get('account')))
        uri = p['uri']
        self.assertEqual(([(uri, name_of(lw))], [], []),
                         (cloud.list_backups(B), cloud.list_backups(R), [u for u, _a in cloud.unbound]))
        self.assertEqual({B}, {a for _m, u, a in cloud.served if u == uri})
        self.assertIsNotNone(self.file_bytes(cloud, uri, B))
        row = next(r for r in b.places if r['id'] == p['id'])
        self.assertEqual(('Google Drive · bob@example.com', 'Google Drive · bob@example.com'), (row['second'], row['where']))
        # a file place stores no `account` key
        b.beginEdit()
        b._append_draft_place(qesaf.PlainDocuments.uri_for(self.file('f.txt')), 'f.txt', 'Files', False)
        await self.until(lambda: all(not x.get('checking') for x in b._draft['places']))
        self.assertTrue(b.commitEdit())
        f = next(x for x in self.raw_places(lw) if not x['uri'].startswith('drive:'))
        self.assertEqual(sorted(PLACE_FIELDS), sorted(f))

    async def test_n2b_a_choice_answered_after_the_sheet_closed_gives_no_place(self):
        lw = self.alice()
        cloud = self.accounts_cloud()
        cloud.choose = B
        cloud.defer = True
        b = self.make(lw, self.seam(cloud))
        b.beginEdit()
        await self.tick(b, settle=False)
        b.cancelEdit()
        b.beginEdit()
        cloud.answer('ok')
        await asyncio.sleep(0.3)
        self.assertEqual(([], [], []), (self.drive_rows(b), [c for c in cloud.calls if c[0] == 'ensure_file'],
                                        cloud.list_backups(B)))

    def test_n2c_the_shortened_address(self):
        self.assertEqual(['bob@example.com', 'alexander.lo…@example-mail.com', 'a…@very-long-subdomain.of-an-…',
                          'x' * 29 + '…'],
                         [cbm.short_account(a) for a in ('bob@example.com', 'alexander.longname-backups@example-mail.com',
                                                         'a@very-long-subdomain.of-an-example-domain.example', 'x' * 40)])
        self.assertEqual('Google Drive · alexander.lo…@example-mail.com',
                         cbm.cloud_second({'uri': 'drive:1', 'account': 'alexander.longname-backups@example-mail.com'}))


class TestTheOldPlaces(_Accounts, _WriterCase):

    async def place_of_1_0_1(self, reports):
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.accounts_cloud()
        cloud.reports_account = reports
        uri = cloud.put(name_of(lw), b'', account=R)  # 1.0.1 made it in the account Play services remember
        self.add_drive_place(lw, uri, pid='f1', name=name_of(lw))
        b = self.make(lw, self.seam(cloud))
        await self.until(lambda: self.place(lw)['written_hash'] is not None
                         and (not reports or 'account' in self.raw_places(lw)[0]))
        return lw, cloud, b, uri

    async def test_n3_a_place_of_1_0_1_writes_as_before_and_learns_its_account_once(self):
        lw, cloud, b, uri = await self.place_of_1_0_1(False)
        raw = self.raw_places(lw)[0]
        self.assertEqual((False, {R}, []), ('account' in raw, {a for _m, _u, a in cloud.served},
                                            [c for c in cloud.calls if c[0] == 'connect']))
        self.assertIsNotNone(self.place(lw)['written_hash'])
        lw2, cloud2, b2, uri2 = await self.place_of_1_0_1(True)
        self.assertEqual(R, self.raw_places(lw2)[0].get('account'))
        # once: a later learning of another account changes nothing stored
        cloud2.bound[uri2] = A
        b2._place_verified('f1')
        self.assertEqual((R, 'Google Drive · remembered@example.com'),
                         (self.raw_places(lw2)[0].get('account'), b2.places[0]['second']))


class TestTwoAccounts(_Accounts, _WriterCase):
    maxDiff = None

    async def test_n4_two_wallets_two_accounts_each_in_its_own(self):
        lw = self.alice()
        self.pair(lw, own=True)
        other = wallet_from_bip39(self)
        self.pair(other, own=True, seed=b'\x31' * 32)
        cloud = self.accounts_cloud()
        b1, p1 = await self.chosen_place(lw, cloud, A)
        b2, p2 = await self.chosen_place(other, cloud, B, docs=qesaf.get_documents())
        self.assertEqual(({A}, {B}, []), ({a for _m, u, a in cloud.served if u == p1['uri']},
                                          {a for _m, u, a in cloud.served if u == p2['uri']}, cloud.unbound))
        # a fresh process: the provider knows no binding; the next writes still go each to its own
        for b in (b1, b2):
            b.stop(join=3)
        fresh = qecloud.PlainCloud(cloud.directory)
        fresh.remembered = R
        qecloud.set_cloud(fresh)
        old2 = self.file_bytes(fresh, p2['uri'], B)
        self.pair(other, own=True, seed=b'\x32' * 32)  # a new channel: a new package to write
        b3 = self.make(other, qesaf.get_documents())
        await self.until(lambda: self.file_bytes(fresh, p2['uri'], B) != old2
                         and any(m == 'write_truncate' for m, _u, _a in fresh.served))
        self.assertEqual(({B}, [], None), ({a for _m, u, a in fresh.served if u == p2['uri']}, fresh.unbound,
                                           self.place(other, p2['id'])['error']))
        self.assertNotEqual(old2, self.file_bytes(fresh, p2['uri'], B))
        b3.stop(join=3)

    async def test_n4b_the_opening_gate_over_a_place_of_another_account(self):
        lw = self.alice()
        cloud = self.accounts_cloud()
        b, p = await self.chosen_place(lw, cloud, B)
        await self.until(lambda: b.rounds_run >= 1 and b._first_round_done)
        cloud.bound.clear()  # the gate's write comes after a load: only the place's own record names the account
        g = QEChannelGate(lw.wallet, b)
        g.gate_wait = 5.0
        self.addCleanup(g.stop)
        chan, _t = self.pair(lw, own=True)
        chan.set_state(ChannelState.OPENING, force=True)
        trail = []

        async def finish(c, *, send, mark_sent=None):
            trail.append('broadcast' if send else 'cancel')
            return True
        lw.finish_held_opening = finish
        n = len(cloud.served)
        g.begin(chan)

        async def run():
            try:
                await g.hold(chan, None)
            finally:
                g.end(chan)
        task = asyncio.ensure_future(run())
        await self.until(task.done, timeout=15)  # a hang guard: the values are asserted below
        if not task.done():
            task.cancel()
        self.assertEqual((['broadcast'], {B}, []), (trail, {a for _m, u, a in cloud.served[n:] if u == p['uri']},
                                                    cloud.unbound))
        self.assertIn(chan.channel_id.hex(), self.place(lw, p['id'])['written_ids'])


class TestTheKeepers(_Accounts, _WriterCase):

    async def test_n5_an_untick_of_another_place_and_a_source_noted_again_keep_the_account(self):
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.accounts_cloud()
        self.add_place(lw, self.file('a.txt'), pid='f7')
        b, p = await self.chosen_place(lw, cloud, B)
        b.beginEdit()
        b.removeDraftPlace('f7')
        b.commitIfValid()
        b.cancelEdit()
        self.assertEqual([(p['id'], B)], [(x['id'], x.get('account')) for x in self.raw_places(lw)])
        lw.note_saved_state_source('drive:s1', 'n.txt', account=B)
        lw.note_saved_state_source('drive:s1', 'n.txt')
        self.assertEqual(B, lw.saved_state_sources()['drive:s1'].get('account'))
        # a source noted without an account has no `account` key (the shape of 1.0.1)
        lw.note_saved_state_source('drive:s2', 'm.txt')
        self.assertEqual(False, 'account' in lw.saved_state_sources()['drive:s2'])


class TestTheUntickLine(_Accounts, _WriterCase):
    maxDiff = None

    async def test_n9_the_copy_stays_line_on_the_sheet_and_on_the_page(self):
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.accounts_cloud()
        b, p = await self.chosen_place(lw, cloud, B)
        line = 'The copy stays in Google Drive · bob@example.com and is no longer updated.'
        got = {}
        # the sheet: the untick shows it; closing without «Done» ends it (the place stays)
        b.beginEdit()
        b.removeDraftPlace(p['id'])
        got['sheet'] = b.cloudLeftText
        b.cancelEdit()
        got['sheet closed'] = (b.cloudLeftText, [x['id'] for x in self.raw_places(lw)])
        # the page: the untick is applied at once and re-begins the edit — the line stays; a new tick ends it
        b.beginEdit()
        b.removeDraftPlace(p['id'])
        b.commitIfValid()
        got['page'] = (b.cloudLeftText, self.raw_places(lw))
        cloud.defer = True
        b.addCloud()
        got['ticked again'] = b.cloudLeftText
        b.cancelEdit()
        self.assertEqual({'sheet': line, 'sheet closed': ('', [p['id']]), 'page': (line, []), 'ticked again': ''}, got)
        # no revoke and nothing deleted (decision 4 of BR-368)
        self.assertEqual((0, True), (cloud.forgotten, self.file_bytes(cloud, p['uri'], B) is not None))

    async def test_n9b_a_place_of_1_0_1_says_google_drive(self):
        lw = self.alice()
        cloud = self.accounts_cloud()
        uri = cloud.put(name_of(lw), b'', account=R)
        self.add_drive_place(lw, uri, pid='f1', name=name_of(lw))
        b = self.make(lw, self.seam(cloud))
        b.beginEdit()
        b.removeDraftPlace('f1')
        self.assertEqual('The copy stays in Google Drive and is no longer updated.', b.cloudLeftText)
        b.cancelEdit()

    async def test_n9c_untick_then_tick_asks_the_account_again(self):
        """acceptance 2 at the backup layer (review round 1 B-F1; reviewer B's cell, folded in): on the page, untick the Drive
        place, tick «Google Drive» again → the provider's connect (the account chooser) is asked again, and the other account
        chosen there gets the NEW place: its stored account, its writes served from that account's folder"""
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.accounts_cloud()
        b, p = await self.chosen_place(lw, cloud, B)
        first = [c[0] for c in cloud.calls].count('connect')
        b.beginEdit()
        b.removeDraftPlace(p['id'])
        b.commitIfValid()                       # the page applies the untick at once
        cloud.choose = A                        # the person picks the OTHER account in the chooser
        await self.tick(b)
        b.commitIfValid()
        await self.until(lambda: len(self.raw_places(lw)) == 1
                         and self.place(lw, self.raw_places(lw)[0]['id'])['written_hash'] is not None)
        places = self.raw_places(lw)
        q = places[0] if places else {}
        b.cancelEdit()
        self.assertEqual((1, 2, A, {A}),
                         (first, [c[0] for c in cloud.calls].count('connect'), q.get('account'),
                          {a for _m, u, a in cloud.served if u == q.get('uri')}))


# --- BR-379 ---------------------------------------------------------------------------------------------------------

class HangingCloud(qecloud.PlainCloud):
    """a write of a document hangs while `hang` is clear (set: it goes on); `in_write` is set when one begins"""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.hang = threading.Event()
        self.hang.set()
        self.in_write = threading.Event()

    def write_truncate(self, uri, data):
        self.in_write.set()
        self.hang.wait(30)
        super().write_truncate(uri, data)


class TestTheRoundsOfAPlaceThatLeft(_Accounts, _WriterCase):
    maxDiff = None

    async def test_n10_the_untick_answers_a_job_waiting_behind_a_hung_write(self):
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.accounts_cloud(HangingCloud)
        b, p = await self.chosen_place(lw, cloud, B)
        b.io_stall = 60.0
        pid = p['id']
        cloud.hang.clear()
        cloud.in_write.clear()
        self.pair(lw, own=True, seed=b'\x33' * 32)  # a new channel: round 1 writes it, and the write hangs
        b.request_write([pid])
        await self.until(cloud.in_write.is_set)
        w = b._writers[pid]
        fired = []
        finished = b._round_finished

        def recorded(package, new_incoming, results, ran=frozenset(), before=None):
            fired.append(dict(results))
            return finished(package, new_incoming, results, ran, before)
        b._round_finished = recorded
        r = b.request_write([pid])                       # round 2's job waits in the slot behind the hung write
        await self.until(lambda: w._job is not None)
        waiting = (w._job is not None, r.done.done())
        b.beginEdit()
        b.removeDraftPlace(pid)
        b.commitIfValid()                                # the page: the Drive place is not held — it leaves now
        await self.until(lambda: r.done.done(), timeout=3)
        answered = r.results[pid].result(timeout=0) if r.results[pid].done() else None
        cloud.hang.set()
        b.cancelEdit()
        self.assertEqual(((True, False), PlaceResult(False, 'gone'), True),
                         (waiting, answered, any(x.get(pid) == PlaceResult(False, 'gone') for x in fired)))

    async def test_n11_a_request_whose_round_runs_after_its_place_left(self):
        lw = self.alice()
        self.pair(lw, own=True)
        self.add_place(lw, self.file('a.txt'), pid='f1')
        self.add_place(lw, self.file('b.txt'), pid='f2')
        b = self.make(lw)
        await self.until(lambda: all(self.place(lw, x)['written_hash'] for x in ('f1', 'f2')))
        entered, go = threading.Event(), threading.Event()
        mine = []
        drain = b._drain_requests

        def held():
            reqs = drain()
            if any(r in mine for r, _p, _f in reqs) and not go.is_set():
                entered.set()
                go.wait(10)
            return reqs
        b._drain_requests = held
        r1 = b.request_write(['f1'])
        r2 = b.request_write(None)
        mine.extend([r1, r2])
        await self.until(entered.is_set)                 # a round drained them and has not read the store yet
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()
        go.set()
        await self.until(lambda: r1.done.done() and r2.done.done(), timeout=5)
        got = (r1.done.done(), r2.done.done())
        res1 = r1.done.result(timeout=0) if r1.done.done() else None
        res2 = r2.done.result(timeout=0) if r2.done.done() else None
        b.cancelEdit()
        self.assertEqual(((True, True), {'f1': PlaceResult(False, 'gone')}, PlaceResult(False, 'gone'), True),
                         (got, res1, res2 and res2['f1'], bool(res2) and res2['f2'].ok))


class TestTheGateAndALeftPlace(_Accounts, _WriterCase):
    maxDiff = None

    async def gate_over(self, lw, b, *, gate_wait):
        await self.until(lambda: b.rounds_run >= 1 and b._first_round_done)
        g = QEChannelGate(lw.wallet, b)
        g.gate_wait = gate_wait
        self.addCleanup(g.stop)
        chan, _t = self.pair(lw, own=True, seed=b'\x34' * 32)  # the channel being opened (another than the cell's first)
        chan.set_state(ChannelState.OPENING, force=True)
        trail, phases, timeouts = [], [], []

        async def finish(c, *, send, mark_sent=None):
            trail.append('broadcast' if send else 'cancel')
            return True
        lw.finish_held_opening = finish
        evaluate, on_timeout = g._evaluate, g._on_timeout

        def recorded(gate):
            evaluate(gate)
            phases.append(gate.phase)
        g._evaluate = recorded
        g._on_timeout = lambda *a: (timeouts.append(1), on_timeout(*a))
        g.begin(chan)

        async def run():
            try:
                await g.hold(chan, None)
            finally:
                g.end(chan)
        return g, chan, trail, phases, timeouts, asyncio.ensure_future(run())

    async def test_n16_a_removed_place_never_flashes_backup_failed(self):
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.accounts_cloud(HangingCloud)
        self.add_place(lw, self.file('a.txt'), pid='f7')
        b, p = await self.chosen_place(lw, cloud, B)
        b.io_stall = 60.0
        cloud.hang.clear()
        cloud.in_write.clear()
        g, chan, trail, phases, timeouts, task = await self.gate_over(lw, b, gate_wait=10.0)
        # the file place holds the new channel; the Drive place's write of it hangs
        await self.until(lambda: cloud.in_write.is_set() and chan.channel_id.hex() in self.place(lw, 'f7')['written_ids'])
        before = (cloud.in_write.is_set(), list(trail))  # the gate waits: nothing sent yet
        b.beginEdit()
        b.removeDraftPlace(p['id'])                      # the Drive place, its write hung, leaves while the gate waits
        b.commitIfValid()
        await self.until(task.done, timeout=10)  # a hang guard: the values are asserted below
        if not task.done():
            task.cancel()
        cloud.hang.set()
        b.cancelEdit()
        self.assertEqual(((True, []), ['broadcast'], False, []), (before, trail, 'backup_failed' in phases, timeouts))

    async def restart_over(self, lw, b, cloud):
        """the wallet loaded again with an own opening that waited (its mark 1 h old: fresh, so «written» would send it by
        itself): the gate of this process takes it as a restart and asks a round; the Drive place's write of it hangs"""
        await self.until(lambda: b.rounds_run >= 1 and b._first_round_done)
        b.io_stall = 60.0
        cloud.hang.clear()
        cloud.in_write.clear()
        chan, _t = self.pair(lw, own=True, seed=b'\x35' * 32)
        chan.set_state(ChannelState.OPENING, force=True)
        chan.storage['init_height'] = 1000
        cid = chan.channel_id.hex()
        update_store(lw.wallet.db, lambda st: st['gate'].__setitem__(cid, {'since': int(time.time() - 3600)}))
        # the facts a restart reads from the chain (the helper of test_qml_channel_backup_writer's restart cells)
        for patch in (mock.patch.object(gm, '_complete_tx', lambda w, c: object()),
                      mock.patch.object(gm, '_inputs_unspent', lambda w, tx: True),
                      mock.patch.object(lw.wallet.adb, 'get_local_height', lambda: 1010)):
            patch.start()
            self.addCleanup(patch.stop)
        trail, phases = [], []

        async def finish(c, *, send, mark_sent=None):
            trail.append('broadcast' if send else 'cancel')
            return True
        lw.finish_held_opening = finish
        g = QEChannelGate(lw.wallet, b)
        g.gate_wait = 5.0
        self.addCleanup(g.stop)
        evaluate = g._evaluate

        def recorded(gate):
            evaluate(gate)
            phases.append(gate.phase)
        g._evaluate = recorded
        await self.until(lambda: cloud.in_write.is_set() and g._gate(chan.channel_id) is not None)
        return g, chan, trail, phases

    async def last_place_left(self, *, live, manual):
        """a gate waits on the one Drive place (its write hangs); the person unticks it on the page; «Share manually» as
        given. -> (the ends of the opening, the failure phase seen after the untick, places stored, manual stored)"""
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.accounts_cloud(HangingCloud)
        b, p = await self.chosen_place(lw, cloud, B)
        if manual:
            update_store(lw.wallet.db, lambda st: st.update(manual=True))  # «Share manually» ticked beside Drive
        task = None
        if live:
            b.io_stall = 60.0
            cloud.hang.clear()
            cloud.in_write.clear()
            g, chan, trail, phases, timeouts, task = await self.gate_over(lw, b, gate_wait=2.0)
            await self.until(cloud.in_write.is_set)
        else:
            g, chan, trail, phases = await self.restart_over(lw, b, cloud)
        del phases[:]                                    # what the gate shows from the untick on
        b.beginEdit()
        b.removeDraftPlace(p['id'])                      # the last place leaves while the gate waits
        b.commitIfValid()
        await self.until(lambda: trail or {'backup_failed', 'decide'} & set(phases), timeout=10)  # a hang guard
        cloud.hang.set()
        if task is not None:
            task.cancel()
        b.cancelEdit()
        failure = next((x for x in ('backup_failed', 'decide') if x in phases), None)
        return trail, failure, self.raw_places(lw), bool(load_store(lw.wallet.db)['manual'])

    async def test_n16b_a_gate_whose_last_place_left_never_sends_as_written(self):
        self.assertEqual(([], 'backup_failed', [], False), await self.last_place_left(live=True, manual=False))

    async def test_n16b_live_with_share_manually_sends(self):
        self.assertEqual((['broadcast'], None, [], True), await self.last_place_left(live=True, manual=True))

    async def test_n16b_restart_without_share_manually_asks_the_person(self):
        self.assertEqual(([], 'decide', [], False), await self.last_place_left(live=False, manual=False))

    async def test_n16b_restart_with_share_manually_sends(self):
        self.assertEqual((['broadcast'], None, [], True), await self.last_place_left(live=False, manual=True))

    async def test_n16c_the_last_place_left_before_the_gate_waits_never_sends_as_written(self):
        """review round 1 A-F2: «Open Channel…» passed with a place chosen; while the opening runs the person unticks the
        last place on the page, «Share manually» off; then the core hands the gate its channel (hold) — no «written», the
        window shows «backup not saved» with the person's three choices, nothing is sent"""
        lw = self.alice()
        self.pair(lw, own=True)
        self.add_place(lw, self.file('a.txt'), pid='f1')
        b = self.make(lw)
        await self.until(lambda: b.rounds_run >= 1 and b._first_round_done)
        chosen = b.place_chosen()                        # what qechannelopener._place_chosen asked at «Open Channel…»
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()                                # the page: removing the last tick applies (design v2 §2.8)
        b.cancelEdit()
        g, chan, trail, phases, timeouts, task = await self.gate_over(lw, b, gate_wait=1.0)
        await self.until(lambda: trail or 'backup_failed' in phases, timeout=10)  # a hang guard
        view = g.live_view()
        task.cancel()
        self.assertEqual((True, [], False, [], 'backup_failed', ['retry', 'manual', 'cancel']),
                         (chosen, self.raw_places(lw), bool(load_store(lw.wallet.db)['manual']), trail, view['state'],
                          [x['action'] for x in view['buttons']]))


    async def test_n16d1_the_last_place_left_while_the_round_runs_fails_at_once(self):
        """BR-382 (track backup-honest, plan v2 D6, recheck E11): the gate waits on its one place (a hung write); the person
        unticks it, «Share manually» off — «Backup not saved» at once (no 60 s wait: no timeout fired), never «…written
        to .» (the window's lines right after the untick, the gate still saving), nothing sent"""
        lw = self.alice()
        self.pair(lw, own=True)
        cloud = self.accounts_cloud(HangingCloud)
        b, p = await self.chosen_place(lw, cloud, B)
        b.io_stall = 60.0
        cloud.hang.clear()
        cloud.in_write.clear()
        g, chan, trail, phases, timeouts, task = await self.gate_over(lw, b, gate_wait=60.0)
        await self.until(cloud.in_write.is_set)
        b.beginEdit()
        b.removeDraftPlace(p['id'])
        b.commitIfValid()
        after = g.live_view()                            # E11: the answers of the removed job have not reached the loop yet
        await self.until(lambda: trail or 'backup_failed' in phases, timeout=10)  # a hang guard
        view = g.live_view()
        cloud.hang.set()
        task.cancel()
        b.cancelEdit()
        self.assertEqual((('saving', []), [], [], 'backup_failed', ['retry', 'manual', 'cancel']),
                         ((after['state'], after['lines']), trail, timeouts, view['state'],
                          [x['action'] for x in view['buttons']]))

    async def test_n16d2_no_place_at_hold_fails_at_once(self):
        """BR-382 (plan v2 D6): the last place left before the gate waits, «Share manually» off — «Backup not saved» once
        the gate's (empty) round ends, not after gate_wait (60 s here: no timeout fired), nothing sent"""
        lw = self.alice()
        self.pair(lw, own=True)
        self.add_place(lw, self.file('a.txt'), pid='f1')
        b = self.make(lw)
        await self.until(lambda: b.rounds_run >= 1 and b._first_round_done)
        b.beginEdit()
        b.removeDraftPlace('f1')
        b.commitIfValid()
        b.cancelEdit()
        g, chan, trail, phases, timeouts, task = await self.gate_over(lw, b, gate_wait=60.0)
        await self.until(lambda: trail or 'backup_failed' in phases, timeout=10)  # a hang guard
        view = g.live_view()
        task.cancel()
        self.assertEqual(([], [], 'backup_failed', [], ['retry', 'manual', 'cancel']),
                         (trail, timeouts, view['state'], self.raw_places(lw), [x['action'] for x in view['buttons']]))


# --- restore: the find, the re-read, «View» -----------------------------------------------------------------------------

class _RestoreAccounts(_Accounts, _RestoreCase):

    def backup_over(self, lw, cloud):
        from electrum.gui.qml.qechannelbackup import QEChannelBackup
        backup = QEChannelBackup(lw.wallet, documents=self.seam(cloud), daemon_lookup=lambda: None, start=False)
        self.objects.append(backup)
        self.addCleanup(delete_qobject, backup)
        return backup


class TestTheFindInAnAccount(_RestoreAccounts):
    maxDiff = None

    async def test_n6_another_account_really_reads_that_account(self):
        old, chans, text = self.old_phone(channels=2, seq=8)
        cloud = self.accounts_cloud()
        uri = cloud.put(name_of(old), (text + '\n').encode(), account=B)
        other_file = cloud.put('x.txt', b'', account=A)
        lw = self.phone()
        r = self.restore(lw, self.backup_over(lw, cloud))
        cloud.choose = A
        r.findInCloud()
        self.assertTrue(await self.until(lambda: not r.busy))
        first = ([(m, u, a) for m, u, a in cloud.served], r.cloudEmpty)
        n = len(cloud.served)
        cloud.choose = B
        r.findInCloudAgain()
        self.assertTrue(await self.until(lambda: r.phase == 'found'))
        self.assertEqual(([('read', other_file, A)], True), first)
        self.assertEqual(([('read', uri, B)], {uri}, B, []),
                         (cloud.served[n:], set(lw.saved_state_sources()), lw.saved_state_sources().get(uri, {}).get('account'),
                          cloud.unbound))
        self.assertEqual({c.channel_id for c in chans}, set(lw.channel_backups))


class TestTheReread(_RestoreAccounts):
    maxDiff = None

    def provider(self, lw, backup):
        return crm.saved_state_provider(types.SimpleNamespace(wallet=lw.wallet, channelBackup=backup))

    async def test_n7_places_and_sources_in_their_accounts_a_source_of_1_0_1_learns(self):
        old, _chans, text = self.old_phone(channels=1, seq=3)
        cloud = self.accounts_cloud()
        cloud.reports_account = True
        lw = self.phone()
        backup = self.backup_over(lw, cloud)
        place_uri = cloud.put(name_of(lw), b'', account=B)
        self.add_drive_place(lw, place_uri, pid='f1', name=name_of(lw))
        cbm.update_store(lw.wallet.db, lambda st: st['places'][0].update(account=B))
        src_b = cloud.put('b.txt', (text + '\n').encode(), account=B)
        src_old = cloud.put('o.txt', (text + '\n').encode(), account=R)
        lw.note_saved_state_source(src_b, 'b.txt', account=B)
        lw.note_saved_state_source(src_old, 'o.txt')
        readings = await asyncio.get_running_loop().run_in_executor(None, self.provider(lw, backup))
        self.assertEqual(({src_b: True, src_old: True, place_uri: True},
                          {src_b: B, src_old: R, place_uri: B}, [('read', src_old)]),
                         ({x.key: x.ok for x in readings}, {u: a for _m, u, a in cloud.served}, cloud.unbound))
        self.assertEqual((B, R), (lw.saved_state_sources()[src_b].get('account'), lw.saved_state_sources()[src_old].get('account')))

    async def test_n15_a_source_removed_during_the_reread_is_never_made_again(self):
        old, _chans, text = self.old_phone(channels=1, seq=3)
        entered, go = threading.Event(), threading.Event()

        class Held(qecloud.PlainCloud):
            def read(self, uri, max_bytes):
                data = super().read(uri, max_bytes)
                entered.set()
                go.wait(10)
                return data
        cloud = self.accounts_cloud(Held)
        cloud.reports_account = True
        lw = self.phone()
        backup = self.backup_over(lw, cloud)
        src = cloud.put('o.txt', (text + '\n').encode(), account=R)
        lw.note_saved_state_source(src, 'o.txt')
        fut = asyncio.get_running_loop().run_in_executor(None, self.provider(lw, backup))
        await self.until(entered.is_set)
        lw.forget_saved_state_source(src)                # «Remove from the list» while the file is being read
        go.set()
        await asyncio.wait_for(fut, 10)
        self.assertEqual(({}, R), (lw.saved_state_sources(), cloud.account_of(src)))


class TestViewAStoppedPlace(_RestoreAccounts):

    async def test_n14_view_reads_a_stopped_place_in_its_account(self):
        lw = self.phone()
        cloud = self.accounts_cloud()
        backup = self.backup_over(lw, cloud)
        uri = cloud.put(name_of(lw), b'not a package', account=B)
        self.add_drive_place(lw, uri, pid='f1', name=name_of(lw))
        cbm.update_store(lw.wallet.db, lambda st: st['places'][0].update(account=B, error='diverged'))
        r = self.restore(lw, backup)
        r.openPlace('f1')
        self.assertTrue(await self.until(lambda: not r.busy and cloud.served))
        self.assertEqual(([('read', uri, B)], []), (cloud.served, cloud.unbound))


if __name__ == '__main__':
    unittest.main()
