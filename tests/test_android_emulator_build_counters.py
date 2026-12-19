"""Platurum (BR-458, track emu-harness, plan v1 P10 + plan check E9, E10, E11, E20): no build but the `--emulator` test
build carries the emulator probe, and no build carries a fault of the harness — the build scripts' counters.

- TestTestScriptVerdicts (behaviour): the real contrib/platurum/build-test-apk.sh --verify-only in a temporary repository,
  a stand-in docker printing the recorded play verification of tests/test_android_variant.py (its harness section set
  per case): without --emulator the probe is refused (testkit, testkit_marker), with it required (testkit, testkit_init,
  testkit_marker); a fault marker is refused in both; a scan that read nothing (scan_control 0) and a missing line are
  refused. E20: --emulator with arm64-v8a is refused before anything is built or locked.
- TestEmulatorProbeLeavesTheClone (behaviour, review round 1 R7): the real build-test-apk.sh x86_64 --emulator in a
  temporary repository and build area, failing right after the probe is copied into the clone: the persistent clone
  keeps no electrum/gui/qml/testkit/.
- TestReleaseScriptVerdicts (behaviour): the real build-release-apk.sh --verify-only (APK and --aab) on the release
  recordings of tests/test_android_release_id.py: any probe or fault marker refused, and judged FIRST (before the
  signature and the identity: a signed recording that also carries the probe is refused as the probe).
- TestCounterCommandsOnSyntheticApks (linter + behaviour, E9/E11): the harness section of each script's verification
  container is cut out of the script TEXT and run with bash, tar and grep on synthetic APKs (their unzip by zipfile): an archive with
  the probe, one with a QML line carrying the marker, one with a .pyc whose compiled constant carries it, a clean one,
  and one whose private.tar is not an archive (the section must fail, never print 0).

Expected values are literals of plan v1 P10 and the check's edits (0 for a release; >= 1 with --emulator), never read
from the scripts' own constants.
"""
import io
import marshal
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_SCRIPT = os.path.join(ROOT, 'contrib', 'platurum', 'build-test-apk.sh')
RELEASE_SCRIPT = os.path.join(ROOT, 'contrib', 'platurum', 'build-release-apk.sh')

MARK = 'PLATURUM-' + 'FAULT'          # the fault marker (split so that this file is not itself a hit)
PROBE_MARK = 'PLATURUM-' + 'TESTKIT-PROBE'


def harness_section(text, **values):
    """the recording with its harness section's lines set to `values` (None: the line removed)"""
    lines = text.split('\n')
    for key, v in values.items():
        idx = [i for i, l in enumerate(lines) if l.startswith(key + ' ')]
        if v is None:
            for i in reversed(idx):
                del lines[i]
        else:
            assert len(idx) == 1, (key, idx)
            lines[idx[0]] = f'{key} {v}'
    return '\n'.join(lines)


def _test_recording():
    from tests.test_android_variant import RECORDED_PLAY
    out = RECORDED_PLAY.replace("application-label:'Platurum'\n", "application-label:'Test Platurum'\n")
    return out.replace("application: label='Platurum' ", "application: label='Test Platurum' ")


class _StandIn:
    def __init__(self, tmp):
        self.tmp = tmp
        self.bindir = os.path.join(tmp, 'bin')
        os.makedirs(self.bindir)
        with open(os.path.join(self.bindir, 'docker'), 'w', encoding='utf-8') as f:
            f.write('#!/bin/bash\ncase "$1" in\n    image) exit 0 ;;\n'
                    f'    run) cat "{tmp}/verify.out" ;;\n    *) exit 2 ;;\nesac\n')
        os.chmod(os.path.join(self.bindir, 'docker'), 0o755)

    def env(self, **extra):
        return {'PATH': self.bindir + os.pathsep + os.environ['PATH'], 'HOME': self.tmp, **extra}

    def output(self, text):
        with open(os.path.join(self.tmp, 'verify.out'), 'w', encoding='utf-8') as f:
            f.write(text)


