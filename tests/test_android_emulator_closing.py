"""Platurum (BR-732, track emu-close): the desktop cells of what S30–S33 share (contrib/platurum/emulator/emutest/closing.py)
and of the scenarios' own turns — no emulator, no Docker. Expected values are typed here by hand; the transactions, the rows
of the close window and the lines of the app's log are the ones recorded on the emulator in the track's measurement
(580ba7760-20261225-022618-smoke, part-1) and in the first run of the scenarios (the close named at COOP).

Behaviour (the harness's modules run):
- TestJudges: every judge of a named check, green on the recorded closing and red on each thing it says.
- TestReads: the close window's rows, the wallet's own output of a commitment, who sent channel_reestablish first.
- TestSilence: a peer is silent only when its port refuses and its daemon lives; it is back only with its port.
- TestLeftOpen: a channel S31's tail left open is closed by its node; one closed already is left alone.
- TestSheets: S33's windows, each told by its node whatever its title says and however many taps it took, a second one of the same
  node too, none when nobody was asked.
- TestClosesAlone: the node that closes by itself: never while the app runs, and silent again after it.
- TestSaveWindow: the QR code of the share window waited for, however late it is drawn; a window Back does not close.
- TestS31Order: a loss bitcoind already shows is the outcome of the run whatever fails after it, and is not tried again; the words
  of s31.returned.
- TestS32NobodyAsked: a question that never comes is the red of s32.saved_first.
- TestOneCiARun: the run's channel: the first unspent and alive one, its wallet loaded again when a cut run left it closed.
- TestFaults: every fault file of S30–S33 names the check its scenario gives it.
"""
import json
import os
import sys
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)

from emutest import closing, restore, runner  # noqa: E402
from emutest.device import HarnessError  # noqa: E402


def out(n, sat, kind='witness_v0_scripthash', w1=False):
    return {'n': n, 'sat': sat, 'type': kind, 'address': f'bcrt1-{n}', 'w1': w1}


# the peer's commitment (C3) and the wallet's own (C4) as bitcoind gave them; capacity 300 000 sat each
THEIRS = {'txid': '5924f3e5', 'sequence': 2152297278, 'locktime': 547734079,
          'outs': [out(0, 330), out(1, 330), out(2, 78_000), out(3, 158_115)]}
OURS = {'txid': '08f2e2c8', 'sequence': 2155970577, 'locktime': 547635695,
        'outs': [out(0, 330), out(1, 330), out(2, 80_000), out(3, 156_115)]}
# the coop close of C2 (580ba7760-20261225-025405-smoke, part-2, s30.default)
COOP = {'txid': 'fb735b29', 'sequence': 4294967295, 'locktime': 0,
        'outs': [out(0, 80_000, 'witness_v0_keyhash'), out(1, 194_650, 'witness_v0_keyhash', True)]}
SWEPT = {'outpoint': '5924f3e5:3', 'spender': {'txid': 'dd', 'confirmations': 1}, 'outputs_ismine': [('bcrt1q', True)],
         'fee': 40_000}
CARD = ['Changes waiting to be saved',
        'platurum-channels-311330852f91.txt holds a newer state of the channel with 0262d36efd16e21d than this phone has. '
        'Nothing is overwritten. Do not force-close the channel from this phone: ask the node to close it.',
        'platurum-channels-311330852f91.txt · last written 2026-12-25 01:42']
OFF, ON, CHOSEN = (False, False), (True, False), (True, True)
BEHIND_WINDOW = {'Cooperative close': OFF, 'Request Force-close': CHOSEN, 'Local Force-close': OFF}


