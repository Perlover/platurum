"""Platurum (BR-458, track emu-harness, plan v1 + plan check edits): the emulator harness's own logic, on the desktop.

Behaviour (the harness's modules run; no emulator):
- TestBr31: the sat display rule the harness types from BR-31 — BR-31's own examples, as literals.
- TestFaults: a fault's anchor must occur exactly once at REF (else `stale fault <id>`, exit 4); a Python fault's marker
  must survive COMPILATION (E8: a bare string statement and a dead branch are dropped by the compiler, an assignment is
  kept; the check's third form, a constant in a condition, is KEPT by the test image's Python (electrum-m3-qml:6.10,
  image c6e3d6559d8c) — measured by this track's first run on ec9dd25fb — so it is not a row here); prepare() on a throwaway git repository; check_apk() on synthetic APKs (E13).
- TestDetectors: the recorded real crashes of track crash-v56-426 (D6) — the control's four deaths, pids 4909 7047 8247
  8678 (that track's report §7), and none in the cure's logcat; blinded by an allowlist line; the app-log kinds.
- TestRedaction (E5): what reaches the evidence on disk carries neither the run's seed words nor a run of three BIP39
  words, whatever the probe's `secure` flag says; a secure tree keeps no text at all.
- TestVerdict (E7): the proof record's fields; the result and exit code.
- TestLiveness (acceptance 2): a fault the app did not load (another file on the device, the shipped .pyc run, the
  module never imported) is a harness error, never a survivor; a revert must restore the packed bytes.
- TestEntryRefusals (E19): `prove` takes exactly one scenario.
Review round 1 (coord68's decisions R1–R11 on reviews A and B):
- TestProofJudge (R2, R6): the REAL runner.prove() and smoke() driven by a scripted context (reviewer B's judge driver,
  ported): only an assertion red on the named check, with the packed sha restored and green after it, is proven — a
  timeout, a missing element, a detector-only red, a detector hit outside S3, a sha mismatch, a red after the revert are
  not; a fault not loaded is an error. In smoke one retry for an assertion red only (never a detector hit, a missing
  element or a timeout), and verdict.txt shows it.
- TestEvidenceRedaction (R3): every sink of the evidence — Ctx.save_evidence (the tree), Ctx.write_text (S4's
  uiautomator dump), Ctx.write_verdict (messages, detector lines, errors, measurements) and `emu.py redact-log` (the
  logcat copy) — with the run's seed and with ANOTHER seed shown one word per item (M3SeedWords): no word of either on
  disk, no screenshot of a screen whose text was masked; ordinary texts and the verdict's form stay.
- TestSessionBoundCleanup (R1; linter + behaviour): run.sh's own `timeout` form (cut from its TEXT, the bound alone set to
  2 s, or 5 s for the runner row) over the REAL session.sh with a stand-in docker whose step hangs: the trap runs at the
  bound — every container of the run removed, the work dir gone, the logcat copied redacted — for a docker client that
  ignores TERM inside the boot's `docker exec`, for a hang inside the stand, and (review round 2) for a docker client
  that ignores TERM inside the runner's `docker exec` (emu.py run), after the stand.
- TestCleanLeavesLiveRuns (R8): `make clean` removes a work dir whose entry.sh is gone, keeps one whose entry.sh lives.
- TestS1Floor (R10; BR-459 D1): S1 refuses a stand whose W1 bitcoind does not hold at the stand's floor (the funding
  less the channel and the funding transaction's fee) before reading Home.
BR-553 (track emu-sessions, plan v2 + edits F1–F6):
- TestSessions: the division of the smoke (sessions.txt) and what ONLY= leaves of it.
- TestHarnessMark (F1, F3): which commit the copy of the harness is, or `-dirty`.
- TestEntryParts (D3, D4, F2, F4): the REAL entry.sh and emu.py in a throwaway repository, run.sh and the queue stand-ins.
- TestSmokeGateParts (D5, D6): everything that must not let a smoke of several sessions pass; TestSmokeGate stays as it was:
  format 1 is judged as before, and TestVerdict111 judges the recorded verdict of the release 1.1.1.
- TestEveryProcessOfAScenario (D7), TestExpectLog (D10, F6), the detector cells of BR-545.
Fix round 1 (reviews A and B of track emu-sessions):
- TestHarnessMark: a link to a DIRECTORY out of the tree makes the copy `-dirty` (A Ф1).
- TestEntryParts: a run of the commit started in the same second as another is refused before any queue (A Ф3).
- TestS3ReadsTheAppLogAsEveryScenario (B 1): the REAL s3.run and Device over a stand-in adb — S3 reads the app's log by
  the sizes at its start and what was written since, so a reading that sees nothing turns S3 red.
- TestDeviceReboot (B 2): after `adb reboot` a new `adb logcat` appends to the session's logcat file and runs on.
BR-651 + BR-667 (track s26-prev):
- TestSmokeGatePrevious: `emu.py smoke-gate` as release-tag.sh runs it refuses a smoke whose S26 ran over another release
  than the one the commit updates (the highest tag v<a>.<b>.<c> below it), in words naming both; the default passes.
  The release is the gated commit's, not HEAD's (HEAD stands above it); every part is judged, not only the last.
- TestDocsUiDumpOffSharedStorage: the window dump is written outside the device storage DocumentsUI lists; a wait whose
  every dump died says so in its error, a wait that read a screen without the node does not.
- TestTapUnderABar (expansion 1, BR-578): the recorded geometry of S23's acknowledgement under CloseChannelDialog's
  button bar — the named tap scrolls it into its Flickable's area first, and a row that cannot get there fails in words.
BR-747 (track emu-sharelog):
- TestShareLog: S34's own logic — the thread of the work told from the other threads of the app, the judges of the window,
  the file and the press, a cancel that came too late, the death of the app told once.
BR-738 (track emu-away):
- TestPaidAway: S35's judges and its reads of the device, each red on its own.
Linters (they read files as TEXT — labelled each):
- TestPackagedPathLinter (N1): contrib/ is excluded from the APK by buildozer_qml.spec, and no electrum/gui/qml/testkit
  exists in the tree (untracked included).
- TestNoHostAdbLinter (N3): the host scripts never call adb; the runner refuses outside a container (behaviour).
- TestMarkerLiteralLinter (N5): the probe's files and the product tree never carry the fault-marker literal.
- TestReleaseTagBuildsThroughTheBuilderLinter: release-tag.sh builds only through build-release-apk.sh.
- TestFaultFilesLinter: every fault file of the harness loads and its anchor occurs once in the tree's file.
- TestContainerFlagsLinter (R4): every `docker run` of contrib/platurum/emulator/ runs as the caller's uid, drops all
  capabilities, sets no-new-privileges, has no network or only the emulator's namespace, and publishes no port.
"""
import hashlib
import io
import json
import marshal
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import types
import unittest
import zipfile
from decimal import Decimal
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)

import emu  # noqa: E402
from emutest import br31, detectors, faults, places, redact, restore, verdict  # noqa: E402
from emutest.device import HarnessError  # noqa: E402

MARK = 'PLATURUM-' + 'FAULT'
CONTROL_DEATHS = [4909, 7047, 8247, 8678]   # crash-v56-426 report §7: 1 while places were added + control8's 3


def fixture(name):
    with open(os.path.join(EMU, 'fixtures', name), encoding='utf-8') as f:
        return f.read().split('\n')


class TestBr31(unittest.TestCase):
    def test_the_examples_of_br31(self):
        got = {
            '23 BTC': br31.format_sat(br31.btc_to_sat('23')),
            '1234.56789012 BTC': br31.format_sat(br31.btc_to_sat('1234.56789012')),
            '1.5 BTC': br31.format_sat(br31.btc_to_sat('1.5')),
            '0.2 BTC': br31.format_sat(br31.btc_to_sat('0.2')),
            '20 000 sat': br31.format_sat(20000),
            '0.025 BTC (S1)': br31.format_sat(br31.btc_to_sat('0.025')),
        }
        self.assertEqual({'23 BTC': '23 00 000 000', '1234.56789012 BTC': '1234 56 789 012', '1.5 BTC': '1 50 000 000',
                          '0.2 BTC': '20 000 000', '20 000 sat': '20 000', '0.025 BTC (S1)': '2 500 000'}, got)

    def test_spaces_of_every_kind_and_exact_sats(self):
        self.assertEqual('2 500 000', br31.normalize(' 2 500 000 '))
        with self.assertRaises(ValueError):
            br31.btc_to_sat('0.000000001')


def _fault(**kw):
    f = {'id': 'f1', 'layer': 'py', 'scenario': 'S1', 'check': 'c', 'br': 'BR-458', 'why': 'w',
         'target': 'electrum/x.py', 'old': 'a = 1\n', 'new': f"_m = '{MARK} f1'\na = 2\n"}
    f.update(kw)
    return f


class TestFaults(unittest.TestCase):
    def test_the_anchor_must_occur_exactly_once(self):
        got = {}
        for label, src in (('once', 'a = 1\n'), ('absent', 'b = 1\n'), ('twice', 'a = 1\na = 1\n')):
            try:
                faults.apply(src, _fault())
                got[label] = 'applied'
            except faults.StaleFault as e:
                got[label] = (str(e).split(':')[0], e.found, e.exit_code)
        self.assertEqual({'once': 'applied', 'absent': ('stale fault f1', 0, 4), 'twice': ('stale fault f1', 2, 4)}, got)

    def test_e8_the_marker_must_survive_compilation(self):
        rows = {
            'an assignment': (f"_m = '{MARK} f1'\na = 2\n", True),
            'a bare string statement after code': (f"a = 2\n'{MARK} f1'\n", False),
            'a dead branch (if False)': (f"a = 2\nif False:\n    _m = '{MARK} f1'\n", False),
        }
        got = {}
        for label, (new, _ok) in rows.items():
            try:
                faults.apply('a = 1\n', _fault(new=new))
                got[label] = True
            except faults.FaultError:
                got[label] = False
        self.assertEqual({k: ok for k, (_n, ok) in rows.items()}, got)

    def test_load_refuses_a_fault_without_its_marker_or_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = {'no marker': _fault(new='a = 2\n'), 'no check': _fault(check=''), 'qml layer on a .py': _fault(layer='qml'),
                    'a harness fault without its effect': _fault(layer='harness'), 'well formed': _fault()}
            got = {}
            for label, f in rows.items():
                p = os.path.join(tmp, 'f1.json')
                with open(p, 'w') as fh:
                    json.dump(f, fh)
                try:
                    faults.load(p)
                    got[label] = 'ok'
                except faults.FaultError:
                    got[label] = 'refused'
        self.assertEqual({'no marker': 'refused', 'no check': 'refused', 'qml layer on a .py': 'refused',
                          'a harness fault without its effect': 'refused', 'well formed': 'ok'}, got)

    def _repo(self, tmp, content):
        repo = os.path.join(tmp, 'repo')
        os.makedirs(os.path.join(repo, 'electrum'))
        with open(os.path.join(repo, 'electrum', 'x.py'), 'w') as f:
            f.write(content)
        for cmd in (['git', 'init', '-q'], ['git', 'add', '-A'],
                    ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 't']):
            subprocess.run(cmd, cwd=repo, check=True, capture_output=True, timeout=60)
        return repo

    def test_prepare_reads_ref_not_the_work_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo(tmp, 'a = 1\n')
            with open(os.path.join(repo, 'electrum', 'x.py'), 'w') as f:
                f.write('a = 1\na = 1\n')           # the work tree differs; REF is what counts
            metas = faults.prepare(repo, 'HEAD', [_fault()], os.path.join(tmp, 'out'))
            with open(os.path.join(tmp, 'out', 'f1', 'faulted'), 'rb') as f:
                faulted = f.read()
            self.assertEqual((f"_m = '{MARK} f1'\na = 2\n".encode(), faults.sha256(faulted)),
                             (faulted, metas['f1']['faulted_sha256']))
            repo2 = self._repo(os.path.join(tmp, 'two'), 'b = 1\n')
            with self.assertRaises(faults.StaleFault):
                faults.prepare(repo2, 'HEAD', [_fault()], os.path.join(tmp, 'out2'))

    def _apk(self, path, entries):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as t:
            for name, data in entries.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('assets/private.tar', buf.getvalue())

    def test_e13_the_apk_must_carry_refs_bytes(self):
        qml = {'id': 'q', 'layer': 'qml', 'target': 'electrum/a.qml', 'original_sha256': faults.sha256(b'Item {}\n')}
        py = {'id': 'p', 'layer': 'py', 'target': 'electrum/b.py'}
        got = {}
        with tempfile.TemporaryDirectory() as tmp:
            apk = os.path.join(tmp, 'x.apk')
            for label, entries, metas in (
                    ('same qml', {'electrum/a.qml': b'Item {}\n'}, {'q': dict(qml)}),
                    ('other qml', {'electrum/a.qml': b'Item { x: 1 }\n'}, {'q': dict(qml)}),
                    ('py as .pyc', {'electrum/b.pyc': b'\x00pyc'}, {'p': dict(py)}),
                    ('py as source', {'electrum/b.pyc': b'\x00pyc', 'electrum/b.py': b'x = 1\n'}, {'p': dict(py)})):
                self._apk(apk, entries)
                try:
                    out = faults.check_apk(apk, metas)
                    got[label] = sorted(k for k in list(out.values())[0] if k.startswith('packed'))
                except faults.FaultError:
                    got[label] = 'refused'
        self.assertEqual({'same qml': ['packed_sha256'], 'other qml': 'refused', 'py as .pyc': ['packed_pyc_sha256'],
                          'py as source': 'refused'}, got)


class TestDetectors(unittest.TestCase):
    def test_d6_the_recorded_crashes(self):
        al = detectors.load_allowlist(os.path.join(EMU, 'allowlist.txt'))
        blind = detectors.load_allowlist(['Fatal signal|has died'])
        self.assertEqual({'control': CONTROL_DEATHS, 'cure': [], 'control, blinded': []},
                         {'control': detectors.deaths(fixture('crash-v56-426-control.logcat.txt'), al),
                          'cure': detectors.deaths(fixture('crash-v56-426-cure.logcat.txt'), al),
                          'control, blinded': detectors.deaths(fixture('crash-v56-426-control.logcat.txt'), blind)})

    def test_logcat_kinds_and_a_pid_the_harness_stopped(self):
        lines = ['12-05 04:04:32.716  4909  6657 F libc    : Fatal signal 6 (SIGABRT), code -1 (SI_QUEUE) in tid 6657 '
                 '(Thread-39), pid 4909 (m.test.electrum)',
                 '12-05 04:04:33.349   571  2683 I ActivityManager: Process app.platurum.test.electrum (pid 4909) has died: fg',
                 '12-05 04:05:00.000   571   571 I ActivityManager: Process app.platurum.test.electrum (pid 5000) has died: fg',
                 '12-05 04:05:01.000   571   571 I ActivityManager: Process com.google.android.gms (pid 1591) has died: cch',
                 '12-05 04:05:02.000  5000  5001 E art     : JNI DETECTED ERROR IN APPLICATION: x',
                 '12-05 04:05:03.000   571   571 E ActivityManager: ANR in app.platurum.test.electrum']
        got = [k for k, _l in detectors.scan_logcat(lines, [], stopped_pids={5000})]
        self.assertEqual(['fatal_signal', 'death', 'jni', 'anr'], got)

    def test_br545_a_fatal_exception_of_another_process(self):
        uia = fixture('uiautomator-fatal.logcat.txt')         # recorded 10.12.2026: `PID: 6754`, no `Process:`
        head = '12-10 10:54:33.422  6754  6769 E AndroidRuntime: '
        noise = '12-10 10:54:33.423   571   600 I ActivityManager: something else'

        def crash(*lines):
            return [head + 'FATAL EXCEPTION: main', noise] + [head + x for x in lines]
        cases = {
            'uiautomator, recorded': uia,
            'the app': crash('Process: app.platurum.test.electrum, PID: 6754', 'java.lang.RuntimeException: x'),
            'the app\'s :channelwatch': crash('Process: app.platurum.test.electrum:channelwatch, PID: 6754'),
            'another app': crash('Process: com.google.android.gms, PID: 6754'),
            'an app whose name begins like ours': crash('Process: app.platurum.test.electrum2, PID: 6754'),
            'neither line': crash('java.lang.RuntimeException: x'),
            'the lines of another pid only': [head + 'FATAL EXCEPTION: main',
                                              '12-10 10:54:33.422  6755  6769 E AndroidRuntime: PID: 6755'],
        }
        self.assertEqual({'uiautomator, recorded': 0, 'the app': 1, 'the app\'s :channelwatch': 1, 'another app': 0,
                          'an app whose name begins like ours': 0, 'neither line': 1, 'the lines of another pid only': 1},
                         {k: len(detectors.scan_logcat(v, [])) for k, v in cases.items()})

    def test_app_log_kinds(self):
        lines = ['20261205T040623.663057Z |     INFO | gui.qml.qeapp | fine',
                 '20261205T040623.663057Z |  WARNING | gui.qml.qeapp | file:///x/HomeTab.qml:1126: ReferenceError: '
                 'platurumPlantedS3 is not defined',
                 '20261205T040623.663057Z |  WARNING | gui.qml.qeapp | file:///x/ChannelsTab.qml:178:21: QML M3Button: '
                 'Binding loop detected for property "enabled":',
                 '20261205T040623.663057Z |    ERROR | gui.qml.qeapp.Exception_Hook | exception caught by crash reporter',
                 'Traceback (most recent call last):',
                 'RuntimeError: planted by the emulator harness (S3)']
        self.assertEqual(['qml', 'error', 'traceback'], [k for k, _l in detectors.scan_applog(lines, [])])
        self.assertEqual([], detectors.scan_applog(lines, detectors.load_allowlist(
            ['platurumPlantedS3',
             r'exception caught by crash reporter|^traceback: RuntimeError: planted by the emulator harness \(S3\)$'])))


class TestRedaction(unittest.TestCase):
    def setUp(self):
        self.words = redact.load_wordlist(os.path.join(ROOT, 'electrum', 'wordlist', 'english.txt'))

    def tree(self, secure, texts):
        return {'ok': True, 'secure': secure, 'result': {'items': [{'id': i, 'text': t} for i, t in enumerate(texts)]}}

    def test_e5_nothing_of_the_seed_reaches_the_disk(self):
        seed = ['zebra', 'quartz', 'olympic']        # the run's own invented words (each a BIP39 word)
        texts = ['1. zebra', 'olympic', 'abandon ability able about', 'Open Channel', '2 500 000', 'Quartz']
        clean = redact.redact_tree(self.tree(False, texts), seed, self.words)
        disk = json.dumps(clean)
        got = {w: w in disk.lower() for w in seed + ['abandon', 'ability']}
        self.assertEqual({w: False for w in seed + ['abandon', 'ability']}, got)
        self.assertEqual(['Open Channel', '2 500 000'], [clean['result']['items'][i]['text'] for i in (3, 4)])
        secure = redact.redact_tree(self.tree(True, texts), seed, self.words)
        self.assertEqual([redact.MASK] * len(texts), [it['text'] for it in secure['result']['items']])


class TestVerdict(unittest.TestCase):
    def test_e7_the_proof_record_hashes_its_inputs(self):
        rec = verdict.harness_record(EMU, ['S1', 'S3'], ['s1-balance-div10', 's3-blind-qml'])
        self.assertEqual({'emutest', 'testkit', 'allowlist', 'stand', 'scenario_files', 'fault_files'}, set(rec))
        self.assertEqual((['S1', 'S3'], ['s1-balance-div10', 's3-blind-qml']),
                         (sorted(rec['scenario_files']), sorted(rec['fault_files'])))
        self.assertTrue(all(re.fullmatch('[0-9a-f]{64}', h) for h in
                            [rec['emutest'], rec['testkit'], rec['allowlist'], *rec['scenario_files'].values(),
                             *rec['fault_files'].values()]))
        with tempfile.TemporaryDirectory() as tmp:
            a = os.path.join(tmp, 'a')
            os.makedirs(a)
            open(os.path.join(a, 'x.py'), 'w').write('x = 1\n')
            h1 = verdict.tree_hash(a)
            open(os.path.join(a, 'x.py'), 'w').write('x = 2\n')
            self.assertNotEqual(h1, verdict.tree_hash(a))

    def test_result_and_validation(self):
        green = [{'id': 'S1', 'status': 'green', 'checks': []}]
        red = [{'id': 'S1', 'status': 'red', 'checks': []}]
        self.assertEqual([('green', 0), ('red', 1), ('error', 3), ('red', 1), ('green', 0)],
                         [verdict.overall(green, [], []), verdict.overall(red, [], []),
                          verdict.overall(green, [], ['boom']), verdict.overall(green, [{'status': 'survivor'}], []),
                          verdict.overall(green, [{'status': 'proven'}], [])])
        v = {'format': 1, 'target': 'prove', 'run': 'r', 'ref': 'c', 'apk': {'path': 'p', 'sha256': 's'}, 'images': {},
             'harness': {k: 'h' for k in verdict.HARNESS_FIELDS}, 'scenarios': green, 'proofs': [{'fault': 'f'}],
             'result': 'green', 'exit': 0}
        self.assertEqual(['proof f: check missing', 'proof f: red missing', 'proof f: reverted missing',
                          'proof f: green_after missing', 'proof f: status missing'], verdict.validate(v))


