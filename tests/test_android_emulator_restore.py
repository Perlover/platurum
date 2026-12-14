"""Platurum (track emu-restore, plan v3 + v2 + edits G1, G2; BR-563 items 1–3, BR-564): the new phone inside a session
(Ф7), the seed guard's entry window, S21–S23's judges, and the harness repairs of BR-563/564 — on the desktop (no
emulator, no Docker). Expected values are literals written here by hand or recorded on the emulator (fixtures/).

Behaviour (the harness's modules run):
- TestSeedWindow (C8): runner.run() over screens polled through the REAL Ctx.tree() — every item classified; a mixed tree
  (allowed and forbidden in one) is an error in both orders; the probe's `secure` false on the page is «securePage lost»;
  Android's window flag false (the real check_flag_secure over the recorded dump) is an error; the page polled again after
  the window is the error D8' (F2).
- TestWindowFlagEveryWindow (review round 1, F1): the real type_seed on a scripted keyboard page calls the real
  check_flag_secure in each window; one value per window, a False in any window or a window never read is an error; a
  read outside a window is refused; a session without a seed window gets no new error or measurement.
- TestWindowFlags: restore.window_flags over a `dumpsys window windows` block.
- TestNewPhoneOrder (C9): restore.new_phone over a scripted device — stop → logs judged → `pm clear` → grant → config →
  start; the fault overlaid again only after the unpacking start; `provision` refused after the clear; a scenario not
  marked F7 refused after it; the app's logs judged across the clear (a line before and after both counted).
- TestWalletPath (D12 after Ф7, coord82 13.12, BR-570): the wizard's name checks before `load wallet` pass, a foreign path
  after it fails, an ordinary boot keeps the old rule; paths compared exactly.
- TestJudges (C10): judge_step, judge_second_start, commitment_to_local (anchors, Ci's balance), judge_close.
- TestRoundOfTabs (G1): a restore page over Home during the round is a value, not a harness error.
- TestDecoderTxid (C11): the decoder's `txid` of a clean record against Transaction(raw).txid() of a real commitment.
- TestAppLogRead (C1): app_log_sizes over the recorded answer of a refused `run-as` (fixtures/runas-refused.txt) is a harness
  error; no files dir is {}; no log file while the app lives is a harness error.
- TestProofNeedsExpectedLines (C2): a fault with `expect_log` whose run found none is not proven.
- TestRebootLogcat (C3): a logcat that never starts after the reboot is a harness error; boot_mark at the new header.
- TestRebootTail (C4): the shutdown's tail is judged with the app's pids, the new boot without them.
- TestOpenWalletDialog (C5, C6): password_field only inside the dialog; the tap waits for a still rectangle.
- TestDocsUiRedump (C7): a node found on a later dump is tapped; never found within the bound is a harness error.
Linters (they read files as TEXT — labelled each):
- TestTreeOnlyThroughCtxLinter: restore.py and scenarios s21–s23 never read the probe but through ctx.tree().
- TestCopyNamesLinter: the copies' names hold no BIP39 word (the app shows them).
"""
import json
import os
import re
import sys
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)
sys.path.insert(0, os.path.join(EMU, 'stand'))

from emutest import detectors, places, restore, runner, safety  # noqa: E402
from emutest.device import HarnessError, WifiReset  # noqa: E402

SEED = ['zebra', 'hollow', 'tiger', 'glimpse', 'orbit', 'velvet', 'canyon', 'mystery', 'pulse', 'harbor', 'ripple',
        'saddle']                                          # invented for this file


def it(cls, depth, text=None, rect=(0, 0, 100, 20), name='', **kw):
    d = {'class': cls, 'depth': depth, 'rect': list(rect), 'name': name}
    if text is not None:
        d['text'] = text
    d.update(kw)
    return d


def recorded_seed_page():
    """the WCHaveSeed page as the probe gave it on the emulator (fixtures/f7-seed-page.tree.json: smoke
    8d24bf912-20261213-033023, after the first word; its texts masked by the evidence redaction — a secure tree keeps none)"""
    with open(os.path.join(EMU, 'fixtures', 'f7-seed-page.tree.json'), encoding='utf-8') as f:
        return json.load(f)['result']['items']


def seed_screen(words_text, extra=(), x=0):
    """the recorded tree with every text dropped, the seed field and its TextArea holding `words_text`, the page (and its
    subtree) moved `x` px, then `extra` items at the root's depth + 1"""
    its = [{k: v for k, v in it.items() if k not in ('text', 'displayText', 'placeholderText', 'title')}
           for it in recorded_seed_page()]
    page = next(i for i, it in enumerate(its) if it['class'].startswith('WCHaveSeed_QML'))
    end = page + 1
    while end < len(its) and its[end]['depth'] > its[page]['depth']:
        end += 1
    for i in range(page, end):
        its[i]['rect'] = [its[i]['rect'][0] + x] + its[i]['rect'][1:]
        if its[i]['class'].startswith(('M3SeedField_QML', 'TextArea_QML')):
            its[i]['text'] = words_text
    return its + list(extra)


def window_dump(secure=True):
    """the app's window block of `dumpsys window windows` recorded while the seed was typed (fixtures/f7-dumpsys-window.txt,
    smoke 8d24bf912-20261213-033023): as recorded, or with SECURE taken out of its `fl=`"""
    with open(os.path.join(EMU, 'fixtures', 'f7-dumpsys-window.txt'), encoding='utf-8') as f:
        rec = f.read()
    dropped = rec.replace('fl=LAYOUT_IN_SCREEN SECURE ', 'fl=LAYOUT_IN_SCREEN ')
    if dropped == rec:
        raise AssertionError('the recorded block no longer reads «fl=LAYOUT_IN_SCREEN SECURE »')
    return rec if secure else dropped


