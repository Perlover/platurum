"""Platurum, track bolt12-offer (BR-616, acceptance 10; «Keyboard mechanism» of the reference, BR-427): the offer page's
«Pay...» with the on-screen keyboard open — ONE tap is ONE action on the typed amount, the button does not move under the
finger.

Behaviour (real objects; the expected values are literals written here by hand — one action, the typed amount in sat,
«moved 0 px», the window's height): the REAL OfferPayPage laid out in a copy of main.qml's column, as
test_qml_keyboard_tap lays out InvoicePage, its object the stand-in of offer_pay_scene (an offer without an amount;
«Pay» on while the typed amount is above 0; pay() records the amount it holds then); the zone, the fake keyboard, the
follower and the gestures are test_qml_keyboard_tap's driver, imported (that file is not changed; its `pressAtRow` branch
is not used).
- O1 a tap on «Pay...» with the keyboard open: one pay with 150 000 sat, moved 0, the press held; afterwards the keyboard
  closed, the zone at the window.
- O2 the same without the keyboard: one pay with 150 000 sat, nothing held.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from . import test_qml_keyboard_tap as kt
from .offer_pay_scene import with_stub
from .test_offer_pay_scenes import _STAND_INS

_OFFER = r'''
    ColumnLayout {
        width: parent.width
        height: _keyboardFreeZone.height
        spacing: 0
        OfferPayPage {
            id: page
            Layout.fillWidth: true
            Layout.fillHeight: true
        }
        Item {
            visible: app.navigationBarHeight > 0 && _keyboardFreeZone.state != 'visible'
            Layout.fillWidth: true
            Layout.preferredHeight: app.navigationBarHeight
        }
    }
    function _screenRoot() { return page }
    function _field() {
        return _all(page, function(x) { return x.btcfield !== undefined && x.textAsSats !== undefined }, [])[0]
    }
    function _reopen() { }
'''


def run(gestures):
    text = (kt._SCENE.replace('%SCREEN%', _OFFER).replace('%WIDTH%', str(kt.WIDTH)).replace('%HEIGHT%', str(kt.HEIGHT))
            .replace('%FREE%', str(kt.FREE)).replace('%NAV%', str(kt.NAV)).replace('%STATUS%', str(kt.STATUS)))
    script = with_stub(kt._swipe_script())
    # BR-680: the place above «Pay...» shows the total through Config.formatMilliSats (test_offer_pay_scenes' stand-in)
    old, new = _STAND_INS[1]
    assert script.count(old) == 1
    script = script.replace(old, new)
    # «Pay» on while the typed amount is above 0 (the stand-in's rule 'amount')
    assert script.count("canPay=False, state") == 1
    script = script.replace("canPay=False, state", "canPay='amount', state")
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': 100, 'phone': 1.0, 'ru': [], 'gestures': gestures, 'max_sats': 0}
        proc = subprocess.run([sys.executable, '-c', script, kt.M3, f.name, json.dumps(args), kt.ROOT],
                              capture_output=True, text=True, env=env, timeout=600, cwd=kt.ROOT)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    print('OFFER-KEYBOARD', json.dumps(out['results']))
    return out['results']


class TestOfferPayTap(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = run([kt.tap('Pay...', '0.0015'), kt.tap('Pay...', '0.0015', keyboard=False)])

    def test_o1_one_tap_with_the_keyboard_open(self):
        r = self.r[0]
        self.assertEqual(([['pay', 150000]], 0, True), ([c for c in r['calls'] if c[0] == 'pay'], r['movedBy'],
                                                         r['atPress']['held']), r)
        self.assertEqual((False, '', kt.HEIGHT), (r['kbOpenAfter'], r['stateAfter'], r['zoneAfter']), r)

    def test_o2_without_the_keyboard(self):
        r = self.r[1]
        self.assertEqual(([['pay', 150000]], False), ([c for c in r['calls'] if c[0] == 'pay'], r['atPress']['held']), r)