class TestLiveness(unittest.TestCase):
    """acceptance 2: a fault that did not load is a harness ERROR, never a survivor — the runner's liveness checks on
    the probe's `loaded` answer (a stand-in for the probe; the checks themselves are the runner's)"""

    PY = {'id': 'p', 'layer': 'py', 'target': 'electrum/gui/qml/qewallet.py', 'faulted_sha256': 'f' * 64,
          'packed_pyc_sha256': 'c' * 64}
    QML = {'id': 'q', 'layer': 'qml', 'target': 'electrum/gui/qml/components_m3/HomeTab.qml', 'faulted_sha256': 'e' * 64,
           'packed_sha256': 'd' * 64}

    def ctx(self, files, modules):
        from emutest import runner
        return type('Ctx', (), {'faults': {'p': self.PY, 'q': self.QML},
                                'loaded': lambda self, fids: {'files': files, 'modules': modules},
                                'check_overlaid': runner.Ctx.check_overlaid,
                                'check_reverted': runner.Ctx.check_reverted})()

    def test_not_loaded_is_a_harness_error(self):
        from emutest.device import HarnessError
        src = {'electrum.gui.qml.qewallet': {'loader': 'SourceFileLoader',
                                             'origin': '/data/x/files/app/electrum/gui/qml/qewallet.py'}}
        rows = {
            'loaded as overlaid': ({'electrum/gui/qml/qewallet.py': 'f' * 64}, src, 'ok'),
            'another file on the device': ({'electrum/gui/qml/qewallet.py': '0' * 64}, src, 'error'),
            'the shipped .pyc ran': ({'electrum/gui/qml/qewallet.py': 'f' * 64},
                                     {'electrum.gui.qml.qewallet': {'loader': 'SourcelessFileLoader',
                                                                    'origin': '/x/qewallet.pyc'}}, 'error'),
            'not imported at all': ({'electrum/gui/qml/qewallet.py': 'f' * 64}, {'electrum.gui.qml.qewallet': None}, 'error'),
        }
        got = {}
        for label, (files, mods, _w) in rows.items():
            try:
                self.ctx(files, mods).check_overlaid(['p'])
                got[label] = 'ok'
            except HarnessError as e:
                got[label] = 'error' if 'not loaded' in str(e) else str(e)
        self.assertEqual({k: w for k, (_f, _m, w) in rows.items()}, got)

    def test_a_revert_must_restore_the_packed_bytes(self):
        sourceless = {'electrum.gui.qml.qewallet': {'loader': 'SourcelessFileLoader', 'origin': '/x/qewallet.pyc'}}
        rows = {
            'restored': ({'electrum/gui/qml/qewallet.py': None, 'electrum/gui/qml/qewallet.pyc': 'c' * 64,
                          'electrum/gui/qml/components_m3/HomeTab.qml': 'd' * 64}, sourceless, True),
            'the .py left behind': ({'electrum/gui/qml/qewallet.py': 'f' * 64, 'electrum/gui/qml/qewallet.pyc': 'c' * 64,
                                     'electrum/gui/qml/components_m3/HomeTab.qml': 'd' * 64}, sourceless, False),
            'the QML not restored': ({'electrum/gui/qml/qewallet.py': None, 'electrum/gui/qml/qewallet.pyc': 'c' * 64,
                                      'electrum/gui/qml/components_m3/HomeTab.qml': 'e' * 64}, sourceless, False),
        }
        got = {label: self.ctx(f, m).check_reverted(['p', 'q'])[0] for label, (f, m, _w) in rows.items()}
        self.assertEqual({k: w for k, (_f, _m, w) in rows.items()}, got)


