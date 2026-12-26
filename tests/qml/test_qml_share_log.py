import hashlib
import hmac
import os
import pathlib
import tempfile
import threading
import unittest

from electrum import SimpleConfig
from electrum.logging import get_logger
from electrum.gui.qml import qeapp

NODE = '03' + 'ab' * 32


class _Signal:
    def __init__(self):
        self.calls = []
        self.event = threading.Event()

    def emit(self, *args):
        self.calls.append(args)
        self.event.set()


class _App:
    MAX_SHARED_LOG_SIZE = 1_000_000

    def __init__(self, config):
        self.config = config
        self.logger = get_logger('test_qml_share_log')
        self.userNotify = _Signal()
        self._fullLogReady = _Signal()
        self._log_run = None
        self._log_run_lock = threading.Lock()
        self._ended_log_runs = []
        self.saved = []  # (filename, text) of the files put into Downloads

    def isAndroid(self):
        return True

    _start_log_run = qeapp.QEAppController._start_log_run
    _work_on_log = qeapp.QEAppController._work_on_log
    _make_log_file = qeapp.QEAppController._make_log_file

    def share(self) -> str:
        """the product's slot and its thread, on a phone with Android 15 where a file can be put into Downloads:
        the text of the file"""
        from unittest import mock
        with mock.patch.object(qeapp, 'systemSdkVersion', 35, create=True), \
                mock.patch.object(qeapp, '_save_text_to_downloads',
                                  lambda filename, text, each: self.saved.append((filename, text)) or
                                  qeapp._SavedFile('content://1', '/copies/1/log.txt')):
            qeapp.QEAppController.shareLogFile(self)
            assert self._fullLogReady.event.wait(30)
        (run,) = self._ended_log_runs
        assert run.message == '', run.message
        ((_filename, text),) = self.saved
        return text


class TestShareLogFile(unittest.TestCase):
    """What the Share button produces, through the app's own slot."""

    def _share(self, path) -> str:
        app = self._app = _App(SimpleConfig({'electrum_path': path}))
        return app.share()

    def test_the_same_labels_in_every_share_also_after_a_restart(self):
        with tempfile.TemporaryDirectory() as path:
            logs = pathlib.Path(path) / 'logs'
            logs.mkdir(parents=True)
            (logs / 'electrum_log_20261116T000000Z_1.log').write_text(
                f'20261116T015645.543541Z |     INFO | lnworker.LNWallet.[w] | error reported by {NODE}. '
                'htlc failed at edge 3 of 4 (channel 700123x456x7)\n'
                '20261116T015645.543542Z |     INFO | gui.qml.qeinvoice | paying the rent\n', encoding='utf-8')
            first = self._share(path)
            self.assertNotIn(NODE[:10], first)
            self.assertNotIn('rent', first)
            # labelled with the key of this installation, kept in its config
            key = bytes.fromhex(self._app.config.LOGS_SHARING_KEY)
            node_label = hmac.new(key, f'node:{NODE[:10]}'.encode(), hashlib.sha256).hexdigest()[:8]
            self.assertIn(f'error reported by <node {node_label}>', first)
            self.assertEqual(first, self._share(path))  # a new config object, as after a restart
            with tempfile.TemporaryDirectory() as other:  # another installation: another key
                (pathlib.Path(other) / 'logs').mkdir(parents=True)
                (pathlib.Path(other) / 'logs' / logs.joinpath('electrum_log_20261116T000000Z_1.log').name).write_text(
                    (logs / 'electrum_log_20261116T000000Z_1.log').read_text(encoding='utf-8'), encoding='utf-8')
                self.assertNotEqual(first, self._share(other))


class TestTheSharedLogNamesTheBuild(unittest.TestCase):
    """The header the app writes at the start of a log file (the real _log_versions, through set_file_logging), as the
    Share button hands it on: the version of Platurum and that of Electrum (BR-142)."""

    def test_the_shared_file_has_both_versions(self):
        from electrum import logging as electrum_logging
        if electrum_logging.get_logfile_path() is not None:
            raise unittest.SkipTest('the test process writes logs to a file already')
        with tempfile.TemporaryDirectory() as path:
            config = SimpleConfig({'electrum_path': path})
            electrum_logging.set_file_logging(config, True)
            try:
                shared = share_log_file(path)
            finally:
                electrum_logging.set_file_logging(config, False)
        lines = [line.split(' | ', 3)[3] for line in shared.splitlines() if ' | logging | ' in line]
        self.assertIn('Platurum version: 1.4.11', lines)
        self.assertIn('Electrum version: 4.9.0 - https://electrum.org - https://github.com/spesmilo/electrum', lines)

    def test_the_shared_file_names_the_test_package(self):
        """BR-226 (track invoice-test-label): the shared file of a test build (its package name given by a stand-in for
        the phone) says which build wrote it, after the version. Literal: the test package id of BR-20."""
        from electrum import logging as electrum_logging
        if electrum_logging.get_logfile_path() is not None:
            raise unittest.SkipTest('the test process writes logs to a file already')
        from unittest import mock
        with tempfile.TemporaryDirectory() as path:
            config = SimpleConfig({'electrum_path': path})
            with mock.patch('electrum.platform.is_android', return_value=True), \
                    mock.patch('electrum.util.get_android_package_name', return_value='app.platurum.test.electrum'), \
                    mock.patch('electrum.logging.describe_os_version', return_value='Android 15 on a phone'):
                electrum_logging.set_file_logging(config, True)
            try:
                shared = share_log_file(path)
            finally:
                electrum_logging.set_file_logging(config, False)
        lines = [line.split(' | ', 3)[3] for line in shared.splitlines() if ' | logging | ' in line]
        i = lines.index('Platurum version: 1.4.11')
        self.assertEqual('Platurum package: app.platurum.test.electrum', lines[i + 1])