class TestJudges(unittest.TestCase):
    maxDiff = None

    def verdicts(self, judge, rows, *more):
        return {k: judge(v, *more) for k, v in rows.items()}

    def test_cooperative(self):
        """the recorded close (COOP): 300 000 = 80 000 + 194 650 + the fee 25 350; the commitment's fee was 63 225"""
        good = {'closing': COOP, 'capacity': 300_000, 'peer_sat': 80_000, 'w1_sat': 220_000, 'fee_max': 63_225,
                'confirmed': True}
        key = 'witness_v0_keyhash'

        def but(*outs, **kw):
            c = {**COOP, **({'outs': [out(n, sat, key, w1) for n, (sat, w1) in enumerate(outs)]} if outs else {})}
            return {**good, 'closing': {**c, 'locktime': kw.pop('locktime', 0)}, **kw}
        rows = {'good': good, 'open': {**good, 'closing': None}, 'by force': {**good, 'closing': OURS},
                'the peer short': but((79_999, False), (194_650, True)), 'W1 paid elsewhere': but((80_000, False), (194_650, False)),
                'no fee': but((80_000, False), (220_000, True)), 'a fee above the commitment\'s': but((80_000, False), (156_774, True)),
                'a locktime': but(locktime=5), 'not mined': but(confirmed=False)}
        got = self.verdicts(closing.judge_cooperative, rows)
        self.assertEqual((True, ''), got.pop('good'))
        forced, msg = got.pop('by force')
        self.assertEqual({
            'open': (False, 'the funding is unspent: the channel is not closed'),
            'the peer short': (False, 'the peer is paid [79999], its balance was 80000; W1 (w1watch) is paid [194650], its '
                                      'balance less the fee is 220000 - 25351'),
            'W1 paid elsewhere': (False, 'the peer is paid [80000, 194650], its balance was 80000; W1 (w1watch) is paid [], '
                                         'its balance less the fee is 220000 - 25350'),
            'no fee': (False, 'the fee is 0 sat, expected 1 to 63225, the commitment\'s'),
            'a fee above the commitment\'s': (False, 'the fee is 63226 sat, expected 1 to 63225, the commitment\'s'),
            'a locktime': (False, 'the locktime is 5, a cooperative close has 0'),
            'not mined': (False, 'fb735b29 is not in a block')}, got)
        self.assertEqual((False, [True] * 4), (forced, [x in msg for x in (
            'are not the two sides\' plain ones', 'the peer is paid [330, 330, 80000, 156115]', 'W1 (w1watch) is paid []',
            'the locktime is 547635695')]))

    def test_no_local_close(self):
        good = {'card': CARD, 'before': BEHIND_WINDOW, 'after': BEHIND_WINDOW, 'closing': None, 'revoked': 'rr', 'at_end': 'pp',
                'node': '0262d36efd16e21d' + '1f' * 25}
        nothing = {k: OFF for k in BEHIND_WINDOW}
        chosen = {**BEHIND_WINDOW, 'Request Force-close': ON, 'Local Force-close': CHOSEN}
        rows = {'good': good, 'still open at the end': {**good, 'at_end': None},
                'no card': {**good, 'card': ['Channel backup written']},
                'a card without the advice': {**good, 'card': [CARD[1].replace(' Do not force-close', ' Do')
                                                               .replace('ask the node to close it.', '')]},
                'the row takes it': {**good, 'before': {**BEHIND_WINDOW, 'Local Force-close': ON}, 'after': chosen,
                                     'closing': {'txid': 'rr'}, 'at_end': 'rr'},
                'no row': {**good, 'before': {'Request Force-close': CHOSEN}, 'after': {'Request Force-close': CHOSEN}},
                'published later': {**good, 'at_end': 'rr'}, 'spent by another tx': {**good, 'closing': {'txid': 'ee'}},
                'about another node': {**good, 'node': '0286d316db14b117' + '1f' * 25},
                'no way to close is left': {**good, 'before': nothing, 'after': nothing}}
        got = self.verdicts(closing.judge_no_local_close, rows)
        self.assertEqual({'good': True, 'still open at the end': True, 'no card': False, 'a card without the advice': False,
                          'the row takes it': False, 'no row': False, 'published later': False, 'spent by another tx': False,
                          'about another node': False, 'no way to close is left': False},
                         {k: ok for k, (ok, _m) in got.items()})
        self.assertEqual((
            '«Local Force-close» before the press: (enabled, chosen) (True, False), expected it there, off and not chosen; '
            '«Local Force-close» after the press: (enabled, chosen) (True, True), expected it there, off and not chosen; '
            'the funding is spent by rr — the wallet\'s REVOKED commitment',
            'at the end of the run the funding is spent by rr — the wallet\'s REVOKED commitment', 'the funding is spent by ee'),
            (got['the row takes it'][1], got['published later'][1], got['spent by another tx'][1]))
        self.assertEqual((
            '«Request Force-close» before the press: (enabled, chosen) (False, False), expected it on: no way to close is left; '
            '«Request Force-close» after the press: (enabled, chosen) (False, False), expected it on: no way to close is left',
            True), (got['no way to close is left'][1], got['about another node'][1].startswith(
                'no «… holds a newer state of the channel with 0286d316db14b117 … Do not force-close')))

    def test_the_loss_alone(self):
        self.assertEqual([(True, ''), (True, ''), (False, 'at the end of the run the funding is spent by rr — the wallet\'s '
                                                          'REVOKED commitment')],
                         [closing.judge_not_lost(x, 'rr') for x in (None, 'pp', 'rr')])

    def test_stale(self):
        a, b, c = 'aa' * 32, 'bb' * 32, 'cc' * 32       # a: behind; b: another open channel; c: closed earlier (S30)
        rows = {'good': {a: (3, 'stale'), b: (1, 'clean'), c: (3, 'final')}, 'clean': {a: (3, 'clean'), b: (1, 'clean')},
                'stale at the newer state': {a: (7, 'stale'), b: (1, 'clean')}, 'not in it': {b: (1, 'clean')},
                'all stale': {a: (3, 'stale'), b: (1, 'stale')}, 'the other lost': {a: (3, 'stale')}}
        got = self.verdicts(closing.judge_stale, rows, a, 3, [b])
        got['no other channel open'] = closing.judge_stale(rows['good'], a, 3, [])
        self.assertEqual({
            'good': (True, ''),
            'clean': (False, 'the new place holds (3, \'clean\') of the channel that is behind, expected (3, stale)'),
            'stale at the newer state': (False, 'the new place holds (7, \'stale\') of the channel that is behind, expected '
                                                '(3, stale)'),
            'not in it': (False, 'the new place holds None of the channel that is behind, expected (3, stale)'),
            'all stale': (False, "the other open channels of the new place are not all clean: {'bbbbbbbbbbbbbbbb': (1, 'stale')}"),
            'the other lost': (False, "the other open channels of the new place are not all clean: {'bbbbbbbbbbbbbbbb': None}"),
            'no other channel open': (False, 'the other open channels of the new place are not all clean: there is none')}, got)

    def test_returned(self):
        # the commitment's own fee: 300 000 less 330 + 330 + 78 000 + 158 115 = 63 225
        good = {'closing': THEIRS, 'want': '5924f3e5', 'sweep': SWEPT, 'capacity': 300_000}
        rows = {'good': good, 'open': {**good, 'closing': None}, 'another commitment': {**good, 'want': 'ee'},
                'no output of ours': {**good, 'sweep': None}, 'unswept': {**good, 'sweep': {**SWEPT, 'spender': None}},
                'swept elsewhere': {**good, 'sweep': {**SWEPT, 'outputs_ismine': [('bcrt1qx', False)]}},
                'the dearest sweep': {**good, 'sweep': {**SWEPT, 'fee': 63_225}},
                'a sat dearer': {**good, 'sweep': {**SWEPT, 'fee': 63_226}},
                'all but nothing': {**good, 'sweep': {**SWEPT, 'fee': 157_821}}}
        self.assertEqual({
            'good': (True, ''),
            'open': (False, 'the funding is unspent: the node\'s commitment 5924f3e5 was not published'),
            'another commitment': (False, 'the funding is spent by 5924f3e5, not by the node\'s commitment ee'),
            'no output of ours': (False, 'the node\'s commitment has no single output of the wallet'),
            'unswept': (False, 'the wallet\'s part did not come back: expected a confirmed transaction spending 5924f3e5:3 '
                               '(the wallet\'s output) to W1; it is unspent'),
            'swept elsewhere': (False, "the wallet's part did not come back: the spender dd of 5924f3e5:3 pays addresses that "
                                       "are not W1's (w1watch): ['bcrt1qx']"),
            'the dearest sweep': (True, ''),
            'a sat dearer': (False, 'only 94889 sat of the wallet\'s part of 158115 came back: the sweep dd pays a fee of 63226, '
                                    'the commitment itself paid 63225'),
            'all but nothing': (False, 'only 294 sat of the wallet\'s part of 158115 came back: the sweep dd pays a fee of '
                                       '157821, the commitment itself paid 63225')},
            self.verdicts(closing.judge_returned, rows, 'the node\'s'))

    def test_saved_first(self):
        good = {'window': True, 'qr': True, 'question': False, 'closing': None, 'left': True, 'question_after': True}
        rows = {'good': good, 'skipped': {**good, 'window': False, 'qr': False, 'question': True, 'left': False,
                                                'question_after': False},
                'stands after Back': {**good, 'left': False, 'question_after': False},
                'no code': {**good, 'qr': False}, 'published under it': {**good, 'closing': {'txid': 'oo'}},
                'nothing after it': {**good, 'question_after': False}}
        self.assertEqual({
            'good': (True, ''),
            'skipped': (False, 'no «Save channel backup and force close» before the force-close; «Close Lightning channel?» '
                               'asked before the backup was offered'),
            'no code': (False, '«Save channel backup and force close» shows no QR code'),
            'published under it': (False, 'the commitment oo is out before the person confirmed'),
            'stands after Back': (False, '«Save channel backup and force close» did not close by Back'),
            'nothing after it': (False, 'no «Close Lightning channel?» after the window was closed')},
            self.verdicts(closing.judge_saved_first, rows))

    def test_requested(self):
        b, c2 = '038987420e16d475' + '2b' * 25, '02e5fe5b7cdcc275' + '71' * 25
        good = {'closing': THEIRS, 'want': '5924f3e5', 'silent': {'B': None, 'C2': None}, 'nodes': [b, c2],
                'windows': ['02e5fe5b7cdcc275', '038987420e16d475']}
        rows = {'good': good, 'nobody asked': {**good, 'closing': None, 'windows': []},
                'a silent one closed': {**good, 'silent': {'B': None, 'C2': 'ee'}},
                'one window missing': {**good, 'windows': ['02e5fe5b7cdcc275']},
                'no silent node': {**good, 'silent': {}, 'nodes': [], 'windows': []}}
        self.assertEqual({
            'good': (True, ''),
            'nobody asked': (False, 'the funding is unspent: the live peer\'s commitment 5924f3e5 was not published; the windows '
                                    "about a node that does not answer: [], expected one of each of ['02e5fe5b7cdcc275', "
                                    "'038987420e16d475']"),
            'a silent one closed': (False, "a silent node's channel is closed: {'C2': 'ee'}"),
            'one window missing': (False, "the windows about a node that does not answer: ['02e5fe5b7cdcc275'], expected one of "
                                          "each of ['02e5fe5b7cdcc275', '038987420e16d475']"),
            'no silent node': (False, "a silent node's channel is closed: no silent channel to look at")},
            self.verdicts(closing.judge_requested, rows))


