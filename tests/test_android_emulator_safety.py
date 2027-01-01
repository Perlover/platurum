"""Platurum (BR-462, track emu-safety-1, plan v2 + edits E1–E16): the channel-safety scenarios S10–S12, the stand family Ф6,
the pinned decoder and the review fixes F1/F4/F5/F6 of the emulator harness, on the desktop (no emulator, no Docker).

Behaviour (the harness's modules run):
- TestHandoverPeers (F6, D1): W1's handed file must hold exactly one channel per stand peer, each with THAT peer's node
  id, stored at 10.0.2.2:<its port>, at its state; the rewrite moves every stand port.
- TestOracleTimeoutIsHarness (F4): an OracleTimeout escaping a scenario is that scenario's error in a smoke, the others
  keep their results.
- TestSettleInFinally (F5): B is settled after a scenario that raised, before the error leaves run_scenario; a settle that
  fails is kept beside the scenario's own error; the REAL scenario modules, each made to fail, leave B settled after
  exactly S7–S11 (BR-462 F5, plan v1's F5 row).
- TestPeerAtPoint (D8): with a point the oracle reads that channel among several; without one, one channel only.
- TestF6Gates (plan v2 E5(b), fix round 1 A-2): before the install a Ci reached by W1, or holding its channel at another
  ctn than the stand left or not OPEN, is a harness error; after the start without the probe, W1 among a Ci's peers is.
- TestFaultOnly (E11): entry.sh's grammar of `ONLY=S<n>:<fault id>` (refusals before any queue), the work-dir file the
  runner reads, and a prove that proved nothing being an error.
- TestS12Judges, TestS11Judge, TestChooser: the named checks of S11/S12 judged on given values.
- TestFloor (D6): S1's floor over every payment and funding the stand made, fees from a stand-in bitcoind.
- TestDecoder (D3): the pinned decoder's code (run here on this tree's electrum as a stand-in for the tag's) on packages
  made by the product's writer: keyed → ids; legacy → `xpub_opens`; a key from the xpub → unreadable.
Fix round 1 of track emu-sessions (BR-553, review B):
- TestIncomingAfterTheAppIsLeft (B 5): the REAL run() of S19 and S20 — B opens its channel only after Android resumed
  another package's activity and 1 s more; an app never left is a harness error.
- TestS20ReadsDownload (B 3): S20's «the channel in no file» reads every file of Download.
- TestS28Controls (review of track emu-exact, finding 1): the controls of S28 WHERE its run uses them — the control after
  the answer asks for a request by name, «Back» is tried over Home before the damage, the job must have gone before it
  comes back; the device is answered by hand.
Linters (they read files as TEXT — labelled each):
- TestMemoWordsLinter (F1): no B request memo of a scenario holds a BIP39 word.
- TestPinnedDecoderLinter (D3): stand.sh pins the commit of the tag v1.0.3 and the decoder's container mounts no /ref.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)
sys.path.insert(0, os.path.join(EMU, 'stand'))

import handover  # noqa: E402
from emutest import peer as peermod  # noqa: E402
from emutest import places, safety  # noqa: E402
from emutest.device import HarnessError  # noqa: E402

W1 = '02' + 'aa' * 32
B = '03' + 'bb' * 32
C1 = '02' + 'c1' * 32


def outcome(f):
    try:
        return f()
    except handover.HandoverError:
        return 'refused'


class TestHandoverPeers(unittest.TestCase):
    def peers(self, b_chans=1, c_chans=1):
        ch = lambda lctn, rctn: {'remote_pubkey': W1, 'local_ctn': lctn, 'remote_ctn': rctn}
        return [{'node': B, 'port': 9735, 'channels': [ch(3, 4)] * b_chans},
                {'node': C1, 'port': 9736, 'channels': [ch(1, 2)] * c_chans}]

    def test_f6_each_channel_with_its_own_peer(self):
        ok = [(B, ['10.0.2.2:9735'], 4, 3), (C1, ['10.0.2.2:9736'], 2, 1)]
        cases = {
            'as handed': (ok, self.peers()),
            'the channel to B is with another node': ([('03' + 'dd' * 32, ['10.0.2.2:9735'], 4, 3), ok[1]], self.peers()),
            'B\'s channel stored at C1\'s port': ([(B, ['10.0.2.2:9736'], 4, 3), ok[1]], self.peers()),
            'two channels to B, none to C1': ([ok[0], ok[0]], self.peers()),
            'C1\'s channel behind C1': ([ok[0], (C1, ['10.0.2.2:9736'], 1, 1)], self.peers()),
            'B holds two channels': (ok, self.peers(b_chans=2)),
            'one channel missing': (ok[:1], self.peers()),
        }
        got = {k: outcome(lambda c=c, p=p: handover.check_channels(c, p, W1)) for k, (c, p) in cases.items()}
        self.assertEqual({'as handed': True, 'the channel to B is with another node': 'refused',
                          'B\'s channel stored at C1\'s port': 'refused', 'two channels to B, none to C1': 'refused',
                          'C1\'s channel behind C1': 'refused', 'B holds two channels': 'refused',
                          'one channel missing': 'refused'}, got)

    def test_d1_the_rewrite_of_every_stand_port(self):
        def run(addrs):
            db = {'channels': {'ab' * 32: {'peer_network_addresses': dict(addrs)}}}
            try:
                handover.rewrite_db(db)
                return sorted(db['channels']['ab' * 32]['peer_network_addresses'])
            except handover.HandoverError:
                return 'refused'
        got = {'C5': run({'127.0.0.1:9740': 1}), 'B': run({'127.0.0.1:9735': 1}),
               'a port outside the stand': run({'127.0.0.1:9741': 1}),
               'two stand ports': run({'127.0.0.1:9735': 1, '127.0.0.1:9736': 2})}
        self.assertEqual({'C5': ['10.0.2.2:9740'], 'B': ['10.0.2.2:9735'], 'a port outside the stand': 'refused',
                          'two stand ports': 'refused'}, got)


def _runner():
    from emutest import runner
    return runner


class _Dev:
    def __init__(self):
        self.stopped_pids = set()

    def logcat_offset(self):
        return 0

    def pid(self):
        return None

    def logcat_since(self, off):
        return []

    def app_log(self, pid):
        return []

    def app_log_sizes(self):
        return {}

    def app_log_since(self, sizes):
        return []


def _ctx(settle):
    runner = _runner()
    c = runner.Ctx.__new__(runner.Ctx)
    c.dev = _Dev()
    c.options = {}
    c.allowlist_lines = []
    c.last_teardown = None
    c.stand = types.SimpleNamespace(b=types.SimpleNamespace(settled=settle))
    c.save_evidence = lambda name, **k: name
    return c


class TestOracleTimeoutIsHarness(unittest.TestCase):
    def test_f4_a_scenario_whose_oracle_timed_out_is_that_scenarios_error(self):
        runner = _runner()
        self.assertTrue(issubclass(peermod.OracleTimeout, HarnessError))

        def raising(ctx):
            raise peermod.OracleTimeout('B list_channels: TimeoutError')
        scens = {'S7': types.SimpleNamespace(TITLE='a', run=raising, DETECTORS=False),
                 'S8': types.SimpleNamespace(TITLE='b', run=lambda ctx: [runner.Check('s8.x', True)], DETECTORS=False)}
        orig = runner.load_scenario
        runner.load_scenario = lambda sid: scens[sid]
        try:
            out, _ = runner.smoke(_ctx(lambda: {}), ['S7', 'S8'])
        finally:
            runner.load_scenario = orig
        self.assertEqual([('S7', 'error', 'B list_channels: TimeoutError'), ('S8', 'green', None)],
                         [(e['id'], e['status'], e.get('note')) for e in out])


class TestSettleInFinally(unittest.TestCase):
    def test_f5_b_settled_before_the_error_leaves(self):
        runner = _runner()
        order = []

        def settle():
            order.append('settled')
            return {}

        def failing(ctx):
            order.append('scenario raised')
            raise HarnessError('S8: the page did not open')
        scen = types.SimpleNamespace(run=failing, SETTLES_B=True, DETECTORS=False)
        ctx = _ctx(settle)
        try:
            ctx.run_scenario(scen)
            order.append('returned')
        except HarnessError as e:
            order.append(f'error left: {e}')
        self.assertEqual(['scenario raised', 'settled', 'error left: S8: the page did not open'], order)

    def test_f5_a_settle_that_fails_is_kept_beside_the_error(self):
        runner = _runner()

        def settle():
            raise peermod.OracleTimeout('B\'s channel did not settle in 60 s')
        scens = {'S9': types.SimpleNamespace(TITLE='c', SETTLES_B=True, DETECTORS=False,
                                             run=lambda ctx: (_ for _ in ()).throw(HarnessError('S9: no request page')))}
        orig = runner.load_scenario
        runner.load_scenario = lambda sid: scens[sid]
        try:
            out, _ = runner.smoke(_ctx(settle), ['S9'])
        finally:
            runner.load_scenario = orig
        self.assertEqual(('error', 'S9: no request page',
                          'B did not settle after the scenario: B\'s channel did not settle in 60 s'),
                         (out[0]['status'], out[0]['note'], out[0].get('teardown')))

    def test_f5_no_settle_for_a_scenario_without_b(self):
        calls = []
        scen = types.SimpleNamespace(run=lambda ctx: [], DETECTORS=False)
        _ctx(lambda: calls.append(1)).run_scenario(scen)
        self.assertEqual([], calls)

    def test_f5_the_real_scenarios_that_leave_b_settled(self):
        """every file of scenarios/ loaded as the runner loads it, its run() made to fail at once: the scenarios after
        which run_scenario settled B before the error left. Expected from BR-462's F5 (S7–S9) and plan v1's F5 row (S7–S11,
        kept by v2) — every scenario that pays or is paid over B's channel, S17 and S18 of BR-553 too"""
        runner = _runner()
        sdir = os.path.join(EMU, 'scenarios')
        sids = sorted((n[:-3].upper() for n in os.listdir(sdir) if re.fullmatch(r's\d+\.py', n)), key=lambda s: int(s[1:]))
        settled = []
        for sid in sids:
            scen = runner.load_scenario(sid)
            calls = []

            def failing(ctx, sid=sid):
                raise HarnessError(f'{sid}: made to fail at its start')
            scen.run = failing
            with self.assertRaises(HarnessError):
                _ctx(lambda: calls.append('settled') or {}).run_scenario(scen)
            if calls:
                settled.append(sid)
        self.assertEqual((['S1', 'S2', 'S3', 'S4', 'S5', 'S6', 'S7', 'S8', 'S9', 'S10', 'S11', 'S12', 'S13', 'S14', 'S15',
                           'S16', 'S17', 'S18', 'S19', 'S20', 'S21', 'S22', 'S23', 'S24', 'S25', 'S26', 'S27',
                           'S28', 'S29', 'S30', 'S31', 'S32', 'S33', 'S34', 'S35', 'S36', 'S37', 'S38', 'S39', 'S40', 'S41'],
                          # BR-618 (track amount-btc): S24's request is paid by B; BR-632 (track emu-offer): S25 pays CLN,
                          # never B; BR-644 (track emu-update): S26 pays B over its own channel, read by its own Peer;
                          # BR-654 (track labels): S27 pays the miner on-chain, never B; BR-704: S28 pays nobody;
                          # BR-679 (track emu-lnurl): S29 pays CLN, never B; BR-732 (track emu-close): S30–S33 close
                          # channels of C1–C5 and pay nothing over B's; BR-747 (track emu-sharelog): S34 pays nobody;
                          # BR-738 (track emu-away): S35 pays B; BR-819, BR-820 (track emu-daily): S36, S37 and S40 are paid
                          # by B, S38 pays it, S39 pays nobody; BR-871 (track emu-swap): S41 swaps with B over its channel
                          ['S7', 'S8', 'S9', 'S10', 'S11', 'S17', 'S18', 'S24', 'S35', 'S36', 'S37', 'S38', 'S40', 'S41']),
                         (sids, settled))