def run_session(body, tree, dumps=(), tap=None):
    """runner.run() (target smoke) over a scripted Ctx: its probe answers tree() (a reply), `dumpsys window windows`
    answers `dumps` in turn, a tap goes to tap(x, y) in scene px (the mapper is the identity); the session's scenarios are
    body(ctx). Returns the verdict"""
    seen, dumps = {}, list(dumps)

    def shell(cmd, **kw):
        return dumps.pop(0) if cmd.startswith('dumpsys window') else '14'

    class Ctx(runner.Ctx):
        def __init__(self, args):
            self.args, self.work, self.evidence = args, args.work, args.evidence
            self.stand = types.SimpleNamespace(seed_words=list(SEED))
            self.probe = types.SimpleNamespace(tree=tree)
            self.dev = types.SimpleNamespace(shell=shell, tap=tap, logcat_since=lambda t: [f'I/art: {detectors.CHECKJNI}'])
            self.mapper = types.SimpleNamespace(physical=lambda x, y: (x, y))
            self.faults, self.measure, self.options = {}, {}, {}
            self.unlocked, self.evidence_n = False, 0
            self.seed_window = None

        def f1_before_install(self, *a, **kw):
            pass
        install = measure_without_probe = f1_after_measure = provision = measure_after = f1_before_install
        f6_before_install = f6_after_measure = f1_before_install

        def write_text(self, name, body, xml=False):
            return name

        def save_evidence(self, name, reply=None, screenshot=True):
            return name

        def write_verdict(self, v):
            seen['verdict'] = v
            return 'verdict captured'

    def smoke(ctx, sids):
        body(ctx)
        return [], []

    args = types.SimpleNamespace(work='/nonexistent', evidence='/nonexistent', target='smoke', scenarios=['S21'],
                                 run='r', ref='HEAD', apk='/a.apk', apk_sha256='0' * 64, emu_image='e',
                                 stand_image='s', harness_commit='c')
    with mock.patch.object(runner, 'Ctx', Ctx), mock.patch.object(runner, 'smoke', smoke), \
            mock.patch.object(runner, 'wifi_reset', lambda dev: WifiReset(True, 0, 0.0)), \
            mock.patch.object(restore, 'time', types.SimpleNamespace(sleep=lambda s: None, time=time.time)):
        runner.run(args)
    return seen['verdict']


class TestSeedWindow(unittest.TestCase):
    def session(self, screens, window=True, flag=True, after=()):
        """runner.run() with a scenario that polls `screens` [(tree, secure)] through ctx.tree(), inside the seed window
        when `window` — there Android's flag is read by the REAL restore.check_flag_secure over the recorded dump, with
        SECURE when `flag` is True, without it when False, not at all when None — then polls `after` the same way once
        the window closed; returns (errors, measurements)"""
        replies = [{'result': {'items': its}, 'secure': sec} for its, sec in list(screens) + list(after)]

        def body(ctx):
            if window:
                with restore.seed_window(ctx):
                    for _ in screens:
                        ctx.tree()
                    if flag is not None:
                        restore.check_flag_secure(ctx)
            else:
                for _ in screens:
                    ctx.tree()
            for _ in after:
                ctx.tree()
        v = run_session(body, lambda: replies.pop(0), [window_dump(flag)] if window and flag is not None else [])
        m = v['measurements']
        def kind(e):
            if 'securePage lost) on' in e:
                return 'lost'
            if 'window flag' in e:
                return 'flag'
            return 'word' if e.startswith("a word of the run's seed on ") else e
        return [kind(e) for e in v['errors']], \
            (m.get('seed_words_on_screens'), m.get('seed_words_on_secure_screens'), m.get('seed_words_offscreen'),
             m.get('seed_words_securepage_lost'))

    def test_every_item_is_classified(self):
        two = ' '.join(SEED[:2])
        toast = it('M3Text_QMLTYPE_5', 1, text=f'saved {SEED[3]}', rect=(20, 820, 200, 20))
        first = [it('M3Text_QMLTYPE_5', 1, text=f'saved {SEED[3]}', rect=(20, 820, 200, 20))]
        rows = {
            'the page, secure': self.session([(seed_screen(two), True)]),
            'two allowed trees': self.session([(seed_screen(SEED[0]), True), (seed_screen(two), True)]),
            'allowed, then a forbidden item after it': self.session([(seed_screen(two, [toast]), True)]),
            'a forbidden item before the page': self.session([((lambda t: t[:1] + first + t[1:])(seed_screen(two)), True)]),
            'the page, not secure': self.session([(seed_screen(two), False)]),
            'the page behind, not secure': self.session([(seed_screen(two, x=411), False)]),
            'the page, secure, without a window': self.session([(seed_screen(two), True)], window=False),
            'the window flag missing': self.session([(seed_screen(two), True)], flag=False),
            'another secure page with the words': self.session([([it('QQuickRootItem', 0, rect=(0, 0, 412, 900)),
                                                                  it('WCCreateSeed_QMLTYPE_3', 1),
                                                                  it('QQuickText', 2, text=two)], True)]),
        }
        word, lost, flag = 'word', 'lost', 'flag'
        self.assertEqual({
            'the page, secure': ([], (0, 1, None, None)),
            'two allowed trees': ([], (0, 2, None, None)),
            'allowed, then a forbidden item after it': ([word], (1, 1, None, None)),
            'a forbidden item before the page': ([word], (1, 1, None, None)),
            'the page, not secure': ([lost], (0, None, None, 1)),
            'the page behind, not secure': ([], (0, None, 1, None)),
            'the page, secure, without a window': ([word], (1, None, None, None)),
            'the window flag missing': ([flag], (0, 1, None, None)),
            'another secure page with the words': ([word], (1, None, None, None)),
        }, rows)

    def test_after_the_window_nothing_is_allowed(self):
        """F2 (review round 1, B2; plan v1 surface rows «the window not closed after the wizard»): the same secure seed page
        polled inside the window is allowed, polled once more after the window closed is the error D8'"""
        two = ' '.join(SEED[:2])
        got = self.session([(seed_screen(two), True)], after=[(seed_screen(two), True)])
        self.assertEqual((['word'], (1, 1, None, None)), got)