class TestEntryRefusals(unittest.TestCase):
    def run_entry(self, *args):
        r = subprocess.run(['bash', os.path.join(EMU, 'entry.sh'), *args], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stderr

    def test_e19_prove_takes_one_scenario(self):
        got = {k: (lambda r: (r[0], text in r[1]))(self.run_entry(*a)) for k, (a, text) in {
            'prove without ONLY': (('prove', 'HEAD', ''), 'prove needs ONLY='),
            'prove with two': (('prove', 'HEAD', 'S1,S2'), 'prove takes ONE scenario'),
            'an unknown scenario': (('smoke', 'HEAD', 'S99'), "unknown scenario 'S99'"),
            'an unknown target': (('audit', 'HEAD', ''), 'target must be smoke or prove'),
        }.items()}
        self.assertEqual({k: (2, True) for k in got}, got)


class _GateCase(unittest.TestCase):
    """BR-534: `emu.py smoke-gate`, the release command's gate, run as release-tag.sh runs it (a subprocess), over a
    throwaway git repository whose commit A carries the scenario files s1.py, s2.py, s10.py (B carries none) and a
    runs dir of hand-written verdicts. Every expected line is a literal written here; the verdicts' form is judged by
    the REAL verdict.validate."""

    maxDiff = None   # a red row of a case table is named in the failure

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = self._tmp.name
        self.repo = os.path.join(tmp, 'repo')
        scen = os.path.join(self.repo, 'contrib', 'platurum', 'emulator', 'scenarios')
        os.makedirs(scen)
        git = ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false']
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        sh = lambda *a: subprocess.run(git + list(a), cwd=self.repo, check=True, capture_output=True, text=True,
                                       timeout=60, env=env).stdout.strip()
        sh('init', '-q')
        with open(os.path.join(self.repo, 'x.txt'), 'w') as f:
            f.write('b\n')
        sh('add', '-A')
        sh('commit', '-qm', 'b')
        self.b = sh('rev-parse', 'HEAD')
        for n in ('s1.py', 's2.py', 's10.py', '__init__.py'):
            open(os.path.join(scen, n), 'w').close()
        sh('add', '-A')
        sh('commit', '-qm', 'a')
        self.a = sh('rev-parse', 'HEAD')
        self.runs = os.path.join(tmp, 'runs')
        os.makedirs(self.runs)

    def tearDown(self):
        self._tmp.cleanup()

    def gate(self, commit):
        r = subprocess.run([sys.executable, '-I', '-B', os.path.join(EMU, 'emu.py'), 'smoke-gate', '--repo', self.repo,
                            '--commit', commit, '--runs', self.runs], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout.splitlines()

    def refusal(self, commit):
        return (f'refused: no green emulator smoke of {commit} covering S1-S2, S10 in {self.runs}; run make -C '
                f'contrib/platurum/emulator smoke REF={commit} (in the background), then this command again')


class TestSmokeGate(_GateCase):
    """the gate over runs of one session (format 1, before BR-553): _GateCase's repository"""

    def put(self, name, ref, target='smoke', ids=('S1', 'S2', 'S10'), result='green', exit=0, status=None, drop=None,
            harness_commit=None):
        v = {'format': 1, 'target': target, 'run': name, 'ref': ref, 'apk': {'path': '/x/t.apk', 'sha256': 'a' * 64},
             'images': {'emu': 'sha256:' + 'b' * 64}, 'result': result, 'exit': exit, 'errors': [],
             'harness': {k: 'c' * 64 for k in ('emutest', 'testkit', 'allowlist', 'stand')},
             'scenarios': [{'id': s, 'status': (status or {}).get(s, 'green'), 'checks': []} for s in ids]}
        v['harness'].update(scenario_files={s: 'd' * 64 for s in ids}, fault_files={})
        if drop:
            del v['harness'][drop]
        if harness_commit is not None:   # as the runner records it: the harness checkout's HEAD, `-dirty` if modified
            v['harness']['commit'] = harness_commit
        os.makedirs(os.path.join(self.runs, name))
        with open(os.path.join(self.runs, name, 'verdict.json'), 'w') as f:
            json.dump(v, f)

    def test_each_refused_case_alone(self):
        a, b, a9 = self.a, self.b, self.a[:9]
        cases = {   # name: (how the runs dir is made, the lines after the refusal's first)
            'no evidence at all': (lambda: None, []),
            'a green prove only': (lambda: self.put(f'{a9}-1-prove', a, target='prove', ids=('S1',)),
                                   [f'  {a9}-1-prove: target prove, not smoke']),
            'a red smoke only': (lambda: self.put(f'{a9}-1-smoke', a, result='red', exit=1, status={'S2': 'red'}),
                                 [f'  {a9}-1-smoke: result red (exit 1); not green: S2 red']),
            'a green result with exit 1': (lambda: self.put(f'{a9}-1-smoke', a, exit=1),
                                           [f'  {a9}-1-smoke: result green (exit 1)']),
            'a green full smoke by a harness modified at run time': (
                lambda: self.put(f'{a9}-1-smoke', a, harness_commit=b + '-dirty'),
                [f'  {a9}-1-smoke: harness modified at run time ({b}-dirty)']),
            'a subset smoke only (ONLY=S1)': (lambda: self.put(f'{a9}-1-smoke', a, ids=('S1',)),
                                              [f'  {a9}-1-smoke: S2, S10 not run (a smoke narrowed by ONLY=)']),
            'a green smoke of ANOTHER commit': (lambda: self.put(f'{b[:9]}-1-smoke', b), []),
            'the other commit\'s smoke in a dir named for this one': (
                lambda: self.put(f'{a9}-1-smoke', b), [f"  {a9}-1-smoke: its ref is '{b}', not {a}"]),
            'a short ref': (lambda: self.put(f'{a9}-1-smoke', a9), [f"  {a9}-1-smoke: its ref is '{a9}', not {a}"]),
            'refused by the harness\'s validation': (
                lambda: self.put(f'{a9}-1-smoke', a, drop='stand'),
                [f'  {a9}-1-smoke: rejected by emu.py verdict: harness.stand missing']),
            'a scenario skipped under a green result': (
                lambda: self.put(f'{a9}-1-smoke', a, status={'S10': 'skipped'}),
                [f'  {a9}-1-smoke: not green: S10 skipped']),
            'an interrupted run': (lambda: os.makedirs(os.path.join(self.runs, f'{a9}-1-smoke')),
                                   [f'  {a9}-1-smoke: no verdict.json (an interrupted run)']),
        }
        got, want = {}, {}
        for name, (make, lines) in cases.items():
            shutil.rmtree(self.runs)
            os.makedirs(self.runs)
            make()
            got[name] = self.gate(a)
            want[name] = (1, [self.refusal(a)] + lines)
        self.assertEqual(want, got)

    def test_the_green_full_smoke_is_accepted_among_the_rejected(self):
        a, a9 = self.a, self.a[:9]
        self.put(f'{a9}-1-prove', a, target='prove', ids=('S1',))
        self.put(f'{a9}-2-smoke', a, result='red', exit=1, status={'S2': 'red'})
        # a newer harness ran one more: still covers A's; its clean checkout was another commit's (B): still a run of
        # committed tests, accepted
        self.put(f'{a9}-3-smoke', a, ids=('S1', 'S2', 'S10', 'S11'), harness_commit=self.b)
        self.put(f'{a9}-4-smoke', a, ids=('S1',))
        self.assertEqual((0, [f'emulator: green smoke of {a} (S1-S2, S10): {self.runs}/{a9}-3-smoke']), self.gate(a))

    def test_every_rejected_dir_one_line_in_name_order(self):
        a, a9 = self.a, self.a[:9]
        self.put(f'{a9}-3-smoke', a, ids=('S1',))
        self.put(f'{a9}-1-prove', a, target='prove', ids=('S1',), result='red', exit=1)
        os.makedirs(os.path.join(self.runs, f'{a9}-2-smoke'))
        self.assertEqual((1, [self.refusal(a), f'  {a9}-1-prove: target prove, not smoke; result red (exit 1)',
                              f'  {a9}-2-smoke: no verdict.json (an interrupted run)',
                              f'  {a9}-3-smoke: S2, S10 not run (a smoke narrowed by ONLY=)']), self.gate(a))

    def test_a_commit_without_the_harness_and_a_short_commit(self):
        self.put(f'{self.b[:9]}-1-smoke', self.b)
        self.assertEqual({'no scenarios at B': (1, [f'refused: {self.b} carries no emulator harness (no '
                                                    'contrib/platurum/emulator/scenarios/s<n>.py): there is no list of '
                                                    'the scenarios its smoke must cover']),
                          'a short sha': (2, [f"refused: --commit must be a full sha, got '{self.a[:9]}'"])},
                         {'no scenarios at B': self.gate(self.b), 'a short sha': self.gate(self.a[:9])})


class TestVerdict111(unittest.TestCase):
    """the recorded smoke verdict of the release 1.1.1 (0f35654fc…, 11.12.2026, format 1: fixtures/; its measurements and
    messages left out) through the gate's own judge: what the owner still signs must go on passing"""

    def test_the_release_1_1_1_passes_as_before(self):
        with open(os.path.join(EMU, 'fixtures', 'verdict-1.1.1.format1.json'), encoding='utf-8') as f:
            v = json.load(f)
        commit = '0f35654fc43f759079536b450c38c2a283384447'
        ids = [f'S{n}' for n in range(1, 17)]
        name = '0f35654fc-20261211-083407-smoke'
        with tempfile.TemporaryDirectory() as runs:
            os.makedirs(os.path.join(runs, name))
            with open(os.path.join(runs, name, 'verdict.json'), 'w') as f:
                json.dump(v, f)
            got = emu.smoke_gate(runs, commit, ids), emu.smoke_gate(runs, commit, ids + ['S17'])
        self.assertEqual((([name], []), ([], [(name, 'S17 not run (a smoke narrowed by ONLY=)')])), got)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def _git(repo, *args):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
    r = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', *args], cwd=repo,
                       check=True, capture_output=True, text=True, timeout=60, env=env)
    return r.stdout.strip()


class TestSmokeGateParts(_GateCase):
    """BR-553 D5, D6: the gate over a smoke of several sessions — hand-written parts of format 2 (commit A's scenarios: S1,
    S2, S10; the division: S1 S2 | S10)"""

    PARTS = [['S1', 'S2'], ['S10']]

    def part(self, k, **kw):
        ids = kw.pop('ids', self.PARTS[k - 1] if k <= len(self.PARTS) else ['S1'])
        status = kw.pop('status', {})
        v = {'format': 2, 'target': 'smoke', 'run': f'r-p{k}', 'ref': self.a, 'apk': {'path': '/x/t.apk', 'sha256': 'a' * 64},
             'images': {'emulator': 'sha256:' + 'b' * 64, 'stand': 'sha256:' + 'e' * 64}, 'device': {'sdk': '34'},
             'harness': {**{h: 'c' * 64 for h in ('emutest', 'testkit', 'allowlist', 'stand')}, 'commit': self.b,
                         'scenario_files': {}, 'fault_files': {}},
             'smoke': {'run': 'r', 'part': k, 'parts': self.PARTS, 'only': False}, 'errors': [], 'result': 'green', 'exit': 0,
             'scenarios': [{'id': i, 'status': status.get(i, 'green'), 'checks': [{'id': 'x', 'status': 'green',
                                                                                  'diagnostic': False}]} for i in ids]}
        for key, val in kw.items():
            at, last = v, key.split('__')
            for x in last[:-1]:
                at = at[x]
            at[last[-1]] = val
        return v

    def run_dir(self, name, *parts, root=None, names=None):
        """<runs>/<name>/part-<k>/verdict.json for each verdict of `parts` (None: the dir alone)"""
        for k, v in enumerate(parts, 1):
            d = os.path.join(self.runs, name, (names or {}).get(k, f'part-{k}'))
            os.makedirs(d)
            if v is not None:
                with open(os.path.join(d, 'verdict.json'), 'w') as f:
                    json.dump(v, f)
        if root is not None:
            with open(os.path.join(self.runs, name, 'verdict.json'), 'w') as f:
                json.dump(root, f)

    def test_a_whole_green_run_is_accepted(self):
        n = f'{self.a[:9]}-1-smoke'
        self.run_dir(n, self.part(1), self.part(2))
        self.assertEqual((0, [f'emulator: green smoke of {self.a} (S1-S2, S10): {self.runs}/{n}']), self.gate(self.a))

    def test_a_run_is_the_commits_by_its_ref_not_by_its_dirs_name(self):
        """as a format-1 verdict is; a run of another commit counts for nothing, not even for a line"""
        self.run_dir('kept-aside', self.part(1), self.part(2))
        self.run_dir('of-another', self.part(1, ref=self.b), self.part(2, ref=self.b))
        got = self.gate(self.a)
        shutil.rmtree(os.path.join(self.runs, 'kept-aside'))
        self.assertEqual(((0, [f'emulator: green smoke of {self.a} (S1-S2, S10): {self.runs}/kept-aside']),
                          (1, [self.refusal(self.a)])), (got, self.gate(self.a)))

    def test_each_refused_run_alone(self):
        p, a, b = self.part, self.a, self.b
        n = f'{a[:9]}-1-smoke'
        one = [['S1', 'S2', 'S10']]
        old = {'format': 1, 'target': 'smoke', 'run': 'o', 'ref': a, 'apk': {'path': '/x', 'sha256': 'a' * 64},
               'images': {'emu': 'x'}, 'harness': {**{h: 'c' * 64 for h in ('emutest', 'testkit', 'allowlist', 'stand')},
                                                   'scenario_files': {}, 'fault_files': {}},
               'scenarios': [{'id': 'S10', 'status': 'green', 'checks': []}], 'result': 'green', 'exit': 0}
        rej = 'rejected by emu.py verdict: '
        cases = {    # name: (the parts, what the refusal says of the run)
            'the second part missing': ([p(1)], 'part-2 of 2 is missing; S10 not run'),
            'the second part interrupted': ([p(1), None], 'part-2: no verdict.json (an interrupted run); S10 not run'),
            'a part too many': ([p(1), p(2), p(1, smoke__part=3)],
                                'part-3: ran S1 S2, not its session of the division; part-3: the run has 2 part(s)'),
            'a red part': ([p(1, result='red', exit=1, status={'S2': 'red'}), p(2)],
                           'part-1: result red (exit 1); part-1: not green: S2 red'),
            'an error part': ([p(1), p(2, result='error', exit=3)], 'part-2: result error (exit 3)'),
            'exit 1 under a green result': ([p(1), p(2, exit=1)], 'part-2: result green (exit 1)'),
            'a scenario skipped': ([p(1, status={'S1': 'skipped'}), p(2)], 'part-1: not green: S1 skipped'),
            'a part of another run': ([p(1), p(2, smoke__run='q')], 'its parts differ in the run'),
            'the same part twice': ([p(1), p(1)], 'part-2: it is part 1 of its run; S10 not run'),
            'another division': ([p(1), p(2, smoke__parts=[['S1'], ['S10']])], 'its parts differ in the division'),
            'another ref': ([p(1), p(2, ref=b)], f"its parts differ in ref; its ref is '{b}', not {a}"),
            'another APK': ([p(1), p(2, apk__sha256='f' * 64)], 'its parts differ in the APK'),
            'another image': ([p(1), p(2, images__stand='y')], 'its parts differ in the images'),
            'another Android': ([p(1), p(2, device__sdk='35')], 'its parts differ in the Android version'),
            **{f'another {h}': ([p(1), p(2, **{f'harness__{h}': 'f' * 64})], f'its parts differ in harness.{h}')
               for h in ('emutest', 'testkit', 'allowlist', 'stand')},
            'another harness commit': ([p(1), p(2, harness__commit=a)], 'its parts differ in harness.commit'),
            'a harness of no commit': ([p(1, harness__commit=b + '-dirty'), p(2, harness__commit=b + '-dirty')],
                                       f'harness of no commit ({b}-dirty)'),
            'ONLY= with every scenario': ([p(1, smoke__only=True), p(2, smoke__only=True)], 'a smoke narrowed by ONLY='),
            'a division short of the commit\'s': ([p(1, smoke__parts=[['S1', 'S2']])], 'S10 not run'),
            'the division whole, a scenario not run': ([p(1, ids=['S1']), p(2)],
                                                       'part-1: ran S1, not its session of the division; S2 not run'),
            'a prove among the parts': ([p(1), p(2, target='prove')], 'part-2: target prove, not smoke; part-2 of 2'),
            'format 1 among the parts': ([p(1), old], 'part-2: format 1: not a part of a run'),
            'an unknown format': ([p(1), p(2, format=3)], f'part-2: {rej}format 3'),
            'a field of another type': ([p(1), p(2, scenarios=5)], 'part-2: not a verdict of this harness (TypeError)'),
            'no smoke block': ([p(1), p(2, smoke=None)], f'part-2: {rej}smoke (run, part, parts, only) missing'),
            'a green scenario without a check': (
                [p(1), p(2, scenarios=[{'id': 'S10', 'status': 'green', 'checks': [
                    {'id': 'x', 'status': 'green', 'diagnostic': True}]}])], f'part-2: {rej}scenario S10: green without a check'),
            **{f'{what} empty in both': ([p(1, **{k: val}), p(2, **{k: val})], f'part-1: {rej}{says}') for what, k, val, says in (
                ('harness.commit', 'harness__commit', '', 'harness.commit missing'),
                ('images', 'images__stand', None, 'images missing'), ('sdk', 'device__sdk', None, 'device.sdk missing'),
                ('the run\'s id', 'smoke__run', '', 'smoke (run, part, parts, only) missing'))},
        }
        got = {}
        for name, (parts, says) in cases.items():
            shutil.rmtree(self.runs)
            os.makedirs(self.runs)
            self.run_dir(n, *parts)
            code, lines = self.gate(a)
            line = lines[1] if len(lines) == 2 else str(lines)
            got[name] = (code, lines[0] == self.refusal(a), says if f'  {n}: ' in line and says.split('; part-2 of 2')[0] in line
                         else line)
        self.assertEqual({k: (1, True, says) for k, (_p, says) in cases.items()}, got)
        self.assertEqual(one, [sum(self.PARTS, [])])

    def test_two_narrowed_runs_a_root_verdict_and_a_strange_dir(self):
        a, n = self.a, f'{self.a[:9]}'
        only = [['S1', 'S2']], [['S10']]
        self.run_dir(f'{n}-1-smoke', self.part(1, smoke__parts=only[0], smoke__only=True))
        self.run_dir(f'{n}-2-smoke', self.part(1, ids=['S10'], smoke__run='q', smoke__parts=only[1], smoke__only=True))
        self.run_dir(f'{n}-3-smoke', self.part(1), self.part(2), root=self.part(1))
        self.run_dir(f'{n}-4-smoke', root=None)
        os.makedirs(os.path.join(self.runs, f'{n}-4-smoke'))
        with open(os.path.join(self.runs, f'{n}-4-smoke', 'verdict.json'), 'w') as f:
            json.dump(self.part(1, ids=['S1', 'S2', 'S10'], smoke__parts=[['S1', 'S2', 'S10']]), f)
        self.run_dir(f'{n}-5-smoke', self.part(1), self.part(2), names={2: 'part-02'})
        self.assertEqual((1, [self.refusal(a), f'  {n}-1-smoke: a smoke narrowed by ONLY=; S10 not run',
                              f'  {n}-2-smoke: a smoke narrowed by ONLY=; S1-S2 not run',
                              f'  {n}-3-smoke: a verdict.json beside the parts',
                              f'  {n}-4-smoke: format 2: a part of a smoke outside its run',
                              f'  {n}-5-smoke: part-02: not a part; part-2 of 2 is missing']), self.gate(a))


class TestRetriedIsSaid(_GateCase):
    """BR-724: a scenario red once and green on its retry is accepted, and both `smoke-result` (smoke.txt too) and `smoke-gate`
    say so: its id, its part, the first red message, in printable ASCII; the decision and the exit code stay. The message of S7 is
    the recorded one of the smoke ab3eebf3f-20261206-095008 (S7 red three times that day, green each time on its second try)"""

    PARTS, part, run_dir = TestSmokeGateParts.PARTS, TestSmokeGateParts.part, TestSmokeGateParts.run_dir
    put = TestSmokeGate.put
    S7 = "expected B's request «Paid» (status 3) and B's side +50000 sat; got status 0, B's side 500000 → 500000 (+0)"
    S7_SAID = ('expected B\'s request "Paid" (status 3) and B\'s side +50000 sat; got status 0, B\'s side 500000 -> 500000 (+0)')

    def retry(self, name, sid, messages, **fields):
        """the entry of `sid` in a written run, as runner.smoke writes a retry"""
        for at, _d, files in os.walk(os.path.join(self.runs, name)):
            if 'verdict.json' not in files:
                continue
            path = os.path.join(at, 'verdict.json')
            with open(path) as f:
                v = json.load(f)
            for s in v['scenarios']:
                if s['id'] == sid:
                    s.update({'retried': True, 'first_messages': messages, **fields})
            with open(path, 'w') as f:
                json.dump(v, f)

    def result(self, name):
        """(exit code, the lines printed, whether smoke.txt holds the same)"""
        d = os.path.join(self.runs, name)
        r = subprocess.run([sys.executable, '-I', '-B', os.path.join(EMU, 'emu.py'), 'smoke-result', '--evidence', d],
                           capture_output=True, text=True, timeout=60)
        with open(os.path.join(d, 'smoke.txt'), encoding='utf-8') as f:
            return r.returncode, r.stdout.splitlines(), f.read() == r.stdout

    def test_a_run_of_parts(self):
        n = f'{self.a[:9]}-1-smoke'
        green = f'emulator: green smoke of {self.a} (S1-S2, S10): {self.runs}/{n}'
        summary = ['part-1: no session; S1 green S2 green', 'part-2: no session; S10 green', 'smoke: GREEN, every part']
        self.run_dir(n, self.part(1), self.part(2))
        self.assertEqual(((0, [green]), (0, summary, True)), (self.gate(self.a), self.result(n)))   # as before BR-724
        self.retry(n, 'S2', [self.S7, 'a second red of the same try'])
        self.retry(n, 'S10', ['«Open» — 1\u00a0500 sat, −2…\nand Проба \x07'])
        said = [f'  retried: S2 (part-1) was red, then green on its second try; first red: {self.S7_SAID}',
                '  retried: S10 (part-2) was red, then green on its second try; first red: "Open" - 1 500 sat, -2... and '
                '\\u041f\\u0440\\u043e\\u0431\\u0430 \\x07']
        self.assertEqual(((0, [green] + said), (0, summary + said, True)), (self.gate(self.a), self.result(n)))

    def test_a_run_of_before_br_553(self):
        n = f'{self.a[:9]}-1-smoke'
        self.put(n, self.a)
        self.retry(n, 'S2', [self.S7])
        self.assertEqual((0, [f'emulator: green smoke of {self.a} (S1-S2, S10): {self.runs}/{n}',
                              '  retried: S2 (a run without parts) was red, then green on its second try; first red: '
                              + self.S7_SAID]), self.gate(self.a))

    def test_it_is_said_of_the_run_that_is_named(self):
        """two accepted runs: the gate names the last one and says the retries of that one only"""
        old, new = f'{self.a[:9]}-1-smoke', f'{self.a[:9]}-2-smoke'
        for n in (old, new):
            self.run_dir(n, self.part(1), self.part(2))
        self.retry(old, 'S2', [self.S7])
        self.assertEqual((0, [f'emulator: green smoke of {self.a} (S1-S2, S10): {self.runs}/{new}']), self.gate(self.a))

    def test_what_is_not_accepted_is_not_said_to_be(self):
        """a scenario red on its second try too is red as before; a refused run gets its reasons only"""
        n = f'{self.a[:9]}-1-smoke'
        self.run_dir(n, self.part(1, result='red', exit=1, status={'S2': 'red'}), self.part(2))
        before = self.gate(self.a), self.result(n)
        self.retry(n, 'S2', [self.S7])
        self.assertEqual(before, (self.gate(self.a), self.result(n)))
        self.assertEqual((1, 1), (before[0][0], before[1][0]))
        self.retry(n, 'S1', [self.S7])        # the green beside it: said by the summary of the run
        self.assertEqual((before[0], before[1][1] + ['  retried: S1 (part-1) was red, then green on its second try; first red: '
                                                     + self.S7_SAID]), (self.gate(self.a), self.result(n)[1]))

    def test_a_message_of_no_form_changes_no_decision(self):
        n = f'{self.a[:9]}-1-smoke'
        got = {}
        for label, messages in (('none', None), ('empty', []), ('a text', 'red'), ('a number', 5), ('long', ['x' * 400])):
            shutil.rmtree(self.runs)
            self.run_dir(n, self.part(1), self.part(2))
            self.retry(n, 'S1', messages)
            code, lines = self.gate(self.a)
            got[label] = code, len(lines), lines[-1].split('first red: ')[-1]
        self.assertEqual({'none': (0, 2, 'no message in the verdict'), 'empty': (0, 2, 'no message in the verdict'),
                          'a text': (0, 2, 'red'), 'a number': (0, 2, '5'), 'long': (0, 2, 'x' * 297 + '...')}, got)


class TestSmokeGatePrevious(_GateCase):
    """BR-651: _GateCase's repository with B tagged `v0.9.0` and A tagged `v1.0.0` (a tag on the gated commit itself is not
    the release it updates): the release A updates is v0.9.0 at B. HEAD stands on C, a commit above A, as release-tag.sh
    gates the tag's commit from a checkout whose HEAD is above it (round 1 of s26-prev, F1): HEAD's release would be
    v1.0.0, A's is still v0.9.0. The run's part 2 (S10) carries the previous release a scenario installed (`apk.previous`,
    as the runner records it), unless a row says part 1; the expected refs are written here by hand"""

    PARTS, part, run_dir = TestSmokeGateParts.PARTS, TestSmokeGateParts.part, TestSmokeGateParts.run_dir

    def setUp(self):
        super().setUp()
        _git(self.repo, 'tag', 'v0.9.0', self.b)
        _git(self.repo, 'tag', 'v1.0.0', self.a)
        _git(self.repo, 'commit', '--allow-empty', '-qm', 'c')
        self.assertEqual(self.a, _git(self.repo, 'rev-parse', 'HEAD^'))   # HEAD is C, A its parent

    def over(self, ref, commit, k=2):
        return self.part(k, apk__previous={'ref': ref, 'commit': commit, 'sha256': '9' * 64, 'version_name': ref})

    def test_the_default_passes_any_other_is_refused_naming_both(self):
        a9, b9, n = self.a[:9], self.b[:9], f'{self.a[:9]}-1-smoke'
        other = 'e' * 40
        cases = {   # name: (the second part, or a format-1 verdict; the tag v0.9.0 kept)
            'over v0.9.0': (self.over('v0.9.0', self.b), True),
            'over v0.9.0 named by its sha (PREVIOUS=<sha>)': (self.over(b9, self.b), True),
            'over another release (PREVIOUS=v0.8.0)': (self.over('v0.8.0', other), True),
            'over the gated commit itself (PREVIOUS=v1.0.0)': (self.over('v1.0.0', self.a), True),
            'a previous release of no form': (self.part(2, apk__previous='v0.9.0'), True),
            'over v0.9.0, the tag v0.9.0 deleted since': (self.over('v0.9.0', self.b), False),
        }
        got = {}
        for name, (second, keep) in cases.items():
            shutil.rmtree(self.runs)
            os.makedirs(self.runs)
            if not keep:
                _git(self.repo, 'tag', '-d', 'v0.9.0')
            self.run_dir(n, self.part(1), second)
            got[name] = self.gate(self.a)
            if not keep:
                _git(self.repo, 'tag', 'v0.9.0', self.b)
        ok = (0, [f'emulator: green smoke of {self.a} (S1-S2, S10): {self.runs}/{n}'])
        no = lambda why: (1, [self.refusal(self.a), f'  {n}: part-2: {why}'])
        self.assertEqual({
            'over v0.9.0': ok,
            'over v0.9.0 named by its sha (PREVIOUS=<sha>)': ok,
            'over another release (PREVIOUS=v0.8.0)': no(f'ran over the previous release v0.8.0 (eeeeeeeee), not over v0.9.0 '
                                                         f'({b9}), the release {a9} updates (PREVIOUS= is for a run of its own)'),
            'over the gated commit itself (PREVIOUS=v1.0.0)': no(f'ran over the previous release v1.0.0 ({a9}), not over '
                                                                 f'v0.9.0 ({b9}), the release {a9} updates (PREVIOUS= is for a '
                                                                 f'run of its own)'),
            'a previous release of no form': no('a previous release of no form (str)'),
            'over v0.9.0, the tag v0.9.0 deleted since': no(f'ran over the previous release v0.9.0 ({b9}), but no release '
                                                           f'tag v<a>.<b>.<c> is below {a9}'),
        }, got)

    def test_every_part_is_judged_not_only_the_last(self):
        """round 1 of s26-prev, F2: in life S26 is a part before the last (sessions.txt), the last carries no previous
        release; a part that ran over another release is refused wherever it stands, the default in a later part buys it
        nothing, and the default in part 1 passes as in part 2"""
        a9, b9, n = self.a[:9], self.b[:9], f'{self.a[:9]}-1-smoke'
        other = 'e' * 40
        rows = {   # name: (part 1, part 2)
            'part 1 over v0.8.0, part 2 over none': (self.over('v0.8.0', other, 1), self.part(2)),
            'part 1 over v0.8.0, part 2 over v0.9.0': (self.over('v0.8.0', other, 1), self.over('v0.9.0', self.b)),
            'part 1 over v0.9.0, part 2 over none': (self.over('v0.9.0', self.b, 1), self.part(2)),
        }
        got = {}
        for name, parts in rows.items():
            shutil.rmtree(self.runs)
            os.makedirs(self.runs)
            self.run_dir(n, *parts)
            got[name] = self.gate(self.a)
        refused = (1, [self.refusal(self.a), f'  {n}: part-1: ran over the previous release v0.8.0 (eeeeeeeee), not over '
                                             f'v0.9.0 ({b9}), the release {a9} updates (PREVIOUS= is for a run of its own)'])
        self.assertEqual({
            'part 1 over v0.8.0, part 2 over none': refused,
            'part 1 over v0.8.0, part 2 over v0.9.0': refused,
            'part 1 over v0.9.0, part 2 over none': (0, [f'emulator: green smoke of {self.a} (S1-S2, S10): {self.runs}/{n}']),
        }, got)

    def test_a_format_1_smoke_is_judged_the_same(self):
        """a run of before BR-553 (one verdict.json) that carries a previous release"""
        a9, b9 = self.a[:9], self.b[:9]
        v = self.part(1, ids=['S1', 'S2', 'S10'], format=1, smoke__parts=[['S1', 'S2', 'S10']])
        del v['smoke'], v['device']
        got = []
        for prev in ({'ref': 'v0.9.0', 'commit': self.b}, {'ref': 'v0.8.0', 'commit': 'e' * 40}):
            shutil.rmtree(self.runs)
            os.makedirs(os.path.join(self.runs, f'{a9}-1-smoke'))
            v['apk']['previous'] = prev
            with open(os.path.join(self.runs, f'{a9}-1-smoke', 'verdict.json'), 'w') as f:
                json.dump(v, f)
            got.append(self.gate(self.a))
        self.assertEqual([(0, [f'emulator: green smoke of {self.a} (S1-S2, S10): {self.runs}/{a9}-1-smoke']),
                          (1, [self.refusal(self.a), f'  {a9}-1-smoke: ran over the previous release v0.8.0 (eeeeeeeee), '
                                                     f'not over v0.9.0 ({b9}), the release {a9} updates (PREVIOUS= is for a '
                                                     f'run of its own)'])], got)


class _ShellDev:
    """a device whose shell records every command; `cat` answers the next of `files` (the last one again when they run out)"""

    def __init__(self, files):
        self.files, self.cmds, self.taps = list(files), [], []

    def shell(self, cmd, **kw):
        self.cmds.append(cmd)
        if cmd.startswith('cat'):
            return self.files.pop(0) if len(self.files) > 1 else self.files[0]
        return ''

    def tap(self, x, y):
        self.taps.append((x, y))


class TestDocsUiDumpOffSharedStorage(unittest.TestCase):
    """BR-667: the REAL places.uia_nodes and _tap_node over a recording shell and a hand clock (each sleep advances it)"""
    ROOTS = ('<?xml version="1.0"?><displays><node text="Downloads" resource-id="android:id/title" content-desc="" '
             'package="com.google.android.documentsui" bounds="[0,10][100,30]" /></displays>\n')

    def wait(self, files):
        ctx = types.SimpleNamespace(measure={}, dev=_ShellDev(files))
        clock = {'t': 0.0}
        with mock.patch.object(places.time, 'sleep', lambda s: clock.__setitem__('t', clock['t'] + s)), \
                mock.patch.object(places.time, 'time', lambda: clock['t']):
            try:
                places._tap_node(ctx, lambda n: n['text'] == 'Download', 'folder Download')
                out = 'tapped'
            except HarnessError as e:
                out = str(e)
        return out, ctx

    def test_the_dump_file_is_the_shells_own(self):
        _out, ctx = self.wait([self.ROOTS])
        self.assertEqual(['rm -f /data/local/tmp/uiaw.xml', 'timeout 30 uiautomator dump --windows /data/local/tmp/uiaw.xml',
                          'cat /data/local/tmp/uiaw.xml 2>/dev/null'], ctx.dev.cmds[:3])
        self.assertEqual([], [c for c in ctx.dev.cmds if '/sdcard' in c])

    def test_a_screen_never_read_is_not_a_screen_without_the_node(self):
        """every dump dead: a dead dump costs three tries of 1 s on the hand clock and 0.7 s lie between dumps, so the
        wait's bound passes during the third dead dump"""
        dead, ctx = self.wait([''])
        read, ctx2 = self.wait([self.ROOTS])
        self.assertEqual(('DocumentsUI: no folder Download within 10 s (uiautomator died on 3 dump(s) of the wait, three '
                          'tries each: the screen was not read)', 3, 9, 'DocumentsUI: no folder Download within 10 s', 0),
                         (dead, ctx.measure.get('uia_dump_dead'), ctx.measure.get('uia_dump_repeated'), read,
                          ctx2.measure.get('uia_dump_dead', 0)))


class TestTapUnderABar(unittest.TestCase):
    """expansion 1 (BR-578): the REAL restore.tap_named over hand trees and a hand clock. The geometry is the one recorded
    at S23's error (smoke 4c98a1479-20261220-090227 part 3, 02-s23-harness-error.tree.json): the dialog's Flickable
    [0, 64, 411, 714] (it ends at y 778), the acknowledgement [16, 765, 379, 60] (its centre at y 795), the button bar
    [0, 778, 411, 88]. The tap must never land at y 795."""

    @staticmethod
    def tree(ack_y, flick=(0.0, 64.0, 411.0, 714.0), name='closeFromStateAck', bar=True):
        its = [{'depth': 0, 'class': 'QQuickRootItem', 'name': 'ApplicationWindow', 'rect': [0.0, 0.0, 411.0, 866.0]},
               {'depth': 2, 'class': 'QQuickPopupItem', 'name': 'CloseChannelDialog', 'rect': [0.0, 0.0, 411.0, 866.0]},
               {'depth': 5, 'class': 'QQuickFlickable', 'name': '', 'rect': list(flick)},
               {'depth': 6, 'class': 'QQuickColumnLayout', 'name': '', 'rect': [16.0, 0.0, 379.0, 900.0]},
               {'depth': 8, 'class': 'M3CheckRow_QMLTYPE_81', 'name': name, 'rect': [16.0, ack_y, 379.0, 60.0]}]
        if bar:
            its.append({'depth': 5, 'class': 'TxDialogButtonBar_QMLTYPE_67', 'name': 'closeChannelBar',
                        'rect': [0.0, 778.0, 411.0, 88.0]})
        return its

    def tap(self, trees, name='closeFromStateAck'):
        seq, cmds, taps, clock = list(trees), [], [], {'t': 0.0}
        ctx = types.SimpleNamespace(
            tree=lambda: seq.pop(0) if len(seq) > 1 else seq[0],
            dev=types.SimpleNamespace(shell=lambda cmd, **kw: cmds.append(cmd) or ''),
            tap_item=lambda it: taps.append(restore.center(it)))
        with mock.patch.object(restore.time, 'sleep', lambda s: clock.__setitem__('t', clock['t'] + s)), \
                mock.patch.object(restore.time, 'time', lambda: clock['t']):
            try:
                restore.tap_named(ctx, name)
                return cmds, taps
            except HarnessError as e:
                return cmds, taps, str(e)

    def test_the_row_under_the_bar_is_scrolled_up_first(self):
        # after one swipe the row lies at y 705–765: its centre 735 is above the bar (778) less the margin (8)
        self.assertEqual((['input swipe 540 1500 540 900 400'], [(205.5, 735.0)]),
                         self.tap([self.tree(765.0), self.tree(705.0)]))

    def test_a_row_that_never_leaves_the_bar_fails_in_words(self):
        self.assertEqual((['input swipe 540 1500 540 900 400'], [],
                          'closeFromStateAck never came into the window (its centre at y 795, the area it can be tapped in '
                          'y 70–770)'), self.tap([self.tree(765.0)]))

    def test_a_page_whose_flickable_reaches_the_bottom_taps_as_before(self):
        """the restore page: its Flickable fills the page to the window's bottom, no bar — «Later» at y 790–850 (centre
        820, below the dialog's bar line but above the window's bottom less its margin) is tapped where it is"""
        page = self.tree(790.0, flick=(0.0, 64.0, 411.0, 802.0), name='channelBackupRestoreLater', bar=False)
        self.assertEqual(([], [(205.5, 820.0)]), self.tap([page], name='channelBackupRestoreLater'))


class TestSessions(unittest.TestCase):
    """BR-553 D1: sessions.txt and ONLY="""

    def here(self, tmp, files, lines):
        for n in files:
            _write(os.path.join(tmp, 'scenarios', f's{n}.py'), '')
        _write(os.path.join(tmp, 'sessions.txt'), '# a comment\n\n' + '\n'.join(lines) + '\n')
        return tmp

    def test_the_division(self):
        got = {}
        for name, files, lines in (('whole', (1, 2, 10), ['S1 S2', 'S10']), ('left out', (1, 2, 10), ['S1 S2']),
                                   ('twice', (1, 2), ['S1 S2', 'S2']), ('no file', (1,), ['S1 S3']),
                                   ('out of order', (1, 2, 10), ['S1 S10 S2']), ('no session', (1,), [])):
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    got[name] = emu.read_sessions(self.here(tmp, files, lines))
                except emu.Refused as e:
                    got[name] = str(e)
        self.assertEqual({'whole': [['S1', 'S2'], ['S10']], 'left out': 'sessions.txt: S10 stands in no session',
                          'twice': 'sessions.txt: S2 stands 2 times', 'no file': 'sessions.txt: S3 has no scenarios/s3.py',
                          'out of order': 'sessions.txt: «S1 S10 S2» is not in number order',
                          'no session': 'sessions.txt: S1 stands in no session'}, got)

    def test_only(self):
        parts = [['S1', 'S2'], ['S10']]
        got = {}
        for only in ('', 'S10,S1', 'S2 S2', ',', ' ', 'S3'):
            try:
                got[only] = emu.divide(parts, only)
            except emu.Refused as e:
                got[only] = str(e)
        self.assertEqual({'': parts, 'S10,S1': [['S1'], ['S10']], 'S2 S2': [['S2']], ',': "ONLY=',' names no scenario",
                          ' ': "ONLY=' ' names no scenario", 'S3': "unknown scenario 'S3' (known: S1 S2 S10)"}, got)


class TestHarnessMark(unittest.TestCase):
    """BR-553 D3 + F1, F3: `emu.py snapshot` on a throwaway repository: the mark is the commit whose harness directory the
    copy equals byte for byte — HEAD's, else REF's, else `<HEAD>-dirty`"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self._tmp.name, 'repo')
        self.dir = os.path.join(self.repo, 'contrib', 'platurum', 'emulator')
        _write(os.path.join(self.dir, 'a.py'), 'one\n')
        _write(os.path.join(self.dir, 'emutest', 'b.py'), 'b\n')
        _write(os.path.join(self.repo, '.gitignore'), '*.swp\n__pycache__/\n')
        _git(self.repo, 'init', '-q')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-qm', 'head')
        self.head = _git(self.repo, 'rev-parse', 'HEAD')
        # REF: a commit object of an edited harness, on no branch (as an implementer's `git commit-tree`)
        _write(os.path.join(self.dir, 'a.py'), 'two\n')
        _git(self.repo, 'add', '-A')
        self.ref = _git(self.repo, 'commit-tree', '-p', 'HEAD', '-m', 'ref', _git(self.repo, 'write-tree'))
        _git(self.repo, 'reset', '-q', '--hard', 'HEAD')
        self.n = 0

    def tearDown(self):
        self._tmp.cleanup()

    def snapshot(self, ref=None, repo=None):
        self.n += 1
        out = os.path.join(self._tmp.name, f'copy{self.n}')
        r = subprocess.run([sys.executable, '-I', '-B', os.path.join(EMU, 'emu.py'), 'snapshot', '--src', self.dir, '--repo',
                            repo or self.repo, '--ref', ref or self.ref, '--out', out], capture_output=True, text=True,
                           timeout=60)
        files = sorted(os.path.relpath(os.path.join(d, n), out) for d, _s, ns in os.walk(out) for n in ns)
        return r.returncode, r.stdout.strip(), files

    def test_the_mark(self):
        a, dirty = os.path.join(self.dir, 'a.py'), self.head + '-dirty'
        both = ['a.py', 'emutest/b.py']
        got = {'as HEAD': self.snapshot()}
        _write(a, 'two\n')
        got['as REF, not HEAD'] = self.snapshot()
        got['as REF, REF is HEAD'] = self.snapshot(ref=self.head)
        _write(a, 'three\n')
        got['as neither'] = self.snapshot()
        os.remove(a)
        got['a file gone'] = self.snapshot()
        _write(a, 'one\n')
        _write(os.path.join(self.dir, 'emutest', '__pycache__', 'b.cpython-311.pyc'), 'x')
        _write(os.path.join(self.dir, 'c.pyc'), 'x')
        got['compiled files'] = self.snapshot()
        _write(os.path.join(self.dir, 'a.py.swp'), 'x')
        got['a file git ignores'] = self.snapshot()
        os.remove(os.path.join(self.dir, 'a.py.swp'))
        _write(os.path.join(self.dir, 'new.py'), 'x')
        got['a file git does not know'] = self.snapshot()
        os.remove(os.path.join(self.dir, 'new.py'))
        os.symlink('a.py', os.path.join(self.dir, 'l.py'))
        got['a symlink'] = self.snapshot()
        os.remove(os.path.join(self.dir, 'l.py'))
        # review A Ф1: a link to a DIRECTORY out of the tree — the copy keeps the link, and code beyond the commit would run
        _write(os.path.join(self._tmp.name, 'outside', 'traceback.py'), 'print("CANARY")\n')
        os.symlink(os.path.join(self._tmp.name, 'outside'), os.path.join(self.dir, 'emutest', 'tb'))
        got['a link to a directory out of the tree'] = self.snapshot()
        os.remove(os.path.join(self.dir, 'emutest', 'tb'))
        _write(os.path.join(self._tmp.name, 'elsewhere.py'), 'one\n')      # the committed bytes, but not the committed file
        os.remove(a)
        os.symlink(os.path.join(self._tmp.name, 'elsewhere.py'), a)
        got['a file replaced by a link to its own bytes'] = self.snapshot()
        os.remove(a)
        _write(a, 'one\n')
        got['git does not answer'] = self.snapshot(repo=self._tmp.name)[:2]
        self.assertEqual({'as HEAD': (0, self.head, both), 'as REF, not HEAD': (0, self.ref, both),
                          'as REF, REF is HEAD': (0, dirty, both), 'as neither': (0, dirty, both),
                          'a file gone': (0, dirty, ['emutest/b.py']), 'compiled files': (0, self.head, both),
                          'a file git ignores': (0, dirty, ['a.py', 'a.py.swp', 'emutest/b.py']),
                          'a file git does not know': (0, dirty, ['a.py', 'emutest/b.py', 'new.py']),
                          'a symlink': (0, dirty, ['a.py', 'emutest/b.py', 'l.py']),
                          'a link to a directory out of the tree': (0, dirty, both),
                          'a file replaced by a link to its own bytes': (0, dirty, both), 'git does not answer': (2, '')}, got)


# a stand-in run.sh: turn <n> of part <k> does what $CELL/plan/<k>.<n> says — `<exit code> [nostart] [edit] [hang] [mute]`
_FAKE_RUN = r"""#!/usr/bin/env bash
set -u
RUN=$1; W=$2; EVID=$4
k=${RUN%-*}; k=${k##*-p}
n=1; while [ -e "$CELL/turn.$k.$n" ]; do n=$((n + 1)); done; : > "$CELL/turn.$k.$n"
read -r RC HOW < "$CELL/plan/$k.$n"
echo "part $k turn $n VERSION-ONE $(ls "$W" | tr '\n' ' ')" >> "$CELL/log"
case "$HOW" in *edit*) sed -i 's/VERSION-ONE/VERSION-TWO/' "$TREE/run.sh" ;; esac
case "$HOW" in *nostart*) exit "$RC" ;; esac
date +%s > "$EVID/started"; echo 60 > "$EVID/session-seconds.txt"
case "$HOW" in *mute*) rm -rf "$W"; exit "$RC" ;; esac      # no verdict, whatever the exit code says
case "$HOW" in *hang*) trap 'echo "part $k got TERM" >> "$CELL/log"; sleep 1; rm -rf "$W"; echo "part $k ended" >> "$CELL/log"; exit 130' TERM
    echo "part $k hangs" >> "$CELL/log"; for _ in $(seq 300); do sleep 0.1; done ;; esac