class TestSettingsDamagedReaders(unittest.TestCase):
    """BR-704: what S28 claims «no connection» by, and how its outcomes become checks. No emulator here"""
    UID = '10192'
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.s28 = _runner().load_scenario('S28')

    @staticmethod
    def line(local, rem, state, uid):
        """a line of /proc/net/tcp as the kernel prints it (Documentation/networking/proc_net_tcp)"""
        return f'   0: {local} {rem} {state} 00000000:00000000 00:00000000 00000000 {uid}        0 4242 1 0000000000000000 20 4 30 10 -1'

    def test_the_table_of_sockets(self):
        # by hand: 10.0.2.2 is 0A.00.02.02, printed in host order 0202000A; port 51001 = C739; 127.0.0.1 is 0100007F, 51002 = C73A
        stand, default, local = '0202000A:C739', '0100007F:C73A', '0F02000A:9C40'
        mapped = '0000000000000000FFFF0000' + stand
        lines = ['T', self.line(local, stand, '01', self.UID), self.line(local, stand, '01', '1000'),
                 'T', self.line('0' * 24 + local, mapped, '01', self.UID), self.line(local, default, '02', self.UID),
                 'T', self.line('0100007F:1F90', '00000000:0000', '0A', self.UID), '', 'T']
        got = {'three sockets': self.s28.socket_reads(lines, self.UID), 'none': self.s28.socket_reads(['T', 'T'], self.UID),
               'never read': self.s28.socket_reads([''], self.UID)}
        self.assertEqual({'three sockets': (4, {'10.0.2.2:51001': 2, '127.0.0.1:51002': 1}), 'none': (2, {}),
                          'never read': (0, {})}, got)

    def test_a_reader_that_saw_nothing_is_blind(self):
        read = {'log_lines': 9, 'net_lines': ['starting network'], 'name_lines': ['getting fx quotes'], 'socket_reads': 9,
                'remotes': {'10.0.2.2:51001': 3}, 'default_server': 1}
        nameless = {**read, 'name_lines': []}
        self.assertEqual(([], ['the log of requests by name'], []),
                         (self.s28.blind(read, by_name=True), self.s28.blind(nameless, by_name=True), self.s28.blind(nameless)))
        got = {'all three': self.s28.blind(read), 'no log line': self.s28.blind({**read, 'net_lines': []}),
               'another address': self.s28.blind({**read, 'remotes': {'127.0.0.1:51002': 1}}),
               'nothing at the default server': self.s28.blind({**read, 'default_server': 0})}
        self.assertEqual({'all three': [], 'no log line': ['the log'], 'another address': ['the table of sockets'],
                          'nothing at the default server': ['the listener at the default server']}, got)

    def outcome(self, steps, cid='s28.app_quiet', **ctx):
        """the status and the kind of the check `cid` after `steps` of a Run without a device"""
        r = self.s28.Run(types.SimpleNamespace(save_evidence=lambda name: name, **ctx))
        for method, args in steps:
            getattr(r, method)(*args)
        c = {x.id: x for x in r.checks()}[cid]
        return c.ok, c.kind

    def test_quiet_is_green_only_with_its_control(self):
        none = {'log_lines': 9, 'net_lines': [], 'name_lines': [], 'socket_reads': 9, 'window_s': 3.0, 'remotes': {},
                'default_server': 0}
        seen = {**none, 'net_lines': ['starting network'], 'name_lines': ['getting fx quotes'], 'remotes': {'10.0.2.2:51001': 3}, 'default_server': 1}
        cid = 's28.app_quiet'
        quiet, control = ('judge_quiet', (cid, 'before', none)), ('judge_control', (cid, 'after', seen))
        got = {'quiet, then seen by all': self.outcome([quiet, control]),
               'quiet, no control reached': self.outcome([quiet]),
               'quiet, the control blind': self.outcome([quiet, ('judge_control', (cid, 'after', {**seen, 'remotes': {}}))]),
               'a log line alone': self.outcome([('judge_quiet', (cid, 'before', {**none, 'net_lines': ['x']})), control]),
               'a socket alone': self.outcome([('judge_quiet', (cid, 'before', {**none, 'remotes': {'1.2.3.4:5': 1}})), control]),
               'the default server alone': self.outcome([('judge_quiet', (cid, 'before', {**none, 'default_server': 1})), control]),
               'a request by name alone': self.outcome([('judge_quiet', (cid, 'before', {**none, 'name_lines': ['x']})), control]),
               'the control without a name': self.outcome([quiet, ('judge_control', (cid, 'after', {**seen, 'name_lines': []},
                                                                                      True))]),
               'the sockets never read': self.outcome([('judge_quiet', (cid, 'before', {**none, 'socket_reads': 0})), control]),
               'the log empty': self.outcome([('judge_quiet', (cid, 'before', {**none, 'log_lines': 0})), control]),
               'the sockets read too seldom': self.outcome([('judge_quiet', (cid, 'before', {**none, 'window_s': 10.0})), control])}
        self.assertEqual({'quiet, then seen by all': (True, 'assert'), 'quiet, no control reached': (False, 'missing'),
                          'quiet, the control blind': (False, 'missing'), 'a log line alone': (False, 'assert'),
                          'a socket alone': (False, 'assert'), 'the default server alone': (False, 'assert'),
                          'a request by name alone': (False, 'assert'), 'the control without a name': (False, 'missing'),
                          'the sockets never read': (False, 'missing'), 'the log empty': (False, 'missing'),
                          'the sockets read too seldom': (False, 'missing')}, got)

    def test_what_the_log_says(self):
        """lines as the app writes them (the green run cce61c074-20261223-181016-smoke; the rates' line: exchange_rate.py)"""
        net = '20261223T193738.658121Z |     INFO | network | starting network'
        name = '20261223T193739.101010Z |     INFO | exchange_rate.CoinGecko | getting fx quotes for USD'
        history = '20261223T193739.101010Z |     INFO | exchange_rate.CoinGecko | requesting fx history for USD'
        other = '20261223T193701.000000Z |     INFO | gui.qml.qefx | fx: fiat turned on at the first start'
        self.assertEqual([{'log_lines': 0, 'net_lines': [], 'name_lines': []},
                          {'log_lines': 4, 'net_lines': [net], 'name_lines': [name, history]}],
                         [self.s28.said(['']), self.s28.said([other, net, '', name, history])])

    def test_a_window_of_a_growing_file(self):
        """by hand: `one` and `two` were finished before 8, `three` was under way at 10 and finished at 15, `four` never"""
        body = b'one\ntwo\nthree\r\nfour'
        got = [self.s28.lines_between(body, a, b) for a, b in ((0, 8), (8, 10), (10, 15), (0, 19), (15, 19), (19, 19))]
        self.assertEqual([['one', 'two'], [], ['three'], ['one', 'two', 'three'], [], []], got)

    def test_the_kinds_of_a_quiet_run_of_the_job(self):
        """a run that never ended is a timeout (no assertion was made), one that ended otherwise an assertion"""
        ended = {'log_lines': 9, 'net_lines': [], 'name_lines': [], 'socket_reads': 9, 'window_s': 3.0, 'remotes': {},
                 'default_server': 0, 'end': 'the job is done', 'no_check': 1}
        cid = 's28.job_quiet'
        got = {k: self.outcome([('judge_job', ('job №1', {**ended, **v}))], cid)
               for k, v in {'ended by itself': {}, 'never ended': {'end': None, 'no_check': 0}, 'checked': {'no_check': 0},
                            'connected': {'remotes': {'1.2.3.4:5': 1}, 'end': None}}.items()}
        self.assertEqual({'ended by itself': (False, 'missing'), 'never ended': (False, 'timeout'),      # (no control yet)
                          'checked': (False, 'assert'), 'connected': (False, 'assert')}, got)

    def test_the_job_is_kept_or_not(self):
        """the answers of `cmd jobscheduler get-job-state` as recorded (fixtures/s12-job-state-*.txt)"""
        got = {}
        for state in ('scheduled', 'unknown'):
            with open(os.path.join(EMU, 'fixtures', f's12-job-state-{state}.txt'), encoding='utf-8') as f:
                dev = types.SimpleNamespace(shell=lambda cmd, check=True, out=f.read(): out)
            r = self.s28.Run(types.SimpleNamespace(save_evidence=lambda name: name, dev=dev))
            got[state] = (r.kept('the message'), {k: v[0] for k, v in r.reds.items()})
        self.assertEqual({'scheduled': (True, {}), 'unknown': (False, {'s28.job_kept': 'assert'})}, got)

    def test_the_job_is_back_or_not(self):
        cid = 's28.job_back'
        got = {k: self.outcome([('judge_job_back', v)] if v else [], cid) for k, v in {
            'back': ('unknown', 'waiting', True), 'not back': ('unknown', 'unknown', True),
            'back in another session': ('unknown', 'waiting', False), 'not reached': None}.items()}
        self.assertEqual({'back': (True, 'assert'), 'not back': (False, 'assert'), 'back in another session': (False, 'assert'),
                          'not reached': (False, 'missing')}, got)

    def test_back_is_claimed_only_when_it_arrives(self):
        """Back over Home: the trees after each press; then what s28.back becomes when the message stood its two presses"""
        home = [{'depth': 0, 'class': 'QQuickRootItem', 'name': '', 'opacity': 1.0}]
        asks = home + [{'depth': 1, 'class': 'QQuickPopupItem', 'name': '', 'opacity': 1.0, 'title': 'Close Platurum?'}]
        got = {}
        for label, screens in {'opens and closes': [asks, home], 'never arrives': [home, home],
                               'only the first arrives': [asks, asks]}.items():
            left, now = list(screens), []

            def press(code):
                now[:] = [left.pop(0)] if code == '4' else now
            ctx = types.SimpleNamespace(dev=types.SimpleNamespace(keyevent=press), save_evidence=lambda name: name,
                                        wait_for=lambda pred, timeout, step=1.0: pred(now[0]))
            r = self.s28.Run(ctx)
            r.no_back = self.s28.back_arrives(ctx)
            r.judge_back()
            c = {x.id: x for x in r.checks()}['s28.back']
            got[label] = (c.ok, c.kind, len(left))
        r = self.s28.Run(ctx)
        r.judge_back()
        got['never tried'] = 's28.back' in r.greens
        self.assertEqual({'opens and closes': (True, 'assert', 0), 'never arrives': (False, 'missing', 1),
                          'only the first arrives': (False, 'missing', 0), 'never tried': False}, got)

    def test_a_window_ends_right_before_the_tap(self):
        """the readers' mark of a press is taken after the button is found and before it is tapped"""
        order = []
        button = {'depth': 1, 'class': 'M3Button_QMLTYPE_9', 'name': '', 'opacity': 1.0, 'text': 'Next', 'enabled': True}
        ctx = types.SimpleNamespace(probe=types.SimpleNamespace(tree=lambda: order.append('look') or {'result': {'items': [button]}}),
                                    tap_item=lambda it: order.append('tap'))
        r = self.s28.Run(ctx)
        r.mark = lambda: order.append('mark') or 'the mark'
        with mock.patch.object(self.s28.time, 'sleep', lambda s: None):
            got = r.press('Next')
        self.assertEqual(('the mark', ['look', 'look', 'mark', 'tap']), (got, order))

    def test_the_checks_go_with_a_harness_error(self):
        """the real run(): a red, then a harness error in the next step"""
        def damaged(r):
            r.red('s28.message', 'no message')

        def broken(r):
            raise HarnessError('adb is gone')
        ctx = types.SimpleNamespace(options={}, measure={}, save_evidence=lambda name: name)
        steps = dict(a_ready=lambda r: None, b_damage=damaged, c_job=broken, as_before=lambda r: None)
        with mock.patch.multiple(self.s28.Run, **steps), self.assertRaises(HarnessError) as e:
            self.s28.run(ctx)
        got = {c.id: (c.ok, c.kind, c.message) for c in e.exception.checks}
        self.assertEqual((12, (False, 'assert', 'no message'), (False, 'missing', 'the run stopped before it')),
                         (len(got), got['s28.message'], got['s28.back']))

    def test_the_faults_and_the_checks_of_s28(self):
        """every fault file of S28 names the check the scenario gives it; which reds are never tried again: by hand"""
        files = {}
        for n in os.listdir(os.path.join(EMU, 'faults')):
            if n.startswith('s28-') and n != 's28-chain-by-build.json':
                with open(os.path.join(EMU, 'faults', n), encoding='utf-8') as f:
                    d = json.load(f)
                files[d['id']] = d['check']
        self.assertEqual({'s28-reader-throws': 's28.message', 's28-back-closes': 's28.back', 's28-tap-closes': 's28.outside',
                          's28-told-once': 's28.told_again', 's28-app-connects': 's28.app_quiet',
                          's28-rates-asked': 's28.app_quiet', 's28-job-connects': 's28.job_quiet',
                          's28-job-cancelled': 's28.job_kept', 's28-job-not-back': 's28.job_back',
                          's28-copy-emptied': 's28.copy', 's28-wizard-over-wallet': 's28.list',
                          's28-balance-zero': 's28.balance', 's28-channels-closed': 's28.channels'}, files)
        self.assertEqual((files, {'s28.app_quiet', 's28.job_quiet', 's28.copy'}), (self.s28.FAULTS, set(self.s28.NO_RETRY)))


