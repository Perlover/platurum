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
     block follows balanceChanged; real taps: the close button closes it, a tap on the scrim closes it once it is
     open, not while it slides in.
- N  without the block (explainMoney's error path, plan v2 D2): no figure of the wallet anywhere.
- T  (linter) the window's title and total say the word of the page row it explains, in every language.
The scene cuts the factory app.explainMoney out of main.qml as text (linter part); everything else is behaviour.
"""
import importlib.util
import json
import os
import re
import unittest

from electrum.gui.qml import qewallet as qewallet_module

from .. import ElectrumTestCase
from .explain_money_scene import record_maps, run_sheet, digits, build_case, PHONE, ROOT, CAROL
from .qt_util import create_qcoreapplication

LEAD0 = 'Right now there is nothing to send over Lightning: there are no open channels.'
NONE = 'No channels. A channel is opened with “Open Channel”.'
PEER = 'The node lets no more through in one payment: a swap will not help here, only another channel will.'
BAL = 'A larger invoice needs another channel or a swap.'
ALLOUT = 'Right now no channel takes part.'
_NUMBER = r'\d[\d.\u00a0 ]*\d|\d'


def numbers(text):
    """the amounts a drawn text shows, in sat (sat: '101 000'; BTC with 8 decimals: '0.00 101 000' -> 101000)"""
    return [digits(t) for t in re.findall(_NUMBER, text)]


def skeleton(text):
    """the words of a drawn text with every amount replaced by #"""
    return re.sub(_NUMBER, '#', text)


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
                    marked = [x for x in inl if len(x['texts']) > 2 and 'frozen by you' in x['texts'][2]]
                    self.assertEqual(fig['frozen'], sum(digits(x['texts'][1]) for x in marked))
                    self.assertEqual(fig['frozen'] > 0, r['foot']['visible'])
                    if fig['frozen']:
                        self.assertEqual(fig['frozen'], digits(r['foot']['text'].split('(')[1].split(')')[0]))
                    self.assertEqual(fig['canSend'] < fig['lightning'], r['link']['visible'])
                    # BR-273 (amounts-tile D4, S7): the last row «Can receive: N ›» always, N the page's «Can receive»
                    # figure — BR-540 (receive-parts-ui D1, D2, T1): M (QEWallet.lightningCanReceiveParts, recorded
                    # beside the maps), «≈» before it while it is above X
                    self.assertEqual((True, True), (r['receiveLink']['visible'], r['receiveLinkText']['visible']))
                    self.assertEqual(fig['canReceiveParts'], digits(r['receiveLinkText']['text']))
                    lead = 'Can receive: ≈ ' if fig['canReceiveParts'] > fig['canReceive'] else 'Can receive: '
                    self.assertTrue(r['receiveLinkText']['text'].replace('\u00a0', ' ').startswith(lead),
                                    r['receiveLinkText'])
                if r['topic'] == 'canSend':   # (a part of the "Lightning" window only)
                    self.assertFalse(r['receiveLink']['visible'])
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
        self.assertEqual(case == '1off', r['allOut']['visible'])
        if case == '1':
            self.assertEqual(PEER, nxt['text'])
        elif case in ('3', '7'):
            self.assertTrue(nxt['text'].startswith('Once regtest-carol is back online: up to '), nxt['text'])
        elif case == '1off':
            # design-v2 5.5, every channel out (review B, I2): an open channel exists, so the ordinary first sentence
            # (D8) — 0, then the whole Lightning balance less, of the Lightning balance (carol's side, the scene's
            # input) —, "no channel takes part", no allowance row, the next step names the offline channel
            carol = CAROL['local_msat'] // 1000
            self.assertNotEqual(LEAD0, lead)
            self.assertEqual([0, carol, carol], numbers(lead))
            self.assertEqual(ALLOUT, r['allOut']['text'])
            self.assertTrue(nxt['text'].startswith('Once regtest-carol is back online: up to '), nxt['text'])
        elif case == 'inflight':
            # review A, F2: the reserve holds the side WITHOUT the payment in flight; the sub-line says so and its
            # terms do not contradict (L - P <= R). The scene's inputs: 101 000 sat, the payment 100 000, reserve 1 000
            (row,) = r['rows']
            sub = row['texts'][2]
            self.assertEqual('you have # − in flight #, no more than the reserve #', skeleton(sub), sub)
            L, P, R = numbers(sub)
            self.assertEqual((101_000, 100_000, 1_000), (L, P, R))
            self.assertLessEqual(L - P, R)
            self.assertEqual(0, digits(row['texts'][1]))
            self.assertEqual(BAL, nxt['text'])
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
            dict(name='3', topic='canSend', maps=maps['3'], actions=[{'do': 'tapClose'}]),
            dict(name='3', topic='canSend', maps=maps['3'], actions=[{'do': 'tap', 'at': [180, 40]}]),   # the scrim
            dict(name='3', topic='canSend', maps=maps['3'],
                 actions=[{'do': 'reopenTap', 'topic': 'canSend', 'at': [180, 40]}]),
            # BR-273 (amounts-tile D4, S7): the «Can receive» link replaces the "Lightning" window by "Can receive"
            dict(name='3', topic='lightning', maps=maps['3'], actions=[{'do': 'receiveLink'}, {'do': 'state'}]),
        ]
        out = run_sheet(jobs)
        runs = out['runs']
        self.assertEqual({'replaced': True, 'topic': 'canReceive'}, runs[-1]['after'][0])
        st = runs[-1]['after'][1]
        self.assertEqual((False, 1, 'canReceive', True), (st['visible'], st['n'], st['top'], st['topIsCurrent']))
        # S3: a row's second open is ignored; the link replaces the window with "Can send", and the replaced one is
        # closed: exactly one window open, the new one (review B, I4)
        self.assertEqual({'same': True}, runs[0]['after'][0])
        self.assertEqual({'replaced': True, 'topic': 'canSend'}, runs[0]['after'][1])
        st = runs[0]['after'][2]
        self.assertEqual((False, 1, 'canSend', True), (st['visible'], st['n'], st['top'], st['topIsCurrent']))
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
        # F (review B, I7), real taps: the close button closes it; a tap on the scrim (above the sheet, which starts
        # at y 80) closes it once it is open; the same tap while it slides in leaves it open
        self.assertEqual((False, 0), (runs[8]['after'][0]['visible'], runs[8]['after'][0]['n']))
        self.assertEqual((False, 0), (runs[9]['after'][0]['visible'], runs[9]['after'][0]['n']))
        t = runs[10]['after'][0]
        self.assertEqual((True, True, True, 1), (t['enteringAtTap'], t['visible'], t['opened'], t['n']))