def item(cls, depth, text=None, name='', rect=(0, 0, 100, 20), **kw):
    d = {'class': cls, 'depth': depth, 'rect': list(rect), 'name': name, 'opacity': 1.0, **kw}
    if text is not None:
        d['text'] = text
    return d


def radio(text, y, enabled, checked):
    return item('M3RadioRow_QMLTYPE_284_QML_366', 10, text, rect=(16, y, 379, 56), enabled=enabled, checked=checked)


class TestReads(unittest.TestCase):
    def test_the_rows_of_the_window(self):
        """the recorded rows of the behind wallet's window; the labels inside the rows carry the same texts"""
        its = [item('QQuickPopupItem', 2), radio('Cooperative close', 436, False, False),
               item('M3Text_QMLTYPE_3', 13, 'Cooperative close', enabled=False),
               radio('Request Force-close', 492, True, True), radio('Local Force-close', 548, False, False),
               item('M3Text_QMLTYPE_3', 13, 'Local Force-close', enabled=False)]
        self.assertEqual((BEHIND_WINDOW, 4, None),
                         (closing.methods(its), closing.method(its, 'Local Force-close'), closing.method(its[:4], 'Local Force-close')))

    def test_the_wallets_output(self):
        self.assertEqual(['5924f3e5:3', '08f2e2c8:3', None],
                         [closing.paid_part(THEIRS, 78_000), closing.paid_part(OURS, 80_000), closing.paid_part(OURS, 78_000)])

    def test_who_spoke_first(self):
        """the line is the app's of 25.12 (C3, 122x1x1); the peer's by lnpeer.on_channel_reestablish's own words"""
        head = '20261225T014724.369000Z |     INFO | lnpeer.Peer.[w1, 0262d36efd-c1da6180] | channel_reestablish ({}): '
        sent = head.format('122x1x1') + 'sent channel_reestablish with (next_local_ctn=4, oldest_unrevoked_remote_ctn=3)'
        came = head.format('122x1x1') + ('received channel_reestablish with (their_next_local_ctn=8, '
                                         'their_oldest_unrevoked_remote_ctn=7)')
        proof = head.format('122x1x1') + 'remote is ahead of us (with proof)! They should force-close.'
        other = came.replace('122x1x1', '122x1x11')
        rows = {'the wallet, no proof (25.12)': [sent], 'the node first': [came, proof, sent], 'crossed': [sent, came, proof],
                'another channel': [other, sent], 'nothing': []}
        self.assertEqual({'the wallet, no proof (25.12)': ('wallet', False), 'the node first': ('node', True),
                          'crossed': ('wallet', True), 'another channel': ('wallet', False), 'nothing': (None, False)},
                         {k: tuple(closing.reestablish_order(v, '122x1x1').values()) for k, v in rows.items()})