def chan(point, local, ctn=5):
    return {'channel_point': point, 'local_balance': local, 'local_ctn': ctn, 'remote_ctn': ctn,
            'local_unsettled_sent': 0, 'remote_unsettled_sent': 0, 'state': 'OPEN', 'peer_state': 'GOOD'}


class TestPeerAtPoint(unittest.TestCase):
    def peer(self, replies, point):
        it = iter(replies)
        return peermod.Peer(1, 'u', 'p', point=point, call=lambda m, p, t: {'result': next(it)},
                            sleep=lambda s: None, clock=lambda: 0.0)

    def test_d8_the_stands_channel_among_several(self):
        two = [chan('aa:0', 500_000), chan('bb:1', 0)]
        got = {}
        for name, (replies, point) in {'at its point': ([two], 'aa:0'), 'no point, two channels': ([two], None),
                                       'the point absent': ([two], 'cc:0'), 'no point, one channel': ([two[:1]], None)
                                       }.items():
            try:
                got[name] = self.peer(replies, point).channel()['local_balance']
            except HarnessError:
                got[name] = 'harness error'
        self.assertEqual({'at its point': 500_000, 'no point, two channels': 'harness error',
                          'the point absent': 'harness error', 'no point, one channel': 500_000}, got)


def _gate(f):
    try:
        f()
        return 'passes'
    except HarnessError:
        return 'harness error'


OTHER = '03' + 'ee' * 32        # a node of no stand


class TestF6Gates(unittest.TestCase):
    """runner.Ctx's Ф6 gates on two Ci oracles that answer by method (a gate that skips a call reads the same answers):
    the record is the stand's f6.json shape, each Ci's channel as the stand left it unless a case changes C2's"""
    RECORD = [{'i': 1, 'channel_point': 'c1:0', 'capacity': 300_000, 'ctn_after': 4},
              {'i': 2, 'channel_point': 'c2:1', 'capacity': 300_000, 'ctn_after': 4}]

    def ctx(self, c2_peers=(), **c2_channel):
        runner = _runner()
        c = runner.Ctx.__new__(runner.Ctx)

        def oracle(e, peers, changed):
            ch = dict(chan(e['channel_point'], 150_000, ctn=e['ctn_after']), capacity=e['capacity'], remote_pubkey=W1)
            ch.update(changed)
            answers = {'list_peers': [{'node_id': n} for n in peers], 'list_channels': [ch]}
            return peermod.Peer(1, 'u', 'p', point=e['channel_point'], call=lambda m, p, t: {'result': answers[m]},
                                sleep=lambda s: None, clock=lambda: 0.0)
        c1, c2 = self.RECORD
        c.stand = types.SimpleNamespace(f1={'w1_node': W1}, f6=self.RECORD,
                                        c={1: oracle(c1, (), {}), 2: oracle(c2, c2_peers, c2_channel)})
        return c

    def test_e5b_before_install(self):
        cases = {'as the stand leaves them': dict(c2_peers=(OTHER,)),
                 'C2 is connected to W1 (a live CLI copy)': dict(c2_peers=(OTHER, W1)),
                 'C2 still at the captured state': dict(local_ctn=3, remote_ctn=3),
                 'C2 moved past the stand\'s state': dict(local_ctn=5, remote_ctn=5),
                 'C2\'s channel is force-closing': dict(state='FORCE_CLOSING')}
        got = {k: _gate(lambda kw=kw: self.ctx(**kw).f6_before_install()) for k, kw in cases.items()}
        self.assertEqual({'as the stand leaves them': 'passes', 'C2 is connected to W1 (a live CLI copy)': 'harness error',
                          'C2 still at the captured state': 'harness error',
                          'C2 moved past the stand\'s state': 'harness error',
                          'C2\'s channel is force-closing': 'harness error'}, got)

    def test_v10_after_the_start_without_the_probe(self):
        got = {'no Ci saw W1': _gate(lambda: self.ctx(c2_peers=(OTHER,)).f6_after_measure()),
               'W1 reached C2': _gate(lambda: self.ctx(c2_peers=(OTHER, W1)).f6_after_measure())}
        self.assertEqual({'no Ci saw W1': 'passes', 'W1 reached C2': 'harness error'}, got)