class SeedKeyboardPage:
    """the WCHaveSeed page as restore.type_seed reads it, scripted (the recorded fixture's texts are masked, so the labels
    are written here): the app's keyboard with a key per letter, a suggestion chip offering the seed's next word, the
    field holding the words closed so far. A tap on the chip closes that word; a tap on a letter changes nothing (the
    chip is offered at once)"""
    CHIP = (16, 470, 80, 32)

    def __init__(self, words):
        self.words, self.typed = list(words), []

    def reply(self):
        its = [it('QQuickRootItem', 0, rect=(0, 0, 411, 866)), it('WCHaveSeed_QMLTYPE_267', 1, rect=(0, 64, 411, 730)),
               it('TextArea_QMLTYPE_142', 2, text=' '.join(self.typed), rect=(16, 136, 379, 80)),
               it('M3SeedKeyboard_QMLTYPE_258', 2, rect=(0, 514, 411, 280))]
        its += [it('M3Text_QMLTYPE_5', 3, text=ch, rect=(4 + 15 * n, 530, 14, 40))
                for n, ch in enumerate('abcdefghijklmnopqrstuvwxyz')]
        if len(self.typed) < len(self.words):
            its.append(it('M3SuggestionChip_QMLTYPE_7', 2, text=self.words[len(self.typed)], rect=self.CHIP))
        return {'result': {'items': its}, 'secure': True}

    def tap(self, x, y):
        x0, y0, w, h = self.CHIP
        if (x, y) == (x0 + w / 2, y0 + h / 2) and len(self.typed) < len(self.words):
            self.typed.append(self.words[len(self.typed)])


class TestWindowFlagEveryWindow(unittest.TestCase):
    """F1 (review round 1: B1 = A3; plan v2 Р2 / E5): Android's FLAG_SECURE is judged in EVERY seed entry window of a
    session — runner.run() over windows where the REAL restore.type_seed types the seed on a scripted keyboard page
    (SeedKeyboardPage) and so calls the REAL restore.check_flag_secure, whose `dumpsys window windows` is the recorded
    block (window_dump) as recorded or with its SECURE taken out; the judge is the REAL runner.seed_window_errors"""
    maxDiff = None
    FLAG = ("the seed entry page's window has no FLAG_SECURE (dumpsys window): securePage lost (window flag) in seed "
            "window ")
    UNREAD = "Android's flag of the seed entry page's window never read (dumpsys window) in seed window "

    def session(self, windows):
        """one seed window per entry of `windows`: 'secure' / 'not secure' — the seed typed, the flag read over the dump
        with / without SECURE; 'two reads' — no seed typed, the flag read twice, without SECURE then with it; None — the
        window opened, nothing typed or read. Returns (errors, the measurement)"""
        page = SeedKeyboardPage(SEED)
        dumps = []
        for w in windows:
            dumps += {'secure': [window_dump(True)], 'not secure': [window_dump(False)],
                      'two reads': [window_dump(False), window_dump(True)], None: []}[w]

        def body(ctx):
            for w in windows:
                with restore.seed_window(ctx):
                    page.typed = []                     # a new phone: the field empty
                    if w in ('secure', 'not secure'):
                        restore.type_seed(ctx)
                        if page.typed != SEED:
                            raise AssertionError(f'the scripted page holds {len(page.typed)} words after type_seed')
                    elif w == 'two reads':
                        restore.check_flag_secure(ctx)
                        restore.check_flag_secure(ctx)
        v = run_session(body, page.reply, dumps, tap=page.tap)
        return v['errors'], v['measurements'].get('seed_window_flag_secure', 'absent')

    def test_every_window_has_its_own_flag(self):
        f, u = self.FLAG, self.UNREAD
        rows = {
            'one window': self.session(['secure']),
            'one window without SECURE': self.session(['not secure']),
            'without SECURE, then with it': self.session(['not secure', 'secure']),
            'with SECURE, then without it': self.session(['secure', 'not secure']),
            'two reads in one window: without SECURE, then with it': self.session(['two reads']),
            'a window whose flag was never read': self.session(['secure', None]),
            'three windows, as in a smoke part': self.session(['secure', 'secure', 'secure']),
        }
        self.assertEqual({
            'one window': ([], [True]),
            'one window without SECURE': ([f + '1 of 1'], [False]),
            'without SECURE, then with it': ([f + '1 of 2'], [False, True]),
            'with SECURE, then without it': ([f + '2 of 2'], [True, False]),
            'two reads in one window: without SECURE, then with it': ([f + '1 of 1'], [False]),
            'a window whose flag was never read': ([u + '2 of 2'], [True, None]),
            'three windows, as in a smoke part': ([], [True, True, True]),
        }, rows)

    def test_a_read_outside_a_window_is_refused(self):
        """a read after its window closed never fills that window's slot: a harness error, the slot stays None"""
        def body(ctx):
            with restore.seed_window(ctx):
                pass
            restore.check_flag_secure(ctx)
        v = run_session(body, lambda: None, [window_dump(True)])
        self.assertEqual((['Ф7 seed: the window flag read outside a seed entry window'], [None]),
                         (v['errors'], v['measurements'].get('seed_window_flag_secure')))

    def test_a_session_without_a_seed_window_is_as_before(self):
        """S1–S20: no seed window — no error and no measurement beyond the one every session had"""
        v = run_session(lambda ctx: ctx.tree(), lambda: {'result': {'items': [it('QQuickRootItem', 0)]}, 'secure': False})
        self.assertEqual(([], ['seed_words_on_screens']), (v['errors'], sorted(v['measurements'])))