class _Node:
    """a peer whose wallet opens and closes its Lightning port"""

    def __init__(self, up=True, closes=True, opens=True, dead=False, state='GOOD'):
        self.up, self.closes, self.opens, self.dead, self.state = up, closes, opens, dead, state
        self.calls = []

    def call(self, method, timeout=60, **params):
        if self.dead:
            raise HarnessError('refused')
        self.calls.append(method)
        if method == 'close_wallet':
            was, self.up = self.up, self.up and not self.closes
            return was
        if method == 'load_wallet':
            self.up = self.up or self.opens
        return {}

    def channel(self):
        return {'peer_state': self.state, 'local_balance': 80_000}

    settled = channel


class _Clock:
    def __init__(self):
        self.now = 0.0

    def patch(self, node):
        return mock.patch.multiple(closing, _port_open=lambda port: node.up,
                                   time=types.SimpleNamespace(time=lambda: self.now, sleep=self.sleep))

    def sleep(self, s):
        self.now += s


def outcome(f):
    try:
        return f()
    except HarnessError as e:
        return str(e)


class TestSilence(unittest.TestCase):
    def test_silent_and_back(self):
        got = {}
        for label, node in (('silent', _Node()), ('no wallet loaded', _Node(up=False)), ('keeps answering', _Node(closes=False))):
            with _Clock().patch(node):
                got[label] = (outcome(lambda: closing.silence(node, 9738)), node.calls)
        for label, node in (('back', _Node(up=False)), ('never back', _Node(up=False, opens=False))):
            with _Clock().patch(node):
                got[label] = (outcome(lambda: closing.wake(node, 9738)), node.calls)
        self.assertEqual({
            'silent': (0.0, ['close_wallet', 'getinfo']),
            'no wallet loaded': ('the peer had no wallet to close', ['close_wallet']),
            'keeps answering': ("the peer's Lightning port 9738 still answers 30 s after its `close_wallet`", ['close_wallet']),
            'back': (0.0, ['load_wallet']),
            'never back': ("the peer's Lightning port 9738 still refuses 60 s after its `load_wallet`", ['load_wallet'])}, got)

    def test_every_node_awake_but_the_stopped_one(self):
        up, asleep, dead = _Node(), _Node(up=False), _Node(up=False, dead=True)
        by_port = {9735: up, 9736: asleep, 9737: dead}
        st = types.SimpleNamespace(b=up, f1={'b_ln_port': 9735, 'channel_point': 'b:0', 'b_node': 'nb', 'channel_id': 'ib'}, c={1: asleep, 2: dead},
                                   f6=[{'i': 1, 'port': 9736, 'channel_point': 'c1:0', 'node': 'n1', 'channel_id': 'i1'},
                                       {'i': 2, 'port': 9737, 'channel_point': 'c2:0', 'node': 'n2', 'channel_id': 'i2'}])
        with mock.patch.object(closing, '_port_open', lambda port: by_port[port].up), \
                mock.patch.object(restore, 'funding_unspent', lambda point: point != 'c2:0'):
            closing.wake_all(st)
            left = [n['label'] for n in closing.open_nodes(st, but=1)]
        self.assertEqual((['getinfo'], ['getinfo', 'load_wallet'], [], ['B']), (up.calls, asleep.calls, dead.calls, left))


