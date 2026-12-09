"""Platurum, track rtl-mirror (BR-138; check v2 N2): the overflow menu of a page's top app bar opens at the bar's end —
at the right in English, at the left in the mirrored app (Arabic, Persian). The four pages with an overflow menu
(ChannelDetailsPage, TxDetailsPage, WalletDetailsPage, AddressDetailsPage) place it with the same binding; the cell
measures it on one real page.

The scene is the one of test_qml_channel_page_scroll (the REAL ChannelDetailsPage over a stand-in of ChannelDetails and
stand-ins of Config, Daemon and the window's `app`, 360 dp wide), its stand-in Config given `layoutRightToLeft`, its
window given the two LayoutMirroring lines CUT OUT of main.qml as text (linter part). The page's overflow menu (an
M3Menu among the page's resources) is opened and its x read.

Where the expected values come from (outside the code under test): the window's width 360 and the bar's end margin of
8 dp (Material 3: the menu 8 dp from the edge), written here by hand: English x = 360 - width - 8, mirrored x = 8.
"""
import json
import os
import subprocess
import sys
import unittest

from .explain_money_scene import mirror_from_main_qml
from .test_qml_channel_page_scroll import _DRIVER, M3, ROOT


def _driver(rtl):
    script = _DRIVER
    for old, new in (
            ("    def m3Theme(self): return 'light'\n",
             "    def m3Theme(self): return 'light'\n"
             "    @pyqtProperty(bool, constant=True)\n    def layoutRightToLeft(self): return %s\n" % rtl),
            ('    visible: true\n', '    visible: true\n' + mirror_from_main_qml() + '\n'),
            ('    function during() {', r'''    function menuGeometry() {
        var menus = []
        var all = []
        for (var k = 0; k < page.data.length; k++) all.push(page.data[k])
        for (var c = 0; c < page.contentData.length; c++) all.push(page.contentData[c])
        for (var i = 0; i < all.length; i++) {
            var d = all[i]
            if (d && typeof d.open === 'function' && d.contentItem !== undefined && d.closePolicy !== undefined
                    && menus.indexOf(d) < 0)
                menus.push(d)
        }
        var m = menus[0]
        m.open()
        return JSON.stringify({ count: menus.length, x: m.x, width: m.width, windowWidth: app.width,
                                mirrored: app.contentItem.LayoutMirroring.enabled })
    }
    function during() {'''),
            ("print('JSON ' + json.dumps({'first': first, 'during': second, 'said': said[-20:]}), flush=True)",
             "spin(300)\nmenu = json.loads(w.menuGeometry())\n"
             "print('JSON ' + json.dumps({'menu': menu, 'said': said[-20:]}), flush=True)"),
    ):
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    return script


def run(rtl):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _driver(rtl), M3, ROOT], capture_output=True, text=True, env=env,
                          timeout=300, cwd=ROOT)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: %r' % (out['error'],))
    return out['menu']


class TestOverflowMenuAtTheBarsEnd(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.en, cls.ar = run(False), run(True)

    def test_english_at_the_right(self):
        self.assertEqual((1, False, 360), (self.en['count'], self.en['mirrored'], self.en['windowWidth']))
        self.assertGreater(self.en['width'], 0)
        self.assertAlmostEqual(360 - self.en['width'] - 8, self.en['x'], delta=0.5)

    def test_mirrored_at_the_left(self):
        self.assertEqual((1, True), (self.ar['count'], self.ar['mirrored']))
        self.assertAlmostEqual(8, self.ar['x'], delta=0.5)


if __name__ == '__main__':
    unittest.main()
