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
Linters (they read files as TEXT — labelled each):
- TestPackagedPathLinter (N1): contrib/ is excluded from the APK by buildozer_qml.spec, and no electrum/gui/qml/testkit
  exists in the tree (untracked included).
- TestNoHostAdbLinter (N3): the host scripts never call adb; the runner refuses outside a container (behaviour).
- TestMarkerLiteralLinter (N5): the probe's files and the product tree never carry the fault-marker literal.
- TestReleaseTagBuildsThroughTheBuilderLinter: release-tag.sh builds only through build-release-apk.sh.
- TestFaultFilesLinter: every fault file of the harness loads and its anchor occurs once in the tree's file.
"""
import io
import json
import marshal
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)

from emutest import br31, detectors, faults, redact, verdict  # noqa: E402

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
            ['platurumPlantedS3', 'exception caught by crash reporter|^Traceback'])))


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
        self.assertEqual({'emutest', 'testkit', 'allowlist', 'scenario_files', 'fault_files'}, set(rec))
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
            'an unknown scenario': (('smoke', 'HEAD', 'S9'), "unknown scenario 'S9'"),
            'an unknown target': (('audit', 'HEAD', ''), 'target must be smoke or prove'),
        }.items()}
        self.assertEqual({k: (2, True) for k in got}, got)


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
                          's4-br53': 1, 's4-keys-rotated': 'harness'}, got)


if __name__ == '__main__':
    unittest.main()