class TestFaultOnly(unittest.TestCase):
    def entry(self, target, only):
        with open(os.path.join(EMU, 'entry.sh'), encoding='utf-8') as f:
            text = f.read()
        head = text[:text.index('[ -n "$REF" ]')]
        r = subprocess.run(['bash', '-c', head + '\necho "[$SCEN|$FAULT]"', 'entry.sh', target, 'HEAD', only],
                           capture_output=True, text=True, timeout=30, cwd=EMU)
        return r.stdout.strip().split('\n')[-1] if r.returncode == 0 else f'exit {r.returncode}'

    def test_e11_the_grammar(self):
        cases = [('prove', 'S12:s12-no-notify'), ('prove', 'S12'), ('prove', 'S12:'), ('prove', 'S12:s9-no-bg-notify'),
                 ('prove', 'S12:s12-no-notify:s12-no-penalty'), ('prove', 'S12:s12-nonexistent'),
                 ('smoke', 'S12:s12-no-notify'), ('prove', 'S12:s12-no-notify,S11')]
        got = {f'{t} {o}': self.entry(t, o) for t, o in cases}
        self.assertEqual({'prove S12:s12-no-notify': '[S12|s12-no-notify]', 'prove S12': '[S12|]',
                          'prove S12:': 'exit 2', 'prove S12:s9-no-bg-notify': 'exit 2',
                          'prove S12:s12-no-notify:s12-no-penalty': 'exit 2', 'prove S12:s12-nonexistent': 'exit 2',
                          'smoke S12:s12-no-notify': 'exit 2', 'prove S12:s12-no-notify,S11': 'exit 2'}, got)

    def test_e11_the_runner_runs_the_chosen_fault_only(self):
        runner = _runner()
        scen = types.SimpleNamespace(FAULTS={'s12-no-penalty': 's12.chain.penalty', 's12-no-notify': 's12.notif.breach'})
        with tempfile.TemporaryDirectory() as work:
            ctx = types.SimpleNamespace(work=work, measure={})
            got = {'no file': sorted(runner.chosen_faults(ctx, scen, 'S12'))}
            with open(os.path.join(work, runner.FAULT_ONLY), 'w') as f:
                f.write('s12-no-notify\n')
            got['the file'] = sorted(runner.chosen_faults(ctx, scen, 'S12'))
            with open(os.path.join(work, runner.FAULT_ONLY), 'w') as f:
                f.write('s9-no-bg-notify\n')
            try:
                got['another scenario\'s'] = runner.chosen_faults(ctx, scen, 'S12')
            except HarnessError:
                got['another scenario\'s'] = 'harness error'
        self.assertEqual({'no file': ['s12-no-notify', 's12-no-penalty'], 'the file': ['s12-no-notify'],
                          'another scenario\'s': 'harness error'}, got)

    def test_e11_a_prove_with_no_proof_is_an_error(self):
        runner = _runner()
        from emutest import verdict
        cases = {'baseline green, nothing proved': ([{'status': 'green'}], []),
                 'baseline red': ([{'status': 'red'}], []),
                 'one proof': ([{'status': 'green'}], [{'status': 'proven'}])}
        got = {}
        for k, (scen, proofs) in cases.items():
            e = runner.no_proof_error('S12', scen, proofs)
            got[k] = verdict.overall(scen, proofs, [e] if e else [])
        self.assertEqual({'baseline green, nothing proved': ('error', 3), 'baseline red': ('error', 3),
                          'one proof': ('green', 0)}, got)


class TestS12Judges(unittest.TestCase):
    def test_penalty(self):
        sp = {'txid': 'pp', 'confirmations': 1}
        cases = {'to W1, confirmed': (sp, [('bcrt1qw1', True)]), 'unspent': (None, []),
                 'to a foreign address': (sp, [('bcrt1qx', False)]), 'part foreign': (sp, [('a', True), ('b', False)]),
                 'in the mempool only': ({'txid': 'pp'}, [('bcrt1qw1', True)]), 'no output': (sp, [])}
        got = {k: safety.judge_penalty(s, m, 'cc:1')[0] for k, (s, m) in cases.items()}
        self.assertEqual({'to W1, confirmed': True, 'unspent': False, 'to a foreign address': False,
                          'part foreign': False, 'in the mempool only': False, 'no output': False}, got)

    def test_breach_notification(self):
        text = ("A channel peer tried to cheat by publishing an old channel state. Open the wallet so it can claim the "
                "channel's funds.")
        n = lambda id_, t, when: {'id': id_, 'text': t, 'when': when}
        cases = {'posted after the clock': [n(3, text, 2000)], 'an earlier run\'s': [n(3, text, 999)],
                 'another id': [n(2, text, 2000)], 'another text': [n(3, 'Payment received: 210 sat', 2000)],
                 'none (the fault)': [], 'two': [n(3, text, 2000), n(3, text, 2001)]}
        got = {k: safety.judge_breach_notification(v, 1000)[0] for k, v in cases.items()}
        self.assertEqual({'posted after the clock': True, 'an earlier run\'s': False, 'another id': False,
                          'another text': False, 'none (the fault)': False, 'two': False}, got)


def recorded(name):
    with open(os.path.join(EMU, 'fixtures', name), encoding='utf-8') as f:
        return f.read()


class TestRecordedShapes(unittest.TestCase):
    """the parsers of S10/S12 on output recorded on the emulator (fixtures/, the dev session of 07.12)"""

    def test_e1_e14_the_job_host_and_the_background_process(self):
        lines = recorded('s12-job-host.logcat.txt').split('\n')
        h = safety.job_host(lines)
        got = {'as recorded': (h['host_pid'], h['watch_pid'], h['started_bg'], safety.background_path_problems(h))}
        in_app = [l.replace('starting the background process', 'keeping the app awake until it checked the channels')
                  for l in lines]
        got['the in-app path'] = safety.background_path_problems(safety.job_host(in_app))
        main = [l.replace('  8986  9005 I channelwatch:', '  8968  9005 I python  :') if 'channels checked' in l else l
                for l in lines]
        got['checked from the main process'] = safety.background_path_problems(safety.job_host(main))
        got['no host line'] = safety.background_path_problems(
            safety.job_host([l for l in lines if 'ChannelWatchJobService}' not in l]))
        self.assertEqual({'as recorded': (8968, 8986, True, []),
                          'the in-app path': ['the job host never logged «starting the background process»',
                                              'the job host logged «keeping the app awake»: the in-app path'],
                          'checked from the main process': ['`channels checked:`/`done:` from pids [8968, 8986], not '
                                                            'only `:channelwatch` 8986'],
                          'no host line': ['no «Start proc … ChannelWatchJobService» after `run -f`']}, got)

    def test_e16_the_job_state(self):
        self.assertEqual(('waiting', 'unknown', 'unknown'),
                         (safety.job_state(recorded('s12-job-state-scheduled.txt')),
                          safety.job_state(recorded('s12-job-state-unknown.txt')), safety.job_state('')))

    def test_p2_the_grants_and_s10_place_persisted(self):
        g = safety.uri_grants(recorded('s10-uri-permissions.dumpsys.txt'))
        u2 = safety.download_uri('platurum-channels-c52ffffac05e (2).txt')
        u3 = safety.download_uri('platurum-channels-c52ffffac05e (3).txt')
        got = {'parsed': g,
               'persisted, as recorded': safety.judge_persisted({}, {u2: g[u2]}, ['platurum-channels-c52ffffac05e (2).txt'])[0],
               'temporary only (the fault)': safety.judge_persisted({}, {u3: g[u3]},
                                                                    ['platurum-channels-c52ffffac05e (3).txt'])[0],
               'one of two files': safety.judge_persisted({}, g, ['platurum-channels-c52ffffac05e (2).txt'])[0],
               'held before': safety.judge_persisted({u2: 3}, {u2: 3}, ['platurum-channels-c52ffffac05e (2).txt'])[0]}
        self.assertEqual({'parsed': {'content://com.android.externalstorage.documents/document/primary%3ADownload%2F'
                                     'platurum-channels-c52ffffac05e%20(2).txt': 3,
                                     'content://com.android.externalstorage.documents/document/primary%3ADownload%2F'
                                     'platurum-channels-c52ffffac05e%20(3).txt': 0},
                          'persisted, as recorded': True, 'temporary only (the fault)': False, 'one of two files': False,
                          'held before': False}, got)


class TestCancelTracebackA1(unittest.TestCase):
    """amendment A1 (coordinator, 07.12), then BR-479 (brief batch-111a item 3): the app log of S11's «Cancel opening»
    passes the detectors with THIS tree's allowlist.txt, which no longer names the cancel — since BR-479 the product
    logs it as two INFO lines without a traceback (fixtures/s11-cancel.applog.txt, written by hand from those messages
    in the log's line format). The excerpt recorded before BR-479 (run 6ad340eec-20261207-023109-smoke: its two ERROR
    lines verbatim from the detector hits, the traceback's lines from that run's logcat, the logcat prefix removed) is
    kept below: it is a hit again; so is a real error of the opening"""

    RECORDED_BEFORE_BR479 = [
        "20261207T014416.456390Z |    ERROR | lnworker.LNWallet.[w1] | Exception in _open_channel_coroutine: "
        "ChannelOpeningCancelled('Opening cancelled. Your funds have not moved.')",
        'Traceback (most recent call last):',
        '  File "app/electrum/util.py", line 1359, in wrapper',
        '  File "app/electrum/lnworker.py", line 3047, in _open_channel_coroutine',
        '  File "app/electrum/gui/qml/qechannelgate.py", line 407, in hold',
        'electrum.gui.qml.qechannelgate.ChannelOpeningCancelled: Opening cancelled. Your funds have not moved.',
        '20261207T014416.459229Z |    ERROR | gui.qml.qechannelopener | Problem opening channel: Opening cancelled. '
        'Your funds have not moved.',
        'NoneType: None',
    ]

    def scan(self, lines):
        from emutest import detectors
        al = detectors.load_allowlist(os.path.join(EMU, 'allowlist.txt'))
        return [k for k, _ in detectors.scan_applog(lines, al)]

    def test_br479_the_cancel_needs_no_allowlist_entry(self):
        since = recorded('s11-cancel.applog.txt').rstrip('\n').split('\n')
        before = self.RECORDED_BEFORE_BR479
        real_error = ([before[0].replace("ChannelOpeningCancelled('Opening cancelled. Your funds have not moved.')",
                                         "RuntimeError('boom')")]
                      + before[1:5] + ['RuntimeError: boom'])
        got = {'the cancel as logged since BR-479': self.scan(since),
               'the cancel as logged before BR-479': self.scan(before),
               'a real error of the opening': self.scan(real_error)}
        self.assertEqual({'the cancel as logged since BR-479': [],
                          'the cancel as logged before BR-479': ['error', 'traceback', 'error'],
                          'a real error of the opening': ['error', 'traceback']}, got)

    # the three entries amendment A1 had (removed by BR-479), verbatim: what the cell above measured with them stays
    # measured here — a traceback BLOCK passes only when its own final line is excused; one ending in another exception,
    # or chained after the excused one, stays a hit
    A1_ENTRIES = [
        r"\| lnworker\.LNWallet\.\[[^]|]*\] \| Exception in _open_channel_coroutine: ChannelOpeningCancelled\('Opening "
        r"cancelled\. Your funds have not moved\.'\)$",
        r"\| gui\.qml\.qechannelopener \| Problem opening channel: Opening cancelled\. Your funds have not moved\.$",
        r"^traceback: electrum\.gui\.qml\.qechannelgate\.ChannelOpeningCancelled: Opening cancelled\. Your funds have not "
        r"moved\.$",
    ]

    def test_a1_a_traceback_is_judged_by_its_block(self):
        from emutest import detectors
        al = detectors.load_allowlist(self.A1_ENTRIES)
        rec = self.RECORDED_BEFORE_BR479
        final = 'electrum.gui.qml.qechannelgate.ChannelOpeningCancelled: Opening cancelled. Your funds have not moved.'
        other = [l.replace(final, "ValueError: invalid literal for int() with base 10: 'x'") for l in rec]
        at = rec.index(final) + 1
        chained = rec[:at] + ['', 'During handling of the above exception, another exception occurred:', '',
                              'Traceback (most recent call last):', '  File "app/electrum/lnworker.py", line 3050, in '
                              '_open_channel_coroutine', 'RuntimeError: the gate did not end'] + rec[at:]
        got = {name: [k for k, _ in detectors.scan_applog(lines, al)]
               for name, lines in (('the recorded cancel', rec), ('the same block ending in ValueError', other),
                                   ('a chained traceback after the cancel', chained))}
        self.assertEqual({'the recorded cancel': [], 'the same block ending in ValueError': ['traceback'],
                          'a chained traceback after the cancel': ['traceback']}, got)


