"""Platurum (BR-640, track android-490, plan v3 D10): a guard of the emulator harness the new toolchain needs.

- TestStartupDetectors (behaviour, D10): contrib/platurum/emulator/emutest/detectors.py turns a scenario red when the
  app's log says the app runs without a part it must have: asyncio's executor of daemon workers (BR-110; run_electrum
  logs `default executor: daemon workers`, or the reason DaemonThreadPoolExecutor.install() gave — a CPython whose thread
  pool the class does not know keeps the stock executor and the closing app waits again for its jobs) or the Java glue
  of the play build's Google Drive place (`cloud: the Java glue is missing, no cloud: <error>`). The lines are typed here
  from run_electrum:518,564, electrum/util.py DaemonThreadPoolExecutor.install's two reasons and
  electrum/gui/qml/play/__init__.py:27, in the app log's form (tests/test_android_emulator_harness.py test_app_log_kinds).
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)

from emutest import detectors  # noqa: E402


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


if __name__ == '__main__':
    unittest.main()
