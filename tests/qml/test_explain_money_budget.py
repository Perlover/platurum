"""Platurum, track explain-money-a (BR-156, brief acceptance 4, plan v2 §6 B1 + re-check E5): the budget of the
explanation windows — at most 3.0 "screens" (the content of the window's body over its visible height, design-v2 §1)
at the app's text size 150 % and the phone's font 1.0, on a 360 x 800 phone with its status bar (24) and navigation
bar (48), in EVERY language of the catalog and in English, in sat and in BTC; "Can send" and "Lightning" on the
3-channel wallet with one channel offline (the falsifier's wallet). "Can send" in trampoline mode (the extra item) is
measured and printed for every language, not asserted (the coordinator's answer 25.11, option (b)). The window is the real one (explain_money_scene.run_sheet) over maps recorded from the real
QEWallet over real channels.

Fonts: the image's fonts (Roboto) carry Latin, Cyrillic and Greek only. Every shown text is checked for missing
glyphs (QTextLayout, font fallback included). With EXPLAIN_PHONE_FONTS set to a directory with the phone's fonts (the
emulator's /system/fonts, copied by the track's tools and registered with QFontDatabase.addApplicationFont), every
language must be covered, else the cell fails. Without it the languages the image cannot draw are named by the cell
(a fixed list) and measured only with the phone's fonts (the report gives those numbers).
The bound 3.0 is the brief's; the cell prints every measured value.
"""
import json
import os

from .. import ElectrumTestCase
from .explain_money_scene import ROOT, record_maps, build_case, run_sheet
from .qt_util import create_qcoreapplication

BUDGET = 3.0
# the languages whose scripts the image's fonts lack (Arabic, Persian, Armenian, Japanese, Tamil, Thai, Chinese)
NOT_IN_IMAGE_FONTS = {'ar_SA', 'fa_IR', 'hy_AM', 'ja_JP', 'ta_IN', 'th_TH', 'zh_CN', 'zh_TW'}


def _langs():
    env = os.environ.get('EXPLAIN_BUDGET_LANGS')
    if env:
        return env.split(',')
    po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
    return ['en_UK'] + sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))


class TestBudget(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def test_at_most_three_screens(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); the window, its controls
        and the maps are the real ones"""
        fonts = os.environ.get('EXPLAIN_PHONE_FONTS')
        maps = record_maps(self, cases=('3',))
        _kit, qw = build_case(self, '3tramp')
        tramp = {'canSend': json.loads(json.dumps(qw.explainMoney('canSend', [])))}
        self.assertTrue(tramp['canSend']['trampoline'])
        langs = _langs()
        jobs = [dict(name='3', topic='canSend', maps=maps['3']), dict(name='3', topic='lightning', maps=maps['3'])]
        out = run_sheet(jobs, langs=langs, units=('sat', 'BTC'), setting=150, system=1.0, coverage=True,
                        fonts=[fonts] if fonts else None, timeout=1800)
        table, uncovered = {}, set()
        for r in out['runs']:
            screens = round(r['contentHeight'] / r['flickHeight'], 3)
            table[(r['lang'], r['unit'], r['topic'])] = screens
            if r['missing'] or (not fonts and r['lang'] in NOT_IN_IMAGE_FONTS):
                # (without the phone's fonts these scripts are drawn by other fonts than the phone's: printed only)
                uncovered.add(r['lang'])
                continue
            with self.subTest(lang=r['lang'], unit=r['unit'], topic=r['topic']):
                self.assertEqual(1.5, r['textScale'])
                self.assertEqual([], r['overflow'])
                self.assertLessEqual(screens, BUDGET)
        # "Can send" in trampoline mode (the item "Trampoline." and a row "does not add up"), every language in BTC:
        # MEASURED AND PRINTED, not asserted (the coordinator's answer 25.11, option (b): the excess is its own board
        # item; the assertion of acceptance 4 is the falsifier's wallet above)
        tr = run_sheet([dict(name='3tramp', topic='canSend', maps=tramp)], langs=langs, units=('BTC',),
                       setting=150, coverage=True, fonts=[fonts] if fonts else None, timeout=1800)['runs']
        print('B1 fonts=%s loaded=%s' % (fonts, out['loadedFonts']))
        for k in sorted(table):
            print('B1 %-6s %-4s %-9s %.3f%s' % (k + (table[k], '  (not the phone\'s fonts: not asserted)'
                                                          if k[0] in uncovered else '')))
        for t in sorted(tr, key=lambda t: -t['contentHeight'] / t['flickHeight']):
            print('B1 trampoline %-6s BTC canSend %.3f%s' % (t['lang'], t['contentHeight'] / t['flickHeight'],
                                                               '' if t['lang'] not in uncovered else '  (not the phone\'s fonts)'))
        if fonts:
            self.assertEqual(set(), uncovered)
        else:
            self.assertLessEqual(uncovered, NOT_IN_IMAGE_FONTS)
