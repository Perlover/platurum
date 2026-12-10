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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)
sys.path.insert(0, os.path.join(EMU, 'stand'))

import handover  # noqa: E402
from emutest import peer as peermod  # noqa: E402
from emutest import safety  # noqa: E402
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
        kept by v2) — every scenario that pays or is paid over B's channel; the scenarios expected: entry.sh's list"""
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
                           'S16'],
                          ['S7', 'S8', 'S9', 'S10', 'S11']), (sids, settled))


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
        ok = {'dot': True, 'title': 'The channel with 02a1b2c3d4e5f6a7 is waiting for its backup',
              'buttons': ['Retry', 'Save manually', 'Cancel opening'], 'cancel_tapped': True, 'row_gone': True,
              'spent': [], 'funding_seen': None, 'gate_errors': 0}
        cases = {'green': ok, 'cancel only': dict(ok, buttons=['Cancel opening']),
                 'no row': dict(ok, title=None), 'another row': dict(ok, title='Channel backup is not saved'),
                 'no Cancel': dict(ok, buttons=['Retry', 'Save manually']), 'no dot': dict(ok, dot=False),
                 'never tapped': dict(ok, cancel_tapped=False), 'row stays': dict(ok, row_gone=False),
                 'sent': dict(ok, funding_seen='mempool'), 'spent': dict(ok, spent=['tt:0']),
                 'the gate failed': dict(ok, gate_errors=1)}
        got = {k: safety.judge_held_row(v)[0] for k, v in cases.items()}
        self.assertEqual({'green': True, 'cancel only': True, 'no row': False, 'another row': False,
                          'no Cancel': False, 'no dot': False, 'never tapped': False, 'row stays': False,
                          'sent': False, 'spent': False, 'the gate failed': False}, got)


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
                   'open', 'channel', 'success', 'cancel', 'your', 'funds', 'have', 'not', 'moved', 'yes', 'ok'}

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
        self.assertEqual({'s7.py: s7 xqz': []}, got)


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
