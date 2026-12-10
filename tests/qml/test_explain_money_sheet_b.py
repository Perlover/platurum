"""Platurum, track explain-money-b (BR-163, BR-171; plan v2 D7-D9, re-check R3): the REAL explanation window
(ExplainMoneySheet.qml) for "Can receive" and for the four fields of a channel's page, over maps RECORDED from the real
QEWallet over real channels (explain_money_scene.record_maps / record_wallet), and (track trampoline-ui, BR-192) the
windows over maps the core gives in its trampoline mode.

Where the expected values come from: the figures are the real QEWallet properties recorded with the maps (what the
page under the window shows) and the channels' own available_to_spend (in the recorded map); the texts and the rules of
what is shown are design-v2 4.3-4.4, 5.2, §6 and plan v2 D7-D9 (written here by hand, English); the numbers of the
made-up example are design-v2 §6 (model.py EX_RECV). Drawn amounts are parsed back from the texts (sat / BTC, msat
decimals) by msat() below — the inverse of the formatter, not the formatter.

- S-r  "Can receive" in every recorded case, sat and BTC: the total is the page's figure, it is the largest row and that
       row is marked once; the Lightning-only parts and the send-only parts are hidden; the five items; the example;
       the words of the rows out of the calculation (receive: "the node has"); {} still draws the example. BR-293: with
       no open channel (none at all, channel backups only, one channel still opening, channels closing only) the
       first sentence is its own, without "up to 0 sat".
- S-ch the channel windows: title, the first sentence by the status (the reason word for offline, connecting, opening,
       frozen, frozen for receiving), the card (rows by the hold; drawn amounts == the map's exact msat;
       side − in flight − reserve − fees = by balance; the total == the page's figure), the line under it; the
       closing note; no part of the wallet's windows. Review round 1: every window asked the wallet for ITS channel
       (the calls the scene's FakeWallet records; review B finding 3); the 'below' card's sentence of a channel whose
       payment in flight took all it could give (mia: 101 000 − 100 000 = 1 000, the reserve 1 000; review B finding
       5); a channel backup's two windows with ⓘ: the backup sentence, no card (review A finding 3, B finding 4).
- C-render (track trampoline-ui, BR-192, brief acceptance 6; it replaces S-t of BR-171): over the maps the real QEWallet
       records while the core has no map of the network (its trampoline mode: every peer a trampoline node — the map
       says trampoline: true —, or bob's channel reported 'tramp' / 'tramp_other'), in English and Russian, no drawn
       text of the windows "Can send", "Lightning" and of bob's channel fields has the word, there is no item
       "Trampoline.", and "Can send" draws its example (300 000 + 199 880 − 4 950 = 494 930, design-v2 §6).
The scene cuts the factory app.explainMoney out of main.qml as text (linter part); everything else is behaviour.
"""
import json
import re


from .. import ElectrumTestCase
from .explain_money_scene import record_maps, record_wallet, run_sheet, digits, build_case
from .qt_util import create_qcoreapplication

_NUMBER = r'\d[\d.  ]*\d|\d'
EX_RECV = [398_700, 402_700, 4_000, 149_700, 151_200, 1_500, 398_700, 548_400]   # design-v2 §6, model.py EX_RECV
ITEMS_RECV = ["The node's side.", 'Reserve and channel fees.', 'Limit per payment.', 'One channel.',
              'Channels left out.']
# the «One channel.» item's phrase: plan v3 D3's English, its «sender's» with the typographic ’ (review A N5)
# BR-540 (receive-parts-ui D6 T4): LNURL-withdraw may ask up to M now (BR-541) — no longer «go by this amount»
ONE_CHANNEL = ('Without splitting, a payment must fit entirely into one channel. Most wallets split a larger payment over '
               'several channels; a wallet or an LNURL-withdraw service that does not split can send at most what fits '
               'into one channel. Whether a payment arrives also depends on the route.')
# BR-290 (receive-parts plan v1 D5, check E5: the coordinator's wording): why «up to» under «In parts — up to ≈ M»
PARTS_WHY = ('The sender’s wallet must split the payment over several channels. Not every wallet does, and even one that '
             'does may fall short near this figure.')
