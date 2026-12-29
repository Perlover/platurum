"""Platurum (BR-819, BR-820, track emu-daily): what S36–S40 judge by, on the desktop; no emulator here.

Each judge gets the good reads and every bad one it must tell; the expected values are literals. The reads of the app's window
are the probe's items, typed here. The scenarios' steps are measured on the emulator alone (README, S36–S40).
"""
import datetime
import os
import sys
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)

from emutest import daily, runner  # noqa: E402
from emutest.device import HarnessError  # noqa: E402


def item(text='', cls='M3Text', depth=2, **kw):
    return {'text': text, 'class': cls, 'depth': depth, 'rect': [0, 0, 10, 10], **kw}


def said(rows):
    """{name: (ok, message)} → the messages of the red ones, the names of the green ones"""
    return {k: msg for k, (ok, msg) in rows.items() if not ok}, sorted(k for k, (ok, _msg) in rows.items() if ok)


class TestDailyReads(unittest.TestCase):

    def test_the_balance_of_a_part_of_home(self):
        its = [item(name='homePartOnchain', depth=1), item('Onchain'), item('2\u00a0500\u00a0000'), item('17'),
               item(name='homePartLightning', depth=1), item('Lightning'), item('≈ 5'), item('1\u202f500\u202f000')]
        self.assertEqual((2_500_000, 1_500_000, None), (daily.onchain(its), daily.lightning(its), daily.lightning(its[:4])))

    def test_a_figure_or_none(self):
        self.assertEqual([10_000, 0, None, None, None, None],
                         [daily.sat(t) for t in ('10 000', '0', '-10 000', '10 000 sat', '', None)])

    def test_buttons_are_the_buttons_alone(self):
        its = [item('Pay...', 'TxDialogButtonBar'), item('Pay...', 'M3Button_QMLTYPE_7', enabled=False), item('Save', 'M3Button')]
        self.assertEqual([(1, False)], daily.buttons(its, 'Pay...'))

    def test_the_keyboard_by_android(self):
        def ctx(dump):
            return types.SimpleNamespace(dev=types.SimpleNamespace(shell=lambda cmd, check=True: dump))
        self.assertEqual((True, False, False), (daily.keyboard_up(ctx('  mInputShown=true\n')),
                                                daily.keyboard_up(ctx('  mInputShown=false\n')), daily.keyboard_up(ctx(''))))


class TestQuitAfterPayment(unittest.TestCase):

    def setUp(self):
        self.s = runner.load_scenario('S36')

    def test_the_record_after_the_quit(self):
        j = self.s.judge_record
        self.assertEqual(({
            'the old one': 'B\'s ctn 1 → 3; after the quit the file holds (1, \'clean\'), expected (3, \'clean\')',
            'not calm': 'B\'s ctn 1 → 3; after the quit the file holds (3, \'stale\'), expected (3, \'clean\')',
            'none': 'B\'s ctn 1 → 3; after the quit the file holds None, expected (3, \'clean\')',
            'no payment': 'B\'s ctn 3 → 3; after the quit the file holds (3, \'clean\'), expected (3, \'clean\')'}, ['newest']),
            said({'newest': j(1, 3, (3, 'clean')), 'the old one': j(1, 3, (1, 'clean')), 'not calm': j(1, 3, (3, 'stale')),
                  'none': j(1, 3, None), 'no payment': j(3, 3, (3, 'clean'))}))

    def test_the_line_of_the_quit(self):
        def line(wallets, left):
            return (f'20261229T120000Z |     INFO | gui.qml.qechannelbackup | channel backup: the quit: {wallets} wallets had '
                    f'something to hand out, {left} not done, 0.2 s')
        rows = {'one line': [line(1, 0)], 'left': [line(1, 1)], 'nothing': ['another line'], 'twice': [line(1, 0)] * 2}
        red, green = said({k: self.s.judge_log(self.s.quit_lines(v)) for k, v in rows.items()})
        self.assertEqual((['left', 'nothing', 'twice'], ['one line']), (sorted(red), green))

    def test_the_end_of_the_process(self):
        red, green = said({'gone': self.s.judge_gone(3.8), 'at the bound': self.s.judge_gone(20), 'late': self.s.judge_gone(20.1),
                           'never': self.s.judge_gone(None)})
        self.assertEqual((['late', 'never'], ['at the bound', 'gone']), (sorted(red), green))


