"""Platurum, track rtl-mirror (BR-128, BR-138; plan v2 C5, check v2 N1): the ⓘ window of Lightning in Persian — the
first paragraph that starts with an amount ("400 000 sat …", the board's 08.12 finding) is laid out right to left with
the amount kept "digits, then unit", the rows are mirrored, and an amount alone in a row keeps its grey unit.

The scene is the shared one of the explanation windows (explain_money_scene: the REAL ExplainMoneySheet.qml with
M3BottomSheet, the real QEConfig, the app's translator over the shipped catalog, the window's two LayoutMirroring lines
cut out of main.qml as text — a linter part) over the maps recorded from the real QEWallet.explainMoney of a wallet
with one channel; `rtl='fa_IR'` starts it as the app starts in Persian (QEConfig mirrors, the translations get the
right-to-left mark), in its own subprocess.

Where the expected values come from (outside the code under test): the direction of a text by Python's unicodedata (its
first strong character); the marks U+200F / U+2066 / U+2069 and the grey unit's markup ('<font color=…>sat</font>' at
the end of the amount, the form ExplainMoneySheet draws in English) are literals; the English run of the same maps
records where each part of a row stands today.

Behaviour:
- TestLeadParagraph: in Persian the first paragraph starts right to left (U+200F, a strong right-to-left character) and
  its amount is one left-to-right isolate (U+2066 … U+2069) with the digits before the unit; in English neither mark.
- TestRowsAlone (N1): every amount alone in a row and the total end with the grey unit in Persian as in English (the
  suffix test of _alone still finds its unit) and carry no isolate; an amount without its unit fails (fix round 1).
- TestSentenceIsolate (fix round 1): M3Theme.isolated of a literal, and the routing allowance sentence of "Can send"
  drawn "digits, then unit" in Persian and English (its own docblock).
- TestRowsMirrored: a row's name and its amount swap sides: in English the name ends left of the amount, in Persian
  the name starts right of the amount.
"""
import unicodedata

from .. import ElectrumTestCase

from .explain_money_scene import record_maps, run_sheet
from .qt_util import create_qcoreapplication

RLM, LRI, PDI = '‏', '⁦', '⁩'
GREY_UNIT = '">sat</font>'


def _first_strong(text):
    return next((unicodedata.bidirectional(c) for c in text if unicodedata.bidirectional(c) in ('L', 'R', 'AL')), '')


class _Runs(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True
    _out = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def runs(self):
        if _Runs._out is None:
            maps = record_maps(self, cases=('1',))
            jobs = [dict(name='1', topic=t, maps=maps['1']) for t in ('lightning', 'canSend')]
            fa = run_sheet(jobs, langs=('fa_IR',), rtl='fa_IR')
            en = run_sheet(jobs)
            _Runs._out = {'fa': {r['topic']: r for r in fa['runs']}, 'en': {r['topic']: r for r in en['runs']}}
        return _Runs._out


class TestLeadParagraph(_Runs):

    async def test_persian(self):
        runs = await self.runs()
        lead = runs['fa']['lightning']['lead']['text']
        self.assertTrue(lead.startswith(RLM), lead[:40])
        self.assertEqual('R', _first_strong(lead))
        self.assertIn(LRI, lead)
        amount = lead[lead.index(LRI) + 1:lead.index(PDI)]
        self.assertRegex(amount, r'^[0-9][0-9\u00a0 ]*[\u00a0 ]sat$')

    async def test_english(self):
        runs = await self.runs()
        lead = runs['en']['lightning']['lead']['text']
        self.assertFalse(any(c in lead for c in (RLM, LRI, PDI)), lead)


class TestRowsAlone(_Runs):

    async def test_grey_unit_kept(self):
        runs = await self.runs()
        for lang in ('en', 'fa'):
            for topic in ('lightning', 'canSend'):
                r = runs[lang][topic]
                rows = [x for x in r['rows'] if x['visible']] + [r['total']]
                self.assertGreater(len(rows), 1)
                for x in rows:
                    amount = x['markup'][1]
                    with self.subTest(lang=lang, topic=topic, amount=amount):
                        if 'sat' in amount:
                            self.assertTrue(amount.endswith(GREY_UNIT), amount)
                        else:
                            self.fail(f'an amount without its unit: {amount!r}')
                        self.assertNotIn(LRI, amount)
                        self.assertNotIn(PDI, amount)


class TestSentenceIsolate(_Runs):
    """(fix round 1, review A F2 / review B F1) the isolate QML puts around a figure it glues to its unit inside a
    sentence (M3Theme.isolated): in Persian it gives the literal's LRI … PDI, in English the literal; and the sentence
    of the "Can send" window that carries one — the routing allowance, «Up to %1% (from %2) …», %2 the floor with its
    unit — is drawn "digits, then unit" in both languages (the x of the digits left of the x of «sat», on one line, by a
    twin TextEdit's positionToRectangle): without the isolate the Persian sentence draws «sat» left of the digits"""

    async def test_the_isolate_of_a_literal(self):
        runs = await self.runs()
        self.assertEqual(LRI + '381 188 sat' + PDI, runs['fa']['canSend']['isolatedProbe'])
        self.assertEqual('381 188 sat', runs['en']['canSend']['isolatedProbe'])

    async def test_the_routing_allowance_reads_digits_then_unit(self):
        runs = await self.runs()
        for lang in ('fa', 'en'):
            orders = runs[lang]['canSend']['itemOrders']
            with self.subTest(lang=lang):
                self.assertEqual(1, len(orders), orders)
                o = orders[0]
                self.assertRegex(o['figure'], r'^[0-9]{2,}[\u00a0 ]sat$')
                self.assertEqual(o['digits'][1], o['unit'][1], o)
                self.assertLess(o['digits'][0], o['unit'][0], o)
        # (the Persian sentence is laid out right to left: its first strong character is a right-to-left one)
        self.assertIn(_first_strong(runs['fa']['canSend']['itemOrders'][0]['text']), ('R', 'AL'))


class TestRowsMirrored(_Runs):

    async def test_name_and_amount_swap_sides(self):
        runs = await self.runs()
        for topic in ('lightning', 'canSend'):
            en, fa = runs['en'][topic]['total'], runs['fa'][topic]['total']
            self.assertLess(en['edges'][0][1], en['edges'][1][0] + 1, en)
            self.assertGreater(fa['edges'][0][0], fa['edges'][1][1] - 1, fa)