CH_IN_SEND = 'Counted in the wallet’s “Can send”; there the routing fee allowance is then held back from the total.'
# BR-540 (receive-parts-ui D6 T3): «Can receive» is «in parts up to ≈ M» now; the old «only the largest channel
# counts, not the sum» is no longer true
CH_IN_RECV = ('In the wallet’s “Can receive” one payment fits only into the largest channel; a payment split into parts '
              'can use several channels.')
CAP = ("All the money in the channel: your side and the node's side together. While the channel is open it stays the "
       "same: payments only move money from one side to the other.")
TAIL = ('When the channel closes it comes back as regular (on-chain) bitcoin; the network fee is usually paid by '
        'whoever opened the channel.')
LOCAL = {'open': 'Your side of the channel: your money, part of your Lightning balance.',
         'opening': 'While the channel is opening this row says “n/a”, but this money is already in your Lightning '
                    'balance.',
         'closing_in': 'The channel is closing, but this money is still in your Lightning balance for now.',
         'closed': 'The channel is closed: this money is no longer in Lightning; your part is being swept as regular '
                   '(on-chain) bitcoin.'}
BACKUP = ('This is a channel backup: the amounts are unknown; the money comes back as regular bitcoin when the '
          'channel closes.')
WHY = {'offline': 'offline', 'connecting': 'connecting', 'opening': 'opening, waiting for confirmations',
       'frozen': 'frozen by you for sending', 'frozen_r': 'frozen by you for receiving'}


def numbers(text):
    return [digits(t) for t in re.findall(_NUMBER, text)]


def msat(text):
    """the msat an amount text shows: sat '236 500.48 sat' -> 236500480; BTC '0.00 236 500 48 BTC' -> 236500480"""
    t = text.replace(' ', ' ').strip()
    num = ''.join(ch for ch in t if ch.isdigit() or ch == '.')
    whole, _, frac = num.partition('.')
    if 'BTC' in t:
        return int(whole or 0) * 100_000_000_000 + int((frac + '0' * 11)[:11])
    return int(whole or 0) * 1000 + int((frac + '000')[:3])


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
            m = record_maps(self, cases=('0', '1', '3', '7', 'backups', 'rare', '1off', 'chstates', 'inflight',
                                         'opening', 'closing'))
            for name, peers in (('tramp1', (0,)), ('tramp2', (0, 1))):
                # the 3 channels in trampoline mode, only peer 0 (or 0 and 1) a trampoline node: bob 'tramp' (or
                # 'tramp_other'), carol offline
                kit, qw = build_case(self, '3')
                kit.trampoline(trampoline_peers=peers)
                qw._balance_changed()
                m[name] = json.loads(json.dumps(record_wallet(kit, qw)))
            _Maps._maps = m
        return _Maps._maps