class TestKillRegisters(unittest.TestCase):
    def test_e2_the_killed_pids_are_the_harness_s(self):
        sys.path.insert(0, os.path.join(EMU, 'scenarios'))
        runner = _runner()
        s12 = runner.load_scenario('S12')
        calls, alive = [], {'app.platurum.test.electrum': [701], 'app.platurum.test.electrum:channelwatch': [702]}

        def shell(cmd, **kw):
            name = cmd.split()[-1]
            return ' '.join(str(p) for p in alive.get(name, []))

        def runas(cmd, **kw):
            calls.append((cmd, sorted(dev.stopped_pids)))
            alive.clear()
            return b''
        dev = types.SimpleNamespace(stopped_pids=set(), shell=shell, runas=runas)
        killed = s12.kill_all(types.SimpleNamespace(dev=dev))
        self.assertEqual(([701, 702], [('kill -9 701 702', [701, 702])]), (killed, calls))


class TestS11Judge(unittest.TestCase):
    def test_e3_one_read(self):
        ok = {'cancel_tapped': True, 'cancelled_seen': True, 'spent': [], 'funding_seen': None}
        cases = {'held and cancelled': ok, 'funding in the mempool': dict(ok, funding_seen='mempool'),
                 'an outpoint spent': dict(ok, spent=['tt:0']), 'no Cancel opening': dict(ok, cancel_tapped=False),
                 'no «Opening cancelled»': dict(ok, cancelled_seen=False)}
        got = {k: safety.judge_held_opening(v)[0] for k, v in cases.items()}
        self.assertEqual({'held and cancelled': True, 'funding in the mempool': False, 'an outpoint spent': False,
                          'no Cancel opening': False, 'no «Opening cancelled»': False}, got)


class TestOpenGateJudges(unittest.TestCase):
    """BR-538: the judges of S13–S16, each fed reads that differ from a green one in ONE value; the texts below are the
    inventory's (inventory-2026-12-05, rows 518 and 520–522), typed here, not imported from the harness"""

    def test_s13_blocked(self):
        after = {'connect': [True], 'open': [True], 'b_new': ['ff:0'], 'funding': 'mempool'}
        ok = {'badge_line': 'First choose where to keep it. Until then you cannot connect or open a channel.',
              'connect': [False], 'open': [False], 'connected_line': False, 'b_new': [], 'spent': [], 'after': after,
              'opening_log': (3, 3, 5)}
        cases = {'green': ok, 'funding in the chain': dict(ok, after=dict(after, funding='chain')),
                 'logged on the press': dict(ok, opening_log=(3, 4, 5)), 'a blind log': dict(ok, opening_log=(3, 3, 3)),
                 'another badge line': dict(ok, badge_line='Channel backup'),
                 'Connect enabled': dict(ok, connect=[True]), 'no Connect at all': dict(ok, connect=[]),
                 'Open enabled': dict(ok, open=[True]), 'Connected to': dict(ok, connected_line=True),
                 'B gained a channel': dict(ok, b_new=['aa:0']), 'an outpoint spent': dict(ok, spent=['tt:1']),
                 'no place made': dict(ok, after=None),
                 'Connect still off after': dict(ok, after=dict(after, connect=[False])),
                 'Open still off after': dict(ok, after=dict(after, open=[False])),
                 'no channel after': dict(ok, after=dict(after, b_new=[])),
                 'not sent after': dict(ok, after=dict(after, funding=None))}
        got = {k: safety.judge_blocked(v)[0] for k, v in cases.items()}
        self.assertEqual({'green': True, 'funding in the chain': True, 'logged on the press': False,
                          'a blind log': False, 'another badge line': False,
                          'Connect enabled': False, 'no Connect at all': False, 'Open enabled': False,
                          'Connected to': False, 'B gained a channel': False, 'an outpoint spent': False,
                          'no place made': False, 'Connect still off after': False, 'Open still off after': False,
                          'no channel after': False, 'not sent after': False}, got)

    WINDOW = {'title': True, 'lines': ['The channel with B is ready, but its backup could not be written to “f.txt”.',
                                       'No access to the file.',
                                       'The opening transaction has not been sent yet: your funds have not moved.'],
              'buttons': ['Retry', 'Save manually', 'Cancel opening']}

    def test_s14_failed_cancel(self):
        w = self.WINDOW
        ok = {'window': w, 'ever': None, 'cancel_tapped': True, 'cancelled_seen': True, 'spent': [],
              'funding_seen': None, 'b_state': 'OPENING'}
        cases = {'green': ok, 'B forgot the channel': dict(ok, b_state=None),
                 'no title': dict(ok, window=dict(w, title=False)),
                 'no not-sent line': dict(ok, window=dict(w, lines=w['lines'][:2])),
                 'buttons reordered': dict(ok, window=dict(w, buttons=['Cancel opening', 'Retry', 'Save manually'])),
                 'seen in the mempool meanwhile': dict(ok, ever='mempool'),
                 'in the chain after': dict(ok, funding_seen='chain'), 'an outpoint spent': dict(ok, spent=['tt:0']),
                 'no cancel': dict(ok, cancel_tapped=False), 'no «Opening cancelled»': dict(ok, cancelled_seen=False),
                 'B OPEN': dict(ok, b_state='OPEN')}
        got = {k: safety.judge_failed_cancel(v)[0] for k, v in cases.items()}
        self.assertEqual({'green': True, 'B forgot the channel': True, 'no title': False, 'no not-sent line': False,
                          'buttons reordered': False, 'seen in the mempool meanwhile': False,
                          'in the chain after': False, 'an outpoint spent': False, 'no cancel': False,
                          'no «Opening cancelled»': False, 'B OPEN': False}, got)

    def test_s15_save_manually(self):
        no = {'asked': True, 'window': self.WINDOW, 'spent': [], 'funding_seen': None}
        yes = {'asked': True, 'funding_seen': 'mempool'}
        cases = {'green': (no, yes), 'mined at once': (no, dict(yes, funding_seen='chain')),
                 'not asked': (dict(no, asked=False), yes),
                 'buttons not back': (dict(no, window=dict(self.WINDOW, buttons=[])), yes),
                 'sent on No': (dict(no, funding_seen='mempool'), yes),
                 'spent on No': (dict(no, spent=['tt:0']), yes), 'Yes not reached': (no, None),
                 'not asked again': (no, dict(yes, asked=False)), 'Yes sends nothing': (no, dict(yes, funding_seen=None))}
        got = {k: safety.judge_save_manually(*v)[0] for k, v in cases.items()}
        self.assertEqual({'green': True, 'mined at once': True, 'not asked': False, 'buttons not back': False,
                          'sent on No': False, 'spent on No': False, 'Yes not reached': False,
                          'not asked again': False, 'Yes sends nothing': False}, got)

    def test_s15_the_labels_s15_taps(self):
        """the labels of the question's buttons (the inventory says «Yes» / «No»; the catalog's msgids, the report's line)"""
        self.assertEqual(('Did you send the backup?', 'Yes, open the channel', 'No'),
                         (safety.ASK_TITLE, safety.ASK_YES, safety.ASK_NO))

    def test_s15_the_recorded_chooser(self):
        with open(os.path.join(EMU, 'fixtures', 's15-chooser.dumpsys.txt'), encoding='utf-8') as f:
            rec = f.read()
        top_only = '\n'.join(l for l in rec.split('\n') if l.startswith('topResumedActivity='))
        home = rec.replace('com.android.intentresolver/.ChooserActivity', 'app.platurum.test.electrum/org.kivy.android.'
                                                                           'PythonActivity')
        got = {k: safety.resumed_activity(v) for k, v in
               {'recorded': rec, 'top line only': top_only, 'the app': home, 'nothing': ''}.items()}
        self.assertEqual({'recorded': 'com.android.intentresolver/.ChooserActivity',
                          'top line only': 'com.android.intentresolver/.ChooserActivity',
                          'the app': 'app.platurum.test.electrum/org.kivy.android.PythonActivity', 'nothing': None}, got)

    def test_s16_held_row(self):
        ok = {'title': 'The channel with 02a1b2c3d4e5f6a7 is waiting for its backup',
              'buttons': ['Retry', 'Save manually', 'Cancel opening'], 'cancel_tapped': True, 'row_gone': True,
              'spent': [], 'funding_seen': None}
        cases = {'green': ok, 'cancel only': dict(ok, buttons=['Cancel opening']),
                 'no row': dict(ok, title=None), 'another row': dict(ok, title='Channel backup is not saved'),
                 'no Cancel': dict(ok, buttons=['Retry', 'Save manually']),
                 'no dot (a diagnostic since BR-553)': dict(ok, dot=False),
                 'never tapped': dict(ok, cancel_tapped=False), 'row stays': dict(ok, row_gone=False),
                 'sent': dict(ok, funding_seen='mempool'), 'spent': dict(ok, spent=['tt:0'])}
        got = {k: safety.judge_held_row(v)[0] for k, v in cases.items()}
        self.assertEqual({'green': True, 'cancel only': True, 'no row': False, 'another row': False,
                          'no Cancel': False, 'no dot (a diagnostic since BR-553)': True, 'never tapped': False,
                          'row stays': False, 'sent': False, 'spent': False}, got)