class Phone:
    """an app that quits, on a clock of its own: the channel's last change at CHANGE, a round of the calm QUIET s after it, a quit
    that hands out what waits. `slow`: the seconds a read of the place file takes; `quits`: whether the quit hands out"""
    CHANGE, QUIET = 1000.4, 5.0

    def __init__(self, slow=0.3, quits=True):
        self.now, self.slow, self.quits = 1000.0, slow, quits
        self.file, self.lines, self.taps, self.stopped_pids, self.evidence = (1, 'clean'), [], [], set(), '/nowhere'
        self.dev, self.stand = self, types.SimpleNamespace(b=self)
        self.alive = True

    # the clock
    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s
        if self.alive and self.now >= self.CHANGE + self.QUIET and self.file != (3, 'clean'):
            self.write(self.CHANGE + self.QUIET + 0.15)

    def say(self, at, text):
        t = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
        self.lines.append(f'{t} |     INFO | x | {text}')

    def write(self, at):
        self.file = (3, 'clean')
        self.say(at, 'channel backup: place f1 written and read back: number 3, 6 records')

    # the device
    def pid(self):
        return 4909 if self.alive else None

    def app_log_sizes(self):
        return {}

    def app_log_name(self, pid):
        return 'log'

    def app_log_since(self, sizes):
        return self.lines

    def runas(self, cmd):
        self.sleep(0.1)
        seen = [x for x in self.lines if 'revoke_and_ack' in x]
        return '\n'.join(seen[-1:] + [str(int(self.now * 1000))]).encode()

    def tap_item(self, it):
        self.taps.append(round(self.now - self.CHANGE, 2))
        self.sleep(0.1)
        begun, waited = self.now, self.file != (3, 'clean')
        if waited and self.quits:
            self.write(begun + 0.1)
            self.say(begun + 0.2, 'channel backup: the quit: 1 wallets had something to hand out, 0 not done, 0.2 s')
        self.say(begun + 0.21, 'stop() entered. initiating shutdown')
        self.alive = False

    # B, and the steps before the payment
    def ensure_home(self):
        pass

    def ln_gate(self):
        pass

    def settled(self):
        self.sleep(4.0)
        return {'remote_ctn': 3 if any('ctn=3' in x for x in self.lines) else 1}

    def lnpay(self, bolt11, timeout):
        self.now = self.CHANGE - 0.2
        self.say(self.CHANGE - 0.5, 'sending revoke_and_ack: chan.short_channel_id=<ShortID: 108x1x2>, ctn=2')
        self.file = (2, 'stale')
        self.say(self.CHANGE, 'sending revoke_and_ack: chan.short_channel_id=<ShortID: 108x1x2>, ctn=3')
        return {'success': True}

    def read(self, ctx, name):
        got = self.file
        self.sleep(self.slow)
        return got