class TestTestScriptVerdicts(unittest.TestCase):
    """behaviour: the real build-test-apk.sh --verify-only with a stand-in docker"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = self.tmp = self._tmp.name
        self.tree = os.path.join(tmp, 'tree')
        po = os.path.join(self.tree, 'contrib', 'platurum', 'locale', 'po')
        os.makedirs(po)
        for i in range(34):  # fork_catalogs 34 in the recording
            open(os.path.join(po, f'l{i:02d}_XX.po'), 'w').close()
        shutil.copy(TEST_SCRIPT, os.path.join(self.tree, 'contrib', 'platurum', 'build-test-apk.sh'))
        from tests.test_android_release_id import toolchain_recipes
        toolchain_recipes(self.tree)   # BR-640: the recipes the script reads its expected toolchain from
        for cmd in (['git', 'init', '-q'], ['git', 'add', '-A'],
                    ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 't']):
            subprocess.run(cmd, cwd=self.tree, check=True, capture_output=True, timeout=60)
        self.area = os.path.join(tmp, 'area')
        os.makedirs(self.area)
        open(os.path.join(self.area, 'android_debug.keystore'), 'w').close()
        os.makedirs(os.path.join(tmp, 'apk'))
        self.apk = os.path.join(tmp, 'apk', 'Platurum.apk')
        open(self.apk, 'w').close()
        self.docker = _StandIn(tmp)

    def tearDown(self):
        self._tmp.cleanup()

    def run_script(self, output, *args):
        self.docker.output(output)
        r = subprocess.run(['bash', os.path.join(self.tree, 'contrib', 'platurum', 'build-test-apk.sh'), *args],
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                           env=self.docker.env(PLATURUM_BUILD_DIR=self.area,
                                               PLATURUM_LOCK=os.path.join(self.tmp, 'lock')))
        return r.returncode, r.stdout + r.stderr

    def verify(self, output, emulator=False):
        args = ['--variant', 'play'] + (['--emulator'] if emulator else []) + ['--ref', 'HEAD', '--verify-only', self.apk]
        return self.run_script(output, *args)

    def test_without_emulator(self):
        rec = _test_recording()
        rows = {
            'clean': (rec, 0, 'verify OK'),
            'the probe packed': (harness_section(rec, testkit=2), 1, 'testkit 2: the emulator probe'),
            "the probe's marker packed elsewhere": (harness_section(rec, testkit_marker=1), 1, 'testkit_marker 1'),
            'a fault marker': (harness_section(rec, fault_markers=1), 1, 'fault_markers 1: a fault of the emulator harness'),
            'a scan that read nothing': (harness_section(rec, scan_control=0), 1, 'scan_control 0'),
            'no testkit line': (harness_section(rec, testkit=None), 1, "printed no 'testkit' line"),
            'no fault_markers line': (harness_section(rec, fault_markers=None), 1, "printed no 'fault_markers' line"),
            'no scan_control line': (harness_section(rec, scan_control=None), 1, "printed no 'scan_control' line"),
        }
        got = {k: (lambda rc_out: (rc_out[0], text in rc_out[1]))(self.verify(o)) for k, (o, _rc, text) in rows.items()}
        want = {k: (rc, True) for k, (_o, rc, _t) in rows.items()}
        self.assertEqual(want, got)

    def test_with_emulator(self):
        rec = _test_recording()
        probe = harness_section(rec, testkit=2, testkit_init=1, testkit_marker=1)
        rows = {
            'the probe packed': (probe, 0, 'verify OK'),
            'no probe': (rec, 1, 'testkit 0: --emulator'),
            'the probe without its __init__': (harness_section(probe, testkit_init=0), 1, 'testkit_init 0'),
            'no marker in the archive': (harness_section(probe, testkit_marker=0), 1, 'testkit_marker 0: --emulator'),
            'a fault marker': (harness_section(probe, fault_markers=1), 1, 'fault_markers 1'),
        }
        got = {k: (lambda rc_out: (rc_out[0], text in rc_out[1]))(self.verify(o, emulator=True))
               for k, (o, _rc, text) in rows.items()}
        want = {k: (rc, True) for k, (_o, rc, _t) in rows.items()}
        self.assertEqual(want, got)

    def test_e20_emulator_is_x86_64_only(self):
        rc, out = self.run_script(_test_recording(), 'arm64-v8a', '--emulator', '--ref', 'HEAD')
        self.assertEqual((1, True, False), (rc, '--emulator builds only x86_64' in out, 'take lock' in out))


class TestEmulatorProbeLeavesTheClone(unittest.TestCase):
    """behaviour (review round 1 R7, its cell owed by round 2): the real build-test-apk.sh x86_64 --emulator, run from a
    temporary repository (the script copied in byte for byte, a probe of two files beside it as
    contrib/platurum/emulator/testkit/) into a temporary build area with a stand-in docker. The repository has no
    contrib/android/, so the run fails at the step right after the probe is copied into the clone; the persistent clone
    must not keep the probe (a build.sh started by hand in it afterwards would pack it)."""

    PROBE = {'__init__.py': "TESTKIT_CELL = 'invented'\n", 'probe.py': 'def tree():\n    return []\n'}

    def test_r7_a_failed_emulator_build_leaves_no_probe_in_the_clone(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, 'tree')
            os.makedirs(os.path.join(tree, 'contrib', 'platurum', 'emulator', 'testkit'))
            os.makedirs(os.path.join(tree, 'electrum', 'gui', 'qml'))     # the probe's parent in the clone
            with open(os.path.join(tree, 'electrum', 'gui', 'qml', '__init__.py'), 'w') as f:
                f.write('')
            for n, body in self.PROBE.items():
                with open(os.path.join(tree, 'contrib', 'platurum', 'emulator', 'testkit', n), 'w') as f:
                    f.write(body)
            shutil.copy(TEST_SCRIPT, os.path.join(tree, 'contrib', 'platurum', 'build-test-apk.sh'))
            for cmd in (['git', 'init', '-q'], ['git', 'add', '-A'],
                        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 't']):
                subprocess.run(cmd, cwd=tree, check=True, capture_output=True, timeout=60)
            area = os.path.join(tmp, 'area')
            os.makedirs(area)
            open(os.path.join(area, 'android_debug.keystore'), 'w').close()
            docker = _StandIn(tmp)
            r = subprocess.run(['bash', os.path.join(tree, 'contrib', 'platurum', 'build-test-apk.sh'), 'x86_64', '--emulator',
                                '--ref', 'HEAD'], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                               env=docker.env(PLATURUM_BUILD_DIR=area, PLATURUM_LOCK=os.path.join(tmp, 'lock')))
            out = r.stdout + r.stderr
            clone = os.path.join(area, 'src')
            probe = os.path.join(clone, 'electrum', 'gui', 'qml', 'testkit')
            got = {
                'exit': r.returncode,
                'the probe copied into the clone (files)': re.findall(r'^probe: (\d+) files, sha256 ', out, re.M),
                'the step the run failed at': re.findall(r"FAILED at step '([^']*)'", out),
                'the clone kept, checked out at the ref': os.path.isfile(os.path.join(clone, 'contrib', 'platurum',
                                                                                     'build-test-apk.sh')),
                'the probe left in the clone': sorted(os.listdir(probe)) if os.path.exists(probe) else None,
            }
        self.assertEqual({'exit': 1, 'the probe copied into the clone (files)': ['2'],
                          'the step the run failed at': ['check the clone builds the Platurum test identity'],
                          'the clone kept, checked out at the ref': True, 'the probe left in the clone': None}, got)


class TestReleaseScriptVerdicts(unittest.TestCase):
    """behaviour: the real build-release-apk.sh --verify-only (APK, --aab) on the recorded release verifications, through
    the stand-in docker of tests/test_android_release_id.py (TestReleaseAabVerifyOnly._run)"""

    def test_apk_and_bundle(self):
        from tests.test_android_release_id import RELEASE_VERIFY_OUT, TestReleaseAabVerifyOnly, aab_verify_out
        apk_rec = RELEASE_VERIFY_OUT.format(catalogs=3)
        aab_rec = aab_verify_out()
        self.assertEqual(1, apk_rec.count('v1_sig_entries 0\n'))
        signed = apk_rec.replace('v1_sig_entries 0\n', 'v1_sig_entries 2\n')
        rows = {
            'apk clean': ((), apk_rec, 0, 'verify OK'),
            'apk with the probe': ((), harness_section(apk_rec, testkit=1), 1, 'testkit 1: the emulator probe'),
            'apk with the marker of the probe': ((), harness_section(apk_rec, testkit_marker=2), 1, 'testkit_marker 2'),
            'apk with a fault': ((), harness_section(apk_rec, fault_markers=3), 1, 'fault_markers 3: a fault'),
            'apk, a scan that read nothing': ((), harness_section(apk_rec, scan_control=0), 1, 'scan_control 0'),
            'apk without the line': ((), harness_section(apk_rec, fault_markers=None), 1, "printed no 'fault_markers' line"),
            'a signed apk with the probe: the probe first': ((), harness_section(signed, testkit=1), 1,
                                                              'testkit 1: the emulator probe'),
            'bundle clean': (('--aab',), aab_rec, 0, 'verify OK'),
            'bundle with the probe': (('--aab',), harness_section(aab_rec, testkit=4), 1, 'testkit 4: the emulator probe'),
            'bundle with a fault': (('--aab',), harness_section(aab_rec, fault_markers=1), 1, 'fault_markers 1: a fault'),
            'bundle without the line': (('--aab',), harness_section(aab_rec, testkit=None), 1, "printed no 'testkit' line"),
        }
        got, want = {}, {}
        with tempfile.TemporaryDirectory() as tmp:
            for label, (kind, output, rc, text) in rows.items():
                r = TestReleaseAabVerifyOnly._run(None, tmp, output, kind)
                got[label] = (r.returncode, text in r.stdout + r.stderr)
                want[label] = (rc, True)
        self.assertEqual(want, got)


def section(script_path):
    """linter: the lines of the verification container between `### harness (BR-458)` and the next `echo "###` of the
    script's TEXT, with /tmp/ moved into a directory of the cell"""
    with open(script_path, encoding='utf-8') as f:
        text = f.read()
    m = re.search(r'\n([ \t]*)echo "### harness \(BR-458\)"\n(.*?)\n[ \t]*echo "### ', text, re.S)
    assert m, 'no harness section'
    return m.group(2)