python3 -I - "$W/run.json" "$EVID" "$RC" <<'EOF'
import json, sys
r = json.load(open(sys.argv[1])); rc = int(sys.argv[3])
st = 'green' if rc == 0 else 'red'
json.dump({'format': 2, 'target': 'smoke', 'run': 'x', 'ref': r['ref'], 'apk': {'path': 'x', 'sha256': 'a'},
           'images': {'e': 'x'}, 'device': {'sdk': '34'}, 'errors': [], 'smoke': r['smoke'],
           'harness': {'emutest': 'x', 'testkit': 'x', 'allowlist': 'x', 'stand': 'x', 'scenario_files': {},
                       'fault_files': {}, 'commit': r['harness_commit']},
           'scenarios': [{'id': s, 'status': st, 'checks': [{'id': 'c', 'status': st, 'diagnostic': False}]}
                         for s in r['scenarios']], 'result': st, 'exit': rc}, open(sys.argv[2] + '/verdict.json', 'w'))
open(sys.argv[2] + '/verdict.txt', 'w').write('part %d %s\n' % (r['smoke']['part'], st))
EOF
rm -rf "$W"
exit "$RC"
"""


class TestEntryParts(unittest.TestCase):
    """BR-553 D2–D4 + F2, F4: the REAL entry.sh, emu.py and emutest of this tree in a throwaway repository (the pinned tag's
    commit in entry.sh replaced by the repository's own: the tag is not there); stand-ins: the queue (scripts/test-lock
    runs its command), heavy-lock.sh, docker (answers the pinned ids) and run.sh (_FAKE_RUN, scripted per turn)."""

    maxDiff = None

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        t = self.tmp = self._tmp.name
        self.repo = os.path.join(t, 'repo')
        self.emu = os.path.join(self.repo, 'contrib', 'platurum', 'emulator')
        for n in ('emu.py', 'images.env', 'allowlist.txt', 'stand.sh'):
            os.makedirs(self.emu, exist_ok=True)
            shutil.copy(os.path.join(EMU, n), self.emu)
        shutil.copytree(os.path.join(EMU, 'emutest'), os.path.join(self.emu, 'emutest'),
                        ignore=shutil.ignore_patterns('__pycache__'))
        for n in (1, 2):
            _write(os.path.join(self.emu, 'scenarios', f's{n}.py'), 'FAULTS = {}\nSTIMULI = ()\n')
        _write(os.path.join(self.emu, 'sessions.txt'), 'S1\nS2\n')
        _write(os.path.join(self.emu, 'run.sh'), _FAKE_RUN)
        _write(os.path.join(self.repo, 'scripts', 'test-lock'), '#!/bin/bash\nexec "$@"\n')
        os.chmod(os.path.join(self.repo, 'scripts', 'test-lock'), 0o755)
        _write(os.path.join(self.repo, 'contrib', 'platurum', 'tests', 'heavy-lock.sh'), 'exit 0\n')
        _write(os.path.join(self.repo, 'electrum', 'x.py'), 'x\n')
        _write(os.path.join(self.repo, '.gitignore'), '.apk-build/\n')
        _git(self.repo, 'init', '-q')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-qm', 'good')
        good = _git(self.repo, 'rev-parse', 'HEAD')
        with open(os.path.join(EMU, 'entry.sh'), encoding='utf-8') as f:
            text, n = re.subn(r'(?m)^GOOD=[0-9a-f]{40}$', f'GOOD={good}', f.read())
        self.assertEqual(1, n)
        _write(os.path.join(self.emu, 'entry.sh'), text)
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-qm', 'head')
        self.head = _git(self.repo, 'rev-parse', 'HEAD')
        _write(os.path.join(t, 'bin', 'docker'), '#!/bin/bash\necho "${!#}"\n')
        os.chmod(os.path.join(t, 'bin', 'docker'), 0o755)
        self.shm = os.path.join(t, 'shm')
        os.makedirs(self.shm)

    def tearDown(self):
        self._tmp.cleanup()

    def entry(self, plan, only='', signal_at=None, target='smoke', taken=None, stamp=None):
        """{part.turn: what run.sh does} → (exit code, the log of run.sh, what is left in the work dirs' place, the run's
        dir, the output). taken: the name of an evidence dir that exists before the run (holding the file `mine`); stamp:
        what `date '+%Y%m%d-%H%M%S'` answers (the stand-in date of the cell that wants it)"""
        cell = os.path.join(self.tmp, 'cell')
        shutil.rmtree(cell, ignore_errors=True)
        shutil.rmtree(os.path.join(self.repo, '.apk-build'), ignore_errors=True)
        if taken:
            _write(os.path.join(self.repo, '.apk-build', 'emulator-runs', taken, 'mine'), 'the other run\n')
        for k, what in plan.items():
            _write(os.path.join(cell, 'plan', k), what + '\n')
        log = os.path.join(cell, 'log')
        _write(log, '')
        env = {**os.environ, 'PATH': os.path.join(self.tmp, 'bin') + os.pathsep + os.environ['PATH'], 'CELL': cell,
               'TREE': self.emu, 'PEMU_SHM': self.shm, 'GIT_CONFIG_GLOBAL': os.devnull, **({'FAKE_STAMP': stamp} if stamp else {})}
        p = subprocess.Popen(['bash', os.path.join(self.emu, 'entry.sh'), target, 'HEAD', only], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, env=env)
        if signal_at:
            t0 = time.time()
            while signal_at not in open(log).read() and time.time() - t0 < 60:
                time.sleep(0.1)
            p.send_signal(signal.SIGTERM)
        out = p.communicate(timeout=90)[0]
        runs = os.path.join(self.repo, '.apk-build', 'emulator-runs')
        dirs = os.listdir(runs) if os.path.isdir(runs) else []
        return (p.returncode, [l.split(' ref')[0] for l in open(log).read().splitlines()],
                sorted(os.listdir(self.shm)), os.path.join(runs, dirs[0]) if dirs else None, out)

    def test_the_exit_code_and_which_parts_run(self):
        one, two = 'part 1 turn {} VERSION-ONE faults good', 'part 2 turn {} VERSION-ONE faults good'
        rows = {
            'both green': ({'1.1': '0', '2.1': '0'}, (0, [one.format(1), two.format(1)])),
            'the first red, the last green': ({'1.1': '1', '2.1': '0'}, (1, [one.format(1), two.format(1)])),
            'red, then an error': ({'1.1': '1', '2.1': '3'}, (3, [one.format(1), two.format(1)])),
            'the 45-minute bound, then green': ({'1.1': '124', '2.1': '0'}, (124, [one.format(1), two.format(1)])),
            'the first cancelled': ({'1.1': '143'}, (143, [one.format(1)])),
            'the first interrupted': ({'1.1': '130'}, (130, [one.format(1)])),
            'refused twice before its session, then green': (
                {'1.1': '75 nostart', '1.2': '75 nostart', '1.3': '0', '2.1': '0'},
                (0, [one.format(1), one.format(2), one.format(3), two.format(1)])),
            'refused three times': ({f'1.{n}': '75 nostart' for n in (1, 2, 3)},
                                    (75, [one.format(1), one.format(2), one.format(3)])),
            'exit 75 of a session that began': ({'1.1': '75', '2.1': '0'}, (75, [one.format(1), two.format(1)])),
            'no APK': ({'1.1': '2 nostart'}, (2, [one.format(1)])),
            'exit 0 without a verdict': ({'1.1': '0', '2.1': '0 mute'}, (1, [one.format(1), two.format(1)])),
        }
        got = {}
        for name, (plan, _w) in rows.items():
            rc, log, left, _d, _o = self.entry(plan)
            got[name] = (rc, log) if not left else f'left behind: {left}'
        self.assertEqual({k: w for k, (_p, w) in rows.items()}, got)

    def test_what_runs_is_the_copy_of_the_start(self):
        rc, log, _l, d, _o = self.entry({'1.1': '0 edit', '2.1': '0'})
        with open(os.path.join(self.emu, 'run.sh')) as f:
            edited = 'part $k turn $n VERSION-TWO' in f.read()
        vs = [json.load(open(os.path.join(d, f'part-{k}', 'verdict.json'))) for k in (1, 2)]
        self.assertEqual((0, True, ['VERSION-ONE', 'VERSION-ONE'], [self.head] * 2),
                         (rc, edited, [l.split()[4] for l in log], [v['harness']['commit'] for v in vs]))
        self.assertEqual([(1, [['S1'], ['S2']], False), (2, [['S1'], ['S2']], False)],
                         [(v['smoke']['part'], v['smoke']['parts'], v['smoke']['only']) for v in vs])
        self.assertEqual(1, len({v['smoke']['run'] for v in vs}))
        gate = emu.smoke_gate(os.path.dirname(d), self.head, ['S1', 'S2'])
        self.assertEqual(([os.path.basename(d)], []), gate)
        rc, _log, _l, d, _o = self.entry({'1.1': '0', '2.1': '0'})        # the edited tree, started anew
        v = json.load(open(os.path.join(d, 'part-1', 'verdict.json')))
        self.assertEqual((0, self.head + '-dirty'), (rc, v['harness']['commit']))

    def test_only(self):
        rc, log, _l, d, _o = self.entry({'1.1': '0'}, only='S2')
        v = json.load(open(os.path.join(d, 'part-1', 'verdict.json')))
        self.assertEqual((0, 1, [['S2']], True), (rc, len(log), v['smoke']['parts'], v['smoke']['only']))
        self.assertEqual([(2, [], [], None)] * 2, [self.entry({}, only=o)[:4] for o in (',', ' ')])

    def test_a_signal_to_the_entry_reaches_the_run_and_is_waited_for(self):
        rc, log, left, d, _o = self.entry({'1.1': '0 hang', '2.1': '0'}, signal_at='part 1 hangs')
        self.assertEqual((143, ['part 1 hangs', 'part 1 got TERM', 'part 1 ended'], [], ['part-1', 'part-2']),
                         (rc, log[1:], left, sorted(n for n in os.listdir(d) if n.startswith('part-'))))

    def test_a_run_of_the_same_second_is_refused_before_any_queue(self):
        """fix round 1, review A Ф3: the evidence dir's name holds the second, not the pid. A smoke of the commit whose
        dir of that second exists (another run began then; here a stand-in `date` answers one second) is refused, exit 2,
        before any queue: no part ran, nothing is left in /dev/shm, the other run's dir holds what it held. With the dir
        free the run of that second writes its parts there, under the name the gate and `make verdict` read as before"""
        _write(os.path.join(self.tmp, 'bin', 'date'),
               '#!/bin/bash\n[ "$*" != \'+%Y%m%d-%H%M%S\' ] || [ -z "${FAKE_STAMP:-}" ] || exec echo "$FAKE_STAMP"\n'
               'PATH=${PATH#*:} exec date "$@"\n')
        os.chmod(os.path.join(self.tmp, 'bin', 'date'), 0o755)
        name = f'{self.head[:9]}-20261212-120000-smoke'
        rc, log, left, d, out = self.entry({'1.1': '0', '2.1': '0'}, taken=name, stamp='20261212-120000')
        self.assertEqual((2, [], [], name, ['mine'],
                          [f'emulator: REFUSED: the evidence dir {d} is taken: another smoke of this commit began in the '
                           'same second; start again']),
                         (rc, log, left, os.path.basename(d), sorted(os.listdir(d)),
                          [l for l in out.splitlines() if 'REFUSED' in l]))
        rc, log, left, d, _o = self.entry({'1.1': '0', '2.1': '0'}, stamp='20261212-120000')
        self.assertEqual((0, 2, [], name, ['part-1', 'part-2'], ([name], [])),
                         (rc, len(log), left, os.path.basename(d), sorted(n for n in os.listdir(d) if n.startswith('part-')),
                          emu.smoke_gate(os.path.dirname(d), self.head, ['S1', 'S2'])))


class TestPackagedPathLinter(unittest.TestCase):
    """linter: reads contrib/android/buildozer_qml.spec as text"""

    def test_n1_the_probe_lives_where_no_build_packs(self):
        import configparser
        c = configparser.ConfigParser(allow_no_value=True)
        c.read(os.path.join(ROOT, 'contrib', 'android', 'buildozer_qml.spec'), encoding='utf-8')
        excluded = [d.strip() for d in c.get('app', 'source.exclude_dirs').replace('\n', ',').split(',') if d.strip()]
        self.assertIn('contrib', excluded)
        self.assertFalse(os.path.exists(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'testkit')))
        self.assertTrue(os.path.isfile(os.path.join(EMU, 'testkit', '__init__.py')))


class TestNoHostAdbLinter(unittest.TestCase):
    """linter: reads the harness's host scripts as text (N3); plus one behaviour: the runner refuses outside a container"""

    def test_n3_the_host_scripts_never_call_adb(self):
        def code(text):   # comment lines are not calls
            return '\n'.join(l for l in text.split('\n') if not l.lstrip().startswith('#'))

        hits = {}
        for name in ('entry.sh', 'run.sh', 'stand.sh', 'clean.sh', 'Makefile'):
            with open(os.path.join(EMU, name), encoding='utf-8') as f:
                hits[name] = len(re.findall(r'(?<![\w/.-])adb\s', code(f.read())))
        with open(os.path.join(EMU, 'session.sh'), encoding='utf-8') as f:
            text = code(f.read())
        inside = re.search(r"docker exec \"\$EMU\" bash -c '(.*?)\n'", text, re.S).group(1)
        hits['session.sh outside its docker exec'] = len(re.findall(r'(?<![\w/.-])adb\s', text.replace(inside, '')))
        self.assertEqual({k: 0 for k in hits}, hits)

    def test_n3_the_device_layer_refuses_outside_a_container(self):
        from emutest import device
        with mock.patch('os.path.exists', side_effect=lambda p: False if p == '/.dockerenv' else os.path.lexists(p)):
            with self.assertRaises(device.HarnessError):
                device.Device(tempfile.gettempdir(), '/nonexistent')


class TestMarkerLiteralLinter(unittest.TestCase):
    """linter: reads the probe's files and the product tree as text (N5)"""

    def test_n5_no_marker_literal_in_the_probe_or_the_product(self):
        hits = []
        for base in (os.path.join(EMU, 'testkit'), os.path.join(ROOT, 'electrum')):
            for dirpath, _dirs, files in os.walk(base):
                for n in files:
                    if n.endswith(('.py', '.qml')):
                        with open(os.path.join(dirpath, n), encoding='utf-8', errors='replace') as f:
                            if MARK in f.read():
                                hits.append(os.path.relpath(os.path.join(dirpath, n), ROOT))
        self.assertEqual([], hits)


class TestReleaseTagBuildsThroughTheBuilderLinter(unittest.TestCase):
    """linter: reads contrib/platurum/release/release-tag.sh as text"""

    def test_release_tag_never_builds_by_itself(self):
        with open(os.path.join(ROOT, 'contrib', 'platurum', 'release', 'release-tag.sh'), encoding='utf-8') as f:
            text = f.read()
        self.assertEqual((0, 1), (len(re.findall(r'contrib/android/build\.sh|make_apk\.sh', text)),
                                  len(re.findall(r'^BUILDER="\$REPO/contrib/platurum/build-release-apk\.sh"$', text, re.M))))


class TestFaultFilesLinter(unittest.TestCase):
    """linter: reads the product files the faults name as text"""

    def test_every_fault_loads_and_its_anchor_is_unique_in_the_tree(self):
        got = {}
        for n in sorted(os.listdir(os.path.join(EMU, 'faults'))):
            f = faults.load(os.path.join(EMU, 'faults', n))
            if f['layer'] == 'harness':
                got[f['id']] = 'harness'
                continue
            with open(os.path.join(ROOT, f['target']), encoding='utf-8') as fh:
                got[f['id']] = fh.read().count(f['old'])
        self.assertEqual({'s1-balance-div10': 1, 's2-nav-noop': 1, 's3-stim-qml': 1, 's3-stim-py': 1,
                          's3-blind-death': 'harness', 's3-blind-qml': 'harness', 's3-blind-py': 'harness',
                          's4-br53': 1, 's4-keys-rotated': 'harness',
                          's5-history-no-refresh': 1, 's6-finalizer-half': 1, 's7-dopay-noop': 1,
                          's7-close-app-left': 'harness',
                          's8-no-hold-on-create': 1, 's9-no-bg-notify': 1,
                          's10-no-persist': 1, 's10-backup-key-xpub': 1, 's11-gate-no-hold': 1, 's12-no-penalty': 1,
                          's12-no-notify': 1, 's13-buttons-unlocked': 1, 's14-failed-place-written': 1, 's15-no-sends': 1,
                          's16-scan-skips-marked': 1, 's16-restart-cancel-sends': 1, 's14-timeout-sends': 1,
                          's17-first-states': 1, 's17-away-no-round': 1, 's18-no-persist': 1, 's19-no-allowance': 1,
                          's20-says-saved': 1, 's21-no-pending': 1, 's21-later-keeps': 1, 's22-no-justice': 1,
                          's23-old-ctn': 1, 's23-ack-free': 1,
                          's24-no-conversion': 1, 's24-fraction-as-sat': 1,   # BR-618 (track amount-btc)
                          's25-no-offer-page': 1, 's25-bip21-amount-sign': 1, 's25-outcome-silent': 1,
                          's25-total-plus-sat': 1,   # BR-632 (track emu-offer)
                          's25-snackbar-on-page': 1,   # BR-656 (track pay-notice)
                          's26-fresh-install': 'harness', 's26-history-empty': 1, 's26-channels-lost': 1,
                          's26-requests-dropped': 1, 's26-place-forgotten': 1, 's26-balance-zero': 1,   # BR-644
                          's27-no-leave-writer': 1, 's27-no-write': 1, 's27-no-left-signal': 1, 's27-no-send-label': 1,
                          's27-no-carry': 1,   # BR-654 + BR-657 (track labels)
                          's6-no-green-line': 1, 's6-payment-sent-back': 1, 's6-notice-not-held': 1,
                          's27-no-page-label': 1,   # BR-665 + BR-669 (track send-outcome)
                          's27-no-saved-label': 1, 's27-no-saved-field': 1,   # BR-673 (track label-saved)
                          's28-chain-by-build': 1, 's28-reader-throws': 1, 's28-back-closes': 1, 's28-tap-closes': 1,
                          's28-told-once': 1, 's28-app-connects': 1, 's28-job-connects': 1, 's28-copy-emptied': 1,
                          's28-wizard-over-wallet': 1, 's28-balance-zero': 1, 's28-channels-closed': 1,   # BR-704
                          's28-rates-asked': 1, 's28-job-cancelled': 1, 's28-job-not-back': 1,   # BR-711
                          's29-stand-ca': 'harness', 's29-text-lost': 1, 's29-early-outcome': 1, 's29-page-replaced': 1,
                          's29-outcome-silent': 1, 's29-reply-lost': 1, 's29-snackbar-too': 1, 's29-amount-lost': 1,
                          's29-comment-lost': 1, 's29-asks-plus-sat': 1, 's29-label-lost': 1, 's29-refusal-silent': 1,
                          's29-invoice-trusted': 1,   # BR-679 (track emu-lnurl)
                          's29-done-elsewhere': 1, 's29-notice-over-button': 1,   # BR-717
                          's30-force-instead': 1, 's31-mark-not-read': 1, 's31-stale-as-clean': 1,
                          's31-no-sweep': 1,        # BR-749 (track emu-away)
                          's32-window-skipped': 1, 's32-no-sweep': 1, 's33-nobody-asked': 1, 's33-no-sweep': 1,   # BR-732
                          's34-button-on': 1, 's34-full-button-on': 1, 's34-cancel-keeps-file': 1,
                          's34-window-slot': 1,     # BR-747 (track emu-sharelog)
                          's34-shares-downloads': 1, 's34-copy-gone-early': 1, 's34-piece-in-view': 1,   # BR-767, BR-743
                          's35-no-hold': 1,         # BR-738 (track emu-away)
                          's36-quit-hands-out-nothing': 1,   # BR-819 (track emu-daily)
                          's37-page-stays': 1, 's37-home-stale': 1, 's38-empty-is-one': 1, 's38-amount-kept': 1,
                          's38-one-sat-more': 1, 's39-error-silent': 1, 's39-press-lost': 1, 's39-old-text-again': 1,
                          's40-channel-forgotten': 1,   # BR-820
                          's41-success-though-refused': 1, 's41-back-closes': 1, 's41-never-again': 1, 's41-sent-after-cancel': 1,
                          's41-receive-without-server-fee': 1, 's41-claim-fee-too-low': 1,   # BR-871 (track emu-swap)
                          }, got)