class TestStateAndIncomingJudges(unittest.TestCase):
    """BR-553: the judges of S17–S20; the texts are the inventory's, written here again"""
    UPDATED = 'Another node opened a channel to your wallet “w1”. The channel backup is updated.'
    UNSAVED = 'Another node opened a channel to your wallet “w1”. Its backup is not saved yet: open the wallet.'

    def note(self, text, when=2000, nid=1):
        return {'pkg': 'app.platurum.test.electrum', 'id': nid, 'when': when, 'title': 'Platurum', 'text': text}

    def test_s17_the_state_in_the_file(self):
        rows = {'B\'s ctn, clean': (4, 6, (6, 'clean')), 'the state of before': (4, 6, (4, 'clean')),
                'one behind': (4, 6, (5, 'clean')), 'ahead of B': (4, 6, (7, 'clean')), 'stale': (4, 6, (6, 'stale')),
                'no record': (4, 6, None), 'B never moved': (6, 6, (6, 'clean'))}
        self.assertEqual({'B\'s ctn, clean': True, 'the state of before': False, 'one behind': False, 'ahead of B': False,
                          'stale': False, 'no record': False, 'B never moved': False},
                         {k: safety.judge_state(*v)[0] for k, v in rows.items()})

    def test_s17_the_record_is_the_stand_channels(self):
        a = {'states': [{'id': 'bb', 'ctn': 9, 'kind': 'clean'}, {'id': 'aa', 'ctn': 6, 'kind': 'clean'}]}
        self.assertEqual([(6, 'clean'), None, None],
                         [places.state_record(a, 'aa'), places.state_record(a, 'cc'), places.state_record({}, 'aa')])

    def test_s18_after_the_reboot(self):
        ok = {'uri': 'u', 'grants': {'u': 3, 'w': 3}, 'rewritten': True, 'state': (True, ''), 'title': 'Channel backup written'}
        rows = {'green': ok, 'no row': dict(ok, title=None), 'no grant': dict(ok, grants={'w': 3}),
                'a temporary grant': dict(ok, grants={'u': 0}), 'read only': dict(ok, grants={'u': 1}),
                'not rewritten': dict(ok, rewritten=False), 'an old state': dict(ok, state=(False, 'm')),
                'the card': dict(ok, title='No access to the backup place')}
        self.assertEqual({k: k in ('green', 'no row') for k in rows},
                         {k: safety.judge_after_reboot(v)[0] for k, v in rows.items()})

    def test_s19_incoming(self):
        ok = {'error': None, 'notes': [self.note('Payment received', nid=100), self.note(self.UPDATED)], 'since': 1000,
              'in_file': True, 'b_new': [('t:0', 'OPEN')]}
        rows = {'green': ok, 'refused': dict(ok, error='TimeoutError'), 'no notification': dict(ok, notes=[]),
                'says unsaved': dict(ok, notes=[self.note(self.UNSAVED)]), 'an old one': dict(ok, since=3000),
                'another id': dict(ok, notes=[self.note(self.UPDATED, nid=2)]), 'not in the file': dict(ok, in_file=False),
                'not OPEN': dict(ok, b_new=[('t:0', 'FUNDED')]), 'none at B': dict(ok, b_new=[]),
                'two at B': dict(ok, b_new=[('t:0', 'OPEN'), ('u:0', 'OPEN')])}
        self.assertEqual({k: k == 'green' for k in rows}, {k: safety.judge_incoming(v)[0] for k, v in rows.items()})

    def test_s20_unprotected(self):
        ok = {'error': None, 'notes': [self.note(self.UNSAVED)], 'since': 1000, 'in_file': False,
              'title': 'The channel from 02a1b2c3d4e5f6a7 is not protected yet', 'buttons': ['View', 'Save manually']}
        rows = {'green': ok, 'refused': dict(ok, error='x'), 'says updated': dict(ok, notes=[self.note(self.UPDATED)]),
                'no notification': dict(ok, notes=[]), 'the file holds it': dict(ok, in_file=True),
                'another row': dict(ok, title='No access to the backup place'), 'no row': dict(ok, title=None),
                'no button': dict(ok, buttons=['View'])}
        self.assertEqual({k: k == 'green' for k in rows}, {k: safety.judge_unprotected(v)[0] for k, v in rows.items()})


class _AwayRun:
    """fix round 1: S19's and S20's REAL run() over scripted surroundings — every step that touches the device, the stand or
    B records itself in `events`; `dumpsys activity activities` answers the next of `dumps` (the last repeats), in the
    forms safety.resumed_activity reads (fixtures/s15-chooser.dumpsys.txt); a clock moved only by the scenario's sleeps.
    The judges are the real ones; the notification is the inventory's text, posted after the clock"""
    APP = 'topResumedActivity=ActivityRecord{1a2b3c u0 app.platurum.test.electrum/org.kivy.android.PythonActivity t17}'
    HOME = 'topResumedActivity=ActivityRecord{4d5e6f u0 com.google.android.apps.nexuslauncher/.NexusLauncherActivity t16}'
    NONE = 'mFocusedApp=null'
    UPDATED = 'Another node opened a channel to your wallet “w1”. The channel backup is updated.'
    UNSAVED = 'Another node opened a channel to your wallet “w1”. Its backup is not saved yet: open the wallet.'

    def __init__(self, sid, dumps, download=None):
        self.scen, self.events, self.dumps, self.t = _runner().load_scenario(sid), [], list(dumps), 1000.0
        self.download = dict(download or {})            # {name of a Download file: the channel ids the decoder reads}
        text = self.UPDATED if sid == 'S19' else self.UNSAVED
        rec = self.rec

        def dumpsys(cmd, check=True):
            assert cmd == 'dumpsys activity activities', cmd
            self.events.append('read')
            return self.dumps.pop(0) if len(self.dumps) > 1 else self.dumps[0]

        self.ctx = types.SimpleNamespace(
            ensure_home=rec('home'), ln_gate=rec('gate'), boot=rec('boot'), tree=lambda: [], save_evidence=lambda n, **k: n,
            wait_for=lambda pred, _t: pred([]), dev=types.SimpleNamespace(shell=dumpsys),
            stand=types.SimpleNamespace(b=types.SimpleNamespace(call=lambda m: [{'channel_point': 'p:0', 'state': 'OPEN'}])))
        self.places = types.SimpleNamespace(
            B_COINS_SAT=places.B_COINS_SAT, ensure_place=rec('place'), place_files=lambda ctx: ['place.txt'],
            move_out=lambda ctx, where: rec('move out')(ctx) or ['place.txt'], move_back=lambda ctx, where: ['place.txt'],
            connect_and_leave=lambda ctx: rec('Connect, HOME')(ctx) or 1000,
            incoming=lambda ctx, since: rec('B opens')(ctx) or {'error': None, 'since': since, 'known': [], 'channel_id': 'cid',
                                                               'notes': [{'id': 1, 'when': 2000, 'text': text}]},
            read_backup=lambda ctx, name, where=None: {'ids': ['cid'] if sid == 'S19' else self.download[name]},
            downloads=lambda ctx: {n: 'sha' for n in self.download}, reopen=rec('reopen'), nav=rec('nav'),
            state_row=lambda its: {'title': 'The channel from 02a1b2c3d4e5f6a7 is not protected yet', 'lines': [],
                                   'buttons': ['View', 'Save manually']})
        self.safety = types.SimpleNamespace(
            resumed_activity=safety.resumed_activity, judge_incoming=safety.judge_incoming,
            judge_unprotected=safety.judge_unprotected, INCOMING_ID=safety.INCOMING_ID,
            UNPROTECTED_TITLE=safety.UNPROTECTED_TITLE, fund_b=rec('fund B'), mine=rec('mine'))

    def rec(self, what):
        return lambda *a, **k: self.events.append(what)

    def sleep(self, s):
        self.events.append(f'sleep {s}')
        self.t += s

    def run(self):
        from unittest import mock
        clock = types.SimpleNamespace(time=lambda: self.t, sleep=self.sleep)
        stand_ins = dict(places=self.places, safety=self.safety, time=clock)
        if hasattr(self.scen, 'away'):                   # S19 reads the shade after the return; S20 does not import away
            stand_ins['away'] = types.SimpleNamespace(shade=lambda ctx: [])
        with mock.patch.multiple(self.scen, **stand_ins):
            try:
                return {c.id: (c.ok, c.message) for c in self.scen.run(self.ctx)}
            except HarnessError as e:
                return str(e)

    def between(self):
        """the events from Connect and HOME up to B's opening"""
        e = self.events
        return e[e.index('Connect, HOME'):e.index('B opens') + 1] if 'B opens' in e else e[e.index('Connect, HOME'):]


class TestIncomingAfterTheAppIsLeft(unittest.TestCase):
    """fix round 1, review B finding 5: in S19 and S20 B opens its channel only once Android resumed another package's
    activity after HOME, and 1 s more (the app tells «away» by Qt's application state, which follows the pause); an app
    still in front after AWAY_S is a harness error. Asserted by the recorded order of reads, sleeps and B's opening"""

    def test_b_opens_after_the_app_is_left(self):
        a = _AwayRun
        home = 'com.google.android.apps.nexuslauncher/.NexusLauncherActivity'
        for sid in ('S19', 'S20'):
            rows = {'left at the third read': [a.APP, a.APP, a.HOME], 'nothing resumed, then the launcher': [a.NONE, a.HOME],
                    'never left': [a.APP]}
            got = {}
            for name, dumps in rows.items():
                r = _AwayRun(sid, dumps)
                out = r.run()
                got[name] = (r.between(), out if isinstance(out, str) else out[f'{sid.lower()}.left'])
            self.assertEqual({
                'left at the third read': (['Connect, HOME', 'read', 'sleep 0.5', 'read', 'sleep 0.5', 'read', 'sleep 1',
                                            'B opens'],
                                           (True, f'after HOME Android resumed {home} (3 read(s), 1.0 s); B opened its '
                                                  'channel 1 s later')),
                'nothing resumed, then the launcher': (['Connect, HOME', 'read', 'sleep 0.5', 'read', 'sleep 1', 'B opens'],
                                                       (True, f'after HOME Android resumed {home} (2 read(s), 0.5 s); B '
                                                              'opened its channel 1 s later')),
                'never left': (['Connect, HOME'] + ['read', 'sleep 0.5'] * 21 + ['read'],
                               f'{sid}: the app is not left 10 s after HOME (resumed: '
                               'app.platurum.test.electrum/org.kivy.android.PythonActivity)')}, got, sid)