def synthetic_apk(path, entries, *, raw_private=None, dex=b'dex\n'):
    """an APK-shaped zip: assets/private.tar (a gzip tar of `entries`, or the bytes raw_private) and classes.dex"""
    if raw_private is None:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as t:
            for name, data in entries.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
        raw_private = buf.getvalue()
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('assets/private.tar', raw_private)
        z.writestr('classes.dex', dex)


def pyc(source):
    return b'\x00' * 16 + marshal.dumps(compile(source, 'x.py', 'exec'))


class TestCounterCommandsOnSyntheticApks(unittest.TestCase):
    """linter (the commands are cut out of the scripts' text) + behaviour (they run, on host tools, on synthetic APKs)"""

    # ELECTRUM_VERSION: the name scan_control counts, packed by every build (review round 1 R5)
    BASE = {'electrum/version.pyc': pyc("ELECTRUM_VERSION = '4.8.4'\n"),
            'electrum/gui/qml/components_m3/HomeTab.qml': b'Item {\n    width: 10\n}\n'}

    def counts(self, script, apk):
        with tempfile.TemporaryDirectory() as tmp:
            body = section(script).replace('/tmp/', tmp + '/')
            os.makedirs(os.path.join(tmp, 'dex'))
            with zipfile.ZipFile(apk) as z:   # the containers' unzip, done here by zipfile (no unzip in the test image)
                with open(os.path.join(tmp, 'dex', 'classes.dex'), 'wb') as f:
                    f.write(z.read('classes.dex'))
                with open(os.path.join(tmp, 'private.tar'), 'wb') as f:
                    f.write(z.read('assets/private.tar'))
            r = subprocess.run(['bash', '-c', 'set -euo pipefail\ncd "$1"\n' + body, 'section', tmp],
                               capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return {'exit': r.returncode}
        return {k: int(v) for k, v in re.findall(r'^(\w+) (\d+)$', r.stdout, re.M)}

    def test_each_case_in_both_scripts(self):
        cases = {
            'clean': (dict(self.BASE), None),
            'the probe': ({**self.BASE, 'electrum/gui/qml/testkit/__init__.pyc':
                           pyc(f"TESTKIT_BUILD_MARKER = '{PROBE_MARK}'\n")}, None),
            'a QML fault': ({**self.BASE, 'electrum/gui/qml/components_m3/HomeTab.qml':
                             f'Item {{\n    width: 1 /* {MARK} x */\n}}\n'.encode()}, None),
            'a Python fault (.pyc)': ({**self.BASE, 'electrum/gui/qml/qewallet.pyc':
                                       pyc(f"def f():\n    _platurum_fault = '{MARK} y'\n    return 1\n")}, None),
            'a dex carrying the marker': (dict(self.BASE), f'dex {MARK} z\n'.encode()),
        }
        got = {}
        with tempfile.TemporaryDirectory() as tmp:
            for script in (TEST_SCRIPT, RELEASE_SCRIPT):
                for label, (entries, dex) in cases.items():
                    apk = os.path.join(tmp, 'a.apk')
                    synthetic_apk(apk, entries, **({'dex': dex} if dex else {}))
                    c = self.counts(script, apk)
                    got[(os.path.basename(script), label)] = (
                        c.get('testkit', -1) >= 1, c.get('testkit_marker', -1) >= 1, c.get('fault_markers', -1) >= 1,
                        c.get('scan_control', -1) >= 1)
                apk = os.path.join(tmp, 'b.apk')
                synthetic_apk(apk, {}, raw_private=b'not an archive at all\n' * 4)
                got[(os.path.basename(script), 'private.tar not an archive')] = self.counts(script, apk).get('exit', 0) != 0
        want = {}
        for s in ('build-test-apk.sh', 'build-release-apk.sh'):
            want[(s, 'clean')] = (False, False, False, True)
            want[(s, 'the probe')] = (True, True, False, True)
            want[(s, 'a QML fault')] = (False, False, True, True)
            want[(s, 'a Python fault (.pyc)')] = (False, False, True, True)
            want[(s, 'a dex carrying the marker')] = (False, False, True, True)
            want[(s, 'private.tar not an archive')] = True
        self.assertEqual(want, got)


if __name__ == '__main__':
    unittest.main()