class TestWindowFlags(unittest.TestCase):
    """restore.window_flags over the app's window block of `dumpsys window windows` recorded on the emulator while the seed
    was typed (fixtures/f7-dumpsys-window.txt, smoke 8d24bf912-20261213-033023)"""

    def test_the_apps_window_only(self):
        with open(os.path.join(EMU, 'fixtures', 'f7-dumpsys-window.txt'), encoding='utf-8') as f:
            rec = f.read()
        other = '  Window #3 Window{1a2b u0 com.android.systemui/StatusBar}:\n    mAttrs={(0,0)\n      fl=NOT_FOCUSABLE SECURE\n'
        rows = {'recorded': other + rec, 'SECURE dropped': other + rec.replace('fl=LAYOUT_IN_SCREEN SECURE ', 'fl=LAYOUT_IN_SCREEN '),
                'no window of the app': other}
        got = {k: (lambda f: None if f is None else 'SECURE' in f)(restore.window_flags(v)) for k, v in rows.items()}
        self.assertEqual({'recorded': True, 'SECURE dropped': False, 'no window of the app': None}, got)


class _NewPhoneDev:
    """a device that writes what it is told into `log`; the app's logs as {name: bytes}"""

    def __init__(self, log):
        self.log, self.stopped_pids, self.files, self.alive = log, set(), {}, [4100, 4101]

    def stop_all(self):
        self.log.append('stop_all')
        if self.alive:          # the app's last line, written as it is stopped: lost if the logs were read before
            for n in sorted(self.files):
                self.files[n] += (TestNewPhoneOrder.ERR.format('at the stop') + '\n').encode()
        self.stopped_pids.update(self.alive)
        self.alive = []
        return [4100, 4101]

    def clear_data(self):
        self.log.append('pm clear')
        self.files = {}

    def shell(self, cmd, **kw):
        self.log.append(cmd.split()[0] + ' ' + cmd.split()[1] if cmd.startswith(('pm', 'dumpsys')) else cmd)
        return ''

    def app_log_sizes(self):
        return {n: len(b) for n, b in self.files.items()}

    def get(self, name):
        return self.files.get(name)

    def app_log_since(self, sizes):
        from emutest.device import Device
        return Device.app_log_since(self, sizes)

    def pids(self):
        return list(self.alive)

    def logcat_offset(self):
        return 0

    def logcat_since(self, off, end=None):
        return []


class TestNewPhoneOrder(unittest.TestCase):
    ERR = '20261213T040623.663057Z |    ERROR | x | an error {}'

    def ctx(self, overlaid=()):
        log = []
        c = runner.Ctx.__new__(runner.Ctx)
        c.dev = _NewPhoneDev(log)
        exp = [r'an error before$', r'an error at the stop$', r'an error after$']
        c.options = {'overlaid': list(overlaid), 'expect_log': exp} if overlaid else {'expect_log': exp}
        c.allowlist_lines, c.measure, c.unlocked, c.cleared, c.f7 = [], {}, False, False, {'a': 1}
        c.faults = {'f': {'layer': 'py', 'target': 'electrum/x.py'}}
        c.dev.files = {'l1': (self.ERR.format('before') + '\n').encode()}
        c.log_sizes, c.applog_found, c.expected_lines = {}, [], 0
        c.provision_config = lambda: log.append('provision_config')
        c.overlay = lambda f: log.append(f'overlay {f}')

        def start_app(py_targets=()):
            log.append(f'start {list(py_targets)}')
            c.dev.alive = [4200]
            c.dev.files = dict(c.dev.files, **{f'l{len(log)}': (self.ERR.format('after') + '\n').encode()})
            return {}, {}
        c.start_app = start_app
        c.wait_for = lambda pred, timeout, step=1.0: 'WCWalletName'
        return c, log

    def test_the_order_and_the_logs_across_the_clear(self):
        got = {}
        for label, overlaid in (('no fault', ()), ('a fault', ('f',))):
            c, log = self.ctx(overlaid)
            with mock.patch.object(restore, 'restore_wizard', lambda ctx: log.append('wizard')):
                restore.new_phone(c)
            c.judge_applog()
            got[label] = (log, sorted(c.dev.stopped_pids), c.expected_lines, c.applog_found, c.cleared)
        base = ['stop_all', 'pm clear', 'dumpsys package', 'pm grant', 'provision_config', 'start []']
        # the lines: before the scenario's clear (1), the app's last at its stop (1), the new phone's (1); with a fault the
        # unpacking start's process stops too (its last line: 1) and the start with the fault writes its own file (1)
        self.assertEqual({'no fault': (base + ['wizard'], [4100, 4101], 3, [], True),
                          'a fault': (base + ['stop_all', 'overlay f', 'start [\'electrum/x.py\']', 'wizard'],
                                      [4100, 4101, 4200], 5, [], True)}, got)

    def test_after_the_clear(self):
        c, _log = self.ctx()
        c.cleared = True
        refused = {}
        try:
            runner.Ctx.provision(c)
        except HarnessError as e:
            refused['provision'] = str(e)
        c.logcat_mark = 0
        try:
            c.run_scenario(types.SimpleNamespace(ID='S5', run=lambda ctx: []))
        except HarnessError as e:
            refused['a scenario not F7'] = str(e)
        self.assertEqual({'provision': 'provision after `pm clear`: the stand\'s W1 is never put on the new phone (Ф7)',
                          'a scenario not F7': 'S5 after `pm clear`: the stand\'s W1 is gone, only a Ф7 scenario may run now'},
                         refused)