class TestTheMomentOfTheQuit(unittest.TestCase):
    """the Yes of S36 comes while the calm record surely waits, or the run measures nothing"""

    def setUp(self):
        self.s = runner.load_scenario('S36')

    def one(self, phone, waits=True):
        with mock.patch.multiple(self.s, time=phone, record=phone.read, wait_clean=lambda *a: None,
                                 yes_of_the_question=lambda ctx: item('Yes')), \
                mock.patch.object(self.s.away, 'create_ln_request', lambda ctx, sat: 'lnbcrt'), \
                mock.patch.object(self.s.away, 'back_home', lambda ctx: None):
            return self.s.one(phone, 'f', 'a', waits)

    def test_the_yes_comes_between_the_debounce_and_the_quiet(self):
        good, dead = Phone(), Phone(quits=False)
        c0, c1, after, found, _gone, _note = self.one(good)
        self.assertEqual((1, 3, (3, 'clean'), 1), (c0, c1, after, len(found)))
        self.assertEqual((1, 3, (2, 'stale'), []), self.one(dead)[:4])
        for phone in (good, dead):
            self.assertEqual(1, len(phone.taps))
            self.assertTrue(2.3 < phone.taps[0] < 4.2, phone.taps)

    def test_a_late_yes_is_never_pressed(self):
        slow = Phone(slow=1.6)
        with self.assertRaisesRegex(HarnessError, "nothing surely waits any more .* the file holds \\(2, 'stale'\\)"):
            self.one(slow)
        self.assertEqual([], slow.taps)

    def test_the_second_pass_quits_when_nothing_waits(self):
        phone = Phone()
        self.assertEqual((1, 3, (3, 'clean'), []), self.one(phone, waits=False)[:4])
        self.assertTrue(phone.taps[0] > 5.2, phone.taps)

    def told(self, *events):
        """the story of a log: the last change at 0, then (seconds, text)"""
        phone = Phone()
        phone.say(1000, 'sending revoke_and_ack: chan.short_channel_id=<ShortID: 108x1x2>, ctn=3')
        for at, text in events:
            phone.say(1000 + at, text)
        return self.s.story(phone.lines)

    def test_the_log_says_whether_the_quit_found_it_waiting(self):
        wrote, held = 'channel backup: place f1 written and read back: number 3', 'channel backup: place f1 holds it already: number 3'
        quit_, stop = 'channel backup: the quit: 1 wallets had something to hand out, 0 not done, 0.2 s', 'stop() entered.'
        rows = {'one round': self.told((0.3, wrote), (3.2, wrote), (3.3, quit_), (3.31, stop)),
                'dead quit': self.told((0.3, wrote), (3.1, stop)),
                # the prove of 29.12.2026 on b74123058, its green baseline: the calm wrote, the quit found the record there
                'as it was': self.told((0.298, wrote), (5.285, wrote), (5.348, held), (5.373, quit_), (5.376, stop)),
                'too early': self.told((0.3, wrote), (1.9, quit_)), 'no quit': self.told((0.3, wrote)),
                'own round inside': self.told((3.0, wrote), (3.6, quit_)), 'found there': self.told((3.2, held), (3.3, quit_))}
        self.assertEqual({'ctn': 3, 'quit': 3.1, 'written': [0.3, 3.2], 'held': []}, rows['one round'])
        why = {k: self.s.not_waiting(v, 3) for k, v in rows.items()}
        self.assertEqual({
            'one round': None, 'dead quit': None,
            'as it was': 'the quit began 5.17 s after the channel\'s last change, expected 2.3 to 4.5',
            'too early': 'the quit began 1.7 s after the channel\'s last change, expected 2.3 to 4.5',
            'no quit': 'the quit began None s after the channel\'s last change, expected 2.3 to 4.5',
            'own round inside': 'the calm had its own round before the quit: written at [3.0], found there at []',
            'found there': 'the calm had its own round before the quit: written at [], found there at [3.2]'}, why)
        self.assertEqual('the last change in the app\'s log is ctn 3, B has 5', self.s.not_waiting(rows['one round'], 5))


class TestRequestCreatePaid(unittest.TestCase):

    def setUp(self):
        self.s = runner.load_scenario('S37')

    def test_the_page_of_the_payment(self):
        good = ['Lightning payment details', 'Paid', 'Amount received', '10 000', 'sat', 'Date']
        other = [t if t != '10 000' else '10 001' for t in good]
        j = self.s.judge_page
        self.assertEqual((
            {'the request still': 'no «Amount received» 30 s after B paid; the QR of the request is still there (the window: '
                                  '[\'Payment Request\'])',
             'another amount': f'under «Amount received» stands \'10 001\', expected «10 000» (the window: {other})',
             'both': f'the QR of the request is still there (the window: {good})'}, ['the payment']),
            said({'the payment': j(good, False), 'the request still': j(['Payment Request'], True),
                  'another amount': j(other, False), 'both': j(good, True)}))

    def test_home_and_b(self):
        red, green = said({'home': self.s.judge_home(100, 10_100), 'home less': self.s.judge_home(100, 10_099),
                           'home same': self.s.judge_home(100, 100), 'home none': self.s.judge_home(100, None),
                           'b': self.s.judge_b(True, 500_000, 490_000), 'b refused': self.s.judge_b(False, 500_000, 490_000),
                           'b twice': self.s.judge_b(True, 500_000, 480_000)})
        self.assertEqual((['b refused', 'b twice', 'home less', 'home none', 'home same'], ['b', 'home']), (sorted(red), green))


