"""Platurum (BR-871, track emu-swap): what S41, the swap window, judges by, on the desktop; no emulator here.

Each judge gets the good reads and every bad one it must tell; the expected values are literals. The window is the probe's items,
typed here after the trees a green run of S41 left (9bb2e80d0-20270101-020309-smoke: 02-s41-1-slider, 03-s41-2-success,
05-s41-3-refused). slide(), start(), step_refused and step_cancelled run on a stand-in phone too; the rest of the steps is measured on
the emulator alone (README, S41).
"""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from fractions import Fraction
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)

from emutest import runner  # noqa: E402
from emutest.device import HarnessError  # noqa: E402
from emutest.stand import RpcError  # noqa: E402

TERMS = {'percent': Fraction(1, 2), 'mining': 22_500, 'forward': 0, 'reverse': 0, 'min': 20_000}
NOTE = ('Performing swap...\n\nThe network has not accepted the transaction yet. The wallet keeps trying while this window is open. Do '
        'not keep the app closed for more than a day: if the swap goes through meanwhile, you could lose the swap amount.')
END = ('The network has not accepted the transaction. Most likely the swap did not take place, and your coins are still in the wallet. '
       'If the transaction does get through, the swap goes on as usual. Open the app again in a day or two and leave it open for a few '
       'minutes: until then your channel may receive less. Otherwise the server may close your channel, and you would lose the amount '
       'of a swap that did get through.')


def item(text='', cls='M3Text_QMLTYPE_17', depth=8, rect=(64, 96, 315, 24), **kw):
    return {'text': text, 'class': cls, 'depth': depth, 'rect': list(rect), 'enabled': True, 'opacity': 1.0, **kw}


def wnd(note, button='Ok', on=True, x=True, slides=True):
    """the window «Lightning Swap» over the Channels tab"""
    its = [item('', 'ApplicationWindow', 0, (0, 0, 411, 866)), item('Channels', depth=3),
           item('', 'QQuickPopupItem', 2, (0, 0, 411, 866), title='Lightning Swap'), item(note, 'M3InfoText_QMLTYPE_37', 8)]
    for label, figure in (('You send', '119 847'), ('You receive', '96\u202f862'), ('Server fee', '22\u00a0500'), ('Mining fee', '22 950')):
        its += [item(label, depth=12), item(figure, 'M3Text_QMLTYPE_17_QML_53', 15), item('sat', depth=15)]
        if label == 'Server fee':
            its.append(item('+ 0.50%', depth=13))
    its += [item('', 'SwapSlider', 8, (16, 456, 379, 25)),
            item('', 'Slider_QMLTYPE_47_QML_60', 9, (16, 456, 257, 25), enabled=slides),
            item('', 'SliderHandle_QMLTYPE_48', 10, (210.5, 462, 13, 13)),
            item(button, 'M3Button_QMLTYPE_3', 6, (16, 794, 379, 56), enabled=on), item(button, 'QQuickText', 8, enabled=on)]
    if x:
        its.append(item('', 'M3IconButton_QMLTYPE_29', 5, (4, 8, 48, 48)))
    return its + [item('Lightning Swap', depth=5)]


POPUP = [item('', 'QQuickPopupItem', 2, (24, 228, 363, 410), title='Success!'), item('Ok', 'M3Button_QMLTYPE_3', 5),
         item('Success!', depth=4)]


def seen(**kw):
    """a look at the refused window, as look() gives it"""
    return {'t': 0.0, 'open': True, 'said': ['Performing swap...'], 'refused': True, 'ended': False, 'success': False, 'popup': False,
            'quit': False, 'cancel': True, 'ok': [], 'x': False, 'slides': False, 'figures': {}, 'beyond': [], **kw}


def sent(raw='aa', refused=False, answer='T1'):
    return {'t': 0.0, 'raw': raw, 'refused': refused, 'answer': None if refused else answer}