class TestLeftOpen(unittest.TestCase):
    def test_finish(self):
        got = {}
        for label, spent, closes in (('closed already', 'ee', True), ('left open', None, True), ('refuses', None, False)):
            chain, node, mined, clock = {'by': spent}, _Node(), [], _Clock()
            asked = []

            def call(method, chain=chain, closes=closes, asked=asked, **params):
                asked.append((method, params))
                chain['by'] = 'ff' if closes else None
            node.call = call
            with clock.patch(node), mock.patch.object(restore, 'spender', lambda p, chain=chain: chain['by']), \
                    mock.patch.object(closing, 'closing', lambda p, chain=chain: chain['by'] and {'txid': chain['by']}), \
                    mock.patch.object(restore, 'mine', mined.append):
                got[label] = (outcome(lambda: closing.finish(node, 'aa:1')), asked, mined)
        force = [('close_channel', {'channel_point': 'aa:1', 'force': True})]
        self.assertEqual({'closed already': (None, [], [1]), 'left open': (None, force, [1]),
                          'refuses': ('the node did not close the channel the run left open', force, [])}, got)


class TestClosesAlone(unittest.TestCase):
    def test_the_node_alone(self):
        got = {}
        for label, pids, closes in (('alone', [], True), ('the app runs', [4909], True), ('does not close', [], False)):
            node, clock, said = _Node(up=False), _Clock(), []
            real = node.call

            def call(method, node=node, said=said, real=real, **params):
                said.append((method, params) if method == 'close_channel' else method)
                return real(method)
            node.call = call
            ctx = types.SimpleNamespace(dev=types.SimpleNamespace(pids=lambda pids=pids: pids))
            with clock.patch(node), mock.patch.object(closing, 'closing', lambda p, closes=closes: {'txid': p} if closes else None):
                got[label] = (outcome(lambda: closing.closes_alone(ctx, node, 9738, 'aa:1')), said, node.up)
        force = ('close_channel', {'channel_point': 'aa:1', 'force': True})
        self.assertEqual({
            'alone': ({'txid': 'aa:1'}, ['load_wallet', force, 'close_wallet', 'getinfo'], False),
            'the app runs': ('the app runs while the node is to close the channel unseen', [], False),
            'does not close': ('the node did not close the channel by itself', ['load_wallet', force, 'close_wallet', 'getinfo'],
                               False)}, got)