class TestWalletPath(unittest.TestCase):
    """D12 after Ф7 (coord82's decision of 13.12, BR-570): after `pm clear` only the lines from the first `load wallet` on,
    each exactly the new phone's path; before it — the stand's regtest path, every line"""
    D = '/data/user/0/app.platurum.test.electrum/files/data'

    def check(self, lines, cleared):
        c = runner.Ctx.__new__(runner.Ctx)
        c.cleared = cleared
        log = ['20261213T030100.000000Z |     INFO | storage.WalletStorage | ' + l if l.startswith('wallet path')
               else '20261213T030100.000000Z |    DEBUG | gui.qml.qedaemon | ' + l for l in lines]
        c.dev = types.SimpleNamespace(pid=lambda: 1, app_log=lambda pid: log)
        try:
            c.check_wallet_path()
            return 'ok'
        except HarnessError as e:
            return str(e)

    def test_d12_after_the_clear(self):
        d = self.D
        wizard = [f'wallet path {d}/wallets/w', f'wallet path {d}/wallets/w1']
        rows = {
            '(a) the wizard\'s names before load wallet, cleared': (wizard + [f'load wallet {d}/wallets/w1',
                                                                             f'wallet path {d}/wallets/w1'], True),
            '(b) another path after load wallet, cleared': (wizard + [f'load wallet {d}/wallets/w1',
                                                                    f'wallet path {d}/wallets/w1',
                                                                    f'wallet path {d}/wallets/w1walle'], True),
            '(c) the same lines in an ordinary boot': (wizard + [f'load wallet {d}/regtest/wallets/w1',
                                                               f'wallet path {d}/regtest/wallets/w1'], False),
            'an ordinary boot': ([f'load wallet {d}/regtest/wallets/w1', f'wallet path {d}/regtest/wallets/w1'], False),
            'cleared, the regtest path': ([f'load wallet {d}/regtest/wallets/w1', f'wallet path {d}/regtest/wallets/w1'],
                                          True),
            'ordinary, a path that only ends the same': ([f'wallet path /x{d}/regtest/wallets/w1'], False),
        }
        got = {k: self.check(*v) for k, v in rows.items()}
        self.assertEqual({
            '(a) the wizard\'s names before load wallet, cleared': 'ok',
            '(b) another path after load wallet, cleared': f'boot: the app opened another path (2 wallet path lines, 1 not '
                                                         f'{d}/wallets/w1)',
            '(c) the same lines in an ordinary boot': f'boot: the app opened another path (3 wallet path lines, 2 not '
                                                    f'{d}/regtest/wallets/w1)',
            'an ordinary boot': 'ok',
            'cleared, the regtest path': f'boot: the app opened another path (1 wallet path lines, 1 not {d}/wallets/w1)',
            'ordinary, a path that only ends the same': f'boot: the app opened another path (1 wallet path lines, 1 not '
                                                      f'{d}/regtest/wallets/w1)'}, got)


class TestJudges(unittest.TestCase):
    def test_step(self):
        good = {'page': True, 'title': 'Get your Lightning funds back',
                'rows': ['Open a backup file', 'Paste a backup string', 'Scan a backup QR code'], 'line': True,
                'after_later': False}
        rows = {'good': good, 'no page': {'page': False, 'title': None, 'rows': [], 'line': False},
                'a row missing': {**good, 'rows': good['rows'][:2]}, 'no line': {**good, 'line': False},
                'still there after Later': {**good, 'after_later': True}}
        got = {k: safety.judge_step(v) for k, v in rows.items()}
        self.assertEqual({
            'good': (True, ''),
            'no page': (False, 'no «Get your Lightning funds back» page after the restored wallet loaded and a round of '
                               'the tabs'),
            'a row missing': (False, "rows missing: ['Scan a backup QR code'] (rows: ['Open a backup file', "
                                     "'Paste a backup string'])"),
            'no line': (False, 'no line «You can come back to this in Settings → “Channel backup”.»'),
            'still there after Later': (False, 'the page is still there after «Later» and a round of the tabs')}, got)

    def test_second_start(self):
        rows = {'home': {'outcome': 'home', 'after_round': False},
                'the step at the unlock': {'outcome': 'restore_step', 'title': 'Get your Lightning funds back',
                                           'after_round': True},
                'the step after the round': {'outcome': 'home', 'after_round': True}}
        got = {k: safety.judge_second_start(v)[0] for k, v in rows.items()}
        self.assertEqual({'home': True, 'the step at the unlock': False, 'the step after the round': False}, got)

    def test_to_local(self):
        rows = {'anchors, to_local, to_remote': ([(0, 330), (1, 330), (2, 1_481_234), (3, 480_000)], 480_000),
                'no anchors': ([(0, 480_000), (1, 1_481_234)], 480_000),
                'two left': ([(0, 330), (1, 1_000), (2, 2_000), (3, 480_000)], 480_000),
                'Ci has nothing (its output is dust: no output)': ([(0, 330), (1, 330), (2, 1_481_234)], 0)}
        got = {k: safety.commitment_to_local(*v) for k, v in rows.items()}
        self.assertEqual({'anchors, to_local, to_remote': 2, 'no anchors': 1, 'two left': None,
                          'Ci has nothing (its output is dust: no output)': 2}, got)

    def test_close(self):
        sweep_ok = {'outpoint': 'cc:2', 'spender': {'txid': 'dd', 'confirmations': 1}, 'outputs_ismine': [('bcrt1q', True)]}
        good = {'spender_txid': 'bb', 'want_txid': 'bb', 'record_ctn': 9, 'ci_remote_ctn': 9, 'sweep': sweep_ok}
        rows = {'good': good, 'copy A published': {**good, 'spender_txid': 'aa'},
                'unspent': {**good, 'spender_txid': None, 'sweep': None},
                'the copy behind Ci': {**good, 'ci_remote_ctn': 11},
                'to_local unswept': {**good, 'sweep': {**sweep_ok, 'spender': None}},
                'swept elsewhere': {**good, 'sweep': {**sweep_ok, 'outputs_ismine': [('bcrt1qx', False)]}}}
        got = {k: safety.judge_close(v) for k, v in rows.items()}
        self.assertEqual({
            'good': (True, ''),
            'copy A published': (False, 'the funding is spent by aa, not by the commitment of the newest copy bb (ctn 9)'),
            'unspent': (False, "Ci's funding is unspent: no closing from the copy"),
            'the copy behind Ci': (False, "the newest copy's record has ctn 9, Ci's remote ctn is 11"),
            'to_local unswept': (False, "to_local not swept to W1: expected a confirmed transaction spending cc:2 (Ci's "
                                        "to_local) to W1; it is unspent"),
            'swept elsewhere': (False, "to_local not swept to W1: the spender dd of cc:2 pays addresses that are not W1's "
                                       "(w1watch): ['bcrt1qx']")}, got)

    def test_copy(self):
        want = {'aa' * 32: 5, 'bb' * 32: 9}
        good = {'kind': 'keyed', 'ids': sorted(want), 'states': [{'id': 'aa' * 32, 'ctn': 5, 'kind': 'clean'},
                                                                 {'id': 'bb' * 32, 'ctn': 9, 'kind': 'clean'}]}
        rows = {'good': good, 'legacy': {**good, 'kind': 'legacy'},
                'a stale record': {**good, 'states': [good['states'][0], {'id': 'bb' * 32, 'ctn': 9, 'kind': 'stale'}]},
                'behind': {**good, 'states': [good['states'][0], {'id': 'bb' * 32, 'ctn': 7, 'kind': 'clean'}]}}
        got = {k: len(restore.judge_copy(v, want)) for k, v in rows.items()}
        self.assertEqual({'good': 0, 'legacy': 1, 'a stale record': 1, 'behind': 1}, got)


