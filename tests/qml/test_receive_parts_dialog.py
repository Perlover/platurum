"""Platurum, track receive-parts (BR-290, plan v1 D4, D5 + check E6, E8): «Create Invoice» with M above X (Q1, Q2).

Behaviour: the REAL ReceiveRequestDialog over the stub wallet of tests/qml/test_amounts_tile.py (its driver, mode
'receive'), the stub given X = lightningCanReceive and M = lightningCanReceiveParts as literals: the owner's shape,
X 600 000, M 1 047 675 (78 x 1 343 174 // 100, the owner's share of 09.12 ~18:55). The stub's fiat: 1 sat = 0.0001 EUR
(600 000 -> 60.00, 1 047 675 -> 104.77).
- Q1: the line «One payment up to X · in parts up to ≈ M» (check E6: the owner's words, «up to» before X), its fiat twin
  with both values (check E8); red and the Lightning button off only above M (1 047 676), not above X (600 001); a wallet
  with one channel (M = X) keeps «Can receive: X».
- Q2: «Max» puts M into the field; with the keyboard open ONE tap is the action and the button does not move (the
  keyboard rule, as tests/qml/test_qml_keyboard_tap.py: the real zone, a fake keyboard, press → the keyboard closes →
  wait → move 1 px → release).
Expected values: the literals above, written by hand.
"""
import json
import unittest

from .test_amounts_tile import _run, _RECEIVE_SCENE

X, M = 600_000, 1_047_675
LINE = 'One payment up to 600 000 sat · in parts up to ≈ 1 047 675 sat'
FIAT = 'One payment up to ≈ 60.00 EUR · in parts up to ≈ 104.77 EUR'


class TestDialog(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        wallets = {'p': [0, X, True, M], 'one': [0, X, True]}
        jobs = [dict(wallet='p', fx=(True, True), amounts=['600001', str(M), str(M + 1)], taps=['receiveMax']),
                dict(wallet='one', fx=(True, True), amounts=[str(X), str(X + 1)], taps=['receiveMax'])]
        cls.out = _run('receive', _RECEIVE_SCENE, wallets=wallets, jobs=jobs)
        cls.p, cls.one = cls.out['jobs']
        print('RECEIVE-PARTS DIALOG', json.dumps(cls.out))

    def test_no_errors(self):
        self.assertEqual(([], []), (self.out['pythonErrors'], self.out['qmlMessages']))

    def test_q1_the_range_line_and_its_fiat(self):
        e = self.p['empty']
        self.assertEqual((True, LINE, False), (e['sat']['shown'], e['sat']['text'], e['sat']['warn']))
        self.assertEqual((True, FIAT), (e['fiat']['shown'], e['fiat']['text']))

    def test_q1_red_and_the_button_only_above_m(self):
        got = [(self.p[a]['sat']['warn'], self.p[a]['lightningButton']) for a in ('600001', str(M), str(M + 1))]
        self.assertEqual([(False, ['Lightning', True]), (False, ['Lightning', True]), (True, ['Lightning', False])], got)

    def test_q1_one_channel_as_before(self):
        e = self.one['empty']
        self.assertEqual(('Can receive: 600 000 sat', '≈ 60.00 EUR'), (e['sat']['text'], e['fiat']['text']))
        self.assertEqual([(False, ['Lightning', True]), (True, ['Lightning', False])],
                         [(self.one[a]['sat']['warn'], self.one[a]['lightningButton']) for a in (str(X), str(X + 1))])

    def test_q2_max_puts_m(self):
        self.assertEqual(M, self.p['after receiveMax']['field']['sats'])
        self.assertEqual(X, self.one['after receiveMax']['field']['sats'])
        self.assertEqual([], self.p['tap receiveMax'])   # the button was found and tapped (None if not), no window opened


class TestMaxOneTap(unittest.TestCase):
    """Q2 with the keyboard open (the keyboard rule of BR-427)"""

    @classmethod
    def setUpClass(cls):
        from . import test_qml_keyboard_tap as kt
        scene = kt._RECEIVE_SCENE
        mark = '        r.log = app.log\n        return JSON.stringify(r)\n    }\n'
        assert scene.count(mark) >= 1, 'the gesture of test_qml_keyboard_tap changed'
        i = scene.rindex(mark)   # the tap gesture's own end (the last one in the scene)
        scene = scene[:i] + '        r.fieldAfter = _field() ? _field().textAsSats.satsInt : null\n' + scene[i:]
        from .test_amounts_tile import _COMMON, _HELPERS
        common = _COMMON
        for old, new in (
                ("    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; "
                 "property string state: 'hidden' }", '    property Item keyboardFreeZone: _keyboardFreeZone'),
                ('    property int navigationBarHeight: 0', '    property int navigationBarHeight: %d' % kt.NAV),
                ('    property var log: []\n', '')):
            assert common.count(old) == 1, old
            common = common.replace(old, new)
        scene = (scene.replace('%COMMON%', common).replace('%HELPERS%', _HELPERS).replace('%WIDTH%', str(kt.WIDTH))
                 .replace('%HEIGHT%', str(kt.HEIGHT)).replace('%FREE%', str(kt.FREE)).replace('%STATUS%', str(kt.STATUS)))
        gestures = [kt.tap('Max', '150000'), kt.tap('Max', '150000', keyboard=False)]
        keys = [json.dumps(g) for g in gestures]
        out = _run('receive', scene, setting=100, wallets={'ln': [0, X, True, M]}, fx=(False, False),
                   jobs=[dict(wallet='ln', fx=(False, False), amounts=keys)])
        cls.errors = out['pythonErrors']
        cls.r = [out['jobs'][0][k] for k in keys]
        print('RECEIVE-PARTS MAX TAP', json.dumps(cls.r))

    def test_q2_one_tap_with_the_keyboard_open(self):
        r = self.r[0]
        self.assertEqual((True, 1, 0, M), (r['atPress']['held'], r['clicks'], r['movedBy'], r['fieldAfter']), r)

    def test_q2_without_the_keyboard(self):
        r = self.r[1]
        self.assertEqual((False, 1, 0, M), (r['atPress']['held'], r['clicks'], r['movedBy'], r['fieldAfter']), r)

    def test_no_python_errors(self):
        self.assertEqual([], self.errors)