class _LogDev:
    """a device whose app writes log files: {name: bytes}; pids are no part of it"""

    def __init__(self, files):
        self.files, self.stopped_pids = dict(files), set()

    def app_log_sizes(self):
        return {n: len(b) for n, b in self.files.items()}

    def get(self, name):
        return self.files.get(name)

    def app_log_since(self, sizes):
        from emutest.device import Device
        return Device.app_log_since(self, sizes)

    def logcat_offset(self):
        return 0

    def logcat_since(self, off):
        return []


class TestEveryProcessOfAScenario(unittest.TestCase):
    """BR-553 D7: run_scenario judges the log of every process the app had during the scenario — here three, the error in
    the MIDDLE one (S16's `channel gate: the end of a held opening`), one of them with a pid used before"""

    ERR = ('20261211T040623.663057Z |    ERROR | gui.qml.qechannelgate | channel gate: the end of a held opening after a '
           'restart')

    def run_it(self, files, during, options=None):
        runner = _runner()
        c = runner.Ctx.__new__(runner.Ctx)
        c.dev, c.options, c.allowlist_lines, c.last_teardown = _LogDev(files), dict(options or {}), [], None
        scen = types.SimpleNamespace(run=lambda ctx: ctx.dev.files.update(during) or [])
        return c.run_scenario(scen)

    def test_the_middle_process(self):
        ok = '20261211T040600.000000Z |     INFO | x | fine\n'
        old = {'logs/a_1_100.log': (ok + self.ERR + '\n').encode()}          # an error of before the scenario: not its own
        during = {'logs/a_1_100.log': old['logs/a_1_100.log'] + ok.encode(),
                  'logs/a_2_200.log': (ok + self.ERR + '\n' + ok).encode(), 'logs/a_3_100.log': ok.encode()}
        quiet = {**during, 'logs/a_2_200.log': ok.encode()}
        # a line not finished when the scenario began is read whole
        half = {'logs/a_1_100.log': self.ERR[:30].encode()}
        got = {'error in the middle process': self.run_it(old, during), 'none': self.run_it(old, quiet),
               'a line under way at the start': self.run_it(half, {'logs/a_1_100.log': (self.ERR + '\n').encode()})}
        self.assertEqual({'error in the middle process': [{'kind': 'error', 'line': self.ERR}], 'none': [],
                          'a line under way at the start': [{'kind': 'error', 'line': self.ERR}]},
                         {k: v['detectors'] for k, v in got.items()})

    def test_expect_log_passes_over_its_lines_only(self):
        """D10: s19-no-allowance's own expressions over the lines electrum/util.py log_exceptions writes for the refusal of
        electrum/lnpeer.py (the form recorded on the device by track incoming-channels, 18.11)"""
        head = '20261211T040623.663057Z |    ERROR | lnpeer.Peer.[LNWallet, x] | '
        refusal = [head + "Exception in main_loop: Exception('not accepting channels')",
                   'Traceback (most recent call last):', '  File "electrum/lnpeer.py", line 1574, in _on_open_channel',
                   'Exception: not accepting channels']
        other = [head + "Exception in main_loop: Exception('not accepting channels, really')",
                 'Traceback (most recent call last):', 'ValueError: x']
        exp = faults.load(os.path.join(EMU, 'faults', 's19-no-allowance.json'))['expect_log']
        rows = {'the refusal': refusal, 'the refusal and another error': refusal + other}
        got = {k: self.run_it({}, {'l': '\n'.join(v).encode()}, {'expect_log': exp}) for k, v in rows.items()}
        bare = self.run_it({}, {'l': '\n'.join(refusal).encode()})
        self.assertEqual({'the refusal': ([], 2), 'the refusal and another error': (['error', 'traceback'], 2)},
                         {k: ([h['kind'] for h in v['detectors']], v['expected_log_lines']) for k, v in got.items()})
        self.assertEqual((['error', 'traceback'], False),
                         ([h['kind'] for h in bare['detectors']], 'expected_log_lines' in bare))


class TestExpectLog(unittest.TestCase):
    """BR-553 D10, F6: the field reaches the runner, for the run under its fault alone"""

    BASE = {'id': 'f', 'layer': 'qml', 'scenario': 'S1', 'check': 'c', 'br': 'b', 'why': 'w', 'target': 'x.qml', 'old': 'a',
            'new': f'b /* {MARK} f */'}

    def test_the_form_and_the_index(self):
        got = {}
        with tempfile.TemporaryDirectory() as tmp:
            for name, v in (('none', None), ('good', ['x$']), ('not a list', 'x$'), ('open at its end', ['x']),
                            ('only the end', ['$']), ('no expression', ['(x$'])):
                _write(os.path.join(tmp, 'f.json'), json.dumps({**self.BASE, **({} if v is None else {'expect_log': v})}))
                try:
                    f = faults.load(os.path.join(tmp, 'f.json'))
                    with mock.patch.object(faults, 'git_show', lambda *a: b'a'):
                        got[name] = faults.prepare('r', 'h', [f], os.path.join(tmp, 'o'))['f'].get('expect_log')
                except faults.FaultError:
                    got[name] = 'refused'
        self.assertEqual({'none': None, 'good': ['x$'], 'not a list': 'refused', 'open at its end': 'refused',
                          'only the end': 'refused', 'no expression': 'refused'}, got)

    def test_only_the_run_under_the_fault_sees_it(self):
        runner = _runner()
        j = TestProofJudge()
        ctx = _JudgeCtx([j.green(), {**j.red(), 'expected_log_lines': 2}, j.green()])
        ctx.faults['f']['expect_log'] = ['x$']
        with mock.patch.object(runner, 'load_scenario', lambda _sid: j.scen()):
            _s, proofs = runner.prove(ctx, 'S1')
        self.assertEqual(([{}, {'expect_log': ['x$']}, {}], 'proven', 2),
                         (ctx.seen, proofs[0]['status'], proofs[0]['expected_log_lines']))


# --- review round 1 ---------------------------------------------------------------------------------------------------

def _runner():
    from emutest import runner
    return runner


class _JudgeCtx:
    """a scripted context for runner.prove()/smoke(): each run_scenario call returns the next prepared result"""

    def __init__(self, runs, layer='qml', overlaid_error=False, sha_ok=True):
        self.runs = list(runs)
        self.calls = 0
        target = 'electrum/a.qml' if layer == 'qml' else 'electrum/a.py'
        self.faults = {'f': {'layer': layer, 'target': target, 'harness': {'typing': 'rotated'}}}
        self.options = {}
        self.seen = []                          # the options of each run_scenario call
        self.work = '/nonexistent'              # BR-462 E11: no fault-only.txt — every fault of the scenario runs
        self.overlaid_error = overlaid_error
        self.sha_ok = sha_ok

    def run_scenario(self, scen):
        self.calls += 1
        self.seen.append(dict(self.options))
        out = self.runs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    last_teardown = None

    def save_evidence(self, name):
        return name

    def overlay(self, fid):
        pass

    def revert(self, fid):
        pass

    def boot(self, py_targets=()):
        pass

    def check_overlaid(self, fids):
        if self.overlaid_error:
            from emutest.device import HarnessError
            raise HarnessError('fault f not loaded')
        return {}

    def check_reverted(self, fids):
        return self.sha_ok, {}


class TestProofJudge(unittest.TestCase):
    """behaviour (R2, R6): the real runner.prove() and smoke() over scripted scenario results (acceptance 2; D4)"""

    NAMED = 'x.named'
    DET = [{'kind': 'fatal_signal', 'line': 'Fatal signal 6'}]

    def scen(self, **kw):
        return types.SimpleNamespace(TITLE='t', FAULTS={'f': self.NAMED}, BOOTS=False, DETECTORS=True, **kw)

    def green(self):
        return {'checks': [_runner().Check(self.NAMED, True)], 'detectors': []}

    def red(self, kind='assert', detectors=()):
        return {'checks': [_runner().Check(self.NAMED, False, 'm', kind=kind)], 'detectors': list(detectors)}

    def prove(self, runs, sid='S1', **kw):
        runner = _runner()
        ctx = _JudgeCtx(runs, **kw)
        with mock.patch.object(runner, 'load_scenario', lambda _sid: self.scen()):
            scens, proofs = runner.prove(ctx, sid)
        return proofs[0]['status'], verdict.overall(scens, proofs, [])[1]

    def smoke(self, runs, **kw):
        runner = _runner()
        ctx = _JudgeCtx(runs)
        with mock.patch.object(runner, 'load_scenario', lambda _sid: self.scen(**kw)):
            out, _ = runner.smoke(ctx, ['S1'])
        return out[0], ctx.calls

    def test_r2_only_an_assertion_red_with_the_revert_proven_is_a_proof(self):
        g, r, det = self.green, self.red, self.DET
        rows = {
            'P1 assertion red, sha ok, green after': (dict(runs=[g(), r(), g()]), ('proven', 0)),
            'P2 timeout red': (dict(runs=[g(), r('timeout'), g()]), ('not proven', 1)),
            'P3 missing-element red': (dict(runs=[g(), r('missing'), g()]), ('not proven', 1)),
            'P4 detector-only red, the named check green': (
                dict(runs=[g(), {'checks': [_runner().Check(self.NAMED, True)], 'detectors': det}, g()]), ('survivor', 1)),
            'P5 assertion red + a detector hit, not S3': (dict(runs=[g(), r(detectors=det), g()]), ('not proven', 1)),
            'P6 assertion red + a detector hit, S3': (dict(runs=[g(), r(detectors=det), g()], sid='S3'), ('proven', 0)),
            'P7 the revert restored other bytes': (dict(runs=[g(), r(), g()], sha_ok=False), ('not proven', 1)),
            'P8 red again after the revert': (dict(runs=[g(), r(), r()]), ('not proven', 1)),
            'P9 the fault was not loaded': (dict(runs=[g(), r(), g()], overlaid_error=True), ('error', 3)),
            'P10 the named check absent': (dict(runs=[g(), {'checks': [], 'detectors': []}, g()]), ('not proven', 1)),
        }
        got = {label: self.prove(**kw) for label, (kw, _w) in rows.items()}
        self.assertEqual({label: w for label, (_kw, w) in rows.items()}, got)

    def test_r6_smoke_retries_an_assertion_red_once_and_nothing_else(self):
        g, r, det = self.green, self.red, self.DET
        rows = {
            'D4a a detector hit, then green': ([r(detectors=det), g()], ('red', 1, False)),
            'D4b an assertion red, then green': ([r(), g()], ('green', 2, True)),
            'D4c a missing element, then green': ([r('missing'), g()], ('red', 1, False)),
            'D4d a timeout, then green': ([r('timeout'), g()], ('red', 1, False)),
        }
        got = {}
        for label, (runs, _w) in rows.items():
            entry, calls = self.smoke(runs)
            got[label] = (entry['status'], calls, bool(entry.get('retried')))
        self.assertEqual({label: w for label, (_r, w) in rows.items()}, got)

    def test_a_check_named_in_no_retry_is_red_at_once(self):
        """BR-711: one red «no connection» is the defect; a second try that saw none does not make it green"""
        got = {}
        for label, names in {'named': (self.NAMED,), 'another one named': ('x.other',)}.items():
            entry, calls = self.smoke([self.red(), self.green()], NO_RETRY=names)
            got[label] = (entry['status'], calls, bool(entry.get('retried')))
        self.assertEqual({'named': ('red', 1, False), 'another one named': ('green', 2, True)}, got)

    def test_a_red_found_before_a_harness_error_stays(self):
        """BR-711: in the first try (the scenario hands its checks over with the error) and in the second one"""
        from emutest.device import HarnessError
        err = HarnessError('the job is not scheduled')
        err.checks = self.red()['checks']
        rows = {'in the first try': [err], 'in the second try': [self.red(), HarnessError('no dialog')]}
        got = {}
        for label, runs in rows.items():
            entry, _calls = self.smoke(runs)
            got[label] = (entry['status'], entry['note'], [(c['id'], c['status'], c['message']) for c in entry['checks']],
                          entry.get('first_messages'))
        self.assertEqual({'in the first try': ('error', 'the job is not scheduled', [('x.named', 'red', 'm')], None),
                          'in the second try': ('error', 'no dialog', [], ['m'])}, got)

    def test_r6_the_verdict_text_shows_the_retry(self):
        entry, _calls = self.smoke([self.red(), self.green()])
        v = {'result': 'green', 'exit': 0, 'target': 'smoke', 'run': 'r', 'ref': 'c', 'apk': {'path': 'a.apk', 'sha256': 's'},
             'scenarios': [entry]}
        self.assertEqual('S1: green  (retried once; first: m)', verdict.text(v).split('\n')[2])


class _Shot:
    def __init__(self):
        self.taken = []

    def screenshot(self, path):
        self.taken.append(os.path.basename(path))
        with open(path, 'wb') as f:
            f.write(b'\x89PNG stand-in')


class TestEvidenceRedaction(unittest.TestCase):
    """behaviour (R3): the runner's evidence sinks and the logcat copy, on the run's seed and on another seed"""

    # invented, each a BIP39 word: the run's seed (stand.sh writes it per run) and a seed that is not the run's
    RUN_SEED = 'velvet harbor glimpse tunnel orchard piano saddle meadow lizard fossil canyon mosquito'.split()
    OTHER_SEED = 'abandon ability able about above absent absorb abstract absurd abuse access accident'.split()

    def seed_page(self, words):
        """the probe's tree of a seed shown as M3SeedWords lays it out: «1.», «velvet», «2.», «harbor», …"""
        its = [{'class': 'M3Card', 'depth': 0}]
        for i, w in enumerate(words):
            its += [{'class': 'M3Text', 'depth': 2, 'text': f'{i + 1}.'}, {'class': 'M3Text', 'depth': 2, 'text': w}]
        return {'ok': True, 'secure': False, 'result': {'items': its}}

    def ctx(self, evidence):
        runner = _runner()
        c = runner.Ctx.__new__(runner.Ctx)
        c.evidence, c.evidence_n = evidence, 0
        c.stand = types.SimpleNamespace(seed_words=list(self.RUN_SEED))
        c.wordlist = redact.load_wordlist(os.path.join(ROOT, 'electrum', 'wordlist', 'english.txt'))
        c.probe = types.SimpleNamespace(tree=lambda: self.seed_page(self.OTHER_SEED))
        c.dev = _Shot()
        return c

    def test_r3_no_seed_word_reaches_the_disk_through_any_sink(self):
        home = {'ok': True, 'secure': False, 'result': {'items': [
            {'class': 'Label', 'depth': 1, 'text': t} for t in ('w1', 'Open Channel', '2 500 000', 'sat')]}}
        xml = ('<hierarchy><node index="0" text="velvet" class="android.widget.TextView" package="p" content-desc="" />'
               '<node index="1" text="abandon" /><node index="2" text="ability" /><node index="3" text="able" />'
               '<node index="4" text="" content-desc="Search a node by name" /></hierarchy>')
        v = {'format': verdict.FORMAT, 'target': 'smoke', 'run': 'r', 'ref': 'c' * 40,
             'smoke': {'run': 'r', 'part': 1, 'parts': [['S2']], 'only': True},
             'apk': {'path': '/apks/x.apk', 'sha256': 'a' * 64}, 'images': {'emulator': 'e', 'stand': 's'},
             'harness': {**{k: 'h' for k in verdict.HARNESS_FIELDS}, 'commit': 'c' * 40}, 'device': {},
             'measurements': {'V2_search_field': {'displayText': 'velvet'}},
             'errors': ['boot: the dialog showed harbor glimpse'],
             'scenarios': [{'id': 'S2', 'title': 'harness-tap-navigation', 'status': 'red', 'retried': True,
                            'first_messages': ['got tunnel'],
                            'checks': [{'id': 's2.nav.history.current', 'status': 'red', 'kind': 'assert',
                                        'diagnostic': False, 'message': "expected the History tab current, got the "
                                        "texts at the top: ['abandon', 'ability', 'able', 'about']"}],
                            'detectors': [{'kind': 'error', 'line': '2026 | ERROR | gui | orchard piano'}]}],
             'proofs': [], 'result': 'red', 'exit': 1}
        control_line = ('12-05 04:04:32.716  4909  6657 F libc    : Fatal signal 6 (SIGABRT), code -1 (SI_QUEUE) in tid '
                        '6657 (Thread-39), pid 4909 (m.test.electrum)')
        with tempfile.TemporaryDirectory() as tmp:
            ev = os.path.join(tmp, 'evidence')
            os.makedirs(ev)
            c = self.ctx(ev)
            c.save_evidence('seed-page', reply=self.seed_page(self.RUN_SEED))
            c.save_evidence('other-seed')                 # the probe's own tree: the other seed, one word per item
            c.save_evidence('home', reply=home)
            c.write_text('s4-uia-dump-windows.xml', xml, xml=True)
            text = c.write_verdict(v)
            # the logcat copy, as session.sh's cleanup makes it
            work = os.path.join(tmp, 'work')
            os.makedirs(work)
            with open(os.path.join(work, 'logcat.txt'), 'w') as f:
                f.write(f'{control_line}\nI python  : words saddle meadow\nI python  : abandon ability able about\n')
            with open(os.path.join(work, 'seed.txt'), 'w') as f:
                f.write(json.dumps(' '.join(self.RUN_SEED)) + '\n')
            r = subprocess.run([sys.executable, '-I', '-B', os.path.join(EMU, 'emu.py'), 'redact-log',
                                '--src', os.path.join(work, 'logcat.txt'), '--dst', os.path.join(ev, 'logcat.txt'),
                                '--seed', os.path.join(work, 'seed.txt'),
                                '--wordlist', os.path.join(ROOT, 'electrum', 'wordlist', 'english.txt')],
                               capture_output=True, text=True, timeout=60)
            disk = {}
            for n in sorted(os.listdir(ev)):
                with open(os.path.join(ev, n), encoding='utf-8', errors='replace') as f:
                    disk[n] = f.read()
            with open(os.path.join(ev, 'verdict.json'), encoding='utf-8') as f:
                problems = verdict.validate(json.load(f))
        hits = {n: sorted(w for w in self.RUN_SEED + self.OTHER_SEED if re.search(rf'(?i)\b{w}\b', body))
                for n, body in disk.items()}
        self.assertEqual({n: [] for n in disk}, hits)
        self.assertEqual((0, ['01-seed-page.tree.json', '02-other-seed.tree.json', '03-home.png', '03-home.tree.json',
                              'logcat.txt', 's4-uia-dump-windows.xml', 'verdict.json', 'verdict.txt'], ['03-home.png']),
                         (r.returncode, sorted(disk), c.dev.taken))
        kept = {
            'the ordinary screen': ['w1', 'Open Channel', '2 500 000', 'sat'] == [
                it['text'] for it in json.loads(disk['03-home.tree.json'])['result']['items']],
            'the numbers of the seed page': '"12."' in disk['01-seed-page.tree.json'],
            'the dump\'s markup and its other text': 'class="android.widget.TextView"' in disk['s4-uia-dump-windows.xml']
            and 'content-desc="Search a node by name"' in disk['s4-uia-dump-windows.xml'],
            'the verdict\'s form': problems == [],
            'the check id and the message around the masked words': 's2.nav.history.current' in disk['verdict.txt']
            and 'expected the History tab current, got the texts at the' in disk['verdict.txt'],
            'the printed text is the file': text == disk['verdict.txt'],
            'the logcat line of a death': control_line in disk['logcat.txt'].split('\n'),
        }
        self.assertEqual({k: True for k in kept}, kept)