class Case(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.s = runner.load_scenario('S41')

    def assertReds(self, want: dict, got: dict):
        """{name: how many things are wrong}, {name: what the judge said}"""
        self.assertEqual(want, {k: len(v) for k, v in got.items()}, got)


class TestTheWindow(Case):

    def look(self, its):
        got = self.s.look(types.SimpleNamespace(tree=lambda: its))
        return {k: got[k] for k in ('open', 'refused', 'ended', 'success', 'popup', 'cancel', 'ok', 'x', 'slides')}

    def test_what_a_look_sees(self):
        base = {'open': True, 'refused': False, 'ended': False, 'success': False, 'popup': False, 'cancel': False, 'ok': [True], 'x': True,
                'slides': True}
        self.assertEqual({
            'ready': base,
            'refused': {**base, 'refused': True, 'cancel': True, 'ok': [], 'x': False, 'slides': False},
            'ended': {**base, 'ended': True, 'ok': [False], 'slides': False},
            'success': {**base, 'success': True, 'popup': True, 'ok': [False], 'slides': False},
            'said in the window alone': {**base, 'success': True, 'ok': [False], 'slides': False},
            'gone': {k: [] if k == 'ok' else False for k in base}}, {
            'ready': self.look(wnd('Move the slider')),
            'refused': self.look(wnd(NOTE, 'Cancel', x=False, slides=False)),
            'ended': self.look(wnd(END, on=False, slides=False)),
            'success': self.look(wnd('Success!', on=False, slides=False) + POPUP),
            'said in the window alone': self.look(wnd('Success!', on=False, slides=False)),
            'gone': self.look(wnd('')[:2])})

    def test_a_note_in_other_words_is_no_note(self):
        self.assertFalse(self.look(wnd(NOTE.replace('more than a day', 'more than two days'), 'Cancel'))['refused'])
        self.assertFalse(self.look(wnd(END.replace('Most likely', 'Perhaps')))['ended'])

    def test_the_rows_and_the_handle(self):
        sub = self.s.window(wnd('Move the slider'))
        self.assertEqual({'You send': 119_847, 'You receive': 96_862, 'Server fee': 22_500, 'Mining fee': 22_950}, self.s.figures(sub))
        self.assertEqual(['22 500', 'sat', '+ 0.50%'], self.s.rows(sub)['Server fee'])
        self.assertEqual(([16, 456, 257, 25], [210.5, 462, 13, 13]), tuple(x['rect'] for x in self.s.slider(sub)))

    def test_a_text_past_the_edge(self):
        its = wnd('Move the slider')
        self.assertEqual([], self.s.beyond(its, self.s.window(its)))
        its[3]['rect'] = [16, 80, 396, 20]
        self.assertEqual(["'Move the slider' [16, 80, 396, 20]"], self.s.beyond(its, self.s.window(its)))

    def test_the_rows_by_the_terms(self):
        # 119847 - 22500 = 97347; of it 0.5/100.5 is 484.3, rounded up 485; 97347 - 485 = 96862
        self.assertEqual(96_862, self.s.expected_receive(119_847, TERMS))
        # 100500 arrive: the percentage is 500 to the sat, nothing to round
        self.assertEqual(100_000, self.s.expected_receive(123_000, TERMS))
        good = {'You send': 119_847, 'You receive': 96_862, 'Server fee': 22_500, 'Mining fee': 22_950}
        self.assertReds({'good': 0, 'a sat more': 1, 'the fee forgotten': 1, 'another fee': 1, 'no mining fee': 1, 'empty': 3},
                        {k: self.s.judge_rows({**good, **v}, TERMS) for k, v in {
                            'good': {}, 'a sat more': {'You receive': 96_863}, 'the fee forgotten': {'You receive': 119_362},
                            'another fee': {'Server fee': 22_501}, 'no mining fee': {'Mining fee': None},
                            'empty': {'You send': None, 'Server fee': None}}.items()})


class TestTheMoney(Case):
    BEFORE, HOME = {'b': 500_000, 'w1': 1_000_000}, {'ln': 2_600_000, 'chain': 1_000_000}

    def test_what_came_is_what_the_rows_said(self):
        def j(b=403_138, w1=857_203, ln=2_696_862, chain=857_203, receive=96_862):
            return self.s.judge_arrived(self.BEFORE, {'b': b, 'w1': w1}, self.HOME, {'ln': ln, 'chain': chain}, 119_847, receive, 22_950)
        got = {'good': j(), 'b paid a sat less': j(b=403_139), 'a sat of coins more': j(w1=857_202), 'home behind': j(ln=2_600_000),
               'home has no figure': j(chain=None), 'the row said more': j(receive=119_362)}
        self.assertReds({'good': 0, 'b paid a sat less': 1, 'a sat of coins more': 1, 'home behind': 1, 'home has no figure': 1,
                         'the row said more': 2}, got)
        self.assertEqual('B\'s side of the channel 500000 → 403138: 96862 came, «You receive» said 119362', got['the row said more'][0])

    def test_the_reverse_swap(self):
        # 352872 promised with a claim of 22500; the claim took 20400, so 354972 came
        f = {'You send': 399_872, 'You receive': 352_872, 'Server fee': 22_500, 'Mining fee': 22_500}

        def j(got=354_972, b=899_872, paid=20_400, ln=2_200_128, chain=None, **rows):
            return self.s.judge_reverse(self.BEFORE, {'b': b, 'w1': 1_000_000 + got}, {**f, **rows}, paid, self.HOME,
                                        {'ln': ln, 'chain': 1_000_000 + got if chain is None else chain})
        got = {'good': j(), 'the claim took all of it': j(got=352_872, paid=22_500), 'nothing came': j(got=0, paid=None),
               'a sat lost': j(got=354_971), 'b got less': j(b=899_871), 'home behind': j(chain=1_000_000),
               'ln at home behind': j(ln=2_600_000),
               # the estimate a quarter of the claim: the sums agree, and the person has less than the row said
               'less than promised': j(**{'You receive': 369_747, 'Mining fee': 5_625})}
        self.assertReds({'good': 0, 'the claim took all of it': 0, 'nothing came': 1, 'a sat lost': 1, 'b got less': 1, 'home behind': 1,
                         'ln at home behind': 1, 'less than promised': 1}, got)
        self.assertEqual(['W1\'s coins grew by 354972, «You receive» was 369747, the claim paid 20400 of the 5625'],
                         got['less than promised'])


class TestTheTransaction(Case):

    def test_taken(self):
        tx = {'txid': 'T1', 'pays': [5, 119_847]}

        def j(shown=True, new=None, pool=('T1',), tx=tx, first=None):
            return self.s.judge_taken(shown, [sent()] if new is None else new, list(pool), tx, 119_847, first)
        self.assertReds({
            'good': 0, 'the refused one again': 0, 'not said': 1, 'sent twice': 1, 'not in the mempool': 1, 'another beside it': 1,
            'electrumx refused': 1, 'another amount': 1, 'the amount twice': 1, 'another than refused': 1, 'refused': 2, 'nothing sent': 2}, {
            'good': j(), 'the refused one again': j(first='aa'), 'not said': j(shown=False), 'sent twice': j(new=[sent(), sent()]),
            'not in the mempool': j(pool=()), 'another beside it': j(pool=('T0', 'T1')), 'electrumx refused': j(new=[sent(answer={'code': 1})]),
            'another amount': j(tx={**tx, 'pays': [119_846]}), 'the amount twice': j(tx={**tx, 'pays': [119_847] * 2}),
            'another than refused': j(first='bb'), 'refused': j(new=[sent(refused=True)], pool=()),
            'nothing sent': j(shown=False, new=[], pool=(), tx=None)})

    def test_refused(self):
        def j(last=None, before=(), new=None, pool=()):
            return self.s.judge_refused(last or seen(), list(before), [sent(refused=True)] if new is None else new, list(pool))
        got = {'good': j(), 'success': j(seen(refused=False, success=True, cancel=False, ok=[False], x=True)),
               'success for a moment': j(before=[seen(success=True)]), 'no note': j(seen(refused=False)), 'an X': j(seen(x=True)),
               'no Cancel': j(seen(cancel=False)), 'an Ok beside it': j(seen(ok=[True])), 'cut': j(seen(beyond=['x'])),
               'not sent': j(new=[]), 'one got through': j(new=[sent(refused=True), sent()]), 'in the mempool': j(pool=['T1'])}
        self.assertReds({'good': 0, 'success': 3, 'success for a moment': 1, 'no note': 1, 'an X': 1, 'no Cancel': 1, 'an Ok beside it': 1,
                         'cut': 1, 'not sent': 1, 'one got through': 1, 'in the mempool': 1}, got)
        self.assertIn('«Success!» on the screen while the network has nothing', got['success'])

    def test_back_changes_nothing(self):
        gone = {k: [] if k == 'ok' else False for k in seen()}
        j = self.s.judge_held
        self.assertReds({'good': 0, 'gone at the gesture': 1, 'an X came': 1, 'the note went': 1, 'the quit question': 1, 'Cancel went': 1,
                         'never pressed': 1}, {
            'good': j([('key', seen()), ('gesture', seen()), ('key', seen())]), 'gone at the gesture': j([('key', seen()), ('gesture', gone)]),
            'an X came': j([('key', seen(x=True))]), 'the note went': j([('key', seen(refused=False))]),
            'the quit question': j([('key', seen(quit=True))]), 'Cancel went': j([('key', seen(cancel=False))]), 'never pressed': j([])})
        self.assertIn('after Back (gesture) the window is gone', j([('gesture', gone)])[0])

    def test_a_block_under_the_refusal(self):
        def j(again=None, looks=None, there=False):
            return self.s.judge_block_refused([sent(refused=True)] if again is None else again, 'aa', looks or [seen()], there)
        self.assertReds({'good': 0, 'never again': 1, 'twice': 1, 'other bytes': 1, 'let through': 1, 'success for a moment': 1, 'the note went': 1,
                         'bitcoind has it': 1}, {
            'good': j(), 'never again': j([]), 'twice': j([sent(refused=True)] * 2), 'other bytes': j([sent('bb', True)]),
            'let through': j([sent()]), 'success for a moment': j(looks=[seen(success=True), seen()]),
            'the note went': j(looks=[seen(), seen(refused=False)]), 'bitcoind has it': j(there=True)})

    def test_cancelled(self):
        over = {'refused': False, 'ended': True, 'cancel': False, 'ok': [False], 'x': True}

        def j(before=(), pool=(), **kw):
            return self.s.judge_cancelled(seen(**{**over, **kw}), list(before), list(pool))
        self.assertReds({'good': 0, 'does not say': 1, 'success': 1, 'success before': 1, 'no X': 1, 'Ok on': 1, 'Cancel still': 1, 'both notes': 1,
                         'cut': 1, 'in the mempool': 1}, {
            'good': j(), 'does not say': j(ended=False), 'success': j(success=True), 'success before': j([seen(success=True)]), 'no X': j(x=False),
            'Ok on': j(ok=[True]), 'Cancel still': j(cancel=True), 'both notes': j(refused=True), 'cut': j(beyond=['x']),
            'in the mempool': j(pool=['T1'])})

    def test_silent_after_cancel(self):
        home = {'ln': 5, 'chain': 7}

        def j(sent=0, there=False, closed=True, now=home, w1=(7, 7), pids=(41, 41)):
            return self.s.judge_silent(sent, there, closed, home, now, w1, pids)
        got = {'good': j(), 'sent': j(sent=1), 'bitcoind has it': j(there=True), 'stays open': j(closed=False),
               'home moved': j(now={'ln': 5, 'chain': 6}), 'coins moved': j(w1=(7, 6)), 'another process': j(pids=(41, 42))}
        self.assertReds({k: int(k != 'good') for k in got}, got)
        self.assertEqual(['1 broadcasts after Cancel'], got['sent'])

    def test_the_payment_goes_back_at_the_locktime(self):
        home, c = {'ln': 5, 'chain': 7}, {'state': 'OPEN', 'local_balance': 500_000, 'local_unsettled_sent': 0}

        def j(held=97_088, sent=0, there=False, now=home, **kw):
            return self.s.judge_returned(held, {**c, **kw}, 500_000, sent, there, home, now)
        got = {'good': j(), 'not held': j(held=0), 'held still': j(local_unsettled_sent=97_088), 'closed': j(state='FORCE_CLOSING'),
               'b lost it': j(local_balance=402_912), 'sent': j(sent=1), 'bitcoind has it': j(there=True), 'home moved': j(now={'ln': 6, 'chain': 7})}
        self.assertReds({k: int(k != 'good') for k in got}, got)


class TestTheLog(Case):

    def judge(self, refusals, lines, strange=()):
        r = self.s.Run(types.SimpleNamespace(write_text=lambda *a: None), types.SimpleNamespace(
            sent=[sent(refused=True)] * refusals + [sent()], strange=list(strange)))
        self.s.judge_log(r, lines)
        return {c.id: c.ok for c in r.checks}

    def test_one_line_for_each_refusal_and_no_qml(self):
        line = '20270101T002000.1Z |    ERROR | submarine_swaps.SwapManager.[x] | failed to broadcast swap funding transaction: ' \
               'TxBroadcastServerReturnedError(\'x\')'
        tab = '20270101T002000.1Z |  WARNING | gui.qml | file:///a/components_m3/ChannelsTab.qml:319:21: Binding loop detected'
        own = tab.replace('ChannelsTab', 'SwapDialog')
        good = {'s41.log': True, 's41.qml': True, 's41.qml_tab': True}
        self.assertEqual({
            'good': good, 'a line less': {**good, 's41.log': False}, 'a line more': {**good, 's41.log': False},
            'a batch': {**good, 's41.log': False}, 'the tab': {**good, 's41.qml_tab': False}, 'the window': {**good, 's41.qml': False}}, {
            'good': self.judge(2, [line, line]), 'a line less': self.judge(2, [line]), 'a line more': self.judge(1, [line, line]),
            'a batch': self.judge(0, [], ['[{"method"']), 'the tab': self.judge(0, [tab]), 'the window': self.judge(0, [own])})


class TestTheRelay(Case):
    """the door in front of electrumx, over real sockets; electrumx is a stand-in that answers every line and keeps it"""

    def setUp(self):
        super().setUp()
        self.got = []
        self.door = socket.create_server(('127.0.0.1', 0))
        threading.Thread(target=self.electrumx, daemon=True).start()
        self.relay = self.s.Relay(self.door.getsockname()[1], 0)
        self.app = socket.create_connection(('127.0.0.1', self.relay.port), timeout=20)
        self.lines = self.app.makefile('rb')
        for x in (self.relay.sock, self.door, self.app, self.lines):
            self.addCleanup(x.close)

    def electrumx(self):
        conn, _ = self.door.accept()
        with conn, conn.makefile('rb') as f:
            for line in f:
                msg = json.loads(line)
                self.got.append(msg)
                conn.sendall(json.dumps({'id': msg['id'] if isinstance(msg, dict) else 0, 'result': f'did {len(self.got)}'}).encode() + b'\n')

    def ask(self, msg):
        self.app.sendall(json.dumps(msg).encode() + b'\n')
        return json.loads(self.lines.readline())

    def test_a_refusal_goes_no_further_and_everything_else_does(self):
        cast = {'method': 'blockchain.transaction.broadcast', 'params': ['aa']}
        self.assertEqual({'id': 1, 'result': 'did 1'}, self.ask({'id': 1, 'method': 'server.ping', 'params': []}))
        self.assertEqual({'id': 2, 'result': 'did 2'}, self.ask({'id': 2, **cast}))
        self.relay.refusing = True
        no = self.ask({'id': 3, **cast})
        self.assertEqual((3, 1, None), (no['id'], no['error']['code'], no.get('result')))
        self.assertIn('the transaction was rejected by network rules.', no['error']['message'])
        self.assertEqual({'id': 4, 'result': 'did 3'}, self.ask({'id': 4, 'method': 'server.ping', 'params': []}))
        self.relay.refusing = False
        self.assertEqual({'id': 5, 'result': 'did 4'}, self.ask({'id': 5, **cast}))
        self.assertEqual([1, 2, 4, 5], [m['id'] for m in self.got])
        self.assertEqual([(False, 'did 2'), (True, no['error']), (False, 'did 4')], [(e['refused'], e['answer']) for e in self.relay.sent])
        self.assertEqual([], self.relay.strange)

    def test_a_batch_is_told(self):
        self.ask([{'id': 1, 'method': 'blockchain.transaction.broadcast', 'params': ['aa']}])
        self.assertEqual((1, []), (len(self.relay.strange), self.relay.sent))


class Clock:
    """a clock of its own, and a chain: blocks mined through it"""

    def __init__(self, held=0, locktime=70, claimed=False):
        self.now, self.blocks, self.held, self.locktime, self.claimed, self.quiet = 0.0, 0, held, locktime, claimed, 0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s

    def mine(self, n):
        self.blocks += n

    def channel(self):
        gone = self.blocks >= self.locktime or self.claimed and self.blocks >= 1
        return {'state': 'OPEN', 'local_balance': 500_000, 'local_unsettled_sent': 0 if gone else self.held}

    def settled(self):
        if self.channel()['local_unsettled_sent']:
            raise HarnessError('B did not settle')
        return self.channel()

    def quiet_mempool(self):
        self.quiet += 1


class Screen(Clock):
    """the ready window under a finger. `fee(n)`: «Mining fee» at the n-th look after the last drag, None while a
    fee event has it hidden and Ok off; a tap on an Ok that is on brings the question, its «Yes» begins the swap. `lost`: the presses of
    Ok that fall on the event; `late`: the question is there at that look after the press; `gone`: a press leaves another window with an Ok"""
    wait_for = runner.Ctx.wait_for

    def __init__(self, fee, lost=(), late=0, gone=False):
        super().__init__()
        self.fee, self.n, self.looks, self.x, self.begun, self.lost, self.late, self.gone = fee, 0, 0, 202.0, False, lost, late, gone
        self.presses, self.question, self.measure, self.story = [], None, {}, ''
        self.mapper = types.SimpleNamespace(physical=lambda x, y: (x, y))
        self.dev = types.SimpleNamespace(shell=self.swipe)

    @property
    def asked(self):
        return self.question is not None and self.looks > self.question

    def swipe(self, command):
        self.x, self.n = float(command.split()[4]), 0

    def write_text(self, name, body):
        self.story = body

    def tree(self):
        fee, self.n, self.looks, self.now = self.fee(self.n), self.n + 1, self.looks + 1, self.now + 0.1
        if self.looks > 300:
            raise AssertionError('looks without an end')
        if self.gone and self.presses:
            return [*wnd('')[:2], item('', 'QQuickPopupItem', 2, title='Error'), item('Ok', 'M3Button_QMLTYPE_3'), item('Error')]
        its = wnd('Move the slider', on=fee is not None)
        next(x for x in its if 'SliderHandle' in x['class'])['rect'][0] = self.x - 6.5
        at = next(i for i, x in enumerate(its) if x['text'] == 'Mining fee')
        its[at + 1:at + 3] = [] if fee is None else [item(str(fee)), item('sat')]
        return its + [item('Yes', 'M3Button_QMLTYPE_3'), item('Confirm Lightning swap?')] * self.asked

    def tap_item(self, it):
        if it['text'] == 'Yes':
            self.begun = True
            return
        self.presses.append('under the question' if self.asked else 'on' if it['enabled'] else 'off')
        if self.question is None and it['enabled'] and len(self.presses) not in self.lost:
            self.question = self.looks + self.late


class TestTheFeeEvent(Case):
    """slide() and start() themselves, while the app computes the rows anew (an event of the network's fees, about one a minute)"""

    def begin(self, fee, **event):
        """«Mining fee» as slide() gives it and whether the swap began, or the harness error"""
        self.screen = screen = Screen(fee, **event)
        with mock.patch.object(self.s, 'time', screen), mock.patch.object(self.s.daily, 'time', screen), \
                mock.patch.object(runner, 'time', screen), mock.patch.object(self.s.Run, 'shot', lambda r, name: None):
            r = self.s.Run(screen, None)
            try:
                got = r.slide(120_000)['figures']['Mining fee']
                r.start()
            except HarnessError as e:
                return str(e).removeprefix('S41: ').split(':')[0]
        return got, screen.begun

    def test_at_whichever_look_it_falls_the_swap_begins_with_its_rows(self):
        # without an event: slide() looks twice and once at the handle, start() twice at Ok, then the question, twice «Yes»
        self.assertEqual({n: (22_950, True) for n in range(8)},
                         {n: self.begin(lambda k, n=n: None if k == n else 22_950) for n in range(8)})

    def test_rows_that_change_still_are_not_the_rows(self):
        self.assertEqual((22_970, True), self.begin(lambda k: 22_950 + 10 * min(k, 2)))

    def test_rows_or_an_ok_that_never_come_back_are_a_harness_error(self):
        no_rows = 'after the slider moved no rows stood for a second with Ok on'
        self.assertEqual({'hidden for good': no_rows, 'at every second look': no_rows, 'Ok off once the rows were read': 'Ok is off for 20 s'}, {
            'hidden for good': self.begin(lambda k: None), 'at every second look': self.begin(lambda k: None if k % 2 else 22_950),
            'Ok off once the rows were read': self.begin(lambda k: 22_950 if k < 2 else None)})

    def press(self, fee=lambda k: 22_950, **event):
        """how it ended, the presses of Ok, the verdict's count, whether the story tells of a second press"""
        end = self.begin(fee, **event)
        return end, self.screen.presses, self.screen.measure, 'the first press of Ok brought no question; pressed again' in self.screen.story

    def test_the_event_on_the_press_itself(self):
        once, twice = {'s41_ok_pressed_again': 0}, {'s41_ok_pressed_again': 1}
        begun, no_question = (22_950, True), 'no «Confirm Lightning swap?» after Ok'
        self.assertEqual({
            'no event': (begun, ['on'], once, False), 'on the press': (begun, ['on', 'on'], twice, True),
            'on the press, Ok long off after it': (begun, ['on', 'on'], twice, True), 'on both presses': (no_question, ['on', 'on'], twice, True),
            'Ok off for good after it': (no_question, ['on'], once, False), 'another window in its place': (no_question, ['on'], once, False)}, {
            'no event': self.press(), 'on the press': self.press(lost=(1,)),
            'on the press, Ok long off after it': self.press(lambda k: None if 5 <= k < 60 else 22_950, lost=(1,)),
            'on both presses': self.press(lost=(1, 2)), 'Ok off for good after it': self.press(lambda k: None if k >= 5 else 22_950, lost=(1,)),
            'another window in its place': self.press(gone=True)})

    def test_a_question_that_comes_late_is_not_pressed_under(self):
        # the question at the n-th look after the press: all of the first wait, the look that decides, and beyond
        late = {n: self.press(late=n) for n in range(60)}
        self.assertEqual(((22_950, True), ['on'], {'s41_ok_pressed_again': 0}, False), late[30])
        self.assertEqual({}, {n: x for n, x in late.items() if x[0] != (22_950, True) or 'under the question' in x[1]})


class Phone(Clock):
    """the app and the chain behind S41's hands, for the steps with a refusal: it does what a healthy app does. `again` False: under the
    refusal it lets a block pass; `late`: it sends once more after Cancel, and the node does not take that"""
    SAYS = {'refused': {}, 'taken': {'refused': False, 'success': True, 'popup': True, 'cancel': False, 'ok': [False], 'x': True},
            'ended': {'refused': False, 'ended': True, 'cancel': False, 'ok': [False], 'x': True}}

    def __init__(self, again=True, late=False):
        super().__init__(held=97_088)
        self.again, self.late, self.state, self.pool, self.chain, self.presses = again, late, None, [], [], []
        self.relay = types.SimpleNamespace(refusing=False, sent=[])

    def send(self):
        refused = self.relay.refusing
        self.relay.sent.append(sent(refused=refused))
        self.state, self.pool = ('refused', []) if refused else ('taken', ['T1'])

    def mine(self, n):
        super().mine(n)
        self.chain, self.pool = self.chain + self.pool, []
        if self.state == 'refused' and (self.again or not self.relay.refusing):
            self.send()
        elif self.state == 'ended' and self.late:
            self.relay.sent.append(sent(answer={'code': 1}))

    def rpc(self, method):
        return {'getrawmempool': list(self.pool), 'getblockcount': self.blocks}[method]

    def look(self, why=''):
        self.now += 1
        return seen(**self.SAYS[self.state])

    def cancel(self, button):
        self.state = 'ended'

    def close(self, how):
        self.state = None
        return True


class TestTheStepsWithARefusal(Case):

    def step(self, name, **app):
        """the step itself on such a phone: {its check: what was wrong, '' for nothing}, how Back was pressed"""
        def nothing(*a):
            return None
        s, phone = self.s, Phone(**app)
        with mock.patch.multiple(s, time=phone, rpc=phone.rpc, txid=lambda raw: 'T1', pays=lambda raw: [119_847], coins=lambda: 7,
                                 known=lambda tx: tx in phone.pool + phone.chain, away_and_back=nothing), \
                mock.patch.object(s.daily, 'still_button', lambda ctx, label: (label, True)), \
                mock.patch.multiple(s.safety, mine=phone.mine, quiet_mempool=nothing):
            r = s.Run(types.SimpleNamespace(write_text=nothing, stand=types.SimpleNamespace(b=phone), tap_item=phone.cancel,
                                            dev=types.SimpleNamespace(pid=lambda: 41)), phone.relay)
            # the hands and eyes that have cells of their own, or only the emulator
            vars(r).update(look=phone.look, back=phone.presses.append, close_with=phone.close, start=phone.send, open=nothing, shot=nothing,
                           arrived=nothing, leave_success=lambda: True, home=lambda: {'ln': 5, 'chain': 7}, money=lambda: {'b': 500_000, 'w1': 7},
                           slide=lambda want: {'figures': {'You send': 119_847, 'You receive': 96_862, 'Mining fee': 22_950}})
            getattr(s, name)(r)
        return {c.id: '' if c.ok else c.message for c in r.checks}, phone.presses

    def test_refused_then_taken(self):
        good = {'s41.refused': '', 's41.held_open': '', 's41.again': ''}
        presses = ['key', 'gesture', 'key']
        self.assertEqual((good, presses), self.step('step_refused'))
        # it waits for a network that takes it, and only then sends again: what was seen under the refusal is not forgotten
        late = 'after a block under the refusal: [], expected the same transaction once, refused'
        self.assertEqual(({**good, 's41.again': late}, presses), self.step('step_refused', again=False))

    def test_refused_then_cancelled(self):
        good = {'s41.refused2': '', 's41.cancelled': '', 's41.silent': '', 's41.returned': ''}
        self.assertEqual((good, []), self.step('step_cancelled'))
        # bitcoind has nothing of what was sent after Cancel: the relay alone knows
        self.assertEqual(({**good, 's41.silent': '1 broadcasts after Cancel',
                           's41.returned': '1 broadcasts after Cancel, the transaction known to bitcoind: False'}, []),
                         self.step('step_cancelled', late=True))


class TestTheRun(Case):
    """a run of S41 inside a session: several in one (`prove`), each through the same relay; under a fault up to its red"""

    def use(self, patch):
        patch.start()
        self.addCleanup(patch.stop)

    def session(self, steps):
        """S41's run() with these steps in the place of its own: [a run's checks], what was done"""
        done = []
        ctx = types.SimpleNamespace(
            unlocked=False, options={}, faults={'s41-never-again': {'layer': 'py', 'target': 'electrum/submarine_swaps.py'}},
            write_text=lambda name, body: done.append(name) if name.endswith('.log') else None,
            stand=None, ln_gate=lambda: None, boot=lambda py_targets: done.append(('boot', py_targets)),
            dev=types.SimpleNamespace(shell=lambda *a, **k: '2', app_log_sizes=lambda: {}, app_log_since=lambda sizes: []))
        made = []

        def relay(*ports):
            made.append(ports)
            return types.SimpleNamespace(refusing=True, sent=[1], strange=[1], runs=0)

        def nothing(*a, **k):
            return None
        names = ('step_window', 'step_taken', 'step_refused', 'step_cancelled', 'step_reverse')
        patches = {n: nothing for n in names} | steps
        for n, f in patches.items():
            f.__name__ = n
        self.use(mock.patch.multiple(
            self.s, Relay=relay, own_config=lambda ctx: done.append('config'), provider=lambda: TERMS,
            clear_away=lambda r: done.append('cleared'), judge_log=lambda r, lines: done.append('log'), **patches))
        self.use(mock.patch.object(self.s.safety, 'fund_b', nothing))
        self.use(mock.patch.object(self.s.away, 'back_home', nothing))
        return ctx, done, made

    def test_a_fault_s_run_ends_at_the_red_of_its_check_alone(self):
        def red(r):
            r.check('s41.window', ['wrong'])
            r.check('s41.again', [] if not r.ctx.options.get('overlaid') else ['never sent'])

        def after(r):
            r.check('s41.silent', [])
        ctx, done, made = self.session({'step_refused': red, 'step_cancelled': after})

        def ids(checks):
            return [(c.id, c.ok) for c in checks]
        whole = [('s41.window', False), ('s41.again', True), ('s41.silent', True)]
        self.assertEqual(whole, ids(self.s.run(ctx)))
        ctx.unlocked, ctx.options = True, {'overlaid': ['s41-never-again']}
        self.assertEqual([('s41.window', False), ('s41.again', False)], ids(self.s.run(ctx)))
        ctx.options = {}
        self.assertEqual(whole, ids(self.s.run(ctx)))
        self.assertEqual(['config', ('boot', []), 'log', 's41-app.log', ('boot', ['electrum/submarine_swaps.py']), 'cleared',
                          's41-run2-app.log', ('boot', []), 'log', 's41-run3-app.log'], done)
        self.assertEqual([(51001, 51011)], made)
        self.assertEqual((False, [], [], 3), tuple(getattr(self.s.RELAYS[0], k) for k in ('refusing', 'sent', 'strange', 'runs')))

    def test_an_error_keeps_what_was_judged_before_it(self):
        pictures = []

        def no_answer():
            pictures.append('asked')
            raise HarnessError('the probe does not answer')

        def told(err):
            def step(r):
                r.check('s41.window', ['wrong'])
                raise err
            ctx, _, _ = self.session({'step_window': step})
            ctx.probe = types.SimpleNamespace(tree=no_answer)
            with self.assertRaises(Exception) as cm:
                self.s.run(ctx)
            return cm.exception is err, [(c.id, c.ok) for c in getattr(cm.exception, 'checks', [])]
        errors = {'bitcoind': RpcError('getrawtransaction', {'code': -5}), 'a row with no figure': TypeError('int and None'),
                  'the app is gone': HarnessError('the app is gone')}
        self.assertEqual({k: (True, [('s41.window', False)]) for k in errors}, {k: told(e) for k, e in errors.items()})
        self.assertEqual(['asked'] * 3, pictures)

    def test_an_app_that_runs_already_is_refused(self):
        ctx, done, made = self.session({})
        ctx.unlocked = True
        with self.assertRaisesRegex(HarnessError, 'S41 stands alone in its session'):
            self.s.run(ctx)
        self.assertEqual(([], []), (done, made))

    def test_what_hangs_after_a_fault_is_brought_to_an_end(self):
        def cleared(chain):
            r = types.SimpleNamespace(ctx=types.SimpleNamespace(stand=types.SimpleNamespace(b=chain)), tell=lambda text: None,
                                      relay=types.SimpleNamespace(refusing=True))
            with mock.patch.object(self.s, 'time', chain), mock.patch.multiple(self.s.safety, mine=chain.mine,
                                                                               quiet_mempool=chain.quiet_mempool):
                self.s.clear_away(r)
            return chain.blocks, chain.quiet, r.relay.refusing
        self.assertEqual((2, 1, False), cleared(Clock()))
        self.assertEqual((2, 1, False), cleared(Clock(held=97_088, claimed=True)))
        self.assertEqual((74, 1, False), cleared(Clock(held=97_088)))
        with self.assertRaisesRegex(HarnessError, 'B did not settle'):
            cleared(Clock(held=97_088, locktime=1000))

    def test_every_fault_names_a_check_of_the_scenario(self):
        """linter: reads scenarios/s41.py as text for the checks it makes; the faults by their files"""
        with open(self.s.__file__, encoding='utf-8') as f:
            made = set(re.findall(r"'(s41\.[a-z_0-9]+)'", f.read().split('def step_window', 1)[1]))
        files = {}
        for n in os.listdir(os.path.join(EMU, 'faults')):
            if n.startswith('s41-'):
                with open(os.path.join(EMU, 'faults', n), encoding='utf-8') as f:
                    d = json.load(f)
                files[d['id']] = d['check']
        self.assertEqual({
            's41-success-though-refused': 's41.refused', 's41-back-closes': 's41.held_open', 's41-never-again': 's41.again',
            's41-sent-after-cancel': 's41.silent', 's41-receive-without-server-fee': 's41.arrived',
            's41-claim-fee-too-low': 's41.reverse'}, files)
        self.assertEqual(files, self.s.FAULTS)
        self.assertEqual(set(), set(files.values()) - made)
        self.assertEqual(made - {'s41.away', 's41.qml_tab'}, set(self.s.NO_RETRY))      # money: every check but the diagnostics


class TestTheStandServesSwaps(unittest.TestCase):

    def test_only_in_a_session_with_s41(self):
        """linter for the place (the block is cut from stand.sh's TEXT), behaviour for what it does: bash runs it"""
        with open(os.path.join(EMU, 'stand.sh'), encoding='utf-8') as f:
            block = re.search(r'^if python3 [^\n]*"S41" in .*?^fi$', f.read(), re.S | re.M).group(0)
        got = {}
        for name, scenarios in (('S41', ['S41']), ('others', ['S1', 'S4'])):
            with tempfile.TemporaryDirectory() as tmp:
                os.makedirs(os.path.join(tmp, 'b', 'regtest'))
                with open(os.path.join(tmp, 'run.json'), 'w') as f:
                    json.dump({'scenarios': scenarios}, f)
                with open(os.path.join(tmp, 'b', 'regtest', 'config'), 'w') as f:
                    json.dump({'rpcport': 1, 'log_to_file': False}, f)
                subprocess.run(['bash', '-euc', f'say() {{ :; }}\nW={tmp}\nS={tmp}\n{block}'], check=True, timeout=60)
                with open(os.path.join(tmp, 'b', 'regtest', 'config')) as f:
                    got[name] = json.load(f)
        self.assertEqual({'S41': {'rpcport': 1, 'log_to_file': True, 'nostr_relays': '', 'plugins': {'swapserver': {'enabled': True, 'port': 5455}}},
                          'others': {'rpcport': 1, 'log_to_file': False}}, got)


if __name__ == '__main__':
    unittest.main()
