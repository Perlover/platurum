"""Platurum, track explain-money-a (BR-156, plan v2 §6): the REAL explanation window (ExplainMoneySheet.qml on
M3BottomSheet) showing maps RECORDED from the real QEWallet.explainMoney over real channels (explain_money_scene.py:
the sample wallets of design-v2 mockups-v2/src/model.py — 0, 1, 3 with one offline, 7, backups only, rare states).

Where the expected values come from: the figures are the real QEWallet properties of the same wallet (what the page
under the window shows, recorded with the maps); the texts and the rules of what is shown are design-v2 4.3-4.5, 5.5,
§6 (written here by hand, English); the window's frame is design-v2 4.2.

- S1 the window draws the map unchanged (and a sub-line's numbers are never split between lines): its total is the figure on the page; the amounts shown in the block add up to
     it (Can send: counted rows - routing allowance; Lightning: the rows in Lightning; the footnote = the page's
     "Frozen"), in sat and in BTC (the digits parsed from the drawn texts).
- S2 what is shown by the case (lead, "no channels", backups row, "no channel takes part", allowance row, next step,
     the Lightning window's link and footnote).
- S3 one window: a second open from a row is ignored; the Lightning window's link replaces it with "Can send".
- W1 the window closes when the wallet changes (A5).
- F  the frame: in app.activeDialogs, back closes it; while it slides in a tap outside does not close it; a drag down
     on its header past a quarter closes it, a drag on its text does not; the jump link scrolls to the block; the
     block follows balanceChanged.
The scene cuts the factory app.explainMoney out of main.qml as text (linter part); everything else is behaviour.
"""
from .. import ElectrumTestCase
from .explain_money_scene import record_maps, run_sheet, digits, PHONE
from .qt_util import create_qcoreapplication

LEAD0 = 'Right now there is nothing to send over Lightning: there are no open channels.'
NONE = 'No channels. A channel is opened with “Open Channel”.'
PEER = 'The node lets no more through in one payment: a swap will not help here, only another channel will.'


