"""Platurum (BR-644, track emu-update): the desktop cells of S26's harness parts — the seed of a run and its keys
(contrib/platurum/emulator/emutest/update.py: Electrum's seed version, its BIP32 seed, the master key bitcoind derives the
addresses from), the readings of the screens and of Android's package record, the judges of S26's checks, and the
previous release's plumbing in emu.py (prepare's `previous`, the build records, check-previous's refusals).
Expected values are typed here by hand or come from published test vectors: Electrum's own (tests/test_mnemonic.py
SEED_TEST_CASES['english']) and BIP32's test vector 1. No emulator runs here — `make smoke|prove ONLY=S26` measures it.
"""
import hashlib
import io
import os
import random
import subprocess
import sys
import tarfile
import types
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)

import emu  # noqa: E402
from emutest import update  # noqa: E402
from emutest.device import HarnessError  # noqa: E402

WILD = 'wild father tree among universe such mobile favorite target dynamic credit identify'.split()
WILD_BIP32 = ('aac2a6302e48577ab4b46f23dbae0774e2e62c796f797d0a1b5faeb528301e3064342dafb79069e7c4c6b8c38ae11d7a973bec0'
              'd4f70626f8cc5184a8d0b0756')
BIP32_TV1_SEED = bytes.fromhex('000102030405060708090a0b0c0d0e0f')
BIP32_TV1_XPRV = ('xprv9s21ZrQH143K3QTDL4LXw2F7HEK3wJUD2nW2nRk4stbPy6cq3jPPqjiChkVvvNKmPGJxWUtg6LnF5kejMRNNU3TGtRBeJ'
                  'gk33yuGBxrMPHi')
XPRV = bytes.fromhex('0488ade4')


def english():
    return update.load_words(os.path.join(ROOT, 'electrum', 'wordlist', 'english.txt'))


class TestSeedAndKeys(unittest.TestCase):
    def test_electrums_segwit_vector(self):
        self.assertEqual(('100', WILD_BIP32), (update.seed_version(WILD)[:3], update.bip32_seed(WILD).hex()))

    def test_bip32_master_key_of_test_vector_1(self):
        self.assertEqual(BIP32_TV1_XPRV, update.master_xprv(BIP32_TV1_SEED, version=XPRV))

    def test_the_descriptors_of_the_account(self):
        x = update.master_xprv(update.bip32_seed(WILD))
        self.assertEqual((f'wpkh({x}/0h/0/*)', f'wpkh({x}/0h/1/*)', 'tprv'), update.descriptors(WILD) + (x[:4],))

    def test_the_old_format_has_its_1626_words(self):
        """linter: reads the product's electrum/old_mnemonic.py as TEXT (update.old_words parses it, never imports it)"""
        old = update.old_words(ROOT)
        self.assertEqual((1626, True, True, False), (len(old), 'like' in old, 'wild' in old, 'zoo' in old))

    def test_a_drawn_seed_is_segwit_and_avoids_what_it_must(self):
        """linter (reads english.txt and old_mnemonic.py as the harness's input). The draws a second implementation counted over the same Random(644) (a scratch loop of the review round: the
        pool, twelve `randrange` picks a draw, hmac by hand), not this module's count"""
        rnd = random.Random(644)
        avoid = set(english()[:1000])
        words, draws = update.draw_seed(english(), update.old_words(ROOT), avoid=avoid, below=rnd.randrange)
        self.assertEqual((12, '100', set(), False, 2235),
                         (len(words), update.seed_version(words)[:3], set(words) & avoid,
                          all(w in update.old_words(ROOT) for w in words), draws))

    def test_a_list_of_old_words_alone_gives_no_seed(self):
        """every word in the old format: each draw would restore as an old seed — none is returned"""
        wl = english()
        with self.assertRaises(HarnessError) as e:
            update.draw_seed(wl, frozenset(wl), below=random.Random(1).randrange, bound=20_000)
        self.assertEqual('S26: no segwit seed in 20000 draws', str(e.exception))

    def test_addresses_are_bitcoinds(self):
        calls = []

        def rpc(method, *params, **kw):
            calls.append((method, params))
            return {'getdescriptorinfo': {'descriptor': 'wpkh([f/0h]tpubX/0/*)#p', 'checksum': 'abcd1234'},
                    'deriveaddresses': ['bcrt1qexample']}[method]
        got = update.address(WILD, 3, rpc=rpc)
        d = update.descriptors(WILD)[0]
        self.assertEqual(('bcrt1qexample', [('getdescriptorinfo', (d,)), ('deriveaddresses', (d + '#abcd1234', [3, 3]))]),
                         (got, calls))