class TestSaveWindow(unittest.TestCase):
    TITLE = 'Save channel backup and force close'

    def read(self, qr_at, closes=True, asks=True):
        """the share window from the first look, its QR code from `qr_at` s on; Back closes it (or not); then the question"""
        clock, state = _Clock(), {'open': True}

        def tree():
            its = [item('QQuickPopupItem', 2, title=self.TITLE)] if state['open'] else []
            if state['open'] and clock.now >= qr_at:
                its.append(item('M3QRImage_QMLTYPE_7', 5))
            if not state['open'] and asks:
                its.append(item('M3Text', 5, 'Close Lightning channel?'))
            return its

        def wait_for(pred, timeout, step=1.0):
            end = clock.now + timeout
            while clock.now <= end:
                got = pred(tree())
                if got:
                    return got
                clock.now += step
        ctx = types.SimpleNamespace(tree=tree, wait_for=wait_for, dev=types.SimpleNamespace(
            keyevent=lambda code: state.update(open=not closes)))
        with clock.patch(_Node()), mock.patch.object(closing, 'closing', lambda p: None):
            return closing.judge_saved_first(closing.save_window(ctx, 'aa:1'))

    def test_the_code_and_back(self):
        self.assertEqual({
            'at once': (True, ''), 'after 9 s': (True, ''),
            'never': (False, '«Save channel backup and force close» shows no QR code'),
            'Back does nothing': (False, '«Save channel backup and force close» did not close by Back'),
            'nobody asks': (False, 'no «Close Lightning channel?» after the window was closed')},
            {'at once': self.read(0), 'after 9 s': self.read(9), 'never': self.read(9999),
             'Back does nothing': self.read(0, closes=False), 'nobody asks': self.read(0, asks=False)})


class TestS32NobodyAsked(unittest.TestCase):
    def test_the_red_is_the_check(self):
        s32 = runner.load_scenario('S32')
        woken, e = [], {'i': 1, 'port': 9736, 'channel_point': 'aa:1', 'channel_id': 'cid', 'capacity': 300_000}
        ctx = types.SimpleNamespace(ensure_home=lambda: None, save_evidence=lambda name, **k: name)
        read = {'window': True, 'qr': True, 'question': False, 'closing': None, 'left': True, 'question_after': False}

        def nobody(ctx):
            raise HarnessError('no «Close Lightning channel?»')
        with mock.patch.multiple(closing, next_ci=lambda ctx, sid: (e, None, {'remote_ctn': 3, 'local_balance': 80_000}),
                                 fresh_place=lambda *a: 'f', own_commitment=lambda *a: ('want', 1008), silence=lambda *a: None,
                                 open_close_window=lambda *a: None, press_method=lambda *a: None, save_window=lambda *a: read,
                                 answer_yes=nobody, wake_if_silent=lambda peer, port: woken.append(port)), \
                mock.patch.object(s32.places, 'tap_button', lambda *a, **k: None):
            got = s32.run(ctx)
        self.assertEqual(([('s32.saved_first', False, 'assert', 'no «Close Lightning channel?» after the window was closed'),
                           ('s32.swept', False, 'missing', 'not reached: nobody asked whether to close')], [9736]),
                         ([(c.id, c.ok, c.kind, c.message) for c in got], woken))