class TestRoundOfTabs(unittest.TestCase):
    """G1: a restore page found over Home before or after a `nav` that failed is the round's value"""

    def test_g1(self):
        page = [it('QQuickRootItem', 0), it('M3Page_QMLTYPE_1', 1, name='channelBackupRestorePage')]
        home = [it('QQuickRootItem', 0), it('QQuickItem', 1, name='homePartOnchain')]

        def run(trees, nav_raises):
            c = types.SimpleNamespace(tree=lambda: trees.pop(0) if len(trees) > 1 else trees[0])

            def nav(ctx, label):
                if nav_raises:
                    raise HarnessError(f'no «{label}» in the navigation bar')
            with mock.patch.object(places, 'nav', nav):
                try:
                    return restore.round_of_tabs(c)
                except HarnessError as e:
                    return str(e)
        got = {'Home, the round fine': run([home], False), 'the page at once': run([page], False),
               'the page came during the failing nav': run([home, page], True),
               'nav fails on Home': run([home], True)}
        self.assertEqual({'Home, the round fine': False, 'the page at once': True,
                          'the page came during the failing nav': True,
                          'nav fails on Home': 'no «Settings» in the navigation bar'}, got)


class TestDecoderTxid(unittest.TestCase):
    """C11 (F6): the decoder's txid of a clean record — sha256d of the record's commitment bytes — equals the txid the
    product's Transaction gives the same commitment (a second implementation, not the decoder's formula)"""

    def test_txid_of_a_real_commitment(self):
        from electrum import constants, lnutil
        from electrum.transaction import PartialTransaction, PartialTxInput, PartialTxOutput, Transaction, TxOutpoint
        from tests import channel_backup_vectors as V
        from tests.test_android_emulator_safety import _key_by_hand
        saved = constants.net
        self.addCleanup(setattr, constants, 'net', saved)
        import backupdecode
        dec = backupdecode.Decoder(ROOT, '9dk')
        txin = PartialTxInput(prevout=TxOutpoint(txid=bytes.fromhex('11' * 32), out_idx=1))
        txin.nsequence = 0x80a1b2c3
        outs = [PartialTxOutput(scriptpubkey=bytes.fromhex('0014' + '22' * 20), value=480_000),
                PartialTxOutput(scriptpubkey=bytes.fromhex('0020' + '33' * 32), value=1_481_234)]
        tx = PartialTransaction.from_io([txin], outs, locktime=0x20d4e5f6, version=2, BIP69_sort=False)
        raw = bytes.fromhex(tx.serialize_to_network(include_sigs=False, force_legacy=True))
        want = Transaction(raw.hex()).txid()

        def record(cid, kind, ctn, commitment=b''):
            head = (b'\x01' + bytes.fromhex(cid) + bytes([kind]) + ctn.to_bytes(8, 'big') + (1700000000).to_bytes(8, 'big')
                    + b'\x02' * 33 + b'\x03' * 33 + (7).to_bytes(8, 'big') + b'\x01' + b'\x00' + b'\x5a' * 32
                    + (8).to_bytes(8, 'big'))
            return head + (bytes([len(commitment)]) + commitment + b'\xbb' * 64 if kind == 1 else b'')
        text = lnutil.encrypt_channel_backup_package([bytes.fromhex(V.RECORD)], _key_by_hand('9dk'),
                                                     states=[record(V.CHANNEL_ID, 1, 6, raw), record('ab' * 32, 2, 5)])
        got = dec.decode(text.encode())
        self.assertEqual(({V.CHANNEL_ID: want, 'ab' * 32: None}, True),
                         ({s['id']: s['txid'] for s in got['states']}, V.CHANNEL_ID in got['delays']))