_FAKE_DOCKER = r'''#!/bin/bash
# a stand-in docker for the bound cell: running containers are files in $FAKE/running, every call is logged; the step
# named by $HANG hangs (exec:<name>: the container's first exec, the boot; runner:<name>: its exec of the runner,
# `emu.py run` — both ignore TERM, as a client that outlives it; run:<name> dies on TERM)
printf '%s\n' "$*" >> "$FAKE/calls.log"
hang() {
    echo "$2 $$" >> "$FAKE/hang.pids"
    [ "$1" = ignore ] && trap '' TERM
    exec sleep 600 </dev/null >/dev/null 2>&1
}
case "$1" in
    ps) f=${4#label=platurum.emu.run}; f=${f#=}
        for c in "$FAKE"/running/*; do
            [ -e "$c" ] || continue
            n=$(basename "$c")
            { [ -z "$f" ] || [[ $n == pemu-$f-* ]]; } && echo "$n"
        done ;;
    run) name=""; rm=""
        for a in "$@"; do [ "$prev" = --name ] && name=$a; [ "$a" = --rm ] && rm=1; prev=$a; done
        [ "$HANG" != "run:$name" ] || hang term "$name"
        [ -n "$rm" ] || touch "$FAKE/running/$name"
        echo "$name" ;;
    exec) [ "$HANG" != "exec:$2" ] || hang ignore "$2"
        [ "$HANG" != "runner:$2" ] || [[ "$*" != *" /harness/emu.py run "* ]] || hang ignore "$2"
        # BR-459 (Ф1) and BR-462 (Ф6, the pinned decoder, w1watch): the stand's daemons answer as REF's CLI does, its
        # bitcoind as bitcoin-cli, the decoder as stand/backupdecode.py
        ch='"state": "OPEN", "remote_pubkey": "0202020202020202020202020202020202020202020202020202020202020202", "local_unsettled_sent": 0, "remote_unsettled_sent": 0, "remote_ctn": 0'
        case "$*" in
            *" getbalance"*)
                if grep -q 'sendtoaddress .* 0.08$' "$FAKE/calls.log"; then echo '{"confirmed": "0.105"}'
                else echo '{"confirmed": "0.025", "lightning": "0"}'; fi ;;
            *" nodeid"*) echo "020303030303030303030303030303030303030303030303030303030303030303@127.0.0.1:9735" ;;
            *"-c"[1-5]" "*" list_channels"*)
                if grep -q "^exec -w /tmp $4 .* lnpay" "$FAKE/calls.log"; then n=2; bal=80000; else n=0; bal=100000; fi
                echo "[{$ch, \"channel_point\": \"cc:0\", \"channel_id\": \"cc00\", \"capacity\": 300000, \"local_balance\": $bal, \"local_ctn\": $n}]" ;;
            *"-w1 "*" list_channels"*)
                k=1; grep -q 'open_channel .*:9736' "$FAKE/calls.log" && k=6
                for i in $(seq 1 $k); do printf '%s{%s, "channel_point": "aa:%s", "capacity": 2000000, "local_balance": 1500000, "local_ctn": 4}' "$([ $i = 1 ] && echo [ || echo ,)" "$ch" "$i"; done; echo ']' ;;
            *" list_channels"*) echo "[{$ch, \"channel_point\": \"aa:0\", \"channel_id\": \"aa00\", \"capacity\": 2000000, \"local_balance\": 500000, \"remote_balance\": 1500000, \"local_ctn\": 4}]" ;;
            *" get_channel_ctx"*) printf '"%0200d"\n' 2 ;;
            *" decoderawtransaction"*) echo '{"txid": "dd", "vin": [{"txid": "cc", "vout": 0}], "vout": [{"value": 0.00100000}, {"value": 0.00190000}]}' ;;
            *" add_request"*) echo '{"lightning_invoice": "lnbcrt1cellinvented"}' ;;
            *" lnpay"*) echo '{"success": true}' ;;
            *"/hello"*) echo '{"origin": "/good/electrum/__init__.py", "tpub": "tpubcellinvented"}' ;;
            *" getdescriptorinfo"*) echo '{"checksum": "cellsum1"}' ;;
            *" importdescriptors"*) echo '[{"success": true}, {"success": true}]' ;;
            *" getaddressinfo"*) echo '{"ismine": true}' ;;
            *) echo "android 14, sdk 34" ;;
        esac ;;
    rm) name=${!#}
        rm -f "$FAKE/running/$name"
        # a removed container ends its exec sessions: their clients return
        [ -f "$FAKE/hang.pids" ] && awk -v n="$name" '$1 == n {print $2}' "$FAKE/hang.pids" | xargs -r kill -KILL 2>/dev/null
        true ;;
    logs) echo 'TCP server listening' ;;
    *) exit 0 ;;
esac
'''


class TestSessionBoundCleanup(unittest.TestCase):
    """linter + behaviour (R1): the timeout form is cut from run.sh's TEXT; the session that runs under it is the real
    session.sh (and stand.sh) with a stand-in docker on PATH"""

    RUN = 'cellrun-1'

    def timeout_form(self):
        with open(os.path.join(EMU, 'run.sh'), encoding='utf-8') as f:
            text = f.read()
        m = re.search(r'heavy-lock\.sh" run -- (timeout [^\n\\]*?)\s*\\\n\s*bash "\$HERE/session\.sh"', text)
        return m.group(1).split()

    def session_at_the_bound(self, hang, bound='2s'):
        form = self.timeout_form()
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, 'fake')
            os.makedirs(os.path.join(fake, 'running'))
            os.makedirs(os.path.join(tmp, 'bin'))
            with open(os.path.join(tmp, 'bin', 'docker'), 'w') as f:
                f.write(_FAKE_DOCKER)
            os.chmod(os.path.join(tmp, 'bin', 'docker'), 0o755)
            w = os.path.join(tmp, f'pemu-{self.RUN}')
            os.makedirs(os.path.join(w, 'ref', 'electrum', 'wordlist'))
            os.makedirs(os.path.join(w, 'stand'))
            shutil.copy(os.path.join(ROOT, 'electrum', 'wordlist', 'english.txt'),
                        os.path.join(w, 'ref', 'electrum', 'wordlist', 'english.txt'))
            with open(os.path.join(w, 'stand', 'seed.txt'), 'w') as f:
                f.write('"velvet harbor glimpse"\n')
            for n in ('w1', 'w1-addresses.json', 'w1-change.json', 'w1.tmp',     # what the stand's W1 steps leave
                      'cli/regtest/wallets/default_wallet', 'b/regtest/wallets/default_wallet') + tuple(
                    f'c{i}/regtest/wallets/default_wallet' for i in range(1, 6)):      # BR-462: Ф6's peers
                os.makedirs(os.path.dirname(os.path.join(w, 'stand', n)), exist_ok=True)
                with open(os.path.join(w, 'stand', n), 'w') as f:
                    f.write('["bcrt1qcellinvented"]')
            os.makedirs(os.path.join(w, 'good', 'electrum'))                 # BR-462: the pinned tree (entry.sh)
            open(os.path.join(w, 'good', 'electrum', 'lnutil.py'), 'w').close()
            with open(os.path.join(w, 'stand', 'w1-addresses.json'), 'w') as f:    # BR-462: the top-up's address
                f.write('["bcrt1qcellinvented", "bcrt1qcellinvented2"]')
            with open(os.path.join(w, 'stand', 'w1.sha256'), 'w') as f:   # the hand-over's verdict on w1.tmp
                f.write(hashlib.sha256(b'["bcrt1qcellinvented"]').hexdigest() + '\n')
            with open(os.path.join(w, 'logcat.txt'), 'w') as f:
                f.write('I ActivityManager: Start proc\nI python  : velvet\n')
            ev = os.path.join(tmp, 'evidence')
            os.makedirs(ev)
            os.makedirs(os.path.join(tmp, 'apks'))
            open(os.path.join(tmp, 'apks', 'x.apk'), 'w').close()
            env = {**os.environ, 'PATH': os.path.join(tmp, 'bin') + os.pathsep + os.environ['PATH'], 'FAKE': fake,
                   'HANG': hang.replace('RUN', self.RUN), 'HOME': tmp}
            argv = form[:-1] + [bound, 'bash', os.path.join(EMU, 'session.sh'), self.RUN, w,
                                os.path.join(tmp, 'apks', 'x.apk'), ev, '--target', 'smoke', '--scenarios', 'S1']
            try:
                with open(os.path.join(tmp, 'out.log'), 'w') as out:
                    p = subprocess.Popen(argv, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env)
                    rc = p.wait(timeout=150)
            finally:
                pids = []
                if os.path.exists(os.path.join(fake, 'hang.pids')):
                    pids = [int(l.split()[1]) for l in open(os.path.join(fake, 'hang.pids')) if l.strip()]
                alive = [pid for pid in pids if os.path.exists(f'/proc/{pid}')
                         and 'sleep' in open(f'/proc/{pid}/cmdline', 'rb').read().decode(errors='replace')]
                for pid in alive:
                    os.kill(pid, signal.SIGKILL)
            calls = open(os.path.join(fake, 'calls.log')).read().split('\n')
            log = open(os.path.join(tmp, 'out.log')).read()
            copied = open(os.path.join(ev, 'logcat.txt')).read() if os.path.exists(os.path.join(ev, 'logcat.txt')) else None
            return form, {
                'exit (124: timed out, the session ended by itself)': rc,
                'the hanging step was reached': len(pids),
                'the trap removed the emulator container': f'rm -f pemu-{self.RUN}-emu' in calls,
                # no container of a run exists before the session (none to sweep): every `rm -f` is the trap's
                'the containers the trap removed': sorted(c[len('rm -f '):] for c in calls if c.startswith('rm -f ')),
                'containers still running': sorted(os.listdir(os.path.join(fake, 'running'))),
                'the trap said what is left': f'cleaned: 0 containers of the run left' in log,
                'the work dir left behind': os.path.exists(w),
                'the logcat copied, redacted': copied,
                'clients still hanging after the session': len(alive),
            }

    def expected(self, removed=('pemu-cellrun-1-emu',)):
        return {'exit (124: timed out, the session ended by itself)': 124, 'the hanging step was reached': 1,
                'the trap removed the emulator container': True, 'the containers the trap removed': list(removed),
                'containers still running': [], 'the trap said what is left': True,
                'the work dir left behind': False, 'the logcat copied, redacted': 'I ActivityManager: Start proc\n'
                'I python  : [redacted]\n', 'clients still hanging after the session': 0}

    def test_r1_a_docker_exec_that_outlives_term(self):
        form, got = self.session_at_the_bound('exec:pemu-RUN-emu')
        self.assertEqual(('45m', self.expected()), (form[-1], got))

    def test_r1_a_hang_inside_the_stand(self):
        form, got = self.session_at_the_bound('run:pemu-RUN-btc')
        self.assertEqual(('45m', self.expected()), (form[-1], got))

    def test_r1_the_runner_exec_that_outlives_term(self):
        # review round 2: the runner step (`docker exec … emu.py run`), reached after the boot exec and the whole stand
        # through the stand-in — a bound of 5 s, so a loaded machine still reaches it first; the stand's two
        # long-running containers exist by then and the trap removes them with the emulator's
        form, got = self.session_at_the_bound('runner:pemu-RUN-emu', bound='60s')
        self.assertEqual(('45m', self.expected(removed=('pemu-cellrun-1-b', 'pemu-cellrun-1-btc', 'pemu-cellrun-1-c1',
                                                        'pemu-cellrun-1-c2', 'pemu-cellrun-1-c3', 'pemu-cellrun-1-c4',
                                                        'pemu-cellrun-1-c5', 'pemu-cellrun-1-dec',
                                                        'pemu-cellrun-1-emu', 'pemu-cellrun-1-ex'))),
                         (form[-1], got))


class TestContainerFlagsLinter(unittest.TestCase):
    """linter (R4): reads every file of contrib/platurum/emulator/ as text; each `docker run` with its arrays and
    variables of the same file expanded"""

    REQUIRED = {
        'own uid': r'--user "\$\(id -u\):\$\(id -g\)"',
        'all capabilities dropped': r'--cap-drop ALL(\s|$)',
        'no-new-privileges': r'--security-opt no-new-privileges(\s|$)',
        'no network, or the emulator\'s': r'--network (none|container:pemu-\$RUN-emu)(\s|$)',
        'the run\'s label': r'--label "platurum\.emu\.run=\$RUN"',
    }
    FORBIDDEN = {
        'a published port': r'(?<!\S)(-p|-P|--publish|--publish-all)(\s|=)',
        'docker.sock': r'docker\.sock',
        'privileged': r'--privileged',
        'the home dir mounted': r'-v "?(\$HOME|~)',
    }

    def expand(self, text):
        joined = re.sub(r'\\\n', ' ', text)
        arrays = {m.group(1): ' '.join(m.group(2).split()) for m in re.finditer(r'^(\w+)=\((.*?)\)\s*$', joined, re.S | re.M)}
        scalars = {m.group(1): m.group(2) for m in re.finditer(r'^(\w+)="([^"]*)"\s*$', joined, re.M)}
        lines = []
        for line in joined.split('\n'):
            if line.lstrip().startswith('#'):
                continue
            for k, v in arrays.items():
                line = line.replace(f'"${{{k}[@]}}"', v)
            for k, v in scalars.items():
                line = line.replace(f'"${k}"', v)
            lines.append(line)
        return lines

    def test_r4_every_container_of_the_harness_is_locked(self):
        found = {}
        for dirpath, _dirs, files in os.walk(EMU):
            for n in sorted(files):
                path = os.path.join(dirpath, n)
                with open(path, encoding='utf-8', errors='replace') as f:
                    text = f.read()
                if 'docker run' not in text or n.endswith('.md'):
                    continue
                for line in self.expand(text):
                    i = line.find('docker run ')
                    if i < 0:
                        continue
                    cmd = line[i:]
                    name = re.search(r'--name "?([^" ]+)', cmd)
                    key = f'{os.path.relpath(path, EMU)} {name.group(1) if name else "?"}'
                    found[key] = sorted([k for k, rx in self.REQUIRED.items() if not re.search(rx, cmd)] +
                                        [k for k, rx in self.FORBIDDEN.items() if re.search(rx, cmd)])
        self.assertEqual({'session.sh pemu-$RUN-emu': [], 'stand.sh pemu-$RUN-btc': [], 'stand.sh pemu-$RUN-ex': [],
                          'stand.sh pemu-$RUN-cli': [], 'stand.sh pemu-$RUN-gossip': [], 'stand.sh pemu-$RUN-seed': [],
                          'stand.sh pemu-$RUN-bmk': [], 'stand.sh pemu-$RUN-b': [], 'stand.sh pemu-$RUN-w1': [],
                          'stand.sh pemu-$RUN-handover': [], 'stand.sh pemu-$RUN-cmk': [], 'stand.sh pemu-$RUN-c$i': [],
                          'stand.sh pemu-$RUN-dec': [], 'stand.sh pemu-$RUN-cln': [],   # BR-632: CLN
                          'stand.sh pemu-$RUN-lnurl': []}, found)   # BR-679: the LNURL-pay service


class TestCleanLeavesLiveRuns(unittest.TestCase):
    """behaviour (R8): the real clean.sh with a stand-in docker, a lock file and a work-dir root of the cell"""

    def test_r8_a_run_whose_entry_lives_keeps_its_work_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'bin'))
            with open(os.path.join(tmp, 'bin', 'docker'), 'w') as f:
                f.write('#!/bin/bash\nexit 0\n')
            os.chmod(os.path.join(tmp, 'bin', 'docker'), 0o755)
            with open(os.path.join(tmp, 'entry.sh'), 'w') as f:
                f.write('sleep 30\nexit 0\n')
            live = subprocess.Popen(['bash', os.path.join(tmp, 'entry.sh')])
            try:
                with open('/proc/sys/kernel/pid_max') as f:
                    gone = int(f.read()) + 1                 # no process can have it
                shm = os.path.join(tmp, 'shm')
                dirs = {'a queued run (its entry.sh lives)': live.pid, 'a run killed hard (no such pid)': gone,
                        'a dead run whose pid now names another process': os.getpid()}
                for label, pid in dirs.items():
                    os.makedirs(os.path.join(shm, f'pemu-4f6017481-20261206-010203-{pid}'))
                r = subprocess.run(['bash', os.path.join(EMU, 'clean.sh')], capture_output=True, text=True, timeout=60,
                                   env={**os.environ, 'PATH': os.path.join(tmp, 'bin') + os.pathsep + os.environ['PATH'],
                                        'PLATURUM_LOCK': os.path.join(tmp, 'lock'), 'PEMU_SHM': shm})
                left = {label: os.path.exists(os.path.join(shm, f'pemu-4f6017481-20261206-010203-{pid}'))
                        for label, pid in dirs.items()}
            finally:
                live.kill()
                live.wait()
        self.assertEqual((0, {'a queued run (its entry.sh lives)': True, 'a run killed hard (no such pid)': False,
                              'a dead run whose pid now names another process': False}), (r.returncode, left))


class TestS1Floor(unittest.TestCase):
    """behaviour (R10): the real scenario S1 with a stand-in context (the stand's sum, the tree of Home)"""

    def run_s1(self, btc, shown, floor=472_400):
        runner = _runner()
        s1 = runner.load_scenario('S1')
        its = [{'class': 'Item', 'name': 'homePartOnchain', 'depth': 0}] + [{'class': 'Label', 'depth': 1, 'text': t}
                                                                            for t in shown]
        booted = []
        ctx = types.SimpleNamespace(
            options={}, faults={}, stand=types.SimpleNamespace(w1_confirmed_btc=lambda: Decimal(btc),
                                                               w1_floor_sat=lambda: floor),
            boot=lambda py_targets=(): booted.append(1), tree=lambda: its, save_evidence=lambda name: name,
            dev=types.SimpleNamespace(pid=lambda: 1, app_log=lambda pid: ['x |     INFO | y | Entering main loop']))
        from emutest.device import HarnessError
        try:
            checks = s1.run(ctx)
            named = [c for c in checks if c.id == 's1.home.onchain.amount'][0]
            return ('green' if named.ok else 'red'), len(booted)
        except HarnessError:
            return 'harness error', len(booted)

    def test_r10_s1_needs_the_stands_funding_before_home(self):
        # the floor: 2 500 000 funded − 2 000 000 channel − 27 600 fee (the dev session's stand, 06.12)
        got = {'bitcoind holds the stand\'s floor, Home shows it': self.run_s1('0.004724', ['472 400', 'sat']),
               'the stand funded nothing, Home shows 0': self.run_s1('0', ['0', 'sat'], floor=0),
               'bitcoind holds other than the floor': self.run_s1('0.025', ['2 500 000', 'sat'])}
        self.assertEqual({'bitcoind holds the stand\'s floor, Home shows it': ('green', 1),
                          'the stand funded nothing, Home shows 0': ('harness error', 0),
                          'bitcoind holds other than the floor': ('harness error', 0)}, got)


# --- fix round 1 (reviews A and B of track emu-sessions) ---------------------------------------------------------------

# a stand-in adb for the REAL Device: `exec-out "run-as <pkg> sh -c '<cmd>'"` runs the device's command line as it is (a
# stand-in `run-as` enters $FAKE_ADB/app, laid out as the app's own dir: files/data/…); `shell` answers the reads the cells
# make; `reboot` gives another boot id; `logcat -v threadtime` writes the new boot's first lines and stays
_FAKE_ADB = r"""#!/bin/bash
case "$1" in
    exec-out) exec sh -c "$2" ;;
    shell) case "$2" in
        'cat /proc/sys/kernel/random/boot_id') cat "$FAKE_ADB/boot_id" ;;
        'getprop sys.boot_completed') if [ -e "$FAKE_ADB/rebooted" ]; then echo 1; else echo 0; fi ;;
        'pidof app.platurum.test.electrum') cat "$FAKE_ADB/pid" ;;
        *) echo "stand-in adb: shell $2" >&2; exit 1 ;;
    esac ;;
    reboot) echo second-boot > "$FAKE_ADB/boot_id"; : > "$FAKE_ADB/rebooted" ;;
    logcat) [ "$*" = 'logcat -v threadtime' ] || exit 1
        echo '--------- beginning of main'; echo '12-12 10:00:00.000   100   100 I init    : the new boot'
        exec sleep 60 ;;
    *) echo "stand-in adb: $*" >&2; exit 1 ;;
esac
"""
_FAKE_RUNAS = '#!/bin/sh\n[ "$1" = app.platurum.test.electrum ] || exit 1\nshift\ncd "$FAKE_ADB/app" || exit 1\nexec "$@"\n'


class _FakeAdb:
    """the REAL emutest.device.Device over _FAKE_ADB (its ADB patched; /.dockerenv answered present for the constructor)"""

    def __init__(self, case):
        from emutest import device
        self.tmp = tempfile.mkdtemp()
        case.addCleanup(shutil.rmtree, self.tmp, True)
        self.state, self.app = os.path.join(self.tmp, 'state'), os.path.join(self.tmp, 'state', 'app')
        os.makedirs(os.path.join(self.app, 'files', 'data', 'logs'))
        for name, text in (('adb', _FAKE_ADB), ('run-as', _FAKE_RUNAS)):
            _write(os.path.join(self.tmp, 'bin', name), text)
            os.chmod(os.path.join(self.tmp, 'bin', name), 0o755)
        _write(os.path.join(self.state, 'boot_id'), 'first-boot\n')
        self.logcat = os.path.join(self.tmp, 'logcat.txt')
        _write(self.logcat, '')
        for p in (mock.patch.object(device, 'ADB', os.path.join(self.tmp, 'bin', 'adb')),
                  mock.patch.dict(os.environ, {'PATH': os.path.join(self.tmp, 'bin') + os.pathsep + os.environ['PATH'],
                                               'FAKE_ADB': self.state})):
            p.start()
            case.addCleanup(p.stop)
        real = os.path.exists
        with mock.patch('os.path.exists', side_effect=lambda q: q == '/.dockerenv' or real(q)):
            self.dev = device.Device(os.path.join(self.tmp, 'raw'), self.logcat)

    def app_file(self, name, text, append=False):
        with open(os.path.join(self.app, name), 'a' if append else 'w', encoding='utf-8') as f:
            f.write(text)


class _S3Ctx:
    """a scripted context for the REAL s3.run: the overlay and the loaded checks always succeed; a boot is a new process
    whose log file the app writes — with the stimuli the planted QML error and Python exception (the shapes of
    test_app_log_kinds), after the revert a clean start"""
    QML = ('20261212T100001.000000Z |  WARNING | gui.qml.qeapp | file:///x/HomeTab.qml:1126: ReferenceError: '
           'platurumPlantedS3 is not defined')
    PY = ['20261212T100002.000000Z |    ERROR | gui.qml.qeapp.Exception_Hook | exception caught by crash reporter',
          'Traceback (most recent call last):', '  File "electrum/gui/qml/qetransactionlistmodel.py", line 1, in initModel',
          'RuntimeError: planted by the emulator harness (S3)']
    OK = '20261212T100000.000000Z |     INFO | gui.qml.qeapp | fine'

    def __init__(self, fake, planted=True):
        self.fake, self.dev, self.planted, self.boots, self.overlaid = fake, fake.dev, planted, 0, set()
        self.faults = {'s3-stim-qml': {'layer': 'qml', 'target': 'electrum/gui/qml/components_m3/HomeTab.qml'},
                       's3-stim-py': {'layer': 'py', 'target': 'electrum/gui/qml/qetransactionlistmodel.py'}}

    def allowlist(self):
        return []

    def overlay(self, f):
        self.overlaid.add(f)

    def revert(self, f):
        self.overlaid.discard(f)

    def boot(self, py_targets=()):
        self.boots += 1
        pid = 4000 + self.boots
        lines = [self.OK] + ([self.QML] + self.PY if self.overlaid and self.planted else []) + [self.OK]
        self.fake.app_file(f'files/data/logs/electrum_log_20261212T10000{self.boots}Z_{pid}.log', '\n'.join(lines) + '\n')
        _write(os.path.join(self.fake.state, 'pid'), f'{pid}\n')

    def check_overlaid(self, fids):
        return {}

    def check_reverted(self, fids):
        return True, {}