class TestNetworkChannelCount(unittest.TestCase):

    def test_network_screen_shows_the_usable_channels(self):
        from unittest import mock
        from electrum.gui.qml.qenetwork import QENetwork
        fake = mock.Mock(_gossipDbNodes=0, _gossipDbChannels=0, _gossipDbPolicies=0)
        QENetwork.on_event_channel_db(fake, 11500, 37000, 48000, 26500)
        self.assertEqual(26500, fake._gossipDbChannels)  # not the 37000 with the ones about to get pruned
        self.assertEqual(11500, fake._gossipDbNodes)
        fake.gossipUpdated.emit.assert_called_once_with()


# ---------------------------------------------------------------------------------------------------------------------
# Platurum (BR-95): "Share log file" and the file it makes do not change when "Share full log file" is added.

GOLDEN_KEY = 'a1' * 32
GOLDEN_NODE_A = '03' + 'ab' * 32
GOLDEN_NODE_B = '02' + 'cd' * 32
GOLDEN_OLDER_LOG = (
    '20261115T101500.000001Z |     INFO | lnworker.LNWallet.[savings] | sent htlc 7 over 812345x1200x1: '
    'amount=250000 msat\n'
    '20261115T101500.000002Z |    DEBUG | gui.qml.qeinvoice | invoice from key 5f: paying the rent\n'
)
GOLDEN_NEWER_LOG = (
    '20261116T015645.543541Z |     INFO | lnworker.PaySession.[d9f3aa74-419e] | '
    f'error reported by {GOLDEN_NODE_A}. htlc failed at edge 2 of 3 (channel 812345x1200x1)\n'
    '20261116T015645.543542Z |     INFO | lnrouter.LNPathFinder | found a path. '
    f'route: {GOLDEN_NODE_B[:10]} -[700123x456x7 fee=1000msat]-> {GOLDEN_NODE_A[:10]}\n'
    f'20261116T015645.543543Z |    DEBUG | lnpeer.Peer.[savings, {GOLDEN_NODE_B[:10]}-1a2b3c4d] | Received INIT\n'
    '20261116T015645.543544Z |     INFO | wallet.Standard_Wallet.[savings] | adding tx for '
    'bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4\n'
    '20261116T015645.543545Z |     INFO | logging | Electrum version: 4.8.4 - https://electrum.org - '
    'https://github.com/spesmilo/electrum\n'
    '20261116T015645.543546Z |    ERROR | lnworker.LNWallet.[savings] | Exception in pay_to_node: PaymentFailure()\n'
    'Traceback (most recent call last):\n'
    '  File "electrum/lnworker.py", line 2938, in pay_to_node\n'
    "PaymentFailure: Giving up after 3 attempts to bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4\n"
)
# recorded on 250b7e8d7, before any product line of the full log was written (the text beside its digest, so that a
# difference can be read)
GOLDEN_SHARED = (
    '20261115T101500.000001Z |     INFO | lnworker.LNWallet.[<wallet 5cb305c2>] | sent htlc 7 over '
    '<our channel 1a3d997c>: amount=250000 msat\n'
    '20261116T015645.543541Z |     INFO | lnworker.PaySession.[<payment ccc8a933>] | error reported by '
    '<node 71f4fa60>. htlc failed at edge 2 of 3 (channel <our channel 1a3d997c>)\n'
    '20261116T015645.543542Z |     INFO | lnrouter.LNPathFinder | found a path. route: <our node b8813c06> '
    '-[<our channel 75a744f0> fee=1000msat]-> <node 71f4fa60>\n'
    '20261116T015645.543543Z |    DEBUG | lnpeer.Peer.[<wallet 5cb305c2>, <our node b8813c06>-1a2b3c4d] | '
    'Received INIT\n'
    '20261116T015645.543545Z |     INFO | logging | Electrum version: 4.8.4 - https://electrum.org - '
    'https://github.com/spesmilo/electrum\n'
    '20261116T015645.543546Z |    ERROR | lnworker.LNWallet.[<wallet 5cb305c2>] | Exception in pay_to_node: '
    'PaymentFailure()\n'
    'Traceback (most recent call last):\n'
    '  File "electrum/lnworker.py", line 2938, in pay_to_node\n'
    'PaymentFailure: Giving up after 3 attempts to <address 35203eb1>\n'
)
GOLDEN_SHA256 = '0bfe6a26ebe2090e039ce74094199f895fd3f514ff3810c46beebfb64d4d9018'


