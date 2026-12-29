"""Platurum (BR-819, BR-820, track emu-daily): what S36–S40 judge by, on the desktop; no emulator here.

Each judge gets the good reads and every bad one it must tell; the expected values are literals. The reads of the app's window
are the probe's items, typed here. The scenarios' steps are measured on the emulator alone (README, S36–S40).
"""
import os
import sys
import types
import unittest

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
                           'two entries': j(3, [30_000_000, 30_000_000], 500_000, 530_000)})
        self.assertEqual((['a part of a sat more', 'one sat more', 'side alone', 'twice', 'two entries', 'unpaid'], ['once']),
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


if __name__ == '__main__':
    unittest.main()