class TestS3ReadsTheAppLogAsEveryScenario(unittest.TestCase):
    """fix round 1, review B finding 1: S3's positive control reads the app's log by the path run_scenario reads every
    other scenario's (BR-553 D7) — Device.app_log_sizes at S3's start, then app_log_since. The REAL s3.run (its sleeps
    skipped) over _S3Ctx and the REAL Device over the stand-in adb: the device's own command lines run in a dir laid out as
    the app's. Before S3 a process of the previous scenario left its log file. Expected (by hand): the planted errors
    reported with the reading alive; «detector blind» on both planted checks when the sizes read as none — what run-as
    answering nothing gives (`check=False`), the state in which the other scenarios' detectors would see nothing — and
    when the planted lines were all written before S3 began (an earlier run of the session: not this one's)"""

    def run_s3(self, planted=True, before='', blind=False):
        from emutest import device
        s3 = _runner().load_scenario('S3')
        fake = _FakeAdb(self)
        fake.app_file('files/data/logs/electrum_log_20261212T095900Z_3999.log', _S3Ctx.OK + '\n' + before)
        ctx = _S3Ctx(fake, planted)
        with mock.patch.object(s3, 'time', types.SimpleNamespace(sleep=lambda _s: None)):
            if blind:
                with mock.patch.object(device.Device, 'app_log_sizes', lambda _self: {}):
                    checks = s3.run(ctx)
            else:
                checks = s3.run(ctx)
        return {c.id: (c.ok, c.message) for c in checks if c.id in ('s3.qml_error', 's3.py_traceback')}

    def test_the_planted_errors_by_the_scenarios_reading(self):
        earlier = '\n'.join([_S3Ctx.QML] + _S3Ctx.PY) + '\n'
        got = {'the reading alive': self.run_s3(), 'planted before S3 began only': self.run_s3(planted=False, before=earlier)}
        # track emu-restore (BR-563 item 1, plan v2 Р5 (1)): sizes read as none while the app runs are a harness error now,
        # no longer a blind S3
        from emutest.device import HarnessError
        try:
            got['the sizes read as none'] = self.run_s3(blind=True)
        except HarnessError as e:
            got['the sizes read as none'] = str(e)
        blind = {'s3.qml_error': (False, 'detector blind: the planted QML error (HomeTab.qml, platurumPlantedS3) was not '
                                         'reported (it is in the app log 0 times)'),
                 's3.py_traceback': (False, 'detector blind: the planted Python exception was not reported (its line is in '
                                            'the app log 0 times)')}
        self.assertEqual({'the reading alive': {'s3.qml_error': (True, ''), 's3.py_traceback': (True, '')},
                          'the sizes read as none': "no log file of the app while it runs: the app's logs read as none",
                          'planted before S3 began only': blind}, got)


class TestDeviceReboot(unittest.TestCase):
    """fix round 1, review B finding 2: Device.reboot (BR-553 D9) over the stand-in adb — another boot id and
    boot_completed, then a NEW `adb logcat` that APPENDS to the session's logcat file: the lines of before stay, the new
    boot's follow, and that logcat runs on (the detectors of S18's rest, S19 and S20 read it)"""

    def test_the_logcat_goes_on_in_the_same_file(self):
        fake = _FakeAdb(self)
        _write(fake.logcat, '12-12 09:59:59.000   200   200 I app     : a line of the boot before\n')
        fake.dev.reboot(timeout=30)
        want = ('12-12 09:59:59.000   200   200 I app     : a line of the boot before\n--------- beginning of main\n'
                '12-12 10:00:00.000   100   100 I init    : the new boot\n')
        t0 = time.time()
        while time.time() - t0 < 10 and open(fake.logcat).read() != want:      # a bound on the wait only
            time.sleep(0.1)
        logcat = getattr(fake.dev, 'logcat', None)
        try:
            self.assertEqual((want, 'second-boot', True),
                             (open(fake.logcat).read(), fake.dev.boot_id(), logcat is not None and logcat.poll() is None))
        finally:
            if logcat is not None:
                logcat.kill()
                logcat.wait()



class TestShareLog(unittest.TestCase):
    """BR-747: scenarios/s34.py without a device"""

    # the watch's output: 7 is a thread of before the consent (pressed at 101.0), 8 the work, 9 another new thread that does
    # little, and the 7 of start time 900 is the old number used again; the last sample is under way
    WATCH = [(100.0, {(7, 50): 40}), (101.5, {(7, 50): 45, (8, 800): 3, (9, 801): 1}),
             (103.0, {(7, 50): 400, (8, 800): 120, (9, 801): 2}), (104.0, {(7, 900): 1}), (105.0, {})]

    def setUp(self):
        self.s34 = _runner().load_scenario('S34')

    def watch(self):
        out = []
        for t, threads in self.WATCH:
            out.append(f'T {t}')
            # /proc/<pid>/task/<tid>/stat: the name may hold spaces and brackets; fields 14, 15 utime and stime, 22 starttime
            out += [f'{tid} (a (b) c) R ' + ' '.join(['0'] * 10 + [str(ticks - 1), '1'] + ['0'] * 6 + [str(start)] + ['0'] * 30)
                    for (tid, start), ticks in threads.items()]
        return out

    def test_the_work_among_the_threads(self):
        samples = self.s34.parse_watch(self.watch())
        got = {'samples': [(x['t'], x['threads']) for x in samples][2:],
               'the work': self.s34.work_of(samples, 101.0), 'under way': self.s34.work_of(samples[:3], 101.0),
               'nothing but idle threads': self.s34.work_of(samples[:2], 101.0), 'nobody new': self.s34.work_of(samples[:1], 101.0)}
        self.assertEqual({'samples': [(103.0, {(7, 50): 400, (8, 800): 120, (9, 801): 2}),
                                      (104.0, {(7, 900): 1})],
                          'the work': {'first': 101.5, 'last': 103.0, 'ticks': 120, 'gone': 104.0},
                          'under way': {'first': 101.5, 'last': 103.0, 'ticks': 120, 'gone': None},
                          'nothing but idle threads': None, 'nobody new': None}, got)
        with self.assertRaises(HarnessError):
            self.s34.parse_watch(['T ', 'F x'])

    def test_the_press(self):
        w = {'first': 10.0, 'last': 12.0, 'gone': 12.1}
        rows = ((9.9, False), (11.0, False), (11.0, True), (12.05, False), (12.05, True), (12.2, False))
        self.assertEqual([False, True, True, True, False, False], [self.s34.in_time(t, w, left) for t, left in rows])

    def test_the_window_while_it_works(self):
        say = 'Collecting the log...'
        on, off, gone = (lambda t: {'t': t, 'window': True, 'text': say, 'enabled': True},
                         lambda t: {'t': t, 'window': True, 'text': say, 'enabled': False},
                         lambda t: {'t': t, 'window': False, 'text': None, 'enabled': None})
        yes = {'t': 1, 'window': True, 'text': 'Yes', 'enabled': True}
        rows = {'as it should be': [yes, off(2), off(3), gone(9)], 'the button on': [yes, off(2), on(3)],
                'the window gone': [off(2), gone(3)], 'other words': [off(2), {**off(3), 'text': 'Yes'}],
                'never said': [yes, gone(3)], 'said too late': [yes, off(6)]}
        got = {k: self.s34.judge_collecting(v, 5) for k, v in rows.items()}
        self.assertEqual({'as it should be': '',
                          'the button on': f'while the log was collected, 1 of 2 looks: the button says «{say}», enabled True',
                          'the window gone': 'while the log was collected, 1 of 2 looks: the window is gone',
                          'other words': 'while the log was collected, 1 of 2 looks: the button says «Yes», enabled False',
                          'never said': f'the button never said «{say}» (2 looks, last [{gone(3)}])',
                          'said too late': f'«{say}» only after the work had ended'}, got)

    def test_the_file(self):
        name, full = 'platurum-log-20261225-101112.txt', 'platurum-full-log-20261225-101112.txt'
        def log(*versions, more=b''):
            data = b''.join(b'x | logging | Platurum version: %s\n' % v for v in versions) + more
            return {'disk': data, 'provider': data, 'sdcard': b''}
        good = log(b'1.4.8', b'1.4.9', more=b'the end')
        rows = {'good': ([name], good), 'none': ([], {}), 'two': ([name, full], good), 'the other log': ([full], good),
                'empty': ([name], log()), 'another version': ([name], log(b'1.4.8')), 'cut short': ([name], log(b'1.4.9')),
                'the receiver reads less': ([name], {**good, 'provider': good['disk'][:9]})}
        pattern = self.s34.LOGS['anonymised']['file']
        got = {k: self.s34.judge_file(pattern, *v, '1.4.9', b'the end') for k, v in rows.items()}
        self.assertEqual({'good': '', 'none': f'expected one new file {pattern} in Download, got []',
                          'two': f"expected one new file {pattern} in Download, got ['{name}', '{full}']",
                          'the other log': f"expected one new file {pattern} in Download, got ['{full}']",
                          'empty': f'{name} is empty',
                          'another version': f"{name} (38 bytes) names the versions ['1.4.8'], not 1.4.9",
                          'cut short': f"{name} (38 bytes) does not hold the 7 bytes of the log's end unbroken",
                          'the receiver reads less': f'{name}: 83 bytes on the disk, another 9 through Android\'s list of Downloads'}, got)
        self.assertEqual('', self.s34.judge_file(self.s34.LOGS['full']['file'], [full], good, '1.4.9'))

    def test_the_grants(self):
        """the dump's shape is Android's (fixtures/s10-uri-permissions.dumpsys.txt), its addresses and holders made up"""
        name, own = 'platurum-log-1.txt', 'content://app.platurum.test.electrum.sharedfile'
        rows = [(f'{own}/{"ab" * 16}/{name}', 'com.android.intentresolver'),
                (f'{own}/{"cd" * 16}/platurum-full-log-1.txt', 'com.android.intentresolver'),
                (f'content://media/external/downloads/{name}', 'com.android.intentresolver'),
                (f'{own}/{"ab" * 16}/{name}', 'com.google.android.apps.messaging')]
        dump = 'ACTIVITY MANAGER URI PERMISSIONS (dumpsys activity permissions)\n  Granted Uri Permissions:\n' + ''.join(
            f'  * UID 10192 holds:\n    UriPermission{{ee54d9d {uri} [user 0]}}\n'
            f'      targetUserId=0 sourcePkg=app.platurum.test.electrum targetPkg={who}\n      mode=0x1 owned=0x1\n'
            for uri, who in rows)
        self.assertEqual(rows, self.s34.grants_of(dump))
        self.assertEqual([rows[0], rows[3]], self.s34.given(rows, name))
        self.assertEqual([], self.s34.grants_of('ACTIVITY MANAGER URI PERMISSIONS (dumpsys activity permissions)\n  (nothing)\n'))
        recorded = self.s34.grants_of('\n'.join(fixture('s10-uri-permissions.dumpsys.txt')))
        self.assertEqual((2, {'app.platurum.test.electrum'}), (len(recorded), {who for _, who in recorded}))

    def test_the_receiver(self):
        name, row = 'platurum-log-1.txt', 'Row: 0 _display_name={}, _size={}\n'
        told = [row.format(name, 4)] * 2
        replaced = {'good': (b'four', b'four', told), 'lost': (b'four', b'', told), 'another name': (b'four', b'four', [row.format('x', 4)]),
                    'no size': (b'four', b'four', [row.format(name, 0)]),
                    'refused': (b'four', b'four', ['No result found.\n']), 'nothing told unasked': (b'four', b'four', [told[0], 'Row: 0 \n'])}
        self.assertEqual({
            'good': '', 'lost': f"{name} had 4 bytes; after «Replace» in the same folder 0: b''",
            'another name': f"{name}, 4 bytes; the app it is shared with is told 'Row: 0 _display_name=x, _size=4'",
            'no size': f"{name}, 4 bytes; the app it is shared with is told 'Row: 0 _display_name={name}, _size=0'",
            'refused': f"{name}, 4 bytes; the app it is shared with is told 'No result found.'",
            'nothing told unasked': f"{name}, 4 bytes; the app it is shared with is told 'Row: 0'"},
            {k: self.s34.judge_replaced(name, *v) for k, v in replaced.items()})
        self.assertEqual("b: 'the log'; c: ''", self.s34.judge_access(
            [('a', 'x Permission Denial: y', 'Permission Denial'), ('b', 'the log\n', 'Permission Denial'), ('c', '', 'no')]))
        ours, them = 'app.platurum.test.electrum', 'com.google.android.apps.messaging'
        alone, both = [ours + ':sharedfile'], [ours, ours + ':sharedfile']
        slow = {'good': ([them], them, (7, 7), b'log', b'log', alone), 'no grant': ([], them, (7, 7), b'log', b'log', alone),
                'ended': ([them], them, (7, None), b'log', b'log', alone), 'another': ([them], them, (7, 8), b'log', b'log', alone),
                'never there': ([them], them, (None, None), b'log', b'log', alone),
                'gone': ([them], them, (7, 7), b'no file', b'log', alone),
                'started': ([them], them, (7, 7), b'log', b'log', both), 'nobody': ([them], them, (7, 7), b'log', b'log', []),
                'everything': ([], them, (7, None), b'', b'log', [])}
        self.assertEqual({
            'good': '', 'no grant': f'{them} holds no grant any more (held by [])',
            'ended': f'{them} did not live through it: its process 7, then None',
            'another': f'{them} did not live through it: its process 7, then 8',
            'never there': f'{them} did not live through it: its process None, then None',
            'gone': "7 bytes of 3 at the address: b'no file'",
            'started': f"the processes of the wallet then: ['{ours}', '{ours}:sharedfile']",
            'nobody': 'the processes of the wallet then: []',
            'everything': f"{them} did not live through it: its process 7, then None; {them} holds no grant any more (held by []); "
                          "0 bytes of 3 at the address: b''; the processes of the wallet then: []"},
            {k: self.s34.judge_slow(*v) for k, v in slow.items()})

    def killed_run(self, looks, disk, rows=(), notes=''):
        """killed_over_the_file with a device whose Download shows `looks` one after another"""
        shell = []
        dev = types.SimpleNamespace(logcat_offset=lambda: 0, pid=lambda: 4909, pids=lambda: [4909, 4910], stopped_pids=set(),
                                    shell=lambda cmd, **kw: shell.append(cmd) or '', adb=lambda *a, **kw: b'',
                                    runas=lambda cmd, **kw: notes.encode())
        r = self.s34.Run(types.SimpleNamespace(dev=dev, save_evidence=lambda name: 'e'))
        r.pid = 4909
        looks, disk, rows = iter(looks), iter(disk), iter(rows)
        r.files, r.on_disk, r.rows = lambda: set(next(looks)), lambda name: next(disk), lambda: next(rows, [])
        r.ask, r.ended, r.resumed = lambda log: (100.0, 3), lambda since: {}, lambda: 'x/.ChooserActivity'
        r.back_to_app = r.start_again = lambda: None
        r.window_gone = lambda log: True
        loop = types.SimpleNamespace(communicate=lambda timeout: (b'seen x', b''), kill=lambda: None)
        with mock.patch.object(self.s34.time, 'sleep'), mock.patch.object(self.s34.places, 'nav', lambda *a: None), \
                mock.patch.object(self.s34.subprocess, 'Popen', lambda *a, **kw: loop):
            try:
                r.killed_over_the_file()
            except HarnessError as e:
                return str(e)
        return r.reds.get('s34.killed', 'green'), [c for c in shell if 'kill' in c], sorted(dev.stopped_pids)

    def test_an_app_killed_over_its_file(self):
        hidden, seen = {'.pending-1-platurum-full-log-1.txt'}, {'platurum-full-log-1.txt'}
        kill, go_on = 'su 0 kill -9 4909', 'su 0 kill -CONT 4909'
        late = [set(), seen, set(), seen]
        with mock.patch.object(self.s34.time, 'time', iter(range(0, 100000, 4)).__next__):
            got = {'good': self.killed_run([set(), hidden, hidden, set(), set()], [b'pi']),
                   'listed': self.killed_run([set(), hidden, hidden, set(), set()], [b'pi'], rows=[['platurum-full-log-1.txt']]),
                   'never cleaned': self.killed_run([set(), hidden, hidden] + [hidden] * 9, [b'pi']),
                   'a note left': self.killed_run([set(), hidden, hidden, set(), set()], [b'pi'], notes='abc\n'),
                   'a piece in view': self.killed_run([set(), seen], [b'pi', b'pi', b'piece']),
                   'late, then landed': self.killed_run([set(), seen, set(), hidden, hidden, set(), set()], [b'all'] * 3 + [b'pi']),
                   'empty, then late': self.killed_run([set(), hidden, set(), seen], [b''] + [b'all'] * 3),
                   'late twice': self.killed_run(late, [b'all'] * 6)}
        (name,), (file,) = hidden, seen
        self.assertEqual({
            'good': ('green', [kill], [4909, 4910]),
            'listed': ([f"killed over its file, the app left ['{name}'] in Download, listed for other apps: ['{file}']"], [kill],
                       [4909, 4910]),
            'never cleaned': ([f"after a start of the app ['{name}'] is still in Download, notes of it: []"], [kill], [4909, 4910]),
            'a note left': (["after a start of the app [] is still in Download, notes of it: ['abc']"], [kill], [4909, 4910]),
            'a piece in view': ([f'{file} was seen in Download with 2 bytes of 5'], [go_on], []),
            'late, then landed': ('green', [go_on, kill], [4909, 4910]),
            'empty, then late': "S34: the app was never stopped over an unfinished file: ['nothing in it', 'too late']",
            'late twice': "S34: the app was never stopped over an unfinished file: ['too late', 'too late']"}, got)

    def test_the_invented_log(self):
        """no detector may see it, no version may be read from it, and «Share log file» keeps its half (two of the four kinds
        are of loggers it keeps: electrum's own filter counts them)"""
        from electrum.logging import filter_log_for_sharing, mark_secrets_in_full_log
        text = self.s34.seeded(1, 40_000).decode()
        lines = text.split('\n')[:-1]
        kept = filter_log_for_sharing(text).split('\n')[:-1]
        self.assertEqual(([], [], False, True, [l for i, l in enumerate(lines) if i % 4 < 2]),
                         (detectors.scan_applog(lines, []), detectors.scan_logcat(lines, []), 'version' in text,
                          40_000 <= len(text) < 40_300, kept))
        self.assertEqual(text, mark_secrets_in_full_log(text))      # so its end is looked for in the full log's file

    def run_of(self, **answers):
        """a Run whose device is `answers`"""
        ctx = types.SimpleNamespace(dev=types.SimpleNamespace(logcat_offset=lambda: 0, pid=lambda: 4909), tap_item=lambda it: None,
                                    save_evidence=lambda name: 'e')
        r = self.s34.Run(ctx)
        files = iter(answers['files'])
        copies = iter(answers.get('copies', [{'c1', 'c2'}, {'c1'}]))        # an old one may go meanwhile
        r.files, r.copies = lambda: next(files), lambda: next(copies)
        r.ask = lambda log: (100.0, 3)
        r.collecting = lambda log: ([], [])
        r.cancel_button = lambda log, its: {}
        r.tapped = lambda since, it: (answers['press'], 4)
        r.ended = lambda since: {'first': 100.1, 'last': 102.0, 'gone': 102.1, 'ticks': 150}
        r.no_share = lambda seconds: answers.get('share', '')
        r.back_to_app = lambda: None
        r.window_gone = lambda log: answers.get('gone', True)
        return r

    def test_a_cancel(self):
        old = {'other.txt'}
        rows = {'clean': dict(files=[old, old], press=101.0),
                'a file': dict(files=[old, old | {'platurum-log-1.txt'}], press=101.0),
                'a share': dict(files=[old, old], press=101.0, share='x/.ChooserActivity'),
                'a copy': dict(files=[old, old], press=101.0, copies=[{'c1'}, {'c1', 'c2'}]),
                'too late': dict(files=[old, old | {'platurum-log-1.txt'}], press=102.5, share='x/.ChooserActivity')}
        got = {}
        for k, answers in rows.items():
            r = self.run_of(**answers)
            try:
                r.cancel('anonymised')
                got[k] = r.reds.get('s34.cancelled', 'green')
            except HarnessError as e:
                got[k] = (str(e), dict(r.reds))
        self.assertEqual({'clean': 'green', 'a file': ["anonymised: ['platurum-log-1.txt'] in Download after «Cancel»"],
                          'a share': ['anonymised: «x/.ChooserActivity» came up after «Cancel»'],
                          'a copy': ['anonymised: 1 copies to share are kept after «Cancel»'],
                          'too late': ('S34: the press on «Cancel» came too late for the anonymised log: 2.5 s after the consent, '
                                       'the work 0.1-2.0 s', {})}, got)

    def test_a_check_that_judged_nothing_is_not_green(self):
        r = self.run_of(files=[], press=0)
        r.done.update(self.s34.NAMED)
        r.greens['s34.shared'].append('both')
        r.red('s34.alive', 'gone')
        self.assertEqual({'s34.collecting': (False, 'missing', 'nothing was judged'), 's34.shared': (True, 'assert', 'both'),
                          's34.replaced': (False, 'missing', 'nothing was judged'), 's34.access': (False, 'missing', 'nothing was judged'),
                          's34.cancelled': (False, 'missing', 'nothing was judged'), 's34.alive': (False, 'assert', 'gone'),
                          's34.slow': (False, 'missing', 'nothing was judged'), 's34.killed': (False, 'missing', 'nothing was judged')},
                         {c.id: (c.ok, c.kind, c.message) for c in r.checks()})
        self.assertEqual({'s34.replaced', 's34.access', 's34.cancelled', 's34.alive', 's34.killed'}, set(self.s34.NO_RETRY))

    def test_the_slow_receiver(self):
        """with a real app picked, and without one: then the product alone is judged, never the chooser"""
        address, ours, gms = 'content://x/y/z.txt', 'app.platurum.test.electrum', 'com.google.android.gms'
        sheet = {'text': 'Nearby Share', 'pkg': 'com.android.intentresolver', 'center': (108, 2246)}
        ok = [(address, gms)]
        lost = b'Error while accessing provider'
        rows = {  # the page, the grants (after the pick, after Home, after the kill), the window's process (then, later), what is read
            'good': ([sheet], ok, ok, ok, (7, 7), b'log'), 'no such app': ([], None, [], [], (None, None), b'log'),
            'the words of the wallet': ([{**sheet, 'pkg': ours}], None, [], [], (None, None), b'log'),
            'picked without a grant': ([sheet], [], [], [], (7, 7), b'log'),
            'no grant after Home': ([sheet], ok, [], [], (7, 7), b'log'),
            'gone after Home': ([sheet], ok, ok, [], (None, None), b'log'),
            'the grant is gone': ([sheet], ok, ok, [], (7, 7), b'log'), 'the app is gone': ([sheet], ok, ok, ok, (7, None), b'log'),
            'no app and no file': ([], None, [], [], (None, None), lost), 'no file': ([sheet], ok, ok, ok, (7, 7), lost)}
        got = {}
        for what, (page, picked, home, later, pids, data) in rows.items():
            dev = types.SimpleNamespace(logcat_offset=lambda: 0, tap=lambda x, y: None)
            r = self.s34.Run(types.SimpleNamespace(dev=dev, save_evidence=lambda name: 'e'))
            answers, pid, looks = iter([x for x in (picked, home, later) if x is not None]), iter(pids), []
            r.grants = lambda why: next(answers)
            r.pid_of, r.resumed = lambda process: next(pid), lambda: 'x/.Picked'
            r.at, r.kill, r.ours = lambda a: data, looks.append, lambda: [ours + ':sharedfile']
            r.off_screen, r.start_again = lambda: looks.append('Home') or 'left', lambda: looks.append('started')
            r.hand_over = lambda: {'address': address, 'want': b'log', 'none': r.pick(address)}
            with mock.patch.object(self.s34.time, 'sleep'), mock.patch.object(self.s34.places, 'uia_nodes', lambda ctx: page):
                r.slow()
            self.assertEqual(['Home', ours], looks[:2], what)      # the wallet is off the screen before it is killed
            got[what] = (r.reds.get('s34.slow', ['green'])[0][:60], r.notes[0].message[6:46], len(looks), 's34.slow' in r.done)
        read = f'{len(lost)} bytes of 3 at the address: {lost!r}'[:60]
        none, live = 'not measured: no «Nearby Share» in the chooser'[:40], 'Nearby Share was picked; the wallet killed'[:40]
        self.assertEqual({
            'good': ('green', live, 4, True), 'no such app': ('green', none, 4, True),
            'the words of the wallet': ('green', none, 4, True),
            'picked without a grant': ('green', 'not measured: «Nearby Share» was picked and holds no grant'[:40], 4, True),
            'no grant after Home': ('green', 'not measured: «Nearby Share» holds no grant after Home'[:40], 4, True),
            'gone after Home': ('green', 'not measured: «Nearby Share» holds no grant after Home'[:40], 4, True),
            'the grant is gone': (f'{gms} holds no grant any more (held by [])', live, 3, True),
            'the app is gone': (f'{gms} did not live through it: its process 7, then None'[:60], live, 3, True),
            'no app and no file': (read, none, 3, True), 'no file': (read, live, 3, True)}, got)

    def test_the_wallet_off_the_screen(self):
        """the state is Android's own word (fixtures/s8-process-away.dumpsys.txt: the app left for another), of this process alone"""
        away = '\n'.join(fixture('s8-process-away.dumpsys.txt'))
        other = away.replace('6012:app.platurum.test.electrum/', '7001:app.platurum.test.electrum:sharedfile/')
        front = away.replace('curProcState=15', 'curProcState=2')
        self.assertEqual((15, None, 2), (self.s34.proc_state(away, 6012), self.s34.proc_state(away, 601), self.s34.proc_state(other + front, 6012)))
        got = {}
        for what, (dumps, top) in {'left': ([front, front, away], ''), 'in front': ([front] * 99, 'app.platurum.test.electrum/.A'),
                                   'behind something': ([front] * 99, 'x/.Picked'), 'not told': ([''] * 99, 'x/.Picked')}.items():
            keys, dumps = [], iter(dumps)
            dev = types.SimpleNamespace(logcat_offset=lambda: 0, keyevent=keys.append, shell=lambda cmd, **kw: next(dumps))
            r = self.s34.Run(types.SimpleNamespace(dev=dev))
            r.pid, r.resumed = 6012, lambda: top
            with mock.patch.object(self.s34.time, 'sleep'), \
                    mock.patch.object(self.s34.time, 'time', iter(range(0, 10000, 3)).__next__):
                try:
                    got[what] = (r.off_screen(), keys)
                except HarnessError as e:
                    got[what] = (str(e), keys)
        self.assertEqual({'left': ('the wallet off the screen (state 15)', ['3']),
                          'in front': ('S34: the wallet is still in front 20 s after Home (state 2)', ['3']),
                          'behind something': ('the wallet not in front, its state 2', ['3']),
                          'not told': ('the wallet not in front, its state None', ['3'])}, got)

    def test_the_look_at_the_copies(self):
        answers = iter([b'aa\nbb\nend\n', b'end\n', b'', b'run-as: no such package\n'])
        r = self.s34.Run(types.SimpleNamespace(dev=types.SimpleNamespace(logcat_offset=lambda: 0, runas=lambda cmd, **kw: next(answers))))
        self.assertEqual(({'aa', 'bb'}, set()), (r.copies(), r.copies()))
        for _ in range(2):
            with self.assertRaises(HarnessError):
                r.copies()

    def test_the_press_is_waited_for_and_told_by_its_place(self):
        """the probe answers before the GUI thread has the press (smoke 3e3e482fc-20261225-112318), then with a press elsewhere"""
        far, near = {'x': 90.0, 'y': 400.0, 't': 5.0}, {'x': 301.0, 'y': 402.0, 't': 6.5}
        answers = iter([{'taps': [], 'count': 3}, {'taps': [far], 'count': 4}, {'taps': [far, near], 'count': 5}])
        r = self.run_of(files=[], press=0)
        del r.tapped
        r.ctx.probe = types.SimpleNamespace(call=lambda cmd, since: {'result': next(answers)})
        with mock.patch.object(self.s34.time, 'sleep'):
            self.assertEqual((6.5, 5), r.tapped(3, {'text': 'Cancel', 'rect': [270, 380, 60, 40]}))

    def test_the_death_of_the_app_is_told_once(self):
        """the recorded logcat of crash-v56-426: the death of 4909 is the red of s34.alive; the deaths of the other processes
        and the JNI errors stay hits of the detectors"""
        lines = fixture('crash-v56-426-control.logcat.txt')
        pids = iter([4909, None, 4909, None, None])
        ctx = types.SimpleNamespace(
            dev=types.SimpleNamespace(logcat_offset=lambda: 0, pid=lambda: next(pids), logcat_since=lambda a, b=None: lines,
                                      stopped_pids=set()),
            judge_logcat=lambda until: None, allowlist=lambda: [], logcat_hits=[])
        r = self.s34.Run(ctx)
        r.pid = 4909
        with mock.patch.object(self.s34.time, 'sleep'):
            r.alive('at first')
            r.alive('one empty answer of adb')
            with self.assertRaises(self.s34.Stop):
                r.alive('then')
        named = {c.id: (c.ok, c.kind) for c in r.checks()}
        self.assertEqual({'s34.collecting': (False, 'missing'), 's34.shared': (False, 'missing'),
                          's34.replaced': (False, 'missing'), 's34.access': (False, 'missing'),
                          's34.cancelled': (False, 'missing'), 's34.alive': (False, 'assert'),
                          's34.slow': (False, 'missing'), 's34.killed': (False, 'missing')}, named)
        self.assertIn("then: the app's process 4909 is gone (now None): 12-05 04:04:32.716  4909  6657 F libc    : Fatal signal 6",
                      r.reds['s34.alive'][0])
        self.assertEqual([7047, 8247, 8678], detectors.deaths([l for _, l in ctx.logcat_hits], []))

    def test_an_app_started_again_is_not_the_same_app(self):
        """Android brought the app up again: a process is there, another one"""
        ctx = types.SimpleNamespace(
            dev=types.SimpleNamespace(logcat_offset=lambda: 0, pid=lambda: 5111, logcat_since=lambda a, b=None: [],
                                      stopped_pids=set()),
            judge_logcat=lambda until: None, allowlist=lambda: [], logcat_hits=[])
        r = self.s34.Run(ctx)
        r.pid = 4909
        with mock.patch.object(self.s34.time, 'sleep'), self.assertRaises(self.s34.Stop):
            r.alive('then')
        self.assertEqual(["then: the app's process 4909 is gone (now 5111): "], r.reds['s34.alive'])