def fixture(name):
    with open(os.path.join(EMU, 'fixtures', name), encoding='utf-8') as f:
        return f.read()


class TestPackageInfo(unittest.TestCase):
    def test_the_record_android_keeps_after_the_update(self):
        """recorded on the emulator right after `adb install -r` of fa57c8f18's APK over v1.3.1's (smoke
        fa57c8f18-20261217-172842, the evidence's s26-dumpsys-package.txt); the values read by eye from that file: the first
        install time sits in the «User 0:» block, below the package's own lines"""
        self.assertEqual({'versionName': '1.4.0', 'versionCode': 45408044, 'firstInstallTime': '2026-12-17 16:37:57',
                          'lastUpdateTime': '2026-12-17 16:42:49'},
                         update.package_info(fixture('s26-dumpsys-package-after-update.txt')))

    def test_no_package(self):
        self.assertEqual({}, update.package_info('Unable to find package: app.platurum.test.electrum\n'))


def item(cls='', text=None, depth=0, name=None):
    d = {'class': cls, 'depth': depth, 'rect': [0, 0, 10, 10]}
    if text is not None:
        d['text'] = text
    if name:
        d['name'] = name
    return d


class TestReadings(unittest.TestCase):
    def test_history_amounts_as_a_person_reads_them(self):
        its = [item('Root'),
               item('M3HistoryDelegate_QMLTYPE_1', depth=1), item('M3Text', 'Payment', 2),
               item('M3Text', '\u2066+40\u00a0000\u2069', 2), item('M3Text', 'sat', 2),
               item('M3HistoryDelegate_QMLTYPE_1', depth=1), item('M3Text', '\u2212400\u202f835', 2),
               item('M3HistoryDelegate_QMLTYPE_1', depth=1), item('M3Text', 'Open channel', 2)]
        self.assertEqual(['+40 000', '-400 835', ''], update.history_amounts(its))

    def test_rows_of_channels_and_requests(self):
        its = [item('Root'), item('M3ChannelDelegate_QMLTYPE_9', depth=1), item('M3Text', 'Open', 2),
               item('M3Text', '400\u00a0000', 2),
               item('M3InvoiceDelegate_QMLTYPE_3', depth=1), item('M3Text', '7 777', 2), item('M3Text', 'Unpaid', 2)]
        self.assertEqual(([['Open', '400 000']], [['7 777', 'Unpaid']]),
                         (update.channel_rows(its), update.request_rows(its)))


PREV = {'version_name': '1.3.1', 'ref_version_name': '1.4.0'}


def pkg(first_after='2026-12-17 16:20:02', name_before='1.3.1', name_after='1.4.0'):
    return {'before': {'versionName': name_before, 'firstInstallTime': '2026-12-17 16:20:02'},
            'after': {'versionName': name_after, 'firstInstallTime': first_after}}


