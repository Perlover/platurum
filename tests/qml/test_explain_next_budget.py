"""Platurum, track explain-next (BR-164; brief acceptance 7, design-v2 §8 with §13 p.1): the budget of the two new
sheets — at most 4.0 "screens" (the content of the window's body over its visible height) at the app's text size
150 % and the phone's font 1.0, on a 360 x 800 phone with its status / navigation bars, in EVERY language of the
catalogue and in English, in sat and in BTC (the guard cell of the first batch, test_explain_money_budget.py, for the
topics 'pay' and 'onchain').

Jobs: 'pay' on the wallets of design §8 with 0, 1 and 3 channels (the falsifier's: carol offline), no network, an
invoice too large even with carol back, a fallback address (S = A), a wallet without Lightning paying to the fallback
address (short.noln, plan v1 B; added in review round 1, B5), an on-chain invoice (and with unconfirmed coins);
'onchain' from the home screen, with unconfirmed coins, the first day. 7 channels (beyond the falsifier, design §8
and A4: «many — the list scrolls») is measured and printed, not held. The window is the real one
(explain_next_scene.run_pay_sheet), the maps recorded from the real objects.

Fonts: as the first batch's cell — with EXPLAIN_PHONE_FONTS (the emulator's /system/fonts) every language must be
covered; without it the languages the image's fonts cannot draw are printed only.
The coordinator's exception (02:35, the owner's word 25.11 «пускай будет больше»: a window may be longer, the guard
only stops SILENT growth; texts are not cut for it): the sheet 'pay' is held at <= 4.5 in ta_IN and hy_AM (PAY_LONG),
every other language / unit / job at <= 4.0. Measured on e417c96a5 + this track's working diff with the phone's
fonts (.apk-build/evidence/explain-next/logs/b2-budget.log): ta_IN BTC «3» 4.359, «low» 4.346, «both» 4.234, ta_IN
sat «3» 4.127, hy_AM BTC «3» 4.156, «low» 4.156 — the cell prints its own values (lines «B2 exception»).
Also printed (design §13 p.2, not held): at 150 % in RU and EN sat, where the answer (the last line of the next step,
else «Short by») ends, against the body's visible height.
"""
import os

from .. import ElectrumTestCase
from .explain_next_scene import record_pay, record_onchain, run_pay_sheet
from .qt_util import create_qcoreapplication
from .test_explain_money_budget import BUDGET, NOT_IN_IMAGE_FONTS, _langs

PAY_JOBS = ('3', '1', '0', 'net', 'low', 'both', 'noln', 'chain', 'chainUnconf')
ONCHAIN_JOBS = ('home', 'unconf', 'first')
PRINTED_ONLY = ('7',)
# the coordinator's exception for the sheet 'pay' (see the docblock)
PAY_LONG = {'ta_IN', 'hy_AM'}
PAY_LONG_BUDGET = 4.5


class TestBudget(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def test_at_most_four_screens(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); the window, its controls
        and the maps are the real ones"""
        fonts = os.environ.get('EXPLAIN_PHONE_FONTS')
        jobs = []
        for n in PAY_JOBS + PRINTED_ONLY:
            r = record_pay(self, n)
            self.assertTrue(r['pay']['map']['code'].startswith('short.'), (n, r['pay']['map']['code']))
            jobs.append(dict(name=n, topic='pay', maps=r['maps'], pay=r['pay']))
        for n in ONCHAIN_JOBS:
            jobs.append(dict(name=n, topic='onchain', maps=record_onchain(self, n)['maps']))
        langs = _langs()
        out = run_pay_sheet(jobs, langs=langs, units=('sat', 'BTC'), setting=150, system=1.0, coverage=True,
                            fonts=[fonts] if fonts else None, timeout=3000)
        table, uncovered = {}, set()
        for r in out['runs']:
            screens = round(r['contentHeight'] / r['flickHeight'], 3)
            table[(r['lang'], r['unit'], r['job'], r['topic'])] = screens
            if r['lang'] in ('ru_RU', 'en_UK') and r['unit'] == 'sat' and r['topic'] == 'pay':
                print('B2 answer %-6s %-12s ends at %.0f of the first screen %.0f' % (
                    r['lang'], r['job'], r['pay']['answerBottom'], r['pay']['flickHeight']))
            if r['missing'] or (not fonts and r['lang'] in NOT_IN_IMAGE_FONTS):
                uncovered.add(r['lang'])
                continue
            if r['job'] in PRINTED_ONLY:
                continue
            bound = PAY_LONG_BUDGET if r['topic'] == 'pay' and r['lang'] in PAY_LONG else BUDGET
            if bound != BUDGET and screens > BUDGET:
                print('B2 exception %-6s %-4s %-12s %.3f (held at %.1f)' % (r['lang'], r['unit'], r['job'], screens, bound))
            with self.subTest(lang=r['lang'], unit=r['unit'], job=r['job'], topic=r['topic']):
                self.assertEqual(1.5, r['textScale'])
                self.assertEqual([], r['overflow'])
                self.assertLessEqual(screens, bound)
        print('B2 fonts=%s loaded=%s' % (fonts, out['loadedFonts']))
        for k in sorted(table):
            lang, unit, job, topic = k
            print('B2 %-6s %-4s %-8s %-12s %.3f%s%s' % (lang, unit, topic, job, table[k],
                                                      '  (printed only)' if job in PRINTED_ONLY else '',
                                                      '  (not the phone\'s fonts: not asserted)' if lang in uncovered
                                                      else ''))
        self.assertEqual(len(jobs) * len(langs) * 2, len(table))
        if fonts:
            self.assertEqual(set(), uncovered)
        else:
            self.assertLessEqual(uncovered, NOT_IN_IMAGE_FONTS)