class TestPayNoAmountTyped(unittest.TestCase):

    def setUp(self):
        self.s = runner.load_scenario('S38')

    def test_pay_before_and_after_the_typing(self):
        self.assertEqual(({'on': '«Pay...» is on with no amount typed', 'asks': 'a finger on it opened the payment',
                           'still off': '«Pay...» off with \'30 000\' in the field, expected on'}, ['off', 'on then']),
                         said({'off': self.s.judge_off(False, False), 'on': self.s.judge_off(True, False),
                               'asks': self.s.judge_off(False, True), 'on then': self.s.judge_on(True, '30 000'),
                               'still off': self.s.judge_on(False, '30 000')}))

    def test_b_got_it_once(self):
        j = self.s.judge_paid
        red, green = said({'once': j(3, [30_000_000], 500_000, 530_000), 'one sat more': j(3, [30_001_000], 500_000, 530_001),
                           'a part of a sat more': j(3, [30_000_001], 500_000, 530_000),
                           'twice': j(3, [30_000_000, 30_000_000], 500_000, 560_000), 'unpaid': j(0, [], 500_000, 500_000),
                           'side alone': j(3, [30_000_000], 500_000, 500_000),
                           # B's history sums the parts under one hash: a double payment looks so
                           'twice in one': j(3, [60_000_000], 500_000, 560_000),
                           'two entries': j(3, [30_000_000, 30_000_000], 500_000, 530_000)})
        self.assertEqual((['a part of a sat more', 'one sat more', 'side alone', 'twice', 'twice in one', 'two entries', 'unpaid'],
                          ['once']),
                         (sorted(red), green))


class TestOpenWalletPassword(unittest.TestCase):
    DIALOG = item('', 'QQuickPopupItem', 1, name='OpenWalletDialog')
    HOME = item('', 'HomeBalancePart', 1, name='homePartOnchain')

    def setUp(self):
        self.s = runner.load_scenario('S39')

    def test_what_a_press_led_to(self):
        rows = {'refused': [self.DIALOG, item('Invalid Password')], 'silent': [self.DIALOG], 'closed': [],
                'opened': [self.HOME], 'over home': [self.HOME, self.DIALOG]}
        looks = {k: self.s.look(v) for k, v in rows.items()}
        refused = said({k: self.s.judge_refused(v) for k, v in looks.items()})
        opens = said({k: self.s.judge_opens(v, True) for k, v in looks.items()})
        self.assertEqual((['refused'], ['opened']), (refused[1], opens[1]))
        self.assertEqual((4, 4), (len(refused[0]), len(opens[0])))
        self.assertFalse(self.s.judge_opens(looks['opened'], False)[0])

    def test_the_wrong_password_is_as_long_as_the_right_one_and_another(self):
        """linter: reads emutest/stand.py as text"""
        with open(os.path.join(EMU, 'emutest', 'stand.py'), encoding='utf-8') as f:
            self.assertIn("self.password = '135791'", f.read())
        self.assertEqual((6, False), (len(self.s.WRONG), self.s.WRONG == '135791'))