class TestS20ReadsDownload(unittest.TestCase):
    """fix round 1, review B finding 3: S20's «the channel in no file» reads every file of Download, the place's folder
    (the moved file lies in the shell's /data/local/tmp, out of the app's reach), each by the decoder; a file there holding
    the new channel turns s20.honest red with its own words — the judge's `in_file` speaks of the moved file"""

    def test_the_channel_in_no_file_of_download(self):
        a = _AwayRun
        rows = {'Download empty': {}, 'a file without the channel': {'x.txt': ['other']},
                'a file holding the channel': {'x.txt': ['other'], 'y.txt': ['cid', 'other']}}
        got = {}
        for name, download in rows.items():
            out = _AwayRun('S20', [a.HOME], download).run()
            got[name] = (out['s20.honest'], out['s20.download'])
        self.assertEqual({
            'Download empty': ((True, ''), (True, "Download after B's channel: []")),
            'a file without the channel': ((True, ''), (True, "Download after B's channel: ['x.txt']")),
            'a file holding the channel': ((False, "the new channel is in ['y.txt'] of Download (nothing was unsaved)"),
                                           (False, "Download after B's channel: ['x.txt', 'y.txt']"))}, got)


class TestWindowDump(unittest.TestCase):
    """BR-553: a `uiautomator dump` that died (no file, or half of one) is taken again, three times at most"""
    XML = ('<?xml version="1.0"?><displays><node text="Download" resource-id="android:id/title" content-desc="" '
           'package="com.google.android.documentsui" bounds="[0,10][100,30]" /></displays>\n')

    def dump(self, files):
        left = list(files)
        ctx = types.SimpleNamespace(measure={}, dev=types.SimpleNamespace(
            shell=lambda cmd, **kw: left.pop(0) if cmd.startswith('cat') else ''))
        sleep, places.time.sleep = places.time.sleep, lambda s: None
        try:
            return [(n['text'], n['center']) for n in places.uia_nodes(ctx)], ctx.measure.get('uia_dump_repeated', 0)
        finally:
            places.time.sleep = sleep

    def test_a_dump_that_died(self):
        hit = [('Download', (50.0, 20.0))]
        self.assertEqual([(hit, 0), (hit, 1), (hit, 2), ([], 3)],
                         [self.dump(f) for f in ([self.XML], ['', self.XML], [self.XML[:-30], '', self.XML], [''] * 3)])


class TestBMoneyElsewhere(unittest.TestCase):
    """BR-553 D11, D9: B never pays with money in another channel with W1; the dead connection of a rebooted device"""

    def peer(self, others, log):
        def call(method, params, timeout):
            log.append(method)
            chans = [{'channel_point': 'aa:0', 'remote_pubkey': 'W1', 'local_balance': 500}] + others
            return {'result': {'list_channels': chans, 'lnpay': {'success': True}}[method]}
        return peermod.Peer(1, 'u', 'p', call=call, sleep=lambda s: None, point='aa:0')

    def test_lnpay(self):
        rows = {'the stand\'s alone': [], 'the app\'s openings': [('bb:0', 'W1', 0)], 'a channel of B': [('bb:0', 'W1', 7)],
                'another node\'s': [('bb:0', 'X', 7)]}
        got = {}
        for k, others in rows.items():
            log = []
            p = self.peer([{'channel_point': a, 'remote_pubkey': b, 'local_balance': c} for a, b, c in others], log)
            try:
                got[k] = (p.lnpay('ln')['success'], 'lnpay' in log)
            except HarnessError:
                got[k] = ('refused', 'lnpay' in log)
        self.assertEqual({'the stand\'s alone': (True, True), 'the app\'s openings': (True, True),
                          'a channel of B': ('refused', False), 'another node\'s': (True, True)}, got)

    def test_wait_gone(self):
        got = {}
        for name, rounds in (('gone after two reads', 2), ('never', 99)):
            clock, left = [0.0], [rounds]

            def call(method, params, timeout, left=left):
                left[0] -= 1
                return {'result': [{'node_id': 'W1'}] if left[0] >= 0 else []}
            p = peermod.Peer(1, 'u', 'p', call=call, sleep=lambda s, c=clock: c.__setitem__(0, c[0] + s), clock=lambda c=clock: c[0])
            try:
                got[name] = p.wait_gone('W1')
            except HarnessError:
                got[name] = 'harness error'
        self.assertEqual({'gone after two reads': 4.0, 'never': 'harness error'}, got)

    def test_open_channel_hands_the_refusal_over(self):
        p = peermod.Peer(1, 'u', 'p', call=lambda m, a, t: {'error': {'message': 'TimeoutError()'}} if a['amount'] == '1'
                         else {'result': 'tt:0'})
        self.assertEqual([{'point': None, 'error': 'B open_channel: TimeoutError()'}, {'point': 'tt:0', 'error': None}],
                         [p.open_channel('W1', '1'), p.open_channel('W1', '0.02')])


class TestChooser(unittest.TestCase):
    def test_d1_the_first_unbreached_ci(self):
        f6 = [{'i': 2, 'channel_point': 'b:0'}, {'i': 1, 'channel_point': 'a:0'}, {'i': 3, 'channel_point': 'c:0'}]
        got = {'all unspent': safety.choose_ci(f6, lambda p: True)['i'],
               'C1 breached': safety.choose_ci(f6, lambda p: p != 'a:0')['i'],
               'all breached': safety.choose_ci(f6, lambda p: False)}
        self.assertEqual({'all unspent': 1, 'C1 breached': 2, 'all breached': None}, got)


class TestFloor(unittest.TestCase):
    def test_d6_every_payment_and_funding(self):
        from emutest.stand import Stand
        st = Stand.__new__(Stand)
        st.f1 = {'funded_sat': 2_500_000, 'topup_sat': 8_000_000, 'channel_point': 'f1:0', 'channel_sat': 2_000_000}
        st.f6 = [{'channel_point': 'c1:0', 'capacity': 300_000}, {'channel_point': 'c2:1', 'capacity': 300_000}]
        prev = {'pin': {'vout': [{'value': '0.10'}]}}
        txs = {'f1': {'vin': [{'txid': 'pin', 'vout': 0}], 'vout': [{'value': '0.02'}, {'value': '0.07997'}]},
               'c1': {'vin': [{'txid': 'pin', 'vout': 0}], 'vout': [{'value': '0.003'}, {'value': '0.0969'}]},
               'c2': {'vin': [{'txid': 'pin', 'vout': 0}], 'vout': [{'value': '0.0969'}, {'value': '0.00309'}]}}
        fake = lambda method, txid, verbose: {**prev, **txs}[txid]
        # fees by hand: f1 10 000 000 − 9 997 000 = 3 000; c1 10 000 000 − 9 990 000 = 10 000; c2 10 000 000 − 9 999 000
        # = 1 000; floor 10 500 000 − (2 000 000 + 3 000) − (300 000 + 10 000) − (300 000 + 1 000) = 7 886 000
        self.assertEqual(7_886_000, st.w1_floor_sat(rpc=fake))


class TestDenylistLabelsLinter(unittest.TestCase):
    """linter: reads this tree's interface sources as text (through seedpick's extraction)"""

    # the words of the labels S10–S12 read or tap: «A file you choose», «Add another file», «This file is in the phone’s
    # memory…», «Backup only on this phone», «Channel backup written», «Connect», «Connected to …», «Open Channel...»,
    # «Open Lightning channel?», «Success!», «Cancel opening», «Opening cancelled. Your funds have not moved.»
    LABEL_WORDS = {'file', 'you', 'choose', 'add', 'another', 'this', 'phone', 'memory', 'only', 'written', 'connect',
                   'open', 'channel', 'success', 'cancel', 'your', 'funds', 'have', 'not', 'moved', 'yes', 'ok',
                   # S17–S20 (BR-553): «No access to the backup place», «The channel from … is not protected yet»,
                   # «Save manually»
                   'no', 'access', 'to', 'the', 'backup', 'place', 'from', 'is', 'protected', 'yet', 'save', 'manually'}

    def test_d4_the_labels_are_in_the_denylist(self):
        import seedpick
        wl = seedpick.load_wordlist(os.path.join(ROOT, 'electrum', 'wordlist', 'english.txt'))
        deny = seedpick.denylist(ROOT, wl)
        self.assertEqual(set(), (self.LABEL_WORDS & wl) - deny)


_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141


def _key_by_hand(words: str) -> bytes:
    """BR-258's key written again without the product (as test_channel_backup_format.k_by_hand): the Electrum seed's
    BIP32 root, m/0'/9735' (all hardened: no curve point), HMAC-SHA256 with the tag"""
    import hashlib
    import hmac
    seed = hashlib.pbkdf2_hmac('sha512', words.encode(), b'electrum', 2048)
    i = hmac.new(b'Bitcoin seed', seed, hashlib.sha512).digest()
    k, c = int.from_bytes(i[:32], 'big'), i[32:]
    for index in (0, 9735):
        i = hmac.new(c, b'\x00' + k.to_bytes(32, 'big') + (index | 0x80000000).to_bytes(4, 'big'), hashlib.sha512).digest()
        k, c = (int.from_bytes(i[:32], 'big') + k) % _N, i[32:]
    return hmac.new(k.to_bytes(32, 'big'), b'channel_backup_key_v1', hashlib.sha256).digest()


