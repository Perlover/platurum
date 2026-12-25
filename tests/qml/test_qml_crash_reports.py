"""Platurum: no crash report leaves the device (BR-13).

TestSendReportRefuses (behaviour) calls the real QEAppController.sendReport (the slot the crash dialog calls) on a
fake controller that records its signals, with BaseCrashReporter.send_report, threading.Thread and
Network.get_instance replaced by recorders (the Thread recorder never runs its target): no report is sent, no
thread is started, and the failure signal carries the literal text of plan v2 of track app-face (§4), without any
link to upstream's GitHub.

TestTheShownReportNamesTheBuild (behaviour) calls the real crashData slot on a crash reporter without its Qt object:
the shown text has the Platurum and the Electrum versions, the dict a desktop would send keeps its upstream keys
(BR-142); on a phone the shown text names the package of the build, the sent dict does not (BR-226).

TestNoSendPath is a linter (it reads product sources as text): no packaged Python module (electrum/**/*.py minus the
spec's source.exclude_dirs) calls send_report / do_post or names the crash server outside the definitions in
base_crash_reporter.py; the Material 3 crash dialog has the honest text and none of the removed send texts; no
Material 3 QML calls AppController.sendReport; qeapp.py has no GitHub issue link. Comments are skipped.
"""
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from electrum.gui.qml import qeapp
from electrum.gui.qml.qeapp import QEAppController

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SPEC = os.path.join(ROOT, 'contrib', 'android', 'buildozer_qml.spec')


class _Signal:
    def __init__(self):
        self.emitted = []

    def emit(self, *args):
        self.emitted.append(args)


class TestSendReportRefuses(unittest.TestCase):

    def test_nothing_is_sent(self):
        fake = SimpleNamespace(
            logger=mock.Mock(),
            sendingBugreport=_Signal(),
            sendingBugreportSuccess=_Signal(),
            sendingBugreportFailure=_Signal(),
            _crash_user_text='',
        )
        network = SimpleNamespace(proxy=None, asyncio_loop=object())
        threads = []

        class RecordingThread:
            def __init__(self, *args, **kwargs):
                threads.append((args, kwargs))

            def start(self):  # never runs the target
                pass

        with mock.patch.object(qeapp.BaseCrashReporter, 'send_report') as send_report, \
                mock.patch.object(qeapp.threading, 'Thread', RecordingThread), \
                mock.patch.object(qeapp.Network, 'get_instance', return_value=network):
            QEAppController.sendReport(fake, 'what I did')
        self.assertEqual(threads, [])
        self.assertEqual(send_report.call_count, 0)
        self.assertEqual(fake.sendingBugreportFailure.emitted, [('Sending crash reports is turned off in Platurum.',)])
        self.assertEqual(fake.sendingBugreportSuccess.emitted, [])
        text = fake.sendingBugreportFailure.emitted[0][0].lower()
        self.assertNotIn('github', text)
        self.assertNotIn('spesmilo', text)


class _Reporter(qeapp.BaseCrashReporter):
    """the report text of the crash reporter the app's controller inherits, without the Qt object around it"""

    def get_user_description(self):
        return ''

    def get_wallet_type(self):
        return 'standard'


class TestTheShownReportNamesTheBuild(unittest.TestCase):
    """What "Show report contents" shows (crashData of the real controller slot, its reportstring) carries the
    version of Platurum and still that of Electrum; the dict a desktop would send keeps its upstream keys (BR-142)."""

    def test_both_versions_are_shown_and_the_sent_dict_is_unchanged(self):
        try:
            raise ValueError('boom')
        except ValueError as e:
            reporter = _Reporter(type(e), e, e.__traceback__)
        with mock.patch('electrum.base_crash_reporter.get_git_version', return_value=None):
            data = QEAppController.crashData(reporter)
        shown = data['reportstring']
        self.assertIn('<li>Platurum version: 1.4.10</li>', shown)
        self.assertIn('<li>Electrum version: 4.9.0</li>', shown)
        self.assertIn('ValueError: boom', shown)
        self.assertEqual({'app_version', 'python_version', 'os', 'wallet_type', 'locale', 'description'},
                         set(data['extra']))
        self.assertEqual('4.9.0', data['extra']['app_version'])

    def test_the_shown_report_names_the_package(self):
        """BR-226 (track invoice-test-label): on a phone (its package name given by a stand-in) the shown text names the
        package after the version — the test build and the release say the same version; the dict a desktop would
        send has neither the package nor the product's name (BR-147). Literals: the two package ids of BR-20."""
        try:
            raise ValueError('boom')
        except ValueError as e:
            reporter = _Reporter(type(e), e, e.__traceback__)
        for package in ('app.platurum.test.electrum', 'app.platurum.wallet'):
            with self.subTest(package=package):
                with mock.patch('electrum.base_crash_reporter.get_git_version', return_value=None), \
                        mock.patch('electrum.platform.is_android', return_value=True), \
                        mock.patch('electrum.util.get_android_package_name', return_value=package), \
                        mock.patch('electrum.base_crash_reporter.describe_os_version', return_value='Android 15'):
                    data = QEAppController.crashData(reporter)
                self.assertIn(f'<li>Platurum version: 1.4.10</li>\n  <li>Package: {package}</li>\n',
                              data['reportstring'])
                self.assertEqual({'app_version', 'python_version', 'os', 'wallet_type', 'locale', 'description'},
                                 set(data['extra']))
                self.assertEqual([], [v for v in data['extra'].values() if 'platurum' in str(v).lower()])