def _fake(case):
    from tests.test_android_emulator_harness import _FakeAdb
    return _FakeAdb(case)


def _script(fake, name, text):
    path = os.path.join(fake.tmp, 'bin', name)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    os.chmod(path, 0o755)


class TestAppLogRead(unittest.TestCase):
    """C1 (BR-563 item 1, E2, F7): the REAL Device over the stand-in adb; a refused `run-as` answers as recorded on the
    emulator (fixtures/runas-refused.txt: its stdout, `adb exec-out` exiting 0)"""

    def refused(self):
        with open(os.path.join(EMU, 'fixtures', 'runas-refused.txt'), encoding='utf-8') as f:
            lines = f.read().split('\n')
        code = int(next(l for l in lines if l.startswith('# exit ')).split()[-1])
        out = '\n'.join(l for l in lines if l and not l.startswith('#'))
        return out, code

    def test_c1(self):
        got = {}
        fake = _fake(self)
        fake.app_file('files/data/logs/electrum_log_20261213T030000Z_4000.log', 'x\n')
        got['a log file'] = fake.dev.app_log_sizes()
        out, code = self.refused()
        _script(fake, 'run-as', f'#!/bin/sh\necho \'{out}\'\nexit {code}\n')
        try:
            got['run-as refused'] = fake.dev.app_log_sizes()
        except HarnessError as e:
            got['run-as refused'] = str(e).split(':')[0]
        fake2 = _fake(self)
        import shutil
        shutil.rmtree(os.path.join(fake2.app, 'files'))
        got['no files dir (after pm clear)'] = fake2.dev.app_log_sizes()
        with open(os.path.join(fake2.state, 'pid'), 'w') as f:
            f.write('4200\n')
        try:
            got['no log file, the app alive'] = fake2.dev.app_log_since({})
        except HarnessError as e:
            got['no log file, the app alive'] = str(e)
        self.assertEqual({'a log file': {'files/data/logs/electrum_log_20261213T030000Z_4000.log': 2},
                          'run-as refused': "run-as failed reading the app's logs",
                          'no files dir (after pm clear)': {},
                          'no log file, the app alive': "no log file of the app while it runs: the app's logs read as none"},
                         got)


class TestRebootLogcat(unittest.TestCase):
    """C3 (BR-563 item 2): after `adb reboot` a new `adb logcat` that dies at once (M1 of review B: never restarted) is a
    harness error; one that writes the new boot's header gives boot_mark at it"""

    def test_c3(self):
        from tests.test_android_emulator_harness import _FAKE_ADB
        got = {}
        fake = _fake(self)
        _script(fake, 'adb', _FAKE_ADB.replace("exec sleep 60 ;;", "exec sleep 5 ;;"))
        with open(fake.logcat, 'w') as f:
            f.write('12-12 09:59:59.000   200   200 I app     : a line of the boot before\n')
        fake.dev.reboot(timeout=30, logcat_bound=10)
        got['alive'] = fake.dev.boot_mark
        fake.dev.logcat.kill()
        fake.dev.logcat.wait()
        dead = _fake(self)
        _script(dead, 'adb', _FAKE_ADB.replace("""        echo '--------- beginning of main'; echo '12-12 10:00:00.000   100   100 I init    : the new boot'
        exec sleep 60 ;;""", "        exit 0 ;;"))
        try:
            dead.dev.reboot(timeout=30, logcat_bound=3)
            got['M1: no logcat'] = 'no error'
        except HarnessError as e:
            got['M1: no logcat'] = str(e)[:47]
        self.assertEqual({'alive': len('12-12 09:59:59.000   200   200 I app     : a line of the boot before\n'),
                          'M1: no logcat': 'no live `adb logcat` of the new boot within 3 s'}, got)


class TestProofNeedsExpectedLines(unittest.TestCase):
    """C2 (BR-563 item 1): the real runner.prove() — an `expect_log` fault red on its check with 0 expected lines found
    is not proven (its log reading was blind); 2 lines: proven"""

    def test_c2(self):
        from tests.test_android_emulator_harness import TestProofJudge, _JudgeCtx
        j = TestProofJudge()
        got = {}
        for n in (0, 2):
            ctx = _JudgeCtx([j.green(), {**j.red(), 'expected_log_lines': n}, j.green()])
            ctx.faults['f']['expect_log'] = ['x$']
            with mock.patch.object(runner, 'load_scenario', lambda _sid: j.scen()):
                _s, proofs = runner.prove(ctx, 'S1')
            got[n] = proofs[0]['status']
        self.assertEqual({0: 'not proven', 2: 'proven'}, got)