class TestS31Order(unittest.TestCase):
    """S31 with its steps replaced: `spent` — what bitcoind says of the funding, `fails` — the step that raises"""

    def setUp(self):
        self.s31 = runner.load_scenario('S31')

    def run_it(self, spent=None, fails=None, in_press=False, error=HarnessError):
        e = {'i': 2, 'port': 9737, 'channel_point': 'aa:1', 'channel_id': 'cid', 'node': '0262d36efd16e21d' + '1f' * 25,
             'capacity': 300_000}
        b = {'ctn_old': 3, 'ctn_new': 7, 'peer_sat': 78_000, 'want': '5924f3e5', 'scid': '122x1x1'}
        done = []

        def step(name, value=None):
            def f(*a, **k):
                done.append(name)
                if name == fails:
                    raise error(f'{name} failed')
                return value
            return f

        def press(ctx, e, read):
            if in_press:
                raise error('the press failed')
            read.update(node=e['node'], card=CARD, seconds=1.0, before=BEHIND_WINDOW, closing=None, after=BEHIND_WINDOW)
        ctx = types.SimpleNamespace(ensure_home=lambda: None, save_evidence=lambda name, **k: name, measure={}, stand=None)
        returned = runner.Check('s31.returned', True, '')
        with mock.patch.multiple(self.s31, make_behind=step('behind', b), try_local=press, request=step('request', 'Request sent'),
                                 closed_without_proof=step('close', returned)), \
                mock.patch.multiple(closing, next_ci=lambda ctx, sid: (e, None, {'remote_ctn': 3}), fresh_place=lambda *a: 'f',
                                    own_commitment=lambda *a: ('rr', 1008), new_place=step('place', 'g'),
                                    wait_record=lambda *a: None, records=lambda *a: {'cid': (3, 'stale'), 'other': (1, 'clean')},
                                    open_nodes=lambda st, but: [{'cid': 'other'}], wake_if_silent=step('wake'),
                                    finish=step('finish'), settle_home=lambda ctx: None), \
                mock.patch.object(restore, 'spender', lambda p: spent):
            try:
                checks, raised = self.s31.run(ctx), None
            except Exception as x:
                checks, raised = x.checks, str(x)
        return {c.id: (c.ok, c.message) for c in checks if c.id in ('s31.no_local', 's31.stand')}, raised, done[-2:]

    LOST = (False, 'at the end of the run the funding is spent by rr — the wallet\'s REVOKED commitment')

    def test_the_loss_is_named(self):
        fine = {'s31.no_local': (True, '')}
        self.assertEqual({
            'all well': (fine, None, ['wake', 'finish']),
            'lost at the end': ({'s31.no_local': self.LOST}, None, ['wake', 'finish']),
            'lost, then the place fails': ({'s31.no_local': self.LOST, 's31.stand': (
                False, 'a later step failed: HarnessError: place failed')}, None, ['wake', 'finish']),
            'lost, then bitcoind fails': ({'s31.no_local': self.LOST, 's31.stand': (
                False, 'a later step failed: RuntimeError: close failed')}, None, ['wake', 'finish']),
            'lost in a press that failed': ({'s31.no_local': self.LOST, 's31.stand': (
                False, 'a later step failed: HarnessError: the press failed')}, None, ['wake', 'finish']),
            'nothing lost, the place fails': (fine, 'place failed', ['wake', 'finish']),
            'nothing lost, the press fails': ({}, 'the press failed', ['wake', 'finish'])},
            {'all well': self.run_it('5924f3e5'), 'lost at the end': self.run_it('rr'),
             'lost, then the place fails': self.run_it('rr', 'place'),
             'lost, then bitcoind fails': self.run_it('rr', 'close', error=RuntimeError),
             'lost in a press that failed': self.run_it('rr', in_press=True),
             'nothing lost, the place fails': self.run_it(None, 'place'),
             'nothing lost, the press fails': self.run_it(None, in_press=True)})

    def test_the_words_of_the_check(self):
        """who closed, by whose commitment and what came back, by bitcoind's reads alone: 158 115 less the fee of 40 000"""
        read = {'closing': THEIRS, 'want': '5924f3e5', 'sweep': SWEPT, 'capacity': 300_000}
        said = 'closed by the node alone, the app stopped: the funding is spent by 5924f3e5, {} commitment; {}'
        self.assertEqual([
            said.format("the node's own", "of the wallet's part of 158115 sat 118115 came to W1 by dd"),
            said.format("the node's own", "nothing of the wallet's part came to W1"),
            said.format("not the node's", "nothing of the wallet's part came to W1")],
            [self.s31.what_came(x) for x in (read, {**read, 'sweep': {**SWEPT, 'spender': None, 'fee': None}},
                                             {**read, 'want': 'ee', 'sweep': None})])

    def test_one_red_is_final(self):
        """runner.smoke with S31's own NO_RETRY: a red s31.no_local is not tried again, a red s31.place is, once"""
        got = {}
        for red in ('s31.no_local', 's31.place'):
            runs = []
            scen = types.SimpleNamespace(TITLE='t', NO_RETRY=self.s31.NO_RETRY)
            ctx = types.SimpleNamespace(run_scenario=lambda s, runs=runs, red=red: runs.append(1) or {
                'checks': [runner.Check(red, len(runs) > 1, 'red')], 'detectors': [], 'teardown': None})
            with mock.patch.object(runner, 'load_scenario', lambda sid, scen=scen: scen):
                out, _ = runner.smoke(ctx, ['S31'])
            got[red] = (len(runs), out[0]['status'])
        self.assertEqual({'s31.no_local': (1, 'red'), 's31.place': (2, 'green')}, got)