class _Maps(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True
    _maps = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def maps(self):
        if _Maps._maps is None:
            _Maps._maps = record_maps(self)
        return _Maps._maps


class TestSheetDrawsTheMap(_Maps):

    async def test_s1_s2_every_case(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); the window, its controls
        and the maps are the real ones"""
        maps = await self.maps()
        jobs = [dict(name=c, topic=t, maps=maps[c]) for c in maps for t in ('canSend', 'lightning')]
        out = run_sheet(jobs, units=('sat', 'BTC'))
        self.assertEqual(len(jobs) * 2, len(out['runs']))
        for r in out['runs']:
            fig = maps[r['job']]['figures']
            with self.subTest(case=r['job'], topic=r['topic'], unit=r['unit']):
                self.assertEqual([], r['overflow'])
                self.assertEqual(digits(r['total']['texts'][1]), fig[r['topic']])
                # a number of a sub-line is never split between lines: its groups are joined by U+00A0 (the phone,
                # Tamil in BTC: «0.00 / 004 000»)
                for x in r['rows']:
                    for sub in x['texts'][2:]:
                        self.assertNotRegex(sub, r'\d \d', sub)
                # an amount in a sentence keeps its unit on its line (the phone, Tamil: «0.00 999 831» / «BTC வரை.»)
                for sentence in (r['lead']['text'], r['next']['text'], r['link']['text'], r['foot']['text']):
                    self.assertNotRegex(sentence, r'\d (sat|BTC)', sentence)
                rows = r['rows']
                if r['topic'] == 'canSend':
                    self.assertEqual('Can send', r['title'])
                    counted = [x for x in rows if x['texts'][1] not in ('not counted', 'not included', 'does not add up')]
                    if counted:
                        fee = digits(r['fee']['texts'][1])
                        self.assertEqual(fig['canSend'], sum(digits(x['texts'][1]) for x in counted) - fee)
                    else:
                        self.assertFalse(r['fee']['visible'])
                    self.assertEqual(len(maps[r['job']]['canSend']['rows']), len(rows))
                else:
                    self.assertEqual('Lightning', r['title'])
                    inl = [x for x in rows if x['texts'][1] != 'not included']
                    self.assertEqual(fig['lightning'], sum(digits(x['texts'][1]) for x in inl))
                    marked = [x for x in inl if len(x['texts']) > 2 and ('frozen by you' in x['texts'][2]
                                                                         or 'trampoline' in x['texts'][2])]
                    self.assertEqual(fig['frozen'], sum(digits(x['texts'][1]) for x in marked))
                    self.assertEqual(fig['frozen'] > 0, r['foot']['visible'])
                    if fig['frozen']:
                        self.assertEqual(fig['frozen'], digits(r['foot']['text'].split('(')[1].split(')')[0]))
                    self.assertEqual(fig['canSend'] < fig['lightning'], r['link']['visible'])
                self.check_case(r)

    def check_case(self, r):
        case, send = r['job'], r['topic'] == 'canSend'
        lead, nxt = r['lead']['text'], r['next']
        if case in ('0', 'backups'):
            if send:
                self.assertEqual(LEAD0, lead)
                self.assertEqual(case == '0', r['none']['visible'])
                self.assertFalse(r['next']['visible'])
            self.assertEqual(case == 'backups', r['backups']['visible'])
            if case == 'backups':
                self.assertEqual('Channel backups: 2', r['backups']['texts'][0])
            self.assertEqual(0, len(r['rows']))
            return
        self.assertFalse(r['none']['visible'])
        if not send:
            self.assertTrue(lead.endswith('its row below says whether it is still in.'), lead)
            return
        self.assertTrue(lead.startswith('At most '), lead)
        self.assertFalse(r['allOut']['visible'])
        if case == '1':
            self.assertEqual(PEER, nxt['text'])
        elif case in ('3', '7'):
            self.assertTrue(nxt['text'].startswith('Once regtest-carol is back online: up to '), nxt['text'])
        else:
            self.assertFalse(nxt['visible'])   # rare: mixed codes, no advice
            subs = {x['texts'][0]: x['texts'][1:] for x in r['rows']}
            self.assertEqual('not included', subs['regtest-henry'][0])
            self.assertTrue(subs['regtest-henry'][1].startswith('closing, already out of Lightning · ≈ '))
            self.assertEqual('not counted', subs['regtest-leo'][0])
            self.assertTrue(subs['regtest-leo'][1].startswith('closing, still in Lightning for now · you have '))
            self.assertEqual('not counted', subs['regtest-ivan'][0])
            self.assertTrue(subs['regtest-ivan'][1].startswith('opening, waiting for confirmations · you have'))
            self.assertTrue(subs['regtest-judy'][1].startswith('you have '))
            self.assertTrue(subs['regtest-judy'][1].endswith('; the node lacks the channel fee, only small payments pass'))
            self.assertEqual('0 ' + r['unit'], subs['regtest-kate'][0])
            self.assertTrue(subs['regtest-kate'][1].endswith('; every slot for payments in flight is taken'))


class TestOneWindow(_Maps):

    async def test_s3_w1_and_the_frame(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); the window, its controls
        and the maps are the real ones"""
        maps = await self.maps()
        h = PHONE['height']
        jobs = [
            dict(name='3', topic='lightning', maps=maps['3'],
                 actions=[{'do': 'again', 'topic': 'canSend'}, {'do': 'link'}, {'do': 'state'}]),
            dict(name='3', topic='canSend', maps=maps['3'], actions=[{'do': 'wallet'}, {'do': 'state'}]),
            dict(name='3', topic='canSend', maps=maps['3'], actions=[{'do': 'back'}, {'do': 'state'}]),
            dict(name='3', topic='canSend', maps=maps['3'], actions=[{'do': 'reopen', 'topic': 'canSend'}]),
            dict(name='3', topic='canSend', maps=maps['3'],
                 actions=[{'do': 'drag', 'from': [180, 400], 'to': [180, 700]}]),   # on the text: scrolls
            dict(name='3', topic='canSend', maps=maps['3'],
                 actions=[{'do': 'drag', 'from': [180, 97], 'to': [180, 97 + 400]}]),   # on the handle: closes
            dict(name='3', topic='canSend', maps=maps['3'], actions=[{'do': 'jump'}]),
            dict(name='3', topic='canSend', maps=maps['3'], actions=[{'do': 'balance'}]),
        ]
        out = run_sheet(jobs)
        runs = out['runs']
        # S3: a row's second open is ignored; the link replaces the window with "Can send"
        self.assertEqual({'same': True}, runs[0]['after'][0])
        self.assertEqual({'replaced': True, 'topic': 'canSend'}, runs[0]['after'][1])
        # W1: another wallet closes the window
        self.assertFalse(runs[1]['after'][1]['visible'])
        self.assertFalse(runs[1]['after'][1]['alive'])
        # F: in activeDialogs; back closes it
        self.assertEqual(1, runs[2]['activeDialogs'])
        self.assertEqual({'n': 0}, runs[2]['after'][0])
        self.assertFalse(runs[2]['after'][1]['visible'])
        # F: while it slides in, a tap outside does not close it (Popup.CloseOnPressOutside = 1, CloseOnEscape = 16)
        self.assertEqual({'entering': True, 'closePolicy': 16}, runs[3]['after'][0])
        self.assertEqual(17, runs[3]['closePolicy'])   # opened: a tap outside closes
        # F: a drag on the text keeps it open, a drag down on its header closes it
        self.assertEqual(80, runs[4]['sheetY'])   # 800 - status 24 - 56: the header starts at y 80, the handle at 96
        self.assertTrue(runs[4]['after'][0]['visible'])
        self.assertFalse(runs[5]['after'][0]['visible'])
        # F: the jump link puts the block at the top (or scrolls to the end)
        self.assertEqual(min(runs[6]['nowY'], runs[6]['contentHeight'] - runs[6]['flickHeight']),
                         runs[6]['after'][0]['contentY'])
        # F: balanceChanged asks the wallet again, with the order of the opening
        ids = [x['id'] for x in maps['3']['canSend']['rows']]
        self.assertEqual([['canSend', []], ['canSend', ids]], runs[7]['callsAfter'])
        self.assertEqual(h, runs[0]['windowHeight'])