class TestRebootTail(unittest.TestCase):
    """C4 (BR-563 item 3): Ctx.reboot judges the shutdown's tail with the app's pids registered, the new boot without
    them; the mark moves to the new boot's header"""

    def test_c4(self):
        pkg = 'app.platurum.test.electrum'
        before = f'12-13 03:00:00.000  1000  1000 I ActivityManager: Process {pkg} (pid 4100) has died: fore TOP\n'
        tail = f'12-13 03:00:01.000  1000  1000 I ActivityManager: Process {pkg}:channelwatch (pid 4101) has died: cch\n'
        tail2 = f'12-13 03:00:01.500  1000  1000 I ActivityManager: Process {pkg} (pid 4102) has died: fore TOP\n'
        head = '--------- beginning of main\n'
        new = f'12-13 03:01:00.000  1000  1000 I ActivityManager: Process {pkg} (pid 4101) has died: fore TOP\n'
        log = {'text': before}

        class Dev:
            stopped_pids = {4100}
            boot_mark = None

            def logcat_offset(self):
                return len(log['text'].encode())

            def logcat_since(self, off, end=None):
                b = log['text'].encode()
                return b[off:end].decode().split('\n')

            def pids(self):
                return [4101, 4102]

            def reboot(self):
                self.boot_mark = len((before + tail + tail2).encode())
                log['text'] = before + tail + tail2 + head + new
                return 30.0

        c = runner.Ctx.__new__(runner.Ctx)
        c.dev, c.options, c.allowlist_lines, c.measure = Dev(), {}, [], {}
        c.logcat_mark, c.logcat_hits = 0, []
        c.stand = types.SimpleNamespace(b=types.SimpleNamespace(settled=lambda: {}, wait_gone=lambda n: 0.0),
                                        f1={'w1_node': 'x'})
        with mock.patch.object(runner, 'wifi_route_ok', lambda dev: True):
            c.reboot()
        c.judge_logcat()
        self.assertEqual(([('death', new.strip())], len((before + tail + tail2).encode()) + len(head + new)),
                         ([(k, l.strip()) for k, l in c.logcat_hits], c.logcat_mark))


class TestOpenWalletDialog(unittest.TestCase):
    """C5, C6 (BR-564)"""

    def page(self, y=300, dialog=True):
        its = [it('QQuickRootItem', 0, rect=(0, 0, 412, 900)), it('WalletsPage_QMLTYPE_1', 1),
               it('QQuickTextField', 2, placeholderText='Search', rect=(20, 60, 300, 40))]
        if dialog:
            its += [it('QQuickPopupItem', 1, title='Open Wallet', rect=(20, y, 372, 300)),
                    it('M3Text_QMLTYPE_2', 2, text='Enter the password of the wallet', rect=(40, y + 40, 300, 20)),
                    it('QQuickTextField', 2, rect=(40, y + 100, 300, 40))]
        return its

    def test_c5_the_field_only_inside_the_dialog(self):
        c = runner.Ctx.__new__(runner.Ctx)
        self.assertEqual((5, None), (c.password_field(self.page()), c.password_field(self.page(dialog=False))))

    def test_c6_the_tap_waits_for_a_still_dialog(self):
        trees = [self.page(500), self.page(300), self.page(300)]
        c = runner.Ctx.__new__(runner.Ctx)
        c.tree = lambda: trees.pop(0)
        with mock.patch.object(runner.time, 'sleep', lambda s: None):
            got = c.stable_dialog()
        gone = runner.Ctx.__new__(runner.Ctx)
        gone.tree = lambda: self.page(dialog=False)
        self.assertEqual((300, 0, None), (got[3]['rect'][1], len(trees), gone.stable_dialog()))


class TestDocsUiRedump(unittest.TestCase):
    """C7 (BR-564): _tap_node dumps again until the node is there"""

    def test_c7(self):
        node = {'text': 'Download', 'desc': '', 'rid': 'android:id/title', 'pkg': 'com.android.documentsui',
                'center': (300.0, 700.0)}

        def run(dumps, still=False):
            taps = []
            ctx = types.SimpleNamespace(measure={}, dev=types.SimpleNamespace(tap=lambda x, y: taps.append((x, y))))
            seq = list(dumps)
            clock = {'t': 0.0}

            def tick(s):
                clock['t'] += s
            with mock.patch.object(places, 'uia_nodes', lambda ctx: seq.pop(0) if len(seq) > 1 else seq[0]), \
                    mock.patch.object(places.time, 'sleep', tick), \
                    mock.patch.object(places.time, 'time', lambda: clock['t']):
                try:
                    places._tap_node(ctx, lambda n: n['text'] == 'Download', 'folder Download', still=still)
                except HarnessError as e:
                    return str(e)
            return taps, ctx.measure.get('docsui_redumps', 0)
        moved = dict(node, center=(300.0, 650.0))
        got = {'on the third dump': run([[], [], [node]]), 'never': run([[]]),
               'still: after two equal dumps': run([[], [moved], [node], [node]], still=True)}
        self.assertEqual({'on the third dump': ([(300.0, 700.0)], 2),
                          'never': 'DocumentsUI: no folder Download within 10 s',
                          'still: after two equal dumps': ([(300.0, 700.0)], 3)}, got)


class TestTreeOnlyThroughCtxLinter(unittest.TestCase):
    """linter: reads restore.py and scenarios/s21–s23.py as text — no `probe.` read beside ctx.tree()"""

    def test_no_probe_reads(self):
        got = {}
        for rel in ('emutest/restore.py', 'scenarios/s21.py', 'scenarios/s22.py', 'scenarios/s23.py'):
            with open(os.path.join(EMU, rel), encoding='utf-8') as f:
                got[rel] = len(re.findall(r'\bprobe\.', f.read()))
        self.assertEqual({'emutest/restore.py': 0, 'scenarios/s21.py': 0, 'scenarios/s22.py': 0, 'scenarios/s23.py': 0}, got)


class TestCopyNamesLinter(unittest.TestCase):
    """linter: reads electrum/wordlist/english.txt as text — the copies' names hold no BIP39 word"""

    def test_no_bip39_word(self):
        with open(os.path.join(ROOT, 'electrum', 'wordlist', 'english.txt'), encoding='utf-8') as f:
            words = set(f.read().split())
        got = {k: [w for w in re.findall(r'[a-z]+', n) if w in words] for k, n in restore.NAMES.items()}
        self.assertEqual({'a': [], 'b': []}, got)


if __name__ == '__main__':
    unittest.main()