class TestReceiveWindow(_Maps):

    async def test_sr_every_case(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); the window, its controls
        and the maps are the real ones"""
        maps = await self.maps()
        cases = ('0', '1', '3', '7', 'backups', 'rare', '1off', 'chstates', 'opening', 'closing')
        jobs = [dict(name=c, topic='canReceive', maps=maps[c]) for c in cases]
        out = run_sheet(jobs, units=('sat', 'BTC'))
        self.assertEqual(len(jobs) * 2, len(out['runs']))
        for r in out['runs']:
            fig = maps[r['job']]['figures']['canReceive']
            m = maps[r['job']]['canReceive']
            with self.subTest(case=r['job'], unit=r['unit']):
                self.assertEqual([], r['overflow'])
                self.assertEqual('Can receive', r['title'])
                # BR-540 (receive-parts-ui T2): with the row «in parts» (M above X) the total X is «In one payment»
                name = 'In one payment' if m['parts'] > m['total'] else 'Can receive'
                self.assertEqual((name, fig), (r['total']['texts'][0], digits(r['total']['texts'][1])))
                if r['job'] in ('0', 'backups', 'opening', 'closing'):
                    # BR-293: no open channel (none at all, channel backups only, one opening, closing only): a
                    # sentence of its own, no "0 sat"
                    self.assertEqual('Right now you cannot receive over Lightning: there are no open channels.',
                                     r['lead']['text'])
                    self.assertEqual([], numbers(r['lead']['text']))
                else:
                    self.assertEqual(
                        'Right now a payment of up to # fits into one of your channels without splitting.',
                        re.sub(r'(?:' + _NUMBER + r')[ \u00a0](?:sat|BTC)', '#', r['lead']['text']))
                    self.assertEqual([fig], numbers(r['lead']['text']))
                self.assertTrue(r['head']['visible'])
                self.assertEqual(len(ITEMS_RECV), len(r['items']['texts']))
                for term, text in zip(ITEMS_RECV, r['items']['texts']):
                    self.assertTrue(text.startswith(term + ' '), text)
                self.assertEqual('One channel. ' + ONE_CHANNEL, r['items']['texts'][3])   # the phrase, word for word
                # the example: design-v2 §6, always in sat
                self.assertTrue(r['example']['visible'])
                self.assertEqual(EX_RECV, [n for t in r['example']['texts'] for n in numbers(t)])
                # nothing of the other windows
                self.assertEqual([False, False, False], r['lnParts'])
                self.assertEqual((False, False, False, False), (r['link']['visible'], r['foot']['visible'],
                                                               r['fee']['visible'], r['next']['visible']))
                self.assertFalse(r['card']['visible'])
                counted = [x for x in r['rows'] if x['texts'][1] not in ('not counted', 'not included')]
                self.assertEqual(len(m['rows']), len(r['rows']))
                if r['job'] in ('opening', 'closing'):
                    # BR-293's states are produced: the case's channels are drawn as rows (by hand: ivan; leo, henry)
                    self.assertEqual({'opening': 1, 'closing': 2}[r['job']], len(r['rows']))
                if counted:
                    self.assertEqual(fig, max(digits(x['texts'][1]) for x in counted))
                else:   # no channel counts (0 channels, backups only, every one out): nothing can come in
                    self.assertEqual(0, fig)
                self.assertEqual(1 if fig > 0 else 0, r['chips'])
                self.assertEqual(r['job'] == '0', r['none']['visible'])
                # design-v2 5.5 «all out»: channels, none of them counted (offline; opening; closing)
                self.assertEqual(r['job'] in ('1off', 'opening', 'closing'), r['allOut']['visible'])
                for x in r['rows']:
                    for sub in x['texts'][2:]:
                        self.assertNotRegex(sub, r'\d \d', sub)
                subs = {x['texts'][0]: x['texts'][1:] for x in r['rows']}
                if r['job'] in ('3', '1off'):
                    self.assertEqual('not counted', subs['regtest-carol'][0])
                    self.assertEqual('offline · the node has #', re.sub(_NUMBER, '#', subs['regtest-carol'][1]))
                    self.assertEqual([208_000], numbers(subs['regtest-carol'][1]))   # carol's node side (the input)
                if r['job'] == '3':
                    # alice: the node's side 360 000 less our reserve 10 000 would be 350 000 — the scene's wallet
                    # sets no reserve of ours: the row is the node's side (by hand from the inputs)
                    self.assertEqual('the node has #', re.sub(_NUMBER, '#', subs['regtest-alice'][-1]))
                    self.assertEqual([360_000], numbers(subs['regtest-alice'][-1]))
                    self.assertEqual('largest', subs['regtest-alice'][1])
                # BR-290 (receive-parts plan v1 D5 + check E3 c): «In parts — up to ≈ M» under the total, shown when M
                # (78/100 of what the counted rows of at least 10 000 take, the 10 largest, rounded down; the owner's
                # share of 09.12 ~18:55, track max-078) is above the
                # total — computed here from the rows the window DRAWS (a second implementation of the rule)
                drawn = sorted((digits(x['texts'][1]) for x in counted), reverse=True)
                big = [v for v in drawn if v >= 10_000][:10]
                m_drawn = max(fig, 78 * sum(big) // 100)
                self.assertEqual(m_drawn > fig, r['parts']['visible'], r['parts'])
                if r['job'] == '3':
                    # by hand: alice 360 000 + bob 163 499 (163 499.520 down), carol offline: 78 x 523 499 // 100
                    self.assertEqual(408_329, m_drawn)
                    self.assertEqual(['In parts — up to ≈', 408_329, PARTS_WHY],
                                     [r['parts']['texts'][0], digits(r['parts']['texts'][1]), r['parts']['texts'][2]])
                if r['job'] == 'chstates':
                    self.assertEqual('frozen by you for receiving · the node has #',
                                     re.sub(_NUMBER, '#', subs['regtest-nina'][1]))
                    self.assertTrue(subs['regtest-leo'][1].startswith('closing, still in Lightning for now · the node has'))
                    self.assertEqual('not included', subs['regtest-henry'][0])
                    self.assertTrue(subs['regtest-henry'][1].startswith('closing, already out of Lightning · ≈ '))
                    self.assertEqual('connecting · the node has #', re.sub(_NUMBER, '#', subs['regtest-omar'][1]))
                    # quin: counted although its peer force-closes it (OPEN + the peer's tx): the closing note
                    self.assertTrue(subs['regtest-quin'][-1].endswith(' · closing, still in Lightning for now'),
                                    subs['regtest-quin'])

    async def test_sr_without_the_block(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); R3: the receive example does not depend
        on the map: {} draws it, and no figure of the wallet"""
        out = run_sheet([dict(name='empty', topic='canReceive', maps={})], units=('sat',))
        (r,) = out['runs']
        self.assertEqual((False, False), (r['lead']['visible'], r['now']['visible']))
        self.assertTrue(r['example']['visible'])
        self.assertEqual(EX_RECV, [n for t in r['example']['texts'] for n in numbers(t)])