class TestJudges(unittest.TestCase):
    def test_opens(self):
        rows = {
            'updated, opened': (pkg(), {'outcome': 'home'}),
            'a fresh install': (pkg(first_after='2026-12-17 16:33:10'), {'outcome': 'wizard', 'page': 'WCWalletName'}),
            'never the previous release': (pkg(name_before='1.4.0'), {'outcome': 'home'}),
            'not REF after it': (pkg(name_after='1.3.1'), {'outcome': 'home'}),
        }
        got = {k: update.judge_opens(p, PREV, o) for k, (p, o) in rows.items()}
        self.assertEqual({
            'updated, opened': (True, ''),
            'a fresh install': (False, 'the first install time 2026-12-17 16:20:02 → 2026-12-17 16:33:10 (an update keeps '
                                       'it); the wallet did not open to Home: {\'outcome\': \'wizard\', \'page\': '
                                       '\'WCWalletName\'}'),
            'never the previous release': (False, 'before the update versionName \'1.4.0\', expected \'1.3.1\''),
            'not REF after it': (False, 'after it versionName \'1.3.1\', expected REF\'s \'1.4.0\''),
        }, got)

    def test_history(self):
        """the third row: a row listed twice after the update (the same amounts as a set) is not the History of before"""
        want = ['+1 000 000', '-400 835', '-150 000', '+40 000']
        self.assertEqual([(True, ''), (False, "expected the History rows ['+1 000 000', '-400 835', '-150 000', "
                                              "'+40 000'] (by hand from the scenario's steps); after the update [], "
                                              "before it ['+40 000']"),
                          (False, "expected the History rows ['+1 000 000', '-400 835', '-150 000', '+40 000'] (by hand "
                                  "from the scenario's steps); after the update ['+1 000 000', '-400 835', '-150 000', "
                                  "'+40 000', '-150 000'], before it ['+40 000']")],
                         [update.judge_history(['+40 000'], list(reversed(want)), want),
                          update.judge_history(['+40 000'], [], want),
                          update.judge_history(['+40 000'], want + ['-150 000'], want)])

    def test_channel(self):
        paid = {'status': 3, 'before': 150_000, 'after': 210_000}
        got = [update.judge_channel([['Open', '400 000']], '400 000', paid, 60_000),
               update.judge_channel([], '400 000', None, 60_000),
               update.judge_channel([['Open', '400 000']], '400 000', None, 60_000),
               update.judge_channel([['Open', '400 000']], '400 000', {**paid, 'after': 150_000}, 60_000),
               update.judge_channel([['Closed', '400 000']], '400 000', paid, 60_000)]
        self.assertEqual([(True, ''),
                          (False, 'expected one channel row «Open» with the capacity «400 000»; got []'),
                          (False, 'the channel row is right, the payment after the update was not made'),
                          (False, 'the payment of 60000 sat after the update: B\'s request status 3 (Paid is 3), B\'s '
                                  'side 150000 → 150000'),
                          (False, 'expected one channel row «Open» with the capacity «400 000»; got [[\'Closed\', '
                                  '\'400 000\']]')], got)

    # the requests page's row of the saved request as the device showed it before the update (the red message of
    # s26.request, prove fa57c8f18-20261218-011306)
    SAVED = ['7 777', 'sat', 'Expires in about 24 hours']

    def test_request(self):
        """the last row: one more request listed after the update (another amount) is not the list of before"""
        before = [self.SAVED]
        rows = {
            'kept': [self.SAVED],
            'kept, an hour on': [['7 777', 'sat', 'Expires in about 23 hours']],
            'dropped': [],
            'twice': [self.SAVED, self.SAVED],
            'one more': [self.SAVED, ['5 000', 'sat', 'Expires in about 24 hours']],
        }
        msg = ("expected the saved request of 7 777 sat listed once, «Expires in …», and the list as before (1 rows: "
               "[['7 777', 'sat', 'Expires in about 24 hours']]); after the update {}")
        self.assertEqual({
            'kept': (True, ''),
            'kept, an hour on': (True, ''),
            'dropped': (False, msg.format('0 rows: []')),
            'twice': (False, msg.format("2 rows: [['7 777', 'sat', 'Expires in about 24 hours'], ['7 777', 'sat', "
                                        "'Expires in about 24 hours']]")),
            'one more': (False, msg.format("2 rows: [['7 777', 'sat', 'Expires in about 24 hours'], ['5 000', 'sat', "
                                           "'Expires in about 24 hours']]")),
        }, {k: update.judge_request(before, after, 7777) for k, after in rows.items()})

    def test_request_still_waiting_to_be_paid(self):
        """the request listed after the update but expired (the page lists every request not paid): not the saved one"""
        self.assertEqual((False, "expected the saved request of 7 777 sat listed once, «Expires in …», and the list as "
                                 "before (1 rows: [['7 777', 'sat', 'Expires in about 24 hours']]); after the update 1 "
                                 "rows: [['7 777', 'sat', 'Expired']]"),
                         update.judge_request([self.SAVED], [['7 777', 'sat', 'Expired']], 7777))

    def test_balance(self):
        self.assertEqual([(True, ''), (False, 'expected Home\'s on-chain «599 165» (by hand); Home shows [\'0\', \'sat\']')],
                         [update.judge_balance(['599 165', 'sat'], '599 165'), update.judge_balance(['0', 'sat'], '599 165')])

    def test_backup(self):
        row = {'rows': [{'checked': True, 'texts': ['“f.txt”', 'Phone memory · written 2026-12-17 18:03']}]}
        later = {'rows': [{'checked': True, 'texts': ['“f.txt”', 'Phone memory · written 2026-12-17 18:05']}]}
        unticked = {'rows': [{'checked': False, 'texts': ['“f.txt”']}]}
        none = {'rows': []}
        self.assertEqual([(True, ''), (True, ''),
                          (False, 'the place file f.txt was not written after the payment (unchanged)'),
                          (False, 'the place file f.txt was not written after the payment (gone)'),
                          (False, "the place's rows [] after the update, [{'checked': True, 'texts': ['“f.txt”', "
                                  "'Phone memory · written 2026-12-17 18:03']}] before; the place file f.txt was not "
                                  "written after the payment (unchanged)"),
                          (False, "the place's rows [{'checked': False, 'texts': ['“f.txt”']}] after the update, "
                                  "[{'checked': True, 'texts': ['“f.txt”', 'Phone memory · written 2026-12-17 18:03']}] "
                                  "before")],
                         [update.judge_backup(row, row, 'f.txt', 'a', 'b'), update.judge_backup(row, later, 'f.txt', 'a', 'b'),
                          update.judge_backup(row, row, 'f.txt', 'a', 'a'),
                          update.judge_backup(row, row, 'f.txt', 'a', None),
                          update.judge_backup(row, none, 'f.txt', 'a', 'a'),
                          update.judge_backup(row, unticked, 'f.txt', 'a', 'b')])

    def test_backup_keeps_the_answer_on_copying(self):
        """the place's second line before the update as the device showed it (the red message of s26.backup, prove
        fa57c8f18-20261217-233126); after it, the person's other answer (qechannelbackup._row_of's phone-only text, typed
        here), the line gone, only the write time moved, the place being read back (place_status_text's text)"""
        name = 'platurum-channels-932fe8f00de0.txt'

        def place(*texts):
            return {'rows': [{'checked': True, 'texts': [f'“{name}”', *texts]}]}
        before = place('Phone memory · copied by Syncthing or another app · written 2026-12-18 00:02')
        rows = {
            'phone only now': place('Phone memory only: it does not protect against losing the phone. · written '
                                    '2026-12-18 00:09'),
            'the line gone': place(),
            'written later': place('Phone memory · copied by Syncthing or another app · written 2026-12-18 00:09'),
            'being read back': place('Phone memory · copied by Syncthing or another app · Checking the file…'),
        }
        was = ("[{'checked': True, 'texts': ['“platurum-channels-932fe8f00de0.txt”', 'Phone memory · copied by Syncthing "
               "or another app · written 2026-12-18 00:02']}] before")
        self.assertEqual({
            'phone only now': (False, "the place's rows [{'checked': True, 'texts': ['“platurum-channels-932fe8f00de0.txt”', "
                                      "'Phone memory only: it does not protect against losing the phone. · written "
                                      "2026-12-18 00:09']}] after the update, " + was),
            'the line gone': (False, "the place's rows [{'checked': True, 'texts': ['“platurum-channels-932fe8f00de0.txt”']}] "
                                     "after the update, " + was),
            'written later': (True, ''),
            'being read back': (True, ''),
        }, {k: update.judge_backup(before, after, name, 'a', 'b') for k, after in rows.items()})