class TestSheets(unittest.TestCase):
    A, B, C = '02e5fe5b7cdcc275', '038987420e16d475', '03632c78e809d71b'

    def answered(self, titles, lost=0):
        """the page busy for three looks, then one sheet per title — the popup that carries the title, «Later» inside it; None: one
        look at the page with no sheet; the first `lost` taps on «Later» do nothing; every other one shows the next sheet"""
        left, taps, clock, looks = list(titles), [], _Clock(), {'n': 0}

        def tree():
            looks['n'] += 1
            if looks['n'] <= 3:
                return [item('M3BusyIndicator_QMLTYPE_9', 3)]
            if left and left[0] is None:
                left.pop(0)
                return [item('M3Page', 1, title='Get your Lightning funds back')]
            if not left:
                return [item('M3Page', 1, title='Get your Lightning funds back')]
            return [item('M3Page', 1, title='Get your Lightning funds back'), item('QQuickPopupItem', 2, title=left[0]),
                    item('M3Text', 5, 'the lead'), item('M3Button', 5, 'Later', name='savedStateChoiceLater')]

        def tap(ctx, name):
            taps.append(name)
            if len(taps) > lost:
                left.pop(0)
        ctx = types.SimpleNamespace(tree=tree, wait_for=lambda pred, timeout, step=1.0: pred(tree()))
        with clock.patch(_Node()), mock.patch.object(restore, 'tap_named', tap):
            seen, _last = closing.answer_later(ctx)
        return seen, len(taps)

    def test_every_sheet_is_told(self):
        a, b = f'{self.A} does not answer', f'{self.B} does not answer'
        unsure = f'The wallet cannot tell whether {self.C} answers'
        self.assertEqual({'two': ([(self.A, a), (self.B, b)], 2), 'a tap lost': ([(self.A, a), (self.B, b)], 3),
                          'another title': ([(self.C, unsure), (self.A, a)], 2), 'none': ([], 0),
                          'the same node again': ([(self.A, a), (self.B, b), (self.A, a)], 3),
                          'and at once': ([(self.A, a), (self.A, a)], 2)},
                         {'the same node again': self.answered([a, b, a]), 'and at once': self.answered([a, None, a]),
                          'two': self.answered([a, b]), 'a tap lost': self.answered([a, b], lost=1),
                          'another title': self.answered([unsure, a]), 'none': self.answered([])})

    def test_the_buttons_text(self):
        self.assertEqual(['Close 1 channel and get the funds back…', 'Close 6 channels and get the funds back…'],
                         [closing.button_text(1), closing.button_text(6)])


class TestOneCiARun(unittest.TestCase):
    def test_next_ci(self):
        got = {}
        for label, nodes, spent in (('the first', [_Node(), _Node()], ()), ('the first is spent', [_Node(), _Node()], ('p1',)),
                                    ('its wallet closed by a cut run', [_Node(up=False), _Node()], ()),
                                    ('never connected', [_Node(state='DISCONNECTED')], ()), ('none left', [_Node()], ('p1',))):
            f6 = [{'i': n, 'port': n, 'channel_point': f'p{n}'} for n in range(1, len(nodes) + 1)]
            ctx = types.SimpleNamespace(stand=types.SimpleNamespace(f6=f6, c=dict(enumerate(nodes, 1))))
            clock = _Clock()
            with clock.patch(nodes[0]), mock.patch.object(closing, '_port_open', lambda port, nodes=nodes: nodes[port - 1].up), \
                    mock.patch.object(restore, 'funding_unspent', lambda p, spent=spent: p not in spent):
                r = outcome(lambda: closing.next_ci(ctx, 'S30'))
            got[label] = r if isinstance(r, str) else (r[0]['i'], nodes[r[0]['i'] - 1].calls)
        self.assertEqual({
            'the first': (1, ['getinfo']), 'the first is spent': (2, ['getinfo']),
            'its wallet closed by a cut run': (1, ['getinfo', 'load_wallet']),
            'never connected': 'S30: C1 has no live connection with the app after 120 s',
            'none left': 'S30: no Ф6 channel left with its funding unspent and its node alive (five runs per session)'}, got)


class TestFaults(unittest.TestCase):
    def test_every_fault_of_s30_to_s33_names_its_check(self):
        files, want = {}, {}
        for n in sorted(os.listdir(os.path.join(EMU, 'faults'))):
            if n.startswith(('s30-', 's31-', 's32-', 's33-')):
                with open(os.path.join(EMU, 'faults', n), encoding='utf-8') as f:
                    d = json.load(f)
                files[d['id']] = (d['scenario'], d['check'])
        for sid in ('S30', 'S31', 'S32', 'S33'):
            want.update({k: (sid, v) for k, v in runner.load_scenario(sid).FAULTS.items()})
        self.assertEqual({'s30-force-instead': ('S30', 's30.chain.close'), 's31-mark-not-read': ('S31', 's31.no_local'),
                          's31-stale-as-clean': ('S31', 's31.place'), 's31-no-sweep': ('S31', 's31.returned'),
                          's32-window-skipped': ('S32', 's32.saved_first'),
                          's32-no-sweep': ('S32', 's32.swept'), 's33-nobody-asked': ('S33', 's33.closed'),
                          's33-no-sweep': ('S33', 's33.swept')}, files)
        self.assertEqual(want, files)


if __name__ == '__main__':
    unittest.main()