class TestWithoutTheBlock(_Maps):
    """N (review A F1, review B T2; plan v2 D2): when QEWallet.explainMoney cannot build the block, the window states
    no figure of the wallet. With {} (its answer for "Lightning" then, and when even the general part fails): no first
    sentence, no "Your figures" link, no block, no example, no routing allowance item — no amount at all. With the
    general part alone (the real QEWallet whose map code fails, Q9's stand-in, at the default fee): the example and the
    allowance item from the core, as test_explain_money.TestFeeSettingInTheWindow computes them by hand."""

    async def test_empty_and_the_general_part_alone(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); the window, its controls
        and the map are the real ones"""
        def boom(*a, **kw):
            raise RuntimeError('explain')
        _kit, qw = build_case(self, '3')
        saved = qewallet_module.explain_can_send
        qewallet_module.explain_can_send = boom
        try:
            general = json.loads(json.dumps(qw.explainMoney('canSend', [])))
        finally:
            qewallet_module.explain_can_send = saved
        jobs = [dict(name='empty', topic='canSend', maps={}), dict(name='empty', topic='lightning', maps={}),
                dict(name='general', topic='canSend', maps={'canSend': general})]
        out = run_sheet(jobs, units=('sat', 'BTC'), keep_texts=True)
        self.assertEqual(6, len(out['runs']))
        for r in out['runs']:
            texts = [t['text'] for t in r['textsKept']]
            with self.subTest(job=r['job'], topic=r['topic'], unit=r['unit']):
                self.assertEqual((False, False, False), (r['lead']['visible'], r['jump']['visible'], r['now']['visible']))
                self.assertEqual([], [t for t in texts if 'BTC' in t])
                amounts = sorted(n for t in texts if re.search(r'\bsat\b', t) for n in numbers(t))
                if r['job'] == 'empty':
                    self.assertEqual([], amounts)
                    self.assertEqual([], [t for t in texts if t.startswith(('Routing allowance', 'Example'))])
                else:
                    # the allowance item "up to 1% (from 10 sat)" and the example: A 300 000, B 199 880, the
                    # allowance 4 950, the total 494 930, with a Lightning balance of 715 700 (design-v2 6)
                    self.assertEqual(sorted([1, 10, 300_000, 199_880, 4_950, 494_930, 715_700]), amounts)


class TestTheWindowSaysThePageWord(unittest.TestCase):
    """T (review B, T1): the window's title and its total say the word of the page row it explains (Thai showed
    Electrum's word under a page row the fork pins to "Lightning"). An empty entry in both contexts shows the same
    Electrum text (looked up by its msgid), so the fork entries of ExplainMoney| and the page's context must be equal,
    in every language: ExplainMoney| ↔ BalanceDetails| for "Lightning", "Can send", "Can receive" (the wallet's
    windows), ExplainMoney| ↔ ChannelDetails| for "Can send", "Can receive", "Capacity", "Local balance" (a channel's
    windows; explain-money-b plan v2 E10). (Part A's fix round 1 had let four languages keep a shorter "Can send"
    title to stay within 3.0 screens; explain-money-b, the coordinator's amendment 25.11, made the budget a 3.5 guard
    and gave those four the page's word too: the set of exceptions below is empty.)"""
    SHORTER_IN_THE_WINDOW = set()

    def test_same_word_as_the_page_row(self):
        """linter (reads the shipped catalogue as text, through the shipped i18n_tool's parser)"""
        spec = importlib.util.spec_from_file_location(
            'i18n_tool_t', os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'i18n_tool.py'))
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        # (the page's context, the word): BalanceDetails for the wallet's windows; BR-163 (explain-money-b plan v2
        # E10): ChannelDetails for the channel's windows, which share the window titles "Can send" / "Can receive"
        pairs = [('BalanceDetails|', 'Lightning'), ('BalanceDetails|', 'Can send'), ('BalanceDetails|', 'Can receive'),
                 ('ChannelDetails|', 'Can send'), ('ChannelDetails|', 'Can receive'), ('ChannelDetails|', 'Capacity'),
                 ('ChannelDetails|', 'Local balance')]
        differ = {pair: set() for pair in pairs}
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        for lang in langs:
            shown = {(e.ctx, e.id): e.strs.get(0, '') for e in tool.parse_po(os.path.join(po, lang + '.po'))[1]
                     if not e.obsolete and e.translated()}
            for (ctx, word), langs_differ in differ.items():
                if shown.get(('ExplainMoney|', word), '') != shown.get((ctx, word), ''):
                    langs_differ.add(lang)
        self.assertEqual(34, len(langs))
        self.assertEqual(set(), differ[('BalanceDetails|', 'Lightning')])
        self.assertEqual(self.SHORTER_IN_THE_WINDOW, differ[('BalanceDetails|', 'Can send')])
        self.assertEqual(set(), differ[('BalanceDetails|', 'Can receive')])
        self.assertEqual(self.SHORTER_IN_THE_WINDOW, differ[('ChannelDetails|', 'Can send')])
        self.assertEqual(set(), differ[('ChannelDetails|', 'Can receive')])
        self.assertEqual(set(), differ[('ChannelDetails|', 'Capacity')])
        self.assertEqual(set(), differ[('ChannelDetails|', 'Local balance')])