def _git(repo, *args):
    return subprocess.run(['git', '-C', repo, *args], check=True, capture_output=True, text=True,
                          env={**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_AUTHOR_NAME': 'c', 'GIT_AUTHOR_EMAIL': 'c@c',
                               'GIT_COMMITTER_NAME': 'c', 'GIT_COMMITTER_EMAIL': 'c@c'}).stdout.strip()


class TestPreviousOfAPart(unittest.TestCase):
    """a throwaway repository with two commits, the first tagged v1.3.1 (the tests run in a copy without .git)"""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = self._tmp.name
        _git(self.repo, 'init', '-q')
        for n in (1, 2):
            with open(os.path.join(self.repo, 'f'), 'w') as f:
                f.write(f'{n}\n')
            _git(self.repo, 'add', 'f')
            _git(self.repo, 'commit', '-qm', str(n))
            if n == 1:
                _git(self.repo, 'tag', 'v1.3.1')
        self.v131, self.head = _git(self.repo, 'rev-parse', 'v1.3.1'), _git(self.repo, 'rev-parse', 'HEAD')

    def tearDown(self):
        self._tmp.cleanup()

    def test_which_part_installs_which_release(self):
        """BR-651: no PREVIOUS= — the release REF updates (v1.3.1, the one tag below head); PREVIOUS= overrides it"""
        s26, s1 = types.SimpleNamespace(ID='S26', INSTALLS_PREVIOUS=True), types.SimpleNamespace(ID='S1')
        got = [emu.previous_of(self.repo, [s1], '', self.head), emu.previous_of(self.repo, [s1, s26], '', self.head),
               emu.previous_of(self.repo, [s26], self.head[:9], self.head)]
        self.assertEqual([None, {'ref': 'v1.3.1', 'commit': self.v131}, {'ref': self.head[:9], 'commit': self.head}], got)
        self.assertNotEqual(self.v131, self.head)

    def test_refused(self):
        """an unknown PREVIOUS=; no PREVIOUS= and REF = the tagged commit itself (a tag ON REF is not the release it updates)"""
        s26 = types.SimpleNamespace(ID='S26', INSTALLS_PREVIOUS=True)
        got = []
        for given, ref in (('v9.9.9', self.head), ('', self.v131)):
            try:
                emu.previous_of(self.repo, [s26], given, ref)
                got.append('accepted')
            except emu.Refused as e:
                got.append(str(e))
        self.assertEqual(["the previous release 'v9.9.9' is no commit of this repository",
                          f"S26: no release tag v<a>.<b>.<c> below {self.v131[:9]} to update over; PREVIOUS=<ref> names one"],
                         got)

    def test_prepare_refuses_before_any_queue(self):
        """`smoke`: S26 has no stimulus, so no product file is read — the refusal is the previous release's alone"""
        os.makedirs(os.path.join(self.repo, 'ev'))
        out = []
        for given in ('v9.9.9', ''):
            r = subprocess.run([sys.executable, '-I', '-B', os.path.join(EMU, 'emu.py'), 'prepare', '--repo', self.repo,
                                '--ref', self.head, '--target', 'smoke', '--scenarios', 'S26', '--out',
                                os.path.join(self.repo, 'w', 'faults'), '--evidence', os.path.join(self.repo, 'ev'),
                                '--harness-commit', 'x', '--previous', given], capture_output=True, text=True, timeout=60)
            out.append(r.returncode)
        left = open(os.path.join(self.repo, 'ev', 'refused.txt')).read()
        import json
        run = json.load(open(os.path.join(self.repo, 'w', 'run.json')))
        self.assertEqual(([2, 0], "the previous release 'v9.9.9' is no commit of this repository\n",
                          {'ref': 'v1.3.1', 'commit': self.v131}), (out, left, run['previous']))


