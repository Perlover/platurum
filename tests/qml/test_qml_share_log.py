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
        self._log_file_busy = False
        self.logger = get_logger('test_qml_share_log')
        self.userNotify = _Signal()
        self._logFileReady = _Signal()

    def isAndroid(self):
        return True


class TestShareLogFile(unittest.TestCase):
    """What the Share button produces, through the app's own slot."""

    def _share(self, path) -> str:
        app = self._app = _App(SimpleConfig({'electrum_path': path}))
        qeapp.QEAppController.shareLogFile(app)
        self.assertTrue(app._logFileReady.event.wait(30))
        text, error = app._logFileReady.calls[0]
        self.assertEqual('', error)
        return text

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
        qeapp.QEAppController.shareLogFile(app)
        assert app._logFileReady.event.wait(30)
    text, error = app._logFileReady.calls[0]
    assert error == '', error
    return text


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