def write_golden_logs(path) -> pathlib.Path:
    logs = pathlib.Path(path) / 'logs'
    logs.mkdir(parents=True)
    (logs / 'electrum_log_20261115T000000Z_1.log').write_text(GOLDEN_OLDER_LOG, encoding='utf-8')
    (logs / 'electrum_log_20261116T000000Z_2.log').write_text(GOLDEN_NEWER_LOG, encoding='utf-8')
    return logs


def share_log_file(path) -> str:
    """The text "Share log file" hands to the system, through the app's own slot, with the key of GOLDEN_KEY and a
    home directory that no fixture names (the redactor replaces the home directory in the text)."""
    from unittest import mock
    app = _App(SimpleConfig({'electrum_path': path, 'logs_sharing_key': GOLDEN_KEY}))
    with mock.patch.dict('os.environ', {'HOME': '/home-of-no-fixture'}):
        return app.share()


class TestTheAnonymisedFileIsUnchanged(unittest.TestCase):

    def test_the_file_of_share_log_file_is_the_one_recorded_before_the_full_log_existed(self):
        with tempfile.TemporaryDirectory() as path:
            write_golden_logs(path)
            shared = share_log_file(path)
        self.assertEqual(GOLDEN_SHARED, shared)
        self.assertEqual(GOLDEN_SHA256, hashlib.sha256(shared.encode('utf-8')).hexdigest())

    def test_collecting_the_full_log_first_changes_neither_the_file_nor_the_stored_key(self):
        with tempfile.TemporaryDirectory() as path:
            write_golden_logs(path)
            config = SimpleConfig({'electrum_path': path})
            self.assertIsNotNone(qeapp._collect_full_log(config, max_size=1_000_000))
            self.assertEqual({}, {k: v for k, v in config.user_config.items() if 'log' in k})  # no key was made
            self.assertEqual(GOLDEN_SHARED, share_log_file(path))


# ---------------------------------------------------------------------------------------------------------------------
# Platurum (BR-95): what "Share full log file" collects.

# the list of the test builds of Electrum, copied from their source (electrum-routing, 9e9418a87, qeapp.py)
ROUTING_LOG_PATTERNS = (
    'UPDATE_FAIL_HTLC', 'error reported by', 'report ', 'pay_to_node', 'pay_invoice', 'trying split',
    'rejecting route', 'payment failure', 'Giving up', 'gossip_db status', 'suggest_split',
    'requesting channel graph', 'Received ', 'Deleting ', 'ignoring its channel range',
    'sent htlc', 'htlc failed', 'htlc succeeded', 'found a path', 'applied channel update',
    'path finding with the penalties', 'no path found within the fee budget', 'within the budget.',
    'is likely offline',
    'on gossip', 'gossip backlog', 'lost all gossip peers', 'query_short_channel_ids timed out',
    'woken up in the background', 'node announcements with an invalid signature', 'no gossip from our peers',
    'does not respond. disconnecting', 'gossip sync tick failed',
    'liquidity hints of earlier sessions', 'the liquidity hints', 'pausing gossip', 'resuming gossip', 'chain tip')
NOT_ROUTING_LOG = ('received INIT', 'Giving  up', 'the crash reports', 'chain  tip', 'gossip_db: status',
                   'liquidity hints', 'sent an htlc', 'adding tx', 'connection established')
HEADER = (
    'Platurum full log. NOT anonymised: addresses, transactions, amounts, nodes, channels, invoices, links, servers '
    'and the names of the wallets are as the app logged them.\n'
    'Cut out, and marked where it was: private keys (<private key removed>, <private keys removed>), '
    'every LNURL link (lnurl1..., lnurlw://..., and the path of the web links the LNURL code logs) '
    '(<lnurl removed>), the k1 values of LNURL (<lnurl secret removed>), the password of a proxy '
    '(<password removed>).\n'
    '===== Part 1 of 2: the lines about Lightning payments and gossip, from the newest 15 log files '
    '(they may be repeated in Part 2) =====\n')
SEPARATOR = '===== Part 2 of 2: the end of the whole log, every line =====\n'
# the lines of GOLDEN_OLDER_LOG and GOLDEN_NEWER_LOG that hold one of the patterns, picked by hand: sent htlc; error
# reported by; found a path; "Received "; pay_to_node (the entry, and the line of its traceback); Giving up
GOLDEN_PART_1 = (
    GOLDEN_OLDER_LOG.splitlines(keepends=True)[0]
    + ''.join(GOLDEN_NEWER_LOG.splitlines(keepends=True)[i] for i in (0, 1, 2, 5, 7, 8)))