class TestDefaultPrevious(unittest.TestCase):
    """BR-651: the release a commit updates — the highest tag v<a>.<b>.<c> by its numbers among the PROPER ancestors. A
    throwaway repository: c1 `v1.9.0`; c2 `v1.10.0` (above v1.9.0 by numbers, below it as text); c3 `v1.11.0-rc1` and `vnext`
    (no releases); c4 `v1.11.0` (a tag on the commit itself); a side commit s off c1 tagged `v7.0.0` (no ancestor of c2–c4).
    Every expected tag is named here by hand."""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        r = self.repo = self._tmp.name
        _git(r, 'init', '-q')
        self.c = {}
        for n, tags in ((1, ['v1.9.0']), (2, ['v1.10.0']), (3, ['v1.11.0-rc1', 'vnext']), (4, ['v1.11.0'])):
            with open(os.path.join(r, 'f'), 'w') as f:
                f.write(f'{n}\n')
            _git(r, 'add', 'f')
            _git(r, 'commit', '-qm', str(n))
            for t in tags:
                _git(r, 'tag', t)
            self.c[n] = _git(r, 'rev-parse', 'HEAD')
        _git(r, 'checkout', '-q', '-b', 'side', self.c[1])
        with open(os.path.join(r, 'g'), 'w') as f:
            f.write('s\n')
        _git(r, 'add', 'g')
        _git(r, 'commit', '-qm', 's')
        _git(r, 'tag', 'v7.0.0')
        self.c['s'] = _git(r, 'rev-parse', 'HEAD')

    def tearDown(self):
        self._tmp.cleanup()

    def test_the_release_each_commit_updates(self):
        c = self.c
        got = {k: emu.default_previous(self.repo, c[k]) for k in (4, 3, 2, 1, 's')}
        got['c4 by a short name'] = emu.default_previous(self.repo, c[4][:9])
        self.assertEqual({4: {'ref': 'v1.10.0', 'commit': c[2]}, 3: {'ref': 'v1.10.0', 'commit': c[2]},
                          2: {'ref': 'v1.9.0', 'commit': c[1]}, 1: None, 's': {'ref': 'v1.9.0', 'commit': c[1]},
                          'c4 by a short name': {'ref': 'v1.10.0', 'commit': c[2]}}, got)