class TestProcessDeathRestore(unittest.TestCase):
    BEFORE = {'onchain': 2_500_000, 'lightning': 1_500_000, 'channels': ['1x1x0 | Open', '2x1x0 | Open'],
              'b': ('OPEN', 500_000, 1_500_000)}

    def setUp(self):
        self.s = runner.load_scenario('S40')

    def test_everything_as_before(self):
        j = self.s.judge_as_before
        self.assertEqual(({
            'a channel less': 'channels: [\'1x1x0 | Open\', \'2x1x0 | Open\'] → [\'1x1x0 | Open\']',
            'less money': 'lightning: 1500000 → 1300000', 'coins gone': 'onchain: 2500000 → None',
            'b closed it': 'b: (\'OPEN\', 500000, 1500000) → (\'FORCE_CLOSING\', 500000, 1500000)'}, ['as before']),
            said({'as before': j(self.BEFORE, dict(self.BEFORE)),
                  'a channel less': j(self.BEFORE, {**self.BEFORE, 'channels': ['1x1x0 | Open']}),
                  'less money': j(self.BEFORE, {**self.BEFORE, 'lightning': 1_300_000}),
                  'coins gone': j(self.BEFORE, {k: v for k, v in self.BEFORE.items() if k != 'onchain'}),
                  'b closed it': j(self.BEFORE, {**self.BEFORE, 'b': ('FORCE_CLOSING', 500_000, 1_500_000)})}))

    def test_the_payment_after(self):
        red, green = said({'paid': self.s.judge_paid(True, 500_000, 499_300), 'refused': self.s.judge_paid(False, 500_000, 500_000),
                           'another amount': self.s.judge_paid(True, 500_000, 499_299)})
        self.assertEqual((['another amount', 'refused'], ['paid']), (sorted(red), green))

    def test_an_app_that_never_left_or_came_back_by_itself_is_no_proof(self):
        front = 'topResumedActivity=ActivityRecord{1 u0 app.platurum.test.electrum/org.kivy.android.PythonActivity t9}'
        dev = types.SimpleNamespace(shell=lambda cmd, check=True: front, keyevent=lambda code: None, pid=lambda: 4909)
        with self.assertRaisesRegex(HarnessError, 'back before its card was tapped'):
            self.s.through_recents(types.SimpleNamespace(dev=dev), 4909)

    def test_the_same_process_is_no_return_from_death(self):
        """the card tapped, the app in front again: under another pid it is back, under the old one it never died"""
        def come_back_as(pid):
            state = {'pid': None}
            front = 'topResumedActivity=ActivityRecord{1 u0 app.platurum.test.electrum/org.kivy.android.PythonActivity t9}'
            dev = types.SimpleNamespace(shell=lambda cmd, check=True: front if state['pid'] else '', keyevent=lambda code: None,
                                        pid=lambda: state['pid'], tap=lambda x, y: state.update(pid=pid))
            with mock.patch.object(self.s, 'time', Phone()):
                return self.s.through_recents(types.SimpleNamespace(dev=dev), 4909)
        self.assertEqual(5111, come_back_as(5111))
        with self.assertRaisesRegex(HarnessError, 'the process 4909 is the one of before'):
            come_back_as(4909)

    def test_the_death_waits_for_six_open_channels(self):
        rows = [f'node{n} | Open | {n}x1x1 | 300 000 | sat' for n in range(6)]
        away_ = rows[:5] + ['node5 | Offline | 5x1x1 | 300 000 | sat']
        self.assertEqual([True, False, False, False],
                         [self.s.all_open(r, 6) for r in (rows, rows[:5], away_, rows[:5] + ['Opening | 5x1x1'])])

        def waited(reads):
            left, ctx = list(reads), types.SimpleNamespace(stand=types.SimpleNamespace(f6=[0] * 5))
            with mock.patch.object(self.s, 'time', Phone()), \
                    mock.patch.object(self.s.daily, 'channel_rows', lambda ctx, count: left.pop(0) if len(left) > 1 else left[0]):
                self.s.wait_all_open(ctx)
            return len(left)
        self.assertEqual(1, waited([rows[:5], away_, rows]))
        with self.assertRaisesRegex(HarnessError, 'not all 6 channels are «Open» in 90 s'):
            waited([away_])


if __name__ == '__main__':
    unittest.main()