def _log(message: str, n: int = 0) -> str:
    return f'20261116T0156{n % 60:02d}.{n:06d}Z |     INFO | lnworker.LNWallet.[w] | {message}\n'


class TestCollectRoutingLog(unittest.TestCase):
    """The collector of the test builds of Electrum, ported as it was: which lines it keeps, of which files."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.logs = pathlib.Path(self._dir.name)

    def _file(self, name: str, text: str, mtime: int = 1_000_000) -> None:
        (self.logs / name).write_text(text, encoding='utf-8')
        os.utime(self.logs / name, (mtime, mtime))

    def test_a_line_with_any_of_the_patterns_is_kept_and_no_other(self):
        kept = [_log(f'a {pattern} b', n) for n, pattern in enumerate(ROUTING_LOG_PATTERNS)]
        dropped = [_log(f'a {text} b', 100 + n) for n, text in enumerate(NOT_ROUTING_LOG)]
        mixed = []
        for n, line in enumerate(kept):
            mixed.append(line)
            mixed.append(dropped[n % len(dropped)])
        self._file('electrum_log_20261116T000000Z_1.log', ''.join(mixed))
        self.assertEqual(''.join(kept), qeapp._collect_routing_log(str(self.logs)))
        self.assertEqual((38, 38), (len(ROUTING_LOG_PATTERNS), len(set(ROUTING_LOG_PATTERNS))))

    def test_the_newest_fifteen_files_by_their_time_oldest_first(self):
        for k in range(16):  # the times are not in the order of the names
            self._file(f'electrum_log_{k:02d}.log' if k != 9 else 'other.log.1', _log(f'sent htlc {k}'),
                       mtime=1_000_000 + (k * 7) % 16)
        # file k has the time (7k mod 16): file 0 is the oldest and is left out; then the times 1 to 15
        expected = [7, 14, 5, 12, 3, 10, 1, 8, 15, 6, 13, 4, 11, 2, 9]
        self.assertEqual(''.join(_log(f'sent htlc {k}') for k in expected), qeapp._collect_routing_log(str(self.logs)))

    def test_a_long_result_keeps_its_end_from_a_whole_line(self):
        self._file('a.log', ''.join(f'L{n:03d} sent htlc\n' for n in range(10)))  # lines of 15 characters
        self.assertEqual('L008 sent htlc\nL009 sent htlc\n',
                         qeapp._collect_routing_log(str(self.logs), max_output=40))

    def test_a_big_file_is_read_from_its_end_from_a_whole_line(self):
        self._file('a.log', ''.join(f'L{n:03d} sent htlc\n' for n in range(10)), mtime=1_000_000)
        self._file('b.log', 'L100 sent htlc\n', mtime=1_000_001)
        self.assertEqual('L008 sent htlc\nL009 sent htlc\nL100 sent htlc\n',
                         qeapp._collect_routing_log(str(self.logs), max_read_per_file=40))

    def test_without_such_lines_it_says_so(self):
        self._file('a.log', _log('adding tx'))
        self.assertEqual(f'no matching log lines yet (log dir: {self.logs})',
                         qeapp._collect_routing_log(str(self.logs)))

    def test_its_limits_are_those_of_the_last_test_build(self):
        import inspect
        defaults = {name: p.default for name, p in inspect.signature(qeapp._collect_routing_log).parameters.items()
                    if p.default is not inspect.Parameter.empty}
        self.assertEqual({'max_files': 15, 'max_read_per_file': 8_000_000, 'max_output': 6_000_000}, defaults)


def _reference_collect_routing_log(
    log_dir: str, *,
    max_files: int = 15,
    max_read_per_file: int = 8_000_000,
    max_output: int = 6_000_000,
) -> str:
    """The collector of the test builds of Electrum, its body copied as it is from their source (electrum-routing,
    9e9418a87, electrum/gui/qml/qeapp.py; `re` and `time` are imported here, as that file imports them): the
    reference the product's collector must answer like, for any logs and any limits."""
    import glob
    import re
    import time
    pattern = re.compile('|'.join(re.escape(p) for p in (
        'UPDATE_FAIL_HTLC', 'error reported by', 'report ', 'pay_to_node', 'pay_invoice', 'trying split',
        'rejecting route', 'payment failure', 'Giving up', 'gossip_db status', 'suggest_split',
        'requesting channel graph', 'Received ', 'Deleting ', 'ignoring its channel range',
        'sent htlc', 'htlc failed', 'htlc succeeded', 'found a path', 'applied channel update',
        'path finding with the penalties', 'no path found within the fee budget', 'within the budget.',
        'is likely offline',
        'on gossip', 'gossip backlog', 'lost all gossip peers', 'query_short_channel_ids timed out',
        'woken up in the background', 'node announcements with an invalid signature', 'no gossip from our peers',
        'does not respond. disconnecting', 'gossip sync tick failed',
        'liquidity hints of earlier sessions', 'the liquidity hints', 'pausing gossip', 'resuming gossip', 'chain tip')))
    files = sorted(glob.glob(os.path.join(log_dir, '*.log*')), key=os.path.getmtime, reverse=True)[:max_files]
    lines = []  # oldest first
    for fn in reversed(files):
        try:
            with open(fn, 'rb') as f:
                size = os.path.getsize(fn)
                if size > max_read_per_file:
                    f.seek(size - max_read_per_file)
                    f.readline()  # skip the partial line
                data = f.read()
        except OSError:
            continue
        for i, line in enumerate(data.decode('utf-8', 'replace').splitlines(keepends=True)):
            if pattern.search(line):
                lines.append(line)
            if i % 2000 == 0:
                time.sleep(0.001)  # let the GUI thread run
    text = ''.join(lines)
    if len(text) > max_output:
        text = text[-max_output:]
        text = text[text.find('\n') + 1:]  # start at a whole line
    return text or f'no matching log lines yet (log dir: {log_dir})'