def _strip_comment(line, marker):
    """The line without its comment (marker '#' or '//'), quotes respected."""
    quote = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == '\\':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in '\'"':
            quote = ch
        elif line.startswith(marker, i):
            return line[:i]
        i += 1
    return line


def code_lines(path, marker):
    with open(path, encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            code = _strip_comment(line.rstrip('\n'), marker)
            if code.strip():
                yield n, code


def spec_list(key):
    """A multi-line list value of the buildozer spec (comment lines skipped)."""
    with open(SPEC, encoding='utf-8') as f:
        lines = f.read().splitlines()
    start = next(i for i, x in enumerate(lines) if x.startswith(key + ' ='))
    items = [lines[start].split('=', 1)[1]]
    for x in lines[start + 1:]:
        if x and not x[0].isspace():
            break
        items.append(x)
    return [i.strip().rstrip(',').strip() for i in items if i.strip() and not i.strip().startswith('#')]


def packaged_python_files():
    excluded = [os.path.join(ROOT, d) + os.sep for d in spec_list('source.exclude_dirs')]
    for root, dirs, files in os.walk(os.path.join(ROOT, 'electrum')):
        if any((root + os.sep).startswith(e) for e in excluded):
            continue
        for f in files:
            if f.endswith('.py'):
                yield os.path.join(root, f)


def qml_files(*dirs):
    for d in dirs:
        for root, _dirs, files in os.walk(os.path.join(ROOT, d)):
            for f in files:
                if f.endswith('.qml'):
                    yield os.path.join(root, f)


class TestNoSendPath(unittest.TestCase):
    """linter: reads product sources as text."""

    def test_no_crash_report_sender_in_packaged_python(self):
        patterns = ('send_report(', 'do_post(', 'report_server', 'crashhub')
        allowed = {  # the definitions themselves (not callers)
            ('electrum/base_crash_reporter.py', 'report_server'),
            ('electrum/base_crash_reporter.py', 'crashhub'),
            ('electrum/base_crash_reporter.py', 'send_report('),
            ('electrum/base_crash_reporter.py', 'do_post('),
        }
        found = set()
        files = list(packaged_python_files())
        self.assertGreater(len(files), 100)  # the walk found the code base
        for path in files:
            rel = os.path.relpath(path, ROOT)
            lines = [c for _n, c in code_lines(path, '#')]
            # do_post( is also the name of the label sync's own method (plugins/labels): it counts only in a module
            # that uses the crash reporter
            uses_reporter = any('BaseCrashReporter' in c or 'base_crash_reporter' in c for c in lines)
            for code in lines:
                for p in patterns:
                    if p in code and (p != 'do_post(' or uses_reporter):
                        found.add((rel, p))
        self.assertEqual(found - allowed, set())
        self.assertFalse(any(rel.startswith('electrum/gui/qt/') for rel, _p in found))

    def test_material3_crash_dialog_says_sending_is_off(self):
        path = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'ExceptionDialog.qml')
        code = '\n'.join(c for _n, c in code_lines(path, '//'))
        self.assertIn("'Sending crash reports is turned off in this build: nothing leaves your device.'", code)
        for removed in ('you can send us a bug report', 'Please briefly describe what led to the error',
                        'Do you want to send this report?', 'Send Bug Report', 'Confirm to send bugreport?'):
            with self.subTest(removed=removed):
                self.assertNotIn(removed, code)

    def test_no_material3_qml_calls_send_report(self):
        callers = []
        for path in qml_files('electrum/gui/qml/components_m3', 'electrum/plugins/trustedcoin/qml_m3',
                              'electrum/plugins/psbt_nostr/qml_m3'):
            for n, code in code_lines(path, '//'):
                if 'sendReport' in code:
                    callers.append((os.path.relpath(path, ROOT), n))
        self.assertEqual(callers, [])

    def test_qeapp_has_no_github_issue_link(self):
        path = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'qeapp.py')
        code = '\n'.join(c for _n, c in code_lines(path, '#'))
        self.assertNotIn('GIT_REPO_ISSUES_URL', code)
        self.assertNotIn('on GitHub', code)
        self.assertNotIn('progress on', code)


if __name__ == '__main__':
    unittest.main()