V131 = 'a1' * 20   # a commit name the records below carry (any 40 hex digits)


RECORD = """apk: /b/out/Platurum-test-2026-12-16-191816-x86_64-fa18fde5b-emu.apk
ref: v1.3.1  commit: {commit}  with-diff: none  arch: x86_64  variant: play
emulator: yes  testkit sha256: {tk}
size bytes: 5  sha256: 00
apk cert sha256: {cert}
--- verification output
package: name='app.platurum.test.electrum' versionCode='{vc}' versionName='{vn}' platformBuildVersionName='16'
"""


def record(tmp, name, commit=V131, tk='a' * 64, cert='c' * 64, vc=45408044, vn='1.3.1', sub=''):
    d = os.path.join(tmp, sub)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name + '.txt'), 'w') as f:
        f.write(RECORD.format(commit=commit, tk=tk, cert=cert, vc=vc, vn=vn))
    return os.path.join(d, name + '.apk')


class TestBuildRecords(unittest.TestCase):
    def test_read_and_judged(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            new = record(t, 'new', commit='b' * 40, vc=45409004, vn='1.4.0')
            rows = {
                'fine': record(t, 'old'),
                'another key': record(t, 'k', cert='d' * 64),
                'equal (an update all the same)': record(t, 'q', vc=45409004),
                'higher': record(t, 'v', vc=45409005),
                'another probe': record(t, 'p', tk='e' * 64),
                'elsewhere': record(t, 'e', sub='other'),
                'another commit': record(t, 'c', commit='f' * 40),
            }
            got = {k: emu.previous_problems(emu.build_record(a), emu.build_record(new), a, new, V131)
                   for k, a in rows.items()}
            rec = emu.build_record(rows['fine'])
        self.assertEqual({'package': 'app.platurum.test.electrum', 'version_code': 45408044, 'version_name': '1.3.1',
                          'cert': 'c' * 64, 'probe': 'emulator: yes  testkit sha256: ' + 'a' * 64, 'commit': V131}, rec)
        self.assertEqual({
            'fine': [],
            'another key': ['another signing key than REF\'s APK: `adb install -r` would refuse the update'],
            'equal (an update all the same)': [],
            'higher': ['versionCode 45409005 above REF\'s 45409004: `adb install -r` would refuse a downgrade'],
            'another probe': [f'another probe: «emulator: yes  testkit sha256: {"e" * 64}» vs REF\'s «emulator: yes  '
                              f'testkit sha256: {"a" * 64}»'],
            'elsewhere': ['not in the directory of REF\'s APK (the session mounts that one)'],
            'another commit': [f'the APK is of {"f" * 9}, not of the previous release {V131[:9]}'],
        }, got)


def apk_packing(path, entries):
    """an APK-shaped zip: assets/private.tar, a gzip tar of `entries` ({path in the tar: bytes})"""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('assets/private.tar', buf.getvalue())


class TestCheckPrevious(unittest.TestCase):
    """`emu.py check-previous` on two build records that agree: the code each APK packs decides — the same
    electrum/version.pyc in both would be REF's code under the previous release's name (a harness error, exit 3)"""

    maxDiff = None   # a red row of a case table is named in the failure

    def check(self, old_pyc, new_pyc):
        return self.check_packed({} if old_pyc is None else {'electrum/version.pyc': old_pyc},
                                 {} if new_pyc is None else {'electrum/version.pyc': new_pyc})

    def check_packed(self, old_files, new_files):
        import contextlib
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            old = record(t, 'old')
            new = record(t, 'new', commit='b' * 40, vc=45409004, vn='1.4.0')
            for apk, files in ((old, old_files), (new, new_files)):
                apk_packing(apk, files)
            with open(os.path.join(t, 'run.json'), 'w') as f:
                json.dump({'previous': {'ref': 'v1.3.1', 'commit': V131}}, f)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = emu.cmd_check_previous(types.SimpleNamespace(work=t, apk=old, ref_apk=new))
            with open(os.path.join(t, 'run.json')) as f:
                run = json.load(f)
            with open(old, 'rb') as f:
                apk_sha = hashlib.sha256(f.read()).hexdigest()
        return code, err.getvalue().replace(t, '<t>'), run['previous'], apk_sha

    def test_the_two_builds_must_pack_different_code(self):
        rows = {'the same code': (b'\x00pyc 1.4.0', b'\x00pyc 1.4.0'), 'none in the previous': (None, b'\x00pyc 1.4.0'),
                'two builds': (b'\x00pyc 1.3.1', b'\x00pyc 1.4.0')}
        got = {k: self.check(*pycs) for k, pycs in rows.items()}
        named = {'ref': 'v1.3.1', 'commit': V131}
        self.assertEqual({
            'the same code': (3, 'emulator: harness error: the two APKs pack the same app code (no file packed in both '
                              'differs): REF has the app code of the previous release v1.3.1, so S26 has nothing to '
                              'prove over it; PREVIOUS=<an older release> runs S26 over an older one\n', named),
            'none in the previous': (3, 'emulator: harness error: electrum/version.pyc is not packed in <t>/old.apk\n',
                                     named),
            'two builds': (0, '', {**named, 'apk': 'old.apk', 'sha256': got['two builds'][3], 'version_name': '1.3.1',
                                   'version_code': 45408044, 'ref_version_name': '1.4.0', 'ref_version_code': 45409004,
                                   'marker': 'electrum/version.pyc',
                                   'version_pyc': hashlib.sha256(b'\x00pyc 1.3.1').hexdigest(),
                                   'ref_version_pyc': hashlib.sha256(b'\x00pyc 1.4.0').hexdigest()}),
        }, {k: v[:3] for k, v in got.items()})


    def test_the_file_that_tells_the_two_builds_apart(self):
        """expansion 2 (track s26-prev): version.pyc when it differs; else the first by name of the files packed in BOTH
        with other bytes (`electrum/a_new.pyc`, first by name, is packed in REF's only: not it); none — the same app code"""
        vp, h = 'electrum/version.pyc', lambda b: hashlib.sha256(b).hexdigest()
        same = {vp: b'pyc 1.4.2', 'electrum/util.pyc': b'util'}
        rows = {
            'version.pyc differs': ({vp: b'pyc 1.4.1', 'electrum/util.pyc': b'util'}, same),
            'only other files differ': ({**same, 'electrum/gui/qml/qeapp.pyc': b'app 1', 'electrum/wallet.pyc': b'w 1'},
                                        {**same, 'electrum/gui/qml/qeapp.pyc': b'app 2', 'electrum/wallet.pyc': b'w 2',
                                         'electrum/a_new.pyc': b'new'}),
            'nothing packed in both differs': (same, {**same, 'electrum/a_new.pyc': b'new'}),
        }
        got = {}
        for k, (old, new) in rows.items():
            code, err, prev, _sha = self.check_packed(old, new)
            got[k] = (code, err, {x: prev.get(x) for x in ('marker', 'version_pyc', 'ref_version_pyc')})
        none = {'marker': None, 'version_pyc': None, 'ref_version_pyc': None}
        self.assertEqual({
            'version.pyc differs': (0, '', {'marker': vp, 'version_pyc': h(b'pyc 1.4.1'), 'ref_version_pyc': h(b'pyc 1.4.2')}),
            'only other files differ': (0, '', {'marker': 'electrum/gui/qml/qeapp.pyc', 'version_pyc': h(b'app 1'),
                                                'ref_version_pyc': h(b'app 2')}),
            'nothing packed in both differs': (3, 'emulator: harness error: the two APKs pack the same app code (no file '
                                                  'packed in both differs): REF has the app code of the previous '
                                                  'release v1.3.1, so S26 has nothing to prove over it; '
                                                  'PREVIOUS=<an older release> runs S26 over an older one\n', none),
        }, got)


class TestTheMarkerOnTheDevice(unittest.TestCase):
    """expansion 2: update.marker — the file the device's digest is read from; a run.json of before it names none"""

    def test_marker(self):
        self.assertEqual(['electrum/gui/qml/qeapp.pyc', 'electrum/version.pyc', 'electrum/version.pyc'],
                         [update.marker({'marker': 'electrum/gui/qml/qeapp.pyc'}), update.marker({'marker': None}),
                          update.marker({})])

if __name__ == '__main__':
    unittest.main()