class TestTheCollectorAnswersAsTheTestBuilds(unittest.TestCase):
    """BR-95, fix round 1 (A-F3): the product's collector drops, while it reads, the lines that can no longer be in
    its answer. Its answer is that of the collector of the test builds (the reference above), and it holds less."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.logs = pathlib.Path(self._dir.name)

    def _files(self, *texts: str) -> None:
        for n, text in enumerate(texts):
            (self.logs / f'electrum_log_{n:02d}.log').write_bytes(text.encode('utf-8'))
            os.utime(self.logs / f'electrum_log_{n:02d}.log', (1_000_000 + n, 1_000_000 + n))

    def _both(self, **limits):
        return (_reference_collect_routing_log(str(self.logs), **limits),
                qeapp._collect_routing_log(str(self.logs), **limits))

    def test_the_same_answer_whatever_the_limit_cuts(self):
        # three files, lines of different lengths, a line without a pattern, a wide character, a line that is not
        # ended, a line ended in another way than by a line feed
        self._files('L00 sent htlc\nL01 adding tx\nL02 sent htlc, a longer line of this file\n',
                    'L10 sent htlc \U0001F642 wide\nL11 sent htlc\rL12 sent htlc \u0436\n\nL13 sent htlc x\n',
                    'L20 sent htlc\nL21 sent htlc and more\nL22 sent htlc, not ended')
        whole = ('L00 sent htlc\nL02 sent htlc, a longer line of this file\n'
                 'L10 sent htlc \U0001F642 wide\nL11 sent htlc\rL12 sent htlc \u0436\nL13 sent htlc x\n'
                 'L20 sent htlc\nL21 sent htlc and more\nL22 sent htlc, not ended')
        self.assertEqual((whole, whole), self._both())  # few lines: all of them, by this cell's own reading
        self.assertEqual(184, len(whole))
        cut = 0
        for max_output in range(-3, len(whole) + 4):  # every place where the limit can cut, and around
            reference, product = self._both(max_output=max_output)
            self.assertEqual(reference, product, max_output)
            cut += reference != whole
        self.assertEqual(3 + 184, cut)  # (the limits from -3 to 183 cut something; 184 and more do not)
        # the cut inside a line, and at the very end of a line: by hand
        self.assertEqual(('L21 sent htlc and more\nL22 sent htlc, not ended',) * 2, self._both(max_output=50))
        self.assertEqual(('L22 sent htlc, not ended',) * 2, self._both(max_output=47))
        for limits in ({'max_files': 2}, {'max_files': 1, 'max_output': 30}, {'max_read_per_file': 30},
                       {'max_read_per_file': 30, 'max_output': 40}, {'max_read_per_file': 1, 'max_output': 1}):
            with self.subTest(limits=limits):
                reference, product = self._both(**limits)
                self.assertEqual(reference, product)

    def test_the_same_answer_for_logs_longer_than_the_limit_of_the_product(self):
        # more than the 6 000 000 characters of the answer, in two files; the second has one wide character
        lines = [f'{n:07d} sent htlc over 812345x1200x1: amount=250000 msat, and what else the line says\n'
                 for n in range(90_000)]
        self._files(''.join(lines[:45_000]), ''.join(lines[45_000:]) + 'the last one: sent htlc \U0001F642\n')
        reference, product = self._both()
        self.assertEqual(hashlib.sha256(reference.encode()).hexdigest(), hashlib.sha256(product.encode()).hexdigest())
        self.assertEqual(reference, product)
        # by hand: 90 000 lines of 86 characters and a last one of 26; 6 000 000 - 26 = 69 767 lines and 12
        # characters, which are the end of a line and are left out; the first whole line is 90 000 - 69 767
        self.assertEqual(69_767 * 86 + 26, len(product))
        self.assertTrue(product.startswith('0020233 sent htlc'), product[:20])
        self.assertTrue(product.endswith('the last one: sent htlc \U0001F642\n'))

    def test_it_does_not_hold_the_lines_that_cannot_be_in_its_answer(self):
        import tracemalloc
        # 15 files of 400 000 characters, every line with a pattern: 6 000 000 characters that match, for an
        # answer limited to 50 000. To hold them all takes more than 6 000 000 bytes; without them, what is held is
        # one file being read (its bytes, its text, its lines: three times 400 000 and the lines' own cost)
        line = 'sent htlc 7 over 812345x1200x1: amount=250000 msat, and so on to a hundred characters .............\n'
        self.assertEqual(100, len(line))
        self._files(*[line * 4_000] * 15)

        def peak(collect):
            tracemalloc.start()
            try:
                text = collect(str(self.logs), max_output=50_000)
                return tracemalloc.get_traced_memory()[1], text
            finally:
                tracemalloc.stop()
        held_by_reference, reference = peak(_reference_collect_routing_log)
        held, product = peak(qeapp._collect_routing_log)
        print(f'peak of the collection of 6 000 000 matching characters for an answer of 50 000: '
              f'{held // 1000} kB (the collector of the test builds: {held_by_reference // 1000} kB)')
        self.assertEqual(line * 499, product)  # (the limit cuts the first of 500 lines)
        self.assertTrue(reference == product, 'the collector of the test builds answers otherwise')
        self.assertGreater(held_by_reference, 6_000_000)  # the control: the measure sees the lines when they are held
        self.assertLess(held, 3_000_000)


SECRET_XPRV = ('xprv9s21ZrQH143K3QTDL4LXw2F7HEK3wJUD2nW2nRk4stbPy6cq3jPPqjiChkVvvNKmPGJxWUtg6LnF5kejMRNNU3TGtRBeJgk33yu'
               'GBxrMPHi')
SECRET_LOG = (
    "20261116T015645.000001Z |    DEBUG | gui.qml.qetxfinalizer | txins ([<PartialTxInput>], {b'\\x03O': b'\\x11\\x11'})\n"
    f'20261116T015645.000002Z |     INFO | keystore | Received {SECRET_XPRV} here\n'
    "20261116T015645.000003Z |    ERROR | payment_identifier.PaymentIdentifier | pay_invoice failed: "
    "url='https://service.example/w/9f3a?t=77' k1='0f1e2d3c'\n"
    "20261116T015645.000004Z |    DEBUG | wizard.ServerConnectWizard | configuring proxy: {'user': 'bob', "
    "'password': 'hunter2'}\n"
    '20261116T015645.000005Z |  WARNING | gui.qml.qeapp | uri received (main): lnurl1dp68gurn8ghj7um9wfmxjcm99e3k7mf0\n')
SECRET_PART_2 = (
    '20261116T015645.000001Z |    DEBUG | gui.qml.qetxfinalizer | txins <private keys removed>\n'
    '20261116T015645.000002Z |     INFO | keystore | Received <private key removed> here\n'
    "20261116T015645.000003Z |    ERROR | payment_identifier.PaymentIdentifier | pay_invoice failed: "
    "url='https://service.example/<lnurl removed>' k1=<lnurl secret removed>\n"
    "20261116T015645.000004Z |    DEBUG | wizard.ServerConnectWizard | configuring proxy: {'user': 'bob', "
    "'password': '<password removed>'}\n"
    '20261116T015645.000005Z |  WARNING | gui.qml.qeapp | uri received (main): <lnurl removed>\n')
SECRET_PART_1 = ''.join(SECRET_PART_2.splitlines(keepends=True)[1:3])  # the lines with "Received " and pay_invoice


# run in a process of its own: the collection of the full log, with the peak of what Python allocated during it
_MEASURE = r'''
import hashlib, json, sys, tracemalloc
from electrum import SimpleConfig
from electrum.gui.qml import qeapp
config = SimpleConfig({'electrum_path': sys.argv[1]})
tracemalloc.start()  # (what Python allocates: the high-water mark of the process hides it under the imports)
base = tracemalloc.get_traced_memory()[0]
full_log = qeapp._collect_full_log(config, max_size=qeapp.QEAppController.MAX_SHARED_LOG_SIZE)
peak = tracemalloc.get_traced_memory()[1] / 1024
base /= 1024
tracemalloc.stop()
chunks = list(full_log.chunks())
out = {
    'part1': hashlib.sha256(b''.join(full_log.part1)).hexdigest(),
    'part2': hashlib.sha256(b''.join(full_log.part2)).hexdigest(),
    'bytes': sum(len(c) for c in chunks), 'parts': len(chunks),
    'longest': max(len(c.decode('utf-8')) for c in chunks),
    'peak_mib': round((peak - base) / 1024)}
# for comparison: what "Share log file" does with the same logs before it replaces anything (it reads and filters)
del full_log, chunks
tracemalloc.start()
other_base = tracemalloc.get_traced_memory()[0] / 1024
from electrum.logging import read_recent_logs, filter_log_for_sharing
filtered = filter_log_for_sharing(read_recent_logs(config, max_size=qeapp.QEAppController.MAX_SHARED_LOG_SIZE))
other_peak = tracemalloc.get_traced_memory()[1] / 1024
tracemalloc.stop()
print(json.dumps(dict(out, other_mib=round((other_peak - other_base) / 1024))))
'''


class TestFullLogFile(unittest.TestCase):
    """The file of "Share full log file": the header, what the test builds saved, then the end of the whole log."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = self._dir.name

    def _collect(self, **files) -> 'qeapp._FullLog':
        logs = pathlib.Path(self.path) / 'logs'
        logs.mkdir()
        for n, (name, text) in enumerate(files.items()):
            (logs / f'electrum_log_{name}.log').write_text(text, encoding='utf-8')
            os.utime(logs / f'electrum_log_{name}.log', (1_000_000 + n, 1_000_000 + n))
        return qeapp._collect_full_log(SimpleConfig({'electrum_path': self.path}), max_size=1_000_000)

    def _file(self, full_log) -> str:
        return b''.join(full_log.chunks()).decode('utf-8')

    def test_part_1_is_what_the_test_builds_saved_and_part_2_is_every_line_of_the_end_of_the_log(self):
        file = self._file(self._collect(**{'20261115T000000Z_1': GOLDEN_OLDER_LOG, '20261116T000000Z_2': GOLDEN_NEWER_LOG}))
        self.assertEqual(HEADER + GOLDEN_PART_1 + SEPARATOR + GOLDEN_OLDER_LOG + GOLDEN_NEWER_LOG, file)
        # what "Share log file" shows of the same logs, with labels, is in it with the real values: the same lines
        part_2 = file.split(SEPARATOR)[1].splitlines()
        labelled = GOLDEN_SHARED.splitlines()
        self.assertEqual(9, len(labelled))
        for line in labelled:
            before_the_first_label = line.split('<')[0]
            original = [x for x in part_2 if x.startswith(before_the_first_label)]
            self.assertEqual(1, len(original), line)
        self.assertIn(f'error reported by {GOLDEN_NODE_A}.', part_2[2])  # where the other file says <node 71f4fa60>
        self.assertIn('<node 71f4fa60>', labelled[1])

    def test_what_can_spend_is_marked_in_both_parts_whatever_the_size_of_the_parts(self):
        from unittest import mock
        whole = self._file(self._collect(a=SECRET_LOG))
        self.assertEqual(HEADER + SECRET_PART_1 + SEPARATOR + SECRET_PART_2, whole)
        for size in (1, 40, 150, 400):  # the text goes through the marking in parts of about this size
            with self.subTest(size=size), mock.patch.object(qeapp, 'FULL_LOG_CHUNK_SIZE', size):
                full_log = qeapp._collect_full_log(SimpleConfig({'electrum_path': self.path}), max_size=1_000_000)
                self.assertEqual(whole, self._file(full_log))
                self.assertEqual({1: 5, 40: 5, 150: 3, 400: 2}[size], len(full_log.part2))
                for part in full_log.part1 + full_log.part2:
                    self.assertTrue(part.endswith(b'\n'))

    def test_the_header_names_every_mark_that_is_in_the_file(self):
        import re
        file = self._file(self._collect(a=SECRET_LOG))
        in_the_log = set(re.findall(r'<[a-z ]+ removed>', file.split('=====\n', 1)[1]))
        self.assertEqual({'<private key removed>', '<private keys removed>', '<lnurl removed>',
                          '<lnurl secret removed>', '<password removed>'}, in_the_log)
        header = file.split('=====', 1)[0]
        self.assertEqual(in_the_log, set(re.findall(r'<[a-z ]+ removed>', header)))
        self.assertIn('NOT anonymised', header)

    def test_where_no_file_can_be_shared_the_text_has_the_header_and_the_end_of_both_parts(self):
        from unittest import mock
        full_log = self._collect(**{'20261115T000000Z_1': GOLDEN_OLDER_LOG, '20261116T000000Z_2': GOLDEN_NEWER_LOG})
        with mock.patch.object(qeapp, 'FULL_LOG_SHORT_PART', 150):
            text = full_log.short_text()
        # the last 150 characters of each part, from the start of a line: the last two lines of each (57 and 89
        # characters; the 4 characters left belong to a longer line, which is not started)
        self.assertEqual(HEADER + ''.join(GOLDEN_PART_1.splitlines(keepends=True)[-2:]) + SEPARATOR
                         + ''.join(GOLDEN_NEWER_LOG.splitlines(keepends=True)[-2:]), text)
        self.assertEqual(45_000, qeapp.FULL_LOG_SHORT_PART)
        self.assertEqual(HEADER + GOLDEN_PART_1 + SEPARATOR + GOLDEN_OLDER_LOG + GOLDEN_NEWER_LOG,
                         full_log.short_text())  # short parts are whole

    def test_a_last_line_longer_than_the_short_text_gives_its_end_and_no_part_is_left_out(self):
        # (fix round 1, A-F6) a last line of a million characters, with a pattern (it is in both parts): each part
        # of the text is the last 45 000 characters of that line
        logs = pathlib.Path(self.path) / 'logs'
        logs.mkdir()
        (logs / 'electrum_log_a.log').write_text(_log('adding tx 1') + _log('pay_invoice ' + 'A' * 1_000_000 + ' END'),
                                                 encoding='utf-8')
        full_log = qeapp._collect_full_log(SimpleConfig({'electrum_path': self.path}), max_size=20_000_000)
        end = 'A' * 44_995 + ' END\n'
        self.assertEqual(45_000, len(end))
        self.assertEqual(HEADER + end + SEPARATOR + end, full_log.short_text())

    def test_a_log_at_the_limits_of_both_parts_is_collected_in_parts_and_its_memory_is_printed(self):
        """Three log files, a third of their lines about payments, more than both limits; once plain and once with a
        single wide character in the end of the log (a Python string with one such character takes four bytes for
        every character). The peak memory of the collection is printed, not asserted."""
        import json
        import subprocess
        import sys
        block = (_log('sent htlc 7 over 812345x1200x1: amount=250000 msat') + _log('adding tx ' + 'ab' * 32)
                 + _log('synchronizer: nothing to do for ' + 'cd' * 20))
        for wide in ('', '\U0001F642'):
            with self.subTest(wide=bool(wide)), tempfile.TemporaryDirectory() as path:
                logs = pathlib.Path(path) / 'logs'
                logs.mkdir()
                texts = []
                for n in range(3):
                    text = block * 25_000 + (_log('paying the rent ' + wide) if n == 2 else '')
                    (logs / f'electrum_log_2026111{n}T000000Z_1.log').write_text(text, encoding='utf-8')
                    os.utime(logs / f'electrum_log_2026111{n}T000000Z_1.log', (1_000_000 + n, 1_000_000 + n))
                    texts.append(text)
                whole = ''.join(texts)
                self.assertGreater(len(whole.encode()), 20_000_000)
                # what the two parts are, by this cell's own reading of the limits
                part_1 = ''.join(line for line in whole.splitlines(keepends=True) if 'sent htlc' in line)
                self.assertGreater(len(part_1), 6_000_000)
                part_1 = part_1[-6_000_000:]
                part_1 = part_1[part_1.find('\n') + 1:]
                end = whole.encode()[-20_000_000:]
                part_2 = end[end.find(b'\n') + 1:].decode()
                out = subprocess.run([sys.executable, '-c', _MEASURE, path], capture_output=True, text=True,
                                     timeout=300, env=dict(os.environ, PYTHONPATH=os.getcwd()))
                self.assertEqual(0, out.returncode, out.stderr[-2000:])
                got = json.loads(out.stdout.splitlines()[-1])
                self.assertEqual(hashlib.sha256(part_1.encode()).hexdigest(), got['part1'])
                self.assertEqual(hashlib.sha256(part_2.encode()).hexdigest(), got['part2'])
                self.assertEqual(len((HEADER + part_1 + SEPARATOR + part_2).encode()), got['bytes'])
                # the text went through in parts: none of them is the file, the longest is about one part's size
                self.assertLess(got['longest'], 1_001_000 + 200 + 4 * len(wide))
                self.assertGreater(got['parts'], 25)
                print(f"full log of {got['bytes']} bytes in {got['parts']} parts"
                      f"{' with a wide character' if wide else ''}: peak memory over the base {got['peak_mib']} MiB"
                      f" (reading and filtering the same logs for «Share log file»: {got['other_mib']} MiB)")

    def test_without_a_log_there_is_no_file(self):
        self.assertIsNone(qeapp._collect_full_log(SimpleConfig({'electrum_path': self.path}), max_size=1_000_000))

    def test_it_reads_the_end_of_the_log_that_share_log_file_reads(self):
        full_log = self._collect(a=''.join(_log(f'adding tx {n}', n) for n in range(100)))
        with_limit = qeapp._collect_full_log(SimpleConfig({'electrum_path': self.path}), max_size=200)
        # 200 bytes from the end, from a whole line: two lines of 74 bytes
        self.assertEqual(''.join(_log(f'adding tx {n}', n) for n in (98, 99)), b''.join(with_limit.part2).decode())
        self.assertEqual(100, len(b''.join(full_log.part2).splitlines()))
        self.assertEqual(20_000_000, qeapp.QEAppController.MAX_SHARED_LOG_SIZE)