class TestChannelWindows(_Maps):

    def card_msat(self, r):
        """the card's drawn rows: {name: msat}"""
        return {rows[0]: msat(rows[1]) for rows in r['cardRows'] if rows}

    async def test_sch_every_status(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); the window and the maps are
        the real ones"""
        maps = await self.maps()
        # (+ the rare states' judy — the node lacks the channel fee — and kate — every HTLC slot taken: cards
        # without arithmetic, the hold's sentence; the flip of the else-branch below found it never ran without them)
        # (+ inflight's mia — its payment in flight took all it could give: the 'below' card; review B finding 5)
        picks = [('3', 'regtest-alice'), ('3', 'regtest-bob'), ('3', 'regtest-carol'), ('rare', 'regtest-judy'),
                 ('rare', 'regtest-kate'),
                 ('inflight', 'regtest-mia')] \
            + [('chstates', n) for n in maps['chstates']['channels']]
        jobs = []
        for case, name in picks:
            ch = maps[case]['channels'][name]
            for topic in ('channel.capacity', 'channel.local', 'channel.canSend', 'channel.canReceive'):
                jobs.append(dict(name=case + '/' + name, topic=topic, maps={'channel': ch}, channelid=ch['cid']))
        out = run_sheet(jobs, units=('sat', 'BTC'))
        self.assertEqual(len(jobs) * 2, len(out['runs']))
        no_arith = below = 0
        titles = {'channel.capacity': 'Capacity', 'channel.local': 'Local balance', 'channel.canSend': 'Can send',
                  'channel.canReceive': 'Can receive'}
        for r in out['runs']:
            case, name = r['job'].split('/')
            ch = maps[case]['channels'][name]
            lead = r['lead']['text']
            with self.subTest(case=case, channel=name, topic=r['topic'], unit=r['unit']):
                self.assertEqual([], r['overflow'])
                self.assertEqual(titles[r['topic']], r['title'])
                # the window asked the wallet for its own channel, once (review B finding 3)
                self.assertEqual([['channel', ch['cid']]], r['calls'])
                # nothing of the wallet's windows
                self.assertEqual((False, False, False, False), (r['head']['visible'], r['items']['visible'],
                                                               r['example']['visible'], r['now']['visible']))
                self.assertEqual([False, False, False], r['lnParts'])
                if r['topic'] == 'channel.capacity':
                    self.assertEqual(CAP, lead)
                    self.assertFalse(r['card']['visible'])
                    continue
                st = ch['local']['status']
                if r['topic'] == 'channel.local':
                    if st == 'closing_out':
                        self.assertTrue(lead.startswith('The channel is closing: this money is no longer in your '
                                                        'Lightning balance, so the row says “n/a”; ≈ '), lead)
                        self.assertEqual([ch['local']['L']], numbers(lead))
                    else:
                        self.assertEqual(LOCAL[st] + (' ' + TAIL if st in ('open', 'opening', 'closing_in') else ''),
                                         lead)
                    self.assertFalse(r['card']['visible'])
                    continue
                side = ch['send'] if r['topic'] == 'channel.canSend' else ch['recv']
                send = r['topic'] == 'channel.canSend'
                reason = side['reason']
                if reason in ('closing_in', 'closing_out', 'closed'):
                    # a closing channel: the sentence of "Local balance" only, no card
                    self.assertFalse(r['card']['visible'])
                    self.assertTrue(lead.startswith(('The channel is clos',)), lead)
                    continue
                if reason in ('ok', 'frozen_recv', 'other'):
                    self.assertEqual(('Right now one payment through this channel can carry at most #.' if send else
                                      'Right now one payment can bring at most # through this channel.'),
                                     re.sub(r'(?:' + _NUMBER + r')[ \u00a0](?:sat|BTC)', '#', lead))
                    self.assertEqual('This channel right now', r['cardHead']['text'])
                    self.assertEqual(CH_IN_SEND if send else CH_IN_RECV,
                                     r['chanIn']['text'])
                else:
                    self.assertEqual(('Right now nothing can be sent through this channel: %s. It is not counted in '
                                      'the wallet’s “Can send”; by its last state, at most #.' if send else
                                      'Right now nothing can come in through this channel: %s. It is not counted in '
                                      'the wallet’s “Can receive”; by its last state, at most #.') % WHY[reason],
                                     re.sub(r'(?:' + _NUMBER + r')[ \u00a0](?:sat|BTC)', '#', lead))
                    self.assertEqual('By its last state', r['cardHead']['text'])
                    self.assertFalse(r['chanIn']['visible'])
                self.assertEqual(side['gives'], msat(re.findall(r'(?:' + _NUMBER + r')[ \u00a0](?:sat|BTC)', lead)[-1]))
                self.assertEqual(bool(side['closingNote']), r['chanNote']['visible'])
                card = side['card']
                self.assertTrue(r['card']['visible'])
                got = self.card_msat(r)
                total_name = 'Can send' if send else 'Can receive'
                self.assertEqual(side['gives'], got[total_name])            # == the page row (canSendShown)
                self.assertEqual(card['L'], got['Your side' if send else "The node's side"])
                if card['arith']:
                    B = got['By balance']
                    terms = got['Your side' if send else "The node's side"] - got.get('− in flight', 0) \
                        - got.get('− reserve', 0) - got.get('− channel fees', 0)
                    self.assertEqual(B, terms)
                    limit = got['The node lets through per payment' if send else 'Limit per payment']
                    self.assertEqual(min(B, limit), got[total_name])
                    self.assertEqual((card['P'] > 0, card['R'] > 0, card['F'] > 0),
                                     ('− in flight' in got, '− reserve' in got, '− channel fees' in got))
                else:
                    # no arithmetic: the side row carries the hold's sentence (plan v1 D7), the total the row's amount
                    no_arith += 1
                    self.assertNotIn('By balance', got)
                    self.assertTrue(r['cardRows'][0][2].startswith('you have ' if send else 'the node has '),
                                    r['cardRows'][0])
                    if name == 'regtest-mia' and send:
                        # 'below': the side without the payment in flight, 101 000 − 100 000, and the reserve the
                        # node requires, 1 000 (the fixture's literals; review A of part A, F2)
                        below += 1
                        self.assertEqual('below', card['hold'])
                        self.assertEqual('you have #, no more than the reserve #',
                                         re.sub(_NUMBER, '#', r['cardRows'][0][2]))
                        self.assertEqual([1_000, 1_000], numbers(r['cardRows'][0][2]))
        # cards without arithmetic were drawn (judy's 'short', kate's 'slots', both units): 2 windows x 2 units at least
        self.assertGreaterEqual(no_arith, 4)
        self.assertEqual(2, below)   # mia's 'below' card, sat and BTC
        # the statuses the windows had to cover were all drawn (the reasons of the recorded maps)
        seen = {(maps[r['job'].split('/')[0]]['channels'][r['job'].split('/')[1]][
                 'send' if r['topic'] == 'channel.canSend' else 'recv']['reason'])
                for r in out['runs'] if r['topic'] in ('channel.canSend', 'channel.canReceive')}
        self.assertLessEqual({'ok', 'offline', 'connecting', 'opening', 'frozen', 'frozen_r',
                              'frozen_recv', 'closing_in', 'closing_out', 'closed'}, seen)

    async def test_sch_msat_like_the_page(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); O1 (design-v2 5.4, finding 12b): bob's
        side has msat (236 500.480 sat): the card draws them exactly"""
        maps = await self.maps()
        ch = maps['3']['channels']['regtest-bob']
        out = run_sheet([dict(name='bob', topic='channel.canSend', maps={'channel': ch}, channelid=ch['cid'])],
                        units=('sat',))
        (r,) = out['runs']
        side = [rows for rows in r['cardRows'] if rows][0]
        self.assertEqual(('Your side', '236 500.48 sat'), (side[0], side[1].replace(' ', ' ')))
        self.assertEqual(236_500_480, ch['send']['card']['L'])

    async def test_sch_a_backup(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); the window and the map are the
        real ones (QEWallet.explainChannel of a channel backup): its page carries ⓘ at Capacity and Local balance only;
        "Local balance" says it is a backup (design-v2 4.4 table, row 1), no card, nothing of the wallet's windows"""
        kit, qw = build_case(self, 'backups')
        cid = next(iter(kit.me._channel_backups)).hex()
        ch = json.loads(json.dumps(qw.explainChannel(cid)))
        jobs = [dict(name='backup', topic=t, maps={'channel': ch}, channelid=cid)
                for t in ('channel.capacity', 'channel.local')]
        out = run_sheet(jobs, units=('sat', 'BTC'))
        self.assertEqual(4, len(out['runs']))
        for r in out['runs']:
            with self.subTest(topic=r['topic'], unit=r['unit']):
                self.assertEqual([], r['overflow'])
                self.assertEqual([['channel', cid]], r['calls'])
                self.assertEqual('Capacity' if r['topic'] == 'channel.capacity' else 'Local balance', r['title'])
                self.assertEqual(CAP if r['topic'] == 'channel.capacity' else BACKUP, r['lead']['text'])
                self.assertFalse(r['card']['visible'])
                self.assertEqual((False, False, False, False), (r['head']['visible'], r['items']['visible'],
                                                               r['example']['visible'], r['now']['visible']))


