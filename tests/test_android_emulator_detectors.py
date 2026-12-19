"""Platurum (BR-640, track android-490, plan v3 D10 and D12): two guards of the emulator harness the new toolchain needs.

- TestStartupDetectors (behaviour, D10): contrib/platurum/emulator/emutest/detectors.py turns a scenario red when the
  app's log says the app runs without a part it must have: asyncio's executor of daemon workers (BR-110; run_electrum
  logs `default executor: daemon workers`, or the reason DaemonThreadPoolExecutor.install() gave — a CPython whose thread
  pool the class does not know keeps the stock executor and the closing app waits again for its jobs) or the Java glue
  of the play build's Google Drive place (`cloud: the Java glue is missing, no cloud: <error>`). The lines are typed here
  from run_electrum:518,564, electrum/util.py DaemonThreadPoolExecutor.install's two reasons and
  electrum/gui/qml/play/__init__.py:27, in the app log's form (tests/test_android_emulator_harness.py test_app_log_kinds).
- TestProbeFreezeLinter (LINTER, D12: it reads the probe files as bytes): the emulator probe
  (contrib/platurum/emulator/testkit/*.py) keeps the digest of the probe packed in the v1.4.1, v1.4.0 and v1.3.1
  emulator APKs of <main>/.apk-build/out. S26 installs that release's emulator APK before the tip's, and run.sh reuses
  it only when its build record names the same probe digest (run.sh:24-38); after BR-640's cut-over that APK cannot be
  built again (its build.sh would retag the shared builder image, so build-test-apk.sh refuses the older toolchain), so
  an edit of the probe before the 1.4.2 release gate's smoke would leave S26 no lawful previous release. The way out is
  board item BR-664 (a legacy lane building old releases in the image tagged electrum-android-builder-img-platurum-pre-br640
  on the caches kept in .apk-build/caches-pre-br640); this cell goes when S26's previous release is one built after
  BR-640. The digest is computed as run.sh:24 does (sha256sum of each file as ./<name>, sorted, then sha256 of those
  lines) and compared with the literal read from the v1.4.1 emulator APK's build record
  (Platurum-test-2026-12-19-024618-x86_64-460fe2e78-emu.txt, `emulator: yes  testkit sha256: …`).
"""
import hashlib
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)

from emutest import detectors  # noqa: E402

TESTKIT = os.path.join(EMU, 'testkit')
FROZEN_PROBE_DIGEST = '0c17e2186c2ae877dea6a0ce0fea3c6d7ae04020c2b4a7bf6e19870c1d5c83ad'


def _line(level, logger, msg):
    return f'20261219T100000.000000Z | {level:>8} | {logger} | {msg}'


class TestStartupDetectors(unittest.TestCase):
    maxDiff = None

    def test_the_executor_and_the_cloud_glue(self):
        rows = {
            'daemon workers': (_line('INFO', 'run_electrum', 'default executor: daemon workers'), []),
            "a thread pool the class does not know": (
                _line('INFO', 'run_electrum', "default executor: this Python's thread pool is not the one this class was "
                                              "written for"), ['executor']),
            'a loop with an executor already': (
                _line('INFO', 'run_electrum', 'default executor: the loop already has a default executor, or is not an '
                                              'asyncio loop this class knows'), ['executor']),
            'nothing installed (None)': (_line('INFO', 'run_electrum', 'default executor: None'), ['executor']),
            'the glue missing': (_line('WARNING', 'gui.qml.play', 'cloud: the Java glue is missing, no cloud: JavaException'),
                                 ['cloud_glue']),
            'the cloud installed': (_line('INFO', 'gui.qml.play', 'cloud: Google Drive installed'), []),
            'no Java at all (desktop)': (_line('INFO', 'gui.qml.play', 'cloud: no jnius, no cloud'), []),
        }
        got = {k: [kind for kind, _l in detectors.scan_applog([line], [])] for k, (line, _w) in rows.items()}
        self.assertEqual({k: w for k, (_l, w) in rows.items()}, got)

    def test_the_line_found_is_the_hit(self):
        bad = _line('WARNING', 'gui.qml.play', 'cloud: the Java glue is missing, no cloud: JavaException')
        lines = [_line('INFO', 'gui.qml.qeapp', 'fine'), bad, _line('INFO', 'run_electrum', 'default executor: daemon workers')]
        self.assertEqual([('cloud_glue', bad)], detectors.scan_applog(lines, []))


def probe_digest(directory):
    """run.sh:24's digest of the probe: `find . -maxdepth 1 -type f -name '*.py' -print0 | sort -z | xargs -0 sha256sum
    | sha256sum` in `directory`"""
    names = sorted('./' + n for n in os.listdir(directory)
                   if n.endswith('.py') and os.path.isfile(os.path.join(directory, n)))
    lines = ''
    for n in names:
        with open(os.path.join(directory, n[2:]), 'rb') as f:
            lines += f'{hashlib.sha256(f.read()).hexdigest()}  {n}\n'
    return hashlib.sha256(lines.encode()).hexdigest()


class TestProbeFreezeLinter(unittest.TestCase):
    """LINTER: reads contrib/platurum/emulator/testkit/*.py as bytes (see the module docstring: D12, BR-664)"""

    def test_the_probe_is_the_one_of_the_previous_releases(self):
        self.assertEqual(FROZEN_PROBE_DIGEST, probe_digest(TESTKIT))

    def test_one_byte_more_is_another_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            for n in os.listdir(TESTKIT):
                if n.endswith('.py'):
                    with open(os.path.join(TESTKIT, n), 'rb') as f, open(os.path.join(tmp, n), 'wb') as g:
                        g.write(f.read())
            with open(os.path.join(tmp, 'probe.py'), 'ab') as f:
                f.write(b'\n')
            self.assertNotEqual(FROZEN_PROBE_DIGEST, probe_digest(tmp))


if __name__ == '__main__':
    unittest.main()