class TestPaidAway(unittest.TestCase):
    """BR-738: scenarios/s35.py without a device. The addresses are the emulator's: 10.0.2.2 is 0202000A in /proc/net/tcp, the
    port 9735 is 2607"""
    maxDiff = None
    SETTINGS = 'com.android.settings/.Settings'
    LIVE, GOSSIP = ('0F02000A:C001', '777'), ('0F02000A:C002', '778')

    def setUp(self):
        self.s35 = _runner().load_scenario('S35')

    def look(self, t, **kw):
        return {'t': t, 'pid': 4909, 'frozen': False, 'hold': 'Sending a payment' if t >= 10 else None, 'conns': {self.LIVE},
                'resumed': self.SETTINGS, **kw}

    def looks(self, **at):
        """a look every 5 s for 65 s; `at`: t<seconds>={…} — what is different at that one"""
        return [self.look(t, **at.get(f't{t}', {})) for t in range(0, 66, 5)]

    def reds(self, rows):
        return {k: msg for k, (ok, msg) in rows.items() if not ok}, sorted(k for k, (ok, msg) in rows.items() if ok)

    def test_the_payee_was_paid_once(self):
        paid = {'status': 'settled', 'received_amount_sat': 40_000}
        j = self.s35.judge_paid
        self.assertEqual(({
            'twice': 'the payee\'s side 500000 → 580000 (+80000), expected +40000 once',
            'not at all': 'the payee\'s invoice is \'unpaid\' with 0 sat, expected \'settled\' with 40000; the payee\'s side 500000 → '
                          '500000 (+0), expected +40000 once',
            'still held': 'the payee\'s invoice is \'paid\' with 40000 sat, expected \'settled\' with 40000; the payee\'s side 500000 '
                          '→ 500000 (+0), expected +40000 once'}, ['once']),
            self.reds({'once': j(paid, 500_000, 540_000), 'twice': j(paid, 500_000, 580_000),
                       'not at all': j({'status': 'unpaid', 'received_amount_sat': 0}, 500_000, 500_000),
                       'still held': j({'status': 'paid', 'received_amount_sat': 40_000}, 500_000, 500_000)}))

    def test_the_outcome_before_the_return(self):
        good = {'held': 1.0, 'released': 60.4, 'known': 61.5, 'left': 30, 'front': [self.SETTINGS] * 3, 'back': 64.9, 'after': self.SETTINGS}
        j = self.s35.judge_outcome_away
        self.assertEqual(({
            'never held': 'the payment never came to the payee while the person was away',
            'not known': '30 s after the release (+60.4 s away) the payment is still in flight at the payee: the wallet does not know '
                         'the outcome while the person is away',
            'the app in front': 'the app was not away all the time: in front stood [\'app.platurum.test.electrum/.X\', '
                                '\'com.android.settings/.Settings\']',
            'nothing in front read': 'the app was not away all the time: in front stood [\'None\', \'com.android.settings/.Settings\']'},
            ['known']),
            self.reds({'known': j(good), 'never held': j({**good, 'held': None, 'released': None, 'known': None}),
                       'not known': j({**good, 'known': None}),
                       'the app in front': j({**good, 'front': [self.SETTINGS, 'app.platurum.test.electrum/.X']}),
                       'nothing in front read': j({**good, 'front': [self.SETTINGS, None]})}))

    def test_the_order_of_the_outcome_and_the_return(self):
        """measured (01a14d68b-20261226-025739): both moments, a tenth of a second each, read 45.6. They are compared whole; one
        moment is a red with its own words, in both passes"""
        at, j = self.s35.At, self.s35.judge_order
        self.assertEqual(({
            'one moment': 'the outcome and the return fall on one moment (+45.612 s): which was first is not told',
            'after the return': 'the outcome at +45.620 s came after the return at +45.612 s',
            'the app in front then': 'after the outcome at +45.601 s another app did not stand in front, but app.platurum.test.electrum/.X',
            'no look after it': 'after the outcome at +45.601 s another app did not stand in front, but None'},
            ['one tenth, not one moment', 'well before']),
            self.reds({'well before': j(at(45.6), at(48.1), self.SETTINGS),
                       'one tenth, not one moment': j(at(45.601), at(45.612), self.SETTINGS),
                       'one moment': j(at(45.612), at(45.612), self.SETTINGS),
                       'after the return': j(at(45.620), at(45.612), self.SETTINGS),
                       'the app in front then': j(at(45.601), at(45.612), 'app.platurum.test.electrum/.X'),
                       'no look after it': j(at(45.601), at(45.612), None)}))
        self.assertEqual(['45.6', '45.612'], [f'{at(45.612)}', f'{at(45.612):.3f}'])
        one = {'known': at(45.612), 'back': at(45.612), 'after': self.SETTINGS}
        first = self.s35.judge_outcome_away({'held': 1.0, 'released': 30.0, 'left': 30, 'front': [self.SETTINGS], **one})
        self.assertEqual((False, 'the outcome and the return fall on one moment (+45.612 s): which was first is not told'), first)

    def test_the_process(self):
        j = self.s35.judge_process
        self.assertEqual(({
            'frozen once': '1 of 14 looks: +15 s: frozen', 'started again': '1 of 14 looks: +65 s: pid 5111, it was 4909',
            'gone': '1 of 14 looks: +20 s: pid None, it was 4909', 'not read': '1 of 14 looks: +5 s: frozen',
            'no look': 'no look at the process'}, ['alive']),
            self.reds({'alive': j(self.looks(), 4909), 'frozen once': j(self.looks(t15={'frozen': True}), 4909),
                       'started again': j(self.looks(t65={'pid': 5111}), 4909),
                       'gone': j(self.looks(t20={'pid': None, 'frozen': None}), 4909),
                       'not read': j(self.looks(t5={'frozen': None}), 4909), 'no look': j([], 4909)}))

    def test_the_connection(self):
        j = self.s35.judge_connection
        again = {f't{t}': {'conns': {('0F02000A:C009', '901')}} for t in range(30, 66, 5)}
        self.assertEqual(({
            'made again': 'no connection to the payee outlived the time away: at +30 s the ones of the first look '
                          "([('0F02000A:C001', '777')]) were gone, there stood [('0F02000A:C009', '901')]",
            'dropped': 'no connection to the payee outlived the time away: at +40 s the ones of the first look '
                       "([('0F02000A:C001', '777')]) were gone, there stood []",
            'none': 'no look at the connections'}, ['another beside it', 'one']),
            self.reds({'one': j(self.looks()), 'another beside it': j(self.looks(t0={'conns': {self.LIVE, self.GOSSIP}})),
                       'made again': j(self.looks(**again)), 'dropped': j(self.looks(t40={'conns': set()})), 'none': j([])}))

    def test_the_connection_is_owed_while_the_payment_is_on_its_way(self):
        """measured (01a14d68b-20261226-005128): 2 s after the payment is settled the app away closes its connections itself"""
        rest = {'t65': {'conns': set(), 'hold': None}}
        held = {'t65': {'conns': set()}}
        early = {'t55': {'conns': set(), 'hold': None}, 't60': {'conns': set(), 'hold': None}, 't65': {'conns': set(), 'hold': None}}
        got = {k: (len(way), self.s35.judge_connection(way)[0]) for k, way in (
            (k, self.s35.on_its_way(self.looks(**v), 60.4)) for k, v in (('at rest', rest), ('still held', held), ('early', early)))}
        self.assertEqual({'at rest': (13, True), 'still held': (14, False), 'early': (13, False)}, got)

    def test_the_notification(self):
        j = self.s35.judge_notice
        self.assertEqual(({
            'missing once': '«Sending a payment» missing in 1 of 10 looks from +15 s to the release (at +30 s: None)',
            'another text': '«Sending a payment» missing in 1 of 10 looks from +15 s to the release (at +60 s: \'Waiting for 1 payment\')',
            'it stayed': 'the notification was still there at the return', 'no look': 'no look between +15 s and the release'},
            ['late by 10 s']),
            self.reds({'late by 10 s': j(self.looks(), 60.4, 63.0), 'missing once': j(self.looks(t30={'hold': None}), 60.4, 63.0),
                       'another text': j(self.looks(t60={'hold': 'Waiting for 1 payment'}), 60.4, 63.0),
                       'it stayed': j(self.looks(), 60.4, None), 'no look': j([], 60.4, 63.0)}))

    def test_the_page_and_the_balance(self):
        page, j = {'texts': ['Amount to send', 'Paid!'], 'buttons': ['Done']}, self.s35.judge_page
        self.assertEqual(({
            'still sending': 'the invoice page does not say «Paid!» with «Done»: [\'Payment in progress...\'], buttons []',
            'the balance as before': 'Home\'s Lightning balance 1500000 → 1500000, expected less by 40001 or 40002',
            'no balance': 'Home\'s Lightning balance 1500000 → None, expected less by 40001 or 40002'}, ['paid']),
            self.reds({'paid': j(page, 1_500_000, 1_459_998, (40_001, 40_002)),
                       'still sending': j({'texts': ['Payment in progress...'], 'buttons': []}, 1_500_000, 1_459_999, (40_001, 40_002)),
                       'the balance as before': j(page, 1_500_000, 1_500_000, (40_001, 40_002)),
                       'no balance': j(page, 1_500_000, None, (40_001, 40_002))}))

    def test_the_next_path(self):
        page = self.s35.judge_page({'texts': ['Paid!'], 'buttons': ['Done']}, 1_500_000, 1_489_999, (10_001, 10_002))
        good = {'first': 1.0, 'refused': 26.5, 'next': 28.0, 'taken': 46.5, 'known': 47.0, 'back': 50.0, 'after': self.SETTINGS, 'earned': {'first': 0, 'second': 1},
                'status': {'status': 'settled', 'received_amount_sat': 10_000}, 'c1': 10_000,
                'process': self.s35.judge_process(self.looks(), 4909), 'page': page}
        late = {**good, 'refused': None, 'next': None, 'taken': None, 'known': None}
        rows = {'good': good, 'the fee with a fraction': {**good, 'earned': {'first': 0, 'second': 2}}, 'never sent': {**late, 'first': None},
                'not refused': late, 'the app asleep, or it gave up': {**late, 'refused': 26.5}, 'finished at the return': {**good, 'known': None},
                'in one moment': {**good, 'known': 50.0}, 'taken too soon': {**good, 'taken': 46.4},
                'by the same way': {**good, 'earned': {'first': 1, 'second': 0}},
                'by neither of them': {**good, 'earned': {'first': 0, 'second': 0}}, 'twice': {**good, 'c1': 20_000},
                'frozen': {**good, 'process': self.s35.judge_process(self.looks(t30={'frozen': True}), 4909)}}
        self.assertEqual(({
            'never sent': 'the payment never came to a forwarder while the person was away',
            'not refused': 'the refusal of the first path (the payment there at +1.0 s) was not passed back by the forwarder',
            'the app asleep, or it gave up': 'the first path refused at +26.5 s and no second attempt came to the payee before the return at +50.0 s',
            'finished at the return': 'the second attempt came at +28.0 s and was not finished before the return at +50.0 s',
            'in one moment': 'the outcome and the return fall on one moment (+50.000 s): which was first is not told',
            'taken too soon': 'the payment was taken at +46.4 s, less than 20 s after the refusal at +26.5 s: a wallet that rests after '
                              'its first path was not told from one that goes on',
            'by the same way': "the forwarders earned {'first': 1, 'second': 0} sat, expected nothing by the one that refused and the fee "
                               'by the other',
            'by neither of them': "the forwarders earned {'first': 0, 'second': 0} sat, expected nothing by the one that refused and the "
                                  'fee by the other',
            'twice': "the payee: 'settled', 10000 sat, its side +20000, expected 'settled', 10000, +10000 once",
            'frozen': '1 of 14 looks: +30 s: frozen'}, ['good', 'the fee with a fraction']),
            self.reds({k: self.s35.judge_next_path(v) for k, v in rows.items()}))

    def test_a_look(self):
        """the device's answer read whole: the excerpts are the recorded ones, the table of sockets as the kernel prints it"""
        def row(local, rem, state, uid, inode):
            return f'   0: {local} {rem} {state} 00000000:00000000 00:00000000 00000000 {uid}        0 {inode} 1 0 20 4 30 10 -1'
        table = '\n'.join(['  sl  local_address rem_address   st tx_queue', row('0F02000A:C001', '0202000A:2607', '01', '10192', '777'),
                           row('0F02000A:C002', '0202000A:2607', '06', '10192', '0'), row('0F02000A:C003', '0202000A:2607', '01', '10001', '779'),
                           row('0F02000A:C004', '0202000A:C739', '01', '10192', '780')])
        fixture = os.path.join(EMU, 'fixtures', 's8-process-away.dumpsys.txt')
        with open(fixture, encoding='utf-8') as f:
            process = f.read()
        front = '  topResumedActivity=ActivityRecord{9e5 u0 com.android.settings/.Settings t12}'
        answer = '__pemu_cut__\n'.join([process, '4909\n', table + '\n', '', front])
        dev = types.SimpleNamespace(runas=lambda cmd: b'10192\n', pid=lambda: 4909, shell=lambda cmd, check=True: answer)
        sampler = self.s35.Sampler(types.SimpleNamespace(dev=dev), 9735)
        look = sampler.look()
        look.pop('t')
        self.assertEqual({'pid': 4909, 'frozen': False, 'hold': None, 'conns': {('0F02000A:C001', '777')}, 'resumed': self.SETTINGS}, look)
        dev.shell = lambda cmd, check=True: ''
        with self.assertRaises(HarnessError):
            sampler.look()


if __name__ == '__main__':
    unittest.main()