class TestCoreTrampolineCodes(_Maps):
    """C-render (track trampoline-ui, BR-192): the core in its trampoline mode, the window without it"""

    async def test_no_trampoline_drawn(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); the window and the maps are the
        real ones"""
        maps = await self.maps()
        kit, qw = build_case(self, '3tramp')
        tramp = json.loads(json.dumps(record_wallet(kit, qw)))
        # the states are produced, not guarded on: the core is in its trampoline mode and says so in the maps
        self.assertIs(True, tramp['canSend']['trampoline'])
        self.assertEqual('tramp', maps['tramp1']['channels']['regtest-bob']['send']['reason'])
        self.assertEqual('tramp_other', maps['tramp2']['channels']['regtest-bob']['send']['reason'])
        jobs = []
        for name, m in (('3tramp', tramp), ('tramp1', maps['tramp1']), ('tramp2', maps['tramp2'])):
            jobs += [dict(name=name, topic='canSend', maps=m), dict(name=name, topic='lightning', maps=m)]
            ch = m['channels']['regtest-bob']
            jobs += [dict(name=name + '/bob', topic=t, maps={'channel': ch}, channelid=ch['cid'])
                     for t in ('channel.capacity', 'channel.local', 'channel.canSend', 'channel.canReceive')]
        out = run_sheet(jobs, langs=('en_UK', 'ru_RU'), units=('sat', 'BTC'), keep_texts=True)
        self.assertEqual(len(jobs) * 2 * 2, len(out['runs']))
        word = re.compile('trampolin|трамплин', re.IGNORECASE)
        for r in out['runs']:
            with self.subTest(job=r['job'], topic=r['topic'], lang=r['lang'], unit=r['unit']):
                texts = [t['text'] for t in r['textsKept']]
                self.assertIn(r['title'], texts)   # the window was drawn
                self.assertEqual([], [t for t in texts if word.search(t)])
                if r['topic'] == 'canSend' and r['lang'] == 'en_UK':
                    terms = [t.split(' ')[0] for t in r['items']['texts']]
                    self.assertNotIn('Trampoline.', terms)
                    self.assertIn('Routing', terms)
                    self.assertTrue(r['example']['visible'])
                    nums = [n for t in r['example']['texts'] for n in numbers(t)]
                    # design-v2 6: A 300 000 (512 300 · limit 300 000), B 199 880 (203 400 − 2 000 − 1 520),
                    # allowance 4 950, total 494 930, with a Lightning balance of 715 700
                    self.assertEqual([300_000, 512_300, 300_000, 199_880, 203_400, 2_000, 1_520, 4_950, 494_930,
                                      715_700], nums)