class TestDecoder(unittest.TestCase):
    """the pinned decoder's code (stand/backupdecode.py) run on THIS tree's electrum as a stand-in for the tag's: the
    seed's key opens a keyed package, the xpub opens only the legacy format, a key from the xpub opens nothing"""

    def test_d3_what_opens_a_place_file(self):
        import base64
        import hashlib
        from electrum import constants, crypto
        from electrum.transaction import BCDataStream
        from tests import channel_backup_vectors as V
        saved = constants.net
        self.addCleanup(setattr, constants, 'net', saved)
        import backupdecode
        dec = backupdecode.Decoder(ROOT, '9dk')

        def keyed(key: bytes, record: bytes) -> bytes:
            vds = BCDataStream()
            vds.write_uint16(1)
            vds.write_compact_size(1)
            vds.write_compact_size(len(record))
            vds.write(record)
            nonce = b'\x05' * 12
            body = b'\x81' + nonce + crypto.chacha20_poly1305_encrypt(
                key=key, nonce=nonce, associated_data=b'channel_backup:\x81', data=bytes(vds.input))
            return ('channel_backup:' + base64.b64encode(body).decode()).encode()

        legacy = ('channel_backup:' + crypto.pw_encode_with_version_and_mac(bytes.fromhex(V.RECORD), dec.xpub)).encode()
        cases = {'keyed by the seed': keyed(_key_by_hand('9dk'), bytes.fromhex(V.RECORD)),
                 'legacy, by the xpub': legacy,
                 'keyed by a key from the xpub': keyed(hashlib.sha256(dec.xpub.encode()).digest(), bytes.fromhex(V.RECORD)),
                 'not keyed (three zero bytes)': b'channel_backup:AAAA', 'not base64': b'channel_backup:@@',
                 'empty': b''}
        got = {k: (lambda a: (a['kind'], a['ids'], a['xpub_opens']))(dec.decode(v)) for k, v in cases.items()}
        self.assertEqual({'keyed by the seed': ('keyed', [V.CHANNEL_ID], False),
                          'legacy, by the xpub': ('legacy', [], True),
                          'keyed by a key from the xpub': ('unreadable', [], False),
                          'not keyed (three zero bytes)': ('legacy', [], False),
                          'not base64': ('unreadable', [], False), 'empty': ('unreadable', [], False)}, got)
        self.assertEqual(('tpub', os.path.join(ROOT, 'electrum')), (dec.tpub[:4], os.path.dirname(dec.origin)))

    def test_br553_the_state_records(self):
        """a package with two state records built here byte by byte (version 1: the layout of BR-267's plan v2 D1), through
        the product's own package writer of this tree; the answer names the channel, ctn and kind, and no secret"""
        from electrum import constants, lnutil
        from tests import channel_backup_vectors as V
        saved = constants.net
        self.addCleanup(setattr, constants, 'net', saved)
        import backupdecode
        dec = backupdecode.Decoder(ROOT, '9dk')
        secret = b'\x5a' * 32

        def record(cid: str, kind: int, ctn: int) -> bytes:
            head = (b'\x01' + bytes.fromhex(cid) + bytes([kind]) + ctn.to_bytes(8, 'big') + (1700000000).to_bytes(8, 'big')
                    + b'\x02' * 33 + b'\x03' * 33 + (7).to_bytes(8, 'big') + b'\x01' + b'\x00' + secret + (8).to_bytes(8, 'big'))
            return head + (b'\x04' + b'\xaa' * 4 + b'\xbb' * 64 if kind == 1 else b'')
        other = 'ab' * 32
        states = [record(other, 2, 258), record(V.CHANNEL_ID, 1, 6)]
        text = lnutil.encrypt_channel_backup_package([bytes.fromhex(V.RECORD)], _key_by_hand('9dk'), states=states)
        got = dec.decode(text.encode())
        # the clean record's txid: sha256d of its four commitment bytes 0xaa, reversed (worked out once by hand, track
        # emu-restore; TestDecoderTxid holds a real commitment against the product's Transaction)
        clean_txid = 'c0d0b28db2d95aef257f249fd5f6be690c282f0706913874f5cfa31b5143fe8b'
        self.assertEqual(('keyed', [{'id': V.CHANNEL_ID, 'ctn': 6, 'kind': 'clean', 'txid': clean_txid},
                                    {'id': other, 'ctn': 258, 'kind': 'stale', 'txid': None}]),
                         (got['kind'], sorted(got['states'], key=lambda s: s['ctn'])))
        self.assertNotIn(secret.hex(), json.dumps(got))


class TestS28Controls(unittest.TestCase):
    """S28's run() steps with the device answered by hand: a control that is judged well but never asked guards nothing"""
    READ = {'log_lines': 9, 'net_lines': ['starting network'], 'name_lines': ['getting fx quotes for USD'], 'socket_reads': 99,
            'window_s': 9.0, 'remotes': {'10.0.2.2:51001': 3}, 'default_server': 1}
    QUIET = {**READ, 'net_lines': [], 'name_lines': [], 'remotes': {}, 'default_server': 0}

    @classmethod
    def setUpClass(cls):
        from emutest import runner
        cls.s28 = runner.load_scenario('S28')

    def run_of(self):
        ctx = mock.MagicMock()
        ctx.save_evidence = lambda name: name
        ctx.options, ctx.measure = {}, {}
        return self.s28.Run(ctx)

    def device(self, **kw):
        """the module's readers of the device, answered by hand"""
        calm = dict(read_home=lambda ctx, want: want, wait_channels=lambda ctx, good: ['a row'], job_state=lambda ctx: 'waiting',
                    kill=lambda ctx: None, places=mock.MagicMock(), away=mock.MagicMock(CLOSE_APP='Close Platurum?'))
        return mock.patch.multiple(self.s28, **{**calm, **kw})

    def test_the_control_after_the_answer_asks_for_a_name(self):
        got = {}
        for label, read in {'all seen': self.READ, 'no request by name': {**self.READ, 'name_lines': []}}.items():
            r = self.run_of()
            r.want, r.rows, r.cut, r.answered = {'onchain': '1'}, ['a row'], b'{', 'the mark'
            r.quiet = {'before': self.QUIET}
            with self.device(), mock.patch.multiple(r, files=lambda *a: None, app_read=lambda mark: read), \
                    mock.patch.object(self.s28.time, 'sleep', lambda s: None):
                r.g_wallet()
            c = {x.id: x for x in r.checks()}['s28.app_quiet']
            got[label] = (c.ok, c.kind)
        self.assertEqual({'all seen': (True, 'assert'), 'no request by name': (False, 'missing')}, got)

    def test_back_is_tried_over_home_before_the_damage(self):
        r = self.run_of()
        peer = mock.MagicMock()
        peer.settled.return_value = {'capacity': 300000, 'local_balance': 0}
        r.ctx.stand.w1_confirmed_btc.return_value = None
        r.ctx.stand.b, r.ctx.stand.c = peer, {}
        rows = [f'n{i} | Open | 1' for i in range(6)]
        with self.device(back_arrives=lambda ctx: 'no answer', wait_channels=lambda ctx, good: rows, store_channels=lambda ctx: 6,
                         Sockets=mock.MagicMock(), DefaultServer=mock.MagicMock(), br31=mock.MagicMock()), \
                mock.patch.multiple(r, whole_settings=lambda: None, py_targets=lambda: []), \
                mock.patch.object(self.s28.time, 'sleep', lambda s: None):
            r.a_ready()
        self.assertEqual('no answer', r.no_back)

    def stopped(self, *states):
        r = self.run_of()
        r.cut = b'{'
        left, clock = list(states), [0.0]
        r.ctx.app_pid = 7
        r.ctx.dev.pid.return_value = 7
        with self.device(job_state=lambda ctx: left.pop(0) if len(left) > 1 else left[0], start=lambda ctx: ('message', 'x')), \
                mock.patch.multiple(r, whole_settings=lambda: None, press=lambda *a: None), \
                mock.patch.multiple(self.s28.time, time=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s)):
            try:
                r.i_stopped()
            except HarnessError as e:
                return 'error: ' + str(e)[:42]
        c = {x.id: x for x in r.checks()}['s28.job_back']
        return c.ok, c.kind

    def test_the_job_must_have_gone_before_it_comes_back(self):
        self.assertEqual({'back': (True, 'assert'), 'never back': (False, 'assert'),
                          'never gone': "error: S28: job 7615 is 'waiting' after `am force"},
                         {'back': self.stopped('unknown', 'unknown', 'waiting'), 'never back': self.stopped('unknown'),
                          'never gone': self.stopped('waiting')})


class TestMemoWordsLinter(unittest.TestCase):
    """linter: reads the scenarios' source and the BIP39 word list as text"""

    def test_f1_no_bip39_word_in_a_b_request_memo(self):
        with open(os.path.join(ROOT, 'electrum', 'wordlist', 'english.txt'), encoding='utf-8') as f:
            bip39 = {w.strip() for w in f if w.strip()}
        got = {}
        sdir = os.path.join(EMU, 'scenarios')
        for n in sorted(os.listdir(sdir)):
            if not n.endswith('.py'):
                continue
            with open(os.path.join(sdir, n), encoding='utf-8') as f:
                text = f.read()
            for memo in re.findall(r"""MEMO\s*=\s*['"]([^'"]*)['"]|memo=['"]([^'"]*)['"]""", text):
                m = memo[0] or memo[1]
                got[f'{n}: {m}'] = sorted(w for w in re.findall(r'[a-z]+', m.lower()) if w in bip39)
        self.assertEqual({'s26.py: s26 xqz': [], 's35.py: s35 xqz': [], 's38.py: s38 xqz': [], 's7.py: s7 xqz': []},
                         got)   # BR-644: S26's memo of B's requests; BR-738: S35's; BR-820: S38's


class TestPinnedDecoderLinter(unittest.TestCase):
    """linter: reads entry.sh and stand.sh as text"""
    V103 = '489e9e5ff433e9d5a2436968e5135d782b41534c'       # `git rev-parse v1.0.3^{commit}`, typed here 06.12.2026

    def test_d3_the_tag_and_no_ref(self):
        with open(os.path.join(EMU, 'entry.sh'), encoding='utf-8') as f:
            entry = f.read()
        with open(os.path.join(EMU, 'stand.sh'), encoding='utf-8') as f:
            stand = re.sub(r'\\\n', ' ', f.read())
        good = re.search(r'^GOOD=([0-9a-f]{40})$', entry, re.M)
        export = re.search(r'^git -C "\$REPO" archive "\$GOOD" electrum \| tar -x -C "\$W/good"$', entry, re.M)
        dec = [l for l in stand.split('\n') if 'docker run' in l and 'pemu-$RUN-dec' in l]
        self.assertEqual((self.V103, True, 1, False, True),
                         (good.group(1) if good else None, bool(export), len(dec), '/ref' in (dec[0] if dec else ''),
                          '"$W/good":/good:ro' in (dec[0] if dec else '')))


if __name__ == '__main__':
    unittest.main()
